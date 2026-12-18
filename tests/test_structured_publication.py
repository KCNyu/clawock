"""Contract v2 holds for both direct references and writer catalogs."""
import json

import pytest

from clawock import prose_claims as claims, research_records
from clawock.harness import intraday_postflight, report, validation
from clawock.reporting import evidence, intraday


def packet():
    return {claims.FIELD: claims.VERSION, 'market': 'us', 'date': '2026-12-18', 'context_id': 'gen',
            'holding_policies': {'SPCH': {'forbid_reduce_advice': True}},
            'full_holdings': [dict(ticker='SPCH', price=12, pct_1d=-3.77)]}


def test_neutral_intraday_has_independent_receipt(tmp_path):
    ctx = packet()
    ctx['trigger_prices'] = {'SPCH': [{'price': 12}]}
    token = claims.report_facts(ctx)['full_holdings.0.snapshot']['token']
    text = '▎我的看法\n' + token + '\n同业同步回落，个股归因尚需验证。'
    text += '\n下一触发：[[/ctx/trigger_prices/SPCH/0|above]]'
    _, rendered, issues, _ = intraday_postflight.prepare_prose(ctx, text, tmp_path)
    assert not validation.split_advisory(issues)[0]
    assert 'SPCH' in rendered
    for bad in ('SPCH 立即减仓', 'SPCH 触发止损', 'SPCH 未触发止损', 'SPCH 策略冲突', 'SPCH'):
        for source in (text.replace(token, bad), text + '\n' + bad, text.replace(token, token + bad)):
            _, _, issues, _ = intraday_postflight.prepare_prose(ctx, source, tmp_path)
            assert intraday_postflight.categorize(issues) == 'fail'
    for altered in (token[:-4] + 'xx]]', token):
        renderer = claims.ClaimRenderer({**ctx, 'context_id': 'other'} if altered == token else ctx)
        renderer.render(altered, 'test')
        assert renderer.blocking_issues


@pytest.mark.parametrize('narrative', [False, True])
def test_both_modes_enforce_measurements(tmp_path, narrative):
    for raw in ['净流入二十三亿港元', '胜率 0.54', '减到 200 股', '每月 2%', '止损 20 美元']:
        _, issues = report.prepare_report(packet(), raw, tmp_path, narrative=narrative)
        assert any('未绑定' in issue for issue in issues)


def test_research_revalidates_direct_refs():
    ctx = dict(packet(), index_direction={'ndx_pct': -1.5})
    reading = dict(field='index_direction/ndx_pct', session=ctx['date'], value_pct=-1.5)
    row = dict(title='本场指数', publisher='Reuters', url='https://example.org/item', published_at=ctx['date'])
    for data in [{}, {'readings': [reading]}, {'readings': []},
                 *[{'readings': [{**reading, **change}]} for change in (
                     dict(field='index_direction/dji_pct'), dict(session='2026-12-17'),
                     dict(value_pct=True), dict(value_pct=float('nan')), dict(value_pct=1.5))]]:
        ctx['research'] = research_records.normalise({'demo': {**row, **data}})
        valid = data in ({'readings': [reading]}, {'readings': []})
        assert ('research.demo' in evidence.build_catalog(ctx)) == valid
        renderer = claims.ClaimRenderer(ctx)
        renderer.render('[[/ctx/research/demo|cite]]', 'research')
        assert bool(renderer.blocking_issues) != valid


def test_rate_owner_and_basis():
    ctx = dict(packet(), reflections={'SPCH': {'n': 5, 'win_rate': 0.4}})
    token = claims.report_facts(ctx)['reflections.SPCH.snapshot']['token']
    renderer = claims.ClaimRenderer(ctx)
    assert '40.00%' in renderer.render(token, 'review')
    assert not renderer.blocking_issues
    for bad in ('[[/ctx/reflections/SPCH/n]]', '其他样本' + token):
        renderer = claims.ClaimRenderer(ctx)
        renderer.render(bad, 'review')
        assert renderer.blocking_issues
    facts = {'ticker': 'SPCH', 'trim_at_mark': {'remaining_shares_at_review_line': 4}}
    token = '[[/decision/trim_at_mark/remaining_shares_at_review_line]]'
    renderer = claims.ClaimRenderer(ctx)
    assert '现价到复查线剩余股数' in renderer.render(token, 'plan', decision=facts)
    assert not renderer.blocking_issues
    renderer.render('已卖出' + token, 'plan', decision=facts)
    assert renderer.blocking_issues


