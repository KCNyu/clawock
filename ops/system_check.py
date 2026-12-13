#!/usr/bin/env python3
"""
system_check.py — master health gate for clawock.

Run from anywhere (idempotent). Exits 0 if system is healthy enough to push.
Exits 1 on any critical failure; exits 2 on warning-only.

Used by:
  • .githooks/pre-push        (blocks bad pushes from this clone)
  • Manual: `python3 ops/system_check.py`
"""
import functools
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
# Named rather than inlined: this file sits one level below the root, so the
# usual `parents[2]` would land above it. The name is what says "checkout root"
# regardless of depth — and it is the checkout, not WS, because `clawock` ships
# in the tree this file belongs to.
_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT))
sys.path.insert(0, str(_REPO_ROOT / "src"))

# Live-box paths for the memory-index check. Still deliberately absolute and not
# derived from WS — the semantic index only ever covers the live runtime
# checkout, so an interactive worktree must judge that one, not its own copy —
# but they are the RUNTIME's layout, so the adapter owns them (#330 step 3).
# This file was the last block of sites that knew which runtime it was on, and
# it migrates last on purpose: it is what proves the earlier steps did not break
# anything. All of these are absent in CI, where the checks skip.
from clawock.providers.openclaw import (  # noqa: E402
    is_installed as openclaw_is_installed,
    read_jobs as openclaw_read_jobs,
    runtime_paths as openclaw_runtime_paths,
)
# The size report names blocks, and it must name them the way the CI gate does —
# one helper, so the two cannot describe the same payload differently.
from clawock.paths import portfolio_path, sidecar_dir  # noqa: E402
from clawock.workspace import workspace_root  # noqa: E402
from clawock.publish import dashboard as dashboard_builder  # noqa: E402

_OPENCLAW_PATHS = openclaw_runtime_paths()


def clawock_argv(*args, env=None):
    """How to spawn the packaged CLI without depending on the caller's PATH.

    The Python half of what `ops/publish/money_checker.sh` does for the two push
    gates, and it exists for the same reason they do: a job started from the
    user crontab runs with PATH=/usr/bin:/bin, and the installed console script
    lives in ~/.local/bin. A bare `clawock` there is not "the CLI is broken" —
    it is FileNotFoundError, which this file reports as CRITICAL, which blocks
    the push. On 2026-08-10 that stranded the 03:20 dreaming commit behind a
    gate that had nothing to say about it.

    Falls back to the package in this checkout, already on `sys.path` above; a
    subprocess does not inherit that, so PYTHONPATH is set explicitly. Same rule
    as the shell resolver: it is `clawock.cli` either way, never a second
    implementation.
    """
    env = dict(os.environ if env is None else env)
    exe = shutil.which('clawock')
    if exe:
        return [exe, *args], env
    src = str(_REPO_ROOT / 'src')
    existing = env.get('PYTHONPATH')
    env['PYTHONPATH'] = f'{src}{os.pathsep}{existing}' if existing else src
    return [sys.executable, '-m', 'clawock.cli', *args], env


LIVE_WORKSPACE = _OPENCLAW_PATHS.workspace
MEMORY_INDEX_DB = _OPENCLAW_PATHS.memory_index_db
OPENCLAW_CONFIG = _OPENCLAW_PATHS.config_file
# Derived, never spelled out: an absolute host path in this file is exactly the
# runtime coupling the ratchet bans, and the host tools directory belongs to
# whoever runs the check, not to this repository.
HOST_TOOLS_DIR = Path.home() / 'tools'
# The pipx-style launcher directory: every watchdog/DST entry point in
# config/cron-schedules.json starts with <home>/.local/bin/clawock-*, so an
# audit that only knows ~/tools skips exactly the commands whose silent death
# matters most (#775 class — the DST syncer died for 8 days while every
# repository-side gate stayed green).
LAUNCHER_BIN_DIR = Path.home() / '.local' / 'bin'

MEMORY_INDEX_LOG = LIVE_WORKSPACE / 'logs' / 'memory_index.log'
# Nightly reindex is 05:10 HKT; 30h lets one run slip into the next daily review
# rather than firing on the normal gap between two runs.
MEMORY_REINDEX_MAX_AGE_HOURS = 30

# Check result severity
CRITICAL = '✗ CRITICAL'
WARNING  = '⚠ WARN'
OK       = '✓ OK'


class Result:
    def __init__(self):
        self.checks = []
    def add(self, name, severity, msg=''):
        self.checks.append((name, severity, msg))
    def critical_count(self):
        return sum(1 for _, s, _ in self.checks if s == CRITICAL)
    def warn_count(self):
        return sum(1 for _, s, _ in self.checks if s == WARNING)
    def ok_count(self):
        return sum(1 for _, s, _ in self.checks if s == OK)


#: A publisher that commits every twenty minutes reaches three commits in an
#: hour, so three is "the last hour did not publish" rather than a round number.
#: The hour bound catches the quiet-session version of the same failure, where
#: one commit sits unsent all evening.
BACKLOG_WARN_COMMITS = 3
BACKLOG_WARN_HOURS = 2.0


#: How far back to look for a hop that cannot recover. Wide enough to survive a
#: quiet stretch, short enough that a fixed hop stops being reported the same day.
RUN_SCAN_LIMIT = 40

def _baseline_tracked():
    """The bootstrap set, read from the registry that already owns the root.

    This used to be a literal list living a few lines away from
    `check_root_allowlist`, which reads `config/root-allowlist.json` — two
    hand-kept lists of top-level files, nothing tying them together (#1448).
    Adding a tracked root file had to be done twice, and the two halves fail in
    opposite directions: forget the allowlist and `root ownership` goes CRITICAL
    and blocks the push (loud); forget this list and the file simply stops being
    required in every checkout (silent — the failure mode nobody sees).

    So the registry is the single source and `baseline: true` is the flag. The
    allowlist is already forced to stay complete by `git ls-files`, which is the
    property this list never had.
    """
    try:
        entries = json.loads(
            (WS / 'config' / 'root-allowlist.json').read_text())['entries']
    except Exception:
        # check_baseline_files turns the empty set into a CRITICAL with a
        # readable cause; an import-time traceback out of the pre-push hook is
        # not a better message.
        return []
    return [name for name, meta in entries.items()
            if isinstance(meta, dict) and meta.get('baseline')]


BASELINE_TRACKED = _baseline_tracked()


def check_baseline_files(r):
    """All required bootstrap + workspace files exist.

    One tier, because they now have one truth: every one of these is tracked, so
    every checkout — live workspace, agent worktree, CI runner — must have it.
    """
    required = list(BASELINE_TRACKED)
    if not required:
        r.add('baseline files', CRITICAL,
              'baseline set unreadable: config/root-allowlist.json has no '
              'entry flagged "baseline"')
        return
    missing = [f for f in required if not (WS / f).exists()]
    if missing:
        r.add('baseline files', CRITICAL, f'missing: {missing}')
    else:
        r.add('baseline files', OK, f'{len(required)} files present')


def check_root_allowlist(r):
    """Every tracked top-level path must have an explicit terminal owner."""
    contract_path = WS / 'config' / 'root-allowlist.json'
    try:
        contract = json.loads(contract_path.read_text())
        entries = contract['entries']
        if contract.get('schema_version') != 1 or not isinstance(entries, dict):
            raise ValueError('unsupported root allowlist schema')
        tracked = subprocess.run(
            ['git', 'ls-files', '-z'], cwd=str(WS), capture_output=True,
            check=True, timeout=20,
        ).stdout.decode().split('\0')
        actual = {path.split('/', 1)[0] for path in tracked if path}
    except Exception as exc:
        r.add('root ownership', CRITICAL, f'cannot read root allowlist: {exc}')
        return
    unexplained = sorted(actual - set(entries))
    missing = sorted(set(entries) - actual)
    incomplete = sorted(
        name for name, meta in entries.items()
        if not isinstance(meta, dict) or not meta.get('owner') or not meta.get('consumer')
    )
    if unexplained or missing or incomplete:
        detail = []
        if unexplained:
            detail.append('unexplained: ' + ', '.join(unexplained))
        if missing:
            detail.append('missing: ' + ', '.join(missing))
        if incomplete:
            detail.append('no owner/consumer: ' + ', '.join(incomplete))
        r.add('root ownership', CRITICAL, '; '.join(detail))
    else:
        r.add('root ownership', OK, f'{len(actual)} tracked paths explicitly owned')


def check_scripts_compile(r):
    """All Python scripts compile.

    Compiled in-process. This used to spawn `python3 -m py_compile` once per
    file — 200 interpreter startups for 10.5s of the pre-push hook's 61s, to
    do work the builtin does in milliseconds. It also left a `__pycache__` for
    every file it looked at: a check that writes into the tree it is checking.

    `compile()` raises exactly what py_compile reports (SyntaxError, and the
    null-byte/decoding errors that come with reading source), so the verdict is
    unchanged — only the process count is.
    """
    failed = []
    for pat in [
        'src/clawock/**/*.py',
        'ops/**/*.py',
    ]:
        for f in sorted(glob.glob(str(WS / pat), recursive=True)):
            try:
                compile(Path(f).read_bytes(), f, 'exec')
            except SyntaxError as e:
                failed.append(f'{Path(f).name}: line {e.lineno}: {e.msg}'[:120])
            except Exception as e:
                failed.append(f'{Path(f).name}: {type(e).__name__}: {e}'[:120])
    if failed:
        r.add('scripts compile', CRITICAL, '; '.join(failed))
    else:
        r.add('scripts compile', OK, 'all scripts compile')


def check_portfolio_schema(r):
    p = portfolio_path(workspace_root(WS))
    if not p.exists():
        r.add('portfolio.json', CRITICAL, 'missing')
        return
    try:
        d = json.loads(p.read_text())
    except Exception as e:
        r.add('portfolio.json', CRITICAL, f'parse fail: {e}')
        return
    bad = []
    if 'portfolios' not in d:
        bad.append('missing portfolios key')
    else:
        for region in ('us_stocks', 'hk_stocks'):
            if region not in d['portfolios']:
                bad.append(f'missing {region}')
                continue
            holdings = d['portfolios'][region].get('holdings')
            if not isinstance(holdings, list):
                bad.append(f'{region}.holdings not a list')
                continue
            for h in holdings:
                for f in ('ticker', 'shares', 'cost_basis'):
                    if f not in h:
                        bad.append(f'{region} holding missing {f}: {h.get("ticker")}')
    if bad:
        r.add('portfolio.json schema', CRITICAL, '; '.join(bad[:3]))
    else:
        r.add('portfolio.json schema', OK, 'valid')


def check_instrument_registry(r):
    """Canonical metadata must cover every active holding."""
    try:
        from clawock import instruments as instrument_registry
        portfolio = json.loads((portfolio_path(workspace_root(WS))).read_text())
        errors = instrument_registry.validate_active_holdings(portfolio)
    except Exception as e:
        r.add('instrument registry', CRITICAL, f'load/validate failed: {e}')
        return
    if errors:
        r.add('instrument registry', CRITICAL, '; '.join(errors[:3]))
    else:
        active = sum(
            1
            for bucket in ('us_stocks', 'hk_stocks')
            for h in portfolio['portfolios'][bucket]['holdings']
            if (h.get('shares') or 0) > 0
        )
        r.add('instrument registry', OK, f'{active} active holdings mapped')


def check_plan_json_schema(r):
    """All memory/*-plan.json must satisfy schema."""
    plans = glob.glob(str(WS / 'memory' / '*-plan.json'))
    if not plans:
        r.add('plan.json schema', OK, '0 plans yet')
        return
    bad = []
    book_warnings = []
    from clawock.decision import ledger as decision_v2
    for p in plans:
        try:
            d = json.loads(open(p).read())
        except Exception:
            bad.append(f'{Path(p).name}: parse fail'); continue
        # Historical runtime records stay intact; report their monetary drift
        # separately. The live writer validates and normalizes book totals.
        errors = decision_v2.validate_plan(d, p, check_book=False)
        book_warnings.extend(f'{Path(p).name}: {e}' for e in decision_v2.validate_plan_book(d))
        bad.extend(f'{Path(p).name}: {e}' for e in errors)
    if bad:
        r.add('plan.json schema', CRITICAL, '; '.join(bad[:3]))
    else:
        r.add('plan.json schema', OK, f'{len(plans)} plans valid')
    if book_warnings:
        r.add('historical plan book', WARNING, f'{len(book_warnings)} monetary discrepancies retained in runtime history; current cards recompute totals')


