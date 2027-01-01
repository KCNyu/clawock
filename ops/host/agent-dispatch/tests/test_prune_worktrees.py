"""Behavioral tests for ops/host/agent-dispatch/prune-worktrees.py."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "prune-worktrees.py"


def _load():
    spec = importlib.util.spec_from_file_location("agent_dispatch_prune_worktrees", SRC)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


pw = _load()


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "master")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "README.md").write_text("base\n")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "initial")
    return repo


class WorktreeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_prunes_clean_ancestor_and_exact_squash_pr_while_protecting_others(self):
        tmp_path = self.root
        repo = _init_repo(tmp_path)

        # 1. Ancestor-merged clean worktree
        wt_anc = tmp_path / "wt-anc"
        _git(repo, "worktree", "add", "-b", "agy/merged-anc", str(wt_anc), "master")
        (wt_anc / "anc.txt").write_text("a\n")
        _git(wt_anc, "add", "anc.txt")
        _git(wt_anc, "commit", "-m", "anc commit")
        _git(repo, "merge", "--ff-only", "agy/merged-anc")

        # 2. Squash-merged clean worktree (not ancestor of master, exact headRefOid match)
        wt_sq = tmp_path / "wt-sq"
        _git(repo, "worktree", "add", "-b", "agy/merged-sq", str(wt_sq), "master")
        (wt_sq / "sq.txt").write_text("sq\n")
        _git(wt_sq, "add", "sq.txt")
        _git(wt_sq, "commit", "-m", "sq commit")
        sq_head = _git(wt_sq, "rev-parse", "HEAD")

        # 3. Squash-merged branch WITH extra local commit (headRefOid mismatch -> MUST SKIP)
        wt_drift = tmp_path / "wt-drift"
        _git(repo, "worktree", "add", "-b", "agy/merged-drift", str(wt_drift), "master")
        (wt_drift / "d.txt").write_text("d1\n")
        _git(wt_drift, "add", "d.txt")
        _git(wt_drift, "commit", "-m", "pr commit")
        pr_old_head = _git(wt_drift, "rev-parse", "HEAD")
        (wt_drift / "d.txt").write_text("d2\n")
        _git(wt_drift, "add", "d.txt")
        _git(wt_drift, "commit", "-m", "extra unpushed commit")

        # 4. Dirty worktree even though ancestor of master -> MUST SKIP
        wt_dirty = tmp_path / "wt-dirty"
        _git(repo, "worktree", "add", "-b", "agy/dirty-anc", str(wt_dirty), "master")
        (wt_dirty / "untracked.txt").write_text("keep me\n")

        # 5. Protected wt-patrol even if clean & ancestor -> MUST SKIP
        wt_patrol = tmp_path / "wt-patrol"
        _git(repo, "worktree", "add", "-b", "patrol-branch", str(wt_patrol), "master")

        merged_prs = {
            "agy/merged-sq": [{"number": 4560, "headRefName": "agy/merged-sq", "headRefOid": sq_head}],
            "agy/merged-drift": [{"number": 4561, "headRefName": "agy/merged-drift", "headRefOid": pr_old_head}],
        }

        plan = pw.evaluate_worktrees(repo, merged_prs=merged_prs, use_gh=False, check_host=False)
        cand_branches = {c["branch"]: c["merge_kind"] for c in plan["candidates"]}
        assert cand_branches == {"agy/merged-anc": "ancestor", "agy/merged-sq": "squash_pr"}

        skipped_reasons = {Path(s["path"]).name: s["reason"] for s in plan["skipped"]}
        assert skipped_reasons["wt-drift"] == "not_verified_merged"
        assert skipped_reasons["wt-dirty"] == "dirty_worktree"
        assert skipped_reasons["wt-patrol"] == "protected_worktree"

        # Dry-run leaves everything untouched
        assert wt_anc.exists() and wt_sq.exists()

        with self.assertRaisesRegex(ValueError, "requires"):
            pw.apply_prune(repo, plan, check_host=False)
        with self.assertRaisesRegex(ValueError, "outside"):
            pw.apply_prune(repo, plan, bundle_dir=wt_sq, check_host=False)
        assert wt_anc.exists() and wt_sq.exists()

        # Apply with incremental bundle
        bundle_dir = tmp_path / "bundles"
        res = pw.apply_prune(repo, plan, bundle_dir=bundle_dir, check_host=False)
        assert not res["errors"]
        assert len(res["removed"]) == 2
        assert not wt_anc.exists() and not wt_sq.exists()
        assert wt_drift.exists() and wt_dirty.exists() and wt_patrol.exists()
        assert res["bundle"] is not None and Path(res["bundle"]).is_file()
        _git(repo, "bundle", "verify", res["bundle"])

        branches = set(_git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines())
        assert "agy/merged-anc" not in branches
        assert "agy/merged-sq" not in branches
        assert {"master", "agy/merged-drift", "agy/dirty-anc", "patrol-branch"} <= branches

    def test_ignored_data_and_changed_tip_are_protected(self):
        tmp_path = self.root
        repo = _init_repo(tmp_path)
        wt = tmp_path / "wt"
        _git(repo, "worktree", "add", "-b", "topic", str(wt), "master")
        plan = pw.evaluate_worktrees(repo, use_gh=False, check_host=False)
        (repo / ".git/info/exclude").write_text("private.json\n")
        (wt / "private.json").write_text("preserve")
        assert not pw.evaluate_worktrees(repo, use_gh=False, check_host=False)["candidates"]
        assert pw.apply_prune(repo, plan, check_host=False)["errors"]
        assert (wt / "private.json").read_text() == "preserve"
        _git(wt, "commit", "--allow-empty", "-m", "new work")
        assert "changed" in pw.apply_prune(repo, plan, check_host=False)["errors"][0]["error"]
        assert wt.exists()

    def test_missing_host_probes_do_not_certify_idle(self):
        tmp_path = self.root
        repo = _init_repo(tmp_path)
        wt = tmp_path / "wt"
        _git(repo, "worktree", "add", "-b", "topic", str(wt), "master")
        probe = patch.object(pw.shutil, "which", return_value=None)
        probe.start()
        self.addCleanup(probe.stop)
        assert pw.has_open_handles(wt)
        assert pw.active_dispatch_paths() is None
        assert not pw.evaluate_worktrees(repo, use_gh=False)["candidates"]
