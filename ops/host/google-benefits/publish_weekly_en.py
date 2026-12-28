#!/usr/bin/env python3
"""Promote a verified public weekly recap through the brief archive publisher."""
import argparse
from datetime import date
from pathlib import Path
import re
import subprocess
import sys

import weekly_en_recap as recap

ROOT = recap.ROOT
sys.path.insert(0, str(ROOT / "ops/publish"))
from publish_brief_archive import (  # noqa: E402
    BOT_EMAIL, BOT_NAME, DATA_BRANCH, REPOSITORY, GitBranchStore,
    GitHubDispatchDeployer, brief_archive, pub_briefs,
)


def article(week, source, draft, today):
    digest = recap.sha256_text(source)
    head, sep, content = draft.partition("\n---\n")
    if not sep or not {f"source_week: {week}", f"source_sha256: {digest}",
                       f'model: "{recap.DEFAULT_MODEL}"', "status: draft"} <= set(head.splitlines()):
        raise ValueError("wrong draft provenance")
    _, marker, tail = content.partition(recap.REQUIRED_HEADINGS[0])
    body = (marker + tail).strip()
    issues = recap.validate_recap_draft(body, source_markdown=source)
    # The model owns prose only. Do not execute Liquid, HTML, links or Kramdown attributes.
    if issues or re.search(r"[<>{}\[\]]|https?://", body):
        raise ValueError(f"unsafe or invalid recap: {issues}")
    return f"""---
layout: default
lang: en
locale: en_US
title: Weekly portfolio review · {week}
description: HK and US portfolio NAV, execution gaps, risks and the watchlist for {week}. English summary of the Chinese review.
source_sha256: {digest}
date: {today}
last_modified_at: {today}
---

# Weekly portfolio review · {week}

> **Scope** · AI summary of a historical account record. The watchlist describes plans at the time of the review.
>
> **Verification** · Verify figures against the Chinese original. This is not investment advice.

{body}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--week")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    subprocess.run(["git", "fetch", "--no-tags", "origin", "data-plane:refs/remotes/origin/data-plane"],
                   cwd=ROOT, check=True, timeout=90)
    git = recap._git_output
    commit = git(ROOT, "rev-parse", recap.DEFAULT_GIT_REF).strip()
    entries = brief_archive.index_entries(git(ROOT, "show", f"{commit}:{brief_archive.INDEX}"))
    week = recap.validate_week_id(args.week or max(
        m[1] for name in entries if (m := recap.WEEK_FILE_RE.fullmatch(name))))
    original = f"memory/weekly/{week}.md"
    target = f"memory/weekly/{week}-en.md"
    raw = git(ROOT, "show", f"{commit}:{original}")
    if brief_archive.fingerprint(raw) != entries[original]:
        raise ValueError("Chinese archive checksum mismatch")
    source = recap.read_public_weekly_from_git(ROOT, week, git_ref=commit)
    digest = recap.sha256_text(source)
    pending = recap.DEFAULT_OUTPUT_DIR / f"{week}.pending"
    if target in entries:
        existing = git(ROOT, "show", f"{commit}:{target}")
        if brief_archive.fingerprint(existing) != entries[target]:
            raise ValueError("English archive checksum mismatch")
        if f"source_sha256: {digest}" in existing.partition("\n---\n")[0].splitlines():
            print(f"{week} already published")
            if args.execute and pending.exists():
                deploy(week, pending)
            return
    options = ["--week", week, "--git-ref", commit, "--max-usd", "0.10"]
    if not args.execute:
        return recap.main(options)
    if recap.main(options + ["--execute"]):
        raise RuntimeError("recap generation failed")
    draft = (recap.DEFAULT_OUTPUT_DIR / f"{week}.en.md").read_text(encoding="utf-8")
    page = article(week, source, draft, date.today())
    store = GitBranchStore(ROOT, DATA_BRANCH, author_name=BOT_NAME, author_email=BOT_EMAIL)
    pending.touch()
    result = pub_briefs(store, {target: page})
    print(f"{target} receipt={result.receipt}")
    deploy(week, pending)


def deploy(week: str, pending: Path):
    print(GitHubDispatchDeployer(REPOSITORY).request(reason=f"English weekly recap {week}"))
    pending.unlink()


if __name__ == "__main__":
    sys.exit(main())
