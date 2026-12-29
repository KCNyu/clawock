#!/usr/bin/env python3
"""Private recall counter for the shared memory store.

Every reader appends one line per recall to
`${SHARED_MEMORY_STATE:-~/.local/state/shared-memory}/recall.jsonl`:

    {"ts":"2026-11-08T18:00:00+08:00","source":"python-search","topics":["feedback-x"]}

No query text, no snippets, no user id. The file is 0600 and lives outside the store and
the repository. `stats` derives `recall-stats.json` (`count`, `last_recalled`, `sources`
per topic), which is what the nightly retirement report reads.

Appends are best-effort: a failed counter write must never fail a search or a read.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path

STATE_DIR = Path(os.environ.get("SHARED_MEMORY_STATE", "~/.local/state/shared-memory")).expanduser()
LOG_NAME = "recall.jsonl"
STATS_NAME = "recall-stats.json"
SOURCES = ("openclaw-supplement", "openclaw-get", "python-search", "python-read",
           "cron-brief", "inject-direct", "inject-worker", "inject-investment-cron")


def state_dir() -> Path:
    return Path(os.environ.get("SHARED_MEMORY_STATE", str(STATE_DIR))).expanduser()


def log_path() -> Path:
    override = os.environ.get("SHARED_MEMORY_RECALL_LOG")
    return Path(override).expanduser() if override else state_dir() / LOG_NAME


SLUG_CHARS = re.compile(r"[\w./-]+")


def _clean_topics(topics) -> list[str]:
    seen: dict[str, None] = {}
    for topic in topics or ():
        slug = str(topic).strip().removesuffix(".md")
        if ".." not in slug and SLUG_CHARS.fullmatch(slug):
            seen[slug] = None
    return list(seen)


def record(source: str, topics, *, when: dt.datetime | None = None) -> bool:
    """Append one recall event. Returns True when it was written.

    Never raises: a memory read must not fail because the counter is unavailable.
    """
    if os.environ.get("SHARED_MEMORY_RECALL", "").lower() in ("0", "off", "false"):
        return False
    slugs = _clean_topics(topics)
    if not source or not slugs:
        return False
    stamp = (when or dt.datetime.now(dt.timezone.utc).astimezone()).isoformat(timespec="seconds")
    line = json.dumps({"ts": stamp, "source": source, "topics": slugs},
                      ensure_ascii=False, separators=(",", ":")) + "\n"
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, line.encode("utf-8"))
        finally:
            os.close(fd)
        os.chmod(path, 0o600)
        return True
    except OSError:
        return False


_STATS_MEM_CACHE: dict[str, dict] = {}
_TAIL_ANCHOR_BYTES = 256


def _parse_lines(lines) -> list[dict]:
    out = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        source = event.get("source")
        topics = event.get("topics")
        stamp = event.get("ts")
        if not isinstance(source, str) or not isinstance(stamp, str) or not isinstance(topics, list):
            continue
        topics = _clean_topics(topics)
        if topics:
            out.append({"ts": stamp, "source": source, "topics": topics})
    return out


def events(path: Path | None = None):
    path = path or log_path()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return _parse_lines(lines)


def _merge_stats_incremental(stats: dict, rows: list[dict], *, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc).astimezone()
    cov = stats.get("coverage") or {}
    first = _parse(cov["first"]) if cov.get("first") else None
    last = _parse(cov["last"]) if cov.get("last") else None
    total_events = int(cov.get("events") or 0)
    sources = {k: {"events": int(v.get("events", 0)), "topics": int(v.get("topics", 0))}
               for k, v in (stats.get("sources") or {}).items()}
    topics = {
        slug: {
            "count": int(item.get("count", 0)),
            "last_recalled": item.get("last_recalled"),
            "sources": dict(item.get("sources") or {}),
        }
        for slug, item in (stats.get("topics") or {}).items()
    }
    last_dt_cache: dict[str, dt.datetime] = {}
    for row in rows:
        stamp = _parse(row["ts"])
        if stamp is None:
            continue
        total_events += 1
        if first is None or stamp < first:
            first = stamp
        if last is None or stamp > last:
            last = stamp
        source = row["source"]
        bucket = sources.setdefault(source, {"events": 0, "topics": 0})
        bucket["events"] += 1
        for slug in row["topics"]:
            item = topics.get(slug)
            if item is None:
                item = {"count": 0, "last_recalled": stamp.isoformat(timespec="seconds"), "sources": {}}
                topics[slug] = item
                last_dt_cache[slug] = stamp
            else:
                prev_dt = last_dt_cache.get(slug)
                if prev_dt is None and item.get("last_recalled"):
                    prev_dt = _parse(item["last_recalled"])
                    if prev_dt is not None:
                        last_dt_cache[slug] = prev_dt
                if prev_dt is None or stamp > prev_dt:
                    last_dt_cache[slug] = stamp
                    item["last_recalled"] = stamp.isoformat(timespec="seconds")
            item["count"] += 1
            if source not in item["sources"]:
                bucket["topics"] += 1
            item["sources"][source] = item["sources"].get(source, 0) + 1
    coverage_days = round((last - first).total_seconds() / 86400, 2) if (first and last) else 0.0
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "coverage": {
            "first": first.isoformat(timespec="seconds") if first else None,
            "last": last.isoformat(timespec="seconds") if last else None,
            "days": coverage_days,
            "events": total_events,
        },
        "sources": dict(sorted(sources.items())),
        "topics": dict(sorted(topics.items())),
    }


def _tail_digest(fh, size: int) -> str:
    start = max(0, size - _TAIL_ANCHOR_BYTES)
    fh.seek(start)
    return hashlib.sha256(fh.read(size - start)).hexdigest()


def load_stats_cached(path: Path | None = None, *, cache_path: Path | None = None,
                      now: dt.datetime | None = None) -> dict:
    """Return recall stats, incrementally parsing only newly appended log bytes when safe.

    Uses a SHA-256 tail anchor over the last 256 bytes before the cached offset so an
    in-place rewrite or truncation on the same inode triggers a clean full rebuild.
    """
    log_file = path or log_path()
    try:
        st = log_file.stat()
    except OSError:
        return build_stats([], now=now)

    key = str(log_file)
    sig = [key, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]

    def _try_entry(entry: dict | None) -> dict | None:
        if not isinstance(entry, dict) or entry.get("v") != 1:
            return None
        if entry.get("sig") == sig and isinstance(entry.get("stats"), dict):
            return entry["stats"]
        if (entry.get("path") == key
                and entry.get("ino") == st.st_ino
                and isinstance(entry.get("size"), int)
                and 0 < entry["size"] <= st.st_size
                and isinstance(entry.get("tail_sha256"), str)
                and isinstance(entry.get("stats"), dict)):
            old_size = entry["size"]
            try:
                with log_file.open("rb") as fh:
                    if _tail_digest(fh, old_size) != entry["tail_sha256"]:
                        return None
                    fh.seek(old_size)
                    tail_bytes = fh.read(st.st_size - old_size)
                    new_digest = _tail_digest(fh, st.st_size)
            except OSError:
                return None
            # Only trust incremental read when appended bytes end on a complete line.
            if tail_bytes and not tail_bytes.endswith(b"\n"):
                return None
            new_rows = _parse_lines(tail_bytes.decode("utf-8", errors="replace").splitlines()) if tail_bytes else []
            merged = _merge_stats_incremental(entry["stats"], new_rows, now=now) if new_rows else entry["stats"]
            updated = {
                "v": 1,
                "path": key,
                "ino": st.st_ino,
                "size": st.st_size,
                "sig": sig,
                "tail_sha256": new_digest,
                "stats": merged,
            }
            _STATS_MEM_CACHE[key] = updated
            if cache_path is not None:
                _save_stats_cache(cache_path, updated)
            return merged
        return None

    def _save_stats_cache(dest: Path, payload: dict) -> None:
        try:
            dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, dest)
        except OSError:
            pass

    mem_hit = _try_entry(_STATS_MEM_CACHE.get(key))
    if mem_hit is not None:
        return mem_hit

    if cache_path is not None:
        try:
            disk_entry = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            disk_entry = None
        disk_hit = _try_entry(disk_entry)
        if disk_hit is not None:
            return disk_hit

    # Full rebuild fallback.
    try:
        with log_file.open("rb") as fh:
            raw_bytes = fh.read()
        actual_size = len(raw_bytes)
        tail_sha = hashlib.sha256(raw_bytes[max(0, actual_size - _TAIL_ANCHOR_BYTES):]).hexdigest()
        stats = build_stats(_parse_lines(raw_bytes.decode("utf-8", errors="replace").splitlines()), now=now)
        # Re-stat in case size changed during read; only cache when size matches.
        st_after = log_file.stat()
        if st_after.st_size == actual_size and st_after.st_ino == st.st_ino:
            entry = {
                "v": 1,
                "path": key,
                "ino": st_after.st_ino,
                "size": actual_size,
                "sig": [key, st_after.st_ino, actual_size, st_after.st_mtime_ns, st_after.st_ctime_ns],
                "tail_sha256": tail_sha,
                "stats": stats,
            }
            _STATS_MEM_CACHE[key] = entry
            if cache_path is not None:
                _save_stats_cache(cache_path, entry)
        return stats
    except OSError:
        return build_stats([], now=now)


def _parse(ts: str) -> dt.datetime | None:
    try:
        parsed = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def build_stats(rows, *, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc).astimezone()
    topics: dict[str, dict] = {}
    last_dt_by_topic: dict[str, dt.datetime] = {}
    sources: dict[str, dict] = {}
    first = last = None
    for row in rows:
        stamp = _parse(row["ts"])
        if stamp is None:
            continue
        if first is None or stamp < first:
            first = stamp
        if last is None or stamp > last:
            last = stamp
        source = row["source"]
        bucket = sources.setdefault(source, {"events": 0, "topics": 0, "_topics": set()})
        bucket["events"] += 1
        for slug in row["topics"]:
            item = topics.get(slug)
            if item is None:
                item = {"count": 0, "last_recalled": None, "sources": {}}
                topics[slug] = item
                last_dt_by_topic[slug] = stamp
            elif stamp > last_dt_by_topic[slug]:
                last_dt_by_topic[slug] = stamp
            item["count"] += 1
            item["sources"][source] = item["sources"].get(source, 0) + 1
            bucket["_topics"].add(slug)
    for slug, stamp in last_dt_by_topic.items():
        topics[slug]["last_recalled"] = stamp.isoformat(timespec="seconds")
    for bucket in sources.values():
        bucket["topics"] = len(bucket.pop("_topics"))
    coverage_days = 0.0
    if first and last:
        coverage_days = round((last - first).total_seconds() / 86400, 2)
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "coverage": {
            "first": first.isoformat(timespec="seconds") if first else None,
            "last": last.isoformat(timespec="seconds") if last else None,
            "days": coverage_days,
            "events": len(rows),
        },
        "sources": dict(sorted(sources.items())),
        "topics": dict(sorted(topics.items())),
    }


def write_stats(path: Path | None = None, *, now: dt.datetime | None = None,
                stats: dict | None = None) -> dict:
    stats = stats or build_stats(events(), now=now)
    path = path or state_dir() / STATS_NAME
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("record", help="append one recall event")
    rec.add_argument("--source", required=True)
    rec.add_argument("topics", nargs="+")
    stats = sub.add_parser("stats", help="print or write the derived per-topic counters")
    stats.add_argument("--write", action="store_true")
    stats.add_argument("--json", action="store_true")
    log = sub.add_parser("log", help="print recent recall events")
    log.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    if args.command == "record":
        return 0 if record(args.source, args.topics) else 1
    if args.command == "log":
        for row in events()[-args.limit:]:
            print(json.dumps(row, ensure_ascii=False))
        return 0
    if args.write:
        stats_data = write_stats()
    else:
        stats_data = build_stats(events())
    if args.json:
        print(json.dumps(stats_data, ensure_ascii=False, indent=2))
    else:
        coverage = stats_data["coverage"]
        print(f"coverage: {coverage['days']} day(s), {coverage['events']} event(s), "
              f"{len(stats_data['topics'])} topic(s)")
        for slug, item in stats_data["topics"].items():
            print(f"{slug}\t{item['count']}\t{item['last_recalled']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
