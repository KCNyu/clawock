"""Fixtures captured from Antigravity CLI 1.5 print-mode events."""
import importlib.util
import json
from pathlib import Path

import pytest


RUNNER = Path(__file__).resolve().parents[1] / "ops/host/agent-dispatch"
SPEC = importlib.util.spec_from_file_location("agy_stream", RUNNER / "agy-stream.py")
agy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(agy)
SID = "b1a3e889-11d7-4e1a-a855-b68224738615"


AGY_MODELS_OUTPUT = "\n".join([
    "gemini-4-neon-high\tGemini 4 Neon (High)",
    "gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)",
    "gemini-4-neon-medium\tGemini 4 Neon (Medium)",
    "gemini-4-neon-low\tGemini 4 Neon (Low)",
    "gemini-4-carbon-medium\tGemini 4 Carbon (Medium)",
    "gemini-4-carbon-high\tGemini 4 Carbon (High)",
    "gemini-4-carbon-low\tGemini 4 Carbon (Low)",
    "gemini-4-hydrogen-high\tGemini 4 Hydrogen (High)",
    "gemini-4-hydrogen-xhigh\tGemini 4 Hydrogen (XHigh)",
    "gemini-4-hydrogen-medium\tGemini 4 Hydrogen (Medium)",
    "gemini-4-hydrogen-low\tGemini 4 Hydrogen (Low)",
    "gemini-pro-orchestrator-neon\tOrchestrator (Neon)",
    "gemini-pro-orchestrator\tOrchestrator (Carbon)",
    "gemini-pro-orchestrator-argon\tOrchestrator (Argon)",
    "claude-opus-5-5-low\tClaude Opus 5.5 (Low)",
])


def _mock_models(monkeypatch, stdout=AGY_MODELS_OUTPUT, returncode=0):
    def fake_run(cmd, **_kwargs):
        assert cmd == ["agy", "models"]
        if returncode != 0:
            raise agy.subprocess.CalledProcessError(returncode, cmd)
        return agy.subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(agy.subprocess, "run", fake_run)


def test_model_policy_dynamic_and_families(monkeypatch):
    _mock_models(monkeypatch)
    assert agy.model_policy("", "", "") == ("gemini-4-neon-low", "low", "gemini-4-neon-medium")
    assert agy.model_policy("", "max", "") == ("gemini-4-neon-xhigh", "xhigh", "gemini-4-neon-low")
    assert agy.model_policy("gemini-4-neon-medium", "", "") == ("gemini-4-neon-medium", "medium", "gemini-4-neon-low")
    assert agy.model_policy("gemini-4-carbon-high", "", "") == ("gemini-4-carbon-high", "high", "gemini-4-neon-low")
    assert agy.model_policy("gemini-4-hydrogen-low", "", "") == ("gemini-4-hydrogen-low", "low", "gemini-4-neon-medium")
    assert agy.model_policy("gemini-pro-orchestrator-neon", "", "") == ("gemini-pro-orchestrator-neon", "default", "gemini-4-neon-low")
    assert agy.model_policy("gemini-pro-orchestrator", "medium", "") == ("gemini-pro-orchestrator", "medium", "gemini-4-neon-low")

    with pytest.raises(ValueError, match="same agy reasoning level"):
        agy.model_policy("gemini-4-neon-low", "medium", "")
    for bad in ("deepseek-official/deepseek-flash", "claude-opus-5-5-low", "gemini-4-unknown-low"):
        with pytest.raises(ValueError, match="available Gemini model ID"):
            agy.model_policy(bad, "", "")
        with pytest.raises(ValueError, match="available Gemini model IDs"):
            agy.model_policy("", "", bad)


def test_model_policy_carbon_priority_and_cli_fallback(monkeypatch, capsys):
    no_neon = "\n".join(line for line in AGY_MODELS_OUTPUT.splitlines() if "4-neon" not in line)
    _mock_models(monkeypatch, stdout=no_neon)
    assert agy.model_policy("", "medium", "") == ("gemini-4-carbon-medium", "medium", "gemini-4-carbon-low")
    assert agy.model_policy("", "xhigh", "") == ("gemini-4-hydrogen-xhigh", "xhigh", "gemini-4-carbon-low")

    _mock_models(monkeypatch, returncode=1)
    assert agy.model_policy("", "", "") == ("gemini-4-hydrogen-low", "low", "gemini-4-hydrogen-medium")
    assert "falling back to Hydrogen" in capsys.readouterr().err


def test_agy_quota_two_buckets_and_5h_fallback(monkeypatch):
    payload = {
        "status": "SUCCESS",
        "command": {
            "data": {
                "groups": [
                    {
                        "buckets": [
                            {"id": "gemini-weekly", "remaining_fraction": 0.9, "reset_time": "2026-12-13T08:39:16Z"},
                            {"id": "gemini-5h", "remaining_fraction": 0.75, "reset_time": "2026-12-06T13:39:16Z"},
                        ]
                    }
                ]
            }
        },
    }
    monkeypatch.setattr(
        agy.subprocess,
        "run",
        lambda cmd, **_kw: agy.subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr=""),
    )
    both = agy.agy_quota()
    assert both["weekly"]["remaining"] == 0.9
    assert both["five_hour"]["remaining"] == 0.75

    payload["command"]["data"]["groups"][0]["buckets"] = [
        {"id": "gemini-weekly", "remaining_fraction": 0.85, "reset_time": "2026-12-13T08:39:16Z"}
    ]
    weekly_only = agy.agy_quota()
    assert weekly_only["weekly"]["remaining"] == 0.85
    assert weekly_only["five_hour"] is None


def test_final_event_and_early_session(tmp_path):
    path = tmp_path / "attempt1.jsonl"
    init = {"event": "init", "conversation_id": SID}
    step = {"event": "step_update", "step_update": {"text_delta": "HTTP 429 quota exhausted"}}
    final = {"event": "result", "result": {"conversation_id": SID, "status": "SUCCESS", "response": "STATUS: DONE"}}
    path.write_text("\n".join(map(json.dumps, [init, step, final])))
    assert agy.parse_result(path) == (SID, "ok", "STATUS: DONE")
    path.write_text("\n".join(map(json.dumps, [init, step])) + '\n{"event":')
    assert agy.parse_result(path) == (SID, "error", "agy exited without a successful terminal result")


def test_limit_is_read_from_terminal_error(tmp_path):
    path = tmp_path / "attempt1.jsonl"
    result = {"event": "result", "result": {"status": "ERROR", "error": "Weekly quota exhausted"}}
    path.write_text(json.dumps(result))
    assert agy.parse_result(path) == ("", "quota", "Weekly quota exhausted")
    result["result"]["error"] = "HTTP 429, retry later"
    path.write_text(json.dumps(result))
    assert agy.parse_result(path)[1] == "rate_limited"
