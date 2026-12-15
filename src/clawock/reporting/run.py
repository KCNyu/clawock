"""`clawock report-run`: the one scheduled-report command.

Stages are fixed here, not in a shell script or a prompt:

    prepare (code) -> writer brief (code) -> writer adapter -> evidence binder
                  -> submit (code) -> one writer revision on errors

The writer no longer receives file paths to mine. `brief.build_brief` renders
one compact brief — each fact beside the `{{id}}` the binder will expand — so a
report turn is a few tool calls instead of a dozen, and the numbers it may cite
are exactly the ones this generation owns.

The writer only produces a draft and optional data refs. It never calls
postflight, submit or delivery, and it never sees an internal `/ctx` pointer:
the evidence catalog gives it business-shaped IDs and the binder resolves them.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
from contextlib import contextmanager
from dataclasses import replace
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from clawock.providers import openclaw
from clawock.reporting.evidence import (
    RawContextToken,
    UnknownReference,
    build_catalog,
    read_refs,
    render,
    write_catalog,
)
from clawock import research_records
from clawock.reporting.brief import build_brief
from clawock.reporting.researchers import (
    ResearchError as ResearcherError,
    ResearchRequest,
    get_researcher,
)
from clawock.reporting.writers import (
    WriterError,
    WriteRequest,
    get_writer,
    load_builtin as load_writers,
)
from clawock.reporting.writers.mcode import is_sensitive_input_error
from clawock.reporting.researchers import load_builtin as load_researchers
from clawock.scheduling import host_trigger, load_contract
from clawock.workspace import workspace_root

EXIT_LOCKED = 75
REPORT_SLOTS = {
    ("hk", "open"),
    ("hk", "mid"),
    ("hk", "pm"),
    ("hk", "close"),
    ("us", "open"),
    ("us", "close"),
}
SUBMIT_OK = {"ok", "warn", "pass"}

#: Named authoring profiles, so a crontab line picks a lane instead of six
#: flags, and future slots can differ without code changes.
MODES = {
    "fast": {
        "research": "mcode", "research_steps": 8, "research_effort": "low",
        "research_max_records": 8, "single_shot": True,
        "authoring_mode": "narrative",
    },
    "deep": {
        "research": "mcode", "research_steps": 10, "research_effort": "default",
        "research_max_records": 12, "single_shot": False,
        "authoring_mode": "narrative",
    },
    "cheap": {
        "research": "none", "single_shot": True, "authoring_mode": "narrative",
    },
    "strict": {
        "research": "none", "single_shot": True, "authoring_mode": "strict",
    },
}


def apply_mode(args) -> None:
    """Fill unset knobs from `--mode`; an explicit flag always wins."""
    profile = MODES.get(getattr(args, "mode", "fast"), MODES["fast"])
    research_model = getattr(args, "research_model", None) or getattr(args, "model", "")
    for key, value in profile.items():
        if getattr(args, key, None) is None:
            if key == "research_effort" and not str(research_model).startswith("minimax/"):
                setattr(args, key, "")
            else:
                setattr(args, key, value)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe(value: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in value)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _json_tail(text: str) -> dict:
    for line in reversed((text or "").strip().splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return {}


def _ledger(args, entry: dict) -> None:
    path = Path(args.ledger)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": _now(), **entry}, ensure_ascii=False) + "\n")


@contextmanager
def _lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = path.open("w")
    try:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False, path
            return
        yield True, path
    finally:
        try:
            fcntl.flock(fh, fcntl.LOCK_UN)
        finally:
            fh.close()


def _workspace(args) -> Path:
    return Path(args.workspace or workspace_root()).resolve()


def _clawock_argv(*argv: str) -> list[str]:
    return [sys.executable, "-m", "clawock", "report-pipeline", *argv]


def _clawock(args, argv: list[str], timeout: int) -> tuple[int, dict, str]:
    try:
        done = subprocess.run(
            _clawock_argv(*argv),
            cwd=str(_workspace(args)),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return 124, {}, f"clawock {' '.join(argv)} timed out after {timeout}s"
    out = (done.stdout or "") + (done.stderr or "")
    return done.returncode, _json_tail(done.stdout or ""), out


def _job(args) -> dict:
    contract = load_contract(workspace=_workspace(args))
    jobs = [j for j in contract.get("jobs", []) if j.get("name") == args.job]
    if len(jobs) != 1:
        raise SystemExit(f"expected one cron job: {args.job}")
    job = jobs[0]
    if not host_trigger(job):
        raise SystemExit(f"{args.job}: contract does not say trigger.by=host")
    if job.get("enabled", True) is not True:
        raise SystemExit(f"{args.job}: disabled in contract")
    state = openclaw.read_jobs("auto")
    matches = [j for j in state.entries if j.get("name") == args.job]
    if (state.source not in {"sqlite", "cli"} or len(matches) != 1
            or matches[0].get("enabled") is not False):
        raise SystemExit(f"{args.job}: cannot verify OpenClaw scheduler is disabled")
    return job


def _writer_request(
    args,
    packet: Path,
    context_file: Path,
    market: str,
    phase: str,
    brief: Path | None,
    budget: int,
) -> WriteRequest:
    draft = packet / "prose.draft.md"
    refs = packet / "data_refs.json"
    evidence = packet / "evidence.json"
    return WriteRequest(
        workspace=_workspace(args),
        context_file=context_file,
        evidence_file=evidence,
        prose_out=draft,
        data_refs_out=refs,
        market=market,
        phase=phase,
        job=args.job,
        budget=budget,
        timeout=args.timeout,
        model=args.model,
        effort=args.effort,
        brief=brief,
        single_shot=bool(getattr(args, "single_shot", False)),
        options={
            "mcode": args.mcode,
            "openclaw": args.openclaw,
            "agent": args.openclaw_agent,
            "session_key": args.openclaw_session_key,
            "permission": args.permission,
            "prompt_mode": args.prompt_mode,
            "max_steps": args.max_steps,
            "system_prompt": getattr(args, "system_prompt", "persona"),
            "ptc": bool(getattr(args, "mcode_ptc", False)),
            "authoring_mode": getattr(args, "authoring_mode", "narrative"),
        },
    )


def _authoring_budget(context: dict, fallback: int) -> int:
    """Reuse prepare's budget for this generation without reassembling the card."""
    value = (context.get("authoring") or {}).get("rendered_prose_budget_chars")
    return min(value, fallback) if type(value) is int and value > 0 else fallback


