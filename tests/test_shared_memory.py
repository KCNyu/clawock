"""ops/host/shared-memory: the coding agents' shared Markdown memory toolkit, against throwaway
stores and a throwaway HOME only (never the host's store)."""
import hashlib
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "ops/host/shared-memory"
MEMCTL = KIT / "scripts/memctl"
MEMORY_PY = KIT / "scripts/memory.py"
HOOK = KIT / "hooks/claude-hook.sh"
INSTALL = ROOT / "ops/host/install_shared_memory.sh"

# Built at runtime so the repository's own secret scan does not flag this test.
FAKE_KEY = "tp-" + "abcdefghijklmnopqrstuvwxyz0123"

TOPIC = """---
name: {slug}
description: "{desc}"
metadata:
  type: feedback
  scope: engineering
  updated: 2026-10-01
  salience: normal
  status: verified
  publish: private
  agent: test-agent
---

{body}
"""


def load_memctl():
    loader = importlib.machinery.SourceFileLoader("memctl", str(MEMCTL))
    spec = importlib.util.spec_from_loader("memctl", loader)
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode, before = True, sys.dont_write_bytecode  # no __pycache__ in the kit
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = before
    return module


def load_memory_py():
    loader = importlib.machinery.SourceFileLoader("memory_py", str(MEMORY_PY))
    spec = importlib.util.spec_from_loader("memory_py", loader)
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode, before = True, sys.dont_write_bytecode
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = before
    return module


@pytest.fixture
def kit(tmp_path):
    """A HOME with a store reached through ~/.shared-memory (Claude's home-project memory),
    a separate-memory workspace and a wiring file describing both."""
    home = tmp_path / "home"
    store = home / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(home)) / "memory"
    (store / "indexes").mkdir(parents=True)
    (store / "archive").mkdir()
    (store / "MEMORY.md").write_text(
        "# Index\n\n- `indexes/MEMORY-host.md` — host\n- `indexes/MEMORY-tools.md` — tools\n")
    (store / "indexes/MEMORY-host.md").write_text("# Host\n\n- `feedback-alpha.md` — alpha rule\n")
    (store / "indexes/MEMORY-tools.md").write_text("# Tools\n")
    (store / "indexes/redirects.tsv").write_text("# old\tnew\n")
    (store / "indexes/routes.tsv").write_text("# glob\tindex\nreference-tool-*\tindexes/MEMORY-tools.md\n*\tindexes/MEMORY-host.md\n")
    (store / "feedback-alpha.md").write_text(TOPIC.format(slug="feedback-alpha", desc="alpha rule", body="alpha body"))
    for p in store.rglob("*.md"):
        p.chmod(0o644)
    (home / ".shared-memory").symlink_to(store)
    workspace = home / ".openclaw/workspace"
    workspace.mkdir(parents=True)
    wiring = tmp_path / "wiring.json"
    wiring.write_text(json.dumps({
        "guidance": "~/.agents/AGENTS.md",
        "store_links": ["~/.shared-memory"],
        "agents": {},
        "contexts": {"coding": {"cwd": "~", "shared": True},
                     "openclaw": {"cwd": "~/.openclaw/workspace", "shared": False,
                                  "public_files": ["MEMORY.md", "DREAMS.md"]}},
        "no_inject_under": ["~/.openclaw"],
    }))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "AGENT_DISPATCH", "AI_AGENT"))}
    env.update(HOME=str(home), SHARED_MEMORY_DIR=str(home / ".shared-memory"),
               SHARED_MEMORY_STATE=str(tmp_path / "state"), SHARED_MEMORY_WIRING=str(wiring),
               MEMCTL_AGENT="test-agent")
    ns = type("Kit", (), {})()
    ns.home, ns.store, ns.workspace, ns.state, ns.env, ns.tmp = home, store, workspace, tmp_path / "state", env, tmp_path

    def run(*args, script=MEMCTL, env=None, stdin=None, cwd=None):
        return subprocess.run([sys.executable, str(script), *args], env=env or ns.env, text=True,
                              capture_output=True, input=stdin, cwd=cwd or tmp_path, timeout=60)

    def ok(*args, **kw):
        proc = run(*args, **kw)
        assert proc.returncode == 0, proc.stderr
        return proc

    def git(*args):
        return subprocess.run(["git", f"--git-dir={ns.state / 'history.git'}", *args], text=True,
                              capture_output=True).stdout

    def ledger():
        return [json.loads(line) for line in (ns.state / "ledger.jsonl").read_text().splitlines()]

    def body(text):
        f = tmp_path / f"body-{abs(hash(text))}.md"
        f.write_text(text)
        return str(f)

    ns.run, ns.ok, ns.git, ns.ledger, ns.body = run, ok, git, ledger, body
    ok("init")
    return ns


# --- history -----------------------------------------------------------------

def test_baseline_then_direct_edit_is_an_attributed_snapshot(kit):
    assert "feedback-alpha.md" in kit.git("ls-files").split()
    (kit.store / "feedback-alpha.md").write_text(TOPIC.format(slug="feedback-alpha", desc="alpha", body="edited"))
    kit.ok("snapshot", "--reason", "native edit")
    last = kit.ledger()[-1]
    assert (last["agent"], last["files"]) == ("test-agent", ["feedback-alpha.md"])
    assert kit.ok("snapshot").stdout.strip() == "nothing to commit"


def test_lock_temp_and_backup_files_stay_out_of_history(kit):
    (kit.store / ".shared-memory.lock").write_text("")
    (kit.store / ".feedback-alpha.md.tmp123").write_text("x")
    (kit.store / "feedback-alpha.md.bak-20261017").write_text("x")
    assert kit.ok("snapshot").stdout.strip() == "nothing to commit"


def test_secret_is_held_out_of_history_and_reported_once(kit):
    (kit.store / "feedback-alpha.md").write_text(
        TOPIC.format(slug="feedback-alpha", desc="a", body='"apiKey": "' + FAKE_KEY + '"'))
    assert "NOT committed" in kit.ok("snapshot").stderr
    assert FAKE_KEY[:9] not in kit.git("log", "-p")
    n = len(kit.ledger())
    kit.ok("snapshot")
    assert len(kit.ledger()) == n
    assert "audit.secret_held" in json.loads(kit.run("doctor", "--json").stdout)["warn"]


def test_deleting_a_topic_is_flagged_and_restorable(kit):
    base = kit.git("rev-parse", "HEAD").strip()
    (kit.store / "feedback-alpha.md").unlink()
    kit.ok("snapshot")
    assert kit.ledger()[-1]["md_deleted"] == ["feedback-alpha.md"]
    kit.ok("restore", "feedback-alpha", "--at", base)
    assert "alpha body" in (kit.store / "feedback-alpha.md").read_text()


def test_index_view_is_real_files_and_detects_drift(kit):
    view = kit.tmp / "vector-view"
    env = {**kit.env, "SHARED_MEMORY_VECTOR_VIEW": str(view)}
    kit.ok("index-view", script=MEMCTL, env=env)
    copied = view / "feedback-alpha.md"
    assert copied.is_file() and not copied.is_symlink()
    assert not (view / "MEMORY.md").exists()
    assert not (view / "archive").exists()
    manifest = json.loads((view / "manifest.json").read_text())
    assert manifest["count"] == 1 and manifest["topics"][0]["file"] == "feedback-alpha.md"
    kit.ok("index-view", "--check", script=MEMCTL, env=env)
    (kit.store / "feedback-alpha.md").write_text(TOPIC.format(slug="feedback-alpha", desc="changed", body="new"))
    proc = kit.run("index-view", "--check", script=MEMCTL, env=env)
    assert proc.returncode == 1 and "STALE feedback-alpha.md" in proc.stdout
    kit.ok("index-view", "--limit", "1", script=MEMCTL, env=env)


def test_index_view_refuses_to_write_inside_the_store(kit):
    proc = kit.run("index-view", "--output", str(kit.store / "view"), script=MEMCTL)
    assert proc.returncode != 0 and "outside the shared store" in proc.stderr


def test_bundle_is_a_valid_backup(kit):
    kit.ok("bundle")
    bundle = next((kit.state / "bundles").glob("history-*.bundle"))
    verify = subprocess.run(["git", f"--git-dir={kit.state / 'history.git'}", "bundle", "verify", str(bundle)],
                            capture_output=True, text=True)
    assert verify.returncode == 0, verify.stderr


def test_verify_names_each_unrecorded_direct_edit(kit):
    (kit.store / "feedback-alpha.md").write_text(TOPIC.format(slug="feedback-alpha", desc="alpha", body="direct"))
    proc = kit.run("verify")
    assert proc.returncode == 1
    assert "UNRECORDED" in proc.stdout and "feedback-alpha.md" in proc.stdout
    kit.ok("snapshot")
    # Committing the hand edit under a named agent no longer hides it: there is no memory.py
    # receipt for this content.
    proc = kit.run("verify")
    assert proc.returncode == 1 and "UNRECEIPTED" in proc.stdout and "feedback-alpha.md" in proc.stdout
    # A real memory.py write of the same file repairs it.
    kit.ok("update", "feedback-alpha", "--scope", "engineering", "--status", "verified", script=MEMORY_PY)
    assert kit.ok("verify").stdout.strip().startswith("verify: 0")


def test_verify_reports_an_unattributed_snapshot(kit):
    (kit.store / "feedback-alpha.md").write_text(TOPIC.format(slug="feedback-alpha", desc="alpha", body="timer"))
    kit.ok("snapshot", "--timer")
    entries = kit.ledger()
    assert entries[-1]["agent"] == "unattributed"
    proc = kit.run("verify")
    assert proc.returncode == 1 and "UNATTRIBUTED" in proc.stdout and "feedback-alpha.md" in proc.stdout
    proc = kit.run("verify", "--json")
    data = json.loads(proc.stdout)
    assert data["status"] == "BYPASS" and any(item["file"] == "feedback-alpha.md" for item in data["bypasses"])


# --- memory.py writes: one format owner, attributed history ---------------------

def test_memory_py_add_is_routed_and_committed_as_the_calling_agent(kit):
    env = {**kit.env, "MEMCTL_AGENT": "codex", "AGENT_DISPATCH_TASK_ID": "task-1"}
    kit.ok("add", "reference-tool-x", "--scope", "engineering", "--summary", "tool x", "--body-file", kit.body("x body"),
           script=MEMORY_PY, env=env)
    assert "reference-tool-x.md" in (kit.store / "indexes/MEMORY-tools.md").read_text()
    last = kit.ledger()[-1]
    assert (last["op"], last["agent"], last["dispatch"], last["via"]) == ("add", "codex", "task-1", "memory.py")
    assert "reference-tool-x.md" in last["files"]
    assert kit.git("log", "-1", "--format=%an").strip() == "codex"


def test_default_route_and_archive_is_recorded_as_a_move(kit):
    kit.ok("add", "feedback-beta", "--scope", "engineering", "--summary", "beta", "--body-file", kit.body("beta"), script=MEMORY_PY)
    assert "feedback-beta.md" in (kit.store / "indexes/MEMORY-host.md").read_text()
    kit.ok("archive", "--drop-hooks", "feedback-beta", script=MEMORY_PY)
    last = kit.ledger()[-1]
    assert last["op"] == "archive" and "md_deleted" not in last
    assert (kit.store / "archive/feedback-beta.md").exists()


def test_store_without_a_routing_table_routes_from_the_main_index(kit):
    (kit.store / "indexes/routes.tsv").unlink()
    kit.ok("add", "feedback-gamma", "--scope", "engineering", "--summary", "gamma", "--body-file", kit.body("g"), script=MEMORY_PY)
    assert "feedback-gamma.md" in (kit.store / "MEMORY.md").read_text()


