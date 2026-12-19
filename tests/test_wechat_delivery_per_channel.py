"""WeChat and Telegram are independent delivery targets, judged separately.

2026-09-17 08:03 HKT: the 盘前深度简报 postflight's WeChat send failed
(`sendMessage ret=-2 errmsg=prepare failed`) while its Telegram co-send landed.
The marker said so exactly:

    brief-sent-2026-09-17.json  {"sent_ok": false, "tg_ok": true, ...}

but two readers folded the channels together:

  * `already_delivered` answered "WeChat OR Telegram", so every later
    `clawock brief postflight` run skipped the send and reported
    `wechat_sent: true` — a WeChat success that was really Telegram's;
  * brief_watchdog at 08:33 saw `tg_ok` and logged "postflight cosend already
    delivered Telegram today — no backstop". WeChat was never retried and
    nothing told kcn it had missed.

The report and intraday postflights share `already_delivered`, and their
watchdogs share the Telegram-only verdict, so the same slot shape was silent
there too. Pinned here:

  A. a Telegram-only marker is NOT a WeChat delivery (all three postflights);
  B. the re-send owes WeChat alone — Telegram already has it, no second copy;
  C. the watchdog retries WeChat exactly once for THIS slot's confirmed failure,
     and alerts on Telegram when the retry fails too;
  D. none of that reaches past the slot: an ambiguous (missing/stale/other-day)
     marker keeps the 2026-07-09 no-WeChat-resend rule.
"""
import hashlib
import json
import sys
from pathlib import Path
from datetime import datetime, timedelta

import pytest

from clawock.harness import _watchdog_common as common

# The marker 2026-09-17's brief actually left behind (ts rewritten per test).
INCIDENT = {
    'sent_ok': False, 'tg_ok': True,
    'first_line': '📊 盘前深度简报｜2026-09-17 08:03 HKT  (USDHKD=7.8449)',
    'out': 'OutboundDeliveryError: sendMessage ret=-2 errmsg=prepare failed',
}


@pytest.fixture(autouse=True)
def _watchdog_log(isolated_watchdog_log):
    return isolated_watchdog_log


def _events(log_path):
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text().splitlines()]


def _now_ms(minutes_ago=0):
    return int((datetime.now() - timedelta(minutes=minutes_ago)).timestamp() * 1000)


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False))
    return path


# ── A. the idempotency guard ─────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _outcome_ledger_in_tmp(tmp_path, monkeypatch):
    # A landed backstop is noted on the outcome ledger (#2272); keep that ledger
    # out of the checkout.
    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(tmp_path / 'outcome-ws'))


def test_telegram_only_marker_is_not_a_wechat_delivery(tmp_path):
    marker = _write(tmp_path / 'brief-sent-2026-09-17.json', {'ts': _now_ms(), **INCIDENT})

    assert common.delivered_channels(marker) == (False, True)
    assert common.already_delivered(marker) is False, (
        'Telegram landing must not stop the WeChat re-send — this is the '
        '2026-09-17 brief that never reached WeChat')


def test_wechat_success_still_blocks_the_resend(tmp_path):
    """The 2026-07-11 retry-storm guard is unchanged for a real WeChat delivery."""
    marker = _write(tmp_path / 'm.json', {'ts': _now_ms(), 'sent_ok': True, 'tg_ok': False})
    assert common.already_delivered(marker) is True


def test_a_landed_watchdog_backstop_counts_as_wechat_delivered(tmp_path):
    marker = _write(tmp_path / 'm.json', {'ts': _now_ms(), **INCIDENT,
                                          'wechat_backstop': {'ok': True}})
    assert common.delivered_channels(marker) == (True, True)
    assert common.already_delivered(marker) is True


def test_intraday_window_still_bounds_both_channels(tmp_path):
    marker = _write(tmp_path / 'intraday-sent-hk.json',
                    {'ts': _now_ms(minutes_ago=25), 'sent_ok': True, 'tg_ok': True})
    assert common.delivered_channels(marker, within_ms=20 * 60 * 1000) == (False, False)


SLOT_1000 = '2026-09-18T10:00:00+08:00'
SLOT_1030 = '2026-09-18T10:30:00+08:00'


def test_intraday_marker_from_the_previous_slot_is_not_this_slot(tmp_path):
    """#1555: the 10:00 slot landed late (10:18); the 10:30 slot's postflight
    at 10:35 finds its marker 17min old — inside the window, but not a retry."""
    marker = _write(tmp_path / 'intraday-sent-hk.json',
                    {'ts': _now_ms(minutes_ago=17), 'sent_ok': True, 'tg_ok': True,
                     'slot': SLOT_1000})
    window = 20 * 60 * 1000
    assert common.delivered_channels(marker, within_ms=window, slot=SLOT_1030) == (False, False)
    assert common.already_delivered(marker, within_ms=window, slot=SLOT_1030) is False
    # A real retry of the same slot is still suppressed …
    assert common.already_delivered(marker, within_ms=window, slot=SLOT_1000) is True
    # … and a marker or caller without a slot keeps the window-only rule.
    assert common.already_delivered(marker, within_ms=window) is True
    legacy = _write(tmp_path / 'legacy.json',
                    {'ts': _now_ms(minutes_ago=17), 'sent_ok': True, 'tg_ok': True})
    assert common.already_delivered(legacy, within_ms=window, slot=SLOT_1030) is True


