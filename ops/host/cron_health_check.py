#!/usr/bin/env python3
"""
cron_health_check.py — EOD 巡检：报告产出 commit + 盘中逐 slot heartbeat。

本机通过 OpenClaw CLI/SQLite 读取 live schedule；GitHub Actions 通过
`config/cron-schedules.json` 读取同一份受版本控制的 schedule contract。然后按
HKT（不是 runner 本地时区）读取 git commit log；Mode 7 则读取公开 heartbeat
ledger，核对每个已过 slot 是否完成或由 watchdog 接管。

输出：缺失/告警/正常 列表。可作为 GH Action 跑 EOD 一次，或者手动运行。

Exit codes:
  0 — 一切正常
  1 — 有 cron 应该跑但没跑（缺失）
  2 — 只是 warn (delay 等)

Usage:
  python3 ops/host/cron_health_check.py            # human report
  python3 ops/host/cron_health_check.py --json     # machine-readable
  python3 ops/host/cron_health_check.py --silent   # 仅 exit code
  python3 ops/host/cron_health_check.py --jobs-file config/cron-schedules.json
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

_CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_CHECKOUT))
sys.path.insert(0, str(_CHECKOUT / "src"))
from clawock.scheduling import parse_cron_slots  # noqa: E402
from clawock.automation import cron_heartbeat, dreaming_health  # noqa: E402
from clawock.publish import cron_schedule as _panel_schedule  # noqa: E402
from clawock.publish.outcomes import backstop_delivered  # noqa: E402
from clawock.workspace import workspace_root  # noqa: E402
from clawock.visual_width import columns  # noqa: E402
from clawock.providers import openclaw  # noqa: E402

# Code lives in the checkout; only DATA lives in the workspace. `workspace_root`
# is overridable, so resolving our own modules through WS would read them out of
# someone else's data directory — or silently pick up whatever happens to be
# there. Same expression WS is seeded from, kept separate on purpose (#269).
WS = workspace_root(_CHECKOUT)
# The checkout root, so `clawock` is importable regardless of where the WORKSPACE
# points. WS can be redirected with CLAWOCK_WORKSPACE and is a data directory;
# the package lives in the checkout. Inserting it here rather than inside the
# function is what test_harness_import_independence requires — an import that
# resolves only because some other module happened to widen sys.path first is a
# side effect, not a dependency (#265).
import cron_token_audit  # noqa: E402

HKT = ZoneInfo('Asia/Hong_Kong')
TERMINAL_HEARTBEAT_STATES = {
    'completed', 'watchdog_backstop', 'market_closed', 'no_change'
}
HEARTBEAT_GRACE_MINUTES = 25

# How far a heartbeat event may sit from an expected slot and still count as
# that slot's evidence. `cron_heartbeat.slot_for()` buckets every event onto
# the half-hour grid (:00/:30) regardless of the minute the job actually fired
# on; the contract's `expr` is the fire minute, not the bucket (#1278 moved
# these three jobs to 3,33 specifically to dodge MiniMax's on-the-hour
# congestion). An exact HH:MM join between the two therefore never matches —
# same failure `clawock.publish.cron_schedule._records_by_slot` already snaps
# around for the dashboard timetable panel. The tolerance has one owner, that
# module's SNAP_MINUTES; the matching below applies it to the health check's join.
HEARTBEAT_SNAP_MINUTES = _panel_schedule.SNAP_MINUTES

# Indexed directly (not .get) so a state added to check_dashboard_build without
# an icon fails here loudly instead of printing a blank cell. Module-level so the
# tests can index the real map rather than restate it.
DASHBOARD_STATE_ICONS = {
    'ok': '✓', 'repaired': '🔧', 'degraded': '⚠', 'stale': '⚠',
    'failed': '✗', 'absent': '·', 'yielded': '·',
    # A reading that is real but too old to describe now. '·', not '⚠': see
    # `publish_backlog` for why an unknown is not an alarm here.
    'stale-measurement': '·',
}

# Cron name → identifying commit msg patterns. Postflight appends the validation
# status to the subject (`(validation warnings)`, `(data only; prose rejected)`),
# so every slot commit tolerates a trailing parenthesised suffix.
COMMIT_PATTERNS = {
    '港股开盘报告': r'^portfolio: 港股开盘价格更新(?: \(.*\))?$',
    '港股午盘报告': r'^portfolio: 港股午盘价格更新(?: \(.*\))?$',
    '港股午后快报': r'^portfolio: 港股午后价格更新(?: \(.*\))?$',
    '港股收盘报告': r'^portfolio: 港股收盘价格更新(?: \(.*\))?$',
    '美股开盘报告': r'^portfolio: 美股开盘价格更新(?: \(.*\))?$',
    '美股收盘报告': r'^portfolio: 美股收盘价格更新(?: \(.*\))?$',
    '盘前深度简报': r'^memory: daily deep brief \d{4}-\d{2}-\d{2}(?: \(.*\))?$',
    '盘中盯盘': None,        # Mode 7 dashboard commit 不是 one-per-slot contract
    '美股盘中盯盘': None,    # same
    '美股盘中盯盘-overnight': None,
    'Memory Dreaming Promotion': None,  # 变更由 commit_dreaming 提交；无变化合法，下面核成功运行证据
}


def health_schedule_day(now, *, scheduled=False):
    """Latest Mon-Sat 17:17 HKT schedule occurrence; manual runs inspect today."""
    local = now.astimezone(HKT)
    if not scheduled:
        return local
    anchor = local.replace(hour=17, minute=17, second=0, microsecond=0)
    if anchor > local:
        anchor -= timedelta(days=1)
    while anchor.weekday() == 6:
        anchor -= timedelta(days=1)
    return anchor


def runs_finished_today(job_id, provider=None, *, day=None):
    """How many times the job finished OK today, per the run-history provider.

    Advisory for output-producing jobs. It answers a different question from counting commits — "did
    the job run" rather than "did the job produce" — and the two can legitimately
    disagree: a run that finishes clean but writes nothing is healthy here and
    missing there, and a cron status can itself be falsely red when a mid-run
    failure gets recovered (see the 2026-07-22 false-red postmortem).

    Migrating this check onto the provider is a prerequisite of moving the
    outputs off `master`, because today the commit IS the receipt (#262). But a
    straight swap would silently change what a live alerting path means, so this
    is reported beside the commit count and measured for agreement first.

    Never raises. Advisory for output-producing jobs; Dreaming uses successful
    execution as its contract because a no-change run legitimately has no commit.
    """
    if not job_id:
        return None
    try:
        if provider is None:
            from clawock.providers.runs import OpenClawRuns
            read = openclaw.read_runs(job_id)
            if read.source in {'empty', 'fossil'}:
                return None  # Unavailable/stale history cannot prove a current miss.
            provider = OpenClawRuns(reader=lambda _job: read.entries)
        today = day or datetime.now(HKT).date()
        count = 0
        for run in provider.history(job_id, limit=200):
            if run.status != 'ok' or not run.started_at:
                continue
            try:
                started = datetime.fromisoformat(run.started_at)
            except ValueError:
                continue
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            if started.astimezone(HKT).date() == today:
                count += 1
        return count
    except Exception:
        return None


_commit_log_cache = None
_COMMIT_LOG_UNREADABLE = object()


def _commit_log_entries():
    """Fetch (committer-ISO, subject) pairs once per process.

    commit_count_today runs once per enabled job (~11), and each call used to
    re-run the same `git log -n 500` subprocess and re-parse the same lines;
    the job loop now shares a single fetch. A failed fetch is cached as
    `_COMMIT_LOG_UNREADABLE`, not as an empty list: an unreadable evidence
    source is not the same fact as "this job made no commit today" (#3507).
    """
    global _commit_log_cache
    if _commit_log_cache is None:
        entries = None
        try:
            r = subprocess.run(
                ['git', '-C', str(WS), 'log', '-n', '500', '--format=%cI%x00%s'],
                capture_output=True, text=True, timeout=15,
            )
            if r.returncode == 0:
                entries = []
                for line in r.stdout.splitlines():
                    if '\x00' in line:
                        stamp, subject = line.split('\x00', 1)
                        entries.append((stamp, subject))
        except Exception:
            entries = None
        _commit_log_cache = (
            entries if entries is not None else _COMMIT_LOG_UNREADABLE)
    return _commit_log_cache


def commit_count_on(commit_pattern, day):
    """Count matching commits whose committer date falls on `day` (HKT date).

    GitHub runners use UTC. `git log --since=<today> 00:00` therefore dropped the
    04:00-HKT US-close commit (20:00 UTC on the prior date) and reported a false
    miss every day. Parse the ISO offset carried by each commit instead.
    """
    if not commit_pattern:
        return None  # Mode 7 uses heartbeats; dream has no output contract
    entries = _commit_log_entries()
    if entries is _COMMIT_LOG_UNREADABLE:
        return None  # Cannot tell "no commit" from "git log failed".
    count = 0
    for stamp, subject in entries:
        try:
            commit_day = datetime.fromisoformat(stamp).astimezone(HKT).date()
        except ValueError:
            continue
        if commit_day == day and re.search(commit_pattern, subject):
            count += 1
    return count


def commit_count_today(commit_pattern):
    return commit_count_on(commit_pattern, datetime.now(HKT).date())


def load_runtime_jobs(jobs_file=None):
    """Load cron jobs from an explicit tracked contract or the live CLI layer."""
    # The season a seasonal schedule resolves in is read off this module's
    # clock, the one `main()` judges slots by, not a second one of its own.
    now = datetime.now(timezone.utc)
    if jobs_file:
        from clawock.scheduling import effective_schedule, load_contract
        data = load_contract(jobs_file)
        jobs = []
        for job in data['jobs']:
            resolved = dict(job)
            resolved['schedule'] = effective_schedule(job, now)
            jobs.append(resolved)
        return jobs

    read = openclaw.read_jobs()
    jobs = read.entries
    if not jobs:
        raise RuntimeError('OpenClaw CLI returned no cron jobs; run `openclaw doctor --fix`')
    if read.source == 'fossil':
        # Same rule as cron_timeline / cron_runs / system_check: the pre-6.1
        # JSON is not the live schedule.
        raise RuntimeError('OpenClaw schedule unavailable (stale pre-6.1 fossil)')
    # A host-triggered job is disabled in OpenClaw on purpose; it still runs and is
    # still owed its slots, so it is judged on the contract's schedule and flag.
    # A contract that cannot be read is fatal, not "use the live flags": those
    # say disabled, and the job's slots silently left the report (#2074).
    from clawock.scheduling import effective_schedule, host_trigger, load_contract
    contract = {job['name']: job for job in load_contract()['jobs']}
    resolved = []
    for job in jobs:
        spec = contract.get(job.get('name'))
        if spec is not None and host_trigger(spec):
            job = {**job, 'enabled': spec.get('enabled', True),
                   'schedule': effective_schedule(spec, now)}
        if spec is not None:
            # OpenClaw's job view lacks the harness phase; the same tracked
            # phase drives the producer's half-day gate (#2231).
            job = {**job, 'phase': spec.get('phase')}
        resolved.append(job)
    return resolved


#: A backlog this deep means the host has been committing without publishing
#: for at least an hour at the publisher's twenty-minute cadence.
from clawock.publish.backlog import UNPUSHED_WARN_COMMITS, UNPUSHED_WARN_HOURS


#: How old a heartbeat's measurement may be and still describe *now*.
#:
#: Only the intraday postflight carries `unpushed_commits`, so the newest
#: reading on a Sunday afternoon is Friday night's — the crons that would
#: refresh it do not run on a closed market. 24h keeps a weekday reading
#: current and stops a weekend from presenting Friday as today.
BACKLOG_MEASUREMENT_MAX_AGE_H = 24


def _measured_at(event):
    """When this heartbeat was written, or None if it cannot be read.

    `updated_at` is the write time; `slot` is the scheduled boundary it belongs
    to and is the fallback, because it is the field the ledger is sorted and
    pruned by and so is always present.
    """
    for key in ('updated_at', 'slot'):
        raw = event.get(key)
        if not raw:
            continue
        try:
            stamp = datetime.fromisoformat(raw)
        except (TypeError, ValueError):
            continue
        return stamp if stamp.tzinfo else stamp.replace(tzinfo=HKT)
    return None


#: A degradation row older than this is incident history, not a current state.
#: Same window the dashboard's product summary folds by.
DEGRADATION_CURRENT_HOURS = 36


def degradation_age(row, now):
    """(is it current, ' · 最后 N 小时/天前') for one ledger degradation row.

    The ledger keeps the last 20 kinds for weeks. Printing every one as ⚠ with
    no age put 17 rows between 38 hours and 31 days old beside the one from
    this morning (#2299). A row with no readable `last_at` stays ⚠: unknown age
    is not old.
    """
    raw = row.get('last_at') or row.get('at')
    try:
        stamp = datetime.fromisoformat(str(raw).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return True, ''
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    hours = max(0.0, (now - stamp).total_seconds() / 3600.0)
    age = f' · 最后 {hours:.0f} 小时前' if hours < 48 else f' · 最后 {hours / 24:.0f} 天前'
    return hours <= DEGRADATION_CURRENT_HOURS, age


def publish_backlog(ledger, now=None):
    """The newest heartbeat's view of commits the host never published (#1241).

    This gate runs on GitHub Actions, against artifacts that were published. A
    checkout that commits and never pushes looks, from here, exactly like one
    that had nothing to say — which is how six commits sat unpushed for eight
    hours on 2026-08-31 while the `data-plane` branch published on schedule and
    every visible surface stayed green. The host measures it and carries the
    number in its heartbeat; this reads it.

    `state: absent` when no heartbeat carries the field — an older host, or one
    that could not run git. Absent is reported as absent, never as zero: the
    whole failure being guarded here is a lane that looked fine because nobody
    was looking at it.

    **`state: stale-measurement` when the reading is older than
    BACKLOG_MEASUREMENT_MAX_AGE_H.** A number with no age attached is presented
    as the current state, and this one ages the moment the intraday crons stop:
    on 2026-09-06 the line read "6 commit(s) committed here and never published
    — check what pre-push is refusing" for the whole weekend, from a Friday
    02:43 heartbeat, while the checkout had been at `origin/master..HEAD == 0`
    for over a day. There was nothing to check, and an instruction to go look at
    something that is not wrong is how a health line stops being read.

    The instruction is deliberately two-sided. It read "check what pre-push is
    refusing" until 2026-09-06, and that named the wrong half: every `push
    failed` in the openclaw session history is `safe_push.sh ... timed out after
    120 seconds`, none is a refusal. A backlog means the push did not land, and
    the caller hanging up is as much a cause as the hook saying no.

    Stale does not escalate. The host measures this live every twenty minutes in
    `system_check.check_publish_backlog`, which is the authority whenever this
    mirror can only see history — and a host silent long enough for the reading
    to age is already saying so through the missing-cron lines above.
    """
    now = now or datetime.now(timezone.utc)
    if not ledger:
        # `load_heartbeats` returns None for a missing, unparseable or
        # wrong-schema file. Reading `.get` off it killed the whole check before
        # it printed a line, on exactly the day it had the most to say (#2352).
        return {'state': 'absent', 'count': None,
                'detail': 'heartbeat ledger unreadable or absent — the publish '
                          'backlog cannot be read from it'}
    for event in reversed(ledger.get('events') or []):
        count = event.get('unpushed_commits')
        if count is None:
            continue
        measured_at = _measured_at(event)
        age_h = (None if measured_at is None
                 else (now - measured_at).total_seconds() / 3600.0)
        reading = f'{count} unpushed' if count else 'nothing unpushed'
        if age_h is not None and age_h > BACKLOG_MEASUREMENT_MAX_AGE_H:
            return {'state': 'stale-measurement', 'count': count,
                    'age_hours': round(age_h, 1),
                    'detail': f'last measured {age_h:.0f}h ago: {reading} — no '
                              f'heartbeat since, so this is history not now'}
        # Same rule as the host's own gate (system_check: 3 commits OR 2 hours).
        oldest_h = event.get('unpushed_oldest_h')
        aged = (count and isinstance(oldest_h, (int, float))
                and oldest_h >= UNPUSHED_WARN_HOURS)
        if count >= UNPUSHED_WARN_COMMITS or aged:
            how_old = f', oldest {oldest_h:.1f}h' if aged else ''
            return {'state': 'degraded', 'count': count,
                    'age_hours': None if age_h is None else round(age_h, 1),
                    'detail': f'{count} commit(s){how_old} committed here and never '
                              f'published — the push did not land: refused by '
                              f'pre-push, or cut off before it finished'}
        return {'state': 'ok', 'count': count,
                'age_hours': None if age_h is None else round(age_h, 1),
                'detail': reading}
    return {'state': 'absent', 'count': None,
            'detail': 'no heartbeat carries unpushed_commits (older host?)'}


def load_heartbeats(path=None):
    """Load the host-local ledger when present, otherwise the published public copy."""
    candidates = ([Path(path)] if path else [
        WS / 'memory' / '.tmp' / 'cron-heartbeats.json',
        WS / 'assets' / 'data' / 'cron-heartbeats.json',
    ])
    for candidate in candidates:
        try:
            data = json.loads(candidate.read_text())
            if data.get('schema_version') == 1:
                return data
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            continue
    return None


def load_workflow_outcomes(path=None):
    """Load the published per-slot product ledger (assets/data/workflow-outcomes.json),
    same host-local-then-published fallback as load_heartbeats. Written by
    `clawock.automation.workflow_outcomes` and, for staged report crons, by the
    Telegram backstop in `report_watchdog.py` (via `_watchdog_common._record_watchdog_outcome`)."""
    candidates = ([Path(path)] if path else [
        WS / 'memory' / '.tmp' / 'workflow-outcomes.json',
        WS / 'assets' / 'data' / 'workflow-outcomes.json',
    ])
    for candidate in candidates:
        try:
            data = json.loads(candidate.read_text())
            if data.get('schema_version') == 1 and isinstance(data.get('records'), list):
                return data
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            continue
    return None


def backstop_covered_slots(job_name, slots, tz_name, outcomes, today=None):
    """Which of `slots` (HH:MM local, today) the ledger confirms the watchdog delivered.

    #696: a staged report cron's Telegram backstop is DELIBERATELY commit-free
    (report_watchdog.py, 2026-07-09 kcn's call: no WeChat resend, Telegram-only
    mirror) — so counting git commits alone reads every backstop-covered slot as
    total non-delivery, the same red as a report kcn genuinely never got. This
    reads the ledger for a recovered product or a confirmed data-only fallback.

    `today` must be checked, not just HH:MM: the ledger keeps 96h of records
    (workflow_outcomes.KEEP_HOURS), so a same-time slot recovered on an earlier
    day would otherwise silently paper over a genuine miss today.

    Slot-level, not commit-level: `commit_count_today` has no way to say WHICH
    slot a commit belongs to, so this can only compare counts (below), not
    prove a specific gap slot is the one covered. That is the same precision
    the existing commit-count check already operates at.
    """
    if not outcomes:
        return set()
    tz = ZoneInfo(tz_name)
    today = today or datetime.now(tz).date()
    covered = set()
    for record in outcomes.get('records', []):
        if record.get('job') != job_name:
            continue
        if not backstop_delivered(record):
            continue
        try:
            slot_dt = datetime.fromisoformat(record['slot'])
            if slot_dt.tzinfo is None:
                slot_dt = slot_dt.replace(tzinfo=HKT)
            slot_local = slot_dt.astimezone(tz)
        except Exception:
            continue
        if slot_local.date() != today:
            continue
        hhmm = slot_local.strftime('%H:%M')
        if hhmm in slots:
            covered.add(hhmm)
    return covered


def heartbeat_coverage(job_name, slots, tz_name, now, ledger, day=None):
    """Return monitored/healthy/missing slot sets for one intraday job.

    `day` overrides the calendar day the slots belong to (#996): post-window
    jobs are verified against YESTERDAY's events, not the run's own day.
    """
    if not ledger:
        return {'monitored': slots, 'healthy': [], 'missing': slots,
                'failed': [], 'pending': []}
    try:
        started = datetime.fromisoformat(ledger['monitoring_started_at'])
        if started.tzinfo is None:
            started = started.replace(tzinfo=HKT)
    except Exception:
        started = datetime.min.replace(tzinfo=timezone.utc)
    tz = ZoneInfo(tz_name)
    local_day = day or now.astimezone(tz).date()
    grid = []
    monitored = []
    for slot in slots:
        hour, minute = map(int, slot.split(':'))
        slot_dt = datetime.combine(local_day, datetime.min.time(), tzinfo=tz).replace(
            hour=hour, minute=minute
        )
        grid.append((slot, slot_dt))
        if slot_dt.astimezone(timezone.utc) >= started.astimezone(timezone.utc):
            monitored.append(slot)
    # Snap each event to its nearest expected slot rather than an exact HH:MM
    # join — see HEARTBEAT_SNAP_MINUTES. Tolerance is capped at half the gap
    # between adjacent slots so two slots can never both claim one event.
    tolerance = timedelta(minutes=HEARTBEAT_SNAP_MINUTES)
    if len(grid) > 1:
        gaps = [later[1] - earlier[1] for earlier, later in zip(grid, grid[1:])]
        tolerance = min(tolerance, min(gaps) / 2)
    events = {}
    for event in ledger.get('events', []):
        if event.get('job') != job_name:
            continue
        try:
            event_dt = datetime.fromisoformat(event['slot'])
            if event_dt.tzinfo is None:
                event_dt = event_dt.replace(tzinfo=HKT)
            event_local = event_dt.astimezone(tz)
        except Exception:
            continue
        if event_local.date() != local_day:
            continue
        nearest = min(grid, key=lambda cell: abs(cell[1] - event_local), default=None)
        if nearest and abs(nearest[1] - event_local) <= tolerance:
            events.setdefault(nearest[0], event)
    healthy, failed, missing, pending = [], [], [], []
    for slot in monitored:
        hour, minute = map(int, slot.split(':'))
        slot_dt = datetime.combine(local_day, datetime.min.time(), tzinfo=tz).replace(
            hour=hour, minute=minute
        )
        within_grace = now.astimezone(tz) - slot_dt < timedelta(
            minutes=HEARTBEAT_GRACE_MINUTES
        )
        event = events.get(slot)
        state = cron_heartbeat.effective_state(event) if event else None
        if not event:
            (pending if within_grace else missing).append(slot)
        elif state in TERMINAL_HEARTBEAT_STATES:
            healthy.append(slot)
        elif within_grace:
            pending.append(f"{slot}:{state or '?'}")
        else:
            failed.append(f"{slot}:{state or '?'}")
    return {'monitored': monitored, 'healthy': healthy, 'missing': missing,
            'failed': failed, 'pending': pending}


# Warn when published content has been quiet across three trading-session hours.
# Successful bookkeeping-only ticks leave the public timestamp untouched.
# The host publish log records whether a tick ran.
PUBLISHER_STALE_HOURS = 3
# Resolution of the session-time count below. Five minutes against a three-hour
# threshold is noise; it keeps a three-day lookback to under a thousand probes.
_SESSION_PROBE = timedelta(minutes=5)
_SESSION_LOOKBACK = timedelta(days=4)


def _session_hours_between(start, end):
    """Hours between `start` and `end` during which HK or US was trading.

    "During a session" was the threshold's meaning all along, but the check
    measured wall-clock age: from the last HK-close publish (~16:40 HKT) to the
    US open (21:30 HKT) nothing moves, the publisher correctly pushes nothing,
    and by 21:3x the generation is ~4.9h old. The workflow is scheduled for
    17:17 HKT, when that gap is well under the threshold, but GitHub delivers it
    ~4h late — so on 2026-09-11 it landed at 21:32, two minutes before the US
    open publish, and called a healthy publisher dead.

    Returns None when the calendar is unavailable, so the caller keeps judging
    wall-clock age — the same fail-open rule as the trading-day check.
    """
    try:
        from clawock import sessions as _tc
    except Exception:
        return None
    start = max(start, end - _SESSION_LOOKBACK)
    probes = 0
    t = start + _SESSION_PROBE / 2
    while t < end:
        if _tc.in_session('hk', t) or _tc.in_session('us', t):
            probes += 1
        t += _SESSION_PROBE
    return round(probes * _SESSION_PROBE.total_seconds() / 3600, 1)


def check_scheduled_publisher(now=None, path=None):
    """How old is the last substantive dashboard generation?

    #325 moved the generated outputs off `master`, which removed the
    `dashboard: scheduled publish <ts>` commits — the de-facto liveness signal
    for the crontab entry that produces them (kcn, 2026-08-06: "以前 schedule
    publisher 是不是用来监控…现在也看不到"). Nothing replaced it: the publisher
    records its build and push result in the separate health snapshot.
    The published stamp can remain unchanged across successful no-op slots.

    So ask the published generation itself how old it is. This costs nothing:
    the workflow already materialises the data branch before running this check,
    so `assets/data/dashboard.json` here IS the last generation the site serves.
    Run on a host instead of in CI it answers the weaker local question ("when
    did this host last build"), which is why it never escalates past a warning.
    A successful tick can now retain an unchanged generation, so the stamp
    measures publication age and cannot establish publisher liveness.
    """
    path = path or (WS / 'assets' / 'data' / 'dashboard.json')
    now = now or datetime.now(timezone.utc)
    if not path.exists():
        return {'state': 'absent', 'detail': 'no published generation to read',
                'age_hours': None}
    try:
        stamp = json.loads(path.read_text()).get('generated_at')
        published = datetime.fromisoformat(str(stamp).replace('Z', '+00:00'))
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
    except Exception as e:
        return {'state': 'failed', 'detail': f'generation stamp unreadable: {e}',
                'age_hours': None}
    age_hours = round((now - published).total_seconds() / 3600, 1)
    # Only session time counts: a weekend, a holiday, lunch and the gap between
    # the HK close and the US open have nothing to publish, so silence there is
    # correct. This replaced a "非交易日不判" short-circuit keyed on today's HK
    # date, which also hid a publisher that died on Friday — Saturday 00:00-04:00
    # HKT is still Friday's US session.
    session_hours = _session_hours_between(published, now)
    judged = age_hours if session_hours is None else session_hours
    if judged > PUBLISHER_STALE_HOURS:
        within = '' if session_hours is None else f'，其中盘中 {session_hours}h'
        return {'state': 'stale',
                'detail': (f'已发布的内容已 {age_hours}h 无实质更新{within} '
                           f'(> {PUBLISHER_STALE_HOURS}h)，请核对发布日志与行情时间'),
                'age_hours': age_hours, 'session_hours': session_hours}
    detail = f'last generation {age_hours}h old'
    if session_hours is not None and session_hours < age_hours:
        detail += f' · 盘中 {session_hours}h（休市/收盘后没有要发的东西）'
    return {'state': 'ok', 'detail': detail,
            'age_hours': age_hours, 'session_hours': session_hours}


def check_dashboard_build():
    """Read logs/dashboard_build_status.json (written by _harness_common.rebuild_dashboard).

    Returns a dict with keys: state
    ('ok'|'repaired'|'degraded'|'stale'|'failed'|'absent'|'yielded'), detail, ok,
    warn_count, repair_count, age_hours. A failed build or publish means the
    public generation may be frozen while commits keep flowing — the silent-freeze
    case this guards against.
    """
    path = WS / 'logs' / 'dashboard_build_status.json'
    if not path.exists():
        return {'state': 'absent', 'detail': 'no build status file yet', 'ok': None,
                'warn_count': 0, 'repair_count': 0, 'age_hours': None}
    try:
        st = json.loads(path.read_text())
    except Exception as e:
        return {'state': 'failed', 'detail': f'status file unreadable: {e}', 'ok': False,
                'warn_count': 0, 'repair_count': 0, 'age_hours': None}
    age_hours = None
    try:
        ts = datetime.strptime(st['checked_at'], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
        age_hours = round((datetime.now(timezone.utc) - ts).total_seconds() / 3600, 1)
    except Exception:
        pass
    if st.get('lock_busy') is True:
        return {'state': 'yielded',
                'detail': 'dashboard build yielded to publisher lock holder',
                'ok': True, 'warn_count': st.get('warn_count', 0),
                'repair_count': st.get('repair_count', 0), 'age_hours': age_hours}
    if not st.get('ok'):
        build_ok = st.get('build_ok')
        publish_ok = st.get('publish_ok')
        if build_ok is True and publish_ok is False:
            failure = 'data-plane publish FAILED — public generation may be stale'
        elif build_ok is False:
            failure = 'dashboard build FAILED — no generation was produced'
        else:
            # Rolling-upgrade compatibility for the old one-bit status file.
            failure = 'dashboard build/publish FAILED — public generation may be stale'
        return {'state': 'failed', 'detail': f"{failure}. tail: {st.get('tail','')[-500:]}",
                'ok': False, 'warn_count': st.get('warn_count', 0),
                'repair_count': st.get('repair_count', 0), 'age_hours': age_hours,
                'build_ok': build_ok, 'publish_ok': publish_ok}
    if st.get('warn_count'):
        return {'state': 'degraded', 'detail': f"{st['warn_count']} degraded section(s) on last build",
                'ok': True, 'warn_count': st['warn_count'],
                'repair_count': st.get('repair_count', 0), 'age_hours': age_hours}
    # Repairs are reported, never escalated: the sidecar parsed after repair, so
    # every card rendered. This state exists so a producer that ships invalid
    # JSON daily is visible in the review instead of being quietly patched.
    if st.get('repair_count'):
        return {'state': 'repaired',
                'detail': f"{st['repair_count']} sidecar(s) JSON-repaired on last build",
                'ok': True, 'warn_count': 0, 'repair_count': st['repair_count'],
                'age_hours': age_hours}
    # Build OK; flag only if very stale (weekend gaps are normal, so 24h threshold)
    if age_hours is not None and age_hours > 24:
        return {'state': 'stale', 'detail': f'last successful build {age_hours}h ago',
                'ok': True, 'warn_count': 0, 'repair_count': 0, 'age_hours': age_hours}
    return {'state': 'ok', 'detail': f'last build ok ({age_hours}h ago)' if age_hours is not None else 'last build ok',
            'ok': True, 'warn_count': 0, 'repair_count': 0, 'age_hours': age_hours}


def _market_closed_on(market, day=None, *, session="full"):
    """True if `market` ('hk'/'us') is closed on `day` (default: today, its own TZ).

    Used to suppress false 'missing commit' reds: a market-report cron on that market's
    holiday is correctly skipped by preflight's holiday gate (memory: openclaw-market-holiday-gate),
    so it produces no commit by design. Fail-open (False) if the calendar is unavailable."""
    try:
        from clawock import sessions as _tc
        return not _tc.is_trading_day(market, day, session=session)
    except Exception:
        return False


def _market_closed_today(market, *, session="full"):
    return _market_closed_on(market, session=session)


# Jobs whose slots exist only because the US session crosses HKT midnight: their
# Tue–Sat slots monitor the PREVIOUS day's US session (#454's rule — a fill typed
# Saturday 01:08 HKT traded Friday). Judging them on the slot's own calendar date
# got both directions wrong at once: every Saturday read as "US closed" (always
# true) so the Friday-session slots were recorded in the ledgers and verified by
# no one, while a US holiday's own skip surfaced as a missing report on the NEXT
# trading morning, whose calendar says open. The holiday gate must ask about the
# session day, not the wall-clock day (#955).
SESSION_DAY_OFFSET_JOBS = frozenset({'美股收盘报告', '美股盘中盯盘-overnight'})

# Jobs whose slots fire AFTER every health window of their own calendar day
# (this check runs 17:17 HKT; the worst observed schedule drift lands ~20:35):
# 美股开盘报告 21:30/22:30 and the 美股盘中盯盘 evening half-hour slots. A same-day
# expectation can never see them — parse_cron_slots only expands the target
# date and the filter keeps only slots already past, so both jobs sat in
# permanent 'idle' while their commits/heartbeats went unverified by anyone,
# the weekday-wide version of #955's Saturday hole (#996). The NEXT day's run
# verifies YESTERDAY's slots instead; unlike SESSION_DAY_OFFSET_JOBS these do
# not cross HKT midnight, so the session day IS the slot's own date.
POST_WINDOW_JOBS = frozenset({'美股开盘报告', '美股盘中盯盘'})


def sqlite_maintenance_evidence(day, directory=None):
    """Judge the detached maintenance result, never just its launcher exit code.

    Actions has no host reports: say unmeasured explicitly there. On the host,
    a missing, malformed or failed report cannot prove successful maintenance.
    """
    directory = Path(directory) if directory is not None else Path.home() / 'logs/sqlite-maintenance'
    if not directory.is_dir():
        return ('unmeasured' if os.environ.get('GITHUB_ACTIONS') == 'true' else 'evidence-unavailable',
                'SQLite maintenance reports unavailable on this path')
    reports = []
    for path in directory.glob('*.json'):
        try:
            report = json.loads(path.read_text())
            if not isinstance(report, dict):
                continue
            started = datetime.fromisoformat(report['started_at'].replace('Z', '+00:00'))
            if started.tzinfo is None:
                continue
            if started.astimezone(HKT).date() == day:
                reports.append((started, report))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if not reports:
        return 'missing', 'no readable SQLite maintenance report for scheduled day'
    report = max(reports, key=lambda row: row[0])[1]
    databases = report.get('databases') or []
    if (report.get('result') == 'ok' and not report.get('error') and report.get('finished_at')
            and isinstance(databases, list) and databases
            and all(isinstance(db, dict) for db in databases)
            and any(db.get('quick_check') == 'ok' for db in databases)
            and all(db.get('quick_check') == 'ok' or db.get('skipped') for db in databases)):
        return 'ok-run', 'SQLite maintenance finished; database quick_check passed'
    return 'failed', 'SQLite maintenance report did not confirm successful completion'


def _judge_commit_evidence(name, tz, verify_date, expected_past, commit_n, revision_n, outcomes_ledger):
    expected = len(expected_past)
    if commit_n is None:
        return 'evidence-unavailable', 'git log unreadable — commit evidence unavailable'
    if commit_n < expected:
        # A Telegram backstop can cover a missing slot without creating a commit (#696).
        gap = expected - commit_n
        covered = len(backstop_covered_slots(
            name, expected_past, tz, outcomes_ledger, today=verify_date))
        if covered >= gap:
            return 'backstop', (
                f'expected {expected} commits, got {commit_n} — '
                f'{covered} slot(s) confirmed via Telegram backstop '
                f'instead (watchdog recovered, no commit by design)')
        detail = f'expected {expected} commits, got {commit_n}'
        if covered:
            detail += f'; {covered} of the gap covered by backstop, {gap - covered} still unaccounted'
        return 'missing', detail
    if commit_n > expected:
        # More than one commit per slot means postflight committed twice (#2635).
        return 'over', (
            f'{commit_n} commits for {expected} slot(s) — '
            f'the postflight committed more than once')
    detail = f'{commit_n}/{expected} commits OK'
    if revision_n:
        detail += f'; {revision_n} post-delivery revision commit(s)'
    return 'ok', detail


def _judge_published_evidence(name, tz, day, slots, outcomes):
    if outcomes is None:
        return 'evidence-unavailable', 'published workflow outcomes unavailable'
    records = _panel_schedule._records_by_slot(
        outcomes['records'], name, day, ZoneInfo(tz), slots)
    published = set()
    for slot, record in records.items():
        stages = record.get('stages') or {}
        postflight = stages.get('postflight') or {}
        if (postflight.get('status') in {'success', 'warning'}
                and not postflight.get('dry_run')
                and postflight.get('data_plane_status') in {'published', 'current', 'deferred'}):
            published.add(slot)
    recovered = backstop_covered_slots(name, slots, tz, outcomes, today=day) - published
    missing = set(slots) - published - recovered
    detail = f'{len(published)}/{len(slots)} slots have a data-plane receipt'
    if recovered:
        detail += f', {len(recovered)} recovered by backstop'
    if missing:
        return 'missing', detail + ', missing ' + ', '.join(sorted(missing))
    return ('backstop' if recovered else 'ok'), detail


def _brief_execution_error_with_receipt(tz, day, slots, outcomes):
    """Find a scheduled brief whose execution errored after product delivery."""
    records = (outcomes or {}).get('records', [])
    matched = _panel_schedule._records_by_slot(
        records, '盘前深度简报', day, ZoneInfo(tz), slots)
    for record in matched.values():
        stages = record.get('stages') or {}
        delivery = stages.get('primary_delivery') or {}
        postflight = stages.get('postflight') or {}
        if ((record.get('raw_execution') or {}).get('status') == 'error'
                and delivery.get('status') == 'success'
                and postflight.get('commit_ok') is True
                and postflight.get('data_plane_status') == 'published'):
            return True
    return False


def _judge_heartbeat(coverage, expected):
    if not coverage['monitored']:
        return 'monitoring-grace', f'{expected} slot(s) before heartbeat monitoring start'
    ratio = f"{len(coverage['healthy'])}/{len(coverage['monitored'])}"
    if coverage['missing'] or coverage['failed']:
        bits = [key + '=' + ','.join(coverage[key])
                for key in ('missing', 'failed') if coverage[key]]
        return 'missing', f"heartbeat {ratio}; " + '; '.join(bits)
    if coverage['pending']:
        return 'running', 'heartbeat pending within grace: ' + ','.join(coverage['pending'])
    return 'ok-heartbeat', f'heartbeat {ratio} slots OK'


def _judge_dreaming(runs_n, job_id, expected):
    if runs_n is None and not job_id:
        # A tracked --jobs-file job has no runtime id or run store (#2564).
        return ('unmeasured', 'no run history on this path '
                '(contract job without a runtime id); Dreaming is not judged here')
    if runs_n is None:
        return 'execution-unknown', 'Dreaming run history unreadable on this host; no-change is allowed'
    if runs_n < expected:
        return 'missing', f'Dreaming successful runs {runs_n}/{expected}'
    return 'ok-run', f'Dreaming successful runs {runs_n}; no-change is allowed'


def _judge_job(job, now, scheduled_day, heartbeat_ledger, outcomes_ledger, *, published_receipts=False):
    name = job.get('name', job.get('id','?'))
    sched = job.get('schedule', {})
    expr = sched.get('expr','')
    tz = sched.get('tz') or 'Asia/Shanghai'
    # Post-window jobs (#996) are judged on YESTERDAY's schedule and
    # yesterday's evidence; every other job keeps today.
    post_window = name in POST_WINDOW_JOBS
    expected_day = scheduled_day - timedelta(days=1) if post_window else scheduled_day
    expected = parse_cron_slots(expr, tz, expected_day)
    # Only check slots already past
    try:
        now_local = now.astimezone(ZoneInfo(tz)).strftime('%H:%M')
    except Exception:
        now_local = now.strftime('%H:%M')
    if post_window or expected_day.astimezone(HKT).date() < now.astimezone(HKT).date():
        # Yesterday's slots are past by construction; the HH:MM filter
        # would wrongly drop the ones firing after 17:17.
        expected_past = list(expected)
    else:
        expected_past = [s for s in expected if s <= now_local]
    commit_pat = COMMIT_PATTERNS.get(name)
    verify_date = expected_day.astimezone(HKT).date()
    commit_n = None if published_receipts else commit_count_on(commit_pat, verify_date)
    revision_n = (commit_count_on(
        r'^memory: revise daily deep brief \d{4}-\d{2}-\d{2}(?: \(.*\))?$',
        verify_date) if name == '盘前深度简报' and not published_receipts else 0)
    # Secondary execution evidence (#262); authoritative only for no-change Dreaming.
    runs_n = runs_finished_today(job.get('id'), day=verify_date)

    # Holiday gate: don't expect a commit from a 港股*/美股* report on that market's
    # holiday — preflight skips the run by design (the 6-19 端午+Juneteenth double
    # close was a false red). 港股→hk, 美股→us; other jobs (brief/dream) unaffected.
    mkt = 'hk' if name.startswith('港股') else ('us' if name.startswith('美股') else None)
    # Same day for both halves: the brief's own HKT day (#2317). Asked with
    # each market's own "today", the US half answered for the previous
    # calendar day at brief time.
    both_closed = name == '盘前深度简报' and all(
        _market_closed_on(m, verify_date) for m in ('hk', 'us')
    )
    market_closed = False
    if mkt:
        session_day = None
        if name in SESSION_DAY_OFFSET_JOBS:
            try:
                session_day = (
                    expected_day.astimezone(ZoneInfo(tz)).date() - timedelta(days=1))
            except Exception:
                session_day = None  # fail open into the same-day gate below
        else:
            # No midnight crossing here: the slots' own date IS the session
            # day being verified (#996).
            session_day = verify_date
        from clawock.sessions import phase_session
        session = phase_session(mkt, job.get('phase'))
        market_closed = (
            _market_closed_on(mkt, session_day, session=session)
            if session_day is not None else _market_closed_today(mkt, session=session))
    if expected_past and (market_closed or both_closed):
        label = f'{mkt.upper()} 休市' if mkt else 'HK + US 均休市'
        return {
            'name': name, 'schedule': expr, 'tz': tz,
            'expected_today': 0, 'commits_today': commit_n,
            'status': 'holiday', 'detail': f'{label} · 跳过(无需 commit)',
        }, False, False

    match name:
        case _ if not expected_past:
            status, detail = 'idle', f'next: {expected[0] if expected else "n/a"}'
        case _ if commit_pat and published_receipts:
            status, detail = _judge_published_evidence(
                name, tz, verify_date, expected_past, outcomes_ledger)
        case _ if commit_pat:
            status, detail = _judge_commit_evidence(
                name, tz, verify_date, expected_past, commit_n, revision_n, outcomes_ledger)
        case '盘中盯盘' | '美股盘中盯盘' | '美股盘中盯盘-overnight':
            coverage = heartbeat_coverage(name, expected_past, tz, now,
                                          heartbeat_ledger, day=verify_date)
            status, detail = _judge_heartbeat(coverage, len(expected_past))
        case 'SQLite 维护':
            status, detail = sqlite_maintenance_evidence(verify_date)
        case 'Memory Dreaming Promotion':
            status, detail = _judge_dreaming(runs_n, job.get('id'), len(expected_past))
        case _:
            status = 'untracked'
            detail = f'{len(expected_past)} slots expected; no health evidence handler registered'

    if (name == '盘前深度简报' and status == 'ok'
            and _brief_execution_error_with_receipt(tz, verify_date, expected_past, outcomes_ledger)):
        detail += ' · cron 执行 error，简报已送达并发布'
    has_missing = status in {'missing', 'failed'}
    has_warn = status in {'evidence-unavailable', 'backstop', 'over', 'execution-unknown', 'untracked'}
    return {
        'name': name,
        'schedule': expr,
        'tz': tz,
        'expected_today': len(expected_past),
        'commits_today': commit_n,
        # `runs_today` is advisory for jobs with an output contract:
        # it is here to be compared with `commits_today` over time, not to
        # decide anything. `None` = the provider had nothing to say.
        'runs_today': runs_n,
        'runs_agree': (None if runs_n is None or commit_n is None
                       else runs_n == commit_n),
        'status': status,
        'detail': detail,
    }, has_missing, has_warn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--silent', action='store_true')
    ap.add_argument('--jobs-file', help='tracked cron contract (used by CI)')
    ap.add_argument('--heartbeats-file', help='published heartbeat ledger (used by CI)')
    ap.add_argument('--outcomes-file', help='published workflow-outcomes ledger (used by CI)')
    ap.add_argument('--published-receipts', action=argparse.BooleanOptionalAction,
                    default=WS != _CHECKOUT or os.environ.get('CLAWOCK_DATA_PLANE_ONLY') == '1',
                    help='judge report production by per-slot data-plane receipts')
    ap.add_argument('--dreaming-review-file', type=Path, help='counts-only review evidence (CI)')
    args = ap.parse_args()

    try:
        jobs = load_runtime_jobs(args.jobs_file)
    except Exception as e:
        if not args.silent:
            print(f'FATAL: cron schedules unavailable: {e}', file=sys.stderr)
        sys.exit(1)

    now = datetime.now(timezone.utc)
    scheduled_day = health_schedule_day(now, scheduled=os.environ.get('GITHUB_EVENT_NAME') == 'schedule')
    heartbeat_ledger = load_heartbeats(args.heartbeats_file)
    outcomes_ledger = load_workflow_outcomes(args.outcomes_file)

    report = []
    has_missing = False
    has_warn = False

    for job in jobs:
        if not job.get('enabled', True):
            continue
        row, missing, warn = _judge_job(
            job, now, scheduled_day, heartbeat_ledger, outcomes_ledger,
            published_receipts=args.published_receipts)
        report.append(row)
        has_missing |= missing
        has_warn |= warn

    dreaming = None
    if args.dreaming_review_file or (not args.jobs_file and (_CHECKOUT / 'memory/.dreams/store-projection').is_file()):
        path = args.dreaming_review_file or (_CHECKOUT / dreaming_health.RECEIPT)
        try:
            history = dreaming_health.validate(json.loads(path.read_text())) if path.exists() else {}
            dreaming = dreaming_health.judge(history, day=scheduled_day.astimezone(HKT).date(),
                                             now=now.astimezone(HKT))
        except (OSError, ValueError, TypeError):
            dreaming = {"state": "failed", "detail": "03:20 review evidence unreadable"}
        has_missing |= dreaming["state"] == "failed"
        has_warn |= dreaming["state"] == "degraded"

    dash = check_dashboard_build()
    if dash['state'] == 'failed':
        has_missing = True   # critical: frozen dashboard rides exit 1
    elif dash['state'] in ('degraded', 'stale'):
        has_warn = True

    publisher = check_scheduled_publisher(now=now)
    # 'absent' is reported but never escalated, matching check_dashboard_build:
    # it means "no generation was fetched to judge", which is not the same claim
    # as "the publisher is dead". In the workflow the fetch step fails loudly on
    # its own, so absent cannot hide a real stall there.
    if publisher['state'] in ('stale', 'failed'):
        has_warn = True

    # A backlog is a warn, never a miss: the commits exist and nothing was lost,
    # what failed is that they never left the machine. Escalating it to exit 1
    # would redden a day whose reports all went out (#1241).
    backlog = publish_backlog(heartbeat_ledger, now=now)
    if backlog['state'] == 'degraded':
        has_warn = True

    # Token regressions surface in the daily review, never as a per-cron alert
    # (feedback_no_individual_cron_alerts) and never as a reason to exit non-zero:
    # a job burning 3x its usual tokens is something to look at, not a failure.
    # A tracked --jobs-file run is CI, where there is no live run store to read.
    token_reports = [] if args.jobs_file else cron_token_audit.audit()
    token_regressions = cron_token_audit.regressions(token_reports)

    summary = {
        'generated_at': now.isoformat(),
        'now_hkt': now.astimezone(HKT).strftime('%Y-%m-%d %H:%M HKT'),
        'jobs': report,
        'dreaming_review': dreaming,
        'dashboard_build': dash,
        'scheduled_publisher': publisher,
        'publish_backlog': backlog,
        'degradations': (outcomes_ledger or {}).get('degradations') or [],
        'degradations_in_window': sum(
            1 for row in (outcomes_ledger or {}).get('degradations') or []
            if degradation_age(row, now)[0]),
        'token_usage': token_reports,
        'has_missing': has_missing,
        'has_warn': has_warn,
    }

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    elif not args.silent:
        print(f"═══ cron health @ {summary['now_hkt']} ═══")
        health = []
        for r in report:
            icon = {'ok':'✓','idle':'·','missing':'✗','ok-no-track':'~',
                    'ok-heartbeat':'✓','monitoring-grace':'·','running':'…',
                    'holiday':'🏖','backstop':'⚠','over':'⚠',
                    'evidence-unavailable':'?', 'untracked':'⚠'}.get(r['status'], '·')
            health.append((icon, r["name"], r["detail"]))
        if dreaming:
            icon = "·" if dreaming["state"] == "idle" else DASHBOARD_STATE_ICONS[dreaming["state"]]
            health.append((icon, "dreaming review", dreaming["detail"]))
        for name, item in (("dashboard build", dash), ("scheduled publisher", publisher),
                           ("publish backlog", backlog)):
            health.append((DASHBOARD_STATE_ICONS[item["state"]], name, item["detail"]))
        for row in summary['degradations']:
            current, age = degradation_age(row, now)
            health.append(('⚠' if current else '·', 'ledger degradation',
                           f"{row.get('kind')}{' / ' + str(row['group']) if row.get('group') else ''}: "
                           f"累计 {row.get('count')} 次{age}"))
        if has_missing:
            print('🔴 缺漏 — 检查 ✗ 行')
        elif has_warn:
            print('🟡 warn — 检查 ⚠ 行')
        priority = {'✗': 0, '⚠': 1, '?': 2}
        health.sort(key=lambda row: priority.get(row[0], 3))
        for line in columns(health, (1, 25, 0)):
            print("  " + line)
        usage = cron_token_audit.format_lines(token_regressions)
        if usage:
            print('\nToken usage')
            for line in usage:
                print(f"  {line}")

    if has_missing:
        sys.exit(1)
    if has_warn:
        sys.exit(2)
    sys.exit(0)


if __name__ == '__main__':
    main()