def test_add_captures_write_time_salience_status_and_tags(kit):
    kit.ok("add", "feedback-tagged", "--scope", "engineering", "--summary", "tagged rule", "--body-file", kit.body("tagged body"),
           "--salience", "high", "--status", "verified", "--tag", "dispatch", "--tag", "review",
           script=MEMORY_PY)
    text = (kit.store / "feedback-tagged.md").read_text()
    assert "  salience: high" in text and "  status: verified" in text
    assert '  tags: "dispatch, review"' in text
    hits = kit.ok("search", "tagged", "--tag", "dispatch", "--lines", "0", script=MEMORY_PY).stdout
    assert "feedback-tagged.md" in hits
    assert kit.run("search", "tagged", "--tag", "absent", "--lines", "0", script=MEMORY_PY).returncode == 1


def test_tag_filter_is_conjunctive_and_can_browse_without_a_query(kit):
    kit.ok("add", "feedback-tag-one", "--scope", "engineering", "--summary", "one", "--body-file", kit.body("one"),
           "--tag", "dispatch", script=MEMORY_PY)
    kit.ok("add", "feedback-tag-two", "--scope", "engineering", "--summary", "two", "--body-file", kit.body("two"),
           "--tag", "dispatch", "--tag", "review", script=MEMORY_PY)
    assert "feedback-tag-one.md" in kit.ok("search", "--tag", "dispatch", script=MEMORY_PY).stdout
    assert "feedback-tag-two.md" in kit.ok("search", "--tag", "dispatch", script=MEMORY_PY).stdout
    both = kit.ok("search", "--tag", "dispatch", "--tag", "review", script=MEMORY_PY).stdout
    assert "feedback-tag-two.md" in both and "feedback-tag-one.md" not in both
    assert "feedback-tag-two.md" in kit.ok(
        "search", "two", "--tag", "dispatch", "--tag", "review", "--lines", "0", script=MEMORY_PY).stdout


def test_update_preserves_tags_and_can_change_salience(kit):
    kit.ok("add", "feedback-tagged", "--scope", "engineering", "--summary", "tagged", "--body-file", kit.body("body"),
           "--salience", "high", "--status", "verified", "--tag", "dispatch", script=MEMORY_PY)
    kit.ok("update", "feedback-tagged", "--salience", "low", "--summary", "tagged again", script=MEMORY_PY)
    text = (kit.store / "feedback-tagged.md").read_text()
    assert "  salience: low" in text and "  status: verified" in text and "  tags: dispatch" in text
    assert "tagged again" in text


def test_add_defaults_salience_to_normal(kit):
    kit.ok("add", "feedback-plain", "--scope", "engineering", "--summary", "plain", "--body-file", kit.body("plain"), script=MEMORY_PY)
    text = (kit.store / "feedback-plain.md").read_text()
    assert "  salience: normal" in text
    assert "  status: hypothesis" in text
    assert "  publish: private" in text
    assert "  agent: test-agent" in text


def test_add_can_publish_public_and_update_keeps_it(kit):
    kit.ok("add", "feedback-public", "--scope", "engineering", "--summary", "public rule", "--body-file", kit.body("public body"),
           "--publish", "public", script=MEMORY_PY)
    assert "  publish: public" in (kit.store / "feedback-public.md").read_text()
    kit.ok("update", "feedback-public", "--salience", "high", script=MEMORY_PY)
    text = (kit.store / "feedback-public.md").read_text()
    assert "  publish: public" in text and "  salience: high" in text


def test_add_refuses_a_topic_without_scope(kit):
    proc = kit.run("add", "feedback-no-scope", "--summary", "no scope", "--body-file", kit.body("x"),
                   script=MEMORY_PY)
    assert proc.returncode != 0 and "scope is required" in proc.stderr
    assert not (kit.store / "feedback-no-scope.md").exists()


def test_update_refuses_a_legacy_topic_without_scope(kit):
    (kit.store / "feedback-legacy.md").write_text(
        '---\nname: feedback-legacy\ndescription: "legacy"\nmetadata:\n  type: feedback\n'
        '  updated: 2026-10-01\n---\n\nlegacy body\n')
    proc = kit.run("update", "feedback-legacy", "--summary", "v2", script=MEMORY_PY)
    assert proc.returncode != 0 and "scope is required" in proc.stderr


def test_inject_filters_each_audience(kit):
    kit.ok("add", "feedback-investment-high", "--scope", "investment", "--salience", "high",
           "--status", "verified", "--summary", "investment high", "--body-file", kit.body("inv high"),
           script=MEMORY_PY)
    kit.ok("add", "feedback-investment-normal", "--scope", "investment", "--salience", "normal",
           "--status", "hypothesis", "--summary", "investment normal", "--body-file", kit.body("inv normal"),
           script=MEMORY_PY)
    kit.ok("add", "feedback-persona-high", "--scope", "persona", "--salience", "high",
           "--status", "verified", "--summary", "persona high", "--body-file", kit.body("persona high"),
           script=MEMORY_PY)
    kit.ok("add", "feedback-engineering-verified", "--scope", "engineering", "--status", "verified",
           "--summary", "engineering verified", "--body-file", kit.body("eng verified"), script=MEMORY_PY)
    kit.ok("add", "feedback-engineering-hypothesis", "--scope", "engineering", "--status", "hypothesis",
           "--summary", "engineering hypothesis", "--body-file", kit.body("eng hypothesis"), script=MEMORY_PY)
    direct = kit.ok("inject", "--audience", "direct", script=MEMORY_PY).stdout
    assert "## feedback-investment-high" in direct and "## feedback-persona-high" in direct
    assert "## feedback-investment-normal" not in direct
    assert "## feedback-engineering-verified" not in direct
    worker = kit.ok("inject", "--audience", "worker", script=MEMORY_PY).stdout
    assert "## feedback-engineering-verified" in worker
    assert "## feedback-engineering-hypothesis" not in worker
    assert "## feedback-investment-high" not in worker
    cron = kit.ok("inject", "--audience", "investment-cron", script=MEMORY_PY).stdout
    assert "## feedback-investment-high" in cron and "## feedback-investment-normal" in cron
    assert "## feedback-engineering-verified" not in cron
    assert "## feedback-persona-high" not in cron


def test_inject_names_a_topic_it_skips_over_budget(kit):
    kit.ok("add", "feedback-engineering-big", "--scope", "engineering", "--status", "verified",
           "--summary", "big", "--body-file", kit.body("x" * 5000), script=MEMORY_PY)
    proc = kit.run("inject", "--audience", "worker", "--max-bytes", "100", script=MEMORY_PY)
    assert proc.returncode == 1
    assert "## feedback-engineering-big" not in proc.stdout
    assert "skipped over the 100B budget" in proc.stderr and "feedback-engineering-big" in proc.stderr
    assert "skipped over the 100B budget" in proc.stdout and "no topic rendered" in proc.stdout


def test_search_filters_by_scope(kit):
    kit.ok("add", "feedback-investment-search", "--scope", "investment", "--summary", "scope probe",
           "--body-file", kit.body("scope probe body"), script=MEMORY_PY)
    assert "feedback-investment-search.md" in kit.ok(
        "search", "scope", "--scope", "investment", script=MEMORY_PY).stdout
    assert "feedback-investment-search.md" not in kit.run(
        "search", "scope", "--scope", "engineering", script=MEMORY_PY).stdout


def test_update_fills_missing_write_time_fields(kit):
    (kit.store / "feedback-legacy.md").write_text(
        '---\nname: feedback-legacy\ndescription: "legacy"\nmetadata:\n  type: feedback\n'
        '  updated: 2026-10-01\n---\n\nlegacy body\n')
    kit.ok("update", "feedback-legacy", "--scope", "engineering", "--summary", "legacy v2", script=MEMORY_PY)
    text = (kit.store / "feedback-legacy.md").read_text()
    for token in ("  scope: engineering", "  salience: normal", "  status: hypothesis",
                  "  publish: private", "  agent: test-agent"):
        assert token in text


def add_bare_topic(kit):
    (kit.store / "feedback-bare.md").write_text(
        '---\nname: feedback-bare\ndescription: "bare"\nmetadata:\n  type: feedback\n'
        '  updated: 2026-10-01\n---\n\nbare body\n')
    # Route it so the only error is the missing-metadata one; `topic not indexed` would be a
    # second line that contains the filename and could satisfy a loose substring assertion.
    index = kit.store / "indexes/MEMORY-host.md"
    index.write_text(index.read_text().rstrip("\n") + "\n- `feedback-bare.md` — bare rule\n")


def named_missing_line(stderr):
    return [line for line in stderr.splitlines()
            if "missing required metadata" in line and "feedback-bare.md" in line]


def assert_named_missing_metadata(proc):
    assert proc.returncode == 1
    for token in ("missing required metadata", "scope", "salience", "status", "publish", "agent"):
        assert token in proc.stderr
    assert "topic not indexed: feedback-bare.md" not in proc.stderr
    # The filename must be on the missing-metadata line itself, not any other stderr line.
    lines = named_missing_line(proc.stderr)
    assert len(lines) == 1, proc.stderr
    assert "feedback-bare.md" in lines[0] and "missing required metadata" in lines[0]


def test_doctor_fails_when_write_time_fields_are_missing(kit):
    add_bare_topic(kit)
    assert_named_missing_metadata(kit.run("doctor", script=MEMORY_PY))


def test_doctor_filename_assertion_fails_on_a_mutant_without_the_filename(kit, tmp_path):
    """Mutation guard: drop `{name}: ` from the error and the same assertion must go red."""
    add_bare_topic(kit)
    real = kit.run("doctor", script=MEMORY_PY)
    assert named_missing_line(real.stderr)
    source = MEMORY_PY.read_text()
    mutant = source.replace('errors.append(f"{name}: missing required metadata: {',
                            'errors.append(f"missing required metadata: {')
    assert mutant != source
    mutant_path = tmp_path / "memory-mutant.py"
    mutant_path.write_text(mutant)
    proc = kit.run("doctor", script=mutant_path)
    assert proc.returncode == 1
    assert named_missing_line(proc.stderr) == []
    # The production assertion must reject the mutant, not just the helper's result.
    with pytest.raises(AssertionError):
        assert_named_missing_metadata(proc)


def test_archive_topics_are_exempt_from_the_write_time_schema(kit):
    (kit.store / "archive/feedback-old.md").write_text(
        '---\nname: feedback-old\ndescription: "old"\nmetadata:\n  type: feedback\n'
        '  updated: 2026-10-01\n---\n\nold body\n')
    assert kit.ok("doctor", script=MEMORY_PY).returncode == 0


def test_doctor_flags_invalid_memory_metadata(kit):
    (kit.store / "feedback-bad-meta.md").write_text(
        "---\nname: feedback-bad-meta\ndescription: \"bad\"\nmetadata:\n  type: feedback\n"
        "  salience: urgent\n  status: maybe\n  tags: \"Not A Tag\"\n---\n\nbody\n")
    proc = kit.run("doctor", "--strict", script=MEMORY_PY)
    assert proc.returncode == 1
    for token in ("salience must be one of", "status must be one of", "invalid tag"):
        assert token in proc.stderr


def test_writes_work_without_history(kit):
    env = {**kit.env, "SHARED_MEMORY_STATE": str(kit.tmp / "no-history")}
    kit.ok("add", "feedback-delta", "--scope", "engineering", "--summary", "d", "--body-file", kit.body("d"), script=MEMORY_PY, env=env)
    assert (kit.store / "feedback-delta.md").exists()


def test_attribution_names_the_nearest_agent_process():
    for module in (load_memctl(), load_memory_py()):
        assert module.agent_of("node /home/u/.nvm/versions/node/v22/bin/dsh --profile headless --json -") == "dsh"
        assert module.agent_of("/usr/local/bin/codex exec --json -c model=x") == "codex"
        assert module.agent_of("opencode run --format json") == "opencode"
        assert module.agent_of("claude -p --output-format json") == "claude-code"
        assert module.agent_of("bash -c python3 memory.py add x") is None


