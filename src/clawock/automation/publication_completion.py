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


def include_completion(files, event, *, now=None):
    event = without_host_paths_in_json(deepcopy(event))
    if (not isinstance(event, dict) or event.get('state') != 'completed'
            or event.get('data_plane_status') != 'published'
            or event.get('dashboard_published') is not True
            or event.get('postflight_status') not in {'pass', 'warn', 'fail'}
            or event.get('market') not in {'hk', 'us'}):
        raise ValueError('invalid completion')
    stamp = (now or datetime.now(timezone.utc)).isoformat()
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
    outcomes['updated_at'] = stamp
    heartbeats['updated_at'] = stamp
    result = dict(files)
    documents = {HEARTBEATS: heartbeats, OUTCOMES: outcomes}
    from clawock.publish.dashboard import compute_workflow_outcomes, _cron_timetable
    from clawock.workspace import workspace_root
    summary = compute_workflow_outcomes(payload=outcomes)
    schedule = _cron_timetable(workspace_root(), now=now, payload=outcomes)
    for path in ('assets/data/dashboard.json', 'assets/data/overview.json'):
        doc = json.loads(files[path])
        doc['workflow_outcomes'] = summary
        doc['cron_schedule'] = schedule
        documents[path] = doc
    for path, doc in documents.items():
        result[path] = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    return result
