import ast
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'ops' / 'host'))

from clawock import scheduling as cron_contract
from clawock.automation import cron_heartbeat
import sync_cron_payloads
import sync_us_cron_dst

SPEC = importlib.util.spec_from_file_location(
    'cron_health_check', ROOT / 'ops' / 'host' / 'cron_health_check.py'
)
cron_health = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cron_health)


def contract():
    return cron_contract.load_contract(ROOT / 'config' / 'cron-schedules.json')


def test_tracked_cron_contract_has_all_live_jobs():
    data = contract()
    jobs = data['jobs']
    names = {job['name'] for job in jobs}

    assert data['schema_version'] == 2
    assert len(jobs) == 12
    assert len(names) == 12
    assert {
        '盘前深度简报',
        '港股开盘报告',
        '港股午盘报告',
        '港股午后快报',
        '港股收盘报告',
        '盘中盯盘',
        '美股开盘报告',
        '美股盘中盯盘',
        '美股盘中盯盘-overnight',
        '美股收盘报告',
        'Memory Dreaming Promotion',
        'SQLite 维护',
    } == names
    assert all(job.get('enabled', True) for job in jobs)
    assert sum(bool(job.get('watchdog')) for job in jobs) == 10


def test_command_payload_round_trips_and_rejects_drift():
    data = contract()
    profile = data['payload_profiles']['sqlite-maintenance']
    expected = next(job for job in data['jobs'] if job['name'] == 'SQLite 维护')
    live = {
        'payload': {
            'kind': 'command',
            'argv': ['sh', '-lc', profile['command']],
            'timeoutSeconds': profile['timeout_seconds'],
        },
        'delivery': {'mode': profile['delivery_mode']},
    }
    assert cron_contract.payload_errors(data, expected, live) == []

    live['payload']['argv'][2] = 'echo not-the-maintenance-command'
    assert cron_contract.payload_errors(data, expected, live) == [
        f"payload.command expected {profile['command']!r}, got 'echo not-the-maintenance-command'"
    ]


def test_us_schedules_follow_new_york_dst_without_moving_dreaming_window():
    data = contract()
    jobs = {job['name']: job for job in data['jobs']}
    july = datetime(2026, 7, 16, 0, tzinfo=timezone.utc)
    january = datetime(2026, 1, 16, 0, tzinfo=timezone.utc)

    assert cron_contract.us_season(july) == 'daylight'
    assert cron_contract.us_season(january) == 'standard'
    assert cron_contract.effective_schedule(jobs['美股开盘报告'], july)['expr'] == '33 21 * * 1-5'
    assert cron_contract.effective_schedule(jobs['美股开盘报告'], january)['expr'] == '33 22 * * 1-5'
    assert cron_contract.effective_schedule(jobs['美股收盘报告'], july)['expr'] == '3 4 * * 2-6'
    assert cron_contract.effective_schedule(jobs['美股收盘报告'], january)['expr'] == '3 5 * * 2-6'
    assert cron_contract.effective_schedule(jobs['美股盘中盯盘'], january)['expr'] == '3,33 23 * * 1-5'
    # 03:00 remains reserved for Memory Dreaming even in standard time.
    assert jobs['美股盘中盯盘-overnight']['schedule']['expr'] == '3,33 0-2 * * 2-6'


def test_us_season_changes_at_real_2026_transition_instants():
    assert cron_contract.us_season(
        datetime(2026, 3, 8, 6, 59, tzinfo=timezone.utc)
    ) == 'standard'
    assert cron_contract.us_season(
        datetime(2026, 3, 8, 7, 1, tzinfo=timezone.utc)
    ) == 'daylight'
    assert cron_contract.us_season(
        datetime(2026, 11, 1, 5, 59, tzinfo=timezone.utc)
    ) == 'daylight'
    assert cron_contract.us_season(
        datetime(2026, 11, 1, 6, 1, tzinfo=timezone.utc)
    ) == 'standard'
    transition = cron_contract.next_us_dst_transition(
        datetime(2026, 1, 16, 0, tzinfo=timezone.utc)
    )
    assert transition.astimezone(ZoneInfo('America/New_York')).date().isoformat() == '2026-03-08'


def test_parse_cron_slots_uses_job_timezone_and_dow():
    # Monday 2026-07-13 16:30 UTC == Tuesday 00:30 HKT.
    now = datetime(2026, 7, 13, 16, 30, tzinfo=timezone.utc)
    slots = cron_health.parse_cron_slots(
        '*/30 0-2 * * 2-6', 'Asia/Shanghai', now
    )
    assert slots == [
        '00:00', '00:30', '01:00', '01:30', '02:00', '02:30'
    ]


def test_parse_cron_slots_honours_day_of_month_and_month():
    """#3415: `17 4 1 1,4,7,10 *` fires quarterly, not every day at 04:17."""
    expr = '17 4 1 1,4,7,10 *'

    def slots(year, month, day):
        # Noon HKT, far enough from midnight that the UTC date cannot shift it.
        when = datetime(year, month, day, 12, tzinfo=ZoneInfo('Asia/Hong_Kong'))
        return cron_health.parse_cron_slots(
            expr, 'Asia/Hong_Kong', when.astimezone(timezone.utc))

    assert slots(2026, 11, 12) == []
    assert slots(2026, 11, 1) == []
    assert slots(2026, 12, 1) == []
    assert slots(2026, 1, 1) == ['04:17']
    assert slots(2026, 4, 1) == ['04:17']
    assert slots(2026, 7, 1) == ['04:17']
    assert slots(2026, 10, 1) == ['04:17']


def test_cron_slots_match_either_restricted_day_and_expand_single_value_step():
    expr = '2/15 9 1 9 1'
    september = {
        day: cron_health.parse_cron_slots(expr, 'UTC', datetime(2026, 9, day, tzinfo=timezone.utc))
        for day in range(1, 31)
    }
    assert [day for day, slots in september.items() if slots] == [1, 7, 14, 21, 28]
    assert september[1] == ['09:02', '09:17', '09:32', '09:47']
    assert cron_health.parse_cron_slots(expr, 'UTC', datetime(2026, 6, 1, tzinfo=timezone.utc)) == []


def test_payload_semantic_contract_detects_deprecated_or_missing_rules():
    data = contract()
    expected = next(j for j in data['jobs'] if j['name'] == '美股开盘报告')
    profile = data['payload_profiles']['report']
    message = cron_contract.render_payload_message(data, expected)
    live = {
        'payload': {
            'kind': 'agentTurn',
            'model': profile['model'],
            'fallbacks': profile['fallbacks'],
            'thinking': profile['thinking'],
            'timeoutSeconds': profile['timeout_seconds'],
            'message': message,
        },
        'delivery': {'mode': 'none'},
    }
    assert cron_contract.payload_errors(data, expected, live) == []
    live['payload']['message'] = message.replace('唯一微信路径', '唯一发送路径')
    errors = cron_contract.payload_errors(data, expected, live)
    assert any('missing' in error and '唯一微信路径' in error for error in errors)
    assert any('deprecated' in error and '唯一发送路径' in error for error in errors)


def test_model_rotation_rejects_duplicates_unknown_models_and_skipped_order():
    data = contract()
    expected = next(j for j in data['jobs'] if j['name'] == '美股开盘报告')
    profile = data['payload_profiles']['report']
    message = '\n'.join(
        s.format(**expected['payload_vars']) for s in profile['required_substrings']
    )
    live = {
        'payload': {
            'kind': 'agentTurn',
            'model': profile['model_candidates'][0],
            'fallbacks': [profile['model_candidates'][0], 'dead/example'],
            'message': message,
        },
        'delivery': {'mode': 'none'},
    }
    errors = cron_contract.payload_errors(data, expected, live)
    assert any('duplicates' in error for error in errors)
    assert any('unknown models' in error for error in errors)

    live['payload']['fallbacks'] = [profile['model_candidates'][2]]
    errors = cron_contract.payload_errors(data, expected, live)
    assert any('fixed prefix' in error for error in errors)


def _crontab_from_contract(data, at):
    rows = []
    for index, job in enumerate(data['jobs']):
        # Mirror validate_watchdogs: a job may declare a primary `watchdog` plus
        # optional `extra_watchdogs` (盘前深度简报 has a second 09:05 miss-detector
        # pass). Synthesising only the primary made this fixture claim the extra pass
        # was missing from crontab.
        for watchdog in [job.get('watchdog')] + list(job.get('extra_watchdogs') or []):
            if not watchdog:
                continue
            expr = cron_contract.effective_schedule(watchdog, at)['expr']
            rows.append(f"{expr} {watchdog['command']}")
        # A host-triggered job's own trigger line (clawock.automation.cron_trigger).
        trigger = cron_contract.host_trigger(job)
        if trigger:
            rows.append(f"{cron_contract.effective_schedule(job, at)['expr']} {trigger['command']}")
    for spec in (data['dst_sync'], data['dashboard_publish']):
        rows.append(f"{cron_contract.effective_schedule(spec, at)['expr']} {spec['command']}")
    return '\n'.join(rows) + '\n'


