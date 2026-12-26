#!/usr/bin/env python3
"""Guard site/assets/dashboard.gif against redundant rewrites on README refresh.

The README tab-cycle GIF (~4.3 MB) bloats repository history whenever a refresh
run re-encodes it without any dashboard visual change. This helper is the single
source of truth shared by:

1. `.github/workflows/screenshot-refresh.yml` — compares git blob hashes of
   `site/assets/css/dashboard.css` and `site/assets/js/dashboard.*.js` at HEAD
   against the last commit that updated `site/assets/dashboard.gif`. When none
   changed, GIF capture/assembly/staging are skipped and the existing GIF is
   kept verbatim.
2. `.github/workflows/screenshot-refresh.yml` (`--check-working-tree`) — fails
   loudly before commit if a non-visual refresh modified `site/assets/dashboard.gif`.
3. `.github/workflows/ci.yml` (`--check-range`) — fails CI if any commit in the
   evaluated range changes the `site/assets/dashboard.gif` blob without a visual
   input change since the prior GIF commit.
"""
from __future__ import annotations

import argparse
import fnmatch
import subprocess
import sys
from pathlib import Path

GIF_PATH = "site/assets/dashboard.gif"
VISUAL_CSS_PATH = "site/assets/css/dashboard.css"
VISUAL_JS_GLOB = "site/assets/js/dashboard.*.js"


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=check,
    )


def _is_visual_input(path: str) -> bool:
    return path == VISUAL_CSS_PATH or fnmatch.fnmatchcase(path, VISUAL_JS_GLOB)


def visual_input_blobs(repo: Path, rev: str = "HEAD") -> dict[str, str]:
    """Return sorted {path: git_blob_sha} for dashboard CSS and dashboard.*.js at rev."""
    res = _git(
        repo,
        "ls-tree",
        "-r",
        rev,
        "--",
        VISUAL_CSS_PATH,
        "site/assets/js",
        check=False,
    )
    if res.returncode != 0:
        return {}
    blobs: dict[str, str] = {}
    for line in res.stdout.splitlines():
        if "\t" not in line:
            continue
        meta, path = line.split("\t", 1)
        parts = meta.split()
        if len(parts) >= 3 and parts[1] == "blob" and _is_visual_input(path):
            blobs[path] = parts[2]
    return dict(sorted(blobs.items()))


def blob_sha(repo: Path, rev: str, path: str = GIF_PATH) -> str | None:
    """Return the git blob SHA of path at rev, or None if absent."""
    res = _git(repo, "rev-parse", f"{rev}:{path}", check=False)
    if res.returncode != 0:
        return None
    sha = res.stdout.strip()
    return sha or None


def working_tree_blob_sha(repo: Path, path: str = GIF_PATH) -> str | None:
    """Return the git blob hash of the file currently on disk, or None if missing."""
    target = repo / path
    if not target.is_file():
        return None
    res = _git(repo, "hash-object", str(target), check=True)
    return res.stdout.strip()


def last_gif_commit(repo: Path, rev: str = "HEAD") -> str | None:
    """Return the most recent commit at or before rev that touched site/assets/dashboard.gif."""
    res = _git(repo, "log", "-1", "--format=%H", rev, "--", GIF_PATH, check=False)
    if res.returncode != 0:
        return None
    sha = res.stdout.strip()
    return sha or None


def visual_inputs_changed_since_last_gif(
    repo: Path, rev: str = "HEAD"
) -> tuple[bool, dict[str, object]]:
    """Compare dashboard visual input blobs at rev against the last GIF commit."""
    prev_commit = last_gif_commit(repo, rev)
    cur_blobs = visual_input_blobs(repo, rev)
    if prev_commit is None:
        return True, {
            "last_gif_commit": "",
            "changed_files": sorted(cur_blobs),
            "prev_blobs": {},
            "cur_blobs": cur_blobs,
            "reason": "no_prior_gif_commit",
        }
    prev_blobs = visual_input_blobs(repo, prev_commit)
    changed = sorted(
        path
        for path in (prev_blobs.keys() | cur_blobs.keys())
        if prev_blobs.get(path) != cur_blobs.get(path)
    )
    return bool(changed), {
        "last_gif_commit": prev_commit,
        "changed_files": changed,
        "prev_blobs": prev_blobs,
        "cur_blobs": cur_blobs,
        "reason": "visual_inputs_changed" if changed else "visual_inputs_unchanged",
    }


