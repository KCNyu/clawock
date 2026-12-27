"""Publication contract for the generated dashboard screenshots workflow."""
import json
import sys
from pathlib import Path

import pytest

from workflow_contract_helpers import assert_validator_step, step_block, step_run, steps, staged_paths


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github' / 'workflows' / 'screenshot-refresh.yml'


def _steps():
    return steps(WORKFLOW)


def _step_block(name):
    return step_block(WORKFLOW, name)


def _step_run(name):
    return step_run(WORKFLOW, name)


def test_screenshots_are_validated_and_exactly_staged_before_publish():
    names = [name for _, name in _steps()]
    generate = 'Capture win-rate chart + social card'
    validate = 'Validate screenshots'
    commit = 'Commit if changed'
    assert names.index(generate) < names.index(validate) < names.index(commit)

    assert_validator_step(WORKFLOW, validate, 'screenshots')

    # The staged set is a contract: the two PNGs always, the GIF only on manual
    # dispatch, the DSH shot only when a DSH origin was provided (same
    # conditional pattern as the GIF, evaluated in the compose step), and
    # exactly the README metrics files and the two-book card drawn from the
    # same published dashboard. No other path may creep in (this was
    # relaxed to any(...) once and had to be pinned back). The step moved to
    # the clawock-commit composite in #806, so the list is now read from the
    # env var the workflow computes rather than from `git add` lines — same
    # contract, one indirection.
    assert staged_paths(WORKFLOW, commit) == [
        'site/assets/shadow-backtest.png',
        'site/assets/social-card.png',
        'site/assets/dashboard.gif',
        'site/assets/dashboard-still.png',
        'README.zh.md',
        'README.md',
        'site/assets/books.svg',
        'site/assets/books-narrow.svg',
        'site/assets/dsh-decision-mind.png',
    ]

    assert 'data-paths: assets/data/readme_metrics.json' in _step_block(commit)
    assert 'GH_TOKEN: ${{ github.token }}' in _step_block(commit)

    # And the GIF must still be conditional on a manual dispatch — the composite
    # takes a flat list, so the condition lives in the step that builds it.
    composer = _step_run('Compose the commit target')
    assert "github.event_name }}\" = \"workflow_dispatch\"" in composer
    assert 'site/assets/dashboard.gif' in composer.split('workflow_dispatch', 1)[1]


def test_metrics_step_tolerates_only_the_no_change_exit_code():
    """refresh_readme_metrics.py exits 0 = changed / 1 = no change / 2 = error.

    A quiet week (exit 1) is normal and must not fail the workflow; any other
    failure must still fail the step loudly instead of being masked.
    """
    metrics_run = _step_run('Recompute README metrics')
    assert '|| [ $? -eq 1 ]' in metrics_run, metrics_run
    assert '--ledger data-plane/offhost/memory/decisions.jsonl' in metrics_run
    assert '--data-plane data-plane/assets/data' in metrics_run

    charts = 'Redraw two-book P&L card'
    names = [name for _, name in _steps()]
    assert names.index('Recompute README metrics') < names.index(charts) < names.index('Commit if changed')
    assert 'site/tools/build_readme_book_charts.py --data-plane data-plane/assets/data' in _step_run(charts)


def test_gif_is_validated_only_on_manual_dispatch_before_publish():
    names = [name for _, name in _steps()]
    assemble = 'Assemble tab-cycle GIF'
    validate = 'Validate tab-cycle GIF'
    commit = 'Commit if changed'
    assert names.index(assemble) < names.index(validate) < names.index(commit)

    validator_block = _step_block(validate)
    assert "if: github.event_name == 'workflow_dispatch'" in validator_block
    assert_validator_step(WORKFLOW, validate, 'gif')
    smooth = 'Check GIF motion before publication'
    assert names.index(validate) < names.index(smooth) < names.index('Upload branch screenshots and GIF')
    assert names.index(smooth) < names.index(commit)
    assert _step_run(smooth) == 'python3 -m ops.ci.gif_smoothness'
    assert 'continue-on-error' not in _step_block(smooth)
    def condition(step):
        return next(line.strip() for line in _step_block(step).splitlines() if line.strip().startswith('if:'))
    assert condition(smooth) == condition(validate)
    evidence = _step_block('Upload branch screenshots and GIF')
    assert '.gifframes/capture-manifest.json' in evidence
    assert '.gifframes/bottom-*.png' in evidence
    assert 'include-hidden-files: true' in evidence


