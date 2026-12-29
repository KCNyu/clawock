"""The versioned queue entry (ops/host/task_queue_ops.py), exercised on fixture task directories.

The runner asks it who takes an agent lock next, and the dsh task chip runs every write through
it, so its order rule and its write contract (ids, idempotency, audit, exit codes) are pinned here.
No systemd: a fake systemctl reports unit states from a file and records what it was asked.
"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest


ROOT = Path(__file__).resolve().parents[1]
OPS = ROOT / "ops/host/task_queue_ops.py"
INSTALL = ROOT / "ops/host/install_task_queue_ops.sh"


def _load_ops():
    spec = importlib.util.spec_from_file_location("task_queue_ops_under_test", OPS)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def dead_pid():
    p = subprocess.Popen(["true"])
    p.wait()
    return p.pid


@pytest.fixture
def q(tmp_path):
    tasks, locks, tools = tmp_path / "tasks", tmp_path / "locks", tmp_path / "tools"
    for d in (tasks, locks, tools):
        d.mkdir()
    (tools / "limits.env").write_text("MAX_RUNNING_CLAUDE=1\nQUEUE_FAIR_WAIT_SEC=14400\n")
    (tools / "run-agent.sh").write_text("#!/bin/bash\nRUNNER_API=2\n")
    units = tmp_path / "units"
    units.write_text("")
    calls = tmp_path / "systemctl.calls"
    systemctl = tmp_path / "systemctl"
    # is-active <unit>: 'active' when listed in units. stop: record, and act like the runner's
    # on_signal (STATE=cancelled) unless STOP_FAILS is set.
    systemctl.write_text(f"""#!/bin/bash
