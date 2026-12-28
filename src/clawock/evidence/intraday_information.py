"""The intraday information lane: tiers 0–2 of docs/architecture/intraday-agent.md §6.

docs/architecture/intraday-agent.md §6. Six files the morning jobs already
write (Eastmoney company news and 7x24, the US digest, sentiment attention,
macro, the graded news evidence graph, the sentiment factor snapshot) were read
by the brief and by no intraday slot: the model judged "情绪面/消息面" with
nothing but the mover probe. They are read here, never refetched. Source health
uses file write time; each item's cite uses its own publication time (or says
that time is unknown) so an old item in a newly written file cannot look live.

The one request this adds is Eastmoney's market-level 7x24 list, once per slot.
`mover_evidence` only keeps flashes naming a mover, so on a quiet slot the lane
was empty by construction.

Tier 2 (`collect_live`) reads the live free sources every slot — HKEXnews,
EDGAR full-text search, Google News, Yahoo Finance RSS, 同花顺 7×24 — because
kcn wants as much live news as there is (2026-09-26), not only where the other
tiers leave a gap. Fetching, normalising and budgets are
`clawock.evidence.live_sources` (shared with the brief); this module only picks
the intraday limits and labels (`盘中实时` / `开盘前旧闻` against the session
open) and folds the answer into the lane. A source that did not answer is named
on the ⛔ line like the morning files.

Output: `summary` for the core packet (bounded per source), `full` for the
reference layer, `degraded` naming sources that could not be read — which the
card states on a ⛔ line (not fetched is not "no news").
"""
from __future__ import annotations

from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

from clawock.evidence import live_sources
from clawock.evidence.live_sources import parse_time as _parse_time, session_open
from clawock.plugin_host import live as live_plugins
from clawock.sessions import HKT

MAX_ITEMS_PER_TICKER = 3
MAX_MARKET_ITEMS = 5
MAX_FLASH_ITEMS = 6
FLASH_WINDOW_MINUTES = 240

#: The scans this lane consumes. Where each lives is the `scans` service's.
CONSUMED = ('em_news', 'us_news_digest', 'sentiment', 'macro', 'news_evidence_graph')
# Which market each file serves; None = both.
FILE_MARKET = {'em_news': 'hk', 'us_news_digest': 'us'}


def _read(path):
    """(document, None) or (None, why not), through the `scans` service."""
    found = live_plugins.service('scans').document(path)
    if found['status'] == 'ok':
        return found['payload'], None
    return None, 'missing' if found['status'] == 'missing' else f"unreadable: {found['error']}"


def freshness(written_at, market, now):
    """`{as_of, age_hours, stale}` for a source written at `written_at`."""
    if written_at is None:
        return {'as_of': None, 'age_hours': None, 'stale': True}
    local = written_at.astimezone(HKT)
    return {
        'as_of': local.strftime('%m-%d %H:%M HKT'),
        'age_hours': round((now - written_at).total_seconds() / 3600, 1),
        # Before this session opened, or unprovable: never shown as live.
        'stale': written_at > now or written_at < session_open(market, now),
    }


def graph_grade(event):
    """Evidence grade from the graph's own classification (contract §5)."""
    if event.get('source_type') == 'sec_filing':
        return 'primary'
    if 'reliable_primary_or_wire' not in (event.get('actionable_blockers') or []):
        return 'authoritative'
    return 'soft'


def _citation(title, source, published_at, source_fresh, market, now, time_precision=None):
    """Cite the item's own clock; file time is only provenance when it has none."""
    stale = True
    raw = str(published_at or '')
    parsed = _parse_time(published_at)
    if parsed and (time_precision == 'date' or
                   (len(raw) == 10 and raw[4] == '-' and raw[7] == '-')):
        label = f"发布日期 {parsed.astimezone(HKT):%m-%d}（时刻未知），开盘前旧闻"
    elif parsed:
        item = freshness(parsed, market, now)
        label = f"截至 {item['as_of']}"
        stale = item['stale']
        if stale:
            label += '，开盘前旧闻'
    else:
        written = source_fresh.get('as_of')
        label = '条目时间未知' + (f'（文件写于 {written}）' if written else '')
        label += '，开盘前旧闻'
    return {'cite': f"《{str(title)[:60]}》（{source}，{label}）", 'stale': stale}


