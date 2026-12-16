"""The host crontab owns *when* for a host-triggered job; OpenClaw still runs it.

kcn 2026-09-12:「openclaw 的 cron 可以触发多轮 ai 吧，那个可以用到 harness，你改成系统
cron 怎么做」— the multi-turn agent run stays OpenClaw's (`openclaw cron run <id>` runs
the job's own payload, isolated session and delivery settings; verified on the host
that a job disabled in OpenClaw still runs in full this way). Only the scheduler
moves, because OpenClaw's swallows cron-expression ticks from 2026.9.1 (#139215).
"""
import importlib.util
import json
import errno
import subprocess
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

import pytest

from clawock import scheduling
from clawock.automation import cron_trigger

ROOT = Path(__file__).resolve().parents[1]
AFTERNOON_SLOT = datetime(2026, 12, 1, 5, 33, 1, tzinfo=timezone.utc)
CMD = '/root/.local/bin/clawock cron-trigger --job-name "港股午后快报" >> /x.log 2>&1'


def _job(host=True, enabled=True):
    job = {"name": "港股午后快报", "enabled": enabled,
           "schedule": {"kind": "cron", "expr": "33 13 * * 1-5", "tz": "Asia/Shanghai"}}
    if host:
        job["trigger"] = {"by": "host", "command": CMD}
    return job


def test_a_host_triggered_job_must_be_disabled_in_openclaw():
    assert scheduling.runtime_enabled(_job(host=False)) is True
    assert scheduling.runtime_enabled(_job(host=True)) is False
    assert scheduling.runtime_enabled(_job(host=True, enabled=False)) is False
    live = {"name": "港股午后快报", "enabled": True,
            "schedule": {"expr": "33 13 * * 1-5", "tz": "Asia/Shanghai"}}
    contract = {"jobs": [_job()], "payload_profiles": {}}
    schedule_errors = [e for e in scheduling.validate_live_jobs(contract, [live])
                       if "schedule" in e]
    assert schedule_errors, "OpenClaw still firing a host-triggered job must be flagged"
    live["enabled"] = False
    assert not [e for e in scheduling.validate_live_jobs(contract, [live]) if "schedule" in e]


def test_the_host_crontab_must_carry_the_trigger_line_at_the_contract_time():
    contract = {"jobs": [_job()]}
    assert any("host trigger command missing" in e
               for e in scheduling.validate_watchdogs(contract, ""))
    assert any("expected '33 13 * * 1-5'" in e
               for e in scheduling.validate_watchdogs(contract, f"34 13 * * 1-5 {CMD}\n"))
    assert not [e for e in scheduling.validate_watchdogs(contract, f"33 13 * * 1-5 {CMD}\n")
                if "host trigger" in e]
    us = _job()
    us["schedule"]["tz"] = "America/New_York"
    assert any("host-timezone" in e for e in scheduling.validate_watchdogs({"jobs": [us]}, ""))


def test_the_trigger_refuses_anything_that_would_run_twice(tmp_path):
    ran = []
    run = lambda job_id: (ran.append(job_id) or (True, "queued"))  # noqa: E731
    contract = {"jobs": [_job(host=False)]}
    assert cron_trigger.trigger("港股午后快报", contract=contract, live_jobs=[],
                                run=run, workspace=tmp_path) == cron_trigger.EXIT_REFUSED
    live = [{"name": "港股午后快报", "id": "job-1", "enabled": True}]
    assert cron_trigger.trigger("港股午后快报", contract={"jobs": [_job()]}, live_jobs=live,
                                run=run, workspace=tmp_path) == cron_trigger.EXIT_REFUSED
    assert ran == []


def test_the_trigger_queues_the_disabled_job_and_logs_it(tmp_path):
    ran = []
    live = [{"name": "港股午后快报", "id": "job-1", "enabled": False}]
    code = cron_trigger.trigger("港股午后快报", contract={"jobs": [_job()]}, live_jobs=live,
                                run=lambda job_id: (ran.append(job_id) or (True, "queued")),
                                workspace=tmp_path, now=AFTERNOON_SLOT)
    assert code == 0 and ran == ["job-1"]
    assert '"ok": true' in (tmp_path / "logs" / "cron-trigger.jsonl").read_text()


