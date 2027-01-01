#!/usr/bin/env python3
"""Reconcile host crontab and OpenClaw schedules from `report_execution` in `config/cron-schedules.json`.

Read-only by default: prints a JSON diff plan and exits 1 when drift exists.
`--apply` backs up the current user crontab first, updates only the managed
Mode 6 report host-trigger lines, and runs `sync_cron_payloads.py --apply` so
OpenClaw enable/disable state follows the host change. Failures may be partial.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

_CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_CHECKOUT))
sys.path.insert(0, str(_CHECKOUT / "src"))

from clawock.scheduling import (  # noqa: E402
    HOST_TRIGGER_TZ,
    effective_schedule,
    EXECUTION_PIPELINES,
    host_trigger,
    load_contract,
    parse_at,
    parse_crontab_lines,
)
from clawock.workspace import workspace_root  # noqa: E402

WS = workspace_root(_CHECKOUT)


def host_trigger_command(contract: dict, job: dict) -> str:
    """Canonical host crontab command for a Mode 6 report job."""
    explicit = (host_trigger(job) or {}).get("command")
    if explicit:
        return str(explicit)
    spec = contract.get("report_execution") or {}
    wrapper = str(spec.get("host_wrapper") or "/root/tools/clawock-report-run/run.sh")
    log_path = str(spec.get("host_log") or (WS / "logs" / "cron-run.log"))
    slot_id = f"{job.get('market')}-{job.get('phase')}"
    slot_cfg = (spec.get("slots") or {}).get(slot_id) or {}
    ledger = str(
        slot_cfg.get("ledger")
        or f"/root/.local/share/clawock/runtime/logs/cron-runs/{slot_id}.jsonl"
    )
    return (
        f"{wrapper} --job {shlex.quote(job['name'])} "
        f"--ledger {shlex.quote(ledger)} >> {log_path} 2>&1"
    )


def plan_crontab_changes(
    contract: dict, crontab_text: str, *, at: datetime
) -> tuple[list[dict], str]:
    """Return planned host-trigger crontab diffs and the resulting crontab text."""
    lines = crontab_text.splitlines()
    parsed = parse_crontab_lines(crontab_text)
    slots = {key: slot for pipe in EXECUTION_PIPELINES
             for key, slot in contract.get(f"{pipe}_execution", {}).get("slots", {}).items()}
    jobs_by_name = {j["name"]: j for j in contract.get("jobs", [])}

    desired_by_job: dict[str, tuple[str, str]] = {}
    managed_commands: dict[str, str] = {}
    for slot_id, slot_cfg in slots.items():
        job = jobs_by_name.get(slot_cfg.get("job"))
        if not job:
            continue
        cmd = host_trigger_command(contract, job)
        managed_commands[cmd] = job["name"]
        if slot_cfg.get("runner") == "host":
            sched = effective_schedule(job, at)
            if sched.get("tz") not in HOST_TRIGGER_TZ:
                raise ValueError(
                    f"{job['name']}: host trigger requires HKT/Asia/Shanghai schedule, "
                    f"got {sched.get('tz')!r}"
                )
            desired_by_job[job["name"]] = (str(sched["expr"]), cmd)

    diffs: list[dict] = []
    remove_indices: set[int] = set()
    matched_jobs: set[str] = set()

    for row in parsed:
        cmd = row["command"]
        job_name = managed_commands.get(cmd)
        if not job_name:
            continue
        if job_name not in desired_by_job:
            remove_indices.add(row["index"])
            diffs.append({"action": "remove", "job": job_name, "expr": row["expr"], "command": cmd})
            continue
        exp_expr, exp_cmd = desired_by_job[job_name]
        if job_name in matched_jobs:
            remove_indices.add(row["index"])
            diffs.append({"action": "dedupe", "job": job_name, "expr": row["expr"], "command": cmd})
            continue
        matched_jobs.add(job_name)
        if row["expr"] != exp_expr:
            lines[row["index"]] = f"{exp_expr} {exp_cmd}"
            diffs.append({
                "action": "update",
                "job": job_name,
                "from_expr": row["expr"],
                "to_expr": exp_expr,
                "command": exp_cmd,
            })

    new_lines = [line for idx, line in enumerate(lines) if idx not in remove_indices]
    for job_name, (exp_expr, exp_cmd) in desired_by_job.items():
        if job_name not in matched_jobs:
            new_lines.append(f"{exp_expr} {exp_cmd}")
            diffs.append({"action": "add", "job": job_name, "expr": exp_expr, "command": exp_cmd})

    rendered = "\n".join(new_lines).rstrip("\n") + "\n"
    return diffs, rendered


def read_crontab() -> str:
    done = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=15)
    if done.returncode != 0:
        if "no crontab" in (done.stderr or "").lower():
            return ""
        raise RuntimeError(f"crontab -l failed: {done.stderr.strip()}")
    return done.stdout


def write_crontab(text: str, *, expected: str, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=backup_dir, prefix=f"crontab.bak.{stamp}.", delete=False
    ) as stream:
        backup = Path(stream.name)
        stream.write(expected)
    if read_crontab() != expected:
        raise RuntimeError("crontab changed before apply")
    done = subprocess.run(["crontab", "-"], input=text, text=True, capture_output=True, timeout=15)
    if done.returncode != 0:
        raise RuntimeError(f"crontab install failed; backup {backup}")
    if read_crontab() != text:
        raise RuntimeError(f"crontab readback failed; inspect before restoring {backup}")
    return backup


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--contract", type=Path, default=None)
    ap.add_argument("--at", default=None)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--skip-openclaw", action="store_true")
    args = ap.parse_args(argv)

    if args.apply and args.contract and not args.skip_openclaw:
        ap.error("custom contracts require --skip-openclaw when applying")
    at = parse_at(args.at)
    contract = load_contract(args.contract, workspace=WS)
    current = read_crontab()
    diffs, updated = plan_crontab_changes(contract, current, at=at)
    report = {
        "mode": "apply" if args.apply else "dry-run",
        "crontab_changes": diffs,
    }
    if args.apply and diffs:
        backup = write_crontab(updated, expected=current, backup_dir=WS / "logs")
        report["crontab_backup"] = str(backup)
        remaining, _ = plan_crontab_changes(contract, updated, at=at)
        if remaining:
            raise RuntimeError(f"host plan still has changes; inspect backup {backup}")
    if args.apply and not args.skip_openclaw:
        sync_script = Path(__file__).resolve().parent / "sync_cron_payloads.py"
        done = subprocess.run(
            [sys.executable, str(sync_script), "--apply", "--at", at.isoformat()],
            capture_output=True,
            text=True,
        )
        report["openclaw_sync_exit"] = done.returncode
        if done.returncode != 0:
            report["openclaw_sync_error"] = (done.stderr or done.stdout)[-500:]
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return done.returncode
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if (args.apply or not diffs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
