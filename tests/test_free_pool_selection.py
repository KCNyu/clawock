"""Dynamic candidates take effect without editing the seed; bad evidence cannot pay for inference."""
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import subprocess
import time
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / 'ops/host/agent-dispatch'


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


select = module('selection', DIR / 'select-free-models.py')
probe = module('candidate_probe', DIR / 'probe-free-candidates.py')
SEED = 'opencode/space-bunny-free'
NEW = 'opencode/new-free'


@pytest.fixture
def evidence(tmp_path):
    pool = tmp_path / 'pool'
    pool.write_text(SEED + '\n')
    report = {'checked_at': time.time(), 'policy_version': select.audit.POLICY_VERSION,
              'source_errors': {}, 'selection_ready': True, 'status': 'ok',
              'pool_hashes': select.audit.identity([pool, pool]),
              'models': [{'model': m, 'in_catalog': True, 'in_zen': True,
                          'catalog_cost': 'zero', 'metadata_cost': 'zero'} for m in (SEED, NEW)]}
    return pool, report


def test_new_candidate_is_selected_without_seed_write(evidence):
    pool, report = evidence
    before = pool.read_bytes()
    available = select.eligible(report, pool, time.time())
    selected, reasons = select.choose([SEED], available, {'mode': 'automatic', 'max_models': 9, 'exploration_position': 1})
    assert selected == [SEED, NEW]
    assert 'automatic discovery' in reasons[NEW]
    assert pool.read_bytes() == before


@pytest.mark.parametrize('field,value', [('catalog_cost', 'nonzero'), ('catalog_cost', 'unknown'),
                                        ('metadata_cost', 'nonzero'), ('in_zen', False), ('in_catalog', False)])
def test_bad_or_missing_primary_evidence_removes_a_seed(evidence, field, value):
    pool, report = evidence
    report['models'][0][field] = value
    assert select.eligible(report, pool, time.time()) == [NEW]


def test_missing_secondary_price_is_allowed_but_retirement_never_is(evidence):
    pool, report = evidence
    report['models'][0]['metadata_cost'] = 'unknown'
    report['models'][1]['model'] = 'opencode/nemotron-3-ultra-free'
    assert select.eligible(report, pool, time.time()) == [SEED]


@pytest.mark.parametrize('kind', ['stale', 'failure', 'seed_changed', 'old_policy', 'missing'])
def test_invalid_snapshot_blocks_instead_of_reverting_to_static_seed(evidence, kind):
    pool, report = evidence
    if kind == 'stale':
        report['checked_at'] = time.time() - select.audit.STALE - 1
    elif kind == 'failure':
        report['source_errors'] = {'zen': 'HTTP 429'}
    elif kind == 'seed_changed':
        pool.write_text(SEED + '\n# drift')
    elif kind == 'old_policy':
        report['policy_version'] = 1
    else:
        report = {}
    with pytest.raises(ValueError):
        select.eligible(report, pool, time.time())


def test_recent_evidence_moves_answering_seeds_ahead_of_blocked_ones():
    seeds = [f'opencode/seed-{i}-free' for i in range(3)]
    history = {seeds[0]: {'ok': 0, 'rate_limited': 4},
               seeds[1]: {'ok': 4, 'rate_limited': 0},
               seeds[2]: {'ok': 1, 'rate_limited': 1}}
    selected, reasons = select.choose(seeds, seeds, {'mode': 'automatic', 'max_models': 9,
                                                     'exploration_position': 1}, history=history)
    # Positive evidence first; a two-attempt sample stays neutral; a 0/4 seed sinks.
    assert selected == [seeds[1], seeds[2], seeds[0]]
    assert '4 ok, 0 rate-limited' in reasons[seeds[1]]
    assert 'no recent pool evidence' in reasons[seeds[2]]
    assert '0 ok, 4 rate-limited' in reasons[seeds[0]]


def test_a_short_record_cannot_reorder_seeds():
    seeds = [f'opencode/seed-{i}-free' for i in range(2)]
    history = {seeds[0]: {'ok': 0, 'rate_limited': 2}}
    assert select.choose(seeds, seeds, {'mode': 'automatic', 'max_models': 9,
                                        'exploration_position': 1}, history=history)[0] == seeds


