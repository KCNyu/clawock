import pytest

from clawock.automation.memory_mirror import notify_commit
from clawock.providers import notifications


@pytest.fixture
def mirror(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    calls, events = [], []
    transport = {"response": (0, '{"messageId": "123"}')}

    def run(command):
        calls.append(command)
        return transport["response"]

    monkeypatch.delenv("CLAWOCK_DELIVERY_DISABLED", raising=False)
    monkeypatch.setattr(notifications, "gateway_ready", lambda **_: True)
    monkeypatch.setattr(notifications.OpenClawDelivery, "_run", lambda self, cmd: run(cmd))
    monkeypatch.setattr(notifications.time, "sleep", lambda _: None)

    def notify(summary):
        notify_commit(state, "new", change_summary=summary,
                      commit_url="https://example.org/commit/new", target="test-chat",
                      log=events.append)

    return state, notify, calls, events, transport


def test_empty_summary_advances_cursor_without_sending(mirror):
    state, notify, calls, _, _ = mirror
    notify(lambda *_: (["changes outside the card"], []))
    assert not calls
    assert (state / "notified-telegram").read_text() == "new\n"


def test_same_commit_sends_once_and_reuses_confirmed_receipt(mirror):
    state, notify, calls, events, _ = mirror
    cursor = state / "notified-telegram"
    summary = lambda *_: ([], ["MEMORY.md changed"])
    notify(summary)
    notify(lambda *_: pytest.fail("same commit should skip summary"))
    cursor.unlink()  # Simulate a confirmed send followed by an interrupted cursor write.
    notify(summary)

    (command,) = calls
    assert command[command.index("--channel") + 1] == "telegram"
    assert command[command.index("-m") + 1] == (
        "私有记忆镜像已更新\nMEMORY.md changed\nhttps://example.org/commit/new"
    )
    assert [(e["event_id"], e["status"], e["message_id"], e["deduplicated"]) for e in events] == [
        ("private-mirror:new", "confirmed", "123", False),
        ("private-mirror:new", "confirmed", "123", True),
    ]
    assert cursor.read_text() == "new\n"


@pytest.mark.parametrize(("error", "attempts"), [("chat not found", 2), ("gateway timeout after 10ms", 1)])
def test_unconfirmed_send_does_not_advance_cursor(mirror, error, attempts):
    state, notify, calls, _, transport = mirror
    (state / "notified").write_text("new\n")
    cursor = state / "notified-telegram"
    cursor.write_text("old\n")
    transport["response"] = (1, error)

    def summary(old, new):
        assert (old, new) == ("old", "new")
        return [], ["MEMORY.md changed"]

    with pytest.raises(RuntimeError, match="mirror notice pending on Telegram"):
        notify(summary)
    assert cursor.read_text() == "old\n"
    assert (state / "notified").read_text() == "new\n"
    assert len(calls) == attempts


def test_legacy_cursor_seeds_telegram_without_replaying_commit(mirror):
    state, notify, calls, _, _ = mirror
    (state / "notified").write_text("new\n")
    notify(lambda *_: pytest.fail("legacy commit should skip summary"))
    assert not calls
    assert (state / "notified-telegram").read_text() == "new\n"


def test_timeout_then_recovery_retries_transport_and_advances_cursor(mirror):
    state, notify, calls, events, transport = mirror
    cursor = state / "notified-telegram"
    cursor.write_text("old\n")
    summary = lambda old, new: ([], ["MEMORY.md changed"])

    transport["response"] = (1, "gateway timeout after 10ms")
    with pytest.raises(RuntimeError, match=r"mirror notice pending on Telegram \(timeout\)"):
        notify(summary)
    assert cursor.read_text() == "old\n"
    assert len(calls) == 1

    transport["response"] = (0, '{"messageId": "999"}')
    notify(summary)
    assert cursor.read_text() == "new\n"
    assert len(calls) == 2

    # Confirmed receipt still deduplicates if the cursor is lost after delivery.
    cursor.unlink()
    notify(summary)
    assert len(calls) == 2
    assert cursor.read_text() == "new\n"
    assert [(e["status"], e["deduplicated"]) for e in events] == [
        ("unknown", False),
        ("confirmed", False),
        ("confirmed", True),
    ]


def test_stale_unknown_receipt_does_not_pin_commit(mirror):
    state, notify, calls, _, transport = mirror
    cursor = state / "notified-telegram"
    cursor.write_text("old\n")
    summary = lambda old, new: ([], ["MEMORY.md changed"])

    with notifications._receipt_lock(
        state / "notification-receipts", "private-mirror:new",
        notifications.Recipient("telegram", "test-chat"),
    ) as path:
        notifications._save(path, {"status": "unknown", "failure_reason": "interrupted"})

    transport["response"] = (0, '{"messageId": "1001"}')
    notify(summary)
    assert len(calls) == 1
    assert cursor.read_text() == "new\n"
