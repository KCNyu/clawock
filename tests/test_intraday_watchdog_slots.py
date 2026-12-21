import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


HKT = ZoneInfo('Asia/Hong_Kong')
ROOT = Path(__file__).resolve().parents[1]


def _ms(at):
    return int(at.timestamp() * 1000)


def _run(at, **extra):
    return {'runAtMs': _ms(at), 'sessionId': f'session-{at:%H%M}', **extra}


def test_watchdog_target_owns_the_slot_ten_minutes_earlier():
    from clawock.harness import intraday_watchdog as watchdog

    now = datetime(2026, 7, 25, 0, 10, tzinfo=HKT)
    wall, job, slot = watchdog.watchdog_target('us', now)

    assert wall == now
    assert job == '美股盘中盯盘-overnight'
    assert slot == '2026-07-25T00:00:00+08:00'


def test_hk_watchdog_runs_after_the_observed_long_turn_window():
    contract = json.loads((ROOT / 'config' / 'cron-schedules.json').read_text())
    job = next(item for item in contract['jobs'] if item['name'] == '盘中盯盘')

    assert job['watchdog']['schedule'] == {
        'kind': 'cron',
        'expr': '23,53 10-11,14-15 * * 1-5',
        'tz': 'Asia/Hong_Kong',
    }


def test_run_for_slot_rejects_the_latest_completed_prior_slot():
    from clawock.harness import intraday_watchdog as watchdog

    prior = _run(datetime(2026, 7, 24, 10, 0, tzinfo=HKT))
    expected = _run(datetime(2026, 7, 24, 10, 30, tzinfo=HKT))
    runs = [prior, expected]

    assert watchdog.run_for_slot(
        runs, 'hk', '盘中盯盘', '2026-07-24T10:30:00+08:00') is expected
    assert watchdog.run_for_slot(
        [prior], 'hk', '盘中盯盘', '2026-07-24T10:30:00+08:00') is None


def test_context_and_delivery_marker_must_match_the_exact_slot(tmp_path):
    from clawock.harness import intraday_watchdog as watchdog

    current_slot = '2026-07-24T10:30:00+08:00'
    path = tmp_path / 'context.json'
    path.write_text(json.dumps({
        'heartbeat': {'job': '盘中盯盘', 'slot': '2026-07-24T10:00:00+08:00'},
        'raw_wechat_block': 'old block',
    }))
    marker = {
        'ts': 1_000_000, 'tg_ok': True, 'first_line': 'same heading',
        'job': '盘中盯盘', 'slot': '2026-07-24T10:00:00+08:00',
    }

    assert watchdog.context_for_slot(path, '盘中盯盘', current_slot) is None
    assert not watchdog.marker_covers_slot(
        marker, '盘中盯盘', current_slot, 'same heading', 1_000_100)


def test_quiet_marker_requires_the_exact_slot_and_context():
    from clawock.harness import intraday_watchdog as watchdog

    slot = '2026-09-25T00:30:00+08:00'
    context = {'context_id': 'new-id', 'generated_at': '2026-09-25T00:33:00+08:00',
               'raw_wechat_block': '🇺🇸 美股盯盘\n✓ no change'}
    marker = {'delivery_state': 'no_change', 'job': '美股盘中盯盘-overnight',
              'slot': slot, 'context_id': 'new-id', 'ts': 1_000_000,
              'first_line': '🇺🇸 美股盯盘'}
    assert watchdog.quiet_marker_covers_slot(
        marker, context, '美股盘中盯盘-overnight', slot, 1_000_100)
    assert not watchdog.quiet_marker_covers_slot(
        {**marker, 'slot': '2026-09-25T00:00:00+08:00'}, context,
        '美股盘中盯盘-overnight', slot, 1_000_100)
    assert not watchdog.quiet_marker_covers_slot(
        {**marker, 'delivery_state': 'failed'}, context,
        '美股盘中盯盘-overnight', slot, 1_000_100)