def test_watchdog_contract_and_dst_change_plan_cover_both_schedulers():
    data = contract()
    july = datetime(2026, 7, 16, 0, tzinfo=timezone.utc)
    january = datetime(2026, 1, 16, 0, tzinfo=timezone.utc)
    july_crontab = _crontab_from_contract(data, july)
    assert cron_contract.validate_watchdogs(data, july_crontab, july) == []

    live = []
    for job in data['jobs']:
        live.append({
            'id': f"id-{len(live)}", 'name': job['name'],
            'enabled': cron_contract.runtime_enabled(job),
            'schedule': cron_contract.effective_schedule(job, july),
        })
    oc, watchdogs, errors = sync_us_cron_dst.desired_changes(
        data, live, july_crontab, january
    )
    assert errors == []
    assert {change['name'] for change in oc} == {
        '美股开盘报告', '美股收盘报告', '美股盘中盯盘'
    }
    assert {change['name'] for change in watchdogs} == {
        '美股开盘报告', '美股收盘报告', '美股盘中盯盘'
    }
    host_trigger_changes = {
        change['name']: change
        for change in watchdogs
        if change['kind'] == 'host-trigger'
    }
    assert set(host_trigger_changes) == {'美股开盘报告', '美股收盘报告', '美股盘中盯盘'}
    assert host_trigger_changes['美股开盘报告']['from']['expr'] == '33 21 * * 1-5'
    assert host_trigger_changes['美股开盘报告']['to']['expr'] == '33 22 * * 1-5'
    assert host_trigger_changes['美股收盘报告']['from']['expr'] == '3 4 * * 2-6'
    assert host_trigger_changes['美股收盘报告']['to']['expr'] == '3 5 * * 2-6'

    # Applying the planned crontab edits brings the July crontab cleanly onto
    # the January (standard-time) contract, including both US report host triggers.
    lines = july_crontab.splitlines()
    for change in watchdogs:
        lines[change['line_index']] = f"{change['to']['expr']} {change['to']['command']}"
    january_crontab = '\n'.join(lines) + '\n'
    assert cron_contract.validate_watchdogs(data, january_crontab, january) == []
    # Reverse transition (standard -> daylight) shifts both host triggers back.
    _oc_back, back_changes, back_errors = sync_us_cron_dst.desired_changes(
        data, live, january_crontab, july
    )
    assert back_errors == []
    back_host = {c['name']: c for c in back_changes if c['kind'] == 'host-trigger'}
    assert back_host['美股开盘报告']['to']['expr'] == '33 21 * * 1-5'
    assert back_host['美股收盘报告']['to']['expr'] == '3 4 * * 2-6'


def test_contract_has_no_retired_host_command_migrations():
    data = contract()
    specs = [data['dst_sync']]
    for job in data['jobs']:
        specs.extend(job.get('system_watchdogs', []))
        specs.extend(job.get('extra_system_watchdogs', []))
    assert all('legacy_command_contains' not in spec for spec in specs)


def test_crontab_apply_preserves_every_unmanaged_line(monkeypatch, tmp_path):
    import sync_report_schedules as schedules
    monkeypatch.setattr(sync_us_cron_dst, 'WS', tmp_path)
    monkeypatch.setattr(schedules, 'read_crontab', lambda: captured.get('input', original))
    original = (
        '# managed and unrelated host jobs\n'
        '30 8 * * 1-5 old-watchdog\n'
        '0,20,40 * * * * /bin/bash /srv/publisher.sh\n'
    )
    captured = {}

    def fake_run(argv, **kwargs):
        captured['argv'] = argv
        captured.update(kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout='', stderr='')

    monkeypatch.setattr(sync_us_cron_dst.subprocess, 'run', fake_run)
    errors = sync_us_cron_dst.apply_crontab(original, [{
        'line_index': 1,
        'to': {
            'expr': '30 8 * * 1-5',
            'command': '/root/.local/bin/clawock-brief-watchdog',
        },
    }])

    assert errors == []
    backup, = (tmp_path / 'logs').glob('crontab.bak.*')
    assert backup.read_text() == original
    assert captured['argv'] == ['crontab', '-']
    assert captured['input'] == (
        '# managed and unrelated host jobs\n'
        '30 8 * * 1-5 /root/.local/bin/clawock-brief-watchdog\n'
        '0,20,40 * * * * /bin/bash /srv/publisher.sh\n'
    )


def test_intraday_heartbeat_is_slot_keyed_published_and_health_checked(tmp_path, monkeypatch):
    local = tmp_path / 'local.json'
    public = tmp_path / 'public.json'
    monkeypatch.setattr(cron_heartbeat, 'LOCAL_PATH', local)
    monkeypatch.setattr(cron_heartbeat, 'PUBLIC_PATH', public)
    hkt = ZoneInfo('Asia/Hong_Kong')
    at = datetime(2026, 7, 16, 10, 4, tzinfo=hkt)

    started = cron_heartbeat.record('hk', 'started', at=at)
    cron_heartbeat.record(
        'hk', 'completed', at=at, job_name=started['job'], slot=started['slot'],
        postflight_status='pass', telegram_sent=True,
    )
    assert cron_heartbeat.publish() is True
    ledger = json.loads(public.read_text())
    coverage = cron_health.heartbeat_coverage(
        '盘中盯盘', ['10:00'], 'Asia/Shanghai', at.astimezone(timezone.utc), ledger
    )
    assert coverage == {
        'monitored': ['10:00'], 'healthy': ['10:00'], 'missing': [],
        'failed': [], 'pending': []
    }
    assert cron_heartbeat.publish() is False


def test_delta_no_change_heartbeat_counts_as_healthy():
    hkt = ZoneInfo('Asia/Hong_Kong')
    at = datetime(2026, 7, 16, 10, 35, tzinfo=hkt)
    ledger = {
        'schema_version': 1,
        'monitoring_started_at': '2026-07-16T09:00:00+08:00',
        'events': [{
            'job': '盘中盯盘',
            'market': 'hk',
            'slot': '2026-07-16T10:30:00+08:00',
            'state': 'no_change',
            'reasoning_invoked': False,
        }],
    }

    coverage = cron_health.heartbeat_coverage(
        '盘中盯盘', ['10:30'], 'Asia/Shanghai',
        at.astimezone(timezone.utc), ledger,
    )

    assert coverage['healthy'] == ['10:30']
    assert coverage['missing'] == []


def test_record_keeps_existing_monitoring_epoch_for_valid_empty_ledger(tmp_path, monkeypatch):
    # A ledger that exists on disk with a real (earlier) monitoring epoch but no
    # live events must NOT be re-anchored to the first later slot — doing so would
    # erase evidence that the earlier slots were missed.
    local = tmp_path / 'local.json'
    public = tmp_path / 'public.json'
    local.write_text(json.dumps({
        'schema_version': cron_heartbeat.SCHEMA_VERSION,
        'monitoring_started_at': '2026-07-16T09:00:00+08:00',
        'updated_at': '2026-07-16T09:00:00+08:00',
        'events': [],
    }))
    monkeypatch.setattr(cron_heartbeat, 'LOCAL_PATH', local)
    monkeypatch.setattr(cron_heartbeat, 'PUBLIC_PATH', public)
    hkt = ZoneInfo('Asia/Hong_Kong')
    at = datetime(2026, 7, 16, 10, 4, tzinfo=hkt)
    cron_heartbeat.record('hk', 'started', at=at)
    ledger = json.loads(local.read_text())
    assert ledger['monitoring_started_at'] == '2026-07-16T09:00:00+08:00'


def test_heartbeat_health_distinguishes_missing_and_failed_slots():
    hkt = ZoneInfo('Asia/Hong_Kong')
    now = datetime(2026, 7, 16, 12, 0, tzinfo=hkt)
    ledger = {
        'schema_version': 1,
        'monitoring_started_at': '2026-07-16T09:00:00+08:00',
        'events': [{
            'job': '盘中盯盘', 'market': 'hk',
            'slot': '2026-07-16T10:00:00+08:00', 'state': 'preflight_failed',
        }],
    }
    coverage = cron_health.heartbeat_coverage(
        '盘中盯盘', ['10:00', '10:30'], 'Asia/Shanghai',
        now.astimezone(timezone.utc), ledger,
    )
    assert coverage['healthy'] == []
    assert coverage['failed'] == ['10:00:preflight_failed']
    assert coverage['missing'] == ['10:30']


def test_heartbeat_health_graces_the_current_running_slot():
    hkt = ZoneInfo('Asia/Hong_Kong')
    now = datetime(2026, 7, 16, 10, 8, tzinfo=hkt)
    ledger = {
        'schema_version': 1,
        'monitoring_started_at': '2026-07-16T09:00:00+08:00',
        'events': [{
            'job': '盘中盯盘', 'market': 'hk',
            'slot': '2026-07-16T10:00:00+08:00', 'state': 'preflight_ok',
        }],
    }
    coverage = cron_health.heartbeat_coverage(
        '盘中盯盘', ['10:00'], 'Asia/Shanghai',
        now.astimezone(timezone.utc), ledger,
    )
    assert coverage['pending'] == ['10:00:preflight_ok']
    assert coverage['failed'] == []


def test_intraday_hard_length_limit_is_a_failure():
    from clawock.harness import intraday_postflight

    assert intraday_postflight.categorize(
        ['报告长度 3501 字 > 3500 上限']
    ) == 'fail'
    assert intraday_postflight.categorize(
        ['报告长度 3100 字 > 3000 软上限 (warn)']
    ) == 'warn'