def _was_stale(row):
    if 'stale' in row:
        return row['stale'] is True
    # Pre-contract citation archives have no separate clock flag.
    return '开盘前旧闻' in (row.get('cite') or '')


# ── Tier 2: live free sources (contract §6; harness-neutral in live_sources) ──

#: The intraday slot's limits: the defaults in `live_sources.Limits` are these
#: numbers (6 s a request, 10 s for 同花顺, 12 s for the whole lane, 20-minute
#: TTL so a re-run of the slot reuses and the next slot asks again).
INTRADAY_LIMITS = live_sources.Limits()
MAX_LIVE_PER_TICKER = 4
MAX_EXTRA_FLASH_ITEMS = 4


def collect_live(workspace, market, *, now=None, session=None, cache_path=None,
                 tickers=None, targets=None, names=None, fetchers=None, http=None,
                 limits=INTRADAY_LIMITS):
    """Tier 2 for this leg's book, labelled against the session open. Never raises.

    Needs the book, not the analyzer — the preflight starts it before the
    analyzer so its waits overlap the quote refresh. Includes tier 1's 东财
    7×24 request (`raw['em_724']`), so that one waits alongside too.
    """
    try:
        if tickers is None:
            tickers = live_sources.book_tickers(workspace, market)
    except Exception as exc:  # noqa: BLE001 — no book: say so
        return {'sources': {}, 'tickers': {}, 'flashes': [], 'requests': [], 'raw': {},
                'degraded': [f'实时资讯（{type(exc).__name__}）']}
    return live_sources.collect(
        market, tickers, targets=targets, names=names, now=now, http=http,
        limits=limits, labels=live_sources.INTRADAY_LABELS, cache_path=cache_path,
        session=session, fetchers=fetchers)


def _near_duplicate(title, others):
    key = live_sources._title_key(title)
    return any(SequenceMatcher(None, key, live_sources._title_key(o)).ratio() >= 0.6
               for o in others)


def _morning_files(ws, market, now):
    """Read this leg's consumed morning sources.

    Returns `(loaded, sources, degraded)`: the documents that parsed, each
    source's status and freshness, and one degraded label per unreadable file.
    """
    sources, degraded = {}, []
    loaded = {}
    scans = live_plugins.service('scans')
    for name in CONSUMED:
        if FILE_MARKET.get(name) not in (None, market):
            continue
        doc, error = _read(scans.path(ws, name))
        if error:
            degraded.append(f'{name}（{error}）')
            sources[name] = {'status': error}
            continue
        written = _parse_time(doc.get('generated_at'))
        sources[name] = {'status': 'ok', **freshness(written, market, now)}
        loaded[name] = doc

    # factor-snapshots is an audit archive, not an input to this lane. Its
    # morning publication schedule cannot establish live source availability.
    # sentiment.json above is the consumed source and owns the health status.
    return loaded, sources, degraded