def _bind(packet: Path, final_prose: Path, catalog: dict) -> list[str]:
    draft = packet / "prose.draft.md"
    source = draft if draft.exists() else final_prose
    if not source.exists():
        raise UnknownReference([])
    prose = source.read_text(encoding="utf-8")
    rendered, used = render(prose, catalog)
    refs = read_refs(packet / "data_refs.json")
    missing = [ref for ref in refs if ref not in catalog]
    if missing:
        raise UnknownReference(missing)
    final_prose.write_text(rendered, encoding="utf-8")
    return sorted(set(used) | set(refs))


def _bind_issue(exc: Exception) -> dict:
    """The one repair instruction a binding failure can ask the writer for."""
    if isinstance(exc, UnknownReference):
        ids = ", ".join(getattr(exc, "ids", ())[:12])
        return {
            "severity": "error",
            "path": "/prose",
            "message": f"正文引用了不存在的证据 ID：{ids}；"
            "只能逐字照抄写作包里列出的令牌。",
        }
    return {
        "severity": "error",
        "path": "/prose",
        "message": "正文出现 [[/ctx/...]] 原始路径；改成写作包里的 {{语义ID}}。",
    }


def _mcode_standard_retry_request(request: WriteRequest) -> WriteRequest:
    """Retry single-shot mcode in standard mode (default system prompt, tools off).

    MiniMax's `minimax_api` BYOK input safety filter (`400 input new_sensitive
    (1026)`) applies a stricter short-prefix screen to `--mode lightweight`
    than to mcode's standard coding-agent context. Retrying once in standard
    mode with `--permission off` keeps the exact same MiniMax model, disables
    all tool execution, and recovers from unexpected third-party headline words.
    """
    return replace(
        request,
        options={
            **request.options,
            "lightweight": False,
            "system_prompt": "mcode",
            "permission": "off",
            "max_steps": 2,
        },
    )


