"""Fire an OpenClaw cron job from the host crontab: the host owns *when*.

Upgrading OpenClaw is blocked by its scheduler, not by its agent runtime: from
2026.9.1 cron-expression ticks are silently swallowed (openclaw#139215, still open
on 9.4), and 9.2 can stop firing altogether after a restart (#141633). Every job on
this desk is a cron expression. The multi-turn agent run itself — preflight, model
turns, postflight, delivery settings — is fine and is what the harness needs.

So a job whose contract says `"trigger": {"by": "host", ...}` is disabled in
OpenClaw and fired by a host crontab line running this module. The host reads the
live SQLite job state first to avoid starting a CLI just to list jobs, then uses
`openclaw cron run <id>` to queue the disabled job in force mode. The payload,
isolated session and delivery settings stay the job's own.

Two refusals keep it from double-firing: the contract must say the host owns this
job, and OpenClaw must have it disabled. Either one missing is exit 2 with the fix.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, time as clock_time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from clawock.providers import openclaw
from clawock.safe_io import file_lock, safe_write_json
from clawock.scheduling import effective_schedule, host_trigger, load_contract, parse_cron_slots
from clawock.workspace import workspace_root

EXIT_REFUSED = 2


def _log(entry, workspace=None) -> None:
    path = Path(workspace or workspace_root()) / "logs" / "cron-trigger.jsonl"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"ts": time.time(), **entry}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _due_slot(spec, now):
    schedule = effective_schedule(spec, now)
    zone = ZoneInfo(schedule["tz"])
    local = now.astimezone(zone)
    slots = parse_cron_slots(schedule["expr"], schedule["tz"], now)
    eligible = [slot for slot in slots if slot <= local.strftime("%H:%M")]
    if eligible:
        return datetime.combine(local.date(), clock_time.fromisoformat(max(eligible)), zone).isoformat()
    return None


def _claim_and_enqueue(path, slot, job_id, run):
    path.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(str(path)):
        try:
            previous = json.loads(path.read_text())
        except FileNotFoundError:
            previous = None
        else:
            if (not isinstance(previous, dict) or not isinstance(previous.get("slot"), str)
                    or type(previous.get("since_ms")) is not int or "ok" not in previous
                    or (previous["ok"] is not None and type(previous["ok"]) is not bool)):
                raise ValueError("invalid cron slot claim")
        if previous and previous["slot"] > slot:
            return None, "slot precedes saved claim"
        if previous and previous["slot"] == slot:
            if previous.get("ok") is True:
                return True, "slot already accepted"
            if previous.get("ok") is False:
                return False, "slot already refused"
            if openclaw.cron_run_observed(job_id, previous["since_ms"]):
                safe_write_json(path, {**previous, "ok": True})
                return True, "run observed for claimed slot"
            return None, "prior enqueue unconfirmed; slot remains claimed"
        # Persist before contacting the gateway. An interrupted process leaves
        # an unknown claim and a subsequent invocation can only observe it.
        claim = {"slot": slot, "since_ms": time.time_ns() // 1_000_000, "ok": None}
        safe_write_json(path, claim)
        ok, detail = run(job_id)
        safe_write_json(path, {**claim, "ok": ok})
        return ok, detail


def trigger(job_name, *, contract=None, live_jobs=None, run=None, workspace=None,
            check=False, now=None) -> int:
    contract = contract if contract is not None else load_contract()
    spec = next((job for job in contract["jobs"] if job.get("name") == job_name), None)
    if spec is None:
        print(f"✗ {job_name}: not in the cron contract", file=sys.stderr)
        return EXIT_REFUSED
    if host_trigger(spec) is None:
        print(f"✗ {job_name}: the contract schedules it in OpenClaw; a host trigger "
              "would run it twice", file=sys.stderr)
        return EXIT_REFUSED
    if not spec.get("enabled", True):
        print(f"· {job_name}: disabled in the contract — nothing to fire")
        return 0
    started = time.monotonic()
    source = None
    if live_jobs is None:
        read = openclaw.read_jobs("sqlite")
        if read.source == "empty":
            read = openclaw.read_jobs("cli")
        source = read.source
        if read.source not in {"cli", "sqlite"}:
            print(f"✗ {job_name}: current OpenClaw job state unavailable "
                  f"(source={read.source}); cannot verify its scheduler is disabled",
                  file=sys.stderr)
            _log({"job": job_name, "ok": False, "source": read.source,
                  "reason": "current runtime state unavailable"}, workspace)
            return EXIT_REFUSED
        live_jobs = read.entries
    live = next((job for job in live_jobs or [] if job.get("name") == job_name), None)
    if live is None or not live.get("id"):
        print(f"✗ {job_name}: OpenClaw has no such job", file=sys.stderr)
        _log({"job": job_name, "ok": False, "reason": "no live job"}, workspace)
        return 1
    if live.get("enabled", True):
        print(f"✗ {job_name}: still enabled in OpenClaw, so its own scheduler fires it "
              "too — fix: python3 ops/host/sync_cron_payloads.py --apply", file=sys.stderr)
        _log({"job": job_name, "ok": False, "reason": "enabled in openclaw"}, workspace)
        return EXIT_REFUSED
    if check:
        print(f"✓ {job_name}: contract says host, OpenClaw has it disabled — would queue "
              f"{live['id']} (check only, nothing fired)")
        return 0
    try:
        slot = _due_slot(spec, now or datetime.now(timezone.utc))
    except (KeyError, ValueError) as exc:
        print(f"✗ {job_name}: invalid host schedule: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    if slot is None:
        print(f"✗ {job_name}: no due host slot today", file=sys.stderr)
        return EXIT_REFUSED
    key = hashlib.sha256(job_name.encode()).hexdigest()
    claim = Path(workspace or workspace_root()) / "logs" / "cron-enqueue" / f"{key}.json"
    try:
        ok, out = _claim_and_enqueue(claim, slot, live["id"], run or openclaw.run_cron_job)
    except (OSError, ValueError, AttributeError) as exc:
        ok, out = None, f"cannot use cron slot claim: {exc}"
    _log({"job": job_name, "id": live["id"], "ok": ok, "source": source,
          "slot": slot, "elapsed_s": round(time.monotonic() - started, 3), "out": out[-300:]}, workspace)
    result = "queued" if ok else ("queue unconfirmed" if ok is None else "queue refused")
    print(f"{'✓' if ok else '✗'} {job_name}: {result} via `openclaw cron run` — {out[-160:]}")
    return 0 if ok else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='clawock cron-trigger', description=__doc__.splitlines()[0])
    parser.add_argument("--job-name", required=True)
    parser.add_argument("--check", action="store_true",
                        help="validate the contract and the runtime, fire nothing")
    args = parser.parse_args(argv)
    return trigger(args.job_name, check=args.check)


if __name__ == "__main__":
    sys.exit(main())
