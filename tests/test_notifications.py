import hashlib
import io
import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from clawock.providers import gateway_send
from clawock.providers import notifications as notice

KCN = "fixture-user@im.wechat"
INBOUND = 1_789_100_000.0


def _inbound_accounts(tmp_path, at=INBOUND, target=KCN):
    accounts = tmp_path / "accounts"
    accounts.mkdir(exist_ok=True)
    path = accounts / "bot.context-tokens.json"
    path.write_text(json.dumps({target: "token"}))
    os.utime(path, (at, at))
    return accounts


def _dispatch(monkeypatch, tmp_path, *, reply):
    monkeypatch.setenv("CLAWOCK_DISPATCH_TRANSPORT", "cli")
    state = tmp_path / "state"
    state.mkdir()
    sends = []

    def run(cmd):
        channel = cmd[cmd.index("--channel") + 1]
        message = cmd[cmd.index("-m") + 1]
        sends.append((channel, message))
        return reply(channel)

    monkeypatch.delenv("CLAWOCK_DELIVERY_DISABLED", raising=False)
    monkeypatch.setattr(notice.OpenClawDelivery, "_run", lambda self, cmd: run(cmd))
    monkeypatch.setattr(notice, "gateway_ready", lambda **_: True)
    monkeypatch.setattr(notice.time, "sleep", lambda _: None)
    monkeypatch.setenv("NOTIFY_CHANNEL", "openclaw-weixin")
    monkeypatch.setenv("NOTIFY_TARGET", KCN)
    monkeypatch.setenv("TELEGRAM_CHANNEL", "telegram")
    monkeypatch.setenv("TELEGRAM_TARGET", "tg")
    monkeypatch.setattr(sys, "argv", [
        "notifications", "--state", str(state), "--event", "event-1",
        "--channels", "weixin,telegram",
    ])
    monkeypatch.setattr(sys, "stdin", io.StringIO("正文"))
    return state, sends


def setup_notifier(monkeypatch, tmp_path, runner):
    monkeypatch.delenv("CLAWOCK_DELIVERY_DISABLED", raising=False)
    monkeypatch.setattr(notice.OpenClawDelivery, "_run", lambda self, cmd: runner(cmd))
    monkeypatch.setattr(notice, "gateway_ready", lambda **_: True)
    events = []
    notifier = notice.Notifier(tag="test", log=events.append, state=tmp_path, retry_delay=0)
    return notifier, events


def test_fanout_retries_only_failed_leg_and_reuses_wechat_receipt(monkeypatch, tmp_path):
    attempts = []
    def run(cmd):
        channel = cmd[cmd.index("--channel") + 1]
        attempts.append(channel)
        if channel == "telegram":
            return 1, "chat not found"
        return 0, '{"messageId":"wx-123"}'

    notifier, events = setup_notifier(monkeypatch, tmp_path, run)
    legs = {"wechat": notice.Recipient("openclaw-weixin", "wx"),
            "telegram": notice.Recipient("telegram", "tg")}
    probes = []
    monkeypatch.setattr(notice, "gateway_ready", lambda **kw: probes.append(kw) or True)
    first = notifier.fanout("body", legs, event_id="event")
    assert len(probes) == 2  # shared first check and a fresh Telegram retry
    assert first["wechat"].receipt == "wx-123"
    assert first["telegram"].failure_reason == "channel_error"
    assert attempts.count("telegram") == 2
    assert {row["attempt"] for row in events if row["channel"] == "telegram"} == {1, 2}
    notifier.fanout("another rendering", legs, event_id="event")
    assert attempts.count("openclaw-weixin") == 1
    assert any(row["deduplicated"] and row["message_id"] == "wx-123" for row in events)


