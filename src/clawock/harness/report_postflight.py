#!/usr/bin/env python3
"""
report_postflight.py — Mode 6 (briefing) harness postflight.

Assembles, validates and publishes the Mode 6 briefing.

Input (the only shape, since #1279):
  --context-id ID --text-file PATH   the model supplies ONLY the analysis
         sections; this script prepends ctx['title'] + ctx['raw_wechat_block'].
         ID must equal the context's `context_id` or the run is rejected.

Validates (on the assembled message):
  1. ▎情绪面 / ▎技术面 / ▎操作建议 三段标记齐全
  2. 若 preflight needs_risk_section=true, 必须有 ▎风险提示 段
  3. 总长度闸 clawock.harness.validation.REPORT_CHAR_LIMITS（防复读死循环，不是写作目标；#334）
  4. 如果 preflight 有 anomalies，报告必须提到至少一个 anomaly 票
  5. 没有"等待数据/数据待获取"等敷衍词
  6. 受检标的逐行核对本代声明（check_plan_consistency，fail）

Delivery is fail-closed (2026-07-24): pass/warn send the full body; fail sends
the data block ALONE — never the rejected prose. Deterministic data publication
is independent of that narrative decision, so every usable context can refresh
the dashboard and commit. A closed market or a missing context sends/publishes
nothing. A slot whose only delivery was a fail-closed data block may be
superseded exactly once by a validated report (see claim_upgrade).

Outputs JSON to stdout:
  {"status": "pass|warn|fail", "mode": "prose", "issues": [...], ...}
"""

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime
from functools import partial
from pathlib import Path

from clawock.harness.intraday_recommendations import checked_message
from clawock.paths import portfolio_path as book_path
from clawock.workspace import data_plane_only, workspace_root
from clawock.context.intraday_packet import packet_dir
from clawock.harness.artifacts import save_rendered
from clawock.safe_io import safe_write_text
from clawock import prose_claims, research_records
from clawock import sessions as trading_calendar

WS = workspace_root()
TMP = WS / 'memory' / '.tmp'

from clawock.automation import cron_heartbeat, workflow_outcomes  # noqa: E402
from clawock.automation import delivery_receipts  # noqa: E402

# The deterministic report core moved into the installed package so `clawock
# report` can run it without a repository checkout. Re-exported here so this
# module's own regression suite keeps exercising exactly that code.
#
# Only what this module uses. The four names it merely re-exported
# (CRITICAL_KEYWORDS, FORBIDDEN_PHRASES, REQUIRED_SECTIONS, _is_hard_char_limit)
# retired with #267: nothing outside imported them through here, so they were an
# indirection with no consumer.
from clawock.harness.report import (  # noqa: E402
    _unusable_context,
    assemble_message,
    categorize,
    prepare_report,
    validate,
)

# Report slots are hours apart (open/mid/pm/close), so a prose file older than
# this is the previous slot's, not this one's. See read_prose_text.
PROSE_MAX_AGE_MIN = 30

def load_context(market, phase, date):
    path = TMP / f'report-context-{market}-{phase}-{date}.json'
    if not path.exists():
        return None, f'preflight context 不存在: {path.name}'
    try:
        return json.loads(path.read_text()), None
    except Exception as e:
        return None, f'preflight context 解析失败: {e}'




from clawock.harness import risk_notices
from clawock.harness.validation import (
    revision_issues,
    REPORT_CHAR_LIMITS as CHAR_LIMITS,  # noqa: F401 — re-exported, tests read rp.CHAR_LIMITS
    postflight_exit_code,
    product_status,
    split_advisory,
)
from ._harness_common import (  # noqa: E402
    dashboard_publication_state,
    git_cmd as _git,
    push_with_rebase_retry,
    rebuild_dashboard,
    snapshot_date_for_now,
)
from ._watchdog_common import (  # noqa: E402
    resolve_wechat_target, send_postflight_wechat,
    cosend_telegram as _cosend_telegram, already_delivered,
    delivered_channels, slot_shipped,
    claim_send, log, send_per_policy, send_under_claim,
)
from .run_usage import append as run_usage_append  # noqa: E402


send_wechat = partial(send_postflight_wechat, report_gateway=True)
cosend_telegram = partial(_cosend_telegram, report_gateway=True)