def check_dashboard_buildable(r):
    """The installed dashboard builder produces sub-200KB output.

    Builds to a TEMP file (BUILD_DASHBOARD_OUT) — this is a verification, it
    must not mutate the published assets/data/dashboard.json. Before 2026-06-10
    this check rewrote the real file in place, so every pre-push hook run left
    the working tree dirty with a fresher generated_at.
    """
    import tempfile
    out = Path(tempfile.gettempdir()) / 'system_check_dashboard.json'
    try:
        env = dict(os.environ, BUILD_DASHBOARD_OUT=str(out))
        argv, env = clawock_argv('dashboard-build', env=env)
        rr = subprocess.run(
            argv,
            capture_output=True, text=True, timeout=30, cwd=str(WS), env=env,
        )
        if rr.returncode != 0:
            r.add('dashboard.json build', CRITICAL, rr.stderr[-200:])
            return
    except Exception as e:
        r.add('dashboard.json build', CRITICAL, str(e))
        return
    if not out.exists():
        r.add('dashboard.json build', CRITICAL, 'no output file')
        return
    size = out.stat().st_size
    # MEASURED, and it corrected what used to be written here (2026-09-08). The
    # old note said "the payload only grows … warn while there is still room to
    # trim", and chose `near = 180_000` under that premise. It does not only
    # grow: over 23 consecutive host runs it ranged 182,073–200,465 bytes and
    # moved up to 13,474 between one run and the next. Two consequences the old
    # threshold could not express:
    #
    #   * 180,000 was BELOW the observed floor, so this warning fired on 23 of
    #     23 runs. A warning that is always on is not a warning; it is a line
    #     kcn scrolls past in the seven-warning list.
    #   * There is no "room to trim" window to warn inside. From an ordinary
    #     190KB run the next one can be over the cap with nothing in between.
    #
    # So the threshold is now one observed swing below the cap — it says the
    # true thing ("one ordinary day can breach from here") instead of a number
    # that is true every day. And every branch names the biggest blocks, because
    # a size with no composition cannot be acted on.
    cap = 200_000
    swing = 14_000          # ≥ the 13,474 largest observed run-to-run delta
    near = cap - swing
    try:
        detail = dashboard_builder.describe_payload_size(
            json.loads(out.read_text(encoding='utf-8')), size, cap)
    except Exception:       # noqa: BLE001 — a composition probe must not red the gate
        detail = f'{size:,} bytes'
    if size > cap:
        # Deliberately not CRITICAL: pre-push CRITICAL blocks the live host's
        # data pushes (2026-08-31 froze master for 8h), and freezing the data
        # plane over a payload that is merely too big is worse than publishing
        # it. The wording carries the urgency instead — `validate` is already red
        # at this point, which is the actionable fact.
        r.add('dashboard.json size', WARNING,
              f'OVER the {cap:,} cap — `validate` is red until this is trimmed. {detail}')
    elif size > near:
        r.add('dashboard.json size', WARNING,
              f'within one day\'s swing ({swing:,}) of the cap. {detail}')
    else:
        r.add('dashboard.json build', OK, detail)


def check_peer_map_coverage(r):
    """All active holdings should have a peer-map.json entry."""
    pf_p = portfolio_path(workspace_root(WS))
    pm_p = WS / 'memory' / 'peer-map.json'
    if not pm_p.exists():
        r.add('peer-map coverage', WARNING, 'peer-map.json missing')
        return
    try:
        pf = json.loads(pf_p.read_text())
        pm = json.loads(pm_p.read_text()).get('holdings', {})
    except Exception as e:
        r.add('peer-map coverage', CRITICAL, f'parse fail: {e}')
        return
    missing = []
    for region in ('hk_stocks', 'us_stocks'):
        for h in pf['portfolios'].get(region, {}).get('holdings', []):
            if h.get('shares', 0) > 0 and h['ticker'] not in pm:
                missing.append(h['ticker'])
    if missing:
        r.add('peer-map coverage', WARNING, f'active holdings without peers: {missing}')
    else:
        r.add('peer-map coverage', OK, 'all active holdings mapped')


def check_openclaw_doctor(r):
    """Cheap config-validity check. Full `openclaw doctor` is too slow for hooks,
    so we just re-validate the JSON config can be parsed + has expected shape."""
    config = OPENCLAW_CONFIG
    if not config.exists():
        r.add('openclaw config', WARNING, 'openclaw.json not found (skipped)')
        return
    try:
        d = json.loads(config.read_text())
    except Exception as e:
        r.add('openclaw config', CRITICAL, f'openclaw.json parse fail: {e}')
        return

    # Sanity checks
    issues = []
    if 'agents' not in d:
        issues.append('missing agents')
    if 'models' not in d or 'providers' not in d.get('models', {}):
        issues.append('missing models.providers')

    # Check primary model is in providers. Native/built-in providers (e.g.
    # claude-cli, registered by openclaw itself reusing ~/.claude login) never
    # appear in the user's models.providers block, so exempt them — otherwise
    # switching the direct-chat backend to claude-cli (2026-06-12) false-positives
    # as "not configured" and blocks every push.
    NATIVE_PROVIDERS = {'claude-cli'}
    primary = d.get('agents', {}).get('defaults', {}).get('model', {}).get('primary', '')
    if primary and '/' in primary:
        prov_name = primary.split('/')[0]
        if prov_name not in d['models']['providers'] and prov_name not in NATIVE_PROVIDERS:
            issues.append(f'primary provider "{prov_name}" not configured')

    # Check meta
    if 'meta' not in d:
        issues.append('missing meta block')

    if issues:
        r.add('openclaw config', CRITICAL, '; '.join(issues))
    else:
        r.add('openclaw config', OK, f'valid; primary={primary}')


def check_decision_ledger(r):
    """V2 decision ledger is parseable, unique and schema-valid."""
    p = WS / 'memory' / 'decisions.jsonl'
    if not p.exists():
        r.add('decisions.jsonl', OK, 'no ledger yet (first runs)')
        return
    try:
        from clawock.decision import ledger as decision_v2
        rows = decision_v2.load_decisions(p)
    except Exception as e:
        r.add('decisions.jsonl', CRITICAL, f'parse fail: {e}')
        return
    errors = []
    seen = set()
    for row in rows:
        errors.extend(decision_v2.validate_decision(row))
        did = row.get('decision_id')
        if did in seen: errors.append(f'duplicate decision_id {did}')
        seen.add(did)
    if errors:
        r.add('decisions.jsonl', CRITICAL, '; '.join(errors[:3]))
    else:
        r.add('decisions.jsonl', OK, f'{len(rows)} decisions · {len({x.get("episode_id") for x in rows})} episodes')


@functools.lru_cache(maxsize=1)
def _cron_listing():
    """The cron schedule, read once for the whole run.

    Two checks need it — `check_cron_paths_exist` for the payload contract and
    `check_context_capability` for per-job prompt-report coverage — and each was
    reading it for itself: two identical `openclaw cron list --json` spawns,
    3.28s and 3.11s measured inside a 10.3s run, inside `.githooks/pre-push`,
    once per push attempt.

    One read is also the more correct read. Two checks in the same report
    disagreeing about which jobs exist would be a defect, and a schedule cannot
    meaningfully change inside the ten seconds this process lives.

    Returns `(read, error)` so each caller keeps the wording it already had for
    a schedule it could not read. `main()` clears it, so a long-lived caller
    (the tests) never inherits another run's snapshot.
    """
    try:
        return openclaw_read_jobs(), None
    except Exception as error:  # noqa: BLE001 — each caller reports its own way
        return None, error


def _cron_coverage_blind():
    """Why per-job coverage could not be counted this run, or None.

    The per-job evidence view cannot distinguish full coverage from an unreadable
    schedule by itself; these are different answers. The check's own header states that rule for
    sessions ("nothing to check" and "the thing I check stopped being produced"
    are not the same answer); the schedule it counts coverage against was the
    half still merging them, so a run that checked no job at all looked exactly
    like a run in which every job was fine.

    Silent where there is genuinely nothing to be blind about: a machine with no
    openclaw (a CI runner, an agent worktree) has no schedule to fail to read.
    """
    listing, error = _cron_listing()
    if error is None and listing is not None and listing.source == 'cli':
        return None
    if not openclaw_is_installed():
        return None
    source = 'unreadable' if listing is None else listing.source
    return (f'the cron schedule came back {source}'
            + (f' ({error})' if error is not None else ''))


def _session_context_evidence(sessions):
    """`{job_id: (kind, skill_count)}` — how much of a run this store can prove.

    Three kinds, and keeping them apart is the point:

      'report'      a `systemPromptReport` — files, tools and skills all checkable
      'skills_only' no report, but a `skillsSnapshot` the runtime did write
      'none'        nothing at all

    2026-09-08: of the twelve cron sessions on this host, ELEVEN carried a
    report and one — `Memory Dreaming Promotion` — carried `skillsSnapshot`,
    `systemSent` and `contextTokens` but no report. The coverage check read only
    the report, so it called that job invisible and said so on 31 of 32 runs.
    Two things were wrong with that, in opposite directions:

      * it is noise. A warning that is always on is not a warning (the same
        pathology as the 180,000 dashboard threshold, #1399), and it will be
        scrolled past on the day it means something.
      * it is ALSO too weak. The store does hold this job's realized skill list,
        so a run that came out with zero skills is detectable today — and the
        gate, having declared the job unseeable, does not look.

    `verify_prompt_report` already models the answer one level down: a check it
    cannot make is reported in `unverified`, never as passed. This is the same
    idiom one level up — verify the dimension the evidence covers, and NAME the
    ones it does not, instead of collapsing the job to "unseen".
    """
    out = {}
    for key, entry in (sessions or {}).items():
        if ':cron:' not in key or not isinstance(entry, dict):
            continue
        job_id = key.split(':cron:', 1)[1].split(':')[0]
        if isinstance(entry.get('systemPromptReport'), dict):
            out[job_id] = ('report', 0)
            continue
        snapshot = entry.get('skillsSnapshot')
        skills = (snapshot or {}).get('skills') if isinstance(snapshot, dict) else None
        if isinstance(skills, list):
            out[job_id] = ('skills_only', len(skills))
        else:
            out[job_id] = ('none', 0)
    return out


def cron_jobs_by_context_evidence(sessions, listing):
    """Split the enabled jobs the coverage check names into what it can prove.

    Returns `(blind, narrowed, skills_only)` — jobs with no evidence at all,
    jobs whose only evidence says the skill list came out EMPTY, and jobs whose
    skills check out with the remaining dimensions unverified.
    """
    evidence = _session_context_evidence(sessions)
    blind, narrowed, skills_only = [], [], []
    for job in (getattr(listing, 'entries', None) or []):
        if not job.get('enabled'):
            continue
        # Command payloads never run an agent turn, so they have no prompt
        # report or skills snapshot to verify. That is the payload's shape,
        # not a narrowed-context finding.
        if (job.get('payload') or {}).get('kind') == 'command':
            continue
        name = str(job.get('name') or job.get('id'))[:28]
        kind, count = evidence.get(str(job.get('id')), ('none', 0))
        if kind == 'report':
            continue
        state = job.get('state') if isinstance(job.get('state'), dict) else {}
        if job.get('status') == 'running' or state.get('runningAtMs') is not None:
            continue
        last_status = str(
            state.get('lastStatus') or state.get('lastRunStatus') or '').lower()
        if last_status in {
                'error', 'failed', 'failure', 'timeout', 'timed_out',
                'cancelled', 'canceled', 'skipped'}:
            continue
        if kind == 'none':
            blind.append(name)
        elif count == 0:
            narrowed.append(name)
        else:
            skills_only.append(f'{name} ({count} skills)')
    return sorted(blind), sorted(narrowed), sorted(skills_only)