def test_length_ceiling_is_one_number_shared_by_the_live_payloads():
    """#334 removed the pre-write字数目标 and left a single repeat-loop ceiling.
    The boundaries themselves are asserted in test_report_length_ceiling.py;
    what belongs here is that the tracked contract — which live payloads are
    checked against — moved with the code, and that the retired numbers can
    never reappear in a live payload."""
    from clawock.harness import validation

    soft = validation.REPORT_CHAR_LIMITS['soft']
    hard = validation.REPORT_CHAR_LIMITS['hard']

    for profile in ('report', 'intraday'):
        required = contract()['payload_profiles'][profile]['required_substrings']
        forbidden = contract()['payload_profiles'][profile]['forbidden_substrings']
        assert f'>{soft} warn' in required and f'>{hard} fail' in required
        # a live payload still carrying a writing target is the drift to catch
        assert '目标 ≤ 2200 字' in forbidden
        assert '>3000 字 warn' in forbidden and '>3500 字 fail' in forbidden
        assert '>2000 字 warn' in forbidden and '>2500 字 fail' in forbidden


def test_intraday_empty_input_is_an_input_error_not_a_content_failure(monkeypatch):
    """2026-07-23 10:00 HK: postflight was called with no stdin at all. The empty
    read went straight into validate() and produced four "you wrote the report
    wrong" issues, hiding the real cause (missing plumbing). Empty input must be
    reported as its own class, and must never reach content validation."""
    import io
    from clawock.harness import intraday_postflight

    monkeypatch.setattr(sys, 'stdin', io.StringIO(''))
    text, err = intraday_postflight.read_report_text('hk', None)
    assert text == ''
    assert '空输入' in err and '--text-file' in err

    monkeypatch.setattr(sys, 'stdin', io.StringIO('   \n\n  '))
    _, err_ws = intraday_postflight.read_report_text('hk', None)
    assert err_ws, 'whitespace-only input must be rejected too'


def test_intraday_stale_report_file_is_refused(tmp_path):
    """A forgotten Step 3 rewrite must not silently republish the previous slot's
    report — the failure mode --text-file would otherwise introduce."""
    import os

    from clawock.harness import intraday_postflight

    report = tmp_path / 'intraday-report-hk.md'
    report.write_text('🇭🇰 港股盯盘 | 07/23 10:03 HKT\n▎我的看法\n' + 'x' * 80)

    text, err = intraday_postflight.read_report_text('hk', str(report))
    assert err is None and text, 'a freshly written report must pass'

    stale = (datetime.now().timestamp()
             - (intraday_postflight.REPORT_MAX_AGE_MIN + 5) * 60)
    os.utime(report, (stale, stale))
    _, err_stale = intraday_postflight.read_report_text('hk', str(report))
    assert err_stale and '旧报告' in err_stale

    _, err_missing = intraday_postflight.read_report_text('hk', str(tmp_path / 'nope.md'))
    assert err_missing and '不存在' in err_missing


def test_intraday_main_stops_on_empty_input_and_blames_the_context_slot(monkeypatch, capsys):
    """End-to-end on main(): empty input must exit 2 without ever reaching content
    validation or delivery, and the failure must be stamped on the slot the
    preflight context was built for. A run that starts at 10:00 but hits empty
    input at 10:31 would otherwise record a phantom 10:30 failure while the
    successful retry marks 10:00 completed."""
    import io

    from clawock.harness import intraday_postflight

    recorded = {}
    monkeypatch.setattr(sys, 'stdin', io.StringIO(''))
    monkeypatch.setattr(sys, 'argv', ['intraday_postflight.py', '--market', 'hk',
                                      '--context-id', 'ctx-abc'])
    monkeypatch.setattr(intraday_postflight.trading_calendar, 'closed_reason', lambda *_a, **_k: None)
    monkeypatch.setattr(intraday_postflight, 'load_context', lambda m: (
        {'prose_claims_version': 2, 'heartbeat': {'job': '盘中盯盘', 'slot': '2026-07-23T10:00:00+08:00'}}, None))
    monkeypatch.setattr(intraday_postflight.cron_heartbeat, 'record',
                        lambda *a, **kw: recorded.update(args=a, kwargs=kw))

    def _never(*a, **kw):
        raise AssertionError('empty input must not reach content validation/delivery')

    monkeypatch.setattr(intraday_postflight, 'validate', _never)
    monkeypatch.setattr(intraday_postflight, 'send_wechat', _never)

    assert intraday_postflight.main() == 2

    payload = json.loads(capsys.readouterr().out)
    assert payload['status'] == 'input_error'
    assert payload['n_chars'] == 0
    assert payload['wechat_sent'] is None and payload['dashboard_published'] is False

    assert recorded['args'] == ('hk', 'postflight_failed')
    assert recorded['kwargs']['slot'] == '2026-07-23T10:00:00+08:00'
    assert recorded['kwargs']['job_name'] == '盘中盯盘'
    assert recorded['kwargs']['failure_stage'] == 'input'


def test_preflight_exec_timeout_outlasts_the_inner_process_group_ceiling():
    """The agent-side exec timeout must be longer than the preflight's own
    wall-clock ceiling, or the outer kill lands first and the inner
    `preflight_timeout` bookkeeping can never run (#4229)."""
    from clawock import run_budgets

    inner = {
        'brief': run_budgets.BRIEF_PREFLIGHT_TIMEOUT_SECONDS,
        'report': run_budgets.REPORT_PREFLIGHT_TIMEOUT_SECONDS,
        'intraday': run_budgets.REPORT_PREFLIGHT_TIMEOUT_SECONDS,
    }
    data = contract()
    checked = set()
    for job in data['jobs']:
        profile = job.get('payload_profile')
        if profile not in inner:
            continue
        message = cron_contract.render_payload_message(data, job)
        match = re.search(r'preflight exec[^`\n]*`timeout:\s*(\d+)`', message)
        if match is None and profile == 'brief':
            match = re.search(r'exec[^`\n]*`timeout:\s*(\d+)`', message)
        assert match, f"{job['name']}: no preflight exec timeout in the rendered payload"
        outer = int(match.group(1))
        assert outer > inner[profile], (
            f"{job['name']}: outer preflight exec timeout {outer}s <= inner {inner[profile]}s")
        checked.add(profile)
    assert checked == set(inner)


def test_intraday_payload_contract_bans_heredoc_and_requires_text_file():
    """The live cron payload and the SKILL are two sources of truth for the same
    command. Pin the plumbing in the tracked contract so they cannot drift apart
    again."""
    profile = contract()['payload_profiles']['intraday']
    assert '--patch-file' in profile['required_substrings']
    assert 'intraday-prose-{market}.md' in profile['required_substrings']
    assert 'clawock report-pipeline intraday submit --market {market} --context-id' in profile['required_substrings']
    assert 'verbatim' in profile['forbidden_substrings']
    assert '<<<' in profile['forbidden_substrings']
    assert 'trading_calendar.py' in profile['forbidden_substrings']
    assert 'market_closed' in profile['required_substrings']
    assert 'preflight exec 参数为 `timeout: 630`、`yieldMs: 120000`' in profile['required_substrings']
    assert '才用 `process` 的 `action: poll` 等同一 session，`timeout: 30000`' in (
        profile['required_substrings'])
    assert '同一条回复内并行发出两个 `write` 工具调用' in profile['required_substrings']
    exact_reference_rule = '散文事实用同代字段引用，由后处理渲染数值、来源和时间。'
    assert exact_reference_rule in profile['required_substrings']
    assert any('最终回复只写 postflight 的 status' in line
               for line in profile['required_substrings'])
    assert profile['tools_allow'] is None
    assert profile['thinking'] == 'medium'
    # 300s is a per-exec bound, not the turn's: the whole-turn timeout (#1784)
    # has to leave room for several of them plus the prose, or it would kill
    # normal 4–6 minute check-ins before postflight can deliver them.
    assert profile['timeout_seconds'] >= 3 * 300

    data = contract()
    expected = {job['name']: job for job in data['jobs']}['盘中盯盘']
    message = cron_contract.render_payload_message(data, expected)
    assert exact_reference_rule in message
    live = {
        'payload': {'message': message, 'kind': 'agentTurn',
                    'model': profile['model'], 'thinking': profile['thinking'],
                    'fallbacks': profile['fallbacks'],
                    'timeoutSeconds': profile['timeout_seconds']},
        'delivery': {'mode': 'none'},
    }
    assert cron_contract.payload_errors(data, expected, live) == []

    live['payload']['message'] = message + '\nintraday_postflight.py --market hk <<< "{报告}"'
    assert cron_contract.payload_errors(data, expected, live) != []


def test_strategy_crons_render_scenario_thinking_defaults():
    profiles = contract()['payload_profiles']
    assert {
        name: profiles[name].get('thinking')
        for name in ('report', 'intraday', 'brief')
    } == {
        'report': 'medium',
        'intraday': 'medium',
        'brief': 'medium',
    }


