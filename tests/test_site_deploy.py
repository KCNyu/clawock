"""Storing a generation and making it visible are different jobs (#314).

They were the same act here: a `dashboard:` commit matched the Pages workflow's
`paths:` filter, so pushing the data *was* the trigger. Once the data leaves
`master` the trigger leaves with it, and the failure mode is the quiet one — the
site keeps serving the last generation it happened to build, with every gate
green.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clawock.publish import GitHubDispatchDeployer, NullDeployer  # noqa: E402

WORKFLOW = (ROOT / ".github/workflows/pages.yml").read_text()


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def workspace(tmp_path):
    """A checkout with a remote and a fake `gh`, so a publish can run for real."""
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", "-b", "master", str(origin))
    work = tmp_path / "work"
    (work / "assets" / "data").mkdir(parents=True)
    _git(work, "init", "-b", "master")
    _git(work, "config", "user.name", "test")
    _git(work, "config", "user.email", "test@example.invalid")
    _git(work, "remote", "add", "origin", str(origin))
    # Every member of the published generation, read from the publisher rather
    # than restated — the set grew from four to six in #325, and a fixture that
    # named them would have silently tested a smaller generation.
    sys.path.insert(0, str(ROOT / "ops" / "publish"))
    from publish_data_branch import DATA_PLANE_FILES
    # The contract that names them, so the child resolves its own outputs from
    # this workspace rather than from the developer's checkout — which is what
    # `CLAWOCK_WORKSPACE` below makes it do for everything it writes too.
    contract = ROOT / "config" / "dashboard-outputs.json"
    (work / "config").mkdir(parents=True, exist_ok=True)
    (work / "config" / contract.name).write_text(
        contract.read_text(encoding="utf-8"), encoding="utf-8")
    for name in DATA_PLANE_FILES:
        target = work / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps({"generated_at": "2026-08-05T00:00:00Z", "name": name}),
            encoding="utf-8")
    (work / "README.md").write_text("source\n", encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-m", "seed")
    _git(work, "push", "-u", "origin", "master")
    return work


def _fake_gh(tmp_path, *, exit_code=0):
    """A `gh` that records its arguments AND the request body it was handed.

    Recording only the arguments is what let a real 422 through: the body was
    being sent as `--raw-field client_payload={...}`, which GitHub receives as a
    *string*, and it requires an object. A fake that just exits 0 agrees with
    anything — the assertions below parse what it captured.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    log = tmp_path / "gh.log"
    body = tmp_path / "gh.body"
    (bin_dir / "gh").write_text(
        f'#!/usr/bin/env bash\n'
        f'printf "%s\\n" "$*" >> {log}\n'
        f'if [ -t 0 ]; then :; else cat > {body}; fi\n'
        f'exit {exit_code}\n',
        encoding="utf-8")
    (bin_dir / "gh").chmod(0o755)
    return bin_dir, log, body


def _publish(workspace, bin_dir, *extra):
    # Name the workspace for the child too: the publisher now records a failed
    # publish as a degradation, and a run that did not say where it lives would
    # write that into the developer's own checkout.
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
           "CLAWOCK_WORKSPACE": str(workspace)}
    return subprocess.run(
        [sys.executable, str(ROOT / "ops/publish/publish_data_branch.py"),
         "--root", str(workspace), "--remote", "origin", *extra],
        cwd=workspace, env=env, capture_output=True, text=True)


def test_the_dispatch_names_the_event_the_workflow_listens_for(tmp_path):
    """Two files have to agree on a string neither can validate at runtime. A
    rename on one side alone leaves the publisher reporting a successful request
    for an event nothing handles — every gate green, site frozen."""
    bin_dir, log, body = _fake_gh(tmp_path)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    subprocess.run([sys.executable, "-c",
                    "import sys; sys.path.insert(0, %r);"
                    "from clawock.publish import GitHubDispatchDeployer as D;"
                    "D('KCNyu/clawock').request('why')" % str(ROOT / "src")],
                   env=env, check=True, capture_output=True, text=True)

    assert "repos/KCNyu/clawock/dispatches" in log.read_text()
    sent = json.loads(body.read_text())
    declared = re.search(r"repository_dispatch:\s*\n\s*types:\s*\[([^\]]+)\]",
                         WORKFLOW).group(1)

    assert sent["event_type"] in [name.strip() for name in declared.split(",")]
    # GitHub rejects a `client_payload` that is not an object, with a 422 the
    # publisher reports as "the site deploy was not requested" — a real failure
    # that a fake `gh` exiting 0 was perfectly happy with.
    assert isinstance(sent.get("client_payload"), dict), sent
    # Both dispatched workflows title their run with it (`run-name`).
    assert sent["client_payload"]["reason"] == "why", sent