@pytest.mark.usefixtures("historical_publication_replay")
def test_intraday_postflight_sends_the_next_slot_after_a_late_one(tmp_path, monkeypatch):
    """intraday_postflight.main end-to-end at the send, external I/O stubbed."""
    from clawock.harness import intraday_postflight as postflight

    ctx = {'status': 'ok', 'date': '2026-09-18', 'context_id': 'c1030',
           'raw_wechat_block': '📈 港股盘中 10:30\nblock',
           'heartbeat': {'job': '盘中盯盘', 'slot': SLOT_1030}}
    monkeypatch.setattr(postflight, 'TMP', tmp_path)
    marker = postflight.delivery_receipts.receipt_path(tmp_path, 'intraday', market='hk')
    _write(marker, {'ts': _now_ms(minutes_ago=17), 'sent_ok': True, 'tg_ok': True,
                    'job': '盘中盯盘', 'slot': SLOT_1000, 'context_id': 'c1000'})
    sends = []
    stubs = {
        'load_context': lambda market: (ctx, None),
        'read_report_text': lambda market, text_file: ('prose', None),
        'assemble_message': lambda c, text: 'body',
        'validate': lambda *a, **kw: [],
        'normalize_intraday_insights': lambda path, **_kwargs: True,
        'publish_data_plane': lambda market, **_: ('current', False, None),
        'send_per_policy': lambda *a, **kw: (sends.append(a[1]), (True, 'ok', True))[1],
    }
    for name, value in stubs.items():
        monkeypatch.setattr(postflight, name, value)
    monkeypatch.setattr(postflight.trading_calendar, 'closed_reason', lambda *_a, **_k: None)
    monkeypatch.setattr(postflight.cron_heartbeat, 'record', lambda *a, **kw: None)
    monkeypatch.setattr(postflight.cron_heartbeat, 'unpushed_commits', lambda **_: 0)
    monkeypatch.setattr(postflight.cron_heartbeat, 'unpushed_oldest_hours', lambda: None)
    monkeypatch.setattr(postflight.intraday_delta, 'persist_delivered_state',
                        lambda *a, **kw: None)

    postflight.main(['--market', 'hk', '--context-id', 'c1030', '--text-file', 'unused'])

    assert sends == ['body'], 'the 10:30 slot was swallowed by the 10:00 receipt'
    assert json.loads(marker.read_text())['slot'] == SLOT_1030


# ── B. the re-send owes WeChat alone ─────────────────────────────────────────

def test_send_per_policy_skips_telegram_already_delivered():
    sent = {'wechat': 0, 'telegram': 0}

    def wechat(*_a, **_kw):
        sent['wechat'] += 1
        return True, 'ok'

    def telegram(*_a, **_kw):
        sent['telegram'] += 1
        return True, 'ok'

    ok, _out, tg_ok = common.send_per_policy(
        'brief', 'card', tag='brief', wechat=wechat, telegram=telegram,
        resolve=lambda: ('openclaw-weixin', 'kcn', 'acct'), telegram_done=True)

    assert (ok, tg_ok) == (True, True)
    assert sent == {'wechat': 1, 'telegram': 0}


def test_report_rerun_after_wechat_failure_resends_wechat_only(tmp_path, monkeypatch):
    """report_postflight end-to-end at the send: marker in, marker out."""
    from clawock.harness import report_postflight as postflight

    sent = {'wechat': 0, 'telegram': 0}
    monkeypatch.setattr(postflight, 'TMP', tmp_path)
    monkeypatch.setattr(postflight, 'resolve_wechat_target',
                        lambda market: ('openclaw-weixin', 'kcn', 'acct'))
    monkeypatch.setattr(postflight, 'send_wechat',
                        lambda *a, **kw: (sent.__setitem__('wechat', sent['wechat'] + 1),
                                          (True, 'sent'))[1])
    monkeypatch.setattr(postflight, 'cosend_telegram',
                        lambda *a, **kw: (sent.__setitem__('telegram', sent['telegram'] + 1),
                                          (True, 'sent'))[1])
    marker = _write(tmp_path / 'report-sent-hk-open-2026-09-17.json',
                    {'ts': _now_ms(), **INCIDENT})
    assert postflight.already_delivered(marker) is False
    _, telegram_done = postflight.delivered_channels(marker)

    postflight.deliver_wechat('hk', 'open', '2026-09-17', '', 'title\nbody',
                              telegram_done=telegram_done)

    assert sent == {'wechat': 1, 'telegram': 0}
    rewritten = json.loads(marker.read_text())
    assert (rewritten['sent_ok'], rewritten['tg_ok']) == (True, True)