def test_strategy_cron_provider_order_is_fixed_policy():
    profiles = contract()['payload_profiles']

    # This concrete order is policy. Reordering it requires a deliberate human
    # decision; do not make this expectation follow the contract dynamically.
    #
    # #1242: `zen/deepseek-v4-flash` left the executed rotation on 2026-09-01
    # (`401 Insufficient balance`), and on 2026-09-13 kcn removed OpenCode and
    # every pay-as-you-go leg entirely, so it is gone from the allowed set too.
    #
    # 2026-09-13 (kcn「用 codex 里面的 luna max 来兜底」): the two MiniMax hops are
    # one account and fail together (both 529「整点高峰」on 09-04), so the third
    # hop is `openai/gpt-5.6-luna` through the local Codex login — a separate
    # credential on the ChatGPT subscription, not metered billing. Smoke-tested
    # through OpenClaw with thinking=max: plain answer in 27s, and a turn that
    # read a SKILL.md and ran `clawock calendar us --status` in 89s. It shares
    # the Codex Plus quota with interactive Codex use; it only runs after both
    # MiniMax hops have failed.
    #
    # 2026-09-23: the Codex hops moved from gpt-5.6-luna/sol to gpt-6-luna/sol.
    # The host's Codex runtime is now 0.155.1, which serves the gpt-6 family on
    # the same local subscription login (still no metered billing). Smoke-tested
    # through OpenClaw with thinking=max: gpt-6-luna and gpt-6-sol both answered.
    #
    # 2026-10-19: kcn retired the old Claude models; `anthropic/claude-sonnet-4-6`
    # left the allowed set. The chain itself now lives in config/models.toml.
    assert {
        name: {
            'model': profiles[name].get('model'),
            'fallbacks': profiles[name].get('fallbacks'),
            'model_candidates': profiles[name].get('model_candidates'),
        }
        for name in ('report', 'intraday', 'brief')
    } == {
        'report': {
            'model': 'minimax/MiniMax-M3.1-Flash',
            'fallbacks': ['minimax-2/MiniMax-M3.1-Flash', 'openai/gpt-6-luna'],
            'model_candidates': [
                'minimax/MiniMax-M3.1-Flash',
                'minimax-2/MiniMax-M3.1-Flash',
                'openai/gpt-6-luna',
                'openai/gpt-6.2-sol',
            ],
        },
        'intraday': {
            'model': 'minimax/MiniMax-M3.1-Flash',
            'fallbacks': ['minimax-2/MiniMax-M3.1-Flash', 'openai/gpt-6-luna'],
            'model_candidates': [
                'minimax/MiniMax-M3.1-Flash',
                'minimax-2/MiniMax-M3.1-Flash',
                'openai/gpt-6-luna',
                'openai/gpt-6.2-sol',
            ],
        },
        'brief': {
            'model': 'minimax-brief/MiniMax-M3.1-Flash',
            'fallbacks': ['minimax-brief-retry/MiniMax-M3.1-Flash', 'openai/gpt-6-luna'],
            'model_candidates': [
                'minimax-brief/MiniMax-M3.1-Flash',
                'minimax-brief-retry/MiniMax-M3.1-Flash',
                'openai/gpt-6-luna',
                'openai/gpt-6.2-sol',
            ],
        },
    }


def test_strategy_crons_require_skill_body_read_in_first_tool_batch():
    """The skills system prompt is a catalog, not the SKILL.md body.

    Saying "follow this skill" is therefore insufficient: a model can go
    straight to preflight and never receive the strategy rules.  Pin an
    explicit read in the first parallel tool batch so loading the real body
    does not add another model round trip.
    """
    data = contract()
    jobs = {job['name']: job for job in data['jobs']}

    report = cron_contract.render_payload_message(data, jobs['美股开盘报告'])
    assert '并行调用两个 `read`' in report
    assert 'skills/_shared/report-prose-rules.md' in report
    assert 'skills/_shared/report-analysis-us.md' in report
    assert 'us-stock-analysis/SKILL.md' not in report
    assert 'clawock report-pipeline report prepare' in report
    assert 'parts[].path' in report and 'yieldMs: 120000' in report
    assert '按标的合批并行' in report

    intraday = cron_contract.render_payload_message(data, jobs['美股盘中盯盘'])
    assert (
        '并行调用 `read` 读取 '
        '`/root/.openclaw/workspace/skills/_shared/intraday-mode7.md`'
    ) in intraday

    brief = cron_contract.render_payload_message(data, jobs['盘前深度简报'])
    assert (
        '并行调用 `read` 读取 '
        '`/root/.openclaw/workspace/skills/daily-deep-brief/SKILL.md` '
        '与 Step 1 preflight'
    ) in brief

    assert 'skills catalog 只有索引，不含共用写作正文' in report
    assert all(
        'skills catalog 只有索引，不含 SKILL.md 正文' in message
        for message in (intraday, brief)
    )


def test_every_intraday_slot_reads_the_same_mode7_body_and_its_dependency():
    """One Mode 7 body for both markets, loaded by path in the first batch (#2807).

    The market SKILL used to be read whole — Modes 1–6 included — and each one
    carried its own Mode 7 copy, so a rule changed in one place survived in two
    others. What the slot is told to read is now the closure: the shared body
    and the sidecar spec the body depends on. A path that names no file would
    send the model improvising, and a market SKILL back in the first batch is
    the old load returning.
    """
    data = contract()
    prefix = '/root/.openclaw/workspace/'
    first_batches = {}
    for job in data['jobs']:
        if job.get('payload_profile') != 'intraday':
            continue
        message = cron_contract.render_payload_message(data, job)
        first_batch = next(line for line in message.splitlines()
                           if line.startswith('第一轮'))
        first_batches[job['name']] = (job['payload_vars']['market'], re.findall(
            rf'`{re.escape(prefix)}(skills/[^`]+\.md)`', first_batch))
        assert f"market={job['payload_vars']['market']}" in first_batch
    assert len(first_batches) == 3
    for name, (market, paths) in first_batches.items():
        assert paths == ['skills/_shared/intraday-mode7.md',
                         'skills/_shared/intraday-status-sidecar.md',
                         f'skills/_shared/report-analysis-{market}.md'], name
        assert all((ROOT / path).is_file() for path in paths), name
    body = (ROOT / 'skills/_shared/intraday-mode7.md').read_text()
    assert 'cron 任务正文的 Step 1' in body and '--cron-job' in body
    assert 'clawock intraday preflight' not in body  # the rendered payload owns the command
    for path in re.findall(r'`(skills/[^`{]+\.md)`', body):
        assert (ROOT / path).is_file(), f'the Mode 7 body names a missing {path}'


def test_scheduled_skills_defer_submission_to_the_payload():
    mode = (ROOT / 'skills/_shared/intraday-mode7.md').read_text()
    payload = (ROOT / 'config/cron-payloads/intraday.md').read_text()
    for marker in ('delivery_mode=no_change', 'delivery_mode=unchanged_receipt', 'stage=submit'):
        assert marker in mode and marker in payload
    assert 'clawock intraday postflight' not in mode
    assert '--text-file' not in mode
    brief = (ROOT / 'skills/daily-deep-brief/SKILL.md').read_text()
    assert 'config/cron-payloads/brief.md' in brief
    assert '仅供手动运行' in brief


def test_brief_repair_uses_a_single_field_patch():
    data = contract()
    profile = data['payload_profiles']['brief']
    brief = next(job for job in data['jobs'] if job['name'] == '盘前深度简报')
    message = cron_contract.render_payload_message(data, brief)

    assert '--patch-file' in profile['required_substrings']
    assert '--patch-file' in message
    assert '/decisions/0/rationale' in message


def test_every_agent_payload_requires_probe_chains_to_exit_zero():
    """A probe that legitimately finds nothing must not read as a failed run.

    `ls`/`grep`/`head`/`test` exit non-zero when they find nothing, a `;` chain
    carries the exit code of its LAST stage, and `2>/dev/null` hides the message
    without touching the code. So the model's own existence probes came back as
    `Exec failed` and the whole cron was recorded `error` — 7 runs across all
    three payloads between 2026-07-30 and 2026-09-02. The one session that
    survived GC proves the shape: on 2026-09-02 the brief job ran

        ls .../memory/2026-09-01* 2>/dev/null; echo "---"; ls .../2026-09-02*

    got exit 2 because today's brief did not exist yet — which was the correct
    answer to the question it asked — and the run went red although the brief
    was written at 08:08, postflight passed and `0f341eac` is in git.

    Pinned for all three agent payloads because the family hit all three:
    brief (08-10, 08-18, 09-02), report (08-10 x2, 08-14), intraday (07-30).
    """
    data = contract()
    rule = '探测「东西在不在」的命令必须整条链退出 0'
    jobs = {job['name']: job for job in data['jobs']}
    for profile_name, job_name in (
        ('brief', '盘前深度简报'),
        ('report', '港股开盘报告'),
        ('intraday', '盘中盯盘'),
    ):
        profile = data['payload_profiles'][profile_name]
        assert rule in profile['required_substrings'], profile_name
        message = cron_contract.render_payload_message(data, jobs[job_name])
        assert rule in message, profile_name
        # The fix has to be the exit code, not a silenced stderr — that is the
        # half that never worked.
        assert '`2>/dev/null` 只吞 stderr、不改退出码' in message, profile_name


def test_brief_leaves_the_calendar_gate_to_preflight():
    """The brief checks both markets on its own HKT date in one command."""
    data = contract()
    brief = next(job for job in data['jobs'] if job['name'] == '盘前深度简报')
    message = cron_contract.render_payload_message(data, brief)

    assert 'clawock report-pipeline brief prepare --json' in message
    assert '返回 `market_closed` 就结束' in message
    for market in ('hk', 'us'):
        assert f'clawock calendar {market}' not in message
    assert 'trading_calendar.py' not in message


def test_report_payload_waits_on_original_process_and_leaves_recovery_to_watchdog():
    data = contract()
    for job in data['jobs']:
        if job.get('payload_profile') != 'report':
            continue
        message = cron_contract.render_payload_message(data, job)
        assert '`process` poll 等同一 session' in message
        assert '进程退出却没有带 `status` 和 `commit_ok` 的结果 JSON' in message
        assert '记录实际退出码和错误后结束，由 watchdog 兜底' in message
        assert '`wechat_sent` 或 `telegram_sent` 为 true' in message
        assert '`data_plane_status: committed_local`' in message
        assert '直接进入 Step 4 并结束' in message
        assert '保留 `commit_msg` 里的失败信息和日志路径' in message
        assert '不要重跑 postflight、手动 push 或检查 Git 和钩子' in message