def test_a_dispatched_run_is_allowed_to_deploy():
    """The build job runs for pull requests too, so the deploy job's condition is
    the only thing deciding what reaches the site. Adding the trigger without
    adding it here would build the new generation and deploy nothing."""
    block = WORKFLOW.split("  deploy:", 1)[1].split("needs:", 1)[0]
    condition = "\n".join(line for line in block.splitlines()
                          if not line.strip().startswith("#"))

    assert "github.event_name == 'repository_dispatch'" in condition
    assert "pull_request" not in condition, (
        "a pull request build must never reach the live site")


def test_a_publish_that_could_not_ask_for_a_deploy_is_not_success(workspace, tmp_path):
    """A generation on the branch that never reached the site is exactly the
    failure this seam exists to surface — nothing else in the system notices a
    frozen site. It must not exit 0."""
    bin_dir, _, _ = _fake_gh(tmp_path, exit_code=1)

    result = _publish(workspace, bin_dir, "--deploy")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "site deploy was not requested" in result.stderr
    assert "published" in result.stdout, (
        "the publish itself succeeded and must still be reported")

    before = _git(workspace, "ls-remote", "origin", "refs/heads/data-plane")
    bin_dir, log, _ = _fake_gh(tmp_path)
    _edit(workspace, "assets/data/dashboard.json", generated_at="second build")
    assert _publish(workspace, bin_dir, "--deploy").returncode == 0
    assert _publish(workspace, bin_dir, "--deploy").returncode == 0
    assert _git(workspace, "ls-remote", "origin", "refs/heads/data-plane") == before
    assert len(log.read_text().splitlines()) == 2  # failed request and successful retry


def test_a_dispatch_that_timed_out_is_recorded_like_a_refused_one(
        workspace, tmp_path, monkeypatch):
    """#1929: the request's own timeout raises TimeoutExpired, which is not a
    CalledProcessError, so it escaped the handler and the failure was never
    recorded — the one class that does not repair itself on the next tick."""
    import publish_data_branch as publisher

    def hung(self, reason=""):
        raise subprocess.TimeoutExpired(["gh", "api"], 120)

    noted = []
    monkeypatch.setattr(publisher.GitHubDispatchDeployer, "request", hung)
    monkeypatch.setattr(publisher, "note_failure",
                        lambda kind, reason: noted.append(kind))
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(workspace))
    monkeypatch.chdir(workspace)
    monkeypatch.setattr(sys, "argv", ["publish_data_branch.py", "--root", str(workspace),
                                      "--remote", "origin", "--deploy"])

    assert publisher.main() == 1
    assert noted == ["data_plane_deploy_not_requested"]


def test_an_unchanged_generation_asks_for_nothing(workspace, tmp_path):
    """72 ticks a day, and most change nothing. Asking every time would rebuild
    and redeploy the site for a generation it already serves."""
    bin_dir, log, body = _fake_gh(tmp_path)

    first = _publish(workspace, bin_dir, "--deploy")
    second = _publish(workspace, bin_dir, "--deploy")

    assert first.returncode == 0 and second.returncode == 0
    assert "already holds this generation" in second.stdout
    assert "publication=early_equivalent" in second.stderr
    assert len(log.read_text().splitlines()) == 1, (
        "the unchanged republish must not have asked for a deploy")


def _edit(workspace, name, **fields):
    path = workspace / name
    path.write_text(json.dumps({**json.loads(path.read_text()), **fields}))


