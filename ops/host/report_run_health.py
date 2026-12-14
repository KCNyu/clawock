"""Read-only report-run slot audit. Never retry, send or modify a ledger."""

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

HKT = timezone(timedelta(hours=8))


def outcome(events):
    if events[-1]["event"] == "skip":
        return "locked"
    if events[-1]["event"] != "end":
        return "unfinished"
    if events[-1].get("exit") != 0:
        return "failed"
    if any(e["event"] == "prepare" and e.get("status") == "market_closed"
           and e.get("exit") == 0 for e in events):
        return "closed"
    last = next((e for e in reversed(events) if e["event"] == "submit"), {})
    if last.get("exit") != 0 or last.get("status") not in {"pass", "ok", "warn"}:
        return "failed"
    delivery = last.get("delivery") or {}
    if any(delivery.get(key) is True for key in ("wechat_sent", "telegram_sent")):
        return "channel_confirmed"
    return "unconfirmed"


def audit(lines, job, since, now):
    attempts = {}
    invalid = 0
    for line in lines:
        try:
            row = json.loads(line)
            if row["job"] != job or not since <= datetime.fromisoformat(row["ts"]) <= now:
                continue
            tag = row["tag"]
            if row["event"] == "start":
                if tag in attempts:
                    invalid += 1
                attempts[tag] = []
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
    return dict(
        job=job,
        slot=since.isoformat(),
        states=states,
        prior_failures=prior_failures,
        invalid=invalid,
        ok=not invalid and last_ok,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", required=True)
    parser.add_argument("--slot", required=True, help="HH:MM HKT today")
    parser.add_argument("--ledger", type=Path, required=True)
    args = parser.parse_args()
    now = datetime.now(HKT)
    slot = datetime.strptime(args.slot, "%H:%M").time()
    since = datetime.combine(now.date(), slot, HKT)
    try:
        with args.ledger.open(encoding="utf-8") as lines:
            result = audit(lines, args.job, since, now)
    except (OSError, UnicodeError) as exc:
        result = dict(job=args.job, slot=since.isoformat(), ok=False, error=type(exc).__name__)
    print(json.dumps(dict(result, checked=now.isoformat()), ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
