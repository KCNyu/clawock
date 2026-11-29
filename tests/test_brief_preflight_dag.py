"""Runtime DAG contracts for the brief_preflight wave orchestrator (#916).

These tests drive the REAL ``main()`` against a throwaway workspace: every
``clawock`` subprocess is answered by an in-process recorder (no network, no
provider), fresh GH-Action sidecars keep the warn-only loaders silent, and the
extracted node functions are wrapped with a timeline recorder so wave barriers,
the parallelism cap, the NODE_ORDER issue joins and the step_timings ledger
detail are asserted against exactly the code production runs.

The workspace switch works through ``CLAWOCK_WORKSPACE`` plus a reload of every
module that freezes a workspace path at import time; monkeypatch restores both
the env var and the previous module objects afterwards.

Run: python3 -m pytest tests/test_brief_preflight_dag.py -q
"""
import importlib
import json
import subprocess
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]

# Modules that freeze WS-derived paths at import time, dependencies first and
# brief_preflight last, so its `from X import Y` bindings pick up reloaded
# objects.
RELOAD_TARGETS = (
    'clawock.instruments',
    'clawock.decision.risk',
    'clawock.decision.ledger',
    'clawock.decision.plans',
    'clawock.decision.theses',
    'clawock.evidence.research_surface',
    'clawock.portfolio.integrity',
    'clawock.market_data.peer_scan',
    'clawock.portfolio.fx',
    'clawock.harness.brief_preflight',
)

TODAY = '2026-08-25'

# Two boring legs: no guardrail breach, one non-leveraged US single for the
# SEC loop, known total_pnl values for the book arithmetic.
PORTFOLIO = {
    'portfolios': {
        'hk_stocks': {
            'total_pnl': 12345.67,
            'holdings': [
                {'ticker': '0700', 'name': 'Tencent', 'shares': 100,
                 'cost_basis': 300.0, 'current_price': 330.0},
                {'ticker': '9988', 'name': 'Alibaba', 'shares': 200,
                 'cost_basis': 80.0, 'current_price': 90.0},
            ],
        },
        'us_stocks': {
            'total_pnl': 2345.67,
            'holdings': [
                {'ticker': 'PLTR', 'name': 'Palantir', 'shares': 100,
                 'cost_basis': 10.0, 'current_price': 11.0},
                {'ticker': 'MSFT', 'name': 'Microsoft', 'shares': 50,
                 'cost_basis': 30.0, 'current_price': 31.0},
            ],
        },
    },
}

# clawock command -> (returncode, stdout). Anything absent succeeds silently;
# artifacts on disk are absent, so nodes take their "file not written" branch.
DEFAULT_PLAN = {
    'fx': (0, '{"rate": 7.81, "source": "TEST"}'),
    'filings': (0, '{"key_financials": {"Revenues": {}}}'),
    'daily-bars': (0, '3 bars added, 0 revised'),
    'catalysts': (0, '{"summary": {}}'),
    # The live-sources node's answer: both books read, nothing degraded.
    'live-sources': (0, '{"hk": {"degraded": []}, "us": {"degraded": []}}'),
}

SIDE_CARS = ('macro.json', 'sentiment.json', 'influencer_feed.json', 'em_news.json')


def _build_workspace(root):
    """Minimal book + config + freshly-stamped sidecars: zero background issues."""
    (root / 'config').mkdir(parents=True, exist_ok=True)
    # Every tracked engine-facing config comes along (the decision packet reads
    # several), EXCEPT watch-list.json: a populated watch list makes
    # watch_list.collect fetch live bars.
    for src in sorted((ROOT / 'config').glob('*.json')):
        if src.name == 'watch-list.json':
            continue
        (root / 'config' / src.name).write_text(src.read_text())
    # slot_for_job validates every contract profile, including message-template
    # paths, so the payloads tree must come along with the contract file.
    payloads = root / 'config' / 'cron-payloads'
    payloads.mkdir(exist_ok=True)
    for src in (ROOT / 'config' / 'cron-payloads').iterdir():
        if src.is_file():
            (payloads / src.name).write_text(src.read_text())
    (root / 'assets' / 'data').mkdir(parents=True, exist_ok=True)
    for name in SIDE_CARS:
        (root / 'assets' / 'data' / name).write_text(
            json.dumps({'generated_at': _fresh_stamp()}))
    (root / 'portfolio.json').write_text(json.dumps(PORTFOLIO))
    return root


