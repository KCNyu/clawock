#!/usr/bin/env python3
"""
brief_watchdog.py — LLM-free BACKSTOP for the 08:03 盘前深度简报 cron.

ARCHITECTURE (2026-06-08): delivery is decoupled. The cron runs delivery=none;
brief_postflight does the SOLE WeChat send in a short-lived `openclaw message send`
that grabs a FRESH token (the announce-at-end-of-long-turn used a token captured at
turn start → expired mid-turn → silent drop; brief turns are ALWAYS >160s — see
memory: openclaw-wechat-longturn-token-expiry). Postflight records the REAL send
result to memory/.tmp/brief-sent-{date}.json.

This watchdog is now a pure Telegram BACKSTOP (mirrors intraday/report_watchdog):
it reads that marker and mirrors the card to Telegram ONLY when the postflight
cosend is not confirmed for today (marker missing, tg_ok false, or stale) — so it
never doubles a card Telegram already has.

NO WECHAT RESEND (2026-07-09, kcn's call): the watchdog used to re-send the card on
WeChat via a fresh token. That DUPLICATED the card on WeChat whenever the marker
merely looked stale but WeChat had actually landed — and you can't tell a landed
WeChat send from a silently-dropped one (#81096/#81316 wontfix). Since brief_postflight
now ALWAYS co-sends the card to Telegram (cold-proof), the WeChat retry bought
nothing but duplicates, so it's gone. Telegram is the mirror backstop; WeChat is re-sent once, only when the receipt
records that its send failed (`wechat_backstop`, 2026-09-17).

ONE EXCEPTION — A CONFIRMED WECHAT FAILURE (2026-09-17): the 08:03 brief that day
recorded `sent_ok=false` (`ret=-2 prepare failed`) with `tg_ok=true`, and this
watchdog saw only the Telegram half — "no backstop", no retry, no alert. A marker
that says WeChat *failed* is not the ambiguous stale marker the rule above is
about, so it gets one WeChat retry, and a Telegram alert if that fails too
(`_watchdog_common.wechat_backstop`). The Telegram backstop below is unchanged.

Card content comes from brief_card.build_brief_card (LLM card file → plan.json
fallback), the same builder postflight uses. Dedupe flag prevents double-sends.

THREE MODES. The delivery backstop above answers "card exists but did it
land?", and it runs at 08:46 — INSIDE the brief's observed landing window (08:13 on
07-14 … 08:49 on 07-15). At 08:46 a missing brief is indistinguishable from a slow
one, so that mode cannot judge a total miss and must stay quiet about it.

  (default)        08:46 — delivery backstop: mirror the card to Telegram if unconfirmed.
                   With no brief on disk it also asks the scheduler whether the 08:03
                   run is still going: if that run already ended in error it re-runs the
                   on-host job once (#493), because the runtime's own transient retry —
                   the thing that rescues every other job from the provider's first-call
                   timeouts — is budgeted by a `consecutiveErrors` counter this job can
                   no longer reset. A run still in flight is still left alone.
  --check-missing  09:05 — miss detector: the landing window has closed, so no brief now
                   means no brief today. Alerts AND fires the off-host GHA fallback.
                   A brief that landed but has no delivery receipt is mirrored to
                   Telegram like the 08:46 pass does (#1899).

Why --check-missing had to be added: on 2026-07-16 the 08:00 cron was killed by a hard
reboot at 09:11 (the box thrashes itself to death under this cron) and NOTHING said so
— this watchdog logged `skip` at 08:30 and returned 0, and the GHA fallback skipped on
its lateness gate. kcn found out by asking. A brief that was never written was the one
failure mode with no owner: too early for the 08:46 pass to call, too late for GHA's.

  --check-recovery 09:50 — observe the local re-run selected at 09:05; only a
                   ended or expired run can hand off to the off-host fallback.

Usage: brief_watchdog.py [--check-missing | --check-recovery] [--dry-run]
"""
import argparse
from contextlib import nullcontext
import json
import subprocess
import sys
from datetime import datetime
from functools import partial

from clawock import prose_claims
from clawock.automation import delivery_receipts
from clawock import sessions as trading_calendar
from clawock.providers import openclaw
from clawock.publish import GitBranchStore, brief_archive
from clawock.safe_io import file_lock, safe_write_text
from clawock.scheduling import BRIEF_SLOT_HKT

from .brief_card import build_brief_card
from . import brief_versions, risk_notices
from ._harness_common import dashboard_ready_for_backstop
from ._watchdog_common import (
    WS, HKT, log, send_telegram as _send_telegram, telegram_target,
    send_postflight_wechat, resolve_wechat_target, wechat_backstop,
    dispatch_brief_fallback, await_brief_fallback_outcome,
    BRIEF_FALLBACK_POLL_INTERVAL_S,
    BriefCronRead, brief_cron_job_state, cron_run_ended_in_failure, _runner_ledger_runs_today,
    cron_evidence_unreadable, note_missing_job,
    rerun_cron_job, cron_retry_budget,
    CRON_MAX_ALLOWED_ATTEMPTS,
    wechat_gap_reason, brief_delivered_channels, brief_delivery_lock, brief_telegram_flag,
)

send_wechat = partial(send_postflight_wechat, report_gateway=True)
send_telegram = partial(_send_telegram, report_gateway=True)

MISSING_STATE_VERSION = 1
NOTIFICATION_ATTEMPTS_PER_RUN = 2
RUN_TIMEOUT_GRACE_SECONDS = 300
MAX_ONHOST_RERUNS = 2  # 08:46 first re-run; 09:05 second chance before off-host fallback (#550)


def postflight_validation_banner(today):
    """Label a mirror when today's postflight explicitly rejected the brief."""
    path = WS / 'logs' / 'brief_postflight_status.json'
    try:
        gate = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return ''
    if gate.get('today') != today or gate.get('status') != 'fail':
        return ''
    return '🔴 Validation FAILED — postflight 拒绝发布这份简报\n\n'


def _required_brief_artifacts(today):
    """Workspace-relative brief and plan names shared by the recovery checks."""
    return f'memory/{today}-pre-open.md', f'memory/{today}-plan.json'


