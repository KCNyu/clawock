"""Who the patrol supervisor gives way to, exercised without dispatching real tasks.

kcn's rule: manual dispatched work outranks patrol; a patrol round is the lowest
priority and may be preempted. `others_need_slot admission` decides whether a new
round may start, `others_need_slot monitor` whether the running round must yield.

Since 2026-09-25 every agent has its own run slots (`slot-<agent>-<n>.lock`), so only an
opencode task (a manual one) can be kept waiting by a round.
"""
import contextlib
import os
from pathlib import Path
import signal
import subprocess

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "ops/host/patrol.sh"
OWN_ROUND = "patrol-render-20260923-023515"


@pytest.fixture
def patrol(tmp_path):
    dispatch = tmp_path / "dispatch"
    dispatch.mkdir()
    (dispatch / "limits.env").write_text("MAX_RUNNING_CLAUDE=1\nMAX_RUNNING_CODEX=1\nMAX_RUNNING_OPENCODE=1\n"
                                         "MAX_RUNNING=3\n")
    # The real thresholds live with the host's resource-pressure.sh; here it only reports
    # whatever the test sets, so the admission-vs-monitor split stays visible.
    (dispatch / "resource-pressure.sh").write_text(
        'memory_pressure_reason() { printf "%s" "${TEST_MEMORY_REASON:-}"; }\n')
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    units = tmp_path / "units"
    units.write_text("")
    systemctl = tmp_path / "systemctl"
    systemctl.write_text(f'#!/bin/sh\n[ "$1" = list-units ] && cat "{units}"\nexit 0\n')
    systemctl.chmod(0o755)
    env = dict(os.environ, PATROL_DISPATCH_DIR=str(dispatch), PATROL_STATE_DIR=str(tmp_path),
               PATROL_TASKS_DIR=str(tasks), PATH=f"{tmp_path}:{os.environ['PATH']}")
    env.pop("AGENT_DISPATCH_MAX_RUNNING_OPENCODE", None)

    def task(tid, result, agent="claude"):
        d = tasks / tid
        d.mkdir()
        (d / "meta.env").write_text(f"AGENT={agent}\n")
        (d / "result.env").write_text(result)
        with units.open("a") as f:
            f.write(f"agent-dispatch-{tid}.service loaded active running agent-dispatch\n")

    @contextlib.contextmanager
    def slots(held=()):
        # Hold slot locks for real: flock(1) inside the script contends with this holder
        # exactly as it would with a running attempt. "ready" means the locks are taken.
        if not held:
            yield
            return
        command = ["sh", "-c", "echo ready; exec sleep 30"]
        for name in held:
            command = ["flock", "-n", str(tasks / f"{name}.lock")] + command
        holder = subprocess.Popen(command, stdout=subprocess.PIPE, text=True, start_new_session=True)
        try:
            assert holder.stdout.readline().strip() == "ready"
            yield
        finally:
            os.killpg(holder.pid, signal.SIGTERM)  # flock's child holds the lock too
            holder.wait(timeout=10)
            holder.stdout.close()

    def ask(mode="admission", held=(), memory=""):
        with slots(held):
            result = subprocess.run(
                ["bash", "-c", 'source "$1"; others_need_slot "$2"', "test", str(SCRIPT), mode],
                env=dict(env, TEST_MEMORY_REASON=memory), capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    def own_round(result="STATE=running\nSLOT=opencode-1\n"):
        task(OWN_ROUND, result, agent="opencode")
        (tmp_path / "current-round").write_text(OWN_ROUND + "\n")

    ask.task, ask.own_round, ask.env, ask.slots = task, own_round, env, slots
    return ask


@pytest.mark.parametrize("mode", ["monitor", "admission"])
def test_an_opencode_task_queued_on_the_lock_outranks_patrol(patrol, mode):
    # 2026-09-23: a manual task sat 33 minutes behind its agent lock while a round ran to
    # completion. The runner asks for a slot only once it holds that lock, so without
    # WAITING=lock the queue never reached the supervisor. The round holds the opencode lock.
    patrol.own_round()
    patrol.task("opencode-task", "STATE=queued\nWAITING=lock\nSLOT=''\n", agent="opencode")
    assert patrol(mode) == "opencode-task is waiting for its agent lock"


@pytest.mark.parametrize("mode", ["monitor", "admission"])
@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_a_claude_or_codex_queue_no_longer_stops_patrol(patrol, mode, agent):
    # 2026-09-25: per-agent slots. The task waits for its own agent's lock holder, which runs
    # in its own slot; cancelling the round would not start it a second sooner.
    patrol.own_round()
    patrol.task(f"{agent}-holder", f"STATE=running\nSLOT={agent}-1\n", agent=agent)
    patrol.task(f"{agent}-task", "STATE=queued\nWAITING=lock\nSLOT=''\n", agent=agent)
    assert patrol(mode, held=[f"slot-{agent}-1"]) == ""


def test_both_foreground_agents_busy_leave_the_patrol_slot_free(patrol):
    patrol.task("claude-task", "STATE=running\nSLOT=claude-1\n")
    patrol.task("codex-task", "STATE=running\nSLOT=codex-1\n", agent="codex")
    assert patrol("admission", held=["slot-claude-1", "slot-codex-1"]) == ""


def test_lock_waiter_is_demand_even_with_free_slots(patrol):
    patrol.task("opencode-task", "STATE=queued\nWAITING=lock\nSLOT=''\n", agent="opencode")
    assert patrol("admission") == "opencode-task is waiting for its agent lock"


@pytest.mark.parametrize("mode", ["monitor", "admission"])
def test_a_quota_parked_agent_queue_is_not_demand(patrol, mode):
    # 2026-09-24 (#1841): tasks queued behind a lock whose holder slept until a quota reset
    # kept patrol idle for the whole window. Kept for a quota-bound opencode model.
    patrol.own_round()
    patrol.task("opencode-holder", "STATE=running\nWAITING=quota\nSLOT=''\n", agent="opencode")
    patrol.task("opencode-queued", "STATE=queued\nWAITING=lock\nSLOT=''\n", agent="opencode")
    assert patrol(mode) == ""


def test_the_same_queue_outranks_patrol_once_the_holder_wakes(patrol):
    patrol.own_round()
    patrol.task("opencode-holder", "STATE=running\nSLOT=opencode-1\n", agent="opencode")
    patrol.task("opencode-queued", "STATE=queued\nWAITING=lock\nSLOT=''\n", agent="opencode")
    assert patrol("monitor") == "opencode-queued is waiting for its agent lock"


def test_another_agents_quota_sleep_does_not_release_this_queue(patrol):
    # Only the queued task's own agent counts: a parked codex task says nothing about opencode.
    patrol.task("codex-holder", "STATE=running\nWAITING=quota\nSLOT=''\n", agent="codex")
    patrol.task("opencode-queued", "STATE=queued\nWAITING=lock\nSLOT=''\n", agent="opencode")
    assert patrol("admission") == "opencode-queued is waiting for its agent lock"


def test_patrols_own_round_waiting_is_not_demand(patrol):
    patrol.own_round("STATE=queued\nWAITING=lock\nSLOT=''\n")
    assert patrol("monitor") == ""


def test_manual_task_named_like_a_round_is_still_demand(patrol):
    # Only the current-round marker identifies the supervisor's own worker. Skipping every
    # patrol-* id hid manual tasks with that name (patrol-source-sync, 2026-09-23).
    patrol.own_round()
    patrol.task("patrol-source-sync-20260923-023843", "STATE=queued\nWAITING=lock\n", agent="opencode")
    assert patrol("monitor") == "patrol-source-sync-20260923-023843 is waiting for its agent lock"


@pytest.mark.parametrize("mode", ["monitor", "admission"])
def test_quota_sleepers_hold_nothing_and_do_not_preempt(patrol, mode):
    patrol.task("claude-task", "STATE=running\nWAITING=quota\nSLOT=''\n")
    patrol.task("codex-task", "STATE=running\nWAITING=quota\nSLOT=''\n", agent="codex")
    assert patrol(mode) == ""


def test_an_opencode_slot_waiter_preempts_the_running_round(patrol):
    patrol.own_round()
    patrol.task("opencode-task", "STATE=running\nWAITING=slot\n", agent="opencode")
    assert patrol("monitor", held=["slot-opencode-1"]) == "opencode-task is waiting for an opencode run slot"


def test_another_agents_slot_waiter_is_not_demand(patrol):
    # A claude task waits for the claude slot; the round holds only opencode's.
    patrol.own_round()
    patrol.task("claude-task", "STATE=running\nWAITING=slot\n")
    assert patrol("monitor", held=["slot-claude-1"]) == ""


def test_real_slot_locks_gate_admission(patrol):
    # Probe the locks themselves, never the SLOT reports.
    patrol.task("codex-task", "STATE=running\nSLOT=codex-1\n", agent="codex")
    assert patrol("admission", held=["slot-opencode-1"]) == "the opencode run slot is busy"
    # Stale SLOT reports without held locks do not block a new round, and neither do the
    # shared slot-1..2 files the pre-2026-09-25 runners used (removed 2026-09-27, no such runner left).
    assert patrol("admission", held=["slot-1", "slot-2"]) == ""
    assert patrol("admission") == ""


def test_running_round_does_not_preempt_itself_on_capacity(patrol):
    patrol.own_round()
    patrol.task("codex-task", "STATE=running\nSLOT=codex-1\n", agent="codex")
    assert patrol("monitor", held=["slot-codex-1", "slot-opencode-1"]) == ""


def test_an_opencode_task_queued_before_it_publishes_waiting_counts(patrol):
    # The runner writes STATE=queued a few seconds before WAITING=lock.
    patrol.task("opencode-task", "STATE=queued\n", agent="opencode")
    assert patrol("monitor") == "opencode-task is waiting for the opencode lock"


def test_memory_pressure_defers_admission_but_never_preempts(patrol):
    assert patrol("admission", memory="memory headroom low") == "memory headroom low"
    assert patrol("monitor", memory="memory headroom low") == ""


RUN_ROUND = '''
DISPATCH="$PATROL_STATE_DIR/dispatch.sh"
round_active() { [ -e "$PATROL_STATE_DIR/active" ]; }
clock=0
now() { echo "$clock"; }
sleep() { clock=$((clock + $1)); }
audit_ungated() { :; }
prepare_worktree() { echo 'must not reset an adopted worktree' >&2; return 99; }
run_round
'''


def test_preemption_cancels_only_the_round_and_keeps_the_cursor(patrol, tmp_path):
    patrol.own_round()
    (tmp_path / "tasks" / OWN_ROUND / "meta.env").write_text("CREATED='2026-09-23 02:35:15'\n")
    patrol.task("opencode-task", "STATE=queued\nWAITING=lock\n", agent="opencode")
    (tmp_path / "round-no").write_text("138\n")
    (tmp_path / "recent-since").write_text("older\n")
    (tmp_path / "active").touch()
    dispatch = tmp_path / "dispatch.sh"
    dispatch.write_text('''#!/bin/sh
echo "$1 $2" >>"$PATROL_STATE_DIR/actions"
printf 'STATE=cancelled\\n' >"$PATROL_TASKS_DIR/$2/result.env"
rm -f "$PATROL_STATE_DIR/active"
''')
    dispatch.chmod(0o755)
    result = subprocess.run(["bash", "-c", 'source "$1"; ' + RUN_ROUND, "test", str(SCRIPT)],
                            env=patrol.env, capture_output=True, text=True, timeout=10)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "preempting " + OWN_ROUND + ": opencode-task is queued behind the round's opencode lock" in result.stdout
    assert (tmp_path / "actions").read_text() == f"cancel {OWN_ROUND}\n"
    assert "preempted:cancelled" in (tmp_path / "rounds.tsv").read_text()
    assert (tmp_path / "recent-since").read_text() == "older\n"
    assert (tmp_path / "rotation-hold").read_text().splitlines()[0] == "1 render 1"
    assert not (tmp_path / "current-round").exists()


def test_supervisor_stop_leaves_the_round_for_adoption(patrol, tmp_path):
    (tmp_path / "current-round").write_text(OWN_ROUND + "\n")
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; DISPATCH=/must-not-cancel; round_active() { :; }; on_stop',
         "test", str(SCRIPT)],
        env=patrol.env, capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert (tmp_path / "current-round").read_text() == OWN_ROUND + "\n"