def test_wait_for_gateway_and_concurrent_event_deduplication(monkeypatch, tmp_path):
    attempts = []
    checks = iter([False, True])
    notifier, events = setup_notifier(
        monkeypatch, tmp_path, lambda cmd: (attempts.append(cmd) or 0, '{"messageId": "456"}'))
    monkeypatch.setattr(notice, "gateway_ready", lambda **_: next(checks))
    monkeypatch.setattr(notice.time, "sleep", lambda _: None)
    barrier = threading.Barrier(2)

    def send():
        barrier.wait(timeout=5)
        return notifier.send(notice.Recipient("telegram", "tg"), "body")

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert [result.receipt for result in pool.map(lambda _: send(), range(2))] == ["456", "456"]
    assert len(attempts) == 1
    assert [(row["attempt"], row["deduplicated"]) for row in events] == [(1, False), (0, True)]


def test_timeout_remains_ambiguous_across_replay(monkeypatch, tmp_path):
    attempts = []
    def run(cmd):
        attempts.append(cmd)
        raise subprocess.TimeoutExpired(cmd[:3], 60)

    notifier, events = setup_notifier(monkeypatch, tmp_path, run)
    target = notice.Recipient("telegram", "tg")
    assert notifier.send(target, "body").status == "unknown"
    assert notifier.send(target, "body").failure_reason == "timeout"
    assert len(attempts) == 1
    assert events[-1]["sent_ok"] is False


def test_unready_gateway_leaves_event_retryable(monkeypatch, tmp_path):
    notifier, events = setup_notifier(
        monkeypatch, tmp_path, lambda cmd: (0, json.dumps({"messageId": "456"})))
    notifier.health_wait = 0
    target = notice.Recipient("telegram", "tg")
    monkeypatch.setattr(notice, "gateway_ready", lambda **_: False)
    assert notifier.send(target, "body").failure_reason == "gateway_unready"
    assert [row["attempt"] for row in events] == [1, 2]
    monkeypatch.setattr(notice, "gateway_ready", lambda **_: True)
    assert notifier.send(target, "body").receipt == "456"


def test_dispatch_wechat_leg_annotates_and_records_allowance(monkeypatch, tmp_path):
    accounts = _inbound_accounts(tmp_path)
    ledger = tmp_path / "sends.json"
    for index in range(7):
        notice.wechat_allowance.record(
            KCN, "x", True, ledger=ledger, now=INBOUND + index)
    monkeypatch.setattr(notice, "_wechat_sends_ledger", lambda: ledger)
    monkeypatch.setattr(notice.wechat_allowance, "_accounts_dir", lambda: accounts)
    state, sends = _dispatch(
        monkeypatch, tmp_path, reply=lambda channel: (0, '{"messageId":"1"}'))

    notice._dispatch_main()

    sent = dict(sends)
    assert "📮 微信本轮还能再推 1 条" in sent["openclaw-weixin"]
    assert sent["telegram"] == "正文"
    assert json.loads(ledger.read_text())[-1]["ok"] is True
    events = [json.loads(line) for line in
              (state / "notifications.jsonl").read_text().splitlines()]
    wechat = [event for event in events if event["channel"] == "openclaw-weixin"]
    assert wechat and wechat[-1]["sent_ok"] is True
    assert wechat[-1]["wechat_allowance_remaining"] == 1


def test_dispatch_wechat_failure_is_classified_with_the_detail(monkeypatch, tmp_path):
    accounts = _inbound_accounts(tmp_path)
    ledger = tmp_path / "sends.json"
    monkeypatch.setattr(notice, "_wechat_sends_ledger", lambda: ledger)
    monkeypatch.setattr(notice.wechat_allowance, "_accounts_dir", lambda: accounts)
    state, sends = _dispatch(
        monkeypatch, tmp_path,
        reply=lambda channel: ((1, "sendMessage ret=-2 errmsg=prepare failed")
                               if channel == "openclaw-weixin"
                               else (0, '{"messageId":"1"}')),
    )

    notice._dispatch_main()

    assert [channel for channel, _ in sends].count("openclaw-weixin") == 1
    events = [json.loads(line) for line in
              (state / "notifications.jsonl").read_text().splitlines()]
    wechat = [event for event in events if event["channel"] == "openclaw-weixin"]
    assert len(wechat) == 1
    assert all(event["sent_ok"] is False for event in wechat)
    assert all(event["wechat_failure_kind"] == "allowance_exhausted"
               for event in wechat)
    assert all("prepare failed" in event["detail"] for event in wechat)
    assert json.loads(ledger.read_text())[-1]["ok"] is False