def _fresh_stamp():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def _spawned_command(argv):
    """Which package command an argv spawns.

    Since #918 preflight spawns ``[sys.executable, '-m', 'clawock', <cmd>, …]``
    rather than the bare console script, so the command is no longer ``argv[1]``
    — and reading position 1 would silently classify every spawn as ``-m``,
    which is how the parallelism assertions below would go quietly vacuous.
    """
    argv = [str(a) for a in argv]
    if 'clawock' in argv:
        index = argv.index('clawock')
        if index + 1 < len(argv):
            return argv[index + 1]
    return argv[1] if len(argv) > 1 else argv[0]


def _filings_tickers(argv):
    """Tickers in a `filings` spawn (#918 batch mode: one spawn, N tickers)."""
    argv = [str(a) for a in argv]
    index = argv.index('clawock') + 2 if 'clawock' in argv else 1
    return [a for a in argv[index:] if not a.startswith('-')]


def _filings_response(argv, single_payload):
    """Mirror the CLI's contract: one ticker keeps its shape, N wrap in `batch`.

    The fake has to honour this, otherwise it silently answers a batch request
    with a single-ticker body and preflight files every US single as failed —
    which is a defect in the fake, and would read as a defect in the code.
    """
    tickers = _filings_tickers(argv)
    if len(tickers) <= 1:
        return single_payload
    return json.dumps({'batch': {t: json.loads(single_payload) for t in tickers}})


class _SpawnRecorder:
    """Stands in for subprocess.run and _run_clawock inside preflight."""

    def __init__(self, plan=None, delays=None):
        self.plan = plan or {}
        self.delays = delays or {}
        self.calls = []
        self.lock = threading.Lock()
        self.running = defaultdict(int)
        self.max_parallel_filings = 0

    def subprocess_run(self, argv, **kwargs):
        command = _spawned_command(argv)
        with self.lock:
            self.calls.append(('subprocess', command, list(argv)))
            self.running[command] += 1
            if command == 'filings':
                self.max_parallel_filings = max(
                    self.max_parallel_filings, self.running['filings'])
        try:
            time.sleep(self.delays.get(command, 0))
            rc, out = self.plan.get(command, (0, ''))
            if command == 'filings' and rc == 0:
                out = _filings_response(argv, out)
            return subprocess.CompletedProcess(argv, rc, stdout=out, stderr='')
        finally:
            with self.lock:
                self.running[command] -= 1

    def clawock(self, command, args=None, timeout=120):
        with self.lock:
            self.calls.append(('clawock', command, [command] + list(args or [])))
        time.sleep(self.delays.get(command, 0))
        rc, out = self.plan.get(command, (0, 'ok'))
        if rc == 0:
            return out, True
        return f'{command}-failed-marker', False


class _Timeline:
    """Per-node start/end monotonic stamps + concurrency tracking."""

    def __init__(self):
        self.lock = threading.Lock()
        self.start = {}
        self.end = {}
        self.count = defaultdict(int)
        self.running = 0
        self.max_parallel = 0

    def wrap(self, fn, name):
        def wrapped(*args, **kwargs):
            with self.lock:
                self.start[name] = time.monotonic()
                self.count[name] += 1
                self.running += 1
                self.max_parallel = max(self.max_parallel, self.running)
            try:
                return fn(*args, **kwargs)
            finally:
                with self.lock:
                    self.end[name] = time.monotonic()
                    self.running -= 1
        return wrapped


