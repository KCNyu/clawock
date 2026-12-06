"""Reproducible equivalence and regression suite for `portfolio.aggregates.recompute` (#4105, #2628).

Locks the #4105 split (`_recompute_unquoted_row` / `_recompute_quoted_row`) against the
pre-refactor single-loop derivation across a 480-case synthetic matrix covering:
  - missing costs, zero costs, and positive costs
  - missing quotes (with/without carried `current_value`), valid quotes, and non-positive quotes
  - stale quotes (`quote_stale_asof`), unplaced fills, fresh same-session fills, and prior-session fills
  - inactive / closed rows (`shares == 0`, invalid `shares`) and legacy `today_change_abs`
  - `dry_run=True` vs `dry_run=False`
  - configured `percent_rounding` and `price_rounding`

Verifies serialized books, diff dicts (including exact key order), and raised errors match
identically, plus pins the #2628 unquoted-row COST_TOTAL / TCV_SUM / TODAY_TOTAL contract
directly against `integrity.check`.
"""
from __future__ import annotations

import copy
import itertools
import json
import math

import pytest

from clawock.portfolio import aggregates as ra
from clawock.portfolio import integrity
from clawock.portfolio.math import (
    active_holdings,
    carried_value,
    day_pnl_basis,
    holding_session,
    ledger_rows,
    number,
    session_day_total,
    trade_session_date,
)


