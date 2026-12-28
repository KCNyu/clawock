"""Behavioral tests for the in-memory logic in preflight_integrity.

The production ``check`` entry point accepts a path, but the integrity rules
themselves operate on the decoded portfolio dictionary.  ``run_check`` replaces
only that path adapter plus the snapshot/calendar adapters, so every case below
uses synthetic dictionaries and performs no portfolio/snapshot filesystem I/O.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


WS = Path(__file__).resolve().parents[1]
@pytest.fixture(scope="module")
def pi():
    """Import lazily so an unavailable local dependency cannot break collection."""
    return pytest.importorskip("clawock.portfolio.integrity")


@pytest.fixture
def run_check(pi, monkeypatch):
    """Run the real gate against JSON held entirely in memory."""

    # The fixture represents a July statement, independent of CI wall time.
    monkeypatch.setattr(pi, "hkt_today", lambda: pi.date(2026, 7, 17))

    def run(data, *, last_session="2026-07-17", previous_cash=None, bars=None, bar_rows=None, config_path=None):
        if bars is None:
            bars = {(h['ticker'], h.get('prev_close_date')): h.get('prev_close')
                    for p in data.get('portfolios', {}).values() if isinstance(p, dict) for h in p.get('holdings', [])
                    if isinstance(h, dict)}
        payload = json.dumps(data)
        # `summarize_bar_conflicts` is the one collaborator that still reaches
        # the filesystem: with no explicit log it resolves
        # `workspace_root(Path.cwd())/memory/bar-conflicts.jsonl`, so "entirely
        # in memory" was true only while that file happened not to exist. The
        # day one real (benign, rounding-class) disagreement got committed,
        # thirty-four assertions here went red on data none of them are about
        # (2026-09-01). Tests that ARE about bar conflicts stub this themselves —
        # see tests/test_bar_conflict_classification.py.
        monkeypatch.setattr(pi, "summarize_bar_conflicts", lambda *a, **k: {
            "window_days": 30, "total": 0, "by_kind": {}, "by_ticker": {},
            "last_seen_at": None, "log": "bar-conflicts.jsonl",
        })
        # Same reach, same reason: the coverage check reads the desk's real
        # `memory/bars/`, where one refused bar is a finding about the desk.
        monkeypatch.setattr(pi, "summarize_bar_gaps", lambda *a, **k: [])
        monkeypatch.setattr(pi, "summarize_bar_staleness", lambda *a, **k: [])
        monkeypatch.setattr(
            pi,
            "Path",
            lambda _unused: SimpleNamespace(read_text=lambda: payload),
        )
        monkeypatch.setattr(pi, "_bar_row", lambda _ticker, _day: (bar_rows or {}).get((_ticker, _day)))
        monkeypatch.setattr(pi, "_bar_close", lambda _ticker, _day: bars.get((_ticker, _day)))
        monkeypatch.setattr(pi, "_last_session", lambda _market: last_session)
        monkeypatch.setattr(
            pi, "_prev_snapshot_cash", lambda _region, _field: previous_cash
        )
        return pi.check("in-memory-only", config_path=config_path)

    return run


def _holding(
    *,
    ticker="ACME",
    shares=10.0,
    current=100.0,
    cost=90.0,
    previous=98.0,
    today_change_pct=None,
    data_source="synthetic quote 2026-07-17",
    trades=None,
):
    if trades is None:
        trades = [
            {
                "date": "2026-07-01",
                "action": "buy",
                "shares": shares,
                "price": cost,
            }
        ]
    if today_change_pct is None:
        today_change_pct = (current - previous) / previous * 100
    return {
        "ticker": ticker,
        "shares": shares,
        "current_price": current,
        "day_low": min(current, previous) * 0.95,
        "day_high": max(current, previous) * 1.05,
        "current_value": shares * current,
        "cost_basis": cost,
        "pnl_abs": shares * (current - cost),
        "prev_close": previous,
        "prev_close_date": "2026-07-16",
        "day_session_date": "2026-07-17",
        "today_change": shares * (current - previous),
        "today_change_pct": today_change_pct,
        "data_source": data_source,
        "trades": trades,
    }


def _portfolio_data(*, region="us_stocks", holdings=None, cash=100.0):
    holdings = [_holding()] if holdings is None else holdings
    currency = "USD" if region == "us_stocks" else "HKD"
    cash_field = "cash_usd" if region == "us_stocks" else "cash_hkd"
    active = [h for h in holdings if float(h.get("shares", 0) or 0) > 0]
    total_value = sum(float(h.get("current_value", 0) or 0) for h in active)
    total_cost = sum(
        float(h.get("shares", 0) or 0) * float(h.get("cost_basis", 0) or 0)
        for h in active
        if h.get("cost_basis") is not None
    )
    total_pnl = total_value - total_cost
    port = {
        "currency": currency,
        "holdings": holdings,
        "total_current_value": total_value,
        "total_cost": total_cost,
        "total_pnl": total_pnl,
        "total_pnl_percent": total_pnl / total_cost * 100 if total_cost else 0,
        "today_total_change": sum(
            float(h.get("today_change", 0) or 0) for h in active
        ),
        "realized_pnl": 0.0,
        "true_principal": total_cost or None,
        cash_field: cash,
        "cash_reconciled": cash,
        "cash_reconciled_date": "2026-07-01",
        "cash_adjustments": [],
    }
    return {
        "portfolios": {region: port},
        "gold_dca": {"reconciled_date": "2026-07-01", "principal_invested": 100.0, "units_held": 10.0, "nav": 10.0},
    }


def _port(data, region="us_stocks"):
    return data["portfolios"][region]


def _assert_clean(report):
    assert report["findings"] == []
    assert report["ok"] is True
    assert (report["error_count"], report["warn_count"]) == (0, 0)


def _assert_only(report, code, level, message_fragment):
    assert [finding["code"] for finding in report["findings"]] == [code]
    finding = report["findings"][0]
    assert finding["level"] == level
    assert message_fragment in finding["msg"]
    assert report["error_count"] == (level == "ERROR")
    assert report["warn_count"] == (level == "WARN")
    assert report["ok"] is (level != "ERROR")


def _sync_totals(port):
    active = [h for h in port["holdings"] if float(h.get("shares", 0) or 0) > 0]
    port["total_current_value"] = sum(h["current_value"] for h in active)
    port["total_cost"] = sum(h["shares"] * h["cost_basis"] for h in active)
    port["total_pnl"] = port["total_current_value"] - port["total_cost"]
    port["total_pnl_percent"] = (
        port["total_pnl"] / port["total_cost"] * 100 if port["total_cost"] else 0
    )
    port["today_total_change"] = sum(h["today_change"] for h in active)
    port["true_principal"] = port["total_cost"] or None


# Pure helpers -----------------------------------------------------------------


def test_num_and_active_define_numeric_and_positive_share_inputs(pi):
    assert pi._num("1.25") == 1.25
    assert pi._num(None) is None
    assert pi._num("not-a-number") is None
    holdings = [
        {"ticker": "POS", "shares": "1"},
        {"ticker": "ZERO", "shares": 0},
        {"ticker": "NEG", "shares": -1},
        {"ticker": "BAD", "shares": "?"},
        {"ticker": "MISSING"},
    ]
    assert [h["ticker"] for h in pi._active(holdings)] == ["POS"]


def test_closed_holding_rejects_stale_mark_to_market_fields(run_check):
    closed = _holding(ticker="CLOSED", shares=0)
    closed.update(current_value=5000.0, pnl_abs=1000.0, pnl_percent=25.0,
                  today_change=50.0, today_change_pct=1.0)
    report = run_check(_portfolio_data(holdings=[closed]))

    _assert_only(report, "CLOSED_DERIVED", "WARN", "shares=0")


def test_moving_average_cost_is_stable_by_date_and_sells_at_running_average(pi):
    trades = [
        {"date": "2026-07-02", "action": "buy", "shares": 10, "price": 20},
        {"date": "2026-07-01", "action": "buy", "shares": 10, "price": 10},
        {"date": "2026-07-02", "action": "sell", "shares": 5, "price": 99},
    ]
    average, shares = pi._moving_avg_cost(trades)
    assert shares == 15
    assert average == pytest.approx(15.0)
    assert pi._moving_avg_cost(
        [
            {"action": "buy", "shares": 1, "price": 10},
            {"action": "sell", "shares": 1, "price": 20},
        ]
    ) == (None, 0.0)


def test_trade_cashflow_uses_strict_after_date(pi):
    holdings = [
        {
            "trades": [
                {"date": "2026-07-01", "action": "buy", "shares": 9, "price": 9},
                {"date": "2026-07-02", "action": "buy", "shares": 2, "price": 10},
                {"date": "2026-07-03", "action": "sell", "shares": 1, "price": 25},
            ]
        }
    ]
    assert pi._trade_cashflow_after(holdings, "2026-07-01") == (5.0, 2)
    assert pi._trade_cashflow_after([], "2026-07-01") == (0.0, 0)


def test_derive_cash_combines_baseline_trades_adjustments_and_rounds_cents(pi):
    port = {
        "cash_reconciled": "100.005",
        "cash_reconciled_date": "2026-07-01",
        "holdings": [
            {
                "trades": [
                    {"date": "2026-07-01", "action": "buy", "shares": 50, "price": 2},
                    {"date": "2026-07-02", "action": "buy", "shares": 2, "price": 10},
                    {"date": "2026-07-03", "action": "sell", "shares": 1, "price": 25},
                ]
            }
        ],
        "cash_adjustments": [
            {"date": "2026-07-01", "amount": 999},
            {"date": "2026-07-04", "amount": "10"},
            {"date": "2026-07-05", "amount": 0},
        ],
    }
    assert pi.derive_cash(port) == (115.0, 100.005, "2026-07-01", 2)
    assert pi.derive_cash({"cash_reconciled": 100, "holdings": []}) is None
    assert pi.derive_cash({"cash_reconciled_date": "2026-07-01", "holdings": []}) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("quote 2026-7-2 close", "2026-07-02"),
        ("quote 2026/07/02 close", "2026-07-02"),
        ("as of Jul 2, 2026", "2026-07-02"),
        ("as of July 2, 2026", "2026-07-02"),
        ("2026-02-31", None),
        ("undated", None),
        (None, None),
    ],
)
def test_extract_iso_accepts_documented_dates_and_rejects_missing_or_invalid(pi, raw, expected):
    assert pi._extract_iso(raw) == expected


def test_hk_yearless_quote_stamp_resolves_against_market_day(pi, run_check, monkeypatch):
    assert pi._extract_iso('Tencent Dec 31 16:00 HKT', ref=pi.date(2027, 1, 2)) == '2026-12-31'
    assert pi._extract_iso('Tencent Jan 02 13:33 HKT', ref=pi.date(2027, 1, 2)) == '2027-01-02'
    holding = _holding(ticker='00100')
    holding['data_source'] = 'Tencent Sep 25 13:33 HKT'
    monkeypatch.setattr(pi, 'hkt_today', lambda: pi.date(2026, 9, 29))
    report = run_check(_portfolio_data(region='hk_stocks', holdings=[holding]),
                       last_session='2026-09-28')
    assert any(f['code'] == 'STALENESS' and f['ticker'] == '00100'
               for f in report['findings'])


# Clean and edge paths ---------------------------------------------------------


def test_fully_coherent_portfolio_has_no_findings(run_check):
    _assert_clean(run_check(_portfolio_data()))


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"portfolios": {}},
        {
            "portfolios": {
                "us_stocks": {
                    "currency": "USD",
                    "holdings": [],
                    "cash_usd": 500,
                    "cash_reconciled": 500,
                    "cash_reconciled_date": "2026-07-01",
                },
                "hk_stocks": {"currency": "HKD", "holdings": []},
            }
        },
    ],
)
def test_empty_and_all_cash_portfolios_do_not_crash_or_false_positive(run_check, data):
    _assert_clean(run_check(data))


def test_missing_optional_holding_fields_are_skipped_without_false_positive(run_check):
    # Prices and derived leaves are optional; the cost basis is an input no
    # writer can rebuild, so an active row must carry it (#1622).
    data = {
        "portfolios": {
            "us_stocks": {
                "currency": "USD",
                "total_pnl": 0.0,
                "total_cost": 10.0,
                "total_current_value": 10.0,
                "today_total_change": None,
                "holdings": [
                    {
                        "ticker": "SPARSE",
                        "shares": 1,
                        "cost_basis": 10.0,
                        "data_source": "synthetic 2026-07-17",
                    }
                ],
            }
        }
    }
    _assert_only(run_check(data), "QUOTE_MISSING", "WARN", "SPARSE")


def test_a_row_before_its_first_quote_is_named_and_totalled_at_cost(run_check):
    # #2967: the gate summed the unquoted row at 0 like aggregates did, so a
    # leg whose P&L had lost a whole position's cost reconciled clean.
    data = _portfolio_data()
    port = _port(data)
    port["holdings"].append({"ticker": "NEW", "shares": 400, "cost_basis": 110.0})
    port["total_cost"] += 44000.0
    port["true_principal"] = port["total_cost"]
    port["total_pnl"] -= 44000.0
    port["total_pnl_percent"] = port["total_pnl"] / port["total_cost"] * 100
    half = run_check(data)
    assert {f["code"] for f in half["findings"] if f["level"] == "ERROR"} == {"TCV_SUM"}

    port["total_current_value"] += 44000.0
    port["total_pnl"] += 44000.0
    port["total_pnl_percent"] = port["total_pnl"] / port["total_cost"] * 100
    _assert_only(run_check(data), "QUOTE_MISSING", "WARN", "NEW")


# Region and aggregate gates ---------------------------------------------------


def test_fx_tag_accepts_canonical_currency_and_rejects_wrong_currency(run_check):
    good = _portfolio_data()
    _assert_clean(run_check(good))
    bad = copy.deepcopy(good)
    _port(bad)["currency"] = "HKD"
    _assert_only(run_check(bad), "FX_TAG", "ERROR", "currency=HKD 应为 USD")


def test_fx_tag_rejects_missing_required_currency(run_check):
    data = _portfolio_data()
    del _port(data)["currency"]
    _assert_only(run_check(data), "FX_TAG", "ERROR", "应为 USD")


def test_tcv_sum_exact_tolerance_passes_and_just_over_fails(run_check):
    exact = _portfolio_data()
    p = _port(exact)
    p["total_current_value"] += 1.0
    p["total_pnl"] += 1.0
    p["total_pnl_percent"] = p["total_pnl"] / p["total_cost"] * 100
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    p = _port(over)
    p["total_current_value"] += 0.01
    p["total_pnl"] += 0.01
    p["total_pnl_percent"] = p["total_pnl"] / p["total_cost"] * 100
    _assert_only(run_check(over), "TCV_SUM", "ERROR", "Σ活跃持仓 current_value")


def test_cost_total_exact_tolerance_passes_and_just_over_fails(run_check):
    exact = _portfolio_data()
    p = _port(exact)
    p["total_cost"] += 1.0
    p["total_pnl"] = p["total_current_value"] - p["total_cost"]
    p["total_pnl_percent"] = p["total_pnl"] / p["total_cost"] * 100
    p["true_principal"] = p["total_cost"]
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    p = _port(over)
    p["total_cost"] += 0.01
    p["total_pnl"] = p["total_current_value"] - p["total_cost"]
    p["total_pnl_percent"] = p["total_pnl"] / p["total_cost"] * 100
    p["true_principal"] = p["total_cost"]
    _assert_only(run_check(over), "COST_TOTAL", "ERROR", "shares×cost_basis")


def test_pnl_total_exact_tolerance_passes_and_just_over_fails(run_check):
    exact = _portfolio_data()
    p = _port(exact)
    p["total_pnl"] += 1.0
    p["total_pnl_percent"] = p["total_pnl"] / p["total_cost"] * 100
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    p = _port(over)
    p["total_pnl"] += 0.01
    p["total_pnl_percent"] = p["total_pnl"] / p["total_cost"] * 100
    _assert_only(run_check(over), "PNL_TOTAL", "ERROR", "TCV−cost")


def test_pnl_percent_exact_half_point_passes_and_just_over_warns(run_check):
    expected = 100.0 / 900.0 * 100
    exact = _portfolio_data()
    _port(exact)["total_pnl_percent"] = expected + 0.5
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    _port(over)["total_pnl_percent"] = expected + 0.5001
    _assert_only(run_check(over), "PNL_PCT", "WARN", "total_pnl/total_cost")


def test_pnl_percent_is_still_checked_when_total_cost_is_zero(run_check):
    # #1572: the zero-cost guard used to skip PNL_PCT entirely, so a leftover
    # 50% on a book with no cost passed clean. Writers leave 0 or nothing there.
    empty = _portfolio_data(holdings=[])
    assert _port(empty)["total_cost"] == 0
    _assert_clean(run_check(empty))

    missing = copy.deepcopy(empty)
    _port(missing)["total_pnl_percent"] = None
    _assert_clean(run_check(missing))

    leftover = copy.deepcopy(empty)
    _port(leftover)["total_pnl_percent"] = 50.0
    _assert_only(run_check(leftover), "PNL_PCT", "WARN", "total_cost=0")


def test_zero_cost_active_holding_is_an_error(run_check):
    """#1622: a zero cost basis on a live position is a data error, not a 0% return."""
    holding = _holding(cost=0.0)
    holding["pnl_percent"] = 0.0
    data = _portfolio_data(holdings=[holding])

    report = run_check(data)

    findings = [f for f in report["findings"] if f["code"] == "COST_ZERO"]
    assert len(findings) == 1
    assert findings[0]["level"] == "ERROR"
    assert findings[0]["ticker"] == "ACME"
    assert "cost_basis=0" in findings[0]["msg"]
    assert report["ok"] is False


