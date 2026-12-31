"""One answer per holding on every card: today's order, an owed exit, or neither.

2026-10-26 港股收盘日报, as delivered: 待你处理 listed 02208 / 03032 / 07226 /
03033 as 「止损线已破」 while the same card's prose said 「港股腿今天不加不减」 and
that morning's plan held all four (`hold_and_watch`). The STOP was the analyzer's
cost-basis line (浮亏 ≤ -20%), not an order; the one rule with teeth — 07226's
leveraged hard stop — had stood 74 days on the risk ledger with no execution,
acknowledgement or override, and the prose called it 「纪律不触发」. The 21:33
美股开盘快报 listed 「SPCH 止损线已破」, a holding whose strategy
(`infinite_ammo_dca`) silences cost-basis signals on every intraday card.

The blocks, plan rows and ledger record below are that day's, trimmed.
"""
from __future__ import annotations

from clawock.decision.plans import ORDER_BLOCK_HEADER
from clawock.harness import report

HK_CLOSE = f"""🇭🇰 港股盯盘 | 10/26 16:10 HKT
  恒指 23,212 ▲0.51%  恒科 3,858 ▼0.36%

📊 市值 HK$49,602 | 浮盈 -65,088 (-56.8%) | 今日 -2,190

| 代码  |    股 |   成本 |   现价 |   今日 |    浮% |     浮$ |
|:------|------:|-------:|-------:|-------:|-------:|--------:|
| 00100 |   140 | 508.47 | 174.10 |  -7.2% | -65.8% | -46,812 |
| 02208 |   400 | 14.084 |   6.94 |  -4.9% | -50.7% |  -2,858 |
| 03032 |   200 |  5.405 |  3.858 |  -0.3% | -28.6% |    -309 |
| 07226 |  7200 | 4.1175 |  2.224 |  -1.0% | -46.0% | -13,633 |
| 03033 |  1000 |   5.14 |  3.778 |  -0.5% | -26.5% |  -1,362 |
| 07709 |   100 |  20.04 |  18.90 |  +1.3% |  -5.7% |    -114 |

⚠️ 信号
  △ WATCH 00100 MINIMA | 今日-7.2% 浮-65.8%
  ✋ STOP? 02208 金风科技 | 今日-4.9% 浮-50.7%
  ✋ STOP? 03032 恒生科技ET | 今日-0.3% 浮-28.6%
  ✋ STOP? 07226 南方2倍做多 | 今日-1.0% 浮-46.0%
  ✋ STOP? 03033 南方恒生科技 | 今日-0.5% 浮-26.5%

📉 亏损持仓 6/6  |  2x杠杆敞口 36%

{ORDER_BLOCK_HEADER}
  ◆ 00100 反弹减仓 40股｜≥191.7"""

US_OPEN = f"""🇺🇸 美股盯盘 | 10/26 09:33 ET

📊 市值 $3,152 | 浮盈 $-1,285 (-29.0%) | 今日 $-14 | ✅ 已实现 +$2,376

| 代码  |    股 |   成本 |   现价 |   今日 |    浮% |     浮$ |
|:------|------:|-------:|-------:|-------:|-------:|--------:|
| CRCL  |     2 |  87.00 |  81.39 |  -5.3% |  -6.4% |     -11 |
| RKLX  |    10 |  49.69 |   9.65 |  +4.4% | -80.6% |    -400 |
| SPCX  |     1 | 147.50 | 147.34 |  -0.1% |  -0.1% |      -0 |
| SPCH  |   300 |  12.06 |   9.15 |  -0.3% | -24.1% |    -873 |

⚠️ 信号
  ▼ STOP-LOSS RKLX | 今日+4.4% 浮-80.6%
     · RSI 32.8 超卖区
     · 价格低于MA20 -31.9%
  ▼ STOP-LOSS SPCH | 今日-0.3% 浮-24.1%
     · 价格低于MA20 -12.5%
     · 跌破MA50

📉 亏损持仓 4/4  |  杠杆ETF敞口 90%

{ORDER_BLOCK_HEADER}
  ◆ RKLX 清仓 10股｜开盘｜风控纪律
  ◆ RKLB 触发加仓 1股｜开盘｜风控纪律"""


