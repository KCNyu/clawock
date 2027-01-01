"""The chat card on both markets, every slot (kcn 2026-10-20: 港美股的开盘盘中收盘都做).

The intraday check-in (`chat_card.render`) and the open/mid/pm/close reports
(`chat_card.render_report`) read the same analyzer text, and the two markets
write it differently: HK has an index strip, no `$` on its P&L, `2x杠杆敞口`
and `✋ STOP?` signals; US has `$`, 已实现, `杠杆ETF敞口` and `▼ STOP-LOSS` /
`△ WATCH`. The blocks below are trimmed from live analyzer output
(HK 2026-10-16 10:33 HKT, US 2026-10-19 14:03 ET).
"""
from __future__ import annotations

import pytest

from clawock.decision.plans import ORDER_BLOCK_HEADER
from clawock.harness import chat_card, intraday_preflight
from clawock.harness.report_preflight import TITLE_TEMPLATES

HK = """🇭🇰 港股盯盘 | 10/16 10:33 HKT
  恒指 24,321 ▲1.07%  恒科 4,130 ▲1.70%

📊 市值 HK$54,416 | 浮盈 -60,275 (-52.6%) | 今日 +1,691

| 代码  |    股 |   成本 |   现价 |   今日 |    浮% |     浮$ |
|:------|------:|-------:|-------:|-------:|-------:|--------:|
| 00100 |   140 | 508.47 | 186.40 |  +3.8% | -63.3% | -45,090 |
| 07226 |  7200 | 4.1175 |   2.57 |  +3.5% | -37.6% | -11,142 |
| 07709 |   100 |  20.04 |  19.87 |  -0.8% |  -0.8% |     -17 |

⚠️ 信号
  ✋ STOP? 00100 MINIMA | 今日+3.8% 浮-63.3%
  ✋ STOP? 07226 南方2倍做多 | 今日+3.5% 浮-37.6%
  △ WATCH 07709 2x SKHY | 今日-5.2% 浮-0.8%

📉 亏损持仓 3/3  |  2x杠杆敞口 38%"""

US = """🇺🇸 美股盯盘 | 10/19 14:03 ET

📊 市值 $3,210 | 浮盈 $-1,227 (-27.6%) | 今日 +$58 | ✅ 已实现 +$2,376

| 代码  |    股 |   成本 |   现价 |   今日 |    浮% |     浮$ |
|:------|------:|-------:|-------:|-------:|-------:|--------:|
| RKLX  |    10 |  49.69 |   9.06 |  +4.1% | -81.8% |    -406 |
| SPCX  |     1 | 147.50 | 147.45 |  +1.0% |  -0.0% |      -0 |

⚠️ 信号
  ▼ STOP-LOSS RKLX | 今日+4.1% 浮-81.8%
     · 浮亏 -81.8% 警惕止损
  △ WATCH SPCX | 今日+1.0% 浮-0.0%

📉 亏损持仓 2/2  |  杠杆ETF敞口 90%

📰 新闻
📰 SPCX (5条)
   · Top Midday Stories"""

TABLE_HEAD = '| 代码  |    股 |   成本 |   现价 |   今日 |    浮% |     浮$ |'
ORDERS = f'\n\n{ORDER_BLOCK_HEADER}\n  ◆ 07226 清仓 7200股 | 开盘 | 风控纪律'
PROSE = '▎要点\n1) 恒科反弹，07226 跟随。\n2) 纪律单照走。'

HK_SUMMARY_DATA = {
    'currency': 'HKD', 'today_pnl': 1691, 'market_value': 54416,
    'total_pnl': -60275, 'total_pnl_pct': -52.6, 'realized_pnl': None,
    'loss_count': 3, 'active_count': 3, 'leverage_label': '2x杠杆', 'leverage_pct': 38,
}
US_SUMMARY_DATA = {
    'currency': 'USD', 'today_pnl': 58, 'market_value': 3210,
    'total_pnl': -1227, 'total_pnl_pct': -27.6, 'realized_pnl': 2376,
    'loss_count': 2, 'active_count': 2, 'leverage_label': '杠杆', 'leverage_pct': 90,
}
HK_INDEX_STRIP = ['恒指 24,321 ▲1.07%  恒科 4,130 ▲1.70%']
HK_SIGNALS = [
    {'kind': 'STOP?', 'level': 'STOP', 'ticker': '00100', 'name': 'MINIMA', 'today_pct': 3.8, 'pnl_pct': -63.3, 'reasons': []},
    {'kind': 'STOP?', 'level': 'STOP', 'ticker': '07226', 'name': '南方2倍做多', 'today_pct': 3.5, 'pnl_pct': -37.6, 'reasons': []},
    {'kind': 'WATCH', 'level': 'WATCH', 'ticker': '07709', 'name': '2x SKHY', 'today_pct': -5.2, 'pnl_pct': -0.8, 'reasons': []},
]
US_SIGNALS = [
    {'kind': 'STOP-LOSS', 'level': 'STOP', 'ticker': 'RKLX', 'name': '', 'today_pct': 4.1, 'pnl_pct': -81.8,
     'reasons': ['浮亏 -81.8% 警惕止损']},
    {'kind': 'WATCH', 'level': 'WATCH', 'ticker': 'SPCX', 'name': '', 'today_pct': 1.0, 'pnl_pct': 0.0, 'reasons': []},
]
US_NEWS = [{'ticker': 'SPCX', 'mark': '', 'count': 5, 'titles': ['Top Midday Stories']}]
HK_ORDERS = [dict(ticker='07226', action='cut', shares=7200, condition='open', driven_by='risk_rule')]


def _no_dangling_dot(lines):
    return all(not line.startswith('·') and not line.rstrip().endswith('·') and '·  ·' not in line
               and '· ·' not in line for line in lines)


