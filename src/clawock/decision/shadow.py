#!/usr/bin/env python3
"""Cash-and-inventory shadow portfolio replay.

This module is deliberately independent from ``decision_v2.compute_money_impact``.

It lives under ``decision`` rather than ``portfolio`` (#814): the shadow book is
a counterfactual replayed FROM the decision ledger, and reading that ledger from
``portfolio`` was the last edge of a market_data -> portfolio -> decision cycle.
Nothing about it is a property of the real book.
It estimates a policy simulation: start both books from the same reconstructed
cash/inventory state, apply every triggered active decision to one book in strict
session order, leave the buy-and-hold book untouched, and mark both books to the
same canonical unadjusted close on each published point.

The result is a simulation, never a reconstruction of the broker account.
"""
from __future__ import annotations

import json
import math
import argparse
import os
import re
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from clawock.paths import portfolio_path as book_path, sidecar_dir
from clawock.decision import ledger as decision_v2
from clawock import sessions as trading_calendar
from clawock import costs, distributions
from clawock.safe_io import safe_write_text, to_finite_number as _number
from clawock.workspace import workspace_root

SCHEMA_VERSION = 1
ACTIVE_ACTIONS = set(decision_v2.ACTIVE_ACTIONS)
SELL_ACTIONS = set(decision_v2.SELL_ACTIONS)
BUY_ACTIONS = set(decision_v2.ADD_ACTIONS)
EXTERNAL_FLOW_WORDS = ("入金", "deposit", "withdraw", "出金", "transfer")
CORPORATE_ACTION_WORDS = ("dividend", "股息", "派息", "split", "拆股")


def load_leg_config(path: Path | str) -> dict[str, dict[str, str]]:
    """Load the instance-owned decision-leg to ledger-book mapping."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    configured = payload.get("shadow_books")
    if not isinstance(configured, dict) or not configured:
        raise ValueError("portfolio derivation config needs non-empty shadow_books")
    result = {}
    required = {"portfolio_key", "currency", "cash_key", "market"}
    for leg, raw in configured.items():
        if not isinstance(leg, str) or not leg or not isinstance(raw, dict):
            raise ValueError("shadow_books entries must map a decision leg to an object")
        missing = required - raw.keys()
        if missing:
            raise ValueError(
                f"shadow_books.{leg} missing: {', '.join(sorted(missing))}")
        values = {key: raw[key] for key in required}
        if any(not isinstance(value, str) or not value.strip()
               for value in values.values()):
            raise ValueError(f"shadow_books.{leg} values must be non-empty strings")
        values["market"] = values["market"].lower()
        if values["market"] not in trading_calendar.MARKET_TZ:
            raise ValueError(
                f"shadow_books.{leg}.market unsupported: {values['market']}")
        result[leg] = values
    return result


def _leg_cfg(
    portfolio: dict,
    leg: str,
    leg_config: dict[str, dict[str, str]] | None,
) -> dict[str, str]:
    """Resolve one leg without compiling an instance's book names into core."""
    if leg_config is not None:
        try:
            configured = leg_config[leg]
        except KeyError as exc:
            raise ValueError(f"decision leg {leg!r} has no shadow-book mapping") from exc
        book = (portfolio.get("portfolios") or {}).get(
            configured["portfolio_key"])
        if not isinstance(book, dict):
            raise ValueError(
                f"shadow book {configured['portfolio_key']!r} for {leg!r} is missing")
        ledger_currency = book.get("currency")
        if ledger_currency and ledger_currency != configured["currency"]:
            raise ValueError(
                f"shadow book currency mismatch for {leg!r}: "
                f"{ledger_currency!r} != {configured['currency']!r}")
        return configured

    # A portable caller may declare the mapping in its ledger instead of using
    # the KCNyu instance's sidecar configuration.
    for portfolio_key, book in (portfolio.get("portfolios") or {}).items():
        if not isinstance(book, dict) or book.get("decision_leg") != leg:
            continue
        currency = book.get("currency")
        market = book.get("market")
        cash_key = book.get("cash_key")
        if not cash_key and isinstance(currency, str) and currency:
            cash_key = f"cash_{currency.lower()}"
        if not all(isinstance(value, str) and value for value in (
                portfolio_key, currency, cash_key, market)):
            break
        market = market.lower()
        if market not in trading_calendar.MARKET_TZ:
            raise ValueError(f"portfolio market unsupported: {market}")
        return {
            "portfolio_key": portfolio_key,
            "currency": currency,
            "cash_key": cash_key,
            "market": market,
        }
    raise ValueError(
        f"decision leg {leg!r} is not declared by the portfolio or configuration")


def resolve_leg_config(
    portfolio: dict,
    decisions: list[dict],
    configured: dict[str, dict[str, str]] | None = None,
) -> dict[str, dict[str, str]]:
    """Return mappings for every authored decision leg, preserving ledger order."""
    legs = []
    for decision in decisions:
        leg = decision.get("leg")
        if isinstance(leg, str) and leg and leg not in legs:
            legs.append(leg)
    if configured is not None:
        # Ignore configured books that have no decisions, matching the old
        # behavior where a leg without an active decision emitted no curve.
        resolved = {leg: _leg_cfg(portfolio, leg, configured) for leg in legs}
    else:
        resolved = {leg: _leg_cfg(portfolio, leg, None) for leg in legs}
    currencies = [cfg["currency"] for cfg in resolved.values()]
    if len(currencies) != len(set(currencies)):
        raise ValueError("shadow-book currencies must be unique output keys")
    return resolved


def _shares(value) -> int | None:
    number = _number(value)
    if number is None:
        return None
    return max(0, int(math.floor(number + 1e-9)))


def _holding_map(
    portfolio: dict,
    leg: str,
    leg_config: dict[str, dict[str, str]] | None = None,
) -> dict[str, dict]:
    cfg = _leg_cfg(portfolio, leg, leg_config)
    holdings = (
        ((portfolio.get("portfolios") or {}).get(cfg["portfolio_key"]) or {})
        .get("holdings") or []
    )
    return {
        str(row.get("ticker") or row.get("code") or ""): row
        for row in holdings
        if row.get("ticker") or row.get("code")
    }


