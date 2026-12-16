#!/usr/bin/env python3
"""
report_watchdog.py — LLM-free safety net for staged (Mode 6) report crons.

ROOT CAUSE this guards (2026-06-08, re-diagnosed): staged reports "没出来" on kcn's
WeChat even though the run finished status=ok with delivered=true. Same mechanism
as the intraday drop (#61174, wontfix): a staged cron used to deliver via `announce`
fired at the END of a long agent turn (preflight+LLM+postflight+dashboard ≈ 130-300s)
using a contextToken captured at turn START → Tencent expires it server-side after
~160s → silent drop, run-record `delivered` stays true. The 6-08 美股开盘报告 (133s
turn) landed delivered=true but never reached WeChat.

THE FIX (2026-06-08, mirrors the intraday decouple): report_postflight is now the
PRIMARY sender — it delivers each report via a fresh-token `openclaw message send`
(the path kcn confirmed lands) and the staged crons run --no-deliver (no announce)
→ exactly one send, no long-turn drop, no double. postflight records the REAL send
result to memory/.tmp/report-sent-{market}-{phase}-{date}.json.

This watchdog is now a pure Telegram BACKSTOP (system crontab, ~15min after the
cron): it reads that marker and mirrors the report to Telegram ONLY when the
postflight cosend is not confirmed for this slot (marker missing, tg_ok false, or
stale/mismatched) — so it never doubles a report Telegram already has.

NO WECHAT RESEND (2026-07-09, kcn's call): the watchdog used to also re-send the
report on WeChat via a fresh token. That DUPLICATED reports on WeChat whenever the
marker merely looked stale/mismatched but WeChat had actually landed — and you can't
tell a landed WeChat send from a silently-dropped one (#81096/#81316 wontfix, cold
drop still returns sent_ok=true). Since report_postflight now ALWAYS co-sends the
same body to Telegram (cold-proof, no contextToken-expiry drop), the WeChat retry
bought nothing but duplicates, so it's gone. Telegram is the sole backstop channel:
a report kcn didn't get on WeChat still reaches him on Telegram, without the dupes.

ONE EXCEPTION — A CONFIRMED WECHAT FAILURE (2026-09-17): a marker for THIS slot
with `sent_ok=false` is not the ambiguous stale/mismatched case above — the
provider said the WeChat send failed. Telegram having the report used to end the
check there ("no backstop"), so the WeChat miss was never retried or reported.
It now gets one WeChat retry, and a Telegram alert if that fails too
(`_watchdog_common.wechat_backstop`, first seen on that day's brief).

If the LLM stalls or loops after preflight, the watchdog sends the deterministic
preflight block to Telegram. WeChat remains untouched to avoid duplicate sends.
If every recorded attempt failed and no preflight context exists, the watchdog
runs the slot's preflight itself and sends that block the same way.

(Shared run-record / target / send helpers live in _watchdog_common.py.)

Usage:
    report_watchdog.py --market hk --phase close --job-name "港股收盘报告"
    report_watchdog.py --market us --phase open  --job-name "美股开盘报告" --dry-run

Exit 0 always (non-fatal cron); actions logged to logs/watchdog.jsonl.
"""
import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from clawock import prose_claims
from clawock import sessions as trading_calendar
from clawock.automation import delivery_receipts, workflow_outcomes
from clawock.sessions import hkt_today
from clawock.harness import risk_notices
from clawock.harness.report import fallback_block
from ._harness_common import dashboard_ready_for_backstop
from ._watchdog_common import (
    deterministic_fallback, telegram_with_receipt,
    WS, HKT, log, find_job_id, today_runs,
    transcript_loop_score, last_report_text, send_telegram, telegram_target,
    same_generation_window, wait_out_inflight, log_after_wait, UNFINISHED_RUN,
    attempt_still_running,  # noqa: F401  re-export; tests learned the rule here
    send_wechat, resolve_wechat_target, wechat_backstop,
    wechat_gap_reason, chain_exhausted, marker_is_fresh, slot_shipped, note_unobserved_slot,
    send_preflight_failure_alert,
    live_cron_job,
)

