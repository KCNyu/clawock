"""Reconciliation must preserve another writer's fields committed before its lock."""
import json
import sys

import pytest

from clawock.safe_io import mutate_json
from clawock.portfolio import aggregates, realized
from clawock.market_data.gold import update as gold_update


def _write(path, data):
    path.write_text(json.dumps(data), encoding='utf-8')


def _read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def _inject_before_lock(monkeypatch, module, edit):
    def wrapped(path, callback):
        mutate_json(path, edit)
        return mutate_json(path, callback)
    monkeypatch.setattr(module, 'mutate_json', wrapped)


def test_aggregates_uses_latest_quote_before_deriving(tmp_path, monkeypatch):
    path = tmp_path / 'portfolio.json'
    _write(path, {'portfolios': {'us_stocks': {'holdings': [
        {'ticker': 'X', 'shares': 10, 'cost_basis': 90, 'prev_close': 99,
         'current_price': 100, 'current_value': 1000}]}}})
    def quote(data):
        data['portfolios']['us_stocks']['holdings'][0]['current_price'] = 110
        return data
    _inject_before_lock(monkeypatch, aggregates, quote)
    assert aggregates.main(['--path', str(path)]) == 0
    row = _read(path)['portfolios']['us_stocks']['holdings'][0]
    assert row['current_price'] == 110
    assert row['current_value'] == 1100
    assert row['today_change'] == 110


def test_realized_preserves_quote_committed_before_reconcile(tmp_path, monkeypatch):
    path = tmp_path / 'portfolio.json'
    _write(path, {'portfolios': {'us_stocks': {'holdings': [
        {'ticker': 'X', 'current_price': 100, 'trades': [
            {'date': '2026-09-01', 'shares': 1, 'price': 10, 'realized_pnl': 2}]}]}}})
    def quote(data):
        data['portfolios']['us_stocks']['holdings'][0]['current_price'] = 110
        return data
    _inject_before_lock(monkeypatch, realized, quote)
    assert realized.main(['--path', str(path)]) == 0
    book = _read(path)['portfolios']['us_stocks']
    assert book['holdings'][0]['current_price'] == 110
    assert book['realized_pnl'] == 2


def test_gold_update_preserves_other_writer_fields(tmp_path, monkeypatch):
    path = tmp_path / 'portfolio.json'
    _write(path, {'gold_dca': {'fund_code': 'A', 'principal_invested': 100,
                              'units_held': 10, 'reconciled_date': '2026-09-01'},
                  'portfolios': {'us_stocks': {'current_price': 100}}})
    monkeypatch.setattr(gold_update, 'PORTFOLIO', str(path))
    monkeypatch.setattr(sys, 'argv', ['clawock-gold-update', '--principal', '200',
                                     '--units', '20', '--no-refresh'])
    def quote(data):
        data['portfolios']['us_stocks']['current_price'] = 110
        return data
    _inject_before_lock(monkeypatch, gold_update, quote)
    assert gold_update.main() == 0
    data = _read(path)
    assert data['portfolios']['us_stocks']['current_price'] == 110
    assert data['gold_dca']['principal_invested'] == 200


def test_aggregates_dry_run_does_not_write(tmp_path):
    path = tmp_path / 'portfolio.json'
    _write(path, {'portfolios': {'us_stocks': {'holdings': [
        {'ticker': 'X', 'shares': 1, 'cost_basis': 1, 'current_price': 2}]}}})
    before = path.read_bytes()
    assert aggregates.main(['--path', str(path), '--dry-run']) == 0
    assert path.read_bytes() == before


def test_reconcile_names_a_quoted_fill_instead_of_crashing_in_realized(tmp_path, monkeypatch, capsys):
    # #2186: `realized` formats each fill price with `:g`; a quoted one used to
    # raise out of the documented repair command before the gate could name it.
    from clawock.portfolio import reconcile
    path = tmp_path / 'portfolio.json'
    ledger = {'portfolios': {'us_stocks': {'holdings': [
        {'ticker': 'X', 'shares': 0, 'trades': [
            {'date': '2026-09-01', 'action': 'sell', 'shares': 1, 'price': '10',
             'realized_pnl': 2}]}]}}}
    _write(path, ledger)
    assert reconcile.main(['--path', str(path)]) == 2
    assert 'TRADE_NUMERIC_INVALID' in capsys.readouterr().out
    assert _read(path) == ledger