def check_context_capability(r):
    """A run that came out with no skills or no tools has to fail somewhere.

    `clawock context audit` answers a different question — it verifies the
    workspace has the documents and capability roots — so a loss that happens
    at *assembly* time leaves it green. That is the exact failure #380 exists to
    prevent, and until this check existed nothing looked at a realized run.

    Warning rather than critical on purpose: a narrowed context is visible in
    the daily health output, but it says nothing about whether the book
    reconciles, and this gate blocks pre-push.
    """
    from clawock.context.assembly import verify_prompt_report

    store = _OPENCLAW_PATHS.sessions_dir / 'sessions.json'
    if not store.exists():
        r.add('context capability', OK, 'no runtime session store (skipped)')
        return
    try:
        sessions = json.loads(store.read_text())
    except Exception as e:
        r.add('context capability', WARNING, f'session store unreadable: {e}')
        return

    newest, profiles_seen = {}, set()
    for key, entry in (sessions or {}).items():
        if not isinstance(entry, dict):
            continue
        profile = 'isolated-cron' if ':cron:' in key else 'interactive'
        profiles_seen.add(profile)
        report = entry.get('systemPromptReport')
        if not isinstance(report, dict):
            continue
        try:
            stamp = int(entry.get('updatedAt') or entry.get('lastInteractionAt') or 0)
        except (TypeError, ValueError):
            stamp = 0
        if stamp >= newest.get(profile, (-1,))[0]:
            newest[profile] = (stamp, key, report)

    # "Nothing to check" and "the thing I check stopped being produced" are not
    # the same answer, and merging them is how this gate would go quiet without
    # going red — the exact silent capability loss #380 exists to prevent, and
    # the same shape as #452/#453/#460.
    #
    # A workspace with no sessions at all is a foreign or fresh machine and has
    # nothing to say. A profile that HAS sessions but carries no prompt report
    # anywhere is different: the runtime used to record what this gate reads and
    # has stopped, so every later run goes unverified behind a green check.
    # Coverage is counted against the jobs that are actually scheduled, not
    # against whatever sessions happen to exist. Nine healthy cron reports
    # otherwise average away a tenth enabled job that produces none — the gate
    # reads OK while one live job is unverifiable (#473). Names, not a count, so
    # the finding says which job to go look at.
    coverage_blind = _cron_coverage_blind()
    if coverage_blind:
        # Not a finding about the jobs — a finding about this gate. A run that
        # could not read the schedule has checked no job at all, and saying
        # nothing there is the same silence the paragraph above refuses.
        r.add('context capability', WARNING,
              f'per-job prompt-report coverage was not checked: '
              f'{coverage_blind}, so a job producing no report would not be '
              f'named by this run')
    listing, _listing_error = _cron_listing()
    blind, narrowed, skills_only = cron_jobs_by_context_evidence(sessions, listing)
    # Three answers, because they call for three different actions — and because
    # collapsing them into one is what made this line fire on 31 of 32 runs
    # while checking nothing (2026-09-08).
    if narrowed:
        # The one that is a real finding about a RUN: the store holds this job's
        # realized skill list and the list is empty. Under the old shape the job
        # was declared unseeable and this went unnoticed.
        r.add('context capability', WARNING,
              f'{", ".join(narrowed)}: the run recorded an EMPTY skill list — '
              f'context came out narrowed')
    if blind:
        r.add('context capability', WARNING,
              f'{len(blind)} enabled cron job(s) record nothing this gate can '
              f'read — no prompt report and no skills snapshot: '
              f'{", ".join(blind)}')
    if skills_only:
        # Named, never silent (#473: nine healthy jobs must not average away a
        # tenth). But named with what IS proven, and OK rather than WARNING:
        # the skills dimension checks out; files and tools are unverified, which
        # is the same distinction `verify_prompt_report` draws with `unverified`.
        r.add('context capability', OK,
              f'skills verified, files/tools unverified (no prompt report): '
              f'{", ".join(skills_only)}')

    silent = sorted(profiles_seen - set(newest))
    if silent:
        r.add('context capability', WARNING,
              f'{", ".join(silent)}: sessions exist but none carries a prompt '
              f'report — the runtime stopped recording what this gate reads, so '
              f'a narrowed context would now pass unseen')
        return
    if not newest:
        r.add('context capability', OK, 'no sessions recorded yet')
        return

    failures, checked = [], []
    for profile, (_stamp, key, report) in sorted(newest.items()):
        try:
            result = verify_prompt_report(report, profile=profile)
        except ValueError as e:
            failures.append(f'{profile}: unreadable report ({e})')
            continue
        failed = [name for name, ok in result['checks'].items() if ok is False]
        if failed:
            failures.append(f'{profile} {key[-24:]}: {", ".join(failed)}')
        else:
            seen = result['observed']
            checked.append(
                f'{profile} {len(seen["files"])}f/{seen["skills"]}s/{seen["tools"]}t')
    if failures:
        r.add('context capability', WARNING, '; '.join(failures))
    else:
        r.add('context capability', OK, ' · '.join(checked))


def check_cron_paths_exist(r):
    """Live cron schedules match the tracked contract and payload scripts exist.

    6.1 migrated cron storage from cron/jobs.json into state/openclaw.sqlite, so
    direct file reads silently return nothing. Read through the core runtime
    provider: CLI first, then the live SQLite DB read-only, with pre-migration
    files kept only as an explicitly rejected last-resort fossil.
    """
    cron_read, error = _cron_listing()
    if error is not None or cron_read is None:
        r.add('cron paths', WARNING, f'cron jobs unreadable: {error}')
        return
    jobs = cron_read.entries
    if not jobs:
        if not openclaw_is_installed():
            # CI runner / dev clone without the openclaw install — nothing to check.
            r.add('cron paths', OK, 'skipped (no openclaw CLI on this host)')
        else:
            r.add('cron paths', WARNING, 'openclaw CLI returned 0 cron jobs (storage regression? run doctor --fix)')
        return
    if cron_read.source == 'fossil':
        # Both live sources were unreadable and the provider served a pre-6.1
        # fossil that is STALE for model/delivery/message. Refuse validation:
        # passing or failing the payload contract against this view is a lie.
        r.add('cron runtime contract', CRITICAL,
              'live CLI + SQLite unreadable — jobs came from a stale pre-6.1 fossil; '
              'contract validation refused')
        return

    try:
        from clawock.scheduling import (  # type: ignore
            load_contract, next_us_dst_transition, us_season,
            validate_live_jobs, validate_watchdogs,
        )
        contract = load_contract()
        errors = validate_live_jobs(contract, jobs)
        if errors:
            # Naming the fix in the message is not decoration: on 2026-08-31
            # this exact CRITICAL blocked every master push for eight hours,
            # and the reconciler that repairs it in one command
            # (`sync_cron_payloads.py`) had to be found by reading the tree.
            r.add('cron runtime contract', CRITICAL,
                  '; '.join(errors[:8])
                  + '  → fix: python3 ops/host/sync_cron_payloads.py --apply')
        else:
            transition = next_us_dst_transition()
            next_label = transition.date().isoformat() if transition else 'unknown'
            r.add('cron runtime contract', OK,
                  f'{len(jobs)} jobs · schedule+payload match · US={us_season()} next={next_label}')
        crontab = subprocess.run(
            ['crontab', '-l'], capture_output=True, text=True, timeout=10,
        )
        if crontab.returncode != 0:
            r.add('watchdog cron contract', CRITICAL, 'crontab -l failed')
        else:
            watchdog_errors = validate_watchdogs(contract, crontab.stdout)
            if watchdog_errors:
                r.add('watchdog cron contract', CRITICAL, '; '.join(watchdog_errors[:8]))
            else:
                n_watchdogs = sum(
                    bool(job.get('watchdog')) + len(job.get('extra_watchdogs') or [])
                    for job in contract['jobs']
                )
                r.add('watchdog cron contract', OK,
                      f'{n_watchdogs} watchdogs + daily DST sync match tracked config')
    except Exception as e:
        r.add('cron runtime contract', CRITICAL, f'cannot validate: {e}')

    refs, missing = _cron_payload_path_audit(jobs)
    if missing:
        r.add('cron paths', CRITICAL, f'missing: {missing}')
    else:
        r.add('cron paths', OK, f'{len(jobs)} jobs · {len(refs)} referenced paths present')


def _cron_payload_path_audit(jobs, roots=None):
    """(checked, missing) — paths under the host roots that live cron payloads name.

    This used to grep only `<workspace>/scripts/*.py`, a directory retired in
    #429, so it judged 0 paths on every clean host while printing OK (#2225).
    Today the payloads name the skills they load and the launcher. Roots are
    derived like `_host_crontab_target_audit`'s. `memory/` under the workspace
    is excluded: those are the slot's own outputs (`memory/.tmp/
    report-prose-*.md`), which do not exist until the run writes them.
    """
    roots = [Path(root) for root in (roots or (LIVE_WORKSPACE, LAUNCHER_BIN_DIR,
                                                HOST_TOOLS_DIR))]
    pattern = re.compile('(?:' + '|'.join(re.escape(str(root)) for root in roots)
                         + r')/[^\s`"\'),;|，。）]+')
    refs = set()
    for job in jobs:
        msg = ((job.get('payload') or {}).get('message')) or job.get('message') or ''
        for raw in pattern.findall(msg):
            path = Path(raw.rstrip('.:'))
            if any(path.is_relative_to(root / 'memory') for root in roots):
                continue
            refs.add(str(path))
    return sorted(refs), [path for path in sorted(refs) if not os.path.exists(path)]


def _host_crontab_target_audit(crontab_text):
    """(rows, missing) — absolute host crontab command paths that do not exist.

    A cron line whose script was deleted still fires on schedule and fails only
    inside cron's own mail, which nobody reads — the #592 cleanup deleted
    `indexnow_submit.py` and `rick_broadcast_nostr.sh` while the host crontab
    kept scheduling them (#663). Every absolute path in the command part that
    sits under the live workspace or the host tools directory must therefore
    resolve, or the line is a silent no-op.

    Both roots are derived, not spelled out: the workspace comes from the
    provider adapter and the tools directory from the operator's home, so this
    file stays free of the host-path coupling the ratchet bans. Tokens are read
    until the first shell operator (`>`, `|`, `;`): a redirect target like
    `>> logs/watchdog.cron.log` is created by cron, so a not-yet-written log is
    not a missing file.
    """
    import re
    import shlex

    from clawock.scheduling import parse_crontab_lines

    missing = []
    rows = parse_crontab_lines(crontab_text)
    for row in rows:
        for token in shlex.split(row['command']):
            if '=' in token:  # env assignment prefixing the command (PATH=…)
                continue
            if re.search(r'[>|;]', token):
                break
            if not token.startswith('/'):
                continue
            target = Path(token)
            if not any(target.is_relative_to(root)
                       for root in (LIVE_WORKSPACE, HOST_TOOLS_DIR,
                                    LAUNCHER_BIN_DIR)):
                continue
            if not os.path.exists(target):
                missing.append(token)
    return rows, missing


def check_host_crontab_targets(r):
    """Host crontab lines must not point at files that no longer exist.

    Skip-safe by design: CI runners and fresh hosts have no crontab, and an
    unreadable or empty one is not a finding. The check exists because deleting
    an ops script without touching the host crontab turns the scheduled line
    into a silent no-op that no repository-side gate can see (#663).
    """
    try:
        out = subprocess.run(
            ['crontab', '-l'], capture_output=True, text=True, timeout=10,
        )
    except Exception:
        return  # no crontab on this host — nothing to check
    if out.returncode != 0 or not out.stdout.strip():
        return
    rows, missing = _host_crontab_target_audit(out.stdout)
    if missing:
        for path in missing:
            r.add('host crontab targets', CRITICAL,
                  f'crontab points at missing file: {path}')
    else:
        r.add('host crontab targets', OK, f'{len(rows)} lines · no missing targets')


# A cron job that dies writes its traceback to the log the crontab line
# redirects into, and its exit code into cron's mail — which this host has no
# MTA for. Both are unread, so "crashes on every run" is as invisible as the
# deleted-script case #663 already gates. These are the shapes a crashed run
# leaves at the end of such a log.
HOST_CRON_LOG_CRASH_MARKERS = (
    re.compile(r'^Traceback \(most recent call last\):'),
    re.compile(r'^[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Interrupt)\b'),
    re.compile(r'command not found'),
    re.compile(r'No such file or directory'),
    re.compile(r'Permission denied'),
)
# Only the tail is read: these logs are append-only for months (the dashboard
# publisher's is already several MB) and the question is about the last run.
HOST_CRON_LOG_TAIL_BYTES = 8192


def _host_cron_log_targets(crontab_text):
    """Log files the host crontab appends job output into, under the workspace.

    Derived from the crontab rather than listed here, for the same reason
    `_host_crontab_target_audit` derives its roots: an absolute host path in
    this file is the coupling the ratchet bans, and the set of host jobs is the
    operator's, not this repository's.
    """
    from clawock.scheduling import parse_crontab_lines

    targets = set()
    for row in parse_crontab_lines(crontab_text):
        for match in re.finditer(r'>>?\s*(\S+)', row['command']):
            target = Path(match.group(1))
            if target.is_absolute() and target.is_relative_to(LIVE_WORKSPACE):
                targets.add(target)
    return targets


def _last_meaningful_line(path):
    """The final non-blank line of a file's tail, or None."""
    with path.open('rb') as fh:
        try:
            fh.seek(-HOST_CRON_LOG_TAIL_BYTES, os.SEEK_END)
        except OSError:
            fh.seek(0)
        tail = fh.read().decode('utf-8', 'replace')
    lines = [line.strip() for line in tail.splitlines() if line.strip()]
    return lines[-1] if lines else None



def check_master_ci_conclusion(r):
    """Is master itself red right now? (#1425 fallout.)

    The fact, the incident it exists for, and why `unknown` is not `red` all
    live in `ops/ci/master_ci_state`, which `cron-health.yml` reads once a day
    through its CLI. One module, two readers, so the daily gate and this hook
    cannot drift into disagreeing about the same fact.

    What is local to this reader:

    * **Only on master, only outside Actions.** A task branch has its own PR to
      read, and judging the runs from inside one is circular.
    * **WARN, never CRITICAL** — identical reasoning to `check_publish_backlog`
      below: this runs inside `pre-push`, and a CRITICAL would refuse the very
      push that carries the fix.
    * **`unknown` is silence.** A dropped connection says nothing about master,
      and a line that cried red on one would teach its reader to skip it.
    """
    if os.environ.get('GITHUB_ACTIONS'):
        return
    try:
        branch = subprocess.run(
            ['git', 'rev-parse', '--abbrev-ref', 'HEAD'],
            capture_output=True, text=True, timeout=10)
        if branch.returncode != 0 or branch.stdout.strip() != 'master':
            return
        sys.path.insert(0, str(_REPO_ROOT / 'ops' / 'ci'))
        import master_ci_state  # noqa: PLC0415 - lazily, like cron_runs below
        state = master_ci_state.read_state()
    except Exception:
        return
    if state.state == 'green':
        r.add('master CI', OK, state.summary())
    elif state.state == 'red':
        r.add('master CI', WARNING, state.summary())


