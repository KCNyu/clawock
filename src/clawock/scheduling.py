#!/usr/bin/env python3
"""Shared cron contract helpers: seasonal schedules, payloads, and watchdogs."""
from __future__ import annotations

import json
import os
import re
import shlex
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from clawock.sessions import ET, HKT as HKT
from clawock.config.profiles import ENV_VAR as PROFILE_ENV_VAR
from clawock.config.profiles import load_profile
from clawock.workspace import workspace_root
from clawock.run_budgets import POST_DELIVERY_BUDGET_SECONDS, pre_delivery_reserve_seconds

#: The pre-open brief's own firing time, as printed on every artifact kcn reads
#: (the markdown title, the WeChat/Telegram card, the watchdog's fallback card).
#: It is the time the *cron* fires — not a market event — so it moves whenever
#: the schedule moves, and a stale copy is a label that quietly lies about when
#: the work happened. #1278 moved the slot 08:00 -> 08:03 and left every printed
#: label three minutes in the past; `test_the_printed_brief_time_follows_the_cron
#: _contract` now fails if the contract and this constant disagree, so the next
#: schedule change cannot leave the labels behind.
#:
#: A constant rather than a contract read on purpose: rendering a delivered
#: artifact must not depend on a file being present.
BRIEF_JOB_NAME = '盘前深度简报'
BRIEF_SLOT_HKT = '08:03'


def latest_brief_bar_refresh(at: datetime | None = None) -> datetime:
    """Latest due daily-bar writer slot, with 20 minutes for preflight to finish.

    The brief runs on weekdays when either market trades. Bars are fetched at
    that slot, not at the following exchange close. Never use fetched_at as
    the reference: a stopped writer would then remain fresh forever.
    """
    from clawock.sessions import brief_closed_reasons

    cutoff = (at or datetime.now(HKT)).astimezone(HKT) - timedelta(minutes=20)
    hour, minute = map(int, BRIEF_SLOT_HKT.split(':'))
    for days_back in range(21):
        day = cutoff.date() - timedelta(days=days_back)
        candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=HKT)
        if (candidate <= cutoff and day.weekday() < 5
                and not all(brief_closed_reasons(day))):
            return candidate
    raise ValueError('no brief bar refresh slot in the last three weeks')


TEMPLATE_TOKEN = re.compile(r"\{\{([a-z][a-z0-9_]*)\}\}")
#: `{{include:<name>.md}}` on a line of its own pulls a sibling fragment into a
#: payload template. A rule several cron jobs must all obey has one text and is
#: rendered into each live payload, instead of one hand-kept copy per template
#: (the exec exit-code rule had four, and they had drifted apart — #2819).
TEMPLATE_INCLUDE = re.compile(r"^\{\{include:(_[a-z0-9-]+\.md)\}\}$", re.MULTILINE)


class ScheduleContract(dict):
    """Validated schedule data carrying its resource workspace."""

    def __init__(self, value: dict, *, workspace: Path):
        super().__init__(value)
        self.workspace = workspace.expanduser().resolve()


def _contract_path(path: str | Path | None, workspace: str | Path | None,
                   profile: str | Path | None) -> tuple[Path, Path]:
    """(contract_path, workspace_root) for one `load_contract` call.

    The last fallback is deliberately NOT `Path.cwd()`. `workspace_root`'s
    contract is "unset behaves exactly like the 42 `parents[2]` sites", i.e. the
    workspace the importing module physically sits in; passing the process's
    current directory instead makes every bare `load_contract()` resolve against
    wherever its caller happened to be started.

    That is not hypothetical: cron starts `ops/host/sync_us_cron_dst.py` with a
    bare interpreter and cwd `/root`, so from 2026-08-14 the DST synchroniser
    went looking for `/root/config/cron-schedules.json` and died on every single
    run for eight days (#775). The other cron lines survived only because the
    `/root/.local/bin` launcher exports `CLAWOCK_WORKSPACE`, and an env override
    outranks the fallback — so the bug hid everywhere except the one line that
    does not use the launcher.

    Precedence is unchanged: an explicit `path`, then `CLAWOCK_WORKSPACE`,
    then an explicit `workspace=`, then the module's own tree. Only the last
    step moves — from "wherever this process was started" to "where this code
    lives", which is the one of the two that cannot be changed by a caller's
    accident.
    """
    if path is not None:
        resolved = Path(path).expanduser().resolve()
        root = Path(workspace).expanduser().resolve() if workspace else resolved.parent.parent
        return resolved, root
    root = workspace_root(workspace)
    if profile is not None or os.environ.get(PROFILE_ENV_VAR):
        selected = load_profile(root, profile)
        return selected.resource_path("schedule_contract"), root
    return root / "config" / "cron-schedules.json", root


_CHAIN_FIELDS = ("model", "fallbacks", "model_candidates", "thinking")


