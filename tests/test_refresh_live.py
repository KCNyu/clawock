"""`refresh_live.sh` decides what a merge costs the desk, so the decision is tested.

The rule it encodes — the host runs the checkout, a release is for other people
(docs/operations/release.md § Running the latest code on this host) — is only
worth writing down if the follow-up work it names is right. Two of the three
cases cost something: a `pyproject.toml` move needs the venv reinstalled (pip
recorded the dependency set and the entry points at install time), and a
`clawock-dsh` move needs the plugin reinstalled (pnpm installed a copy, not a
link — #709). The third, ordinary Python, costs nothing because the install is
editable, and claiming otherwise would reintroduce the reinstall-per-merge habit
this script exists to remove.

Driven through `--check` against a throwaway remote, so the test needs no venv,
no dsh and no network.
"""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "ops" / "host" / "refresh_live.sh"


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(repo),
             "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"},
    )


@pytest.fixture
def desk(tmp_path):
    """An upstream repo and a checkout of it, in the shape the desk has."""
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    _git(upstream, "init", "-q", "-b", "master")
    (upstream / "pyproject.toml").write_text('[project]\nversion = "0.1.0"\n')
    plugin = upstream / "examples" / "dsh" / "packages" / "clawock-dsh"
    plugin.mkdir(parents=True)
    (plugin / "package.json").write_text("{}\n")
    (upstream / "src").mkdir()
    (upstream / "src" / "thing.py").write_text("x = 1\n")
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-qm", "base")

    checkout = tmp_path / "checkout"
    _git(tmp_path, "clone", "-q", str(upstream), str(checkout))
    return upstream, checkout


def _check(checkout):
    return subprocess.run(
        ["bash", str(SCRIPT), "--check"], capture_output=True, text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(checkout),
             "LIVE_CHECKOUT": str(checkout)},
    )


def _advance(upstream, relative, body):
    path = upstream / relative
    path.write_text(body)
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-qm", f"touch {relative}")


@pytest.mark.parametrize("args", [["--check-q"], ["--check", "--check-q"], ["--unknown"]])
def test_unknown_arguments_are_refused_instead_of_running_a_refresh(desk, args):
    """A typo in a read-only check must not turn into a live refresh."""
    upstream, checkout = desk
    _advance(upstream, "src/thing.py", "x = 2\n")
    before = _git(checkout, "rev-parse", "HEAD").stdout
    done = subprocess.run(
        ["bash", str(SCRIPT), *args], capture_output=True, text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(checkout),
             "LIVE_CHECKOUT": str(checkout)},
    )
    assert done.returncode == 2, done.stdout + done.stderr
    assert "unknown argument:" in done.stderr
    assert "usage: ops/host/refresh_live.sh [--check]" in done.stderr
    assert "(--check: nothing written)" not in done.stdout
    assert _git(checkout, "rev-parse", "HEAD").stdout == before
    assert (checkout / "src" / "thing.py").read_text() == "x = 1\n"


def test_it_is_quiet_and_exits_zero_when_the_desk_is_current(desk):
    _upstream, checkout = desk
    done = _check(checkout)
    assert done.returncode == 0, done.stderr
    assert "is at origin/master" in done.stdout
    assert "needs" not in done.stdout


def test_ordinary_python_needs_no_reinstall_because_the_install_is_editable(desk):
    upstream, checkout = desk
    _advance(upstream, "src/thing.py", "x = 2\n")
    done = _check(checkout)
    assert done.returncode == 1, "being behind must be reportable as a failure"
    assert "editable install picks it up" in done.stdout
    assert "install_clawock_launcher.sh" not in done.stdout
    assert "install_dsh_plugin.sh" not in done.stdout


def test_a_pyproject_move_names_the_venv_reinstall(desk):
    upstream, checkout = desk
    _advance(upstream, "pyproject.toml", '[project]\nversion = "0.2.0"\n')
    done = _check(checkout)
    assert done.returncode == 1
    assert "install_clawock_launcher.sh" in done.stdout
    assert "install_dsh_plugin.sh" not in done.stdout


def test_a_plugin_move_names_the_plugin_reinstall(desk):
    upstream, checkout = desk
    _advance(upstream, "examples/dsh/packages/clawock-dsh/package.json", '{"a":1}\n')
    done = _check(checkout)
    assert done.returncode == 1
    assert "install_dsh_plugin.sh --restart" in done.stdout
    assert "install_clawock_launcher.sh" not in done.stdout


