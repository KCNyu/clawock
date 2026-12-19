"""Compare isolated CPU costs of scheduled text gates on the same CI runner."""

import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from timeit import Timer
from time import process_time


def sample(checkout):
    _CHECKOUT = Path(checkout).resolve()
    sys.path.insert(0, str(_CHECKOUT))
    sys.path.insert(0, str(_CHECKOUT / "src"))
    import clawock
    from clawock import prose_claims
    from clawock.harness.validation import check_plan_consistency
    from clawock.reporting.morning import _envelope, save

    if not Path(clawock.__file__).resolve().is_relative_to(_CHECKOUT / "src"):
        raise RuntimeError("wrong clawock checkout")
    plan = {"open": [{"ticker": "TEST", "action": "hold_and_watch"}]}
    context = {"plan_context": plan, "risk_debts": [{"type": "hard_stop", "targets": ["BBB"]}],
               "holding_policies": {"CCC": {"forbid_reduce_advice": True}}}
    # Synthetic smoke budget only. Never report this as retained-prose latency.
    bound = "TEST 今日计划持有观察"
    prose = "\n".join([bound, "BBB 未绑定", "CCC 未绑定", "TEST 未绑定", "其他段落"])
    decision = {"ticker": "TEST", "debate": {"judge": "观察后再评估" * 50}}
    draft = json.dumps(
        {"plan": {"decisions": [decision] * 12}, "judgment": {"text": "观察" * 3200},
         "insights": {"text": "无变化"}}, ensure_ascii=False, separators=(",", ":"),
    )
    broken = draft[:-1]
    cases = {
        "plan": lambda: check_plan_consistency(prose, context, action_lines=[bound]),
        "brief": lambda: _envelope(draft),
        "brief_repair": lambda: _envelope(broken),
    }
    for check in cases.values():
        check()
    costs = {key: Timer(check, timer=process_time).timeit(200) * 5000
             for key, check in cases.items()}  # microseconds per invocation
    # Include the three atomic writes in the critical path, with synthetic
    # drafts on the runner's tmpfs. CPU time excludes waiting on the filesystem.
    with TemporaryDirectory(dir="/dev/shm") as tmp:
        root = Path(tmp)
        paths = {k: root / "memory" / ".tmp" / k for k in ("plan", "judgment", "insights")}
        receipt = {"context_id": "test", "context": {"author_paths": paths}}

        packet = {prose_claims.FIELD: prose_claims.VERSION}

        def submit_drafts():
            if save(root, receipt, packet, draft) != "authored":
                raise RuntimeError("brief did not reach draft handoff")

        submit_drafts()
        costs["brief_save"] = Timer(submit_drafts, timer=process_time).timeit(100) * 10000
    return costs


def compare(base):
    roots = [Path(base), Path(__file__).resolve().parents[2]]
    samples = [[], []]
    for i in range(5):
        for side in (i % 2, 1 - i % 2):
            result = subprocess.check_output(
                [sys.executable, __file__, "--sample", str(roots[side])],
            )
            samples[side].append(json.loads(result))
    failures = []
    for key in samples[0][0]:
        before, after = [median(row[key] for row in rows) for rows in samples]
        # Allow runner noise and bound absolute costs on sub-millisecond JSON.
        limit = before + max(50, 0.10 * before)
        print(f"{key} CPU us/call: base={before:.1f} head={after:.1f} limit={limit:.1f}")
        if after > limit:
            failures.append(key)
    if failures:
        raise SystemExit(f"Scheduled validation over budget: {failures}")


if __name__ == "__main__":
    if sys.argv[1] == "--sample":
        print(json.dumps(sample(sys.argv[2])))
    else:
        compare(sys.argv[1])
