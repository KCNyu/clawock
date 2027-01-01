"""Read-only desk skill inventory. A reference never proves runtime use."""

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from clawock import scheduling

HOST = Path("ops/host")
# Markdown targets plus literal paths in instructions and rendered payloads.
LITERAL = re.compile(
    r"(?:skills/|(?:\.\./)+|references/|examples/|assets/|evals/|scripts/)"
    r"[\w./-]+\.(?:md|py|sh|json|mjs)\b"
)
LINK = re.compile(r"\]\(([^\s)#]+)(?:#[^)]*)?\)")


def targets(source, text):
    base = source.parent
    if "references" in source.parts:
        base = Path(*source.parts[: source.parts.index("references")])
    un_fenced = re.sub(r"```.*?```", "", text, flags=re.S)
    prose = re.sub(r"(`+).*?\1", "", un_fenced)
    for raw in set(LITERAL.findall(un_fenced)) | set(LINK.findall(prose)):
        if "://" in raw or raw.startswith("/"):
            continue
        path = Path(raw)
        if raw.startswith("skills/shared-memory/"):
            yield HOST / path.relative_to("skills")
        elif raw.startswith("skills/"):
            yield path
        elif raw.startswith("assets/data/"):
            continue  # generated dashboard output
        elif raw.startswith(
            ("references/", "scripts/", "assets/", "evals/", "examples/")
        ):
            yield base / path
        elif source.suffix == ".md":
            yield source.parent / path


def consumers(root):
    schedule = Path("config/cron-schedules.json")
    contract = scheduling.load_contract(root / schedule)
    for job in contract["jobs"]:
        body = scheduling.render_payload_message(contract, job) or ""
        profile = contract["payload_profiles"].get(job.get("payload_profile"), {})
        source = Path(profile.get("message_template", schedule))
        yield source, body
        for doc in profile.get("required_documents", {}):
            yield schedule, doc
        skill = job.get("payload_vars", {}).get("skill")
        if skill:
            yield schedule, f"skills/{skill}/SKILL.md"

    patrol = HOST / "clawock-patrol"
    dispatch = HOST / "agent-dispatch"
    rotation = (root / patrol / "rotation").read_text()
    active = set(re.sub(r"#.*", "", rotation).split())
    axes = patrol / "axes.tsv"
    for line in (root / axes).read_text().splitlines():
        if line.partition("\t")[0] in active:
            yield axes, line
    for source in [
        HOST / "patrol.sh",
        patrol / "round-prompt.md",
        dispatch / "dispatch.sh",
        dispatch / "run-agent.sh",
        *(p.relative_to(root) for p in (root / dispatch / "templates").glob("*.md")),
        Path("src/clawock/reporting/morning.py"),
        Path("src/clawock/automation/brief_fallback.py"),
    ]:
        if (root / source).is_file():
            body = (root / source).read_text()
            yield source, body
            if source.suffix == ".py":
                for match in re.findall(r"skills/([a-z0-9][a-z0-9_-]*)", body):
                    if (root / "skills" / match / "SKILL.md").is_file():
                        yield source, f"skills/{match}/SKILL.md"


def ledger_catalog(contract):
    """Use only basenames under the caller's directory, never live absolute paths."""
    ledgers = {}
    for job in contract["jobs"]:
        spec = scheduling.execution_for_job(contract, job)
        if not spec or spec["runner"] != "host":
            continue
        filename = Path(spec.get("ledger") or f"{spec['slot_id']}.jsonl").name
        if not filename.endswith(".jsonl") or filename in ledgers:
            raise ValueError("invalid or ambiguous cron ledger basename")
        if spec["pipeline"] == "brief":
            catalog = "daily-deep-brief"
        else:
            catalog = job.get("payload_vars", {}).get("skill") or f"{job['market']}-stock-analysis"
        ledgers[filename] = catalog
    return ledgers


def collect_activity(cron_runs_dir: Path) -> dict:
    """Report ledger bounds, without assuming continuous coverage or skill reads."""
    activity = {}
    contract = scheduling.load_contract(ROOT / "config/cron-schedules.json")
    for filename, catalog in ledger_catalog(contract).items():
        path = cron_runs_dir / filename
        if path.is_symlink() or not path.is_file():
            continue
        with path.open(encoding="utf-8", errors="replace") as ledger:
            for line in ledger:
                try:
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        continue
                    raw = row.get("ts") or row.get("started_at") or row.get("date")
                    stamp = datetime.fromisoformat(raw)
                    if stamp.tzinfo:
                        stamp = stamp.astimezone(timezone.utc)
                except (TypeError, ValueError, OverflowError):
                    continue
                day = stamp.date().isoformat()
                bounds = activity.setdefault(
                    filename, {"catalog": catalog, "first": day, "last": day}
                )
                bounds["first"] = min(bounds["first"], day)
                bounds["last"] = max(bounds["last"], day)
    return activity