def read_prose_text(market, phase, text_file):
    """Return (text, input_error). Plumbing failures never reach validate().

    The prose-mode move to --text-file buys us out of heredoc quoting (the report
    is full of emoji, `$` and `|` table pipes), but it opens the failure PR #22
    hit on intraday: the model forgets to rewrite the file and postflight happily
    republishes the previous slot's prose. `context_id` does NOT catch that — the
    model passes the CURRENT id on the command line while the file holds old text.
    So the file's own mtime is the gate. Report slots are hours apart, so 30
    minutes is generous and still far below the gap to the previous slot.
    """
    hint = 'Step 2 应把散文写入 Step 1 回执的 prose_path，并用该路径作为 postflight --text-file'
    if not text_file:
        text = sys.stdin.read()
        return (text, None) if text.strip() else ('', f'空输入 (stdin) — {hint}')

    path = Path(text_file)
    if not path.exists():
        return '', f'散文文件不存在: {path} — {hint}'
    age_min = (datetime.now().timestamp() - path.stat().st_mtime) / 60
    if age_min > PROSE_MAX_AGE_MIN:
        return '', (f'散文文件 {path.name} 已 {age_min:.0f} 分钟未更新 '
                    f'(> {PROSE_MAX_AGE_MIN} 分钟上限) — 疑似上一个 slot 的旧文本，'
                    f'拒绝投递；{hint}')
    text = path.read_text()
    if not text.strip():
        return '', f'空输入 (--text-file {path.name}) — {hint}'
    return text, None


def _marker_state(marker_path):
    """'delivered' | 'failed' | None. Markers written before this field existed
    are treated as full deliveries — the conservative read, since assuming
    'failed' would let an old marker unlock a re-send."""
    try:
        return json.loads(Path(marker_path).read_text()).get('delivery_state', 'delivered')
    except Exception:
        return None


def claim_upgrade(market, phase, date):
    """Atomically claim the one allowed failed→delivered re-send. True = it's ours.

    Fail-closed means a rejected report is delivered as the data block alone. If
    the model then fixes its prose, that corrected report MUST be able to reach
    kcn — otherwise fail-closed is strictly worse than 2026-07-24, where at least
    the numbers were eventually right on disk. But an unlimited re-send window
    reopens the 2026-06-03 duplicate-send class, and openclaw's auto-retry of a
    run can fire the same postflight several times.

    O_EXCL create is the whole lock: the first caller to create the claim file
    wins and sends, every later one loses and skips. One upgrade, no counting, no
    read-then-write race between concurrent retries.
    """
    claim = TMP / f'report-upgrade-{market}-{phase}-{date}.claim'
    try:
        fd = os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    except OSError as e:
        print(f'warn: upgrade claim failed ({e}) — not re-sending', file=sys.stderr)
        return False
    with os.fdopen(fd, 'w') as f:
        f.write(datetime.now().isoformat(timespec='seconds'))
    return True


