"""Pin OpenClaw's distinct context profiles and lazy capabilities (#380)."""
import os
import shutil
from pathlib import Path

import pytest

from clawock.context.assembly import (
    assemble,
    audit,
    compare_prompt_reports,
    load_manifest,
    profile_names,
    verify_prompt_report,
)


ROOT = Path(__file__).resolve().parents[1]
CRON = ["AGENTS.md", "SOUL.md", "TOOLS.md", "IDENTITY.md", "USER.md"]
INTERACTIVE = [*CRON, "HEARTBEAT.md", "MEMORY.md"]
EXCLUDED = ["MEMORY.md", "HEARTBEAT.md", "BOOTSTRAP.md"]


@pytest.fixture
def openclaw_workspace(tmp_path):
    fixture = ROOT / "tests/fixtures/openclaw-context"
    for name in set(INTERACTIVE + EXCLUDED):
        shutil.copyfile(fixture / name, tmp_path / name)
    (tmp_path / "memory").mkdir()
    (tmp_path / "skills").symlink_to(ROOT / "skills", target_is_directory=True)
    return tmp_path


def test_openclaw_profiles_distinguish_chat_cron_and_heartbeat(openclaw_workspace):
    manifest = load_manifest()
    assert manifest["profiles"]["isolated-cron"]["bootstrap"] == CRON
    assert manifest["profiles"]["isolated-cron"]["excluded"] == EXCLUDED
    assert manifest["profiles"]["interactive"]["bootstrap"] == INTERACTIVE
    assert manifest["profiles"]["heartbeat-light"]["bootstrap"] == ["HEARTBEAT.md"]
    assert set(profile_names()) == {
        "interactive", "isolated-cron", "heartbeat-full", "heartbeat-light",
        "bootstrap-pending", "subagent",
    }
    for profile in profile_names():
        result = audit(openclaw_workspace, profile=profile)
        assert result["ok"], result


def test_portable_assembler_is_exact_and_skills_are_lazy(tmp_path):
    for name in dict.fromkeys(INTERACTIVE + EXCLUDED):
        (tmp_path / name).write_text(f"body:{name}", encoding="utf-8")
    (tmp_path / "memory").mkdir()
    skill = tmp_path / "skills" / "demo" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("skill body", encoding="utf-8")

    plain = assemble(tmp_path)
    assert [doc.name for doc in plain.documents] == CRON
    assert all(name not in plain.text for name in EXCLUDED)
    assert "skill body" not in plain.text

    selected = assemble(tmp_path, skills=["demo"])
    assert "skill body" in selected.text

    chat = assemble(tmp_path, profile="interactive")
    assert [doc.name for doc in chat.documents] == INTERACTIVE
    heartbeat = assemble(tmp_path, profile="heartbeat-light")
    assert [doc.name for doc in heartbeat.documents] == ["HEARTBEAT.md"]


def test_missing_bootstrap_is_a_named_failure(tmp_path):
    with pytest.raises(ValueError, match="AGENTS.md"):
        assemble(tmp_path)


def test_audit_fails_when_lazy_memory_or_skill_capability_would_be_lost(tmp_path):
    for name in CRON:
        (tmp_path / name).write_text(f"body:{name}")
    result = audit(tmp_path, profile="isolated-cron")

    assert not result["ok"]
    assert result["missing_capabilities"] == ["skills", "memory"]
    assert result["missing_local_projections"] == ["MEMORY.md"]


def test_prompt_report_comparison_catches_tool_capability_loss():
    report = {
        "injectedWorkspaceFiles": [
            {"name": name, "missing": False, "rawChars": 10,
             "injectedChars": 10, "truncated": False}
            for name in CRON
        ],
        "skills": {"hash": "skill-hash", "entries": [{"name": "trading"}]},
        "tools": {"entries": [
            {"name": "read", "summaryHash": "r", "schemaHash": "r1"},
            {"name": "memory_search", "summaryHash": "m", "schemaHash": "m1"},
        ]},
    }
    assert compare_prompt_reports(
        report, report, profile="isolated-cron"
    )["ok"]

    narrowed = {**report, "tools": {"entries": report["tools"]["entries"][:1]}}
    result = compare_prompt_reports(report, narrowed, profile="isolated-cron")
    assert not result["ok"]
    assert not result["checks"]["tool_contracts"]