def _pipeline(args, job: dict, tag: str) -> int:
    load_writers()
    load_researchers()
    market, phase = job.get("market"), job.get("phase")
    if (market, phase) not in REPORT_SLOTS:
        print(f"report-run: unsupported report slot {market}/{phase}", file=sys.stderr)
        return 2
    rc, receipt, out = _clawock(
        args, ["report", "prepare", "--market", market, "--phase", phase, "--json"], 900
    )
    _ledger(
        args,
        {
            "event": "prepare",
            "tag": tag,
            "job": args.job,
            "status": receipt.get("status"),
            "exit": rc,
            "context_id": receipt.get("context_id"),
        },
    )
    if rc == 0 and receipt.get("status") == "market_closed":
        print("market_closed", file=sys.stderr)
        return 0
    if rc != 0 or receipt.get("status") not in {"ok", "warning"}:
        print(f"prepare failed rc={rc}: {out[-500:]}", file=sys.stderr)
        return rc or 2
    context = receipt.get("context") or {}
    context_id = receipt.get("context_id")
    if not isinstance(context_id, str) or not context_id.strip() or context.get("complete") is not True:
        _ledger(args, dict(event="prepare_error", tag=tag, job=args.job, reason="incomplete_packet"))
        return 2
    prose_raw = context.get("prose_path")
    if not prose_raw:
        _ledger(args, dict(event="prepare_error", tag=tag, job=args.job, reason="missing_prose_path"))
        print("prepare receipt has no prose_path", file=sys.stderr)
        return 2
    final_prose = Path(prose_raw)
    context_file = final_prose.parent / "context.json"
    packet = context_file.parent
    try:
        ctx = json.loads(context_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _ledger(args, dict(event="prepare_error", tag=tag, job=args.job, reason="unreadable_context"))
        print(f"cannot read context: {exc}", file=sys.stderr)
        return 2
    if (ctx.get("context_id"), ctx.get("market"), ctx.get("phase")) != (context_id, market, phase):
        _ledger(args, dict(event="prepare_error", tag=tag, job=args.job, reason="packet_mismatch"))
        return 2
    catalog = build_catalog(ctx)
    write_catalog(packet / "evidence.json", catalog)
    narrative = getattr(args, "authoring_mode", "strict") == "narrative"
    budget = _authoring_budget(context, args.budget)
    background_brief = build_brief(
        ctx, catalog, market=market, phase=phase, budget=budget, narrative=narrative
    )

    records: dict = {}
    research = getattr(args, "research", "none")
    if research != "none":
        try:
            researcher = get_researcher(research)
        except ResearcherError as exc:
            _ledger(args, {"event": "research", "tag": tag, "job": args.job,
                           "researcher": research, "status": "unavailable",
                           "error": str(exc)})
        else:
            focus = tuple(
                row["ticker"] for row in (ctx.get("anomalies") or [])
                if isinstance(row, dict) and row.get("ticker")
            )
            research_model = getattr(args, "research_model", None) or args.model
            research_effort = getattr(args, "research_effort", None)
            if research_effort is None:
                research_effort = "low" if str(research_model).startswith("minimax/") else ""
            result = researcher.run(
                ResearchRequest(
                    workspace=_workspace(args),
                    context_file=context_file,
                    market=market,
                    phase=phase,
                    brief=background_brief,
                    focus=focus,
                    timeout=getattr(args, "research_timeout", 420),
                    max_steps=getattr(args, "research_steps", 8),
                    effort=research_effort,
                    max_records=getattr(args, "research_max_records", 8),
                    model=research_model,
                    options={"mcode": args.mcode},
                )
            )
            rejected_research: list[dict] = []
            if result.ok:
                records, rejected_research = research_records.filter_for_context(
                    result.records, ctx
                )
            _ledger(args, {
                "event": "research", "tag": tag, "job": args.job,
                "researcher": research,
                "status": "ok" if records else ("filtered_empty" if result.ok else ("empty" if not result.error else "error")),
                "records": len(records),
                "rejected_records": len(rejected_research),
                "rejected_reasons": [
                    f"{item['key']}: {'; '.join(item['reasons'])}"
                    for item in rejected_research[:8]
                ],
                "elapsed_s": result.elapsed_s,
                "usage": result.usage,
                "session": result.session,
                "error": result.error[:300] if result.error else "",
            })
            if records:
                ctx = research_records.merge(ctx, records)
                catalog = build_catalog(ctx)
                write_catalog(packet / "evidence.json", catalog)

    brief_path = None
    brief_chars = 0
    if not getattr(args, "no_brief", False):
        brief_text = (
            build_brief(ctx, catalog, market=market, phase=phase,
                        budget=budget, narrative=narrative)
            if records else background_brief
        )
        brief_path = packet / "writer-brief.md"
        brief_path.write_text(brief_text, encoding="utf-8")
        brief_chars = len(brief_text)
    research_path = None
    if records:
        research_path = packet / "research.json"
        research_records.dump(research_path, records)
    request = _writer_request(args, packet, context_file, market, phase, brief_path, budget)
    writer = get_writer(args.writer)
    sensitive_retried = False
    try:
        draft = writer.generate(request)
    except WriterError as exc:
        if (
            args.writer == "mcode"
            and request.single_shot
            and request.options.get("lightweight", True)
            and is_sensitive_input_error(str(exc))
        ):
            sensitive_retried = True
            _ledger(
                args,
                {
                    "event": "writer_sensitive_retry",
                    "tag": tag,
                    "job": args.job,
                    "writer": args.writer,
                    "strategy": "standard_mode",
                    "error": str(exc)[:300],
                },
            )
            request = _mcode_standard_retry_request(request)
            try:
                draft = writer.generate(request)
            except WriterError as again:
                print(f"writer {args.writer} failed after sensitive retry: {again}", file=sys.stderr)
                _ledger(
                    args,
                    {
                        "event": "writer_error",
                        "tag": tag,
                        "job": args.job,
                        "writer": args.writer,
                        "after_sensitive_retry": True,
                        "error": str(again),
                    },
                )
                return 2
        else:
            print(f"writer {args.writer} failed: {exc}", file=sys.stderr)
            _ledger(
                args,
                {
                    "event": "writer_error",
                    "tag": tag,
                    "job": args.job,
                    "writer": args.writer,
                    "error": str(exc),
                },
            )
            return 2
    repaired = False
    try:
        used = _bind(packet, final_prose, catalog)
    except (UnknownReference, RawContextToken) as exc:
        repaired = True
        # One bounded repair. An invented or raw ID is exactly what the writer
        # can fix from the brief, so it must not cost the submit turn.
        _ledger(
            args,
            {
                "event": "bind_revise",
                "usage": draft.usage,
                "elapsed_s": draft.elapsed_s,
                "tag": tag,
                "job": args.job,
                "writer": args.writer,
                "error": str(exc)[:300],
            },
        )
        try:
            revised = writer.revise(request, draft, [_bind_issue(exc)])
            used = _bind(packet, final_prose, catalog)
        except (WriterError, UnknownReference, RawContextToken) as again:
            print(f"evidence binding failed: {again}", file=sys.stderr)
            _ledger(
                args,
                {
                    "event": "bind_error",
                    "tag": tag,
                    "job": args.job,
                    "writer": args.writer,
                    "error": str(again),
                },
            )
            return 2
        draft = revised
    _ledger(
        args,
        {
            "event": "write",
            "tag": tag,
            "job": args.job,
                "writer": args.writer,
                "session": draft.session,
                "usage": draft.usage,
                "model": draft.model,
                "elapsed_s": draft.elapsed_s,
                "brief_chars": brief_chars,
                "budget": budget,
                "single_shot": request.single_shot,
                "research_records": len(records),
                "research_refs": len([item for item in used if item.startswith("research.")]),
                "refs": used,
                "refs_count": len(used),
                **({"sensitive_retry": True} if sensitive_retried else {}),
            },
    )
    if args.dry_run:
        print(f"dry-run: wrote {request.prose_out} and {final_prose}", file=sys.stderr)
        return 0
    submit_argv = [
        "report",
        "submit",
        "--market", market,
        "--phase", phase,
        "--context-id",
        str(context_id),
        "--authoring-mode",
        getattr(args, "authoring_mode", "strict"),
    ]
    if research_path is not None:
        submit_argv += ["--research-file", str(research_path)]
    submit_argv.append("--json")
    rc, submitted, out = _clawock(args, submit_argv, 600)
    _ledger(
        args,
        {
            "event": "submit",
            "tag": tag,
            "job": args.job,
            "status": submitted.get("status"),
            "exit": rc,
            "context_id": context_id,
            "delivery": submitted.get("delivery"),
        },
    )
    if rc == 0 and submitted.get("status") == "revise" and repaired:
        _ledger(args, dict(event="revision_exhausted", tag=tag, job=args.job))
        # Postflight claimed the one-shot revision lock on the first submit and
        # delivered nothing. Re-submitting once without another writer turn lets
        # postflight see the lock is taken and execute its canonical fail-closed
        # data-block delivery instead of leaving the slot silently empty.
        rc, submitted, out = _clawock(args, submit_argv, 600)
        _ledger(
            args,
            {
                "event": "submit",
                "tag": tag,
                "job": args.job,
                "status": submitted.get("status"),
                "exit": rc,
                "context_id": context_id,
                "delivery": submitted.get("delivery"),
                "after_exhausted": True,
            },
        )
    elif rc == 0 and submitted.get("status") == "revise" and not repaired:
        issues = [
            i for i in submitted.get("issues", []) if i.get("severity") == "error"
        ]
        revise_ok = False
        try:
            revised = writer.revise(request, draft, issues)
            used = _bind(packet, final_prose, catalog)
            revise_ok = True
        except (WriterError, UnknownReference, RawContextToken) as exc:
            print(f"revision failed: {exc}", file=sys.stderr)
            _ledger(
                args,
                {
                    "event": "writer_error",
                    "tag": tag,
                    "job": args.job,
                    "writer": args.writer,
                    "error": str(exc),
                    "after_revise": True,
                },
            )
            # The first submit already claimed the one-shot revision lock and
            # delivered nothing; re-submitting lets postflight fail-closed to
            # the deterministic data block rather than exiting with zero send.
            rc, submitted, out = _clawock(args, submit_argv, 600)
            _ledger(
                args,
                {
                    "event": "submit",
                    "tag": tag,
                    "job": args.job,
                    "status": submitted.get("status"),
                    "exit": rc,
                    "context_id": context_id,
                    "delivery": submitted.get("delivery"),
                    "after_revise_error": True,
                },
            )
        if revise_ok:
            _ledger(
                args,
                {
                    "event": "write",
                    "tag": tag,
                    "job": args.job,
                    "writer": args.writer,
                    "session": revised.session,
                    "usage": revised.usage,
                    "model": revised.model,
                    "elapsed_s": revised.elapsed_s,
                    "brief_chars": brief_chars,
                    "budget": budget,
                    "single_shot": request.single_shot,
                    "research_records": len(records),
                    "research_refs": len([item for item in used if item.startswith("research.")]),
                    "refs": used,
                    "refs_count": len(used),
                    "after_revise": True,
                },
            )
            rc, submitted, out = _clawock(args, submit_argv, 600)
            _ledger(
                args,
                {
                    "event": "submit",
                    "tag": tag,
                    "job": args.job,
                    "status": submitted.get("status"),
                    "exit": rc,
                    "context_id": context_id,
                    "delivery": submitted.get("delivery"),
                    "after_revise": True,
                },
            )
    status = submitted.get("status")
    print(
        json.dumps(
            {
                "tag": tag,
                "writer": args.writer,
                "status": status,
                "context_id": context_id,
                "delivery": submitted.get("delivery"),
            },
            ensure_ascii=False,
        )
    )
    delivery = submitted.get("delivery") or {}
    confirmed = any(delivery.get(key) is True for key in ("wechat_sent", "telegram_sent"))
    if not rc and status in SUBMIT_OK and not confirmed:
        _ledger(args, dict(event="delivery_unconfirmed", tag=tag, job=args.job))
    return 0 if not rc and status in SUBMIT_OK and confirmed else 2


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="clawock report-run", description=__doc__.splitlines()[0]
    )
    ap.add_argument("--job", required=True)
    ap.add_argument(
        "--writer",
        default="mcode",
        help="writer adapter (mcode, openclaw; fake for tests)",
    )
    ap.add_argument("--workspace", type=Path)
    ap.add_argument(
        "--ledger",
        type=Path,
        default=None,
        help="JSONL ledger (default <workspace>/logs/cron-runs/runs.jsonl)",
    )
    ap.add_argument("--mcode", default=None, help="mcode executable")
    ap.add_argument("--openclaw", default=None, help="openclaw executable")
    ap.add_argument(
        "--openclaw-agent", default=None, help="OpenClaw agent id for the writer turn"
    )
    ap.add_argument("--openclaw-session-key", default=None)
    ap.add_argument("--model", default="minimax/MiniMax-M3.1-Flash")
    ap.add_argument("--effort", default=None)
    ap.add_argument("--prompt-mode", default="work")
    ap.add_argument("--permission", default="full", choices=("smart", "full", "off"))
    ap.add_argument("--timeout", type=int, default=1740)
    ap.add_argument(
        "--max-steps",
        type=int,
        default=24,
        help="cap on writer steps; the brief needs a handful, not a survey",
    )
    ap.add_argument("--budget", type=int, default=3800)
    ap.add_argument(
        "--mode",
        choices=tuple(MODES),
        default="fast",
        help=(
            "authoring profile: fast (bounded research + one write), deep "
            "(research + tool-using writer), cheap (no research), strict "
            "(no research, strict prose gates). Explicit flags override it."
        ),
    )
    ap.add_argument(
        "--authoring-mode",
        choices=("strict", "narrative"),
        default=None,
        help=(
            "prose policy: narrative treats the generated card as the source of "
            "record and only enforces sections/length/identifiers/plan consistency; "
            "strict also binds every reading to a same-generation token"
        ),
    )
    ap.add_argument(
        "--no-brief",
        action="store_true",
        help="hand the writer context/evidence paths instead of the brief",
    )
    ap.add_argument(
        "--no-single-shot",
        dest="single_shot",
        action="store_false",
        default=None,
        help="use the tool-using writer instead of a tool-free lightweight turn",
    )
    ap.add_argument(
        "--mcode-ptc",
        action="store_true",
        help="keep mcode programmatic tool calling (adds a 25 KiB tool description)",
    )
    ap.add_argument(
        "--system-prompt",
        default="persona",
        choices=("persona", "mcode"),
        help="writer personality: the lean report persona, or mcode's own identity",
    )
    ap.add_argument(
        "--research",
        choices=("mcode", "none"),
        default=None,
        help="research transport: one bounded agent pass, or none for the cheap lane",
    )
    ap.add_argument("--research-steps", type=int, default=None)
    ap.add_argument("--research-effort", default=None)
    ap.add_argument("--research-model", default=None)
    ap.add_argument("--research-max-records", type=int, default=None)
    ap.add_argument("--research-timeout", type=int, default=420)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--tag")
    return ap


