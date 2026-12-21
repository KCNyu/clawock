import json
from datetime import date
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
from clawock.harness import brief_watchdog as watchdog  # noqa: E402


@pytest.fixture(autouse=True)
def stub_scheduler(monkeypatch):
    monkeypatch.setattr(watchdog, 'brief_cron_job_state', lambda: watchdog.BriefCronRead({'state': {}}, 'sqlite'))


def test_missing_brief_alert_does_not_count_as_product_recovery(monkeypatch):
    from clawock.harness import _watchdog_common
    from clawock.automation import workflow_outcomes

    recorded = []
    monkeypatch.setattr(workflow_outcomes, "record_stage",
                        lambda *args, **kwargs: recorded.append((args, kwargs)))
    _watchdog_common._record_watchdog_outcome({
        "tag": "brief", "action": "alert-brief-missing", "sent_ok": True,
    })
    assert recorded[0][0] == ("盘前深度简报", "watchdog_delivery", "failed")


TODAY = "2026-07-17"


@pytest.fixture(autouse=True)
def _no_live_scheduler(monkeypatch):
    """The 09:05 alert asks the scheduler for the job's retry budget (#506).

    Unstubbed that is a real read of whatever this host's runtime state DB
    happens to hold. The budget line has
    its own suite; here the scheduler is simply absent, which is the case that
    must leave every assertion below unchanged.
    """
    monkeypatch.setattr(watchdog, "brief_cron_job_state", lambda: watchdog.BriefCronRead(None, 'empty'))


def _stub_outcome(monkeypatch, outcome="success", detail="https://example/run/1"):
    """Neutralise the post-dispatch poll. Tests that care assert on it explicitly.

    Without this the alert path would shell out to `gh` from the test suite."""
    monkeypatch.setattr(
        watchdog, "await_brief_fallback_outcome",
        lambda _since, _dry_run, **_kw: (outcome, detail),
    )
    # A green run is only a claim about the run; the artifact check reads
    # the data-plane archive. Keep the unit suite off the network and default it to
    # "both files present"; the mismatched case is its own test below.
    monkeypatch.setattr(watchdog, "_remote_brief_artifacts",
                        lambda _today: ([], ""))


def _write_brief(ws):
    path = ws / "memory" / f"{TODAY}-pre-open.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# brief")


def _write_plan(ws, decisions):
    path = ws / "memory" / f"{TODAY}-plan.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": 2, "decisions": decisions}))