def run_stubbed_preflight(tmp_path, monkeypatch, *, plan=None, delays=None,
                          over_budget_reads=()):
    """Drive the real brief_preflight._collect() against a stubbed workspace."""
    ws = _build_workspace(Path(tmp_path))

    # Workspace switch without reload(): importlib.reload would re-execute the
    # ORIGINAL module object in place, poisoning every other holder of that
    # reference (a test module's collection-time import included). Instead the
    # current object is dropped from sys.modules so a FRESH one is created
    # against CLAWOCK_WORKSPACE, and afterwards the untouched originals are put
    # back — in sys.modules AND as parent-package attributes, because
    # `from clawock.harness import brief_preflight` reads the latter, not the
    # former. Modules first imported inside the window are dropped again.
    saved_modules = {name: sys.modules.get(name) for name in RELOAD_TARGETS}
    saved_keys = frozenset(sys.modules)
    saved_parent_attrs = {}
    for name in RELOAD_TARGETS:
        pname, _, pattr = name.rpartition('.')
        parent = sys.modules.get(pname)
        if parent is not None:
            saved_parent_attrs[name] = (parent, pattr,
                                        vars(parent).get(pattr, _MISSING))
    try:
        for name in RELOAD_TARGETS:
            sys.modules.pop(name, None)
        return _run_with_reloaded_modules(
            ws, monkeypatch, plan=plan, delays=delays,
            over_budget_reads=over_budget_reads)
    finally:
        created = [k for k in sys.modules if k not in saved_keys
                   and (k == 'clawock' or k.startswith('clawock.'))]
        for key in created:
            del sys.modules[key]
        for key in created:
            pname, _, pattr = key.rpartition('.')
            parent = sys.modules.get(pname)
            if parent is not None and pattr in vars(parent):
                delattr(parent, pattr)
        for name, module in saved_modules.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        for name, (parent, pattr, original) in saved_parent_attrs.items():
            current = vars(parent).get(pattr, _MISSING)
            if original is _MISSING:
                if current is not _MISSING:
                    delattr(parent, pattr)
            elif current is not original:
                setattr(parent, pattr, original)


_MISSING = object()


def _run_with_reloaded_modules(ws, monkeypatch, *, plan, delays,
                               over_budget_reads=()):
    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(ws))
    monkeypatch.setenv('TODAY', TODAY)
    for name in RELOAD_TARGETS:
        importlib.import_module(name)

    from clawock import sessions as trading_calendar
    from clawock.automation import workflow_outcomes

    pf = sys.modules['clawock.harness.brief_preflight']
    # This harness fixture exercises scheduling, not the book validator. The
    # dedicated integrity suite exercises the real gate against complete books.
    monkeypatch.setattr(pf.portfolio_integrity, 'require_publishable_book',
                        lambda *args, **kwargs: {'ok': True, 'warn_count': 0})

    if over_budget_reads:
        real_report = pf.brief_decision_packet.read_budget_report

        def _report_with_over_budget(packet):
            report = real_report(packet)
            report['over_budget'] = list(over_budget_reads)
            return report

        monkeypatch.setattr(pf.brief_decision_packet, 'read_budget_report',
                            _report_with_over_budget)

    recorder = _SpawnRecorder(plan=dict(plan or DEFAULT_PLAN), delays=delays or {})
    monkeypatch.setattr(pf.subprocess, 'run', recorder.subprocess_run)
    monkeypatch.setattr(pf, '_run_clawock', recorder.clawock)
    # Both markets open: the holiday gate must not skip the run.
    monkeypatch.setattr(trading_calendar, 'closed_reason', lambda market, d=None: None)
    # research_surface's HK results probe would otherwise hit Tencent.
    monkeypatch.setattr(pf, '_fetch_hk_results_notices', lambda ticker: [])

    timeline = _Timeline()
    for name in pf.NODE_ORDER:
        monkeypatch.setattr(pf, name, timeline.wrap(getattr(pf, name), name))
    monkeypatch.setattr(
        pf, 'compute_decision_metrics',
        timeline.wrap(pf.compute_decision_metrics, '_decision_metrics'))

    stage_calls = []

    def _stage_spy(job_name, stage, status, **kwargs):
        stage_calls.append({'job': job_name, 'stage': stage,
                            'status': status, 'kwargs': kwargs})
        return {}

    monkeypatch.setattr(workflow_outcomes, 'record_stage', _stage_spy)

    exit_code = pf._collect([])
    ctx_path = ws / 'memory' / '.tmp' / f'brief-context-{TODAY}.json'
    context = json.loads(ctx_path.read_text())
    return SimpleNamespace(exit_code=exit_code, context=context,
                           issues=context['issues'], stage_calls=stage_calls,
                           timeline=timeline, recorder=recorder, workspace=ws,
                           pf=pf)