def check_publish_backlog(r):
    """Commits that were made and never left the machine.

    #1241 is the case this exists for. On 2026-08-31 a CRITICAL from
    `cron runtime contract` made `.githooks/pre-push` refuse every push to
    master. The publisher kept committing on schedule, the `data-plane` branch
    kept publishing successfully, the dashboard looked completely alive — and
    six commits sat unpushed for **eight hours** with nothing measuring it. It
    was found because someone asked whether the checkout was clean.

    What makes it findable now is that the backlog is a *state*, not an event.
    An event ("push failed") can be missed if nobody reads the line it was
    written on, and that is exactly what happened: the refusal went to the
    stderr of a cron step. A state is still true on the next run, and this
    reports it every twenty minutes for as long as it lasts.

    **WARN, never CRITICAL, and not by timidity.** This check runs inside the
    pre-push hook, so a CRITICAL here would refuse the very push that clears the
    backlog — the measurement would become the thing keeping the number up.
    Same reasoning as `check_host_cron_logs` above, one step more literal.

    No network: `origin/master` is read at whatever the last fetch left it,
    which for the publisher is seconds ago because `safe_push.sh` fetches before
    it pushes. A stale ref can only *under*-report, and under-reporting a
    backlog is the safe direction for a check that must not block.
    """
    if os.environ.get('GITHUB_ACTIONS'):
        return  # a PR checkout's distance from origin/master is not a backlog
    try:
        branch = subprocess.run(
            ['git', 'rev-parse', '--abbrev-ref', 'HEAD'],
            capture_output=True, text=True, timeout=10)
        if branch.returncode != 0 or branch.stdout.strip() != 'master':
            return  # only the live checkout publishes from master
        ahead = subprocess.run(
            ['git', 'rev-list', '--count', 'origin/master..HEAD'],
            capture_output=True, text=True, timeout=10)
        if ahead.returncode != 0:
            return  # no origin/master ref here — a fresh clone or a worktree
        count = int((ahead.stdout or '0').strip() or 0)
    except Exception:
        return
    if not count:
        r.add('publish backlog', OK, 'nothing unpushed')
        return
    # TWO BUGS IN ONE LINE, both making `hours` read ~0 forever (2026-09-08):
    #
    #   * `git log -1` returns the NEWEST commit — the log is newest-first — so
    #     a variable named `oldest` held the most recent one. Measured on this
    #     repo over five commits: `-1` answered 00:42:36 while the true oldest
    #     was 23:52:35, a 50-minute error on a 50-minute backlog.
    #   * `%ct` is the COMMITTER date, and `push_with_rebase_retry` rebases —
    #     every retry rewrites it to now. `%at` (author date) survives a rebase,
    #     and "how long has this been stranded" is a question about when the
    #     work was made, not about when git last touched it.
    #
    # Consequence: `hours >= BACKLOG_WARN_HOURS` never fired. Every one of the
    # eight backlog warnings in the host's history reads `oldest 0.0h`, and the
    # check escalated on `count` alone. The incident this half exists for is the
    # opposite shape — 2026-08-31, a SMALL number of commits stranded for EIGHT
    # hours behind a pre-push refusal — and it would have been reported at 0.0h.
    oldest = subprocess.run(
        ['git', 'log', '--format=%at', 'origin/master..HEAD'],
        capture_output=True, text=True, timeout=10)
    hours = None
    try:
        # Last line, because the log is newest-first.
        stamps = [int(line) for line in oldest.stdout.split() if line.strip()]
        hours = (time.time() - min(stamps)) / 3600
    except Exception:
        pass
    age = f'{hours:.1f}h' if hours is not None else 'unknown age'
    detail = f'{count} commit(s) unpushed, oldest {age}'
    if count >= BACKLOG_WARN_COMMITS or (hours is not None and hours >= BACKLOG_WARN_HOURS):
        r.add('publish backlog', WARNING,
              f'{detail} — the desk is committing but not publishing; '
              f'the push did not land: refused by pre-push, or cut off '
              f'before it finished')
    else:
        r.add('publish backlog', OK, detail)


def check_fallback_chain_shape(r):
    """How many independent legs the scheduled model chain actually has.

    #1242. `check_model_chain_health` below answers "is a hop dead"; this one
    answers the question that was never asked anywhere: **how long is the chain
    when you stop counting hops and start counting the things that can fail
    independently.** A chain of three hops behind one account is one hop with
    two extra round trips, and it reads as three everywhere — in the contract,
    in the error string (`All models failed (3)`), and in the run table.

    The number that matters is not the hop count but the count of distinct
    credentials behind it, because a rate limit, an expired key and an empty
    balance all hit every hop that shares the credential at the same instant.
    `minimax` and `minimax-2` are two providers in the contract and one API key
    in `openclaw.json`; that is the fact this check exists to say out loud.

    Off the live box there is no `openclaw.json`, so credentials cannot be
    counted and the check reports what the contract alone can prove.
    """
    contract = WS / 'config' / 'cron-schedules.json'
    try:
        from clawock.scheduling import resolve_model_chains
        profiles = json.loads(contract.read_text()).get('payload_profiles') or {}
        resolve_model_chains(profiles, WS)  # profiles name a chain in config/models.toml
    except Exception as e:  # noqa: BLE001
        r.add('fallback chain', CRITICAL, f'cannot read cron contract: {e}')
        return
    rotations = {}
    for name, profile in sorted(profiles.items()):
        fallbacks = profile.get('fallbacks')
        if not fallbacks:
            continue  # a single-model profile declares no chain to measure
        rotations.setdefault(tuple([profile.get('model'), *fallbacks]), []).append(name)
    if not rotations:
        r.add('fallback chain', OK, 'no profile declares a fallback chain')
        return

    keys = _provider_api_keys()
    worst = None
    for rotation, names in sorted(rotations.items(), key=lambda kv: kv[1]):
        providers = {hop.split('/')[0] for hop in rotation}
        # An unknown provider is counted as its own credential rather than
        # folded in with the others: guessing the optimistic direction here
        # would be the exact overcount this check exists to prevent.
        creds = {keys.get(p, f'unknown:{p}') for p in providers} if keys else None
        legs = len(creds) if creds is not None else len(providers)
        unit = 'credential' if creds is not None else 'provider'
        detail = (f'{"/".join(names)}: {len(rotation)} hops · '
                  f'{legs} independent {unit}{"s" if legs != 1 else ""} '
                  f'({" → ".join(rotation)})')
        if worst is None or legs < worst[0]:
            worst = (legs, unit, detail)
    legs, unit, detail = worst
    if legs < 2:
        r.add('fallback chain', WARNING,
              f'{detail} — every hop fails together; the chain is one leg long')
    else:
        r.add('fallback chain', OK, detail)


# The oldest Codex runtime whose model catalogue carries gpt-6-sol / gpt-6-luna.
# The catalogue is sent by the server per client version, so the plugin's pinned
# npm version decides it: on this host 2026-09-23, 0.144.3 (what
# @openclaw/codex@2026.7.1-1 pins) listed only the gpt-5.6 family and 0.155.1
# added gpt-6-sol/luna. A `gpt-6` hop on an older runtime is `Unknown model`.
CODEX_GPT6_MIN_RUNTIME = (0, 155, 1)
CODEX_PLUGIN_PROJECTS = _OPENCLAW_PATHS.home / 'npm' / 'projects'


def _codex_runtime_versions():
    """Plugin project name → the Codex runtime version its layout declares.

    Read from the platform layout's `codex-package.json` rather than by running
    `codex --version`: this check runs in the pre-push hook, which does not
    spawn. The npm metadata next to it is not used either — the runtime is
    re-pinned by swapping the layout's files in place, which leaves
    `package.json`/`package-lock.json` on the old version.
    """
    versions = {}
    for project in sorted(CODEX_PLUGIN_PROJECTS.glob('openclaw-codex-*')):
        manifests = sorted(project.glob(
            'node_modules/@openclaw/codex/node_modules/@openai/codex-*/vendor/*/codex-package.json'))
        version = None
        for manifest in manifests:
            try:
                version = json.loads(manifest.read_text()).get('version')
            except Exception:  # noqa: BLE001
                continue
            break
        versions[project.name] = version
    return versions


def _version_tuple(text):
    parts = re.match(r'(\d+)\.(\d+)\.(\d+)', str(text or ''))
    return tuple(int(p) for p in parts.groups()) if parts else None


def check_codex_runtime(r):
    """A configured `openai/gpt-6-*` hop is only real if the runtime serves it.

    The Codex runtime under OpenClaw's codex plugin is re-pinned on this host
    (the plugin release that pins a gpt-6-capable runtime needs a newer core).
    `openclaw plugins update`, a reinstall or a core upgrade installs a fresh
    generation with the npm-pinned runtime, and the cron fallback hop and the
    direct-chat fallback then fail as `Unknown model` — only when they are
    needed, after both MiniMax hops are already down. This says so beforehand.

    WARNING, not CRITICAL: the primary still answers, and blocking every push
    (runtime data commits included) would cost more than the hop it protects.
    Off the live box there is no plugin directory and the check stays silent.
    """
    refs = set()
    try:
        from clawock.scheduling import resolve_model_chains
        profiles = json.loads((WS / 'config' / 'cron-schedules.json').read_text()).get(
            'payload_profiles') or {}
        resolve_model_chains(profiles, WS)
        for profile in profiles.values():
            refs.update([profile.get('model'), *(profile.get('fallbacks') or [])])
    except Exception:  # noqa: BLE001
        pass  # check_fallback_chain_shape already reports an unreadable contract
    try:
        defaults = ((json.loads(OPENCLAW_CONFIG.read_text()).get('agents') or {})
                    .get('defaults') or {})
        # Registered Codex models can be selected manually even off the chains.
        for ref, entry in (defaults.get('models') or {}).items():
            if isinstance(entry, dict) and (entry.get('agentRuntime') or {}).get('id') == 'codex':
                refs.add(ref)
        chat = defaults.get('model') or {}
        if isinstance(chat, dict):
            refs.update([chat.get('primary'), *(chat.get('fallbacks') or [])])
    except Exception:  # noqa: BLE001
        pass
    gpt6 = sorted(ref for ref in refs if str(ref or '').startswith('openai/gpt-6'))
    if not gpt6:
        return
    versions = _codex_runtime_versions()
    if not versions:
        return
    # 0.169.1 is the verified native-openai runtime for 6.2 Sol; 0.159.2
    # accepts its name but the ChatGPT backend rejects the turn as model_not_found.
    # Keep the verified floor separate from the host's independently chosen pin.
    if 'openai/gpt-6.2-sol' in gpt6:
        minimum = (0, 169, 1)
    elif 'openai/gpt-6.1-sol' in gpt6:
        minimum = (0, 159, 2)
    else:
        minimum = CODEX_GPT6_MIN_RUNTIME
    need = '.'.join(map(str, minimum))
    stale = {name: v for name, v in versions.items()
             if (_version_tuple(v) or (0,)) < minimum}
    if stale:
        detail = ', '.join(f'{name} = {v or "unreadable"}' for name, v in stale.items())
        r.add('codex runtime', WARNING,
              f'{", ".join(gpt6)} configured but the codex plugin runtime is below '
              f'{need} ({detail}) — those hops fail as Unknown model; re-pin the runtime')
    else:
        r.add('codex runtime', OK,
              f'{", ".join(sorted(set(versions.values())))} ≥ {need} serves {", ".join(gpt6)}')


def check_delivery_chain_shape(r):
    """How many legs the DELIVERY chain has that can fail on their own.

    The sibling of `check_fallback_chain_shape`, applying the same criterion one
    system over: **stop counting hops, count the things that can fail
    independently.** The model chain was measured that way in #1242 and turned
    out to be one leg wearing three; nobody had asked the same question of the
    path the reports actually leave on.

    Two channels carry every slot — WeChat first, Telegram always co-sent — and
    they look like two legs. They are two, for a failure on the channel's own
    side: 2026-09-08 WeChat returned `ret=-2 prepare failed` for five slots in a
    row and Telegram carried all five. They are ONE for a failure in the
    transport under both: the same morning, the 10:34 co-send and the 10:43
    watchdog mirror both gave up on the same local gateway, and the "backstop"
    was a second call down the pipe that had just failed.

    So the number reported here is the count of distinct transports, not of
    channels, and the channels come from the ledger rather than a hardcoded pair
    — the same reason `check_delivery_channel_health` reads them there.

    WARNING, never CRITICAL, and it proposes nothing: re-send, keep-alive and
    channel-switch have each been declined. This only says out loud how many
    legs the desk actually has.
    """
    try:
        sys.path.insert(0, str(_REPO_ROOT / 'src'))
        from clawock.automation import workflow_outcomes  # noqa: PLC0415
        ledger = json.loads(workflow_outcomes.public_path().read_text(encoding='utf-8'))
    except Exception:  # noqa: BLE001
        return  # no ledger on this host yet
    channels = sorted({
        key[:-3]
        for rec in (ledger.get('records') or [])
        for key, value in (((rec.get('stages') or {}).get('primary_delivery')) or {}).items()
        if key.endswith('_ok') and isinstance(value, bool)
    })
    if len(channels) < 2:
        return  # nothing to be wrong about: one channel is one leg by construction

    try:
        from clawock.providers.delivery import default_provider  # noqa: PLC0415
        transports = {default_provider().name}
    except Exception as e:  # noqa: BLE001
        r.add('delivery chain', WARNING,
              f'cannot resolve the delivery provider: {e}')
        return

    tally = (f'{len(channels)} channel(s) ({"/".join(channels)}) · '
             f'{len(transports)} transport ({"/".join(sorted(transports))})')
    if len(transports) < len(channels):
        r.add('delivery chain', WARNING,
              f'{tally} — a channel outage costs one leg, a transport outage '
              f'costs every one at once, including the watchdog backstop that '
              f'goes down the same pipe')
    else:
        r.add('delivery chain', OK, tally)


