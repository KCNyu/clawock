"""The 08:30 pass may re-run the brief, but only on evidence the run is over.

On 2026-08-11 there was no brief at all. The 08:00 run died on a MiniMax
response-header timeout — the same first-call timeout that hit nine other jobs
that morning, all of which the runtime retried minutes later and all of which
then succeeded. The brief did not get that retry: the runtime stops retrying at
`consecutiveErrors > cron.retry.maxAttempts` — 5 in this host's config, 3 by
runtime default — and that counter only resets on a success, which a job with
one attempt a day never reaches while it is failing. It stood at 8 (#493).

Meanwhile the 08:30 watchdog logged `skip`, reasoning from the absence of a file
that the brief might still be landing — 29 minutes after the run it was waiting
for had ended in error.

So the pass now asks the scheduler. What it must not do is guess: a running job,
a job that has not run today, and an unreadable schedule are all silence, for
the reason #490 spelled out — a report that is missing is not a report that
failed.
"""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
from clawock.harness import brief_watchdog as watchdog  # noqa: E402
from clawock.harness import _watchdog_common as common  # noqa: E402
from clawock.providers.openclaw import CronRead  # noqa: E402

HKT = timezone(timedelta(hours=8))
TODAY = "2026-08-11"
JOB_ID = "db3df0d0-7622-4b75-81ce-86d510eeef33"


def _at(clock):
    """Epoch ms for an HKT wall clock on TODAY."""
    return int(datetime.strptime(f"{TODAY} {clock}", "%Y-%m-%d %H:%M")
               .replace(tzinfo=HKT).timestamp() * 1000)


def _job(**state):
    return {"id": JOB_ID, "name": "盘前深度简报", "enabled": True, "state": state}


def _watch(monkeypatch, tmp_path, job, spy):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(watchdog, "log", lambda event: spy.setdefault("logs", []).append(event))
    monkeypatch.setattr(watchdog, "brief_cron_job_state", lambda: watchdog.BriefCronRead(job, 'sqlite' if job else 'empty'))
    monkeypatch.setattr(
        watchdog, "rerun_cron_job",
        lambda job_id, dry_run=False: (spy.setdefault("reruns", []).append(job_id), (True, "queued"))[1])


def _actions(spy):
    return [event.get("action") for event in spy.get("logs", [])]


def test_a_run_that_already_failed_today_is_re_run_once(tmp_path, monkeypatch):
    spy = {}
    _watch(monkeypatch, tmp_path, _job(lastStatus="error", lastRunAtMs=_at("08:01"),
                                       consecutiveErrors=8), spy)

    assert watchdog.retrigger_or_wait(TODAY, dry_run=False) == 0
    assert spy["reruns"] == [JOB_ID]
    assert _actions(spy) == ["rerun-onhost"]

    # Second pass, same day: the flag it wrote is the whole point.
    assert watchdog.retrigger_or_wait(TODAY, dry_run=False) == 0
    assert spy["reruns"] == [JOB_ID]
    assert _actions(spy)[-1] == "skip"


def test_a_run_still_in_flight_is_left_alone(tmp_path, monkeypatch):
    """The landing window the old skip was right about."""
    spy = {}
    _watch(monkeypatch, tmp_path, _job(runningAtMs=_at("08:00"), lastStatus="error",
                                       lastRunAtMs=_at("08:01")), spy)

    assert watchdog.retrigger_or_wait(TODAY, dry_run=False) == 0
    assert spy.get("reruns") is None
    assert _actions(spy) == ["skip"]


def test_a_schedule_that_cannot_be_read_is_not_evidence_of_failure(tmp_path, monkeypatch):
    spy = {}
    _watch(monkeypatch, tmp_path, None, spy)

    assert watchdog.retrigger_or_wait(TODAY, dry_run=False) == 0
    assert spy.get("reruns") is None
    assert _actions(spy) == ["skip"]