def test_active_holding_without_a_cost_basis_is_an_error(run_check):
    holding = _holding()
    del holding["cost_basis"]
    report = run_check(_portfolio_data(holdings=[holding]))

    findings = [f for f in report["findings"] if f["code"] == "COST_MISSING"]
    assert [f["level"] for f in findings] == ["ERROR"]
    assert report["ok"] is False


@pytest.mark.parametrize("shares", [None, "?"])
def test_a_row_without_a_share_count_is_named_not_skipped(run_check, shares):
    """#1636: missing shares is neither active nor closed; every other gate skips it."""
    orphan = _holding(ticker="ORPHAN", cost=0.0)
    if shares is None:
        del orphan["shares"]
    else:
        orphan["shares"] = shares
    data = _portfolio_data()
    _port(data)["holdings"].append(orphan)

    report = run_check(data)

    findings = [f for f in report["findings"] if f["code"] == "SHARES_MISSING"]
    assert [(f["level"], f["ticker"]) for f in findings] == [("ERROR", "ORPHAN")]


@pytest.mark.parametrize("shares", [-400, -0.5, "400", True])
def test_a_negative_or_non_number_share_count_is_named(run_check, shares):
    """#2173: float() accepts these, so SHARES_MISSING let them through."""
    odd = _holding(ticker="ODD")
    odd["shares"] = shares
    data = _portfolio_data()
    _port(data)["holdings"].append(odd)

    report = run_check(data)

    findings = [f for f in report["findings"] if f["code"].startswith("SHARES_")]
    assert [(f["code"], f["level"], f["ticker"]) for f in findings] == [
        ("SHARES_INVALID", "ERROR", "ODD")]
    assert report["ok"] is False