# kcn 2026-10-27: 今日 moved from its own bold line into the first column of
# the summary table (「进入到第一列表格里面去吧，方便看」); the header names
# the currency. Before: `**今日 +$58**`, blank, then the five-column table.
HK_SUMMARY = ['', '| 今日 HKD | 市值 | 浮亏 | 亏损 | 2x杠杆 |', '|---:|---:|---:|---:|---:|',
              '| +1,691 | 54,416 | -60,275（-52.6%） | 3/3 | 38% |']
US_SUMMARY = ['', '| 今日 USD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |', '|---:|---:|---:|---:|---:|---:|',
              '| +58 | 3,210 | -1,227（-27.6%） | +2,376 | 2/2 | 90% |']


def test_hk_intraday_card_keeps_hk_money_hkt_and_the_index_strip():
    lines = chat_card.render(analyzer=HK, account_summary=HK_SUMMARY_DATA, index_strip=HK_INDEX_STRIP).splitlines()
    assert lines[0] == '**🇭🇰 港股盯盘 · 10/16 10:33 HKT**'
    assert lines[1:5] == HK_SUMMARY
    # HK P&L has no `$`; the card must not invent one.
    assert not any('$' in line for line in lines[1:5])
    # The 恒指/恒科 strip is data: it stays, under the totals and above the table,
    # after a blank line (a plain line under a table would be read as a row).
    strip = lines.index('恒指 24,321 ▲1.07%  恒科 4,130 ▲1.70%')
    assert lines[strip - 1] == '' and 4 < strip < lines.index(TABLE_HEAD)


def test_us_intraday_card_keeps_dollars_et_and_has_no_strip():
    lines = chat_card.render(analyzer=US, account_summary=US_SUMMARY_DATA).splitlines()
    assert lines[0] == '**🇺🇸 美股盯盘 · 10/19 14:03 ET**'
    assert lines[1:5] == US_SUMMARY
    assert lines[5] == ''
    assert not any('恒指' in line for line in lines)


def test_today_leads_the_summary_table_and_its_header_names_the_currency():
    """Today leads the summary table; currency is named once in the header from structured data."""
    us = {
        'currency': 'USD', 'today_pnl': -284, 'market_value': 3403,
        'total_pnl': -1033, 'total_pnl_pct': -23.3, 'realized_pnl': 2376,
        'loss_count': 2, 'active_count': 4, 'leverage_label': '杠杆ETF敞口', 'leverage_pct': 90,
    }
    lines = chat_card.summary_lines(us)
    assert lines == ['', '| 今日 USD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |', '|---:|---:|---:|---:|---:|---:|',
                     '| -284 | 3,403 | -1,033（-23.3%） | +2,376 | 2/4 | 90% |']
    assert not any('$' in line or '**' in line for line in lines)
    hk = chat_card.summary_lines({
        'currency': 'HKD', 'today_pnl': -2190, 'market_value': 49602,
        'total_pnl': -65088, 'total_pnl_pct': -56.8,
    })
    assert hk[1].startswith('| 今日 HKD |') and hk[3].startswith('| -2,190 |')


@pytest.mark.parametrize('summary_data, expected_nums', [
    (US_SUMMARY_DATA, ['3,210', '1,227', '27.6', '58', '2,376', '2/2', '90%']),
    (HK_SUMMARY_DATA, ['54,416', '60,275', '52.6', '1,691', '3/3', '38%']),
])
def test_every_summary_number_survives_the_layout(summary_data, expected_nums):
    card = '\n'.join(chat_card.summary_lines(summary_data))
    for number in expected_nums:
        assert number in card, f'{number} missing from {card!r}'


def test_hk_card_has_no_us_leverage_or_realised_column():
    lines = chat_card.render(analyzer=HK, account_summary=HK_SUMMARY_DATA).splitlines()
    assert '已实现' not in lines[2] and '| 杠杆 |' not in lines[2]
    # The HK analyzer's own 2x exposure is kept (it is HK data), under its own label.
    assert '2x杠杆' in lines[2]


def test_telegram_receives_the_same_text_as_a_code_block_table():
    """One text for both channels: Telegram's `markdown.tables = code` sends the
    summary table as an aligned code block, like the holdings table under it,
    with no `**` in a cell (it would show literally there). The table stays a well-formed
    single-row table with a blank line on both sides."""
    lines = chat_card.render(analyzer=US, account_summary=US_SUMMARY_DATA).splitlines()
    head = lines.index('| 今日 USD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |')
    assert lines[head - 1] == '' and lines[head + 3] == ''
    assert lines[head + 1].count('|') == lines[head].count('|') == lines[head + 2].count('|')


@pytest.mark.parametrize('name, underlying', [('07226', 'HSTECH'), ('07709', 'SKHY')])
def test_mover_row_keeps_missing_underlying_move_explicit(name, underlying):
    legs = intraday_preflight.leverage_legs(
        'hk', [{'ticker': name, 'pct_1d': 3.5}],
        {'rows': {name: {'leveraged': f'2x {underlying}'}}}, '', {},
        bars=lambda *_a: [], session_date='2026-10-20')
    assert legs[0]['underlying_pct'] is None
    assert legs[0]['expected_pct'] is None and legs[0]['gap_pp'] is None
    rows = chat_card.mover_rows(
        [(name, 3.5)], legs, {name: {'status': 'no_recent_disclosure'}})
    assert rows == [f'- **{name} +3.5%** · {underlying} 今日涨跌本档未取到 · 无公告']
    assert rows[0] in chat_card.render(analyzer=HK, changes=rows).splitlines()



