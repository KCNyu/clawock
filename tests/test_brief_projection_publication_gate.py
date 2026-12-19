"""A green brief may not publish while its Pages projection stays stale."""
from __future__ import annotations

import json
import sys

import pytest
from datetime import date

from clawock.harness import brief_postflight as postflight


def _filled_judgment(generation_id="generation-fixture", tickers=()):
    """A judgment that passes validation, so postflight's gap check stays quiet.

    Since #1232 the report is rendered from the judgment, so an absent one is a
    reported issue (`_judgment_gap_issues`). These fixtures are about the plan
    and publication paths, not about that check, and they should not go quiet by
    accident.
    """
    from clawock.decision.packet import judgment_template

    overlay = judgment_template({
        "_meta": {"generation_id": generation_id},
        "tickers": {ticker: {} for ticker in tickers},
    })
    overlay["portfolio_assessment"] = "fixture assessment"
    overlay["portfolio_counterargument"] = "fixture counterargument"
    for field, value in list(overlay["narrative"].items()):
        if field == "risk_voice_first":
            continue
        overlay["narrative"][field] = (
            ["fixture step"] if isinstance(value, list) else "fixture text")
    for row in overlay["ticker_judgments"]:
        for field, value in list(row.items()):
            if value == "":
                row[field] = "fixture text"
    return overlay


def _run_postflight(tmp_path, monkeypatch, capsys, *, projection_error=None, price_refresh_failed=False,
                    shipped=False, rejected=False, deliver=False, malformed_narrative=False, live_publish=None):
    today = '2026-09-14'
    monkeypatch.setattr(postflight.trading_calendar, 'hkt_today',
                        lambda: date.fromisoformat(today))
    context_path = tmp_path / 'memory' / '.tmp' / f'brief-context-{today}.json'
    context_path.parent.mkdir(parents=True)
    context = {'generation_id': 'generation-fixture'}
    if price_refresh_failed:
        context.update(status=price_refresh_failed, issues=['US refresh failed'])
    context_path.write_text(json.dumps(context))
    judgment = _filled_judgment()
    if malformed_narrative:
        judgment['narrative'] = ['a list where the renderer expects an object']
    (context_path.parent / f'brief-judgment-{today}.json').write_text(
        json.dumps(judgment, ensure_ascii=False))
    if shipped:
        # An earlier attempt of today's brief delivered the card.
        (context_path.parent / f'brief-sent-{today}.json').write_text(
            json.dumps({'ts': 1, 'sent_ok': True, 'tg_ok': True}))

    stages = []
    commits = []
    monkeypatch.setattr(postflight, 'WS', tmp_path)
    # The degradation ledger resolves its path at call time, so the module
    # attribute above is not enough: without this a postflight run from a
    # test writes into the developer's own workspace (#816).
    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(tmp_path))
    monkeypatch.setattr(
        postflight.trading_calendar, 'closed_reason', lambda _market, *_a, **_k: None
    )
    monkeypatch.setattr(
        postflight.workflow_outcomes, 'slot_for_job', lambda _job: 'slot'
    )
    monkeypatch.setattr(
        postflight.workflow_outcomes,
        'record_stage',
        lambda job, stage, state, **fields: stages.append(
            (job, stage, state, fields)
        ),
    )
    monkeypatch.setattr(
        postflight.brief_context, 'validate_run_bundle', lambda *_args: []
    )
    monkeypatch.setattr(
        postflight.brief_decision_packet,
        'read_packet',
        lambda _manifest: {'_meta': {'generation_id': 'generation-fixture'}},
    )
    monkeypatch.setattr(postflight, 'validate_markdown', lambda *_a, **_k: [])
    monkeypatch.setattr(
        postflight, 'readability_issues', lambda _readability: []
    )
    monkeypatch.setattr(
        postflight,
        'normalize_plan_json',
        lambda *_a, **_k: ([], {'decisions': []}),
    )
    monkeypatch.setattr(postflight, 'validate_plan_json',
                        lambda *_a, **_k: ['plan rejected (fixture)'] if rejected else [])
    if rejected:
        monkeypatch.setattr(postflight, 'categorize', lambda _issues: 'fail')
    monkeypatch.setattr(postflight, 'already_delivered', lambda _path: not deliver)

    if live_publish is not None:
        monkeypatch.setattr(postflight, 'data_plane_only', lambda: True)

    def maybe_commit(status, _today, dry_run=False, **_kw):
        commits.append((status, dry_run))
        if live_publish is not None:
            return live_publish()
        return ((True, 'committed + pushed') if status != 'fail'
                else (False, 'skipped (status=fail)'))

    monkeypatch.setattr(postflight, 'maybe_commit', maybe_commit)
    monkeypatch.setattr(
        postflight, 'dashboard_publication_state', lambda _ws: 'published'
    )

    if projection_error:
        def write_projection(*_args, **_kwargs):
            raise RuntimeError(projection_error)
    else:
        def write_projection(_packet, _judgment, output, **_kwargs):
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text('{}')
            return {'judgment_status': 'missing'}, []
    monkeypatch.setattr(
        postflight.brief_decision_packet,
        'write_pages_projection',
        write_projection,
    )
    monkeypatch.setattr(sys, 'argv', ['brief_postflight.py'])

    if price_refresh_failed:
        monkeypatch.setattr(postflight, 'normalize_plan_json',
                            lambda *a, **kw: pytest.fail('normalization after failed refresh'))
        monkeypatch.setattr(postflight.brief_render, 'render_from_workspace',
                            lambda *a, **kw: pytest.fail('render after failed refresh'))
        monkeypatch.setattr(postflight, 'send_wechat',
                            lambda *a, **kw: pytest.fail('delivery after failed refresh'))
    code = postflight.main()
    result = json.loads(capsys.readouterr().out)
    gate = json.loads(
        (tmp_path / 'logs' / 'brief_postflight_status.json').read_text()
    )
    return code, result, gate, commits, stages


