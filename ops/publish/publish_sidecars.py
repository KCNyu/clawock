#!/usr/bin/env python3
"""Update explicitly selected public data-plane sidecars."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CHECKOUT))
sys.path.insert(0, str(CHECKOUT / "src"))
from clawock.publish import GitBranchStore, GitHubDispatchDeployer  # noqa: E402
from clawock.publish.sidecars import published_brief_version, published_sidecar  # noqa: E402
from clawock.workspace import workspace_root  # noqa: E402
from publish_data_branch import BOT_EMAIL, BOT_NAME, DATA_BRANCH, REPOSITORY, credential_findings  # noqa: E402


def selected_files(root, requests):
    files = {}
    for name in requests:
        target = root / name
        if not target.is_relative_to(root) or not target.resolve().is_relative_to(root.resolve()):
            raise ValueError("sidecar path is outside the workspace")
        candidates = sorted(target.rglob("*")) if target.is_dir() else [target]
        for path in candidates:
            if path.is_dir():
                continue
            relative = path.relative_to(root).as_posix()
            if path.is_symlink() or not (published_sidecar(relative) or published_brief_version(relative)):
                raise ValueError(f"unsupported sidecar path: {relative}")
            files[relative] = path.read_bytes().decode("utf-8")
    if not files:
        raise ValueError("no sidecar files selected")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=workspace_root(CHECKOUT))
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--deploy", action="store_true")
    parser.add_argument("message")
    parser.add_argument("paths", nargs="+")
    args = parser.parse_args()
    try:
        files = selected_files(args.workspace, args.paths)
        if credential_findings(files):
            raise ValueError("credential check refused the sidecar generation")
        store = GitBranchStore(CHECKOUT, DATA_BRANCH, remote=args.remote,
                               author_name=BOT_NAME, author_email=BOT_EMAIL)
        result = store.publish(files, label=args.message, overlay=True)
        if args.deploy and result.changed:
            GitHubDispatchDeployer(REPOSITORY).request(reason=f"data-plane {result.receipt[:12]}")
        print(f"data-plane: verified {len(files)} sidecars at {result.receipt[:12]}")
        if output := os.environ.get("GITHUB_OUTPUT"):
            with Path(output).open("a", encoding="utf-8") as handle:
                handle.write(f"committed={str(result.changed).lower()}\n")
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"data-plane: sidecar publication failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