def _per_ticker_evidence(loaded, tickers, sources, market, now):
    """Per-ticker news rows from the three morning sources.

    Returns `(per_ticker, full_ticker)`: the summary's capped rows and the
    reference layer's full rows, both sorted primary-first then newest-first,
    every row carrying its `cite`.
    """
    per_ticker = {ticker: [] for ticker in tickers}
    full_ticker = {ticker: [] for ticker in tickers}

    graph = loaded.get('news_evidence_graph') or {}
    for event in graph.get('events') or []:
        ticker = str(event.get('ticker') or '')
        if ticker not in per_ticker:
            continue
        clock = event.get('publication_time') or {}
        published = clock.get('iso')
        if clock.get('precision') == 'date':
            parsed = _parse_time(published)
            published = parsed.astimezone(HKT).date().isoformat() if parsed else None
        row = {
            'source': 'news_evidence_graph', 'source_type': event.get('source_type'),
            'grade': graph_grade(event), 'direction': event.get('impact_direction'),
            'title': event.get('title'),
            'published_at': published,
            'time_precision': clock.get('precision'),
            'url': event.get('source_url'),
            'publisher': event.get('publisher'),
        }
        full_ticker[ticker].append(row)
    em = loaded.get('em_news') or {}
    for ticker, entry in (em.get('holdings_news') or {}).items():
        if ticker in full_ticker:
            for item in entry.get('items') or []:
                full_ticker[ticker].append({
                    'source': 'em_news', 'grade': 'soft', 'direction': None,
                    'title': item.get('title'), 'published_at': item.get('date'),
                    'url': item.get('url'), 'publisher': item.get('publisher')})
    digest = loaded.get('us_news_digest') or {}
    held_via = {via: base for base, vias in (digest.get('held_via') or {}).items()
                for via in vias}
    for base, items in (digest.get('raw_news_evidence') or {}).items():
        for ticker in {base, *[v for v, b in held_via.items() if b == base]}:
            if ticker in full_ticker:
                for item in items or []:
                    published = _parse_time(item.get('datetime'))
                    full_ticker[ticker].append({
                        'source': 'us_news_digest', 'grade': 'soft', 'direction': None,
                        'title': item.get('headline'), 'about': base,
                        'published_at': published.isoformat() if published else None,
                        'url': item.get('url'), 'publisher': item.get('publisher')})
    order = {'primary': 0, 'authoritative': 1, 'soft': 2}
    for ticker, rows in full_ticker.items():
        # Newest first, then (stable) by grade: primary before soft.
        rows.sort(key=lambda r: str(r.get('published_at') or ''), reverse=True)
        rows.sort(key=lambda r: order.get(r['grade'], 3))
        # The reference layer is where the model reads past the summary's three
        # rows a ticker, so its rows carry the same cite: without it there was
        # no time to copy, and the stale-citation gate never saw them (#2217).
        for r in rows:
            r.update(_citation(r.get('title'), r['source'], r.get('published_at'),
                              sources.get(r['source']) or {}, market, now,
                              r.get('time_precision')))
        per_ticker[ticker] = [
            {k: r[k] for k in ('grade', 'direction', 'title', 'source', 'publisher',
                               'published_at', 'time_precision', 'url', 'cite', 'stale') if r.get(k) or k == 'stale'}
            for r in rows[:MAX_ITEMS_PER_TICKER]]
    return per_ticker, full_ticker


def _attention(loaded, per_ticker):
    """Reddit and Google News counts for the tickers in this leg."""
    attention = {}
    for row in (loaded.get('sentiment') or {}).get('tickers') or []:
        if str(row.get('ticker')) in per_ticker:
            attention[row['ticker']] = {
                **({'reddit_mentions_7d': row.get('reddit_mentions_7d'),
                'reddit_status': row.get('reddit_status')}
                   if 'reddit_mentions_7d' in row or 'reddit_status' in row else {}),
                **({'reddit_sampled': True} if row.get('reddit_sampled') is True else {}),
                'google_news_en': len(row.get('google_news_en') or []),
                'google_news_zh': len(row.get('google_news_zh') or []),
            }
    return attention


def _market_view(macro, market):
    """Index quotes for this market, plus fear & greed when the file has it."""
    market_view = {key: {k: (macro.get(key) or {}).get(k) for k in ('price', 'change_pct')}
                   for key in (('hsi', 'hstech') if market == 'hk' else ('spx', 'nasdaq', 'vix'))
                   if macro.get(key)}
    if macro.get('fear_greed'):
        market_view['fear_greed'] = {k: macro['fear_greed'].get(k) for k in ('score', 'rating')}
    return market_view