def test_yesterdays_failure_does_not_re_run_todays_job(tmp_path, monkeypatch):
    """Otherwise every morning would open with a re-run of a job that has not
    had its scheduled attempt yet."""
    spy = {}
    yesterday = _at("08:01") - 24 * 3600 * 1000
    _watch(monkeypatch, tmp_path, _job(lastStatus="error", lastRunAtMs=yesterday), spy)

    assert watchdog.retrigger_or_wait(TODAY, dry_run=False) == 0
    assert spy.get("reruns") is None


def test_dry_run_queues_nothing_and_writes_no_flag(tmp_path, monkeypatch):
    spy = {}
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(watchdog, "log", lambda event: spy.setdefault("logs", []).append(event))
    monkeypatch.setattr(watchdog, "brief_cron_job_state",
                        lambda: watchdog.BriefCronRead(_job(lastStatus="error", lastRunAtMs=_at("08:01")), 'sqlite'))

    assert watchdog.retrigger_or_wait(TODAY, dry_run=True) == 0
    assert not watchdog.rerun_flag_path(TODAY).exists()
    assert _actions(spy) == ["rerun-onhost"]


def test_the_evidence_reader_answers_three_ways():
    """`None` is not `False`: one means no evidence, the other means the run is
    fine. Collapsing them is how a provider outage got read as context loss."""
    assert common.cron_run_ended_in_failure(
        _job(lastStatus="error", lastRunAtMs=_at("08:01")), TODAY) is True
    assert common.cron_run_ended_in_failure(
        _job(lastStatus="ok", lastRunAtMs=_at("08:01")), TODAY) is False
    assert common.cron_run_ended_in_failure(
        _job(lastRunAtMs=_at("08:01")), TODAY) is None
    assert common.cron_run_ended_in_failure(_job(), TODAY) is None
    assert common.cron_run_ended_in_failure(None, TODAY) is None


def test_the_brief_job_is_found_through_the_contract_not_a_typed_name(monkeypatch):
    """A name typed in the watchdog would keep matching nothing after a rename."""
    contract = json.loads((ROOT / "config" / "cron-schedules.json").read_text())
    brief = [job for job in contract["jobs"]
             if job.get("mode") == common.BRIEF_CONTRACT_MODE]
    assert len(brief) == 1, "the contract no longer names exactly one brief job"

    monkeypatch.setattr(common._openclaw, "read_jobs", lambda source: CronRead(
        [{"id": "other", "name": "港股收盘报告"},
         {"id": JOB_ID, "name": brief[0]["name"]}], source))

    assert common.brief_cron_job_state().job["id"] == JOB_ID


def test_no_live_job_matches_the_contract_name(monkeypatch):
    monkeypatch.setattr(common._openclaw, "read_jobs", lambda source: CronRead(
        [{"id": "other", "name": "港股收盘报告"}], source))

    assert common.brief_cron_job_state().job is None


def test_an_unreadable_state_never_falls_back_to_the_gateway(tmp_path, monkeypatch):
    """`None` from the state DB is "no evidence", not "ask the CLI instead" (#1641).

    The CLI round-trips through the gateway with a 120s timeout — the component
    a bad morning may have hung, and the reason the state read moved to SQLite.
    """
    spy = {}
    _watch(monkeypatch, tmp_path, None, spy)
    monkeypatch.setattr(common._openclaw, "cron_cli_json",
                        lambda *_a, **_kw: pytest.fail("reached the gateway CLI"))

    assert watchdog._rerun_once(TODAY, False, attempt=1, job=None) is False
    assert spy.get("reruns") is None