def _provider_api_keys():
    """provider name → an opaque label for the account behind it. Live box only.

    The caller's only question is whether two providers are the same account,
    so the credential itself never leaves this function: providers sharing one
    are handed the same anonymous label (`account-1`, `account-2`, …) and the
    secrets are dropped on return. Nothing here hashes or stores a key — a
    fingerprint would be a second copy of the secret for no added answer.
    """
    try:
        config = json.loads(OPENCLAW_CONFIG.read_text())
    except Exception:  # noqa: BLE001
        return {}
    providers = ((config.get('models') or {}).get('providers') or {})
    accounts, labels = {}, {}
    for name, provider in providers.items():
        # baseUrl, then the name: a provider that carries no key of its own is
        # its own account rather than a silent match with someone else's.
        identity = str(provider.get('apiKey')
                       or provider.get('baseUrl') or name)
        labels[name] = accounts.setdefault(identity, f'account-{len(accounts) + 1}')
    accounts.clear()
    return labels


def _cron_history(cron_runs):
    """Every job's finished runs, read from the live store rather than the CLI.

    `auto` shells out to `openclaw cron runs --id` ONCE PER JOB. That is the
    right preference for a single read — the CLI is the supported interface —
    but a whole-history sweep multiplies it by the number of jobs, and
    `ops/host/cron_token_audit.py` already wrote this down on 2026-07-18:
    "across 11 jobs that took minutes ... this is a read-only report, the
    fastest honest source wins". The reader below is the one place that
    conclusion had not reached, and it is the most expensive place to miss it:
    system_check runs inside `.githooks/pre-push`, once per push ATTEMPT, and
    safe_push.sh attempts up to three times.

    Measured on the live host, 2026-09-07, same 11 jobs:

        read_runs via CLI      33.66s      read_jobs via CLI      3.34s
        read_runs via SQLite    0.16s      read_jobs via SQLite   0.02s

    — 37.0s of a 61.1s system_check, 61% of the whole thing, for a check that
    can only ever produce a WARN and therefore cannot change the hook's verdict.
    SQLite is also a superset: the CLI caps at 50 runs per job.

    Falls back to `auto` when the store answers nothing, so a host whose SQLite
    has moved loses the speed rather than the signal.
    """
    for backend in ('sqlite', 'auto'):
        job_map, _ = cron_runs.load_job_map(backend)
        if not job_map:
            continue
        entries, _ = cron_runs.load_entries('cron', None, None, job_map,
                                            backend=backend)
        if entries:
            return job_map, entries
    return {}, []


def check_openclaw_model_config(r):
    """Check the registry's live OpenClaw fields during the normal host audit."""
    if not OPENCLAW_CONFIG.is_file():
        return  # The production config is absent on CI.
    from clawock.model_registry import load
    sys.path.insert(0, str(_REPO_ROOT / 'ops' / 'host'))
    from sync_models import openclaw_drift, render_openclaw

    try:
        registry = load(_REPO_ROOT / 'config' / 'models.toml')
        config = json.loads(OPENCLAW_CONFIG.read_text())
        changed = openclaw_drift(config, render_openclaw(config, registry), registry)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        r.add('OpenClaw model config', WARNING, 'live config or model registry unreadable')
        return
    if changed:
        r.add('OpenClaw model config', WARNING,
              f"drift in {', '.join(changed)} · see ops/host/sync_models.py")
    else:
        r.add('OpenClaw model config', OK, 'registry-owned fields match')


def check_model_chain_health(r):
    """A hop that will never recover, told apart from one that just timed out.

    #1242. The scheduled jobs run a three-model fallback chain for their run
    summary. Two hops are the same MiniMax account and time out at the top of
    the hour; the third, added precisely so there would be a non-MiniMax leg,
    now answers `401 Insufficient balance`. All three land in one
    `FallbackSummaryError: All models failed (3)`, so a permanent billing
    failure and a transient timeout are indistinguishable — and the chain's
    real length is 2, from one provider, while it reports as 3.

    Only billing-class failures are reported, and only as a WARN. A timeout is
    the chain working as designed (the retry succeeds and the report is
    delivered); a `401 Insufficient balance` never fixes itself, and no amount
    of retrying it does anything except spend a round trip per slot.
    """
    try:
        sys.path.insert(0, str(_REPO_ROOT / 'ops' / 'host'))
        import cron_runs  # noqa: PLC0415 - host-only, imported lazily on purpose
        job_map, entries = _cron_history(cron_runs)
        if not entries:
            return  # no openclaw on this host, or no run history to read
    except Exception:
        return
    dead = {}
    for entry in entries[:RUN_SCAN_LIMIT]:
        for hop in re.findall(r'([\w./-]+):\s*([^|]*?)\s*\((billing|auth)\)',
                              str(entry.get('error') or '')):
            dead.setdefault(hop[0], hop[1][:60])
    if dead:
        named = '; '.join(f'{hop} — {why}' for hop, why in sorted(dead.items()))
        r.add('model chain', WARNING,
              f'{len(dead)} hop(s) failing for a reason retrying cannot fix: {named}')
    else:
        r.add('model chain', OK, f'no billing-class hop failures in the last '
                                 f'{RUN_SCAN_LIMIT} runs')


DELIVERY_DEGRADED_FAILURE_RATE = 0.20
DELIVERY_HEALTHY_SUCCESS_RATE = 0.95
#: Consecutive failed slots that stop reading as "it drops one now and then".
#: Intraday fires every 30 minutes, so three in a row is an hour and a half of
#: one channel carrying alone — and it is the shape a rate cannot show.
DELIVERY_RUN_IS_AN_OUTAGE = 3


def check_delivery_channel_health(r):
    """A delivery leg that is quietly rotting, told apart from one bad slot.

    Sibling of :func:`check_model_chain_health`, for the other chain. Every
    report co-sends to WeChat and Telegram and the slot counts as delivered if
    either lands, which is the right design — WeChat cannot confirm a cold-session
    drop, so gating on it would suppress real reports. The cost of that design is
    that **one leg can fail a third of the time and nothing says so**: the
    postflight prints a warning to stderr, the watchdog correctly stays quiet
    because Telegram carried the slot, and no gate or view ever adds the failures
    up. Measured 2026-09-06 over the ledger's own four-day window: Telegram
    98/100, WeChat 67/100, and WeChat trending 84% -> 76% -> 68% across three
    consecutive days without a single alert anywhere.

    Two different things get reported, because they need different answers:

    * a slot where **every** channel failed is a report that did not reach a
      human, and the watchdog's re-send is the only thing that saved it;
    * a channel far below its sibling is a leg degrading behind a working
      fallback — nothing is lost today, and that is exactly why it goes unseen.

    Channels are enumerated from the `*_ok` fields the ledger actually carries
    rather than from a hardcoded pair, so a third channel is covered the day it
    starts writing its result (the same reason the packaging and argparse gates
    read their real source instead of a list someone has to remember to
    update).

    WARNING, never CRITICAL: a push is not the thing to block over a delivery
    statistic, and `check_model_chain_health` set that precedent for the chain
    next door.
    """
    try:
        sys.path.insert(0, str(_REPO_ROOT / 'src'))
        from clawock.automation import workflow_outcomes  # noqa: PLC0415
        ledger = json.loads(workflow_outcomes.public_path().read_text(encoding='utf-8'))
    except Exception:
        return  # no ledger on this host yet
    records = ledger.get('records') or []

    slots = []
    for rec in records:
        delivery = ((rec.get('stages') or {}).get('primary_delivery') or {})
        channels = {k[:-3]: bool(v) for k, v in delivery.items()
                    if k.endswith('_ok') and isinstance(v, bool)}
        if channels:
            reasons = {k[:-7]: str(v)[:120] for k, v in delivery.items()
                       if k.endswith('_detail') and v}
            slots.append((rec.get('slot') or '', channels, reasons))
    if not slots:
        return
    slots.sort(key=lambda s: s[0])
    slots = slots[-RUN_SCAN_LIMIT:]

    names = sorted({name for _, ch, _ in slots for name in ch})
    totals = {n: [0, 0] for n in names}  # name -> [ok, seen]
    silent = []
    for slot, ch, _reasons in slots:
        for name, ok in ch.items():
            totals[name][1] += 1
            totals[name][0] += 1 if ok else 0
        if ch and not any(ch.values()):
            silent.append(slot)

    def rate(name):
        ok, seen = totals[name]
        return ok / seen if seen else 1.0

    def failure_rate(name):
        ok, seen = totals[name]
        return (seen - ok) / seen if seen else 0.0

    def current_run(name):
        """Consecutive most-recent slots this channel failed, and why.

        A rate cannot tell "drops one now and then" from "has been down since
        lunch": both move it by the same amount. 2026-09-08 was the second
        shape — WeChat carried every slot to 13:33 and then failed 14:00, 14:30
        and 15:00 in a row on `ret=-2 prepare failed`, while the 38-slot rate
        drifted from 79% to 71% and said nothing about when.
        """
        run, reason = 0, ''
        for _slot, ch, reasons in reversed(slots):
            if ch.get(name) is not False:
                break
            run += 1
            reason = reason or reasons.get(name, '')
        return run, reason

    def run_phrase(name):
        """"failing on the last N consecutive slot(s) (why)", or '' below the bar."""
        run, reason = current_run(name)
        if run < DELIVERY_RUN_IS_AN_OUTAGE:
            return ''
        return (f'{name} failing on the last {run} consecutive slot(s)'
                + (f' ({reason})' if reason else ''))

    tally = ' · '.join(f'{n} {totals[n][0]}/{totals[n][1]}' for n in names)
    if silent:
        shown = ', '.join(silent[-4:])
        r.add('delivery channels', WARNING,
              f'{len(silent)} slot(s) where every channel failed — only the '
              f'watchdog re-send stood between these and a missed report: {shown} '
              f'({tally} over the last {len(slots)} slots)')
        return
    healthy = [n for n in names if rate(n) >= DELIVERY_HEALTHY_SUCCESS_RATE]
    rotting = [n for n in names
               if failure_rate(n) >= DELIVERY_DEGRADED_FAILURE_RATE and n not in healthy]
    if rotting:
        named = '; '.join(f'{n} {rate(n) * 100:.0f}%' for n in rotting)
        runs = [phrase for phrase in (run_phrase(n) for n in names) if phrase]
        coverage = (f'healthy channels: {"/".join(healthy)}' if healthy
                    else f'no channel reaches {DELIVERY_HEALTHY_SUCCESS_RATE:.0%} success')
        r.add('delivery channels', WARNING,
              (('; '.join(runs) + ' — ') if runs else '')
              + f'degraded channels: {named}; {coverage} '
              f'({tally} over the last {len(slots)} slots)')
    else:
        runs = [phrase for phrase in (run_phrase(n) for n in names) if phrase]
        if runs:
            # A channel can be inside its healthy rate and down right now: the
            # rate is the last 38 slots, the run is the last hour.
            r.add('delivery channels', WARNING,
                  '; '.join(runs) + f' ({tally} over the last {len(slots)} slots)')
        else:
            r.add('delivery channels', OK,
                  f'{tally} over the last {len(slots)} slots')


def check_host_cron_logs(r):
    """A host cron job whose log ends in a crash has been failing unnoticed.

    #775 is the case this exists for: the DST synchroniser died on the same
    `FileNotFoundError` eight days running and every repository-side gate stayed
    green, because they all ask different questions — `check_host_crontab_targets`
    asks whether the script still exists (it did), the GitHub cron-health job
    only sees the eleven agent slots, and the outcome ledger does not carry host
    maintenance jobs at all.

    The criterion is deliberately modest and stated as what it is: **the last
    thing this job wrote looks like a crash.** Host cron does not hand anyone an
    exit code, so any design claiming to report one would be inventing it. Two
    honest limits follow: a job that dies without writing anything is invisible
    here, and one crash keeps reporting until a later run pushes it off the tail
    (at most one schedule period for a job that runs at all).

    WARN, not CRITICAL: `.githooks/pre-push` runs this file before every push to
    master, and a stalled maintenance job must not wedge the market-data
    publisher. WARN still surfaces on every run of the 20-minute publisher.
    """
    try:
        out = subprocess.run(
            ['crontab', '-l'], capture_output=True, text=True, timeout=10,
        )
    except Exception:
        return  # no crontab on this host — nothing to check
    if out.returncode != 0 or not out.stdout.strip():
        return
    targets = _host_cron_log_targets(out.stdout)
    if not targets:
        return

    crashed, checked = [], 0
    for path in sorted(targets):
        if not path.is_file() or path.stat().st_size == 0:
            continue  # never written, or written and then rotated away
        checked += 1
        last = _last_meaningful_line(path)
        if last and any(m.search(last) for m in HOST_CRON_LOG_CRASH_MARKERS):
            crashed.append((path.name, last))
    if not checked:
        return
    for name, last in crashed:
        r.add('host cron logs', WARNING, f'{name} ends on a crash: {last[:140]}')
    if not crashed:
        r.add('host cron logs', OK, f'{checked} host cron logs · none end on a crash')


