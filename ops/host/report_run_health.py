"""Read-only report-run slot audit. Never retry, send or modify a ledger."""

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

HKT = timezone(timedelta(hours=8))


# Never copy arbitrary ledger text, identifiers or delivery details into traces.
STAGES = frozenset("""
    start prepare prepare_error research write author prepublish submit end skip
    writer_error deterministic_fallback revision_exhausted bind_revise policy_transition
    delivery_unconfirmed brief_retry brief_retry_result brief_retry_failed
    intraday_retry intraday_retry_result intraday_retry_failed
""".split())


def outcome(events):
    if events[-1]["event"] == "skip":
        return "locked"
    if events[-1]["event"] != "end":
        return "unfinished"
    if not successful(events[-1]):
        return "failed"
    if any(e["event"] == "prepare" and e.get("status") == "market_closed"
           and successful(e) for e in events):
        return "closed"
    last = next((e for e in reversed(events) if e["event"] == "submit"), {})
    if not successful(last) or last.get("status") not in ("pass", "ok", "warn"):
        return "failed"
    delivery = last.get("delivery") or {}
    if isinstance(delivery, dict) and any(delivery.get(key) is True for key in ("wechat_sent", "telegram_sent")):
        return "channel_confirmed"
    return "unconfirmed"


def successful(row):
    return type(row.get("exit")) is int and row["exit"] == 0


def audit(lines, job, since, now, *, trace=False):
    attempts = {}
    invalid = 0
    for line in lines:
        try:
            row = json.loads(line)
            if row["job"] != job or not since <= datetime.fromisoformat(row["ts"]) <= now:
                continue
            tag = row["tag"]
            event = row["event"]
            if not isinstance(tag, str) or not tag or not isinstance(event, str) or not event:
                raise ValueError("invalid attempt identity")
            if event == "start":
                if tag in attempts:
                    invalid += 1
                attempts[tag] = []
            elif attempts[tag][-1]["event"] in ("skip", "end"):
                raise ValueError("event after terminal record")
            attempts[tag].append(row)
        except (ValueError, TypeError, KeyError):
            invalid += 1
    states = [outcome(events) for events in attempts.values()]
    effective = [state for state in states if state != "locked"]
    prior_failures = [
        state for state in effective[:-1]
        if state not in {"closed", "channel_confirmed"}
    ]
    last_ok = bool(effective) and effective[-1] in {"closed", "channel_confirmed"}
    result = dict(
        job=job,
        slot=since.isoformat(),
        states=states,
        prior_failures=prior_failures,
        invalid=invalid,
        ok=not invalid and last_ok,
    )
    if trace:
        result["stage_traces"] = [
            [row["event"] if row["event"] in STAGES else "other" for row in events]
            for events in attempts.values()
        ]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", required=True)
    parser.add_argument("--slot", required=True, help="HH:MM HKT today")
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--trace", action="store_true", help="include sanitized stage sequences")
    args = parser.parse_args()
    now = datetime.now(HKT)
    slot = datetime.strptime(args.slot, "%H:%M").time()
    since = datetime.combine(now.date(), slot, HKT)
    try:
        with args.ledger.open(encoding="utf-8") as lines:
            result = audit(lines, args.job, since, now, trace=args.trace)
    except (OSError, UnicodeError) as exc:
        result = dict(job=args.job, slot=since.isoformat(), ok=False, error=type(exc).__name__)
    print(json.dumps(dict(result, checked=now.isoformat()), ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
