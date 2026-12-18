"""Emit JSONL for offline semantic review. Never send drafts or call a model."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from clawock import prose_claims, research_records
from clawock.decision.plans import plan_holds
from clawock.harness.validation import line_catalog, unbound_action_lines


def inspect_packet(path, reviews):
    ctx = json.loads((path.parent / "context.json").read_text())
    research = path.parent / "research.json"
    if research.is_file():
        ctx = research_records.merge(ctx, research_records.load(research))
    held = plan_holds(ctx.get("plan_context"))
    catalog = line_catalog(ctx)
    tokens = {entry["token"]: name for name, entry in catalog.items()}
    allowed = {entry["token"][2:-2] for entry in catalog.values()}
    for number, raw in enumerate(path.read_text().splitlines(), 1):
        if not raw.strip():
            continue
        renderer = prose_claims.ClaimRenderer(ctx, plan_holds=held)
        if path.name.startswith("intraday-prose-") and raw.startswith("下一触发："):
            line = renderer.triggers(raw, "下一触发：")
            if line and not renderer.blocking_issues:
                renderer.action_lines.append(line)
        else:
            line = renderer.render(raw, "audit")
        key = hashlib.sha256(json.dumps([path.parent.name, number, raw]).encode()).hexdigest()
        declared = tokens.get(raw.strip().removesuffix("。").rstrip())
        uncovered = sorted({t for _, t, _ in unbound_action_lines(line, ctx, renderer.action_lines)})
        # An independent reviewer labels the original line with zero or more
        # catalog IDs. Missing review is unknown, never a clean semantic verdict.
        labels = reviews.get(key)
        findings = []
        invalid = [token for token in prose_claims.TOKEN.findall(raw)
                   if prose_claims.line_mode(token)
                   and token not in allowed]
        if invalid:
            findings.append("invalid_declaration")
        if uncovered:
            findings.append("unbound_mention")
        if renderer.blocking_issues:
            findings.append("invalid_reference")
        if labels is None:
            findings.append("review_pending")
        else:
            if not isinstance(labels, list) or not all(isinstance(i, str) for i in labels):
                raise ValueError(key)
            if set(labels) - catalog.keys():
                findings.append("ledger_conflict")
            if set(labels) - {declared}:
                findings.append("undeclared_action")
            if declared and declared not in labels:
                findings.append("declaration_mismatch")
        yield dict(packet=path.parent.name, date=ctx.get("date"), line=number, key=key,
                   source=raw, text=line, declaration=declared, receipts=renderer.action_lines,
                   uncovered=uncovered, issues=renderer.issues, findings=findings,
                   choices={k: v["display"] for k, v in catalog.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packets", type=Path)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    reviews = json.loads(args.reviews.read_text()) if args.reviews else {}
    paths = sorted([*args.packets.glob("*/report-prose.md"), *args.packets.glob("*/intraday-prose-*.md")])
    if not paths:
        parser.error("no retained prose")
    for path in paths:
        for row in inspect_packet(path, reviews):
            print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