def test_a_state_read_that_raises_defers_the_off_host_fallback(
        tmp_path, monkeypatch):
    """An unreadable scheduler leaves the local writer's status unknown."""
    spy = {}
    _watch(monkeypatch, tmp_path, None, spy)

    def unreadable():
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(watchdog, "brief_cron_job_state", unreadable)
    monkeypatch.setattr(watchdog, "dispatch_brief_fallback",
                        lambda dry_run: (spy.setdefault("dispatched", []).append(1),
                                         (True, "dispatched"))[1])
    monkeypatch.setattr(watchdog, "await_brief_fallback_outcome",
                        lambda *_a, **_kw: ("success", ""))
    monkeypatch.setattr(watchdog, "send_telegram", lambda *_a: (True, "sent"))

    assert watchdog.alert_brief_missing(TODAY, False, ["brief_missing"]) == 0

    assert spy.get("reruns") is None
    assert spy.get("dispatched") is None
    assert "cron-state-unreadable" in _actions(spy)
    state = watchdog.load_missing_state(TODAY)
    assert state["cron_state_unreadable"] is True
    assert state["fallback_dispatch_attempted"] is False
    assert state["notification_succeeded"] is True


@pytest.mark.parametrize('pass_name', ['retrigger_or_wait', 'alert_brief_missing'])
def test_ok_but_empty_finished_turn_is_retried(tmp_path, monkeypatch, pass_name):
    spy = {}
    _watch(monkeypatch, tmp_path, _job(lastStatus='ok', lastRunAtMs=_at('08:07')), spy)
    monkeypatch.setattr(watchdog, 'send_telegram', lambda *_: (True, 'sent'))
    monkeypatch.setattr(watchdog, 'dispatch_brief_fallback',
                        lambda *_: pytest.fail('must not race the local retry'))
    getattr(watchdog, pass_name)(TODAY, False)
    assert spy['reruns'] == [JOB_ID]
    assert any(e.get('run_evidence') == 'ended-with-nothing' for e in spy['logs'])


@pytest.mark.parametrize('has_brief', [False, True])
def test_0846_uses_complete_artifact_evidence(tmp_path, monkeypatch, has_brief):
    spy = {}
    _watch(monkeypatch, tmp_path, _job(lastStatus='ok', lastRunAtMs=_at('08:07')), spy)
    memory = tmp_path / 'memory'
    memory.mkdir()
    (memory / f'{TODAY}-plan.json').write_text('{"decisions":[{"action":"hold"}]}')
    if has_brief:
        (memory / f'{TODAY}-pre-open.md').write_text('# Brief')

    watchdog.retrigger_or_wait(TODAY, False)

    assert spy.get('reruns', []) == ([] if has_brief else [JOB_ID])
    assert spy['logs'][-1]['run_evidence'] == (
        'last run ok' if has_brief else 'ended-with-incomplete-artifacts')


def test_ok_with_only_preflight_context_is_retried(tmp_path, monkeypatch):
    spy = {}
    _watch(monkeypatch, tmp_path, _job(lastRunStatus='ok', lastRunAtMs=_at('08:03')), spy)
    path = tmp_path / 'memory' / '.tmp' / f'brief-context-{TODAY}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"generation_id": "fixture"}')

    watchdog.retrigger_or_wait(TODAY, False)

    assert spy['reruns'] == [JOB_ID]
    assert any(event.get('run_evidence') == 'ended-with-context-only' for event in spy['logs'])


@pytest.mark.parametrize('artifact_issue', ['plan_missing', 'brief_missing', 'plan_invalid',
                                           'brief_artifacts_unverified'])