@pytest.mark.parametrize("result_env, cursor", [
    ("STATE=ok\nOUTCOME=DONE\n", "2026-09-21 12:00:00\n"),
    ("STATE=partial\nOUTCOME=PARTIAL\n", "older\n"),
    ("STATE=unverified\nOUTCOME=''\n", "older\n"),
])
def test_only_a_done_recent_round_advances_the_review_cursor(patrol, tmp_path, result_env, cursor):
    rid = "patrol-recent-20260921-120000"
    task = tmp_path / "tasks" / rid
    task.mkdir()
    (task / "meta.env").write_text("CREATED='2026-09-21 12:00:00'\n")
    (task / "result.env").write_text(result_env)
    (tmp_path / "round-no").write_text("5\n")
    (tmp_path / "current-round").write_text(rid + "\n")
    (tmp_path / "recent-since").write_text("older\n")
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; round_active() { return 1; }; ' + RUN_ROUND, "test", str(SCRIPT)],
        env=patrol.env, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "recent-since").read_text() == cursor


# ---- an unfinished round keeps its place in the rotation ---------------------------------

def _end_round(patrol, tmp_path, rid, n, result_env):
    task = tmp_path / "tasks" / rid
    task.mkdir()
    (task / "meta.env").write_text("CREATED='2026-09-21 12:00:00'\n")
    (task / "result.env").write_text(result_env)
    (tmp_path / "round-no").write_text(f"{n}\n")
    (tmp_path / "current-round").write_text(rid + "\n")
    return subprocess.run(
        ["bash", "-c", 'source "$1"; round_active() { return 1; }; ' + RUN_ROUND, "test", str(SCRIPT)],
        env=patrol.env, capture_output=True, text=True, timeout=10)