def test_clock_and_display_status_do_not_commit_but_real_changes_do(workspace, tmp_path):
    bin_dir, log, _ = _fake_gh(tmp_path)
    dashboard = "assets/data/dashboard.json"
    overview = "assets/data/overview.json"
    heartbeat = "assets/data/cron-heartbeats.json"
    outcomes = "assets/data/workflow-outcomes.json"
    def summary(slot, count):
        return {"window_hours": 36, "generated_at": slot, "counts": {"ok": count},
                "due_no_record": 0, "recent": [{"slot": slot}],
                "degraded_slots": [{"slot": slot}], "no_record_slots": []}

    def provenance(ref):
        return {"provenance": {"ledger": {"source_ref": ref, "source_digest": "unchanged"}}}

    _edit(workspace, dashboard, totals=1, cron_schedule={"running": True},
          fx={"age": 1, "age_hours": 1, "rate": 7.8},
          workflow_outcomes=summary("old", 1), decision_metrics=provenance("old"))
    _edit(workspace, overview, workflow_outcomes=summary("old", 1))
    for name in (heartbeat, outcomes):
        (workspace / name).write_text('{"schema_version":1}')
    assert _publish(workspace, bin_dir, "--deploy").returncode == 0
    before = _git(workspace, "ls-remote", "origin", "refs/heads/data-plane").split()[0]
    _edit(workspace, dashboard, generated_at="new", cron_schedule={"running": False},
          fx={"age": 2, "age_hours": 2, "rate": 7.8},
          workflow_outcomes=summary("new", 2), decision_metrics=provenance("new"))
    _edit(workspace, overview, generated_at="new", generation_id="new",
          workflow_outcomes=summary("new", 2))
    _edit(workspace, heartbeat, updated_at="new", events=[{"state": "ran", "updated_at": "new"}])
    _edit(workspace, outcomes, updated_at="new", records=[{"status": "failed"}])
    assert _publish(workspace, bin_dir, "--deploy").returncode == 0
    assert _git(workspace, "ls-remote", "origin", "refs/heads/data-plane").split()[0] == before

    _edit(workspace, dashboard, totals=2)
    assert _publish(workspace, bin_dir, "--deploy").returncode == 0
    _git(workspace, "fetch", "origin", "data-plane")
    assert _git(workspace, "rev-parse", "origin/data-plane^") == before
    for name in (dashboard, overview):
        assert json.loads(_git(workspace, "show", f"origin/data-plane:{name}")) == json.loads(
            (workspace / name).read_text())
    tree = _git(workspace, "ls-tree", "-r", "--name-only", "origin/data-plane")
    assert heartbeat not in tree and outcomes not in tree
    assert len(log.read_text().splitlines()) == 2


def test_actionable_status_rides_the_next_real_publication(workspace, tmp_path):
    bin_dir, log, _ = _fake_gh(tmp_path)
    path = "assets/data/dashboard.json"
    _edit(workspace, path, workflow_outcomes={"due_no_record": 0},
          cron_schedule={"date": "2026-12-04", "jobs": []})
    assert _publish(workspace, bin_dir, "--deploy").returncode == 0
    before = _git(workspace, "ls-remote", "origin", "refs/heads/data-plane")

    _edit(workspace, path, workflow_outcomes={"due_no_record": 1, "no_record_slots": [
        {"slot": "2026-12-04T08:03:00+08:00", "job": "fixture"}]})
    assert _publish(workspace, bin_dir, "--deploy").returncode == 0
    missed = _git(workspace, "ls-remote", "origin", "refs/heads/data-plane")
    assert missed == before

    _edit(workspace, path, workflow_outcomes={"due_no_record": None, "degradations": [
        {"kind": "delivery_ledger_unreadable", "detail": "fixture", "count": 1}]},
        cron_schedule={"date": "2026-12-05", "jobs": []})
    assert _publish(workspace, bin_dir, "--deploy").returncode == 0
    assert _git(workspace, "ls-remote", "origin", "refs/heads/data-plane") == missed
    assert len(log.read_text().splitlines()) == 1

    _edit(workspace, path, custom_content="substantive")
    assert _publish(workspace, bin_dir, "--deploy").returncode == 0
    assert _git(workspace, "ls-remote", "origin", "refs/heads/data-plane") != missed
    assert len(log.read_text().splitlines()) == 2
    published = json.loads(_git(workspace, "show", f"origin/data-plane:{path}"))
    assert published["cron_schedule"]["date"] == "2026-12-05"
    assert published["workflow_outcomes"]["degradations"][0]["kind"] == "delivery_ledger_unreadable"


