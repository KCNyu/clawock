"""ops/host/install_agent_dispatch.sh: the versioned runner reaches /root/tools/agent-dispatch
only through it, and what stays on the host never travels with it."""
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "ops/host/install_agent_dispatch.sh"
SRC = ROOT / "ops/host/agent-dispatch"
LIMITS = ("MAX_RUNNING_CLAUDE=1\nMAX_RUNNING_CODEX=1\nMAX_RUNNING_OPENCODE=1\nMAX_RUNNING_DSH=1\nMAX_RUNNING_AGY=1\nMAX_RUNNING_MCODE=1\n"
          "PATROL_MIN_AVAILABLE_KB=1\nPATROL_MAX_MEMORY_FULL_AVG60=10\nQUEUE_FAIR_WAIT_SEC=14400\n")


def manifest():
    out = subprocess.run(
        ["bash", "-c", 'eval "$(sed -n "/^FILES=(/,/^)/p" "$1")"; printf "%s\\n" "${FILES[@]}"', "_",
         str(INSTALL)], capture_output=True, text=True, check=True).stdout
    return sorted(out.split())


def run(dest, *args):
    env = {**os.environ, "AGENT_DISPATCH_DIR": str(dest)}
    return subprocess.run(["bash", str(INSTALL), *args], env=env, capture_output=True, text=True,
                          timeout=60)


def test_the_manifest_is_every_shipped_file_and_nothing_host_local():
    shipped = sorted(str(p.relative_to(SRC)) for p in SRC.rglob("*")
                     if p.is_file() and "__pycache__" not in p.parts)
    assert manifest() == shipped
    for name in shipped:
        assert name not in ("notify.env", "limits.env") and not name.endswith(".before-update"), name
    # The ops entry has its own installer and stays where it is.
    assert "task_queue_ops.py" not in shipped and "model_prices.json" not in shipped


def test_install_check_and_rollback(tmp_path):
    dest = tmp_path / "agent-dispatch"
    dest.mkdir()
    # No host policy yet: nothing is installed.
    r = run(dest)
    assert r.returncode == 1 and "limits.env" in r.stderr
    assert not (dest / "run-agent.sh").exists()

    (dest / "limits.env").write_text(LIMITS)
    (dest / "run-agent.sh").write_text("#!/usr/bin/env bash\nold\n")
    (dest / "dispatch.sh.before-update").write_text("from an older hand edit\n")
    (dest / "notify.env").write_text("NOTIFY_TARGET=keep-me\n")
    assert run(dest, "--check").returncode == 1
    before = (dest / "run-agent.sh").stat().st_ino

    r = run(dest)
    assert r.returncode == 0, r.stderr
    for name in manifest():
        assert (dest / name).read_bytes() == (SRC / name).read_bytes(), name
    assert os.access(dest / "run-agent.sh", os.X_OK)
    assert not os.access(dest / "templates/review.md", os.X_OK)
    # Replaced by rename, so a running runner keeps reading the file it opened.
    assert (dest / "run-agent.sh").stat().st_ino != before
    assert (dest / "run-agent.sh.before-update").read_text() == "#!/usr/bin/env bash\nold\n"
    assert (dest / "limits.env").read_text() == LIMITS
    assert (dest / "notify.env").read_text() == "NOTIFY_TARGET=keep-me\n"
    assert run(dest, "--check").returncode == 0
    assert "already installed" in run(dest).stdout

    # Rollback undoes that install only: the replaced runner comes back, the files it created go,
    # and an unrelated older .before-update is not resurrected.
    r = run(dest, "--rollback")
    assert r.returncode == 0, r.stderr
    assert (dest / "run-agent.sh").read_text() == "#!/usr/bin/env bash\nold\n"
    assert not (dest / "dispatch.sh").exists()
    assert (dest / "limits.env").read_text() == LIMITS
    assert "nothing to roll back" in run(dest, "--rollback").stdout


def test_check_names_a_limits_key_the_host_lacks(tmp_path):
    dest = tmp_path / "agent-dispatch"
    dest.mkdir()
    (dest / "limits.env").write_text(LIMITS)
    assert run(dest).returncode == 0
    (dest / "limits.env").write_text(LIMITS.replace("QUEUE_FAIR_WAIT_SEC=14400\n", ""))
    r = run(dest, "--check")
    assert r.returncode == 3 and "QUEUE_FAIR_WAIT_SEC" in r.stderr
    assert run(dest, "--check-files").returncode == 0


def test_the_tracked_free_pool_passes_its_own_dispatch_check_and_dropped_models_cannot_return(tmp_path):
    """The host pool was once restored from stale repository bytes (2026-10-10). The repository
    copy is now the pool that runs, and the dispatch-time check refuses the models it dropped."""
    import importlib.util
    src = Path(__file__).resolve().parents[1] / "ops" / "host" / "agent-dispatch"
    spec = importlib.util.spec_from_file_location("check_free_pool", src / "check-free-pool.py")
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    pool = checker.check(src / "opencode-fallback-models")
    assert pool and pool[0] == "opencode/mimo-v2.6-flash-free" and not set(pool) & checker.RETIRED
    # 2026-11-06: these seeds left the v2 catalog; the pool keeps only models the audit can verify.
    assert not {"opencode/space-bunny-free", "opencode/cat-jam-free", "opencode/step-5-preview-free",
                "opencode/longcat-2.5-preview-free", "opencode/muse-spark-1.3-contributor-free"} & set(pool)
    for bad in ("opencode/nemotron-3.5-lightning-free", "opencode/exo-free", "opencode-go/some-paid-model"):
        stale = tmp_path / "pool"
        stale.write_text("\n".join(pool + [bad]) + "\n")
        try:
            checker.check(stale)
        except ValueError:
            continue
        raise AssertionError(f"{bad} was accepted")


def test_clawock_dsh_readme_lists_every_required_limits_key(tmp_path):
    import re

    match = re.search(r"(?m)^LIMIT_KEYS=\(([^)]+)\)", INSTALL.read_text())
    assert match is not None
    required = match.group(1).split()
    readme = (ROOT / "examples/dsh/packages/clawock-dsh/README.md").read_text()
    blocks = re.findall(r"`limits\.env`\s*\(([^)]+)\)", readme)
    assert len(blocks) == 2
    for block in blocks:
        listed = re.findall(r"`([A-Z0-9_]+)`", block)
        assert set(listed) == set(required)
    dest = tmp_path / "agent-dispatch"
    dest.mkdir()
    (dest / "limits.env").write_text("".join(f"{k}=1\n" for k in re.findall(r"`([A-Z0-9_]+)`", blocks[0])))
    r = run(dest)
    assert r.returncode == 0, r.stderr


def test_dispatch_contract_and_readme_name_repo_source_of_truth():
    dispatch_text = (SRC / "dispatch.sh").read_text(encoding="utf-8")
    assert "仓库真源与安装副本" in dispatch_text
    assert "/root/tools/agent-dispatch/" in dispatch_text
    assert "ops/host/" in dispatch_text
    assert "refresh_live.sh" in dispatch_text
    readme_head = "\n".join((SRC / "README.md").read_text(encoding="utf-8").splitlines()[:20])
    assert "Source of truth:" in readme_head and "ops/host/agent-dispatch/" in readme_head