@pytest.mark.parametrize('broken', ['input_error', 'preflight_error'])
def test_a_retry_with_broken_input_keeps_the_delivered_slots_stages(
        tmp_path, monkeypatch, broken):
    """#2961: an auto-retry asks whether the slot shipped before it files a failure."""
    from clawock.harness import report_postflight as postflight

    writes = []
    monkeypatch.setattr(postflight, 'TMP', tmp_path)
    monkeypatch.setattr(postflight.trading_calendar, 'closed_reason', lambda *a, **kw: None)
    monkeypatch.setattr(postflight.trading_calendar, 'hkt_today',
                        lambda: datetime(2026, 10, 14).date())
    monkeypatch.setattr(postflight.workflow_outcomes, 'slot_for_job',
                        lambda job: '2026-10-14T09:33:00+08:00')
    monkeypatch.setattr(postflight.workflow_outcomes, 'record_stage',
                        lambda job, stage, status, **kw: writes.append((stage, status)))
    monkeypatch.setattr(postflight, 'send_wechat',
                        lambda *a, **kw: pytest.fail('a delivered slot must not be re-sent'))
    prose = tmp_path / 'prose.md'
    if broken == 'preflight_error':
        prose.write_text('prose')
        monkeypatch.setattr(postflight, 'load_context',
                            lambda *a: (None, 'context missing'))
    argv = ['--market', 'hk', '--phase', 'open', '--context-id', 'c1',
            '--text-file', str(prose)]

    assert postflight.main(argv) == 2
    assert ('postflight', 'failed') in writes, 'a slot that never shipped still fails'

    writes.clear()
    _write(tmp_path / 'report-sent-hk-open-2026-10-14.json', {'ts': _now_ms(), 'sent_ok': True})
    assert postflight.main(argv) == 0
    assert writes == []



@pytest.mark.usefixtures("historical_publication_replay")
def test_a_retry_whose_prose_is_rejected_files_no_stage_over_the_delivered_slot(
        tmp_path, monkeypatch):
    """#2961 through the validation door: a retry's rejected prose is not what shipped.

    The stale-generation branch is the retry that re-ran preflight under prose
    written for the delivered context. It still commits the data plane.
    """
    from clawock.harness import report_postflight as postflight

    writes, commits = [], []
    monkeypatch.setattr(postflight, 'TMP', tmp_path)
    monkeypatch.setattr(postflight.trading_calendar, 'closed_reason', lambda *a, **kw: None)
    monkeypatch.setattr(postflight.trading_calendar, 'hkt_today',
                        lambda: datetime(2026, 10, 14).date())
    monkeypatch.setattr(postflight.workflow_outcomes, 'slot_for_job',
                        lambda job: '2026-10-14T09:33:00+08:00')
    monkeypatch.setattr(postflight.workflow_outcomes, 'record_stage',
                        lambda job, stage, status, **kw: writes.append((stage, status)))
    monkeypatch.setattr(postflight, 'send_wechat',
                        lambda *a, **kw: pytest.fail('a delivered slot must not be re-sent'))
    monkeypatch.setattr(postflight, 'load_context', lambda *a: ({
        'status': 'ok', 'context_id': 'rerun', 'title': 't', 'commit_msg': 'm',
        'raw_wechat_block': 'block'}, None))
    monkeypatch.setattr(postflight, 'maybe_commit',
                        lambda product, msg: commits.append(product) or (True, 'committed'))
    monkeypatch.setattr(postflight.cron_heartbeat, 'unpushed_commits', lambda **kw: 0)
    monkeypatch.setattr(postflight.cron_heartbeat, 'unpushed_oldest_hours', lambda: 0)
    prose = tmp_path / 'prose.md'
    prose.write_text('prose')
    _write(tmp_path / 'report-sent-hk-open-2026-10-14.json',
           {'ts': _now_ms(), 'sent_ok': True, 'tg_ok': True, 'delivery_state': 'delivered'})

    postflight.main(['--market', 'hk', '--phase', 'open', '--context-id', 'delivered',
                     '--text-file', str(prose)])

    assert commits == ['fail']
    assert writes == []

# ── C. the watchdog WeChat backstop ──────────────────────────────────────────

def _senders(wechat_ok=True):
    calls = {'wechat': [], 'telegram': []}

    def wechat(channel, to, account, message, dry_run=False):
        calls['wechat'].append(message)
        return (True, 'sent') if wechat_ok else (False, 'ret=-2 errmsg=prepare failed')

    def telegram(target, message, dry_run):
        calls['telegram'].append(message)
        return True, 'sent'

    return calls, dict(wechat=wechat, telegram=telegram,
                       resolve=lambda *a: ('openclaw-weixin', 'kcn', 'acct'))


