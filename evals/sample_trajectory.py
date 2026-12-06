#!/usr/bin/env python3
"""Sample failed OpenClaw turns into a private regression case candidate file."""
from __future__ import annotations

import argparse
from hashlib import sha256
from itertools import islice
import json
from pathlib import Path
import secrets
import sys
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/host/shared-memory/scripts"))
from candidate_policy import scrub


def evidence(event, line):
    return {"traceId": scrub(event["traceId"]), "sessionKey": scrub(event["sessionKey"]),
            "seq": event["seq"], "line": line}


def failures(path):
    """Yield error→success pairs in one session, including retries that reset seq."""
    completed = {}
    pending = {}
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line, raw in enumerate(stream, 1):
            try:
                event = json.loads(raw)
            except ValueError:
                continue
            if (not isinstance(event, dict) or event.get("traceSchema") != "openclaw-trajectory"
                    or event.get("schemaVersion") != 1 or type(event.get("seq")) is not int):
                continue
            trace, session = event.get("traceId"), event.get("sessionKey")
            data = event.get("data")
            if not (isinstance(trace, str) and trace and isinstance(session, str) and session
                    and isinstance(data, dict)):
                continue
            kind = event.get("type")
            key = (session, trace)
            if kind == "session.started":
                completed.pop(key, None)
            elif kind == "model.completed":
                texts = data.get("assistantTexts")
                observed = (
                    isinstance(data.get("usage"), dict)
                    and isinstance(texts, list)
                    and not any(isinstance(t, str) and t.strip() for t in texts)
                )
                completed[key] = (observed, evidence(event, line))
            elif kind == "session.ended":
                model = completed.pop(key, None)
                status = data.get("status")
                if status == "error":
                    pending[session] = {
                        "failure": evidence(event, line),
                        "modelCompleted": model[1] if model else None,
                        "observed": "usage_without_visible_reply" if model and model[0] else "turn_error",
                    }
                elif status == "success" and session in pending:
                    yield {**pending.pop(session), "recovery": evidence(event, line)}


def candidates(paths):
    for path in paths:
        try:
            yield from failures(path)
        except OSError as exc:
            print(f"Skipped a trajectory ({type(exc).__name__}).", file=sys.stderr)


def registry_provenance(provenance, salt):
    """Allowlisted public evidence. The private salt binds IDs without publishing them."""
    def fingerprint(value):
        return sha256(salt + value.encode("utf-8")).hexdigest()

    return {
        "traceId_sha256": fingerprint(provenance["traceId"]),
        "sessionKey_sha256": fingerprint(provenance["sessionKey"]),
        "seq": provenance["seq"],
        "line": provenance["line"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session-id", help="select one trajectory by its filename's session ID")
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    if args.limit < 1 or args.limit > 100:
        parser.error("--limit must be between 1 and 100")
    home = Path.home().resolve()
    paths = []
    for path in (home / ".openclaw").glob("agents/*/sessions/*.trajectory.jsonl"):
        if args.session_id and path.name != f"{args.session_id}.trajectory.jsonl":
            continue
        try:
            paths.append((path.stat().st_mtime, path))
        except FileNotFoundError:
            continue  # the host may prune old trajectories during sampling
    paths.sort(reverse=True)
    rows = list(islice(candidates(path for _, path in paths), args.limit))
    if not rows:
        print("No failed turn followed by a success was found.")
        return 1

    salt = secrets.token_bytes(32)
    records = []
    for row in rows:
        records.append({
            **row,
            "registry": {
                "track": "regression",
                "dimension": "trajectory",
                "provenance": {
                    event: registry_provenance(row[event], salt)
                    for event in ("modelCompleted", "failure", "recovery") if row[event]
                },
            },
        })
    private_dir = home / ".local/state/clawock/trajectory-regression"
    if private_dir.resolve() != private_dir:
        parser.error("the private receipt directory must not redirect through a symlink")
    private_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if private_dir.stat().st_mode & 0o077:
        parser.error("the private receipt directory must have mode 0700")
    with NamedTemporaryFile(mode="w", encoding="utf-8", prefix="candidates-",
                            suffix=".json", dir=private_dir, delete=False) as out:
        json.dump({"salt": salt.hex(), "candidates": records}, out, indent=2)
        out.write("\n")
    print(f"Wrote {len(records)} candidate(s) to {out.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