@pytest.mark.parametrize("kind", ["day", "degradation", "exception", "build_status"])
def test_independent_diagnostic_changes_are_equivalent(kind):
    publisher = _publisher()
    path = "assets/data/dashboard.json"
    before = {"workflow_outcomes": {"due_no_record": 0},
              "cron_schedule": {"date": "2026-12-04", "jobs": [
                  {"job": "fixture", "slots": [{"at": "08:03", "state": "running"}]}]}}
    after = json.loads(json.dumps(before))
    if kind == "day":
        after["cron_schedule"]["date"] = "2026-12-05"
    elif kind == "degradation":
        after["workflow_outcomes"]["degradations"] = [{"kind": "fixture", "count": 1}]
    elif kind == "exception":
        after["cron_schedule"]["jobs"][0]["slots"][0]["state"] = "failed"
    else:
        after["build_status"] = {"healthy": False, "files": [{"stale": True}]}
    assert publisher.publication_equivalent(ROOT)(path, json.dumps(before), json.dumps(after))


def test_repairs_missing_and_lagging_remote_without_local_changes(workspace, tmp_path):
    from clawock.publish import GitBranchStore

    bin_dir, _, _ = _fake_gh(tmp_path)
    store = GitBranchStore(workspace, "data-plane")
    dashboard = "assets/data/dashboard.json"
    lagging = store.publish({dashboard: '{"totals": 0}'})
    assert _publish(workspace, bin_dir).returncode == 0
    _git(workspace, "fetch", "origin", "data-plane")
    assert _git(workspace, "rev-parse", "origin/data-plane^") == lagging.receipt
    assert json.loads(store.read("origin/data-plane", dashboard)) == json.loads((workspace / dashboard).read_text())
    assert store.read("origin/data-plane", "assets/data/workflow-outcomes.json") is None

    _git(workspace, "push", "origin", "--delete", "data-plane")
    assert _publish(workspace, bin_dir).returncode == 0
    _git(workspace, "fetch", "origin", "data-plane")
    assert _git(workspace, "rev-list", "--count", "origin/data-plane") == "1"


def test_format_only_republish_does_not_create_another_generation(workspace, tmp_path):
    bin_dir, log, _ = _fake_gh(tmp_path)
    from clawock.publish import GitBranchStore

    dashboard = "assets/data/dashboard.json"
    candidate = {"totals": 7, "labels": ["港股", "美股"]}
    (workspace / dashboard).write_text(json.dumps(candidate, indent=2, ensure_ascii=False))
    store = GitBranchStore(workspace, "data-plane")
    assert _publish(workspace, bin_dir, "--deploy").returncode == 0
    _git(workspace, "fetch", "origin", "data-plane")
    before = _git(workspace, "rev-parse", "origin/data-plane")
    assert store.read(before, dashboard) == json.dumps(candidate, ensure_ascii=False, separators=(",", ":"))

    (workspace / dashboard).write_text(json.dumps(candidate, indent=4))
    assert _publish(workspace, bin_dir, "--deploy").returncode == 0
    assert _git(workspace, "ls-remote", "origin", "refs/heads/data-plane").split()[0] == before
    assert len(log.read_text().splitlines()) == 1


