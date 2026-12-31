"""`clawock report-run`: the one scheduled-report command.

Stages are fixed here, not in a shell script or a prompt:

    prepare (code) -> optional bounded research -> writer brief (code)
                   -> writer adapter (via declarative fallback policy)
                   -> evidence binder -> submit (code) -> one bounded revision

The writer no longer receives file paths to mine. `brief.build_brief` renders
one compact brief — each fact beside the `{{id}}` the binder will expand — so a
report turn is one tool-free call instead of a dozen, and the numbers it may
cite are exactly the ones this generation owns.

The writer only produces a draft and optional data refs. It never calls
postflight, submit or delivery, and it never sees an internal `/ctx` pointer:
the evidence catalog gives it business-shaped IDs and the binder resolves them.
"""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from clawock import research_records
from clawock.harness import _harness_common, close_links, report_postflight
from clawock.providers import openclaw
from clawock.reporting.brief import build_brief
from clawock.reporting.evidence import (
    RawContextToken,
    UnknownReference,
    build_catalog,
    read_refs,
    render,
    write_catalog,
)
from clawock.reporting.policy import (
    RecoveryAction,
    execute_writer_with_policy,
    get_policy,
)
from clawock.reporting.researchers import (
    ResearchError as ResearcherError,
    ResearchRequest,
    get_researcher,
    load_builtin as load_researchers,
)
from clawock.reporting.writers import (
    NormalizedUsage,
    WriterError,
    WriteRequest,
    get_writer,
    load_builtin as load_writers,
)
from clawock.scheduling import host_trigger, load_contract, execution_for_job
from clawock.workspace import data_plane_only, workspace_root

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

#: Named CLI override presets for manual runs and offline comparisons.
#: Scheduled slots resolve their profile declaratively from
#: `config/cron-schedules.json` (`report_execution`).
MODES = {
    "fast": {
        "research": "mcode",
        "research_policy": "always",
        "research_steps": 8,
        "research_effort": "low",
        "research_max_records": 8,
        "single_shot": True,
        "authoring_mode": "narrative",
        "fallback_policy": "minimax_strict_v1",
    },
    "deep": {
        "research": "mcode",
        "research_policy": "always",
        "research_steps": 10,
        "research_effort": "default",
        "research_max_records": 12,
        "single_shot": False,
        "authoring_mode": "narrative",
        "fallback_policy": "minimax_strict_v1",
    },
    "cheap": {
        "research": "none",
        "research_policy": "none",
        "single_shot": True,
        "authoring_mode": "narrative",
        "fallback_policy": "minimax_strict_v1",
    },
    "strict": {
        "research": "none",
        "research_policy": "none",
        "single_shot": True,
        "authoring_mode": "strict",
        "fallback_policy": "minimax_strict_v1",
    },
    "strict-research": {
        "research": "mcode",
        "research_policy": "anomaly_only",
        "research_steps": 8,
        "research_effort": "low",
        "research_max_records": 8,
        "single_shot": True,
        "authoring_mode": "strict",
        "fallback_policy": "minimax_strict_v1",
    },
}


def apply_mode(args) -> None:
    """Fill unset knobs from `--mode`; explicit flags always win."""
    profile = dict(MODES.get(getattr(args, "mode", "fast"), MODES["fast"]))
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
    if entry.get("event") in {"write", "bind_revise", "intraday_retry_result",
                              "brief_retry_result", "intraday_retry_failed", "brief_retry_failed"}:
        usage = entry.get("normalized_usage") or {}
        entry = {**entry, "usage_status": "recorded" if usage.get("total_tokens") else "missing",
                 "billing_status": "unknown" if usage.get("cost_usd_billed") is None else "reported"}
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
            env={**os.environ, "CLAWOCK_REPORT_RUN_TAG": getattr(args, "_run_tag", "")},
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
    if (
        state.source not in {"sqlite", "cli"}
        or len(matches) != 1
        or matches[0].get("enabled") is not False
    ):
        raise SystemExit(f"{args.job}: cannot verify OpenClaw scheduler is disabled")
    # Attach resolved declarative execution profile (if declared in contract).
    if slot_cfg := execution_for_job(contract, job):
        job = {**job, "_execution_profile": slot_cfg}
    return job


def _scaled_research_budget(
    anomaly_count: int,
    *,
    configured_steps: int,
    configured_max_records: int,
    explicit_steps: bool = False,
    explicit_records: bool = False,
) -> tuple[int, int]:
    """Scale research steps and record cap by anomaly count unless explicitly pinned."""
    if anomaly_count <= 0:
        return (configured_steps if explicit_steps else 0), (
            configured_max_records if explicit_records else 0
        )
    if anomaly_count == 1:
        cap_steps, cap_records = 6, 4
    elif anomaly_count == 2:
        cap_steps, cap_records = 6, 6
    else:
        cap_steps, cap_records = configured_steps, configured_max_records
    steps = configured_steps if explicit_steps else min(configured_steps, cap_steps)
    records = (
        configured_max_records
        if explicit_records
        else min(configured_max_records, cap_records)
    )
    return max(1, steps), max(1, records)


