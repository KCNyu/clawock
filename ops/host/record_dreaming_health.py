#!/usr/bin/env python3
"""Measure private review queues and write only counts for cron health."""
import argparse
from datetime import date
import json
from pathlib import Path
import sys

_CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_CHECKOUT))
sys.path.insert(0, str(_CHECKOUT / "src"))

import promote_dreaming as promotion  # noqa: E402
import review_dreaming_llm as ranking  # noqa: E402
import review_narrative_llm as narrative  # noqa: E402
from clawock.automation import dreaming_health  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("store", type=Path)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("status", choices=dreaming_health.STATUSES)
    parser.add_argument("failed_stages", type=int)
    args = parser.parse_args()
    gate = ranking.gate
    day = args.day.isoformat()
    path = args.workspace / dreaming_health.RECEIPT
    history = dreaming_health.validate(narrative.gate.load_json(path, {}))
    counts = dict.fromkeys(dreaming_health.COUNTS, 0)
    counts["failed_stages"] = args.failed_stages
    try:
        _, ranking_rows = ranking.load_candidates(args.workspace, args.store)
        ranking_pending = [row["nominated_on"] for row in ranking_rows if row["decision"] == "pending"]
        narrative_rows = narrative.pending_entries(args.workspace, args.store)
        dates = ranking_pending + [row["day"] for row in narrative_rows]
        _, _, approvals, rejections, _ = promotion.load_inputs(args.workspace)
        private = args.workspace / "memory/.dreams"
        narrative_state = narrative.gate.load_json(private / narrative.STATE, {})
        counts.update(
            ranking_pending=len(ranking_pending),
            narrative_pending=len(narrative_rows),
            expired_pending_approvals=sum("expired_review" in row["reasons"] for row in ranking_rows),
            oldest_pending_days=max(0, (args.day - date.fromisoformat(min(dates, default=day))).days),
            approved=sum(r["reviewed_on"] == day and r["sha256"] != rejections.get(key, {}).get("sha256")
                         for key, r in approvals.items()) + sum(
                r.get("reviewed_on") == day and r.get("status") != "rejected" for r in narrative_state.values()),
            rejected=sum(r["reviewed_on"] == day for r in rejections.values()) + sum(
                r.get("reviewed_on") == day and r.get("status") == "rejected" for r in narrative_state.values()),
        )
    except (OSError, ValueError, TypeError, KeyError, promotion.PromotionError) as exc:
        print(f"dreaming-review: queue metrics unavailable ({type(exc).__name__})", file=sys.stderr)
        counts["failed_stages"] += 1
        args.status = "failed"
    history[day] = {"status": args.status, **counts}
    history = dict(sorted(history.items())[-8:])
    dreaming_health.validate(history)
    gate.atomic_write(path, json.dumps(history, sort_keys=True) + "\n", True)
    return int(args.status == "failed" and args.failed_stages == 0)


if __name__ == "__main__":
    raise SystemExit(main())
