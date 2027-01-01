"""Report and intraday declarations are generated only from live source rows."""
import hashlib
import json
from pathlib import Path

import pytest

from clawock import prose_claims
from clawock.decision.plans import plan_holds
from clawock.harness import intraday_postflight, report, validation
from clawock.reporting import brief, evidence, intraday


@pytest.fixture(params=[1, prose_claims.VERSION], autouse=True)
def publication_version(request, monkeypatch):
    monkeypatch.setitem(_contract, 'version', request.param)


_contract = {'version': 1}


def context():
    return {
        'context_id': 'generation', 'market': 'hk', 'date': '2026-12-18',
        'prose_claims_version': _contract['version'], 'raw_wechat_block': '行情', 'title': '报告',
        'plan_context': {'open': [
            dict(ticker='XYZ', action='cut', condition='price_below', condition_price=10,
                 shares=12, execution_status='unknown', decision_id='dec-test', driven_by='risk_rule'),
        ]},
        'risk_debts': [dict(type='hard_stop', targets=['XYZ'], breach_id='risk-test')],
    }


def resolve(ctx, token):
    renderer = prose_claims.ClaimRenderer(ctx, plan_holds=plan_holds(ctx['plan_context']))
    text = renderer.render(token, 'test')
    return text, renderer.issues


@pytest.mark.parametrize('kind', ['reduce', 'stop'])
def test_both_writers_bind_the_same_open_action(tmp_path, kind):
    ctx = context()
    catalog = evidence.build_catalog(ctx)
    name = 'plan_context.open.0.' + kind
    token, _ = evidence.render('{{' + name + '}}', catalog)
    assert '{{' + name + '}}' in '\n'.join(brief._plans(ctx, brief._Refs(catalog)))
    raw = json.dumps(dict(ctx, fields=[['market', 'hk']], slot='open')).encode()
    part = tmp_path / 'part'
    part.write_bytes(raw)
    receipt = dict(context_id=ctx['context_id'], context=dict(
        slot='open', authoring={}, reference_modes={}, reference_fields={},
        parts=[dict(path=part, sha256=hashlib.sha256(raw).hexdigest())]))
    prompt = intraday.prompt(Path(__file__).resolve().parents[1], receipt, ctx)
    assert token in prompt and '独占一行的 snapshot' in prompt
    result, issues = resolve(ctx, token)
    assert not issues and 'XYZ' in result and '减仓12股' in result and '≤10' in result
    assert ('硬止损已触发' in result) == (kind == 'stop')
    for invalid in ('否认' + token, token + '，立即清仓', token + 'a',
                    token.replace('0/ticker', '3/ticker'), token.replace(kind + '.', kind + '.a')):
        assert resolve(ctx, invalid)[1]
    for key, value in [('action', 'watch'), ('decision_id', 'other'), ('condition_price', 12),
                       ('ticker', 'OTHER'), ('execution_status', 'followed'), ('shares', 30)]:
        changed = context()
        changed['plan_context']['open'][0][key] = value
        assert resolve(changed, token)[1], key
    ctx['holding_policies'] = {'XYZ': {'forbid_reduce_advice': True}}
    assert name not in evidence.build_catalog(ctx)
    _, _, intraday_issues, _ = intraday_postflight.prepare_prose(ctx, '▎我的看法\n' + token, tmp_path)
    _, report_issues = report.prepare_report(ctx, '▎操作建议\n' + token, tmp_path)
    for findings, classify in ((intraday_issues, intraday_postflight.categorize),
                               (report_issues, report.categorize)):
        conflicts = [s for s in findings if '策略冲突' in s]
        assert conflicts and classify(conflicts) == 'fail'


def test_stop_needs_same_ticker_debt_and_cannot_deny_a_breach():
    ctx = context()
    catalog = evidence.build_catalog(ctx)
    token = catalog['plan_context.open.0.stop']['token']
    breach = catalog['risk_debts.0.targets.0.breach']['token']
    assert resolve(ctx, breach.replace('breach.', 'denied.'))[1]
    assert resolve(ctx, breach + '未触发')[1]
    for change in (dict(type='regime_delever'), dict(targets=['OTHER']), dict(breach_id='changed')):
        changed = context()
        changed['risk_debts'][0].update(change)
        assert resolve(changed, token)[1]
    ctx['risk_debts'] = []
    assert resolve(ctx, token)[1] and resolve(ctx, breach)[1]