def resolve_model_chains(profiles: dict, root: Path) -> None:
    """A profile names a chain in config/models.toml instead of listing models.

    The registry owns model ids, rotations and the scenario's thinking level,
    so the contract never carries a second copy of them. Resolved in place,
    every reader of a loaded contract sees concrete `model`/`fallbacks`/
    `model_candidates`/`thinking` exactly as before.
    """
    chained = {name: p for name, p in profiles.items() if p.get("chain")}
    if not chained:
        return
    from clawock.model_registry import load as load_models
    # The workspace's registry; a workspace without one (a fixture, a
    # profile tree) uses the registry shipped with this code.
    own = Path(root) / "config" / "models.toml"
    registry = load_models(own if own.exists()
                           else Path(__file__).resolve().parents[2] / "config" / "models.toml")
    for name, profile in chained.items():
        doubled = [field for field in _CHAIN_FIELDS if field in profile]
        if doubled:
            raise ValueError(f"{name}: {doubled} come from chain {profile['chain']!r}; "
                             "set them in config/models.toml")
        profile.update(registry.chain(profile["chain"]))


def load_contract(path: str | Path | None = None, *, workspace: str | Path | None = None,
                  profile: str | Path | None = None) -> ScheduleContract:
    contract_path, root = _contract_path(path, workspace, profile)
    if not contract_path.exists():
        # A bare FileNotFoundError names the file it wanted and nothing about
        # why it wanted *that* one, which is what made #775 read like a missing
        # file rather than a misresolved workspace. Say which root was chosen
        # and how to choose another: the reader has to be able to tell "wait for
        # it to come back" apart from "you have to change a setting".
        raise FileNotFoundError(
            f"cron contract not found: {contract_path} "
            f"(workspace resolved to {root}; set CLAWOCK_WORKSPACE, "
            f"pass workspace=, or pass an explicit contract path)")
    data = ScheduleContract(json.loads(contract_path.read_text()), workspace=root)
    if data.get("schema_version") != 2:
        raise ValueError("cron contract schema_version must be 2")
    jobs = data.get("jobs")
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("cron contract jobs must be a non-empty list")
    names = [j.get("name") for j in jobs]
    if len(names) != len(set(names)) or any(not n for n in names):
        raise ValueError("cron contract job names must be non-empty and unique")
    profiles = data.get("payload_profiles") or {}
    resolve_model_chains(profiles, root)
    for profile_name, profile in profiles.items():
        candidates = profile.get("model_candidates")
        if candidates and (
            not isinstance(candidates, list)
            or len(candidates) != len(set(candidates))
            or any(not model for model in candidates)
        ):
            raise ValueError(f"{profile_name}: model_candidates must be unique models")
        fallbacks = profile.get("fallbacks")
        if fallbacks is not None and (
            not isinstance(fallbacks, list)
            or len(fallbacks) != len(set(fallbacks))
            or any(not isinstance(model, str) or not model for model in fallbacks)
        ):
            raise ValueError(f"{profile_name}: fallbacks must be unique models")
        if fallbacks is not None:
            rotation = [profile.get("model"), *fallbacks]
            if any(not model for model in rotation):
                raise ValueError(
                    f"{profile_name}: model is required when fallbacks are declared"
                )
            if len(rotation) != len(set(rotation)):
                raise ValueError(f"{profile_name}: model rotation contains duplicates")
            if candidates and rotation != candidates[:len(rotation)]:
                raise ValueError(
                    f"{profile_name}: configured rotation must be a fixed prefix "
                    f"of model_candidates"
                )
        tools_allow = profile.get("tools_allow")
        if tools_allow is not None and (
            not isinstance(tools_allow, list)
            or not tools_allow
            or len(tools_allow) != len(set(tools_allow))
            or any(not isinstance(tool, str) or not tool for tool in tools_allow)
        ):
            raise ValueError(
                f"{profile_name}: tools_allow must be non-empty unique tool names"
            )
        template = profile.get("message_template")
        if template is not None and (
            not isinstance(template, str)
            or not template.startswith("config/cron-payloads/")
            or not template.endswith(".md")
        ):
            raise ValueError(
                f"{profile_name}: message_template must be a config/cron-payloads/*.md path"
            )
        if profile.get("payload_kind") == "command":
            command = profile.get("command")
            if not isinstance(command, str) or not command.strip():
                raise ValueError(f"{profile_name}: command payload requires a command")
    for job in jobs:
        if bool(job.get("schedule")) == bool(job.get("seasonal_schedules")):
            raise ValueError(f"{job['name']}: define exactly one schedule source")
        seasonal = job.get("seasonal_schedules")
        if seasonal and set(seasonal) != {"daylight", "standard"}:
            raise ValueError(f"{job['name']}: seasonal schedules require daylight+standard")
        if job.get("payload_profile") not in profiles:
            raise ValueError(f"{job['name']}: unknown payload profile")
        render_payload_message(data, job)
        watchdogs = [job.get("watchdog"), *(job.get("extra_watchdogs") or [])]
        for watchdog in watchdogs:
            if not watchdog:
                continue
            if bool(watchdog.get("schedule")) == bool(watchdog.get("seasonal_schedules")):
                raise ValueError(f"{job['name']}: watchdog needs exactly one schedule source")
            if not isinstance(watchdog.get("command"), str) or not watchdog["command"]:
                raise ValueError(f"{job['name']}: watchdog command missing")
        timeout = profiles[job["payload_profile"]].get("timeout_seconds")
        if timeout is not None:
            if job['payload_profile'] in {'brief', 'report', 'intraday'}:
                minimum = POST_DELIVERY_BUDGET_SECONDS + pre_delivery_reserve_seconds(job["payload_profile"])
                if int(timeout) <= minimum:
                    raise ValueError(
                        f"{job['name']}: timeout_seconds {timeout} must exceed "
                        f"post-delivery budget + pre-delivery reserve ({minimum}s)")
            _check_watchdogs_clear_timeout(
                job, [w for w in watchdogs if w], timeout)
    sync = data.get("dst_sync") or {}
    if not sync.get("schedule") or not isinstance(sync.get("command"), str):
        raise ValueError("dst_sync schedule and command are required")
    for pipeline in EXECUTION_PIPELINES:
        _validate_report_execution(data, root, pipeline)
    return data


