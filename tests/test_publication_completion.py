"""The pushed generation, not a premature local write, proves publication."""
import json

import pytest

from clawock.automation.publication_completion import include_completion
from clawock.automation import workflow_outcomes


def sample():
    event = {'job': 'monitor', 'slot': '2026-12-03T10:00:00+08:00', 'market': 'hk',
             'state': 'completed', 'data_plane_status': 'published',
             'dashboard_published': True, 'postflight_status': 'pass',
             'wechat_sent': True, 'telegram_sent': True}
    record = {'job': event['job'], 'slot': event['slot'],
              'stages': {key: {'status': 'unknown'} for key in workflow_outcomes.STAGES},
              'raw_execution': {'status': 'unknown'}}
    record['stages']['preflight'] = {'status': 'success'}
    heartbeat = {**event, 'state': 'preflight_ok', 'anomaly_count': 2}
    files = {
        'assets/data/cron-heartbeats.json': json.dumps({'schema_version': 1, 'events': [heartbeat]}),
        'assets/data/workflow-outcomes.json': json.dumps({'schema_version': 1, 'records': [record]}),
        'assets/data/dashboard.json': '{"totals":123}',
        'assets/data/overview.json': '{"totals":123}',
    }
    return files, event


@pytest.fixture(autouse=True)
def public_views(monkeypatch):
    from clawock.publish import dashboard
    monkeypatch.setattr(dashboard, 'compute_workflow_outcomes',
                        lambda **kw: {'final': kw['payload']['records'][0]['final_product']})
    monkeypatch.setattr(dashboard, '_cron_timetable', lambda *a, **kw: {'jobs': []})
    monkeypatch.setattr(workflow_outcomes, 'record_stage',
                        lambda *a, **kw: pytest.fail('projection must not write a local stage'))


def test_completion_is_only_in_outgoing_strings_and_uses_existing_bridge():
    files, event = sample()
    original = dict(files)
    new = include_completion(files, event)
    assert files == original
    row = json.loads(new['assets/data/workflow-outcomes.json'])['records'][0]
    assert row['final_product']['status'] == 'success'
    assert row['stages']['postflight']['data_plane_status'] == 'published'
    assert row['stages']['primary_delivery']['wechat_ok'] is True
    assert row['stages']['postflight']['anomaly_count'] == 2
    assert json.loads(new['assets/data/dashboard.json'])['totals'] == 123
    assert json.loads(new['assets/data/dashboard.json'])['workflow_outcomes']['final']['status'] == 'success'


@pytest.mark.parametrize('status, expected', [('warn', 'degraded'), ('fail', 'degraded')])
def test_published_does_not_mean_authoring_succeeded(status, expected):
    files, event = sample()
    event['postflight_status'] = status
    new = include_completion(files, event)
    row = json.loads(new['assets/data/workflow-outcomes.json'])['records'][0]
    assert row['final_product']['status'] == expected
    assert row['stages']['llm']['status'] != 'success'


def test_completion_cannot_claim_delivery_that_failed():
    files, event = sample()
    event.update(wechat_sent=False, telegram_sent=False)
    row = json.loads(include_completion(files, event)['assets/data/workflow-outcomes.json'])['records'][0]
    assert row['stages']['primary_delivery']['status'] == 'failed'
    assert row['final_product']['status'] != 'success'


def test_completed_attempt_is_not_replaced_and_missing_slot_is_refused():
    files, event = sample()
    doc = json.loads(files['assets/data/workflow-outcomes.json'])
    doc['records'][0]['stages']['postflight']['status'] = 'warning'
    files['assets/data/workflow-outcomes.json'] = json.dumps(doc)
    assert include_completion(files, event) is files
    event['slot'] = 'other'
    with pytest.raises(ValueError):
        include_completion(files, event)


def test_projection_preserves_confirmed_delivery_time_and_terminal_llm():
    files, event = sample()
    doc = json.loads(files['assets/data/workflow-outcomes.json'])
    stages = doc['records'][0]['stages']
    stages['primary_delivery'] = {'status': 'success', 'at': 'actual-send-time',
                                  'wechat_ok': True, 'telegram_ok': True}
    stages['llm'] = {'status': 'warning', 'reason': 'accepted original warning'}
    files['assets/data/workflow-outcomes.json'] = json.dumps(doc)
    new = include_completion(files, event)
    actual = json.loads(new['assets/data/workflow-outcomes.json'])['records'][0]['stages']
    assert actual['primary_delivery']['at'] == 'actual-send-time'
    assert actual['llm'] == stages['llm']