def test_mover_row_marks_a_found_filing_as_news():
    assert chat_card.mover_rows(
        [('RKLX', 7.9)], [], {'RKLX': {'status': 'found'}}
    ) == ['- **RKLX +7.9%** · **有公告**']
    assert chat_card.mover_rows(
        [('RKLX', 7.9)], [], {'RKLX': {'status': 'degraded'}}
    ) == ['- **RKLX +7.9%**']


@pytest.mark.parametrize('gap, suffix', [(None, ''), (0.3, ''), (1.5, '（偏离 +1.5pp）')])
def test_mover_row_with_underlying_move_and_optional_gap(gap, suffix):
    legs = [{'ticker': '07226', 'underlying': 'HSTECH', 'underlying_pct': 1.23,
             'decimals': 2, 'gap_pp': gap}]
    assert chat_card.mover_rows([('07226', 3.5)], legs, {}) == [
        f'- **07226 +3.5%** · HSTECH +1.23%{suffix}']


@pytest.mark.parametrize('summary_data, expected', [
    ({'currency': 'HKD', 'today_pnl': 1691, 'market_value': 54416, 'total_pnl': -60275, 'total_pnl_pct': -52.6},
     ['', '| 今日 HKD | 市值 | 浮亏 |', '|---:|---:|---:|', '| +1,691 | 54,416 | -60,275（-52.6%） |']),
    ({'currency': 'HKD', 'market_value': 54416, 'total_pnl': 1200, 'total_pnl_pct': 2.1, 'loss_count': 0, 'active_count': 3},
     ['', '| 市值 | 浮盈 | 亏损 |', '|---:|---:|---:|', '| 54,416 | +1,200（+2.1%） | 0/3 |']),
    ({'currency': 'USD', 'total_pnl': -1227, 'total_pnl_pct': -27.6}, ['', '| 浮亏 |', '|---:|', '| -1,227（-27.6%） |']),
    ({'loss_count': 3, 'active_count': 3, 'leverage_label': '2x杠杆敞口', 'leverage_pct': 38},
     ['', '| 亏损 | 2x杠杆 |', '|---:|---:|', '| 3/3 | 38% |']),
    ({'currency': 'USD', 'today_pnl': 7}, ['', '| 今日 USD |', '|---:|', '| +7 |']),
    ({'today_pnl': 1691}, ['', '| 今日 |', '|---:|', '| +1,691 |']),
    ({}, []),
])
def test_summary_lines_hold_their_shape_when_fields_are_missing(summary_data, expected):
    lines = chat_card.summary_lines(summary_data)
    assert lines == expected
    assert _no_dangling_dot(lines)


@pytest.mark.parametrize('phase', ['open', 'mid', 'pm', 'close'])
def test_hk_reports_put_holdings_between_strip_and_actions(phase):
    title = TITLE_TEMPLATES[('hk', phase)].format(date='2026-10-16')
    card = chat_card.render_report(
        title, HK, PROSE,
        account_summary=HK_SUMMARY_DATA,
        index_strip=HK_INDEX_STRIP,
        signals=HK_SIGNALS,
        open_orders=HK_ORDERS,
    )
    lines = card.splitlines()
    # WeChat shows `## ` literally and unbolded; the title is a bold line.
    assert lines[0] == '**' + title.replace('2026-10-16', '10/16').replace('｜', ' · ') + '**'
    assert lines[1:5] == HK_SUMMARY
    assert lines.index('恒指 24,321 ▲1.07%  恒科 4,130 ▲1.70%') + 2 == lines.index(TABLE_HEAD)
    # `✋ STOP?` is a stop: it goes under 待你处理 with its ticker; a stop
    # whose ticker already has an order is that order, not a second row.
    assert chat_card.ACTION in lines and '****' not in card
    action = lines[lines.index(chat_card.ACTION) + 1:lines.index(chat_card.ACTION) + 3]
    assert action == ['- **07226** 清仓 7200股 · 开盘 · 风控纪律 · 执行待核验',
                      '- **00100** 止损线已破 · MINIMA | 今日+3.8% 浮-63.3%']
    assert '| 07709 | WATCH | 2x SKHY ｜ 今日-5.2% 浮-0.8% |' in lines
    assert (lines.index(TABLE_HEAD) < lines.index(chat_card.ACTION) < lines.index(chat_card.SIGNALS)
            < lines.index(chat_card.JUDGMENT) < lines.index('**要点**'))
    assert not any(line.startswith(('▎', '📊', '📉', '⚠️', '✋')) for line in lines)


@pytest.mark.parametrize('phase', ['open', 'close'])
def test_us_reports_read_their_signal_glyphs_too(phase):
    title = TITLE_TEMPLATES[('us', phase)].format(date='2026-10-19')
    lines = chat_card.render_report(
        title, US, PROSE,
        account_summary=US_SUMMARY_DATA,
        holdings={"SPCX": {"today_change_pct": 1.0, "pnl_percent": 0.0}},
        signals=US_SIGNALS,
        news=US_NEWS,
    ).splitlines()
    assert lines[0].startswith('**') and lines[0].endswith('**') and '10/19' in lines[0] and '｜' not in lines[0]
    assert '- **RKLX** 止损线已破 · 今日+4.1% 浮-81.8% · 浮亏 -81.8% 警惕止损' in lines
    assert '| SPCX | WATCH | — |' in lines
    assert lines.index(TABLE_HEAD) < lines.index(chat_card.ACTION) < lines.index(chat_card.SIGNALS)
    assert '- **SPCX** · 5 条 · Top Midday Stories' in lines
    assert '****' not in '\n'.join(lines)