def test_a_runner_move_names_the_runner_install(desk):
    upstream, checkout = desk
    (upstream / "ops" / "host" / "agent-dispatch").mkdir(parents=True)
    _advance(upstream, "ops/host/agent-dispatch/run-agent.sh", "#!/usr/bin/env bash\n")
    done = _check(checkout)
    assert done.returncode == 1
    assert "install_agent_dispatch.sh" in done.stdout
    assert "install_dsh_plugin.sh" not in done.stdout
    assert "editable install picks it up" not in done.stdout


def test_a_python_move_does_not_touch_the_runner(desk):
    upstream, checkout = desk
    _advance(upstream, "src/thing.py", "x = 3\n")
    assert "install_agent_dispatch.sh" not in _check(checkout).stdout


def _with_runner(upstream, checkout):
    """Give the desk the real runner source and installer, as master has them."""
    import shutil
    for rel in ("ops/host/install_agent_dispatch.sh", "ops/host/agent-dispatch"):
        src, dest = ROOT / rel, upstream / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree if src.is_dir() else shutil.copy2)(src, dest)
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-qm", "runner")
    _git(checkout, "pull", "-q", "origin", "master")


def test_a_runner_the_checkout_already_has_is_still_installed(desk, tmp_path):
    """Cron's pushes fast-forward the desk too, so "at origin/master" is no proof the
    installed runner matches: it is compared by content, whatever the fetch brought."""
    upstream, checkout = desk
    _with_runner(upstream, checkout)
    installed = tmp_path / "agent-dispatch"
    installed.mkdir()
    (installed / "limits.env").write_text(
        "MAX_RUNNING_CLAUDE=1\nMAX_RUNNING_CODEX=1\nMAX_RUNNING_OPENCODE=1\nMAX_RUNNING_DSH=1\nMAX_RUNNING_AGY=1\nMAX_RUNNING_MCODE=1\n"
        "PATROL_MIN_AVAILABLE_KB=1\nPATROL_MAX_MEMORY_FULL_AVG60=10\nQUEUE_FAIR_WAIT_SEC=1\n")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(checkout), "LIVE_CHECKOUT": str(checkout),
           "AGENT_DISPATCH_DIR": str(installed)}
    run = lambda *a: subprocess.run(["bash", str(SCRIPT), *a], capture_output=True, text=True,
                                    env=env)
    done = run("--check")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "is at origin/master" in done.stdout and "needs installing" in done.stdout
    assert not (installed / "run-agent.sh").exists(), "--check must not install"

    done = run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert (installed / "run-agent.sh").read_bytes() == \
        (ROOT / "ops/host/agent-dispatch/run-agent.sh").read_bytes()
    done = run("--check")
    assert done.returncode == 0 and "needs installing" not in done.stdout


def test_check_writes_nothing(desk):
    """The half that makes `--check` usable from a cron or a review."""
    upstream, checkout = desk
    _advance(upstream, "src/thing.py", "x = 3\n")
    before = _git(checkout, "rev-parse", "HEAD").stdout
    _check(checkout)
    assert _git(checkout, "rev-parse", "HEAD").stdout == before
    assert (checkout / "src" / "thing.py").read_text() == "x = 1\n"


def _refresh(checkout):
    return subprocess.run(
        ["bash", str(SCRIPT)], capture_output=True, text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(checkout),
             "LIVE_CHECKOUT": str(checkout),
             "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"},
    )


def test_a_conflicting_pull_leaves_the_checkout_really_untouched(desk):
    """The failure message says "checkout left untouched". A conflicting replay
    of a local cron commit used to leave the rebase in progress instead — HEAD
    detached mid-replay, markers in the file — under every cron that reads it."""
    upstream, checkout = desk
    (upstream / "src" / "thing.py").write_text("x = 2\n")
    _git(upstream, "commit", "-qam", "upstream edit")
    (checkout / "src" / "thing.py").write_text("x = 3\n")
    _git(checkout, "commit", "-qam", "local cron commit")
    local_head = _git(checkout, "rev-parse", "HEAD").stdout

    result = _refresh(checkout)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "left untouched" in result.stderr
    assert not (checkout / ".git" / "rebase-merge").exists()
    assert not (checkout / ".git" / "rebase-apply").exists()
    assert _git(checkout, "rev-parse", "HEAD").stdout == local_head
    assert (checkout / "src" / "thing.py").read_text() == "x = 3\n"


def test_an_autostash_conflict_is_reported_not_called_a_fast_forward(desk):
    upstream, checkout = desk
    (upstream / "src" / "thing.py").write_text("x = 2\n")
    _git(upstream, "commit", "-qam", "upstream edit")
    (checkout / "src" / "thing.py").write_text("x = 9\n")   # uncommitted cron write

    result = _refresh(checkout)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "re-applying local edits conflicted in: src/thing.py" in result.stderr


