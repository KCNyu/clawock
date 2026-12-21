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
    for field in ('- 《标题》（来源，时刻未知）', '| ABC | 硬止损已触发 · 减仓100股 · 条件为开盘 · 执行状态未回填 |',
                  '| XYZ | 今日计划持有观察 | — |',
                  '已挂账 10 天', '2027-01-18 复查', '累计 3 次', '尚未结案'):
        assert field in body
    assert body.count('硬止损') == body.count('| ABC |') == 1


def test_merge_keeps_commentary_and_distinct_risks():
    body = card._report_points(
        '**操作建议**\nABC 按策略不提供减仓建议\n\n计划说明\n\n**风险提示**\n'
        'ABC 回撤已触发，尚未结案\nABC 硬止损已触发，尚未结案\nXYZ 回撤已触发，尚未结案\n风险说明', [])
    assert '| ABC | 按策略不提供减仓建议 | 回撤已触发，尚未结案；硬止损已触发，尚未结案 |' in body
    assert '| XYZ | — | 回撤已触发，尚未结案 |' in body
    assert body.endswith('计划说明\n\n风险说明')


def test_unstructured_sections_are_unchanged():
    text = '**操作建议**\n- **ABC** 持有\n**风险提示**\n暂无记录'
    assert card._report_points(text, []) == text


def test_points_preserve_words_and_existing_markdown():
    sentence = '没有独立的公告确认，尚不能将相关板块的表现解释为个股资金流入。'
    assert card.prose_points(sentence * 2) == f'- {sentence}\n- {sentence}'
    assert card.prose_points('| ' + sentence * 2 + ' |') == '| ' + sentence * 2 + ' |'


def test_distinguish_overlapping_followups():
    body = card._report_points(
        '**操作建议**\nABC 硬止损已触发，计划减仓100股，条件为开盘，执行状态未回填\n'
        '**风险提示**\nABC 回撤已触发，尚未结案\nABC 硬止损 · 已挂账 10 天，明日 复查，累计 3 次\n'
        'ABC 硬止损已触发，尚未结案', [])
    assert '回撤已触发，尚未结案；硬止损 · 已挂账 10 天 · 明日 复查 · 累计 3 次；硬止损尚未结案' in body