def test_report_prose_bolds_only_the_paragraph_labels():
    """kcn 2026-10-20 「太多加粗了」: a ▎ line is a small bold label; the
    paragraph after it — inline after `｜` (US) or on the next lines (HK) — is plain."""
    prose = ('▎情绪面｜同业齐涨，反弹不代表扭转。\n加密端偏弱。\n'
             '▎技术面\nRSI 超卖。\n▎操作建议：纪律单照走。')
    lines = chat_card.render_report('🌙 美股收盘日报｜2026-10-19', US, prose).splitlines()
    body = lines[lines.index('**情绪面**'):]
    while body and body[-1] == '':
        body.pop()
    assert body == ['**情绪面**', '同业齐涨，反弹不代表扭转。', '加密端偏弱。', '',
                    '**技术面**', 'RSI 超卖。', '', '**操作建议**', '纪律单照走。']


def test_report_news_keeps_each_sentiment_mark_on_its_own_ticker():
    """Structured news entries preserve each ticker's sentiment mark independently."""
    news_items = [
        {'ticker': 'SPCX', 'mark': '', 'count': 5, 'titles': ['Top Midday Stories', 'SpaceX midday']},
        {'ticker': 'SPCH', 'mark': '⚠️', 'count': 2, 'titles': ['SPCH leverage decay']},
        {'ticker': 'RKLX', 'mark': '✅', 'count': 1, 'titles': ['RKLX bounce']},
    ]
    lines = chat_card.render_report(
        '🌙 美股收盘日报｜2026-10-19', US, PROSE,
        account_summary=US_SUMMARY_DATA, news=news_items,
    ).splitlines()
    assert '- **SPCH** ⚠️ · 2 条 · SPCH leverage decay' in lines
    assert '- **RKLX** ✅ · 1 条 · RKLX bounce' in lines
    assert '- **SPCX** · 5 条 · Top Midday Stories；SpaceX midday' in lines


def test_hk_compact_intraday_preserves_book_and_surfaces_actions():
    from clawock.harness import intraday_postflight as post

    groups, changes = chat_card.change_groups(
        [('01234', 5.0)], [], {},
        soft_events=[
            {'ticker': '01234', 'kind': 'soft_move', 'pct_1d': 5.0, 'band': '2.5-3', 'prior_bands': []},
            {'ticker': '01234', 'kind': 't0_grade', 'grade': '追高低质', 'prior_grades': ['观察']},
        ],
    )
    observations = (groups, {'rows': [
        dict(label='INDEX', holdings=['01234'], close=9, prior_20d_high=10,
             pct_from_high=-10, zscore20=1.2, state_zh='接近'),
        dict(label='OTHER', state_zh='观察'),
    ]}, {'01234'}, 5)
    alerts, note = chat_card.plan_summary([
        {'kind': 'hold', 'ticker': '01234', 'detail': '持有（不下单）', 'group_key': '持有（不下单）', 'line': '01234 持有（不下单）'},
        {'kind': 'hold', 'ticker': '05678', 'detail': '持有（不下单）', 'group_key': '持有（不下单）', 'line': '05678 持有（不下单）'},
        {'kind': 'conflict', 'ticker': '01234', 'detail': '计划冲突，以 2026-01-06 决定为准',
         'group_key': '计划冲突，以 2026-01-06 决定为准', 'line': '01234 计划冲突，以 2026-01-06 决定为准'},
        {'kind': 'truncated', 'ticker': None, 'detail': '计划超出展示上限', 'group_key': None, 'line': '计划超出展示上限'},
    ])
    assert alerts == ['- 计划超出展示上限']
    assert note.count('持有（不下单）') == 1
    assert '**计划**\n- 持有（不下单） · 01234、05678\n- 计划冲突，以 2026-01-06 决定为准 · 01234' in note
    review = dict(plan_status='ok', execution_status='ok', intraday_status='ok',
                  counts=dict(unknown=2, followed=0, not_followed=0), observed_signals=[dict(ticker='OLD')])
    card = chat_card.render(analyzer=HK, account_summary=HK_SUMMARY_DATA, compact=True,
                            changes=changes, observations=observations, plan_note=note,
                            action=['- 核对订单'], health=['⛔ 资讯缺口'], session_review=review)
    assert card.index('核对订单') < card.index('待核验 2') < card.index('本档变化')
    assert card.index(TABLE_HEAD) < card.index(chat_card.ACTION) < card.index('核对订单')
    assert card.index('本档变化') < card.index('资讯缺口')
    assert '已执行 0' not in card and 'OLD' not in card and '无已验证' not in card
    assert '首入区间' in card and 'T+0→追高低质' in card and '今日+5.0%' in card
    assert '| INDEX | ⚠️01234 接近 @9 | 10/10.0 | 1.20 |' in card
    assert '| OTHER | 观察 @— | — | — |' in card
    for line in chat_card.render(analyzer=HK, account_summary=HK_SUMMARY_DATA).splitlines():
        if line.startswith('|'):
            assert line in card.splitlines()
    ctx = dict(raw_wechat_block=card, card_marks={'new': ['01234']})
    message = post.assemble_message(ctx, '▎我的看法\n继续观察\n下一触发：01234 上破 10')
    assert message.index('核对订单') < message.index('OTHER') < message.index('上破') < message.index('我的看法')
    assert post.render_for_channel(message, ctx, 'wechat').replace('**', '') == (
        post.render_for_channel(message, ctx, 'telegram').replace('**', ''))


