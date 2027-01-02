"""Read-only report-run slot audit. Never retry, send or modify a ledger."""

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from clawock.automation import delivery_receipts as receipts_api  # noqa: E402
from clawock.scheduling import execution_for_job  # noqa: E402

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


def _time(value):
    try:
        if type(value) is int:
            return datetime.fromtimestamp(value / 1000, HKT)
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo:
            return stamp.astimezone(HKT)
    except (ValueError, TypeError, OverflowError, OSError):
        pass
    return None


def _columns(expected, values, reason=None):
    columns = dict(confirmed=[], allowance_exhausted=[], failed=[], unknown=[])
    for channel in expected:
        value = values.get(channel)
        if value is True:
            key = "confirmed"
        elif value is not False or (channel == "wechat" and reason in ("unknown", "timeout")):
            key = "unknown"
        elif channel == "wechat" and reason == "allowance_exhausted":
            key = "allowance_exhausted"
        else:
            key = "failed"
        columns[key].append(channel)
    return columns


def _marker(root, name):
    # The ledger never chooses a directory or arbitrary filename.
    path = root / name
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
            return {}
        return receipts_api.read_receipt(path) or {}
    except (OSError, RecursionError):
        return {}


def channel_evidence(events, profile, root, now):
    submit = next((e for e in reversed(events) if e["event"] == "submit"), None)
    if not submit:
        return None
    delivery = submit.get("delivery")
    if not isinstance(delivery, dict):
        delivery = {}
    kind = profile.get("pipeline")
    expected = list(receipts_api.CHANNELS.get(kind, ()))
    first = _columns(expected, {c: delivery.get(c + "_sent") for c in expected},
                     delivery.get("wechat_failure_kind"))
    start = _time(events[0]["ts"])
    sent = _time(submit["ts"])
    result = dict(expected=expected, submit=first, latest=_columns(expected, {}),
                  recovered=[], submit_at=sent.isoformat(), marker_at=None, backstop_at=None,
                  slot_id=profile.get("slot_id"), marker="unknown")
    if not kind or not isinstance(delivery.get("receipt_path"), str):
        return result
    market, _, phase = profile["slot_id"].partition("-")
    name = Path(delivery["receipt_path"]).name
    # Use the producer's delivery date (not UTC log date or exchange session).
    try:
        day = datetime.strptime(name[-15:-5], "%Y-%m-%d").date() if kind != "intraday" else None
    except ValueError:
        return result
    if name != receipts_api.receipt_name(kind, market=market, phase=phase, date=day):
        return result
    if day:
        result["delivery_date"] = day.isoformat()
    if not root:
        return result
    marker = _marker(root, name)
    stamp = _time(marker.get("ts"))
    if not stamp or stamp > now:
        return result
    context = submit.get("context_id")
    if kind == "brief" and "context_id" not in marker:
        # Legacy brief markers carry no generation. Reject reused earlier versions.
        if not start <= stamp <= sent or day not in (start.date(), sent.date()):
            return result
    elif not isinstance(context, str) or not context or marker.get("context_id") != context:
        return result
    if kind == "intraday":
        beat = delivery.get("heartbeat")
        if (not isinstance(beat, dict) or not _time(beat.get("slot"))
                or marker.get("slot") != beat["slot"] or marker.get("job") != submit["job"]):
            return result
        result["heartbeat_slot"] = _time(beat["slot"]).isoformat()
    result.update(marker="matched", marker_at=stamp.isoformat())
    values = {"wechat": marker.get("sent_ok"), "telegram": marker.get("tg_ok")}
    reason = marker.get("wechat_failure_kind")
    result["marker_channels"] = _columns(expected, values, reason)
    backstop = marker.get("wechat_backstop")
    if isinstance(backstop, dict) and "wechat" in expected and values["wechat"] is not True:
        at = _time(backstop.get("at"))
        if at and stamp <= at <= now and type(backstop.get("ok")) is bool:
            result["backstop_at"] = at.isoformat()
            values["wechat"] = backstop["ok"]
            reason = None
            if backstop["ok"] and "wechat" not in first["confirmed"]:
                result["recovered"].append("wechat")
    result["latest"] = _columns(expected, values, reason)
    return result


def audit(lines, job, since, now, *, trace=False, receipts=None):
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
    try:
        contract = json.loads((ROOT / "config/cron-schedules.json").read_text())
        profile = execution_for_job(contract, {"name": job}) or {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        profile = {}
    result["channels"] = [
        channel_evidence(events, profile, receipts, now) for events in attempts.values()
    ]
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
    parser.add_argument("--receipts", type=Path, help="trusted marker directory")
    args = parser.parse_args()
    root = args.receipts
    if root is None and args.ledger.parent.parts[-2:] == ("logs", "cron-runs"):
        root = args.ledger.absolute().parents[2] / "memory" / ".tmp"
    now = datetime.now(HKT)
    slot = datetime.strptime(args.slot, "%H:%M").time()
    since = datetime.combine(now.date(), slot, HKT)
    try:
        with args.ledger.open(encoding="utf-8") as lines:
            result = audit(lines, args.job, since, now, trace=args.trace, receipts=root)
    except (OSError, UnicodeError) as exc:
        result = dict(job=args.job, slot=since.isoformat(), ok=False, error=type(exc).__name__)
    print(json.dumps(dict(result, checked=now.isoformat()), ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
