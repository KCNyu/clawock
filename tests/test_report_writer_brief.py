"""Writer brief, prompt wiring, and the mcode native run flags."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

from clawock.harness import report as report_contract
from clawock.reporting import evidence, run
from clawock.reporting.brief import build_brief
from clawock.reporting.writers import mcode
from clawock.reporting.writers import build_prompt
from clawock.reporting.writers.fake import FakeWriter


def _context() -> dict:
    return {
        "status": "ok",
        "market": "hk",
        "phase": "pm",
        "date": "2026-12-11",
        "context_id": "abc123",
        "needs_risk_section": True,
        "holdings": {
            "00100": {
                "ticker": "00100",
                "shares": 160,
                "current_price": 214.4,
                "today_change_pct": 15.02,
                "data_source": "Tencent",
            }
        },
        "anomalies": [
            {"ticker": "00100", "move_pct": 15.02, "reason": "跳空/异动"}
        ],
        "index_direction": {"hsi_pct": -0.87, "hstech_pct": -0.08},
        "signal_count": {"alert": 1},
        "quote_coverage": {"refreshed": 6, "active": 6},
        "peer_scan": {
            "00100": {
                "rank": 1,
                "rank_size": 7,
                "theme": "AI",
                "top_3": [{"ticker": "00100", "pct_1d": 15.02}],
            }
        },
        "plan_context": {
            "open": [
                {
                    "ticker": "00100",
                    "action": "trim_on_rebound",
                    "condition_detail": "反弹站上前高",
                    "condition_price": 195.8,
                    "shares": 20,
                }
            ]
        },
        "risk_debts": [{"ticker": "07226", "type": "hard_stop", "days_open": 120}],
        "mover_news": {"tickers": {"00100": {"status": "no_recent_filing"}}},
        "mover_thesis": {"00100": {"status": "unknown"}},
    }


def test_brief_prints_only_ids_the_binder_can_expand():
    ctx = _context()
    catalog = evidence.build_catalog(ctx)
    brief = build_brief(ctx, catalog, market="hk", phase="pm", budget=3800)
    ids = set(re.findall(r"\{\{([A-Za-z0-9_.\-]+)\}\}", brief))
    assert ids, "the brief must carry placeholders"
    assert not ids - set(catalog), f"unresolvable ids: {sorted(ids - set(catalog))}"
    assert "[[/ctx/" not in brief
    assert "硬性引用清单" in brief
    assert "▎技术面" in brief and "▎操作建议" in brief and "▎风险提示" in brief
    assert "禁减仓名单：无" in brief
    assert "214.4" in brief and "{{holdings.00100.current_price}}" in brief
    assert "跳空/异动" in brief


def test_brief_translates_mover_news_status_instead_of_leaking_enums():
    ctx = _context()
    ctx["mover_news"]["tickers"]["00100"]["status"] = "found"
    brief = build_brief(
        ctx, evidence.build_catalog(ctx), market="hk", phase="pm", budget=3800
    )
    assert "公告状态：本窗口查到近期公告" in brief
    assert "公告状态：found" not in brief


def test_brief_states_the_news_and_mover_obligations():
    ctx = _context()
    ctx["live_information"] = {
        "summary": {
            "00100": [
                {
                    "title": "MiniMax 发布",
                    "cite": "《MiniMax 发布》（本条可引用）",
                    "source": "google_news",
                    "published_at": "2026-12-11T05:11:26+00:00",
                    "stale": False,
                    "grade": "primary",
                }
            ]
        }
    }
    catalog = evidence.build_catalog(ctx)
    brief = build_brief(ctx, catalog, market="hk", phase="pm", budget=3800)
    assert "逐票资讯至少一条" in brief
    assert "异动标的各引一次" in brief
    assert "已刷新行情 {{quote_coverage.refreshed}}，在场持仓 {{quote_coverage.active}}" in brief
    assert "00100" in brief


def test_section_requirements_skip_absent_roots_and_unasked_risk():
    ctx = _context()
    ctx.pop("risk_debts")
    ctx["needs_risk_section"] = False
    requirements = report_contract.section_reference_requirements(ctx)
    assert "▎技术面" in requirements
    assert "▎操作建议" in requirements
    assert "▎风险提示" not in requirements
    ctx.pop("quote_coverage")
    assert "▎技术面" not in report_contract.section_reference_requirements(ctx)


def test_prompt_inlines_rules_brief_and_output_contract(tmp_path):
    rules = tmp_path / "skills" / "_shared"
    rules.mkdir(parents=True)
    (rules / "report-writer-rules.md").write_text("writer rules", encoding="utf-8")
    (rules / "report-analysis-hk.md").write_text("hk analysis", encoding="utf-8")
    brief = tmp_path / "packet" / "writer-brief.md"
    brief.parent.mkdir()
    brief.write_text(
        "## 硬性引用清单\n- 现价 {{holdings.00100.current_price}}", encoding="utf-8"
    )
    base = dict(
        workspace=tmp_path,
        context_file=tmp_path / "ctx.json",
        evidence_file=tmp_path / "evidence.json",
        prose_out=tmp_path / "packet" / "prose.md",
        data_refs_out=tmp_path / "packet" / "refs.json",
        market="hk",
        phase="pm",
        job="job",
        brief=brief,
    )
    tools_prompt = build_prompt(run.WriteRequest(**base), writer_name="mcode")
    assert "writer rules" in tools_prompt and "hk analysis" in tools_prompt
    assert "{{holdings.00100.current_price}}" in tools_prompt
    assert "[[/ctx/" not in tools_prompt
    assert str(base["prose_out"]) in tools_prompt

    single = build_prompt(
        run.WriteRequest(**base, single_shot=True), writer_name="mcode"
    )
    assert "最后一条消息" in single
    assert str(base["prose_out"]) not in single
    # Static prefix stays byte-identical across phases/budgets/briefs for cacheability.
    other_brief = tmp_path / "packet" / "writer-brief-2.md"
    other_brief.write_text("## 硬性引用清单\n- 现价 {{holdings.00100.current_price}} 变更", encoding="utf-8")
    single_other = build_prompt(
        run.WriteRequest(**{**base, "phase": "close", "budget": 3200, "brief": other_brief}, single_shot=True),
        writer_name="mcode",
    )
    marker = "## 当前任务\n"
    assert marker in single and marker in single_other
    assert single.split(marker, 1)[0] == single_other.split(marker, 1)[0]


def _fake_exec(monkeypatch, output: str = "正文 {{holdings.00100.current_price}}"):
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "status": "succeeded",
                    "sessionId": "mvs_1",
                    "output": output,
                    "usage": {"totalTokens": 10},
                }
            ),
            stderr="",
        )

    monkeypatch.setattr(mcode.subprocess, "run", fake_run)
    return calls


def _request(tmp_path: Path, **overrides):
    packet = tmp_path / "packet"
    packet.mkdir(exist_ok=True)
    values = dict(
        workspace=tmp_path,
        context_file=packet / "context.json",
        evidence_file=packet / "evidence.json",
        prose_out=packet / "prose.draft.md",
        data_refs_out=packet / "data_refs.json",
        market="hk",
        phase="pm",
        job="job",
        options={"mcode": "mcode"},
    )
    values.update(overrides)
    return run.WriteRequest(**values)


def test_mcode_writer_uses_the_native_lean_flags(tmp_path, monkeypatch):
    calls = _fake_exec(monkeypatch)
    request = _request(tmp_path)
    draft = mcode.McodeWriter().generate(request)
    cmd = calls[0]
    assert "--no-ptc" in cmd
    assert cmd[cmd.index("--max-steps") + 1] == "24"
    assert "--system-prompt-file" in cmd
    assert "--mode" not in cmd
    assert Path(cmd[cmd.index("--system-prompt-file") + 1]).read_text() == (
        mcode.WRITER_PERSONA
    )
    assert draft.session == "mvs_1"


def test_mcode_single_shot_runs_lightweight_and_parses_the_reply(tmp_path, monkeypatch):
    calls = _fake_exec(
        monkeypatch,
        "正文 {{holdings.00100.current_price}}\nREFS: holdings.00100.current_price",
    )
    request = _request(tmp_path, single_shot=True)
    mcode.McodeWriter().generate(request)
    assert "--mode" in calls[0]
    assert calls[0][calls[0].index("--mode") + 1] == "lightweight"
    assert request.prose_out.read_text() == (
        "正文 {{holdings.00100.current_price}}\n"
    )
    assert json.loads(request.data_refs_out.read_text()) == {
        "ids": ["holdings.00100.current_price"]
    }


def test_mcode_single_shot_revision_carries_the_draft_and_brief(tmp_path, monkeypatch):
    _fake_exec(monkeypatch, "修订稿")
    (tmp_path / "packet").mkdir()
    brief = tmp_path / "packet" / "writer-brief.md"
    brief.write_text("BRIEF {{holdings.00100.current_price}}", encoding="utf-8")
    request = _request(tmp_path, single_shot=True, brief=brief)
    request.prose_out.write_text("旧草稿正文", encoding="utf-8")
    request.data_refs_out.write_text('{"ids":["stale"]}')
    draft = SimpleNamespace(prose_path=request.prose_out, session="")
    mcode.McodeWriter().revise(
        request, draft, [{"severity": "error", "message": "漏引 03032", "path": "/prose"}]
    )
    prompt = (request.prose_out.parent / "writer-prompt.txt").read_text()
    assert "旧草稿正文" in prompt
    assert "{{holdings.00100.current_price}}" in prompt
    assert "漏引 03032" in prompt
    assert request.prose_out.read_text() == "修订稿\n"
    assert not request.data_refs_out.exists()


def test_bind_failure_gets_one_writer_repair(tmp_path, monkeypatch):
    monkeypatch.setattr(
        evidence.prose_claims,
        "reference_contract",
        lambda _ctx: (
            {},
            {
                "/ctx/holdings/00100/current_price": {
                    "token": "[[/ctx/holdings/00100/current_price]]"
                },
            },
        ),
    )
    packet = tmp_path / "packet"
    packet.mkdir()
    (packet / "context.json").write_text(
        json.dumps({"context_id": "c1", "market": "hk", "phase": "pm", "holdings": {"00100": {"current_price": 123.4}}}),
        encoding="utf-8",
    )
    final = packet / "prose.md"
    args = SimpleNamespace(
        job="job",
        writer="fake",
        workspace=tmp_path,
        ledger=tmp_path / "runs.jsonl",
        mcode="mcode",
        openclaw="openclaw",
        openclaw_agent="rick",
        openclaw_session_key=None,
        model="",
        effort="",
        prompt_mode="work",
        permission="full",
        timeout=30,
        max_steps=3,
        budget=3800,
        dry_run=False,
        tag="t",
        no_brief=True,
        single_shot=False,
        mcode_ptc=False,
        system_prompt="persona",
    )

    class RepairingWriter(FakeWriter):
        def generate(self, request):
            return self._draft(request, "现价 {{holdings.99999.price}}", "s")

        def revise(self, request, draft, issues):
            assert any("99999" in issue["message"] for issue in issues)
            return self._draft(
                request, "现价 {{holdings.00100.current_price}}", draft.session
            )

    def fake_clawock(_args, argv, _timeout):
        if argv[:2] == ["report", "prepare"]:
            return (
                0,
                {"status": "ok", "context_id": "c1", "context": {"complete": True, "prose_path": str(final)}},
                "",
            )
        return 0, {"status": "warn", "delivery": {"wechat_sent": True}}, ""

    monkeypatch.setattr(run, "_clawock", fake_clawock)
    monkeypatch.setattr(run, "get_writer", lambda _name: RepairingWriter())
    assert run._pipeline(args, {"market": "hk", "phase": "pm"}, "t") == 0
    assert final.read_text() == "现价 [[/ctx/holdings/00100/current_price]]"
    lines = [
        json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()
    ]
    assert [line["event"] for line in lines if line["event"] == "bind_revise"] == [
        "bind_revise"
    ]


def test_metric_examples_bind_without_duplicate_readings(tmp_path):
    from clawock import prose_claims
    from clawock.reporting.writers.base import build_revise_prompt

    ctx = dict(_context(), prose_claims_version=2, plan_context={},
               session_review={"plan_status": "unavailable"}, signal_count={"alert": 0})
    catalog = evidence.build_catalog(ctx)
    brief = build_brief(ctx, catalog, market="hk", phase="pm", budget=3800)
    assert "无法对账" in brief and "本代无未成交计划" not in brief
    examples = [line for line in brief.splitlines() if line.startswith("正文写法：")]
    assert len(examples) == 3
    bound, used = evidence.render("\n".join(examples), catalog)
    assert {"index_direction.hsi_pct", "signal_count.alert", "quote_coverage.active"} <= set(used)
    assert prose_claims.literal_issue(bound) is None
    bad = "恒指 -0.87% {{index_direction.hsi_pct}}\n预警 0 只 {{signal_count.alert}}"
    issue = prose_claims.literal_issue(evidence.render(bad, catalog)[0])
    assert "-0.87%" in issue and "0 只" in issue
    path = tmp_path / "brief.md"
    path.write_text(brief)
    request = _request(tmp_path, brief=path, single_shot=True)
    draft = FakeWriter()._draft(request, bad, "test")
    prompt = build_revise_prompt(request, draft, [{"severity": "error", "message": issue}])
    assert "逐行排查全文同类错误" in prompt and "删除旁边手写的读数与单位" in prompt


def test_peer_snapshot_brief_requires_standalone_line_without_punctuation():
    ctx = dict(
        _context(),
        prose_claims_version=2,
        peer_scan={
            "00100": {
                "theme": "HK AI",
                "rank": 6,
                "rank_size": 7,
                "top_3": [
                    {"ticker": "03317", "pct_1d": 7.32},
                    {"ticker": "02513", "pct_1d": 4.32},
                ],
            }
        },
    )
    catalog = evidence.build_catalog(ctx)
    brief = build_brief(ctx, catalog, market="hk", phase="close", budget=3800)
    assert "{{peer_scan.00100.snapshot}}（独占一行，同行勿加前缀、标签或标点）" in brief
    assert "00100 → {{peer_scan.00100.snapshot}}" not in brief
    assert "板块全景（top_3）至少一条：{{peer_scan.00100.snapshot}}" in brief
    assert "整行令牌独占一行，同行不加前缀、项目符号、标题、解释或句末标点" in brief


def test_unranked_peer_example_is_whole_line_or_absent():
    from clawock.reporting import intraday
    ctx = dict(_context(), prose_claims_version=2, peer_scan={
        t: {"rank": None, "top_3": [{"ticker": t, "pct_1d": 1.5}]} for t in ("CRCL", "SPCX")
    }, leverage_legs=[dict(ticker="RKLX", underlying="RKLB", multiple=2)])
    brief = build_brief(ctx, evidence.build_catalog(ctx), market="us", phase="open", budget=3800)
    for ticker in ("CRCL", "SPCX"):
        assert "{{peer_scan." + ticker + ".snapshot}}" in brief
        assert ticker + " → " not in brief
    assert "leverage_legs.0.snapshot" in intraday._observations(ctx)
