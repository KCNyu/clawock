"""Contracts for full harness examples and sanitized ClawHub public skills.

Every harness instruction under `examples/` is a copy-pasteable onboarding
contract, and every folder under `examples/openclaw/` and
`examples/openclaw-skills/` is a self-contained public skill package published
to ClawHub. These tests enforce:
  1. Every JSON decision example embedded in the harness guides passes
     `InvestmentDecisionValidator` with zero validation issues.
  2. Every `clawock record --source ...` example uses a source accepted by
     `clawock.decision.mind_record.SOURCES`.
  3. Every public skill carries valid YAML frontmatter (`name`, `description`),
     states the `clawock` CLI prerequisite, resolves all local `references/`
     links inside its own folder, and contains zero workspace-private leaks.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from clawock.decision.mind_record import SOURCES
from clawock.workflows.registry import load_workflow
from clawock.workflows.validators import InvestmentDecisionValidator

ROOT = Path(__file__).resolve().parents[1]

HARNESS_EXAMPLES = [
    ROOT / "examples/claude-code/CLAUDE.md",
    ROOT / "examples/codex/AGENTS.md",
    ROOT / "examples/antigravity/AGENTS.md",
    ROOT / "examples/dsh/instruction.md",
    ROOT / "examples/openclaw/SKILL.md",
]

PUBLIC_SKILL_DIRS = [ROOT / "examples/openclaw"] + sorted(
    p for p in (ROOT / "examples/openclaw-skills").iterdir() if p.is_dir()
)

PRIVATE_LEAK_PATTERNS = [
    (re.compile(r"\bfor\s+kcn\b", re.IGNORECASE), "personal owner attribution ('for kcn')"),
    (re.compile(r"\.\./_shared/"), "workspace-native relative link ('../_shared/')"),
    (re.compile(r"config/cron-payloads/"), "private host cron payload path"),
    (re.compile(r"/root/"), "host-local absolute '/root/' path"),
    (re.compile(r"\bRick\b"), "private assistant persona name ('Rick')"),
    (re.compile(r"o9cq80|x-api\.json|clh_"), "private account or credential identifier"),
    (re.compile(r"kcn-tuned", re.IGNORECASE), "personal style tag ('kcn-tuned')"),
]


def _extract_frontmatter(text: str) -> dict[str, str]:
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert match, "SKILL.md must begin with YAML frontmatter delimited by ---"
    parsed: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t", "-")):
            key, value = line.split(":", 1)
            parsed[key.strip()] = value.strip()
    return parsed


@pytest.mark.parametrize("path", HARNESS_EXAMPLES, ids=lambda p: str(p.relative_to(ROOT)))
def test_harness_example_covers_full_cli_and_decision_loop(path: Path):
    text = path.read_text(encoding="utf-8")
    for token in (
        "pip install clawock",
        "clawock init",
        "clawock run prepare",
        "clawock run publish",
        "clawock record",
        "clawock workflow evaluate",
        "clawock strategy-lab",
        "insufficient_opposing_evidence",
        "confidence_without_primary_source",
    ):
        assert token in text, f"{path.relative_to(ROOT)} missing required coverage token: {token}"

    # Verify every `clawock record --source <name>` uses a valid CLI source vocabulary value.
    sources = re.findall(r"clawock record[^\n]*--source\s+([a-zA-Z0-9_-]+)", text)
    assert sources, f"{path.relative_to(ROOT)} must show a `clawock record --source ...` example"
    for src in sources:
        assert src in SOURCES, (
            f"{path.relative_to(ROOT)} uses invalid `clawock record --source {src}`; "
            f"allowed: {sorted(SOURCES)}"
        )


@pytest.mark.parametrize("path", HARNESS_EXAMPLES, ids=lambda p: str(p.relative_to(ROOT)))
def test_harness_example_decision_json_blocks_pass_validator(path: Path):
    contract = load_workflow("investment-decision").contract()
    validator = InvestmentDecisionValidator(contract)
    text = path.read_text(encoding="utf-8")

    decision_blocks = []
    for block in re.findall(r"```json\n(.*?)```", text, re.S):
        if '"schema_version"' not in block or '"decision"' not in block:
            continue
        parsed = json.loads(block)
        decision_blocks.append(parsed)
        issues = validator.validate({"decision.json": block})
        assert issues == (), (
            f"{path.relative_to(ROOT)} decision example ({parsed.get('decision_id')}) "
            f"failed InvestmentDecisionValidator: {issues}"
        )

    assert len(decision_blocks) >= 2, (
        f"{path.relative_to(ROOT)} must include both watch (order: null) and order-carrying examples"
    )
    assert any(d["decision"]["order"] is None for d in decision_blocks)
    assert any(d["decision"]["order"] is not None for d in decision_blocks)


def test_public_skill_suite_is_non_empty_and_indexed():
    assert len(PUBLIC_SKILL_DIRS) >= 10
    catalog = (ROOT / "examples/openclaw-skills/README.md").read_text(encoding="utf-8")
    for skill_dir in PUBLIC_SKILL_DIRS:
        if skill_dir.parent.name == "openclaw-skills":
            assert f"`{skill_dir.name}`" in catalog, (
                f"{skill_dir.name} is missing from examples/openclaw-skills/README.md"
            )
    examples_readme = (ROOT / "examples/README.md").read_text(encoding="utf-8")
    assert "openclaw-skills/" in examples_readme
    assert "ops/host/" in examples_readme
    assert "pip install clawock" in examples_readme


@pytest.mark.parametrize("skill_dir", PUBLIC_SKILL_DIRS, ids=lambda p: str(p.relative_to(ROOT)))
def test_public_skill_is_self_contained_and_sanitized(skill_dir: Path):
    skill_md = skill_dir / "SKILL.md"
    assert skill_md.is_file(), f"missing SKILL.md in {skill_dir.relative_to(ROOT)}"
    text = skill_md.read_text(encoding="utf-8")

    fm = _extract_frontmatter(text)
    assert fm.get("name"), f"{skill_md.relative_to(ROOT)} missing frontmatter name"
    assert len(fm.get("description", "")) >= 40, (
        f"{skill_md.relative_to(ROOT)} description is too short"
    )
    assert "pip install clawock" in text, (
        f"{skill_md.relative_to(ROOT)} must explicitly instruct `pip install clawock`"
    )

    # Every references/<file>.md path mentioned in SKILL.md must exist inside the same skill folder.
    for rel_ref in sorted(set(re.findall(r"`?(references/[\w.-]+\.md)`?", text))):
        assert (skill_dir / rel_ref).is_file(), (
            f"{skill_md.relative_to(ROOT)} references missing local file {rel_ref}"
        )

    # Scan every file in the skill folder for private desk leaks.
    for file_path in sorted(skill_dir.rglob("*")):
        if not file_path.is_file():
            continue
        body = file_path.read_text(encoding="utf-8")
        for pattern, label in PRIVATE_LEAK_PATTERNS:
            match = pattern.search(body)
            assert not match, (
                f"{file_path.relative_to(ROOT)} leaked {label}: {match.group(0)!r}"
            )
