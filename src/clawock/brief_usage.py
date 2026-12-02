"""Private, local byte counts for brief context supplied to a consumer.

Set CLAWOCK_BRIEF_TRACE=0 to disable new records. Retention uses UTC days;
CLAWOCK_BRIEF_TRACE_RETENTION_DAYS can shorten the default 30-day window.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import stat


def _days():
    try:
        return min(30, max(1, int(os.environ.get("CLAWOCK_BRIEF_TRACE_RETENTION_DAYS", "30"))))
    except ValueError:
        return 30


@contextmanager
def _directory(*, create):
    # A fixed path outside the workspace stays out of runtime and publication
    # inputs. Refuse symlinks and writable or foreign-owned ancestors.
    path = Path.home().resolve()
    parts = (".local", "state", "clawock", "brief-context-usage")
    for index, part in enumerate(parts):
        path /= part
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & (0o077 if index == len(parts) - 1 else 0o022)):
            raise PermissionError("brief usage directory is not private")
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


def _owner_file(info):
    return (stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
            and info.st_uid == os.geteuid() and info.st_nlink == 1)


def _expire(fd, utc_day, *, dry_run=False):
    cutoff = (utc_day - timedelta(days=_days() - 1)).isoformat()
    files = size = 0
    for name in os.listdir(fd):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.jsonl", name) or name[:10] >= cutoff:
            continue
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if _owner_file(info):
            if not dry_run:
                os.unlink(name, dir_fd=fd)
            files += 1
            size += info.st_size
    return files, size


def expire(*, dry_run=False, now=None):
    """Use the host's daily cleanup to expire days even when the brief is idle."""
    utc_day = (now or datetime.now(timezone.utc)).date()
    try:
        with _directory(create=False) as fd:
            return _expire(fd, utc_day, dry_run=dry_run)
    except OSError:
        return 0, 0


def record(generation_id, section, byte_count):
    """Record successful context exposure using only generation, section and bytes."""
    if os.environ.get("CLAWOCK_BRIEF_TRACE") == "0" or os.environ.get("GITHUB_ACTIONS") == "true":
        return
    if not isinstance(generation_id, str) or not re.fullmatch(r"[a-f0-9]{16}", generation_id):
        return
    if not re.fullmatch(r"[a-z][a-z_]{0,48}", section):
        return
    row = json.dumps({"generation_id": generation_id, "section": section, "bytes": byte_count})
    utc_day = datetime.now(timezone.utc).date()
    try:
        with _directory(create=True) as fd:
            _expire(fd, utc_day)
            day = os.open(f"{utc_day}.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT
                          | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=fd)
            try:
                if _owner_file(os.fstat(day)):
                    os.write(day, (row + "\n").encode("ascii"))
            finally:
                os.close(day)
    except OSError:
        # Tracing may degrade independently of context delivery.
        return