def _lot_size(
    portfolio: dict,
    leg: str,
    ticker: str,
    leg_config: dict[str, dict[str, str]] | None = None,
) -> int:
    raw = (_holding_map(portfolio, leg, leg_config).get(ticker) or {}).get("lot_size")
    lot = _shares(raw)
    return lot if lot and lot > 0 else 1


def _trade_rows(
    portfolio: dict,
    leg: str,
    leg_config: dict[str, dict[str, str]] | None = None,
) -> list[dict]:
    rows = []
    for ticker, holding in _holding_map(portfolio, leg, leg_config).items():
        # Non-object rows are named by `integrity` (LEDGER_ROW_INVALID, #2273).
        for ordinal, trade in enumerate(
                row for row in (holding.get("trades") or []) if isinstance(row, dict)):
            row = dict(trade)
            row["ticker"] = ticker
            row["_ordinal"] = ordinal
            rows.append(row)
    return rows


def _cash_adjustments(
    portfolio: dict,
    leg: str,
    leg_config: dict[str, dict[str, str]] | None = None,
) -> list[dict]:
    cfg = _leg_cfg(portfolio, leg, leg_config)
    book = ((portfolio.get("portfolios") or {}).get(cfg["portfolio_key"]) or {})
    rows = []
    for ordinal, adjustment in enumerate(
            row for row in (book.get("cash_adjustments") or []) if isinstance(row, dict)):
        amount = _number(adjustment.get("amount"))
        day = str(adjustment.get("date") or "")
        if amount is None or not day:
            continue
        note = str(adjustment.get("note") or "")
        lowered = note.lower()
        kind = (
            "corporate_action"
            if any(word in lowered for word in CORPORATE_ACTION_WORDS)
            else "external_flow"
            if any(word in lowered for word in EXTERNAL_FLOW_WORDS)
            else "unclassified"
        )
        rows.append({
            "date": day,
            "amount": amount,
            "note": note,
            "kind": kind,
            "_ordinal": ordinal,
        })
    return rows


def reconstruct_initial_book(
    portfolio: dict,
    leg: str,
    start_date: str,
    leg_config: dict[str, dict[str, str]] | None = None,
) -> dict:
    """Reverse the actual ledger from today's state to just before ``start_date``.

    Actual post-start trades are used only to recover the seed. They are not
    replayed into either comparison book after the simulation starts.
    """
    cfg = _leg_cfg(portfolio, leg, leg_config)
    holdings = _holding_map(portfolio, leg, leg_config)
    inventory = {
        ticker: _shares(row.get("shares")) or 0
        for ticker, row in holdings.items()
    }
    book = ((portfolio.get("portfolios") or {}).get(cfg["portfolio_key"]) or {})
    cash = _number(book.get(cfg["cash_key"]))
    cash_known = cash is not None
    cash = cash or 0.0

    reversed_trades = 0
    for trade in _trade_rows(portfolio, leg, leg_config):
        if str(trade.get("date") or "") < start_date:
            continue
        ticker = trade["ticker"]
        qty = _shares(trade.get("shares"))
        price = _number(trade.get("price"))
        direction = str(trade.get("action") or "").lower()
        if not qty:
            continue
        if direction == "buy":
            inventory[ticker] = inventory.get(ticker, 0) - qty
            if price is not None:
                cash += qty * price
        elif direction == "sell":
            inventory[ticker] = inventory.get(ticker, 0) + qty
            if price is not None:
                cash -= qty * price
        else:
            continue
        reversed_trades += 1

    reversed_adjustments = 0
    for adjustment in _cash_adjustments(portfolio, leg, leg_config):
        if adjustment["date"] >= start_date:
            cash -= adjustment["amount"]
            reversed_adjustments += 1

    negative_reconstruction = {
        ticker: qty for ticker, qty in inventory.items() if qty < 0
    }
    inventory = {
        ticker: qty for ticker, qty in inventory.items() if qty > 0
    }
    return {
        "cash": round(cash, 6),
        "cash_known": cash_known,
        "inventory": inventory,
        "source": "portfolio.json reversed through holdings[].trades and cash_adjustments",
        "reversed_trades": reversed_trades,
        "reversed_adjustments": reversed_adjustments,
        "negative_inventory_reconstruction": negative_reconstruction,
    }


def _event_session(decision: dict) -> str | None:
    evaluation = decision.get("evaluation") or {}
    return evaluation.get("trigger_session") or decision.get("plan_date")


def _active_triggered(decisions: list[dict], leg: str) -> list[tuple[int, dict]]:
    rows = []
    for ordinal, decision in enumerate(decisions):
        evaluation = decision.get("evaluation") or {}
        if (
            decision.get("leg") == leg
            and decision.get("action") in ACTIVE_ACTIONS
            and evaluation.get("triggered") is True
            and _event_session(decision)
        ):
            rows.append((ordinal, decision))
    return rows


def _fill_for(
    decision: dict,
    matched: dict[str, dict],
    bar_loader: Callable[[str, str], dict | None],
) -> dict | None:
    actual = matched.get(decision.get("decision_id"))
    if actual:
        price = _number(actual.get("price"))
        if price and price > 0:
            return {
                "price": price,
                "type": "real_trade",
                "model": "real_portfolio_trade",
                "assumed": False,
            }
    evaluation = decision.get("evaluation") or {}
    price = _number(evaluation.get("execution_price"))
    if price and price > 0:
        return {
            "price": price,
            "type": "ohlc_assumption",
            "model": evaluation.get("fill_model") or "daily_ohlc_trigger",
            "assumed": True,
        }
    session = _event_session(decision)
    raw = bar_loader(str(decision.get("ticker") or ""), str(session or ""))
    close = _number((raw or {}).get("close"))
    if close and close > 0:
        return {
            "price": close,
            "type": "canonical_close_fallback",
            "model": "same_session_canonical_close",
            "assumed": True,
        }
    return None


