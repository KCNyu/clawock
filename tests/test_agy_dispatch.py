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


# Live snapshot from `agy models` (20 lines: 14 Gemini + 6 Claude).
AGY_MODELS_OUTPUT = "\n".join([
    "gemini-4-neon-high             Gemini 4 Neon (High)",
    "gemini-4-neon-xhigh            Gemini 4 Neon (XHigh)",
    "gemini-4-neon-medium           Gemini 4 Neon (Medium)",
    "gemini-4-neon-low              Gemini 4 Neon (Low)",
    "gemini-4-carbon-medium         Gemini 4 Carbon (Medium)",
    "gemini-4-carbon-high           Gemini 4 Carbon (High)",
    "gemini-4-carbon-low            Gemini 4 Carbon (Low)",
    "gemini-4-hydrogen-high         Gemini 4 Hydrogen (High)",
    "gemini-4-hydrogen-xhigh        Gemini 4 Hydrogen (XHigh)",
    "gemini-4-hydrogen-medium       Gemini 4 Hydrogen (Medium)",
    "gemini-4-hydrogen-low          Gemini 4 Hydrogen (Low)",
    "gemini-pro-orchestrator-neon   Orchestrator (Neon)",
    "gemini-pro-orchestrator        Orchestrator (Carbon)",
    "gemini-pro-orchestrator-argon  Orchestrator (Argon)",
    "claude-opus-5-5-low            Claude Opus 5.5 (Low)",
    "claude-opus-5-5-medium         Claude Opus 5.5 (Medium)",
    "claude-opus-5-5-high           Claude Opus 5.5 (High)",
    "claude-sonnet-5-5-low          Claude Sonnet 5.5 (Low)",
    "claude-sonnet-5-5-medium       Claude Sonnet 5.5 (Medium)",
    "claude-sonnet-5-5-high         Claude Sonnet 5.5 (High)",
])