def deliver_wechat(market, phase, date, wechat_prefix, text, delivery_state='delivered',
                   context_id=None, context_generated_at=None, claim_path=None,
                   telegram_done=False, upgrading=False):
    """Primary WeChat send for staged reports — local RPC with CLI fallback,
    decoupled from the cron's announce.

    WHY (2026-06-08): a staged report's cron `announce` fires at the END of a long
    agent turn (preflight+LLM+postflight+dashboard ≈ 130-300s) using a contextToken
    captured at turn START; Tencent expires it server-side after ~160s (#61174) →
    silent drop, run-record `delivered` still true. The 6-08 美股开盘报告 (133s turn)
    landed delivered=true but never reached kcn's WeChat. Mirroring the intraday fix:
    we send HERE through the notification provider,
    the staged crons run --no-deliver so this is the SOLE send (no double), and we
    record the real result to a marker so report_watchdog only re-sends on a
    CONFIRMED failure (never doubles a report that went out here).

    Returns (sent_ok, out). Writes marker report-sent-{market}-{phase}-{date}.json.

    The marker's `first_line` records the first line of the report body WE
    ACTUALLY SENT — not the block the context expected. report_watchdog compares
    it against the fresh context's `raw_wechat_block` first line to decide whether
    Telegram already has *this* report; recording the expected line made that
    comparison tautological, so a body built from a stale context still looked
    delivered (2026-07-24 美股收盘报告: WeChat got 07/22 numbers and no backstop
    ever fired). Deriving it from `text` makes the mismatch detectable.

    `telegram_done`: an earlier run of this slot already landed Telegram and only
    WeChat failed, so this call re-sends WeChat alone (see `send_per_policy`).
    """
    message = (wechat_prefix + text).strip()
    body_lines = text.strip().splitlines()
    sent_first = body_lines[0].strip() if body_lines else ''
    # The claim is flipped to "in flight" before the send (#508) and released
    # only once the marker below has landed (#1743) — `send_under_claim`.
    # WeChat, then Telegram, per the delivery policy. Telegram is never gated on
    # WeChat — WeChat can't confirm real delivery (cold drop returns sent_ok=true).
    # Its result is recorded too: it's the cold-proof channel report_watchdog
    # mirrors to (WeChat is re-sent only on a recorded failure, once), so the
    # watchdog needs to know
    # whether THIS report already reached Telegram.
    marker = delivery_receipts.receipt_path(TMP, 'report', market=market, phase=phase,
                                            date=date)
    if claim_path is not None and Path(claim_path).parent != TMP:
        sibling_marker = delivery_receipts.receipt_path(
            Path(claim_path).parent, 'report', market=market, phase=phase, date=date)
        if sibling_marker.exists():
            marker = sibling_marker

    def _skip_if_delivered():
        if claim_path is None or upgrading:
            return None
        # Re-read under the shared per-slot claim: a concurrent wechat_backstop
        # may have landed WeChat between the outer check and claim_send (#4204).
        wechat_done, tg_done = delivered_channels(marker)
        if wechat_done:
            return True, 'already delivered', tg_done
        return None

    def send():
        _, current_tg_done = (False, False) if upgrading else delivered_channels(marker)
        return send_per_policy(
            'report', message, tag=f'{market}-{phase}', market=market,
            wechat=send_wechat, telegram=cosend_telegram, resolve=resolve_wechat_target,
            telegram_done=telegram_done or current_tg_done,
            telegram_receipt=delivery_receipts.telegram_path(
                marker.parent, 'report', market=market, phase=phase, date=date),
            upgrade=claim_path is None)

    def write_receipt(result):
        sent_ok, out, tg_ok = result
        if upgrading and not (sent_ok or tg_ok):
            # A failed upgrade leaves the original delivery receipt valid.
            return True
        prior = delivery_receipts.read_receipt(marker)
        prior_backstop = (
            {'wechat_backstop': prior['wechat_backstop']}
            if isinstance(prior, dict) and isinstance(prior.get('wechat_backstop'), dict)
            else {}
        )
        safe_write_text(str(marker), json.dumps(delivery_receipts.build_receipt(
            ts=int(datetime.now().timestamp() * 1000),
            sent_ok=sent_ok,
            tg_ok=tg_ok,
            out=out,
            first_line=sent_first,
            delivery_state=delivery_state,
            # Exact slot identity for report_watchdog. In prose mode the sent body
            # starts with the title, so first_line no longer matches the context's
            # block and a string compare would mirror a duplicate to Telegram.
            context_id=context_id,
            # When the id alone can't decide, this dates the DATA we sent, not the
            # send. `context_id` is strictly per-preflight-invocation, so an
            # openclaw auto-retry (which re-runs preflight but is blocked from
            # re-sending by the idempotency lock above) leaves the marker pointing
            # at a generation the context file no longer holds — an id compare then
            # reads a healthy delivery as "never delivered" (2026-08-03 hk-open +
            # hk-pm, both double-sent a deterministic fallback). The watchdog needs
            # to tell that two-minute regeneration apart from the genuinely stale
            # body of 2026-07-24, and only the source context's own timestamp can.
            context_generated_at=context_generated_at,
            market=market,
            phase=phase,
            **prior_backstop,
            **delivery_receipts.failed_wechat_body(sent_ok, message),
            **delivery_receipts.failed_wechat_failure(sent_ok, out),
            **delivery_receipts.failed_telegram_body(tg_ok, message),
        ), ensure_ascii=False))
        return True

    (sent_ok, out, _tg_ok), _ = send_under_claim(
        claim_path, send, write_receipt, receipt_label='report send marker',
        skip_if=_skip_if_delivered)
    if not sent_ok:
        print(f'warn: WeChat send failed (watchdog will retry): {(out or "")[:200]}', file=sys.stderr)
    return sent_ok, out


