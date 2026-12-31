"""A plan condition being met has to reach kcn, not just the JSON.

2026-09-07 HK: the 08:00 plan hung `00100 trim_on_rebound price_above 365`
(re-hung from 9/4, still unexecuted). 00100 traded to 393 in the morning — 7.7%
through the line — and every one of the eight intraday slots reported the same
generic 「跳空/异动」. It closed at 350.8 and the trim never happened.

Two things had to be true for that, and both are pinned here: the price has to
be in the context at all (test_plan_surface), and the slot has to say it out
loud and wake on it rather than leaving it to the model to notice a number.
"""
from decimal import Decimal

from clawock.decision import plans
from clawock.harness import _harness_common as harness_common
from clawock.harness import intraday_delta, intraday_preflight


HK_TABLE = """
| 代码 | 股数 | 成本 | 现价 | 今日 | 盈亏% | 盈亏 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| 00100 | 120 | 553.08 | 384.60 | +6.4% | -30.5% | -20,218 |
| 02208 | 1000 | 14.08 | 9.10 | +0.2% | -35.4% | -4,980 |
| 07226 | 6200 | 4.35 | 3.12 | -0.6% | -28.3% | -7,626 |
"""

TRIGGERED = [{
    'decision_id': 'dec-554c', 'plan_date': '2026-09-07', 'ticker': '00100',
    'action': 'trim_on_rebound', 'condition': 'price_above',
    'condition_price': 365.0, 'last': 384.6, 'through_pct': 5.37,
    'shares': 20, 'execution_status': 'unknown',
    'open_since': '2026-09-04', 'restated_count': 2,
}]


def test_the_holdings_table_yields_every_row_not_only_the_movers():
    """A trigger can be met on a ticker that is flat on the day, so the ≥3%
    gate cannot be the only reader of this table."""
    rows = harness_common.parse_holdings_rows(HK_TABLE)

    assert {r['ticker']: r['price'] for r in rows} == {
        '00100': 384.60, '02208': 9.10, '07226': 3.12}
    # …and the anomaly view over the same parse is unchanged: only 00100 moved ≥3%.
    assert [a['ticker'] for a in harness_common.parse_holdings_anomalies(HK_TABLE)] == ['00100']


def test_a_dash_in_the_price_cell_is_absent_not_zero():
    """A missing quote must never read as 0 to a `price_below` gate."""
    rows = harness_common.parse_holdings_rows(
        '| 00100 | 120 | 553.08 | — | +0.0% | -30.5% | -20,218 |')

    assert rows[0]['price'] is None
    assert plans.triggered_conditions(
        {'open': [{'ticker': '00100', 'action': 'cut', 'condition': 'price_below',
                   'condition_price': 400.0}]},
        {r['ticker']: r['price'] for r in rows}) == []


def test_the_trigger_is_printed_in_the_block():
    """#515: a detector whose finding nothing prints has been silenced. The
    model may or may not notice a number in the context; a line in the block is
    in the message kcn reads."""
    block = intraday_preflight.append_plan_trigger_section('原始块', TRIGGERED)

    assert '原始块' in block
    assert '00100' in block and '≥365' in block and '384.6' in block
    assert '+5.37%' in block
    assert '未执行' in block
    assert '2026-09-04' in block          # how long it has been met-and-unfilled


def test_swap_buy_trigger_prints_sell_leg_prerequisite_once():
    row = {
        'ticker': '03033', 'action': 'add_only_on_trigger', 'shares': 4200,
        'condition': 'price_below', 'condition_price': 3.36, 'last': 3.30,
        'through_pct': -1.79, 'execution_status': 'unknown',
        'plan_date': '2026-12-31', 'open_since': '2026-12-30',
        'restated_count': 2,
        'sell_legs': [{'ticker': '07226', 'status': 'unknown'}],
    }
    block = intraday_preflight.append_plan_trigger_section('', [row])
    needle = '仅在 07226 卖出成交后买入（卖腿执行待核验）'
    assert block.count(needle) == 1, block
    assert '自 2026-12-30 起未执行' in block


