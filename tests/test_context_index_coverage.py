"""Task routes remain reachable from TOOLS.md in every worker profile.

BOOTSTRAP.md is a disposable first-run ritual, never a cron navigation owner.
The full file/profile budgets are checked in test_bootstrap_lifecycle.py.
"""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/openclaw-context"
TOOLS = (FIXTURE / "TOOLS.md").read_text(encoding="utf-8")
ROUTES = (FIXTURE / "routes.md").read_text(encoding="utf-8")
CLAUDE_MD = (FIXTURE / "CLAUDE.md").read_text(encoding="utf-8")
AGENTS_MD = (FIXTURE / "AGENTS.md").read_text(encoding="utf-8")

RESEARCH_SCRIPTS = (
    "entry_gate.py", "earnings_review.py", "thesis_registry.py",
    "research_provenance.py", "research_surface.py",
)
RESEARCH_INDEX_TOKENS = {
    "entry_gate.py": "clawock entry-gate",
    "earnings_review.py": "clawock earnings",
    "thesis_registry.py": "clawock thesis",
    "research_provenance.py": "clawock provenance",
    "research_surface.py": "clawock research",
}
RESEARCH_LOCATIONS = {
    "entry_gate.py": ROOT / "src" / "clawock" / "decision" / "entry.py",
    "earnings_review.py": ROOT / "src" / "clawock" / "decision" / "earnings.py",
    "thesis_registry.py": ROOT / "src" / "clawock" / "decision" / "theses.py",
    # Moved out of `evidence` in #814: it imports nothing from clawock and
    # `decision.earnings` needed it, which made evidence and decision mutually
    # dependent.
    "research_provenance.py": ROOT / "src" / "clawock" / "provenance.py",
    "research_surface.py": (
        ROOT / "src" / "clawock" / "evidence" / "research_surface.py"
    ),
}
ARTIFACT_DIRS = ("memory/entry-gates", "memory/earnings", "memory/theses")


def skill_names():
    return sorted(
        path.parent.name for path in (ROOT / "skills").glob("*/SKILL.md")
    )


def test_every_skill_is_indexed_in_tools_md():
    # Backticked, the way the index actually names a skill. A bare substring test
    # passes on accidents: `github` "appeared" four times in TOOLS.md purely
    # through `github.com` and `kcnyu.github.io` URLs while the skill itself was
    # unindexed.
    missing = [name for name in skill_names() if f"`{name}`" not in TOOLS + ROUTES]
    assert missing == [], f"skills unreachable from TOOLS.md: {missing}"


def test_shared_skill_fragments_are_explained_rather_than_left_dangling():
    # skills/_shared carries no SKILL.md, so the coverage test above skips it; it
    # still has to be findable, or an agent edits one leg's copy of a shared rule.
    assert (ROOT / "skills" / "_shared").is_dir()
    assert "skills/_shared/" in TOOLS + ROUTES


def test_every_research_script_is_indexed_in_tools_md():
    missing = [
        name for name, token in RESEARCH_INDEX_TOKENS.items()
        if f"`{token}`" not in TOOLS + ROUTES
    ]
    assert missing == [], f"research scripts unreachable from TOOLS.md: {missing}"
    for path in RESEARCH_LOCATIONS.values():
        assert path.exists()


def test_tools_routes_to_the_research_lifecycle_rules():
    assert "routes.md" in TOOLS
    for token in ("clawock entry-gate", "earnings-review", "clawock thesis",
                  "clawock provenance", "clawock research", "gray_needs_evidence", "hard vetoes"):
        assert token in ROUTES, f"desk routes never mention {token}"


def test_artifact_directories_are_discoverable_from_the_entry_pointers():
    for directory in ARTIFACT_DIRS:
        assert (ROOT / directory).is_dir()
        assert (ROOT / directory / "README.md").exists()
        assert directory in TOOLS + ROUTES, (
            f"{directory} is not reachable from the injected context"
        )


def test_required_reads_still_point_at_the_index():
    for text in (CLAUDE_MD, AGENTS_MD):
        assert "TOOLS.md" in text


def test_cadence_decisions_are_written_down_and_linked():
    cadence = ROOT / "docs" / "operations" / "research-cadence.md"
    assert cadence.exists()
    text = cadence.read_text(encoding="utf-8")
    for row in ("every push", "daily", "on new evidence", "on the report"):
        assert row in text
    assert "research-cadence.md" in TOOLS + ROUTES
    assert "research-cadence.md" in (ROOT / "docs" / "README.md").read_text(encoding="utf-8")
