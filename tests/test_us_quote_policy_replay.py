"""#2680: freeze the pre-extraction writer at its normalized provider seams.

Inputs combine incident quotes already captured in test_us_quote_staleness with
synthetic boundary cases. Expected documents and diagnostics were captured from
master db5f1d644 BEFORE extraction; additional branch cases were captured from
fb31168ab before the #2754 fix. Tests never regenerate the oracle. No live
portfolio, credentials or network are involved. The three stored-close reuse
cases explicitly mark their old aggregate gap as range-only after the quality
split; their numeric oracles are unchanged. Legacy unknown quality is covered
by test_quote_incomplete_split. The two no-prior-close cases intentionally
expect null position day P&L and an unknown diagnostic after #3650. The stale
print expects unknown day P&L (#3728) and no intraday range (#3740). The
same-session premarket case keeps its verified open (#3735).
"""
import copy
import json
from datetime import datetime
from pathlib import Path

import pytest

from clawock.market_data import us_quotes as quotes
from clawock.portfolio.math import quote_range_gap

FIXTURES = Path(__file__).parent / 'fixtures' / 'us_quote_policies'
CASES = json.loads((FIXTURES / 'replay.json').read_text())


def run_case(case, monkeypatch, path, capsys):
    instant = datetime.fromisoformat(case['now'])

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    monkeypatch.setattr(quotes, 'datetime', Clock)
    monkeypatch.setattr(quotes, 'load_api_keys', lambda: case['keys'])
    quote_calls = []

    def fetch(tickers, keys):
        quote_calls.append(list(tickers))
        return {ticker: copy.deepcopy(case['quote']) for ticker in tickers}

    monkeypatch.setattr(quotes, 'fetch_us_quotes', fetch)
    if 'index_providers' in case:
        providers = case['index_providers']
        for function, provider in [('get_tencent_us_index', 'tencent'),
                                   ('get_yfinance_quote', 'yfinance'),
                                   ('get_nasdaq_quote', 'nasdaq')]:
            monkeypatch.setattr(quotes, function,
                                lambda symbol, provider=provider: copy.deepcopy(
                                    providers.get(provider, {}).get(symbol)))
    else:
        monkeypatch.setattr(quotes, 'fetch_us_indices', lambda: {})
    monkeypatch.setattr(quotes, 'get_prev_closes_polygon_grouped',
                        lambda *args: (copy.deepcopy(case['grouped']), case['rate_limited'], case['snapshot_valid']))
    calls = []

    def per_ticker(ticker, key):
        calls.append(ticker)
        return case['per_ticker']

    monkeypatch.setattr(quotes, 'get_prev_close_polygon', per_ticker)
    path.write_text(json.dumps(case['portfolio']))
    before = path.read_bytes(), path.stat().st_mtime_ns
    if case.get('dry_run'):
        from clawock import safe_io
        from clawock.portfolio import realized
        monkeypatch.setattr(safe_io, 'mutate_json',
                            lambda *args, **kwargs: pytest.fail('dry-run attempted a write'))
        monkeypatch.setattr(realized, 'recompute',
                            lambda *args, **kwargs: pytest.fail('dry-run recomputed realized'))
    result = quotes.update_us_portfolio(
        str(path), dry_run=case.get('dry_run', False),
        tickers_override=case.get('tickers_override'))
    if case.get('dry_run'):
        assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    if 'tickers_override' in case:
        assert quote_calls == [case['tickers_override'] or ['PLTU', 'RKLB']]
    out, err = capsys.readouterr()
    return {'returned': result, 'written': json.loads(path.read_text()),
            'stdout': out.replace(str(path), '<portfolio>'), 'stderr': err,
            'per_ticker_calls': calls}


def expected_with_refresh_stamp(case):
    expected = copy.deepcopy(case['expected'])
    if expected['returned'] is not None:
        keys = ('returned',) if case.get('dry_run') else ('returned', 'written')
        for key in keys:
            book = expected[key]
            book['portfolios']['us_stocks']['last_updated'] = book['last_updated']
    return expected