def test_nothing_is_printed_when_nothing_is_triggered():
    assert intraday_preflight.append_plan_trigger_section('原始块', []) == '原始块'


def test_a_met_trigger_wakes_the_slot_on_its_own():
    """The condition can be met on a day the ticker moved 0.4% and tripped no
    signal — `decide_alert` would never have seen it."""
    should_alert, reasons = intraday_preflight.apply_plan_trigger_alert(
        False, [], TRIGGERED)

    assert should_alert is True
    assert any('00100' in r and '365' in r for r in reasons)


def test_an_untriggered_slot_is_left_exactly_as_it_was():
    assert intraday_preflight.apply_plan_trigger_alert(False, ['异动: X'], []) == (
        False, ['异动: X'])


def _state(**over):
    base = dict(signals_detail=[], anomalies=[], setups={'rows': []},
                plans={'open': []}, active_information={}, plan_triggers=None)
    base.update(over)
    return intraday_delta.semantic_state('hk', '2026-09-07', **base)


def test_a_newly_met_trigger_is_a_semantic_change():
    """Otherwise the delta gate calls the slot unchanged, sends a receipt, and
    forces should_alert False — silencing the one line that mattered."""
    quiet = _state()
    hit = _state(plan_triggers=TRIGGERED)

    assert intraday_delta.compare_semantic_states(hit, quiet)['changed']


def test_a_trigger_that_stays_met_is_one_delta_not_one_per_slot():
    """It collapses to a stable identity: the price wobbling above the line all
    afternoon is exactly the churn this gate exists to exclude."""
    first = _state(plan_triggers=TRIGGERED)
    later = _state(plan_triggers=[{**TRIGGERED[0], 'last': 391.2,
                                   'through_pct': 7.18}])

    assert not intraday_delta.compare_semantic_states(later, first)['changed']


def test_next_trigger_uses_its_own_price_and_accepts_near_future_levels():
    from clawock.harness.intraday_postflight import check_next_trigger
    ctx = {'full_holdings': [
        {'ticker': 'SPCH', 'current_price': 9.67, 'shares': 300},
        {'ticker': 'SPCX', 'current_price': 148.07, 'shares': 8},
    ]}
    assert check_next_trigger('下一触发：SPCH 站上 9.80', ctx) == []
    assert check_next_trigger('下一触发：SPCH 站上 10.0', ctx) == []
    assert check_next_trigger('下一触发：SPCH 站上 148.07', ctx)
    assert check_next_trigger('下一触发：SPCH 站上 300', ctx)
    ctx['watch_levels'] = {'SPCH_trim_trigger': 12.0}
    assert check_next_trigger('下一触发：SPCH 站上 12.0', ctx) == []


def test_next_trigger_requires_separate_items_even_when_prices_overlap():
    from clawock.harness.intraday_postflight import check_next_trigger

    ctx = {'full_holdings': [
        {'ticker': 'SPCH', 'price': 100},
        {'ticker': 'SPCX', 'price': 102},
        {'ticker': '00100', 'price': 100},
    ]}
    for separator in ('；', ';', ' / '):
        assert check_next_trigger(f'下一触发：SPCH 站上 100{separator}SPCX 跌破 102', ctx) == []
    for separator in ('，', '、', ' ', ', '):
        assert check_next_trigger(f'下一触发：SPCH 站上 100{separator}SPCX 跌破 102', ctx)
        assert check_next_trigger(f'下一触发：SPCH 站上 100{separator}00100 跌破 102', ctx)
    assert check_next_trigger('下一触发：SPCH 站上 00100', ctx) == []


