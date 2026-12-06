#!/usr/bin/env python3
"""Append a conversation investment verdict to the decision ledger.

The decision-mind ledger (docs/decision-mind-ledger.md) freezes the mind
(bull/bear/thesis/invalidation) and emotion pressure at decision time, then
lets the existing daily settlement machinery account for it. Records written
here also carry the legacy ``condition``/``execution`` fields so the desk's
normal ``settle_decisions`` round-trip treats them like any other decision.

Usage:
  clawock record --subject 00100 --market HK --currency HKD \
    --action reject --confidence 0.65 --driven-by fundamental \
    --bull "营收 +159% YoY" --bear "资不抵债" --thesis "先活下来" \
    --invalidation "站回 340" --invalidation "缩量企稳" \
    --emotion averaging_down --note "摊本冲动被压过,忍住没加"

  # Another harness (OpenClaw / Claude Code / Codex / CLI) records its own
  # conversation verdicts into the same ledger:
  clawock record --source openclaw --subject 00100 --market HK ...
"""
from __future__ import annotations

from clawock.decision.mind_record import (  # noqa: F401  (re-export)
    ACTIONS,
    DRIVEN_BY,
    EMOTIONS,
    SOURCES,
    validate_mind_record,
)
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from clawock.decision import ledger as decision_v2

MIND_SCHEMA_VERSION = 0


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")




def build_record(args) -> dict:
    subject = {"ticker": args.subject, "market": args.market, "currency": args.currency}
    decided_at = _now_iso()
    source = getattr(args, "source", "conversation")
    mind = {
        "bull": {"summary": args.bull, "evidence": args.bull_evidence},
        "bear": {"summary": args.bear, "evidence": args.bear_evidence},
        "thesis": args.thesis,
        "invalidation": args.invalidation,
    }
    record = {
        "schema_version": MIND_SCHEMA_VERSION,
        "subject": subject,
        "decided_at": decided_at,
        "source": source,
        "action": args.action,
        "confidence": args.confidence,
        "driven_by": args.driven_by,
        "mind": mind,
        "emotion": {"pressure": args.emotion, "note": args.note},
        # Legacy-compatible fields so daily settlement round-trips process this
        # record like any other decision (docs/decision-mind-ledger.md).
        "condition": {"description": args.invalidation[0] if args.invalidation else "",
                      "price": None, "type": "manual"},
        # A no-op verdict (reject/hold/watch/abstain) is "executed" when it is
        # respected — no order was placed, which is the decision itself. Order
        # actions start unknown until marked via `clawock mark-followed`.
        "execution": {
            "status": "followed" if args.action in {"reject", "hold", "watch", "abstain"} else "unknown",
            "source": source, "detected_at": None,
        },
        "accounting": {
            "trigger": {"status": "pending", "condition": args.invalidation[0] if args.invalidation else ""},
            "execution": {"executed": None},
            "outcome": {"grade": "pending"},
        },
    }
    identity = json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    record["decision_id"] = "dec-" + decision_v2._stable_id("mind", identity, size=12)
    return record


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="clawock record")
    ap.add_argument("--ledger", type=Path, default=decision_v2.ledger_path(),
                    help="decisions.jsonl path (default: the workspace ledger)")
    ap.add_argument("--source", default="conversation", choices=sorted(SOURCES),
                    help="which harness produced this verdict (conversation=DSH)")
    ap.add_argument("--subject", required=True, help="ticker, e.g. 00100")
    ap.add_argument("--market", default="HK", help="market, e.g. HK or US")
    ap.add_argument("--currency", default="HKD", help="quote currency")
    ap.add_argument("--action", required=True, choices=sorted(ACTIONS))
    ap.add_argument("--confidence", type=float, required=True)
    ap.add_argument("--driven-by", default="mixed", choices=sorted(DRIVEN_BY))
    ap.add_argument("--bull", required=True, help="supporting case summary")
    ap.add_argument("--bear", required=True, help="opposing case summary (mandatory)")
    ap.add_argument("--bull-evidence", action="append", default=[])
    ap.add_argument("--bear-evidence", action="append", default=[])
    ap.add_argument("--thesis", default="")
    ap.add_argument("--invalidation", action="append", required=True,
                    help="observable falsification condition; repeatable")
    ap.add_argument("--emotion", default="calm", choices=sorted(EMOTIONS))
    ap.add_argument("--note", default="")
    args = ap.parse_args(argv)

    record = build_record(args)
    issues = validate_mind_record(record)
    if issues:
        for issue in issues:
            print(f"record rejected: {issue}", file=sys.stderr)
        return 1

    with decision_v2.ledger_lock(args.ledger):
        rows = decision_v2.load_decisions(args.ledger)
        if any(row.get("decision_id") == record["decision_id"] for row in rows):
            print(f"record rejected: decision ID {record['decision_id']} already exists", file=sys.stderr)
            return 1
        rows.append(record)
        decision_v2.write_decisions(rows, args.ledger)
    print(json.dumps(record, ensure_ascii=False, indent=2))
    print(f"appended {record['decision_id']} ({len(rows)} total)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
