import json
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

from clawock.providers import notifications as notice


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
    first = notifier.fanout("body", legs, event_id="event")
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