@pytest.fixture(autouse=True)
def _isolated_models_cache(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_DISPATCH_AGY_MODELS_CACHE", str(tmp_path / "agy-models-cache.json"))


def _mock_models(monkeypatch, stdout=AGY_MODELS_OUTPUT, returncode=0, stderr="", calls=None):
    def fake_run(cmd, **_kwargs):
        assert cmd == ["agy", "models"]
        if calls is not None:
            calls.append(cmd)
        return agy.subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(agy.subprocess, "run", fake_run)


def test_parse_models_output_and_families():
    models, err = agy._parse_models_output(AGY_MODELS_OUTPUT)
    assert err == ""
    assert len(models) == 20
    summary = agy.catalog_summary(models)
    assert len(summary["families"]["gemini-4"]) == 11
    assert len(summary["families"]["orchestrator"]) == 3
    assert len(summary["families"]["claude-5.5"]) == 6
    assert len(summary["quota_groups"]["gemini"]) == 14
    assert len(summary["quota_groups"]["3p"]) == 6
    assert agy.model_quota_group("gemini-4-neon-high") == "gemini"
    assert agy.model_quota_group("gemini-pro-orchestrator-neon") == "gemini"
    assert agy.model_quota_group("claude-opus-5-5-high") == "3p"
    assert agy.model_quota_group("claude-sonnet-5-5-medium") == "3p"

    tab_output = "gemini-4-neon-low\tGemini 4 Neon (Low)\nclaude-opus-5-5-low\tClaude\n"
    assert agy._parse_models_output(tab_output) == (["gemini-4-neon-low", "claude-opus-5-5-low"], "")

    assert agy._parse_models_output("") == ([], "agy models returned empty output")
    assert agy._parse_models_output("deepseek-v4-pro  DeepSeek\n") == ([], "agy models returned no supported models")
    assert agy._parse_models_output('{"models": []}\n') == ([], "unexpected agy models output format")


def test_available_models_disk_cache_and_short_failure_cache(monkeypatch, tmp_path, capsys):
    cache_path = tmp_path / "cache.json"
    monkeypatch.setenv("AGENT_DISPATCH_AGY_MODELS_CACHE", str(cache_path))

    calls = []
    _mock_models(monkeypatch, calls=calls)
    first = agy.available_models()
    second = agy.available_models()
    assert first == second
    assert len(calls) == 1
    assert cache_path.is_file()

    # Expire cache and simulate failure -> visible warning, ModelDiscoveryError, and short fail cache.
    cache_path.unlink()
    fail_calls = []
    _mock_models(monkeypatch, returncode=1, stderr="auth expired", calls=fail_calls)
    with pytest.raises(agy.ModelDiscoveryError, match="exited 1"):
        agy.available_models()
    assert "refusing silent fallback to Hydrogen" in capsys.readouterr().err
    assert len(fail_calls) == 1

    # Second call hits short failure cache without re-invoking `agy models`.
    with pytest.raises(agy.ModelDiscoveryError, match="exited 1"):
        agy.available_models()
    assert "cached" in capsys.readouterr().err
    assert len(fail_calls) == 1


def test_family_rank_and_default_effort_map_invariants():
    available, err = agy._parse_models_output(AGY_MODELS_OUTPUT)
    assert err == ""

    # Orchestrator models are explicitly excluded from family priority even with `-neon`.
    assert agy.is_orchestrator("gemini-pro-orchestrator")
    assert agy.is_orchestrator("gemini-pro-orchestrator-neon")
    assert agy._family_rank("gemini-pro-orchestrator-neon") == len(agy.FAMILY_PRIORITY)
    assert agy.model_effort("gemini-pro-orchestrator-neon") == ""

    for subset in (
        available,
        [m for m in available if "4-neon" not in m],
        [m for m in available if "4-neon" not in m and "4-carbon" not in m],
    ):
        defaults = agy.default_effort_map(subset)
        for effort, chosen in defaults.items():
            assert chosen in subset
            assert not agy.is_orchestrator(chosen)
            assert not agy.is_third_party(chosen)
            assert agy.model_effort(chosen) == effort
            matching = [
                m for m in subset
                if not agy.is_orchestrator(m) and not agy.is_third_party(m) and agy.model_effort(m) == effort
            ]
            assert agy._family_rank(chosen) == min(agy._family_rank(m) for m in matching)


def test_model_policy_dynamic_and_families(monkeypatch, capsys):
    _mock_models(monkeypatch)
    assert agy.model_policy("", "", "") == ("gemini-4-neon-high", "high", "gemini-4-neon-low")
    assert agy.model_policy("", "low", "") == ("gemini-4-neon-low", "low", "gemini-4-neon-medium")
    assert agy.model_policy("", "medium", "") == ("gemini-4-neon-medium", "medium", "gemini-4-neon-low")
    assert agy.model_policy("", "high", "") == ("gemini-4-neon-high", "high", "gemini-4-neon-low")
    assert agy.model_policy("", "xhigh", "") == ("gemini-4-neon-xhigh", "xhigh", "gemini-4-neon-low")
    assert agy.model_policy("", "max", "") == ("gemini-4-neon-xhigh", "xhigh", "gemini-4-neon-low")
    monkeypatch.setattr(sys, "argv", ["agy-stream.py", "models", "", "", ""])
    agy.main()
    assert capsys.readouterr().out.strip() == "gemini-4-neon-high high gemini-4-neon-low"
    assert agy.model_policy("gemini-4-neon-medium", "", "") == ("gemini-4-neon-medium", "medium", "gemini-4-neon-low")
    assert agy.model_policy("gemini-4-carbon-high", "", "") == ("gemini-4-carbon-high", "high", "gemini-4-neon-low")
    assert agy.model_policy("gemini-4-hydrogen-low", "", "") == ("gemini-4-hydrogen-low", "low", "gemini-4-neon-medium")
    assert agy.model_policy("gemini-pro-orchestrator-neon", "", "") == ("gemini-pro-orchestrator-neon", "default", "gemini-4-neon-low")
    # 3P Claude 5.5 models keep effort matching and same-group fallbacks (never mixed into Gemini defaults).
    assert agy.model_policy("claude-sonnet-5-5-medium", "", "") == ("claude-sonnet-5-5-medium", "medium", "claude-sonnet-5-5-low")
    assert agy.model_policy("claude-opus-5-5-high", "high", "") == ("claude-opus-5-5-high", "high", "claude-sonnet-5-5-medium")

    with pytest.raises(ValueError, match="not supported"):
        agy.model_policy("gemini-pro-orchestrator", "medium", "")
    with pytest.raises(ValueError, match="same agy reasoning level"):
        agy.model_policy("gemini-4-neon-low", "medium", "")
    with pytest.raises(ValueError, match="same agy reasoning level"):
        agy.model_policy("claude-sonnet-5-5-medium", "high", "")
    for bad in ("deepseek-official/deepseek-flash", "gemini-4-unknown-low"):
        with pytest.raises(ValueError, match="available agy model ID"):
            agy.model_policy(bad, "", "")
        with pytest.raises(ValueError, match="available agy model IDs"):
            agy.model_policy("", "", bad)


def _assert_agy_default_effort_docs(root: Path):
    import re

    runner = root / "ops/host/agent-dispatch"
    assert agy.DEFAULT_EFFORT == "high"
    readme = (runner / "README.md").read_text(encoding="utf-8")
    assert "| high (default) |" in readme
    assert "| low (default) |" not in readme
    dispatch_sh = (runner / "dispatch.sh").read_text(encoding="utf-8")
    assert "default effort high" in dispatch_sh
    assert "high for agy" in dispatch_sh
    assert "Dispatched-Agent: $AGENT" in dispatch_sh
    assert "Dispatched-Task: $ID" in dispatch_sh
    commands_doc = (root / "docs/reference/commands.md").read_text(encoding="utf-8")
    assert "default effort is `high`" in commands_doc
    assert "Hydrogen low" not in commands_doc
    queue_doc = (root / "docs/architecture/task-queue.md").read_text(encoding="utf-8")
    assert "Default effort (`high`)" in queue_doc

    # Host-local instance file (in CONTEXT_FILES denylist, absent in clean CI checkouts):
    # verify it whenever present on disk so live docs cannot drift from DEFAULT_EFFORT.
    desk_interactive = root / "docs/reference/desk-interactive.md"
    if desk_interactive.is_file():
        desk_text = desk_interactive.read_text(encoding="utf-8")
        assert "Hydrogen low" not in desk_text
        assert "Neon" in desk_text and "high" in desk_text

    # Scan all Markdown docs in the workspace for stale Hydrogen-low default claims.
    stale_re = re.compile(r"defaults?\s+to[^\n.]*Hydrogen\s+low|Hydrogen\s+low", re.IGNORECASE)
    doc_paths = list(root.glob("README*.md"))
    for sub in ("docs", "ops", "examples"):
        base = root / sub
        if base.is_dir():
            doc_paths.extend(sorted(base.rglob("*.md")))
    for path in doc_paths:
        text = path.read_text(encoding="utf-8")
        assert not stale_re.search(text), f"stale agy default in {path.relative_to(root)}"


def test_agy_default_effort_docs_match_code():
    root = Path(__file__).resolve().parents[1]
    _assert_agy_default_effort_docs(root)


def test_agy_default_effort_doc_contract_catches_stale_desk_interactive(tmp_path):
    root = Path(__file__).resolve().parents[1]
    for rel in (
        "ops/host/agent-dispatch/README.md",
        "ops/host/agent-dispatch/dispatch.sh",
        "docs/reference/commands.md",
        "docs/architecture/task-queue.md",
    ):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text((root / rel).read_text(encoding="utf-8"), encoding="utf-8")

    desk = tmp_path / "docs/reference/desk-interactive.md"
    desk.parent.mkdir(parents=True, exist_ok=True)
    desk.write_text(
        "For Antigravity use `dispatch.sh agy`. It defaults to Gemini 4 Hydrogen low.\n",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError):
        _assert_agy_default_effort_docs(tmp_path)

    desk.write_text(
        "For Antigravity use `dispatch.sh agy`. It discovers available models dynamically (defaulting to Gemini 4 Neon high).\n",
        encoding="utf-8",
    )
    _assert_agy_default_effort_docs(tmp_path)


def test_model_policy_carbon_priority_and_no_silent_hydrogen_fallback(monkeypatch, tmp_path, capsys):
    no_neon = "\n".join(line for line in AGY_MODELS_OUTPUT.splitlines() if "4-neon" not in line)
    _mock_models(monkeypatch, stdout=no_neon)
    assert agy.model_policy("", "medium", "") == ("gemini-4-carbon-medium", "medium", "gemini-4-carbon-low")
    # Carbon has no xhigh, so xhigh falls through to Hydrogen while fallback uses Carbon low.
    assert agy.model_policy("", "xhigh", "") == ("gemini-4-hydrogen-xhigh", "xhigh", "gemini-4-carbon-low")

    monkeypatch.setenv("AGENT_DISPATCH_AGY_MODELS_CACHE", str(tmp_path / "fail-cache.json"))
    _mock_models(monkeypatch, returncode=1, stderr="network down")
    with pytest.raises(ValueError, match="model discovery failed"):
        agy.model_policy("", "", "")
    assert "refusing silent fallback to Hydrogen" in capsys.readouterr().err


def test_validate_model_cli_and_discovery_failure(monkeypatch, tmp_path, capsys):
    _mock_models(monkeypatch)
    for model in (
        "gemini-4-neon-medium",
        "gemini-4-carbon-low",
        "gemini-4-hydrogen-low",
        "gemini-pro-orchestrator-neon",
        "claude-sonnet-5-5-medium",
        "claude-opus-5-5-high",
    ):
        monkeypatch.setattr(sys, "argv", ["agy-stream.py", "validate-model", model])
        agy.main()

    for bad in ("gemini-4-argon-low", "deepseek-official/deepseek-flash", ""):
        monkeypatch.setattr(sys, "argv", ["agy-stream.py", "validate-model", bad])
        with pytest.raises(SystemExit) as exc:
            agy.main()
        assert exc.value.code == 2

    monkeypatch.setenv("AGENT_DISPATCH_AGY_MODELS_CACHE", str(tmp_path / "fail-validate-cache.json"))
    _mock_models(monkeypatch, returncode=1, stderr="offline")
    for model in ("gemini-4-neon-medium", "gemini-4-hydrogen-low"):
        monkeypatch.setattr(sys, "argv", ["agy-stream.py", "validate-model", model])
        with pytest.raises(SystemExit) as exc:
            agy.main()
        assert exc.value.code == 2
        err = capsys.readouterr().err
        assert "discovery" in err


def test_run_agent_agy_model_validation_and_orchestrator_effort(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    models_calls_file = tmp_path / "models.calls"
    fake_agy = fake_bin / "agy"
    fake_agy.write_text(
        "#!/usr/bin/env bash\n"
        "if [ \"${1:-}\" = models ]; then\n"
        f"  echo call >> \"{models_calls_file}\"\n"
        "  if [ \"${FAKE_AGY_MODELS_FAIL:-0}\" = 1 ]; then echo 'auth failed' >&2; exit 1; fi\n"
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
    shared_cache = tmp_path / "shared-agy-models.json"

    def run_case(name, model, models_fail=False, cache_file=shared_cache):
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
                "AGENT_DISPATCH_DIR": str(RUNNER),
                "AGENT_DISPATCH_AGY_MODELS_CACHE": str(cache_file),
                "AGENT_DISPATCH_QUEUE_POLL_SEC": "0.05",
                "AGENT_DISPATCH_POLL_SEC": "0.05",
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

    for model, expected_effort in (
        ("gemini-4-neon-medium", "medium"),
        ("gemini-4-carbon-low", "low"),
        ("gemini-4-hydrogen-low", "low"),
        ("gemini-pro-orchestrator-neon", "default"),
        ("gemini-pro-orchestrator", "default"),
    ):
        rc, result, run_log = run_case(f"ok-{model}", model)
        assert rc == 0, (model, result, run_log)
        assert result["STATE"] == "ok"
        assert result["AGENT"] == "agy"
        assert result["MODEL_USED"] == model
        assert result["EFFORT_USED"] == expected_effort

    # All 5 runs shared the TTL disk cache -> `agy models` was invoked only once.
    assert len(models_calls_file.read_text(encoding="utf-8").splitlines()) == 1

    rc, result, _ = run_case("bad-argon", "gemini-4-argon-low")
    assert rc != 0
    assert result["STATE"] == "blocked"
    assert result["FAILURE_REASON"] == "invalid_agy_model"

    # Without cache, discovery failure blocks Neon explicitly with a visible warning (no silent Hydrogen fallback).
    rc, result, run_log = run_case(
        "fail-neon-no-cache",
        "gemini-4-neon-medium",
        models_fail=True,
        cache_file=tmp_path / "fail-only-cache.json",
    )
    assert rc != 0
    assert result["STATE"] == "blocked"
    assert result["FAILURE_REASON"] == "invalid_agy_model"
    assert "refusing silent fallback to Hydrogen" in run_log


def test_agy_quota_two_buckets_and_single_bucket_degradation(monkeypatch):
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

    # Missing 5h bucket degrades gracefully.
    payload["command"]["data"]["groups"][0]["buckets"] = [
        {"id": "gemini-weekly", "remaining_fraction": 0.85, "reset_time": "2026-12-13T08:39:16Z"}
    ]
    weekly_only = agy.agy_quota()
    assert weekly_only["weekly"]["remaining"] == 0.85
    assert weekly_only["five_hour"] is None

    # Malformed 5h bucket (bad reset_time or non-numeric fraction) must NOT drop weekly.
    for bad_5h in (
        {"id": "gemini-5h", "remaining_fraction": 0.5, "reset_time": "not-a-timestamp"},
        {"id": "gemini-5h", "remaining_fraction": "oops", "reset_time": "2026-12-06T13:39:16Z"},
        {"id": "gemini-5h", "remaining_fraction": 1.5, "reset_time": "2026-12-06T13:39:16Z"},
        {"id": "gemini-5h"},
    ):
        payload["command"]["data"]["groups"][0]["buckets"] = [
            {"id": "gemini-weekly", "remaining_fraction": 0.8, "reset_time": "2026-12-13T08:39:16Z"},
            bad_5h,
        ]
        degraded = agy.agy_quota()
        assert degraded is not None
        assert degraded["weekly"]["remaining"] == 0.8
        assert degraded["five_hour"] is None


@pytest.mark.parametrize(("bucket_fields", "readable"), [
    ({"remaining_fraction": 1, "reset_time": None}, True),
    ({"remaining_fraction": 1}, True),
    ({"remaining_fraction": 1, "reset_time": "  "}, True),
    ({"remaining_fraction": 0.99}, False),
    ({"remaining_fraction": 0.99, "reset_time": None}, False),
    ({"remaining_fraction": 1, "reset_time": "invalid"}, False),
    ({"remaining_fraction": "invalid", "reset_time": None}, False),
    ({"remaining_fraction": 1.01, "reset_time": None}, False),
])
def test_agy_quota_3p_five_hour_without_reset(monkeypatch, capsys, bucket_fields, readable):
    weekly = {"remaining": 1.0, "reset": "2026-12-13T08:41:56+00:00"}
    buckets = [
        {"id": "3p-weekly", "remaining_fraction": 1, "reset_time": weekly["reset"]},
        {"id": "3p-5h", "window": "5h", **bucket_fields},
    ]
    payload = {"status": "SUCCESS", "command": {"data": {"groups": [{"buckets": buckets}]}}}
    monkeypatch.setattr(agy.subprocess, "run", lambda cmd, **_: subprocess.CompletedProcess(
        cmd, 0, stdout=json.dumps(payload)))
    monkeypatch.setattr(sys, "argv", ["agy-stream.py", "quota", "--json"])

    agy.main()

    expected = {"weekly": weekly}
    if readable:
        expected["five_hour"] = {"remaining": 1.0, "reset": None}
    assert json.loads(capsys.readouterr().out)["groups"]["3p"] == expected


@pytest.mark.parametrize("broken", [
    ["gemini-weekly"], ["gemini-5h"], ["3p-weekly"], ["3p-5h"],
    ["gemini-weekly", "gemini-5h"],
    ["gemini-weekly", "gemini-5h", "3p-weekly", "3p-5h"],
])
def test_bad_agy_quota_buckets_only_remove_their_own_readings(monkeypatch, capsys, broken):
    reset = "2026-12-06T13:41:56+00:00"
    expected = {
        "gemini": {"weekly": "gemini-weekly", "five_hour": "gemini-5h"},
        "3p": {"weekly": "3p-weekly", "five_hour": "3p-5h"},
    }
    groups = [
        {"buckets": [None] + [
            {"id": key, "remaining_fraction": 0, "reset_time": "invalid" if key in broken else reset}
            for key in keys.values()
        ]}
        for keys in expected.values()
    ]
    payload = {"status": "SUCCESS", "command": {"data": {"groups": groups}}}
    monkeypatch.setattr(agy.subprocess, "run", lambda cmd, **_: subprocess.CompletedProcess(
        cmd, 0, stdout=json.dumps(payload)))
    monkeypatch.setattr(sys, "argv", ["agy-stream.py", "quota", "--json"])
    agy.main()
    output = capsys.readouterr().out
    if len(broken) == 4:
        assert agy.agy_quota() is None
        assert not output
        return

    json_reading = json.loads(output)
    reading = agy.agy_quota()
    for group, keys in expected.items():
        valid = {window for window, key in keys.items() if key not in broken}
        assert set(json_reading["groups"].get(group, {})) == valid
        assert agy.group_is_tight(reading, group) is bool(valid)
        full_remaining = {"groups": {group: {window: {"remaining": 1} for window in valid}}}
        assert agy.group_is_healthy(full_remaining, group) is (len(valid) == 2)
        monkeypatch.setattr(sys, "argv", ["agy-stream.py", "quota-reset", "--group", group])
        agy.main()
        assert capsys.readouterr().out.strip() == (
            str(int(agy.datetime.fromisoformat(reset).timestamp())) if valid else "")


def test_quota_reset_epoch_semantics():
    t5 = agy.datetime.fromisoformat("2026-12-06T15:00:00+00:00")
    tw = agy.datetime.fromisoformat("2026-12-13T08:00:00+00:00")

    assert agy.quota_reset_epoch({"five_hour": {"remaining": 0.5, "reset": t5}, "weekly": {"remaining": 0.9, "reset": tw}}) is None
    assert agy.quota_reset_epoch({"five_hour": {"remaining": 0.0, "reset": t5}, "weekly": {"remaining": 0.9, "reset": tw}}) == int(t5.timestamp())
    assert agy.quota_reset_epoch({"five_hour": {"remaining": 0.5, "reset": t5}, "weekly": {"remaining": 0.0, "reset": tw}}) == int(tw.timestamp())
    # Both buckets exhausted: wake at max(reset) so both buckets are non-empty on retry.
    assert agy.quota_reset_epoch({"five_hour": {"remaining": 0.0, "reset": t5}, "weekly": {"remaining": 0.0, "reset": tw}}) == int(tw.timestamp())


def test_dual_group_quota_isolation_and_epoch_zero(monkeypatch):
    payload = {
        "status": "SUCCESS",
        "command": {
            "data": {
                "groups": [
                    {
                        "name": "Gemini Models",
                        "buckets": [
                            {"id": "gemini-weekly", "remaining_fraction": 0.92, "reset_time": "2026-12-13T08:41:56Z"},
                            {"id": "gemini-5h", "remaining_fraction": 0.79, "reset_time": "2026-12-06T13:41:56Z"},
                        ],
                    },
                    {
                        "name": "Claude and GPT models",
                        "buckets": [
                            {"id": "3p-weekly", "remaining_fraction": 1.0, "reset_time": "1970-01-01T00:00:00Z"},
                            {"id": "3p-5h", "remaining_fraction": 1.0, "reset_time": "1970-01-01T00:00:00Z"},
                        ],
                    },
                ]
            }
        },
    }
    monkeypatch.setattr(
        agy.subprocess,
        "run",
        lambda cmd, **_kw: agy.subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr=""),
    )
    usage = agy.agy_quota()
    assert usage["groups"]["gemini"]["weekly"]["remaining"] == 0.92
    assert usage["groups"]["3p"]["weekly"]["remaining"] == 1.0
    assert usage["groups"]["3p"]["weekly"]["reset"] is None
    assert usage["groups"]["3p"]["five_hour"]["reset"] is None
    line = agy.format_quota_line(usage)
    assert "Gemini" in line and "3P(Claude)" in line and "未消耗" in line

    # Exhausting 3p must NOT trigger a Gemini reset, and exhausting Gemini must NOT trigger a 3p reset.
    t5 = agy.datetime.fromisoformat("2026-12-06T15:00:00+00:00")
    tw = agy.datetime.fromisoformat("2026-12-13T08:00:00+00:00")
    isolated = {
        "groups": {
            "gemini": {"five_hour": {"remaining": 0.8, "reset": t5}, "weekly": {"remaining": 0.9, "reset": tw}},
            "3p": {"five_hour": {"remaining": 0.0, "reset": t5}, "weekly": {"remaining": 0.95, "reset": tw}},
        }
    }
    assert agy.quota_reset_epoch(isolated, group="gemini") is None
    assert agy.quota_reset_epoch(isolated, group="3p") == int(t5.timestamp())


def test_route_model_by_task_type_and_quota_protection():
    available, err = agy._parse_models_output(AGY_MODELS_OUTPUT)
    assert err == ""
    t5 = agy.datetime.fromisoformat("2026-12-06T15:00:00+00:00")
    tw = agy.datetime.fromisoformat("2026-12-13T08:00:00+00:00")

    healthy = {
        "groups": {
            "gemini": {"five_hour": {"remaining": 0.8, "reset": t5}, "weekly": {"remaining": 0.9, "reset": tw}},
            "3p": {"five_hour": {"remaining": 1.0, "reset": None}, "weekly": {"remaining": 1.0, "reset": None}},
        }
    }
    r_light = agy.route_model("light", available, healthy)
    assert r_light["model"] == "gemini-4-neon-low"
    assert r_light["fallback"] == "gemini-4-neon-medium"

    r_code_ok = agy.route_model("code", available, healthy)
    assert r_code_ok["model"] == "gemini-4-neon-high"
    assert r_code_ok["fallback"] == "gemini-4-neon-low"

    r_review = agy.route_model("review", available, healthy)
    assert r_review["model"] == "claude-opus-5-5-high"
    assert r_review["fallback"] == "claude-sonnet-5-5-medium"

    # Gemini tight + 3P healthy -> code/issue routes to claude-sonnet-5-5-high instead of burning Gemini.
    gemini_tight = {
        "groups": {
            "gemini": {"five_hour": {"remaining": 0.2, "reset": t5}, "weekly": {"remaining": 0.9, "reset": tw}},
            "3p": {"five_hour": {"remaining": 0.9, "reset": t5}, "weekly": {"remaining": 0.95, "reset": tw}},
        }
    }
    r_code = agy.route_model("issue", available, gemini_tight)
    assert r_code["model"] == "claude-sonnet-5-5-high"
    assert r_code["quota_group"] == "3p"
    assert r_code["fallback"] == "claude-sonnet-5-5-medium"

    # High-only catalog: 3P fallback must NEVER upgrade Sonnet high -> Opus high.
    high_only = ["gemini-4-neon-high", "claude-opus-5-5-high", "claude-sonnet-5-5-high"]
    r_high_issue = agy.route_model("issue", high_only, gemini_tight)
    assert r_high_issue["model"] == "claude-sonnet-5-5-high"
    assert r_high_issue["fallback"] == ""

    # A quota-driven downgrade must not reuse its primary or fall back to high.
    for reduced_catalog in (
        ["gemini-4-neon-medium"], ["gemini-4-neon-medium", "gemini-4-neon-high"]
    ):
        choice = agy.route_model("code", reduced_catalog, gemini_tight)
        assert choice["model"] == "gemini-4-neon-medium"
        assert choice["fallback"] == ""

    # High-only catalog: Opus high may still downgrade to Sonnet high (lower tier, same effort).
    r_high_review = agy.route_model("review", high_only, healthy)
    assert r_high_review["model"] == "claude-opus-5-5-high"
    assert r_high_review["fallback"] == "claude-sonnet-5-5-high"

    # Lowest 3P tier/effort must not upgrade to medium or Opus; Opus-only downgrades by effort.
    assert agy._same_group_fallback("claude-sonnet-5-5-low", "low", available, agy.default_effort_map(available)) == ""
    assert agy._same_group_fallback(
        "claude-opus-5-5-high",
        "high",
        ["claude-opus-5-5-high", "claude-opus-5-5-medium", "claude-opus-5-5-low"],
        {},
    ) == "claude-opus-5-5-medium"

    # The lowest route remains lowest under quota pressure.
    tight_light = agy.route_model("light", available, gemini_tight)
    assert tight_light["model"] == "gemini-4-neon-low"
    assert tight_light["fallback"] == ""

    # Both tight -> code/issue downgrades to Gemini medium.
    both_tight = {
        "groups": {
            "gemini": {"five_hour": {"remaining": 0.2, "reset": t5}, "weekly": {"remaining": 0.15, "reset": tw}},
            "3p": {"five_hour": {"remaining": 0.2, "reset": t5}, "weekly": {"remaining": 0.2, "reset": tw}},
        }
    }
    r_both = agy.route_model("code", available, both_tight)
    assert r_both["model"] == "gemini-4-neon-medium"
    assert r_both["fallback"] == "gemini-4-neon-low"

    # 3P tight + Gemini healthy -> review/arch routes to orchestrator.
    tp_tight = {
        "groups": {
            "gemini": {"five_hour": {"remaining": 0.8, "reset": t5}, "weekly": {"remaining": 0.9, "reset": tw}},
            "3p": {"five_hour": {"remaining": 0.2, "reset": t5}, "weekly": {"remaining": 0.9, "reset": tw}},
        }
    }
    r_arch = agy.route_model("arch", available, tp_tight)
    assert r_arch["model"] == "gemini-pro-orchestrator-neon"
    assert r_arch["fallback"] == "gemini-4-neon-low"

    # Hard constraint: patrol is rejected.
    with pytest.raises(ValueError, match="opencode"):
        agy.route_model("patrol", available, healthy)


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