def _protection_reasons(entry: str, entry_dir: str, lock: dict, sources: set[str]) -> list[str]:
    reasons = []
    if entry == str(HOST / "shared-memory/SKILL.md"):
        reasons.append("host_shared_memory")
    if entry_dir in lock:
        reasons.append("store_lock")
    if any(s.startswith("config/cron-") for s in sources):
        reasons.append("cron")
    if any(s == "ops/host/patrol.sh" or s.startswith("ops/host/clawock-patrol/") for s in sources):
        reasons.append("patrol")
    if any(s.startswith("ops/host/agent-dispatch/") for s in sources):
        reasons.append("dispatch")
    if any(s.startswith("src/clawock/") for s in sources):
        reasons.append("code")
    if entry.startswith("skills/"):
        reasons.append("desk_entry")
    return sorted(set(reasons))


def usage_status(name, evidence, today):
    if name not in evidence:
        return "unknown"
    row = evidence[name]
    start = date.fromisoformat(row["since"])
    last = date.fromisoformat(row.get("last") or row["since"])
    if not start <= last <= today or row["through"] != today.isoformat():
        return "unknown"
    if (today - last).days >= 90:
        return "no evidence in 90 days"
    return "observed" if row.get("last") else "short window"


def audit(root=ROOT, evidence=None):
    root = root.resolve()
    skills = root / "skills"
    inventory = {}
    edges = defaultdict(set)
    paragraphs = defaultdict(set)
    missing = set()
    broken = set()
    lock = json.loads((skills / ".skills_store_lock.json").read_text())["skills"]
    directories = {
        p.name
        for p in skills.iterdir()
        if p.is_dir() and not p.name.startswith(("_", "."))
    }
    manifest = json.loads((root / "src/clawock/context/manifest.json").read_text())
    entries = [
        Path(manifest["skills"]["body_pattern"].format(name=n))
        for n in directories | set(lock)
    ]
    entries.append(HOST / "shared-memory/SKILL.md")
    for entry in sorted(entries):
        body = (root / entry).read_text() if (root / entry).is_file() else ""
        front = body.split("---\n", 2)
        fields = (
            dict(re.findall(r"^(name|description):[ \t]*(.+)$", front[1], re.M))
            if len(front) == 3 and not front[0]
            else {}
        )
        if (
            not fields.get("name")
            or not fields.get("description")
            or not front[-1].strip()
        ):
            missing.add(str(entry))
        name = fields.get("name", entry.parent.name)
        inventory[str(entry)] = {
            "catalog": name,
            "protected": True,
            "usage": usage_status(name, evidence or {}, date.today()),
        }

    def scan(source, body):
        for target in targets(source, body):
            path = (root / target).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                broken.add(f"{source} -> {target}")
                continue
            edges[str(path.relative_to(root))].add(str(source))

    for source, body in consumers(root):
        scan(source, body)
    for directory in [skills, root / HOST / "shared-memory"]:
        for path in sorted(directory.rglob("*.md")):
            source = path.relative_to(root)
            body = path.read_text()
            scan(source, body)
            line = 1
            for paragraph in body.split("\n\n"):
                rule = " ".join(paragraph.split())
                if len(rule) >= 100 and not rule.startswith(("#", "```")):
                    paragraphs[rule].add(f"{source}:{line}")
                line += paragraph.count("\n") + 2
    for entry_str, item in inventory.items():
        entry_dir = Path(entry_str).parent.name
        reasons = _protection_reasons(entry_str, entry_dir, lock, edges.get(entry_str, set()))
        item["protection_reasons"] = reasons
        item["protected"] = bool(reasons)
    return {
        "entries": inventory,
        "protected_references": {k: sorted(v) for k, v in sorted(edges.items())},
        "missing": sorted(missing),
        "broken": sorted(broken),
        "duplicate_candidates": [
            sorted(paths) for paths in paragraphs.values() if len(paths) > 1
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--usage", type=Path, help="local per-skill observation windows"
    )
    parser.add_argument(
        "--cron-runs", type=Path, help="report ledger activity separately from skill reads"
    )
    args = parser.parse_args(argv)
    evidence = json.loads(args.usage.read_text()) if args.usage else {}
    report = audit(evidence=evidence)
    if args.cron_runs:
        report["cron_activity"] = collect_activity(args.cron_runs)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
