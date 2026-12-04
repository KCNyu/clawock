"""Remaining-position day P&L, malformed holding rows and publication regression."""
import copy
import json
import subprocess
from pathlib import Path

import pytest

from clawock import instruments
from clawock.harness import intraday_postflight
from clawock.portfolio import aggregates, cash, integrity, realized, risk
from clawock.portfolio.math import day_pnl, holding_session


def test_partial_add_uses_fill_for_new_shares_and_same_percentage_base():
    row = dict(ticker='X', shares=7200, current_price=2.598, prev_close=2.742,
               cost_basis=2.5, data_source='Tencent Oct 02 11:03 HKT',
               trades=[dict(action='buy', date='2026-10-02', shares=1000, price=2.594)])
    amount, base = day_pnl(row, '2026-10-02')
    assert amount == pytest.approx(-888.8)
    assert base == pytest.approx(19594.4)
    book = dict(last_updated='2026/10/02 11:03 HKT', portfolios={'hk_stocks': {'holdings': [row]}})
    aggregates.recompute(book)
    assert row['today_change'] == -888.8
    assert row['today_change_pct'] == -4.54
    assert book['portfolios']['hk_stocks']['today_total_change'] == -888.8


@pytest.mark.parametrize('trades,shares,base', [
    ([], 10, 1200),
    ([dict(action='buy', shares=10, price=100)], 10, 1000),
    ([dict(action='buy', shares=10, price=100), dict(action='sell', shares=10, price=102),
      dict(action='buy', shares=10, price=104)], 10, 1040),
    ([dict(action='buy', shares=5, price=100), dict(action='sell', shares=7, price=102)], 3, 300),
    ([dict(action='buy', shares=5, price=100), dict(action='buy', shares=5, price=110)], 15, 1650),
])
def test_day_pnl_old_new_reentry_and_partial_sale(trades, shares, base):
    row = dict(shares=shares, current_price=105, prev_close=120,
               trades=[dict(t, date='2026-10-02') for t in trades])
    amount, actual_base = day_pnl(row, '2026-10-02')
    assert actual_base == base
    assert amount == shares * 105 - base


def test_quote_session_does_not_treat_holiday_fetch_as_new_lot_day():
    assert holding_session({'data_source': 'Tencent Oct 01 11:03 HKT'}, '2026-10-01', 'hk') == '2026-09-30'
    assert holding_session({'day_session_date': '2026-10-01'}, '2026-10-02', 'us') == '2026-10-01'


@pytest.mark.book
def test_integrity_judges_the_book_it_is_handed_not_a_second_read(tmp_path):
    """#3007: the 09:39 publish printed totals from one read of portfolio.json
    and a health card from another, taken while 07709 was half booked."""
    book = json.loads((Path(__file__).parents[1] / 'portfolio.json').read_text())
    torn = copy.deepcopy(book)
    row = next(h for h in torn['portfolios']['hk_stocks']['holdings'] if h.get('shares'))
    row['cost_basis'] = round(row['cost_basis'] + 9.4948, 4)
    path = tmp_path / 'portfolio.json'
    path.write_text(json.dumps(torn))
    untouched = copy.deepcopy(book)

    def errors(report):
        return sorted((f['code'], f['ticker']) for f in report['findings'] if f['level'] == 'ERROR')

    assert ('COST_BASIS', row['ticker']) in errors(integrity.check(path))
    assert errors(integrity.check(path, document=book)) == errors(
        integrity.check(tmp_path / 'clean.json', document=book))
    assert ('COST_BASIS', row['ticker']) not in errors(integrity.check(path, document=book))
    assert book == untouched