def test_next_trigger_accepts_an_explicit_watch_close_for_its_subject():
    from clawock.harness.intraday_postflight import check_next_trigger
    from clawock.harness.intraday_trigger_prices import trigger_prices

    ctx = {'watch_levels': {
        'hstech_close': 3813.19,
        'hstech_max_pct_above_prev_close': 2,
        'spch_proxy_close': 150,
        'spch_underlying_close': 151,
    }, 'full_holdings': [{'ticker': 'HSTECH', 'price': 3600}]}
    ctx['trigger_prices'] = trigger_prices(ctx)
    assert {'price': '3813.19', 'source': 'watch_levels.hstech_close'} in ctx['trigger_prices']['HSTECH']
    assert check_next_trigger('下一触发：恒科 站上 3,813.19', ctx) == []
    assert check_next_trigger('下一触发：恒指 站上 3813.19', ctx)
    assert check_next_trigger('下一触发：恒科 站上 2', ctx)
    assert check_next_trigger('下一触发：SPCH 站上 150', ctx)
    assert check_next_trigger('下一触发：SPCH 站上 151', ctx)


def test_radar_subject_levels_are_available_without_borrowing_other_symbols():
    from clawock.harness.intraday_postflight import _subject_prices
    context = {'opportunity_radar': {'rows': [
        {'label': 'RKLB', 'close': 73.52, 'prior_20d_high': 75.46},
        {'label': 'SPCX', 'close': 10, 'prior_20d_high': 12}]}}
    levels, _ = _subject_prices(context, 'RKLB')
    assert {Decimal('73.52'), Decimal('75.46')} <= levels
    assert not ({10, 12, 68, 80} & levels)


def test_plan_trigger_action_uses_decision_layer_vocabulary():
    from clawock.decision.add_side import ACTION_WORDS
    result = intraday_preflight.append_plan_trigger_section('', TRIGGERED)
    assert ACTION_WORDS['trim_on_rebound'] in result


def test_display_name_watch_levels_are_prices_only_for_their_own_subject():
    from clawock.harness.intraday_postflight import check_next_trigger, _subject_prices
    for key in ('00100_prior_low', 'minimax_prior_20d_low', 'mini_max_prior_20d_low'):
        ctx = {'full_holdings': [{'ticker': '00100', 'current_price': 254.2}],
               'watch_levels': {key: 231.4}}
        assert check_next_trigger('下一触发：00100 跌破前低 231.4', ctx) == []
        assert check_next_trigger('下一触发：00100 跌破前低 200', ctx)
        assert Decimal('231.4') not in _subject_prices(ctx, 'SPCH')[0]
    assert Decimal('231.4') not in _subject_prices({'minimax_profit': 231.4}, '00100')[0]
    assert Decimal('231.4') not in _subject_prices({'watch_levels': {'minimaximpostor_low': 231.4}}, '00100')[0]


def test_ambiguous_registry_display_names_do_not_lend_prices(monkeypatch):
    from clawock import instruments
    from clawock.harness.intraday_postflight import _subject_prices
    monkeypatch.setitem(instruments.INSTRUMENTS, 'OTHER', {'name': 'MINIMAX-W'})
    assert Decimal('231.4') not in _subject_prices({'watch_levels': {'mini_max_low': 231.4}}, '00100')[0]


def test_longer_registry_name_cannot_lend_its_level_to_a_shorter_name(monkeypatch):
    from clawock import instruments
    from clawock.harness.intraday_postflight import _subject_prices
    monkeypatch.setitem(instruments.INSTRUMENTS, 'OTHER', {'name': 'MINIMAX OTHER-W'})
    ctx = {'watch_levels': {'minimax_other_low': 231.4}}
    assert Decimal('231.4') not in _subject_prices(ctx, '00100')[0]
    assert Decimal('231.4') in _subject_prices(ctx, 'OTHER')[0]


