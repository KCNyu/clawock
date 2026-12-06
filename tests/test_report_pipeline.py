import json
from datetime import date

import pytest

from clawock import cli, prose_claims
from clawock.harness import pipeline, report
from clawock.harness.validation import check_plan_consistency
from clawock.publish.brief_archive import long_prose_lines, strip_google_news_redirects


def invoke(capsys, *argv):
    code = cli.main(['report-pipeline', *argv, '--json'])
    return code, json.loads(capsys.readouterr().out)


def test_prepare_is_deterministic_and_reuses_the_packet_receipt(tmp_path, monkeypatch, capsys):
    def phase(_args, name, flags, root):
        assert (name, flags, root) == ('preflight', ['--market', 'us', '--phase', 'open',
                                                        '--packet-files'], tmp_path)
        return 0, {'status': 'ok', 'context_id': 'abc', 'complete': True,
                   'parts': [{'path': 'core-1.json'}]}

    monkeypatch.setattr(pipeline, '_run', phase)
    args = ('report', 'prepare', '--market', 'us', '--phase', 'open',
            '--workspace', str(tmp_path))
    code, receipt = invoke(capsys, *args)
    assert code == 0
    assert receipt == invoke(capsys, *args)[1]
    assert receipt['version'] == 1
    assert receipt['generation'] == receipt['context_id'] == 'abc'
    assert receipt['context']['parts'] == [{'path': 'core-1.json'}]
    assert receipt['issues'] == []


def test_validation_receipt_keeps_reference_mode_and_author_path():
    issue, advisory = pipeline.findings([
        '事实引用 plan decisions[1] rationale /ctx/plan_triggers|ack：未知显示方式',
        '盘中判断含未绑定读数「20股」 (advisory)',
    ], 'revise', 'brief')
    assert issue == {'code': 'fact_reference', 'severity': 'error',
                     'message': '事实引用 plan decisions[1] rationale /ctx/plan_triggers|ack：未知显示方式',
                     'path': '/plan/decisions/1/rationale', 'reference': '/ctx/plan_triggers',
                     'display': 'ack'}
    assert advisory['severity'] == 'advisory'


def test_market_prepare_advertises_only_renderable_generation_refs(tmp_path, monkeypatch, capsys):
    context = {
        'context_id': 'abc', 'market': 'us',
        'mover_news': {'tickers': {'AAA': {'status': 'no_recent_filing'},
                                  'BBB': {'status': 'unregistered_enum'}}},
        'session_review': {'intraday_status': 'unavailable'},
        'holding_policies': {'AAA': {'forbid_reduce_advice': True,
                                     'strategy_note': 'producer note 99%'},
                             'BBB': {'forbid_reduce_advice': False}},
        'risk_followups': {'rows': [{'review_at': '2026-12-23'}]},
        'strategy_conflicts': [{'issue': 'open reduce plan conflicts with current intraday strategy'}],
        'peer_scan': {'AAA': {'divergence_signal': 'peer vs self'}},
        'trigger_prices': {'AAA': [{'price': None}, {'price': '2.50'}]},
    }
    audit = tmp_path / 'context.json'
    audit.write_text(json.dumps(context))
    monkeypatch.setattr(pipeline, '_run', lambda *_args: (
        0, {'status': 'ok', 'context_id': 'abc', 'complete': True,
            'prose_path': str(tmp_path / 'prose.md')}))
    code, result = invoke(capsys, 'intraday', 'prepare', '--market', 'us',
                          '--workspace', str(tmp_path))
    assert code == 0
    receipt = result['context']
    assert receipt['authoring']['no_reduce_advice'] == ['AAA']
    assert receipt['authoring']['judgment_soft_chars'] == 600
    assert receipt['authoring']['next_trigger_refs']['AAA']['below'].endswith('/AAA/1|below]]')
    fields = receipt['reference_fields']
    assert fields['/ctx/mover_news/tickers/BBB/status'] == {'type': 'status', 'display': []}
    assert fields['/ctx/holding_policies/AAA/strategy_note'] == {'type': 'text', 'display': []}
    assert fields['/ctx/peer_scan/AAA/divergence_signal'] == {'type': 'text', 'display': []}
    assert fields['/ctx/risk_followups/rows/0/review_at']['type'] == 'date'
    assert fields['/ctx/risk_followups/rows/0/review_at']['display'] == ['']
    renderer = prose_claims.ClaimRenderer(context)
    for entry in fields.values():
        if token := entry.get('token'):
            assert renderer.render(token, '报告') != '—'
    assert not renderer.issues
    flag = fields['/ctx/holding_policies/AAA/forbid_reduce_advice']['token']
    directive = renderer.render(f'AAA 策略限制：{flag}，现在应该减仓。', '报告')
    assert check_plan_consistency(directive, context)
    assert renderer.render('[[/ctx/holding_policies/AAA/strategy_note|text]]', '报告') == '—'
    assert renderer.render('[[/ctx/holding_policies/AAA/forbid_reduce_advice]]', '报告') == '—'