def _run(args) -> int:
    apply_mode(args)
    if args.ledger is None:
        args.ledger = _workspace(args) / "logs" / "cron-runs" / "runs.jsonl"
    if args.effort is None and args.model.startswith("minimax/"):
        args.effort = "low"
    if not getattr(args, "mcode", None):
        args.mcode = os.environ.get("CLAWOCK_MCODE") or shutil.which("mcode") or ""
    load_writers()
    load_researchers()
    tag = args.tag or f"{_safe(args.job)}-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}"
    lock = _workspace(args) / "logs" / "cron-runs" / "locks" / f"{_safe(args.job)}.lock"
    with _lock(lock) as (acquired, lock_path):
        _ledger(
            args,
            {
                "event": "start",
                "tag": tag,
                "job": args.job,
                "writer": args.writer,
                "slot": _now(),
                "lock": str(lock_path),
            },
        )
        if not acquired:
            _ledger(
                args, {"event": "skip", "tag": tag, "job": args.job, "reason": "locked", "exit": EXIT_LOCKED}
            )
            print(f"skip: {args.job} is already running", file=sys.stderr)
            return EXIT_LOCKED
        failure = {}
        try:
            rc = _pipeline(args, _job(args), tag)
        except (Exception, SystemExit) as exc:
            rc = 2
            failure["error_type"] = type(exc).__name__
            if isinstance(exc, SystemExit):
                failure["reason"] = str(exc)
            print(f"report-run failed: {exc}", file=sys.stderr)
        _ledger(
            args,
            {
                "event": "end",
                **failure,
                "tag": tag,
                "job": args.job,
                "writer": args.writer,
                "status": "succeeded" if rc == 0 else "failed",
                "exit": rc,
            },
        )
        return rc


def main(argv=None) -> int:
    return _run(build_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