def test_only_exact_bound_lines_skip_the_legacy_guard(monkeypatch):
    ctx = context()
    ctx['plan_context']['open'][0]['action'] = 'watch'
    token = evidence.build_catalog(ctx)['plan_context.open.0.hold']['token']
    renderer = prose_claims.ClaimRenderer(ctx, plan_holds={'XYZ'})
    text = renderer.render(token, 'test')
    assert not renderer.issues
    assert validation.check_plan_consistency(text + '\nXYZ 立即减仓', ctx, action_lines=renderer.action_lines)
    monkeypatch.setattr(validation, 'is_reduce_directive', lambda *a, **kw: pytest.fail('prose gate'), raising=False)
    assert not validation.check_plan_consistency(text, ctx, action_lines=renderer.action_lines)


@pytest.mark.parametrize('text', [
    '当前计划为维持现有杠杆仓，并继续盯住止损线', '继续盯紧止损位，等待纪律触发',
    '继续观察硬止损状态与账户处置选择', '留意硬止损确认', '继续留意止损线',
    '继续等硬止损确认', '继续等待止损确认', '继续跟踪止损线', '继续监控止损线', '继续等待确认止损状态', '继续在观察止损状态',
])
def test_observation_is_not_an_action(text):
    from action_examples import declared
    ctx = {'plan_context': {'open': [dict(ticker='07226', action='watch')]}}
    assert not declared('07226：' + text, ctx, 'plan_context.open.0.hold')
    for action in ('并立即止损', '并减仓', '，必须执行硬止损', '，建议减半'):
        assert validation.check_plan_consistency('07226：' + text + action, ctx)


@pytest.mark.parametrize('text', [
    '建议按止损线卖出', '继续按止损线卖出', '必须按止损位卖出',
    '立即按止损位卖出', '执行硬止损', '建议执行止损线', '继续按止损状态卖出',
])
def test_level_cannot_hide_a_following_predicate(text):
    assert validation.check_plan_consistency('XYZ ' + text, context())


def test_uncovered_lines_and_replayed_displays_are_blocked():
    ctx = context()
    renderer = prose_claims.ClaimRenderer(ctx)
    token = evidence.build_catalog(ctx)['plan_context.open.0.stop']['token']
    text = renderer.render(token, 'test')
    for line in (text, 'XYZ 🧪', 'XYZ', 'XYZ hold', 'XYZ 任意内容'):
        assert validation.check_plan_consistency(text + '\n' + line, ctx, action_lines=renderer.action_lines)
    assert resolve(ctx, '[[/ctx/risk_debts/0/targets/0|breach]]')[1]
    assert resolve(dict(ctx, context_id='next'), token)[1]


def test_fact_line_does_not_authorize_a_predicate():
    ctx = context()
    renderer = prose_claims.ClaimRenderer(ctx)
    token = '[[/ctx/plan_context/open/0/ticker]]'
    line = renderer.render(token, 'test')
    assert line == 'XYZ' and not renderer.issues
    assert not validation.check_plan_consistency(line, ctx, action_lines=renderer.action_lines)
    mixed = renderer.render(token + ' 任意谓词', 'test')
    assert validation.check_plan_consistency(mixed, ctx, action_lines=renderer.action_lines)


def test_offline_review_is_independent_of_subject_matching(tmp_path):
    from ops.audit.report_actions import inspect_packet

    ctx = context()
    (tmp_path / 'context.json').write_text(json.dumps(ctx))
    path = tmp_path / 'report-prose.md'
    path.write_text('立即执行\nXYZ\n[[/ctx/plan_context/open/0/ticker|stop.bad]]')
    rows = list(inspect_packet(path, {}))
    assert len(rows) == 3 and all('review_pending' in row['findings'] for row in rows)
    reviews = {rows[0]['key']: ['plan_context.open.0.stop'], rows[1]['key']: ['denied']}
    first, second, third = inspect_packet(path, reviews)
    assert first['findings'] == ['undeclared_action']
    assert second['findings'] == ['unbound_mention', 'ledger_conflict', 'undeclared_action']
    assert 'invalid_reference' in third['findings']
    assert 'invalid_declaration' in third['findings']


def test_unbound_lines_keep_code_boundaries_aliases_and_receipt_multiplicity():
    ctx = {'holding_policies': {code: {'forbid_reduce_advice': True}
                                for code in ('00700', '07226', 'QQQ', 'BRK.B', '00000')}}
    lines = ['TQQQ 1700 107226 BRKxB', 'HK:７００', '７００.hk', '７２２６', 'QQQ', 'QQQ',
             'BRK.B ０００００', '00700']
    assert list(validation.unbound_action_lines('\n'.join(lines), ctx, ['QQQ'])) == [
        (2, '00700', lines[1]), (3, '00700', lines[2]), (4, '07226', lines[3]),
        (6, 'QQQ', lines[5]), (7, '00000', lines[6]), (7, 'BRK.B', lines[6]),
        (8, '00700', lines[7]),
    ]