def test_0905_retries_finished_turn_with_incomplete_artifacts(tmp_path, monkeypatch, artifact_issue):
    spy = {}
    _watch(monkeypatch, tmp_path, _job(lastStatus='ok', lastRunAtMs=_at('08:07')), spy)
    monkeypatch.setattr(watchdog, 'send_telegram', lambda *_: (True, 'sent'))
    monkeypatch.setattr(watchdog, 'dispatch_brief_fallback',
                        lambda *_: pytest.fail('must not race the local retry'))
    memory = tmp_path / 'memory'
    memory.mkdir()
    if artifact_issue != 'brief_missing':
        (memory / f'{TODAY}-pre-open.md').write_text('# Brief')
    if artifact_issue != 'plan_missing':
        plan = '{}' if artifact_issue == 'plan_invalid' else '{"decisions":[{"action":"hold"}]}'
        (memory / f'{TODAY}-plan.json').write_text(plan)
    if artifact_issue == 'brief_artifacts_unverified':
        monkeypatch.setattr(watchdog.prose_claims, 'enabled', lambda _: True)
        monkeypatch.setattr(watchdog.brief_versions, 'artifacts_verified', lambda *_: False)

    assert watchdog.inspect_brief_artifacts(TODAY) == [artifact_issue]
    assert watchdog.alert_brief_missing(TODAY, False) == 0
    assert spy['reruns'] == [JOB_ID]
    assert watchdog.load_missing_state(TODAY)['run_evidence'] == 'ended-with-incomplete-artifacts'


@pytest.mark.parametrize("pass_name", ["retrigger_or_wait", "alert_brief_missing"])
def test_lost_enqueue_reply_keeps_local_attempt_and_blocks_second_writer(tmp_path, monkeypatch, pass_name):
    spy = {}
    _watch(monkeypatch, tmp_path, _job(lastStatus='error', lastRunAtMs=_at('08:07')), spy)
    monkeypatch.setattr(watchdog, 'send_telegram', lambda *_: (True, 'sent'))
    monkeypatch.setattr(watchdog, 'dispatch_brief_fallback',
                        lambda *_: pytest.fail('an unconfirmed enqueue may still be waiting'))

    def lose_reply(job_id, dry_run):
        saved = watchdog.load_missing_state(TODAY)
        assert saved['rerun_inflight'] is True
        assert saved['local_rerun_after_ms'] > _at('08:07')
        spy.setdefault('reruns', []).append(job_id)
        return None, 'timeout on enqueue reply'

    monkeypatch.setattr(watchdog, 'rerun_cron_job', lose_reply)
    assert getattr(watchdog, pass_name)(TODAY, False) == 0
    assert watchdog.alert_brief_missing(TODAY, False) == 0
    assert watchdog.check_local_recovery(TODAY, False) == 0
    assert spy['reruns'] == [JOB_ID]
    assert watchdog.load_missing_state(TODAY)['local_recovery_outcome'] == 'unconfirmed'


@pytest.mark.parametrize("source,flag,kind", [
    ("empty", "cron_state_unreadable", "scheduler_unreadable"),
    ("sqlite", "cron_job_missing", "job_not_found"),
    ("contract", "cron_contract_unavailable", None),
])
def test_0905_reports_the_scheduler_evidence_without_starting_a_writer(
        tmp_path, monkeypatch, source, flag, kind):
    from clawock.automation import workflow_outcomes

    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    names = set() if source == "contract" else {"brief job"}
    monkeypatch.setattr(common, "_brief_job_names", lambda: names)

    def read_jobs(mode):
        assert mode == "sqlite"
        assert source != "contract"
        return CronRead([], source)

    monkeypatch.setattr(common._openclaw, "read_jobs", read_jobs)
    monkeypatch.setattr(watchdog, "dispatch_brief_fallback",
                        lambda *_: pytest.fail("no evidence that the writer is finished"))
    seen = []
    monkeypatch.setattr(workflow_outcomes, "note_degradation",
                        lambda _ledger, event, detail, *, group: seen.append((event, detail, group)))
    state = watchdog.load_missing_state(TODAY)
    assert watchdog._decide_local_recovery(TODAY, False, state)[:3] == (False, False, False)
    state = watchdog.load_missing_state(TODAY)
    assert state["cron_state_source"] == source
    assert state[flag] is True
    assert state["cron_state_unreadable"] is (source == "empty")
    assert state["fallback_dispatch_attempted"] is False
    assert [event for event, _, _ in seen] == ([kind] if kind else [])
    for _, detail, group in seen:
        assert source in detail and group == "brief"