def test_today_total_exact_tolerance_passes_and_just_over_warns(run_check):
    exact = _portfolio_data()
    _port(exact)["today_total_change"] += 1.0
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    _port(over)["today_total_change"] += 0.01
    _assert_only(run_check(over), "TODAY_TOTAL", "WARN", "Σ活跃持仓 today_change")


def test_realized_sum_exact_tolerance_passes_and_just_over_warns(run_check):
    exact = _portfolio_data()
    _port(exact)["realized_pnl"] = 1.0
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    _port(over)["realized_pnl"] = 1.01
    _assert_only(run_check(over), "REALIZED_SUM", "WARN", "trades 汇总=0.00")


# Per-holding arithmetic and quote gates ---------------------------------------


def test_price_range_exact_half_percent_extension_passes_and_just_outside_warns(run_check):
    exact = _portfolio_data()
    h = _port(exact)["holdings"][0]
    h["day_high"] = h["current_price"] / 1.005
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    _port(over)["holdings"][0]["day_high"] -= 0.0001
    _assert_only(run_check(over), "PRICE_RANGE", "WARN", "越出当日区间")


@pytest.mark.xfail(
    strict=True,
    reason=(
        "genuine bug (high confidence): PRICE_RANGE uses `if cur`, so zero bypasses "
        "the bad-tick gate even when the positive day range proves it impossible"
    ),
)
def test_zero_current_price_is_flagged_as_outside_positive_day_range(run_check):
    h = _holding(current=0.0, previous=98.0)
    h["day_low"] = 95.0
    h["day_high"] = 105.0
    data = _portfolio_data(holdings=[h])
    _assert_only(run_check(data), "PRICE_RANGE", "WARN", "越出当日区间")


