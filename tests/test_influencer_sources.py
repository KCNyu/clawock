"""The 2026-09 source additions to the influence radar.

Three properties matter and none of them is visible from the workflow contract:

1. ARK's daily trades are aggregated per ticker for the LATEST session only
   (a fund that last traded last week must not smuggle an older date in), dust
   below the percent threshold is dropped, and a total interface failure is
   `failed` (→ the producer reports a missing reading) while a quiet session is
   `success_empty` (→ nothing is resurrected).
2. Persona news items are second-hand headlines, so they must pass the same
   48h window as everything else even though Google News' own `when:2d`
   operator is already in the query.
3. A chatty source cannot eat the whole candidate batch: before per-source
   budgets existed, Trump alone could fill MAX_CANDIDATES and every newly
   added source would never reach the LLM call.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from clawock.automation import influencer as inf


class _Resp:
    def __init__(self, payload=None, status_code=200):
        self._payload = payload or {}
        self.status_code = status_code

    def json(self):
        return self._payload


def _trade(fund, day, ticker, direction, shares, percent, company='Co'):
    return {'fund': fund, 'date': day, 'ticker': ticker, 'company': company,
            'direction': direction, 'shares': shares, 'etf_percent': percent}


def test_ark_keeps_only_the_latest_session_per_ticker(monkeypatch):
    today = datetime.now(timezone.utc).date()
    latest = (today - timedelta(days=1)).isoformat()
    older = (today - timedelta(days=4)).isoformat()
    payloads = {
        'ARKK': [_trade('ARKK', latest, 'COIN', 'Buy', 4200, 0.031, 'Coinbase'),
                 _trade('ARKK', latest, 'SLMT', 'Sell', 7035, 0.0004),
                 _trade('ARKK', older, 'TSLA', 'Sell', 900, 0.4)],
        'ARKW': [_trade('ARKW', latest, 'COIN', 'Buy', 700, 0.012, 'Coinbase')],
    }

    def fake_get(url, params=None, **kwargs):
        return _Resp({'trades': payloads.get(params['symbol'], [])})

    monkeypatch.setattr(inf.requests, 'get', fake_get)

    items, status = inf.fetch_ark()

    assert status == 'success'
    assert len(items) == 1                      # 一只票一条，多只 ETF 合并
    item = items[0]
    assert '(COIN)' in item['text'] and '买入' in item['text']
    assert 'ARKK 4,200 股' in item['text'] and 'ARKW 700 股' in item['text']
    assert 'TSLA' not in item['text']           # 上一交易日的动作被丢掉
    assert 'SLMT' not in item['text']           # 0.5bp 以下的碎单不进雷达
    assert item['published'] == f'{latest}T20:00:00+00:00'   # 交易日，不是抓取时刻
    assert item['origin'] == 'ark-funds'


def test_ark_interface_outage_is_failed_but_quiet_session_is_empty(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError('network unavailable')

    monkeypatch.setattr(inf.requests, 'get', boom)
    assert inf.fetch_ark() == ([], 'failed')

    monkeypatch.setattr(inf.requests, 'get',
                        lambda *args, **kwargs: _Resp({'trades': []}))
    assert inf.fetch_ark() == ([], 'success_empty')


def test_ark_treats_a_http_error_as_failure_not_as_a_quiet_day(monkeypatch):
    monkeypatch.setattr(inf.requests, 'get',
                        lambda *args, **kwargs: _Resp({}, status_code=503))
    assert inf.fetch_ark() == ([], 'failed')


def test_persona_news_respects_the_shared_lookback(monkeypatch):
    cutoff = datetime.now(timezone.utc) - timedelta(hours=inf.LOOKBACK_HOURS)
    fresh = (datetime.now(timezone.utc) - timedelta(hours=3))
    stale = (datetime.now(timezone.utc) - timedelta(days=6))
    spec = inf.PERSONA_SOURCES[0]
    monkeypatch.setattr(inf, 'fetch_google_news', lambda *a, **kw: ([
        {'title': 'fresh headline', 'published': fresh.strftime(
            '%a, %d %b %Y %H:%M:%S GMT'), 'source': 'HKET', 'url': 'u1'},
        {'title': 'week-old headline', 'published': stale.strftime(
            '%a, %d %b %Y %H:%M:%S GMT'), 'source': 'HKET', 'url': 'u2'},
    ], 'ok'))

    items, status = inf.fetch_persona(spec, cutoff)

    assert status == 'success'
    assert [it['text'] for it in items] == ['fresh headline']
    assert items[0]['author'] == spec['author']
    assert items[0]['origin'] == 'gnews-rss'


def test_persona_source_failure_is_reported_as_failed(monkeypatch):
    monkeypatch.setattr(inf, 'fetch_google_news',
                        lambda *a, **kw: ([], 'failed'))
    assert inf.fetch_persona(inf.PERSONA_SOURCES[0],
                             datetime.now(timezone.utc)) == ([], 'failed')


def _item(author, text):
    return {'author': author, 'text': text, 'published': '', 'url': ''}


def test_chatty_source_cannot_crowd_the_others_out(tmp_path, monkeypatch):
    """The reason per-source caps exist: one loud source used to fill the batch."""
    monkeypatch.setattr(inf, 'OUT_FILE', str(tmp_path / 'influencer.json'))
    monkeypatch.setattr(inf, 'load_holdings', lambda: [])
    flood = [_item('Trump', f'trump statement {i}') for i in range(60)]
    monkeypatch.setattr(inf, 'fetch_trump', lambda _cutoff: (flood, 'success'))
    monkeypatch.setattr(inf, 'fetch_musk', lambda: ([], 'success_empty'))
    monkeypatch.setattr(inf, 'fetch_ark', lambda _cutoff=None: (
        [_item('Cathie Wood', 'ark trade')], 'success'))
    monkeypatch.setattr(inf, 'fetch_serenity', lambda _cutoff: ([], 'success_empty'))
    monkeypatch.setattr(inf, 'fetch_persona', lambda spec, _cutoff: (
        [_item(spec['author'], f"{spec['key']} headline")], 'success'))
    seen = {}

    def fake_filter(candidates, _held):
        seen['candidates'] = candidates
        return {}

    monkeypatch.setattr(inf, 'llm_filter', fake_filter)
    inf.main([])

    candidates = seen['candidates']
    assert len(candidates) <= inf.MAX_CANDIDATES
    authors = {c['author'] for c in candidates}
    assert authors == {'Trump', 'Cathie Wood', '段永平', '洪灏', 'Burry', 'Pelosi'}
    trump_cap = next(s['cap'] for s in inf._sources() if s['key'] == 'trump')
    assert sum(1 for c in candidates if c['author'] == 'Trump') == trump_cap

    payload = json.loads((tmp_path / 'influencer.json').read_text(encoding='utf-8'))
    # Every source reports a status, and the two maps share one key set: the
    # frontend/validator read them positionally, so a source added to one and
    # not the other is a silent lie about coverage.
    assert set(payload['sources']) == set(payload['source_status'])
    assert set(payload['source_status']) == {s['key'] for s in inf._sources()}


def _quiet_sources(monkeypatch, persona_items):
    monkeypatch.setattr(inf, 'fetch_trump', lambda _cutoff: ([], 'success_empty'))
    monkeypatch.setattr(inf, 'fetch_musk', lambda: ([], 'success_empty'))
    monkeypatch.setattr(inf, 'fetch_ark', lambda _cutoff=None: ([], 'success_empty'))
    monkeypatch.setattr(inf, 'fetch_serenity', lambda _cutoff: ([], 'success_empty'))
    monkeypatch.setattr(inf, 'fetch_persona', lambda spec, _cutoff: (
        [dict(_item(spec['author'], f"{spec['key']} {t}"), published=datetime.now(timezone.utc).isoformat())
         for t in persona_items], 'success'))


def test_a_failed_filter_never_publishes_unscored_items(tmp_path, monkeypatch):
    """Measured 2026-09-01..12: 5 of 19 feeds went out raw (relevance null, no
    holding match) whenever MiniMax 429'd. A failed filter publishes neither old
    scored items nor unscored candidates."""
    out = tmp_path / 'influencer.json'
    monkeypatch.setattr(inf, 'OUT_FILE', str(out))
    monkeypatch.setattr(inf, 'load_holdings', lambda: [])
    now = datetime.now(timezone.utc)
    fresh = dict(_item('Burry', 'scored and recent'), relevance=70,
                 published=now.isoformat(), tickers=['NVDA'], held=[], new_ideas=['NVDA'])
    stale = dict(_item('Pelosi', 'scored but too old'), relevance=90,
                 published=(now - timedelta(hours=inf.LOOKBACK_HOURS + 5)).isoformat())
    unscored = dict(_item('Musk', 'raw from an earlier failure'), relevance=None,
                    published=now.isoformat())
    out.write_text(json.dumps({'items': [fresh, stale, unscored]}), encoding='utf-8')
    _quiet_sources(monkeypatch, ['headline one', 'headline two'])
    monkeypatch.setattr(inf, 'llm_filter', lambda candidates, _held: {})

    inf.main([])
    payload = json.loads(out.read_text(encoding='utf-8'))

    assert payload['llm_filtered'] is False
    assert payload['llm_filter_status'] == 'failed'
    assert payload['items'] == []
    assert all(it.get('relevance') is not None for it in payload['items'])


def test_a_working_filter_reports_ok(tmp_path, monkeypatch):
    out = tmp_path / 'influencer.json'
    monkeypatch.setattr(inf, 'OUT_FILE', str(out))
    monkeypatch.setattr(inf, 'load_holdings', lambda: [])
    _quiet_sources(monkeypatch, ['headline'])
    monkeypatch.setattr(inf, 'llm_filter', lambda candidates, _held: {
        i: {'tickers': [], 'held': [], 'new_ideas': [], 'sectors': [],
            'sector_holdings': [], 'stance': 'neutral', 'relevance': 60, 'summary_cn': 'x'}
        for i, _c in enumerate(candidates)})

    inf.main([])
    payload = json.loads(out.read_text(encoding='utf-8'))
    assert payload['llm_filter_status'] == 'ok'
    assert payload['items'] and all(it['relevance'] == 60 for it in payload['items'])
    assert not any(it.get('retained_from_previous') for it in payload['items'])


def test_all_invalid_relevance_is_a_failed_filter(tmp_path, monkeypatch):
    out = tmp_path / 'influencer.json'
    monkeypatch.setattr(inf, 'OUT_FILE', str(out))
    monkeypatch.setattr(inf, 'load_holdings', lambda: [])
    _quiet_sources(monkeypatch, ['headline'])
    monkeypatch.setattr(inf, 'llm_filter', lambda candidates, _held: {
        i: {'relevance': None} for i, _ in enumerate(candidates)
    })
    inf.main([])
    payload = json.loads(out.read_text(encoding='utf-8'))
    assert payload['llm_filter_status'] == 'failed'
    assert payload['llm_filtered'] is False


def test_routine_ark_rebalancing_is_capped_below_the_news(tmp_path, monkeypatch):
    """Measured on GHA run 34704653236: the model scored every 0.01-0.09% ARK
    rebalance 78-82, so eight dust trades sat on top of the whole card. The cap
    is code's job — the model has no way to know what an ordinary ARK day looks
    like — but a holding hit must never be capped."""
    monkeypatch.setattr(inf, 'OUT_FILE', str(tmp_path / 'influencer.json'))
    monkeypatch.setattr(inf, 'load_holdings', lambda: [
        {'ticker': 'CRCL', 'name': 'Circle', 'region': 'US'}])
    routine = dict(_item('Cathie Wood', 'ARK 调仓：卖出 Twist(TWST)'),
                   origin='ark-funds', etf_percent=0.03)
    big = dict(_item('Cathie Wood', 'ARK 调仓：买入 Circle(CRCL)'),
               origin='ark-funds', etf_percent=0.4)
    monkeypatch.setattr(inf, 'fetch_trump', lambda _cutoff: ([], 'success_empty'))
    monkeypatch.setattr(inf, 'fetch_musk', lambda: ([], 'success_empty'))
    monkeypatch.setattr(inf, 'fetch_ark', lambda _cutoff=None: ([routine, big], 'success'))
    monkeypatch.setattr(inf, 'fetch_serenity', lambda _cutoff: ([], 'success_empty'))
    monkeypatch.setattr(inf, 'fetch_persona', lambda spec, _cutoff: ([], 'success_empty'))
    monkeypatch.setattr(inf, 'llm_filter', lambda candidates, _held: {
        i: {'tickers': ['TWST'] if 'TWST' in c['text'] else ['CRCL'],
            'held': [], 'new_ideas': [], 'sectors': [], 'sector_holdings': [],
            'stance': 'sell', 'relevance': 82, 'summary_cn': 'x'}
        for i, c in enumerate(candidates)})

    inf.main([])
    payload = json.loads((tmp_path / 'influencer.json').read_text(encoding='utf-8'))
    by_ticker = {tuple(it['tickers']): it['relevance'] for it in payload['items']}

    assert by_ticker[('TWST',)] == inf.ARK_ROUTINE_RELEVANCE_CAP
    assert by_ticker[('CRCL',)] == 82          # 撞持仓：不封顶


def test_a_leveraged_etf_holding_counts_its_underlying_as_held(tmp_path, monkeypatch):
    """#1917: the prompt tells the model to match RKLX as RKLB; the code then
    verified `held` against raw tickers only, so the model's correct answer
    became a new idea and the 撞持仓 hit was lost."""
    (tmp_path / 'portfolio.json').write_text(json.dumps({'portfolios': {
        'us_stocks': {'holdings': [{'ticker': 'RKLX', 'name': 'RKLB 2x', 'shares': 10}]},
        'hk_stocks': {'holdings': []},
    }}), encoding='utf-8')
    monkeypatch.setattr(inf, 'WS_ROOT', str(tmp_path))
    monkeypatch.setattr(inf, 'OUT_FILE', str(tmp_path / 'influencer.json'))
    _quiet_sources(monkeypatch, ['Rocket Lab wins a launch contract'])
    seen = {}

    def fake_filter(candidates, held):
        seen['held'] = held
        return {i: {'tickers': ['RKLB'], 'held': ['RKLB'], 'new_ideas': [],
                    'sectors': [], 'sector_holdings': [], 'stance': 'bullish',
                    'relevance': 80, 'summary_cn': 'x'}
                for i, _c in enumerate(candidates)}

    monkeypatch.setattr(inf, 'llm_filter', fake_filter)
    inf.main([])
    payload = json.loads((tmp_path / 'influencer.json').read_text(encoding='utf-8'))

    assert seen['held'] == [{'ticker': 'RKLX', 'name': 'RKLB 2x', 'region': 'US',
                             'underlying': 'RKLB'}]
    assert payload['items']
    for item in payload['items']:
        assert item['held'] == ['RKLB'] and item['new_ideas'] == []


def test_ark_origin_gets_its_own_non_primary_source_tier():
    """ARK daily trades are a genuine primary record, but promoting them into
    the evidence graph's PRIMARY_SOURCE_TYPES would let them satisfy the
    primary gate for entries/early-trend decisions — a trading-behaviour change
    this source addition is not asking for. Lock the conservative choice in."""
    from clawock.evidence.news_evidence_graph import (
        PRIMARY_SOURCE_TYPES, source_type)

    assert source_type('ark-funds') == 'ark_daily_trade'
    assert 'ark_daily_trade' not in PRIMARY_SOURCE_TYPES


def test_serenity_blocked_rss_uses_public_index(monkeypatch):
    cutoff = datetime(2026, 12, 11, tzinfo=timezone.utc)
    post = {'post_date': cutoff.isoformat(), 'title': 'Public',
            'canonical_url': 'https://example.org/p', 'audience': 'everyone'}
    posts = [post, dict(post, audience='paid'), dict(post, post_date='2026-12-01')]
    for response, status in [(_Resp({'posts': posts}), 'success'),
                             (_Resp({'posts': posts[2:]}), 'success_empty'),
                             (_Resp(status_code=403), 'failed'), (_Resp(), 'failed')]:
        replies = iter([_Resp(status_code=403), response, _Resp(status_code=403)])
        monkeypatch.setattr(inf.requests, 'get', lambda *a, **kw: next(replies))
        items, actual = inf.fetch_serenity(cutoff)
        assert actual == status
        assert [item['text'] for item in items] == (['Public'] if status == 'success' else [])


def test_serenity_archive_after_both_endpoints_blocked(monkeypatch):
    cutoff = datetime(2026, 12, 11, tzinfo=timezone.utc)
    post = {'post_date': cutoff.isoformat(), 'title': 'Public',
            'canonical_url': 'https://example.org/p', 'audience': 'everyone'}
    replies = iter([_Resp(status_code=403), _Resp(status_code=403),
                    _Resp({'posts': [post, dict(post, audience='paid')]})])
    monkeypatch.setattr(inf.requests, 'get', lambda *a, **kw: next(replies))
    items, status = inf.fetch_serenity(cutoff)
    assert status == 'success' and [item['text'] for item in items] == ['Public']
