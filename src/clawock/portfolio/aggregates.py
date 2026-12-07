#!/usr/bin/env python3
"""Rebuild every derived portfolio field from ledger leaves.

Part of the ledger-derivation work (#3): the only hand-/fetcher-anchored leaves are
`shares`, `cost_basis`, `current_price`, `prev_close`. EVERYTHING above them is a
pure function of those and must never be edited by hand:

  per holding (active, shares>0):
    current_value = shares × current_price
    pnl_abs       = shares × (current_price − cost_basis)
    pnl_percent   = (current_price − cost_basis) / cost_basis × 100
    today_change  = current value − (old shares × prev_close + new shares × fill)
                    (same-session sales consume the oldest remaining shares)
    today_change_pct = today_change / that same reference capital × 100

  per region (Σ over active holdings):
    total_current_value = Σ current_value
    total_cost          = Σ shares × cost_basis
    total_pnl           = total_current_value − total_cost
    total_pnl_percent   = total_pnl / total_cost × 100
    today_total_change  = Σ today_change (latest represented session)

This lets a caller reconcile a position edit without fetching prices again.
Arithmetic primitives are shared with the integrity gate so derivation and
validation cannot drift.

    clawock aggregates            # rewrite portfolio.json in place
    clawock aggregates --dry-run  # print diffs, write nothing
"""
import argparse
import json
import math
import sys
from pathlib import Path

from clawock.paths import portfolio_path as book_path
from clawock.portfolio.integrity import nonfinite_paths
from clawock.portfolio.math import active_holdings, carried_value, number, ledger_rows, day_pnl_basis, holding_session, session_day_total, trade_session_date
from clawock.safe_io import mutate_json
from clawock.workspace import workspace_root

WS = workspace_root()
PORTFOLIO = book_path(WS)
POLICY = WS / 'config' / 'portfolio-derivations.json'


def _r(x):
    return round(x, 2)


def load_policy(path=POLICY, key='percent_rounding_by_book'):
    """Load workspace-specific precision without embedding book names in core."""
    try:
        payload = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    configured = payload.get(key, {})
    if not isinstance(configured, dict):
        return {}
    return {
        str(book): int(digits)
        for book, digits in configured.items()
        if isinstance(digits, int) and not isinstance(digits, bool)
        and 0 <= digits <= 8
    }


def _pct_explained(stored, cp, ref, price_step, ref_step, pct_nd):
    """Whether prices within their rounding of `cp`/`ref` give `stored` percent.

    The percentage rises with the price and falls with the reference, so the
    two corners bound every combination; the slack is the percent's own rounding
    (half a unit, plus float noise).
    """
    lo_ref, hi_ref = ref - ref_step, ref + ref_step
    if hi_ref <= 0:
        return False
    low = (cp - price_step - hi_ref) / hi_ref * 100
    slack = 0.5 * 10 ** -pct_nd + 1e-9
    if lo_ref <= 0:
        return stored >= low - slack
    high = (cp + price_step - lo_ref) / lo_ref * 100
    return low - slack <= stored <= high + slack


def _clear_inactive_derived_leaves(holdings, *, dry_run, diffs):
    # Closed rows are retained for history, but their mark-to-market leaves
    # must not keep describing the position that used to be open (#1601).
    for h in ledger_rows(holdings):
        if 'today_change_abs' in h:
            diffs.setdefault('holdings.today_change_abs', []).append((h.get('ticker'), h['today_change_abs'], None))
            if not dry_run:
                h.pop('today_change_abs')
        shares = number(h.get('shares'))
        if shares is not None and shares != 0:
            continue
        cleared = 0 if shares == 0 else None
        for field in ('current_value', 'pnl_abs', 'pnl_percent',
                      'today_change', 'today_change_pct'):
            if field not in h:
                continue
            old = h[field]
            if (cleared is None and old is not None) or (cleared == 0 and number(old) != 0):
                diffs.setdefault(f'holdings.{field}', []).append((h.get('ticker'), old, cleared))
            if not dry_run:
                h[field] = cleared


def _recompute_unquoted_row(h, *, sh, cb, pct_nd, dry_run, diffs):
    # No quote yet: nothing to derive, but the row is still in the
    # book. Dropping it from the totals made this command write a
    # total_cost its own COST_TOTAL gate then refused (#2628). Its
    # value is the one it carries, or its cost before a first quote
    # (#2967), as TCV_SUM reads it.
    value = carried_value(h)
    cost = sh * cb if cb is not None else None
    pnl = _r(value - cost) if cost is not None else None
    pct = round((value - cost) / cost * 100, pct_nd) if cost else (
        0 if cost == 0 else None)
    for field, expected in (('pnl_abs', pnl), ('pnl_percent', pct)):
        if number(h.get(field)) != expected:
            diffs.setdefault(f'holdings.{field}', []).append(
                (h.get('ticker'), h.get(field), expected))
            if not dry_run:
                h[field] = expected
    # Without a quote neither daily leaf is measurable. The region
    # excludes this row too; retaining yesterday's pair breaks TODAY_TOTAL.
    for field in ('today_change', 'today_change_pct'):
        if h.get(field) is not None:
            diffs.setdefault(f'holdings.{field}', []).append(
                (h.get('ticker'), h.get(field), None))
            if not dry_run:
                h[field] = None
    return value, cost


