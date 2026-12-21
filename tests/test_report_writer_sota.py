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
    assert len(diffs) == 10
    assert all(d["action"] == "add" for d in diffs)
    assert {d["job"] for d in diffs} == {
        "盘中盯盘", "美股盘中盯盘", "美股盘中盯盘-overnight",
        "盘前深度简报",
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
    from action_examples import refusal
    ctx = {"holding_policies": {"SPCH": {"forbid_reduce_advice": True}}}
    assert refusal("SPCH 不设置任何减仓动作。") == []
    assert refusal("SPCH 波动较大，但本场不涉及减仓建议。") == []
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


@pytest.mark.parametrize(
    "slot_id,job_name,slot_iso,start_utc,end_utc",
    [
        ("hk-open", "港股开盘报告", "2026-12-16T09:33:00+08:00", "2026-12-16T01:33:02+00:00", "2026-12-16T01:34:10+00:00"),
        ("hk-mid", "港股午盘报告", "2026-12-16T12:03:00+08:00", "2026-12-16T04:03:02+00:00", "2026-12-16T04:04:10+00:00"),
        ("hk-pm", "港股午后快报", "2026-12-16T13:33:00+08:00", "2026-12-16T05:33:02+00:00", "2026-12-16T05:34:10+00:00"),
        ("hk-close", "港股收盘报告", "2026-12-16T16:10:00+08:00", "2026-12-16T08:10:02+00:00", "2026-12-16T08:11:10+00:00"),
        ("us-open", "美股开盘报告", "2026-12-16T22:33:00+08:00", "2026-12-16T14:33:02+00:00", "2026-12-16T14:34:10+00:00"),
        ("us-close", "美股收盘报告", "2026-12-16T05:03:00+08:00", "2026-12-15T21:03:02+00:00", "2026-12-15T21:04:10+00:00"),
    ],
)
def test_workflow_outcomes_reconciles_all_six_mode6_host_slots(
    tmp_path, monkeypatch, slot_id, job_name, slot_iso, start_utc, end_utc
):
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    (tmp_path / "memory" / ".tmp").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs" / "cron-runs").mkdir(parents=True, exist_ok=True)
    workflow_outcomes.record_stage(
        job_name,
        "preflight",
        "success",
        slot=slot_iso,
        at=datetime.fromisoformat(start_utc),
    )
    tag = f"{job_name}-{slot_id}-tag"
    (tmp_path / "logs" / "cron-runs" / f"{slot_id}.jsonl").write_text(
        "\n".join([
            json.dumps({"ts": start_utc, "event": "start", "tag": tag, "job": job_name, "writer": "mcode"}),
            json.dumps({"ts": end_utc, "event": "end", "tag": tag, "job": job_name, "writer": "mcode", "status": "succeeded", "exit": 0}),
        ]) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        openclaw_provider,
        "read_jobs",
        lambda *_a, **_kw: SimpleNamespace(
            source="sqlite",
            entries=[{"id": f"j-{slot_id}", "name": job_name, "enabled": False}],
        ),
    )
    monkeypatch.setattr(
        openclaw_provider,
        "read_runs",
        lambda *_a, **_kw: SimpleNamespace(source="sqlite", entries=[]),
    )
    repo_contract = load_contract(
        Path(__file__).resolve().parents[1] / "config" / "cron-schedules.json"
    )
    monkeypatch.setattr(workflow_outcomes.schedule, "load_contract", lambda *_a, **_kw: repo_contract)

    assert workflow_outcomes.reconcile_raw_execution() is True
    loaded = workflow_outcomes.load_ledger()
    rec = next(r for r in loaded["records"] if r["job"] == job_name and r["slot"] == slot_iso)
    assert rec["raw_execution"]["status"] == "ok"
    assert rec["raw_execution"]["source"] == "runner_ledger"
    assert rec["raw_execution"]["run_id"] == tag


def test_mcode_writer_1027_end_to_end_through_policy(tmp_path, monkeypatch):
    brief_path = tmp_path / "writer-brief.md"
    brief_path.write_text(
        "# 本代写作包\n"
        "  - [1] 《敏感标题》（某源，12-16 12:00） → {{live_information.summary.00100.0.cite}}\n",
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
        effort="low",
        brief=brief_path,
        single_shot=True,
        options={"mcode": "mcode"},
    )
    cmds = []

    def fake_run(cmd, **_kwargs):
        cmds.append(cmd)
        if len(cmds) == 1:
            return SimpleNamespace(
                returncode=4,
                stdout=json.dumps({
                    "status": "failed",
                    "error": {"message": "upstream 400 output new_sensitive (1027)"},
                }),
                stderr="",
            )
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({
                "status": "succeeded",
                "sessionId": "mvs-1027-ok",
                "output": "▎情绪面\n1027 脱敏恢复成功。",
                "model": "minimax/MiniMax-M3.1-Flash",
                "usage": {"inputTokens": 3000, "outputTokens": 500, "totalTokens": 3500},
            }),
            stderr="",
        )

    monkeypatch.setattr("clawock.reporting.writers.mcode.subprocess.run", fake_run)
    outcome = policy.execute_writer_with_policy(
        McodeWriter(), req, policy.get_policy("minimax_strict_v1")
    )
    assert outcome.ok
    assert outcome.sensitive_retried is True
    assert len(cmds) == 2
    assert outcome.transitions[0].error_class == ErrorClass.SENSITIVE_OUTPUT.value
    assert outcome.transitions[0].action == policy.RecoveryAction.SANITIZE_BRIEF_RETRY.value
    assert outcome.transitions[0].model == "minimax/MiniMax-M3.1-Flash"