def test_an_over_budget_read_warning_keeps_one_generation_everywhere(
        tmp_path, monkeypatch):
    """#3402: the read-budget warning is appended after the packet is compiled.

    ``context['issues']`` is the list the preflight appends to, so the append
    changes the generation id. The bundle must be stamped with the id computed
    after that append and the decision packet must carry the same id; otherwise
    ``write_run_bundle`` rejects the packet as cross-generation and every
    preflight with an over-budget read exits 2.
    """
    run = run_stubbed_preflight(
        tmp_path, monkeypatch, over_budget_reads=('summary',))
    # The warning itself makes the run a warning (exit 1); exit 2 is the
    # fatal context-boundary failure this test guards against.
    assert run.exit_code == 1, f'preflight failed: {run.stage_calls}'
    assert any('超出预算' in issue for issue in run.issues), run.issues

    from clawock.context import brief as brief_context
    from clawock.decision import packet as packet_mod

    ctx_path = run.workspace / 'memory' / '.tmp' / f'brief-context-{TODAY}.json'
    manifest_path = ctx_path.with_suffix('') / 'manifest.json'
    assert brief_context.validate_run_bundle(ctx_path, manifest_path) == []
    packet = packet_mod.read_packet(manifest_path)
    assert packet['_meta']['generation_id'] == run.context['generation_id']


def _final_preflight_stage(run):
    finals = [s for s in run.stage_calls
              if s['stage'] == 'preflight' and s['status'] in ('success', 'warning')]
    assert finals, f'no final preflight stage recorded: {run.stage_calls}'
    return finals[-1]


def test_wave_nodes_execute_exactly_once_and_respect_edges(tmp_path, monkeypatch):
    run = run_stubbed_preflight(tmp_path, monkeypatch, delays=_stagger_delays())
    tl, pf = run.timeline, run.pf

    wanted = set(pf.NODE_ORDER) | {'_decision_metrics'}
    assert set(tl.count) == wanted, 'every node must run exactly once'
    assert all(v == 1 for v in tl.count.values()), dict(tl.count)

    # quant → t0 (ATR), quant → quant-review/cross-factor (history/artifacts)
    assert tl.start['t0_node'] >= tl.end['quant_node']
    assert tl.start['quant_review_node'] >= tl.end['quant_node']
    assert tl.start['cross_factor_node'] >= tl.end['quant_node']
    # em-news + catalysts complete before news-evidence builds its graph,
    # and cross-factor's rewrite of cross_sectional_factor.json lands before
    # news-evidence reads it for the confirmation gate (J-P1-1)
    assert tl.start['news_evidence_node'] >= tl.end['cross_factor_node']
    assert tl.start['news_evidence_node'] >= max(tl.end['em_news_node'],
                                                 tl.end['catalysts_node'])
    # evidence page rebuilds only after quant-review + cross-factor finalize
    assert tl.start['evidence_node'] >= max(tl.end['quant_review_node'],
                                            tl.end['cross_factor_node'])
    # t0-review reconciles t0's history jsonl
    assert tl.start['t0_review_node'] >= tl.end['t0_node']
    # determinism edge: regime FINISHES before benchmark STARTS (#916 §1.2)
    assert tl.start['benchmark_node'] >= tl.end['regime_node']
    # regime reads QQQ/SPY closes from the bar store daily-bars refreshes (#1893)
    assert tl.start['regime_node'] >= tl.end['daily_bars_node']
    # settle reads the canonical bar store, so bars finish first
    assert tl.start['_decision_metrics'] >= tl.end['daily_bars_node']

    # SEC filings stay strictly serial inside collect_us_fundamentals — and
    # since #918 they are one spawn for the whole list, not one spawn per
    # ticker: the SEC throttle is an in-process `_last_call`, so N spawns would
    # each hold their own limiter.
    assert run.recorder.max_parallel_filings == 1
    filings_spawns = [argv for kind, command, argv in run.recorder.calls
                      if kind == 'subprocess' and command == 'filings']
    assert len(filings_spawns) == 1, (
        f'filings spawned {len(filings_spawns)} times; batch mode means once')
    assert len(_filings_tickers(filings_spawns[0])) > 1, (
        'fixture no longer exercises the batch path')

    assert run.exit_code == 0
    assert run.issues == []


