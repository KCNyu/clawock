"""The harness owns the brief's layout; the model owns only the thoughts.

Before this, the model wrote `{date}-pre-open.md` itself — every heading, table
and ornament — so the report's shape was re-decided each morning and the
deliberation leaked into the tables. These tests pin the split: the same inputs
must produce the same document, model text lands in slots rather than deciding
them, and no string reaching a table can add a column to it.
"""
import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]

from clawock.harness import brief_preflight
from clawock.harness import brief_render as render
from clawock.harness.validation import check_md_table_column_consistency
from clawock.strategies.plugins import sentiment


CONTEXT = {
    "date": "2026-08-31",
    "book_totals": {"hk_pnl_hkd": -39811.24, "us_pnl_usd": -1239.66,
                    "usd_base_total": -6317.88, "hkd_base_total": -49529.68},
    "fx": {"rate": 7.8396, "source": "Frankfurter", "fetched_at": "2026-08-31T00:00:44Z"},
    "concentration": {
        "hk": {"hhi": 0.406, "top2_pct": 85.8, "verdict": "🔴 危险集中", "leg_total": 65465.0},
        "us": {"hhi": 0.67, "top2_pct": 86.5, "verdict": "🔴 危险集中", "leg_total": 3366.0},
    },
    "risk_discipline": {"open_count": 7, "unacknowledged_count": 7, "oldest_open_days": 47},
    "risk_guardrail": {
        "hard_stop_watch": [{"type": "leveraged_hard_stop", "ticker": "07226",
                             "severity": "critical",
                             "detail": "07226 浮亏 -25.7% ≤ 硬止损线 -18%",
                             "breach_id": "risk-4ab"}],
        "breaches": [], "directive": "四条硬闸必须各出一个动作。",
    },
    "breakeven_math": {"rows": [{"ticker": "07226", "pnl_pct": -25.7,
                                 "breakeven_need_pct": 34.7,
                                 "chop_drag_pct_per_month": 0.41,
                                 "underlying_need_2x_6m_pct": 17.5}],
                       "note": "直线涨→2x 回本更快。"},
    "portfolio": {"portfolios": {
        "hk_stocks": {"holdings": [{"ticker": "07226", "name": "XL二南方恒科", "shares": 6200,
                                    "cost_basis": 4.36, "current_price": 3.24,
                                    "today_change_pct": -0.8, "pnl_percent": -25.74,
                                    "pnl_abs": -6964.0, "day_session_date": "2026-08-31",
                                    "data_source": "Tencent"}],
                      "total_pnl": -6964.0, "total_pnl_percent": -25.74,
                      "today_total_change": -160.0, "cash_hkd": 17597},
        "us_stocks": {"holdings": [], "total_pnl": 0, "cash_usd": 264.28},
    }},
    "quant_signals": {"rows": {"HSTECH": {"rsi14": 42.5, "tag": "趋势OFF",
                                          "dist_ma200_pct": -10.1, "status": "fresh",
                                    "code": "hkHSTECH", "prior_20d_low": 4246.12,
                                          "source_holdings": ["07226"]}}},
    "retrospective": {"prior_plan_date": "2026-08-28", "decisions": []},
    "peer_scan": {"07226": {"theme": "HK 科技指数 2x", "self_pct_1d": -0.8,
                            "listed_peers": [{"ticker": "00700", "name": "腾讯控股",
                                              "pct_1d": 1.65}]}},
    "macro": {"as_of": "2026-08-30T23:56Z", "age_hours": 0.1,
              "vix": {"price": 14.43, "change_pct": -0.55},
              "hstech": {"price": 4605.15, "change_pct": -0.33}},
    "sentiment": {"tickers": [{"ticker": "07226", "reddit_mentions_7d": 0,
                               "news_top": [{"title": "Hang Seng Tech | Southbound buys"}]}]},
    "influencer": {"counts": {"total": 0}},
    "decision_metrics": {"window_days": 30, "settled_episodes": 16, "raw_decisions": 186,
                         "brier": 0.2595,
                         "by_driver": {"risk_rule": {"n_episodes": 5, "avg_benefit_pct": 1.2,
                                                     "cluster_ci95": [0.37, 0.96],
                                                     "edge_significant": True}}},
    "issues": [],
}

PLAN = {"decisions": [
    {"ticker": "07226", "action": "cut", "strategy_id": "risk_rebalance",
     "driven_by": "risk_rule", "confidence": 0.92,
     "size": {"shares": 6200},
     "rationale": "硬止损 7d breach，2x→1x 同因子换仓 | 敞口保留",
     "debate": {"frames": ["technical_breakdown", "relative_strength"]}},
    {"ticker": "00100", "action": "hold_and_watch", "strategy_id": "core_position",
     "driven_by": "sentiment", "confidence": 0.55, "rationale": "利好已在价。"},
], "watch_levels": {"hstech_breakdown": 4500}}


def _judgment(**overrides):
    narrative = {
        "regime_read": "两地趋势 OFF。", "bull": "最坏定价已吃掉大半。",
        "bear": "纪律未执行是最大风险。", "devils_advocate": "共识建立在单一来源上。",
        "attacked_consensus": "板块仍有 alpha", "risk_voice_first": "conservative",
        "aggressive": "留一半敞口。", "conservative": "硬闸今天必须执行。",
        "neutral": "硬闸执行，其余持有。", "sector_read": "板块内部分化。",
        "macro_read": "指数小幅向下。", "calibration_read": "risk_rule 是唯一 edge。",
        "next_session": ["09:30 确认成交"], "data_holes": ["财报日未确认"],
    }
    narrative.update(overrides.pop("narrative", {}))
    return {
        "schema_version": 3, "portfolio_assessment": "三条杠杆全破硬止损。",
        "portfolio_counterargument": "再写软执行等于纪律债加码。",
        "narrative": narrative,
        "ticker_judgments": [
            {"ticker": "07226", "verdict": "bearish", "confidence": 0.92,
             "disposition": "wait", "assessment": "杠杆放大下行。",
             "counterargument": "反弹会踏空。", "rationale": "硬闸优先。",
             "falsifier": "HSTECH 收复 200 线。", "next_evidence": "09:30 成交。",
             "fundamentals": "2x 杠杆 ETF，无基本面。", "cross_market": "跟随 HSTECH。",
             "sentiment_read": "无硬催化。", "peer_read": "弱于腾讯 2.45pp。"},
        ],
        **overrides,
    }