def test_policy_covers_full_three_step_chain_config_abort_and_default_actions(tmp_path):
    brief_path = tmp_path / "writer-brief.md"
    brief_path.write_text(
        "# 本代写作包\n"
        "  - [1] 《敏感标题》（某源，12-16 12:00） → {{live_information.summary.00100.0.cite}}\n",
        encoding="utf-8",
    )
    base_req = WriteRequest(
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

    # 1. Full 3-step chain: sanitize_brief_retry -> standard_mode_retry -> fallback_deterministic_card
    class Always1026Writer:
        name = "mcode"
        capabilities = McodeWriter.capabilities
        calls = 0

        def generate(self, r: WriteRequest) -> WriterDraft:
            self.calls += 1
            raise WriterError("input new_sensitive (1026)", error_class=ErrorClass.SENSITIVE_INPUT, elapsed_s=5.0)

    w_1026 = Always1026Writer()
    out_3 = policy.execute_writer_with_policy(w_1026, base_req, policy.get_policy("minimax_strict_v1"))
    assert not out_3.ok and w_1026.calls == 3
    assert out_3.terminal_action == policy.RecoveryAction.FALLBACK_DETERMINISTIC_CARD
    assert [t.action for t in out_3.transitions] == [
        policy.RecoveryAction.SANITIZE_BRIEF_RETRY.value,
        policy.RecoveryAction.STANDARD_MODE_RETRY.value,
        policy.RecoveryAction.FALLBACK_DETERMINISTIC_CARD.value,
    ]

    # 2. CONFIG_ERROR aborts immediately with 0 retries
    class ConfigErrWriter:
        name = "mcode"
        capabilities = McodeWriter.capabilities
        calls = 0

        def generate(self, r: WriteRequest) -> WriterDraft:
            self.calls += 1
            raise WriterError("mcode is not installed", error_class=ErrorClass.CONFIG_ERROR)

    w_cfg = ConfigErrWriter()
    out_cfg = policy.execute_writer_with_policy(w_cfg, base_req, policy.get_policy("minimax_strict_v1"))
    assert not out_cfg.ok and w_cfg.calls == 1
    assert out_cfg.terminal_action == policy.RecoveryAction.ABORT

    # 3. RATE_LIMIT retries once on same model then falls back to deterministic card
    class RateLimitWriter:
        name = "mcode"
        capabilities = McodeWriter.capabilities
        calls = 0

        def generate(self, r: WriteRequest) -> WriterDraft:
            self.calls += 1
            raise WriterError("HTTP 429 rate limit", error_class=ErrorClass.RATE_LIMIT)

    w_rl = RateLimitWriter()
    out_rl = policy.execute_writer_with_policy(w_rl, base_req, policy.get_policy("minimax_strict_v1"))
    assert not out_rl.ok and w_rl.calls == 2
    assert [t.action for t in out_rl.transitions] == [
        policy.RecoveryAction.SAME_MODEL_RETRY.value,
        policy.RecoveryAction.FALLBACK_DETERMINISTIC_CARD.value,
    ]

    # 4. UNKNOWN falls through to default_actions (FALLBACK_DETERMINISTIC_CARD) without retry
    class UnknownErrWriter:
        name = "mcode"
        capabilities = McodeWriter.capabilities
        calls = 0

        def generate(self, r: WriteRequest) -> WriterDraft:
            self.calls += 1
            raise WriterError("weird upstream 599", error_class=ErrorClass.UNKNOWN)

    w_unk = UnknownErrWriter()
    out_unk = policy.execute_writer_with_policy(w_unk, base_req, policy.get_policy("minimax_strict_v1"))
    assert not out_unk.ok and w_unk.calls == 1
    assert out_unk.terminal_action == policy.RecoveryAction.FALLBACK_DETERMINISTIC_CARD


def test_writer_draft_field_and_null_semantics_parity(tmp_path, monkeypatch):
    from clawock.reporting.writers.fake import FakeWriter

    def make_req(sub: str, **options) -> WriteRequest:
        d = tmp_path / sub
        d.mkdir()
        return WriteRequest(
            workspace=tmp_path,
            context_file=d / "context.json",
            evidence_file=d / "evidence.json",
            prose_out=d / "prose.draft.md",
            data_refs_out=d / "data_refs.json",
            market="hk",
            phase="pm",
            job="港股午后快报",
            model="minimax/MiniMax-M3.1-Flash",
            single_shot=True,
            options=options,
        )

    def fake_run(cmd, **_kwargs):
        if cmd[0] == "mcode":
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps({
                    "status": "succeeded",
                    "sessionId": "m-1",
                    "output": "▎情绪面\n正文。",
                    "model": "minimax/MiniMax-M3.1-Flash",
                    "usage": {"inputTokens": 100, "outputTokens": 50, "totalTokens": 150},
                }),
                stderr="",
            )
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({
                "status": "ok",
                "result": {
                    "payloads": [{"text": "▎情绪面\n正文。"}],
                    "meta": {
                        "agentMeta": {
                            "sessionId": "o-1",
                            "provider": "minimax",
                            "model": "MiniMax-M3.1-Flash",
                            "usage": {"input": 100, "output": 50, "total": 150},
                        }
                    },
                },
            }),
            stderr="",
        )

    monkeypatch.setattr("clawock.reporting.writers.mcode.subprocess.run", fake_run)

    drafts = [
        McodeWriter().generate(make_req("mc", mcode="mcode")),
        OpenClawWriter().generate(make_req("oc", openclaw="openclaw", agent="main")),
        FakeWriter().generate(make_req("fk", prose="▎情绪面\n正文。\n")),
    ]
    for d in drafts:
        assert isinstance(d.prose_path, Path) and d.prose_path.exists()
        assert d.data_refs_path is None  # no REFS emitted -> None across all adapters
        assert isinstance(d.session, str) and d.session
        assert isinstance(d.usage, dict) and d.usage
        assert isinstance(d.model, str) and d.model
        assert isinstance(d.elapsed_s, float) and d.elapsed_s >= 0.0
        assert isinstance(d.raw, dict)
        assert isinstance(d.normalized_usage, NormalizedUsage)
        assert d.capabilities is not None


