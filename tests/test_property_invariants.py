"""Property-based regression tests and formal invariant proofs across core modules.

Converts historical fixed bug classes (money/portfolio, decision/ledger, publish,
scheduling/delivery, market_data) into Hypothesis property tests and encodes
exhaustive finite-domain proofs for trading calendars and bar date validation.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from clawock import safe_io, sessions
from clawock.automation import delivery_receipts
from clawock.decision import actions as dec_actions, book as dec_book
from clawock.harness import _watchdog_common as wd_common
from clawock.market_data import daily_prices, integrity as md_int
from clawock.portfolio import aggregates, guardrail, math as pmath
from clawock.publish import dashboard

PROP_SETTINGS = settings(
    max_examples=60,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)

FINITE_PRICE = st.floats(min_value=1e-3, max_value=1e5, allow_nan=False, allow_infinity=False)
FINITE_MONEY = st.floats(min_value=-1e8, max_value=1e8, allow_nan=False, allow_infinity=False)
NONFINITE = st.sampled_from([float("nan"), float("inf"), float("-inf"), "nan", "inf", "-inf"])


# ── 1. Money & Portfolio Invariants (Bugs #2273, #3036, #3245, #3451, #3738, #3999, #4041) ──

@PROP_SETTINGS
@given(prev=FINITE_PRICE, c1=FINITE_PRICE, c2=FINITE_PRICE)
def test_session_change_pct_monotone_finite_and_sign_consistent(prev, c1, c2):
    lo, hi = (c1, c2) if c1 <= c2 else (c2, c1)
    r_lo = pmath.session_change_pct({"current_price": lo, "prev_close": prev})
    r_hi = pmath.session_change_pct({"current_price": hi, "prev_close": prev})
    assert r_lo is not None and r_hi is not None
    assert math.isfinite(r_lo) and math.isfinite(r_hi)
    assert r_lo <= r_hi
    if lo > prev:
        assert r_lo > 0
    elif lo < prev:
        assert r_lo < 0
    else:
        assert r_lo == 0.0


@PROP_SETTINGS
@given(
    flag=st.sampled_from(["quote_stale_asof", "quote_incomplete_prev_close", "quote_incomplete"]),
    cp=FINITE_PRICE,
    pc=FINITE_PRICE,
)
def test_session_change_pct_vetoes_stale_incomplete_bool_and_nonpositive(flag, cp, pc):
    assert pmath.session_change_pct({"current_price": cp, "prev_close": pc, flag: True}) is None
    assert pmath.session_change_pct({"current_price": True, "prev_close": pc}) is None
    assert pmath.session_change_pct({"current_price": cp, "prev_close": False}) is None
    assert pmath.session_change_pct({"current_price": 0.0, "prev_close": pc}) is None
    assert pmath.session_change_pct({"current_price": cp, "prev_close": -pc}) is None


@PROP_SETTINGS
@given(
    old_qty=st.integers(min_value=0, max_value=500),
    buy_qty=st.integers(min_value=1, max_value=500),
    buy_price=FINITE_PRICE,
    prev_close=FINITE_PRICE,
    current=FINITE_PRICE,
    bad_price=NONFINITE,
)
def test_day_pnl_basis_conserves_shares_and_never_emits_nonfinite(
    old_qty, buy_qty, buy_price, prev_close, current, bad_price
):
    session = "2026-05-04"
    # Valid same-session buy + poisoned non-finite trade must never produce NaN/Inf.
    holding = {
        "shares": old_qty + buy_qty,
        "current_price": current,
        "prev_close": prev_close,
        "trades": [
            {"date": session, "action": "buy", "shares": buy_qty, "price": buy_price},
            {"date": session, "action": "buy", "shares": 5, "price": bad_price},
        ],
    }
    amount, base, old_shares = pmath.day_pnl_basis(holding, session, market="us")
    assert amount is not None and base is not None
    assert math.isfinite(amount) and math.isfinite(base)
    assert old_shares == old_qty
    expected_base = old_qty * prev_close + buy_qty * buy_price
    assert math.isclose(base, expected_base, rel_tol=1e-9, abs_tol=1e-9)
    assert math.isclose(amount, (old_qty + buy_qty) * current - expected_base, rel_tol=1e-9, abs_tol=1e-9)

    # Fresh-lot only (old_qty == 0): measurable even without prev_close (#3451).
    if old_qty == 0:
        no_prev = {**holding, "prev_close": None}
        amt2, base2, old2 = pmath.day_pnl_basis(no_prev, session, market="us")
        assert old2 == 0 and amt2 is not None and math.isfinite(amt2)
        assert math.isclose(base2, buy_qty * buy_price, rel_tol=1e-9, abs_tol=1e-9)


@PROP_SETTINGS
@given(
    baseline=FINITE_MONEY,
    trades=st.lists(
        st.tuples(
            st.sampled_from(["2026-06-30", "2026-07-01", "2026-07-02", "2026-07-10"]),
            st.sampled_from(["buy", "sell"]),
            st.floats(min_value=0.0, max_value=1e4, allow_nan=False, allow_infinity=False),
            st.floats(min_value=0.0, max_value=1e4, allow_nan=False, allow_infinity=False),
        ),
        max_size=8,
    ),
    adjs=st.lists(
        st.tuples(
            st.sampled_from(["2026-06-30", "2026-07-01", "2026-07-05"]),
            st.floats(min_value=-1e5, max_value=1e5, allow_nan=False, allow_infinity=False),
        ),
        max_size=5,
    ),
)
def test_derive_cash_strict_cutoff_additivity_and_rejects_negative_trades(baseline, trades, adjs):
    bdate = "2026-07-01"
    book = {
        "cash_reconciled": baseline,
        "cash_reconciled_date": bdate,
        "holdings": [
            {
                "ticker": "TEST",
                "trades": [
                    {"date": d, "action": act, "shares": q, "price": p}
                    for d, act, q, p in trades
                ],
            }
        ],
        "cash_adjustments": [{"date": d, "amount": amt} for d, amt in adjs],
    }
    derived, out_base, out_date, out_count = pmath.derive_cash(book)
    expected_flow = sum(
        (q * p if act == "sell" else -q * p)
        for d, act, q, p in trades if d > bdate
    )
    expected_adj = sum(amt for d, amt in adjs if d > bdate)
    expected_count = sum(1 for d, *_ in trades if d > bdate)
    assert out_base == baseline and out_date == bdate and out_count == expected_count
    assert math.isclose(derived, round(baseline + expected_flow + expected_adj, 2), abs_tol=0.011)

    # Negative trade quantity or price after baseline must fail closed.
    bad_book = {
        "cash_reconciled": 1000.0,
        "cash_reconciled_date": bdate,
        "holdings": [{"ticker": "TEST", "trades": [{"date": "2026-07-02", "action": "buy", "shares": -1, "price": 10.0}]}],
    }
    with pytest.raises(pmath.CashInputError):
        pmath.derive_cash(bad_book)


@PROP_SETTINGS
@given(
    rows=st.lists(
        st.tuples(
            st.sampled_from(["2026-05-01", "2026-05-04", "2026-05-05", None]),
            st.one_of(st.none(), st.floats(-1e5, 1e5, allow_nan=False, allow_infinity=False)),
        ),
        max_size=12,
    )
)
def test_session_day_total_selects_newest_session_and_conserves_sum(rows):
    total, selected, count = pmath.session_day_total(rows)
    if not rows:
        assert (total, selected, count) == (0, None, 0)
        return
    expected_session = max((d for d, _ in rows if d), default=None)
    assert selected == expected_session
    measured = [amt for d, amt in rows if d == expected_session and amt is not None]
    assert count == len(measured)
    if measured:
        assert total is not None and math.isclose(total, sum(measured), rel_tol=1e-9, abs_tol=1e-9)
    else:
        assert total is None


@PROP_SETTINGS
@given(
    cp=st.floats(min_value=1e-4, max_value=1e4, allow_nan=False, allow_infinity=False),
    ref=st.floats(min_value=1e-4, max_value=1e4, allow_nan=False, allow_infinity=False),
    step=st.sampled_from([0.0005, 0.005, 0.05]),
    pct_nd=st.integers(min_value=1, max_value=4),
)
def test_pct_explained_never_raises_zero_division_and_is_reflexive(cp, ref, step, pct_nd):
    exact_pct = round((cp - ref) / ref * 100, pct_nd)
    result = aggregates._pct_explained(exact_pct, cp, ref, step, step, pct_nd)
    assert isinstance(result, bool)
    assert result is True


@PROP_SETTINGS
@given(
    buys=st.lists(
        st.tuples(
            st.integers(min_value=1, max_value=500),
            st.floats(min_value=0.01, max_value=1e4, allow_nan=False, allow_infinity=False),
        ),
        min_size=1,
        max_size=8,
    )
)
def test_moving_average_cost_bounded_by_min_max_buy_price_and_ignores_junk(buys):
    trades = [{"date": f"2026-01-{i + 1:02d}", "action": "buy", "shares": q, "price": p}
              for i, (q, p) in enumerate(buys)]
    avg, total_sh = pmath.moving_average_cost(trades + ["junk", None, 42])
    prices = [p for _, p in buys]
    assert total_sh == sum(q for q, _ in buys)
    assert avg is not None
    assert min(prices) - 1e-9 <= avg <= max(prices) + 1e-9


@PROP_SETTINGS
@given(
    values=st.lists(
        st.floats(min_value=1.0, max_value=1e6, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=15,
    )
)
def test_guardrail_hhi_bounds_and_verdict_shape(values):
    total = sum(values)
    weights = [v / total for v in values]
    hhi = sum(w * w for w in weights)
    top2 = sum(sorted(weights, reverse=True)[:2])
    assert 1.0 / len(weights) - 1e-9 <= hhi <= 1.0 + 1e-9
    assert 0.0 < top2 <= 1.0 + 1e-9
    verdict = guardrail.hhi_verdict(hhi, top2)
    assert verdict["level"] in {"healthy", "moderate", "concentrated", "danger"}
    assert isinstance(verdict["label"], str) and verdict["label"]


# ── 2. Decision & Ledger Invariants (Bugs #2836, #3183, #3897, #2620) ────────

@PROP_SETTINGS
@given(
    hk=FINITE_MONEY,
    us=FINITE_MONEY,
    rate=st.floats(min_value=0.1, max_value=100.0, allow_nan=False, allow_infinity=False),
)
def test_book_pnl_totals_conservation_symmetry_and_roundtrip_validation(hk, us, rate):
    totals = dec_book.pnl_totals(hk, us, rate)
    assert abs(totals["hkd_total_pnl"] / rate - totals["usd_total_pnl"]) <= 0.01 + 0.01 / rate + 1e-6
    plan = {"fx_rate_usdhkd": rate, "book": {"hk_leg_hkd": hk, "us_leg_usd": us, **totals}}
    assert dec_book.validate_plan_book(plan) == []
    neg = dec_book.pnl_totals(-hk, -us, rate)
    assert abs(neg["usd_total_pnl"] + totals["usd_total_pnl"]) <= 0.01 + 1e-9


@PROP_SETTINGS
@given(
    val=st.one_of(
        st.booleans(),
        st.none(),
        st.integers(min_value=-1000, max_value=1000),
        st.floats(allow_nan=True, allow_infinity=True),
        st.text(max_size=10),
    )
)
def test_positive_whole_shares_accepts_only_positive_integers(val):
    result = dec_actions.positive_whole_shares(val)
    if isinstance(val, bool) or val is None:
        assert result is None
    elif isinstance(val, int) and val > 0:
        assert result == val
    elif isinstance(val, float) and math.isfinite(val) and val > 0 and val.is_integer():
        assert result == int(val)
    elif isinstance(val, str):
        # String inputs are not numeric share counts unless parsed; must be None or positive int.
        assert result is None or (isinstance(result, int) and not isinstance(result, bool) and result > 0)
    else:
        assert result is None


@PROP_SETTINGS
@given(
    payload=st.recursive(
        st.none() | st.booleans() | st.integers(-10**9, 10**9)
        | st.floats(allow_nan=True, allow_infinity=True) | st.text(max_size=12),
        lambda ch: st.lists(ch, max_size=4) | st.dictionaries(st.text(max_size=8), ch, max_size=4),
        max_leaves=12,
    )
)
def test_json_safe_is_idempotent_and_strict_json_serializable(payload):
    cleaned, _paths = safe_io.json_safe(payload)
    cleaned2, paths2 = safe_io.json_safe(cleaned)
    assert paths2 == []
    assert cleaned2 == cleaned
    json.dumps(cleaned, allow_nan=False)


# ── 3. Publish & Dashboard Invariants (Bugs #2881, #2884, #641) ──────────────

@PROP_SETTINGS
@given(
    vals=st.lists(
        st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False),
        min_size=2,
        max_size=30,
    )
)
def test_drawdown_episodes_ordering_and_open_dd_identity(vals):
    pts = [(f"2026-01-{i + 1:02d}", v) for i, v in enumerate(vals)]
    ext = dashboard._profit_extremes(pts)
    deepest = ext["deepest_dd"]
    open_dd = ext["open_dd"]
    assert deepest["peak"]["date"] <= deepest["trough"]["date"]
    assert deepest["depth_abs"] <= 0.0
    if deepest.get("reclaimed_date"):
        assert deepest["reclaimed_date"] > deepest["trough"]["date"]
    assert open_dd["to_peak_abs"] == ext["from_peak_abs"]
    assert open_dd["peak"]["date"] <= open_dd["trough"]["date"]


@PROP_SETTINGS
@given(
    rows=st.lists(
        st.dictionaries(
            keys=st.sampled_from(["date", "us_total_value", "hk_total_value", "us_cash", "hk_cash"]),
            values=st.one_of(st.none(), st.floats(-1e6, 1e6, allow_nan=False, allow_infinity=False)),
            min_size=1,
        ),
        min_size=0,
        max_size=15,
    )
)
def test_pack_unpack_snapshots_is_lossless(rows):
    cols, packed = dashboard.pack_snapshots(rows)
    unpacked = dashboard.unpack_snapshots(cols, packed)
    assert len(unpacked) == len(rows)
    for orig, restored in zip(rows, unpacked):
        for k, v in orig.items():
            assert restored[k] == v


# ── 4. Scheduling & Delivery Invariants (Bugs #2269, #3459, #3623, #3671) ────

def test_sessions_calendar_exhaustive_bijection_and_idempotency():
    """Exhaustive formal verification over every covered HK & US calendar day."""
    for market in ("hk", "us"):
        years = sorted(sessions.covered_years(market))
        d = dt.date(min(years), 1, 1) + dt.timedelta(days=10)
        end = dt.date(max(years), 12, 31) - dt.timedelta(days=10)
        checked = 0
        while d <= end:
            prev_d = sessions.previous_trading_day(market, d)
            assert prev_d < d
            assert sessions.is_trading_day(market, prev_d)
            # Maximality: no trading day strictly between prev_d and d.
            cur = prev_d + dt.timedelta(days=1)
            while cur < d:
                assert not sessions.is_trading_day(market, cur)
                cur += dt.timedelta(days=1)
            # session_date idempotency and trading-day preservation.
            sd1 = pmath.session_date(market, d.isoformat())
            assert pmath.session_date(market, sd1) == sd1
            if sessions.is_trading_day(market, d):
                assert sd1 == d.isoformat()
            else:
                assert sd1 == prev_d.isoformat()
            checked += 1
            d += dt.timedelta(days=1)
        assert checked >= 300


@PROP_SETTINGS
@given(
    m1=st.sampled_from(["hk", "us"]),
    m2=st.sampled_from(["hk", "us"]),
    s1=st.sampled_from(["2026-05-04 10:00", "2026-05-04 10:30", "2026-05-04 14:00", "2026-05-04 23:00"]),
    s2=st.sampled_from(["2026-05-04 10:00", "2026-05-04 10:30", "2026-05-04 14:00", "2026-05-04 23:00"]),
)
def test_delivery_claim_names_are_injective_across_intraday_slots(m1, m2, s1, s2):
    n1 = delivery_receipts.claim_name("intraday", market=m1, slot=s1)
    n2 = delivery_receipts.claim_name("intraday", market=m2, slot=s2)
    assert (n1 == n2) == ((m1, s1) == (m2, s2))


@PROP_SETTINGS
@given(
    now_ms=st.integers(min_value=1_700_000_000_000, max_value=1_900_000_000_000),
    age_ms=st.integers(min_value=-1_000_000, max_value=3_600_000),
    fresh_ms=st.integers(min_value=60_000, max_value=1_800_000),
)
def test_marker_is_fresh_matches_exact_skew_and_freshness_window(now_ms, age_ms, fresh_ms):
    ts = now_ms - age_ms
    expected = -wd_common.MARKER_FUTURE_SKEW_MS <= age_ms < fresh_ms
    assert wd_common.marker_is_fresh(ts, now_ms, fresh_ms=fresh_ms) is expected


# ── 5. Market Data & Bars Invariants (Bugs #2601, #2798, #3972, #4000) ───────

def test_valid_bar_date_exhaustive_calendar_and_malformed_rejection():
    """Exhaustive check across 16,801 Gregorian dates (1990..2035) + malformed edges."""
    d = dt.date(1990, 1, 1)
    end = dt.date(2035, 12, 31)
    while d <= end:
        assert md_int.valid_bar_date(d.isoformat()) is True
        d += dt.timedelta(days=1)
    for bad in ("2026-02-29", "2026-04-31", "2026-13-01", "2026-00-10",
                "2026-1-01", "2026-01-1", " 2026-01-01", "2026/01/01", None, 20260101):
        assert md_int.valid_bar_date(bad) is False


OHLC_VALUE = st.one_of(
    st.floats(-100, 1000, allow_nan=False, allow_infinity=False),
    st.sampled_from([float("nan"), float("inf"), float("-inf")]),
)


@PROP_SETTINGS
@given(
    bars=st.lists(
        st.fixed_dictionaries({
            "date": st.just("2026-05-04"),
            "open": st.one_of(st.none(), OHLC_VALUE),
            "high": st.one_of(st.none(), OHLC_VALUE),
            "low": st.one_of(st.none(), OHLC_VALUE),
            "close": st.one_of(st.none(), OHLC_VALUE),
        }),
        max_size=12,
    )
)
def test_clean_bars_always_satisfies_structural_sanity(bars):
    cleaned = daily_prices.clean_bars(bars)
    for bar in cleaned:
        assert md_int.is_structurally_sane(bar), f"clean_bars emitted insane bar: {bar}"


@PROP_SETTINGS
@given(o=OHLC_VALUE, h=OHLC_VALUE, lo=OHLC_VALUE, c=OHLC_VALUE)
def test_check_bar_structural_sanity_iff_algebraic_spec(o, h, lo, c):
    bar = {"open": o, "high": h, "low": lo, "close": c}
    all_fin = all(math.isfinite(x) for x in (o, h, lo, c))
    expected_sane = all_fin and lo > 0 and h > 0 and lo <= o <= h and lo <= c <= h
    assert md_int.is_structurally_sane(bar) is expected_sane
    if expected_sane and o == h == lo == c:
        assert "degenerate_range" in md_int.check_bar(bar)["flags"]
