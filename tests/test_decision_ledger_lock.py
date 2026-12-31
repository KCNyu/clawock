"""Ledger writers serialize across processes (#1482).

`write_decisions` is atomic but a load -> mutate -> write in one process could
still overwrite another process's change made between its load and its write.
"""
from __future__ import annotations

import json
import multiprocessing
import time

from clawock.decision import execution
from clawock.decision import ledger as decision_v2


def _rows():
    return [
        {"decision_id": "d1", "execution": {"status": "unknown"}},
        {"decision_id": "d2", "execution": {"status": "unknown"}},
    ]


def _slow_settle(path: str, held, release):
    """Stand-in for a cron settle: load, hold the lock a while, write its copy."""
    from pathlib import Path

    from clawock.decision import ledger

    with ledger.ledger_lock(Path(path)):
        rows = ledger.load_decisions(Path(path))
        held.set()
        release.wait(5)
        rows[1]["evaluation"] = {"status": "settled"}
        ledger.write_decisions(rows, Path(path))


def test_mark_followed_waits_for_a_concurrent_settle(tmp_path, monkeypatch):
    path = tmp_path / "decisions.jsonl"
    decision_v2.write_decisions(_rows(), path)
    monkeypatch.setattr(decision_v2, "ledger_path", lambda: path)

    ctx = multiprocessing.get_context("fork")
    held, release = ctx.Event(), ctx.Event()
    child = ctx.Process(target=_slow_settle, args=(str(path), held, release))
    child.start()
    try:
        assert held.wait(5), "settle process never took the lock"
        # Release shortly after mark-followed starts waiting; without the lock it
        # would load the pre-settle copy and write it back after the settle.
        ctx.Process(target=lambda: (time.sleep(0.3), release.set())).start()
        execution.main(["d1"])
    finally:
        release.set()
        child.join(5)

    rows = {r["decision_id"]: r for r in map(json.loads, path.read_text().splitlines())}
    assert rows["d1"]["execution"]["status"] == "followed"
    assert rows["d2"].get("evaluation") == {"status": "settled"}, "the settle was lost"


def test_ledger_lock_is_reentrant_in_one_process(tmp_path):
    path = tmp_path / "decisions.jsonl"
    decision_v2.write_decisions(_rows(), path)
    with decision_v2.ledger_lock(path):
        # upsert without a preloaded ledger takes the lock itself.
        inserted, updated = decision_v2.upsert_plan_decisions(
            {"decisions": [{"decision_id": "d3"}]}, path)
    assert (inserted, updated) == (1, 0)
    assert len(decision_v2.load_decisions(path)) == 3
def test_shared_temp_lock_does_not_leave_memory_artifacts(tmp_path):
    from clawock.safe_io import temp_dir_lock

    path = tmp_path / 'memory' / 'risk_breaches.json'
    path.parent.mkdir()
    with temp_dir_lock(path, 'risk'):
        pass
    assert list(path.parent.iterdir()) == []


def test_default_ledger_follows_workspace_changes(monkeypatch, tmp_path):
    old, new = (tmp_path / name for name in ('old', 'new'))
    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(old))
    decision_v2.write_decisions([{'decision_id': 'old'}])
    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(new))
    assert decision_v2.load_decisions() == []
    decision_v2.upsert_plan_decisions({'decisions': [{'decision_id': 'new'}]})
    assert decision_v2.load_decisions()[0]['decision_id'] == 'new'
    assert decision_v2.load_decisions(old / 'memory' / 'decisions.jsonl')[0]['decision_id'] == 'old'


def test_explicit_swap_decline_is_atomic_and_scoped(tmp_path, monkeypatch):
    import pytest

    path = tmp_path / "decisions.jsonl"
    monkeypatch.setattr(decision_v2, "ledger_path", lambda: path)
    pair = [dict(row, ticker=ticker, action=action, driven_by="risk_rule", leg="US",
                 decision_group_id="swap-1", plan_date="2026-01-05", evaluation={"status": "pending"})
            for row, ticker, action in zip(_rows(), ("AAA", "BBB"), ("cut", "add_only_on_trigger"))]
    older = dict(pair[1], decision_id="older", plan_date="2026-01-02")
    args = ["--decline-swap", "d1", "d2"]
    for changed in ({"execution": {"status": "followed"}}, {"decision_group_id": "swap-2"},
                    {"plan_date": "2026-01-04"}):
        decision_v2.write_decisions([pair[0], {**pair[1], **changed}], path)
        before = path.read_bytes()
        with pytest.raises(SystemExit):
            execution.main(args)
        assert path.read_bytes() == before
    # A third row in the same (plan_date, decision_group_id) must still be rejected.
    third = dict(pair[1], decision_id="d3", ticker="CCC")
    decision_v2.write_decisions([*pair, third], path)
    before = path.read_bytes()
    with pytest.raises(SystemExit):
        execution.main(args)
    assert path.read_bytes() == before

    # Same-market swap decline succeeds atomically.
    decision_v2.write_decisions([*pair, older], path)
    execution.main(args)
    cut, add, untouched = decision_v2.load_decisions(path)
    assert untouched == older
    assert cut["execution"] == add["execution"]
    assert cut["execution"]["status"] == "not_followed"
    assert cut["execution"]["source"] == "manual"
    assert cut["execution"]["detected_at"]

    # Cross-market swap decline (HK cut -> US add_only_on_trigger) also succeeds atomically.
    cross_pair = [
        dict(pair[0], ticker="07709", leg="HK", decision_group_id="swap-3"),
        dict(pair[1], ticker="SKHY", leg="US", decision_group_id="swap-3"),
    ]
    decision_v2.write_decisions([*cross_pair, older], path)
    execution.main(args)
    hk_cut, us_add, untouched = decision_v2.load_decisions(path)
    assert untouched == older
    assert hk_cut["execution"] == us_add["execution"]
    assert hk_cut["execution"]["status"] == "not_followed"
    assert hk_cut["execution"]["source"] == "manual"
    assert hk_cut["execution"]["detected_at"]
