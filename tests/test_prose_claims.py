import json

import pytest

from clawock import prose_claims
from clawock.decision import brief_prose
from clawock.harness import brief_versions
from clawock.harness._watchdog_common import telegram_with_receipt
from clawock.harness.report import categorize, prepare_report


def test_exact_paths_keep_subject_measure_and_capture_time_together():
    ctx = {
        'holdings': {'00100': {'ticker': '00100', 'shares': 10},
                     '00700': {'ticker': '00700', 'shares': 30}},
        'live_information': {'items': [{'title': '公告', 'source': 'HKEXnews',
                                        'capturedAt': '2026-11-27T10:32:00+08:00'}]},
        'session_review': {'status': 'partial'},
    }
    renderer = prose_claims.ClaimRenderer(ctx)
    body = renderer.render(
        '[[/ctx/holdings/00100/ticker]]现持[[/ctx/holdings/00100/shares]]。'
        '[[/ctx/live_information/items/0|cite]]。'
        '本档资讯[[/ctx/session_review/status|status]]，'
        '共[[/ctx/live_information/items|count]]条。', '报告')
    assert body == '00100现持10 股。《公告》（HKEXnews，采集 2026-11-27T10:32:00+08:00）。本档资讯部分可用，共1条。'
    assert not renderer.issues
    renderer.render('现持30股，较另一期多十股。', '报告')
    renderer.render('现持[[/ctx/holdings/00100/size]]。', '报告')
    assert len(renderer.issues) == 1 and '本代没有' in renderer.issues[0]
    assert any('未绑定读数' in note for note in renderer.advisories)


def test_structured_trigger_holds_exact_owner_and_only_current_may_anchor_forecast():
    ctx = {'trigger_prices': {'00100': [{'price': '10.20', 'current': True}],
                              '00700': [{'price': '300.00', 'source': 'watch_levels'}]}}
    renderer = prose_claims.ClaimRenderer(ctx)
    prefix = '下一触发：'
    assert renderer.triggers(
        prefix + '[[/ctx/trigger_prices/00100/0|above=10.71]]；[[/ctx/trigger_prices/00700/0|below]]',
        prefix) == prefix + '00100 站上10.71；00700 跌破300.00'
    assert renderer.triggers(
        prefix + '[[/ctx/trigger_prices/00100/0|above=10.72]]；[[/ctx/trigger_prices/00700/0|below=299]]',
        prefix) == ''
    assert '±5%' in renderer.issues[0] and '同标的现价' in renderer.issues[1]


def test_new_report_uses_reference_gate_while_historical_report_can_still_be_read(tmp_path):
    ctx = {'raw_wechat_block': 'data', 'holdings': {'00700': {'shares': 30}}}
    draft = '▎情绪面\n指数还没有方向。\n▎技术面\n等收盘再确认。\n▎操作建议\n腾讯继续持有。'
    scoped = {**ctx, prose_claims.FIELD: prose_claims.VERSION}
    good, findings = prepare_report(scoped, draft + '持有[[/ctx/holdings/00700/shares]]。', tmp_path)
    assert '持有30 股' in good and categorize(findings) == 'pass'
    _, findings = prepare_report(scoped, draft + '持有[[/ctx/holdings/00700/missing]]。', tmp_path)
    assert categorize(findings) == 'fail'
    _, findings = prepare_report(ctx, draft + '持有30股。', tmp_path)
    assert categorize(findings) == 'pass'


def test_decision_sizing_is_local_to_each_plan_row_and_pinned_for_dsh():
    ctx = {'risk_guardrail': {'concentration_reviews': [{
        'ticker': 'RKLX', 'leg': 'US', 'currency': 'USD',
        'trim_inputs': {'shares': 100, 'value': 500, 'total': 1000,
                        'price': 5, 'lot_size': 1, 'target_pct': 35},
    }]}}
    plan = {'decisions': [
        {'ticker': 'RKLX', 'action': 'trim', 'size': {'shares': shares},
         'condition': {'type': 'price_above', 'price': 10},
         'rationale': '卖[[/decision/size/shares]]后占[[/decision/trim_at_trigger/post_trim_weight_pct]]'}
        for shares in (20, 60)
    ]}
    renderer = prose_claims.ClaimRenderer(ctx)
    resolved = brief_prose.render_plan(plan, renderer)
    assert not renderer.issues
    first, second = resolved['decisions']
    assert first['rationale'] == '卖20 股后占61.54%'
    assert second['rationale'] == '卖60 股后占44.44%'
    assert first['prose_claims']['trim'] == {'/decision/trim_at_trigger/post_trim_weight_pct': 61.54}