def test_contract_list_prices_match_models_toml():
    import tomllib
    from clawock.reporting.writers.contract import _LIST_PRICES_USD_PER_M

    models = tomllib.loads(
        (Path(__file__).resolve().parents[1] / "config" / "models.toml").read_text(encoding="utf-8")
    )["models"]
    by_norm = {
        str(m.get("ref") or "").lower(): m.get("cost") or {}
        for m in models.values()
        if isinstance(m, dict)
    }
    for key, (p_in, p_out, p_cr) in _LIST_PRICES_USD_PER_M.items():
        matched = next((cost for ref, cost in by_norm.items() if key in ref), None)
        assert matched is not None, f"{key} missing from config/models.toml"
        assert (matched["input"], matched["output"], matched["cacheRead"]) == (p_in, p_out, p_cr)


def test_validate_report_execution_rejects_ledger_and_profile_drift():
    import copy
    from clawock.scheduling import _validate_report_execution

    root = Path(__file__).resolve().parents[1]
    base = json.loads((root / "config" / "cron-schedules.json").read_text(encoding="utf-8"))

    bad_ledger = copy.deepcopy(base)
    bad_ledger["report_execution"]["slots"]["us-open"]["ledger"] = "/tmp/wrong.jsonl"
    with pytest.raises(ValueError, match="disagrees with.*--ledger"):
        _validate_report_execution(bad_ledger, root)

    bad_timeout = copy.deepcopy(base)
    bad_timeout["report_execution"]["profiles"]["mcode-minimax-strict"]["call_timeout"] = 0
    with pytest.raises(ValueError, match="call_timeout"):
        _validate_report_execution(bad_timeout, root)

    bad_research = copy.deepcopy(base)
    bad_research["report_execution"]["profiles"]["mcode-minimax-strict"]["research"] = "bogus"
    with pytest.raises(ValueError, match="research invalid"):
        _validate_report_execution(bad_research, root)