def test_legacy_receipts_are_removed_from_existing_generation(workspace, tmp_path):
    from clawock.publish import GitBranchStore
    from cron_receipts import LEGACY_RECEIPTS

    bin_dir, _, _ = _fake_gh(tmp_path)
    assert _publish(workspace, bin_dir).returncode == 0
    store = GitBranchStore(workspace, "data-plane")
    legacy = store.publish(dict.fromkeys(LEGACY_RECEIPTS, "{}"), overlay=True)
    assert _publish(workspace, bin_dir).returncode == 0
    tip = _git(workspace, "ls-remote", "origin", "refs/heads/data-plane").split()[0]
    assert tip != legacy.receipt
    assert all(store.read(tip, name) is None for name in LEGACY_RECEIPTS)


def test_failed_push_is_retried_against_the_remote_even_without_new_inputs(
        workspace, monkeypatch):
    import publish_data_branch as publisher
    from clawock.publish import store as store_module

    monkeypatch.setattr(sys, "argv", ["publish_data_branch.py", "--root", str(workspace)])
    monkeypatch.setattr(publisher, "note_failure", lambda *_: None)
    monkeypatch.setattr(store_module.time, "sleep", lambda _: None)
    assert publisher.main() == 0
    before = _git(workspace, "ls-remote", "origin", "refs/heads/data-plane").split()[0]
    _edit(workspace, "assets/data/dashboard.json", totals=2)

    original = publisher.GitBranchStore._git

    def refused(self, *args, **kwargs):
        if args[0] == "push":
            raise subprocess.CalledProcessError(1, args)
        return original(self, *args, **kwargs)

    with monkeypatch.context() as failure:
        failure.setattr(publisher.GitBranchStore, "_git", refused)
        assert publisher.main() == 1
    assert _git(workspace, "ls-remote", "origin", "refs/heads/data-plane").split()[0] == before
    assert publisher.main() == 0
    _git(workspace, "fetch", "origin", "data-plane")
    assert _git(workspace, "rev-parse", "origin/data-plane^") == before