def test_watchdog_no_change_early_return_records_heartbeat_watchdog_ok(tmp_path, monkeypatch):
    from clawock.harness import intraday_watchdog as watchdog

    now = datetime(2026, 12, 14, 10, 50, tzinfo=HKT)
    slot = '2026-12-14T10:30:00+08:00'
    tmp_dir = tmp_path / 'memory' / '.tmp'
    tmp_dir.mkdir(parents=True)
    (tmp_dir / 'intraday-context-hk-latest.json').write_text(json.dumps({
        'status': 'ok',
        'context_id': 'ctx-nc-1',
        'generated_at': '2026-12-14T10:33:00+08:00',
        'delivery_mode': 'no_change',
        'raw_wechat_block': '🇭🇰 港股盯盘\n✓ no change',
        'heartbeat': {'job': '盘中盯盘', 'slot': slot},
    }), encoding='utf-8')
    (tmp_dir / 'intraday-sent-hk.json').write_text(json.dumps({
        'delivery_state': 'no_change',
        'job': '盘中盯盘',
        'slot': slot,
        'context_id': 'ctx-nc-1',
        'ts': int(datetime(2026, 12, 14, 10, 35, tzinfo=HKT).timestamp() * 1000),
        'first_line': '🇭🇰 港股盯盘',
    }), encoding='utf-8')

    recorded = []
    events = []
    monkeypatch.setattr(watchdog, 'WS', tmp_path)
    monkeypatch.setattr(watchdog, 'watchdog_target', lambda _m: (now, '盘中盯盘', slot))
    monkeypatch.setattr(watchdog, 'find_job_id', lambda _n: 'j1')
    monkeypatch.setattr(watchdog, 'today_runs', lambda _id: [_run(datetime(2026, 12, 14, 10, 33, tzinfo=HKT))])
    monkeypatch.setattr(watchdog, 'log', events.append)
    monkeypatch.setattr(watchdog.cron_heartbeat, 'record', lambda *a, **kw: recorded.append((a, kw)))
    monkeypatch.setattr(sys, 'argv', ['intraday_watchdog.py', '--job-name', '盘中盯盘', '--market', 'hk'])

    assert watchdog.main() == 0
    assert len(recorded) == 1
    assert recorded[0][0] == ('hk', 'no_change')
    assert recorded[0][1]['watchdog_state'] == 'ok'
    assert recorded[0][1]['slot'] == slot
    assert events[-1]['action'] == 'no_change'

    # Dry-run does not mutate the heartbeat ledger.
    recorded.clear()
    monkeypatch.setattr(
        sys, 'argv',
        ['intraday_watchdog.py', '--job-name', '盘中盯盘', '--market', 'hk', '--dry-run'],
    )
    assert watchdog.main() == 0
    assert recorded == []


def test_postflight_delivery_marker_carries_preflight_slot_identity():
    from clawock.harness import intraday_postflight as postflight

    marker = postflight.delivery_marker_payload(
        {
            'heartbeat': {
                'job': '盘中盯盘',
                'slot': '2026-07-24T10:30:00+08:00',
            },
        },
        ts=1_000_000,
        sent_ok=True,
        tg_ok=True,
        first_line='current block',
        market='hk',
        out='ok',
    )

    assert marker['job'] == '盘中盯盘'
    assert marker['slot'] == '2026-07-24T10:30:00+08:00'


def test_main_does_not_assess_a_prior_completed_run(
        tmp_path, monkeypatch):
    from clawock.harness import intraday_watchdog as watchdog

    now = datetime(2026, 7, 24, 10, 40, tzinfo=HKT)
    prior = _run(
        datetime(2026, 7, 24, 10, 0, tzinfo=HKT),
        summary='shared heading',
        delivery={'messageToolSentTo': ['telegram']},
    )
    sent = []
    recorded = []
    events = []

    monkeypatch.setattr(watchdog, 'WS', tmp_path)
    monkeypatch.setattr(watchdog, 'watchdog_target',
                        lambda market: (now, '盘中盯盘',
                                        '2026-07-24T10:30:00+08:00'))
    monkeypatch.setattr(watchdog, 'find_job_id', lambda name: 'job-hk')
    monkeypatch.setattr(watchdog, 'today_runs', lambda job_id: [prior])
    monkeypatch.setattr(watchdog, 'send_telegram',
                        lambda *args: sent.append(args) or (True, 'ok'))
    monkeypatch.setattr(watchdog.cron_heartbeat, 'record',
                        lambda *args, **kwargs: recorded.append((args, kwargs)))
    monkeypatch.setattr(watchdog, 'log', events.append)
    monkeypatch.setattr(
        sys, 'argv',
        ['intraday_watchdog.py', '--job-name', '盘中盯盘', '--market', 'hk'],
    )

    assert watchdog.main() == 0
    assert sent == []
    assert recorded == []
    assert events[-1]['reason'] == 'expected slot has no completed run'
    assert events[-1]['expected_slot'] == '2026-07-24T10:30:00+08:00'


