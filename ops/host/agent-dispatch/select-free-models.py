#!/usr/bin/env python3
"""Choose an effective free pool from fresh evidence; the immutable file is a seed order.

No network, inference, seed writes or git operations. Receipts explain every selection.
"""
import argparse
import fcntl
import importlib.util
import json
from pathlib import Path
import re
import sys
import time

SPEC = importlib.util.spec_from_file_location("free_pool_audit", Path(__file__).with_name("audit-free-pool.py"))
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)
from dispatch_json import read_env  # noqa: E402

CHECKER = audit.load_checker()

# Recent outcomes come from the runner's own run.log lines, which are already bounded per task.
# Seven days covers a weekly quota cycle; three attempts is the minimum sample before a model
# can move ahead of the reviewed seed order. The immutable seed stays the tie-breaker.
HISTORY_WINDOW = 7 * 86400
HISTORY_MIN_ATTEMPTS = 3
PATROL_WINDOW = 6 * 3600
PATROL_COOLDOWN = 1800
_ATTEMPT_START = re.compile(
    r"^---- (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) attempt (\d+)(?:/\d+)? \([^)]*\) .*? model=(\S+)")
_ATTEMPT_END = re.compile(
    r"^---- (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) attempt (\d+) \([^)]*\) rc=-?\d+ kind=(\w+)")


def recent_history(root, now, window=HISTORY_WINDOW, *, patrol=False):
    """{model: {"ok": n, "rate_limited": n}} from runs that ended inside the window.

    Ordinary tasks count successful calls and free-window refusals. Patrol also tracks timeouts. A timeout after real generation is
    not a quota refusal; folding it in would rank a slow model below one that never answered.
    Unreadable or missing logs mean no evidence, never a failed selection.
    """
    stats = {}
    base = Path(root)
    cutoff = now - window
    if not base.is_dir():
        return stats
    for log in base.glob("*/run.log"):
        try:
            if log.stat().st_mtime < cutoff:
                continue
            lines = log.open(errors="replace")
        except OSError:
            continue
        current = None
        with lines:
            for line in lines:
                if not line.startswith("---- "):
                    continue
                started = _ATTEMPT_START.match(line)
                if started:
                    try:
                        at = time.mktime(time.strptime(started.group(1), "%Y-%m-%d %H:%M:%S"))
                    except ValueError:
                        current = None
                        continue
                    current = (int(started.group(2)), at, started.group(3))
                    continue
                ended = _ATTEMPT_END.match(line)
                if ended and current and int(ended.group(2)) == current[0]:
                    at, model, kind = current[1], current[2], ended.group(3)
                    if patrol:
                        try:
                            at = time.mktime(time.strptime(ended.group(1), "%Y-%m-%d %H:%M:%S"))
                        except ValueError:
                            current = None
                            continue
                        if " rc=124 " in line or " stalled" in line:
                            kind = "timeout"
                    if cutoff <= at <= now and kind in ("ok", "rate_limited", "timeout"):
                        row = stats.setdefault(model, {"ok": 0, "rate_limited": 0})
                        row[kind] = row.get(kind, 0) + 1
                        if patrol and at >= row.get("last", 0):
                            row.update(last=at, cooling=kind != "ok" and now - at < PATROL_COOLDOWN)
                    current = None
    return stats


def rank_seeds(seed, history=None):
    """Move recently answering seeds up and recently refused ones down, keeping seed order ties.

    Positive evidence first, no/neutral evidence next, negative evidence last. A model needs
    HISTORY_MIN_ATTEMPTS decisive outcomes before it can move, so one lucky call does not
    overturn the reviewed order and one bad call does not bury a working model.
    """
    if not history:
        return list(seed)

    def key(item):
        index, model = item
        row = history.get(model) or {}
        ok, limited = row.get("ok", 0), row.get("rate_limited", 0)
        n = ok + limited
        if n < HISTORY_MIN_ATTEMPTS:
            return (1, 0.0, index)
        score = (ok - limited) / n
        if score > 0:
            return (0, -score, index)
        if score == 0:
            return (1, 0.0, index)
        return (2, -score, index)

    return [model for _, model in sorted(enumerate(seed), key=key)]