def _row(ticker, action, shares=None, condition='open', price=None, driven_by='technical'):
    return {'decision_id': f'dec-{ticker}', 'plan_date': '2026-10-26', 'ticker': ticker,
            'action': action, 'condition': condition, 'condition_price': price,
            'shares': shares, 'driven_by': driven_by, 'execution_status': 'unknown'}


# memory/2026-10-26-plan.json, the HK and US legs as plans.open_decisions_context read them.
HK_PLAN = {'plan_date': '2026-10-26', 'open': [
    _row('00100', 'trim_on_rebound', 40, 'price_above', 191.7),
    _row('07226', 'hold_and_watch', driven_by='risk_rule'),
    _row('03033', 'hold_and_watch'), _row('02208', 'hold_and_watch'),
    _row('07709', 'hold_and_watch'), _row('03032', 'hold_and_watch')]}
US_PLAN = {'plan_date': '2026-10-26', 'open': [
    _row('RKLX', 'cut', 10, driven_by='risk_rule'),
    _row('RKLB', 'add_only_on_trigger', 1.0, driven_by='risk_rule'),
    _row('SPCH', 'hold_and_watch', driven_by='risk_rule'),
    _row('CRCL', 'hold_and_watch'), _row('SPCX', 'hold_and_watch')]}
SPCH_POLICY = {'SPCH': {'strategy': 'infinite_ammo_dca', 'suppress_cost_basis_signals': True,
                        'forbid_reduce_advice': True}}


def _ledger_record(**over):
    """memory/risk_breaches.json `risk-4ab7eff27f15` on 2026-10-26, governance fields."""
    row = {
        'breach_id': 'risk-4ab7eff27f15', 'type': 'hard_stop', 'leg': 'HK', 'ticker': '07226',
        'status': 'open', 'severity': 'critical', 'age_days': 74,
        'required_reduction': {'kind': 'full_leveraged_position', 'minimum_shares': 7200,
                               'target_tickers': ['07226'], 'swap_to': '03033'},
        'acknowledgement': {'status': 'unacknowledged', 'acknowledged_at': None, 'note': ''},
        'override': {'status': 'none', 'reason': '', 'created_at': None, 'expires_at': None},
        'execution': {'status': 'pending', 'confirmed_at': None, 'evidence': []},
    }
    row.update(over)
    return row


def _section(lines, header):
    if header not in lines:
        return []
    start = lines.index(header) + 1
    end = lines.index('', start) if '' in lines[start:] else len(lines)
    return lines[start:end]


HK_CLOSE_SIGNALS = [
    {'kind': 'WATCH', 'level': 'WATCH', 'ticker': '00100', 'name': 'MINIMA', 'today_pct': -7.2, 'pnl_pct': -65.8, 'reasons': []},
    {'kind': 'STOP?', 'level': 'STOP', 'ticker': '02208', 'name': '金风科技', 'today_pct': -4.9, 'pnl_pct': -50.7, 'reasons': []},
    {'kind': 'STOP?', 'level': 'STOP', 'ticker': '03032', 'name': '恒生科技ET', 'today_pct': -0.3, 'pnl_pct': -28.6, 'reasons': []},
    {'kind': 'STOP?', 'level': 'STOP', 'ticker': '07226', 'name': '南方2倍做多', 'today_pct': -1.0, 'pnl_pct': -46.0, 'reasons': []},
    {'kind': 'STOP?', 'level': 'STOP', 'ticker': '03033', 'name': '南方恒生科技', 'today_pct': -0.5, 'pnl_pct': -26.5, 'reasons': []},
]
US_OPEN_SIGNALS = [
    {'kind': 'STOP-LOSS', 'level': 'STOP', 'ticker': 'RKLX', 'name': '', 'today_pct': 4.4, 'pnl_pct': -80.6,
     'reasons': ['RSI 32.8 超卖区', '价格低于MA20 -31.9%']},
    {'kind': 'STOP-LOSS', 'level': 'STOP', 'ticker': 'SPCH', 'name': '', 'today_pct': -0.3, 'pnl_pct': -24.1,
     'reasons': ['价格低于MA20 -12.5%', '跌破MA50']},
]


