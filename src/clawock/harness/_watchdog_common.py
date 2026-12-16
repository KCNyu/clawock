#!/usr/bin/env python3
"""
_watchdog_common.py — shared helpers for report_watchdog.py + brief_watchdog.py.

Both watchdogs are LLM-free out-of-band safety nets (system crontab) that ask
"did this cron actually deliver?" and re-send the content if not. They shared
~70% of their code (run-record reading, target resolution, WeChat send, logging);
that lives here now so a fix lands once.

Also home to `transcript_loop_score` — the reliable delivery-failure signal.
Background: the cron run-record `summary` field is openclaw's truncated (~2KB)
meta-prose, NOT the announced message, so marker-matching on it both false-
positives (a clean delivery's summary is a "✅ done" checklist with no card
markers) and false-negatives. The actual mimo failure mode is a *repeat loop*
("Now let me output the WeChat message…" ×dozens) that only shows in the full
session transcript. transcript_loop_score detects that directly and cleanly
(observed: looped run score≈7 on a 97KB assistant blob; clean run score≈2 on 3KB).
"""
import json
import hashlib
import os
import re
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from clawock.automation import delivery_receipts
from clawock.automation.delivery_receipts import (
    brief_delivered_channels as brief_delivered_channels,
    brief_telegram_flag as brief_telegram_flag,
)
from clawock.providers.notifications import Notifier, Recipient
from clawock.scheduling import HKT, effective_schedule, host_trigger, load_contract, parse_cron_slots
from clawock.workspace import workspace_root

WS = workspace_root()


# A claim stamped in the seconds AFTER the watchdog read its own clock is
# fresher evidence, not staler — same asymmetry the marker freshness check uses.
CLAIM_FUTURE_SKEW_MS = 5 * 60 * 1000


MARKER_FUTURE_SKEW_MS = 5 * 60 * 1000


def marker_is_fresh(ts, now_ms, *, fresh_ms):
    """Bound legacy receipt age, allowing a send shortly after the clock read."""
    return (isinstance(ts, (int, float))
            and -MARKER_FUTURE_SKEW_MS <= now_ms - ts < fresh_ms)


def wechat_gap_reason(claim, *, fresh_ms=None, now_ms=None):
    """Name a holder-died-mid-send WeChat gap explicitly.

    A sender killed after marking a send started but before writing its
    completion receipt leaves WeChat delivery unknowable.  Every watchdog that
    mirrors the slot to Telegram must surface that fact instead of presenting a
    routine missing-marker reason.

    `fresh_ms` bounds how old that in-flight mark may be and defaults to off.
    The report and brief claims carry the date (and phase) in their filename, so
    a leftover one cannot be read as this slot's. The intraday claim is named per
    market alone — a claim from an earlier slot outlives it, and without this
    bound every later slot whose postflight simply never ran would be announced
    as a death mid-send.
    """
    if not (isinstance(claim, dict) and claim.get('send_started_at')):
        return None
    if fresh_ms is not None:
        started = claim.get('send_started_at')
        if not isinstance(started, (int, float)):
            return None
        now = int(datetime.now().timestamp() * 1000) if now_ms is None else now_ms
        if not -CLAIM_FUTURE_SKEW_MS <= now - started < fresh_ms:
            return None
    return ('holder-died-mid-send',
            '⚠️ 该槽位 WeChat 送达未被确认：postflight 发送进程在发送中途死亡'
            '（claim 带 send_started_at、无完成 marker）。'
            '仅 Telegram 兜底一份，请留意微信是否已收到。\n\n')


def log_path() -> Path:
    """`logs/watchdog.jsonl` in the CURRENT workspace.

    Was a module constant computed from `Path.cwd()` at import, which meant
    `CLAWOCK_WORKSPACE` could not reach it and a test exercising the watchdog
    appended to the real checkout's log (#816). Resolved per call; unset, the
    path is what it always was.
    """
    return workspace_root() / 'logs' / 'watchdog.jsonl'
# The binary path, the cron CLI call and the cron-state fallback chain moved
# into src/clawock/providers/openclaw.py so this module stops being the largest
# consumer that knows which runtime it is on — and so the chain is reachable
# from an installation, which it was not while it lived in this file: the wheel
# ships `clawock`, not `scripts/harness`. The OPENCLAW_BIN re-export retired with
# #267 once system_check stopped importing it from here (#353) — it was the last
# consumer, which is exactly the ordering that issue specified.
#
from clawock.providers import openclaw as _openclaw
from clawock.providers.openclaw import (
    runtime_paths as _openclaw_paths,
)

# Where the runtime keeps its session transcripts. The location is the runtime's,
# so the adapter owns it (#330 step 1): this module used to hard-code
# `Path('/root/.openclaw')`, which made it one of the ten sites that know which
# runtime they are on. Deriving it from the adapter's selected runtime is the
# fix the ratchet is asking for — not a relocated string, because
# `src/clawock/providers/` is the one place where knowing is correct and is already
# this module's source for runtime paths and the cron chain.
SESSIONS_DIR = _openclaw_paths().sessions_dir


def log(event):
    """Append one JSON line to logs/watchdog.jsonl. Never raises."""
    try:
        event['ts'] = datetime.now(HKT).isoformat()
        log_path().parent.mkdir(parents=True, exist_ok=True)
        with log_path().open('a') as f:
            f.write(json.dumps(event, ensure_ascii=False) + '\n')
    except Exception as e:
        print(f'(watchdog log failed: {e})', file=sys.stderr)
    try:
        _record_watchdog_outcome(event)
    except Exception as e:
        print(f'(watchdog outcome record failed: {e})', file=sys.stderr)


def _record_watchdog_outcome(event):
    """Project watchdog delivery evidence into the independent outcome ledger."""
    if event.get('dry_run'):
        return
    action = event.get('action')
    if action == 'ok':
        status = 'not_required'
    elif action in {'mirror-telegram', 'deterministic-fallback'}:
        status = 'success' if event.get('sent_ok') else 'failed'
    elif action in {'alert-brief-missing', 'preflight-failure-alert'}:
        # An alert reports the missing product; it is not a product recovery.
        status = 'failed'
    else:
        return
    tag = event.get('tag')
    if not isinstance(tag, str) or tag.startswith('intraday-'):
        # Intraday has an exact slot-aware cron_heartbeat bridge.
        return
    if tag == 'brief':
        job = '盘前深度简报'
    else:
        parts = tag.split('-', 1)
        if len(parts) != 2:
            return
        market, phase = parts
        from clawock.automation import workflow_outcomes
        job = workflow_outcomes.job_for(market, phase)
    from clawock.automation import workflow_outcomes
    workflow_outcomes.record_stage(
        job,
        'watchdog_delivery',
        status,
        action=action,
        reason=event.get('reason') or event.get('fail_reason'),
    )


# Set by load_jobs() to record which source served the last call:
#   'cli'    — live gateway (authoritative for payload/model/delivery)
#   'sqlite' — live read-only state DB (authoritative, independent of gateway/temp dir)
#   'fossil' — pre-6.1 jobs.json[.migrated] (STALE for payload — schedule only)
#   'empty'  — nothing readable
# Callers that assert on live payload state (e.g. the cron-contract check) MUST
# consult this and refuse to report failures off a fossil.
LAST_LOAD_SOURCE = None
LAST_RUNS_SOURCE = None


def load_jobs(source='auto'):
    """Cron jobs from auto|cli|sqlite|fossil, recording which source answered.

    The chain itself lives in `clawock.providers.openclaw` so it is reachable
    from an installation. This wrapper exists for the module global: five
    callers read `_watchdog_common.LAST_LOAD_SOURCE` after the call, and the
    cron-contract check refuses to report failures off a fossil.
    """
    global LAST_LOAD_SOURCE
    read = _openclaw.read_jobs(source)
    LAST_LOAD_SOURCE = read.source
    return read.entries


def find_job_id(job_name):
    for j in load_jobs():
        if isinstance(j, dict) and j.get('name') == job_name:
            return j.get('id')
    return None


def read_runs(job_id, source='auto'):
    """Finished-run records for a job, OLDEST→NEWEST (so callers' [-1] = newest).

    The CLI → SQLite → fossil chain lives in the provider; a caller that needs
    to know which source answered should call `_openclaw.read_runs` and read the
    returned `CronRead.source` instead of a module global.
    """
    global LAST_RUNS_SOURCE
    read = _openclaw.read_runs(job_id, source)
    LAST_RUNS_SOURCE = read.source
    return read.entries



def cron_evidence_unreadable(source, *, tag, dry_run=False):
    """A stale/unreadable scheduler cannot establish that no current run exists."""
    if source not in {'empty', 'fossil'}:
        return False
    detail = f'scheduler evidence unavailable ({source}); cannot verify current job/run'
    log({'tag': tag, 'action': 'scheduler-unreadable', 'reason': detail, 'dry_run': dry_run})
    if not dry_run:
        from clawock.automation import workflow_outcomes
        workflow_outcomes.note_degradation(None, 'scheduler_unreadable', detail, group=tag)
    return True

def note_missing_job(job_name, source, *, tag, dry_run=False):
    """Record a readable scheduler that has no entry for this watchdog's job."""
    detail = f'job not found in scheduler ({source}): {job_name}'
    log({'tag': tag, 'action': 'job-not-found', 'reason': detail, 'dry_run': dry_run})
    if not dry_run:
        from clawock.automation import workflow_outcomes
        workflow_outcomes.note_degradation(None, 'job_not_found', detail, group=tag)


def is_today_hkt(ts_ms):
    if not isinstance(ts_ms, (int, float)):
        return False
    return datetime.fromtimestamp(ts_ms / 1000, HKT).date() == datetime.now(HKT).date()


def today_runs(job_id):
    return [r for r in read_runs(job_id) if is_today_hkt(r.get('ts'))]


def _profile_delivery_target(name):
    """The selected profile's `delivery.targets.<name>`, or None.

    Delivery targets belong to the profile, not to this reusable module: a
    workspace that selects no readable profile has no targets, and every sender
    below reports that as a failure rather than falling back to someone else's
    chat (#1632).
    """
    from clawock.config.profiles import load_profile
    try:
        profile = load_profile(workspace_root())
    except ValueError:
        return None
    return profile.delivery_targets.get(name)


