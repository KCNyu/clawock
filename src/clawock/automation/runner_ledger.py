"""Read host attempts without deciding recovery or product success."""

import json
from datetime import datetime, timezone
from pathlib import Path

from clawock.scheduling import HKT


def attempts(path: Path, job: str, *, day: str | None = None):
    """Group interleaved events in first-seen order. A skip is not a run.

    Watchdogs select a local day before grouping, while outcome reconciliation
    needs the whole history, including attempts spanning midnight.
    """
    groups = {}
    try:
        with path.open(encoding="utf-8") as stream:
            # Retain the historical splitlines delimiters within a physical line.
            for line in (part for raw in stream for part in raw.splitlines()):
                try:
                    event = json.loads(line)
                    if not isinstance(event, dict) or event.get("job") != job:
                        continue
                    tag = event.get("tag")
                    if not isinstance(tag, str) or not tag:
                        continue
                    stamp = datetime.fromisoformat(event["ts"])
                except (ValueError, TypeError, KeyError):
                    continue
                if day is not None:
                    stamp = stamp.astimezone(HKT)
                    if stamp.date().isoformat() != day:
                        continue
                elif stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                groups.setdefault(tag, []).append((stamp, event))
    except OSError:
        return

    for tag, events in groups.items():
        if events[-1][1].get("event") == "skip":
            continue
        start = next((t for t, e in events if e.get("event") == "start"), events[0][0])
        end = next(((t, e) for t, e in reversed(events) if e.get("event") == "end"), None)
        yield tag, start, end, events
