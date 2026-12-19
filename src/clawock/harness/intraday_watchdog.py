#!/usr/bin/env python3
"""
intraday_watchdog.py — long-turn-drop safety net for Mode 7 (盘中盯盘) crons.

ROOT CAUSE (2026-06-04, re-diagnosed + live-confirmed): intraday reports "没出来"
on kcn's WeChat even though every run finished status=ok with delivered=true. The
real mechanism is NOT idle "cold session" — it's the WeChat contextToken expiry
(upstream openclaw/openclaw#61174, closed wontfix): the token is captured from the
inbound poll and held in memory, and Tencent expires it server-side after ~160s.
The intraday cron packs preflight + LLM synthesis + postflight + dashboard build
into ONE timed agent turn; long turns run 200-1000s, so the `announce` delivery
that fires at turn END uses a token that died mid-turn → silent drop, delivered
still returns true (the onError is only logged). Short turns (<160s) deliver fine.

THE FIX (2026-06-04, evolved): the run-record `delivered` is USELESS — a dropped
run and a landed run are byte-identical, and duration is a bad predictor (214s
landed, 282s dropped). So we stopped guessing. intraday_postflight is now the
PRIMARY WeChat sender: it delivers each report via a fresh-token `openclaw message
send` (the path kcn confirmed lands) and the 3 intraday crons run --no-deliver (no
announce) → exactly one send, no long-turn drop, no double. postflight records the
REAL send result to memory/.tmp/intraday-sent-{market}.json.

This watchdog is now a pure Telegram BACKSTOP: it reads that marker and mirrors the
report to Telegram ONLY when the postflight cosend is not confirmed for this slot
(marker missing, tg_ok false, or stale/mismatched) — so it never doubles a report
Telegram already has.

NO WECHAT RESEND (2026-07-09, kcn's call): the watchdog used to also re-send on
WeChat via a fresh token. That DUPLICATED reports on WeChat whenever the marker
merely looked stale/mismatched but WeChat had actually landed — and you can't tell a
landed WeChat send from a silently-dropped one (#81096/#81316 wontfix, cold drop
still returns sent_ok=true). Since intraday_postflight now ALWAYS co-sends the same
body to Telegram (cold-proof, no contextToken drop), the WeChat retry bought nothing
but duplicates, so it's gone. Telegram is the mirror backstop; WeChat is re-sent once, only when the
receipt records that its send failed (`wechat_backstop`, 2026-09-17).

ONE EXCEPTION — A CONFIRMED WECHAT FAILURE (2026-09-17): a marker for THIS slot
with `sent_ok=false` is not the ambiguous stale/mismatched case above — the
provider said the WeChat send failed, and a Telegram-confirmed marker used to end
the check there. It now gets one WeChat retry, and a Telegram alert if that fails
too (`_watchdog_common.wechat_backstop`, first seen on that day's brief).

Healthy runs use their generated report; stalled/looped runs fall back to the
deterministic preflight block on Telegram. Dedupe remains per slot.

CLOSED MARKETS ARE NOT FAILURES (2026-09-07): the gate order is closed → loop →
marker → generation → mirror. preflight's holiday sentinel carries no
`raw_wechat_block`, and every gate below reads a missing block as "the model
never produced the report", so on US Labor Day this watchdog mailed kcn a 🧯
deterministic-fallback banner with an empty body. A closed session has no report
to back up; the blockless guard at the generation gate catches the same shape
for any other blockless context.

MARKER FIRST (2026-07-29): the gates are ordered loop → marker → generation →
mirror,
and that order is the fix, not an accident. The generation gate used to run
first and duplicated a perfectly delivered 10:30 HK report, because its two
signals are both weak: `delivery.messageToolSentTo` has been structurally empty
since the 2026-06-03 double-send fix took sending away from the model, and
`summary` is openclaw's truncated meta-prose — under Mode 7 prose mode it holds
the analysis, not the data block, so `raw_block_first in summary` is a coin
flip (10:00 hit, 10:30 missed, same day). The marker is the only positive proof
of delivery, so it is consulted before any inference over the run record.

The loop gate stays ABOVE the marker on purpose: `tg_ok` proves a send exited 0,
never that the body was sane, so a confirmed delivery must not suppress a
detected loop.

(Shared run-record / send helpers live in _watchdog_common.py.)

Usage:
    intraday_watchdog.py --job-name "盘中盯盘"   --market hk
    intraday_watchdog.py --job-name "美股盘中盯盘" --market us
    intraday_watchdog.py --job-name "盘中盯盘"   --market hk --dry-run

Exit 0 always (non-fatal cron); actions logged to logs/watchdog.jsonl.
"""
import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta
from functools import partial