EXECUTION_PIPELINES = ("report", "intraday", "brief")


def execution_for_job(contract: dict, job: dict) -> dict | None:
    """Resolve by job identity, including slots sharing a market and phase."""
    for pipeline in EXECUTION_PIPELINES:
        spec = contract.get(f"{pipeline}_execution") or {}
        for key, slot in spec.get("slots", {}).items():
            if slot["job"] == job["name"]:
                return dict(_execution_profile(spec, key), pipeline=pipeline)
    return None


def _validate_report_execution(contract: dict, root: Path, pipeline="report") -> None:
    """Validate optional declarative `report_execution` manifest when present."""
    spec = contract.get(f"{pipeline}_execution")
    if spec is None:
        return
    if not isinstance(spec, dict):
        raise ValueError("report_execution must be an object")
    profiles = spec.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        raise ValueError("report_execution.profiles must be a non-empty object")
    resolve_model_chains(profiles, root)
    for pname, prof in profiles.items():
        if not isinstance(prof, dict):
            raise ValueError(f"report_execution.profiles.{pname} must be an object")
        if not isinstance(prof.get("writer"), str) or not prof["writer"].strip():
            raise ValueError(f"report_execution.profiles.{pname}.writer is required")
        if not isinstance(prof.get("model"), str) or not prof["model"].strip():
            raise ValueError(f"report_execution.profiles.{pname}.model is required")
        mode = prof.get("authoring_mode")
        if mode is not None and mode not in {"strict", "narrative"}:
            raise ValueError(f"report_execution.profiles.{pname}.authoring_mode invalid: {mode!r}")
        rpol = prof.get("research_policy")
        if rpol is not None and rpol not in {"always", "anomaly_only", "none"}:
            raise ValueError(f"report_execution.profiles.{pname}.research_policy invalid: {rpol!r}")
        research = prof.get("research")
        if research is not None and research not in {"mcode", "none", "fake"}:
            raise ValueError(f"report_execution.profiles.{pname}.research invalid: {research!r}")
        fpol = prof.get("fallback_policy")
        if fpol is not None and (not isinstance(fpol, str) or not fpol.strip()):
            raise ValueError(f"report_execution.profiles.{pname}.fallback_policy invalid: {fpol!r}")
        call_timeout = prof.get("call_timeout")
        if call_timeout is not None and (
            isinstance(call_timeout, bool)
            or not isinstance(call_timeout, int)
            or call_timeout <= 0
        ):
            raise ValueError(f"report_execution.profiles.{pname}.call_timeout must be a positive int: {call_timeout!r}")
    default_profile = spec.get("default_profile")
    if not isinstance(default_profile, str) or default_profile not in profiles:
        raise ValueError(f"report_execution.default_profile unknown: {default_profile!r}")
    slots = spec.get("slots")
    if not isinstance(slots, dict) or not slots:
        raise ValueError("report_execution.slots must be a non-empty object")
    jobs_by_name = {j["name"]: j for j in contract.get("jobs", [])}
    for slot_id, slot_cfg in slots.items():
        if not isinstance(slot_cfg, dict):
            raise ValueError(f"report_execution.slots.{slot_id} must be an object")
        job_name = slot_cfg.get("job")
        if job_name not in jobs_by_name:
            raise ValueError(f"report_execution.slots.{slot_id}: unknown job {job_name!r}")
        job = jobs_by_name[job_name]
        expected_slot = f"{job.get('market')}-{job.get('phase')}"
        if pipeline != "report":
            if job.get("payload_profile") != pipeline or not slot_cfg.get("ledger"):
                raise ValueError(f"{pipeline} slot {slot_id}: invalid job or missing ledger")
            if sum(row.get("job") == job_name for row in slots.values()) != 1:
                raise ValueError(f"duplicate slot for {job_name}")
        elif slot_id != expected_slot:
            raise ValueError(
                f"report_execution.slots.{slot_id}: job {job_name!r} maps to {expected_slot!r}"
            )
        prof_name = slot_cfg.get("profile") or default_profile
        if prof_name not in profiles:
            raise ValueError(
                f"report_execution.slots.{slot_id}: unknown profile {prof_name!r}"
            )
        runner = slot_cfg.get("runner")
        if runner not in {"host", "openclaw"}:
            raise ValueError(
                f"report_execution.slots.{slot_id}: runner must be 'host' or 'openclaw', got {runner!r}"
            )
        trigger = host_trigger(job)
        is_host = trigger is not None
        if (runner == "host") != is_host:
            raise ValueError(
                f"report_execution.slots.{slot_id}: runner={runner!r} disagrees with "
                f"job {job_name!r} trigger.by={'host' if is_host else 'openclaw'!r}"
            )
        slot_ledger = slot_cfg.get("ledger")
        if is_host and slot_ledger:
            cmd = str(trigger.get("command") or "")
            try:
                tokens = shlex.split(cmd)
            except ValueError:
                tokens = cmd.split()
            cmd_ledger = next(
                (tokens[idx + 1] for idx in range(len(tokens) - 1) if tokens[idx] == "--ledger"),
                None,
            )
            if cmd_ledger and cmd_ledger != str(slot_ledger):
                raise ValueError(
                    f"report_execution.slots.{slot_id}: ledger {slot_ledger!r} disagrees with "
                    f"job {job_name!r} trigger command --ledger {cmd_ledger!r}"
                )


