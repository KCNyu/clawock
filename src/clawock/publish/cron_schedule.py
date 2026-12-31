"""Today's cron timetable, folded small enough to ship inside the dashboard.

The panel answers one question per slot: *did this fire and land?* The verdict
is not derived here — `workflow_outcomes._derive_final` already computes it once
for the ledger, and a second opinion computed for the display is how a green
light starts disagreeing with the ledger it claims to summarise. This module
only joins two things that already exist:

  expected  = the tracked cron contract, expanded for the day
  actual    = the published outcome, with a grace window for stage writes
              after a successful delivery

A slot with no record yet is not a failure until its grace window has passed;
before that it is simply upcoming, which is why this needs `now` and not just
the date.

Every non-`ok` slot also carries a `note`: {disposition, text}. `disposition`
reuses the data-health card's own four words (需处理/观察/已知不修/正常) so the
reader is not asked to learn a second vocabulary. `text` is a sentence built
purely from fields the ledger already published for that slot — never a new
pass/fail judgment, only a description of the one the ledger already made.
The `degraded` split in particular mirrors `workflow_outcomes._advisory_only`
exactly (`escalating_count == 0`), reading the same field it reads, so this
narrates the ledger's reasoning rather than inventing a second one.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from clawock.publish.outcomes import (
    GRACE_MINUTES, REPORT_UPGRADE_CONFLICT, ProductStatus, delivered_data_only_fallback,
    displayed_product, report_upgrade_stage_conflict,
)
from clawock.scheduling import effective_schedule, parse_cron_slots
from clawock.sessions import (
    HKT, brief_closed_reasons, closed_reason, intraday_closed_reason, market_tz, phase_session,
)

#: How far a record may sit from an expected slot and still be that slot's run.
#: Capped further by half the gap between adjacent slots, so two 30-minute slots
#: can never claim the same record.
SNAP_MINUTES = 15

#: Ledger verdict -> what the panel shows. An explicit table so a ledger status
#: nobody mapped shows up as `unknown` rather than silently rendering green —
#: the failure mode of a `.get(status, 'ok')` default.
STATE_OF_VERDICT = {
    ProductStatus.SUCCESS: 'ok',
    ProductStatus.DEGRADED: 'degraded',
    ProductStatus.RECOVERED: 'recovered',
    ProductStatus.FAILED: 'failed',
    ProductStatus.PENDING: 'running',
    ProductStatus.SKIPPED: 'closed',
    # #1853: a healthy unchanged intraday slot is silent on purpose and files
    # `no_change`; unmapped it read as `unknown` on the card.
    ProductStatus.NO_CHANGE: 'quiet',
    # #2262: the artifact exists and no send is confirmed. Unmapped it read
    # 「状态未知」 while the product section of the same card said 「仅存档」.
    ProductStatus.ARTIFACT_ONLY: 'unconfirmed',
}

#: Every state `timetable` can emit. The page's `DH_SLOT` must name each one;
#: `tests/test_cron_schedule_panel.py` holds both bundles to this set (#1854).
PANEL_STATES = frozenset(STATE_OF_VERDICT.values()) | {
    'upcoming', 'running', 'missed', 'unmonitored', 'unknown'}


def _has_harness(job):
    """Whether this job runs a harness that reports into the outcome ledger.

    The contract writes an em dash for the jobs that have none (Memory Dreaming
    is the only one today). Anything falsy or a dash means the ledger will never
    carry a record for it, no matter how well the job ran.
    """
    harness = str(job.get('harness') or '').strip()
    return bool(harness) and harness not in {'-', '—', '–'}


#: The same four words the data-health card already uses for disposition —
#: one vocabulary across the whole card, not a second one invented here.
NEEDS_ACTION, WATCH, KNOWN_NOT_FIXED, NORMAL = (
    'needs_action', 'watch', 'known_not_fixed', 'normal')


def _note(disposition, text):
    return {'disposition': disposition, 'text': text}


def _narrate_recovered(record):
    # #1278: MiniMax holds an overloaded request 100-143s before it 429s, and
    # the schedule was moved specifically so the FIRST attempt of a slot lands
    # off the top of the hour. A slot that still needed the watchdog is the
    # rarer case that first attempt lost anyway — the retry is the system
    # working as designed, not a fault to chase.
    return _note(WATCH, '首次投递超时，watchdog 重投后送达；这是已知机制'
                        '（MiniMax 过载超时，重投几乎必成，见 #1278），无需处理')


def _narrate_degraded(record):
    if (record.get("final_product") or {}).get("fallback_only"):
        if ((record.get("stages") or {}).get("preflight") or {}).get("status") == "failed":
            return _note(NEEDS_ACTION, "采集崩了，兜底卡代替；查 preflight 失败原因")
        return _note(NEEDS_ACTION, "模型链未产出语义报告，确定性兜底只含数据块；查模型链失败原因")
    postflight = (record.get('stages') or {}).get('postflight') or {}
    delivery = (record.get('stages') or {}).get('primary_delivery') or {}
    wechat_drop = delivery.get('wechat_ok') is False and delivery.get('telegram_ok')
    wechat_note = ('微信投递失败，Telegram 已接住；微信问题已知不修（#771）'
                   if wechat_drop else '')

    def with_delivery(disposition, text):
        return _note(disposition, f'{text}；{wechat_note}' if wechat_note else text)

    escalating = postflight.get('escalating_count')
    issues = postflight.get('issue_count') or 0
    data_plane = postflight.get('data_plane_status')
    llm = (record.get('stages') or {}).get('llm') or {}
    if report_upgrade_stage_conflict(record):
        return with_delivery(WATCH, REPORT_UPGRADE_CONFLICT)
    if llm.get('status') == 'failed':
        return with_delivery(NEEDS_ACTION,
                             '模型链失败后按确定性兜底出货；这一档没有语义报告，兜底只含数据块')
    preflight = (record.get('stages') or {}).get('preflight') or {}
    missing = [label for label, stage in (('模型阶段', llm), ('postflight', postflight),
                                         ('preflight', preflight))
               if stage.get('status') in {'pending', 'unknown'}]
    if missing:
        return with_delivery(NEEDS_ACTION, f'{" / ".join(missing)} 未记录结果')
    # `escalating_count` is the exact field `_advisory_only` reads — a nonzero
    # count is the same signal that made the ledger call this slot degraded,
    # not a re-judgment of it.
    # An extreme-length brief is promoted to one of those escalating issues on
    # purpose (`brief_postflight.readability_issues`), but it is a length
    # problem, not a correctness one. On 2026-09-11 it was the only one, and the
    # card still said「报告已投递但可能有误」— a claim about the content that
    # nothing had made. Name length findings and refer remaining findings to
    # the postflight run, where the validator records them.
    length_warnings = postflight.get('length_warnings') or {}
    lengths = []
    for kind, label in (('judgment', '判断段'), ('report', '报告')):
        warning = length_warnings.get(kind) if isinstance(length_warnings, dict) else None
        if not isinstance(warning, dict):
            continue
        chars, limit = warning.get('chars'), warning.get('limit')
        if type(chars) is int and type(limit) is int and chars > limit > 0:
            lengths.append(f'{label} {chars} 字，超过 {limit} 字软上限')
    if escalating and lengths:
        text = '；'.join(lengths)
        if (others := escalating - len(lengths)) > 0:
            text += f'；另有 {others} 条需核查，详见本档 postflight 日志'
        return with_delivery(NEEDS_ACTION, text)
    readability = postflight.get('readability') or {}
    if escalating and readability.get('status') == 'extreme':
        length = (f'简报正文 {readability.get("bytes", 0) / 1000:.1f}KB，超过 '
                  f'{readability.get("extreme_bytes", 0) / 1000:.0f}KB 极端线'
                  '（全文已送达，下次生成须按分段预算收敛）')
        others = escalating - 1
        if others <= 0:
            return with_delivery(NEEDS_ACTION, length + '；内容校验没有别的实质问题')
        return with_delivery(NEEDS_ACTION,
                    f'{length}；另有 {others} 条需核查，详见本档 postflight 日志')
    if escalating:
        return with_delivery(NEEDS_ACTION,
                    f'校验有 {issues} 条意见，其中 {escalating} 条需核查，'
                    '详见本档 postflight 日志')
    # The other way `_advisory_only`'s AND fails: content was clean but the
    # dashboard commit had not published yet the moment this record was
    # written. The scheduled publisher ticks every 20 minutes and catches up
    # on its own — this is a bookkeeping lag, not a delivery problem.
    if data_plane and data_plane not in {'published', 'current', 'skipped'}:
        from clawock.publish.backlog import UNPUSHED_WARN_COMMITS, UNPUSHED_WARN_HOURS
        count = postflight.get('unpushed_commits')
        oldest = postflight.get('unpushed_oldest_h')
        if not isinstance(count, (int, float)):
            return with_delivery(NEEDS_ACTION,
                         '此记录尚未确认公开面板已更新；本档未测到发布积压，需检查发布状态')
        measured_age = isinstance(oldest, (int, float))
        if count >= UNPUSHED_WARN_COMMITS or (count and measured_age and oldest >= UNPUSHED_WARN_HOURS):
            return with_delivery(NEEDS_ACTION,
                         f'发布积压 {count} 个提交，'
                         + (f'最老 {oldest:.1f} 小时；' if measured_age else '最老年龄未测到；')
                         +
                         '公开面板仍是上一代，需要检查 push 失败原因')
        return with_delivery(WATCH,
                    '内容校验没有问题；仪表盘发布还在排队，'
                    '等待定时发布器追上；此记录尚未确认公开面板已更新')
    reason = (record.get('final_product') or {}).get('reason')
    if llm.get('status') == 'warning' and llm.get('escalating_count') != 0:
        return with_delivery(NEEDS_ACTION, reason or '模型输出校验有意见，需核查')
    if wechat_note and reason in {None, '', 'primary delivery succeeded'}:
        return _note(KNOWN_NOT_FIXED, wechat_note)
    return with_delivery(WATCH, reason or '降级送达')


def _narrate_failed(record):
    return _note(NEEDS_ACTION, '这一槽没有产出，成品未落地——这段时间没有报告送达')


_MISSED_NOTE = _note(
    NEEDS_ACTION, '到点了但账本里没有这一槽的记录，需要看是不是卡住了')
_UNMONITORED_NOTE = _note(
    NORMAL, '这个 job 没有 harness，账本本来就看不到它的记录，不代表没跑')

def _narrate_unconfirmed(record):
    return _note(WATCH, '产物已生成，投递尚未确认；看这一槽的 stages，或 Telegram 是否兜住')


_NARRATORS = {
    'unconfirmed': _narrate_unconfirmed,
    'recovered': _narrate_recovered,
    'degraded': _narrate_degraded,
    'failed': _narrate_failed,
}


def _note_for(state, record):
    """The note for one cell, or None when a bare light says everything."""
    if record and state in _NARRATORS:
        return _NARRATORS[state](record)
    if state == 'missed':
        return _MISSED_NOTE
    return None


def _local_slots(job, day_utc):
    """The HH:MM slots this job should fire on `day_utc`, in its own timezone."""
    schedule = effective_schedule(job, day_utc)
    expr, tz_name = schedule.get('expr'), schedule.get('tz') or 'Asia/Shanghai'
    if not expr:
        return [], tz_name
    return parse_cron_slots(expr, tz_name, day_utc), tz_name


def _records_by_slot(records, job_name, day, tz, slots):
    """This job's records for `day`, snapped to the expected slot each belongs to.

    Snapped rather than joined exactly because a record carries the slot the
    contract held *when it ran*: on the day a schedule moves, every record is
    minutes off the new grid and an exact join paints the whole day as missed
    (#1278 moved nine jobs by three minutes — a panel reading that as nine
    outages is worse than no panel). The tolerance is capped at half the gap
    between adjacent slots, so windows never overlap and a genuinely absent run
    still finds nothing to snap to.
    """
    grid = []
    for slot in slots:
        hour, minute = (int(part) for part in slot.split(':'))
        grid.append((slot, datetime.combine(day, datetime.min.time(), tzinfo=tz)
                     .replace(hour=hour, minute=minute)))
    tolerance = timedelta(minutes=SNAP_MINUTES)
    if len(grid) > 1:
        gaps = [later[1] - earlier[1] for earlier, later in zip(grid, grid[1:])]
        tolerance = min(tolerance, min(gaps) / 2)
    found = {}
    for record in records:
        if record.get('job') != job_name:
            continue
        try:
            at = datetime.fromisoformat(record['slot']).astimezone(tz)
        except (KeyError, TypeError, ValueError):
            continue
        if at.date() != day:
            continue
        nearest = min(grid, key=lambda cell: abs(cell[1] - at), default=None)
        if nearest and abs(nearest[1] - at) <= tolerance:
            found.setdefault(nearest[0], record)
    return found


def _delivered_at(record):
    """When the product reached the reader, not when the record was last touched.

    `updated_at` moves on every stage write, and each watchdog pass that finds
    the slot already delivered writes one — the panel then printed the pass as
    the delivery time (#2634). Recoveries and data-only fallbacks use the
    watchdog's receipt. Legacy clean outcomes may only have an update time.
    """
    stages = record.get('stages') or {}
    final = (record.get('final_product') or {}).get('status')
    watchdog = stages.get('watchdog_delivery') or {}
    primary = stages.get('primary_delivery') or {}
    if delivered_data_only_fallback(record):
        return watchdog.get('at')
    if final == 'recovered':
        return watchdog.get('at') or record.get('updated_at') or record.get('slot')
    if final == 'success':
        return primary.get('at') or record.get('updated_at') or record.get('slot')
    if final == 'degraded' and primary.get('status') == 'success':
        return primary.get('at')
    return None


def _calendar_closed_reason(job, fires_at):
    """Static exchange-calendar closure reason for a monitored slot, if any."""
    market = str(job.get('market') or '').strip().lower()
    phase = str(job.get('phase') or '').strip().lower() or None
    if market in {'hk', 'us'}:
        if phase:
            exchange_day = fires_at.astimezone(market_tz(market)).date()
            return closed_reason(market, exchange_day, session=phase_session(market, phase))
        if (job.get('payload_profile') == 'intraday'
                or job.get('mode') == 'Mode 7'
                or str(job.get('harness') or '').startswith('intraday')):
            return intraday_closed_reason(market, fires_at)
        exchange_day = fires_at.astimezone(market_tz(market)).date()
        return closed_reason(market, exchange_day)
    if job.get('mode') == 'daily-deep-brief' or job.get('payload_profile') == 'brief':
        hk_closed, us_closed = brief_closed_reasons(fires_at.astimezone(HKT).date())
        if hk_closed and us_closed:
            return hk_closed if hk_closed == us_closed else f'港：{hk_closed}；美：{us_closed}'
    return None


def timetable(contract, records, *, now=None):
    """One row per job, one light per slot, for the day `now` falls in."""
    now = now or datetime.now(HKT)
    now_utc = now.astimezone(ZoneInfo('UTC'))
    # An empty ledger is not a day when nothing ran — it is a day we cannot
    # speak about (a fresh checkout, or the file not written yet). Returning no
    # rows hides the card, which is the honest answer; the alternative paints
    # every past slot red and blames the cron for a bookkeeping gap.
    if not records:
        return {'date': now.astimezone(HKT).strftime('%Y-%m-%d'),
                'grace_minutes': GRACE_MINUTES, 'jobs': []}
    rows = []
    for job in contract.get('jobs', []):
        name = job.get('name')
        slots, tz_name = _local_slots(job, now_utc)
        if not slots:
            continue  # not a firing day for this job; an empty row says nothing
        tz = ZoneInfo(tz_name)
        day = now.astimezone(tz).date()
        # A job with no harness writes no ledger record, so the ledger can say
        # nothing about it — painting its slot red would report an outage every
        # single day and teach the reader to ignore the panel. `system_check`
        # names the same blind spot in the same words ("this gate cannot see
        # them"). The criterion is the contract's own `harness` field rather
        # than "absent from the ledger": the ledger is windowed, so absence
        # there also describes a job that simply has not run for a few days.
        if not _has_harness(job):
            rows.append({'job': name, 'tz': tz_name, 'unmonitored': True,
                         'slots': [{'at': slot, 'state': 'unmonitored',
                                   'note': _UNMONITORED_NOTE} for slot in slots]})
            continue
        # The slot grid covers today; the last delivery may belong to yesterday.
        deliveries = []
        for record in records:
            if record.get('job') != name:
                continue
            delivered_at = _delivered_at(record)
            if not delivered_at:
                continue
            try:
                completed = datetime.fromisoformat(delivered_at)
                if completed.tzinfo and completed <= now:
                    deliveries.append(completed)
            except (KeyError, TypeError, ValueError):
                continue
        found = _records_by_slot(records, name, day, tz, slots)
        cells = []
        for slot in slots:
            hour, minute = (int(part) for part in slot.split(':'))
            fires_at = datetime.combine(day, datetime.min.time(), tzinfo=tz).replace(
                hour=hour, minute=minute)
            record = found.get(slot)
            closed = None
            if record:
                verdict = displayed_product(record, now).get('status')
                state = STATE_OF_VERDICT.get(verdict, 'unknown')
            elif now.astimezone(tz) < fires_at:
                state = 'upcoming'
            elif (closed := _calendar_closed_reason(job, fires_at)):
                state = 'closed'
            elif now.astimezone(tz) - fires_at < timedelta(minutes=GRACE_MINUTES):
                state = 'running'
            else:
                state = 'missed'
            cell = {'at': slot, 'state': state}
            note = _note(NORMAL, f'按交易日历休市（{closed}）') if closed else _note_for(state, record)
            if note:
                cell['note'] = note
            cells.append(cell)
        rows.append({'job': name, 'tz': tz_name, 'slots': cells,
                     'last_success_at': max(deliveries).isoformat() if deliveries else None})
    return {
        'date': now.astimezone(HKT).strftime('%Y-%m-%d'),
        'grace_minutes': GRACE_MINUTES,
        'jobs': rows,
    }


def due_without_record(contract, records, *, now=None, hours=36):
    """Monitored slots that came due in the last `hours` and left no ledger record.

    The delivery readout folds the records the ledger HAS, so a run that never
    wrote one was in neither its numerator nor its denominator (#2546). This is
    the same `missed` verdict the panel paints for today — same grid, same snap
    tolerance, same grace, same exemption for jobs without a harness — asked of
    each day the window touches, so the two readings cannot disagree about a
    slot. The ledger cannot speak about the time before its oldest record (a
    fresh checkout, a pruned file), so nothing earlier than that is counted.
    """
    now = now or datetime.now(HKT)
    stamps = []
    for record in records or []:
        try:
            stamps.append(datetime.fromisoformat(record['slot']))
        except (KeyError, TypeError, ValueError):
            continue
    stamps = [stamp for stamp in stamps if stamp.tzinfo]
    if not stamps:
        return []
    start = max(now - timedelta(hours=hours), min(stamps))
    missing = []
    for back in range(int(hours // 24) + 1, -1, -1):
        # A past day is read at its last second, so every slot of it is judged.
        view = now if back == 0 else (now.astimezone(HKT) - timedelta(days=back)).replace(
            hour=23, minute=59, second=59, microsecond=0)
        for row in timetable(contract, records, now=view)['jobs']:
            if row.get('unmonitored'):
                continue
            tz = ZoneInfo(row['tz'])
            day = view.astimezone(tz).date()
            for cell in row['slots']:
                if cell['state'] != 'missed':
                    continue
                hour, minute = (int(part) for part in cell['at'].split(':'))
                fires_at = datetime.combine(day, datetime.min.time(), tzinfo=tz).replace(
                    hour=hour, minute=minute)
                if start <= fires_at <= now:
                    missing.append({'job': row['job'], 'slot': fires_at.isoformat()})
    return sorted(missing, key=lambda item: item['slot'])