def test_check_mode_fires_nothing(tmp_path):
    ran = []
    live = [{"name": "港股午后快报", "id": "job-1", "enabled": False}]
    assert cron_trigger.trigger("港股午后快报", contract={"jobs": [_job()]}, live_jobs=live,
                                run=lambda job_id: ran.append(job_id), workspace=tmp_path,
                                check=True) == 0
    assert ran == []


@pytest.mark.parametrize("source", ["fossil", "empty"])
@pytest.mark.parametrize("check", [False, True])
def test_trigger_requires_current_runtime_state(tmp_path, monkeypatch, source, check):
    # A migrated job can say disabled even after the live scheduler was enabled.
    # Exercise the production read, not the live_jobs injection used above.
    live = [{"name": "港股午后快报", "id": "job-1", "enabled": False}]
    monkeypatch.setattr(cron_trigger.openclaw, "read_jobs", lambda _:
                        cron_trigger.openclaw.CronRead(live if source == "fossil" else [], source))
    ran = []
    code = cron_trigger.trigger(
        "港股午后快报", contract={"jobs": [_job()]}, workspace=tmp_path,
        run=lambda job_id: (ran.append(job_id) or (True, "queued")), check=check)
    assert code == cron_trigger.EXIT_REFUSED
    assert ran == []
    entry = json.loads((tmp_path / "logs" / "cron-trigger.jsonl").read_text())
    assert entry["ok"] is False and entry["source"] == source


@pytest.mark.parametrize("source", ["cli", "sqlite"])
def test_trigger_accepts_authoritative_runtime_sources(tmp_path, monkeypatch, source):
    live = [{"name": "港股午后快报", "id": "job-1", "enabled": False}]
    reads = []

    def read_jobs(requested):
        reads.append(requested)
        return cron_trigger.openclaw.CronRead(live, source) if requested == source else (
            cron_trigger.openclaw.CronRead([], "empty"))

    monkeypatch.setattr(cron_trigger.openclaw, "read_jobs", read_jobs)
    monkeypatch.setattr(cron_trigger.openclaw, "run_cron_job", lambda job_id:
                        (ran.append(job_id) or (True, "queued")))
    ran = []
    assert cron_trigger.trigger(
        "港股午后快报", contract={"jobs": [_job()]}, workspace=tmp_path, now=AFTERNOON_SLOT,
    ) == 0
    assert ran == ["job-1"]
    assert reads == (["sqlite", "cli"] if source == "cli" else ["sqlite"])
    entry = json.loads((tmp_path / "logs" / "cron-trigger.jsonl").read_text())
    assert entry["source"] == source and entry["elapsed_s"] >= 0


