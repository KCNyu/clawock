import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]

from clawock.automation import workflow_outcomes as outcomes  # noqa: E402
from clawock.publish.outcomes import summarize_records  # noqa: E402


# Every write prunes the ledger against KEEP_HOURS, so a slot literal is only
# usable while it is inside that window: from 2026-07-28 these fixed 07-24
# slots were pruned between one record_stage call and the next, and each test
# read back a record holding only its own last stage. Freezing "now" beside the
# slots keeps the fixtures readable and makes the assertions time-independent —
# see clawock-no-live-numbers-in-static-copy.
FROZEN_NOW = datetime(2026, 7, 24, 23, 0, tzinfo=outcomes.HKT)


def _isolate(tmp_path, monkeypatch):
    # Isolate the WORKSPACE, not three individual paths. The ledger used to
    # freeze its paths at import from `Path.cwd()`, so patching the constants
    # was the only seam available — and any production caller that named a
    # different workspace was ignored, which is how #816's stray
    # `assets/data/workflow-outcomes.json` got written into the real checkout.
    # The paths resolve per call now, so `CLAWOCK_WORKSPACE` is the real seam.
    workspace = tmp_path / "ws"
    (workspace / "memory" / ".tmp").mkdir(parents=True, exist_ok=True)
    (workspace / "assets" / "data").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(workspace))
    monkeypatch.setattr(
        outcomes,
        "_now",
        lambda at=None: (at or FROZEN_NOW)
        if (at or FROZEN_NOW).tzinfo
        else at.replace(tzinfo=timezone.utc),
    )
    return workspace


def test_stages_remain_independent_and_primary_delivery_can_be_degraded(
    tmp_path, monkeypatch
):
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T09:30:00+08:00"
    job = "港股开盘报告"

    outcomes.record_stage(job, "preflight", "success", slot=slot)
    outcomes.record_stage(job, "llm", "warning", slot=slot, reason="peer fetch")
    outcomes.record_stage(job, "postflight", "success", slot=slot)
    record = outcomes.record_stage(job, "primary_delivery", "success", slot=slot)

    assert record["final_product"]["status"] == "degraded"
    assert record["stages"]["preflight"]["status"] == "success"
    assert record["stages"]["llm"]["reason"] == "peer fetch"
    assert record["stages"]["watchdog_delivery"]["status"] == "unknown"


def test_preflight_failure_degrades_a_delivered_product(tmp_path, monkeypatch):
    # A failed preflight (e.g. unreadable context bundle) must never combine
    # with a successful primary delivery into a clean "success" verdict.
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T08:00:00+08:00"
    job = "盘前深度简报"

    outcomes.record_stage(job, "preflight", "failed", slot=slot,
                          reason="brief context 解析失败")
    outcomes.record_stage(job, "llm", "success", slot=slot)
    outcomes.record_stage(job, "postflight", "success", slot=slot)
    record = outcomes.record_stage(job, "primary_delivery", "success", slot=slot)

    assert record["final_product"]["status"] == "degraded"


@pytest.mark.parametrize("preflight", ["pending", "unknown"])
def test_a_preflight_that_never_reported_degrades_a_delivered_product(
    tmp_path, monkeypatch, preflight
):
    # #2981: the 2026-10-13 brief shipped with preflight still `pending` and
    # was counted as a clean success that no counter named.
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T08:03:00+08:00"
    job = "盘前深度简报"

    if preflight == "pending":
        outcomes.record_stage(job, "preflight", "pending", slot=slot)
    outcomes.record_stage(job, "llm", "success", slot=slot)
    outcomes.record_stage(job, "postflight", "success", slot=slot)
    record = outcomes.record_stage(job, "primary_delivery", "success", slot=slot)

    assert record["stages"]["preflight"]["status"] == preflight
    assert record["final_product"] == {"status": "degraded", "reason": "preflight 未记录结果"}
    summary = summarize_records([record], hours=36, now=FROZEN_NOW + timedelta(minutes=30))
    assert [row["slot"] for row in summary["degraded_slots"]] == [slot]


def test_a_later_preflight_start_cannot_reset_a_recorded_outcome(tmp_path, monkeypatch):
    # #2960: a preflight re-run maps to the same daily slot; its start marker
    # replaced the shipped slot's `warning` with a bare `pending`, dropping the
    # diagnostics and filing the degraded slot as a clean success.
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T08:03:00+08:00"
    job = "盘前深度简报"

    outcomes.record_stage(job, "preflight", "pending", slot=slot)
    outcomes.record_stage(job, "preflight", "warning", slot=slot, issue_count=2,
                          context_generation_id="g1")
    outcomes.record_stage(job, "llm", "success", slot=slot)
    outcomes.record_stage(job, "postflight", "success", slot=slot)
    outcomes.record_stage(job, "primary_delivery", "success", slot=slot)
    record = outcomes.record_stage(job, "preflight", "pending", slot=slot,
                                   at=FROZEN_NOW + timedelta(hours=6))

    assert record["stages"]["preflight"]["status"] == "warning"
    assert record["stages"]["preflight"]["context_generation_id"] == "g1"
    assert record["final_product"]["status"] == "degraded"

    # The re-run's own outcome is a new fact and still lands, failures included.
    record = outcomes.record_stage(job, "preflight", "failed", slot=slot,
                                   reason="preflight_timeout",
                                   at=FROZEN_NOW + timedelta(hours=6, minutes=10))
    assert record["stages"]["preflight"]["reason"] == "preflight_timeout"


def test_a_backstop_outcome_never_replaces_the_runs_own(tmp_path, monkeypatch):
    # #2962: the supervisor files a dead collector's outcome only when the run
    # it supervised recorded none.
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T08:03:00+08:00"
    job = "盘前深度简报"
    started = FROZEN_NOW

    outcomes.record_stage(job, "preflight", "success", slot=slot,
                          at=started - timedelta(hours=6))
    outcomes.record_stage(job, "preflight", "pending", slot=slot, at=started)
    record = outcomes.record_stage(job, "preflight", "failed", slot=slot,
                                   reason="preflight_crashed", unless_terminal_since=started,
                                   at=started + timedelta(minutes=1))
    assert record["stages"]["preflight"]["reason"] == "preflight_crashed", (
        "an earlier run's outcome must not hide that this one died")

    outcomes.record_stage(job, "preflight", "failed", slot=slot, reason="context_budget",
                          at=started + timedelta(minutes=2))
    record = outcomes.record_stage(job, "preflight", "failed", slot=slot,
                                   reason="preflight_crashed", unless_terminal_since=started,
                                   at=started + timedelta(minutes=3))
    assert record["stages"]["preflight"]["reason"] == "context_budget"


def test_a_failed_postflight_degrades_a_delivered_product(tmp_path, monkeypatch):
    # #2283: the brief folds a data-plane push failure into postflight=failed;
    # the delivered slot stayed a green "success" on the schedule board.
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T08:00:00+08:00"
    job = "盘前深度简报"

    outcomes.record_stage(job, "preflight", "success", slot=slot)
    outcomes.record_stage(job, "llm", "success", slot=slot)
    outcomes.record_stage(job, "postflight", "failed", slot=slot,
                          data_plane_status="committed_local")
    record = outcomes.record_stage(job, "primary_delivery", "success", slot=slot)

    assert record["final_product"]["status"] == "degraded"
    assert record["stages"]["postflight"]["data_plane_status"] == "committed_local"


def test_a_landed_wechat_backstop_takes_the_slot_off_the_dropped_tally(tmp_path, monkeypatch):
    # #2272: the card named slots as "WeChat dropped, TG covered" that the
    # watchdog had already re-delivered on WeChat.
    from datetime import datetime, timezone
    from clawock.publish import outcomes as published

    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T10:00:00+08:00"
    at = datetime(2026, 7, 24, 2, 5, tzinfo=timezone.utc)
    outcomes.record_stage("盘中盯盘", "primary_delivery", "success", slot=slot, at=at,
                          wechat_ok=False, telegram_ok=True)

    def dropped():
        records = outcomes.load_ledger()["records"]
        return published.summarize_records(records, hours=36, now=at)[
            "wechat_dropped_telegram_covered"]

    assert dropped() == 1
    assert outcomes.record_wechat_backstop(slot=slot, at=at) == 1
    assert dropped() == 0
    primary = outcomes.load_ledger()["records"][0]["stages"]["primary_delivery"]
    assert primary["wechat_ok"] is False, "the primary's own result stays countable"


def test_a_degradation_note_does_not_publish_the_hosts_absolute_path(tmp_path, monkeypatch):
    # #2281: the row lands on a public branch.
    _isolate(tmp_path, monkeypatch)
    workspace = tmp_path / "ws"
    ledger = outcomes.note_degradation(
        None, "ledger_fallback_to_published",
        f"{workspace}/memory/.tmp/workflow-outcomes.json unreadable")
    detail = ledger[outcomes.DEGRADATIONS_KEY][-1]["detail"]
    assert str(tmp_path) not in detail
    assert detail.startswith("memory/.tmp/workflow-outcomes.json")


def test_readability_advisory_detail_does_not_degrade_a_delivered_product(
    tmp_path, monkeypatch
):
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T08:00:00+08:00"
    job = "盘前深度简报"
    readability = {
        "status": "advisory", "bytes": 29_109,
        "target_bytes": 28_000, "extreme_bytes": 40_000,
        "over_by_bytes": 1_109,
    }

    outcomes.record_stage(job, "preflight", "success", slot=slot)
    outcomes.record_stage(
        job, "llm", "success", slot=slot, readability=readability)
    outcomes.record_stage(
        job, "postflight", "success", slot=slot, readability=readability)
    record = outcomes.record_stage(
        job, "primary_delivery", "success", slot=slot)

    assert record["final_product"]["status"] == "success"
    assert record["stages"]["postflight"]["readability"] == readability
    assert outcomes.summarize(hours=100000)["counts"] == {"success": 1}


