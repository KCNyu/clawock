#!/usr/bin/env python3
"""Catalog evidence for automatic free-model selection. Never edits the seed pool.

The supervisor calls --due; --status reads the saved report without network access.
Catalog zero is required; models.dev vetoes explicit nonzero prices. Zen supplies membership.
"""
import argparse
import base64
import secrets
import select
import re
import fcntl
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request

# Also loaded by file path by the selector and the audit tests.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dispatch_json import read_json_object as read_report  # noqa: E402

ZEN = "https://opencode.ai/zen/v1/models"
PRICES = "https://models.dev/api.json"
INTERVAL = 3600
RETRY = 900
STALE = 2 * 3600
POLICY_VERSION = 3


def load_checker():
    spec = importlib.util.spec_from_file_location(
        "free_pool_checker", Path(__file__).with_name("check-free-pool.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cost_state(cost):
    """Require explicit numeric input/output prices; check every supplied cost leaf."""
    if isinstance(cost, list):   # v2 quotes one entry per tier
        states = [cost_state(item) for item in cost]
        if "nonzero" in states:
            return "nonzero"
        return "zero" if states and all(state == "zero" for state in states) else "unknown"
    if not isinstance(cost, dict):
        return "unknown"
    leaves = []

    def visit(value):
        if isinstance(value, dict) and value:
            for item in value.values():
                visit(item)
        else:
            leaves.append(value)

    visit(cost)
    if any(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in leaves):
        return "nonzero"
    if not {"input", "output"} <= cost.keys():
        return "unknown"
    if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in leaves):
        return "unknown"
    return "nonzero" if any(v > 0 for v in leaves) else "zero"


def parse_catalog(text):
    """v2 `opencode --standalone api GET /api/model`: one JSON object for every provider.

    v1's `opencode models <provider> --refresh --verbose` printed "name\\n{json}" pairs; v2
    dropped the provider argument and the verbose form, so the catalog comes from the local
    server API. Keep the opencode provider only; a disabled/deprecated model is not catalog
    evidence that the free pool may dispatch it.
    """
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise ValueError("invalid catalog JSON") from exc
    data = value.get("data") if isinstance(value, dict) else None
    if not isinstance(data, list) or not data:
        raise ValueError("empty catalog")
    rows = {}
    for entry in data:
        if not isinstance(entry, dict) or entry.get("providerID") != "opencode":
            continue
        if entry.get("enabled") is False or entry.get("status") in ("deprecated", "disabled"):
            continue
        model = entry.get("modelID")
        if not isinstance(model, str) or not model:
            raise ValueError("invalid catalog entry")
        name = "opencode/" + model
        if name in rows:
            raise ValueError("duplicate catalog entry")
        rows[name] = {"cost": entry.get("cost")}
    if not rows:
        raise ValueError("empty opencode catalog")
    return rows


def fetch_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "clawock-free-pool-audit/1.0",
                                                  "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def ready_catalog(read):
    # v2.6 returns an empty list while providers initialize. Restarting the
    # standalone CLI for every poll also restarts initialization.
    for attempt in range(8):
        text = read()
        payload = json.loads(text)
        data = payload.get("data") if isinstance(payload, dict) else None
        if (not isinstance(data, list) or attempt == 7
                or any(isinstance(row, dict) and row.get("providerID") == "opencode" for row in data)):
            return parse_catalog(text)
        time.sleep(0.4)


def local_catalog():
    password = secrets.token_hex(24)
    auth = base64.b64encode(("opencode:" + password).encode()).decode()
    with subprocess.Popen(["opencode", "serve", "--stdio", "--hostname", "127.0.0.1", "--port", "0"],
                          env={**os.environ, "OPENCODE_SERVER_USERNAME": "opencode",
                               "OPENCODE_SERVER_PASSWORD": password},
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as server:
        try:
            if not select.select([server.stdout], [], [], 5)[0]:
                raise subprocess.TimeoutExpired("opencode", 5)
            url = json.loads(server.stdout.readline())["url"]
            if not re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]+", url):
                raise ValueError("unexpected catalog endpoint")
            request = urllib.request.Request(url + "/api/model", headers={"Authorization": "Basic " + auth})
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

            def read():
                with opener.open(request, timeout=1.5) as response:
                    return response.read()

            return ready_catalog(read)
        finally:
            server.terminate()
            try:
                server.wait(timeout=2)
            except subprocess.TimeoutExpired:
                server.kill()


def collect():
    sources, errors = {}, {}
    readers = {
        "catalog": local_catalog,
        "zen": lambda: fetch_json(ZEN),
        "prices": lambda: fetch_json(PRICES)["opencode"]["models"],
    }
    for name, read in readers.items():
        try:
            sources[name] = read()
        except Exception as exc:  # A source failure must still leave a fresh failure report.
            errors[name] = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
    return sources, errors


def assess(pool, sources, retired, previous=(), previous_free=()):
    catalog = sources.get("catalog")
    prices = sources.get("prices")
    zen = sources.get("zen")
    issues = []
    try:
        rows = zen["data"]
        if not isinstance(rows, list) or not rows:
            raise ValueError("empty/invalid Zen list")
        zen = {row["id"]: row for row in rows}
        if len(zen) != len(rows) or any(not isinstance(k, str) for k in zen):
            raise ValueError("duplicate Zen models")
    except (TypeError, KeyError, ValueError):
        zen = None
        issues.append("zen: missing or invalid catalog")
    if not isinstance(prices, dict) or not prices:
        prices = None
        issues.append("prices: missing or invalid metadata")
    models = []
    for name in sorted(set(catalog or {}) | {"opencode/" + n for n in (zen or {}) if n.endswith("-free")} | set(pool) | set(previous_free)):
        short = name.removeprefix("opencode/")
        c = (catalog or {}).get(name, {})
        z = (zen or {}).get(short, {})
        p = (prices or {}).get(short, {})
        c = c if isinstance(c, dict) else {}
        z = z if isinstance(z, dict) else {}
        p = p if isinstance(p, dict) else {}
        row = {
            "model": name, "in_pool": name in pool, "retired": name in retired,
            "in_catalog": name in catalog if catalog is not None else None,
            "in_zen": short in zen if zen is not None else None,
            "zen_cost": cost_state(z.get("cost")),
            "catalog_cost": cost_state(c.get("cost")),
            "metadata_cost": cost_state(p.get("cost")),
            "tool_probe": "not_run",
        }
        row["free_verified"] = (row["in_catalog"] is True and row["in_zen"] is True
                                and row["catalog_cost"] == "zero"
                                and row["metadata_cost"] != "nonzero")
        row["price_evidence"] = ("catalog+models.dev zero" if row["metadata_cost"] == "zero"
                                 else "catalog zero; metadata unknown")
        models.append(row)
        # Also alert when an automatically admitted candidate loses eligibility.
        # Keep its row for this transition even if both catalogs removed it.
        if row["in_pool"] or name in previous_free:
            if row["in_catalog"] is False or row["in_zen"] is False:
                issues.append(f"{name}: missing from catalog")
            if "nonzero" in (row["catalog_cost"], row["metadata_cost"]):
                issues.append(f"{name}: nonzero cost")
            if not row["free_verified"]:
                issues.append(f"{name}: free status not verified")
    names = sorted(catalog) if catalog is not None else None
    return {
        "models": models, "issues": issues, "catalog_names": names,
        "sources_ready": catalog is not None and zen is not None and prices is not None,
        "added": sorted(set(names) - set(previous)) if names is not None else [],
        "removed": sorted(set(previous) - set(names)) if names is not None else [],
    }


def identity(paths):
    values = []
    for path in paths:
        try:
            values.append(hashlib.sha256(path.read_bytes()).hexdigest())
        except OSError:
            values.append(None)
    return values


def save_report(path, report):
    tmp = path.with_name(path.name + ".new")
    tmp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def status(report, now):
    checked = report.get("checked_at")
    if not isinstance(checked, (int, float)) or not 0 <= now - checked <= STALE:
        return "stale"
    return report.get("status", "unknown")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pool", type=Path, default=Path(__file__).with_name("opencode-fallback-models"))
    parser.add_argument("--repo-pool", type=Path, help="repository pool supplied by the host caller")
    parser.add_argument("--report", type=Path, default=Path("/root/logs/clawock-patrol/free-pool-audit.json"))
    parser.add_argument("--due", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    now = time.time()
    old = read_report(args.report)
    if args.status:
        print(json.dumps({**old, "status": status(old, now)}, ensure_ascii=False))
        return 0 if status(old, now) == "ok" else 2
    if args.repo_pool is None:
        parser.error("--repo-pool is required for an audit")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        old = read_report(args.report)
        hashes = identity((args.pool, args.repo_pool))
        interval = RETRY if old.get("source_errors") or not old.get("selection_ready") else INTERVAL
        checked = old.get("checked_at")
        age = now - checked if type(checked) in (int, float) else INTERVAL
        if args.due and 0 <= age < interval and old.get("pool_hashes") == hashes and old.get("policy_version") == POLICY_VERSION:
            return 0
        checker = load_checker()
        errors = []
        try:
            pool = checker.check(args.pool)
        except (OSError, ValueError) as exc:
            pool = []
            errors.append(f"pool guard: {exc}")
        if None in hashes or hashes[0] != hashes[1]:
            errors.append("installed and repository pool differ or are missing")
        sources, source_errors = collect()
        previous = old.get("last_catalog_names", [])
        previous_free = old.get("last_eligible_names", [])
        report = assess(pool, sources, checker.RETIRED, previous, previous_free)
        report["issues"] = errors + report["issues"]
        report.update({"checked_at": now, "policy_version": POLICY_VERSION, "source_errors": source_errors, "pool_hashes": hashes,
                       "baseline": not bool(previous),
                       "last_catalog_names": report["catalog_names"] if report["catalog_names"] is not None else previous,
                       "sources": {"zen": ZEN, "prices": PRICES, "catalog": "opencode serve --stdio GET /api/model"}})
        report["selection_ready"] = not errors and not source_errors and report["sources_ready"]
        report["last_eligible_names"] = ([row["model"] for row in report["models"]
                                         if row["free_verified"] and not row["retired"]
                                         and checker.allowed_name(row["model"])]
                                        if report["selection_ready"] else previous_free)
        report["status"] = "attention" if report["issues"] or source_errors else "ok"
        # One previous report is a diagnostic rollback aid, never an admission fallback.
        if args.report.exists():
            save_report(args.report.with_suffix(".previous.json"), old)
        save_report(args.report, report)
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report["status"] == "ok" else 2


if __name__ == "__main__":
    raise SystemExit(main())