def test_confirmed_remote_push_with_lost_reply_still_requests_deploy(
        workspace, monkeypatch):
    import publish_data_branch as publisher
    from clawock.publish import store as store_module

    monkeypatch.setattr(sys, "argv", ["publish_data_branch.py", "--root", str(workspace), "--deploy"])
    monkeypatch.setattr(store_module.time, "sleep", lambda _: None)
    deploys = []
    monkeypatch.setattr(publisher.GitHubDispatchDeployer, "request",
                        lambda _, reason: deploys.append(reason) or "requested")
    original = publisher.GitBranchStore._git

    def lost_reply(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        if args[0] == "push":
            raise subprocess.TimeoutExpired(args, 120)
        return result

    monkeypatch.setattr(publisher.GitBranchStore, "_git", lost_reply)
    assert publisher.main() == 0
    published = _git(workspace, "ls-remote", "origin", "refs/heads/data-plane").split()[0]
    assert deploys == [f"data-plane {published[:12]}"]


def test_publishing_without_the_flag_asks_no_one(workspace, tmp_path):
    """A third party publishing to a filesystem has nobody to ask. The deploy
    request is this instance's configuration, so it is opt-in."""
    bin_dir, log, body = _fake_gh(tmp_path)

    result = _publish(workspace, bin_dir)

    assert result.returncode == 0
    assert not log.exists(), "a publish without --deploy must not invoke gh"


def test_the_null_deployer_reports_rather_than_pretends():
    """"No deploy step" is a decision the code states once, not a branch every
    caller writes."""
    assert NullDeployer().request("anything")
    assert GitHubDispatchDeployer("owner/repo").event_type == "data-plane-published"


def _publisher():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "publish_data_branch_under_test", ROOT / "ops/publish/publish_data_branch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Stored:
    def _git_blobs(self, receipt, names):
        return {name: self.files[name] for name in names}

    def __init__(self, files):
        self.files = files

    def read(self, receipt, name):
        return self.files.get(name)


def _generation(*, totals=1, slot="running", evidence=None):
    status = {"recent": [{"job": "intraday", "raw_execution": {"status": slot}}]}
    files = {
        "assets/data/overview.json": json.dumps(
            {"generation_id": slot, "totals": totals, "workflow_outcomes": status}),
        "assets/data/dashboard.json": json.dumps(
            {"generated_at": slot, "totals": totals, "workflow_outcomes": status,
             "cron_schedule": {"jobs": [{"last_success_at": slot}]}}),
        "assets/data/decision_audit.json": json.dumps({"as_of": slot}),
        "assets/data/shadow_portfolio.json": json.dumps({"as_of": slot}),
        "assets/data/decision_trail.json": json.dumps({"as_of": slot}),
    }
    if evidence is not None:
        files["assets/data/evidence.json"] = evidence
    return files


def test_a_slot_finishing_after_its_postflight_published_asks_for_no_deploy():
    """2026-10-28 14:37/14:40: the postflight published while its job ran, the
    next tick published it finished. Same money, same everything else — the
    branch takes it, the site and the gate are not asked again."""
    publisher = _publisher()
    before = _generation(slot="running")
    after = _generation(slot="finished")
    assert publisher.deploy_relevant(_Stored(before), "prev", after, ROOT) is False


def test_decision_map_build_time_rides_the_next_substantive_publish():
    publisher = _publisher()
    path = publisher.DECISION_MAP
    before = {**_generation(), path: '{"generated_at":"earlier","as_of":"2026-12-02"}'}
    after = {**before, path: '{"generated_at":"later","as_of":"2026-12-02"}'}
    changed = {**before, path: '{"generated_at":"later","as_of":"2026-12-03"}'}
    equivalent = publisher.publication_equivalent(ROOT)
    assert equivalent(path, before[path], after[path])
    assert not equivalent(path, before[path], changed[path])
    assert not publisher.deploy_relevant(_Stored(before), "prev", after, ROOT)
    assert publisher.deploy_relevant(_Stored(before), "prev", changed, ROOT)


@pytest.mark.parametrize("after", [
    _generation(slot="finished", totals=2),
    _generation(slot="finished", evidence="{}"),
], ids=["a number moved with the status", "a member appeared"])
def test_anything_beyond_status_still_deploys(after):
    publisher = _publisher()
    assert publisher.deploy_relevant(_Stored(_generation()), "prev", after, ROOT) is True


def test_no_verdict_is_a_deploy():
    publisher = _publisher()
    after = _generation(slot="finished")
    assert publisher.deploy_relevant(_Stored(_generation()), None, after, ROOT) is True
    broken = {**_generation(), "assets/data/dashboard.json": "{not json"}
    assert publisher.deploy_relevant(_Stored(broken), "prev", after, ROOT) is True
    dropped = {**_generation(evidence="{}")}
    assert publisher.deploy_relevant(_Stored(dropped), "prev", after, ROOT) is True


def test_parent_completion_survives_a_concurrent_older_snapshot():
    publisher = _publisher()
    before, after = _generation(slot="finished"), _generation(totals=2)
    for path in publisher.BROWSER_PAYLOADS:
        parent, candidate = map(json.loads, (before[path], after[path]))
        parent["workflow_outcomes"]["source_updated_at"] = "2026-12-04T02:08:00+08:00"
        candidate["workflow_outcomes"]["source_updated_at"] = "2026-12-04T02:03:00+08:00"
        parent["cron_schedule"] = {"jobs": [{"status": "complete"}]}
        before[path], after[path] = map(json.dumps, (parent, candidate))

    carried = publisher.carry_newer_status(_Stored(before), "parent", after)
    for path in publisher.BROWSER_PAYLOADS:
        output, parent = map(json.loads, (carried[path], before[path]))
        assert output["totals"] == 2
        for key in ("workflow_outcomes", "cron_schedule"):
            assert output[key] == parent[key]
        after[path] = after[path].replace("02:03:00", "02:09:00")
    assert publisher.carry_newer_status(_Stored(before), "parent", after) == {}


@pytest.mark.parametrize(("day", "generated", "carry"), [
    ("2026-12-03", "2026-12-05T00:00:00Z", True),
    ("2026-12-04", "2026-12-04T00:22:00Z", True),
    ("2026-12-04", "2026-12-04T08:30:00+08:00", False),
    ("2026-12-05", "2026-12-05T00:10:00Z", False),
    ("2026-12-05", "2026-12-05T00:10:00", True),
    ("2026-12-99", "2026-12-05T00:10:00Z", True),
])
def test_dashboard_keeps_newer_brief_projection(day, generated, carry):
    publisher = _publisher()
    path = publisher.BRIEF_PROJECTION
    parent = {path: json.dumps({"as_of": "2026-12-04", "generated_at": "2026-12-04T08:23:00+08:00"})}
    candidate = {path: json.dumps({"as_of": day, "generated_at": generated})}
    assert publisher.carry_newer_projection(_Stored(parent), "parent", candidate) == (parent if carry else {})


@pytest.mark.parametrize('name', ['dashboard', 'overview'])
def test_a_restored_wire_budget_is_a_publish_and_deploy_even_with_equal_json(name):
    publisher = _publisher()
    before, after = _generation(), _generation()
    path = f'assets/data/{name}.json'
    before[path] += ' ' * 200_000
    assert json.loads(before[path]) == json.loads(after[path])
    assert publisher.publication_equivalent(ROOT)(path, before[path], after[path]) is False
    assert publisher.deploy_relevant(_Stored(before), 'prev', after, ROOT) is True


def test_health_fetch_reads_independent_receipts_after_retirement(workspace, tmp_path):
    from datetime import datetime, timezone
    from cron_receipts import BUILD, HEARTBEATS, OUTCOMES, VARIABLE, encode

    bin_dir, _, _ = _fake_gh(tmp_path)
    assert _publish(workspace, bin_dir).returncode == 0
    destination = tmp_path / "health"
    command = [sys.executable, str(ROOT / "ops/pages/fetch_data_plane.py"),
               "--repo", str(workspace), "--into", str(destination), "--health-receipts"]
    files = {HEARTBEATS: '{"schema_version":1,"events":[]}',
             OUTCOMES: '{"schema_version":1,"records":[]}',
             BUILD: '{"ok":false}'}
    value = encode(files, now=datetime.now(timezone.utc))
    env = {**os.environ, "CLAWOCK_WORKSPACE": str(workspace)}
    run = subprocess.run(command, env={**env, VARIABLE: value},
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    for name, body in files.items():
        assert (destination / name).read_text() == body
    assert (destination / "assets/data/dashboard.json").is_file()

    run = subprocess.run(command, env={**env, VARIABLE: ""},
                         capture_output=True, text=True)
    assert run.returncode == 1


def test_deploy_reads_required_blobs_in_a_single_batch():
    publisher = _publisher()
    before = _generation(slot="running", evidence="evidence")
    after = _generation(slot="finished", evidence="evidence")
    calls = []

    class BatchStore(_Stored):
        def _git_blobs(self, receipt, names):
            calls.append((receipt, set(names)))
            return {name: self.files[name] for name in names}

        def read(self, receipt, name):
            pytest.fail("per-file Git process")

    assert not publisher.deploy_relevant(BatchStore(before), "prev", after, ROOT)
    assert calls == [("prev", set(after))]
    assert publisher.deploy_relevant(BatchStore({}), "prev", after, ROOT)


@pytest.mark.parametrize("name", ["sentiment.json", "influencer_feed.json"])
@pytest.mark.parametrize("path", ["assets/data/dashboard.json", "assets/data/overview.json"])
def test_scan_outage_and_recovery_publish_without_book_changes(name, path):
    publisher = _publisher()
    equivalent = publisher.publication_equivalent(ROOT)

    def generation(age, issues):
        files = _generation()
        payload = json.loads(files[path])
        payload["build_status"] = {"files": [
            {"name": name, "age_hours": age, "subsource_issues": issues}]}
        files[path] = json.dumps(payload)
        return files

    healthy = generation(1, [])
    failed = generation(2, ["feed unavailable"])
    later = generation(3, ["feed unavailable"])
    assert equivalent(path, failed[path], later[path])
    assert not publisher.deploy_relevant(_Stored(failed), "prev", later, ROOT)
    for before, after in ((healthy, failed), (failed, healthy)):
        assert not equivalent(path, before[path], after[path])
        assert publisher.deploy_relevant(_Stored(before), "prev", after, ROOT)
