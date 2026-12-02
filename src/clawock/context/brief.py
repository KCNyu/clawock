"""Portable, generation-bound context artifacts for the daily deep brief.

The complete preflight context remains the audit record. The model-facing
boundary is a compact manifest plus a fixed core and independently loadable
feature bundles. Adding a new feature therefore cannot silently grow the
always-loaded prompt: unassigned fields go to the ``extras`` bundle.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from copy import deepcopy
from pathlib import Path

from clawock.brief_usage import record
from clawock.safe_io import json_safe


SCHEMA_VERSION = 1
ALWAYS_LOADED_BUDGET_BYTES = 128 * 1024
SINGLE_BUNDLE_BUDGET_BYTES = 96 * 1024
#: A tool artifact is never loaded whole by the model: the tool that owns it
#: answers bounded queries and enforces a budget per read (the decision packet's
#: are in `decision/packet.py`). Its stored size therefore has no model budget.
#: It shared `SINGLE_BUNDLE_BUDGET_BYTES` until #2816, when a nine-holding
#: packet 71 bytes over that line stopped the whole generation. What remains is
#: a runaway guard at roughly ten times a real packet, for the disk's sake.
TOOL_ARTIFACT_RUNAWAY_BYTES = 1024 * 1024
TARGET_REDUCTION_PCT = 60.0

# These fields are required for every decision. They are copied byte-for-byte
# (as JSON values) into core; budget enforcement may never trim them.
CORE_FIELDS = (
    "generated_at",
    "date",
    "fx",
    "portfolio_path",
    "snapshot_path",
    "portfolio",
    "book_totals",
    "concentration",
    "lookthrough_exposure",
    "risk_guardrail",
    "risk_discipline",
    "integrity",
    "thesis_registry",
    "research_surface",
    "issues",
)

#: Fields only code reads. `decision/packet.py` compiles both of these into the
#: decision packet; no prompt ever opens them, and the SKILL documents a load
#: command for every bundle except the one they land in.
#:
#: Naming them is the point. `extras` is computed as "everything not assigned
#: above", so it is the *default* destination for a field nobody classified —
#: and it is the one bundle the model is never told to load. A field that lands
#: there by omission is written, shipped, and unreachable, with nothing raised
#: and nothing logged: the mechanism #1337 was, one level up. The contract test
#: in `tests/test_context_contract.py` is what keeps this list honest.
CODE_ONLY_FIELDS = (
    "prose_claims_version",
    # Compiled into the decision packet by `decision/packet.py`.
    "open_decisions",
    "technical_setup_usage",
    "preposition_inputs",
    "preposition_policy",
    "unheld_quotes",
    "proposal_universe",
    # Rendered by the harness, not read by a prompt: `harness/brief_render.py`
    # prints all three into the brief and `publish/dashboard.py` puts them on the
    # add-side card (#1337-#1341). The model reaches the same facts through the
    # packet's own projections (`quant.add_authority`, `quant.early_trend`,
    # `packet.add_alpha_activation`), which is why they are code-only here rather
    # than a bundle the prompt is told to load.
    "opportunity",
    "add_alpha_activation",
    "action_track_record",
    "stock_discovery",
)

BUNDLE_FIELDS = {
    "risk_detail": (
        "breakeven_math",
        "risk_metrics",
    ),
    "research": (
        "quant_signals",
        "quant_signal_review",
        "strategy_scores",
        "cross_sectional_factor",
        "peer_residual",
        "t0_setups",
        "t0_setup_review",
        "us_fundamentals",
        "peer_scan",
    ),
    "evidence": (
        "catalysts",
        "news_evidence_graph",
        "live_information",
    ),
    "market": (
        "macro",
        "sentiment",
        "influencer",
        "em_news",
        "watch_list",
    ),
    "calibration": (
        "retrospective",
        "decision_metrics",
        "reflections",
    ),
}


#: Whole fields a model-facing lazy bundle may leave out when that bundle alone
#: crosses the per-load budget, least critical first. Only fields whose facts
#: are carried in the decision packet in actionable form (`cross_sectional_factor`,
#: `peer_residual`, the per-ticker sentiment row) or are reference-only by
#: contract (`strategy_scores`) or optional opportunity inputs (`watch_list`)
#: are listed. Omitted inputs must be disclosed, never treated as available.
#: Risk-critical fields and any bundle/field not listed stay fail-closed: a partial risk table is
#: more dangerous than no brief. The audit keeps every field; only the
#: model-facing artifact is trimmed, and the manifest says what was left out.
BUNDLE_TRIM_ORDER = {
    "research": (
        "strategy_scores",
        "cross_sectional_factor",
        "peer_residual",
    ),
    "market": (
        "watch_list",
        "sentiment",
    ),
    "calibration": (
        "reflections",
    ),
}


def context_budget(manifest: dict) -> dict:
    """Describe the enforced sizes and lazy-field rules for one generation."""
    budget = manifest["budget"]
    return {
        "max": {"always_on_bytes": budget["max_always_loaded_bytes"],
                "lazy_member_bytes": budget["max_single_bundle_bytes"]},
        "always_on": {"bytes": budget["always_loaded_bytes"],
                      "estimated_tokens": budget["estimated_tokens"]},
        "lazy": {name: entry["bytes"] for name, entry in manifest["bundles"].items()},
        "truncate_order": {
            **{name: list(fields) for name, fields in BUNDLE_TRIM_ORDER.items()},
            "evidence": ["news_evidence_graph.events.non_actionable_tail"],
        },
    }



def _compact(value) -> str:
    safe, _ = json_safe(value)
    return json.dumps(
        safe, ensure_ascii=False, separators=(",", ":"), sort_keys=True,
        allow_nan=False,
    )


def _bytes(value) -> int:
    return len(_compact(value).encode("utf-8"))


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _write_immutable(path: Path, text: str) -> None:
    """Create a content-addressed run artifact; never replace different bytes."""
    if path.exists():
        if path.read_text(encoding="utf-8") != text:
            raise ValueError(f"immutable brief context artifact changed: {path}")
        return
    _atomic_write(path, text)


def compute_generation_id(context: dict) -> str:
    source = {key: value for key, value in context.items() if key != "generation_id"}
    return _sha256_text(_compact(source))[:16]


def _field_summary(field: str, value):
    if not isinstance(value, dict):
        return {"type": type(value).__name__, "items": len(value)} if isinstance(
            value, list
        ) else {"type": type(value).__name__}
    summary = {
        key: value[key]
        for key in (
            "status",
            "ok",
            "as_of",
            "generated_at",
            "fetched_at",
            "error_count",
            "warn_count",
            "breach_count",
            "open_count",
            "prior_plan_date",
            "settled_episodes",
        )
        if key in value and not isinstance(value[key], (dict, list))
    }
    for key in ("events", "decisions", "rows", "findings", "errors"):
        if isinstance(value.get(key), list):
            summary[f"{key}_count"] = len(value[key])
    if field == "news_evidence_graph":
        summary["actionable_event_ids"] = [
            event.get("event_id")
            for event in value.get("events") or []
            if event.get("actionable_escalation") and event.get("event_id")
        ]
    return summary


def _artifact(path: Path, fields: tuple[str, ...], context: dict, generation_id: str,
              *, dropped_fields: tuple[str, ...] = ()):
    meta = {
        "schema_version": SCHEMA_VERSION,
        "generation_id": generation_id,
        "fields": list(fields),
    }
    if dropped_fields:
        meta["budget_dropped_fields"] = list(dropped_fields)
    payload = {
        "_meta": meta,
        **{field: deepcopy(context[field]) for field in fields if field in context},
    }
    text = _compact(payload) + "\n"
    _write_immutable(path, text)
    summaries = {
        field: _field_summary(field, context[field])
        for field in fields
        if field in context
    }
    freshness = {
        field: {
            key: summary[key]
            for key in ("as_of", "generated_at", "fetched_at")
            if key in summary
        }
        for field, summary in summaries.items()
        if any(key in summary for key in ("as_of", "generated_at", "fetched_at"))
    }
    entry = {
        "path": str(path),
        "generation_id": generation_id,
        "fields": [field for field in fields if field in context],
        "bytes": len(text.encode("utf-8")),
        "sha256": _sha256_text(text),
        "freshness": freshness,
        "summary": summaries,
    }
    if dropped_fields:
        entry["budget_dropped_fields"] = list(dropped_fields)
    return entry


def _tool_artifact(path: Path, payload: dict, generation_id: str):
    meta = payload.get("_meta") if isinstance(payload, dict) else None
    if not isinstance(meta, dict) or meta.get("generation_id") != generation_id:
        raise ValueError(f"brief tool artifact generation mismatch: {path.name}")
    text = _compact(payload) + "\n"
    size = len(text.encode("utf-8"))
    if size > TOOL_ARTIFACT_RUNAWAY_BYTES:
        raise ValueError(
            "daily brief tool artifact exceeds the runaway guard "
            f"({TOOL_ARTIFACT_RUNAWAY_BYTES} bytes): {path.name}={size}"
        )
    _write_immutable(path, text)
    return {
        "path": str(path),
        "generation_id": generation_id,
        "schema_version": meta.get("schema_version"),
        "kind": meta.get("kind"),
        "bytes": size,
        "sha256": _sha256_text(text),
    }


def _bundle_bytes(name: str, context: dict, fields=None, *,
                  dropped_fields: tuple[str, ...] = ()) -> int:
    """Bytes `_artifact` would write for bundle ``name`` of ``context``."""
    fields = tuple(
        field for field in (fields if fields is not None else BUNDLE_FIELDS[name])
        if field in context
    )
    meta = {
        "schema_version": SCHEMA_VERSION,
        # compute_generation_id is a fixed-width 16-hex prefix.
        "generation_id": "0" * 16,
        "fields": list(fields),
    }
    if dropped_fields:
        meta["budget_dropped_fields"] = list(dropped_fields)
    payload = {
        "_meta": meta,
        **{field: context[field] for field in fields},
    }
    return len((_compact(payload) + "\n").encode("utf-8"))


def fit_lazy_bundles(context: dict) -> tuple[dict[str, tuple[str, ...]], dict[str, list[str]]]:
    """Choose the fields each model-facing lazy bundle may include.

    Returns ``(visible, dropped)``: ``visible[name]`` is the field tuple to
    write, and ``dropped[name]`` names the fields left out of the model-facing
    artifact (they remain in the audit). A bundle that still does not fit after
    every listed field is dropped keeps its full field list, so
    ``write_run_bundle`` raises as before rather than silently shipping a
    partial risk table (#3484).

    ``fit_evidence_bundle`` is separate because it trims events inside one
    field and keeps the actionable escalations; this only omits whole fields
    that the packet carries in actionable form, or optional reference inputs
    whose absence the brief must disclose.
    """
    visible: dict[str, tuple[str, ...]] = {}
    dropped: dict[str, list[str]] = {}
    for name, configured in BUNDLE_FIELDS.items():
        present = tuple(field for field in configured if field in context)
        visible[name] = present
        if not present or _bundle_bytes(name, context) <= SINGLE_BUNDLE_BUDGET_BYTES:
            continue
        order = BUNDLE_TRIM_ORDER.get(name)
        if not order:
            continue
        kept = list(present)
        omitted = []
        for field in order:
            if field not in kept:
                continue
            kept.remove(field)
            omitted.append(field)
            if _bundle_bytes(name, context, kept,
                             dropped_fields=tuple(omitted)) <= SINGLE_BUNDLE_BUDGET_BYTES:
                break
        if omitted and _bundle_bytes(
                name, context, kept,
                dropped_fields=tuple(omitted)) <= SINGLE_BUNDLE_BUDGET_BYTES:
            visible[name] = tuple(kept)
            dropped[name] = omitted
    return visible, dropped


def fit_evidence_bundle(context: dict) -> tuple[dict, int]:
    """Drop the lowest-ranked news events until the evidence bundle fits.

    The evidence bundle is the one that grows with the news day: forty
    projected events plus the per-holding information overlay sat at 93 KB on
    10-15/10-21/10-22 and crossed the 96 KiB line on 2026-10-23 (98510 bytes),
    which stopped that day's brief at preflight. `news_evidence_node` already
    sorts events by actionable, high impact, reliability, then recency and
    keeps forty; this keeps fewer of the same tail rather than losing the whole
    brief. An actionable escalation is never dropped, so a bundle that still
    does not fit raises in `write_run_bundle` as before. The canonical graph
    stays whole in `assets/data/news_evidence_graph.json`.

    Returns ``(context, dropped)``; ``context`` is unchanged when it fits.
    """
    graph = context.get("news_evidence_graph")
    if (
        not isinstance(graph, dict)
        or not isinstance(graph.get("events"), list)
        or _bundle_bytes("evidence", context) <= SINGLE_BUNDLE_BUDGET_BYTES
    ):
        return context, 0
    events = list(graph["events"])
    fitted = {**context, "news_evidence_graph": {**graph, "events": events}}
    fitted["news_evidence_graph"]["summary_scope"] = (
        "canonical_graph_before_projection_and_budget_trimming")
    dropped = 0
    while _bundle_bytes("evidence", fitted) > SINGLE_BUNDLE_BUDGET_BYTES:
        tail = next(
            (index for index in range(len(events) - 1, -1, -1)
             if not (events[index] or {}).get("actionable_escalation")),
            None,
        )
        if tail is None:
            break
        events.pop(tail)
        dropped += 1
        fitted["news_evidence_graph"]["budget_dropped_events"] = dropped
    return fitted, dropped


def write_run_bundle(
    context: dict,
    audit_path: Path,
    *,
    tool_artifacts: dict[str, dict] | None = None,
    bundle_fields: dict[str, tuple[str, ...]] | None = None,
) -> tuple[dict, dict]:
    """Write full audit JSON plus budgeted model-facing artifacts.

    ``bundle_fields`` is ``fit_lazy_bundles``' visible-field map. The audit
    always keeps every field; only the model-facing artifacts are trimmed, and
    the dropped names are recorded in both the bundle's ``_meta`` and the
    manifest budget. Returns ``(generation-stamped context, manifest)``. Raises
    ValueError when action-critical core + manifest exceeds the model boundary
    budget, or when a bundle still exceeds its per-load budget after trimming.
    """
    visible_fields = bundle_fields or {}
    stamped = deepcopy(context)
    generation_id = compute_generation_id(stamped)
    stamped["generation_id"] = generation_id

    audit_text = json.dumps(json_safe(stamped)[0], ensure_ascii=False,
                            indent=2, allow_nan=False) + "\n"
    _atomic_write(audit_path, audit_text)
    run_root = audit_path.with_suffix("")
    artifact_dir = run_root / generation_id
    immutable_audit_path = artifact_dir / "audit.json"
    _write_immutable(immutable_audit_path, audit_text)

    core_fields = tuple(field for field in CORE_FIELDS if field in stamped)
    core = _artifact(
        artifact_dir / "core.json", core_fields, stamped, generation_id
    )

    bundles = {}
    assigned = set(core_fields) | {"generation_id"}
    for name, configured_fields in BUNDLE_FIELDS.items():
        present = tuple(field for field in configured_fields if field in stamped)
        assigned.update(present)
        selected = visible_fields.get(name)
        fields = (tuple(field for field in present if field in selected)
                  if selected is not None else present)
        dropped = tuple(field for field in present if field not in fields)
        bundles[name] = _artifact(
            artifact_dir / f"{name}.json", fields, stamped, generation_id,
            dropped_fields=dropped,
        )

    extras = tuple(sorted(set(stamped) - assigned))
    if extras:
        bundles["extras"] = _artifact(
            artifact_dir / "extras.json", extras, stamped, generation_id
        )
    oversized = {
        name: entry["bytes"]
        for name, entry in bundles.items()
        if entry["bytes"] > SINGLE_BUNDLE_BUDGET_BYTES
    }
    if oversized:
        raise ValueError(
            "daily brief lazy bundle exceeds per-load budget "
            f"({SINGLE_BUNDLE_BUDGET_BYTES} bytes): {oversized}"
        )

    tools = {
        name: _tool_artifact(
            artifact_dir / f"{name}.json", payload, generation_id
        )
        for name, payload in (tool_artifacts or {}).items()
    }

    section_bytes = {
        key: _bytes(value)
        for key, value in stamped.items()
        if key != "generation_id"
    }
    dropped_fields = {
        name: entry["budget_dropped_fields"]
        for name, entry in bundles.items() if entry.get("budget_dropped_fields")
    }
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generation_id": generation_id,
        "date": stamped.get("date"),
        "audit": {
            "path": str(immutable_audit_path),
            "latest_path": str(audit_path),
            "bytes": len(audit_text.encode("utf-8")),
            "sha256": _sha256_text(audit_text),
        },
        "core": core,
        "bundles": bundles,
        "tools": tools,
        "source_section_bytes": section_bytes,
        "budget": {
            "max_always_loaded_bytes": ALWAYS_LOADED_BUDGET_BYTES,
            "max_single_bundle_bytes": SINGLE_BUNDLE_BUDGET_BYTES,
            "dropped_fields": dropped_fields,
            "always_loaded_bytes": 0,
            "estimated_tokens": 0,
            "target_reduction_pct": TARGET_REDUCTION_PCT,
            "actual_reduction_pct": 0,
            "target_met": False,
        },
    }

    # The manifest describes its own boundary size. Iterate until the digit count
    # stabilizes, then write exactly the bytes that were measured.
    manifest_path = run_root / "manifest.json"
    for _ in range(6):
        manifest_text = _compact(manifest) + "\n"
        always_loaded = core["bytes"] + len(manifest_text.encode("utf-8"))
        audit_bytes = len(audit_text.encode("utf-8"))
        reduction = 100.0 * (1.0 - always_loaded / audit_bytes) if audit_bytes else 0.0
        next_budget = {
            **manifest["budget"],
            "always_loaded_bytes": always_loaded,
            # Stable same-fixture estimate for the mixed CJK/ASCII payload. The
            # hard invariant remains serialized UTF-8 bytes.
            "estimated_tokens": math.ceil(always_loaded / 3),
            "actual_reduction_pct": round(reduction, 1),
            "target_met": (
                reduction >= TARGET_REDUCTION_PCT
                or audit_bytes <= ALWAYS_LOADED_BUDGET_BYTES
            ),
        }
        if next_budget == manifest["budget"]:
            break
        manifest["budget"] = next_budget
    manifest_text = _compact(manifest) + "\n"
    measured = core["bytes"] + len(manifest_text.encode("utf-8"))
    if measured > ALWAYS_LOADED_BUDGET_BYTES:
        raise ValueError(
            "daily brief always-loaded context exceeds budget: "
            f"{measured}>{ALWAYS_LOADED_BUDGET_BYTES} bytes"
        )
    _atomic_write(manifest_path, manifest_text)
    manifest["manifest_path"] = str(manifest_path)
    return stamped, manifest


def validate_run_bundle(audit_path: Path, manifest_path: Path) -> list[str]:
    """Validate hashes and generation identity across one preflight run."""
    issues = []
    try:
        audit_text = audit_path.read_text(encoding="utf-8")
        audit = json.loads(audit_text)
        manifest_text = manifest_path.read_text(encoding="utf-8")
        manifest = json.loads(manifest_text)
    except Exception as exc:
        return [f"context generation bundle 解析失败: {exc}"]

    generation_id = audit.get("generation_id")
    if not generation_id or manifest.get("generation_id") != generation_id:
        issues.append("context generation_id 缺失或 manifest 跨代")
    if manifest.get("audit", {}).get("sha256") != _sha256_text(audit_text):
        issues.append("context generation audit hash 不匹配")

    core_entry = manifest.get("core") or {}
    entries = [core_entry, *(manifest.get("bundles") or {}).values()]
    covered = set()
    core_payload = None
    for entry in entries:
        path = Path(entry.get("path") or "")
        try:
            text = path.read_text(encoding="utf-8")
            payload = json.loads(text)
        except Exception as exc:
            issues.append(f"context generation artifact 不可读: {path}: {exc}")
            continue
        if entry.get("sha256") != _sha256_text(text):
            issues.append(f"context generation artifact hash 不匹配: {path.name}")
        if payload.get("_meta", {}).get("generation_id") != generation_id:
            issues.append(f"context generation artifact 跨代: {path.name}")
        covered.update(entry.get("fields") or [])
        covered.update(entry.get("budget_dropped_fields") or [])
        if entry is core_entry:
            core_payload = payload

    expected = set(audit) - {"generation_id"}
    if covered != expected:
        issues.append(
            "context generation manifest 字段覆盖不完整: "
            f"missing={sorted(expected - covered)}, extra={sorted(covered - expected)}"
        )
    missing_core = [field for field in CORE_FIELDS if field not in audit]
    if missing_core:
        issues.append(f"context generation 必需 core 行动字段缺失: {missing_core}")
    if core_payload is not None:
        for field in CORE_FIELDS:
            if field in audit and (field not in core_payload or core_payload[field] != audit[field]):
                issues.append(
                    f"context generation core 行动字段缺失或与 audit 不一致: {field}"
                )
    measured = core_entry.get("bytes", 0) + len(manifest_text.encode("utf-8"))
    budget = manifest.get("budget") or {}
    if (
        measured != budget.get("always_loaded_bytes")
        or measured > budget.get("max_always_loaded_bytes", 0)
    ):
        issues.append(
            "context generation always-loaded budget 记录不匹配或已超限"
        )
    oversized = {
        name: entry.get("bytes", 0)
        for name, entry in (manifest.get("bundles") or {}).items()
        if entry.get("bytes", 0) > budget.get("max_single_bundle_bytes", 0)
    }
    if oversized:
        issues.append(
            f"context generation lazy bundle 已超单次加载预算: {oversized}"
        )
    for name, entry in (manifest.get("tools") or {}).items():
        path = Path(entry.get("path") or "")
        try:
            text = path.read_text(encoding="utf-8")
            payload = json.loads(text)
        except Exception as exc:
            issues.append(f"context tool artifact 不可读: {name}: {exc}")
            continue
        if entry.get("sha256") != _sha256_text(text):
            issues.append(f"context tool artifact hash 不匹配: {name}")
        if (
            entry.get("generation_id") != generation_id
            or payload.get("_meta", {}).get("generation_id") != generation_id
        ):
            issues.append(f"context tool artifact 跨代: {name}")
    return issues


def read_artifact(manifest_path: Path, kind: str, *, observe=False) -> str:
    """Read one generation-checked core/bundle for model consumption."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = (
        manifest.get("core") or {}
        if kind == "core"
        else (manifest.get("bundles") or {}).get(kind) or {}
    )
    if not entry:
        raise ValueError(f"unknown brief context artifact: {kind}")
    path = Path(entry["path"])
    text = path.read_text(encoding="utf-8")
    payload = json.loads(text)
    generation_id = manifest.get("generation_id")
    if (
        entry.get("generation_id") != generation_id
        or payload.get("_meta", {}).get("generation_id") != generation_id
        or entry.get("sha256") != _sha256_text(text)
    ):
        raise ValueError(f"brief context artifact failed generation/hash check: {kind}")
    if observe and kind in {"core", "extras", *BUNDLE_FIELDS}:
        record(generation_id, "context_" + kind, len(text.encode("utf-8")))
    return text


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--core", action="store_true")
    group.add_argument("--bundle", choices=tuple(BUNDLE_FIELDS) + ("extras",))
    args = parser.parse_args()
    print(read_artifact(args.manifest, "core" if args.core else args.bundle, observe=True), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
