import pytest

from clawock.harness import _watchdog_common as common
from clawock.providers.openclaw import CronRead


def test_run_source_survives_the_common_wrapper(monkeypatch):
    monkeypatch.setattr(common._openclaw, 'read_runs', lambda *a: CronRead([], 'empty'))
    assert common.today_runs('job') == []
    assert common.LAST_RUNS_SOURCE == 'empty'


def test_unreadable_evidence_is_named_and_recorded(monkeypatch):
    from clawock.automation import workflow_outcomes
    events, notes = [], []
    monkeypatch.setattr(common, 'log', events.append)
    monkeypatch.setattr(workflow_outcomes, 'note_degradation', lambda *a, **kw: notes.append((a, kw)))
    for source in ('fossil', 'empty'):
        assert common.cron_evidence_unreadable(source, tag='hk-close')
    assert len(notes) == 2 and all(e['action'] == 'scheduler-unreadable' for e in events)
    assert not common.cron_evidence_unreadable('sqlite', tag='hk-close')
    common.cron_evidence_unreadable('empty', tag='hk-close', dry_run=True)
    assert len(notes) == 2


def test_report_watchdog_does_not_claim_no_run_when_scheduler_is_unreadable(monkeypatch):
    import sys
    from clawock.harness import report_watchdog
    monkeypatch.setattr(common._openclaw, 'read_jobs', lambda *a: CronRead([], 'empty'))
    events = []
    monkeypatch.setattr(common, 'log', events.append)
    monkeypatch.setattr(report_watchdog, 'log', events.append)
    monkeypatch.setattr(sys, 'argv', ['watchdog', '--market', 'hk', '--phase', 'mid',
                                    '--job-name', 'job', '--dry-run'])
    assert report_watchdog.main() == 0
    assert events[-1]['action'] == 'scheduler-unreadable'
    assert not any('job not found' in e.get('reason', '') for e in events)


@pytest.mark.parametrize('kind, source', [('report', 'cli'), ('intraday', 'sqlite')])
@pytest.mark.parametrize('dry_run', [False, True])
def test_watchdog_records_readable_scheduler_missing_job(monkeypatch, kind, source, dry_run):
    import sys

    from clawock.automation import workflow_outcomes
    from clawock.harness import intraday_watchdog, report_watchdog

    args = ['watchdog', '--market', 'hk', '--job-name', 'missing-job']
    watchdog, tag = intraday_watchdog, 'intraday-hk'
    if kind == 'report':
        watchdog, tag = report_watchdog, 'hk-mid'
        args += ['--phase', 'mid']
    else:
        monkeypatch.setattr(watchdog, 'watchdog_target', lambda _: (None, 'missing-job', None))
    if dry_run:
        args.append('--dry-run')

    events, notes = [], []
    monkeypatch.setattr(sys, 'argv', args)
    monkeypatch.setattr(common._openclaw, 'read_jobs', lambda *a: CronRead([], source))
    monkeypatch.setattr(common, 'log', events.append)
    monkeypatch.setattr(watchdog, 'log', events.append)
    monkeypatch.setattr(workflow_outcomes, 'note_degradation',
                        lambda *a, **kw: notes.append((a, kw)))

    assert watchdog.main() == 0
    event, = events
    assert event['action'] == 'job-not-found'
    assert event['tag'] == tag
    assert 'missing-job' in event['reason']
    assert source in event['reason']
    assert event['dry_run'] is dry_run
    assert notes == ([] if dry_run else
                     [((None, 'job_not_found', event['reason']), {'group': tag})])