@pytest.mark.book
def test_malformed_holdings_produce_findings_without_crashing_money_readers(tmp_path):
    book = json.loads((Path(__file__).parents[1] / 'portfolio.json').read_text())
    book['portfolios']['hk_stocks']['holdings'].extend([None, 'ticker shares cost_basis', 42])
    path = tmp_path / 'portfolio.json'
    path.write_text(json.dumps(book))
    result = integrity.check(path)
    findings = result.get('findings', result.get('issues', []))
    bad = [f for f in findings if f['code'] == 'LEDGER_ROW_INVALID' and 'holdings[' in f['msg']]
    assert len(bad) == 3
    for reader in [aggregates.recompute, cash.recompute, realized.recompute, instruments.compute_lookthrough_exposure]:
        reader(copy.deepcopy(book))
    risk.active_holdings(book, 'hk_stocks')
    assert json.loads(path.read_text()) == book  # integrity never rewrites original rows


def test_reconcile_retires_only_known_obsolete_price_delta():
    row = dict(ticker='X', shares=1, current_price=2, prev_close=1, cost_basis=1,
               today_change_abs=123, user_note='keep')
    data = dict(portfolios={'hk_stocks': {'holdings': [row]}})
    aggregates.recompute(data, dry_run=True)
    assert row['today_change_abs'] == 123
    aggregates.recompute(data)
    assert 'today_change_abs' not in row and row['user_note'] == 'keep'


def test_intraday_commits_the_book_and_its_snapshot_together(tmp_path, monkeypatch):
    def git(*args):
        p = subprocess.run(['git', '-C', str(tmp_path), *args], text=True, capture_output=True)
        return p.returncode == 0, p.stdout + p.stderr
    assert git('init')[0]
    assert git('config', 'user.name', 'test')[0]
    assert git('config', 'user.email', 'test@example.invalid')[0]
    assert git('config', 'core.hooksPath', '/dev/null')[0]
    for name in ['portfolio.json', 'memory/snapshots/2026-10-02.json', 'logs/dashboard_build_status.json']:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"generation": 2}')
    monkeypatch.setattr(intraday_postflight, 'git_cmd', git)
    monkeypatch.setattr(intraday_postflight, 'WS', tmp_path)
    monkeypatch.setattr(intraday_postflight, 'rebuild_dashboard', lambda **kwargs: (True, ''))
    monkeypatch.setattr(intraday_postflight, 'dashboard_publication_state', lambda _: 'current')
    monkeypatch.setattr(intraday_postflight, 'snapshot_date_for_now', lambda: '2026-10-02')
    monkeypatch.setattr(intraday_postflight, 'push_with_rebase_retry', lambda **kwargs: (True, ''))
    assert intraday_postflight.publish_data_plane('hk') == ('published', True, None)
    assert git('show', 'HEAD:portfolio.json')[1] == git('show', 'HEAD:memory/snapshots/2026-10-02.json')[1]