def _research_digest(ctx: dict) -> str:
    """Compact factual digest for the researcher (~500 chars vs 5 KiB writer brief)."""
    market = str(ctx.get("market") or "")
    phase = str(ctx.get("phase") or "")
    day = research_records.session_day(ctx)
    lines = [f"市场：{market} {phase}｜交易日：{day}"]
    if ctx.get("prose_claims_version") == 2:
        fields = sorted(research_records.reading_tape(ctx))
        lines.append(f"readings 的 session 必须为交易日 {day}，来源发布日期须同日。"
                     "field 只能从以下路径逐字选取，不可重复：" + ("、".join(fields) or "无可用字段"))
    idx = ctx.get("index_direction") or {}
    if isinstance(idx, dict):
        bits = []
        if idx.get("hsi_pct") is not None:
            bits.append(f"恒指 {idx['hsi_pct']:+.2f}%")
        if idx.get("hstech_pct") is not None:
            bits.append(f"恒科 {idx['hstech_pct']:+.2f}%")
        if bits:
            lines.append("指数：" + "；".join(bits))
    peers = ctx.get("peer_scan") or {}
    anomalies = [
        row
        for row in (ctx.get("anomalies") or [])
        if isinstance(row, dict) and row.get("ticker")
    ]
    if anomalies:
        lines.append("异动标的：")
        for row in anomalies:
            tk = str(row["ticker"])
            move = row.get("move_pct")
            move_s = f"{float(move):+.2f}%" if isinstance(move, (int, float)) else ""
            pinfo = peers.get(tk) if isinstance(peers, dict) else None
            theme = (pinfo or {}).get("theme") or ""
            anchor = (pinfo or {}).get("anchor_ticker") or ""
            extra = " / ".join(x for x in (anchor, theme) if x)
            suffix = f"（{extra}）" if extra else ""
            lines.append(f"- {tk} {move_s}{suffix}")
    summary = (ctx.get("live_information") or {}).get("summary") or {}
    if isinstance(summary, dict):
        seen_titles: list[str] = []
        focus_set = {str(row["ticker"]) for row in anomalies} or set(summary)
        for tk in focus_set:
            for item in (summary.get(tk) or [])[:3]:
                if isinstance(item, dict):
                    title = str(item.get("title") or item.get("cite") or "").strip()
                    if title:
                        seen_titles.append(f"- [{tk}] {title[:90]}")
        if seen_titles:
            lines.append("已有资讯（请勿重复收录）：")
            lines.extend(seen_titles[:8])
    return "\n".join(lines) + "\n"


def _should_run_research(args, ctx: dict) -> tuple[bool, str]:
    research = getattr(args, "research", "none")
    policy = str(getattr(args, "research_policy", None) or "always")
    if research == "none" or policy == "none":
        return False, "disabled"
    if policy == "anomaly_only":
        anomalies = [
            row
            for row in (ctx.get("anomalies") or [])
            if isinstance(row, dict) and row.get("ticker")
        ]
        if not anomalies:
            return False, "no_anomalies"
    return True, "enabled"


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
    options = {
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
    }
    call_timeout = getattr(args, "call_timeout", None)
    if isinstance(call_timeout, int) and call_timeout > 0:
        options["call_timeout"] = call_timeout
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
        options=options,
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


def _execute_turn(args, tag, writer, request, policy):
    def record(transition):
        _ledger(args, transition.to_ledger_event(tag=tag, job=args.job))

    return execute_writer_with_policy(writer, request, policy, on_transition=record)


def _brief_issue_code(text: str) -> str | None:
    if not text.endswith("]"):
        return None
    open_idx = text.rfind("[")
    if open_idx < 0:
        return None
    tag = text[open_idx + 1:-1]
    if tag and all(ch.isupper() or ch.isdigit() or ch == "_" for ch in tag):
        return tag
    return None


def _normalize_issue(item, status):
    if isinstance(item, dict):
        return item
    if isinstance(item, str) and item.strip():
        text = item.strip()
        severity = "error" if status in {"revise", "fail"} else "warning"
        return {
            "code": _brief_issue_code(text),
            "severity": severity,
            "message": text,
        }
    return None