def _axis(patrol, n):
    return subprocess.run(["bash", "-c", 'source "$1"; rotation_axis "$2"', "test", str(SCRIPT), str(n)],
                          env=dict(patrol.env, PATROL_ROTATION="recent logic money site"),
                          capture_output=True, text=True, timeout=5).stdout.strip()


def test_a_failed_round_takes_the_same_area_again_until_the_retries_run_out(patrol, tmp_path):
    assert [_axis(patrol, n) for n in (1, 2, 3, 4, 5)] == ["recent", "logic", "money", "site", "recent"]
    # R3 (money) and both of its retries fail: R4 and R5 are money again, R6 moves on to site.
    for n, day in ((3, "20260921"), (4, "20260922"), (5, "20260923")):
        assert _axis(patrol, n) == "money"
        assert _end_round(patrol, tmp_path, f"patrol-money-{day}-120000", n, "STATE=failed\n").returncode == 1
    assert _axis(patrol, 6) == "site"
    assert (tmp_path / "rotation-hold").read_text().splitlines()[0] == "2 - 0"
    # A finished round uses its slot, and the next area gets its own retries.
    assert _end_round(patrol, tmp_path, "patrol-site-20260924-120000", 6, "STATE=ok\nOUTCOME=DONE\n").returncode == 0
    assert _axis(patrol, 7) == "recent"
    assert _end_round(patrol, tmp_path, "patrol-recent-20260925-120000", 7, "STATE=timeout\n").returncode == 1
    assert _axis(patrol, 8) == "recent"


def test_a_damaged_hold_file_falls_back_to_the_plain_rotation(patrol, tmp_path):
    (tmp_path / "rotation-hold").write_text("garbage\n")
    assert _axis(patrol, 3) == "money"


def test_pool_outage_preserves_area_retries_and_cooldown_survives_restart(patrol, tmp_path):
    # One genuine unfinished review, then a prolonged outage. Infrastructure
    # failures must not spend the remaining area retry or skip the unseen area.
    assert _end_round(patrol, tmp_path, "patrol-money-20261012-120000", 3, "STATE=failed\n").returncode == 1
    for n in range(4, 8):
        assert _axis(patrol, n) == "money"
        result = _end_round(patrol, tmp_path, f"patrol-money-20261012-12000{n}", n,
                            "STATE=failed\nFAILURE_REASON=pool_no_response\n")
        assert result.returncode == 1
        assert (tmp_path / "rotation-hold").read_text().splitlines()[0].endswith("money 1")
    # A new shell stands for a restarted supervisor; no in-memory circuit state.
    until = int((tmp_path / "pool-cooldown-until").read_text())
    def remaining(at):
        return subprocess.run(
            ["bash", "-c", 'source "$1"; now() { echo "$AT"; }; pool_cooldown_remaining',
             "test", str(SCRIPT)], env=dict(patrol.env, AT=str(at)),
            capture_output=True, text=True, timeout=5).stdout.strip()
    assert remaining(0) == str(until)
    assert remaining(until + 1) == "0"
    assert _end_round(patrol, tmp_path, "patrol-money-20261012-120008", 8,
                      "STATE=ok\nOUTCOME=DONE\n").returncode == 0
    assert _axis(patrol, 9) == "site"
    assert not (tmp_path / "pool-cooldown-until").exists()
    rows = (tmp_path / "rounds.tsv").read_text().splitlines()
    assert len(rows) == 6  # failures are preserved, not rewritten as skipped/success
    assert sum("\tfailed\t" in row for row in rows) == 5