def _published_data_commit():
    """Pin the locally fetched publication ref for the duration of a check."""
    result = subprocess.run(
        ['git', 'rev-parse', '--verify', '--quiet', 'refs/remotes/origin/data-plane^{commit}'],
        capture_output=True, text=True, timeout=10, cwd=WS)
    return result.stdout.strip() if result.returncode == 0 else None


def check_delivered_but_unarchived(r):
    """Warn when a delivered brief has no verified archive (including Telegram fallback)."""
    from clawock.automation import delivery_receipts
    from clawock.publish import brief_archive
    from clawock.publish.store import GitBranchStore

    today = date.today().isoformat()
    runtime = workspace_root(WS)
    receipt = delivery_receipts.receipt_path(runtime / 'memory/.tmp', 'brief', date=today)
    if not any(delivery_receipts.brief_delivered_channels(receipt, today)):
        if receipt.exists() and delivery_receipts.read_receipt(receipt) is None:
            r.add('brief delivery receipt', WARNING, 'receipt unreadable; delivery and archive status unknown')
        return
    generation = _published_data_commit()
    if generation:
        store = GitBranchStore(WS, 'data-plane')
        gaps, note = brief_archive.inspect_slot(lambda path: store.read(generation, path), today)
        if gaps is None or gaps:
            detail = note if gaps is None else ', '.join(gaps)
            r.add('delivered but unarchived', WARNING,
                  f'{today} brief was delivered; data-plane archive not verified ({detail})')
        else:
            r.add('delivered but unarchived', OK, f'{today} brief delivered and archived in data-plane')
        return
    if runtime != WS:
        r.add('delivered but unarchived', WARNING,
              f'{today} brief was delivered; data-plane ref unavailable')
        return

    # Legacy single-checkout installations still stage the brief in their product index.
    unarchived = []
    for rel in (f'memory/{today}-pre-open.md', f'memory/{today}-plan.json'):
        if not (runtime / rel).exists():
            continue
        tracked = subprocess.run(
            ['git', 'ls-files', '--error-unmatch', rel],
            capture_output=True, text=True, timeout=10, cwd=WS)
        if tracked.returncode != 0:
            unarchived.append(rel)
    if unarchived:
        r.add('delivered but unarchived', WARNING,
              f'{today} brief was delivered but {", ".join(unarchived)} '
              'is not tracked; the public brief page will 404 until it is committed')
    else:
        r.add('delivered but unarchived', OK, f'{today} brief delivered and archived')


OUTCOME_LEDGER_SILENT_HOURS = 56


def check_outcome_ledger_receiving(r, now=None):
    """The product-outcome ledger is still being appended to (#2294).

    `memory/.tmp/workflow-outcomes.json` is rewritten (its own `updated_at`
    moves) by every publisher pass, so the file looks alive while its newest
    RECORD can be days old — which the dashboard then prints as 「窗口内没有成品
    投递记录」, the same words as a day with no products, and which switches off
    cron-health's backstop-covered exemption. Judged by the newest record, not
    the file. The window spans a weekend (Sat US close → Mon brief ≈ 52h); WARN only,
    for the reason `check_publish_backlog` gives.
    """
    path = WS / 'memory' / '.tmp' / 'workflow-outcomes.json'
    if not path.exists():
        return  # a checkout that has never run a product owes no ledger
    try:
        records = json.loads(path.read_text()).get('records') or []
        stamps = [datetime.fromisoformat(str(row['updated_at']).replace('Z', '+00:00'))
                  for row in records if isinstance(row, dict) and row.get('updated_at')]
    except (OSError, ValueError, AttributeError, TypeError) as e:
        r.add('outcome ledger', WARNING, f'workflow-outcomes.json unreadable: {e}')
        return
    if not stamps:
        r.add('outcome ledger', WARNING, 'workflow-outcomes.json holds no dated record')
        return
    newest = max(s if s.tzinfo else s.replace(tzinfo=timezone.utc) for s in stamps)
    hours = ((now or datetime.now(timezone.utc)) - newest).total_seconds() / 3600
    if hours > OUTCOME_LEDGER_SILENT_HOURS:
        r.add('outcome ledger', WARNING,
              f'newest product record is {hours:.0f}h old (> {OUTCOME_LEDGER_SILENT_HOURS}h): '
              f'postflights are not reaching record_stage; the dashboard reads this '
              f'as "no products"')
    else:
        r.add('outcome ledger', OK, f'newest product record {hours:.0f}h old')


def check_weekly_reviews(r, now=None):
    from clawock.automation.weekly_health import published_review_names, review_index, weekly_index

    generation = _published_data_commit()
    if generation:
        names = published_review_names(WS, generation)
        inventory = review_index(names, now=now or datetime.now(timezone.utc))
    else:
        inventory = [] if workspace_root(WS) != WS else weekly_index(WS, now=now)
    if not inventory:
        r.add('weekly reviews', WARNING, 'published weekly review inventory unavailable')
        return
    gaps = [row['week'] for row in inventory if not row['present']]
    r.add('weekly reviews', WARNING if gaps else OK,
          'missing due weeks: ' + ', '.join(gaps) if gaps else 'no missing due weeks')


def check_generated_cron_docs(r):
    """Render the schedule and verify a local generated copy when present."""
    local = workspace_root(WS) / 'docs/operations/cron-schedules.md'
    mode = '--check' if local.is_file() else '--stdout'
    result = subprocess.run(
        ['python3', str(_REPO_ROOT / 'ops' / 'host' / 'generate_cron_docs.py'), mode],
        capture_output=True, text=True, timeout=15, cwd=str(WS),
    )
    if result.returncode == 0:
        r.add('generated cron docs', OK, 'schedule rendered from the contract' if mode == '--stdout'
              else 'local schedule matches the contract')
    else:
        r.add('generated cron docs', CRITICAL,
              (result.stdout + result.stderr).strip()[-300:])


BRIEF_COVERAGE_DAYS = 7


def check_brief_coverage(r, today=None):
    """Every recent brief day has a plan, or the day is named here until it ages out.

    2026-10-09: the 08:03 run ended "ok" with no plan (preflight refused the packet,
    #2816) and the off-host fallback was rejected too (#2817). The watchdog said so
    twice on Telegram at 09:05, and after that nothing did: the scheduler showed the
    run as ok, the published due-without-record count looks back 36 hours, and two
    days later a patrol round met the gap by accident. A missed brief is also a day
    the decision ledger has no calls for, so it stays a standing line for a week.
    Today is left to the watchdog; a missing day is never back-filled, only named.
    """
    from datetime import timedelta

    from clawock import sessions

    memory = workspace_root(WS) / 'memory'
    today = today or sessions.hkt_today()
    due = [day for day in (today - timedelta(days=n) for n in range(BRIEF_COVERAGE_DAYS, 0, -1))
           if not all(sessions.brief_closed_reasons(day))]
    try:
        missing = [day.isoformat() for day in due if not (memory / f'{day.isoformat()}-plan.json').is_file()]
    except OSError as exc:
        r.add('brief coverage', WARNING, f'cannot verify brief plans in {memory}: {exc}')
        return
    if missing:
        r.add('brief coverage', WARNING,
              f"no brief plan for {', '.join(missing)} ({len(due) - len(missing)}/{len(due)} brief days "
              f'of the last {BRIEF_COVERAGE_DAYS} have one): the ledger has no calls for that day; '
              'find why in `ops/host/cron_runs.py --job 盘前 --full` and the watchdog log, do not back-fill')
    else:
        r.add('brief coverage', OK, f'{len(due)}/{len(due)} brief days of the last {BRIEF_COVERAGE_DAYS} have a plan')


def check_brief_read_budgets(r):
    """The brief's model-facing packet reads, before one of them refuses.

    Each read has a byte budget the tool registry enforces, and the resident
    summary grows with the book: buying a stock is what crosses the line, and
    nobody runs the packet tests for a portfolio edit. Preflight prints the same
    numbers to a log nobody reads at 08:03; on 2026-10-06..08 that warning fired
    three mornings running and the fourth had no brief (#2816). Measured here
    off the latest generation so it is a standing line in the health output.
    """
    from clawock.decision import packet as decision_packet

    manifests = sorted((WS / 'memory' / '.tmp').glob('brief-context-*/manifest.json'))
    if not manifests:
        r.add('brief read budgets', OK, 'no brief generation on disk (skipped)')
        return
    latest = manifests[-1]
    try:
        report = decision_packet.read_budget_report(decision_packet.read_packet(latest))
    except Exception as e:  # noqa: BLE001
        # A failed generation (timeout, price refresh) has no packet; that is
        # the brief watchdog's finding, not a budget one.
        r.add('brief read budgets', OK, f'{latest.parent.name}: no readable packet ({e})'[:160])
        return
    fullest = max(report['reads'], key=lambda row: row['ratio'])
    detail = (f"{latest.parent.name[len('brief-context-'):]} · {report['tickers']} tickers · "
              f"fullest read {fullest['read']} {fullest['bytes']:,}/{fullest['budget']:,} "
              f"({fullest['ratio']:.0%})")
    if fullest.get('full_bytes') is not None:
        # The served read comes after folding; print what the book would print
        # unfolded so a fold is visible beside the ratio that triggered it.
        detail += f" · unfolded {fullest['full_bytes']:,}"
    flagged = report['over_budget'] or report['near_budget']
    folded = next((row.get('folded') for row in report['reads'] if row.get('folded')), None)
    if flagged:
        state = ('over budget, the tool refuses it' if report['over_budget'] else
                 f"near budget (folded {', '.join(folded)} behind per-ticker queries)"
                 if folded else 'near budget')
        r.add('brief read budgets', WARNING,
              f"{detail} — {', '.join(flagged)} {state}; trim a projection or move "
              'reference detail behind a query (src/clawock/decision/packet.py)')
    else:
        r.add('brief read budgets', OK, detail)


def check_live_plugin_rows(r):
    """Every live plugin row, before a reader finds out one did not mount.

    A row that fails stops only the readers of its own service
    (`clawock.plugin_host.live`), so the brief can run for days without the
    section a broken row fed. This is where that row is named.
    """
    from clawock.plugin_host import live

    try:
        health = live.health()
    except Exception as e:  # noqa: BLE001
        r.add('live plugin rows', WARNING, f'composition unreadable: {e}'[:200])
        return
    down = [row for row in health if row['state'] != 'mounted']
    if down:
        r.add('live plugin rows', WARNING, '; '.join(
            f"{row['id'] or row['module']}: {row['error'] or 'waiting for ' + str(row['waiting_for'])}"
            for row in down)[:300])
    else:
        r.add('live plugin rows', OK,
              f"{len(health)} rows mounted, {len(live.signal_sources())} declared signal sources")


def check_trading_calendar_horizon(r):
    """The holiday table is hand-extended each December; warn before it lapses.

    Past its horizon the calendar deliberately fails OPEN so a real trading day is
    never skipped — which means an unextended table quietly turns every 2027 public
    holiday into a session. The table cannot be auto-generated (HK dates are
    gazetted, US ones move), so the only safe mechanism is a loud deadline.
    """
    try:
        from clawock import sessions as trading_calendar
        coverage = trading_calendar.coverage()
    except Exception as e:  # noqa: BLE001
        r.add('trading calendar', CRITICAL, f'cannot read coverage: {e}')
        return
    today = date.today()
    missing_now = sorted(m for m, c in coverage.items() if not c['covers_current_year'])
    missing_next = sorted(m for m, c in coverage.items() if not c['covers_next_year'])
    horizon = f"through {trading_calendar.LATEST_YEAR}"
    if missing_now:
        r.add('trading calendar', CRITICAL,
              f"no holiday data for {today.year} ({', '.join(missing_now)}) — "
              "every public holiday now reads as a trading day")
    elif missing_next and today.month >= 10:
        r.add('trading calendar', WARNING,
              f"{', '.join(missing_next)} table stops {horizon}; extend it before "
              f"{today.year + 1} begins")
    else:
        r.add('trading calendar', OK, f'{horizon} · both markets')


