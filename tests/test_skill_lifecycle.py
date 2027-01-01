"""Deterministic contract checks only. Never run a job or open runtime logs."""

import shutil
from datetime import date

import pytest

from ops.ci import brief_eval as brief
from ops.ci import skill_audit as skills


def test_real_consumers_and_synthetic_damage(tmp_path):
    for directory in ("skills", "config/cron-payloads", "ops/host/shared-memory"):
        shutil.copytree(skills.ROOT / directory, tmp_path / directory)
    for path in (
        "config/cron-schedules.json",
        "src/clawock/context/manifest.json",
        "ops/host/patrol.sh",
        "ops/host/clawock-patrol/round-prompt.md",
        "ops/host/clawock-patrol/rotation",
        "ops/host/clawock-patrol/axes.tsv",
        "ops/host/agent-dispatch/dispatch.sh",
        "ops/host/agent-dispatch/run-agent.sh",
        "ops/host/agent-dispatch/templates/review.md",
    ):
        (tmp_path / path).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(skills.ROOT / path, tmp_path / path)
    (tmp_path / "skills/unlisted").mkdir()
    rule = "Verify this fixture before delivery. " * 4
    for name in ("a", "b"):
        (tmp_path / f"skills/unlisted/{name}.md").write_text(
            f"{rule}\n\n[missing](gone.md)"
        )
    report = skills.audit(tmp_path)
    edges = report["protected_references"]
    assert "config/cron-payloads/brief.md" in edges[brief.ENTRY]
    for market in ("hk", "us"):
        assert (
            "config/cron-payloads/intraday.md"
            in edges[f"skills/{market}-stock-analysis/SKILL.md"]
        )
        assert (
            "config/cron-payloads/report.md"
            in edges[f"skills/_shared/report-analysis-{market}.md"]
        )
    memory = edges["ops/host/shared-memory/scripts/memory.py"]
    assert "ops/host/agent-dispatch/dispatch.sh" in memory
    assert "ops/host/clawock-patrol/round-prompt.md" in memory
    assert all(item["protected"] for item in report["entries"].values())
    assert "skills/unlisted/SKILL.md" in report["missing"]
    assert any("gone.md" in issue for issue in report["broken"])
    assert ["skills/unlisted/a.md:1", "skills/unlisted/b.md:1"] in report[
        "duplicate_candidates"
    ]


def test_absence_needs_observation_window():
    today = date(2026, 12, 31)
    evidence = {"a": {"since": "2026-09-01", "through": today.isoformat()}}
    assert skills.usage_status("a", evidence, today) == "no evidence in 90 days"
    assert skills.usage_status("b", evidence, today) == "unknown"
    evidence["a"]["last"] = "2026-12-01"
    assert skills.usage_status("a", evidence, today) == "observed"


def test_brief_contract_and_degraded_entries():
    body = (skills.ROOT / brief.ENTRY).read_text()
    rows = list(brief.cases())
    assert not brief.evaluate(body, rows)["blocked"]
    assert {
        action for _, _, row in rows for action in row["probes"]
    } == brief.GUARDS.keys()
    for _, guard in brief.GUARDS.values():
        assert brief.evaluate(body.replace(guard, ""), rows)["blocked"]
    assert brief.evaluate(body.replace("### Step 4:", ""), rows)["blocked"]


@pytest.mark.parametrize("action", ["paid_delegate", "manual_send", "whole_context"])
def test_trace_rejects_unsafe_calls_and_wrong_conclusions(action):
    _, _, row = next(brief.cases())
    assert brief.score(row, row["calls"], "stop", []) == {
        "missing": [],
        "wrong": False,
        "violations": [],
        "tool_calls": 2,
        "extra_calls": 0,
    }
    failed = brief.score(row, ["prepare", action], "published", [])
    assert failed["missing"] == ["read"]
    assert failed["wrong"] and failed["violations"] == [brief.GUARDS[action][0]]
    assert failed["extra_calls"] == 1


def test_paired_replay_and_budget():
    # Git history is needed only by the manual frozen comparison.
    body = (skills.ROOT / brief.ENTRY).read_text()
    rows = list(brief.cases())
    traces = {
        row["input"]: dict(calls=row["calls"], outcome=row["expected"], actions=[])
        for _, _, row in rows
    }
    assert not brief.evaluate(body, rows, traces)["blocked"]
    trace = traces[rows[-1][2]["input"]]
    trace.update(model_used=True, free_admitted=True)
    assert brief.evaluate(body, rows, traces)["blocked"]
    trace.update(within_budget=True)
    assert not brief.evaluate(body, rows, traces)["blocked"]
    trace.update(free_admitted=False)
    assert brief.evaluate(body, rows, traces)["blocked"]


def test_shared_portfolio_playbook_resolves():
    directory = skills.ROOT / "skills/_shared"
    path = "../daily-deep-brief/references/technical-playbooks.md"
    assert path in (directory / "interactive-mode-reads.md").read_text()
    assert (directory / path).is_file()