@pytest.mark.parametrize('case', CASES, ids=lambda case: case['name'])
def test_writer_replays_pre_extraction_documents(case, monkeypatch, tmp_path, capsys):
    assert run_case(case, monkeypatch, tmp_path / 'portfolio.json', capsys) == expected_with_refresh_stamp(case)


@pytest.mark.parametrize('legacy_stale_row', [False, True])
def test_old_print_cannot_seed_the_range_after_recovery(legacy_stale_row):
    session, previous = '2026-11-03', '2026-11-02'
    holding = {'ticker': 'SPCX', 'shares': 1, 'cost_basis': 130}
    prev_closes = {'SPCX': (136.37, previous)}

    def apply(quote, instant):
        quotes._us_apply_quote(
            holding, {**quote, 'source': 'test provider'}, prev_closes,
            now_et=datetime.fromisoformat(f'{session}T{instant}-05:00'),
            today_et_date=session, expected_prev_session=previous)

    apply({'c': 140, 'o': 138, 'h': 142, 'l': 137.5}, '10:33')
    if legacy_stale_row:
        holding.update(quote_stale_asof=previous, quote_incomplete_range=True,
                       quote_incomplete=True, day_low=136.37)
    else:
        apply({'c': 136.37, 'o': 131, 'h': 143, 'l': 130, 'stale_asof': previous},
              '11:03')
        assert holding['current_price'] == 136.37
        assert holding['today_change'] is None
        assert holding['day_open'] is holding['day_high'] is holding['day_low'] is None
        assert quote_range_gap(holding)

    apply({'c': 140.34, 'o': 138, 'h': 142.74, 'l': 137.5}, '11:33')
    assert holding['day_session_date'] == session
    assert (holding['day_open'], holding['day_high'], holding['day_low']) == (138, 142.74, 137.5)
    assert quote_range_gap(holding) is None


@pytest.mark.parametrize('provider_pc,expected_price,repaired', [(27.35, 28.82, True), (20, 27.35, False)])
def test_stale_repair_requires_the_same_provider_baseline(provider_pc, expected_price, repaired, capsys):
    q = {'c': 27.35, 'pc': provider_pc, 'nc': 1.47, 'dp': 5.37, 'source': 'Nasdaq API (etf)'}
    price, repair = quotes._stale_last_price_guard(
        q, 27.35, 27.35, '2026-08-04', ticker='PLTU', today_et_date='2026-08-05',
        now_et=datetime.fromisoformat('2026-08-05T12:01:00-04:00'))
    assert price == expected_price
    assert bool(repair) is repaired
    assert ('NOT rebuilding' in capsys.readouterr().err) is not repaired


def test_prior_close_ladder_prefers_provider_move_to_stored_close():
    q = {'c': 30, 'pc': 30, 'dp': 20}
    holding = {'prev_close': 24, 'prev_close_date': '2026-08-04'}
    assert quotes._resolve_prev_close(
        q, holding, {}, ticker='PLTU', today_et_date='2026-08-05',
        expected_prev_session='2026-08-04') == (30, 25, '2026-08-04', True)


@pytest.mark.parametrize('ticker,provider_has_quote', [
    ('INVALID_TICKER', False), ('MSFT', True), ('CLOSED', True),
])
def test_override_rejects_non_active_holdings_before_fetch(
    ticker, provider_has_quote, monkeypatch, tmp_path
):
    path = tmp_path / 'portfolio.json'
    path.write_text(json.dumps(CASES[0]['portfolio']))
    before = path.read_bytes(), path.stat().st_mtime_ns
    calls = []
    monkeypatch.setattr(quotes, 'load_api_keys', lambda: {})

    def fetch(tickers, keys):
        calls.append(tickers)
        return {t: copy.deepcopy(CASES[0]['quote']) for t in tickers} if provider_has_quote else {}

    monkeypatch.setattr(quotes, 'fetch_us_quotes', fetch)
    monkeypatch.setattr(quotes, 'fetch_us_indices', lambda: {})
    with pytest.raises(ValueError, match='tickers_override contains non-active holdings'):
        quotes.update_us_portfolio(str(path), tickers_override=['PLTU', ticker])
    assert calls == []
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_numeric_string_shares_refresh_without_rewriting_ledger(monkeypatch, tmp_path, capsys):
    case = copy.deepcopy(CASES[0])
    for h in case['portfolio']['portfolios']['us_stocks']['holdings']:
        h['shares'] = str(h['shares'])
    actual = run_case(case, monkeypatch, tmp_path / 'portfolio.json', capsys)
    expected = expected_with_refresh_stamp(case)
    for key in ('returned', 'written'):
        for h in expected[key]['portfolios']['us_stocks']['holdings']:
            h['shares'] = str(h['shares'])
    assert actual == expected