def check_working_tree(repo: Path, rev: str = "HEAD") -> list[str]:
    """Return violations if the working tree modified dashboard.gif without visual input changes."""
    should_refresh, info = visual_inputs_changed_since_last_gif(repo, rev)
    if should_refresh:
        return []
    head_gif = blob_sha(repo, rev, GIF_PATH)
    disk_gif = working_tree_blob_sha(repo, GIF_PATH)
    if disk_gif != head_gif:
        return [
            f"{GIF_PATH} working-tree blob ({disk_gif}) differs from {rev} ({head_gif}) "
            f"even though dashboard visual inputs have not changed since "
            f"{info['last_gif_commit']}"
        ]
    return []


def _parent_commit(repo: Path, commit: str) -> str | None:
    res = _git(repo, "rev-parse", "--verify", f"{commit}^1", check=False)
    if res.returncode != 0:
        return None
    sha = res.stdout.strip()
    return sha or None


def check_commit_range(repo: Path, base: str, head: str = "HEAD") -> list[str]:
    """Return violations for any commit in base..head that rewrites dashboard.gif
    without a change in dashboard.css or dashboard.*.js since the prior GIF commit."""
    zero = "0" * 40
    if base and base != zero:
        valid_base = _git(repo, "cat-file", "-e", f"{base}^{{commit}}", check=False).returncode == 0
    else:
        valid_base = False

    if valid_base:
        rev_spec = f"{base}..{head}"
        res = _git(repo, "rev-list", "--reverse", rev_spec, "--", GIF_PATH, check=False)
        commits = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    else:
        resolved = _git(repo, "rev-parse", "--verify", f"{head}^{{commit}}", check=False)
        if resolved.returncode != 0:
            return []
        head_sha = resolved.stdout.strip()
        diff_res = _git(
            repo, "diff-tree", "--no-commit-id", "--name-only", "-r", head_sha, "--", GIF_PATH,
            check=False,
        )
        commits = [head_sha] if GIF_PATH in diff_res.stdout.splitlines() else []

    violations: list[str] = []
    for commit in commits:
        parent = _parent_commit(repo, commit)
        if parent is None:
            continue
        before_gif = blob_sha(repo, parent, GIF_PATH)
        after_gif = blob_sha(repo, commit, GIF_PATH)
        if before_gif == after_gif:
            continue
        prev_gif_commit = last_gif_commit(repo, parent)
        if prev_gif_commit is None:
            continue
        prev_visual = visual_input_blobs(repo, prev_gif_commit)
        cur_visual = visual_input_blobs(repo, commit)
        if prev_visual == cur_visual:
            violations.append(
                f"commit {commit[:12]} modified {GIF_PATH} blob "
                f"({(before_gif or 'none')[:12]} -> {(after_gif or 'none')[:12]}) "
                f"without changing {VISUAL_CSS_PATH} or {VISUAL_JS_GLOB} since "
                f"{prev_gif_commit[:12]}"
            )
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Git repository root")
    parser.add_argument("--rev", default="HEAD", help="Revision to inspect")
    parser.add_argument(
        "--github-output",
        type=Path,
        default=None,
        help="Append should_refresh/last_gif_commit lines to GITHUB_OUTPUT",
    )
    parser.add_argument(
        "--check-working-tree",
        action="store_true",
        help="Fail if working-tree dashboard.gif changed without visual input changes",
    )
    parser.add_argument(
        "--check-range",
        nargs=2,
        metavar=("BASE", "HEAD"),
        default=None,
        help="Fail if any commit in BASE..HEAD rewrote dashboard.gif without visual input changes",
    )
    args = parser.parse_args(argv)
    repo = args.repo.resolve()

    if args.check_working_tree:
        violations = check_working_tree(repo, args.rev)
        if violations:
            for msg in violations:
                print(f"::error::{msg}", file=sys.stderr)
            return 1
        print(f"GIF working-tree guard OK ({GIF_PATH})")
        return 0

    if args.check_range is not None:
        base, head = args.check_range
        violations = check_commit_range(repo, base, head)
        if violations:
            for msg in violations:
                print(f"::error::{msg}", file=sys.stderr)
            return 1
        print(f"GIF commit-range guard OK ({base or '<head>'}..{head})")
        return 0

    should_refresh, info = visual_inputs_changed_since_last_gif(repo, args.rev)
    lines = [
        f"should_refresh={'true' if should_refresh else 'false'}",
        f"last_gif_commit={info['last_gif_commit']}",
    ]
    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8") as out:
            out.write("\n".join(lines) + "\n")
    else:
        print("\n".join(lines))
    if should_refresh:
        print(
            f"GIF visual inputs changed since {info['last_gif_commit'] or 'initial'}: "
            f"{info['changed_files']}",
            file=sys.stderr,
        )
    else:
        print(
            f"GIF visual inputs unchanged since {info['last_gif_commit']}; "
            f"reusing existing {GIF_PATH}",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