def inspect_brief_artifacts(today):
    """Return concrete artifact failures; an empty list means usable.

    Current plans are v2 and store action records under ``decisions``.  The
    legacy ``actions`` spelling is accepted here only so the miss detector can
    describe old artifacts accurately; postflight remains the schema authority.
    """
    brief_path, plan_path = (WS / name for name in _required_brief_artifacts(today))
    issues = []
    try:
        if not brief_path.read_text(encoding='utf-8').strip():
            issues.append('brief_invalid')
    except FileNotFoundError:
        issues.append('brief_missing')
    except (OSError, UnicodeError):
        issues.append('brief_invalid')
    if not plan_path.is_file():
        issues.append('plan_missing')
        return issues
    context_path = WS / 'memory' / '.tmp' / f'brief-context-{today}.json'
    if prose_claims.enabled(delivery_receipts.read_receipt(context_path)):
        if not brief_versions.artifacts_verified(WS, today):
            issues.append('brief_artifacts_unverified')
        return issues
    try:
        valid = brief_archive.valid_plan(plan_path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError):
        valid = False
    if not valid:
        issues.append('plan_invalid')
    return issues


def rerun_flag_path(today):
    return WS / 'memory' / '.tmp' / f'watchdog-brief-rerun-{today}.done'


def _rerun_count(today):
    """How many on-host re-runs fired today (flag file now holds a counter)."""
    try:
        count = int(rerun_flag_path(today).read_text())
        if count < 0:
            raise ValueError('negative rerun count')
        return count
    except FileNotFoundError:
        return 0
    except (OSError, ValueError) as exc:
        print(f'brief watchdog: rerun counter unavailable ({type(exc).__name__})',
              file=sys.stderr)
        return MAX_ONHOST_RERUNS


def _mark_rerun(today):
    # Atomic: a watchdog killed mid-write must not leave an empty counter that
    # reads back as "no re-run yet today" (#1633).
    safe_write_text(str(rerun_flag_path(today)), str(_rerun_count(today) + 1))


def _rerun_once(today, dry_run, attempt, job=None, *, evidence=None):
    """Queue one on-host re-run, deduped to MAX_ONHOST_RERUNS per day (#550).

    The 08:46 pass fires attempt 1; if its re-run itself failed (2026-08-12),
    the 09:05 miss detector fires attempt 2 before dispatching the off-host
    fallback — a local re-run is cheaper than a vendor fallback and lands well
    before the 10:00 HKT cutoff. Returns True when a re-run was queued.
    """
    if _rerun_count(today) >= MAX_ONHOST_RERUNS:
        return False
    if not isinstance(job, dict) or not job.get('id'):
        # The 09:05 alert can still run when the scheduler is unreadable.
        # No second lookup through the CLI here: the caller already read the
        # local state DB, and a gateway round trip is exactly what this path
        # must not wait on (#1641).
        return False
    queued_after = int(datetime.now(HKT).timestamp() * 1000)
    if not dry_run:
        previous = load_missing_state(today)
        if previous.get('state_error'):
            return None
        write_missing_state(today, {**previous, 'rerun_inflight': True,
                                    'local_rerun_after_ms': queued_after})
    if job.get('runner_argv'):
        ok, out = _start_host_attempt(job['runner_argv'], dry_run)
    else:
        ok, out = rerun_cron_job(job.get('id'), dry_run)
    if not dry_run:
        if ok is False:
            write_missing_state(today, previous)
        else:
            _mark_rerun(today)
    budget = cron_retry_budget(job)
    # The re-run fires on the run being over, not on the budget — but what the
    # log may *claim* about the budget is only what was read. The old wording
    # asserted "the runtime will not retry it" unconditionally, which was the
    # 08-13 case and not the general one: a job whose budget is intact will be
    # retried by the scheduler, and one whose state is unreadable is not
    # evidence of either (#506).
    verdict = ('exhausted — this re-run is one more single attempt'
               if budget.exhausted else
               'intact — the scheduler may also retry on its own'
               if budget.exhausted is False else
               # Either side of the comparison can be the missing one; naming
               # only the job would send a reader to the wrong file.
               'unknown — counter or cap unreadable')
    log({'tag': 'brief', 'action': 'rerun-onhost', 'attempt': attempt,
         'dry_run': dry_run, 'queued_ok': ok,
         'job_id': job.get('id'), 'job_name': job.get('name'),
         'reason': f'the {BRIEF_SLOT_HKT} attempt ended; retry budget {verdict}',
         'run_evidence': evidence or _brief_retry_evidence(job, today)[1],
         'retry_budget': budget.describe(), 'retry_budget_exhausted': budget.exhausted,
         'out': out})
    return ok


def _host_brief_state(read):
    """Retain the scheduler identity, replace stale scheduler timestamps."""
    from clawock.scheduling import execution_for_job, load_contract

    contract = load_contract()
    profile = execution_for_job(contract, read.job)
    if not profile or profile["runner"] != "host":
        return read
    name = read.job["name"]
    today = trading_calendar.hkt_today().isoformat()
    rows, _ = _runner_ledger_runs_today(
        WS, profile["slot_id"], name, today, include_running=True)
    state = {}
    if rows:
        latest = rows[-1]
        if latest["status"] == "running":
            state["runningAtMs"] = latest["runAtMs"]
        else:
            state.update(lastRunAtMs=latest["runAtMs"], lastStatus=latest["status"])
    argv = [contract["report_execution"]["host_wrapper"], "--job", name,
            "--ledger", profile["ledger"]]
    job = dict(read.job, state=state, status="running" if "runningAtMs" in state else "idle",
               runner_argv=argv)
    return BriefCronRead(job, "runner_ledger", read.names)


def _start_host_attempt(argv, dry_run):
    """Queue the same locked runner as the morning cron, never a disabled agentTurn."""
    if dry_run:
        return True, "dry-run"
    try:
        with (WS / "logs" / "brief-recovery.log").open("ab") as stream:
            process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=stream,
                                       stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as exc:
        return False, str(exc)
    return True, f"host runner pid={process.pid}"


def _safe_brief_cron_job_state():
    """Read authoritative local cron state without letting recovery crash."""
    try:
        read = brief_cron_job_state()
        if read.job and read.job.get("enabled") is False:
            return _host_brief_state(read)
        return read
    except Exception as exc:
        log({'tag': 'brief', 'action': 'cron-state-unreadable', 'error': str(exc)})
        return BriefCronRead(None, 'empty')