def telegram_target():
    """The Telegram chat the profile routes backstops and alerts to, or None.

    `static` names the chat in the profile itself; `environment` reads the
    variable the profile names. Anything else — no profile, no telegram
    target, `disabled`, an unset variable — is None, which `telegram_result`
    turns into a failed send with the reason, never a silent skip.
    """
    target = _profile_delivery_target('telegram')
    if target is None:
        return None
    if target.source == 'static':
        return target.value
    if target.source == 'environment':
        return os.environ.get(target.key, '').strip() or None
    return None


def resolve_wechat_target(market=None):
    """(channel, to, accountId) of the desk's WeChat conversation.

    The profile's `delivery.targets.wechat` decides where it comes from; the one
    supported source is `runtime_job`: the delivery target the runtime's own
    cron jobs carry (it does not rot if the bot is re-paired). All cron jobs
    target the same conversation, so any job's WeChat delivery works; `market`
    is accepted for API symmetry. The local state DB is read first — it answers
    without the gateway — then the CLI chain.

    Raises when no target can be resolved: every caller already treats an
    exception as a failed WeChat leg and reports it (#1632 removed the
    hard-coded fallback conversation that used to hide this).
    """
    target = _profile_delivery_target('wechat')
    source = target.source if target is not None else 'runtime_job'
    if source != 'runtime_job':
        raise RuntimeError(
            f'WeChat delivery target source {source!r} cannot be resolved '
            '(profile delivery.targets.wechat)')
    for read_source in ('sqlite', 'auto'):
        for j in _openclaw.read_jobs(read_source).entries:
            dl = (j.get('delivery') or {}) if isinstance(j, dict) else {}
            if dl.get('channel') == 'openclaw-weixin' and dl.get('to'):
                return dl.get('channel'), dl.get('to'), dl.get('accountId')
    raise RuntimeError('no WeChat delivery target in the runtime cron jobs')


def _delivery(account=None):
    """The delivery provider for this workspace. OpenClaw today, by construction
    swappable — that is the whole point of the interface.

    Resolved in the adapter layer so the harness is not the place that decides:
    the operator health check needs the same answer and may not import this
    module."""
    from clawock.providers.delivery import default_provider
    return default_provider(account)


def send_wechat(channel, to, account, message, dry_run):
    """Deliver to WeChat through the delivery provider. Returns (ok, tail).

    Now routed through clawock.providers.delivery. `ok` is unchanged: the
    provider reports `failed` exactly where this used to see a non-zero exit,
    so every caller keeps the same two-state answer. The richer status —
    WeChat's success is `unknown`, never `confirmed`, because the cold session
    can drop it silently — is available to callers that ask for it, and
    migrating the watchdogs' mirror-on-suspicion logic onto it is a separate
    change with live delivery consequences.
    """
    return _send_wechat(channel, to, account, message, dry_run)


def send_postflight_wechat(channel, to, account, message, dry_run, *, report_gateway=False):
    return _send_wechat(channel, to, account, message, dry_run,
                        notifier=Notifier(tag='postflight-wechat', log=log,
                                          report_gateway=report_gateway))


def _send_wechat(channel, to, account, message, dry_run, *, notifier=None, event_id=None):
    from clawock.providers import wechat_allowance
    # Every WeChat push goes through here (brief / report / intraday postflight),
    # which makes this the one place that can count Tencent's per-inbound
    # allowance and, on the last few that can still land, ask kcn to renew it.
    ledger = wechat_sends_ledger()
    def prepare(body):
        try:
            return wechat_allowance.annotate(to, body, ledger=ledger)[0]
        except Exception:  # noqa: BLE001 — a counting failure must never cost the send
            return body

    def record(body, result):
        if not dry_run:
            wechat_allowance.record(to, body, result.status != 'failed', ledger=ledger)

    if notifier and not dry_run:
        result = notifier.send(Recipient(channel, str(to), account), message, dry_run=dry_run,
                               event_id=event_id, prepare=prepare, on_result=record)
    else:
        message = prepare(message)
        result = _delivery(account).send(channel, str(to), message, dry_run=dry_run)
        record(message, result)
    return result.status != 'failed', result.detail


def wechat_sends_ledger():
    """Where this desk counts its WeChat pushes (runtime state, gitignored)."""
    return workspace_root() / 'memory' / '.tmp' / 'wechat-sends.json'


def send_telegram(target, message, dry_run):
    """Deliver to Telegram through the delivery provider. Returns (ok, tail).

    Telegram is the cold-session-proof backup channel: unlike WeChat it has no
    idle-session silent-drop (the #81096/#81316 wontfix), so when the intraday
    watchdog judges a WeChat push probably dropped it mirrors here instead."""
    result = _telegram_result(target, message, dry_run)
    return _telegram_confirmed(result, dry_run), result.detail


def _telegram_confirmed(result, dry_run):
    return result.reached_target or (dry_run and result.status == 'accepted')


def telegram_result(target, message, dry_run, *, notifier=None, event_id=None):
    """Send a postflight co-send through the shared notification transport."""
    return _telegram_result(target, message, dry_run,
                            notifier=notifier or Notifier(tag='telegram-cosend', log=log),
                            event_id=event_id)


def _telegram_result(target, message, dry_run, *, notifier=None, event_id=None):
    """Return the transport result before applying Telegram confirmation policy."""
    if notifier:
        return notifier.send(Recipient('telegram', str(target or '')), message,
                             event_id=event_id, dry_run=dry_run)
    if not target:
        from clawock.providers.delivery import DeliveryResult
        return DeliveryResult(
            'failed', 'telegram', '',
            detail='no Telegram target configured (profile delivery.targets.telegram)')
    return _delivery().send('telegram', str(target), message, dry_run=dry_run)


BRIEF_CONTRACT_MODE = 'daily-deep-brief'
# The runtime marks a run failed with these; anything else (including a missing
# status) is not evidence that the attempt is over.
FAILED_RUN_STATUSES = {'error', 'failed', 'failure', 'timeout', 'timed_out',
                       'cancelled', 'canceled'}


def _brief_job_names():
    """Names the contract gives the daily deep brief, or an empty set.

    The contract already names exactly one `daily-deep-brief` job, so renaming
    it there cannot leave a watchdog looking for a job that no longer exists.

    An unreadable contract still degrades to the empty set — the caller has a
    None branch and a watchdog must not crash a cron slot over its own lookup —
    but it no longer does so *silently*. Empty here disables the entire re-run
    limb of the brief watchdog, which is exactly the shape of gate this
    repository requires to carry its own no-op assertion: #775 had a contract
    that could not be read at all, and this function was the one place that
    would have noticed — sitting behind a bare `except Exception: return set()`.
    """
    try:
        from clawock.scheduling import load_contract

        return {job['name'] for job in load_contract().get('jobs', [])
                if job.get('mode') == BRIEF_CONTRACT_MODE and job.get('name')}
    except Exception as e:
        log({'tag': 'brief', 'action': 'contract-unreadable',
             'error': f'{type(e).__name__}: {e}',
             'effect': 'brief watchdog cannot identify its cron job — '
                       're-run and retry-budget limbs are inert this slot'})
        return set()


@dataclass(frozen=True)
class BriefCronRead:
    job: dict | None
    source: str
    names: tuple[str, ...] = ()


def brief_cron_job_state():
    """Same job, read straight from the runtime's state DB instead of the CLI.

    The CLI round-trips through the gateway, which on a bad morning is a
    component that may be hung — and its 120s subprocess timeout would then be
    120s of a caller holding still. SQLite is a local read-only file open with
    its own 5s timeout, it is authoritative for exactly the runtime state this
    is wanted for (`consecutiveErrors`), and it answers whether or not the
    gateway is alive.
    """
    names = tuple(sorted(_brief_job_names()))
    if not names:
        return BriefCronRead(None, 'contract')
    read = _openclaw.read_jobs('sqlite')
    job = next((entry for entry in read.entries
                if isinstance(entry, dict) and entry.get('name') in names), None)
    return BriefCronRead(job, read.source, names)


def cron_run_ended_in_failure(job, today, now=None):
    """Did this job's latest run already end in failure, today?

    Three answers, not two. `None` means no evidence — an unreadable job, a job
    still running, or one whose last run was another day — and a watchdog must
    not act on it, because absence of a report is what #490 showed gets
    misread as a failure.
    """
    if not isinstance(job, dict):
        return None
    state = job.get('state') if isinstance(job.get('state'), dict) else {}
    if job.get('status') == 'running' or state.get('runningAtMs') is not None:
        return None
    last_status = str(state.get('lastStatus') or state.get('lastRunStatus') or '').lower()
    last_run_at = state.get('lastRunAtMs')
    if not isinstance(last_run_at, (int, float)):
        return None
    ran_on = datetime.fromtimestamp(last_run_at / 1000, HKT).strftime('%Y-%m-%d')
    if ran_on != today:
        return None
    if last_status in FAILED_RUN_STATUSES:
        return True
    return False if last_status else None


# Stands in for "the newest finished run" when the slot has none yet but its
# preflight context exists. Compared by identity; it reads as an empty record,
# so every field a caller takes from it is absent rather than borrowed.
UNFINISHED_RUN = {}


def chain_exhausted(runs):
    """All recorded attempts failed; the caller separately requires no context.

    Error reasons can be mixed or absent in cron evidence. Neither proves
    whether preflight ran, so only the context gate may authorize rebuilding.
    Empty evidence, success and unknown statuses must not trigger recovery.
    Shared by report_watchdog (#3162/#3171) and intraday_watchdog.
    """
    return bool(runs) and all(r.get('status') == 'error' for r in runs)


def live_cron_job(job_name):
    runtime = _openclaw.read_jobs('sqlite')
    if runtime.source == 'sqlite':
        return next((job for job in runtime.entries if job.get('name') == job_name), None)
    return None