def _validation_summary(row):
    """Count findings beyond the bounded sample, including compacted advisories."""
    status = row.get("status")
    issues = [
        normalized
        for item in (row.get("issues") or [])
        if (normalized := _normalize_issue(item, status)) is not None
    ]
    counts = Counter(item.get("severity") or "unknown" for item in issues)
    if omitted := row.get("omitted_advisories"):
        counts["advisory"] += omitted
    if not counts:
        return {}
    # Prioritize actionable errors when earlier advisories fill both slots.
    issues.sort(key=lambda item: item.get("severity") != "error")
    return {
        "issue_count": sum(counts.values()),
        "validation_counts": dict(counts),
        "validation_sample": [
            {"code": item.get("code"), "severity": item.get("severity"),
             "message": str(item.get("message") or "")[:160]}
            for item in issues[:2]
        ],
    }


def _run_phase(args, tag, stage, argv, timeout, *, context_id=None, **details):
    """One receipt and timer per invocation, including retries."""
    start = time.monotonic()
    rc, row, output = _clawock(args, argv, timeout)
    entry = dict(event=stage, tag=tag, job=args.job, status=row.get("status"),
                 exit=rc, context_id=context_id or row.get("context_id"),
                 elapsed_s=round(time.monotonic() - start, 2), **details)
    if "delivery" in row:
        entry["delivery"] = row["delivery"]
    if (stage == "submit" and argv and argv[0] in {"report", "intraday", "brief"}
            and row.get("status") in {"revise", "warn", "fail"}):
        entry.update(_validation_summary(row))
    if row.get("timings_s"):
        entry["timings_s"] = row["timings_s"]
    _ledger(args, entry)
    return rc, row, output


def _deliver_deterministic_fallback(
    args,
    *,
    tag: str,
    market: str,
    phase: str,
    context_id: str,
    final_prose: Path,
    research_path: Path | None,
    reason: str,
    workspace_flags: tuple[str, ...] = (),
) -> tuple[int, dict]:
    """Explicit fallback preserves the rejected draft and existing channel claims."""
    submit_argv = [
        "report",
        "submit",
        "--data-only",
        "--market",
        market,
        "--phase",
        phase,
        "--context-id",
        str(context_id),
        "--authoring-mode",
        getattr(args, "authoring_mode", "strict"),
    ]
    if research_path is not None:
        submit_argv += ["--research-file", str(research_path)]
    submit_argv.extend([*workspace_flags, "--json"])
    _ledger(args, dict(event="author", tag=tag, job=args.job,
                       status=RecoveryAction.FALLBACK_DETERMINISTIC_CARD.value))
    started = time.monotonic()
    rc, submitted, _out = _clawock(args, submit_argv, 600)
    if rc == 0 and submitted.get("status") == "revise":
        # First submit claimed the one-shot revision lock; second executes
        # postflight's canonical fail-closed deterministic data-only delivery.
        rc, submitted, _out = _clawock(args, submit_argv, 600)
    _ledger(
        args,
        {
            "event": "deterministic_fallback",
            "tag": tag,
            "job": args.job,
            "status": submitted.get("status"),
            "exit": rc,
            "context_id": context_id,
            "delivery": submitted.get("delivery"),
            "reason": reason[:300],
            "elapsed_s": round(time.monotonic() - started, 2),
            "timings_s": submitted.get("timings_s", {}),
            **_validation_summary(submitted),
        },
    )
    return rc, submitted


def _write_ledger_row(
    args,
    *,
    tag: str,
    draft,
    request: WriteRequest,
    brief_chars: int,
    budget: int,
    records: dict,
    used: list[str],
    sensitive_retried: bool = False,
    policy_name: str = "",
    transitions_count: int = 0,
    after_revise: bool = False,
) -> dict:
    row = {
        "event": "write",
        "tag": tag,
        "job": args.job,
        "writer": args.writer,
        "session": draft.session,
        "usage": draft.usage,
        "model": draft.model,
        "elapsed_s": draft.elapsed_s,
        "brief_chars": brief_chars,
        "prompt_chars": draft.prompt_chars,
        "budget": budget,
        "single_shot": request.single_shot,
        "research_records": len(records),
        "research_refs": len([item for item in used if item.startswith("research.")]),
        "refs": used,
        "refs_count": len(used),
    }
    if draft.normalized_usage is not None:
        row["normalized_usage"] = draft.normalized_usage.to_dict()
    if policy_name:
        row["fallback_policy"] = policy_name
    row["policy_transitions"] = transitions_count
    if sensitive_retried:
        row["sensitive_retry"] = True
    if after_revise:
        row["after_revise"] = True
    return row


