"""One build, manifest-listed public outputs, one semantic publication contract."""
import json
import os
import re
import subprocess
import sys
import pytest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INSTANCE_HARNESS = ROOT / 'src' / 'clawock' / 'harness'
from clawock.publish import outputs as dashboard_outputs


EXPECTED = {
    "assets/data/overview.json",
    "assets/data/dashboard.json",
    "assets/data/decision_audit.json",
    "assets/data/shadow_portfolio.json",
    "assets/data/decision_trail.json",
}


def _git(root, *args):
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _write(root, path, value):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def _repo(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.name", "test")
    _git(tmp_path, "config", "user.email", "test@example.com")
    contract = tmp_path / "config" / "dashboard-outputs.json"
    contract.parent.mkdir(parents=True, exist_ok=True)
    contract.write_text(
        (ROOT / "config" / "dashboard-outputs.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    values = {
        "assets/data/overview.json": {
            "schema_version": 1,
            "generation_id": "old",
            "generated_at": "old",
            "book": {"value": 10},
        },
        "assets/data/dashboard.json": {
            "generated_at": "old",
            "freshness": {"age_hours": 1, "days_behind": 0, "stale": False},
            "book": {"value": 10},
        },
        "assets/data/decision_audit.json": {
            "as_of": "old",
            "records": [{"id": "d1", "outcome": "win"}],
        },
        "assets/data/shadow_portfolio.json": {
            "as_of": "old",
            "curves": {"USD": [{"date": "2026-07-17", "value": 10}]},
        },
        "assets/data/decision_trail.json": {
            "as_of": "old",
            "decision_traces": [{"ticker": "SPCH", "date": "2026-08-20", "action": "buy"}],
        },
    }
    for path, value in values.items():
        _write(tmp_path, path, value)
    _git(tmp_path, "add", "--", *dashboard_outputs.output_paths(ROOT))
    _git(tmp_path, "commit", "-qm", "seed")
    return values


def test_clock_only_rebuild_is_restored_instead_of_published(tmp_path):
    original = _repo(tmp_path)
    rebuilt = {
        "assets/data/overview.json": {
            "schema_version": 1,
            "generation_id": "new",
            "generated_at": "new",
            "book": {"value": 10},
        },
        "assets/data/dashboard.json": {
            "generated_at": "new",
            "freshness": {"age_hours": 9, "days_behind": 3, "stale": False},
            "book": {"value": 10},
        },
        "assets/data/decision_audit.json": {
            "as_of": "new",
            "records": [{"id": "d1", "outcome": "win"}],
        },
        "assets/data/shadow_portfolio.json": {
            "as_of": "new",
            "curves": {"USD": [{"date": "2026-07-17", "value": 10}]},
        },
    }
    for path, value in rebuilt.items():
        _write(tmp_path, path, value)

    assert dashboard_outputs.semantic_changed_paths(tmp_path) == []
    for path, value in original.items():
        assert json.loads((tmp_path / path).read_text()) == value


def test_real_sidecar_change_is_returned_with_exact_path(tmp_path):
    original = _repo(tmp_path)
    _write(tmp_path, "assets/data/dashboard.json", {
        **original["assets/data/dashboard.json"],
        "generated_at": "new",
    })
    _write(tmp_path, "assets/data/decision_audit.json", {
        **original["assets/data/decision_audit.json"],
        "as_of": "new",
    })
    _write(tmp_path, "assets/data/shadow_portfolio.json", {
        "as_of": "new",
        "curves": {"USD": [
            {"date": "2026-07-17", "value": 10},
            {"date": "2026-07-18", "value": 12},
        ]},
    })

    assert dashboard_outputs.semantic_changed_paths(tmp_path) == [
        "assets/data/shadow_portfolio.json"
    ]
    assert json.loads(
        (tmp_path / "assets/data/decision_audit.json").read_text()
    ) == original["assets/data/decision_audit.json"]


def test_payload_change_outside_the_projection_republishes_the_projection(tmp_path):
    """The failure that reddened master on 2026-08-03.

    ``workflow_outcomes`` moved, the overview projection did not carry it, so the
    projection looked clock-only and was restored to HEAD — leaving its
    ``generation_id`` one build behind the payload committed beside it.
    """
    original = _repo(tmp_path)
    _write(tmp_path, "assets/data/overview.json", {
        **original["assets/data/overview.json"],
        "generation_id": "new",
        "generated_at": "new",
    })
    _write(tmp_path, "assets/data/dashboard.json", {
        **original["assets/data/dashboard.json"],
        "generated_at": "new",
        "workflow_outcomes": {"failures": 1},
    })

    assert dashboard_outputs.semantic_changed_paths(tmp_path) == [
        "assets/data/overview.json",
        "assets/data/dashboard.json",
    ]
    overview = json.loads((tmp_path / "assets/data/overview.json").read_text())
    dashboard = json.loads((tmp_path / "assets/data/dashboard.json").read_text())
    assert overview["generation_id"] == dashboard["generated_at"]


def _provenance(code_commit, source_ref, *, code_digest="sha256:aa", source_digest="bb"):
    return {"provenance": {
        "code_commit": code_commit,
        "code": [{"file": "ledger.py", "digest": code_digest}] if code_digest else [],
        "ledger": {"source_ref": source_ref, "source_digest": source_digest},
    }}


def _republished(tmp_path, before, after):
    _write(tmp_path, "assets/data/dashboard.json", {
        "generated_at": "old", "decision_metrics": before})
    _git(tmp_path, "add", "--", "assets/data/dashboard.json")
    _git(tmp_path, "commit", "-qm", "previous generation")
    _write(tmp_path, "assets/data/dashboard.json", {
        "generated_at": "new", "decision_metrics": after})
    return dashboard_outputs.semantic_changed_paths(tmp_path)


def test_a_tick_that_only_moved_the_commit_pointers_publishes_nothing(tmp_path):
    """2026-10-28: 13:00 and 13:20 differed in build clocks and in the two commit
    pointers alone, after an intraday commit moved HEAD and origin/master. That
    was a Pages deploy and a gate run per tick for the same bytes."""
    _repo(tmp_path)
    changed = _republished(tmp_path, _provenance("8409d4ae2", "27bc9bfb"),
                           _provenance("15c3f7d12", "e8e3ac4ce"))

    assert changed == []
    restored = json.loads((tmp_path / "assets/data/dashboard.json").read_text())
    assert restored["decision_metrics"]["provenance"]["code_commit"] == "8409d4ae2", (
        "the restored generation must keep the pointer it was published with")


@pytest.mark.parametrize("after", [
    _provenance("15c3f7d12", "e8e3ac4ce", code_digest="sha256:cc"),
    _provenance("15c3f7d12", "e8e3ac4ce", source_digest="dd"),
], ids=["code digest moved", "ledger source digest moved"])
def test_a_pointer_that_moved_with_its_content_republishes(tmp_path, after):
    _repo(tmp_path)
    assert _republished(tmp_path, _provenance("8409d4ae2", "27bc9bfb"), after) == [
        "assets/data/overview.json", "assets/data/dashboard.json"]


def test_a_pointer_without_its_content_identity_is_the_content(tmp_path):
    _repo(tmp_path)
    before = _provenance("8409d4ae2", "27bc9bfb", code_digest=None, source_digest=None)
    after = _provenance("15c3f7d12", "e8e3ac4ce", code_digest=None, source_digest=None)
    assert _republished(tmp_path, before, after) == [
        "assets/data/overview.json", "assets/data/dashboard.json"]


def test_every_declared_locator_sits_beside_its_identity_in_a_real_build(freshly_built_dashboard):
    """The strip is conservative when the identity is missing, so a rename on the
    build side would not publish wrong bytes — it would quietly bring back a
    deploy per tick. Hold the declared paths to the payload the build writes."""
    contract = dashboard_outputs.load_contract(ROOT)
    payload = json.loads(freshly_built_dashboard.read_text())
    for path, spec in contract["outputs"].items():
        for locator, identity in spec.get("locator_fields", {}).items():
            assert path == "assets/data/dashboard.json", path
            assert dashboard_outputs._at(payload, locator), f"{locator} is not in the build"
            assert dashboard_outputs._at(payload, identity), f"{identity} is not in the build"


def test_every_declared_status_field_is_in_a_real_build(freshly_built_dashboard):
    """A renamed status block would not publish wrong bytes — the deploy decision
    would just stop recognising a status-only generation and go back to a Pages
    deploy and a gate run per finished slot."""
    contract = dashboard_outputs.load_contract(ROOT)
    built = {"assets/data/dashboard.json": freshly_built_dashboard,
             "assets/data/overview.json": freshly_built_dashboard.parent / "overview.json"}
    for path, spec in contract["outputs"].items():
        for field in spec.get("status_fields", ()):
            assert path in built, path
            assert field in json.loads(built[path].read_text()), f"{path}: {field}"


def test_reflect_backtest_change_publishes_the_existing_audit_sidecar(tmp_path):
    original = _repo(tmp_path)
    _write(tmp_path, "assets/data/decision_audit.json", {
        **original["assets/data/decision_audit.json"],
        "as_of": "new",
        "episode_backtest": {"horizons": {"t1": {"settled": 3}}},
    })

    assert dashboard_outputs.semantic_changed_paths(tmp_path) == [
        "assets/data/decision_audit.json"
    ]


def test_nothing_stages_the_outputs_into_a_commit_any_more():
    """#314 untracked the manifest-listed outputs, so every path that added them to a commit
    had to stop. `git add` on a gitignored path FAILS rather than skipping, and
    these commits carry `portfolio.json`, the decision ledger and the daily
    snapshot — so a leftover stager does not publish a stale dashboard, it stops
    the money file from being committed at all.

    DISCOVERED, not listed. The first version of this test named five files by
    hand and passed while three postflights still staged them; they were found
    only when the daily brief was hours from failing. So it walks every committer
    and asks a structural question: does this file both derive dashboard output
    paths and hand paths to `git add`?
    """
    owner = "src/clawock/publish/outputs.py"
    derives = ("dashboard_output_changes", "semantic_changed_paths",
               "output_paths")
    offenders = []
    for root in ("scripts", ".githooks"):
        for path in sorted(ROOT.joinpath(root).rglob("*")):
            if not path.is_file() or path.suffix not in ("", ".py", ".sh"):
                continue
            rel = path.relative_to(ROOT).as_posix()
            if rel == owner:
                continue
            code = "\n".join(line.split("#", 1)[0] for line in
                              path.read_text(errors="ignore").splitlines())
            if not any(name in code for name in derives):
                continue
            # `git add` as an actual invocation, in shell or argv form —
            # not the substring, which matches half the file.
            if re.search(r"""git[^\n]{0,24}['"\s]add\b""", code):
                offenders.append(rel)

    assert not offenders, (
        "these both derive dashboard output paths and run `git add`, which is "
        f"how an untracked output gets staged again: {offenders}")


def test_the_publish_path_for_the_outputs_is_the_data_branch_alone():
    """One publisher for the generation, and it is not a committer.

    Stated as a test because the three postflights used to publish these by
    committing them, and 'rebuild then let the scheduled publisher pick it up'
    is a quieter contract than it looks — nothing errors if a postflight starts
    staging them again, until `git add` refuses and takes the whole commit down.
    """
    publisher = (ROOT / "ops/publish/publish_data_branch.py").read_text()
    assert "output_paths" in publisher
    for rel in ("src/clawock/harness/brief_postflight.py",
                "src/clawock/harness/report_postflight.py",
                "src/clawock/harness/intraday_postflight.py"):
        text = (ROOT / rel).read_text()
        assert "dashboard_output_changes" not in text, (
            f"{rel} still derives dashboard output paths; its only former use "
            "was staging them")


def test_the_scheduled_publisher_uses_the_previous_generation_for_recovery():
    """The branch store owns comparison, so the tick hands it the original build."""
    publisher = (ROOT / "ops/publish/publish_dashboard.sh").read_text()

    assert "fetch_data_plane.py" in publisher
    assert "dashboard-outputs" not in publisher
    assert '--previous "$PREVIOUS_DIR' in publisher


def test_an_unreachable_data_plane_does_not_stop_the_publish():
    """`set -e` is on in the publisher, so a bare `fetch_data_plane.py` would turn
    a transient network failure into "this tick publishes nothing at all" — the
    publisher would be strictly LESS resilient than before the migration, and
    detection is not allowed to degrade into not-publishing.

    The store fetches its own parent, so a failed recovery fetch can still
    leave the tick able to publish.
    """
    lines = (ROOT / "ops/publish/publish_dashboard.sh").read_text().splitlines()
    invocation = next(i for i, line in enumerate(lines)
                      if "fetch_data_plane.py" in line
                      and not line.lstrip().startswith("#"))

    guarded = lines[invocation].lstrip().startswith(("if ! ", "if "))
    tolerated = lines[invocation].rstrip().endswith(("|| true", "|| :"))
    assert guarded or tolerated, (
        f"publish_dashboard.sh:{invocation + 1} lets a failed data-plane fetch "
        "abort the whole publish under `set -e`")


@pytest.mark.parametrize("args", [[], ["--immediate"]], ids=["scheduled", "immediate"])
@pytest.mark.parametrize("stage", ["fetch_data_plane.py", "dashboard-build", "decision-map"])
def test_worker_timeout_is_recorded_and_releases_the_publish_lock(tmp_path, args, stage):
    """Run the shell orchestration against fake workers and a real short timeout."""
    path = tmp_path / "ops/publish"
    path.mkdir(parents=True)
    lock = tmp_path / "publish.lock"
    worker = tmp_path / "worker"
    worker.write_text("""#!/usr/bin/env bash
case "$1:$2" in
  -c:*DASHBOARD_LOCK_WAIT_SECONDS*) echo '1 0.2 0.2 0.2' ;;
  -c:*recently_published*) exit 1 ;;
  -c:*_record_dashboard_build*) printf '%s %s %s\n' "$3" "$4" "$7" >record ;;
esac
case " $* " in
  *"$HANG_STAGE"*) sleep 10 ;;
esac
""")
    worker.chmod(0o755)
    shell = (ROOT / "ops/publish/publish_dashboard.sh").read_text()
    shell = shell.replace('LOCK="/tmp/dashboard_publish.lock"', f'LOCK="{lock}"')
    shell = shell.replace('/root/.local/bin/clawock-workflow-outcomes', str(worker))
    shell = shell.replace('/root/.local/bin/clawock', str(worker))
    publisher = path / "publish_dashboard.sh"
    publisher.write_text(shell)
    environment = tmp_path / "bash_env"
    environment.write_text("date() { echo 10:10; }\n")
    git = tmp_path / "git"
    git.write_text("#!/usr/bin/env bash\nexit 0\n")
    git.chmod(0o755)
    (path / "publish_generation.sh").write_text("exit 0\n")
    env = {
        **os.environ, "BASH_ENV": str(environment), "CLAWOCK_PUBLISH_PYTHON": str(worker),
        "CLAWOCK_WORKSPACE": str(tmp_path), "HANG_STAGE": stage,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
    }
    proc = subprocess.run(["bash", str(publisher), *args], env=env,
                          capture_output=True, text=True, timeout=5)
    trigger = "immediate" if args else "scheduled"
    record = (tmp_path / "record").read_text().strip()
    if stage == "dashboard-build":
        assert proc.returncode == 1, proc.stderr
        assert record == f"124 none {trigger}"
    else:
        assert proc.returncode == 0, proc.stderr
        assert record == f"0 0 {trigger}"
        if stage == "fetch_data_plane.py":
            assert "could not read the published generation" in proc.stderr
        else:
            assert "decision-map refresh failed" in proc.stdout
    assert subprocess.run(["flock", "-n", str(lock), "true"], timeout=2).returncode == 0


def test_a_failed_write_set_publishes_nothing(tmp_path):
    """#262 slice 3 step 3: the manifest-listed outputs are one generation, so a failure
    part-way must leave the old generation intact rather than mix them.

    `safe_write_text` is atomic per file, which is why this is not already true:
    four successful-then-failing calls each land atomically, and the reader gets
    two new files beside two old ones.
    """
    for name in ("overview.json", "dashboard.json"):
        (tmp_path / name).write_text("OLD", encoding="utf-8")
    # A directory where a file must go: the staged write fails, and it fails
    # after the first two payloads have already been staged.
    (tmp_path / "decision_audit.json").mkdir()

    with pytest.raises(OSError):
        dashboard_outputs.write_generation({
            str(tmp_path / "overview.json"): "NEW",
            str(tmp_path / "dashboard.json"): "NEW",
            str(tmp_path / "decision_audit.json"): "NEW",
        })

    assert (tmp_path / "overview.json").read_text(encoding="utf-8") == "OLD"
    assert (tmp_path / "dashboard.json").read_text(encoding="utf-8") == "OLD"
    assert not list(tmp_path.glob(".staged-*")), "staged temporaries must be cleaned up"


def test_a_complete_write_set_swaps_every_file(tmp_path):
    written = dashboard_outputs.write_generation({
        str(tmp_path / "overview.json"): "A",
        str(tmp_path / "nested" / "shadow_portfolio.json"): "B",
    })

    assert [Path(p).name for p in written] == ["overview.json", "shadow_portfolio.json"]
    assert (tmp_path / "overview.json").read_text(encoding="utf-8") == "A"
    assert (tmp_path / "nested" / "shadow_portfolio.json").read_text(encoding="utf-8") == "B"
    assert not list(tmp_path.glob(".staged-*"))


def _generation(directory, *, clock, value):
    """One generation of the manifest-listed outputs, each stamped with its own clock field.

    overview/dashboard carry `generated_at`; the sidecars carry `as_of`.
    Using one field for all outputs would make the sidecars look semantically
    changed and quietly stop the test from exercising the clock-only path.
    """
    directory.mkdir(parents=True, exist_ok=True)
    # `generation_id` is stripped for overview.json only — dashboard.json does
    # not carry it in the clock-field set, so putting it there would read as a
    # semantic change.
    (directory / "overview.json").write_text(
        json.dumps({"generated_at": clock, "generation_id": clock, "totals": value}),
        encoding="utf-8")
    (directory / "dashboard.json").write_text(
        json.dumps({"generated_at": clock, "totals": value}), encoding="utf-8")
    for name in ("decision_audit.json", "shadow_portfolio.json", "decision_trail.json"):
        (directory / name).write_text(
            json.dumps({"as_of": clock, "totals": value}), encoding="utf-8")


def _install_contract(root):
    target = root / "config" / "dashboard-outputs.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        (ROOT / "config" / "dashboard-outputs.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )


def test_the_diff_baseline_can_be_a_directory_instead_of_this_repository(tmp_path):
    """#262: the outputs are on their way out of repository history, so "what did
    we publish last time" stops being a git question. This helper was the one
    place that assumed otherwise."""
    published = tmp_path / "published"
    # Laid out the way `FilesystemStore` and the data branch hold a
    # generation: by workspace-relative path, not flattened to basename.
    _generation(published / "assets" / "data", clock="2026-08-05T00:00:00Z", value=1)
    worktree = tmp_path / "worktree" / "assets" / "data"
    _generation(worktree, clock="2026-08-05T03:00:00Z", value=1)
    _install_contract(tmp_path / "worktree")
    # Exactly one output genuinely changed. Asserting the precise subset is what
    # makes this test mean anything: `tmp_path` is not a git repository, so the
    # default GitBaseline cannot read any previous version and conservatively
    # reports ALL FIVE as changed. A test that expected "everything" would pass
    # with the baseline argument ignored entirely.
    (worktree / "dashboard.json").write_text(
        json.dumps({"generated_at": "2026-08-05T03:00:00Z", "totals": 2}),
        encoding="utf-8")

    changed = dashboard_outputs.semantic_changed_paths(
        tmp_path / "worktree", restore_clock_only=False,
        baseline=dashboard_outputs.DirectoryBaseline(published))

    assert changed == ["assets/data/overview.json", "assets/data/dashboard.json"], (
        "only the changed payload and its generation-linked projection publish, "
        "decided with no git involved")


def test_a_clock_only_rebuild_is_restored_from_whatever_the_baseline_is(tmp_path):
    """The restore is what keeps a publisher from shipping a file whose only
    change is when it was built. A directory baseline has to give the same
    guarantee `git restore` does, or moving the data plane reintroduces the
    no-op publish this contract exists to stop."""
    published = tmp_path / "published"
    # Laid out the way `FilesystemStore` and the data branch hold a
    # generation: by workspace-relative path, not flattened to basename.
    _generation(published / "assets" / "data", clock="2026-08-05T00:00:00Z", value=1)
    root = tmp_path / "worktree"
    _generation(root / "assets" / "data", clock="2026-08-05T03:00:00Z", value=1)
    _install_contract(root)

    changed = dashboard_outputs.semantic_changed_paths(
        root, baseline=dashboard_outputs.DirectoryBaseline(published))

    assert changed == []
    restored = json.loads(
        (root / "assets" / "data" / "dashboard.json").read_text(encoding="utf-8"))
    assert restored["generated_at"] == "2026-08-05T00:00:00Z", (
        "the clock-only rebuild must be rolled back, not left dirty")


def test_generation_members_follow_the_dashboard_output_contract():
    from publish_data_branch import DATA_PLANE_FILES

    assert DATA_PLANE_FILES == dashboard_outputs.output_paths(ROOT)


def test_a_file_written_weekly_does_not_gate_the_whole_generation(tmp_path):
    """The optional member is absent, and the publish still proceeds.

    This is the difference that makes the split worth having. The branch is
    replaced wholesale, so a member that cannot be read takes the generation down
    with it — correct for files that share a tick, fatal for one a weekly workflow
    writes. `crawl_visibility.json` does not exist at all after a data-plane
    reset, and a publisher that refused then would stop refreshing the entire
    public dashboard until the following Monday.

    Run as a subprocess against a fake root so the assertion lands on the real
    code path. The publish itself fails on the throwaway repository, which is the
    point: it got far enough to try.
    """
    from publish_data_branch import DATA_PLANE_FILES, DATA_PLANE_OPTIONAL

    assert DATA_PLANE_OPTIONAL, "the split exists; keep it populated or delete it"
    assert not set(DATA_PLANE_OPTIONAL) & set(DATA_PLANE_FILES), (
        "a path in both lists is required, which is the thing being avoided")

    root = tmp_path / "workspace"
    for name in DATA_PLANE_FILES:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("{}", encoding="utf-8")
    # The output contract is workspace configuration, so a fake workspace has to
    # carry one: `output_paths` reads it before any output file is opened.
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "dashboard-outputs.json").write_bytes(
        (ROOT / "config" / "dashboard-outputs.json").read_bytes())

    done = subprocess.run(
        [sys.executable, str(ROOT / "ops/publish/publish_data_branch.py"),
         "--root", str(root), "--repo", str(root)],
        capture_output=True, text=True, cwd=ROOT, timeout=120,
        # `--root` moves what the publisher reads; the failure ledger still
        # resolves the live workspace on its own, and a test that lets it do that
        # writes into the checkout (#816).
        env={**os.environ, "CLAWOCK_WORKSPACE": str(root)},
    )
    output = done.stdout + done.stderr
    assert "cannot read" not in output, (
        "an absent optional member was treated as a missing generation:\n" + output)
    for name in DATA_PLANE_OPTIONAL:
        assert f"{name} not written yet" in output, (
            f"the publisher did not report the absent optional member {name}:\n"
            + output)


def test_live_publisher_runs_full_builder_only_at_the_desk_slots():
    shell = (ROOT / "ops/publish/publish_dashboard.sh").read_text()
    # Evaluate the production Bash case selection without invoking the workers.
    start = shell.index('case "$minute" in', shell.index("# Each window"))
    end = shell.index("esac", start)
    selection = shell[start:end + len("esac")].replace('exit "$health_failed"', 'continue')
    spec = json.loads((ROOT / "config/cron-schedules.json").read_text())["dashboard_publish"]
    cron_minutes = spec["schedule"]["expr"].split()[0].split(",")
    times = [f"{hour:02d}:{int(minute):02d}" for hour in range(24) for minute in cron_minutes]
    selected = subprocess.check_output(
        ["bash", "-c", f'for minute; do {selection}\nprintf "%s\\n" "$minute"\ndone',
         "test", *times], text=True).splitlines()
    assert selected == [
        "00:08", "00:38", "01:08", "01:38", "02:08", "02:38",
        "10:10", "10:40", "11:10", "11:40", "14:08", "14:38",
        "15:08", "15:38", "23:25", "23:55",
    ]
    assert {"0", "20", "40"} <= set(cron_minutes)