def note_unobserved_slot(job, slot, *, now, tag, log_event, dry_run,
                         slot_minutes=1, max_late_minutes=30):
    """Record a due trading slot with neither a finished run nor a context."""
    delay = now - slot
    if not job or delay < timedelta(minutes=20):
        return False
    if max_late_minutes is not None and delay >= timedelta(minutes=max_late_minutes):
        return False
    state = job.get('state') or {}
    last_start = state.get('lastRunAtMs')
    if (job.get('status') == 'running' or state.get('runningAtMs') is not None
            or (isinstance(last_start, (int, float)) and last_start >= slot.timestamp() * 1000)):
        return False
    schedule = job.get('schedule') or {}
    try:
        # A host-crontab job is deliberately disabled in OpenClaw.
        if job.get('enabled') is not True:
            spec = next((item for item in load_contract()['jobs']
                         if item['name'] == job.get('name')), {})
            if not spec.get('enabled', True) or not host_trigger(spec):
                return False
            schedule = effective_schedule(spec, slot)
        if schedule.get('kind') != 'cron':
            return False
        tz = ZoneInfo(schedule['tz'])
        start = slot.astimezone(tz)
        clocks = parse_cron_slots(schedule['expr'], tz.key, start)
        due = any(tick <= now and tick.strftime('%H:%M') in clocks
                  for tick in (start + timedelta(minutes=i) for i in range(slot_minutes)))
    except (OSError, KeyError, TypeError, ValueError, AttributeError, ZoneInfoNotFoundError):
        return False
    if not due:
        return False
    detail = f'{tag} at {slot.isoformat()}: no completed run or preflight context; scheduler idle'
    log_event({'tag': tag, 'action': 'scheduled-slot-unobserved', 'reason': detail,
               'expected_slot': slot.isoformat(), 'dry_run': dry_run})
    if not dry_run:
        from clawock.automation import workflow_outcomes
        workflow_outcomes.note_degradation(
            None, 'scheduled_slot_unobserved', detail, at=now, group=tag)
    return True


def _before_next_cron_slot(job, finished_ms, candidate_ms):
    schedule = job.get('schedule') or {}
    expr = schedule.get('expr')
    if schedule.get('kind') != 'cron' or not isinstance(expr, str) or len(expr.split()) != 5:
        return False
    # Only the short backoff window is relevant, and never a daily catch-up.
    if not 0 < candidate_ms - finished_ms < 24 * 60 * 60 * 1000:
        return False
    try:
        tz_name = schedule['tz']
        tz = ZoneInfo(tz_name)
        end = datetime.fromtimestamp(finished_ms / 1000, tz)
        candidate = datetime.fromtimestamp(candidate_ms / 1000, tz)
        days = (candidate.date() - end.date()).days
        for offset in range(days + 1):
            local_day = end + timedelta(days=offset)
            for slot in parse_cron_slots(expr, tz_name, local_day):
                hour, minute = map(int, slot.split(':'))
                regular = local_day.replace(hour=hour, minute=minute, second=0, microsecond=0)
                if end < regular <= candidate:
                    return False
    except (KeyError, TypeError, ValueError, OverflowError, OSError, ZoneInfoNotFoundError):
        return False
    return True


def retry_matches(job, previous, started_ms):
    """The scheduler launched the pending retry, before any new regular slot."""
    retry_ms = scheduled_retry_at(job, previous)
    return (retry_ms is not None and isinstance(started_ms, (int, float))
            and retry_ms <= started_ms
            and _before_next_cron_slot(job, previous['ts'], started_ms))


def scheduled_retry_at(job, last_run):
    # nextRunAtMs includes regular ticks. Only a tick before the next
    # scheduled slot is evidence that the scheduler queued a retry.
    scheduled = last_run.get('nextRunAtMs')
    finished = last_run.get('ts')
    if (last_run.get('status') == 'error' and isinstance(scheduled, (int, float))
            and isinstance(finished, (int, float))
            and _before_next_cron_slot(job, finished, scheduled)):
        return scheduled
    return None


def intraday_run_slots(runs, market, job):
    """Yield each finished run with the slot of its first attempt."""
    from clawock.automation.cron_heartbeat import slot_for

    previous = {}
    owner = None
    for run in runs:
        started = run.get('runAtMs')
        if not isinstance(started, (int, float)):
            continue
        if not job or not retry_matches(job, previous, started):
            owner = slot_for(market, datetime.fromtimestamp(started / 1000, HKT))
        yield run, owner
        previous = run


def active_intraday_slot(market, job_name, now):
    """Resolve the scheduled invocation from its live start and retry chain."""
    from clawock.automation.cron_heartbeat import slot_for

    job = live_cron_job(job_name) if job_name else None
    if job and job.get('id'):
        started = (job.get('state') or {}).get('runningAtMs')
        if isinstance(started, (int, float)):
            history = _openclaw.read_runs(job['id'], 'sqlite').entries
            for _, owner in intraday_run_slots([*history, {'runAtMs': started}], market, job):
                pass
            return owner
    return slot_for(market, now)


def attempt_still_running(context, last_run, *, job_name=None):
    return _attempt_state(context, last_run, job_name=job_name)[0]


def _attempt_state(context, last_run, *, job_name=None):
    """Is a newer attempt in flight than the newest FINISHED run for this slot?

    openclaw writes a run record only with `action: "finished"`, so an attempt
    that is currently executing is invisible to a watchdog reading run history —
    the newest *completed* run can be an `error` from an attempt that has
    already been superseded. The preflight context is the signal that is already
    on disk: it is written at the start of an attempt, so a context generated
    AFTER the newest finished run ended means another attempt began after that
    run and may not have finished. Read live job state first: a manual preflight
    can write a newer context after the scheduled agent has already ended.

    2026-08-11 00:00 US is the case this exists for: attempts at 00:00, 00:01:55
    and 00:03:30 all errored, the fourth started 00:07:14 and ran 275s, and the
    watchdog judged at 00:10:44 on attempt 3's error. It sent the deterministic
    fallback one second before postflight delivered the real report.

    Deferring is safe in one direction only, and it is the right direction: a
    genuinely dead slot writes no newer context, so a real miss still gets its
    backstop. Sending for work that then succeeds is a duplicate, which is what
    this whole gate ordering exists to prevent.

    Shared rather than copied on purpose: the rule was born in intraday_watchdog
    and report_watchdog kept judging still-running slots for weeks because the
    second mode never learned what lived in the first one's file — the exact
    drift the same_generation_window sharing note (#458) already warned about.
    """
    context, last = context or {}, last_run or {}
    generated_at = context.get('generated_at')
    heartbeat = context.get('heartbeat') or {}
    job_name = job_name or heartbeat.get('job')
    if not job_name and context.get('market') and context.get('phase'):
        from clawock.automation.workflow_outcomes import job_for
        job_name = job_for(context['market'], context['phase'])
    job = live_cron_job(job_name) if job_name else None
    if job:
        state = job.get('state') or {}
        running_at = state.get('runningAtMs')
        retry_ms = scheduled_retry_at(job, last)
        if retry_ms is not None:
            now_ms = datetime.now(HKT).timestamp() * 1000
            # A due retry can wait in the scheduler queue. Once it starts,
            # its execution timeout is measured from the actual launch.
            pending = (running_at is None and state.get('nextRunAtMs') == retry_ms
                       and (now_ms <= retry_ms or _before_next_cron_slot(job, last['ts'], now_ms)))
            if pending or retry_matches(job, last, running_at):
                timeout = (job.get('payload') or {}).get('timeoutSeconds')
                if type(timeout) is int and timeout > 0:
                    start_ms = retry_ms if pending else running_at
                    deadline = start_ms / 1000 + timeout
                    return now_ms / 1000 < deadline, deadline
                return True, None
        if generated_at and (job.get('status') == 'running' or running_at is not None):
            if isinstance(running_at, (int, float)) and heartbeat.get('slot'):
                from clawock.automation.cron_heartbeat import slot_for
                active = datetime.fromtimestamp(running_at / 1000, HKT)
                return slot_for(context.get('market'), active)[1] == heartbeat['slot'], None
            return True, None
        if generated_at and isinstance(state.get('lastRunAtMs'), (int, float)):
            # An idle runtime is affirmative evidence when there is no
            # scheduler-confirmed retry for the finished run.
            return False, None
    if last_run is UNFINISHED_RUN:
        # No attempt of this slot has finished at all, and the slot's own
        # preflight context is already on disk: the first attempt is the one
        # in flight (#2646).
        return bool(generated_at), None
    finished_ms = (last_run or {}).get('ts')
    if not generated_at or not isinstance(finished_ms, (int, float)):
        return False, None
    try:
        started = datetime.fromisoformat(generated_at)
    except (TypeError, ValueError):
        return False, None
    if started.tzinfo is None:
        started = started.replace(tzinfo=HKT)
    finished = datetime.fromtimestamp(finished_ms / 1000, HKT)
    return started > finished, None


def wait_out_inflight(context, last, *, refresh, budget_s, poll_s, tag,
                      lead=None, trail=None, sleep=None, job_name=None):
    """Hold the slot open while a newer attempt is still running. Returns
    `(context, last, waited_s)`.

    WAIT, DON'T DEFER (#988 report, #1532 intraday). A watchdog pass is the
    verdict for its slot. Returning with a `defer` left a retry chain that then
    died with no report, no backstop and one log line. So poll until the attempt
    finishes (then judge on ITS run and context) or until the wait budget
    runs out. A retry backed by scheduler evidence can extend that budget
    through its configured timeout. Callers run their marker gate
    after this, so an attempt that lands during the wait counts as delivered and
    is not sent a second time.

    One loop for both watchdogs. The two copies could drift apart the way
    `attempt_still_running` once did. `refresh(context, last)` returns the
    entry's fresh `(context, last)` after each poll. `lead` / `trail` are the
    entry's own log fields, before and after the shared ones.
    """
    lead, trail = lead or {}, trail or {}
    sleep = sleep or time.sleep  # resolved per call, so a patched time.sleep is seen
    waited = 0
    started_s = datetime.now(HKT).timestamp()
    budget = budget_s
    while budget_s > 0:
        running, retry_deadline_s = _attempt_state(context, last, job_name=job_name)
        if not running:
            break
        if retry_deadline_s is not None:
            budget = max(budget, retry_deadline_s - started_s)
        if waited >= budget:
            break
        log({'tag': tag, 'action': 'wait-inflight',
             'reason': ('scheduler has a retry for this slot' if retry_deadline_s else
                        'runtime or newer context shows an active attempt'),
             **lead,
             'context_generated_at': (context or {}).get('generated_at'),
             'last_finished_ms': last.get('ts'),
             'waited_s': waited, 'budget_s': budget,
             **trail})
        delay = min(poll_s, budget - waited)
        sleep(delay)
        waited += delay
        context, last = refresh(context, last)
    return context, last, waited