def test_observations_keep_divergent_quotes_and_proxy_risk():
    book = ['| 代码 | 现价 | 今日 |', '|---|---|---|', '| AAA | 12.00 | +5.01% |',
            '| BBB | 13 | -2.00% |']
    groups = {'AAA': ['+5.0%', ['变档'], ''], 'BBB': ['-3.0%', [], '无公告']}
    radar = {'rows': [dict(label='AAA', close=12, state='近'), dict(label='BBB', close=14, state='近'),
                      dict(label='INDEX', holdings=['AAA'], close=100, state='近'), dict(label='MORE')]}
    lines = chat_card.observation_table(book, groups, radar, {'AAA'}, 3, holdings=[
        dict(ticker='AAA', price=12, pct_1d=5.01), dict(ticker='BBB', price=13, pct_1d=-2)])
    text = '\n'.join(lines)
    assert text.count('| AAA |') == 1 and '变档' in text and '雷达均为近' in text
    assert '今日+5.0%' not in text and '@12' not in text
    assert '今日-3.0%' in text and '@14' in text and '无公告' in text
    assert '⚠️AAA' in text and '@100' in text and '另有 1 条' in text


@pytest.mark.parametrize('block, summary_data, sigs', [
    (HK, HK_SUMMARY_DATA, HK_SIGNALS),
    (US, US_SUMMARY_DATA, US_SIGNALS),
])
def test_missing_author_keeps_a_readable_card(block, summary_data, sigs):
    plan = {'open': [{'ticker': 'AAA', 'action': 'hold_and_watch'}, {'ticker': 'BBB', 'action': 'hold_and_watch'}]}
    card = chat_card.render_report(
        '快报', block, '',
        account_summary=summary_data, signals=sigs, plan_context=plan,
    )
    assert '持有（不下单） · AAA、BBB' in card
    assert card.index(TABLE_HEAD) < card.index(chat_card.ACTION) < card.index('本档摘要')
    assert card.count(chat_card.JUDGMENT) == 1 and chat_card.MISSING_VIEW in card
    assert 'Validation' not in card


def test_degradation_footer_follows_judgment_and_preserves_other_alerts():
    from clawock.harness._watchdog_common import deterministic_fallback

    alerts = '⛔ 资讯缺口：甲\n⛔ 一级源降级：乙'
    suffix = '\n\n---\n\n> ⛔ 资讯缺口：甲\n>\n> ⛔ 一级源降级：乙'
    card = chat_card.render_report('开盘', HK + '\n\n' + alerts, PROSE)
    assert card.endswith(suffix) and card.count('⛔') == 2
    assert chat_card.health_footer(card) == card
    raw = '⛔ 风险复查\n\n' + alerts
    fallback = deterministic_fallback(raw, '隔夜', 'timeout')
    assert fallback.endswith('⛔ 风险复查\n\n' + chat_card.MISSING_VIEW + suffix)


def test_signal_table_only_omits_matching_holding_quotes():
    block = HK.replace('+3.8% |', '+3.75% |')
    sigs = [
        {'kind': 'STOP?', 'level': 'STOP', 'ticker': '00100', 'name': 'MINIMA',
         'today_pct': 3.8, 'pnl_pct': -63.3, 'reasons': ['原因 | 保留']},
        {'kind': 'WATCH', 'level': 'WATCH', 'ticker': '07709', 'name': '2x SKHY',
         'today_pct': -5.2, 'pnl_pct': -0.8, 'reasons': []},
    ]
    holdings = {'00100': {'today_change_pct': 3.75, 'pnl_percent': -63.3}}
    card = chat_card.render_report('', block, '', held={'00100'}, signals=sigs, holdings=holdings)
    assert '**信号**\n\n| 代码 | 信号 | 状态 / 说明 |' in card
    assert '| 00100 | STOP? | 计划持有 · MINIMA · 原因 ｜ 保留 |' in card
    assert '| 07709 | WATCH | 2x SKHY ｜ 今日-5.2% 浮-0.8% |' in card
    divergent_pnl = [{**sigs[0], 'pnl_pct': -63.4}, sigs[1]]
    assert 'MINIMA ｜ 今日+3.8%' in chat_card.render_report('', block, '', held={'00100'}, signals=divergent_pnl, holdings=holdings)
    assert 'MINIMA ｜ 今日+3.8%' in chat_card.render_report(
        '', block.replace('| 00100 |', '| 00101 |'), '', held={'00100'}, signals=sigs,
    )


def test_compact_changes_split_columns_without_losing_radar_or_bolding_details():
    from clawock.harness import intraday_postflight as post

    groups = {'AAA': ['—', ['T+0 首入观察·偏高位/追高风险'], '无公告'],
              'BBB': ['—', [], '消息|' * 10 + '待核验']}
    radar = {'rows': [dict(label='AAA', close=232, prior_20d_high=240, pct_from_high=-3.3,
                           zscore20=1.45, state='近'), dict(label='CCC', state='近',
                                                           prior_20d_high=10, pct_from_high=2)]}
    from clawock.harness import archive_card
    archived = archive_card.replay_observations([], groups, radar, {'AAA'}, 3)
    assert '| AAA | ⚠️ T+0 首观偏高位追高险 无公告 @232 | 240/3.3 | 1.45 |' in archived
    lines = chat_card.observation_table([], groups, radar, {'AAA'}, 3)
    assert lines[0] == '雷达均为近，同价见持仓'
    assert all(line.startswith('|') for line in lines[1:])
    assert '| 代码 | 变化/风险 | 前高/距% | z |' in lines
    assert '| AAA | ⚠️ T+0 首入观察·偏高位/追高风险 无公告 @232 | 240/3.3 | 1.45 |' in lines
    assert '| CCC | @— | 10/+2.0 | — |' in lines
    assert '| BBB | ' + '消息｜' * 10 + '待核验 | — | — |' in lines
    assert len([line for line in lines if line.startswith('|')]) == 5
    body = '\n'.join(lines) + '\n\n| AAA | 原表 |'
    ctx = {'card_marks': {'new': ['AAA']}}
    wechat = post.render_for_channel(body, ctx, 'wechat')
    assert '| **AAA** | ⚠️ T+0 首入观察·偏高位/追高风险 无公告 @232 |' in wechat and '| **AAA** | **原表** |' in wechat
    assert wechat.replace('**', '') == post.render_for_channel(body, ctx, 'telegram')


