"""Run one host-triggered cron job without an OpenClaw agent turn.

The host crontab owns *when* (see `cron_trigger`). This module owns *how* one
report job is produced: a deterministic `report-pipeline prepare`, one mcode
write turn, a deterministic `report-pipeline submit`, and at most one targeted
mcode revision when postflight returns `revise`. The runner — not the model —
runs preflight/postflight, so a model that forgets a step cannot skip the
validation or the delivery path.

The contract must say `"trigger": {"by": "host", ...}`; a job OpenClaw still
schedules is refused rather than run twice. Every run appends to a JSONL
ledger: the run once had a terminal status, but the report is only delivered
after `submit` returns a receipt.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from clawock.scheduling import host_trigger, load_contract
from clawock.workspace import workspace_root

EXIT_LOCKED = 75
EXIT_REFUSED = 2
DEFAULT_MODEL = "minimax/MiniMax-M3.1-Flash"
DEFAULT_TIMEOUT = 1740
REPORT_SLOTS = {
    ("hk", "open"),
    ("hk", "mid"),
    ("hk", "pm"),
    ("hk", "close"),
    ("us", "open"),
    ("us", "close"),
}
SUBMIT_OK = {"ok", "warn", "pass"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe(value: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in value)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _json_tail(text: str) -> dict:
    """The last JSON object on stdout, ignoring any progress lines before it."""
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


def _lock(path: Path):
    """Yield (acquired, path); a held lock is a skip, never a second run."""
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
    """This interpreter's package, not whatever `clawock` PATH happens to hold."""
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
    if not jobs:
        raise SystemExit(f"cron job not found: {args.job}")
    job = jobs[0]
    if not host_trigger(job):
        raise SystemExit(f"{args.job}: contract does not say trigger.by=host")
    return job


def write_prompt(
    workspace: Path,
    context_file: Path,
    prose_out: Path,
    market: str,
    phase: str,
    *,
    budget: int = 3800,
) -> str:
    """The one write-only prompt: inputs, rules and a prose path; no job steps."""
    context_file = context_file.resolve()
    prose_out = prose_out.resolve()
    packet = context_file.parent
    parts = sorted(str(p.resolve()) for p in packet.glob("core-*.json"))
    style = workspace / "skills" / "_shared"
    analysis = style / f"report-analysis-{market}.md"
    return f"""你是 Rick，kcn 的 {market} {phase} 报告写作助手。preflight 已经由外部 runner 完成。

读这些输入：
- context: {context_file}
- 数据包: {", ".join(parts) if parts else "(无)"}
- 写作规则: {style / "report-prose-rules.md"}
- 本市场分析规则: {analysis}

要求：严格按上面的规则文件写一份完整正文（▎情绪面 / ▎技术面 / ▎操作建议，必要时 ▎风险提示），写到
{prose_out}
长度：正文 ≤ {budget} 字（引用展开后；5000 字是硬上限）。宁短勿长，不重复表格/卡片。
中间步骤你自己安排。只写这一个文件；不要调用 clawock/submit，不要发消息，不要 git 操作。完成后只回复 OK。
"""


def revision_prompt(prose_out: Path, context_file: Path, issues: list) -> str:
    return f"""这是 postflight 退回后的定向修订，不是重写。

草稿：{prose_out.resolve()}
context：{context_file.resolve()}

postflight issues（只处理 severity=error；advisory 可顺手改，不要重写全文）：
{json.dumps(issues, ensure_ascii=False, indent=1)[:8000]}

请读草稿和 context，只修被点名的 error（补引用/改字段/改措辞），把完整修订稿写回同一路径。
不要调用 clawock，不要发消息，不要写别的文件。完成后只回复 OK。
"""


def _mcode_cmd(args, session: str | None = None) -> list[str]:
    cmd = [
        args.mcode,
        "exec",
        "--cwd",
        str(_workspace(args)),
        "--permission",
        args.permission,
        "--output-format",
        "json",
        "--timeout",
        f"{args.timeout}s",
        "--max-steps",
        str(args.max_steps),
        "--prompt-mode",
        args.prompt_mode,
    ]
    if args.model:
        cmd += ["--model", args.model]
    if args.effort:
        cmd += ["--effort", args.effort]
    if session:
        cmd += ["--session", session]
    cmd += ["--input", "-"]
    return cmd


def _run_mcode(
    args, prompt: str, tag: str, session: str | None = None
) -> tuple[int, dict]:
    out_dir = Path(args.ledger).parent / "runs" / tag
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
    cmd = _mcode_cmd(args, session)
    start = time.monotonic()
    timed_out = False
    try:
        done = subprocess.run(
            cmd,
            input=prompt,
            text=True,
            capture_output=True,
            env={**os.environ},
            timeout=args.timeout + 180,
        )
        rc, stdout, stderr = done.returncode, done.stdout, done.stderr
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        rc = 124
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
    elapsed = time.monotonic() - start
    (out_dir / "result.json").write_text(stdout or "", encoding="utf-8")
    (out_dir / "stderr.log").write_text(stderr or "", encoding="utf-8")
    parsed = _json_tail(stdout or "")
    status = parsed.get("status") or (
        "timeout" if timed_out else ("ok" if rc == 0 else "error")
    )
    usage = parsed.get("usage") or {}
    _ledger(
        args,
        {
            "event": "end",
            "tag": tag,
            "job": args.job,
            "mode": args.mode,
            "status": status,
            "exit": rc,
            "timed_out": timed_out,
            "elapsed_s": round(elapsed, 2),
            "duration_ms": parsed.get("durationMs"),
            "usage": usage,
            "session_id": parsed.get("sessionId"),
            "model": parsed.get("model"),
            "result": str(out_dir / "result.json"),
            "stderr": str(out_dir / "stderr.log"),
            "prompt_sha": _sha(prompt),
            "prompt_chars": len(prompt),
        },
    )
    return rc, parsed