def test_signal_boolean_cannot_be_overridden():
    with pytest.raises(ValueError, match='ambiguous'):
        intraday._draft('{"prose":"x","new_signal_claim":false,"new_signal_claim":true,"sidecar":{}}')
    with pytest.raises(ValueError):
        intraday._draft(json.dumps(dict(prose='x', new_signal_claim=1, sidecar={})))


def test_revision_uses_receipt_location_even_if_message_mentions_another_code():
    from clawock.harness import pipeline

    ctx = packet()
    ctx['full_holdings'].append(dict(ticker='ABC', price=10, pct_1d=0))
    text = 'ABC\nSPCH context_generation_id ABC 下一触发\nSPCH'
    issues = validation.check_plan_consistency(text, ctx)
    rows = json.loads(json.dumps(validation.revision_issues(issues)))
    findings = pipeline.findings(rows, 'revise', 'report')
    result, = pipeline._enrich_prose_issues(findings, text, ctx)
    assert result['code'] == 'missing_declaration'
    assert result['locations'] == [{'line': n, 'ticker': 'SPCH'} for n in (2, 3)]
    assert 'full_holdings.0.snapshot' in result['line_choices']
    assert 'full_holdings.1.snapshot' not in result['line_choices']


def test_leverage_fact_binds_leg_and_underlying():
    ctx = dict(packet(), leverage_legs=[dict(ticker='SPCH', underlying='SPCX', multiple=2)])
    item = validation.line_catalog(ctx)['leverage_legs.0.snapshot']
    assert item['display'] == 'SPCH 跟踪 SPCX，杠杆 2 倍'
    renderer = claims.ClaimRenderer(ctx)
    assert renderer.render(item['token'], 'test') == item['display']
    assert not renderer.blocking_issues
    ctx['leverage_legs'][0]['underlying'] = 'OTHER'
    renderer = claims.ClaimRenderer(ctx)
    renderer.render(item['token'], 'test')
    assert renderer.blocking_issues


def test_drag_is_bound_to_measured_owner_and_period():
    row = dict(ticker='XYZ', chop_drag_pct_per_month=1.5)
    ctx = dict(packet(), breakeven_math=dict(rows=[row], priced_chop_drag_sum_pct_per_month=1.5))
    item = '[[/ctx/breakeven_math/rows/0/chop_drag_pct_per_month]]'
    total = '[[/ctx/breakeven_math/priced_chop_drag_sum_pct_per_month]]'
    renderer = claims.ClaimRenderer(ctx)
    assert 'XYZ 每月' in renderer.render(item, 'row', ticker='XYZ')
    assert '算术和' in renderer.render(total, 'portfolio')
    assert not renderer.blocking_issues
    for raw, ticker in [(item, 'OTHER'), ('当日' + item, 'XYZ'), (total, 'XYZ')]:
        renderer = claims.ClaimRenderer(ctx)
        renderer.render(raw, 'invalid', ticker=ticker)
        assert renderer.blocking_issues and not renderer.resolved_tokens
    row['vol_unavailable_reason'] = 'no data'
    for raw in (item, total):
        renderer = claims.ClaimRenderer(ctx)
        renderer.render(raw, 'unavailable')
        assert renderer.blocking_issues


@pytest.mark.parametrize('generation', ['old', 'gen'])
def test_direct_brief_render_verifies_both_drafts(tmp_path, generation):
    from clawock.harness.brief_render import render_from_workspace

    ctx = dict(packet(), generation_id='gen')
    plan = dict(context_generation_id=generation, decisions=[])
    judgment = dict(context_generation_id='gen', narrative={'lede': '胜率 99.9%'})
    issues, body = render_from_workspace(tmp_path, ctx['date'], context=ctx, plan=plan, judgment=judgment)
    expected = '跨代' if generation == 'old' else '未绑定'
    assert body is None and any(expected in issue for issue in issues)