def test_completion_cannot_replace_a_pending_report_upgrade():
    files, event = sample()
    path = 'assets/data/workflow-outcomes.json'
    doc = json.loads(files[path])
    stages = doc['records'][0]['stages']
    stages['primary_delivery'] = {'status': 'success', 'report_upgraded': True}
    stages['llm'] = {'status': 'success', 'context_id': 'report-upgrade'}
    stages['postflight'] = {'status': 'pending', 'delivered': 'full report'}
    files[path] = json.dumps(doc)
    assert include_completion(files, event) is files


def test_publisher_reuses_confirmed_completion_over_an_older_snapshot():
    from datetime import datetime, timezone
    from clawock.automation.publication_completion import HEARTBEATS, OUTCOMES, carry_published_completion

    files, event = sample()
    preflight_heartbeat = json.loads(files[HEARTBEATS])
    preflight_heartbeat['events'][0]['updated_at'] = '2026-12-03T02:03:00+00:00'
    files[HEARTBEATS] = json.dumps(preflight_heartbeat)
    passed_at = datetime(2026, 12, 3, 2, 8, tzinfo=timezone.utc)
    # The postflight author landed first, with confirmed data-plane completion.
    parent = include_completion(files, event, now=passed_at)
    # A concurrent publisher still has the initial receipt but fresher input data.
    stale = {**files, 'assets/data/dashboard.json': '{"totals":456}'}
    fresh_stamp = '2026-12-03T02:09:00+00:00'
    for path in (HEARTBEATS, OUTCOMES):
        stale[path] = json.dumps({**json.loads(stale[path]), 'updated_at': fresh_stamp})
    reconciled = carry_published_completion(stale, lambda: parent[HEARTBEATS])

    out = json.loads(reconciled[OUTCOMES])
    assert out['updated_at'] == fresh_stamp
    assert out['records'][0]['updated_at'] == passed_at.isoformat()
    assert out['records'][0]['final_product']['status'] == 'success'
    assert json.loads(reconciled[HEARTBEATS])['events'][0]['state'] == 'completed'
    dashboard = json.loads(reconciled['assets/data/dashboard.json'])
    assert dashboard['totals'] == 456
    assert dashboard['workflow_outcomes']['final']['status'] == 'success'
    assert json.loads(stale[HEARTBEATS])['events'][0]['state'] == 'preflight_ok'


@pytest.mark.parametrize('state, now', [
    ('preflight_ok', '2026-12-03T02:09:00+00:00'),
    ('preflight_failed', '2026-12-03T02:03:00+00:00'),
    ('no_change', '2026-12-03T02:03:00+00:00'),
])
def test_carry_keeps_a_newer_attempt_or_terminal_candidate(state, now):
    from datetime import datetime, timezone
    from clawock.automation.publication_completion import HEARTBEATS, carry_published_completion

    files, event = sample()
    parent = include_completion(files, event, now=datetime(2026, 12, 3, 2, 8, tzinfo=timezone.utc))
    candidate = json.loads(files[HEARTBEATS])
    candidate['events'][0].update(state=state, updated_at=now)
    files[HEARTBEATS] = json.dumps(candidate)
    assert carry_published_completion(files, lambda: parent[HEARTBEATS]) is files


def test_completion_preserves_compact_browser_wire_shape_and_caps():
    from clawock.publish.artifacts import DASHBOARD_MAX_BYTES, OVERVIEW_MAX_BYTES

    files, event = sample()
    dash = 'assets/data/dashboard.json'
    overview = 'assets/data/overview.json'
    # Each candidate fits its cap on the wire. Reindenting the whole payload
    # would break both caps even though the projected receipt is tiny.
    sample_rows = [[1234, 5678, 9012, 3456]] * 6000
    for path, rows in [(dash, sample_rows), (overview, sample_rows[:2400])]:
        files[path] = json.dumps({'snapshots_columns': ['a', 'b', 'c', 'd'],
                                  'snapshots': rows, 'totals': 123},
                                 separators=(',', ':'))

    published = include_completion(files, event)
    for path, limit in [(dash, DASHBOARD_MAX_BYTES), (overview, OVERVIEW_MAX_BYTES)]:
        assert len(published[path].encode()) < limit
        before, after = json.loads(files[path]), json.loads(published[path])
        assert after['snapshots'] == before['snapshots']
        assert after['snapshots_columns'] == before['snapshots_columns']
        assert after['totals'] == before['totals']
        assert after['workflow_outcomes']['final']['status'] == 'success'

    files[dash] = json.dumps({'test': 'x' * DASHBOARD_MAX_BYTES})
    with pytest.raises(ValueError, match='cap after completion'):
        include_completion(files, event)