def check_macro_calendar_horizon(r):
    """A missing official event table must never read as a quiet macro week."""
    from clawock.market_data import calendar as events

    latest = {
        'FOMC': max(row['end'] for row in events.FOMC_2026 + events.FOMC_2027),
        'PCE': max(events.PCE_2026),
        'GDP': max(row['date'] for row in events.GDP_2026),
    }
    today = date.today()
    # The annual table covers December even after its release. Separately
    # require evidence of the next publication once the final entry passes.
    last = date.fromisoformat(max(events.CPI_2026))
    if today > last:
        month = max(events.cpi.next_month(last), today.replace(day=1))
        release, evidence = events.cpi.release(month)
        if release and release < today.isoformat():
            release, following = events.cpi.release(events.cpi.next_month(month))
            evidence += " | " + following
        severity = WARNING if 'FRED' in evidence else OK
        r.add('CPI calendar', severity if release else CRITICAL,
              f"annual BLS last={last}, next release " +
              ("verified" if release else "unverified") + f" | {evidence}")
    else:
        latest['CPI'] = last.isoformat()
    expired = [name for name, end in latest.items() if end < today.isoformat()]
    missing_next = [name for name, end in latest.items()
                    if int(end[:4]) < today.year + 1]
    if expired:
        r.add('macro calendar', CRITICAL,
              f"official date tables expired: {', '.join(expired)}; update from BLS/BEA/Fed")
    elif missing_next and today.month >= 10:
        r.add('macro calendar', WARNING,
              f"no {today.year + 1} dates for {', '.join(missing_next)}; update from BLS/BEA/Fed")
    else:
        r.add('macro calendar', OK, 'published event tables within horizon')


def _memory_index_backlog():
    """(missing, stale, indexed) — what openclaw embeds vs what its index holds.

    Measured from `memory_index_sources` rather than `openclaw memory status`,
    for two reasons: the CLI call costs ~16s, which is too much for a pre-push
    hook, and its `Dirty:` line clears after the cheap chunk/FTS pass and before
    the expensive embed pass — so it reads healthy while vectors are missing.
    Comparing the recorded size against the file on disk also catches a source
    that was indexed once and has changed since, which the ratio cannot show.
    """
    import sqlite3
    conn = sqlite3.connect(f'file:{MEMORY_INDEX_DB}?mode=ro', uri=True, timeout=10)
    try:
        indexed = {row[0]: int(row[1]) for row in
                   conn.execute('select path, size from memory_index_sources')}
    finally:
        conn.close()

    # openclaw's scope is `MEMORY.md` + every .md under memory/, including the
    # gitignored .tmp and .dreams trees (verified against a clean 472/472 index).
    on_disk = {}
    root_doc = LIVE_WORKSPACE / 'MEMORY.md'
    if root_doc.exists():
        on_disk['MEMORY.md'] = root_doc.stat().st_size
    for path in (LIVE_WORKSPACE / 'memory').rglob('*.md'):
        try:
            on_disk[path.relative_to(LIVE_WORKSPACE).as_posix()] = path.stat().st_size
        except OSError:
            continue  # written and removed underneath us; not a backlog

    missing = sorted(p for p in on_disk if p not in indexed)
    stale = sorted(p for p, size in on_disk.items() if p in indexed and indexed[p] != size)
    return missing, stale, len(indexed)


def _written_since_last_reindex(paths, age_hours):
    """Split `paths` into (backlog, churn) around the last completed reindex.

    A file written AFTER the reindex finished is not a backlog — it is the
    normal state of a workspace between two nightly passes, and tonight's run
    will take it. A file written BEFORE it and still missing or stale is the
    2026-07-27 shape: the reindex ran and did not cover it.

    Measured 2026-09-08: all six files this check was naming (`-pre-open.md`
    written at 08:12, four `report-prose-*.md`, `intraday-prose-hk.md` rewritten
    every 30 minutes) post-dated the 05:11 reindex. Genuine backlog: zero. The
    warning had fired on 36 of 44 runs — 82% — which is why it was worth nothing
    on the day it would have meant something. `nightly reindex last completed
    {age}h ago`, already in this check, is the signal that actually catches the
    incident: on 07-27 the index was five days behind.
    """
    if age_hours is None:            # never completed — everything is backlog,
        return list(paths), []       # and the age problem says so separately.
    cutoff = time.time() - age_hours * 3600
    backlog, churn = [], []
    for path in paths:
        try:
            written = (LIVE_WORKSPACE / path).stat().st_mtime
        except OSError:
            continue                 # vanished underneath us; not a backlog
        (churn if written > cutoff else backlog).append(path)
    return backlog, churn


def _memory_reindex_age_hours():
    """Hours since the nightly reindex last finished, or None if it never has."""
    if not MEMORY_INDEX_LOG.exists():
        return None
    last = None
    for line in MEMORY_INDEX_LOG.read_text(errors='replace').splitlines():
        # The */15 reaper writes to the same log, so its mtime proves nothing.
        if 'reindex done' in line:
            last = line.split(' ', 1)[0]
    if not last:
        return None
    try:
        when = datetime.fromisoformat(last)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.astimezone()
    return (datetime.now(timezone.utc) - when).total_seconds() / 3600


def check_memory_index(r):
    """Semantic recall degrades silently; nothing else reports it.

    On 2026-07-27 the index had been 23 files behind for five days — every
    dreaming note since 07-23 and both recent weekly reviews were invisible to
    recall — and it surfaced only because someone read `openclaw memory status`
    by hand while chasing an unrelated bug. Warn, never block: a stale index
    costs recall quality, and holding a publish over it would be the worse
    trade.
    """
    if not MEMORY_INDEX_DB.exists() or not LIVE_WORKSPACE.is_dir():
        r.add('memory index', OK, 'no live index on this host (skipped)')
        return
    try:
        missing, stale, indexed = _memory_index_backlog()
    except Exception as e:  # noqa: BLE001 — an unreadable index is the warning
        r.add('memory index', WARNING, f'cannot read index: {e}')
        return

    age = _memory_reindex_age_hours()
    # Only what the last reindex ALREADY HAD ITS CHANCE AT counts as backlog.
    missing, missing_churn = _written_since_last_reindex(missing, age)
    stale, stale_churn = _written_since_last_reindex(stale, age)
    churn = len(missing_churn) + len(stale_churn)

    problems = []
    if missing:
        problems.append(f'{len(missing)} file(s) never embedded (e.g. {missing[0]})')
    if stale:
        problems.append(f'{len(stale)} file(s) changed since indexing (e.g. {stale[0]})')

    if age is None:
        problems.append('nightly reindex has never completed')
    elif age > MEMORY_REINDEX_MAX_AGE_HOURS:
        problems.append(f'nightly reindex last completed {age:.0f}h ago')

    # Churn is reported, never as a problem: it is what a live workspace looks
    # like between two nightly passes, and hiding it entirely would make the OK
    # line claim more than it checked.
    churn_note = f' · {churn} written since, due tonight' if churn else ''
    if problems:
        r.add('memory index', WARNING, '; '.join(problems) + churn_note)
    else:
        r.add('memory index', OK,
              f'{indexed} files embedded · '
              f'reindex {age:.0f}h ago{churn_note}')


DAILY_MEMORY_NOTE_RE = re.compile(r'\d{4}-\d{2}-\d{2}(?:-\d{4})?\.md')


def _memory_curation_gaps():
    """Compare the memory index against the topic files on disk.

    Returns (orphans, dangling): topic files nothing links to, and links that
    resolve to nothing. Both are read from the LIVE workspace: the index is
    tracked (#1074) but the topic files it points at are host-local, so only
    the live box can see both halves at once.
    """
    index = LIVE_WORKSPACE / 'MEMORY.md'
    if not index.is_file():
        return None, None
    text = index.read_text(encoding='utf-8', errors='ignore')

    linked = set()
    for match in re.finditer(r'(?:\(|`|\[\[|\s)(memory/[^\s`)\]]+\.md)', text):
        linked.add(match.group(1))
    for match in re.finditer(r'\[\[([^\]]+)\]\]', text):     # shared-memory wiki links
        linked.add(f'memory/{match.group(1)}.md')

    on_disk = set()
    for path in sorted((LIVE_WORKSPACE / 'memory').glob('*.md')):
        # Product surfaces, not memory: the published brief is indexed by the
        # site, not by MEMORY.md.
        if path.name.endswith('-pre-open.md'):
            continue
        # Compaction/session logs (`YYYY-MM-DD.md`, `YYYY-MM-DD-HHMM.md`) are
        # raw recall material, embedded by the search index. MEMORY.md indexes
        # durable topics, not a log of every day; counting these as orphans
        # buries the one real unlinked topic under thirty days of transcript.
        if DAILY_MEMORY_NOTE_RE.fullmatch(path.name):
            continue
        on_disk.add(f'memory/{path.name}')

    orphans = sorted(on_disk - linked)
    dangling = sorted(name for name in linked
                      if not (LIVE_WORKSPACE / name).is_file())
    return orphans, dangling


DREAMING_PLACEHOLDER = 'A memory trace surfaced, but details were unavailable in this run.'
DREAMING_REVIEW = 'memory/.dreams/dreams-review.json'


def _dreaming_quarantine_for(day):
    """Narratives the review gate held back for `day`, with their reasons.

    The gate is the source of truth for what was published. Only an explicit
    quarantine receipt for that day suppresses the stale-diary warning; a
    dreaming run that never produced anything leaves no receipt and still
    reports.
    """
    months = {name: i for i, name in enumerate(
        'January February March April May June July August September October November December'.split(), 1)}
    try:
        entries = json.loads((WS / DREAMING_REVIEW).read_text()).get('entries', {})
    except (OSError, ValueError, AttributeError):
        return []
    if not isinstance(entries, dict):
        return []
    held = []
    for entry in entries.values():
        if not isinstance(entry, dict) or entry.get('status') != 'quarantined':
            continue
        match = re.match(r'([A-Za-z]+) (\d{1,2}), (\d{4})', str(entry.get('date', '')))
        if not match or match.group(1) not in months:
            continue
        if date(int(match.group(3)), months[match.group(1)], int(match.group(2))) != day:
            continue
        if not isinstance(entry.get('reasons', []), list):
            entry = {**entry, 'reasons': []}
        held.append(entry)
    return held


def check_dreaming_narrative(r, *, now=None):
    """Judge the latest diary batch, independently of the cron's success status.

    This is an artifact check, not a verdict on candidate promotion or prose quality.
    Only the upstream diary section is parsed; deep-sleep metadata is not a narrative.
    """
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    diary = WS / 'DREAMS.md'
    if (WS / 'memory/.dreams/store-projection').is_file():
        result = subprocess.run(
            [sys.executable, str(_REPO_ROOT / 'ops/host/review_dreams.py'),
             '--workspace', str(WS), '--check'],
            capture_output=True, text=True, timeout=15, cwd=WS,
        )
        r.add('dreaming narrative', OK if result.returncode == 0 else WARNING,
              'reviewed store projection matches' if result.returncode == 0
              else 'reviewed store projection unavailable or out of sync')
        return
    if not diary.exists():
        return  # Workspaces without dreaming have no artifact contract.
    try:
        text = diary.read_text()
        section = re.search(
            r'<!-- openclaw:dreaming:diary:start -->(.*?)'
            r'<!-- openclaw:dreaming:diary:end -->', text, re.S)
        if not section:
            raise ValueError('missing diary section markers')
        entries = re.findall(r'^\*([^\n]+)\*\s*\n(.*?)(?=^---\s*$|\Z)',
                             section[1], re.M | re.S)
        months = {name: i for i, name in enumerate(
            'January February March April May June July August September October November December'.split(), 1)}
        batches = {}
        for stamp, body in entries:
            match = re.fullmatch(r'([A-Za-z]+) (\d{1,2}), (\d{4}) at .+', stamp)
            if not match or match[1] not in months:
                raise ValueError('unrecognized diary timestamp')
            day = date(int(match[3]), months[match[1]], int(match[2]))
            batches.setdefault(day, []).append(body.strip())
        if not batches:
            raise ValueError('no dated diary entries')
        now = now or datetime.now(timezone.utc)
        local = now.astimezone(ZoneInfo('Asia/Hong_Kong'))
        # 03:00 scheduled run, with an hour to finish before expecting today's artifact.
        expected = local.date() - timedelta(days=local.hour < 4)
        latest = max(batches)
        bodies = batches[latest]
        missing = sum(not body or body == DREAMING_PLACEHOLDER for body in bodies)
        problems = []
        if latest < expected:
            # A day whose only narratives were held back by the review gate
            # publishes no diary body on purpose. Calling that "stale" reports
            # a policy decision as a failure; a run that produced nothing has
            # no quarantine receipt and still warns.
            held = _dreaming_quarantine_for(expected)
            if held:
                reasons = sorted({reason for entry in held for reason in entry.get('reasons', [])})
                r.add('dreaming narrative', OK,
                      f'no published body for {expected}: {len(held)} entries quarantined '
                      f'by the review gate ({", ".join(reasons) or "no reason recorded"})')
                return
            problems.append(f'stale diary: latest {latest}, expected {expected}')
        if latest > local.date():
            problems.append(f'future diary date {latest}')
        if missing:
            problems.append(f'{missing}/{len(bodies)} latest entries empty or fallback placeholders')
        r.add('dreaming narrative', WARNING if problems else OK,
              '; '.join(problems) if problems else f'{latest}: {len(bodies)} non-placeholder entries')
    except (OSError, UnicodeError, ValueError) as exc:
        r.add('dreaming narrative', WARNING, f'diary unavailable: {exc}')


MEMORY_PROMOTION_LAG_BRIEFS = 3


