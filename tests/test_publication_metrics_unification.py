"""Remaining publication paths bind to the same report_metrics.SCHEMA contract.

Covers the morning decision brief, weekly review, whole-line snapshots,
citation source readings and hand-written literals.
"""
from __future__ import annotations

import pytest

from clawock import prose_claims, report_metrics, research_records
from clawock.automation import weekly_review as weekly
from clawock.automation.output_validate import LLMOutputError
from clawock.decision import brief_prose


def _weekly_payload():
    return {
        "week": "2026-W51",
        "window": "2026-12-14 -> 2026-12-18",
        "bundle_evidence": {
            "plan_days": 5,
            "plan_decisions": 12,
            "decision_episodes": 1,
            "nav_points": [
                {"date": "2026-12-14", "total_nav_usd": 11427.37},
                {"date": "2026-12-18", "total_nav_usd": 11603.11},
            ],
            "nav_change": {
                "start_date": "2026-12-14",
                "end_date": "2026-12-18",
                "start_total_nav_usd": 11427.37,
                "end_total_nav_usd": 11603.11,
                "change_usd": 175.74,
                "change_pct": 1.54,
                "legs": {
                    "us_usd": {"start": 3000.0, "end": 3200.0, "change": 200.0, "change_pct": 6.67},
                    "hk_hkd": {"start": 66000.0, "end": 65800.0, "change": -200.0, "change_pct": -0.3},
                },
            },
        },
        "decision_episodes": [{
            "ticker": "07709",
            "decision_id": "dec-09da5ef6d117",
            "episode_id": "ep-8e7df8b520e9",
            "plan_date": "2026-12-14",
            "confidence": 0.55,
            "expected_move_pct": -5.0,
            "size": {"shares": 100, "pct": None},
            "condition": {"price": 14.5, "valid_for_sessions": 1},
            "evaluation": {
                "benefit_t1_pct": 8.8255,
                "execution_price": 14.73,
                "capital": 1473.0,
            },
            "forecast": {"probability": 0.5, "level": 14.5, "horizon_sessions": 5},
        }],
        "decision_metrics": {
            "settled_episodes": 53,
            "brier": 0.3344,
            "active": {"n_episodes": 21, "win_rate": 0.5238},
            "by_strategy": {"core_position": {"n_episodes": 9, "win_rate": 0.4444}},
            "execution_by_kind": {"active": {"followed": 0, "not_followed": 37, "unknown": 9}},
            "coverage_active": {"graded_pct": 100.0},
        },
        "current_risk": {
            "combined": {"vol_30d_annualized": 0.8083, "max_dd_30d": -0.3397},
            "correlation": {"diversification_ratio": 1.39, "cluster_rho": 0.8},
        },
        "plans": [{
            "date": "2026-12-14",
            "data": {
                "fx_rate_usdhkd": 7.83,
                "book": {"usd_total_pnl": -1441.45},
                "decisions": [{
                    "ticker": "03033",
                    "confidence": 0.8,
                    "condition": {"price": 3.488, "valid_for_sessions": 1},
                    "size": {"shares": 4200},
                }],
            },
        }],
        "snapshots": [{
            "portfolios": {
                "us_stocks": {
                    "total_current_value": 1000.0,
                    "cash": 100.0,
                    "total_pnl": -10.0,
                    "holdings": [
                        {"ticker": "SPCH", "current_value": 900.0, "pnl_percent": -12.5,
                         "today_change_pct": -1.5},
                    ],
                },
            },
        }],
    }