def test_validation_failed_mirror_uses_data_only(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    _write_brief(tmp_path)
    gate = tmp_path / "logs" / "brief_postflight_status.json"
    gate.parent.mkdir(parents=True)
    gate.write_text(json.dumps({"today": TODAY, "status": "fail", "publish_ok": False}))
    messages = []
    monkeypatch.setattr(watchdog.trading_calendar, "hkt_today",
                        lambda: date.fromisoformat(TODAY))
    monkeypatch.setattr(watchdog.trading_calendar, "closed_reason", lambda _market, *_a, **_k: None)
    monkeypatch.setattr(watchdog, "build_brief_card", lambda _today, **kw: "DATA" if kw.get("data_only") else "UNREVIEWED CARD")
    monkeypatch.setattr(watchdog, "telegram_target", lambda: "target")
    monkeypatch.setattr(
        watchdog, "send_telegram",
        lambda _target, message, _dry: (messages.append(message), (True, "ok"))[1],
    )
    monkeypatch.setattr(watchdog, "log", lambda _event: None)
    monkeypatch.setattr(sys, "argv", ["brief_watchdog.py", "--dry-run"])

    assert watchdog.main() == 0
    assert len(messages) == 1
    assert "自动补发" in messages[0]
    assert "Validation" not in messages[0]
    assert messages[0].endswith("DATA")


def test_holder_died_mid_send_names_unconfirmed_wechat(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    _write_brief(tmp_path)
    claim = watchdog.delivery_receipts.claim_path(
        tmp_path / "memory" / ".tmp", "brief", date=TODAY)
    claim.parent.mkdir(parents=True, exist_ok=True)
    claim.write_text(json.dumps({"pid": 123, "send_started_at": 1786685531697}))
    messages, events = [], []
    monkeypatch.setattr(watchdog.trading_calendar, "hkt_today",
                        lambda: date.fromisoformat(TODAY))
    monkeypatch.setattr(watchdog.trading_calendar, "closed_reason", lambda _market, *_a, **_k: None)
    monkeypatch.setattr(watchdog, "build_brief_card", lambda _today, **_kwargs: "CARD")
    monkeypatch.setattr(watchdog, "telegram_target", lambda: "target")
    monkeypatch.setattr(
        watchdog, "send_telegram",
        lambda _target, message, _dry: (messages.append(message), (True, "ok"))[1],
    )
    monkeypatch.setattr(watchdog, "log", events.append)
    monkeypatch.setattr(sys, "argv", ["brief_watchdog.py", "--dry-run"])

    assert watchdog.main() == 0
    assert "WeChat 送达未被确认" in messages[0]
    assert events[-1]["fail_reason"] == "holder-died-mid-send"


def test_0905_detects_brief_present_plan_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    _write_brief(tmp_path)

    assert watchdog.inspect_brief_artifacts(TODAY) == ["plan_missing"]


def test_0905_detects_empty_plan_as_invalid(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    _write_brief(tmp_path)
    _write_plan(tmp_path, [])

    assert watchdog.inspect_brief_artifacts(TODAY) == ["plan_invalid"]


def test_0905_accepts_brief_and_nonempty_v2_plan(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    _write_brief(tmp_path)
    _write_plan(tmp_path, [{"action": "hold_and_watch"}])

    assert watchdog.inspect_brief_artifacts(TODAY) == []


def _wire_0905_with_artifacts(monkeypatch, tmp_path):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    _write_brief(tmp_path)
    _write_plan(tmp_path, [{"action": "hold_and_watch"}])
    messages, events = [], []
    monkeypatch.setattr(watchdog.trading_calendar, "hkt_today",
                        lambda: date.fromisoformat(TODAY))
    monkeypatch.setattr(watchdog.trading_calendar, "closed_reason", lambda _market, *_a, **_k: None)
    monkeypatch.setattr(watchdog, "build_brief_card", lambda _today, **_kwargs: "CARD")
    monkeypatch.setattr(watchdog, "telegram_target", lambda: "target")
    monkeypatch.setattr(
        watchdog, "send_telegram",
        lambda _target, message, _dry: (messages.append(message), (True, "ok"))[1],
    )
    monkeypatch.setattr(watchdog, "dispatch_brief_fallback",
                        lambda _dry: pytest.fail("a landed brief needs no vendor rewrite"))
    monkeypatch.setattr(watchdog, "log", events.append)
    monkeypatch.setattr(sys, "argv", ["brief_watchdog.py", "--check-missing"])
    return messages, events


@pytest.mark.parametrize("contents", [b"", b" \n", b"\xff"])
def test_0905_rejects_unusable_body_with_valid_plan(tmp_path, monkeypatch, contents):
    messages, _ = _wire_0905_with_artifacts(monkeypatch, tmp_path)
    (tmp_path / "memory" / f"{TODAY}-pre-open.md").write_bytes(contents)
    monkeypatch.setattr(watchdog, "_safe_brief_cron_job_state", lambda: watchdog.BriefCronRead(None, 'empty'))

    assert watchdog.inspect_brief_artifacts(TODAY) == ["brief_invalid"]
    assert watchdog.main() == 0
    assert len(messages) == 1
    assert "brief 无效" in messages[0]


def test_0905_a_landed_brief_nobody_sent_is_mirrored_not_called_ok(tmp_path, monkeypatch):
    """#1899: postflight wrote pre-open.md and plan.json, then died before
    sending. 09:05 is the day's last brief check; it used to log `ok` on the
    artifacts alone, so the brief was silently never delivered."""
    messages, events = _wire_0905_with_artifacts(monkeypatch, tmp_path)

    assert watchdog.main() == 0
    assert not any(e.get("action") == "ok" for e in events)
    assert events[-1]["action"] == "mirror-telegram"
    assert events[-1]["fail_reason"] == "postflight marker missing"
    assert len(messages) == 1 and messages[0].endswith("CARD")


def test_0905_a_delivered_brief_is_not_mirrored_again(tmp_path, monkeypatch):
    """The other direction: today's receipt from an 08:20 send is 45 minutes
    old at 09:05 — past the 08:36 pass's freshness window — and must still read
    as delivered, not as a reason for a second copy."""
    messages, events = _wire_0905_with_artifacts(monkeypatch, tmp_path)
    marker = watchdog.delivery_receipts.receipt_path(
        tmp_path / "memory" / ".tmp", "brief", date=TODAY)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps(watchdog.delivery_receipts.build_receipt(
        ts=1, sent_ok=True, tg_ok=True)))

    assert watchdog.main() == 0
    assert messages == []
    assert events[-1]["action"] == "ok"


def _write_receipt(tmp_path, **fields):
    marker = watchdog.delivery_receipts.receipt_path(
        tmp_path / "memory" / ".tmp", "brief", date=TODAY)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps(watchdog.delivery_receipts.build_receipt(ts=1, **fields)))


@pytest.mark.parametrize("argv", [["--check-missing"], []])
def test_a_wechat_only_receipt_is_mirrored_to_telegram_by_both_passes(
    tmp_path, monkeypatch, argv
):
    """#2143: WeChat landed, the Telegram cosend failed. 08:36 mirrored it but
    09:05 read the ledger's any-channel `delivered()` and logged ok — so a brief
    landing after 08:36 (seen only by 09:05) never reached Telegram. Both passes
    must give the same per-channel answer, and WeChat is not re-sent."""
    messages, events = _wire_0905_with_artifacts(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, "argv", ["brief_watchdog.py", *argv])
    _write_receipt(tmp_path, sent_ok=True, tg_ok=False)
    monkeypatch.setattr(watchdog, "send_wechat",
                        lambda *_a, **_k: pytest.fail("WeChat already has this brief"))

    assert watchdog.main() == 0
    assert not any(e.get("action") == "ok" for e in events)
    assert events[-1]["action"] == "mirror-telegram"
    assert events[-1]["fail_reason"] == "postflight cosend failed (tg_ok=false)"
    assert len(messages) == 1 and messages[0].endswith("CARD")


def test_0905_does_not_repeat_the_0836_telegram_mirror(tmp_path, monkeypatch):
    """The other direction of #2143 (#508): the 08:36 pass already mirrored this
    WeChat-only receipt, so 09:05 reads the dedupe flag and sends nothing."""
    messages, events = _wire_0905_with_artifacts(monkeypatch, tmp_path)
    _write_receipt(tmp_path, sent_ok=True, tg_ok=False)
    monkeypatch.setattr(sys, "argv", ["brief_watchdog.py"])
    assert watchdog.main() == 0
    assert len(messages) == 1

    monkeypatch.setattr(sys, "argv", ["brief_watchdog.py", "--check-missing"])
    assert watchdog.main() == 0
    assert len(messages) == 1
    assert events[-1]["action"] == "skip"


def test_0905_still_backstops_a_failed_wechat_send(tmp_path, monkeypatch):
    """Telegram landed and WeChat failed: 09:05 used to call that delivered and
    skip the WeChat retry the 08:36 pass would have made."""
    messages, events = _wire_0905_with_artifacts(monkeypatch, tmp_path)
    _write_receipt(tmp_path, sent_ok=False, tg_ok=True, out="ret=-2 prepare failed")
    retried = []
    monkeypatch.setattr(watchdog, "wechat_backstop",
                        lambda *args, **kwargs: retried.append((args, kwargs)))

    assert watchdog.main() == 0
    assert messages == []
    assert len(retried) == 1 and retried[0][0][3]["sent_ok"] is False
    assert retried[0][1]["body_source"] == "rebuilt-card"
    assert events[-1]["action"] == "ok"


@pytest.mark.parametrize('wechat_ok', [True, False])
def test_0836_old_receipt_never_duplicates_telegram_and_still_checks_wechat(
    tmp_path, monkeypatch, wechat_ok
):
    messages, events = _wire_0905_with_artifacts(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, 'argv', ['brief_watchdog.py'])
    marker = watchdog.delivery_receipts.receipt_path(
        tmp_path / 'memory' / '.tmp', 'brief', date=TODAY)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps(watchdog.delivery_receipts.build_receipt(
        ts=1, sent_ok=wechat_ok, tg_ok=True, out='ret=-2 prepare failed')))
    retried = []
    monkeypatch.setattr(watchdog, 'wechat_backstop',
                        lambda *args, **kwargs: retried.append(args))

    assert watchdog.main() == 0
    assert messages == []
    assert len(retried) == 1
    assert retried[0][3]['sent_ok'] is wechat_ok
    assert events[-1]['action'] == 'ok'


def test_missing_alert_dispatches_only_once_after_success(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    calls = {"dispatch": 0, "send": 0}

    def dispatch(_dry_run):
        calls["dispatch"] += 1
        return True, "ok"

    def send(_target, _message, _dry_run):
        calls["send"] += 1
        return True, "ok"

    monkeypatch.setattr(watchdog, "dispatch_brief_fallback", dispatch)
    monkeypatch.setattr(watchdog, "send_telegram", send)
    monkeypatch.setattr(watchdog, "log", lambda _event: None)
    _stub_outcome(monkeypatch)

    issues = ["plan_missing"]
    assert watchdog.alert_brief_missing(TODAY, False, issues) == 0
    assert watchdog.alert_brief_missing(TODAY, False, issues) == 0
    # 2 sends on the first pass: the 09:05 miss alert, then the outcome follow-up.
    assert calls == {"dispatch": 1, "send": 2}


def test_dispatch_state_is_persisted_before_notification_and_timeout_is_retried(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    calls = {"dispatch": 0, "send": 0}

    def dispatch(_dry_run):
        calls["dispatch"] += 1
        return True, "workflow queued"

    def send(_target, _message, _dry_run):
        calls["send"] += 1
        state = json.loads(watchdog.missing_state_path(TODAY).read_text())
        assert state["fallback_dispatch_attempted"] is True
        assert state["fallback_dispatch_succeeded"] is True
        if calls["send"] == 1:
            raise subprocess.TimeoutExpired(["openclaw", "message", "send"], 60)
        return True, "telegram delivered"

    monkeypatch.setattr(watchdog, "dispatch_brief_fallback", dispatch)
    monkeypatch.setattr(watchdog, "send_telegram", send)
    monkeypatch.setattr(watchdog, "log", lambda _event: None)
    _stub_outcome(monkeypatch)

    assert watchdog.alert_brief_missing(TODAY, False, ["brief_missing"]) == 0
    state = json.loads(watchdog.missing_state_path(TODAY).read_text())
    assert calls == {"dispatch": 1, "send": 3}
    assert state["notification_attempts"] == 2
    assert state["notification_succeeded"] is True
    assert "telegram delivered" in state["notification_out"]


def test_failed_notification_can_retry_later_without_redispatch(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    calls = {"dispatch": 0, "send": 0}

    def dispatch(_dry_run):
        calls["dispatch"] += 1
        return True, "workflow queued"

    def send_fails(_target, _message, _dry_run):
        calls["send"] += 1
        return False, "telegram unavailable"

    monkeypatch.setattr(watchdog, "dispatch_brief_fallback", dispatch)
    monkeypatch.setattr(watchdog, "send_telegram", send_fails)
    monkeypatch.setattr(watchdog, "log", lambda _event: None)
    _stub_outcome(monkeypatch)

    assert watchdog.alert_brief_missing(TODAY, False, ["plan_missing"]) == 0
    assert calls == {"dispatch": 1, "send": 3}
    state = json.loads(watchdog.missing_state_path(TODAY).read_text())
    assert state["fallback_dispatch_succeeded"] is True
    assert state["notification_succeeded"] is False

    monkeypatch.setattr(
        watchdog, "send_telegram",
        lambda *_args: calls.__setitem__("send", calls["send"] + 1) or (True, "ok"),
    )
    assert watchdog.alert_brief_missing(TODAY, False, ["plan_missing"]) == 0
    assert calls == {"dispatch": 1, "send": 5}
    state = json.loads(watchdog.missing_state_path(TODAY).read_text())
    assert state["notification_attempts"] == 3
    assert state["notification_succeeded"] is True


def test_dry_run_does_not_poison_recovery_state_or_dedupe(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(
        watchdog, "dispatch_brief_fallback", lambda _dry_run: (True, "dry dispatch")
    )
    monkeypatch.setattr(
        watchdog, "send_telegram", lambda *_args: (True, "dry telegram")
    )
    monkeypatch.setattr(watchdog, "log", lambda _event: None)
    _stub_outcome(monkeypatch, "pending", "(dry-run) outcome polling skipped")

    assert watchdog.alert_brief_missing(TODAY, True, ["brief_missing"]) == 0
    assert not watchdog.missing_state_path(TODAY).exists()
    assert not (
        tmp_path / "memory" / ".tmp" / f"watchdog-brief-missing-{TODAY}.done"
    ).exists()


def test_corrupt_state_suppresses_duplicate_dispatch_but_still_notifies(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    path = watchdog.missing_state_path(TODAY)
    path.parent.mkdir(parents=True)
    path.write_text("{bad json")
    calls = {"dispatch": 0, "send": 0}
    messages = []
    monkeypatch.setattr(
        watchdog,
        "dispatch_brief_fallback",
        lambda _dry_run: calls.__setitem__("dispatch", calls["dispatch"] + 1)
        or (True, "should not run"),
    )
    monkeypatch.setattr(
        watchdog,
        "send_telegram",
        lambda _target, message, _dry_run: (
            messages.append(message), calls.__setitem__("send", calls["send"] + 1),
            (True, "ok"))[2],
    )
    monkeypatch.setattr(watchdog, "log", lambda _event: None)
    _stub_outcome(monkeypatch)

    # dispatched is False here, so there is no run to poll and no follow-up.
    assert watchdog.alert_brief_missing(TODAY, False, ["brief_missing"]) == 0
    assert calls == {"dispatch": 0, "send": 1}
    state = json.loads(path.read_text())
    assert state["fallback_dispatch_attempted"] is True
    assert "state_error" in state
    # #3424: unreadable state is not "dispatch failed"; do not send kcn to a
    # manual dispatch that would bypass the double-writer gate.
    assert "恢复状态无法读取" in messages[0]
    assert "gh workflow run brief-fallback.yml" not in messages[0]


def _run_alert_capturing_messages(monkeypatch, tmp_path, outcome, detail, remote=([], "")):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    messages = []
    monkeypatch.setattr(
        watchdog, "dispatch_brief_fallback", lambda _dry_run: (True, "queued")
    )
    monkeypatch.setattr(
        watchdog, "send_telegram",
        lambda _target, message, _dry_run: (messages.append(message), (True, "ok"))[1],
    )
    monkeypatch.setattr(watchdog, "log", lambda _event: None)
    _stub_outcome(monkeypatch, outcome, detail)
    monkeypatch.setattr(watchdog, "_remote_brief_artifacts", lambda _today: remote)
    assert watchdog.alert_brief_missing(TODAY, False, ["brief_missing"]) == 0
    return messages


def test_the_dispatched_run_url_is_handed_to_the_outcome_poll(tmp_path, monkeypatch):
    """#512's fix is only real if the wiring carries it.

    `await_brief_fallback_outcome` can read the outcome straight from the run the
    dispatch named, but only if this caller passes that URL down. The stub in
    `_stub_outcome` accepts any kwargs, so nothing else in this file would notice
    the argument being dropped — and a dropped argument silently returns the whole
    path to the timestamp heuristic that #512 is about.
    """
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    run_url = "https://github.com/KCNyu/clawock/actions/runs/31656565034\n"
    seen = {}
    monkeypatch.setattr(
        watchdog, "dispatch_brief_fallback", lambda _dry_run: (True, run_url)
    )
    monkeypatch.setattr(watchdog, "send_telegram", lambda *_args: (True, "ok"))
    monkeypatch.setattr(watchdog, "log", lambda _event: None)
    monkeypatch.setattr(
        watchdog, "await_brief_fallback_outcome",
        lambda _since, _dry_run, **kw: (seen.update(kw), ("success", run_url))[1],
    )

    assert watchdog.alert_brief_missing(TODAY, False, ["brief_missing"]) == 0

    assert seen.get("dispatch_out") == run_url


def test_a_failed_fallback_run_is_reported_as_failed_not_as_dispatched_ok(
    tmp_path, monkeypatch
):
    """2026-08-11 regression: dispatch succeeded, the run failed 8 min later, and the
    only thing kcn was told was a green check. The follow-up must name the failure."""
    messages = _run_alert_capturing_messages(
        monkeypatch, tmp_path, "failure",
        "failure https://gh/run/1 plan.json v2 validation failed",
    )

    assert len(messages) == 2
    first, follow_up = messages
    # The 09:05 alert may say a dispatch happened, but must not claim it will land.
    assert "落盘并 push" not in first
    assert "🔴 off-host 兜底失败" in follow_up
    assert "plan.json v2 validation failed" in follow_up
    assert "✅" not in follow_up


def test_unfinished_fallback_run_is_reported_as_unverified_never_as_success(
    tmp_path, monkeypatch
):
    messages = _run_alert_capturing_messages(
        monkeypatch, tmp_path, "pending", "still in_progress after 15min: https://gh/2"
    )

    follow_up = messages[-1]
    assert "未确认" in follow_up
    assert "这不代表成功" in follow_up
    assert "✅" not in follow_up


def test_successful_fallback_run_is_the_only_case_that_claims_the_brief_exists(
    tmp_path, monkeypatch
):
    messages = _run_alert_capturing_messages(
        monkeypatch, tmp_path, "success", "https://gh/run/3"
    )

    follow_up = messages[-1]
    assert follow_up.startswith("✅ off-host 兜底已完成")
    assert "https://gh/run/3" in follow_up


def test_outcome_is_persisted_so_a_later_pass_can_see_what_happened(
    tmp_path, monkeypatch
):
    _run_alert_capturing_messages(
        monkeypatch, tmp_path, "failure", "failure https://gh/run/4"
    )

    state = json.loads(watchdog.missing_state_path(TODAY).read_text())
    assert state["fallback_outcome"] == "failure"
    assert "https://gh/run/4" in state["fallback_outcome_detail"]


def _wire_main(monkeypatch, tmp_path, argv, hk_closed, us_closed):
    """Run main() against a tmp workspace with a stubbed calendar and no I/O."""
    events, calls = [], {"dispatch": 0, "send": 0}
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(watchdog.trading_calendar, "closed_reason",
                        lambda market, *a, **kw: {"hk": hk_closed,
                                                  "us": us_closed}[market])
    monkeypatch.setattr(watchdog, "log", events.append)
    monkeypatch.setattr(watchdog, "dispatch_brief_fallback",
                        lambda _dry: (calls.__setitem__("dispatch",
                                                        calls["dispatch"] + 1),
                                      (True, "ok"))[1])
    monkeypatch.setattr(watchdog, "send_telegram",
                        lambda _t, _m, _d: (calls.__setitem__("send",
                                                              calls["send"] + 1),
                                            (True, "ok"))[1])
    _stub_outcome(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["brief_watchdog.py", *argv])
    return events, calls


@pytest.mark.parametrize("argv", [[], ["--check-missing"]])
def test_both_markets_closed_is_not_a_missing_brief(tmp_path, monkeypatch, argv):
    """2026-12-25 shape: no brief was due, so nothing is missing.

    brief_preflight skips only when HK and US are BOTH closed, and then writes a
    blockless sentinel — no pre-open.md, no plan.json. `inspect_brief_artifacts`
    only asks whether those files exist, so without this gate the 09:05 pass
    pages kcn and dispatches brief-fallback.yml to have a vendor LLM write a
    pre-market brief for a day neither market opens.
    """
    events, calls = _wire_main(monkeypatch, tmp_path, argv,
                               hk_closed="节假日休市", us_closed="节假日休市")

    assert watchdog.main() == 0
    assert calls == {"dispatch": 0, "send": 0}
    assert events[-1]["action"] == "skip"
    assert events[-1]["closed_reason"] == "港股节假日休市+美股节假日休市"


def test_one_market_open_still_earns_a_brief(tmp_path, monkeypatch):
    """The gate is narrow on purpose — either market trading still earns a brief."""
    events, calls = _wire_main(monkeypatch, tmp_path, ["--check-missing"],
                               hk_closed="节假日休市", us_closed=None)

    assert watchdog.main() == 0
    assert calls["dispatch"] == 1          # the miss detector did its job
    assert not any(e.get("closed_reason") for e in events)


def test_a_green_run_that_left_plan_missing_is_not_reported_as_generated(
    tmp_path, monkeypatch
):
    """#3452: already-exists concludes success while generating nothing.

    Verifying the brief on the data-plane archive is what separates "the run
    finished" from "the artifact is there".
    """
    messages = _run_alert_capturing_messages(
        monkeypatch, tmp_path, "success", "https://gh/run/3",
        remote=(["plan_missing"], ""),
    )
    follow_up = messages[-1]
    assert "已在 data-plane 归档核实简报" not in follow_up
    assert "plan_missing" in follow_up
    assert follow_up.startswith("🔴")


def test_an_unreadable_origin_is_unverified_not_success(tmp_path, monkeypatch):
    messages = _run_alert_capturing_messages(
        monkeypatch, tmp_path, "success", "https://gh/run/3",
        remote=(None, "git fetch failed: network down"),
    )
    follow_up = messages[-1]
    assert "✅" not in follow_up
    assert "无法复核产物" in follow_up


def _wire_brief_backstop(tmp_path, monkeypatch, **receipt_fields):
    from clawock.harness import _watchdog_common
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    # wechat_backstop logs through its own module, not the watchdog's re-export.
    monkeypatch.setattr(_watchdog_common, "log", lambda _event: None)
    _write_brief(tmp_path)
    _write_plan(tmp_path, [{"action": "hold_and_watch"}])
    _write_receipt(tmp_path, **receipt_fields)
    monkeypatch.setattr(watchdog.trading_calendar, "hkt_today",
                        lambda: date.fromisoformat(TODAY))
    monkeypatch.setattr(watchdog.trading_calendar, "closed_reason",
                        lambda _market, *_a, **_k: None)
    monkeypatch.setattr(watchdog, "resolve_wechat_target",
                        lambda: ("wechat", "to", "account"))
    monkeypatch.setattr(watchdog, "telegram_target", lambda: "target")
    monkeypatch.setattr(watchdog, "log", lambda _event: None)


def test_wechat_backstop_replays_the_bytes_the_failed_send_recorded(tmp_path, monkeypatch):
    """#3443's receipt field is the delivered card, not a rebuild of today."""
    _wire_brief_backstop(tmp_path, monkeypatch, sent_ok=False, tg_ok=True,
                         wechat_body="EXACT FAILED CARD")
    sent = []
    monkeypatch.setattr(
        watchdog, "send_wechat",
        lambda *_a, **_k: (sent.append(_a[3]), (True, "ok"))[1])
    monkeypatch.setattr(
        watchdog, "build_brief_card",
        lambda *_a, **_k: pytest.fail("a recorded card must be replayed, not rebuilt"))
    monkeypatch.setattr(sys, "argv", ["brief_watchdog.py", "--dry-run"])

    assert watchdog.main() == 0
    assert sent == ["EXACT FAILED CARD"]


def test_backstop_labels_the_delivered_version_only_while_it_is_current(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from clawock.harness import brief_versions

    version = brief_versions.capture(
        tmp_path, TODAY, "# brief",
        at=datetime(2026, 7, 17, 8, 32, tzinfo=timezone(timedelta(hours=8))))
    _wire_brief_backstop(
        tmp_path, monkeypatch, sent_ok=True, tg_ok=False,
        brief_version=version["id"])
    calls = []
    monkeypatch.setattr(
        watchdog, "build_brief_card",
        lambda _day, **kw: calls.append(kw) or "CARD")
    monkeypatch.setattr(watchdog, "send_telegram", lambda *_a, **_k: (True, "ok"))
    monkeypatch.setattr(sys, "argv", ["brief_watchdog.py", "--dry-run"])

    assert watchdog.main() == 0
    assert calls[-1]["version"] == version["id"]

    # A later revision makes the delivered id stale; the rebuilt card must not
    # claim to be the archived version it no longer matches.
    brief_versions.capture(
        tmp_path, TODAY, "# brief\n\ncorrected",
        at=datetime(2026, 7, 17, 9, 2, tzinfo=timezone(timedelta(hours=8))))
    calls.clear()
    assert watchdog.main() == 0
    assert "version" not in calls[-1]