def test_mobile_table_keeps_source_price_and_cost_precision():
    from clawock.adapters.mobile import render_holdings_table

    rows = [{'code': 'TEST', 'shares': 7200, 'cost': 4.1175,
             'price': 2.504, 'today_pct': -4.2, 'pnl_pct': -39.2, 'pnl_abs': -11617.2}]
    text = '\n'.join(render_holdings_table(rows, 'HKD'))
    cells = [c.strip() for c in text.splitlines()[-1].split('|')]
    assert float(cells[3].replace(',', '')) == 4.1175
    parsed = harness_common.parse_holdings_rows(text)
    assert parsed[0]['price'] == 2.504
    # Rounded 2.50 would falsely breach this below condition.
    from clawock.decision import plans
    assert plans.triggered_conditions({'open': [{'ticker': 'TEST', 'action': 'cut',
        'condition': 'price_below', 'condition_price': 2.502}]},
        {r['ticker']: r['price'] for r in parsed}) == []


def test_mobile_table_prints_a_cost_basis_at_reading_precision():
    """The card of 2026-10-14 read `| 00100 |   140 | 508.4714285714286 |`.

    Seven 20-share lots average to that float. The ledger keeps it — the
    COST_BASIS gate recomputes it from trades — and the cell is for a reader.
    """
    from clawock.adapters.mobile import W_COST, cost_text, render_holdings_table

    lots = [899.5, 869, 700, 360, 260, 230, 240.8]
    ledger_cost = sum(price * 20 for price in lots) / 140
    assert str(ledger_cost) == '508.4714285714286'
    assert cost_text(ledger_cost) == '508.47'
    # Decimals past the second survive where the column has room for them: on
    # a 4-dollar ETF they are a quarter of a percent of the position.
    assert cost_text(4.1175) == '4.1175'
    assert cost_text(49.123456) == '49.123'
    assert cost_text(87) == '87.00'
    assert cost_text(1234.56789) == '1,234.57'

    rows = [
        {'code': '00100', 'shares': 140, 'cost': ledger_cost, 'price': 215.0,
         'today_pct': 1.4, 'pnl_pct': -57.7, 'pnl_abs': -41086},
        {'code': '07226', 'shares': 7200, 'cost': 4.1175, 'price': 2.504,
         'today_pct': -4.2, 'pnl_pct': -39.2, 'pnl_abs': -11617.2},
    ]
    table = render_holdings_table(rows, 'HKD')
    header, _, long_cost, short_cost = table
    cost_cell = [cell.strip() for cell in long_cost.split('|')][3]
    assert cost_cell == '508.47'
    assert len(cost_cell) <= W_COST
    # A cost with a long tail no longer pushes its row out of the grid.
    assert [i for i, c in enumerate(long_cost) if c == '|'] \
        == [i for i, c in enumerate(short_cost) if c == '|']
    # The quote beside it is still the ledger's, and still what the trigger
    # evaluator reads back.
    parsed = harness_common.parse_holdings_rows('\n'.join(table))
    assert [(row['ticker'], row['price']) for row in parsed] \
        == [('00100', 215.0), ('07226', 2.504)]


def test_zero_condition_still_triggers_without_a_percentage_or_crash():
    hits = plans.triggered_conditions({'open': [{
        'ticker': '00100', 'action': 'cut', 'condition': 'price_above',
        'condition_price': 0, 'shares': 20,
    }]}, {'00100': 182.1})
    assert len(hits) == 1 and hits[0]['through_pct'] is None
    card = intraday_preflight.append_plan_trigger_section('原始块', hits)
    assert '触发价为 0，超出百分比未知' in card
    assert '182.1' in card