def test_the_intraday_chain_that_pushes_runs_the_git_steps_the_budget_charges(tmp_path, monkeypatch):
    """#2608: three git subprocesses ran before the push and the budget charged two."""
    from clawock import run_budgets
    calls, pushes, reject = [], [], []

    def git(*args):
        calls.append(args[0])
        if args[0] == 'commit' and reject:
            return False, 'hook rejected'
        p = subprocess.run(['git', '-C', str(tmp_path), *args], text=True, capture_output=True)
        return p.returncode == 0, p.stdout + p.stderr
    for setup in (('init',), ('config', 'user.name', 'test'),
                  ('config', 'user.email', 'test@example.invalid'),
                  ('config', 'core.hooksPath', '/dev/null')):
        assert git(*setup)[0]
    for name in ['portfolio.json', 'logs/dashboard_build_status.json', 'other.json']:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text('{"generation": 1}')
    assert git('add', 'other.json')[0] and git('commit', '-m', 'seed')[0]
    monkeypatch.setattr(intraday_postflight, 'git_cmd', git)
    monkeypatch.setattr(intraday_postflight, 'WS', tmp_path)
    monkeypatch.setattr(intraday_postflight, 'rebuild_dashboard', lambda **kwargs: (True, ''))
    monkeypatch.setattr(intraday_postflight, 'dashboard_publication_state', lambda _: 'current')
    monkeypatch.setattr(intraday_postflight, 'snapshot_date_for_now', lambda: None)
    monkeypatch.setattr(intraday_postflight, 'push_with_rebase_retry',
                        lambda **kwargs: (pushes.append(len(calls)), (True, ''))[1])

    calls.clear()
    assert intraday_postflight.publish_data_plane('hk') == ('published', True, None)
    assert pushes == [run_budgets.GIT_STEPS_PER_POSTFLIGHT]

    # Nothing new to commit, with unrelated dirt in the checkout as on the live
    # host: git then says "no changes added to commit", not "nothing to commit".
    (tmp_path / 'other.json').write_text('{"generation": 2}')
    calls.clear()
    assert intraday_postflight.publish_data_plane('hk') == ('current', False, None)

    # A rejected commit with the files still staged is not "current".
    (tmp_path / 'portfolio.json').write_text('{"generation": 2}')
    reject.append(True)
    calls.clear()
    assert intraday_postflight.publish_data_plane('hk') == ('commit_failed', False, None)
    assert calls == ['add', 'commit', 'diff'] and len(pushes) == 1

    reject.clear()
    calls.clear()
    push_detail = 'safe_push exit 1，日志 memory/.tmp/report-push-example.log'
    def fail_push(*, keep_failure_log=False):
        assert keep_failure_log
        return False, push_detail

    monkeypatch.setattr(intraday_postflight, 'push_with_rebase_retry', fail_push)
    assert intraday_postflight.publish_data_plane('hk') == ('committed_local', False, push_detail)



@pytest.mark.parametrize('session,shares,fill,current,prev,amount,base', [
    ('2026-08-14', 260, 8.77, 9.0, 9.21, -50.2, 2390.2),
    ('2026-06-12', 10, 52.3, 48.3, 61.67, -40.0, 523.0),
])
def test_weekend_us_fill_uses_its_trading_session(session, shares, fill, current, prev, amount, base):
    from datetime import date, timedelta
    ledger_day = (date.fromisoformat(session) + timedelta(days=1)).isoformat()
    row = dict(shares=shares, current_price=current, prev_close=prev,
               trades=[dict(action='buy', date=ledger_day, shares=10, price=fill)])
    actual, capital = day_pnl(row, session, market='us')
    assert actual == pytest.approx(amount)
    assert capital == pytest.approx(base)


@pytest.mark.book
def test_us_asof_reads_session_even_when_fetch_dates_match(tmp_path):
    book = json.loads((Path(__file__).parents[1] / 'portfolio.json').read_text())
    rows = [h for h in book['portfolios']['us_stocks']['holdings'] if h['shares'] > 0]
    for h in rows:
        h['data_source'] = 'Finnhub Oct 05, 2026 09:35 ET'
        h['day_session_date'] = '2026-10-05'
    rows[0]['day_session_date'] = '2026-10-02'
    path = tmp_path / 'portfolio.json'
    path.write_text(json.dumps(book))
    result = integrity.check(path)
    assert any(f['code'] == 'US_ASOF' and f['level'] == 'ERROR' for f in result['findings'])
    assert not result['ok']


def test_us_missing_quote_preserves_entire_book(tmp_path, monkeypatch):
    from clawock.market_data import us_quotes
    book = dict(portfolios={'us_stocks': {'holdings': [
        dict(ticker='CRCL', shares=10, cost_basis=1), dict(ticker='RKLX', shares=10, cost_basis=1)]}})
    path = tmp_path / 'portfolio.json'
    path.write_text(json.dumps(book))
    before = path.read_bytes()
    monkeypatch.setattr(us_quotes, 'load_api_keys', lambda: {})
    monkeypatch.setattr(us_quotes, 'fetch_us_quotes', lambda *a: {'CRCL': {'c': 2}})
    with pytest.raises(RuntimeError, match='US quote refresh incomplete: RKLX'):
        us_quotes.update_us_portfolio(str(path))
    assert path.read_bytes() == before