def maybe_commit(status, commit_msg):
    rebuild_ok, _ = rebuild_dashboard()
    publication_state = dashboard_publication_state(WS)
    if data_plane_only():
        if rebuild_ok:
            return True, 'data-plane only (dashboard=published)'
        return False, f'data-plane publication failed (dashboard={publication_state})'
    suffix = {
        'warn': ' (validation warnings)',
        'fail': ' (data only; prose rejected)',
    }.get(status, '')
    snap_date = snapshot_date_for_now()
    # logs/dashboard_build_status.json rides along: its only scheduled reader is
    # the GHA cron-health runner (fresh checkout), so it must reach origin.
    # The manifest-listed dashboard outputs are NOT staged: #314 took them out of the
    # repository, and `git add` on a gitignored path FAILS rather than skipping
    # — which would abort this commit and take portfolio.json and the snapshot
    # down with it. The rebuild above still refreshes them in the worktree; the
    # scheduled publisher puts them on the data branch within 20 minutes.
    add_args = ['add', 'portfolio.json',
                'logs/dashboard_build_status.json']
    if snap_date:
        add_args.append(f'memory/snapshots/{snap_date}.json')
    ok, _ = _git(*add_args)
    if not ok:
        return False, 'git add failed'
    commit_paths = add_args[1:]
    ok, out = _git('commit', '-m', f'{commit_msg}{suffix}', '--', *commit_paths)
    if not ok:
        # git words "nothing staged" by whatever else is dirty in the checkout
        # ("no changes added to commit" on the live host), so the index is
        # asked instead (0 = no diff), as intraday_postflight does.
        clean, _ = _git('diff', '--cached', '--quiet', '--', *commit_paths)
        if clean:
            return True, f'nothing to commit (idempotent; dashboard={publication_state})'
        return False, out[-200:]

    # Push so Pages updates; rebase+retry handles races with GH Action commits
    push_ok, push_out = push_with_rebase_retry(keep_failure_log=True)
    if push_ok:
        if rebuild_ok:
            return True, 'committed + pushed'
        return True, f'committed + pushed (dashboard={publication_state})'
    return False, (f'committed (push failed: {push_out}; '
                   f'dashboard={publication_state})')


def classify_data_plane(commit_ok, commit_msg):
    """Return an explicit publication state independent of prose validation."""
    # A failed push is read BEFORE `commit_ok`. #1457 made maybe_commit report it
    # as commit_ok=False — correct, origin did not get the data — but routing it
    # into `failed` threw away the one distinction the reader acts on: the commit
    # exists locally and the next push carries it, versus nothing was committed at
    # all and the data is gone until the next run rebuilds it. Both already grade
    # the same (neither is in {'published', 'current', 'deferred'}, so the stage is `warning`
    # and main() returns 2); only the label differs, and the label is the whole
    # point of this function. intraday_postflight.publish_data_plane reports the
    # same physical state as 'committed_local' too — one vocabulary across the
    # three harnesses.
    if 'push failed' in commit_msg:
        return 'committed_local'
    if not commit_ok:
        return 'failed'
    if 'dashboard=publish_failed' in commit_msg:
        return 'publish_failed'
    if 'dashboard=rebuild_failed' in commit_msg:
        return 'rebuild_failed'
    if 'dashboard=lock_busy' in commit_msg:
        return 'lock_busy'
    if 'dashboard=unavailable' in commit_msg:
        return 'unavailable'
    if 'push failed' in commit_msg:
        return 'committed_local'
    if 'nothing to commit' in commit_msg:
        return 'current'
    return 'published'


