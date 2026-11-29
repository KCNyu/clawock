#!/usr/bin/env python3
"""Build an external desk workspace from existing runtime files.

The checkout remains the source of code and configuration. The new workspace
owns the writable book, reports, snapshots and assets. An existing destination
is refused so this preparation cannot overwrite a running desk.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import shutil

CODE = ("src", "ops", "config", "site", "skills", "docs", "examples", "pyproject.toml")
BOOTSTRAP = ("AGENTS.md", "BOOTSTRAP.md", "SOUL.md", "IDENTITY.md", "USER.md",
             "TOOLS.md", "HEARTBEAT.md", "MEMORY.md", "DREAMS.md", "INVESTMENT_SOP.md")
RUNTIME = ("portfolio.json", "memory", "assets/data", "logs", ".cache", ".data-plane.cache")


def build(checkout: Path, workspace: Path) -> None:
    checkout = checkout.resolve()
    workspace = workspace.absolute()
    if workspace.resolve().is_relative_to(checkout) or checkout.is_relative_to(workspace.resolve()):
        raise ValueError("runtime workspace and checkout must be separate trees")
    if not (checkout / "portfolio.json").is_file() or not (checkout / "src/clawock/cli.py").is_file():
        raise ValueError("source must be a prepared clawock desk")
    workspace.mkdir(mode=0o700)
    for name in CODE + BOOTSTRAP + (".api_keys", ".git"):
        source = checkout / name
        if source.exists():
            (workspace / name).symlink_to(source, target_is_directory=source.is_dir())
    for name in RUNTIME:
        source, target = checkout / name, workspace / name
        if not source.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, symlinks=True)
        else:
            shutil.copy2(source, target)
    before = hashlib.sha256((checkout / "portfolio.json").read_bytes()).digest()
    after = hashlib.sha256((workspace / "portfolio.json").read_bytes()).digest()
    if before != after:
        raise ValueError("portfolio changed during copy; prepare again from a stable source")
    print("external workspace staged and book bytes verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    build(args.checkout, args.workspace)


if __name__ == "__main__":
    main()
