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
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from threading import Event, Lock

from . import wechat_allowance
from .delivery import DeliveryResult, OpenClawDelivery, delivery_disabled
from .openclaw import gateway_ready, runtime_state_paths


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


def _wechat_sends_ledger():
    return runtime_state_paths().workspace_memory_tmp / "wechat-sends.json"


def _dispatch_wechat_remaining(recipient, message, ledger):
    if recipient.channel != "openclaw-weixin" or not recipient.target:
        return None
    try:
        return wechat_allowance.remaining_after(recipient.target, message, ledger=ledger)
    except Exception:  # noqa: BLE001 — counting must never cost the send
        return None


class _FirstProbe:
    """Share only the initial gateway check among contemporaneous legs."""

    def __init__(self):
        self.claim = Lock()
        self.done = Event()
        self.completed = None
        self.ready = False

    def check(self, timeout):
        if self.claim.acquire(blocking=False):
            try:
                self.ready = gateway_ready(timeout=timeout)
                self.completed = time.monotonic()
                return self.ready
            finally:
                self.done.set()
        if not self.done.wait(timeout):
            return False
        # A receipt lock or message preparation may have delayed this leg
        # beyond the normal one-second health polling interval.
        if self.completed is None or time.monotonic() - self.completed >= 1:
            return gateway_ready(timeout=timeout)
        return self.ready


_first_probe = ContextVar("notification_first_probe", default=None)


def run_notification_legs(legs):
    """Run named callbacks in parallel, preserving input order and per-leg receipts."""
    if len(legs) < 2:
        return {label: send() for label, send in legs.items()}
    # Each pool owns a fresh probe. No state survives into a later fanout.
    with ThreadPoolExecutor(max_workers=len(legs), initializer=_first_probe.set,
                            initargs=(_FirstProbe(),)) as pool:
        futures = {label: pool.submit(send) for label, send in legs.items()}
        return {label: future.result() for label, future in futures.items()}


def _wechat_failure_kind(result):
    if result.failure_reason == "allowance_exhausted":
        return result.failure_reason
    return wechat_allowance.failure_kind(result.detail)


class Notifier:
    def __init__(self, *, tag, log, state=None, priority="normal", timeout=None,
                 health_wait=None, retry_delay=5, report_gateway=False, dispatch_gateway=False,
                 single_attempt=False):
        self.report_gateway = report_gateway
        self.dispatch_gateway = dispatch_gateway
        self.single_attempt = single_attempt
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
                deduplicated=False, extra=None):
        try:
            entry = {
                "action": "notification-send", "tag": self.tag, "event_id": event_id,
                "priority": self.priority, "channel": recipient.channel, "attempt": attempt,
                "health_wait_s": round(waited, 3), "elapsed_s": round(time.monotonic() - start, 3),
                "sent_ok": result.status != "failed" and result.failure_reason is None,
                "status": result.status, "message_id": result.receipt,
                "reason": result.failure_reason, "deduplicated": deduplicated,
            }
            if result.status == "failed" or result.failure_reason is not None:
                entry["detail"] = _SECRET.sub(
                    "<redacted>", str(result.detail or ""))[-400:]
            if recipient.channel == "openclaw-weixin" and (
                    result.status == "failed" or result.failure_reason is not None):
                entry["wechat_failure_kind"] = _wechat_failure_kind(result)
            if extra:
                entry.update(extra)
            if self.report_gateway and (run_tag := os.getenv("CLAWOCK_REPORT_RUN_TAG")):
                entry["cron_tag"] = run_tag
            self.log(entry)
        except OSError as exc:
            print(f"notify: could not write delivery log: {exc}", file=sys.stderr)

    def send(self, recipient, message, *, event_id=None, dry_run=False,
             prepare=None, on_result=None, retry_unknown=False, meta=None):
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
                        self._record(recipient, event, result, start, attempt=0,
                                     deduplicated=True, extra=meta)
                        return result
                if prepare is not None:
                    message = prepare(message)
                result = self._send(recipient, message, event, path, meta=meta)
                if retry_unknown and result.status == "unknown" and path is not None:
                    path.unlink(missing_ok=True)
                if on_result is not None:
                    on_result(message, result)
                return result
        except (OSError, ValueError, TypeError):
            result = DeliveryResult("failed", channel, target,
                                    detail="could not read or persist notification state",
                                    failure_reason="state_error")
            self._record(recipient, event, result, start, attempt=0, extra=meta)
            return result

    def _send(self, recipient, message, event, path, *, meta=None):
        channel, target = recipient.channel, recipient.target
        report = (self.report_gateway and channel in {"openclaw-weixin", "telegram"}
                  and os.getenv("CLAWOCK_REPORT_TRANSPORT") != "cli")
        # Direct CLI plugins can lack the gateway's inbound context and quote
        # store. Keep dispatch readiness budgets even when using the same RPC.
        dispatch = (self.dispatch_gateway and channel in {"openclaw-weixin", "telegram"}
                    and os.getenv("CLAWOCK_DISPATCH_TRANSPORT") != "cli")
        use_gateway = report or dispatch

        def fallback(reason):
            # Pin this leg to CLI for any existing retry. Count one event per switch.
            nonlocal use_gateway
            use_gateway = False
            try:
                action = "dispatch-gateway-fallback" if dispatch else "report-gateway-fallback"
                self.log({"action": action, "count": 1, "tag": self.tag,
                          "channel": channel, "reason": reason, "event_id": event})
            except OSError:
                print("notify: report gateway fallback log unavailable", file=sys.stderr)

        recover = report and not dispatch and not self.single_attempt and self.priority == "normal"
        reconnect_used = False

        def reconnect():
            nonlocal reconnect_used
            reconnect_used = True
            try:
                self.log({"action": "report-gateway-reconnect", "channel": channel,
                          "tag": self.tag, "event_id": event, "reason": "handshake_timeout"})
            except OSError:
                print("notify: reconnect log unavailable", file=sys.stderr)

        health_budget = min(3 if recover else 2, self.health_wait) if report else self.health_wait
        # Stop handlers share 80s with agent teardown and usage collection.
        # Keep the original 30s first-send budget and cap time used by retries.
        urgent_deadline = time.monotonic() + 46 if self.priority == "urgent" else None
        probe = _first_probe.get()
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
                    timeout = max(0.1, min(20, remaining))
                    ready = probe.check(timeout) if probe else gateway_ready(timeout=timeout)
                    probe = None  # polling and retries always check again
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
                        self._record(recipient, event, result, start, attempt=attempt,
                                     waited=waited, extra=meta)
                        return result
                provider = OpenClawDelivery(
                    account=recipient.account, timeout=time_left,
                    gateway_fallback=fallback if use_gateway else None,
                    gateway_reconnect=(reconnect if recover and use_gateway and not reconnect_used
                                       and time_left >= 15 else None),
                )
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
            self._record(recipient, event, result, start, attempt=attempt, waited=waited,
                         extra=meta)
            if self.single_attempt or result.status != "failed" or not target or not channel:
                return result
            # Renewal needs an inbound message. Keep the failure retryable
            # by a later recovery run without immediately spending another send.
            if channel == "openclaw-weixin" and _wechat_failure_kind(result) == "allowance_exhausted":
                return result
            if attempt == 1:
                if urgent_deadline is not None and time.monotonic() + self.retry_delay >= urgent_deadline:
                    return result
                delay = self.retry_delay
                if (recover and channel == "telegram" and result.failure_reason == "channel_error"
                        and "Network request for 'sendMessage' failed" in (result.detail or "")):
                    delay = min(delay, 2)
                time.sleep(delay)
        return result

    def fanout(self, message, recipients, *, event_id=None, prepares=None,
               on_results=None, metas=None):
        """Run independent legs concurrently and return results in caller order."""
        prepares = prepares or {}
        on_results = on_results or {}
        metas = metas or {}
        return run_notification_legs({
            label: partial(self.send, recipient, message, event_id=event_id,
                           prepare=prepares.get(label), on_result=on_results.get(label),
                           meta=metas.get(label))
            for label, recipient in recipients.items()
        })

    def record_skipped(self, recipient, event_id, result, *, extra=None):
        """Log a leg that was not attempted (the caller has already decided)."""
        self._record(recipient, event_id, result, time.monotonic(),
                     attempt=0, extra=extra)


