"""The 09:05 pass gets a second on-host re-run before the off-host fallback (#550).

2026-08-11/12 showed the failure chain: the 08:00 run died, the 08:30 re-run
queued but ITS run also failed, and by 09:05 there was no brief — the only
recovery left was the vendor fallback. A second on-host re-run at 09:05 is
cheaper than the fallback and lands well before the 10:00 HKT cutoff.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
from clawock.harness import brief_watchdog as watchdog  # noqa: E402

HKT = timezone(timedelta(hours=8))
TODAY = "2026-08-12"
JOB_ID = "db3df0d0-7622-4b75-81ce-86d510eeef33"


def _job(**state):
    return {"id": JOB_ID, "name": "盘前深度简报", "enabled": True, "state": state}


def _watch(monkeypatch, tmp_path, job=None):
    spy = {}
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(watchdog, "log", lambda event: spy.setdefault("logs", []).append(event))
    monkeypatch.setattr(watchdog, "brief_cron_job_state",
                        lambda: watchdog.BriefCronRead(job, 'sqlite' if job else 'empty'))
    if job is not None:
        monkeypatch.setattr(
            watchdog, "rerun_cron_job",
            lambda job_id, dry_run=False: (spy.setdefault("reruns", []).append(job_id), (True, "queued"))[1])
    monkeypatch.setattr(
        watchdog, "dispatch_brief_fallback",
        lambda dry_run=False: (spy.setdefault("fallbacks", []).append(1), (True, "dispatched"))[1])
    monkeypatch.setattr(watchdog, "send_telegram", lambda *a, **k: (True, "sent"))
    monkeypatch.setattr(watchdog, "write_missing_state", lambda *a, **k: None)
    monkeypatch.setattr(watchdog, "await_brief_fallback_outcome", lambda *a, **k: (True, "ok"))
    return spy


def test_miss_detector_fires_second_rerun_before_fallback(monkeypatch, tmp_path):
    """08:30 already re-ran once (flag count=1): 09:05 queues attempt 2."""
    ran_at = int(datetime(2026, 8, 12, 8, 5, tzinfo=HKT).timestamp() * 1000)
    spy = _watch(monkeypatch, tmp_path,
                 job=_job(lastStatus="error", consecutiveErrors=8,
                          lastRunAtMs=ran_at))
    flag = watchdog.rerun_flag_path(TODAY)
    flag.parent.mkdir(parents=True, exist_ok=True)
    flag.write_text("1")

    assert watchdog.alert_brief_missing(TODAY, False, ["brief_missing"]) == 0

    attempts = [e.get("attempt") for e in spy["logs"] if e.get("action") == "rerun-onhost"]
    assert attempts == [2]
    assert len(spy["reruns"]) == 1
    # the dedupe counter advanced
    assert watchdog._rerun_count(TODAY) == 2
    # #606: a queued local re-run must suppress the off-host fallback — two
    # writers on the same artifacts caused the #508 double-delivery pattern.
    assert spy.get("fallbacks") is None
    assert spy["logs"][-1]["rerun_queued"] is True


def test_miss_detector_with_complete_artifacts_needs_no_recovery(monkeypatch, tmp_path):
    ran_at = int(datetime(2026, 8, 12, 8, 5, tzinfo=HKT).timestamp() * 1000)
    spy = _watch(monkeypatch, tmp_path,
                 job=_job(lastStatus="ok", lastRunAtMs=ran_at))
    plan = tmp_path / 'memory' / f'{TODAY}-plan.json'
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text('{"decisions": [{"action": "hold"}]}')
    (plan.parent / f'{TODAY}-pre-open.md').write_text('# Brief')

    assert watchdog.alert_brief_missing(TODAY, False) == 0

    assert spy.get("reruns") is None
    assert spy.get("fallbacks") is None


def test_miss_detector_does_not_dispatch_while_original_run_is_active(monkeypatch, tmp_path):
    """The primary can still publish even when no watchdog rerun was queued."""
    spy = _watch(monkeypatch, tmp_path, job=_job(status="running", runningAtMs=1))

    assert watchdog.alert_brief_missing(TODAY, False, ["brief_missing"]) == 0

    assert spy.get("reruns") is None
    assert spy.get("fallbacks") is None
    assert any(event.get("action") == "skip-offhost-inflight" for event in spy["logs"])


def test_miss_detector_dispatches_when_primary_running_marker_is_stale(monkeypatch, tmp_path):
    now = datetime(2026, 8, 12, 9, 5, tzinfo=HKT)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    started = int(now.replace(hour=8, minute=3).timestamp() * 1000)
    job = {**_job(runningAtMs=started), "payload": {"timeoutSeconds": 2400}}
    spy = _watch(monkeypatch, tmp_path, job=job)
    monkeypatch.setattr(watchdog, "datetime", Clock)

    assert watchdog.alert_brief_missing(TODAY, False, ["brief_missing"]) == 0
    assert spy.get("reruns") is None
    assert len(spy["fallbacks"]) == 1


def test_miss_detector_stops_after_two_reruns(monkeypatch, tmp_path):
    """Both on-host chances used: no third re-run, fallback still dispatched."""
    spy = _watch(monkeypatch, tmp_path, job=_job(lastStatus="error", consecutiveErrors=8))
    flag = watchdog.rerun_flag_path(TODAY)
    flag.parent.mkdir(parents=True, exist_ok=True)
    flag.write_text("2")

    assert watchdog.alert_brief_missing(TODAY, False, ["brief_missing"]) == 0

    assert spy.get("reruns") is None
    assert watchdog._rerun_count(TODAY) == 2


def test_miss_detector_without_schedule_still_alerts(monkeypatch, tmp_path):
    """An unreadable schedule defers dispatch while the alert still runs."""
    spy = _watch(monkeypatch, tmp_path, job=None)  # brief_cron_job_state returns None

    assert watchdog.alert_brief_missing(TODAY, False, ["brief_missing"]) == 0

    assert spy.get("reruns") is None
    assert spy.get("fallbacks") is None
    assert spy["logs"][-1]["sent_ok"] is True


def test_previous_rerun_still_running_suppresses_offhost(monkeypatch, tmp_path):
    spy = _watch(monkeypatch, tmp_path, job=_job(runningAtMs=1))
    flag = watchdog.rerun_flag_path(TODAY)
    flag.parent.mkdir(parents=True, exist_ok=True)
    flag.write_text("1")
    assert watchdog.alert_brief_missing(TODAY, False, ["brief_missing"]) == 0
    assert not spy.get("fallbacks") and not spy.get("reruns")
    assert any(e.get("action") == "skip-offhost-inflight" for e in spy["logs"])


@pytest.mark.parametrize('body', ['', '-1', 'broken'])
def test_corrupt_rerun_counter_cannot_queue_again(tmp_path, monkeypatch, body):
    monkeypatch.setattr(watchdog, 'WS', tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    flag = watchdog.rerun_flag_path(TODAY)
    flag.parent.mkdir(parents=True)
    assert watchdog._rerun_count(TODAY) == 0
    flag.write_text(body)
    assert watchdog._rerun_once(TODAY, dry_run=False, attempt=2) is False
    assert flag.read_text() == body


@pytest.mark.parametrize('length, payload, row_matches, expect_rerun', [
    (True, False, True, False),
    (True, True, True, True),
    (True, False, False, True),
    (False, False, True, True),
])
def test_finished_thinking_limit_controls_local_rerun(
        monkeypatch, tmp_path, length, payload, row_matches, expect_rerun):
    started = int(datetime(2026, 8, 12, 8, 30, tzinfo=HKT).timestamp() * 1000)
    job = _job(lastRunAtMs=started, lastStatus='error')
    spy = _watch(monkeypatch, tmp_path, job)
    session = 'fbee74a2-daf9-4a9f-80b8-b34b362d8d15'
    row = {'sessionId': session, 'runAtMs': started if row_matches else started - 1,
           'status': 'error'}
    provider = watchdog.openclaw
    monkeypatch.setattr(watchdog, 'cron_retry_budget',
                        lambda job: provider.CronRetryBudget(0, 5, False))
    monkeypatch.setattr(provider, 'runtime_state_paths', lambda: SimpleNamespace(sessions_dir=tmp_path))
    monkeypatch.setattr(provider, 'read_runs',
                        lambda job_id, source, *, paths: provider.CronRead([row], 'sqlite'))
    content = [{'type': 'thinking', 'thinking': 'fixture'}]
    if payload:
        content.append({'type': 'text', 'text': 'fixture'})
    assistant = {'role': 'assistant', 'stopReason': 'length' if length else 'stop',
                 'content': content}
    (tmp_path / f'{session}.jsonl').write_text(json.dumps({'message': assistant}) + '\n')

    assert watchdog.retrigger_or_wait(TODAY, dry_run=True) == 0
    assert bool(spy.get('reruns')) is expect_rerun
    spy.clear()
    day_flag = watchdog.rerun_flag_path(TODAY)
    day_flag.parent.mkdir(parents=True)
    day_flag.write_text('1')
    assert watchdog.alert_brief_missing(TODAY, False, ['brief_missing']) == 0
    assert bool(spy.get('reruns')) is expect_rerun
    assert bool(spy.get('fallbacks')) is not expect_rerun
