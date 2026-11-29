"""The external desk keeps one book across write and Git entry points."""
import json
from pathlib import Path
import subprocess
import sys

from clawock.publish.offhost_inputs import PREFIX, collect
from clawock.publish.store import write_generation
from clawock.safe_io import mutate_json, safe_write_bytes
from clawock.workspace import workspace_root


ROOT = Path(__file__).resolve().parents[1]


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@example.org", *args],
        text=True,
    ).strip()


def test_atomic_writes_keep_the_book_link_and_share_its_lock(tmp_path):
    target = tmp_path / "runtime" / "portfolio.json"
    target.parent.mkdir()
    target.write_text('{"revision": 0}')
    alias = tmp_path / "portfolio.json"
    alias.symlink_to(target)
    mutate_json(alias, lambda book: {"revision": book["revision"] + 1})
    assert json.loads(target.read_text()) == {"revision": 1}
    assert (target.parent / "portfolio.json.lock").is_file()
    assert not (tmp_path / "portfolio.json.lock").exists()
    safe_write_bytes(alias, b'{"revision": 2}')
    assert json.loads(target.read_text()) == {"revision": 2}
    write_generation({str(alias): '{"revision": 3}'})
    assert json.loads(target.read_text()) == {"revision": 3}
    assert alias.is_symlink()


def test_checkout_keeps_legacy_book_out_and_publisher_uses_external_root(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAWOCK_WORKSPACE", raising=False)
    checkout, runtime = (tmp_path / name for name in ("product", "runtime"))
    checkout.mkdir()
    runtime.mkdir()
    git(checkout, "init", "-qb", "legacy")
    book = checkout / "portfolio.json"
    book.write_text('{"legacy": true}')
    git(checkout, "add", "portfolio.json")
    git(checkout, "commit", "-qm", "Legacy embedded book")
    git(checkout, "switch", "-qc", "master")
    git(checkout, "rm", "-q", "portfolio.json")
    git(checkout, "commit", "-qm", "External book")
    (runtime / "portfolio.json").write_text('{"runtime": true}')
    for name in ("memory/decisions.jsonl", "assets/data/risk.json"):
        path = runtime / name
        path.parent.mkdir(parents=True)
        path.write_text("{}")
    book.symlink_to(runtime / book.name)
    (runtime / ".git").symlink_to(checkout / ".git", target_is_directory=True)
    git(checkout, "config", "--local", "clawock.runtimeWorkspace", str(runtime))

    subprocess.run(
        [sys.executable, str(ROOT / "ops/host/prepare_runtime_workspace.py"),
         str(checkout), str(runtime), "--protect-book"],
        check=True,
    )
    assert git(runtime, "rev-parse", "--show-toplevel") == str(checkout)
    git(runtime, "checkout", "-q", "legacy")
    assert git(checkout, "ls-files", "-t", "portfolio.json") == "S portfolio.json"
    assert not book.exists()
    assert not book.is_symlink()
    assert json.loads(collect(workspace_root(checkout))[PREFIX + book.name]) == {"runtime": True}
    git(checkout, "checkout", "-q", "master")


def test_assets_data_symlink_is_ignored_without_local_excludes(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes())
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/data").symlink_to(tmp_path / "external", target_is_directory=True)
    git(tmp_path, "add", "-A")
    assert git(tmp_path, "ls-files") == ".gitignore"