def test_main_rejects_mismatched_context_and_uses_wall_clock_for_heartbeat(
        tmp_path, monkeypatch):
    from clawock.harness import intraday_watchdog as watchdog

    now = datetime(2026, 7, 24, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 24, 10, 30, tzinfo=HKT))
    context_dir = tmp_path / 'memory' / '.tmp'
    context_dir.mkdir(parents=True)
    (context_dir / 'intraday-context-hk-latest.json').write_text(json.dumps({
        'heartbeat': {'job': '盘中盯盘', 'slot': '2026-07-24T10:00:00+08:00'},
        'raw_wechat_block': 'old block',
    }))
    recorded = []

    monkeypatch.setattr(watchdog, 'WS', tmp_path)
    monkeypatch.setattr(watchdog, 'watchdog_target',
                        lambda market: (now, '盘中盯盘',
                                        '2026-07-24T10:30:00+08:00'))
    monkeypatch.setattr(watchdog, 'find_job_id', lambda name: 'job-hk')
    monkeypatch.setattr(watchdog, 'today_runs', lambda job_id: [run])
    monkeypatch.setattr(watchdog.cron_heartbeat, 'record',
                        lambda *args, **kwargs: recorded.append((args, kwargs)))
    monkeypatch.setattr(watchdog, 'log', lambda event: None)
    monkeypatch.setattr(
        sys, 'argv',
        ['intraday_watchdog.py', '--job-name', '盘中盯盘', '--market', 'hk'],
    )

    assert watchdog.main() == 0
    assert recorded == [(
        ('hk', 'watchdog_rejected'),
        {
            'at': now,
            'job_name': '盘中盯盘',
            'slot': '2026-07-24T10:30:00+08:00',
            'watchdog_state': 'stale_context_rejected',
            'telegram_sent': False,
        },
    )]


SLOT = '2026-07-29T10:30:00+08:00'
HEADING = '🇭🇰 港股盯盘 | 07/29 10:32 HKT'


def _wire_watchdog(monkeypatch, tmp_path, *, run, now, marker, loop_score=1,
                   context=None):
    """Set up main() against a tmp workspace; returns (sends, heartbeats, events).

    `context` overrides the preflight context written to disk, so a test can hand
    main() a blockless sentinel instead of a healthy block.
    """
    from clawock.harness import intraday_watchdog as watchdog

    context_dir = tmp_path / 'memory' / '.tmp'
    context_dir.mkdir(parents=True, exist_ok=True)
    (context_dir / 'intraday-context-hk-latest.json').write_text(json.dumps(
        context if context is not None else {
            'heartbeat': {'job': '盘中盯盘', 'slot': SLOT},
            'raw_wechat_block': f'{HEADING}\n恒指 25,713 ▲1.59%',
        }))
    if marker is not None:
        (context_dir / 'intraday-sent-hk.json').write_text(json.dumps(marker))

    sends, heartbeats, events = [], [], []
    monkeypatch.setattr(watchdog, 'WS', tmp_path)
    monkeypatch.setattr(watchdog, 'watchdog_target',
                        lambda market: (now, '盘中盯盘', SLOT))
    monkeypatch.setattr(watchdog, 'find_job_id', lambda name: 'job-hk')
    monkeypatch.setattr(watchdog, 'today_runs', lambda job_id: [run])
    monkeypatch.setattr(watchdog, 'transcript_loop_score',
                        lambda session_id: (loop_score, ''))
    # Keep the tests hermetic: both of these read /root/.openclaw/agents/... on a
    # real box, which is unreadable on the CI runner.
    monkeypatch.setattr(watchdog, 'last_report_text',
                        lambda session_id, first_line: None)
    monkeypatch.setattr(watchdog, 'send_telegram',
                        lambda target, body, dry: sends.append(body) or (True, 'ok'))
    monkeypatch.setattr(watchdog.cron_heartbeat, 'record',
                        lambda *args, **kwargs: heartbeats.append((args, kwargs)))
    monkeypatch.setattr(watchdog, 'log', events.append)
    monkeypatch.setattr(
        sys, 'argv',
        ['intraday_watchdog.py', '--job-name', '盘中盯盘', '--market', 'hk'],
    )
    return watchdog, sends, heartbeats, events