def test_soft_limit_remains_visible_in_mixed_receipt_without_forcing_revision():
    soft = '报告长度 5838 字 > 5000 软上限 (warn)'
    hard = '报告长度 6001 字 > 6000 上限'
    issues = ['风控背景说明不足', '另一条说明不足', '第三条说明不足']
    assert report.categorize([soft, *issues]) == 'warn'
    assert report.categorize([soft, hard, *issues]) == 'fail'
    assert [row['severity'] for row in pipeline.findings([soft, hard], 'revise', 'report')] == [
        'warning', 'error',
    ]


def test_failure_receipt_is_json_and_does_not_start_postflight(tmp_path, monkeypatch, capsys):
    def phase(*_args):
        pytest.fail('missing id must stop before postflight')

    monkeypatch.setattr(pipeline, '_run', phase)
    code, receipt = invoke(capsys, 'brief', 'submit', '--workspace', str(tmp_path))
    assert code == 2
    assert receipt['status'] == 'pipeline_error'
    assert receipt['issues'][0]['severity'] == 'error'
    assert receipt['delivery'] == {}


@pytest.mark.parametrize('findings', [[], ['轻微版式问题'], ['事实引用 报告 /ctx/missing：本代没有该字段']])
def test_report_replay_uses_existing_categorizer(tmp_path, monkeypatch, capsys, findings):
    ctx, prose = tmp_path / 'context.json', tmp_path / 'report.md'
    ctx.write_text(json.dumps(dict(market='hk', phase='open', context_id='abc', date='2026-11-30')))
    prose.write_text('判断')
    monkeypatch.setattr(report, 'prepare_report', lambda *_args: ('body', findings))
    code, receipt = invoke(capsys, 'report', 'replay', '--market', 'hk', '--phase', 'open',
                           '--context-file', str(ctx), '--prose-file', str(prose))
    assert receipt['status'] == report.categorize(findings)
    assert code == (2 if receipt['status'] == 'fail' else 0)
    assert [issue['message'] for issue in receipt['issues']] == findings


def test_revision_is_local_and_never_rewrites_on_invalid_excerpt(tmp_path):
    draft, prose, patch = (tmp_path / f for f in ('judgment.json', 'report.md', 'patch.json'))
    draft.write_text('{"narrative":{"items":["old","keep"]}}')
    prose.write_text('keep\nold\nkeep\n')
    patch.write_text(json.dumps({'judgment': {'/narrative/items/0': 'new'},
                                 'prose': [{'old': 'keep', 'new': 'bad'}]}))
    with pytest.raises(ValueError, match='unique excerpt'):
        pipeline._apply_patch(patch, {'judgment': draft, 'prose': prose})
    assert json.loads(draft.read_text())['narrative']['items'] == ['old', 'keep']
    patch.write_text(json.dumps({'judgment': {'/narrative/items/0': 'new'},
                                 'prose': [{'old': 'old', 'new': 'new'}]}))
    pipeline._apply_patch(patch, {'judgment': draft, 'prose': prose})
    assert json.loads(draft.read_text())['narrative']['items'] == ['new', 'keep']
    assert prose.read_text() == 'keep\nnew\nkeep\n'


def test_archived_google_redirects_are_hidden_and_long_text_is_reported():
    redirect = 'https://news.google.com/rss/articles/' + 'A' * 100
    body = (f'[新闻标题]({redirect})\nBrowse {redirect}\n'
            f'[Normal](https://example.invalid/{"B" * 100})\n'
            f'{"中" * 85}\n{"C" * 80}\n{"D" * 81}\n')
    published = strip_google_news_redirects(body)
    assert redirect not in published
    assert published.startswith('新闻标题\nBrowse \n')
    assert '[Normal](https://example.invalid/' in published
    assert long_prose_lines(published) == [6]


