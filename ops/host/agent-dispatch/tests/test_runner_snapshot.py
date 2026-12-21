"""Regression test for the per-task runner snapshot (2026-12-19 incident).

A task edited /root/tools/agent-dispatch/run-agent.sh in place while other tasks were running,
one of them waiting out a quota reset. bash reads its script incrementally by byte offset from
the opened inode, so those tasks read shifted bytes after the edit, hit a syntax error before
finish(), sent no end notice and were reaped as failed/runner_gone. dispatch.sh now copies
run-agent.sh to <task>/runner.sh and the systemd unit runs that read-only snapshot for the
whole task.
"""
from __future__ import annotations

import hashlib
import os
import shlex
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_BIN = ROOT / "tests" / "bin"
LIMITS = (
    "MAX_RUNNING_CLAUDE=1\n"
    "MAX_RUNNING_CODEX=1\n"
    "MAX_RUNNING_OPENCODE=1\n"
    "MAX_RUNNING_DSH=1\n"
    "MAX_RUNNING_AGY=1\n"
    "MAX_RUNNING_MCODE=1\n"
    "MAX_RUNNING=6\n"
    "PATROL_MIN_AVAILABLE_KB=1\n"
    "PATROL_MAX_MEMORY_FULL_AVG60=10\n"
    "QUEUE_FAIR_WAIT_SEC=14400\n"
)


def read_env(path: Path) -> dict:
    values = {}
    if not path.exists():
        return values
    for line in path.read_text().splitlines():
        if "=" not in line:
            continue
        key, raw = line.split("=", 1)
        parts = shlex.split(raw) if raw else [""]
        values[key] = parts[0] if parts else ""
    return values


def notify_src() -> str | None:
    configured = os.environ.get("AGENT_DISPATCH_NOTIFY_SRC")
    if configured:
        return configured
    candidates = [Path.cwd() / "src"]
    if len(ROOT.parents) >= 3:
        candidates.append(ROOT.parents[2] / "src")
    for candidate in candidates:
        if (candidate / "clawock").is_dir():
            return str(candidate)
    return None


class RunnerSnapshotTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = Path(self._tmp.name)
        self.tools = self.work / "tools"
        self.tools.mkdir()
        for name in (
            "run-agent.sh", "dispatch.sh", "mandate.py", "resolve-model.py",
            "wake-session.py", "receipt.py", "dispatch_json.py", "agy-stream.py",
            "select-free-models.py", "resource-pressure.sh",
        ):
            destination = self.tools / name
            destination.write_bytes((ROOT / name).read_bytes())
            destination.chmod((ROOT / name).stat().st_mode & 0o777)
        (self.tools / "limits.env").write_text(LIMITS)
        runner = self.tools / "run-agent.sh"
        text = runner.read_text()
        text = text.replace("/root/tools/agent-dispatch/limits.env", str(self.tools / "limits.env"))
        text = text.replace(
            "/root/tools/agent-dispatch/resource-pressure.sh",
            str(self.tools / "resource-pressure.sh"),
        )
        runner.write_text(text)

        self.base = self.work / "tasks"
        self.base.mkdir()
        self.fake = self.work / "fake"
        self.fake.mkdir()
        self.codex_home = self.work / "codex"
        self.codex_home.mkdir()
        (self.codex_home / "models_cache.json").write_text(
            '{"models":[{"slug":"gpt-6.1-astra"},{"slug":"gpt-6.1-sol"}]}\n'
        )
        self.locks = self.work / "locks"
        self.locks.mkdir()
        self.claude = self.work / "claude"
        self.claude.mkdir()
        self.gateway_home = self.work / "gateway-home"
        self.gateway_home.mkdir()
        (self.gateway_home / ("openclaw" + ".json")).write_text('{"gateway":{"mode":"remote"}}\n')
        self.notify_env = self.work / "notify.env"
        self.notify_env.write_text(
            "NOTIFY_CHANNEL=test\nNOTIFY_TARGET=test\n"
            "TELEGRAM_CHANNEL=tg-test\nTELEGRAM_TARGET=tg-target\n"
        )
        self.bin = self.work / "bin"
        self.bin.mkdir()
        systemd_run = self.bin / "systemd-run"
        systemd_run.write_text(
            "#!/usr/bin/env bash\n"
            'printf "%s\\n" "$*" >>"$FAKE_DIR/systemd-run.calls"\n'
            "exit 0\n"
        )
        systemd_run.chmod(0o755)

    def clean_env(self) -> dict:
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("AGENT_DISPATCH_") and key not in (
                "OPENCLAW_MCP_SESSION_KEY", "DISPATCH_WRAPPED",
            )
        }
        env.update(
            {
                "FAKE_DIR": str(self.fake),
                "CODEX_HOME": str(self.codex_home),
                "CLAUDE_CONFIG_DIR": str(self.claude),
                "AGENT_DISPATCH_BASE": str(self.base),
                "AGENT_DISPATCH_LOCKDIR": str(self.locks),
                "AGENT_DISPATCH_TASKS_DIR": str(self.base),
                "AGENT_DISPATCH_NOTIFY_CONF": str(self.notify_env),
                "AGENT_DISPATCH_QUOTA_CMD": "true",
                "AGENT_DISPATCH_OPS": str(self.work / "no-ops.py"),
                "AGENT_DISPATCH_QUEUE_POLL_SEC": "1",
                "AGENT_DISPATCH_POLL_SEC": "1",
                "MEMORY_RECALL_SCRIPT": "/nonexistent",
                "MEMORY_INTAKE_SCRIPT": "/nonexistent",
                "CLAWOCK_OPENCLAW_BIN": str(SRC_BIN / "openclaw"),
                "CLAWOCK_OPENCLAW_HOME": str(self.gateway_home),
                "MIN_RUN_SEC": "5",
                "RETRY_WAIT": "1",
            }
        )
        src = notify_src()
        if src:
            env["AGENT_DISPATCH_NOTIFY_SRC"] = src
        return env

    def dispatch(self, env: dict, *options: str) -> tuple[Path, Path]:
        dispatched = subprocess.run(
            [
                "bash", str(self.tools / "dispatch.sh"), "codex",
                "--name", "runner-snapshot-regression",
                "--notify", "weixin",
                "--origin-session", "none",
                "--quota-resumes", "2", *options,
            ],
            input="snapshot regression task\n",
            text=True,
            capture_output=True,
            env={**env, "PATH": f"{self.bin}:{env.get('PATH', '/usr/bin:/bin')}"},
            timeout=30,
        )
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        task_ids = [line.split(" ", 1)[1] for line in dispatched.stdout.splitlines()
                    if line.startswith("dispatched ")]
        self.assertEqual(len(task_ids), 1, dispatched.stdout)
        task = self.base / task_ids[0]
        self.assertTrue((task / "meta.env").is_file())
        return task, task / "runner.sh"

    def test_follow_up_is_an_explicit_dispatch_option(self):
        task, _ = self.dispatch(self.clean_env(), "--wake-follow-up")
        self.assertEqual(read_env(task / "meta.env")["WAKE_FOLLOW_UP"], "1")

    def test_dispatch_runs_a_read_only_per_task_snapshot(self):
        env = self.clean_env()
        task, snapshot = self.dispatch(env)
        runner = self.tools / "run-agent.sh"
        self.assertTrue(snapshot.is_file())
        self.assertEqual(snapshot.read_bytes(), runner.read_bytes())
        self.assertNotEqual(snapshot.stat().st_ino, runner.stat().st_ino)
        self.assertFalse(snapshot.stat().st_mode & 0o222, "snapshot must not be writable")
        self.assertTrue(snapshot.stat().st_mode & 0o111, "snapshot must be executable")

        meta = read_env(task / "meta.env")
        self.assertEqual(meta["WAKE_FOLLOW_UP"], "0")
        self.assertEqual(meta["RUNNER_HELPER_DIR"], str(self.tools))
        self.assertEqual(meta["RUNNER_SNAPSHOT"], str(snapshot))
        self.assertEqual(meta["RUNNER_SHA256"], hashlib.sha256(snapshot.read_bytes()).hexdigest())

        calls = (self.fake / "systemd-run.calls").read_text().splitlines()
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].endswith(f"{snapshot} {task}"), calls[0])
        policy = "dispatch-" + hashlib.sha256(
            (self.tools / "dispatch.sh").read_bytes() + snapshot.read_bytes()
        ).hexdigest()[:12]
        self.assertEqual(meta["MANDATE_POLICY_VERSION"], policy)

    def test_task_survives_in_place_runner_update_during_quota_wait(self):
        env = self.clean_env()
        task, snapshot = self.dispatch(env)
        runner = self.tools / "run-agent.sh"
        original_inode = runner.stat().st_ino
        original_snapshot = snapshot.read_bytes()
        (self.fake / "codex.mode").write_text("quota-then-ok\n")
        runner_env = {
            **env,
            "PATH": f"{SRC_BIN}:{env.get('PATH', '/usr/bin:/bin')}",
            "AGENT_DISPATCH_PATH_PREFIX": str(SRC_BIN),
            "FAKE_RESET_SEC": "4",
            "QUOTA_WAKE_PAD_SEC": "0",
        }
        out = (self.work / "runner.out").open("w")
        self.addCleanup(out.close)
        proc = subprocess.Popen(
            [str(snapshot), str(task)],
            env=runner_env,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        def kill():
            if proc.poll() is None:
                os.killpg(proc.pid, 9)
                proc.wait(timeout=5)

        self.addCleanup(kill)
        log = task / "run.log"
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if log.exists() and "released the codex lock for the quota wait" in log.read_text(errors="replace"):
                break
            if proc.poll() is not None:
                out.flush()
                self.fail(
                    f"runner exited early rc={proc.returncode}: "
                    + ((task / "run.log").read_text(errors="replace") if log.exists()
                       else (self.work / "runner.out").read_text(errors="replace"))
                )
            time.sleep(0.05)
        else:
            self.fail("task never reached its quota wait: " + (task / "run.log").read_text(errors="replace"))

        # Overwrite the installed runner in place (truncate the same inode), as notify-layout did
        # on 2026-12-19 while dashboard-ux-pass was waiting out its quota reset.
        shifted = (
            "#!/usr/bin/env bash\n"
            "# updated in place while the task was in its quota wait\n"
            + ("# shifted content line\n" * 20000)
            + "\n( syntax error from the updated installed runner\n"
        )
        with runner.open("r+") as handle:
            handle.seek(0)
            handle.write(shifted)
            handle.truncate()
        self.assertEqual(runner.stat().st_ino, original_inode)
        self.assertEqual(snapshot.read_bytes(), original_snapshot)

        self.assertEqual(proc.wait(timeout=25), 0, (task / "run.log").read_text(errors="replace"))
        result = read_env(task / "result.env")
        self.assertEqual((result.get("STATE"), result.get("OUTCOME")), ("ok", "DONE"))
        self.assertEqual(result.get("NOTIFY_FAILED", ""), "")
        self.assertIn("weixin", result.get("NOTIFIED", ""))
        text = (task / "run.log").read_text(errors="replace")
        self.assertNotIn("syntax error", text)
        self.assertIn("quota; sleeping until", text)
        self.assertIn("end state=ok outcome=DONE", text)
        self.assertGreaterEqual(
            (self.fake / ("openclaw" + ".sends")).read_text().count("\n"), 2,
            "quota-wait and end notices should both be delivered",
        )


if __name__ == "__main__":
    unittest.main()