def _requested_shares(
    decision: dict,
    inventory: dict[str, int],
    cash: float,
    price: float,
    lot: int,
) -> int:
    size = decision.get("size") or {}
    authored = _shares(size.get("shares"))
    if authored is not None:
        return authored
    pct = _number(size.get("pct"))
    if pct is None or pct <= 0:
        return 0
    pct = min(pct, 100.0)
    ticker = str(decision.get("ticker") or "")
    if decision.get("action") in SELL_ACTIONS:
        raw = inventory.get(ticker, 0) * pct / 100
    else:
        raw = cash * pct / 100 / price
    return int(math.floor(raw / lot)) * lot


def _leg_provenance(decision: dict) -> dict:
    """The two labels a fill needs to be attributable back to a rule.

    Without them a leg is an anonymous cash movement: the sidecar could say the
    plan beat buy-and-hold but not which kind of decision did it. `driven_by` is
    the canonical strategy label (`risk_rule` for disciplinary rebalancing);
    `execution_status` is whether the real book actually followed.

    `decision_id` is deliberately not published here. Visitors download this
    sidecar, it measured 7KB across ~200 legs, and nothing reads it — the same
    argument that removed 27KB of consumer-less calibrator state from the
    dashboard payload.
    """
    return {
        "driven_by": str(decision.get("driven_by") or "unknown"),
        "execution_status": str(
            (decision.get("execution") or {}).get("status") or "unknown"),
    }


def _execute_sell(
    state: dict,
    decision: dict,
    fill: dict,
    portfolio: dict,
    leg_config: dict[str, dict[str, str]] | None = None,
) -> dict:
    ticker = str(decision.get("ticker") or "")
    inventory = state["inventory"]
    available = inventory.get(ticker, 0)
    lot = _lot_size(portfolio, decision["leg"], ticker, leg_config)
    requested = _requested_shares(
        decision, inventory, state["cash"], fill["price"], lot)
    qty = min(requested, available)
    qty = int(math.floor(qty / lot)) * lot
    if qty <= 0:
        return {
            "ticker": ticker, "direction": "sell", "requested_shares": requested,
            "filled_shares": 0, "price": fill["price"], "status": "skipped_no_inventory",
            "fill_type": fill["type"], "fill_model": fill["model"],
            **_leg_provenance(decision),
        }
    inventory[ticker] = available - qty
    state["cash"] += qty * fill["price"]
    return {
        "ticker": ticker, "direction": "sell", "requested_shares": requested,
        "filled_shares": qty, "price": fill["price"], "notional": round(qty * fill["price"], 6),
        "status": "filled" if qty == requested else "partial_inventory_cap",
        "fill_type": fill["type"], "fill_model": fill["model"],
        **_leg_provenance(decision),
    }


def _execute_buy(
    state: dict,
    decision: dict,
    fill: dict,
    portfolio: dict,
    budget: float | None = None,
    leg_config: dict[str, dict[str, str]] | None = None,
) -> dict:
    ticker = str(decision.get("ticker") or "")
    inventory = state["inventory"]
    lot = _lot_size(portfolio, decision["leg"], ticker, leg_config)
    available_cash = state["cash"] if budget is None else min(state["cash"], budget)
    requested = _requested_shares(
        decision, inventory, available_cash, fill["price"], lot)
    affordable = int(math.floor(available_cash / fill["price"] / lot)) * lot
    qty = min(requested, affordable)
    if qty <= 0:
        return {
            "ticker": ticker, "direction": "buy", "requested_shares": requested,
            "filled_shares": 0, "price": fill["price"], "status": "skipped_no_cash",
            "fill_type": fill["type"], "fill_model": fill["model"],
            **_leg_provenance(decision),
        }
    cost = qty * fill["price"]
    state["cash"] -= cost
    inventory[ticker] = inventory.get(ticker, 0) + qty
    return {
        "ticker": ticker, "direction": "buy", "requested_shares": requested,
        "filled_shares": qty, "price": fill["price"], "notional": round(cost, 6),
        "status": "filled" if qty == requested else "partial_cash_cap",
        "fill_type": fill["type"], "fill_model": fill["model"],
        **_leg_provenance(decision),
    }


def _unfilled_leg(row: dict) -> dict:
    """The record of a leg that had no fill price; it still counts as skipped."""
    return {
        "ticker": row.get("ticker"),
        "direction": "sell" if row.get("action") in SELL_ACTIONS else "buy",
        "requested_shares": _shares((row.get("size") or {}).get("shares")),
        "filled_shares": 0,
        "status": "skipped_no_fill_price",
        "fill_type": "missing",
        "fill_model": "none",
        **_leg_provenance(row),
    }


def _execute_swap_group(
    state: dict,
    rows: list[dict],
    fills: dict[str, dict],
    portfolio: dict,
    leg_config: dict[str, dict[str, str]] | None = None,
) -> list[dict]:
    """Sell first, then spend only that group's proceeds on its buy leg(s)."""
    legs = []
    cash_before = state["cash"]
    sell_rows = [row for row in rows if row.get("action") in SELL_ACTIONS]
    buy_rows = [row for row in rows if row.get("action") in BUY_ACTIONS]
    # A leg without a fill price is recorded as skipped, exactly as outside a
    # swap. Dropping it took it out of fill_rate's denominator, so a swap whose
    # buy half never executed reported full coverage (#1908).
    for decision in sell_rows:
        fill = fills.get(decision.get("decision_id"))
        legs.append(_execute_sell(
            state, decision, fill, portfolio, leg_config=leg_config)
            if fill else _unfilled_leg(decision))
    proceeds = max(0.0, state["cash"] - cash_before)
    remaining = proceeds
    for index, decision in enumerate(buy_rows):
        fill = fills.get(decision.get("decision_id"))
        if not fill:
            legs.append(_unfilled_leg(decision))
            continue
        # One target receives all proceeds. Multiple targets divide the still
        # available swap pot evenly; they never borrow the pre-existing cash.
        targets_left = len(buy_rows) - index
        budget = remaining if targets_left == 1 else remaining / targets_left
        leg = _execute_buy(
            state, decision, fill, portfolio, budget=budget,
            leg_config=leg_config)
        legs.append(leg)
        remaining -= _number(leg.get("notional")) or 0.0
    return legs


