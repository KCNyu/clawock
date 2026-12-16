"""Readiness, retry and per-destination receipts for OpenClaw notifications."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .delivery import DeliveryResult, OpenClawDelivery, delivery_disabled
from .openclaw import gateway_ready


@dataclass(frozen=True)
class Recipient:
    channel: str
    target: str
    account: str | None = None


@contextmanager
def _receipt_lock(state, event_id, recipient):
    if state is None:
        yield None
        return
    key = json.dumps([event_id, recipient.channel, recipient.target, recipient.account])
    name = hashlib.sha256(key.encode()).hexdigest()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (state / f"{name}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield state / f"{name}.json"


def _save(path, data):
    if path is not None:
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data) + "\n")
        temp.replace(path)


_SECRET = re.compile(r'(token|api[_-]?key|secret|password)=[^\s&"]+'
                     r'|\b(sk|ghp|gho|github_pat|xox[bp])[-_][\w-]{12,}', re.I)


class Notifier:
    def __init__(self, *, tag, log, state=None, priority="normal", timeout=None,
                 health_wait=None, retry_delay=5, report_gateway=False):
        self.report_gateway = report_gateway
        self.tag = tag
        self.log = log
        self.state = state
        self.priority = priority
        # Urgent is the dispatcher's bounded termination path.
        self.timeout = timeout if timeout is not None else (30 if priority == "urgent" else 60)
        self.health_wait = (health_wait if health_wait is not None
                            else (10 if priority == "urgent" else 60))
        self.retry_delay = retry_delay

    def _record(self, recipient, event_id, result, start, *, attempt, waited=0,
                deduplicated=False):
        try:
            self.log({
                "action": "notification-send", "tag": self.tag, "event_id": event_id,
                "priority": self.priority, "channel": recipient.channel, "attempt": attempt,
                "health_wait_s": round(waited, 3), "elapsed_s": round(time.monotonic() - start, 3),
                "sent_ok": result.status != "failed" and result.failure_reason is None,
                "status": result.status, "message_id": result.receipt,
                "reason": result.failure_reason, "deduplicated": deduplicated,
            })
        except OSError as exc:
            print(f"notify: could not write delivery log: {exc}", file=sys.stderr)

    def send(self, recipient, message, *, event_id=None, dry_run=False,
             prepare=None, on_result=None, retry_unknown=False):
        """Retry definitive failures. A send timeout leaves delivery uncertain."""
        channel, target = recipient.channel, recipient.target
        if dry_run or delivery_disabled():
            return OpenClawDelivery(account=recipient.account, timeout=self.timeout).send(
                channel, target, message, dry_run=dry_run)
        event = event_id or hashlib.sha256(message.encode()).hexdigest()
        start = time.monotonic()
        try:
            with _receipt_lock(self.state, event, recipient) as path:
                if path is not None and path.exists():
                    result = DeliveryResult(channel=channel, target=target,
                                            **json.loads(path.read_text()))
                    if not (retry_unknown and result.status == "unknown"):
                        self._record(recipient, event, result, start, attempt=0, deduplicated=True)
                        return result
                if prepare is not None:
                    message = prepare(message)
                result = self._send(recipient, message, event, path)
                if retry_unknown and result.status == "unknown" and path is not None:
                    path.unlink(missing_ok=True)
                if on_result is not None:
                    on_result(message, result)
                return result
        except (OSError, ValueError, TypeError):
            result = DeliveryResult("failed", channel, target,
                                    detail="could not read or persist notification state",
                                    failure_reason="state_error")
            self._record(recipient, event, result, start, attempt=0)
            return result

    def _send(self, recipient, message, event, path):
        channel, target = recipient.channel, recipient.target
        report = (self.report_gateway and channel in {"openclaw-weixin", "telegram"}
                  and os.getenv("CLAWOCK_REPORT_TRANSPORT") != "cli")
        use_gateway = report

        def fallback(reason):
            # Pin this leg to CLI for any existing retry. Count one event per switch.
            nonlocal use_gateway
            use_gateway = False
            try:
                self.log({"action": "report-gateway-fallback", "count": 1, "tag": self.tag,
                          "channel": channel, "reason": reason, "event_id": event})
            except OSError:
                print("notify: report gateway fallback log unavailable", file=sys.stderr)

        health_budget = min(2, self.health_wait) if report else self.health_wait
        # Stop handlers share 80s with agent teardown and usage collection.
        # Keep the original 30s first-send budget and cap time used by retries.
        urgent_deadline = time.monotonic() + 46 if self.priority == "urgent" else None
        for attempt in (1, 2):
            start = time.monotonic()
            ready = False
            if not target or not channel:
                result = DeliveryResult("failed", channel, target, detail="target not configured",
                                        failure_reason="channel_error")
            else:
                deadline = start + health_budget
                while True:
                    remaining = deadline - time.monotonic()
                    ready = gateway_ready(timeout=max(0.1, min(20, remaining)))
                    if ready or time.monotonic() >= deadline:
                        break
                    time.sleep(max(0, min(1, deadline - time.monotonic())))
                result = DeliveryResult("failed", channel, target, detail="gateway did not become ready",
                                        failure_reason="gateway_unready")
            waited = time.monotonic() - start
            health_budget = max(0, health_budget - waited)
            if report and target and channel and not ready:
                if use_gateway:
                    fallback("gateway_unready")
                ready = True  # allow direct CLI transport even with a stopped gateway
            if ready:
                time_left = self.timeout
                if urgent_deadline is not None:
                    time_left = min(time_left, urgent_deadline - time.monotonic())
                    if time_left <= 0:
                        result = DeliveryResult("failed", channel, target,
                                                detail="notification budget expired",
                                                failure_reason="timeout")
                        self._record(recipient, event, result, start, attempt=attempt, waited=waited)
                        return result
                provider = OpenClawDelivery(account=recipient.account, timeout=time_left,
                                            gateway_fallback=fallback if use_gateway else None)
                _save(path, {"status": "unknown", "failure_reason": "interrupted",
                             "detail": "previous send ended without a receipt"})
                try:
                    result = provider.send(channel, target, message)
                except OSError:
                    result = DeliveryResult("failed", channel, target,
                                            detail="could not start the transport",
                                            failure_reason="channel_error")
                if result.status == "failed":
                    if path is not None:
                        path.unlink()
                else:
                    _save(path, {"status": result.status, "receipt": result.receipt,
                                 "failure_reason": result.failure_reason})
            if result.status == "failed" and result.failure_reason is None:
                result = DeliveryResult("failed", channel, target, detail=result.detail,
                                        returncode=result.returncode, failure_reason="channel_error")
            self._record(recipient, event, result, start, attempt=attempt, waited=waited)
            if result.status != "failed" or not target or not channel:
                return result
            if attempt == 1:
                if urgent_deadline is not None and time.monotonic() + self.retry_delay >= urgent_deadline:
                    return result
                time.sleep(self.retry_delay)
        return result

    def fanout(self, message, recipients, *, event_id=None):
        """Run independent legs concurrently and return results in caller order."""
        with ThreadPoolExecutor(max_workers=len(recipients) or 1) as pool:
            futures = {label: pool.submit(self.send, recipient, message, event_id=event_id)
                       for label, recipient in recipients.items()}
            return {label: future.result() for label, future in futures.items()}


def _dispatch_main():
    parser = argparse.ArgumentParser(description="Send a dispatch notice from stdin")
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--event", required=True)
    parser.add_argument("--priority", choices=("normal", "urgent"), default="normal")
    parser.add_argument("--timeout", type=int)
    parser.add_argument("--channels", required=True)
    args = parser.parse_args()

    def log(event):
        event["ts"] = datetime.now().astimezone().isoformat()
        with (args.state / "notifications.jsonl").open("a") as stream:
            stream.write(json.dumps(event) + "\n")

    env = os.environ
    configured = {
        "weixin": Recipient(env.get("NOTIFY_CHANNEL", ""), env.get("NOTIFY_TARGET", "")),
        "telegram": Recipient(env.get("TELEGRAM_CHANNEL", "telegram"), env.get("TELEGRAM_TARGET", "")),
    }
    labels = args.channels.split(",")
    notifier = Notifier(tag="agent-dispatch", state=args.state / "notification-receipts",
                        log=log, priority=args.priority, timeout=args.timeout)
    message = sys.stdin.read()
    results = notifier.fanout(message, {label: configured[label] for label in labels
                                       if label in configured}, event_id=args.event)
    ok, failed = [], []
    for label in labels:
        result = results.get(label)
        if result is None:
            print(f"notify: unknown channel '{label}'", file=sys.stderr)
        elif result.status != "failed" and result.failure_reason is None:
            print(f"notify: sent ({label})", file=sys.stderr)
            ok.append(label)
            continue
        elif not configured[label].channel or not configured[label].target:
            print(f"notify: {label} target not configured", file=sys.stderr)
        else:
            detail = _SECRET.sub("<redacted>", result.detail).splitlines()
            rc = f": rc={result.returncode}" if result.returncode is not None else ":"
            reason = (detail[-1][:200] if detail else result.failure_reason) or "unknown"
            print(f"notify: send failed ({label}){rc} {reason}", file=sys.stderr)
        failed.append(label)
    print(f"{','.join(ok)}|{','.join(failed)}")


if __name__ == "__main__":
    _dispatch_main()
