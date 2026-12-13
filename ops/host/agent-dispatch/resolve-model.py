"""Resolve dispatch models without starting an agent. Only the ID goes to stdout."""
import json
import os
import re
import sys
import time
from pathlib import Path

FAMILIES = ("astra", "sol", "luna", "terra")
GPT = re.compile(r"gpt-(\d+(?:\.\d+)*)-(astra|sol|luna|terra)")
CLAUDE = re.compile(r"claude-(opus|sonnet|haiku)-(\d+(?:-\d{1,2})*)")


def newest(request, family, candidates):
    selected = max(candidates)[1]
    if selected != request:
        print(f"[model] {request} → {selected} (newest {family})", file=sys.stderr)
    return selected


def codex(request, exact=False):
    path = Path(os.environ.get("CODEX_HOME") or "/root/.codex") / "models_cache.json"
    try:
        rows = json.loads(path.read_bytes())["models"]
        ids = sorted({row["slug"] for row in rows if isinstance(row, dict)
                      and row.get("visibility", "list") == "list"
                      and isinstance(row.get("slug"), str) and row["slug"]})
    except (OSError, ValueError, KeyError, TypeError):
        ids = []
    versions = {slug: GPT.fullmatch(slug) for slug in ids}
    if not any(m and m[2] == "astra" and tuple(map(int, m[1].split("."))) >= (6, 1)
               for m in versions.values()):
        print(f"[model] WARNING: missing or stale {path}, cannot verify availability or upgrade. "
              "Explicit --model with a full ID required.", file=sys.stderr)
        if not GPT.fullmatch(request):
            raise ValueError("refresh the Codex cache or specify a full GPT family ID")
        return request

    request = request or "sol"
    if request not in ids and (exact or request not in FAMILIES):
        raise ValueError(f"unknown or unavailable model {request}. Available IDs: {', '.join(ids)}")
    if exact:
        return request
    match = versions.get(request)
    family = match[2] if match else request
    if family not in FAMILIES:
        return request
    candidates = [(tuple(map(int, m[1].split("."))), slug)
                  for slug, m in versions.items() if m and m[2] == family]
    if not candidates:
        raise ValueError(f"no available {family}. Available IDs: {', '.join(ids)}")
    return newest(request, family, candidates)


def claude(request):
    """Only trust a single unambiguous, fresh Claude Code account catalog."""
    match = CLAUDE.fullmatch(request)
    if not match:
        return request
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or "/root/.claude")
    try:
        path, = (home / "cache/model-catalog").glob("*-cc.json")
        data = json.loads(path.read_bytes())
        if data["staleAt"] <= time.time() * 1000:
            return request
        ids = [row["id"] for row in data["catalog"]["config"]["models"] if not row.get("disabled")]
        candidates = [(tuple(map(int, m[2].split("-"))), slug) for slug in ids
                      if (m := CLAUDE.fullmatch(slug)) and m[1] == match[1]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return request
    if not candidates or max(candidates)[0] < tuple(map(int, match[2].split("-"))):
        return request
    return newest(request, match[1], candidates)


if __name__ == "__main__":
    agent, model, pin = sys.argv[1:]
    try:
        print(claude(model) if agent == "claude" else codex(model, pin == "1"))
    except ValueError as exc:
        sys.exit(f"[model] {exc}")
