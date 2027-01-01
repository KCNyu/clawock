from datetime import datetime
import json

import pytest

from ops.host.report_run_health import audit


@pytest.mark.parametrize("events,state", [
    ([], "unfinished"),
    ([dict(event="skip")], "locked"),
    ([dict(event="end", exit=2)], "failed"),
    ([dict(event="prepare", status="market_closed", exit=0), dict(event="end", exit=0)], "closed"),
    ([dict(event="submit", status="pass", exit=0, delivery={"delivered": "full report"}),
      dict(event="end", exit=0)], "unconfirmed"),
    ([dict(event="submit", status="pass", exit=0, delivery={"telegram_sent": True}),
      dict(event="end", exit=0)], "channel_confirmed"),
])
def test_slot_audit(events, state):
    slot = datetime.fromisoformat("2026-12-14T13:33:00+08:00")
    now = datetime.fromisoformat("2026-12-14T13:53:00+08:00")
    rows = [json.dumps(dict(tag="a", job="job", ts="2026-12-14T05:33:01+00:00", **e))
            for e in [dict(event="start"), *events]]
    result = audit(rows, "job", slot, now)
    assert result["states"] == [state]
    assert result["prior_failures"] == []
    assert result["ok"] == (state in {"closed", "channel_confirmed"})
    assert not audit(rows, "other", slot, now)["ok"]
    assert not audit(rows, "job", now, now)["ok"]
    assert not audit(rows + rows, "job", slot, now)["ok"]
    assert not audit(rows + ["{"], "job", slot, now)["ok"]


def test_slot_audit_passes_when_rerun_succeeds_after_prior_failure():
    slot = datetime.fromisoformat("2026-12-14T13:33:00+08:00")
    now = datetime.fromisoformat("2026-12-14T15:53:00+08:00")

    def attempt(tag, ts_start, ts_end, events):
        return [
            json.dumps(dict(tag=tag, job="港股午后快报", ts=ts_start, event="start")),
            *(json.dumps(dict(tag=tag, job="港股午后快报", ts=ts_end, **e)) for e in events),
        ]

    failed = attempt("a1", "2026-12-14T05:33:01+00:00", "2026-12-14T05:34:13+00:00", [
        dict(event="submit", status="input_error", exit=2, delivery={"wechat_sent": False}),
        dict(event="end", exit=2),
    ])
    confirmed = attempt("a2", "2026-12-14T06:11:18+00:00", "2026-12-14T06:14:03+00:00", [
        dict(event="submit", status="warn", exit=0, delivery={"wechat_sent": True, "telegram_sent": False}),
        dict(event="end", exit=0),
    ])
    locked = attempt("a3", "2026-12-14T06:12:00+00:00", "2026-12-14T06:12:00+00:00", [
        dict(event="skip", reason="locked"),
    ])

    # Rerun succeeded after first failure: ok=True, prior_failures=["failed"].
    res = audit(failed + confirmed, "港股午后快报", slot, now)
    assert res["ok"] is True
    assert res["states"] == ["failed", "channel_confirmed"]
    assert res["prior_failures"] == ["failed"]
    assert res["invalid"] == 0

    # Concurrent locked skip after a confirmed attempt still passes.
    res_locked = audit(failed + confirmed + locked, "港股午后快报", slot, now)
    assert res_locked["ok"] is True
    assert res_locked["prior_failures"] == ["failed"]

    # Invalid line still fails even if last attempt succeeded.
    res_invalid = audit(failed + confirmed + ["{bad"], "港股午后快报", slot, now)
    assert res_invalid["ok"] is False
    assert res_invalid["invalid"] == 1

    # Failure AFTER a previous success still fails (last effective attempt is failed).
    res_regressed = audit(confirmed + failed, "港股午后快报", slot, now)
    assert res_regressed["ok"] is False
    assert res_regressed["prior_failures"] == []

    # Two consecutive failures stay failed with first failure in prior_failures.
    failed2 = attempt("a4", "2026-12-14T06:20:00+00:00", "2026-12-14T06:21:00+00:00", [
        dict(event="end", exit=2),
    ])
    res_two_fail = audit(failed + failed2, "港股午后快报", slot, now)
    assert res_two_fail["ok"] is False
    assert res_two_fail["prior_failures"] == ["failed"]


def test_interleaved_trace_is_allowlisted_and_cannot_reopen_terminal_attempt():
    now = datetime.fromisoformat("2026-12-14T13:53:00+08:00")

    def row(tag, event, **fields):
        return json.dumps(dict(tag=tag, job="job", ts=now.isoformat(), event=event, **fields))

    rows = [row("private", "start"), row("b", "start"), row("b", "skip"),
            row("private", "private-text"), row("private", "prepare", status="market_closed", exit=0),
            row("private", "end", exit=0)]
    result = audit(rows, "job", now, now, trace=True)
    assert result["ok"] and result["states"] == ["closed", "locked"]
    assert result["stage_traces"] == [["start", "other", "prepare", "end"], ["start", "skip"]]
    assert "private" not in json.dumps(result)
    assert "stage_traces" not in audit(rows, "job", now, now)
    for bad in [row("private", "end", exit=0), row(None, "start"), row("c", [])]:
        assert not audit(rows + [bad], "job", now, now)["ok"]
    assert not audit(rows[:-1] + [row("private", "end", exit=False)], "job", now, now)["ok"]