def test_value_leg_uses_larger_of_half_unit_and_one_percent_tolerance(run_check):
    exact = _portfolio_data()
    h = _port(exact)["holdings"][0]
    h["current_value"] += 10.0  # 1% of the definitional 1,000 value
    _sync_totals(_port(exact))
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    _port(over)["holdings"][0]["current_value"] += 0.01
    _sync_totals(_port(over))
    _assert_only(run_check(over), "VALUE_LEG", "ERROR", "shares×current_price")


def test_pnl_leg_uses_larger_of_half_unit_and_one_percent_tolerance(run_check):
    exact = _portfolio_data()
    _port(exact)["holdings"][0]["pnl_abs"] += 1.0  # 1% of definitional 100 P&L
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    _port(over)["holdings"][0]["pnl_abs"] += 0.01
    _assert_only(run_check(over), "PNL_LEG", "WARN", "shares×(cur−cost)")


def test_today_leg_exact_half_unit_passes_and_just_over_warns(run_check):
    exact = _portfolio_data()
    h = _port(exact)["holdings"][0]
    h["today_change"] += 0.5  # max(0.5, 2% of definitional 20) == 0.5
    _sync_totals(_port(exact))
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    _port(over)["holdings"][0]["today_change"] += 0.01
    _sync_totals(_port(over))
    _assert_only(run_check(over), "TODAY_LEG", "ERROR", "按批当日盈亏")


def test_today_leg_runs_a_position_opened_this_session_from_its_fill(run_check):
    """Bought this session: the day's P&L starts at the fill (90), not at a
    previous close the position was never held at (80)."""
    def book(today_change):
        h = _holding(current=100, previous=80, trades=[
            {"date": "2026-07-17", "action": "buy", "shares": 10, "price": 90}])
        h["today_change"] = today_change
        data = _portfolio_data(holdings=[h])
        _port(data)["today_total_change"] = today_change
        _port(data)["cash_reconciled_date"] = "2026-07-17"
        return data

    _assert_clean(run_check(book(100.0)))
    _assert_only(run_check(book(200.0)), "TODAY_LEG", "ERROR", "按批当日盈亏")


def test_today_leg_fails_a_row_whose_shares_changed_without_a_recompute(run_check):
    """#2332: 1000 shares added to 6200, `today_change` left on the old count.
    The book stayed on public master for 68 minutes with the gate at exit 0."""
    h = _holding(shares=7200, current=2.584, previous=2.742, cost=2.5, trades=[
        {"date": "2026-07-01", "action": "buy", "shares": 6200, "price": 2.5},
        {"date": "2026-07-17", "action": "buy", "shares": 1000, "price": 2.5}])
    h["today_change"] = round(6200 * (2.584 - 2.742), 2)
    data = _portfolio_data(holdings=[h])
    _port(data)["today_total_change"] = h["today_change"]
    report = run_check(data)
    assert ("TODAY_LEG", "ERROR") in {(f["code"], f["level"]) for f in report["findings"]}
    assert report["ok"] is False


def test_cost_basis_exact_half_percent_passes_and_just_over_fails(run_check):
    exact = _portfolio_data()
    h = _port(exact)["holdings"][0]
    h["cost_basis"] = 90.0 / 1.005
    h["pnl_abs"] = h["shares"] * (h["current_price"] - h["cost_basis"])
    _sync_totals(_port(exact))
    _assert_clean(run_check(exact))

    over = _portfolio_data()
    h = _port(over)["holdings"][0]
    h["cost_basis"] = 90.0 / 1.005001
    h["pnl_abs"] = h["shares"] * (h["current_price"] - h["cost_basis"])
    _sync_totals(_port(over))
    _assert_only(run_check(over), "COST_BASIS", "ERROR", "trades 移动加权")


def test_cost_basis_skips_incomplete_trade_ledger_but_share_ledger_reports_it(run_check):
    """COST_BASIS must stay silent on a half ledger — its moving average cannot
    be verified against a list that is missing the opening buy, and raising an
    ERROR there would fail the book for something it cannot know.

    SHARE_LEDGER is the other half of that trade-off (#456): the same input is
    exactly what it exists to report, so silence here is now proven to be
    COST_BASIS declining to judge, not the incompleteness going unseen.
    """
    data = _portfolio_data()
    h = _port(data)["holdings"][0]
    h["trades"] = [
        {"date": "2026-07-01", "action": "buy", "shares": 2, "price": 1}
    ]
    _assert_only(run_check(data), "SHARE_LEDGER", "WARN", "无法当股数账本重放")


# Cross-field, freshness, principal, and cash gates ----------------------------


def test_leverage_direction_ignores_exact_noise_floor_and_warns_just_over(run_check):
    exact_holdings = [
        _holding(ticker="07226", current=101.0, previous=100.0, today_change_pct=1.0),
        _holding(ticker="03033", current=99.95, previous=100.0, today_change_pct=-0.05),
    ]
    exact = _portfolio_data(region="hk_stocks", holdings=exact_holdings)
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    # Move the quote, not position P&L; recompute its accounting derivatives.
    over = _portfolio_data(region="hk_stocks", holdings=[exact_holdings[0],
        _holding(ticker="03033", current=99.9499, previous=100.0)])
    _assert_only(run_check(over), "LEV_DIRECTION", "WARN", "方向矛盾")