def check_memory_promotion(r):
    """Dreaming is still promoting recent briefs into MEMORY.md (#2293).

    The nightly dreaming commit kept landing while the newest promoted source
    stayed at 09-25: four later briefs had not contributed one line, and the
    commit itself looked like every healthy one. MEMORY.md records where each
    promoted line came from (`source=memory/<date>-pre-open.md`), so the lag is
    readable without touching the ranking: newest promoted brief vs the briefs
    on disk. WARN only — recall quality is not a publish invariant.
    """
    memory = WS / 'MEMORY.md'
    if (WS / 'memory/.dreams/promotion-candidates.md').exists() or (
            memory.exists() and '## Reviewed Dreaming Memory' in memory.read_text()):
        r.add('memory promotion', OK,
              'explicit review gate: brief age is not a promotion health metric; '
              'inspect private review receipts for pending candidates')
        return
    briefs = sorted(p.name[:10] for p in (WS / 'memory').glob('20??-??-??-pre-open.md'))
    if not memory.exists() or not briefs:
        return
    promoted = sorted(set(re.findall(
        r'source=memory/(\d{4}-\d{2}-\d{2})-pre-open\.md', memory.read_text())))
    if not promoted:
        return  # this workspace does not promote briefs; nothing to lag behind
    newer = [day for day in briefs if day > promoted[-1]]
    if len(newer) > MEMORY_PROMOTION_LAG_BRIEFS:
        r.add('memory promotion', WARNING,
              f'newest brief promoted into MEMORY.md is {promoted[-1]}; '
              f'{len(newer)} later briefs ({newer[0]} … {newer[-1]}) have contributed nothing')
    else:
        r.add('memory promotion', OK,
              f'newest promoted brief {promoted[-1]} ({len(newer)} newer on disk)')


def check_memory_curation(r):
    """The memory is an index plus topic files; drift shows up as both halves.

    kcn's shape (2026-08-26): 「类似于我们 shared memory 那种 index+md 形式的维护，
    然后对照清理」. `MEMORY.md` is the index; `memory/*.md` are the topic files.
    A topic file nothing links to is a note that will never be recalled — the
    pile that has to be cleaned. A link pointing at a file that is gone is the
    same drift from the other side.

    Deliberately a REPORT, not a deletion, and deliberately not on a timer:
    which note is finished is a judgement, and a job that decides it by mtime
    would delete the one durable note somebody wrote three months ago and never
    had to touch again. WARN so it surfaces on every push without blocking one.
    """
    if not LIVE_WORKSPACE.is_dir():
        r.add('memory curation', OK, 'no live workspace on this host (skipped)')
        return
    orphans, dangling = _memory_curation_gaps()
    if orphans is None:
        r.add('memory curation', WARNING,
              'MEMORY.md is missing from the live workspace — the index is the '
              'entry point every session reads')
        return
    problems = []
    if orphans:
        problems.append(f'{len(orphans)} topic file(s) not in the index '
                        f'(e.g. {orphans[0]})')
    if dangling:
        problems.append(f'{len(dangling)} index link(s) resolve to nothing '
                        f'(e.g. {dangling[0]})')
    if problems:
        r.add('memory curation', WARNING, '; '.join(problems))
    else:
        r.add('memory curation', OK, 'index and topic files agree')


def check_benchmark_freshness(r):
    """The benchmark overlay must say how old its last point is.

    Retaining previous bars when a fetch returns empty is correct and silent.
    On 2026-08-26 the file was written at 00:03Z with HSI/HSTECH through 08-25
    and SPY still at 08-21 — two completed US sessions behind — and nothing
    said so anywhere: the equity curve drew today's book against a two-day-old
    benchmark and `regime.py` derived the US leverage regime from the same
    series.

    Read from the value stored AT WRITE TIME, not recomputed now. Recomputing
    would flag every HK evening between the 16:00 close and the next morning's
    fetch, which is not staleness — it is the schedule. A job that stops running
    altogether is a different failure and `check_host_cron_logs` owns it.
    """
    path = sidecar_dir(workspace_root(WS)) / 'benchmark.json'
    if not path.is_file():
        r.add('benchmark freshness', WARNING, 'assets/data/benchmark.json missing')
        return
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except Exception as e:  # noqa: BLE001
        r.add('benchmark freshness', WARNING, f'unreadable: {e}')
        return
    freshness = data.get('freshness')
    if not freshness:
        r.add('benchmark freshness', WARNING,
              'no freshness block — the writer predates it, so how stale the '
              'overlay is cannot be answered from the file')
        return
    stale = []
    for key, row in sorted(freshness.items()):
        behind = row.get('sessions_behind')
        expected = row.get('expected_lag_sessions') or 0
        if behind is None or behind <= expected:
            continue
        stale.append(f"{key} {behind} session(s) behind "
                     f"(last {row.get('last_session')}, normal {expected})")
    if stale:
        r.add('benchmark freshness', WARNING, '; '.join(stale))
    else:
        r.add('benchmark freshness', OK,
              ' · '.join(f"{k} @ {v.get('last_session')}"
                         for k, v in sorted(freshness.items())))


def _unthesised_holdings():
    """Active holdings with no canonical thesis document, by ticker."""
    try:
        from clawock.decision import theses as thesis_registry
        docs, _ = thesis_registry.load_registry(WS / 'memory' / 'theses')
        have = {str(doc.get('ticker')) for doc in docs}
        book = json.loads((portfolio_path(workspace_root(WS))).read_text(encoding='utf-8'))
    except Exception:      # noqa: BLE001 — a broken probe must not fail closed
        return []
    out = []
    for port in (book.get('portfolios') or {}).values():
        for holding in (port or {}).get('holdings') or []:
            ticker = str(holding.get('ticker') or '')
            shares = holding.get('shares') or 0
            if ticker and shares > 0 and ticker not in have:
                out.append(ticker)
    return sorted(out)


def check_research_artifacts(r):
    """Thesis, earnings and entry-gate artifacts must stay valid.

    An artifact whose stated verdict no longer matches the computed one, or whose
    schema broke, is an integrity failure. A due earnings review or an ungated
    position is the human's work queue, so it warns and never blocks a publish.
    """
    try:
        from clawock.evidence import research_surface
        result = research_surface.check()
    except Exception as e:  # noqa: BLE001 — a broken checker must not fail open
        r.add('research artifacts', CRITICAL, f'cannot validate: {e}')
        return
    counts = result['counts']
    tally = (f"{counts['theses']} theses · {counts['earnings_artifacts']} earnings · "
             f"{counts['entry_gates']} gates")
    if result['status'] == 'fail':
        r.add('research artifacts', CRITICAL, '; '.join(result['errors'][:4]))
    elif result['status'] == 'warn':
        r.add('research artifacts', WARNING,
              f"{tally} valid; open work: " + '; '.join(result['warnings'][:4]))
    elif not counts['theses'] and _unthesised_holdings():
        # "Zero valid artifacts" and "no open work" are the same sentence to a
        # validator and opposite facts to a reader — but say the RIGHT thing
        # about it. The first version of this branch claimed an empty research
        # layer held the add side shut; it does not, and the wrong text shipped
        # for one evening (#1075 → corrected same night).
        #
        # What is actually true: the canonical thesis registry is a KILL SWITCH.
        # Only `state ∈ {broken, damaged, weakening}` changes a number — it
        # zeroes the tranche. `intact` and "no document at all" size identically.
        # So an empty registry does not block anything; it means the switch has
        # never been armed, and the day a holding's story breaks there is nothing
        # to trip. Named per holding because that is the unit somebody would act
        # on.
        #
        # Entry gates and earnings artifacts are deliberately NOT part of this
        # condition: `research-governance.json` requires a gate only for
        # positions opened on or after `gate_required_from` (2026-07-27), and
        # every current holding predates it. Zero gates is the policy working,
        # not a gap — `ungated_positions` already warns about the real case.
        names = _unthesised_holdings()
        r.add('research artifacts', WARNING,
              f'{tally} valid; the thesis kill-switch is unarmed for '
              f'{len(names)} active holding(s) ({", ".join(names[:4])}'
              f'{"…" if len(names) > 4 else ""}) — nothing can trip when a '
              f'story breaks')
    else:
        r.add('research artifacts', OK, f'{tally} valid · no open research work')


FREE_POOL_AUDIT = Path("/root/logs/clawock-patrol/free-pool-audit.json")
FREE_POOL_INSTALLED = Path("/root/tools/agent-dispatch/opencode-fallback-models")


def check_free_pool_audit(r):
    """Read the supervisor's bounded audit; never put network work on a data push."""
    if not FREE_POOL_INSTALLED.exists():
        return  # CI and other hosts have no local patrol installation.
    try:
        report = json.loads(FREE_POOL_AUDIT.read_text())
        age = time.time() - report["checked_at"]
        if not 0 <= age <= 2 * 3600:
            raise ValueError("audit is stale (more than 2h old or future timestamp)")
        problems = report["issues"] + [f"{key}: {value}" for key, value in report["source_errors"].items()]
        if report["status"] != "ok" or problems:
            r.add('patrol free pool', WARNING, '; '.join(problems) or 'audit needs attention')
        else:
            r.add('patrol free pool', OK, f"catalog and free costs verified; audit age {age / 3600:.1f}h")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        r.add('patrol free pool', WARNING, f'audit unavailable: {exc}')


def check_data_plane_health(r):
    """Surface stale or sub-source-degraded data-plane files from build_status."""
    path = sidecar_dir(workspace_root(WS)) / 'overview.json'
    if not path.is_file():
        return
    try:
        bs = (json.loads(path.read_text(encoding='utf-8')) or {}).get('build_status')
    except Exception as exc:  # noqa: BLE001
        r.add('data-plane health', WARNING, f'overview.json unreadable: {exc}')
        return
    if not isinstance(bs, dict):
        return
    files = bs.get('files') or []
    stale = [f['name'] for f in files if isinstance(f, dict) and (f.get('present') is False or f.get('stale'))]
    degraded = [
        f"{f['name']} ({f.get('status_reason') or 'degraded'})"
        for f in files
        if isinstance(f, dict) and not f.get('stale') and f.get('present') is not False
        and f.get('health_state') == 'degraded'
    ]
    if stale or degraded:
        parts = []
        if stale:
            parts.append('stale: ' + ', '.join(stale))
        if degraded:
            parts.append('sub-source degraded: ' + '; '.join(degraded))
        r.add('data-plane health', WARNING, ' · '.join(parts))
    else:
        closed_note = f" · market closed (last {bs.get('last_trading_session')})" if bs.get('market_closed') else ''
        r.add('data-plane health', OK, f"{len(files)}/{len(files)} fresh{closed_note}")


def main():
    r = Result()
    # GitHub Secret Scanning + Push Protection own repository-wide credential
    # detection. The pre-commit hook still scans staged additions locally; do
    # not put the old full-tree git-grep back into this latency-sensitive hook.
    # A fresh snapshot per run: the memo is for the seconds this process lives,
    # not for a test session that calls main() twice against different stores.
    _cron_listing.cache_clear()

    checks = [
        check_baseline_files,
        check_root_allowlist,
        check_scripts_compile,
        check_portfolio_schema,
        check_instrument_registry,
        check_plan_json_schema,
        check_dashboard_buildable,
        check_peer_map_coverage,
        check_openclaw_doctor,
        check_decision_ledger,
        check_context_capability,
        check_cron_paths_exist,
        check_host_crontab_targets,
        check_host_cron_logs,
        check_publish_backlog,
        check_master_ci_conclusion,
        check_delivered_but_unarchived,
        check_outcome_ledger_receiving,
        check_weekly_reviews,
        check_fallback_chain_shape,
        check_codex_runtime,
        check_openclaw_model_config,
        check_model_chain_health,
        check_free_pool_audit,
        check_delivery_channel_health,
        check_delivery_chain_shape,
        check_generated_cron_docs,
        check_research_artifacts,
        check_brief_coverage,
        check_brief_read_budgets,
        check_live_plugin_rows,
        check_trading_calendar_horizon,
        check_macro_calendar_horizon,
        check_memory_index,
        check_dreaming_narrative,
        check_memory_promotion,
        check_memory_curation,
        check_benchmark_freshness,
        check_data_plane_health,
    ]
    for c in checks:
        try:
            c(r)
        except Exception as e:
            r.add(c.__name__, CRITICAL, f'check itself crashed: {e}')

    # Print report
    print('═' * 64)
    print(f'  python3 ops/system_check.py  · {r.ok_count()} ok · {r.warn_count()} warn · {r.critical_count()} critical')
    print('═' * 64)
    for name, severity, msg in r.checks:
        line = f'  {severity:14s}  {name:25s}'
        if msg:
            line += f'  {msg}'
        print(line)
    print('═' * 64)

    if r.critical_count() > 0:
        print(f'\n🚫 {r.critical_count()} critical failure(s) — push/commit BLOCKED')
        return 1
    if r.warn_count() > 0:
        print(f'\n⚠️  {r.warn_count()} warning(s) — push allowed but please review')
        return 2
    print('\n✅ all checks passed — system OK to publish')
    return 0


if __name__ == '__main__':
    sys.exit(main())