def test_an_artifact_both_delivery_routes_failed_to_send_is_failed(tmp_path, monkeypatch):
    """#1921: `artifact_only` means delivery is unconfirmed. A slot whose
    postflight succeeded but whose primary AND watchdog sends both failed is
    confirmed undelivered, and used to be filed as `artifact_only`."""
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T10:00:00+08:00"
    job = "盘中盯盘"
    for stage in ("preflight", "llm", "postflight"):
        outcomes.record_stage(job, stage, "success", slot=slot)
    record = outcomes.record_stage(job, "primary_delivery", "failed", slot=slot)
    # The watchdog has not had its turn: still only unconfirmed.
    assert record["final_product"]["status"] == "artifact_only"

    record = outcomes.record_stage(job, "watchdog_delivery", "failed", slot=slot)
    assert record["final_product"]["status"] == "failed"


def test_watchdog_recovery_does_not_erase_failed_primary_delivery(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T10:00:00+08:00"
    job = "盘中盯盘"

    outcomes.record_stage(job, "preflight", "success", slot=slot)
    outcomes.record_stage(job, "llm", "success", slot=slot)
    outcomes.record_stage(job, "postflight", "failed", slot=slot)
    outcomes.record_stage(job, "primary_delivery", "failed", slot=slot)
    record = outcomes.record_stage(job, "watchdog_delivery", "success", slot=slot)

    assert record["final_product"]["status"] == "recovered"
    assert record["stages"]["postflight"]["status"] == "failed"
    assert record["stages"]["primary_delivery"]["status"] == "failed"


def test_raw_error_is_reported_beside_usable_final_product(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T08:00:00+08:00"
    job = "盘前深度简报"
    outcomes.record_stage(job, "preflight", "success", slot=slot)
    outcomes.record_stage(job, "llm", "success", slot=slot)
    outcomes.record_stage(job, "postflight", "success", slot=slot)
    outcomes.record_stage(job, "primary_delivery", "success", slot=slot)

    ledger = json.loads(outcomes.local_path().read_text())
    ledger["records"][0]["raw_execution"] = {"status": "error"}
    outcomes.local_path().write_text(json.dumps(ledger))
    summary = outcomes.summarize(hours=100000)

    assert summary["counts"] == {"success": 1}
    assert summary["raw_error_but_product_usable"] == 1
    record = summary["recent"][0]
    assert record["raw_execution"]["status"] == "error"
    assert record["final_product"]["status"] == "success"


def test_heartbeat_bridge_maps_completed_and_watchdog_to_separate_stages(
    tmp_path, monkeypatch
):
    _isolate(tmp_path, monkeypatch)
    event = {
        "job": "美股盘中盯盘",
        "market": "us",
        "slot": "2026-07-24T22:00:00+08:00",
        "state": "completed",
        "postflight_status": "pass",
        "wechat_sent": False,
        "telegram_sent": True,
    }
    outcomes.record_from_heartbeat(event)
    outcomes.record_from_heartbeat(
        {
            "job": event["job"],
            "slot": event["slot"],
            "state": "watchdog_backstop",
            "telegram_sent": True,
        }
    )

    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["postflight"]["status"] == "success"
    assert record["stages"]["primary_delivery"]["status"] == "success"
    assert record["stages"]["watchdog_delivery"]["status"] == "success"
    assert record["final_product"]["status"] == "recovered"


def test_heartbeat_bridge_records_watchdog_not_required_on_completed_ok(
    tmp_path, monkeypatch
):
    _isolate(tmp_path, monkeypatch)
    slot = "2026-12-14T15:30:00+08:00"
    job = "盘中盯盘"
    outcomes.record_from_heartbeat(
        {"job": job, "market": "hk", "slot": slot, "state": "preflight_ok"}
    )
    outcomes.record_from_heartbeat(
        {
            "job": job,
            "market": "hk",
            "slot": slot,
            "state": "completed",
            "postflight_status": "pass",
            "data_plane_status": "published",
            "wechat_sent": True,
            "telegram_sent": True,
        }
    )
    assert outcomes.load_ledger()["records"][0]["stages"]["watchdog_delivery"]["status"] == "unknown"

    # Intraday watchdog confirms delivery is already covered (state=completed, watchdog_state=ok).
    outcomes.record_from_heartbeat(
        {
            "job": job,
            "market": "hk",
            "slot": slot,
            "state": "completed",
            "postflight_status": "pass",
            "data_plane_status": "published",
            "wechat_sent": True,
            "telegram_sent": True,
            "watchdog_state": "ok",
        }
    )
    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["watchdog_delivery"]["status"] == "not_required"
    assert record["stages"]["watchdog_delivery"]["action"] == "ok"
    assert record["final_product"]["status"] == "success"

    # A publish_failed slot whose watchdog confirms TG delivery also records not_required.
    pub_slot = "2026-12-14T15:00:00+08:00"
    outcomes.record_from_heartbeat(
        {
            "job": job,
            "market": "hk",
            "slot": pub_slot,
            "state": "publish_failed",
            "postflight_status": "pass",
            "data_plane_status": "committed_local",
            "wechat_sent": True,
            "telegram_sent": True,
            "watchdog_state": "ok",
        }
    )
    pub_rec = next(r for r in outcomes.load_ledger()["records"] if r["slot"] == pub_slot)
    assert pub_rec["stages"]["watchdog_delivery"]["status"] == "not_required"
    assert pub_rec["final_product"]["status"] == "degraded"

    # An ok watchdog pass must never overwrite an earlier watchdog recovery.
    rec_slot = "2026-12-14T14:30:00+08:00"
    outcomes.record_from_heartbeat(
        {
            "job": job,
            "market": "hk",
            "slot": rec_slot,
            "state": "watchdog_backstop",
            "telegram_sent": True,
        }
    )
    outcomes.record_from_heartbeat(
        {
            "job": job,
            "market": "hk",
            "slot": rec_slot,
            "state": "completed",
            "postflight_status": "pass",
            "wechat_sent": True,
            "telegram_sent": True,
            "watchdog_state": "ok",
        }
    )
    rec = next(r for r in outcomes.load_ledger()["records"] if r["slot"] == rec_slot)
    assert rec["stages"]["watchdog_delivery"]["status"] == "success"
    assert rec["final_product"]["status"] == "recovered"


def test_heartbeat_bridge_preserves_data_only_fallback_as_degraded(
    tmp_path, monkeypatch
):
    _isolate(tmp_path, monkeypatch)
    outcomes.record_from_heartbeat(
        {
            "job": "美股盘中盯盘",
            "market": "us",
            "slot": "2026-07-24T22:00:00+08:00",
            "state": "completed",
            "postflight_status": "fail",
            "data_plane_status": "published",
            "wechat_sent": True,
            "telegram_sent": True,
        }
    )

    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["llm"]["status"] == "failed"
    assert record["stages"]["postflight"]["status"] == "warning"
    assert record["stages"]["primary_delivery"]["status"] == "success"
    assert record["final_product"]["status"] == "degraded"


def test_heartbeat_bridge_marks_data_publish_failure_as_postflight_warning(
    tmp_path, monkeypatch
):
    _isolate(tmp_path, monkeypatch)
    outcomes.record_from_heartbeat(
        {
            "job": "美股盘中盯盘",
            "slot": "2026-07-24T22:00:00+08:00",
            "state": "completed",
            "postflight_status": "pass",
            "data_plane_status": "rebuild_failed",
            "wechat_sent": True,
        }
    )

    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["llm"]["status"] == "success"
    assert record["stages"]["postflight"]["status"] == "warning"
    assert record["final_product"]["status"] == "degraded"


def test_heartbeat_bridge_maps_the_publish_failed_state_like_completed(
    tmp_path, monkeypatch
):
    """intraday_postflight emits state='publish_failed' when the sends landed
    but the data plane did not publish. That state used to fall through every
    bridge branch, so a slot kcn actually received kept no llm/postflight/
    primary evidence and its final_product stayed pending forever (#1005)."""
    _isolate(tmp_path, monkeypatch)
    outcomes.record_from_heartbeat(
        {
            "job": "美股盘中盯盘",
            "market": "us",
            "slot": "2026-07-24T22:00:00+08:00",
            "state": "publish_failed",
            "postflight_status": "pass",
            "data_plane_status": "committed_local",
            "wechat_sent": True,
            "telegram_sent": True,
        }
    )

    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["llm"]["status"] == "success"
    assert record["stages"]["postflight"]["status"] == "warning"
    assert record["stages"]["primary_delivery"]["status"] == "success"
    assert record["final_product"]["status"] == "degraded"


def test_a_send_claim_declined_process_never_files_the_primary_verdict(
    tmp_path, monkeypatch
):
    """A process claim_send refused is not a witness of the delivery: filing its
    wechat_sent=False as a verdict overwrote the concurrent claim holder's
    success whenever the declined process's slow commit work let it write last
    (#1006). Its llm/postflight evidence still counts; only the primary verdict
    is left to the process that actually sent."""
    _isolate(tmp_path, monkeypatch)
    outcomes.record_from_heartbeat(
        {
            "job": "美股盘中盯盘",
            "market": "us",
            "slot": "2026-07-24T22:00:00+08:00",
            "state": "completed",
            "postflight_status": "pass",
            "wechat_sent": False,
            "send_claim_declined": True,
        }
    )

    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["llm"]["status"] == "success"
    assert record["stages"]["primary_delivery"]["status"] == "unknown"


@pytest.mark.parametrize("holder_last", [True, False])
def test_the_claim_holders_failed_send_is_filed_even_after_a_declined_write(
    tmp_path, monkeypatch, holder_last
):
    """#1916: both processes write the same slot through cron_heartbeat, whose
    merge kept every earlier non-None field. The declined process's flag rode
    into the holder's write, so the holder's failed send was filed as
    `unknown`. The reverse order must still leave the verdict to the holder
    (#1006)."""
    from clawock.automation import cron_heartbeat

    workspace = _isolate(tmp_path, monkeypatch)
    local = workspace / "memory" / ".tmp" / "cron-heartbeats.json"
    monkeypatch.setattr(cron_heartbeat, "WS", workspace)
    monkeypatch.setattr(cron_heartbeat, "LOCAL_PATH", local)
    monkeypatch.setattr(cron_heartbeat, "PUBLIC_PATH",
                        workspace / "assets" / "data" / "cron-heartbeats.json")
    slot = "2026-07-24T10:30:00+08:00"
    common = dict(job_name="盘中盯盘", slot=slot, at=FROZEN_NOW,
                  postflight_status="pass", telegram_sent=False)
    declined = dict(wechat_sent=False, send_claim_declined=True)
    holder = dict(wechat_sent=False, send_claim_declined=None)
    for fields in ((declined, holder) if holder_last else (holder, declined)):
        cron_heartbeat.record("hk", "completed", **common, **fields)

    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["primary_delivery"]["status"] == "failed"


def test_a_declined_flag_does_not_suppress_a_confirmed_delivery(
    tmp_path, monkeypatch
):
    _isolate(tmp_path, monkeypatch)
    outcomes.record_from_heartbeat(
        {
            "job": "美股盘中盯盘",
            "market": "us",
            "slot": "2026-07-24T22:00:00+08:00",
            "state": "completed",
            "postflight_status": "pass",
            "wechat_sent": False,
            "telegram_sent": True,
            "send_claim_declined": True,
        }
    )

    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["primary_delivery"]["status"] == "success"
    assert record["stages"]["primary_delivery"]["channel"] == "telegram"


def test_market_closed_is_a_skipped_product_not_a_failure(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    record = outcomes.record_stage(
        "港股收盘报告",
        "preflight",
        "skipped",
        slot="2026-07-24T16:00:00+08:00",
        reason="holiday",
    )

    assert record["final_product"]["status"] == "skipped"


def test_reconcile_adds_raw_error_without_changing_final_product(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T08:00:00+08:00"
    job = "盘前深度简报"
    for stage in ("preflight", "llm", "postflight", "primary_delivery"):
        outcomes.record_stage(job, stage, "success", slot=slot)

    from clawock.providers import openclaw

    run_at_ms = int(
        outcomes.datetime.fromisoformat(slot).timestamp() * 1000
    )

    monkeypatch.setattr(
        openclaw,
        "read_jobs",
        lambda _source: openclaw.CronRead(
            [{"id": "brief-id", "name": job}], "sqlite"
        ),
    )
    monkeypatch.setattr(
        openclaw,
        "read_runs",
        lambda _job_id, _source: openclaw.CronRead([{
                "runAtMs": run_at_ms,
                "ts": run_at_ms + 1000,
                "status": "error",
                "error": "private provider detail",
            }], "sqlite"),
    )

    assert outcomes.reconcile_raw_execution() is True
    record = outcomes.load_ledger()["records"][0]
    assert record["raw_execution"] == {
        "status": "error",
        "run_at_ms": run_at_ms,
        "finished_at_ms": run_at_ms + 1000,
        "run_id": None,
        "error_present": True,
    }
    assert record["final_product"]["status"] == "success"
    assert "private provider detail" not in outcomes.local_path().read_text()


def test_slots_older_than_the_retention_window_are_pruned(tmp_path, monkeypatch):
    """The behaviour the frozen clock above exists to keep out of the way.

    Pruning on write is what bounds the ledger; it is also what silently ate
    the stage history of any test whose slot drifted past KEEP_HOURS. Both
    offsets are derived from KEEP_HOURS deliberately: the claim under test is
    that a write prunes at all, not that the window is 96 hours, so retuning
    the window must not turn this red.
    """
    _isolate(tmp_path, monkeypatch)
    fresh = (FROZEN_NOW - timedelta(hours=2)).isoformat()
    expired = (FROZEN_NOW - timedelta(hours=outcomes.KEEP_HOURS + 2)).isoformat()

    outcomes.record_stage("盘前深度简报", "preflight", "success", slot=expired)
    outcomes.record_stage("盘中盯盘", "preflight", "success", slot=fresh)

    slots = [record["slot"] for record in outcomes.load_ledger()["records"]]
    assert slots == [fresh]


def test_dashboard_renderer_labels_raw_and_final_status_separately():
    renderer = (ROOT / "site" / "assets" / "js" / "dashboard.hero.js").read_text()

    assert "执行=${raw} / 成品=${final}" in renderer
    assert "可读性=${readability.status}" in renderer
    assert "raw_error_but_product_usable" in renderer


# ── #763: the recorder's own failure path ────────────────────────────────────

def test_a_recorder_failure_warns_instead_of_breaking_the_caller(
    tmp_path, monkeypatch, capsys
):
    """record_stage promises it "never lets observability break a job".

    Until 2026-08-19 the module had no `import sys`, so both except handlers
    raised NameError and did the exact opposite: a bad argument took the calling
    postflight down with it. Mutation check: remove `import sys` and this test
    fails on the raised NameError, not on the assertion.
    """
    workspace = _isolate(tmp_path, monkeypatch)
    assert outcomes.record_stage("港股开盘报告", "llm", "not-a-real-status") == {}
    # stderr is where this used to end. It now also lands in the ledger, which
    # is the surface that publishes (#1214) — asserted on the row, because the
    # warning text is prose and the row is the contract.
    assert "stage_not_recorded" in capsys.readouterr().err
    rows = _degradations(workspace)
    assert [row["kind"] for row in rows] == ["stage_not_recorded"], rows
    assert "港股开盘报告/llm" in rows[0]["detail"]


def test_reconciliation_failure_also_only_warns(tmp_path, monkeypatch, capsys):
    ws = _isolate(tmp_path, monkeypatch)
    receipts = ws / "memory" / ".tmp"
    monkeypatch.setattr(
        outcomes, "load_ledger", lambda: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    (receipts / "brief-sent-2026-07-24.json").write_text(
        json.dumps({"sent_ok": True})
    )
    # Still broad, still non-fatal: `publish()` runs inside
    # `rebuild_dashboard`'s own try, so letting this raise would trade "a
    # receipt was not reconciled" for "the dashboard was not published" (#1214).
    assert outcomes.reconcile_delivery_receipts() == 0
    assert "delivery_reconcile_skipped" in capsys.readouterr().err
    rows = _degradations(ws)
    assert [row["kind"] for row in rows] == ["delivery_reconcile_skipped"], rows
    # The exception type is in the detail, so a defect reads as a defect
    # instead of as a quiet nothing.
    assert "RuntimeError" in rows[0]["detail"], rows[0]


# ── #764: advisory-only findings are not a degraded product ──────────────────

def _record_slot(job, slot, *, llm_status, **llm_details):
    outcomes.record_stage(job, "preflight", "success", slot=slot)
    outcomes.record_stage(job, "llm", llm_status, slot=slot, **llm_details)
    outcomes.record_stage(
        job, "postflight", "warning", slot=slot,
        data_plane_status="published", **llm_details,
    )
    return outcomes.record_stage(
        job, "primary_delivery", "success", slot=slot,
    )


def test_advisory_only_slot_is_not_filed_as_degraded(tmp_path, monkeypatch):
    """The delivered report carried no banner, so the ledger must not say degraded.

    validation.split_advisory guarantees an advisory-only finding never reaches
    the banner: the reader gets a clean report plus one non-blocking ℹ️ line.
    Filing that as "degraded generation/input" made the ledger contradict what
    was delivered on 21 of 64 slots over 2026-08-17..19.
    """
    _isolate(tmp_path, monkeypatch)
    record = _record_slot(
        "港股收盘报告", "2026-07-24T16:00:00+08:00",
        llm_status="warning", issue_count=1, escalating_count=0, advisory_count=1,
    )
    assert record["final_product"]["status"] == "success"
    # Detected, never silenced: the finding is still countable on the stage.
    assert record["stages"]["llm"]["advisory_count"] == 1
    assert record["stages"]["llm"]["status"] == "warning"


def test_an_escalating_finding_still_degrades_the_slot(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    record = _record_slot(
        "港股收盘报告", "2026-07-24T16:00:00+08:00",
        llm_status="warning", issue_count=2, escalating_count=1, advisory_count=1,
    )
    assert record["final_product"]["status"] == "degraded"


def test_a_writer_that_reports_no_split_keeps_the_conservative_reading(
    tmp_path, monkeypatch
):
    """No escalating_count means nobody audited it — stay degraded."""
    _isolate(tmp_path, monkeypatch)
    record = _record_slot(
        "港股收盘报告", "2026-07-24T16:00:00+08:00",
        llm_status="warning", issue_count=1,
    )
    assert record["final_product"]["status"] == "degraded"


def test_an_unpublished_data_plane_degrades_even_when_findings_are_advisory(
    tmp_path, monkeypatch
):
    """The advisory exemption is about findings, not about a failed publish."""
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T16:00:00+08:00"
    job = "港股收盘报告"
    outcomes.record_stage(job, "preflight", "success", slot=slot)
    outcomes.record_stage(
        job, "llm", "warning", slot=slot, escalating_count=0, advisory_count=1
    )
    outcomes.record_stage(
        job, "postflight", "warning", slot=slot,
        data_plane_status="stale", escalating_count=0, advisory_count=1,
    )
    record = outcomes.record_stage(job, "primary_delivery", "success", slot=slot)
    assert record["final_product"]["status"] == "degraded"


# ── #765: a delivered slot must not stay `pending` because the sender died ───

def _receipts(tmp_path, monkeypatch):
    """The isolated workspace's own receipt directory.

    Receipts have to sit where the ledger looks for them, and since #816 that
    is `<workspace>/memory/.tmp` resolved per call — not a path the test picks
    and patches in.
    """
    return _isolate(tmp_path, monkeypatch) / "memory" / ".tmp"


def test_a_receipt_reconciles_a_slot_whose_sender_was_killed_after_the_send(
    tmp_path, monkeypatch
):
    """2026-08-19 13:30: `exec` SIGTERM'd postflight 35s after WeChat had landed.

    The stages that prove delivery are written at the end of main(), after
    commit + dashboard + data-plane publish, so the ledger kept claiming
    `pending` for a report kcn had already received. The receipt written at send
    time is the durable evidence; reconciliation reads it.
    """
    _isolate(tmp_path, monkeypatch)
    tmp = _receipts(tmp_path, monkeypatch)
    slot = "2026-07-24T13:30:00+08:00"
    job = "港股午后快报"
    outcomes.record_stage(job, "preflight", "success", slot=slot)
    outcomes.record_stage(
        job, "llm", "warning", slot=slot, escalating_count=0, advisory_count=1
    )
    assert outcomes.load_ledger()["records"][0]["final_product"]["status"] == "pending"

    (tmp / "report-sent-hk-pm-2026-07-24.json").write_text(
        json.dumps({"sent_ok": True, "tg_ok": True, "market": "hk", "phase": "pm"})
    )
    assert outcomes.reconcile_delivery_receipts() == 1
    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["primary_delivery"]["status"] == "success"
    assert record["stages"]["primary_delivery"]["source"] == "delivery_receipt"
    # The receipt carries the per-channel facts (#968): the reconciled stage
    # must name them, not fold them back into "wechat_or_telegram".
    assert record["stages"]["primary_delivery"]["channel"] == "wechat+telegram"
    assert record["stages"]["primary_delivery"]["wechat_ok"] is True
    assert record["stages"]["primary_delivery"]["telegram_ok"] is True
    assert record["final_product"] == {"status": "degraded", "reason": "postflight 未记录结果"}


def test_reconciliation_records_a_failed_send_as_failed(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    tmp = _receipts(tmp_path, monkeypatch)
    slot = "2026-07-24T08:00:00+08:00"
    outcomes.record_stage("盘前深度简报", "preflight", "success", slot=slot)
    (tmp / "brief-sent-2026-07-24.json").write_text(
        json.dumps({"sent_ok": False, "tg_ok": False})
    )
    assert outcomes.reconcile_delivery_receipts() == 1
    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["primary_delivery"]["status"] == "failed"


def test_the_summary_names_the_slot_that_only_half_shipped(tmp_path, monkeypatch):
    """「1 档成品恢复或降级」答不出是哪一档（kcn 2026-08-25）。

    点名不能靠 ``recent`` —— 它是按时间截断的尾巴，忙日里 16 条全是盘中盯盘，
    当天唯一那次 recovered 早被挤出去了。全窗口扫一遍、单独出一张有上限的表，
    才是「哪一档」这个问题的答案。
    """
    from clawock.publish.outcomes import summarize_records

    now = datetime(2026, 7, 24, 20, 0, tzinfo=outcomes.HKT)
    records = [
        {"job": "港股收盘报告", "slot": "2026-07-24T16:00:00+08:00",
         "final_product": {"status": "recovered"}},
    ] + [
        # 16 条更晚的正常槽位：足够把上面那条挤出 recent 尾巴。
        {"job": "盘中盯盘", "slot": f"2026-07-24T17:{minute:02d}:00+08:00",
         "final_product": {"status": "success"}}
        for minute in range(0, 32, 2)
    ]

    summary = summarize_records(records, hours=36, now=now)

    assert all(row["job"] != "港股收盘报告" for row in summary["recent"]), (
        "fixture no longer exercises the case: the soft slot still fits in recent")
    assert summary["degraded_slots"] == [
        {"job": "港股收盘报告", "slot": "2026-07-24T16:00:00+08:00",
         "status": "recovered", "reason": ""},
    ]


def test_a_reconciled_wechat_drop_is_counted_by_the_summary(tmp_path, monkeypatch):
    """#771's count reads wechat_ok/telegram_ok flags. A reconciled slot whose
    receipt says WeChat failed and Telegram carried it must land in
    `wechat_dropped_telegram_covered`, not vanish behind a constant string."""
    from clawock.publish.outcomes import summarize_records

    _isolate(tmp_path, monkeypatch)
    tmp = _receipts(tmp_path, monkeypatch)
    slot = "2026-07-24T13:30:00+08:00"
    job = "港股午后快报"
    outcomes.record_stage(job, "preflight", "success", slot=slot)
    outcomes.record_stage(job, "llm", "success", slot=slot)
    (tmp / "report-sent-hk-pm-2026-07-24.json").write_text(
        json.dumps({"sent_ok": False, "tg_ok": True, "market": "hk", "phase": "pm"})
    )
    assert outcomes.reconcile_delivery_receipts() == 1
    summary = summarize_records(
        outcomes.load_ledger()["records"], hours=36,
        now=datetime(2026, 7, 24, 20, 0, tzinfo=outcomes.HKT),
    )
    assert summary["wechat_dropped_telegram_covered"] == 1
    # 数得出还要点得出：卡片逐项要写「掉的是哪一档、几点的」。
    assert summary["wechat_dropped_slots"] == [{"job": job, "slot": slot}]


def test_reconciliation_never_invents_a_slot_the_ledger_is_not_tracking(
    tmp_path, monkeypatch
):
    """A receipt is evidence about a tracked slot, not licence to create one."""
    _isolate(tmp_path, monkeypatch)
    tmp = _receipts(tmp_path, monkeypatch)
    (tmp / "report-sent-hk-close-2026-07-24.json").write_text(
        json.dumps({"sent_ok": True, "market": "hk", "phase": "close"})
    )
    assert outcomes.reconcile_delivery_receipts() == 0
    assert outcomes.load_ledger()["records"] == []


def test_reconciliation_never_overwrites_a_verdict_the_ledger_already_has(
    tmp_path, monkeypatch
):
    """A watchdog or a later run knows more than a receipt file does."""
    _isolate(tmp_path, monkeypatch)
    tmp = _receipts(tmp_path, monkeypatch)
    slot = "2026-07-24T13:30:00+08:00"
    job = "港股午后快报"
    outcomes.record_stage(job, "preflight", "success", slot=slot)
    outcomes.record_stage(job, "primary_delivery", "failed", slot=slot)
    (tmp / "report-sent-hk-pm-2026-07-24.json").write_text(
        json.dumps({"sent_ok": True, "market": "hk", "phase": "pm"})
    )
    assert outcomes.reconcile_delivery_receipts() == 0
    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["primary_delivery"]["status"] == "failed"


def test_no_receipt_means_the_slot_stays_pending(tmp_path, monkeypatch):
    """`pending` is the honest answer when nothing proves delivery."""
    _isolate(tmp_path, monkeypatch)
    _receipts(tmp_path, monkeypatch)
    slot = "2026-07-24T13:30:00+08:00"
    outcomes.record_stage("港股午后快报", "preflight", "success", slot=slot)
    assert outcomes.reconcile_delivery_receipts() == 0
    record = outcomes.load_ledger()["records"][0]
    assert record["final_product"]["status"] == "pending"


def test_an_intraday_receipt_reconciles_its_own_named_slot(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    tmp = _receipts(tmp_path, monkeypatch)
    slot = "2026-07-24T10:30:00+08:00"
    outcomes.record_stage("盘中盯盘", "preflight", "success", slot=slot)
    (tmp / "intraday-sent-hk.json").write_text(
        json.dumps({"sent_ok": True, "job": "盘中盯盘", "slot": slot})
    )
    assert outcomes.reconcile_delivery_receipts() == 1
    assert (
        outcomes.load_ledger()["records"][0]["stages"]["primary_delivery"]["status"]
        == "success"
    )


def test_falling_back_to_the_published_ledger_is_never_silent(
    tmp_path, monkeypatch, capsys
):
    """An absent local ledger can bootstrap from published evidence, visibly."""
    _isolate(tmp_path, monkeypatch)
    outcomes.public_path().write_text(
        json.dumps({"schema_version": outcomes.SCHEMA_VERSION, "records": []})
    )
    ledger = outcomes.load_ledger()
    assert ledger["records"] == []
    assert "ledger_fallback_to_published" in capsys.readouterr().err
    # And in the ledger the caller is holding, so the note rides into whatever
    # that caller writes next rather than living only in a build log (#1214).
    assert [row["kind"] for row in ledger[outcomes.DEGRADATIONS_KEY]] == [
        "ledger_fallback_to_published"]


@pytest.mark.parametrize("damaged", [
    '{"schema_version": 1, "records": [',
    '{"schema_version": 2, "records": []}',
    '{"schema_version": 1, "records": {}}',
    '[]',
])
def test_damaged_local_ledger_is_preserved_and_cannot_roll_back_public_history(
    tmp_path, monkeypatch, damaged
):
    _isolate(tmp_path, monkeypatch)
    local, public = outcomes.local_path(), outcomes.public_path()
    public_before = json.dumps({"schema_version": outcomes.SCHEMA_VERSION,
                               "records": [{"job": "old", "slot": "2026-07-24T08:03:00+08:00"}]})
    public.write_text(public_before)
    local.write_text(damaged)

    ledger = outcomes.load_ledger()
    assert ledger["records"] == []
    assert ledger["monitoring_started_at"] == (FROZEN_NOW - timedelta(hours=96)).isoformat()
    assert [row["kind"] for row in ledger[outcomes.DEGRADATIONS_KEY]] == ["ledger_unreadable"]

    assert outcomes.record_stage("港股开盘报告", "preflight", "success",
                                 slot="2026-07-24T09:30:00+08:00") == {}
    outcomes.note_degradation(None, "test_failure", "must not erase evidence")
    with pytest.raises(outcomes.LedgerUnreadable):
        outcomes.publish()
    assert local.read_text() == damaged
    assert public.read_text() == public_before


def test_local_read_error_is_not_absence_and_repair_resumes_stage_writes(
    tmp_path, monkeypatch
):
    _isolate(tmp_path, monkeypatch)
    outcomes.record_stage("港股开盘报告", "preflight", "success",
                          slot="2026-07-24T09:30:00+08:00")
    local = outcomes.local_path()
    original = local.read_text()
    read_text = Path.read_text

    def denied(path, *args, **kwargs):
        if path == local:
            raise PermissionError("test unreadable ledger")
        return read_text(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", denied)
        assert outcomes.load_ledger()["records"] == []
        assert outcomes.record_stage("港股开盘报告", "llm", "success",
                                     slot="2026-07-24T09:30:00+08:00") == {}
        with pytest.raises(outcomes.LedgerUnreadable):
            outcomes.publish()
    assert local.read_text() == original
    outcomes.record_stage("港股开盘报告", "llm", "success",
                          slot="2026-07-24T09:30:00+08:00")
    assert outcomes.load_ledger()["records"][0]["stages"]["llm"]["status"] == "success"


def test_absent_local_ledger_can_bootstrap_and_keep_published_stages(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T09:30:00+08:00"
    outcomes.record_stage("港股开盘报告", "preflight", "success", slot=slot)
    outcomes.public_path().write_text(outcomes.local_path().read_text())
    outcomes.local_path().unlink()
    outcomes.record_stage("港股开盘报告", "llm", "success", slot=slot)
    ledger = outcomes.load_ledger()
    stages = ledger["records"][0]["stages"]
    assert stages["preflight"]["status"] == stages["llm"]["status"] == "success"
    assert "ledger_fallback_to_published" in [row["kind"] for row in ledger["degradations"]]


# ── #771: which channel actually carried the slot ────────────────────────────

def test_a_healthy_silent_intraday_slot_is_no_change_not_a_failed_send(
    tmp_path, monkeypatch
):
    tmp = _receipts(tmp_path, monkeypatch)
    slot = "2026-07-24T10:30:00+08:00"
    outcomes.record_from_heartbeat({
        "job": "盘中盯盘", "slot": slot, "state": "preflight_ok"})
    outcomes.record_from_heartbeat({
        "job": "盘中盯盘", "slot": slot, "state": "no_change",
        "reasoning_invoked": False, "data_plane_status": "current"})
    # postflight writes the quiet marker in the same receipt slot a send uses;
    # its null channel flags must not be reconciled into a failed delivery.
    (tmp / "intraday-sent-hk.json").write_text(json.dumps({
        "sent_ok": None, "tg_ok": None, "delivery_state": "no_change",
        "job": "盘中盯盘", "slot": slot}))
    outcomes.reconcile_delivery_receipts()

    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["llm"]["status"] == "not_required"
    assert record["stages"]["postflight"]["status"] == "success"
    assert record["stages"]["primary_delivery"]["status"] == "not_required"
    assert record["final_product"]["status"] == "no_change"
    summary = summarize_records([record], now=FROZEN_NOW)
    assert summary["counts"] == {"no_change": 1}
    assert summary["degraded_slots"] == []


def test_a_quiet_marker_without_its_heartbeat_is_never_filed_as_failed(
    tmp_path, monkeypatch
):
    tmp = _receipts(tmp_path, monkeypatch)
    slot = "2026-07-24T10:30:00+08:00"
    outcomes.record_stage("盘中盯盘", "preflight", "success", slot=slot)
    (tmp / "intraday-sent-hk.json").write_text(json.dumps({
        "sent_ok": None, "tg_ok": None, "delivery_state": "no_change",
        "job": "盘中盯盘", "slot": slot}))
    assert outcomes.reconcile_delivery_receipts() == 1

    record = outcomes.load_ledger()["records"][0]
    assert record["stages"]["primary_delivery"]["status"] == "not_required"
    assert record["final_product"]["status"] != "failed"


def test_a_wechat_drop_covered_by_telegram_is_still_a_successful_product(
    tmp_path, monkeypatch
):
    """The backstop working is not a failure — that is the whole design."""
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T12:00:00+08:00"
    job = "港股午盘报告"
    outcomes.record_stage(job, "preflight", "success", slot=slot)
    outcomes.record_stage(
        job, "llm", "warning", slot=slot, escalating_count=0, advisory_count=1
    )
    outcomes.record_stage(job, "postflight", "success", slot=slot)
    record = outcomes.record_stage(
        job, "primary_delivery", "success", slot=slot,
        channel=outcomes.delivery_channel(False, True),
        wechat_ok=False, telegram_ok=True,
    )
    assert record["final_product"]["status"] == "success"
    # …but the drop is now on the record instead of only in a pruned receipt.
    assert record["stages"]["primary_delivery"]["channel"] == "telegram"
    assert record["stages"]["primary_delivery"]["wechat_ok"] is False


def test_delivery_channel_names_what_carried_it():
    assert outcomes.delivery_channel(True, True) == "wechat+telegram"
    assert outcomes.delivery_channel(True, False) == "wechat"
    assert outcomes.delivery_channel(False, True) == "telegram"
    assert outcomes.delivery_channel(False, False) == "none"


def test_intraday_heartbeats_record_the_channel_too(tmp_path, monkeypatch):
    """Intraday reaches the ledger through cron_heartbeat, not record_stage."""
    _isolate(tmp_path, monkeypatch)
    outcomes.record_from_heartbeat({
        "job": "盘中盯盘",
        "slot": "2026-07-24T10:30:00+08:00",
        "state": "completed",
        "postflight_status": "pass",
        "data_plane_status": "published",
        "wechat_sent": False,
        "telegram_sent": True,
    })
    delivery = outcomes.load_ledger()["records"][0]["stages"]["primary_delivery"]
    assert delivery["status"] == "success"
    assert delivery["channel"] == "telegram"
    assert delivery["wechat_ok"] is False


def test_wechat_drops_covered_by_telegram_are_counted():
    """A known, upstream-wontfix failure that nothing chased was also uncounted.

    2026-08-18..19 dropped 5 slots to `ret=-2 prepare failed`; Telegram covered
    every one, so no product was lost and no signal existed. Answering "how many
    this week" meant grepping receipts that are pruned within days (#771).
    """
    now = datetime(2026, 7, 24, 20, 0, tzinfo=outcomes.HKT)

    def slot(hour, wechat_ok, telegram_ok):
        return {
            "job": "盘中盯盘",
            "slot": f"2026-07-24T{hour:02d}:00:00+08:00",
            "stages": {"primary_delivery": {
                "status": "success",
                "wechat_ok": wechat_ok, "telegram_ok": telegram_ok,
            }},
            "final_product": {"status": "success"},
        }

    summary = summarize_records(
        [slot(10, False, True), slot(11, True, True), slot(12, False, True)],
        hours=36, now=now,
    )
    assert summary["wechat_dropped_telegram_covered"] == 2


def test_a_record_without_channel_flags_is_not_counted_as_a_drop():
    """An older record proves nothing either way — do not invent a failure."""
    now = datetime(2026, 7, 24, 20, 0, tzinfo=outcomes.HKT)
    summary = summarize_records([{
        "job": "盘中盯盘",
        "slot": "2026-07-24T10:00:00+08:00",
        "stages": {"primary_delivery": {
            "status": "success", "channel": "wechat_or_telegram",
        }},
        "final_product": {"status": "success"},
    }], hours=36, now=now)
    assert summary["wechat_dropped_telegram_covered"] == 0


# ── the observer failing to observe itself (#1214) ───────────────────────────

def _degradations(workspace):
    return json.loads(
        (workspace / "memory" / ".tmp" / "workflow-outcomes.json").read_text()
    ).get(outcomes.DEGRADATIONS_KEY) or []


def test_a_record_with_no_readable_slot_leaves_a_trace(tmp_path, monkeypatch):
    """It used to vanish, taking every stage it carried with it.

    `_prune` dropped the whole record on any timestamp it could not parse, so a
    postflight that wrote one malformed `slot` erased that slot's preflight,
    LLM, delivery and watchdog stages — and nothing anywhere said a record had
    been dropped.
    """
    workspace = _isolate(tmp_path, monkeypatch)
    outcomes.record_stage("brief", "preflight", "success",
                          slot="2026-07-24T08:00:00+08:00")

    ledger = json.loads(
        (workspace / "memory" / ".tmp" / "workflow-outcomes.json").read_text())
    ledger["records"].append({"job": "brief", "slot": "not-a-timestamp"})
    (workspace / "memory" / ".tmp" / "workflow-outcomes.json").write_text(
        json.dumps(ledger))

    outcomes.record_stage("brief", "llm", "success",
                          slot="2026-07-24T08:00:00+08:00")

    rows = _degradations(workspace)
    assert any(row["kind"] == "prune_dropped_unparseable_slot" for row in rows), (
        f'the dropped record left no trace; degradations={rows}')


def test_a_failed_reconcile_says_which_detector_it_disabled(tmp_path, monkeypatch):
    """A skipped raw-execution reconcile does not degrade false-red detection.

    It disables it: `publish.outcomes` needs `raw_execution.status == "error"`
    to call a red run false, and a skipped pass leaves that field at "unknown"
    forever. The skip is still non-fatal — it must not take the desk down — but
    it can no longer be silent.
    """
    workspace = _isolate(tmp_path, monkeypatch)
    outcomes.record_stage("brief", "preflight", "success",
                          slot="2026-07-24T08:00:00+08:00")

    # Stub the job source. Without it this reads the host's real openclaw
    # sqlite, so the pass returns before it ever reaches the ledger on a runner
    # that has no openclaw — green on this box and red in CI, which is a test
    # asserting on a path it did not take.
    class _Jobs:
        source = "sqlite"
        entries = [{"name": "brief", "id": "job-1"}]

    def _boom(*_args, **_kwargs):
        raise OSError("cron runs unreadable")

    monkeypatch.setattr(outcomes.openclaw, "read_jobs", lambda _src: _Jobs())
    monkeypatch.setattr(outcomes, "load_ledger", _boom)
    assert outcomes.reconcile_raw_execution() is False
    monkeypatch.undo()

    rows = _degradations(workspace)
    kinds = [row["kind"] for row in rows]
    assert "raw_execution_reconcile_skipped" in kinds, kinds
    detail = next(row for row in rows
                  if row["kind"] == "raw_execution_reconcile_skipped")["detail"]
    assert "false-red" in detail, detail


@pytest.mark.parametrize(("source", "reason"), [
    ("empty", "cron jobs SQLite unavailable"),
    ("sqlite", "cron jobs SQLite returned no jobs"),
])
def test_missing_cron_jobs_mark_raw_reconcile_degraded(tmp_path, monkeypatch, source, reason):
    workspace = _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(outcomes.openclaw, "read_jobs",
                        lambda _src: outcomes.openclaw.CronRead([], source))
    assert outcomes.reconcile_raw_execution() is False
    assert any(row["kind"] == "raw_execution_reconcile_skipped" and reason in row["detail"]
               for row in _degradations(workspace))


def test_a_repeated_degradation_counts_rather_than_floods(tmp_path, monkeypatch):
    """Twenty identical rows would push the real ones out of the window."""
    _isolate(tmp_path, monkeypatch)
    ledger = outcomes._empty()
    for _ in range(5):
        outcomes.note_degradation(ledger, "kind_a", "same detail")
    outcomes.note_degradation(ledger, "kind_b", "other")
    rows = ledger[outcomes.DEGRADATIONS_KEY]
    assert [row["kind"] for row in rows] == ["kind_a", "kind_b"]
    assert rows[0]["count"] == 5
    assert rows[0]["first_at"] and rows[0]["last_at"]


def test_a_grouped_degradation_counts_across_changing_details(tmp_path, monkeypatch):
    """#2172: a detail carrying this morning's decision ids must not open a new
    count-1 row every day; the stable group aggregates, the latest detail stays."""
    _isolate(tmp_path, monkeypatch)
    ledger = outcomes._empty()
    for ref in ("dec-20260901-07226-cut:risk:hard_stop:07226",
                "dec-637d8fe32375:risk:hard_stop:07226"):
        outcomes.note_degradation(ledger, "debate_citation_unresolved",
                                  f"1 ref matched nothing: {ref}",
                                  group="unmatched_in_context")
    outcomes.note_degradation(ledger, "debate_citation_unresolved", "other",
                              group="discarded_before_resolution")
    rows = ledger[outcomes.DEGRADATIONS_KEY]
    assert [(row["group"], row["count"]) for row in rows] == [
        ("unmatched_in_context", 2), ("discarded_before_resolution", 1)]
    assert rows[0]["detail"].endswith("dec-637d8fe32375:risk:hard_stop:07226")


def test_one_class_is_one_row_whatever_its_detail_says(tmp_path, monkeypatch):
    """#2344: the detail names the job, slot and exception of one occurrence.
    Keyed on it, every occurrence was a new count-1 row."""
    _isolate(tmp_path, monkeypatch)
    ledger = outcomes._empty()
    outcomes.note_degradation(ledger, "stage_not_recorded", "brief/primary: KeyError: x")
    outcomes.note_degradation(ledger, "stage_not_recorded", "report/close: KeyError: y")
    for slot in ("09:35", "10:05", "10:35"):
        outcomes.note_degradation(ledger, "heartbeat_bridge_failed", f"intraday/{slot}: boom")
    rows = ledger[outcomes.DEGRADATIONS_KEY]
    assert [(row["kind"], row["count"], row["detail"]) for row in rows] == [
        ("stage_not_recorded", 2, "report/close: KeyError: y"),
        ("heartbeat_bridge_failed", 3, "intraday/10:35: boom"),
    ]


def test_fragments_written_under_the_old_key_fold_into_their_class(tmp_path, monkeypatch):
    """The published ledger of 2026-10-02: one class as fifteen count-1 rows."""
    _isolate(tmp_path, monkeypatch)
    ledger = outcomes._empty()
    ledger[outcomes.DEGRADATIONS_KEY] = [
        {"kind": "debate_citation_unresolved", "detail": f"1 ref matched nothing: dec-{day}",
         "count": 1, "first_at": f"2026-09-{day:02d}T08:30:00+08:00",
         "last_at": f"2026-09-{day:02d}T08:30:00+08:00"}
        for day in range(1, 16)
    ] + [{"kind": "sector_scan_missing", "detail": "no scan", "count": 9,
          "first_at": "2026-09-20T08:30:00+08:00", "last_at": "2026-09-28T08:30:00+08:00"}]
    outcomes.note_degradation(ledger, "data_plane_publish_failed", "push rejected")
    rows = {row["kind"]: row for row in ledger[outcomes.DEGRADATIONS_KEY]}
    assert len(rows) == 3
    citation = rows["debate_citation_unresolved"]
    assert citation["count"] == 15
    assert citation["first_at"].startswith("2026-09-01")
    assert citation["last_at"].startswith("2026-09-15")
    assert citation["detail"].endswith("dec-15")
    assert rows["sector_scan_missing"]["count"] == 9


def test_a_standalone_note_waits_for_the_ledger_lock(tmp_path, monkeypatch):
    """#2343: read and written outside the lock, the note put back a ledger from
    before a concurrent `record_stage`, whose own write then dropped the note."""
    import threading

    _isolate(tmp_path, monkeypatch)
    done = threading.Event()

    def note():
        outcomes.note_degradation(None, "heartbeat_bridge_failed", "brief/slot: boom")
        done.set()

    with outcomes._locked():
        ledger = outcomes.load_ledger()
        worker = threading.Thread(target=note)
        worker.start()
        assert not done.wait(0.3), "the note must queue behind the writer holding the lock"
        ledger["records"] = [{"job": "brief", "slot": "2026-10-02T08:03:00+08:00"}]
        outcomes._atomic_write(outcomes.local_path(), ledger)
    worker.join(5)
    assert done.is_set()
    written = outcomes._read_path(outcomes.local_path())
    assert [record["job"] for record in written["records"]] == ["brief"]
    assert [row["kind"] for row in written[outcomes.DEGRADATIONS_KEY]] == [
        "heartbeat_bridge_failed"]


def test_a_note_from_inside_a_locked_block_does_not_wait_on_itself(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    with outcomes._locked():
        outcomes.note_degradation(None, "stage_not_recorded", "x")
    assert outcomes._read_path(outcomes.local_path())[outcomes.DEGRADATIONS_KEY]


def test_a_recorded_stage_does_not_publish_the_hosts_absolute_path(tmp_path, monkeypatch):
    """#2334: `reason` / `detail` arrive as the caller's raw exception text."""
    _isolate(tmp_path, monkeypatch)
    workspace = tmp_path / "ws"
    record = outcomes.record_stage(
        "brief", "preflight", "failed",
        slot="2026-10-02T08:03:00+08:00",
        at=datetime.fromisoformat("2026-10-02T08:05:00+08:00"),
        reason=f"散文文件不存在: {workspace}/memory/.tmp/report.md",
        issues=[f"immutable brief context artifact changed: {workspace}/memory/x.json"])
    assert record, "the stage must be recorded"
    text = outcomes.local_path().read_text()
    assert str(tmp_path) not in text
    assert "memory/.tmp/report.md" in text and "memory/x.json" in text


def test_a_recurring_degradation_outlives_one_off_rows_in_a_full_ring(tmp_path, monkeypatch):
    """#2182: the ring evicts by position, so a row that recurs must move to the
    newest end; otherwise a chain failing every day is cut first and its count
    restarts while stale one-off rows stay."""
    _isolate(tmp_path, monkeypatch)
    ledger = outcomes._empty()
    days = 3 * outcomes.MAX_DEGRADATIONS
    for day in range(days):
        outcomes.note_degradation(ledger, "debate_citation_unresolved",
                                  f"1 ref matched nothing: dec-{day}",
                                  group="unmatched_in_context")
        outcomes.note_degradation(ledger, f"one_off_{day}", "x")
    rows = ledger[outcomes.DEGRADATIONS_KEY]
    assert len(rows) == outcomes.MAX_DEGRADATIONS
    recurring = [row for row in rows if row.get("group") == "unmatched_in_context"]
    assert [row["count"] for row in recurring] == [days]
    assert rows[-2] is recurring[0]


def test_degradations_ride_into_the_published_copy(tmp_path, monkeypatch):
    """stderr reaches no gate; `logs/watchdog.jsonl` is not read either.

    `intraday_watchdog` already settled that: "a line in watchdog.jsonl is not
    something kcn reads, so treating it as surfaced would be exactly the silent
    downgrade that is forbidden here". The ledger is the surface that publishes.
    """
    workspace = _isolate(tmp_path, monkeypatch)
    outcomes.record_stage("brief", "preflight", "success",
                          slot="2026-07-24T08:00:00+08:00")
    outcomes.note_degradation(None, "heartbeat_bridge_failed", "brief/slot: boom")
    outcomes.publish()

    published = json.loads(
        (workspace / "assets" / "data" / "workflow-outcomes.json").read_text())
    kinds = [row["kind"] for row in published.get(outcomes.DEGRADATIONS_KEY) or []]
    assert "heartbeat_bridge_failed" in kinds, published


def test_a_defect_reads_as_a_defect_rather_than_as_a_quiet_nothing(
        tmp_path, monkeypatch):
    """Narrowing these handlers was tried and reverted; this is what replaced it.

    `publish()` runs inside `rebuild_dashboard`'s own try, so letting an
    unnamed exception out of here would trade "a receipt was not reconciled"
    for "the dashboard was not published" — a worse failure, and one this
    module exists not to cause. So it still returns 0. What it no longer does
    is return 0 indistinguishably from "nothing to reconcile": the exception
    type is in the ledger, and `RecursionError` is not a condition any I/O path
    produces.
    """
    workspace = _isolate(tmp_path, monkeypatch)
    # A receipt to reconcile, or the pass returns before it reaches the ledger
    # and the test would be asserting on a path it never took.
    (workspace / "memory" / ".tmp" / "brief-sent-2026-07-24.json").write_text(
        json.dumps({"sent_ok": True}))

    def _bug(*_args, **_kwargs):
        raise RecursionError("a defect, not a fault")

    monkeypatch.setattr(outcomes, "load_ledger", _bug)
    assert outcomes.reconcile_delivery_receipts() == 0
    monkeypatch.undo()

    rows = _degradations(workspace)
    assert [row["kind"] for row in rows] == ["delivery_reconcile_skipped"], rows
    assert "RecursionError" in rows[0]["detail"], rows[0]


def test_the_card_carries_the_faults_beside_the_counts_they_undermine(
        tmp_path, monkeypatch):
    """Otherwise the note has only moved from one place nobody reads to another.

    A reconcile that never ran and a reconcile with nothing to do produced the
    identical card. They still produce the same counts — that is the point of
    failing open — but the card now says which of the two it is.
    """
    from clawock.publish import outcomes as published

    workspace = _isolate(tmp_path, monkeypatch)
    outcomes.record_stage("brief", "preflight", "success",
                          slot="2026-07-24T08:00:00+08:00")
    outcomes.note_degradation(None, "delivery_reconcile_skipped",
                              "OSError: disk full")
    outcomes.publish()

    payload = json.loads(
        (workspace / "assets" / "data" / "workflow-outcomes.json").read_text())
    rows = published.degradations_of(payload)
    # Membership, not equality: `publish()` runs both reconciles first, and on a
    # box with a real openclaw sqlite those read it. Pinning the exact list here
    # would make the assertion depend on the runner rather than on the change.
    assert "delivery_reconcile_skipped" in [row["kind"] for row in rows], rows
    # And a clean ledger says nothing, so the field's presence is the signal.
    assert published.degradations_of({"records": []}) == []


def test_publish_sanitizes_legacy_ledger_at_boundary(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(outcomes, "reconcile_raw_execution", lambda: None)
    monkeypatch.setattr(outcomes, "reconcile_delivery_receipts", lambda: None)
    private_prefix = str(__import__("pathlib").Path.home()) + "/"
    legacy = {"records": [{"stages": {"preflight": {"context_path": private_prefix + ".openclaw/workspace/memory/.tmp/old.json"}}}]}
    monkeypatch.setattr(outcomes, "load_ledger", lambda: legacy)
    target = tmp_path / "public.json"
    monkeypatch.setattr(outcomes, "public_path", lambda: target)
    assert outcomes.publish()
    assert private_prefix not in target.read_text()
    assert legacy["records"][0]["stages"]["preflight"]["context_path"].startswith(private_prefix)
    assert not outcomes.publish()


def test_degradation_fold_preserves_times_not_lifetime_window_counts():
    ledger = {'degradations': [
        {'kind': 'x', 'count': 15, 'first_at': '2026-09-01T00:00:00Z',
         'last_at': '2026-09-29T00:00:00Z', 'detail': 'legacy'},
    ]}
    outcomes.note_degradation(ledger, 'x', 'new', at=datetime.fromisoformat('2026-10-03T00:00:00+00:00'))
    row = ledger['degradations'][0]
    assert row['count'] == 16
    assert len(row['hits']) == 2
    assert row['hits_incomplete'] is True
    # Only one recorded occurrence is within the latest 36h.
    assert sum(t >= '2026-10-01T12:00:00' for t in row['hits']) == 1


def test_new_degradation_rows_preserve_complete_occurrence_history():
    ledger = {}
    for hour in range(3):
        outcomes.note_degradation(ledger, 'x', 'boom', at=datetime.fromisoformat(f'2026-10-03T0{hour}:00:00+00:00'))
    row = ledger['degradations'][0]
    assert row['count'] == len(row['hits']) == 3
    assert row['hits_incomplete'] is False


def test_failed_wechat_retry_keeps_its_evidence_without_recovering_product(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    slot = "2026-07-24T10:00:00+08:00"
    outcomes.record_stage("盘中盯盘", "primary_delivery", "success", slot=slot,
                          wechat_ok=False, telegram_ok=True)
    assert outcomes.record_wechat_backstop(slot=slot, sent_ok=False, body_source="receipt",
                                          body_chars=123, body_sha256="digest", detail="refused") == 1
    record = outcomes.load_ledger()["records"][0]
    primary = record["stages"]["primary_delivery"]
    assert primary["wechat_backstop_ok"] is False
    assert primary["wechat_backstop"]["status"] == "failed"
    assert primary["wechat_backstop"]["body_chars"] == 123
    assert primary["wechat_backstop"]["body_source"] == "receipt"
    assert record["stages"]["watchdog_delivery"]["status"] == "unknown"


def _backstopped_intraday_slot(slot):
    outcomes.record_from_heartbeat({
        "job": "盘中盯盘", "slot": slot, "state": "completed", "postflight_status": "pass",
        "data_plane_status": "published", "wechat_sent": False, "telegram_sent": True})
    assert outcomes.record_wechat_backstop(slot=slot, sent_ok=True, body_source="receipt") == 1


def test_the_watchdog_heartbeat_after_a_wechat_retry_keeps_the_retry_verdict(tmp_path, monkeypatch):
    # #2633: intraday_watchdog retries WeChat and then records `completed`
    # through the heartbeat bridge in the same process; that rewrite of
    # primary_delivery erased the retry, so the slot was tallied as dropped.
    _isolate(tmp_path, monkeypatch)
    slot = "2026-10-05T14:00:00+08:00"
    _backstopped_intraday_slot(slot)
    outcomes.record_from_heartbeat({
        "job": "盘中盯盘", "slot": slot, "state": "completed", "postflight_status": "pass",
        "data_plane_status": "published", "wechat_sent": False, "telegram_sent": True,
        "watchdog_state": "ok", "market": "hk"})
    record = outcomes.load_ledger()["records"][0]
    primary = record["stages"]["primary_delivery"]
    assert primary["watchdog_state"] == "ok"
    assert primary["wechat_backstop_ok"] is True
    assert primary["wechat_backstop"]["body_source"] == "receipt"
    summary = summarize_records([record], now=datetime.fromisoformat("2026-10-05T15:00:00+08:00"))
    assert summary["wechat_dropped_telegram_covered"] == 0


def test_a_later_primary_send_that_reached_wechat_drops_the_old_retry_verdict(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    slot = "2026-10-05T14:00:00+08:00"
    _backstopped_intraday_slot(slot)
    outcomes.record_from_heartbeat({
        "job": "盘中盯盘", "slot": slot, "state": "completed", "postflight_status": "pass",
        "data_plane_status": "published", "wechat_sent": True, "telegram_sent": True})
    primary = outcomes.load_ledger()["records"][0]["stages"]["primary_delivery"]
    assert primary["wechat_ok"] is True
    assert "wechat_backstop_ok" not in primary and "wechat_backstop" not in primary


def test_the_watchdog_witnessing_a_delivery_does_not_move_its_time(tmp_path, monkeypatch):
    # #2634: the watchdog's `completed` heartbeat rewrote primary_delivery with
    # its own clock, so the timetable printed the pass as the delivery.
    _isolate(tmp_path, monkeypatch)
    slot = "2026-10-05T10:00:00+08:00"
    sent = {"job": "盘中盯盘", "slot": slot, "state": "completed", "postflight_status": "pass",
            "data_plane_status": "published", "wechat_sent": True, "telegram_sent": True}
    outcomes.record_from_heartbeat(sent)
    delivered_at = outcomes.load_ledger()["records"][0]["stages"]["primary_delivery"]["at"]
    monkeypatch.setattr(outcomes, "_now", lambda at=None: at or datetime.fromisoformat(delivered_at) + timedelta(minutes=18))
    outcomes.record_from_heartbeat({**sent, "watchdog_state": "ok"})
    primary = outcomes.load_ledger()["records"][0]["stages"]["primary_delivery"]
    assert primary["watchdog_state"] == "ok"
    assert primary["at"] == delivered_at
    # A different verdict is a new fact and takes the new time.
    outcomes.record_from_heartbeat({**sent, "wechat_sent": False})
    assert outcomes.load_ledger()["records"][0]["stages"]["primary_delivery"]["at"] != delivered_at


def test_the_published_ledger_never_carries_a_non_finite_number(tmp_path, monkeypatch):
    # #2620: the ledger had its own writer without the owner's guard; a NaN in
    # a stage detail made the published file one a strict parser rejects.
    _isolate(tmp_path, monkeypatch)
    outcomes.record_stage("盘中盯盘", "postflight", "success",
                          slot="2026-10-05T10:00:00+08:00", age_hours=float("nan"))
    text = outcomes.local_path().read_text()
    assert "NaN" not in text
    assert json.loads(text)["records"][0]["stages"]["postflight"]["age_hours"] is None
    assert not list(outcomes.local_path().parent.glob("*.tmp*"))


def test_production_stage_failures_group_by_job_and_stage(tmp_path, monkeypatch):
    ws = _isolate(tmp_path, monkeypatch)
    for job, stage in [('港股开盘报告', 'preflight'), ('美股收盘报告', 'postflight'),
                       ('港股开盘报告', 'preflight')]:
        outcomes.record_stage(job, stage, 'invalid-status')
    rows = _degradations(ws)
    assert {(row['group'], row['count']) for row in rows} == {
        ('港股开盘报告/preflight', 2), ('美股收盘报告/postflight', 1)}


def test_collector_death_survives_manual_preflight_success(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    job, slot = '盘中盯盘', FROZEN_NOW.isoformat()
    outcomes.record_stage(job, 'preflight', 'failed', slot=slot,
                          reason='preflight_crashed', return_code=1)
    outcomes.record_stage(job, 'preflight', 'pending', slot=slot)
    row = outcomes.record_stage(job, 'preflight', 'success', slot=slot)
    assert row['stages']['preflight']['reason'] == 'preflight_crashed'
    row = outcomes.record_stage(job, 'watchdog_delivery', 'success', slot=slot)
    assert row['final_product'] == {'status': 'degraded', 'reason': '采集崩了，兜底卡代替', 'fallback_only': True}
    assert summarize_records([row], now=FROZEN_NOW)['fallback_only'] == 1
    from clawock.publish.cron_schedule import _narrate_degraded
    assert _narrate_degraded(row)['disposition'] == 'needs_action'
    # A later real product is represented by its downstream evidence.
    outcomes.record_stage(job, 'llm', 'success', slot=slot)
    row = outcomes.record_stage(job, 'postflight', 'success', slot=slot)
    assert row['final_product']['status'] == 'recovered'


def test_explicit_ledger_delivery_protects_product_when_receipt_is_lost(tmp_path, monkeypatch):
    workspace = _isolate(tmp_path, monkeypatch)
    slot = '2026-07-24T09:30:00+08:00'
    job = '港股开盘报告'
    outcomes.record_stage(job, 'preflight', 'warning', slot=slot, reason='original')
    outcomes.record_stage(job, 'postflight', 'success', slot=slot)
    outcomes.record_stage(job, 'primary_delivery', 'success', slot=slot, wechat_ok=True)
    marker = workspace / 'memory/.tmp/report-sent-hk-open-2026-07-24.json'
    marker.write_text('{bad receipt')
    record = outcomes.record_stage(job, 'preflight', 'failed', slot=slot, reason='retry')
    assert record['stages']['preflight']['reason'] == 'original'
    record = outcomes.record_stage(job, 'postflight', 'failed', slot=slot)
    assert record['stages']['postflight']['status'] == 'success'


@pytest.mark.parametrize(
    'llm,postflight,reason',
    [('unknown', 'unknown', 'llm / postflight'), ('pending', 'success', 'llm'),
     ('success', 'pending', 'postflight')],
)
def test_receipt_alone_does_not_certify_unfinished_stages(
        tmp_path, monkeypatch, llm, postflight, reason):
    from clawock.publish.cron_schedule import _narrate_degraded

    _isolate(tmp_path, monkeypatch)
    slot, job = FROZEN_NOW.isoformat(), '盘中盯盘'
    for stage, status in [('preflight', 'success'), ('llm', llm), ('postflight', postflight)]:
        outcomes.record_stage(job, stage, status, slot=slot)
    outcomes.record_primary_delivery(job, slot=slot, wechat_ok=True, telegram_ok=True,
                                     source='delivery_receipt')
    record = outcomes.load_ledger()['records'][0]
    assert record['final_product'] == {'status': 'degraded', 'reason': f'{reason} 未记录结果'}
    assert _narrate_degraded(record)['disposition'] == 'needs_action'


@pytest.mark.parametrize('postflight_status, expected', [('fail', 'degraded'), ('pass', 'success')])
def test_receipt_before_heartbeat_allows_initial_product_verdict(tmp_path, monkeypatch,
                                                             postflight_status, expected):
    _isolate(tmp_path, monkeypatch)
    slot = '2026-07-24T22:00:00+08:00'
    job = '美股盘中盯盘'
    outcomes.record_stage(job, 'preflight', 'success', slot=slot)
    outcomes.record_primary_delivery(job, slot=slot, wechat_ok=True, telegram_ok=True,
                                     source='delivery_receipt')
    outcomes.record_from_heartbeat({
        'job': job, 'market': 'us', 'slot': slot, 'state': 'completed',
        'postflight_status': postflight_status, 'data_plane_status': 'published',
        'wechat_sent': True, 'telegram_sent': True,
    })
    record = outcomes.load_ledger()['records'][0]
    assert record['stages']['llm']['status'] != 'unknown'
    assert record['stages']['postflight']['status'] != 'unknown'
    assert record['final_product']['status'] == expected


@pytest.mark.parametrize('detail', [{'action': 'deterministic-fallback'},
                                     {'watchdog_state': 'deterministic_fallback'}])
@pytest.mark.parametrize('postflight,primary', [
    (None, None), ('failed', None), ('failed', 'failed'), ('warning', 'failed'),
])
def test_deterministic_data_block_is_not_a_recovered_semantic_product(
        tmp_path, monkeypatch, detail, postflight, primary):
    _isolate(tmp_path, monkeypatch)
    job, slot = '港股午后快报', FROZEN_NOW.isoformat()
    outcomes.record_stage(job, 'preflight', 'success', slot=slot)
    if postflight:
        outcomes.record_stage(job, 'postflight', postflight, slot=slot)
    if primary:
        outcomes.record_stage(job, 'primary_delivery', primary, slot=slot)
    row = outcomes.record_stage(job, 'watchdog_delivery', 'success', slot=slot, **detail)
    assert row['final_product']['status'] == 'degraded'
    assert row['final_product']['fallback_only'] is True
    from clawock.publish.cron_schedule import _narrate_degraded
    note = _narrate_degraded(row)
    assert note['disposition'] == 'needs_action'
    assert '没有语义报告' in note['text'] or '未产出语义报告' in note['text']
    # A real product replay remains recovered.
    outcomes.record_stage(job, 'llm', 'success', slot=slot)
    row = outcomes.record_stage(job, 'postflight', 'success', slot=slot)
    assert row['final_product']['status'] == 'recovered'


def test_product_evidence_keeps_delivery_judgment_and_action_independent():
    def slot(primary, llm, changes=None, **final):
        return {"slot": FROZEN_NOW.isoformat(), "final_product": final, "stages": {
            "primary_delivery": primary, "llm": llm, "preflight": {"actionable_changes": changes}}}

    rows = [
        slot({"status": "success", "wechat_ok": True, "telegram_ok": True},
             {"status": "failed"}, 1, status="degraded"),
        slot({"status": "failed", "wechat_ok": False, "telegram_ok": False},
             {"status": "success"}, 0, status="recovered"),
        slot({}, {"status": "warning"}),
        slot({"status": "not_required"}, {"status": "not_required"}, status="no_change"),
        slot({}, {}, status="skipped"),
    ]
    evidence = summarize_records(rows, now=FROZEN_NOW)["product_evidence"]
    assert evidence["primary_delivery"] == dict(both=1, wechat_only=0, telegram_only=0,
        neither=1, unknown=1, not_required=1, wechat=1, telegram=1, any_channel=1)
    assert evidence["judgment"] == dict(valid=1, flagged=1, unavailable=1, unknown=0, not_required=1)
    assert evidence["actionable"] == dict(changed=1, unchanged=1, unknown=2)


def test_public_heartbeat_scrubs_existing_nested_host_paths(tmp_path, monkeypatch):
    from clawock.automation import cron_heartbeat

    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    local = tmp_path / "local.json"
    public = tmp_path / "public.json"
    monkeypatch.setattr(cron_heartbeat, "LOCAL_PATH", local)
    monkeypatch.setattr(cron_heartbeat, "PUBLIC_PATH", public)
    path = tmp_path / "memory" / "packet.json"
    cron_heartbeat.record("hk", "preflight_failed", reason=f"failed: {path}",
                          wechat_detail={"messages": [f"read: {path}"]})
    assert cron_heartbeat.publish()
    assert str(tmp_path) in local.read_text()
    published = public.read_text()
    assert str(tmp_path) not in published
    assert "memory/packet.json" in published
    assert not cron_heartbeat.publish()


def test_stage_write_blocked_pure_predicate_covers_all_four_guards():
    def base_record(**overrides):
        stages = {name: outcomes._stage() for name in outcomes.STAGES}
        stages.update(overrides)
        return {"job": "test", "slot": "2026-12-07T10:00:00+08:00", "stages": stages}

    # 1. report_upgraded protects llm/postflight/primary_delivery except matching finish_report_upgrade.
    upgraded = base_record(
        primary_delivery=outcomes._stage("success", report_upgraded=True),
        llm=outcomes._stage("success", context_id="ctx-2"),
        postflight=outcomes._stage("pending"),
    )
    assert outcomes._stage_write_blocked(
        upgraded, "llm", "failed", upgraded["stages"]["llm"],
        finish_report_upgrade=False, unless_terminal_since=None, details={},
    ) is True
    assert outcomes._stage_write_blocked(
        upgraded, "postflight", "success", upgraded["stages"]["postflight"],
        finish_report_upgrade=True, unless_terminal_since=None, details={"context_id": "ctx-2"},
    ) is False
    assert outcomes._stage_write_blocked(
        base_record(), "postflight", "success", outcomes._stage(),
        finish_report_upgrade=True, unless_terminal_since=None, details={},
    ) is True

    # 2. Delivered WeChat proof protects existing terminal product stages, allows first write.
    delivered = base_record(
        primary_delivery=outcomes._stage("success", wechat_ok=True),
        preflight=outcomes._stage("success"),
    )
    assert outcomes._stage_write_blocked(
        delivered, "preflight", "failed", delivered["stages"]["preflight"],
        finish_report_upgrade=False, unless_terminal_since=None, details={},
    ) is True
    assert outcomes._stage_write_blocked(
        delivered, "llm", "success", delivered["stages"]["llm"],
        finish_report_upgrade=False, unless_terminal_since=None, details={},
    ) is False

    # 3. pending does not overwrite a terminal stage; unless_terminal_since respects cutoff.
    terminal = base_record(preflight=outcomes._stage("warning", at="2026-12-07T10:05:00+08:00"))
    assert outcomes._stage_write_blocked(
        terminal, "preflight", "pending", terminal["stages"]["preflight"],
        finish_report_upgrade=False, unless_terminal_since=None, details={},
    ) is True
    assert outcomes._stage_write_blocked(
        terminal, "preflight", "failed", terminal["stages"]["preflight"],
        finish_report_upgrade=False,
        unless_terminal_since=datetime.fromisoformat("2026-12-07T10:00:00+08:00"),
        details={},
    ) is True

    # 4. preflight_crashed cannot be erased by a diagnostic success/warning/skipped re-run.
    crashed = base_record(preflight=outcomes._stage("failed", reason="preflight_crashed"))
    assert outcomes._stage_write_blocked(
        crashed, "preflight", "success", crashed["stages"]["preflight"],
        finish_report_upgrade=False, unless_terminal_since=None, details={},
    ) is True
    assert outcomes._stage_write_blocked(
        crashed, "preflight", "failed", crashed["stages"]["preflight"],
        finish_report_upgrade=False, unless_terminal_since=None, details={},
    ) is False


def test_no_change_heartbeat_sets_watchdog_not_required_and_protects_terminal_verdict(
    tmp_path, monkeypatch
):
    _isolate(tmp_path, monkeypatch)
    slot = "2026-12-14T10:30:00+08:00"
    outcomes.record_from_heartbeat({
        "job": "盘中盯盘",
        "slot": slot,
        "state": "no_change",
        "reasoning_invoked": False,
        "data_plane_status": "published",
    })
    row = outcomes.load_ledger()["records"][0]
    assert row["stages"]["primary_delivery"]["status"] == "not_required"
    assert row["stages"]["watchdog_delivery"]["status"] == "not_required"
    assert row["final_product"]["status"] == "no_change"

    # Watchdog confirmation adds action=ok without changing status.
    outcomes.record_from_heartbeat({
        "job": "盘中盯盘",
        "slot": slot,
        "state": "no_change",
        "watchdog_state": "ok",
        "data_plane_status": "published",
    })
    row = outcomes.load_ledger()["records"][0]
    assert row["stages"]["watchdog_delivery"]["status"] == "not_required"
    assert row["stages"]["watchdog_delivery"]["action"] == "ok"

    # Guardrail: an existing terminal watchdog verdict (success/failed) must never be overwritten.
    slot2 = "2026-12-14T11:00:00+08:00"
    outcomes.record_stage("盘中盯盘", "watchdog_delivery", "success", slot=slot2)
    outcomes.record_from_heartbeat({
        "job": "盘中盯盘",
        "slot": slot2,
        "state": "no_change",
        "watchdog_state": "ok",
        "data_plane_status": "published",
    })
    row2 = next(r for r in outcomes.load_ledger()["records"] if r["slot"] == slot2)
    assert row2["stages"]["watchdog_delivery"]["status"] == "success"

    slot3 = "2026-12-14T11:30:00+08:00"
    outcomes.record_stage("盘中盯盘", "watchdog_delivery", "failed", slot=slot3)
    outcomes.record_from_heartbeat({
        "job": "盘中盯盘",
        "slot": slot3,
        "state": "no_change",
        "watchdog_state": "ok",
        "data_plane_status": "published",
    })
    row3 = next(r for r in outcomes.load_ledger()["records"] if r["slot"] == slot3)
    assert row3["stages"]["watchdog_delivery"]["status"] == "failed"