def test_delivery_proof_is_shared_and_artifact_proof_detects_rewrite(tmp_path):
    receipt = tmp_path / 'telegram.json'
    calls = []

    def send():
        calls.append('send')
        return True, ''

    assert telegram_with_receipt(receipt, send, sender='watchdog')[0]
    assert telegram_with_receipt(receipt, send, sender='postflight')[0]
    assert calls == ['send']
    assert json.loads(receipt.read_text())['sender'] == 'watchdog'
    day = '2026-11-27'
    memory = tmp_path / 'memory'
    (memory / '.tmp').mkdir(parents=True)
    for name in (f'{day}-pre-open.md', f'{day}-plan.json', f'.tmp/brief-card-{day}.txt'):
        (memory / name).write_text('approved')
    brief_versions.record_artifacts(tmp_path, day, 'generation-id')
    assert brief_versions.artifacts_verified(tmp_path, day)
    (memory / f'{day}-plan.json').write_text('another plan')
    assert not brief_versions.artifacts_verified(tmp_path, day)


def test_structured_sector_scan_keeps_grouped_context_and_audited_commentary(tmp_path):
    from clawock.harness.brief_sidecars import sector_scan

    peers = [
        {'ticker': 'C', 'pct_1d': 5, 'quote_source': 'feed'},
        {'ticker': 'D', 'pct_1d': -2},
        {'ticker': 'E', 'pct_1d': 2},
    ]
    common = {'theme': '太空', 'region': 'us', 'self_session': '2026-11-27',
              'listed_peers': peers}
    ctx = {'generation_id': 'current', 'peer_scan': {
        'A': {**common, 'self_pct_1d': 4},
        'B': {**common, 'theme': '卫星', 'self_pct_1d': 1},
    }}
    draft = tmp_path / 'draft.json'
    draft.write_text(json.dumps({
        'context_generation_id': 'current',
        'attribution': {'A': '受板块带动'},
        'themes': {'B': '太空'},
        'catalysts': {'C': '来自[[/ctx/peer_scan/A/listed_peers/0/quote_source]]',
                      'D': '来自[[/ctx/peer_scan/D/missing]]', 'UNSEEN': '未知'},
    }))
    renderer = prose_claims.ClaimRenderer(ctx)
    scan = sector_scan(ctx, draft, renderer, narrative='板块走强')
    assert scan['narrative'] == '板块走强'
    [group] = scan['sectors']
    assert group['tickers_in_book'] == ['A', 'B']
    assert group['self'][0]['rank_text'] == '第 2/4'
    assert group['self'][0]['attribution'] == '受板块带动'
    assert group['top_movers'][0]['catalyst'] == '来自feed'
    assert group['top_movers'][0]['pct'] == 5
    assert not any('catalyst' in row for row in group['top_movers'][1:])
    assert renderer.issues
    stale = sector_scan({**ctx, 'generation_id': 'new'}, draft, renderer)
    assert stale['sectors'][0]['self'][0]['attribution'] is None
    assert not any('catalyst' in row for row in stale['sectors'][0]['top_movers'])