def test_max_parallelism_never_exceeds_two(tmp_path, monkeypatch):
    run = run_stubbed_preflight(tmp_path, monkeypatch, delays=_stagger_delays())

    assert run.timeline.max_parallel <= 2, '_run_wave must cap workers at 2'
    assert run.timeline.max_parallel >= 2, (
        'waves never actually ran two nodes concurrently — the schedule '
        'degenerated to serial')


def test_issues_order_is_deterministic_regardless_of_completion_order(tmp_path, monkeypatch):
    expected = [
        'SEC EDGAR PLTR failed',
        'SEC EDGAR MSFT failed',
        'FX fallback used: UNAVAILABLE: provider down',
        'daily bar refresh failed',
        'catalysts fetch failed',
        'benchmark history fetch failed',
        'news evidence graph failed',
    ]
    failures = {
        'fx': (1, 'provider down'),
        'filings': (1, 'sec down'),
        'daily-bars': (1, ''),
        'catalysts': (1, 'cat down'),
        'news-evidence': (1, 'graph down'),
        'benchmark': (1, ''),
        'live-sources': DEFAULT_PLAN['live-sources'],
    }
    # Two opposite delay profiles scramble completion order within each wave;
    # the context issues must come out in NODE_ORDER both times (#916).
    fast_first = {'analyze-us': 0.01, 'filings': 0.02, 'fx': 0.30,
                  'daily-bars': 0.25, 'catalysts': 0.01,
                  'news-evidence': 0.20, 'benchmark': 0.01}
    slow_first = {'analyze-us': 0.05, 'filings': 0.01, 'fx': 0.01,
                  'daily-bars': 0.03, 'catalysts': 0.30,
                  'news-evidence': 0.25, 'benchmark': 0.20}

    seen = []
    for delays in (fast_first, slow_first):
        run = run_stubbed_preflight(tmp_path, monkeypatch,
                                    plan=failures, delays=delays)
        assert run.exit_code == 1
        assert run.issues == expected, run.issues
        assert _final_preflight_stage(run)['status'] == 'warning'
        # No cached rate either: the legs stay, the combined totals do not (#3183).
        book = run.context['book_totals']
        assert book['fx_used'] is None and book['usd_base_total'] is None
        assert book['hk_pnl_hkd'] is not None
        seen.append(run.context['issues'])

    assert seen[0] == seen[1]


def test_step_timings_recorded_in_preflight_stage(tmp_path, monkeypatch):
    run = run_stubbed_preflight(tmp_path, monkeypatch)
    final = _final_preflight_stage(run)

    timings = final['kwargs']['step_timings']
    assert set(timings) == set(run.pf.NODE_ORDER), (
        'step_timings must carry exactly one entry per node')
    for name, entry in timings.items():
        assert set(entry) == {'ok', 'wall_s'}, (name, entry)
        assert entry['ok'] is True, name
        assert isinstance(entry['wall_s'], float) and entry['wall_s'] >= 0.0
    # earlier pending/skipped stages carry no step_timings detail
    pendings = [s for s in run.stage_calls if s['status'] == 'pending']
    assert pendings and all('step_timings' not in s['kwargs'] for s in pendings)


