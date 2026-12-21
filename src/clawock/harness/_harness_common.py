"""
_harness_common.py — shared helpers for brief/report/intraday harness scripts.

Extracted to avoid duplicating _git / rebuild_dashboard / push retry logic
across multiple postflight scripts. All functions accept the workspace root
as path argument or default to the resolved workspace root.
"""

from clawock.paths import data_root, portfolio_path as book_path, snapshots_dir
from clawock.safe_io import safe_write_bytes
from clawock.safe_io import to_number as _share_number
from clawock.utilities import PACKAGED_UTILITIES
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from clawock import sessions as trading_calendar
from clawock.portfolio.integrity import require_publishable_book
from clawock.portfolio.math import quote_price_is_current
from clawock.publish import store as publish_store
from clawock.publish.sidecars import GHA_DATA_FILES
from clawock.workspace import data_plane_only, without_host_paths, workspace_root

WS = workspace_root()

# Single-publisher mutex for all dashboard build outputs (Option 1, 2026-07-04).
# Shared by the host harness rebuild and publish_dashboard.sh crontab so the two
# never build/write the generated files concurrently.
DASHBOARD_PUBLISH_LOCK = '/tmp/dashboard_publish.lock'
# The publisher holds that lock for its whole tick, network publish included
# (~16s measured 2026-09-25; one slow pre-push/retry is ~60s more), while the
# build itself takes ~2s. Waiting used to share the build's 30s timeout, so a
# slow tick was recorded as a failed build (#1904). The wait is bounded on its
# own: past it the tick is stuck in its retry ladder, and waiting longer would
# eat the intraday run's whole-turn budget, which must also fit this path's own
# publish. flock exits with EX_TEMPFAIL when the wait runs out.
from clawock.run_budgets import (  # noqa: E402,F401
    DASHBOARD_LOCK_WAIT_SECONDS, DASHBOARD_BUILD_TIMEOUT_SECONDS,
    DASHBOARD_FETCH_TIMEOUT_SECONDS, DECISION_MAP_TIMEOUT_SECONDS,
    GIT_STEP_TIMEOUT_SECONDS, GHA_SYNC_TIMEOUT_SECONDS,
    SAFE_PUSH_ATTEMPTS, PREPUSH_ATTEMPT_SECONDS, PUSH_RETRY_BACKOFF_SECONDS,
    PUSH_TIMEOUT_SECONDS,
)
DASHBOARD_LOCK_BUSY_EXIT = 75

# Where rebuild_dashboard records its last outcome so the daily cron health
# check can surface silent build failures / degradations (kcn doesn't want
# per-cron alerts — see feedback_no_individual_cron_alerts).
DASHBOARD_BUILD_STATUS = 'logs/dashboard_build_status.json'


