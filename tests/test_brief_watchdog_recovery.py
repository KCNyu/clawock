"""The final local rerun has an outcome owner independent of alert dedupe."""
import json
from datetime import datetime

import pytest

from clawock.harness import brief_watchdog as watchdog

TODAY = '2026-10-19'


@pytest.fixture
def recovery(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, 'WS', tmp_path)
    now = datetime(2026, 10, 19, 9, 50, tzinfo=watchdog.HKT)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(watchdog, 'datetime', Clock)
    start = int(now.replace(hour=9, minute=5).timestamp() * 1000)
    state = watchdog.load_missing_state(TODAY)
    state.update(rerun_inflight=True, notification_succeeded=True,
                 fallback_dispatch_attempted=True, local_rerun_after_ms=start)
    watchdog.write_missing_state(TODAY, state)
    (tmp_path / 'memory/.tmp' / f'watchdog-brief-missing-{TODAY}.done').write_text('alerted')
    job = {'state': {'lastRunAtMs': start + 1000, 'lastStatus': 'error'}}
    monkeypatch.setattr(watchdog, '_safe_brief_cron_job_state', lambda: watchdog.BriefCronRead(job, 'sqlite' if job else 'empty'))
    monkeypatch.setattr(watchdog, 'telegram_target', lambda: 'target')
    messages, dispatches = [], []
    monkeypatch.setattr(watchdog, 'send_telegram',
                        lambda _, msg, dry: (messages.append(msg) or True, 'sent'))
    monkeypatch.setattr(watchdog, 'log', lambda event: None)

    def dispatch(dry):
        if not dry:
            assert watchdog.load_missing_state(TODAY)['recovery_dispatch_attempted']
        dispatches.append(dry)
        return True, 'queued'

    monkeypatch.setattr(watchdog, 'dispatch_brief_fallback', dispatch)
    monkeypatch.setattr(watchdog, 'await_brief_fallback_outcome',
                        lambda *a, **k: ('success', 'confirmed workflow receipt'))
    monkeypatch.setattr(watchdog, '_remote_brief_artifacts',
                        lambda _today: ([], ''))
    return tmp_path, job, messages, dispatches, start


def test_ended_local_rerun_dispatches_and_reports_despite_alert_flag(recovery):
    _, _, messages, dispatches, _ = recovery
    assert watchdog.check_local_recovery(TODAY) == 0
    assert dispatches == [False] and 'off-host 兜底已完成' in messages[0]
    watchdog.check_local_recovery(TODAY)
    assert len(dispatches) == len(messages) == 1


@pytest.mark.parametrize('evidence', ['running', 'old', 'unknown'])
def test_no_second_writer_without_selected_run_ending(recovery, evidence):
    _, job, messages, dispatches, start = recovery
    if evidence == 'running':
        job['state']['runningAtMs'] = start
    elif evidence == 'old':
        job['state']['lastRunAtMs'] = start - 1000
    else:
        job.clear()
    watchdog.check_local_recovery(TODAY)
    assert not dispatches and '未确认' in messages[0]


@pytest.mark.parametrize('start_delay_s, dispatch', [(0, True), (1, False)])
def test_recovery_hands_off_only_after_runtime_timeout_and_grace(recovery, start_delay_s, dispatch):
    _, job, messages, dispatches, start = recovery
    job['payload'] = {'timeoutSeconds': 2400}
    job['state']['runningAtMs'] = start + start_delay_s * 1000
    watchdog.check_local_recovery(TODAY)
    watchdog.check_local_recovery(TODAY)
    assert len(dispatches) == int(dispatch)
    assert len(messages) == 1


