"""Offline authoring experiments over an explicitly frozen market generation."""
from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Mapping, Protocol

from clawock import prose_claims
from clawock.automation import delivery_receipts
from clawock.context.assembly import ContextBundle, ContextDocument
from clawock.harness import _watchdog_common, pipeline, report, run_usage
from clawock.harness.agent_run import CoreArtifactValidator
from clawock.safe_io import safe_write_json


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _identity(value) -> str:
    return _digest(json.dumps(value, sort_keys=True, ensure_ascii=False))


def _file(root: Path, name: str) -> Path:
    relative = Path(name)
    if (relative.is_absolute() or ".." in relative.parts
            or relative == Path(".") or relative.as_posix() != name):
        raise ValueError(f"invalid fixture path: {name!r}")
    path = root / relative
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"expected a regular fixture file: {name!r}")
    return path


def _read(root: Path, name: str) -> str:
    return _file(root, name).read_bytes().decode("utf-8")


def _object(text: str) -> dict:
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


@dataclass(frozen=True)
class AuthoringInput:
    generation_id: str
    context: ContextBundle
    prompt: str

    @property
    def context_fingerprint(self) -> str:
        return _identity([(doc.name, doc.sha256) for doc in self.context.documents])

    @property
    def fingerprint(self) -> str:
        return _identity([self.generation_id, self.context_fingerprint,
                          _digest(self.prompt)])


@dataclass(frozen=True)
class Execution:
    artifacts: Mapping[str, str]
    visible_model_turns: int = 0
    prompt_tokens: int | None = None
    runtime_wall_seconds: float | None = None
    context_tokens: int | None = None


class Executor(Protocol):
    def __call__(self, inputs: AuthoringInput) -> Execution: ...


def _artifacts(root, files):
    return {name: _read(root, path) for name, path in files.items()}


def _artifact_hashes(artifacts):
    return {name: _digest(text) for name, text in artifacts.items()}


def _record(root: Path, inputs: AuthoringInput) -> Execution:
    capture = _object(_read(root, "record.json"))
    if capture["input_sha256"] != inputs.fingerprint:
        raise ValueError("record does not match frozen authoring input")
    turns, tokens, elapsed = run_usage.measure_frozen_authoring(
        _file(root, capture["transcript"]))
    return Execution(_artifacts(root, capture["artifacts"]), turns, tokens, elapsed)


def _check_context(ctx, workflow, generation):
    if workflow not in ("report", "intraday") or ctx["market"] not in ("hk", "us"):
        raise ValueError("expected a report or intraday market context")
    if ctx["context_id"] != generation or not generation:
        raise ValueError("context belongs to another generation")
    if ctx["status"] != "ok":
        raise ValueError("replay needs a completed frozen preflight")
    if workflow == "report" and report._unusable_context(ctx):
        raise ValueError("frozen report preflight is missing required fields")
    if workflow == "intraday" and ctx.get("delivery_mode") in ("no_change", "unchanged_receipt"):
        raise ValueError("frozen intraday context has no authoring step")


def _validate(ctx, workflow, artifacts, workspace):
    if not artifacts:
        return "empty", [pipeline.issue("empty_authoring", "error",
                                       "executor returned no artifacts", "/prose")], [], ""
    core = CoreArtifactValidator().validate(artifacts)
    if core:
        return "fail", [pipeline.issue(row.code, "error", row.message, "/artifacts")
                        for row in core], [], ""
    if "prose.md" not in artifacts:
        return "fail", [pipeline.issue("missing_prose", "error", "expected prose.md", "/prose")], [], ""
    prose = artifacts["prose.md"]
    if workflow == "report":
        body, messages = report.prepare_report(ctx, prose, workspace)
        verdict = report.categorize(messages)
    else:
        from clawock.harness import intraday_postflight

        if ctx.get("delivery_mode") == "review_candidate" and prose.strip() == "SILENT":
            return "no_change", [], [], ""
        body, _, messages, _ = intraday_postflight.prepare_prose(ctx, prose, workspace)
        verdict = intraday_postflight.categorize(messages)
        _, prose = intraday_postflight.split_next_trigger(prose)
    citations = []
    if verdict in ("pass", "warn") and prose_claims.enabled(ctx):
        renderer = prose_claims.ClaimRenderer(ctx, receipts=ctx.get("compute_receipts", ()))
        renderer.render(prose, "replay")
        citations = sorted(token for token in renderer.resolved_tokens
                           if token.endswith(("|cite", "/cite")))
    return verdict, pipeline.findings(messages, verdict, workflow), citations, body