def test_prepare_completes_receipt_only_watch_without_authoring(tmp_path, monkeypatch, capsys):
    calls = []

    def phase(_args, name, flags, root):
        calls.append((name, list(flags)))
        if name == 'preflight':
            return 0, {'status': 'ok', 'context_id': 'abc', 'complete': True,
                       'delivery_mode': 'unchanged_receipt'}
        return 0, {'status': 'pass', 'issues': [], 'wechat_sent': True}

    monkeypatch.setattr(pipeline, '_run', phase)
    code, receipt = invoke(capsys, 'intraday', 'prepare', '--market', 'us',
                           '--cron-job', '美股盘中盯盘-overnight', '--workspace', str(tmp_path))
    assert code == 0
    assert receipt['stage'] == 'submit'
    assert receipt['generation'] == 'abc'
    assert receipt['delivery']['wechat_sent'] is True
    assert calls == [('preflight', ['--market', 'us', '--packet-files',
                                   '--cron-job', '美股盘中盯盘-overnight']),
                     ('postflight', ['--market', 'us', '--context-id', 'abc'])]


@pytest.mark.parametrize('exit_code, status, manifest_id, expected', [
    (0, 'ok', 'g1', 'ok'),
    (1, 'warning', 'g1', 'ok'),
    (1, 'warning', 'older', 'pipeline_error'),
    (1, 'price_refresh_failed', 'g1', 'price_refresh_failed'),
    (1, 'preflight_error', 'g1', 'preflight_error'),
])
def test_brief_prepare_only_accepts_a_ready_generation(
    tmp_path, monkeypatch, capsys, exit_code, status, manifest_id, expected,
):
    today = date(2026, 11, 30)
    monkeypatch.setattr(pipeline.sessions, 'hkt_today', lambda: today)
    context = tmp_path / 'memory' / '.tmp' / f'brief-context-{today}.json'
    manifest = context.with_suffix('') / 'manifest.json'
    manifest.parent.mkdir(parents=True)
    context.write_text(json.dumps({'generation_id': 'g1', 'issues': ['FX fallback used']}))
    manifest.write_text(json.dumps({'generation_id': manifest_id}))
    receipt = {'status': status}
    if status in ('ok', 'warning'):
        receipt['context_id'] = 'g1'
    monkeypatch.setattr(pipeline, '_run', lambda *_args: (exit_code, receipt))

    code, result = invoke(capsys, 'brief', 'prepare', '--date', today.isoformat(),
                          '--workspace', str(tmp_path))
    assert result['status'] == expected
    if expected == 'ok':
        assert code == 0
        assert result['context_id'] == 'g1'
        assert result['context']['manifest'] == str(manifest)
        assert result['context']['author_paths']['judgment']
        assert result['issues'][0]['code'] == 'preflight_notice'
    else:
        assert code != 0
        assert not result.get('context', {}).get('author_paths')


def test_brief_offers_one_revision_per_generation(tmp_path, monkeypatch, capsys):
    day = '2026-12-04'
    monkeypatch.setattr(pipeline.sessions, 'hkt_today', lambda: date.fromisoformat(day))
    context = tmp_path / 'memory' / '.tmp' / f'brief-context-{day}.json'
    args = ('brief', 'submit', '--date', day, '--workspace', str(tmp_path))
    monkeypatch.setattr(pipeline, '_run', lambda *_: (
        2, {'status': 'fail', 'issues': ['judgment portfolio_assessment: needs references']}))

    for generation in ('a' * 16, 'b' * 16):
        (context.with_suffix('') / generation).mkdir(parents=True)
        context.write_text(json.dumps({'generation_id': generation}))
        for expected in [(0, 'revise'), (2, 'fail'), (2, 'fail')]:
            code, receipt = invoke(capsys, *args, '--context-id', generation)
            assert (code, receipt['status']) == expected
            assert receipt['issues'][0]['path'] == '/judgment/portfolio_assessment'


def test_prose_patch_tolerates_whitespace_drift_in_old(tmp_path):
    prose = tmp_path / 'report.md'
    prose.write_text('第一句是 [[/ctx/a/b]]，中间。\n第二句 4.26% 收。\n')
    patch = tmp_path / 'patch.json'
    # The model's copy of the excerpt drifted (space before %). The patch must
    # still land on the same sentence instead of rejecting the whole run.
    patch.write_text(json.dumps({'prose': [{'old': '第二句 4.26 % 收。', 'new': '改写后。'}]}))
    pipeline._apply_patch(patch, {'prose': prose})
    assert prose.read_text() == '第一句是 [[/ctx/a/b]]，中间。\n改写后。\n'


