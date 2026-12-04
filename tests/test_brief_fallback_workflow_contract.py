"""The backstop has to be able to run, and its silence has to be visible.

Between 2026-07-07 and 2026-08-21, brief-fallback had 34 scheduled runs. All 34
finished in 11-21 seconds on the "already exists" branch. The only five runs
that ever reached the generation branch were manual dispatches, and all five
failed. Nothing anywhere could see either fact, so the backstop read as healthy.

These assertions cover the three defects behind that, and they are written
against the mechanism rather than the wording, because the wording will change.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from clawock.automation import brief_fallback

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "brief-fallback.yml"


@pytest.fixture(scope="module")
def workflow() -> dict:
    # `on:` is the YAML 1.1 boolean True, which is why this reads it back with
    # a lookup rather than the obvious key.
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def job(workflow) -> dict:
    return workflow["jobs"]["fallback"]


@pytest.fixture(scope="module")
def triggers(workflow) -> dict:
    return workflow[True] if True in workflow else workflow["on"]


def _steps_by_name(job) -> dict:
    return {step.get("name", ""): step for step in job["steps"]}


def test_the_provider_chain_is_given_less_time_than_the_job(job):
    """The defect that killed every manual dispatch.

    `timeout` is per attempt, so timeout=900 with MAX_RETRIES=3 is a 45-minute
    budget for the primary alone — inside a job whose limit was 15 minutes. The
    runner killed the job mid-retry and opencode-go was never asked. A budget
    for the whole chain is the only thing that can express "finish in time".
    """
    budget = float(job["env"]["CLAWOCK_LLM_DEADLINE_SECONDS"])
    job_seconds = float(job["timeout-minutes"]) * 60
    assert budget < job_seconds, (
        "the LLM budget must fit inside the job, or the second provider is "
        "unreachable code rather than a fallback"
    )
    from clawock import run_budgets
    assert job_seconds - budget >= run_budgets.POST_DELIVERY_BUDGET_SECONDS, (
        "postflight's rebuild-and-push chain has a declared worst case; what "
        "is left of the job after the provider chain has to hold it (#2354)"
    )
    assert budget >= brief_fallback.BRIEF_LLM_TIMEOUT_SECONDS, (
        "the chain deadline must not silently shorten the fallback's one "
        "long-context generation attempt"
    )


def test_the_backstop_gets_more_than_one_shot_at_its_window(triggers):
    """Measured drift for this slot is +89..159 minutes, which lands the run at
    or past its own `HOUR >= 10 HKT` gate. One attempt is a coin flip; the skip
    check is idempotent, so extra attempts cost seconds."""
    weekday = [c["cron"] for c in triggers["schedule"] if c["cron"].endswith("1-5")]
    assert len(weekday) >= 3, "one scheduled attempt cannot absorb the measured drift"

    minutes = sorted(int(c.split()[0]) + 60 * int(c.split()[1]) for c in weekday)
    assert minutes[0] >= 25, (
        "nothing may fire before 00:25 UTC — earlier races the primary brief "
        "that is still generating, which is what produced a duplicate on 2026-06-10"
    )
    assert minutes[-1] <= 90, (
        "an attempt scheduled past 01:30 UTC cannot land inside the usefulness "
        "window even with no drift at all"
    )


def test_a_rehearsal_exists_and_can_never_publish(job):
    """Five manual dispatches all failed and nobody learned anything from it,
    because the only way to exercise the chain was to run it for real. A drill
    that could publish would not be a drill."""
    steps = _steps_by_name(job)
    rehearsal = next((n for n in steps if "Rehearsal" in n), None)
    assert rehearsal, "there must be a way to exercise the generation chain on purpose"

    # `postflight --dry-run` is the drill's own consumer check: it validates
    # and writes nothing outside the runner. Every other postflight publishes.
    publishing = [name for name, step in steps.items()
                  if "safe_push" in str(step.get("run", ""))
                  or re.search(r"brief postflight(?! --dry-run)", str(step.get("run", "")))
                  or "Commit" in name]
    assert publishing, "this test is worthless if it stops matching the publishing steps"
    for name in publishing:
        assert "!= 'rehearsal'" in steps[name].get("if", ""), (
            f"step {name!r} can run during a rehearsal — a drill must not "
            "publish, commit or push"
        )


def test_the_rehearsal_fails_when_the_chain_produces_nothing(job):
    """A rehearsal that passes whatever happens answers no question at all."""
    steps = _steps_by_name(job)
    rehearsal = next(step for name, step in steps.items() if "Rehearsal" in name)
    run = rehearsal["run"]
    assert "::error::" in run and "exit 1" in run, (
        "the rehearsal must go red when no brief was produced"
    )


def test_the_rehearsal_judges_this_run_not_the_checkout(job):
    """#2818: the drill runs when the primary brief is healthy, so today's
    pre-open.md is already in the checkout. On 2026-10-07 all three provider
    attempts failed and the step reported "produced 44612 bytes" off that file.
    The verdict has to come from the generation step's own outcome and from
    what that run wrote, never from a file being present.
    """
    steps = _steps_by_name(job)
    generate = next(step for step in job["steps"]
                    if step.get("run", "").strip() == "clawock-brief-fallback")
    rehearsal = next(step for name, step in steps.items() if "Rehearsal" in name)
    run = rehearsal["run"]

    assert f"steps.{generate['id']}.outcome" in str(rehearsal.get("env")), (
        "the verdict must read whether the generation step itself succeeded")
    order = [run.index(command) for command in (
        "clawock-brief-fallback --verify-receipt", "clawock brief render",
        "clawock brief postflight --dry-run")]
    assert order == sorted(order), "receipt, then render, then the consumer check"
    assert not re.search(r"-[sfe] \S*pre-open\.md", run), (
        "a file-exists test cannot tell this run's brief from the checkout's")


def test_the_rehearsal_runs_on_a_trading_day(triggers):
    """preflight on a closed market produces a red that says nothing about
    whether the backstop works — the false-red pattern this repo keeps paying
    for."""
    schedules = [c["cron"] for c in triggers["schedule"]]
    rehearsal = [c for c in schedules if not c.endswith("1-5")]
    assert rehearsal, "the rehearsal must be scheduled, not only dispatchable"
    for cron in rehearsal:
        dow = cron.split()[4]
        assert dow not in {"0", "6", "7"}, f"{cron} falls on a weekend"


def test_every_branch_of_the_skip_decision_is_recorded(job):
    """The whole defect was six weeks of green runs that never entered the
    generation branch, with nothing able to notice."""
    text = WORKFLOW.read_text(encoding="utf-8")
    decision = text.split("id: check", 1)[1].split("- name:", 1)[0]
    branches = set(re.findall(r'branch=([a-z-]+)', decision))
    assert branches == {"rehearsal", "already-exists", "partial-awaiting-dispatch", "too-late", "generated"}, (
        f"a skip path with no recorded branch is an invisible one: {branches}"
    )

    steps = _steps_by_name(job)
    recorder = next(step for name, step in steps.items() if "Record which branch" in name)
    assert recorder.get("if") == "always()", (
        "the branch record is the only trace a skipped run leaves; it cannot "
        "itself be conditional"
    )


def test_declining_to_help_is_a_warning_not_a_silence():
    """`too-late` means: the primary may have failed and nothing replaced it.
    That is the one outcome that must never scroll past unremarked."""
    text = WORKFLOW.read_text(encoding="utf-8")
    late = text.split('elif [ "$HOUR" -ge 10 ]', 1)[1].split("else", 1)[0]
    assert "::warning::" in late


def test_the_backstop_has_a_concurrency_lane_of_its_own(workflow):
    """#1913: in the shared `data-write` group a newer queued writer cancels
    the one pending run, so the 09:05 dispatch could vanish behind the scans."""
    group = workflow["concurrency"]["group"]
    shared = []
    for path in WORKFLOW.parent.glob("*.yml"):
        if path == WORKFLOW:
            continue
        other = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        lanes = [other.get("concurrency")] + [
            job.get("concurrency") for job in (other.get("jobs") or {}).values()]
        if any(isinstance(lane, dict) and lane.get("group") == group for lane in lanes):
            shared.append(path.name)
    assert shared == []
    assert workflow["concurrency"]["cancel-in-progress"] is False


def test_failed_postflight_uploads_only_the_public_diagnostic(job):
    steps = _steps_by_name(job)
    collector = steps['Prepare public postflight diagnostics']
    uploader = steps['Upload public postflight diagnostics']
    assert collector['if'].startswith('always()')
    assert uploader['if'] == "always() && steps.postflight-diagnostics.outputs.ready == 'true'"
    assert uploader['with']['path'] == '${{ runner.temp }}/brief-postflight-diagnostics.json'
    assert 'tail -20' not in steps['Commit + push']['run']


@pytest.mark.parametrize('status_file', [True, False])
def test_diagnostics_keep_full_phase_history_without_raw_payloads(tmp_path, status_file):
    import json
    import subprocess
    import sys

    runner = tmp_path / 'runner'
    logs = tmp_path / 'logs'
    runner.mkdir()
    logs.mkdir()
    private = 'UNPUBLISHED MESSAGE OR CREDENTIAL'
    lines = ['judgment field 缺失 ' + private, 'offhost phase dashboard_build exit 0']
    lines += [private] * 25 + ['site deploy was not requested: ' + private]
    (runner / 'postflight.log').write_text('\n'.join(lines))
    (runner / 'postflight.exit').write_text('2\n')
    (runner / 'postflight.json').write_text(json.dumps({
        'publication_ready': True, 'commit_ok': False,
        'data_plane_status': 'failed', 'projection_status': 'valid',
        'issues': [lines[0]], 'commit_msg': private,
    }))
    if status_file:
        (logs / 'dashboard_build_status.json').write_text(json.dumps({
            'build_ok': True, 'publish_ok': False, 'tail': private,
        }))

    subprocess.run([sys.executable, str(ROOT / 'ops/publish/brief_fallback_diagnostics.py'),
                    runner, logs], check=True)
    raw = (runner / 'brief-postflight-diagnostics.json').read_text()
    assert private not in raw
    artifact = json.loads(raw)
    assert artifact['postflight_exit'] == 2
    assert artifact['result']['issues'] == [['validation_missing', 'validation_judgment']]
    assert artifact['result']['publication_ready'] is True
    assert artifact['result']['commit_ok'] is False
    assert artifact['result']['data_plane_status'] == 'failed'
    assert artifact['dashboard_build'] == (
        {'build_ok': True, 'publish_ok': False} if status_file else {'receipt_state': 'missing'}
    )
    assert len(artifact['log']) == len(lines)
    assert artifact['log'][1] == {'phase': 'dashboard_build', 'exit': 0}
    assert artifact['log'][-1] == ['deploy_dispatch']
