"""Single source of truth for portfolio-level realized P&L.

Walks `holdings[].trades[]` across every portfolio book, sums every entry with a
`realized_pnl` field, and writes back each book's `realized_pnl` plus a
deterministic chronological `realized_note`.

Designed to run after any price/position refresh so the aggregate cannot drift
away from the structured trades[] entries.

CLI usage:
    clawock realized            # rewrite portfolio.json in place
    clawock realized --dry-run  # print + diff, don't write
"""
import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple

from clawock.paths import portfolio_path
from clawock.portfolio.aggregates import NonfiniteBookError
from clawock.portfolio.integrity import nonfinite_paths
from clawock.portfolio.math import ledger_date, ledger_rows
from clawock.safe_io import mutate_json, to_strict_finite_number

# The CLI operates on the configured workspace. Library callers pass an
# in-memory ledger and remain independent of filesystem layout.
PORTFOLIO_PATH = portfolio_path()


def _aggregate(holdings: List[Dict]) -> Tuple[float, str, List[Dict]]:
    """Sum every numeric realized_pnl entry + build chronological note."""
    sells: List[Dict] = []
    for h in ledger_rows(holdings):
        ticker = h.get('ticker', '?')
        for t in ledger_rows(h.get('trades')):
            # A hand-entered fill may quote a number ("34.8"). Read it as the
            # number it is instead of letting the raw leaf crash the quote
            # writer before it can persist today's prices (#3359); the integer
            # gate still names a leaf that is not a number at all.
            r = to_strict_finite_number(t.get('realized_pnl'))
            if r is None:
                continue
            shares = to_strict_finite_number(t.get('shares'))
            price = to_strict_finite_number(t.get('price'))
            sells.append({
                'date':         ledger_date(t.get('date')),
                'ticker':       ticker,
                'shares':       shares if shares is not None else 0,
                'price':        price,
                'realized_pnl': r,
            })

    sells.sort(key=lambda x: (x['date'], x['ticker']))
    total = round(sum(s['realized_pnl'] for s in sells), 2)

    parts = []
    for s in sells:
        # Format: "TICKER Nshares@price(+realized)"
        # Round price/realized to keep notes tidy; price stays as-is unless float oddity.
        price_s = '?' if s['price'] is None else f"{s['price']:g}"
        r = s['realized_pnl']
        r_s = f"{r:+g}".replace('+', '+').replace('-', '-')
        parts.append(f"{s['ticker']} {s['shares']}股@{price_s}({r_s})")

    note = ' + '.join(parts) if parts else ''
    return total, note, sells


def recompute(data: Dict) -> Dict[str, Dict]:
    """Mutate `data` in place. Return per-region {realized_pnl, realized_note}."""
    invalid = next(nonfinite_paths(data, numeric_text_keys={'realized_pnl'}), None)
    if invalid is not None:
        path, value = invalid
        raise NonfiniteBookError(f'NUMERIC_INVALID {path}={value!r}: expected a finite number')
    out = {}
    for region, pf in (data.get('portfolios') or {}).items():
        if not isinstance(pf, dict):
            continue
        total, note, sells = _aggregate(pf.get('holdings', []) or [])
        pf['realized_pnl']  = total
        pf['realized_note'] = note
        out[region] = {
            'realized_pnl':  total,
            'realized_note': note,
            'sell_count':    len(sells),
        }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog='clawock realized')
    ap.add_argument('--dry-run', action='store_true', help='print summary, do not write')
    ap.add_argument('--path', type=Path, default=PORTFOLIO_PATH)
    args = ap.parse_args(argv)

    before = {}
    after = {}

    def _mutate(data):
        nonlocal before, after
        before = {
            r: {
                'realized_pnl': portfolio.get('realized_pnl'),
                'realized_note': portfolio.get('realized_note', ''),
            }
            for r, portfolio in (data.get('portfolios') or {}).items()
            if isinstance(portfolio, dict)
        }
        after = recompute(data)
        return data

    try:
        if args.dry_run:
            with open(args.path, encoding='utf-8') as f:
                _mutate(json.load(f))
        else:
            mutate_json(str(args.path), _mutate)
    except NonfiniteBookError as exc:
        print(f'🔴 {exc}', file=sys.stderr)
        return 2

    for r in after:
        b = before[r]
        a = after[r]
        changed = (b['realized_pnl'] != a['realized_pnl']) or (b['realized_note'] != a['realized_note'])
        marker = '  ✏️  CHANGED' if changed else '  ✓ unchanged'
        print(f"== {r} =={marker}")
        print(f"  before realized_pnl: {b['realized_pnl']}")
        print(f"  after  realized_pnl: {a['realized_pnl']}  ({a['sell_count']} sell trade(s))")
        if b['realized_note'] != a['realized_note']:
            print(f"  before note: {b['realized_note'][:120]}{'...' if len(b['realized_note']) > 120 else ''}")
            print(f"  after  note: {a['realized_note'][:120]}{'...' if len(a['realized_note']) > 120 else ''}")
        print()

    if args.dry_run:
        print('[dry-run] portfolio.json NOT written.')
        return 0

    print(f'✅ Saved → {args.path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
