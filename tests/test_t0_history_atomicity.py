"""T+0 history keeps complete bytes and serializes read-modify-write."""
from __future__ import annotations

import errno
import io
import json
import multiprocessing
from pathlib import Path

import pytest

from clawock.decision import setups


def _snapshot(ticker: str) -> dict:
    return {
        "as_of": "2026-09-20T10:00:00+08:00",
        "session_date": {"hk": "2026-09-20"},
        "rows": {ticker: {
            "current": 10, "market": "hk", "grade_label": "中性", "range_pos": 50,
        }},
    }


def _append(path: str, started, done) -> None:
    setups.HIST = Path(path)
    started.set()
    setups.persist_history(_snapshot("CHILD"))
    done.set()


def test_interrupted_history_write_retains_previous_bytes(tmp_path, monkeypatch):
    history = tmp_path / "t0_setups_history.jsonl"
    history.write_text('{"old": true}\n', encoding="utf-8")
    before = history.read_bytes()
    monkeypatch.setattr(setups, "HIST", history)
    real_open = io.open

    class InterruptedWriter:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.handle.__exit__(*args)

        def write(self, text):
            self.handle.write(text[:len(text) // 2])
            self.handle.flush()
            raise OSError(errno.ENOSPC, "injected disk full after partial write")

    def interrupted_open(file, mode="r", *args, **kwargs):
        handle = real_open(file, mode, *args, **kwargs)
        return InterruptedWriter(handle) if "w" in mode else handle

    monkeypatch.setattr(io, "open", interrupted_open)
    with pytest.raises(OSError, match="injected disk full"):
        setups.persist_history(_snapshot("NEW"))
    assert history.read_bytes() == before


def test_history_lock_leaves_no_file_beside_the_published_artifact(tmp_path, monkeypatch):
    """`assets/data/` is committed and served — a lock file there would be one
    more untracked artifact for a broad `git add` to publish."""
    history = tmp_path / "t0_setups_history.jsonl"
    monkeypatch.setattr(setups, "HIST", history)
    setups.persist_history(_snapshot("HK00700"))

    assert sorted(p.name for p in tmp_path.iterdir()) == ["t0_setups_history.jsonl"]


def test_history_append_waits_for_the_cross_process_lock(tmp_path):
    history = tmp_path / "t0_setups_history.jsonl"
    history.write_text(json.dumps({"old": True}) + "\n", encoding="utf-8")
    ctx = multiprocessing.get_context("spawn")
    started, done = ctx.Event(), ctx.Event()

    # The lock lives in a temp dir, not beside the published artifact, so the
    # test has to take the same derived lock the writer takes.
    with setups._history_lock(history):
        child = ctx.Process(target=_append, args=(str(history), started, done))
        child.start()
        assert started.wait(5), "child did not reach persist_history"
        assert not done.wait(0.3), "writer ignored the history lock"

    assert done.wait(5), "writer did not continue after the lock was released"
    child.join(5)
    assert child.exitcode == 0
    rows = [json.loads(line) for line in history.read_text().splitlines()]
    assert rows[0] == {"old": True}
    assert "CHILD" in rows[1]["rows"]


def test_persist_history_preserves_file_on_read_or_decode_failure(tmp_path, monkeypatch, capsys):
    """#4199: read/decode failure must fail loudly and leave existing history
    bytes untouched rather than resetting existing=[] and overwriting."""
    history = tmp_path / "t0_setups_history.jsonl"
    first = json.dumps({"as_of": "2026-12-06", "rows": {}}, ensure_ascii=False).encode("utf-8") + b"\n"
    second = json.dumps({"as_of": "2026-12-07", "rows": {}}, ensure_ascii=False).encode("utf-8") + b"\n"
    history.write_bytes(first + b"\xff\n" + second)
    before = history.read_bytes()
    monkeypatch.setattr(setups, "HIST", history)

    with pytest.raises(UnicodeDecodeError):
        setups.persist_history(_snapshot("X"))
    assert history.read_bytes() == before
    assert "preserving existing history" in capsys.readouterr().err

    # Permission/IO read error also preserves untouched bytes.
    valid = tmp_path / "valid_history.jsonl"
    valid.write_bytes(first)
    valid_before = valid.read_bytes()
    monkeypatch.setattr(setups, "HIST", valid)
    orig_read_text = Path.read_text

    def failing_read(self, *args, **kwargs):
        if self == valid:
            raise PermissionError("simulated read denial")
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", failing_read)
    with pytest.raises(PermissionError, match="simulated read denial"):
        setups.persist_history(_snapshot("Y"))
    assert valid.read_bytes() == valid_before