def _brief_retry_evidence(job, today):
    """Keep unknown/in-flight distinct from an ended, empty successful turn."""
    failed = cron_run_ended_in_failure(job, today)
    if failed is True:
        started_ms = (job.get('state') or {}).get('lastRunAtMs')
        if not job.get("runner_argv") and job.get('id') and isinstance(started_ms, int) and openclaw.ended_with_thinking_limit(
                job['id'], started_ms):
            return False, 'thinking-only output limit'
        return True, 'last run failed'
    if failed is None:
        return None, 'none'
    try:
        for name in _required_brief_artifacts(today):
            try:
                (WS / name).stat()
                if inspect_brief_artifacts(today):
                    return True, 'ended-with-incomplete-artifacts'
                return False, 'last run ok'
            except FileNotFoundError:
                continue
    except OSError:
        return None, 'artifacts unreadable'
    context = WS / 'memory' / '.tmp' / f'brief-context-{today}.json'
    if context.is_file():
        return True, 'ended-with-context-only'
    return True, 'ended-with-nothing'


def retrigger_or_wait(today, dry_run):
    """08:46 with no brief on disk: wait, or run the on-host job once more.

    The landing window (08:13-08:49 observed) is why this pass stays quiet about
    a missing brief — at 08:46 late and lost look the same *from the artifact*.
    They do not look the same from the scheduler, which already knows whether
    the 08:03 run is still going. #490 drew that line for the capability gate;
    the recovery path needs it too.

    Why re-run here rather than leave it to 09:05's off-host fallback: the
    runtime's own transient retry is what rescues every other job from the
    provider's first-call timeouts, and the brief cannot get it — the budget is
    `consecutiveErrors > cron.retry.maxAttempts` (5 on this host), and that
    counter only resets on a success a once-a-day job never reaches while it is
    failing (#493). A brief run takes
    up to the configured 40-minute turn ceiling; the 09:05 detector leaves a
    retry still in flight alone, and the 09:50 pass observes its result.

    Deliberately narrow: only a run that has already ended in failure or left incomplete
    artifacts *today* triggers this. A running job, a job that has not run today, and an
    unreadable schedule all keep the old silence, because none of them is
    evidence that the attempt is over.
    """
    tag = 'brief'
    job = _safe_brief_cron_job_state().job
    failed, evidence = _brief_retry_evidence(job, today)
    if evidence == 'thinking-only output limit':
        log({'tag': tag, 'action': 'skip', 'reason': evidence})
        return 0
    if not failed:
        log({'tag': tag, 'action': 'skip',
             'reason': 'no pre-open.md yet (inside 08:13-08:49 landing window; '
                       '09:05 --check-missing pass judges the miss)',
             'run_evidence': evidence})
        return 0

    flag = rerun_flag_path(today)
    state = load_missing_state(today)
    if flag.exists() or state.get('rerun_inflight') or state.get('fallback_dispatch_attempted'):
        log({'tag': tag, 'action': 'skip',
             'reason': 'recovery already selected today'})
        return 0

    _rerun_once(today, dry_run, attempt=1, job=job)
    return 0


def missing_state_path(today):
    return WS / 'memory' / '.tmp' / f'watchdog-brief-missing-{today}.json'


def load_missing_state(today):
    """Load durable 09:05 recovery state without risking a duplicate dispatch."""
    path = missing_state_path(today)
    base = {
        'schema_version': MISSING_STATE_VERSION,
        'date': today,
        'issues': [],
        'fallback_dispatch_attempted': False,
        'fallback_dispatch_succeeded': False,
        'dispatch_attempted_at': None,
        'dispatch_out': None,
        'notification_attempts': 0,
        'notification_succeeded': False,
        'notification_last_attempt_at': None,
        'notification_out': None,
    }
    if not path.exists():
        return base
    try:
        stored = json.loads(path.read_text())
        if not isinstance(stored, dict) or stored.get('schema_version') != MISSING_STATE_VERSION:
            raise ValueError('unsupported recovery-state schema')
        return {**base, **stored}
    except Exception as e:
        # The dispatch may already have happened before a torn/corrupt state was
        # observed. Fail safe against firing a second off-host workflow; the
        # notification remains retryable and reports the corrupt state.
        return {
            **base,
            'fallback_dispatch_attempted': True,
            'state_error': f'{type(e).__name__}: {e}',
        }


def write_missing_state(today, state):
    """Atomically persist recovery state before notification is attempted."""
    path = missing_state_path(today)
    safe_write_text(str(path), json.dumps(state, ensure_ascii=False, indent=2) + '\n')


def retry_budget_note():
    """Name an exhausted retry budget in the 09:05 alert, or say nothing.

    Every automatic recovery this watchdog owns is one more single attempt, and
    an exhausted budget is what makes single attempts lose: the runtime stops
    retrying at `consecutiveErrors > cron.retry.maxAttempts`, and that counter
    only clears on a success the job cannot reach while it is failing. On
    2026-08-13 that state was three days old and invisible — the alert pointed
    at `sar -q` and the provider, both of which were healthy (#506). Only a
    counter reset gets the job out, and nothing on the box does it by itself, so
    this line is addressed to the one reader who can.

    Silent unless the budget is *provably* exhausted: an unreadable job or a
    healthy budget both leave the alert exactly as it was, because a miss has
    other causes and a guess here would send kcn after the wrong one.

    Reading the budget means a `cron list` round trip through the gateway, which
    is exactly the component a bad morning may have taken down. Nothing it can
    do may cost the alert: an exception here would swallow the one notification
    that reaches a human. It also runs after the off-host dispatch, so a slow
    gateway cannot push that past brief-fallback.yml's 10:00 HKT cutoff.
    """
    try:
        job = _safe_brief_cron_job_state().job
        if not isinstance(job, dict):
            return ''
        budget = cron_retry_budget(job)
    except Exception:
        return ''
    if not budget.exhausted:
        return ''
    remedy = (
        # The scheduler increments the counter before comparing, so the next
        # failure is judged at counter + 1 and a cap equal to the stored counter
        # buys nothing. `cap_needed` is that arithmetic; naming the value keeps
        # the advice from being one short.
        f'把 openclaw.json 的 cron.retry.maxAttempts 设为 ≥ {budget.cap_needed}'
        if budget.raisable else
        f'配置上限只到 {CRON_MAX_ALLOWED_ATTEMPTS}，抬 maxAttempts 已经救不回来 —— '
        f'只能重置计数（停 gateway → state/openclaw.sqlite 的 cron_jobs '
        f'consecutive_errors 与 state_json 一起归零 → 起 gateway）'
    )
    # Only the two things this reading proves: the numbers, and that the
    # scheduler will not retry at them. Why today's run failed, and whether
    # anything else failed with it, are not visible from here.
    return (f'⛔ 这个 job 的 runtime 重试预算已耗尽：{budget.describe()}\n'
            f'    ⇒ 调度器不会再自动重试它；每次 run 只剩一次尝试。\n'
            f'    ⇒ {remedy}\n\n')


