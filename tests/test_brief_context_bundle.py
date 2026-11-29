"""The daily brief's model boundary is budgeted without trimming audit facts."""
from __future__ import annotations

import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]

from clawock.context import brief as brief_context
from clawock.harness import brief_postflight  # noqa: E402


def test_context_protocol_implementation_is_owned_by_the_product():
    from clawock.decision import packet as brief_decision_packet

    assert {
        Path(module.__file__).relative_to(ROOT).as_posix()
        for module in (brief_context, brief_decision_packet)
    } == {
        "src/clawock/context/brief.py",
        "src/clawock/decision/packet.py",
    }
    assert not any(
        (ROOT / "scripts" / "data" / name).exists()
        for name in ("brief_context.py", "brief_decision_packet.py")
    )


def _fixture():
    return {
        "generated_at": "2026-07-28T08:00:00+08:00",
        "date": "2026-07-28",
        "fx": {"rate": 7.84, "source": "test"},
        "portfolio_path": "portfolio.json",
        "snapshot_path": "memory/snapshots/2026-07-28.json",
        "portfolio": {
            "portfolios": {
                "hk_stocks": {"holdings": [{"ticker": "00100", "shares": 100}]},
                "us_stocks": {"holdings": [{"ticker": "MSFT", "shares": 2}]},
            }
        },
        "book_totals": {"usd_total_pnl": -10},
        "concentration": {"hk": {"hhi": 0.5}, "us": {"hhi": 0.2}},
        "lookthrough_exposure": {"total": 1},
        "risk_guardrail": {"directive": "must preserve", "rules": "R" * 8_000},
        "risk_discipline": {"records": [{"status": "open", "detail": "D" * 8_000}]},
        "integrity": {"ok": True, "findings": []},
        "thesis_registry": {"status": "ok"},
        "research_surface": {"status": "ok", "errors": []},
        "issues": [],
        "breakeven_math": {"rows": [{"ticker": "00100"}]},
        "risk_metrics": {"detail": "X" * 25_000},
        "quant_signals": {"detail": "Q" * 25_000},
        "news_evidence_graph": {
            "as_of": "2026-07-28",
            "events": [{
                "event_id": "evt-1",
                "actionable_escalation": True,
                "detail": "N" * 70_000,
            }],
        },
        "macro": {"detail": "M" * 25_000},
        "retrospective": {"detail": "C" * 25_000},
        "new_feature_surface": {"detail": "E" * 25_000},
    }


def test_same_fixture_reduces_always_loaded_input_and_preserves_action_fields(tmp_path):
    source = _fixture()
    audit_path = tmp_path / "brief-context-2026-07-28.json"

    stamped, manifest = brief_context.write_run_bundle(source, audit_path)
    core = json.loads(Path(manifest["core"]["path"]).read_text())

    assert manifest["budget"]["always_loaded_bytes"] <= 128 * 1024
    assert manifest["budget"]["actual_reduction_pct"] >= 60
    assert manifest["budget"]["target_met"] is True
    budget = brief_context.context_budget(manifest)
    assert budget["max"]["always_on_bytes"] == brief_context.ALWAYS_LOADED_BUDGET_BYTES
    assert budget["always_on"]["bytes"] == manifest["budget"]["always_loaded_bytes"]
    assert budget["lazy"]["evidence"] == manifest["bundles"]["evidence"]["bytes"]
    assert budget["truncate_order"]["research"] == list(brief_context.BUNDLE_TRIM_ORDER["research"])
    for field in brief_context.CORE_FIELDS:
        assert core[field] == stamped[field], field
    assert "new_feature_surface" not in core
    # Acknowledgement, override and execution state decide what the plan may say
    # about a breach; they ride in core, not in a bundle the model must remember
    # to open.
    assert core["risk_discipline"] == stamped["risk_discipline"]
    assert manifest["bundles"]["extras"]["fields"] == ["new_feature_surface"]
    assert manifest["bundles"]["evidence"]["freshness"] == {
        "news_evidence_graph": {"as_of": "2026-07-28"}
    }
    assert manifest["bundles"]["evidence"]["summary"][
        "news_evidence_graph"
    ]["actionable_event_ids"] == ["evt-1"]
    assert Path(manifest["audit"]["path"]).parent.name == stamped["generation_id"]
    assert brief_context.validate_run_bundle(
        audit_path, Path(manifest["manifest_path"])
    ) == []


