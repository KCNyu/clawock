"""Market cards must remain readable after binding and mobile line wrapping."""
from clawock.decision.daily_action import resolve
from clawock.market_data import hk_analysis
from clawock.prose_claims import ClaimRenderer


def test_coverage_counts_keep_tokens_and_labels():
    renderer = ClaimRenderer({'quote_coverage': {'active': 6, 'refreshed': 6},
                              'anomalies': [{'ticker': '01234'}]})
    draft = ('[[/ctx/anomalies/0/ticker]]\n[[/ctx/quote_coverage/refreshed]]\n'
             '[[/ctx/quote_coverage/active]]\n已核 [[/ctx/quote_coverage/active]] 只')
    assert renderer.render(draft, '报告', report_labels=True) == (
        '异动标的 01234\n已刷新行情 6 只\n在场持仓 6 只\n已核 6 只')
    assert renderer.action_lines == ['异动标的 01234', '已刷新行情 6 只', '在场持仓 6 只']


def test_signal_keeps_full_name(monkeypatch, capsys):
    holding = dict(ticker='01234', stock_name='EXAMPLE-W', shares=10, current_price=5)
    monkeypatch.setattr(hk_analysis, 'region_book', lambda *_: (None, {'holdings': [holding]}))
    monkeypatch.setattr(hk_analysis, 'fetch_indices', dict)
    monkeypatch.setattr(hk_analysis, 'today_pnl_for_session', lambda *_: 0)
    monkeypatch.setattr(hk_analysis, 'signal', lambda _: '✋ STOP?')
    hk_analysis.print_wechat_report({}, md_table=True)
    assert 'STOP? 01234 EXAMPLE-W |' in capsys.readouterr().out


def test_plan_notice_distinguishes_prior_and_same_day():
    old = dict(ticker='01234', leg='HK', action='hold_and_watch', decision_id='a',
               plan_date='2026-01-05', condition={'type': 'open'})
    new = dict(old, decision_id='b', plan_date='2026-01-06', condition={'type': 'manual'})
    winners, notices = resolve([old, new], new['plan_date'], lambda _: True)
    assert winners[0]['decision_id'] == 'b'
    assert notices == ['01234 计划冲突，以 2026-01-06 决定为准']
    assert resolve([new, new], new['plan_date'], lambda _: True) == (
        [], ['01234 同日冲突或字段无效，暂停并复核'])