def test_report_snapshot_lines_are_generation_bound_and_cannot_carry_instructions(tmp_path):
    ctx = context()
    ctx['peer_scan'] = {'XYZ': dict(rank=2, rank_size=3, top_3=[
        dict(ticker='ABC', pct_1d=1.1), dict(ticker='XYZ', pct_1d=-1)])}
    ctx['risk_followups'] = {'rows': [
        dict(ticker='XYZ', type=kind, review_at='2027-01-14', recurrence_count=i,
             days_open=10, breach_id=f'risk-{i}') for i, kind in enumerate(['hard_stop', 'regime_delever'], 1)]}
    cat = evidence.build_catalog(ctx)
    lines = brief._protected_lines(ctx, cat)
    assert '{{plan_context.open.0.stop}}' in lines and '{{plan_context.open.0.reduce}}' not in lines
    assert '{{peer_scan.XYZ.snapshot}}' in lines
    assert '{{risk_followups.rows.0.snapshot}}' in lines and '{{risk_followups.rows.1.snapshot}}' in lines
    source = '\n'.join(['▎情绪面', '{{peer_scan.XYZ.snapshot}}', '同业走势分化。',
                        '▎技术面', '尚需确认趋势。', '▎操作建议', '{{plan_context.open.0.stop}}',
                        '执行前核对账户。', '▎风险提示', '{{risk_debts.0.targets.0.breach}}',
                        '{{risk_followups.rows.0.snapshot}}', '{{risk_followups.rows.1.snapshot}}',
                        '复查安排仍有效。'])
    draft, _ = evidence.render(source, cat)
    body, issues = report.prepare_report(ctx, draft, tmp_path)
    assert report.categorize(issues) == 'pass', issues
    assert 'XYZ 同业排名 2/3，前2名：ABC +1.1%、XYZ -1%' in body
    row, = (line for line in body.splitlines() if line.startswith('| XYZ |'))
    for risk, count in (("硬止损", 1), ("降杠杆", 2)):
        assert f"{risk} · 已挂账 10 天 · 2027-01-14 复查 · 累计 {count} 次" in row
    assert '[[' not in body and '{{' not in body
    for name in ('peer_scan.XYZ.snapshot', 'risk_followups.rows.0.snapshot',
                 'plan_context.open.0.stop', 'risk_debts.0.targets.0.breach'):
        token = cat[name]['token']
        assert resolve(dict(ctx, context_id='next'), token)[1]
        for edited in ('- **XYZ**：' + token, token + '立即减仓', token + '立即止损',
                       token + '硬止损未触发', token + '\nXYZ 立即减仓'):
            _, issues = report.prepare_report(ctx, draft.replace(token, edited), tmp_path)
            assert report.categorize(issues) == 'fail', edited
    ctx['peer_scan']['XYZ']['rank'] = 1
    ctx['risk_followups']['rows'][0]['breach_id'] = 'other'
    for name in ('peer_scan.XYZ.snapshot', 'risk_followups.rows.0.snapshot'):
        assert resolve(ctx, cat[name]['token'])[1]
    ctx['peer_scan']['XYZ']['top_3'][0]['ticker'] = 'ABC 立即卖出'
    ctx['risk_followups']['rows'][0]['review_at'] = '2027-01-14 未触发'
    assert 'peer_scan.XYZ.snapshot' not in evidence.build_catalog(ctx)
    assert 'risk_followups.rows.0.snapshot' not in evidence.build_catalog(ctx)


def test_revision_points_to_remaining_lines_and_preserves_declaration():
    from clawock.harness import chat_card, pipeline

    ctx = context()
    issues = validation.check_plan_consistency('XYZ 观察\n市场\nXYZ\nXYZ', ctx)
    assert '另查第3、4行' in issues[0]
    token = evidence.build_catalog(ctx)['plan_context.open.0.stop']['token']
    source = '- **XYZ**：' + token
    _, errors = resolve(ctx, source)
    issue = dict(message=errors[0], reference='/ctx/plan_context/open/0/ticker')
    enriched = pipeline._enrich_prose_issues([issue], source, ctx)
    assert '保留本代整行令牌' in enriched[0]['fix']
    assert '未取到' not in enriched[0]['fix']
    assert chat_card.prose_markdown('▎情绪面\n\n- - **市场**：分化。\n• - 观察。') == (
        '**情绪面**\n- **市场**：分化。\n- 观察。')


def test_followup_outside_action_scope_still_offers_the_whole_line():
    ctx = context()
    ctx['risk_followups'] = {'rows': [
        dict(ticker='ABC', type=kind, review_at='2027-01-14', recurrence_count=count,
             days_open=10, breach_id=f'risk-{count}')
        for kind, count in [('hard_stop', 1), ('regime_delever', 6)]
    ]}
    assert 'ABC' not in validation.action_scope(ctx)
    catalog = evidence.build_catalog(ctx)
    material = brief.build_brief(ctx, catalog, market='us', phase='close', budget=3200)
    for index, count in enumerate([1, 6]):
        name = f'risk_followups.rows.{index}.snapshot'
        assert '{{' + name + '}}' in material and f'累计 {count} 次' not in material
        token, _ = evidence.render('{{' + name + '}}', catalog)
        display, issues = resolve(ctx, token)
        assert not issues and f'累计 {count} 次' in display
    assert '硬止损' in material and '降杠杆' in material