def test_repeated_readings_and_stock_phrases_are_advisory_for_a_report(tmp_path):
    ctx = {
        prose_claims.FIELD: prose_claims.VERSION,
        'raw_wechat_block': '程序生成的行情',
        'holdings': {'07709': {'ticker': '07709', 'current_price': 11.39,
                              'today_change_pct': 5.46, 'shares': 200}},
    }
    base = '▎情绪面\n韩国那边还在跌。\n▎技术面\n'
    closing = '\n▎操作建议\n我会等港股开出来看看。'
    price = '[[/ctx/holdings/07709/current_price]]'
    changed = '[[/ctx/holdings/07709/today_change_pct]]'
    shares = '[[/ctx/holdings/07709/shares]]'
    _, issues = prepare_report(ctx, base + f'业内认为，{changed}，{shares}，{price}。'
                                f'再看看支撑能不能守住{price}。' + closing, tmp_path)
    assert len(issues) == 1 and categorize(issues) == 'warn'
    assert '一句里连报多项读数' in issues[0]
    assert '重复引用同一数值字段' in issues[0]
    assert '归因没说是谁' in issues[0]

    body, issues = prepare_report(ctx, base + f'港股上一场还涨了 {changed}。' + closing, tmp_path)
    assert '涨了 5.46%' in body
    assert not issues


def test_plan_invalidation_prose_resolves_before_reaching_decision_trace():
    renderer = prose_claims.ClaimRenderer({'watch': {'price': 130.87}})
    plan = {'decisions': [{'ticker': '07709', 'condition': {'type': 'open'},
                          'size': {'shares': 200},
                          'thesis_invalidation': 'ADR 收回 [[/ctx/watch/price]] 就重新评估。'}]}
    row = brief_prose.render_plan(plan, renderer)['decisions'][0]
    assert row['thesis_invalidation'] == 'ADR 收回 130.87 就重新评估。'
    assert row['size'] == plan['decisions'][0]['size']
    assert not renderer.issues


def test_a_comma_cannot_detach_an_amount_from_the_liquidity_subject():
    renderer = prose_claims.ClaimRenderer({'market': 'hk'})
    renderer.render('南向净买入，45 亿港元。', '判断')
    assert any('外部市场读数' in issue for issue in renderer.issues)



def test_trigger_price_references_use_the_same_finite_gate_in_prose():
    ctx = {'trigger_prices': {'HSTECH': [{'price': '3367.15'}, {'price': '-1'},
                                        {'price': 'Infinity'}]},
           'other': {'price': '3367.15'}}
    renderer = prose_claims.ClaimRenderer(ctx)
    assert renderer.render('复核 [[/ctx/trigger_prices/HSTECH/0/price]]', '盘中判断') == '复核 3367.15'
    assert renderer.triggers('下一触发：[[/ctx/trigger_prices/HSTECH/0|below]]', '下一触发：') == '下一触发：HSTECH 跌破3367.15'
    assert not renderer.issues
    for row in (1, 2):
        assert renderer.render(f'[[/ctx/trigger_prices/HSTECH/{row}/price]]', '盘中判断') != str(ctx['trigger_prices']['HSTECH'][row]['price'])
        assert '触发位缺有效价格' in renderer.issues[-1]
    renderer.render('[[/ctx/other/price]]', '盘中判断')
    assert '缺有限数值' in renderer.issues[-1]


def test_next_trigger_errors_name_the_offending_item():
    ctx = {'trigger_prices': {}}
    renderer = prose_claims.ClaimRenderer(ctx)
    renderer.triggers('下一触发：跌破 7.2；[[/ctx/trigger_prices/00100/0|below]]', '下一触发：')
    # Both items are broken and both are named, each in its own message.
    assert len(renderer.issues) == 2
    assert '（当前项：跌破 7.2）' in renderer.issues[0]
    assert '（当前项：[[/ctx/trigger_prices/00100/0|below]]）' in renderer.issues[1]
    # Two broken items stay two distinct, named findings (2026-12-02 01:33 had
    # four identical item-less copies and the patch then made a fifth).
    renderer = prose_claims.ClaimRenderer(ctx)
    renderer.triggers('下一触发：跌破 7.2；站上 8.0', '下一触发：')
    assert len(renderer.issues) == 2
    assert renderer.issues[0] != renderer.issues[1]
    assert '（当前项：跌破 7.2）' in renderer.issues[0]
    assert '（当前项：站上 8.0）' in renderer.issues[1]


def test_external_market_reading_error_quotes_the_clause():
    renderer = prose_claims.ClaimRenderer({'market': 'hk'})
    renderer.render('银行同业拆息 4.5%。', '报告')
    assert any('外部市场读数' in issue and '（原句：' in issue for issue in renderer.issues)