def _expired_running_marker(job, now, *, selected_after_ms=None):
    """Use a positive runtime start and its configured timeout before takeover."""
    if not job:
        return False
    started = (job.get('state') or {}).get('runningAtMs')
    budget = (job.get('payload') or {}).get('timeoutSeconds')
    if type(started) is not int or started <= 0 or type(budget) is not int or budget <= 0:
        return False
    if selected_after_ms is not None and (
            type(selected_after_ms) not in (int, float) or started < selected_after_ms):
        return False
    return now.timestamp() * 1000 >= started + (budget + RUN_TIMEOUT_GRACE_SECONDS) * 1000


def _decide_local_recovery(today, dry_run, state):
    """Decide the one recovery path for this miss and persist the decision.

    Returns ``(rerun_queued, rerun_inflight, dispatched, dispatch_out)``. The
    decision and its state write live here so the alert text and the Telegram
    retry cannot grow their own copy of the #550/#606/#508 rules (#3419).
    """
    rerun_queued = False
    rerun_inflight = bool(state.get('rerun_inflight'))
    if state.get('fallback_dispatch_attempted'):
        # A prior pass already fired (or may have fired) the fallback. Never a
        # second dispatch: the corrupt-state branch above deliberately lands
        # here too, so a torn file cannot cause a duplicate writer.
        return (rerun_queued, rerun_inflight,
                bool(state.get('fallback_dispatch_succeeded')),
                state.get('dispatch_out')
                or '(prior dispatch attempt; outcome unavailable)')

    # Give an ended run with unusable artifacts a second on-host chance (#550, #606).
    read = _safe_brief_cron_job_state()
    job = read.job
    state['cron_state_source'] = read.source
    state['cron_state_unreadable'] = read.source in {'empty', 'fossil'}
    state['cron_contract_unavailable'] = read.source == 'contract'
    state['cron_job_missing'] = not job and not (
        state['cron_state_unreadable'] or state['cron_contract_unavailable'])
    if not job:
        if state['cron_state_unreadable']:
            cron_evidence_unreadable(read.source, tag='brief', dry_run=dry_run)
            reason = 'cron state unreadable'
        elif state['cron_contract_unavailable']:
            reason = 'brief job unavailable in cron contract'
        else:
            note_missing_job(', '.join(read.names), read.source, tag='brief', dry_run=dry_run)
            reason = 'brief job not found in scheduler'
        state.update(run_evidence=reason, dispatch_out=f'{reason}; off-host fallback deferred')
        if not dry_run:
            write_missing_state(today, state)
        return False, rerun_inflight, False, state['dispatch_out']

    failed, evidence = _brief_retry_evidence(job, today)
    state['run_evidence'] = evidence
    job_state = (job or {}).get('state') or {}
    now = datetime.now(HKT)
    selected_after_ms = state.get('local_rerun_after_ms')
    stale = _expired_running_marker(job, now)
    selected_expired = selected_after_ms is not None and _expired_running_marker(
        job, now, selected_after_ms=selected_after_ms)
    prior_pending = rerun_inflight and not (
        _selected_rerun_ended(job, today, state) or selected_expired)
    if prior_pending:
        state['run_evidence'] = 'earlier local enqueue unresolved'
    else:
        state['local_rerun_after_ms'] = job_state.get('runningAtMs')
        if failed and _rerun_count(today) < MAX_ONHOST_RERUNS:
            state['local_rerun_after_ms'] = int(datetime.now(HKT).timestamp() * 1000)
            rerun_queued = _rerun_once(today, dry_run, attempt=2, job=job, evidence=evidence)
    current_run_active = isinstance(job, dict) and (
        job.get('status') == 'running' or job_state.get('runningAtMs') is not None)
    if stale and not prior_pending:
        state['run_evidence'] = 'local running marker exceeded runtime timeout and grace'
        log({'tag': 'brief', 'action': 'expired-running-marker', 'check': '09:05'})
    rerun_inflight = prior_pending or rerun_queued is None or (current_run_active and not stale)
    rerun_queued = rerun_queued is True
    if rerun_inflight:
        log({'tag': 'brief', 'action': 'skip-offhost-inflight'})
    if rerun_queued or rerun_inflight:
        # A queued or active local run may publish the same date as the fallback.
        # Keep the off-host writer out until the selected local run ends (#508).
        dispatched, out = False, 'local run queued or active; off-host fallback skipped'
    else:
        # Claim this slot before the request. A restart can look up the
        # workflow by timestamp even if the dispatch receipt was lost.
        state.update(fallback_dispatch_attempted=True,
                     fallback_dispatch_unconfirmed=True,
                     dispatch_attempted_at=datetime.now(HKT).isoformat(),
                     dispatch_out=None)
        if not dry_run:
            write_missing_state(today, state)
        dispatched, out = dispatch_brief_fallback(dry_run)
        state['fallback_dispatch_unconfirmed'] = False
    state.update({
        'rerun_inflight': rerun_inflight or rerun_queued,
        'fallback_dispatch_attempted': True,
        'fallback_dispatch_succeeded': bool(dispatched),
        'dispatch_out': out,
    })
    # A Telegram timeout must never erase the fact that the fallback was fired.
    if not dry_run:
        write_missing_state(today, state)
    return rerun_queued, rerun_inflight, bool(dispatched), out


