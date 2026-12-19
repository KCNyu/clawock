"""Publish only approved grid points. The atomic transition log is the live input."""
from datetime import datetime
import hashlib
import json
from pathlib import Path

from clawock import instruments, sessions
from clawock.safe_io import file_lock, safe_write_json
from clawock.strategy_lab import boundaries, ledger
from clawock.strategy_lab.attribution import instant
from clawock.strategy_lab.plugins.row_edits import Promoter
from clawock.strategy_lab.plugins.walkforward import configurations

LOG = Path('memory/strategy-lab/input-releases.json')
CONFIG = Path('config/strategy-plugins.json')


def positive(interval):
    return (isinstance(interval, list) and len(interval) == 2
            and all(type(x) in (int, float) for x in interval)
            and 0 < interval[0] <= interval[1] < float('inf'))


def objections(row, edits, promoter):
    """Recheck today's exact pair even when yesterday earned a row edit."""
    failures = list(row['refused_because'])
    review = row['live_review']
    if (row['status'] != 'candidate' or review['cleared'] is not True
            or review['objections'] or 'net-of-cost' not in review['alternates']
            or not any(a['id'] == 'net-of-cost' and a['would_pass'] is True
                       for a in row['alternate_gates'])):
        failures.append('live_review')
    stats = row['measured']
    if (type(stats['oos_sessions']) is not int or stats['oos_sessions'] < 60
            or type(stats['pbo']) not in (float, int) or not 0 <= stats['pbo'] < .5
            or not all(positive(stats[k]) for k in
                       ('oos_ic_ci95', 'oos_lift_ci95', 'oos_net_excess_ci95'))):
        failures.append('walk_forward')
    selected = row['selected_params']
    narrow = row['coverage_sensitivity'] or {}
    if (narrow.get('verdict_survives') is not True or narrow.get('cleared') is not True
            or narrow.get('selected_params') != selected):
        failures.append('adjusted_only')
    trial = next((t for t in row['prospective'] if t['params'] == selected), None)
    if not trial:
        return failures + ['no_prospective_trial']
    failures.extend(c['check'] for c in promoter.judge(row, trial) if not c['passed'])
    if not any(e['strategy'] == row['strategy'] and e['from_params'] == row['registered_params']
               and e['to_params'] == selected and e['after_session'] == trial['after_session']
               for e in edits):
        failures.append('no_promoter_edit')
    pair = trial.get('paired') or {}
    if pair.get('sessions', 0) < promoter.describe()['min_prospective_sessions']:
        failures.append('paired_sessions')
    failures.extend(k for k in ('ic_ci95', 'lift_ci95', 'net_ci95', 'net_lift_ci95')
                    if not positive(pair.get(k)))
    return failures


def digest(value):
    return hashlib.sha256(json.dumps(value, allow_nan=False, sort_keys=True).encode()).hexdigest()


def policy(root):
    raw = (root / CONFIG).read_bytes()
    document = json.loads(raw)
    approved = document.get('input_release', {})
    if approved.get('schema') != 1:
        return {}, None, None
    plugins = {p['id']: p.get('config', {}) for p in document['plugins']}
    strategies = {s: plugins[s] for s in approved['strategies'] if s in ('factor-news', 'rsi')}
    promoter = Promoter(boundaries.promotion_thresholds(plugins['promoter']))
    return strategies, hashlib.sha256(raw).hexdigest(), promoter


def records(root):
    rows, known, edits = (ledger.load(root / path) for path in
                          (ledger.LEDGER, ledger.REGISTRATIONS, ledger.ROW_EDITS))
    if boundaries.verify(rows, known, edits):
        raise ValueError('ledger_boundary')
    return rows, known, edits


def freshness(row, now):
    stamp = instant(row['recorded_at'])
    if stamp.date() != now.date() or stamp > now:
        return ['lab_freshness']
    bars = row['bars']
    served = bars.get('last_sessions') or {}
    if (not served or len(served) != bars['tickers'] or max(served.values()) != row['last_bar']
            or bars['corporate_actions_adjusted'] is not True or bars['adjustment'] != 'qfq'
            or any(reason != 'retired or not in the settled store'
                   for reason in bars['left_out'].values())):
        return ['bars_coverage']
    for ticker, day in served.items():
        market = instruments.market_for_symbol(ticker)
        if str(sessions.latest_completed_session(market, at=now)) != day:
            return ['stale_bar']
    if row['strategy'] == 'factor-news' and (
            not bars.get('feature_digest') or bars.get('feature_last') != row['last_bar']):
        return ['feature_freshness']
    if row['strategy'] == 'factor-news' and bars['current_features'] < max(6, bars['min_cross_section']):
        return ['feature_coverage']
    # A fresh file does not make an old measurable cross-section current.
    if not row['last_signal'] or not 0 < (datetime.fromisoformat(row['last_bar']) -
            datetime.fromisoformat(row['last_signal'])).days <= 2 * (row['horizon'] + 1) + 4:
        return ['stale_forward_panel']
    return []