def test_newcomer_keeps_its_exploration_slot_after_seed_reorder():
    seeds = [f'opencode/seed-{i}-free' for i in range(2)]
    history = {seeds[0]: {'ok': 0, 'rate_limited': 4},
               seeds[1]: {'ok': 4, 'rate_limited': 0}}
    selected, _ = select.choose(seeds, seeds + [NEW], {'mode': 'automatic', 'max_models': 9,
                                                       'exploration_position': 1}, history=history)
    assert selected == [seeds[1], NEW, seeds[0]]


def test_recent_history_reads_finished_attempts_only(tmp_path):
    tasks = tmp_path / 'tasks'
    (tasks / 'patrol-x').mkdir(parents=True)
    (tasks / 'patrol-x' / 'run.log').write_text(
        '---- 2026-11-11 09:00:00 attempt 1/3 (task) cap=300s session=- model=opencode/a\n'
        '---- 2026-11-11 09:00:01 attempt 1 (task) rc=1 kind=rate_limited session=-\n'
        '---- 2026-11-11 09:01:00 attempt 2/3 (task) cap=300s session=- model=opencode/b\n'
        '---- 2026-11-11 09:01:01 attempt 2 (task) rc=0 kind=ok session=-\n'
        '---- 2026-10-01 09:00:00 attempt 1/3 (task) cap=300s session=- model=opencode/a\n'
        '---- 2026-10-01 09:00:01 attempt 1 (task) rc=0 kind=ok session=-\n'
        '---- 2026-11-11 09:02:00 attempt 3/3 (task) cap=300s session=- model=opencode/c\n'
        '---- 2026-11-11 09:02:01 attempt 3 (task) rc=1 kind=error session=-\n')
    now = time.mktime(time.strptime('2026-11-11 10:00:00', '%Y-%m-%d %H:%M:%S'))
    assert select.recent_history(tasks, now) == {
        'opencode/a': {'ok': 0, 'rate_limited': 1},
        'opencode/b': {'ok': 1, 'rate_limited': 0},
    }


def test_capacity_rotates_newcomers_and_seed_only_is_safe_rollback():
    seeds = [f'opencode/seed-{i}-free' for i in range(9)]
    available = seeds + [NEW, 'opencode/another-free']
    settings = {'mode': 'automatic', 'max_models': 9, 'exploration_position': 1}
    first, _ = select.choose(seeds, available, settings, 0)
    second, _ = select.choose(seeds, available, settings, 1)
    assert len(first) == len(second) == 9 and first[0] == second[0] == seeds[0]
    assert first[1] != second[1]
    assert select.choose(seeds, available, {**settings, 'mode': 'seed-only'})[0] == seeds
    with pytest.raises(ValueError):
        select.choose(seeds, available, {**settings, 'mode': 'paused'})


def test_explicit_model_cannot_bypass_and_filter_observes_changed_evidence(evidence, tmp_path):
    pool, report = evidence
    report_path = tmp_path / 'report.json'
    report_path.write_text(json.dumps(report))
    command = ['python3', str(DIR / 'select-free-models.py'), '--pool', str(pool), '--report', str(report_path),
               '--history', str(tmp_path / 'history')]
    r = subprocess.run(command, capture_output=True, text=True, timeout=5)
    assert r.returncode == 0 and json.loads(r.stdout)['models'] == [SEED, NEW]
    assert (tmp_path / 'free-pool-selection.json').exists()
    report['models'][0]['catalog_cost'] = 'nonzero'
    report_path.write_text(json.dumps(report))
    r = subprocess.run(command + ['--filter', SEED + ',' + NEW], capture_output=True, text=True, timeout=5)
    assert r.returncode == 0 and r.stdout.strip() == NEW
    r = subprocess.run(command + ['--prefer', SEED], capture_output=True, text=True, timeout=5)
    assert r.returncode == 2 and not r.stdout


def test_big_pickle_is_the_only_non_suffixed_exception():
    assert select.CHECKER.validate(['opencode/big-pickle'])
    for bad in ('opencode/big-pickle-paid', 'opencode/gpt-paid', 'other/big-pickle', *select.CHECKER.RETIRED):
        with pytest.raises(ValueError):
            select.CHECKER.validate([bad])


