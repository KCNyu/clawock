"""Regression coverage for London-gold history provenance and settlement."""
import json
import sys
from datetime import date, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

from clawock.market_data.gold import fetch as gold  # noqa: E402


def rows(values):
    return [(f"2026-07-{day:02d}", value) for day, value in values]


def dated_rows(count):
    start = date(2025, 1, 1)
    return [
        ((start + timedelta(days=offset)).isoformat(), 100.0 + offset)
        for offset in range(count)
    ]


def spaced_rows(count, span_days):
    start = date(2025, 1, 1)
    return [
        (
            (start + timedelta(days=offset * span_days // (count - 1))).isoformat(),
            100.0 + offset,
        )
        for offset in range(count)
    ]


def test_settled_outlier_is_quarantined_but_latest_five_dates_win():
    previous = rows((day, 100.0 + day) for day in range(1, 11))
    fresh = list(previous)
    fresh[1] = ("2026-07-02", 130.0)  # settled: reject 27% rewrite
    fresh[-1] = ("2026-07-10", 140.0)  # latest five: accept provisional close

    stable, advisory = gold.stabilize_history(
        fresh,
        previous,
        {"name": gold.XAU_PRIMARY_SOURCE, "points": len(fresh)},
        {"name": gold.XAU_PRIMARY_SOURCE, "points": len(previous)},
    )

    stable = dict(stable)
    assert stable["2026-07-02"] == 102.0
    assert stable["2026-07-10"] == 140.0
    assert "沿用 1 个已结算点" in advisory
    assert "2026-07-02" in advisory


def test_small_settled_revision_is_accepted():
    previous = rows((day, 100.0) for day in range(1, 8))
    fresh = list(previous)
    fresh[0] = ("2026-07-01", 100.2)

    stable, advisory = gold.stabilize_history(
        fresh,
        previous,
        {"name": gold.XAU_PRIMARY_SOURCE, "points": len(fresh)},
        {"name": gold.XAU_PRIMARY_SOURCE, "points": len(previous)},
    )

    assert dict(stable)["2026-07-01"] == 100.2
    assert advisory is None


def test_primary_feed_recovery_replaces_fallback_reference():
    fallback = rows((day, 200.0) for day in range(1, 8))
    primary = rows((day, 100.0) for day in range(1, 8))

    stable, advisory = gold.stabilize_history(
        primary,
        fallback,
        {"name": gold.XAU_PRIMARY_SOURCE, "points": len(primary)},
        {"name": gold.XAU_FALLBACK_SOURCE, "points": len(fallback)},
    )

    assert dict(stable)["2026-07-01"] == 100.0
    assert advisory is None


def test_primary_history_keeps_its_prices_and_source_during_a_fallback():
    primary = rows([(1, 100.0), (2, 101.0)])
    source = {"name": gold.XAU_PRIMARY_SOURCE, "points": 2}
    previous = {"hist_series": primary, "hist_source": {"name": gold.XAU_PRIMARY_SOURCE, "points": 230}}
    futures = rows([(2, 101.2), (3, 102.0)])
    fallback = {"name": gold.XAU_FALLBACK_SOURCE, "points": 2}

    history, effective_source, advice = gold._select_xau_history(futures, fallback, previous, None)
    assert history == primary
    # Retained points must report actual retained count (not stale 230 from prior fetch).
    assert effective_source == {
        "name": gold.XAU_PRIMARY_SOURCE,
        "points": 2,
        "as_of": "2026-07-02",
        "status": "retained",
    }
    assert "沿用上次 2 个现货参考点" in advice
    assert "2026-07-02" in advice

    # Cold start must refuse COMEX futures rather than relabeling futures as London spot.
    cold_hist, cold_src, cold_adv = gold._select_xau_history(futures, fallback, {}, None)
    assert cold_hist == []
    assert cold_src == {"name": "unavailable", "points": 0, "as_of": None, "status": "unavailable"}
    assert "期货" in cold_adv

    rec_hist, rec_src, rec_adv = gold._select_xau_history(
        primary, source, {"hist_series": futures, "hist_source": fallback}, None,
    )
    assert rec_hist == primary
    assert rec_src == {
        "name": gold.XAU_PRIMARY_SOURCE,
        "points": 2,
        "as_of": "2026-07-02",
        "status": "fresh",
    }
    assert rec_adv is None


def test_empty_fetch_preserves_reference_and_emits_advisory():
    previous = rows((day, 100.0 + day) for day in range(1, 4))

    stable, advisory = gold.stabilize_history(
        [],
        previous,
        {"name": "unavailable", "points": 0},
        {"name": gold.XAU_PRIMARY_SOURCE, "points": len(previous)},
    )

    assert stable == previous
    assert "抓取失败" in advisory
    assert "3 个参考点" in advisory


def test_first_empty_fetch_is_also_visible():
    stable, advisory = gold.stabilize_history(
        [],
        [],
        {"name": "unavailable", "points": 0},
    )

    assert stable == []
    assert advisory == "伦敦金历史抓取失败，暂无可用参考点"


def test_stale_date_absent_from_fresh_feed_is_evicted_outside_bound():
    previous = dated_rows(200)
    fresh = previous[1:]
    coverage_start = previous[40][0]

    stable, advisory = gold.stabilize_history(
        fresh,
        previous,
        {"name": gold.XAU_PRIMARY_SOURCE, "points": len(fresh)},
        {"name": gold.XAU_PRIMARY_SOURCE, "points": len(previous)},
        coverage_start=coverage_start,
    )

    assert previous[0][0] not in dict(stable)
    assert stable == fresh[40 - gold.XAU_SETTLEMENT_DAYS - 1:]
    assert advisory is None


def test_date_bound_keeps_coverage_and_preceding_settlement_window():
    fresh = dated_rows(200)
    coverage_start = fresh[40][0]

    stable, advisory = gold.stabilize_history(
        fresh,
        [],
        {"name": gold.XAU_PRIMARY_SOURCE, "points": len(fresh)},
        coverage_start=coverage_start,
    )

    assert stable == fresh[40 - gold.XAU_SETTLEMENT_DAYS:]
    assert advisory is None


def test_london_payload_persists_reference_and_visible_provenance():
    xau = [("2026-07-01", 100.0), ("2026-07-02", 101.0)]
    derived = {"current_value": 1000.0, "nav": 3.1, "avg_cost": 3.41,
               "breakeven_upside_pct": 10.0, "nav_history": [
        ["2026-07-01", 3.0], ["2026-07-02", 3.1],
    ]}
    source = {"name": gold.XAU_PRIMARY_SOURCE, "points": len(xau)}

    london = gold.compute_london(
        derived,
        {"start_date": "2026-07-01", "daily_amount": 200},
        {"xau_usd": 102.0, "change_pct": 1.0},
        7.0,
        {"2026-07-01": 7.0, "2026-07-02": 7.0},
        xau,
        hist_source=source,
        fx_hist_source={"name": "frankfurter_usdcny", "points": 2},
        hist_advisory="test advisory",
    )

    assert london["hist_source"] == source
    assert london["hist_series"] == [
        ["2026-07-01", 100.0], ["2026-07-02", 101.0],
    ]
    assert london["fx_hist_series"] == [
        ["2026-07-01", 7.0], ["2026-07-02", 7.0],
    ]
    assert london["hist_advisory"] == "test advisory"
    assert london["dca_equiv"]["oz_held"] > 0
    assert london["fund_breakeven_usd_oz"] == 112.2
    assert london["fund_breakeven_upside_pct"] == 10.0


def test_sge_au9999_parser_anchors_on_symbol_not_commented_sequence(monkeypatch):
    html = """
    <table><tr>
      <!-- <td>2</td> -->
      <td>2026-08-07</td><td>Au99.99</td><td>924.71</td>
      <td>934.00</td><td>918.00</td><td>930.47</td>
      <td>4.87</td><td>0.53%</td><td>928.37</td><td>5363.04</td>
    </tr></table>
    """
    monkeypatch.setattr(gold, "_curl", lambda *_args, **_kwargs: html)

    quote = gold.fetch_au9999_daily("2026-08-07")

    assert quote["price_cny_g"] == 930.47
    assert quote["date"] == "2026-08-07"
    assert quote["high_cny_g"] == 934.0
    assert quote["low_cny_g"] == 918.0
    assert quote["change_pct"] == 0.53
    assert quote["source"] == "sge_quotation_daily_new"


def test_domestic_gold_maps_true_holding_breakeven_and_retains_last_quote():
    derived = {"nav": 3.1312, "avg_cost": 3.3653, "breakeven_upside_pct": 7.48}
    quote = {
        "symbol": "Au99.99", "price_cny_g": 930.47, "date": "2026-08-07",
        "source": "sge_quotation_daily_new",
    }

    fresh = gold.compute_domestic_gold(derived, {}, quote)
    retained = gold.compute_domestic_gold(
        derived, {"domestic_gold": fresh}, quote=None)

    assert fresh["breakeven_cny_g"] == 1000.04
    assert fresh["breakeven_upside_pct"] == 7.48
    assert fresh["quote_status"] == "fresh"
    assert retained["price_cny_g"] == 930.47
    assert retained["date"] == "2026-08-07"
    assert retained["quote_status"] == "retained"


def test_london_payload_serializes_both_histories_within_bound():
    oversized = dated_rows(gold.HISTORY_KEEP + 47)
    nav = [[day, 3.0] for day, _ in oversized[-gold.HISTORY_KEEP:]]
    start = oversized[-(gold.HISTORY_KEEP + 10)][0]

    london = gold.compute_london(
        {"current_value": 1000.0, "nav_history": nav},
        {"start_date": start, "daily_amount": 200},
        {"xau_usd": oversized[-1][1], "change_pct": 1.0},
        7.0,
        dict((day, 7.0) for day, _ in oversized),
        oversized,
    )

    expected = oversized[-(gold.HISTORY_KEEP + gold.XAU_SETTLEMENT_DAYS):]
    assert london["hist_series"] == [[day, round(value, 4)] for day, value in expected]
    assert london["fx_hist_series"] == [[day, 7.0] for day, _ in expected]


def _lifetime_book(days):
    history = [(day, 3.0, 0.0) for day, _ in dated_rows(days)]
    xau = [(day, 4000.0 + i) for i, (day, _, _) in enumerate(history)]
    book = {"principal_invested": 1000, "units_held": 500, "daily_amount": 200,
            "fund_code": "000217", "start_date": history[0][0],
            "reconciled_date": history[0][0]}
    return book, history, xau


def test_london_counterfactual_spans_the_whole_dca_not_the_chart_window():
    """The written `nav_history` is a chart window; the counterfactual and the
    "起投=100" line must start where the DCA started (#2999)."""
    book, history, xau = _lifetime_book(gold.HISTORY_KEEP + 160)
    derived = gold.compute(
        book, history, None, {"xau_usd": 4300.0, "date": "2026-11-18"}, 6.9,
        {day: 6.9 for day, _, _ in history}, xau,
        {"name": gold.XAU_PRIMARY_SOURCE, "points": len(xau)},
        {"name": "frankfurter_usdcny", "points": len(history)},
    )
    london = derived["london"]

    assert len(derived["nav_history"]) == gold.HISTORY_KEEP
    assert london["dca_equiv"]["as_of"] == "2026-11-18"
    assert london["dca_equiv"]["stale"] is False
    assert london["dca_equiv"]["days"] == derived["days_invested"] == len(history)
    assert london["dca_equiv"]["principal_cny"] == 200 * len(history)
    # Baseline is the start date: the London index of the last point is
    # xau[-1] / xau[0], not relative to the chart window's first day.
    assert london["compare_series"][-1][2] == round(xau[-1][1] / xau[0][1] * 100, 2)
    # Persisted reference history keeps #198's sliding bound.
    assert len(london["hist_series"]) == gold.HISTORY_KEEP + gold.XAU_SETTLEMENT_DAYS


def test_london_history_short_of_the_start_keeps_the_previous_counterfactual():
    """A failed fetch leaves only the stored window; recomputing on it would
    quietly drop the oldest purchases again, so the old values stand."""
    book, history, xau = _lifetime_book(gold.HISTORY_KEEP + 160)
    previous = {"xau_date": "2026-11-18",
                "dca_equiv": {"days": len(history) - 1},
                "compare_series": [["2025-01-01", 100.0, 100.0]]}
    derived = gold.compute(
        {**book, "london": previous}, history, None, {"xau_usd": 4300.0}, 6.9,
        {day: 6.9 for day, _, _ in history}, xau[-gold.HISTORY_KEEP:],
    )

    assert derived["london"]["dca_equiv"] == {**previous["dca_equiv"], "stale": True}
    assert derived["london"]["compare_series"] == previous["compare_series"]


def test_sliding_coverage_anchor_bounds_retained_london_history():
    start = "2026-01-22"
    first_day = date(2026, 1, 22)
    last_day = date(2029, 7, 30)
    xau = []
    day = first_day
    while day <= last_day:
        if day.weekday() < 5:
            xau.append((day.isoformat(), 2000.0))
        day += timedelta(days=1)
    nav = []
    day = last_day
    while len(nav) < gold.HISTORY_KEEP:
        if day.weekday() < 5:
            nav.append([day.isoformat(), 3.0])
        day -= timedelta(days=1)
    nav.sort()

    coverage_start = gold._london_history_coverage_start(nav, start)
    retained = gold._bounded_london_history(xau, coverage_start)
    max_retained = gold.HISTORY_KEEP + gold.XAU_SETTLEMENT_DAYS

    assert len(xau) == 918
    # Same weekday calendar: 140 NAV dates plus five preceding settlement points.
    assert len(retained) <= max_retained == 145
    assert coverage_start == nav[0][0]


def test_retention_does_not_starve_oldest_nav_purchases():
    daily = 200
    nav = [[day, 3.0] for day, _ in spaced_rows(gold.HISTORY_KEEP, 212)]
    xau = spaced_rows(152, 212)
    coverage_start = gold._london_history_coverage_start(nav, nav[0][0])
    retained, advisory = gold.stabilize_history(
        xau,
        [],
        {"name": gold.XAU_PRIMARY_SOURCE, "points": len(xau)},
        coverage_start=coverage_start,
    )

    dca = gold.build_london_dca(
        nav,
        retained,
        {day: 7.0 for day, _ in xau},
        xau_cur=xau[-1][1],
        usdcny_cur=7.0,
        start=nav[0][0],
        daily=daily,
    )

    assert advisory is None
    assert retained[0][0] == nav[0][0]
    assert dca["principal_cny"] == daily * len(nav)



def test_an_empty_nav_history_leaves_the_book_as_it_was(tmp_path, monkeypatch):
    """compute() counts auto-invested days from the fetched history; given none it
    rebuilds principal/units from the reconciliation baseline alone — every DCA
    day since reconciliation vanishes and current value collapses, and the
    refresh script commits that. An empty fetch has nothing new to say, so the
    stored gold_dca must be left exactly as it was."""
    book = {
        "gold_dca": {
            "fund_code": "000217", "fund_name": "gold", "nav": 3.5,
            "nav_date": "2026-09-20", "principal_invested": 1000.0,
            "units_held": 300.0, "reconciled_date": "2026-08-01",
            "principal_effective": 5000.0, "units_effective": 1400.0,
            "current_value": 4900.0,
        },
        "portfolios": {},
    }
    path = tmp_path / "portfolio.json"
    path.write_text(json.dumps(book))
    monkeypatch.setattr(gold, "PORTFOLIO", str(path))
    monkeypatch.setattr(gold, "fetch_nav_history", lambda *_a, **_k: [])
    monkeypatch.setattr(gold, "fetch_realtime", lambda *_a, **_k: None)
    monkeypatch.setattr(sys, "argv", ["gold"])

    assert gold.main() == 0
    assert json.loads(path.read_text()) == book