def _start_overlapped_prepublish(
    ws: Path, packet: Path, context_id: str
) -> tuple[ThreadPoolExecutor, Future] | None:
    """Overlap data-plane dashboard publication with research+write after prepare.

    `report_preflight` has already updated `portfolio.json`, and neither
    `research` nor `write` changes any input read by `dashboard-build` or
    `publish_data_branch`. Writing a generation- and book-SHA-bound receipt
    lets `report_postflight` verify and skip the redundant synchronous build
    while staying strictly fail-closed under #4022.
    """
    if not data_plane_only():
        return None
    before_sha = report_postflight._portfolio_sha256(ws)
    if not before_sha:
        return None

    def _run_prepublish() -> dict:
        started = time.monotonic()
        try:
            ok, detail = _harness_common.rebuild_dashboard(ws)
        except Exception as exc:  # noqa: BLE001 — fail-closed; postflight retries synchronously
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        after_sha = report_postflight._portfolio_sha256(ws)
        unchanged = bool(after_sha and after_sha == before_sha)
        elapsed_s = round(time.monotonic() - started, 2)
        receipt = {
            "context_id": context_id,
            "portfolio_sha256": before_sha,
            "ok": bool(ok and unchanged),
            "book_unchanged": unchanged,
            "elapsed_s": elapsed_s,
            "detail": str(detail or "")[:400],
        }
        try:
            (packet / "prepublish.json").write_text(
                json.dumps(receipt, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass
        return receipt

    pool = ThreadPoolExecutor(max_workers=1)
    return pool, pool.submit(_run_prepublish)


def _join_overlapped_prepublish(
    args, handle: tuple[ThreadPoolExecutor, Future] | None, *, tag: str, context_id: str
) -> None:
    if handle is None:
        return
    pool, future = handle
    try:
        receipt = future.result(timeout=240)
    except Exception as exc:  # noqa: BLE001
        receipt = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
    finally:
        pool.shutdown(wait=False)
    _ledger(
        args,
        {
            "event": "prepublish",
            "tag": tag,
            "job": args.job,
            "context_id": context_id,
            "ok": bool(receipt.get("ok")),
            "elapsed_s": receipt.get("elapsed_s"),
        },
    )


def _pipeline(args, job: dict, tag: str) -> int:
    load_writers()
    load_researchers()
    market, phase = job.get("market"), job.get("phase")
    if (market, phase) not in REPORT_SLOTS:
        print(f"report-run: unsupported report slot {market}/{phase}", file=sys.stderr)
        return 2
    # The launcher runs from a code checkout. In split mode the environment
    # (or checkout configuration) selects the book, with --workspace as the
    # standalone default. Pin the same root for both children and the worker.
    report_ws = workspace_root(_workspace(args)) if data_plane_only() else None
    workspace_flags = ("--workspace", str(report_ws)) if report_ws else ()
    leads = close_links.start(args, market, phase, report_ws or _workspace(args))
    rc, receipt, out = _run_phase(
        args, tag, "prepare",
        ["report", "prepare", "--market", market, "--phase", phase, *workspace_flags, "--json"], 900
    )
    if rc == 0 and receipt.get("status") == "market_closed":
        print("market_closed", file=sys.stderr)
        return 0
    if rc != 0 or receipt.get("status") not in {"ok", "warning"}:
        print(f"prepare failed rc={rc}: {out[-500:]}", file=sys.stderr)
        return rc or 2
    context = receipt.get("context") or {}
    context_id = receipt.get("context_id")
    if (
        not isinstance(context_id, str)
        or not context_id.strip()
        or context.get("complete") is not True
    ):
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
    prepublish_handle = (
        None
        if args.dry_run or report_ws is None
        else _start_overlapped_prepublish(report_ws, packet, str(context_id))
    )
    catalog = build_catalog(ctx)
    write_catalog(packet / "evidence.json", catalog)
    narrative = getattr(args, "authoring_mode", "strict") == "narrative"
    budget = _authoring_budget(context, args.budget)
    background_brief = build_brief(
        ctx, catalog, market=market, phase=phase, budget=budget, narrative=narrative
    )

    records: dict = {}
    run_research, research_reason = _should_run_research(args, ctx)
    links, exa_stats = close_links.collect(leads, ctx)
    if exa_stats:
        exa_stats["eligible"] = len(links)
    research = getattr(args, "research", "none")
    if not run_research and research != "none":
        _ledger(
            args,
            {
                "event": "research",
                "tag": tag,
                "job": args.job,
                "researcher": research,
                "status": "skipped",
                "reason": research_reason,
                **({"exa": exa_stats} if exa_stats else {}),
                "records": 0,
            },
        )
    if run_research:
        try:
            researcher = get_researcher(research)
        except ResearcherError as exc:
            _ledger(
                args,
                {
                    "event": "research",
                    "tag": tag,
                    "job": args.job,
                    "researcher": research,
                    "status": "unavailable",
                    "error": str(exc),
                },
            )
        else:
            focus = tuple(
                row["ticker"]
                for row in (ctx.get("anomalies") or [])
                if isinstance(row, dict) and row.get("ticker")
            )
            research_model = getattr(args, "research_model", None) or args.model
            research_effort = getattr(args, "research_effort", None)
            if research_effort is None:
                research_effort = "low" if str(research_model).startswith("minimax/") else ""
            explicit_flags = set(getattr(args, "_explicit_flags", ()) or ())
            cfg_steps = int(getattr(args, "research_steps", 8) or 8)
            cfg_max_records = int(getattr(args, "research_max_records", 8) or 8)
            eff_steps, eff_max_records = _scaled_research_budget(
                len(focus),
                configured_steps=cfg_steps,
                configured_max_records=cfg_max_records,
                explicit_steps="research_steps" in explicit_flags,
                explicit_records="research_max_records" in explicit_flags,
            )
            if eff_steps <= 0 or eff_max_records <= 0:
                eff_steps, eff_max_records = cfg_steps, cfg_max_records
            result = researcher.run(
                ResearchRequest(
                    workspace=_workspace(args),
                    context_file=context_file,
                    market=market,
                    phase=phase,
                    brief=_research_digest(ctx) + close_links.prompt(links),
                    focus=focus,
                    timeout=getattr(args, "research_timeout", 420),
                    max_steps=eff_steps,
                    effort=research_effort,
                    max_records=eff_max_records,
                    model=research_model,
                    options={"mcode": args.mcode},
                )
            )
            rejected_research: list[dict] = []
            if result.ok:
                records, rejected_research = research_records.filter_for_context(
                    result.records, ctx
                )
            if exa_stats:
                accepted = {r.get("url") for r in records.values()}
                exa_stats["matched"] = sum(url in accepted for _, url in links)
            res_norm_usage = NormalizedUsage.from_raw(
                result.usage, model=str(research_model or "")
            )
            _ledger(
                args,
                {
                    "event": "research",
                    "tag": tag,
                    "job": args.job,
                    "researcher": research,
                    "status": (
                        "ok"
                        if records
                        else (
                            "filtered_empty"
                            if result.ok
                            else ("empty" if not result.error else "error")
                        )
                    ),
                    "records": len(records),
                    **({"exa": exa_stats} if exa_stats else {}),
                    "steps_budget": eff_steps,
                    "max_records_budget": eff_max_records,
                    "rejected_records": len(rejected_research),
                    "rejected_reasons": [
                        f"{item['key']}: {'; '.join(item['reasons'])}"
                        for item in rejected_research[:8]
                    ],
                    "elapsed_s": result.elapsed_s,
                    "usage": result.usage,
                    "normalized_usage": res_norm_usage.to_dict(),
                    "session": result.session,
                    "error": result.error[:300] if result.error else "",
                },
            )
            if records:
                ctx = research_records.merge(ctx, records)
                catalog = build_catalog(ctx)
                write_catalog(packet / "evidence.json", catalog)

    brief_path = None
    brief_chars = 0
    if not getattr(args, "no_brief", False):
        brief_text = (
            build_brief(
                ctx, catalog, market=market, phase=phase, budget=budget, narrative=narrative
            )
            if records
            else background_brief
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
    policy = get_policy(getattr(args, "fallback_policy", None))

    outcome = _execute_turn(args, tag, writer, request, policy)
    request = outcome.request
    if not outcome.ok or outcome.draft is None:
        err = outcome.last_error or WriterError("writer produced no draft")
        print(f"writer {args.writer} failed: {err}", file=sys.stderr)
        _ledger(
            args,
            {
                "event": "writer_error",
                "tag": tag,
                "job": args.job,
                "writer": args.writer,
                "error_class": err.error_class.value,
                "policy": policy.name,
                "terminal_action": (
                    outcome.terminal_action.value if outcome.terminal_action else "abort"
                ),
                "transitions": len(outcome.transitions),
                "error": str(err),
            },
        )
        if (
            outcome.terminal_action == RecoveryAction.FALLBACK_DETERMINISTIC_CARD
            and not args.dry_run
        ):
            _join_overlapped_prepublish(
                args, prepublish_handle, tag=tag, context_id=str(context_id)
            )
            prepublish_handle = None
            _deliver_deterministic_fallback(
                args,
                tag=tag,
                market=market,
                phase=phase,
                context_id=str(context_id),
                final_prose=final_prose,
                research_path=research_path,
                reason=str(err),
                workspace_flags=workspace_flags,
            )
        return 2

    draft = outcome.draft
    sensitive_retried = outcome.sensitive_retried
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
                "normalized_usage": draft.normalized_usage.to_dict() if draft.normalized_usage else {},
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
            if not args.dry_run:
                _join_overlapped_prepublish(
                    args, prepublish_handle, tag=tag, context_id=str(context_id)
                )
                prepublish_handle = None
                _deliver_deterministic_fallback(
                    args,
                    tag=tag,
                    market=market,
                    phase=phase,
                    context_id=str(context_id),
                    final_prose=final_prose,
                    research_path=research_path,
                    reason=f"bind_error: {again}",
                    workspace_flags=workspace_flags,
                )
            return 2
        draft = revised

    _ledger(
        args,
        _write_ledger_row(
            args,
            tag=tag,
            draft=draft,
            request=request,
            brief_chars=brief_chars,
            budget=budget,
            records=records,
            used=used,
            sensitive_retried=sensitive_retried,
            policy_name=policy.name,
            transitions_count=len(outcome.transitions),
        ),
    )
    _ledger(args, dict(event="author", tag=tag, job=args.job, status="authored"))
    if args.dry_run:
        print(f"dry-run: wrote {request.prose_out} and {final_prose}", file=sys.stderr)
        return 0
    _join_overlapped_prepublish(
        args, prepublish_handle, tag=tag, context_id=str(context_id)
    )
    prepublish_handle = None
    submit_argv = [
        "report",
        "submit",
        "--market",
        market,
        "--phase",
        phase,
        "--context-id",
        str(context_id),
        "--authoring-mode",
        getattr(args, "authoring_mode", "strict"),
    ]
    if research_path is not None:
        submit_argv += ["--research-file", str(research_path)]
    submit_argv.extend([*workspace_flags, "--json"])
    def submit(**details):
        return _run_phase(args, tag, "submit", submit_argv, 600,
                          context_id=context_id, **details)

    rc, submitted, out = submit()
    if rc == 0 and submitted.get("status") == "revise" and repaired:
        _ledger(args, dict(event="revision_exhausted", tag=tag, job=args.job))
        rc, submitted, out = submit(after_exhausted=True)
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
            rc, submitted, out = submit(after_revise_error=True)
        if revise_ok:
            _ledger(
                args,
                _write_ledger_row(
                    args,
                    tag=tag,
                    draft=revised,
                    request=request,
                    brief_chars=brief_chars,
                    budget=budget,
                    records=records,
                    used=used,
                    policy_name=policy.name,
                    after_revise=True,
                ),
            )
            rc, submitted, out = submit(after_revise=True)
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
        "--call-timeout",
        type=int,
        default=None,
        help="per-turn writer timeout cap (seconds); overrides adapter default",
    )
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
            "(no research, strict prose gates), strict-research (anomaly-only "
            "research + strict prose gates). Explicit flags override it."
        ),
    )
    ap.add_argument(
        "--fallback-policy",
        default=None,
        help="declarative fallback policy (default: minimax_strict_v1)",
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
    ap.add_argument(
        "--research-policy",
        choices=("always", "anomaly_only", "none"),
        default=None,
        help="when to run bounded research (always, anomaly_only, or none)",
    )
    ap.add_argument("--research-steps", type=int, default=None)
    ap.add_argument("--research-effort", default=None)
    ap.add_argument("--research-model", default=None)
    ap.add_argument("--research-max-records", type=int, default=None)
    ap.add_argument("--research-timeout", type=int, default=420)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--tag")
    return ap


def _apply_slot_profile(args, job: dict, explicit: set[str] | None = None) -> None:
    """Resolve final execution knobs with strict single-truth precedence.

    Precedence (highest to lowest):
      1. Explicit per-knob CLI flags (`--writer`, `--model`, `--authoring-mode`, ...)
      2. Explicit `--mode <preset>` CLI override (only when `--mode` was passed)
      3. Declarative slot profile from `config/cron-schedules.json` (`report_execution`)
      4. Fallback `MODES[args.mode]` defaults for any remaining unset knobs
    """
    explicit = set(explicit or ())
    args._explicit_flags = explicit
    slot_profile = job.get("_execution_profile") if isinstance(job, dict) else None
    mode_preset = MODES.get(getattr(args, "mode", "fast"), MODES["fast"])
    mode_explicit = "mode" in explicit

    if isinstance(slot_profile, dict):
        for key in (
            "writer",
            "model",
            "effort",
            "single_shot",
            "authoring_mode",
            "research",
            "research_policy",
            "research_steps",
            "research_effort",
            "research_max_records",
            "fallback_policy",
            "call_timeout",
        ):
            if key in slot_profile and key not in explicit:
                if mode_explicit and key in mode_preset:
                    continue
                setattr(args, key, slot_profile[key])

    apply_mode(args)
    if args.effort is None and str(args.model).startswith("minimax/"):
        args.effort = "low"


def _packet_pipeline(args, job, tag):
    """Use the existing prepare/submit CLI and policy for structured author packets."""
    from clawock.reporting import intraday, morning

    adapters = {"intraday": intraday, "brief": morning}
    workflow = job["_execution_profile"]["pipeline"]
    adapter = adapters[workflow]
    code = _workspace(args)
    root = workspace_root(code) if data_plane_only() else code
    common, prepare_flags = adapter.flags(job)
    common += ["--workspace", str(root), "--json"]

    def record(event, **fields):
        if workflow == "intraday":
            for private in ("repair_tickers", "snapshot_choices", "issue_sample"):
                fields.pop(private, None)
        _ledger(args, dict(event=event, tag=tag, job=args.job, **fields))

    def phase(stage, extra, timeout):
        rc, row, _ = _run_phase(args, tag, stage, [workflow, stage, *common, *extra], timeout)
        return rc, row

    if args.dry_run or not args.single_shot:
        raise ValueError("scheduled packet jobs require single-shot production mode; use pipeline replay offline")
    rc, receipt = phase("prepare", prepare_flags, 900)
    if rc or receipt.get("status") == "market_closed":
        return rc
    if receipt.get("stage") == "submit":
        return _submission_result(receipt)
    generation = receipt.get("context_id")
    if not generation or receipt.get("status") != "ok" or receipt["context"].get("complete") is not True:
        return 2
    directory, source = adapter.packet(root, receipt)
    ctx = json.loads(source.read_text(encoding="utf-8"))
    prompt = adapter.prompt(code, receipt, ctx)
    brief = directory / "writer-brief.md"
    brief.write_text(prompt, encoding="utf-8")
    request = _writer_request(args, directory, source, job.get("market", ""), workflow, brief, 6000)
    request.options["packet_prompt"] = True
    policy = get_policy(args.fallback_policy)
    writer = get_writer(args.writer)
    if not writer.capabilities.single_shot:
        raise ValueError("packet writer requires single-shot capability")
    record("research", status="preflight", brief_chars=len(prompt))
    # Intraday postflight publishes after installing this generation's insights.
    # An earlier dashboard cannot include those and its receipt is never consumed.
    handle = (
        _start_overlapped_prepublish(root, directory, generation)
        if workflow == "brief" else None
    )
    start = time.monotonic()
    try:
        outcome = _execute_turn(args, tag, writer, request, policy)
        draft = outcome.draft
        record("write", writer=args.writer, model=draft.model if draft else args.model,
               prompt_chars=draft.prompt_chars if draft else None,
               normalized_usage=draft.normalized_usage.to_dict() if draft and draft.normalized_usage else {},
               elapsed_s=round(time.monotonic() - start, 2), fallback_policy=policy.name,
               policy_transitions=len(outcome.transitions), single_shot=True,
               terminal_action=outcome.terminal_action.value if outcome.terminal_action else None)
        if not draft and outcome.terminal_action != RecoveryAction.FALLBACK_DETERMINISTIC_CARD:
            return 2
        text = draft.prose_path.read_text(encoding="utf-8").strip() if draft else ""
        detail = {}
        status = adapter.save(root, receipt, ctx, text, detail=detail)
        retry_json = workflow == "brief" and detail.get("fallback_reason") in {
            "duplicate_key", "invalid_json", "invalid_draft",
        }
        retry_view = workflow == "intraday" and status == "fallback_deterministic_card" and detail.get("issue_count")
        retried = False

        def retry_writer(issues, diagnostics):
            nonlocal retried, text, status, detail
            if (retried or not draft or not writer.capabilities.single_shot_revise
                    or outcome.transitions or policy.max_writer_attempts <= 1):
                return False
            budget = request.timeout
            if retry_view and policy.total_timeout_s:
                budget = min(budget, policy.total_timeout_s)
            remaining = budget - int(time.monotonic() - start) - 10
            if remaining < policy.min_retry_timeout_s:
                record(f"{workflow}_retry_skipped", reason="timeout_budget")
                return False
            retried = True
            record(f"{workflow}_retry", **diagnostics)
            retry_start = time.monotonic()
            try:
                revised = writer.revise(
                    replace(outcome.request, timeout=min(remaining, 180),
                            prose_out=directory / "prose.retry.md"),
                    draft, issues,
                )
            except WriterError as exc:
                record(f"{workflow}_retry_failed", reason=exc.error_class.value,
                       elapsed_s=round(time.monotonic() - retry_start, 2))
                return False
            response = revised.prose_path.read_text(encoding="utf-8").strip()
            if (retry_view and outcome.request.options.get("packet_prompt")
                    and intraday.targeted_repair_prompt(outcome.request.brief.read_text(), text, issues)):
                text = intraday.apply_repair(text, response, issues[0]["repair_lines"])
            else:
                text = response
            detail = {}
            status = adapter.save(root, receipt, ctx, text, detail=detail)
            record(f"{workflow}_retry_result", status=status, model=revised.model,
                   prompt_chars=revised.prompt_chars,
                   elapsed_s=round(time.monotonic() - retry_start, 2),
                   normalized_usage=revised.normalized_usage.to_dict() if revised.normalized_usage else {})
            return True

        if retry_json or retry_view:
            retry_writer([detail], detail)
        # Adapter details may carry draft_chars (the brief save does); merge so
        # the explicit ledger fields and the adapter's never collide as kwargs.
        record("author", **{**detail, "status": status,
                            "writer_draft": bool(draft), "draft_chars": len(text)})
    finally:
        _join_overlapped_prepublish(args, handle, tag=tag, context_id=generation)
    submit = ["--context-id", generation]
    initial_flags = adapter.submission_flags(status)
    rc, result = phase("submit", submit + initial_flags, 900)
    fallback_flags = adapter.submission_flags(RecoveryAction.FALLBACK_DETERMINISTIC_CARD.value)
    # Only the pipeline's same-generation pre-publication revision grant.
    delivery = result.get("delivery") or {}
    if (workflow == "brief" and not initial_flags and not rc
            and result.get("status") == "revise" and result.get("context_id") == generation
            and delivery.get("publication_ready") is False and delivery.get("commit_ok") is False
            and not any(delivery.get(k) for k in ("wechat_sent", "telegram_sent", "send_claim"))
            and result.get("issues")
            and retry_writer(result["issues"], {"reason": "validation", "context_id": generation})):
        record("author", **{**detail, "status": status, "after_revise": True, "writer_draft": True})
        initial_flags = adapter.submission_flags(status)
        rc, result = phase("submit", submit + initial_flags, 900)
    if workflow == "brief" and initial_flags:
        return rc or _submission_result(result)
    # A revise receipt precedes transport. A failed intraday submit may
    # already own a channel claim, so never retry an ambiguous delivery.
    retryable = {"revise"} if workflow == "intraday" else {"revise", "fail"}
    if workflow == "intraday" and initial_flags:
        return rc or _submission_result(result)
    if fallback_flags and result.get("status") in retryable and not any(
        result.get("delivery", {}).get(key) for key in ("wechat_sent", "telegram_sent")
    ):
        record("author", status=RecoveryAction.FALLBACK_DETERMINISTIC_CARD.value, after_submit=True)
        rc, result = phase("submit", submit + fallback_flags, 900)
    return rc or _submission_result(result)


def _submission_result(row):
    return 0 if row.get("status") in {"pass", "warn", "already_delivered", "no_change", "ok"} else 2


RUNNERS = {"report": _pipeline, "intraday": _packet_pipeline, "brief": _packet_pipeline}


def _run(args, *, explicit: set[str] | None = None) -> int:
    if args.ledger is None:
        args.ledger = _workspace(args) / "logs" / "cron-runs" / "runs.jsonl"
    if not getattr(args, "mcode", None):
        args.mcode = os.environ.get("CLAWOCK_MCODE") or shutil.which("mcode") or ""
    load_writers()
    load_researchers()
    tag = args.tag or f"{_safe(args.job)}-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}"
    args._run_tag = tag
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
                args,
                {
                    "event": "skip",
                    "tag": tag,
                    "job": args.job,
                    "reason": "locked",
                    "exit": EXIT_LOCKED,
                },
            )
            print(f"skip: {args.job} is already running", file=sys.stderr)
            return EXIT_LOCKED
        failure = {}
        try:
            job = _job(args)
            _apply_slot_profile(args, job, explicit=explicit)
            profile = job.get("_execution_profile", {})
            pipeline = profile.get("pipeline", "report")
            rc = RUNNERS[pipeline](args, job, tag)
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


def _explicit_flags(argv: list[str] | None) -> set[str]:
    raw = sys.argv[1:] if argv is None else list(argv)
    flag_map = {
        "--writer": "writer",
        "--model": "model",
        "--effort": "effort",
        "--mode": "mode",
        "--authoring-mode": "authoring_mode",
        "--no-single-shot": "single_shot",
        "--research": "research",
        "--research-policy": "research_policy",
        "--research-steps": "research_steps",
        "--research-effort": "research_effort",
        "--research-max-records": "research_max_records",
        "--fallback-policy": "fallback_policy",
        "--call-timeout": "call_timeout",
    }
    out: set[str] = set()
    for tok in raw:
        key = tok.split("=", 1)[0]
        if key in flag_map:
            out.add(flag_map[key])
    return out


def main(argv: list[str] | None = None) -> int:
    return _run(build_parser().parse_args(argv), explicit=_explicit_flags(argv))


if __name__ == "__main__":
    raise SystemExit(main())