def _reference_recompute_pre_4105(data, dry_run=False, percent_rounding=None, price_rounding=None):
    """Pre-#4105 single-loop implementation of `aggregates.recompute` as a reproducible oracle."""
    invalid = next(
        integrity.nonfinite_paths(
            data,
            numeric_text_keys={
                "shares",
                "price",
                "current_price",
                "current_value",
                "prev_close",
                "cost_basis",
            },
        ),
        None,
    )
    if invalid is not None:
        path, value = invalid
        raise ra.NonfiniteBookError(f"NUMERIC_INVALID {path}={value!r}: expected a finite number")

    changes = {}
    precision = percent_rounding or {}
    price_precision = price_rounding or {}
    for region, pf in (data.get("portfolios") or {}).items():
        if not isinstance(pf, dict):
            continue
        diffs = {}
        pct_nd = precision.get(region, 2)
        price_nd = price_precision.get(region)
        price_step = 0.5 * 10 ** -price_nd if price_nd is not None else 0

        holdings = pf.get("holdings")
        ra._clear_inactive_derived_leaves(holdings, dry_run=dry_run, diffs=diffs)

        current_values, costs, day_changes = [], [], []
        last_updated = data.get("last_updated")
        for h in active_holdings(holdings):
            sh = number(h.get("shares"))
            cp = number(h.get("current_price"))
            cb = number(h.get("cost_basis"))
            session = holding_session(h, last_updated, region)
            if sh is None:
                continue
            if cp is None:
                if cb is not None:
                    costs.append(sh * cb)
                value = carried_value(h)
                current_values.append(value)
                cost = sh * cb if cb is not None else None
                pnl = ra._r(value - cost) if cost is not None else None
                pct = round((value - cost) / cost * 100, pct_nd) if cost else (
                    0 if cost == 0 else None
                )
                for field, expected in (("pnl_abs", pnl), ("pnl_percent", pct)):
                    if number(h.get(field)) != expected:
                        diffs.setdefault(f"holdings.{field}", []).append(
                            (h.get("ticker"), h.get(field), expected)
                        )
                        if not dry_run:
                            h[field] = expected
                day_changes.append((session, None))
                for field in ("today_change", "today_change_pct"):
                    if h.get(field) is not None:
                        diffs.setdefault(f"holdings.{field}", []).append(
                            (h.get("ticker"), h.get(field), None)
                        )
                        if not dry_run:
                            h[field] = None
                continue
            if cp <= 0:
                raise ra.InvalidPriceError(
                    f"CURRENT_INVALID {region}/{h.get('ticker')}: current_price must be positive"
                )
            cv = ra._r(sh * cp)
            current_values.append(cv)
            if cb is not None:
                costs.append(sh * cb)
                pnl = ra._r(sh * (cp - cb))
                if number(h.get("pnl_abs")) != pnl:
                    diffs.setdefault("holdings.pnl_abs", []).append((h.get("ticker"), h.get("pnl_abs"), pnl))
                if not dry_run:
                    h["pnl_abs"] = pnl
                pct = round((cp - cb) / cb * 100, pct_nd) if cb else 0
                if number(h.get("pnl_percent")) != pct:
                    diffs.setdefault("holdings.pnl_percent", []).append(
                        (h.get("ticker"), h.get("pnl_percent"), pct)
                    )
                if not dry_run:
                    h["pnl_percent"] = pct
            if number(h.get("current_value")) != cv:
                diffs.setdefault("holdings.current_value", []).append((h.get("ticker"), h.get("current_value"), cv))
            if not dry_run:
                h["current_value"] = cv
            amount, base, _ = day_pnl_basis(h, session, market=region)
            unplaced_fill = session is None and any(
                t.get("action") in {"buy", "sell"}
                and (number(t.get("shares")) or 0) > 0
                and number(t.get("price")) is not None
                for t in ledger_rows(h.get("trades"))
            )
            measurable = (
                not h.get("quote_stale_asof")
                and not unplaced_fill
                and base is not None
                and base > 0
            )
            if not measurable:
                day_changes.append((session, None))
                for field in ("today_change", "today_change_pct"):
                    if h.get(field) is not None:
                        diffs.setdefault(f"holdings.{field}", []).append(
                            (h.get("ticker"), h.get(field), None)
                        )
                        if not dry_run:
                            h[field] = None
            else:
                ref = base / sh if sh else 0
                fresh_lot = bool(
                    session
                    and any(
                        t.get("action") == "buy" and trade_session_date(region, t) == session
                        for t in ledger_rows(h.get("trades"))
                    )
                )
                tc = ra._r(amount)
                day_changes.append((session, tc))
                if number(h.get("today_change")) != tc:
                    diffs.setdefault("holdings.today_change", []).append(
                        (h.get("ticker"), h.get("today_change"), tc)
                    )
                if not dry_run:
                    h["today_change"] = tc
                tc_pct = round((cp - ref) / ref * 100, pct_nd) if ref else 0
                stored_pct = number(h.get("today_change_pct"))
                ref_step = 0 if fresh_lot else price_step
                explained = stored_pct is not None and (
                    ra._pct_explained(stored_pct, cp, ref, price_step, ref_step, pct_nd)
                    if ref and ref - ref_step > 0
                    else stored_pct == tc_pct
                )
                if not explained:
                    diffs.setdefault("holdings.today_change_pct", []).append(
                        (h.get("ticker"), h.get("today_change_pct"), tc_pct)
                    )
                    if not dry_run:
                        h["today_change_pct"] = tc_pct

        today_total, _, _ = session_day_total(day_changes)
        ra._recompute_region_totals(
            pf,
            (sum(current_values), sum(costs), today_total),
            pct_nd=pct_nd,
            dry_run=dry_run,
            diffs=diffs,
        )
        if diffs:
            for field, diff in diffs.items():
                values = (row[-1] for row in diff) if field.startswith("holdings.") else (diff[1],)
                if any(isinstance(value, float) and not math.isfinite(value) for value in values):
                    raise ra.NonfiniteBookError(
                        f"NUMERIC_INVALID portfolios.{region}.{field}: derived non-finite number"
                    )
            changes[region] = diffs
    return changes