def report_execution_for_slot(contract: dict, market: str, phase: str) -> dict | None:
    """Resolve the merged declarative execution profile for one Mode 6 report slot."""
    spec = contract.get("report_execution")
    if not isinstance(spec, dict):
        return None
    return _execution_profile(spec, f"{market}-{phase}")


def _execution_profile(spec, slot_id):
    slots = spec.get("slots") or {}
    slot_cfg = slots.get(slot_id)
    if not isinstance(slot_cfg, dict):
        return None
    profiles = spec.get("profiles") or {}
    prof_name = slot_cfg.get("profile") or spec.get("default_profile")
    base = dict(profiles.get(prof_name) or {})
    overrides = slot_cfg.get("overrides") or {}
    if isinstance(overrides, dict):
        base.update(overrides)
    base["slot_id"] = slot_id
    base["profile_name"] = prof_name
    base["runner"] = slot_cfg.get("runner")
    if slot_cfg.get("ledger"):
        base["ledger"] = slot_cfg["ledger"]
    return base


def _daily_utc_minutes(schedule: dict, label: str) -> list[int]:
    """Minutes after UTC midnight at which a `M[,M] H[-H][,H] * * <dow>` schedule fires."""
    parts = str(schedule.get("expr") or "").split()
    fields = parts[:2] if len(parts) == 5 else []
    if len(fields) != 2 or not all(re.fullmatch(r"\d+(-\d+)?(,\d+(-\d+)?)*", f) for f in fields):
        raise ValueError(
            f"{label}: a job whose payload profile pins timeout_seconds needs "
            f"explicit minute/hour lists, got {schedule.get('expr')!r}")

    def expand(field: str) -> list[int]:
        out = []
        for tok in field.split(","):
            lo, _, hi = tok.partition("-")
            out.extend(range(int(lo), int(hi or lo) + 1))
        return out

    offset = datetime.now(ZoneInfo(schedule.get("tz") or "UTC")).utcoffset()
    shift = int(offset.total_seconds() // 60)
    return sorted((h * 60 + m - shift) % 1440
                  for h in expand(fields[1]) for m in expand(fields[0]))


#: How long each watchdog holds a slot whose attempt is still in flight before
#: it judges anyway (#988, #1532). Its verdict lands at fire time + this budget,
#: so that — not the fire time — is what has to clear the run's timeout. Keyed
#: by the entry point the watchdog command runs; the tests pin each value to the
#: watchdog module's own INFLIGHT_WAIT_S. A watchdog not listed here judges at
#: the minute it fires.
WATCHDOG_INFLIGHT_WAIT_S = {
    "clawock-report-watchdog": 600,
    "clawock-intraday-watchdog": 600,
}


#: A watchdog is a same-day backstop. Schedules are compared in UTC minutes, so
#: a pass on the far side of UTC midnight is still "after"; one more than half a
#: day away is the next day's pass and does not cover this run.
WATCHDOG_MAX_GAP_MINUTES = 720


def watchdog_inflight_wait_s(watchdog: dict) -> int:
    command = str(watchdog.get("command") or "")
    for entry_point, wait_s in WATCHDOG_INFLIGHT_WAIT_S.items():
        if re.search(rf"(^|/){re.escape(entry_point)}(\s|$)", command):
            return wait_s
    return 0


def _check_watchdogs_clear_timeout(job: dict, watchdogs: list, timeout) -> None:
    """Every watchdog of a timed job judges after the run's timeout boundary.

    `timeout_seconds` and the watchdog times are two values in this file; this
    is what keeps them from drifting apart. A watchdog that judges while the run
    can still be legitimately in flight judges a slow run as a missing one
    (#1605) — and the 09:05 miss detector, which dispatches the off-host
    fallback, is as bound by it as the primary pass (#1638). Raising the
    timeout past a watchdog therefore fails the contract load until the
    schedule is moved too (#1625).

    A job can fire several times a day (盘中盯盘 every 30 minutes); each fire is
    paired with the watchdog's next fire after it. A watchdog that waits out an
    in-flight attempt judges at its fire time plus that wait (#1784).
    """
    # Every season the contract declares, not the one in force today: checked
    # through `effective_schedule()` alone, the other season's watchdog times
    # were never judged until the clocks changed and they went live (#2351).
    for watchdog in watchdogs:
        wait_min = watchdog_inflight_wait_s(watchdog) / 60
        seasons = sorted({*(job.get("seasonal_schedules") or {}),
                          *(watchdog.get("seasonal_schedules") or {})}) or [None]
        for season in seasons:
            label = f" ({season})" if season else ""
            starts = _daily_utc_minutes(
                _season_schedule(job, season), f"{job['name']}{label}")
            fires = _daily_utc_minutes(
                _season_schedule(watchdog, season), f"{job['name']} watchdog{label}")
            for start in starts:
                # A watchdog in the job's own minute fires with it: 0 minutes
                # later, not a day later (`or 1440` read it as tomorrow, #2592).
                after = min((f - start) % 1440 for f in fires)
                if after + wait_min <= int(timeout) / 60:
                    raise ValueError(
                        f"{job['name']}{label}: watchdog "
                        f"{watchdog.get('command', '')[:60]!r} judges at or before "
                        f"the run's {int(timeout)}s timeout boundary")
                if after > WATCHDOG_MAX_GAP_MINUTES:
                    # The modulo wraps a watchdog that only fires BEFORE the job
                    # into "tomorrow": that pass judged before the run began, so
                    # this slot has no backstop at all.
                    raise ValueError(
                        f"{job['name']}{label}: watchdog "
                        f"{watchdog.get('command', '')[:60]!r} next fires {after} "
                        f"minutes after the run starts; the slot has no backstop")


def _season_schedule(item: dict, season: str | None) -> dict:
    """`item`'s schedule in `season`; an item without seasons has one schedule."""
    seasonal = item.get("seasonal_schedules")
    if not seasonal:
        return effective_schedule(item)
    if season not in seasonal:
        raise ValueError(f"missing {season} seasonal schedule")
    return seasonal[season]


# Expanding a cron expression into the slots it fires on a given day has exactly
# one implementation on purpose: the health check asks "did these slots happen"
# and the dashboard panel asks "what should have happened today". Two expanders
# would let those answers drift apart while both looked right.
def expand_cron_field(field, lo, hi):
    """Expand lists, ranges and steps within the bounds of one cron field."""
    values = set()
    for token in field.split(','):
        value, slash, raw_step = token.strip().partition('/')
        step = int(raw_step) if slash else 1
        if value == '*':
            first, last = lo, hi
        elif '-' in value:
            first, last = map(int, value.split('-', 1))
        else:
            first = int(value)
            last = hi if slash else first
        values.update(range(first, last + 1, step))
    return sorted(values)


def parse_cron_slots(expr, tz_name, target_date_utc):
    """Given cron expr like `*/30 10-11,14-15 * * 1-5` + tz, return list of
    HH:MM strings that should fire on `target_date_utc` (UTC datetime).

    Handles minute (*/N or list), hour (range,list), day-of-month, month and
    DOW. Day-of-month and month are real constraints: a quarterly expression
    must not expand to a slot every day (#3415).
    """
    parts = expr.split()
    if len(parts) < 5:
        return []
    m_field, h_field, dom_field, mo_field, dow_field = parts[:5]

    mins = expand_cron_field(m_field, 0, 59)
    hours = expand_cron_field(h_field, 0, 23)
    days = set(expand_cron_field(dom_field, 1, 31))
    months = set(expand_cron_field(mo_field, 1, 12))
    dows = set(expand_cron_field(dow_field, 0, 7))
    # 0 and 7 both = Sunday in cron
    if 7 in dows:
        dows.discard(7); dows.add(0)

    # Get target date in target tz
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc
    target_local = target_date_utc.astimezone(tz)
    # cron DOW: 0=Sun, 1=Mon, ..., 6=Sat
    py_weekday = target_local.weekday()  # 0=Mon
    cron_dow = (py_weekday + 1) % 7      # convert: Mon→1 ... Sun→0
    on_dom = target_local.day in days
    on_dow = cron_dow in dows
    if dom_field == '*' or dow_field == '*':
        matches_day = on_dom and on_dow
    else:
        matches_day = on_dom or on_dow
    if not matches_day or target_local.month not in months:
        return []

    return [f"{h:02d}:{m:02d}" for h in hours for m in mins]


def before_first_intraday_run(market, now):
    # Resolve the regular job on the session date even after HKT midnight.
    try:
        contract = load_contract()
        name = contract["intraday_execution"]["slots"][f"{market}-intraday"]["job"]
        job = next(j for j in contract["jobs"] if j["name"] == name and j.get("enabled"))
        schedule = effective_schedule(job, now)
        zone = ZoneInfo(schedule["tz"])
        session_zone = ET if market == "us" else HKT
        day = now.astimezone(session_zone).date()
        anchor = datetime(day.year, day.month, day.day, 12, tzinfo=session_zone)
        runs = []
        for offset in (-1, 0, 1):
            local = anchor.astimezone(zone) + timedelta(days=offset)
            for clock in parse_cron_slots(schedule["expr"], schedule["tz"], local):
                run = datetime.fromisoformat(f"{local.date()}T{clock}").replace(tzinfo=zone)
                if run.astimezone(session_zone).date() == day:
                    runs.append(run)
        return bool(runs) and now < min(runs)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, StopIteration):
        return False


