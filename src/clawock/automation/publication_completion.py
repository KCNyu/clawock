"""Attach a postflight verdict to the very generation whose push proves it.

Only the outgoing strings change. Neither local ledgers nor files claim a push
succeeded before it did; a rejected push exposes no completion to readers.
"""
from copy import deepcopy
from datetime import datetime, timezone
import json

from clawock.automation.workflow_outcomes import (
    TERMINAL_STAGE_STATUSES, _derive_final, record_from_heartbeat,
)
from clawock.workspace import without_host_paths_in_json

HEARTBEATS = 'assets/data/cron-heartbeats.json'
OUTCOMES = 'assets/data/workflow-outcomes.json'


def include_completion(files, event, *, now=None, completed_at=None):
    event = without_host_paths_in_json(deepcopy(event))
    if (not isinstance(event, dict) or event.get('state') != 'completed'
            or event.get('data_plane_status') != 'published'
            or event.get('dashboard_published') is not True
            or event.get('postflight_status') not in {'pass', 'warn', 'fail'}
            or event.get('market') not in {'hk', 'us'}):
        raise ValueError('invalid completion')
    at = now or datetime.now(timezone.utc)
    stamp = (completed_at or at).isoformat()
    event = {k: v for k, v in event.items() if v is not None}
    event['updated_at'] = stamp
    heartbeats, outcomes = (json.loads(files[p]) for p in (HEARTBEATS, OUTCOMES))
    if heartbeats['schema_version'] != 1 or outcomes['schema_version'] != 1:
        raise ValueError('invalid receipt schema')
    key = (event['job'], event['slot'])
    matches = [row for row in outcomes['records'] if (row['job'], row['slot']) == key]
    if len(matches) != 1:
        raise ValueError('completion needs one existing preflight slot')
    record = matches[0]
    # Heartbeat completion cannot replace an upgraded report. Its pending
    # postflight can only be finished by the matching report context.
    stages = record['stages']
    if (stages['primary_delivery'].get('report_upgraded')
            or stages['postflight']['status'] not in {'unknown', 'pending'}):
        return files

    def capture(job, stage, status, *, slot, **details):
        if (job, slot) != key:
            raise ValueError('completion slot changed')
        previous = record['stages'][stage]
        # Match the ledger's protection of already delivered stage evidence.
        if (stage in {'llm', 'postflight'}
                and previous.get('status') in TERMINAL_STAGE_STATUSES
                and any(record['stages'].get(name, {}).get('wechat_ok') is True
                        for name in ('primary_delivery', 'watchdog_delivery'))):
            return
        at = stamp
        if (stage == 'primary_delivery' and previous.get('at')
                and previous.get('status') == status
                and all(previous.get(key) == details.get(key)
                        for key in ('wechat_ok', 'telegram_ok'))):
            at = previous['at']
        record['stages'][stage] = {'status': status, 'at': at, **details}

    existing = [row for row in heartbeats['events'] if (row['job'], row['slot']) == key]
    if len(existing) != 1:
        raise ValueError('completion needs one existing heartbeat slot')
    existing[0].update(event)
    event = existing[0]
    record_from_heartbeat(event, recorder=capture)
    record['updated_at'] = stamp
    record['final_product'] = _derive_final(record)
    for document in (heartbeats, outcomes):
        previous_at = document.get('updated_at')
        if not previous_at or _utc(previous_at) < _utc(stamp):
            document['updated_at'] = stamp
    result = dict(files)
    for path, doc in ((HEARTBEATS, heartbeats), (OUTCOMES, outcomes)):
        result[path] = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    from clawock.publish.artifacts import DASHBOARD_MAX_BYTES, OVERVIEW_MAX_BYTES
    from clawock.publish.dashboard import (
        _cron_timetable, compute_workflow_outcomes, serialize_dashboard_payload,
    )
    from clawock.workspace import workspace_root
    summary = compute_workflow_outcomes(payload=outcomes)
    schedule = _cron_timetable(workspace_root(), now=at, payload=outcomes)
    for path, limit in (('assets/data/dashboard.json', DASHBOARD_MAX_BYTES),
                        ('assets/data/overview.json', OVERVIEW_MAX_BYTES)):
        doc = json.loads(files[path])
        doc['workflow_outcomes'] = summary
        doc['cron_schedule'] = schedule
        # The candidate is already in its wire shape (including packed
        # snapshots). Use the browser encoder without unpacking or reindenting it.
        payload = serialize_dashboard_payload(doc)
        if len(payload.encode('utf-8')) >= limit:
            raise ValueError(f'{path} exceeds the {limit:,}-byte cap after completion')
        result[path] = payload
    return result



def _utc(stamp):
    return datetime.fromisoformat(stamp).astimezone(timezone.utc)


def carry_published_completion(files, read_previous_heartbeats):
    """Keep confirmed completion when a concurrent publisher captured an older slot.

    The caller supplies the exact parent for this push attempt. The comparison
    is limited to unfinished heartbeats in the same monitoring epoch. Explicit
    new failures, newer attempts and previously pruned slots stay as authored.
    """
    try:
        candidate = json.loads(files[HEARTBEATS])
    except ValueError:
        return files
    if (not isinstance(candidate, dict) or candidate.get('schema_version') != 1
            or not isinstance(candidate.get('events'), list)):
        return files
    pending = {(row['job'], row['slot']): row for row in candidate['events']
               if isinstance(row, dict) and row.get('state') in {'started', 'preflight_ok'}
               and 'job' in row and 'slot' in row}
    if not pending:
        return files
    raw = read_previous_heartbeats()
    if raw is None:
        return files
    try:
        parent = json.loads(raw)
    except ValueError:
        return files
    if (not isinstance(parent, dict) or parent.get('schema_version') != 1
            or parent.get('monitoring_started_at') != candidate.get('monitoring_started_at')
            or not isinstance(parent.get('events'), list)):
        return files

    result = files
    for event in parent['events']:
        if (not isinstance(event, dict) or event.get('state') != 'completed'
                or event.get('dashboard_published') is not True
                or event.get('data_plane_status') != 'published'
                or event.get('postflight_status') not in {'pass', 'warn', 'fail'}
                or event.get('market') not in {'hk', 'us'}):
            continue
        old = pending.get((event.get('job'), event.get('slot')))
        if old is None or old.get('market') != event.get('market'):
            continue
        try:
            completed_at = _utc(event['updated_at'])
            old_at = _utc(old['updated_at'])
        except (KeyError, TypeError, ValueError):
            continue
        if completed_at > old_at:
            result = include_completion(result, event, completed_at=completed_at)
    return result