def test_backstop_retries_wechat_once_and_records_it(tmp_path, isolated_watchdog_log):
    marker_path = _write(tmp_path / 'brief-sent-2026-09-17.json', {'ts': _now_ms(), **INCIDENT})
    flag = tmp_path / 'watchdog-brief-wechat-2026-09-17.done'
    calls, senders = _senders(wechat_ok=True)

    marker = json.loads(marker_path.read_text())
    assert common.wechat_backstop('brief', 'brief', 'card', marker, marker_path,
                                  flag, False, **senders) is True
    # a second pass (or a second watchdog) must not double it
    assert common.wechat_backstop('brief', 'brief', 'card', marker, marker_path,
                                  flag, False, **senders) is None

    assert calls == {'wechat': ['card'], 'telegram': []}
    rewritten = json.loads(marker_path.read_text())
    assert rewritten['sent_ok'] is False, "the postflight's own result stays countable"
    assert rewritten['wechat_backstop']['ok'] is True
    assert common.already_delivered(marker_path) is True
    assert [e['action'] for e in _events(isolated_watchdog_log)][0] == 'wechat-backstop'
    event = _events(isolated_watchdog_log)[0]
    assert event['body_chars'] == 4
    assert event['body_sha256'] == hashlib.sha256(b'card').hexdigest()
    assert event['body_source'] == 'unspecified'


def test_a_second_checkout_cannot_back_the_same_slot_up_again(
        tmp_path, monkeypatch, isolated_watchdog_log):
    # #2291: the O_EXCL flag lived under each checkout, so two trees sent twice.
    monkeypatch.setenv('CLAWOCK_DELIVERY_STATE_DIR', str(tmp_path / 'host-state'))
    calls, senders = _senders(wechat_ok=True)
    results = []
    for tree in ('treeA', 'treeB'):
        tmp = tmp_path / tree
        tmp.mkdir()
        marker_path = _write(tmp / 'brief-sent-2026-09-17.json', {'ts': _now_ms(), **INCIDENT})
        results.append(common.wechat_backstop(
            'brief', 'brief', 'card', json.loads(marker_path.read_text()), marker_path,
            tmp / 'watchdog-brief-wechat-2026-09-17.done', False, **senders))

    assert results == [True, None]
    assert calls['wechat'] == ['card']
    assert any('another checkout' in (e.get('reason') or '')
               for e in _events(isolated_watchdog_log))


def test_failed_backstop_alerts_kcn_on_telegram(tmp_path, isolated_watchdog_log):
    marker_path = _write(tmp_path / 'brief-sent-2026-09-17.json', {'ts': _now_ms(), **INCIDENT})
    calls, senders = _senders(wechat_ok=False)

    assert common.wechat_backstop('brief', 'brief', 'card', json.loads(marker_path.read_text()),
                                  marker_path, tmp_path / 'flag', False, **senders) is False

    assert len(calls['wechat']) == 1
    assert len(calls['telegram']) == 1 and '微信未送达' in calls['telegram'][0]
    assert 'prepare failed' in calls['telegram'][0]
    assert json.loads(marker_path.read_text())['wechat_backstop']['ok'] is False
    assert any(e['action'] == 'wechat-miss-alert' for e in _events(isolated_watchdog_log))


def test_a_repeated_wechat_miss_alerts_once_per_channel_until_it_recovers(tmp_path, isolated_watchdog_log):
    """2026-09-25: ret=-2 on every intraday slot put a 微信未送达 alert on
    Telegram after every card. Later misses the same day are logged, not sent."""
    calls, senders = _senders(wechat_ok=False)
    for slot in ('1000', '1030', '1100'):
        marker_path = _write(tmp_path / f'intraday-sent-hk-{slot}.json', {'ts': _now_ms(), **INCIDENT})
        common.wechat_backstop('intraday', 'intraday-hk', 'card',
                               json.loads(marker_path.read_text()), marker_path,
                               tmp_path / f'watchdog-intraday-hk-{slot}-wechat.done',
                               False, **senders)
    assert len(calls['wechat']) == 3, 'each slot still gets its one WeChat retry'
    assert len(calls['telegram']) == 1
    actions = [e['action'] for e in _events(isolated_watchdog_log)]
    assert actions.count('wechat-miss-alert-suppressed') == 2
    # #2292: the allowance belongs to the channel — another tag hitting the same
    # outage is the same condition, not a second alert.
    marker_path = _write(tmp_path / 'report-sent.json', {'ts': _now_ms(), **INCIDENT})
    common.wechat_backstop('report', 'report-hk-mid', 'card', json.loads(marker_path.read_text()),
                           marker_path, tmp_path / 'watchdog-report.done', False, **senders)
    assert len(calls['telegram']) == 1
    # ...and a recovery re-arms it: the next miss is a new event.
    _, healthy = _senders(wechat_ok=True)
    marker_path = _write(tmp_path / 'brief-sent.json', {'ts': _now_ms(), **INCIDENT})
    assert common.wechat_backstop('brief', 'brief', 'card', json.loads(marker_path.read_text()),
                                  marker_path, tmp_path / 'watchdog-brief.done', False,
                                  **healthy) is True
    marker_path = _write(tmp_path / 'report-us.json', {'ts': _now_ms(), **INCIDENT})
    common.wechat_backstop('report', 'report-us-close', 'card', json.loads(marker_path.read_text()),
                           marker_path, tmp_path / 'watchdog-report-us.done', False, **senders)
    assert len(calls['telegram']) == 2


