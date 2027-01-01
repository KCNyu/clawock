#!/usr/bin/env python3
"""Safely audit and prune clean, merged git worktrees for agent-dispatch.

Dry-run by default; pass ``--apply`` to remove eligible worktrees and their
local branches. Never uses ``--force``, never touches the primary checkout,
``wt-patrol``, detached worktrees, dirty worktrees, or worktrees with active
open file descriptors / active dispatch tasks.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

PROTECTED_BASENAMES = frozenset({"wt-patrol"})


def _default_repo() -> Path:
    env_repo = os.environ.get("AGENT_DISPATCH_REPO")
    return Path(env_repo).expanduser() if env_repo else Path.cwd()


def _run(cmd: list[str], *, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, check=check, capture_output=True, text=True)


def list_worktrees(repo: Path) -> list[dict[str, str]]:
    out = _run(["git", "-C", str(repo), "worktree", "list", "--porcelain"]).stdout
    items: list[dict[str, str]] = []
    cur: dict[str, str] = {}
    for line in out.splitlines():
        if not line.strip():
            if cur:
                items.append(cur)
                cur = {}
            continue
        if line.startswith("worktree "):
            cur["path"] = line.split(" ", 1)[1]
        elif line.startswith("HEAD "):
            cur["head"] = line.split(" ", 1)[1]
        elif line.startswith("branch "):
            cur["branch"] = line.split(" ", 1)[1].removeprefix("refs/heads/")
        elif line == "detached":
            cur["detached"] = "1"
        elif line.startswith("locked"):
            cur["locked"] = "1"
        elif line.startswith("prunable"):
            cur["prunable"] = "1"
    if cur:
        items.append(cur)
    return items


def resolve_base_branch(repo: Path, requested: str | None) -> str:
    if requested:
        return requested
    for candidate in ("master", "main"):
        res = _run(["git", "-C", str(repo), "rev-parse", "--verify", f"refs/heads/{candidate}"], check=False)
        if res.returncode == 0:
            return candidate
    raise RuntimeError(f"cannot determine base branch for {repo}; pass --base")


def is_ancestor(repo: Path, commit: str, base: str) -> bool:
    return _run(["git", "-C", str(repo), "merge-base", "--is-ancestor", commit, base], check=False).returncode == 0


def fetch_merged_prs(repo: Path, *, base: str, limit: int = 200) -> dict[str, list[dict[str, object]]]:
    if not shutil.which("gh"):
        return {}
    res = _run(
        [
            "gh", "pr", "list", "--state", "merged", "--base", base, "--limit", str(limit),
            "--json", "number,headRefName,headRefOid",
        ],
        cwd=repo,
        check=False,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return {}
    try:
        rows = json.loads(res.stdout)
    except json.JSONDecodeError:
        return {}
    by_branch: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("headRefName"), str):
            by_branch.setdefault(row["headRefName"], []).append(row)
    return by_branch


def has_open_handles(path: Path) -> bool:
    if not shutil.which("lsof"):
        return True
    result = _run(["lsof", "+D", str(path)], check=False)
    return result.returncode != 1 or bool(result.stdout or result.stderr)


def active_dispatch_paths() -> set[str] | None:
    """Return CWD / referenced paths of currently active agent-dispatch units (None on probe failure)."""
    if not shutil.which("systemctl"):
        return None
    res = _run(
        ["systemctl", "list-units", "agent-dispatch-*.service", "--state=active,activating",
         "--no-legend", "--no-pager"],
        check=False,
    )
    if res.returncode != 0:
        return None
    active_ids: list[str] = []
    for line in res.stdout.splitlines():
        parts = line.split()
        if parts and parts[0].startswith("agent-dispatch-") and parts[0].endswith(".service"):
            active_ids.append(parts[0][len("agent-dispatch-"):-len(".service")])
    refs: set[str] = set()
    tasks_root = Path("/root/logs/agent-dispatch")
    for tid in active_ids:
        tdir = tasks_root / tid
        for fn in ("meta.env", "prompt.md"):
            p = tdir / fn
            try:
                refs.add(p.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                return None
    return refs


def unsafe_reason(path: Path, branch: str, refs: set[str] | None, check_host: bool) -> str:
    # Git removes ignored files along with the checkout. Never assume they are caches.
    status = _run(["git", "-C", str(path), "status", "--porcelain",
                   "--ignored", "--untracked-files=all"], check=False)
    if status.returncode or status.stdout:
        return "dirty_worktree"
    if check_host:
        if refs is None:
            return "dispatch_probe_failed"
        if any(str(path) in txt or str(path.resolve()) in txt or branch in txt for txt in refs):
            return "active_dispatch_ref"
        if has_open_handles(path):
            return "open_or_unverified_handles"
    return ""


def evaluate_worktrees(
    repo: Path,
    *,
    base: str | None = None,
    merged_prs: dict[str, list[dict[str, object]]] | None = None,
    use_gh: bool = True,
    check_host: bool = True,
) -> dict[str, object]:
    repo_resolved = repo.resolve()
    base_branch = resolve_base_branch(repo_resolved, base)
    if merged_prs is None:
        merged_prs = fetch_merged_prs(repo_resolved, base=base_branch) if use_gh else {}
    active_texts = active_dispatch_paths() if check_host else set()

    candidates: list[dict[str, object]] = []
    skipped: list[dict[str, object]] = []

    for wt in list_worktrees(repo_resolved):
        wt_path = Path(wt["path"])
        try:
            wt_resolved = wt_path.resolve()
        except OSError:
            wt_resolved = wt_path

        if wt_resolved == repo_resolved:
            skipped.append({"path": str(wt_path), "reason": "primary_checkout"})
            continue
        if wt_path.name in PROTECTED_BASENAMES or wt_path.name.startswith("wt-patrol"):
            skipped.append({"path": str(wt_path), "reason": "protected_worktree"})
            continue
        if wt.get("locked"):
            skipped.append({"path": str(wt_path), "reason": "locked"})
            continue
        if wt.get("detached") or not wt.get("branch"):
            skipped.append({"path": str(wt_path), "reason": "detached_head"})
            continue
        branch = wt["branch"]
        head = wt.get("head", "")
        if branch == base_branch:
            skipped.append({"path": str(wt_path), "branch": branch, "reason": "base_branch"})
            continue
        if not wt_path.exists():
            skipped.append({"path": str(wt_path), "branch": branch, "reason": "missing_path"})
            continue

        reason = unsafe_reason(wt_path, branch, active_texts, check_host)
        if reason:
            skipped.append({"path": str(wt_path), "branch": branch, "reason": reason})
            continue

        # Eligibility: ancestor of base OR exact headRefOid match against a MERGED PR.
        if head and is_ancestor(repo_resolved, head, base_branch):
            candidates.append({
                "path": str(wt_path),
                "branch": branch,
                "head": head,
                "merge_kind": "ancestor",
                "pr_number": None,
            })
            continue

        matched_pr = None
        for pr in merged_prs.get(branch, []):
            if pr.get("headRefOid") == head:
                matched_pr = pr.get("number")
                break
        if matched_pr is not None:
            candidates.append({
                "path": str(wt_path),
                "branch": branch,
                "head": head,
                "merge_kind": "squash_pr",
                "pr_number": matched_pr,
            })
            continue

        skipped.append({"path": str(wt_path), "branch": branch, "head": head, "reason": "not_verified_merged"})

    return {
        "repo": str(repo_resolved),
        "base": base_branch,
        "candidates": candidates,
        "skipped": skipped,
    }


def apply_prune(
    repo: Path,
    plan: dict[str, object],
    *,
    bundle_dir: Path | None = None,
    check_host: bool = True,
) -> dict[str, object]:
    repo_resolved = repo.resolve()
    base_branch = str(plan["base"])
    candidates: list[dict[str, object]] = list(plan["candidates"])  # type: ignore[arg-type]

    bundle_path: str | None = None
    squash_refs = [f"refs/heads/{c['branch']}" for c in candidates if c["merge_kind"] == "squash_pr"]
    if squash_refs and bundle_dir is None:
        raise ValueError("squash removal requires --bundle-dir for recovery")
    if bundle_dir is not None and squash_refs:
        if any(bundle_dir.resolve().is_relative_to(Path(c["path"]).resolve()) for c in candidates):
            raise ValueError("keep recovery bundles outside candidate worktrees")
        bundle_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        bfile = bundle_dir / f"merged-worktrees-{stamp}.bundle"
        _run(["git", "-C", str(repo_resolved), "bundle", "create", str(bfile), f"^{base_branch}", *squash_refs])
        _run(["git", "-C", str(repo_resolved), "bundle", "verify", str(bfile)])
        heads = _run(["git", "-C", str(repo_resolved), "bundle", "list-heads", str(bfile)]).stdout.splitlines()
        for candidate in candidates:
            if candidate["merge_kind"] == "squash_pr" and (
                f"{candidate['head']} refs/heads/{candidate['branch']}" not in heads
            ):
                raise ValueError("bundle does not contain audited tip")
        bundle_path = str(bfile)

    removed: list[dict[str, object]] = []
    errors: list[dict[str, object]] = []
    for c in candidates:
        wt_path = str(c["path"])
        branch = str(c["branch"])
        if c["merge_kind"] == "ancestor" and not is_ancestor(repo_resolved, str(c["head"]), base_branch):
            errors.append({"path": wt_path, "branch": branch, "error": "base changed since audit"})
            continue
        current = next((w for w in list_worktrees(repo_resolved) if w["path"] == wt_path), {})
        if current.get("head") != c["head"] or current.get("branch") != branch or current.get("locked"):
            errors.append({"path": wt_path, "branch": branch, "error": "worktree changed since audit"})
            continue
        reason = unsafe_reason(Path(wt_path), branch, active_dispatch_paths() if check_host else set(), check_host)
        if reason:
            errors.append({"path": wt_path, "branch": branch, "error": reason})
            continue
        rm_res = _run(["git", "-C", str(repo_resolved), "worktree", "remove", wt_path], check=False)
        if rm_res.returncode != 0:
            errors.append({"path": wt_path, "branch": branch, "error": rm_res.stderr.strip()})
            continue
        if any(w.get("branch") == branch for w in list_worktrees(repo_resolved)):
            errors.append({"path": wt_path, "branch": branch, "error": "branch checked out again"})
            removed.append({**c, "branch_deleted": False, "branch_error": "checked out again"})
            continue
        # Delete only the verified tip. A concurrent commit must survive.
        br_res = _run(["git", "-C", str(repo_resolved), "update-ref", "-d",
                       f"refs/heads/{branch}", str(c["head"])], check=False)
        if br_res.returncode:
            errors.append({"path": wt_path, "branch": branch, "error": "branch retained after removal"})
        removed.append({
            **c,
            "branch_deleted": br_res.returncode == 0,
            "branch_error": "" if br_res.returncode == 0 else br_res.stderr.strip(),
        })

    return {
        **plan,
        "applied": True,
        "bundle": bundle_path,
        "removed": removed,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=_default_repo(), help="Primary git checkout path")
    parser.add_argument("--base", default=None, help="Base branch (default: master or main)")
    parser.add_argument("--apply", action="store_true", help="Actually remove eligible worktrees and branches")
    parser.add_argument("--bundle-dir", type=Path, default=None,
                        help="Write a verified incremental bundle of squash-merged tips before deleting")
    parser.add_argument("--no-gh", action="store_true", help="Skip GitHub PR lookup (ancestors of base only)")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON summary")
    args = parser.parse_args(argv)

    plan = evaluate_worktrees(args.repo, base=args.base, use_gh=not args.no_gh)
    if args.apply:
        try:
            result = apply_prune(args.repo, plan, bundle_dir=args.bundle_dir)
        except ValueError as exc:
            parser.error(str(exc))
    else:
        result = {**plan, "applied": False, "bundle": None, "removed": [], "errors": []}

    if args.as_json:
        print(json.dumps(result, indent=2))
    else:
        mode = "APPLIED" if result["applied"] else "DRY-RUN"
        cands = result["candidates"]
        print(f"prune-worktrees [{mode}] repo={result['repo']} base={result['base']} "
              f"eligible={len(cands)} removed={len(result['removed'])} skipped={len(result['skipped'])}")
        for c in cands:
            pr_txt = f" PR #{c['pr_number']}" if c["pr_number"] else ""
            print(f"  eligible ({c['merge_kind']}{pr_txt}): {c['branch']} -> {c['path']}")
        if result["bundle"]:
            print(f"  bundle: {result['bundle']}")
        for err in result["errors"]:
            print(f"  ERROR {err['path']}: {err['error']}", file=sys.stderr)
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
