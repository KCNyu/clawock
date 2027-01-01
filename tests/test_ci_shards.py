"""A failed or missing shard must block the required gate; tests are not lost."""
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from ops.ci.pytest_shard import pytest_collection_modifyitems, shard_for

ROOT = Path(__file__).resolve().parents[1]


def test_partition_is_disjoint_and_complete(monkeypatch):
    ids = [f'tests/test_{i // 17}.py::test_{i}[case]' for i in range(1000)]
    partitions = []
    for shard in range(4):
        monkeypatch.setenv('CI_SHARD_INDEX', str(shard))
        monkeypatch.setenv('CI_SHARD_TOTAL', '4')
        removed = []
        config = SimpleNamespace(hook=SimpleNamespace(
            pytest_deselected=lambda items: removed.extend(items)))
        items = [SimpleNamespace(nodeid=n) for n in ids]
        pytest_collection_modifyitems(config, items)
        selected = {i.nodeid for i in items}
        assert selected.isdisjoint(i.nodeid for i in removed)
        assert len(selected) + len(removed) == len(ids)
        partitions.append(selected)
    assert set.union(*partitions) == set(ids)
    assert sum(map(len, partitions)) == len(ids)


@pytest.mark.parametrize('index,total', [('4', '4'), ('0', '0'), ('-1', '4'), ('x', '4')])
def test_bad_shard_fails_instead_of_silently_skipping(monkeypatch, index, total):
    monkeypatch.setenv('CI_SHARD_INDEX', index)
    monkeypatch.setenv('CI_SHARD_TOTAL', total)
    with pytest.raises(pytest.UsageError):
        pytest_collection_modifyitems(None, [])


def test_combined_gate_requires_every_shard_and_original_floors():
    jobs = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text())['jobs']
    assert jobs['unit-tests']['strategy']['matrix']['shard'] == [0, 1, 2, 3]
    assert jobs['unit-tests']['strategy']['fail-fast'] is False
    gate = jobs['validate']
    assert set(gate['needs']) == {'scope', 'checks', 'unit-tests', 'behavior-evals', 'browser-tests', 'dashboard-engines', 'workbench-overlap', 'dispatch-manifest'}
    steps = {s.get('name'): s for s in gate['steps']}
    assert 'test "$UNIT" = success' in steps['Require all selected lanes']['run']
    assert steps['Require all selected lanes']['env']['ENGINES'] == '${{ needs.dashboard-engines.result }}'
    combine = steps['Coverage floors']['run']
    assert '-eq 4' in combine
    assert 'coverage combine' in combine
    assert 'coverage_badge.py --report coverage-report.json --check-only' in combine
    book_step = next(s for s in jobs['checks']['steps'] if s.get('name') == 'Decision v2 unit tests (book-only)')
    assert book_step['if'] == "steps.changes.outputs.book == 'true'"
    assert not any('pytest tests/' in s.get('run', '') and '-m book' not in s['run']
                   for s in jobs['checks']['steps'])


@pytest.mark.parametrize('scope,checks,code,unit,evals,ok', [
    ('success', 'success', 'true', 'success', 'success', True),
    ('success', 'success', 'false', 'skipped', 'skipped', True),
    ('failure', 'skipped', 'false', 'skipped', 'skipped', False),
    ('success', 'failure', 'false', 'skipped', 'skipped', False),
    ('success', 'success', 'true', 'failure', 'success', False),
    ('success', 'success', 'true', 'skipped', 'success', False),
    ('success', 'success', 'true', 'success', 'failure', False),
    ('success', 'success', 'true', 'success', 'skipped', False),
])
def test_required_gate_executes_fail_closed(scope, checks, code, unit, evals, ok):
    jobs = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text())['jobs']
    script = jobs['validate']['steps'][0]['run']
    result = subprocess.run(['bash', '-e', '-c', script], env=dict(
        os.environ, SCOPE=scope, CHECKS=checks, CODE=code, UNIT=unit, EVALS=evals, UI="false", BROWSER="skipped"))
    assert (result.returncode == 0) == ok


def test_file_fixtures_are_not_duplicated_between_shards_or_workers():
    ids = ['tests/test_install.py::test_a', 'tests/test_install.py::TestB::test_b[x]']
    assert shard_for(ids[0], 4) == shard_for(ids[1], 4)
    # Heavy suites with explicit shard hints stay file-grouped and spread across shards.
    heavy = [
        'tests/test_shared_memory.py::test_a',
        'tests/test_regime_hmm.py::test_a',
        'tests/test_memory_consolidation.py::test_a',
        'tests/test_clawock_launcher.py::test_a',
    ]
    assert len({shard_for(item, 4) for item in heavy}) == 4
    assert shard_for('tests/test_clawock_launcher.py::test_a', 4) == shard_for(
        'tests/test_clawock_launcher.py::test_b', 4)
    jobs = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text())['jobs']
    step = next(s for s in jobs['unit-tests']['steps'] if 'pytest' in s.get('run', ''))
    assert '--dist loadfile' in step['run']


@pytest.mark.parametrize('browser,engines,ok', [
    ('success', 'success', True),
    ('failure', 'success', False),
    ('skipped', 'success', False),
    ('success', 'failure', False),
    ('success', 'skipped', False),
    ('success', 'cancelled', False),
])
def test_required_gate_requires_selected_browser_shards(browser, engines, ok):
    jobs = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text())['jobs']
    assert jobs['browser-tests']['strategy']['matrix']['shard'] == [0, 1, 2, 3]
    script = jobs['validate']['steps'][0]['run']
    result = subprocess.run(['bash', '-e', '-c', script], env=dict(
        os.environ, SCOPE='success', CHECKS='success', CODE='true', UNIT='success', EVALS='success',
        UI='true', BROWSER=browser, ENGINES=engines))
    assert (result.returncode == 0) == ok


def test_browser_partition_covers_every_registered_case_once():
    # Execute the real Node selector against the live registry, without a browser.
    subprocess.run(['node', '-e', r"""
      const assert = require('node:assert/strict');
      const fs = require('node:fs');
      const { browserShard } = require('./tests/browser_shard.cjs');
      const source = fs.readFileSync('tests/dashboard_tab_runtime.spec.js', 'utf8');
      const names = [...source.matchAll(/await run\("([^"\n]+)"/g)].map(m => m[1]);
      assert(names.length > 50);
      assert.equal(new Set(names).size, names.length);
      const selected = [];
      for (let shard = 0; shard < 4; shard++) {
        const keep = browserShard({ CI_BROWSER_SHARD_INDEX: String(shard), CI_BROWSER_SHARD_TOTAL: '4' });
        selected.push(...names.filter(keep));
      }
      assert.deepEqual(selected.sort(), names.sort());
      assert.deepEqual(names.filter(browserShard({})), names);
      for (const env of [{CI_BROWSER_SHARD_INDEX:'0'},
        {CI_BROWSER_SHARD_INDEX:'4',CI_BROWSER_SHARD_TOTAL:'4'},
        {CI_BROWSER_SHARD_INDEX:'',CI_BROWSER_SHARD_TOTAL:'4'}]) {
        assert.throws(() => browserShard(env));
      }
    """], cwd=ROOT, check=True)
