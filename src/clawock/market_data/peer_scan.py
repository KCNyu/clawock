#!/usr/bin/env python3
"""
peer_scan.py — per-holding peer/rotation comparison shared by the preflights.

`brief_preflight` (Mode 7 daily deep brief) and `report_preflight` (Mode 6
briefings) both need the same thing: for each active holding, how its listed
peers moved today and over 5 sessions, plus a divergence flag. Mode 6 used to
have no deterministic peer data at all even though its SKILL asks for a sector
Top 5, which left the agent hand-rolling `clawock fetch-peers` invocations at runtime
— that is how a `--help` probe reddened the 2026-07-22 09:30 cron.

The peer-map is semi-manual and drifts (tickers get reused, companies rename,
lines get delisted), so two guards live here rather than in the caller:
  * the fetched company name wins over the configured one, and a disagreement is
    reported instead of silently relabelling another company's price;
  * a stale quote (a delisted line still echoing its last-ever price at 0.00%)
    is dropped from the comparison rather than read as a flat session.
"""

from clawock.safe_io import to_number as _share_number, to_strict_finite_number

import json
import re
import subprocess
import sys

from clawock import instruments
from clawock.market_data.peer_discovery import suggest_auto_peers
from clawock.workspace import workspace_root
from clawock.portfolio.math import session_change_pct, holding_session

WS = workspace_root()


def _has_cjk(s):
    return any('一' <= ch <= '鿿' for ch in s)


def _names_agree(fetched, configured):
    """Loose company-name comparison for the peer-map tripwire.

    Only meaningful when both names are written in the same script — peer-map
    uses Chinese names for US tickers whose feeds return English ones, and that
    is not a mismatch worth reporting.
    """
    if _has_cjk(fetched) != _has_cjk(configured):
        return True

    def norm(s):
        # peer-map annotates some entries ("Palantir (underlying)", "Block (原
        # Square/SQ)"); those are notes to us, not part of the company name.
        s = re.sub(r'[(（][^)）]*[)）]', '', s)
        s = s.lower().replace(' ', '').replace('　', '')
        for junk in ('-w', '-sw', '-s', 'etf', 'inc.', 'inc', 'corporation', 'corp.', 'corp', ','):
            s = s.replace(junk, '')
        return s

    a, b = norm(fetched), norm(configured)
    return bool(a) and bool(b) and (a in b or b in a)


def _run_fetch(peer_request):
    """Price curated and auto peers in one existing-budget subprocess."""
    return subprocess.run(
        [sys.executable, '-m', 'clawock.cli', 'fetch-peers'],
        input=json.dumps(peer_request), capture_output=True, text=True, timeout=120,
    )


def comparison_anchor(ticker):
    """The listed 1x line for a leveraged product, or the ticker itself."""
    meta = instruments.get(ticker) or {}
    if instruments.is_leveraged(ticker):
        return meta.get('one_x_substitute') or meta.get('underlying') or ticker
    return ticker


def comparison_rows(ticker, scan):
    """Rank one observation per underlying, using only priced observations."""
    anchor = scan.get('anchor_ticker') or ticker
    rows = {}
    current = to_strict_finite_number(scan.get('anchor_pct_1d', scan.get('self_pct_1d')))
    if current is not None:
        rows[anchor] = {'ticker': anchor, 'pct_1d': current}
    for peer in [*(scan.get('listed_peers') or []), *(scan.get('auto_peers') or [])]:
        symbol = peer.get('ticker')
        pct = to_strict_finite_number(peer.get('pct_1d'))
        if symbol and pct is not None and not instruments.is_leveraged(symbol):
            rows.setdefault(symbol, {'ticker': symbol, 'pct_1d': pct})
    ranked = sorted(rows.values(), key=lambda row: (-row['pct_1d'], row['ticker']))
    rank = (1 + sum(row['pct_1d'] > current for row in ranked)
            if current is not None and len(ranked) > 1 else None)
    return ranked, rank


def _comparable_quote(quote, peer_region, anchor_region, session):
    return (peer_region == anchor_region and 'price' in quote
            and not quote.get('stale_quote')
            and (not session or quote.get('quote_session') in (None, session)))


