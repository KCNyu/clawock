#!/usr/bin/env python3
"""Record execution ground truth in the v2 decision ledger.

Usage:
  clawock mark-followed DECISION_ID [--no]
  clawock mark-followed --list
"""
import argparse

from clawock.decision import ledger as decision_v2


def main(argv=None):
    ap = argparse.ArgumentParser(prog="clawock mark-followed")
    ap.add_argument("decision_id", nargs="?")
    ap.add_argument("--no", action="store_true", help="mark not_followed")
    ap.add_argument("--list", action="store_true", help="list unknown triggered decisions")
    args = ap.parse_args(argv)
    path = decision_v2.ledger_path()
    if args.list:
        for d in decision_v2.load_decisions(path):
            if (d.get("execution") or {}).get("status") == "unknown" and (d.get("evaluation") or {}).get("triggered") is True:
                print(d["decision_id"], d["plan_date"], d["ticker"], d["strategy_id"], d["action"])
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