def test_us_asof_accepts_one_session_and_rejects_mixed_sessions(run_check):
    same = _portfolio_data(
        holdings=[_holding(ticker="A"), _holding(ticker="B", shares=5)]
    )
    _assert_clean(run_check(same))

    mixed = copy.deepcopy(same)
    _port(mixed)["holdings"][1]["day_session_date"] = "2026-07-16"
    _port(mixed)["today_total_change"] = _port(mixed)["holdings"][0]["today_change"]
    # Isolate US_ASOF from per-name STALENESS: this test is about mixed vintages.
    report = run_check(mixed, last_session=None)
    _assert_only(report, "US_ASOF", "ERROR", "横跨多个 session 日期")


def test_staleness_accepts_last_session_and_warns_one_session_behind(run_check):
    fresh = _portfolio_data()
    _assert_clean(run_check(fresh, last_session="2026-07-17"))

    stale = copy.deepcopy(fresh)
    _port(stale)["holdings"][0]["data_source"] = "synthetic quote 2026-07-16"
    _assert_only(
        run_check(stale, last_session="2026-07-17"),
        "STALENESS",
        "WARN",
        "早于上一交易日 2026-07-17",
    )


def test_missing_leg_total_pnl_is_an_error_not_a_zero(run_check):
    # #2267
    data = _portfolio_data(region="hk_stocks", holdings=[_holding(ticker="00100")])
    del data["portfolios"]["hk_stocks"]["total_pnl"]
    report = run_check(data)
    assert not report["ok"]
    assert any(f["code"] == "PNL_TOTAL" and "缺失" in f["msg"] for f in report["findings"])


def test_a_non_object_ledger_row_is_named_and_the_gate_still_completes(run_check, pi):
    # #2273: one bare string in trades[] / cash_adjustments[] used to raise.
    row = _holding(ticker="ACME")
    row["trades"].append("sold 5 on 2026-07-10")
    data = _portfolio_data(holdings=[row])
    _port(data)["cash_adjustments"].append("+5000 on 2026-07-10")
    report = run_check(data)
    named = [f["msg"] for f in report["findings"] if f["code"] == "LEDGER_ROW_INVALID"]
    assert len(named) == 2 and not report["ok"]
    assert any("trades[1]" in m for m in named)
    assert any("cash_adjustments[0]" in m for m in named)
    assert {f["code"] for f in report["findings"]} == {"LEDGER_ROW_INVALID"}

    from clawock.portfolio import math as pmath
    assert pmath.moving_average_cost(row["trades"] + ["junk"]) == pmath.moving_average_cost(
        [t for t in row["trades"] if isinstance(t, dict)])
    assert pmath.derive_cash({**_port(data), "cash_adjustments": ["junk"]}) is not None


def test_prev_close_stamped_with_the_wrong_session_is_reported(run_check):
    # #2270: on an HK holiday the prior close was dated to the quote's own session.
    row = _holding(ticker="00100", current=250.2, previous=241.4)
    data = _portfolio_data(region="hk_stocks", holdings=[row])
    wrong = run_check(data, bars={("00100", "2026-07-16"): 250.2})
    assert [f["ticker"] for f in wrong["findings"]
            if f["code"] == "PREV_CLOSE_SESSION"] == ["00100"]
    assert wrong["ok"]
    right = run_check(data, bars={("00100", "2026-07-16"): 241.4})
    assert not any(f["code"] == "PREV_CLOSE_SESSION" for f in right["findings"])
    unknown = run_check(data, bars={})
    assert unknown["prev_close_coverage"]["checked"] == 0
    assert unknown["prev_close_coverage"]["missing"][0]["ticker"] == "00100"
    assert not any(f["code"] == "PREV_CLOSE_SESSION" for f in unknown["findings"])


def test_stale_price_gate_fires_only_when_prev_close_date_is_prior_session(run_check):
    # current == prev_close: with the FIXED HK stamp (prev_close_date is the prior
    # session, strictly before day_session_date) integrity's STALE_PRICE gate must
    # fire. This is the gate that the old "stamp today" behaviour silently disabled.
    fixed = _holding(ticker="00100", current=312.2, previous=312.2)
    fixed["prev_close_date"] = "2026-07-16"
    fixed["day_session_date"] = "2026-07-17"
    report_fixed = run_check(_portfolio_data(region="hk_stocks", holdings=[fixed]))
    assert any(f["code"] == "STALE_PRICE" for f in report_fixed["findings"])

    # Legacy (broken) stamp: prev_close_date == day_session_date ("today"). The
    # gate must NOT fire for exactly this row — reproducing the disabled-gate bug.
    broken = _holding(ticker="00100", current=312.2, previous=312.2)
    broken["prev_close_date"] = "2026-07-17"
    broken["day_session_date"] = "2026-07-17"
    report_broken = run_check(_portfolio_data(region="hk_stocks", holdings=[broken]))
    assert not any(f["code"] == "STALE_PRICE" for f in report_broken["findings"])


def test_stale_price_skips_genuine_flat_close_corroborated_by_canonical_bar(run_check):
    row = _holding(ticker="SPCH", current=9.29, previous=9.29, cost=11.75)
    row["prev_close_date"] = "2026-07-16"
    row["day_session_date"] = "2026-07-17"
    row["day_high"] = 9.54
    row["day_low"] = 9.27
    row["day_open"] = 9.48
    data = _portfolio_data(region="us_stocks", holdings=[row])

    # Independent canonical bar with real intraday range and matching close clears the false positive.
    corroborated = run_check(
        data,
        bar_rows={("SPCH", "2026-07-17"): {"open": 9.47, "high": 9.54, "low": 9.27, "close": 9.29}},
    )
    assert not any(f["code"] == "STALE_PRICE" for f in corroborated["findings"])

    # Flat/halted canonical bar (high == low) or mismatched bar close still warns.
    flat_bar = run_check(
        data,
        bar_rows={("SPCH", "2026-07-17"): {"open": 9.29, "high": 9.29, "low": 9.29, "close": 9.29}},
    )
    assert any(f["code"] == "STALE_PRICE" for f in flat_bar["findings"])

    mismatched_bar = run_check(
        data,
        bar_rows={("SPCH", "2026-07-17"): {"open": 9.47, "high": 9.54, "low": 9.27, "close": 9.40}},
    )
    assert any(f["code"] == "STALE_PRICE" for f in mismatched_bar["findings"])