def _skip_delivered_slot(args, today, failure, issue):
    """A retry whose input broke after an earlier attempt delivered the slot.

    openclaw re-runs the whole turn when its post-turn summary fails, so the
    prose file may be stale or the context gone by the time the retry gets
    here. Filing that as `llm`/`postflight` failed rewrote the delivered
    attempt's stages and named the slot degraded with a fallback that never
    ran (#2961); the attempt that sent the report already recorded them.
    """
    print(f'idempotency: {args.market}-{args.phase} already delivered today — skip re-send '
          f'({failure} on this retry: {issue})', file=sys.stderr)
    result = {
        'status': 'already_delivered', 'market': args.market, 'phase': args.phase,
        'date': today, 'issues': [issue], 'wechat_prefix': '', 'wechat_sent': True,
        'send_claim': 'not-required', 'commit_ok': False,
        'commit_msg': f'skipped ({failure} on a delivered slot)',
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _portfolio_sha256(ws: Path) -> str | None:
    try:
        return hashlib.sha256(book_path(ws).read_bytes()).hexdigest()
    except OSError:
        return None


def _verified_prepublish(market: str, context_id: str) -> tuple[bool, str] | None:
    """Reuse an overlapped data-plane publish only when it matches this exact generation & book."""
    try:
        receipt_path = (
            packet_dir(TMP, market, context_id, namespace='report-packets')
            / 'prepublish.json'
        )
        if not receipt_path.is_file():
            return None
        rec = json.loads(receipt_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict):
        return None
    if rec.get('context_id') != context_id or rec.get('ok') is not True:
        return None
    expected_sha = rec.get('portfolio_sha256')
    current_sha = _portfolio_sha256(WS)
    if not expected_sha or not current_sha or expected_sha != current_sha:
        return None
    if dashboard_publication_state(WS) != 'published':
        return None
    return True, 'data-plane only (dashboard=published; overlapped)'


def _claim_packet_revision(market, context_id, text_file):
    if not text_file:
        return False
    try:
        generation = packet_dir(TMP, market, context_id, namespace='report-packets')
        if Path(text_file).resolve() != (generation / 'report-prose.md').resolve():
            return False
        (generation / 'revise').touch(exist_ok=False)
    except (ValueError, OSError):
        return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--market', choices=['hk', 'us'], required=True)
    parser.add_argument('--phase', choices=['open', 'mid', 'pm', 'close'], required=True)
    parser.add_argument('--text-file', help='briefing text file (default: stdin)')
    parser.add_argument('--data-only', action='store_true')
    parser.add_argument('--artifact-file', type=Path)
    parser.add_argument('--context-id', required=True,
                        help='context_id echoed from preflight; must equal the '
                             'context on disk. The model supplies prose only — '
                             'the harness prepends the data block.')
    parser.add_argument(
        '--authoring-mode', choices=['strict', 'narrative'], default='strict',
        help='narrative relaxes prose number/citation coverage gates')
    parser.add_argument(
        '--research-file', type=Path,
        help='agent-researched records to merge into this generation before validation')
    args = parser.parse_args(argv)
    job_name = workflow_outcomes.job_for(args.market, args.phase)
    slot = workflow_outcomes.slot_for_job(job_name)

    # Holiday/weekend gate: never send/commit on a closed market — even if the
    # model produced a report off stale data. Mirrors the preflight gate.
    session = trading_calendar.phase_session(args.market, args.phase)
    closed = trading_calendar.closed_reason(args.market, session=session)
    if closed:
        workflow_outcomes.record_stage(
            job_name, 'preflight', 'skipped', slot=slot, reason=closed
        )
        market_cn = '港股' if args.market == 'hk' else '美股'
        result = {'status': 'market_closed', 'market': args.market, 'phase': args.phase,
                  'reason': closed, 'wechat_sent': False, 'commit_ok': False,
                  'wechat_prefix': '', 'issues': [f'{market_cn}{closed}，跳过投递+commit']}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    today = trading_calendar.hkt_today().isoformat()
    report_marker = delivery_receipts.receipt_path(TMP, 'report', market=args.market,
                                                   phase=args.phase, date=today)
    # Asked before this run can send: see slot_shipped.
    shipped = slot_shipped(TMP, 'report', market=args.market, phase=args.phase, date=today)

    text, in_err = ('', None) if args.data_only else read_prose_text(args.market, args.phase, args.text_file)
    if in_err and shipped:
        return _skip_delivered_slot(args, today, 'input_error', in_err)
    if in_err:
        workflow_outcomes.record_stage(
            job_name, 'llm', 'failed', slot=slot, reason=in_err
        )
        workflow_outcomes.record_stage(
            job_name, 'postflight', 'failed', slot=slot, reason='input_error'
        )
        # Classified apart from `fail`: this is a broken caller, not a bad report.
        # Nothing is sent — a stale or missing file must never be republished —
        # and the non-zero exit keeps the run record honest (a false green here is
        # worse than a false red: it would hide a silently skipped report).
        print(f'error: {in_err}', file=sys.stderr)
        result = {
            'status': 'input_error', 'market': args.market, 'phase': args.phase,
            'issues': [in_err], 'wechat_prefix': '', 'wechat_sent': False,
            'commit_ok': False, 'commit_msg': 'skipped (input error)', 'n_chars': 0,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2

    ctx, ctx_err = load_context(args.market, args.phase, today)

    # A missing OR unusable context both mean "preflight did not produce data to
    # assemble". preflight writes a blockless sentinel on a fetch failure
    # (status=preflight_failed / market_closed) with no raw_wechat_block, title,
    # commit_msg or context_id; assembling against it would send a banner-only
    # message and then crash on ctx['commit_msg']. Reject before any send/commit,
    # non-zero, so the run record shows preflight is the breakage. (2026-07-24 review.)
    ctx_bad = ctx_err or _unusable_context(ctx)
    if ctx_bad and shipped:
        return _skip_delivered_slot(args, today, 'preflight_error', ctx_bad)
    if ctx_bad:
        workflow_outcomes.record_stage(
            job_name, 'preflight', 'failed', slot=slot, reason=ctx_bad
        )
        workflow_outcomes.record_stage(
            job_name, 'postflight', 'failed', slot=slot, reason='unusable_context'
        )
        result = {
            'status': 'preflight_error',
            'market': args.market, 'phase': args.phase, 'date': today,
            'issues': [ctx_bad],
            'wechat_prefix': '', 'wechat_sent': False,
            'commit_ok': False, 'commit_msg': 'skipped (no usable preflight context)',
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2

    if prose_claims.archive_only(ctx):
        args.data_only = True
        text = ''
    if not args.data_only and args.research_file is not None:
        try:
            ctx = research_records.merge(ctx, research_records.load(args.research_file))
        except (OSError, ValueError) as exc:
            result = {
                'status': 'input_error',
                'market': args.market, 'phase': args.phase, 'date': today,
                'issues': [f'research file unusable: {exc}'],
                'wechat_prefix': '', 'wechat_sent': False,
                'commit_ok': False, 'commit_msg': 'skipped (bad research file)',
            }
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 2

    # ── Generation gate ──────────────────────────────────────────────────────
    # The model echoes the context_id it wrote against. A mismatch means the
    # context on disk was replaced after the prose was written — exactly what
    # happened on 2026-07-24, where the agent ran preflight a second time
    # mid-turn. Assembling fresh numbers under stale prose would produce an
    # internally contradictory report that LOOKS clean, which is worse than the
    # loud banner we got, so refuse to assemble and fall back to data-only.
    stale_generation = args.context_id != ctx.get('context_id')

    # Keep the model's own text for the content rules; assemble the delivered body
    # separately. Validating the assembled body would let the prepended data block
    # satisfy the anomaly/section rules on the model's behalf. (2026-07-24 review.)
    if args.data_only and stale_generation:
        print(json.dumps({'status': 'input_error', 'issues': ['data-only generation mismatch']}))
        return 2
    if args.data_only:
        issues = ['本代作者未提供合格正文']
    elif stale_generation:
        issues = [f'context_id 不匹配: 模型基于 {args.context_id}，当前 context 是 '
                  f'{ctx.get("context_id")} — 散文与数据不同代，拒绝拼装']
    else:
        text, issues = prepare_report(
            ctx, text, WS, validator=validate,
            narrative=args.authoring_mode == 'narrative')
    status = 'fail' if stale_generation or args.data_only else categorize(issues)

    # Validation diagnostics stay in the run result and stage counters.
    # The split happens before the stage record because the ledger needs the same
    # distinction: an advisory-only slot delivers a clean report and must not be
    # filed as a degraded product (#764).
    escalating, advisories = split_advisory(issues)
    if (status == 'fail' and not args.data_only and not stale_generation and not shipped
            and _claim_packet_revision(args.market, ctx['context_id'], args.text_file)):
        print(json.dumps({
            'status': 'revise', 'context_id': ctx['context_id'], 'issues': escalating[:10],
            'revision_issues': revision_issues(escalating),
            'wechat_sent': None, 'telegram_sent': None, 'commit_ok': False,
            'instruction': '按 issues 修订同一正文一次，使用同一条 postflight 命令。未送达。',
        }, ensure_ascii=False, indent=2))
        return 0

    # What shipped, not what the checker noticed — see product_status (#1076).
    product = product_status(status, escalating)
    wechat_prefix = ''
    if status == 'fail':
        wechat_prefix = (f'🔴 Validation FAILED ({len(escalating)} issues), 仅发布数据块:\n'
                         + '\n'.join('- ' + i for i in escalating[:5])
                         + '\n\n')

    # ── Fail-closed body selection ───────────────────────────────────────────
    # A rejected report used to be delivered in full behind its banner, which is
    # how 07/22 numbers reached kcn on 2026-07-24. But silence is also wrong: a
    # market day with no message is indistinguishable from a dead cron. So a
    # failure delivers the harness-owned data block ALONE — every number in it is
    # trustworthy by construction — and drops the prose that failed validation.
    # This is the same shape report_watchdog already uses as its deterministic
    # fallback. pass/warn deliver the full body.
    if status == 'fail':
        body = assemble_message(ctx, '')
    else:
        body = text
    # Appended after validation, so the footer's numbers are never read as the
    # report's own claims. A manual/dry postflight has no live run and adds
    # nothing; the receipt on a failed send carries this exact body.
    body = checked_message(WS, ctx, body)
    body = run_usage_append(body, job=job_name)
    rendered = save_rendered(args.artifact_file, (wechat_prefix + body).strip())

    # ── Primary WeChat send (fresh token, decoupled from the cron announce) ───
    # Idempotency: this phase's marker is per market+phase+date and fires once/day,
    # so if it already shows a delivery this is an openclaw auto-retry of a run that
    # errored only in post-turn summary-gen — the report already went out. Skip the
    # re-send (watchdog still backstops a genuine miss). See already_delivered.
    delivery_state = 'failed' if status == 'fail' else 'delivered'
    # WeChat and Telegram are judged separately (2026-09-17): a prior run that
    # landed only Telegram has not delivered this slot to WeChat, so it does not
    # block — this run re-sends WeChat alone and leaves Telegram's copy be.
    blocked = already_delivered(report_marker)
    _, telegram_done = delivered_channels(report_marker)

    t_pub = time.monotonic()
    if data_plane_only():
        publication = _verified_prepublish(args.market, ctx['context_id']) or maybe_commit(
            product, ctx['commit_msg']
        )
    else:
        publication = None
    pub_s = round(time.monotonic() - t_pub, 2)
    publication_blocked = publication is not None and not publication[0]

    # One exception to the idempotency lock: the slot's only delivery so far was a
    # fail-closed data block, and this run has a report that actually validates.
    # claim_upgrade() makes it exactly one. Everything else — a second failure, a
    # retry of an already-good send — stays blocked. "Delivered so far" is either
    # channel here: the validated report supersedes the data block on both.
    upgrading = False
    if (not publication_blocked and (blocked or telegram_done) and delivery_state == 'delivered'
            and _marker_state(report_marker) == 'failed'):
        if claim_upgrade(args.market, args.phase, today):
            print(f'upgrade: {args.market}-{args.phase} superseding the fail-closed '
                  f'data block with the validated report', file=sys.stderr)
            blocked = False
            upgrading = True

    # From here the slot's stages belong to this run only if it is the one
    # delivering (or upgrading) it. A retry of a slot that already went out
    # still commits the data plane, but its verdict on its own prose is not
    # what kcn received: filed, a rejected rewrite named the delivered report
    # 「模型链失败后兜底出货」, the #2961 shape through the validation door.
    llm_status = 'success' if product == 'pass' else ('warning' if product == 'warn' else 'failed')
    llm_details = dict(context_id=ctx.get('context_id'), issue_count=len(issues),
                       escalating_count=len(escalating), advisory_count=len(advisories))
    if blocked:
        print(f'idempotency: {args.market}-{args.phase} already delivered — this attempt '
              f'({status}) files no stage over the delivered slot', file=sys.stderr)
    elif not upgrading:
        workflow_outcomes.record_stage(job_name, 'llm', llm_status, slot=slot, **llm_details)

    t_deliv = time.monotonic()
    send_claim = 'not-required'
    # True when claim_send refused this process the send right: it then holds no
    # delivery evidence and must not file a primary_delivery verdict over the
    # concurrent holder's (#1006).
    claim_declined = False
    # Why the WeChat leg did not land. Returned by `deliver_wechat` and, until
    # now, dropped by all three call sites — the same shape #1231 fixed for the
    # Telegram co-send: the field a health surface counts (`wechat_ok=false`)
    # arriving with no reason beside it, so a channel that is DOWN and one that
    # drops the occasional slot read identically.
    send_out = ''
    if blocked:
        print(f'idempotency: {args.market}-{args.phase} already delivered today — skip re-send',
              file=sys.stderr)
        wechat_sent = True
    elif publication_blocked:
        wechat_sent, send_out = False, publication[1]
    elif upgrading:
        # The upgrade is the one re-send this slot is allowed, and `claim_upgrade`
        # is already an O_EXCL one-shot — so it needs no send claim on top. Asking
        # for one would in fact deny it: the fail-closed send that ran first left
        # its own claim behind, and the upgrade would read that as a sender still
        # in flight and skip the corrected report (caught by
        # test_a_failed_slot_can_be_superseded_once_then_locks).
        send_claim = 'upgrade'
        wechat_sent, send_out = deliver_wechat(args.market, args.phase, today, wechat_prefix, body,
                                        delivery_state=delivery_state,
                                        context_id=ctx.get('context_id'),
                                        context_generated_at=ctx.get('generated_at'),
                                        upgrading=True)
    else:
        # The marker only proves a send that FINISHED. A concurrent postflight
        # that is still mid-send leaves no marker at all, so the claim is what
        # keeps the second one quiet (#508).
        claim_path = delivery_receipts.claim_path(TMP, 'report', market=args.market,
                                                  phase=args.phase, date=today)
        won, send_claim = claim_send(claim_path)
        if not won:
            print(f'concurrency: {args.market}-{args.phase} send is already claimed '
                  f'({send_claim}) — not sending a second copy; the watchdog owns this '
                  f'slot if the first one did not land', file=sys.stderr)
            log({'tag': f'{args.market}-{args.phase}', 'action': 'send-claim-declined',
                 'reason': send_claim})
            wechat_sent = False
            claim_declined = True
        else:
            wechat_sent, send_out = deliver_wechat(
                args.market, args.phase, today, wechat_prefix, body,
                                            delivery_state=delivery_state,
                                            context_id=ctx.get('context_id'),
                                            context_generated_at=ctx.get('generated_at'),
                                            claim_path=claim_path,
                                            telegram_done=telegram_done)

    # Record delivery here, not at the end of main(). Everything below — commit,
    # dashboard, data-plane publish — can take minutes, and on 2026-08-19 a 60s
    # `exec` timeout SIGTERM'd this process in exactly that gap, leaving a
    # delivered report filed as `pending` forever (#765). The send is already
    # proven at this point; nothing after it can make it less true.
    # Record the two channels separately. `channel='wechat_or_telegram'` folded
    # them into one label, which is exactly the fact needed to answer "how many
    # slots did WeChat drop this week" — a question that currently has no answer
    # because the receipts are pruned within days (#771). WeChat's `ret=-2
    # prepare failed` is a known, upstream-wontfix, periodic failure that kcn has
    # decided not to chase; that is a reason to make it countable, not invisible.
    # A declined claim process records nothing: the concurrent holder owns this
    # verdict, and a late false `failed` would stand forever because receipt
    # reconciliation only fills unknown stages (#1006).
    delivery_s = round(time.monotonic() - t_deliv, 2)
    receipt = delivery_receipts.read_receipt(report_marker)
    _, telegram_ok = delivery_receipts.channels(receipt)
    if upgrading and (receipt or {}).get('delivery_state') != 'delivered':
        telegram_ok = False
    upgrade_delivered = upgrading and (wechat_sent or telegram_ok)
    if not claim_declined and not blocked and (not upgrading or upgrade_delivered):
        if wechat_sent or telegram_ok:
            risk_notices.record(WS, ctx.get('risk_followups'), body)
        workflow_outcomes.record_primary_delivery(
            job_name,
            slot=slot,
            wechat_ok=wechat_sent,
            telegram_ok=telegram_ok,
            # Kept only on failure: a reason on a send that worked is noise.
            wechat_detail=send_out or 'no output from the transport',
            deterministic_fallback=(status == 'fail'),
            **({'report_upgrade_llm': (llm_status, llm_details)} if upgrade_delivered else {}),
        )

    commit_ok, commit_msg = publication if publication is not None else maybe_commit(product, ctx['commit_msg'])
    data_plane_status = classify_data_plane(commit_ok, commit_msg)

    delivered = 'data-block only (prose rejected)' if status == 'fail' else 'full report'
    if upgrading and not upgrade_delivered:
        delivered = 'upgrade not delivered; prior data block retained'
    result = {
        'status':        status,
        'market':        args.market,
        'phase':         args.phase,
        'date':          today,
        'mode':          'prose',
        'issues':        issues,
        'wechat_prefix': wechat_prefix,
        'wechat_sent':   wechat_sent,
        'telegram_sent': telegram_ok,
        # So a re-run that correctly declined to double-send says so in its own
        # output instead of looking like a send failure to whoever reads Step 4.
        'send_claim':    send_claim,
        'delivered':     delivered,
        'commit_ok':     commit_ok,
        'commit_msg':    commit_msg,
        'data_plane_status': data_plane_status,
        'files_checked':    rendered,
        'narrative_status': {
            'pass': 'success', 'warn': 'warning', 'fail': 'failed',
        }[product],
        'n_chars':       len(body),
        'timings_s':     {'publication_s': pub_s, 'delivery_s': delivery_s},
        **delivery_receipts.failed_wechat_failure(wechat_sent, send_out),
    }
    # Even a rejected prose report can have a successful postflight: the harness
    # deliberately delivers its deterministic data block. Preserve that degraded
    # product instead of collapsing it into the LLM's failure.
    if not blocked and not claim_declined and (not upgrading or upgrade_delivered):
        workflow_outcomes.record_stage(
            job_name,
            'postflight',
            'success'
            if product == 'pass' and data_plane_status in {'published', 'current', 'deferred'}
            else 'warning',
            slot=slot,
            finish_report_upgrade=upgrade_delivered,
            context_id=ctx.get('context_id'),
            delivered=result['delivered'],
            data_plane_status=data_plane_status,
            reason=commit_msg if data_plane_status == 'committed_local' else None,
            unpushed_commits=cron_heartbeat.unpushed_commits(refresh=not data_plane_only()),
            unpushed_oldest_h=cron_heartbeat.unpushed_oldest_hours(),
            timings_s={'publication_s': pub_s, 'delivery_s': delivery_s},
            issue_count=len(issues),
            escalating_count=len(escalating),
            advisory_count=len(advisories),
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if data_plane_status not in {'published', 'current', 'deferred'}:
        return 2
    return postflight_exit_code(product)


if __name__ == '__main__':
    sys.exit(main())
