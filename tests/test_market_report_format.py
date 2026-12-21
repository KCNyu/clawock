"""Market cards must remain readable after binding and mobile line wrapping."""
from clawock.decision.daily_action import resolve
from clawock.market_data import hk_analysis
from clawock.prose_claims import ClaimRenderer


def test_coverage_counts_keep_tokens_and_labels():
    renderer = ClaimRenderer({
        'quote_coverage': {'active': 6, 'refreshed': 6},
        'anomalies': [{'ticker': '01234'}],
        'peer_scan': {
            'CRCL': {'rank': None, 'rank_size': 1, 'top_3': [{'ticker': 'CRCL', 'pct_1d': 0.33}]},
            'RKLX': {'rank': 3, 'rank_size': 11, 'top_3': [{'ticker': 'ASTS', 'pct_1d': 21.98}]},
        },
    })
    draft = ('[[/ctx/anomalies/0/ticker]]\n[[/ctx/quote_coverage/refreshed]]\n'
             '[[/ctx/quote_coverage/active]]\n已核 [[/ctx/quote_coverage/active]] 只\n'
             '[[/ctx/peer_scan/CRCL/top_3/0/pct_1d]]\n'
             '[[/ctx/peer_scan/RKLX/top_3/0/pct_1d]]')
    assert renderer.render(draft, '报告', report_labels=True) == (
        '异动标的 01234\n已刷新行情 6 只\n在场持仓 6 只\n已核 6 只\n'
        'CRCL 同业仅自身：+0.33%\nRKLX 同业参考：ASTS +21.98%')
    assert renderer.action_lines == [
        '异动标的 01234', '已刷新行情 6 只', '在场持仓 6 只',
        'CRCL 同业仅自身：+0.33%', 'RKLX 同业参考：ASTS +21.98%',
    ]


def test_wechat_news_headlines_avoid_midword_truncation(monkeypatch, capsys):
    from clawock.market_data import us_analysis

    title = 'Circle Internet Group (CRCL) Could Be 48% Undervalued'
    long_title = (
        "Nvidia's $952 billion day leads the year that shook Wall Street "
        'and reshaped artificial intelligence spending worldwide'
    )
    us_data = {'portfolios': {'us_stocks': {'holdings': [
        {'ticker': 'CRCL', 'shares': 2, 'avg_cost': 87, 'current_price': 45.73,
         'today_change_pct': 0.33, 'pnl_percent': -47.4, 'pnl': -83},
    ], 'realized_pnl': 0}}}
    analyses = [{
        'holding': us_data['portfolios']['us_stocks']['holdings'][0],
        'signal': 'HOLD', 'reasons': [],
        'news': [{'headline': title}, {'headline': long_title}],
    }]
    us_analysis.print_wechat_report(us_data, analyses, md_table=True)
    us_out = capsys.readouterr().out
    assert title in us_out
    assert 'Could Be 48% Und\n' not in us_out
    assert '…' in us_out and 'worldwid…' not in us_out

    holding = dict(ticker='01234', stock_name='EXAMPLE-W', shares=10, current_price=5)
    monkeypatch.setattr(hk_analysis, 'region_book', lambda *_: (None, {'holdings': [holding]}))
    monkeypatch.setattr(hk_analysis, 'fetch_indices', dict)
    monkeypatch.setattr(hk_analysis, 'today_pnl_for_session', lambda *_: 0)
    monkeypatch.setattr(hk_analysis, 'signal', lambda _: 'HOLD')
    hk_analysis.print_wechat_report({}, {'01234': [{'headline': title}]}, md_table=True)
    hk_out = capsys.readouterr().out
    assert title in hk_out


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