def test_broken_reference_syntax_names_the_fragment():
    renderer = prose_claims.ClaimRenderer({})
    renderer.render('等确认。[[/ctx/holdings/00100/shares 继续观察。', '报告')
    assert any('引用格式不完整' in issue and '片段' in issue for issue in renderer.issues)


def test_invalid_brief_reference_suggests_resolvable_same_generation_path():
    context = {'risk_metrics': {
        'correlation': {'diversification_ratio': 1.25},
        'other': {'diversification_ratio': None},
    }}
    renderer = prose_claims.ClaimRenderer(context)
    renderer.render('[[/ctx/risk_metrics/diversification_ratio]]', 'judgment narrative.bear')
    issue, = renderer.issues
    suggestion = '[[/ctx/risk_metrics/correlation/diversification_ratio]]'
    assert suggestion in issue
    assert '/other/' not in issue
    assert renderer.render(suggestion, 'judgment narrative.bear') == '组合 分散比为 1.25。'


@pytest.mark.parametrize('draft', [
    '涨幅 -[[/ctx/pct_1d]]', '今日 −[[/ctx/pct_1d]]', '今日负[[/ctx/pct_1d]]',
    '涨幅 +[[/ctx/pct_1d]]', '跌 [[/ctx/pct_1d]]', '涨 [[/ctx/negative_pct]]',
    '幅度 [[/ctx/pct_1d]] 个百分点', '幅度 [[/ctx/pct_1d]]%%',
    '市值 [[/ctx/market_value_hkd]] 万', '持仓 [[/ctx/shares]]股',
    '净卖出 [[/ctx/net_flow_hkd]]', '净流入 [[/ctx/net_outflow_hkd]]',
])
def test_measurement_cannot_be_resigned_rescaled_or_relabelled(draft):
    renderer = prose_claims.ClaimRenderer({
        'pct_1d': 5.0, 'negative_pct': -5.0, 'market_value_hkd': 10000.0,
        'shares': 1000, 'net_flow_hkd': 2500.0, 'net_outflow_hkd': -2500.0,
    })
    renderer.render(draft, '盘中判断')
    assert len(renderer.issues) == 1 and prose_claims.ISSUE in renderer.issues[0]


@pytest.mark.parametrize('draft, expected', [
    ('涨 [[/ctx/pct_1d]]%', '涨 5.0%'),
    ('跌 [[/ctx/pct_1d]]', '跌 -5.0%'),
    ('- [[/ctx/pct_1d]]', '- 本期 当日涨跌幅为 5.0%。'),
    ('共[[/ctx/items|count]]条', '共1条'),
    ('回报 [[/ctx/pct_1d]]\n百日另记', '回报 5.0%\n百日另记'),
])
def test_measurement_allows_matching_direction_and_existing_formats(draft, expected):
    reading = -5.0 if draft.startswith('跌') else 5.0
    renderer = prose_claims.ClaimRenderer({'pct_1d': reading, 'items': [{}]})
    assert renderer.render(draft, '盘中判断') == expected
    assert not renderer.issues


def test_claim_renderer_flags_duplicated_ticker_and_suggests_slash_or_status_fixes():
    ctx = {
        'anomalies': [{'ticker': '00100'}],
        'peer_scan': {'00100': {'top_3': [{'ticker': '00100', 'pct_1d': 9.59}]}},
        'mover_news': {'tickers': {'00100': {'status': 'no_recent_filing'}}},
        'information': {'live': {'00100': [{'title': '新模型发布', 'published_at': '2026-12-07 12:01', 'publisher': '经济参考报'}]}},
    }
    r1 = prose_claims.ClaimRenderer(ctx)
    r1.render('今日唯一异动是 00100[[/ctx/anomalies/0/ticker]]。', '报告')
    assert any('引用本身会展开为 00100' in m and '[[/ctx/anomalies/0/ticker]]' in m for m in r1.issues)

    r2 = prose_claims.ClaimRenderer(ctx)
    assert r2.render('今日唯一异动是 [[/ctx/anomalies/0/ticker]]。', '报告') == '今日唯一异动是 00100。'
    assert not r2.issues

    r3 = prose_claims.ClaimRenderer(ctx)
    r3.render('领涨 [[/ctx/peer_scan/00100/top_3/0|pct_1d]]', '报告')
    assert any('未知显示方式；数值字段请用斜杠：[[/ctx/peer_scan/00100/top_3/0/pct_1d]]' in m for m in r3.issues)

    r4 = prose_claims.ClaimRenderer(ctx)
    r4.render('公告 [[/ctx/mover_news/tickers/00100/status]]', '报告')
    assert any('缺有限数值；状态字段请用 [[/ctx/mover_news/tickers/00100/status|status]]' in m for m in r4.issues)

    r5 = prose_claims.ClaimRenderer(ctx)
    r5.render('消息 [[/ctx/information/live/00100/0|cite|cite]]', '盘中判断')
    assert any('未知显示方式；请改为 [[/ctx/information/live/00100/0|cite]]' in m for m in r5.issues)