def test_a_v2_free_window_reset_sets_the_pool_cooldown(patrol, tmp_path):
    # A reported reset inside the short cap is honoured exactly; a farther one is not a reason
    # to stop sampling. 2026-11-10: the runner claimed 11-11 08:47 and a model answered at 20:49.
    result = _end_round(patrol, tmp_path, "patrol-recent-20261106-120000", 1,
                        "STATE=failed\nFAILURE_REASON=pool_no_response\nPOOL_RESET_AT=850\n")
    assert result.returncode == 1
    assert (tmp_path / "pool-cooldown-until").read_text().strip() == "850"

    result = _end_round(patrol, tmp_path, "patrol-recent-20261106-120004", 5,
                        "STATE=failed\nFAILURE_REASON=pool_no_response\nPOOL_RESET_AT=3921\n")
    assert result.returncode == 1
    assert (tmp_path / "pool-cooldown-until").read_text().strip() == "600"

    for n, stamp in ((2, 120001), (3, 120002)):
        result = _end_round(patrol, tmp_path, f"patrol-recent-20261106-{stamp}", n,
                            "STATE=failed\nFAILURE_REASON=pool_no_response\nPOOL_RESET_AT=7200\n")
        assert result.returncode == 1
        assert (tmp_path / "pool-cooldown-until").read_text().strip() == "600"

    result = _end_round(patrol, tmp_path, "patrol-recent-20261106-120003", 4,
                        "STATE=failed\nFAILURE_REASON=pool_no_response\nPOOL_RESET_AT=999999999999\n")
    assert result.returncode == 1
    assert (tmp_path / "pool-cooldown-until").read_text().strip() == "600"


def test_a_stale_long_cooldown_is_capped_on_startup(patrol, tmp_path):
    # A file left by the old 12h policy must not survive an upgrade as a 12h sleep.
    (tmp_path / "pool-cooldown-until").write_text("44200\n")  # now=1000: 43200s left
    script = '''source "$1"
now() { echo 1000; }
others_need_slot() { :; }
prune() { :; }
run_round() { :; }
sleep() { echo "$1" >"$STATE/slept"; kill -TERM "$$"; }
loop
'''
    result = subprocess.run(["bash", "-c", script, "test", str(SCRIPT)],
                            env=dict(patrol.env, PATROL_TOOL_DIR=str(tmp_path)),
                            capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "slept").read_text().strip() == "900"


@pytest.mark.parametrize("adopt", [False, True])
def test_cooldown_blocks_new_dispatch_but_not_adoption(patrol, tmp_path, adopt):
    (tmp_path / "pool-cooldown-until").write_text("200\n")
    (tmp_path / "rotation").write_text("money\n")
    if adopt:
        (tmp_path / "current-round").write_text("patrol-money-20261012-120000\n")
    script = '''source "$1"
now() { echo 100; }
others_need_slot() { :; }
prune() { :; }
run_round() { touch "$STATE/dispatched"; return 0; }
sleep() { echo "$1" >"$STATE/slept"; kill -TERM "$$"; }
loop
'''
    result = subprocess.run(["bash", "-c", script, "test", str(SCRIPT)],
                            env=dict(patrol.env, PATROL_TOOL_DIR=str(tmp_path)),
                            capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "dispatched").exists() == adopt
    assert (tmp_path / "slept").read_text().strip() == ("600" if adopt else "100")


# ---- graceful preemption: a round that has to give way first lands its findings --------

SESSION = "SESSION=ses_f2ba4c4e3ffe1By3CJODcDSEQj\n"
# Demand the round does not stand in the way of, so it gets a wrap-up grace: an opencode task
# waiting for a slot while the opencode slots are not all taken. With per-agent slots this is
# rare (#1841/#1851 stay as a safety valve); it keeps the grace path exercised.
DEMAND = ("opencode-task", "STATE=running\nWAITING=slot\n")
WHY = "opencode-task is waiting for an opencode run slot"


@pytest.fixture
def adopted(patrol, tmp_path):
    """An adopted round (R138) under a stub dispatch.sh that records what it was asked.

    `append` keeps the instruction and runs `on-append` (how the round reacts); `cancel`
    ends the round the way the runner does.
    """
    dispatch = tmp_path / "dispatch.sh"
    dispatch.write_text('''#!/bin/sh
echo "$1 $2" >>"$PATROL_STATE_DIR/actions"
case "$1" in
  append) cat >"$PATROL_STATE_DIR/appended"
          [ ! -f "$PATROL_STATE_DIR/on-append" ] || . "$PATROL_STATE_DIR/on-append" ;;
  cancel) printf 'STATE=cancelled\\nRC=143\\n' >"$PATROL_TASKS_DIR/$2/result.env"
          rm -f "$PATROL_STATE_DIR/active" ;;
esac
''')
    dispatch.chmod(0o755)
    (tmp_path / "round-no").write_text("138\n")
    (tmp_path / "recent-since").write_text("older\n")
    (tmp_path / "active").touch()

    def start(rid=OWN_ROUND, result="STATE=running\nSLOT=opencode-1\n" + SESSION):
        task = tmp_path / "tasks" / rid
        task.mkdir()
        (task / "meta.env").write_text("AGENT=opencode\nCREATED='2026-09-23 02:35:15'\n")
        (task / "result.env").write_text(result)
        with (tmp_path / "units").open("a") as f:
            f.write(f"agent-dispatch-{rid}.service loaded active running agent-dispatch\n")
        (tmp_path / "current-round").write_text(rid + "\n")

    def on_append(script):
        (tmp_path / "on-append").write_text(script)

    def run(held=(), **env):
        with patrol.slots(held):
            result = subprocess.run(["bash", "-c", 'source "$1"; ' + RUN_ROUND, "test", str(SCRIPT)],
                                    env=dict(patrol.env, **env), capture_output=True, text=True, timeout=20)
        actions = tmp_path / "actions"
        return result, actions.read_text() if actions.exists() else ""

    def demand():
        patrol.task(*DEMAND, agent="opencode")

    run.start, run.on_append, run.task, run.demand = start, on_append, patrol.task, demand
    return run