echo "$*" >>"{calls}"
case "$1" in
  is-active) grep -qx "$2" "{units}" && echo active || echo inactive ;;
  list-units) sed 's/$/ loaded active running agent-dispatch/' "{units}" ;;
  stop)
    [ -n "${{STOP_FAILS:-}}" ] && {{ echo "Failed to stop: access denied" >&2; exit 1; }}
    id=${{3#agent-dispatch-}}; id=${{id%.service}}
    sed -i 's/^STATE=.*/STATE=cancelled/' "{tasks}/$id/result.env"
    grep -vx "$3" "{units}" >"{units}.new"; mv "{units}.new" "{units}" ;;
esac
""")
    systemctl.chmod(0o755)
    # dispatch.sh owns append/continue; the fake records what it was asked and what it read.
    (tools / "dispatch.sh").write_text(f"""#!/bin/bash
printf '%s\\n' "$*" >>"{tmp_path}/dispatch.calls"; cat >>"{tmp_path}/dispatch.stdin"
[ -n "${{DISPATCH_FAILS:-}}" ] && {{ echo "refused: nope" >&2; exit 2; }}
[ "$1" = append ] && echo "task $2 has ended; continuing session as a new task" && echo "dispatched $2-retry-20260926-000000"
exit 0
""")
    (tools / "dispatch.sh").chmod(0o755)
    (tools / "opencode-fallback-models").write_text("# pool\nopencode/free-a\nopencode/free-b  # comment\n")
    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    (codex_home / "models_cache.json").write_text(json.dumps({"models": [
        {"slug": "gpt-6.1-sol", "visibility": "list", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}]},
        {"slug": "gpt-hidden", "visibility": "hide", "supported_reasoning_levels": [{"effort": "low"}]}]}))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "claude").write_text("""#!/bin/sh
cat <<'EOF'
  --effort <level>                      Effort level for the current session
                                        (low, medium, high, xhigh, max)
  --model <model>                       Model for the current session. Provide
                                        an alias for the latest model (e.g.
                                        'fable', 'opus', or 'sonnet') or a
                                        model's full name (e.g.
                                        'claude-fable-5').
  -n, --name <name>                     Set a display name
EOF
""")
    (bindir / "claude").chmod(0o755)
    (bindir / "agy").write_text("""#!/bin/sh
if [ "$1" = models ]; then
cat <<'EOF'
gemini-4-neon-high             Gemini 4 Neon (High)
gemini-4-neon-xhigh            Gemini 4 Neon (XHigh)
gemini-4-neon-medium           Gemini 4 Neon (Medium)
gemini-4-neon-low              Gemini 4 Neon (Low)
gemini-4-carbon-medium         Gemini 4 Carbon (Medium)
gemini-4-carbon-high           Gemini 4 Carbon (High)
gemini-4-carbon-low            Gemini 4 Carbon (Low)
gemini-4-hydrogen-high         Gemini 4 Hydrogen (High)
gemini-4-hydrogen-xhigh        Gemini 4 Hydrogen (XHigh)
gemini-4-hydrogen-medium       Gemini 4 Hydrogen (Medium)
gemini-4-hydrogen-low          Gemini 4 Hydrogen (Low)
gemini-pro-orchestrator-neon   Orchestrator (Neon)
gemini-pro-orchestrator        Orchestrator (Carbon)
gemini-pro-orchestrator-argon  Orchestrator (Argon)
claude-opus-5-5-low            Claude Opus 5.5 (Low)
EOF
exit 0
fi
exit 1
""")
    (bindir / "agy").chmod(0o755)
    env = dict(os.environ, AGENT_DISPATCH_TASKS_DIR=str(tasks), AGENT_DISPATCH_LOCKDIR=str(locks),
               AGENT_DISPATCH_DIR=str(tools), AGENT_DISPATCH_SYSTEMCTL=str(systemctl), CODEX_HOME=str(codex_home),
               AGENT_DISPATCH_AGY_MODELS_CACHE=str(tmp_path / "agy-models-cache.json"),
               PATH=f"{bindir}:{os.environ['PATH']}")
    env.pop("AGENT_DISPATCH_FAIR_WAIT_SEC", None)

    class Q:
        def __init__(self):
            self.tasks, self.locks, self.tools, self.env = tasks, locks, tools, env
            self.calls = calls
            self.root = tmp_path

        def task(self, tid, agent="claude", result="STATE=running\n", active=True, session=""):
            d = tasks / tid
            d.mkdir()
            (d / "meta.env").write_text(f"ID={tid}\nAGENT={agent}\nCWD=/root\nMODEL=m\nEFFORT=high\n")
            (d / "result.env").write_text(result + (f"SESSION={session}\n" if session else ""))
            if active:
                with units.open("a") as f:
                    f.write(f"agent-dispatch-{tid}.service\n")
            return d

        def queue(self, tid, agent="claude", queued_at=None, pid=None, priority=None):
            qd = locks / ".queue" / agent
            qd.mkdir(parents=True, exist_ok=True)
            (qd / tid).write_text(f"PID={pid or os.getpid()}\nQUEUED_AT={queued_at or int(time.time())}\n")
            if priority is not None:
                (tasks / tid).mkdir(exist_ok=True)
                (tasks / tid / "override.env").write_text(f"PRIORITY={priority}\n")

        def waiter(self, tid, agent="claude", queued_at=None, priority=None, extra=""):
            """A live task of the current runner, registered as waiting for its agent lock."""
            self.task(tid, agent=agent, result=f"STATE=running\nWAITING=lock\nATTEMPTS=0\nRUNNER_API=2\n{extra}")
            self.queue(tid, agent=agent, queued_at=queued_at, priority=priority)
            return tasks / tid

        def run(self, *args, extra_env=None, stdin=None):
            r = subprocess.run([sys.executable, str(OPS), "--json", *args], env=dict(env, **(extra_env or {})),
                               capture_output=True, text=True, timeout=30, input=stdin)
            return r.returncode, json.loads(r.stdout)

        def order(self, agent="claude"):
            code, out = self.run("list")
            assert code == 0
            return [r["id"] for r in out["agents"][agent]["queue"]]

    return Q()


def test_version_is_the_hash_of_the_installed_file(q):
    code, out = q.run("version")
    assert code == 0 and out["api"] >= 1
    import hashlib
    assert out["ops_version"] == hashlib.sha256(OPS.read_bytes()).hexdigest()[:12]


def test_waiters_go_in_queued_at_order_and_a_dead_runner_is_not_a_waiter(q):
    now = int(time.time())
    q.queue("b-task", queued_at=now - 100)
    q.queue("a-task", queued_at=now - 50)
    q.queue("gone-task", queued_at=now - 999, pid=dead_pid())
    assert q.order() == ["b-task", "a-task"]
    assert q.run("head", "claude")[1]["head"] == "b-task"


def test_orders_never_mix_across_agents(q):
    now = int(time.time())
    q.queue("claude-late", agent="claude", queued_at=now - 10)
    q.queue("codex-early", agent="codex", queued_at=now - 500)
    assert q.run("head", "claude")[1]["head"] == "claude-late"
    assert q.run("head", "codex")[1]["head"] == "codex-early"
    assert q.run("head", "opencode")[1]["head"] == ""


def test_higher_priority_goes_first_among_manual_tasks(q):
    now = int(time.time())
    q.queue("first-in", queued_at=now - 300)
    q.queue("bumped", queued_at=now - 10, priority=1)
    assert q.order() == ["bumped", "first-in"]


def test_patrol_goes_last_whatever_its_priority_file_says(q):
    now = int(time.time())
    q.queue("patrol-docs-20260926-000000", agent="opencode", queued_at=now - 9000, priority=99)
    q.queue("manual-late", agent="opencode", queued_at=now - 5, priority=-5)
    assert q.order("opencode") == ["manual-late", "patrol-docs-20260926-000000"]
    assert q.run("head", "opencode")[1]["head"] == "manual-late"


def test_a_task_waiting_past_the_fair_wait_can_no_longer_be_overtaken(q):
    now = int(time.time())
    q.queue("starving", queued_at=now - 5 * 3600, priority=-3)
    q.queue("bumped", queued_at=now - 60, priority=9)
    code, out = q.run("list")
    rows = out["agents"]["claude"]["queue"]
    assert [r["id"] for r in rows] == ["starving", "bumped"]
    assert rows[0]["protected"] is True and rows[1]["protected"] is False
    # The window comes from limits.env: with a longer one the bump wins again.
    (q.tools / "limits.env").write_text("QUEUE_FAIR_WAIT_SEC=86400\n")
    assert q.order() == ["bumped", "starving"]


def test_list_reports_the_holder_the_quota_hint_and_host_file_hashes(q):
    now = int(time.time())
    (q.locks / ".queue").mkdir(parents=True)
    (q.locks / ".queue" / "claude.holder").write_text(f"ID=holder-task\nPID={os.getpid()}\nSINCE={now}\n")
    (q.locks / ".queue" / "claude.quota").write_text(f"UNTIL={now + 3600}\nBY=holder-task\n")
    (q.locks / ".queue" / "codex.holder").write_text(f"ID=gone\nPID={dead_pid()}\n")
    code, out = q.run("list")
    assert out["agents"]["claude"]["holder"] == {"held": True, "id": "holder-task", "since": now, "note": ""}
    assert out["agents"]["claude"]["quota"] == {"until": now + 3600, "by": "holder-task"}
    assert out["agents"]["codex"]["holder"]["held"] is False
    assert out["runner"]["api"] == 2 and out["host_files"]["run-agent.sh"]
    assert set(out["host_files"]) == {"run-agent.sh", "dispatch.sh", "limits.env", "opencode-fallback-models"}
    assert all(out["host_files"].values())


@pytest.mark.parametrize("tid, code", [("../etc", 2), ("Bad_ID", 2), ("no-such-task", 4)])
def test_cancel_rejects_what_is_not_a_known_task(q, tid, code):
    got, out = q.run("cancel", tid)
    assert got == code and out["ok"] is False and out["code"] == code
    assert not q.calls.exists()


def test_cancel_of_an_ended_task_is_an_explicit_error(q):
    q.task("done-task", result="STATE=ok\n", active=False)
    code, out = q.run("cancel", "done-task")
    assert code == 3 and "already ended (state=ok)" in out["error"]


def test_cancel_of_a_queued_task_is_cheap_audited_and_idempotent(q):
    d = q.task("queued-task", result="STATE=queued\nWAITING=lock\nATTEMPTS=0\n")
    code, out = q.run("--source", "ui", "cancel", "queued-task")
    assert code == 0 and out["state"] == "cancelled" and out["was"] == "queued"
    assert out["progress_lost"] is False and out["pending"] is False
    assert "stop --no-block agent-dispatch-queued-task.service" in q.calls.read_text()
    line = (d / "audit.log").read_text()
    assert "source=ui\taction=cancel\twas=queued state=cancelled" in line
    # Again: the unit is gone and the task says cancelled, so this is a no-op, not an error.
    code, out = q.run("cancel", "queued-task")
    assert code == 0 and out["already"] is True
    assert q.calls.read_text().count("stop ") == 1


def test_ack_writes_only_the_local_marker_and_is_idempotent(q):
    d = q.task("needs-task", result="STATE=ok\nOUTCOME=DONE\nNEEDS=请审核 P1\n", active=False)
    before = (d / "result.env").read_text()
    code, out = q.run("--source", "ui", "ack", "needs-task", "--by", "kcn")
    assert code == 0 and out["ok"] is True and out["already"] is False
    ack = json.loads((d / "needs-ack.json").read_text())
    assert ack["by"] == "kcn" and ack["source"] == "ui" and ack["at"]
    assert (d / "result.env").read_text() == before, "ack never edits the task result"
    assert "action=ack" in (d / "audit.log").read_text()
    code, out = q.run("ack", "needs-task")
    assert code == 0 and out["already"] is True
    assert (d / "needs-ack.json").read_text().count("kcn") == 1


def test_ack_refuses_a_live_task_or_one_without_needs(q):
    q.task("live-task", result="STATE=running\nNEEDS=x\n")
    code, out = q.run("ack", "live-task")
    assert code == 3 and "has not ended" in out["error"]
    q.task("no-needs", result="STATE=ok\nOUTCOME=DONE\n", active=False)
    code, out = q.run("ack", "no-needs")
    assert code == 3 and "no NEEDS" in out["error"]


def test_cancel_of_a_running_task_reports_the_session_to_resume(q):
    q.task("busy-task", result="STATE=running\nATTEMPTS=1\nSLOT=claude-1\n", session="abc-123")
    code, out = q.run("cancel", "busy-task")
    assert code == 0 and out["was"] == "running" and out["progress_lost"] is True
    assert out["session"] == "abc-123" and out["resume"] == "cd /root && claude --resume abc-123"


def test_a_second_cancel_while_the_first_is_settling_does_not_stop_twice(q):
    d = q.task("slow-task", result="STATE=running\nATTEMPTS=1\n")
    (d / "cancel-requested").write_text("earlier\n")
    code, out = q.run("cancel", "slow-task")
    assert code == 0 and out["pending"] is True
    assert not q.calls.exists() or "stop" not in q.calls.read_text()
    # The runner has written its terminal state but the unit is still winding down.
    (d / "result.env").write_text("STATE=cancelled\nATTEMPTS=1\n")
    code, out = q.run("cancel", "slow-task")
    assert code == 0 and out["pending"] is False and out["message"] == "already cancelled"


def test_systemctl_refusal_is_a_visible_failure(q):
    d = q.task("stuck-task", result="STATE=running\nATTEMPTS=1\n")
    code, out = q.run("cancel", "stuck-task", extra_env={"STOP_FAILS": "1"})
    assert code == 5 and "access denied" in out["error"]
    assert (d / "cancel-requested").exists()
    assert "action=cancel\tfailed: rc=1" in (d / "audit.log").read_text()


def test_a_write_already_in_flight_on_the_same_task_answers_busy(q):
    import fcntl
    d = q.task("locked-task", result="STATE=running\nATTEMPTS=1\n")
    fd = os.open(d / ".ops.lock", os.O_CREAT | os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        code, out = q.run("cancel", "locked-task")
    finally:
        os.close(fd)
    assert code == 6 and out["ok"] is False


def test_installer_saves_installs_checks_and_rolls_back(tmp_path):
    dest = tmp_path / "agent-dispatch"
    dest.mkdir()
    (dest / "task_queue_ops.py").write_text("print('old')\n")
    env = dict(os.environ, AGENT_DISPATCH_DIR=str(dest))
    run = lambda *a: subprocess.run(["bash", str(INSTALL), *a], env=env, capture_output=True, text=True, timeout=60)
    assert run("--check").returncode == 1
    r = run()
    assert r.returncode == 0, r.stderr
    assert (dest / "task_queue_ops.py").read_bytes() == OPS.read_bytes()
    assert (dest / "task_queue_ops.py.before-update").read_text() == "print('old')\n"
    assert os.access(dest / "task_queue_ops.py", os.X_OK)
    # The price table the `usage` action reads travels with it (first install: nothing to save).
    assert (dest / "model_prices.json").read_bytes() == (ROOT / "ops/host/model_prices.json").read_bytes()
    assert not (dest / "model_prices.json.before-update").exists()
    assert run("--check").returncode == 0
    assert "already installed" in run().stdout
    assert run("--rollback").returncode == 0
    assert (dest / "task_queue_ops.py").read_text() == "print('old')\n"


# ---- priority --------------------------------------------------------------------------------

def test_top_puts_a_task_first_and_records_who_did_it(q):
    now = int(time.time())
    for i, tid in enumerate(["a-task", "b-task", "c-task"]):
        q.waiter(tid, queued_at=now - 300 + i)
    code, out = q.run("--source", "ui", "priority", "c-task", "top")
    assert code == 0 and out["queue"] == ["c-task", "a-task", "b-task"] and out["position"] == 1
    assert (q.tasks / "c-task" / "override.env").read_text() == "PRIORITY=1\n"
    assert "source=ui\taction=priority\tpriority 0->1" in (q.tasks / "c-task" / "audit.log").read_text()
    assert q.run("head", "claude")[1]["head"] == "c-task"


def test_up_and_down_move_exactly_one_place(q):
    now = int(time.time())
    for i, tid in enumerate(["a-task", "b-task", "c-task"]):
        q.waiter(tid, queued_at=now - 300 + i)
    assert q.run("priority", "c-task", "up")[1]["queue"] == ["a-task", "c-task", "b-task"]
    assert q.run("priority", "a-task", "down")[1]["queue"] == ["c-task", "a-task", "b-task"]
    # A reordered neighbour gets its own audit line naming the move.
    assert "(reorder: a-task down)" in (q.tasks / "c-task" / "audit.log").read_text()
    # At the edge it is a no-op, not an error.
    code, out = q.run("priority", "c-task", "up")
    assert code == 0 and out["changed"] is False and "already first" in out["message"]


def test_reset_and_absolute_values(q):
    now = int(time.time())
    q.waiter("a-task", queued_at=now - 300)
    q.waiter("b-task", queued_at=now - 200)
    assert q.run("priority", "b-task", "5")[1]["queue"] == ["b-task", "a-task"]
    assert q.run("priority", "b-task", "reset")[1]["queue"] == ["a-task", "b-task"]
    assert not (q.tasks / "b-task" / "override.env").read_text().strip()
    code, out = q.run("priority", "b-task", "sideways")
    assert code == 2


def test_priority_refusals_are_explicit(q):
    now = int(time.time())
    q.task("ended-task", result="STATE=ok\nRUNNER_API=2\n", active=False)
    assert q.run("priority", "ended-task", "top")[0] == 3
    q.task("old-runner-task", result="STATE=running\nWAITING=lock\n")
    code, out = q.run("priority", "old-runner-task", "top")
    assert code == 3 and "no RUNNER_API 2" in out["error"]
    q.waiter("patrol-docs-20260926-000000", agent="opencode", queued_at=now)
    code, out = q.run("priority", "patrol-docs-20260926-000000", "top")
    assert code == 3 and "patrol rounds always go last" in out["error"]
    q.task("running-task", result="STATE=running\nSLOT=claude-1\nATTEMPTS=1\nRUNNER_API=2\n")
    code, out = q.run("priority", "running-task", "top")
    assert code == 3 and "already running" in out["error"]


def test_a_protected_task_is_not_reordered(q):
    now = int(time.time())
    q.waiter("old-task", queued_at=now - 5 * 3600)
    q.waiter("new-task", queued_at=now - 10)
    code, out = q.run("priority", "new-task", "top")
    assert code == 0 and out["queue"] == ["old-task", "new-task"]
    code, out = q.run("priority", "old-task", "down")
    assert code == 0 and out["changed"] is False and "fair wait" in out["message"]


def test_priority_of_a_task_asleep_on_quota_is_kept_for_its_return(q):
    q.task("sleeping-task", result=f"STATE=running\nWAITING=quota\nATTEMPTS=1\nRUNNER_API=2\nQUEUED_AT={int(time.time()) - 60}\n")
    code, out = q.run("priority", "sleeping-task", "3")
    assert code == 0 and "PRIORITY=3" in (q.tasks / "sleeping-task" / "override.env").read_text()


# ---- model / effort ------------------------------------------------------------------------

def test_choices_come_from_each_agents_own_sources(q):
    q.task("c-task", result="STATE=running\nRUNNER_API=2\n")
    code, out = q.run("choices", "c-task")
    assert code == 0 and out["allowed"] is True and out["effort_flag"] == "--effort"
    assert {"m", "fable", "opus", "sonnet", "claude-fable-5"} <= set(out["models"])
    assert out["efforts"]["opus"] == ["low", "medium", "high", "xhigh", "max"]
    q.task("x-task", agent="codex", result="STATE=running\nRUNNER_API=2\n")
    out = q.run("choices", "x-task")[1]
    assert "gpt-6.1-sol" in out["models"] and "gpt-hidden" not in out["models"]
    assert out["efforts"]["gpt-6.1-sol"] == ["low", "medium"] and out["effort_flag"] == "model_reasoning_effort"
    q.task("o-task", agent="opencode", result="STATE=running\nRUNNER_API=2\n")
    out = q.run("choices", "o-task")[1]
    assert out["models"] == ["m", "opencode/free-a", "opencode/free-b"] and out["efforts"]["opencode/free-a"] == []


def test_dsh_choices_are_its_routes_and_reasoning_efforts(q):
    q.task("d-task", agent="dsh", result="STATE=running\nRUNNER_API=2\n")
    code, out = q.run("choices", "d-task")
    assert code == 0 and out["allowed"] is True and out["effort_flag"] == "reasoningEffort"
    assert out["models"] == ["m", "deepseek-official/deepseek-flash", "deepseek-official/deepseek-v4-pro"]
    assert out["efforts"]["deepseek-official/deepseek-v4-pro"] == ["off", "low", "high", "max"]
    code, out = q.run("model", "d-task", "deepseek-official/deepseek-v4-pro", "low")
    assert code == 0 and out["model_next"] == "deepseek-official/deepseek-v4-pro" and out["effort_next"] == "low"


def test_model_change_is_validated_written_and_audited(q):
    d = q.task("c-task", result="STATE=running\nSLOT=claude-1\nRUNNER_API=2\n")
    code, out = q.run("--source", "ui", "model", "c-task", "sonnet", "max")
    assert code == 0 and out["applies"] == "next_attempt" and out["running"] is True
    assert out["model_next"] == "sonnet" and out["effort_next"] == "max"
    assert (d / "override.env").read_text() == "MODEL=sonnet\nEFFORT=max\n"
    assert "source=ui\taction=model\tmodel -->sonnet effort -->max" in (d / "audit.log").read_text()
    assert q.run("model", "c-task", "gpt-6.1-sol")[0] == 2
    assert q.run("model", "c-task", "keep", "ultra")[0] == 2
    code, out = q.run("model", "c-task", "default", "default")
    assert code == 0 and out["model_next"] == "m" and not (d / "override.env").read_text().strip()


def test_codex_model_changes_only_before_there_is_a_session(q):
    q.task("x-new", agent="codex", result="STATE=running\nWAITING=lock\nRUNNER_API=2\n")
    assert q.run("model", "x-new", "gpt-6.1-sol", "low")[0] == 0
    assert q.run("model", "x-new", "keep", "high")[0] == 2   # not an effort gpt-6.1-sol accepts
    q.task("x-resumed", agent="codex", result="STATE=running\nRUNNER_API=2\n", session="thread-1")
    code, out = q.run("model", "x-resumed", "gpt-6.1-sol")
    assert code == 3 and "unverified" in out["error"]
    assert q.run("choices", "x-resumed")[1]["allowed"] is False


def test_opencode_takes_pool_models_and_no_effort(q):
    q.task("o-task", agent="opencode", result="STATE=running\nRUNNER_API=2\n", session="ses_1")
    assert q.run("model", "o-task", "opencode/free-b")[0] == 0
    code, out = q.run("model", "o-task", "keep", "high")
    assert code == 2 and "takes no effort" in out["error"]


def test_model_change_refused_for_ended_or_old_runner_tasks(q):
    q.task("ended", result="STATE=failed\nRUNNER_API=2\n", active=False)
    assert q.run("model", "ended", "sonnet")[0] == 3
    q.task("old", result="STATE=running\n")
    assert q.run("model", "old", "sonnet")[0] == 3


# ---- retry / append / log ------------------------------------------------------------------

def test_retry_continues_an_ended_session_through_dispatch(q):
    d = q.task("failed-task", result="STATE=failed\n", active=False, session="s-1")
    code, out = q.run("--source", "ui", "retry", "failed-task")
    assert code == 0 and out["new_id"] == "failed-task-retry-20260926-000000"
    assert (q.root / "dispatch.calls").read_text() == "append failed-task\n"
    assert "重试" in (q.root / "dispatch.stdin").read_text()
    assert "action=retry\trc=0 new=failed-task-retry" in (d / "audit.log").read_text()


def test_retry_refusals(q):
    q.task("live", result="STATE=running\n", session="s")
    assert q.run("retry", "live")[0] == 3
    q.task("no-session", result="STATE=failed\n", active=False)
    assert q.run("retry", "no-session")[0] == 3
    q.task("done", result="STATE=ok\nOUTCOME=DONE\n", active=False, session="s")
    assert q.run("retry", "done")[0] == 3
    q.task("broken", result="STATE=failed\n", active=False, session="s")
    code, out = q.run("retry", "broken", extra_env={"DISPATCH_FAILS": "1"})
    assert code == 5 and "refused: nope" in out["error"]


def test_append_goes_to_a_live_task_only(q):
    q.task("live", result="STATE=running\n")
    code, out = q.run("append", "live", "--queue", stdin="体面收尾\n")
    assert code == 0 and out["mode"] == "queue"
    assert (q.root / "dispatch.calls").read_text() == "append live --require-active --queue\n"
    assert q.run("append", "live", stdin="  \n")[0] == 2
    q.task("gone", result="STATE=ok\n", active=False)
    assert q.run("append", "gone", stdin="more\n")[0] == 3


def test_log_tail_is_redacted(q):
    d = q.task("t", result="STATE=running\n")
    (d / "run.log").write_text("".join(f"line {i}\n" for i in range(100)) + "token=abc123secret ghp_aaaaaaaaaaaaaaaaaaaa\n")
    code, out = q.run("log", "t", "--lines", "3")
    assert out["lines"] == ["line 98", "line 99", "token=<redacted> <redacted>"]


def test_timeline_recovers_early_events_and_append_submission_without_guessing_delivery(q):
    d = q.task("history", result="STATE=ok\nUPDATED=2026-09-27\\ 05:30:00\nNOTIFIED=telegram\nNOTIFY_AT=2026-09-27\\ 05:30:00\n")
    with (d / "meta.env").open("a") as f:
        f.write("CREATED=2026-09-27\\ 01:00:00\n")
    (d / "inbox" / "delivered").mkdir(parents=True)
    (d / "inbox" / "delivered" / "20260927-020000-11-queue.md").write_text("private instruction")
    (d / "audit.log").write_text("2026-09-27 01:15:00\tsource=ui\taction=deadline\tdeadline changed\tops=hash\n")
    (d / "run.log").write_text(
        "==================== 2026-09-27 01:01:00 history start ====================\n"
        "2026-09-27 01:02:00 waiting for claude lock (budget 3600s)\n"
        "2026-09-27 01:03:00 lock held\n"
        "2026-09-27 01:04:00 got run slot claude-1\n"
        "---- 2026-09-27 01:05:00 attempt 1/3 (task) cap=3600s session=s model=m\n"
        "     | 2026-09-27 01:06:00 lock held\n"  # agent prose is never a runner event
        "---- 2026-09-27 01:10:00 quota; sleeping until 2026-09-27 03:00:00\n"
        "---- 2026-09-27 03:01:00 delivering appended instruction(s):\n"
        "---- 2026-09-27 03:02:00 no progress for 60s (tool; limit 60s): stopping the attempt as stalled token=private\n"
        + "     | working\n" * 100
        + "==================== 2026-09-27 05:00:00 history end state=ok outcome=DONE rc=0 ====================\n"
    )
    code, out = q.run("log", "history", "--lines", "3")
    assert code == 0
    events = out["timeline"]["events"]
    assert [e["kind"] for e in events] == ["created", "started", "lock_wait", "lock_acquired", "slot_acquired",
                                               "attempt", "quota", "change", "append_submitted", "append_delivered", "stall", "ended", "notification"]
    assert next(e for e in events if e["kind"] == "append_submitted")["stamp"] == "2026-09-27 02:00:00"
    assert next(e for e in events if e["kind"] == "append_delivered")["stamp"] == "2026-09-27 03:01:00"
    assert "private" not in json.dumps(out) and not out["timeline"]["log_missing"]
    assert events[-2]["stamp"] == "2026-09-27 05:00:00", "UPDATED after notification is not completion time"


def test_timeline_reports_missing_and_bounded_history(q):
    d = q.task("bounded", active=False)
    _, out = q.run("log", "bounded")
    assert out["timeline"]["log_missing"] and not out["timeline"]["events"]
    (d / "run.log").write_text(
        "2026-09-27 01:00:00 lock held\n" + "     | output\n" * 350000
        + "---- 2026-09-27 05:00:00 attempt 2/3 (retry) cap=600s\n"
    )
    _, out = q.run("log", "bounded")
    assert out["timeline"]["omitted_bytes"] > 0 and not out["timeline"]["log_missing"]
    assert [e["kind"] for e in out["timeline"]["events"]] == ["lock_acquired", "attempt"]
    (d / "run.log").write_text("2026-09-27 01:00:00 lock held\n" * 220)
    _, out = q.run("log", "bounded")
    assert len(out["timeline"]["events"]) == 200 and out["timeline"]["omitted_events"] == 20


# ---- tasks without RUNNER_API 2: named, never ordered, never hidden ---------------------------
# The run.log parsing that placed pre-2026-09-26 runners in the queue was removed on 2026-09-27
# (no such task was left); what stays is that list/head never pretend such a task is not there.

def test_a_task_without_runner_api_is_named_as_unqueued_not_dropped(q):
    q.task("old-waiter", result="STATE=queued\nWAITING=lock\n")
    q.task("other-agent", agent="codex", result="STATE=queued\n")
    q.waiter("new-a")
    code, out = q.run("list")
    g = out["agents"]["claude"]
    assert [r["id"] for r in g["queue"]] == ["new-a"]
    assert [r["id"] for r in g["unqueued"]] == ["old-waiter"] and "RUNNER_API=missing" in g["unqueued"][0]["reason"]
    assert [r["id"] for r in out["agents"]["codex"]["unqueued"]] == ["other-agent"]
    head = q.run("head", "claude")[1]
    assert head["head"] == "new-a" and head["unqueued"] == ["old-waiter"] and "old-waiter" in head["note"]
    # The bare-id text answer the runner reads is unchanged.
    text = subprocess.run([sys.executable, str(OPS), "head", "claude"], env=q.env, capture_output=True, text=True, timeout=30)
    assert text.stdout == "new-a\n"
    code, out = q.run("priority", "old-waiter", "top")
    assert code == 3 and "RUNNER_API" in out["error"]


def test_an_unnamed_holder_is_said_so_not_shown_free(q):
    import fcntl
    fd = os.open(q.locks / "claude.lock", os.O_CREAT | os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        out = q.run("list")[1]["agents"]["claude"]["holder"]
        head = q.run("head", "claude")[1]
    finally:
        os.close(fd)
    assert out["held"] is True and out["id"] is None and "no live holder file" in out["note"]
    assert head["head"] == "" and "held by an unnamed task" in head["note"]
    assert "nobody waits and the lock is free" in q.run("head", "codex")[1]["note"]


# ---- usage: tokens from the agent's own session record, priced from model_prices.json -------

def _claude_line(mid, model, stamp, usage):
    return json.dumps({"type": "assistant", "timestamp": stamp,
                       "message": {"id": mid, "model": model, "usage": usage}}) + "\n"


def test_usage_counts_each_claude_message_once_from_dispatch_on_and_prices_it(q, tmp_path):
    d = q.task("u-claude", session="sess-1", result="STATE=ok\nFINISHED_EPOCH=1790557201\n")
    (d / "meta.env").write_text("ID=u-claude\nAGENT=claude\nCREATED=2026-09-27\\ 00:00:00\n")
    proj = tmp_path / "claude" / "projects" / "-root"
    proj.mkdir(parents=True)
    u1 = {"input_tokens": 10, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 100000, "output_tokens": 500,
          "cache_creation": {"ephemeral_1h_input_tokens": 1000, "ephemeral_5m_input_tokens": 0}}
    u0 = {"input_tokens": 999999, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0}
    (proj / "sess-1.jsonl").write_text(
        _claude_line("m0", "claude-opus-5-5", "2026-09-26T10:00:00Z", u0)      # an earlier task's turn: not ours
        + _claude_line("m1", "claude-opus-5-5", "2026-09-27T01:00:00Z", u1)    # one API message ...
        + _claude_line("m1", "claude-opus-5-5", "2026-09-27T01:00:00Z", u1)    # ... repeated per content block
        + '{"type":"user","message":{"content":"x"}}\n')
    code, out = q.run("usage", "u-claude", extra_env={"CLAUDE_CONFIG_DIR": str(tmp_path / "claude")})
    assert code == 0, out
    assert out["tokens"] == {"in": 10, "cache_w": 1000, "cache_r": 100000, "out": 500, "total": 101510}
    # opus-5-5: 10*4 + 1000*4*2 (1h write) + 100000*0.20 + 500*20, per million
    assert out["cost_usd"] == f"{(40 + 8000 + 20000 + 10000) / 1e6:.2f}" and out["cost_kind"] == "estimate"
    env = subprocess.run([sys.executable, str(OPS), "usage", "u-claude"], capture_output=True, text=True,
                         env=dict(q.env, CLAUDE_CONFIG_DIR=str(tmp_path / "claude"))).stdout
    assert env.splitlines() == ["TOKENS_IN=10", "TOKENS_CACHE_W=1000", "TOKENS_CACHE_R=100000", "TOKENS_OUT=500",
                                "TOKENS_TOTAL=101510", "COST_USD=0.04"]


def test_usage_of_an_unpriced_codex_model_keeps_tokens_and_leaves_the_amount_empty(q):
    q.task("u-codex", agent="codex", session="019-abc", result="STATE=ok\nFINISHED_EPOCH=1790557201\nMODEL_USED=gpt-9-unlisted\n")
    day = Path(q.env["CODEX_HOME"]) / "sessions" / "2026" / "09" / "27"
    day.mkdir(parents=True)
    ev = lambda i, c, o: json.dumps({"timestamp": "2026-09-27T01:00:00Z", "type": "event_msg", "payload": {  # noqa: E731
        "type": "token_count", "info": {"total_token_usage": {"input_tokens": i, "cached_input_tokens": c, "output_tokens": o}}}}) + "\n"
    # cumulative totals, a repeated sample, then a resumed process starting again from zero
    (day / "rollout-2026-09-27T01-00-00-019-abc.jsonl").write_text(ev(100, 60, 10) + ev(100, 60, 10) + ev(300, 200, 30) + ev(50, 0, 5))
    code, out = q.run("usage", "u-codex")
    assert out["tokens"] == {"in": 150, "cache_w": 0, "cache_r": 200, "out": 35, "total": 385}
    assert (out["cost_usd"], out["cost_kind"], out["models"]) == ("", "unpriced", ["gpt-9-unlisted"])


def test_codex_models_are_priced_from_openais_published_api_table(q):
    """Every model codex runs here has a row (OpenAI's API pricing page, standard short-context
    rates, source and date in the file); cached input is billed at its own rate."""
    prices = json.loads((ROOT / "ops/host/model_prices.json").read_text())
    assert prices["sources"]["openai"]["url"].startswith("https://developers.openai.com/")
    assert prices["sources"]["openai"]["as_of"]
    for model in ("gpt-6.1-sol", "gpt-5.6-sol", "gpt-6-astra"):
        assert {"in", "out", "cache_read"} <= set(prices["models"][model]), model
    q.task("u-codex", agent="codex", session="019-abc", result="STATE=ok\nFINISHED_EPOCH=1790557201\nMODEL_USED=gpt-6.1-sol\n")
    day = Path(q.env["CODEX_HOME"]) / "sessions" / "2026" / "09" / "27"
    day.mkdir(parents=True)
    total = {"input_tokens": 3_000_000, "cached_input_tokens": 2_000_000, "output_tokens": 100_000}
    (day / "rollout-2026-09-27T01-00-00-019-abc.jsonl").write_text(json.dumps({
        "timestamp": "2026-09-27T01:00:00Z", "type": "event_msg",
        "payload": {"type": "token_count", "info": {"total_token_usage": total}}}) + "\n")
    code, out = q.run("usage", "u-codex")
    assert code == 0, out
    # gpt-6.1-sol: 1M fresh input x $2 + 2M cached x $0.20 + 0.1M output x $10
    assert (out["cost_usd"], out["cost_kind"]) == (f"{2.0 + 0.4 + 1.0:.2f}", "estimate")


def test_dsh_usage_comes_from_the_tasks_own_attempt_events_priced_per_attempt_model(q):
    """dsh --json prints each step's usage in its step_end event; the overlay the runner wrote for an
    attempt names the model it ran on, so a mid-task model change is priced per attempt."""
    d = q.task("u-dsh", agent="dsh", session="session-1",
               result="STATE=ok\nFINISHED_EPOCH=1790557201\nMODEL_USED=deepseek-official/deepseek-flash\n")
    overlay = "- id: agent-default-model\n  config:\n    provider: \"deepseek-official\"\n    model: \"{}\"\n"
    step = lambda **u: json.dumps({"type": "status", "phase": "step_end", "turn": 1, "step": 1, "usage": u}) + "\n"
    (d / "attempt1.yml").write_text(overlay.format("deepseek-v4-pro"))
    (d / "attempt1.jsonl").write_text(
        '{"type":"session","sessionId":"session-1"}\n'
        + step(inputTokens=600_000, outputTokens=40_000, cacheReadTokens=0, cacheWriteTokens=0)
        + '{"type":"status","phase":"step_end","turn":1,"step":2}\n'   # an incomplete step: no usage
        + step(inputTokens=400_000, outputTokens=60_000, cacheReadTokens=2_000_000, cacheWriteTokens=0)
        + '{"type":"text","text":"mentions \\"usage\\" and step_end in prose"}\n')
    (d / "attempt2.yml").write_text(overlay.format("deepseek-flash"))
    (d / "attempt2.jsonl").write_text(step(inputTokens=1_000_000, outputTokens=1_000_000, cacheReadTokens=0))
    code, out = q.run("usage", "u-dsh")
    assert code == 0, out
    assert out["tokens"] == {"in": 2_000_000, "cache_w": 0, "cache_r": 2_000_000, "out": 1_100_000, "total": 5_100_000}
    assert out["models"] == ["deepseek-official/deepseek-flash", "deepseek-official/deepseek-v4-pro"]
    # DeepSeek's peak list prices: v4-pro 1M x 1.27 + 2M cached x 0.042 + 0.1M x 3.8; flash 1M x 0.30 + 1M x 1.20
    assert (out["cost_usd"], out["cost_kind"]) == (f"{1.27 + 0.084 + 0.38 + 0.30 + 1.20:.2f}", "estimate")


def test_usage_of_the_free_opencode_pool_says_free(q, tmp_path):
    import sqlite3
    q.task("u-oc", agent="opencode", session="ses_1", result="STATE=ok\n")
    db = tmp_path / "opencode.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE message (id text, session_id text, time_created integer, time_updated integer, data text)")
    msg = {"role": "assistant", "providerID": "opencode", "modelID": "free-a", "cost": 0,
           "tokens": {"input": 7, "output": 3, "reasoning": 2, "cache": {"read": 90, "write": 0}}}
    con.execute("INSERT INTO message VALUES ('m', 'ses_1', 1, 1, ?)", (json.dumps(msg),))
    con.commit(); con.close()
    code, out = q.run("usage", "u-oc", extra_env={"AGENT_DISPATCH_OPENCODE_DB": str(db)})
    assert out["tokens"] == {"in": 7, "cache_w": 0, "cache_r": 90, "out": 5, "total": 102}
    assert (out["cost_usd"], out["cost_kind"]) == ("free", "free")


def test_usage_reads_the_v2_session_message_schema(q, tmp_path):
    import sqlite3
    q.task("u-oc-v2", agent="opencode", session="ses_v2", result="STATE=ok\n")
    db = tmp_path / "opencode-v2.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE session_message (id text, session_id text, type text, seq integer, "
                "time_created integer, time_updated integer, data text)")
    msg = {"model": {"id": "free-b", "providerID": "opencode"}, "cost": 0,
           "tokens": {"input": 11, "output": 4, "reasoning": 1, "cache": {"read": 50, "write": 2}}}
    con.execute("INSERT INTO session_message VALUES ('m', 'ses_v2', 'assistant', 1, 1, 1, ?)",
                (json.dumps(msg),))
    con.commit(); con.close()
    code, out = q.run("usage", "u-oc-v2", extra_env={"AGENT_DISPATCH_OPENCODE_DB": str(db)})
    assert out["tokens"] == {"in": 11, "cache_w": 2, "cache_r": 50, "out": 5, "total": 68}
    assert (out["cost_usd"], out["cost_kind"]) == ("free", "free")


def test_usage_without_a_session_record_is_empty_not_invented(q, tmp_path):
    q.task("u-none", result="STATE=queued\n")
    code, out = q.run("usage", "u-none")
    assert code == 0 and out["tokens"] is None and out["cost_usd"] == "" and "no session" in out["reason"]
    q.task("u-gone", session="missing", result="STATE=ok\nFINISHED_EPOCH=1790557201\n")
    out = q.run("usage", "u-gone", extra_env={"CLAUDE_CONFIG_DIR": str(tmp_path / "nothing")})[1]
    assert out["tokens"] is None and "no claude session record" in out["reason"]


# ---- brief: read-only, capped ------------------------------------------------------------------

def test_brief_returns_the_prompt_and_appends_in_time_order_capped(q):
    d = q.task("b-task", result="STATE=running\n")
    (d / "prompt.md").write_text("# Task\n" + "x" * (60 * 1024))
    (d / "inbox" / "delivered").mkdir(parents=True)
    (d / "inbox" / "delivered" / "20260927-010000-11-queue.md").write_text("first append")
    (d / "inbox" / "20260927-020000-12-now.md").write_text("second append")
    code, out = q.run("brief", "b-task")
    assert code == 0
    assert out["truncated"] is True and out["brief_bytes"] == len("# Task\n") + 60 * 1024
    assert len(out["brief"].encode()) == 48 * 1024 and out["brief"].startswith("# Task")
    assert [(a["stamp"], a["delivered"], a["text"]) for a in out["appends"]] == [
        ("2026-09-27 01:00:00", True, "first append"), ("2026-09-27 02:00:00", False, "second append")]
    assert out["path"].endswith("/b-task/prompt.md") and out["appends"][1]["path"].endswith("/inbox/20260927-020000-12-now.md")


def test_brief_text_answer_says_what_it_cut(q):
    """#1988: past the 16 KB append budget the text answer used to end mid-sentence and print
    later appends as empty headers, exit 0, with no word of a cut anywhere."""
    d = q.task("c-task", result="STATE=running\n")
    (d / "prompt.md").write_text("# Task\nshort brief")
    (d / "inbox" / "delivered").mkdir(parents=True)
    for i, ch in enumerate("xyz", 1):
        (d / "inbox" / "delivered" / f"20260927-0{i}0000-{i}-queue.md").write_text(ch * 9000)
    code, out = q.run("brief", "c-task")
    assert code == 0
    # prompt.md was not cut: the flag the chip labels with brief_bytes keeps meaning that.
    assert out["truncated"] is False and out["appends_truncated"] is True
    assert [a["truncated"] for a in out["appends"]] == [False, True, True]
    assert out["dropped_bytes"] == 27000 - 16 * 1024

    r = subprocess.run([sys.executable, str(OPS), "brief", "c-task"], env=q.env, capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0
    second, third = out["appends"][1], out["appends"][2]
    assert f"[truncated: 9000 -> {16 * 1024 - 9000} bytes; full text: {second['path']}]" in r.stdout
    assert f"[truncated: 9000 -> 0 bytes; full text: {third['path']}]" in r.stdout
    assert r.stdout.rstrip().endswith("read the files named above in full")
    assert f"--- {27000 - 16 * 1024} bytes not shown" in r.stdout

    # Nothing cut, nothing said.
    d2 = q.task("d-task", result="STATE=running\n")
    (d2 / "prompt.md").write_text("# Task\nall here")
    r = subprocess.run([sys.executable, str(OPS), "brief", "d-task"], env=q.env, capture_output=True,
                       text=True, timeout=30)
    assert r.stdout == "# Task\nall here" + "\n" and "truncated" not in r.stdout


# ---- budgets: deadline / attempts / resumes through override.env (runner api 3) ----------------

def _budget_task(q, tid="t3", api=3, extra=""):
    now = int(time.time())
    d = q.task(tid, result=f"STATE=running\nWAITING=lock\nATTEMPTS=1\nQUOTA_RESUMES_USED=1\nRUNNER_API={api}\n"
                           f"DEADLINE_EPOCH={now + 3600}\n{extra}")
    created = time.strftime("%Y-%m-%d\\ %H:%M:%S", time.localtime(now - 600))
    (d / "meta.env").write_text(f"ID={tid}\nAGENT=claude\nCREATED={created}\nDEADLINE_EPOCH={now + 3600}\n"
                                "QUOTA_RESUMES=3\nMODEL=m\n")
    return d, now


def test_deadline_moves_through_override_env_with_audit_and_bounds(q):
    d, now = _budget_task(q)
    code, out = q.run("deadline", "t3", "+2h")
    assert code == 0 and out["changed"] is True and out["applies"] == "now"
    assert f"DEADLINE_EPOCH={now + 3 * 3600}" in (d / "override.env").read_text()
    assert "action=deadline" in (d / "audit.log").read_text()
    code, out = q.run("deadline", "t3", "+100h")
    assert code == 2 and "dispatch + 72h" in out["error"]
    too_soon = time.strftime("%Y-%m-%d %H:%M", time.localtime(now + 120))
    code, out = q.run("deadline", "t3", too_soon)
    assert code == 2 and "too soon" in out["error"]
    assert q.run("deadline", "t3", "tomorrow")[0] == 2
    code, out = q.run("deadline", "t3", "reset")
    assert code == 0 and "DEADLINE_EPOCH" not in (d / "override.env").read_text()


def test_a_running_task_gets_the_budget_change_at_its_next_attempt(q):
    _budget_task(q, extra="SLOT=claude-1\n")
    code, out = q.run("attempts", "t3", "5")
    assert code == 0 and out["applies"] == "next_attempt" and "next attempt" in out["message"]


@pytest.mark.parametrize(("initial", "override"), [(3, 6), (6, 3)])
def test_attempt_override_and_reset_use_the_runner_starting_budget(q, initial, override):
    extra = "MAX_ATTEMPTS=3\n" if initial == 3 else "MAX_ATTEMPTS=6\nINITIAL_MAX_ATTEMPTS=6\n"
    d, _ = _budget_task(q, extra=extra)
    code, out = q.run("attempts", "t3", str(override))
    assert code == 0 and out["max_attempts"] == override
    assert f"MAX_ATTEMPTS={override}" in (d / "override.env").read_text()
    code, out = q.run("attempts", "t3", "reset")
    assert code == 0 and out["max_attempts"] == initial
    assert "MAX_ATTEMPTS" not in (d / "override.env").read_text()


def test_budget_changes_refuse_an_older_runner_an_ended_task_and_values_below_what_is_used(q):
    _budget_task(q, tid="t2", api=2)
    code, out = q.run("deadline", "t2", "+1h")
    assert code == 3 and "runner api 2" in out["error"]
    q.task("done", result="STATE=ok\nRUNNER_API=3\n", active=False)
    assert q.run("attempts", "done", "4")[0] == 3
    d, _ = _budget_task(q)
    assert q.run("attempts", "t3", "0")[0] == 2
    assert q.run("attempts", "t3", "11")[0] == 2
    code, out = q.run("resumes", "t3", "0")
    assert code == 3 and "already used" in out["error"]
    code, out = q.run("resumes", "t3", "5")
    assert code == 0 and "QUOTA_RESUMES=5" in (d / "override.env").read_text()
    code, out = q.run("resumes", "t3", "reset")
    assert code == 0 and "QUOTA_RESUMES" not in (d / "override.env").read_text()


def test_ended_task_appends_are_undelivered_with_a_drop_event(q):
    d = q.task("drop-task", result="STATE=quota\n")
    (d / "prompt.md").write_text("task")
    (d / "inbox").mkdir(exist_ok=True)
    (d / "inbox" / "20261002-114046-1-queue.md").write_text("follow-up")
    (d / "run.log").write_text("inbox: 1 appended message(s) not delivered\n"
                               "==== 2026-10-02 12:19:47 drop-task end state=quota outcome=- rc=1 ====\n")
    out = q.run("brief", "drop-task")[1]
    assert out["appends"][0]["dropped"] is True
    timeline = q.run("log", "drop-task")[1]["timeline"]
    dropped = [e for e in timeline["events"] if e["kind"] == "append_dropped"]
    assert len(dropped) == 1 and dropped[0]["stamp"] == "2026-10-02 12:19:47"
    r = subprocess.run([sys.executable, str(OPS), "brief", "drop-task"], env=q.env,
                       capture_output=True, text=True, timeout=30)
    assert "not delivered (task ended)" in r.stdout and "pending" not in r.stdout


def test_summary_daily_buckets_use_the_same_frozen_result_and_skip_patrol(q):
    """The stats chart's per-day buckets are the summary's own frozen numbers, not a second read.

    A live task is a task but not a token; an empty TOKENS_TOTAL is unknown, not 0; a patrol
    round and a task older than --since are absent; the per-day sums equal the agent totals.
    """
    def task(tid, agent, result, created):
        d = q.task(tid, agent=agent, result=result)
        (d / "meta.env").write_text((d / "meta.env").read_text() + f"CREATED={created}\n")
        return d

    task("a", "claude", "STATE=ok\nOUTCOME=DONE\nTOKENS_TOTAL=100\nCOST_USD=0.1\n", "2026-10-12 10:00:00")
    task("b", "claude", "STATE=failed\nOUTCOME=BLOCKED\nTOKENS_TOTAL=\nCOST_USD=free\n", "2026-10-12 11:00:00")
    task("c", "codex", "STATE=ok\nOUTCOME=DONE\nTOKENS_TOTAL=50\nCOST_USD=0.05\n", "2026-10-13 09:00:00")
    task("d", "codex", "STATE=running\nTOKENS_TOTAL=999\nCOST_USD=9\n", "2026-10-13 10:00:00")
    task("patrol-x", "claude", "STATE=ok\nOUTCOME=DONE\nTOKENS_TOTAL=999\nCOST_USD=9\n", "2026-10-12 12:00:00")
    task("old", "claude", "STATE=ok\nOUTCOME=DONE\nTOKENS_TOTAL=999\nCOST_USD=9\n", "2026-10-11 12:00:00")

    code, out = q.run("summary", "--since", "2026-10-12")
    assert code == 0
    assert out["daily"]["2026-10-12"]["claude"] == {"tasks": 2, "tokens": 100, "unknown": 1}
    assert out["daily"]["2026-10-13"]["codex"] == {"tasks": 2, "tokens": 50, "unknown": 0}
    assert set(out["daily"]) == {"2026-10-12", "2026-10-13"}, "only days with a task; patrol and old excluded"
    for agent, agg in out["agents"].items():
        days = [row.get(agent, {"tokens": 0, "unknown": 0}) for row in out["daily"].values()]
        assert sum(day["tokens"] for day in days) == agg["tokens_total"]
        assert sum(day["unknown"] for day in days) == agg["tokens_unknown"]
    assert out["agents"]["claude"]["tokens_total"] == 100
    assert out["agents"]["claude"]["tokens_unknown"] == 1
    assert out["agents"]["codex"]["live"] == 1
    # A terminal failed task needs a person; a live one is not counted in the frozen totals.
    assert out["agents"]["claude"]["needs_person"] == 1
    assert out["agents"]["codex"]["needs_person"] == 0

    code, all_time = q.run("summary")
    assert code == 0
    assert all_time["daily"] == {}, "no --since: no unbounded per-day payload"


def test_summary_counts_an_explicit_person_action_and_not_a_quiet_done(q):
    """Runner api 5 publishes ATTENTION; the summary uses it instead of guessing from STATE."""
    for tid, attention, needs in (("needs", "person", "授权港股数据"), ("quiet", "none", "none")):
        d = q.task(tid, agent="claude", result=f"STATE=ok\nOUTCOME=DONE\nATTENTION={attention}\nNEEDS={needs}\n")
        (d / "meta.env").write_text((d / "meta.env").read_text() + "CREATED=2026-11-01 10:00:00\n")
    code, out = q.run("summary")
    assert code == 0
    assert out["agents"]["claude"]["needs_person"] == 1


def test_history_search_pages_and_no_side_effects(q):
    for tid, stamp, name in [('older', '2026-10-30 10:00:00', '简报 Context'),
                             ('a', '2026-11-01 10:00:00', '简报 context'),
                             ('b', '2026-11-01 10:00:00', '简报 CONTEXT')]:
        d = q.task(tid, agent='codex', result='STATE=ok\nOUTCOME=DONE\n', active=False)
        with (d / 'meta.env').open('a') as f:
            f.write(f'CREATED={stamp}\nNAME={name}\nORIGIN_SESSION=private-origin\n')
        (d / 'prompt.md').write_text('private prompt')
    q.task('patrol-round', agent='codex', result='STATE=ok\n', active=False)
    q.task('live', agent='claude', result='STATE=running\n', active=False)
    before = {str(p): p.read_bytes() for p in q.tasks.rglob('*') if p.is_file()}
    code, out = q.run('history', '简报 context', '--agent', 'codex', '--state', 'ok', '--limit', '1')
    assert code == 0 and [r['id'] for r in out['tasks']] == ['b']
    assert out['next_before'] == 'b' and out['has_more']
    # New arrivals do not shift the next page as an offset would.
    d = q.task('new', agent='codex', result='STATE=ok\n', active=False)
    with (d / 'meta.env').open('a') as f:
        f.write('CREATED=2026-11-02 10:00:00\nNAME=简报 context\n')
    code, out = q.run('history', '简报 context', '--before', 'b', '--since', '2026-11-01')
    assert code == 0 and [r['id'] for r in out['tasks']] == ['a']
    assert out['next_before'] is None
    assert 'private' not in json.dumps(out)
    assert not q.calls.exists()
    assert all(Path(p).read_bytes() == contents for p, contents in before.items())
    assert 'patrol-round' not in [r['id'] for r in q.run('history')[1]['tasks']]
    assert 'patrol-round' in [r['id'] for r in q.run('history', '--all')[1]['tasks']]
    assert [r['id'] for r in q.run('history', 'done')[1]['tasks']] == ['b', 'a', 'older']


def test_history_legacy_bounds_and_errors(q):
    d = q.task('legacy', result='', active=False)
    with (d / 'meta.env').open('a') as f:
        f.write('NAME=token=hidden ' + 'x' * 1000 + '\n')
    code, out = q.run('history')
    assert code == 0
    row = out['tasks'][0]
    assert row['state'] == 'pending' and row['attention'] == 'unknown'
    assert len(row['name']) <= 240 and 'hidden' not in row['name']
    for flags in [('--limit', '0'), ('--limit', '51'), ('--since', '2026-02-30'),
                  ('--since', '20261101'), ('--before', '../escape'), ('--before', 'absent')]:
        code, out = q.run('history', *flags)
        assert code in (2, 4) and not out['ok']


def test_history_dispatch_wrapper_and_text(q):
    q.task('past-work', result='STATE=ok\nOUTCOME=DONE\n', active=False)
    wrapper = q.root / 'dispatch.sh'
    wrapper.write_text((ROOT / 'ops/host/agent-dispatch/dispatch.sh').read_text()
                       .replace('/root/tools/agent-dispatch', str(q.tools))
                       .replace('/root/logs/agent-dispatch', str(q.tasks)))
    (q.tools / 'task_queue_ops.py').write_text(OPS.read_text())
    (q.tools / 'dispatch_json.py').write_text(
        (ROOT / 'ops/host/agent-dispatch/dispatch_json.py').read_text())
    for flags in [('history', '--json', 'past'), ('history', 'past')]:
        r = subprocess.run(['bash', str(wrapper), *flags], env=q.env, capture_output=True, text=True, timeout=10)
        assert r.returncode == 0, r.stderr
        if '--json' in flags:
            assert json.loads(r.stdout)['tasks'][0]['id'] == 'past-work'
        else:
            assert 'past-work' in r.stdout and 'ok/DONE' in r.stdout
    assert not q.calls.exists()


def test_harness_tax_checks_worker_window_and_matches_wake_by_run_id(q, tmp_path):
    d = q.task("tax", agent="dsh", session="worker", active=False,
               result="STATE=ok\nFINISHED_EPOCH=1790470801.123\n")
    (d / "meta.env").write_text(
        "ID=tax\nAGENT=dsh\nCREATED=2026-09-27\\ 00:00:00\nORIGIN_SESSION=agent:main:example\n"
    )
    (d / "run.log").write_text(
        "wake: turn ok in agent:main:example (rc=0 status=ok run=wake-1 1s, 2 event(s) in this turn)\n"
    )
    (d / "attempt1.jsonl").write_text(json.dumps({
        "type": "status", "phase": "step_end",
        "usage": {"inputTokens": 10, "cacheReadTokens": 20, "outputTokens": 3},
    }) + "\n")

    home = tmp_path / "openclaw"
    sessions = home / "agents" / "main" / "sessions"
    sessions.mkdir(parents=True)
    env = {"CLAWOCK_OPENCLAW_HOME": str(home), "TZ": "UTC"}

    def event(kind, data, session="worker", run="worker-1", seconds="00"):
        return json.dumps({
            "type": kind, "data": data, "sessionId": session, "runId": run,
            "sessionKey": "agent:main:example", "ts": f"2026-09-27T01:00:{seconds}Z",
            "schemaVersion": 1, "traceSchema": "openclaw-trajectory",
        })

    def completion(usage, **kwargs):
        return event("model.completed", {"usage": usage}, **kwargs)

    def context(prompt, **kwargs):
        return event("context.compiled", {"systemPrompt": prompt, "tools": [{"name": "read"}]}, **kwargs)

    worker = sessions / "worker.trajectory.jsonl"
    worker.write_text("\n".join([
        context("固定甲"), context("固定乙"),
        completion({"input": 10, "cacheRead": 20, "output": 3}),
        completion({"input": 99, "cacheRead": 99, "output": 99}, seconds="02"),
    ]))
    (sessions / "origin.trajectory.jsonl").write_text("\n".join([
        completion({"input": 999, "cacheRead": 999, "output": 999}, session="origin", run="unrelated"),
        context("通知", session="origin", run="wake-1", seconds="10"),
        completion({"input": 5, "output": 2}, session="origin", run="wake-1", seconds="11"),
    ]))

    code, out = q.run("harness-tax", "tax", extra_env=env)
    assert code == 0, out
    code, usage = q.run("usage", "tax", extra_env=env)
    assert code == 0
    expected = {"input": usage["tokens"]["in"], "cacheRead": usage["tokens"]["cache_r"],
                "output": usage["tokens"]["out"]}
    assert out["taskUsage"] == expected
    assert out["workerTrajectory"] == {
        **expected, "completedCalls": 1, "usageReports": 1, "prefixSamples": 2,
        "fixedPrefixBytes": len('固定'.encode()) + len(b'[{"name":"read"}]'),
    }
    assert out["wakeTrajectory"] == {
        "input": 5, "cacheRead": None, "output": 2, "completedCalls": 1, "usageReports": 1,
        "prefixSamples": 1, "fixedPrefixBytes": len('通知'.encode()) + len(b'[{"name":"read"}]'),
        "runs": 1, "batchedEvents": 2,
    }
    ops = _load_ops()
    expected_mult = ops.equal_cost_subagent_multiplier(ops.EQUAL_COST_SUBAGENT_COUNT)
    assert expected_mult == ops.PRIMARY_AGENT_COST_WEIGHT + ops.EQUAL_COST_SUBAGENT_COUNT
    assert out["equalCostMultiplierWithOneSubagent"] == expected_mult
    assert ops.equal_cost_subagent_multiplier(0) == ops.PRIMARY_AGENT_COST_WEIGHT
    assert ops.equal_cost_subagent_multiplier(2) == ops.PRIMARY_AGENT_COST_WEIGHT + 2
    with pytest.raises(ValueError):
        ops.equal_cost_subagent_multiplier(-1)
    assert "固定" not in json.dumps(out, ensure_ascii=False)
    assert not q.calls.exists()


def test_harness_tax_keeps_missing_worker_trajectory_unknown(q, tmp_path):
    d = q.task("no-trace", session="missing", active=False,
               result="STATE=ok\nFINISHED_EPOCH=1790470801.123\n")
    with (d / "meta.env").open("a") as meta:
        meta.write("CREATED=2026-09-27\\ 00:00:00\n")
    env = {"CLAWOCK_OPENCLAW_HOME": str(tmp_path / "absent"),
           "CLAUDE_CONFIG_DIR": str(tmp_path / "absent-claude"), "TZ": "UTC"}
    code, out = q.run("harness-tax", "no-trace", extra_env=env)
    assert code == 0
    assert out["taskUsage"] == {"input": None, "cacheRead": None, "output": None}
    assert out["workerTrajectory"]["fixedPrefixBytes"] is None
    assert out["wakeTrajectory"]["runs"] == 0


def test_agy_has_its_own_queue_and_dynamic_model_choices(q):
    q.waiter("patrol-open", agent="opencode", priority=100)
    task = q.waiter("agy-queued", agent="agy")
    with (task / "meta.env").open("a") as meta:
        meta.write("MODEL=gemini-4-hydrogen-low\nEFFORT=low\n")
    assert q.order("opencode") == ["patrol-open"]
    assert q.order("agy") == ["agy-queued"]
    code, choices = q.run("choices", "agy-queued")
    assert code == 0 and choices["allowed"]
    assert choices["models"][0] == "gemini-4-neon-high"
    assert choices["models"][:4] == [f"gemini-4-neon-{level}" for level in ("high", "low", "medium", "xhigh")]
    assert "gemini-4-carbon-high" in choices["models"]
    assert "gemini-pro-orchestrator-neon" in choices["models"]
    assert choices["efforts"]["gemini-pro-orchestrator-neon"] == []
    code, change = q.run("model", "agy-queued", "keep", "max")
    assert code == 0 and change["model_next"] == "gemini-4-neon-xhigh"
    assert change["effort_next"] == "xhigh"
    code, orch = q.run("model", "agy-queued", "gemini-pro-orchestrator-neon", "keep")
    assert code == 0 and orch["model_next"] == "gemini-pro-orchestrator-neon"
    assert orch["effort_next"] == "default"
    code, _ = q.run("model", "agy-queued", "gemini-pro-orchestrator-neon", "medium")
    assert code == 2
    code, _ = q.run("model", "agy-queued", "deepseek-official/deepseek-flash")
    assert code == 2


def test_agy_usage_excludes_orchestrator_and_does_not_recount_prior_turns(q):
    task = q.task("agy-resume", agent="agy", session="test-conversation")
    usage = {"input_tokens": 2200, "output_tokens": 43, "cache_read_tokens": 8872, "thinking_tokens": 17}
    events = [
        {"event": "init", "init": {"model": "gemini-4-hydrogen-medium"}},
        {"event": "step_update", "step_update": {"state": "DONE", "step_index": 6, "usage": usage}},
        {"event": "result", "result": {"usage": {**usage, "input_tokens": 23684}}},
    ]
    (task / "attempt1.jsonl").write_text("\n".join(map(json.dumps, events)))
    orch_events = [
        {"event": "init", "init": {"model": "gemini-pro-orchestrator-neon"}},
        {"event": "step_update", "step_update": {"state": "DONE", "step_index": 1, "usage": usage}},
    ]
    (task / "attempt2.jsonl").write_text("\n".join(map(json.dumps, orch_events)))
    bogus_events = [
        {"event": "init", "init": {"model": "gemini-4-argon-medium"}},
        {"event": "step_update", "step_update": {"state": "DONE", "step_index": 1, "usage": usage}},
    ]
    (task / "attempt3.jsonl").write_text("\n".join(map(json.dumps, bogus_events)))
    code, out = q.run("usage", "agy-resume")
    # gemini-4-hydrogen: 2200*1.5 + 8872*0.075 + 43*7.5 per million = $0.0042879 -> "0.00"
    assert code == 0 and out["cost_kind"] == "estimate" and out["cost_usd"] == "0.00"
    assert out["models"] == ["gemini-4-hydrogen-medium"]
    assert out["tokens"] == {"in": 2200, "cache_w": 0, "cache_r": 8872, "out": 43, "total": 11115}


def test_agy_and_claude_55_models_are_priced_from_official_tables(q):
    prices = json.loads((ROOT / "ops/host/model_prices.json").read_text())
    assert prices["sources"]["google"]["url"].startswith("https://cloud.google.com/")
    assert prices["sources"]["google"]["as_of"]
    assert prices["sources"]["anthropic"]["url"].startswith("https://platform.claude.com/")
    assert prices["sources"]["anthropic"]["as_of"]
    for model in ("gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen", "claude-opus-5-5", "claude-sonnet-5-5"):
        assert {"in", "out", "cache_read"} <= set(prices["models"][model]), model
    assert "gemini-pro-orchestrator-neon" in prices["unpriced_models"]

    for tid, model, expected in (
        ("agy-neon", "gemini-4-neon-medium", f"{3.0 + 0.3 + 1.5:.2f}"),
        ("agy-carbon", "gemini-4-carbon-high", f"{4.0 + 0.4 + 2.0:.2f}"),
        ("agy-3p", "claude-sonnet-5-5-high", f"{2.0 + 0.2 + 1.0:.2f}"),
    ):
        task = q.task(tid, agent="agy", session=f"conv-{tid}")
        usage = {"input_tokens": 1_000_000, "output_tokens": 100_000, "cache_read_tokens": 2_000_000}
        events = [
            {"event": "init", "init": {"model": model}},
            {"event": "step_update", "step_update": {"state": "DONE", "step_index": 1, "usage": usage}},
        ]
        (task / "attempt1.jsonl").write_text("\n".join(map(json.dumps, events)))
        code, out = q.run("usage", tid)
        assert code == 0, out
        assert (out["cost_usd"], out["cost_kind"]) == (expected, "estimate"), (tid, out)


def test_summary_prices_agy_marks_opencode_free_explains_unpriced_and_reconciles_totals(q):
    # 1. Historical agy task with frozen token split but empty COST_USD -> priced via model_prices.json
    d_agy = q.task(
        "s-agy-priced", agent="agy", active=False,
        result=(
            "STATE=ok\nOUTCOME=DONE\nMODEL_USED=gemini-4-neon-medium\n"
            "TOKENS_IN=1000000\nTOKENS_CACHE_W=0\nTOKENS_CACHE_R=2000000\nTOKENS_OUT=100000\n"
            "TOKENS_TOTAL=3100000\nCOST_USD=''\n"
        ),
    )
    (d_agy / "meta.env").write_text("ID=s-agy-priced\nAGENT=agy\nCREATED=2026-12-06\\ 10:00:00\nMODEL=gemini-4-neon-medium\n")

    # 2. agy orchestrator task with tokens -> explicit unpriced reason from model_prices.json
    d_orch = q.task(
        "s-agy-orch", agent="agy", active=False,
        result=(
            "STATE=ok\nOUTCOME=DONE\nMODEL_USED=gemini-pro-orchestrator-neon\n"
            "TOKENS_IN=100\nTOKENS_CACHE_W=0\nTOKENS_CACHE_R=0\nTOKENS_OUT=50\n"
            "TOKENS_TOTAL=150\nCOST_USD=''\n"
        ),
    )
    (d_orch / "meta.env").write_text("ID=s-agy-orch\nAGENT=agy\nCREATED=2026-12-06\\ 10:05:00\nMODEL=gemini-pro-orchestrator-neon\n")

    # 3. Unknown model task with tokens -> unpriced with explicit unknown-model reason
    d_unk = q.task(
        "s-codex-unk", agent="codex", active=False,
        result=(
            "STATE=ok\nOUTCOME=DONE\nMODEL_USED=gpt-99-mystery\n"
            "TOKENS_IN=500\nTOKENS_CACHE_W=0\nTOKENS_CACHE_R=0\nTOKENS_OUT=100\n"
            "TOKENS_TOTAL=600\nCOST_USD=''\n"
        ),
    )
    (d_unk / "meta.env").write_text("ID=s-codex-unk\nAGENT=codex\nCREATED=2026-12-06\\ 10:10:00\nMODEL=gpt-99-mystery\n")

    # 4. Cancelled 0-attempt codex task -> no_run, never unpriced
    d_norun = q.task(
        "s-codex-norun", agent="codex", active=False,
        result="STATE=cancelled\nATTEMPTS=0\nRUN_NO=0\nMODEL_USED=gpt-6.2-sol\nTOKENS_TOTAL=''\nCOST_USD=''\n",
    )
    (d_norun / "meta.env").write_text("ID=s-codex-norun\nAGENT=codex\nCREATED=2026-12-06\\ 10:15:00\nMODEL=gpt-6.2-sol\n")

    # 4b. Blocked task with no token usage -> no_run, never unpriced
    d_blocked_nou = q.task(
        "s-agy-blocked-nou", agent="agy", active=False,
        result="STATE=blocked\nATTEMPTS=1\nRUN_NO=1\nMODEL_USED=gemini-4-neon-medium\nTOKENS_TOTAL=0\nCOST_USD=''\n",
    )
    (d_blocked_nou / "meta.env").write_text("ID=s-agy-blocked-nou\nAGENT=agy\nCREATED=2026-12-06\\ 10:16:00\nMODEL=gemini-4-neon-medium\n")

    # 5. OpenCode free-pool failed 0-token task with empty COST_USD -> free, not unpriced or no_run
    d_oc = q.task(
        "s-oc-free", agent="opencode", active=False,
        result="STATE=failed\nMODEL_USED=opencode/nemotron-3.5-super-vl-free\nTOKENS_TOTAL=0\nCOST_USD=''\n",
    )
    (d_oc / "meta.env").write_text("ID=s-oc-free\nAGENT=opencode\nCREATED=2026-12-06\\ 10:20:00\nMODEL=opencode/big-pickle\n")

    code, out = q.run("summary")
    assert code == 0, out
    agy = out["agents"]["agy"]
    codex = out["agents"]["codex"]
    oc = out["agents"]["opencode"]
    tot = out["totals"]

    assert agy["cost_usd_estimate"] == 4.8
    assert agy["cost_unpriced"] == 1
    assert any("gemini-pro-orchestrator-neon" in k and "routing/orchestrator" in k for k in agy["cost_unpriced_reasons"])
    assert agy["cost_no_run"] == 1
    assert agy["cost_no_run_reasons"] == {"no token usage": 1}
    assert codex["cost_unpriced"] == 1
    assert codex["cost_unpriced_reasons"] == {"gpt-99-mystery: no published API price": 1}
    assert codex["cost_no_run"] == 1
    assert codex["cost_no_run_reasons"] == {"no run (0 attempts)": 1}
    assert (oc["cost_free"], oc["cost_unpriced"], oc["cost_no_run"]) == (1, 0, 0)

    # Totals reconcile exactly with per-agent sums
    assert tot["tasks"] == sum(g["tasks"] for g in out["agents"].values())
    assert tot["tokens_total"] == sum(g["tokens_total"] for g in out["agents"].values())
    assert tot["tokens_unknown"] == sum(g["tokens_unknown"] for g in out["agents"].values())
    assert tot["cost_usd_estimate"] == round(sum(g["cost_usd_estimate"] for g in out["agents"].values()), 2)
    assert tot["cost_unpriced"] == sum(g["cost_unpriced"] for g in out["agents"].values())
    assert tot["cost_no_run"] == sum(g["cost_no_run"] for g in out["agents"].values())
    assert tot["cost_no_run_reasons"] == {"no run (0 attempts)": 1, "no token usage": 1}
    assert tot["cost_free"] == sum(g["cost_free"] for g in out["agents"].values())

    # Human rendering shows API est, free, unpriced reasons, no-run separately, and total line
    r = subprocess.run([sys.executable, str(OPS), "summary"], env=q.env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert "API-equivalent list-price estimate" in r.stdout
    assert "agy:" in r.stdout and "API est $4.80" in r.stdout and "gemini-pro-orchestrator-neon" in r.stdout
    assert "no-run 1 (no token usage=1)" in r.stdout
    assert "opencode:" in r.stdout and "free (1 free)" in r.stdout
    assert "gpt-99-mystery: no published API price=1" in r.stdout
    assert "no-run 1 (no run (0 attempts)=1)" in r.stdout
    assert "total:" in r.stdout and "API est $4.80" in r.stdout and "+2 unpriced" in r.stdout and "no-run 2" in r.stdout


def test_frozen_cost_treats_opencode_zero_usd_free_pool_as_free(q):
    ops = _load_ops()
    pool = {"opencode/big-pickle"}

    # Repro: opencode free-pool task with frozen COST_USD=0.00 must classify as free (matching task_usage).
    res_free = {
        "COST_USD": "0.00",
        "MODEL_USED": "opencode/big-pickle",
        "TOKENS_IN": "100",
        "TOKENS_CACHE_W": "0",
        "TOKENS_CACHE_R": "0",
        "TOKENS_OUT": "10",
    }
    assert ops._frozen_cost_from_result("opencode", {}, res_free, pool) == ("free", "free")

    # opencode with COST_USD=0.00 and a non-free model must NOT be treated as usd (matches task_usage -> unpriced).
    res_nonfree_zero = {**res_free, "MODEL_USED": "opencode/unknown-paid-model"}
    kind, detail = ops._frozen_cost_from_result("opencode", {}, res_nonfree_zero, pool)
    assert kind == "unpriced" and "unknown-paid-model" in detail

    # Positive reported USD on opencode remains usd.
    res_paid = {**res_free, "COST_USD": "0.25"}
    assert ops._frozen_cost_from_result("opencode", {}, res_paid, pool) == ("usd", "0.25")

    # Non-opencode agents keep small rounded API-equivalent estimates of 0.00 as usd.
    res_agy_small = {**res_free, "MODEL_USED": "gemini-4-hydrogen-medium"}
    assert ops._frozen_cost_from_result("agy", {}, res_agy_small, pool) == ("usd", "0.00")

    # End-to-end summary check: opencode free-pool task with COST_USD=0.00 counts in cost_free, not cost_usd_estimate.
    d_oc = q.task(
        "s-oc-zero-usd",
        agent="opencode",
        active=False,
        result=(
            "STATE=ok\nOUTCOME=DONE\nMODEL_USED=opencode/nemotron-3.5-super-vl-free\n"
            "TOKENS_IN=100\nTOKENS_CACHE_W=0\nTOKENS_CACHE_R=0\nTOKENS_OUT=10\n"
            "TOKENS_TOTAL=110\nCOST_USD=0.00\n"
        ),
    )
    (d_oc / "meta.env").write_text(
        "ID=s-oc-zero-usd\nAGENT=opencode\nCREATED=2026-12-06\\ 10:30:00\nMODEL=opencode/nemotron-3.5-super-vl-free\n"
    )
    code, out = q.run("summary")
    assert code == 0, out
    oc = out["agents"]["opencode"]
    assert oc["cost_free"] == 1
    assert oc["cost_usd_estimate"] == 0.0
    assert oc["cost_unpriced"] == 0


def test_mcode_queue_choices_resume_hint_and_history(q):
    ops = _load_ops()
    assert "mcode" in ops.AGENTS

    task = q.waiter("mcode-queued", agent="mcode")
    (task / "meta.env").write_text(
        "ID=mcode-queued\nAGENT=mcode\nNAME=mcode-queued\nCWD=/root\nCREATED=2026-12-20\\ 10:00:00\n"
        "MODEL=minimax/MiniMax-M3.1-Flash\nEFFORT=low\n"
    )
    code, listing = q.run("list")
    assert code == 0 and "mcode" in listing["agents"]
    assert q.order("mcode") == ["mcode-queued"]

    code, choices = q.run("choices", "mcode-queued")
    assert code == 0, choices
    assert choices["allowed"] is True
    assert "minimax/MiniMax-M3.1-Flash" in choices["models"]
    assert choices["efforts"]["minimax/MiniMax-M3.1-Flash"] == ["low", "medium", "high", "xhigh", "max"]
    assert choices["effort_flag"] == "--effort"

    code, change = q.run("model", "mcode-queued", "keep", "high")
    assert code == 0 and change["changed"] is True and change["effort_next"] == "high"

    # Non-minimax or minimax_api models are refused by mcode choices.
    code, _ = q.run("model", "mcode-queued", "minimax_api/MiniMax-M3.1-Flash", "keep")
    assert code == 2
    code, _ = q.run("model", "mcode-queued", "keep", "ultra")
    assert code == 2

    assert ops.resume_hint({"AGENT": "mcode", "CWD": "/root"}, "mvs_abc") == (
        'cd /root && mcode exec --session mvs_abc "<message>"'
    )

    (task / "meta.env").write_text(
        "ID=mcode-queued\nAGENT=mcode\nNAME=mcode-queued\nCREATED=2026-12-20\\ 10:00:00\nMODEL=minimax/MiniMax-M3.1-Flash\n"
    )
    code, hist = q.run("history", "--agent", "mcode")
    assert code == 0 and [r["id"] for r in hist["tasks"]] == ["mcode-queued"]


def test_mcode_usage_pricing_and_incomplete_guards(q):
    prices = json.loads((ROOT / "ops/host/model_prices.json").read_text())
    assert prices["sources"]["minimax"]["url"].startswith("https://")
    assert prices["sources"]["minimax"]["as_of"]
    assert "MiniMax-M3.1-Flash" in prices["models"]
    assert "MiniMax-M4" in prices["models"]

    # 1. Multi-attempt M3.1-Flash task without SESSION in result.env:
    #    sessionId is read from highest-numbered attempt JSON and tokens sum across attempts.
    d = q.task("mcode-flash", agent="mcode", active=False,
               result="STATE=ok\nOUTCOME=DONE\nATTEMPTS=2\n")
    (d / "meta.env").write_text("ID=mcode-flash\nAGENT=mcode\nCWD=/root\nMODEL=minimax/MiniMax-M3.1-Flash\nEFFORT=low\n")
    (d / "attempt1.env").write_text("RUN_NO=1\nSTARTED_EPOCH=100\nRC=0\nAKIND=ok\n")
    (d / "attempt2.env").write_text("RUN_NO=2\nSTARTED_EPOCH=200\nRC=0\nAKIND=ok\n")
    (d / "attempt1.json").write_text(json.dumps({
        "type": "exec.result",
        "sessionId": "mvs_older",
        "status": "succeeded",
        "model": {"providerId": "minimax_api", "modelId": "MiniMax-M3.1-Flash"},
        "usage": {"inputTokens": 1_000_000, "outputTokens": 500_000, "cacheReadTokens": 2_000_000, "totalTokens": 3_500_000},
        "usageIncomplete": False,
        "usageTotalIncludesCacheRead": True,
    }))
    (d / "attempt2.json").write_text(json.dumps({
        "type": "exec.result",
        "sessionId": "mvs_latest",
        "status": "succeeded",
        "model": {"providerId": "minimax_api", "modelId": "MiniMax-M3.1-Flash"},
        "usage": {"inputTokens": 1_000_000, "outputTokens": 500_000, "cacheReadTokens": 0, "totalTokens": 1_500_000},
        "usageIncomplete": False,
        "usageTotalIncludesCacheRead": True,
    }))
    code, out = q.run("usage", "mcode-flash")
    assert code == 0, out
    assert out["session"] == "mvs_latest"
    assert out["tokens"] == {"in": 2_000_000, "cache_w": 0, "cache_r": 2_000_000, "out": 1_000_000, "total": 5_000_000}
    # 2M * $0.14 + 1M * $0.56 + 2M * $0.014 = 0.28 + 0.56 + 0.028 = $0.87
    assert out["cost_usd"] == "0.87" and out["cost_kind"] == "estimate"

    # 2. MiniMax-M4 pricing check: 1M in ($0.80) + 1M out ($3.10) + 1M cache_read ($0.05) = $3.95
    d4 = q.task("mcode-m4", agent="mcode", session="mvs_m4", active=False,
                result="STATE=ok\nOUTCOME=DONE\nATTEMPTS=1\n")
    (d4 / "meta.env").write_text("ID=mcode-m4\nAGENT=mcode\nCWD=/root\nMODEL=minimax/MiniMax-M4\nEFFORT=low\n")
    valid_m4 = {
        "type": "exec.result",
        "sessionId": "mvs_m4",
        "status": "succeeded",
        "model": {"providerId": "minimax_api", "modelId": "MiniMax-M4"},
        "usage": {"inputTokens": 1_000_000, "outputTokens": 1_000_000, "cacheReadTokens": 1_000_000, "totalTokens": 3_000_000},
        "usageIncomplete": False,
        "usageTotalIncludesCacheRead": True,
    }
    (d4 / "attempt1.json").write_text(json.dumps(valid_m4))
    code, out4 = q.run("usage", "mcode-m4")
    assert code == 0 and out4["cost_usd"] == "3.95" and out4["tokens"]["total"] == 3_000_000

    # 3. Any incomplete, inconsistent, missing, or malformed attempt rejects the task total.
    ops = _load_ops()
    bad_docs = [
        {**valid_m4, "usageIncomplete": True},
        {**valid_m4, "usageTotalIncludesCacheRead": False},
        {**valid_m4, "usage": {**valid_m4["usage"], "totalTokens": 1}},
        {**valid_m4, "usage": {**valid_m4["usage"], "inputTokens": True}},
        {**valid_m4, "usage": {**valid_m4["usage"], "inputTokens": -1, "totalTokens": 1_999_999}},
        {},
    ]
    for bad in bad_docs:
        (d4 / "attempt1.json").write_text(json.dumps(bad))
        assert ops.mcode_usage(d4) is None

    # A launched attempt<N>.env missing its attempt<N>.json must also be treated as incomplete.
    (d4 / "attempt1.json").write_text(json.dumps(valid_m4))
    (d4 / "attempt2.env").write_text("RUN_NO=2\nSTARTED_EPOCH=300\n")
    assert ops.mcode_usage(d4) is None


def test_summary_includes_mcode_legacy_backfill_and_incomplete_classification(q):
    # 1. Settled legacy mcode task (empty TOKENS_TOTAL in result.env) -> backfilled from attempt1.json and priced
    d_ok = q.task("mc-legacy-ok", agent="mcode", active=False,
                  result="STATE=ok\nOUTCOME=DONE\nSESSION=mvs_1\nATTEMPTS=1\nTOKENS_TOTAL=''\nCOST_USD=''\n")
    (d_ok / "meta.env").write_text(
        "ID=mc-legacy-ok\nAGENT=mcode\nCREATED=2026-12-20\\ 12:00:00\nMODEL=minimax/MiniMax-M3.1-Flash\n"
    )
    (d_ok / "attempt1.json").write_text(json.dumps({
        "type": "exec.result",
        "sessionId": "mvs_1",
        "status": "succeeded",
        "model": {"providerId": "minimax_api", "modelId": "MiniMax-M3.1-Flash"},
        "usage": {"inputTokens": 200_000, "outputTokens": 50_000, "cacheReadTokens": 4_000_000, "totalTokens": 4_250_000},
        "usageIncomplete": False,
        "usageTotalIncludesCacheRead": True,
    }))

    # 2. Incomplete quota mcode task -> tokens_unknown + cost_unpriced (missing or incomplete mcode usage)
    d_inc = q.task("mc-incomplete", agent="mcode", active=False,
                   result="STATE=quota\nOUTCOME=''\nSESSION=mvs_2\nATTEMPTS=1\nTOKENS_TOTAL=''\nCOST_USD=''\n")
    (d_inc / "meta.env").write_text(
        "ID=mc-incomplete\nAGENT=mcode\nCREATED=2026-12-20\\ 13:00:00\nMODEL=minimax/MiniMax-M3.1-Flash\n"
    )
    (d_inc / "attempt1.json").write_text(json.dumps({
        "type": "exec.result",
        "sessionId": "mvs_2",
        "status": "failed",
        "model": {"providerId": "minimax_api", "modelId": "MiniMax-M3.1-Flash"},
        "usage": {"inputTokens": 100, "outputTokens": 50, "cacheReadTokens": 0, "totalTokens": 150},
        "usageIncomplete": True,
        "usageTotalIncludesCacheRead": True,
    }))

    # 3. Cancelled zero-attempt mcode task -> cost_no_run
    d_norun = q.task("mc-norun", agent="mcode", active=False,
                     result="STATE=cancelled\nOUTCOME=''\nATTEMPTS=0\nTOKENS_TOTAL=''\nCOST_USD=''\n")
    (d_norun / "meta.env").write_text(
        "ID=mc-norun\nAGENT=mcode\nCREATED=2026-12-20\\ 14:00:00\nMODEL=minimax/MiniMax-M3.1-Flash\n"
    )

    code, out = q.run("summary", "--since", "2026-12-14", "--agent", "mcode")
    assert code == 0, out
    mc = out["agents"]["mcode"]
    assert mc["tasks"] == 3
    assert mc["tokens_total"] == 4_250_000
    assert mc["tokens_unknown"] == 2
    # 0.2M * 0.14 + 0.05M * 0.56 + 4M * 0.014 = 0.028 + 0.028 + 0.056 = $0.11
    assert mc["cost_usd_estimate"] == 0.11
    assert mc["cost_unpriced"] == 1
    assert mc["cost_unpriced_reasons"] == {"missing or incomplete mcode usage": 1}
    assert mc["cost_no_run"] == 1
    assert mc["cost_no_run_reasons"] == {"no run (0 attempts)": 1}
    assert out["daily"]["2026-12-20"]["mcode"] == {"tasks": 3, "tokens": 4_250_000, "unknown": 2}


def test_runner_head_avoids_systemd_even_when_empty(q):
    def head():
        return subprocess.check_output([sys.executable, str(OPS), "head", "claude"],
                                       env=q.env, text=True, timeout=10)
    assert head() == "\n"
    q.waiter("first", priority=1)
    q.waiter("next", priority=9)
    assert head() == "next\n"
    assert not q.calls.exists()


@pytest.mark.parametrize("status", [0, 17, 127])
def test_attempt_completion_wakes_runner_without_waiting_for_poll(status):
    if subprocess.run(["bash", "-c", "help wait | grep -q -- '-p '"]).returncode:
        pytest.skip("older bash uses polling")
    # Run the real monitor with a disposable child, no dispatch or systemd.
    runner = (ROOT / "ops/host/agent-dispatch/run-agent.sh").read_text()
    monitor = runner[runner.index("wait_attempt() {"):runner.index("# NEXT_KIND says")]
    script = """
set -u
now() { printf '%(%s)T' -1; }
progress_mark() { :; }
inbox_has_now() { return 1; }
AGENT=codex SESSION=test STALL_IDLE=0 POLL_SEC=30
(sleep 0.05; exit "$1") &
CHILD=$!
wait_attempt /dev/null
[[ "$ARC" == "$1" && -z "$CHILD" && -z "$(jobs -pr)" ]]
"""
    subprocess.run(["bash", "-c", monitor + script, "probe", str(status)], check=True, timeout=4)


@pytest.mark.parametrize("bumped", ["no", "yes"])
def test_contended_head_wakes_on_release_and_rechecks_order(tmp_path, bumped):
    runner = (ROOT / "ops/host/agent-dispatch/run-agent.sh").read_text()
    lock = runner[runner.index("wait_agent_lock() {"):runner.index("release_agent_lock() {")]
    # A real competing lock, but no dispatch, daemon or user state. Replace
    # only the initial registration delay and count subsequent sleeps.
    script = """
set -u
LOCKDIR=$1 QDIR=$1/.queue/test AGENT=test ID=first QUEUED_AT=""
QUEUE_POLL_SEC=2 DEADLINE_EPOCH=100 MIN_RUN_SEC=1 KILL_MARGIN=1
now() { echo 1; }
ts() { echo t; }
write_result() { :; }
apply_budget() { :; }
queue_head() {
  echo check >>"$LOCKDIR/checks"
  if [ -f "$LOCKDIR/bump" ]; then echo other; else echo first; fi
}
sleep() {
  if [ ! -f "$LOCKDIR/start" ]; then touch "$LOCKDIR/start"; return; fi
  if [ -f "$LOCKDIR/bump" ]; then
    # A higher priority arrival must be able to acquire the yielded lock.
    flock -n "$LOCKDIR/test.lock" touch "$LOCKDIR/yielded"
    rm "$LOCKDIR/bump"
    return
  fi
  echo poll >>"$LOCKDIR/polls"
  command sleep "$@"
}
exec 9>"$LOCKDIR/test.lock"
flock 9
(while [ ! -e "$LOCKDIR/checks" ]; do command sleep .01; done
 command sleep .1
 if [ "$2" = yes ]; then touch "$LOCKDIR/bump"; fi
 flock -u 9) &
holder=$!
wait_agent_lock 99 || exit 1
wait "$holder"
if [ "$2" = yes ]; then test -f "$LOCKDIR/yielded" || exit 1; fi
[[ -f "$LOCKDIR/start" && ! -f "$LOCKDIR/polls" &&
   $(wc -l <"$LOCKDIR/checks") -ge 2 && "$LOCK_HELD" == 1 ]]
"""
    subprocess.run(["bash", "-c", lock + script, "probe", str(tmp_path), bumped], check=True, timeout=6)


@pytest.mark.parametrize("action", ["history", "summary", "reap"])
def test_scan_skips_unneeded_env_files(q, monkeypatch, action):
    ops = _load_ops()
    monkeypatch.setattr(ops, "TASKS_DIR", q.tasks)
    for tid, agent, day in [("old", "mcode", "01"), ("other", "claude", "02"), ("hit", "mcode", "02")]:
        d = q.task(tid, agent=agent, result="STATE=ok\n", active=False)
        with (d / "meta.env").open("a") as f:
            f.write(f"CREATED=2026-10-{day} 10:00:00\n")
    reads = []
    original = ops.read_env

    def record(path):
        reads.append(path.relative_to(q.tasks).as_posix() if path.is_relative_to(q.tasks) else "")
        return original(path)

    monkeypatch.setattr(ops, "read_env", record)
    flags = ["--dry-run"] if action == "reap" else ["--since", "2026-10-02", "--agent", "mcode"]
    args = ops.parser().parse_args([action, *flags])
    args.fn(args)
    if action == "reap":
        assert not any(path.endswith("/meta.env") for path in reads)
        assert "hit/result.env" in reads
    else:
        assert [path for path in reads if path.endswith("/result.env")] == ["hit/result.env"]


def test_env_plain_and_escaped_values():
    unquote = _load_ops().unquote
    assert unquote("plain-123") == "plain-123"
    assert unquote("''") == ""
    assert unquote("'two words'") == "two words"
    assert unquote(r"two\ words") == "two words"
    assert unquote(r"$'two\nlines'") == "two\nlines"
