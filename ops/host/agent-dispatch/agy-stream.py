#!/usr/bin/env python3
"""Read agy print-mode events, dynamic model policy, and Gemini quota buckets."""
import argparse
from datetime import datetime
import json
import re
import shlex
import subprocess
import sys

SESSION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
EFFORTS = ("low", "medium", "high", "xhigh")
FAMILY_PRIORITY = ("neon", "carbon", "hydrogen")
HYDROGEN_FALLBACK = {
    "low": "gemini-4-hydrogen-low",
    "medium": "gemini-4-hydrogen-medium",
    "high": "gemini-4-hydrogen-high",
    "xhigh": "gemini-4-hydrogen-xhigh",
}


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
    fraction = float(bucket["remaining_fraction"])
    reset = datetime.fromisoformat(bucket["reset_time"].replace("Z", "+00:00"))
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


def available_models():
    """Return available Gemini model IDs from `agy models`, or Hydrogen fallback with a warning."""
    try:
        proc = subprocess.run(["agy", "models"], capture_output=True, text=True, timeout=12)
        proc.check_returncode()
        models = []
        for raw in proc.stdout.splitlines():
            line = raw.strip()
            if not line:
                continue
            model_id = line.split("\t", 1)[0].split()[0]
            if model_id.startswith("gemini-") and model_id not in models:
                models.append(model_id)
        if models:
            return models
    except (OSError, subprocess.SubprocessError):
        pass
    print("warning: agy models failed; falling back to Hydrogen defaults", file=sys.stderr)
    return list(HYDROGEN_FALLBACK.values())


def _family_rank(model_id):
    parts = set(model_id.split("-"))
    for idx, family in enumerate(FAMILY_PRIORITY):
        if family in parts:
            return idx
    return len(FAMILY_PRIORITY)


def default_effort_map(available):
    """Map each effort to the highest-priority non-orchestrator Gemini model."""
    defaults = {}
    for effort in EFFORTS:
        candidates = [m for m in available if "orchestrator" not in m and m.endswith(f"-{effort}")]
        if candidates:
            defaults[effort] = min(candidates, key=_family_rank)
    return defaults


def model_policy(model, effort, fallback):
    available = available_models()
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

    inferred_effort = next((e for e in EFFORTS if model.endswith(f"-{e}")), "")
    if inferred_effort:
        if effort and effort != inferred_effort:
            raise ValueError("--model and --effort must select the same agy reasoning level")
    else:
        inferred_effort = effort or "default"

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
        if not args.model or args.model not in available_models():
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
                exhausted = [b["reset"] for b in (five_hour, weekly) if b is not None and b["remaining"] == 0]
                if exhausted:
                    print(int(max(exhausted).timestamp()))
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