ROUND_ENDS = '''printf 'STATE=%s\\nOUTCOME=%s\\n' "$END_STATE" "$END_OUTCOME" >"$PATROL_TASKS_DIR/$2/result.env"
rm -f "$PATROL_STATE_DIR/active"
'''


def test_a_round_that_must_give_way_is_told_to_land_its_findings_first(adopted, tmp_path):
    # 2026-09-24: six rounds in a row were cancelled outright for queued claude/codex tasks;
    # ledger.md is rewritten only at the end, so everything a round had found went with it.
    adopted.start()
    adopted.demand()
    adopted.on_append(ROUND_ENDS)
    result, actions = adopted(END_STATE="partial", END_OUTCOME="PARTIAL")
    assert result.returncode == 0, result.stdout + result.stderr
    assert actions == f"append {OWN_ROUND}\n"
    assert "asking " + OWN_ROUND + " to wrap up within 300s: " + WHY \
        in result.stdout
    note = (tmp_path / "appended").read_text()
    for what in ("issue-format.md", f"{tmp_path}/drafts/R138-", "file_issue.sh", f"{tmp_path}/ledger.md",
                 "STATUS: PARTIAL"):
        assert what in note
    assert "\tyielded:partial/PARTIAL\t" in (tmp_path / "rounds.tsv").read_text()
    assert not (tmp_path / "current-round").exists()
    assert not (tmp_path / "yielding").exists()


def test_a_round_that_ignores_the_wrap_up_is_cancelled_when_the_grace_runs_out(adopted, tmp_path):
    adopted.start()
    adopted.demand()
    result, actions = adopted()
    assert result.returncode == 1, result.stdout + result.stderr
    assert actions == f"append {OWN_ROUND}\ncancel {OWN_ROUND}\n"
    assert "preempting " + OWN_ROUND + " after a 300s wrap-up grace: " + WHY \
        in result.stdout
    assert "\tpreempted:cancelled\t" in (tmp_path / "rounds.tsv").read_text()
    assert not (tmp_path / "yielding").exists()


def test_the_grace_is_overridable(adopted):
    adopted.start()
    adopted.demand()
    result, actions = adopted(PATROL_PREEMPT_GRACE="60")
    assert actions == f"append {OWN_ROUND}\ncancel {OWN_ROUND}\n"
    assert "after a 60s wrap-up grace" in result.stdout


@pytest.mark.parametrize("case", ["no session yet", "grace disabled", "opencode slot full",
                                  "queued behind the round's opencode lock"])
def test_the_round_is_cancelled_at_once_when_a_grace_would_cost_someone(adopted, case):
    # Without a session no step has run (nothing to land) and an append cannot interrupt the
    # attempt; when the waiter needs the very slot or lock this round holds, the grace is
    # exactly what the queued task would wait for.
    adopted.start(result="STATE=running\nSLOT=opencode-1\n" + ("SESSION=''\n" if case == "no session yet" else SESSION))
    held, env, expected = (), {}, WHY
    if case == "opencode slot full":
        adopted.demand()
        held, expected = ["slot-opencode-1"], WHY + " and all 1 are busy"
    elif case == "queued behind the round's opencode lock":
        expected = "opencode-task is queued behind the round's opencode lock"
        adopted.task("opencode-task", "STATE=queued\nWAITING=lock\n", agent="opencode")
    else:
        adopted.demand()
        if case == "grace disabled":
            env["PATROL_PREEMPT_GRACE"] = "0"
    result, actions = adopted(held=held, **env)
    assert result.returncode == 1, result.stdout + result.stderr
    assert actions == f"cancel {OWN_ROUND}\n"
    assert f"preempting {OWN_ROUND}: {expected}" in result.stdout


def test_the_grace_ends_as_soon_as_the_round_blocks_someone(adopted, tmp_path):
    # Grace first; then an opencode task queues behind the round's own lock — from that
    # poll on the round is in its way.
    adopted.start()
    adopted.demand()
    adopted.on_append(f'''mkdir "$PATROL_TASKS_DIR/opencode-late"
printf 'AGENT=opencode\\n' >"$PATROL_TASKS_DIR/opencode-late/meta.env"
printf 'STATE=queued\\nWAITING=lock\\n' >"$PATROL_TASKS_DIR/opencode-late/result.env"
echo "agent-dispatch-opencode-late.service loaded active running x" >>"{tmp_path}/units"
''')
    result, actions = adopted()
    assert actions == f"append {OWN_ROUND}\ncancel {OWN_ROUND}\n"
    assert f"preempting {OWN_ROUND} after a 30s wrap-up grace: opencode-late is queued behind the round's opencode lock" \
        in result.stdout


