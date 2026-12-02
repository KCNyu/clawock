"""Publication contract for the off-host LLM news digest workflow."""
from pathlib import Path

from workflow_contract_helpers import assert_validator_step, step_run, steps, staged_paths


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github' / 'workflows' / 'news-digest.yml'


def _steps():
    return steps(WORKFLOW)


def _step_run(name):
    return step_run(WORKFLOW, name)


def test_news_digest_is_validated_before_publish():
    names = [name for _, name in _steps()]
    producer = names.index('Fetch news + LLM distill')
    validator = names.index('Validate generated digest')
    publisher = names.index('Commit + push')
    assert producer < validator < publisher, 'digest validator must run between generation and publish'

    assert_validator_step(WORKFLOW, 'Validate generated digest', 'news-digest')

    # Moved to the clawock-commit composite (#806). Staging the whole of
    # assets/data/ would sweep up whatever else the runner happened to write.
    assert staged_paths(WORKFLOW, 'Commit + push') == ['assets/data/us_news_digest.json']


def test_news_digest_hydrates_verified_portfolio_before_reading_it():
    names = [name for _, name in _steps()]
    install = 'Read verified report inputs from data-plane'
    assert names.index(install) < names.index('Fetch news + LLM distill')
    assert _step_run(install) == 'python3 ops/publish/offhost_inputs.py install'