def test_the_report_is_rendered_in_one_fixed_order():
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")

    # Four parts, then the folded appendix (2026-09-06). The order of the
    # subsections inside a part is pinned here for the same reason the flat list
    # used to be: the report's shape is a decision, not an accident of which
    # section function happened to be appended last.
    order = ["# 盘前深度简报",
             "## 今天做什么", "### 今日动作 · 信心与判定", "### 下一节点",
             "## 我的看法", "### 多空对辩", "### 风险官三票", "### 分析师四格",
             "## 这本账现在什么样", "### 双币账本", "### 集中度", "### 风控硬闸",
             "### 回本测算", "### 仓位明细", "### 大盘趋势",
             "<details class=\"brief-appendix\"", "<summary>背景与校准</summary>",
             "### 昨日兑现", "### 同行扫描", "### 大盘速读", "### 社交舆情",
             "### 决策校准", "### 待补", "</details>"]
    positions = [body.index(heading) for heading in order]
    assert positions == sorted(positions), (
        "section order is the harness's, and it must not depend on the judgment")


def test_the_same_inputs_render_the_same_bytes():
    """Determinism is the property the model could not offer."""
    first = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")
    second = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")

    assert first == second


def test_a_pipe_in_a_headline_or_rationale_cannot_add_a_column():
    """Neither source is judgment-gated: a feed headline and a plan rationale
    both arrive with whatever punctuation they have."""
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")

    assert "Southbound buys" in body
    assert check_md_table_column_consistency(body) == []


def test_model_text_lands_in_the_slot_it_was_written_for():
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")

    bull = body.index("最坏定价已吃掉大半。")
    bear = body.index("纪律未执行是最大风险。")
    assert body.index("### 多空对辩") < bull < bear < body.index("### 风险官三票")
    assert "板块仍有 alpha" in body


def test_the_first_risk_voice_is_the_one_the_judgment_named():
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")
    tier3 = body[body.index("### 风险官三票"):body.index("### 分析师四格")]

    assert tier3.index("Conservative") < tier3.index("Aggressive"), (
        "the rotation is stated by the model and ordered by the harness")
    assert "今日首位表态" in tier3


def test_a_missing_narrative_field_reads_as_a_hole_not_as_None():
    judgment = _judgment(narrative={"macro_read": ""})
    body = render.render_brief(CONTEXT, judgment, PLAN, date="2026-08-31")

    assert "None" not in body
    macro = body[body.index("### 大盘速读"):body.index("### 社交舆情")]
    assert render.MISSING in macro


def test_a_non_string_model_field_is_printed_not_raised():
    # #2300: one judgment field written as a number cost the whole day's page.
    assert render.text(5) == "5"
    assert render.text(None) == render.MISSING
    judgment = _judgment(narrative={"macro_read": 5})
    body = render.render_brief(CONTEXT, judgment, PLAN, date="2026-08-31")
    assert "### 大盘速读" in body


def test_pipeline_diagnostics_are_not_published_verbatim_under_待补():
    # #2260: context.issues named files and field paths on the public page.
    context = {"issues": ["core.json 的 quant.left_side 解析失败", "07226 日线缺 3 根"],
               "research_surface": {"errors": ["peer_scan stage timeout"]}}
    section = render.data_holes_section(context, {})
    assert "core.json" not in section and "peer_scan" not in section
    assert "07226 日线缺 3 根" in section
    assert "内部诊断" in section


def test_an_unknown_risk_voice_still_renders_three_named_voices():
    judgment = _judgment(narrative={"risk_voice_first": None})
    body = render.render_brief(CONTEXT, judgment, PLAN, date="2026-08-31")

    for voice in ("Aggressive", "Conservative", "Neutral"):
        assert voice in body


def test_the_judge_table_comes_from_the_plan_not_the_prose():
    """The plan is the validated boundary; the report must not restate it in the
    model's own words, or the two can disagree about what was decided."""
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")
    judge = body[body.index("### 今日动作"):body.index("### 下一节点")]

    assert "**cut**" in judge and "risk_rebalance" in judge
    assert "technical_breakdown + relative_strength" in judge
    assert "hold_and_watch" in judge


SECTOR_SCAN = {
    "sectors": [{
        "theme": "HK AI 大模型",
        "top_movers": [{"ticker": "09678", "name": "云知声", "pct": 22.0}],
        "self": [{"ticker": "00100", "pct": -4.51, "rank_text": "落后",
                  "attribution": "利好盘后才公布"}],
    }],
}


def test_the_sector_sweep_is_rendered_when_the_scan_exists():
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31",
                               sector_scan=SECTOR_SCAN)
    sector = body[body.index("### 板块全景"):body.index("### 大盘速读")]

    assert "09678" in sector and "落后" in sector
    assert "利好盘后才公布" in sector
    assert "板块内部分化。" in sector, "the model's read sits with the table"


def test_a_missing_sector_scan_still_publishes_the_read():
    """A day the search quota was spent still has to publish."""
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")
    sector = body[body.index("### 板块全景"):body.index("### 大盘速读")]

    assert "板块内部分化。" in sector
    assert "|" not in sector, "no table when there is no scan"


def test_the_card_carries_the_actions_the_plan_holds():
    card = render.render_card(CONTEXT, _judgment(), PLAN, date="2026-08-31",
                              page_url="https://example.invalid/brief")

    assert "07226" in card and "6,200 股" in card
    assert "00100" in card and "持有观察" in card and "hold_and_watch" not in card
    assert card.rstrip().endswith("https://example.invalid/brief")


def test_calendar_markers_are_excluded_from_card_triggers():
    """Calendar markers never consume a trigger row."""
    plan = json.loads(json.dumps(PLAN))
    plan["watch_levels"] = {"next_nfp_date": "2026-09-04"}

    card = render.render_card(CONTEXT, _judgment(), plan, date="2026-08-31")

    assert "2026-09-04" not in card
    assert "NFP" not in card


def test_card_triggers_use_fresh_code_owned_levels_and_the_actual_proxy_subject():
    from clawock.harness.validation import check_identifier_leak

    plan = copy.deepcopy(PLAN)
    plan["watch_levels"] = {"hstech_breakdown": 9999, "book_force_derisk_usd": -300}
    card = render.render_card(CONTEXT, _judgment(), plan, date="2026-08-31")
    # 今日动作 sits below 触发位 (kcn 2026-12-02); levels end where it begins.
    levels = card[card.index("**触发位**"):card.index(f"**{render.PAGE_ACTION_HEADING}**")]

    assert "- 恒科前 20日低点 `4,246.12`" in levels
    assert "07226" not in levels and "HKHSTECH" not in levels
    assert "9,999" not in levels and "强制减仓" not in levels
    assert check_identifier_leak(levels) == []