def us_season(at: datetime | None = None) -> str:
    """Return daylight/standard using the actual New York UTC offset."""
    at = at or datetime.now(timezone.utc)
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    local = at.astimezone(ET)
    return "daylight" if local.dst() and local.dst() != timedelta(0) else "standard"


def next_us_dst_transition(at: datetime | None = None) -> datetime | None:
    """Find the next ET offset transition, to hour precision, within 370 days."""
    at = at or datetime.now(timezone.utc)
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    base = at.astimezone(ET).utcoffset()
    for hours in range(1, 370 * 24 + 1):
        probe = at + timedelta(hours=hours)
        if probe.astimezone(ET).utcoffset() != base:
            return probe
    return None


def effective_schedule(item: dict, at: datetime | None = None) -> dict:
    seasonal = item.get("seasonal_schedules")
    if seasonal:
        season = us_season(at)
        if season not in seasonal:
            raise ValueError(f"missing {season} seasonal schedule")
        return seasonal[season]
    schedule = item.get("schedule")
    if not schedule:
        raise ValueError("missing schedule")
    return schedule


#: Offsets the host crontab can express a job's schedule in: the host runs in
#: Asia/Shanghai (+0800), which Hong Kong shares all year.
HOST_TRIGGER_TZ = frozenset({"Asia/Shanghai", "Asia/Hong_Kong"})


