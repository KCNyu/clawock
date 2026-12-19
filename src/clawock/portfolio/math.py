"""Pure portfolio-ledger arithmetic shared by validation and reconciliation."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any
from datetime import date, datetime, time
from zoneinfo import ZoneInfo
import math
import re

# The ledger's float-or-None reading is the shared one (#2625).
from clawock.safe_io import to_number as number  # noqa: F401  re-exported
from clawock.safe_io import to_finite_number, to_strict_finite_number
from clawock.safe_io import carried_value  # noqa: F401  re-exported (#2967)


def _pre_split_incomplete(holding: Mapping[str, Any]) -> bool:
    """True for a degraded row written before the two quality flags existed.

    The old single flag cannot say which piece is missing, so it keeps its old
    conservative meaning until the next refresh rewrites the row with
    ``quote_incomplete_prev_close`` / ``quote_incomplete_range``.
    """
    if not holding.get("quote_incomplete"):
        return False
    return not (holding.get("quote_incomplete_prev_close")
                or holding.get("quote_incomplete_range")
                or holding.get("quote_stale_asof"))


def quote_range_gap(holding: Mapping[str, Any]) -> str | None:
    """Why the stored intraday envelope cannot serve as a session range."""
    if holding.get("quote_stale_asof"):
        return "stale_quote"
    if holding.get("quote_incomplete_range"):
        return "local_accumulator"
    if _pre_split_incomplete(holding):
        return "legacy_incomplete"
    return None


def quote_session_comparable(holding: Mapping[str, Any]) -> bool:
    """Whether ``current_price`` and ``prev_close`` describe adjacent sessions.

    Only a missing/untrusted prior close or a print from an earlier session
    makes the session comparison invalid. A quote without a real intraday
    range still has a usable price-to-prior-close return: the range feeds
    day_high/day_low and the range cards, not this return.
    """
    if holding.get("quote_stale_asof"):
        return False
    if holding.get("quote_incomplete_prev_close"):
        return False
    return not _pre_split_incomplete(holding)


def quote_price_is_current(holding: Mapping[str, Any]) -> bool:
    """Whether the price print itself belongs to the row's session.

    A missing prior close does not make a fresh print stale, and a locally
    accumulated range does not either. Only ``quote_stale_asof`` (or a row
    from before the split, whose old flag may have meant exactly that) does.
    """
    if holding.get("quote_stale_asof"):
        return False
    return not _pre_split_incomplete(holding)


def session_change_pct(holding: Mapping[str, Any]) -> float | None:
    """Quoted price return against the prior close, independent of fills.

    Position day P&L uses fill prices for new lots; a session-labelled price
    change must not use that capital denominator. The veto is the *prior
    close*, not quote completeness as a whole: a quote with a real prior close
    and a locally accumulated (rather than provider-supplied) daily range can
    still state its return against that close.
    """
    current = to_strict_finite_number(holding.get("current_price"))
    previous = to_strict_finite_number(holding.get("prev_close"))
    if not quote_session_comparable(holding) or current is None or previous is None:
        return None
    if current <= 0 or previous <= 0:
        return None
    return (current / previous - 1) * 100


def ledger_date(value: Any) -> str:
    """A hand-entered ledger date, or '' (undated) when it is not a string.

    `get("date", "")` only covers a missing key; a present null or a number
    reaches the comparisons and sorts below and raises, taking the integrity
    gate and the dashboard build down with it (#2171, #2179). Not `str()`:
    `str(20260929) > "2026-09-29"` would put an adjustment in the wrong window.
    """
    return value if isinstance(value, str) else ""


def active_holdings(holdings: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Holdings with a strictly positive numeric share balance."""
    return [holding for holding in ledger_rows(holdings)
            if (number(holding.get("shares")) or 0) > 0]


def moving_average_cost(trades: Iterable[Mapping[str, Any]]) -> tuple[float | None, float]:
    """Replay buys/sells and return the remaining moving-average cost and shares."""
    shares = 0.0
    cost = 0.0
    ordered = sorted(
        enumerate(ledger_rows(list(trades))),
        key=lambda item: (not (when := ledger_date(item[1].get("date"))), when, item[0]),
    )
    for index, trade in ordered:
        quantity = number(trade.get("shares")) or 0
        price = number(trade.get("price")) or 0
        action = trade.get("action")
        if action == "buy":
            shares += quantity
            cost += quantity * price
        elif action == "sell":
            if shares > 0:
                cost -= quantity * (cost / shares)
            shares -= quantity
        else:
            raise CashInputError(f"trades[{index}].action: expected buy or sell, got {action!r}")
    return (cost / shares if shares else None), shares


def ledger_rows(rows: Any) -> list[Mapping[str, Any]]:
    """The object rows of a hand-entered ledger list (`holdings`, `trades`, `cash_adjustments`).

    One row that is not a JSON object used to raise in every reader and take the
    whole money gate down with it (#2273). Readers skip it; `integrity.check`
    names it as `LEDGER_ROW_INVALID`, so the skip is never silent.
    """
    return [row for row in (rows or []) if isinstance(row, Mapping)] \
        if isinstance(rows, (list, tuple)) else []


class CashInputError(ValueError):
    """A cash movement cannot be placed or valued from its recorded fields."""


# Effective dates before the structured cash ledger are replay-only.
CASH_KIND_START = "2026-12-19"
CASH_KINDS = ("corporate_action", "external_flow", "unclassified")


def cash_adjustment_kind(row: Mapping[str, Any]) -> str | None:
    """None denotes the original, untyped ledger only. Explicit values win."""
    if "kind" in row:
        if not isinstance(row["kind"], str) or row["kind"] not in CASH_KINDS:
            raise CashInputError("cash adjustment: invalid kind")
        return row["kind"]
    if _cash_date(row.get("date"), "cash adjustment date").isoformat() >= CASH_KIND_START:
        raise CashInputError("cash adjustment: missing kind")
    return None


def _cash_date(value: Any, field: str) -> date:
    if isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
            if parsed.isoformat() == value:
                return parsed
        except ValueError:
            pass
    raise CashInputError(f"{field}: expected YYYY-MM-DD, got {value!r}")


def trade_cashflow_after(
    holdings: Iterable[Mapping[str, Any]], after_date: str,
) -> tuple[float, int]:
    """Cash flow from trades strictly after an ISO reconciliation date."""
    baseline = _cash_date(after_date, "cash_reconciled_date")
    flow = 0.0
    count = 0
    for holding in ledger_rows(holdings):
        for index, trade in enumerate(ledger_rows(holding.get("trades"))):
            ticker = holding.get("ticker") or holding.get("code") or "?"
            action = trade.get("action")
            if action not in ("buy", "sell"):
                raise CashInputError(f"{ticker} trades[{index}].action: expected buy or sell, got {action!r}")
            trade_date = _cash_date(trade.get("date"), f"{ticker} trades[{index}].date")
            if trade_date <= baseline:
                continue
            quantity = number(trade.get("shares"))
            price = number(trade.get("price"))
            if (quantity is None or price is None
                    or not math.isfinite(quantity) or not math.isfinite(price)
                    or quantity < 0 or price < 0):
                raise CashInputError(f"{ticker} {trade_date} {action}: shares or price is missing/invalid")
            flow += quantity * price if action == "sell" else -quantity * price
            count += 1
    return flow, count


def derive_cash(book: Mapping[str, Any]) -> tuple[float, float, str, int] | None:
    """Cash from a reconciled baseline, later trades, and later adjustments."""
    baseline = number(book.get("cash_reconciled"))
    if baseline is not None and not math.isfinite(baseline):
        raise CashInputError("cash_reconciled: expected a finite baseline")
    baseline_date = book.get("cash_reconciled_date")
    if baseline is None or baseline_date is None:
        return None
    reconciled = _cash_date(baseline_date, "cash_reconciled_date")
    flow, count = trade_cashflow_after(book.get("holdings", []), baseline_date)
    adjustments = 0.0
    for index, adjustment in enumerate(ledger_rows(book.get("cash_adjustments"))):
        adjustment_date = _cash_date(adjustment.get("date"), f"cash_adjustments[{index}].date")
        if adjustment_date > reconciled:
            amount = number(adjustment.get("amount"))
            if amount is None or not math.isfinite(amount):
                raise CashInputError(f"cash_adjustments[{index}] {adjustment_date}: amount is missing/invalid")
            adjustments += amount
    total = baseline + flow + adjustments
    if not math.isfinite(total):
        raise CashInputError("derived cash is not finite")
    return round(total, 2), baseline, baseline_date, count


_MONTHS = {m: i for i, m in enumerate(
    ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'], 1)}
_ASOF_RE = re.compile(r'\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})(?:,\s*(\d{4}))?')


def holding_session(h, snapshot_date, market=None):
    """The market session one holding's quote belongs to, or None.

    The row's own `day_session_date` (written by the US fetcher) wins. Otherwise
    the date is read off `data_source`, which is the FETCH time: fetchers run on
    closed days too, so a date the market did not trade is folded back to the
    last session that did (#2269). `market` None keeps the raw stamp.
    """
    market = {'us_stocks': 'us', 'hk_stocks': 'hk'}.get(market, market)
    own = h.get('day_session_date')
    if own is not None:
        if not isinstance(own, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', own):
            return None
        try:
            date.fromisoformat(own)
        except ValueError:
            return None
        return session_date(market, own)
    text = h.get('data_source')
    m = _ASOF_RE.search(text) if isinstance(text, str) else None
    if not m:
        return None
    mon, day = _MONTHS[m.group(1)], int(m.group(2))
    raw_date = str(snapshot_date or '').replace('/', '-')
    anchor = None
    if not m.group(3):
        try:
            anchor = date.fromisoformat(raw_date[:10])
        except ValueError:
            return None
    yr = int(m.group(3)) if m.group(3) else anchor.year
    if anchor is not None:
        candidates = []
        for candidate_year in (yr - 1, yr, yr + 1):
            try:
                candidate = date(candidate_year, mon, day)
            except ValueError:
                continue
            if candidate <= anchor:
                candidates.append(candidate)
        if candidates:
            yr = max(candidates).year
    try:
        stamped = date(yr, mon, day)
    except ValueError:
        return None
    if market:
        from clawock import sessions as _tc
        try:
            if _tc.closed_reason(market, stamped) is not None:
                stamped = _tc.previous_trading_day(market, stamped)
        except Exception:
            pass
    return stamped.isoformat()



def holding_session_matches_date(
    holding: Mapping[str, Any],
    snapshot_date: str | None,
    market: str | None = None,
) -> bool:
    """Whether ``holding`` carries a verified session stamp equal to ``snapshot_date``."""
    if not isinstance(snapshot_date, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', snapshot_date):
        return False
    return holding_session(holding, snapshot_date, market) == snapshot_date


def book_session_asof(
    book: Mapping[str, Any] | None,
    snapshot_date: str | None,
    market: str | None = None,
) -> str | None:
    """Latest market session represented by active holdings in ``book``, or None.

    Matches ``session_day_total`` (newest represented session) so the session
    stamp and ``today_total_change`` always refer to the same trading day.
    """
    if not isinstance(book, Mapping):
        return None
    held = active_holdings(book.get('holdings'))
    if not held:
        return None
    dated = [s for h in held if (s := holding_session(h, snapshot_date, market))]
    return max(dated) if dated else None


def today_pnl_for_session(
    book: Mapping[str, Any] | None,
    snapshot_date: str | None,
    market: str | None = None,
) -> float | None:
    """Return ``book['today_total_change']`` only when it belongs to ``snapshot_date``.

    ``today_total_change`` sums the newest represented session, not necessarily
    today. Labeling it ``今日`` when a leg still sits on a prior session
    (weekend, holiday, pre-open, or across HKT midnight) repeats the prior
    session as today. An empty book has no session mismatch; a nonempty book
    requires a matching session stamp (fail-closed, matching ``compute_delta.daily``).
    """
    if not isinstance(book, Mapping):
        return None
    value = to_strict_finite_number(book.get('today_total_change'))
    if value is None:
        return None
    held = active_holdings(book.get('holdings'))
    if not held:
        return value
    if not isinstance(snapshot_date, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', snapshot_date):
        return None
    return value if book_session_asof(book, snapshot_date, market) == snapshot_date else None


def session_day_total(changes):
    """Sum (session, measured amount) pairs for the newest represented session.

    Even an unmeasurable row can identify the new session. Legacy undated
    rows can still be totaled when the whole book has no dated observation.
    Return the total, selected session and number of measured rows. An empty
    book has zero change. A nonempty book without measurements is unknown.
    """
    rows = list(changes)
    session = max((day for day, _ in rows if day), default=None)
    amounts = [amount for day, amount in rows if day == session and amount is not None]
    total = sum(amounts) if amounts or not rows else None
    return total, session, len(amounts)


def session_date(market, day):
    """The trading session a fill belongs to, given the date it was recorded.

    A ledger date is the operator's calendar date. A US session in Hong Kong
    time runs 21:30 to 04:00, so a fill reported at 01:08 HKT on a Saturday
    belongs to *Friday's* session and is stamped with Saturday's date. Comparing
    that raw date against a snapshot named for the session drops the fill from
    the very session that contains it.

    This date-only fallback moves non-session dates when the calendar covers that year.
    Fill readers use `trade_session_date` to also resolve an explicit HKT clock —
    a real session date, an unknown market, or a year the holiday tables do not
    reach is returned unchanged rather than guessed at.
    """
    market = {'us_stocks': 'us', 'hk_stocks': 'hk'}.get(market, market)
    if not market or not isinstance(day, str) or len(day) != 10:
        return day
    from clawock.sessions import (
        MARKET_TZ, covered_years, is_trading_day, previous_trading_day,
    )
    if market not in MARKET_TZ:
        return day
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        return day
    if parsed.year not in covered_years(market) or is_trading_day(market, parsed):
        return day
    return previous_trading_day(market, parsed).isoformat()


def trade_session_date(market, trade):
    """Resolve a fill's session without changing its recorded calendar date.

    Legacy notes carry an explicit HKT clock, sometimes with their own date
    (the ledger date may already be a session date). Prefer that dated stamp;
    a clock alone uses the ledger date. Missing/ambiguous clocks keep the
    existing holiday/weekend rule. No clock is inferred from a bare date.
    """
    market = {'us_stocks': 'us', 'hk_stocks': 'hk'}.get(market, market)
    day = ledger_date(trade.get('date'))
    from clawock.sessions import MARKET_TZ, covered_years, previous_trading_day
    if market not in MARKET_TZ:
        return day
    note = trade.get('note') or ''
    if not isinstance(note, str):
        return session_date(market, day)
    stamps = list(re.finditer(
        r'(?:(\d{4}-\d{2}-\d{2})[^0-9]{0,12})?(?<![\d:])(\d{1,2}):(\d{2})\s*HKT', note))
    if len(stamps) != 1:
        return session_date(market, day)
    stamp = stamps[0]
    try:
        moment = datetime.combine(date.fromisoformat(stamp[1] or day),
                                  time(int(stamp[2]), int(stamp[3])),
                                  ZoneInfo(MARKET_TZ['hk']))
    except ValueError:
        return session_date(market, day)
    local = moment.astimezone(ZoneInfo(MARKET_TZ[market]))
    if local.year not in covered_years(market):
        return day
    if market == "hk":
        # HK's whole session (including the 09:00-09:30 pre-open auction) is
        # one calendar day. Folding a 09:15 HKT fill back to the previous
        # session put an auction fill on the wrong day and dropped it from
        # that day's P&L (#3459). A weekend/holiday date still folds through
        # the calendar in `session_date`.
        return session_date(market, local.date().isoformat())
    if local.time() < time(9, 30):
        # A US fill stamped in the early ET morning is pre-market; the desk
        # books it with the previous completed session (the old rule).
        return previous_trading_day(market, local.date()).isoformat()
    return session_date(market, local.date().isoformat())


def day_pnl_basis(holding: Mapping[str, Any], session: str | None, *, current=None, market=None) -> tuple[float | None, float | None, float]:
    """`day_pnl` plus the number of remaining shares that predate this session.

    A quote with no prior close cannot value the old shares, but when every
    remaining share was bought in this session the fill price is the whole
    basis and the day's move is still measurable (#3451). An unavailable mark
    or basis yields an unknown amount and reference capital.
    """
    shares = number(holding.get('shares')) or 0
    current = to_finite_number(holding.get('current_price') if current is None else current)
    prev = (None if holding.get('quote_incomplete_prev_close')
            else to_finite_number(holding.get('prev_close')))
    trades = [t for t in ledger_rows(holding.get('trades'))
              if session and trade_session_date(market, t) == session
              and t.get('action') in ('buy', 'sell')
              and (to_finite_number(t.get('shares')) or 0) > 0
              and to_finite_number(t.get('price')) is not None]
    bought = sum(to_finite_number(t.get('shares')) for t in trades if t.get('action') == 'buy')
    sold = sum(to_finite_number(t.get('shares')) for t in trades if t.get('action') == 'sell')
    old = max(0, shares - bought + sold)
    lots = []
    for trade in trades:
        quantity = to_finite_number(trade.get('shares'))
        if trade.get('action') == 'buy':
            lots.append([quantity, to_finite_number(trade.get('price'))])
        else:
            from_old = min(old, quantity)
            old -= from_old
            quantity -= from_old
            for lot in lots:
                taken = min(lot[0], quantity)
                lot[0] -= taken
                quantity -= taken
    # An incomplete opening ledger cannot create more marked shares than held.
    remaining = shares
    new_base = new_shares = 0
    for quantity, price in reversed(lots):
        used = min(remaining, quantity)
        new_base += used * price
        new_shares += used
        remaining -= used
    old_shares = shares - new_shares
    if (current is None or current <= 0
            or (old_shares > 0 and (prev is None or prev <= 0))):
        return None, None, old_shares
    base = old_shares * (prev or 0) + new_base
    return shares * current - base, base, old_shares


def day_pnl(holding: Mapping[str, Any], session: str | None, *, current=None, market=None) -> tuple[float | None, float | None]:
    """Day P&L of the remaining position and its matching reference capital.

    Old shares start at prior close; shares bought in this quote session start
    at their fill. Replay same-session sells oldest first so a buy/sell/rebuy
    does not count sold shares as a remaining new lot. Realized sells remain
    in the realized ledger, outside this mark of the currently held position.
    """
    amount, base, _old_shares = day_pnl_basis(
        holding, session, current=current, market=market)
    return amount, base