def test_attribution_sees_node_wrapped_agent_clis():
    """Dispatched dsh/codex/opencode/claude run as `node .../node_modules/<pkg>/bin.js`."""
    cases = {
        "node /root/.nvm/versions/node/v24/lib/node_modules/@deepseek-ai/dsh/lib/bin.js --profile headless": "dsh",
        "node /root/.local/lib/node_modules/@openai/codex/bin/codex.js exec": "codex",
        "node /root/.local/lib/node_modules/opencode-ai/bin/opencode run": "opencode",
        "node /root/.local/lib/node_modules/@anthropic-ai/claude-code/cli.js -p": "claude-code",
    }
    for module in (load_memctl(), load_memory_py()):
        for cmd, expected in cases.items():
            assert module.agent_of(cmd) == expected, (module.__name__, cmd)
        # A project name that merely contains an agent word is not an agent process.
        assert module.agent_of("node /root/my-claude-project/server.js") is None


def test_node_cli_follows_a_wrapper_to_its_package_and_pinned_node(tmp_path, monkeypatch):
    memctl = load_memctl()
    # The user's home can hold its own package.json above the launcher; it is not dsh's package.
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"claude": "^0.1.1"}}))
    pkg = tmp_path / "node_modules/@deepseek-ai/dsh"
    (pkg / "lib").mkdir(parents=True)
    (pkg / "package.json").write_text(json.dumps({"name": "@deepseek-ai/dsh", "bin": {"dsh": "lib/bin.js"}}))
    (pkg / "lib/bin.js").write_text("#!/usr/bin/env node\n")
    node = tmp_path / "node24/bin/node"
    node.parent.mkdir(parents=True)
    node.write_text("#!/bin/sh\n")
    node.chmod(0o755)
    wrapper = tmp_path / "bin/dsh"
    wrapper.parent.mkdir()
    wrapper.write_text(f'#!/bin/sh\nexec {node} \\\n  {pkg}/lib/bin.js "$@"\n')
    wrapper.chmod(0o755)
    monkeypatch.setattr(memctl.shutil, "which", lambda name: str(wrapper) if name == "dsh" else None)
    assert memctl._node_cli("dsh") == (pkg, str(node))


def test_skill_list_paths_reads_the_opencode_v2_response():
    memctl = load_memctl()
    raw = json.dumps({"location": {"directory": "/root"}, "data": [
        {"id": "shared-memory", "path": "/root/.agents/skills/shared-memory/SKILL.md"},
        {"id": "no-path"}, "not a row"]})
    assert memctl._skill_list_paths(raw) == ["/root/.agents/skills/shared-memory/SKILL.md"]
    assert memctl._skill_list_paths("not json") is None
    assert memctl._skill_list_paths(json.dumps({"data": {}})) is None


@pytest.mark.parametrize(("responses", "expected"), [
    ([[], ["/builtin/opencode.md"], ["skill"]], "OK"),
    ([None, ["/builtin/opencode.md"], []], "SKIP"),
    ([["other"], ["other"], ["other"]], "FAIL"),
])
def test_opencode_retries_cold_discovery_without_hiding_missing_skill(tmp_path, monkeypatch, responses, expected):
    memctl = load_memctl()
    skill = tmp_path / "skill"
    skill.touch()
    monkeypatch.setattr(memctl, "STATE", tmp_path)
    monkeypatch.setattr(memctl.time, "sleep", lambda _: None)
    results = iter(responses)
    monkeypatch.setattr(memctl, "_opencode_skill_paths", lambda *_: next(results))
    monkeypatch.setattr(memctl, "_same", lambda path, target: tmp_path / path == target)
    assert memctl._opencode_skill_check(tmp_path, None, skill)[0] == expected


def test_worker_brief_ranks_summaries_and_respects_isolated_cwd(kit):
    for slug, desc, status in [("feedback-recall", "runtime recall 共享记忆", "verified"),
                               ("feedback-hypothesis", "runtime recall 共享记忆", "hypothesis"),
                               ("feedback-unrelated", "screen calibration", "verified")]:
        (kit.store / f"{slug}.md").write_text(
            TOPIC.format(slug=slug, desc=desc, body="private body marker").replace("status: verified", f"status: {status}"))
    brief = kit.tmp / "brief.md"
    brief.write_text("runtime recall 共享记忆", encoding="utf-8")
    result = kit.ok("inject-worker", str(kit.home), str(brief)).stdout
    assert "`feedback-recall` — runtime recall 共享记忆" in result
    assert len(result.encode("utf-8")) <= 2048
    assert all(term not in result for term in ("hypothesis", "unrelated", "private body marker"))
    assert kit.ok("inject-worker", str(kit.workspace), str(brief)).stdout == ""
    brief.write_text("qxzv758390")
    assert kit.ok("inject-worker", str(kit.home), str(brief)).stdout == ""
    brief.write_text("calibration unrelated-task")
    assert kit.ok("inject-worker", str(kit.home), str(brief)).stdout == ""
    brief.write_text("calibration calibrate calibrat")
    assert kit.ok("inject-worker", str(kit.home), str(brief)).stdout == ""


def test_codex_prompt_hook_reuses_bounded_dispatch_recall(kit):
    for idx in range(6):
        slug = f"feedback-alpha-{idx}"
        (kit.store / f"{slug}.md").write_text(
            TOPIC.format(slug=slug, desc=f"alpha rule {idx} " + "注" * 180, body="private body marker"))
    brief = kit.tmp / "brief.md"
    brief.write_text("alpha rule")
    dispatch = kit.ok("inject-worker", str(kit.home), str(brief)).stdout
    recall_log = kit.state / "recall.jsonl"
    before = recall_log.read_bytes()

    def hook(*, env=None, **data):
        event = {"cwd": str(kit.home), "prompt": "alpha rule", "hook_event_name": "UserPromptSubmit", **data}
        return kit.ok("hook", "codex-prompt", stdin=json.dumps(event), env={**kit.env, **(env or {})}).stdout

    result = json.loads(hook())["hookSpecificOutput"]
    context = result["additionalContext"]
    assert result["hookEventName"] == "UserPromptSubmit"
    assert context == dispatch.replace("【共享记忆摘要（仅 worker 上下文）】", "【共享记忆摘要】").strip()
    assert context.count("\n- ") == 1
    assert len(context.encode()) <= 2048
    assert "private body marker" not in context
    assert recall_log.read_bytes() == before

    assert hook(cwd=str(kit.workspace)) == ""
    assert hook(cwd=str(kit.tmp)) == ""
    assert hook(cwd=".") == ""
    assert hook(env={"AGENT_DISPATCH_TASK_ID": "test-task"}) == ""
    assert hook(env={"SHARED_MEMORY_INJECT": "0"}) == ""
    assert hook(prompt="alpha rule" + dispatch) == ""
    assert hook(prompt="qxzv758390") == ""
    assert hook(prompt="alpha") == ""
    assert hook(hook_event_name="SessionStart") == ""


def test_codex_recall_config_checks_hook_approval(tmp_path):
    memctl = load_memctl()
    cfg_path = tmp_path / "config.toml"
    handler = {"type": "command", "command": memctl.CODEX_RECALL_COMMAND}
    hooks = {"UserPromptSubmit": [{"hooks": [handler]}]}
    assert memctl.codex_recall_config(cfg_path, {}, {})[0]
    assert not memctl.codex_recall_config(cfg_path, {"hooks": hooks}, {})[0]
    hooks["state"] = {f"{cfg_path}:user_prompt_submit:0:0": {"trusted_hash": "sha256:" + "a" * 64}}
    assert memctl.codex_recall_config(cfg_path, {"hooks": hooks}, {})[0]
    assert not memctl.codex_recall_config(cfg_path, {"hooks": hooks}, {"hooks": False})[0]
    hooks["UserPromptSubmit"][0]["hooks"].append(handler)
    assert not memctl.codex_recall_config(cfg_path, {"hooks": hooks}, {})[0]


def test_deletion_resolution_keeps_history_and_closes_only_the_deletion_flag(kit):
    path = kit.store / "feedback-alpha.md"
    original = path.read_text()
    path.unlink()
    kit.ok("snapshot", "--op", "normalize", "--reason", "archive migration")
    deletion = kit.ledger()[-1]
    doctor = lambda: json.loads(kit.run("doctor", "--json").stdout)
    assert "audit.flags" in doctor()["warn"]
    record = json.loads(kit.ok("resolve-deletion", deletion["hash"], "--reason", "verified recovery").stdout)
    assert record["resolves"] == deletion["hash"] and record["recoverable_files"] == 1
    assert kit.git("show", f"{record['recoverable_at']}:feedback-alpha.md") == original
    assert kit.ledger()[-2] == deletion and not path.exists()
    assert "audit.flags" not in doctor()["warn"]
    assert json.loads(kit.ok("verify", "--json").stdout)["bypasses"] == []
    assert kit.run("resolve-deletion", deletion["hash"], "--reason", "duplicate").returncode == 2


# --- working-directory contexts ------------------------------------------------

def hook_start(kit, cwd, **extra):
    return kit.ok("hook", "claude-start", stdin=json.dumps({"cwd": str(cwd)}), env={**kit.env, **extra}).stdout


def test_start_hook_injects_only_where_claude_does_not_and_never_in_the_workspace(kit):
    other = kit.tmp / "elsewhere"
    other.mkdir()
    assert hook_start(kit, kit.home) == ""                      # native auto-memory already injects it
    assert hook_start(kit, kit.workspace) == ""                 # OpenClaw keeps its own memory
    assert hook_start(kit, kit.workspace / "memory") == ""
    assert "indexes/MEMORY-host.md" in hook_start(kit, other)
    assert hook_start(kit, other, SHARED_MEMORY_INJECT="0") == ""


def test_start_hook_surfaces_a_failed_self_check(kit):
    kit.state.mkdir(exist_ok=True)
    (kit.state / "doctor.json").write_text(json.dumps({"status": "FAIL", "ts": "t", "fail": ["wiring.x"]}))
    assert "wiring.x" in hook_start(kit, kit.home)
    assert hook_start(kit, kit.workspace) == ""


def doctor(kit):
    return {c["id"]: c for c in json.loads(kit.run("doctor", "--json").stdout)["checks"]}


def test_doctor_tells_the_two_contexts_apart(kit):
    checks = doctor(kit)
    assert checks["context.coding.claude.index"]["status"] == "OK"
    assert "native auto-memory" in checks["context.coding.claude.index"]["detail"]
    assert checks["context.openclaw.claude.index"]["status"] == "OK"
    assert checks["context.openclaw.store_separate"]["status"] == "OK"


def test_doctor_fails_when_the_workspace_links_into_the_store(kit):
    (kit.workspace / "memory").mkdir()
    (kit.workspace / "memory/coding-notes").symlink_to(kit.store)
    assert doctor(kit)["context.openclaw.store_separate"]["status"] == "FAIL"


def test_doctor_warns_when_the_public_memory_repeats_a_shared_line(kit):
    (kit.store / "feedback-alpha.md").write_text(TOPIC.format(
        slug="feedback-alpha", desc="alpha rule", body="- The deploy key never leaves this machine, not even for a mirror."))
    (kit.workspace / "MEMORY.md").write_text("# Memory\n\n- something the assistant learned on its own, long enough\n")
    assert doctor(kit)["context.openclaw.no_shared_text"]["status"] == "OK"
    (kit.workspace / "DREAMS.md").write_text("> The deploy key never leaves this machine,  not even for a mirror.\n")
    check = doctor(kit)["context.openclaw.no_shared_text"]
    assert check["status"] == "WARN" and "DREAMS.md:1 -> feedback-alpha.md" in check["detail"]