def test_partial_source_warnings_follow_view_without_moving_watch_signals():
    notices = ['△ SEC直连降级、镜像已检查：ABC', '△ 一级源部分降级、镜像已检查：XYZ']
    raw = '\n'.join(['△ WATCH ABC', *notices, chat_card.MISSING_VIEW])
    card = chat_card.health_footer(raw)
    assert card == '△ WATCH ABC\n' + chat_card.MISSING_VIEW + '\n\n---\n\n> ' + '\n>\n> '.join(notices)
    assert chat_card.health_footer(card) == card


def test_unified_intraday_compact_table_absorbs_us_watch_and_hk_held_stop_without_stray_bullets():
    from clawock.harness import intraday_postflight as post, intraday_preflight as pre

    # US slot: unseen WATCH CRCL + mover RKLX + radar RKLB/SPCX -> all inside one 4-col table.
    us_holdings = [
        {'ticker': 'CRCL', 'price': 45.86, 'pct_1d': 0.61},
        {'ticker': 'RKLX', 'price': 10.55, 'pct_1d': 6.78},
        {'ticker': 'SPCX', 'price': 152.88, 'pct_1d': -0.73},
        {'ticker': 'SPCH', 'price': 9.07, 'pct_1d': -1.31},
    ]
    us_radar = {
        'rows': [
            dict(label='RKLB', state_zh='机会·突破', holdings=['RKLX'],
                 close=61.96, prior_20d_high=61.44, pct_from_high=0.85, zscore20=1.58),
            dict(label='SPCX', state_zh='机会·接近', holdings=['SPCX', 'SPCH'],
                 close=152.81, prior_20d_high=156.97, pct_from_high=-2.65, zscore20=1.56),
        ],
        'levels': {
            'CRCL': dict(holdings=['CRCL'], prior_20d_high=54.9, close=45.88, pct_from_high=-16.43),
        },
    }
    us_parts = pre.card_inputs(
        signals_detail=[
            {'level': 'WATCH', 'ticker': 'CRCL', 'line': '△ WATCH CRCL | 今日+0.6% 浮-47.3%'},
            {'level': 'STOP', 'ticker': 'RKLX', 'line': '▼ STOP-LOSS RKLX | 今日+6.8% 浮-52.1%'},
        ],
        holding_policies={}, seen_signals=set(), p0_lines=[],
        plan_ctx={'plan_date': '2026-12-21', 'open': [
            {'ticker': 'RKLX', 'action': 'cut', 'shares': 30, 'condition': 'open', 'driven_by': 'risk_rule'},
            {'ticker': 'CRCL', 'action': 'hold_and_watch', 'shares': 0},
        ]},
        plan_triggers=[], movers=[('RKLX', 6.78)],
        leverage=[{'ticker': 'RKLX', 'underlying': 'RKLB', 'underlying_pct': 3.39, 'decimals': 2}],
        mover_news={'tickers': {'RKLX': {'status': 'no_recent_filing'}}},
        soft_changes=[], soft_events=[], full_holdings=us_holdings,
        first_slot=False, active_information='', setups={}, early='',
        radar=us_radar, add_side_reads={}, health=[], compact=True,
    )
    us_card = chat_card.render(analyzer=US, **us_parts)
    us_changes = us_card.split(chat_card.CHANGES + '\n', 1)[1].split('\n\n**计划**', 1)[0]
    assert not [l for l in us_changes.splitlines() if l.startswith('- ')]
    assert '| CRCL | WATCH | 54.9/16.4 | — |' in us_changes
    assert '| RKLX | RKLB +3.39% · 无公告 | — | — |' in us_changes
    assert '| RKLB | ⚠️RKLX 机会·突破 @61.96 | 61.44/+0.8 | 1.58 |' in us_changes
    us_ctx = {'card_marks': {'new': ['RKLX']}}
    assert post.render_for_channel(us_card, us_ctx, 'wechat').replace('**', '') == (
        post.render_for_channel(us_card, us_ctx, 'telegram').replace('**', ''))

    # Mutate structured signal level & radar levels -> table updates with zero text edits.
    us_parts_v2 = pre.card_inputs(
        signals_detail=[{'level': 'TRIM', 'ticker': 'CRCL', 'line': 'unused text'}],
        holding_policies={}, seen_signals=set(), p0_lines=[],
        plan_ctx={'plan_date': '2026-12-21', 'open': [{'ticker': 'CRCL', 'action': 'hold_and_watch', 'shares': 0}]},
        plan_triggers=[], movers=[], leverage=[], mover_news={},
        soft_changes=[], soft_events=[{'ticker': 'CRCL', 'kind': 't0_grade', 'grade': '追高低质', 'prior_grades': ['观察']}],
        full_holdings=us_holdings, first_slot=False, active_information='', setups={}, early='',
        radar={'rows': [], 'levels': {'CRCL': dict(prior_20d_high=60.0, pct_from_high=-10.0)}},
        add_side_reads={}, health=[], compact=True,
    )
    us_card_v2 = chat_card.render(analyzer=US, **us_parts_v2)
    assert '| CRCL | TRIM T+0→追高低质 | 60/10.0 | — |' in us_card_v2

    # HK slot: unseen held STOP + mover + structured soft_events -> same unified 4-col table, zero stray bullets.
    hk_holdings = [
        {'ticker': '00100', 'price': 231.2, 'pct_1d': 5.67},
        {'ticker': '02208', 'price': 6.72, 'pct_1d': 1.59},
        {'ticker': '07226', 'price': 1.93, 'pct_1d': 5.01},
    ]
    hk_radar = {
        'rows': [
            dict(label='00100', state_zh='机会·接近', holdings=['00100'],
                 close=232.0, prior_20d_high=240.0, pct_from_high=-3.33, zscore20=1.45),
            dict(label='02208', state_zh='机会·接近', holdings=['02208'],
                 close=6.72, prior_20d_high=6.83, pct_from_high=-1.61, zscore20=1.13),
        ],
    }
    hk_parts = pre.card_inputs(
        signals_detail=[
            {'level': 'STOP', 'ticker': '00100', 'line': '✋ STOP? 00100 MINIMA | 今日+5.7% 浮-49.7%'},
            {'level': 'STOP', 'ticker': '02208', 'line': '✋ STOP? 02208 金风科技 | 今日+1.6% 浮-52.3%'},
        ],
        holding_policies={}, seen_signals=set(), p0_lines=[],
        plan_ctx={'plan_date': '2026-12-21', 'open': [
            {'ticker': '00100', 'action': 'hold_and_watch', 'shares': 0},
            {'ticker': '02208', 'action': 'hold_and_watch', 'shares': 0},
        ]},
        plan_triggers=[], movers=[('00100', 5.67), ('07226', 5.01)],
        leverage=[{'ticker': '07226', 'underlying': 'HSTECH', 'underlying_pct': 2.33, 'decimals': 2}],
        mover_news={'tickers': {'00100': {'status': 'no_recent_disclosure'}}},
        soft_changes=[],
        soft_events=[
            {'ticker': '00100', 'kind': 't0_quality', 'grade': '偏高位（追高风险）'},
            {'ticker': '02208', 'kind': 'soft_move', 'pct_1d': 1.59, 'band': '1.5-2.5', 'prior_bands': []},
            {'ticker': '02208', 'kind': 't0_grade', 'grade': '追高低质', 'prior_grades': ['观察']},
        ],
        full_holdings=hk_holdings, first_slot=False, active_information='', setups={}, early='',
        radar=hk_radar, add_side_reads={}, health=[], compact=True,
    )
    hk_card = chat_card.render(analyzer=HK, **hk_parts)
    hk_changes = hk_card.split(chat_card.CHANGES + '\n', 1)[1].split('\n\n**计划**', 1)[0]
    assert not [l for l in hk_changes.splitlines() if l.startswith('- ')]
    assert '| 00100 | ⚠️ STOP·计划持有 T+0 首观偏高位追高险 无公告 @232 | 240/3.3 | 1.45 |' in hk_changes
    assert '| 02208 | ⚠️ STOP·计划持有 首入区间 T+0→追高低质 | 6.83/1.6 | 1.13 |' in hk_changes
    assert '| 07226 | 恒科 +2.33% | — | — |' in hk_changes
    hk_ctx = {'card_marks': {'new': ['00100', '07226']}}
    assert post.render_for_channel(hk_card, hk_ctx, 'wechat').replace('**', '') == (
        post.render_for_channel(hk_card, hk_ctx, 'telegram').replace('**', ''))


