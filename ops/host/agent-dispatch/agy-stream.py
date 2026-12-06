#!/usr/bin/env python3
"""Read agy print-mode events, dynamic model policy, and Gemini quota buckets."""
import argparse
from datetime import datetime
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
FAMILY_PRIORITY = ("neon", "carbon", "hydrogen")
MODELS_CACHE_TTL_SEC = float(os.environ.get("AGENT_DISPATCH_AGY_MODELS_TTL_SEC", "300"))
MODELS_FAIL_CACHE_TTL_SEC = float(os.environ.get("AGENT_DISPATCH_AGY_MODELS_FAIL_TTL_SEC", "30"))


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


def _parse_bucket(bucket):
    try:
        fraction = float(bucket["remaining_fraction"])
        reset = datetime.fromisoformat(bucket["reset_time"].replace("Z", "+00:00"))
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    if 0 <= fraction <= 1 and reset.tzinfo is not None:
        return {"remaining": fraction, "reset": reset}
    return None


def agy_quota():
    try:
        proc = subprocess.run(["agy", "usage", "--json"], capture_output=True, text=True, timeout=12)
        proc.check_returncode()
        result = json.loads(proc.stdout)
        if result["status"] != "SUCCESS":
            return None
        weekly = None
        five_hour = None
        for group in result["command"]["data"]["groups"]:
            for bucket in group["buckets"]:
                bid = bucket.get("id")
                if bid == "gemini-weekly" and weekly is None:
                    weekly = _parse_bucket(bucket)
                elif bid == "gemini-5h" and five_hour is None:
                    five_hour = _parse_bucket(bucket)
        if weekly is None:
            return None
        return {"weekly": weekly, "five_hour": five_hour}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        return None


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
    """Parse `agy models` stdout robustly across tab/space separators and detect format drift."""
    gemini_models = []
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
        if token.startswith("gemini-") and token not in gemini_models:
            gemini_models.append(token)
    if gemini_models:
        return gemini_models, ""
    if non_empty_lines == 0:
        return [], "agy models returned empty output"
    if any_valid_id:
        return [], "agy models returned no Gemini models"
    return [], "unexpected agy models output format"


def available_models(use_cache=True):
    """Return available Gemini model IDs from `agy models` (with TTL + short failure disk cache).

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
                    _write_models_cache({"ts": now, "ok": True, "models": models})
                return models
            err = parse_err
    except (OSError, subprocess.SubprocessError) as exc:
        err = f"agy models failed: {exc}"

    if use_cache:
        _write_models_cache({"ts": now, "ok": False, "error": err})
    print(f"warning: agy models discovery failed; refusing silent fallback to Hydrogen ({err})", file=sys.stderr)
    raise ModelDiscoveryError(err)


def is_orchestrator(model_id):
    return model_id == "gemini-pro-orchestrator" or model_id.startswith("gemini-pro-orchestrator-")


def model_effort(model_id):
    if is_orchestrator(model_id):
        return ""
    return next((e for e in EFFORTS if model_id.endswith(f"-{e}")), "")


def _family_rank(model_id):
    if is_orchestrator(model_id):
        return len(FAMILY_PRIORITY)
    parts = set(model_id.split("-"))
    for idx, family in enumerate(FAMILY_PRIORITY):
        if family in parts:
            return idx
    return len(FAMILY_PRIORITY)


def default_effort_map(available):
    """Map each effort to the highest-priority non-orchestrator Gemini model.

    Orchestrator models have no effort suffix and are excluded. Families missing an effort
    (e.g. Carbon has no xhigh) naturally fall through to the highest-priority family that offers it.
    """
    defaults = {}
    for effort in EFFORTS:
        candidates = [m for m in available if not is_orchestrator(m) and model_effort(m) == effort]
        if candidates:
            defaults[effort] = min(candidates, key=_family_rank)
    return defaults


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
        target_effort = effort or "low"
        if target_effort not in defaults:
            raise ValueError(f"no default agy model available for effort {target_effort}")
        model = defaults[target_effort]
    elif model not in available:
        raise ValueError("--model for agy must be an available Gemini model ID")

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
            raise ValueError("--fallback-models for agy takes available Gemini model IDs")
    else:
        fb = defaults.get("medium") if inferred_effort == "low" else defaults.get("low")
        if not fb:
            fb = next((m for m in defaults.values() if m != model), "")
        pool = [fb] if fb else []
    return model, inferred_effort, ",".join(dict.fromkeys(name for name in pool if name != model))


def quota_reset_epoch(usage):
    """Return the wake epoch when all currently exhausted Gemini quota buckets have reset.

    Runtime never rotates models on confirmed quota exhaustion because every Gemini model shares
    both the 5h and weekly quota buckets, and BOTH buckets must be non-empty for the next attempt
    to succeed. Therefore:
    - Only 5h exhausted -> wake at 5h reset.
    - Only weekly exhausted -> wake at weekly reset.
    - Both exhausted -> wake at max(5h reset, weekly reset), because waking at 5h reset while
      weekly is still 0 would immediately fail again.
    """
    if not usage:
        return None
    exhausted = [
        b["reset"]
        for b in (usage.get("five_hour"), usage.get("weekly"))
        if b is not None and b["remaining"] == 0
    ]
    if not exhausted:
        return None
    return int(max(exhausted).timestamp())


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
    subs.add_parser("quota").add_argument("--json", action="store_true")
    subs.add_parser("quota-reset")
    args = parser.parse_args()
    if args.cmd == "models":
        try:
            print(*model_policy(args.model, args.effort, args.fallback))
        except ValueError as exc:
            parser.error(str(exc))
    elif args.cmd == "validate-model":
        if not args.model:
            parser.error("agy model must be an available Gemini model ID")
        try:
            available = available_models()
        except ModelDiscoveryError as exc:
            parser.error(f"agy model discovery failed: {exc}")
        if args.model not in available:
            parser.error("agy model must be an available Gemini model ID")
    elif args.cmd in ("quota", "quota-reset"):
        usage = agy_quota()
        if usage:
            weekly = usage["weekly"]
            five_hour = usage["five_hour"]
            if args.cmd == "quota":
                if args.json:
                    payload = {
                        "remaining": weekly["remaining"],
                        "reset": weekly["reset"].isoformat(),
                        "weekly": {"remaining": weekly["remaining"], "reset": weekly["reset"].isoformat()},
                    }
                    if five_hour is not None:
                        payload["five_hour"] = {"remaining": five_hour["remaining"], "reset": five_hour["reset"].isoformat()}
                    print(json.dumps(payload))
                else:
                    weekly_text = f"周额度剩余 {weekly['remaining']:.0%}，{weekly['reset'].astimezone():%m-%d %H:%M %Z} 重置"
                    if five_hour is not None:
                        five_text = f"5h 剩余 {five_hour['remaining']:.0%}，{five_hour['reset'].astimezone():%m-%d %H:%M %Z} 重置"
                        print(f"额度：Gemini {five_text} · {weekly_text}")
                    else:
                        print(f"额度：Gemini {weekly_text}")
            else:
                reset_epoch = quota_reset_epoch(usage)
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