def test_tool_proof_rejects_a_string_and_failed_tool():
    text = {'type': 'text', 'part': {'text': 'PROBE-OK'}}
    fake = {'type': 'text', 'part': {'text': 'TOOL-PROBE-OK'}}
    tool = {'type': 'tool_use', 'part': {'tool': 'bash', 'state': {'status': 'completed',
            'input': {'command': 'echo TOOL-PROBE-OK'}, 'output': 'TOOL-PROBE-OK\n'}}}
    assert probe.verdict([text, fake], 0) == 'unverified'
    assert probe.verdict([tool, text], 0) == 'verified_tool'
    assert probe.verdict([tool, text], 1) == 'unverified'
    tool['part']['state']['status'] = 'error'
    assert probe.verdict([tool, text], 0) == 'unverified'
    assert probe.verdict([], 124) == 'timeout_unknown'
    assert probe.verdict([{'type': 'error', 'error': {'message': 'FreeUsageLimitError 429'}}], 0) == 'rate_limited'


def test_a_probe_rate_limited_in_the_log_is_not_a_timeout():
    # opencode retries a refused call silently; only its log (--print-logs) says why it timed out.
    line = ('timestamp=2026-10-16T13:45:00.820Z level=ERROR run=x message="stream error" providerID=opencode '
            'modelID=deepseek-v4.1-flash-free session.id=ses_x small={} agent={} mode=primary '
            'error.error="AI_APICallError: Rate limit exceeded. Please try again later."')
    assert probe.verdict([], 124, line.format('false', 'build')) == 'rate_limited'
    # The session-title call failing alone says nothing about the probe itself.
    assert probe.verdict([], 124, line.format('true', 'title')) == 'timeout_unknown'


def test_completed_tool_with_provider_thinking_terminator_is_verified():
    # Observed in the first scheduled big-pickle probe; no new inference needed.
    text = {'type': 'text', 'part': {'text': '</think>PROBE-OK'}}
    tool = {'type': 'tool_use', 'part': {'tool': 'bash', 'state': {'status': 'completed',
            'input': {'command': 'echo TOOL-PROBE-OK'}, 'output': 'TOOL-PROBE-OK\n'}}}
    assert probe.verdict([tool, text], 0) == 'verified_tool'
    assert probe.verdict([text], 0) == 'unverified'
    assert probe.verdict([tool, text], 1) == 'unverified'
    tool['part']['state']['status'] = 'error'
    assert probe.verdict([tool, text], 0) == 'unverified'


def test_probe_window_frequency_and_failure_backoff_leave_other_candidates_a_turn():
    now = datetime.now(ZoneInfo('Asia/Shanghai')).replace(hour=4, minute=0, second=0).timestamp()
    assert probe.next_model([SEED, NEW], {}, now) is None
    day = datetime.fromtimestamp(now, ZoneInfo('Asia/Shanghai')).replace(hour=10).timestamp()
    assert probe.next_model([SEED, NEW], {'last_run': day - 30}, day) is None
    state = {'models': {SEED: {'next_at': day + 86400, 'checked_at': day - 86400}}}
    assert probe.next_model([SEED, NEW], state, day) == NEW


def test_dispatch_and_runner_use_selector_for_real_inference():
    dispatch = (DIR / 'dispatch.sh').read_text()
    runner = (DIR / 'run-agent.sh').read_text()
    assert 'POOL_SELECTION=$(python3 "$helper_dir/select-free-models.py"' in dispatch
    assert '>"$DIR/free-pool-selection.json"' in dispatch
    assert 'FREE_POOL_REPORT=$(printf %q "$FREE_POOL_REPORT")' in dispatch
    attempt_loop = runner.split('# ---- attempts ', 1)[1]
    assert attempt_loop.index('--filter "$pool_csv"') < attempt_loop.index('  run_attempt "$cap"')


def test_patrol_promotes_answering_discoveries_and_rotates_challengers(tmp_path):
    blocked, other = 'opencode/blocked-free', 'opencode/another-free'
    seeds = [SEED, blocked]
    available = seeds + [NEW, other]
    settings = {'mode': 'automatic', 'max_models': 3, 'exploration_position': 1}
    log = tmp_path / 'task' / 'run.log'
    log.parent.mkdir()
    now = time.time()
    stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now - 60))
    log.write_text(''.join(
        f'---- {stamp} attempt 1/3 (task) cap=300s session=- model={model}\n'
        f'---- {stamp} attempt 1 (task) rc={rc} kind={kind} session=-\n'
        for model, rc, kind in [(blocked, 1, 'rate_limited'), (NEW, 0, 'ok'), (SEED, 124, 'error')]))
    history = select.recent_history(tmp_path, now, select.PATROL_WINDOW, patrol=True)
    assert select.choose(seeds, available, settings, 0, history)[0] == [SEED, other, blocked]
    models, reasons = select.choose(seeds, available, settings, 0, history, patrol=True)
    assert models == [NEW, other, SEED]
    assert '1 timeout' in reasons[SEED] and 'reserve' in reasons[SEED]
    assert select.choose(seeds, available, dict(settings, mode='seed-only'), 0, history, patrol=True)[0] == seeds
    later = select.recent_history(tmp_path, now + 1800, select.PATROL_WINDOW, patrol=True)
    assert not later[blocked]['cooling']
    assert {select.choose(seeds, available, settings, i, later, patrol=True)[0][0]
            for i in range(12)} == set(available)
    assert NEW not in select.choose(seeds, seeds + [other], settings, 0, later, patrol=True)[0]