def test_deterministic_fallback_flag_passes_postflight_fail_closed_delivery(tmp_path, monkeypatch):
    from clawock.harness import report_postflight as rp
    from clawock.reporting import run

    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    today = "2026-12-16"
    tmp_dir = tmp_path / "memory" / ".tmp"
    packet = tmp_dir / "report-packets" / "hk" / "ctx-fb-1"
    packet.mkdir(parents=True)
    ctx = {
        "status": "ok",
        "context_id": "ctx-fb-1",
        "market": "hk",
        "phase": "pm",
        "date": today,
        "generated_at": "2026-12-16T13:33:05+08:00",
        "title": "港股午后快报",
        "raw_wechat_block": "📊 港股持仓数据块\n00100 204.0 (+5.7%)",
        "commit_msg": "report: hk pm 2026-12-16",
        "holdings": {"00100": {"ticker": "00100", "current_price": 204.0}},
        "anomalies": [],
        "needs_risk_section": False,
        "prose_claims_version": 1,
    }
    (tmp_dir / f"report-context-hk-pm-{today}.json").write_text(json.dumps(ctx), encoding="utf-8")
    (packet / "context.json").write_text(json.dumps(ctx), encoding="utf-8")
    final_prose = packet / "report-prose.md"

    monkeypatch.setattr(rp, "WS", tmp_path)
    monkeypatch.setattr(rp, "TMP", tmp_dir)
    monkeypatch.setattr(rp.trading_calendar, "closed_reason", lambda *_a, **_kw: None)
    monkeypatch.setattr(rp.trading_calendar, "hkt_today", lambda: datetime(2026, 12, 16).date())
    monkeypatch.setattr(rp, "maybe_commit", lambda *_a, **_kw: (True, "nothing to commit"))
    monkeypatch.setattr(rp, "run_usage_append", lambda body, **_kw: body)
    monkeypatch.setattr(rp.workflow_outcomes, "slot_for_job", lambda *_a, **_kw: "2026-12-16T13:33:00+08:00")
    monkeypatch.setattr(rp.workflow_outcomes, "record_stage", lambda *_a, **_kw: None)
    monkeypatch.setattr(rp.workflow_outcomes, "record_primary_delivery", lambda *_a, **_kw: None)

    sent_bodies = []

    def fake_deliver(market, phase, date, prefix, body, **kwargs):
        sent_bodies.append((prefix, body, kwargs.get("delivery_state")))
        marker = rp.delivery_receipts.receipt_path(tmp_dir, "report", market=market, phase=phase, date=date)
        marker.write_text(
            json.dumps({"sent_ok": True, "tg_ok": True, "delivery_state": kwargs.get("delivery_state")}),
            encoding="utf-8",
        )
        return True, "ok"

    monkeypatch.setattr(rp, "deliver_wechat", fake_deliver)

    def invoke_postflight(_args, argv, _timeout):
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        assert "--data-only" in argv
        assert not final_prose.exists()
        pf_argv = [
            "--data-only",
            "--market", "hk",
            "--phase", "pm",
            "--context-id", "ctx-fb-1",
            "--text-file", str(final_prose),
            "--authoring-mode", "strict",
        ]
        with redirect_stdout(buf):
            rc = rp.main(pf_argv)
        out = buf.getvalue()
        payload = json.loads(out)
        if payload.get("status") != "revise":
            payload = {
                **payload,
                "delivery": {
                    "wechat_sent": payload.get("wechat_sent"),
                    "telegram_sent": payload.get("telegram_sent"),
                },
            }
        return rc, payload, out

    monkeypatch.setattr(run, "_clawock", invoke_postflight)
    args = SimpleNamespace(
        job="港股午后快报",
        ledger=tmp_path / "runs.jsonl",
        authoring_mode="strict",
    )
    rc, submitted = run._deliver_deterministic_fallback(
        args,
        tag="fb-tag",
        market="hk",
        phase="pm",
        context_id="ctx-fb-1",
        final_prose=final_prose,
        research_path=None,
        reason="1026 exhausted",
    )
    assert submitted["status"] == "fail"
    assert len(sent_bodies) == 1
    prefix, body, state = sent_bodies[0]
    assert state == "failed"
    assert not prefix and "未能提供可靠判断" in body
    assert "港股持仓数据块" in body
    assert "00100 204.0 (+5.7%)" in body
    assert "writer 策略链已耗尽" not in body  # sentinel prose discarded; only trusted data block sent
    assert submitted["delivery"]["wechat_sent"] is True
    assert submitted["delivery"]["telegram_sent"] is True