@pytest.mark.parametrize("source", [None, "synthetic quote 2026-07-17"])
def test_staleness_checks_quote_session_independently_of_fetch_stamp(run_check, source):
    data = _portfolio_data()
    row = _port(data)["holdings"][0]
    row["day_session_date"] = "2026-07-16"
    row["prev_close_date"] = "2026-07-15"
    row["data_source"] = source
    report = run_check(data, last_session="2026-07-17")
    stale = [f for f in report["findings"] if f["code"] == "STALENESS"]
    assert len(stale) == 1 and "报价场次 2026-07-16" in stale[0]["msg"]


@pytest.mark.parametrize("action", [None, "Buy", "transfer"])
def test_unknown_trade_cannot_pass_integrity_or_cash_derivation(run_check, action):
    from clawock.portfolio.math import CashInputError, trade_cashflow_after

    row = _holding()
    trade = {"date": "2026-07-16", "shares": 2, "price": 100}
    if action is not None:
        trade["action"] = action
    row["trades"].append(trade)
    report = run_check(_portfolio_data(holdings=[row]))
    assert not report["ok"]
    finding, = [f for f in report["findings"] if f["code"] == "TRADE_ACTION_INVALID"]
    assert finding["ticker"] == "ACME" and finding["level"] == "ERROR"
    with pytest.raises(CashInputError, match=r"ACME trades\[1\].action"):
        trade_cashflow_after([row], "2026-07-15")


def test_true_principal_allows_exact_one_unit_headroom_and_warns_just_over(run_check):
    exact = _portfolio_data()
    _port(exact)["true_principal"] = 899.0  # net principal 900 == tp + 1
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    _port(over)["true_principal"] = 898.99
    _assert_only(run_check(over), "TRUE_PRINCIPAL", "WARN", "峰值净投入常量疑过期")


def test_cash_sanity_flags_nonnumeric_and_negative_cash(run_check):
    nonnumeric = _portfolio_data()
    p = _port(nonnumeric)
    p["cash_usd"] = "broken"
    del p["cash_reconciled"]
    _assert_only(run_check(nonnumeric), "CASH_SANITY", "WARN", "非数值")

    negative = _portfolio_data(cash=-1.0)
    _assert_only(run_check(negative), "CASH_SANITY", "WARN", "为负")


def test_cash_sanity_ratio_boundaries_are_inclusive(run_check):
    below_upper = _portfolio_data(cash=99.99)
    _port(below_upper)["cash_reconciled"] = 99.99
    _assert_clean(run_check(below_upper, previous_cash=(20.0, "2026-07-01")))

    exact_upper = _portfolio_data(cash=100.0)
    _assert_only(
        run_check(exact_upper, previous_cash=(20.0, "2026-07-01")),
        "CASH_SANITY",
        "WARN",
        "跳变 5.0×",
    )

    above_lower = _portfolio_data(cash=20.01)
    _port(above_lower)["cash_reconciled"] = 20.01
    _assert_clean(run_check(above_lower, previous_cash=(100.0, "2026-07-01")))

    exact_lower = _portfolio_data(cash=20.0)
    _assert_only(
        run_check(exact_lower, previous_cash=(100.0, "2026-07-01")),
        "CASH_SANITY",
        "WARN",
        "跳变 0.2×",
    )


def test_logged_cash_adjustment_is_removed_before_ratio_gate(run_check):
    data = _portfolio_data(cash=600.0)
    p = _port(data)
    p["cash_reconciled"] = 100.0
    p["cash_adjustments"] = [{"date": "2026-07-02", "amount": 500.0}]
    _assert_clean(run_check(data, previous_cash=(100.0, "2026-07-01")))


@pytest.mark.parametrize("row", [
    {"date": None, "amount": 9000},
    {"date": None, "amount": None},
    {"date": 20260929, "amount": 9000},  # #2179: a number compared against an ISO string
])
def test_null_dated_cash_adjustment_does_not_take_the_other_gates_down(run_check, row):
    # #2171: a null date used to raise TypeError out of check(), which the
    # dashboard read as "no integrity finding" — the fat-finger went unreported.
    data = _portfolio_data(cash=1000.0)
    _port(data)["cash_reconciled"] = 100.0
    _port(data)["cash_adjustments"] = [row]
    _assert_only(
        run_check(data, previous_cash=(1000.0, "2026-07-01")),
        "CASH_INPUT_INVALID",
        "ERROR",
        "cash_adjustments[0].date",
    )


@pytest.mark.parametrize("field", [
    "cost_basis", "current_price", "day_low", "day_high", "today_change_pct"])
@pytest.mark.parametrize("quoted", [str, lambda value: True])
def test_a_quoted_numeric_leaf_is_named_before_the_dashboard_rounds_it(run_check, field, quoted):
    # #2178: #2173 typed `shares` only. `_num()` reads "508.47" as a number, so
    # every gate passed while `trim_holding` raised TypeError on the raw value.
    data = _portfolio_data()
    holding = _port(data)["holdings"][0]
    holding[field] = quoted(holding[field])
    report = run_check(data)
    invalid = [f for f in report["findings"] if f["code"] == "NUMERIC_INVALID"]
    assert [f["ticker"] for f in invalid] == ["ACME"]
    assert field in invalid[0]["msg"] and invalid[0]["level"] == "ERROR"
    assert report["ok"] is False


@pytest.mark.parametrize("where", ["holding", "aggregate"])
def test_non_finite_money_is_named_and_blocks_publication(run_check, where):
    # #3491: json.loads accepts NaN/Infinity, float() sees a number, and every
    # money comparison against NaN is false. The gate must name the field
    # before safe_write_json turns it into a missing value.
    data = _portfolio_data()
    if where == "holding":
        _port(data)["holdings"][0]["current_price"] = float("nan")
        expected = "portfolios.us_stocks.holdings[0].current_price"
    else:
        _port(data)["total_current_value"] = float("inf")
        expected = "portfolios.us_stocks.total_current_value"
    report = run_check(data)
    invalid = [f for f in report["findings"] if f["code"] == "NUMERIC_INVALID"]
    assert report["ok"] is False
    assert any(expected in f["msg"] and "不是有限数" in f["msg"] for f in invalid), invalid


@pytest.mark.parametrize("date", [None, 20260701])
def test_undated_trade_does_not_take_the_gate_down(run_check, date):
    # #2179: trades[] is hand-entered like cash_adjustments; a null or numeric
    # date used to raise out of the moving-average replay, so the whole report
    # was never written and the previous green one stayed published.
    data = _portfolio_data(holdings=[_holding(trades=[
        {"date": date, "action": "buy", "shares": 10.0, "price": 90.0}])])
    _assert_only(run_check(data), "CASH_INPUT_INVALID", "ERROR", "trades[0].date")