def _simulate(workspace, ctx, workflow, kind, body, available):
    slot = (ctx.get("heartbeat") or {}).get("slot")
    identity = {"market": ctx["market"], "phase": ctx.get("phase"), "date": ctx["date"]}
    marker = delivery_receipts.receipt_path(workspace, workflow, **identity)
    claim = workspace / delivery_receipts.claim_name(workflow, slot=slot, **identity)
    channels = (delivery_receipts.CHANNELS[workflow] if kind == "semantic"
                else ("telegram",) if kind == "fallback" else ())
    attempts = []

    def attempt():
        prior = _watchdog_common.delivered_channels(marker, slot=slot)
        pending = [name for name, sent in zip(("wechat", "telegram"), prior, strict=True)
                   if name in channels and not sent]
        if not pending or not _watchdog_common.claim_send(claim)[0]:
            return
        attempts.extend(pending)
        sent = tuple(previous or name in pending and available[name]
                     for name, previous in zip(("wechat", "telegram"), prior, strict=True))

        def write_receipt(result):
            wechat, telegram = result
            safe_write_json(marker, delivery_receipts.build_receipt(
                ts=0, sent_ok=wechat, tg_ok=telegram, slot=slot, context_id=ctx["context_id"],
                delivery_state=kind, simulated=True, body_sha256=_digest(body)))
            return True

        _, written = _watchdog_common.send_under_claim(claim, lambda: sent, write_receipt)
        if not written:
            raise OSError("simulated delivery receipt was not written")

    attempt()
    first = len(attempts)
    attempt()
    wechat, telegram = _watchdog_common.delivered_channels(marker, slot=slot)
    return {"simulated": True, "kind": kind, "wechat": wechat, "telegram": telegram,
            "attempts": attempts[:first], "retry_attempts": attempts[first:],
            "receipt": _object(marker.read_text(encoding="utf-8")) if marker.exists() else None}