def test_profile_resolution_precedence_and_non_minimax_effort_safety():
    from clawock.reporting import run

    slot_profile = {
        "writer": "mcode",
        "model": "minimax/MiniMax-M3.1-Flash",
        "effort": "low",
        "single_shot": True,
        "authoring_mode": "strict",
        "research": "mcode",
        "research_policy": "anomaly_only",
        "research_steps": 8,
        "research_max_records": 8,
        "fallback_policy": "minimax_strict_v1",
        "call_timeout": 50,
    }
    job = {"market": "us", "phase": "open", "_execution_profile": slot_profile}

    # 1. Crontab call (no explicit flags): declarative slot profile wins over MODES["fast"]
    argv_cron = ["--job", "美股开盘报告"]
    args_cron = run.build_parser().parse_args(argv_cron)
    run._apply_slot_profile(args_cron, job, explicit=run._explicit_flags(argv_cron))
    assert args_cron.authoring_mode == "strict"
    assert args_cron.research_policy == "anomaly_only"
    assert args_cron.call_timeout == 50
    assert args_cron.research_effort == "low"

    # 2. Explicit --mode cheap overrides slot profile's mode knobs while keeping model/call_timeout
    argv_mode = ["--job", "美股开盘报告", "--mode", "cheap"]
    args_mode = run.build_parser().parse_args(argv_mode)
    run._apply_slot_profile(args_mode, job, explicit=run._explicit_flags(argv_mode))
    assert args_mode.research == "none"
    assert args_mode.research_policy == "none"
    assert args_mode.authoring_mode == "narrative"
    assert args_mode.call_timeout == 50

    # 3. Explicit per-knob flag wins over --mode
    argv_both = ["--job", "美股开盘报告", "--mode", "cheap", "--no-single-shot"]
    args_both = run.build_parser().parse_args(argv_both)
    run._apply_slot_profile(args_both, job, explicit=run._explicit_flags(argv_both))
    assert args_both.research == "none"
    assert args_both.single_shot is False

    # 4. Non-MiniMax slot profile without effort/research_effort must NOT leak "low"
    non_mm_job = {
        "market": "us",
        "phase": "open",
        "_execution_profile": {
            "writer": "mcode",
            "model": "deepseek/deepseek-flash",
            "single_shot": True,
            "authoring_mode": "strict",
            "research": "mcode",
            "research_policy": "anomaly_only",
        },
    }
    args_ds = run.build_parser().parse_args(argv_cron)
    run._apply_slot_profile(args_ds, non_mm_job, explicit=run._explicit_flags(argv_cron))
    assert args_ds.model == "deepseek/deepseek-flash"
    assert args_ds.effort is None
    assert args_ds.research_effort == ""


