"""The host-triggered cron runner: prompt, ledger, market_closed and one revise."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from clawock.automation import cron_run
from clawock.utilities import PACKAGED_UTILITIES


def _args(tmp_path: Path, **overrides) -> SimpleNamespace:
    values = dict(
        mode="pipeline",
        job="港股午后快报",
        workspace=tmp_path,
        ledger=tmp_path / "runs.jsonl",
        mcode="mcode",
        model="minimax/MiniMax-M3.1-Flash",
        effort="low",
        prompt_mode="work",
        permission="full",
        timeout=30,
        max_steps=3,
        tag="t",
        dry_run=False,
        budget=3800,
        context_file=None,
        prose_out=None,
        market=None,
        phase=None,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def test_json_tail_ignores_progress_lines():
    assert cron_run._json_tail('step\n{"status": "ok", "sessionId": "s1"}\n') == {
        "status": "ok",
        "sessionId": "s1",
    }
    assert cron_run._json_tail("not json") == {}


def test_write_prompt_names_the_budget_and_forbids_submit(tmp_path):
    (tmp_path / "skills" / "_shared").mkdir(parents=True)
    ctx = tmp_path / "packet" / "context.json"
    ctx.parent.mkdir()
    ctx.write_text("{}", encoding="utf-8")
    prose = ctx.parent / "prose.md"
    prompt = cron_run.write_prompt(tmp_path, ctx, prose, "hk", "pm", budget=3868)
    assert "≤ 3868 字" in prompt
    assert "5000 字是硬上限" in prompt
    assert "不要调用 clawock/submit" in prompt
    assert str(prose) in prompt


def test_mcode_command_carries_the_same_session_on_revision(tmp_path):
    args = _args(tmp_path)
    write = cron_run._mcode_cmd(args)
    revise = cron_run._mcode_cmd(args, session="mvs_123")
    assert "--session" not in write
    assert revise[revise.index("--session") + 1] == "mvs_123"
    assert "--effort" in revise and revise[revise.index("--effort") + 1] == "low"


def test_pipeline_stops_after_market_closed(tmp_path, monkeypatch):
    args = _args(tmp_path)
    calls = []

    def fake_clawock(_args, argv, _timeout):
        calls.append(argv)
        return 0, {"status": "market_closed"}, "market_closed"

    monkeypatch.setattr(cron_run, "_clawock", fake_clawock)
    rc = cron_run._pipeline(args, {"market": "hk", "phase": "pm"}, "t")
    assert rc == 0
    assert calls[0][:2] == ["report", "prepare"]
    lines = [
        json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()
    ]
    assert [line["event"] for line in lines] == ["prepare"]
    assert lines[0]["status"] == "market_closed"


def test_one_revise_reuses_the_write_session(tmp_path, monkeypatch):
    args = _args(tmp_path)
    packet = tmp_path / "packet"
    packet.mkdir()
    (packet / "prose.md").write_text("draft", encoding="utf-8")
    (packet / "context.json").write_text("{}", encoding="utf-8")
    submitted = 0
    mcode_calls = []

    def fake_clawock(_args, argv, _timeout):
        nonlocal submitted
        if argv[:2] == ["report", "prepare"]:
            return (
                0,
                {
                    "status": "ok",
                    "context_id": "ctx-1",
                    "context": {"prose_path": str(packet / "prose.md")},
                },
                "",
            )
        submitted += 1
        if submitted == 1:
            return (
                0,
                {
                    "status": "revise",
                    "issues": [
                        {"severity": "error", "message": "漏引 SKHY", "path": "/prose"}
                    ],
                },
                "",
            )
        return 0, {"status": "warn", "delivery": {"weixin": "sent"}}, ""

    def fake_mcode(_args, prompt, tag, session=None):
        mcode_calls.append((tag, session))
        return 0, {"sessionId": "mvs_1", "usage": {"totalTokens": 1}}

    monkeypatch.setattr(cron_run, "_clawock", fake_clawock)
    monkeypatch.setattr(cron_run, "_run_mcode", fake_mcode)
    rc = cron_run._pipeline(args, {"market": "hk", "phase": "pm"}, "t")
    assert rc == 0
    assert mcode_calls[0][0] == "t-write"
    assert mcode_calls[1][0] == "t-revise"
    assert mcode_calls[1][1] == "mvs_1"
    lines = [
        json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()
    ]
    submits = [line for line in lines if line["event"] == "submit"]
    assert [line["status"] for line in submits] == ["revise", "warn"]
    assert submits[-1]["after_revise"] is True


def test_registry_exposes_cron_run():
    assert PACKAGED_UTILITIES["cron-run"] == "clawock.automation.cron_run"
    args = cron_run.build_parser().parse_args(["--job", "港股午后快报"])
    assert args.mode == "pipeline"
    assert args.timeout == 1740
    assert args.budget == 3800