def test_card_caps_actions_and_technical_triggers():
    context = copy.deepcopy(CONTEXT)
    plan = copy.deepcopy(PLAN)
    action = next(row for row in PLAN["decisions"] if row["action"] != "hold_and_watch")
    plan["decisions"] = [{**action, "ticker": f"T{i}"} for i in range(5)]
    for i in range(10):
        ticker = f"T{i}"
        context["portfolio"]["portfolios"]["us_stocks"]["holdings"].append(
            {"ticker": ticker, "shares": 1})
        context["quant_signals"]["rows"][ticker] = {
            "code": f"us{ticker}.OQ", "status": "fresh", "prior_20d_low": 10 + i,
        }
    card = render.render_card(context, _judgment(), plan)
    _, separator, triggers = card.partition("**触发位**")
    assert separator
    triggers, _, action_part = triggers.partition(f"**{render.PAGE_ACTION_HEADING}**")
    # 今日动作 moved below the levels (kcn 2026-12-02): the caps apply to the
    # action rows, wherever they sit.
    assert sum(line.startswith("- **T") for line in action_part.splitlines()) == 3
    assert sum(line.startswith("- ") for line in triggers.splitlines()) == 8
    assert "- T0 前 20日低点 `10`" in triggers
    assert ".OQ" not in triggers


@pytest.mark.usefixtures("historical_publication_replay")
def test_rendering_from_a_workspace_writes_both_artifacts(tmp_path):
    tmp = tmp_path / "memory" / ".tmp"
    tmp.mkdir(parents=True)
    (tmp / "brief-context-2026-08-31.json").write_text(
        json.dumps(CONTEXT, ensure_ascii=False), encoding="utf-8")
    (tmp / "brief-judgment-2026-08-31.json").write_text(
        json.dumps(_judgment(), ensure_ascii=False), encoding="utf-8")
    (tmp_path / "memory" / "2026-08-31-plan.json").write_text(
        json.dumps(PLAN, ensure_ascii=False), encoding="utf-8")
    # A complete morning includes the sector sweep; without it the render is
    # still published and now says so (see the two tests below).
    (tmp / "sector-scan-2026-08-31.json").write_text(json.dumps({
        "date": "2026-08-31",
        "sectors": [{"theme": "HK AI", "top_movers": [], "self": []}],
    }, ensure_ascii=False), encoding="utf-8")

    issues, body = render.render_from_workspace(tmp_path, "2026-08-31")

    assert issues == []
    assert (tmp_path / "memory" / "2026-08-31-pre-open.md").read_text(
        encoding="utf-8") == body
    assert (tmp / "brief-card-2026-08-31.txt").exists()


def test_published_brief_routes_through_the_atomic_writer():
    source = (ROOT / "src/clawock/harness/brief_render.py").read_text(encoding="utf-8")
    body = source[source.index("def render_from_workspace"):source.index("\n\n# --- CLI")]
    assert 'safe_write_text(str(paths["brief"]), body)' in body
    assert 'paths["brief"].write_text' not in body


def test_unreadable_inputs_report_instead_of_overwriting_the_report(tmp_path):
    """A renderer that cannot run must leave what is published alone."""
    (tmp_path / "memory").mkdir()
    existing = tmp_path / "memory" / "2026-08-31-pre-open.md"
    existing.write_text("previously published", encoding="utf-8")

    issues, body = render.render_from_workspace(tmp_path, "2026-08-31")

    assert body is None
    assert issues and "渲染跳过" in issues[0]
    assert existing.read_text(encoding="utf-8") == "previously published"


def test_verdict_reads_as_a_badge_not_a_word():
    """The Confidence table's one categorical column has to be scannable.

    Before #1272 the cell was the bare word 看空, so which way the book leaned
    could only be read row by row.  The badge carries the same word plus the
    two things a scan needs: a glyph, and a class the stylesheet tints.
    """
    cell = render.verdict_badge("bearish")

    assert cell == '<span class="verdict verdict-bearish">🔴 看空</span>'
    assert "看空" in cell, "the word stays — the glyph adds to it, never replaces it"


def test_every_contract_verdict_has_a_badge():
    """`packet.VERDICTS` is the enum's authority; a value it admits and this
    module has no badge for would render as a raw `mixed` in the table."""
    from clawock.decision import packet

    assert set(render.VERDICT_LABELS) == packet.VERDICTS
    for verdict in packet.VERDICTS:
        assert render.verdict_badge(verdict).startswith(
            f'<span class="verdict verdict-{verdict}">')


def test_an_unknown_verdict_still_prints_itself():
    """Same rule as every other cell: rendering does not reject producer data.
    An off-enum verdict is postflight's to refuse, not the renderer's to drop."""
    assert render.verdict_badge("euphoric") == "euphoric"
    assert render.verdict_badge(None) == render.MISSING


def test_the_confidence_table_carries_the_badge():
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")
    table = body[body.index("### 今日动作 · 信心与判定"):body.index("### 下一节点")]

    assert '<span class="verdict verdict-bearish">🔴 看空</span>' in table
    assert "| 看空 |" not in table, "the plain-text cell is what #1272 replaced"


def test_the_judgment_prints_only_what_the_call_did_not_already_say():
    """2026-09-11: 今日动作 and 信心与判定 were two entries per ticker whose two
    rationales ended in the same forty characters. One entry now; the judgment
    keeps only its own clauses, and a judgment that adds nothing prints nothing."""
    shared = "cut 释放 17,707 HKD 留现金；03033 1x 替代 buy 腿 blocked (无 technical setup)"
    decision = {**PLAN["decisions"][0], "rationale": "硬止损 -34.5% ≤ -18% 线。" + shared + "。"}
    judgment = _judgment()
    target = render._judgments(judgment)[str(decision["ticker"])]
    target["rationale"] = ("reflections 持×5 胜 2 (40%) 不如 cut 历史胜率. "
                           "cut 释放 17,707 HKD 留现金; 03033 1x 替代 buy 腿 blocked (无 technical setup).")
    plan = {**PLAN, "decisions": [decision] + PLAN["decisions"][1:]}
    body = render.render_brief(CONTEXT, judgment, plan, date="2026-08-31")
    section = body[body.index("### 今日动作"):body.index("### 下一节点")]

    assert section.count("17,707") == 1, "the shared clause printed twice"
    assert "reflections 持×5 胜 2 (40%) 不如 cut 历史胜率" in section
    assert "**判定**" in section and "**证伪条件**" in section
    assert "### 信心与判定" not in body, "a second per-ticker section came back"

    target["rationale"] = shared
    body = render.render_brief(CONTEXT, judgment, plan, date="2026-08-31")
    first = body[body.index("### 今日动作"):].split("\n- ", 2)[1]
    assert "**判定**" not in first, "a judgment with nothing new still got a field"


