"""The 08:00 plan has to survive into the crons that execute it.

Before `plan_surface` existed, every later cron rebuilt the day from prices alone,
and on 2026-07-27 the 09:30 report told kcn to wait for a -1% pullback on a name
the brief had already ruled a non-timed discipline swap (issue #119).

Two properties matter more than the rest and are asserted directly:

* the ledger, not the plan file, decides what is still open — `clawock mark-followed`
  writes execution status only to `decisions.jsonl`, so a plan-file reader would
  keep re-proposing a filled order;
* nothing here may raise. A malformed brief artifact taking down the 30-minute
  reporting crons would be a strictly worse failure than having no plan context.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest


WS = Path(__file__).resolve().parents[1]
DATA_SCRIPTS = str(WS / "scripts" / "data")
HARNESS = str(WS / "scripts" / "harness")
TODAY = "2026-07-27"


@pytest.fixture(scope="module")
def ps():
    return pytest.importorskip("clawock.decision.plans")


def decision(**over):
    """A row shaped like the real ledger: open unless a test says otherwise."""
    row = {
        "decision_id": "dec-test-0001",
        "plan_date": TODAY,
        "ticker": "07226",
        "leg": "HK",
        "action": "cut",
        "condition": {"type": "open", "description": ""},
        "size": {"shares": 1000, "pct": 16.1},
        "confidence": 0.85,
        "driven_by": "risk_rule",
        "rationale": "4 重 breach — 纪律 swap 不是择时",
        "execution": {"status": "unknown"},
        "evaluation": {"status": "pending"},
    }
    for key, value in over.items():
        row[key] = value
    return row


@pytest.fixture
def ledger(tmp_path):
    def write(rows):
        path = tmp_path / "decisions.jsonl"
        path.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
            encoding="utf-8",
        )
        return path
    return write


@pytest.fixture
def call(ps, tmp_path):
    def run(path, *, leg="HK", today=TODAY, memory_dir=None):
        return ps.open_decisions_context(
            leg=leg, today=today, ledger=path,
            memory_dir=memory_dir or tmp_path,
        )
    return run


def test_open_decision_reaches_the_context(ledger, call):
    ctx = call(ledger([decision()]))
    assert [d["ticker"] for d in ctx["open"]] == ["07226"]
    assert ctx["carried_over"] == 0


def test_size_is_carried_verbatim(ledger, call):
    # The 2026-07-27 10:05 slot quoted "6200 股" for a swap the plan sized at 1000
    # and "各 1000 股" for a 6200-share holding in the same sentence (issue #120).
    # Prose can only quote what the context states, so the context must state the
    # plan's own number and never a derived one.
    ctx = call(ledger([decision(size={"shares": 1000, "pct": 16.1})]))
    assert ctx["open"][0]["shares"] == 1000
    assert ctx["open"][0]["pct"] == 16.1


def test_filled_order_is_not_re_proposed(ledger, call):
    # `clawock mark-followed` writes execution status to the ledger only. Reading the
    # plan file instead would keep proposing this order all day.
    ctx = call(ledger([decision(execution={"status": "followed"})]))
    assert ctx == {}


def test_declined_order_is_not_re_proposed(ledger, call):
    ctx = call(ledger([decision(execution={"status": "not_followed"})]))
    assert ctx == {}


def test_settled_decision_is_not_open(ledger, call):
    ctx = call(ledger([decision(evaluation={"status": "settled"})]))
    assert ctx == {}


def test_leg_scopes_the_context(ledger, call):
    rows = [decision(), decision(decision_id="d2", ticker="SPCH", leg="US")]
    assert [d["ticker"] for d in call(ledger(rows), leg="HK")["open"]] == ["07226"]
    assert [d["ticker"] for d in call(ledger(rows), leg="US")["open"]] == ["SPCH"]


def test_reaffirmation_keeps_history_without_duplicate_order(ledger, call):
    # A swap hanging since Friday is the single most useful thing a Monday slot
    # can say; dropping it would hide exactly the case the brief flags as 悬挂.
    rows = [decision(), decision(decision_id="d2", plan_date="2026-07-24")]
    ctx = call(ledger(rows))
    assert ctx["carried_over"] == 0
    row, = ctx["open"]
    assert row["plan_date"] == TODAY and row["open_since"] == "2026-07-24"


def test_exec_mode_comes_from_the_plan_file(ledger, call, tmp_path):
    (tmp_path / f"{TODAY}-plan.json").write_text(json.dumps(
        {"exec_mode": {"today_override": "ALL SWAPS USE MARKET-ON-OPEN (MOO)"}},
    ), encoding="utf-8")
    ctx = call(ledger([decision()]), memory_dir=tmp_path)
    assert "MARKET-ON-OPEN" in ctx["exec_mode"]


def test_missing_plan_file_still_yields_the_open_decisions(ledger, call):
    ctx = call(ledger([decision()]))
    assert ctx["open"]
    assert "exec_mode" not in ctx


def test_unparseable_plan_file_does_not_lose_the_decisions(ledger, call, tmp_path):
    (tmp_path / f"{TODAY}-plan.json").write_text("{not json", encoding="utf-8")
    ctx = call(ledger([decision()]), memory_dir=tmp_path)
    assert ctx["open"]
    assert "exec_mode" not in ctx


def test_missing_ledger_is_empty_not_an_error(call, tmp_path):
    assert call(tmp_path / "nope.jsonl") == {}


def test_corrupt_line_does_not_blind_the_rest(ledger, call, tmp_path):
    path = ledger([decision()])
    # Append-only file caught mid-write: the tail is garbage, the head is not.
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"decision_id": "half-writ')
    assert [d["ticker"] for d in call(path)["open"]] == ["07226"]


def test_a_raising_loader_degrades_to_an_error_not_to_silence(ps, monkeypatch,
                                                              ledger, call):
    """Still fail-soft — never raise into a market cron — but say so (#136).

    This asserted `== {}` when it was written. That made a failed read identical
    to the legitimate "no open decisions today", so the prose would state there
    was no plan and the #119 contradiction could return unannounced.
    """
    def boom(_path):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(ps, "_load_ledger", boom)
    context = call(ledger([decision()]))
    assert context["error"].startswith("RuntimeError: disk on fire")
    assert "open" not in context, "a failed read must not imply an empty plan"


def test_context_is_bounded(ps, ledger, call):
    # Past ~12 rows the context stops being a checklist and starts being a
    # document the slot has to read instead of act on.
    rows = [decision(decision_id=f"d{i}", ticker=f"T{i}") for i in range(20)]
    ctx = call(ledger(rows))
    assert len(ctx["open"]) == ps.MAX_DECISIONS < 20
    assert ctx["truncated"] == 20 - ps.MAX_DECISIONS


def test_duplicate_add_safety_view_is_not_truncated(ps, ledger, call):
    rows = [decision(decision_id=f"d{i}", ticker=f"T{i}") for i in range(20)]
    rows[-1] = decision(
        decision_id="open-add", ticker="ADD", action="add_only_on_trigger"
    )

    ctx = call(ledger(rows))

    assert len(ctx["open"]) == ps.MAX_DECISIONS
    assert ctx["open_add_tickers"] == ["ADD"]


def test_rationale_is_trimmed(ledger, call):
    ctx = call(ledger([decision(rationale="很长的理由 " * 200)]))
    assert len(ctx["open"][0]["rationale"]) <= 181


# --- wiring: the context has to reach the two preflights, offline ------------

def _stub_preflight(module, monkeypatch, tmp_path):
    """Replace every network/subprocess seam so main() runs on synthetic data.

    `subprocess.run` is stubbed because the intraday path shells out to
    compute_t0_setups.py, which writes `assets/data/t0_setups.json` for real — an
    unstubbed test run left two generated files dirty in the working tree.
    """
    monkeypatch.setattr(module, "TMP", tmp_path)
    monkeypatch.setattr(
        module.subprocess, "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    monkeypatch.setattr(module, "run_analyze", lambda market: (0, "🇭🇰 港股盯盘 | data", ""))
    monkeypatch.setattr(module, "collect_peers", lambda market: {})
    monkeypatch.setattr(module.research_surface, "movers_thesis_context", lambda *a, **k: {})
    monkeypatch.setattr(module.mover_news, "probe", lambda *a, **k: {})
    if hasattr(module, "known_catalysts"):
        monkeypatch.setattr(module.known_catalysts, "for_movers", lambda *a, **k: {})
    monkeypatch.setattr(
        module.plan_surface, "open_decisions_context",
        lambda **kwargs: {"plan_date": TODAY, "open": [{"ticker": "07226"}],
                          "carried_over": 0, "_leg": kwargs.get("leg")},
    )


@pytest.fixture(scope="module")
def report_preflight():
    for path in (DATA_SCRIPTS, HARNESS):
        if path not in sys.path:
            sys.path.insert(0, path)
    return pytest.importorskip("report_preflight")


@pytest.fixture(scope="module")
def intraday_preflight():
    for path in (DATA_SCRIPTS, HARNESS):
        if path not in sys.path:
            sys.path.insert(0, path)
    return pytest.importorskip("intraday_preflight")


def test_report_preflight_publishes_plan_context(report_preflight, monkeypatch, tmp_path):
    module = report_preflight
    _stub_preflight(module, monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_market_closed_reason", lambda *a: None)
    monkeypatch.setattr(module.workflow_outcomes, "record_stage", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["report_preflight.py", "--market", "hk", "--phase", "open"])

    assert module._collect() == 0
    written = json.loads(next(tmp_path.glob("report-context-hk-open-*.json")).read_text())
    assert written["plan_context"]["open"][0]["ticker"] == "07226"
    # HK phase must not be handed the US leg's swaps.
    assert written["plan_context"]["_leg"] == "HK"


def test_intraday_preflight_publishes_plan_context(intraday_preflight, monkeypatch, tmp_path):
    module = intraday_preflight
    _stub_preflight(module, monkeypatch, tmp_path)
    monkeypatch.setattr(module.trading_calendar, "closed_reason", lambda market: None)
    monkeypatch.setattr(module.cron_heartbeat, "record",
                        lambda *a, **k: {"job": "盘中盯盘", "slot": "slot"})
    monkeypatch.setattr(module, "collect_peers", lambda market: {})
    monkeypatch.setattr(sys, "argv", ["intraday_preflight.py", "--market", "us"])

    assert module._collect() == 0
    written = json.loads((tmp_path / "intraday-context-us-latest.json").read_text())
    assert written["plan_context"]["open"][0]["ticker"] == "07226"
    assert written["plan_context"]["_leg"] == "US"


# --- wiring: the prose templates have to reference it ------------------------

@pytest.mark.parametrize("skill", ["hk-stock-analysis", "us-stock-analysis"])
def test_skill_instructs_the_turn_to_reconcile(skill):
    # A bare `"plan_context" in text` check passes on a passing mention in a
    # changelog line. What has to exist is the instruction: the key and the ban
    # on contradicting a risk_rule decision.
    text = (WS / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    assert "../_shared/report-prose-rules.md" in text
    for name in ("report-prose-rules.md", "intraday-mode7.md"):
        rules = (WS / "skills/_shared" / name).read_text()
        assert "plan_context" in rules and "risk_rule" in rules


# ── the card prints the orders (#2840) ────────────────────────────────────
# The skill used to tell the model to copy `open[].shares` into its prose,
# because no block on the card carried the size. A value the model can copy
# the harness can print.


def test_order_lines_print_the_ledger_size_and_condition(ps):
    context = {"plan_date": TODAY, "open": [
        ps._entry(decision()),
        ps._entry(decision(ticker="00100", action="trim_on_rebound", plan_date="2026-07-24",
                           condition={"type": "price_above", "price": 365.0},
                           size={"shares": 200, "pct": 50.0})),
        ps._entry(decision(ticker="02208", action="hold_and_watch", driven_by="technical",
                           condition={"type": "price_below", "price": 8.52},
                           size={"shares": None, "pct": None})),
    ]}
    assert ps.order_lines(context) == [
        "07226 清仓 1000股｜开盘｜风控纪律",
        "00100 反弹减仓 200股｜≥365｜风控纪律｜2026-07-24 挂起",
    ]


def test_a_stance_without_shares_is_not_printed_as_a_pending_trade(ps):
    watch = ps._entry(decision(action="hold_and_watch", size={"shares": 0, "pct": None}))
    assert ps.order_lines({"plan_date": TODAY, "open": [watch]}) == []
    assert ps.order_lines({}) == []
    assert ps.order_lines({"error": "ValueError: bad ledger"}) == []
    assert ps.append_order_block("🇭🇰 港股开盘", {"open": [watch]}) == "🇭🇰 港股开盘"


def test_order_lines_say_how_many_were_left_out(ps):
    rows = [ps._entry(decision(ticker=f"0000{i}")) for i in range(ps.MAX_ORDER_LINES + 2)]
    lines = ps.order_lines({"plan_date": TODAY, "open": rows})
    assert len(lines) == ps.MAX_ORDER_LINES + 1
    assert lines[-1] == "另有 2 条未列出"


def test_report_block_carries_the_orders_under_the_analyzer_block(
        ps, monkeypatch, tmp_path, isolated_workflow_ledger):
    from clawock.harness import report_preflight as module
    plan = {"plan_date": TODAY, "open": [ps._entry(decision())], "carried_over": 0}
    monkeypatch.setattr(module, "TMP", tmp_path)
    monkeypatch.setattr(module, "run_analyze", lambda market: (0, "🇭🇰 港股开盘 | data", ""))
    monkeypatch.setattr(module, "collect_peers", lambda market: {})
    monkeypatch.setattr(module.research_surface, "movers_thesis_context", lambda *a, **k: {})
    monkeypatch.setattr(module.mover_news, "probe", lambda *a, **k: {})
    monkeypatch.setattr(module.live_sources, "collect", lambda *a, **k: {
        "as_of": None, "sources": {}, "summary": {}, "degraded": []})
    monkeypatch.setattr(module.plan_surface, "open_decisions_context", lambda **kwargs: plan)
    monkeypatch.setattr(module, "_market_closed_reason", lambda *a: None)
    monkeypatch.setattr(sys, "argv", ["report_preflight.py", "--market", "hk", "--phase", "open"])

    assert module._collect() == 0
    written = json.loads(next(tmp_path.glob("report-context-hk-open-*.json")).read_text())
    block = written["raw_wechat_block"].splitlines()
    assert block[0] == "🇭🇰 港股开盘 | data"
    assert block[-3:] == ["", ps.ORDER_BLOCK_HEADER, "  ◆ 07226 清仓 1000股｜开盘｜风控纪律"]


def test_intraday_status_block_carries_the_orders(ps):
    from clawock.harness import intraday_preflight
    context = {"plan_date": TODAY, "open": [ps._entry(decision())]}
    assert intraday_preflight.open_order_lines(context) == [
        "未成交计划：07226 清仓 1000股｜开盘｜风控纪律"]
    card = intraday_preflight.mark_card_changes(
        "🇭🇰 港股盯盘\n| 07226 | 4.1 |", fresh_tickers=set(), unrefreshed=[],
        seen_signals=set(),
        status_lines=intraday_preflight.open_order_lines(context)).splitlines()
    assert card[-2:] == [intraday_preflight.STATUS_HEADER,
                         "未成交计划：07226 清仓 1000股｜开盘｜风控纪律"]


def test_intraday_status_block_omits_a_cut_the_holding_strategy_forbids(ps):
    """SPCH runs `infinite_ammo_dca` (`forbid_reduce_advice`): the intraday
    postflight refuses a model sentence telling kcn to cut it, so the harness
    must not print the plan's cut on the same card. Other orders still print.
    """
    from clawock.harness import intraday_preflight
    context = {"plan_date": TODAY, "open": [
        ps._entry(decision(ticker="SPCH", leg="US", size={"shares": 300})),
        ps._entry(decision(ticker="SPCH", leg="US", action="add_only_on_trigger",
                           size={"shares": 10})),
        ps._entry(decision()),
    ]}
    policies = {"SPCH": {"strategy": "infinite_ammo_dca", "forbid_reduce_advice": True}}
    lines = intraday_preflight.open_order_lines(context, policies)
    assert [line.split("｜")[0] for line in lines] == [
        "未成交计划：SPCH 触发加仓 10股", "未成交计划：07226 清仓 1000股"]
    assert len(intraday_preflight.open_order_lines(context)) == 3


@pytest.mark.parametrize("skill", ["hk-stock-analysis", "us-stock-analysis"])
def test_skill_does_not_ask_the_model_to_restate_a_printed_size(skill):
    """On 2026-07-27 the same ticker carried two share counts on the same day
    (07226: 6200 held, 1000 swapped). Both are printed by the harness now, so
    the prose restates neither and no exception to that rule exists."""
    text = (WS / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    assert "../_shared/report-prose-rules.md" in text
    rules = (WS / "skills/_shared/report-prose-rules.md").read_text()
    assert "股数和触发位" in rules and "不在散文重复报" in rules
    assert "📋 未成交计划" in rules


# ── the condition's own price (2026-09-07) ────────────────────────────────
# The 08:00 plan hung `00100 trim_on_rebound price_above 365`. The projection
# carried the TYPE and the (empty) description and dropped `condition.price`,
# so every downstream slot saw "price_above" with no price. 00100 traded to 393
# that morning — 7.7% through the line — and all eight intraday slots could only
# report a generic 异动. It closed at 350.8 and the trim never happened, for the
# second session running.


def priced(**over):
    row = decision(
        ticker="00100", action="trim_on_rebound",
        condition={"type": "price_above", "description": "", "price": 365.0},
        size={"shares": 20, "pct": 16.7},
    )
    for key, value in over.items():
        row[key] = value
    return row


def test_the_conditions_price_reaches_the_context(ledger, call):
    ctx = call(ledger([priced()]))
    assert ctx["open"][0]["condition"] == "price_above"
    assert ctx["open"][0]["condition_price"] == 365.0


def test_a_condition_without_a_price_says_none_not_zero(ledger, call):
    ctx = call(ledger([decision()]))
    assert ctx["open"][0]["condition_price"] is None


def test_a_met_condition_is_reported_with_how_far_through(ps, ledger, call):
    ctx = call(ledger([priced()]))
    rows = ps.triggered_conditions(ctx, {"00100": 393.0})
    assert len(rows) == 1
    assert rows[0]["ticker"] == "00100"
    assert rows[0]["condition_price"] == 365.0
    assert rows[0]["last"] == 393.0
    assert rows[0]["through_pct"] == 7.67
    assert rows[0]["execution_status"] == "unknown"


def test_an_unmet_condition_is_silent(ps, ledger, call):
    ctx = call(ledger([priced()]))
    assert ps.triggered_conditions(ctx, {"00100": 350.8}) == []


def test_price_below_compares_the_other_way(ps, ledger, call):
    ctx = call(ledger([priced(
        condition={"type": "price_below", "description": "", "price": 4.0})]))
    assert ps.triggered_conditions(ctx, {"00100": 3.9})
    assert ps.triggered_conditions(ctx, {"00100": 4.1}) == []


def test_the_boundary_counts_as_met(ps, ledger, call):
    """`price_above 365` is the price the plan named; 365.0 IS the trigger."""
    ctx = call(ledger([priced()]))
    assert ps.triggered_conditions(ctx, {"00100": 365.0})


def test_a_missing_quote_is_not_the_same_as_not_met(ps, ledger, call):
    """"I could not check" must not render as "the condition is not met" —
    that conflation is the 2026-09-07 defect one layer down."""
    ctx = call(ledger([priced()]))
    assert ps.triggered_conditions(ctx, {}) == []
    assert ps.triggered_conditions(ctx, {"00100": None}) == []


def test_a_condition_with_no_price_is_never_triggered(ps, ledger, call):
    ctx = call(ledger([decision()]))          # condition type "open", no price
    assert ps.triggered_conditions(ctx, {"07226": 3.12}) == []


def test_an_index_condition_is_left_alone(ps, ledger, call):
    """`index_breakdown` prices an INDEX. A holding's last is not an answer to
    it, and guessing would be worse than staying quiet."""
    ctx = call(ledger([priced(
        condition={"type": "index_breakdown", "description": "", "price": 4400})]))
    assert ps.triggered_conditions(ctx, {"00100": 5000.0}) == []


def test_a_restated_order_is_one_line_that_dates_itself(ps, ledger, call):
    """The 08:00 brief re-hangs an unfilled order under a fresh decision_id, so
    on 2026-09-07 the same 00100 trim at ≥365 was open twice: today's and the
    9/4 one it had already failed to execute. One line, and it says since when."""
    ctx = call(ledger([
        priced(decision_id="dec-earlier", plan_date="2026-07-24"),
        priced(decision_id="dec-today", plan_date=TODAY),
    ]))
    rows = ps.triggered_conditions(ctx, {"00100": 393.0})
    assert len(rows) == 1
    assert rows[0]["restated_count"] == 2
    assert rows[0]["open_since"] == "2026-07-24"


def _plan_with_levels(tmp_path, levels):
    memory = tmp_path / 'memory'
    memory.mkdir(parents=True, exist_ok=True)
    (memory / '2026-09-08-plan.json').write_text(
        json.dumps({'date': '2026-09-08', 'decisions': [],
                    'watch_levels': levels}, ensure_ascii=False),
        encoding='utf-8')
    return memory


def test_the_levels_the_morning_set_reach_the_slots_that_watch_the_tape(tmp_path):
    """2026-09-08: the plan named `hstech_breakdown: 4500`, HSTECH traded around
    4460–4530 all day, and not one intraday slot could quote the number.

    `watch_levels` lived in the morning card and the plan file only. This is the
    same shape as #1337 one level down — the context that decides is full of
    risk and state and carries none of the day's own lines.
    """
    from clawock.decision import plans

    levels = plans.watch_levels(
        today='2026-09-08',
        memory_dir=_plan_with_levels(tmp_path, {
            'hstech_breakdown': 4500,
            'book_force_derisk_usd': -3500,
            'cpi_2026-09-11_soft_boost': '若 CPI <= 2.8% 软数据, 加仓窗口开',
        }))

    assert levels['hstech_breakdown'] == 4500
    # Verbatim, including the prose ones: these keys are free text the model
    # writes each morning, so coercing them would be inventing a schema.
    assert levels['cpi_2026-09-11_soft_boost'].startswith('若 CPI')


def test_default_plan_context_date_is_the_hk_desk_date(
        ps, ledger, tmp_path, monkeypatch):
    desk_date = '2026-09-09'
    monkeypatch.setattr(ps._cal, 'hkt_today', lambda: date.fromisoformat(desk_date))
    memory = tmp_path / 'memory'
    memory.mkdir()
    (memory / f'{desk_date}-plan.json').write_text(
        json.dumps({'date': desk_date, 'watch_levels': {'hstech_breakdown': 4500}}),
        encoding='utf-8')
    row = decision(plan_date=desk_date)

    assert ps.watch_levels(memory_dir=memory) == {'hstech_breakdown': 4500}
    context = ps.open_decisions_context(ledger=ledger([row]), memory_dir=memory)
    assert context['plan_date'] == desk_date
    assert context['carried_over'] == 0


def test_a_missing_or_broken_plan_is_no_levels_not_an_exception(tmp_path):
    """Same rule as the rest of this surface: a malformed brief artifact must
    never take down a 30-minute cron."""
    from clawock.decision import plans

    assert plans.watch_levels(today='2026-09-08', memory_dir=tmp_path) == {}

    memory = tmp_path / 'broken'
    memory.mkdir()
    (memory / '2026-09-08-plan.json').write_text('{not json', encoding='utf-8')
    assert plans.watch_levels(today='2026-09-08', memory_dir=memory) == {}

    # A plan with no levels block, and one whose block is the wrong type.
    for payload in ({'date': '2026-09-08'}, {'watch_levels': ['4500']}):
        (memory / '2026-09-08-plan.json').write_text(
            json.dumps(payload), encoding='utf-8')
        assert plans.watch_levels(today='2026-09-08', memory_dir=memory) == {}


def test_the_intraday_context_carries_them():
    """The projection is the point: a reader of the context can name the line."""
    import inspect
    import re

    from clawock.harness import intraday_preflight

    source = inspect.getsource(intraday_preflight)
    # Static, like the data-plane timeout gate next door: the context dict is
    # assembled inline in `main()` behind a live market fetch, so the readable
    # assertion is that the key is wired at all — the two tests above own what
    # it resolves to. Whitespace-tolerant on purpose; alignment is not contract.
    assert re.search(r"'watch_levels'\s*:\s*plan_surface\.watch_levels\(", source), (
        'the intraday context must carry the levels the plan set')


def test_daily_resolution_before_triggers_and_after_execution(ps, ledger, call):
    old = priced(decision_id="old", plan_date="2026-07-24")
    latest = decision(ticker=old['ticker'], action='hold_and_watch', size={'shares': 0},
                      context_generation_id='current', debate={'evidence_ids': ['risk:x']})
    ctx = call(ledger([latest, old]))
    row, = ctx['open']
    assert row['direction'] == 'hold' and row['generation'] == 'current'
    assert row['evidence_ids'] == ['risk:x']
    assert ctx['rulings'] and not ps.order_lines(ctx)
    assert not ps.triggered_conditions(ctx, {old['ticker']: 400})
    closed = call(ledger([old, {**latest, 'execution': {'status': 'followed'}}]))
    assert not closed.get('open') and '已结' in closed['rulings'][0]


def test_ambiguous_legacy_rows_and_new_plan_fail_closed(ps, ledger, call):
    from clawock.decision import ledger as book
    rows = [decision(), decision(decision_id='other', action='watch', size={'shares': 0})]
    ctx = call(ledger(rows))
    assert not ps.order_lines(ctx) and '暂停' in ps.stance_lines(ctx)[0]
    plan = {'date': TODAY, 'decisions': rows}
    assert not any('duplicate daily action' in issue for issue in book.validate_plan(plan, check_book=False))
    issues = book.validate_plan(plan, check_book=False, publication=True)
    assert any('duplicate daily action' in issue for issue in issues)
    with pytest.raises(ValueError, match='duplicate daily action'):
        book.upsert_plan_decisions(plan, ledger=[], write=False)


def test_one_order_across_report_intraday_and_dashboard(ps, tmp_path, monkeypatch):
    from datetime import datetime
    from clawock.decision import intraday_policy
    from clawock.harness import intraday_preflight, chat_card
    from clawock.publish.dashboard import daily_actions
    monkeypatch.setattr(intraday_policy, 'load', lambda *_: {})
    memory = tmp_path / 'memory'
    memory.mkdir()
    path = memory / 'decisions.jsonl'
    path.write_text(json.dumps(priced()))
    plan = ps.open_decisions_context(leg='HK', today=TODAY, memory_dir=memory, ledger=path)
    order, = ps.order_lines(plan)
    rendered = chat_card.render_report('快报', '', '', plan_context=plan)
    assert '- **00100** 反弹减仓 20股 · ≥365 · 风控纪律' in rendered
    assert intraday_preflight.open_order_lines(plan) == ['未成交计划：' + order]
    snapshot, = daily_actions(tmp_path, datetime.fromisoformat(TODAY + 'T10:00:00+08:00'))
    assert snapshot['lines'] == [order] and snapshot['generation'] == plan['daily_generation']
    protected = ps.apply_policies(plan, {'00100': {'forbid_reduce_advice': True}})
    assert not ps.order_lines(protected) and not ps.triggered_conditions(protected, {'00100': 400})
    assert '持仓政策优先' in ps.stance_lines(protected)[0]



def test_delivery_rechecks_the_ledger_after_a_fill(ps, tmp_path, monkeypatch):
    from clawock.decision import intraday_policy
    from clawock.harness.intraday_recommendations import checked_message
    monkeypatch.setattr(intraday_policy, 'load', lambda *_: {})
    memory = tmp_path / 'memory'
    memory.mkdir()
    path = memory / 'decisions.jsonl'
    path.write_text(json.dumps(decision()))
    plan = ps.open_decisions_context(leg='HK', today=TODAY, memory_dir=memory, ledger=path)
    ctx = {'market': 'hk', 'plan_context': plan}
    body, = ps.order_lines(plan)
    assert checked_message(tmp_path, ctx, body) == body
    path.write_text(json.dumps(decision(execution={'status': 'followed'})))
    assert '暂停' in checked_message(tmp_path, ctx, body)
    assert '1000股' not in checked_message(tmp_path, ctx, body)