def test_intraday_slots_are_unconditional_again():
    """Every Mode 7 slot runs the turn; no pre-model condition gate.

    The old pre-model trigger (#46 / #61) left skipped slots ambiguous.
    The reviewed no-change path still runs every slot and records an auditable
    heartbeat plus exact-slot marker before withholding a user message. The
    contract carries no trigger; a live job with one is still drift.
    """
    data = contract()
    profile = data['payload_profiles']['intraday']
    assert 'trigger' not in profile
    assert not (ROOT / 'config' / 'cron-triggers').exists()

    expected = {job['name']: job for job in data['jobs']}['盘中盯盘']
    message = cron_contract.render_payload_message(data, expected)
    live = {
        'payload': {'message': message, 'kind': 'agentTurn',
                    'model': profile['model'], 'thinking': profile['thinking'],
                    'fallbacks': profile['fallbacks'],
                    'timeoutSeconds': profile['timeout_seconds']},
        'delivery': {'mode': 'none'},
        'trigger': {'script': 'json({ fire: false });', 'once': False},
    }
    assert cron_contract.payload_errors(data, expected, live) == [
        'unexpected condition trigger'
    ]


def test_intraday_payload_rejects_stale_restricted_tool_override():
    data = contract()
    expected = {job['name']: job for job in data['jobs']}['盘中盯盘']
    profile = data['payload_profiles']['intraday']
    message = cron_contract.render_payload_message(data, expected)
    live = {
        'payload': {
            'message': message,
            'kind': profile['payload_kind'],
            'model': profile['model'],
            'fallbacks': profile['fallbacks'],
            'thinking': profile['thinking'],
            'timeoutSeconds': profile['timeout_seconds'],
            'toolsAllow': ['exec', 'process', 'read', 'write'],
        },
        'delivery': {'mode': profile['delivery_mode']},
    }
    errors = cron_contract.payload_errors(data, expected, live)
    assert errors == [
        "payload.toolsAllow expected unrestricted tools, "
        "got ['exec', 'process', 'read', 'write']"
    ]


def test_every_twenty_minutes_timeline_label_is_not_every_hour():
    timeline_spec = importlib.util.spec_from_file_location(
        'cron_timeline', ROOT / 'ops' / 'host' / 'cron_timeline.py'
    )
    timeline = importlib.util.module_from_spec(timeline_spec)
    timeline_spec.loader.exec_module(timeline)

    mins, hours, _dow, dom, month = timeline.parse_cron('*/20 * * * *')
    assert (dom, month) == (None, None)
    assert timeline.time_label(mins, hours) == '每20分钟'


def test_a_quarterly_timeline_row_is_not_rendered_as_daily():
    """#3444: dropping day-of-month/month turned the SQLite job into 每日 04:17."""
    timeline_spec = importlib.util.spec_from_file_location(
        'cron_timeline_quarterly', ROOT / 'ops' / 'host' / 'cron_timeline.py'
    )
    timeline = importlib.util.module_from_spec(timeline_spec)
    timeline_spec.loader.exec_module(timeline)

    mins, hours, dow, dom, month = timeline.parse_cron('17 4 1 1,4,7,10 *')
    assert (dom, month) == ([1], [1, 4, 7, 10])
    assert timeline.days_label(dow, dom, month) == '1,4,7,10月1日'
    assert timeline.days_label(None) == '每日'


def _brief_live_payload(data, *, timeout=2400):
    """A live 盘前深度简报 job that satisfies every other clause of its profile."""
    expected = next(j for j in data['jobs'] if j['name'] == '盘前深度简报')
    profile = data['payload_profiles']['brief']
    message = cron_contract.render_payload_message(data, expected)
    live = {
        'payload': {
            'kind': profile['payload_kind'],
            'model': profile['model'],
            'fallbacks': profile['fallbacks'],
            'thinking': profile['thinking'],
            'message': message,
        },
        'delivery': {'mode': profile['delivery_mode']},
    }
    if timeout is not None:
        live['payload']['timeoutSeconds'] = timeout
    return expected, live


def test_brief_payload_must_declare_a_timeout():
    # Unbounded, this job ran 71/81/86 minutes on 2026-07-15/16/17 and was stopped
    # only by an unrelated gateway restart — each time still running minutes before
    # the 09:30 report's slot (issue #121).
    data = contract()
    expected, live = _brief_live_payload(data)
    assert cron_contract.payload_errors(data, expected, live) == []

    _, no_timeout = _brief_live_payload(data, timeout=None)
    errors = cron_contract.payload_errors(data, expected, no_timeout)
    assert any('timeoutSeconds' in error for error in errors), errors

    _, drifted = _brief_live_payload(data, timeout=5400)
    errors = cron_contract.payload_errors(data, expected, drifted)
    assert any('timeoutSeconds' in error for error in errors), errors


def test_brief_timeout_lands_before_the_next_cron_window():
    # 08:00 + timeout must finish clear of 港股开盘报告 at 09:30, or a slow brief
    # is still holding the agent when the next job is due.
    data = contract()
    timeout = data['payload_profiles']['brief']['timeout_seconds']
    brief = next(j for j in data['jobs'] if j['name'] == '盘前深度简报')
    nxt = next(j for j in data['jobs'] if j['name'] == '港股开盘报告')
    start_min = int(brief['schedule']['expr'].split()[1]) * 60
    next_min = (int(nxt['schedule']['expr'].split()[1]) * 60
                + int(nxt['schedule']['expr'].split()[0]))
    assert start_min + timeout / 60 <= next_min


def test_every_brief_watchdog_runs_after_the_brief_timeout_boundary():
    """The 09:05 miss detector is bound by the timeout as much as 08:46 (#1638)."""
    data = contract()
    timeout = data['payload_profiles']['brief']['timeout_seconds']
    brief = next(j for j in data['jobs'] if j['name'] == '盘前深度简报')
    start = brief['schedule']['expr'].split()
    start_min = int(start[1]) * 60 + int(start[0])
    watchdogs = [brief['watchdog'], *brief.get('extra_watchdogs', [])]
    assert len(watchdogs) == 3

    for watchdog in watchdogs:
        expr = watchdog['schedule']['expr'].split()
        assert int(expr[1]) * 60 + int(expr[0]) > start_min + timeout / 60, expr


@pytest.mark.parametrize('timeout_minutes', [44, 62, 90])
def test_raising_the_brief_timeout_past_a_watchdog_fails_the_contract(
        tmp_path, timeout_minutes):
    """Timeout and watchdog times are checked together at load (#1625).

    44 min passes 08:46, 62 min reaches the 09:05 miss detector, 90 min both.
    """
    data = json.loads((ROOT / 'config' / 'cron-schedules.json').read_text())
    data['payload_profiles']['brief']['timeout_seconds'] = timeout_minutes * 60
    path = tmp_path / 'config' / 'cron-schedules.json'
    path.parent.mkdir()
    path.write_text(json.dumps(data))
    shutil.copytree(ROOT / 'config' / 'cron-payloads', tmp_path / 'config' / 'cron-payloads')

    with pytest.raises(ValueError, match='timeout boundary'):
        cron_contract.load_contract(path, workspace=tmp_path)


def test_every_strategy_profile_pins_a_run_timeout():
    """Without `timeout_seconds` OpenClaw falls back to its 60-minute agentTurn
    safety ceiling (#1784): 美股开盘报告 on 2026-04-07 sat there the full 3600s
    before `cron: job execution timed out`, and a wedged 盘中盯盘 would hold the
    job through its next slot. Only the off-peak memory job keeps the default;
    the quarterly command job has no model turn and is bounded at 120s.
    """
    profiles = contract()['payload_profiles']
    assert {name: profiles[name].get('timeout_seconds') for name in profiles} == {
        'report': 1740,
        'intraday': 1740,
        'brief': 2400,
        'memory': None,
        'sqlite-maintenance': 120,
    }


def test_report_and_intraday_timeouts_clear_the_measured_runs():
    """900s is ≥1.4x the slowest successful attempt since the June rework.

    `openclaw cron runs` on 2026-09-23 (limit 200 per job): intraday ok max 473s
    (美股盘中盯盘-overnight), report ok max 602s (美股收盘报告 06-02). The
    1000-1225s report runs are all from March-May, before the preflight/prose
    split; none have recurred since. Tightening below this would start killing
    real deliveries — re-measure before moving it.
    """
    profiles = contract()['payload_profiles']
    for name, slowest_ok_s in (('intraday', 473), ('report', 602)):
        assert profiles[name]['timeout_seconds'] >= 1.4 * slowest_ok_s, name


def test_a_timed_out_intraday_run_is_gone_before_its_next_slot():
    """A killed check-in plus OpenClaw's first transient retry (30s backoff) has
    to end before the job's next fire, or it holds the next slot's run."""
    data = contract()
    timeout = data['payload_profiles']['intraday']['timeout_seconds']
    for job in data['jobs']:
        if job['payload_profile'] != 'intraday':
            continue
        seasons = job.get('seasonal_schedules') or {'-': job['schedule']}
        for season, schedule in seasons.items():
            fires = cron_contract._daily_utc_minutes(schedule, job['name'])
            gaps = [b - a for a, b in zip(fires, fires[1:])]
            assert timeout / 60 + 0.5 < min(gaps), (job['name'], season, gaps)