def test_unsaid_keeps_decimals_whole():
    assert render._unsaid("浮亏 -71.8% 仍在扩大. 另一句", "另一句") == "浮亏 -71.8% 仍在扩大"


def test_the_stylesheet_tints_every_badge_class():
    """The class is only worth emitting if the page that renders the brief
    defines it — `site/_layouts/default.html` is the layout for memory/*.md."""
    from clawock.decision import packet

    layout = (ROOT / "site" / "_layouts" / "default.html").read_text(
        encoding="utf-8")

    for verdict in packet.VERDICTS:
        assert f"article .verdict-{verdict}" in layout, verdict
    # Tokens, not literals: the layout redefines --green/--red under
    # prefers-color-scheme, so a hardcoded hex would be wrong in one theme.
    assert "var(--green)" in layout and "var(--red)" in layout


# ── the four-part layout, and the two ways it can silently break ────────────

def test_the_appendix_says_markdown_1_or_every_table_in_it_ships_as_pipes():
    """Load-bearing attribute, not decoration.

    The site runs kramdown with `input: GFM`, and kramdown does not parse
    markdown inside a block-level HTML element unless the element says so. Drop
    `markdown="1"` and every table in the appendix reaches the page as literal
    `|` characters — while the markdown itself stays valid, so neither
    `validate_markdown` nor the table-column checker would see anything wrong.
    """
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")
    opening = body[body.index("<details"):body.index(">", body.index("<details")) + 1]
    assert 'markdown="1"' in opening, (
        f"appendix opens as {opening!r} — kramdown will ship its tables as text")


def test_the_reference_material_is_folded_and_the_call_is_not():
    """The page has to open on the decision, not on the book."""
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")
    fold = body.index("<details")
    for heading in ("## 今天做什么", "## 我的看法", "## 这本账现在什么样"):
        assert body.index(heading) < fold, f"{heading} was folded away"
    for heading in ("### 昨日兑现", "### 决策校准", "### 待补"):
        assert body.index(heading) > fold, f"{heading} is reference material, not the call"
    assert body.index("## 今天做什么") < body.index("## 我的看法"), (
        "the answer comes before the argument")


def test_exactly_four_parts_and_one_subsection_convention():
    """Twenty flat `##` with four heading styles is the thing this replaced.

    `##` is a part; `###` is a subsection; nothing else. The old report mixed
    `## Header — Book 双视角`, `### 集中度（core.concentration）`, `## ▎仓位明细`
    and `## Tier 1 — 4 Analyst 大表` in one document, and printed internal field
    names in the headings a reader sees.
    """
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")
    parts = [line for line in body.splitlines() if line.startswith("## ")]
    assert parts == ["## 今天做什么", "## 我的看法", "## 这本账现在什么样"], parts
    subs = [line for line in body.splitlines() if line.startswith("### ")]
    assert subs, "the parts have no subsections"
    for line in parts + subs:
        assert "▎" not in line, f"{line!r} still carries the card ornament"
        for leak in ("core.", "context.", "risk_discipline", "decision_metrics",
                     "Tier ", "plan.json"):
            assert leak not in line, f"{line!r} prints an internal name at the reader"


# ── the trimmed surface and the full one must not drift apart ───────────────

def test_the_card_and_the_page_agree_on_what_comes_first():
    """A reader taps the card's link expecting the same report, not another one.

    The card used to lead with the book — 1.3KB of balance between the reader and
    the four cuts the brief exists to state — while the page (after the four-part
    regroup) leads with the call. Same report, two orders, and whichever one you
    read second felt wrong.
    """
    judgment = _judgment()
    page = render.render_brief(CONTEXT, judgment, PLAN, date="2026-08-31")
    card = render.render_card(CONTEXT, judgment, PLAN, date="2026-08-31")

    # kcn 2026-10-19: the card's book is one summary line under the title (the
    # 1.3KB section is gone); after it the card follows the page: call, then
    # levels. kcn 2026-12-02: 今日动作 moved to the bottom of the card (after
    # 触发位); the page keeps its own order.
    assert card.index("**核心结论**") < card.index("**触发位**") < card.index(
        f"**{render.PAGE_ACTION_HEADING}**"), "the card's call and levels are out of order"
    assert page.index("### " + render.PAGE_ACTION_HEADING) < page.index("## " + render.PAGE_BOOK_PART), (
        "the page puts the book before the call")


def test_both_surfaces_call_the_action_section_the_same_thing():
    """Renaming a heading on one surface only is how they drift."""
    judgment = _judgment()
    page = render.render_brief(CONTEXT, judgment, PLAN, date="2026-08-31")
    card = render.render_card(CONTEXT, judgment, PLAN, date="2026-08-31")
    assert f"### {render.PAGE_ACTION_HEADING}" in page
    assert f"**{render.PAGE_ACTION_HEADING}**" in card
    assert render.CARD_BOOK_HEADING in render.PAGE_BOOK_PART, (
        "the card's book heading should read as a short form of the page's part, "
        f"got {render.CARD_BOOK_HEADING!r} vs {render.PAGE_BOOK_PART!r}")


def test_the_card_keeps_its_own_ornament_and_the_page_does_not():
    """The card's hierarchy is the chat style (a title, bold labels, `-` rows —
    chat_card, kcn 2026-10-19); the page's is markdown headings, never `▎`."""
    judgment = _judgment()
    card = render.render_card(CONTEXT, judgment, PLAN, date="2026-08-31")
    page = render.render_brief(CONTEXT, judgment, PLAN, date="2026-08-31")
    assert card.splitlines()[0].startswith("**📊 盘前简报") and "**核心结论**" in card and "▎" not in card
    assert not any(line.startswith("#") and "▎" in line for line in page.splitlines())



def _workspace_without_a_sweep(tmp_path, date="2026-08-31"):
    tmp = tmp_path / "memory" / ".tmp"
    tmp.mkdir(parents=True)
    (tmp / f"brief-context-{date}.json").write_text(
        json.dumps(CONTEXT, ensure_ascii=False), encoding="utf-8")
    (tmp / f"brief-judgment-{date}.json").write_text(
        json.dumps(_judgment(), ensure_ascii=False), encoding="utf-8")
    (tmp_path / "memory" / f"{date}-plan.json").write_text(
        json.dumps(PLAN, ensure_ascii=False), encoding="utf-8")
    return tmp_path


