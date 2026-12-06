"""Deliver the private memory mirror's commit summary to Telegram."""

from clawock.providers.notifications import Notifier, Recipient
from clawock.safe_io import safe_write_text


def notify_commit(state, commit, *, change_summary, commit_url, target, log):
    """Advance the mirror's cursor under the caller's existing sync lock."""
    cursor = state / "notified-telegram"
    if cursor.exists():
        previous = cursor.read_text().strip()
    else:
        # A mirror that predates Telegram has already announced this history.
        legacy = state / "notified"
        previous = legacy.read_text().strip() if legacy.exists() else ""
        safe_write_text(cursor, previous + "\n")

    if previous == commit:
        return

    _, card = change_summary(previous, commit)
    if card:
        message = "私有记忆镜像已更新\n" + "\n".join(card) + "\n" + commit_url
        notifier = Notifier(tag="private-memory-mirror", log=log,
                            state=state / "notification-receipts")
        result = notifier.send(Recipient("telegram", target or ""), message,
                               event_id=f"private-mirror:{commit}", retry_unknown=True)
        if not result.reached_target:
            reason = result.failure_reason or result.status
            raise RuntimeError(f"mirror notice pending on Telegram ({reason})")
        print("Mirror notification confirmed on Telegram.")

    safe_write_text(cursor, commit + "\n")
