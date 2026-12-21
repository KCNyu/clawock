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
    semi = '本场异动表现为明显向上跳空，且相对同业取得较强表现；不过这属于开盘时段的异动定价，不能外推为全天趋势。'
    assert card.prose_points(semi) == f'- {semi}'


def test_distinguish_overlapping_followups():
    body = card._report_points(
        '**操作建议**\nABC 硬止损已触发，计划减仓100股，条件为开盘，执行状态未回填\n'
        '**风险提示**\nABC 回撤已触发，尚未结案\nABC 硬止损 · 已挂账 10 天，明日 复查，累计 3 次\n'
        'ABC 硬止损已触发，尚未结案', [])
    assert '回撤已触发，尚未结案；硬止损 · 已挂账 10 天 · 明日 复查 · 累计 3 次 · 尚未结案' in body


def test_merge_captures_reduce_watch_and_dedups_subsumed_plan():
    body = card._report_points(
        '**操作建议**\n'
        'SPCH 按策略不提供减仓建议\n'
        'RKLX 计划减仓30股，条件为开盘，执行状态未回填\n'
        'RKLX 硬止损已触发，计划减仓30股，条件为开盘，执行状态未回填\n'
        'SPCH 今日计划持有观察\n'
        'CRCL 今日计划持有观察\n'
        'SPCX 今日保留现金，观察不下单\n\n'
        '计划对账显示，已有减仓与止损安排尚未获得成交状态回填，当前不能将计划视为已经执行。开盘异动不改变原条件单逻辑。\n\n'
        '禁减仓安排保持原策略声明，不新增主动调整。平稳仓位以维持观察或既有状态为主，避免因板块分化临时改纪律。\n\n'
        '**风险提示**\n'
        'RKLX 硬止损 · 已挂账 159 天，2027-01-18 复查，累计 1 次\n'
        'RKLX 降杠杆 · 已挂账 54 天，2027-01-18 复查，累计 6 次\n'
        'RKLX 硬止损已触发，尚未结案\n'
        'RKLX 降杠杆已触发，尚未结案\n\n'
        '两条未结风险均已逾期并要求动作，不能因本场上涨而忽略。复查应按各自安排逐项完成；在到期复查前暂缓重提。', [])
    assert '| SPCH | 按策略不提供减仓建议；今日计划持有观察 | — |' in body
    assert '| RKLX | 硬止损已触发 · 减仓30股 · 条件为开盘 · 执行状态未回填 |' in body
    assert '| CRCL | 今日计划持有观察 | — |' in body
    assert '| SPCX | 今日保留现金，观察不下单 | — |' in body
    # No leaked raw plan rows below the merged table.
    after_table = body.split('| SPCX | 今日保留现金，观察不下单 | — |', 1)[1]
    assert 'RKLX 计划减仓30股' not in after_table
    assert 'CRCL 今日计划持有观察' not in after_table
    assert '计划减仓30股' not in body  # subsumed by 硬止损已触发 · 减仓30股
    # Consecutive prose bullets stay in one tight list without blank-line gaps.
    assert ('- 开盘异动不改变原条件单逻辑。\n'
            '- 禁减仓安排保持原策略声明，不新增主动调整。') in body
    assert '- 复查应按各自安排逐项完成；在到期复查前暂缓重提。' in body


def test_standalone_action_section_formats_reduce_and_watch():
    body = card._report_points(
        '**操作建议**\n'
        'RKLX 计划减仓30股，条件为开盘，执行状态未回填\n'
        'SPCX 今日保留现金，观察不下单', [])
    assert '| RKLX | 计划 | 减仓30股 |' in body
    assert '| RKLX | 条件 | 开盘 |' in body
    assert '| SPCX | 今日计划 | 保留现金，观察不下单 |' in body


def test_render_report_dedups_risk_review_from_merged_table():
    block = (
        '🇺🇸 美股盯盘 | 12/21 09:33 ET\n\n'
        '📊 市值 $3,594 | 浮盈 $-1,148 (-24.2%) | 今日 +$112 | ✅ 已实现 +$2,398\n\n'
        '| 代码 | 股 | 成本 | 现价 | 今日 | 浮% | 浮$ |\n'
        '|:---|---:|---:|---:|---:|---:|---:|\n'
        '| RKLX | 30 | 22.02 | 11.19 | +13.26% | -49.2% | -325 |\n'
    )
    prose = (
        '▎操作建议\n'
        'RKLX 计划减仓30股，条件为开盘，执行状态未回填\n'
        'RKLX 硬止损已触发，计划减仓30股，条件为开盘，执行状态未回填\n'
        '▎风险提示\n'
        'RKLX 硬止损 · 已挂账 159 天，2027-01-18 复查，累计 1 次\n'
        'RKLX 降杠杆 · 已挂账 54 天，2027-01-18 复查，累计 6 次\n'
        'RKLX 硬止损已触发，尚未结案\n'
        'RKLX 降杠杆已触发，尚未结案\n'
    )
    notices = [
        dict(ticker='RKLX', type='hard_stop', severity='critical', reason='暂缓重提，到期复查',
             days_open=159, decision_overdue=True, review_at='2027-01-18'),
        dict(ticker='RKLX', type='regime_delever', severity='high', reason='暂缓重提，到期复查',
             days_open=54, decision_overdue=True, review_at='2027-01-18'),
    ]
    with_notices = card.render_report(
        '🌅 美股开盘快报｜12/21 09:30 ET', block, prose,
        risk_followups={'status': 'ok', 'notices': notices})
    assert '**风险待复查**' in with_notices
    assert '159 天未结' in with_notices and '54 天未结' in with_notices
    assert '已挂账 159 天' not in with_notices and '已挂账 54 天' not in with_notices
    assert ('| RKLX | 硬止损已触发 · 减仓30股 · 条件为开盘 · 执行状态未回填 | '
            '硬止损（未结 · 累计 1 次）；降杠杆（未结 · 累计 6 次） · 详见上方风险待复查 |') in with_notices

    # Without top notices (e.g. close slot), full risk details stay in the merged table.
    without_notices = card.render_report(
        '🌙 美股收盘日报｜12/21', block, prose,
        risk_followups={'status': 'ok', 'notices': []})
    assert '**风险待复查**' not in without_notices
    assert '硬止损 · 已挂账 159 天 · 2027-01-18 复查 · 累计 1 次 · 尚未结案' in without_notices
    assert '降杠杆 · 已挂账 54 天 · 2027-01-18 复查 · 累计 6 次 · 尚未结案' in without_notices


def test_clean_headline_avoids_midword_truncation_and_omitted():
    full = 'Circle Internet Group (CRCL) Could Be 48% Undervalued'
    assert card.clean_headline(full) == full
    assert card.clean_headline('ARK Trimmed ‘Lower-Conviction’ Crypto Stocks ') == (
        'ARK Trimmed ‘Lower-Conviction’ Crypto Stocks')
    long_title = (
        "Nvidia's $952 billion day leads the year that shook Wall Street "
        'and changed semiconductor investing forever'
    )
    trimmed = card.clean_headline(long_title, max_len=80)
    assert trimmed.endswith('…') and len(trimmed) <= 81
    assert '[omitted]' not in trimmed
    assert not trimmed.endswith('semicondu…') and trimmed.endswith('changed…')


def test_bare_judgment_heading_falls_back_to_missing_view():
    rendered = card.render_report('快报', '🇺🇸 美股盯盘 | 12/21 09:33 ET', '▎我的看法\n')
    assert card.MISSING_VIEW in rendered