@pytest.mark.usefixtures("historical_publication_replay")
def test_a_missing_sector_sweep_is_reported_and_still_publishes(tmp_path):
    """The sweep is model-written, and it stopped after 2026-08-27.

    Eight sessions produced no `sector-scan-*.json`: the report's 板块全景
    quietly degraded to the model's read with no table, and the only trace
    anywhere was a grey 「12天前 · 待 brief 刷新」 on one dashboard card. The
    section is optional by design — a day the search quota is spent still has to
    publish — but optional is not the same as unremarkable.
    """
    issues, body = render.render_from_workspace(
        _workspace_without_a_sweep(tmp_path), "2026-08-31")

    assert render.SECTOR_SCAN_MISSING in issues
    assert body, 'the brief still publishes without the sweep'
    assert "板块全景" in body, 'the section stays, carrying the read alone'


@pytest.mark.usefixtures("historical_publication_replay")
def test_the_report_is_worded_the_same_every_morning(tmp_path):
    """It is aggregated on, so it must not carry the day in it: a message with
    the date would open a new row daily and the count would never leave 1."""
    first, _ = render.render_from_workspace(
        _workspace_without_a_sweep(tmp_path / "mon"), "2026-08-31")
    second, _ = render.render_from_workspace(
        _workspace_without_a_sweep(tmp_path / "tue", "2026-09-01"),
        "2026-09-01")

    assert render.SECTOR_SCAN_MISSING in first
    assert render.SECTOR_SCAN_MISSING in second
    assert "2026" not in render.SECTOR_SCAN_MISSING


@pytest.mark.usefixtures("historical_publication_replay")
def test_a_sweep_with_no_sectors_counts_as_missing(tmp_path):
    """An empty `sectors` renders exactly the same section as no file at all,
    so it must read the same way here — a written-but-empty artifact is the
    shape that makes "we looked" and "there is none" identical."""
    ws = _workspace_without_a_sweep(tmp_path)
    (ws / "memory" / ".tmp" / "sector-scan-2026-08-31.json").write_text(
        json.dumps({"date": "2026-08-31", "sectors": []}), encoding="utf-8")

    issues, _ = render.render_from_workspace(ws, "2026-08-31")

    assert render.SECTOR_SCAN_MISSING in issues


@pytest.mark.usefixtures("historical_publication_replay")
def test_the_sweeps_own_column_is_the_session_change_not_the_position_day(tmp_path):
    """#3107: 07709 was bought on 10-16. Its position-day change against the
    fill was -4.24% and the session was +2.73% (18.68 -> 19.19); the model
    copied the first under 「上一场收盘」 while 仓位明细 printed the second.
    The harness writes that column now, and the dashboard's file agrees."""
    date = "2026-08-31"
    ws = _workspace_without_a_sweep(tmp_path, date)
    context = copy.deepcopy(CONTEXT)
    context["portfolio"]["portfolios"]["hk_stocks"]["holdings"].append(
        {"ticker": "07709", "name": "XL二南方海力士", "shares": 100, "cost_basis": 20.04,
         "current_price": 19.19, "prev_close": 18.68, "today_change_pct": -4.24,
         "pnl_percent": -4.24, "pnl_abs": -85.0, "data_source": "Tencent"})
    tmp = ws / "memory" / ".tmp"
    (tmp / f"brief-context-{date}.json").write_text(
        json.dumps(context, ensure_ascii=False), encoding="utf-8")
    scan = {"date": date, "sectors": [{
        "theme": "存储芯片", "top_movers": [{"ticker": "SNDK", "name": "闪迪", "pct": 7.23}],
        "self": [{"ticker": "07709", "pct": -4.24, "rank_text": "落后",
                  "attribution": "港股两倍壳 10-16 收 19.19 跌 4.24%，5 日 -45.8% 对正股同周 -16%"},
                 {"ticker": "07226", "pct": -0.8, "rank_text": "中位"},
                 {"ticker": "00700", "pct": 1.65, "rank_text": "领涨"}]}]}
    (tmp / f"sector-scan-{date}.json").write_text(json.dumps(scan), encoding="utf-8")

    issues, body = render.render_from_workspace(ws, date)

    row = next(line for line in body.splitlines() if line.startswith("| 存储芯片 | 07709"))
    assert "+2.73%" in row and "4.24" not in row
    # #3116: the attribution's clause quoting the replaced figure goes with it;
    # the rest of the sentence stays.
    assert "5 日 -45.8% 对正股同周 -16%" in row and "跌" not in row
    # 07226 has no prior close in the book: no session figure, not a guess.
    assert any(line.startswith("| 存储芯片 | 07226 | —") for line in body.splitlines())
    written = json.loads((tmp / f"sector-scan-{date}.json").read_text(encoding="utf-8"))
    assert [own["pct"] for own in written["sectors"][0]["self"]] == [2.73, None, 1.65]
    assert written["sectors"][0]["self"][0]["attribution"] == "5 日 -45.8% 对正股同周 -16%"
    assert any("07709 -4.24→2.73（归因删去「港股两倍壳 10-16 收 19.19 跌 4.24%」）" in issue
               for issue in issues)


def test_an_attribution_keeps_its_clauses_when_the_number_was_not_replaced():
    """Only the figure the harness overrode is dropped: a row whose written pct
    was already the session's, or another percentage in the sentence, stays."""
    scan = {"sectors": [{"theme": "t", "self": [
        {"ticker": "00700", "pct": 1.65, "attribution": "回购，涨 1.65%"},
        {"ticker": "07709", "pct": -4.24, "attribution": "跌 4.24%，正股 14.24%，同周 -4.2%"}]}]}
    context = copy.deepcopy(CONTEXT)
    context["portfolio"]["portfolios"]["hk_stocks"]["holdings"].append(
        {"ticker": "07709", "shares": 100, "current_price": 19.19, "prev_close": 18.68})

    changed = render.bind_sector_self(scan, context)

    own = scan["sectors"][0]["self"]
    assert [c[0] for c in changed] == ["07709"]
    assert own[0]["attribution"] == "回购，涨 1.65%"
    assert own[1]["attribution"] == "正股 14.24%，同周 -4.2%"


# ── tables for numbers, entries for prose, one card per subsection ───────────
#    (2026-09-11: "在 dashboard 里看 brief 也很丑，也没什么卡片区块感，数据排版也很杂乱")

PROSE_SECTIONS = ("今日动作", "分析师四格", "同行扫描", "社交舆情")