def _market_flashes(now, fast_news, live):
    """Tier 1 market flashes: `(flashes, raw rows, status)`.

    An empty answer is reported as not fetched, a flash stamped in the future
    is dropped, and the list is capped at `MAX_FLASH_ITEMS`.
    """
    # Tier 1: market-level 7x24, one free request, not filtered by movers.
    # Fetched inside the tier 2 lane when there is one (same request, earlier).
    flashes, flash_status = [], 'ok'
    em_live = ((live or {}).get('raw') or {}).get('em_724') if fast_news is None else None
    if em_live is not None:
        rows = em_live.get('rows') or []
        if em_live.get('status') != 'ok':
            flash_status = f"failed: {em_live.get('status')}"
    else:
        try:
            if fast_news is None:
                from clawock.market_data import eastmoney_news  # noqa: PLC0415
                fast_news = eastmoney_news.em_fast_news
            rows = fast_news(limit=20) or []
        except Exception as exc:  # noqa: BLE001 — colour, never fatal
            rows, flash_status = [], f'failed: {type(exc).__name__}'
    if not rows and flash_status == 'ok':
        # The endpoint answers [] on its own failures; a live 7x24 list is
        # never empty, so empty is reported as not fetched.
        flash_status = 'empty_or_failed'
    for row in rows:
        when = _parse_time(str(row.get('date') or '').replace(' ', 'T'))
        age = (now - when).total_seconds() / 60 if when else None
        if age is not None and (age < -5 or age > FLASH_WINDOW_MINUTES):
            continue
        flashes.append({'title': row.get('title'), 'time': row.get('date'),
                        'cite': f"《{str(row.get('title'))[:60]}》（东财7×24，{row.get('date')}）"})
        if len(flashes) >= MAX_FLASH_ITEMS:
            break
    return flashes, rows, flash_status


def _apply_live_layer(live, per_ticker, flashes, now):
    """Tier 2 on top of tier 1: `(live_rows, flashes, sources, degraded)`.

    Live rows stay apart from the morning rows; a live flash older than the
    window or nearly the same title as one already listed is not added.
    """
    sources, degraded = {}, []
    # Tier 2: live per-ticker rows and a second 7x24 feed. Kept apart from the
    # morning rows (`tickers`), so a live item can never inherit a morning
    # file's time and a morning item can never pass as live.
    live_rows = None
    if live is not None:
        live_rows = {t: rows for t, rows in (live.get('tickers') or {}).items()
                     if t in per_ticker}
        sources.update({name: {**row, 'tier': 2}
                        for name, row in (live.get('sources') or {}).items()})
        degraded.extend(live.get('degraded') or [])
        extra = []
        for item in live.get('flashes') or []:
            when = _parse_time(item.get('published_at'))
            if (when is None or (now - when).total_seconds() / 60 > FLASH_WINDOW_MINUTES
                    or _near_duplicate(item['title'], [x['title'] for x in flashes])):
                continue
            extra.append({'title': item['title'],
                          'time': when.astimezone(HKT).strftime('%Y-%m-%d %H:%M'),
                          'source': item['source'], 'cite': item['cite']})
        flashes = sorted([*flashes, *extra[:MAX_EXTRA_FLASH_ITEMS]],
                         key=lambda f: str(f.get('time') or ''), reverse=True)
    return live_rows, flashes, sources, degraded