def host_trigger(job: dict) -> dict | None:
    """The job's host-crontab trigger, or None when OpenClaw's scheduler fires it."""
    trigger = job.get("trigger") or {}
    return trigger if trigger.get("by") == "host" else None


def runtime_enabled(job: dict) -> bool:
    """Whether OpenClaw's own scheduler should fire this job.

    A host-triggered job is disabled in OpenClaw on purpose — the host crontab
    queues it with `openclaw cron run` (`clawock.automation.cron_trigger`) — so
    the contract's `enabled` means "this job runs", and this is the flag the
    runtime must carry.
    """
    return bool(job.get("enabled", True)) and host_trigger(job) is None


def schedule_tuple(item: dict, at: datetime | None = None) -> tuple:
    schedule = effective_schedule(item, at)
    return schedule.get("expr"), schedule.get("tz"), runtime_enabled(item)


def _format_required(text: str, variables: dict) -> str:
    try:
        return text.format(**variables)
    except KeyError as exc:
        raise ValueError(f"missing payload variable {exc.args[0]!r}") from exc


def render_payload_message(contract: dict, expected_job: dict) -> str | None:
    """Render the exact reviewed message for one tracked agent job."""
    profile_name = expected_job.get("payload_profile")
    profile = (contract.get("payload_profiles") or {}).get(profile_name) or {}
    exact = profile.get("exact_message")
    template_path = profile.get("message_template")
    if exact is not None and template_path is not None:
        raise ValueError(f"{profile_name}: use exact_message or message_template, not both")
    if exact is not None:
        return str(exact).strip()
    if template_path is None:
        return None

    workspace = getattr(contract, "workspace", workspace_root())
    path = (workspace / template_path).resolve()
    try:
        path.relative_to(workspace.resolve())
    except ValueError as exc:
        raise ValueError(f"{profile_name}: message template escapes workspace") from exc
    def include(match):
        try:
            return (path.parent / match.group(1)).read_text().rstrip("\n")
        except OSError as exc:
            raise ValueError(
                f"{profile_name}: cannot read template fragment: {exc}") from exc

    try:
        template = path.read_text().rstrip("\n")
    except OSError as exc:
        raise ValueError(f"{profile_name}: cannot read message template: {exc}") from exc
    template = TEMPLATE_INCLUDE.sub(include, template)
    if "{{include:" in template:
        raise ValueError(f"{profile_name}: malformed or nested template include")

    variables = expected_job.get("payload_vars") or {}
    tokens = set(TEMPLATE_TOKEN.findall(template))
    missing = sorted(tokens - set(variables))
    unused = sorted(set(variables) - tokens)
    if missing:
        raise ValueError(
            f"{expected_job['name']}: missing template variables {missing!r}"
        )
    if unused:
        raise ValueError(
            f"{expected_job['name']}: unused template variables {unused!r}"
        )
    return TEMPLATE_TOKEN.sub(lambda match: str(variables[match.group(1)]), template)


