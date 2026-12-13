#!/usr/bin/env python3
"""Read agy print-mode events, dynamic model families, routing, and dual-group quota buckets."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

SESSION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
MODEL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
EFFORTS = ("low", "medium", "high", "xhigh")
EFFORT_RANK = {effort: idx for idx, effort in enumerate(EFFORTS)}
DEFAULT_EFFORT = "high"
FAMILY_PRIORITY = ("neon", "carbon", "hydrogen")
THIRD_PARTY_TIER_RANK = {"haiku": 1, "sonnet": 2, "opus": 3}
MODELS_CACHE_TTL_SEC = float(os.environ.get("AGENT_DISPATCH_AGY_MODELS_TTL_SEC", "300"))
MODELS_FAIL_CACHE_TTL_SEC = float(os.environ.get("AGENT_DISPATCH_AGY_MODELS_FAIL_TTL_SEC", "30"))
MODELS_CACHE_SCHEMA = 2

# Per-group quota protection thresholds (remaining fraction).
# 5h <= 25% (used >= 75%) or weekly <= 20% (used >= 80%) triggers a downgrade / cross-group hint.
QUOTA_WARN_5H_REMAINING = 0.25
QUOTA_WARN_WEEKLY_REMAINING = 0.20
QUOTA_HEALTHY_REMAINING = 0.50

EPOCH_ZERO = datetime(1970, 1, 1, tzinfo=timezone.utc)


class ModelDiscoveryError(RuntimeError):
    """Raised when `agy models` cannot be read or parsed."""


def events(path):
    with open(path, encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                yield event


def session_id(value):
    return value if isinstance(value, str) and SESSION_ID.fullmatch(value) else ""


def is_orchestrator(model_id):
    return model_id == "gemini-pro-orchestrator" or model_id.startswith("gemini-pro-orchestrator-")


def is_third_party(model_id):
    return model_id.startswith("claude-") or model_id.startswith("gpt-")


def is_supported_model(model_id):
    return model_id.startswith("gemini-") or is_third_party(model_id)


def model_family(model_id):
    if is_orchestrator(model_id):
        return "orchestrator"
    if model_id.startswith("claude-"):
        return "claude-5.5" if "-5-5-" in model_id or model_id.endswith("-5-5") else "claude"
    if model_id.startswith("gpt-"):
        return "gpt"
    if model_id.startswith("gemini-4-"):
        return "gemini-4"
    if model_id.startswith("gemini-"):
        return "gemini"
    return "other"


def model_quota_group(model_id):
    """Return the independent agy quota group ('3p' or 'gemini') for a model ID."""
    return "3p" if is_third_party(model_id) else "gemini"


def model_effort(model_id):
    if is_orchestrator(model_id):
        return ""
    return next((e for e in EFFORTS if model_id.endswith(f"-{e}")), "")


def _parse_bucket(bucket):
    try:
        fraction = float(bucket["remaining_fraction"])
    except (ValueError, TypeError, KeyError, OverflowError):
        return None
    if not (0 <= fraction <= 1):
        return None

    reset_time = bucket.get("reset_time")
    if reset_time is None or (isinstance(reset_time, str) and not reset_time.strip()):
        return {"remaining": 1.0, "reset": None} if fraction == 1.0 else None
    try:
        reset = datetime.fromisoformat(reset_time.replace("Z", "+00:00"))
    except (ValueError, TypeError, AttributeError):
        return None
    if reset.tzinfo is None:
        return None
    # agy reports 1970-01-01T00:00:00Z when a quota bucket has not been consumed yet.
    return {"remaining": fraction, "reset": None if reset <= EPOCH_ZERO else reset}


def _bucket_json(bucket):
    if bucket is None:
        return None
    return {
        "remaining": bucket["remaining"],
        "reset": bucket["reset"].isoformat() if bucket["reset"] is not None else None,
    }


def agy_quota():
    try:
        proc = subprocess.run(["agy", "usage", "--json"], capture_output=True, text=True, timeout=12)
        proc.check_returncode()
        result = json.loads(proc.stdout)
        if result["status"] != "SUCCESS":
            return None
        gemini_weekly = None
        gemini_5h = None
        tp_weekly = None
        tp_5h = None
        for group in result["command"]["data"]["groups"]:
            buckets = group.get("buckets") if isinstance(group, dict) else None
            if not isinstance(buckets, list):
                continue
            for bucket in buckets:
                if not isinstance(bucket, dict):
                    continue
                bid = bucket.get("id")
                if bid == "gemini-weekly" and gemini_weekly is None:
                    gemini_weekly = _parse_bucket(bucket)
                elif bid == "gemini-5h" and gemini_5h is None:
                    gemini_5h = _parse_bucket(bucket)
                elif bid == "3p-weekly" and tp_weekly is None:
                    tp_weekly = _parse_bucket(bucket)
                elif bid == "3p-5h" and tp_5h is None:
                    tp_5h = _parse_bucket(bucket)
        if all(bucket is None for bucket in (gemini_weekly, gemini_5h, tp_weekly, tp_5h)):
            return None
        groups = {"gemini": {"weekly": gemini_weekly, "five_hour": gemini_5h}}
        if tp_weekly is not None or tp_5h is not None:
            groups["3p"] = {"weekly": tp_weekly, "five_hour": tp_5h}
        return {"weekly": gemini_weekly, "five_hour": gemini_5h, "groups": groups}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        return None


def _group_buckets(usage, group="gemini"):
    if not usage:
        return None, None
    groups = usage.get("groups")
    if isinstance(groups, dict) and group in groups:
        g = groups[group] or {}
        return g.get("five_hour"), g.get("weekly")
    if group == "gemini":
        return usage.get("five_hour"), usage.get("weekly")
    return None, None


def group_is_tight(usage, group="gemini"):
    five_hour, weekly = _group_buckets(usage, group)
    if five_hour is not None and five_hour["remaining"] <= QUOTA_WARN_5H_REMAINING:
        return True
    if weekly is not None and weekly["remaining"] <= QUOTA_WARN_WEEKLY_REMAINING:
        return True
    return False


def group_is_healthy(usage, group="gemini"):
    five_hour, weekly = _group_buckets(usage, group)
    return all(bucket is not None and bucket["remaining"] >= QUOTA_HEALTHY_REMAINING
               for bucket in (five_hour, weekly))


def quota_warnings(usage):
    """Return human-readable downgrade reminders per quota group when near thresholds."""
    if not usage:
        return []
    warnings = []
    for group_key, label in (("gemini", "Gemini"), ("3p", "3P(Claude)")):
        five_hour, weekly = _group_buckets(usage, group_key)
        reasons = []
        if five_hour is not None and five_hour["remaining"] <= QUOTA_WARN_5H_REMAINING:
            reasons.append(f"5h 剩余 {five_hour['remaining']:.0%}")
        if weekly is not None and weekly["remaining"] <= QUOTA_WARN_WEEKLY_REMAINING:
            reasons.append(f"周剩余 {weekly['remaining']:.0%}")
        if reasons:
            warnings.append(f"{label} 偏紧（{'、'.join(reasons)}，建议降档或错峰）")
    return warnings


def parse_result(path):
    session, final = "", {}
    for event in events(path):
        if event.get("event") == "init" and not session:
            session = session_id(event.get("conversation_id"))
        elif event.get("event") == "result" and isinstance(event.get("result"), dict):
            final = event["result"]
    reported = session_id(final.get("conversation_id"))
    if session and reported and session != reported:
        return session, "error", "agy reported mismatched conversation IDs"
    error = final.get("error")
    if final.get("status") == "SUCCESS" and isinstance(final.get("response"), str):
        return session or reported, "ok", final["response"]
    if not isinstance(error, str) or not error:
        return session or reported, "error", "agy exited without a successful terminal result"
    if re.search(r"quota|usage limit", error, re.I):
        return session or reported, "quota", error
    if re.search(r"resource[_ ]exhausted|rate[_ ]limit|\b429\b", error, re.I):
        return session or reported, "rate_limited", error
    return session or reported, "error", error


def _models_cache_path():
    override = os.environ.get("AGENT_DISPATCH_AGY_MODELS_CACHE")
    if override is not None:
        return Path(override) if override else None
    base = os.environ.get("XDG_CACHE_HOME")
    cache_root = Path(base) if base else Path.home() / ".cache"
    return cache_root / "agent-dispatch" / "agy-models.json"


def _read_models_cache(now):
    path = _models_cache_path()
    if path is None:
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("schema") != MODELS_CACHE_SCHEMA:
            return None
        ts = float(payload["ts"])
        ok = bool(payload["ok"])
    except (OSError, ValueError, TypeError, KeyError):
        return None
    age = now - ts
    if age < 0:
        return None
    if ok:
        models = payload.get("models")
        if age < MODELS_CACHE_TTL_SEC and isinstance(models, list) and models and all(isinstance(m, str) for m in models):
            return {"ok": True, "models": models}
        return None
    if age < MODELS_FAIL_CACHE_TTL_SEC:
        return {"ok": False, "error": str(payload.get("error") or "cached agy models failure")}
    return None


def _write_models_cache(entry):
    path = _models_cache_path()
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(entry), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        # A read-only cache directory must never break discovery.
        pass


def _parse_models_output(stdout):
    """Parse `agy models` stdout across supported families (gemini-4, orchestrator, claude-5.5)."""
    models = []
    any_valid_id = False
    non_empty_lines = 0
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        non_empty_lines += 1
        token = line.split("\t", 1)[0].split()[0]
        if not MODEL_ID_RE.fullmatch(token):
            continue
        if "-" in token:
            any_valid_id = True
        if is_supported_model(token) and token not in models:
            models.append(token)
    if models:
        return models, ""
    if non_empty_lines == 0:
        return [], "agy models returned empty output"
    if any_valid_id:
        return [], "agy models returned no supported models"
    return [], "unexpected agy models output format"


def available_models(use_cache=True):
    """Return available agy model IDs from `agy models` (with TTL + short failure disk cache).

    Raises ModelDiscoveryError (and prints a visible warning to stderr) instead of silently
    falling back to an older family such as Hydrogen.
    """
    now = time.time()
    if use_cache:
        cached = _read_models_cache(now)
        if cached is not None:
            if cached["ok"]:
                return list(cached["models"])
            err = cached["error"]
            print(f"warning: agy models discovery unavailable (cached): {err}", file=sys.stderr)
            raise ModelDiscoveryError(err)

    err = ""
    try:
        proc = subprocess.run(["agy", "models"], capture_output=True, text=True, timeout=12)
        if proc.returncode != 0:
            stderr_tail = " | ".join(line.strip() for line in (proc.stderr or "").splitlines() if line.strip())[-200:]
            err = f"agy models exited {proc.returncode}" + (f": {stderr_tail}" if stderr_tail else "")
        else:
            models, parse_err = _parse_models_output(proc.stdout or "")
            if models:
                if use_cache:
                    _write_models_cache({"schema": MODELS_CACHE_SCHEMA, "ts": now, "ok": True, "models": models})
                return models
            err = parse_err
    except (OSError, subprocess.SubprocessError) as exc:
        err = f"agy models failed: {exc}"

    if use_cache:
        _write_models_cache({"schema": MODELS_CACHE_SCHEMA, "ts": now, "ok": False, "error": err})
    print(f"warning: agy models discovery failed; refusing silent fallback to Hydrogen ({err})", file=sys.stderr)
    raise ModelDiscoveryError(err)


def catalog_summary(available):
    """Group available models by family and quota group."""
    families = {"gemini-4": [], "orchestrator": [], "claude-5.5": []}
    for model_id in available:
        fam = model_family(model_id)
        families.setdefault(fam, []).append(model_id)
    return {
        "families": {k: v for k, v in families.items() if v},
        "quota_groups": {
            "gemini": [m for m in available if model_quota_group(m) == "gemini"],
            "3p": [m for m in available if model_quota_group(m) == "3p"],
        },
        "defaults": default_effort_map(available),
    }


def _family_rank(model_id):
    if is_orchestrator(model_id) or is_third_party(model_id):
        return len(FAMILY_PRIORITY)
    parts = set(model_id.split("-"))
    for idx, family in enumerate(FAMILY_PRIORITY):
        if family in parts:
            return idx
    return len(FAMILY_PRIORITY)


def _version(model_id):
    return tuple(map(int, re.findall(r"\d+", model_id)))


def _claude_choice(available, tier, effort):
    pattern = re.compile(rf"claude-{tier}-\d+(?:[.-]\d+)*-{effort}")
    return max((m for m in available if pattern.fullmatch(m)), key=_version, default="")


def default_effort_map(available):
    """Map each effort to the highest-priority non-orchestrator Gemini model.

    Default effort selection stays Gemini-only (neon -> carbon -> hydrogen). Orchestrator
    and 3P (Claude) models are selected explicitly via `--model` or task-type routing.
    """
    defaults = {}
    for effort in EFFORTS:
        candidates = [
            m for m in available
            if not is_orchestrator(m) and not is_third_party(m) and model_effort(m) == effort
        ]
        if candidates:
            defaults[effort] = max(candidates, key=lambda m: (-_family_rank(m), _version(m)))
    return defaults


def _third_party_tier(model_id):
    parts = set(model_id.lower().split("-"))
    for name, rank in THIRD_PARTY_TIER_RANK.items():
        if name in parts:
            return rank
    return None


def _same_group_fallback(model, inferred_effort, available, defaults):
    """Pick a default fallback within the same quota group (never mixing 3p and Gemini).

    For 3P models, fallback is strictly same-tier or lower-tier (and same-effort or lower-effort),
    so a downgrade never escalates to a more expensive tier (e.g. Sonnet -> Opus) or higher effort.
    """
    if is_third_party(model):
        src_tier = _third_party_tier(model)
        src_effort = EFFORT_RANK.get(inferred_effort)
        if src_tier is None:
            return ""

        def _is_same_or_lower_3p(cand):
            if cand == model or not is_third_party(cand):
                return False
            cand_tier = _third_party_tier(cand)
            if cand_tier is None or cand_tier > src_tier:
                return False
            cand_effort = EFFORT_RANK.get(model_effort(cand))
            if src_effort is not None and cand_effort is not None and cand_effort > src_effort:
                return False
            return True

        preferred = [_claude_choice(available, "sonnet", effort) for effort in (
            "medium" if inferred_effort != "medium" else "low", "low", "medium", "high"
        )]
        for cand in preferred:
            if cand in available and _is_same_or_lower_3p(cand):
                return cand
        eligible = [m for m in available if _is_same_or_lower_3p(m)]
        if not eligible:
            return ""
        return max(
            eligible,
            key=lambda m: (_third_party_tier(m) or 0, EFFORT_RANK.get(model_effort(m), -1), _version(m)),
        )
    # A light route may have a medium alternative. Higher-effort Gemini
    # routes can only fall back down. Orchestrators have no effort rank.
    rank = EFFORT_RANK.get(inferred_effort, len(EFFORTS))
    efforts = ("medium",) if inferred_effort == "low" else (
        effort for effort in EFFORTS if EFFORT_RANK[effort] < rank
    )
    return next((defaults[effort] for effort in efforts
                 if effort in defaults and defaults[effort] != model), "")


def model_policy(model, effort, fallback):
    try:
        available = available_models()
    except ModelDiscoveryError as exc:
        raise ValueError(f"cannot resolve agy model because model discovery failed: {exc}") from exc
    defaults = default_effort_map(available)
    effort = "xhigh" if effort == "max" else effort
    if effort and effort not in EFFORTS:
        raise ValueError("--effort for agy takes low, medium, high, xhigh or max")
    if not model:
        target_effort = effort or DEFAULT_EFFORT
        if target_effort not in defaults:
            raise ValueError(f"no default agy model available for effort {target_effort}")
        model = defaults[target_effort]
    elif model not in available:
        raise ValueError("--model for agy must be an available agy model ID")

    inferred_effort = model_effort(model)
    if inferred_effort:
        if effort and effort != inferred_effort:
            raise ValueError("--model and --effort must select the same agy reasoning level")
    else:
        if effort:
            raise ValueError(f"--effort is not supported for agy model {model}")
        inferred_effort = "default"

    if fallback:
        pool = fallback.split(",")
        if any(name not in available for name in pool):
            raise ValueError("--fallback-models for agy takes available agy model IDs")
    else:
        fb = _same_group_fallback(model, inferred_effort, available, defaults)
        pool = [fb] if fb else []
    distinct_pool = ",".join(dict.fromkeys(name for name in pool if name != model))
    if fallback and not distinct_pool:
        raise ValueError("--fallback-models must include a model distinct from the primary")
    return model, inferred_effort, distinct_pool


def _first_available(candidates, available):
    return next((m for m in candidates if m in available), "")


def route_model(task_type, available, usage=None):
    """Recommend an agy model by task type with per-group quota downgrade protection.

    Task types (clawock-patrol is explicitly excluded and stays on the opencode free pool):
      - light / docs / check: non-patrol light check or documentation -> neon-low / neon-medium
      - code / issue: issue fix or coding -> neon-high (or Claude Sonnet high when Gemini tight)
      - review / arch: architecture or code review -> Claude Opus high (or orchestrator when 3p tight)
    """
    kind = (task_type or "").strip().lower()
    if kind in ("patrol", "clawock-patrol"):
        raise ValueError("patrol tasks must stay on the opencode free pool and must not route to agy")
    defaults = default_effort_map(available)
    gemini_tight = group_is_tight(usage, "gemini")
    tp_tight = group_is_tight(usage, "3p")
    gemini_healthy = group_is_healthy(usage, "gemini")
    tp_healthy = group_is_healthy(usage, "3p")

    sonnet_high = _claude_choice(available, "sonnet", "high")
    if kind in ("light", "docs", "check"):
        primary = _first_available(
            [defaults.get("low", ""), defaults.get("medium", "")], available
        )
        reason = "default light/docs route (Gemini low)"
        if gemini_tight:
            reason = "Gemini quota tight; staying on lowest Gemini tier"
    elif kind in ("code", "issue"):
        if gemini_tight and tp_healthy and sonnet_high:
            primary = sonnet_high
            reason = f"Gemini quota tight while 3P healthy; routed to {primary}"
        elif gemini_tight:
            primary = _first_available(
                [defaults.get("medium", ""), defaults.get("low", "")], available
            )
            reason = "Gemini quota tight; downgraded code/issue route to medium/low"
        else:
            primary = _first_available(
                [defaults.get("high", ""), sonnet_high, defaults.get("medium", "")],
                available,
            )
            reason = "default code/issue route (Gemini high)"
    elif kind in ("review", "arch"):
        if tp_tight and gemini_healthy:
            primary = _first_available(
                ["gemini-pro-orchestrator-neon", "gemini-pro-orchestrator", defaults.get("high", "")],
                available,
            )
            reason = "3P quota tight while Gemini healthy; routed to orchestrator"
        elif tp_tight:
            primary = _first_available(
                [_claude_choice(available, "sonnet", "medium"), defaults.get("medium", ""), defaults.get("low", "")],
                available,
            )
            reason = "3P quota tight; downgraded review/arch route"
        else:
            primary = _first_available(
                [_claude_choice(available, "opus", "high"), "gemini-pro-orchestrator-neon", "gemini-pro-orchestrator", defaults.get("high", "")],
                available,
            )
            reason = "default review/arch route (Claude Opus high / orchestrator)"
    else:
        raise ValueError("task_type must be one of: light, docs, check, code, issue, review, arch")

    if not primary:
        raise ValueError(f"no available agy model for task_type {kind}")
    group = model_quota_group(primary)
    inferred_effort = model_effort(primary) or "default"
    fb = _same_group_fallback(primary, inferred_effort, available, defaults)
    if gemini_tight and group == "gemini" and inferred_effort == "low":
        fb = ""
    return {
        "task_type": kind,
        "model": primary,
        "family": model_family(primary),
        "quota_group": group,
        "effort": inferred_effort,
        "fallback": fb,
        "downgraded": (group == "gemini" and gemini_tight) or (group == "3p" and tp_tight) or (kind in ("code", "issue") and gemini_tight) or (kind in ("review", "arch") and tp_tight),
        "reason": reason,
    }


def quota_reset_epoch(usage, group="gemini"):
    """Return the wake epoch when all currently exhausted buckets in `group` have reset.

    Gemini (`gemini-4`, `orchestrator`) and 3P (`claude-5.5`) have independent quota groups:
    - Exhausting `gemini` never checks `3p` resets, and exhausting `3p` never checks `gemini`.
    - Within a group, all models share both the 5h and weekly buckets, so both must be non-empty:
      return max(reset) across all exhausted buckets in that group that have a known reset time.
    """
    five_hour, weekly = _group_buckets(usage, group)
    exhausted = [
        b["reset"]
        for b in (five_hour, weekly)
        if b is not None and b["remaining"] == 0 and b["reset"] is not None
    ]
    if not exhausted:
        return None
    return int(max(exhausted).timestamp())


def _format_bucket_text(label, bucket):
    if bucket["reset"] is None:
        return f"{label} 剩余 {bucket['remaining']:.0%}（未消耗）"
    return f"{label} 剩余 {bucket['remaining']:.0%}，{bucket['reset'].astimezone():%m-%d %H:%M %Z} 重置"


def format_quota_line(usage):
    parts = []
    for group_key, title in (("gemini", "Gemini"), ("3p", "3P(Claude)")):
        five_hour, weekly = _group_buckets(usage, group_key)
        segs = []
        if five_hour is not None:
            segs.append(_format_bucket_text("5h", five_hour))
        if weekly is not None:
            segs.append(_format_bucket_text("周额度", weekly))
        if segs:
            parts.append(f"{title} {' · '.join(segs)}")
    line = "额度：" + " | ".join(parts)
    warns = quota_warnings(usage)
    if warns:
        line += " · ⚠ " + "；".join(warns)
    return line


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="cmd", required=True)
    for name in ("session", "result"):
        sub = subs.add_parser(name)
        sub.add_argument("path")
    policy = subs.add_parser("models")
    for name in ("model", "effort", "fallback"):
        policy.add_argument(name)
    check = subs.add_parser("validate-model")
    check.add_argument("model")
    cat = subs.add_parser("catalog")
    cat.add_argument("--json", action="store_true")
    route = subs.add_parser("route")
    route.add_argument("task_type")
    route.add_argument("--json", action="store_true")
    route.add_argument("--no-quota", action="store_true")
    subs.add_parser("quota").add_argument("--json", action="store_true")
    qreset = subs.add_parser("quota-reset")
    qreset.add_argument("--model", default="")
    qreset.add_argument("--group", choices=("gemini", "3p"), default="")
    args = parser.parse_args()
    if args.cmd == "models":
        try:
            print(*model_policy(args.model, args.effort, args.fallback))
        except ValueError as exc:
            parser.error(str(exc))
    elif args.cmd == "validate-model":
        if not args.model:
            parser.error("agy model must be an available agy model ID")
        try:
            available = available_models()
        except ModelDiscoveryError as exc:
            parser.error(f"agy model discovery failed: {exc}")
        if args.model not in available:
            parser.error("agy model must be an available agy model ID")
    elif args.cmd == "catalog":
        try:
            summary = catalog_summary(available_models())
        except ModelDiscoveryError as exc:
            parser.error(f"agy model discovery failed: {exc}")
        if args.json:
            print(json.dumps(summary, ensure_ascii=False))
        else:
            for fam, items in summary["families"].items():
                print(f"{fam}: {', '.join(items)}")
    elif args.cmd == "route":
        try:
            available = available_models()
            usage = None if args.no_quota else agy_quota()
            choice = route_model(args.task_type, available, usage)
        except (ModelDiscoveryError, ValueError) as exc:
            parser.error(str(exc))
        if args.json:
            print(json.dumps(choice, ensure_ascii=False))
        else:
            print(choice["model"], choice["effort"], choice["fallback"])
    elif args.cmd in ("quota", "quota-reset"):
        usage = agy_quota()
        if usage:
            if args.cmd == "quota":
                if args.json:
                    weekly = usage["weekly"]
                    five_hour = usage["five_hour"]
                    groups_payload = {}
                    for gkey, gval in usage.get("groups", {}).items():
                        entry = {}
                        if gval.get("weekly") is not None:
                            entry["weekly"] = _bucket_json(gval["weekly"])
                        if gval.get("five_hour") is not None:
                            entry["five_hour"] = _bucket_json(gval["five_hour"])
                        if entry:
                            groups_payload[gkey] = entry
                    weekly_payload = _bucket_json(weekly)
                    payload = {
                        **(weekly_payload or {"remaining": None, "reset": None}),
                        "weekly": weekly_payload,
                        "groups": groups_payload,
                        "warnings": quota_warnings(usage),
                    }
                    if five_hour is not None:
                        payload["five_hour"] = _bucket_json(five_hour)
                    print(json.dumps(payload, ensure_ascii=False))
                else:
                    print(format_quota_line(usage))
            else:
                group = args.group or (model_quota_group(args.model) if args.model else "gemini")
                reset_epoch = quota_reset_epoch(usage, group=group)
                if reset_epoch is not None:
                    print(reset_epoch)
    elif args.cmd == "session":
        for event in events(args.path):
            if event.get("event") == "init" and (sid := session_id(event.get("conversation_id"))):
                print(sid)
                break
    else:
        session, kind, text = parse_result(args.path)
        for k, v in (("ASESSION", session), ("AKIND", kind), ("ATEXT", text)):
            print(f"{k}={shlex.quote(v)}")


if __name__ == "__main__":
    main()