def test_report_allowance_failure_skips_retry_but_recovery_can_send(monkeypatch, tmp_path):
    replies = iter([(1, "sendMessage ret=-2 errmsg=prepare failed"), (0, '{"messageId":"1"}')])
    notifier, events = setup_notifier(monkeypatch, tmp_path, lambda cmd: next(replies))
    monkeypatch.setenv("CLAWOCK_REPORT_TRANSPORT", "cli")
    notifier.report_gateway = True
    recipient = notice.Recipient("openclaw-weixin", KCN)
    assert notifier.send(recipient, "text", event_id="event").status == "failed"
    assert len(events) == 1 and events[0]["wechat_failure_kind"] == "allowance_exhausted"
    assert notifier.send(recipient, "text", event_id="event").status != "failed"


def test_dispatch_skips_exhausted_wechat_leg_and_explains_on_telegram(
        monkeypatch, tmp_path, capsys):
    accounts = _inbound_accounts(tmp_path)
    ledger = tmp_path / "sends.json"
    for index in range(9):
        notice.wechat_allowance.record(
            KCN, "x", True, ledger=ledger, now=INBOUND + index)
    before = ledger.read_text()
    monkeypatch.setattr(notice, "_wechat_sends_ledger", lambda: ledger)
    monkeypatch.setattr(notice.wechat_allowance, "_accounts_dir", lambda: accounts)
    state, sends = _dispatch(
        monkeypatch, tmp_path, reply=lambda channel: (0, '{"messageId":"1"}'))

    notice._dispatch_main()

    assert len(sends) == 1 and sends[0][0] == "telegram"
    assert sends[0][1].startswith("正文")
    assert notice.wechat_allowance.EXHAUSTED_NOTE in sends[0][1]
    assert capsys.readouterr().out.strip() == "telegram|weixin"
    assert ledger.read_text() == before
    events = [json.loads(line) for line in
              (state / "notifications.jsonl").read_text().splitlines()]
    wechat = [event for event in events if event["channel"] == "openclaw-weixin"]
    assert len(wechat) == 1
    event = wechat[0]
    assert event["status"] == "failed" and event["reason"] == "allowance_exhausted"
    assert event["wechat_failure_kind"] == "allowance_exhausted"
    assert event["wechat_allowance_skipped"] is True
    assert event["wechat_allowance_remaining"] == -1
    receipts = state / "notification-receipts"
    key = json.dumps(["event-1", "openclaw-weixin", KCN, None])
    wechat_receipt = receipts / (hashlib.sha256(key.encode()).hexdigest() + ".json")
    assert not wechat_receipt.exists()


def test_dispatch_sends_the_last_allowed_wechat_push_with_the_note(
        monkeypatch, tmp_path):
    accounts = _inbound_accounts(tmp_path)
    ledger = tmp_path / "sends.json"
    for index in range(8):
        notice.wechat_allowance.record(
            KCN, "x", True, ledger=ledger, now=INBOUND + index)
    monkeypatch.setattr(notice, "_wechat_sends_ledger", lambda: ledger)
    monkeypatch.setattr(notice.wechat_allowance, "_accounts_dir", lambda: accounts)
    state, sends = _dispatch(
        monkeypatch, tmp_path, reply=lambda channel: (0, '{"messageId":"1"}'))

    notice._dispatch_main()

    sent = dict(sends)
    assert "这是本轮最后一条微信推送" in sent["openclaw-weixin"]
    assert sent["telegram"] == "正文"
    assert len(json.loads(ledger.read_text())) == 9
    events = [json.loads(line) for line in
              (state / "notifications.jsonl").read_text().splitlines()]
    wechat = [event for event in events if event["channel"] == "openclaw-weixin"]
    assert wechat[-1]["wechat_allowance_remaining"] == 0
    assert "wechat_allowance_skipped" not in wechat[-1]