def test_confirmed_marker_outranks_a_run_record_that_looks_undelivered(
        tmp_path, monkeypatch):
    """The 2026-07-29 10:30 HK duplicate: postflight had delivered, watchdog re-sent.

    Both run-record signals miss here exactly as they did live — Mode 7 prose puts
    analysis in `summary` (no data-block heading) and postflight, not the model,
    does the sending (`messageToolSentTo` empty). Only the marker proves delivery,
    so it has to be consulted before either of them.
    """
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT),
               summary='▎我的看法\n\n今天恒指 +1.59%,是一波 beta 修复。',
               delivery={'messageToolSentTo': None})
    marker = {'ts': int(datetime(2026, 7, 29, 10, 34, tzinfo=HKT).timestamp() * 1000),
              'tg_ok': True, 'first_line': HEADING, 'job': '盘中盯盘', 'slot': SLOT}

    watchdog, sends, heartbeats, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=marker)

    assert watchdog.main() == 0
    assert sends == []                      # no duplicate of any kind
    assert events[-1]['action'] == 'ok'
    assert heartbeats[-1][0] == ('hk', 'completed')
    assert heartbeats[-1][1]['telegram_sent'] is True


def test_a_confirmed_marker_does_not_suppress_a_detected_loop(
        tmp_path, monkeypatch):
    """`tg_ok` proves the send exited 0, never that the body was sane.

    postflight's length cap catches most repeat-loops, but one that stays under
    the limit is delivered as normal-looking prose. A watchdog.jsonl line is not
    something kcn reads, so the loop has to reach Telegram.
    """
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT),
               summary='▎我的看法', delivery={'messageToolSentTo': None})
    marker = {'ts': int(datetime(2026, 7, 29, 10, 34, tzinfo=HKT).timestamp() * 1000),
              'tg_ok': True, 'first_line': HEADING, 'job': '盘中盯盘', 'slot': SLOT}

    watchdog, sends, _, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=marker, loop_score=49)

    assert watchdog.main() == 0
    assert len(sends) == 1
    assert sends[0].startswith('🧯 intraday-hk 确定性兜底')
    assert 'LLM' not in sends[0] and '我的看法' in sends[0]
    assert events[-1]['loop_score'] == 49
    assert events[-1]['fail_kind'] == '循环'


def test_a_run_that_sent_via_the_forbidden_message_tool_is_not_trusted(
        tmp_path, monkeypatch):
    """`messageToolSentTo` is gone: the cron contract forbids that path entirely."""
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT),
               summary='▎我的看法',
               delivery={'messageToolSentTo': ['telegram']})

    watchdog, sends, _, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=None)

    assert watchdog.main() == 0
    assert len(sends) == 1                  # not upgraded to "delivered"
    assert events[-1]['action'] == 'deterministic-fallback'


def test_a_marker_written_just_after_the_watchdog_clock_read_still_counts(
        tmp_path, monkeypatch):
    """postflight may land seconds late — fresher evidence, not stale."""
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT),
               summary='▎我的看法', delivery={'messageToolSentTo': None})
    marker = {'ts': int(datetime(2026, 7, 29, 10, 40, 20, tzinfo=HKT).timestamp() * 1000),
              'tg_ok': True, 'first_line': HEADING, 'job': '盘中盯盘', 'slot': SLOT}

    watchdog, sends, _, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=marker)

    assert watchdog.main() == 0
    assert sends == []
    assert events[-1]['action'] == 'ok'


def test_an_absurdly_future_marker_cannot_suppress_the_backstop(
        tmp_path, monkeypatch):
    """A corrupt/skewed ts must not read as infinitely fresh."""
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT),
               summary='▎我的看法', delivery={'messageToolSentTo': None})
    marker = {'ts': int(datetime(2026, 7, 29, 18, 0, tzinfo=HKT).timestamp() * 1000),
              'tg_ok': True, 'first_line': HEADING, 'job': '盘中盯盘', 'slot': SLOT}

    watchdog, sends, _, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=marker)

    assert watchdog.main() == 0
    assert len(sends) == 1
    assert events[-1]['action'] == 'deterministic-fallback'