def test_structured_intraday_empty_holdings_and_malformed_legs_and_soft_events():
    from clawock.harness import intraday_preflight as pre

    # Empty structured holdings=[] must NOT fall back to parsing Markdown book table.
    book = ['| 代码 | 现价 | 今日 |', '|---|---|---|', '| AAA | 12.00 | +5.0% |']
    groups = {'AAA': ['+5.0%', [], '']}
    lines = chat_card.observation_table(book, groups, {'rows': []}, set(), 3, holdings=[])
    assert '| AAA | 今日+5.0% | — | — |' in lines

    # Malformed leverage leg values never crash or emit bogus NaN/bool percentages.
    for bad_leg in (
        {'ticker': 'AAA', 'underlying': 'HSTECH', 'underlying_pct': 'bad'},
        {'ticker': 'AAA', 'underlying': 'HSTECH', 'underlying_pct': True, 'gap_pp': float('inf')},
        {'ticker': 'AAA', 'underlying': 'HSTECH', 'underlying_pct': float('nan'), 'gap_pp': float('nan')},
        {'ticker': 'AAA', 'underlying': '', 'underlying_pct': None},
    ):
        g, extra = chat_card.change_groups([('AAA', 4.0)], [bad_leg], {}, soft_events=[])
        assert extra == [] and 'nan' not in g['AAA'][2].lower() and 'inf' not in g['AAA'][2].lower()

    # soft_candidate_events produces structured dicts consumed directly without regex.
    prev = {'soft_candidates_seen': [{'ticker': '02208', 'kind': 'soft_move', 'band': '1.5-2.5'}]}
    curr = {'soft_candidates_seen': [
        {'ticker': '02208', 'kind': 'soft_move', 'band': '1.5-2.5'},
        {'ticker': '02208', 'kind': 'soft_move', 'band': '2.5-3'},
        {'ticker': '00100', 'kind': 't0_quality'},
    ]}
    live = [
        {'ticker': '02208', 'kind': 'soft_move', 'band': '2.5-3', 'pct_1d': 2.7},
        {'ticker': '00100', 'kind': 't0_quality', 'grade': '偏高位（追高风险）'},
    ]
    events = pre.soft_candidate_events(curr, prev, live)
    assert events == [
        {'ticker': '02208', 'kind': 'soft_move', 'pct_1d': 2.7, 'band': '2.5-3', 'prior_bands': ['1.5-2.5']},
        {'ticker': '00100', 'kind': 't0_quality', 'grade': '偏高位（追高风险）'},
    ]