def _apply_external_flow(state: dict, amount: float) -> None:
    state["cash"] += amount


def _mark(
    state: dict,
    day: str,
    bar_loader: Callable[[str, str], dict | None],
) -> tuple[float | None, list[str]]:
    value = state["cash"]
    missing = []
    for ticker, qty in state["inventory"].items():
        if qty <= 0:
            continue
        close = _number((bar_loader(ticker, day) or {}).get("close"))
        if close is None or close <= 0:
            missing.append(ticker)
            continue
        value += qty * close
    return (None if missing else round(value, 6), missing)


def _market_as_of_date(as_of: str | None, market: str) -> str | None:
    """Convert a build timestamp to the leg's local market date."""
    if not as_of:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of):
        return as_of
    parsed = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(ZoneInfo(trading_calendar.MARKET_TZ[market]))
    return parsed.date().isoformat()


def _expected_trading_dates(
    market: str,
    start_date: str,
    end_date: str,
) -> list[str]:
    """Return every calendar-expected session, independent of bar availability."""
    current = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    dates = []
    while current <= end:
        if trading_calendar.is_trading_day(market, current):
            dates.append(current.isoformat())
        current += timedelta(days=1)
    return dates


def attribute_fills(events: list[dict], final_prices: dict[str, float]) -> dict:
    """Split the policy-vs-buy-and-hold gap into per-fill contributions.

    Both books start from the same seed and only the followed book trades, so
    the final gap is exactly the sum of what each fill did to it. For a fill of
    `q` shares against a final mark `P`:

        buy   →  q·P − notional   (paid `notional`, holds shares worth q·P)
        sell  →  notional − q·P   (banked `notional`, gave up q·P of stock)

    External cash flows are applied to both books and cancel; every traded
    ticker is still held by one of the two books at the end, so it always has a
    final mark. That makes this an identity, not an estimate — which is the
    whole point. `identity.residual` is published rather than absorbed: a
    non-zero residual means the simulation and this decomposition disagree, and
    that is information, not a rounding nuisance.

    Arithmetic only — no LLM, no re-simulation — so every number here is
    reproducible from the sidecar it ships in.

    Args:
        events: the `events` list from `simulate_leg`.
        final_prices: `{ticker: close}` on the final published mark date.

    Returns:
        JSON-safe dict of contributions grouped by driver, direction, execution
        status and ticker, plus turnover and the identity check.
    """
    by_driver: dict[str, float] = defaultdict(float)
    by_direction: dict[str, float] = defaultdict(float)
    by_execution: dict[str, float] = defaultdict(float)
    by_ticker: dict[str, dict] = {}
    unpriced: set[str] = set()
    sell_notional = buy_notional = 0.0
    filled_legs = 0
    total = 0.0

    for event in events:
        for leg_fill in event.get("legs") or []:
            qty = leg_fill.get("filled_shares") or 0
            if qty <= 0:
                continue
            ticker = str(leg_fill.get("ticker") or "")
            notional = _number(leg_fill.get("notional")) or 0.0
            filled_legs += 1
            if leg_fill.get("direction") == "sell":
                sell_notional += notional
            else:
                buy_notional += notional

            price = _number(final_prices.get(ticker))
            if price is None or price <= 0:
                # Never guess a mark: an unpriced ticker breaks the identity and
                # must say so instead of contributing a silent zero.
                unpriced.add(ticker)
                continue

            terminal = qty * price
            contribution = (
                notional - terminal if leg_fill.get("direction") == "sell"
                else terminal - notional
            )
            total += contribution
            by_driver[str(leg_fill.get("driven_by") or "unknown")] += contribution
            by_direction[str(leg_fill.get("direction") or "unknown")] += contribution
            by_execution[str(leg_fill.get("execution_status") or "unknown")] += contribution
            row = by_ticker.setdefault(
                ticker, {"ticker": ticker, "contribution": 0.0, "fills": 0,
                         "gross_notional": 0.0})
            row["contribution"] += contribution
            row["fills"] += 1
            row["gross_notional"] += notional

    ranked = sorted(
        ({**row, "contribution": round(row["contribution"], 2),
          "gross_notional": round(row["gross_notional"], 2)}
         for row in by_ticker.values()),
        key=lambda row: -abs(row["contribution"]),
    )
    return {
        "basis": "per-fill contribution to the final gap, marked to the same "
                 "canonical closes both books are marked to",
        "filled_legs": filled_legs,
        "total_contribution": round(total, 2),
        "by_driver": {k: round(v, 2) for k, v in sorted(by_driver.items())},
        "by_direction": {k: round(v, 2) for k, v in sorted(by_direction.items())},
        "by_execution_status": {k: round(v, 2) for k, v in sorted(by_execution.items())},
        "by_ticker": ranked,
        "turnover": {
            "sell_notional": round(sell_notional, 2),
            "buy_notional": round(buy_notional, 2),
            "gross_notional": round(sell_notional + buy_notional, 2),
        },
        "unpriced_tickers": sorted(unpriced),
    }


#: Below this share of legs actually filled, `cumulative_diff` is not a
#: description of the policy — it is a description of 28 of its 266 legs.
MIN_REPRESENTATIVE_FILL_RATE = 0.5


def _coverage_view(curves: dict) -> dict:
    """How much of the policy the simulated curve actually contains.

    `estimand` claims the net value of following EVERY triggered active call.
    When most legs never fill, that sentence is still printed and the number
    beside it means something much narrower. This is the denominator, stated
    where the numerator is.
    """
    filled = skipped = 0
    for result in curves.values():
        counts = (result.get("counts") or {}).get("fill_types") or {}
        for kind, value in counts.items():
            if kind == "skipped":
                skipped += int(value or 0)
            elif not str(kind).startswith("skipped:"):
                filled += int(value or 0)
    total = filled + skipped
    rate = round(filled / total, 4) if total else None
    return {
        "filled_legs": filled,
        "skipped_legs": skipped,
        "fill_rate": rate,
        "minimum_representative_fill_rate": MIN_REPRESENTATIVE_FILL_RATE,
        "representative": bool(
            rate is not None and rate >= MIN_REPRESENTATIVE_FILL_RATE),
    }