def log_after_wait(context, last, *, waited, budget_s, tag, run_at, lead=None, job_name=None):
    """The line that always follows a wait: the verdict below is real, never a defer."""
    still_running = attempt_still_running(context, last, job_name=job_name)
    log({'tag': tag,
         # Never `defer` again: this line always precedes a real verdict.
         'action': 'proceed-after-wait' if still_running else 'attempt-finished',
         'reason': ('in-flight budget exhausted — judging on the evidence '
                    'that exists' if still_running else
                    'the in-flight attempt finished; judging on its run'),
         **(lead or {}),
         'waited_s': waited, 'budget_s': max(budget_s, waited),
         'context_generated_at': (context or {}).get('generated_at'),
         'last_finished_ms': last.get('ts'), 'run_at': run_at})


def rerun_cron_job(job_id, dry_run=False):
    """Return the enqueue acknowledgement (True, False, or unknown) and its detail."""
    if dry_run:
        return True, f'(dry-run) openclaw cron run {job_id}'
    return _openclaw.run_cron_job(job_id)


def cron_retry_budget(job):
    """Has this job run out of runtime retries? See providers.openclaw."""
    return _openclaw.cron_retry_budget(job)


# Raising `cron.retry.maxAttempts` past this is rejected by the runtime's config
# schema, so it bounds what the operator can do about an exhausted budget.
CRON_MAX_ALLOWED_ATTEMPTS = _openclaw.RUNTIME_MAX_ALLOWED_ATTEMPTS


def dispatch_brief_fallback(dry_run=False):
    """Fire .github/workflows/brief-fallback.yml on demand. Returns (ok, tail_of_output).

    Why the on-box watchdog triggers this instead of leaving it to the workflow's own
    `cron: 25 0 * * 1-5` (08:25 HKT): GHA scheduled crons routinely fire 1-3h late
    (2026-07-15 landed 11:41 HKT), and the workflow refuses to build a pre-open brief
    once HKT hour >= 10 — so its own schedule lands AFTER its own lateness gate and it
    skips. Every fallback run through 2026-07-15 was such a skip; the path had never
    once generated a brief until it was dispatched by hand on 2026-07-16.
    workflow_dispatch has no such delay (observed: job started 9s after the call).

    Off-host on purpose: the box is what dies under the 08:00 brief, so the recovery
    path must not need the box to be healthy — only alive enough to make one API call."""
    from clawock.providers.delivery import delivery_disabled

    cmd = ['gh', 'workflow', 'run', 'brief-fallback.yml']
    if delivery_disabled():
        return False, 'outbound dispatch blocked by CLAWOCK_DELIVERY_DISABLED'
    if dry_run:
        return True, '(dry-run) ' + ' '.join(cmd)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=str(WS))
        return r.returncode == 0, (r.stdout + r.stderr)[-400:]
    except Exception as e:
        return False, str(e)[:300]


BRIEF_FALLBACK_WORKFLOW = 'brief-fallback.yml'
# 09:05 dispatch + this budget must finish before 10:00 HKT, after which
# brief-fallback.yml refuses to build a pre-open brief anyway. Observed runtime is
# ~5-8 min (2026-08-11: 8m01s), so 15 min covers a slow run without risking the
# hard cutoff, and a timeout here is reported as 'pending', never as success.
# 60s polling halves the gh spawn count against a ~5-8min run; the worst-case
# +30s detection lag is irrelevant for a message that lives for hours.
BRIEF_FALLBACK_POLL_BUDGET_S = 15 * 60
BRIEF_FALLBACK_POLL_INTERVAL_S = 60


def _parse_iso(value):
    """Timezone-aware datetime from an ISO-8601 string, or None.

    Both offset forms have to normalise to the same instant: the dispatch timestamp is
    written in HKT (`...T09:05:04+08:00`) while GitHub reports `createdAt` in UTC
    (`...T01:05:04Z`). Comparing those as strings ranks the UTC one earlier and drops
    the very run we just dispatched, which would make every outcome 'unknown'."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None


def _gh_json(args, timeout=60):
    """Run a `gh` command expecting JSON on stdout. Returns (parsed, error).

    `error` is None only on success. Keeping it separate matters here: a lookup
    that FAILED and a lookup that found nothing used to collapse into the same
    `None`, so a broken `gh` reported itself as "no run found" — the same shape
    of lie this function's only consumer exists to stop telling.
    """
    try:
        r = subprocess.run(['gh'] + args, capture_output=True, text=True,
                           timeout=timeout, cwd=str(WS))
    except Exception as e:
        return None, f'gh {args[0]} failed: {str(e)[:120]}'
    if r.returncode != 0:
        return None, f'gh {args[0]} exited {r.returncode}: {(r.stderr or "").strip()[:120]}'
    try:
        return json.loads(r.stdout), None
    except Exception as e:
        return None, f'gh {args[0]} returned unparseable JSON: {str(e)[:120]}'


_RUN_URL_RE = re.compile(r'/actions/runs/(\d+)')


def run_id_from_dispatch_out(dispatch_out):
    """The run id `gh workflow run` already printed, or None.

    `dispatch_brief_fallback` returns the run's URL. Reading the id out of it
    beats re-discovering the run by timestamp, which is what #512 was: the
    dispatch stamp carries microseconds, GitHub truncates `createdAt` to the
    second, and the run we had just dispatched always sorted as "older than the
    dispatch" and got discarded."""
    m = _RUN_URL_RE.search(str(dispatch_out or ''))
    return m.group(1) if m else None


def await_brief_fallback_outcome(since_iso, dry_run=False,
                                 budget_s=BRIEF_FALLBACK_POLL_BUDGET_S,
                                 interval_s=BRIEF_FALLBACK_POLL_INTERVAL_S,
                                 sleep=time.sleep, now=None, dispatch_out=None):
    """Block until the dispatched brief-fallback run finishes. Returns (state, detail).

    state is one of 'success' | 'failure' | 'pending' | 'unknown'.

    Why this exists (2026-08-11): `dispatch_brief_fallback` returns the exit status of
    `gh workflow run`, i.e. "the dispatch was accepted" — and the 09:05 alert used that
    to tell kcn "✅ 已 dispatch ... 约 5-10 分钟落盘并 push". That day the dispatch was
    accepted and the run failed 8 minutes later (the model hit max_tokens, so plan.json
    never validated and nothing was written). Both the on-box 08:00 path and the only
    automatic recovery path were dead, and the last signal kcn received was a green
    check. Detecting a miss and then reporting a fabricated success is worse than not
    detecting it, so the miss alert now reports what the run actually did.

    Never returns 'success' on a timeout or on any lookup failure: an unverified run is
    'pending'/'unknown', which the alert renders as "outcome unverified", not as done."""
    now = now or (lambda: datetime.now(HKT))
    if dry_run:
        return 'pending', '(dry-run) outcome polling skipped'

    deadline = now().timestamp() + budget_s
    # Preferred: the dispatch already told us WHICH run this is, so no time-window
    # heuristic is needed at all (#512). It also removes the "two dispatches in the
    # same minute" ambiguity the search path never handled.
    run_id = run_id_from_dispatch_out(dispatch_out)
    # A dispatch we cannot date cannot be used to reject stale runs, so fall back to
    # "any run" rather than silently discarding every candidate.
    since = _parse_iso(since_iso)
    if since is not None:
        # GitHub reports createdAt truncated to the second while the dispatch stamp
        # carries microseconds, and `gh workflow run` only returns once the run
        # exists — so the run we just dispatched lands in the SAME second and used
        # to compare as strictly older, discarding the only candidate that could
        # ever match (#512: two consecutive days recorded 'unknown' for runs that
        # had actually FAILED). Truncating our side too compares like with like.
        since = since.replace(microsecond=0)
    run = None
    lookup_error = None
    while True:
        if run_id:
            run, lookup_error = _gh_json(
                ['run', 'view', run_id,
                 '--json', 'databaseId,status,conclusion,url,createdAt'])
        else:
            runs, lookup_error = _gh_json(
                ['run', 'list', '--workflow', BRIEF_FALLBACK_WORKFLOW,
                 '--event', 'workflow_dispatch', '--limit', '5',
                 '--json', 'databaseId,status,conclusion,url,createdAt'])
            if runs:
                # Only consider runs created at/after our dispatch, so a stale earlier
                # run can never be mistaken for this one's outcome. Compared as instants:
                # the two sides arrive in different timezones (see _parse_iso).
                dated = [(r, _parse_iso(r.get('createdAt'))) for r in runs]
                fresh = [(r, t) for r, t in dated
                         if t is not None and (since is None or t >= since)]
                if fresh:
                    run = max(fresh, key=lambda rt: rt[1])[0]
        if run and run.get('status') == 'completed':
            conclusion = run.get('conclusion') or 'unknown'
            url = run.get('url') or ''
            if conclusion == 'success':
                return 'success', url
            return 'failure', f'{conclusion} {url} {_gh_run_failure_detail(run)}'.strip()
        if now().timestamp() + interval_s > deadline:
            if run:
                return 'pending', (f'still {run.get("status") or "unknown"} after '
                                   f'{budget_s // 60}min: {run.get("url") or ""}')
            # "we could not look" and "there is nothing to find" are different
            # facts, and the alert should not present the first as the second.
            if lookup_error:
                return 'unknown', (f'run lookup kept failing for '
                                   f'{budget_s // 60}min: {lookup_error}')
            scope = f'run {run_id}' if run_id else 'workflow_dispatch run'
            return 'unknown', f'no {scope} found within {budget_s // 60}min'
        sleep(interval_s)


def _gh_run_failure_detail(run, max_len=300):
    """Best-effort one-line reason a fallback run failed; '' when unavailable."""
    run_id = run.get('databaseId')
    if not run_id:
        return ''
    try:
        r = subprocess.run(['gh', 'run', 'view', str(run_id), '--log-failed'],
                           capture_output=True, text=True, timeout=120, cwd=str(WS))
    except Exception:
        return ''
    if r.returncode != 0:
        return ''
    # Keep the last real output lines; the failing step's error is at the tail.
    lines = [ln.split('\t')[-1].strip() for ln in r.stdout.splitlines() if ln.strip()]
    lines = [ln for ln in lines if not ln.startswith('##[group]')]
    return ' / '.join(lines[-3:])[:max_len]