from clawock.harness.intraday_recommendations import checked_message
from clawock.harness import risk_notices
from clawock import prose_claims
from clawock import sessions as trading_calendar
from clawock.automation import delivery_receipts
from ._harness_common import dashboard_ready_for_backstop
from ._watchdog_common import (
    marker_is_fresh,
    deterministic_fallback, telegram_with_receipt,
    WS, HKT, log, find_job_id, today_runs, telegram_target,
    transcript_loop_score, last_report_text, send_telegram as _send_telegram,
    same_generation_window,
    # The in-flight gate lives beside the other shared run-record helpers; the
    # re-export below keeps `intraday_watchdog.attempt_still_running` importable
    # for the tests and callers that learned the rule here first.
    attempt_still_running,  # noqa: F401  re-export
    wait_out_inflight, log_after_wait, UNFINISHED_RUN, live_cron_job, intraday_run_slots,
    slot_shipped, note_unobserved_slot,
    send_postflight_wechat, resolve_wechat_target, wechat_backstop,
    wechat_gap_reason, chain_exhausted, send_preflight_failure_alert,
)

from clawock.automation import cron_heartbeat  # noqa: E402

send_wechat = partial(send_postflight_wechat, report_gateway=True)
send_telegram = partial(_send_telegram, report_gateway=True)

LOOP_THRESHOLD = 5         # transcript loop_score ≥ this ⇒ mimo repeat-loop ⇒ garbage
MARKER_FRESH_MS = 25 * 60 * 1000  # postflight send-marker older than this ⇒ treat as not-this-slot
WATCHDOG_DELAY_MINUTES = 10
# Slots are 30 minutes apart, so this window must stay well under that: at or
# above the cadence it would read the previous slot's context as a retry of this
# one. Observed retries regenerate within ~3 minutes (2026-08-10: 10:30:05 →
# 10:32:57), so 10 gives room without reaching the neighbouring slot.
REGEN_WINDOW_S = 10 * 60
REGEN_BACKWARD_S = 60      # tolerance for a context timestamped just before the marker's
# How long an in-flight attempt may hold this watchdog before it judges anyway
# (#1532, the #988 wait). The next pass does NOT look again: it runs 30 minutes
# later and owns the NEXT slot, so returning on an in-flight attempt was this
# slot's only verdict. The watchdog fires at +20 min; its 600s wait ends at +30,
# alongside the next slot cron and after the 29-minute turn timeout. Slot identity
# checks reject a next-slot context rather than misjudge it as this slot.
INFLIGHT_WAIT_S = 600
INFLIGHT_POLL_S = 30
# The deterministic preflight this watchdog runs itself when every attempt of the
# slot failed before writing a context (see `chain_exhausted`), as report_watchdog
# does since #3162. Fired at +23 min, a run inside this bound still names its slot.
PREFLIGHT_TIMEOUT_S = 600



def deliver_fallback(raw_block, tag, reason, args, watchdog_now, flag,
                     expected_job, expected_slot, run_at, extra=None,
                     telegram_already_delivered=False, risk_view=None):
    """Send the deterministic block and record the outcome — success OR failure.

    The failure branch records `watchdog_failed` deliberately: a fallback that
    could not be sent is the one state nobody downstream can infer, so it must
    leave the same kind of trace the mirror path already leaves.

    `telegram_already_delivered` keeps that trace honest about the slot rather
    than about the backstop. postflight records `telegram_sent=True` when its
    cosend lands; a backstop that then fails to send has learned nothing about
    that earlier send, so writing `telegram_sent=False` over it turns a delivered
    slot into a missing one in the heartbeat (#458). The run still records
    `watchdog_failed` either way — the failure is not being hidden, only kept
    from contradicting a confirmed delivery.
    """
    if not dashboard_ready_for_backstop(WS, dry_run=args.dry_run):
        if not args.dry_run:
            cron_heartbeat.record(
                args.market, 'watchdog_failed', at=watchdog_now,
                job_name=expected_job, slot=expected_slot,
                watchdog_state='dashboard_publication_failed',
            )
        return False
    body = deterministic_fallback(raw_block, tag, reason)
    target = telegram_target()
    receipt_path = delivery_receipts.telegram_path(
        flag.parent, 'intraday', market=args.market, slot=expected_slot)
    tg_ok, tg_out = telegram_with_receipt(
        receipt_path, lambda: send_telegram(target, body, args.dry_run),
        sender='watchdog', dry_run=args.dry_run)
    log({'tag': tag, 'action': 'deterministic-fallback', 'sent_ok': tg_ok,
         'fail_kind': reason, 'run_at': run_at, 'target': target,
         'out': tg_out, **(extra or {})})
    if not args.dry_run:
        if tg_ok:
            risk_notices.record(WS, risk_view, body)
            flag.write_text(watchdog_now.isoformat())
            cron_heartbeat.record(
                args.market, 'watchdog_backstop', at=watchdog_now,
                job_name=expected_job, slot=expected_slot,
                watchdog_state='deterministic_fallback', telegram_sent=True,
            )
        else:
            cron_heartbeat.record(
                args.market, 'watchdog_failed', at=watchdog_now,
                job_name=expected_job, slot=expected_slot,
                watchdog_state='deterministic_fallback_failed',
                telegram_sent=bool(telegram_already_delivered),
            )
    print(json.dumps({'tag': tag, 'deterministic_fallback': tg_ok,
                      'dry_run': args.dry_run}, ensure_ascii=False))
    return tg_ok