def test_prose_patch_still_rejects_ambiguous_excerpts(tmp_path):
    prose = tmp_path / 'report.md'
    prose.write_text('数据未取到。\n数据未取到。\n')
    patch = tmp_path / 'patch.json'
    patch.write_text(json.dumps({'prose': [{'old': '数据 未取到。', 'new': '改写。'}]}))
    with pytest.raises(ValueError, match='unique excerpt'):
        pipeline._apply_patch(patch, {'prose': prose})
    assert prose.read_text() == '数据未取到。\n数据未取到。\n'


def test_revise_receipt_quotes_excerpts_and_ready_made_tokens(tmp_path, monkeypatch, capsys):
    """Blocking issues name the exact place: the authored sentence for a bad
    reference, the exact cite token for a missing per-ticker citation."""
    target = tmp_path / 'memory' / '.tmp' / 'report-packets' / 'hk-abc'
    target.mkdir(parents=True)
    context = {
        'market': 'hk', 'phase': 'open', 'context_id': 'abc',
        'live_information': {'summary': {'SKHY': [{'title': '公司披露新订单', 'stale': False}],
                                         '03032': [{'title': '公司发布公告', 'stale': False}]}},
        'anomalies': [{'ticker': '07226'}],
    }
    (target / 'context.json').write_text(json.dumps(context))
    prose = target / 'report-prose.md'
    prose.write_text('▎情绪面\n今天有异动 [[/ctx/anomalies/0/ticker]] 和 '
                     '[[/ctx/mover_news/tickers/07226/status]]，先看归因。\n'
                     '▎技术面\n等确认。\n▎操作建议\n按计划持有。\n')

    revise = {
        'status': 'revise',
        'revision_issues': [
            '事实引用 报告 /ctx/mover_news/tickers/07226/status：缺有限数值',
            '逐票资讯漏引（情绪面）：SKHY、03032',
            '异动归因漏写（情绪面缺异动标的引用）：07226',
        ],
        'wechat_sent': None, 'telegram_sent': None, 'commit_ok': False,
    }
    calls = []

    def phase(_args, name, flags, root):
        calls.append((name, list(flags)))
        return 0, revise if name == 'postflight' else {'status': 'ok'}

    monkeypatch.setattr(pipeline, '_run', phase)
    code, receipt = invoke(capsys, 'report', 'submit', '--market', 'hk', '--phase', 'open',
                           '--context-id', 'abc', '--workspace', str(tmp_path))
    assert code == 0
    assert receipt['status'] == 'revise'
    by_message = {row['message']: row for row in receipt['issues']}
    bad_ref = by_message['事实引用 报告 /ctx/mover_news/tickers/07226/status：缺有限数值']
    assert '今天有异动' in bad_ref['excerpt'] and '07226/status' in bad_ref['excerpt']
    assert '未取到' in bad_ref['fix']
    missing_cites = by_message['逐票资讯漏引（情绪面）：SKHY、03032']
    assert '[[/ctx/live_information/summary/SKHY/0|cite]]' in missing_cites['suggestion']
    assert '[[/ctx/live_information/summary/03032/0|cite]]' in missing_cites['suggestion']
    missing_movers = by_message['异动归因漏写（情绪面缺异动标的引用）：07226']
    assert '[[/ctx/anomalies/0/ticker]]' in missing_movers['suggestion']
    assert calls == [('postflight', ['--market', 'hk', '--phase', 'open',
                                     '--context-id', 'abc', '--text-file', str(prose),
                                     '--artifact-file', str(target / 'rendered.txt')])]


def test_findings_folds_identical_duplicates():
    rows = pipeline.findings([
        '事实引用 报告 同一条消息出现两次',
        '事实引用 报告 同一条消息出现两次',
        '报告长度 5123 字 > 5000 软上限 (warn)',
    ], 'revise', 'report')
    assert [(row['message'], row['severity']) for row in rows] == [
        ('事实引用 报告 同一条消息出现两次', 'error'),
        ('报告长度 5123 字 > 5000 软上限 (warn)', 'warning'),
    ]
