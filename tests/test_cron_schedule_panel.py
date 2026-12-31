"""The timetable panel reports the ledger's verdict — it never forms its own."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from clawock.publish.cron_schedule import timetable

HKT = ZoneInfo('Asia/Hong_Kong')


def _contract(expr='3,33 10-11 * * 1-5', name='盘中盯盘', harness='intraday --hk'):
    return {'jobs': [{'name': name, 'harness': harness,
                      'schedule': {'expr': expr, 'tz': 'Asia/Shanghai'}}]}


def _record(slot, status, job='盘中盯盘'):
    return {'job': job, 'slot': slot, 'final_product': {'status': status}}


def _states(result, job=0):
    return [cell['state'] for cell in result['jobs'][job]['slots']]


def test_the_panel_prints_the_ledgers_verdict_not_its_own():
    at = datetime(2026, 9, 3, 12, 0, tzinfo=HKT)  # Thursday, after every slot
    result = timetable(_contract(), [
        _record('2026-09-03T10:03:00+08:00', 'success'),
        _record('2026-09-03T10:33:00+08:00', 'recovered'),
        _record('2026-09-03T11:03:00+08:00', 'degraded'),
        _record('2026-09-03T11:33:00+08:00', 'failed'),
    ], now=at)

    assert _states(result) == ['ok', 'recovered', 'degraded', 'failed']


def test_last_success_comes_from_the_ledger_even_if_it_was_yesterday():
    at = datetime(2026, 9, 3, 12, 0, tzinfo=HKT)
    older = _record('2026-09-02T10:03:00+08:00', 'success')
    older['updated_at'] = '2026-09-02T10:08:00+08:00'
    result = timetable(_contract('3 10 * * 1-5'), [older,
        _record('2026-09-03T10:03:00+08:00', 'failed')], now=at)
    assert result['jobs'][0]['last_success_at'] == '2026-09-02T10:08:00+08:00'


def test_last_success_is_the_delivery_not_the_watchdogs_later_pass():
    # #2634: the 09:05 watchdog pass wrote `not_required` and moved updated_at.
    at = datetime(2026, 9, 3, 12, 0, tzinfo=HKT)
    record = _record('2026-09-03T10:03:00+08:00', 'success')
    record['stages'] = {
        'primary_delivery': {'status': 'success', 'at': '2026-09-03T10:26:00+08:00'},
        'watchdog_delivery': {'status': 'not_required', 'at': '2026-09-03T11:05:00+08:00'}}
    record['updated_at'] = '2026-09-03T11:05:00+08:00'
    result = timetable(_contract('3 10 * * 1-5'), [record], now=at)
    assert result['jobs'][0]['last_success_at'] == '2026-09-03T10:26:00+08:00'


def test_a_recovered_slot_was_delivered_when_the_watchdog_sent_it():
    at = datetime(2026, 9, 3, 12, 0, tzinfo=HKT)
    record = _record('2026-09-03T10:03:00+08:00', 'recovered')
    record['stages'] = {
        'primary_delivery': {'status': 'failed', 'at': '2026-09-03T10:09:00+08:00'},
        'watchdog_delivery': {'status': 'success', 'at': '2026-09-03T10:24:00+08:00'}}
    record['updated_at'] = '2026-09-03T10:40:00+08:00'
    result = timetable(_contract('3 10 * * 1-5'), [record], now=at)
    assert result['jobs'][0]['last_success_at'] == '2026-09-03T10:24:00+08:00'


def test_intraday_length_warning_is_named_on_the_panel():
    from clawock.publish.cron_schedule import _narrate_degraded

    record = _record('2026-09-03T10:03:00+08:00', 'degraded')
    postflight = {'issue_count': 1, 'escalating_count': 1,
                  'length_warnings': {'judgment': {'chars': 826, 'limit': 600}}}
    record['stages'] = {'postflight': postflight}

    note = _narrate_degraded(record)['text']
    assert '判断段 826 字' in note and '600' in note
    assert '可能有误' not in note
    postflight.update(issue_count=2, escalating_count=2)
    note = _narrate_degraded(record)['text']
    assert '另有 1 条' in note and 'postflight 日志' in note
    del postflight['length_warnings']
    note = _narrate_degraded(record)['text']
    assert 'postflight 日志' in note and '可能有误' not in note


def test_a_delivered_fallback_updates_delivery_time_and_stays_degraded():
    at = datetime(2026, 9, 3, 12, tzinfo=HKT)
    record = _record('2026-09-03T10:03:00+08:00', 'degraded')
    record['final_product']['fallback_only'] = True
    record['stages'] = {
        'primary_delivery': {'status': 'failed', 'at': '2026-09-03T10:09:00+08:00'},
        'watchdog_delivery': {'status': 'success', 'at': '2026-09-03T10:24:00+08:00'}}
    result = timetable(_contract('3 10 * * 1-5'), [record], now=at)
    assert result['jobs'][0]['last_success_at'] == '2026-09-03T10:24:00+08:00'
    assert _states(result) == ['degraded']


def test_an_unmapped_ledger_status_shows_as_unknown_not_as_green():
    """A default of 'ok' would render a status nobody has looked at as healthy."""
    at = datetime(2026, 9, 3, 12, 0, tzinfo=HKT)
    result = timetable(_contract('3 10 * * 1-5'),
                       [_record('2026-09-03T10:03:00+08:00', 'brand-new-status')],
                       now=at)

    assert _states(result) == ['unknown']


def test_a_slot_is_upcoming_before_it_fires_and_running_inside_its_grace():
    # A record for some other job: the ledger has content, it just has nothing
    # for these slots yet.
    result = timetable(_contract(), [_record('2026-09-03T09:33:00+08:00', 'success',
                                             job='港股开盘报告')],
                       now=datetime(2026, 9, 3, 10, 10, tzinfo=HKT))

    # 10:03 fired 7 minutes ago (grace 20) — still running, not a miss yet.
    assert _states(result) == ['running', 'upcoming', 'upcoming', 'upcoming']


def test_recent_delivery_waits_for_stage_record_without_hiding_a_real_fault():
    from clawock.publish.outcomes import summarize_records

    now = datetime.fromisoformat('2026-11-25T13:37:47.844967+08:00')
    delivered = '2026-11-25T05:37:42.220467+00:00'
    missing = 'postflight 未记录结果'
    contract = _contract('33 13 * * 1-5', name='港股午后快报')
    record = _record('2026-11-25T13:33:00+08:00', 'degraded', job='港股午后快报')
    record['stages'] = {
        'postflight': {'status': 'unknown'},
        'primary_delivery': {'status': 'success', 'at': delivered},
    }
    for age, reason, timetable_state in [
        (timedelta(0), missing, 'running'),
        (timedelta(minutes=20), missing, 'degraded'),
        (timedelta(0), '数据面 push 丢了 +1', 'degraded'),
    ]:
        record['final_product']['reason'] = reason
        at = now + age
        schedule = timetable(contract, [record], now=at)
        cell = schedule['jobs'][0]['slots'][0]
        summary = summarize_records([record], now=at)
        assert cell['state'] == timetable_state
        assert schedule['jobs'][0]['last_success_at'] == delivered
        if timetable_state == 'running':
            assert 'note' not in cell
            assert summary['counts'] == {'pending': 1}
            assert summary['recent'][0]['final_product']['status'] == 'pending'
            assert not summary['degraded_slots']
        else:
            assert cell['note']['disposition'] == 'needs_action'
            assert summary['counts'] == {'degraded': 1}
            assert summary['degraded_slots'][0]['reason'] == reason
        assert record['final_product'] == {'status': 'degraded', 'reason': reason}


def test_a_slot_past_its_grace_with_nothing_on_it_is_missed():
    result = timetable(_contract(), [_record('2026-09-03T09:33:00+08:00', 'success',
                                             job='港股开盘报告')],
                       now=datetime(2026, 9, 3, 10, 30, tzinfo=HKT))

    assert _states(result)[0] == 'missed'


def test_records_snap_to_the_grid_so_a_schedule_move_is_not_nine_outages():
    """#1278 shifted nine jobs by three minutes. The records written that day
    carry the OLD slot, so an exact join would call the whole day missed."""
    at = datetime(2026, 9, 3, 12, 0, tzinfo=HKT)
    result = timetable(_contract(), [
        _record('2026-09-03T10:00:00+08:00', 'success'),   # old grid
        _record('2026-09-03T10:30:00+08:00', 'success'),
    ], now=at)

    assert _states(result)[:2] == ['ok', 'ok']


def test_snapping_never_lets_one_record_answer_for_two_slots():
    """The tolerance is capped at half the gap, so a single run cannot light up
    its neighbour — which would turn one delivered report into two green slots."""
    at = datetime(2026, 9, 3, 12, 0, tzinfo=HKT)
    result = timetable(_contract(), [
        _record('2026-09-03T10:03:00+08:00', 'success'),
    ], now=at)

    assert _states(result) == ['ok', 'missed', 'missed', 'missed']


def test_a_job_the_ledger_cannot_see_is_not_reported_as_an_outage():
    """Memory Dreaming runs no harness, so the ledger will never carry a record
    for it however well it ran. Red every day trains the reader to ignore the
    panel. The criterion is the contract's `harness` field, not absence from a
    windowed ledger — absence there also describes a job idle for a few days."""
    at = datetime(2026, 9, 3, 12, 0, tzinfo=HKT)
    contract = _contract('0 3 * * *', name='Memory Dreaming Promotion', harness='—')

    result = timetable(contract, [_record('2026-09-03T10:03:00+08:00', 'success')],
                       now=at)

    assert result['jobs'][0]['unmonitored'] is True
    assert _states(result) == ['unmonitored']


def test_an_empty_ledger_hides_the_panel_rather_than_reporting_red():
    """A day we cannot speak about is not a day when nothing ran. Painting every
    past slot red would blame the cron for a bookkeeping gap."""
    at = datetime(2026, 9, 3, 12, 0, tzinfo=HKT)

    assert timetable(_contract(), [], now=at)['jobs'] == []


def test_a_day_the_job_does_not_fire_produces_no_row():
    """Saturday: the cron dow excludes it, so there is nothing to report — an
    empty row of grey lights would read as 'something should have happened'."""
    saturday = datetime(2026, 9, 5, 12, 0, tzinfo=HKT)
    ledger = [_record('2026-09-05T09:33:00+08:00', 'success', job='港股开盘报告')]

    assert timetable(_contract(), ledger, now=saturday)['jobs'] == []


def test_the_overview_projection_carries_the_timetable():
    """The first screen reads overview.json, not dashboard.json.

    A projection that drops the key renders an empty card forever and nothing
    fails — the same shape as the `window_hours` and `wechat_dropped_*` fields
    this file's neighbours had to add back after the card went out without them.
    """
    from clawock.publish.dashboard import compile_overview_projection

    projected = compile_overview_projection({'cron_schedule': {'jobs': [{'job': 'x'}]}})

    assert projected['cron_schedule'] == {'jobs': [{'job': 'x'}]}


# ── notes: 每个非 ok 灯配一句话，说的是账本已经知道的事，不重新判定 ──────

def _record_with(status, **stages):
    record = _record('2026-09-03T10:03:00+08:00', status)
    record['stages'] = stages
    return record


def test_a_recovered_slot_explains_the_watchdog_mechanism():
    result = timetable(_contract('3 10 * * 1-5'), [
        _record('2026-09-03T10:03:00+08:00', 'recovered'),
    ], now=datetime(2026, 9, 3, 12, 0, tzinfo=HKT))

    note = result['jobs'][0]['slots'][0]['note']
    assert note['disposition'] == 'watch'
    assert '首次投递超时' in note['text'] and '无需处理' in note['text']


def test_degraded_with_a_real_content_issue_reads_as_needs_action():
    """escalating_count > 0 is the exact field `_advisory_only` reads to call a
    slot degraded — the note must read the same field, not a different one."""
    record = _record_with('degraded', postflight={
        'issue_count': 3, 'escalating_count': 1, 'data_plane_status': 'published',
    }, primary_delivery={'wechat_ok': True, 'telegram_ok': True})
    result = timetable(_contract('3 10 * * 1-5'), [record],
                       now=datetime(2026, 9, 3, 12, 0, tzinfo=HKT))

    note = result['jobs'][0]['slots'][0]['note']
    assert note['disposition'] == 'needs_action'
    assert '3 条意见' in note['text'] and '1 条需核查' in note['text']


def test_wechat_drop_cannot_hide_escalating_content():
    record = _record_with('degraded', postflight={
        'issue_count': 2, 'escalating_count': 1, 'data_plane_status': 'published',
    }, primary_delivery={'wechat_ok': False, 'telegram_ok': True})
    result = timetable(_contract('3 10 * * 1-5'), [record],
                       now=datetime(2026, 9, 3, 12, 0, tzinfo=HKT))
    note = result['jobs'][0]['slots'][0]['note']
    assert note['disposition'] == 'needs_action'
    assert '1 条需核查' in note['text'] and '微信投递失败' in note['text']


def test_an_overlong_brief_is_named_as_length_not_as_possibly_wrong():
    """2026-09-11 08:03: the one escalating issue was the extreme-length flag,
    and the card said the delivered brief「可能有误」. Length is not content."""
    readability = {'status': 'extreme', 'bytes': 45799, 'extreme_bytes': 40000}
    alone = _record_with('degraded', postflight={
        'issue_count': 1, 'escalating_count': 1, 'readability': readability,
    }, primary_delivery={'wechat_ok': True, 'telegram_ok': True})
    note = timetable(_contract('3 10 * * 1-5'), [alone],
                     now=datetime(2026, 9, 3, 12, 0, tzinfo=HKT))['jobs'][0]['slots'][0]['note']
    assert note['disposition'] == 'needs_action'
    assert '45.8KB' in note['text'] and '40KB' in note['text']
    assert '可能有误' not in note['text']

    # A real content issue beside it still gets the generic warning, counted
    # without the length flag.
    both = _record_with('degraded', postflight={
        'issue_count': 3, 'escalating_count': 2, 'readability': readability,
    }, primary_delivery={'wechat_ok': True, 'telegram_ok': True})
    note = timetable(_contract('3 10 * * 1-5'), [both],
                     now=datetime(2026, 9, 3, 12, 0, tzinfo=HKT))['jobs'][0]['slots'][0]['note']
    assert '另有 1 条' in note['text'] and 'postflight 日志' in note['text']


def test_degraded_from_a_publish_lag_alone_reads_as_watch_not_needs_action():
    """The pattern behind every degraded slot on 2026-09-03: both channels
    delivered, content check clean, only the dashboard commit hadn't published
    yet when the ledger snapshotted. Self-heals within the next publish tick."""
    record = _record_with('degraded', postflight={
        'issue_count': 0, 'escalating_count': 0, 'data_plane_status': 'committed_local',
        'unpushed_commits': 1, 'unpushed_oldest_h': 0.1,
    }, primary_delivery={'wechat_ok': True, 'telegram_ok': True})
    result = timetable(_contract('3 10 * * 1-5'), [record],
                       now=datetime(2026, 9, 3, 12, 0, tzinfo=HKT))

    note = result['jobs'][0]['slots'][0]['note']
    assert note['disposition'] == 'watch'
    assert '发布还在排队' in note['text'] and '尚未确认' in note['text']


def test_degraded_from_a_wechat_drop_reads_as_known_not_fixed():
    record = _record_with('degraded', postflight={
        'issue_count': 0, 'escalating_count': 0, 'data_plane_status': 'published',
    }, primary_delivery={'wechat_ok': False, 'telegram_ok': True})
    result = timetable(_contract('3 10 * * 1-5'), [record],
                       now=datetime(2026, 9, 3, 12, 0, tzinfo=HKT))

    note = result['jobs'][0]['slots'][0]['note']
    assert note['disposition'] == 'known_not_fixed'
    assert '#771' in note['text']


def test_a_failed_slot_reads_as_needs_action():
    result = timetable(_contract('3 10 * * 1-5'), [
        _record('2026-09-03T10:03:00+08:00', 'failed'),
    ], now=datetime(2026, 9, 3, 12, 0, tzinfo=HKT))

    assert result['jobs'][0]['slots'][0]['note']['disposition'] == 'needs_action'


def test_a_missed_slot_reads_as_needs_action():
    result = timetable(_contract('3 10 * * 1-5'),
                       [_record('2026-09-03T09:33:00+08:00', 'success', job='港股开盘报告')],
                       now=datetime(2026, 9, 3, 10, 30, tzinfo=HKT))

    assert result['jobs'][0]['slots'][0]['note']['disposition'] == 'needs_action'


def test_ok_and_upcoming_slots_carry_no_note():
    """A note on a plainly-good light is a lie waiting to happen — nothing to
    explain means nothing gets attached, not an empty string."""
    result = timetable(_contract(), [
        _record('2026-09-03T10:03:00+08:00', 'success'),
    ], now=datetime(2026, 9, 3, 10, 40, tzinfo=HKT))

    for cell in result['jobs'][0]['slots']:
        assert 'note' not in cell, cell


def test_a_holiday_skip_and_a_quiet_slot_have_their_own_states():
    at = datetime(2026, 9, 3, 12, 0, tzinfo=HKT)
    result = timetable(_contract(), [
        _record('2026-09-03T10:03:00+08:00', 'skipped'),
        _record('2026-09-03T10:33:00+08:00', 'no_change'),
    ], now=at)
    assert _states(result)[:2] == ['closed', 'quiet']


def test_every_verdict_the_ledger_can_file_has_a_panel_state():
    from clawock.publish.cron_schedule import STATE_OF_VERDICT
    from clawock.publish.outcomes import ProductStatus

    assert set(STATE_OF_VERDICT) == set(ProductStatus)

    result = timetable(_contract('3 10 * * 1-5'), [
        _record('2026-09-03T10:03:00+08:00', 'artifact_only'),
    ], now=datetime(2026, 9, 3, 12, 0, tzinfo=HKT))
    cell = result['jobs'][0]['slots'][0]
    assert cell['state'] == 'unconfirmed' and cell['note']['disposition'] == 'watch'


def test_the_page_names_every_state_the_projection_emits():
    """#1854: the projection wrote `closed`, the page knew nine states and
    printed 状态未知 for it. The card is drawn by the first-screen bundle only
    (the detail bundle's unreachable copy was removed, #2638)."""
    import re
    from pathlib import Path
    from clawock.publish.cron_schedule import PANEL_STATES
    root = Path(__file__).resolve().parents[1]
    for bundle in ('dashboard.hero.js',):
        js = (root / 'site/assets/js' / bundle).read_text()
        table = re.search(r'const DH_SLOT = \{(.*?)\};', js, re.S).group(1)
        keys = set(re.findall(r'^\s*(\w+):', table, re.M))
        assert PANEL_STATES <= keys, (bundle, sorted(PANEL_STATES - keys))


def test_unconfirmed_delivery_has_warning_colour_and_is_counted_in_both_legends():
    from pathlib import Path
    import re
    root = Path(__file__).resolve().parents[1]
    css = (root / 'site/assets/css/dashboard.css').read_text()
    rules = re.findall(r'([^{}]+)\{([^{}]+)\}', css)
    for selector in ('.dh-slots i[data-s="unconfirmed"]', '.dh-key i[data-s="unconfirmed"]'):
        assert any(selector in selectors and 'background: var(--warning)' in body
                   for selectors, body in rules)
    for bundle in ('dashboard.hero.js',):
        js = (root / 'site/assets/js' / bundle).read_text()
        assert '["unconfirmed", n("unconfirmed"), "仅存档·投递未确认"]' in js


def test_failed_model_is_described_as_deterministic_fallback():
    from clawock.publish.cron_schedule import _note_for
    result = _note_for('degraded', {'stages': {
        'llm': {'status': 'failed'},
        'postflight': {'escalating_count': 1, 'issue_count': 1},
        'primary_delivery': {'wechat_ok': True, 'telegram_ok': True}}})
    assert result['disposition'] == 'needs_action'
    assert '确定性兜底' in result['text']
    assert '可能有误' not in result['text']


def test_old_publication_backlog_needs_action():
    from clawock.publish.cron_schedule import _note_for
    for count, oldest in [(3, 0.1), (1, 72)]:
        result = _note_for('degraded', {'stages': {
            'postflight': {'data_plane_status': 'push_failed',
                           'unpushed_commits': count, 'unpushed_oldest_h': oldest},
            'primary_delivery': {'wechat_ok': True, 'telegram_ok': True}}})
        assert result['disposition'] == 'needs_action'
        assert f'{count} 个提交' in result['text']


def test_publication_backlog_never_invents_missing_measurements():
    from clawock.publish.cron_schedule import _note_for
    for details in ({'unpushed_commits': 3}, {}):
        result = _note_for('degraded', {'stages': {
            'postflight': dict(data_plane_status='committed_local', **details),
            'primary_delivery': {'wechat_ok': True, 'telegram_ok': True}}})
        assert result['disposition'] == 'needs_action'
        assert '未测到' in result['text']
        assert '0.0 小时' not in result['text']
        assert '等待定时发布器追上' not in result['text']


def test_due_slots_without_a_record_are_counted_across_the_window():
    """The delivery readout counted only records, so a run that never wrote one
    was invisible once the day rolled over (#2546)."""
    from clawock.publish.cron_schedule import due_without_record

    at = datetime(2026, 9, 4, 9, 0, tzinfo=HKT)  # Friday morning, before today's slots
    records = [_record('2026-09-02T10:03:00+08:00', 'success'),   # the ledger starts here
               _record('2026-09-03T10:03:00+08:00', 'success'),
               _record('2026-09-03T10:33:00+08:00', 'skipped'),   # a closed market is a record
               _record('2026-09-03T11:03:00+08:00', 'failed')]    # a failure is a record too
    missing = due_without_record(_contract(), records, now=at, hours=36)

    # Thursday 11:33 never ran. Wednesday's later slots fall outside the 36h window.
    assert missing == [{'job': '盘中盯盘', 'slot': '2026-09-03T11:33:00+08:00'}]
    wider = due_without_record(_contract(), records, now=at, hours=60)
    assert [m['slot'][:16] for m in wider] == [
        '2026-09-02T10:33', '2026-09-02T11:03', '2026-09-02T11:33', '2026-09-03T11:33']


def test_due_slot_count_does_not_speak_for_time_the_ledger_never_saw():
    from clawock.publish.cron_schedule import due_without_record

    at = datetime(2026, 9, 4, 9, 0, tzinfo=HKT)
    # A ledger that begins Thursday 11:33 says nothing about Thursday's earlier slots,
    # an empty one says nothing at all, and a job without a harness writes no records.
    late = [_record('2026-09-03T11:33:00+08:00', 'success')]
    assert due_without_record(_contract(), late, now=at, hours=36) == []
    assert due_without_record(_contract(), [], now=at, hours=36) == []
    assert due_without_record(_contract(harness=None), late, now=at, hours=36) == []
    # Today's slot inside its grace is still running, not missing.
    in_grace = datetime(2026, 9, 4, 10, 10, tzinfo=HKT)
    full = [_record(f'2026-09-03T{slot}:00+08:00', 'success') for slot in ('10:03', '10:33', '11:03', '11:33')]
    assert due_without_record(_contract(), full, now=in_grace, hours=36) == []
    after_grace = datetime(2026, 9, 4, 10, 30, tzinfo=HKT)
    assert [m['slot'][:16] for m in due_without_record(_contract(), full, now=after_grace)] == ['2026-09-04T10:03']


def test_hk_half_day_close_and_afternoon_slots_without_record_are_closed_not_missed():
    from clawock.publish.cron_schedule import due_without_record
    from clawock.scheduling import load_contract

    contract = load_contract()
    # 2026-12-31 is an HK half-day (morning open, afternoon closed).
    half_day_now = datetime(2026, 12, 31, 16, 30, tzinfo=HKT)
    records = [
        _record('2026-12-31T08:03:00+08:00', 'success', job='盘前深度简报'),
        _record('2026-12-31T09:33:00+08:00', 'success', job='港股开盘报告'),
        _record('2026-12-31T10:03:00+08:00', 'no_change', job='盘中盯盘'),
        _record('2026-12-31T10:33:00+08:00', 'no_change', job='盘中盯盘'),
        _record('2026-12-31T11:03:00+08:00', 'no_change', job='盘中盯盘'),
        _record('2026-12-31T11:33:00+08:00', 'no_change', job='盘中盯盘'),
        _record('2026-12-31T12:03:00+08:00', 'success', job='港股午盘报告'),
    ]
    rows = {r['job']: r for r in timetable(contract, records, now=half_day_now)['jobs']}
    close_cell = rows['港股收盘报告']['slots'][0]
    assert close_cell['at'] == '16:10'
    assert close_cell['state'] == 'closed'
    assert close_cell['note']['disposition'] == 'normal'
    assert '半日市' in close_cell['note']['text']

    pm_cell = rows['港股午后快报']['slots'][0]
    assert pm_cell['state'] == 'closed'
    assert pm_cell['note']['disposition'] == 'normal'

    intraday_by_at = {c['at']: c for c in rows['盘中盯盘']['slots']}
    for slot in ('14:03', '14:33', '15:03', '15:33'):
        assert intraday_by_at[slot]['state'] == 'closed'

    missing = due_without_record(contract, records, now=half_day_now, hours=12)
    assert all(m['job'] not in {'港股收盘报告', '港股午后快报', '盘中盯盘'} for m in missing), missing

    # On a normal trading day, missing HK close report still reports missed / needs_action.
    normal_now = datetime(2026, 12, 30, 16, 35, tzinfo=HKT)
    normal_rows = {
        r['job']: r for r in timetable(
            contract, [_record('2026-12-30T12:03:00+08:00', 'success', job='港股午盘报告')],
            now=normal_now,
        )['jobs']
    }
    normal_close = normal_rows['港股收盘报告']['slots'][0]
    assert normal_close['state'] == 'missed'
    assert normal_close['note']['disposition'] == 'needs_action'

    # Full-day holiday (2026-12-25: both HK and US closed): brief and reports without records show closed.
    holiday_now = datetime(2026, 12, 25, 16, 35, tzinfo=HKT)
    holiday_rows = {
        r['job']: r for r in timetable(
            contract, [_record('2026-12-24T12:03:00+08:00', 'success', job='港股午盘报告')],
            now=holiday_now,
        )['jobs']
    }
    assert holiday_rows['盘前深度简报']['slots'][0]['state'] == 'closed'
    assert holiday_rows['港股收盘报告']['slots'][0]['state'] == 'closed'