def test_a_fallback_that_could_not_be_sent_records_a_failure(
        tmp_path, monkeypatch):
    """The one state nobody downstream can infer must leave its own trace."""
    from clawock.harness import intraday_watchdog as watchdog_mod

    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT),
               summary='▎我的看法', delivery={'messageToolSentTo': None})

    watchdog, _, heartbeats, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=None)
    monkeypatch.setattr(watchdog_mod, 'send_telegram',
                        lambda target, body, dry: (False, 'boom'))

    assert watchdog.main() == 0
    assert events[-1]['sent_ok'] is False
    assert heartbeats[-1][0] == ('hk', 'watchdog_failed')
    assert heartbeats[-1][1]['telegram_sent'] is False


def test_missing_marker_still_gets_the_deterministic_fallback(
        tmp_path, monkeypatch):
    """Marker-first must not disarm the backstop when delivery is unproven."""
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT),
               summary='▎我的看法', delivery={'messageToolSentTo': None})

    watchdog, sends, heartbeats, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=None)

    assert watchdog.main() == 0
    assert len(sends) == 1
    assert sends[0].startswith('🧯 intraday-hk 确定性兜底')
    assert HEADING in sends[0]
    assert events[-1]['action'] == 'deterministic-fallback'
    assert heartbeats[-1][1]['watchdog_state'] == 'deterministic_fallback'


def test_a_marker_that_failed_telegram_still_gets_mirrored(
        tmp_path, monkeypatch):
    """tg_ok=false is not proof of delivery — the mirror path must still fire."""
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT),
               summary=f'{HEADING}\n恒指 25,713 ▲1.59%',
               delivery={'messageToolSentTo': None})
    marker = {'ts': int(datetime(2026, 7, 29, 10, 34, tzinfo=HKT).timestamp() * 1000),
              'tg_ok': False, 'first_line': HEADING, 'job': '盘中盯盘', 'slot': SLOT}

    watchdog, sends, _, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=marker)

    assert watchdog.main() == 0
    assert len(sends) == 1
    assert HEADING in sends[0]              # the report reaches kcn, not just a banner
    assert events[-1]['action'] == 'mirror-telegram'
    assert events[-1]['reason'] == 'postflight cosend failed'


def test_a_prose_run_whose_telegram_cosend_failed_is_mirrored_not_called_unfinished(
        tmp_path, monkeypatch):
    """Prose `summary` never holds the block; the slot's own marker proves the
    report was generated, so a Telegram error is a cosend failure, not 「LLM 未完成」 (#1868)."""
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT),
               summary='▎我的看法\n\n今天恒指 +1.59%,是一波 beta 修复。',
               delivery={'messageToolSentTo': None})
    marker = {'ts': int(datetime(2026, 7, 29, 10, 34, tzinfo=HKT).timestamp() * 1000),
              'tg_ok': False, 'first_line': HEADING, 'job': '盘中盯盘', 'slot': SLOT}

    watchdog, sends, heartbeats, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=marker)

    assert watchdog.main() == 0
    assert len(sends) == 1
    assert '未完成' not in sends[0]
    assert HEADING in sends[0], 'the data block, not the meta-prose summary'
    assert '▎我的看法' not in sends[0]
    assert events[-1]['action'] == 'mirror-telegram'
    assert events[-1]['reason'] == 'postflight cosend failed'
    assert heartbeats[-1][1]['watchdog_state'] == 'telegram_mirror'


def _mid_send_claim(watchdog, tmp_path, started_at):
    claim = watchdog.delivery_receipts.claim_path(
        tmp_path / 'memory' / '.tmp', 'intraday', market='hk')
    claim.write_text(json.dumps({'pid': 123, 'send_started_at': started_at}))
    return claim


def test_holder_died_mid_send_names_unconfirmed_wechat(
        tmp_path, monkeypatch):
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT),
               summary=f'{HEADING}\n恒指 25,713 ▲1.59%',
               delivery={'messageToolSentTo': None})
    watchdog, sends, _, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=None)
    # This slot's own sender: it stamped the claim three minutes ago.
    _mid_send_claim(watchdog, tmp_path, int(now.timestamp() * 1000) - 3 * 60 * 1000)

    assert watchdog.main() == 0
    assert 'WeChat 送达未被确认' in sends[0]
    assert events[-1]['reason'] == 'holder-died-mid-send'