def selection_reason(model, seed, history):
    index = seed.index(model) + 1
    row = (history or {}).get(model) or {}
    ok, limited = row.get("ok", 0), row.get("rate_limited", 0)
    if ok + limited < HISTORY_MIN_ATTEMPTS:
        return f"seed priority {index}; no recent pool evidence"
    return (f"seed priority {index}; recent {HISTORY_WINDOW // 86400}d: "
            f"{ok} ok, {limited} rate-limited")


def policy(path):
    value = json.loads(path.read_text())
    if value.get("mode") not in ("automatic", "seed-only", "paused"):
        raise ValueError("unknown selection mode")
    maximum, position = value.get("max_models"), value.get("exploration_position")
    if type(maximum) is not int or not 1 <= maximum <= 20:
        raise ValueError("max_models must be 1..20")
    if type(position) is not int or not 0 <= position < maximum:
        raise ValueError("invalid exploration_position")
    return value


def eligible(report, seed_path, now, *, patrol=False):
    if patrol and (report.get("sources_ready") is not True or report.get("selection_ready") is not True
                   or report.get("source_errors") != {}):
        raise ValueError("catalog/price sources unavailable")
    if report.get("policy_version") != audit.POLICY_VERSION:
        raise ValueError("audit uses an old admission policy; refresh it")
    if audit.status(report, now) == "stale":
        raise ValueError("free-price evidence missing/stale; no paid or static fallback")
    if not report.get("selection_ready") or report.get("source_errors"):
        raise ValueError("catalog/price sources or pool integrity unavailable")
    hashes = report.get("pool_hashes", [])
    if len(hashes) != 2 or None in hashes or hashes[0] != hashes[1] or audit.identity([seed_path])[0] != hashes[0]:
        raise ValueError("seed changed or differs from repository; refresh audit")
    models = []
    for row in report["models"]:
        name = row["model"]
        if patrol and (row.get("retired") or row.get("metadata_cost") != "zero" or row.get("free_verified") is not True
                       or row.get("zen_cost") == "nonzero"):
            continue
        if (CHECKER.allowed_name(name) and name not in CHECKER.RETIRED
                and row.get("in_catalog") is True and row.get("in_zen") is True
                and row.get("catalog_cost") == "zero" and row.get("metadata_cost") != "nonzero"):
            models.append(name)
    return CHECKER.validate(models)