def _attribution_identity(attribution: dict, cumulative_diff) -> dict:
    """Does the decomposition reproduce the published gap?

    Tolerance is 1 currency unit: the curve is published rounded to cents and
    every fill contributes its own rounding. Anything larger is a real
    disagreement between the simulation and this decomposition, and it is
    published as `closes: false` rather than quietly rescaled to fit.
    """
    total = attribution.get("total_contribution")
    if cumulative_diff is None or total is None:
        return {"closes": None, "reason": "no published final point"}
    residual = round(float(cumulative_diff) - float(total), 2)
    closes = abs(residual) <= 1.0 and not attribution.get("unpriced_tickers")
    out = {
        "cumulative_diff": round(float(cumulative_diff), 2),
        "sum_of_contributions": round(float(total), 2),
        "residual": residual,
        "tolerance": 1.0,
        "closes": closes,
    }
    if attribution.get("unpriced_tickers"):
        out["reason"] = (
            "traded tickers without a final mark: "
            + ", ".join(attribution["unpriced_tickers"])
        )
    return out


def simulate_leg(
    portfolio: dict,
    decisions: list[dict],
    leg: str,
    *,
    start_date: str | None = None,
    as_of_date: str | None = None,
    bar_loader: Callable[[str, str], dict | None] = decision_v2.bar,
    bar_map_loader: Callable[[str], dict] = decision_v2.load_ticker_bars,
    matched: dict[str, dict] | None = None,
    leg_config: dict[str, dict[str, str]] | None = None,
    cost_model: costs.CostModel | None = None,
    include_idle: bool = False,
) -> dict | None:
    cfg = _leg_cfg(portfolio, leg, leg_config)
    cost_leg = leg
    cost_unavailable_reason = None
    if cost_model is not None and (cost_model.account_commission or cost_model.regulatory_fees):
        # A decision leg is an instance label, not a market/currency tariff.
        # Never apply HKD minimums to an EUR book using the HK calendar.
        market = cfg["market"]
        if cfg["currency"] != {"hk": "HKD", "us": "USD"}.get(market):
            cost_unavailable_reason = "tariff_does_not_cover_book_currency"
            cost_model = None
        else:
            cost_leg = market
    active = _active_triggered(decisions, leg)
    if not active and not (include_idle and start_date):
        return None
    start_date = start_date or min(_event_session(row) for _, row in active)
    seed = reconstruct_initial_book(
        portfolio, leg, start_date, leg_config=leg_config)
    followed = {"cash": float(seed["cash"]), "inventory": deepcopy(seed["inventory"])}
    buy_hold = {"cash": float(seed["cash"]), "inventory": deepcopy(seed["inventory"])}
    matched = matched if matched is not None else decision_v2.match_real_executions(
        decisions, portfolio)

    by_session_group: dict[str, dict[str, list[tuple[int, dict]]]] = defaultdict(
        lambda: defaultdict(list))
    for ordinal, decision in active:
        if _event_session(decision) < start_date:
            continue
        group_id = str(
            decision.get("decision_group_id")
            or decision.get("decision_id")
            or f"ungrouped:{ordinal}"
        )
        by_session_group[_event_session(decision)][group_id].append((ordinal, decision))

    event_tickers = {
        str(decision.get("ticker") or "") for _, decision in active
    }
    tickers = set(seed["inventory"]) | event_tickers
    available_dates = {
        day
        for ticker in tickers
        for day in (bar_map_loader(ticker) or {})
        if day >= start_date
    }
    event_dates = {
        session for session in by_session_group if session >= start_date
    }
    end_date = as_of_date or max(
        available_dates | event_dates | {start_date})
    expected_dates = set(_expected_trading_dates(
        cfg["market"], start_date, end_date))
    # Event sessions remain replayable for backward compatibility with already
    # authored ledgers, but only calendar-expected sessions count toward mark
    # coverage.  Future events beyond the build's as-of date are never replayed.
    dates = sorted(expected_dates | {
        session for session in event_dates if session <= end_date
    })

    adjustments_by_date = defaultdict(list)
    ignored_corporate_actions = []
    for adjustment in _cash_adjustments(portfolio, leg, leg_config):
        if adjustment["date"] < start_date:
            continue
        if adjustment["kind"] == "corporate_action":
            ignored_corporate_actions.append(adjustment)
        elif adjustment["kind"] in {"external_flow", "unclassified"}:
            adjustments_by_date[adjustment["date"]].append(adjustment)

    events = []
    fill_counts = Counter()
    unpaired_swap_like = 0
    swap_pattern = re.compile(r"(?:换仓|全换|换1x|换 1x|→)")
    for day in dates:
        for adjustment in adjustments_by_date.get(day, []):
            _apply_external_flow(followed, adjustment["amount"])
            _apply_external_flow(buy_hold, adjustment["amount"])

        groups = by_session_group.get(day) or {}
        ordered_groups = sorted(
            groups.items(),
            key=lambda item: min(ordinal for ordinal, _ in item[1]),
        )
        for group_id, indexed_rows in ordered_groups:
            indexed_rows.sort(
                key=lambda item: (
                    item[1].get("created_at") or "",
                    item[0],
                )
            )
            rows = [row for _, row in indexed_rows]
            fills = {
                row.get("decision_id"): _fill_for(row, matched, bar_loader)
                for row in rows
            }
            has_sell = any(row.get("action") in SELL_ACTIONS for row in rows)
            has_buy = any(row.get("action") in BUY_ACTIONS for row in rows)
            paired_swap = has_sell and has_buy
            if paired_swap:
                legs = _execute_swap_group(
                    followed, rows, fills, portfolio, leg_config=leg_config)
            else:
                legs = []
                for row in rows:
                    fill = fills.get(row.get("decision_id"))
                    if not fill:
                        legs.append(_unfilled_leg(row))
                        continue
                    if row.get("action") in SELL_ACTIONS:
                        legs.append(_execute_sell(
                            followed, row, fill, portfolio,
                            leg_config=leg_config))
                    else:
                        legs.append(_execute_buy(
                            followed, row, fill, portfolio,
                            leg_config=leg_config))
                if any(
                    swap_pattern.search(
                        " ".join([
                            str(row.get("rationale") or ""),
                            str((row.get("size") or {}).get("note") or ""),
                        ])
                    )
                    for row in rows
                ):
                    unpaired_swap_like += 1

            for leg_fill in legs:
                if leg_fill.get("filled_shares", 0) > 0:
                    fill_counts[leg_fill.get("fill_type") or "missing"] += 1
                else:
                    # Keep the reason. Every leg already carries one
                    # (`skipped_no_fill_price` / `_no_inventory` / `_no_cash`),
                    # and collapsing them into a single bucket is what made 238
                    # skips unreadable: a missing bar is a DATA problem, no cash
                    # is the simulation's own accounting, and no inventory means
                    # the policy sold something it never held. Three different
                    # answers to "why is coverage 10%", reported as one number.
                    fill_counts["skipped"] += 1
                    reason = str(leg_fill.get("status") or "skipped_unknown")
                    fill_counts[f"skipped:{reason}"] += 1
            filled_legs = sum(leg_fill.get("filled_shares", 0) > 0 for leg_fill in legs)
            events.append({
                "date": day,
                "decision_group_id": group_id,
                "kind": "paired_swap" if paired_swap else "decision_group",
                "simulated": True,
                "execution_statuses": sorted({
                    str((row.get("execution") or {}).get("status") or "unknown")
                    for row in rows
                }),
                "status": (
                    "filled" if filled_legs == len(legs) and legs
                    else "partial" if filled_legs
                    else "skipped"
                ),
                "legs": legs,
            })

        followed_value, followed_missing = _mark(followed, day, bar_loader)
        baseline_value, baseline_missing = _mark(buy_hold, day, bar_loader)
        if followed_value is None or baseline_value is None:
            continue
        # A point is written only when both books use exact same-date closes.
        yield_point = {
            "date": day,
            "followed_sim": round(followed_value, 2),
            "buy_and_hold": round(baseline_value, 2),
            "cumulative_diff": round(followed_value - baseline_value, 2),
            **({"followed_cash": round(followed["cash"], 2)} if include_idle else {}),
        }
        if events and events[-1]["date"] == day:
            events[-1]["mark"] = yield_point

    # Re-mark in a simple second pass to keep the curve independent from event
    # serialization details and to include quiet sessions.
    events_by_date = defaultdict(list)
    for event in events:
        events_by_date[event["date"]].append(event)

    def _replay(model=None):
        """The second pass. Run once gross and once net.

        The two runs end exactly `total_charged` apart, and that is a property
        of this simulator rather than a shortcut taken here: quantities are
        decided in the *first* pass, against a cash budget that knows nothing
        about fees, and this pass only replays them. So a fee removes cash and
        never removes a share, which is the second-order effect a real book
        would feel — a smaller fill when the cash cap binds — and which is not
        modelled. `net.limitation` says so in the payload.

        It is still a replay rather than a subtraction on the final number,
        because the *curve* has to be right at every point, not only at the end.
        """
        followed = {"cash": float(seed["cash"]),
                    "inventory": deepcopy(seed["inventory"])}
        buy_hold = {"cash": float(seed["cash"]),
                    "inventory": deepcopy(seed["inventory"])}
        curve = []
        missing_marks = []
        charged = []
        for day in dates:
            for adjustment in adjustments_by_date.get(day, []):
                _apply_external_flow(followed, adjustment["amount"])
                _apply_external_flow(buy_hold, adjustment["amount"])
            for event in events_by_date.get(day, []):
                for leg_fill in event["legs"]:
                    qty = leg_fill.get("filled_shares") or 0
                    if qty <= 0:
                        continue
                    ticker = leg_fill["ticker"]
                    notional = _number(leg_fill.get("notional")) or 0.0
                    if leg_fill["direction"] == "sell":
                        followed["inventory"][ticker] = max(
                            0, followed["inventory"].get(ticker, 0) - qty)
                        followed["cash"] += notional
                    else:
                        followed["inventory"][ticker] = (
                            followed["inventory"].get(ticker, 0) + qty)
                        followed["cash"] -= notional
                    if model is None:
                        continue
                    # Charged on both sides. A sell pays the same spread and the
                    # same commission a buy does, and a net curve that only
                    # haircuts entries is half a haircut.
                    charge = costs.trade_cost(
                        notional, cost_leg, day, bar_map_loader(ticker) or {}, model,
                        direction=leg_fill["direction"], ticker=ticker, shares=qty)
                    followed["cash"] -= charge["total"]
                    charged.append({
                        "date": day, "ticker": ticker,
                        "direction": leg_fill["direction"],
                        "notional": round(notional, 2), **charge})
            followed_value, followed_missing = _mark(followed, day, bar_loader)
            baseline_value, baseline_missing = _mark(buy_hold, day, bar_loader)
            missing = sorted(set(followed_missing) | set(baseline_missing))
            if missing:
                if day in expected_dates:
                    required = {
                        ticker
                        for state in (followed, buy_hold)
                        for ticker, qty in state["inventory"].items()
                        if qty > 0
                    }
                    available = {
                        ticker for ticker in required
                        if (_number((bar_loader(ticker, day) or {}).get("close")) or 0) > 0
                    }
                    reason = "no_bar" if required and not available else "partial_coverage"
                    missing_marks.append({
                        "date": day,
                        "reason": reason,
                        "tickers": missing,
                    })
                    curve.append({
                        "date": day,
                        "followed_sim": None,
                        "buy_and_hold": None,
                        "cumulative_diff": None,
                        "gap_reason": reason,
                    })
                continue
            curve.append({
                "date": day,
                "followed_sim": round(followed_value, 2),
                "buy_and_hold": round(baseline_value, 2),
                "cumulative_diff": round(followed_value - baseline_value, 2),
            **({"followed_cash": round(followed["cash"], 2)} if include_idle else {}),
            })
        return curve, missing_marks, charged

    curve, missing_marks, _ = _replay()
    # The same replay with the pre-registered haircut deducted at each fill.
    # Published beside the gross curve, never instead of it: the gross number is
    # the one every earlier claim was made with, and two curves that can be
    # compared are worth more than one that quietly changed meaning.
    net_curve, _, charges = _replay(cost_model) if cost_model is not None else (
        [], [], [])

    published = [
        point for point in curve if point.get("cumulative_diff") is not None
    ]
    final_point = published[-1] if published else None
    final_diff = final_point["cumulative_diff"] if final_point else None

    # Attribution marks every fill to the same closes the final curve point uses,
    # so the buckets and the headline number cannot drift apart.
    traded_tickers = {
        str(leg_fill.get("ticker") or "")
        for event in events
        for leg_fill in event.get("legs") or []
        if (leg_fill.get("filled_shares") or 0) > 0
    }
    final_prices = {}
    if final_point:
        for ticker in traded_tickers:
            close = _number((bar_loader(ticker, final_point["date"]) or {}).get("close"))
            if close is not None:
                final_prices[ticker] = close
    attribution = attribute_fills(events, final_prices)
    attribution["as_of"] = final_point["date"] if final_point else None
    attribution["identity"] = _attribution_identity(attribution, final_diff)

    net_published = [
        point for point in net_curve if point.get("cumulative_diff") is not None
    ]
    net_final = net_published[-1] if net_published else None

    return {
        "leg": leg,
        "currency": cfg["currency"],
        "cost_unavailable_reason": cost_unavailable_reason,
        "start_date": start_date,
        "end_date": final_point["date"] if final_point else None,
        "initial": seed,
        "curve": curve,
        "cumulative_diff": final_diff,
        # Gross above, net beside it. `curve` and `cumulative_diff` keep the
        # meaning every earlier claim was made with; `net` is the same replay
        # with the pre-registered haircut deducted at each fill, so the haircut
        # lands on the right date rather than only on the final number.
        "net": {
            "curve": net_curve,
            "cumulative_diff": (net_final["cumulative_diff"] if net_final else None),
            "followed_sim": (net_final["followed_sim"] if net_final else None),
            "charges": charges,
            "total_charged": round(sum(row["total"] for row in charges), 2),
            "charged_legs": len(charges),
            "assumptions": cost_model.as_dict() if cost_model else None,
            "reading": ("`curve` is gross. This is the same policy paying the "
                        "scenario commission, applicable tax/regulatory fees and "
                        "half-spread on every filled leg; account facts, sourced "
                        "tariffs and assumptions are distinguished above."),
            "limitation": ("fill quantities are decided before fees are known, "
                           "so a fee removes cash and never a share: the two "
                           "books end exactly total_charged apart, and the "
                           "smaller fill a real cash cap would have forced is "
                           "not modelled"),
        } if cost_model is not None else None,
        "attribution": attribution,
        "final": {
            "followed_sim": final_point["followed_sim"] if final_point else None,
            "buy_and_hold": final_point["buy_and_hold"] if final_point else None,
        },
        "events": events,
        "counts": {
            "triggered_active_decisions": len(active),
            "decision_groups": len(events),
            "paired_swap_groups": sum(event["kind"] == "paired_swap" for event in events),
            "unpaired_swap_like_groups": unpaired_swap_like,
            "fill_types": {
                "real_trade": fill_counts["real_trade"],
                "ohlc_assumption": fill_counts["ohlc_assumption"],
                "canonical_close_fallback": fill_counts["canonical_close_fallback"],
                "skipped": fill_counts["skipped"],
                # Why each skip happened. A hand-listed projection is what hid
                # them: the loop had the reason and this dict dropped it, so
                # "238 skipped" could not be read as data gap vs simulation
                # accounting vs a policy selling what it never held.
                **{
                    key: value for key, value in sorted(fill_counts.items())
                    if str(key).startswith("skipped:")
                },
            },
        },
        "mark_coverage": {
            "expected_sessions": len(expected_dates),
            "published_points": len(published),
            "skipped_dates": missing_marks,
            "rule": "publish only when both books can be marked to exact same-date canonical closes",
        },
        "corporate_actions": {
            "applied": [],
            "ignored_detected_cash_adjustments": ignored_corporate_actions,
        },
    }