def _brief_missing_alert_text(today, issues, state, rerun_inflight,
                              rerun_queued, dispatched):
    """The 09:05 alert body: issues, what recovery did, and how to check."""
    labels = {
        'brief_missing': f'brief 缺失：memory/{today}-pre-open.md 不存在',
        'brief_invalid': f'brief 无效：memory/{today}-pre-open.md 为空或无法读取',
        'plan_missing': f'plan 缺失：memory/{today}-plan.json 不存在',
        'plan_invalid': f'plan 无效：memory/{today}-plan.json 无法解析或没有非空动作数组',
        'brief_artifacts_unverified': '简报与计划未通过同代产物校验',
    }
    issue_text = '\n'.join(f'- {labels[x]}' for x in issues)
    if state.get('cron_state_unreadable'):
        recovery_note = (
            '⚠️ 无法读取调度状态，未启动离机兜底（防双写）。'
            '09:50 将重新检查本地任务是否已结束。\n')
    elif state.get('cron_job_missing'):
        recovery_note = '⚠️ 已读取调度器，但未找到简报任务。09:50 将重新核对，暂缓离机兜底。\n'
    elif state.get('cron_contract_unavailable'):
        recovery_note = '⚠️ 排程契约无法确定简报任务。09:50 将重新核对，暂缓离机兜底。\n'
    elif rerun_inflight:
        recovery_note = (
            '🔄 本地重跑尚未确认结束，off-host 兜底已跳过（防双写）。'
            '09:50 会自动复核结果；确认结束仍缺产物时转离机兜底\n')
    elif rerun_queued:
        recovery_note = (
            '🔄 已排队本地重跑(attempt 2)，off-host 兜底已跳过（防双写）。'
            '09:50 会自动复核结果；确认结束仍缺产物时转离机兜底\n')
    elif state.get('state_error'):
        # A corrupt state deliberately refuses a second dispatch. Calling that
        # "dispatch failed" and telling kcn to run it by hand would bypass the
        # double-writer gate (#3424).
        recovery_note = (
            f"⚠️ 恢复状态无法读取（{state['state_error']}）——不自动重派；\n"
            '请先核对 gh run list --workflow=brief-fallback.yml 与 '
            f'memory/{today}-pre-open.md 是否已生成，确认失败后再手动派发。\n')
    elif state.get('fallback_dispatch_unconfirmed'):
        recovery_note = (
            '⚠️ 离机兜底派发回执未记录，09:50 将核对运行结果。\n')
    elif dispatched:
        recovery_note = (
            '🔄 已 dispatch off-host 兜底 (brief-fallback.yml)，正在等待运行结果，稍后另发一条。\n')
    else:
        recovery_note = (
            '⚠️ 自动 dispatch 兜底失败，需要手动：gh workflow run brief-fallback.yml\n'
            '（10:00 HKT 前有效，之后 workflow 会判定过期跳过）\n')
    return (
        f'🔴 盘前深度简报产物不完整 — {today}\n\n'
        f'09:05 检查结果：\n{issue_text}\n\n'
        + (f"重跑判据：{state['run_evidence']}\n" if state.get('run_evidence') else '')
        + (f"恢复状态：无法读取（{state['state_error']}）\n"
           if state.get('state_error') else '')
        + retry_budget_note()
        + recovery_note
        + '\n查因：openclaw cron runs --id $(openclaw cron list | grep 盘前深度简报) '
          f'/ sar -q 看 {BRIEF_SLOT_HKT} 起的 blocked'
    )


def _send_brief_alert_with_retry(today, target, alert, state, dry_run):
    """Send the alert with its bounded retry, persisting each attempt."""
    tg_ok, tg_out = False, ''
    for _ in range(NOTIFICATION_ATTEMPTS_PER_RUN):
        try:
            tg_ok, tg_out = send_telegram(target, alert, dry_run)
        except Exception as e:
            tg_ok, tg_out = False, f'{type(e).__name__}: {e}'[:300]
        state['notification_attempts'] = int(state.get('notification_attempts') or 0) + 1
        state['notification_succeeded'] = bool(tg_ok)
        state['notification_last_attempt_at'] = datetime.now(HKT).isoformat()
        state['notification_out'] = tg_out
        if not dry_run:
            write_missing_state(today, state)
        if tg_ok:
            break
    return tg_ok, tg_out


def alert_brief_missing(today, dry_run, issues=None):
    """09:05 HKT: landing artifacts are incomplete ⇒ page kcn + self-heal.

    Dispatch has to happen before 10:00 HKT — brief-fallback.yml refuses to generate a
    pre-open brief after HK open. That is why this pass runs at 09:05 and not later.
    We alert even when the dispatch succeeds: the fallback is a single-turn vendor call
    that can itself fail, so kcn should know the 08:03 swarm missed regardless."""
    issues = issues if issues is not None else inspect_brief_artifacts(today)
    if not issues:
        return 0
    flag = WS / 'memory' / '.tmp' / f'watchdog-brief-missing-{today}.done'
    if flag.exists():
        log({'tag': 'brief', 'action': 'skip', 'reason': 'brief-missing already handled today'})
        return 0

    state = load_missing_state(today)
    if state.get('notification_succeeded'):
        log({'tag': 'brief', 'action': 'skip',
             'reason': 'brief-missing notification already succeeded today',
             'recovery_state': state})
        return 0

    state['issues'] = list(issues)
    rerun_queued, rerun_inflight, dispatched, out = _decide_local_recovery(
        today, dry_run, state)
    alert = _brief_missing_alert_text(
        today, issues, state, rerun_inflight, rerun_queued, dispatched)

    target = telegram_target()
    tg_ok, tg_out = _send_brief_alert_with_retry(today, target, alert, state, dry_run)
    log({'tag': 'brief', 'action': 'alert-brief-missing', 'dry_run': dry_run,
         'issues': issues,
         'rerun_queued': rerun_queued,
         'dispatched_fallback': dispatched, 'dispatch_out': out,
         'sent_ok': tg_ok, 'target': target, 'out': tg_out,
         'recovery_state': state})
    if tg_ok and not dry_run:
        safe_write_text(str(flag), datetime.now(HKT).isoformat())

    # The miss alert above is deliberately sent before the run finishes, so kcn learns
    # at 09:05 that 08:03 missed. Only now do we find out whether the recovery actually
    # worked — reporting that is the whole point (2026-08-11: dispatch accepted, run
    # failed 8min later, and the last thing kcn heard was a green check).
    outcome, outcome_detail = 'not-dispatched', ''
    if dispatched:
        outcome, outcome_detail = await_brief_fallback_outcome(
            state.get('dispatch_attempted_at') or datetime.now(HKT).isoformat(),
            dry_run, dispatch_out=state.get('dispatch_out'))
        outcome, outcome_detail = _verified_fallback_outcome(
            today, outcome, outcome_detail)
        state['fallback_outcome'] = outcome
        state['fallback_outcome_detail'] = outcome_detail
        if not dry_run:
            write_missing_state(today, state)
        follow_up = _fallback_outcome_message(today, outcome, outcome_detail)
        try:
            follow_ok, follow_out = send_telegram(target, follow_up, dry_run)
        except Exception as e:
            follow_ok, follow_out = False, f'{type(e).__name__}: {e}'[:300]
        if follow_ok and outcome == 'failure' and not dry_run:
            state['fallback_escalated_at'] = datetime.now(HKT).isoformat()
            write_missing_state(today, state)
        log({'tag': 'brief', 'action': 'fallback-outcome', 'dry_run': dry_run,
             'outcome': outcome, 'detail': outcome_detail,
             'sent_ok': follow_ok, 'target': target, 'out': follow_out})

    print(json.dumps({'tag': 'brief', 'reason': 'brief artifacts incomplete',
                      'issues': issues,
                      'dispatched_fallback': dispatched, 'alerted_telegram': tg_ok,
                      'fallback_outcome': outcome,
                      'dry_run': dry_run}, ensure_ascii=False))
    return 0