def _refresh_module():
    """Load ops/growth/refresh_readme_metrics.py without installing it."""
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / 'ops' / 'growth' / 'refresh_readme_metrics.py'
    spec = importlib.util.spec_from_file_location('refresh_readme_metrics', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_earliest_stamp_accepts_decision_mind_conversation_rows():
    """A conversation row carries `decided_at`, never `created_at` (#718).

    `memory/decisions.jsonl` holds two row shapes. Decision Mind writes
    `schema_version: 0, source: "conversation"` rows stamped with `decided_at`.
    The metrics refresh used a bare `r["created_at"]`, so the first such row
    (2026-08-16) turned the nightly README workflow red with `KeyError` and
    kept it red. Reverting to a bare subscript must fail this test.
    """
    earliest = _refresh_module()._earliest_stamp
    plan_row = {'created_at': '2026-05-17T08:00:00+08:00'}
    conversation_row = {
        'schema_version': 0, 'source': 'conversation',
        'decided_at': '2026-08-16T14:30:50+08:00',
    }

    # The shape that broke it, alone and mixed in.
    assert earliest([conversation_row]) == '2026-08-16T14:30:50+08:00'
    assert earliest([plan_row, conversation_row]) == '2026-05-17T08:00:00+08:00'
    assert earliest([conversation_row, plan_row]) == '2026-05-17T08:00:00+08:00'

    # A future row shape with neither stamp degrades the metric, never the run.
    assert earliest([{'decision_id': 'x'}, plan_row]) == '2026-05-17T08:00:00+08:00'


def test_earliest_stamp_is_explicit_when_no_row_has_a_stamp():
    """An empty result must raise, not return '' for datetime.fromisoformat."""
    with pytest.raises(ValueError):
        _refresh_module()._earliest_stamp([{'decision_id': 'x'}])


@pytest.fixture
def metrics_refresh(tmp_path, monkeypatch):
    refresh = _refresh_module()
    published = tmp_path / 'data-plane'
    decisions = published / 'offhost/memory/decisions.jsonl'
    decisions.parent.mkdir(parents=True)
    data = published / 'assets/data'
    data.mkdir(parents=True)
    (data / 'dashboard.json').write_text(json.dumps({
        'net_principal_return': {'combined_usd': {'return_pct': -7.5}},
    }), encoding='utf-8')
    monkeypatch.setattr(refresh, '_ROOT', tmp_path)
    monkeypatch.setattr(sys, 'argv', [
        'refresh_readme_metrics.py', '--data-plane', str(data), '--ledger', str(decisions),
    ])

    def unexpected_workspace_lookup():
        pytest.fail('README metrics must not resolve the runtime ledger path')

    monkeypatch.setattr(refresh.ledger, 'ledger_path', unexpected_workspace_lookup)
    return refresh, decisions


@pytest.mark.parametrize(('content', 'message'), [
    (None, 'published decision ledger missing'),
    ('', 'published decision ledger is empty'),
    (' \n', 'published decision ledger is empty'),
])
def test_metrics_reject_missing_or_empty_published_ledger(metrics_refresh, tmp_path, capsys, content, message):
    refresh, decisions = metrics_refresh
    if content is not None:
        decisions.write_text(content, encoding='utf-8')
    readme = tmp_path / 'README.md'
    original = b'<!-- CW_M:rows -->1270<!-- /CW_M:rows -->\r\n'
    readme.write_bytes(original)

    assert refresh.main() == 2
    error = capsys.readouterr().err
    assert f'{message}: {decisions}' in error
    assert 'ValueError' not in error
    assert readme.read_bytes() == original
    assert not (tmp_path / 'assets/data/readme_metrics.json').exists()


def test_metrics_refresh_only_writes_placeholder_contents_and_audit(metrics_refresh, tmp_path):
    refresh, decisions = metrics_refresh
    decisions.write_text(
        '{"created_at": "2026-05-17T08:00:00+08:00"}\n'
        '\n{"decided_at": "2026-08-16T14:30:50+08:00"}\n',
        encoding='utf-8',
    )
    prefix = '决策 48\r\n\r\n<!-- CW_M:rows -->'.encode()
    middle = b'<!-- /CW_M:rows --> and <!-- CW_M:return_pct -->'
    suffix = b'<!-- /CW_M:return_pct -->\r\n1270'
    readmes = [tmp_path / 'README.md', tmp_path / 'README.zh.md']
    for readme in readmes:
        readme.write_bytes(prefix + b'1270' + middle + b'old\r\nvalue' + suffix)
    original_files = {path: path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}

    assert refresh.main() == 0
    for readme in readmes:
        assert readme.read_bytes() == prefix + b'2' + middle + '−7.50%'.encode() + suffix
    audit = tmp_path / 'assets/data/readme_metrics.json'
    assert json.loads(audit.read_bytes())['rows'] == 2
    current_files = {path: path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}
    assert set(current_files) == original_files.keys() | {audit}
    for path in original_files.keys() - set(readmes):
        assert current_files[path] == original_files[path]

    assert refresh.main() == 1
    assert audit.read_bytes() == current_files[audit]


def test_gif_refresh_is_gated_by_visual_input_blobs_in_workflow_and_ci():
    """README Refresh must skip GIF rebuilds when dashboard.css and dashboard.*.js
    blobs have not changed since the last GIF commit, and both screenshot-refresh
    and ci.yml must guard against non-visual GIF blob rewrites."""
    workflow_text = WORKFLOW.read_text(encoding='utf-8')
    assert 'fetch-depth: 0' in workflow_text

    names = [name for _, name in _steps()]
    guard = 'Check dashboard visual inputs for GIF refresh'
    capture = 'Capture win-rate chart + social card'
    assemble = 'Assemble tab-cycle GIF'
    validate = 'Validate tab-cycle GIF'
    pre_commit = 'Guard GIF blob against non-visual refresh'
    commit = 'Commit if changed'
    assert names.index(guard) < names.index(capture) < names.index(assemble) < names.index(validate) < names.index(pre_commit) < names.index(commit)

    assert 'ops/ci/gif_refresh_guard.py --github-output' in _step_run(guard)
    assert "steps.gif_guard.outputs.should_refresh == 'true'" in _step_block(capture)
    assert "steps.gif_guard.outputs.should_refresh == 'true'" in _step_block(assemble)
    assert "steps.gif_guard.outputs.should_refresh == 'true'" in _step_block(validate)
    assert 'steps.gif_guard.outputs.should_refresh' in _step_run('Compose the commit target')
    assert 'ops/ci/gif_refresh_guard.py --check-working-tree' in _step_run(pre_commit)

    ci_text = (ROOT / '.github' / 'workflows' / 'ci.yml').read_text(encoding='utf-8')
    assert 'ops/ci/gif_refresh_guard.py --check-range' in ci_text


def _gif_guard_module():
    import importlib.util
    path = ROOT / 'ops' / 'ci' / 'gif_refresh_guard.py'
    spec = importlib.util.spec_from_file_location('gif_refresh_guard', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_gif_refresh_guard_blocks_non_visual_rewrites_and_keeps_consecutive_refreshes_idempotent(tmp_path):
    """End-to-end git repo test:
    1. Non-visual changes keep should_refresh=False; mutating dashboard.gif fails both
       working-tree and commit-range guards.
    2. Visual input change (dashboard.css or dashboard.*.js) flips should_refresh=True;
       first refresh commit updating dashboard.gif passes the commit-range guard.
    3. Immediate second refresh sees should_refresh=False, leaves GIF blob count
       unchanged, and rejects any attempt to commit a rewritten GIF blob.
    """
    import subprocess

    guard = _gif_guard_module()
    repo = tmp_path / 'repo'
    repo.mkdir()

    def git(*args):
        return subprocess.run(
            ['git', *args], cwd=repo, check=True, capture_output=True, text=True,
        ).stdout.strip()

    git('init', '-b', 'master')
    git('config', 'user.email', 'test@example.com')
    git('config', 'user.name', 'Test')

    (repo / 'site/assets/css').mkdir(parents=True)
    (repo / 'site/assets/js').mkdir(parents=True)
    (repo / 'site/assets/css/dashboard.css').write_text(':root { --bg: #0B0F15; }\n')
    (repo / 'site/assets/js/dashboard.hero.js').write_text('console.log("v1");\n')
    (repo / 'site/assets/dashboard.gif').write_bytes(b'GIF89a-v1')
    (repo / 'README.md').write_text('v1\n')
    git('add', '.')
    git('commit', '-m', 'initial')
    c0 = git('rev-parse', 'HEAD')

    # Unchanged visual inputs -> should not refresh.
    should_refresh, _ = guard.visual_inputs_changed_since_last_gif(repo)
    assert should_refresh is False
    assert guard.check_working_tree(repo) == []

    # Mutating GIF on disk without visual changes fails working-tree guard.
    (repo / 'site/assets/dashboard.gif').write_bytes(b'GIF89a-spurious')
    assert guard.check_working_tree(repo)
    # Restore clean GIF.
    (repo / 'site/assets/dashboard.gif').write_bytes(b'GIF89a-v1')

    # Non-visual commit (README only) still keeps should_refresh=False.
    (repo / 'README.md').write_text('v2\n')
    git('add', 'README.md')
    git('commit', '-m', 'docs: README metrics refresh')
    c_nonvis = git('rev-parse', 'HEAD')
    should_refresh, _ = guard.visual_inputs_changed_since_last_gif(repo)
    assert should_refresh is False
    assert guard.check_commit_range(repo, c0, c_nonvis) == []

    # Visual CSS change flips should_refresh=True.
    (repo / 'site/assets/css/dashboard.css').write_text(':root { --bg: #0B0F15; --paper-surface: #181C21; }\n')
    git('add', 'site/assets/css/dashboard.css')
    git('commit', '-m', 'feat(ui): add carrying surface')
    c_css = git('rev-parse', 'HEAD')
    should_refresh, info = guard.visual_inputs_changed_since_last_gif(repo)
    assert should_refresh is True
    assert info['changed_files'] == ['site/assets/css/dashboard.css']

    # First refresh after visual change is allowed to update dashboard.gif.
    (repo / 'site/assets/dashboard.gif').write_bytes(b'GIF89a-v2')
    assert guard.check_working_tree(repo) == []
    git('add', 'site/assets/dashboard.gif')
    git('commit', '-m', 'docs: README refresh (visuals + metrics)')
    c_refresh1 = git('rev-parse', 'HEAD')
    assert guard.check_commit_range(repo, c_css, c_refresh1) == []

    gif_blobs_after_r1 = set(
        line.split()[0]
        for line in git('rev-list', '--all', '--objects', '--', 'site/assets/dashboard.gif').splitlines()
        if 'site/assets/dashboard.gif' in line
    )
    assert len(gif_blobs_after_r1) == 2

    # Second consecutive refresh sees unchanged visual inputs -> skips GIF, blob count stays 2.
    should_refresh, _ = guard.visual_inputs_changed_since_last_gif(repo)
    assert should_refresh is False
    (repo / 'README.md').write_text('v3\n')
    git('add', 'README.md')
    git('commit', '-m', 'docs: README refresh (visuals + metrics) #2')
    c_refresh2 = git('rev-parse', 'HEAD')
    assert guard.check_commit_range(repo, c_refresh1, c_refresh2) == []

    gif_blobs_after_r2 = set(
        line.split()[0]
        for line in git('rev-list', '--all', '--objects', '--', 'site/assets/dashboard.gif').splitlines()
        if 'site/assets/dashboard.gif' in line
    )
    assert gif_blobs_after_r2 == gif_blobs_after_r1

    # A rogue non-visual refresh commit that rewrites dashboard.gif MUST fail CI range guard.
    (repo / 'site/assets/dashboard.gif').write_bytes(b'GIF89a-v3-bloat')
    git('add', 'site/assets/dashboard.gif')
    git('commit', '-m', 'docs: README refresh rogue rewrite')
    c_rogue = git('rev-parse', 'HEAD')
    violations = guard.check_commit_range(repo, c_refresh2, c_rogue)
    assert len(violations) == 1
    assert 'without changing site/assets/css/dashboard.css' in violations[0]