@pytest.mark.parametrize('marker', [
    None,
    {'sent_ok': True, 'tg_ok': True},
    {'tg_ok': True},                       # no WeChat verdict recorded: ambiguous
    {**INCIDENT, 'wechat_backstop': {'ok': True}},
])
def test_backstop_only_acts_on_a_recorded_wechat_failure(tmp_path, marker):
    calls, senders = _senders()
    assert common.wechat_backstop('brief', 'brief', 'card', marker, tmp_path / 'm.json',
                                  tmp_path / 'flag', False, **senders) is None
    assert calls == {'wechat': [], 'telegram': []}


def test_dry_run_sends_nothing_real_and_leaves_no_trace(tmp_path):
    marker_path = _write(tmp_path / 'm.json', {'ts': _now_ms(), **INCIDENT})
    before = marker_path.read_text()
    _calls, senders = _senders()
    common.wechat_backstop('brief', 'brief', 'card', INCIDENT, marker_path,
                           tmp_path / 'flag', True, **senders)
    assert not (tmp_path / 'flag').exists()
    assert marker_path.read_text() == before


# ── The 2026-09-17 incident through brief_watchdog.main ─────────────────────

def _wire_brief_watchdog(monkeypatch, tmp_path, wechat_ok=True):
    from clawock.harness import brief_watchdog as watchdog

    today = watchdog.trading_calendar.hkt_today().isoformat()
    calls = {'wechat': [], 'telegram': []}
    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(tmp_path))
    monkeypatch.setattr(watchdog, 'WS', tmp_path)
    monkeypatch.setattr(watchdog.trading_calendar, 'closed_reason', lambda *a, **kw: None)
    monkeypatch.setattr(watchdog, 'build_brief_card', lambda _today, **_kwargs: '📊 盘前深度简报 card')
    monkeypatch.setattr(watchdog, 'resolve_wechat_target',
                        lambda *a: ('openclaw-weixin', 'kcn', 'acct'))
    monkeypatch.setattr(watchdog, 'send_wechat',
                        lambda c, t, a, message, dry_run=False: (
                            calls['wechat'].append(message),
                            (True, 'sent') if wechat_ok else (False, 'ret=-2'))[1])
    monkeypatch.setattr(watchdog, 'send_telegram',
                        lambda target, message, dry_run: (
                            calls['telegram'].append(message), (True, 'sent'))[1])
    monkeypatch.setattr('sys.argv', ['brief_watchdog.py'])
    brief = tmp_path / 'memory' / f'{today}-pre-open.md'
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text('# brief')
    return watchdog, today, calls


def test_brief_watchdog_retries_wechat_when_only_telegram_landed(
        tmp_path, monkeypatch, isolated_watchdog_log):
    """The exact 08:33 pass of 2026-09-17: WeChat failed, Telegram landed."""
    watchdog, today, calls = _wire_brief_watchdog(monkeypatch, tmp_path)
    tmp = tmp_path / 'memory' / '.tmp'
    _write(tmp / f'brief-sent-{today}.json', {'ts': _now_ms(minutes_ago=22), **INCIDENT})

    assert watchdog.main() == 0

    assert calls['wechat'] == ['📊 盘前深度简报 card'], 'WeChat must be retried'
    assert calls['telegram'] == [], 'Telegram already has the card — no mirror, no alert'
    actions = [e['action'] for e in _events(isolated_watchdog_log)]
    # WeChat retried first; the Telegram half still gets its own (unchanged) verdict
    assert actions == ['wechat-backstop', 'ok'], actions
    assert (tmp / f'watchdog-brief-wechat-{today}.done').exists()

    # the 09:05-ish re-run of the same pass does not send WeChat a second time
    assert watchdog.main() == 0
    assert len(calls['wechat']) == 1


def test_brief_watchdog_alerts_when_the_wechat_retry_fails(
        tmp_path, monkeypatch, isolated_watchdog_log):
    watchdog, today, calls = _wire_brief_watchdog(monkeypatch, tmp_path, wechat_ok=False)
    _write(tmp_path / 'memory' / '.tmp' / f'brief-sent-{today}.json',
           {'ts': _now_ms(minutes_ago=22), **INCIDENT})

    assert watchdog.main() == 0

    assert len(calls['wechat']) == 1
    assert len(calls['telegram']) == 1 and '微信未送达' in calls['telegram'][0]


@pytest.mark.parametrize('case', ['stale', 'other-day'])
def test_brief_watchdog_uses_the_receipt_date_not_its_age(tmp_path, monkeypatch, case):
    """Today's dated receipt remains this card; yesterday's cannot match."""
    watchdog, today, calls = _wire_brief_watchdog(monkeypatch, tmp_path)
    tmp = tmp_path / 'memory' / '.tmp'
    if case == 'stale':
        _write(tmp / f'brief-sent-{today}.json', {'ts': _now_ms(minutes_ago=90), **INCIDENT})
    else:
        yesterday = (datetime.fromisoformat(today) - timedelta(days=1)).date().isoformat()
        _write(tmp / f'brief-sent-{yesterday}.json', {'ts': _now_ms(minutes_ago=5), **INCIDENT})

    assert watchdog.main() == 0

    assert len(calls['wechat']) == (1 if case == 'stale' else 0)
    if case == 'stale':
        assert calls['telegram'] == [], 'a confirmed Telegram send is not repeated'