def _build_480_synthetic_cases():
    """Generate a deterministic 480-case matrix (5 quote modes × 3 cost modes × 4 daily modes × 2 regions × 2 dry_run × 2 precisions)."""
    quote_modes = ("quoted", "unquoted_no_cv", "unquoted_carried_cv", "zero_price", "negative_price")
    cost_modes = ("normal", "zero", "missing")
    daily_modes = ("normal_prev", "stale_quote", "fresh_fill", "unplaced_fill")
    regions = ("us_stocks", "hk_stocks")
    dry_runs = (False, True)
    precisions = (
        ({"us_stocks": 4, "hk_stocks": 2}, {"us_stocks": 2, "hk_stocks": 3}),
        ({}, {}),
    )

    cases = []
    for q_mode, c_mode, d_mode, region, dry_run, (pct_prec, price_prec) in itertools.product(
        quote_modes, cost_modes, daily_modes, regions, dry_runs, precisions
    ):
        row = {
            "ticker": "TEST1" if region == "us_stocks" else "00700",
            "shares": 10,
            "prev_close": 95.0,
            "pnl_abs": 12.34,
            "pnl_percent": 1.23,
            "today_change": 50.0,
            "today_change_pct": 5.2632,
        }
        if c_mode == "normal":
            row["cost_basis"] = 80.0
        elif c_mode == "zero":
            row["cost_basis"] = 0.0
        # c_mode == "missing" omits cost_basis

        if q_mode == "quoted":
            row["current_price"] = 100.0
            row["current_value"] = 999.0  # intentionally stale to trigger diff
        elif q_mode == "unquoted_no_cv":
            row["current_price"] = None
        elif q_mode == "unquoted_carried_cv":
            row["current_price"] = None
            row["current_value"] = 850.0
        elif q_mode == "zero_price":
            row["current_price"] = 0.0
        elif q_mode == "negative_price":
            row["current_price"] = -1.5

        last_updated = "2026-09-16T16:00:00+08:00"
        if d_mode == "normal_prev":
            row["day_session_date"] = "2026-09-16"
        elif d_mode == "stale_quote":
            row["day_session_date"] = "2026-09-16"
            row["quote_stale_asof"] = "2026-09-14"
        elif d_mode == "fresh_fill":
            row["day_session_date"] = "2026-09-16"
            row["trades"] = [
                {"date": "2026-09-01", "action": "buy", "shares": 5, "price": 80.0},
                {"date": "2026-09-16", "action": "buy", "shares": 5, "price": 98.0},
            ]
        elif d_mode == "unplaced_fill":
            last_updated = None
            row["trades"] = [{"date": "2026-09-16", "action": "buy", "shares": 5, "price": 98.0}]

        # Companion rows exercise ordering, closed cleanup, and legacy key removal alongside the primary row.
        companion_quoted = {
            "ticker": "PEER",
            "shares": 4,
            "cost_basis": 25.0,
            "current_price": 30.0,
            "prev_close": 29.0,
            "day_session_date": "2026-09-16",
            "current_value": 120.0,
            "pnl_abs": 20.0,
            "pnl_percent": 20.0,
            "today_change": 4.0,
            "today_change_pct": 3.4483,
        }
        closed_row = {
            "ticker": "CLOSED",
            "shares": 0,
            "cost_basis": 10.0,
            "current_value": 99.0,
            "today_change_abs": 1.0,
            "today_change": 2.0,
        }

        book = {
            "last_updated": last_updated,
            "portfolios": {
                region: {
                    "holdings": [row, companion_quoted, closed_row],
                    "total_current_value": 1.0,
                    "total_cost": 1.0,
                    "total_pnl": 0.0,
                    "total_pnl_percent": 0.0,
                    "today_total_change": 999.0,
                }
            },
        }
        cases.append((book, dry_run, pct_prec, price_prec))
    return cases