def test_policy_max_attempts_mixed_errors_never_emits_phantom_retry_and_honors_abort(tmp_path):
    brief_path = tmp_path / "writer-brief.md"
    brief_path.write_text(
        "# 本代写作包\n"
        "  - [1] 《敏感标题》（某源，12-16 12:00） → {{live_information.summary.00100.0.cite}}\n",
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

    class MixedErrorWriter:
        name = "mcode"
        capabilities = McodeWriter.capabilities
        seq = [
            WriterError("timed out", error_class=ErrorClass.TIMEOUT, elapsed_s=10.0),
            WriterError("429 rate limit", error_class=ErrorClass.RATE_LIMIT, elapsed_s=10.0),
            WriterError("1026 sensitive", error_class=ErrorClass.SENSITIVE_INPUT, elapsed_s=10.0),
        ]
        calls = 0

        def generate(self, r: WriteRequest) -> WriterDraft:
            err = self.seq[self.calls]
            self.calls += 1
            raise err

    w = MixedErrorWriter()
    out = policy.execute_writer_with_policy(w, req, policy.get_policy("minimax_strict_v1"))
    assert not out.ok and w.calls == 3
    assert out.terminal_action == policy.RecoveryAction.FALLBACK_DETERMINISTIC_CARD
    # Attempt 3 must emit terminal action directly, NOT a phantom standard_mode_retry!
    assert [t.action for t in out.transitions] == [
        policy.RecoveryAction.SANITIZE_BRIEF_RETRY.value,
        policy.RecoveryAction.SAME_MODEL_RETRY.value,
        policy.RecoveryAction.FALLBACK_DETERMINISTIC_CARD.value,
    ]

    # A policy with max_writer_attempts=1 and ABORT must emit ABORT (not hardcoded fallback)
    abort_pol = policy.FallbackPolicy(
        name="abort_test",
        rules={ErrorClass.RATE_LIMIT: (policy.RecoveryAction.SAME_MODEL_RETRY, policy.RecoveryAction.ABORT)},
        default_actions=(policy.RecoveryAction.ABORT,),
        max_writer_attempts=1,
    )

    class OneFailWriter:
        name = "mcode"
        capabilities = McodeWriter.capabilities

        def generate(self, r: WriteRequest) -> WriterDraft:
            raise WriterError("429", error_class=ErrorClass.RATE_LIMIT, elapsed_s=2.0)

    out_abort = policy.execute_writer_with_policy(OneFailWriter(), req, abort_pol)
    assert not out_abort.ok
    assert out_abort.terminal_action == policy.RecoveryAction.ABORT
    assert [t.action for t in out_abort.transitions] == [policy.RecoveryAction.ABORT.value]


def test_policy_enforces_whole_chain_total_timeout_budget(tmp_path):
    brief_path = tmp_path / "writer-brief.md"
    brief_path.write_text(
        "# 本代写作包\n"
        "  - [1] 《敏感标题》（某源，12-16 12:00） → {{live_information.summary.00100.0.cite}}\n",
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
        options={"call_timeout": 50},
    )
    seen_timeouts = []

    class SlowTimeoutWriter:
        name = "mcode"
        capabilities = McodeWriter.capabilities

        def generate(self, r: WriteRequest) -> WriterDraft:
            seen_timeouts.append(r.options.get("call_timeout"))
            elapsed = 50.0 if len(seen_timeouts) == 1 else 40.0
            raise WriterError("timed out", error_class=ErrorClass.TIMEOUT, elapsed_s=elapsed)

    out = policy.execute_writer_with_policy(
        SlowTimeoutWriter(), req, policy.get_policy("minimax_strict_v1")
    )
    assert not out.ok
    # Attempt 1 used 50s -> attempt 2 clamped to <=40s -> used 90s -> short-circuited before attempt 3!
    assert seen_timeouts == [50, 40]
    assert out.terminal_action == policy.RecoveryAction.FALLBACK_DETERMINISTIC_CARD
    assert [t.action for t in out.transitions] == [
        policy.RecoveryAction.SANITIZE_BRIEF_RETRY.value,
        policy.RecoveryAction.FALLBACK_DETERMINISTIC_CARD.value,
    ]
    assert "budget exhausted" in out.transitions[-1].error


def test_openclaw_writer_rejects_empty_single_shot_with_stale_draft_and_caps_timeout(
    tmp_path, monkeypatch
):
    prose_out = tmp_path / "prose.draft.md"
    prose_out.write_text("stale draft from previous turn\n", encoding="utf-8")
    req = WriteRequest(
        workspace=tmp_path,
        context_file=tmp_path / "context.json",
        evidence_file=tmp_path / "evidence.json",
        prose_out=prose_out,
        data_refs_out=tmp_path / "data_refs.json",
        market="hk",
        phase="pm",
        job="港股午后快报",
        timeout=1740,
        single_shot=True,
        options={"openclaw": "openclaw", "agent": "main", "call_timeout": 75},
    )
    seen_cmds = []

    def fake_run(cmd, **_kwargs):
        seen_cmds.append(cmd)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"status": "ok", "result": {"payloads": []}}),
            stderr="",
        )

    monkeypatch.setattr("clawock.reporting.writers.openclaw.subprocess.run", fake_run)
    with pytest.raises(WriterError) as exc_info:
        OpenClawWriter().generate(req)
    assert exc_info.value.error_class == ErrorClass.EMPTY_OUTPUT
    assert seen_cmds[0][seen_cmds[0].index("--timeout") + 1] == "75"