def test_corrupt_state_is_not_silence_at_the_0950_check(tmp_path, monkeypatch):
    """#3424: an unreadable state file used to return 0 with no message."""
    monkeypatch.setattr(watchdog, 'WS', tmp_path)
    path = watchdog.missing_state_path(TODAY)
    path.parent.mkdir(parents=True)
    path.write_text('{bad json')
    messages, dispatches = [], []
    monkeypatch.setattr(watchdog, '_safe_brief_cron_job_state', lambda: watchdog.BriefCronRead(None, 'empty'))
    monkeypatch.setattr(watchdog, 'telegram_target', lambda: 'target')
    monkeypatch.setattr(watchdog, 'send_telegram',
                        lambda _, msg, dry: (messages.append(msg) or True, 'sent'))
    monkeypatch.setattr(watchdog, 'dispatch_brief_fallback',
                        lambda dry: (dispatches.append(dry), (True, 'should not run'))[1])
    monkeypatch.setattr(watchdog, 'log', lambda event: None)

    assert watchdog.check_local_recovery(TODAY) == 0
    assert dispatches == []
    assert len(messages) == 1
    assert '无法读取' in messages[0] and '未确认' in messages[0]


def test_produced_brief_reports_delivery_evidence_without_dispatch(recovery):
    root, _, messages, dispatches, _ = recovery
    (root / 'memory' / f'{TODAY}-pre-open.md').write_text('# brief')
    (root / 'memory' / f'{TODAY}-plan.json').write_text(json.dumps(
        {'decisions': [{'action': 'hold_and_watch'}]}))
    watchdog.check_local_recovery(TODAY)
    assert not dispatches
    assert '已生成产物' in messages[0] and '微信送达：未确认' in messages[0]


def test_dry_run_leaves_recovery_state_unchanged(recovery):
    path = watchdog.missing_state_path(TODAY)
    before = path.read_bytes()
    watchdog.check_local_recovery(TODAY, dry_run=True)
    assert path.read_bytes() == before


def test_notification_retry_does_not_redispatch(recovery, monkeypatch):
    _, _, messages, dispatches, _ = recovery
    monkeypatch.setattr(watchdog, 'send_telegram', lambda *a: (False, 'timeout'))
    watchdog.check_local_recovery(TODAY)
    monkeypatch.setattr(watchdog, 'send_telegram', lambda _, msg, dry: (messages.append(msg) or True, 'sent'))
    watchdog.check_local_recovery(TODAY)
    assert len(dispatches) == 1 and 'off-host 兜底已完成' in messages[0]


def test_recovery_schedule_leaves_a_full_local_turn_before_offhost_cutoff():
    from clawock.scheduling import load_contract
    contract = load_contract()
    brief = next(j for j in contract['jobs'] if j['payload_profile'] == 'brief')
    extras = brief['extra_watchdogs']
    minutes = {}
    for spec in extras:
        minute, hour, *_ = spec['schedule']['expr'].split()
        minutes[spec['command'].split()[1]] = int(hour) * 60 + int(minute)
    assert minutes['--check-recovery'] >= (minutes['--check-missing']
                                          + contract['payload_profiles']['brief']['timeout_seconds'] / 60)
    assert minutes['--check-recovery'] < 10 * 60


@pytest.mark.parametrize('evidence', ['ended', 'running', 'old', 'unknown'])
def test_0846_rerun_is_observed_without_0905_pass(recovery, monkeypatch, evidence):
    _, job, messages, dispatches, start = recovery
    watchdog.missing_state_path(TODAY).unlink()
    job['id'] = 'brief-job'
    monkeypatch.setattr(watchdog, 'rerun_cron_job', lambda *a: (True, 'queued'))
    assert watchdog._rerun_once(TODAY, False, attempt=1, job=job)
    after = watchdog.load_missing_state(TODAY)['local_rerun_after_ms']
    job['state']['lastRunAtMs'] = after + 1000
    if evidence == 'running':
        job['state']['runningAtMs'] = after
    elif evidence == 'old':
        job['state']['lastRunAtMs'] = start
    elif evidence == 'unknown':
        job.clear()
    watchdog.check_local_recovery(TODAY)
    assert bool(dispatches) == (evidence == 'ended')
    assert len(messages) == 1


def test_legacy_rerun_counter_still_reports_without_guessing_run_identity(recovery):
    _, _, messages, dispatches, _ = recovery
    watchdog.missing_state_path(TODAY).unlink()
    watchdog._mark_rerun(TODAY)
    watchdog.check_local_recovery(TODAY)
    assert not dispatches and '未确认' in messages[0]


