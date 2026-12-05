#!/usr/bin/env python3
"""Local-to-public heartbeat ledger for intraday cron slots.

Harness/watchdog processes only update the ignored local ledger. The single
dashboard publisher adds its public sidecar to the same data-plane generation
under the same lock, avoiding another independent git writer.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from clawock.paths import sidecar_dir
from clawock.workspace import without_host_paths_in_json, workspace_root
from clawock.automation import workflow_outcomes
# Both ledgers are published. Their writes go through the one atomic JSON
# writer (fsync, orphan-tmp cleanup, non-finite guard) under the local name the
# call sites already use (#2620).
from clawock.safe_io import safe_write_json as _atomic_write

WS = workspace_root()
LOCAL_PATH = WS / "memory" / ".tmp" / "cron-heartbeats.json"
PUBLIC_PATH = sidecar_dir(WS) / "cron-heartbeats.json"
HKT = workflow_outcomes.HKT
SCHEMA_VERSION = 1
KEEP_HOURS = 72
# Fields that describe the writing process, not the slot (see record()).
WRITER_SCOPED_KEYS = ("send_claim_declined",)


def _now(at: datetime | None = None) -> datetime:
    at = at or datetime.now(timezone.utc)
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def slot_for(market: str, at: datetime | None = None) -> tuple[str, str]:
    local = _now(at).astimezone(HKT)
    minute = 30 if local.minute >= 30 else 0
    slot = local.replace(minute=minute, second=0, microsecond=0)
    if market == "hk":
        name = "盘中盯盘"
    elif local.hour <= 3:
        name = "美股盘中盯盘-overnight"
    else:
        name = "美股盘中盯盘"
    return name, slot.isoformat()


def _empty(at: datetime | None = None) -> dict:
    now = _now(at)
    return {
        "schema_version": SCHEMA_VERSION,
        "monitoring_started_at": now.isoformat(),
        "updated_at": now.isoformat(),
        "events": [],
    }


def _load_state(at: datetime | None = None) -> tuple[dict, bool, list[str]]:
    """Return (ledger, from_disk, unreadable).

    from_disk is False only when no ledger file exists at all and a blank one
    was synthesised — the one case where record() may anchor a new epoch.
    A file that exists but cannot be read, parsed or recognised is not "no
    ledger" (#2073): treating it as one re-anchored the epoch to the current
    slot and overwrote the old events, so every slot it had swallowed read as
    "before monitoring began" — green. When nothing valid can be read but
    something is there, the blank ledger's epoch is the start of the retention
    window instead, so those slots count as monitored and show up missing, and
    `unreadable` names what could not be read.
    """
    unreadable = []
    for path in (LOCAL_PATH, PUBLIC_PATH):
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            continue
        except (ValueError, OSError) as exc:
            unreadable.append(f"{path.name}: {type(exc).__name__}: {exc}")
            continue
        if isinstance(data, dict) and data.get("schema_version") == SCHEMA_VERSION:
            return data, True, unreadable
        version = data.get("schema_version") if isinstance(data, dict) else type(data).__name__
        unreadable.append(f"{path.name}: schema_version {version!r}")
    if not unreadable:
        return _empty(at), False, []
    ledger = _empty(at)
    ledger["monitoring_started_at"] = (_now(at) - timedelta(hours=KEEP_HOURS)).isoformat()
    return ledger, True, unreadable


def _load() -> tuple[dict, bool]:
    """Return (ledger, from_disk); see _load_state."""
    ledger, from_disk, _ = _load_state()
    return ledger, from_disk


def load_ledger() -> dict:
    return _load()[0]


@contextmanager
def _locked():
    """Same convention as workflow_outcomes._locked(): record() is an unlocked
    read-modify-write over a shared ledger and the writers genuinely overlap —
    the intraday watchdog fires slot+10min while the model turn can run ~16min,
    so postflight's 'completed' and a watchdog backstop can race. Without the
    lock one writer's ledger silently erases the other's event (false gap in
    the published coverage sidecar). Derived from LOCAL_PATH so test fixtures
    that redirect it stay isolated."""
    lock_path = LOCAL_PATH.with_suffix(LOCAL_PATH.suffix + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield


def unpushed_oldest_hours(workspace=None, now: datetime | None = None) -> float | None:
    """Age in hours of the oldest commit not on `origin/master`; None when none
    or when it cannot be measured.

    Author time survives fetch/rebase retry; committer time would reset the
    age to zero each time the stranded work is rebased (#2323).
    The host's own gate warns on "3 commits OR 2 hours"; the off-host mirror
    only had the count, so one commit stuck all day stayed green there (#2298).
    """
    import subprocess

    root = Path(workspace) if workspace else WS
    try:
        out = subprocess.run(
            ["git", "log", "--format=%at", "origin/master..HEAD"],
            capture_output=True, text=True, timeout=10, cwd=str(root))
        stamps = [int(line) for line in out.stdout.split()]
    except Exception:
        return None
    if out.returncode != 0 or not stamps:
        return None
    current = (now or datetime.now(timezone.utc)).timestamp()
    return round(max(0.0, current - min(stamps)) / 3600.0, 2)


def unpushed_commits(workspace=None, refresh: bool = False) -> int | None:
    """How many commits this host has made and not published, or `None`.

    Only the host can answer this. The end-of-day health gate runs on GitHub
    Actions against the *published* artifacts, so a checkout that commits and
    never pushes is, from there, indistinguishable from one that had nothing to
    say — which is how six commits sat unpushed for eight hours on 2026-08-31
    while every published surface looked healthy (#1241). Carrying the number in
    the heartbeat is what lets a check that cannot see this machine still see
    this failure.

    `None` for "cannot tell" — no git, no `origin/master`, a detached HEAD —
    and never `0`, because a checkout that cannot be asked is not a checkout
    with nothing pending.
    """
    import subprocess

    root = Path(workspace) if workspace else WS
    if refresh:
        # The remote-tracking ref only moves on fetch here: read straight after
        # a push that landed, it still showed the pushed commit as unpushed, and
        # 43 of 46 published heartbeats said `published` beside `1` (#2298).
        # Best effort — offline keeps the last known ref.
        try:
            subprocess.run(["git", "fetch", "-q", "origin", "master"],
                           capture_output=True, text=True, timeout=15, cwd=str(root))
        except Exception:
            pass
    try:
        out = subprocess.run(
            ["git", "rev-list", "--count", "origin/master..HEAD"],
            capture_output=True, text=True, timeout=10, cwd=str(root))
    except Exception:
        return None
    if out.returncode != 0:
        return None
    try:
        return int(out.stdout.strip())
    except ValueError:
        return None


def _keep_unreadable(now: datetime, unreadable: list[str]) -> None:
    """Move an unreadable local ledger aside instead of overwriting it, and say
    so where the card reads degradations (#2073)."""
    if LOCAL_PATH.exists():
        try:
            os.replace(LOCAL_PATH, LOCAL_PATH.with_name(
                f"{LOCAL_PATH.name}.unreadable-{now.strftime('%Y%m%dT%H%M%S')}"))
        except OSError:
            pass
    if LOCAL_PATH == WS / "memory" / ".tmp" / "cron-heartbeats.json":
        workflow_outcomes.note_degradation(
            None, "heartbeat_ledger_unreadable",
            "; ".join(unreadable) + f"; epoch set to the {KEEP_HOURS}h retention start, "
            "so slots the lost events covered read as missing")


def effective_state(event: dict) -> str | None:
    """Delivery success cannot stand in for a failed data-plane publication.

    Also reads old events whose watchdog already overwrote `publish_failed`:
    their retained publication detail is still authoritative (#2234).
    """
    state = event.get("state")
    if (state in {"completed", "watchdog_backstop", "no_change"}
            and event.get("data_plane_status") not in {None, "published", "current", "deferred"}):
        return "publish_failed"
    return state


def record(market: str, state: str, *, at: datetime | None = None,
           job_name: str | None = None, slot: str | None = None, **details) -> dict:
    now = _now(at)
    derived_name, derived_slot = slot_for(market, now)
    job_name = job_name or derived_name
    slot = slot or derived_slot
    # Lock spans load→merge→write (same convention as workflow_outcomes).
    with _locked():
        ledger, from_disk, unreadable = _load_state(now)
        if unreadable:
            _keep_unreadable(now, unreadable)
        # A brand-new ledger gets stamped with real wall-clock now inside _empty();
        # anchor monitoring_started_at to this first record's slot boundary instead,
        # otherwise the current slot (crons fire a few minutes past the boundary)
        # is judged as "before monitoring began" and silently dropped from coverage.
        # Only re-anchor when no ledger existed on disk — a valid ledger that merely
        # has no live events keeps its real monitoring epoch (don't erase earlier gaps).
        was_fresh = not from_disk
        cutoff = now - timedelta(hours=KEEP_HOURS)
        events = []
        current = None
        for event in ledger.get("events", []):
            try:
                event_time = datetime.fromisoformat(event["slot"])
                if event_time.tzinfo is None:
                    event_time = event_time.replace(tzinfo=HKT)
            except (KeyError, TypeError, ValueError):
                # A malformed slot drops the event; named so a defect in this
                # loop raises instead of quietly emptying the ledger (#1214).
                continue
            if event_time.astimezone(timezone.utc) < cutoff:
                continue
            if event.get("job") == job_name and event.get("slot") == slot:
                current = dict(event)
            else:
                events.append(event)
        current = current or {"job": job_name, "market": market, "slot": slot}
        # Diagnostics survive a later write that omits them; a statement about
        # the process that wrote them must not. A claim-declined writer's flag
        # carried into the claim holder's own write made the outcome bridge
        # treat the holder as a non-witness too, so a real failed send stayed
        # `unknown` (#1916).
        for key in WRITER_SCOPED_KEYS:
            current.pop(key, None)
        # Only a new publication verdict can clear an explicit publish failure;
        # a watchdog is a witness of delivery, not of the public push (#2234).
        if (current.get("state") == "publish_failed"
                and state in {"completed", "watchdog_backstop", "no_change"}
                and details.get("data_plane_status") not in {"published", "current"}):
            state = "publish_failed"
            if details.get("data_plane_status") == "deferred":
                details.pop("data_plane_status")
        current.update({"state": state, "updated_at": now.isoformat()})
        for key, value in details.items():
            if value is not None:
                current[key] = value
        current["state"] = effective_state(current)
        events.append(current)
        events.sort(key=lambda e: (e.get("slot", ""), e.get("job", "")))
        ledger["schema_version"] = SCHEMA_VERSION
        if was_fresh:
            ledger["monitoring_started_at"] = slot
        ledger.setdefault("monitoring_started_at", now.isoformat())
        ledger["updated_at"] = now.isoformat()
        ledger["events"] = events
        _atomic_write(LOCAL_PATH, ledger)
    # Tests and one-off callers redirect LOCAL_PATH to an isolated fixture. Do
    # not let that write a second ledger in the real workspace.
    if LOCAL_PATH == WS / "memory" / ".tmp" / "cron-heartbeats.json":
        try:
            workflow_outcomes.record_from_heartbeat(current)
        except Exception as exc:
            # The heartbeat ledger has the event and the outcome ledger does
            # not — the two silently fork, and everything downstream reads the
            # one that is missing the slot. Recorded where the fork is visible:
            # in the outcome ledger, which is what publishes and what the card
            # folds (#1214). It still does not raise — a heartbeat that landed
            # must not be reported as a failed run because the bridge tripped.
            workflow_outcomes.note_degradation(
                None, "heartbeat_bridge_failed",
                f"{current.get('job')}/{current.get('slot')}: {exc}; this slot "
                f"is in the heartbeat ledger and not in the outcome ledger")
    return current


def publish() -> bool:
    ledger = without_host_paths_in_json(load_ledger())
    before = PUBLIC_PATH.read_text() if PUBLIC_PATH.exists() else None
    payload = json.dumps(ledger, ensure_ascii=False, indent=2) + "\n"
    if before == payload:
        return False
    _atomic_write(PUBLIC_PATH, ledger)
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--market", choices=["hk", "us"])
    parser.add_argument("--state")
    args = parser.parse_args()
    if args.publish:
        changed = publish()
        print(json.dumps({"published": changed, "path": str(PUBLIC_PATH)}))
        return 0
    if not args.market or not args.state:
        parser.error("--market and --state are required unless --publish is used")
    print(json.dumps(record(args.market, args.state), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
