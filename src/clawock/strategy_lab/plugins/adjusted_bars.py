"""The `bars` service over forward-adjusted daily bars.

`memory/bars` is raw by contract: it settles historical trigger prices, and a
trigger is a nominal price. A return computed across a split or a dividend on
that store is the corporate action, not the market, which is why the registered
gate refuses any proposal measured on it. This plugin provides the same service
from Tencent's forward-adjusted daily series, for the same names.

What it claims, and how it knows
--------------------------------
Each answer is one of three bases, read from the answer itself
(`market_data.tencent_daily.fetch_daily_with_basis` documents the shapes):

* `adjusted`: the series arrived under the provider's `qfqday` key. Served.
* `no_action_on_record`: it arrived under `day` and every row carries the
  provider's corporate-action slot, empty. With no action in the window the raw
  series is the adjusted one. Served, and listed apart from the adjusted names:
  it rests on one provider's record of actions, not on a second source.
* `unconfirmed`: it arrived under `day` without that record, or with an action
  on record the series was not adjusted for. Left out and listed.

`corporate_actions_adjusted` is true when at least one series is served, and
every series served is one of the first two. A name the provider did not
answer is left out the same way, so the claim is never an average over a mix.

The series is fetched per run and not stored, so two runs can see different
bars: a forward adjustment rewrites history every time a name pays a dividend.
`describe()` carries a digest of exactly what was served, and each name is cut
at its last session in `memory/bars`, which never holds an unfinished one.

`differs_from_raw` counts the names whose adjusted closes depart from the
settled raw closes over the sessions both hold: the names for which the choice
of source changed the input at all.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from clawock.evidence import run_card
from clawock.market_data import bars as bar_store
from clawock.market_data import tencent_daily

name = 'adjusted-bars'

UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/121.0 Safari/537.36')
#: The bases a return can be computed on without measuring a corporate action.
SERVED = (tencent_daily.ADJUSTED, tencent_daily.NO_ACTION_ON_RECORD)
#: Closes within this ratio are the same price; the provider prints 2-3 decimals.
SAME_PRICE = 5e-4


def _fetch(symbol: str, count: int):
    bars, basis, _ = tencent_daily.fetch_daily_with_basis(
        symbol, count, headers={'User-Agent': UA})
    return bars, basis


class AdjustedBars:
    def __init__(self, tickers=None, *, sessions=800, fetch=_fetch):
        self._only = set(tickers) if tickers else None
        self._sessions, self._fetch = sessions, fetch
        self._loaded: dict[str, list[dict]] | None = None
        self._legs: dict[str, str] = {}
        self._left_out: dict[str, str] = {}
        self._basis: dict[str, str] = {}
        self._differs = 0

    def _load(self) -> dict[str, list[dict]]:
        if self._loaded is not None:
            return self._loaded
        self._loaded = {}
        eligible = []
        for path in sorted(bar_store.bar_directory().glob('*.json')):
            ticker = path.stem
            if self._only is not None and ticker not in self._only:
                continue
            doc = bar_store.load_bars(ticker)
            settled = doc.get('bars') or {}
            if doc.get('retired') or not doc.get('tencent') or not settled:
                self._left_out[ticker] = 'retired or not in the settled store'
                continue
            eligible.append((ticker, doc, settled))

        def fetch_one(item):
            ticker, doc, _ = item
            try:
                rows, basis = self._fetch(doc['tencent'], self._sessions)
                return ticker, rows, basis, None
            except Exception as exc:  # one name's outage must not pass as coverage
                return ticker, None, None, type(exc).__name__

        # The adjusted series are independent per name; overlap the waits, then
        # apply answers in the same sorted name order as the serial loop.
        with ThreadPoolExecutor(max_workers=min(8, len(eligible) or 1)) as pool:
            answers = list(pool.map(fetch_one, eligible))
        for (ticker, doc, settled), (_, rows, basis, error) in zip(eligible, answers):
            if error is not None:
                self._left_out[ticker] = f'fetch failed: {error}'
                continue
            if basis not in SERVED:
                self._left_out[ticker] = 'answered raw without an empty action record'
                continue
            last = max(settled)
            rows = [bar for bar in rows if bar['date'] <= last]
            if not rows:
                self._left_out[ticker] = 'no adjusted session up to the settled store'
                continue
            self._loaded[ticker] = rows
            self._basis[ticker] = basis
            self._legs[ticker] = str(doc.get('leg') or '')
            self._differs += any(
                bar['date'] in settled
                and abs(bar['close'] / settled[bar['date']]['close'] - 1) > SAME_PRICE
                for bar in rows)
        return self._loaded

    def tickers(self) -> list[str]:
        return sorted(self._load())

    def series(self, ticker: str) -> list[dict]:
        """Completed sessions, oldest first, forward-adjusted."""
        return self._load()[ticker]

    def leg(self, ticker: str) -> str:
        self._load()
        return self._legs.get(ticker, '')

    def describe(self) -> dict:
        loaded = self._load()
        return {
            'source': 'tencent forward-adjusted daily (qfq), cut at memory/bars',
            'tickers': len(loaded),
            'adjustment': 'qfq',
            'corporate_actions_adjusted': bool(loaded),
            'basis': {basis: sorted(t for t in loaded if self._basis[t] == basis)
                      for basis in SERVED},
            'last_sessions': {ticker: rows[-1]['date'] for ticker, rows in loaded.items()},
            'left_out': dict(sorted(self._left_out.items())),
            'differs_from_raw': self._differs,
            'digest': run_card.series_digest(
                (f'{ticker}:{bar["date"]}', bar['close'])
                for ticker in sorted(loaded) for bar in loaded[ticker]),
        }


def apply(ctx, config):
    ctx.provide('bars', AdjustedBars(
        config.get('tickers'), sessions=int(config.get('sessions') or 800)))