def test_the_health_check_still_owes_a_host_triggered_job_its_slots(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "cron_health_check", ROOT / "ops" / "host" / "cron_health_check.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("cron_health_check_under_test", module)
    spec.loader.exec_module(module)

    live = [{"name": "港股午后快报", "id": "job-1", "enabled": False,
             "schedule": {"expr": "33 13 * * 1-5", "tz": "Asia/Shanghai"}}]
    monkeypatch.setattr(module.openclaw, "read_jobs",
                        lambda: module.openclaw.CronRead(live, "cli"))
    monkeypatch.setattr(scheduling, "load_contract", lambda *a, **k: {"jobs": [_job()]})
    jobs = module.load_runtime_jobs()
    assert jobs[0]["enabled"] is True and jobs[0]["schedule"]["expr"] == "33 13 * * 1-5"

    # #2074: a contract that cannot be read used to hand back the live flags,
    # where this job is disabled — its slots left the report and it exited 0.
    def unreadable(*a, **k):
        raise FileNotFoundError("config/cron-schedules.json")

    monkeypatch.setattr(scheduling, "load_contract", unreadable)
    with pytest.raises(FileNotFoundError):
        module.load_runtime_jobs()
    # And the pre-6.1 fossil is not the live schedule, as for the sibling readers.
    monkeypatch.setattr(scheduling, "load_contract", lambda *a, **k: {"jobs": [_job()]})
    monkeypatch.setattr(module.openclaw, "read_jobs",
                        lambda: module.openclaw.CronRead(live, "fossil"))
    with pytest.raises(RuntimeError, match="fossil"):
        module.load_runtime_jobs()


def test_all_mode6_report_jobs_are_host_triggered():
    contract = scheduling.load_contract()
    hosted = [job["name"] for job in contract["jobs"] if scheduling.host_trigger(job)]
    expected_mode6 = [
        job["name"] for job in contract["jobs"] if job.get("mode") == "Mode 6"
    ]
    assert set(hosted) == {
        "盘中盯盘", "美股盘中盯盘", "美股盘中盯盘-overnight",
        "盘前深度简报",
        "港股开盘报告",
        "港股午盘报告",
        "港股午后快报",
        "港股收盘报告",
        "美股开盘报告",
        "美股收盘报告",
    }
    assert len(expected_mode6) == 6
    for job in contract["jobs"]:
        if job.get("mode") == "Mode 6":
            trigger = scheduling.host_trigger(job)
            assert trigger is not None
            slot = f"{job['market']}-{job['phase']}"
            assert f"/logs/cron-runs/{slot}.jsonl" in trigger["command"]
        elif job["name"] in hosted:
            profile = scheduling.execution_for_job(contract, job)
            assert profile["ledger"] in job["trigger"]["command"]
        else:
            assert scheduling.host_trigger(job) is None


@pytest.mark.parametrize("slot_time", [
    AFTERNOON_SLOT - timedelta(days=1),  # November 30 actual late start
    AFTERNOON_SLOT,  # December 1 slot replay
])
def test_hk_afternoon_timeout_claim_is_reconciled_without_resubmitting(tmp_path, monkeypatch, slot_time):
    provider = cron_trigger.openclaw
    calls = []
    current = []

    def launch(argv, timeout):
        calls.append((argv, timeout))
        raise subprocess.TimeoutExpired(argv, timeout)

    monkeypatch.setattr(provider, "_run_enqueue_command", launch)
    monkeypatch.setattr(provider, "_sqlite_runs", lambda *_, **__: [])
    monkeypatch.setattr(provider, "_sqlite_jobs", lambda: current)
    args = dict(contract={"jobs": [_job()]}, workspace=tmp_path, now=slot_time,
                live_jobs=[{"name": "港股午后快报", "id": "job-1", "enabled": False}])
    assert cron_trigger.trigger("港股午后快报", **args) == 1
    assert cron_trigger.trigger("港股午后快报", **args) == 1
    [claim] = (tmp_path / "logs" / "cron-enqueue").glob("*.json")
    row = json.loads(claim.read_text())
    assert row["slot"] == f"{slot_time.date()}T13:33:00+08:00"
    assert row["ok"] is None

    current.append({"id": "job-1", "state": {"runningAtMs": row["since_ms"] + 11 * 60_000}})
    assert cron_trigger.trigger("港股午后快报", **args) == 0
    assert cron_trigger.trigger("港股午后快报", **args) == 0
    assert len(calls) == 1
    assert calls[0][0][-2:] == ["--timeout", "105000"]
    assert calls[0][1] == 120


def test_confirmed_process_creation_failure_is_retried_once(monkeypatch):
    provider = cron_trigger.openclaw
    real_popen = subprocess.Popen
    calls = []

    def spawn(argv, **kwargs):
        calls.append(argv)
        if len(calls) == 1:
            raise OSError(errno.EAGAIN, "temporarily unable to start process")
        reply = json.dumps({"ok": True, "enqueued": True, "runId": "one"})
        return real_popen([sys.executable, "-c", f"print({reply!r})"], **kwargs)

    monkeypatch.setattr(provider.subprocess, "Popen", spawn)
    ok, detail = provider.run_cron_job("job-1", binary="openclaw-fixture")
    assert ok is True and "one" in detail
    assert len(calls) == 2