@pytest.mark.parametrize("field,value", [
    ("source_errors", {"catalog": "down"}), ("selection_ready", False), ("checked_at", 0),
    ("sources_ready", False), ("pool_hashes", ["a", "b"]), ("metadata_cost", "unknown"),
    ("catalog_cost", "unknown"), ("zen_cost", "nonzero"), ("free_verified", False),
])
def test_patrol_admission_without_cursor_writes(evidence, field, value):
    pool, report = evidence
    report.update(sources_ready=True)
    for row in report["models"]:
        row.update(free_verified=True)
    path = pool.with_name("audit.json")
    for invalid in (True, False):
        snapshot = json.loads(json.dumps(report))
        for row in snapshot["models"]:
            (snapshot if field in snapshot else row)[field] = value if invalid else (
                snapshot.get(field, row.get(field, "unknown")))
        path.write_text(json.dumps(snapshot))
        run = subprocess.run(["python3", DIR / "select-free-models.py", "--patrol", "--check-admission",
                              "--report", path, "--pool", pool], capture_output=True, text=True)
        assert run.returncode == (2 if invalid else 0)
        assert run.stdout.strip() == (str(select.audit.RETRY) if invalid else "")
        assert not path.with_name("free-pool-selection.json").exists()


def test_two_full_scans_then_rotate_and_recover(tmp_path):
    models = [f"opencode/x{i}-free" for i in range(9)]
    state = {}
    probes = []
    for i in range(7):
        now = 10000 + i * 900
        order, limit = select.sample_order(models, state, now)
        assert limit == (2 if 2 <= i <= 5 else 0)
        if limit:
            probes.extend(order[:limit])
        attempts = [dict(MODEL=m, AKIND="rate_limited", SCAN="probe" if limit else "full")
                    for m in order[:limit or None]]
        for _ in range(2):
            select.record(state, str(i), attempts, now, True)
            assert state["refused"] == i + 1
        assert now < select.next_retry(state, now, 600, 900) <= now + 900
    assert len(set(probes)) == 8
    select.record(state, "answered", [dict(MODEL=models[0], AKIND="ok")], 16000, False)
    assert state["models"][models[0]]["success"] == 16000
    assert select.sample_order(models, state, 16100) == (models, 0)


@pytest.mark.parametrize("hint,expected", [("11300", 11300), ("11900", 11500),
                                           ("bad", 11500), ("", 11500), ("999999999999", 11500)])
def test_fixed_or_moving_reset(hint, expected):
    state = {}
    for now, reset in [(10000, "11300"), (10600, hint)]:
        select.record(state, str(now), [dict(MODEL=SEED, AKIND="rate_limited",
                                             RESET_AT=reset, SCAN="full")], now, True)
    assert select.next_retry(state, now, 600, 900) == expected
    if hint == "11300":
        assert select.sample_order([NEW, SEED], state, expected)[0][0] == SEED


def test_next_retry_ignores_retired_models_and_avoids_straddle_burst():
    state = {
        "refused": 3,
        "full_at": 10000,
        "models": {
            "opencode/retired-free": {"reset": 14300, "stable": True, "refused": 3},
            SEED: {"reset": 0, "stable": False, "refused": 3},
        },
    }
    # Straddling full_at + FULL_SCAN (14200 < 14207) without active hints waits 60s, not 1s.
    assert select.next_retry(state, 14207, 600, 900, active_models={SEED}) == 14267
    # Active retired model excluded; non-straddle uses bounded cap 900s.
    state["full_at"] = 14000
    assert select.next_retry(state, 14100, 600, 900, active_models={SEED}) == 15000