def telegram_with_receipt(path, send, *, sender, dry_run=False, upgrade=False):
    """Deduplicate the Telegram leg across both senders for a single slot."""
    if path is None or dry_run:
        return send()
    from clawock.safe_io import file_lock, safe_write_json

    def _deliver_and_record():
        if not upgrade and delivery_receipts.telegram_confirmed(path):
            return True, 'Telegram already confirmed for this slot'
        ok, out = send()
        if ok:
            try:
                safe_write_json(str(path), delivery_receipts.build_receipt(
                    ts=int(datetime.now().timestamp() * 1000), sent_ok=False, tg_ok=True,
                    sender=sender))
            except OSError as exc:
                # Delivery already happened. The caller can still record it in
                # the combined slot receipt and release the claim if that lands.
                print(f'warn: Telegram receipt write failed: {type(exc).__name__}',
                      file=sys.stderr)
        return ok, out

    lock = file_lock(path)
    locked = False
    try:
        lock.__enter__()
        locked = True
    except OSError as exc:
        # Lock creation/acquisition failed (e.g. unwritable directory or colliding
        # path). Degrade like a receipt-write failure rather than aborting the leg
        # and skipping the combined slot receipt.
        print(f'warn: Telegram receipt lock failed: {type(exc).__name__}',
              file=sys.stderr)
    try:
        return _deliver_and_record()
    finally:
        if locked:
            try:
                lock.__exit__(None, None, None)
            except OSError as exc:
                print(f'warn: Telegram receipt unlock failed: {type(exc).__name__}',
                      file=sys.stderr)


def send_preflight_failure_alert(product_receipt, job_name, *, send, dry_run):
    """Deduplicate the alert independently of the report's delivery receipt."""
    receipt = product_receipt.with_suffix('.preflight-alert.json')
    body = f'🧯 {job_name}预检失败，本档未生成可投递报告。'
    return telegram_with_receipt(
        receipt, lambda: send(body), sender='watchdog', dry_run=dry_run,
    )


def send_per_policy(kind, message, *, tag, market=None, dry_run=False,
                    wechat=None, telegram=None, resolve=None, telegram_done=False,
                    telegram_message=None, telegram_receipt=None, upgrade=False):
    """Send one report to the channels the delivery policy names for its kind.

    Returns `(wechat_ok, wechat_out, telegram_ok)`. The three postflights each
    carried this sequence by hand — resolve the WeChat target, send, co-send to
    Telegram — and the policy of which channels a kind goes to lived in all three.
    It lives in `delivery_receipts.CHANNELS` now; this is the one place that
    reads it.

    `wechat` / `telegram` / `resolve` are the caller's own send functions, looked
    up in the caller's module at call time. That is deliberate: the postflight
    tests replace those names on the postflight module, and a helper that called
    its own copies would route a test's "send" to the real WeChat.

    `telegram_done`: an earlier run of this same slot already landed Telegram and
    only WeChat failed (see `delivered_channels`). The re-run owes WeChat alone;
    co-sending again would put a second copy in Telegram, so the Telegram leg
    reports the recorded success instead of sending.

    `telegram_message`: the Telegram rendering when it differs from WeChat's
    (the intraday card bolds rows for WeChat only; Telegram keeps the plain
    table). Defaults to `message`.
    """
    from concurrent.futures import ThreadPoolExecutor
    from clawock.automation.delivery_receipts import CHANNELS
    policy = CHANNELS[kind]
    wechat = wechat or send_postflight_wechat
    telegram = telegram or cosend_telegram
    resolve = resolve or resolve_wechat_target
    wechat_ok, wechat_out, telegram_ok = False, 'wechat is not in the delivery policy', False

    def _run_wechat():
        try:
            channel, to, account = resolve(market) if market else resolve()
            return wechat(channel, to, account, message, dry_run=dry_run)
        except Exception as e:  # noqa: BLE001 — a failed channel must not stop the other
            return False, str(e)[:300]

    def _run_telegram():
        # Same call shape the postflights always used: `dry_run` only when set.
        plain = message if telegram_message is None else telegram_message
        def send_telegram_leg():
            return telegram(plain, tag, dry_run=True) if dry_run else telegram(plain, tag)

        try:
            ok, _ = telegram_with_receipt(
                telegram_receipt, send_telegram_leg, sender='postflight',
                dry_run=dry_run, upgrade=upgrade)
            return ok
        except Exception as exc:  # noqa: BLE001 — a failed channel must not stop the other or skip receipt
            print(f'warn: Telegram leg failed: {type(exc).__name__}: {str(exc)[:200]}',
                  file=sys.stderr)
            return False

    need_wechat = 'wechat' in policy
    need_telegram = 'telegram' in policy and not telegram_done
    if 'telegram' in policy and telegram_done:
        telegram_ok = True

    if need_wechat and need_telegram:
        # WeChat and Telegram are independent transports (~15-20s each through the
        # gateway CLI). Sending them concurrently halves postflight delivery wall
        # time while preserving per-channel error isolation and receipts.
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_wechat = pool.submit(_run_wechat)
            f_telegram = pool.submit(_run_telegram)
            wechat_ok, wechat_out = f_wechat.result()
            telegram_ok = f_telegram.result()
    else:
        if need_wechat:
            wechat_ok, wechat_out = _run_wechat()
        if need_telegram:
            telegram_ok = _run_telegram()
    return wechat_ok, wechat_out, telegram_ok


def cosend_telegram(message, tag, dry_run=False, *, notifier=None, event_id=None,
                    report_gateway=False):
    """Unconditional Telegram co-send for high-value cron reports (brief / staged
    report / intraday). Called from each postflight RIGHT AFTER the WeChat send.

    WHY ALWAYS, not on cold-detection (2026-07-03, kcn's call): WeChat cannot
    confirm REAL delivery — a cold-session silent drop still returns a messageId
    and sent_ok=true (#81096/#81316 wontfix), so no marker/token signal reliably
    tells a landed send from a dropped one. Rather than guess the WeChat state, we
    ALWAYS also push the same body to Telegram (the cold-proof channel, @clawock_bot).
    A duplicate when WeChat did land is far cheaper than a silent miss. Best-effort:
    never raises; logs the outcome to watchdog.jsonl. Returns (ok, tail_of_output)."""
    status, message_id = 'failed', None
    try:
        notifier = notifier or Notifier(tag=tag, log=log, report_gateway=report_gateway)
        result = telegram_result(telegram_target(), message, dry_run,
                                 notifier=notifier, event_id=event_id)
        ok = _telegram_confirmed(result, dry_run)
        out, status = result.detail, result.status
        message_id = result.receipt
    except Exception as e:
        ok, out = False, str(e)[:300]
    entry = {'tag': tag, 'action': 'telegram-cosend', 'sent_ok': bool(ok),
             'status': status,
             'message_id': message_id,
             'dry_run': bool(dry_run)}
    if not ok:
        # The failure tail used to be returned to a caller that dropped it, so a
        # failed co-send left no reason anywhere — three of them on 2026-08-31
        # (brief 08:08, hk-open 09:34, intraday-hk 10:04) each cost a watchdog
        # mirror and none of them can be explained after the fact. `tg_ok=false`
        # is what makes the watchdog fire, so the reason belongs in the same log
        # as the firing.
        entry['detail'] = (out or 'no output from the transport')[-300:]
    log(entry)
    return ok, out


def delivered_channels(marker_path, within_ms=None, slot=None):
    """(wechat_ok, telegram_ok) a prior run of this slot recorded in its send marker.

    The two channels are independent delivery targets and are judged separately.
    WeChat counts as delivered when the postflight's own send succeeded
    (`sent_ok`) or a watchdog WeChat backstop later landed it
    (`wechat_backstop.ok`, see `wechat_backstop`); Telegram when `tg_ok`.

    marker_path : the per-slot send marker written by the postflight
      (report-sent-{market}-{phase}-{date}.json, brief-sent-{date}.json,
       intraday-sent-{market}.json).
    within_ms   : None → any-age marker counts (report/brief markers are keyed per
      phase+date and legitimately fire once/day). Set a window for intraday, whose
      marker is per-market (not per-slot): a retry lands within minutes while the
      legit next slot is ~30min later, so only a *recent* marker means "retry".
    slot        : the slot this run belongs to (its context's `heartbeat.slot`).
      A marker that names a DIFFERENT slot is the previous slot's receipt, not a
      prior attempt of this one, however recent: a 10:00 slot that landed at
      10:18 is 17min old when the 10:30 slot's postflight runs at 10:35, and the
      window alone read that as "already delivered" and sent nothing (#1555).
      A marker or caller without a slot falls back to the window alone.
    An unreadable, torn, out-of-window or other-slot marker proves nothing:
    (False, False).
    """
    m = delivery_receipts.read_receipt(marker_path)
    if m is None:
        return False, False
    if within_ms is not None:
        ts = m.get('ts')
        if type(ts) not in (int, float):
            return False, False
        age = int(datetime.now().timestamp() * 1000) - ts
        if age >= within_ms:
            return False, False
    if slot and m.get('slot') and m.get('slot') != slot:
        return False, False
    return delivery_receipts.channels_with_backstop(m)



def brief_delivery_lock(marker_path, dry_run):
    """Serialize brief sends and their receipts across postflight and watchdog."""
    from contextlib import nullcontext
    from clawock.safe_io import file_lock

    if dry_run:
        return nullcontext()
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    return file_lock(marker_path)


def already_delivered(marker_path, within_ms=None, slot=None):
    """Idempotency guard for a postflight's PRIMARY (WeChat) send — returns True if
    a prior run of this same slot already delivered it to WeChat, so the WeChat
    send must be skipped.

    WHY (2026-07-11): openclaw marks a cron run `error` and AUTO-RETRIES the whole
    agent turn when the *post-turn summary generation* fails — its model fallback
    chain (minimax→glm→deepseek→anthropic…) is frequently all-down (overloaded /
    billing / session-limit; see memory: openclaw-xiaomi-fallback). But the WeChat
    report already went out inside that turn, so each retry re-runs the harness and
    re-sends → kcn got the same slot 2–4×. The delivery layer is per-run single-send;
    the dup is at the RUN layer. This guard makes the postflight send idempotent per
    slot regardless of how many times openclaw retries.

    WECHAT ONLY (2026-09-17). This used to answer "WeChat OR Telegram", so a slot
    whose WeChat send failed but whose Telegram co-send landed read as delivered:
    the 08:03 brief that day recorded `sent_ok=false` (`ret=-2 prepare failed`),
    `tg_ok=true`, every later postflight run skipped the send and reported
    `wechat_sent: true`, and nothing ever retried WeChat. A Telegram success is
    not a WeChat delivery. Callers that must not double Telegram on the WeChat
    re-send read `delivered_channels` and pass `telegram_done` to
    `send_per_policy`.
    """
    return delivered_channels(marker_path, within_ms, slot)[0]


