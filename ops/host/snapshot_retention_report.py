#!/usr/bin/env python3
"""Inventory local scorecard and proposal inputs for a reviewed cold archive."""
import argparse
from collections import defaultdict
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

BUCKETS = {"scorecard-inputs": "jsonl", "proposal-inputs": "json"}
REFERENCE = re.compile(rb'(?:^|/)\b(scorecard-inputs/[a-f0-9]{64}\.jsonl|'
                       rb'proposal-inputs/[a-f0-9]{64}\.json)\b', re.MULTILINE)
REFERENCE_DIRS = ("memory", "assets/data", "tmp", "reports")
TEXT_SUFFIXES = {".json", ".jsonl", ".md", ".txt"}


def reference_paths(root):
    for directory in REFERENCE_DIRS:
        for path in (root / directory).rglob("*"):
            relative = path.relative_to(root)
            if (path.suffix in TEXT_SUFFIXES and not set(relative.parts) & BUCKETS.keys()
                    and not path.is_symlink() and path.is_file()):
                yield relative


def inventory(roots, cutoff):
    references = defaultdict(list)
    for name, root in roots.items():
        for relative in reference_paths(root):
            payload = (root / relative).read_bytes()
            for ref in set(REFERENCE.findall(payload)):
                references[f'memory/{ref.decode()}'].append(f"{name}/{relative}")

    files = []
    for name, root in roots.items():
        for bucket, suffix in BUCKETS.items():
            for path in sorted((root / "memory" / bucket).glob("*")):
                relative = path.relative_to(root).as_posix()
                stat = path.lstat()
                pins = sorted(references[relative])
                action = "archive_candidate"
                if path.is_symlink() or not path.is_file() or not re.fullmatch(rf'[a-f0-9]{{64}}\.{suffix}', path.name):
                    action = "unrecognized_keep"
                elif stat.st_mtime >= cutoff.timestamp():
                    action = "recent_keep"
                elif pins:
                    action = "referenced_keep"
                files.append({"root": name, "path": relative, "bytes": stat.st_size,
                              "mtime_ns": stat.st_mtime_ns, "action": action, "references": pins})
    return {"cutoff": cutoff.isoformat(), "files": files}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    args = parser.parse_args()
    roots = {"checkout": args.checkout.resolve(strict=True)}
    runtime = args.runtime.resolve(strict=True)
    if runtime != roots["checkout"]:
        roots["runtime"] = runtime
    cutoff = (datetime.now(ZoneInfo("Asia/Hong_Kong")).replace(hour=0, minute=0, second=0, microsecond=0)
              - timedelta(days=30))
    print(json.dumps(inventory(roots, cutoff), indent=2))


if __name__ == "__main__":
    main()
