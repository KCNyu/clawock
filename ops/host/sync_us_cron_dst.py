#!/usr/bin/env python3
"""Reconcile host watchdog/trigger commands and US schedules with the cron contract.

The daemon's America/New_York cron parsing has regressed before, so the runtime
jobs stay in HKT. This tool derives the correct HKT expressions from the tracked
seasonal contract and applies them daily at 06:20 HKT, safely before market jobs.
It owns the exact system-crontab schedules for every watchdog and every
host-triggered job (`trigger.by=host`, including seasonal US report runners)
from the same `clawock.scheduling.effective_schedule` truth.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

_CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_CHECKOUT))
sys.path.insert(0, str(_CHECKOUT / "src"))
from clawock.workspace import workspace_root  # noqa: E402

# Code lives in the checkout; only DATA lives in the workspace. `workspace_root`
# is overridable, so resolving our own modules through WS would read them out of
# someone else's data directory — or silently pick up whatever happens to be
# there. Same expression WS is seeded from, kept separate on purpose (#269).
WS = workspace_root(_CHECKOUT)
from clawock.scheduling import parse_at
from clawock.scheduling import (  # noqa: E402
    effective_schedule,
    host_trigger,
    load_contract,
    next_us_dst_transition,
    parse_crontab_lines,
    us_season,
)
# The cron command line belongs to the adapter (#330 step 2): this script owns
# WHEN the US schedule shifts, not how an edit reaches OpenClaw.
#
# The CHECKOUT root, not WS: `workspace_root` is overridable, so WS can be a
# data directory with no `clawock` package in it.
from clawock.providers.openclaw import (  # noqa: E402
    read_jobs_strict,
)
from ops.host.sync_cron_payloads import apply_changes, schedule_fields  # noqa: E402


def load_live_jobs() -> list[dict]:
    """Read the live scheduler strictly before planning any writes."""
    return read_jobs_strict()


def _find_managed_row(rows: list[dict], spec: dict) -> tuple[dict | None, str]:
    """Find exactly one canonical row."""
    canonical = [row for row in rows if row["command"] == spec.get("command")]
    if len(canonical) == 1:
        return canonical[0], "canonical"
    return None, "missing"


def _crontab_change(name: str, spec: dict, rows: list[dict], at: datetime,
                    *, kind: str) -> tuple[dict | None, str | None]:
    row, matched_by = _find_managed_row(rows, spec)
    if not row:
        return None, f"missing or ambiguous {kind} for {name}"
    desired_expr = effective_schedule(spec, at).get("expr")
    desired_command = spec.get("command")
    if row["expr"] == desired_expr and row["command"] == desired_command:
        return None, None
    return {
        "name": name,
        "kind": kind,
        "line_index": row["index"],
        "matched_by": matched_by,
        "from": {"expr": row["expr"], "command": row["command"]},
        "to": {"expr": desired_expr, "command": desired_command},
    }, None



def publisher_change(contract, crontab_text, at):
    return _crontab_change("dashboard publisher", contract["dashboard_publish"],
                           parse_crontab_lines(crontab_text), at, kind="dashboard-publish")


def desired_changes(contract: dict, live_jobs: list[dict], crontab_text: str,
                    at: datetime) -> tuple[list[dict], list[dict], list[str]]:
    managed = {job["name"] for job in contract["jobs"] if job.get("seasonal_schedules")}
    live_by_name = {}
    errors = []
    for live in live_jobs:
        name = live.get("name")
        if name not in managed:
            continue
        if name in live_by_name:
            errors.append(f"duplicate live job {name}")
            continue
        live_by_name[name] = live
        if not isinstance(live.get("id"), str) or not live["id"].strip():
            errors.append(f"missing live job id {name}")
    errors.extend(f"missing live job {name}" for name in sorted(managed - live_by_name.keys()))
    if errors:
        return [], [], errors
    cron_rows = parse_crontab_lines(crontab_text)
    openclaw_changes = []
    watchdog_changes = []
    for job in contract["jobs"]:
        if job.get("seasonal_schedules"):
            live = live_by_name[job["name"]]
            desired = effective_schedule(job, at)
            current = live.get("schedule") or {}
            if current.get("kind") != desired.get("kind"):
                errors.append(f"{job['name']}: schedule kind mismatch")
                continue
            target = {"expr": desired.get("expr"), "tz": desired.get("tz"), "exact": True}
            if schedule_fields(current) != target:
                openclaw_changes.append({
                    "name": job["name"],
                    "id": live.get("id"),
                    "from": schedule_fields(current),
                    "to": target,
                })
        trigger = host_trigger(job)
        if trigger:
            trigger_spec = {"command": trigger.get("command")}
            if "seasonal_schedules" in job:
                trigger_spec["seasonal_schedules"] = job["seasonal_schedules"]
            if "schedule" in job:
                trigger_spec["schedule"] = job["schedule"]
            change, error = _crontab_change(
                job["name"], trigger_spec, cron_rows, at, kind="host-trigger")
            if error:
                errors.append(error)
            elif change:
                watchdog_changes.append(change)
        watchdogs = [("watchdog", job.get("watchdog"))]
        watchdogs.extend(
            (f"extra-watchdog-{index}", watchdog)
            for index, watchdog in enumerate(job.get("extra_watchdogs") or [], start=1)
        )
        for kind, watchdog in watchdogs:
            if not watchdog:
                continue
            change, error = _crontab_change(
                job["name"], watchdog, cron_rows, at, kind=kind)
            if error:
                errors.append(error)
            elif change:
                watchdog_changes.append(change)

    sync = contract["dst_sync"]
    change, error = _crontab_change(
        "US cron DST sync", sync, cron_rows, at, kind="dst-sync")
    if error:
        errors.append(error)
    elif change:
        watchdog_changes.append(change)
    if "dashboard_publish" in contract:
        change, error = publisher_change(contract, crontab_text, at)
        if error:
            errors.append(error)
        elif change:
            watchdog_changes.append(change)
    return openclaw_changes, watchdog_changes, errors


def apply_openclaw(changes: list[dict]) -> list[str]:
    plan = [dict(id=row["id"], name=row["name"], before_schedule=row["from"], schedule_kind="cron",
                 patch={"schedule": row["to"]}) for row in changes]
    return apply_changes(plan, runner=subprocess.run, live_loader=load_live_jobs)


def apply_crontab(text: str, changes: list[dict]) -> list[str]:
    if not changes:
        return []
    lines = text.splitlines()
    for change in changes:
        index = change["line_index"]
        parts = lines[index].split(None, 5)
        if len(parts) < 6:
            return [f"cannot parse crontab line {index + 1}"]
        lines[index] = f"{change['to']['expr']} {change['to']['command']}"
    payload = "\n".join(lines) + "\n"
    result = subprocess.run(
        ["crontab", "-"], input=payload, capture_output=True, text=True, timeout=15,
    )
    return [] if result.returncode == 0 else [(result.stdout + result.stderr)[-300:]]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="apply derived schedules")
    parser.add_argument("--at", help="ISO timestamp override (tests/audits)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--dashboard-publish-only", action="store_true",
                        help="check or reconcile only the dashboard publisher row")
    args = parser.parse_args()

    at = parse_at(args.at)
    contract = load_contract()

    def read_crontab():
        return subprocess.check_output(["crontab", "-l"], text=True, timeout=15)

    def plan(text):
        if args.dashboard_publish_only:
            change, error = publisher_change(contract, text, at)
            return [], [change] if change else [], [error] if error else []
        return desired_changes(contract, load_live_jobs(), text, at)

    applied = False
    oc_changes, wd_changes, errors = [], [], []
    try:
        crontab = read_crontab()
        oc_changes, wd_changes, errors = plan(crontab)
        if args.apply and not errors and (oc_changes or wd_changes):
            errors.extend(apply_openclaw(oc_changes))
            if not errors and wd_changes:
                if read_crontab() != crontab:
                    errors.append("crontab changed before apply")
                else:
                    errors.extend(apply_crontab(crontab, wd_changes))
            if not errors:
                oc, wd, failures = plan(read_crontab())
                errors.extend(failures)
                if oc or wd:
                    errors.append("post-apply verification found remaining changes")
            applied = not errors
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        errors.append(f"scheduler reconciliation failed ({type(exc).__name__})")

    transition = next_us_dst_transition(at)
    result = {
        "status": "error" if errors else ("applied" if applied else "ok"),
        "season": us_season(at),
        "checked_at": at.isoformat(),
        "next_transition_date": transition.date().isoformat() if transition else None,
        "openclaw_changes": oc_changes,
        "watchdog_changes": wd_changes,
        "errors": errors,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"US cron DST: {result['status']} · {result['season']} · "
            f"openclaw={len(oc_changes)} watchdog={len(wd_changes)} · "
            f"next={result['next_transition_date']}"
        )
        for error in errors:
            print(f"  ERROR: {error}", file=sys.stderr)
    if errors:
        return 2
    if not args.apply and (oc_changes or wd_changes):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
