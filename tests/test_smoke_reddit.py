"""The probe exercises the same request and payload checks as the producer."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ops' / 'ci'))
import smoke_reddit  # noqa: E402
from clawock.market_data import sentiment  # noqa: E402


def _response(code, data):
    class Response(requests.Response):
        def json(self):
            return data

    result = Response()
    result.status_code = code
    return result


@pytest.mark.parametrize('code, expected', [(403, 0), (429, 0), (400, 1), (404, 1), (422, 1), (502, 1)])
def test_probe_only_warns_for_block_and_throttle(monkeypatch, capsys, code, expected):
    monkeypatch.setattr(requests, 'get', lambda *args, **kwargs: _response(code, {}))
    assert smoke_reddit.main() == expected
    assert ('::error::' if expected else '::warning::') in capsys.readouterr().out


def test_probe_fails_with_archive_error_detail_for_non_timeout_422_and_400(monkeypatch, capsys):
    for code, detail in (
        (400, "'after' must be a valid date (epoch, ISO, or relative)"),
        (422, 'Unsupported query filter'),
    ):
        waits = []
        monkeypatch.setattr(sentiment.time, 'sleep', waits.append)
        monkeypatch.setattr(
            requests, 'get', lambda *a, _c=code, _d=detail, **k: _response(_c, {'data': None, 'error': _d}),
        )
        assert smoke_reddit.main() == 1
        out = capsys.readouterr().out
        assert '::error::' in out
        assert detail in out
        assert waits == []


def test_probe_warns_after_backoff_for_verified_archive_timeout_422(monkeypatch, capsys):
    waits = []
    monkeypatch.setattr(sentiment.time, 'sleep', waits.append)
    monkeypatch.setattr(
        requests,
        'get',
        lambda *args, **kwargs: _response(422, {'data': None, 'error': 'Timeout. Maybe slow down a bit'}),
    )
    assert smoke_reddit.main() == 0
    out = capsys.readouterr().out
    assert '::warning::' in out
    assert 'Timeout. Maybe slow down a bit' in out
    assert waits == list(sentiment.REDDIT_RETRY_DELAYS)


@pytest.mark.parametrize('error', [requests.ConnectionError, requests.Timeout, TimeoutError])
def test_probe_warns_for_network_failures(monkeypatch, capsys, error):
    def get(*args, **kwargs):
        raise error()

    monkeypatch.setattr(requests, 'get', get)
    assert smoke_reddit.main() == 0
    assert '::warning::' in capsys.readouterr().out


@pytest.mark.parametrize('payload', [{}, {'data': []}, {'data': [{'subreddit': 'other'}]}])
def test_probe_fails_for_unusable_success_responses(monkeypatch, capsys, payload):
    monkeypatch.setattr(requests, 'get', lambda *args, **kwargs: _response(200, payload))
    assert smoke_reddit.main() == 1
    assert '::error::' in capsys.readouterr().out


def test_probe_exercises_all_production_communities():
    calls = []
    stamp = (datetime.now(timezone.utc) - timedelta(hours=1)).timestamp()

    def get(url, *, params, **_kwargs):
        assert url == sentiment.REDDIT_INDEX
        assert params['limit'] == sentiment.REDDIT_LIMIT
        sub = params['subreddit']
        calls.append(sub)
        return _response(200, {'data': [
            {'subreddit': sub, 'created_utc': stamp, 'title': 'Stock question', 'id': 'abc'},
        ]})

    assert smoke_reddit.check(get=get) == ('reachable', len(sentiment.REDDIT_SUBREDDITS))
    assert calls == list(sentiment.REDDIT_SUBREDDITS)


def test_archive_rejects_a_stale_listing_and_excludes_deleted_titles():
    now = datetime.now(timezone.utc)
    row = {'subreddit': 'stocks', 'title': 'MSFT', 'id': 'abc'}
    recent = {**row, 'created_utc': (now - timedelta(hours=1)).timestamp()}
    old = {**row, 'created_utc': (now - timedelta(days=3)).timestamp()}
    with pytest.raises(ValueError, match='stale'):
        sentiment.fetch_reddit_community(
            'stocks', now=now, get=lambda *a, **k: _response(200, {'data': [old]}))

    entries, count = sentiment.fetch_reddit_community(
        'stocks', now=now, get=lambda *a, **k: _response(200, {'data': [
            recent, {**recent, 'id': 'def', 'author': '[deleted]'},
        ]}))
    assert count == 2
    assert [entry['url'] for entry in entries] == ['https://www.reddit.com/r/stocks/comments/abc/']


def test_archive_retries_an_index_timeout_with_backoff(monkeypatch):
    now = datetime.now(timezone.utc)
    post = {'subreddit': 'stocks', 'created_utc': now.timestamp(), 'title': 'MSFT', 'id': 'abc'}
    timeout_body = {'data': None, 'error': 'Timeout. Maybe slow down a bit'}
    responses = iter([
        _response(422, timeout_body),
        _response(500, {}),
        _response(422, {'data': None, 'error': 'Query timed out'}),
        _response(200, {'data': [post]}),
    ])
    waits = []
    monkeypatch.setattr(sentiment.time, 'sleep', waits.append)

    def get(url, *, params, **_kwargs):
        assert params['after'] == (now - timedelta(days=7)).date().isoformat()
        assert params['sort'] == 'desc'
        assert params['limit'] == sentiment.REDDIT_LIMIT
        assert params['fields'] == 'subreddit,title,id,created_utc,author'
        return next(responses)

    entries, count = sentiment.fetch_reddit_community('stocks', now=now, get=get)
    assert count == len(entries) == 1
    assert waits == list(sentiment.REDDIT_RETRY_DELAYS[:3])


def test_probe_spaces_requests_between_communities(monkeypatch):
    now = datetime.now(timezone.utc)
    stamp = (now - timedelta(hours=1)).timestamp()
    waits = []
    calls = []

    def fake_get(url, *, params, **_kwargs):
        sub = params['subreddit']
        calls.append(sub)
        return _response(200, {'data': [
            {'subreddit': sub, 'created_utc': stamp, 'title': 'Stock question', 'id': 'abc'},
        ]})

    monkeypatch.setattr(requests, 'get', fake_get)
    assert smoke_reddit.check(sleep=waits.append) == ('reachable', len(sentiment.REDDIT_SUBREDDITS))
    assert calls == list(sentiment.REDDIT_SUBREDDITS)
    assert waits == [sentiment.REDDIT_COMMUNITY_DELAY] * (len(sentiment.REDDIT_SUBREDDITS) - 1)


def test_archive_freshness_boundary():
    now = datetime.now(timezone.utc)
    newest = now - timedelta(hours=48)

    def get(*args, **kwargs):
        return _response(200, {'data': [
            {'subreddit': 'stocks', 'created_utc': newest.timestamp(), 'title': 'MSFT', 'id': 'abc'},
        ]})

    assert sentiment.fetch_reddit_community('stocks', now=now, get=get)[1] == 1
    with pytest.raises(sentiment.StaleArchive) as error:
        sentiment.fetch_reddit_community('stocks', now=now + timedelta(seconds=1), get=get)
    assert newest.isoformat() in str(error.value)
