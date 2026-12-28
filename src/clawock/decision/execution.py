#!/usr/bin/env python3
"""Record execution ground truth in the v2 decision ledger.

Usage:
  clawock mark-followed DECISION_ID [--no]
  clawock mark-followed --decline-swap CUT_ID ADD_ID
  clawock mark-followed --list
"""
import argparse
from datetime import datetime, timezone

from clawock.decision import ledger as decision_v2


def _decline_swap(rows, ids):
    """Only an explicit refusal of both legs can close a proposed swap."""
    pair = [row for row in rows if row.get("decision_id") in ids]
    keys = ("plan_date", "leg", "decision_group_id")
    if len(pair) != 2 or {r["decision_id"] for r in pair} != set(ids):
        raise SystemExit("expected two distinct decision IDs")
    cut, add = sorted(pair, key=lambda row: ids.index(row["decision_id"]))
    if (cut.get("action") != "cut" or add.get("action") != "add_only_on_trigger"
            or not all(cut.get(k) and cut[k] == add.get(k) for k in keys)
            or cut.get("ticker") == add.get("ticker")
            or sum(all(r.get(k) == cut[k] for k in keys) for r in rows) != 2
            or any(r.get("driven_by") != "risk_rule"
                   or (r.get("evaluation") or {}).get("status") != "pending"
                   or (r.get("execution") or {}).get("status") != "unknown" for r in pair)):
        raise SystemExit("expected one pending risk swap with both executions unknown")
    timestamp = datetime.now(timezone.utc).isoformat()
    for row in pair:
        row["execution"] = {"status": "not_followed", "source": "manual",
                            "detected_at": timestamp}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="clawock mark-followed")
    ap.add_argument("decision_id", nargs="?")
    ap.add_argument("--no", action="store_true", help="mark not_followed")
    ap.add_argument("--list", action="store_true", help="list unknown triggered decisions")
    ap.add_argument("--decline-swap", nargs=2, metavar=("CUT_ID", "ADD_ID"),
                    help="record an explicitly declined risk swap in one ledger write")
    args = ap.parse_args(argv)
    if args.decline_swap and (args.decision_id or args.no or args.list):
        ap.error("--decline-swap must be used alone")
    path = decision_v2.ledger_path()
    if args.list:
        for d in decision_v2.load_decisions(path):
            if (d.get("execution") or {}).get("status") == "unknown" and (d.get("evaluation") or {}).get("triggered") is True:
                print(d["decision_id"], d["plan_date"], d["ticker"], d["strategy_id"], d["action"])
        return
    if args.decline_swap:
        with decision_v2.ledger_lock(path):
            rows = decision_v2.load_decisions(path)
            _decline_swap(rows, args.decline_swap)
            decision_v2.write_decisions(rows, path)
        print(*args.decline_swap, "not_followed")
        return
    if not args.decision_id:
        ap.error("DECISION_ID is required unless --list is used")
    # Load inside the lock: a copy read before a cron's settle and written after
    # it would silently drop that settle (#1482).
    with decision_v2.ledger_lock(path):
        rows = decision_v2.load_decisions(path)
        found = False
        for d in rows:
            if d.get("decision_id") == args.decision_id:
                d["execution"] = {"status": "not_followed" if args.no else "followed",
                                  "source": "manual", "detected_at": None}
                found = True
                break
        if not found:
            raise SystemExit(f"decision not found: {args.decision_id}")
        decision_v2.write_decisions(rows, path)
    print(f"{args.decision_id}: {'not_followed' if args.no else 'followed'}")


if __name__ == "__main__":
    main()
