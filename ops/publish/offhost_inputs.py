#!/usr/bin/env python3
"""Publish or read one complete generation of off-host report inputs."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CHECKOUT))
sys.path.insert(0, str(CHECKOUT / "src"))
from clawock.publish import GitBranchStore  # noqa: E402
from clawock.publish.offhost_inputs import MANIFEST, PREFIX, collect, digest, entries, verify  # noqa: E402
from clawock.paths import data_root  # noqa: E402
from clawock.portfolio.integrity import require_publishable_book  # noqa: E402
from clawock.scorecard_provenance import DATA_PLANE_REF  # noqa: E402
from clawock.publish.store import write_generation  # noqa: E402
from clawock.workspace import workspace_root  # noqa: E402
from audit_batch import AUDIT_PATH, during_shared_tick, publish_audit  # noqa: E402
from publish_data_branch import BOT_EMAIL, BOT_NAME, DATA_BRANCH, credential_findings  # noqa: E402


def install(store, workspace, *, remember_source=False):
    pinned = None

    def names(commit, listed):
        nonlocal pinned
        pinned = commit
        if MANIFEST not in listed:
            raise ValueError("data-plane is missing the off-host input manifest")
        return [MANIFEST, *(PREFIX + name for name in entries(store.read(commit, MANIFEST)))]

    with TemporaryDirectory(prefix="offhost-inputs-") as temp:
        stage = Path(temp)
        store.fetch(stage, names=names, validate=verify)
        members = entries((stage / MANIFEST).read_text(encoding="utf-8"))
        write_generation({
            str(workspace / name): (stage / PREFIX / name).read_bytes().decode("utf-8")
            for name in members
        })
    if remember_source:
        subprocess.run(["git", "update-ref", DATA_PLANE_REF, pinned], cwd=store.repo,
                       check=True, capture_output=True)
    return len(members)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("publish", "install"))
    parser.add_argument("--workspace", type=Path, default=workspace_root(CHECKOUT))
    parser.add_argument("--repo", type=Path, default=CHECKOUT)
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--branch", default=DATA_BRANCH)
    parser.add_argument("--join-dashboard", action="store_true",
                        help="offer a successful audit to the concurrent dashboard tick")
    args = parser.parse_args()
    store = GitBranchStore(args.repo, args.branch, remote=args.remote,
                           author_name=BOT_NAME, author_email=BOT_EMAIL)
    try:
        if args.operation == "install":
            count = install(store, args.workspace,
                            remember_source=args.remote == "origin" and args.branch == DATA_BRANCH)
            print(f"data-plane: installed {count} verified off-host inputs")
        else:
            join_dashboard = args.join_dashboard and during_shared_tick()
            audit = {
                "version": 1,
                "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            files = {}
            try:
                files = collect(data_root(args.workspace))
            except (OSError, ValueError) as exc:
                audit.update(ok=False, reason=f"input collection failed ({type(exc).__name__})")
            else:
                book = files[PREFIX + "portfolio.json"]
                audit["portfolio_sha256"] = digest(book)
                if credential_findings(files):
                    audit.update(ok=False, reason="credential scan refused the generation")
                else:
                    try:
                        document = json.loads(book)
                    except ValueError:
                        audit.update(ok=False, reason="portfolio schema: invalid JSON")
                    else:
                        try:
                            integrity = require_publishable_book(document, workspace=args.workspace)
                            audit.update(ok=True, error_count=0, warn_count=integrity["warn_count"])
                        except ValueError as exc:
                            audit.update(ok=False, reason=str(exc))
            published = files if audit["ok"] else {}
            receipt = publish_audit(
                store, data_root(args.workspace),
                {**published, AUDIT_PATH: json.dumps(audit, sort_keys=True) + "\n"},
                join_dashboard=join_dashboard and audit["ok"])
            if not audit["ok"]:
                print("data-plane: portfolio audit failed; held the previous report inputs", file=sys.stderr)
                return 2
            print(f"data-plane: {len(files)-1} verified off-host inputs at {receipt.receipt[:12]}")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        # Avoid echoing provider URLs or owned book values into Actions logs.
        print(f"data-plane: off-host inputs failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