def _dispatch_main():
    parser = argparse.ArgumentParser(description="Send a dispatch notice from stdin")
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--event", required=True)
    parser.add_argument("--priority", choices=("normal", "urgent"), default="normal")
    parser.add_argument("--timeout", type=int)
    parser.add_argument("--single-attempt", action="store_true")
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
                        log=log, priority=args.priority, timeout=args.timeout, dispatch_gateway=True,
                        single_attempt=args.single_attempt)
    message = sys.stdin.read()
    recipients = {label: configured[label] for label in labels if label in configured}
    ledger = _wechat_sends_ledger()
    prepares, on_results, metas = {}, {}, {}
    skipped = {}
    weixin = recipients.get("weixin")
    if weixin is not None:
        remaining = _dispatch_wechat_remaining(weixin, message, ledger)
        if remaining is not None:
            metas["weixin"] = {"wechat_allowance_remaining": remaining}
        if remaining is not None and remaining < 0:
            meta = {**metas.get("weixin", {}), "wechat_allowance_skipped": True}
            skipped["weixin"] = (
                DeliveryResult("failed", weixin.channel, weixin.target,
                               detail=wechat_allowance.EXHAUSTED_NOTE,
                               failure_reason="allowance_exhausted"),
                meta,
            )
            recipients.pop("weixin")
            if recipients:
                message = f"{message.rstrip()}\n\n{wechat_allowance.EXHAUSTED_NOTE}"
        elif weixin.channel == "openclaw-weixin" and weixin.target:
            def prepare(body, target=weixin.target):
                try:
                    return wechat_allowance.annotate(target, body, ledger=ledger)[0]
                except Exception:  # noqa: BLE001 — counting must never cost the send
                    return body

            def record(body, result, target=weixin.target):
                wechat_allowance.record(
                    target, body, result.status != "failed", ledger=ledger)

            prepares["weixin"] = prepare
            on_results["weixin"] = record
    results = notifier.fanout(message, recipients, event_id=args.event,
                              prepares=prepares, on_results=on_results, metas=metas)
    for label, (result, meta) in skipped.items():
        notifier.record_skipped(configured[label], args.event, result, extra=meta)
        results[label] = result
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
