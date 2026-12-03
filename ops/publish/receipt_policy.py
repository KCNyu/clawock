"""Batch successful receipt detail without delaying health or delivery evidence.

This is a publication decision, not semantic equality. The complete captured
write set is sent on the next meaningful transition, or after two hours.
Local ledgers and per-run logs remain authoritative for individual timings.
"""
from datetime import datetime, timezone
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

_CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_CHECKOUT))
sys.path.insert(0, str(_CHECKOUT / "src"))

HEARTBEATS = 'assets/data/cron-heartbeats.json'
OUTCOMES = 'assets/data/workflow-outcomes.json'
BUILD = 'logs/dashboard_build_status.json'
MAX_DETAIL_DELAY_SECONDS = 2 * 60 * 60


def _signal(row):
    # Run traces are not publication events. Keep every other field, including
    # unrecognised diagnostics, rather than selecting a fixed status schema.
    return {key: value for key, value in row.items()
            if key not in {'at', 'updated_at', 'timings_seconds'}
            and not (key == 'watchdog_state' and value == 'ok')}


def _rows(doc, key):
    rows = doc[key]
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('invalid receipt rows')
    return rows


def receipt_signals(heartbeats, outcomes, build):
    if heartbeats['schema_version'] != 1 or outcomes['schema_version'] != 1:
        raise ValueError('unsupported receipt schema')
    events = []
    for row in _rows(heartbeats, 'events'):
        events.append(_signal(row))
    records = []
    for row in _rows(outcomes, 'records'):
        raw = row.get('raw_execution', {})
        projected = _signal(row)
        projected['stages'] = {name: _signal(stage) for name, stage in row['stages'].items()}
        if raw.get('status') in {'unknown', 'ok'} and not raw.get('error_present'):
            projected.pop('raw_execution', None)
        records.append(projected)
    # A failed build retains its tail and durations; successful build traces
    # remain local and piggyback on the next publication.
    clean_build = (build.get('ok') is True and not build.get('warn_count')
                   and not build.get('repair_count')
                   and not re.search(r'error|failed|exception|traceback|✗',
                                     str(build.get('tail', '')), re.I))
    build_signal = (build if not clean_build else {
        key: build.get(key) for key in
        ('ok', 'build_ok', 'publish_ok', 'lock_busy', 'warn_count', 'repair_count')})
    return {
        'epochs': [heartbeats['monitoring_started_at'], outcomes['monitoring_started_at']],
        'events': events, 'records': records,
        'degradations': outcomes['degradations'], 'build': build_signal,
    }


def defer_receipt_details(store, previous, files, *, content_changed, now=None):
    """Only defer a complete, status-only generation with unchanged evidence.

    Called with the store's fetched parent on EVERY push attempt. Read failures,
    malformed receipts and clock anomalies publish normally. No local pending
    flag can mask a remote reset or another writer's generation.
    """
    if previous is None or content_changed():
        return False
    now = now or datetime.now(timezone.utc)
    try:
        names = (HEARTBEATS, OUTCOMES, BUILD)
        old = {path: json.loads(store.read(previous, path)) for path in names}
        new = {path: json.loads(files[path]) for path in names}
        stamp = datetime.fromisoformat(old[OUTCOMES]['updated_at'].replace('Z', '+00:00'))
        age = (now - stamp).total_seconds()
        if not 0 <= age < MAX_DETAIL_DELAY_SECONDS:
            return False
        # Reuse the existing clock projection for incidents, NOT a new
        # comparator exception: diagnostics/counts/delivery still survive.
        from publish_data_branch import DASHBOARD_INPUTS, publication_value
        if any(store.read(previous, path) != files.get(path) for path in DASHBOARD_INPUTS):
            return False
        for docs in (old, new):
            for path in names:
                docs[path] = publication_value(path, docs[path], {"outputs": {}})
        return receipt_signals(*(old[p] for p in names)) == receipt_signals(*(new[p] for p in names))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def archive_receipt_details(root, files):
    """Keep a content-addressed, complete receipt snapshot before deferring it.

    No retention deletion here: an operator can archive these small compressed
    public receipts separately. Disk failures fall back to publishing the data.
    """
    from clawock.safe_io import safe_write_bytes
    try:
        payload = json.dumps({path: files[path] for path in (HEARTBEATS, OUTCOMES, BUILD)},
                             sort_keys=True, ensure_ascii=False).encode('utf-8')
        key = hashlib.sha256(payload).hexdigest()
        target = root / 'logs' / 'data-plane-receipts' / (key + '.json.gz')
        if not target.is_file():
            safe_write_bytes(target, gzip.compress(payload, mtime=0))
        return True
    except (OSError, KeyError, TypeError, ValueError):
        return False
