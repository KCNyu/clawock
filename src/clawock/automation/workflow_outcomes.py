#!/usr/bin/env python3
"""Durable per-slot workflow outcome state.

OpenClaw's raw run status answers whether every agent/tool step completed. It
does not answer whether the user ultimately received a usable product. This
ledger keeps those concerns independent:

* raw_execution: reconciled from live OpenClaw run history
* preflight
* llm
* postflight
* primary_delivery
* watchdog_delivery
* final_product: derived only from the five product stages

Writers update one stage at a time under a file lock. A watchdog can therefore
record recovery without erasing the preflight/postflight evidence that preceded
it, and a raw ``error`` can coexist with a final ``success``/``recovered``.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import sys
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from clawock.automation import delivery_receipts
from clawock.providers import openclaw
from clawock.publish.outcomes import (
    REPORT_UPGRADE_CONFLICT, ProductStatus, report_upgrade_stage_conflict, summarize_records,
)
from clawock.workspace import without_host_paths, without_host_paths_in_json, workspace_root
# Ledger writes use the shared atomic JSON writer (fsync, orphan-tmp cleanup,
# non-finite guard) after checking that local evidence can be read (#2620).
from clawock.safe_io import safe_write_json
from clawock import scheduling as schedule

# Code lives in the checkout; only DATA lives in the workspace. `workspace_root`
# is overridable, so resolving our own modules through WS would read them out of
# someone else's data directory — or silently pick up whatever happens to be
# there. Same expression WS is seeded from, kept separate on purpose (#269).
def _ws() -> Path:
    """The workspace, resolved per call rather than frozen at import.

    These were module constants computed from `Path.cwd()` when the module was
    first imported. `clawock.workspace` documents `CLAWOCK_WORKSPACE` as the way
    to point the computation at a different workspace "without touching the
    modules" — and for this module that override did nothing, because by the
    time anything could set it the paths were already decided.

    The visible cost was a test: #816 traced an order-dependent failure to
    `rebuild_dashboard(tmp_path)` writing `assets/data/workflow-outcomes.json`
    into the real checkout. The test passed a workspace; the ledger ignored it,
    wrote to wherever pytest happened to be started from, and left an untracked
    file behind that armed a dormant assertion in a different module.

    Resolved per call, `CLAWOCK_WORKSPACE` reaches this module like the
    docstring always claimed. Unset, behaviour is unchanged.
    """
    return workspace_root()


def local_path() -> Path:
    return _ws() / "memory" / ".tmp" / "workflow-outcomes.json"


def public_path() -> Path:
    return _ws() / "assets" / "data" / "workflow-outcomes.json"


def lock_path() -> Path:
    return _ws() / "memory" / ".tmp" / "workflow-outcomes.lock"


def tmp_dir() -> Path:
    return _ws() / "memory" / ".tmp"
SCHEMA_VERSION = 1
KEEP_HOURS = 96
HKT = schedule.HKT

STAGES = (
    "preflight",
    "llm",
    "postflight",
    "primary_delivery",
    "watchdog_delivery",
)
STAGE_STATUSES = {
    "unknown", "pending", "success", "warning", "failed", "skipped", "not_required",
}
TERMINAL_STAGE_STATUSES = STAGE_STATUSES - {"unknown", "pending"}

REPORT_JOBS = {
    ("hk", "open"): "港股开盘报告",
    ("hk", "mid"): "港股午盘报告",
    ("hk", "pm"): "港股午后快报",
    ("hk", "close"): "港股收盘报告",
    ("us", "open"): "美股开盘报告",
    ("us", "close"): "美股收盘报告",
}


def _now(at=None):
    at = at or datetime.now(timezone.utc)
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def job_for(market=None, phase=None, *, brief=False):
    if brief:
        return "盘前深度简报"
    try:
        return REPORT_JOBS[(market, phase)]
    except KeyError as exc:
        raise ValueError(f"unknown workflow identity: market={market}, phase={phase}") from exc


def slot_for_job(job_name, at=None):
    """Return today's configured slot as an aware ISO timestamp.

    The tracked cron contract owns DST-sensitive schedules, so US slots remain
    correct across daylight/standard transitions.
    """
    at = _now(at)
    expected = next(
        (job for job in schedule.load_contract()["jobs"] if job["name"] == job_name),
        None,
    )
    if not expected:
        raise ValueError(f"job is absent from cron contract: {job_name}")
    resolved = schedule.effective_schedule(expected, at)
    expr = (resolved.get("expr") or "").split()
    if len(expr) != 5 or not expr[0].isdigit() or not expr[1].isdigit():
        raise ValueError(f"job does not have a single fixed slot: {job_name}")
    tz = ZoneInfo(resolved.get("tz") or "Asia/Shanghai")
    local = at.astimezone(tz)
    slot = local.replace(
        hour=int(expr[1]), minute=int(expr[0]), second=0, microsecond=0
    )
    return slot.isoformat()


def _empty(now=None):
    now = _now(now).isoformat()
    return {
        "schema_version": SCHEMA_VERSION,
        "monitoring_started_at": now,
        "updated_at": now,
        "records": [],
    }


# ── When the observer is the thing that broke (#1214) ────────────────────────
# Five `except Exception` blocks covered this chain end to end — prune, load,
# the raw-execution reconcile, the delivery-receipt reconcile, and the heartbeat
# bridge — and every one of them failed open onto stderr. Each was individually
# defensible: observation must not interrupt the desk. Composed, they mean a
# fault in the observation system is invisible to the observation system, which
# is the failure #776 already demonstrated can run for eight days.
#
# Two changes, and neither is "stop failing open".
#
# 1. The excepts name what they expect. A corrupt file, a missing key, a bad
#    timestamp — those are the conditions these paths exist for, and they still
#    degrade quietly. A TypeError is a bug in this module, and a bug that
#    silently returns 0 is how "delivery is still `unknown`" becomes permanent.
#
# 2. The degradation records itself IN the ledger, which is published and folded
#    by `summarize`. Not `logs/watchdog.jsonl`: `intraday_watchdog` already
#    settled that question — "a line in watchdog.jsonl is not something kcn
#    reads, so treating it as surfaced would be exactly the silent downgrade
#    that is forbidden here". stderr is worse. The ledger is the one surface
#    that already reaches the dashboard card and the health check.
#
# The counter is deliberately not a raise: a delivery that happened must not be
# reported as failed because the bookkeeping tripped. It makes the fail-open
# countable, which is the difference between degrading and disappearing.
DEGRADATIONS_KEY = "degradations"
MAX_DEGRADATIONS = 20


def _degradation_hits(row):
    hits = row.get('hits')
    if isinstance(hits, list):
        return list(hits)
    # A legacy row gives us its last occurrence, never all of its lifetime count.
    return [row['last_at']] if row.get('last_at') else []


def _fold_degradations(rows):
    """One row per (kind, group): counts summed, earliest `first_at`, and the
    detail of the latest occurrence, at the position of that occurrence.

    Also what heals a ledger written under the older key (the detail's full
    text): its count-1 fragments of one class collapse the next time anything
    is noted (#2344).
    """
    folded = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = (row.get("kind"), row.get("group"))
        seen = folded.pop(key, None)
        if seen is None:
            row = dict(row)
            row['hits'] = _degradation_hits(row)[-256:]
            row['hits_incomplete'] = bool(row.get('hits_incomplete')) or int(row.get('count') or 0) > len(row['hits'])
            folded[key] = row
            continue
        newer = max(seen, row, key=lambda item: str(item.get("last_at") or ""))
        firsts = [item["first_at"] for item in (seen, row) if item.get("first_at")]
        merged = dict(newer)
        merged["count"] = int(seen.get("count") or 0) + int(row.get("count") or 0)
        merged['hits'] = sorted(_degradation_hits(seen) + _degradation_hits(row))[-256:]
        merged['hits_incomplete'] = (bool(seen.get('hits_incomplete')) or bool(row.get('hits_incomplete'))
                                     or merged['count'] > len(merged['hits']))
        if firsts:
            merged["first_at"] = min(firsts)
        folded[key] = merged
    return list(folded.values())


def note_degradation(ledger, kind, detail, *, at=None, group=None):
    """Record, in the ledger, that this ledger could not be trusted somewhere.

    Mutates and returns `ledger` so a caller that is already holding it under
    the lock writes the note in the same atomic write as its own change; a
    caller with no ledger to hand passes None and gets a standalone record,
    read and written under the same lock as every other writer (#2343).

    Rows aggregate on (kind, group): one row per class, carrying the count, the
    first and last time, and the latest detail for diagnosis. `group` splits a
    kind into classes a reader should see apart. The detail is not part of the
    key: it carries the occurrence's job, slot, ids and exception text, so
    keying on it opened a count-1 row per occurrence and one class filled the
    20-row ring (#2172, #2344).
    """
    # This row is published: keep the host's absolute paths out of it (#2281).
    detail = without_host_paths(detail)
    if group is not None:
        group = str(without_host_paths(group))
    now = _now(at).isoformat()

    def note(target):
        rows = target.get(DEGRADATIONS_KEY)
        rows = _fold_degradations(rows if isinstance(rows, list) else [])
        for row in rows:
            if row.get("kind") == kind and row.get("group") == group:
                row["count"] = int(row.get("count") or 0) + 1
                row['hits'] = (row.get('hits', []) + [now])[-256:]
                row['hits_incomplete'] = bool(row.get('hits_incomplete')) or row['count'] > len(row['hits'])
                row["last_at"] = now
                row["detail"] = str(detail)
                # Recurring moves the row to the newest end, or the ring below
                # evicts a chain that fails every day by its first-seen position
                # while one-off rows from weeks ago survive (#2182).
                rows.remove(row)
                rows.append(row)
                break
        else:
            row = {"kind": kind, "detail": str(detail), "count": 1,
                   "first_at": now, "last_at": now, "hits": [now], "hits_incomplete": False}
            if group is not None:
                row["group"] = group
            rows.append(row)
        # Newest last, oldest evicted: a chain that is failing now matters more
        # than one that failed three days ago and has not recurred.
        target[DEGRADATIONS_KEY] = rows[-MAX_DEGRADATIONS:]
        return target

    print(f"warn: {kind}: {detail}", file=sys.stderr)
    if ledger is not None:
        return note(ledger)
    try:
        with _locked():
            # Read the file, not `load_ledger` (#1214). The most important
            # caller is the one whose failure *was* `load_ledger`, and routing
            # the note back through it would raise from inside the handler that
            # exists to keep this non-fatal. `_read_path` already swallows a
            # torn or missing file. Inside the lock: read outside it, this
            # write put back a ledger from before a concurrent `record_stage`
            # and the other writer's put back one without this row (#2343).
            ledger = note(_read_path(local_path()) or _empty())
            _atomic_write(local_path(), ledger)
    except OSError as exc:
        # The one place with nowhere left to write. Say so on stderr and carry
        # on: this is the observer failing to observe its own failure, not a
        # reason to take the desk down.
        print(f"warn: could not record degradation {kind}: {exc}",
              file=sys.stderr)
        ledger = ledger if ledger is not None else note(_empty())
    return ledger


class LedgerUnreadable(OSError):
    """An existing ledger must be recovered before a writer can replace it."""


def _read_path(path, *, strict=False):
    try:
        data = json.loads(path.read_text())
        if isinstance(data, dict) and data.get("schema_version") == SCHEMA_VERSION and isinstance(
            data.get("records"), list
        ):
            return data
        raise ValueError("unsupported ledger schema or records")
    except FileNotFoundError:
        return None
    except (ValueError, OSError) as exc:
        if strict:
            raise LedgerUnreadable(
                f"{path} unreadable ({type(exc).__name__}); preserve and recover "
                "the local ledger before writing or publishing") from exc
    return None


def _atomic_write(path, ledger):
    # All local writers hold _locked(). Check again at the write boundary so
    # neither a stage nor its exception's degradation note can erase damaged
    # evidence. Public writes also require a readable (or absent) local ledger.
    _read_path(local_path(), strict=True)
    safe_write_json(path, ledger)


def load_ledger(*, note_fallback=True):
    """Use the public copy only when the local ledger is absent.

    An unreadable local file returns an empty, explicitly degraded view; it is
    never treated as a fresh monitoring epoch or overwritten with older public
    evidence. Writers and publish refuse to replace it until it is recovered.
    """
    try:
        local = _read_path(local_path(), strict=True)
    except LedgerUnreadable as exc:
        ledger = _empty()
        ledger["monitoring_started_at"] = (_now() - timedelta(hours=KEEP_HOURS)).isoformat()
        note_degradation(ledger, "ledger_unreadable", str(exc))
        return ledger
    if local is not None:
        return local
    public = _read_path(public_path())
    if public is not None:
        if note_fallback:
            note_degradation(
                public, "ledger_fallback_to_published",
                f"{local_path()} missing; stages recorded since the last "
                f"publish may be missing")
        return public
    return _empty()


_lock_state = threading.local()


@contextmanager
def _locked():
    """The ledger's writer lock. Re-entrant within a thread: `flock` on a second
    descriptor would wait on the first, and a note recorded from inside a
    locked block must not wait on its own caller."""
    if getattr(_lock_state, "held", False):
        yield
        return
    lock_path().parent.mkdir(parents=True, exist_ok=True)
    with lock_path().open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        _lock_state.held = True
        try:
            yield
        finally:
            _lock_state.held = False


def delivery_channel(wechat_ok, telegram_ok):
    """Name which channel actually carried a slot, rather than which two could.

    The ledger used to store the constant string "wechat_or_telegram", which is
    a description of the design, not an observation. WeChat drops a handful of
    slots a week to an upstream-wontfix `ret=-2 prepare failed`, Telegram covers
    them, and nothing anywhere recorded that it happened — the send receipts are
    pruned within days (#771).
    """
    if wechat_ok and telegram_ok:
        return "wechat+telegram"
    if wechat_ok:
        return "wechat"
    if telegram_ok:
        return "telegram"
    return "none"


def _stage(status="unknown", **details):
    out = {"status": status}
    out.update({key: value for key, value in details.items() if value is not None})
    return out


def _advisory_only(stage):
    """True when a stage's only findings were advisory ones.

    `validation.split_advisory` already guarantees advisory findings never reach
    the delivered banner — the reader gets a clean report plus one non-blocking
    `ℹ️` line. Counting them as a degraded product made this ledger contradict
    what was actually delivered on 21 of 64 slots over 2026-08-17..19 (#764).

    They are still recorded, and still countable, via `issue_count` /
    `advisory_count` on the stage — detected, never silenced. What changes is
    only whether they drag `final_product` down.

    A writer that does not report `escalating_count` gets the old, conservative
    reading, so this can never quietly upgrade a stage nobody has audited.
    """
    return stage.get("escalating_count") == 0


def _derive_final(record):
    stages = record["stages"]
    preflight = stages["preflight"]["status"]
    llm = stages["llm"]["status"]
    postflight = stages["postflight"]["status"]
    primary = stages["primary_delivery"]["status"]
    watchdog_stage = stages["watchdog_delivery"]
    watchdog = watchdog_stage["status"]
    data_only = (watchdog_stage.get("action") == "deterministic-fallback"
                 or watchdog_stage.get("watchdog_state") == "deterministic_fallback")

    if preflight == "skipped":
        status, reason = ProductStatus.SKIPPED, "market/session closed"
    elif (watchdog == "success" and (
            (data_only and postflight != "success" and primary not in {"success", "not_required"})
            or (preflight == "failed" and llm in {"unknown", "pending", "failed"}
                and postflight in {"unknown", "pending"} and primary in {"unknown", "pending"}))):
        return {"status": ProductStatus.DEGRADED.value, "reason": (
            "采集崩了，兜底卡代替" if preflight == "failed" else "没有语义报告，兜底只含数据块"),
            "fallback_only": True}
    elif watchdog == "success":
        status, reason = ProductStatus.RECOVERED, "watchdog delivered a usable product"
    elif primary == "not_required" and postflight in {"success", "warning"}:
        status, reason = ProductStatus.NO_CHANGE, "healthy unchanged slot; silence recorded, no send owed"
    elif report_upgrade_stage_conflict(record):
        status, reason = ProductStatus.DEGRADED, REPORT_UPGRADE_CONFLICT
    elif primary == "success":
        missing = [stage for stage in ("llm", "postflight", "preflight")
                   if stages[stage]["status"] not in TERMINAL_STAGE_STATUSES]
        degraded = (
            llm == "failed"
            or (llm == "warning" and not _advisory_only(stages["llm"]))
            # A delivered slot whose postflight FAILED (e.g. the dashboard
            # data-plane push did not land) is degraded, not a clean success:
            # only `warning` used to be read here, so it stayed green (#2283).
            or postflight == "failed"
            or (
                postflight == "warning"
                and not (
                    _advisory_only(stages["postflight"])
                    and stages["postflight"].get("data_plane_status")
                    in {None, "published", "current", "deferred", "skipped"}
                )
            )
            or preflight in {"warning", "failed"}
            # A delivery receipt can arrive before the stage verdicts.
            or bool(missing)
        )
        status = ProductStatus.DEGRADED if degraded else ProductStatus.SUCCESS
        reasons = []
        if stages['postflight'].get('data_plane_status') not in {None, 'published', 'current', 'deferred', 'skipped'}:
            reasons.append('数据面 push 丢了')
        if llm == 'failed':
            reasons.append('模型链失败后兜底出货')
        elif llm == 'warning' and not _advisory_only(stages['llm']):
            reasons.append('模型输出校验意见')
        if postflight == 'failed':
            reasons.append('postflight 未落地')
        elif postflight == 'warning' and not _advisory_only(stages['postflight']):
            reasons.append('投递前校验意见')
        if preflight in {'warning', 'failed'}:
            reasons.append('preflight 告警')
        if missing:
            reasons.append(f'{" / ".join(missing)} 未记录结果')
        reason = (reasons[0] + (f' +{len(reasons)-1}' if len(reasons) > 1 else '')) if reasons else 'primary delivery succeeded'
    elif primary == "failed" and watchdog == "failed":
        # Ahead of artifact_only (#1921): that state means delivery is not yet
        # confirmed, and here both routes to the reader confirmed a failure.
        status, reason = ProductStatus.FAILED, "primary and watchdog delivery both failed"
    elif postflight in {"success", "warning"}:
        status, reason = ProductStatus.ARTIFACT_ONLY, "usable artifact exists; delivery unconfirmed"
    elif preflight == "failed" or postflight == "failed":
        status, reason = ProductStatus.FAILED, "no successful product recovery stage"
    else:
        status, reason = ProductStatus.PENDING, "terminal product evidence not recorded yet"
    return {"status": status.value, "reason": reason}


def _prune(records, now, ledger=None):
    """Drop records older than the window — and count the ones it cannot read.

    An unparseable `slot` used to delete the whole record silently, taking that
    slot's preflight, LLM, delivery and watchdog stages with it. A missing or
    malformed timestamp is a real condition this has to survive; it is not a
    reason for the row to leave no trace of having existed.
    """
    cutoff = now - timedelta(hours=KEEP_HOURS)
    kept = []
    unparseable = 0
    for record in records:
        try:
            slot = datetime.fromisoformat(record["slot"])
            if slot.tzinfo is None:
                slot = slot.replace(tzinfo=HKT)
        except (KeyError, TypeError, ValueError):
            unparseable += 1
            continue
        if slot.astimezone(timezone.utc) >= cutoff:
            kept.append(record)
    if unparseable:
        note_degradation(
            ledger, "prune_dropped_unparseable_slot",
            f"{unparseable} record(s) had no readable slot timestamp and were "
            f"dropped with every stage they carried")
    return kept


WECHAT_BACKSTOP_KEYS = ("wechat_backstop_ok", "wechat_backstop")


def _terminal_since(stage, since):
    """Whether `stage` holds an outcome recorded at or after `since`."""
    if stage.get("status") not in TERMINAL_STAGE_STATUSES:
        return False
    try:
        return _now(datetime.fromisoformat(stage.get("at") or "")) >= _now(since)
    except ValueError:
        return False


def _stage_write_blocked(current, stage, status, previous, *,
                         finish_report_upgrade, unless_terminal_since, details) -> bool:
    """Return True when an existing slot verdict blocks overwriting `stage`."""
    stages = current["stages"]
    report_upgraded = stages["primary_delivery"].get("report_upgraded")
    if report_upgraded and stage in {"llm", "postflight", "primary_delivery"}:
        if not (stage == "postflight" and finish_report_upgrade
                and stages["postflight"]["status"] == "pending"
                and stages["llm"].get("context_id") == details.get("context_id")):
            return True
    elif finish_report_upgrade:
        return True
    # The product stages belong to the attempt that reached WeChat.
    # Its receipt can later be missing/corrupt; the ledger's own
    # explicit delivery proof still protects existing terminal verdicts
    # (#3529). A receipt can precede the first product-stage write.
    if (stage in {"preflight", "llm", "postflight"}
            and stages[stage].get("status") in TERMINAL_STAGE_STATUSES
            and any(
                (stages.get(name) or {}).get("wechat_ok") is True
                for name in ("primary_delivery", "watchdog_delivery")
            )):
        return True
    if ((status == "pending" and previous.get("status") in TERMINAL_STAGE_STATUSES)
            or (unless_terminal_since is not None
                and _terminal_since(previous, unless_terminal_since))):
        return True
    if (stage == "watchdog_delivery" and status == "not_required"
            and previous.get("status") in {"success", "failed"}):
        # An `ok` watchdog pass confirms delivery is already covered; it must
        # never erase an earlier watchdog recovery or failure on the same slot.
        return True
    if (stage == "preflight" and previous.get("status") == "failed"
            and previous.get("reason") == "preflight_crashed"
            and status in {"success", "warning", "skipped"}):
        # A diagnostic re-run cannot erase the scheduled collector death.
        # Genuine recovery is represented by postflight/delivery stages.
        return True
    return False


def _apply_delivery_rewrite(row, previous, stage, status, details, *, at, report_upgrade_llm):
    """Carry over backstop keys and preserve first delivery timestamp on duplicate reports."""
    if (stage == "primary_delivery" and details.get("wechat_ok") is False
            and previous.get("wechat_ok") is False):
        # A stage write replaces the stage, and the intraday watchdog
        # re-projects this one through the heartbeat bridge right after
        # its own WeChat retry: the retry verdict has no other home, so
        # a rewrite that still says the primary dropped WeChat keeps it
        # (#2633). A rewrite where WeChat landed drops it with the rest.
        for key in WECHAT_BACKSTOP_KEYS:
            if key in previous and key not in details:
                row[key] = previous[key]
    if (stage == "primary_delivery" and at is None and previous.get("at")
            and previous.get("status") == status and not report_upgrade_llm
            and all(previous.get(key) == details.get(key)
                    for key in ("wechat_ok", "telegram_ok"))):
        # The same delivery reported again is not a later delivery: the
        # intraday watchdog re-records `completed` 23 minutes after the
        # send, and the timetable prints this as the success time (#2634).
        row["at"] = previous["at"]


def _publish_report_upgrade(stages, now, report_upgrade_llm):
    """Publish primary delivery, LLM, and pending postflight together for a report upgrade."""
    stages["primary_delivery"]["report_upgraded"] = True
    llm_status, llm_details = report_upgrade_llm
    stages["llm"] = _stage(
        llm_status, at=now.isoformat(), **without_host_paths_in_json(llm_details))
    stages["postflight"] = _stage(
        "pending", at=now.isoformat(), delivered="full report")


def record_stage(job_name, stage, status, *, slot=None, at=None, dry_run=False,
                 unless_terminal_since=None, report_upgrade_llm=None,
                 finish_report_upgrade=False, **details):
    """Atomically update one product stage; never lets observability break a job.

    A `pending` write is a start marker and carries no outcome, so it never
    replaces a stage that already holds one: a later preflight re-run maps to
    the same daily slot and used to reset the shipped slot's preflight to a bare
    `pending`, dropping its diagnostics and turning a `warning` slot into a clean
    success (#2960). The re-run's own outcome still replaces it when it lands.
    `unless_terminal_since` makes the write a backstop: it is skipped when the
    stage already holds an outcome recorded at or after that instant (#2962).
    """
    if dry_run:
        return {}
    try:
        if stage not in STAGES:
            raise ValueError(f"unknown workflow stage: {stage}")
        if status not in STAGE_STATUSES:
            raise ValueError(f"unknown workflow stage status: {status}")
        now = _now(at)
        slot = slot or slot_for_job(job_name, now)
        with _locked():
            ledger = load_ledger()
            records = _prune(ledger.get("records", []), now, ledger)
            current = next(
                (
                    dict(record)
                    for record in records
                    if record.get("job") == job_name and record.get("slot") == slot
                ),
                None,
            )
            records = [
                record
                for record in records
                if not (record.get("job") == job_name and record.get("slot") == slot)
            ]
            current = current or {
                "job": job_name,
                "slot": slot,
                "stages": {name: _stage() for name in STAGES},
                "raw_execution": {"status": "unknown"},
            }
            current.setdefault("stages", {name: _stage() for name in STAGES})
            for name in STAGES:
                current["stages"].setdefault(name, _stage())
            stages = current["stages"]
            previous = stages.get(stage) or {}
            if _stage_write_blocked(
                current, stage, status, previous,
                finish_report_upgrade=finish_report_upgrade,
                unless_terminal_since=unless_terminal_since,
                details=details,
            ):
                return current
            # The ledger is published: a caller's reason or exception text
            # carries this host's absolute paths (#2334).
            row = _stage(
                status, at=now.isoformat(), **without_host_paths_in_json(details)
            )
            _apply_delivery_rewrite(
                row, previous, stage, status, details,
                at=at, report_upgrade_llm=report_upgrade_llm,
            )
            stages[stage] = row
            if stage == "primary_delivery" and status == "success" and report_upgrade_llm:
                _publish_report_upgrade(stages, now, report_upgrade_llm)
            current["updated_at"] = now.isoformat()
            current["final_product"] = _derive_final(current)
            records.append(current)
            records.sort(key=lambda record: (record.get("slot", ""), record.get("job", "")))
            ledger.update(
                {
                    "schema_version": SCHEMA_VERSION,
                    "updated_at": now.isoformat(),
                    "records": records,
                }
            )
            if not ledger.get("monitoring_started_at"):
                ledger["monitoring_started_at"] = slot
            _atomic_write(local_path(), ledger)
        return current
    except Exception as exc:
        # Still broad, deliberately (#1214). Narrowing this was the first thing
        # tried and it is wrong: `publish()` runs inside `rebuild_dashboard`'s
        # own try, so an unnamed exception here would stop the dashboard being
        # built at all. Trading "a stage was not recorded" for "nothing was
        # published" is a worse failure, and it breaks the rule this module
        # exists under — observation must not interrupt the desk.
        #
        # What changes is that it is no longer silent. The exception type goes
        # into the ledger, so a defect looks like a defect (`RecursionError` in
        # `stage_not_recorded`) instead of like a quiet nothing.
        note_degradation(
            None, "stage_not_recorded",
            f"{job_name}/{stage}: {type(exc).__name__}: {exc}",
            group=f"{job_name}/{stage}")
        return {}


def record_wechat_backstop(*, slot=None, job_name=None, at=None, sent_ok=True,
                          body_source=None, body_chars=None, body_sha256=None, detail=None):
    """Record each WeChat retry result on its own slot, including failed attempts.

    `primary_delivery.wechat_ok` stays the postflight's result (the primary DID
    drop it); the added `wechat_backstop_ok` is what lets the data-health tally
    stop naming a slot kcn did receive on WeChat (#2272). Matched by slot (and
    job when known), only on records whose primary actually dropped WeChat.
    Returns how many records were marked; observation never raises.
    """
    try:
        now = _now(at)
        if slot is None and job_name:
            slot = slot_for_job(job_name, now)
        if not slot:
            return 0
        marked = 0
        with _locked():
            ledger = load_ledger()
            for record in ledger.get("records", []):
                if record.get("slot") != slot:
                    continue
                if job_name and record.get("job") != job_name:
                    continue
                primary = (record.get("stages") or {}).get("primary_delivery") or {}
                if primary.get("wechat_ok") is False:
                    primary["wechat_backstop_ok"] = bool(sent_ok)
                    primary["wechat_backstop"] = {
                        "status": "success" if sent_ok else "failed", "at": now.isoformat(),
                        "body_source": body_source, "body_chars": body_chars,
                        "body_sha256": body_sha256, "detail": without_host_paths(detail) if detail else None,
                    }
                    record["updated_at"] = now.isoformat()
                    marked += 1
            if marked:
                ledger["updated_at"] = now.isoformat()
                _atomic_write(local_path(), ledger)
        return marked
    except Exception as exc:
        note_degradation(None, "stage_not_recorded",
                         f"wechat_backstop: {type(exc).__name__}: {exc}",
                         group=f"{job_name or 'all'}/wechat_backstop")
        return 0


def record_from_heartbeat(event, *, recorder=None):
    """Bridge the existing intraday slot ledger into explicit independent stages."""
    record = recorder or record_stage
    job = event.get("job")
    slot = event.get("slot")
    state = event.get("state")
    if not job or not slot:
        return
    details = {key: value for key, value in event.items() if key not in {"job", "slot", "state"}}
    if state == "started":
        record(job, "preflight", "pending", slot=slot, **details)
    elif state == "market_closed":
        record(job, "preflight", "skipped", slot=slot, **details)
    elif state == "preflight_failed":
        record(job, "preflight", "failed", slot=slot, **details)
    elif state == "preflight_ok":
        record(job, "preflight", "success", slot=slot, **details)
    elif state == "postflight_failed":
        if event.get("failure_stage") == "input":
            record(job, "llm", "failed", slot=slot, **details)
        record(job, "postflight", "failed", slot=slot, **details)
    elif state in {"completed", "publish_failed"}:
        # `publish_failed` is the heartbeat intraday_postflight emits when the
        # sends succeeded but the dashboard data plane did not publish. It used
        # to fall through every branch here, so a slot kcn actually received
        # kept no llm/postflight/primary evidence at all and its final_product
        # stayed pending forever (#1005) — #765's "delivered report filed as
        # pending" through the data-plane door. The completed mapping below
        # already grades it honestly: data_plane_status outside the ok set
        # makes postflight `warning`, not `success`.
        postflight = event.get("postflight_status")
        data_plane = event.get("data_plane_status")
        data_plane_ok = data_plane in {None, "published", "current", "deferred"}
        llm_status = {
            "pass": "success",
            "warn": "warning",
            "fail": "failed",
        }.get(postflight, "warning")
        record(job, "llm", llm_status, slot=slot, **details)
        record(
            job,
            "postflight",
            "success" if postflight == "pass" and data_plane_ok else "warning",
            slot=slot,
            **details,
        )
        wechat_ok = event.get("wechat_sent") is True
        telegram_ok = event.get("telegram_sent") is True
        if event.get("send_claim_declined") and not (wechat_ok or telegram_ok):
            # This process was REFUSED the send right by claim_send, so it is
            # not a witness of this slot's delivery — recording its
            # wechat_sent=False as a verdict overwrote the concurrent claim
            # holder's success whenever the declined process's slow
            # commit/publish work let it write last (#1006). The holder owns
            # the verdict; if it died, receipt reconciliation fills the unknown
            # stage and the watchdog backstop still fires. Detect-but-never-
            # silence is intact: nothing is downgraded, only left to the one
            # process that actually sent.
            pass
        else:
            record(
                job,
                "primary_delivery",
                "success" if (wechat_ok or telegram_ok) else "failed",
                slot=slot,
                **{**details,
                   "channel": delivery_channel(wechat_ok, telegram_ok),
                   "wechat_ok": wechat_ok,
                   "telegram_ok": telegram_ok},
            )
        if event.get("watchdog_state") == "ok":
            record(
                job,
                "watchdog_delivery",
                "not_required",
                slot=slot,
                **{**details, "action": "ok"},
            )
    elif state == "no_change":
        # A healthy unchanged slot is silent by contract (#1843): postflight
        # writes this heartbeat only after the data plane, the semantic cursor
        # and the exact-slot marker all landed. Nothing was owed to a channel,
        # so an absent send is `not_required`, never a failed delivery — and
        # without this branch the slot sat at `pending` until receipt
        # reconciliation filed the quiet marker as a failed send.
        data_plane_ok = event.get("data_plane_status") in {None, "published", "current", "deferred"}
        record(job, "llm",
                     "success" if event.get("reasoning_invoked") else "not_required",
                     slot=slot, **details)
        record(job, "postflight", "success" if data_plane_ok else "warning",
                     slot=slot, **details)
        record(job, "primary_delivery", "not_required", slot=slot,
                     **{**details, "reason": "healthy semantic no_change"})
        watchdog_details = {**details, "reason": "healthy semantic no_change"}
        if event.get("watchdog_state") == "ok":
            watchdog_details["action"] = "ok"
        record(job, "watchdog_delivery", "not_required", slot=slot,
                     **watchdog_details)
    elif state == "watchdog_backstop":
        record(job, "watchdog_delivery", "success", slot=slot, **details)
    elif state in {"watchdog_failed", "watchdog_rejected"}:
        record(job, "watchdog_delivery", "failed", slot=slot, **details)


def _match_run(record, entries):
    try:
        slot_ms = datetime.fromisoformat(record["slot"]).timestamp() * 1000
    except (KeyError, TypeError, ValueError):
        # No usable slot means no window to match a run against. Counted by
        # `_prune`, which sees the same records; not counted twice here.
        return None
    candidates = []
    for entry in entries:
        run_at = entry.get("runAtMs")
        if not isinstance(run_at, (int, float)):
            ts, duration = entry.get("ts"), entry.get("durationMs")
            if isinstance(ts, (int, float)):
                run_at = ts - (duration or 0)
        if not isinstance(run_at, (int, float)):
            continue
        delta = abs(run_at - slot_ms)
        if delta <= 20 * 60 * 1000:
            candidates.append((delta, -(entry.get("ts") or 0), entry, run_at))
    if not candidates:
        return None
    _, _, entry, run_at = min(candidates, key=lambda row: (row[0], row[1]))
    return entry, run_at


def _runner_ledger_entries(job_name: str, contract: dict | None) -> list[dict]:
    """Read finished `clawock report-run` attempts from the job's JSONL ledger.

    Host-triggered report jobs are intentionally disabled in OpenClaw, so
    OpenClaw SQLite has no runs for them. Parsing the runner JSONL ledger into
    the same entry shape lets `reconcile_raw_execution` populate `raw_execution`
    without leaving host-scheduled slots permanently `unknown`.
    """
    if not isinstance(contract, dict):
        return []
    spec = next((j for j in contract.get("jobs", []) if j.get("name") == job_name), None)
    if not spec or not schedule.host_trigger(spec):
        return []
    candidates: list[Path] = []
    market, phase = spec.get("market"), spec.get("phase")
    if market and phase:
        candidates.append(_ws() / "logs" / "cron-runs" / f"{market}-{phase}.jsonl")
    slot_cfg = schedule.execution_for_job(contract, spec)
    if slot_cfg and not phase:
        candidates.append(_ws() / "logs" / "cron-runs" / (slot_cfg["slot_id"] + ".jsonl"))
    if slot_cfg and slot_cfg.get("ledger"):
        candidates.append(Path(str(slot_cfg["ledger"])))
    cmd = str((schedule.host_trigger(spec) or {}).get("command") or "")
    parts = cmd.split()
    for idx, tok in enumerate(parts[:-1]):
        if tok == "--ledger":
            candidates.append(Path(parts[idx + 1].strip("'\"")))
    ledger_path = next((p for p in candidates if p.exists()), None)
    if ledger_path is None:
        return []
    try:
        lines = ledger_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []

    attempts: dict[str, list[tuple[datetime, dict]]] = {}
    order: list[str] = []
    for raw in lines:
        raw = raw.strip()
        if not raw:
            continue
        try:
            row = json.loads(raw)
            if row.get("job") != job_name:
                continue
            ts = datetime.fromisoformat(str(row["ts"]))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError, KeyError):
            continue
        tag = row.get("tag")
        if not tag:
            continue
        if tag not in attempts:
            attempts[tag] = []
            order.append(tag)
        attempts[tag].append((ts, row))

    entries: list[dict] = []
    for tag in order:
        events = attempts[tag]
        if events[-1][1].get("event") == "skip":
            continue
        start_ts = next((t for t, e in events if e.get("event") == "start"), events[0][0])
        end_pair = next(((t, e) for t, e in reversed(events) if e.get("event") == "end"), None)
        if end_pair is None:
            continue
        end_ts, end_ev = end_pair
        ok = end_ev.get("exit") == 0 or end_ev.get("status") == "succeeded"
        entries.append({
            "status": "ok" if ok else "error",
            "runAtMs": int(start_ts.timestamp() * 1000),
            "ts": int(end_ts.timestamp() * 1000),
            "runId": str(tag),
            "error": None if ok else (end_ev.get("error") or end_ev.get("status") or "failed"),
            "source": "runner_ledger",
        })
    return entries


def reconcile_raw_execution():
    """Overlay raw run status from live SQLite and host runner ledgers without changing final product."""
    try:
        jobs_result = openclaw.read_jobs("sqlite")
        jobs = jobs_result.entries
        if jobs_result.source != "sqlite":
            raise OSError("cron jobs SQLite unavailable")
        if not jobs:
            raise OSError("cron jobs SQLite returned no jobs")
        job_ids = {job.get("name"): job.get("id") for job in jobs}
        try:
            contract = schedule.load_contract()
        except (OSError, ValueError):
            contract = None
        ledger = load_ledger()
        run_cache = {}
        runner_cache: dict[str, list[dict]] = {}
        changed = False
        for record in ledger.get("records", []):
            job_name = record.get("job")
            matched = None
            if job_name:
                if job_name not in runner_cache:
                    runner_cache[job_name] = _runner_ledger_entries(job_name, contract)
                if runner_cache[job_name]:
                    matched = _match_run(record, runner_cache[job_name])
            if matched is None:
                job_id = job_ids.get(job_name)
                if not job_id:
                    continue
                if job_id not in run_cache:
                    runs_result = openclaw.read_runs(job_id, "sqlite")
                    if runs_result.source != "sqlite":
                        raise OSError("cron runs SQLite unavailable")
                    run_cache[job_id] = runs_result.entries
                matched = _match_run(record, run_cache[job_id])
            if not matched:
                continue
            entry, run_at = matched
            raw = {
                "status": entry.get("status") or "unknown",
                "run_at_ms": int(run_at),
                "finished_at_ms": entry.get("ts"),
                "run_id": entry.get("runId"),
                # The ledger is published. Keep the failure signal without copying
                # provider/tool error text that may contain private paths or inputs.
                "error_present": bool(entry.get("error")),
            }
            if entry.get("source") == "runner_ledger":
                raw["source"] = "runner_ledger"
            if record.get("raw_execution") != raw:
                record["raw_execution"] = raw
                changed = True
        if changed:
            ledger["updated_at"] = _now().isoformat()
            with _locked():
                # Stage writers may have added records during reconciliation.
                latest = load_ledger()
                by_key = {
                    (record.get("job"), record.get("slot")): record
                    for record in ledger.get("records", [])
                }
                for record in latest.get("records", []):
                    key = (record.get("job"), record.get("slot"))
                    if key in by_key:
                        record["raw_execution"] = by_key[key].get(
                            "raw_execution", {"status": "unknown"}
                        )
                latest["updated_at"] = ledger["updated_at"]
                _atomic_write(local_path(), latest)
        return changed
    except Exception as exc:
        # Broad for the reason above, and counted for this one: skipping leaves
        # `raw_execution.status` at "unknown", and the false-red
        # detector in `publish.outcomes` requires status == "error" — so a
        # silent skip here does not degrade that detector, it disables it. That
        # is the single most important thing in this module to be able to see
        # having failed.
        note_degradation(None, "raw_execution_reconcile_skipped",
                         f"{type(exc).__name__}: {exc}; raw_execution stays "
                         f"unknown and false-red detection cannot fire for "
                         f"those slots")
        return False


# ── Delivery-receipt reconciliation ──────────────────────────────────────────
# The postflights record their terminal stages at the very end of main(), after
# send + commit + dashboard + data-plane publish. On 2026-08-19 the 港股午后快报
# slot was SIGTERM'd by the model's 60s `exec` timeout 35s *after* the WeChat
# send had already landed, so the ledger kept claiming `pending` for a report
# the user had received. Recording earlier (see report_postflight) narrows that
# window; it cannot close it, and it does nothing for slots already stuck.
#
# The senders leave a durable receipt at send time. That receipt — not the
# process exit — is what actually proves delivery, so the ledger reconciles
# against it. Absent a receipt this must leave the record alone: `pending` is
# the honest answer when nothing proves otherwise.


def _receipt_delivered(payload):
    """A receipt proves delivery when either channel reports a real send."""
    return delivery_receipts.delivered(payload)


def record_primary_delivery(job_name, *, slot, wechat_ok, telegram_ok, dry_run=False,
                            failed_status="failed", wechat_detail=None, **details):
    """File a slot's delivery verdict — the one writer every postflight uses.

    The brief and report postflights each built this stage by hand, with the same
    fields in a different order and only one of them keeping WeChat's failure
    text (#771 made that text the thing worth counting). `failed_status` is the
    word for "nothing went out": `not_required` when the product itself failed
    closed and there was nothing to send.
    """
    wechat_ok, telegram_ok = bool(wechat_ok), bool(telegram_ok)
    if not wechat_ok and wechat_detail:
        details["wechat_detail"] = str(wechat_detail)[-200:]
    return record_stage(
        job_name,
        "primary_delivery",
        "success" if (wechat_ok or telegram_ok) else failed_status,
        slot=slot,
        dry_run=dry_run,
        channel=delivery_channel(wechat_ok, telegram_ok),
        wechat_ok=wechat_ok,
        telegram_ok=telegram_ok,
        **details,
    )


def _receipt_claims(path):
    """Yield (job, slot_date_or_none, slot_or_none, receipt) for one receipt."""
    payload = delivery_receipts.read_receipt(path)
    if payload is None:
        return None
    parsed = delivery_receipts.parse_receipt_name(path.name)
    if parsed is None:
        return None
    kind, parts = parsed
    # The whole receipt travels, not a pre-computed verdict: the caller needs
    # the per-channel flags too (#968), and `_receipt_delivered` is applied at
    # the point of use.
    if kind == "report":
        try:
            job = job_for(payload.get("market"), payload.get("phase"))
        except ValueError:
            return None
        # report-sent-{market}-{phase}-{YYYY-MM-DD}.json
        return job, parts[-3:], None, payload
    if kind == "intraday":
        # The intraday receipt names its own job and slot, so it needs no parsing.
        job, slot = payload.get("job"), payload.get("slot")
        if not job or not slot:
            return None
        return job, None, slot, payload
    if kind == "brief":
        return (
            job_for(brief=True),
            parts,
            None,
            payload,
        )
    return None


def reconcile_delivery_receipts():
    """Fill in `primary_delivery` for slots whose sender died before recording it.

    Only ever fills an `unknown` stage, and only for a record that already
    exists: a receipt is evidence about a slot the ledger is tracking, not
    licence to invent slots. An existing verdict is never overwritten — a
    watchdog or a later run knows more than a receipt file does.
    """
    try:
        if not tmp_dir().is_dir():
            return 0
        claims = {}
        for path in sorted(tmp_dir().glob("*-sent-*.json")):
            parsed = _receipt_claims(path)
            if not parsed:
                continue
            job, date_parts, slot, receipt = parsed
            claims[(job, slot, tuple(date_parts) if date_parts else None)] = receipt
        if not claims:
            return 0
        filled = 0
        with _locked():
            ledger = load_ledger()
            for record in ledger.get("records", []):
                stage = record.get("stages", {}).get("primary_delivery", {})
                if stage.get("status") != "unknown":
                    continue
                job, slot = record.get("job"), record.get("slot")
                receipt = claims.get((job, slot, None))
                if receipt is None:
                    receipt = claims.get(
                        (job, None, tuple(str(slot)[:10].split("-")))
                    )
                if receipt is None:
                    continue
                if receipt.get("delivery_state") == "no_change":
                    # The quiet marker proves an intentional silence, not a
                    # send that failed; its null channel flags must not be
                    # filed as `failed` when the heartbeat bridge missed it.
                    record["stages"]["primary_delivery"] = _stage(
                        "not_required", at=_now().isoformat(),
                        reason="healthy semantic no_change",
                        source="delivery_receipt",
                    )
                    record["final_product"] = _derive_final(record)
                    filled += 1
                    continue
                delivered = _receipt_delivered(receipt)
                # The receipt carries the per-channel facts (#771): write them
                # through instead of the old constant "wechat_or_telegram",
                # which made every reconciled slot invisible to the
                # wechat-dropped / telegram-covered count.
                wechat_ok, telegram_ok = delivery_receipts.channels(receipt)
                record["stages"]["primary_delivery"] = _stage(
                    "success" if delivered else "failed",
                    at=_now().isoformat(),
                    channel=delivery_channel(wechat_ok, telegram_ok),
                    wechat_ok=wechat_ok,
                    telegram_ok=telegram_ok,
                    source="delivery_receipt",
                )
                record["final_product"] = _derive_final(record)
                filled += 1
            if filled:
                ledger["updated_at"] = _now().isoformat()
                _atomic_write(local_path(), ledger)
        return filled
    except Exception as exc:
        note_degradation(None, "delivery_reconcile_skipped",
                         f"{type(exc).__name__}: {exc}; terminal delivery "
                         f"stays unknown for any slot whose receipt this pass "
                         f"would have read")
        return 0


def summarize(*, reconcile=False, hours=36):
    """Reconcile, then fold this desk's ledger with the portable arithmetic.

    The fold lives in `clawock.publish.outcomes` because the dashboard has to
    perform the identical one over the published copy; two implementations of
    "what does the card count" would drift the moment either side changed.
    """
    if reconcile:
        reconcile_raw_execution()
        reconcile_delivery_receipts()
    return summarize_records(load_ledger().get("records", []),
                             hours=hours, now=_now())


def publish():
    # Reject corruption before reconciliation can attempt any local writes.
    _read_path(local_path(), strict=True)
    reconcile_raw_execution()
    reconcile_delivery_receipts()
    with _locked():
        _read_path(local_path(), strict=True)
        ledger = without_host_paths_in_json(load_ledger())
        for record in ledger.get('records', []):
            stages = record.get('stages') or {}
            required = ('preflight', 'llm', 'postflight', 'primary_delivery', 'watchdog_delivery')
            if all(isinstance(stages.get(key), dict) and 'status' in stages[key] for key in required):
                record['final_product'] = _derive_final(record)
        before = public_path().read_text() if public_path().exists() else None
        payload = json.dumps(ledger, ensure_ascii=False, indent=2) + "\n"
        if before == payload:
            return False
        _atomic_write(public_path(), ledger)
        return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    if args.publish:
        print(json.dumps({"published": publish(), "path": str(public_path())}))
    else:
        print(json.dumps(summarize(reconcile=True), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
