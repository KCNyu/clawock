"""An independent snapshot preserves the slot evidence used by off-host CI."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops" / "publish"))
from cron_receipts import BUILD, HEARTBEATS, OUTCOMES, decode, encode  # noqa: E402

NOW = datetime(2026, 12, 4, 7, 17, tzinfo=timezone.utc)


@pytest.fixture
def snapshot():
    slot = "2026-12-04T10:00:00+08:00"
    return {
        HEARTBEATS: json.dumps({"schema_version": 1, "events": [
            {"job": "盘中盯盘", "slot": slot, "state": "completed",
             "wechat_sent": False, "telegram_sent": True, "data_plane_status": "published"},
        ]}),
        OUTCOMES: json.dumps({"schema_version": 1, "records": [
            {"job": "盘中盯盘", "slot": slot, "final_product": {"status": "degraded"},
             "stages": {"postflight": {"status": "warning", "data_plane_status": "published"}}},
        ], "degradations": [{"kind": "data_plane_publish_failed", "count": 1}]}),
        BUILD: '{"ok":false,"build_ok":true,"publish_ok":false}',
    }


def test_receipts_preserve_slot_errors_delivery_and_build_result(snapshot):
    value = encode(snapshot, now=NOW)
    assert decode(value, now=NOW + timedelta(minutes=20)) == snapshot


def test_stale_or_malformed_snapshot_is_refused(snapshot):
    value = encode(snapshot, now=NOW)
    with pytest.raises(ValueError, match="stale"):
        decode(value, now=NOW + timedelta(minutes=46))
    with pytest.raises(ValueError, match="invalid"):
        decode(value[:40], now=NOW)
    del snapshot[HEARTBEATS]
    with pytest.raises(KeyError):
        encode(snapshot, now=NOW)


def test_dreaming_health_crosses_snapshot_as_counts_only(snapshot):
    from clawock.automation import dreaming_health

    now = datetime(2026, 12, 5, 18, tzinfo=timezone.utc)
    day = now.date()
    row = dict.fromkeys(dreaming_health.COUNTS, 0)
    row.update(status="failed", failed_stages=1, approved=1, rejected=3, ranking_pending=2)
    receipts = {"2026-12-05": row}
    snapshot[dreaming_health.RECEIPT] = json.dumps(receipts)
    assert decode(encode(snapshot, now=now), now=now) == snapshot
    result = dreaming_health.judge(receipts, day=day, now=now)
    assert result["state"] == "failed"
    assert result["failed_runs_7d"] == 1
    assert result["approval_rate_7d"] == 0.25
    assert dreaming_health.judge({}, day=day, now=now)["state"] == "failed"
    assert dreaming_health.judge({}, day=day, now=now.replace(hour=5))["state"] == "idle"
    with pytest.raises(ValueError):
        dreaming_health.validate({"2026-12-05": {**row, "private_candidate": "never exported"}})


def test_expired_waiting_review_is_visible_and_legacy_history_still_loads():
    from clawock.automation import dreaming_health

    now = datetime(2026, 12, 5, 18, tzinfo=timezone.utc)
    day = now.date()
    row = dict.fromkeys(dreaming_health.REQUIRED_COUNTS, 0)
    row.update(status="ok", ranking_pending=1)
    history = {day.isoformat(): row}
    assert dreaming_health.judge(dreaming_health.validate(history), day=day, now=now)["state"] == "ok"
    row["expired_pending_approvals"] = 1
    result = dreaming_health.judge(dreaming_health.validate(history), day=day, now=now)
    assert result["state"] == "degraded"
    assert "expired pending approvals=1" in result["detail"]