def test_cash_reconstruction_exact_tolerance_passes_and_just_over_fails(run_check):
    exact = _portfolio_data(cash=101.0)  # derived baseline remains 100; difference == 1
    _port(exact)["cash_reconciled"] = 100.0
    _assert_clean(run_check(exact))

    over = copy.deepcopy(exact)
    _port(over)["cash_usd"] = 101.01
    _assert_only(run_check(over), "CASH_RECON", "ERROR", "≠ 派生值 100.00")


def test_cash_reconstruction_without_baseline_is_intentionally_skipped(run_check):
    data = _portfolio_data(cash=999.0)
    p = _port(data)
    del p["cash_reconciled"]
    del p["cash_reconciled_date"]
    _assert_clean(run_check(data))


# Gold reconciliation ----------------------------------------------------------


def test_gold_reconciliation_ratio_boundaries_pass_and_just_outside_warns(run_check):
    exact_low = {"gold_dca": {"reconciled_date": "2026-07-01", "principal_invested": 3.0, "units_held": 1.0, "nav": 10.0}}
    _assert_clean(run_check(exact_low))
    exact_high = {"gold_dca": {"reconciled_date": "2026-07-01", "principal_invested": 30.0, "units_held": 1.0, "nav": 10.0}}
    _assert_clean(run_check(exact_high))

    over = {"gold_dca": {"reconciled_date": "2026-07-01", "principal_invested": 30.001, "units_held": 1.0, "nav": 10.0}}
    _assert_only(run_check(over), "GOLD_RECON", "WARN", "偏离 3.00×")


def test_gold_reconciliation_rejects_nonpositive_reconciled_values(run_check):
    bad = {"gold_dca": {"reconciled_date": "2026-07-01", "principal_invested": 0.0, "units_held": 1.0, "nav": 10.0}}
    _assert_only(run_check(bad), "GOLD_RECON", "WARN", "principal_invested/units_held 非正")


def test_missing_optional_gold_fields_are_skipped(run_check):
    _assert_clean(run_check({"gold_dca": {"nav": 10.0}}))


@pytest.mark.parametrize("field", ["shares", "price", "realized_pnl"])
def test_a_quoted_fill_number_is_named_before_the_traces_and_realized_use_it(run_check, field):
    # #2186: #2178 typed the holding leaves only. A quoted fill price passed
    # every gate while the dashboard traces and `clawock realized` crashed.
    trade = {"date": "2026-07-01", "action": "sell", "shares": 10, "price": 110.0,
             "realized_pnl": 100.0}
    trade[field] = str(trade[field])
    data = _portfolio_data(holdings=[_holding(trades=[trade])])
    report = run_check(data)
    invalid = [f for f in report["findings"] if f["code"] == "TRADE_NUMERIC_INVALID"]
    assert [f["ticker"] for f in invalid] == ["ACME"]
    assert field in invalid[0]["msg"] and "2026-07-01" in invalid[0]["msg"]
    assert invalid[0]["level"] == "ERROR" and report["ok"] is False


def test_hk_mixed_sessions_block_publication(run_check):
    book = _portfolio_data(region="hk_stocks", holdings=[_holding(ticker="A"), _holding(ticker="B")])
    rows = _port(book, "hk_stocks")["holdings"]
    rows[0]["day_session_date"] = "2026-07-17"
    rows[1]["day_session_date"] = "2026-07-16"
    report = run_check(book, last_session=None)
    assert not report["ok"]
    assert any(f["code"] == "HK_ASOF" and f["level"] == "ERROR" for f in report["findings"])


def test_unknown_invalid_book_is_not_silently_ignored(run_check):
    report = run_check({"portfolios": {"ignored_region": None}})
    assert not report["ok"]
    assert all(f["code"] == "BOOK_GATE_CONFIG" for f in report["findings"])


@pytest.mark.parametrize("region,new_name", [("us_stocks", "america"), ("hk_stocks", "hong_kong")])
def test_renaming_keeps_all_market_money_and_direction_gates(run_check, tmp_path, region, new_name):
    rows = [_holding(ticker="07226", current=102, previous=100, today_change_pct=2),
            _holding(ticker="03033", current=98, previous=100, today_change_pct=-2)]
    rows[0]['day_session_date'] = '2026-07-16'
    rows[1]['day_session_date'] = '2026-07-17'
    data = _portfolio_data(region=region, holdings=rows)
    port = data['portfolios'][region]
    port['currency'] = 'WRONG'
    port['cash_usd' if region == 'us_stocks' else 'cash_hkd'] += 500
    baseline = run_check(data, last_session='2026-07-20')
    config = json.loads((WS / 'config/portfolio-derivations.json').read_text())
    config['risk_books']['us' if region == 'us_stocks' else 'hk']['portfolio_key'] = new_name
    config['cash_field_by_book'][new_name] = config['cash_field_by_book'].pop(region)
    cfg = tmp_path / 'derivations.json'
    cfg.write_text(json.dumps(config))
    data['portfolios'][new_name] = data['portfolios'].pop(region)
    renamed = run_check(data, last_session='2026-07-20', config_path=cfg)
    codes = {f['code'] for f in renamed['findings']}
    assert {'CASH_RECON', 'FX_TAG', 'STALENESS', 'LEV_DIRECTION',
            'US_ASOF' if region == 'us_stocks' else 'HK_ASOF'} <= codes
    assert codes == {f['code'] for f in baseline['findings']}
    assert renamed['error_count'] == baseline['error_count']


def test_leverage_direction_uses_quotes_not_new_lot_pnl(run_check):
    holdings = [
        _holding(ticker='07226', current=102, previous=100, today_change_pct=-8),
        _holding(ticker='03033', current=101, previous=100, today_change_pct=1),
    ]
    report = run_check(_portfolio_data(region='hk_stocks', holdings=holdings))
    assert not any(i['code'] == 'LEV_DIRECTION' for i in report['findings'])
    holdings[0] = _holding(ticker='07226', current=98, previous=100, today_change_pct=8)
    report = run_check(_portfolio_data(region='hk_stocks', holdings=holdings))
    assert any(i['code'] == 'LEV_DIRECTION' for i in report['findings'])
    holdings[0]['quote_incomplete'] = True
    report = run_check(_portfolio_data(region='hk_stocks', holdings=holdings))
    assert not any(i['code'] == 'LEV_DIRECTION' for i in report['findings'])


@pytest.mark.parametrize(('previous', 'warn'), [(9.405, False), (9.40499, True), (9.415, False), (9.41501, True)])
def test_prev_close_tolerance_includes_float_boundary(run_check, previous, warn):
    row = _holding(ticker='SPCH', current=10.72, previous=previous)
    report = run_check(_portfolio_data(holdings=[row]), bars={('SPCH', '2026-07-16'): 9.41})
    assert any(f['code'] == 'PREV_CLOSE_SESSION' for f in report['findings']) == warn


