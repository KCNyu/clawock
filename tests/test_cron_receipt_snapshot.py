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