def _card(block, plan, **ctx):
    if 'analyzer_signals' not in ctx:
        ctx['analyzer_signals'] = HK_CLOSE_SIGNALS if block is HK_CLOSE else (
            US_OPEN_SIGNALS if block is US_OPEN else []
        )
    return report.assemble_message(
        {'title': '🔔 港股收盘日报｜2026-10-26', 'raw_wechat_block': block,
         'plan_context': plan, **ctx}, '').splitlines()


def test_a_name_todays_plan_holds_is_not_a_todo_on_the_report_card():
    """The 2026-10-26 close card with that day's plan: the order is the only
    to-do. Red before this change (four 「止损线已破」 rows), green after."""
    lines = _card(HK_CLOSE, HK_PLAN)
    assert _section(lines, '**待你处理**') == ['- **00100** 反弹减仓 40股 · ≥191.7 · 执行待核验']
    assert not any('止损线已破' in line for line in lines)
    # The cost-basis signal is not erased: it stays a signal, with the stance.
    signals = lines[lines.index('**信号**') + 1:]
    for name in ('02208', '03032', '07226', '03033'):
        assert sum(f'| {name} | STOP?' in row and '计划持有' in row for row in signals) == 1, name


def test_an_order_and_an_unplanned_stop_are_still_todos():
    """Not "the plan always holds": a cut is today's order, and a stop on a
    name the plan never ruled on (here 02208 dropped from the plan) still asks."""
    hk = _section(_card(HK_CLOSE, {**HK_PLAN, 'open': [
        row for row in HK_PLAN['open'] if row['ticker'] != '02208']}), '**待你处理**')
    assert '- **02208** 止损线已破 · 金风科技 | 今日-4.9% 浮-50.7%' in hk
    us = _section(_card(US_OPEN, US_PLAN), '**待你处理**')
    assert us[:2] == ['- **RKLX** 清仓 10股 · 开盘 · 风控纪律 · 执行待核验',
                      '- **RKLB** 触发加仓 1股 · 开盘 · 风控纪律 · 执行待核验']
    # No plan at all (or a plan that did not read) holds nothing.
    assert sum('止损线已破' in row for row in _section(_card(HK_CLOSE, {}), '**待你处理**')) == 4
    assert sum('止损线已破' in row for row in _section(
        _card(HK_CLOSE, {'error': 'JSONDecodeError'}), '**待你处理**')) == 4
    assert sum('止损线已破' in row for row in _section(
        _card(HK_CLOSE, {**HK_PLAN, 'truncated': 2}), '**待你处理**')) == 4


def test_the_owed_hard_stop_stays_on_the_card_until_an_exit_is_recorded():
    from clawock.decision import risk
    debts = risk.open_debts([_ledger_record()], leg='HK')
    lines = _card(HK_CLOSE, HK_PLAN, risk_debts=debts)
    owed = _section(lines, '**欠着的账**')
    assert owed[0] == f"- **07226** 硬止损 · 74 天未结 · `{debts[0]['breach_id']}` · 今日计划持有"
    assert '风险待复查' in owed[-1] and '重新评估' in owed[-1]
    table = next(line for line in lines if line.startswith('| 代码'))
    assert lines.index(table) < lines.index('**待你处理**') < lines.index('**欠着的账**')
    # Each of the three exits closes it; a resolved breach or another leg is not owed.
    closed = [
        _ledger_record(acknowledgement={'status': 'acknowledged', 'note': '看见了，继续拿'}),
        _ledger_record(status='overridden', override={'status': 'active', 'reason': 'x',
                                                      'expires_at': '2099-01-01T00:00:00+00:00'}),
        _ledger_record(execution={'status': 'confirmed', 'evidence': []}),
        _ledger_record(status='resolved'),
    ]
    for record in closed:
        assert risk.open_debts([record], leg='HK') == []
    assert risk.open_debts([_ledger_record()], leg='US') == []
    # A sized order on the name is its exit, said as such.
    with_order = _section(_card(US_OPEN, US_PLAN, risk_debts=risk.open_debts([_ledger_record(
        breach_id='risk-0a0af7ae3b3a', leg='US', ticker='RKLX', age_days=103,
        required_reduction={'target_tickers': ['RKLX']})], leg='US')), '**欠着的账**')
    assert with_order[0] == '- **RKLX** 硬止损 · 103 天未结 · `risk-0a0af7ae3b3a` · 出口：待你处理中 RKLX 的单'
    # An unreadable ledger is said, not skipped.
    assert _section(_card(HK_CLOSE, HK_PLAN, risk_debts=None, risk_debts_error='ValueError: x'),
                    '**欠着的账**') == ['- 风控账本未读到（ValueError: x），欠账未列']