LOOP_THRESHOLD = 5                 # transcript loop_score ≥ this ⇒ mimo repeat-loop ⇒ garbage
# How long an in-flight attempt may hold this watchdog before it judges anyway.
# 600s covers the measured single-attempt distribution with room to spare
# (median 196s, p90 354s, max 576s across the six report jobs, last 50 runs each)
# — see #988. intraday_watchdog waits the same way (#1532): its next pass owns
# the next slot, so neither watchdog gets a second look at a deferred one.
INFLIGHT_WAIT_S = 600
INFLIGHT_POLL_S = 30
MARKER_FRESH_MS = 120 * 60 * 1000  # postflight send-marker older than this ⇒ treat as not-this-slot
REGEN_WINDOW_S = 30 * 60           # context rebuilt within this of the delivered one ⇒ same slot
REGEN_BACKWARD_S = 60              # tolerance for a context timestamped just before the marker's
# The deterministic preflight this watchdog runs itself when attempts failed without a
# context (see `chain_exhausted`). Same order as one report attempt's preflight.
PREFLIGHT_TIMEOUT_S = 600
# Maximum age of a runner-ledger `start` without `end`/`skip` treated as in-flight.
# Covers the 29-minute run budget while ensuring a SIGKILL'd entry from earlier
# cannot hold the slot forever.
RUNNER_INFLIGHT_MAX_AGE_S = 60 * 60


def _runner_ledger_runs_today(ws, tag, job_name, today, *, now=None):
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
                          sleep=None):
    """Hold the slot while a host `report-run` attempt is still executing."""
    sleep = sleep or time.sleep
    waited = 0
    runs, inflight = _runner_ledger_runs_today(ws, tag, job_name, today)
    while inflight and budget_s > 0 and waited < budget_s:
        log({'tag': tag, 'action': 'wait-inflight',
             'reason': 'host report-run ledger shows an active attempt',
             'waited_s': waited, 'budget_s': budget_s})
        delay = min(poll_s, budget_s - waited)
        sleep(delay)
        waited += delay
        runs, inflight = _runner_ledger_runs_today(ws, tag, job_name, today)
    if waited:
        log({'tag': tag,
             'action': 'proceed-after-wait' if inflight else 'attempt-finished',
             'reason': ('in-flight budget exhausted — judging on the evidence that exists'
                        if inflight else
                        'the in-flight host report-run attempt finished; judging on its ledger'),
             'waited_s': waited, 'budget_s': budget_s})
    return runs, inflight


def build_context(market, phase):
    """Run the slot's own preflight (no LLM) and say whether it exited 0."""
    try:
        done = subprocess.run(
            [sys.executable, '-m', 'clawock.harness.report_preflight',
             '--market', market, '--phase', phase],
            cwd=str(WS), capture_output=True, text=True, timeout=PREFLIGHT_TIMEOUT_S)
        return done.returncode == 0, (done.stderr or done.stdout or '')[-300:]
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)[:300]



def _same_generation_window(marker, ctx_generated_at):
    """This mode's window on the shared rule — see `same_generation_window`.

    Both 2026-08-03 HK false backstops were exactly the retry case: delivered at
    13:31 from a 13:30 context, watchdog at 13:42 reading the retry's 13:32:59
    context. Report phases sit hours apart, so a 30-minute window cannot reach
    the previous phase.
    """
    return same_generation_window(
        marker, ctx_generated_at,
        window_s=REGEN_WINDOW_S, backward_s=REGEN_BACKWARD_S)


def slot_delivered(marker, ctx_id, raw_block_first, now_ms, ctx_generated_at=None):
    """Did report_postflight confirmably deliver THIS slot's report to Telegram?

    Doubles as the generation gate: in prose mode the model's final answer is a
    postflight status line, not the report, so the transcript no longer contains
    the data block and `raw_block_first in summary` would read as "never ran" on
    every healthy run — firing a deterministic fallback that duplicates a report
    kcn already has.

    Slot identity prefers `context_id` (exact, written by prose mode), then the
    regeneration window when the ids differ because the cron retried, then — only
    for markers predating both fields — the legacy first-line compare. Prose-mode
    bodies start with the TITLE, so that legacy compare reports a false mismatch
    on every healthy prose run and cannot be the primary judge.

    Returns (delivered, judge) — the judge names which rule decided, so the log
    can show why no backstop fired instead of leaving that to a second,
    drift-prone recomputation at the call site.
    """
    if not delivery_receipts.channels(marker)[1]:
        return False, 'no-marker'
    return marker_matches_slot(marker, ctx_id, raw_block_first, now_ms, ctx_generated_at)


