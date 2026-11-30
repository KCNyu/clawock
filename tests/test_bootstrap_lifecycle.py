"""Guard the first-run lifecycle and inexpensive default heartbeat template."""
import importlib.util
import json
import re
import shutil
from pathlib import Path

from clawock.context.assembly import audit, audit_all

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/openclaw-context'


def module(relative):
    spec = importlib.util.spec_from_file_location('bootstrap_helper', ROOT / relative)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def test_completed_setup_is_not_a_missing_capability(tmp_path):
    shutil.copytree(FIXTURE, tmp_path, dirs_exist_ok=True)
    (tmp_path / 'skills').mkdir()
    (tmp_path / 'memory').mkdir(exist_ok=True)
    assert audit_all(tmp_path)['ok']
    (tmp_path / 'BOOTSTRAP.md').unlink()
    result = audit_all(tmp_path)
    assert result['ok']
    assert result['skipped_completed_profiles'] == ['bootstrap-pending']
    # Explicitly requesting an unfinished setup still requires its ritual.
    assert not audit(tmp_path, profile='bootstrap-pending')['ok']
    (tmp_path / 'TOOLS.md').unlink()
    assert not audit_all(tmp_path)['ok']


def test_default_heartbeat_contains_no_actionable_prose():
    # Deliberately narrower than OpenClaw's parser: only headings/comments.
    text = (FIXTURE / 'HEARTBEAT.md').read_text()
    assert text.strip()  # A missing/empty bootstrap has different audit semantics.
    text = re.sub(r'<!--.*?-->', '', text, flags=re.S)
    assert all(not line.strip() or re.match(r'^#+(?:\s|$)', line.strip())
               for line in text.splitlines())


def test_profile_budgets_and_worker_reachability(tmp_path):
    checker = module('ops/ci/check_bootstrap.py')
    result = checker.measure(FIXTURE)
    assert result['ok'], result['errors']
    assert result['profiles']['subagent']['files'] == ['AGENTS.md', 'TOOLS.md']
    shutil.copytree(FIXTURE, tmp_path, dirs_exist_ok=True)
    # UTF-16 semantics, including astral characters; no silent truncation.
    (tmp_path / 'MEMORY.md').write_text('📈' * 4001)
    assert 'MEMORY.md exceeds project memory budget' in checker.measure(tmp_path)['errors']
    (tmp_path / 'MEMORY.md').write_text('short\n' * 201)
    assert 'MEMORY.md exceeds project memory budget' in checker.measure(tmp_path)['errors']


def test_runtime_migration_does_not_resurrect_first_run(tmp_path, capsys):
    prepare = module('ops/host/prepare_runtime_workspace.py')
    source, target = tmp_path / 'source', tmp_path / 'runtime'
    (source / 'src/clawock').mkdir(parents=True)
    (source / 'src/clawock/cli.py').write_text('')
    (source / 'portfolio.json').write_text('{}')
    for directory in prepare.LOCAL_CONTRACTS:
        (source / directory).mkdir()
    (source / 'BOOTSTRAP.md').write_text('obsolete setup')
    (source / 'AGENTS.md').write_text('rules')
    prepare.build(source, target)
    assert not (target / 'BOOTSTRAP.md').exists()
    assert (target / 'AGENTS.md').read_text() == 'rules'
    assert 'bytes verified' in capsys.readouterr().out


def test_instance_denylist_covers_the_manifest_union():
    installer = module('ops/ci/install_reference_book.py')
    manifest = json.loads((ROOT / 'src/clawock/context/manifest.json').read_text())
    names = {name for p in manifest['profiles'].values() for name in p['bootstrap']}
    assert names <= installer.CONTEXT_FILES
    assert 'BOOTSTRAP.md' not in module('ops/host/prepare_runtime_workspace.py').BOOTSTRAP


def test_memory_fixture_is_generated_from_its_source():
    import subprocess
    import sys

    subprocess.run([
        sys.executable, str(ROOT / 'ops/host/shared-memory/scripts/publish.py'),
        '--repo', str(FIXTURE), '--store', str(ROOT / 'tests/fixtures/openclaw-memory-source'),
        '--manifest', str(FIXTURE / 'publish-manifest.json'), '--check-store',
    ], check=True, capture_output=True, text=True)
