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


def test_model_policy():
    default, effort, fallback = agy.model_policy("", "", "")
    assert (default, effort, fallback) == ("gemini-4-hydrogen-low", "low", "gemini-4-hydrogen-medium")
    assert agy.model_policy("", "max", "") == ("gemini-4-hydrogen-xhigh", "xhigh", default)
    with pytest.raises(ValueError, match="same agy reasoning level"):
        agy.model_policy(default, "medium", "")
    with pytest.raises(ValueError, match="full Gemini 4 Hydrogen"):
        agy.model_policy("", "", "deepseek-official/deepseek-flash")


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
