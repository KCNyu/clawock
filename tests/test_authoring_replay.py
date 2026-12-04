import json
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

from clawock.automation import delivery_receipts
from clawock.harness import _watchdog_common
from clawock.harness.authoring_replay import Execution, main, replay


SAMPLE = Path(__file__).parent / "fixtures" / "authoring-replay"


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def frozen(tmp_path):
    root = tmp_path / "fixture"
    shutil.copytree(SAMPLE, root)
    return root, json.loads((root / "fixture.json").read_text(encoding="utf-8"))


def test_offline_stub_is_repeatable_and_writes_only_ephemeral_receipt(tmp_path, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        pytest.fail("offline replay accessed a network socket or spawned a subprocess")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path / "live"))
    monkeypatch.setenv("CLAWOCK_DATA_DIR", str(tmp_path / "live-data"))
    monkeypatch.setenv("OPENCLAW_STATE_DIR", str(tmp_path / "openclaw"))
    assert main([str(SAMPLE)]) == 0
    first = json.loads(capsys.readouterr().out)
    second = replay(SAMPLE)
    for result in (first, second):
        assert result.pop("wall_seconds") >= 0
        stages = result.pop("stage_seconds")
        assert set(stages) == {"load", "authoring", "validate", "simulated_delivery"}
    assert first == second
    assert first["matches_frozen_artifacts"]
    assert first["visible_model_turns"] == 0
    assert first["prompt_tokens"] is None
    assert first["simulated_delivery"]["receipt"]["simulated"]
    assert first["simulated_delivery"]["retry_attempts"] == []
    assert not list(tmp_path.iterdir())


def test_empty_author_can_replay_fallback_or_leave_slot_unsent(frozen):
    root, spec = frozen
    spec.update(empty_final_turn=True, on_empty="fallback",
                expected={"validation_status": "empty", "kind": "fallback",
                          "wechat": False, "telegram": True})
    write_json(root / "fixture.json", spec)
    result = replay(root)
    assert result["matches_expected"]
    assert result["accepted_citations"] == []
    assert result["validator_findings"][0]["code"] == "empty_authoring"
    assert not result["matches_frozen_artifacts"]
    assert result["simulated_delivery"]["attempts"] == ["telegram"]
    assert result["simulated_delivery"]["retry_attempts"] == []

    spec["on_empty"] = "skip"
    write_json(root / "fixture.json", spec)
    result = replay(root)
    assert result["simulated_delivery"]["receipt"] is None
    assert not result["matches_expected"]


def test_executor_output_is_validated_and_cannot_see_golden(frozen):
    root, spec = frozen

    def executor(inputs):
        assert inputs.generation_id == spec["generation_id"]
        assert inputs.context.documents[0].path == Path("context.json")
        assert inputs.context.documents[1].name == "packet.json"
        return Execution({"prose.md": "缺少所需段落"}, visible_model_turns=1,
                         prompt_tokens=300, runtime_wall_seconds=12, context_tokens=90)

    result = replay(root, executor=executor)
    assert result["visible_model_turns"] == 1
    assert result["prompt_tokens"] == 300
    assert result["context_tokens"] == 90
    assert result["runtime_wall_seconds"] == 12
    assert result["validation_status"] == "fail"
    assert result["simulated_delivery"]["receipt"] is None
    assert not result["matches_expected"]


def test_record_reuses_last_prompt_buckets_and_binds_headers(frozen, tmp_path):
    root, _ = frozen
    capture = tmp_path / "capture"
    capture.mkdir()
    shutil.copyfile(root / "prose.md", capture / "prose.md")
    stub = replay(root)
    write_json(capture / "record.json", {
        "input_sha256": stub["input_sha256"], "transcript": "turns.jsonl",
        "artifacts": {"prose.md": "prose.md"},
    })
    rows = [
        {"type": "message", "timestamp": "2020-01-02T08:10:02Z",
         "message": {"role": "assistant", "timestamp": 1577952600000,
                     "usage": {"input": 12, "cacheRead": 100, "cacheWrite": 5,
                               "output": 49, "totalTokens": 166}}},
        {"type": "message", "timestamp": "2020-01-02T08:10:04Z",
         "message": {"role": "assistant", "timestamp": 1577952603000,
                     "stopReason": "error", "usage": {"input": 0}}},
    ]
    (capture / "turns.jsonl").write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    result = replay(root, record=capture)
    assert result["mode"] == "record"
    assert result["visible_model_turns"] == 2
    assert result["runtime_wall_seconds"] == 4
    assert result["prompt_tokens"] == 117
    assert result["matches_expected"]
    (root / "prompt.md").write_text("另一份提示词", encoding="utf-8")
    with pytest.raises(ValueError, match="record does not match"):
        replay(root, record=capture)


def test_fixture_rejects_other_generation_and_symlink(frozen, tmp_path):
    root, spec = frozen
    write_json(root / "packet.json", {"context_id": "unrelated"})
    with pytest.raises(ValueError, match="packet belongs to another generation"):
        replay(root)
    external = tmp_path / "prompt.md"
    (root / "prompt.md").rename(external)
    (root / "prompt.md").symlink_to(external)
    spec["context"]["packets"] = []
    write_json(root / "fixture.json", spec)
    with pytest.raises(ValueError, match="expected a regular fixture file"):
        replay(root)


def test_citations_require_a_resolved_reference_and_an_accepted_draft(frozen):
    root, _ = frozen
    context_path = root / "context.json"
    ctx = json.loads(context_path.read_text(encoding="utf-8"))
    ctx["prose_claims_version"] = 1
    ctx["live_information"] = {"summary": {
        "SAMPLE": [{"title": "演练公告", "publisher": "演练来源",
                    "published_at": "2020-01-02", "stale": False}],
    }}
    write_json(context_path, ctx)
    pointer = "/ctx/live_information/summary/SAMPLE/0|cite"
    prose = (root / "prose.md").read_text(encoding="utf-8").replace(
        "演练资料不足以判断市场情绪。", f"参考[[{pointer}]]，演练资料不足以判断市场情绪。")
    accepted = replay(root, executor=lambda _: Execution({"prose.md": prose}))
    assert accepted["accepted_citations"] == [pointer]
    altered = prose.replace("/SAMPLE/0|", "/SAMPLE/1|")
    rejected = replay(root, executor=lambda _: Execution({"prose.md": altered}))
    assert rejected["validation_status"] == "fail"
    assert rejected["accepted_citations"] == []


@pytest.mark.parametrize("first,second", [
    ("semantic", "watchdog"), ("watchdog", "semantic"),
])
def test_intraday_continuation_and_watchdog_share_telegram_receipt(tmp_path, first, second):
    receipt = delivery_receipts.telegram_path(
        tmp_path, "intraday", market="hk", slot="2026-12-02T10:00:00+08:00")
    sent = []

    def send(sender):
        sent.append(sender)
        return True, ""

    for sender in (first, second):
        ok, _ = _watchdog_common.telegram_with_receipt(
            receipt, lambda: send(sender), sender=sender)
        assert ok
    assert sent == [first]
    assert delivery_receipts.read_receipt(receipt)["sender"] == first