def test_an_adopted_round_already_wrapping_up_is_not_told_twice(adopted, tmp_path):
    # The supervisor restarted mid-grace (e.g. an install): the grace keeps its start time.
    adopted.start()
    adopted.demand()
    (tmp_path / "yielding").write_text(f"{OWN_ROUND} -180\n")
    result, actions = adopted()
    assert actions == f"cancel {OWN_ROUND}\n"
    assert "after a 300s wrap-up grace" in result.stdout


def test_a_recent_round_cut_short_does_not_advance_the_review_cursor(adopted, tmp_path):
    rid = "patrol-recent-20260923-023515"
    adopted.start(rid=rid)
    adopted.demand()
    adopted.on_append(ROUND_ENDS)
    result, actions = adopted(END_STATE="ok", END_OUTCOME="DONE")
    assert result.returncode == 0, result.stdout + result.stderr
    assert actions == f"append {rid}\n"
    assert (tmp_path / "recent-since").read_text() == "older\n"


def test_the_prompts_head_line_is_cut_by_characters_not_bytes(tmp_path):
    """#2168's subject put byte 80 inside a Chinese character: `cut -c1-80` (bytes) left
    invalid UTF-8 in P_HEAD, render() raised UnicodeEncodeError and every dispatch failed."""
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "core.abbrev", "9"], check=True)  # live's hash width
    subject = "feat(dsh): /dispatch-list 改为任务芯片面板的文本版，复用 dsh 插件代码 (#2168)"
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                    "--allow-empty", "-m", subject], check=True)
    # Explicit bytes reproduce the historical failure even when newer cut -c
    # supports multibyte characters under the runner locale.
    old = subprocess.run(["bash", "-c", "git -C \"$1\" log -1 --format='%h %s' | cut -b1-80", "test", str(repo)],
                         capture_output=True, timeout=10).stdout
    with pytest.raises(UnicodeDecodeError):  # the old cut really splits a character on this subject
        old.decode("utf-8")
    out = subprocess.run(["bash", "-c", 'source "$1"; head_line "$2"', "test", str(SCRIPT), str(repo)],
                         capture_output=True, timeout=10)
    assert out.returncode == 0, out.stderr
    line = out.stdout.decode("utf-8")  # strict: raises on a split character
    assert line.split(" ", 1)[1].startswith("feat(dsh): /dispatch-list 改为任务芯片面板")