def build_shadow_portfolio(
    portfolio: dict,
    decisions: list[dict],
    *,
    as_of: str | None = None,
    start_dates: dict[str, str] | None = None,
    bar_loader: Callable[[str, str], dict | None] = decision_v2.bar,
    bar_map_loader: Callable[[str], dict] = decision_v2.load_ticker_bars,
    matched: dict[str, dict] | None = None,
    leg_config: dict[str, dict[str, str]] | None = None,
    cost_model: costs.CostModel | None = None,
    include_idle: bool = False,
) -> dict:
    """Build native-currency curves without adding unlike currencies."""
    as_of = as_of or datetime.now().astimezone().isoformat(timespec="seconds")
    if cost_model is None:
        # Loaded rather than defaulted in the signature so the pre-registered
        # file is what runs, and a checkout without it degrades to gross-only
        # rather than to a silently different assumption.
        try:
            cost_model = costs.CostModel.load()
        except (OSError, ValueError):
            cost_model = None
    matched = matched if matched is not None else decision_v2.match_real_executions(
        decisions, portfolio)
    selection = decisions
    if include_idle:
        idle_legs = (list(leg_config) if leg_config else [
            book.get("decision_leg") for book in portfolio.get("portfolios", {}).values()
            if book.get("decision_leg")])
        selection = [*decisions, *({"leg": leg} for leg in idle_legs)]
    configured = resolve_leg_config(portfolio, selection, leg_config)
    curves = {}
    for leg, cfg in configured.items():
        result = simulate_leg(
            portfolio,
            decisions,
            leg,
            start_date=(start_dates or {}).get(leg),
            as_of_date=_market_as_of_date(as_of, cfg["market"]),
            bar_loader=bar_loader,
            bar_map_loader=bar_map_loader,
            matched=matched,
            leg_config=configured,
            cost_model=cost_model,
            include_idle=include_idle,
        )
        if result:
            curves[result["currency"]] = result
    return {
        "schema_version": SCHEMA_VERSION,
        "as_of": as_of,
        "label": "模拟·非实盘",
        "estimand": (
            "跟随全部已触发主动建议的政策模拟净值，相对同起点、同日收盘计价的"
            "买入持有基线；累计差为模拟 timing alpha（毛，不含成本）。"
            "net_cumulative_diff 是同一条回放扣掉 cost_assumptions 里"
            "账户情景佣金、适用税费与半点差后的同一个量；未覆盖币种净值不可用。"
        ),
        "curves": curves,
        "cumulative_diff": {
            currency: result["cumulative_diff"]
            for currency, result in curves.items()
        },
        # The same headline after the pre-registered haircut. Beside the gross
        # figure, in the same object, for the reason `coverage` is: the reader
        # who takes `cumulative_diff` for "what following the advice is worth"
        # is exactly the reader who will not go looking for the cost assumption.
        "net_cumulative_diff": {
            currency: (result.get("net") or {}).get("cumulative_diff")
            for currency, result in curves.items()
        },
        "cost_assumptions": cost_model.as_dict() if cost_model else None,
        # In the SAME object as the number it qualifies, because the reader who
        # takes `cumulative_diff` for "what following the advice is worth" is
        # exactly the reader who will not go looking for a denominator in
        # `fill_counts`. Measured 2026-08-26: HK$24,548 rested on 28 filled legs
        # against 238 skipped — 10.5% — and nothing beside the number said so.
        "coverage": _coverage_view(curves),
        "fill_counts": {
            kind: sum(
                (result["counts"]["fill_types"] or {}).get(kind, 0)
                for result in curves.values()
            )
            for kind in sorted(
                {
                    key
                    for result in curves.values()
                    for key in (result["counts"]["fill_types"] or {})
                }
                | {"real_trade", "ohlc_assumption",
                   "canonical_close_fallback", "skipped"}
            )
        },
        "fx_policy": {
            "combined_curve": False,
            "reason": (
                f"native currencies stay separate ({', '.join(curves) or 'none'}); "
                "no naked cross-currency addition"
            ),
            "daily_fx_required_for_combination": True,
            "today_fx_for_history_forbidden": True,
        },
        "methodology": {
            "books": (
                f"{len(configured)} independent cash+inventory ledgers with "
                "identical reconstruction rules"
            ),
            "action_scope": "every triggered active decision, including execution.status=not_followed",
            "ordering": "trigger session, then authored created_at, then ledger order",
            "constraints": "sell capped by live inventory; buy capped by live cash; prior legs mutate the next leg",
            "swaps": (
                "sell+buy rows sharing decision_group_id are one paired group; only sale proceeds "
                "fund the target and target shares are price/lot-derived"
            ),
            "fills": (
                "strict unique portfolio trade when available; otherwise evaluation.execution_price "
                "OHLC assumption; otherwise same-session canonical close"
            ),
            "marks": "both books marked on the same date using exact canonical raw close",
            "baseline": "same initial holdings and cash, no strategy actions",
            "external_flows": "identified deposits/withdrawals applied equally to both books",
            "right_censoring": (
                "mark-to-latest-bar: older suggestions have longer observation windows; "
                "published points are frozen to each bar date, while future builds append/recompute "
                "only from canonical dated inputs"
            ),
        },
        "pending_splits": distributions.pending(
            portfolio.get("portfolios", {}), through=as_of[:10],
            extra=(d.get("ticker") for d in decisions)),
        "limitations": [
            (
                "Policy simulation, not broker performance: unexecuted advice is intentionally "
                "simulated and must never be described as live/real-account alpha."
            ),
            (
                "Canonical bars are unadjusted. Tencent split/dividend observations are partial and "
                "unapplied; detected dividend-like cash adjustments are disclosed but not allocated "
                "to simulated share counts, so the long-hold baseline may be biased."
            ),
            (
                "Initial state is reconstructed backward from portfolio.json trades/cash adjustments; "
                "missing trades, fees, taxes or unclassified cash flows can bias both books."
            ),
            (
                "Daily OHLC cannot recover intraday ordering. Same-session groups follow authored "
                "created_at/ledger order; only a shared decision_group_id creates a paired swap."
            ),
            (
                "Current historical rows without a shared swap decision_group_id are not inferred "
                "from prose and remain independent cash-constrained actions."
            ),
            (
                "Native currencies stay separate. A combined curve would require point-in-time daily FX, "
                "which this sidecar deliberately does not synthesize."
            ),
        ],
    }