def test_watchdog_wait_budgets_match_the_watchdogs():
    """The contract's picture of when a watchdog judges is the module's own."""
    from clawock.harness import intraday_watchdog, report_watchdog

    assert cron_contract.WATCHDOG_INFLIGHT_WAIT_S == {
        'clawock-report-watchdog': report_watchdog.INFLIGHT_WAIT_S,
        'clawock-intraday-watchdog': intraday_watchdog.INFLIGHT_WAIT_S,
    }
    kinds = {}
    for job in contract()['jobs']:
        for watchdog in [job.get('watchdog'), *(job.get('extra_watchdogs') or [])]:
            if watchdog:
                kinds.setdefault(job['payload_profile'], set()).add(
                    cron_contract.watchdog_inflight_wait_s(watchdog))
    # Every report/intraday watchdog is recognised as waiting; the brief ones
    # (08:46 and the 09:05 miss detector) judge the minute they fire.
    assert kinds == {'report': {600}, 'intraday': {600}, 'brief': {0}}


@pytest.mark.parametrize(('profile', 'timeout_s'), [
    # 港股收盘报告 16:10, watchdog 16:30 + 600s wait: judges at 16:40.
    ('report', 1800),
    # 盘中盯盘 :03/:33, watchdogs :23/:53 + 600s wait: judge at +30 min.
    ('intraday', 1800),
])
def test_raising_a_timeout_past_the_watchdog_verdict_fails_the_contract(
        tmp_path, profile, timeout_s):
    data = json.loads((ROOT / 'config' / 'cron-schedules.json').read_text())
    data['payload_profiles'][profile]['timeout_seconds'] = timeout_s
    path = tmp_path / 'config' / 'cron-schedules.json'
    path.parent.mkdir()
    path.write_text(json.dumps(data))
    shutil.copytree(ROOT / 'config' / 'cron-payloads', tmp_path / 'config' / 'cron-payloads')

    with pytest.raises(ValueError, match='timeout boundary'):
        cron_contract.load_contract(path, workspace=tmp_path)

    data['payload_profiles'][profile]['timeout_seconds'] = timeout_s - 60
    path.write_text(json.dumps(data))
    cron_contract.load_contract(path, workspace=tmp_path)


@pytest.mark.parametrize('watchdog_expr, message', [
    ('33 9 * * 1-5', 'timeout boundary'),   # the job's own minute: judges at +0
    ('13 9 * * 1-5', 'no backstop'),        # only before the job: wraps to tomorrow
])
def test_a_watchdog_at_or_before_its_jobs_minute_fails_the_contract(tmp_path, watchdog_expr, message):
    """`(f - start) % 1440 or 1440` read both shapes as a day of headroom (#2592)."""
    data = json.loads((ROOT / 'config' / 'cron-schedules.json').read_text())
    job = next(j for j in data['jobs'] if j['name'] == '港股开盘报告')
    assert job['schedule']['expr'] == '33 9 * * 1-5'
    job['watchdog']['schedule']['expr'] = watchdog_expr
    path = tmp_path / 'config' / 'cron-schedules.json'
    path.parent.mkdir()
    path.write_text(json.dumps(data))
    shutil.copytree(ROOT / 'config' / 'cron-payloads', tmp_path / 'config' / 'cron-payloads')

    with pytest.raises(ValueError, match=message):
        cron_contract.load_contract(path, workspace=tmp_path)


def test_no_llm_slot_is_scheduled_on_the_hour_or_half_hour():
    """A slot that fires at :00 or :30 loses ~40% of its first attempts.

    Measured on this host over 2026-08-30..09-03, 1538 MiniMax requests, by
    the wall-clock minute the request was issued:

        :00 / :01 / :30 / :31   318 requests   125 header timeouts  39.3%
        every other minute     1220 requests     0 header timeouts   0.0%

    Controlling for prefix-cache warmth by counting only the *opening* request
    of a run leaves the same split (40.4% vs 1.7%). MiniMax holds an overloaded
    request 100-143s before it returns a 429 (see the calibration notes in
    the frozen fork transport), so its 60s header deadline turns
    the top-of-the-hour crowd into a two-minute dead run; the watchdog then
    re-dispatches off the boundary and succeeds. 港股收盘报告 moved to :10 on
    2026-08-25 for an unrelated reason (the HKEX CAS window) and has not timed
    out since — the natural experiment that this gate generalises.

    Memory Dreaming is the documented exception: 03:00 is outside the busy
    window and it has never timed out (17/17 green over the same span).
    """
    data = contract()
    off_peak = {'Memory Dreaming Promotion'}
    on_boundary = []
    for job in data['jobs']:
        if job['name'] in off_peak:
            continue
        schedules = [job['schedule']] if job.get('schedule') else []
        schedules += list((job.get('seasonal_schedules') or {}).values())
        for schedule in schedules:
            minute = schedule['expr'].split(' ', 1)[0]
            if minute.startswith('*/') or any(
                    part.isdigit() and int(part) % 30 == 0
                    for part in minute.split(',')):
                on_boundary.append(f"{job['name']}: {schedule['expr']}")
    assert not on_boundary, (
        'these slots fire at :00/:30, where ~40% of first attempts are lost: '
        + '; '.join(on_boundary))


def test_both_postflights_require_the_context_id():
    """#1279: the data block travels harness -> message, never through the model.

    That property holds only while `--context-id` is mandatory. The legacy shape
    it replaced — the model hands over the whole report and its copy of the block
    is verbatim-checked afterwards — was kept "until every payload passes
    --context-id", met that condition, and then sat unexercised: a branch no green
    run touches cannot be trusted to work when it is finally reached
    (fallback-branches-are-invisible-to-green-runs). Making the flag optional
    again would silently restore that shape, so the declaration is read out of the
    source rather than trusted to a comment beside it.
    """
    for relative in ('src/clawock/harness/report_postflight.py',
                     'src/clawock/harness/intraday_postflight.py'):
        tree = ast.parse((ROOT / relative).read_text(encoding='utf-8'))
        declarations = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == 'add_argument'
            and any(isinstance(a, ast.Constant) and a.value == '--context-id'
                    for a in node.args)
        ]
        assert len(declarations) == 1, f'{relative}: expected one --context-id'
        required = next((kw.value for kw in declarations[0].keywords
                         if kw.arg == 'required'), None)
        assert isinstance(required, ast.Constant) and required.value is True, (
            f'{relative}: --context-id must be required=True; an optional flag '
            'is the legacy whole-report input coming back')


def test_the_command_reference_does_not_offer_the_retired_legacy_shape():
    """#1547: #1279 made `--context-id` required in code, and the hand-written
    Mode 6/7 half of docs/reference/commands.md kept promising that omitting it
    falls back to the legacy whole-report mode — an invocation argparse now
    rejects with exit 2. The generator does not own that half, so pin it here.
    """
    doc = (ROOT / 'docs' / 'reference' / 'commands.md').read_text(encoding='utf-8')
    for command in ('report', 'intraday'):
        entries = [line for line in doc.splitlines()
                   if line.startswith(f'- **`clawock {command} postflight ')]
        assert len(entries) == 1, f'expected one `clawock {command} postflight` entry'
        usage = entries[0].split('`**', 1)[0]
        assert '--context-id' in usage, f'{command} postflight usage lost --context-id'
    assert '回落到 legacy' not in doc
    assert 'verbatim 拷贝 + postflight 首行验证' not in doc


def test_the_printed_brief_time_follows_the_cron_contract():
    """A printed time is a claim about when the work happened.

    #1278 moved the brief 08:00 -> 08:03 and left the markdown title, the
    WeChat/Telegram card and the watchdog's fallback card all saying 08:00 —
    three artifacts kcn reads every morning, each quietly three minutes wrong.
    Nothing caught it because the labels were string literals with no link to
    the schedule that produced them. Tie them together here, so moving the slot
    again either updates the constant or fails.

    Market times (HK opens 09:30, US closes 04:00 HKT) are NOT this: they are
    facts about the exchanges and do not move when our cron does.
    """
    from clawock import scheduling

    job = next(j for j in contract()['jobs']
               if j['name'] == scheduling.BRIEF_JOB_NAME)
    minute, hour = job['schedule']['expr'].split()[:2]
    assert f'{int(hour):02d}:{int(minute):02d}' == scheduling.BRIEF_SLOT_HKT, (
        'the brief cron moved but the time printed on the brief did not; '
        'update clawock.scheduling.BRIEF_SLOT_HKT')


def test_every_artifact_that_prints_the_brief_time_reads_the_constant():
    """The gate above is only worth having while nothing re-hardcodes the time.

    Counting the call sites is what keeps a coverage gate honest (#1273): a
    fourth artifact that prints its own literal would satisfy the constant check
    and still be wrong.
    """
    printers = {
        'src/clawock/harness/brief_render.py': 2,      # markdown title + card
        'src/clawock/harness/brief_card.py': 1,        # fallback card
        'src/clawock/harness/brief_watchdog.py': 2,    # rerun reason + miss alert (#2544)
    }
    for relative, expected in printers.items():
        source = (ROOT / relative).read_text(encoding='utf-8')
        assert source.count('BRIEF_SLOT_HKT') == expected + 1, (
            f'{relative}: expected {expected} use(s) of BRIEF_SLOT_HKT plus its '
            'import')
        assert '盘前深度简报｜{date} 08:' not in source.replace(' ', ''), (
            f'{relative}: a hard-coded brief time is back')