def test_the_intraday_card_files_the_same_stop_the_same_way():
    from clawock.decision import risk
    from clawock.harness import chat_card, intraday_preflight as pre
    detail = [{'level': 'STOP', 'ticker': t, 'line': f'✋ STOP? {t} x | 今日-1.0% 浮-30.0%'}
              for t in ('02208', '03032', '07226', '03033')]
    parts = pre.card_inputs(
        signals_detail=detail, holding_policies={},
        seen_signals={('STOP', '03032'), ('STOP', '07226'), ('STOP', '03033')},
        p0_lines=[], plan_ctx=HK_PLAN, plan_triggers=[], movers=[], leverage=[],
        mover_news={}, soft_changes=[], first_slot=False, active_information='',
        setups={}, early='', radar='', add_side_reads={}, health=[],
        debts=risk.open_debts([_ledger_record()], leg='HK'))
    assert parts['action'] == ['- **00100** 反弹减仓 40股 · ≥191.7 · 执行待核验']
    # A newly seen stop on a held name is this slot's news, marked; seen ones are not repeated.
    assert [row for row in parts['changes'] if 'STOP' in row] == [
        '- STOP? 02208 x：今日-1.0% 浮-30.0%（计划持有）']
    assert parts['debts'][0] == '- **07226** 硬止损 · 74 天未结 · `risk-4ab7eff27f15` · 今日计划持有'
    card = chat_card.render(analyzer=HK_CLOSE, **parts).splitlines()
    # 待你处理 moved to the bottom (kcn 2026-12-02); debts and changes lead.
    assert card.index(chat_card.DEBTS) < card.index(chat_card.CHANGES) < card.index(chat_card.ACTION)


def test_the_report_reads_holding_strategies_the_way_the_intraday_slot_does():
    """SPCH's strategy silences its cost-basis signals and forbids a reduce
    order on the intraday card; the report preflight now applies both."""
    from clawock.decision import intraday_policy
    from clawock.decision.plans import append_order_block
    block = intraday_policy.strip_suppressed_signal_lines(US_OPEN, SPCH_POLICY)
    assert '▼ STOP-LOSS SPCH' not in block and '▼ STOP-LOSS RKLX' in block
    assert '跌破MA50' not in block and 'RSI 32.8' in block
    lines = _card(block, US_PLAN)
    assert not any('SPCH' in line and 'STOP' in line for line in lines)
    plan = {**US_PLAN, 'open': [*US_PLAN['open'], _row('SPCH', 'cut', 300, driven_by='risk_rule')]}
    kept = intraday_policy.without_conflicting_orders(SPCH_POLICY, plan)
    assert 'SPCH 清仓' not in append_order_block('x', kept)
    assert [row['ticker'] for row in intraday_policy.plan_conflicts(SPCH_POLICY, plan)] == ['SPCH']


# The sentences as delivered on 2026-10-26.
HK_PROSE = ('▎操作建议\n- 07226 那条是纪律不是择时：收盘 2.224 仍在破位线之上，纪律不触发，'
            '维持不动，我不给它加「等回踩」这类条件。\n我的判断：港股腿今天不加不减，全部等信号。')