def test_counter_observer_does_not_duplicate_0905_offhost_dispatch(recovery):
    _, _, messages, dispatches, _ = recovery
    watchdog._mark_rerun(TODAY)
    state = watchdog.load_missing_state(TODAY)
    state.update(rerun_inflight=False, fallback_dispatch_succeeded=True,
                 fallback_outcome='success', fallback_outcome_detail='confirmed at 09:05')
    watchdog.write_missing_state(TODAY, state)
    watchdog.check_local_recovery(TODAY)
    assert not dispatches
    assert 'off-host 兜底已完成' in messages[0]

def test_pending_0905_offhost_fallback_is_rechecked_at_0950(recovery, monkeypatch):
    """#3401: a 09:05 dispatch whose run outlived the 15min poll has no reader.

    The 2026-11-03 run finished 18.5min after dispatch; the 09:05 pass stored
    ``fallback_outcome='pending'`` and the 09:50 pass early-returned because no
    local rerun was selected. It must re-read the dispatched run and report the
    conclusion it now has.
    """
    _, _, messages, dispatches, _ = recovery
    state = watchdog.load_missing_state(TODAY)
    state.update(
        rerun_inflight=False,
        fallback_dispatch_attempted=True,
        fallback_dispatch_succeeded=True,
        fallback_outcome='pending',
        fallback_outcome_detail='still in_progress after 15min: run 41557349099',
        dispatch_out='https://github.com/KCNyu/clawock/actions/runs/41557349099',
    )
    watchdog.write_missing_state(TODAY, state)
    calls = []

    def recheck(*args, **kwargs):
        calls.append(kwargs)
        return 'failure', 'run concluded failure at 09:23'

    monkeypatch.setattr(watchdog, 'await_brief_fallback_outcome', recheck)
    watchdog.check_local_recovery(TODAY)
    assert calls and calls[0].get('dispatch_out', '').endswith('41557349099')
    assert '兜底失败' in messages[0]
    assert not dispatches
    assert watchdog.load_missing_state(TODAY)['fallback_outcome'] == 'failure'
    # One follow-up, not one per pass.
    watchdog.check_local_recovery(TODAY)
    assert len(calls) == 1 and len(messages) == 1


def test_produced_brief_recognizes_both_kinds_of_backstop_receipt(recovery):
    from clawock.harness._watchdog_common import brief_telegram_flag

    root, _, messages, dispatches, _ = recovery
    (root / 'memory' / f'{TODAY}-pre-open.md').write_text('# brief')
    (root / 'memory' / f'{TODAY}-plan.json').write_text(json.dumps(
        {'decisions': [{'action': 'hold_and_watch'}]}))
    path = watchdog.delivery_receipts.receipt_path(root / 'memory/.tmp', 'brief', date=TODAY)
    path.write_text(json.dumps({'sent_ok': False, 'tg_ok': False, 'wechat_backstop': {'ok': True}}))
    brief_telegram_flag(path, TODAY).write_text('confirmed mirror')

    watchdog.check_local_recovery(TODAY)

    assert not dispatches
    assert '- 微信送达：已确认\n- Telegram：已确认' in messages[0]


def test_failed_offhost_run_retries_only_the_unconfirmed_escalation(recovery):
    _, _, messages, dispatches, _ = recovery
    state = watchdog.load_missing_state(TODAY)
    state.update(rerun_inflight=False, fallback_dispatch_succeeded=True,
                 fallback_outcome='failure', fallback_outcome_detail='run failed')
    watchdog.write_missing_state(TODAY, state)

    assert watchdog.check_local_recovery(TODAY) == 0
    assert watchdog.load_missing_state(TODAY).get('fallback_escalated_at')
    assert 'off-host 兜底失败' in messages[0]
    assert watchdog.check_local_recovery(TODAY) == 0
    assert len(messages) == 1
    assert not dispatches