def decide(row, config, known, edits, promoter, active, retired):
    """All challengers face the same fixed control. No untested lateral switch."""
    base = config['params']
    if row['registered_params'] != base or row['live_permission'] is not False:
        return 'hold', ['baseline_mismatch']
    params = active['to'] if active else row['selected_params']
    if params not in configurations(config['space']) or params == base:
        return 'hold', ['no_grid_change']
    trial = next((t for t in row['prospective'] if t['params'] == params), None)
    if not trial:
        return 'hold', ['no_forward_trial']
    pair = trial.get('paired', {})
    registration = next((r for r in known if r['strategy'] == row['strategy']
                         and r['params'] == params and r['after_session'] == trial['after_session']), None)
    if (not registration or 'net-of-cost' not in registration['cleared_by']['live_alternates']
            or pair.get('last') != row['last_signal']
            or pair.get('after', '') < max(trial['after_session'],
                                           str(instant(registration['registered_at']).date()))):
        return 'hold', ['unbound_forward_trial']
    if active:
        # Only a complete, strictly post-adoption loss window can revoke.
        interval = pair.get('recent_net_lift_ci95')
        first = pair.get('recent_first')
        if (pair.get('sessions', 0) >= 20 and first and first > str(instant(active['at']).date()) and interval
                and positive([-v for v in reversed(interval)])):
            return 'rollback', ['post_adoption_net_loss']
        return 'hold', ['monitoring']
    failed = objections(row, edits, promoter)
    if params in retired:
        failed.append('retired_under_this_policy')
    if params.get('news_weight'):
        if pair.get('news_events', 0) < 20:
            failed.append('insufficient_forward_news')
        if not positive(pair.get('news_net_lift_ci95')):
            failed.append('no_incremental_news_lift')
    return ('hold', failed) if failed else ('adopt', [])


def state(root, rules, config_hash, promoter, history, now):
    """Reconstruct from transitions and independently verify their evidence."""
    path = root / LOG
    events = json.loads(path.read_text()) if path.exists() else []
    rows, known, edits = history
    indexed = {digest(row): row for row in rows}
    active, retired = {}, {name: [] for name in rules}
    previous = None
    for event in events:
        if (event['previous'] != previous or event['live_permission'] is not False
                or instant(event['at']) > now):
            raise ValueError('invalid release chain')
        previous = digest(event)
        if event['config'] != config_hash:
            continue
        name = event['strategy']
        config = rules[name]
        row = indexed[event['evidence']]
        if (row['strategy'] != name or row['config_digest'] != config_hash
                or freshness(row, instant(event['at'])) or event['input_failures']):
            raise ValueError('invalid release evidence')
        current = active.get(name)
        action, reasons = decide(row, config, known, edits, promoter, current, retired[name])
        before = current['to'] if current else config['params']
        after = row['selected_params'] if action == 'adopt' else config['params']
        if (action == 'hold' or action != event['action'] or reasons != event['reasons']
                or event['from'] != before or event['to'] != after):
            raise ValueError('release does not reproduce')
        if action == 'adopt':
            active[name] = event
        else:
            retired[name].append(active.pop(name)['to'])
    return events, active, retired


def publish(root, now, receipt):
    rules, config_hash, promoter = policy(root)
    if not rules:
        return
    path = root / LOG
    with file_lock(str(path)):
        history = records(root)
        rows, known, edits = history
        events, active, retired = state(root, rules, config_hash, promoter, history, now)
        count = len(events)
        decisions = {}
        for name, config in rules.items():
            row = next((r for r in reversed(rows) if r['strategy'] == name), None)
            failures = list(receipt['input_failures'])
            if not row or row.get('config_digest') != config_hash:
                failures.append('no_matching_record')
            else:
                failures.extend(freshness(row, now))
            current = active.get(name)
            action, reasons = ('hold', failures) if failures else decide(
                row, config, known, edits, promoter, current, retired[name])
            before = current['to'] if current else config['params']
            after = (row['selected_params'] if action == 'adopt' else
                     config['params'] if action == 'rollback' else before)
            decision = dict(strategy=name, action=action, reasons=reasons, to=after,
                            evidence=digest(row) if row else None, live_permission=False,
                            at=now.isoformat(), config=config_hash, input_failures=failures)
            decision['from'] = before
            decisions[name] = decision
            if action != 'hold':
                decision['previous'] = digest(events[-1]) if events else None
                events.append(decision)
        if len(events) > count and hashlib.sha256((root / CONFIG).read_bytes()).hexdigest() != config_hash:
            raise ValueError('configuration changed during publication')
        if len(events) > count:
            safe_write_json(str(path), events, strict=True)
        receipt['releases'] = decisions


def effective(root, at=None):
    if not (root / LOG).exists():
        return {}
    rules, config_hash, promoter = policy(root)
    now = at or datetime.now(sessions.HKT)
    _, active, _ = state(root, rules, config_hash, promoter, records(root), now)
    return {name: event['to'] for name, event in active.items()}