def marker_matches_slot(marker, ctx_id, raw_block_first, now_ms, ctx_generated_at=None):
    """Is `marker` evidence about THIS slot's report, whatever channel it landed on?

    The slot-identity half of `slot_delivered`, without its Telegram requirement,
    so the WeChat backstop can ask the same question of a marker whose Telegram
    leg may or may not have landed. Returns (matches, judge).
    """
    if not marker:
        return False, 'no-marker'
    # An exact context_id match is proof this slot was delivered regardless of age:
    # both ids are per market+phase+date, so a delayed watchdog must NOT re-mirror a
    # confirmed delivery just because the marker is >2h old (2026-07-24 review). The
    # freshness window only guards the fuzzy legacy first-line compare, where a
    # matching first line could otherwise belong to an earlier day's report.
    if marker.get('context_id') and ctx_id:
        if marker['context_id'] == ctx_id:
            return True, 'context_id'
        # Ids differ. That is the normal shape of a cron retry, not of a miss —
        # see _same_generation_window. Markers written before that field existed
        # fall through to the legacy compare below rather than to a false miss.
        if marker.get('context_generated_at'):
            return _same_generation_window(marker, ctx_generated_at), 'regenerated-context'
    if not marker_is_fresh(marker.get('ts'), now_ms, fresh_ms=MARKER_FRESH_MS):
        return False, 'marker-stale'
    same_line = (marker.get('first_line') or '').strip() == (raw_block_first or '').strip()
    return same_line, 'legacy-first-line'


def _read_json(path):
    """Use a blockless failure sentinel for present but unreadable context."""
    try:
        context = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        context = None
    if not isinstance(context, dict):
        return {'status': 'preflight_failed', 'reason': 'context_invalid'}
    return context


def _flag_key(run_at, today):
    return run_at if run_at is not None else f'unfinished-{today}'


def _backstop_body(marker, session_id, raw_block_first, ctx, tag):
    """The WeChat payload and where it came from (#2050, #3443).

    The receipt's own failed bytes win; a clean transcript is the next best
    evidence (prose mode usually keeps only a status line there); the
    deterministic block is the last resort. The returned source is what the
    outcome ledger records, so the three outcomes stop looking alike.
    """
    receipt_body = delivery_receipts.recorded_wechat_body(marker)
    transcript_body = None
    if (not receipt_body and not prose_claims.enabled(ctx)
            and transcript_loop_score(session_id)[0] < LOOP_THRESHOLD):
        transcript_body = last_report_text(session_id, raw_block_first)
    body = (receipt_body or transcript_body or
            deterministic_fallback(fallback_block(ctx), tag, '报告文本不在回执与会话里'))
    source = ('receipt' if receipt_body else
              'transcript' if transcript_body else 'deterministic_fallback')
    return body, source