def _recompute_quoted_row(h, *, region, sh, cp, cb, session, pct_nd,
                          price_step, dry_run, diffs):
    if cp <= 0:
        raise InvalidPriceError(
            f"CURRENT_INVALID {region}/{h.get('ticker')}: current_price must be positive")
    cv = _r(sh * cp)
    if cb is not None:
        pnl = _r(sh * (cp - cb))
        if number(h.get('pnl_abs')) != pnl:
            diffs.setdefault('holdings.pnl_abs', []).append((h.get('ticker'), h.get('pnl_abs'), pnl))
        if not dry_run:
            h['pnl_abs'] = pnl
        # Same leaves, same row: a cost correction that moved pnl_abs
        # and left the fetcher's old percentage beside it showed
        # +30 USD next to -20% until the next price fetch (#1552).
        # Zero cost falls back to 0, as hk_analysis does.
        pct = round((cp - cb) / cb * 100, pct_nd) if cb else 0
        if number(h.get('pnl_percent')) != pct:
            diffs.setdefault('holdings.pnl_percent', []).append((h.get('ticker'), h.get('pnl_percent'), pct))
        if not dry_run:
            h['pnl_percent'] = pct
    if number(h.get('current_value')) != cv:
        diffs.setdefault('holdings.current_value', []).append((h.get('ticker'), h.get('current_value'), cv))
    if not dry_run:
        h['current_value'] = cv
    amount, base, _ = day_pnl_basis(h, session, market=region)
    # With a fill and no quote session, the prior close alone cannot
    # tell whether those shares belong to the old lot or this session.
    unplaced_fill = session is None and any(
        t.get('action') in {'buy', 'sell'}
        and (number(t.get('shares')) or 0) > 0
        and number(t.get('price')) is not None
        for t in ledger_rows(h.get('trades')))
    measurable = (not h.get('quote_stale_asof') and not unplaced_fill
                  and base is not None and base > 0)
    if not measurable:
        tc = None
        for field in ('today_change', 'today_change_pct'):
            if h.get(field) is not None:
                diffs.setdefault(f'holdings.{field}', []).append(
                    (h.get('ticker'), h.get(field), None))
                if not dry_run:
                    h[field] = None
    else:
        ref = base / sh if sh else 0
        fresh_lot = bool(session and any(t.get('action') == 'buy' and trade_session_date(region, t) == session
                                        for t in ledger_rows(h.get('trades'))))
        tc = _r(amount)
        if number(h.get('today_change')) != tc:
            diffs.setdefault('holdings.today_change', []).append((h.get('ticker'), h.get('today_change'), tc))
        if not dry_run:
            h['today_change'] = tc
        # The other half of the pair, from the same `ref`: rebuilding
        # only the amount left "+1000 / +5%" on one row until the next
        # fetch, and a second pass called it consistent (#1780, the
        # today-leg twin of #1552). The fetchers take the percentage from
        # the unrounded quote (us_quotes) or the vendor's own change
        # (hk_analysis), so a stored value the stored prices cannot tell
        # apart from ours is kept rather than rewritten by a reconcile
        # that changed nothing.
        tc_pct = round((cp - ref) / ref * 100, pct_nd) if ref else 0
        stored_pct = number(h.get('today_change_pct'))
        # prev_close is a stored (rounded) price; a fresh lot's cost is
        # the ledger's own number.
        ref_step = 0 if fresh_lot else price_step
        explained = stored_pct is not None and (
            _pct_explained(stored_pct, cp, ref, price_step, ref_step, pct_nd)
            if ref and ref - ref_step > 0 else stored_pct == tc_pct)
        if not explained:
            diffs.setdefault('holdings.today_change_pct', []).append(
                (h.get('ticker'), h.get('today_change_pct'), tc_pct))
            if not dry_run:
                h['today_change_pct'] = tc_pct
    return cv, sh * cb if cb is not None else None, tc


def _recompute_active_holding_leaves(holdings, *, region, last_updated,
                                     pct_nd, price_step, dry_run, diffs):
    current_values, costs, day_changes = [], [], []
    for h in active_holdings(holdings):
        sh = number(h.get('shares'))
        cp = number(h.get('current_price'))
        cb = number(h.get('cost_basis'))
        session = holding_session(h, last_updated, region)
        if sh is None:
            continue  # missing a required leaf → can't derive; leave untouched
        if cp is None:
            value, cost = _recompute_unquoted_row(
                h, sh=sh, cb=cb, pct_nd=pct_nd, dry_run=dry_run, diffs=diffs)
            change = None
        else:
            value, cost, change = _recompute_quoted_row(
                h, region=region, sh=sh, cp=cp, cb=cb, session=session, pct_nd=pct_nd,
                price_step=price_step, dry_run=dry_run, diffs=diffs)
        current_values.append(value)
        if cost is not None:
            costs.append(cost)
        day_changes.append((session, change))
    today_total, _, _ = session_day_total(day_changes)
    return sum(current_values), sum(costs), today_total


