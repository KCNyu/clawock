"""Focused producer tests for quiet runs versus genuine source outages."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
import requests

from clawock.automation import influencer as fetch_influencer_feed
from clawock.automation import news_digest as gh_action_news_digest
from clawock.publish import artifacts as validate_sidecars
from clawock.market_data import sentiment as fetch_sentiment


class _Empty200:
    status_code = 200
    text = '<rss><channel></channel></rss>'

    @staticmethod
    def raise_for_status():
        pass

    @staticmethod
    def json():
        return {'data': {'children': []}}


def _portfolio(path):
    path.write_text(json.dumps({
        'portfolios': {
            'us_stocks': {'holdings': [{'ticker': 'AAPL', 'shares': 1}]},
            'hk_stocks': {'holdings': []},
        },
    }), encoding='utf-8')
    return path


def _run_sentiment(tmp_path, monkeypatch, get):
    output = tmp_path / 'sentiment.json'
    monkeypatch.setattr(fetch_sentiment, 'load_tickers', lambda _workspace: [{
        'ticker': 'AAPL', 'name': 'Apple', 'region': 'us_stocks',
    }])
    monkeypatch.setattr(fetch_sentiment.requests, 'get', get)
    monkeypatch.setattr(fetch_sentiment.time, 'sleep', lambda _seconds: None)
    fetch_sentiment.main(['--workspace', str(tmp_path), '--output', str(output)])
    return output, json.loads(output.read_text(encoding='utf-8'))


def test_sentiment_producer_marks_quiet_news_without_retired_archive(
        tmp_path, monkeypatch):
    output, payload = _run_sentiment(
        tmp_path, monkeypatch, lambda *args, **kwargs: _Empty200())

    assert payload['source_status'] == {
        'google_news': 'ok',
    }
    assert payload['sources'] == ['google-news-rss']
    assert 'reddit' not in json.dumps(payload)
    validate_sidecars.validate_sentiment(
        output, _portfolio(tmp_path / 'portfolio.json'))


def test_sentiment_producer_marks_total_http_outage_failed(
        tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise requests.ConnectionError('network unavailable')

    output, payload = _run_sentiment(tmp_path, monkeypatch, fail)

    assert payload['source_status'] == {
        'google_news': 'failed',
    }
    with pytest.raises(AssertionError, match='sentiment: all sources failed'):
        validate_sidecars.validate_sentiment(
            output, _portfolio(tmp_path / 'portfolio.json'))


def _quiet_statuses(**overrides):
    """Every known source quiet, then the caller's overrides.

    Built from the producer roster so adding a source does not silently turn a
    "one source is down" test into a network call to the new fetcher.
    """
    statuses = {spec['key']: 'success_empty'
                for spec in fetch_influencer_feed._sources()}
    statuses.update(overrides)
    return statuses


def _run_influencer(tmp_path, monkeypatch, statuses, previous=None):
    output = tmp_path / 'influencer.json'
    if previous is not None:
        output.write_text(json.dumps(previous), encoding='utf-8')
    monkeypatch.setattr(fetch_influencer_feed, 'OUT_FILE', str(output))
    monkeypatch.setattr(
        fetch_influencer_feed, 'fetch_trump',
        lambda _cutoff: ([], statuses['trump']))
    monkeypatch.setattr(
        fetch_influencer_feed, 'fetch_musk',
        lambda: ([], statuses['musk']))
    monkeypatch.setattr(
        fetch_influencer_feed, 'fetch_ark',
        lambda _cutoff=None: ([], statuses['ark']))
    monkeypatch.setattr(
        fetch_influencer_feed, 'fetch_persona',
        lambda spec, _cutoff: ([], statuses[spec['key']]))
    monkeypatch.setattr(fetch_influencer_feed, 'load_holdings', lambda: [])
    monkeypatch.setattr(
        fetch_influencer_feed, 'llm_filter',
        lambda _candidates, _held: {})
    fetch_influencer_feed.main([])
    return output, json.loads(output.read_text(encoding='utf-8'))


def test_influencer_producer_quiet_success_empty_passes(tmp_path, monkeypatch):
    output, payload = _run_influencer(
        tmp_path, monkeypatch, _quiet_statuses(serenity='failed'))

    assert payload['items'] == []
    validate_sidecars.validate_influencer(output)


def test_influencer_producer_total_outage_is_rejected(tmp_path, monkeypatch):
    statuses = {key: 'failed' for key in _quiet_statuses()}
    output, payload = _run_influencer(tmp_path, monkeypatch, statuses)

    assert payload['items'] == []
    with pytest.raises(AssertionError, match='influencer: all sources failed'):
        validate_sidecars.validate_influencer(output)


def test_influencer_failed_sources_do_not_republish_previous_items(
        tmp_path, monkeypatch):
    fresh = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    stale = (datetime.now(timezone.utc) - timedelta(hours=72)).isoformat()
    previous = {
        'items': [
            {'author': 'Trump', 'text': 'fresh statement', 'published': fresh},
            {'author': 'Musk', 'text': 'stale statement', 'published': stale},
        ],
    }
    output, payload = _run_influencer(
        tmp_path, monkeypatch,
        _quiet_statuses(trump='failed', musk='failed'),
        previous=previous)

    assert payload['items'] == []
    assert payload['source_status']['trump'] == 'failed'
    assert payload['source_status']['musk'] == 'failed'
    validate_sidecars.validate_influencer(output)


def _news_portfolio(path):
    path.write_text(json.dumps({
        'portfolios': {
            'us_stocks': {'holdings': [{'ticker': 'AAPL', 'shares': 1}]},
        },
    }), encoding='utf-8')


def test_news_producer_writes_explicit_quiet_artifact(tmp_path, monkeypatch):
    _news_portfolio(tmp_path / 'portfolio.json')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(
        gh_action_news_digest, 'fetch_news',
        lambda _tickers, since_days=2: (
            {'AAPL': []},
            {'AAPL': {
                'finnhub': 'failed',
                'google_news': 'success_empty',
            }},
        ))
    monkeypatch.setattr(
        gh_action_news_digest, 'chat',
        lambda **kwargs: pytest.fail('quiet news run must not call the LLM'))

    gh_action_news_digest.main([])

    output = tmp_path / 'assets/data/us_news_digest.json'
    payload = json.loads(output.read_text(encoding='utf-8'))
    assert payload['no_material_news'] is True
    assert payload['digest_markdown'] == ''
    validate_sidecars.validate_news_digest(
        output,
        now=datetime.fromisoformat(payload['generated_at']).replace(
            tzinfo=timezone.utc) + timedelta(hours=1))


def test_news_producer_total_source_outage_fails_without_writing(
        tmp_path, monkeypatch):
    _news_portfolio(tmp_path / 'portfolio.json')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(
        gh_action_news_digest, 'fetch_news',
        lambda _tickers, since_days=2: (
            {'AAPL': []},
            {'AAPL': {
                'finnhub': 'failed',
                'google_news': 'failed',
            }},
        ))

    with pytest.raises(RuntimeError, match='news: all sources failed'):
        gh_action_news_digest.main([])

    assert not (tmp_path / 'assets/data/us_news_digest.json').exists()


def test_news_only_readers_do_not_expect_forum_coverage(tmp_path):
    from clawock.strategies.plugins.sentiment import Sentiment
    from clawock.publish.dashboard import _inspect_subsource_issues
    from clawock.decision.packet import _sentiment_view
    from clawock.evidence.intraday_information import _attention

    scan = {'generated_at': datetime.now(timezone.utc).isoformat(),
            'sources': ['google-news-rss'], 'source_status': {'google_news': 'ok'},
            'tickers': [{'ticker': 'ABC', 'google_news_en': [{'title': 'New product'}]},
                        {'ticker': 'XYZ', 'google_news_en': []}]}
    path = tmp_path / 'assets/data/sentiment.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(scan))
    answer = Sentiment(36).attention(tmp_path, lambda _: {})
    rows = answer['reading']['tickers']
    assert len(rows) == 1 and answer['detail']['unanswered'] == 0
    assert 'reddit' not in json.dumps([rows, _sentiment_view(rows, 'ABC', 'ABC'),
                                      _attention({'sentiment': scan}, {'ABC'})])
    assert not _inspect_subsource_issues(path.name, scan)
    scan['source_status']['google_news'] = 'failed'
    assert _inspect_subsource_issues(path.name, scan)