def test_weekly_original_draft_shape_replays_without_semantic_regression():
    payload = _weekly_payload()
    draft = "\n\n".join([
        weekly.WEEKLY_SECTION_HEADINGS[0] + "\n"
        "本周净值从 [[/ctx/bundle_evidence/nav_change/start_total_nav_usd]] 变为 "
        "[[/ctx/bundle_evidence/nav_change/end_total_nav_usd]]，变化 "
        "[[/ctx/bundle_evidence/nav_change/change_pct]]。",
        weekly.WEEKLY_SECTION_HEADINGS[1] + "\n"
        "本周已结 [[/ctx/decision_metrics/settled_episodes]] 条，主动胜率 "
        "[[/ctx/decision_metrics/active/win_rate]]，样本 "
        "[[/ctx/decision_metrics/active/n_episodes]]。"
        "[[/ctx/decision_episodes/0/ticker]] 在 [[/ctx/decision_episodes/0/plan_date]] "
        "决策 [[/ctx/decision_episodes/0/decision_id]] / [[/ctx/decision_episodes/0/episode_id]]，"
        "规模 [[/ctx/decision_episodes/0/size/shares]]，"
        "[[/ctx/decision_episodes/0/confidence]]，执行价 "
        "[[/ctx/decision_episodes/0/evaluation/execution_price]]，T+1 "
        "[[/ctx/decision_episodes/0/evaluation/benefit_t1_pct]]。",
        weekly.WEEKLY_SECTION_HEADINGS[2] + "\n"
        "年化波动 [[/ctx/current_risk/combined/vol_30d_annualized]]，最大回撤 "
        "[[/ctx/current_risk/combined/max_dd_30d]]，分散比 "
        "[[/ctx/current_risk/correlation/diversification_ratio]]。",
        weekly.WEEKLY_SECTION_HEADINGS[3] + "\n"
        "计划条件价 [[/ctx/plans/0/data/decisions/0/condition/price]]，仓位 "
        "[[/ctx/plans/0/data/decisions/0/size/shares]]，未执行 "
        "[[/ctx/decision_metrics/execution_by_kind/active/not_followed]] 次。",
    ])

    rendered = weekly._render_review(draft, payload)

    assert "本周净值从 11427.37 USD 变为 11603.11 USD，变化 1.54%。" in rendered
    assert "本周已结 53 条，主动胜率 52.38%，样本 21。" in rendered
    assert ("07709 在 2026-12-14 决策 dec-09da5ef6d117 / ep-8e7df8b520e9，"
            "规模 100 股，信心 55%，执行价 14.73，T+1 8.83%。") in rendered
    assert "年化波动 80.83%，最大回撤 -33.97%，分散比 1.39。" in rendered
    assert "计划条件价 3.488，仓位 4200 股，未执行 37 次。" in rendered


def test_weekly_review_rejects_undeclared_numeric_field_and_handwritten_literal():
    payload = _weekly_payload()
    undeclared = (weekly.WEEKLY_SECTION_HEADINGS[0] + "\n"
                  "覆盖率 [[/ctx/decision_metrics/coverage_active/graded_pct]]。")
    with pytest.raises(LLMOutputError, match="未声明标量指标"):
        weekly._render_review(undeclared, payload)

    handwritten = weekly.WEEKLY_SECTION_HEADINGS[0] + "\n本周上涨 12.34%。"
    with pytest.raises(LLMOutputError, match="未绑定数值"):
        weekly._render_review(handwritten, payload)


def _morning_context_and_packet():
    context = {
        prose_claims.FIELD: prose_claims.VERSION,
        "generation_id": "gen-20261223",
        "date": "2026-12-23",
        "risk_metrics": {"correlation": {"diversification_ratio": 1.25, "mystery_ratio": 2.0}},
        "risk_guardrail": {
            "hard_stop_watch": [{"ticker": "07226", "standing": {"days_open": 44}}],
        },
        "breakeven_math": {
            "rows": [{"ticker": "SPCH", "chop_drag_pct_per_month": 4.4}],
            "priced_chop_drag_sum_pct_per_month": 17.07,
        },
    }
    packet = {
        "tickers": {
            "03032": {"ticker": "03032", "facts": {"current_price": 3.552}},
            "00100": {"ticker": "00100", "facts": {"current_price": 218.8}},
        },
        "swap_targets": {
            "RKLB": {"ticker": "RKLB", "facts": {"current_price": 59.93}},
        },
    }
    return context, packet


