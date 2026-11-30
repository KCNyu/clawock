import json

import pytest

from clawock import cli
from clawock.harness import pipeline, report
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
    date = '2026-11-30'
    context = tmp_path / 'memory' / '.tmp' / f'brief-context-{date}.json'
    manifest = context.with_suffix('') / 'manifest.json'
    manifest.parent.mkdir(parents=True)
    context.write_text(json.dumps({'generation_id': 'g1', 'issues': ['FX fallback used']}))
    manifest.write_text(json.dumps({'generation_id': manifest_id}))
    receipt = {'status': status}
    if status in ('ok', 'warning'):
        receipt['context_id'] = 'g1'
    monkeypatch.setattr(pipeline, '_run', lambda *_args: (exit_code, receipt))

    code, result = invoke(capsys, 'brief', 'prepare', '--date', date,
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