def test_live_news_projection_fits_evidence_budget_and_keeps_packet_facts(tmp_path):
    from clawock.harness import brief_preflight
    from clawock.decision import packet

    live = {'us': {
        'as_of': '2026-09-26T08:00:00+08:00',
        'sources': {'sec_fulltext': {'status': 'ok'}},
        'degraded': [],
        'summary': {'MSFT': [{'cite': 'SEC filing', 'title': 'New filing'}]},
        'tickers': {'MSFT': [{'body': 'R' * 100_000}]},
        'requests': [{'url': 'unused'}],
    }}
    source = _fixture()
    source['live_information'] = brief_preflight._brief_live_projection(live)
    assert 'tickers' not in source['live_information']['us']
    assert packet._live_rows(source, 'MSFT')[0]['cite'] == 'SEC filing'
    assert packet._live_health(source)['us']['sources'] == {'sec_fulltext': 'ok'}
    _, manifest = brief_context.write_run_bundle(source, tmp_path / 'brief.json')
    assert manifest['bundles']['evidence']['bytes'] <= brief_context.SINGLE_BUNDLE_BUDGET_BYTES


def test_news_heavy_day_drops_tail_events_instead_of_the_brief(tmp_path):
    """2026-10-23: forty events plus the overlay came to 98510 bytes, over the
    96 KiB evidence budget, and preflight stopped the brief. The tail of the
    ranked events goes instead; an actionable escalation never does."""
    source = _fixture()
    events = [{"event_id": "evt-act", "actionable_escalation": True, "detail": "A" * 2_000}]
    events += [{"event_id": f"evt-{i:02d}", "actionable_escalation": False, "detail": "N" * 2_400}
               for i in range(40)]
    source["news_evidence_graph"] = {"as_of": "2026-10-23", "events": events,
                                     "information_overlay": {"tickers": {"00100": "O" * 2_000}}}
    with pytest.raises(ValueError, match="lazy bundle exceeds per-load budget"):
        brief_context.write_run_bundle(source, tmp_path / "unfitted.json")

    fitted, dropped = brief_context.fit_evidence_bundle(source)
    kept = fitted["news_evidence_graph"]["events"]
    assert dropped > 0 and len(kept) == len(events) - dropped
    assert kept == events[:len(kept)]                      # only the tail went
    assert fitted["news_evidence_graph"]["budget_dropped_events"] == dropped
    assert fitted["news_evidence_graph"]["summary_scope"] == (
        "canonical_graph_before_projection_and_budget_trimming")
    assert len(source["news_evidence_graph"]["events"]) == len(events)  # input untouched
    _, manifest = brief_context.write_run_bundle(fitted, tmp_path / "fitted.json")
    evidence = manifest["bundles"]["evidence"]
    assert evidence["bytes"] == brief_context._bundle_bytes("evidence", fitted)
    assert evidence["bytes"] <= brief_context.SINGLE_BUNDLE_BUDGET_BYTES
    # One event fewer dropped would not have fit: it trims no more than needed.
    assert brief_context._bytes(events[len(kept)]) > (
        brief_context.SINGLE_BUNDLE_BUDGET_BYTES - evidence["bytes"])

    within = _fixture()
    assert brief_context.fit_evidence_bundle(within) == (within, 0)

    actionable = _fixture()
    actionable["news_evidence_graph"]["events"] = [
        {"event_id": f"evt-{i}", "actionable_escalation": True, "detail": "A" * 3_000}
        for i in range(40)]
    fitted, dropped = brief_context.fit_evidence_bundle(actionable)
    assert dropped == 0 and len(fitted["news_evidence_graph"]["events"]) == 40
    with pytest.raises(ValueError, match="lazy bundle exceeds per-load budget"):
        brief_context.write_run_bundle(fitted, tmp_path / "actionable.json")