def test_reconcile_refuses_an_invalid_cash_movement_before_writing(tmp_path, capsys):
    from clawock.portfolio import reconcile

    path = tmp_path / 'portfolio.json'
    ledger = {'portfolios': {'us_stocks': {
        'currency': 'USD', 'cash_usd': 100, 'cash_reconciled': 100,
        'cash_reconciled_date': '2026-07-01', 'holdings': [],
        'cash_adjustments': [{'date': '2026-07-02', 'amount': None}],
    }}}
    _write(path, ledger)
    before = path.read_bytes()
    assert reconcile.main(['--path', str(path)]) == 2
    assert 'CASH_INPUT_INVALID' in capsys.readouterr().out
    assert path.read_bytes() == before


@pytest.mark.parametrize('shares', [float('nan'), float('inf'), float('-inf')])
def test_recompute_and_reconcile_refuse_nonfinite_shares_without_writing(tmp_path, capsys, shares):
    from clawock.portfolio import reconcile

    path = tmp_path / 'portfolio.json'
    _write(path, {'portfolios': {'us_stocks': {'total_current_value': 100,
        'holdings': [{'ticker': 'X', 'shares': shares, 'current_value': 100}]}}})
    before = path.read_bytes()
    data = _read(path)
    with pytest.raises(aggregates.NonfiniteBookError, match=r'holdings\[0\]\.shares'):
        aggregates.recompute(data)
    assert data['portfolios']['us_stocks']['total_current_value'] == 100
    for command in (aggregates, reconcile):
        assert command.main(['--path', str(path)]) == 2
        assert path.read_bytes() == before
        captured = capsys.readouterr()
        assert 'NUMERIC_INVALID' in captured.out + captured.err


def test_reconcile_preserves_a_concurrent_update(tmp_path, monkeypatch):
    from clawock.portfolio import integrity, reconcile

    path = tmp_path / 'portfolio.json'
    _write(path, {'portfolios': {'us_stocks': {'currency': 'USD',
        'holdings': [], 'total_current_value': 100, 'cash_usd': 50}}})
    newer = _read(path)
    newer['portfolios']['us_stocks']['cash_usd'] = 70
    recompute = reconcile._recompute

    def refresh_while_projecting(projected, policy):
        mutate_json(str(path), lambda _: newer)
        return recompute(projected, policy)

    monkeypatch.setattr(reconcile, '_recompute', refresh_while_projecting)
    monkeypatch.setattr(integrity, 'out_path', lambda: tmp_path / 'integrity.json')
    assert reconcile.main(['--path', str(path)]) == 2
    assert _read(path) == newer
    assert not integrity.out_path().exists()


def test_reconcile_never_commits_after_cash_exits(tmp_path, monkeypatch):
    from clawock.portfolio import reconcile

    path = tmp_path / 'portfolio.json'
    _write(path, {'portfolios': {'us_stocks': {'currency': 'USD',
        'holdings': [], 'total_current_value': 100, 'cash_usd': 50}}})
    before = path.read_bytes()

    def bad_cash(*args):
        raise SystemExit(2)

    monkeypatch.setattr(reconcile.cash, 'main', bad_cash)
    assert reconcile.main(['--path', str(path)]) == 2
    assert path.read_bytes() == before


@pytest.mark.parametrize('value', ['nan', '-inf', '1e999'])
def test_standalone_money_writers_refuse_nonfinite_text_in_a_fill(tmp_path, value):
    from clawock.portfolio import cash

    path = tmp_path / 'portfolio.json'
    _write(path, {'portfolios': {'us_stocks': {
        'currency': 'USD', 'cash_usd': 500, 'cash_reconciled': 1000,
        'cash_reconciled_date': '2026-01-01',
        'holdings': [{'ticker': 'X', 'shares': 1, 'trades': [
            {'date': '2026-01-05', 'action': 'sell', 'shares': 1, 'price': value},
        ]}],
    }}})
    before = path.read_bytes()
    assert aggregates.main(['--path', str(path)]) == 2
    with pytest.raises(SystemExit) as exc:
        cash.main(['--path', str(path)])
    assert exc.value.code == 2
    assert path.read_bytes() == before