def watchdog_target(market, now=None):
    """Return the exact cron slot this watchdog invocation owns.

    Watchdogs run twenty minutes after each half-hour Mode 7 slot. The ten-minute
    WATCHDOG_DELAY_MINUTES is a lookback offset, not the firing delay: slot_for
    floors the resulting time to the owning half-hour, including across midnight.
    """
    wall_now = now or datetime.now(HKT)
    target_at = wall_now - timedelta(minutes=WATCHDOG_DELAY_MINUTES)
    job_name, slot = cron_heartbeat.slot_for(market, target_at)
    return wall_now, job_name, slot


def runs_for_slot(runs, market, job_name, slot, *, job=None):
    """Every completed run belonging to exactly ``job_name/slot``, oldest first."""
    return [run for run, owner in intraday_run_slots(runs, market, job)
            if owner == (job_name, slot)]


def run_for_slot(runs, market, job_name, slot, *, job=None):
    """Select the newest completed run belonging to exactly ``job_name/slot``."""
    matches = runs_for_slot(runs, market, job_name, slot, job=job)
    return matches[-1] if matches else None


def build_context(market):
    """Run the slot's own preflight (no LLM) and say whether it exited 0."""
    try:
        done = subprocess.run(
            [sys.executable, '-m', 'clawock.harness.intraday_preflight', '--market', market],
            cwd=str(WS), capture_output=True, text=True, timeout=PREFLIGHT_TIMEOUT_S)
        return done.returncode == 0, (done.stderr or done.stdout or '')[-300:]
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)[:300]


def context_for_slot(path, job_name, slot):
    """Load a preflight context only when its heartbeat identifies this slot."""
    try:
        context = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    heartbeat = context.get('heartbeat') if isinstance(context, dict) else None
    if not isinstance(heartbeat, dict) or (heartbeat.get('job'), heartbeat.get('slot')) != (job_name, slot):
        return None
    return context



def this_slots_claim(tmp_dir, market, slot):
    """The send claim belonging to THIS slot, or None.

    Only this slot's own claim can say anything about this slot's send. The
    intraday claim used to be named per market alone, so a claim an earlier
    slot's crashed sender left behind was the same file as this slot's — and
    any leftover inside `wechat_gap_reason`'s age window was announced to kcn
    as this slot's sender dying mid-send, for a send that had never started
    (#1742). It carries the slot now (#1555's identity, the one the marker is
    matched on), so a previous slot's is a different file and is not found.

    The market-only name is still read as a fallback: a postflight that could
    not resolve its slot writes that one, and missing a genuine mid-send death
    is the failure this reason exists to prevent — it stays bounded by age,
    which is all it had before.
    """
    for path in (delivery_receipts.claim_path(tmp_dir, 'intraday',
                                              market=market, slot=slot),
                 delivery_receipts.claim_path(tmp_dir, 'intraday', market=market)):
        claim = delivery_receipts.read_receipt(path)
        if claim:
            return claim
    return None


def marker_covers_slot(marker, job_name, slot, raw_block_first, now_ms,
                       ctx_id=None, ctx_generated_at=None):
    """Whether postflight confirmed Telegram delivery for this exact slot.

    Slot identity comes first and is never traded away: a marker for another
    job or another slot is not evidence about this one, whatever its ids say.

    Within the slot, identity prefers the preflight `context_id` (exact), then
    the regeneration window when the ids differ because openclaw retried the run,
    and only then the legacy first-line compare kept for markers written before
    those fields existed.

    The first-line compare cannot be the primary judge (#458): the block's first
    line carries its generation minute, and a retry's preflight regenerates the
    context while postflight's idempotency lock deliberately leaves the marker
    alone — so the two disagree by construction on exactly the slots that WERE
    delivered. On 2026-08-10 that mirrored the HK 10:30 and 11:30 reports back to
    kcn as "undelivered".
    """
    if not delivery_receipts.channels(marker)[1]:
        return False
    return marker_matches_slot(marker, job_name, slot, raw_block_first, now_ms,
                               ctx_id=ctx_id, ctx_generated_at=ctx_generated_at)