def test_dispatch_gateway_keeps_ambiguous_leg_and_falls_back_only_before_send(
        monkeypatch, tmp_path):
    state, sends = _dispatch(
        monkeypatch, tmp_path, reply=lambda channel: (0, '{"messageId":"42"}'))
    monkeypatch.delenv("CLAWOCK_DISPATCH_TRANSPORT")
    monkeypatch.setattr(notice, "_wechat_sends_ledger", lambda: tmp_path / "ledger")
    accounts = _inbound_accounts(tmp_path)
    monkeypatch.setattr(notice.wechat_allowance, "_accounts_dir", lambda: accounts)
    calls = []

    def gateway(params, timeout):
        calls.append((params["channel"], params["to"]))
        if params["channel"] == "telegram":
            return None, "connect_rejected"
        raise subprocess.TimeoutExpired("gateway send", timeout)

    monkeypatch.setattr(gateway_send, "send_local", gateway)
    notice._dispatch_main()
    assert sorted(calls) == [("openclaw-weixin", KCN), ("telegram", "tg")]
    assert sends == [("telegram", "正文")]
    events = [json.loads(line) for line in (state / "notifications.jsonl").read_text().splitlines()]
    assert any(e["action"] == "dispatch-gateway-fallback" and e["channel"] == "telegram"
               for e in events)
    assert any(e["channel"] == "openclaw-weixin" and e["status"] == "unknown"
               and e["reason"] == "timeout" for e in events)


def test_fanout_probe_scope_and_receipt_replay(monkeypatch, tmp_path):
    notifier, _ = setup_notifier(monkeypatch, tmp_path, lambda cmd: (0, '{"messageId": "7"}'))
    legs = {key: notice.Recipient("telegram", key) for key in ("a", "b")}
    probes = []
    monkeypatch.setattr(notice, "gateway_ready", lambda **kw: probes.append(kw) or True)
    for event in ("one", "one", "two"):
        assert list(notifier.fanout("body", legs, event_id=event)) == list(legs)
    assert len(probes) == 2
    notifier.send(legs["a"], "other")
    assert len(probes) == 3


def test_delayed_leg_rechecks_gateway(monkeypatch):
    clock = [0]
    monkeypatch.setattr(notice.time, "monotonic", lambda: clock[0])
    replies = iter([True, False])
    monkeypatch.setattr(notice, "gateway_ready", lambda **kw: next(replies))
    probe = notice._FirstProbe()
    assert probe.check(2)
    clock[0] += 1
    assert not probe.check(2)


def test_slow_first_probe_cannot_exceed_other_leg_budget(monkeypatch):
    started = threading.Event()
    release = threading.Event()

    def slow(**kw):
        started.set()
        return release.wait(5)

    monkeypatch.setattr(notice, "gateway_ready", slow)
    probe = notice._FirstProbe()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(probe.check, 5)
        try:
            assert started.wait(5)
            assert not probe.check(0)
        finally:
            release.set()
        assert future.result()


def test_report_attempts_carry_cron_tag_without_changing_event_identity(monkeypatch, tmp_path):
    notifier, events = setup_notifier(monkeypatch, tmp_path, lambda cmd: (0, '{"messageId":"1"}'))
    monkeypatch.setenv("CLAWOCK_REPORT_RUN_TAG", "slot-1")
    monkeypatch.setenv("CLAWOCK_REPORT_TRANSPORT", "cli")
    notifier.report_gateway = True
    notifier.send(notice.Recipient("telegram", "tg"), "text", event_id="event")
    assert events[0]["cron_tag"] == "slot-1" and events[0]["event_id"] == "event"