@pytest.mark.parametrize('value', ['nan', 'inf', '-inf', '1e999', float('nan'),
                                   float('inf'), float('-inf'),
                                   pytest.param(10**400, id='overflowing-positive-int'),
                                   pytest.param(-10**400, id='overflowing-negative-int')])
def test_realized_refuses_invalid_trade_pnl_without_writing(tmp_path, capsys, value):
    from clawock.portfolio import realized

    path = tmp_path / 'portfolio.json'
    _write(path, {'portfolios': {'us_stocks': {
        'realized_pnl': 12345,
        'holdings': [{'ticker': 'X', 'trades': [
            {'action': 'sell', 'shares': 1, 'price': 100, 'realized_pnl': 50},
            {'action': 'sell', 'shares': 1, 'price': 120, 'realized_pnl': value},
        ]}],
    }}})
    before = path.read_bytes()
    for flags in ([], ['--dry-run']):
        assert realized.main(['--path', str(path), *flags]) == 2
        assert path.read_bytes() == before
        captured = capsys.readouterr()
        assert 'NUMERIC_INVALID portfolios.us_stocks.holdings[0].trades[1].realized_pnl' in captured.err
        assert 'Saved' not in captured.out


def test_reconcile_dry_run_verifies_the_same_projection_as_write(tmp_path, monkeypatch, capsys):
    from clawock.portfolio import integrity, reconcile

    path = tmp_path / 'portfolio.json'
    gate_path = tmp_path / 'integrity.json'
    monkeypatch.setattr(integrity, 'out_path', lambda: gate_path)
    _write(path, {'last_updated': '2026/12/03 16:00 HKT', 'portfolios': {'hk_stocks': {
        'currency': 'HKD', 'cash_hkd': 0, 'realized_pnl': 999, 'total_cost': 30000,
        'holdings': [{'ticker': '00700', 'shares': 100, 'cost_basis': 300,
                      'current_price': 400, 'day_session_date': '2026-12-03'}],
    }}})
    before = path.read_bytes()
    assert integrity.check(path)['ok'] is False
    assert reconcile.main(['--path', str(path), '--dry-run']) == 0
    assert path.read_bytes() == before
    assert not gate_path.exists()
    assert 'projected book (dry run)' in capsys.readouterr().out
    assert reconcile.main(['--path', str(path)]) == 0
    assert _read(path)['portfolios']['hk_stocks']['total_pnl'] == 10000
    assert gate_path.is_file()


@pytest.mark.parametrize('shares', [10**400, -(10**400)])
def test_unrepresentable_json_integer_reports_numeric_invalid(tmp_path, monkeypatch, capsys, shares):
    from clawock.portfolio import integrity, reconcile
    from clawock.safe_io import to_number, to_finite_number, to_strict_finite_number

    for read_number in (to_number, to_finite_number, to_strict_finite_number):
        assert read_number(shares) is None

    path = tmp_path / 'portfolio.json'
    _write(path, {'portfolios': {'us_stocks': {'holdings': [{'ticker': 'X', 'shares': shares}]}}})
    before = path.read_bytes()
    monkeypatch.setattr(integrity, 'out_path', lambda: tmp_path / 'integrity.json')
    for command in (integrity, aggregates, reconcile):
        args = [str(path)] if command is integrity else ['--path', str(path)]
        assert command.main(args) == 2
        assert path.read_bytes() == before
        output = capsys.readouterr()
        assert 'NUMERIC_INVALID' in output.out + output.err