def marker_matches_slot(marker, job_name, slot, raw_block_first, now_ms,
                        ctx_id=None, ctx_generated_at=None):
    """Is `marker` evidence about THIS slot's report, whatever channel it landed on?

    The slot-identity half of `marker_covers_slot`, without its Telegram
    requirement, so the WeChat backstop asks exactly the same identity question.
    """
    if not isinstance(marker, dict):
        return False
    if (marker.get('job'), marker.get('slot')) != (job_name, slot):
        return False
    if marker.get('context_id') and ctx_id:
        if marker['context_id'] == ctx_id:
            return True
        # Ids differ. That is the normal shape of a cron retry, not of a miss.
        # Markers predating the field fall through to the legacy compare rather
        # than to a false miss for the length of one deployment.
        if marker.get('context_generated_at'):
            return same_generation_window(
                marker, ctx_generated_at,
                window_s=REGEN_WINDOW_S, backward_s=REGEN_BACKWARD_S)
    if not marker_is_fresh(marker.get('ts'), now_ms, fresh_ms=MARKER_FRESH_MS):
        return False
    return not raw_block_first or marker.get('first_line') == raw_block_first


def quiet_marker_covers_slot(marker, context, job_name, slot, now_ms):
    """A no-change marker proves this slot intentionally made no delivery."""
    first = (context.get('raw_wechat_block') or '').splitlines()
    return (isinstance(marker, dict)
            and marker.get('delivery_state') == 'no_change'
            and marker_matches_slot(
                marker, job_name, slot, first[0] if first else '', now_ms,
                ctx_id=context.get('context_id'),
                ctx_generated_at=context.get('generated_at')))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--job-name', required=True, help='intraday cron job name')
    ap.add_argument('--market', choices=['hk', 'us'], required=True)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--inflight-wait-s', type=int, default=None,
                    help='seconds to wait out an in-flight attempt before judging '
                         f'anyway (default {INFLIGHT_WAIT_S}; 0 in --dry-run)')
    args = ap.parse_args()
    inflight_wait_s = (args.inflight_wait_s if args.inflight_wait_s is not None
                       else (0 if args.dry_run else INFLIGHT_WAIT_S))

    tag = f'intraday-{args.market}'
    watchdog_now, expected_job, expected_slot = watchdog_target(args.market)
    entry_mono = time.monotonic()
    if expected_job != args.job_name:
        log({'tag': tag, 'action': 'skip', 'reason': 'watchdog invoked outside job window',
             'expected_job': expected_job, 'configured_job': args.job_name,
             'expected_slot': expected_slot})
        return 0

    from clawock.harness import _watchdog_common as evidence
    from clawock.scheduling import execution_for_job
    spec = execution_for_job(evidence.load_contract(), {"name": args.job_name})
    ledger = spec and spec["runner"] == "host" and (
        WS / "logs" / "cron-runs" / (spec["slot_id"] + ".jsonl")).is_file()
    if ledger:
        runs_today, active = evidence._wait_runner_inflight(
            WS, spec["slot_id"], args.job_name, expected_slot[:10],
            budget_s=inflight_wait_s, poll_s=INFLIGHT_POLL_S)
        if active:
            inflight_wait_s = 0
    else:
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
    ctx_path = WS / 'memory' / '.tmp' / f'intraday-context-{args.market}-latest.json'
    scheduler_job = live_cron_job(args.job_name)
    last = run_for_slot(runs_today or [], args.market, expected_job, expected_slot,
                        job=scheduler_job)
    if not last:
        # The run record only holds FINISHED attempts, so "no run for this
        # slot" is also what a first attempt that is still running looks like.
        # This pass is the slot's only one: when preflight already wrote this
        # slot's context, hold the slot at the in-flight gate below instead of
        # returning above it (#2646). No context for this slot stays a skip.
        if context_for_slot(ctx_path, expected_job, expected_slot) is None:
            slot = datetime.fromisoformat(expected_slot)
            if (not trading_calendar.intraday_closed_reason(args.market, slot)
                    and not slot_shipped(ctx_path.parent, 'intraday', market=args.market,
                                         slot=expected_slot)
                    and note_unobserved_slot(scheduler_job, slot, now=watchdog_now, tag=tag,
                                             log_event=log, dry_run=args.dry_run, slot_minutes=30)):
                return 0
            log({'tag': tag, 'action': 'skip',
                 'reason': ('expected slot has no completed run' if runs_today
                            else 'no completed run recorded today'),
                 'expected_job': expected_job, 'expected_slot': expected_slot})
            return 0
        last = UNFINISHED_RUN
    run_at = last.get('runAtMs')
    session_id = last.get('sessionId')

    # Dedupe by the schedule slot, not by retry attempt/runAtMs.
    slot_key = datetime.fromisoformat(expected_slot).strftime('%Y%m%d-%H%M')
    flag = WS / 'memory' / '.tmp' / f'watchdog-{tag}-{slot_key}.done'
    if flag.exists():
        log({'tag': tag, 'action': 'skip', 'reason': 'already handled this slot (dedupe flag)'})
        return 0

    # --- Context gate: only assess this slot's own preflight data -------------
    summary = last.get('summary', '')
    context = context_for_slot(ctx_path, expected_job, expected_slot)
    # --- In-flight gate: never judge a slot that has not finished -----------
    # WAIT, DON'T DEFER (#1532). Returning here used to be "the next pass looks
    # again", but the next pass owns the next slot (watchdog_target is wall
    # clock), so a retry chain that then died left this slot with no report, no
    # backstop and one `defer` line. Hold the slot open as report_watchdog does
    # (#988): poll until the attempt finishes, or judge anyway when the budget
    # runs out. The marker gate below still runs first, so an attempt that lands
    # during the wait is recognised as delivered, not doubled.
    slot_fields = {'expected_job': expected_job, 'expected_slot': expected_slot}

    def refresh(context, last):
        nonlocal runs_today
        if ledger:
            runs_today, _ = evidence._runner_ledger_runs_today(
                WS, spec["slot_id"], args.job_name, expected_slot[:10])
        else:
            runs_today = today_runs(job_id) or runs_today
        last = run_for_slot(runs_today or [], args.market, expected_job,
                            expected_slot, job=scheduler_job) or last
        # A context that no longer names this slot is not evidence about it;
        # keep the one this slot wrote and judge on that.
        context = context_for_slot(ctx_path, expected_job, expected_slot) or context
        return context, last

    context, last, waited = wait_out_inflight(
        context, last, refresh=refresh, budget_s=inflight_wait_s,
        poll_s=INFLIGHT_POLL_S, tag=tag, lead=slot_fields, job_name=args.job_name)
    if waited:
        # The slot's facts moved: re-derive every field taken from `last` before
        # judging on them. The dedupe flag is per slot, so it is only re-read.
        run_at = last.get('runAtMs')
        session_id = last.get('sessionId')
        summary = last.get('summary', '')
        if flag.exists():
            log({'tag': tag, 'action': 'skip',
                 'reason': 'already handled this slot (dedupe flag, after wait)'})
            return 0
        log_after_wait(context, last, waited=waited, budget_s=inflight_wait_s,
                       tag=tag, run_at=run_at, lead=slot_fields, job_name=args.job_name)

    slot_runs = runs_for_slot(runs_today or [], args.market, expected_job, expected_slot,
                              job=scheduler_job)
    if context is None and chain_exhausted(slot_runs):
        # Every attempt died before preflight wrote this slot's context — on
        # 2026-10-26 the US 23:00 and 23:30 slots failed in ~10s with the whole
        # model chain over quota, and the gate below rejected the 22:30 context,
        # so kcn got nothing for an hour. The data block needs no model: run the
        # slot's preflight here and send the labelled fallback, Telegram only,
        # exactly as report_watchdog does (#3162/#3171).
        built, out = (True, 'dry-run') if args.dry_run else build_context(args.market)
        context = context_for_slot(ctx_path, expected_job, expected_slot)
        raw_block = ((context or {}).get('raw_wechat_block') or '').strip()
        if built and raw_block:
            deliver_fallback(
                raw_block, tag, '盯盘尝试全部失败，未生成上下文', args, watchdog_now, flag,
                expected_job, expected_slot, run_at,
                extra={'attempts': len(slot_runs), 'rebuilt_context': True},
                risk_view=context.get('risk_followups'))
            return 0
        if (context or {}).get('status') not in {'market_closed', 'preflight_failed'}:
            log({'tag': tag, 'action': 'skip', 'attempts': len(slot_runs),
                 'reason': 'all recorded attempts failed without context; watchdog '
                           f'preflight produced no block ({out})',
                 'expected_job': expected_job, 'expected_slot': expected_slot,
                 'run_at': run_at})
            return 0
    if context is None:
        cron_heartbeat.record(
            args.market, 'watchdog_rejected', at=watchdog_now,
            job_name=expected_job, slot=expected_slot,
            watchdog_state='stale_context_rejected', telegram_sent=False,
        )
        log({'tag': tag, 'action': 'stale-backstop-rejected',
             'reason': 'latest preflight context does not match expected slot',
             'expected_job': expected_job, 'expected_slot': expected_slot,
             'run_at': run_at})
        return 0
    # --- Closed-market gate: a closed session has no report to back up -------
    # preflight writes a BLOCKLESS `market_closed` sentinel and exits before it
    # fetches anything, so the slot's context carries no `raw_wechat_block` by
    # construction. Everything below reads a missing block as "the model never
    # produced the report" and mirrors the deterministic fallback — which on a
    # holiday is a 🧯 banner with an empty body: a message that says the LLM
    # failed, on a day nothing was supposed to run. That is what reached kcn on
    # 2026-09-07 (US Labor Day, 22:03 slot), and it would have repeated once per
    # slot until 02:33 HKT. report_watchdog never had the bug because its
    # blockless guard sits above its generation gate; this watchdog had no such
    # guard at all.
    #
    # This gate stays ABOVE the loop gate: a loop detected on a closed day is a
    # cron that should not have engaged the model at all, and its evidence is
    # already in the run record and the heartbeat — not something to page kcn
    # about with a body that would be empty anyway. No heartbeat is recorded
    # here either: preflight already recorded `market_closed` for this slot, and
    # that is the terminal state cron_health_check expects to see.
    if context.get('status') == 'market_closed':
        log({'tag': tag, 'action': 'skip',
             'reason': 'market closed this slot — preflight wrote a blockless '
                       'sentinel, so there is no report to back up',
             'closed_reason': context.get('reason'),
             'expected_job': expected_job, 'expected_slot': expected_slot,
             'run_at': run_at})
        return 0

    # Every age check below compares evidence against THIS moment, not the entry
    # clock: the wait above can run for up to INFLIGHT_WAIT_S, and a marker or
    # claim stamped during it is fresher evidence than the entry clock allows for
    # (the future-skew tolerances were sized for seconds, not a 600s wait). A
    # later clock only makes old evidence older, so the upper bounds — #1685's
    # age gate included — hold at least as tight as before (#2141). Measured as
    # entry clock + elapsed so the slot and the clock stay one reading.
    elapsed_s = max(waited, time.monotonic() - entry_mono)
    judge_ms = int((watchdog_now.timestamp() + elapsed_s) * 1000)

    # A healthy semantic repeat is an intentional silent slot. Postflight
    # records a slot-bound marker only after the dashboard publish succeeds;
    # without that proof the ordinary fallback below still owns the slot.
    if context.get('delivery_mode') in {'no_change', 'review_candidate'}:
        quiet_marker = delivery_receipts.read_receipt(delivery_receipts.receipt_path(
            WS / 'memory' / '.tmp', 'intraday', market=args.market))
        if quiet_marker_covers_slot(
                quiet_marker, context, expected_job, expected_slot, judge_ms):
            if not args.dry_run:
                cron_heartbeat.record(
                    args.market, 'no_change', at=watchdog_now,
                    job_name=expected_job, slot=expected_slot,
                    watchdog_state='ok',
                )
            log({'tag': tag, 'action': 'no_change',
                 'reason': 'postflight recorded healthy semantic repeat',
                 'expected_slot': expected_slot, 'run_at': run_at})
            return 0

    raw_block = (context.get('raw_wechat_block') or '').strip()
    raw_block = checked_message(WS, context, raw_block)
    raw_block_first = raw_block.splitlines()[0] if raw_block else None
    loop_score, _ = transcript_loop_score(session_id)
    looped = loop_score >= LOOP_THRESHOLD

    marker = delivery_receipts.read_receipt(delivery_receipts.receipt_path(
        WS / 'memory' / '.tmp', 'intraday', market=args.market))
    now_ms = judge_ms
    # A confirmed Telegram send for this exact slot, whichever attempt made it.
    # The evidence gate below can still decline to call the slot covered (stale
    # generation, failed cosend), and the loop gate deliberately ignores it —
    # this only records that a send was confirmed, so a backstop that could not
    # be delivered cannot rewrite that fact into "never delivered" (#458).
    # Read here rather than at the gate so both gates can carry it.
    telegram_already_delivered = bool(
        isinstance(marker, dict) and marker.get('tg_ok')
        and (marker.get('job'), marker.get('slot')) == (expected_job, expected_slot))

    # --- Loop gate: a detected loop always reaches kcn, delivered or not ------
    # A confirmed marker does NOT suppress this. `tg_ok` only proves the send
    # subprocess exited 0 — it never inspects the body. postflight's length cap
    # catches most repeat-loops (they blow the 3500-char limit → fail-closed data
    # block + a 🔴 banner kcn can see), but a loop that stays under the cap can
    # pass validation and be delivered as normal-looking prose. A line in
    # watchdog.jsonl is not something kcn reads, so treating it as "surfaced"
    # would be exactly the silent downgrade that is forbidden here.
    if looped:
        deliver_fallback(
            raw_block, tag, '循环', args, watchdog_now, flag,
            expected_job, expected_slot, run_at,
            extra={'loop_score': loop_score, 'delivered_clean': None},
            telegram_already_delivered=telegram_already_delivered,
            risk_view=context.get('risk_followups'))
        return 0

    # --- WeChat backstop: its own target, judged on its own (2026-09-17) -------
    # Before the Telegram verdict below, which returns as soon as Telegram has the
    # report. Only a marker for THIS slot recording a failed WeChat send qualifies
    # (below the loop gate, so a looped body is never re-sent to WeChat).
    if (raw_block and isinstance(marker, dict) and marker.get('sent_ok') is False
            and marker_matches_slot(
                marker, expected_job, expected_slot, raw_block_first, now_ms,
                ctx_id=context.get('context_id'),
                ctx_generated_at=context.get('generated_at'))):
        # The payload postflight tried to send comes first (#2050): in prose
        # mode the transcript never holds the report.
        receipt_body = delivery_receipts.recorded_wechat_body(marker)
        transcript_body = (None if receipt_body or prose_claims.enabled(context) else
                           last_report_text(session_id, raw_block_first))
        wechat_body = (receipt_body or transcript_body or
                       deterministic_fallback(raw_block, tag, '报告文本不在回执与会话里'))
        body_source = ('receipt' if receipt_body else
                       'transcript' if transcript_body else 'deterministic_fallback')
        if not dashboard_ready_for_backstop(WS, dry_run=args.dry_run):
            return 2
        wechat_ok = wechat_backstop(
            'intraday', tag, wechat_body.strip(), marker,
            delivery_receipts.receipt_path(WS / 'memory' / '.tmp', 'intraday',
                                           market=args.market),
            WS / 'memory' / '.tmp' / f'watchdog-{tag}-{slot_key}-wechat.done',
            args.dry_run, market=args.market, wechat=send_wechat,
            telegram=send_telegram, resolve=resolve_wechat_target,
            body_source=body_source,
            claim_path=delivery_receipts.claim_path(
                WS / 'memory' / '.tmp', 'intraday',
                market=args.market, slot=expected_slot))
        if wechat_ok and not args.dry_run:
            risk_notices.record(WS, context.get('risk_followups'), wechat_body)

    # --- Delivery evidence gate: the postflight marker decides -----------------
    # ORDER MATTERS (2026-07-29): this used to sit BELOW the generation gate, so a
    # slot whose report postflight had verifiably delivered still got a duplicate
    # deterministic fallback whenever the run-record heuristics below happened to
    # miss. The marker is positive proof — postflight itself recorded tg_ok for
    # this exact job/slot/first_line within the freshness window — and positive
    # proof of delivery outranks any inference drawn from the run record.
    # TG is covered iff postflight's cosend confirmably delivered this report to
    # Telegram this exact slot (slot identity, context generation, tg_ok=true).
    telegram_receipt = delivery_receipts.telegram_path(
        flag.parent, 'intraday', market=args.market, slot=expected_slot)
    if delivery_receipts.telegram_confirmed(telegram_receipt) or marker_covers_slot(
            marker, expected_job, expected_slot, raw_block_first, now_ms,
            ctx_id=context.get('context_id'),
            ctx_generated_at=context.get('generated_at')):
        cron_heartbeat.record(
            args.market, 'completed', at=watchdog_now,
            job_name=expected_job, slot=expected_slot,
            watchdog_state='ok', telegram_sent=True,
        )
        # `delivery_state` rides along for traceability: postflight records
        # 'failed' when it fell back to the data block alone. That case needs no
        # backstop — kcn already got the 🔴 banner in the message itself — but the
        # watchdog log should not claim a clean run either.
        log({'tag': tag, 'action': 'ok',
             'reason': 'Telegram already delivered this slot; WeChat retry evidence is recorded separately',
             'loop_score': loop_score,
             'delivery_state': (marker or {}).get('delivery_state'),
             'run_at': run_at})
        return 0

    # --- Generation gate: generated report or deterministic fallback ----------
    # Reached only when the marker did NOT prove delivery. The run-record
    # `summary` is openclaw's truncated meta-prose, which under Mode 7 prose mode
    # usually holds analysis rather than the data block — a weak signal kept only
    # as a last resort for the marker-missing case.
    #
    # `delivery.messageToolSentTo` used to be OR'd in here and was deleted
    # (2026-07-29): the 2026-06-03 double-send fix took sending away from the
    # model and the cron contract forbids the `message` tool outright, so no
    # canonical path can set it truthfully. A permanently-false term in an `or`
    # is not redundancy — if it ever did fire it would mark a contract-violating
    # run as delivered and mirror a truncated summary as if it were the report.
    if not raw_block_first and context.get('status') == 'preflight_failed':
        if not slot_shipped(flag.parent, 'intraday', market=args.market, slot=expected_slot):
            ok, out = send_preflight_failure_alert(
                telegram_receipt, expected_job, dry_run=args.dry_run,
                send=lambda body: send_telegram(telegram_target(), body, args.dry_run),
            )
            log({'tag': tag, 'action': 'preflight-failure-alert', 'sent_ok': ok,
                 'expected_job': expected_job, 'expected_slot': expected_slot,
                 'run_at': run_at, 'out': out, 'dry_run': args.dry_run})
            if not args.dry_run:
                cron_heartbeat.record(
                    args.market, 'watchdog_failed', at=watchdog_now,
                    job_name=expected_job, slot=expected_slot,
                    watchdog_state='preflight_failure_alert', preflight_alert_sent=ok,
                )
        return 0
    # A blockless context that is NOT the holiday sentinel (a future status, a
    # truncated write) still has nothing to put in the fallback body. Sending
    # the banner alone would report an LLM failure and then prove nothing about
    # it, so skip and leave the trace in the log — the same call report_watchdog
    # makes for its own blockless contexts.
    if not raw_block_first:
        log({'tag': tag, 'action': 'skip',
             'reason': 'no preflight raw_wechat_block — nothing to back up',
             'status': context.get('status'),
             'expected_job': expected_job, 'expected_slot': expected_slot,
             'run_at': run_at})
        return 0

    # A marker for THIS slot whose Telegram cosend failed still proves postflight
    # ran on a generated report; under prose mode `summary` never holds the
    # block, so without this a transient Telegram error was filed as 「LLM 未完成」
    # instead of mirrored below as the cosend failure it is (#1868).
    generated_this_slot = marker_matches_slot(
        marker, expected_job, expected_slot, raw_block_first, now_ms,
        ctx_id=context.get('context_id'),
        ctx_generated_at=context.get('generated_at'))
    structured = prose_claims.enabled(context)
    block_present = bool(not structured and raw_block_first and raw_block_first in summary)
    delivered_clean = block_present or generated_this_slot
    if not delivered_clean:
        deliver_fallback(
            raw_block, tag, '未完成', args, watchdog_now, flag,
            expected_job, expected_slot, run_at,
            extra={'loop_score': loop_score, 'delivered_clean': delivered_clean},
            telegram_already_delivered=telegram_already_delivered,
            risk_view=context.get('risk_followups'))
        return 0

    # --- Delivery backstop: Telegram mirror (WeChat only via wechat_backstop) --
    # WHY NO WECHAT RESEND ANYMORE (2026-07-09, kcn's call): a watchdog WeChat
    # resend DUPLICATED the report on WeChat whenever the marker merely looked
    # stale/mismatched but WeChat had actually landed — and you can't tell a landed
    # WeChat send from a silently-dropped one (#81096/#81316 wontfix, cold drop
    # still returns sent_ok=true). Now that intraday_postflight ALWAYS co-sends the
    # same body to Telegram (cold-proof, no contextToken drop), the WeChat retry
    # bought nothing but duplicates. So the watchdog's SOLE job is to guarantee
    # Telegram has this report — never touch WeChat.
    #
    # postflight cosend never ran / failed / stale-or-mismatched marker ⇒ Telegram
    # is not confirmed for this report → mirror it now.
    report = delivery_receipts.recorded_telegram_body(marker) if generated_this_slot else None
    if not structured and not report and raw_block_first:
        report = last_report_text(session_id, raw_block_first)
    if not report and block_present:
        report = summary  # fallback: run-record summary (usually holds the full block)
    if not report:
        # Prose mode: `summary` is meta-prose, not the report — rebuild the data
        # block from the context rather than mirror analysis without its table.
        report = deterministic_fallback(raw_block, tag, '报告文本不在会话里')

    report = checked_message(WS, context, report)
    reason = ('postflight marker missing' if not marker
              else 'postflight cosend failed' if not marker.get('tg_ok')
              else 'marker slot stale/mismatch')
    claim = this_slots_claim(WS / 'memory' / '.tmp', args.market,
                             expected_slot) if not marker else None
    # The age bound stays (#1685): the fallback name is still slot-less, and a
    # claim older than one marker window proves nothing about the send in front
    # of us either way.
    gap = wechat_gap_reason(claim, fresh_ms=MARKER_FRESH_MS, now_ms=judge_ms)
    if gap:
        reason, tg_banner = gap
    else:
        tg_banner = f'📲 补投（{reason}，Telegram 兜底一份）\n\n'
    target = telegram_target()
    if not dashboard_ready_for_backstop(WS, dry_run=args.dry_run):
        return 2
    tg_ok, tg_out = telegram_with_receipt(
        telegram_receipt, lambda: send_telegram(target, tg_banner + report.strip(), args.dry_run),
        sender='watchdog', dry_run=args.dry_run)
    log({'tag': tag, 'action': 'mirror-telegram', 'dry_run': args.dry_run, 'sent_ok': tg_ok,
         'job_id': job_id, 'reason': reason, 'loop_score': loop_score,
         'run_at': run_at, 'target': target, 'out': tg_out})

    # Slot handled once Telegram landed — don't keep retrying a report kcn has.
    if tg_ok and not args.dry_run:
        risk_notices.record(WS, context.get('risk_followups'), report)
        flag.write_text(watchdog_now.isoformat())
        cron_heartbeat.record(
            args.market, 'watchdog_backstop', at=watchdog_now,
            job_name=expected_job, slot=expected_slot,
            watchdog_state='telegram_mirror', telegram_sent=True,
        )
    elif not args.dry_run:
        cron_heartbeat.record(
            args.market, 'watchdog_failed', at=watchdog_now,
            job_name=expected_job, slot=expected_slot,
            watchdog_state='telegram_mirror_failed', telegram_sent=False,
        )

    print(json.dumps({'tag': tag, 'mirrored_telegram': tg_ok,
                      'reason': reason, 'dry_run': args.dry_run}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
