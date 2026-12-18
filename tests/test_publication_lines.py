"""End-to-end invariants shared by report, intraday and independent review."""
import json

import pytest

from clawock import prose_claims
from clawock.harness import intraday_postflight, pipeline, report, validation
from clawock.reporting import brief, evidence
from ops.audit.report_actions import inspect_packet


def packet():
    return {
        'market': 'hk', 'context_id': 'a', 'prose_claims_version': 1,
        'holdings': {'ABC': dict(ticker='ABC', current_price=18, today_change_pct=-1)},
        'strategy_checks': [dict(ticker='ABC', window='session', status='unavailable')],
        'decision_metrics': {'execution_by_kind': {
            'active': dict(followed=0, not_followed=7, unknown=1)}},
    }


@pytest.mark.parametrize('name', ['holdings.ABC.snapshot', 'strategy_checks.0.snapshot',
                                  'decision_metrics.execution_by_kind.active.snapshot'])
def test_one_catalog_from_writer_to_independent_review(tmp_path, name):
    ctx = packet()
    catalog = evidence.build_catalog(ctx)
    token = catalog[name]['token']
    assert token == prose_claims.line_catalog(ctx)[name]['token']
    assert '{{' + name + '}}' in brief.build_brief(ctx, catalog, market='hk', phase='open', budget=3400)
    (tmp_path / 'context.json').write_text(json.dumps(ctx))
    path = tmp_path / 'report-prose.md'
    path.write_text(token)
    row, = inspect_packet(path, {})
    assert row['declaration'] == name and row['receipts'] == [catalog[name]['display']]
    assert row['findings'] == ['review_pending']
    checked, = inspect_packet(path, {row['key']: [name]})
    assert checked['findings'] == []
    for source in [token + '立即减仓', '未触发' + token, token[:-4] + 'xx]]']:
        renderer = prose_claims.ClaimRenderer(ctx)
        renderer.render(source, 'test')
        assert report.categorize(renderer.issues) == 'fail'
        assert not renderer.action_lines
    ctx['context_id'] = 'b'
    stale = prose_claims.ClaimRenderer(ctx)
    stale.render(token, 'test')
    assert intraday_postflight.categorize(stale.issues) == 'fail'


def test_unavailable_policy_does_not_depend_on_the_predicate():
    ctx = packet()
    for text in ['ABC ◇', 'P0 unknown', 'ABC 未触发', 'ABC 止损', 'ABC 手写判断']:
        issues = validation.check_plan_consistency(text, ctx, intraday=True)
        assert intraday_postflight.categorize(issues) == 'fail'
        assert '策略证据不足' in issues[0]
    rows = pipeline._enrich_prose_issues([dict(message=issues[0])], text, ctx)
    assert 'strategy_checks.0.snapshot' in rows[0]['line_choices']
    assert rows[0]['fix'] == prose_claims.LINE_RULE
    ctx['strategy_checks'][0]['window'] = 'unknown'
    assert 'strategy_checks.0.snapshot' not in evidence.build_catalog(ctx)
    assert validation.check_plan_consistency('ABC', ctx)


def test_editorial_findings_cannot_block_or_grant_receipts():
    ctx = packet()
    renderer = prose_claims.ClaimRenderer(ctx)
    renderer.render('南向净买入 83 亿港元', 'test')
    issues = renderer.issues + validation.execution_count_issues('主动建议执行 127 次', ctx)
    blocking, advice = validation.split_advisory(issues)
    assert not blocking and len(advice) == 2 and not renderer.action_lines
    assert report.categorize(issues * 5) == 'warn'
    assert report.categorize(issues + validation.check_plan_consistency('ABC', ctx)) == 'fail'


def test_snapshot_revalidates_the_source_and_rejects_injected_labels():
    ctx = packet()
    token = prose_claims.line_catalog(ctx)['holdings.ABC.snapshot']['token']
    for change in [dict(current_price=17), dict(quote_fresh=False), dict(today_change_pct=True),
                   dict(ticker='ABC 未触发'), dict(current_price=float('nan'))]:
        changed = packet()
        changed['holdings']['ABC'].update(change)
        renderer = prose_claims.ClaimRenderer(changed)
        renderer.render(token, 'test')
        assert renderer.issues and not renderer.action_lines


def test_prepare_emits_same_line_contract_and_omits_carried_quotes():
    ctx = dict(packet(), raw_wechat_block='行情', title='报告', quote_coverage={'unrefreshed': ['ABC']})
    assert 'holdings.ABC.snapshot' not in prose_claims.line_catalog(ctx)
    for workflow in ('report', 'intraday'):
        authoring = pipeline.market_authoring(workflow, ctx)['authoring']
        for key, value in prose_claims.line_authoring(ctx).items():
            assert authoring[key] == value


def test_execution_count_binds_brief_generation():
    ctx = packet()
    ctx['generation_id'] = ctx.pop('context_id')
    token = prose_claims.report_facts(ctx)['decision_metrics.execution_by_kind.active.snapshot']['token']
    renderer = prose_claims.ClaimRenderer(ctx)
    assert '未执行 7 次' in renderer.render(token, 'test')
    assert not renderer.blocking_issues
    changed = prose_claims.ClaimRenderer(dict(ctx, generation_id='next'))
    changed.render(token, 'test')
    assert changed.blocking_issues