def test_morning_original_draft_shape_replays_without_semantic_regression():
    context, packet = _morning_context_and_packet()
    plan = {
        "context_generation_id": "gen-20261223",
        "decisions": [{
            "ticker": "00100",
            "action": "hold_and_watch",
            "rationale": "组合分散比为 [[/ctx/risk_metrics/correlation/diversification_ratio]]，今天继续观察。",
            "thesis_invalidation": "[[/ctx/risk_guardrail/hard_stop_watch/0/standing/days_open]]",
        }],
        "watch_levels": {
            "hstech_trend": "[[/packet/tickers/03032/facts/current_price]]",
            "minimax_trend": "[[/packet/tickers/00100/facts/current_price]]",
            "rklb_swap_quote": "[[/packet/swap_targets/RKLB/facts/current_price]]",
        },
    }
    judgment = {
        "context_generation_id": "gen-20261223",
        "portfolio_assessment": "组合维持观察。",
        "narrative": {"bear": "集中度风险仍在。"},
        "ticker_judgments": [{"ticker": "00100", "assessment": "暂不新增。"}],
    }

    renderer = prose_claims.ClaimRenderer(context, packet=packet)
    resolved_plan = brief_prose.render_plan(plan, renderer)
    resolved_judgment = brief_prose.render_judgment(judgment, renderer)

    assert resolved_plan["decisions"][0]["rationale"] == "组合分散比为 1.25，今天继续观察。"
    assert resolved_plan["decisions"][0]["thesis_invalidation"] == "07226 风险挂账时间为 44 天。"
    assert resolved_plan["watch_levels"] == {
        "hstech_trend": 3.552, "minimax_trend": 218.8, "rklb_swap_quote": 59.93,
    }
    assert resolved_judgment["portfolio_assessment"] == "组合维持观察。"
    assert not renderer.blocking_issues


def test_morning_brief_rejects_undeclared_field_handwritten_literal_and_bad_watch_level():
    context, packet = _morning_context_and_packet()
    plan = {
        "decisions": [{
            "ticker": "00100",
            "rationale": "分散比 [[/ctx/risk_metrics/correlation/mystery_ratio]]。",
        }],
        "watch_levels": {
            "bad_watch": "[[/ctx/risk_metrics/correlation/diversification_ratio]]",
        },
    }
    renderer = prose_claims.ClaimRenderer(context, packet=packet)
    resolved = brief_prose.render_plan(plan, renderer)
    assert resolved["decisions"][0]["rationale"] == "分散比 —。"
    assert resolved["watch_levels"] == {"bad_watch": None}
    assert any("未声明标量指标" in issue for issue in renderer.blocking_issues)
    assert any("watch_levels" in issue and "价格指标" in issue for issue in renderer.blocking_issues)

    renderer = prose_claims.ClaimRenderer(context, packet=packet)
    renderer.render("盘中上涨 3.5%。", "judgment narrative.bear")
    assert any("未绑定数值" in issue for issue in renderer.blocking_issues)

    renderer = prose_claims.ClaimRenderer(context, packet=packet)
    renderer.render("[[/ctx/risk_guardrail/hard_stop_watch/0/standing/unknown]]", "plan rationale")
    assert renderer.blocking_issues


def test_whole_line_snapshot_display_is_driven_by_schema(monkeypatch):
    context = {
        prose_claims.FIELD: prose_claims.VERSION,
        "context_id": "gen",
        "leverage_legs": [{"ticker": "SPCH", "underlying": "SPCX", "multiple": 2}],
        "holdings": {"00100": {"ticker": "00100", "current_price": 214.4,
                               "today_change_pct": 15.02}},
    }
    assert prose_claims.report_facts(context)["leverage_legs.0.snapshot"]["display"] == (
        "SPCH 跟踪 SPCX，杠杆 2 倍")
    assert prose_claims.report_facts(context)["holdings.00100.snapshot"]["display"] == (
        "00100 报价 214.4，当日涨跌 15.02%")

    fields = report_metrics.fields_for("leverage_legs/#")
    monkeypatch.setitem(report_metrics.SCHEMA, "leverage_legs/#", ("row", {
        **fields,
        "multiple": report_metrics.Metric("杠杆倍数", " x", snapshot_style="compact"),
    }))
    fact = prose_claims.report_facts(context)["leverage_legs.0.snapshot"]
    assert fact["display"] == "SPCH 跟踪 SPCX，杠杆 2 x"
    renderer = prose_claims.ClaimRenderer(context)
    assert renderer.render(fact["token"], "报告", report_labels=True) == fact["display"]

    with pytest.raises(ValueError, match="未声明快照指标"):
        report_metrics.snapshot_value("leverage_legs/#", "missing", 2)