def test_two_source_divergence_is_visible_but_nonblocking(run_check):
    row = _holding(ticker='00100', current=100, previous=99)
    row['quote_divergence'] = {'c_div_pct': 3, 'pc_div_pct': 0}
    report = run_check(_portfolio_data(region='hk_stocks', holdings=[row]))
    findings = [f for f in report['findings'] if f['code'] == 'QUOTE_DIVERGENCE']
    assert len(findings) == 1
    assert findings[0]['level'] == 'WARN' and findings[0]['ticker'] == '00100'


def test_non_string_data_source_is_named_not_a_typeerror(run_check):
    """#3509: a hand-edited numeric `data_source` reached `re.search` and took
    the whole gate down instead of producing SESSION_STAMP_INVALID."""
    data = {
        'last_updated': '2026-11-13',
        'portfolios': {'hk_stocks': {'currency': 'HKD', 'holdings': [{
            'ticker': '02208', 'shares': 100, 'cost_basis': 8.0,
            'current_price': 9.0, 'prev_close': 8.9, 'today_change': 5.0,
            'current_value': 900.0, 'data_source': 20261113,
        }]}},
    }
    report = run_check(data)
    codes = {f['code'] for f in report['findings']}
    assert 'SESSION_STAMP_INVALID' in codes, codes


def test_realized_recompute_and_integrity_count_the_same_non_sell_entries(run_check):
    from clawock.portfolio.realized import recompute
    data = _portfolio_data(holdings=[_holding(trades=[
        {'date': '2026-07-01', 'action': 'buy', 'shares': 10, 'price': 100,
         'realized_pnl': 50},
        {'date': '2026-07-02', 'action': 'sell', 'shares': 1, 'price': 110,
         'realized_pnl': 200},
    ])])
    recompute(data)
    assert not [f for f in run_check(data)['findings'] if f['code'] == 'REALIZED_SUM']


@pytest.mark.parametrize('field', ['price', 'amount'])
def test_invalid_dated_movement_fails_cash_reconciliation(pi, run_check, field):
    data = _portfolio_data(cash=100.0)
    book = _port(data)
    book.update(cash_reconciled=100, cash_reconciled_date='2026-07-01')
    if field == 'price':
        book['holdings'][0]['trades'] = [
            {'date': '2026-07-02', 'action': 'buy', 'shares': 10, 'price': None},
        ]
    else:
        book['cash_adjustments'] = [{'date': '2026-07-02', 'amount': None}]

    with pytest.raises(pi.CashInputError, match=field):
        pi.derive_cash(book)
    report = run_check(data)
    assert not report['ok']
    assert any(f['code'] == 'CASH_INPUT_INVALID' and field in f['msg'] for f in report['findings'])


@pytest.mark.parametrize('bad_date', [None, '', '2026-2-01', '2026-02-30', 20260201, '2026-W06-1'])
@pytest.mark.parametrize('source', ['trades', 'cash_adjustments'])
def test_undatable_movement_blocks_cash_derivation(pi, run_check, source, bad_date):
    data = _portfolio_data(cash=100.0)
    book = _port(data)
    book.update(cash_reconciled=100, cash_reconciled_date='2026-10-01')
    if source == 'trades':
        book['holdings'][0]['trades'] = [
            {'date': bad_date, 'action': 'sell', 'shares': 100, 'price': 11}]
    else:
        book['cash_adjustments'] = [{'date': bad_date, 'amount': 1100}]

    with pytest.raises(pi.CashInputError, match=source):
        pi.derive_cash(book)
    codes = {item['code'] for item in run_check(data)['findings']}
    assert 'CASH_INPUT_INVALID' in codes
    assert 'CASH_RECON' not in codes


def test_noncanonical_reconciled_date_rejected(pi):
    with pytest.raises(pi.CashInputError, match='cash_reconciled_date'):
        pi.derive_cash({'cash_reconciled': 100, 'cash_reconciled_date': '2026-2-01'})


@pytest.mark.parametrize('field', ['total_cost', 'cash_usd', 'total_current_value', 'total_pnl'])
def test_quoted_region_numeric_field_fails_integrity_and_recomputes(run_check, field):
    from clawock.portfolio import aggregates

    data = _portfolio_data()
    _port(data)[field] = str(_port(data)[field])
    report = run_check(data)
    assert not report['ok']
    assert any(
        f['code'] == 'NUMERIC_INVALID' and f['level'] == 'ERROR' and field in f['msg']
        for f in report['findings']
    )
    if field in {'total_cost', 'total_current_value', 'total_pnl'}:
        diffs = aggregates.recompute(copy.deepcopy(data), dry_run=True)
        assert field in diffs.get('us_stocks', {})


def test_negative_cost_basis_is_blocked_as_cost_invalid_error(run_check):
    data = _portfolio_data()
    row = _port(data)['holdings'][0]
    row['cost_basis'] = -10.0
    row['pnl_abs'] = row['current_value'] - row['shares'] * row['cost_basis']
    row['pnl_percent'] = round(row['pnl_abs'] / (row['shares'] * row['cost_basis']) * 100, 2)
    _port(data)['total_cost'] = row['shares'] * row['cost_basis']
    _port(data)['total_pnl'] = row['pnl_abs']
    _port(data)['total_pnl_percent'] = row['pnl_percent']
    report = run_check(data)
    assert not report['ok']
    assert any(f['code'] == 'COST_INVALID' and f['level'] == 'ERROR' for f in report['findings'])


def test_statement_age_independent_of_estimates():
    from datetime import date
    from clawock.portfolio.integrity import baseline_warnings
    book = {'portfolios': {'us': {'cash_reconciled_date': '2026-01-01'},
                           'hk': {'cash_reconciled_date': '2026-01-02'}},
            'gold_dca': {'units_held': 1, 'reconciled_date': '2026-01-01',
                         'nav_date': '2026-01-31', 'auto_added_days': 20}}
    assert [k for k, _ in baseline_warnings(book, date(2026, 1, 31))] == ['us', 'gold_dca']
    book['gold_dca']['reconciled_date'] = '2026-02-01'
    assert list(baseline_warnings(book, date(2026, 1, 31)))[-1][0] == 'gold_dca'


def test_integrity_exposes_missing_gold_and_stale_cash_dates(run_check):
    data = _portfolio_data(holdings=[])
    _port(data)['cash_reconciled_date'] = '2026-06-17'
    del data['gold_dca']['reconciled_date']
    report = run_check(data)
    assert report['ok'] and report['warn_count'] == 2
    assert {f['region'] for f in report['findings'] if f['code'] == 'RECONCILIATION_DUE'} == {
        'us_stocks', 'gold_dca'}
