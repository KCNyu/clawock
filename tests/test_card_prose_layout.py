import pytest

from clawock.harness import archive_card

from clawock.harness import chat_card as card


def test_only_exact_holding_matches_collapse():
    table = ['| 代码 | 现价 | 今日 |', '| --- | --- | --- |', '| ABC | 12.00 | +1.00% |']
    quote_claims = {
        'quotes': {
            'ABC 报价 12，当日涨跌 1%': {'ticker': 'ABC', 'price': '12', 'change_pct': '1'},
            'ABC 报价 12，当日涨跌 1.01%': {'ticker': 'ABC', 'price': '12', 'change_pct': '1.01'},
            'XYZ 报价 12，当日涨跌 1%': {'ticker': 'XYZ', 'price': '12', 'change_pct': '1'},
        },
    }
    body = card._report_points(
        '**技术面**\nABC 报价 12，当日涨跌 1%\nABC 报价 12，当日涨跌 1.01%\n'
        'XYZ 报价 12，当日涨跌 1%\n仍须复核。', table,
        holdings={'ABC': dict(current_price=12, today_change_pct=1)},
        suppressed_claim_lines=quote_claims,
    )
    assert body.count('| ABC |') == 1
    assert '| ABC | 12 | 1.01% |' in body
    assert '| XYZ | 12 | 1% |\n\n仍须复核。' in body