def _report(profile_files, *, skills=("trading",), provider=None,
            session_key=None, tools=("read", "memory_search")):
    payload = {
        "injectedWorkspaceFiles": [
            {"name": name, "missing": False, "rawChars": 10,
             "injectedChars": 10, "truncated": False}
            for name in profile_files
        ],
        "skills": {
            "hash": "skill-hash" if skills else "empty",
            "entries": [{"name": name} for name in skills],
        },
        "tools": {"entries": [
            {"name": name, "summaryHash": name, "schemaHash": f"{name}-1"}
            for name in tools
        ]},
    }
    if provider:
        payload["provider"] = provider
    if session_key:
        payload["sessionKey"] = session_key
    return payload


def test_a_backend_that_delegates_skills_is_not_a_capability_regression():
    """claude-cli receives the catalog as a plugin, so its report shows zero.

    Comparing it against a system-prompt backend used to read as "the agent
    lost 29 skills and 5 tools", which is a deliberate runtime rule, not a
    regression. The pair must be rejected as uncomparable instead.
    """
    delegated = _report(
        INTERACTIVE, skills=(), provider="claude-cli",
        session_key="agent:main:openclaw-weixin:direct:peer@im.wechat",
        tools=("memory_search",),
    )
    in_prompt = _report(
        INTERACTIVE, provider="minimax", session_key="agent:main:main")

    result = compare_prompt_reports(delegated, in_prompt, profile="interactive")

    assert not result["ok"]
    assert not result["comparable"]
    assert not result["checks"]["backend_dialect"]
    assert not result["checks"]["session_family"]
    # The capability checks must abstain rather than blame the runtime rule.
    assert result["checks"]["skills_catalog"] is None
    assert result["checks"]["tool_contracts"] is None
    assert result["unattributable"] == ["skills_catalog", "tool_contracts"]
    assert result["before"]["skills_delivery"] == "runtime-plugin"
    assert result["after"]["skills_delivery"] == "system-prompt"


def test_two_accounts_on_one_backend_stay_comparable():
    """Live cron alternates `minimax` and `minimax-2` with the same surface.

    A gate keyed on the raw provider string would redden a schedule that is
    working, so the dialect — not the account — decides comparability.
    """
    before = _report(CRON, provider="minimax",
                     session_key="agent:main:cron:11111111-job-a")
    after = _report(CRON, provider="minimax-2",
                    session_key="agent:main:cron:22222222-job-b")

    result = compare_prompt_reports(before, after, profile="isolated-cron")

    assert result["comparable"]
    assert result["ok"], result["checks"]
    assert result["before"]["family"] == result["after"]["family"] == "cron"


def test_verify_fails_a_session_that_silently_lost_its_skills():
    """One report had nowhere to fail: audit sees the workspace, compare needs a pair."""
    healthy = _report(INTERACTIVE, provider="minimax",
                      session_key="agent:main:main")
    assert verify_prompt_report(healthy, profile="interactive")["ok"]

    stripped = _report(INTERACTIVE, skills=(), provider="minimax",
                       session_key="agent:main:main")
    result = verify_prompt_report(stripped, profile="interactive")
    assert not result["ok"]
    assert result["checks"]["skills_present"] is False
    assert result["unverified"] == []

    # The same empty catalog on a delegating backend is not evidence either way.
    delegated = _report(INTERACTIVE, skills=(), provider="claude-cli",
                        session_key="agent:main:openclaw-weixin:direct:peer")
    delegated_result = verify_prompt_report(delegated, profile="interactive")
    assert delegated_result["ok"]
    assert delegated_result["checks"]["skills_present"] is None
    assert delegated_result["unverified"] == ["skills_present"]


