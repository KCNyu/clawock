"""Current producer boundaries and read-only replay of archived inputs."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from clawock import prose_claims, research_records
from clawock.decision import ledger, shadow
from clawock.evidence import intraday_information as information
from clawock.evidence import news_evidence_graph as graph
from clawock.harness import brief_render
from clawock.market_data import hk_analysis, news_facts as facts, us_analysis
from clawock.portfolio.math import CashInputError, cash_adjustment_kind
from clawock.reporting import intraday, morning


@pytest.mark.parametrize('version', [None, True, 1, '2', 2.0, 3])
def test_archives_cannot_author_or_replace_artifacts(tmp_path, version):
    ctx = {} if version is None else {prose_claims.FIELD: version}
    assert prose_claims.archive_only(ctx)
    assert not prose_claims.archive_only({prose_claims.FIELD: 2})
    for adapter in (intraday, morning):
        detail = {}
        assert adapter.save(tmp_path, {}, ctx, 'untrusted', detail) == 'fallback_deterministic_card'
        assert detail['fallback_reason'] == 'archived_context'
    issues, body = brief_render.render_from_workspace(tmp_path, '2026-01-01', context=ctx)
    assert issues and body is None
    assert not list(tmp_path.iterdir())


def test_real_fetch_adapters_do_not_score_headlines(monkeypatch):
    rows = [{'headline': 'profit growth bullish record upgrade'}]
    response = SimpleNamespace(json=lambda: rows)
    for module in (hk_analysis, us_analysis):
        monkeypatch.setattr(module.SESSION, 'get', lambda *a, **kw: response)
    hk = hk_analysis.get_finnhub_news('00700', 'test')
    us = us_analysis.get_news('ABC', 'test')
    assert hk == us == [{**rows[0], facts.FIELD: 1, 'sentiment_score': None}]
    assert us_analysis.news_sentiment(rows)[1] == 'positive'
    assert us_analysis.news_sentiment(us) == (0, 'unknown')
    assert hk_analysis.news_sentiment(hk) == 'unknown'
    scored = facts.company_news([{**rows[0], 'sentiment_score': -2}])
    assert us_analysis.news_sentiment(scored) == (-2, 'neutral')
    assert hk_analysis.news_sentiment(scored) == 'negative'
    assert us_analysis.news_sentiment(scored * 2) == (-4, 'negative')
    for bad in [rows + scored, [{facts.FIELD: 1}], [{'sentiment_score': 1}],
                [{facts.FIELD: 1, 'sentiment_score': True}]]:
        with pytest.raises(ValueError):
            us_analysis.news_sentiment(bad)


def test_attribution_never_reads_subject_or_query():
    article = dict(title='Epoch Times', publisher='Reuters', url='https://notepochtimes.com/?via=ntdtv.com',
                   readings=[])
    assert research_records.record_conflicts('news', article, {})
    ctx = {prose_claims.FIELD: 2}
    assert not research_records.record_conflicts('news', article, ctx)
    for change in [dict(publisher=''), dict(publisher='Epoch Times'), dict(url='https://www.ntdtv.com/123')]:
        assert research_records.record_conflicts('news', {**article, **change}, ctx)
    assert facts.source_type('finnhub', 'not Reuters', 'https://sec.gov.other/?x=reuters.com') == 'finnhub_syndication'
    assert facts.source_type('finnhub', '', 'https://www.sec.gov/a') == 'sec_filing'
    assert facts.source_type('finnhub', 'Reuters', '') == 'reuters_bloomberg_wire'
    assert not information._was_stale({'cite': '开盘前旧闻', 'stale': False})
    assert information._was_stale({'cite': 'different rendering', 'stale': True})
    assert information._was_stale({'cite': '开盘前旧闻'})


def test_news_schema_rejects_partial_and_forged_metadata(monkeypatch):
    item = facts.attach(dict(origin='finnhub', headline='SEC investigation',
                             datetime=1785052800), 'finnhub')
    doc = {facts.FIELD: 1, 'raw_news_evidence': {'ABC': [item]}}
    monkeypatch.setattr(graph, '_scan', lambda path: doc)
    def read():
        return graph.collect_us_news_events(graph.load_policy(), {})
    for key in ('classify_event', 'classify_impact', 'source_type'):
        monkeypatch.setattr(graph, key, lambda *a: pytest.fail('legacy parser'))
    event, = read()
    assert event['event_type'] == 'other' and event['impact_direction'] == 'unknown'
    for row in [{}, {**item, 'origin': 'sec_filing', 'news_facts': facts.facts('sec_filing')},
                {**item, 'news_facts': dict(item['news_facts'], body='hidden')},
                {**item, 'news_facts': dict(item['news_facts'], source_type='sec_filing')}]:
        doc['raw_news_evidence']['ABC'] = [row]
        with pytest.raises(ValueError):
            read()
    doc.update(raw_news_evidence={}, digest_markdown='- **ABC**: old fallback')
    assert not read()
    doc[facts.FIELD] = True
    with pytest.raises(ValueError):
        read()


def test_known_event_reuses_id_only_after_source_and_time_match():
    policy = graph.load_policy()
    values = dict(ticker='ABC', title='ABC SEC investigation', origin='finnhub',
                  published_at='2026-07-26T08:00:00Z', source='Wire')
    old = graph.make_event(policy, **values)
    archive = [{'events': [dict(old, published_at=old['publication_time']['iso'])]}]
    before = deepcopy(archive)
    for change in [{}, dict(source='Wire B'), dict(event_time='2026-07-27T08:00:00Z')]:
        event = graph.make_event(policy, **{**values, **change}, facts=facts.facts('finnhub'))
        assert event['event_id'] != old['event_id']
        graph.bind_prior_events([event], archive)
        assert (event['event_id'] == old['event_id']) == (not change)
        assert event['event_type'] == ('other' if change else 'regulatory')
    assert archive == before


def test_registered_strategy_is_required_and_stable(tmp_path, monkeypatch):
    action = {'ticker': 'ABC', 'action': 'watch', 'rationale': 'breach'}
    day = '2026-12-18'
    old = ledger.legacy_action_to_decision(action, day)
    assert old['strategy_id'] == 'risk_rebalance'
    monkeypatch.setattr(ledger, 'infer_strategy', lambda *_: pytest.fail('legacy classifier'))
    def normalize(row):
        return ledger.normalize_authored_plan({'date': day, 'decisions': [row]}, tmp_path / 'ledger')
    for value in [None, [], 'invalid']:
        with pytest.raises(ValueError, match='strategy_id'):
            normalize(dict(action, strategy_id=value))
    typed = dict(action, strategy_id=old['strategy_id'])
    assert normalize(typed)['decisions'][0]['decision_id'] == old['decision_id']


def test_kind_supersedes_note_and_is_required_for_new_cash():
    row = dict(date='2026-12-18', amount=1, note='dividend')
    assert cash_adjustment_kind(row) is None
    for value in [{}, dict(kind='other'), dict(kind=[])]:
        with pytest.raises(CashInputError):
            cash_adjustment_kind(dict(row, date='2026-12-19', **value))
    rows = [dict(row, kind='external_flow'), dict(row, kind='unclassified')]
    book = {'portfolios': {'us_stocks': {'cash_adjustments': rows}}}
    results = shadow._cash_adjustments(book, 'US', {'US': {'portfolio_key': 'us_stocks', 'currency': 'USD'}})
    assert [item['kind'] for item in results] == ['external_flow', 'unclassified']