def _with_queue_ops(upstream, checkout):
    import shutil
    for rel in ("ops/host/install_task_queue_ops.sh", "ops/host/task_queue_ops.py",
                "ops/host/model_prices.json",
                "ops/host/agent-dispatch/dispatch_json.py"):
        dest = upstream / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dest)
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-qm", "queue ops")
    _git(checkout, "pull", "-q", "origin", "master")


def test_a_queue_ops_move_is_named_and_never_called_python_only(desk, tmp_path):
    """#2067: task_queue_ops.py is called from its installed copy, which the
    editable install never touches; a merge moving it read "python only"."""
    upstream, checkout = desk
    _with_queue_ops(upstream, checkout)
    installed = tmp_path / "agent-dispatch"
    installed.mkdir()
    for f in ("task_queue_ops.py", "model_prices.json"):
        (installed / f).write_bytes((checkout / "ops" / "host" / f).read_bytes())
    _advance(upstream, "ops/host/model_prices.json", "{}\n")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(checkout), "LIVE_CHECKOUT": str(checkout),
           "AGENT_DISPATCH_DIR": str(installed)}
    done = subprocess.run(["bash", str(SCRIPT), "--check"], capture_output=True, text=True, env=env)
    assert done.returncode == 1
    assert "install_task_queue_ops.sh" in done.stdout
    assert "editable install picks it up" not in done.stdout


def test_a_stale_install_the_range_did_not_bring_is_named_too(desk, tmp_path):
    """The #2055 shape: an install that differs while the range is plain Python
    must not be followed by "python only"."""
    upstream, checkout = desk
    _with_queue_ops(upstream, checkout)
    installed = tmp_path / "agent-dispatch"
    installed.mkdir()
    _advance(upstream, "src/thing.py", "x = 9\n")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(checkout), "LIVE_CHECKOUT": str(checkout),
           "AGENT_DISPATCH_DIR": str(installed)}
    done = subprocess.run(["bash", str(SCRIPT), "--check"], capture_output=True, text=True, env=env)
    assert "install_task_queue_ops.sh" in done.stdout
    assert "editable install picks it up" not in done.stdout


def test_patrol_assets_are_installed_by_content_like_the_runner(desk, tmp_path):
    """The patrol reads its prompts and gate from /root/tools/clawock-patrol, a copy: a
    merged prompt change that is never installed means every later round runs the old one."""
    import shutil
    upstream, checkout = desk
    for rel in ("ops/host/install_patrol_assets.sh", "ops/host/clawock-patrol"):
        src, dest = ROOT / rel, upstream / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree if src.is_dir() else shutil.copy2)(src, dest)
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-qm", "patrol assets")
    installed = tmp_path / "clawock-patrol"
    installed.mkdir()
    (installed / "steer.md").write_text("- keep\n")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(checkout), "LIVE_CHECKOUT": str(checkout),
           "AGENT_DISPATCH_DIR": str(tmp_path / "no-runner"), "PATROL_TOOL_DIR": str(installed)}
    run = lambda *a: subprocess.run(["bash", str(SCRIPT), *a], capture_output=True, text=True,
                                    env=env)
    done = run("--check")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "install_patrol_assets.sh" in done.stdout
    assert "editable install picks it up" not in done.stdout
    assert not (installed / "round-prompt.md").exists(), "--check must not install"

    done = run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert (installed / "round-prompt.md").read_bytes() == \
        (ROOT / "ops/host/clawock-patrol/round-prompt.md").read_bytes()
    assert (installed / "steer.md").read_text() == "- keep\n"

    # At origin/master with a hand-edited prompt: compared by content, reinstalled.
    (installed / "round-prompt.md").write_text("hand edit\n")
    done = run("--check")
    assert done.returncode == 1 and "is at origin/master" in done.stdout, done.stdout
    assert run().returncode == 0
    assert run("--check").returncode == 0


