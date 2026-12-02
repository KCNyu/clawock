import hashlib
import json
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from clawock import brief_usage
from clawock.decision import packet
from clawock.tools.context_tools import ContextBundle, DecisionPacketQuery


GENERATION = "a017856069947133"


@pytest.fixture
def private_home(tmp_path, monkeypatch):
    home = tmp_path / "owner"
    home.mkdir()
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    monkeypatch.delenv("CLAWOCK_BRIEF_TRACE")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    return home / ".local/state/clawock/brief-context-usage"


def test_successful_context_and_packet_reads_keep_only_three_fields(tmp_path, monkeypatch, private_home):
    manifest = tmp_path / "manifest.json"
    content = {"_meta": {"generation_id": GENERATION}, "private": "原文: fixture-secret"}
    raw = json.dumps(content, ensure_ascii=False)
    bundle = tmp_path / "research.json"
    bundle.write_text(raw, encoding="utf-8")
    manifest.write_text(json.dumps({"generation_id": GENERATION, "bundles": {"research": {
        "generation_id": GENERATION, "path": str(bundle),
        "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
    }}}))
    actual = ContextBundle().execute(tmp_path, manifest=str(manifest), bundle="research")
    assert actual == raw
    monkeypatch.setattr(packet, "read_packet", lambda _: content)
    monkeypatch.setattr(packet, "query_view", lambda *_: content)
    view = DecisionPacketQuery().execute(tmp_path, manifest=str(manifest), ticker="PRIVATE", section="facts")
    [day] = private_home.iterdir()
    rows = [json.loads(line) for line in day.read_text().splitlines()]
    assert rows == [
        {"generation_id": GENERATION, "section": "context_research", "bytes": len(raw.encode("utf-8"))},
        {"generation_id": GENERATION, "section": "packet_facts", "bytes": len(view.encode("utf-8"))},
    ]
    assert stat.S_IMODE(private_home.stat().st_mode) == 0o700
    assert stat.S_IMODE(day.stat().st_mode) == 0o600
    with pytest.raises(ValueError, match="exceeds"):
        packet.model_payload(content, content, "packet_summary", 1)
    assert len(day.read_text().splitlines()) == 2


def test_disabled_recording_still_expires_the_configured_window(private_home, monkeypatch):
    now = datetime.now(timezone.utc)
    today = now.date()
    brief_usage.record(GENERATION, "packet_summary", 123)
    yesterday = private_home / f"{today - timedelta(days=1)}.jsonl"
    stale = private_home / f"{today - timedelta(days=30)}.jsonl"
    for path in (yesterday, stale):
        path.write_text("{}\n")
        path.chmod(0o600)

    monkeypatch.setenv("CLAWOCK_BRIEF_TRACE", "0")
    assert brief_usage.expire(dry_run=True, now=now) == (1, 3)
    assert stale.exists()
    assert brief_usage.expire(now=now) == (1, 3)
    assert yesterday.exists() and not stale.exists()
    monkeypatch.setenv("CLAWOCK_BRIEF_TRACE_RETENTION_DAYS", "1")
    assert brief_usage.expire(now=now) == (1, 3)


def test_recorder_refuses_shared_directory_and_linked_files(private_home, tmp_path):
    private_home.mkdir(parents=True, mode=0o755)
    brief_usage.record(GENERATION, "packet_summary", 123)
    assert list(private_home.iterdir()) == []

    private_home.chmod(0o700)
    target = tmp_path / "foreign"
    target.write_text("keep")
    day = private_home / f"{datetime.now(timezone.utc).date()}.jsonl"
    day.symlink_to(target)
    brief_usage.record(GENERATION, "packet_summary", 123)
    assert target.read_text() == "keep" and day.is_symlink()


def test_action_runner_and_untrusted_identifiers_never_start_a_trace(private_home, monkeypatch):
    brief_usage.record("free-form-data", "packet_summary", 123)
    brief_usage.record(GENERATION, "../../name", 123)
    assert not private_home.exists()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    brief_usage.record(GENERATION, "packet_summary", 123)
    assert not private_home.exists()