def _note_unobserved_report(args, tag, today, tmp):
    now = datetime.now(HKT)
    try:
        slot = datetime.fromisoformat(workflow_outcomes.slot_for_job(args.job_name, now))
    except (OSError, ValueError):
        return False
    exchange_day = slot.astimezone(ZoneInfo(
        trading_calendar.MARKET_TZ[args.market])).date()
    session = trading_calendar.phase_session(args.market, args.phase)
    if (slot.astimezone(HKT).date() != now.date()
            or trading_calendar.closed_reason(args.market, exchange_day, session=session)
            or slot_shipped(tmp, 'report', market=args.market, phase=args.phase, date=today)):
        return False
    # Each report job owns one slot per HKT day. Its date check above bounds
    # catch-up while the shared helper retains the half-hour cutoff for intraday.
    return note_unobserved_slot(live_cron_job(args.job_name), slot, now=now,
                                tag=tag, log_event=log, dry_run=args.dry_run,
                                max_late_minutes=None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--market', choices=['hk', 'us'], required=True)
    ap.add_argument('--phase', choices=['open', 'mid', 'pm', 'close'], required=True)
    ap.add_argument('--job-name', required=True, help='cron job name to inspect')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--inflight-wait-s', type=int, default=None,
                    help='seconds to wait out an in-flight attempt before judging '
                         f'anyway (default {INFLIGHT_WAIT_S}; 0 in --dry-run)')
    args = ap.parse_args()
    inflight_wait_s = (args.inflight_wait_s if args.inflight_wait_s is not None
                       else (0 if args.dry_run else INFLIGHT_WAIT_S))

    today = hkt_today().isoformat()
    tag = f'{args.market}-{args.phase}'

    from clawock.harness import _watchdog_common as evidence
    evidence.LAST_LOAD_SOURCE = None
    job_id = find_job_id(args.job_name)
    if evidence.cron_evidence_unreadable(evidence.LAST_LOAD_SOURCE, tag=tag, dry_run=args.dry_run):
        return 0
    if not job_id:
        evidence.note_missing_job(args.job_name, evidence.LAST_LOAD_SOURCE,
                                  tag=tag, dry_run=args.dry_run)
        return 0

    evidence.LAST_RUNS_SOURCE = None
    runs_today = today_runs(job_id)
    if evidence.cron_evidence_unreadable(evidence.LAST_RUNS_SOURCE, tag=tag, dry_run=args.dry_run):
        return 0
    runner_inflight = False
    if not runs_today:
        runs_today, runner_inflight = _runner_ledger_runs_today(
            WS, tag, args.job_name, today)
        if runner_inflight and inflight_wait_s > 0:
            runs_today, runner_inflight = _wait_runner_inflight(
                WS, tag, args.job_name, today,
                budget_s=inflight_wait_s, poll_s=INFLIGHT_POLL_S)
    ctx_path = WS / 'memory' / '.tmp' / f'report-context-{args.market}-{args.phase}-{today}.json'
    # One read, one generation: a cron retry rewrites this file mid-flight, so
    # re-reading it per field could mix two generations' block and id.
    ctx = _read_json(ctx_path)
    if not runs_today:
        # The run record only holds FINISHED attempts, so "no run today" is also
        # what a first attempt that is still running looks like. This pass is
        # the slot's only one: when preflight already wrote today's report
        # block, hold the slot at the in-flight gate below instead of returning
        # above it (#2646). Without a block there is nothing to back up.
        if (not runner_inflight
                and not (ctx.get('raw_wechat_block') or '').strip()
                and ctx.get('status') != 'preflight_failed'):
            if not ctx and _note_unobserved_report(args, tag, today, ctx_path.parent):
                return 0
            log({'tag': tag, 'action': 'skip', 'reason': 'no completed run recorded today'})
            return 0
        last = UNFINISHED_RUN
    else:
        last = runs_today[-1]
    run_at = last.get('runAtMs')
    session_id = last.get('sessionId')
    summary = last.get('summary', '')

    # Dedupe per slot (one re-send per run, keyed by runAtMs). A slot judged
    # with no finished run keys on its date: `None` would be one file for every day.
    flag = WS / 'memory' / '.tmp' / f'watchdog-{tag}-{_flag_key(run_at, today)}.done'
    telegram_receipt = delivery_receipts.telegram_path(
        flag.parent, 'report', market=args.market, phase=args.phase, date=today)

    def send_recovery(target, body):
        if not dashboard_ready_for_backstop(WS, dry_run=args.dry_run):
            return False, 'dashboard publication failed'
        return telegram_with_receipt(
            telegram_receipt, lambda: send_telegram(target, body, args.dry_run),
            sender='watchdog', dry_run=args.dry_run)

    if flag.exists():
        log({'tag': tag, 'action': 'skip', 'reason': 'already handled this slot (dedupe flag)'})
        return 0

    # --- In-flight gate: never judge a slot that has not finished -------------
    # Shared rule, born in intraday_watchdog after 2026-08-11 00:00 US: the run
    # record only holds FINISHED attempts, so the newest completed run can be an
    # error from an attempt a later retry has already superseded. Judging then
    # sends the deterministic fallback while the real report is still being
    # generated — kcn gets both, one minute apart. A context written after the
    # newest finished run ended is the on-disk proof another attempt is live.
    #
    # WAIT, DON'T DEFER (#988). This watchdog is a single crontab line per slot
    # — returning here IS the verdict, and a retry chain that never delivers
    # would leave kcn with no report and no backstop, with one `defer` line as
    # the only trace. So hold
    # the slot open instead: poll until the attempt finishes (then judge on ITS
    # run record and context), or until the budget runs out (then judge anyway
    # and say so). The marker gate below still runs first either way, so an
    # attempt that lands during the wait is recognised as delivered, not doubled.
    def refresh(_ctx, _last):
        nonlocal runs_today
        fresh = today_runs(job_id)
        if not fresh:
            fresh, _ = _runner_ledger_runs_today(WS, tag, args.job_name, today)
        if fresh:
            runs_today = fresh
        return _read_json(ctx_path), (runs_today[-1] if runs_today else _last)

    ctx, last, waited = wait_out_inflight(
        ctx, last, refresh=refresh, budget_s=inflight_wait_s,
        poll_s=INFLIGHT_POLL_S, tag=tag, trail={'run_at': run_at}, job_name=args.job_name)
    if waited:
        # Whatever the wait produced, the slot's facts moved: re-derive every
        # field taken from `last` or `ctx` above before judging on them.
        run_at = last.get('runAtMs')
        session_id = last.get('sessionId')
        summary = last.get('summary', '')
        flag = WS / 'memory' / '.tmp' / f'watchdog-{tag}-{_flag_key(run_at, today)}.done'
        if flag.exists():
            log({'tag': tag, 'action': 'skip',
                 'reason': 'already handled this slot (dedupe flag, after wait)'})
            return 0
        log_after_wait(ctx, last, waited=waited, budget_s=inflight_wait_s,
                       tag=tag, run_at=run_at, job_name=args.job_name)

    # --- Generation gate: generated report or deterministic fallback ----------
    # The clean report block's first line comes from the preflight context. If the
    # context is missing, preflight never ran → nothing to resend, unless every
    # recorded attempt failed; then the watchdog builds it (`chain_exhausted`).
    raw_block = (ctx.get('raw_wechat_block') or '').strip()
    raw_block_first = raw_block.splitlines()[0] if raw_block else None
    if not raw_block_first and not ctx and chain_exhausted(runs_today):
        # Attempts failed without a context. Build the block here
        # and send it as the labelled deterministic fallback, Telegram only.
        built, out = (True, 'dry-run') if args.dry_run else build_context(args.market, args.phase)
        ctx = _read_json(ctx_path)
        raw_block = (ctx.get('raw_wechat_block') or '').strip()
        if built and raw_block:
            body = deterministic_fallback(fallback_block(ctx), tag, '报告尝试全部失败，未生成上下文')
            target = telegram_target()
            tg_ok, tg_out = send_recovery(target, body)
            log({'tag': tag, 'action': 'deterministic-fallback', 'sent_ok': tg_ok,
                 'reason': 'all recorded attempts failed without context; watchdog built the context',
                 'attempts': len(runs_today), 'run_at': run_at, 'target': target, 'out': tg_out})
            if tg_ok and not args.dry_run:
                risk_notices.record(WS, ctx.get('risk_followups'), body)
                flag.write_text(datetime.now(HKT).isoformat())
            return 0
        if ctx.get('status') not in {'market_closed', 'preflight_failed'}:
            log({'tag': tag, 'action': 'skip', 'attempts': len(runs_today),
                 'reason': 'all recorded attempts failed without context; watchdog preflight '
                           f'produced no block ({out})'})
            return 0
        raw_block_first = None
    if not raw_block_first and ctx.get('status') == 'preflight_failed':
        if not (delivery_receipts.telegram_confirmed(telegram_receipt)
                or slot_shipped(flag.parent, 'report', market=args.market,
                                phase=args.phase, date=today)):
            ok, out = send_preflight_failure_alert(
                telegram_receipt, args.job_name, dry_run=args.dry_run,
                send=lambda body: send_telegram(telegram_target(), body, args.dry_run),
            )
            log({'tag': tag, 'action': 'preflight-failure-alert', 'sent_ok': ok,
                 'run_at': run_at, 'out': out, 'dry_run': args.dry_run,
                 'context_reason': ctx.get('reason')})
        return 0
    if not raw_block_first:
        # Right call either way, but say WHICH state it is: a holiday sentinel
        # and a cron that never fired are the same shape on disk, and logging
        # both as "cron likely never ran" sends the next diagnosis after a
        # phantom missing run. (2026-09-07 spent its first minutes there.)
        closed = ctx.get('reason') if ctx.get('status') == 'market_closed' else None
        log({'tag': tag, 'action': 'skip',
             'reason': ('market closed — preflight wrote a blockless sentinel'
                        if closed else
                        'no preflight raw_wechat_block (cron likely never ran)'),
             'closed_reason': closed})
        return 0

    ctx_id = ctx.get('context_id')

    marker = delivery_receipts.read_receipt(delivery_receipts.receipt_path(
        WS / 'memory' / '.tmp', 'report', market=args.market,
        phase=args.phase, date=today))
    now_ms = int(datetime.now(HKT).timestamp() * 1000)
    delivered_this_slot, delivery_judge = slot_delivered(
        marker, ctx_id, raw_block_first, now_ms,
        ctx_generated_at=ctx.get('generated_at'))

    # --- WeChat backstop: its own target, judged on its own (2026-09-17) -------
    # Runs before the Telegram verdict below, which returns as soon as Telegram
    # has the report. Only a marker for THIS slot that records a failed WeChat
    # send qualifies; see wechat_backstop for why that is not the 07-09 duplicate.
    if (isinstance(marker, dict) and marker.get('sent_ok') is False
            and marker_matches_slot(marker, ctx_id, raw_block_first, now_ms,
                                    ctx_generated_at=ctx.get('generated_at'))[0]):
        # The payload postflight tried to send comes first (#2050): in prose
        # mode the transcript never holds the report.
        wechat_body, body_source = _backstop_body(
            marker, session_id, raw_block_first, ctx, tag)
        if not dashboard_ready_for_backstop(WS, dry_run=args.dry_run):
            return 2
        wechat_ok = wechat_backstop(
            'report', tag, wechat_body.strip(), marker,
            delivery_receipts.receipt_path(WS / 'memory' / '.tmp', 'report',
                                           market=args.market, phase=args.phase, date=today),
            WS / 'memory' / '.tmp' / f'watchdog-{tag}-{today}-wechat.done',
            args.dry_run, market=args.market, wechat=send_wechat,
            telegram=send_telegram, resolve=resolve_wechat_target,
            body_source=body_source,
            claim_path=delivery_receipts.claim_path(
                WS / 'memory' / '.tmp', 'report',
                market=args.market, phase=args.phase, date=today))
        if wechat_ok and not args.dry_run:
            risk_notices.record(WS, ctx.get('risk_followups'), wechat_body)

    # --- Generation gate ------------------------------------------------------
    # In prose mode the model's final answer is a postflight status line, not the
    # report, so the transcript no longer contains the data block. A confirmed
    # delivery for this slot IS the proof of generation — check it first, or the
    # deterministic fallback fires on every healthy prose run.
    if delivered_this_slot or delivery_receipts.telegram_confirmed(telegram_receipt):
        log({'tag': tag, 'action': 'ok',
             'reason': 'Telegram already delivered this slot; WeChat retry evidence is recorded separately',
             # Which rule accepted it. `regenerated-context` recurring here means
             # the cron keeps retrying — visible instead of inferred.
             'match': delivery_judge,
             'run_at': run_at})
        return 0

    # Extract the real report from the transcript BEFORE the generation gate: the
    # run summary can omit the data block while the actual report sits in the last
    # assistant turn (long runs truncate the summary). Treating "not in summary" as
    # "never generated" would fire the deterministic fallback and drop a report kcn
    # could have received in full (2026-07-24 review). Either source counts.
    structured = prose_claims.enabled(ctx)
    report = None if structured else last_report_text(session_id, raw_block_first)
    # A marker for THIS slot with a failed Telegram cosend is proof of generation
    # too — `delivered_this_slot` above only accepts tg_ok=true, and a transient
    # Telegram error was otherwise filed as 「LLM 未完成」 on every prose run (#1868).
    # The delivery backstop below mirrors it as the cosend failure it is.
    generated_this_slot = marker_matches_slot(
        marker, ctx_id, raw_block_first, now_ms,
        ctx_generated_at=ctx.get('generated_at'))[0]
    if generated_this_slot:
        report = delivery_receipts.recorded_telegram_body(marker) or report
    block_present = generated_this_slot or (not structured and (raw_block_first in summary or bool(report)))
    loop_score, _ = transcript_loop_score(session_id)
    looped = loop_score >= LOOP_THRESHOLD
    if not block_present or looped:
        reason = '循环' if looped else '未完成'
        body = deterministic_fallback(fallback_block(ctx), tag, reason)
        target = telegram_target()
        tg_ok, tg_out = send_recovery(target, body)
        log({'tag': tag, 'action': 'deterministic-fallback', 'sent_ok': tg_ok,
             'block_present': block_present, 'loop_score': loop_score, 'run_at': run_at,
             'target': target, 'out': tg_out})
        if tg_ok and not args.dry_run:
            risk_notices.record(WS, ctx.get('risk_followups'), body)
            flag.write_text(datetime.now(HKT).isoformat())
        print(json.dumps({'tag': tag, 'deterministic_fallback': tg_ok,
                          'dry_run': args.dry_run}, ensure_ascii=False))
        return 0

    # --- Delivery backstop: Telegram mirror (WeChat only via wechat_backstop) --
    # WHY NO WECHAT RESEND ANYMORE (2026-07-09, kcn's call): a watchdog WeChat
    # resend DUPLICATED the report on WeChat whenever the postflight marker merely
    # looked stale/mismatched but WeChat had actually landed — and you can't tell a
    # landed WeChat send from a silently-dropped one (#81096/#81316 wontfix, cold
    # drop still returns sent_ok=true). Now that report_postflight ALWAYS co-sends
    # the same body to Telegram (the cold-proof channel, no contextToken drop), the
    # WeChat retry buys nothing but duplicates. So the watchdog's SOLE job is to
    # guarantee Telegram has this report — never touch WeChat.
    # Not delivered this slot (checked above) ⇒ postflight's cosend never ran,
    # failed, or the marker belongs to a different generation → mirror it now.
    # `report` was already extracted from the transcript above.
    if not structured and not report and raw_block_first in summary:
        # Legacy mode: the run summary holds the full report after the "---" checklist.
        report = summary.split('\n---\n', 1)[1].strip() if '\n---\n' in summary else summary.strip()
    if not report:
        # Prose mode: the transcript holds a postflight status line, not a report —
        # mirroring `summary` would send kcn a JSON blob. Rebuild from the context
        # instead; the data block is the part a backstop actually owes him.
        report = deterministic_fallback(fallback_block(ctx), tag, '报告文本不在会话里')

    reason = ('postflight marker missing' if not marker
              else 'postflight cosend failed' if not marker.get('tg_ok')
              else 'marker stale/mismatch')
    # #544: with no marker, a claim whose holder died mid-send is the explicit
    # "WeChat delivery unconfirmed" case — say it instead of silently mirroring.
    claim_path = delivery_receipts.claim_path(
        WS / 'memory' / '.tmp', 'report', market=args.market, phase=args.phase, date=today)
    claim = None
    try:
        if claim_path.exists():
            claim = json.loads(claim_path.read_text())
    except Exception:
        claim = None
    gap = wechat_gap_reason(claim) if not marker else None
    if gap:
        reason = gap[0]
        tg_banner = gap[1]
    else:
        tg_banner = f'📨 自动补发（{reason}，Telegram 兜底一份）\n\n'
    target = telegram_target()
    tg_ok, tg_out = send_recovery(target, tg_banner + report.strip())
    log({'tag': tag, 'action': 'mirror-telegram', 'dry_run': args.dry_run, 'sent_ok': tg_ok,
         'job_id': job_id, 'reason': reason, 'loop_score': loop_score,
         'run_at': run_at, 'target': target, 'out': tg_out})

    # Slot handled once Telegram landed — don't keep retrying a report kcn has.
    if tg_ok and not args.dry_run:
        risk_notices.record(WS, ctx.get('risk_followups'), report)
        flag.write_text(datetime.now(HKT).isoformat())

    print(json.dumps({'tag': tag, 'reason': reason, 'mirrored_telegram': tg_ok,
                      'dry_run': args.dry_run}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
