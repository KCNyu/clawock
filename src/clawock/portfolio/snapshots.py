"""Point-in-time realized P&L for a historical snapshot.

`clawock realized` sums *every* trade in portfolio.json — correct for the
live portfolio, but wrong for a dated snapshot, where realized must reflect only
the entries already reflected in that snapshot's holdings.
All numeric realized_pnl entries count, as in realized.recompute; buy/sell
rows use the share balance to resolve same-day timing, and other adjustments
use their ledger date without changing shares. Crediting a
sell too early inflates equity; crediting it too late deflates it.

The canonical portfolio.json `trades[]` ledger is the source of truth.
Entries from sessions before the snapshot date always count, including when a
later trade has changed the balance again. On the snapshot date:

* A buy counts once snapshot shares reach or exceed the post-buy balance.
* A sell counts once snapshot shares reach or fall below the post-sell balance,
  floored at zero for a partial trade ledger.
* An adjustment with any other action counts by date alone.
"""

from clawock.safe_io import to_number as _share_number
from clawock.safe_io import to_strict_finite_number
from clawock.portfolio.math import ledger_date, ledger_rows, session_date, trade_session_date  # noqa: F401 session_date re-export


def _ledger_sells(holdings):
    """Chronological realized entries, each tagged with its resulting share balance.

    The original array order breaks ties so same-date trades replay deterministically.
    """
    by_ticker = {}
    for h in holdings or []:
        ticker = h.get('ticker', '?')
        bal = 0.0
        sells = []
        # Stable order: dated entries chronologically first, undated entries last
        # in original order so undated sells never replay ahead of dated buys.
        trades = list(enumerate(ledger_rows(h.get('trades'))))
        trades.sort(key=lambda it: (not (when := ledger_date(it[1].get('date'))), when, it[0]))
        for seq, t in trades:
            shares = _share_number(t.get('shares')) or 0
            if t.get('action') == 'buy':
                bal += shares
            elif t.get('action') == 'sell':
                bal -= shares
            # Same all-entry contract as realized.recompute. Unknown actions
            # may carry a correction, but must not masquerade as a share sale.
            realized = to_strict_finite_number(t.get('realized_pnl'))
            if realized is not None:
                sells.append({
                    'date': ledger_date(t.get('date')),
                    'note': t.get('note'),
                    'ticker': ticker,
                    'shares': shares,
                    'price': to_strict_finite_number(t.get('price')),
                    'realized_pnl': realized,
                    'post_bal': bal,
                    'action': t.get('action'),
                })
        if sells:
            by_ticker[ticker] = sells
    return by_ticker



def realized_as_of(holdings, snap_date, snap_shares, *, market=None):
    """Cumulative all-entry realized + chronological note reflected in a snapshot.

    holdings    — canonical portfolio.json region holdings (the ledger).
    snap_date   — 'YYYY-MM-DD' of the snapshot.
    snap_shares — {ticker: shares} recorded in that snapshot (0 if absent).
    market      — calendar to resolve fill dates against ('us'/'hk'). Omitted
                  means the raw ledger dates are compared, which is only right
                  for a market whose session cannot cross a date boundary in the
                  operator's timezone.
    """
    history = SnapshotRealized(holdings, market=market)
    reflected = list(history._reflected(snap_date, snap_shares))
    total = _realized_total(reflected)
    parts = [
        f"{s['ticker']} {s['shares']}股@"
        f"{format(s['price'], 'g') if s['price'] is not None else '?'}"
        f"({s['realized_pnl']:+g})"
        for s in reflected
    ]
    return total, ' + '.join(parts)


def _realized_total(entries):
    return round(sum(entry['realized_pnl'] for entry in entries), 2)


class SnapshotRealized:
    """Prepare the canonical realized entries once for a series of snapshots."""

    def __init__(self, holdings, *, market=None):
        entries = (entry for sells in _ledger_sells(holdings).values() for entry in sells)
        self.entries = [
            (trade_session_date(market, entry), entry)
            for entry in sorted(entries, key=lambda entry: (not entry['date'], entry['date'], entry['ticker']))
        ]

    def _reflected(self, snap_date, snap_shares):
        for when, entry in self.entries:
            if not when:
                continue
            if when < snap_date or (when == snap_date and self._same_day(entry, snap_shares)):
                yield entry

    @staticmethod
    def _same_day(entry, snap_shares):
        held = snap_shares.get(entry['ticker'], 0) or 0
        if entry['action'] == 'buy':
            return held >= entry['post_bal']
        if entry['action'] == 'sell':
            # A partial trade ledger can omit a buy. Read the sell's threshold
            # at zero so a fully closed holding can still reflect it.
            return held <= max(entry['post_bal'], 0)
        return True

    def total(self, snap_date, snap_shares):
        return _realized_total(self._reflected(snap_date, snap_shares))


def snapshot_shares(region_pf):
    """{ticker: shares} from a snapshot region's holdings."""
    out = {}
    for h in ledger_rows(region_pf.get('holdings')):
        tk = h.get('ticker')
        if tk:
            out[tk] = to_strict_finite_number(h.get('shares')) or 0
    return out