def test_reference_fields_are_dropped_before_a_lazy_bundle_fails(tmp_path):
    """#3484: research was the realistic near-limit bundle. Drop only the
    reference fields the packet already projects; keep quant signals and the
    fundamentals, and keep the full audit."""
    source = _fixture()
    source["strategy_scores"] = {"detail": "S" * 20_000}
    source["cross_sectional_factor"] = {"detail": "C" * 50_000}
    source["peer_residual"] = {"detail": "P" * 40_000}
    assert brief_context._bundle_bytes("research", source) > brief_context.SINGLE_BUNDLE_BUDGET_BYTES

    visible, dropped = brief_context.fit_lazy_bundles(source)
    assert dropped == {"research": ["strategy_scores", "cross_sectional_factor"]}
    assert "peer_residual" in visible["research"]
    assert "quant_signals" in visible["research"]

    _, manifest = brief_context.write_run_bundle(
        source, tmp_path / "fitted.json", bundle_fields=visible)
    research = manifest["bundles"]["research"]
    assert research["bytes"] <= brief_context.SINGLE_BUNDLE_BUDGET_BYTES
    assert research["budget_dropped_fields"] == ["strategy_scores", "cross_sectional_factor"]
    assert "strategy_scores" not in research["fields"]
    assert manifest["budget"]["dropped_fields"] == {
        "research": ["strategy_scores", "cross_sectional_factor"]}
    # The audit is the complete record, not the model-facing subset.
    audit = json.loads((tmp_path / "fitted" / manifest["generation_id"] / "audit.json").read_text())
    assert audit["strategy_scores"] == source["strategy_scores"]
    assert audit["cross_sectional_factor"] == source["cross_sectional_factor"]
    assert brief_context.validate_run_bundle(
        tmp_path / "fitted.json", Path(manifest["manifest_path"])) == []


def test_bundle_estimate_counts_the_dropped_field_list(tmp_path):
    # #3494: _artifact writes budget_dropped_fields into _meta, so the fit
    # estimate has to include the same list or it measures a smaller document.
    source = {"quant_signals": {"pad": "Q" * 100},
              "strategy_scores": {"detail": "S" * 100}}
    visible = {"research": ("quant_signals",)}
    _, manifest = brief_context.write_run_bundle(
        source, tmp_path / "dropped.json", bundle_fields=visible)
    research = manifest["bundles"]["research"]
    assert research["budget_dropped_fields"] == ["strategy_scores"]
    assert research["bytes"] == brief_context._bundle_bytes(
        "research", source, ("quant_signals",),
        dropped_fields=("strategy_scores",))


def test_fit_does_not_ignore_the_dropped_list_in_its_own_estimate(tmp_path):
    # #3494: choose a kept-only estimate exactly at the budget. The real write
    # adds the dropped-field list, so the old fit accepted a bundle that its
    # own write_run_bundle check then rejected, failing the whole generation.
    budget = brief_context.SINGLE_BUNDLE_BUDGET_BYTES

    def source(pad):
        return {"quant_signals": {"pad": "q" * pad},
                "strategy_scores": {"detail": "S" * 300}}

    lo, hi, best = 0, budget, None
    while lo <= hi:
        mid = (lo + hi) // 2
        if brief_context._bundle_bytes(
                "research", source(mid), ("quant_signals",)) <= budget:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    assert best is not None
    source = source(best)
    kept = brief_context._bundle_bytes("research", source, ("quant_signals",))
    with_drop = brief_context._bundle_bytes(
        "research", source, ("quant_signals",),
        dropped_fields=("strategy_scores",))
    assert kept <= budget < with_drop
    assert brief_context._bundle_bytes("research", source) > budget

    visible, dropped = brief_context.fit_lazy_bundles(source)
    assert "research" not in dropped
    with pytest.raises(ValueError, match="lazy bundle exceeds per-load budget"):
        brief_context.write_run_bundle(
            source, tmp_path / "boundary.json", bundle_fields=visible)


