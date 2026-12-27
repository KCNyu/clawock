"""Point-in-time sector ranks plus signed, deduplicated information."""
from collections import defaultdict
from datetime import date, datetime, time
import math

from clawock import history_store, instruments, sessions
from clawock.paths import sidecar_dir
from clawock.strategies.registry import StrategySpec

name = 'factor-news'
inject = ('strategies',)
SIGNAL_SOURCE = {
    'id': name, 'family': 'strategy',
    'summary': 'Weighted sector ranks with a reliability-filtered signed news contribution.',
    'inputs': [
        {'name': 'ranks', 'what': 'prior session original low volatility and residual momentum ranks',
         'source': 'cross_sectional_factor_history.jsonl'},
        {'name': 'news', 'what': 'signed events observed before the session open',
         'source': 'news_evidence_history.jsonl'},
    ],
    'outputs': [{'field': 'score', 'unit': 'weighted rank and signed score, higher is bullish',
                 'window': 'prior session ranks and same morning news',
                 'missing': 'null without both feeds'}],
    'missing': {'policy': 'null', 'detail': 'No substitution of later or backfilled ranks.',
                'serves_stale': False},
}


def _stamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError('news timestamp needs a timezone')
    return stamp.astimezone(sessions.HKT)


def features(root):
    """Index by signal session. A session with no news file is unmeasurable."""
    data = sidecar_dir(root)
    ranks, result, seen = {}, {}, set()
    for snapshot in history_store.load_series(data / 'cross_sectional_factor_history.jsonl'):
        day = snapshot['as_of']
        for ticker, row in snapshot['rows'].items():
            if (row.get('ranks_provenance') != 'recorded_at_snapshot'
                    or row.get('feature_as_of') != day or row.get('sector_universe_size', 0) < 2):
                continue
            fields = row['sector_neutral_ranks']
            pair = fields.get('low_volatility'), fields.get('residual_mom_1m')
            if all(type(v) in (float, int) and math.isfinite(v) for v in pair):
                ranks.setdefault(day, {})[ticker] = pair
    for snapshot in history_store.load_series(data / 'news_evidence_history.jsonl'):
        if not snapshot.get('observed_at') or not snapshot.get('events'):
            continue
        observed = _stamp(snapshot['observed_at'])
        day = date.fromisoformat(snapshot['as_of'])
        if observed.date() != day or observed.time() >= time(9, 30):
            continue
        events = defaultdict(list)
        for event in snapshot['events']:
            key = event['ticker'], event.get('novelty_cluster') or event.get('event_id')
            score, trust = event.get('information_signed_score'), event.get('source_reliability')
            if (not key[1] or key in seen or not event.get('published_at')
                    or _stamp(event['published_at']) > observed
                    or type(score) not in (float, int) or not math.isfinite(score)
                    or type(trust) not in (float, int) or not 0 <= trust <= 1):
                continue
            seen.add(key)
            events[key[0]].append((trust, score))
        for market in ('hk', 'us'):
            if not sessions.is_trading_day(market, day):
                continue
            previous = str(sessions.previous_trading_day(market, day))
            for ticker, pair in ranks.get(previous, {}).items():
                if instruments.market_for_symbol(ticker) == market:
                    result.setdefault(ticker, {}).setdefault(str(day), (*pair, events[ticker]))
    return result


def score(bars, params):
    inputs = bars[-1].get('features')
    if inputs is None:
        return None
    return _weighted(inputs, params, _signed(inputs[2], params['min_reliability']))


def _signed(events, threshold):
    signed = sum(value for trust, value in events if trust >= threshold)
    return max(-1, min(1, signed))


def _weighted(inputs, params, signed):
    weight = params['low_vol_weight']
    return weight * inputs[0] + (1 - weight) * inputs[1] + params['news_weight'] * signed


def grid_step(configs):
    """The scalar score uses only today's features, shared across the grid."""
    thresholds = tuple(dict.fromkeys(p['min_reliability'] for p in configs))

    def step(bar):
        inputs = bar.get('features')
        if inputs is None:
            return [None] * len(configs)
        signed = {key: _signed(inputs[2], key) for key in thresholds}
        return [_weighted(inputs, p, signed[p['min_reliability']]) for p in configs]

    return step


def apply(ctx, config):
    params, space = config['params'], config['space']
    keys = {'low_vol_weight', 'min_reliability', 'news_weight'}
    if (set(params) != keys or set(space) != keys
            or any(params[k] not in space[k] or any(type(v) not in (float, int) or not 0 <= v <= 1
                                                    for v in space[k]) for k in keys)):
        raise ValueError('factor-news requires a bounded registered grid')
    spec = StrategySpec(name=name, params=params, space=space, score=score,
                        features=features, grid_step=grid_step)
    ctx.effect(lambda: ctx.get('strategies').register(spec), 'strategy(factor-news)')