@pytest.mark.parametrize('advance', [False, True])
def test_queue_ops_drift_is_installed_and_verified_without_restart(desk, tmp_path, advance):
    upstream, checkout = desk
    _with_queue_ops(upstream, checkout)
    installed = tmp_path / 'agent-dispatch'
    installed.mkdir()
    (installed / 'task_queue_ops.py').write_text('# previous version\n')
    if advance:
        _advance(upstream, 'ops/host/model_prices.json', '{}\n')
    env = {'PATH': '/usr/bin:/bin', 'HOME': str(checkout), 'LIVE_CHECKOUT': str(checkout),
           'AGENT_DISPATCH_DIR': str(installed)}

    def run(*args):
        return subprocess.run(['bash', str(SCRIPT), *args], capture_output=True, text=True, env=env)

    before = run('--check')
    assert before.returncode == 1
    assert (installed / 'task_queue_ops.py').read_text() == '# previous version\n'
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    for name in ('task_queue_ops.py', 'model_prices.json'):
        assert (installed / name).read_bytes() == (checkout / 'ops/host' / name).read_bytes()
    assert (installed / 'task_queue_ops.py.before-update').read_text() == '# previous version\n'
    assert run('--check').returncode == 0
    assert run().returncode == 0
    assert (installed / 'task_queue_ops.py.before-update').read_text() == '# previous version\n'


def test_queue_ops_install_failure_fails_refresh(desk, tmp_path):
    upstream, checkout = desk
    _with_queue_ops(upstream, checkout)
    _advance(upstream, 'ops/host/model_prices.json', 'invalid json\n')
    installed = tmp_path / 'agent-dispatch'
    installed.mkdir()
    result = subprocess.run(['bash', str(SCRIPT)], capture_output=True, text=True,
                            env={'PATH': '/usr/bin:/bin', 'HOME': str(checkout),
                                 'LIVE_CHECKOUT': str(checkout), 'AGENT_DISPATCH_DIR': str(installed)})
    assert result.returncode != 0
    assert not (installed / 'task_queue_ops.py').exists()


def _with_reap(upstream, checkout):
    """Give the desk the real reap installer and units, as master has them."""
    import shutil
    for rel in ("ops/host/install_agent_dispatch_reap.sh",
                "ops/host/agent-dispatch-reap.service",
                "ops/host/agent-dispatch-reap.timer"):
        dest = upstream / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dest)
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-qm", "reap units")
    _git(checkout, "pull", "-q", "origin", "master")


def test_a_stale_reap_unit_is_reported_and_never_installed_by_refresh(desk, tmp_path):
    """#3506: refresh_live enumerated six installed-copy components but not the
    dead-runner reap units, so a merged unit change or a stopped timer left the
    host silently stale. Enablement stays manual; the check does not restart it."""
    upstream, checkout = desk
    _with_reap(upstream, checkout)
    units = tmp_path / "units"
    units.mkdir()
    (units / "agent-dispatch-reap.service").write_bytes(
        (checkout / "ops/host/agent-dispatch-reap.service").read_bytes())
    (units / "agent-dispatch-reap.timer").write_text("[Timer]\n")
    systemctl = tmp_path / "systemctl"
    systemctl.write_text("#!/bin/sh\nexit 0\n")
    systemctl.chmod(0o755)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(checkout),
           "LIVE_CHECKOUT": str(checkout),
           "AGENT_DISPATCH_UNIT_DIR": str(units),
           "AGENT_DISPATCH_SYSTEMCTL": str(systemctl)}

    done = subprocess.run(["bash", str(SCRIPT), "--check"],
                          capture_output=True, text=True, env=env)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "reap" in done.stdout and "need installing" in done.stdout

    done = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "reap" in done.stdout and "need installing" in done.stdout
    assert (units / "agent-dispatch-reap.timer").read_text() == "[Timer]\n", (
        "refresh_live must report the drift but leave enabling the timer to a person"
    )


def test_a_reap_unit_move_in_the_merge_range_is_named(desk, tmp_path):
    """The content check runs against the *old* checkout before the pull, so a
    merged unit change must also be detected from the changed-file list."""
    upstream, checkout = desk
    _with_reap(upstream, checkout)
    _advance(upstream, "ops/host/agent-dispatch-reap.timer",
             (ROOT / "ops/host/agent-dispatch-reap.timer").read_text() + "\n# changed\n")
    units = tmp_path / "units"
    units.mkdir()
    for name in ("agent-dispatch-reap.service", "agent-dispatch-reap.timer"):
        (units / name).write_bytes((checkout / "ops/host" / name).read_bytes())
    systemctl = tmp_path / "systemctl"
    systemctl.write_text("#!/bin/sh\nexit 0\n")
    systemctl.chmod(0o755)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(checkout),
           "LIVE_CHECKOUT": str(checkout),
           "AGENT_DISPATCH_UNIT_DIR": str(units),
           "AGENT_DISPATCH_SYSTEMCTL": str(systemctl)}

    done = subprocess.run(["bash", str(SCRIPT), "--check"],
                          capture_output=True, text=True, env=env)
    assert done.returncode == 1
    assert "reap" in done.stdout, done.stdout