def test_risk_detail_oversize_still_fails_closed(tmp_path):
    """#3484: no field in `risk_detail` is safe to omit, so the old hard error
    stays rather than publishing a partial risk table."""
    source = _fixture()
    source["risk_metrics"]["detail"] = "X" * 120_000
    visible, dropped = brief_context.fit_lazy_bundles(source)
    assert "risk_detail" not in dropped
    with pytest.raises(ValueError, match="lazy bundle exceeds per-load budget"):
        brief_context.write_run_bundle(
            source, tmp_path / "risk.json", bundle_fields=visible)


def test_new_optional_feature_cannot_grow_the_always_loaded_core(tmp_path):
    baseline = _fixture()
    baseline.pop("new_feature_surface")
    _, before = brief_context.write_run_bundle(
        baseline, tmp_path / "before.json"
    )
    baseline["another_feature"] = {"rows": ["z" * 25_000]}
    _, after = brief_context.write_run_bundle(
        baseline, tmp_path / "after.json"
    )

    assert after["core"]["bytes"] == before["core"]["bytes"]
    assert after["bundles"]["extras"]["fields"] == ["another_feature"]


def test_new_feature_cannot_silently_create_an_unbounded_lazy_load(tmp_path):
    source = _fixture()
    source["new_feature_surface"] = {"rows": ["z" * 100_000]}

    with pytest.raises(ValueError, match="lazy bundle exceeds per-load budget"):
        brief_context.write_run_bundle(source, tmp_path / "bundle-oversize.json")


def test_tool_artifact_is_bounded_by_a_runaway_guard_not_a_model_budget(tmp_path):
    """The model never loads a tool artifact whole — its tool answers bounded
    queries — so a packet past the bundle budget must still be written (#2816:
    71 bytes over stopped the 2026-10-09 generation). Only a runaway is refused.
    """
    source = _fixture()
    generation_id = brief_context.compute_generation_id(source)

    def tool(size):
        return {
            "_meta": {"schema_version": 1, "kind": "test", "generation_id": generation_id},
            "payload": "T" * size,
        }

    _, manifest = brief_context.write_run_bundle(
        source, tmp_path / "tool-large.json",
        tool_artifacts={"test": tool(brief_context.SINGLE_BUNDLE_BUDGET_BYTES + 1)},
    )
    assert manifest["tools"]["test"]["bytes"] > brief_context.SINGLE_BUNDLE_BUDGET_BYTES

    with pytest.raises(ValueError, match="tool artifact exceeds the runaway guard"):
        brief_context.write_run_bundle(
            source,
            tmp_path / "tool-oversize.json",
            tool_artifacts={"test": tool(brief_context.TOOL_ARTIFACT_RUNAWAY_BYTES + 1)},
        )


def test_action_critical_growth_fails_the_final_boundary(tmp_path):
    source = _fixture()
    source["portfolio"]["raw_history"] = "P" * (140 * 1024)

    with pytest.raises(ValueError, match="always-loaded context exceeds budget"):
        brief_context.write_run_bundle(source, tmp_path / "oversize.json")


def test_bundle_read_and_postflight_reject_cross_generation(tmp_path):
    stamped, manifest = brief_context.write_run_bundle(
        _fixture(), tmp_path / "brief.json"
    )
    manifest_path = Path(manifest["manifest_path"])
    research = json.loads(brief_context.read_artifact(manifest_path, "research"))
    assert research["_meta"]["generation_id"] == stamped["generation_id"]

    good = {
        "context_generation_id": stamped["generation_id"],
        "decisions": [{"source_generation_id": stamped["generation_id"]}],
    }
    assert brief_postflight.validate_generation_references(good, stamped) == []
    unbound = {key: value for key, value in stamped.items() if key != 'generation_id'}
    assert brief_postflight.categorize(
        brief_postflight.validate_generation_references(good, unbound)) == 'fail'

    bad = {
        "context_generation_id": stamped["generation_id"],
        "decisions": [{"source_generation_id": "older-run"}],
    }
    issues = brief_postflight.validate_generation_references(bad, stamped)
    assert any("跨代引用" in issue for issue in issues)