def test_a_claim_left_by_an_earlier_slot_is_not_this_slot_gap(
        tmp_path, monkeypatch):
    """intraday 的 claim 只按 market 命名，没有日期/槽位。一个更早槽位死在发送
    途中留下的 claim 会一直躺在那里；把它当成「这个槽位也死在发送途中」就是把
    「postflight 根本没跑」说成了「微信可能已收到」。"""
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT),
               summary=f'{HEADING}\n恒指 25,713 ▲1.59%',
               delivery={'messageToolSentTo': None})
    watchdog, sends, _, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=None)
    # Yesterday's last slot, still holding the per-market claim.
    _mid_send_claim(watchdog, tmp_path,
                    int(now.timestamp() * 1000) - 26 * 60 * 60 * 1000)

    assert watchdog.main() == 0
    assert 'WeChat 送达未被确认' not in sends[0]
    assert events[-1]['reason'] == 'postflight marker missing'


def test_market_closed_sentinel_gets_no_deterministic_fallback(
        tmp_path, monkeypatch):
    """2026-09-07 US Labor Day: an empty 🧯 banner reached kcn on a closed market.

    preflight gates the holiday and writes a BLOCKLESS `market_closed` sentinel,
    but this watchdog read the missing block as "the LLM never produced the
    report" and mirrored the deterministic fallback — header only, no body, once
    per slot for the rest of the session.
    """
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT),
               summary='=== MARKET CLOSED ===', delivery={})

    watchdog, sends, heartbeats, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=None,
        context={'status': 'market_closed', 'market': 'hk',
                 'reason': '节假日休市', 'skip': True,
                 'heartbeat': {'job': '盘中盯盘', 'slot': SLOT}})

    assert watchdog.main() == 0
    assert sends == []
    # preflight already recorded market_closed for this slot; the watchdog must
    # not overwrite that terminal state with a backstop verdict.
    assert heartbeats == []
    assert events[-1]['action'] == 'skip'
    assert events[-1]['closed_reason'] == '节假日休市'


def test_a_detected_loop_on_a_closed_market_still_sends_nothing(
        tmp_path, monkeypatch):
    """The closed gate sits above the loop gate deliberately.

    A loop on a day the market never opened has an empty block to report, so the
    fallback would be a banner claiming an LLM failure with nothing behind it.
    """
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT), summary='', delivery={})

    watchdog, sends, _, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=None,
        loop_score=watchdog_loop_threshold(),
        context={'status': 'market_closed', 'market': 'hk',
                 'reason': '周末休市', 'skip': True,
                 'heartbeat': {'job': '盘中盯盘', 'slot': SLOT}})

    assert watchdog.main() == 0
    assert sends == []
    assert events[-1]['action'] == 'skip'


def test_blockless_context_never_sends_a_bodyless_fallback(
        tmp_path, monkeypatch):
    """Not the holiday sentinel, still nothing to put in the body."""
    now = datetime(2026, 7, 29, 10, 40, tzinfo=HKT)
    run = _run(datetime(2026, 7, 29, 10, 30, tzinfo=HKT), summary='', delivery={})

    watchdog, sends, _, events = _wire_watchdog(
        monkeypatch, tmp_path, run=run, now=now, marker=None,
        context={'status': 'something_new',
                 'heartbeat': {'job': '盘中盯盘', 'slot': SLOT}})

    assert watchdog.main() == 0
    assert sends == []
    assert events[-1]['action'] == 'skip'
    assert events[-1]['reason'].startswith('no preflight raw_wechat_block')


def watchdog_loop_threshold():
    from clawock.harness import intraday_watchdog as watchdog
    return watchdog.LOOP_THRESHOLD


def test_non_object_context_or_heartbeat_has_no_slot(tmp_path):
    from clawock.harness import intraday_watchdog as watchdog

    path = tmp_path / 'context.json'
    for context in (None, [], 123, 'x', True, {'heartbeat': ['invalid']}):
        path.write_text(json.dumps(context))
        assert watchdog.context_for_slot(path, '盘中盯盘', 'fixture') is None
