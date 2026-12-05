"""Incomplete/polluted experiments must never reach a pruning comparison."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from evals.check_ablation import load_json, validate as check_evidence

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests/fixtures/ablation'
RAW = (FIXTURES / 'registration.json').read_bytes()
DIGEST = hashlib.sha256(RAW).hexdigest()


def validate(registration, evidence):
    raw = (json.dumps(registration, indent=2) + "\n").encode()
    return check_evidence(raw, evidence)


@pytest.fixture
def inputs():
    return json.loads(RAW), json.loads((FIXTURES / 'evidence.json').read_bytes())


def test_complete_independent_blinded_evidence_compares_preregistered_margin(inputs):
    result = validate(*inputs)
    assert result['eligible_for_comparison']
    assert result['medians']['section-interface'] == {'A': 9, 'B': 7, 'C': 7}
    assert [c['meets_retention_margin'] for c in result['comparisons']] == [True, False]
    # No deletion capability or implied authorization is returned.
    assert 'broad_pruning_authorized_by_evidence' not in result


@pytest.mark.parametrize('mutation', [
    lambda r, e: e['runs'].pop(),
    lambda r, e: e['runs'].append(copy.deepcopy(e['runs'][0])),
    lambda r, e: e['runs'][1].update(session_id=e['runs'][0]['session_id']),
    lambda r, e: e['runs'][1].update(artifact_id=e['runs'][0]['artifact_id']),
    lambda r, e: e['runs'][0].update(status='quota_exhausted'),
    lambda r, e: e['runs'][0].update(probe_completed=False),
    lambda r, e: e['runs'][0].update(registration_sha256='0' * 64),
    lambda r, e: e['runs'][0].update(started_at=r['registered_at']),
    lambda r, e: e['runs'][0].update(started_at='2025-12-31T00:00:00Z'),
    lambda r, e: e['runs'][0].update(model='other-author'),
    lambda r, e: e['runs'][0]['usage'].update(input_tokens=0),
    lambda r, e: e['runs'][0].pop('usage'),
    lambda r, e: e['runs'][0]['audit'].update(complete=False),
    lambda r, e: e['runs'][0]['audit'].update(leaks=['opened other condition']),
    lambda r, e: e['runs'][-1]['audit'].update(skills=['builtin-skill']),
    lambda r, e: e['runs'][-1]['audit'].update(instruction_sources=['AGENTS.md', 'extra.md']),
    lambda r, e: e['runs'][-1]['audit'].update(instruction_sources=[]),
    lambda r, e: e['conditions']['A'].update(scopes=['repo']),
    lambda r, e: e['conditions']['B'].update(scopes=['domain', 'host']),
    lambda r, e: e['runs'][3]['audit'].update(skills=['unregistered-helper']),
    lambda r, e: e['runs'][3]['audit'].update(instruction_sources=['host-instructions.md']),
    lambda r, e: r['conditions']['C'].update(skills=['builtin-skill']),
    lambda r, e: r['conditions']['C'].update(instruction_sources=['AGENTS.md', 'extra.md']),
    lambda r, e: e['conditions']['B'].update(nontext_sha256='b' * 64),
    lambda r, e: e['judge'].update(model='synthetic-author'),
    lambda r, e: e['judge'].update(blinded=False),
    lambda r, e: e['judge']['grades'].pop(),
    lambda r, e: e['judge']['grades'].append(copy.deepcopy(e['judge']['grades'][0])),
    lambda r, e: e['judge']['grades'][0].update(artifact_id='unknown-artifact'),
    lambda r, e: r.update(replicates=2),
    lambda r, e: r.update(retain_margin=0),
])
def test_rejects_incomplete_or_contaminated_evidence(inputs, mutation):
    mutation(*inputs)
    result = validate(*inputs)
    assert result['eligible_for_comparison'] is False
    assert result['errors']
    assert result['comparisons'] == []


@pytest.mark.parametrize('value', [True, None, '2', -1, 9, float('nan'), float('inf'), 10**400])
def test_invalid_scores_fail_closed(inputs, value):
    inputs[1]['judge']['grades'][0]['score'] = value
    assert not validate(*inputs)['eligible_for_comparison']


@pytest.mark.parametrize('field', ['runs', 'conditions', 'judge'])
def test_malformed_nested_objects_fail_closed(inputs, field):
    inputs[1][field] = None
    assert not validate(*inputs)['eligible_for_comparison']


@pytest.mark.parametrize('raw', ['{"x":1,"x":2}', '{"score":NaN}', '{"score":Infinity}'])
def test_json_parser_rejects_ambiguous_or_nonfinite_input(raw):
    with pytest.raises(ValueError):
        load_json(raw)


def test_multitask_results_cannot_hide_a_regression_in_one_task(inputs):
    reg, evidence = inputs
    reg['tasks'].append('second-task')
    extra = copy.deepcopy(evidence['runs'])
    for run in extra:
        run.update(task='second-task', session_id=run['session_id'] + '-second',
                   artifact_id=run['artifact_id'] + '-second', automated_score=5)
        evidence['judge']['grades'].append({'artifact_id': run['artifact_id'], 'score': 2})
    evidence['runs'].extend(extra)
    raw = (json.dumps(reg, indent=2) + "\n").encode()
    for run in evidence["runs"]:
        run["registration_sha256"] = hashlib.sha256(raw).hexdigest()
    result = validate(reg, evidence)
    assert result['eligible_for_comparison']
    assert result['comparisons'][0]['meets_retention_margin']
    assert not result['comparisons'][2]['meets_retention_margin']


def test_cli_rejects_changed_registration_bytes_and_missing_files(tmp_path):
    registration = tmp_path / 'registration.json'
    registration.write_bytes(RAW + b'\n')
    command = [sys.executable, str(ROOT / 'evals/check_ablation.py'),
               '--registration', str(registration), '--evidence', str(FIXTURES / 'evidence.json')]
    changed = subprocess.run(command, capture_output=True, text=True, check=False)
    assert changed.returncode == 1
    assert 'registration digest mismatch' in changed.stdout
    registration.unlink()
    missing = subprocess.run(command, capture_output=True, text=True, check=False)
    assert missing.returncode == 1
    assert json.loads(missing.stdout)['eligible_for_comparison'] is False
