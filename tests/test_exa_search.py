from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from clawock.evidence import web_search
from clawock.market_data import exa_search
from clawock.research_records import normalise


def test_opt_in_and_citable_rows(monkeypatch):
    now = datetime.now(timezone.utc)
    row = dict(title='Release', url='https://www.sec.gov/report', publishedDate=now.isoformat())
    rows = [row, dict(row, url=row['url'] + '#dup'), dict(row, publishedDate=None),
            dict(row, url='file:///local'), dict(row, url='https://example.org/old',
                                                publishedDate=(now - timedelta(days=4)).isoformat())]
    monkeypatch.setattr(exa_search, 'search', lambda *a, **kw: rows)
    defaults = web_search.search_all('public', runners={
        p: lambda *a: ('empty', None, []) for p in ('deepseek', 'tavily')})
    assert set(defaults) == {'deepseek', 'tavily'}
    answers = web_search.search_all('public', providers=('exa',))
    items = web_search.merged_items(answers)
    assert len(items) == 1
    record, = normalise(items).values()
    assert record == dict(title='Release', url=row['url'], publisher='www.sec.gov',
                          published_at=now.isoformat())
    answers['tavily'] = {'items': [{'url': row['url'], 'provider': 'tavily', 'title': 'Release'}]}
    merged, = web_search.merged_items(answers)
    assert merged['date_provider'] == 'exa' and merged['published_at'] == now.isoformat()
    rows[:] = [dict(row, publishedDate=None)]
    assert web_search.run_exa('public')[0] == 'unavailable'


def test_budget_cache_and_circuit(tmp_path, monkeypatch):
    start = datetime.now(timezone.utc)
    calls = []

    def post(url, **kwargs):
        calls.append(kwargs['json'])
        assert not kwargs['allow_redirects'] and kwargs['timeout'] == (2, 5)
        return SimpleNamespace(status_code=429 if len(calls) == 2 else 200,
                               json=lambda: {'results': []})

    monkeypatch.setattr(exa_search.requests, 'post', post)

    def run(seconds, query):
        return exa_search.search(query, count=20, days=1, now=start + timedelta(seconds=seconds),
                                 workspace=tmp_path, directory=tmp_path)

    with pytest.raises(exa_search.Unavailable, match='missing'):
        run(0, 'q')
    monkeypatch.setattr(exa_search, 'load_api_keys', lambda path: {'EXA_API_KEY': uuid4().hex})
    assert run(0, 'q') == run(1, 'q') == []
    assert len(calls) == 1 and calls[0]['numResults'] == 5 and calls[0]['type'] == 'lite'
    with pytest.raises(exa_search.Unavailable, match='429'):
        run(2, 'other')
    with pytest.raises(exa_search.Unavailable, match='cooldown'):
        run(3, 'again')
    monkeypatch.setattr(exa_search, 'DAILY_LIMIT', 4)
    run(3603, 'q')
    run(3605, 'again')
    with pytest.raises(exa_search.Unavailable, match='budget'):
        run(3610, 'new')
    assert len(calls) == 4
    run(86401, 'new')
    assert len(calls) == 5


def test_rolling_spend_and_account_pause(tmp_path, monkeypatch):
    start = datetime.now(timezone.utc)
    monkeypatch.setattr(exa_search, 'load_api_keys', lambda path: {'EXA_API_KEY': uuid4().hex})
    monkeypatch.setattr(exa_search.requests, 'post', lambda *a, **kw: SimpleNamespace(
        status_code=402 if kw['json']['query'] == 'balance' else 200, json=lambda: {'results': []}))

    def run(seconds, query):
        return exa_search.search(query, count=1, days=1, now=start + timedelta(seconds=seconds),
                                 workspace=tmp_path, directory=tmp_path)

    for i in range(5):
        run(i, str(i))
    with pytest.raises(exa_search.Unavailable, match='20min'):
        run(6, 'six')
    with pytest.raises(exa_search.Unavailable, match='402'):
        run(1201, 'balance')
    with pytest.raises(exa_search.Unavailable, match='account'):
        run(86401, 'next')
    monkeypatch.setattr(exa_search, 'MONTH_LIMIT', 6)
    with pytest.raises(exa_search.Unavailable, match='31d'):
        run(90000, 'next')
    assert run(31 * 86400, 'next') == []