def patrol_order(models, settings, cursor, history):
    """Rank the whole admitted set, including discoveries. Keep cold reserves last."""
    def score(model):
        row = history.get(model, {})
        ok = row.get("ok", 0)
        return (ok + 1) / (ok + row.get("rate_limited", 0) + row.get("timeout", 0) + 2)

    ready = [m for m in models if not history.get(m, {}).get("cooling")]
    reserve = [m for m in models if m not in ready]
    ordered = sorted(ready, key=score, reverse=True)
    # Give a second proven responder a regular primary slot.
    if cursor % 4 == 1 and len(ordered) > 1 and score(ordered[1]) > 0.5:
        ordered[:2] = ordered[1::-1]
    # Rotate one challenger, including seeds that recovered from a cold window.
    # Every fourth selection tries it first even if the leader always answers.
    challenger = None
    if len(ordered) > 1:
        challenger = ordered.pop(1 + (cursor // 4 if cursor % 4 == 3 else cursor) % (len(ordered) - 1))
        ordered.insert(0 if cursor % 4 == 3 else settings["exploration_position"], challenger)
    ordered.extend(sorted(reserve, key=lambda m: history[m]["last"]))
    ordered = ordered[:settings["max_models"]]
    reasons = {}
    for model in ordered:
        row = history.get(model, {})
        role = "cooldown reserve" if model in reserve else "exploration" if model == challenger else "ranked"
        reasons[model] = (f"patrol {role} 6h: {row.get('ok', 0)} ok, "
                          f"{row.get('rate_limited', 0)} rate-limited, {row.get('timeout', 0)} timeout")
    return CHECKER.validate(ordered), reasons


def choose(seed, available, settings, cursor=0, history=None, *, patrol=False):
    if settings["mode"] == "paused":
        raise ValueError("automatic free-model selection paused by policy")
    ordered = rank_seeds([m for m in seed if m in available], history)
    reasons = {m: selection_reason(m, seed, history) for m in ordered}
    newcomers = sorted(set(available) - set(seed)) if settings["mode"] == "automatic" else []
    if patrol and settings["mode"] == "automatic":
        return patrol_order(ordered + newcomers, settings, cursor, history or {})
    if newcomers:
        # One fair exploration slot: an unknown model need not wait forever behind all seeds.
        newcomer = newcomers[cursor % len(newcomers)]
        ordered.insert(min(settings["exploration_position"], len(ordered)), newcomer)
        reasons[newcomer] = f"automatic discovery; rotating exploration slot {cursor % len(newcomers) + 1}/{len(newcomers)}"
    ordered = ordered[:settings["max_models"]]
    CHECKER.validate(ordered)
    return ordered, {m: reasons[m] for m in ordered}


FULL_SCAN = 4200


def sample_order(ordered, state, now):
    """Retain the entire gated fallback list for a session that starts making progress."""
    if state.get("refused", 0) < 2:
        return ordered, 0

    ring = sorted(ordered)
    offset = state.get("offset", 0)

    def priority(name):
        row = state["models"].get(name, {})
        due = row.get("stable") and 0 < row.get("reset", 0) <= now
        return (not due, row.get("at", 0), (ring.index(name) - offset) % len(ring))

    if not 0 <= now - state.get("full_at", 0) < FULL_SCAN:
        return sorted(ordered, key=lambda m: priority(m)[0]), 0
    return sorted(ordered, key=priority), min(2, len(ordered))


def record(state, task, attempts, now, exhausted):
    """Single supervisor writer, keyed by adopted task. Hints never grant admission."""
    if state.get("task") == task:
        return
    models = state.setdefault("models", {})
    generated = False
    for attempt in attempts:
        row = models.setdefault(attempt["MODEL"], {})
        row["at"] = now
        limited = attempt["AKIND"] == "rate_limited"
        row["refused"] = row.get("refused", 0) + 1 if limited else 0
        if attempt["AKIND"] == "ok":
            row["success"] = now
        generated |= attempt.get("GENERATED") == "1"
        hint = attempt.get("RESET_AT", "")
        reset = int(hint) if limited and re.fullmatch(r"[0-9]{1,12}", hint) else 0
        row["stable"] = reset > now and abs(row.get("reset", 0) - reset) <= 30 and row.get("reset", 0) > 0
        row["reset"] = reset if now < reset <= now + 86400 else 0
    refused = exhausted and attempts and all(a["AKIND"] == "rate_limited" for a in attempts)
    state.update(task=task, generated=generated, refused=state.get("refused", 0) + 1 if refused else 0)
    if refused:
        state["offset"] = state.get("offset", 0) + 2
    if refused and attempts[-1].get("SCAN") == "full":
        state["full_at"] = now


def next_retry(state, now, delay, cap, *, active_models=None):
    # A moving hint may shorten a wait once, but never keep pushing it back.
    # Ignore retired or removed models that are no longer in the active pool.
    hints = [r["reset"] for name, r in state["models"].items()
             if (active_models is None or name in active_models)
             and now < r["reset"] <= now + cap and (r["stable"] or r["refused"] == 1)]
    target = min(hints, default=now + (cap if state["refused"] >= 2 else delay))
    if state["refused"] >= 2:
        full_due = state.get("full_at", now) + FULL_SCAN
        # When a probe straddles the 70-minute mark, avoid an immediate 1s burst.
        if full_due > now:
            target = min(target, full_due)
        elif not hints:
            target = min(target, now + min(delay, 60))
    return max(now + 1, target)


def settle(path, task, now, delay, cap, *, report_path=None):
    state = audit.read_report(path)
    attempts = []
    for env in sorted(task.glob("attempt[0-9]*.env"), key=lambda f: int(f.stem[7:])):
        fields = read_env(env)
        if fields.get("MODEL") and fields.get("AKIND"):
            attempts.append(fields)
    exhausted = read_env(task / "result.env").get("FAILURE_REASON") == "pool_no_response"
    record(state, task.name, attempts, now, exhausted)
    active = None
    if report_path is not None:
        report = audit.read_report(report_path)
        rows = report.get("models")
        if isinstance(rows, list):
            active = {r["model"] for r in rows
                      if isinstance(r, dict) and r.get("model")
                      and not r.get("retired") and r.get("free_verified") is True}
            for stale in [m for m in list(state.get("models", {})) if m not in active]:
                state["models"].pop(stale, None)
    audit.save_report(path, state)
    if exhausted and attempts:
        print(next_retry(state, now, delay, cap, active_models=active))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pool", type=Path, default=Path(__file__).with_name("opencode-fallback-models"))
    parser.add_argument("--policy", type=Path, default=Path(__file__).with_name("free-pool-policy.json"))
    parser.add_argument("--report", type=Path, default=Path("/root/logs/clawock-patrol/free-pool-audit.json"))
    parser.add_argument("--patrol", action="store_true", help="retain an answering discovery in the fallback pool")
    parser.add_argument("--check-admission", action="store_true")
    parser.add_argument("--settle", type=Path)
    parser.add_argument("--delay", type=int, default=600)
    parser.add_argument("--cap", type=int, default=900)
    parser.add_argument("--allow")
    parser.add_argument("--filter", help="comma-separated task pool; output only still-eligible names")
    parser.add_argument("--models", help="explicit manual model list; same price/retirement gates")
    parser.add_argument("--prefer", help="explicit primary model; same price/retirement gates")
    parser.add_argument("--history", type=Path, default=Path("/root/logs/agent-dispatch"),
                        help="task log root for recent free-model outcomes")
    args = parser.parse_args()
    try:
        capacity = args.report.with_name("patrol-capacity.json")
        if args.settle:
            settle(capacity, args.settle, int(time.time()), args.delay, args.cap,
                   report_path=args.report)
            return 0
        settings = policy(args.policy)
        if settings["mode"] == "paused":
            raise ValueError("free-model selection paused")
        seed = CHECKER.check(args.pool)
        report = audit.read_report(args.report)
        available = eligible(report, args.pool, time.time(), patrol=args.patrol)
        if settings["mode"] == "seed-only":
            available = [m for m in available if m in seed]
        if args.check_admission:
            CHECKER.validate(available)
            return 0
        if args.allow:
            if args.allow not in available:
                raise ValueError(f"model not currently eligible: {args.allow}")
            return 0
        if args.filter is not None:
            current = [m for m in args.filter.split(",") if m in available]
            CHECKER.validate(current)
            print("\n".join(current))
            return 0
        # Selection state is local runtime data, not a second source of pricing truth.
        state_path = args.report.with_name("free-pool-selection.json")
        with state_path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            previous = audit.read_report(state_path)
            cursor = previous.get("next_cursor", 0)
            if type(cursor) is not int or cursor < 0:
                cursor = 0
            automatic = args.patrol and settings["mode"] == "automatic" and not (args.prefer or args.models)
            window = PATROL_WINDOW if automatic else HISTORY_WINDOW
            history = recent_history(args.history, time.time(), window, patrol=automatic)
            ordered, reasons = choose(seed, available, settings, cursor, history,
                                      patrol=automatic)
            limit = 0
            if automatic:
                ordered, limit = sample_order(ordered, audit.read_report(capacity), time.time())
            if args.models:
                ordered = CHECKER.validate([m for m in args.models.split(",") if m])
                reasons = {m: "explicit model selection; same fresh free-price gates" for m in ordered}
            if args.prefer:
                ordered = [args.prefer] + [m for m in ordered if m != args.prefer]
                ordered = ordered[:settings["max_models"]]
                reasons[args.prefer] = "explicit primary; same fresh free-price gates"
            if len(ordered) > settings["max_models"] or any(m not in available for m in ordered):
                raise ValueError("explicit selection exceeds capacity or includes an ineligible model")
            CHECKER.validate(ordered)
            receipt = {"probe_limit": limit, "selected_at": time.time(), "evidence_at": report["checked_at"],
                       "mode": settings["mode"], "models": ordered, "reasons": reasons,
                       "history": {"window_days": window / 86400,
                                   "models": len(history),
                                   "attempts": sum(r["ok"] + r["rate_limited"] + r.get("timeout", 0) for r in history.values())},
                       "next_cursor": cursor + 1, "seed_sha256": report["pool_hashes"][0]}
            audit.save_report(state_path, receipt)
            print(json.dumps(receipt, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if args.check_admission:
            print(audit.RETRY)
        print(f"FREE MODEL SELECTION REFUSED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