def test_missing_core_field_fails_publication_even_with_consistent_hashes(tmp_path):
    context = _fixture()
    del context["risk_guardrail"]
    audit_path = tmp_path / "brief.json"
    _, manifest = brief_context.write_run_bundle(context, audit_path)

    issues = brief_context.validate_run_bundle(audit_path, Path(manifest["manifest_path"]))
    assert any("缺失" in issue and "risk_guardrail" in issue for issue in issues)
    assert brief_postflight.categorize(issues) == "fail"


def test_tampered_bundle_is_detected(tmp_path):
    _, manifest = brief_context.write_run_bundle(
        _fixture(), tmp_path / "brief.json"
    )
    bundle = Path(manifest["bundles"]["evidence"]["path"])
    bundle.write_text(bundle.read_text() + " ")

    issues = brief_context.validate_run_bundle(
        tmp_path / "brief.json", Path(manifest["manifest_path"])
    )
    assert any("hash 不匹配" in issue for issue in issues)


def test_watch_list_is_a_market_bundle_field_not_extras():
    """#602: the AI watch list must ride the market bundle so the brief LLM
    can read it on demand — if it ever slips back to `extras`, the feature is
    silently silenced (a field nothing prints is a detector that has been
    silenced, #515)."""
    assert "watch_list" in brief_context.BUNDLE_FIELDS["market"]


def _preflight_context_fields() -> set[str]:
    """The keys of the `context = {...}` literal `brief_preflight` builds.

    Read statically rather than by running preflight: this has to hold for a
    field the day it is added, and preflight needs the whole live workspace.
    """
    import ast

    source = (ROOT / "src/clawock/harness/brief_preflight.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    best: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Dict):
            continue
        targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
        if "context" not in targets:
            continue
        keys = {k.value for k in node.value.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)}
        if len(keys) > len(best):
            best = keys
    assert len(best) > 20, "could not find the preflight context literal"
    return best


def test_every_context_field_is_classified_rather_than_defaulted():
    """`extras` is the destination for a field nobody classified.

    `write_run_bundle` computes it as "everything not assigned above", and it is
    the one bundle SKILL.md never gives a load command for. So a field that
    lands there by omission is written, shipped and unreachable, with nothing
    raised and nothing logged — the shape #1337 was, one level up: the signal
    exists and the process that writes decisions has no path to it.

    `test_watch_list_is_a_market_bundle_field_not_extras` pins that for one
    field (#602). This is the same assertion over the set, which is what the
    coverage-vs-enforcement judgement in #1273 asks for: a gate on N call sites
    needs a second gate that enumerates N.
    """
    classified = (
        set(brief_context.CORE_FIELDS)
        | {field for fields in brief_context.BUNDLE_FIELDS.values() for field in fields}
        | set(brief_context.CODE_ONLY_FIELDS)
        | {"generation_id"}
    )
    unclassified = sorted(_preflight_context_fields() - classified)

    assert not unclassified, (
        f"these context fields fall through to `extras`: {unclassified}. Classify "
        "each one: CORE_FIELDS if every prompt must see it, a BUNDLE_FIELDS group "
        "if the model should be able to load it on demand, CODE_ONLY_FIELDS if "
        "only the packet builder reads it. Leaving it to the default ships it to "
        "a bundle nothing opens.")


def test_the_skill_documents_a_load_command_for_every_loadable_bundle():
    """A bundle the SKILL never names is a bundle the model never opens.

    The pairing is the point: `extras` is deliberately absent from the skill,
    which is exactly why nothing may land there by accident.
    """
    import re

    skill = (ROOT / "skills/daily-deep-brief/references/packet.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"--arg bundle=([a-z_]+)", skill))

    assert documented == set(brief_context.BUNDLE_FIELDS), (
        f"documented={sorted(documented)} "
        f"loadable={sorted(brief_context.BUNDLE_FIELDS)}")
    assert "extras" not in documented, (
        "documenting `extras` would make the accident survivable instead of "
        "impossible; the fields that belong there are the ones only code reads")