US_PROSE = '▎技术面\nSPCH 是今天结构真坏掉的一只：跌破 MA50，又在 MA20 下方 12.5%，硬止损信号挂着。'


def _issues(prose, plan, **ctx):
    from clawock.harness.validation import check_plan_consistency
    return check_plan_consistency(prose, {'plan_context': plan, **ctx})


def test_the_prose_is_held_to_the_plan_the_ledger_and_the_strategy():
    from clawock.decision import risk
    debts = risk.open_debts([_ledger_record()], leg='HK')
    assert _issues(HK_PROSE, HK_PLAN, risk_debts=debts) == [
        f'与计划/账本不一致：07226 第2行缺本代独立声明（原句：{HK_PROSE.splitlines()[1][:60]}）']
    assert _issues(US_PROSE, US_PLAN, holding_policies=SPCH_POLICY) == [
        f'与计划/账本不一致：SPCH 第2行缺本代独立声明（原句：{US_PROSE.splitlines()[1][:60]}）']
    # A held name told to cut is flagged; the plan's own re-evaluation line is not.
    assert _issues('03032 建议现在清仓。', HK_PLAN) == [
        '与计划/账本不一致：03032 第1行缺本代独立声明（原句：03032 建议现在清仓。）']
    # The same denial as a price still ahead (that morning's three reports).
    for said in ('07226 现价 2.228 对硬止损 2.156，空间只剩三个点。',
                 '07226 现价 2.198，离纪律线 2.156 只剩一点。',
                 '盯 07226 的收盘，收盘若压在 2.156 之下，才是纪律触发的时刻。'):
        assert _issues(said, HK_PLAN, risk_debts=debts), said
    from action_examples import conditional, declared, refusal
    for index, fine in enumerate(('07226 收盘失守 2.156 再执行止损换仓。', '港股腿今天不加不减，全部等信号。',
                 '07226 的硬止损还欠着出口，今天不重复砍单。', 'SPCH 豁免硬止损，继续按定投走。',
                 '00100 反弹到 191.7 就执行减仓。', '07226 的硬止损 -18% 早已破线。',
                 '07226 收盘失守 2.156 是计划写的重评线。')):
        ctx = dict(plan_context=HK_PLAN, risk_debts=debts, holding_policies=SPCH_POLICY)
        if index == 1:
            assert _issues(fine, HK_PLAN, risk_debts=debts, holding_policies=SPCH_POLICY) == [], fine
        elif index == 3:
            assert refusal(fine) == [], fine
        elif index == 0:
            assert conditional(fine) == [], fine
        else:
            name = {4: 'plan_context.open.0.reduce', 6: 'plan_context.open.1.hold'}.get(
                index, 'risk_debts.0.targets.0.breach')
            assert declared(fine, ctx, name) == [], fine
    # #3475: an honest acknowledgement of the breach is not the denial the gate
    # targets, even when it names the stop as a price.
    for honest in ('07226 硬止损 2.156 早已破线，账上欠着。',
                   '07226 硬止损价 2.156，早在上月破了。',
                   '07226 现价 2.3 已收回硬止损 2.156 上方。',
                   '07226 已经跌破硬止损 2.156，出口还欠着。'):
        assert declared(honest, dict(plan_context=HK_PLAN, risk_debts=debts), 'risk_debts.0.targets.0.breach') == [], honest
    # #3493: an acknowledgement in a neighbouring clause does not belong to the
    # owed holding. A different ticker, a subjectless recovery, or a mixed
    # breach-and-recovery phrase is not the honest 「早已破线」 shape #3475
    # admitted, and must not silence the debt gate.
    for cross in ('07226 硬止损 2.156 是纪律位，RKLX 昨天跌破了',
                  '07226 硬止损 2.156 是纪律位，虽然收回上方了',
                  '07226 硬止损 2.156 是纪律位，我看破了又收回',
                  '07226 硬止损 2.156 是纪律位，SPCH 跌破了'):
        assert _issues(cross, HK_PLAN, risk_debts=debts), cross
    assert refusal('SPCH 硬止损 53.59（策略豁免），继续按定投走。') == []
    # A negation still wins over the acknowledgement words: this is a denial.
    assert _issues('07226 硬止损 2.156 未破，纪律未触发。', HK_PLAN, risk_debts=debts)


