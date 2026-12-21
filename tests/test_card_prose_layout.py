from clawock.harness import chat_card as card


def test_only_exact_holding_matches_collapse():
    table = ['| 代码 | 现价 | 今日 |', '| --- | --- | --- |', '| ABC | 12.00 | +1.00% |']
    body = card._report_points(
        '**技术面**\nABC 报价 12，当日涨跌 1%\nABC 报价 12，当日涨跌 1.01%\n'
        'XYZ 报价 12，当日涨跌 1%\n仍须复核。', table)
    assert body.count('| ABC |') == 1
    assert '| ABC | 12 | 1.01% |' in body
    assert '| XYZ | 12 | 1% |\n\n仍须复核。' in body


def test_card_preserves_scope_status_and_review():
    body = card._report_points(
        '**情绪面**\n异动标的 ABC\n《标题》（来源，时刻未知）\n'
        '**操作建议**\nABC 硬止损已触发，计划减仓100股，条件为开盘，执行状态未回填\n'
        'XYZ 今日计划持有观察\n**风险提示**\nABC 硬止损 · 已挂账 10 天，2027-01-18 复查，累计 3 次\n'
        'ABC 硬止损已触发，尚未结案', [])
    for field in ('- 《标题》（来源，时刻未知）', '| ABC | 计划 | 减仓100股 |', '| ABC | 条件 | 开盘 |',
                  '| ABC | 执行状态 | 未回填 |', '| XYZ | 今日计划 | 持有观察 |', '硬止损已触发',
                  '已挂账 10 天', '2027-01-18 复查', '累计 3 次', '已触发，尚未结案'):
        assert field in body


def test_points_preserve_words_and_existing_markdown():
    sentence = '没有独立的公告确认，尚不能将相关板块的表现解释为个股资金流入。'
    assert card.prose_points(sentence * 2) == f'- {sentence}\n- {sentence}'
    assert card.prose_points('| ' + sentence * 2 + ' |') == '| ' + sentence * 2 + ' |'