def test_post_hook_commits_store_edits_with_the_session(kit):
    (kit.store / "feedback-alpha.md").write_text(TOPIC.format(slug="feedback-alpha", desc="alpha rule", body="hooked"))
    env = {k: v for k, v in kit.env.items() if k != "MEMCTL_AGENT"}
    payload = {"session_id": "s-1", "tool_name": "Edit", "tool_input": {"file_path": str(kit.store / "feedback-alpha.md")}}
    kit.ok("hook", "claude-post", stdin=json.dumps(payload), env=env)
    last = kit.ledger()[-1]
    assert (last["agent"], last["session"], last["via"]) == ("claude-code", "s-1", "PostToolUse")


def test_bash_filter_skips_unrelated_tool_calls(kit):
    proc = subprocess.run([str(HOOK), "post"], input='{"tool_name":"Bash","tool_input":{"command":"ls"}}',
                          text=True, capture_output=True, env=kit.env)
    assert (proc.returncode, proc.stdout) == (0, "")


# --- regressions demanded by the 2026-11-08 acceptance -------------------------

def test_verify_catches_a_handwritten_topic_committed_by_a_named_agent(kit):
    (kit.store / "project-bypass-proof.md").write_text("no frontmatter, no fields\n")
    kit.ok("snapshot", "--reason", "hand edit committed by dsh", env={**kit.env, "MEMCTL_AGENT": "dsh"})
    proc = kit.run("verify")
    assert proc.returncode == 1
    assert "UNRECEIPTED" in proc.stdout and "project-bypass-proof.md" in proc.stdout


def test_verify_reports_a_rewritten_ledger_and_a_ref_reset(kit):
    kit.ok("add", "feedback-receipted", "--scope", "engineering", "--summary", "receipted",
           "--body-file", kit.body("receipted body"), script=MEMORY_PY)
    ledger = kit.state / "ledger.jsonl"
    lines = ledger.read_text().splitlines()
    ledger.write_text("\n".join(lines[:-1]) + "\n")
    proc = kit.run("verify")
    assert proc.returncode == 1 and "LEDGER REWRITTEN" in proc.stdout
    # Restore the line, then reset the ref: the anchor/reflog must report it.
    ledger.write_text("\n".join(lines) + "\n")
    base = kit.git("rev-parse", "HEAD~1").strip()
    kit.git("reset", "--hard", base)
    proc = kit.run("verify")
    assert proc.returncode == 1 and "HISTORY RESET" in proc.stdout


def test_openclaw_memory_add_is_attributed_to_rick_and_verify_is_clean(kit):
    env = {k: v for k, v in kit.env.items() if k != "MEMCTL_AGENT"}
    env.update(OPENCLAW_SESSION_ID="openclaw-session", OPENCLAW_AGENT="rick")
    kit.ok("add", "feedback-rick-note", "--scope", "engineering", "--summary", "rick note",
           "--body-file", kit.body("rick body"), script=MEMORY_PY, env=env)
    assert kit.ledger()[-1]["agent"] == "rick"
    assert "agent: rick" in (kit.store / "feedback-rick-note.md").read_text()
    assert kit.ok("verify").returncode == 0


def test_inject_empty_view_is_loud(kit):
    proc = kit.run("inject", "--audience", "direct", script=MEMORY_PY)
    assert proc.returncode == 1
    assert "no topic rendered for direct" in proc.stderr and "refusing a silent empty view" in proc.stderr


def test_inject_excludes_stale_from_direct_and_names_it(kit):
    kit.ok("add", "feedback-persona-high", "--scope", "persona", "--salience", "high",
           "--status", "verified", "--summary", "persona", "--body-file", kit.body("persona body"),
           script=MEMORY_PY)
    kit.ok("add", "feedback-stale-high", "--scope", "investment", "--salience", "high",
           "--status", "stale", "--summary", "stale rule", "--body-file", kit.body("stale body"),
           script=MEMORY_PY)
    proc = kit.ok("inject", "--audience", "direct", script=MEMORY_PY)
    assert "## feedback-persona-high" in proc.stdout and "## feedback-stale-high" not in proc.stdout
    assert "stale topic(s) excluded" in proc.stderr and "feedback-stale-high" in proc.stderr


def test_isolated_store_without_an_isolated_state_refuses_to_write(kit):
    import shutil
    copy = kit.tmp / "copy-store"
    shutil.copytree(kit.store, copy)
    env = {k: v for k, v in kit.env.items() if k not in ("SHARED_MEMORY_DIR", "SHARED_MEMORY_STATE")}
    env.update(SHARED_MEMORY_DIR=str(copy), MEMCTL_AGENT="dsh")
    proc = kit.run("snapshot", env=env)
    assert proc.returncode != 0 and "SHARED_MEMORY_STATE" in proc.stderr
    proc = kit.run("add", "feedback-refused", "--scope", "engineering", "--summary", "x",
                   "--body-file", kit.body("x"), script=MEMORY_PY, env=env)
    assert proc.returncode != 0 and "refusing to write" in proc.stderr
    assert not (copy / "feedback-refused.md").exists()


def test_memctl_refuses_a_history_worktree_that_is_not_the_store(kit):
    import shutil
    other = kit.tmp / "other-store"
    shutil.copytree(kit.store, other)
    env = {**kit.env, "SHARED_MEMORY_DIR": str(other), "SHARED_MEMORY_STATE": str(kit.state)}
    proc = kit.run("snapshot", env=env)
    assert proc.returncode != 0 and "history worktree" in proc.stderr


# --- search ----------------------------------------------------------------------

@pytest.fixture
def search(tmp_path):
    """`memory.py search` over a throwaway store: one topic per (slug, description, body)."""
    store = tmp_path / "store"
    (store / "indexes").mkdir(parents=True)
    (store / "MEMORY.md").write_text("# Index\n")

    def run(topics, *args):
        for slug, desc, body in topics:
            (store / f"{slug}.md").write_text(TOPIC.format(slug=slug, desc=desc, body=body))
        proc = subprocess.run([sys.executable, str(MEMORY_PY), "search", *args, "--lines", "0"],
                              env={**os.environ, "SHARED_MEMORY_DIR": str(store)}, text=True,
                              capture_output=True, timeout=60)
        return proc.returncode, [line.split(" — ")[0] for line in proc.stdout.splitlines()], proc.stderr

    return run


FILLER = [(f"feedback-filler-{i}", "unrelated", "处理 失败 用户") for i in range(8)]


def test_a_chinese_sentence_finds_the_topic_by_the_stores_own_words(search):
    topics = FILLER + [("incident-wechat-delivery", "微信掉投", "消息没送到用户手上，投递失败先查日志")]
    code, hits, _ = search(topics, "怎么保证消息真的送到用户手上 投递失败怎么排查")
    assert code == 0 and hits[0].startswith("incident-wechat-delivery.md")
    # A word the store never writes matches nothing, not its fragments; a four-character
    # word may match as its two halves, but only in one topic.
    topics += [("feedback-half-a", "单日", "单日"), ("feedback-half-b", "跌幅", "跌幅")]
    for query in ("受控写", "单日跌幅"):
        code, hits, err = search(topics, query)
        assert (code, hits) == (1, []) and "no topic contains" in err
    code, hits, _ = search(topics + [("feedback-both", "", "单日最大跌幅")], "单日跌幅")
    assert hits == ["feedback-both.md"]


def test_every_word_ranks_first_and_a_missing_common_word_does_not_hide_a_topic(search):
    topics = FILLER + [("project-quotes", "", "直连 行情 失败"),
                       ("project-quotes-all", "", "直连 行情 失败 处理"),
                       ("project-common-only", "", "失败 处理")]
    code, hits, err = search(topics, "直连 行情 失败 处理")
    assert hits == ["project-quotes-all.md", "project-quotes.md [missing 处理]"]
    assert "[missing" in err
    # A topic lacking a rare Han word as written is credited for the longest store word inside it.
    topics = FILLER + [("incident-crontab-wiped", "crontab 事故", "crontab 从空输入读入，整张表清空"),
                       ("archive-worktree-wipe", "", "worktree 被清空"),
                       ("feedback-cron-a", "", "crontab 定时"), ("feedback-cron-b", "", "crontab 排程"),
                       ("reference-disk-cleanup", "清理磁盘", "清理 磁盘 前先量"),
                       ("feedback-no-bulk-delete", "", "腾磁盘空间时只清理缓存")]
    code, hits, _ = search(topics, "crontab 被清空")
    assert hits[0] == "incident-crontab-wiped.md [missing 被清空(清空)]"
    code, hits, _ = search(topics, "清理磁盘空间")
    assert hits[:2] == ["feedback-no-bulk-delete.md", "reference-disk-cleanup.md [missing 磁盘空间(磁盘)]"]
    # English words keep plain substring AND when every word co-occurs.
    code, hits, _ = search([("reference-a", "dispatch quota", "resume"), ("reference-b", "", "dispatch")],
                           "dispatch quota resume")
    assert hits == ["reference-a.md"]


# --- what ships ------------------------------------------------------------------

def installer_list(name):
    out = subprocess.run(
        ["bash", "-c", f'eval "$(sed -n "/^{name}=(/,/^)/p" "$1")"; printf "%s\\n" "${{{name}[@]}}"', "_",
         str(INSTALL)], capture_output=True, text=True, check=True).stdout
    return sorted(out.split())


def test_the_manifest_is_every_shipped_file():
    shipped = sorted(str(p.relative_to(KIT)) for p in KIT.rglob("*")
                     if p.is_file() and "__pycache__" not in p.parts and p.parts[len(KIT.parts)] not in ("systemd", "openclaw")
                     and p.name != "publish-manifest.json")
    assert installer_list("FILES") == shipped
    assert installer_list("UNITS") == sorted(p.name for p in (KIT / "systemd").iterdir())


def test_no_host_paths_or_personal_memory_ship():
    for path in KIT.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts:
            # The projection manifest is generated from public topics: it holds
            # section headings and hashes, never a note body. A public heading may
            # name the owner; test_memory_publish owns that file's contract.
            if path.name == "publish-manifest.json":
                continue
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"/root\b|/home/\w+|kcn", text), path
    assert not list(KIT.rglob("*.bak*")) and not (KIT / "MEMORY.md").exists()


def test_install_check_units_and_rollback(tmp_path):
    dest = tmp_path / "skill"
    units = tmp_path / "units"
    units.mkdir()
    (dest / "scripts").mkdir(parents=True)
    (dest / "SKILL.md").write_text("old skill")
    (dest / "scripts/test_memory_format.py").write_text("old test")
    env = {**os.environ, "SHARED_MEMORY_SKILL_DIR": str(dest), "SHARED_MEMORY_UNIT_DIR": str(units)}

    def run(*args):
        return subprocess.run(["bash", str(INSTALL), *args], env=env, capture_output=True, text=True, timeout=60)

    assert run("--check").returncode == 1
    proc = run("--units")
    assert proc.returncode == 0, proc.stderr
    assert run("--check").returncode == 0
    assert not (dest / "scripts/test_memory_format.py").exists()
    for unit in installer_list("UNITS"):
        text = (units / unit).read_text()
        assert "@" not in text.replace("@agents", ""), unit
    assert f"{dest}/scripts/memctl" in (units / "shared-memory-daily.service").read_text()
    assert "already installed" in run().stdout
    assert run("--rollback").returncode == 0
    assert (dest / "SKILL.md").read_text() == "old skill"
    assert (dest / "scripts/test_memory_format.py").read_text() == "old test"
    assert not (dest / "scripts/memctl").exists()