# A retry of an intraday slot lands minutes after the first attempt; the next
# legitimate slot is 30 minutes later (see `delivered_channels`).
INTRADAY_RETRY_WINDOW_MS = 20 * 60 * 1000


def slot_shipped(tmp, kind, *, market=None, phase=None, date=None, slot=None):
    """Whether an EARLIER attempt already delivered this slot to WeChat.

    The workflow-outcomes row of a slot describes the product that was
    delivered, so it belongs to the attempt that delivered it. openclaw re-runs
    a whole turn (preflight included) after a post-turn error, and kcn or a
    watchdog can re-run a preflight later the same day; those attempts map to
    the same slot. Each one used to file its own outcome — an input or
    preflight failure, a rejected rewrite, a fresh preflight's diagnostics —
    over the delivered attempt's stages, because it wrote the ledger before
    (or without) reading the receipt: the report retry named a delivered slot
    `degraded` (#2961), a preflight start marker emptied a delivered brief's
    diagnostics (#2960). A preflight or postflight therefore asks this once,
    at its start, and files no product stage when the answer is yes.

    Read it before this process sends anything: afterwards the receipt also
    shows this process's own send. WeChat-only, like `already_delivered` — a
    slot only Telegram reached is still owed WeChat, and the attempt that
    re-sends it is a delivering one.
    """
    marker = delivery_receipts.receipt_path(
        tmp, kind, market=market, phase=phase, date=date)
    within_ms = INTRADAY_RETRY_WINDOW_MS if kind == 'intraday' else None
    return already_delivered(marker, within_ms=within_ms, slot=slot)


HOST_FLAG_KEEP_DAYS = 7


def _host_delivery_state_dir():
    """Host-wide (not per-checkout) home of the backstop dedupe flags, or None.

    `CLAWOCK_DELIVERY_STATE_DIR` overrides it; set empty it turns the host
    flag off (the test suite does, so tests never write under $HOME).
    """
    from clawock.providers.host_state import delivery_state_dir
    return delivery_state_dir()


def _claim_host_flag(name):
    """True when this process is the first on this HOST to back this slot up.

    The per-checkout flag is keyed by the tree it lives in, so a second checkout
    able to run a watchdog re-sent the same slot (#2291). The flag name already
    carries tag and slot; taking it once more outside any checkout makes the
    promise "(tag, slot) at most once" hold across trees. An unusable host
    directory does not block the send: the per-checkout flag is already held.
    """
    state_dir = _host_delivery_state_dir()
    if state_dir is None:
        return True
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        cutoff = time.time() - HOST_FLAG_KEEP_DAYS * 86400
        for old in state_dir.glob('*.done'):
            if old.stat().st_mtime < cutoff:
                old.unlink(missing_ok=True)
        fd = os.open(state_dir / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, datetime.now(HKT).isoformat().encode())
        os.close(fd)
    except FileExistsError:
        return False
    except OSError:
        return True
    return True


def _backstop_claim_spec(kind, marker, marker_path, market=None):
    """Derive the shared per-slot send claim path and staleness window (#4204).

    Retry postflights hold `claim_path` across check → send → receipt; sharing
    that exact claim prevents a concurrent retry and `wechat_backstop` from
    double-sending WeChat for the same slot.
    """
    stale_ms = INTRADAY_RETRY_WINDOW_MS if kind == 'intraday' else SEND_CLAIM_STALE_MS
    path = Path(marker_path)
    parsed = delivery_receipts.parse_receipt_name(path.name)
    if parsed is not None:
        parsed_kind, parts = parsed
        if parsed_kind == 'report' and len(parts) >= 5:
            return delivery_receipts.claim_path(
                path.parent, 'report',
                market=parts[0], phase=parts[1], date='-'.join(parts[2:]),
            ), SEND_CLAIM_STALE_MS
        if parsed_kind == 'intraday' and parts:
            return delivery_receipts.claim_path(
                path.parent, 'intraday',
                market=market or parts[0],
                slot=marker.get('slot') if isinstance(marker, dict) else None,
            ), INTRADAY_RETRY_WINDOW_MS
        if parsed_kind == 'brief' and len(parts) >= 3:
            return delivery_receipts.claim_path(
                path.parent, 'brief', date='-'.join(parts),
            ), SEND_CLAIM_STALE_MS
    return None, stale_ms


def wechat_backstop(kind, tag, message, marker, marker_path, flag_path, dry_run,
                    market=None, wechat=None, telegram=None, resolve=None,
                    body_source=None, claim_path=None):
    """Retry WeChat ONCE for a slot whose postflight WeChat send confirmably failed.

    The watchdogs stopped re-sending WeChat on 2026-07-09 (kcn's call) because a
    marker that merely looked stale or mismatched could not tell a landed WeChat
    send from a dropped one, and the resend duplicated reports. This backstop does
    not reopen that: it acts only on `sent_ok is False` in a marker the caller has
    already matched to this slot — the delivery provider returned `failed`
    (e.g. `ret=-2 prepare failed`), not `unknown`, so nothing reached WeChat.
    A missing, stale or mismatched marker never reaches here.

    WHY (2026-09-17): that day's 08:03 brief failed WeChat and landed Telegram;
    brief_watchdog saw `tg_ok` and logged "no backstop", so the WeChat miss was
    neither retried nor reported anywhere kcn reads.

    At most once per slot: `claim_send` arbitrates against a concurrent
    postflight retry on the same slot (#4204); `flag_path` is created with
    O_EXCL BEFORE the send, so a crash mid-send or a second watchdog pass cannot
    double it; the same name is then claimed host-wide (`_claim_host_flag`) so a
    second checkout cannot either. On success the marker gains
    `wechat_backstop.ok=true` (its `sent_ok` stays the postflight's own result,
    which is what the delivery health counts); a postflight re-run then reads
    WeChat as delivered. On failure kcn gets a Telegram alert naming the WeChat
    miss — never a silent log line.

    `kind` is the delivery-policy kind; a kind without WeChat is never retried.
    `wechat` / `telegram` / `resolve` default to this module's senders, and are
    injectable for the same reason as in `send_per_policy`.

    Returns None when no retry was due, else whether the WeChat retry landed.
    """
    from clawock.automation.delivery_receipts import CHANNELS
    if 'wechat' not in CHANNELS.get(kind, ()):
        return None
    if not isinstance(marker, dict) or marker.get('sent_ok') is not False:
        return None
    backstop = marker.get('wechat_backstop')
    if isinstance(backstop, dict) and backstop.get('ok') is True:
        return None
    if not (message or '').strip():
        log({'tag': tag, 'action': 'wechat-backstop-skip',
             'reason': 'WeChat failed but there is no body to re-send'})
        return None
    wechat = wechat or send_postflight_wechat
    telegram = telegram or send_telegram
    resolve = resolve or resolve_wechat_target
    flag_path = Path(flag_path)

    resolved_claim = None
    if not dry_run:
        if claim_path is not None:
            resolved_claim = Path(claim_path)
            stale_ms = (INTRADAY_RETRY_WINDOW_MS if kind == 'intraday'
                        else SEND_CLAIM_STALE_MS)
        else:
            resolved_claim, stale_ms = _backstop_claim_spec(
                kind, marker, marker_path, market=market)
        if resolved_claim is not None:
            won, claim_reason = claim_send(resolved_claim, stale_after_ms=stale_ms)
            if not won:
                log({'tag': tag, 'action': 'wechat-backstop-skip',
                     'reason': f'send already claimed ({claim_reason})'})
                return None

    skip_sentinel = object()

    def _preflight_under_claim():
        if dry_run:
            return None
        # Re-read the marker while holding the shared per-slot claim: a retry
        # that finished between our initial read and claim acquisition already
        # updated `sent_ok` / `wechat_backstop` (#4204).
        fresh = delivery_receipts.read_receipt(marker_path)
        if isinstance(fresh, dict):
            if fresh.get('sent_ok') is not False:
                log({'tag': tag, 'action': 'skip',
                     'reason': 'WeChat already delivered by retry (marker updated)'})
                return skip_sentinel
            fresh_backstop = fresh.get('wechat_backstop')
            if isinstance(fresh_backstop, dict) and fresh_backstop.get('ok') is True:
                log({'tag': tag, 'action': 'skip',
                     'reason': 'WeChat backstop already landed (marker updated)'})
                return skip_sentinel
        try:
            flag_path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(flag_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, datetime.now(HKT).isoformat().encode())
            os.close(fd)
        except FileExistsError:
            log({'tag': tag, 'action': 'skip',
                 'reason': 'WeChat backstop already attempted this slot (dedupe flag)'})
            return skip_sentinel
        except OSError as e:
            # Without the flag the attempt cannot be kept to one; do not send.
            log({'tag': tag, 'action': 'wechat-backstop-skip',
                 'reason': f'dedupe flag unwritable: {e}'})
            return skip_sentinel
        if not _claim_host_flag(flag_path.name):
            log({'tag': tag, 'action': 'skip',
                 'reason': 'WeChat backstop already attempted this slot from '
                           'another checkout on this host (host dedupe flag)'})
            return skip_sentinel
        return None

    def _do_wechat():
        ch = None
        try:
            ch, to, account = resolve(market) if market else resolve()
            ok_, out_ = wechat(ch, to, account, message, dry_run=dry_run)
        except Exception as e:  # noqa: BLE001 — the alert below must still go out
            ok_, out_ = False, str(e)[:300]
        return ok_, out_, ch

    def _write_backstop_marker(result):
        if dry_run:
            return False
        ok_, out_, _ch = result
        try:
            current = json.loads(Path(marker_path).read_text())
            if isinstance(current, dict):
                current['wechat_backstop'] = {
                    'ok': bool(ok_), 'at': datetime.now(HKT).isoformat(),
                    **({} if ok_ else {'detail': (out_ or '')[-200:]}),
                }
                from clawock.safe_io import safe_write_text
                safe_write_text(str(marker_path), json.dumps(current, ensure_ascii=False))
                return True
        except Exception as e:  # noqa: BLE001 — the send result is already logged
            log({'tag': tag, 'action': 'wechat-backstop-marker-write-failed',
                 'detail': str(e)[:300]})
            return False
        return False

    send_result, _marker_written = send_under_claim(
        resolved_claim, _do_wechat, _write_backstop_marker,
        receipt_label='wechat backstop marker',
        skip_if=_preflight_under_claim,
    )
    if send_result is skip_sentinel:
        return None
    ok, out, channel = send_result
    first_failure = (marker.get('out') or '')[-200:]
    entry = {'tag': tag, 'action': 'wechat-backstop', 'dry_run': bool(dry_run),
             'sent_ok': bool(ok), 'postflight_wechat_detail': first_failure,
             'slot': marker.get('slot'), 'context_id': marker.get('context_id'),
             'body_source': body_source or 'unspecified',
             'body_chars': len(message),
             'body_sha256': hashlib.sha256(message.encode('utf-8')).hexdigest()}
    if not ok:
        entry['detail'] = (out or 'no output from the transport')[-300:]
    log(entry)
    miss_subject = str(channel or 'wechat')
    if not dry_run:
        _note_backstop_on_outcome(tag, marker, entry)
    if ok and not dry_run:
        # The condition cleared: the next miss on this channel is a new event
        # and alerts again (#2292).
        _miss_flag(flag_path.parent, miss_subject).unlink(missing_ok=True)
    if not ok and not dry_run and not _first_miss_today(flag_path.parent, miss_subject):
        # 2026-09-25: WeChat refused every intraday slot (ret=-2) and kcn got
        # this alert on Telegram after every card — an error message every 30
        # minutes for one known condition (feedback: no per-run alerts). The
        # allowance is per CHANNEL and HKT day, not per job tag: one outage hit
        # nine tags and bought nine alerts differing by a name (#2292). Later
        # misses are logged and counted by the data-health card's tally.
        log({'tag': tag, 'action': 'wechat-miss-alert-suppressed',
             'reason': f'already alerted for {miss_subject} today'})
    elif not ok:
        alert = (f'⚠️ 微信未送达：{tag}\n\n'
                 f'postflight 微信发送失败（{first_failure or "无输出"}），'
                 f'watchdog 补发一次也失败（{(out or "无输出")[-200:]}）。\n'
                 f'这一条请以 Telegram 为准；微信不会再自动重试。'
                 f'今天微信通道之后的失败（不分档位）不再逐条提醒，恢复后再掉会重新提醒；'
                 f'次数见数据健康牌。')
        try:
            alert_target = telegram_target()
            alert_ok, alert_out = telegram(alert_target, alert, dry_run)
        except Exception as e:  # noqa: BLE001
            alert_target, alert_ok, alert_out = None, False, str(e)[:300]
        log({'tag': tag, 'action': 'wechat-miss-alert', 'dry_run': bool(dry_run),
             'sent_ok': bool(alert_ok), 'target': alert_target,
             **({} if alert_ok else {'detail': (alert_out or '')[-300:]})})
    return bool(ok)