# ── The same slot shape on report / intraday watchdogs ──────────────────────

def test_report_watchdog_identity_no_longer_requires_telegram():
    from clawock.harness import report_watchdog

    marker = {**INCIDENT, 'tg_ok': False, 'context_id': 'abc'}
    assert report_watchdog.slot_delivered(marker, 'abc', 'x', _now_ms())[0] is False
    assert report_watchdog.marker_matches_slot(marker, 'abc', 'x', _now_ms())[0] is True
    assert report_watchdog.marker_matches_slot(marker, 'other', 'x', _now_ms())[0] is False


def test_intraday_watchdog_identity_no_longer_requires_telegram():
    from clawock.harness import intraday_watchdog

    marker = {**INCIDENT, 'tg_ok': False, 'job': '盘中盯盘',
              'slot': '2026-09-17T10:30:00+08:00', 'context_id': 'abc'}
    args = ('盘中盯盘', '2026-09-17T10:30:00+08:00', 'x', _now_ms())
    assert intraday_watchdog.marker_covers_slot(marker, *args, ctx_id='abc') is False
    assert intraday_watchdog.marker_matches_slot(marker, *args, ctx_id='abc') is True
    assert intraday_watchdog.marker_matches_slot(
        marker, '盘中盯盘', '2026-09-17T11:00:00+08:00', 'x', _now_ms(), ctx_id='abc') is False


# ── E. the backstop re-sends the report itself, not the bare data block (#2050) ─

def test_a_failed_wechat_send_records_the_payload_it_tried(tmp_path, monkeypatch):
    from clawock.harness import report_postflight as postflight

    monkeypatch.setattr(postflight, 'TMP', tmp_path)
    monkeypatch.setattr(postflight, 'resolve_wechat_target',
                        lambda market: ('openclaw-weixin', 'kcn', 'acct'))
    monkeypatch.setattr(postflight, 'cosend_telegram', lambda *a, **kw: (True, 'sent'))
    outcomes = iter([(False, 'ret=-2 errmsg=prepare failed'), (True, 'sent')])
    monkeypatch.setattr(postflight, 'send_wechat', lambda *a, **kw: next(outcomes))
    marker = tmp_path / 'report-sent-hk-close-2026-09-27.json'

    postflight.deliver_wechat('hk', 'close', '2026-09-27', '🟢 ', 'title\n▎情绪面\n正文')
    assert json.loads(marker.read_text())['wechat_body'] == '🟢 title\n▎情绪面\n正文'

    postflight.deliver_wechat('hk', 'close', '2026-09-27', '🟢 ', 'title\n▎情绪面\n正文',
                              telegram_done=True)
    assert 'wechat_body' not in json.loads(marker.read_text()), 'a landed send stays small'


def test_report_watchdog_backstop_sends_the_recorded_report(
        tmp_path, monkeypatch, isolated_workflow_ledger):
    """Prose mode: the transcript holds a postflight status line, so the old
    body source always came back empty and WeChat got the data block under
    「报告文本不在会话里」 while the validated report was on disk."""
    from clawock.harness import report_watchdog as watchdog

    today = datetime.now(watchdog.HKT).strftime('%Y-%m-%d')
    tmp = tmp_path / 'memory' / '.tmp'
    block = '🇭🇰 港股收盘 | 16:10\n\n| 00100 | -8.1% |'
    _write(tmp / f'report-context-hk-close-{today}.json', {
        'status': 'ok', 'market': 'hk', 'phase': 'close', 'raw_wechat_block': block,
        'context_id': 'ctx-1', 'generated_at': datetime.now(watchdog.HKT).isoformat()})
    report = f'🌙 港股收盘报告\n\n{block}\n\n▎情绪面\n00100 领跌。'
    _write(tmp / f'report-sent-hk-close-{today}.json', {
        'ts': _now_ms(), 'sent_ok': False, 'tg_ok': True, 'first_line': '🌙 港股收盘报告',
        'context_id': 'ctx-1', 'market': 'hk', 'phase': 'close', 'wechat_body': report,
        'out': 'ret=-2 errmsg=prepare failed'})
    calls, senders = _senders()
    monkeypatch.setattr(watchdog, 'WS', tmp_path)
    monkeypatch.setattr(watchdog, 'find_job_id', lambda name: 'job-hk')
    monkeypatch.setattr(watchdog, 'today_runs',
                        lambda job_id: [{'runAtMs': _now_ms(), 'sessionId': 's', 'summary': ''}])
    monkeypatch.setattr(watchdog, 'wait_out_inflight',
                        lambda ctx, last, **kw: (ctx, last, False))
    monkeypatch.setattr(watchdog, 'send_wechat', senders['wechat'])
    monkeypatch.setattr(watchdog, 'send_telegram', senders['telegram'])
    monkeypatch.setattr(watchdog, 'resolve_wechat_target', senders['resolve'])
    monkeypatch.setattr(sys, 'argv', ['report_watchdog.py', '--market', 'hk', '--phase',
                                      'close', '--job-name', '港股收盘报告'])

    assert watchdog.main() == 0
    assert calls['wechat'] == [report]