def _remote_brief_artifacts(today):
    """Verify today's brief and plan at the same pinned data-plane commit."""
    store = GitBranchStore(WS, 'data-plane')
    try:
        with store._fetched_commit(timeout=45) as generation:
            return brief_archive.inspect_slot(lambda path: store.read(generation, path), today)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return None, f'data-plane archive unreadable ({type(exc).__name__})'


def _verified_fallback_outcome(today, outcome, detail):
    """Downgrade success without a verified published brief and plan."""
    if outcome != 'success':
        return outcome, detail
    missing, note = _remote_brief_artifacts(today)
    if missing is None:
        return 'success-unverified', f'run concluded success; {note}'
    if missing:
        return 'success-incomplete', (
            'run concluded success, but data-plane reports ' + ', '.join(missing))
    return outcome, detail


def _fallback_outcome_message(today, outcome, detail):
    """Telegram follow-up naming what the off-host fallback actually did.

    Only a verified 'success' claims the brief exists. A green run whose
    already-exists branch did nothing is `success-incomplete`: the run
    concluded success, but the archive has no verified brief (#3452).
    """
    if outcome == 'success':
        return (f'✅ off-host 兜底已完成 — {today}\n\n'
                f'{detail}\n\n'
                f'已在 data-plane 核实简报与计划；渠道送达须以各自回执确认。')
    if outcome == 'success-incomplete':
        return (f'🔴 off-host 兜底运行结了，但产物仍不完整 — {today}\n\n'
                f'{detail}\n\n'
                f'这次运行没有生成/推送 watchdog 缺失的产物，不能当作已恢复。\n'
                f'请查 gh run view <id> 的 step summary 与 '
                f'data-plane 的 memory/{today}-pre-open.md 与 offhost/memory/{today}-plan.json。')
    if outcome == 'success-unverified':
        return (f'⚠️ off-host 兜底运行结论 success，但无法复核产物 — {today}\n\n'
                f'{detail}\n\n'
                f'data-plane 归档复核失败。\n'
                f'请查 gh run view <id> 与 data-plane 的 memory/{today}-pre-open.md。')
    if outcome == 'failure':
        return (f'🔴 off-host 兜底失败 — {today}\n\n'
                f'{detail}\n\n'
                f'今天两条路径都没产出简报，没有自动补救了。\n'
                f'手动：gh run rerun <id> 或 gh workflow run brief-fallback.yml'
                f'（10:00 HKT 前有效）')
    return (f'⚠️ off-host 兜底结果未确认 — {today}\n\n'
            f'{detail}\n\n'
            f'注意：这不代表成功。请查 '
            f'gh run list --workflow=brief-fallback.yml')


def _selected_rerun_ended(job, today, state):
    ended = cron_run_ended_in_failure(job, today)
    last_run = ((job or {}).get('state') or {}).get('lastRunAtMs')
    after = state.get('local_rerun_after_ms')
    return (ended is not None and isinstance(last_run, (int, float))
            and isinstance(after, (int, float)) and last_run >= after)