def test_card_preserves_scope_status_and_review():
    body = archive_card.replay_sections(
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
    body = archive_card.replay_sections(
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
    body = archive_card.replay_sections(
        '**操作建议**\nABC 硬止损已触发，计划减仓100股，条件为开盘，执行状态未回填\n'
        '**风险提示**\nABC 回撤已触发，尚未结案\nABC 硬止损 · 已挂账 10 天，明日 复查，累计 3 次\n'
        'ABC 硬止损已触发，尚未结案', [])
    assert '回撤已触发，尚未结案；硬止损 · 已挂账 10 天 · 明日 复查 · 累计 3 次 · 尚未结案' in body


def test_merge_captures_reduce_watch_and_dedups_subsumed_plan():
    body = archive_card.replay_sections(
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
    body = archive_card.replay_sections(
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
    with_notices = archive_card.replay_report(
        '🌅 美股开盘快报｜12/21 09:30 ET', block, prose,
        risk_followups={'status': 'ok', 'notices': notices})
    assert '**风险待复查**' in with_notices
    assert '159 天未结' in with_notices and '54 天未结' in with_notices
    assert '已挂账 159 天' not in with_notices and '已挂账 54 天' not in with_notices
    assert ('| RKLX | 硬止损已触发 · 减仓30股 · 条件为开盘 · 执行状态未回填 | '
            '硬止损（未结 · 累计 1 次）；降杠杆（未结 · 累计 6 次） · 详见上方风险待复查 |') in with_notices

    # Without top notices (e.g. close slot), full risk details stay in the merged table.
    without_notices = archive_card.replay_report(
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


_SAMPLE_BLOCK = (
    '🇺🇸 美股盯盘 | 12/21 09:33 ET\n\n'
    '📊 市值 $3,594 | 浮盈 $-1,148 (-24.2%) | 今日 +$112 | ✅ 已实现 +$2,398\n\n'
    '| 代码 | 股 | 成本 | 现价 | 今日 | 浮% | 浮$ |\n'
    '|:---|---:|---:|---:|---:|---:|---:|\n'
    '| RKLX | 30 | 22.02 | 11.19 | +13.26% | -49.2% | -325 |\n'
)


def test_structured_fields_drive_output_without_prose_changes():
    # Pure narrative prose with zero claim strings — table must come 100% from structured fields.
    prose = (
        '▎操作建议\n计划按既定纪律跟踪。\n'
        '▎风险提示\n未结风险按复查安排逐项核对。\n'
    )
    plan_v1 = {
        'plan_date': '2026-12-21',
        'open': [
            dict(ticker='RKLX', action='cut', shares=30, condition='open',
                 execution_status='unknown', driven_by='risk_rule', plan_date='2026-12-21'),
            dict(ticker='CRCL', action='trim_on_rebound', shares=10, condition='price_above',
                 condition_price=95.5, execution_status='unknown', driven_by='technical'),
            dict(ticker='SPCH', action='hold_and_watch', shares=0, condition='manual',
                 execution_status='unknown'),
            dict(ticker='SPCX', action='watch', shares=0, condition='manual',
                 execution_status='unknown'),
            dict(ticker='RKLB', action='add_only_on_trigger', shares=4.0, condition='open',
                 execution_status='unknown', driven_by='risk_rule'),
        ],
    }
    policies = {'SPCH': {'forbid_reduce_advice': True, 'strategy': 'infinite_ammo_dca'}}
    followups_v1 = {
        'status': 'ok',
        'as_of': '2026-12-21T14:33:03+00:00',
        'rows': [
            dict(breach_id='risk-hs', ticker='RKLX', leg='US', type='hard_stop',
                 state='scheduled', reason='暂缓重提，到期复查', review_at='2027-01-18',
                 days_open=159, decision_overdue=True, acknowledged=False,
                 severity='critical', recurrence_count=1),
            dict(breach_id='risk-dl', ticker='RKLX', leg='US', type='regime_delever',
                 state='scheduled', reason='暂缓重提，到期复查', review_at='2027-01-18',
                 days_open=54, decision_overdue=True, acknowledged=False,
                 severity='high', recurrence_count=6),
        ],
        'notices': [],
    }
    debts_v1 = [
        dict(breach_id='risk-hs', ticker='RKLX', targets=['RKLX'], type='hard_stop', days_open=159, decision_overdue=True),
        dict(breach_id='risk-dl', ticker='RKLX', targets=['RKLX'], type='regime_delever', days_open=54),
    ]

    out_v1 = card.render_report(
        '🌅 美股开盘快报｜2026-12-21 09:30 ET', _SAMPLE_BLOCK, prose,
        plan_context=plan_v1, holding_policies=policies,
        risk_followups=followups_v1, risk_debts=debts_v1,
    )
    assert '| RKLX | 硬止损已触发 · 减仓30股 · 条件为开盘 · 执行状态未回填 | ' in out_v1
    assert '硬止损 · 已挂账 159 天 · 2027-01-18 复查 · 累计 1 次 · 暂缓重提，到期复查 · 处置已逾期 · 尚未结案' in out_v1
    assert '降杠杆 · 已挂账 54 天 · 2027-01-18 复查 · 累计 6 次 · 暂缓重提，到期复查 · 处置已逾期 · 尚未结案' in out_v1
    assert '| CRCL | 计划减仓10股 · 条件为价格≥95.5 · 执行状态未回填 | — |' in out_v1
    assert '| SPCH | 按策略不提供减仓建议 | — |' in out_v1
    assert '保留现金，观察（不下单） · SPCX' in out_v1
    assert '| RKLB | 触发加仓4股 · 条件为开盘 · 执行状态未回填 | — |' in out_v1
    assert '计划按既定纪律跟踪。' in out_v1
    assert '未结风险按复查安排逐项核对。' in out_v1

    # Mutate ONLY structured objects — same prose text unchanged.
    plan_v2 = {
        'plan_date': '2026-12-21',
        'open': [
            dict(ticker='RKLX', action='cut', shares=50, condition='price_below',
                 condition_price=10.5, execution_status='followed', driven_by='risk_rule',
                 plan_date='2026-12-18'),
            dict(ticker='CRCL', action='reduce', shares=15, condition='event',
                 execution_status='not_followed', driven_by='technical'),
            dict(ticker='SPCX', action='t_only', shares=2, condition='manual',
                 execution_status='pending'),
        ],
    }
    followups_v2 = {
        'status': 'ok',
        'as_of': '2026-12-21T14:33:03+00:00',
        'rows': [
            dict(breach_id='risk-hs', ticker='RKLX', leg='US', type='hard_stop',
                 state='watch', reason='限时豁免，到期复查', review_at='2027-02-01',
                 days_open=200, decision_overdue=False, acknowledged=True,
                 severity='critical', recurrence_count=4),
            dict(breach_id='risk-dl', ticker='RKLX', leg='US', type='regime_delever',
                 state='closed', reason='已解除', review_at='2027-02-05',
                 days_open=60, decision_overdue=False, acknowledged=False,
                 severity='high', recurrence_count=7),
        ],
        'notices': [],
    }
    out_v2 = card.render_report(
        '🌅 美股开盘快报｜2026-12-21 09:30 ET', _SAMPLE_BLOCK, prose,
        plan_context=plan_v2, holding_policies={},
        risk_followups=followups_v2, risk_debts=[],
        strategy_conflicts=[{'ticker': 'CRCL', 'issue': 'open reduce plan conflicts with current intraday strategy'}],
    )
    assert '| RKLX | 硬止损已触发 · 减仓50股 · 条件为价格≤10.5 · 执行状态已执行 · 2026-12-18 挂起 | ' in out_v2
    assert '硬止损 · 已挂账 200 天 · 2027-02-01 复查 · 累计 4 次 · 限时豁免，到期复查 · 观察未结' in out_v2
    assert '降杠杆 · 已挂账 60 天 · 2027-02-05 复查 · 累计 7 次 · 已解除 · 已结案' in out_v2
    assert '| CRCL | 计划减仓15股 · 条件为事件触发 · 执行状态已记未执行；旧减仓计划与现行持仓策略冲突，待复核 | — |' in out_v2
    assert '| SPCX | 做T2股 · 条件为手动确认 · 执行状态待执行 | — |' in out_v2


def test_structured_top_risk_notice_dedup_partial_and_full():
    prose = '▎操作建议\n按计划执行。\n▎风险提示\n按复查日核对。\n'
    plan = {
        'plan_date': '2026-12-21',
        'open': [
            dict(ticker='RKLX', action='cut', shares=30, condition='open',
                 execution_status='unknown', driven_by='risk_rule'),
        ],
    }
    hs_row = dict(breach_id='risk-hs', ticker='RKLX', leg='US', type='hard_stop',
                  state='scheduled', reason='暂缓重提，到期复查', review_at='2027-01-18',
                  days_open=159, decision_overdue=True, acknowledged=False,
                  severity='critical', recurrence_count=1)
    dl_row = dict(breach_id='risk-dl', ticker='RKLX', leg='US', type='regime_delever',
                  state='scheduled', reason='暂缓重提，到期复查', review_at='2027-01-18',
                  days_open=54, decision_overdue=True, acknowledged=False,
                  severity='high', recurrence_count=6)
    debts = [
        dict(breach_id='risk-hs', ticker='RKLX', targets=['RKLX'], type='hard_stop', days_open=159, decision_overdue=True),
        dict(breach_id='risk-dl', ticker='RKLX', targets=['RKLX'], type='regime_delever', days_open=54),
    ]

    # Both notices shown at top -> both compact in merged table (deduped by breach_id).
    both = card.render_report(
        '🌅 美股开盘快报｜2026-12-21 09:30 ET', _SAMPLE_BLOCK, prose,
        plan_context=plan,
        risk_followups={'status': 'ok', 'rows': [hs_row, dl_row], 'notices': [hs_row, dl_row]},
        risk_debts=debts,
    )
    assert '已挂账 159 天' not in both and '已挂账 54 天' not in both
    assert ('| RKLX | 硬止损已触发 · 减仓30股 · 条件为开盘 · 执行状态未回填 | '
            '硬止损（未结 · 累计 1 次）；降杠杆（未结 · 累计 6 次） · 详见上方风险待复查 |') in both

    # Only hard_stop shown at top -> hard_stop compacts, regime_delever keeps full details.
    partial = card.render_report(
        '🌅 美股开盘快报｜2026-12-21 09:30 ET', _SAMPLE_BLOCK, prose,
        plan_context=plan,
        risk_followups={'status': 'ok', 'rows': [hs_row, dl_row], 'notices': [hs_row]},
        risk_debts=debts,
    )
    assert '已挂账 159 天' not in partial
    assert '硬止损（未结 · 累计 1 次）；降杠杆 · 已挂账 54 天 · 2027-01-18 复查 · 累计 6 次 · 暂缓重提，到期复查 · 处置已逾期 · 尚未结案 · 详见上方风险待复查' in partial


def test_structured_suppresses_claim_echoes_and_isolated_fallback_boundaries():
    # Expanded claim echoes in prose are suppressed cleanly without regex parsing.
    prose = (
        '▎操作建议\n'
        'RKLX 计划减仓30股，条件为开盘，执行状态未回填\n'
        'RKLX 硬止损已触发，计划减仓30股，条件为开盘，执行状态未回填\n'
        'SPCH 按策略不提供减仓建议\n'
        'SPCH 今日计划持有观察\n\n'
        '保留操作说明。\n\n'
        '▎风险提示\n'
        'RKLX 硬止损 · 已挂账 159 天，2027-01-18 复查，累计 1 次\n'
        'RKLX 硬止损已触发，尚未结案\n\n'
        '保留风险说明。\n'
    )
    plan = {
        'plan_date': '2026-12-21',
        'open': [
            dict(ticker='RKLX', action='cut', shares=30, condition='open',
                 execution_status='unknown', driven_by='risk_rule'),
            dict(ticker='SPCH', action='hold_and_watch', shares=0, condition='manual',
                 execution_status='unknown'),
        ],
    }
    policies = {'SPCH': {'forbid_reduce_advice': True}}
    followups = {
        'status': 'ok',
        'rows': [dict(breach_id='risk-1', ticker='RKLX', type='hard_stop', state='scheduled',
                      reason='暂缓重提，到期复查', review_at='2027-01-18', days_open=159,
                      decision_overdue=True, acknowledged=False, recurrence_count=1)],
        'notices': [],
    }
    debts = [dict(breach_id='risk-1', ticker='RKLX', targets=['RKLX'], type='hard_stop', days_open=159, decision_overdue=True)]

    structured = card.render_report(
        '快报', _SAMPLE_BLOCK, prose,
        plan_context=plan, holding_policies=policies,
        risk_followups=followups, risk_debts=debts,
    )
    after_table = structured.split('保留操作说明。', 1)[0]
    assert 'RKLX 计划减仓30股，条件为开盘，执行状态未回填' not in structured
    assert 'RKLX 硬止损 · 已挂账 159 天，2027-01-18 复查，累计 1 次' not in structured
    assert '| RKLX | 硬止损已触发 · 减仓30股 · 条件为开盘 · 执行状态未回填 |' in after_table
    assert '保留操作说明。' in structured and '保留风险说明。' in structured

    # Valid empty structured inputs do NOT trigger legacy text-parsing fallback.
    empty_structured = card.render_report(
        '快报', _SAMPLE_BLOCK, prose,
        plan_context={'open': []}, holding_policies={},
        risk_followups={'status': 'ok', 'rows': [], 'notices': []}, risk_debts=[],
    )
    assert '**操作建议与风险提示**' not in empty_structured
    assert '| RKLX |' not in empty_structured.split('**我的看法**', 1)[1]

    degraded = card.render_report(
        '快报', _SAMPLE_BLOCK, prose,
        plan_context={'error': 'ledger unavailable'},
        holding_policies=policies,
        risk_followups={'status': 'unavailable'},
        risk_debts=None,
    )
    assert '**操作建议与风险提示**' not in degraded
    degraded = archive_card.replay_sections(card.prose_markdown(prose))
    assert '| RKLX | 硬止损已触发 · 减仓30股 · 条件为开盘 · 执行状态未回填 |' in degraded


def test_structured_trailing_heading_blank_line_non_adjacent_and_period_echoes():
    # Trailing section after merged table must be separated by a blank line.
    prose_with_tail = (
        '▎操作建议\n'
        'RKLX 硬止损已触发，计划减仓30股，条件为开盘，执行状态未回填。\n'
        '▎风险提示\n'
        'RKLX 硬止损 · 已挂账 159 天，2027-01-18 复查，累计 1 次。\n'
        '▎后记\n'
        '补充说明。\n'
    )
    plan = {'open': [dict(ticker='RKLX', action='cut', shares=30, condition='open',
                          execution_status='unknown', driven_by='risk_rule')]}
    followups = {'status': 'ok', 'rows': [
        dict(breach_id='r1', ticker='RKLX', type='hard_stop', state='scheduled',
             reason='暂缓重提，到期复查', review_at='2027-01-18', days_open=159, recurrence_count=1),
    ], 'notices': []}
    rendered = card._report_points(
        card.prose_markdown(prose_with_tail), [],
        plan_context=plan, risk_followups=followups,
    )
    assert '计划减仓30股，条件为开盘，执行状态未回填' not in rendered
    assert '已挂账 159 天，2027-01-18 复查' not in rendered
    assert '\n\n**后记**\n补充说明。' in rendered

    # Non-adjacent **操作建议** and **风险提示** render independently with clean blank lines.
    non_adj = (
        '**操作建议**\n说明一。\n\n'
        '**中段**\n过渡。\n\n'
        '**风险提示**\n说明二。\n\n'
        '**尾注**\n结束。'
    )
    rendered_na = card._report_points(non_adj, [], plan_context=plan, risk_followups=followups)
    assert '| 标的 | 计划与执行 |' in rendered_na
    assert '| 标的 | 风险记录 |' in rendered_na
    assert '\n\n**中段**' in rendered_na and '\n\n**尾注**' in rendered_na


def test_structured_handles_empty_and_malformed_shapes_safely():
    prose = '▎操作建议\n正常观察。\n▎风险提示\n暂无新增。\n'
    for bad_plan, bad_pol, bad_rf, bad_debts, bad_conf in (
        ('not-a-dict', ['bad'], 'not-a-dict', {'bad': 1}, 'bad'),
        ({'open': 'not-a-list'}, None, {'status': 'ok', 'rows': 'bad', 'notices': 123}, None, None),
        (
            {'open': [None, 123, {}, {'ticker': ''},
                      {'ticker': 'RKLX', 'action': 'cut', 'shares': True, 'condition': 'open'},
                      {'ticker': 'RKLX', 'action': 'cut', 'shares': float('nan'), 'condition': 'price_above', 'condition_price': float('inf')}]},
            {'SPCH': 'bad'},
            {'status': 'ok', 'rows': [None, {}, {'ticker': 'RKLX', 'type': 'hard_stop', 'days_open': True, 'recurrence_count': -1}], 'notices': [None, 42]},
            [None, 'bad', {}],
            [None, {}],
        ),
    ):
        rendered = card.render_report(
            '快报', _SAMPLE_BLOCK, prose,
            plan_context=bad_plan, holding_policies=bad_pol,
            risk_followups=bad_rf, risk_debts=bad_debts,
            strategy_conflicts=bad_conf,
        )
        assert '**我的看法**' in rendered
        assert '正常观察。' in rendered


def test_structured_standalone_action_and_risk_sections():
    # Standalone 操作建议 with structured plan_context and empty risks -> 2-col table.
    only_action = card._report_points(
        '**操作建议**\n观察说明。', [],
        plan_context={'open': [
            dict(ticker='CRCL', action='hold_and_watch'),
            dict(ticker='SPCX', action='watch'),
        ]},
        risk_followups={'status': 'ok', 'rows': [], 'notices': []},
    )
    assert '| 标的 | 计划与执行 |' in only_action
    assert '| CRCL | 今日计划持有观察 |' in only_action
    assert '| SPCX | 今日保留现金，观察不下单 |' in only_action
    assert '观察说明。' in only_action

    # Standalone 风险提示 with structured risk_followups -> 2-col table.
    only_risk = card._report_points(
        '**风险提示**\n复查说明。', [],
        risk_followups={'status': 'ok', 'rows': [
            dict(breach_id='risk-1', ticker='07226', type='hard_stop', state='scheduled',
                 reason='暂缓重提，到期复查', review_at='2027-01-18', days_open=130,
                 recurrence_count=3),
        ], 'notices': []},
    )
    assert '| 标的 | 风险记录 |' in only_risk
    assert '| 07226 | 硬止损 · 已挂账 130 天 · 2027-01-18 复查 · 累计 3 次 · 暂缓重提，到期复查 · 尚未结案 |' in only_risk
    assert '复查说明。' in only_risk


def test_intraday_judgment_suppresses_structured_plan_risk_echoes_without_regex():
    body = (
        'CRCL 报价 46.38，当日涨跌 1.76%\n'
        '前者的反弹仍偏软，缺少新一手公告与成交流量读数，当前不足以把观察升级为追涨。\n'
        'RKLX 报价 10.38，当日涨跌 5.06%\n'
        '后者的异动更像杠杆放大，基础标的走强，但窗口内没有新一手公告，不能把上涨硬归因于催化；相关状态按下列登记项处理。\n'
        '本窗口未查到近期公告\n'
        'RKLX 计划减仓30股，条件为开盘，执行状态未回填\n'
        'RKLX 硬止损已触发，计划减仓30股，条件为开盘，执行状态未回填\n'
        'RKLX 硬止损已触发，尚未结案\n'
        'RKLX 降杠杆已触发，尚未结案\n'
    )
    plan_30 = {
        'plan_date': '2026-12-21',
        'open': [dict(ticker='RKLX', action='cut', shares=30, condition='open',
                      execution_status='unknown', driven_by='risk_rule')],
    }
    debts = [
        dict(breach_id='risk-hs', ticker='RKLX', targets=['RKLX'], type='hard_stop', days_open=159, decision_overdue=True),
        dict(breach_id='risk-dl', ticker='RKLX', targets=['RKLX'], type='regime_delever', days_open=54),
    ]

    rendered = card.format_intraday_judgment(body, plan_context=plan_30, risk_debts=debts)
    for echoed in (
        'RKLX 计划减仓30股，条件为开盘，执行状态未回填',
        'RKLX 硬止损已触发，计划减仓30股，条件为开盘，执行状态未回填',
        'RKLX 硬止损已触发，尚未结案',
        'RKLX 降杠杆已触发，尚未结案',
    ):
        assert echoed not in rendered
    assert '> CRCL 报价 46.38，当日涨跌 1.76%' in rendered
    assert '> RKLX 报价 10.38，当日涨跌 5.06%' in rendered
    assert '> 本窗口未查到近期公告' in rendered
    # Uniform quote lines: no stray `- ` bullet injected on >=48-char single sentence.
    assert '> 后者的异动更像杠杆放大，基础标的走强，但窗口内没有新一手公告，不能把上涨硬归因于催化；相关状态按下列登记项处理。' in rendered
    assert '> - ' not in rendered

    # Structured-mutation proof: mutating shares to 50 with constant body keeps the 30-share line.
    plan_50 = {
        'plan_date': '2026-12-21',
        'open': [dict(ticker='RKLX', action='cut', shares=50, condition='open',
                      execution_status='unknown', driven_by='risk_rule')],
    }
    mismatched = card.format_intraday_judgment(body, plan_context=plan_50, risk_debts=[])
    assert 'RKLX 计划减仓30股，条件为开盘，执行状态未回填' in mismatched
    assert 'RKLX 硬止损已触发，尚未结案' in mismatched

    # Errored structured context never suppresses lines; malformed suppressed_claim_lines is ignored.
    errored = card.format_intraday_judgment(
        body,
        plan_context={'error': 'unreadable'},
        risk_debts=None,
        suppressed_claim_lines={'action': 'not-a-set', 'risk': 123},
    )
    assert 'RKLX 计划减仓30股，条件为开盘，执行状态未回填' in errored

    # Multi-sentence >=48-char paragraph splits into separate quote lines without `- `,
    # and interior echo suppression collapses double blank lines.
    interior = (
        '第一段判断。\n\n'
        'RKLX 硬止损已触发，尚未结案\n\n'
        '恒科反弹是这轮走强的共同背景，杠杆产品又放大了波动；但指数基金没有发行人公告，尚不能把上涨解释成独立催化。'
        '纪律事项仍未结案，先处理旧计划，不把候选信号当授权。'
    )
    quoted = card.format_intraday_judgment(interior, risk_debts=debts)
    assert 'RKLX 硬止损已触发，尚未结案' not in quoted
    assert '>\n>\n' not in quoted
    assert '> - ' not in quoted
    assert ('> 恒科反弹是这轮走强的共同背景，杠杆产品又放大了波动；但指数基金没有发行人公告，尚不能把上涨解释成独立催化。\n'
            '> 纪律事项仍未结案，先处理旧计划，不把候选信号当授权。') in quoted


def test_passive_summary_keeps_one_overdue_record_and_anomaly_list():
    plan = {'open': [dict(ticker=t, action='hold_and_watch') for t in ('B', 'A')],
            'ruling_entries': [dict(kind='conflict', ticker='A', group_key='date', detail='以当日决定为准')]}
    review = dict(rows=[dict(ticker='A', type='hard_stop', state='scheduled',
                             breach_id='risk', decision_overdue=True, days_open=12,
                             review_at='2027-01-18', recurrence_count=3)], notices=[])
    prose = ('▎情绪面\n异动标的 A\n异动标的 B\n\n▎操作建议\nA 今日计划持有观察\nB 今日计划持有观察\n'
             '▎风险提示\nA 硬止损已触发，尚未结案\n继续核验风险边界。')
    table = ('| 代码 | 股 | 成本 | 现价 | 今日 | 浮% | 浮$ |\n'
             '|:---|---:|---:|---:|---:|---:|---:|\n| A | 1 | 2 | 1 | -1% | -50% | -1 |')
    summary = dict(currency='HKD', today_pnl=-1, market_value=1, total_pnl=-1, total_pnl_pct=-50)
    body = card.render_report('港股午后快报', table, prose, plan_context=plan, account_summary=summary,
                              anomalies=[dict(ticker=t) for t in ('A', 'B')],
                              risk_followups=review,
                              risk_debts=[dict(breach_id='risk', targets=['A'], type='hard_stop', days_open=12, decision_overdue=True)])
    assert '- 异动标的 A、B' in body and '**异动标的' not in body
    assert '**计划**\n- 以当日决定为准 · A\n- 持有（不下单） · B、A' in body
    assert '今日计划持有观察' not in body and '计划与执行' not in body
    assert body.count('硬止损') == body.count('处置已逾期') == 1
    assert '2027-01-18 复查 · 累计 3 次' in body and '继续核验风险边界。' in body
    assert '| B |' not in body
    from clawock.harness import report_lint
    assert '**风险提示**' in body and '**操作建议与风险提示**' not in body
    assert not report_lint.lint_rendered_report(body, kind='scheduled_report')


def test_empty_technical_section_after_quote_collapse():
    table = ['| 代码 | 现价 | 今日 |', '| --- | --- | --- |', '| ABC | 12.00 | +1.00% |']
    claims = {'quotes': {'quote': dict(ticker='ABC', price='12', change_pct='1')}}
    body = '**技术面**\nquote'
    assert '| ABC |' in card._report_points(body, table, suppressed_claim_lines=claims)
    assert not card._report_points(body, table, suppressed_claim_lines=claims,
                                   holdings={'ABC': dict(current_price=12, today_change_pct=1)})


def test_single_market_table_preserves_cross_market_full_holdings_quote():
    table = ['| 代码 | 现价 | 今日 |', '| --- | --- | --- |', '| 07226 | 10.50 | +1.20% |']
    holdings = {'07226': dict(current_price=10.5, today_change_pct=1.2)}
    full_holdings = [
        dict(ticker='07226', price=10.5, pct_1d=1.2),
        dict(ticker='NVDA', price=140.0, pct_1d=-2.5),
    ]
    body = '**技术面**\n07226 报价 10.5，当日涨跌 1.2%\nNVDA 报价 140.0，当日涨跌 -2.5%'
    rendered = card._report_points(body, table, holdings=holdings, full_holdings=full_holdings)
    assert '**技术面**' in rendered
    assert '| 07226 |' not in rendered
    assert '| NVDA | 140.0 | -2.5% |' in rendered


def test_unranked_peer_snapshot_is_bulleted_in_sentiment():
    line = 'CRCL 同业样本（无排名）：同行样本不足，仅列观察。'
    rendered = card._report_points(f'**情绪面**\n{line}', [])
    assert f'- {line}' in rendered


def test_prose_points_keeps_guillemet_citation_intact_on_one_line():
    citation = (
        '《道瓊斯工業平均指數、標普500指數和納斯達克綜合指數下跌，因英偉達、安森美、'
        '美光科技和SPCX股價重挫，市場在美股對古巴採取行動的背景下出現避險拋售。》（Moomoo，2026-12-28）'
    )
    assert card.prose_points(citation, bullets=False) == citation
    assert card.prose_points(citation, bullets=True) == f'- {citation}'


@pytest.mark.parametrize('text,limit,expected', [
    ('Extraordinary', 5, 'Extra…'),
    ('市场 Apple rises', 6, '市场 App…'),
    ('Market, news', 7, 'Market…'),
    ('BRK.B rally', 5, 'BRK.B…'),
    ('0123456789', 6, '012345…'),
    ('涨📈🚀回落', 3, '涨📈🚀…'),
])
def test_headline_boundary_contract(text, limit, expected):
    from clawock.market_data.analysis_text import clean_headline

    assert clean_headline(text, limit) == expected


@pytest.mark.parametrize('change,valid', [
    ({}, True), ({'breach_id': None}, False), ({'breach_id': 'other'}, False),
    ({'ticker': 'Y'}, False), ({'type': 'leveraged_hard_stop'}, False),
    ({'state': 'resolved'}, False), ({'acknowledged': True}, False),
    ({'days_open': 11}, False), ({'decision_overdue': False}, False),
])
def test_hard_stop_overdue_needs_matching_open_debt(change, valid):
    row = dict(ticker='X', breach_id='one', type='hard_stop', state='due',
               days_open=12, decision_overdue=True)
    debt = dict(row, targets=['X'])
    row.update(change)
    view = dict(status='ok', rows=[row], notices=[row])
    top = '\n'.join(card.risk_review_section(view, [debt]))
    risks = card._build_structured_risks(view, [debt])
    table = '\n'.join(card._format_structured_risk_cell(t, entries, False, card._shown_risk_notices(None))
                      for t, entries in risks.items())
    for surface in (top, table):
        assert '硬止损' in surface
        assert ('处置已逾期' in surface) is valid


@pytest.mark.parametrize('change', [
    {'breach_id': ''}, {'days_open': 1}, {'days_open': None}, {'status': 'resolved'},
    {'decision_overdue': False}, {'targets': ['Y']},
])
def test_insufficient_debt_keeps_warning_without_overdue(change):
    row = dict(ticker='X', breach_id='one', type='hard_stop', state='due',
               days_open=12, decision_overdue=True)
    debt = dict(row, targets=['X'])
    debt.update(change)
    assert '处置已逾期' not in card.risk_notice(row, [debt])
    risks = card._build_structured_risks(dict(rows=[row]), [debt])
    assert risks['X'] and not any(e['decision_overdue'] for group in risks.values() for e in group)


def test_archive_without_breach_id_preserves_warning_only():
    legacy = dict(type='hard_stop', ticker='X', targets=['X'], decision_overdue=True)
    assert '硬止损' in card.risk_notice(legacy) and '逾期' not in card.risk_notice(legacy)
    for view, debts in [(None, [legacy]), (dict(rows=[legacy]), [])]:
        entry, = card._build_structured_risks(view, debts)['X']
        assert entry['is_open'] and not entry['decision_overdue']


@pytest.mark.parametrize("kwargs", [{}, {"risk_debts": []}, {"plan_context": {"open": []}}])
def test_live_report_never_calls_archive(monkeypatch, kwargs):
    def fail(*args, **kw):
        pytest.fail("archive parser reached in production")
    for name in vars(archive_card):
        if name.startswith(("_legacy_", "replay_")):
            monkeypatch.setattr(archive_card, name, fail)
    text = '**操作建议**\nABC 今日计划持有观察\n**风险提示**\nABC 回撤已触发，尚未结案'
    rendered = card._report_points(text, [], **kwargs)
    assert '| ABC |' not in rendered
    assert '今日计划持有观察' in rendered and '回撤已触发' in rendered