def test_verify_fails_a_report_that_does_not_match_the_claimed_profile():
    cron_run = _report(CRON, provider="minimax",
                       session_key="agent:main:cron:33333333-job-c")
    assert verify_prompt_report(cron_run, profile="isolated-cron")["ok"]

    result = verify_prompt_report(cron_run, profile="interactive")
    assert not result["ok"]
    assert result["checks"]["bootstrap_files"] is False

    truncated = _report(INTERACTIVE, provider="minimax",
                        session_key="agent:main:main")
    truncated["injectedWorkspaceFiles"][0]["truncated"] = True
    assert not verify_prompt_report(truncated, profile="interactive")["ok"]


# Named so the runtime does NOT resurrect them. The docs are only truthful while
# these stay gone, so the check runs in the opposite direction.
CONTEXT_RETIRED = ("scripts",)


def _context_docs():
    fixture = ROOT / "tests/fixtures/openclaw-context"
    return [(path.name, path.read_text(encoding="utf-8"))
            for path in sorted(fixture.glob("*.md"))]


def _repo_paths(body):
    """Backticked tokens that claim to be a path in this repository.

    A token qualifies only when its first segment is a top-level entry that
    exists (or is one we assert is gone). Prose full of slashes — `加仓/减仓`,
    `America/New_York`, `action/date/shares/price` — is not a claim about the
    tree, and neither is a `YYYY-MM-DD` naming convention.
    """
    import re

    roots = {entry.name for entry in ROOT.iterdir()} | set(CONTEXT_RETIRED)
    for token in re.findall(r"`([^`\s]+/[^`\s]*)`", body):
        token = token.rstrip(".,;:)")
        if token.split("/", 1)[0] not in roots:
            continue
        if re.search(r"[A-Z]{2,}|[*{}<>]", token):
            continue
        yield token


def test_every_path_the_injected_context_names_still_exists():
    """A moved file silently makes the model's map wrong; nothing else catches it.

    These documents are the agent's only description of where things are. When a
    path in them dies, no job fails — the model follows a dead route and
    improvises, one run at a time.

    "Exists" means present in the checkout OR gitignored. The second half is not
    a loophole: `memory/.tmp/` and the dashboard payloads are runtime-generated
    on purpose, and requiring them to be committed would push generated state
    back into the repository. A path that is neither present nor generated is
    the dead one.
    """
    import subprocess

    candidates = {token for _, body in _context_docs() for token in _repo_paths(body)
                  if not any(token.startswith(dead) for dead in CONTEXT_RETIRED)}
    missing = sorted(token for token in candidates if not (ROOT / token).exists())
    if missing:
        ignored = subprocess.run(
            ["git", "check-ignore", "--stdin"], cwd=ROOT, input="\n".join(missing),
            capture_output=True, text=True).stdout.split()
        missing = [token for token in missing if token.rstrip("/") not in
                   {line.rstrip("/") for line in ignored}]
    assert not missing, (
        "injected context points at paths that are neither present nor generated:\n"
        + "\n".join(missing))

    for dead in CONTEXT_RETIRED:
        assert not (ROOT / dead).exists(), (
            f"{dead} is back, and the injected context tells the runtime it is gone")


def test_every_command_the_injected_context_names_exists():
    """Same failure mode as the paths, one layer up: a renamed subcommand.

    Checked against what the CLI actually accepts — the packaged-utility set it
    dispatches on, plus the subcommand choices its own `--help` advertises — so
    this cannot drift from the real interface the way a hand-kept list would.
    """
    import importlib.metadata
    import re
    import subprocess
    import sys

    from clawock.cli import PACKAGED_UTILITIES

    usage = subprocess.run(
        [sys.executable, "-m", "clawock", "--help"], cwd=ROOT,
        capture_output=True, text=True, timeout=60,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    ).stdout
    choices = re.search(r"\{([a-z0-9,-]+)\}", usage)
    accepted = set(PACKAGED_UTILITIES) | set(choices.group(1).split(",") if choices else [])
    assert "brief" in accepted and "dashboard-build" in accepted, usage[:400]

    installed = {ep.name for ep in importlib.metadata.entry_points(group="console_scripts")}
    unknown = []
    for name, body in _context_docs():
        for command in sorted(set(re.findall(r"`clawock ([a-z][a-z0-9-]+)", body))):
            if command not in accepted:
                unknown.append(f"{name}: clawock {command}")
        # A command ends at its closing backtick or before its arguments.
        # `clawock-dsh@0.4.1` is the npm package at a version, not a command
        # (the 2026-10-26 dreaming promotion quoted one into MEMORY.md).
        for command in sorted(set(re.findall(r"`(clawock-[a-z-]+)(?=[`\s])", body))):
            if command not in installed:
                unknown.append(f"{name}: {command}")
    assert not unknown, ("injected context names commands that do not exist:\n"
                         + "\n".join(unknown))


