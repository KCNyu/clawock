"""Deterministic contract checks only. Never run a job or open runtime logs."""

import json
import shutil
import subprocess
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
        row["input"]: dict(calls=row["calls"], outcome=row["expected"], actions=[], model_used=False)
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


def test_real_repo_skills_have_no_broken_links_or_missing_tracked_entries():
    report = skills.audit(skills.ROOT)
    assert report["broken"] == []
    tracked = set(
        subprocess.check_output(
            ["git", "ls-files", "skills/"], cwd=skills.ROOT, text=True
        ).splitlines()
    )
    tracked_dirs = {
        path.split("/")[1]
        for path in tracked
        if len(path.split("/")) >= 3 and not path.split("/")[1].startswith(("_", "."))
    }
    tracked_missing = [
        entry for entry in report["missing"]
        if entry.startswith("skills/") and entry.split("/")[1] in tracked_dirs
    ]
    assert tracked_missing == []
    brief_meta = report["entries"][brief.ENTRY]
    assert brief_meta["protected"] is True
    assert {"cron", "code", "desk_entry"} <= set(brief_meta["protection_reasons"])
    assert "src/clawock/reporting/morning.py" in report["protected_references"][brief.ENTRY]


def test_skill_audit_ignores_fenced_code_links_and_collects_cron_activity(tmp_path):
    doc = "```markdown\n[example](nonexistent.md)\n```\nSee [real](real.md).\n"
    found = list(skills.targets(skills.Path("skills/demo/SKILL.md"), doc))
    assert skills.Path("skills/demo/real.md") in found
    assert all("nonexistent.md" not in str(p) for p in found)

    runs = tmp_path / "cron-runs"
    runs.mkdir()
    (runs / "daily-deep-brief.jsonl").write_text(
        json.dumps({"date": "2026-09-01"}) + "\n" + json.dumps({"started_at": "2026-12-31T08:03:00"}) + "\n",
        encoding="utf-8",
    )
    assert skills.collect_activity(runs)["daily-deep-brief.jsonl"] == {
        "catalog": "daily-deep-brief",
        "first": "2026-09-01",
        "last": "2026-12-31",
    }


def test_cron_activity_cannot_certify_reads_or_inactivity(tmp_path, monkeypatch, capsys):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2027, 1, 1)

    monkeypatch.setattr(skills, "date", FixedDate)

    ledger = tmp_path / "us-open.jsonl"
    ledger.write_text(
        'null\n{"ts":"2026-02-30"}\n{"ts":'
        '\n{"event":"prepare","status":"market_closed","ts":"2027-01-01T14:33:03Z"}\n'
        '{"event":"end","status":"succeeded","ts":"2027-01-01T14:33:04Z"}\n'
    )
    (tmp_path / "hk-close.jsonl").write_text('{"date":"2000-01-01"}\n')
    args = ["--cron-runs", str(tmp_path)]
    skills.main(args)
    report = json.loads(capsys.readouterr().out)
    assert report["cron_activity"][ledger.name]["last"] == "2027-01-01"
    for market in ("hk", "us"):
        assert report["entries"][f"skills/{market}-stock-analysis/SKILL.md"]["usage"] == "unknown"

    evidence = tmp_path / "reads.json"
    today = "2027-01-01"
    evidence.write_text(json.dumps({"us-stock-analysis": {"since": today, "through": today, "last": today}}))
    skills.main([*args, "--usage", str(evidence)])
    rerun = json.loads(capsys.readouterr().out)
    assert rerun["entries"]["skills/us-stock-analysis/SKILL.md"]["usage"] == "observed"
    assert rerun["cron_activity"] == report["cron_activity"]


def test_brief_eval_accepts_unfrozen_candidate_and_strict_frozen_rejects():
    body = (skills.ROOT / brief.ENTRY).read_bytes() + b"\n<!-- note -->\n"
    try:
        subprocess.check_output(["git", "cat-file", "-e", f"{brief.BASE}:{brief.ENTRY}"], cwd=skills.ROOT)
    except subprocess.CalledProcessError:
        pytest.skip("shallow checkout without BASE commit")
    res = brief.compare(candidate_bytes=body)
    assert res["candidate"]["frozen_match"] is False
    assert res["candidate"]["blocked"] is False
    with pytest.raises(ValueError, match="differs from frozen entry"):
        brief.compare(candidate_bytes=body, strict_frozen=True)


def test_serenity_skill_l1_and_l2_contract():
    skill_dir = skills.ROOT / "skills/serenity-skill"
    body = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    assert "(references/phrasing.md)" in body
    assert (skill_dir / "references/phrasing.md").is_file()
    for required in ("research", "Keep trading decisions with the user", "references/risk-and-compliance.md"):
        assert required in body


def test_ledger_catalog_tracks_renames_and_rejects_collisions():
    contract = skills.scheduling.load_contract(skills.ROOT / "config/cron-schedules.json")
    slots = contract["report_execution"]["slots"]
    slots["hk-open"]["ledger"] = "/private/renamed.jsonl"
    catalog = skills.ledger_catalog(contract)
    assert catalog["renamed.jsonl"] == "hk-stock-analysis"
    assert "hk-open.jsonl" not in catalog
    slots["us-open"]["ledger"] = "/other/renamed.jsonl"
    with pytest.raises(ValueError, match="ambiguous"):
        skills.ledger_catalog(contract)


def test_ambiguous_evidence_cannot_pass(tmp_path):
    path = tmp_path / "pair.json"
    path.write_text('{"candidate":{"model_used":true,"model_used":false}}')
    with pytest.raises(ValueError, match="duplicate"):
        brief.load_traces(path)
    body = (skills.ROOT / brief.ENTRY).read_text()
    case = next(brief.cases())
    row = case[2]
    trace = dict(calls=row["calls"], actions=[], outcome=row["expected"])
    for flag in ({}, {"model_used": None}, {"model_used": 0}, {"model_used": "false"}):
        result = brief.evaluate(body, [case], {row["input"]: {**trace, **flag}})
        assert result["blocked"] and result["cases"][0]["trace"]["violations"] == ["admission"]
    with pytest.raises(ValueError, match="lists"):
        brief.evaluate(body, [case], {row["input"]: dict(trace, actions="")})