def test_a_file_a_round_rewrote_does_not_block_the_next_refresh(tmp_path):
    """R345 re-ran the quote modules inside the worktree and rewrote the tracked portfolio.json;
    `git checkout` then refused to move, and every refresh failed silently for five hours."""
    git = lambda *a, cwd=tmp_path: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                                  cwd=cwd, check=True, capture_output=True, text=True)
    git("init", "-q", "--bare", "-b", "master", "origin.git")
    git("clone", "-q", "origin.git", "wt")
    wt = tmp_path / "wt"
    (wt / "portfolio.json").write_text('{"v": 1}\n')
    git("add", "portfolio.json", cwd=wt)
    git("commit", "-qm", "one", cwd=wt)
    git("push", "-q", "origin", "HEAD:master", cwd=wt)
    (wt / "portfolio.json").write_text('{"v": "a round rewrote me"}\n')  # the stray write
    out = subprocess.run(["bash", "-c", 'source "$1"; WT="$2"; prepare_worktree', "test", str(SCRIPT), str(wt)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stdout + out.stderr
    assert (wt / "portfolio.json").read_text() == '{"v": 1}\n'
    assert "discarding a round's tracked changes: portfolio.json" in out.stdout


def test_patrol_health_and_safe_failure_reason(patrol, tmp_path):
    (tmp_path / "rounds.tsv").write_text("2026-01-01 00:00:00\tR1\tx\ty\tok/DONE\t5s\n"
                                        "2026-01-02 00:00:00\tR2\tx\ty\tfailed\t3s\n")
    (tmp_path / "consecutive-failures").write_text("7\n")
    result = subprocess.run(["bash", "-c", 'source "$1"; patrol_health; dispatch_reason "catalog/price sources secret"',
                             "test", str(SCRIPT)], env=patrol.env, capture_output=True, text=True, check=True)
    assert "health=degraded last_success=2026-01-01 00:00:00 R1 consecutive_failures=7" in result.stdout
    assert "catalog_or_price_unavailable" in result.stdout and "secret" not in result.stdout


def test_review_prompt_preserves_read_only_scope_and_published_data_provenance():
    assets = SCRIPT.parent / "clawock-patrol"
    prompt = (assets / "round-prompt.md").read_text()
    for rule in ("改仓库文件", "修改运行产物", "开 PR", "合并", "刷新部署", "重启服务",
                 "git show <SHA>:assets/data/", "generated_at", "实际可见窗口"):
        assert rule in prompt
    money = next(line for line in (assets / "axes.tsv").read_text().splitlines() if line.startswith("money\t"))
    assert "origin/data-plane" in money and "session_date" in money


def test_prepare_worktree_fetches_origin_data_plane(tmp_path):
    git = lambda *a, cwd=tmp_path: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                                  cwd=cwd, check=True, capture_output=True, text=True)
    git("init", "-q", "--bare", "-b", "master", "origin.git")
    git("clone", "-q", "origin.git", "publisher")
    pub = tmp_path / "publisher"
    (pub / "README.md").write_text("v1\n")
    git("add", "README.md", cwd=pub)
    git("commit", "-qm", "init", cwd=pub)
    git("push", "-q", "origin", "HEAD:master", cwd=pub)
    git("checkout", "-q", "--orphan", "data-plane", cwd=pub)
    git("rm", "-rfq", ".", cwd=pub)
    (pub / "dashboard.json").write_text('{"gen": 1}\n')
    git("add", "dashboard.json", cwd=pub)
    git("commit", "-qm", "dp1", cwd=pub)
    git("push", "-q", "origin", "HEAD:data-plane", cwd=pub)

    git("clone", "-q", "origin.git", "wt")
    wt = tmp_path / "wt"
    # Advance data-plane on origin after wt was cloned.
    (pub / "dashboard.json").write_text('{"gen": 2}\n')
    git("add", "dashboard.json", cwd=pub)
    git("commit", "-qm", "dp2", cwd=pub)
    git("push", "-q", "origin", "HEAD:data-plane", cwd=pub)
    expected_sha = git("rev-parse", "HEAD", cwd=pub).stdout.strip()

    def prompt():
        out = subprocess.run(
            ["bash", "-c", 'source "$1"; WT="$2"; prepare_worktree && render', "test", str(SCRIPT), str(wt)],
            env=dict(os.environ, PATROL_STATE_DIR=str(tmp_path), PATROL_TOOL_DIR=str(SCRIPT.parent / "clawock-patrol")),
            capture_output=True, text=True, timeout=30, check=True)
        return out.stdout.split("## 场地与禁止项", 1)[1]

    # A missing remote branch leaves a perfectly resolvable stale ref behind.
    stale = git("rev-parse", "origin/data-plane", cwd=wt).stdout.strip()
    git("push", "-q", "origin", ":data-plane", cwd=pub)
    warning = prompt()
    assert "data-plane 版本未确认" in warning and "不得" in warning
    assert git("rev-parse", "origin/data-plane", cwd=wt).stdout.strip() == stale
    git("push", "-q", "origin", "HEAD:data-plane", cwd=pub)
    recovered = prompt()
    assert "版本未确认" not in recovered and expected_sha in recovered
    assert git("rev-parse", "origin/data-plane", cwd=wt).stdout.strip() == expected_sha


def test_yielded_round_does_not_increment_consecutive_failures(patrol, tmp_path):
    (tmp_path / "consecutive-failures").write_text("2\n")
    (tmp_path / "dispatch" / "probe-free-candidates.py").write_text("raise SystemExit(0)\n")
    script = '''
source "$1"
audit_free_pool() { :; }
pool_cooldown_remaining() { echo 0; }
others_need_slot() { :; }
notify() { :; }
run_round() { ROUND_YIELDED=1; return 0; }
prune() { exit 0; }
loop
'''
    result = subprocess.run(["bash", "-c", script, "test", str(SCRIPT)],
                            env=patrol.env, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "consecutive-failures").read_text().strip() == "2"


@pytest.mark.parametrize("fail_first", [False, True])
def test_recent_round_captures_missing_cursor_gap_before_writing_recent_since(adopted, tmp_path, fail_first):
    (tmp_path / "recent-since").unlink(missing_ok=True)
    (tmp_path / "rounds.tsv").write_text(
        "2026-12-08 11:22:09\tR2978\trecent\tpatrol-recent-20261208-111907\tok/DONE\t183s\n"
    )
    rid = "patrol-recent-20261231-132910"
    adopted.start(rid=rid, result="STATE=ok\nOUTCOME=DONE\n")
    # Adopted round finishes immediately without yielding.
    (tmp_path / "active").unlink(missing_ok=True)
    (tmp_path / "tasks" / rid / "meta.env").write_text("AGENT=opencode\nCREATED='2026-12-31 13:29:11'\n")
    if fail_first:
        result, actions = adopted(PATROL_TOOL_DIR=str(tmp_path / "missing"))
        assert result.returncode != 0 and "recent-backlog capture failed" in result.stdout
        assert not actions and not (tmp_path / "recent-since").exists()
        assert (tmp_path / "current-round").read_text().strip() == rid
        assert rid not in (tmp_path / "rounds.tsv").read_text()
    result, _ = adopted(PATROL_TOOL_DIR=str(SCRIPT.parent / "clawock-patrol"))
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "recent-since").read_text().strip() == "2026-12-31 13:29:11"
    backlog = (tmp_path / "recent-backlog.tsv").read_text()
    assert "2026-12-08 11:19:07\t2026-12-28 13:29:11" in backlog


def test_missing_batch_receipts_downgrade_done_once(adopted, tmp_path):
    import json
    import hashlib

    rid = "patrol-recent-20261231-132910"
    adopted.start(rid=rid, result="STATE=ok\nOUTCOME=DONE\n")
    (tmp_path / "active").unlink()
    start, end = "2026-12-01 00:00:00", "2026-12-20 00:00:00"
    (tmp_path / "recent-backlog.tsv").write_text(f"{start}\t{end}\tgap\n")
    key = hashlib.sha256(f"{start}\t{end}".encode()).hexdigest()[:20]
    batch = ["a" * 40]
    plan = dict(start=start, end=end, head="b" * 40, batch=batch)
    (tmp_path / "recent-plan-138.json").write_text(json.dumps(plan))
    manifest = tmp_path / f"recent-review-{key}.json"
    manifest.write_text(json.dumps(dict(commits=batch, receipts={}, rounds={}, stalls=0)))
    for _ in range(2):
        (tmp_path / "current-round").write_text(rid)
        result, _ = adopted(PATROL_TOOL_DIR=str(SCRIPT.parent / "clawock-patrol"))
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "recent-since").read_text() == "older\n"
        assert json.loads(manifest.read_text())["stalls"] == 1
        rows = (tmp_path / "rounds.tsv").read_text().splitlines()
        assert len(rows) == 1 and "partial/PARTIAL" in rows[0]