def _stagger_delays():
    """Long enough to force overlap inside waves; short enough to stay fast."""
    return {
        'analyze-us': 0.02, 'analyze-hk': 0.02, 'filings': 0.03,
        'fx': 0.18, 'peer-scan': 0.05, 'daily-bars': 0.15,
        'portfolio-risk': 0.20, 'regime': 0.12, 'quant': 0.25,
        'em-news': 0.08, 'catalysts': 0.06, 'peer-residual': 0.10,
        'quant-review': 0.10, 'cross-factor': 0.12, 't0': 0.08,
        'news-evidence': 0.10, 'benchmark': 0.05,
        't0-review': 0.06, 'evidence': 0.05,
    }


def test_a_live_source_gap_is_carried_to_the_model_not_raised_as_a_failed_preflight(
    tmp_path, monkeypatch
):
    """Any preflight issue exits the brief preflight 1, which the cron reads
    as a failed tool; a news feed that timed out is not that. It rides in
    `live_information` (and the packet's source health) instead. The command
    itself failing is still an issue."""
    answer = {'us': {'degraded': ['Google新闻（TimeoutError）'], 'summary': {}},
              'hk': {'degraded': [], 'summary': {}}}
    run = run_stubbed_preflight(tmp_path, monkeypatch, plan={
        **DEFAULT_PLAN, 'live-sources': (0, json.dumps(answer, ensure_ascii=False))})
    assert run.exit_code == 0 and run.issues == []
    assert run.context['live_information']['us']['degraded'] == ['Google新闻（TimeoutError）']
    spawned = [argv for kind, command, argv in run.recorder.calls if command == 'live-sources']
    assert len(spawned) == 1 and 'hkexnews,sec_fulltext,google_news,yahoo_rss,deepseek_search' in spawned[0]

    broken = run_stubbed_preflight(tmp_path, monkeypatch, plan={
        **DEFAULT_PLAN, 'live-sources': (1, '')})
    assert broken.issues == ['live sources failed']


@pytest.mark.parametrize('failed', [('analyze-us',), ('analyze-hk',),
                                    ('analyze-us', 'analyze-hk')])
def test_failed_price_refresh_replaces_old_context_and_stops_before_snapshot(
    failed, tmp_path, monkeypatch
):
    # Re-run the same date after a successful generation. Publishers must see
    # the failure rather than the earlier book and decision packet.
    prior = run_stubbed_preflight(tmp_path, monkeypatch)
    snapshot = tmp_path / 'memory' / 'snapshots' / f'{TODAY}.json'
    snapshot_before = snapshot.read_bytes(), snapshot.stat().st_mtime_ns
    manifest_path = (tmp_path / 'memory' / '.tmp' /
                     f'brief-context-{TODAY}' / 'manifest.json')
    assert 'decision_packet' in json.loads(manifest_path.read_text())['tools']
    plan = {**DEFAULT_PLAN, **{command: (1, '') for command in failed}}
    run = run_stubbed_preflight(tmp_path, monkeypatch, plan=plan)

    assert run.exit_code == 1
    assert run.context['status'] == 'price_refresh_failed'
    assert len(run.issues) == len(failed)
    assert set(run.timeline.count) == {'analyze_us', 'analyze_hk'}
    assert run.timeline.start['analyze_hk'] >= run.timeline.end['analyze_us']
    assert 'portfolio' not in run.context and 'book_totals' not in run.context
    assert run.context['generation_id'] != prior.context['generation_id']
    assert (snapshot.read_bytes(), snapshot.stat().st_mtime_ns) == snapshot_before
    manifest = json.loads((tmp_path / 'memory' / '.tmp' /
                           f'brief-context-{TODAY}' / 'manifest.json').read_text())
    assert manifest['generation_id'] == run.context['generation_id']
    assert manifest['tools'] == {}
    final = run.stage_calls[-1]
    assert final['status'] == 'failed'
    assert final['kwargs']['reason'] == 'price_refresh_failed'
    assert set(final['kwargs']['step_timings']) == {'analyze_us', 'analyze_hk'}
