"""Publication contract for the off-host LLM weekly review workflow."""
from pathlib import Path

from workflow_contract_helpers import (
    assert_validator_step, step_block, step_run, steps)


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github' / 'workflows' / 'weekly-review.yml'


def _steps():
    return steps(WORKFLOW)


def _step_run(name):
    return step_run(WORKFLOW, name)


def test_weekly_review_validates_and_publishes_the_exact_archive_member():
    names = [name for _, name in _steps()]
    assert names.index('Install verified report inputs from data-plane') < names.index('Run weekly review')
    assert names.index('Run weekly review') < names.index('Validate generated review')

    assert_validator_step(WORKFLOW, 'Validate generated review', 'weekly-review')

    assert 'memory/weekly/${WEEK_ID}.md' in _step_run('Compose the commit target')
    assert names.index('Validate generated review') < names.index('Publish validated review to the archive')
    publish = step_block(WORKFLOW, 'Publish validated review to the archive')
    assert 'publish_generation.sh --archive-only --brief "$COMMIT_PATHS"' in publish
    assert 'clawock-commit' not in WORKFLOW.read_text()


def test_review_check_and_commit_name_the_one_resolved_week():
    """A backfill used to be impossible: the review, the check and the commit each
    computed "this week" on their own, so a Monday rerun of a failed Sunday would
    write, check and commit next week's file (2026-W37)."""
    names = [name for _, name in _steps()]
    assert names.index('Resolve the review week') < names.index('Run weekly review')
    resolve = _step_run('Resolve the review week')
    assert 'WEEK_ID=' in resolve and 'GITHUB_ENV' in resolve
    assert '--as-of "$AS_OF"' in _step_run('Run weekly review')
    assert 'WEEKLY_REVIEW_WEEK: ${{ env.WEEK_ID }}' in step_block(
        WORKFLOW, 'Validate generated review')
    assert 'date -u' not in _step_run('Compose the commit target')


def test_delayed_sunday_schedule_uses_previous_week(monkeypatch, capsys):
    import datetime
    import textwrap

    monkeypatch.setenv('GITHUB_EVENT_NAME', 'schedule')
    script = _step_run('Resolve the review week').split("\n", 1)[1].rsplit("PY", 1)[0]
    script = textwrap.dedent(script).replace('datetime.datetime.now(datetime.timezone.utc).date()',
                                           'datetime.date(2026, 12, 14)')
    exec(script, {'datetime': datetime})
    assert capsys.readouterr().out == 'WEEK_ID=2026-W50\nAS_OF=2026-12-13\n'