def replay(fixture: Path, *, executor: Executor | None = None, record: Path | None = None) -> dict:
    """Validate one frozen run and simulate receipt/retry in a fresh workspace."""
    started = perf_counter()
    fixture = fixture.resolve()
    manifest_text = _read(fixture, "fixture.json")
    spec = _object(manifest_text)
    if spec["schema_version"] != 1 or (record is not None and executor is not None):
        raise ValueError("expected fixture schema 1 and at most one executor")
    context, generation, workflow = spec["context"], spec["generation_id"], spec["workflow"]
    names = (context["primary"], *context.get("packets", ()))
    if len(set(names)) != len(names):
        raise ValueError("duplicate context documents")
    bundle = ContextBundle(tuple(ContextDocument(name, Path(name), _read(fixture, name))
                                 for name in names))
    ctx = _object(bundle.documents[0].text)
    _check_context(ctx, workflow, generation)
    for packet in bundle.documents[1:]:
        metadata = _object(packet.text)
        if metadata.get("context_id", metadata.get("generation_id")) != generation:
            raise ValueError(f"packet belongs to another generation: {packet.name}")
    receipts = {}
    for name in spec.get("compute_receipts", ()):
        receipts[name] = _read(fixture, name)
    ctx.pop("compute_receipts", None)
    if receipts:
        ctx["compute_receipts"] = []
        ids = set()
        for text in receipts.values():
            row = _object(text)
            receipt_id = row["receipt_id"]
            if row.get("kind") != "compute" or receipt_id in ids:
                raise ValueError("expected distinct frozen compute receipts")
            ids.add(receipt_id)
            ctx["compute_receipts"].append({key: value for key, value in row.items()
                                            if key != "inputs"})
    inputs = AuthoringInput(generation, bundle, _read(fixture, spec["prompt"]))
    golden = _artifacts(fixture, spec["accepted_artifacts"])
    empty = spec.get("empty_final_turn", False)
    if type(empty) is not bool:
        raise ValueError("empty_final_turn must be a boolean")
    fallback = spec.get("on_empty", "skip")
    if fallback not in ("skip", "fallback"):
        raise ValueError("on_empty must be skip or fallback")
    available = spec["simulated_channels"]
    if set(available) != {"wechat", "telegram"} or any(type(v) is not bool for v in available.values()):
        raise ValueError("simulated_channels requires boolean wechat and telegram outcomes")
    fixture_sha = _identity([_digest(manifest_text), inputs.fingerprint,
                            _artifact_hashes(golden), _artifact_hashes(receipts)])

    author_start = perf_counter()
    if record is not None:
        execution = _record(record.resolve(), inputs)
        mode = "record"
    elif executor is not None:
        execution = executor(inputs)
        mode = "executor"
    else:
        execution = Execution({} if empty else golden)
        mode = "stub"

    with TemporaryDirectory(prefix="clawock-authoring-replay-") as directory:
        workspace = Path(directory)
        validate_start = perf_counter()
        verdict, findings, citations, body = _validate(ctx, workflow, execution.artifacts, workspace)
        deliver_start = perf_counter()
        kind = "none"
        if verdict in ("pass", "warn"):
            kind = "semantic"
        elif verdict == "empty" and fallback == "fallback" and ctx.get("raw_wechat_block"):
            kind = "fallback"
            block = report.fallback_block(ctx) if workflow == "report" else ctx["raw_wechat_block"]
            body = _watchdog_common.deterministic_fallback(
                block, workflow, "authoring returned no artifacts")
        delivery = _simulate(workspace, ctx, workflow, kind, body, available)
    ended = perf_counter()
    observed = {"validation_status": verdict, "kind": delivery["kind"],
                "wechat": delivery["wechat"], "telegram": delivery["telegram"]}
    output_hashes = _artifact_hashes(execution.artifacts)
    return {
        "schema_version": 1, "workflow": workflow, "mode": mode,
        "generation_id": generation, "fixture_sha256": fixture_sha,
        "generation_sha256": _identity([generation, inputs.context_fingerprint,
                                       _artifact_hashes(receipts)]),
        "input_sha256": inputs.fingerprint,
        "visible_model_turns": execution.visible_model_turns,
        "runtime_wall_seconds": execution.runtime_wall_seconds,
        "prompt_tokens": execution.prompt_tokens,
        "context_tokens": execution.context_tokens,
        "context_bytes": sum(len(doc.text.encode("utf-8")) for doc in bundle.documents),
        "prompt_bytes": len(inputs.prompt.encode("utf-8")),
        "wall_seconds": ended - started,
        "stage_seconds": {"load": author_start - started,
                          "authoring": validate_start - author_start,
                          "validate": deliver_start - validate_start,
                          "simulated_delivery": ended - deliver_start},
        "validation_status": verdict, "validator_findings": findings,
        "accepted_citations": citations, "simulated_delivery": delivery,
        "artifact_sha256": output_hashes,
        "matches_frozen_artifacts": output_hashes == _artifact_hashes(golden),
        "expected": spec["expected"],
        "matches_expected": observed == spec["expected"],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--record", type=Path, help="read an offline runtime capture from this directory")
    args = parser.parse_args(argv)
    try:
        result = replay(args.fixture, record=args.record)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(2, f"authoring replay input error: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if result["matches_expected"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
