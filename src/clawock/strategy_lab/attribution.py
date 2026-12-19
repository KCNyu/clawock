"""Descriptive cohorts. No inference of cause or permission to trade."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from math import isfinite
from statistics import fmean

from clawock import instruments, sessions
from clawock.decision.signal_review import FACTOR_TESTS, MIN_N, frozen_ticker_days
from clawock.strategy_lab.plugins.signal_panel import factor_signals

HK = sessions.HKT


def instant(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError('missing timezone')
    return stamp.astimezone(HK)


def summarize(points, today):
    """Disjoint windows by settlement. Hit rates are descriptive even above MIN_N."""
    windows = {}
    for key, offset in [('recent', 0), ('previous', 30)]:
        end = today - timedelta(days=offset)
        start = end - timedelta(days=29)
        rows = [(ticker, day, value) for (ticker, day), value in points.items()
                if start <= day <= end]
        windows[key] = dict(start=str(start), end=str(end), n=len(rows),
                            dates=len({r[1] for r in rows}), tickers=len({r[0] for r in rows}),
                            hit_rate=round(fmean(r[2] > 0 for r in rows), 4) if rows else None,
                            signed_return=round(fmean(r[2] for r in rows), 6) if rows else None)
    a, b = windows.values()
    windows['change'] = 'insufficient'
    if all(w['n'] >= MIN_N and w['dates'] >= 5 and w['tickers'] >= 2 for w in (a, b)):
        delta = a['hit_rate'] - b['hit_rate']
        windows['change'] = 'flat' if not delta else 'declining' if delta < 0 else 'rising'
    return windows


def replay(quant, cross, news, attention, now, *, trials=None):
    today = now.astimezone(HK).date()
    marks = defaultdict(dict)
    signals = []
    for snapshot in quant:
        observed = date.fromisoformat(snapshot['as_of'])
        if observed > today:
            continue
        for ticker, row in snapshot['rows'].items():
            key = row.get('session_date') or row.get('row_as_of')
            if not key:
                continue
            session = date.fromisoformat(key)
            market = instruments.market_for_symbol(ticker)
            price = row.get('close')
            if (session >= observed or not sessions.is_trading_day(market, session)
                    or not price or not isfinite(price) or price <= 0):
                continue
            marks[ticker].setdefault(session, price)
            if session != sessions.previous_trading_day(market, observed):
                continue
            for name, (test, direction, _) in FACTOR_TESTS.items():
                if test(row):
                    signals.append((observed, ticker, 'quant.' + name, direction))
    for snapshot in cross:
        day = date.fromisoformat(snapshot['as_of'])
        if day >= today:
            continue
        for ticker, name, value in factor_signals(snapshot):
            row = snapshot['rows'][ticker]
            if (row.get('ranks_provenance') != 'recorded_at_snapshot'
                    or row.get('feature_as_of') != str(day) or name.endswith('percentile')):
                continue
            # Session labels alone cannot establish intraday availability.
            if value:
                signals.append((day + timedelta(days=1), ticker, name, 1 if value > 0 else -1))
    seen = set()
    for snapshot in sorted(news, key=lambda s: s.get('observed_at') or ''):
        if not snapshot.get('observed_at'):
            continue
        stamp = instant(snapshot['observed_at'])
        if stamp > now or str(stamp.date()) != snapshot['as_of']:
            continue
        for event in snapshot['events']:
            score = event.get('information_signed_score')
            key = (event['ticker'], event.get('novelty_cluster') or event.get('event_id'))
            if not score or not isfinite(score) or not key[1] or key in seen:
                continue
            if not event.get('published_at') or instant(event['published_at']) > stamp:
                continue
            seen.add(key)
            name = f"news.{event['source_type']}.{event['event_type']}."
            signals.append((stamp.date(), key[0], name + ('positive' if score > 0 else 'negative'),
                            1 if score > 0 else -1))
    for day, values in attention.items():
        for ticker, mentions in values.items():
            if mentions > 0:
                signals.append((date.fromisoformat(day), ticker, 'attention.mentions', 1))
    frozen = frozen_ticker_days([
        {'as_of': str(day), 'rows': {ticker: {'close': price}}}
        for ticker, rows in marks.items() for day, price in sorted(rows.items())])
    # First session strictly after the observation date, then exactly one
    # trading session. A missing mark never extends the horizon.
    pairs = {}
    for ticker, rows in marks.items():
        market = instruments.market_for_symbol(ticker)
        for end, close in rows.items():
            entry = sessions.previous_trading_day(market, end)
            if entry not in rows or any((ticker, str(d)) in frozen for d in (entry, end)):
                continue
            day = sessions.previous_trading_day(market, entry)
            while day < entry:
                pairs[ticker, day] = end, close / rows[entry] - 1
                day += timedelta(days=1)
    groups = defaultdict(dict)
    forward = defaultdict(dict)
    trials = trials or {}
    for day, ticker, name, direction in signals:
        if (ticker, day) in pairs:
            end, value = pairs[ticker, day]
            groups[name].setdefault((ticker, end), direction * value)
            if name in trials and day > date.fromisoformat(trials[name]):
                forward[name].setdefault((ticker, end), direction * value)
    result = {name: summarize(points, today) for name, points in sorted(groups.items())}
    for name, cutoff in trials.items():
        values = list(forward[name].values())
        # Descriptive shadow of omitting this directional signal (zero)
        # versus the original signed return, before costs. No sizing implied.
        result.setdefault(name, summarize({}, today))['forward'] = {
            'observed_after': cutoff, 'n': len(values),
            'omission_minus_signal_gross': round(-fmean(values), 6) if values else None,
            'status': 'collecting' if len(values) < MIN_N else 'descriptive_only',
        }
    return result