def check_local_recovery(today, dry_run=False):
    """09:50: own the result of any local rerun selected today.

    Notification dedupe is independent of recovery. Only positive evidence
    that the selected local run ended or expired permits another writer before 10:00.
    """
    state = load_missing_state(today)
    # A 09:05 off-host dispatch whose run outlived the 15-minute poll budget
    # leaves only ``fallback_outcome='pending'`` behind. This is the last pass
    # before the workflow's 10:00 cutoff, so it must read that run instead of
    # treating "no local rerun" as "nothing to do" (2026-11-03: the dispatched
    # run failed 18.5 minutes after dispatch and no pass ever read it, #3401).
    fallback_pending = (
        (state.get('fallback_dispatch_succeeded') or state.get('fallback_dispatch_unconfirmed'))
        and (state.get('fallback_outcome') or 'unknown') in ('pending', 'unknown')
    )
    # An unreadable state file is not "nothing to do": the 09:05 pass could not
    # say whether a fallback was in flight, and dropping it here left kcn with
    # only the misleading 09:05 text (#3424).
    corrupt_state = state.get('state_error')
    failure_unnotified = (
        state.get('fallback_dispatch_succeeded')
        and state.get('fallback_outcome') == 'failure'
        and not state.get('fallback_escalated_at')
    )
    scheduler_recheck = any(state.get(key) for key in (
        'cron_state_unreadable', 'cron_job_missing', 'cron_contract_unavailable'))
    if ((not state.get('rerun_inflight') and not _rerun_count(today)
         and not fallback_pending and not failure_unnotified and not corrupt_state
         and not scheduler_recheck)
            or state.get('local_recovery_notified')):
        return 0
    issues = inspect_brief_artifacts(today)
    job = _safe_brief_cron_job_state().job
    selected_ended = _selected_rerun_ended(job, today, state)
    if scheduler_recheck and not state.get('rerun_inflight'):
        selected_ended = cron_run_ended_in_failure(job, today) is not None
    now = datetime.now(HKT)
    selected_after_ms = state.get('local_rerun_after_ms')
    selected_expired = (
        selected_after_ms is not None or scheduler_recheck
    ) and _expired_running_marker(job, now, selected_after_ms=selected_after_ms)
    message = f'⚠️ 本地简报重跑结果未确认 — {today}\n仍在运行、尚未开始或状态不可读；未启动第二个写者。'
    outcome = 'unconfirmed'
    if not issues:
        outcome = 'produced'
        marker_path = delivery_receipts.receipt_path(WS / 'memory' / '.tmp', 'brief', date=today)
        wechat_ok, telegram_ok = brief_delivered_channels(marker_path, today)
        message = (f'本地简报重跑已生成产物 — {today}\n'
                   f'微信送达：{"已确认" if wechat_ok else "未确认"}；'
                   f'Telegram：{"已确认" if telegram_ok else "未确认"}。')
    elif corrupt_state:
        outcome = 'corrupt-state'
        message = (f'⚠️ 简报恢复状态无法读取，结果未确认 — {today}\n\n'
                   f'{corrupt_state}\n\n'
                   '产物仍缺失；09:05 无法判断离机兜底是在飞、已失败还是从未派发，'
                   '因此没有启动第二个写者。请核对 '
                   'gh run list --workflow=brief-fallback.yml 与 '
                   f'memory/{today}-pre-open.md。')
    elif fallback_pending:
        # Re-read the run 09:05 dispatched. One poll interval, not the full
        # 15-minute budget: at 09:50 the run has normally concluded long ago,
        # and waiting longer would cross the workflow's own 10:00 cutoff.
        outcome, detail = await_brief_fallback_outcome(
            state.get('dispatch_attempted_at') or datetime.now(HKT).isoformat(),
            dry_run,
            budget_s=BRIEF_FALLBACK_POLL_INTERVAL_S,
            dispatch_out=state.get('dispatch_out'))
        outcome, detail = _verified_fallback_outcome(today, outcome, detail)
        if outcome == 'pending':
            # The poll's own detail counts its 60s budget, not the ~45 minutes
            # since dispatch; name this pass instead of printing "after 1min".
            detail = ('still in progress at the 09:50 recovery check: '
                      f'{state.get("dispatch_out") or ""}').strip()
        elif outcome == 'unknown':
            detail = f'run lookup failed at the 09:50 recovery check: {detail}'
        state['fallback_outcome'] = outcome
        state['fallback_outcome_detail'] = detail
        message = _fallback_outcome_message(today, outcome, detail)
    elif state.get('fallback_escalated_at') and state.get('fallback_outcome') == 'failure':
        return 0
    elif state.get('recovery_dispatch_attempted') or state.get('fallback_dispatch_succeeded'):
        outcome = state.get('fallback_outcome') or 'unconfirmed'
        detail = state.get('fallback_outcome_detail') or '此前已尝试离机恢复'
        outcome, detail = _verified_fallback_outcome(today, outcome, detail)
        state['fallback_outcome'], state['fallback_outcome_detail'] = outcome, detail
        message = _fallback_outcome_message(today, outcome, detail)
    elif (selected_ended or selected_expired) and now.date().isoformat() == today and now.hour < 10:
        # Persist BEFORE dispatch. A crash leaves an explicit unknown result,
        # never a second workflow on the next invocation.
        if selected_expired:
            state['run_evidence'] = 'local running marker exceeded runtime timeout and grace'
            log({'tag': 'brief', 'action': 'expired-running-marker', 'check': '09:50'})
        state['recovery_dispatch_attempted'] = True
        state['recovery_dispatch_at'] = now.isoformat()
        if not dry_run:
            write_missing_state(today, state)
        dispatched, detail = dispatch_brief_fallback(dry_run)
        state['fallback_dispatch_succeeded'] = bool(dispatched)
        state['dispatch_out'] = detail
        if not dry_run:
            write_missing_state(today, state)
        if dispatched:
            outcome, detail = await_brief_fallback_outcome(
                state['recovery_dispatch_at'], dry_run, dispatch_out=detail)
            outcome, detail = _verified_fallback_outcome(today, outcome, detail)
        else:
            outcome = 'failure'
        state['fallback_outcome'], state['fallback_outcome_detail'] = outcome, detail
        message = _fallback_outcome_message(today, outcome, detail)
    elif selected_ended or selected_expired:
        outcome = 'expired'
        message = f'🔴 本地简报重跑结束但产物不完整 — {today}\n已过 10:00 离机恢复窗口，未派发过期简报。'
    state['local_recovery_outcome'] = outcome
    if not dry_run:
        write_missing_state(today, state)
    try:
        sent, detail = send_telegram(telegram_target(), message, dry_run)
    except Exception as exc:
        sent, detail = False, f'{type(exc).__name__}: {exc}'[:300]
    state['local_recovery_notified'] = bool(sent)
    if sent and outcome == 'failure' and state.get('fallback_dispatch_succeeded'):
        state['fallback_escalated_at'] = now.isoformat()
    if not dry_run:
        write_missing_state(today, state)
    log({'tag': 'brief', 'action': 'local-recovery-outcome', 'dry_run': dry_run,
         'outcome': outcome, 'sent_ok': sent, 'out': detail})
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    modes = ap.add_mutually_exclusive_group()
    modes.add_argument('--check-recovery', action='store_true',
                       help='09:50 local recovery outcome check')
    modes.add_argument('--check-missing', action='store_true',
                    help='09:05 miss-detector mode (see module docstring)')
    args = ap.parse_args()

    today = trading_calendar.hkt_today().isoformat()
    tag = 'brief'

    # --- Closed-market gate: no brief was due, so nothing is missing ----------
    # Same rule as brief_preflight, and it has to be the same rule: the brief
    # covers both markets, so it is skipped ONLY when HK and US are both closed
    # (either one trading still earns a brief). On such a day preflight writes a
    # blockless `market_closed` sentinel and never produces pre-open.md or
    # plan.json — and `inspect_brief_artifacts` only asks whether those files
    # exist. Without this gate the 09:05 pass reads their absence as a miss,
    # pages kcn, and dispatches brief-fallback.yml to have a vendor LLM write a
    # pre-market brief for a day neither market opens. Next occurrence of the
    # shape: 2026-12-25 (聖誕 + Christmas). Sibling of the intraday_watchdog
    # holiday bug of 2026-09-07.
    hk_closed, us_closed = trading_calendar.brief_closed_reasons()
    if hk_closed and us_closed:
        log({'tag': tag, 'action': 'skip',
             'reason': 'both markets closed — no brief was due today',
             'closed_reason': f'港股{hk_closed}+美股{us_closed}',
             'check_missing': bool(args.check_missing)})
        return 0

    path = missing_state_path(today)
    if not args.dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
    with nullcontext() if args.dry_run else file_lock(str(path)):
        if args.check_recovery:
            check_local_recovery(today, args.dry_run)
            if inspect_brief_artifacts(today):
                return 0
            # Produced is not delivered: reuse the channel receipt/backstop below.

        if args.check_missing:
            issues = inspect_brief_artifacts(today)
            if issues:
                return alert_brief_missing(today, args.dry_run, issues)
            # Landed is not delivered (#1899): a postflight that wrote the plan and
            # then died before sending leaves both artifacts on disk and no receipt,
            # so the miss detector also checks delivery. So it falls through to
            # the per-channel judgement below — the same one the 08:46 pass makes —
            # rather than asking `delivery_receipts.delivered()`: that is the ledger's
            # "any channel" question, and a WeChat-only receipt (Telegram cosend
            # failed) answered it "yes" here while 08:46 mirrored it (#2143). A
            # brief landing after 08:46 is only ever seen by this pass.

        # No brief on disk. There is no card to mirror either way — what differs is whether
        # we can yet call it a miss. At 08:46 we are inside the landing window (08:13-08:49
        # observed) so silence is correct; at 09:05 the window has closed, so it is a miss.
        # Unless the scheduler already says the run is over: then nothing is landing.
        if not (WS / 'memory' / f'{today}-pre-open.md').exists():
            return retrigger_or_wait(today, args.dry_run)

    marker_path = delivery_receipts.receipt_path(WS / 'memory' / '.tmp', 'brief', date=today)
    with brief_delivery_lock(marker_path, args.dry_run):
        return _recover_channels(today, marker_path, args.dry_run)