def _pipeline(args, job: dict, tag: str) -> int:
    market, phase = job.get("market"), job.get("phase")
    if (market, phase) not in REPORT_SLOTS:
        print(f"pipeline: unsupported report slot {market}/{phase}", file=sys.stderr)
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
    if receipt.get("status") == "market_closed":
        print("market_closed", file=sys.stderr)
        return 0
    if rc != 0 or receipt.get("status") not in {"ok", "warning"}:
        print(f"prepare failed rc={rc}: {out[-500:]}", file=sys.stderr)
        return rc or 2
    prose_raw = (receipt.get("context") or {}).get("prose_path")
    if not prose_raw:
        print("prepare receipt has no prose_path", file=sys.stderr)
        return 2
    prose_out = Path(prose_raw)
    context_file = prose_out.parent / "context.json"
    prompt = write_prompt(_workspace(args), context_file, prose_out, market, phase,
                          budget=args.budget)
    rc, written = _run_mcode(args, prompt, tag + "-write")
    if rc != 0:
        return rc
    session = written.get("sessionId") or ""
    if args.dry_run:
        print("dry-run: stopping before submit", file=sys.stderr)
        return 0
    context_id = receipt.get("context_id")
    rc, submitted, out = _clawock(
        args, ["report", "submit", "--context-id", str(context_id), "--json"], 600
    )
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
    if submitted.get("status") == "revise":
        issues = [
            i for i in submitted.get("issues", []) if i.get("severity") == "error"
        ]
        rc, _ = _run_mcode(
            args,
            revision_prompt(prose_out, context_file, issues),
            tag + "-revise",
            session=session or None,
        )
        if rc != 0:
            return rc
        rc, submitted, out = _clawock(
            args, ["report", "submit", "--context-id", str(context_id), "--json"], 600
        )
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
                "status": status,
                "context_id": context_id,
                "delivery": submitted.get("delivery"),
            },
            ensure_ascii=False,
        )
    )
    return 0 if status in SUBMIT_OK else 2


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="clawock cron-run", description=__doc__.splitlines()[0]
    )
    ap.add_argument("--mode", choices=("render", "pipeline"), default="pipeline")
    ap.add_argument("--job", required=True)
    ap.add_argument("--workspace", type=Path)
    ap.add_argument(
        "--ledger",
        type=Path,
        default=None,
        help="JSONL ledger (default <workspace>/logs/cron-runs/runs.jsonl)",
    )
    ap.add_argument(
        "--mcode",
        default=os.environ.get("CLAWOCK_MCODE") or shutil.which("mcode") or "mcode",
    )
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--effort", default=None)
    ap.add_argument("--prompt-mode", default="work")
    ap.add_argument("--permission", default="full", choices=("smart", "full", "off"))
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    ap.add_argument("--max-steps", type=int, default=80)
    ap.add_argument("--tag")
    ap.add_argument("--budget", type=int, default=3800,
                    help="rendered prose budget in characters (default 3800)")
    ap.add_argument("--context-file", type=Path)
    ap.add_argument("--prose-out", type=Path)
    ap.add_argument("--market", choices=("hk", "us"))
    ap.add_argument("--phase", choices=("open", "mid", "pm", "close"))
    ap.add_argument("--dry-run", action="store_true")
    return ap


def _run(args) -> int:
    if args.ledger is None:
        args.ledger = _workspace(args) / "logs" / "cron-runs" / "runs.jsonl"
    if not getattr(args, "mcode", None):
        args.mcode = os.environ.get("CLAWOCK_MCODE") or shutil.which("mcode") or "mcode"
    if args.effort is None and args.model.startswith("minimax/"):
        args.effort = "low"
    job = _job(args)
    if args.mode == "render":
        if not (args.context_file and args.prose_out and args.market and args.phase):
            raise SystemExit(
                "render needs --context-file, --prose-out, --market and --phase"
            )
        sys.stdout.write(
            write_prompt(
                _workspace(args),
                args.context_file,
                args.prose_out,
                args.market,
                args.phase,
            )
        )
        return 0
    tag = args.tag or f"{_safe(args.job)}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    lock = Path(args.ledger).parent / "locks" / f"{_safe(args.job)}.lock"
    with _lock(lock) as (acquired, lock_path):
        _ledger(
            args,
            {
                "event": "start",
                "tag": tag,
                "job": args.job,
                "mode": args.mode,
                "slot": _now(),
                "lock": str(lock_path),
            },
        )
        if not acquired:
            _ledger(
                args, {"event": "skip", "tag": tag, "job": args.job, "reason": "locked"}
            )
            print(f"skip: {args.job} is already running", file=sys.stderr)
            return EXIT_LOCKED
        rc = _pipeline(args, job, tag)
        _ledger(
            args,
            {
                "event": "end",
                "tag": tag,
                "job": args.job,
                "mode": args.mode,
                "status": "succeeded" if rc == 0 else "failed",
                "exit": rc,
            },
        )
        return rc


def main(argv=None) -> int:
    """Packaged-utility entry: argparse list in, exit code out."""
    return _run(build_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