def compute_context_id(result):
    """A per-GENERATION id for a preflight output.

    The model echoes it back to postflight (`--context-id`), which refuses to
    assemble prose against a context that has since been replaced. This is the
    guard the 2026-07-24 incident needed: the agent ran preflight a SECOND time
    mid-turn, so disk held generation B while its prose described generation A —
    'one context per run' is not something the harness can assume.

    NOT a digest of the underlying data: `raw_wechat_block` embeds the fetch
    minute, so any re-run yields a fresh id even with identical portfolio numbers.
    That is the intended contract — the id pins prose to THIS exact preflight
    output, and the failure mode is always fail-safe (a mismatch drops to the
    data block, never marries fresh numbers to stale prose). The only way to get
    a rejection is for prose to carry an id from a superseded generation, which is
    exactly what we want caught. `context_id` itself is not yet in `result`.

    Shared by report_preflight (Mode 6) and intraday_preflight (Mode 7) so both
    legs pin prose the same way.
    """
    blob = json.dumps(result, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def pct(c, pc):
    """Percentage change from pc → c. Returns 0 if pc invalid."""
    if not pc:
        return 0.0
    try:
        return round((float(c) - float(pc)) / float(pc) * 100, 2)
    except Exception:
        return 0.0


def git_cmd(*args, cwd=None):
    """Run git command in workspace. Returns (success_bool, combined_output).

    Harness postflight commits are automated, so they're attributed to the bot via
    per-invocation `-c` (NOT persistent `git config`): this shows github-actions[bot]
    as author WITHOUT clobbering the local git identity that interactive Claude-Code
    sessions commit under (kcn wants those under his own name, automated under bot).
    """
    cwd = cwd or WS
    base = ['git', '-C', str(cwd)]
    if args and args[0] == 'commit':
        base += ['-c', 'user.name=github-actions[bot]',
                 '-c', 'user.email=41898282+github-actions[bot]@users.noreply.github.com']
    try:
        r = subprocess.run(base + list(args),
                           capture_output=True, text=True, timeout=GIT_STEP_TIMEOUT_SECONDS)
        return r.returncode == 0, (r.stdout + r.stderr).strip()
    except Exception as e:
        return False, str(e)


def refresh_today_snapshot(ws=None):
    """Overwrite memory/snapshots/{date}.json with current portfolio.json.

    Why: brief_preflight writes today's snapshot at 08:00 HKT before HK open,
    so today_change is stale (often negative) by the time the market closes.
    Calling this before rebuild_dashboard keeps the equity curve's last point
    in sync with the live portfolio. Non-fatal on error.

    Date selection (HKT-aware):
      - Mon-Fri:      write today when either market trades
      - Sat 00-06:    write Fri (US close at ~04:00/05:00 HKT belongs to Fri)
      - Sun / Sat 07+: skip (no market activity, would create stale snapshot)

    Returns (ok, snapshot_filename_or_message). On skip returns (False, msg)
    — caller should treat as non-fatal.

    Identical bytes are not rewritten (#1217). Nothing reads a snapshot's mtime
    — they are addressed by the date in the filename — but `rebuild_dashboard`'s
    fingerprint does, and this runs immediately before it. An unconditional
    write moved the fingerprint on every weekday postflight, which would have
    made `--skip-if-unchanged` on that path a gate that could never fire.
    """
    ws = ws or WS
    try:
        pf = book_path(ws)
        if not pf.exists():
            return False, 'portfolio.json missing'
        snapshot_date = snapshot_date_for_now()
        if snapshot_date is None:
            return False, 'skipped (markets closed)'
        snap = snapshots_dir(ws) / f'{snapshot_date}.json'
        current = pf.read_bytes()
        try:
            unchanged = snap.read_bytes() == current
        except OSError:
            unchanged = False
        if not unchanged:
            safe_write_bytes(snap, current)
        return True, snap.name
    except Exception as e:
        return False, str(e)


def snapshot_date_for_now():
    """Return the HKT snapshot date for both the writer and its git pathspec."""
    from datetime import datetime

    now = datetime.now(trading_calendar.HKT)
    day = now.date()
    if now.weekday() == 5 and now.hour < 7:
        day -= timedelta(days=1)
    if any(trading_calendar.is_trading_day(market, day) for market in ('hk', 'us')):
        return day.isoformat()
    return None


def sync_gha_data_files(ws=None):
    """Refresh workflow-owned sidecars from one committed data-plane generation."""
    ws = ws or WS
    try:
        names = {f'assets/data/{name}' for name in GHA_DATA_FILES}
        store = publish_store.GitBranchStore(ws, 'data-plane')
        written = store.fetch(
            data_root(ws), names=lambda _commit, listed: sorted(names.intersection(listed)),
            timeout=GHA_SYNC_TIMEOUT_SECONDS,
        )
        return bool(written), f'synced {len(written)}/{len(GHA_DATA_FILES)} from data-plane'
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return False, f'data-plane sidecars unavailable: {type(exc).__name__}'


def _record_dashboard_build(build_ok, publish_ok, output, ws=None, timings=None,
                            lock_busy=False, publication_trigger=None):
    """Persist build *and* publication outcomes to the dashboard status file.

    Why: report_postflight / brief_postflight call rebuild_dashboard() and discard
    the return value, so a hard crash (returncode!=0) or a silent section
    degradation (`warn:` / `⚠️` lines on stderr) would freeze the dashboard while
    commits keep flowing — invisible until someone eyeballs the live page. This
    file is the single observable surface; cron_health_check reads it at EOD so the
    failure shows up in the daily review instead of as an immediate per-cron alert.

    Non-fatal: never raises.
    """
    ws = ws or WS
    try:
        from datetime import datetime, timezone
        warn_count = sum(
            1 for ln in (output or '').splitlines()
            if 'warn:' in ln or '⚠' in ln or 'FATAL' in ln
        )
        # Counted apart from warn_count on purpose: a repaired sidecar rendered
        # its card, so the build is not degraded and must not ride the health
        # check's exit 2. But an agent that ships invalid JSON every morning is a
        # producer bug, and a repair nobody ever sees is the silent fixer this
        # was explicitly not supposed to become.
        repair_count = sum(
            1 for ln in (output or '').splitlines() if 'repair:' in ln
        )
        ok = bool(build_ok and publish_ok)
        status = {
            'checked_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'ok': ok,
            'build_ok': bool(build_ok),
            # None means publication was not attempted because the build itself
            # failed. Keeping that distinct from a rejected push makes the next
            # operator action unambiguous.
            'publish_ok': None if publish_ok is None else bool(publish_ok),
            # The build never ran: the publisher still held the lock when the
            # wait ran out. Not a build failure, and named apart from one.
            'lock_busy': bool(lock_busy),
            'publication_trigger': publication_trigger,
            'warn_count': warn_count,
            'repair_count': repair_count,
            # Git hooks and remote rules print the useful cause *before* their
            # generic "failed to push" footer. The old 500-char tail hid it.
            'tail': without_host_paths((output or '')[-4000:], ws or WS),
            # Wall-clock seconds per stage (#1217). The rebuild is the slowest
            # thing a postflight does and nothing measured it, so "the build got
            # slower" was only ever an impression. `skipped` says whether the
            # fingerprint gate fired, which is what makes the seconds readable:
            # a fast tick that skipped and a fast tick that rebuilt are not the
            # same fact.
            'timings_s': dict(timings or {}),
        }
        # Atomic (#1455). This file is the ONLY evidence cron_health_check has
        # about the data plane, and `json.loads` failing on it is graded
        # `failed` — a red line about a dashboard that may be perfectly fine.
        # It has five writers (three postflights plus the host publisher's
        # `0,20,40 * * * *` tick, and the off-host brief fallback), so two of
        # them overlapping is not exotic: a plain `write_text` truncates first
        # and writes after, and any reader in that window gets an empty or
        # half file. `os.replace` makes the worst case "old status or new
        # status", never "half a status". The module already re-exports
        # `safe_write_text` for harness scripts (below) while this write, the
        # one a gate reads, went around it.
        from clawock.safe_io import safe_write_json
        path = ws / DASHBOARD_BUILD_STATUS
        path.parent.mkdir(parents=True, exist_ok=True)
        safe_write_json(str(path), status)
        if lock_busy:
            print(f'🟠 dashboard build SKIPPED — the publisher held '
                  f'{DASHBOARD_PUBLISH_LOCK} past {DASHBOARD_LOCK_WAIT_SECONDS}s; '
                  f'recorded to {DASHBOARD_BUILD_STATUS}', file=sys.stderr)
        elif not build_ok:
            print(f'🔴 dashboard build FAILED — recorded to {DASHBOARD_BUILD_STATUS}; '
                  f'local outputs were not refreshed. tail: {(output or "")[-500:]}',
                  file=sys.stderr)
        elif not publish_ok:
            print(f'🔴 data-plane publish FAILED — recorded to '
                  f'{DASHBOARD_BUILD_STATUS}; local outputs were rebuilt but the '
                  f'public generation may be stale. tail: {(output or "")[-500:]}',
                  file=sys.stderr)
        elif warn_count:
            print(f'⚠️  build_dashboard ok but {warn_count} degraded section(s) — '
                  f'see {DASHBOARD_BUILD_STATUS}', file=sys.stderr)
        elif repair_count:
            print(f'🔧 build_dashboard ok, {repair_count} sidecar(s) needed JSON '
                  f'repair — see {DASHBOARD_BUILD_STATUS}', file=sys.stderr)
    except Exception as e:
        print(f'(could not record dashboard build status: {e})', file=sys.stderr)


def _offhost_subprocess_diagnostics(stage, result):
    # Brief Fallback captures this stream in runner temp and allowlists the
    # public artifact. The ordinary on-host paths keep their existing output.
    if os.environ.get('CLAWOCK_OFFHOST_DIAGNOSTICS') == '1':
        print(f'offhost phase {stage} exit {result.returncode}', file=sys.stderr)
        print(result.stdout + result.stderr, file=sys.stderr)


def rebuild_dashboard(ws=None, *, brief_path=None, defer=False):
    """Refresh local snapshots and publish according to the runtime layout.

    The live publisher locks the complete build and push. A validated daily
    brief joins its archive to that generation. Quiet work may defer to cron.

    Refreshes today's snapshot AND syncs GH Action-managed data files first, so
    the equity curve reflects latest portfolio state and the embedded sentiment/
    macro/news data are not 24 h stale.

    Records the outcome via _record_dashboard_build so a failure is observable in
    the daily cron health check even when callers discard the return value.

    Returns (ok, diagnostic_output). ``ok`` covers both the local build and the
    data-plane publication. A publication fault must not prevent report delivery,
    but callers must surface it as an operational failure so cron retries and
    health checks cannot turn a frozen public dashboard green.
    """
    ws = ws or WS
    timings = {}
    _t0 = time.monotonic()
    refresh_today_snapshot(ws)
    if data_plane_only():
        if defer:
            return True, 'dashboard publication deferred to the scheduled slot'
        return _publish_dashboard_now(ws, brief_path=brief_path)
    sync_gha_data_files(ws)
    timings['prepare_inputs'] = round(time.monotonic() - _t0, 3)
    try:
        # Single-publisher lock (2026-07-04): dashboard outputs now have exactly two
        # writer categories — this harness path and the scheduled
        # publish_dashboard.sh crontab. Data-scan Actions commit sidecars only;
        # the rare off-host brief fallback reuses this same harness path.
        # flock serializes the build so a harness run and
        # the publisher can't interleave writes to the same generated file.
        # --previous: all three postflights publish what they build, so they opt
        # in to restoring cards whose memory/.tmp sidecar is absent (#262 slice 2
        # made workspace-only the builder's default). This is the ONE caller
        # where the flag does something: brief-fallback.yml reaches here through
        # brief_postflight on an Actions checkout that has a brief-context but no
        # insights / intraday / sector-scan sidecars — without it those cards
        # publish blank, the 2026-06-21 regression. On the host it is a no-op.
        # The recovery source is the last PUBLISHED generation, materialised out
        # of the data branch — not this checkout's copy. On a fresh Actions
        # checkout (brief-fallback, the one caller where --previous does
        # anything) there is no copy to read: #314 took the outputs out of the
        # tree, so pointing at the worktree would resolve to nothing exactly
        # where recovery matters. Non-fatal: a missing recovery source must not
        # stop a publish, and build_dashboard reports it loudly either way (#315).
        previous = ws / '.data-plane.cache'
        _t0 = time.monotonic()
        fetched = subprocess.run(
            ['python3', str(ws / 'ops' / 'pages' / 'fetch_data_plane.py'),
             '--into', str(previous)],
            capture_output=True, text=True, timeout=DASHBOARD_FETCH_TIMEOUT_SECONDS, cwd=str(ws), check=False,
        )
        _offhost_subprocess_diagnostics('fetch_data_plane', fetched)
        timings['fetch_data_plane'] = round(time.monotonic() - _t0, 3)

        from clawock.automation import workflow_outcomes
        _t0 = time.monotonic()
        workflow_outcomes.publish()
        timings['workflow_outcomes'] = round(time.monotonic() - _t0, 3)

        _t0 = time.monotonic()
        r = subprocess.run(
            # 走本解释器的 -m 而不是 PATH 上的 console script（#918）：装在
            # 别处的入口点与这里 import 的包可能不是同一份，而缺失时的失败
            # 是安静的（FileNotFoundError 被上面的宽 except 吞掉）。
            #
            # --skip-if-unchanged (#1217): #846 added the fingerprint gate and
            # wired it into `publish_dashboard.sh` only, so this path — brief,
            # report and ~16 intraday postflights, ~19 full rebuilds a day —
            # kept parsing ~12MB of JSON and re-running settlement whether or
            # not anything had moved. It is the same gate the publisher has run
            # 72x/day since; the reason it is only safe to turn on now is that
            # the fingerprint could not see the data plane until this change,
            # and this path calls `sync_gha_data_files` immediately before the
            # build precisely because a scan may just have rewritten it.
            ['flock', '-w', str(DASHBOARD_LOCK_WAIT_SECONDS),
             '-E', str(DASHBOARD_LOCK_BUSY_EXIT), DASHBOARD_PUBLISH_LOCK,
             sys.executable, '-m', 'clawock', 'dashboard-build',
             '--previous', str(previous / 'assets' / 'data' / 'dashboard.json'),
             '--skip-if-unchanged'],
            capture_output=True, text=True, cwd=str(ws),
            timeout=DASHBOARD_LOCK_WAIT_SECONDS + DASHBOARD_BUILD_TIMEOUT_SECONDS,
        )
        _offhost_subprocess_diagnostics('dashboard_build', r)
        timings['dashboard_build'] = round(time.monotonic() - _t0, 3)
        if r.returncode == DASHBOARD_LOCK_BUSY_EXIT:
            full = r.stdout + r.stderr
            _record_dashboard_build(False, None, full, ws, timings, lock_busy=True)
            return False, full[-2000:]
        build_ok = r.returncode == 0
        publish_ok = None
        full = r.stdout + r.stderr
        # The decision map rides the same cadence but deliberately not the same
        # generation: `clawock.publish.outputs` owns the config/dashboard-outputs.json write set that
        # is swapped in atomically, and an additional file whose failure is survivable
        # does not belong inside a contract whose whole point is that all outputs
        # land or none do. It is a read-only view — a broken one costs a page,
        # not a number — so its return code is recorded and never gates the
        # publish.
        if build_ok:
            try:
                _t0 = time.monotonic()
                mapped = subprocess.run(
                    [sys.executable, '-m', 'clawock', 'decision-map'],
                    capture_output=True, text=True, timeout=DECISION_MAP_TIMEOUT_SECONDS, cwd=str(ws),
                )
                _offhost_subprocess_diagnostics('decision_map', mapped)
                timings['decision_map'] = round(time.monotonic() - _t0, 3)
                full += mapped.stdout + mapped.stderr
            except (OSError, subprocess.SubprocessError) as error:
                full += f'\ndecision-map: {error}'
        if build_ok:
            _t0 = time.monotonic()
            options = []
            if brief_path:
                options.extend(('--brief', brief_path))
            publish_ok, publish_detail = _publish_generation(ws, *options)
            timings['publish_generation'] = round(time.monotonic() - _t0, 3)
            full += publish_detail
        ok = bool(build_ok and publish_ok)
        # The gate prints this line and only this line when it fires, so the
        # seconds above are readable rather than merely small.
        timings['skipped'] = 'skipping rebuild' in full
        _record_dashboard_build(build_ok, publish_ok, full, ws, timings)
        return ok, full[-2000:]
    except Exception as e:
        _record_dashboard_build(False, None, str(e), ws, timings)
        return False, str(e)


def _publish_dashboard_now(ws, *, brief_path=None):
    command = ['bash', str(ws / 'ops' / 'publish' / 'publish_dashboard.sh'), '--immediate']
    if brief_path:
        command.extend(('--brief', brief_path))
    timeout = (DASHBOARD_LOCK_WAIT_SECONDS + DASHBOARD_FETCH_TIMEOUT_SECONDS
               + DASHBOARD_BUILD_TIMEOUT_SECONDS + DECISION_MAP_TIMEOUT_SECONDS
               + publish_store.PUBLISH_BUDGET_SECONDS + GHA_SYNC_TIMEOUT_SECONDS)
    try:
        result = subprocess.run(
            command, cwd=ws, capture_output=True, text=True, timeout=timeout,
            env={**os.environ, 'CLAWOCK_WORKSPACE': str(ws),
                 'CLAWOCK_PUBLISH_PYTHON': sys.executable},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        _record_dashboard_build(False, None, str(exc), ws)
        return False, str(exc)
    _offhost_subprocess_diagnostics('publish_dashboard', result)
    detail = (result.stdout + result.stderr).strip()[-2000:]
    if result.returncode == DASHBOARD_LOCK_BUSY_EXIT:
        _record_dashboard_build(False, None, detail, ws, lock_busy=True)
    return result.returncode == 0, detail


def recently_published_immediate_dashboard(ws, *, now=None):
    """Skip recovery when a successful message or NAV published this half-hour."""
    from datetime import timezone

    try:
        receipt = json.loads((ws / DASHBOARD_BUILD_STATUS).read_text())
        if receipt.get('publication_trigger') != 'immediate' or receipt.get('publish_ok') is not True:
            return False
        age = (now or datetime.now(timezone.utc)) - datetime.fromisoformat(receipt['checked_at'])
    except (OSError, AttributeError, KeyError, TypeError, ValueError):
        return False
    return timedelta(0) <= age < timedelta(minutes=30)


def dashboard_ready_for_backstop(ws, *, dry_run):
    """A content backstop also needs a visible data-plane generation."""
    if dry_run or not data_plane_only():
        return True
    ok, detail = rebuild_dashboard(ws)
    if not ok:
        print(f'warn: dashboard publication blocked backstop delivery: {detail}', file=sys.stderr)
    return ok


def _publish_generation(ws, *options):
    """Put the generation this rebuild just produced on the data branch.

    Here rather than in each postflight on purpose. Before #326 a postflight
    published by committing — the commit matched `pages.yml`'s `paths:` and the
    deploy followed. With the outputs untracked that path is gone, so a
    generation built by an intraday slot would sit in the worktree until the next
    scheduled tick: up to 20 minutes, on every slot, which is the opposite of
    what intraday monitoring is for (#328).

    On the shared path every generation-builder already goes through, so a fourth
    postflight gets this by construction. A hand-maintained list of callers is
    exactly what missed three postflights in #319 and had to be repaired in #322.

    Returns ``(ok, detail)``. These callers deliver reports; a publishing fault
    must not take report delivery down with it, but it is still a failed
    postflight and must be visible to cron retry/health surfaces.

    Idempotent: the store compares against what the branch actually holds, so an
    interleaved scheduled tick makes this a no-op rather than a conflict — which
    is why it does not need to hold the build lock.
    """
    try:
        r = subprocess.run(
            ['bash', str(ws / 'ops' / 'publish' / 'publish_generation.sh'), *options],
            capture_output=True, text=True,
            # DERIVED, never a round number — same rule as PUSH_TIMEOUT_SECONDS
            # below. This was a hardcoded 120s until 2026-09-07: the identical
            # number the store gives ONE git call, for a script that makes five
            # over the wire. An outer budget equal to a single inner step cannot
            # cover two of them, so a publish whose first call hung was killed
            # before the second started and the push retry ladder could never
            # run. Six intraday slots recorded `publish_failed` that day.
            #
            # The cron contract covers this chain plus the pre-delivery reserve
            # (run_budgets.py). No shell timeout wraps the postflight (#765);
            # the whole agent turn still has its own finite deadline.
            timeout=publish_store.PUBLISH_BUDGET_SECONDS, cwd=str(ws),
        )
    except Exception as e:                       # noqa: BLE001 - reported, not raised
        return False, f'\n  data-plane publish failed: {e}'
    # A failed git push ends with a generic one-line summary. The hook/remote
    # reason precedes it, so 200 characters erased the only actionable evidence
    # in the 2026-08-08 data-plane freeze (#370).
    _offhost_subprocess_diagnostics('publish_generation', r)
    tail = (r.stdout + r.stderr).strip()[-2000:]
    if r.returncode != 0:
        return False, f'\n  data-plane publish failed: {tail}'
    return True, f'\n  {tail}'


def dashboard_publication_state(ws=None):
    """Return the last explicit data-plane outcome for postflight wiring.

    Older status files only carried ``ok``; treating an old ``ok=true`` record as
    published keeps rolling upgrades compatible. New records distinguish a
    failed local build from a failed public push.
    """
    ws = ws or WS
    try:
        status = json.loads((ws / DASHBOARD_BUILD_STATUS).read_text())
    except Exception:
        return 'unavailable'
    if status.get('lock_busy') is True:
        return 'lock_busy'
    if status.get('build_ok', status.get('ok')) is not True:
        return 'rebuild_failed'
    if status.get('publish_ok', status.get('ok')) is not True:
        return 'publish_failed'
    return 'published'


# Every `git push` inside safe_push.sh re-runs `.githooks/pre-push`, and that
# hook's cost is `ops/system_check.py` — 53.9 / 56.0 / 59.7 / 61.3 s measured
# four times on the live host (2026-09-06, idle; a loaded, swapping host is
# slower). safe_push.sh pays that once per attempt, up to MAX_RETRIES=3, with a
# 3s + 6s backoff between them. So the budget this call needs is a function of
# the retry ladder, not a round number:
#
#   3 attempts x 90s + 9s of backoff = 279s
#
# The old cap was 120s, which could not cover two attempts of a hook measured at
# ~57s — i.e. the retry machinery that exists to survive a lost push race could
# never run to the end of its second attempt. Every `push failed` recorded in
# the openclaw session history (30+ occurrences to 2026-09-05) is this timeout;
# not one is a refusal by the hook. The commits then sit unpushed until some
# later push happens to win on its first attempt.
#
# No shell timeout wraps the postflight (#765), but its cron turn has a
# finite deadline. scheduling.load_contract checks that this push + rebuild
# chain and a pre-delivery reserve fit inside the declared turn limit.
# Shell publishers exec safe_push.sh without an outer cap.
# 2026-09-07: the hook's own cost is now ~9s — check_model_chain_health was
# reading the cron history one `openclaw` process per job and
# check_scripts_compile was spawning py_compile once per file. The ceiling below
# is deliberately NOT lowered to match: it is sized for a loaded, swapping host,
# and the failure it prevents (a stranded commit on a lost race) costs more than
# the seconds it reserves.


def _push_failure_detail(reason, output, keep_failure_log):
    if not keep_failure_log:
        return output.decode(errors='replace').strip()[-500:] or reason
    directory = WS / 'memory' / '.tmp'
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=directory, prefix='report-push-',
                                         suffix='.log', delete=False) as log:
            log.write(output)
        return f'{reason}，日志 {Path(log.name).relative_to(WS)}'
    except OSError as exc:
        return f'{reason}，日志写入失败 ({exc.strerror})'


def push_with_rebase_retry(remote='origin', branch='master', attempts=3, *,
                           keep_failure_log=False):
    """git push via safe_push.sh — THE single hardened push path. Returns
    (pushed_ok, last_output).

    Was a hand-rolled push/rebase loop, which silently lacked safe_push.sh's two
    hardening knobs (2026-06-10 unification):
      • `-c rebase.autoStash=true` — plain `pull --rebase` REFUSES on a dirty tree
        ("you have unstaged changes"), and a postflight tree is often dirty with
        other in-flight files (portfolio.json mid-refresh, dreaming appending
        MEMORY.md) — the exact failure that stranded commits before 2026-05-30.
      • conflict-marker gate — refuses to publish a half-merged file (the
        2026-06-03 blank-dashboard incident).
    Delegating keeps every committer's push behaviour identical, per the header
    contract in safe_push.sh. `attempts` is kept for API compat (safe_push.sh has
    its own MAX_RETRIES=3).

    The timeout is PUSH_TIMEOUT_SECONDS — derived from that retry ladder above,
    because a cap smaller than the ladder turns every lost push race into a
    stranded commit.
    """
    script = WS / 'ops' / 'publish' / 'safe_push.sh'
    try:
        r = subprocess.run(['bash', str(script), remote, branch],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=PUSH_TIMEOUT_SECONDS, cwd=str(WS))
    except subprocess.TimeoutExpired as exc:
        return False, _push_failure_detail(f'safe_push timed out after {exc.timeout}s',
                                           exc.output or b'', keep_failure_log)
    except OSError as exc:
        return False, str(exc)
    if r.returncode != 0:
        return False, _push_failure_detail(f'safe_push exit {r.returncode}', r.stdout,
                                           keep_failure_log)
    return True, r.stdout.decode(errors='replace').strip()[-500:]


# --- numeric claims -------------------------------------------------------
# Prose may quote the context; it may not compute. On 2026-07-27 the 09:30 report
# shipped "日内可能再伤 1.5-2 万 HK$" for an exposure whose actual -2% impact was
# about HK$1,000 — off by ~20x — and a "+0.3~-0.4%" range for two ETFs the context
# put at +0.3% each. Both passed every existing check, because nothing looked at a
# numeral (issue #120).
#



def safe_write_text(path, text):
    """Re-export safe_io.safe_write_text for harness scripts.

    Keeps each postflight on the package-owned atomic-write implementation.
    """
    from clawock.safe_io import safe_write_text as _swt
    _swt(str(path), text)


def account_summary_from_book(book, market, session_date):
    """Build structured account summary directly from `portfolio.json`."""
    if not isinstance(book, dict) or market not in ('hk', 'us'):
        return None
    bucket = (book.get('portfolios') or {}).get(f'{market}_stocks')
    if not isinstance(bucket, dict):
        return None
    from clawock.instruments import is_leveraged_holding
    from clawock.portfolio.math import today_pnl_for_session
    from clawock.safe_io import carried_value

    active = [h for h in (bucket.get('holdings') or [])
              if isinstance(h, dict) and (_share_number(h.get('shares', 0)) or 0) > 0]
    total_value = bucket.get('total_current_value', 0) or 0
    total_pnl = bucket.get('total_pnl') or 0
    if market == 'hk':
        total_cost = bucket.get('total_cost', 0) or 0
        pnl_pct = total_pnl / total_cost * 100 if total_cost else 0
    else:
        pnl_pct = bucket.get('total_pnl_percent') or 0
    today_pnl = today_pnl_for_session(bucket, session_date, market)
    realized = (bucket.get('realized_pnl') or 0) if market == 'us' else 0
    lev_value = sum(carried_value(h) for h in active if is_leveraged_holding(h))
    lev_pct = lev_value / total_value * 100 if total_value else 0
    loss_count = sum(1 for h in active if (h.get('pnl_percent') or 0) < 0)
    return {
        'currency': 'HKD' if market == 'hk' else 'USD',
        'today_pnl': today_pnl,
        'market_value': total_value,
        'total_pnl': total_pnl,
        'total_pnl_pct': pnl_pct,
        'realized_pnl': realized if realized else None,
        'loss_count': loss_count,
        'active_count': len(active),
        'leverage_label': '2x杠杆' if market == 'hk' else '杠杆',
        'leverage_pct': lev_pct,
    }


def run_analyze(market):
    """Refresh one market's quotes through the packaged analyzer.

    Both preflights ran a byte-identical copy of this. It is the only place the
    120s analyzer budget is written down, and two copies means two places to
    forget when it moves.
    """
    rc, stdout, stderr, _ = run_analyze_structured(market)
    return rc, stdout, stderr


def run_analyze_structured(market):
    """Refresh quotes and return `(rc, stdout, stderr, structured_payload)`."""
    module = PACKAGED_UTILITIES[f'analyze-{market}']
    payload = None
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(prefix=f'analyze-{market}-', suffix='.json', delete=False) as tf:
            tmp_path = Path(tf.name)
        r = subprocess.run(
            [sys.executable, '-m', module, '--wechat', '--md-table', '--json-out', str(tmp_path)],
            capture_output=True, text=True, timeout=120,
        )
        if r.returncode == 0 and tmp_path.exists() and tmp_path.stat().st_size > 0:
            try:
                payload = json.loads(tmp_path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                payload = None
    except subprocess.TimeoutExpired:
        return -1, '', f'{module} timeout (120s)', None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
    if r.returncode == 0:
        try:
            book = json.loads((book_path(WS)).read_bytes())
            require_publishable_book(book, workspace=WS)
        except (OSError, ValueError) as exc:
            return 2, '', str(exc), None
    return r.returncode, r.stdout, r.stderr, payload


# ── holdings md-table anomalies ───────────────────────────────────────────
# Both report_preflight and intraday_preflight parsed the same seven-column
# holdings table with the same ≥3% rule and the same ≥5% split, in two copies
# that had already drifted apart in what they emitted per row (`severity` vs
# `reason`) — and a change to the row shape would have had to be made twice
# (#918). One parser, superset row: callers keep reading the key they always
# read. The gate itself (≥3% is an anomaly, ≥5% is the severe half) is
# unchanged — this move is not the place to renegotiate it.
_ANOMALY_PCT = re.compile(r'([+\-])([\d\.]+)%')
ANOMALY_MOVE_PCT = 3.0
ANOMALY_SEVERE_PCT = 5.0


def quote_fetched_at(data_source, market, now):
    """Parse the per-holding provenance stamp written by this analysis run."""
    text = str(data_source or '')
    zone = trading_calendar.market_tz(market)
    patterns = (
        (r'([A-Z][a-z]{2} \d{1,2}, \d{4} \d{2}:\d{2}) ET\b', '%b %d, %Y %H:%M'),
        (r'([A-Z][a-z]{2} \d{1,2} \d{2}:\d{2}) HKT\b', '%b %d %H:%M'),
    )
    for pattern, fmt in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        try:
            parsed = datetime.strptime(match.group(1), fmt)
            if '%Y' not in fmt:
                parsed = parsed.replace(year=now.astimezone(zone).year)
                # A Dec quote observed just after New Year belongs to last year.
                if parsed.replace(tzinfo=zone) > now.astimezone(zone) + timedelta(days=2):
                    parsed = parsed.replace(year=parsed.year - 1)
            return parsed.replace(tzinfo=zone)
        except ValueError:
            return None
    return None


def quote_coverage(market, portfolio_path, *, now=None, started_at=None,
                   fresh_minutes=5):
    """Count holdings whose persisted provenance proves a fetch in this run.

    Rendered table rows are not evidence of freshness: the analyzer also renders
    an old portfolio value when every provider failed.  Each successful fetch
    stamps that holding's ``data_source``, so compare those stamps with the
    timezone-aware preflight time instead. Intraday and report both read it:
    the report leg once took the same table as today's with no such count
    (#2176).
    """
    now = now or datetime.now(trading_calendar.HKT)
    now = now if now.tzinfo else now.replace(tzinfo=trading_calendar.HKT)
    started_at = started_at or (now - timedelta(minutes=fresh_minutes))
    started_at = (
        started_at if started_at.tzinfo
        else started_at.replace(tzinfo=trading_calendar.HKT)
    )
    active = []
    try:
        portfolio = json.loads(Path(portfolio_path).read_text())
        leg = 'hk_stocks' if market == 'hk' else 'us_stocks'
        active = [
            row for row in portfolio.get('portfolios', {}).get(leg, {}).get('holdings', [])
            if (_share_number(row.get('shares')) or 0) > 0
        ]
    except (OSError, json.JSONDecodeError, TypeError):
        return {'refreshed': 0, 'active': 0, 'unrefreshed': []}
    refreshed = []
    unrefreshed = []
    for row in active:
        fetched_at = quote_fetched_at(row.get('data_source'), market, now)
        since_start = (
            fetched_at - started_at.astimezone(fetched_at.tzinfo)
        ).total_seconds() if fetched_at else None
        until_end = (
            now.astimezone(fetched_at.tzinfo) - fetched_at
        ).total_seconds() if fetched_at else None
        ticker = row.get('ticker')
        # US fallback can return an earlier-session print. The fetch happened,
        # but the price is not this session's. `quote_price_is_current` names
        # exactly that case: a missing prior close or a locally accumulated
        # range does not make a fresh print stale, while `quote_stale_asof`
        # (or a pre-split aggregate flag whose meaning is unknown) does.
        if (since_start is not None and since_start >= -60 and until_end >= -60
                and quote_price_is_current(row)):
            refreshed.append(ticker)
        else:
            unrefreshed.append(ticker)
    return {
        'refreshed': len(refreshed), 'active': len(active),
        'unrefreshed': [ticker for ticker in unrefreshed if ticker],
    }


def parse_holdings_rows(stdout):
    """Every row of the `--md-table` holdings block, parsed once.

    Row shape (7 cols, both markets, since 2026-05-21):
      HK: `| 00100 | 60 | 822.83 | 722.00 | +5.1% | -12.2% | -6,050 |`
      US: `| RKLB |  5 |  71.00 | 134.28 | +0.0% | +89.1% |   +316 |`
    Cell[0]=ticker, [1]=shares, [2]=cost, [3]=price, [4]=today%, [5]=pnl%,
    [6]=pnl_abs. Header / separator rows are filtered (代码 / `:---`).

    Split out of `parse_holdings_anomalies` (which now filters this) because the
    ≥3% gate is not the only question the table can answer: a plan condition
    asks whether a specific ticker crossed a specific price, and that ticker may
    be flat on the day. Same #918 rule as before — one parser, and callers pick
    the rows they want out of it.
    """
    rows = []
    for line in (stdout or '').splitlines():
        s = line.strip()
        if not s.startswith('|') or not s.endswith('|'):
            continue
        cells = [c.strip() for c in s.strip('|').split('|')]
        if len(cells) < 7:
            continue
        ticker = cells[0]
        if ticker == '代码' or ticker.startswith(':'):  # header / separator
            continue
        move = None
        match = _ANOMALY_PCT.search(cells[4])
        if match:
            sign, pct_str = match.groups()
            move = (1 if sign == '+' else -1) * float(pct_str)
        rows.append({
            'ticker': ticker,
            'price': _table_number(cells[3]),
            'move_pct': move,
        })
    return rows


def _table_number(cell):
    """A price cell as a float, or None. Thousands separators are stripped;
    anything else (a dash, an em-dash, an empty cell) is absent, not zero —
    a missing quote must never read as a price of 0 to a `price_below` gate."""
    text = re.sub(r'[,\s]', '', str(cell or ''))
    try:
        return float(text)
    except ValueError:
        return None


def parse_holdings_anomalies(stdout):
    """Rows of the `--md-table` holdings block whose day move is ≥3%."""
    anomalies = []
    for row in parse_holdings_rows(stdout):
        pct_signed = row.get('move_pct')
        if pct_signed is None:
            continue
        pct = abs(pct_signed)
        if pct < ANOMALY_MOVE_PCT:
            continue
        severe = pct >= ANOMALY_SEVERE_PCT
        anomalies.append({
            'ticker': row['ticker'],
            'move_pct': pct_signed,
            # 两个键都给：severity 是 intraday（以及下游 add_side）读的，
            # reason 是 report 的输出契约。合并时任何一边都不该丢字段。
            'severity': 'high' if severe else 'medium',
            'reason': '跳空/异动' if severe else '日内大幅波动',
        })
    return anomalies


# ── rendered signal lines ─────────────────────────────────────────────────
# One reader for both harnesses (#918). The two used to differ in a way that
# left each leg with its own blind spot:
#
#   * intraday matched whole tokens against ('ALERT','WATCH','STOP','TRIM'),
#     so it never saw the **US** renderer's label, which is `STOP-LOSS`
#     (`us_analysis.generate_signal`). Verified on the 2026-08-25 US close
#     block: two `▼ STOP-LOSS …` lines counted as zero, and `decide_alert`
#     wakes on `stop + alert`, so a US position hitting its stop line could
#     pass a slot in silence.
#   * report matched substrings (`'WATCH' in line`), which caught STOP-LOSS by
#     accident but also reads `WATCHDOG` as a WATCH signal and never counted
#     ALERT at all — the one level that outranks STOP.
#
# So: whole-token match (never a substring), against the vocabulary *both*
# renderers actually emit. Severity is the level, not the spelling.
SIGNAL_LEVELS = ('ALERT', 'WATCH', 'STOP', 'TRIM')

# Rendered word (letters only, so `✋STOP?` / `STOP?` / `STOP-LOSS` all land)
# → canonical level. HK writes `ALERT / WATCH / TRIM / STOP?`, US writes
# `WATCH / TRIM / STOP-LOSS` (plus BUY/HOLD variants, which are not risk
# signals and are deliberately absent here).
SIGNAL_WORDS = {
    'ALERT': 'ALERT',
    'WATCH': 'WATCH',
    'TRIM': 'TRIM',
    'STOP': 'STOP',
    'STOPLOSS': 'STOP',
}

_SIGNAL_SECTION = '⚠️ 信号'
_REASON_BULLETS = ('·', '•', '-')
_SECTION_ENDS = ('📉', '📰')


def read_signal_line(line):
    """`(level, ticker)` for a rendered signal line, or `(None, None)`.

    Both renderers write `<marker> <LEVEL> <ticker> | …`, so the level is one
    of the first two tokens — it never merely *appears inside* one. That
    distinction is the whole point: `WATCHDOG` contains WATCH, and a substring
    test reads that line as a signal and publishes the next word as its ticker.
    """
    tokens = (line or '').split()
    # `· …` 是渲染器给理由行用的续行标记，不是一条信号 —— 理由文案里出现
    # STOP/WATCH 这类词是正常的（「浮亏 -31.0% 警惕止损」那种），跟着数就会
    # 把一条信号数成两条。
    if tokens and tokens[0] in _REASON_BULLETS:
        return None, None
    for index, token in enumerate(tokens[:2]):
        word = re.sub(r'[^A-Z]', '', token.upper())
        level = SIGNAL_WORDS.get(word)
        if level:
            ticker = tokens[index + 1] if index + 1 < len(tokens) else None
            return level, ticker
    return None, None


def parse_signal_lines(stdout):
    """`(counts, detail)` over the rendered `⚠️ 信号` block.

    The block runs until the risk (`📉`) or news (`📰`) line. Reason lines
    inside it are indented `· …` continuations and carry no level, so they
    fall out on their own.
    """
    counts = {level.lower(): 0 for level in SIGNAL_LEVELS}
    detail = []
    in_signals = False
    for line in (stdout or '').splitlines():
        if _SIGNAL_SECTION in line or line.strip() == '信号':
            in_signals = True
            continue
        if not in_signals:
            continue
        stripped = line.strip()
        if stripped.startswith(_SECTION_ENDS):
            break
        if not stripped:
            continue
        level, ticker = read_signal_line(stripped)
        if level:
            counts[level.lower()] += 1
            detail.append({'level': level, 'line': stripped, 'ticker': ticker})
    return counts, detail