def test_intraday_postflight_suppresses_plan_risk_echoes_and_keeps_us_hk_parity(tmp_path):
    from clawock import prose_claims
    from clawock.decision.plans import plan_holds
    from clawock.harness import intraday_postflight as post, intraday_preflight as pre

    us_card = chat_card.render(
        analyzer=US,
        compact=True,
        action=['- **RKLX** 清仓 30股 · 开盘单 · 风控纪律'],
        changes=[],
        observations=(
            {'RKLX': ['+5.1%', [], 'RKLB +2.54% · 无公告']},
            {'rows': []},
            set(),
            6,
            [{'ticker': 'RKLX', 'price': 10.38, 'pct_1d': 5.06}],
        ),
        plan_note='- 计划：CRCL 持有（不下单）',
    )
    us_ctx = {
        'prose_claims_version': prose_claims.VERSION,
        'context_id': 'us-echo-test',
        'market': 'us',
        'date': '2026-12-21',
        'should_alert': True,
        'anomalies': [{'ticker': 'RKLX', 'move_pct': 5.06}],
        'signals_detail': [],
        'full_holdings': [
            {'ticker': 'CRCL', 'price': 46.38, 'pct_1d': 1.76, 'quote_fresh': True},
            {'ticker': 'RKLX', 'price': 10.38, 'pct_1d': 5.06, 'quote_fresh': True},
        ],
        'mover_news': {'tickers': {'RKLX': {'status': 'no_recent_filing'}}},
        'plan_context': {
            'plan_date': '2026-12-21',
            'open': [
                dict(decision_id='dec-1', ticker='RKLX', action='cut', shares=30,
                     condition='open', execution_status='unknown', driven_by='risk_rule'),
                dict(decision_id='dec-2', ticker='CRCL', action='hold_and_watch', shares=0,
                     condition='manual', execution_status='unknown', driven_by='technical'),
            ],
        },
        'risk_debts': [
            dict(breach_id='risk-hs', ticker='RKLX', targets=['RKLX'], type='hard_stop', days_open=159),
            dict(breach_id='risk-dl', ticker='RKLX', targets=['RKLX'], type='regime_delever', days_open=54),
        ],
        'trigger_prices': {'RKLX': [{'price': '10.38', 'current': True}]},
        'card_marks': {'new': ['RKLX']},
        'raw_wechat_block': us_card,
    }
    facts = prose_claims.report_facts(us_ctx)
    actions = prose_claims.action_catalog(us_ctx, plan_holds(us_ctx['plan_context']))
    prose = '\n'.join([
        '▎我的看法',
        facts['full_holdings.1.snapshot']['token'],
        '后者的异动更像杠杆放大，基础标的走强，但窗口内没有新一手公告，不能把上涨硬归因于催化；相关状态按下列登记项处理。',
        '[[/ctx/mover_news/tickers/RKLX/status|status]]',
        actions['plan_context.open.0.reduce']['token'],
        actions['plan_context.open.0.stop']['token'],
        actions['plan_context.open.1.hold']['token'],
        actions['risk_debts.0.targets.0.breach']['token'],
        actions['risk_debts.1.targets.0.breach']['token'],
        '下一触发：[[/ctx/trigger_prices/RKLX/0|above]]',
    ])

    text, model_text, issues, _ = post.prepare_prose(us_ctx, prose, tmp_path)
    assert issues == []
    # Validation still saw the resolved claims in model_text, while delivered card suppresses them.
    assert 'RKLX 硬止损已触发，尚未结案' in model_text
    assert 'RKLX 计划减仓30股，条件为开盘，执行状态未回填' not in text
    assert 'RKLX 硬止损已触发，计划减仓30股，条件为开盘，执行状态未回填' not in text
    assert 'CRCL 今日计划持有观察' not in text
    assert 'RKLX 硬止损已触发，尚未结案' not in text
    assert 'RKLX 降杠杆已触发，尚未结案' not in text
    assert '> RKLX 报价 10.38，当日涨跌 5.06%' in text
    assert '> 本窗口未查到近期公告' in text
    assert '> - ' not in text
    assert post.render_for_channel(text, us_ctx, 'wechat').replace('**', '') == (
        post.render_for_channel(text, us_ctx, 'telegram').replace('**', ''))

    # First-slot bullet + unified radar caption must be separated by a blank line.
    first_slot_card = chat_card.render(
        analyzer=HK,
        **pre.card_inputs(
            signals_detail=[], holding_policies={}, seen_signals=set(), p0_lines=[],
            plan_ctx={'plan_date': '2026-12-21', 'open': []}, plan_triggers=[],
            movers=[], leverage=[], mover_news={}, soft_changes=[], soft_events=[],
            full_holdings=[{'ticker': '00100', 'price': 229.6, 'pct_1d': 4.94}],
            first_slot=True, active_information='', setups={}, early='',
            radar={'rows': [
                dict(label='00100', state_zh='机会·接近', close=229.6, prior_20d_high=240, pct_from_high=-4.3, zscore20=1.4),
                dict(label='02208', state_zh='机会·接近', close=6.66, prior_20d_high=6.83, pct_from_high=-2.5, zscore20=0.8),
            ]},
            add_side_reads={}, health=[], compact=True,
        ),
    )
    assert '- 本交易日首档\n\n雷达均为机会·接近，同价见持仓\n\n| 代码 |' in first_slot_card


def test_missing_plan_recaps_observations_on_compact_data_only_report():
    review = dict(plan_status='unavailable', intraday_status='ok',
                  observed_signals=[dict(ticker='AAA', level='STOP')])
    card = chat_card.render_report('快报', HK, '', session_review=review)
    assert '仅提供数据' in card.splitlines()[1]
    assert '盘中已报信号：**AAA**' in card and '不代表当前仍触发或已成交' in card
    assert '盘中已报信号' not in chat_card.render_report(
        '快报', HK, '', session_review=dict(review, intraday_status='unavailable'))