def test_citation_source_readings_follow_schema_reading_declarations(monkeypatch):
    context = {
        "date": "2026-12-11",
        "index_direction": {"ndx_pct": -1.5},
        "holdings": {"00100": {"ticker": "00100", "today_change_pct": 15.02}},
    }
    record = {
        "title": "指数收盘", "publisher": "Reuters",
        "url": "https://example.org/a", "published_at": "2026-12-11",
        "readings": [{"field": "index_direction/ndx_pct", "session": "2026-12-11",
                      "value_pct": -1.5}],
    }
    assert research_records.reading_conflicts(record, context) == []

    fields = report_metrics.fields_for("index_direction")
    monkeypatch.setitem(report_metrics.SCHEMA, "index_direction", ("指数", {
        **fields,
        "ndx_pct": report_metrics.Metric("纳指涨跌幅", report_metrics.PERCENT),
    }))
    assert research_records.reading_conflicts(record, context) == [
        "invalid_reading: unknown or duplicate tape field"]

    holding_fields = report_metrics.fields_for("holdings/$")
    monkeypatch.setitem(report_metrics.SCHEMA, "holdings/$", ("key", {
        **holding_fields,
        "intraday_flow_pct": report_metrics.Metric(
            "盘中资金占比", report_metrics.PERCENT, reading=True),
    }))
    context["holdings"]["00100"]["intraday_flow_pct"] = 1.25
    added = {**record, "readings": [{
        "field": "holdings/00100/intraday_flow_pct",
        "session": "2026-12-11", "value_pct": 1.25,
    }]}
    assert research_records.reading_conflicts(added, context) == []


def test_citation_source_cannot_inject_reference_tokens():
    rows = [
        {"cite": "[[/ctx/holdings/00100/current_price]]"},
        {"title": "标题 [[/ctx/holdings/00100/current_price]]", "publisher": "来源",
         "published_at": "2026-12-11"},
        {"deduped": True, "inherited_from": "[[/ctx/x]]", "canonical_ticker": "ABC"},
    ]
    for row in rows:
        with pytest.raises(ValueError, match="来源文字不得嵌套引用令牌"):
            prose_claims.citation(row, market="hk", structured=True, session_date="2026-12-11")


def test_literal_gate_units_follow_schema_declaration(monkeypatch):
    monkeypatch.setitem(report_metrics.SCHEMA, "depth/#", ("row", {
        "available": report_metrics.Metric("可用数量", " 手"),
    }))
    assert report_metrics.bare_scalar_line("9 手")
    assert prose_claims.literal_issue("可用 9 手。")
    renderer = prose_claims.ClaimRenderer({prose_claims.FIELD: prose_claims.VERSION})
    renderer.render("可用 9 手。", "报告")
    assert any("未绑定数值" in issue for issue in renderer.blocking_issues)

    assert prose_claims.literal_issue("2026-12-23") is None
    assert prose_claims.literal_issue("dec-09da5ef6d117") is None
    assert prose_claims.literal_issue("9") == (
        f"{prose_claims.ISSUE} 未绑定数值不能独占一行，请使用本代指标令牌")


def test_weeklies_watch_levels_and_reference_modes_keep_schema_units():
    context = {"watch": {"price": 130.87}}
    renderer = prose_claims.ClaimRenderer(context)
    assert renderer.render("[[/ctx/watch/price]]", "plan") == "观察标的 价格为 130.87。"
    assert report_metrics.snapshot_value("holdings/$", "shares", 10) == "10 股"
