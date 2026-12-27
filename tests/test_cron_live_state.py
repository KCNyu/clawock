import importlib.util
import json
import sqlite3
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
from clawock.providers import openclaw as provider  # noqa: E402


def _make_state_db(path):
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE cron_jobs (
                store_key TEXT NOT NULL,
                job_id TEXT NOT NULL,
                job_json TEXT NOT NULL,
                state_json TEXT NOT NULL,
                sort_order INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );
            CREATE TABLE cron_run_logs (
                store_key TEXT NOT NULL,
                job_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                ts INTEGER NOT NULL,
                entry_json TEXT NOT NULL
            );
            """
        )
        job = {
            "id": "job-1",
            "name": "live job",
            "enabled": True,
            "schedule": {"kind": "cron", "expr": "0 8 * * 1-5"},
            "payload": {"model": "provider/current"},
            "state": {"lastRunStatus": "old"},
        }
        state = {"lastRunStatus": "ok", "nextRunAtMs": 2000}
        conn.execute(
            "INSERT INTO cron_jobs VALUES (?, ?, ?, ?, ?, ?)",
            ("store", "job-1", json.dumps(job), json.dumps(state), 0, 1),
        )
        for seq, ts, status in ((2, 200, "ok"), (1, 100, "error")):
            entry = {
                "jobId": "job-1",
                "ts": ts,
                "status": status,
                "action": "finished",
            }
            conn.execute(
                "INSERT INTO cron_run_logs VALUES (?, ?, ?, ?, ?)",
                ("store", "job-1", seq, ts, json.dumps(entry)),
            )


def test_runtime_paths_derive_one_external_installation():
    paths = provider.runtime_paths({
        "CLAWOCK_OPENCLAW_BIN": "/opt/openclaw/bin/openclaw",
        "CLAWOCK_OPENCLAW_HOME": "/srv/openclaw-state",
        "CLAWOCK_OPENCLAW_INSTALL_DIR": "/opt/openclaw/package",
    })

    assert paths.binary == "/opt/openclaw/bin/openclaw"
    assert paths.state_db == Path("/srv/openclaw-state/state/openclaw.sqlite")
    assert paths.sessions_dir == Path("/srv/openclaw-state/agents/main/sessions")
    assert paths.workspace == Path("/srv/openclaw-state/workspace")
    assert paths.install_dir == Path("/opt/openclaw/package")


def test_state_paths_skip_package_discovery_and_honor_overrides(monkeypatch):
    calls = []
    package = Path("/opt/package")

    def discover(binary, *, search_path):
        calls.append((binary, search_path))
        return package

    monkeypatch.setattr(provider, "_discover_install_dir", discover)
    env = {"CLAWOCK_OPENCLAW_BIN": "fixture", "PATH": "/bin"}
    assert provider.runtime_state_paths(env).install_dir is None
    assert not calls
    assert provider.runtime_paths(env).install_dir == package
    env["CLAWOCK_OPENCLAW_INSTALL_DIR"] = "/custom"
    assert provider.runtime_state_paths(env) == provider.runtime_paths(env)
    assert len(calls) == 1


def test_default_runtime_paths_follow_the_current_user_and_path(tmp_path):
    home = tmp_path / "user-home"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    binary = bin_dir / "openclaw"
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)

    paths = provider.runtime_paths({"HOME": str(home), "PATH": str(bin_dir)})

    assert paths.binary == str(binary)
    assert paths.home == home / ".openclaw"
    assert paths.install_dir is None


def test_public_provider_has_no_operator_home_literal():
    source = Path(provider.__file__).read_text()
    assert "/root/" not in source


def test_explicit_runtime_reads_its_own_sqlite(tmp_path):
    paths = provider.OpenClawPaths(
        binary="/opt/openclaw/bin/openclaw",
        home=tmp_path / "external-runtime",
        install_dir=tmp_path / "package",
    )
    paths.state_db.parent.mkdir(parents=True)
    _make_state_db(paths.state_db)

    jobs = provider.read_jobs("sqlite", paths=paths)
    runs = provider.read_runs("job-1", "sqlite", paths=paths)

    assert jobs.source == runs.source == "sqlite"
    assert jobs.entries[0]["name"] == "live job"
    assert [entry["ts"] for entry in runs.entries] == [100, 200]


def test_runtime_binary_override_reaches_read_and_write_commands(monkeypatch):
    monkeypatch.setenv("CLAWOCK_OPENCLAW_BIN", "/opt/openclaw/bin/openclaw")
    seen = []

    class Result:
        stdout = '{"jobs": []}'

    provider.cron_cli_json(
        ["list", "--json"], runner=lambda cmd: seen.append(cmd) or Result())
    edit = provider.build_cron_edit_argv("job-1", {"enabled": True})

    assert seen[0][0] == edit[0] == "/opt/openclaw/bin/openclaw"


def test_auto_prefers_live_sqlite_without_spawning_cli(tmp_path, monkeypatch):
    db = tmp_path / "state" / "openclaw.sqlite"
    db.parent.mkdir()
    _make_state_db(db)
    monkeypatch.setenv("CLAWOCK_OPENCLAW_HOME", str(tmp_path))
    monkeypatch.setattr(
        provider,
        "cron_cli_json",
        lambda _args: (_ for _ in ()).throw(AssertionError("CLI must not run when SQLite is readable")),
    )

    jobs = provider.read_jobs()
    runs = provider.read_runs("job-1")

    assert jobs.source == "sqlite"
    assert [job["name"] for job in jobs.entries] == ["live job"]
    assert jobs.entries[0]["payload"]["model"] == "provider/current"
    assert jobs.entries[0]["state"] == {"lastRunStatus": "ok", "nextRunAtMs": 2000}
    assert runs.source == "sqlite"
    assert [entry["ts"] for entry in runs.entries] == [100, 200]


def test_auto_falls_back_to_cli_when_sqlite_is_absent(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAWOCK_OPENCLAW_HOME", str(tmp_path))
    monkeypatch.setattr(
        provider,
        "cron_cli_json",
        lambda args: {"jobs": [{"id": "cli-1", "name": "from cli"}]}
        if args[0] == "list"
        else {"entries": [{"ts": 200, "action": "finished"}, {"ts": 100, "action": "finished"}]},
    )

    jobs = provider.read_jobs()
    runs = provider.read_runs("cli-1")

    assert jobs.source == "cli"
    assert [job["name"] for job in jobs.entries] == ["from cli"]
    assert runs.source == "cli"
    assert [entry["ts"] for entry in runs.entries] == [100, 200]


def test_explicit_sqlite_run_history_is_oldest_first(tmp_path, monkeypatch):
    db = tmp_path / "state" / "openclaw.sqlite"
    db.parent.mkdir()
    _make_state_db(db)
    monkeypatch.setenv("CLAWOCK_OPENCLAW_HOME", str(tmp_path))
    monkeypatch.setattr(
        provider,
        "cron_cli_json",
        lambda _args: (_ for _ in ()).throw(AssertionError("CLI must not run")),
    )

    entries = provider.read_runs("job-1", source="sqlite")

    assert entries.source == "sqlite"
    assert [entry["ts"] for entry in entries.entries] == [100, 200]


def test_fossil_source_is_marked_stale(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAWOCK_OPENCLAW_HOME", str(tmp_path))
    jobs_json = tmp_path / "cron" / "jobs.json"
    jobs_json.parent.mkdir()
    jobs_json.write_text(json.dumps([{"id": "old", "name": "stale"}]))
    monkeypatch.setattr(provider, "cron_cli_json", lambda _args: None)

    result = provider.read_jobs()
    assert result.entries == [{"id": "old", "name": "stale"}]
    assert result.source == "fossil"


def test_timeline_returns_nonzero_for_fossil(monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location(
        "cron_timeline_live_state", ROOT / "ops" / "host" / "cron_timeline.py"
    )
    timeline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(timeline)
    monkeypatch.setattr(
        timeline,
        "load_openclaw",
        lambda _backend: setattr(timeline, "LAST_OPENCLAW_SOURCE", "fossil") or [],
    )
    monkeypatch.setattr(sys, "argv", ["cron_timeline.py", "--source", "openclaw"])

    assert timeline.main() == 2
    assert "stale pre-6.1 fossil" in capsys.readouterr().err


def test_timeline_returns_nonzero_when_live_state_is_empty(monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location(
        "cron_timeline_empty_state", ROOT / "ops" / "host" / "cron_timeline.py"
    )
    timeline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(timeline)
    monkeypatch.setattr(
        timeline,
        "load_openclaw",
        lambda _backend: setattr(timeline, "LAST_OPENCLAW_SOURCE", "empty") or [],
    )
    monkeypatch.setattr(
        sys, "argv", ["cron_timeline.py", "--source", "openclaw", "--json"]
    )

    assert timeline.main() == 2
    assert "no live CLI/SQLite state" in capsys.readouterr().err


def test_one_name_for_the_runtime(monkeypatch):
    """`OPENCLAW_BIN` and `runtime_paths().binary` must not disagree.

    `providers.openclaw` names the runtime twice: `OPENCLAW_BIN` is a
    `shutil.which` constant computed at import, and `runtime_paths().binary`
    reads `CLAWOCK_OPENCLAW_BIN` on every call. Every production call site — the
    two `cron_cli_json`/`run_cron_job` probes and `build_cron_edit_argv` — uses
    the second. Nothing outside tests uses the first.

    They agreed on the live box and on CI by coincidence: on the box both
    resolve the same install, and on a runner with no runtime both fall back to
    the bare name. So three tests asserted argv against the constant and passed
    everywhere, right up until something set the documented override — at which
    point the constant kept answering with a path the code had not used.

    This is the assertion those three should have been making. It fails if the
    constant ever becomes load-bearing again, or if a call site stops honouring
    the override.
    """
    monkeypatch.setenv("CLAWOCK_OPENCLAW_BIN", "/opt/example/openclaw")

    seen = []

    class Result:
        stdout = '{"ok":true,"enqueued":true}'
        stderr = ""

    provider.cron_cli_json(["list", "--json"],
                           runner=lambda cmd: seen.append(cmd) or Result())
    provider.run_cron_job("job-1", runner=lambda cmd: seen.append(cmd) or Result())
    edit = provider.build_cron_edit_argv("job-1", {"enabled": True})

    used = {argv[0] for argv in seen} | {edit[0]}
    assert used == {"/opt/example/openclaw"}, (
        f"a call site ignored CLAWOCK_OPENCLAW_BIN: {sorted(used)}")
    assert provider.runtime_paths().binary == "/opt/example/openclaw"



def test_enqueue_observation_uses_the_start_time_not_the_finish_time(monkeypatch):
    monkeypatch.setattr(provider, "_sqlite_jobs",
                        lambda: [{"id": "target", "state": {"lastRunAtMs": 99}}])
    runs = [{"runAtMs": 99, "ts": 120}, {"ts": 140}]
    monkeypatch.setattr(provider, "_sqlite_runs", lambda job_id, since_ms: runs)
    assert not provider.cron_run_observed("target", 100)
    runs.append({"runAtMs": 101, "ts": 132})
    assert provider.cron_run_observed("target", 100)


def test_empty_sqlite_cron_table_falls_back_to_cli_and_reports_empty_for_explicit_sqlite(monkeypatch):
    import sqlite3
    from pathlib import Path

    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE cron_jobs (store_key TEXT, job_json TEXT, state_json TEXT, "
        "sort_order INT, job_id TEXT, updated_at INT)"
    )
    conn.execute(
        "CREATE TABLE cron_run_logs (store_key TEXT, job_id TEXT, entry_json TEXT, ts INT, seq INT)"
    )
    monkeypatch.setattr(provider, "_open_state_db", lambda paths=None: conn)

    def fake_cli(cmd=None, binary=None, **kw):
        if cmd and "runs" in cmd:
            return {"entries": [{"action": "finished", "status": "ok", "ts": 1}]}
        return {"jobs": [{"name": "daily-brief", "state": {}}]}

    monkeypatch.setattr(provider, "cron_cli_json", fake_cli)
    paths = provider.OpenClawPaths(binary="openclaw", home=Path("/nonexistent"), install_dir=None)
    auto_jobs = provider.read_jobs("auto", paths=paths)
    auto_runs = provider.read_runs("daily-brief", "auto", paths=paths)
    explicit_sqlite = provider.read_jobs("sqlite", paths=paths)
    explicit_sqlite_runs = provider.read_runs("daily-brief", "sqlite", paths=paths)
    assert auto_jobs.source == "cli" and len(auto_jobs.entries) == 1
    assert auto_runs.source == "cli" and len(auto_runs.entries) == 1
    assert explicit_sqlite.source == "empty" and explicit_sqlite.entries == []
    assert explicit_sqlite_runs.source == "empty" and explicit_sqlite_runs.entries == []