def test_mover_news_status_registry_matches_both_producers_without_dead_entries():
    import ast
    from pathlib import Path

    from clawock.market_data import mover_evidence, primary_disclosures

    def producer_statuses(module):
        tree = ast.parse(Path(module.__file__).read_text(encoding='utf-8'))
        values = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name) and isinstance(node.value, ast.Dict):
                    for key, value in zip(node.value.keys, node.value.values):
                        if (isinstance(key, ast.Constant) and key.value == 'status'
                                and isinstance(value, ast.Constant)
                                and isinstance(value.value, str)):
                            values.add(value.value)
                if (isinstance(target, ast.Subscript)
                        and isinstance(target.slice, ast.Constant)
                        and target.slice.value == 'status'
                        and isinstance(node.value, ast.Constant)
                        and isinstance(node.value.value, str)):
                    values.add(node.value.value)
        return values

    produced = producer_statuses(mover_evidence) | producer_statuses(primary_disclosures)
    registry = prose_claims._SPECIAL_DISPLAYS[
        ('mover_news', 'tickers', '*', 'status')
    ]
    assert produced == set(registry), (
        f'producer values {sorted(produced)} != registry {sorted(registry)}'
    )
    for status in sorted(produced):
        ctx = {'market': 'hk', 'mover_news': {'tickers': {'00100': {'status': status}}}}
        renderer = prose_claims.ClaimRenderer(ctx)
        body = renderer.render(
            '公告 [[/ctx/mover_news/tickers/00100/status|status]]', '报告'
        )
        assert not renderer.issues, status
        assert body == '公告 ' + registry[status], status
        assert prose_claims.status_display(ctx, '/ctx/mover_news/tickers/00100/status')
    missing = {'market': 'hk', 'mover_news': {'tickers': {'00100': {'status': 'future_state'}}}}
    assert prose_claims.status_display(missing, '/ctx/mover_news/tickers/00100/status') is None
    renderer = prose_claims.ClaimRenderer(missing)
    body = renderer.render(
        '公告 [[/ctx/mover_news/tickers/00100/status|status]]，后续判断保留。', '报告'
    )
    assert body == '公告 状态未登记，后续判断保留。'
    assert not renderer.issues


@pytest.mark.parametrize('token', [
    '[[/ctx/mover_news/tickers/00100/status]]',
    '[[/ctx/mover_news/tickers/00100/status|status]]',
])
def test_unregistered_status_token_renders_readable_fallback(token):
    ctx = {'market': 'hk', 'mover_news': {'tickers': {'00100': {'status': 'future_state'}}}}
    renderer = prose_claims.ClaimRenderer(ctx)
    body = renderer.render(f'公告{token}，后续判断保留。', '报告')
    assert body == '公告状态未登记，后续判断保留。'
    assert not renderer.issues


def test_unregistered_generic_status_value_renders_readable_fallback():
    ctx = {'market': 'hk', 'session_review': {'status': 'future_state'}}
    renderer = prose_claims.ClaimRenderer(ctx)
    body = renderer.render(
        '本档资讯[[/ctx/session_review/status|status]]，其余照旧。', '报告'
    )
    assert body == '本档资讯状态未登记，其余照旧。'
    assert not renderer.issues
