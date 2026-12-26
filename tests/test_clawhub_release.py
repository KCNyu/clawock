"""Offline release isolation and ClawHub replay contracts."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from ops.publish import clawhub as hub


def test_public_catalog_and_release_isolation():
    assert len(set(hub.SKILLS)) == 11
    assert {hub.folder(s).relative_to(Path.cwd()) for s in hub.SKILLS} == {
        Path("examples/openclaw"), *(p.parent for p in Path("examples/openclaw-skills").glob("*/SKILL.md"))
    }
    workflow = Path(".github/workflows/release.yml").read_text()
    build, rest = workflow.split("\n  publish:\n")
    assert "(!inputs.clawhub || inputs.clawhub == 'off') && !inputs.clawhub_slug" in build
    job = rest.split("\n  clawhub:\n")[1]
    assert "needs: github-release" in job and "needs.github-release.result == 'success'" in job
    assert "contents: read" in job and ": write" not in job
    assert "clawhub@0.28.3" in job and "secrets.CLAWHUB_TOKEN" in job
    assert "gh release view" in job and "refs/heads/master" in job


@pytest.mark.parametrize("target,preview", [("0.5.3", False), ("0.5.2", True)])
def test_preserve_catalog_and_prevent_republishing(monkeypatch, target, preview):
    info = json.dumps({
        "owner": {"handle": "kcnyu"}, "latestVersion": {"version": "0.5.2"},
        "skill": {"slug": "clawock", "displayName": "Public name",
                  "tags": {"latest": "0.5.2", "finance": "0.5.2", "old": "0.5.1"}},
    })
    status = "would-publish" if preview else "published"
    receipt = json.dumps(dict(ok=True, slug="clawock", version=target, status=status))
    cli = Mock(side_effect=[info, info, info, receipt])
    monkeypatch.setattr(hub, "cli", cli)
    assert hub.sync("clawock", "0.5.2", "notes", False) == "already published"
    with pytest.raises(ValueError, match="rollback"):
        hub.sync("clawock", "0.5.1", "notes", False)
    assert hub.sync("clawock", target, "notes", preview) == status
    args = cli.call_args.args
    assert args[0] == "publish" and ("--dry-run" in args) == preview
    assert args[args.index("--tags") + 1] == "finance,latest"
    assert args[args.index("--name") + 1] == "Public name"
    assert args[args.index("--changelog") + 1] == "notes"


def test_partial_failure_and_missing_secret(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAWHUB_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="Missing"):
        hub.main()
    monkeypatch.setenv("CLAWHUB_TOKEN", "fixture")
    monkeypatch.setenv("CLAWHUB_MODE", "preview")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    monkeypatch.setattr(hub, "cli", Mock(return_value="KCNyu"))
    monkeypatch.setattr(hub.time, "sleep", Mock())
    monkeypatch.setattr(hub, "sync", Mock(side_effect=[RuntimeError("inspect"), *(["ok"] * 10)]))
    assert hub.main() == 1
    lines = (tmp_path / "summary").read_text().splitlines()
    assert len(lines) == 11 and "failed" in lines[0] and "ok" in lines[-1]