def _listed_peers(candidates, fetched, log, *, region=None, session=None):
    result = []
    for p in candidates:
        pdata = fetched.get(p['ticker'], {})
        if pdata.get('stale_quote'):
            # A renamed/delisted peer keeps returning its last-ever quote at
            # 0.00%, which would read as a genuinely flat session and drag the
            # rotation comparison toward nothing. Drop it and say so.
            log(f'   ⚠️  peer {p["ticker"]} quote is stale ({pdata["stale_quote"]}), dropped')
            continue
        if 'price' in pdata and (region is None or _comparable_quote(pdata, p['region'], region, session)):
            # Trust the fetched name over the configured one: a stale/typo'd
            # ticker in peer-map.json would otherwise label another company's
            # price with the name we expected to see.
            fetched_name = pdata.get('name')
            entry = {
                'ticker': p['ticker'],
                'name': fetched_name or p['name'],
                'rel': p['rel'],
                'pct_1d': pdata.get('pct_1d'),
                **({'quote_source': pdata['source']} if pdata.get('source') else {}),
                'pct_5d': pdata.get('pct_5d'),
            }
            if fetched_name and not _names_agree(fetched_name, p['name']):
                entry['name_mismatch'] = f'peer-map says {p["name"]}, feed says {fetched_name}'
                log(f'   ⚠️  peer-map name mismatch {p["ticker"]}: '
                      f'configured {p["name"]} vs feed {fetched_name}')
            result.append(entry)
    return result


def _divergence(current, peers):
    best = next(iter(peers), None)
    if current is None or best is None or best.get('pct_1d') is None:
        return None
    gap = best['pct_1d'] - current
    if gap >= 3:
        return (f'{best["ticker"]} {best["name"]} {best["pct_1d"]:+.1f}% vs self '
                f'{current:+.1f}% (gap {gap:+.1f}pp)')
    return None


def _order_by_move(row):
    return row['pct_1d'] if row.get('pct_1d') is not None else float('-inf')


def _index_holdings(portfolio, legs=None):
    h_by_ticker = {}
    books = portfolio.get('portfolios') or {}
    for book_key in (legs or tuple(books)):
        for h in books.get(book_key, {}).get('holdings', []):
            if (_share_number(h.get('shares', 0)) or 0) > 0:
                instrument = instruments.get(h.get('ticker')) or {}
                market = str(instrument.get('region') or '').lower()
                h_by_ticker[h['ticker']] = {
                    'pct_1d': session_change_pct(h),
                    'session': holding_session(h, portfolio.get('last_updated'), market=market),
                    'pnl_pct': h.get('pnl_percent', 0),
                    'region': market,
                }
    return h_by_ticker


def prefetch_quotes(portfolio, log=print, legs=None, *, preserve_divergence=False):
    """Run network peer discovery + quote fetch ahead of fresh holding prices.

    Only the active holding tickers (and peer-map.json) are needed for the
    network fan-out; the final self_pct_1d / divergence merge happens in
    `finalize_rows` once the current quote refresh lands.
    """
    peer_map_path = WS / 'memory' / 'peer-map.json'
    if not peer_map_path.exists():
        return None
    try:
        pmap = json.loads(peer_map_path.read_text()).get('holdings', {})
    except Exception as e:
        log(f'   ⚠️  peer-map.json parse failed: {e}')
        return None
    h_by_ticker = _index_holdings(portfolio, legs=legs)
    comparison = _peer_comparison_set(pmap, h_by_ticker)
    auto_by_anchor = _discover_peers(comparison, log)
    legacy = {ticker: pmap[ticker] for ticker in comparison
              if preserve_divergence and ticker in pmap}
    fetched = _fetch_peer_quotes(comparison, auto_by_anchor, legacy, log)
    if fetched is None:
        return None
    return {
        'tickers': frozenset(h_by_ticker),
        'comparison': comparison,
        'auto_by_anchor': auto_by_anchor,
        'legacy': legacy,
        'fetched': fetched,
    }


def finalize_rows(prefetched, portfolio, log=print, legs=None, *, preserve_divergence=False):
    """Merge prefetched peer quotes with freshly updated holding prices."""
    if not prefetched:
        return collect(portfolio, log=log, legs=legs, preserve_divergence=preserve_divergence)
    h_by_ticker = _index_holdings(portfolio, legs=legs)
    if frozenset(h_by_ticker) != prefetched['tickers']:
        return collect(portfolio, log=log, legs=legs, preserve_divergence=preserve_divergence)
    return _peer_scan_rows(
        prefetched['comparison'],
        h_by_ticker,
        prefetched['auto_by_anchor'],
        prefetched['legacy'],
        prefetched['fetched'],
        log,
    )


