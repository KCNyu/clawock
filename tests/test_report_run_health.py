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
    assert result["ok"] == (state in {"closed", "channel_confirmed"})
    assert not audit(rows, "other", slot, now)["ok"]
    assert not audit(rows, "job", now, now)["ok"]
    assert not audit(rows + rows, "job", slot, now)["ok"]
    assert not audit(rows + ["{"], "job", slot, now)["ok"]