def write_shadow_portfolio(
    portfolio: dict,
    decisions: list[dict],
    out_path: Path | str,
    **kwargs,
) -> dict:
    result = build_shadow_portfolio(portfolio, decisions, **kwargs)
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_write_text(
        str(path), json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return result


def main(argv=None) -> int:
    workspace = workspace_root()
    parser = argparse.ArgumentParser(prog="clawock shadow")
    parser.add_argument("--path", type=Path, default=book_path(workspace))
    parser.add_argument(
        "--config", type=Path,
        default=workspace / "config" / "portfolio-derivations.json")
    parser.add_argument(
        "--decisions", type=Path,
        default=workspace / "memory" / "decisions.jsonl")
    parser.add_argument(
        "--out", type=Path,
        default=sidecar_dir(workspace) / "shadow_portfolio.json")
    args = parser.parse_args(argv)
    portfolio_path = args.path
    if not portfolio_path.exists():
        raise SystemExit("portfolio.json missing")
    portfolio = json.loads(portfolio_path.read_text(encoding="utf-8"))
    decisions = decision_v2.load_decisions(args.decisions)
    decision_v2.settle_decisions(decisions)
    out_path = Path(os.environ.get("SHADOW_PORTFOLIO_OUT") or args.out)
    result = write_shadow_portfolio(
        portfolio, decisions, out_path,
        leg_config=load_leg_config(args.config))
    points = sum(
        (book.get("mark_coverage") or {}).get("published_points", 0)
        for book in result["curves"].values()
    )
    print(f"✓ wrote {out_path} ({points} marked points; 模拟·非实盘)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