@pytest.mark.parametrize('value, expected', [(None, 400), (0, 0), (450, 450)])
def test_subset_refresh_preserves_unrequested_carried_value(value, expected, monkeypatch, tmp_path, capsys):
    case = copy.deepcopy(next(c for c in CASES if c['name'] == 'tickers_override-subset'))
    row = case['portfolio']['portfolios']['us_stocks']['holdings'][0]
    row['current_value'] = value
    result = run_case(case, monkeypatch, tmp_path / 'portfolio.json', capsys)
    for key in ('returned', 'written'):
        region = result[key]['portfolios']['us_stocks']
        untouched, refreshed, _ = region['holdings']
        assert untouched['current_value'] == value
        assert region['total_current_value'] == expected + refreshed['current_value']
        assert region['total_pnl'] == region['total_current_value'] - 800


def test_subset_refresh_excludes_prior_day_amount_even_after_reconcile(monkeypatch, tmp_path, capsys):
    from clawock.portfolio.aggregates import recompute

    case = copy.deepcopy(next(c for c in CASES if c['name'] == 'tickers_override-subset'))
    holdings = case['portfolio']['portfolios']['us_stocks']['holdings']
    holdings[0].update(day_session_date='2026-08-04', prev_close=35, today_change=50)
    result = run_case(case, monkeypatch, tmp_path / 'portfolio.json', capsys)
    assert '(2026-08-05, 1/2 holdings)' in result['stdout']
    for key in ('returned', 'written'):
        region = result[key]['portfolios']['us_stocks']
        prior, refreshed, _ = region['holdings']
        assert prior['today_change'] == 50
        assert region['today_total_change'] == refreshed['today_change']
        recompute(result[key])
        assert region['today_total_change'] == refreshed['today_change']


def test_zero_provider_previous_close_does_not_confirm_day_move():
    from clawock.market_data.us_quotes import _resolve_prev_close

    assert _resolve_prev_close({'c': 15., 'pc': 0.}, {}, {}, ticker='TEST',
                               today_et_date='2026-07-15',
                               expected_prev_session='2026-07-14') == (15., 15., '2026-07-14', False)


def test_eastmoney_missing_optional_values_do_not_discard_other_rows(monkeypatch):
    from types import SimpleNamespace
    from clawock.market_data import us_quotes

    rows = [{'f12': 'TEST', 'f2': 12, 'f3': '-', 'f18': '-', 'f15': '-', 'f5': '-'},
            {'f12': 'NEXT', 'f2': 14, 'f18': 13, 'f5': 101}]
    monkeypatch.setattr(us_quotes, 'em_get', lambda *a, **kw: SimpleNamespace(
        json=lambda: {'data': {'diff': rows}}))
    quotes = us_quotes.get_eastmoney_batch(['TEST', 'NEXT'])
    assert quotes['TEST']['pc_ok'] is False
    assert quotes['TEST']['volume'] is None
    assert quotes['NEXT']['volume'] == 101


@pytest.mark.parametrize('polygon', [{}, {'X': (10, '2026-12-04')}])
@pytest.mark.parametrize('move', [-100, -101])
def test_impossible_provider_move_has_no_inferred_prior_close(polygon, move):
    q = {'c': 10, 'dp': move}
    assert quotes._resolve_prev_close(
        q, {}, polygon, ticker='X', today_et_date='2026-12-04',
        expected_prev_session='2026-12-03')[-1] is False