def test_session_anchor_malformed_or_missing_is_unknown():
    h = {'data_source': 'Tencent Oct 02 16:10 HKT'}
    for stamp in (None, '', '10/03/2026', '2026/99/03', 1234):
        assert holding_session(h, stamp, 'hk') is None
    assert holding_session(h, '2026/10/03 04:03 HKT', 'hk') == '2026-10-02'
    assert holding_session({'data_source': 'Tencent Oct 02, 2026'}, None, 'hk') == '2026-10-02'

@pytest.mark.parametrize('stamp', [None, '10/03/2026'])
@pytest.mark.book
def test_unknown_quote_session_is_a_named_money_error(tmp_path, stamp):
    book = json.loads((Path(__file__).parents[1] / 'portfolio.json').read_text())
    book['last_updated'] = stamp
    h = next(h for h in book['portfolios']['hk_stocks']['holdings'] if h['shares'] > 0)
    h.pop('day_session_date', None)
    h['data_source'] = 'Tencent Oct 02 16:10 HKT'
    path = tmp_path / 'portfolio.json'
    path.write_text(json.dumps(book))
    report = integrity.check(path)
    assert not report['ok']
    assert any(f['code'] == 'SESSION_STAMP_INVALID' and f.get('ticker') == h['ticker']
               for f in report['findings'])


def test_reconcile_clears_day_change_if_the_trade_cannot_be_placed_in_a_session():
    holding = dict(ticker='00001', shares=100, cost_basis=300, current_price=305,
                   prev_close=290, today_change=1500, today_change_pct=5.17,
                   trades=[dict(date='2026-11-18', action='buy', shares=100, price=300)])
    leg = {'holdings': [holding], 'today_total_change': 1500}
    book = {'last_updated': '2026/11/18 15:30 HKT', 'portfolios': {'hk_stocks': leg}}

    aggregates.recompute(book)
    assert holding['today_change'] is None
    assert holding['today_change_pct'] is None
    assert leg['today_total_change'] is None

    holding['day_session_date'] = '2026-11-18'
    aggregates.recompute(book)
    assert holding['today_change'] == leg['today_total_change'] == 500


def test_a_quote_without_a_prior_close_clears_the_stale_day_change():
    """#3437: the book total excludes the row, so the row must not keep 777."""
    data = {'last_updated': '2026/11/12 09:33 HKT', 'portfolios': {'us_stocks': {
        'currency': 'USD', 'cash': 0,
        'holdings': [
            {'ticker': 'AAA', 'shares': 10, 'cost_basis': 100,
             'current_price': 110, 'prev_close': 108,
             'today_change': 20, 'today_change_pct': 1.85},
            {'ticker': 'BBB', 'shares': 5, 'cost_basis': 50,
             'current_price': 55, 'prev_close': None,
             'today_change': 777, 'today_change_pct': 5.0},
        ]}}}
    aggregates.recompute(data)
    book = data['portfolios']['us_stocks']
    bbb = book['holdings'][1]
    assert bbb['today_change'] is None
    assert bbb['today_change_pct'] is None
    assert book['today_total_change'] == 20.0
    findings = integrity.check(
        Path('/nonexistent/portfolio.json'), document=data)['findings']
    assert not [f for f in findings if f.get('code') == 'TODAY_TOTAL']