def test_mcode_writer_normalizes_dict_model_bytes_timeout_and_non_dict_error(
    tmp_path, monkeypatch
):
    import subprocess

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
        single_shot=True,
        options={"mcode": "mcode"},
    )
    monkeypatch.setattr(
        "clawock.reporting.writers.mcode.subprocess.run",
        lambda *_a, **_kw: SimpleNamespace(
            returncode=0,
            stdout=json.dumps({
                "status": "succeeded",
                "sessionId": "mvs-dict",
                "output": "▎情绪面\n正常正文。",
                "model": {"providerId": "minimax_api", "modelId": "MiniMax-M3.1-Flash"},
                "usage": {"inputTokens": 100, "outputTokens": 50, "totalTokens": 150},
            }),
            stderr="",
        ),
    )
    draft = McodeWriter().generate(req)
    assert draft.model == "minimax_api/MiniMax-M3.1-Flash"

    def raise_timeout(*_a, **_kw):
        raise subprocess.TimeoutExpired(
            cmd=["mcode"], timeout=50, output=b"", stderr=b"400 output new_sensitive (1027)"
        )

    monkeypatch.setattr("clawock.reporting.writers.mcode.subprocess.run", raise_timeout)
    with pytest.raises(WriterError) as exc_timeout:
        McodeWriter().generate(req)
    assert exc_timeout.value.error_class == ErrorClass.SENSITIVE_OUTPUT

    monkeypatch.setattr(
        "clawock.reporting.writers.mcode.subprocess.run",
        lambda *_a, **_kw: SimpleNamespace(
            returncode=4,
            stdout=json.dumps({"status": "failed", "error": "output new_sensitive (1027)"}),
            stderr="",
        ),
    )
    with pytest.raises(WriterError) as exc_str:
        McodeWriter().generate(req)
    assert exc_str.value.error_class == ErrorClass.SENSITIVE_OUTPUT