def test_the_readmes_print_the_brief_slot_the_cron_actually_fires():
    """The two READMEs are where a reader looks up when the brief runs.

    #1278 moved the slot and 7a6057bd5 chased the three delivered artifacts —
    markdown title, WeChat/Telegram card, watchdog fallback — plus the site and
    `docs/reference/commands.md`. Both READMEs kept saying 08:00, so the entry
    point most readers hit was the one place left three minutes wrong (#1727).
    The gates above tie the artifacts to the constant; markdown cannot import
    it, so this ties the prose to it instead.

    Other clock times in these files (HK 09:30, the US open and close) are
    exchange facts and do not move when our cron does — only the 08:xx hour is
    ours, so only it is asserted here.
    """
    from clawock import scheduling

    for name in ('README.md', 'README.zh.md',
                 'docs/how-the-desk-works.md', 'docs/how-the-desk-works.zh.md'):
        text = (ROOT / name).read_text(encoding='utf-8')
        assert scheduling.BRIEF_SLOT_HKT in text, (
            f'{name} no longer states the brief slot '
            f'{scheduling.BRIEF_SLOT_HKT}')
        stale = {
            printed for printed in re.findall(r'\b08:\d{2}\b', text)
            if printed != scheduling.BRIEF_SLOT_HKT
        }
        assert not stale, (
            f'{name} prints {sorted(stale)} for the morning slot while the cron '
            f'fires at {scheduling.BRIEF_SLOT_HKT}; update the prose or the '
            'constant')


@pytest.mark.parametrize('content', ['{"schema_version": 1, "events": [', '{"schema_version": 2, "events": []}'])
def test_an_unreadable_ledger_is_not_a_fresh_one(tmp_path, monkeypatch, content):
    """#2073: a torn (or unrecognised) ledger used to read as "no ledger": the
    epoch was re-anchored to the current slot and the old file overwritten,
    so the slots it had covered fell before monitoring start — green. The
    epoch now opens the retention window, and the file is kept aside."""
    local = tmp_path / 'local.json'
    local.write_text(content)
    monkeypatch.setattr(cron_heartbeat, 'LOCAL_PATH', local)
    monkeypatch.setattr(cron_heartbeat, 'PUBLIC_PATH', tmp_path / 'public.json')
    hkt = ZoneInfo('Asia/Hong_Kong')
    at = datetime(2026, 9, 28, 15, 34, tzinfo=hkt)

    cron_heartbeat.record('hk', 'started', at=at)

    ledger = json.loads(local.read_text())
    started = datetime.fromisoformat(ledger['monitoring_started_at'])
    assert started <= at - timedelta(hours=cron_heartbeat.KEEP_HOURS) + timedelta(seconds=1)
    assert [p.name for p in tmp_path.iterdir() if '.unreadable-' in p.name], \
        'the unreadable file is kept as evidence, not overwritten'
    coverage = cron_health.heartbeat_coverage(
        '盘中盯盘', ['10:00', '15:30'], 'Asia/Shanghai', at.astimezone(timezone.utc), ledger)
    assert coverage['monitored'] == ['10:00', '15:30'] and coverage['missing'] == ['10:00']


def test_an_absent_ledger_still_anchors_to_the_first_slot(tmp_path, monkeypatch):
    monkeypatch.setattr(cron_heartbeat, 'LOCAL_PATH', tmp_path / 'local.json')
    monkeypatch.setattr(cron_heartbeat, 'PUBLIC_PATH', tmp_path / 'public.json')
    at = datetime(2026, 9, 28, 15, 34, tzinfo=ZoneInfo('Asia/Hong_Kong'))
    cron_heartbeat.record('hk', 'started', at=at)
    ledger = json.loads((tmp_path / 'local.json').read_text())
    assert ledger['monitoring_started_at'] == '2026-09-28T15:30:00+08:00'


@pytest.mark.parametrize('watchdog_first', [False, True])
def test_watchdog_delivery_does_not_hide_a_publication_failure(tmp_path, monkeypatch, watchdog_first):
    monkeypatch.setattr(cron_heartbeat, 'LOCAL_PATH', tmp_path / 'local.json')
    monkeypatch.setattr(cron_heartbeat, 'PUBLIC_PATH', tmp_path / 'public.json')
    at = datetime(2026, 9, 30, 10, 3, tzinfo=ZoneInfo('Asia/Hong_Kong'))
    job, slot = cron_heartbeat.slot_for('hk', at)
    def postflight():
        return cron_heartbeat.record('hk', 'publish_failed', at=at, job_name=job, slot=slot,
                                     data_plane_status='commit_failed', dashboard_published=False,
                                     postflight_status='pass', telegram_sent=True)
    def watchdog():
        return cron_heartbeat.record('hk', 'completed', at=at + timedelta(minutes=10),
                                     job_name=job, slot=slot, watchdog_state='ok', telegram_sent=True)
    if watchdog_first:
        watchdog()
        event = postflight()
    else:
        postflight()
        event = watchdog()
    assert event['state'] == 'publish_failed'
    cron_heartbeat.publish()
    coverage = cron_health.heartbeat_coverage(job, ['10:03'], 'Asia/Hong_Kong',
                                             at + timedelta(hours=1), cron_heartbeat.load_ledger())
    assert coverage['healthy'] == []
    assert coverage['failed'] == ['10:03:publish_failed']
    # A real successful publication retry clears the failure.
    retry = cron_heartbeat.record('hk', 'completed', at=at + timedelta(minutes=20),
                                  job_name=job, slot=slot, data_plane_status='published',
                                  dashboard_published=True)
    assert retry['state'] == 'completed'
    assert watchdog()['state'] == 'completed'


def test_a_standalone_watchdog_success_without_publication_evidence_stays_healthy(tmp_path, monkeypatch):
    monkeypatch.setattr(cron_heartbeat, 'LOCAL_PATH', tmp_path / 'local.json')
    monkeypatch.setattr(cron_heartbeat, 'PUBLIC_PATH', tmp_path / 'public.json')
    at = datetime(2026, 9, 30, 10, 3, tzinfo=ZoneInfo('Asia/Hong_Kong'))
    event = cron_heartbeat.record('hk', 'watchdog_backstop', at=at,
                                 watchdog_state='deterministic_fallback', telegram_sent=True)
    assert event['state'] == 'watchdog_backstop'


def test_cron_turn_covers_actual_post_delivery_chain_and_reserve(tmp_path):
    from clawock import run_budgets as budgets
    from clawock.harness import _harness_common as common
    from clawock.publish import store, deploy
    assert store.PUBLISH_BUDGET_SECONDS == budgets.PUBLISH_BUDGET_SECONDS
    assert deploy.DEPLOY_REQUEST_TIMEOUT_SECONDS == budgets.DEPLOY_REQUEST_TIMEOUT_SECONDS
    # One list of steps, each the ceiling the code enforces; the budget is its sum (#2565).
    assert budgets.POST_DELIVERY_STEPS == {
        'gha_data_sync': common.GHA_SYNC_TIMEOUT_SECONDS,
        'dashboard_fetch': common.DASHBOARD_FETCH_TIMEOUT_SECONDS,
        'dashboard_lock_wait': common.DASHBOARD_LOCK_WAIT_SECONDS,
        'dashboard_build': common.DASHBOARD_BUILD_TIMEOUT_SECONDS,
        'decision_map': common.DECISION_MAP_TIMEOUT_SECONDS,
        'publish_generation': store.PUBLISH_BUDGET_SECONDS,
        'git_add_commit': 2 * common.GIT_STEP_TIMEOUT_SECONDS,
        'push': common.PUSH_TIMEOUT_SECONDS,
    }
    assert budgets.POST_DELIVERY_BUDGET_SECONDS == sum(budgets.POST_DELIVERY_STEPS.values())
    data = contract()
    minimum = budgets.POST_DELIVERY_BUDGET_SECONDS + budgets.PRE_DELIVERY_RESERVE_SECONDS
    for name in ('brief', 'report', 'intraday'):
        assert data['payload_profiles'][name]['timeout_seconds'] >= (
            budgets.POST_DELIVERY_BUDGET_SECONDS + budgets.pre_delivery_reserve_seconds(name)
            + budgets.CRON_BUDGET_HEADROOM_SECONDS)
    # Write the tracked file, not the loaded view: profiles name a model chain.
    data = json.loads((ROOT / 'config/cron-schedules.json').read_text())
    data['payload_profiles']['intraday']['timeout_seconds'] = minimum
    path = tmp_path / 'config/cron-schedules.json'
    path.parent.mkdir()
    path.write_text(json.dumps(data))
    shutil.copytree(ROOT / 'config/cron-payloads', tmp_path / 'config/cron-payloads')
    with pytest.raises(ValueError, match='post-delivery budget'):
        cron_contract.load_contract(path, workspace=tmp_path)


@pytest.mark.parametrize('season', ['daylight', 'standard'])
def test_a_watchdog_is_checked_in_every_season_not_only_the_current_one(
        tmp_path, season):
    """#2351: the check read each schedule through `effective_schedule()`, i.e.
    for the season in force today. The other season's watchdog times were never
    judged, so one set to fire with the run itself loaded cleanly until the
    clocks changed."""
    data = json.loads((ROOT / 'config' / 'cron-schedules.json').read_text())
    job = next(j for j in data['jobs'] if j['name'] == '美股收盘报告')
    run = job['seasonal_schedules'][season]
    minute, rest = run['expr'].split(' ', 1)
    # One minute after the run fires: far inside the run's timeout.
    job['watchdog']['seasonal_schedules'][season] = {
        **job['watchdog']['seasonal_schedules'][season],
        'expr': f'{int(minute) + 1} {rest}'}
    path = tmp_path / 'config' / 'cron-schedules.json'
    path.parent.mkdir()
    path.write_text(json.dumps(data))
    shutil.copytree(ROOT / 'config' / 'cron-payloads', tmp_path / 'config' / 'cron-payloads')

    with pytest.raises(ValueError, match=rf'\({season}\).*timeout boundary'):
        cron_contract.load_contract(path, workspace=tmp_path)