def _recompute_region_totals(pf, sums, *, pct_nd, dry_run, diffs):
    sum_cv, sum_cost, sum_tc = sums
    want = {
        'total_current_value': _r(sum_cv),
        'total_cost': _r(sum_cost),
        'total_pnl': _r(sum_cv - sum_cost),
        # 0, not None, on a zero-cost book: the quote writers (us_quotes,
        # hk_analysis) write 0, and a None here flip-flopped with them every
        # fetch/reconcile round and leaked past `.get(key, 0)` readers (#1856).
        'total_pnl_percent': (round((sum_cv - sum_cost) / sum_cost * 100, pct_nd) if sum_cost else 0),
        'today_total_change': _r(sum_tc) if sum_tc is not None else None,
    }
    for k, v in want.items():
        old = pf.get(k)
        old_is_number = isinstance(old, (int, float)) and not isinstance(old, bool)
        if ((v is None and old is not None)
                or (v is not None and (not old_is_number or old != v))):
            diffs[k] = (old, v)
        if not dry_run:
            pf[k] = v


class InvalidPriceError(ValueError):
    """An active quote cannot mark a holding at a nonpositive price."""


class NonfiniteBookError(ValueError):
    """The input book must be repaired before deriving or writing totals."""


def recompute(data, dry_run=False, percent_rounding=None, price_rounding=None):
    """Mutate `data` in place. Return per-region dict of {field: (old, new)} diffs."""
    invalid = next(nonfinite_paths(
        data, numeric_text_keys={'shares', 'price', 'current_price', 'current_value',
                                 'prev_close', 'cost_basis'},
    ), None)
    if invalid is not None:
        path, value = invalid
        raise NonfiniteBookError(f'NUMERIC_INVALID {path}={value!r}: expected a finite number')
    changes = {}
    precision = percent_rounding or {}
    price_precision = price_rounding or {}
    for region, pf in (data.get('portfolios') or {}).items():
        if not isinstance(pf, dict):
            continue
        diffs = {}
        # The book's percent precision is the fetcher's (us_quotes rounds to
        # 4 places, hk_analysis to 2), so a reconcile that leaves the prices
        # alone lands on exactly the value the next fetch writes.
        pct_nd = precision.get(region, 2)
        # The decimals the fetcher stores prices at; with none configured, a
        # stored price is taken as exact.
        price_nd = price_precision.get(region)
        price_step = 0.5 * 10 ** -price_nd if price_nd is not None else 0

        holdings = pf.get('holdings')
        _clear_inactive_derived_leaves(holdings, dry_run=dry_run, diffs=diffs)
        sums = _recompute_active_holding_leaves(
            holdings, region=region, last_updated=data.get('last_updated'),
            pct_nd=pct_nd, price_step=price_step,
            dry_run=dry_run, diffs=diffs,
        )
        _recompute_region_totals(pf, sums, pct_nd=pct_nd, dry_run=dry_run, diffs=diffs)

        if diffs:
            for field, diff in diffs.items():
                values = (row[-1] for row in diff) if field.startswith('holdings.') else (diff[1],)
                if any(isinstance(value, float) and not math.isfinite(value) for value in values):
                    raise NonfiniteBookError(
                        f'NUMERIC_INVALID portfolios.{region}.{field}: derived non-finite number')
            changes[region] = diffs
    return changes


def main(argv=None):
    parser = argparse.ArgumentParser(prog='clawock aggregates')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--path', type=Path, default=PORTFOLIO)
    parser.add_argument('--config', type=Path, default=POLICY)
    args = parser.parse_args(argv)
    dry = args.dry_run
    path = args.path
    precision = load_policy(args.config)
    price_precision = load_policy(args.config, 'price_rounding_by_book')
    changes = {}

    def _mutate(data):
        nonlocal changes
        changes = recompute(data, percent_rounding=precision,
                            price_rounding=price_precision)
        return data

    try:
        if dry:
            data = json.loads(path.read_text())
            changes = recompute(data, dry_run=True, percent_rounding=precision,
                                price_rounding=price_precision)
        else:
            mutate_json(str(path), _mutate)
    except (InvalidPriceError, NonfiniteBookError) as exc:
        print(f'🔴 {exc}', file=sys.stderr)
        return 2

    if not changes:
        print('recompute_aggregates: ✓ all derived fields already consistent')
    else:
        for region, diffs in changes.items():
            print(f'== {region} ==')
            for k, v in diffs.items():
                if k.startswith('holdings.'):
                    for tkr, old, new in v:
                        print(f'  {k} [{tkr}]: {old} → {new}')
                else:
                    print(f'  {k}: {v[0]} → {v[1]}')
        if dry:
            print('[dry-run] portfolio.json NOT written.')
        else:
            print(f'✓ 已写回 {path}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