def test_report_watchdog_inflight_refresh_reads_runner_ledger(tmp_path, monkeypatch):
    from clawock.harness import report_watchdog as rw

    today = "2026-12-16"
    tmp_dir = tmp_path / "memory" / ".tmp"
    tmp_dir.mkdir(parents=True)
    ledger_dir = tmp_path / "logs" / "cron-runs"
    ledger_dir.mkdir(parents=True)
    ledger = ledger_dir / "us-open.jsonl"
    # Attempt 1 failed; attempt 2 starts during inflight wait and completes on refresh.
    ledger.write_text(
        "\n".join([
            json.dumps({"ts": "2026-12-16T14:33:02+00:00", "event": "start", "tag": "t1", "job": "美股开盘报告"}),
            json.dumps({"ts": "2026-12-16T14:33:40+00:00", "event": "end", "tag": "t1", "job": "美股开盘报告", "exit": 2}),
        ]) + "\n",
        encoding="utf-8",
    )
    ctx_path = tmp_dir / f"report-context-us-open-{today}.json"
    ctx_path.write_text(
        json.dumps({
            "context_id": "ctx-us-2",
            "generated_at": "2026-12-16T22:35:00+08:00",
            "raw_wechat_block": "📊 美股持仓",
        }),
        encoding="utf-8",
    )
    marker = rw.delivery_receipts.receipt_path(tmp_dir, "report", market="us", phase="open", date=today)

    monkeypatch.setattr(rw, "WS", tmp_path)
    monkeypatch.setattr(rw, "hkt_today", lambda: datetime(2026, 12, 16).date())
    monkeypatch.setattr(rw, "find_job_id", lambda _name: "j-us-open")
    monkeypatch.setattr(rw, "today_runs", lambda _jid: [])
    monkeypatch.setattr(rw, "log", lambda *_a, **_kw: None)
    monkeypatch.setattr("clawock.harness._watchdog_common.cron_evidence_unreadable", lambda *_a, **_kw: False)

    seen_last = []

    def fake_wait(ctx, last, *, refresh, **_kwargs):
        # Simulate retry finishing in runner ledger before refresh()
        with ledger.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": "2026-12-16T14:35:01+00:00", "event": "start", "tag": "t2", "job": "美股开盘报告"}) + "\n")
            fh.write(json.dumps({"ts": "2026-12-16T14:35:30+00:00", "event": "end", "tag": "t2", "job": "美股开盘报告", "exit": 0}) + "\n")
        marker.write_text(
            json.dumps({"sent_ok": True, "tg_ok": True, "context_id": "ctx-us-2"}),
            encoding="utf-8",
        )
        new_ctx, new_last = refresh(ctx, last)
        seen_last.append(new_last)
        return new_ctx, new_last, 30

    monkeypatch.setattr(rw, "wait_out_inflight", fake_wait)
    monkeypatch.setattr(rw, "log_after_wait", lambda *_a, **_kw: None)
    monkeypatch.setattr("sys.argv", ["report_watchdog", "--market", "us", "--phase", "open", "--job-name", "美股开盘报告"])
    assert rw.main() == 0
    assert seen_last and seen_last[0]["status"] == "ok" and seen_last[0]["source"] == "runner-ledger"