def test_gha_sync_keeps_local_data_when_data_plane_is_unavailable(tmp_path, monkeypatch):
    from clawock.harness import _harness_common as common

    local = tmp_path / "assets/data/sentiment.json"
    local.parent.mkdir(parents=True)
    local.write_text("previous")
    called = []

    def unavailable(self, into, *, names, timeout):
        called.append((self.branch, into, timeout))
        raise subprocess.TimeoutExpired("git fetch", timeout)

    monkeypatch.setattr(common.publish_store.GitBranchStore, "fetch", unavailable)
    assert common.sync_gha_data_files(tmp_path) == (
        False, "data-plane sidecars unavailable: TimeoutExpired",
    )
    assert called == [("data-plane", tmp_path, common.GHA_SYNC_TIMEOUT_SECONDS)]
    assert local.read_text() == "previous"


def test_network_dial_ten_seconds_larger_keeps_contract_loadable(monkeypatch):
    from clawock import run_budgets as budgets
    monkeypatch.setattr(cron_contract, 'POST_DELIVERY_BUDGET_SECONDS',
                        budgets.POST_DELIVERY_BUDGET_SECONDS + 10 * budgets.PUBLISH_NETWORK_CALLS)
    cron_contract.load_contract()


def test_heartbeat_job_identities_match_intraday_contract():
    at = datetime(2026, 10, 19, tzinfo=ZoneInfo('Asia/Hong_Kong'))
    for market in ('hk', 'us'):
        emitted = {cron_heartbeat.slot_for(market, at.replace(hour=hour))[0]
                   for hour in range(24)}
        declared = {job['name'] for job in contract()['jobs']
                    if job.get('payload_profile') == 'intraday' and job.get('market') == market}
        assert emitted == declared


def test_report_crons_load_market_analysis_alongside_writing_rules():
    data = contract()
    for job in data['jobs']:
        if job.get('payload_profile') not in ('report', 'intraday'):
            continue
        market = job['payload_vars']['market']
        name = f'skills/_shared/report-analysis-{market}.md'
        analysis = (ROOT / name).read_text()
        message = cron_contract.render_payload_message(data, job)
        assert name in message
        if job['payload_profile'] == 'report':
            assert 'skills/_shared/report-prose-rules.md' in message
        assert 30 <= len(analysis.splitlines()) <= 50
        assert '杠杆 ETF 衰减' in analysis
        if market == 'hk':
            for topic in ('南向资金', 'HIBOR', '恒科与纳指联动', 'T+0', '老千股', '00100 MINIMAX'):
                assert topic in analysis


def test_payload_document_guards_follow_the_rule_owner():
    data = contract()
    for profile in data['payload_profiles'].values():
        for path, rules in profile.get('required_documents', {}).items():
            document = (ROOT / path).resolve()
            assert document.is_relative_to(ROOT)
            text = document.read_text(encoding='utf-8')
            assert all(rule in text for rule in rules), path
    assert data['payload_profiles']['brief']['required_documents']


def test_dashboard_publisher_has_one_managed_crontab_row():
    contract = cron_contract.load_contract()
    spec = contract["dashboard_publish"]
    command = spec["command"]
    at = cron_contract.parse_at("2026-12-05T10:00:00+08:00")
    old = f"0,20,40 * * * * {command}\n"
    change, error = sync_us_cron_dst.publisher_change(contract, old, at)
    assert error is None
    assert change["to"] == {"expr": spec["schedule"]["expr"], "command": command}
    new = f"{change['to']['expr']} {command}\n"
    assert sync_us_cron_dst.publisher_change(contract, new, at) == (None, None)
    assert sync_us_cron_dst.publisher_change(contract, new + new, at)[1]


def test_brief_fallback_annotation_matches_the_primary_slot_and_first_attempt():
    from clawock import scheduling

    workflow = (ROOT / '.github/workflows/brief-fallback.yml').read_text(encoding='utf-8')
    first = re.search(r"^\s*- cron: '(\d+) (\d+) ", workflow, re.MULTILINE)
    assert first is not None
    minute, hour = map(int, first.groups())
    annotation = next(line for line in workflow.splitlines() if '工作日首档兜底' in line)
    assert f"首档兜底 {(hour + 8) % 24:02d}:{minute:02d} HKT" in annotation
    assert f"主 cron {scheduling.BRIEF_SLOT_HKT} HKT 启动" in annotation


@pytest.mark.parametrize('case', ['duplicate', 'reverse', 'missing', 'id'])
def test_dst_invalid_managed_jobs_abort_both_writers(case, monkeypatch):
    sync = sync_us_cron_dst
    data = contract()
    summer = datetime(2026, 7, 16, tzinfo=timezone.utc)
    winter = datetime(2026, 1, 16, tzinfo=timezone.utc)
    cron = _crontab_from_contract(data, summer)
    jobs = [job for job in data['jobs'] if job.get('seasonal_schedules')]
    live = [dict(name=j['name'], id=str(i), schedule=cron_contract.effective_schedule(j, summer))
            for i, j in enumerate(jobs)]
    live.extend([dict(name='unmanaged'), dict(name='unmanaged')])
    assert sync.desired_changes(data, live, cron, winter)[2] == []
    if case == 'missing':
        live.pop(0)
    elif case == 'id':
        live[0]['id'] = ' '
    else:
        live.append(dict(live[0], id='other', schedule=cron_contract.effective_schedule(jobs[0], winter)))
        if case == 'reverse':
            live.reverse()
    oc, wd, errors = sync.desired_changes(data, live, cron, winter)
    assert errors and jobs[0]['name'] in errors[0] and not oc and not wd
    monkeypatch.setattr(sys, 'argv', ['sync', '--apply', '--at', winter.isoformat()])
    monkeypatch.setattr(sync, 'load_contract', lambda: data)
    monkeypatch.setattr(sync, 'load_live_jobs', lambda: live)
    monkeypatch.setattr(sync.subprocess, 'check_output', lambda *a, **kw: cron)
    for writer in ('apply_openclaw', 'apply_crontab'):
        monkeypatch.setattr(sync, writer, lambda *a: pytest.fail('unexpected write'))
    assert sync.main() == 2


def test_payload_sync_rejects_missing_live_job_id():
    data = contract()
    summer = datetime(2026, 7, 16, tzinfo=timezone.utc)
    live = [dict(name=j['name'], id=str(i), schedule=cron_contract.effective_schedule(j, summer))
            for i, j in enumerate(data['jobs'])]
    live[0]['id'] = '  '
    changes, errors = sync_cron_payloads.desired_changes(data, live, summer)
    assert not changes and any('missing live job id' in err for err in errors)


@pytest.mark.parametrize("mode", ["ignored", "concurrent", "success"])
def test_dst_rechecks_crontab_and_verifies_after_apply(monkeypatch, mode):
    sync = sync_us_cron_dst
    data = contract()
    at = datetime(2026, 1, 16, tzinfo=timezone.utc)
    target = _crontab_from_contract(data, at)
    command = data["dashboard_publish"]["command"]
    old = "\n".join("1 1 * * * " + command if line.endswith(command) else line
                    for line in target.splitlines()) + "\n"
    assert old != target
    reads = iter([old, old + "# concurrent\n" if mode == "concurrent" else old,
                  target if mode == "success" else old])
    writes = []
    monkeypatch.setattr(sys, "argv", ["sync", "--apply", "--dashboard-publish-only", "--at", at.isoformat()])
    monkeypatch.setattr(sync.subprocess, "check_output", lambda *a, **kw: next(reads))
    monkeypatch.setattr(sync, "apply_crontab", lambda *args: writes.append(args) or [])
    assert sync.main() == (0 if mode == "success" else 2)
    assert len(writes) == int(mode != "concurrent")


def test_dst_edit_requires_runtime_readback(monkeypatch):
    sync = sync_us_cron_dst
    old = dict(expr="0 1 * * *", tz="UTC", exact=True)
    change = {"name": "a", "id": "one", "from": old, "to": dict(old, expr="0 2 * * *")}
    monkeypatch.setattr(sync, "load_live_jobs", lambda: [dict(id="one", name="a", schedule=dict(old, kind="cron"))])
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(sync.subprocess, "run", run)
    assert sync.apply_openclaw([change, change]) == ["a: schedule readback failed"]
    assert len(calls) == 1


@pytest.mark.parametrize("before,after,writes", [("changed", "", 0), ("old", "wrong", 1), ("old", "new", 1)])
def test_report_schedule_apply_guards(tmp_path, monkeypatch, before, after, writes):
    import sync_report_schedules as sync

    reads = iter([before, after])
    installed = []
    monkeypatch.setattr(sync, "read_crontab", lambda: next(reads))

    def install(command, **kwargs):
        installed.append(kwargs["input"])
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(sync.subprocess, "run", install)
    if after == "new":
        sync.write_crontab("new", expected="old", backup_dir=tmp_path)
    else:
        with pytest.raises(RuntimeError, match="changed before|readback failed"):
            sync.write_crontab("new", expected="old", backup_dir=tmp_path)
    assert installed == ["new"] * writes
    backup, = tmp_path.glob("crontab.bak.*")
    assert backup.read_text() == "old" and not backup.stat().st_mode & 0o077


def test_report_schedule_never_mixes_custom_and_default_contracts():
    import sync_report_schedules as sync

    with pytest.raises(SystemExit) as error:
        sync.main(["--apply", "--contract", "custom.json"])
    assert error.value.code == 2