def test_hold_gate_binds_the_condition_to_each_reduce_directive():
    for text in (
            '07226 建议减仓一半，之后再说。',
            '07226 应当止损，假设明天反弹再买回。',
            '07226 建议清仓，如果不执行就继续持有观察。',
            '07226 已跌破 2.156 建议立即清仓。',
            '07226 若跌破 2.156 再执行止损，建议现在先减仓。',
            '07226 建议减仓一半之后再等触发。',
            '07226 假设明天反弹之后再谈，建议现在减仓。',
            '07226 如果有疑问之后再谈建议现在减仓。',
    ):
        assert _issues(text, HK_PLAN), text
    from action_examples import conditional
    for index, text in enumerate(('07226 收盘失守 2.156 再执行止损换仓。',
                 '07226 若跌破 2.156 就建议止损。',
                 '07226 反弹到 2.156 就执行减仓。')):
        assert conditional(text, 'price_above' if index == 2 else 'price_below') == [], text


def test_a_consistency_finding_blocks_the_report_and_is_revised_once_intraday():
    from clawock.decision import risk
    from clawock.harness import intraday_postflight as post
    ctx = {'title': 't', 'raw_wechat_block': HK_CLOSE, 'plan_context': HK_PLAN,
           'risk_debts': risk.open_debts([_ledger_record()], leg='HK')}
    prose = ('▎情绪面\n恒科偏弱。\n▎技术面\n07226 跟随指数。\n' + HK_PROSE)
    issues = report.validate(report.assemble_message(ctx, prose), ctx, prose)
    assert report.categorize([i for i in issues if '不一致' in i]) == 'fail'
    judgment = '▎我的看法\n07226 收盘仍在破位线上方，纪律不触发，维持不动。' + '其余票按计划等待。' * 6
    found = [i for i in post.validate(post.assemble_message(ctx, judgment), ctx, judgment)
             if '不一致' in i]
    assert found and all(any(key in i for key in post.REVISABLE) for i in found)
    assert post.categorize(found) == 'fail'


def test_reduce_directives_recognize_sized_cuts_and_negate_only_the_matching_action():
    from action_examples import conditional, declared, refusal
    from clawock.harness.validation import check_plan_consistency
    ctx = dict(plan_context=HK_PLAN)

    for text in ('建议减半', '建议减持', '建议减 100 股', '现在砍 1/2',
                 '减两股', '建议减20%', '建议减二成', '建议降仓', '建议不减仓但现在卖掉一半'):
        assert check_plan_consistency('03032 ' + text, ctx), text
        assert _issues(f'03032 {text}。', HK_PLAN), text
    for text in ('建议不减仓', '建议不砍仓', '不建议减持', '不再减仓',
                 '现在无需减仓', '不重复减仓建议', '待执行的减仓计划',
                 '建议先不减 100 股', '建议不减半', '建议继续持有不减仓', '建议减小滑点'):
        assert not declared('03032 ' + text, ctx, 'plan_context.open.5.hold'), text
        assert declared(f'03032 {text}。', ctx, 'plan_context.open.5.hold') == [], text
    assert declared('03032 若跌破前低，建议减半。', dict(plan_context={'open': [
        _row('03032', 'cut', 100, 'price_below', 3.85)]}), 'plan_context.open.0.reduce') == []
    for conditional_adverb in (
        '07226 若跌破2.156就立刻建议止损。',
        '07226 若跌破2.156则应当立即减仓。',
        '07226 收盘失守2.156后建议立刻减仓。',
        '07226 若跌破2.156必须减仓。',
    ):
        assert conditional(conditional_adverb) == [], conditional_adverb
    assert _issues('07226 已跌破2.156建议立刻减仓。', HK_PLAN) != []

    # Every spelling must require the same independent declaration.
    for bare_directive in ('立即减仓', '立刻减仓', '马上减仓', '及时止损'):
        assert check_plan_consistency('07226 ' + bare_directive, ctx), bare_directive
        assert _issues(f'07226 {bare_directive}。', HK_PLAN), bare_directive
    for negated in ('不应该立即减仓', '不应该立刻减仓', '不应该马上减仓', '不应该及时止损'):
        assert not declared('07226 ' + negated, ctx, 'plan_context.open.1.hold'), negated
        assert declared(f'07226 波动大，{negated}。', ctx, 'plan_context.open.1.hold') == [], negated
    strat_ctx = {'holding_policies': {'02208': {'forbid_reduce_advice': True}}}
    assert refusal('02208 不应该马上减持。', '02208') == []
    assert check_plan_consistency('02208 马上减持。', strat_ctx) != []



