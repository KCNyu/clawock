#!/usr/bin/env python3
"""Install the frozen public regression book in an ephemeral CI checkout."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[2]
# Historical public snapshot for reproducible verification of the split.
# Runtime jobs use data-plane and never use this reference.
REFERENCE = "844c62bb46a9321b3ac97beaa965459beb56fac7"


# Denylist of instance files, not the active injection list. BOOTSTRAP.md stays
# here so a retired first-run file cannot be reintroduced into the product index.
CONTEXT_FILES = frozenset({
    "AGENTS.md", "BOOTSTRAP.md", "CLAUDE.md", "DREAMS.md", "HEARTBEAT.md",
    "IDENTITY.md", "INVESTMENT_SOP.md", "MEMORY.md", "SOUL.md", "TOOLS.md", "USER.md",
    "docs/reference/desk-cron.md", "docs/reference/desk-interactive.md",
    "docs/operations/openclaw-frozen-build.md",
    "docs/operations/cron-schedules.md",
    "docs/operations/dreaming-review.md",
    "docs/operations/skills-store-policy.md",
})


def runtime_input(name: str) -> bool:
    if name in {"portfolio.json", "logs/dashboard_build_status.json"}:
        return True
    if name == "assets/data" or name.startswith("assets/data/"):
        return True
    return (
        name.startswith("memory/")
        and not name in {"memory/earnings/README.md", "memory/entry-gates/README.md", "memory/theses/README.md"}
    )


def main():
    tracked = subprocess.check_output(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
    ).decode().split("\0")
    unexpected = [name for name in tracked if name in CONTEXT_FILES or runtime_input(name)]
    if unexpected:
        raise SystemExit("Runtime files tracked in the product tree:\n" + "\n".join(unexpected))
    if (ROOT / "portfolio.json").is_file():
        return
    have = subprocess.run(["git", "cat-file", "-e", REFERENCE], cwd=ROOT, capture_output=True)
    if have.returncode:
        subprocess.run(["git", "fetch", "--no-tags", "--depth=1", "origin", REFERENCE],
                       cwd=ROOT, check=True)
    with subprocess.Popen(
        ["git", "archive", REFERENCE, "portfolio.json", "assets/data", "memory", "logs"],
        cwd=ROOT, stdout=subprocess.PIPE,
    ) as process:
        with tarfile.open(fileobj=process.stdout, mode="r|*") as archive:
            for member in archive:
                if not member.isfile() or not runtime_input(member.name):
                    continue
                path = ROOT / member.name
                if not path.resolve().is_relative_to(ROOT):
                    raise ValueError("reference artifact outside checkout")
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as source, path.open("xb") as target:
                    shutil.copyfileobj(source, target)
        if process.wait():
            raise RuntimeError("cannot materialize the reference workspace")
    print("installed the frozen public reference book")


if __name__ == "__main__":
    main()