@pytest.mark.usefixtures("historical_publication_replay")
def test_projection_failure_keeps_publish_gate_closed_and_fails_stage(
    tmp_path, monkeypatch, capsys
):
    code, result, gate, commits, stages = _run_postflight(
        tmp_path, monkeypatch, capsys, projection_error='disk full'
    )

    assert code == 2
    assert result['status'] == 'pass'
    assert result['projection_status'] == 'failed'
    assert result['projection_issues'] == ['disk full']
    assert result['publication_ready'] is False
    assert commits == [('fail', False)]
    assert gate['publish_ok'] is False
    assert gate['reason'] == 'pages_projection_failed'
    assert next(state for _, stage, state, _ in stages
                if stage == 'postflight') == 'failed'


@pytest.mark.usefixtures("historical_publication_replay")
def test_written_deterministic_projection_releases_existing_publish_route(
    tmp_path, monkeypatch, capsys
):
    code, result, gate, commits, stages = _run_postflight(
        tmp_path, monkeypatch, capsys
    )

    assert code == 0
    assert result['projection_status'] == 'missing'
    assert result['publication_ready'] is True
    assert commits == [('pass', False)]
    assert gate['publish_ok'] is True
    assert 'reason' not in gate
    assert next(state for _, stage, state, _ in stages
                if stage == 'postflight') == 'success'
    # The preflight filed its own stage with its diagnostics; a present context
    # must not be rewritten to {success, context_present} here (#1875).
    assert [stage for _, stage, _, _ in stages].count('preflight') == 0


@pytest.mark.usefixtures("historical_publication_replay")
def test_render_exception_cannot_publish_or_deliver_a_retained_brief(tmp_path, monkeypatch, capsys):
    report = tmp_path / 'memory' / '2026-09-14-pre-open.md'
    report.parent.mkdir()
    old_body = '---\nlayout: post\n---\n# Prior render\n'
    report.write_text(old_body, encoding='utf-8')
    sent = []
    monkeypatch.setattr(postflight, 'send_per_policy',
                        lambda *a, **kw: sent.append(a) or (True, 'sent', True))
    monkeypatch.setattr(postflight, 'run_usage_footer', lambda **_: '')
    code, result, gate, commits, stages = _run_postflight(
        tmp_path, monkeypatch, capsys, deliver=True, malformed_narrative=True)

    assert code == 2 and result['status'] == 'fail'
    assert any('简报渲染失败' in issue and "'list' object has no attribute 'get'" in issue
               for issue in result['issues'])
    assert gate['publish_ok'] is False and gate['reason'] == 'brief_render_failed'
    assert result['publication_ready'] is False and result['readability']['status'] == 'unavailable'
    assert result['projection_status'] == 'skipped'
    assert commits == [('fail', False)] and sent == []
    assert report.read_text(encoding='utf-8') == old_body
    assert next(state for _, stage, state, _ in stages if stage == 'postflight') == 'failed'


