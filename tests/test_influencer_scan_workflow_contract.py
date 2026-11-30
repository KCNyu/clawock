"""Publication contract for the influencer sidecar workflow."""
import re
from pathlib import Path

import yaml

from workflow_contract_helpers import assert_validator_step, step_run, steps, logical_commit_commands


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github' / 'workflows' / 'influencer-scan.yml'


def _steps():
    return steps(WORKFLOW)


def _step_run(name):
    return step_run(WORKFLOW, name)


def test_influencer_scan_installs_verified_inputs_first():
    scan_steps = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))['jobs']['scan']['steps']
    commands = [step.get('run') for step in scan_steps]
    install = commands.index('python3 ops/publish/offhost_inputs.py install')
    assert install < commands.index('clawock-influencer-scan')
    assert 'if' not in scan_steps[install]
    assert not scan_steps[install].get('continue-on-error', False)


def test_influencer_feed_requires_structural_coverage_before_exact_publish():
    names = [name for _, name in _steps()]
    fetch = 'Fetch sources + LLM relevance filter'
    validate = 'Validate influencer coverage'
    assert names.index(fetch) < names.index(validate) < names.index('Commit + push')

    assert_validator_step(WORKFLOW, validate, 'influencer')

    commit_run = _step_run('Commit + push')
    publish_lines = logical_commit_commands(commit_run)
    assert len(publish_lines) == 1
    assert re.search(r'\sassets/data/influencer_feed\.json$', publish_lines[0])
