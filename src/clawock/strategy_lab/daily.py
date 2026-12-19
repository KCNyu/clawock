"""Postflight research receipt and expiring comparison input for the next brief."""
from datetime import datetime, timedelta
import json
from pathlib import Path

from clawock import history_store, instruments, sessions
from clawock.paths import sidecar_dir
from clawock.safe_io import safe_write_json
from clawock.strategy_lab import boundaries, ledger
from clawock.strategy_lab.attribution import HK, instant, replay
from clawock.strategy_lab.plugins.row_edits import Promoter

DIRECTORY = Path('memory/strategy-lab/daily')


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
    if (stats['oos_sessions'] < 60 or stats['pbo'] is None or not 0 <= stats['pbo'] < .5
            or not all(positive(stats[k]) for k in
                       ('oos_ic_ci95', 'oos_lift_ci95', 'oos_net_excess_ci95'))):
        failures.append('walk_forward')
    selected = row['selected_params']
    narrow = row['coverage_sensitivity'] or {}
    if (not narrow.get('verdict_survives') or narrow.get('cleared') is not True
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


def evidence(root):
    rows, known, edits = (ledger.load(root / path) for path in
                          (ledger.LEDGER, ledger.REGISTRATIONS, ledger.ROW_EDITS))
    if boundaries.verify(rows, known, edits):
        raise ValueError('ledger_boundary')
    row = [r for r in rows if r['strategy'] == 'rsi'][-1]
    plugins = json.loads((root / 'config/strategy-plugins.json').read_text())['plugins']
    config = next(p['config'] for p in plugins if p['id'] == 'promoter')
    return row, objections(row, edits, Promoter(boundaries.promotion_thresholds(config)))


def collect(root, now, receipt):
    day = now.date()
    data = sidecar_dir(root)
    failures = receipt['failures']
    def check(ok, name):
        if not ok:
            failures.append(name)

    def read(name):
        return json.loads((data / (name + '.json')).read_text())

    def history(name):
        path = data / (name + '_history.jsonl')
        # The shared reader tolerates torn lines. Reject those for promotion.
        for part in (history_store.archive_path(path), path):
            if part.exists():
                ledger.load(part)
        return history_store.load_series(path)

    quant, cross, news = map(history, ('quant_signals', 'cross_sectional_factor', 'news_evidence'))
    expected = max(str(sessions.latest_completed_session(m, at=now)) for m in ('hk', 'us'))
    check(quant[-1]['as_of'] == str(day) and any(
        r.get('row_as_of') == expected for r in quant[-1]['rows'].values()), 'quant_freshness')
    check(cross[-1]['as_of'] == expected and cross[-1]['rows'], 'cross_freshness')
    check(news[-1]['as_of'] == str(day) and news[-1]['events']
          and instant(news[-1]['observed_at']) <= now, 'news_freshness')
    sentiment = read('sentiment')
    stamp = instant(sentiment['generated_at'])
    mentions = {r['ticker']: r['reddit_mentions_7d'] for r in sentiment['tickers']
                if r.get('reddit_status') == 'ok' and not r.get('reddit_mentions_capped')
                and type(r.get('reddit_mentions_7d')) is int and r['reddit_mentions_7d'] >= 0}
    receipt['attention_excluded'] = len(sentiment['tickers']) - len(mentions)
    check(mentions, 'no_uncapped_attention')
    check(mentions and timedelta(0) <= now - stamp <= timedelta(hours=36), 'attention_freshness')
    if 'attention_freshness' not in failures:
        receipt['attention'] = mentions
        receipt['attention_generated_at'] = stamp.isoformat()
    attention, trials = {}, {}
    for path in sorted((root / DIRECTORY).glob('*.json'))[-90:]:
        if str(day - timedelta(days=90)) <= path.stem < str(day):
            prior = json.loads(path.read_text())
            attention[path.stem] = prior.get('attention', {})
            for idea in prior.get('hypotheses', []):
                trials.setdefault(idea['signal'], path.stem)
    groups = replay(quant, cross, news, attention, now, trials=trials)
    receipt['associations'] = groups
    for family in ('quant.', 'factor.', 'news.'):
        check(sum(g['recent']['n'] for k, g in groups.items() if k.startswith(family)) >= 20,
              family + 'sample')
    receipt['hypotheses'] = [
        {'signal': name, 'test': 'exclude vs unchanged in a future held-out window',
         'reason': 'lower descriptive hit rate', 'live_permission': False,
         'blocked_by': ['unregistered_strategy', 'no_cost_or_selection_gate']}
        for name, group in groups.items() if group['change'] == 'declining'
        and name not in trials and not any(
            f in failures for f in ('quant_freshness', 'cross_freshness', 'news_freshness'))]
    review = read('quant_signal_review')
    check(review['as_of'] == str(day) and review['factors'], 'review_freshness')
    if 'review_freshness' not in failures:
        receipt['quant_review'] = review['factors']
    metrics = read('dashboard')['decision_metrics']
    generated = instant(metrics['provenance']['generated_at'])
    check(generated.date() == day and generated <= now and metrics['by_driver']
          and metrics['calibration'], 'calibration_freshness')
    if 'calibration_freshness' not in failures:
        receipt['calibration'] = metrics['calibration']
        receipt['drivers'] = metrics['by_driver']
    row, reasons = evidence(root)
    stamp = instant(row['recorded_at'])
    check(stamp.date() == day and stamp <= now and row.get('last_bar') == expected, 'lab_freshness')
    served = row['bars'].get('last_sessions')
    check(served and all(last == str(sessions.latest_completed_session(
        instruments.market_for_symbol(ticker), at=now)) for ticker, last in served.items())
        and all(reason == 'retired or not in the settled store'
                for reason in row['bars']['left_out'].values()), 'bars_coverage')
    if 'lab_freshness' not in failures:
        receipt['proposal'] = row
        failures.extend(reasons)


def write(root, now, recorded):
    now = now.astimezone(HK)
    directory = root / DIRECTORY
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f'{now.date()}.json'
    receipt = {'as_of': now.isoformat(), 'live_permission': False, 'action': 'hold',
               'failures': [] if recorded else ['record_failed']}
    try:
        previous = max(directory.glob('*.json'), default=None)
        if previous and previous <= path and json.loads(previous.read_text())['action'] == 'compare':
            receipt['action'] = 'withdraw'
        collect(root, now, receipt)
        if not receipt['failures']:
            receipt['action'] = 'compare'
    except Exception as exc:
        receipt['failures'].append(type(exc).__name__ + ': ' + str(exc)[:160])
    safe_write_json(str(path), receipt, strict=True)
    return receipt


def comparison(root, at, baseline):
    """Only a current, independently rechecked proposal can add a parallel reading."""
    try:
        path = max((root / DIRECTORY).glob('*.json'), default=None)
        if not path:
            return None
        receipt = json.loads(path.read_text())
        now = at or datetime.now(HK)
        if (receipt['action'] != 'compare' or receipt['live_permission'] is not False
                or receipt['failures'] or not timedelta(0) <= now - instant(receipt['as_of'])
                <= timedelta(hours=36)):
            return None
        row, failures = evidence(root)
        if (not failures and row == receipt['proposal'] and row['registered_params'] == baseline
                and timedelta(0) <= now - instant(row['recorded_at']) <= timedelta(hours=36)):
            return row['selected_params']
    except (OSError, ValueError, IndexError, KeyError, TypeError, StopIteration, AttributeError):
        return None
    return None
