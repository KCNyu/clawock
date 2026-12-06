#!/usr/bin/env python3
"""Read agy print-mode events and the authenticated weekly quota."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import shlex
import subprocess

SESSION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)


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


def agy_quota():
    try:
        proc = subprocess.run(["agy", "usage", "--json"], capture_output=True, text=True, timeout=12)
        proc.check_returncode()
        result = json.loads(proc.stdout)
        if result["status"] != "SUCCESS":
            return None
        for group in result["command"]["data"]["groups"]:
            for bucket in group["buckets"]:
                if bucket["id"] == "gemini-weekly":
                    fraction = float(bucket["remaining_fraction"])
                    reset = datetime.fromisoformat(bucket["reset_time"].replace("Z", "+00:00"))
                    if 0 <= fraction <= 1 and reset.tzinfo is not None:
                        return fraction, reset
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        return None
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


def model_policy(model, effort, fallback):
    models = json.loads(Path(__file__).with_name("agy-models.json").read_text())
    effort = "xhigh" if effort == "max" else effort
    if effort and effort not in models:
        raise ValueError("--effort for agy takes low, medium, high, xhigh or max")
    if not model:
        model = models[effort or "low"]
    if model not in models.values():
        raise ValueError("--model for agy must be a full Gemini 4 Hydrogen model ID")
    inferred_effort = next(level for level, name in models.items() if name == model)
    if effort and effort != inferred_effort:
        raise ValueError("--model and --effort must select the same agy reasoning level")
    if fallback:
        pool = fallback.split(",")
        if any(name not in models.values() for name in pool):
            raise ValueError("--fallback-models for agy takes full Gemini 4 Hydrogen model IDs")
    else:
        pool = [models["medium"] if inferred_effort == "low" else models["low"]]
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
    subs.add_parser("quota").add_argument("--json", action="store_true")
    subs.add_parser("quota-reset")
    args = parser.parse_args()
    if args.cmd == "models":
        try:
            print(*model_policy(args.model, args.effort, args.fallback))
        except ValueError as exc:
            parser.error(str(exc))
    elif args.cmd in ("quota", "quota-reset"):
        usage = agy_quota()
        if usage:
            remaining, reset = usage
            if args.cmd == "quota":
                if args.json:
                    print(json.dumps({"remaining": remaining, "reset": reset.isoformat()}))
                else:
                    print(f"额度：Gemini 周额度剩余 {remaining:.0%}，{reset.astimezone():%m-%d %H:%M %Z} 重置")
            elif remaining == 0:
                print(int(reset.timestamp()))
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
