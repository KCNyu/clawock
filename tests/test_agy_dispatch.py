"""Fixtures captured from Antigravity CLI 1.5 print-mode events."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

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


def test_validate_model_cli_and_fallback(monkeypatch, capsys):
    _mock_models(monkeypatch)
    for model in (
        "gemini-4-neon-medium",
        "gemini-4-carbon-low",
        "gemini-4-hydrogen-low",
        "gemini-pro-orchestrator-neon",
    ):
        monkeypatch.setattr(sys, "argv", ["agy-stream.py", "validate-model", model])
        agy.main()

    for bad in ("gemini-4-argon-low", "claude-opus-5-5-low", ""):
        monkeypatch.setattr(sys, "argv", ["agy-stream.py", "validate-model", bad])
        with pytest.raises(SystemExit) as exc:
            agy.main()
        assert exc.value.code == 2

    _mock_models(monkeypatch, returncode=1)
    monkeypatch.setattr(sys, "argv", ["agy-stream.py", "validate-model", "gemini-4-hydrogen-low"])
    agy.main()
    assert "falling back to Hydrogen" in capsys.readouterr().err

    monkeypatch.setattr(sys, "argv", ["agy-stream.py", "validate-model", "gemini-4-neon-medium"])
    with pytest.raises(SystemExit) as exc:
        agy.main()
    assert exc.value.code == 2
    assert "falling back to Hydrogen" in capsys.readouterr().err


def test_run_agent_agy_model_validation(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_agy = fake_bin / "agy"
    fake_agy.write_text(
        "#!/usr/bin/env bash\n"
        "if [ \"${1:-}\" = models ]; then\n"
        "  if [ \"${FAKE_AGY_MODELS_FAIL:-0}\" = 1 ]; then exit 1; fi\n"
        "  cat <<'EOF'\n"
        f"{AGY_MODELS_OUTPUT}\n"
        "EOF\n"
        "  exit 0\n"
        "fi\n"
        "if [ \"${1:-}\" = usage ]; then exit 1; fi\n"
        "echo '{\"event\":\"init\",\"conversation_id\":\"" + SID + "\"}'\n"
        "echo '{\"event\":\"result\",\"result\":{\"conversation_id\":\"" + SID + "\",\"status\":\"SUCCESS\",\"response\":\"NEEDS: none\\nSTATUS: DONE\"}}'\n",
        encoding="utf-8",
    )
    fake_agy.chmod(0o755)
    fake_openclaw = fake_bin / "openclaw"
    fake_openclaw.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    fake_openclaw.chmod(0o755)

    lock_dir = tmp_path / "lock"
    tasks_dir = tmp_path / "tasks"
    lock_dir.mkdir()
    tasks_dir.mkdir()
    notify_conf = tmp_path / "notify.env"
    notify_conf.write_text("NOTIFY_CHANNEL=test\nNOTIFY_TARGET=test\n", encoding="utf-8")

    def run_case(name, model, models_fail=False):
        tdir = tasks_dir / name
        tdir.mkdir()
        (tdir / "prompt.md").write_text("hi\n", encoding="utf-8")
        (tdir / "meta.env").write_text(
            f"ID={name}\n"
            "AGENT=agy\n"
            f"NAME={name}\n"
            f"CWD={tmp_path}\n"
            "RESUME=''\n"
            f"MODEL={model}\n"
            "EFFORT=low\n"
            "TIMEOUT=30\n"
            "DEADLINE='test'\n"
            f"DEADLINE_EPOCH={int(time.time()) + 900}\n"
            "NOTIFY=none\n"
            "CREATED=now\n",
            encoding="utf-8",
        )
        env = os.environ.copy()
        env.update(
            {
                "AGENT_DISPATCH_PATH_PREFIX": str(fake_bin),
                "AGENT_DISPATCH_LOCKDIR": str(lock_dir),
                "AGENT_DISPATCH_TASKS_DIR": str(tasks_dir),
                "AGENT_DISPATCH_NOTIFY_CONF": str(notify_conf),
                "AGENT_DISPATCH_OPS": str(RUNNER.parent / "task_queue_ops.py"),
                "MIN_RUN_SEC": "30",
                "FAKE_AGY_MODELS_FAIL": "1" if models_fail else "0",
            }
        )
        proc = subprocess.run(
            ["bash", str(RUNNER / "run-agent.sh"), str(tdir)],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        result = {}
        for line in (tdir / "result.env").read_text(encoding="utf-8").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                result[k] = v.strip("'")
        run_log = (tdir / "run.log").read_text(encoding="utf-8", errors="replace")
        return proc.returncode, result, run_log

    for model in ("gemini-4-neon-medium", "gemini-4-carbon-low", "gemini-4-hydrogen-low"):
        rc, result, run_log = run_case(f"ok-{model}", model)
        assert rc == 0, (model, result, run_log)
        assert result["STATE"] == "ok"
        assert result["MODEL_USED"] == model

    rc, result, _ = run_case("bad-argon", "gemini-4-argon-low")
    assert rc != 0
    assert result["STATE"] == "blocked"
    assert result["FAILURE_REASON"] == "invalid_agy_model"

    rc, result, run_log = run_case("fallback-hydrogen", "gemini-4-hydrogen-low", models_fail=True)
    assert rc == 0
    assert result["STATE"] == "ok"
    assert "falling back to Hydrogen" in run_log

    rc, result, run_log = run_case("fallback-reject-neon", "gemini-4-neon-medium", models_fail=True)
    assert rc != 0
    assert result["STATE"] == "blocked"
    assert result["FAILURE_REASON"] == "invalid_agy_model"
    assert "falling back to Hydrogen" in run_log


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