# A same-session fill can lose money while the instrument rises from prior close.
# Both analyzers feed these exact bytes to chat cards and the anomaly detector.
def test_analyzer_today_is_session_return_for_both_markets(monkeypatch, capsys):
    from clawock.market_data import hk_analysis as hk, us_analysis as us
    holding = {'ticker': '07709', 'shares': 100, 'cost_basis': 20.04,
               'current_price': 19.19, 'prev_close': 18.68, 'current_value': 1919,
               'today_change': -85, 'today_change_pct': -4.24,
               'pnl_abs': -85, 'pnl_percent': -4.24}
    book = {'holdings': [holding]}
    monkeypatch.setattr(hk, 'fetch_indices', lambda: {})
    analyses = [{'holding': holding, 'tech': {}, 'signal': 'WATCH', 'reasons': [], 'news': []}]
    for i, render in enumerate((
        lambda: hk.print_wechat_report({'portfolios': {'hk_stocks': book}}, md_table=True),
        lambda: us.print_wechat_report({'portfolios': {'us_stocks': book}}, analyses, md_table=True),
    )):
        holding['ticker'] = '07709' if i == 0 else 'NVDA'
        render()
        text = capsys.readouterr().out
        row = harness_common.parse_holdings_rows(text)[0]
        assert row['move_pct'] == 2.73
        assert not harness_common.parse_holdings_anomalies(text)
        assert '-4.2%' in text  # position return is retained in the floating P&L column
    holding['ticker'] = '07709'
    holding['quote_incomplete'] = True
    hk.print_wechat_report({'portfolios': {'hk_stocks': book}}, md_table=True)
    text = capsys.readouterr().out
    assert harness_common.parse_holdings_rows(text)[0]['move_pct'] is None
    assert not harness_common.parse_holdings_anomalies(text)
    assert not any('今日' in reason for reason in us.generate_signal(holding, {}, [])[1])


def test_own_and_proxy_prices_cannot_be_swapped_in_next_trigger():
    from clawock.harness.intraday_postflight import check_next_trigger
    from clawock.harness.intraday_trigger_prices import trigger_prices

    ctx = {
        'full_holdings': [{'ticker': 'SPCH', 'price': 7.7, 'quote_fresh': True},
                          {'ticker': 'SPCX', 'price': 139.05, 'quote_fresh': False}],
        'add_side_reads': {'rows': [{'ticker': 'SPCH', 'evidence': {
            'proxy_label': 'SPCX', 'proxy_prior_20d_high': '151.36001',
            'proxy_close': 138.68, 'prior_5d_low': 6.2},
        }]},
        'watch_levels': {'spch_trim_trigger': 6.9, 'spch_swap_cap_usd': 180,
                         'spch_proxy_price': 138.68},
    }
    ctx['trigger_prices'] = trigger_prices(ctx)
    assert {'price': '151.36001', 'source': 'add_side_reads.evidence.proxy_prior_20d_high'} in (
        ctx['trigger_prices']['SPCX'])
    assert check_next_trigger('下一触发：SPCH 跌破 6.9；SPCX 站上 151.36001', ctx) == []
    assert check_next_trigger('下一触发：SPCH 看 SPCX 站上 151.36001', ctx)
    assert check_next_trigger('下一触发：SPCH 站上 138.68', ctx)
    assert check_next_trigger('下一触发：SPCH 站上 180', ctx)
    assert check_next_trigger('下一触发：SPCX 站上 140', ctx)
    assert check_next_trigger('下一触发：SPCX 站上 151.36', ctx)


def test_currency_suffix_can_qualify_a_price_but_not_a_cash_trigger():
    from clawock.harness.intraday_postflight import check_next_trigger
    from clawock.harness.intraday_trigger_prices import trigger_prices

    ctx = {
        'full_holdings': [{'ticker': '07709', 'price': 12.66}],
        'watch_levels': {'07709_day_low_hkd': 11.26, '07709_cash_trigger_hkd': 10.5},
    }
    ctx['trigger_prices'] = trigger_prices(ctx)
    assert check_next_trigger('下一触发：07709 跌破 11.26', ctx) == []
    assert check_next_trigger('下一触发：07709 跌破 10.5', ctx)
