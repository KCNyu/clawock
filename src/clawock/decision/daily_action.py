"""A projection of the decision ledger. Never books an execution or changes history."""
from collections import defaultdict
import hashlib
import json

from clawock.decision.actions import ACTIVE_ACTIONS, PASSIVE_ACTIONS, positive_whole_shares
from clawock.safe_io import to_strict_finite_number


DIRECTIONS = {
    'watch': 'cash', 'hold_and_watch': 'hold', 'trim_on_rebound': 'reduce',
    'cut': 'exit', 'add_on_breakout': 'add', 'add_only_on_trigger': 'add', 't_only': 't0',
}


def key(row):
    return tuple(str(row.get(k) or '').strip().upper() for k in ('leg', 'ticker'))


def duplicates(rows):
    seen = set()
    for row in rows:
        subject = key(row)
        if subject in seen:
            yield f'duplicate daily action {subject[0]} {subject[1]}: reconcile before publication'
        seen.add(subject)


def valid(row):
    action = row.get('action')
    shares = (row.get('size') or {}).get('shares')
    condition = row.get('condition') or {}
    if not all(key(row)) or not row.get('decision_id') or not row.get('plan_date'):
        return False
    if condition.get('type') in ('price_above', 'price_below'):
        if type(condition.get('price')) not in (float, int) or (to_strict_finite_number(condition.get('price')) or 0) <= 0:
            return False
    if action in PASSIVE_ACTIONS:
        return not row.get('schema_version') or shares is None or type(shares) in (float, int) and shares == 0
    return (action in ACTIVE_ACTIONS and type(shares) in (int, float)
            and bool(positive_whole_shares(shares)) and bool(condition.get('type')))


def resolve_structured(rows, today, is_open):
    """Resolve before truncation, returning `(winners, notices, ruling_entries)`.

    Terminal newer rows also supersede stale orders. `ruling_entries` carries
    structured metadata (`kind`, `ticker`, `detail`, `group_key`, `line`) so
    card renderers group conflict notices without parsing Chinese text.
    """
    groups = defaultdict(list)
    for row in rows:
        if row.get('schema_version') != 0 and str(row.get('plan_date') or '') <= today:
            groups[key(row)].append(row)
    winners, notices, ruling_entries = [], [], []
    for (_, ticker), history in groups.items():
        pending = [r for r in history if is_open(r)]
        if not pending:
            continue
        latest = max(str(r.get('plan_date') or '') for r in history)
        current = [r for r in history if r.get('plan_date') == latest]
        if len(current) != 1 or not valid(current[0]):
            detail = '同日冲突或字段无效，暂停并复核'
            msg = f'{ticker} {detail}'
            notices.append(msg)
            ruling_entries.append({
                'kind': 'invalid', 'ticker': ticker, 'detail': detail,
                'group_key': None, 'line': msg,
            })
            continue
        row = current[0]
        if not is_open(row):
            detail = '较新决定已结，旧单不再提示'
            msg = f'{ticker} {detail}'
            notices.append(msg)
            ruling_entries.append({
                'kind': 'superseded', 'ticker': ticker, 'detail': detail,
                'group_key': None, 'line': msg,
            })
            continue
        same = [r for r in pending if all(r.get(k) == row.get(k)
                                         for k in ('action', 'condition', 'size'))]
        if len(pending) > len(same):
            detail = f'新旧计划不同，按 {latest} 决定'
            msg = f'{ticker} {detail}'
            notices.append(msg)
            ruling_entries.append({
                'kind': 'conflict', 'ticker': ticker, 'plan_date': latest,
                'detail': detail, 'group_key': detail, 'line': msg,
            })
        winners.append({**row,
                        'open_since': min(r['plan_date'] for r in same),
                        'restated_count': len(same)})
    return winners, notices, ruling_entries


def resolve(rows, today, is_open):
    """Resolve before truncation. Terminal newer rows also supersede stale orders."""
    winners, notices, _ = resolve_structured(rows, today, is_open)
    return winners, notices


def lineage(row):
    return {
        'generation': row.get('context_generation_id') or row.get('decision_id'),
        'evidence_ids': (row.get('debate') or {}).get('evidence_ids') or [],
        'evidence_event_id': row.get('evidence_event_id'),
        'invalidation_price': row.get('invalidation_price'),
        'thesis_invalidation': row.get('thesis_invalidation'),
        'review_after_sessions': row.get('horizon_sessions'),
        'open_since': row.get('open_since', row.get('plan_date')),
        'restated_count': row.get('restated_count', 1),
    }


def generation(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True, allow_nan=False).encode()).hexdigest()