def test_rerendering_units_keeps_cli_directories_the_installed_unit_had(tmp_path):
    units = tmp_path / "units"
    units.mkdir()
    (units / "shared-memory-daily.service").write_text("Environment=PATH=/opt/agents/bin:/usr/bin\n")
    env = {**os.environ, "PATH": "/usr/bin:/bin", "SHARED_MEMORY_SKILL_DIR": str(tmp_path / "skill"),
           "SHARED_MEMORY_UNIT_DIR": str(units)}
    proc = subprocess.run(["bash", str(INSTALL), "--units"], env=env, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    path = re.search(r"^Environment=PATH=(.+)$", (units / "shared-memory-daily.service").read_text(), re.M).group(1)
    assert "/opt/agents/bin" in path.split(":")

# --- attribution and verify convergence ---------------------------------------

def test_memory_py_recognises_the_dsh_session_marker(kit):
    env = {k: v for k, v in kit.env.items() if k not in ("MEMCTL_AGENT", "AI_AGENT")}
    env.update(DSH_SESSION_ID="session-1", DSH_PROFILE="headless", DSH_HOME=str(kit.home / ".dsh"))
    kit.ok("add", "feedback-dsh", "--summary", "dsh writes", "--body-file", kit.body("dsh body"),
           "--scope", "engineering", script=MEMORY_PY, env=env)
    assert "agent: dsh" in (kit.store / "feedback-dsh.md").read_text()
    assert kit.ledger()[-1]["agent"] == "dsh"


def test_a_later_receipt_repairs_an_unattributed_snapshot(kit):
    (kit.store / "feedback-alpha.md").write_text(
        TOPIC.format(slug="feedback-alpha", desc="alpha", body="hand edited"))
    kit.ok("snapshot", "--timer", "--reason", "periodic")
    before = kit.run("verify")
    assert before.returncode == 1 and "UNATTRIBUTED" in before.stdout
    kit.ok("update", "feedback-alpha", "--scope", "engineering", "--salience", "high", script=MEMORY_PY)
    after = kit.ok("verify")
    assert after.stdout.strip().startswith("verify: 0"), after.stdout

def test_an_earlier_receipt_repairs_a_later_unattributed_snapshot_of_the_same_content(kit):
    kit.ok("update", "feedback-alpha", "--scope", "engineering", "--salience", "high", script=MEMORY_PY)
    receipted = (kit.store / "feedback-alpha.md").read_bytes()
    (kit.store / "feedback-alpha.md").write_text(
        TOPIC.format(slug="feedback-alpha", desc="alpha", body="hand edited"))
    kit.ok("snapshot", "--timer", "--reason", "hand edit")
    (kit.store / "feedback-alpha.md").write_bytes(receipted)
    kit.ok("snapshot", "--timer", "--reason", "restore receipted content")
    after = kit.ok("verify")
    assert after.stdout.strip().startswith("verify: 0"), after.stdout

# --- dispatch attribution and ledger repair ----------------------------------

def dispatched_env(kit, agent="dsh", task="task-disp"):
    env = {k: v for k, v in kit.env.items() if k not in ("MEMCTL_AGENT", "AI_AGENT")}
    env.update(AGENT_DISPATCH_TASK_ID=task, AGENT_DISPATCH_AGENT=agent)
    return env


def test_dispatched_task_with_only_the_task_id_still_verifies_clean(kit):
    """The acceptance's `env -i` case: no MEMCTL_AGENT/AGENT_DISPATCH_AGENT, only the task id.
    The write is receipted, so it must not be reported as UNATTRIBUTED even if the agent field
    stays unattributed."""
    env = {k: v for k, v in kit.env.items()
           if k not in ("MEMCTL_AGENT", "AGENT_DISPATCH_AGENT", "AI_AGENT", "OPENCLAW_AGENT",
                        "OPENCLAW_SESSION_ID")}
    env["AGENT_DISPATCH_TASK_ID"] = "task-only"
    kit.ok("add", "feedback-dispatch-only-id", "--summary", "dispatched", "--body-file",
           kit.body("dispatched body"), "--scope", "engineering", script=MEMORY_PY, env=env)
    # A local run can infer its agent from the test runner's process ancestry.
    # The receipt must keep verify clean even when there is no detectable agent.
    assert re.search(r"  agent: (?:agy|claude|codex|dsh|opencode|unattributed)\n",
                     (kit.store / "feedback-dispatch-only-id.md").read_text())
    assert kit.ok("verify").returncode == 0


def test_dispatched_task_write_is_attributed_and_verifies_clean(kit):
    env = dispatched_env(kit)
    kit.ok("add", "feedback-dispatch", "--summary", "dispatched", "--body-file",
           kit.body("dispatched body"), "--scope", "engineering", script=MEMORY_PY, env=env)
    assert "agent: dsh" in (kit.store / "feedback-dispatch.md").read_text()
    last = kit.ledger()[-1]
    assert (last["agent"], last["dispatch"]) == ("dsh", "task-disp")
    assert kit.ok("verify").returncode == 0


def test_hand_written_file_in_a_dispatched_task_is_still_unreceipted(kit):
    (kit.store / "feedback-hand.md").write_text(
        TOPIC.format(slug="feedback-hand", desc="hand", body="hand written"))
    kit.ok("snapshot", "--reason", "hand edit", env=dispatched_env(kit))
    proc = kit.run("verify")
    assert proc.returncode == 1
    assert "UNRECEIPTED" in proc.stdout and "feedback-hand.md" in proc.stdout


def test_attest_binds_reviewed_snapshot_without_a_new_commit(kit):
    path = kit.store / "feedback-alpha.md"
    path.write_text(path.read_text() + "\nreviewed hand edit\n")
    kit.ok("snapshot", "--op", "update")
    assert "UNRECEIPTED" in kit.run("verify").stdout
    contents = path.read_bytes()
    digest = hashlib.sha256(contents).hexdigest()
    head = kit.git("rev-parse", "HEAD")

    kit.ok("attest", "--reason", "reviewed original snapshot", "--agent", "operator",
           "--expect-sha256", digest, str(path))
    entry = kit.ledger()[-1]
    assert (entry["op"], entry["agent"], entry["files"]) == ("attest", "operator", [])
    assert entry["wrote"] == {path.name: digest}
    assert kit.git("rev-parse", "HEAD") == head
    assert path.read_bytes() == contents
    log = kit.ok("log", path.name).stdout
    assert f"ledger seq {entry['seq']}" in log and "reviewed original snapshot" in log
    kit.ok("verify")

    path.write_bytes(contents + b"later unreviewed content\n")
    kit.ok("snapshot", "--op", "update")
    result = kit.run("verify")
    assert result.returncode == 1
    assert "UNRECEIPTED" in result.stdout and path.name in result.stdout


def test_attest_rejects_mismatched_digest_and_unsnapshotted_bytes(kit):
    path = kit.store / "feedback-alpha.md"
    ledger = kit.ledger()
    mismatch = kit.run("attest", "--reason", "review", "--expect-sha256", "0" * 64, path.name)
    assert mismatch.returncode == 2 and "SHA-256 mismatch" in mismatch.stderr
    path.write_text(path.read_text() + "\nunsnapshotted edit\n")
    dirty = kit.run("attest", "--reason", "review", path.name)
    assert dirty.returncode == 2 and "differ from the history snapshot" in dirty.stderr
    assert kit.ledger() == ledger


@pytest.mark.parametrize("reason,target", [
    ("   ", "feedback-alpha.md"),
    ("review", "../outside.md"),
    ("review", "missing.md"),
    ("review", "indexes/routes.tsv"),
    ("review", "symlink-outside.md"),
])
def test_attest_rejects_invalid_requests_atomically(kit, reason, target):
    outside = kit.tmp / "outside.md"
    outside.write_text("outside")
    (kit.store / "symlink-outside.md").symlink_to(outside)
    ledger = kit.ledger()
    result = kit.run("attest", "--reason", reason, "feedback-alpha.md", target)
    assert result.returncode == 2
    assert kit.ledger() == ledger


def test_reattribute_clears_unattributed_but_not_unreceipted(kit):
    (kit.store / "feedback-alpha.md").write_text(
        TOPIC.format(slug="feedback-alpha", desc="alpha", body="hand edited"))
    kit.ok("snapshot", "--timer", "--reason", "periodic")
    before = kit.run("verify")
    assert "UNATTRIBUTED" in before.stdout and "UNRECEIPTED" in before.stdout
    kit.ok("reattribute", "--agent", "dsh", "--reason", "repair", "feedback-alpha.md")
    after = kit.run("verify")
    assert "UNATTRIBUTED" not in after.stdout, after.stdout
    assert "UNRECEIPTED" in after.stdout and "feedback-alpha.md" in after.stdout, after.stdout



# --- recall counter, forget -----------------------------------------------------

RECALL = KIT / "scripts/recall.py"


def recall_rows(kit):
    path = kit.state / "recall.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_search_and_read_append_private_recall_events(kit):
    kit.ok("search", "alpha", script=MEMORY_PY)
    kit.ok("read", "feedback-alpha", script=MEMORY_PY)
    rows = recall_rows(kit)
    assert any(row["source"] == "python-search" and "feedback-alpha" in row["topics"] for row in rows)
    assert any(row["source"] == "python-read" and row["topics"] == ["feedback-alpha"] for row in rows)
    assert all(set(row) == {"ts", "source", "topics"} for row in rows)
    assert "query" not in (kit.state / "recall.jsonl").read_text()
    assert oct((kit.state / "recall.jsonl").stat().st_mode & 0o777) == "0o600"


def test_inject_records_the_cron_brief_path(kit):
    kit.ok("add", "feedback-high", "--scope", "investment", "--salience", "high", "--status", "verified",
           "--summary", "high rule", "--body-file", kit.body("# High\n\nrule"), script=MEMORY_PY)
    kit.ok("inject", "--audience", "direct", script=MEMORY_PY)
    kit.ok("inject", "--audience", "investment-cron", script=MEMORY_PY)
    rows = recall_rows(kit)
    assert any(row["source"] == "inject-direct" and "feedback-high" in row["topics"] for row in rows)
    assert any(row["source"] == "cron-brief" and "feedback-high" in row["topics"] for row in rows)


def test_recall_stats_has_slug_count_and_last_recalled(kit):
    kit.ok("search", "alpha", script=MEMORY_PY)
    kit.ok("stats", "--write", script=RECALL)
    stats = json.loads((kit.state / "recall-stats.json").read_text())
    item = stats["topics"]["feedback-alpha"]
    assert item["count"] >= 1 and item["last_recalled"]
    assert "python-search" in item["sources"]
    assert stats["coverage"]["events"] >= 1
    assert oct((kit.state / "recall-stats.json").stat().st_mode & 0o777) == "0o600"


def test_forget_requires_confirm_and_prints_a_restore_command(kit):
    before = (kit.store / "feedback-alpha.md").read_text()
    proc = kit.run("forget", "feedback-alpha", script=MEMORY_PY)
    assert proc.returncode == 2 and "without --confirm" in proc.stderr
    assert (kit.store / "feedback-alpha.md").is_file()
    proc = kit.ok("forget", "feedback-alpha", "--confirm", "--reason", "test", script=MEMORY_PY)
    assert not (kit.store / "feedback-alpha.md").exists()
    restore = next(line for line in proc.stdout.splitlines() if line.startswith("restore:"))
    at = restore.split("--at ", 1)[1]
    kit.ok("verify")
    kit.ok("restore", "feedback-alpha", "--at", at)
    assert (kit.store / "feedback-alpha.md").read_text() == before


def test_forget_refuses_a_referenced_topic(kit):
    kit.ok("add", "feedback-beta", "--scope", "engineering", "--status", "verified",
           "--summary", "beta", "--body-file", kit.body("# Beta\n\nSee [[feedback-alpha]]."),
           script=MEMORY_PY)
    proc = kit.run("forget", "feedback-alpha", "--confirm", script=MEMORY_PY)
    assert proc.returncode == 1 and "still referenced" in proc.stderr
    assert (kit.store / "feedback-alpha.md").is_file()


def structured_forget_fixture(kit, lifecycle="superseded", publish="private"):
    directory = kit.store / "topics/feedback"
    directory.mkdir(parents=True)
    target = directory / "feedback-alpha.md"
    text = (kit.store / target.name).read_text()
    visibility = f"  publish: {publish}\n" if publish is not None else ""
    text = text.replace("  publish: private\n", visibility)
    successor = 'superseded_by: feedback-beta\n' if lifecycle == "superseded" else ""
    target.write_text(text.replace("\n---\n", f'\nstatus: {lifecycle}\n{successor}'
                                   'aliases: ["retired-alpha"]\n---\n', 1))
    (kit.store / target.name).unlink()
    (kit.store / "indexes/MEMORY-host.md").write_text("# Host\n")
    index = kit.store / "MEMORY.md"
    index.write_text("# Index\n\n- `topics/feedback/feedback-alpha.md` — alpha\n")
    return target, index


@pytest.mark.parametrize(("lifecycle", "publish"), [
    ("superseded", "private"), ("historical", "private"), ("active", "private"),
])
def test_forget_structured_topic_and_resolve_deletion(kit, lifecycle, publish):
    target, index = structured_forget_fixture(kit, lifecycle, publish=publish)
    relative = target.relative_to(kit.store).as_posix()
    beta = target.with_name("feedback-beta.md")
    text = TOPIC.format(slug=beta.stem, desc="beta", body="kept body")
    if lifecycle == "superseded":
        text = text.replace("\n---\n", '\naliases: ["feedback-alpha"]\n---\n', 1)
        text += "\nSee [[feedback-alpha]].\n"
    beta.write_text(text)
    kit.ok("snapshot", "--op", "normalize")
    before = target.read_bytes()

    # An alias must never select a different file for deletion.
    assert kit.run("forget", "retired-alpha", "--confirm", script=MEMORY_PY).returncode != 0
    proc = kit.ok("forget", relative if lifecycle == "historical" else target.stem,
                  "--confirm", script=MEMORY_PY)
    assert not target.exists()
    assert relative not in index.read_text()
    if lifecycle == "superseded":
        assert beta.read_text() == text.replace('["feedback-alpha"]', '["feedback-alpha", "retired-alpha"]')
        for name in (target.stem, "retired-alpha", "archive/retired-alpha.md"):
            assert "kept body" in kit.ok("read", name, script=MEMORY_PY).stdout
    else:
        assert beta.read_text() == text
        assert "not found" in kit.run("read", "retired-alpha", script=MEMORY_PY).stderr
    deletion, receipt = kit.ledger()[-2:]
    assert deletion["op"] == "forget" and deletion["md_deleted"] == [relative]
    changed = [index, beta] if lifecycle == "superseded" else [index]
    assert deletion["wrote"] == {path.relative_to(kit.store).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                                 for path in changed}
    assert receipt["op"] == "resolve-deletion" and receipt["resolves"] == deletion["hash"]
    assert receipt["hash"] in proc.stdout
    assert "audit.flags" not in json.loads(kit.run("doctor", "--json").stdout)["warn"]
    assert json.loads(kit.ok("verify", "--json").stdout)["bypasses"] == []

    # The exact path restores the deleted file even with a survivor owning its slug as an alias.
    assert f"restore {relative} --at {receipt['recoverable_at']}" in proc.stdout
    kit.ok("restore", relative, "--at", receipt["recoverable_at"])
    for edited in changed:
        kit.ok("restore", edited.relative_to(kit.store).as_posix(), "--at", receipt["recoverable_at"])
    assert target.read_bytes() == before and relative in index.read_text()
    kit.ok("verify")


@pytest.mark.parametrize("lifecycle", ["superseded", "historical"])
@pytest.mark.parametrize("allow_public", [False, True])
def test_forget_keeps_archives_with_unknown_visibility(kit, lifecycle, allow_public):
    target, index = structured_forget_fixture(kit, lifecycle, publish=None)
    kit.ok("snapshot", "--op", "normalize")
    before = target.read_bytes(), index.read_bytes(), kit.ledger()
    flags = ["--allow-public"] if allow_public else []
    proc = kit.run("forget", target.stem, "--confirm", *flags, script=MEMORY_PY)
    assert "only a private topic" in proc.stderr and proc.returncode != 0
    assert (target.read_bytes(), index.read_bytes(), kit.ledger()) == before


def test_forget_and_restore_keep_legacy_dotted_paths(kit):
    target, index = structured_forget_fixture(kit, "historical")
    dotted = target.with_name("feedback-alpha-8.1.md")
    dotted.write_text(target.read_text().replace(target.stem, dotted.stem))
    target.unlink()
    index.write_text(index.read_text().replace(target.name, dotted.name))
    kit.ok("snapshot", "--op", "normalize")
    before = dotted.read_bytes()
    path = dotted.relative_to(kit.store).as_posix()
    kit.ok("forget", path, "--confirm", script=MEMORY_PY)
    assert not dotted.exists()
    kit.ok("restore", dotted.stem, "--at", kit.ledger()[-1]["recoverable_at"])
    assert dotted.read_bytes() == before


@pytest.mark.parametrize("lifecycle", ["superseded", "historical", "active"])
def test_forget_rejects_public_structured_topics(kit, lifecycle):
    target, _ = structured_forget_fixture(kit, lifecycle, publish="public")
    kit.ok("snapshot", "--op", "normalize")
    before = kit.ledger()
    proc = kit.run("forget", target.stem, "--confirm", script=MEMORY_PY)
    assert "only a private topic" in proc.stderr and proc.returncode != 0
    assert target.exists() and kit.ledger() == before


def test_forget_allow_public_rejects_active_public_topic(kit):
    target, _ = structured_forget_fixture(kit, "active", publish="public")
    kit.ok("snapshot", "--op", "normalize")
    before = kit.ledger()
    proc = kit.run("forget", target.stem, "--allow-public", "--confirm",
                   "--reason", "should refuse active public", script=MEMORY_PY)
    assert proc.returncode != 0 and "active public topics cannot be forgotten" in proc.stderr
    assert target.exists() and kit.ledger() == before


def test_forget_allow_public_superseded_compacts_orders_and_restores(kit):
    publish_py = KIT / "scripts/publish.py"
    directory = kit.store / "topics/feedback"
    directory.mkdir(parents=True)
    (kit.store / "feedback-alpha.md").unlink()
    (kit.store / "indexes/MEMORY-host.md").write_text("# Host\n")

    def public_topic(slug: str, order: int, body: str, extra: str = "") -> str:
        return (
            f"---\nname: {slug}\ndescription: \"{slug} rule\"\nmetadata:\n"
            f"  type: feedback\n  scope: engineering\n  updated: 2026-10-01\n"
            f"  salience: normal\n  status: verified\n  publish: public\n"
            f"  agent: test-agent\n  order: {order}\n  separator: true\n"
            f"{extra}---\n\n# {slug}\n\n{body}\n"
        )

    beta = directory / "feedback-beta.md"
    alpha = directory / "feedback-alpha.md"
    gamma = directory / "feedback-gamma.md"
    beta.write_text(public_topic("feedback-beta", 1, "Kept canonical rule.",
                                 'aliases: ["feedback-alpha"]\n'))
    alpha.write_text(public_topic(
        "feedback-alpha", 2, "Superseded duplicate rule.",
        'status: superseded\nsuperseded_by: feedback-beta\naliases: ["retired-alpha"]\n',
    ))
    gamma.write_text(public_topic("feedback-gamma", 3, "Third rule staying active."))
    (kit.store / "MEMORY.md").write_text("# Index\n\n- `topics/feedback/feedback-beta.md` — beta\n"
                                         "- `topics/feedback/feedback-gamma.md` — gamma\n")
    kit.ok("snapshot", "--op", "normalize")
    before_alpha = alpha.read_bytes()
    before_beta = beta.read_bytes()
    before_gamma = gamma.read_bytes()

    # Without --confirm, --allow-public still refuses.
    no_confirm = kit.run("forget", alpha.stem, "--allow-public",
                         "--reason", "missing confirm", script=MEMORY_PY)
    assert no_confirm.returncode != 0 and "without --confirm" in no_confirm.stderr
    assert alpha.exists()

    proc = kit.ok("forget", alpha.stem, "--allow-public", "--confirm",
                  "--reason", "authorized cleanup of superseded public topic", script=MEMORY_PY)
    assert not alpha.exists()
    assert 'aliases: ["feedback-alpha", "retired-alpha"]' in beta.read_text()
    assert "  order: 2\n" in gamma.read_text()
    assert "  order: 3\n" not in gamma.read_text()
    for alias in ("feedback-alpha", "retired-alpha"):
        assert "Kept canonical rule." in kit.ok("read", alias, script=MEMORY_PY).stdout

    # Public projection regenerates and passes --check-store with contiguous orders 1..2.
    for flag in ("--write", "--check-store"):
        pub = subprocess.run(
            [sys.executable, str(publish_py), flag, "--repo", str(kit.workspace),
             "--store", str(kit.store)],
            capture_output=True, text=True, check=False,
        )
        assert pub.returncode == 0, pub.stdout + pub.stderr

    relative = alpha.relative_to(kit.store).as_posix()
    deletion, receipt = kit.ledger()[-2:]
    assert deletion["op"] == "forget" and deletion["md_deleted"] == [relative]
    expected_wrote = {
        path.relative_to(kit.store).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (beta, gamma)
    }
    assert deletion["wrote"] == expected_wrote
    assert receipt["op"] == "resolve-deletion" and receipt["resolves"] == deletion["hash"]
    assert receipt["hash"] in proc.stdout
    assert "audit.flags" not in json.loads(kit.run("doctor", "--json").stdout)["warn"]
    assert json.loads(kit.ok("verify", "--json").stdout)["bypasses"] == []

    # Restore deleted and compacted topics from pre-delete commit.
    for path in (alpha, beta, gamma):
        kit.ok("restore", path.relative_to(kit.store).as_posix(), "--at", receipt["recoverable_at"])
    assert alpha.read_bytes() == before_alpha
    assert beta.read_bytes() == before_beta
    assert gamma.read_bytes() == before_gamma
    kit.ok("verify")


def test_forget_allow_public_historical_compacts_orders(kit):
    publish_py = KIT / "scripts/publish.py"
    directory = kit.store / "topics/feedback"
    directory.mkdir(parents=True)
    (kit.store / "feedback-alpha.md").unlink()
    (kit.store / "indexes/MEMORY-host.md").write_text("# Host\n")

    def public_topic(slug: str, order: int, body: str, extra: str = "") -> str:
        return (
            f"---\nname: {slug}\ndescription: \"{slug} rule\"\nmetadata:\n"
            f"  type: feedback\n  scope: engineering\n  updated: 2026-10-01\n"
            f"  salience: normal\n  status: verified\n  publish: public\n"
            f"  agent: test-agent\n  order: {order}\n  separator: true\n"
            f"{extra}---\n\n# {slug}\n\n{body}\n"
        )

    old = directory / "feedback-alpha.md"
    kept = directory / "feedback-beta.md"
    old.write_text(public_topic("feedback-alpha", 1, "Retired public note.", "status: historical\n"))
    kept.write_text(public_topic("feedback-beta", 2, "Active public note."))
    (kit.store / "MEMORY.md").write_text("# Index\n\n- `topics/feedback/feedback-beta.md` — beta\n")
    kit.ok("snapshot", "--op", "normalize")

    kit.ok("forget", old.stem, "--allow-public", "--confirm",
           "--reason", "authorized cleanup of historical public topic", script=MEMORY_PY)
    assert not old.exists()
    assert "  order: 1\n" in kept.read_text()
    for flag in ("--write", "--check-store"):
        pub = subprocess.run(
            [sys.executable, str(publish_py), flag, "--repo", str(kit.workspace),
             "--store", str(kit.store)],
            capture_output=True, text=True, check=False,
        )
        assert pub.returncode == 0, pub.stdout + pub.stderr
    kit.ok("verify")


def test_forget_blocks_dangling_structured_links_and_grouped_index_hooks(kit):
    target, index = structured_forget_fixture(kit, "historical")
    beta = target.with_name("feedback-beta.md")
    beta.write_text(TOPIC.format(slug=beta.stem, desc="beta",
                                body="See [alpha](feedback-alpha.md) and [[retired-alpha]]."))
    index.write_text("- `topics/feedback/{feedback-alpha,feedback-beta}.md` — both\n")
    kit.ok("snapshot", "--op", "normalize")
    proc = kit.run("forget", target.stem, "--confirm", script=MEMORY_PY)
    assert proc.returncode == 1
    assert "topics/feedback/feedback-beta.md: link" in proc.stderr
    assert "MEMORY.md: grouped hook" in proc.stderr
    assert target.exists()


def test_forget_blocks_dangling_wiki_links_in_index(kit):
    target, index = structured_forget_fixture(kit, "historical")
    index.write_text("# Index\n\n- [[feedback-alpha]] — alpha rule\n")
    kit.ok("snapshot", "--op", "normalize")
    before = kit.ledger()
    proc = kit.run("forget", target.stem, "--confirm", script=MEMORY_PY)
    assert proc.returncode == 1
    assert "MEMORY.md: link to feedback-alpha" in proc.stderr
    assert target.exists() and kit.ledger() == before


def test_forget_rolls_back_topics_and_routes_when_recording_fails(kit, monkeypatch):
    target, index = structured_forget_fixture(kit, "historical")
    kit.ok("snapshot", "--op", "normalize")
    before = target.read_bytes(), index.read_bytes()
    for key, value in kit.env.items():
        if key in {"HOME", "MEMCTL_AGENT"} or key.startswith("SHARED_MEMORY_"):
            monkeypatch.setenv(key, value)
    memctl = load_memctl()
    resolve = memctl._resolve_deletion

    def fail_once(*args):
        monkeypatch.setattr(memctl, "_resolve_deletion", resolve)
        raise OSError("injected receipt failure")

    monkeypatch.setattr(memctl, "_resolve_deletion", fail_once)
    with pytest.raises(OSError, match="injected receipt failure"):
        memctl.cmd_forget_topic([target.stem, "--confirm", "--reason", "test"])
    assert (target.read_bytes(), index.read_bytes()) == before
    assert [entry["op"] for entry in kit.ledger()[-3:]] == ["forget", "restore", "resolve-deletion"]
    assert "audit.flags" not in json.loads(kit.run("doctor", "--json").stdout)["warn"]
    kit.ok("verify")


def test_forget_rolls_back_consistently_when_ledger_append_fails_after_git_commit(kit, monkeypatch):
    target, index = structured_forget_fixture(kit, "historical")
    kit.ok("snapshot", "--op", "normalize")
    before = target.read_bytes(), index.read_bytes()
    for key, value in kit.env.items():
        if key in {"HOME", "MEMCTL_AGENT"} or key.startswith("SHARED_MEMORY_"):
            monkeypatch.setenv(key, value)
    memctl = load_memctl()
    orig_append = memctl.ledger_append
    calls = {"n": 0}

    def fail_first_append(entry):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("injected ledger_append failure")
        return orig_append(entry)

    monkeypatch.setattr(memctl, "ledger_append", fail_first_append)
    with pytest.raises(OSError, match="injected ledger_append failure"):
        memctl.cmd_forget_topic([target.stem, "--confirm", "--reason", "test"])
    assert (target.read_bytes(), index.read_bytes()) == before
    assert [entry["op"] for entry in kit.ledger()[-3:]] == ["forget", "restore", "resolve-deletion"]
    # Store, history HEAD, and ledger stay aligned so subsequent forget/verify succeed.
    memctl._deletion_ledger()
    kit.ok("verify")
    kit.ok("forget", target.stem, "--confirm", "--reason", "retry after rollback", script=MEMORY_PY)
    assert not target.exists()
    kit.ok("verify")


def test_doctor_reports_a_schema_valid_direct_write_as_a_failure(kit):
    path = kit.store / 'feedback-alpha.md'
    path.write_text(path.read_text() + '\nBypassed the write owner.\n')
    for snapshotted in (False, True):
        if snapshotted:
            kit.ok('snapshot', '--reason', 'direct edit captured by timer')
        report = json.loads(kit.run('doctor', '--json').stdout)
        check = next((row for row in report['checks'] if row['id'] == 'history.verify'), None)
        assert check is not None and check['status'] == 'FAIL', report['fail']
        assert 'feedback-alpha.md' in check['detail']


@pytest.mark.parametrize('damage', ['remove', 'change', 'extra'])
def test_index_view_checks_the_files_not_only_its_manifest(kit, damage):
    view = kit.tmp / 'vector-view'
    kit.ok('index-view', '--output', str(view))
    copied = view / 'feedback-alpha.md'
    if damage == 'remove':
        copied.unlink()
    elif damage == 'change':
        copied.write_text('corrupted staging content')
    else:
        (view / 'unexpected.md').write_text('unreviewed extra context')
    proc = kit.run('index-view', '--output', str(view), '--check', '--json')
    assert proc.returncode == 1, proc.stdout
    assert json.loads(proc.stdout)['status'] == 'STALE'


@pytest.mark.parametrize('alias', [False, True])
def test_index_view_refuses_an_ancestor_of_the_store(kit, alias):
    output = kit.store.parent
    if alias:
        output = kit.tmp / 'parent-alias'
        output.symlink_to(kit.store.parent, target_is_directory=True)
    before = (kit.store / 'feedback-alpha.md').read_bytes()
    proc = kit.run('index-view', '--output', str(output))
    assert proc.returncode != 0, 'an ancestor output would replace and delete the source store'
    assert 'outside the shared store' in proc.stderr
    assert (kit.store / 'feedback-alpha.md').read_bytes() == before


def test_doctor_does_not_warn_about_an_explicit_public_projection(kit):
    body = '- This deliberately public rule may appear in the generated assistant memory.'
    kit.ok('update', 'feedback-alpha', '--body-file', kit.body(body), '--publish', 'public')
    (kit.workspace / 'MEMORY.md').write_text('# Memory\n\n' + body + '\n')
    assert doctor(kit)['context.openclaw.no_shared_text']['status'] == 'OK'
    kit.ok('update', 'feedback-alpha', '--publish', 'private')
    assert doctor(kit)['context.openclaw.no_shared_text']['status'] == 'WARN'


def test_structured_public_write_checks_layout_before_mutation(tmp_path, monkeypatch):
    memory = load_memory_py()
    root = tmp_path / "store"
    folder = root / "topics" / "feedback"
    folder.mkdir(parents=True)
    monkeypatch.setattr(memory, "DEFAULT_ROOT", root)
    monkeypatch.setenv("SHARED_MEMORY_STATE", str(tmp_path / "state"))
    index = root / "MEMORY.md"
    index.write_text(memory.generate_index(root))
    before = index.read_bytes()
    path = folder / "feedback-layout.md"
    body = tmp_path / "body.md"
    parser = memory.build_parser()
    args = parser.parse_args(["add", path.stem, "--summary", "Layout", "--scope", "engineering",
                              "--publish", "public", "--body-file", str(body)])
    for layout, error in [("", "metadata.order"), ("  order: 0", "metadata.order"),
                          ("  order: 1", "metadata.separator")]:
        body.write_text(f"---\nmetadata:\n{layout}\n---\n# Rule\n")
        with pytest.raises(SystemExit, match=error):
            memory.cmd_add(args)
        assert not path.exists() and index.read_bytes() == before
    body.write_text("---\nmetadata:\n  order: 1\n  separator: true\n---\n# Rule\n")
    assert memory.cmd_add(args) == 0
    saved = path.read_bytes()
    body.write_text("---\nmetadata:\n  separator: bad\n---\n# Rule\n")
    with pytest.raises(SystemExit, match="metadata.separator"):
        memory.cmd_update(parser.parse_args(["update", path.stem, "--body-file", str(body)]))
    assert path.read_bytes() == saved


def test_structured_topic_writes_keep_aliases_and_route_by_type(tmp_path, monkeypatch):
    memory = load_memory_py()
    root = tmp_path / "store"
    folder = root / "topics" / "feedback"
    folder.mkdir(parents=True)
    path = folder / "feedback-example.md"
    path.write_text(TOPIC.format(slug=path.stem, desc="Example", body="Current body")
                    .replace("  agent: test-agent\n", '  agent: test-agent\naliases: ["old-name"]\n'))
    monkeypatch.setattr(memory, "DEFAULT_ROOT", root)
    monkeypatch.setenv("SHARED_MEMORY_STATE", str(tmp_path / "state"))
    (root / "MEMORY.md").write_text(memory.generate_index(root))
    assert memory.topic_path(root, "old-name") == path
    parser = memory.build_parser()
    update = parser.parse_args(["update", "old-name", "--summary", "Updated"])
    assert memory.cmd_update(update) == 0
    assert memory.topic_path(root, "old-name") == path
    assert memory.cmd_archive(parser.parse_args(["archive", path.stem, "--reason", "Recorded"])) == 0
    fields, meta, body = memory.split_frontmatter(path.read_text())
    assert fields["status"] == "historical" and fields["reason"] == "Recorded"
    assert meta["status"] == "verified" and body.strip() == "Current body"
    assert memory.cmd_doctor(parser.parse_args(["doctor"])) == 0
    assert not (root / "archive").exists()


def test_inject_success_stdout_stays_within_byte_budget(kit):
    for name, body in [('fits', '中文字' * 20), ('oversized', '中文字' * 400)]:
        kit.ok("add", f"feedback-worker-{name}", "--scope", "engineering",
               "--status", "verified", "--summary", name, "--body-file", kit.body(body),
               script=MEMORY_PY)
    proc = kit.ok("inject", "--audience", "worker", "--max-bytes", "330", script=MEMORY_PY)
    assert "## feedback-worker-fits" in proc.stdout
    assert len(proc.stdout.encode("utf-8")) <= 330
    assert "feedback-worker-oversized" in proc.stderr


def retention_store(kit, state="historical", publish="private", *, recent=False, alias=True):
    target, index = structured_forget_fixture(kit, state, publish)
    target.write_text(target.read_text().replace('aliases: ["retired-alpha"]',
                      'archived_at: 2000-01-01\naliases: []').replace("2026-10-01", "2000-01-01"))
    import shutil
    shutil.rmtree(kit.store / "indexes")
    (kit.store / "archive").rmdir()
    index.write_text(load_memory_py().generate_index(kit.store))
    if state == "superseded":
        beta = target.with_name("feedback-beta.md")
        text = TOPIC.format(slug=beta.stem, desc="replacement", body="new")
        if alias:
            text = text.replace("\n---\n", '\naliases: ["feedback-alpha"]\n---\n', 1)
        beta.write_text(text)
    env = kit.env.copy()
    if not recent:
        env["GIT_COMMITTER_DATE"] = "2000-01-02T00:00:00Z"
    kit.ok("snapshot", "--op", "archive", env=env)
    return target


@pytest.mark.parametrize("state", ["historical", "superseded"])
def test_private_retention_receipt_and_restore(kit, state):
    target = retention_store(kit, state)
    original = target.read_bytes()
    kit.ok("retention", "--scheduled")
    assert not (kit.state / "retention.json").exists()
    assert "1 ready" in kit.ok("retention").stdout and target.exists()
    (kit.state / "retention.enabled").touch()
    kit.ok("retention", "--scheduled")
    report = json.loads((kit.state / "retention.json").read_text())
    assert report["finished"] and not target.exists()
    deletion, receipt = kit.ledger()[-2:]
    assert deletion["op"] == "forget" and receipt["resolves"] == deletion["hash"]
    assert report["deleted"][0]["receipt"] == receipt["hash"]
    assert list((kit.state / "bundles").glob("*.bundle"))
    kit.ok("restore", report["deleted"][0]["path"], "--at", receipt["recoverable_at"])
    assert target.read_bytes() == original
    kit.ok("verify", "--since", "30")


@pytest.mark.parametrize("options", [
    {"publish": "public"}, {"publish": None}, {"recent": True}, {"state": "active"},
    {"state": "superseded", "alias": False}, {"publish": "public\n  publish: private"},
])
def test_retention_refuses_unsafe_records(kit, options):
    target = retention_store(kit, **options)
    assert "0 ready" in kit.ok("retention", "--apply").stdout
    assert target.exists()


def test_retention_checks_freshness_inside_forget(kit):
    target = retention_store(kit)
    head = kit.git("rev-parse", "HEAD").strip()
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    for expected, sha in [(head, "0" * 64), ("0" * 40, digest)]:
        result = kit.run("forget", target.stem, "--confirm", "--retire-head", expected,
                         "--retire-sha256", sha, script=MEMORY_PY)
        assert result.returncode and "stale or unsafe" in result.stderr
        assert target.exists()


def test_retention_holds_inbound_link(kit):
    target = retention_store(kit)
    peer = target.with_name("feedback-peer.md")
    peer.write_text(TOPIC.format(slug=peer.stem, desc="peer", body="See [[feedback-alpha]]."))
    kit.ok("snapshot", "--op", "archive")
    assert "0 ready" in kit.ok("retention").stdout
    assert target.exists()


def test_retention_freshness_missing_or_stale(kit):
    (kit.state / "retention.enabled").touch()
    for report in [{}, {"finished": "2000-01-01T00:00:00Z"}]:
        (kit.state / "retention.json").write_text(json.dumps(report))
        result = kit.run("doctor")
        assert result.returncode and re.search(r"FAIL\s+retention.fresh", result.stdout)


def test_retention_preflight_failure_preserves_last_finished_report(kit):
    """A failed retention preflight must not clobber the previous finished retention report."""
    target = retention_store(kit, "historical")
    (kit.state / "retention.enabled").touch()
    prior = {
        "started": "2026-12-28T03:47:00+08:00",
        "finished": "2026-12-28T03:47:05+08:00",
        "head": "deadbeef",
        "rows": [],
        "deleted": [],
    }
    (kit.state / "retention.json").write_text(json.dumps(prior))
    # Introduce an unreceipted direct edit committed via snapshot so verify --since 30 fails.
    peer = target.with_name("feedback-unreceipted.md")
    peer.write_text(TOPIC.format(slug=peer.stem, desc="unreceipted", body="direct write"))
    kit.ok("snapshot", "--op", "update")
    result = kit.run("retention", "--scheduled")
    assert result.returncode != 0 and "preflight failed" in result.stderr
    assert target.exists()
    preserved = json.loads((kit.state / "retention.json").read_text())
    assert preserved["finished"] == prior["finished"]


def test_recall_stats_cache_incremental_append_and_rewrite_safety(tmp_path):
    """Incremental recall cache matches full build_stats across appends, rewrites, and truncation."""
    sys.path.insert(0, str(KIT / "scripts"))
    import importlib
    recall_mod = importlib.import_module("recall")
    log = tmp_path / "recall.jsonl"
    cache = tmp_path / "recall-v1-test.json"
    ev1 = {"ts": "2026-11-01T10:00:00+08:00", "source": "python-search", "topics": ["feedback-a", "feedback-b"]}
    ev2 = {"ts": "2026-12-05T12:00:00+08:00", "source": "openclaw-supplement", "topics": ["feedback-a"]}
    ev3 = {"ts": "2026-12-06T12:00:00+08:00", "source": "python-read", "topics": ["feedback-c"]}
    log.write_text(json.dumps(ev1) + "\n", encoding="utf-8")

    # Cold build
    s1 = recall_mod.load_stats_cached(log, cache_path=cache)
    expected1 = recall_mod.build_stats(recall_mod.events(log))
    assert {k: s1[k] for k in ("coverage", "sources", "topics")} == {k: expected1[k] for k in ("coverage", "sources", "topics")}

    # Append 2 events in fresh process (clear in-memory cache)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(ev2) + "\n" + json.dumps(ev3) + "\n")
    recall_mod._STATS_MEM_CACHE.clear()
    s2 = recall_mod.load_stats_cached(log, cache_path=cache)
    expected2 = recall_mod.build_stats(recall_mod.events(log))
    assert {k: s2[k] for k in ("coverage", "sources", "topics")} == {k: expected2[k] for k in ("coverage", "sources", "topics")}

    # In-place rewrite with larger content (same inode, different tail anchor) must trigger full rebuild
    ev4 = {"ts": "2026-12-07T08:00:00+08:00", "source": "python-search", "topics": ["feedback-z", "feedback-y", "feedback-x"]}
    log.write_text(json.dumps(ev4) + "\n" + json.dumps(ev4) + "\n" + json.dumps(ev4) + "\n" + json.dumps(ev4) + "\n", encoding="utf-8")
    recall_mod._STATS_MEM_CACHE.clear()
    s3 = recall_mod.load_stats_cached(log, cache_path=cache)
    expected3 = recall_mod.build_stats(recall_mod.events(log))
    assert {k: s3[k] for k in ("coverage", "sources", "topics")} == {k: expected3[k] for k in ("coverage", "sources", "topics")}
    assert "feedback-a" not in s3["topics"] and s3["topics"]["feedback-z"]["count"] == 4


def test_retention_follows_chained_superseded_successors(kit):
    """Chained merges (alpha -> beta -> gamma) must not deadlock private retention."""
    alpha = retention_store(kit, "superseded")
    beta = alpha.with_name("feedback-beta.md")
    gamma = alpha.with_name("feedback-gamma.md")
    beta.write_text(
        "---\n"
        "name: feedback-beta\n"
        'description: "intermediate"\n'
        "status: superseded\n"
        "superseded_by: feedback-gamma\n"
        "archived_at: 2000-01-01\n"
        "aliases: []\n"
        "metadata:\n"
        "  type: feedback\n"
        "  updated: 2000-01-01\n"
        "  scope: engineering\n"
        "  salience: normal\n"
        "  status: superseded\n"
        "  publish: private\n"
        "  agent: test\n"
        "  superseded_by: feedback-gamma\n"
        "---\n\n# intermediate\n\nold\n"
    )
    gamma.write_text(
        TOPIC.format(slug="feedback-gamma", desc="final", body="merged").replace(
            "\n---\n", '\naliases: ["feedback-beta", "feedback-alpha"]\n---\n', 1
        )
    )
    (kit.store / "MEMORY.md").write_text(load_memory_py().generate_index(kit.store))
    env = kit.env.copy()
    env["GIT_COMMITTER_DATE"] = "2000-01-02T00:00:00Z"
    kit.ok("snapshot", "--op", "archive", env=env)

    # First apply removes alpha (unblocking beta's only inbound superseded_by ref).
    first = kit.ok("retention", "--apply").stdout
    assert "1 ready" in first and not alpha.exists() and beta.exists()
    # Second apply removes beta now that alpha is gone.
    second = kit.ok("retention", "--apply").stdout
    assert "1 ready" in second and not beta.exists() and gamma.exists()
    kit.ok("verify", "--since", "30")


def test_structured_pins_survive_midnight_and_detect_real_edits(tmp_path, monkeypatch):
    memory = load_memory_py()
    root = tmp_path / "store"
    folder = root / "topics" / "feedback"
    folder.mkdir(parents=True)
    path = folder / "feedback-pinned.md"
    topic = TOPIC.format(slug=path.stem, desc="Pinned rule", body="Body")
    path.write_text(topic.replace("metadata:", "index_pin: true\nmetadata:"))
    monkeypatch.setattr(memory, "DEFAULT_ROOT", root)
    monkeypatch.setenv("SHARED_MEMORY_STATE", str(tmp_path / "state"))
    doctor = memory.build_parser().parse_args(["doctor"])

    class Clock(memory.dt.date):
        day_offset = 0

        @classmethod
        def today(cls):
            return cls(2026, 12, 26 + cls.day_offset)

    monkeypatch.setattr(memory.dt, "date", Clock)
    index = root / "MEMORY.md"
    regenerate = memory.build_parser().parse_args(["regenerate-index"])
    assert memory.cmd_regenerate_index(regenerate) == 0
    assert memory.wrote(regenerate) == ["MEMORY.md"]
    assert memory.WRITE_RECEIPTS["MEMORY.md"] == hashlib.sha256(index.read_bytes()).hexdigest()
    assert "Pinned rule" in index.read_text()
    assert memory.cmd_doctor(doctor) == 0
    Clock.day_offset = 1
    assert memory.cmd_doctor(doctor) == 0
    path.write_text(path.read_text().replace("Pinned rule", "Edited rule"))
    assert memory.cmd_doctor(doctor) == 1


@pytest.mark.parametrize("fresh_process", [False, True])
def test_recall_refresh_reuses_search_corpus(tmp_path, monkeypatch, fresh_process):
    memory = load_memory_py()
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.delenv("SHARED_MEMORY_NO_CACHE", raising=False)
    log = tmp_path / "recall.jsonl"
    monkeypatch.setenv("SHARED_MEMORY_RECALL_LOG", str(log))
    root = tmp_path / "store"
    topic = root / "topics/feedback/feedback-alpha.md"
    topic.parent.mkdir(parents=True)
    topic.write_text(TOPIC.format(slug=topic.stem, desc="alpha", body="first"))
    records, moved, _ = memory._load_search_corpus(root, True)
    cache = memory._search_cache_path(root)
    inode = cache.stat().st_ino
    log.write_text(json.dumps({"ts": "2026-01-01T00:00:00Z", "source": "python-search",
                               "topics": [topic.stem]}) + "\n")
    if fresh_process:
        memory._SEARCH_MEM_CACHE.clear()
    with monkeypatch.context() as patch:
        patch.setattr(memory, "split_frontmatter", lambda _: pytest.fail("reparsed unchanged topic"))
        current, aliases, stats = memory._load_search_corpus(root, True)
    assert (current, aliases) == (records, moved)
    assert stats["topics"][topic.stem]["count"] == 1
    assert cache.stat().st_ino == inode
    log.unlink()
    assert not memory._load_search_corpus(root, True)[2]["topics"]
    stamp = topic.stat().st_mtime_ns
    replacement = tmp_path / "replacement"
    replacement.write_text(topic.read_text().replace("first", "other"))
    replacement.replace(topic)
    os.utime(topic, ns=(stamp, stamp))
    assert "other" in memory._load_search_corpus(root, True)[0][0]["text"]


def test_vector_view_reads_active_source_once(tmp_path, monkeypatch):
    memctl = load_memctl()
    monkeypatch.syspath_prepend(str(KIT / "scripts"))
    root = tmp_path / "memory"
    page = root / "topics/feedback/feedback-one.md"
    page.parent.mkdir(parents=True)
    page.write_text(TOPIC.format(slug=page.stem, desc="one", body="current\n<!-- historical-topic:start -->\nold"))
    monkeypatch.setattr(memctl, "STORE", root)
    reads = []
    original = Path.open

    def track(self, *args, **kwargs):
        if self == page:
            reads.append(self)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", track)
    view = tmp_path / "view"
    assert memctl.cmd_index_view(["--output", str(view)]) == 0
    assert (view / page.name).read_text().endswith("current\n")
    assert len(reads) == 1
