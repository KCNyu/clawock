"""Hand an already validated 09:20 host audit to a ready dashboard publish."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from time import sleep, time

from clawock.publish.offhost_inputs import verify
from clawock.safe_io import file_lock, safe_write_text

AUDIT_PATH = "assets/data/validation.json"
JOIN_WINDOW_SECONDS = 45
HKT = timezone(timedelta(hours=8))


def during_shared_tick():
    now = datetime.now(HKT)
    return now.weekday() < 5 and (now.hour, now.minute) == (9, 20)


def pending_path(store, root):
    target = json.dumps([store.branch, store.remote])
    key = hashlib.sha256(target.encode()).hexdigest()
    return root / ".cache" / "data-plane-audit-batches" / key


def publish_audit(store, root, files, *, join_dashboard=False):
    def publish():
        return store.publish(files, label="data: audit off-host report inputs", overlay=True)

    if not join_dashboard:
        return publish()

    pending = pending_path(store, root)
    try:
        pending.parent.mkdir(parents=True, exist_ok=True)
        with file_lock(str(pending)):
            try:
                safe_write_text(pending, json.dumps(
                    {"expires": time() + JOIN_WINDOW_SECONDS, "files": files},
                    ensure_ascii=False))
                sleep(JOIN_WINDOW_SECONDS)
            finally:
                pending.unlink(missing_ok=True)
    except OSError as exc:
        print(f"data-plane: audit handoff unavailable ({type(exc).__name__})")
    # A successful join already has these exact bytes. The usual publish
    # verifies that on the freshly fetched parent and otherwise pushes them.
    return publish()


def pending_audit(store, root, previous):
    """Return the complete audited write set so the joined commit can repair it."""
    try:
        handoff = json.loads(pending_path(store, root).read_bytes())
        if handoff["expires"] <= time():
            return {}
        files = handoff["files"]
        validation = files[AUDIT_PATH]
        audit = json.loads(validation)
        if audit["ok"] is not True:
            return {}
        current = store.read(previous, AUDIT_PATH) if previous else None
        if current and json.loads(current)["checked_at"] >= audit["checked_at"]:
            return {}
        verify({name: body for name, body in files.items() if name != AUDIT_PATH})
        return files
    except (OSError, KeyError, TypeError, ValueError):
        # The audit producer retains the standalone fallback.
        return {}
