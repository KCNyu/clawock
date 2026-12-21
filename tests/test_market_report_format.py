"""Market cards must remain readable after binding and mobile line wrapping."""
from clawock.harness.chat_card import wechat_market_rows
from clawock.decision.daily_action import resolve
from clawock.harness import report
from clawock.market_data import hk_analysis
from clawock.reporting.evidence import render


def test_mobile_values_stay_paired_and_malformed_tables_fail():
    table = ('| 今日 HKD | 市值 | 亏损 |\n|---:|---:|---:|\n| +1 | 123 | 2/3 |\n\n'
             '| 代码 | 股 | 成本 | 现价 | 今日 | 浮% | 浮$ |\n'
             '|:---|---:|---:|---:|---:|---:|---:|\n'
             '| 01234 | 100 | 12 | 10 | +1% | -17% | -200 |')
    mobile = wechat_market_rows(table)
    assert '今日 HKD +1 · 市值 123\n亏损 2/3' in mobile
    assert '01234 · 100股 · 成本 12 · 现价 10\n  今日 +1% · 浮盈亏 -17%（-200）' in mobile
    assert wechat_market_rows(mobile) == mobile
    for cell in ('2/3 |', '-200 |'):
        broken = table.replace(cell, '')
        issues = report.validate(broken, {}, '')
        assert report.categorize([i for i in issues if '列数不一致' in i]) == 'fail'


def test_coverage_counts_keep_tokens_and_labels():
    catalog = {f'quote_coverage.{key}': {'token': f'[[/ctx/quote_coverage/{key}]]'}
               for key in ('active', 'refreshed')}
    text, used = render('{{quote_coverage.active}}\n{{quote_coverage.refreshed}}\n已核 {{quote_coverage.active}}', catalog)
    assert text == ('在场持仓 [[/ctx/quote_coverage/active]] 只\n'
                    '已刷新行情 [[/ctx/quote_coverage/refreshed]] 只\n已核 [[/ctx/quote_coverage/active]]')
    assert len(used) == 3
    body = report.assemble_message({'anomalies': [{'ticker': '01234'}]}, '▎情绪面\n01234')
    assert '异动标的 01234' in body
    issues = report.validate(body + '\n4\n4', {}, '')
    assert report.categorize([i for i in issues if '数字单独成行' in i]) == 'fail'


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