def test_report_backstop_records_where_the_retried_body_came_from(monkeypatch):
    """#3443: receipt / transcript / deterministic block must not look alike."""
    from clawock.harness import report_watchdog as rw

    marker = {"sent_ok": False, "wechat_body": "EXACT REPORT"}
    assert rw._backstop_body(marker, "sid", "first", {}, "tag") == ("EXACT REPORT", "receipt")

    monkeypatch.setattr(rw, "transcript_loop_score", lambda _sid: (0, ""))
    monkeypatch.setattr(rw, "last_report_text", lambda _sid, _first: "TRANSCRIPT")
    assert rw._backstop_body({}, "sid", "first", {}, "tag") == ("TRANSCRIPT", "transcript")

    monkeypatch.setattr(rw, "transcript_loop_score", lambda _sid: (rw.LOOP_THRESHOLD, ""))
    monkeypatch.setattr(rw, "fallback_block", lambda _ctx: "BLOCK")
    monkeypatch.setattr(rw, "deterministic_fallback", lambda *_a, **_k: "FALLBACK")
    monkeypatch.setattr(rw, "last_report_text",
                        lambda *_a: (_ for _ in ()).throw(AssertionError("looped transcript must not be used")))
    assert rw._backstop_body({}, "sid", "first", {}, "tag") == ("FALLBACK", "deterministic_fallback")


def test_brief_postflight_keeps_the_failed_wechat_bytes():
    """#3443: the sibling postflights already record the exact failed body."""
    source = (Path(__file__).resolve().parents[1]
              / "src/clawock/harness/brief_postflight.py").read_text(encoding="utf-8")
    assert "**delivery_receipts.failed_wechat_body(wechat_ok, message)" in source


@pytest.mark.parametrize('first_actor', ['retry', 'backstop'])
def test_report_retry_and_wechat_backstop_arbitrate_same_slot_once(
        tmp_path, monkeypatch, first_actor):
    """#4204: concurrent report retry and wechat_backstop share the slot claim
    and re-read the marker under it, so WeChat is sent at most once and the
    loser never overwrites the winner's receipt."""
    import threading
    import time
    from clawock.harness import report_postflight as rp

    today = '2026-12-07'
    marker_path = _write(
        tmp_path / f'report-sent-hk-open-{today}.json',
        {
            'ts': _now_ms(), 'sent_ok': False, 'tg_ok': True,
            'first_line': 'REPORT BODY', 'context_id': 'ctx',
            'context_generated_at': '2026-12-07T09:00:00+08:00',
            'market': 'hk', 'phase': 'open', 'delivery_state': 'delivered',
        },
    )
    claim_path = tmp_path / f'report-send-hk-open-{today}.claim'
    flag_path = tmp_path / f'watchdog-hk-open-{today}-wechat.done'
    sent = []
    sent_lock = threading.Lock()
    checked = threading.Barrier(2)
    first_entered = threading.Event()

    def _send(source, _channel, _to, _account, _message, dry_run=False):
        with sent_lock:
            sent.append(source)
        first_entered.set()
        time.sleep(0.15)
        return True, 'ok'

    monkeypatch.setattr(rp, 'TMP', tmp_path)
    monkeypatch.setattr(rp, 'resolve_wechat_target', lambda market=None: ('wechat', 'to', None))
    monkeypatch.setattr(
        rp, 'send_wechat',
        lambda ch, to, acct, msg, dry_run=False: _send('retry', ch, to, acct, msg, dry_run),
    )
    monkeypatch.setattr(common, '_note_backstop_on_outcome', lambda *a, **k: None)

    def run_retry():
        blocked = common.already_delivered(marker_path)
        _, telegram_done = common.delivered_channels(marker_path)
        checked.wait(timeout=5)
        if first_actor == 'backstop':
            assert first_entered.wait(timeout=5)
        if blocked:
            return
        won, _ = common.claim_send(claim_path)
        if not won:
            return
        rp.deliver_wechat(
            'hk', 'open', today, '', 'REPORT BODY',
            claim_path=claim_path, telegram_done=telegram_done,
            context_id='ctx', context_generated_at='2026-12-07T09:00:00+08:00',
        )

    def run_backstop():
        snapshot = json.loads(marker_path.read_text())
        checked.wait(timeout=5)
        if first_actor == 'retry':
            assert first_entered.wait(timeout=5)
        common.wechat_backstop(
            'report', 'hk-open', 'REPORT BODY', snapshot, marker_path, flag_path, False,
            market='hk',
            wechat=lambda ch, to, acct, msg, dry_run=False: _send(
                'watchdog-backstop', ch, to, acct, msg, dry_run),
            telegram=lambda *a, **k: (True, ''),
            resolve=lambda market=None: ('wechat', 'to', None),
            body_source='probe',
        )

    t_retry = threading.Thread(target=run_retry)
    t_backstop = threading.Thread(target=run_backstop)
    t_retry.start()
    t_backstop.start()
    t_retry.join(timeout=10)
    t_backstop.join(timeout=10)

    assert len(sent) == 1, f'expected exactly one WeChat send, got {sent}'
    final = json.loads(marker_path.read_text())
    assert common.already_delivered(marker_path) is True
    assert not claim_path.exists()
    if first_actor == 'retry':
        assert sent == ['retry']
        assert final['sent_ok'] is True
        assert not flag_path.exists(), 'in-flight skip must not burn the backstop dedupe flag'
    else:
        assert sent == ['watchdog-backstop']
        assert final['wechat_backstop']['ok'] is True