def _section(body, heading):
    start = body.index(f"### {heading}")
    end = body.find("\n### ", start + 1)
    return body[start:end if end != -1 else len(body)]


def test_prose_is_never_laid_out_as_a_table_cell():
    """Five sections used to put prose in a column — up to 668 characters in one
    cell on 2026-09-11, a 4,880px table on a phone. They are entries now."""
    long_reason = "硬止损破位且纪律债逐日加码，" * 30
    plan = {**PLAN, "decisions": [{**PLAN["decisions"][0], "rationale": long_reason}]}
    body = render.render_brief(CONTEXT, _judgment(), plan, date="2026-08-31")

    for heading in PROSE_SECTIONS:
        section = _section(body, heading)
        assert '<div class="brief-entries" markdown="1">' in section, heading
        assert not any(line.startswith("|") for line in section.splitlines()), heading
    assert long_reason.strip() in _section(body, "今日动作")


def test_a_pipe_inside_an_entry_is_escaped_or_it_becomes_a_table():
    """GFM reads a pipe in a PLAIN paragraph line as a table row too. The first
    render of the entries layout turned three news headlines into three one-row
    tables in the middle of 社交舆情 — and the column-consistency check above
    could not see it, because those lines do not start with a pipe."""
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")

    for heading in PROSE_SECTIONS:
        for line in _section(body, heading).splitlines():
            unescaped = line.replace("\\|", "")
            assert "|" not in unescaped, f"{heading}: {line}"
    assert "Southbound buys" in body and "敞口保留" in body


def test_a_feed_headline_cannot_open_markup_in_running_text():
    """Headlines are the one unvalidated input: in a cell they only needed their
    pipes escaped, as running text they could open a link or raw HTML."""
    context = {**CONTEXT, "sentiment": {"tickers": [{"ticker": "07226", "news_top": [
        {"title": "<b onclick=x> [x](e) *boom*"}]}]}}   # ≤36 chars: the section truncates
    section = _section(render.render_brief(context, _judgment(), PLAN, date="2026-08-31"),
                       "社交舆情")

    assert "<b " not in section and "&lt;b " in section
    assert "\\[x\\]" in section and "\\*boom\\*" in section


def test_model_prose_and_plan_rationale_cannot_open_raw_html():
    payload = "<img src=x onerror=alert(1)>"
    judgment = _judgment()
    judgment["portfolio_assessment"] = payload
    judgment["narrative"]["bull"] = payload
    judgment["ticker_judgments"][0]["falsifier"] = payload
    plan = {**PLAN, "decisions": [{**PLAN["decisions"][0], "rationale": payload}]}
    body = render.render_brief(CONTEXT, judgment, plan, date="2026-08-31")
    assert payload not in body
    assert body.count("&lt;img src=x onerror=alert(1)>") >= 4


def test_holding_quote_source_cannot_open_raw_html():
    """`data_source` is a free-text quote stamp, not model prose, and it reaches
    the leg header outside any table cell (#3001)."""
    payload = "<img src=x onerror=alert(1)>"
    context = copy.deepcopy(CONTEXT)
    context["portfolio"]["portfolios"]["hk_stocks"]["holdings"][0]["data_source"] = payload
    body = render.render_brief(context, _judgment(), PLAN, date="2026-08-31")
    assert payload not in body
    assert "报价源 &lt;img src=x onerror=alert(1)>" in body


def test_every_card_and_entries_block_says_markdown_1():
    """Same load-bearing attribute as the appendix: without it kramdown ships the
    whole card's contents as literal markdown."""
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")
    lines = body.splitlines()

    opened = [i for i, line in enumerate(lines)
              if line.startswith('<div class="brief-card') or
              line.startswith('<div class="brief-entries')]
    assert len(opened) >= 10
    for i in opened:
        assert 'markdown="1"' in lines[i], lines[i]
        assert lines[i + 1] == "", "GitHub renders markdown in an HTML block only after a blank line"
    assert body.count("<div ") == body.count("</div>")


def test_every_subsection_is_a_card_and_keeps_its_heading():
    """The card is a wrapper, not a new heading level: postflight and every other
    reader key on the `###` names, so a card must never replace one."""
    body = render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31")
    main = body.split('<details class="brief-appendix"')[0]

    headings = [line for line in main.splitlines() if line.startswith("### ")]
    cards = main.count('<div class="brief-card"')
    assert headings and cards == len(headings), (cards, len(headings))
    assert '<div class="brief-card brief-lede" markdown="1">' in main


def test_postflight_still_finds_every_required_section(tmp_path):
    from clawock.harness import brief_postflight

    path = tmp_path / "2026-08-31-pre-open.md"
    path.write_text(render.render_brief(CONTEXT, _judgment(), PLAN, date="2026-08-31"))

    missing = [issue for issue in brief_postflight.validate_markdown(path, CONTEXT)
               if "缺段标记" in issue]
    assert missing == []


def test_the_stylesheet_draws_the_cards_it_is_given():
    """Classes are only worth emitting if the layout for memory/*.md defines them,
    and the card look must stay scoped: the weekly reviews, FAQ and evidence
    pages share this layout and were designed as a single panel."""
    layout = (ROOT / "site" / "_layouts" / "default.html").read_text(encoding="utf-8")

    for selector in (".brief-card {", ".brief-entries > ul", ".entry-meta",
                     "article:has(.brief-card) {"):
        assert selector in layout, selector
    # Theme-following: the card's lit edge and shadow are tokens with a value in
    # BOTH theme blocks, for the #1272 reason. They used to be `--card-edge` /
    # `--card-shadow`, declared twice in this file — a second private copy of a
    # pair the dashboard already had. The layout links the shared stylesheet
    # now, so the brief card is drawn with the same `--spec-1` / `--shadow-card`
    # every other card on the site uses; the per-theme requirement is unchanged,
    # it is just checked where the values live.
    assert "box-shadow: inset 0 1px 0 var(--spec-1), var(--shadow-card)" in layout
    shared = (ROOT / "site" / "assets" / "css" / "dashboard.css").read_text(
        encoding="utf-8")
    assert shared.count("--spec-1:") == 2 and shared.count("--shadow-card:") == 2, (
        "the lit edge and the card shadow need a value in both theme blocks of "
        "the shared stylesheet — a white edge vanishes on a white card")


def test_the_action_chip_uses_the_contrast_step_of_the_accent():
    """The hue token colours the tint; its darker ink step colours small text."""
    layout = (ROOT / "site" / "_layouts" / "default.html").read_text(
        encoding="utf-8")
    start = layout.index(
        ".brief-entries li > p:first-child > strong:nth-of-type(2) {")
    rule = layout[start:layout.index("}", start)]
    assert "color: var(--accent-ink)" in rule
    assert "background: color-mix(in srgb, var(--accent) 14%, transparent)" in rule


