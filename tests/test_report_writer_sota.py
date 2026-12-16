"""Regression tests for the 4-layer SOTA report writer architecture and P0 fixes."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from clawock.automation import workflow_outcomes
from clawock.harness import chat_card, validation
from clawock.providers import openclaw as openclaw_provider
from clawock.reporting import brief, evidence, policy
from clawock.reporting.writers import (
    ErrorClass,
    NormalizedUsage,
    WriteRequest,
    WriterDraft,
    WriterError,
    classify_error,
    describe_writers,
    get_capabilities,
    load_builtin,
    normalize_single_shot_output,
)
from clawock.reporting.writers.mcode import McodeWriter
from clawock.reporting.writers.openclaw import OpenClawWriter
from clawock.scheduling import load_contract, report_execution_for_slot


# ── Layer 1: Declarative manifest & crontab planner ──────────────────────────


def test_cron_contract_declares_all_six_report_slots():
    contract = load_contract()
    spec = contract["report_execution"]
    assert set(spec["slots"]) == {
        "hk-open", "hk-mid", "hk-pm", "hk-close", "us-open", "us-close",
    }
    pm = report_execution_for_slot(contract, "hk", "pm")
    assert pm is not None
    assert pm["writer"] == "mcode"
    assert pm["model"] == "minimax/MiniMax-M3.1-Flash"
    assert pm["authoring_mode"] == "strict"
    assert pm["research_policy"] == "anomaly_only"
    assert pm["fallback_policy"] == "minimax_strict_v1"
    assert pm["runner"] == "host"


def test_sync_report_schedules_plans_add_and_remove_cleanly():
    import importlib.util

    script = Path(__file__).resolve().parents[1] / "ops" / "host" / "sync_report_schedules.py"
    spec = importlib.util.spec_from_file_location("sync_report_schedules", script)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    contract = load_contract()
    at = datetime(2026, 12, 16, 6, 0, tzinfo=timezone.utc)
    watchdog_line = (
        '53 22 * * 1-5 /root/.local/bin/clawock-report-watchdog '
        '--market us --phase open --job-name "美股开盘报告" >> /tmp/wd.log 2>&1\n'
    )
    diffs, rendered = mod.plan_crontab_changes(contract, watchdog_line, at=at)
    assert len(diffs) == 6
    assert all(d["action"] == "add" for d in diffs)
    assert {d["job"] for d in diffs} == {
        "港股开盘报告",
        "港股午盘报告",
        "港股午后快报",
        "港股收盘报告",
        "美股开盘报告",
        "美股收盘报告",
    }
    assert "33 13 * * 1-5" in rendered
    assert "33 22 * * 1-5" in rendered
    assert "3 5 * * 2-6" in rendered
    assert watchdog_line.strip() in rendered
    # Re-planning against the rendered crontab yields zero drift.
    diffs2, _ = mod.plan_crontab_changes(contract, rendered, at=at)
    assert diffs2 == []
    # Rolling one slot back to openclaw removes only its host-trigger row.
    import copy
    rolled = copy.deepcopy(contract)
    rolled["report_execution"]["slots"]["us-open"]["runner"] = "openclaw"
    diffs3, rendered3 = mod.plan_crontab_changes(rolled, rendered, at=at)
    assert len(diffs3) == 1
    assert diffs3[0]["action"] == "remove"
    assert diffs3[0]["job"] == "美股开盘报告"
    assert watchdog_line.strip() in rendered3


# ── Layer 2: Writer capability contract, normalized usage & adapter parity ───


def test_writer_registry_exposes_capabilities():
    load_builtin()
    desc = describe_writers()
    assert {"mcode", "openclaw", "fake"}.issubset(desc)
    mc = get_capabilities("mcode")
    oc = get_capabilities("openclaw")
    assert mc.single_shot is True and mc.single_shot_revise is True
    assert mc.supports_standard_mode_retry is True
    assert oc.single_shot is True and oc.single_shot_revise is True


def test_error_classification_and_refs_normalization():
    assert classify_error("400 input new_sensitive (1026)") == ErrorClass.SENSITIVE_INPUT
    assert classify_error("mcode failed: output new_sensitive (1027)") == ErrorClass.SENSITIVE_OUTPUT
    assert classify_error("LLM request failed.") == ErrorClass.UPSTREAM_SENTINEL
    assert classify_error("timed out after 45s") == ErrorClass.TIMEOUT
    assert classify_error("HTTP 429 rate limit") == ErrorClass.RATE_LIMIT
    assert classify_error('Model "x" is not available for route') == ErrorClass.CONFIG_ERROR

    prose, refs = normalize_single_shot_output(
        "```markdown\n▎情绪面\n正文内容。\nREFS: {{holdings.00100.current_price}}, peer_scan.00100.rank\n```"
    )
    assert prose == "▎情绪面\n正文内容。"
    assert refs == ["holdings.00100.current_price", "peer_scan.00100.rank"]


def test_openclaw_writer_strips_refs_parses_agent_meta_and_stays_single_shot_on_revise(
    tmp_path, monkeypatch
):
    brief_file = tmp_path / "writer-brief.md"
    brief_file.write_text("# 写作包\n", encoding="utf-8")
    req = WriteRequest(
        workspace=tmp_path,
        context_file=tmp_path / "context.json",
        evidence_file=tmp_path / "evidence.json",
        prose_out=tmp_path / "prose.draft.md",
        data_refs_out=tmp_path / "data_refs.json",
        market="hk",
        phase="pm",
        job="港股午后快报",
        model="minimax/MiniMax-M3.1-Flash",
        effort="low",
        brief=brief_file,
        single_shot=True,
        options={"openclaw": "openclaw", "agent": "main"},
    )
    seen_cmds = []

    def fake_run(cmd, **_kwargs):
        seen_cmds.append(cmd)
        payload = {
            "runId": "run-1",
            "status": "ok",
            "result": {
                "payloads": [
                    {
                        "text": "▎情绪面\n正文。\nREFS: {{holdings.00100.current_price}}, index_direction.hsi_pct"
                    }
                ],
                "meta": {
                    "agentMeta": {
                        "sessionId": "sess-real-123",
                        "provider": "minimax",
                        "model": "MiniMax-M3.1-Flash",
                        "usage": {"input": 20000, "output": 1500, "total": 21500},
                    }
                },
            },
        }
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr("clawock.reporting.writers.openclaw.subprocess.run", fake_run)
    writer = OpenClawWriter()
    draft = writer.generate(req)
    assert draft.session == "sess-real-123"
    assert draft.elapsed_s >= 0.0
    assert draft.normalized_usage is not None
    assert draft.normalized_usage.input_tokens == 20000
    assert draft.normalized_usage.output_tokens == 1500
    assert draft.normalized_usage.cost_usd_list is not None
    assert "REFS:" not in draft.prose_path.read_text(encoding="utf-8")
    assert json.loads(req.data_refs_out.read_text(encoding="utf-8")) == {
        "ids": ["holdings.00100.current_price", "index_direction.hsi_pct"]
    }
    assert "--session-key" in seen_cmds[0]

    # Single-shot revise must inline brief/draft and NOT pass file paths or --session-id.
    writer.revise(req, draft, [{"severity": "error", "message": "fix"}])
    prompt_sent = (tmp_path / "writer-prompt.txt").read_text(encoding="utf-8")
    assert "不要调用任何工具" in prompt_sent
    assert "--session-id" not in seen_cmds[1]


def test_openclaw_writer_rejects_upstream_sentinel_string(tmp_path, monkeypatch):
    req = WriteRequest(
        workspace=tmp_path,
        context_file=tmp_path / "context.json",
        evidence_file=tmp_path / "evidence.json",
        prose_out=tmp_path / "prose.draft.md",
        data_refs_out=tmp_path / "data_refs.json",
        market="hk",
        phase="pm",
        job="港股午后快报",
        single_shot=True,
        options={"openclaw": "openclaw", "agent": "main"},
    )
    monkeypatch.setattr(
        "clawock.reporting.writers.openclaw.subprocess.run",
        lambda *_a, **_kw: SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"status": "ok", "result": {"payloads": [{"text": "LLM request failed."}]}}),
            stderr="",
        ),
    )
    with pytest.raises(WriterError) as exc_info:
        OpenClawWriter().generate(req)
    assert exc_info.value.error_class == ErrorClass.UPSTREAM_SENTINEL


# ── Layer 3: Declarative fallback policy engine ──────────────────────────────


def test_policy_sanitizes_brief_on_1026_and_recovers_without_model_swap(tmp_path):
    brief_path = tmp_path / "writer-brief.md"
    brief_path.write_text(
        "# 本代写作包\n"
        "- 标的 {{anomalies.0.ticker}}（07709）｜今日变动 +4.54% {{anomalies.0.move_pct}}\n"
        "  - [1] 《敏感标题》（某敏感源，12-15 12:27） → {{live_information.summary.07709.0.cite}}\n",
        encoding="utf-8",
    )
    req = WriteRequest(
        workspace=tmp_path,
        context_file=tmp_path / "context.json",
        evidence_file=tmp_path / "evidence.json",
        prose_out=tmp_path / "prose.draft.md",
        data_refs_out=tmp_path / "data_refs.json",
        market="hk",
        phase="pm",
        job="港股午后快报",
        model="minimax/MiniMax-M3.1-Flash",
        brief=brief_path,
        single_shot=True,
    )

    seen_briefs = []

    class DummyWriter:
        name = "mcode"
        capabilities = McodeWriter.capabilities

        def generate(self, r: WriteRequest) -> WriterDraft:
            txt = r.brief.read_text(encoding="utf-8") if r.brief else ""
            seen_briefs.append((r.model, txt, r.options.get("lightweight", True)))
            if "敏感标题" in txt:
                raise WriterError(
                    "400 input new_sensitive (1026)",
                    error_class=ErrorClass.SENSITIVE_INPUT,
                    elapsed_s=12.0,
                )
            r.prose_out.write_text("▎情绪面\n脱敏恢复正文。\n", encoding="utf-8")
            return WriterDraft(
                prose_path=r.prose_out,
                model=r.model,
                elapsed_s=15.0,
                normalized_usage=NormalizedUsage(input_tokens=3000, output_tokens=1000, total_tokens=4000),
            )

    outcome = policy.execute_writer_with_policy(
        DummyWriter(), req, policy.get_policy("minimax_strict_v1")
    )
    assert outcome.ok
    assert len(seen_briefs) == 2
    assert seen_briefs[0][0] == seen_briefs[1][0] == "minimax/MiniMax-M3.1-Flash"
    assert "敏感标题" not in seen_briefs[1][1]
    assert "{{live_information.summary.07709.0.cite}}" in seen_briefs[1][1]
    assert seen_briefs[1][2] is True  # stayed in fast lightweight mode
    assert len(outcome.transitions) == 1
    assert outcome.transitions[0].action == policy.RecoveryAction.SANITIZE_BRIEF_RETRY.value
    assert outcome.transitions[0].redacted_lines == 1


def test_policy_handles_1027_and_fails_closed_when_exhausted(tmp_path):
    brief_path = tmp_path / "writer-brief.md"
    brief_path.write_text("# 本代写作包\n- 无新闻\n", encoding="utf-8")
    req = WriteRequest(
        workspace=tmp_path,
        context_file=tmp_path / "context.json",
        evidence_file=tmp_path / "evidence.json",
        prose_out=tmp_path / "prose.draft.md",
        data_refs_out=tmp_path / "data_refs.json",
        market="hk",
        phase="pm",
        job="港股午后快报",
        model="minimax/MiniMax-M3.1-Flash",
        brief=brief_path,
        single_shot=True,
    )

    class Always1027Writer:
        name = "mcode"
        capabilities = McodeWriter.capabilities

        def generate(self, r: WriteRequest) -> WriterDraft:
            raise WriterError(
                "output new_sensitive (1027)",
                error_class=ErrorClass.SENSITIVE_OUTPUT,
                elapsed_s=10.0,
            )

    outcome = policy.execute_writer_with_policy(
        Always1027Writer(), req, policy.get_policy("minimax_strict_v1")
    )
    assert not outcome.ok
    assert outcome.terminal_action == policy.RecoveryAction.FALLBACK_DETERMINISTIC_CARD
    assert [t.action for t in outcome.transitions] == [
        policy.RecoveryAction.STANDARD_MODE_RETRY.value,
        policy.RecoveryAction.FALLBACK_DETERMINISTIC_CARD.value,
    ]


# ── Layer 4: Quality, brief, rendering, validation & outcomes P0 fixes ───────


def test_brief_fixes_anomalies_plan_ack_signal_ranking_and_cross_session_divergence():
    ctx = {
        "context_id": "ctx-p0",
        "market": "hk",
        "phase": "pm",
        "date": "2026-12-16",
        "prose_claims_version": 1,
        "holdings": {
            "00100": {"ticker": "00100", "shares": 160, "current_price": 204.0, "today_change_pct": 5.7},
            "07709": {"ticker": "07709", "shares": 200, "current_price": 14.04, "today_change_pct": 4.54},
        },
        "anomalies": [
            {"ticker": "00100", "move_pct": 5.7, "reason": "跳空/异动"},
        ],
        "mover_news": {"tickers": {"00100": {"status": "no_recent_filing"}}},
        "live_information": {
            "summary": {
                "00100": [
                    {
                        "title": "MiniMax公开可提高模型训练效率专利",
                        "cite": "《MiniMax公开可提高模型训练效率专利》（Sohu，12-16 09:50 HKT）",
                        "source": "Sohu",
                        "published_at": "2026-12-16T01:50:00+00:00",
                        "stale": False,
                    },
                    {
                        "title": "MINIMAX-W(00100)早盘涨超4% 公司推出M4高速版 API价格翻倍",
                        "cite": "《MINIMAX-W(00100)早盘涨超4% 公司推出M4高速版 API价格翻倍》（英为财情，2026-12-16）",
                        "source": "英为财情",
                        "published_at": "2026-12-16",
                        "stale": False,
                    },
                ],
            }
        },
        "peer_scan": {
            "07709": {
                "theme": "存储芯片 / HBM",
                "rank": 5,
                "rank_size": 5,
                "anchor_session": "2026-12-15",
                "anchor_pct_1d": -5.38,
                "top_3": [{"ticker": "MU", "pct_1d": 0.49}],
                "divergence_signal": "MU +0.5% vs self -5.4% (gap +5.9pp)",
            }
        },
        "plan_context": {"open": [], "carried_over": 0},
        "research": {
            "minimax_m4_cicc": {
                "title": "MINIMAX-W午前涨近5% 中金维持跑赢行业评级",
                "publisher": "新浪财经",
                "published_at": "2026-12-16 11:54",
                "url": "https://example.com/cicc",
            }
        },
    }
    catalog = evidence.build_catalog(ctx)
    assert "plan_context.ack" in catalog
    assert catalog["plan_context.ack"]["token"] == "[[/ctx/plan_context|ack]]"

    text = brief.build_brief(ctx, catalog, market="hk", phase="pm", budget=3800, narrative=False)
    # 1. Ticker token separated from "近 240 分钟无新公告"
    assert "标的 {{anomalies.0.ticker}}（展开为代码 00100" in text
    assert "归因令牌 {{anomalies.0.ticker}}；近 240 分钟" not in text
    # Hard defect guard catches garbled "近 00100 暂无新公告" mechanically.
    from clawock.harness import report as report_harness

    assert any(
        "股票代码误置于「近」字后" in iss
        for iss in report_harness.check_prose_hard_defects("近 00100 暂无新公告。", ctx)
    )
    assert report_harness.check_prose_hard_defects("00100 近 240 分钟暂无新公告。", ctx) == []
    # 2. Empty open plans expose {{plan_context.ack}}
    assert "{{plan_context.ack}}" in text
    # 3. High-signal M4 pricing news ranks before weak patent & CICC research is hoisted
    assert text.index("API价格翻倍") < text.index("模型训练效率专利")
    assert "★ 优先外部催化" in text and "{{research.minimax_m4_cicc}}" in text
    # 4. Checklist prefers M4 pricing news over weak patent for 00100
    assert "00100 → {{live_information.summary.00100.1.cite}}" in text
    # 5. Cross-session divergence explicitly notes prior-session anchor
    assert "并非本场 07709 涨跌" in text


def test_chat_card_normalizes_markdown_prefixed_section_markers():
    rendered = chat_card.prose_markdown("## ▎情绪面\n正文一。\n\n### ▎技术面\n正文二。\n")
    assert "## " not in rendered
    assert "### " not in rendered
    assert "**情绪面**" in rendered
    assert "**技术面**" in rendered


def test_validation_negated_reduce_accepts_explicit_refusal_phrases():
    ctx = {"holding_policies": {"SPCH": {"forbid_reduce_advice": True}}}
    assert validation.check_plan_consistency("SPCH 不设置任何减仓动作。", ctx) == []
    assert validation.check_plan_consistency("SPCH 波动较大，但本场不涉及减仓建议。", ctx) == []
    # Affirmative reduce advice must still be caught!
    assert validation.check_plan_consistency("建议对 SPCH 减仓一半。", ctx) != []


def test_shared_url_news_cite_satisfies_both_tickers_without_duplication():
    from clawock.harness import report as report_harness

    shared_item = {
        "title": "SK海力士股价上涨3%",
        "cite": "《SK海力士股价上涨3%》（新浪财经，12-16 12:21 HKT）",
        "source": "新浪财经",
        "published_at": "2026-12-16T04:21:54+00:00",
        "url": "https://example.com/skhy",
        "stale": False,
    }
    ctx = {
        "market": "hk",
        "live_information": {
            "summary": {
                "07709": [shared_item],
                "SKHY": [dict(shared_item)],
            }
        },
    }
    # Citing 07709/0 alone covers SKHY too, avoiding duplicate-citation hard defect.
    assert report_harness._live_news_coverage(
        {"/ctx/live_information/summary/07709/0|cite"}, ctx
    ) == []


def test_workflow_outcomes_reconciles_host_runner_ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    slot = "2026-12-16T13:33:00+08:00"
    (tmp_path / "memory" / ".tmp").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs" / "cron-runs").mkdir(parents=True, exist_ok=True)
    # Seed one workflow-outcomes record with raw_execution=unknown.
    workflow_outcomes.record_stage(
        "港股午后快报",
        "preflight",
        "success",
        slot=slot,
        at=datetime(2026, 12, 16, 5, 33, 17, tzinfo=timezone.utc),
    )
    # Write a host report-run ledger for hk-pm matching the slot.
    ledger_file = tmp_path / "logs" / "cron-runs" / "hk-pm.jsonl"
    ledger_file.write_text(
        "\n".join([
            json.dumps({
                "ts": "2026-12-16T05:33:02+00:00",
                "event": "start",
                "tag": "港股午后快报-20261216-133302-140353",
                "job": "港股午后快报",
                "writer": "mcode",
            }),
            json.dumps({
                "ts": "2026-12-16T05:35:33+00:00",
                "event": "end",
                "tag": "港股午后快报-20261216-133302-140353",
                "job": "港股午后快报",
                "writer": "mcode",
                "status": "succeeded",
                "exit": 0,
            }),
        ]) + "\n",
        encoding="utf-8",
    )
    # Mock OpenClaw SQLite returning a disabled job with no OpenClaw runs.
    monkeypatch.setattr(
        openclaw_provider,
        "read_jobs",
        lambda *_a, **_kw: SimpleNamespace(
            source="sqlite",
            entries=[{"id": "j-hk-pm", "name": "港股午后快报", "enabled": False}],
        ),
    )
    monkeypatch.setattr(
        openclaw_provider,
        "read_runs",
        lambda *_a, **_kw: SimpleNamespace(source="sqlite", entries=[]),
    )
    # Point contract loader to the repo contract (host-triggered hk-pm).
    repo_contract = load_contract(
        Path(__file__).resolve().parents[1] / "config" / "cron-schedules.json"
    )
    monkeypatch.setattr(workflow_outcomes.schedule, "load_contract", lambda *_a, **_kw: repo_contract)

    changed = workflow_outcomes.reconcile_raw_execution()
    assert changed is True
    loaded = workflow_outcomes.load_ledger()
    rec = next(r for r in loaded["records"] if r["job"] == "港股午后快报" and r["slot"] == slot)
    assert rec["raw_execution"]["status"] == "ok"
    assert rec["raw_execution"]["source"] == "runner_ledger"
    assert rec["raw_execution"]["run_id"] == "港股午后快报-20261216-133302-140353"
    assert rec["raw_execution"]["error_present"] is False