def test_480_case_matrix_matches_pre_4105_oracle_exactly():
    cases = _build_480_synthetic_cases()
    assert len(cases) == 480

    error_cases = 0
    for idx, (book, dry_run, pct_prec, price_prec) in enumerate(cases):
        actual_book = copy.deepcopy(book)
        oracle_book = copy.deepcopy(book)

        actual_err = None
        oracle_err = None
        actual_diffs = None
        oracle_diffs = None

        try:
            actual_diffs = ra.recompute(
                actual_book,
                dry_run=dry_run,
                percent_rounding=pct_prec,
                price_rounding=price_prec,
            )
        except Exception as exc:  # noqa: BLE001
            actual_err = (type(exc), str(exc))

        try:
            oracle_diffs = _reference_recompute_pre_4105(
                oracle_book,
                dry_run=dry_run,
                percent_rounding=pct_prec,
                price_rounding=price_prec,
            )
        except Exception as exc:  # noqa: BLE001
            oracle_err = (type(exc), str(exc))

        assert actual_err == oracle_err, f"case {idx}: error mismatch"
        if actual_err is not None:
            error_cases += 1
            continue

        assert actual_diffs == oracle_diffs, f"case {idx}: diff value mismatch"
        assert list(actual_diffs.keys()) == list(oracle_diffs.keys()), f"case {idx}: region order mismatch"
        for region in actual_diffs:
            assert list(actual_diffs[region].keys()) == list(oracle_diffs[region].keys()), (
                f"case {idx}: diff key order mismatch in {region}"
            )
        assert json.dumps(actual_book, sort_keys=False) == json.dumps(oracle_book, sort_keys=False), (
            f"case {idx}: serialized book mismatch"
        )

    assert error_cases == 192  # 2 invalid price modes × 3 cost × 4 daily × 2 region × 2 dry_run × 2 precision


def test_nonfinite_book_rejected_identically_to_oracle():
    book = {
        "last_updated": "2026-09-16T16:00:00+08:00",
        "portfolios": {
            "us_stocks": {
                "holdings": [
                    {"ticker": "BAD", "shares": 10, "cost_basis": 10.0, "current_price": float("nan")}
                ]
            }
        },
    }
    with pytest.raises(ra.NonfiniteBookError) as actual_exc:
        ra.recompute(copy.deepcopy(book))
    with pytest.raises(ra.NonfiniteBookError) as oracle_exc:
        _reference_recompute_pre_4105(copy.deepcopy(book))
    assert str(actual_exc.value) == str(oracle_exc.value)


def test_2628_unquoted_active_row_passes_cost_total_and_tcv_integrity_gates():
    """#2628 regression: unquoted active holding remains in total_cost and carried value,
    so `aggregates.recompute` output satisfies `integrity.check` COST_TOTAL / TCV_SUM / TODAY_TOTAL.
    """
    book = {
        "last_updated": "2026-09-16T16:00:00+08:00",
        "portfolios": {
            "us_stocks": {
                "currency": "USD",
                "cash": 500.0,
                "holdings": [
                    {
                        "ticker": "QUOTED",
                        "shares": 10,
                        "cost_basis": 50.0,
                        "current_price": 60.0,
                        "prev_close": 58.0,
                        "day_session_date": "2026-09-16",
                        "current_value": 600.0,
                        "pnl_abs": 100.0,
                        "pnl_percent": 20.0,
                        "today_change": 20.0,
                        "today_change_pct": 3.4483,
                    },
                    {
                        "ticker": "NOQUOTE",
                        "shares": 5,
                        "cost_basis": 40.0,
                        "current_price": None,
                        "today_change": 12.0,
                        "today_change_pct": 6.0,
                    },
                ],
                "total_current_value": 0.0,
                "total_cost": 0.0,
                "total_pnl": 0.0,
                "total_pnl_percent": 0.0,
                "today_total_change": 0.0,
            }
        },
    }

    ra.recompute(book, dry_run=False, percent_rounding={"us_stocks": 4})
    us = book["portfolios"]["us_stocks"]
    unquoted = us["holdings"][1]

    assert us["total_cost"] == 700.0  # 10*50 + 5*40
    assert us["total_current_value"] == 800.0  # 600 + carried cost 200
    assert us["total_pnl"] == 100.0
    assert us["today_total_change"] == 20.0  # unquoted row excluded from daily sum
    assert unquoted["today_change"] is None
    assert unquoted["today_change_pct"] is None
    assert unquoted["pnl_abs"] == 0.0
    assert unquoted["pnl_percent"] == 0.0

    # Verify the integrity gate accepts the recomputed totals without COST_TOTAL/TCV_SUM/TODAY_TOTAL errors.
    report = integrity.check(document=book)
    money_errors = [
        f
        for f in report["findings"]
        if f["code"] in {"COST_TOTAL", "TCV_SUM", "TODAY_TOTAL", "PNL_TOTAL", "PNL_PCT"}
    ]
    assert money_errors == [], money_errors