@pytest.mark.parametrize('brief, plan, indexed_plan, expected', [
    ('fixture\n', '{"decisions":[{"action":"hold"}]}', '{"decisions":[{"action":"hold"}]}', []),
    ('mismatch\n', None, None, ['brief_invalid']),
    (None, None, None, ['brief_missing']),
    ('fixture\n', None, None, ['plan_missing']),
    ('fixture\n', None, '{}', ['plan_missing']),
    ('fixture\n', '{}', '{}', ['plan_invalid']),
    ('fixture\n', '{"actions":[{"action":"cut"}]}', '{}', ['plan_invalid']),
])
def test_remote_brief_requires_verified_brief_and_plan(monkeypatch, brief, plan, indexed_plan, expected):
    import json
    from contextlib import nullcontext
    from types import SimpleNamespace

    name = f'memory/{TODAY}-pre-open.md'
    plan_name = f'memory/{TODAY}-plan.json'
    archive = watchdog.brief_archive
    from clawock.publish import offhost_inputs as offhost
    hashes = {path: offhost.digest('fixture') for path in offhost.REQUIRED}
    if indexed_plan is not None:
        hashes[plan_name] = offhost.digest(indexed_plan)
    files = {archive.INDEX: archive.update_index(None, {name: 'fixture\n'}), name: brief,
             offhost.MANIFEST: json.dumps({'version': 1, 'sha256': hashes}),
             offhost.PREFIX + plan_name: plan}

    def read(commit, path):
        assert commit == 'pinned'
        return files.get(path)

    def store(workspace, branch):
        assert branch == 'data-plane'
        return SimpleNamespace(_fetched_commit=lambda **_: nullcontext('pinned'), read=read)

    monkeypatch.setattr(watchdog, 'GitBranchStore', store)
    assert watchdog._remote_brief_artifacts(TODAY) == (expected, '')
    outcome, detail = watchdog._verified_fallback_outcome(TODAY, 'success', 'fixture')
    message = watchdog._fallback_outcome_message(TODAY, outcome, detail)
    if expected:
        assert outcome == 'success-incomplete'
        assert expected[0] in message
        assert '兜底已完成' not in message
    else:
        assert outcome == 'success'
        assert '核实简报与计划' in message


@pytest.mark.parametrize('readable', [True, False])
def test_0950_rechecks_scheduler_after_unreadable_0905(recovery, monkeypatch, readable):
    _, job, messages, dispatches, _ = recovery
    state = watchdog.load_missing_state(TODAY)
    state.update(rerun_inflight=False, fallback_dispatch_attempted=False,
                 local_rerun_after_ms=None, cron_state_unreadable=True)
    watchdog.write_missing_state(TODAY, state)
    if not readable:
        monkeypatch.setattr(watchdog, '_safe_brief_cron_job_state', lambda: watchdog.BriefCronRead(None, 'empty'))
    watchdog.check_local_recovery(TODAY)
    assert bool(dispatches) is readable
    assert len(messages) == 1
    assert ('未确认' in messages[0]) is not readable


def test_0905_interrupted_dispatch_is_observed_at_0950_without_redispatch(recovery, monkeypatch):
    _, _, messages, _, _ = recovery
    state = watchdog.load_missing_state(TODAY)
    state.update(rerun_inflight=False, fallback_dispatch_attempted=False)
    watchdog.write_missing_state(TODAY, state)
    monkeypatch.setattr(watchdog, '_brief_retry_evidence', lambda *a, **k: (False, 'ended'))

    def crash_after_dispatch(_dry):
        claim = watchdog.load_missing_state(TODAY)
        assert claim['fallback_dispatch_attempted']
        assert claim['fallback_dispatch_unconfirmed']
        raise SystemExit('worker interrupted before the receipt')

    monkeypatch.setattr(watchdog, 'dispatch_brief_fallback', crash_after_dispatch)
    with pytest.raises(SystemExit):
        watchdog._decide_local_recovery(TODAY, False, state)

    claimed = watchdog.load_missing_state(TODAY)
    assert watchdog._decide_local_recovery(TODAY, False, claimed)[:3] == (False, False, False)

    def lookup(since, *args, **kwargs):
        assert since == claimed['dispatch_attempted_at']
        return 'success', 'confirmed workflow receipt'

    monkeypatch.setattr(watchdog, 'await_brief_fallback_outcome', lookup)
    assert watchdog.check_local_recovery(TODAY) == 0
    assert watchdog.load_missing_state(TODAY)['fallback_outcome'] == 'success'
    assert 'confirmed workflow receipt' in messages[-1]