def _note_backstop_on_outcome(tag, marker, evidence):
    """Tell the outcome ledger this slot did reach WeChat after all (#2272)."""
    try:
        from clawock.automation import workflow_outcomes
        slot = marker.get('slot') if isinstance(marker.get('slot'), str) else None
        job = None
        if tag == 'brief':
            job = workflow_outcomes.job_for(brief=True)
        elif not str(tag).startswith('intraday-') and '-' in str(tag):
            job = workflow_outcomes.job_for(*str(tag).split('-', 1))
        if slot or job:
            workflow_outcomes.record_wechat_backstop(
                slot=slot, job_name=job, sent_ok=evidence["sent_ok"],
                body_source=evidence["body_source"], body_chars=evidence["body_chars"],
                body_sha256=evidence["body_sha256"], detail=evidence.get("detail"))
    except Exception as e:  # noqa: BLE001 — bookkeeping must not undo a landed send
        log({'tag': tag, 'action': 'wechat-backstop-outcome-not-recorded',
             'detail': str(e)[:200]})


def _miss_flag(flag_dir, subject):
    return Path(flag_dir) / f"wechat-miss-alert-{subject}-{datetime.now(HKT):%Y%m%d}.done"


def _first_miss_today(flag_dir, subject):
    """Claim today's one WeChat-miss alert for `subject`; False once it is taken."""
    flag = _miss_flag(flag_dir, subject)
    try:
        flag.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(flag, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        return True
    except FileExistsError:
        return False
    except OSError:
        return True  # cannot dedupe: alerting twice beats never alerting


# A claim older than this is not a concurrent sender: report slots are hours
# apart and the whole postflight (send → cosend → marker → commit) runs in about
# a minute. The window only has to outlast one postflight, and it must expire so
# a crashed sender cannot mute a later slot forever.
SEND_CLAIM_STALE_MS = 30 * 60 * 1000


def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, ValueError, TypeError, OverflowError):
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def _write_claim(path, payload):
    tmp = Path(f'{path}.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(payload, ensure_ascii=False))
    os.replace(tmp, path)


def claim_send(claim_path, *, stale_after_ms=SEND_CLAIM_STALE_MS, now_ms=None):
    """Take the right to send this slot BEFORE sending. Returns (won, reason).

    WHY (2026-08-13, #508): `already_delivered` reads the send marker, but the
    marker is only written AFTER WeChat AND the Telegram cosend have returned —
    about 54s after a postflight starts. Two postflights racing inside that
    window both read "never delivered today" and both send. That is exactly what
    kcn got on the 09:30 hk-open slot: the model's exec shell hit its 60s
    overall-timeout, SIGTERM killed the shell but not the postflight child, the
    model read that as a failure and re-ran the same command, and WeChat got the
    report twice (Telegram once — the first process died between the two sends,
    which is what proves it had already reached WeChat).

    The claim closes that window because it is taken before the first send, not
    after the last one. A short file lock serializes initial creation and
    takeover. The claim itself persists across the send.

    A claim whose holder is gone is only taken over when the holder had NOT
    started sending. If it died mid-send we cannot know whether WeChat got the
    message, and a duplicate is the failure kcn actually reported — so we skip
    and let the watchdog's marker-based backstop own the slot. That keeps the
    guard from silencing a genuine miss (`feedback-detect-but-never-silence`):
    no marker gets written, so the watchdog still sees an undelivered slot.

    Never blocks delivery on its own plumbing: if the claim file cannot be
    created or read, this fails OPEN (sends anyway). A duplicate is recoverable,
    a silently unsent report is the failure this whole harness exists to stop.
    """
    path = Path(claim_path)
    now = int(datetime.now().timestamp() * 1000) if now_ms is None else now_ms
    mine = {'pid': os.getpid(), 'ts': now, 'send_started_at': None}
    from clawock.safe_io import file_lock

    try:
        with file_lock(path):
            return _claim_send_locked(path, mine, stale_after_ms)
    except OSError as e:
        return True, f'claim-unavailable-fail-open: {e}'


def _claim_send_locked(path, mine, stale_after_ms):
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        pass
    except OSError as e:
        return True, f'claim-unavailable-fail-open: {e}'
    else:
        with os.fdopen(fd, 'w') as f:
            f.write(json.dumps(mine, ensure_ascii=False))
        return True, 'claimed'

    try:
        held = json.loads(path.read_text())
    except Exception as e:
        # An unreadable claim proves nothing about a send. Fail open.
        return True, f'claim-unreadable-fail-open: {e}'

    if not isinstance(held, dict):
        _write_claim(path, mine)
        return True, 'took-over-invalid-claim'

    held_ts = held.get('ts')
    if not isinstance(held_ts, (int, float)) or mine['ts'] - held_ts >= stale_after_ms:
        _write_claim(path, mine)
        return True, 'took-over-stale-claim'
    holder = held.get('pid')
    if holder and _pid_alive(holder):
        return False, 'in-flight'
    if held.get('send_started_at'):
        return False, 'holder-died-mid-send'
    _write_claim(path, mine)
    return True, 'took-over-claim-of-holder-that-never-sent'


def release_claim(claim_path, *, marker_written):
    """Drop the claim once this slot's send has run to completion — but only if
    the marker that takes over its job actually got written.

    Without releasing at all the claim outlives the process that finished
    normally, and a LATER slot can be refused by it. Concretely: an intraday
    send that failed leaves a marker with sent_ok=false/tg_ok=false, so
    `already_delivered` correctly does not block the next slot — but a
    surviving claim carrying `send_started_at` would, and the next slot would
    go out as nothing at all.

    Releasing unconditionally is the other half of the same mistake (#1743).
    The handover is claim → marker: the claim is the lock held across the send,
    the marker is the receipt that makes the send un-repeatable afterwards. All
    three postflights wrote the marker in a `try`, warned on failure, and
    released the claim outside it — so a send that reached WeChat but could not
    write its receipt (disk full, read-only filesystem, permissions) left
    neither. openclaw's retry then found nothing to stop it and kcn got the
    report twice, which is exactly the #508 incident the claim was introduced
    to end.

    So the caller says whether the marker landed. With no marker the claim is
    kept: it still carries `send_started_at`, so a retry reads
    `holder-died-mid-send` and declines, and the watchdog's marker-based
    backstop owns the slot and says so out loud rather than silently
    re-delivering. It goes stale on its own after `SEND_CLAIM_STALE_MS`, so
    this can delay a send but never permanently block one.

    `marker_written` is a required keyword on purpose: a default would let the
    next call site inherit the bug by saying nothing.

    After a release, "a claim exists" means exactly "a sender died holding it,
    or could not file its receipt" — the only cases the claim is meant to
    arbitrate.
    """
    if not marker_written:
        print('warn: send marker missing — keeping the send claim so a retry '
              'cannot deliver this a second time; the watchdog owns this slot',
              file=sys.stderr)
        return
    try:
        Path(claim_path).unlink()
    except FileNotFoundError:
        pass
    except OSError as e:
        print(f'warn: send claim release failed: {e}', file=sys.stderr)


def mark_send_started(claim_path):
    """Record that the send is now in flight, so a claim left behind by a killed
    process is readable as "may already have reached WeChat" rather than "never
    got going". Best-effort: a claim we cannot update just looks stale later,
    which fails toward sending, never toward silence."""
    path = Path(claim_path)
    try:
        held = json.loads(path.read_text())
    except (OSError, ValueError):
        held = None
    if not isinstance(held, dict):
        held = {'pid': os.getpid(), 'ts': int(datetime.now().timestamp() * 1000)}
    held['send_started_at'] = int(datetime.now().timestamp() * 1000)
    try:
        _write_claim(path, held)
    except Exception as e:
        print(f'warn: send claim update failed: {e}', file=sys.stderr)


def send_under_claim(claim_path, send, write_receipt, *, receipt_label='marker',
                     skip_if=None):
    """The send transaction once this process holds the slot's claim. One
    implementation for brief, report and intraday.

    The order is the contract, and each step is a past incident:
    optional re-check while holding the claim (`skip_if`, #4204),
    flip the claim to mid-send BEFORE sending (#508 — a process killed during
    the send must read as "may already have reached WeChat"), send, file the
    receipt, and release the claim only if the receipt landed (#1743 — a send
    whose receipt could not be written keeps its claim, so a retry declines
    instead of delivering twice). The three postflights each carried this
    sequence; #1743 had to be fixed in all three.

    `claim_path=None` means no claim is held: a dry run, or report's one-shot
    upgrade, which is its own O_EXCL lock. Send and receipt still run. There
    is nothing to flip or release.

    `skip_if()` is called before `mark_send_started` and `send()`. Returning a
    non-None value skips the send and receipt, releases `claim_path` cleanly
    (no send was started), and returns `(skipped_value, False)`.

    `send()` performs the entry's channel sends and returns their result.
    `write_receipt(result)` writes the receipt and returns True. It returns
    False when it writes none on purpose (a dry run sent nothing, so it must
    not leave a marker claiming delivery). An exception is a failed write: it
    is warned about and the claim is kept. Returns `(result, marker_written)`.
    """
    if skip_if is not None:
        try:
            skipped = skip_if()
        except Exception:
            if claim_path is not None:
                release_claim(claim_path, marker_written=True)
            raise
        if skipped is not None:
            if claim_path is not None:
                release_claim(claim_path, marker_written=True)
            return skipped, False
    if claim_path is not None:
        mark_send_started(claim_path)
    marker_written = False
    try:
        result = send()
        try:
            marker_written = bool(write_receipt(result))
        except Exception as e:
            print(f'warn: {receipt_label} write failed: {e}', file=sys.stderr)
    finally:
        if claim_path is not None:
            release_claim(claim_path, marker_written=marker_written)
    return result, marker_written


def last_report_text(session_id, first_line):
    """The actual announced intraday report — the last assistant text block in
    the cron session transcript that contains the data block's first line. We
    mirror THIS verbatim to Telegram (not the run-record `summary`, which is
    truncated meta-prose). Returns the text, or None if not found."""
    if not session_id:
        return None
    p = SESSIONS_DIR / f'{session_id}.jsonl'
    if not p.exists():
        return None
    found = None
    try:
        for line in p.read_text().splitlines():
            # Substring prefilter before json.loads: transcripts are dominated
            # by tool-result lines this function can never match, and each
            # parsed-but-rejected line costs a full json.loads.
            if not first_line or first_line not in line:
                continue
            try:
                e = json.loads(line)
            except Exception:
                continue
            m = e.get('message', e)
            if m.get('role') != 'assistant':
                continue
            c = m.get('content')
            texts = []
            if isinstance(c, list):
                texts = [b.get('text', '') for b in c
                         if isinstance(b, dict) and b.get('type') == 'text']
            elif isinstance(c, str):
                texts = [c]
            for t in texts:
                if first_line and first_line in t:
                    # trim any leading model meta-prose ("Postflight passed…")
                    # so the mirror starts clean at the report's first line.
                    found = t[t.index(first_line):]  # keep LAST match = delivered report
    except Exception as e:
        print(f'(report extract failed: {e})', file=sys.stderr)
    return found


def same_generation_window(marker, ctx_generated_at, *, window_s, backward_s):
    """Was the delivered report built from THIS slot's data, a regeneration apart?

    The preflight `context_id` is a per-invocation hash, so an openclaw auto-retry
    (re-runs preflight, then hits postflight's idempotency lock and deliberately
    does NOT rewrite the marker) guarantees the two ids differ — the one case an
    id compare exists to survive. Comparing the source contexts' own timestamps
    separates that from the failure the id compare was added for (2026-07-24
    美股收盘报告 delivered 07/22 numbers): a retry regenerates minutes later, a
    genuinely stale body is a whole slot, or a day, behind.

    The window is asymmetric — a retry's context is always the NEWER one, so only
    a small backward tolerance is allowed for clock and write ordering. Its size
    belongs to the caller: report phases sit hours apart, Mode 7 slots 30 minutes,
    and a window at or above the cadence would call the previous slot a retry.

    Shared rather than copied on purpose. Mode 6 was fixed on 2026-08-03 and Mode
    7 kept paying for the same bug until 2026-08-10 (#458) because the rule lived
    in one file and the second mode never learned it.
    """
    marker_at = marker.get('context_generated_at')
    if not marker_at or not ctx_generated_at:
        return False
    try:
        delta = (datetime.fromisoformat(ctx_generated_at)
                 - datetime.fromisoformat(marker_at)).total_seconds()
    except (TypeError, ValueError):
        return False
    return -backward_s <= delta <= window_s


def transcript_loop_score(session_id):
    """Max repeat-count of any 50-char window across all assistant text in the
    session transcript. A clean run scores ~1-2; the mimo repeat-loop failure
    scores high (≈7+). Returns (score, blob_len); (0, 0) if no transcript."""
    if not session_id:
        return 0, 0
    p = SESSIONS_DIR / f'{session_id}.jsonl'
    if not p.exists():
        return 0, 0
    txt = []
    try:
        for line in p.read_text().splitlines():
            # Cheap prefilter: only assistant-role lines serialize the literal
            # `"assistant"`, and tool-result bulk (most of every transcript)
            # never contributes text here.
            if '"assistant"' not in line:
                continue
            try:
                e = json.loads(line)
            except Exception:
                continue
            m = e.get('message', e)
            if m.get('role') != 'assistant':
                continue
            c = m.get('content')
            if isinstance(c, list):
                txt += [b.get('text', '') for b in c
                        if isinstance(b, dict) and b.get('type') == 'text']
            elif isinstance(c, str):
                txt.append(c)
    except Exception as e:
        print(f'(transcript read failed: {e})', file=sys.stderr)
        return 0, 0
    blob = '\n'.join(txt)
    if len(blob) < 300:
        return 0, len(blob)
    windows = [blob[i:i + 50] for i in range(0, len(blob) - 50, 25)]
    top = Counter(windows).most_common(1)
    return (top[0][1] if top else 0), len(blob)


def deterministic_fallback(raw_block, tag, reason):
    """Pure formatter used by the watchdog and regression tests."""
    return (f'🧯 {tag} 确定性兜底（LLM {reason}）\n'
            '以下内容由 preflight 数据直接生成，未经过模型改写：\n\n'
            + raw_block.strip())


# Maximum age of a runner-ledger `start` without `end`/`skip` treated as in-flight.
# Covers the 29-minute run budget while ensuring a SIGKILL'd entry from earlier
# cannot hold the slot forever.
RUNNER_INFLIGHT_MAX_AGE_S = 60 * 60


def _runner_ledger_runs_today(ws, tag, job_name, today, *, now=None, include_running=False):
    """Read finished attempts and in-flight state from `logs/cron-runs/{tag}.jsonl`.

    Host-triggered `clawock report-run` jobs are disabled in OpenClaw, so
    `today_runs(job_id)` is empty. Reading the runner's own JSONL ledger lets
    the watchdog distinguish an in-flight run, a failed chain without context,
    and a silent miss without adding a second watchdog implementation.
    """
    ledger = ws / 'logs' / 'cron-runs' / f'{tag}.jsonl'
    if not ledger.exists():
        return [], False
    try:
        lines = ledger.read_text(encoding='utf-8').splitlines()
    except OSError:
        return [], False
    now_dt = (now or datetime.now(HKT)).astimezone(HKT)
    attempts = {}
    order = []
    for raw in lines:
        raw = raw.strip()
        if not raw:
            continue
        try:
            row = json.loads(raw)
            if row.get('job') != job_name:
                continue
            ts = datetime.fromisoformat(row['ts']).astimezone(HKT)
        except (ValueError, TypeError, KeyError):
            continue
        if ts.date().isoformat() != today:
            continue
        attempt_tag = row.get('tag')
        if not attempt_tag:
            continue
        if attempt_tag not in attempts:
            attempts[attempt_tag] = []
            order.append(attempt_tag)
        attempts[attempt_tag].append((ts, row))

    runs = []
    inflight = False
    for attempt_tag in order:
        events = attempts[attempt_tag]
        if events[-1][1].get('event') == 'skip':
            continue
        start_ts = next((ts for ts, e in events if e.get('event') == 'start'), events[0][0])
        end_pair = next(((ts, e) for ts, e in reversed(events) if e.get('event') == 'end'), None)
        start_ms = int(start_ts.timestamp() * 1000)
        if end_pair is None:
            age_s = (now_dt - start_ts).total_seconds()
            if 0 <= age_s <= RUNNER_INFLIGHT_MAX_AGE_S:
                inflight = True
                if include_running:
                    runs.append(dict(status='running', runAtMs=start_ms, ts=start_ms))
            else:
                runs.append({
                    'status': 'error',
                    'runAtMs': start_ms,
                    'ts': start_ms,
                    'source': 'runner-ledger',
                })
            continue
        end_ts, end_event = end_pair
        runs.append({
            'status': 'ok' if end_event.get('exit') == 0 else 'error',
            'runAtMs': start_ms,
            'ts': int(end_ts.timestamp() * 1000),
            'source': 'runner-ledger',
        })
    return runs, inflight


def _wait_runner_inflight(ws, tag, job_name, today, *, budget_s, poll_s,
                          sleep=None, log_event=log):
    """Hold the slot while a host `report-run` attempt is still executing."""
    sleep = sleep or time.sleep
    waited = 0
    runs, inflight = _runner_ledger_runs_today(ws, tag, job_name, today)
    while inflight and budget_s > 0 and waited < budget_s:
        log_event({'tag': tag, 'action': 'wait-inflight',
             'reason': 'host report-run ledger shows an active attempt',
             'waited_s': waited, 'budget_s': budget_s})
        delay = min(poll_s, budget_s - waited)
        sleep(delay)
        waited += delay
        runs, inflight = _runner_ledger_runs_today(ws, tag, job_name, today)
    if waited:
        log_event({'tag': tag,
             'action': 'proceed-after-wait' if inflight else 'attempt-finished',
             'reason': ('in-flight budget exhausted — judging on the evidence that exists'
                        if inflight else
                        'the in-flight host report-run attempt finished; judging on its ledger'),
             'waited_s': waited, 'budget_s': budget_s})
    return runs, inflight