def test_sequential_retry_after_backstop_finishes_does_not_resend_or_clobber(
        tmp_path, monkeypatch):
    """#4204: when backstop finishes between retry's outer check and claim_send,
    deliver_wechat re-reads the marker under the claim and skips cleanly."""
    from clawock.harness import report_postflight as rp

    today = '2026-12-07'
    marker_path = _write(
        tmp_path / f'report-sent-hk-open-{today}.json',
        {'ts': _now_ms(), 'sent_ok': False, 'tg_ok': True, 'market': 'hk', 'phase': 'open'},
    )
    claim_path = tmp_path / f'report-send-hk-open-{today}.claim'
    flag_path = tmp_path / f'watchdog-hk-open-{today}-wechat.done'
    sent = []

    monkeypatch.setattr(rp, 'TMP', tmp_path)
    monkeypatch.setattr(rp, 'resolve_wechat_target', lambda market=None: ('wechat', 'to', None))
    monkeypatch.setattr(
        rp, 'send_wechat',
        lambda *a, **k: (sent.append('retry'), (True, 'ok'))[1],
    )
    monkeypatch.setattr(common, '_note_backstop_on_outcome', lambda *a, **k: None)

    # Retry observed sent_ok=False before backstop ran.
    assert common.already_delivered(marker_path) is False
    # Backstop runs and lands WeChat, releasing the shared claim.
    assert common.wechat_backstop(
        'report', 'hk-open', 'BODY', json.loads(marker_path.read_text()),
        marker_path, flag_path, False, market='hk',
        wechat=lambda *a, **k: (sent.append('backstop'), (True, 'ok'))[1],
        telegram=lambda *a, **k: (True, ''),
        resolve=lambda market=None: ('wechat', 'to', None),
    ) is True
    # Retry now wins the released claim, re-checks marker under claim, and skips.
    won, _ = common.claim_send(claim_path)
    assert won is True
    ok, detail = rp.deliver_wechat(
        'hk', 'open', today, '', 'BODY', claim_path=claim_path, telegram_done=True,
    )
    assert ok is True and detail == 'already delivered'
    assert sent == ['backstop']
    assert not claim_path.exists()
    final = json.loads(marker_path.read_text())
    assert final['wechat_backstop']['ok'] is True


def test_intraday_backstop_skips_when_retry_holds_same_slot_claim_or_finishes(
        tmp_path, monkeypatch):
    """#4204: intraday retry and wechat_backstop share intraday-send-<m>-<slot>.claim."""
    from clawock.automation import delivery_receipts

    slot = SLOT_1030
    marker_path = _write(
        tmp_path / 'intraday-sent-hk.json',
        {'ts': _now_ms(), 'sent_ok': False, 'tg_ok': True, 'market': 'hk', 'slot': slot},
    )
    claim_path = delivery_receipts.claim_path(tmp_path, 'intraday', market='hk', slot=slot)
    flag_path = tmp_path / 'watchdog-intraday-hk-20260918-1030-wechat.done'
    calls, senders = _senders(wechat_ok=True)
    monkeypatch.setattr(common, '_note_backstop_on_outcome', lambda *a, **k: None)

    # While retry holds the slot claim, backstop declines without burning flag_path.
    won, _ = common.claim_send(claim_path, stale_after_ms=common.INTRADAY_RETRY_WINDOW_MS)
    assert won is True
    assert common.wechat_backstop(
        'intraday', 'intraday-hk', 'CARD', json.loads(marker_path.read_text()),
        marker_path, flag_path, False, market='hk', **senders,
    ) is None
    assert calls['wechat'] == []
    assert not flag_path.exists()

    # Retry lands WeChat and releases the claim; a stale backstop snapshot then skips.
    stale_snapshot = json.loads(marker_path.read_text())
    marker_path.write_text(json.dumps({**stale_snapshot, 'sent_ok': True}))
    common.release_claim(claim_path, marker_written=True)
    assert common.wechat_backstop(
        'intraday', 'intraday-hk', 'CARD', stale_snapshot,
        marker_path, flag_path, False, market='hk', **senders,
    ) is None
    assert calls['wechat'] == []
    assert not flag_path.exists()
    assert not claim_path.exists()