@pytest.mark.usefixtures("historical_publication_replay")
def test_postflight_delivers_the_rendered_brief_card(tmp_path, monkeypatch, capsys):
    from clawock.harness import brief_card

    rendered, sent = [], []
    monkeypatch.setattr(brief_card, 'WS', tmp_path)
    monkeypatch.setattr(postflight, 'run_usage_footer', lambda **_: '')

    def render(*args, **kwargs):
        card = brief_card.build_brief_card(*args, **kwargs)
        rendered.append(card)
        return card

    def send(kind, message, **_):
        assert kind == 'brief'
        sent.append(message)
        return True, 'sent', True

    monkeypatch.setattr(postflight, 'build_brief_card', render)
    monkeypatch.setattr(postflight, 'send_per_policy', send)
    code, result, *_ = _run_postflight(tmp_path, monkeypatch, capsys, deliver=True)
    assert code == 0 and result['wechat_sent']
    assert len(rendered) == 1
    assert sent == [rendered[0]]



@pytest.mark.parametrize('published', [True, False])
@pytest.mark.usefixtures("historical_publication_replay")
def test_live_brief_only_sends_after_publication(tmp_path, monkeypatch, capsys, published):
    events = []

    def publish():
        assert not events
        # The off-host committer can observe the gate and projection before
        # publication forks or fails. Only successful publication permits send.
        gate = json.loads((tmp_path / 'logs' / 'brief_postflight_status.json').read_text())
        assert gate['publish_ok'] is True
        assert (tmp_path / 'assets' / 'data' / 'brief_projection.json').is_file()
        events.append('publish')
        return published, 'dashboard and archive publication'

    def send(*args, **kwargs):
        assert events == ['publish']
        events.append('send')
        return True, 'sent', True

    monkeypatch.setattr(postflight, 'run_usage_footer', lambda **_: '')
    monkeypatch.setattr(postflight, 'send_per_policy', send)
    code, result, *_ = _run_postflight(
        tmp_path, monkeypatch, capsys, deliver=True, live_publish=publish)
    assert events == (['publish', 'send'] if published else ['publish'])
    assert code == (0 if published else 2)
    assert result['wechat_sent'] is published

@pytest.mark.parametrize('failure', ['price_refresh_failed', 'preflight_timeout'])
def test_failed_price_refresh_blocks_publication_before_normalization_or_delivery(
    tmp_path, monkeypatch, capsys, failure
):
    code, result, gate, commits, stages = _run_postflight(
        tmp_path, monkeypatch, capsys, price_refresh_failed=failure)
    assert code == 2
    assert result['status'] == 'fail' and result['publication_ready'] is False
    assert result['reason'] == failure
    assert gate['publish_ok'] is False and gate['reason'] == failure
    assert commits == []
    assert [(stage, state) for _, stage, state, _ in stages] == [('postflight', 'failed')]


@pytest.mark.parametrize('failure', ['price_refresh_failed', 'preflight_timeout'])
def test_a_failed_refresh_after_the_card_shipped_is_not_filed_over_it(
    tmp_path, monkeypatch, capsys, failure
):
    """The early exit still refuses to publish; it just reads the receipt first.

    A re-run after today's card went out (an openclaw retry of the turn, a
    later manual run) used to file `postflight=failed` over the delivered
    slot, the #2961 shape on the brief path.
    """
    code, result, gate, commits, stages = _run_postflight(
        tmp_path, monkeypatch, capsys, price_refresh_failed=failure, shipped=True)

    assert code == 0
    assert result['status'] == 'already_delivered' and result['reason'] == failure
    assert gate['publish_ok'] is False and gate['reason'] == failure
    assert commits == []
    assert stages == []


@pytest.mark.usefixtures("historical_publication_replay")
def test_a_rejected_retry_after_the_card_shipped_files_no_stage(
    tmp_path, monkeypatch, capsys
):
    """Not llm/postflight failed, and not primary_delivery=not_required either."""
    code, result, gate, commits, stages = _run_postflight(
        tmp_path, monkeypatch, capsys, rejected=True)
    assert [(stage, state) for _, stage, state, _ in stages] == [
        ('llm', 'failed'), ('postflight', 'failed'), ('primary_delivery', 'not_required')]

    stages.clear()
    commits.clear()
    code, result, gate, commits, stages = _run_postflight(
        tmp_path / 'shipped', monkeypatch, capsys, rejected=True, shipped=True)

    assert result['status'] == 'fail' and gate['publish_ok'] is False
    assert commits == [('fail', False)]
    assert stages == []