def test_repeated_timeout_adoption_spends_one_retry(adopted, tmp_path):
    adopted.start(result="STATE=timeout\n")
    (tmp_path / "active").unlink()
    for _ in range(2):
        (tmp_path / "current-round").write_text(OWN_ROUND)
        adopted()
        assert (tmp_path / "rotation-hold").read_text().splitlines() == ["1 render 1", OWN_ROUND]
        assert len((tmp_path / "rounds.tsv").read_text().splitlines()) == 1
        assert not (tmp_path / "current-round").exists()


def test_plan_failure_alert_once_across_restarts(patrol, tmp_path):
    script = '''
source "$1"
notify() { echo "$1" >>"$STATE/alerts"; }
record_plan_failure 123
'''
    for attempt in range(1, 4):
        subprocess.run(["bash", "-c", script, "test", str(SCRIPT)], env=patrol.env, check=True, timeout=5)
        assert (tmp_path / "recent-plan-failures").read_text().strip() == str(attempt)
        assert (tmp_path / "alerts").exists() == (attempt >= 2)
    assert (tmp_path / "alerts").read_text().count("R123") == 1


def test_admission_outage_and_recovery(patrol, tmp_path):
    (tmp_path / "rotation").write_text("recent\n")
    (tmp_path / "dispatch/probe-free-candidates.py").write_text(
        'import pathlib,sys; pathlib.Path(sys.argv[2]).with_name("probed").touch()')
    script = '''
source "$1"
audit_free_pool() { ADMISSION_RETRY=901; [ -e "$STATE/recovered" ]; }
others_need_slot() { :; }
notify() { :; }
run_round() { echo dispatched; exit 0; }
sleep() { echo "slept $1"; test ! -e "$STATE/probed" || echo premature; touch "$STATE/recovered"; }
loop
'''
    result = subprocess.run(["bash", "-c", script, "test", str(SCRIPT)],
                            env=dict(patrol.env, PATROL_TOOL_DIR=str(tmp_path)),
                            capture_output=True, text=True, timeout=5, check=True)
    assert "admission_unavailable" in result.stdout and "premature" not in result.stdout
    assert "slept 901" in result.stdout and "dispatched" in result.stdout
    assert (tmp_path / "probed").exists()


def test_capacity_and_receipt_alerts_are_independent(patrol, tmp_path):
    script = '''
source "$1"
notify() { echo "$1"; }
now() { echo "$clock"; }
clock=10
for i in {1..6}; do record_health plan ""; done
for i in {1..47}; do record_health capacity "r$i"; clock=$((clock + 900)); done
record_health receipt a
record_health receipt a
# Intervening non-recent rounds must not reset the recent receipt-failure streak.
record_health success logic1
record_health capacity cap1
record_health receipt b
record_health receipt c
record_health admission adm1
record_health admission adm2
echo "reason=$(dispatch_reason admission_unavailable)"
'''
    result = subprocess.run(["bash", "-c", script, "test", str(SCRIPT)],
                            env=patrol.env, capture_output=True, text=True, timeout=5, check=True)
    assert result.stdout.count("免费池不可用") == 12
    assert "连续 2 次" in result.stdout and "持续 660 分钟" in result.stdout
    assert result.stdout.count("回执缺失") == 1
    assert result.stdout.count("免费准入异常") == 1
    assert "reason=admission_unavailable" in result.stdout


def test_admission_failure_records_separate_category_and_retry(patrol, tmp_path):
    (tmp_path / "rotation").write_text("recent\n")
    script = '''
source "$1"
now() { echo 10000; }
audit_free_pool() { ADMISSION_RETRY=901; return 1; }
notify() { :; }
prune() { :; }
sleep() { echo "SLEPT $1"; }
log() { echo "$*"; if [[ $* == "next round in"* ]]; then exit 0; fi; }
loop
'''
    result = subprocess.run(["bash", "-c", script, "test", str(SCRIPT)],
                            env=dict(patrol.env, PATROL_TOOL_DIR=str(tmp_path)),
                            capture_output=True, text=True, timeout=5, check=True)
    assert "admission_unavailable" in result.stdout
    assert "category=admission streak=1" in result.stdout
    assert "next round in 901s" in result.stdout


@pytest.mark.parametrize("terminal,elapsed", [(True, 10), (False, 30)])
def test_terminal_marker_wakes_monitor_but_waits_for_unit(adopted, patrol, tmp_path, terminal, elapsed):
    adopted.start(result="STATE=failed\nFINISHED_EPOCH=" + ("123" if terminal else "") + "\n")
    script = RUN_ROUND.replace(
        'clock=$((clock + $1));', 'clock=$((clock + $1)); if ((clock >= 10)); then rm -f "$STATE/active"; fi;')
    result = subprocess.run(["bash", "-c", 'source "$1"; ' + script + 'echo "elapsed=$clock"',
                             "test", str(SCRIPT)], env=patrol.env, capture_output=True, text=True, timeout=5)
    assert f"elapsed={elapsed}" in result.stdout
    assert len((tmp_path / "rounds.tsv").read_text().splitlines()) == 1


def test_backlog_borrows_only_repeated_slots_and_restores_rotation(patrol, tmp_path):
    env = dict(patrol.env, PATROL_TOOL_DIR=str(SCRIPT.parent / "clawock-patrol"))
    env.pop("PATROL_ROTATION", None)

    def cycle():
        return subprocess.check_output(
            ["bash", "-c", 'source "$1"; for i in {1..44}; do rotation_axis "$i"; done',
             "test", str(SCRIPT)], env=env, text=True, timeout=5).splitlines()

    base = cycle()
    backlog = tmp_path / "recent-backlog.tsv"
    backlog.write_text("start\tend\treason\n")
    boosted = cycle()
    assert base.count("recent") == 10 and boosted.count("recent") == 13
    assert set(base) == set(boosted)
    assert min(boosted.count(axis) for axis in ("money", "logic", "automation")) >= 6
    backlog.write_text("")
    assert cycle() == base