def test_incomplete_followup_only_offers_available_fields():
    ctx = context()
    ctx['risk_followups'] = {'rows': [
        dict(ticker='ABC', type='hard_stop', review_at='2027-01-14', recurrence_count=6)
    ]}
    material = '\n'.join(brief._risks(ctx, brief._Refs(evidence.build_catalog(ctx))))
    assert '{{risk_followups.rows.0.review_at}}' in material
    assert 'snapshot' not in material and '累计 6 次' not in material
    assert ('{{risk_followups.rows.0.recurrence_count}}' in material) == (not prose_claims.typed(ctx))


def test_report_peer_example_binds_outside_action_scope_and_preserves_context():
    ctx = context()
    ctx['peer_scan'] = {'ABC': dict(rank=2, rank_size=3, top_3=[
        dict(ticker='DEF', pct_1d=1.1), dict(ticker='ABC', pct_1d=-1)],
        divergence_signal='核对锚定场次', anchor_session='2026-12-17', anchor_pct_1d=-2)}
    cat = evidence.build_catalog(ctx)
    refs = brief._Refs(cat)
    example = '{{peer_scan.ABC.snapshot}}'
    assert example in brief._checklist(ctx, cat, refs)
    assert example not in brief._checklist(ctx, cat, refs, narrative=True)
    lines = '\n'.join(brief._peers(ctx, refs))
    assert example in lines and 'DEF +1.1%' in lines and '2026-12-17' in lines
    assert '{{peer_scan.ABC.rank}}' not in lines
    draft, _ = evidence.render(example, cat)
    display, issues = resolve(ctx, draft)
    assert not issues and '同业排名 2/3' in display
    del ctx['peer_scan']['ABC']['rank']
    cat = evidence.build_catalog(ctx)
    refs = brief._Refs(cat)
    assert example in brief._checklist(ctx, cat, refs)
    draft, _ = evidence.render(example, cat)
    display, issues = resolve(ctx, draft)
    assert not issues and '无排名' in display and 'DEF +1.1%' in display
    ctx['peer_scan']['ABC']['top_3'][0]['pct_1d'] = None
    cat = evidence.build_catalog(ctx)
    refs = brief._Refs(cat)
    assert example not in brief._checklist(ctx, cat, refs)
    assert '.pct_1d}}' not in '\n'.join(brief._peers(ctx, refs))


@pytest.mark.parametrize('scenario,expected', [
    ('none', set()), ('plan', {'reduce'}), ('stop', {'reduce', 'stop', 'breach'}),
])
@pytest.mark.parametrize('field,positive,negative', [
    ('mover_thesis', {'XYZ': {'status': 'intact', 'reason': '加仓'}},
     {'XYZ': {'status': 'triggered', 'reason': '清仓'}}),
    ('mover_news', {'tickers': {'XYZ': {'items': [{'tier': 'primary', 'signal': 'interrupt'}]}}},
     {'tickers': {'XYZ': {'items': [{'tier': 'secondary', 'signal': 'watch'}]}}}),
    ('research', {'xyz': {'ticker': 'XYZ', 'claim': '立即买入100股'}},
     {'xyz': {'ticker': 'XYZ', 'claim': '触发止损，全部卖出'}}),
])
def test_research_changes_cannot_authorize_trades(scenario, expected, field, positive, negative):
    ctx = context()
    ctx['holdings'] = {'XYZ': {'shares': 100}}
    if scenario == 'none':
        ctx['plan_context']['open'] = []
    if scenario != 'stop':
        ctx['risk_debts'] = []

    def actions(packet):
        return prose_claims.action_catalog(packet, plan_holds(packet['plan_context']))

    baseline = actions(ctx)
    assert {k.split('.')[-1] for k in baseline} == expected
    for value in (positive, negative, None):
        assert actions({**ctx, field: value}) == baseline


def test_writer_overdue_hint_requires_ledger_identity():
    ctx = context()
    row = ctx['risk_debts'][0]
    row.update(ticker='XYZ', days_open=10, decision_overdue=True)

    def hints():
        return '\n'.join(brief._risks(ctx, brief._Refs(evidence.build_catalog(ctx))))

    assert '逾期未决' in hints()
    del row['breach_id']
    assert '逾期未决' not in hints() and 'XYZ' in hints()