def _recover_channels(today, marker_path, dry_run):
    tag = 'brief'
    marker = delivery_receipts.read_receipt(marker_path)
    # The primary send recorded the footer it used; a backstop copy carries the
    # same evidence instead of looking for a live run that already ended.
    card_footer = (marker or {}).get('usage_footer')
    if not isinstance(card_footer, str):
        card_footer = ''

    # Only claim the delivered version when the archive still shows it. A page
    # that moved on after delivery must not have a rebuilt card labelled with
    # the older id it no longer matches.
    delivered_version = (marker or {}).get('brief_version')
    current_version = brief_versions.current(WS, today)
    card_version = (delivered_version if delivered_version
                    and (current_version or {}).get('id') == delivered_version
                    else None)

    risk_view = risk_notices.review(WS)

    def card_for_backstop(day):
        kwargs = {'risk_view': risk_view}
        context_path = WS / 'memory' / '.tmp' / f'brief-context-{day}.json'
        if (prose_claims.enabled(delivery_receipts.read_receipt(context_path))
                and not brief_versions.artifacts_verified(WS, day)):
            kwargs['data_only'] = True
        if card_footer:
            kwargs['footer'] = card_footer
        if card_version:
            kwargs['version'] = card_version
        return build_brief_card(day, **kwargs)

    flag = brief_telegram_flag(marker_path, today)
    needs_wechat = marker and marker.get('sent_ok') is False
    needs_telegram = not ((marker and marker.get('tg_ok')) or flag.exists())
    if ((needs_wechat or needs_telegram)
            and not dashboard_ready_for_backstop(WS, dry_run=dry_run)):
        return 2

    # WeChat is judged on its own (2026-09-17): Telegram having the card says
    # nothing about WeChat. The receipt path includes today's date, so its age
    # cannot turn a confirmed delivery into a missing delivery (#2121).
    if marker:
        # Replay the exact bytes the failed WeChat send recorded (#3443). Only a
        # receipt from before that field existed falls back to rebuilding the
        # card, and the outcome ledger says which source was used.
        recorded_body = delivery_receipts.recorded_wechat_body(marker)
        if recorded_body:
            wechat_body, body_source = recorded_body, 'recorded-wechat-body'
        else:
            wechat_body, body_source = card_for_backstop(today), 'rebuilt-card'
        wechat_ok = wechat_backstop('brief', tag, wechat_body, marker, marker_path,
                        WS / 'memory' / '.tmp' / f'watchdog-brief-wechat-{today}.done',
                        dry_run, wechat=send_wechat, telegram=send_telegram,
                        resolve=resolve_wechat_target, body_source=body_source)
        if wechat_ok and not dry_run:
            risk_notices.record(WS, risk_view, wechat_body)
    # TG is covered iff postflight's cosend confirmed today's card to Telegram.
    if marker and marker.get('tg_ok'):
        log({'tag': tag, 'action': 'ok',
             'reason': 'Telegram already delivered today; WeChat retry evidence is recorded separately'})
        return 0

    # Postflight cosend failed or never ran ⇒ mirror the card to Telegram.
    if flag.exists():
        log({'tag': tag, 'action': 'skip', 'reason': 'already mirrored (dedupe flag present)'})
        return 0

    reason = ('postflight marker missing' if not marker
              else 'postflight cosend failed (tg_ok=false)')

    message = card_for_backstop(today)
    claim = delivery_receipts.read_receipt(delivery_receipts.claim_path(
        WS / 'memory' / '.tmp', 'brief', date=today)) if not marker else None
    gap = wechat_gap_reason(claim)
    if gap:
        reason, tg_banner = gap
    else:
        tg_banner = f'📨 自动补发（{reason}，Telegram 兜底一份）\n\n'
    target = telegram_target()
    tg_ok, out = send_telegram(
        target, tg_banner + postflight_validation_banner(today) + message, dry_run)
    log({'tag': tag, 'action': 'mirror-telegram', 'dry_run': dry_run, 'sent_ok': tg_ok,
         'fail_reason': reason, 'marker': marker, 'target': target, 'out': out})
    if tg_ok and not dry_run:
        safe_write_text(str(flag), datetime.now(HKT).isoformat())
        risk_notices.record(WS, risk_view, message)

    print(json.dumps({'tag': tag, 'reason': reason, 'mirrored_telegram': tg_ok,
                      'dry_run': dry_run}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