def test_the_phone_clamp_cannot_hide_text_without_a_script():
    """The two-line clamp is keyed on `.brief-js`, which only the layout's own
    script sets — with no script there is no clamp, so no text becomes
    unreachable. The script measures before it offers "展开全文"."""
    layout = (ROOT / "site" / "_layouts" / "default.html").read_text(encoding="utf-8")

    clamp_rules = [line for line in layout.splitlines() if "line-clamp: 2" in line]
    assert clamp_rules
    block = layout[layout.index(".brief-js .brief-entries li > p"):]
    assert block.index(".brief-js") == 0
    assert "root.classList.add('brief-js')" in layout
    assert "p.scrollHeight > p.clientHeight" in layout
    assert ":not(:has(> .entry-meta))" in layout, "the enum line must never clamp"
    # It may be tucked away — but only on a tile the script made tappable, so it
    # is never more than one action from the reader.
    hidden = [line for line in layout.splitlines()
              if "p:has(> .entry-meta)" in line and "not(:has" not in line]
    assert hidden and all("li.is-clamped:not(.is-open)" in line for line in hidden)


def test_reasoning_that_names_a_section_cannot_stand_in_for_it(tmp_path):
    """Entry field lines start with a bold label. The reasoning after the label
    must not satisfy a required section: the 09-11 rationale for 07226 says
    "Judge 段明确要求…", and 'Judge' is an alias for 今日动作."""
    from clawock.harness import brief_postflight

    plan = {**PLAN, "decisions": [{**PLAN["decisions"][0],
                                   "rationale": "Judge 段明确要求三选一关闭。"}]}
    body = render.render_brief(CONTEXT, _judgment(), plan, date="2026-08-31")
    without_heading = body.replace(f"### {render.PAGE_ACTION_HEADING}", "### 别的名字")
    path = tmp_path / "x-pre-open.md"
    path.write_text(without_heading)

    issues = brief_postflight.validate_markdown(path, CONTEXT)
    assert 'pre-open.md 缺段标记 "今日动作"' in issues


def test_size_health_counts_words_not_layout(tmp_path):
    """The reading-burden budget must not move when only the markup does."""
    from clawock.harness import brief_postflight

    words = "硬止损破位且纪律债逐日加码。" * 40
    plain = tmp_path / "plain.md"
    plain.write_text(f"### 今日动作\n\n{words}\n")
    carded = tmp_path / "carded.md"
    carded.write_text(
        '<div class="brief-card" markdown="1">\n\n### 今日动作\n\n'
        '<div class="brief-entries" markdown="1">\n\n'
        f'- **07226** · **cut**\n\n  <span class="entry-meta">risk_rule</span>\n\n'
        f"  {words}\n\n</div>\n\n</div>\n")

    a = brief_postflight.assess_brief_readability(plain)
    b = brief_postflight.assess_brief_readability(carded)
    assert b["file_bytes"] > a["file_bytes"] + 100          # the markup is real …
    assert abs(b["bytes"] - a["bytes"]) < 60                 # … and not counted


def test_the_manual_render_defaults_to_the_hk_desk_date(tmp_path, monkeypatch):
    """`clawock brief render` with no `--date` must name the same day the rest of
    the pipeline does. The automated chain always passes the date explicitly, so
    this default is the one place a UTC checkout could render (and overwrite)
    yesterday's published brief between 00:00 and 08:00 HKT.

    The stub returns a day in the past, which no host's local calendar can be
    sitting on, so the assertion proves the default is routed through the HK
    calendar rather than passing on a machine whose local day agrees with HKT.
    """
    from datetime import date as _d

    from clawock import sessions

    monkeypatch.setattr(sessions, "hkt_today", lambda at=None: _d(2026, 7, 1))
    seen = {}

    def _capture(workspace, date, **kwargs):
        seen["date"] = date
        return ([], None)

    monkeypatch.setattr(render, "render_from_workspace", _capture)

    render.main(["--dry-run", "--workspace", str(tmp_path)])

    assert seen["date"] == "2026-07-01"


def test_a_failed_influencer_filter_says_so_instead_of_dropping_the_section(tmp_path, monkeypatch):
    # #2189: an empty radar used to drop the section outright, so a failed
    # relevance filter read exactly like a quiet day.
    quiet = {"influencer": {"counts": {"total": 0}, "llm_filter_status": "no_candidates"}}
    assert render.influencer_section(quiet) == ""

    path = tmp_path / sentiment.STATEMENTS_FILE
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "counts": {"total": 0}, "items": [], "llm_filter_status": "failed",
    }))
    monkeypatch.setattr(brief_preflight, "WS", tmp_path)
    monkeypatch.setattr(brief_preflight.live_plugins, "service", lambda name: sentiment.Sentiment(36))
    issues = []
    reading = brief_preflight.load_influencer_feed(issues)
    assert issues == ["influencer load exception: filter failed"]
    section = render.influencer_section({"influencer": reading})
    assert section.startswith("### 名人异动 / 政策风向")
    assert "LLM 相关性筛选本轮失败" in section

    kept = {"influencer": {"counts": {"total": 1, "held_hits": 1}, "age_hours": 3.0,
                           "llm_filter_status": "failed_kept_previous",
                           "held_hits": [{"author": "A", "stance": "buy", "summary_cn": "x"}]}}
    section = render.influencer_section(kept)
    assert "LLM 相关性筛选本轮失败" in section
    assert "[撞持仓]" not in section
    kept["influencer"]["llm_filter_status"] = "ok"
    section = render.influencer_section(kept)
    assert "[撞持仓]" in section
    assert "筛选" not in section


def test_calibration_count_matches_active_brier_and_missing_count_is_not_borrowed():
    from clawock.harness.brief_render import calibration_section
    metrics = {'settled_episodes': 18, 'raw_decisions': 203, 'brier': 0.2418,
               'brier_baseline_loo': 0.3333, 'calibration': {'active': {'n': 4}}}
    rendered = calibration_section({'decision_metrics': metrics}, {})
    assert '全体已结算 **18**' in rendered and '主动校准样本 **4**' in rendered
    assert '主动口径 Brier 0.2418 vs 留一常数基准 0.3333' in rendered
    assert '主动校准样本未填满' in rendered
    metrics.pop('calibration')
    rendered = calibration_section({'decision_metrics': metrics}, {})
    assert '主动校准样本 **18**' not in rendered
    assert '主动校准样本未填满' in rendered


