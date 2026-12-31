import json

import pytest

from clawock.automation.runner_ledger import attempts


def test_attempts_interleaved_midnight_and_inflight(tmp_path):
    path = tmp_path / "ledger"
    assert not list(attempts(path, "job"))
    rows = [
        ("a", "start", 15),
        ("b", "start", 15),
        ("b", "skip", 15),
        ("c", "start", 16),
        ("a", "end", 16),
    ]
    path.write_text(
        "null\n"
        + "".join(
            json.dumps(
                dict(job="job", tag=tag, event=event, ts=f"2026-12-11T{h}:00:00Z")
            )
            + "\n"
            for tag, event, h in rows
        )
        + '{"partial":'
    )
    assert not list(attempts(path, "other"))
    a, c = attempts(path, "job")
    assert a[0] == "a" and a[2][0].hour == 16
    assert c[0] == "c" and c[2] is None
    (local,) = attempts(path, "job", day="2026-12-11")
    assert local[0] == "a" and local[2] is None


def test_submit_timings_keep_publication_out_of_channel_time(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from clawock.harness.pipeline import _phase_timings
    from clawock.reporting import run

    cases = [
        ({"timings_s": {"publication_s": 3, "delivery_s": 0}}, (3, 0)),
        (
            {
                "timings_seconds": {
                    "dashboard_build": 4,
                    "delivery": 9,
                    "channel_send": 5,
                }
            },
            (4, 5),
        ),
        ({"timings_seconds": {"dashboard_build": 4, "runtime_push": 2}}, (6, None)),
        ({}, (None, None)),
    ]
    args = SimpleNamespace(job="job", ledger=tmp_path / "ledger")
    for receipt, expected in cases:
        timings = _phase_timings(receipt)
        assert (timings.get("publication_s"), timings.get("delivery_s")) == expected
        row = dict(status="pass", timings_s=timings)
        monkeypatch.setattr(run, "_clawock", lambda *a: (0, row, ""))
        run._run_phase(args, "test", "submit", [], 10, after_revise=True)
        event = json.loads(args.ledger.read_text().splitlines()[-1])
        assert event.get("timings_s", {}) == timings
        assert event["after_revise"] and event["elapsed_s"] >= 0


@pytest.mark.parametrize("revision", ["write", "intraday_retry_result", "brief_retry_result"])
def test_benchmark_uses_weighted_hit_and_counts_revisions_once(tmp_path, revision):
    import pytest

    from ops.host.report_run_benchmark import regressions, summarize

    path = tmp_path / "ledger"
    for i in range(4):
        usage = dict(cost_usd_list=0.01, input_tokens=1, cache_read_tokens=i)
        with path.open("a") as f:
            for stage in (
                "start",
                "prepare",
                "write",
                "submit",
                revision,
                "submit",
                "end",
            ):
                row = dict(
                    tag=str(i),
                    job="job",
                    event=stage,
                    exit=0,
                    elapsed_s=1,
                    normalized_usage=usage,
                    ts="2026-12-01T12:00:00Z",
                    after_revise=stage == "write",
                    status="revise" if stage == "submit" else "ok",
                )
                f.write(json.dumps(row) + "\n")
        if i < 3:
            with pytest.raises(ValueError):
                summarize(path, "job")
    before = summarize(path, "job")
    assert before["hit_pct"] == 60 and before["revise"] == 1
    assert before["cost_usd"] == 0.02 and before["write_s"] == 2
    assert not regressions(before, before)
    for k in ("cost_usd", "fallback", "submit_s", "hit_pct"):
        assert regressions(before, dict(before, **{k: 0 if k == "hit_pct" else 9})) == [
            k
        ]


def test_benchmark_thresholds_cover_wall_stage_fallback_revise_cost_and_hit():
    from ops.host.report_run_benchmark import select_thresholds, threshold_violations

    doc = {
        "default": {"max_wall_s": 100, "min_hit_pct": 50, "max_cost_usd": 0.02},
        "jobs": {"job": {"max_fallback": 0.0, "max_revise": 0.25}},
    }
    thresholds = select_thresholds(doc, "job")
    metrics = dict(wall_s=90, hit_pct=60, cost_usd=0.01, fallback=0, revise=0)
    assert threshold_violations(metrics, thresholds) == []
    bad = dict(wall_s=101, hit_pct=49, cost_usd=0.03, fallback=1, revise=1)
    assert set(threshold_violations(bad, thresholds)) == {
        "max_wall_s", "min_hit_pct", "max_cost_usd", "max_fallback", "max_revise"
    }
    with pytest.raises(ValueError):
        threshold_violations(metrics, {"unknown": 1})


def test_ledger_streams_records_without_a_second_full_copy(tmp_path, monkeypatch):
    path = tmp_path / "ledger"
    event = dict(job="job", ts="2026-12-12T12:00:00Z", tag="a", event="start")
    path.write_text(json.dumps(event) + "\r\n" + json.dumps(dict(event, event="end")))
    monkeypatch.setattr(type(path), "read_text", lambda *a, **k: pytest.fail("whole ledger read"))
    (row,) = attempts(path, "job")
    assert row[2][1]["event"] == "end"