@pytest.mark.parametrize('value', ['nan', '-inf', '1e999'])
def test_cash_text_without_baseline_is_blocked_at_the_publication_gate(tmp_path, capsys, value):
    from clawock.portfolio import integrity, reconcile

    path = tmp_path / 'portfolio.json'
    _write(path, {'portfolios': {'hk_stocks': {'currency': 'HKD', 'cash_hkd': value, 'holdings': []}}})
    before = path.read_bytes()
    report = integrity.check(path)
    assert not report['ok']
    assert any(integrity.blocks_money_publication(finding) for finding in report['findings'])
    assert any(f['code'] == 'NUMERIC_INVALID' and 'cash_hkd' in f['msg']
               for f in report['findings'])
    assert reconcile.main(['--path', str(path)]) == 2
    assert 'NUMERIC_INVALID' in capsys.readouterr().out
    assert path.read_bytes() == before


@pytest.mark.parametrize('holding', [
    {'shares': 10, 'cost_basis': 1, 'current_value': 'NaN'},
    {'shares': 1e200, 'cost_basis': 1, 'current_price': 1e200},
])
def test_aggregates_refuses_unrepresentable_carry_or_derived_value(tmp_path, holding, capsys):
    path = tmp_path / 'portfolio.json'
    _write(path, {'portfolios': {'us_stocks': {'holdings': [holding]}}})
    before = path.read_bytes()
    for flags in ([], ['--dry-run']):
        assert aggregates.main(['--path', str(path), *flags]) == 2
        assert path.read_bytes() == before
        assert 'NUMERIC_INVALID' in capsys.readouterr().err


@pytest.mark.parametrize('price', [0, -1])
def test_nonpositive_current_mark_blocks_reconcile_without_writing(tmp_path, price, capsys):
    from clawock.portfolio import integrity, reconcile

    path = tmp_path / 'portfolio.json'
    _write(path, {'portfolios': {'us_stocks': {'currency': 'USD', 'holdings': [
        {'ticker': 'X', 'shares': 10, 'cost_basis': 5, 'current_price': price,
         'prev_close': 6, 'day_session_date': '2026-12-04'},
    ]}}})
    before = path.read_bytes()
    assert any(f['code'] == 'CURRENT_INVALID' and integrity.blocks_money_publication(f)
               for f in integrity.check(path)['findings'])
    for command in (aggregates, reconcile):
        assert command.main(['--path', str(path)]) == 2
        assert path.read_bytes() == before
        captured = capsys.readouterr()
        assert 'CURRENT_INVALID' in captured.out + captured.err


def test_reconcile_rolls_back_ledger_when_integrity_report_write_fails(tmp_path, monkeypatch):
    """#4201: if writing integrity_report.json fails after the ledger commit,
    reconcile restores the original raw ledger bytes and report state before
    propagating the error."""
    import os
    from clawock.portfolio import integrity, reconcile

    portfolio = tmp_path / 'portfolio.json'
    report_path = tmp_path / 'integrity_report.json'
    original_doc = {'portfolios': {'hk_stocks': {
        'currency': 'HKD',
        'holdings': [{'ticker': 'X', 'shares': 0, 'current_value': 123,
                      'pnl_abs': 123, 'pnl_percent': 123,
                      'today_change': 123, 'today_change_pct': 123}],
        'total_current_value': 123, 'total_cost': 0, 'total_pnl': 123,
        'total_pnl_percent': 0, 'today_total_change': 123,
    }}}
    portfolio.write_text(json.dumps(original_doc), encoding='utf-8')
    original_bytes = portfolio.read_bytes()
    prior_report_bytes = b'{"ok": true, "previous": true}\n'
    report_path.write_bytes(prior_report_bytes)

    monkeypatch.setattr(integrity, 'out_path', lambda: report_path)
    real_safe_write_json = reconcile.safe_write_json
    calls = []

    def flaky(path, data, *args, **kwargs):
        calls.append(os.fspath(path))
        if len(calls) == 2:
            raise OSError('simulated report write failure')
        return real_safe_write_json(path, data, *args, **kwargs)

    monkeypatch.setattr(reconcile, 'safe_write_json', flaky)
    with pytest.raises(OSError, match='simulated report write failure'):
        reconcile.main(['--path', str(portfolio)])

    assert len(calls) == 2
    assert portfolio.read_bytes() == original_bytes
    assert report_path.read_bytes() == prior_report_bytes