def payload_command(payload: dict) -> str | None:
    """The shell string of a command payload, in either runtime shape.

    `openclaw cron add --command` stores `argv: ["sh", "-lc", <shell>]`; older
    rows and tests carry `command`. Both are the same declaration.
    """
    command = payload.get("command")
    if isinstance(command, str):
        return command
    argv = payload.get("argv")
    if (isinstance(argv, list) and len(argv) == 3
            and argv[0] == "sh" and argv[1] == "-lc" and isinstance(argv[2], str)):
        return argv[2]
    return None


def payload_errors(contract: dict, expected_job: dict, live_job: dict) -> list[str]:
    profile_name = expected_job.get("payload_profile")
    profiles = contract.get("payload_profiles") or {}
    profile = profiles.get(profile_name)
    if not profile:
        return [f"unknown payload profile {profile_name!r}"]
    payload = live_job.get("payload") or {}
    delivery = live_job.get("delivery") or {}
    message = payload.get("message") or ""
    errors = []
    fields = {
        "kind": profile.get("payload_kind"),
        "model": profile.get("model"),
        "thinking": profile.get("thinking"),
    }
    candidates = profile.get("model_candidates")
    if candidates:
        fallbacks = payload.get("fallbacks") or []
        if not isinstance(fallbacks, list):
            errors.append("payload.fallbacks must be a list")
            fallbacks = []
        rotation = [payload.get("model"), *fallbacks]
        if any(not model for model in rotation):
            errors.append("payload model rotation contains an empty model")
        if len(rotation) != len(set(rotation)):
            errors.append("payload model rotation contains duplicates")
        unknown = [model for model in rotation if model not in candidates]
        if unknown:
            errors.append(f"payload model rotation contains unknown models: {unknown}")
        fixed_prefix = candidates[:len(rotation)]
        if rotation != fixed_prefix:
            errors.append(
                f"payload model rotation must be a fixed prefix of {candidates!r}"
            )
    expected_fallbacks = profile.get("fallbacks")
    if expected_fallbacks is not None and payload.get("fallbacks", []) != expected_fallbacks:
        errors.append(
            f"payload.fallbacks expected {expected_fallbacks!r}, "
            f"got {payload.get('fallbacks', [])!r}"
        )
    for field, expected in fields.items():
        if expected is not None and payload.get(field) != expected:
            errors.append(f"payload.{field} expected {expected!r}, got {payload.get(field)!r}")
    expected_command = profile.get("command")
    if expected_command is not None:
        actual_command = payload_command(payload)
        if actual_command != expected_command:
            errors.append(
                f"payload.command expected {expected_command!r}, got {actual_command!r}"
            )
    # An unbounded agent turn is only stopped by something unrelated restarting the
    # gateway. 盘前深度简报 ran 71, 81 and 86 minutes on 2026-07-15/16/17 that way,
    # each time still holding the agent minutes before the 09:30 report's slot
    # (issue #121). Only profiles that declare a bound are checked; a job with no
    # declared timeout keeps the old behaviour.
    expected_timeout = profile.get("timeout_seconds")
    if expected_timeout is not None and payload.get("timeoutSeconds") != expected_timeout:
        errors.append(
            f"payload.timeoutSeconds expected {expected_timeout!r}, "
            f"got {payload.get('timeoutSeconds')!r}"
        )
    expected_tools = profile.get("tools_allow")
    if "tools_allow" in profile and expected_tools is None:
        if payload.get("toolsAllow") is not None:
            errors.append(
                "payload.toolsAllow expected unrestricted tools, "
                f"got {payload.get('toolsAllow')!r}"
            )
    elif expected_tools is not None:
        live_tools = payload.get("toolsAllow")
        if not isinstance(live_tools, list):
            errors.append(
                f"payload.toolsAllow expected {expected_tools!r}, got {live_tools!r}"
            )
        elif len(live_tools) != len(set(live_tools)):
            errors.append("payload.toolsAllow contains duplicates")
        elif set(live_tools) != set(expected_tools):
            errors.append(
                f"payload.toolsAllow expected {expected_tools!r}, got {live_tools!r}"
            )
    expected_delivery = profile.get("delivery_mode")
    if expected_delivery is not None and delivery.get("mode") != expected_delivery:
        errors.append(
            f"delivery.mode expected {expected_delivery!r}, got {delivery.get('mode')!r}"
        )
    rendered = render_payload_message(contract, expected_job)
    if rendered is not None and message.strip() != rendered:
        errors.append("payload message does not match rendered contract")
    variables = expected_job.get("payload_vars") or {}
    for raw in profile.get("required_substrings", []):
        required = _format_required(raw, variables)
        if required not in message:
            errors.append(f"payload missing {required!r}")
    for forbidden in profile.get("forbidden_substrings", []):
        if forbidden in message:
            errors.append(f"payload contains deprecated {forbidden!r}")
    expected_trigger = profile.get("trigger")
    trigger = live_job.get("trigger")
    if expected_trigger:
        variables = expected_job.get("payload_vars") or {}
        script_path = _format_required(expected_trigger["script_path"], variables)
        workspace = getattr(contract, "workspace", workspace_root())
        expected_script = (workspace / script_path).read_text().strip()
        if not isinstance(trigger, dict):
            errors.append("condition trigger missing")
        else:
            if (trigger.get("script") or "").strip() != expected_script:
                errors.append(f"condition trigger does not match {script_path}")
            if bool(trigger.get("once", False)) != bool(expected_trigger.get("once", False)):
                errors.append(
                    f"condition trigger once expected {expected_trigger.get('once', False)!r}"
                )
    elif trigger:
        errors.append("unexpected condition trigger")
    return errors