def test_observing_stop_status_does_not_hide_an_action_or_a_denial():
    from clawock.decision import risk

    debts = risk.open_debts([_ledger_record()], leg='HK')
    for text in ('维持仓位，继续观察硬止损状态', '维持仓位并继续观察硬止损状态与后续安排',
                 '建议核对硬止损状态', '继续复核止损状态'):
        from action_examples import declared
        assert not declared(f'07226 {text}', dict(plan_context=HK_PLAN, risk_debts=debts),
                            'plan_context.open.1.hold')
    for text in ('继续执行硬止损', '建议观察后止损', '继续观察硬止损状态并立即止损',
                 '继续观察硬止损状态并减仓', '建议减半后观察硬止损状态',
                 '继续观察硬止损状态，必须清仓', '继续观察硬止损状态，硬止损未触发'):
        assert _issues(f'07226 {text}', HK_PLAN, risk_debts=debts), text
    assert _issues('SPCH 继续观察硬止损状态', US_PLAN, holding_policies=SPCH_POLICY)


def test_plan_hold_reference_depends_on_the_whole_plan_not_condition_words():
    from clawock import prose_claims
    from clawock.reporting import evidence
    from clawock.harness.validation import check_plan_consistency

    from clawock.decision.plans import plan_holds

    row = {"ticker": "XYZ", "action": "hold_and_watch"}
    plan = {"open": [row]}
    ctx = {"plan_context": plan}
    for wording in ("盯住止损线", "留意纪律位", "等硬止损确认", "monitor", ""):
        row["condition_detail"] = wording
        token, _ = evidence.render("{{plan_context.open.0.hold}}", evidence.build_catalog(ctx))
        renderer = prose_claims.ClaimRenderer(ctx, plan_holds=plan_holds(plan))
        result = renderer.render(token, "test")
        assert result == "XYZ 今日计划持有观察"
        assert not renderer.issues
        assert check_plan_consistency(result + "，建议立即减仓", ctx)
        renderer.render("否认" + token, "test")
        assert renderer.issues
    for other in ({"open": [row], "truncated": True},
                  {"open": [row, {"ticker": "XYZ", "action": "cut"}]}):
        changed = {"plan_context": other}
        assert "plan_context.open.0.hold" not in evidence.build_catalog(changed)
        renderer = prose_claims.ClaimRenderer(changed, plan_holds=plan_holds(other))
        renderer.render(token, "test")
        assert renderer.issues


def test_breach_claim_requires_an_open_forced_record_for_the_named_target():
    from clawock import prose_claims
    from clawock.reporting import evidence
    from clawock.harness.validation import check_plan_consistency

    debt = {"type": "hard_stop", "targets": ["XYZ"], "days_open": 3}
    ctx = {"risk_debts": [debt]}
    token, _ = evidence.render("{{risk_debts.0.targets.0.breach}}", evidence.build_catalog(ctx))
    renderer = prose_claims.ClaimRenderer(ctx)
    text = renderer.render(token, "test")
    assert text == "XYZ 硬止损已触发，尚未结案"
    assert not renderer.issues
    assert check_plan_consistency(text + "。XYZ 止损未触发", ctx)
    debt["type"] = "soft_stop"
    renderer.render(token, "test")
    assert renderer.issues