@pytest.mark.usefixtures("historical_publication_replay")
def test_cli_render_writes_the_custom_card_footer(tmp_path):
    from clawock.cli import main

    cache = tmp_path / "memory" / ".tmp"
    cache.mkdir(parents=True)
    for name, data in (("context", CONTEXT), ("judgment", _judgment())):
        (cache / f"brief-{name}-2026-08-31.json").write_text(json.dumps(data))
    (tmp_path / "memory" / "2026-08-31-plan.json").write_text(json.dumps(PLAN))
    profile = tmp_path / "config/profiles/two-market/profile.json"
    profile.parent.mkdir(parents=True)
    profile.write_text((ROOT / "examples/profiles/two-market/profile.json").read_text())
    assert main(["brief", "render", "--workspace", str(tmp_path),
                 "--profile", "two-market",
                 "--date", "2026-08-31", "--page-url",
                 "https://example.invalid/custom-brief"]) == 0
    card = (cache / "brief-card-2026-08-31.txt").read_text()
    assert card.rstrip().endswith("https://example.invalid/custom-brief")
    assert (tmp_path / "memory" / "2026-08-31-pre-open.md").exists()


def test_judgment_confidence_difference_and_required_thoughts_are_visible():
    judgment = _judgment()
    judgment['ticker_judgments'][0]['confidence'] = 0.62
    section = render.judge_section(PLAN, judgment)
    assert '信心 92%' in section
    assert '判断信心 62%（与行动信心不同）' in section
    for key in ('assessment', 'counterargument', 'next_evidence'):
        assert judgment['ticker_judgments'][0][key].rstrip('。') in section


def test_card_book_total_is_a_whole_bold_line_and_the_legs_a_table():
    """2026-10-22: WeChat did not bold a half-bold line with `$` on both sides
    of the closing `**`. The total is its own bold line; the legs sit in a
    table whose header names the currency, so no line carries two `$`."""
    lines = render.render_card(CONTEXT, _judgment(), PLAN, date="2026-08-31").splitlines()
    assert lines[1] == "**合计盈亏 -6,318 USD**"
    assert "| 今日 HKD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |" in lines
    assert "| 今日 USD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |" in lines
    assert "| -160 | — | -6,964（-25.7%） | — | 1/1 | — |" in lines
    assert not any(currency in '\n'.join(lines) for currency in ("USD$", "HKD$"))



def test_the_leg_header_collapses_the_alt_prefix_source_spelling():
    """The exchange-prefix retry is the same Eastmoney feed, not a second source (#3367)."""
    ctx = copy.deepcopy(CONTEXT)
    ctx["portfolio"]["portfolios"]["us_stocks"]["holdings"] = [
        {"ticker": "AAA", "name": "A", "shares": 1, "cost_basis": 1,
         "current_price": 1, "data_source": "Eastmoney (alt-prefix) Nov 10, 2026 19:03 ET"},
        {"ticker": "BBB", "name": "B", "shares": 1, "cost_basis": 1,
         "current_price": 1, "data_source": "Eastmoney Nov 10, 2026 19:03 ET"},
    ]
    text = render.holdings_section(ctx)
    us_header = next(line for line in text.splitlines() if line.startswith("**US leg**"))
    assert us_header.count("Eastmoney") == 1, us_header
    assert "alt-prefix" not in us_header


def test_level_labels_name_close_and_a_zscore_window():
    """The card must not print the plan's raw `close` / `zscore20` tokens (#3449).

    Chinese words run together, exactly as `_level_label`'s contract says; the
    dashboard's Watch Levels card names the same words (#2194).
    """
    assert render._level_label('hstech_close') == '恒科收盘'
    assert render._level_label('rklb_zscore20') == 'RKLB 20日 z 值'


def test_the_card_names_every_driver_the_ledger_can_carry():
    """#3496: `peer` (and macro/sentiment) are legal ledger enum values, but a
    missing translation silently dropped the driver word from the action line."""
    from clawock.harness import brief_render as render_module
    assert {"peer", "macro", "sentiment"} <= set(render_module._DRIVER_WORDS)
    plan = {"decisions": [{
        "ticker": "00100", "action": "cut", "driven_by": "peer",
        "confidence": 0.62, "size": {"shares": 10}, "condition": {"type": "open"}}]}
    card = render.render_card(CONTEXT, _judgment(), plan, date="2026-08-31")
    assert "同行" in card, card


def test_table_validation_uses_kramdown_code_span_boundaries():
    from clawock.harness.validation import check_md_table_column_consistency

    good = "| a | b |\n|---|---|\n| `x|y` | z |\n| ``x`|y`` | z |"
    short = "| a | b | c |\n|---|---|---|\n| x | `y|z` |"
    unmatched = "| a | b |\n|---|---|\n| ``x|y | z |"
    assert not check_md_table_column_consistency(good)
    assert check_md_table_column_consistency(short)
    assert check_md_table_column_consistency(unmatched)


def test_non_finite_numbers_render_as_missing():
    for value in (float('nan'), float('inf'), '-inf', '1e999', 10**400, -10**400):
        assert render.money(value, currency='USD ') == render.MISSING
        assert render.pct(value) == render.MISSING
        assert render.num(value) == render.MISSING
        assert render.confidence_pct(value) == render.MISSING
        assert render._level_value('target_pct', value) == render.MISSING
        assert render._interval([0.1, value]) == render.MISSING
    assert render.num('待公布') == '待公布'


@pytest.mark.parametrize('fence', ['```', '~~~'])
def test_column_check_ignores_fenced_examples_and_keeps_real_tables(fence):
    bad_table = '| a | b |\n| --- | --- |\n| one |\n'
    example = f'{fence}markdown\n{bad_table}{fence}\n'
    assert check_md_table_column_consistency(example) == []
    assert len(check_md_table_column_consistency(example + bad_table)) == 1


def test_column_check_covers_pipe_tables_without_outer_pipes():
    from clawock.harness.validation import check_md_table_column_consistency

    bad_more = 'A | B\n--- | ---\nx | y | z\n'
    bad_fewer = 'A | B | C\n--- | ---\nx | y\n'
    good = 'A | B\n--- | ---\nx | y\n`a|b` | c\\|d\n'
    plain_sentence = '普通句子带 | 分隔符但没有表头分隔行。\n'
    assert len(check_md_table_column_consistency(bad_more)) == 1
    assert len(check_md_table_column_consistency(bad_fewer)) == 1
    assert check_md_table_column_consistency(good) == []
    assert check_md_table_column_consistency(plain_sentence) == []