def collect(workspace, market, tickers, *, now=None, fast_news=None, live=None):
    """`{summary, full, degraded}` for this leg's `tickers`. Never raises.

    `live` is `collect_live`'s answer (tier 2, started earlier); without it the
    lane is tiers 0–1 exactly as before.
    """
    now = now or datetime.now(timezone.utc)
    tickers = [str(t) for t in tickers or [] if t]
    loaded, sources, degraded = _morning_files(Path(workspace), market, now)
    per_ticker, full_ticker = _per_ticker_evidence(loaded, tickers, sources, market, now)
    attention = _attention(loaded, per_ticker)
    macro = loaded.get('macro') or {}
    market_view = _market_view(macro, market)
    graph = loaded.get('news_evidence_graph') or {}
    em = loaded.get('em_news') or {}

    flashes, rows, flash_status = _market_flashes(now, fast_news, live)
    sources['em_724_live'] = {'status': flash_status, 'requests': 1}
    if flash_status != 'ok':
        degraded.append(f'东财7×24（{flash_status}）')
    live_rows, flashes, live_sources_seen, live_degraded = _apply_live_layer(
        live, per_ticker, flashes, now)
    sources.update(live_sources_seen)
    degraded.extend(live_degraded)

    summary = {
        'sources': sources,
        'tickers': per_ticker,
        'attention': attention,
        'market': market_view,
        'market_flashes': flashes,
        **({'live': live_sources.summarize(live_rows, per_ticker=MAX_LIVE_PER_TICKER),
            'live_rule': (
            '实时源（HKEXnews/SEC全文检索/Google新闻/Yahoo财经/同花顺）每条带发布方自己的时间：'
            '「盘中实时」=本时段开盘后发布，「开盘前旧闻」照样要带时间引用，'
            'SEC全文检索只有提交日（「时刻未知」，不许说成刚刚）。'
            '没列出的票=本档实时源没有它的条目；源没取到的写在 ⛔ 行。')}
           if live_rows is not None else {}),
            'morning_flashes': [
                {'title': i.get('title'), **_citation(i.get('title'), 'em_news 7×24',
                                                       i.get('date') or i.get('showtime'),
                                                       sources.get('em_news') or {}, market, now)}
                for i in (em.get('market_724') or [])[:MAX_MARKET_ITEMS]],
            'rule': ('引用任何一条都照抄它的 cite（条目自己的发布时间或时间缺口）；标为开盘前旧闻的条目，'
                 '不许说成盘中/最新消息。grade: primary 一手披露 > authoritative 权威 > soft 软消息/情绪。'),
    }
    # The market-level families are quotable like the per-ticker ones, so each
    # row carries the same `cite` and the postflight label gate can read it.
    full = {'tickers': full_ticker, 'sentiment': [
        row for row in (loaded.get('sentiment') or {}).get('tickers') or []
        if str(row.get('ticker')) in per_ticker], 'macro': macro,
        'graph_market_events': [
            {**e, **_citation(e.get('title'), 'news_evidence_graph',
                                (e.get('publication_time') or {}).get('iso'),
                                sources.get('news_evidence_graph') or {}, market, now,
                                (e.get('publication_time') or {}).get('precision'))}
            for e in graph.get('events') or [] if e.get('ticker') == 'MARKET'],
        'em_market_724': [
            {**i, **_citation(i.get('title'), 'em_news 7×24',
                                i.get('date') or i.get('showtime'),
                                sources.get('em_news') or {}, market, now)}
            for i in em.get('market_724') or []],
        'market_flashes_raw': [
            {**r, **_citation(r.get('title'), '东财7×24',
                                str(r.get('date') or '').replace(' ', 'T'),
                                {}, market, now)}
            for r in rows]}
    if live_rows is not None:
        full['live'] = {'tickers': live_rows, 'flashes': live.get('flashes') or [],
                        'requests': live.get('requests') or [],
                        'elapsed_s': live.get('elapsed_s'), 'as_of': live.get('as_of')}
    # The card names an unread source without its error (`information_gap_line`);
    # the labels as collected, exception class included, stay here for audit.
    full['degraded'] = list(degraded)
    return {'summary': summary, 'full': full, 'degraded': degraded}


def stale_titles(summary, full=None):
    """Title fragments of stale items, for the postflight label check.

    `full` is the reference layer (`information_full`): the summary keeps three
    morning rows and four live rows a ticker; the model can quote the rest,
    so the gate reads both per-ticker full families (#2217, #2228) and the
    market-level ones, the live lane's flashes included (#2568, #2593). A `macro_schedule` event is a calendar
    entry for a coming release, not a headline, and is not held to the label.
    """
    out = []
    sources = (summary or {}).get('sources') or {}
    for rows in [*((summary or {}).get('tickers') or {}).values(),
                 *((summary or {}).get('live') or {}).values(),
                 *((full or {}).get('tickers') or {}).values(),
                 *(((full or {}).get('live') or {}).get('tickers') or {}).values()]:
        for row in rows:
            if _was_stale(row) and row.get('title'):
                out.append(str(row['title']))
    market_rows = [row for family in ('graph_market_events', 'em_market_724', 'market_flashes_raw')
                   for row in (full or {}).get(family) or []]
    # The second 7×24 feed (同花顺) lands in the live lane, not in the families above (#2593).
    market_rows += ((full or {}).get('live') or {}).get('flashes') or []
    for row in market_rows:
        if (_was_stale(row) and row.get('title')
                and row.get('event_type') != 'macro_schedule'):
            out.append(str(row['title']))
    for row in (summary or {}).get('morning_flashes') or []:
        if row.get('title') and row.get('stale', (sources.get('em_news') or {}).get('stale')):
            out.append(str(row['title']))
    return out