def validate_live_jobs(contract: dict, live_jobs: list[dict],
                       at: datetime | None = None) -> list[str]:
    expected = {j["name"]: j for j in contract["jobs"]}
    actual = {j.get("name"): j for j in live_jobs}
    errors = []
    for name in sorted(set(expected) - set(actual)):
        errors.append(f"missing live job {name}")
    for name in sorted(set(actual) - set(expected)):
        errors.append(f"unexpected live job {name}")
    for name in sorted(set(expected) & set(actual)):
        exp = expected[name]
        got = actual[name]
        exp_schedule = schedule_tuple(exp, at)
        sched = got.get("schedule") or {}
        got_schedule = (sched.get("expr"), sched.get("tz"), got.get("enabled", True))
        if exp_schedule != got_schedule:
            errors.append(
                f"{name} schedule expected {exp_schedule}, got {got_schedule}"
            )
        for issue in payload_errors(contract, exp, got):
            errors.append(f"{name}: {issue}")
    return errors


def parse_crontab_lines(text: str) -> list[dict]:
    rows = []
    for index, raw in enumerate(text.splitlines()):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("@"):
            continue
        parts = line.split(None, 5)
        if len(parts) < 6:
            continue
        rows.append({"index": index, "expr": " ".join(parts[:5]), "command": parts[5]})
    return rows


def validate_watchdogs(contract: dict, crontab_text: str,
                       at: datetime | None = None) -> list[str]:
    rows = parse_crontab_lines(crontab_text)
    errors = []
    for job in contract["jobs"]:
        # `watchdog` is the job's primary backstop; `extra_watchdogs` (optional list)
        # declares additional passes over the same job. 盘前深度简报 needs two: the
        # 08:30 delivery backstop, and a 09:05 miss detector — 08:30 falls inside the
        # brief's own 08:13-08:49 landing window, so it cannot tell a slow brief from
        # a dead one and a second pass after the window is the only place to judge.
        # Each entry must still match EXACTLY ONE exact crontab command. This is
        # stricter than the old basename token match, which could accept a
        # source-tree alias or select both brief watchdog passes.
        for watchdog in [job.get("watchdog")] + list(job.get("extra_watchdogs") or []):
            if not watchdog:
                continue
            matches = [row for row in rows if row["command"] == watchdog.get("command")]
            row = matches[0] if len(matches) == 1 else None
            if not row:
                errors.append(f"{job['name']} watchdog command missing or ambiguous")
                continue
            expected = effective_schedule(watchdog, at).get("expr")
            if row["expr"] != expected:
                errors.append(
                    f"{job['name']} watchdog expected {expected!r}, got {row['expr']!r}"
                )
    for job in contract["jobs"]:
        trigger = host_trigger(job)
        if not trigger:
            continue
        schedule = effective_schedule(job, at)
        if schedule.get("tz") not in HOST_TRIGGER_TZ:
            errors.append(f"{job['name']} host trigger needs a host-timezone schedule, "
                          f"got {schedule.get('tz')!r}")
            continue
        matches = [row for row in rows if row["command"] == trigger.get("command")]
        row = matches[0] if len(matches) == 1 else None
        if not row:
            errors.append(f"{job['name']} host trigger command missing or ambiguous")
        elif row["expr"] != schedule.get("expr"):
            errors.append(f"{job['name']} host trigger expected {schedule.get('expr')!r}, "
                          f"got {row['expr']!r}")
    sync = contract.get("dst_sync") or {}
    if sync:
        matches = [row for row in rows if row["command"] == sync.get("command")]
        row = matches[0] if len(matches) == 1 else None
        if not row:
            errors.append("DST sync cron command missing or ambiguous")
        else:
            expected = effective_schedule(sync, at).get("expr")
            if row["expr"] != expected:
                errors.append(f"DST sync cron expected {expected!r}, got {row['expr']!r}")
    return errors


def parse_at(value: str | None) -> datetime:
    """Audit CLI timestamps allow naive UTC; strict evidence parsing does not."""
    if not value:
        return datetime.now(timezone.utc)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