def collect(portfolio, log=print, legs=None, *, preserve_divergence=False):
    """For each active holding with a peer entry in peer-map.json, fetch peer
    prices and flag divergence (peer up significantly while holding flat/down).

    `legs` optionally limits which declared portfolio books are scanned. A
    single-market caller must pass its own leg: filtering the *result* instead
    would still pay the full cross-market network fan-out first.

    The brief also feeds the dashboard’s existing leg-based divergence card.
    Preserve that projection while deriving its panorama from the same quotes.
    """
    prefetched = prefetch_quotes(
        portfolio, log=log, legs=legs, preserve_divergence=preserve_divergence
    )
    if prefetched is None:
        return {}
    return finalize_rows(
        prefetched, portfolio, log=log, legs=legs, preserve_divergence=preserve_divergence
    )


def _peer_comparison_set(pmap, h_by_ticker):
    # Resolve the comparison set before asking either provider. The two legs
    # around one underlying share discovery and one batched quote request.
    index_members = {info['underlying_index']: info['listed_peers']
                     for ticker, info in pmap.items()
                     if info.get('underlying_index') and instruments.is_leveraged(ticker)}
    comparison = {}
    for ticker, held in h_by_ticker.items():
        anchor = comparison_anchor(ticker)
        original = pmap.get(ticker)
        base = pmap.get(anchor)
        if not (original or base):
            continue
        info = base or original
        meta = instruments.get(anchor) or {}
        region = str(meta.get('region') or held['region']).lower()
        # Use the index constituents when the underlying is an index. A
        # second fund tracking the same index is not a comparable company.
        listed = index_members.get(info.get('underlying_index'), info.get('listed_peers', []))
        curated = {p['ticker']: p for p in listed
                   if p['ticker'] != anchor and not instruments.is_leveraged(p['ticker'])}
        if anchor != ticker:
            curated = {anchor: {'ticker': anchor, 'region': region,
                                'name': info.get('name') or meta.get('name') or anchor,
                                'rel': '基础标的'}, **curated}
        comparison[ticker] = (anchor, region, info, list(curated.values()))

    return comparison


def _discover_peers(comparison, log):
    auto_by_anchor = {}
    for anchor, region, _, curated in comparison.values():
        if anchor in auto_by_anchor:
            continue
        try:
            suggested = suggest_auto_peers(anchor, region, [p['ticker'] for p in curated])
            auto_by_anchor[anchor] = [p for p in suggested if p['ticker'] != anchor
                                     and not instruments.is_leveraged(p['ticker'])] if isinstance(suggested, list) else []
            if not isinstance(suggested, list):
                log(f'   ⚠️  auto peers {anchor} returned {type(suggested).__name__}, ignored')
        except Exception as e:
            log(f'   ⚠️  auto peers {anchor} failed: {e}')
            auto_by_anchor[anchor] = []

    return auto_by_anchor


def _fetch_peer_quotes(comparison, auto_by_anchor, legacy, log):
    legacy_peers = [row.get('listed_peers', []) for row in legacy.values()]
    requests = [*(row[3] for row in comparison.values()), *legacy_peers, *auto_by_anchor.values()]
    peer_request = [{'ticker': ticker, 'region': region} for ticker, region in dict.fromkeys(
        (p['ticker'], p['region'])
        for rows in requests
        for p in rows)]
    if not peer_request:
        return None

    # Call the installed package command via subprocess.
    try:
        r = _run_fetch(peer_request)
        if r.returncode != 0:
            # Old versions of the script printed their error to stdout, not stderr.
            log(f'   ⚠️  clawock fetch-peers failed (rc={r.returncode}): {(r.stderr or r.stdout)[-300:]}')
            return None
        fetched = json.loads(r.stdout)['peers']
        if not isinstance(fetched, dict):
            log(f'   ⚠️  clawock fetch-peers returned a malformed peers block: {type(fetched).__name__}')
            return None
        missing = [p['ticker'] for p in peer_request if 'price' not in fetched.get(p['ticker'], {})]
        log(f'   peers priced {len(peer_request) - len(missing)}/{len(peer_request)}'
              + (f'; missing {",".join(missing)}' if missing else ''))
    except Exception as e:
        log(f'   ⚠️  peer fetch error: {e}')
        return None

    return fetched


