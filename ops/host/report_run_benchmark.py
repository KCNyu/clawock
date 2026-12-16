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
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        before, after = (summarize(p, args.job) for p in (args.before, args.after))
        failed = regressions(before, after)
    except (ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(dict(before=before, after=after, regressions=failed)))
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