def _bootstrap_workspace(root):
    for name in dict.fromkeys(INTERACTIVE + EXCLUDED):
        (root / name).write_text(f"body:{name}", encoding="utf-8")


def test_a_skill_name_cannot_read_outside_the_workspace(tmp_path):
    """#3445: `skills=['../..']` inlined a parent-directory SKILL.md.

    `assemble_explicit` has refused this shape since #427; the profile
    assembler must apply the same containment to a caller-supplied skill name.
    """
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _bootstrap_workspace(workspace)
    (tmp_path / "SKILL.md").write_text("OUTSIDE", encoding="utf-8")
    with pytest.raises(ValueError, match="context path escapes workspace"):
        assemble(workspace, skills=["../.."])


def test_a_skill_symlink_cannot_read_outside_the_workspace(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / "skills").mkdir(parents=True)
    _bootstrap_workspace(workspace)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "SKILL.md").write_text("LINKED_OUTSIDE", encoding="utf-8")
    os.symlink(outside, workspace / "skills" / "evil-link")
    with pytest.raises(ValueError, match="context path escapes workspace"):
        assemble(workspace, skills=["evil-link"])


def test_a_skill_symlink_inside_the_workspace_is_still_usable(tmp_path):
    workspace = tmp_path / "ws"
    skill = workspace / "skills" / "demo" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    _bootstrap_workspace(workspace)
    skill.write_text("skill body", encoding="utf-8")
    os.symlink(workspace / "skills" / "demo", workspace / "skills" / "alias")
    assert "skill body" in assemble(workspace, skills=["alias"]).text


def test_local_memory_is_optional_when_missing_but_used_when_available(tmp_path):
    for name in INTERACTIVE[:-1]:
        (tmp_path / name).write_text(f"body:{name}")
    (tmp_path / "skills").mkdir()
    (tmp_path / "memory").mkdir()

    report = audit(tmp_path, profile="interactive")
    assert report["ok"]
    assert report["missing_local_projections"] == ["MEMORY.md"]
    assert [doc.name for doc in assemble(tmp_path, profile="interactive").documents] == INTERACTIVE[:-1]

    projection = tmp_path / "MEMORY.md"
    projection.write_text("generated memory\n")
    bundle = assemble(tmp_path, profile="interactive")
    assert bundle.documents[-1].text == "generated memory\n"

    projection.write_text("")
    assert not audit(tmp_path, profile="interactive")["ok"]
    with pytest.raises(ValueError, match="MEMORY.md is empty"):
        assemble(tmp_path, profile="interactive")


def test_assemble_explicit_and_skills_dedupe_by_resolved_path(tmp_path):
    """#4207: path aliases (./, sub/../, in-workspace symlinks) pointing to the
    same file must enter the bundle and certificate only once."""
    from clawock.context.assembly import assemble_explicit

    (tmp_path / "a.md").write_text("hello world content here", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "link.md").symlink_to("a.md")

    deduped = assemble_explicit(tmp_path, ("a.md", "./a.md", "sub/../a.md", "link.md"))
    single = assemble_explicit(tmp_path, ("a.md",))
    assert [doc.name for doc in deduped.documents] == ["a.md"]
    assert deduped.text == single.text
    assert deduped.certificate() == single.certificate()

    # Skill symlink aliases inside the workspace also dedupe by resolved path.
    _bootstrap_workspace(tmp_path)
    skill = tmp_path / "skills" / "demo" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("skill body", encoding="utf-8")
    os.symlink(tmp_path / "skills" / "demo", tmp_path / "skills" / "alias")
    bundle = assemble(tmp_path, skills=["demo", "alias", "./demo"])
    assert [doc.name for doc in bundle.skills] == ["demo"]