def _auto_projection(peers, fetched, log, region, session):
    auto_results = []
    for p in peers:
        pdata = fetched.get(p['ticker'], {})
        if pdata.get('stale_quote'):
            log(f'   ⚠️  auto peer {p["ticker"]} quote is stale '
                f'({pdata["stale_quote"]}), dropped')
            continue
        if not _comparable_quote(pdata, p['region'], region, session):
            continue
        auto_results.append({
            'ticker': p['ticker'],
            'name': pdata.get('name') or p.get('name') or p['ticker'],
            'label': '同行业·自动',
            'source': p.get('source'),
            'pct_1d': pdata.get('pct_1d'),
            **({'quote_source': pdata['source']} if pdata.get('source') else {}),
            'pct_5d': pdata.get('pct_5d'),
        })
    auto_results.sort(key=_order_by_move, reverse=True)
    return auto_results


def _peer_scan_rows(comparison, h_by_ticker, auto_by_anchor, legacy, fetched, log):
    # Build per-holding peer scan
    scan = {}
    for ticker, (anchor, region, info, curated) in comparison.items():
        self_pct = h_by_ticker[ticker]['pct_1d']
        anchor_quote = fetched.get(anchor, {})
        session = (h_by_ticker[ticker]['session'] if anchor == ticker else
                   anchor_quote.get('quote_session'))
        if anchor != ticker and not session and h_by_ticker[ticker]['region'] == region:
            session = h_by_ticker[ticker]['session']
        peer_results = _listed_peers(curated, fetched, log, region=region, session=session)
        if anchor != ticker:
            anchor_row = next((row for row in peer_results if row['ticker'] == anchor), None)
            if anchor_row is None:
                anchor_row = {'ticker': anchor, 'name': curated[0]['name'], 'pct_1d': None}
                peer_results.append(anchor_row)
            held_anchor = h_by_ticker.get(anchor) or {}
            if session and held_anchor.get('session') == session and held_anchor.get('pct_1d') is not None:
                anchor_row['pct_1d'] = round(held_anchor['pct_1d'], 2)

        # Sort by 1d pct desc, unpriced last. NOT `or -999`: a genuinely flat
        # peer (0.0) would sort below every loser.
        peer_results.sort(
            key=lambda x: (x['ticker'] == anchor, _order_by_move(x)),
            reverse=True)

        # Divergence: best peer outperformed holding by ≥3% today
        anchor_pct = self_pct if anchor == ticker else next(
            (row['pct_1d'] for row in peer_results if row['ticker'] == anchor), None)
        divergence = _divergence(anchor_pct, (row for row in peer_results if row['ticker'] != anchor))

        auto_results = _auto_projection(auto_by_anchor[anchor], fetched, log, region, session)

        scan[ticker] = {
            **({'anchor_ticker': anchor, 'anchor_pct_1d': anchor_pct,
                'anchor_region': region, 'anchor_session': session,
                'leverage_multiple': instruments.get(ticker)['leverage_multiple']}
               if anchor != ticker else {}),
            'theme':            info.get('theme'),
            'self_pct_1d':      round(self_pct, 2) if self_pct is not None else None,
            'self_session':     h_by_ticker[ticker]['session'],
            'region':           h_by_ticker[ticker]['region'],
            'self_pnl_pct':     h_by_ticker[ticker]['pnl_pct'],
            'listed_peers':     peer_results,
            'auto_peers':       auto_results,
            'private_peers':    info.get('private_peers', []),
            'divergence_signal': divergence,
            'key_news_keywords': info.get('key_news_keywords', []),
        }
        if ticker in legacy:
            original = legacy[ticker]
            peers = original.get('listed_peers', [])
            listed = sorted(_listed_peers(peers, fetched, log), key=_order_by_move, reverse=True)
            row = scan[ticker]
            if listed != row['listed_peers'] or anchor != ticker:
                row['panorama'] = {'listed_peers': row['listed_peers'], 'theme': row['theme']}
                row['listed_peers'] = listed
                row['theme'] = original.get('theme') or row['theme']
            row['divergence_signal'] = _divergence(self_pct, listed)
    return scan