def test_a_same_session_buy_still_has_a_day_change_without_a_prior_close():
    """#3451: the fill is the whole basis when every remaining share is new.

    #3438 correctly stopped a stale pair from surviving a missing `prev_close`,
    but it also cleared a row whose only shares were bought today — a case
    `day_pnl` can measure exactly from the fill.
    """
    data = {'last_updated': '2026/11/13 10:00 HKT', 'portfolios': {'us_stocks': {
        'currency': 'USD', 'cash': 1000,
        'holdings': [{
            'ticker': 'NEW', 'shares': 10, 'cost_basis': 5.0,
            'current_price': 6.0, 'prev_close': None,
            'day_session_date': '2026-11-13',
            'trades': [{'action': 'buy', 'date': '2026-11-13',
                        'shares': 10, 'price': 5.0}],
        }]}}}
    aggregates.recompute(data)
    row = data['portfolios']['us_stocks']['holdings'][0]
    assert (row['today_change'], row['today_change_pct']) == (10.0, 20.0)
    assert data['portfolios']['us_stocks']['today_total_change'] == 10.0


def test_old_shares_without_a_prior_close_still_clear_the_day_change():
    """#3437 must stay fixed: an old share has no measurable basis."""
    data = {'last_updated': '2026/11/13 10:00 HKT', 'portfolios': {'us_stocks': {
        'currency': 'USD', 'cash': 1000,
        'holdings': [{
            'ticker': 'MIX', 'shares': 10, 'cost_basis': 5.0,
            'current_price': 6.0, 'prev_close': None,
            'day_session_date': '2026-11-13',
            'today_change': 777, 'today_change_pct': 9.9,
            'trades': [{'action': 'buy', 'date': '2026-11-13',
                        'shares': 5, 'price': 5.0}],
        }]}}}
    aggregates.recompute(data)
    row = data['portfolios']['us_stocks']['holdings'][0]
    assert row['today_change'] is None and row['today_change_pct'] is None
    leg = data['portfolios']['us_stocks']
    assert leg['today_total_change'] is None

    def total_findings():
        return [f for f in integrity.check(document=data)['findings'] if f['code'] == 'TODAY_TOTAL']

    assert not total_findings()
    leg['today_total_change'] = 0.0
    assert [finding['level'] for finding in total_findings()] == ['ERROR']

    row.update(prev_close=6.0, trades=[])
    aggregates.recompute(data)
    assert leg['today_total_change'] == 0.0
    assert not total_findings()


@pytest.mark.parametrize('prior_close', [0, -1, None])
def test_old_shares_need_a_positive_prior_close(prior_close, tmp_path):
    from clawock.portfolio import aggregates, integrity

    session = '2026-12-04'
    holding = {'ticker': 'X', 'shares': 10, 'cost_basis': 8, 'current_price': 10,
               'prev_close': prior_close, 'day_session_date': session,
               'today_change': 100, 'today_change_pct': 0}
    leg = {'currency': 'USD', 'holdings': [holding], 'today_total_change': 100}
    book = {'portfolios': {'us_stocks': leg}}
    assert day_pnl(holding, session, market='us') == (None, None)
    findings = integrity.check(tmp_path / 'book.json', document=book)['findings']
    assert any(f['code'] == 'TODAY_LEG' and f['level'] == 'ERROR' for f in findings)
    aggregates.recompute(book)
    assert holding['today_change'] is holding['today_change_pct'] is None
    assert leg['today_total_change'] is None


def test_invalid_and_closed_quote_session_stamps():
    from clawock.portfolio.math import holding_session, session_day_total

    invalid = holding_session({'day_session_date': '2026-02-30'}, None, 'us')
    closed = holding_session({'day_session_date': '2026-12-06'}, None, 'us')
    assert invalid is None
    assert closed == '2026-12-04'
    assert session_day_total([(invalid, 10), (closed, 3)]) == (3, closed, 1)


@pytest.mark.parametrize('price', [None, 'abc', 0, -1, float('inf'), float('nan')])
def test_day_pnl_needs_a_current_mark(price):
    row = {'shares': 10, 'prev_close': 6, 'current_price': price}
    assert day_pnl(row, '2026-12-04', market='us') == (None, None)
    assert day_pnl(row, '2026-12-04', current=7, market='us') == (10, 60)
