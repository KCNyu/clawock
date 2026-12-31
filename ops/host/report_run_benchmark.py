"""Compare two frozen JSONL sets of scheduled writer attempts for one job."""

import argparse
import json
import math
from pathlib import Path
from statistics import mean
import sys

_CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_CHECKOUT))
sys.path.insert(0, str(_CHECKOUT / "src"))

from clawock.automation.runner_ledger import attempts  # noqa: E402


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("missing or invalid measurement")
    return value


def summarize(path, job):
    rows = []
    for _, start, end, events in attempts(path, job):
        data = [e for _, e in events]
        if not end or end[1].get("exit") != 0 or data[0]["event"] != "start":
            raise ValueError("incomplete or failed attempt")
        row = {
            "wall_s": number((end[0] - start).total_seconds()),
            "cost_usd": 0,
            "input": 0,
            "read": 0,
            "fallback": 0,
            "revise": 0,
        }
        for event in data:
            stage = event["event"]
            if stage in ("intraday_retry_result", "brief_retry_result"):
                stage = "bind_revise"
            if stage in ("intraday_retry_failed", "brief_retry_failed"):
                raise ValueError("retry failed with unknown usage")
            if stage == "research" and event.get("status") in ("preflight", "skipped"):
                continue
            if stage in ("prepare", "research", "write", "submit", "bind_revise"):
                key = ("write" if stage == "bind_revise" else stage) + "_s"
                row[key] = row.get(key, 0) + number(event.get("elapsed_s"))
            if stage in ("write", "bind_revise", "research"):
                usage = event.get("normalized_usage") or {}
                row["cost_usd"] += number(usage.get("cost_usd_list"))
                row["input"] += number(usage.get("input_tokens"))
                row["read"] += number(usage.get("cache_read_tokens"))
            if stage == "submit":
                for key in ("publication_s", "delivery_s"):
                    if key in event.get("timings_s", {}):
                        row[key] = row.get(key, 0) + number(event["timings_s"][key])
            if (
                stage == "bind_revise"
                or event.get("status") == "revise"
                or event.get("after_revise")
            ):
                row["revise"] = 1
            if (
                stage == "deterministic_fallback"
                or event.get("status") in ("fallback_deterministic_card", "data_only")
                or event.get("terminal_action") == "fallback_deterministic_card"
            ):
                row["fallback"] = 1
        if (
            not {"prepare_s", "write_s", "submit_s"} <= row.keys()
            or not row["input"] + row["read"]
        ):
            raise ValueError("expected a complete writer turn")
        rows.append(row)
    if len(rows) < 4:
        raise ValueError("need at least four attempts per job and cohort")
    keys = set().union(*rows)
    if any(row.keys() != keys for row in rows):
        raise ValueError("inconsistent stage coverage")
    metrics = {k: mean(row[k] for row in rows) for k in sorted(keys)}
    metrics["hit_pct"] = 100 * metrics["read"] / (metrics["input"] + metrics["read"])
    return {"n": len(rows), **metrics}


THRESHOLD_METRICS = {
    "max_wall_s": ("wall_s", "max"),
    "max_prepare_s": ("prepare_s", "max"),
    "max_research_s": ("research_s", "max"),
    "max_write_s": ("write_s", "max"),
    "max_submit_s": ("submit_s", "max"),
    "max_publication_s": ("publication_s", "max"),
    "max_delivery_s": ("delivery_s", "max"),
    "max_cost_usd": ("cost_usd", "max"),
    "max_fallback": ("fallback", "max"),
    "max_revise": ("revise", "max"),
    "min_hit_pct": ("hit_pct", "min"),
}


def select_thresholds(document, job):
    """Pick a job's entry, inheriting default keys from the document."""
    default = dict(document.get("default") or {})
    specific = dict((document.get("jobs") or {}).get(job) or {})
    return {**default, **specific}


def threshold_violations(metrics, thresholds):
    """Names of configured ceilings/floors the measured cohort violates."""
    violations = []
    for key, limit in thresholds.items():
        if key not in THRESHOLD_METRICS:
            raise ValueError(f"unknown threshold {key!r}")
        metric, direction = THRESHOLD_METRICS[key]
        if metric not in metrics:
            continue  # a pipeline that does not run this stage has no value to bound
        value = number(metrics[metric])
        if direction == "max" and value > limit:
            violations.append(key)
        elif direction == "min" and value < limit:
            violations.append(key)
    return violations


def regressions(before, after):
    # Paired frozen cohorts: use measured means as ceilings and weighted hit as floor.
    if before["n"] != after["n"]:
        raise ValueError("unpaired sample counts")
    return [
        k
        for k, v in before.items()
        if k not in {"n", "input", "read"}
        and (k not in after or (after[k] < v if k == "hit_pct" else after[k] > v))
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", required=True)
    parser.add_argument(
        "--thresholds",
        type=Path,
        help="JSON ceilings/floors; selected by --job with a default block",
    )
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        before, after = (summarize(p, args.job) for p in (args.before, args.after))
        failed = regressions(before, after)
        violations = []
        if args.thresholds:
            thresholds = select_thresholds(
                json.loads(args.thresholds.read_text(encoding="utf-8")), args.job
            )
            violations = threshold_violations(after, thresholds)
            failed = failed + [key for key in violations if key not in failed]
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(dict(before=before, after=after, regressions=failed,
                          threshold_violations=violations)))
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
