"""A refused provider disagreement has to be countable, not just printed (#1146).

`market_data.bars` already detected a stored-vs-fetched disagreement and already
refused to overwrite — that refusal is the invariant that keeps a settled ledger
reproducible. What it could not do was say *what kind* of disagreement it
refused, or how often: every refusal was one line in one cron log, so a source
that re-prices a bar by a split ratio once a quarter and a source that drifts by
a tick every week produced the same output.

So: classify at the point of refusal, append to an immutable log, and summarise
the log into the health report. Reporting only — nothing here may block a
publish, because the bars were not written and nothing downstream is wrong.
"""

import json
from pathlib import Path
from datetime import datetime, timezone


def _bars_module(tmp_path, monkeypatch):
    from clawock.market_data import bars

    monkeypatch.setattr(bars, 'BARS_DIR', tmp_path)
    monkeypatch.setitem(
        bars.MANIFEST, 'TEST',
        {'leg': 'hk', 'tencent': 'hkTEST', 'em': None, 'retired': False})
    monkeypatch.setattr(bars, '_last_closed_session', lambda leg: '2026-01-31')
    return bars


def test_the_four_shapes_of_a_disagreement_are_told_apart():
    from clawock.market_data import bars

    stored = {'open': 10.0, 'high': 11.0, 'low': 9.0, 'close': 10.5}

    # Every leg scaled by one ratio — the signature of an adjusted series
    # reaching a store that is contractually raw.
    assert bars.classify_conflict(
        stored, {'open': 5.0, 'high': 5.5, 'low': 4.5, 'close': 5.25}
    ) == 'uniform_rescale'

    # Only the settlement price moved: an exchange revising the close.
    assert bars.classify_conflict(
        stored, {'open': 10.0, 'high': 11.0, 'low': 9.0, 'close': 10.7}
    ) == 'close_only'

    # Under 5bp on every leg is precision, not information.
    assert bars.classify_conflict(
        stored, {'open': 10.001, 'high': 11.0, 'low': 9.0, 'close': 10.5}
    ) == 'rounding'

    # Anything else is a real disagreement about what happened that session —
    # including a 12.7% high, which moves no settled leg but is not a tick.
    assert bars.classify_conflict(
        stored, {'open': 10.0, 'high': 12.4, 'low': 9.0, 'close': 10.5}
    ) == 'bar_revision'

    # A wick revised by about a tick, open and close untouched. The ledger
    # settles on `close`, so this cannot move a number anything settled
    # against — and it is above the rounding tolerance, so it is not noise
    # either. It gets its own name instead of borrowing one that prescribes
    # a remedy (`bar_revision` → `--repair`) or names a corporate action
    # (`uniform_rescale` → a split).
    assert bars.classify_conflict(
        stored, {'open': 10.0, 'high': 11.0, 'low': 8.99, 'close': 10.5}
    ) == 'extreme_only'

    # And the vocabulary is closed: every kind the classifier can emit is
    # declared, or a consumer counting kinds silently drops one.
    for fetched in ({'open': 5.0, 'high': 5.5, 'low': 4.5, 'close': 5.25},
                    {'open': 10.0, 'high': 11.0, 'low': 9.0, 'close': 10.7},
                    {'open': 10.001, 'high': 11.0, 'low': 9.0, 'close': 10.5},
                    {'open': 10.0, 'high': 11.0, 'low': 8.99, 'close': 10.5},
                    {'open': 10.0, 'high': 12.4, 'low': 9.0, 'close': 10.5}):
        assert bars.classify_conflict(stored, fetched) in bars.CONFLICT_KINDS


def test_a_refusal_carries_its_kind_and_still_refuses(tmp_path, monkeypatch):
    mod = _bars_module(tmp_path, monkeypatch)
    first = [{'date': '2026-01-05', 'open': 10, 'high': 11, 'low': 9, 'close': 10.5}]
    assert mod.merge('TEST', first, repair=False)[0] == 1

    revised = [{'date': '2026-01-05', 'open': 5, 'high': 5.5, 'low': 4.5, 'close': 5.25}]
    added, _revised, conflicts = mod.merge('TEST', revised, repair=False)

    assert added == 0
    assert len(conflicts) == 1
    assert conflicts[0]['kind'] == 'uniform_rescale'
    assert conflicts[0]['stored']['close'] == 10.5
    assert conflicts[0]['fetched']['close'] == 5.25
    # The invariant this whole file is built on: nothing was overwritten.
    assert mod.load_bars('TEST')['bars']['2026-01-05']['close'] == 10.5


def test_daily_bars_reports_small_disagreements_without_failing_the_run(tmp_path, monkeypatch):
    mod = _bars_module(tmp_path, monkeypatch)
    monkeypatch.setattr(mod, 'MANIFEST', {'TEST': mod.MANIFEST['TEST']})
    monkeypatch.setattr(mod, 'fetch_tencent', lambda *_: [{'date': '2026-01-05'}])
    monkeypatch.setattr(mod, 'incremental_beg', lambda *_: '2026-01-04')
    monkeypatch.setattr(mod, 'record_conflicts', lambda *_: 1)
    monkeypatch.setattr(mod, 'load_bars', lambda *_: {'bars': {'2026-01-05': {}}})

    def run(kind):
        monkeypatch.setattr(mod, 'merge', lambda *_: (0, 0, [{
            'date': '2026-01-05', 'kind': kind, 'detail': 'provider changed',
        }]))
        return mod.main(['--ticker', 'TEST'])

    assert run('rounding') == 0
    assert run('extreme_only') == 0
    assert run('close_only') == 1
    assert run('impossible_bar') == 1


def test_refusals_are_appended_to_an_immutable_log(tmp_path, monkeypatch):
    mod = _bars_module(tmp_path, monkeypatch)
    log = tmp_path / 'bar-conflicts.jsonl'

    written = mod.record_conflicts('TEST', [
        {'date': '2026-01-05', 'kind': 'close_only', 'detail': 'x'},
    ], path=log)
    assert written == 1
    mod.record_conflicts('TEST', [
        {'date': '2026-01-06', 'kind': 'bar_revision', 'detail': 'y'},
    ], path=log)

    rows = [json.loads(line) for line in log.read_text().splitlines()]
    assert [row['date'] for row in rows] == ['2026-01-05', '2026-01-06']
    assert all(row['ticker'] == 'TEST' and row['seen_at'] for row in rows)
    # Nothing to record must not create a file — an empty log and a silent
    # failure to write one should not look the same.
    assert mod.record_conflicts('TEST', [], path=tmp_path / 'absent.jsonl') == 0
    assert not (tmp_path / 'absent.jsonl').exists()


def test_the_health_report_counts_them_by_kind_without_blocking(tmp_path):
    from datetime import datetime, timedelta, timezone

    from clawock.portfolio import integrity

    now = datetime(2026, 1, 31, tzinfo=timezone.utc)
    recent = (now - timedelta(days=2)).isoformat(timespec='seconds')
    stale = (now - timedelta(days=90)).isoformat(timespec='seconds')
    log = tmp_path / 'bar-conflicts.jsonl'
    log.write_text('\n'.join(json.dumps(row) for row in [
        {'ticker': '00100', 'date': '2026-01-28', 'kind': 'close_only', 'seen_at': recent},
        {'ticker': '00100', 'date': '2026-01-29', 'kind': 'close_only', 'seen_at': recent},
        {'ticker': 'SPCH', 'date': '2026-01-29', 'kind': 'bar_revision', 'seen_at': recent},
        {'ticker': 'SPCH', 'date': '2025-10-01', 'kind': 'bar_revision', 'seen_at': stale},
    ]) + '\n')

    summary = integrity.summarize_bar_conflicts(log, now=now)

    assert summary['total'] == 3, "the 90-day-old row is outside the window"
    assert summary['by_kind'] == {'close_only': 2, 'bar_revision': 1}
    assert summary['by_ticker'] == {'00100': 2, 'SPCH': 1}
    assert summary['last_seen_at'] == recent


def test_the_window_is_cut_on_the_hkt_calendar_the_log_is_stamped_in(tmp_path):
    """#1560: `seen_at` is HKT. Sunday 23:00 UTC (weekly-health's
    dashboard-build) is already Monday 07:00 HKT, so the 30-day window starts
    on HKT 08-22 — cutting it on the UTC date let HKT 08-21 in as a 31st day."""
    from datetime import datetime, timezone

    from clawock.portfolio import integrity

    log = tmp_path / 'bar-conflicts.jsonl'
    log.write_text('\n'.join(json.dumps(row) for row in [
        {'ticker': '00100', 'kind': 'close_only', 'seen_at': '2026-08-21T20:00:00+08:00'},
        {'ticker': '00100', 'kind': 'close_only', 'seen_at': '2026-08-22T09:00:00+08:00'},
    ]) + '\n')

    summary = integrity.summarize_bar_conflicts(
        log, now=datetime(2026, 9, 20, 23, 0, tzinfo=timezone.utc))

    assert summary['total'] == 1
    assert summary['last_seen_at'] == '2026-08-22T09:00:00+08:00'


def test_a_missing_or_corrupt_log_is_zero_not_an_exception(tmp_path):
    from clawock.portfolio import integrity

    absent = integrity.summarize_bar_conflicts(tmp_path / 'nope.jsonl')
    assert absent['total'] == 0 and absent['by_kind'] == {}

    broken = tmp_path / 'broken.jsonl'
    broken.write_text('{not json\n\n')
    assert integrity.summarize_bar_conflicts(broken)['total'] == 0


def test_the_report_names_them_and_still_publishes(tmp_path, monkeypatch):
    """WARN, never ERROR: the bars were refused, so nothing downstream is wrong.

    Blocking a publish over a provider's revision would trade a disagreement
    that is visible for one that is not — the same trade this repo refuses
    everywhere else.
    """
    from clawock.portfolio import integrity

    # `check()` takes no log path: with none, `summarize_bar_conflicts` resolves
    # `workspace_root(Path.cwd())/memory/bar-conflicts.jsonl`, so the "clean"
    # assertion below was reading the **desk's real conflict log** and passed
    # only while that file did not exist in the checkout. One real (benign,
    # rounding-class) disagreement got committed on 2026-09-01 and it went red.
    # Point the resolver at an empty scratch workspace via the documented env
    # override — that still exercises the real fallback path, which stubbing
    # the summariser would not.
    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(tmp_path))

    book = tmp_path / 'portfolio.json'
    book.write_text(json.dumps({'portfolios': {}}))

    clean = integrity.check(book, config_path=Path(__file__).resolve().parents[1] / 'config/portfolio-derivations.json')
    assert clean['bar_conflicts']['total'] == 0
    assert not [f for f in clean['findings'] if f['code'] == 'BAR_CONFLICT']

    monkeypatch.setattr(integrity, 'summarize_bar_conflicts', lambda *a, **k: {
        'window_days': 30, 'total': 3, 'by_kind': {'bar_revision': 2, 'rounding': 1},
        'by_ticker': {'00100': 3}, 'last_seen_at': '2026-01-29T08:00:00+08:00',
        'log': 'bar-conflicts.jsonl',
    })
    noisy = integrity.check(book, config_path=Path(__file__).resolve().parents[1] / 'config/portfolio-derivations.json')

    finding = [f for f in noisy['findings'] if f['code'] == 'BAR_CONFLICT']
    assert len(finding) == 1
    assert finding[0]['level'] == 'WARN'
    # Ordered worst-first so the six findings the dashboard shows lead with the
    # kind that actually disagrees about the session.
    assert 'bar_revision 2' in finding[0]['msg']
    assert noisy['warn_count'] == clean['warn_count'] + 1
    assert noisy['ok'] is True, 'a refused bar must never block a publish'
    assert noisy['bar_conflicts']['by_ticker'] == {'00100': 3}

    # A window of nothing but precision and wick ticks is still named, but it
    # is not a warning: neither kind can move a settled number.
    monkeypatch.setattr(integrity, 'summarize_bar_conflicts', lambda *a, **k: {
        'window_days': 30, 'total': 3, 'by_kind': {'extreme_only': 2, 'rounding': 1},
        'by_ticker': {'SPCX': 3}, 'last_seen_at': '2026-01-29T08:00:00+08:00',
        'log': 'bar-conflicts.jsonl',
    })
    benign = integrity.check(book, config_path=Path(__file__).resolve().parents[1] / 'config/portfolio-derivations.json')
    finding = [f for f in benign['findings'] if f['code'] == 'BAR_CONFLICT']
    assert [f['level'] for f in finding] == ['INFO']
    assert benign['warn_count'] == clean['warn_count']


def test_a_refusal_seen_again_every_morning_counts_once(tmp_path):
    """The store never overwrites, so the fetch overlap re-refuses the same bar
    daily. Sightings are history; the count is of disagreements."""
    from clawock.portfolio import integrity

    stored = {'open': 144.88, 'high': 153.0, 'low': 144.36, 'close': 150.88}
    row = {'ticker': 'SPCX', 'date': '2026-09-16', 'kind': 'rounding',
           'stored': stored, 'fetched': dict(stored, high=153.01)}
    log = tmp_path / 'bar-conflicts.jsonl'
    log.write_text('\n'.join(json.dumps(dict(row, seen_at=seen)) for seen in (
        '2026-09-18T08:03:36+08:00', '2026-09-21T08:03:39+08:00',
        '2026-09-22T08:03:37+08:00')) + '\n' + json.dumps(dict(
            row, date='2026-09-17', seen_at='2026-09-22T08:03:37+08:00')) + '\n')

    summary = integrity.summarize_bar_conflicts(
        log, now=datetime(2026, 9, 24, tzinfo=timezone.utc))

    assert summary['total'] == 2
    assert summary['by_kind'] == {'rounding': 2}
    assert summary['last_seen_at'] == '2026-09-22T08:03:37+08:00'


def test_a_one_tick_wick_is_never_called_a_split():
    """The regression, in the shape the real log has it (2026-09-08).

    Every one of the 25 refusals ever recorded moves `low` alone by about a
    tick. Fourteen of them are above the rounding tolerance, and those fourteen
    came back as nine `uniform_rescale` and five `bar_revision`: two different
    wrong answers for one shape.

    `uniform_rescale` is the worse of the two, and it is the one the spread test
    hands out. That test asks "are the four ratios close together?", which is
    the right question only when all four legs moved. When three legs are
    untouched their ratios are exactly 1.0, so "almost nothing moved" scores
    better on it than a genuine 2-for-1 does — a one-cent low reads as a
    corporate action. The kind now has to include a common factor that is
    actually not 1.
    """
    from clawock.market_data import bars

    # The real 2026-09-01 row: a HK$14.12 low revised to HK$14.11.
    stored = {'open': 14.26, 'high': 15.04, 'low': 14.12, 'close': 14.38}
    fetched = dict(stored, low=14.11)
    assert bars.classify_conflict(stored, fetched) == 'extreme_only'

    # A real 2-for-1 still is one, so the guard did not close the door on the
    # kind it protects.
    half = {leg: value / 2 for leg, value in stored.items()}
    assert bars.classify_conflict(stored, half) == 'uniform_rescale'

    # And a wick moved far enough to be a disagreement about the session, not a
    # tick on it, stays a `bar_revision` — the tolerance is a tick, not a
    # licence for anything that misses open and close.
    assert bars.classify_conflict(
        stored, dict(stored, low=12.5)) == 'bar_revision'


def test_the_summary_classifies_from_the_payload_not_from_the_stale_label(tmp_path):
    """The log is append-only; the reading of it is not frozen with it.

    Every one of the desk's 25 refusals is a one-tick `low` revision, but the
    classifier that labelled them called nine of them `uniform_rescale` — a
    split — and five `bar_revision`, whose remedy is `--repair` (#1404). Those
    labels sit in the file for the whole 30-day window, and the data-health card
    reads the file. Re-classifying from the `stored`/`fetched` each row already
    carries costs nothing and stops the card from reporting corporate actions
    that never happened.
    """
    from clawock.portfolio import integrity

    log = tmp_path / 'bar-conflicts.jsonl'
    stored = {'open': 14.26, 'high': 15.04, 'low': 14.12, 'close': 14.38}
    log.write_text(json.dumps({
        'ticker': 'HOOD', 'date': '2026-09-01', 'kind': 'uniform_rescale',
        'seen_at': '2026-09-03T08:00:48+08:00',
        'stored': stored, 'fetched': dict(stored, low=14.11),
    }) + '\n')

    summary = integrity.summarize_bar_conflicts(
        log, now=datetime(2026, 9, 8, tzinfo=timezone.utc))

    assert summary['by_kind'] == {'extreme_only': 1}


def test_a_row_without_a_payload_keeps_the_kind_it_was_written_with(tmp_path):
    """Re-reading needs something to re-read. With no `stored`/`fetched` the
    recorded verdict is the only evidence there is, and a summary that invented
    one instead would be worse than a stale label, not better."""
    from clawock.portfolio import integrity

    log = tmp_path / 'bar-conflicts.jsonl'
    log.write_text(json.dumps({
        'ticker': 'SPCH', 'date': '2026-09-01', 'kind': 'close_only',
        'seen_at': '2026-09-03T08:00:48+08:00',
    }) + '\n')

    summary = integrity.summarize_bar_conflicts(
        log, now=datetime(2026, 9, 8, tzinfo=timezone.utc))

    assert summary['by_kind'] == {'close_only': 1}


def _bar_file(root, ticker, leg, days, retired=False):
    bar = {'open': 1.0, 'high': 1.0, 'low': 1.0, 'close': 1.0}
    (root / f'{ticker}.json').write_text(json.dumps({
        'ticker': ticker, 'leg': leg, 'retired': retired,
        'bars': {day: bar for day in days}}))


def test_a_refused_bar_is_named_as_the_hole_it_leaves(tmp_path, monkeypatch):
    """#2654: a structurally refused bar stores nothing, so the ledger reads the
    session as missing. The health check counted the refusal and named no date."""
    from clawock.portfolio import integrity

    bars = tmp_path / 'memory' / 'bars'
    bars.mkdir(parents=True)
    week = ['2026-09-30', '2026-10-01', '2026-10-02', '2026-10-05']
    _bar_file(bars, 'CRCL', 'US', week)
    _bar_file(bars, 'RKLX', 'US', week[:-1])            # refused on 10-05
    _bar_file(bars, 'SPCX', 'US', week[2:])             # listed later: not a gap
    _bar_file(bars, 'GONE', 'US', week[:1], retired=True)
    _bar_file(bars, '00100', 'HK', week[:-1])           # HK did not trade 10-05
    (tmp_path / 'memory' / 'bar-conflicts.jsonl').write_text(json.dumps({
        'ticker': 'RKLX', 'date': '2026-10-05', 'kind': 'impossible_bar',
        'fetched': {'open': 19.03, 'high': 18.88, 'low': 17.81, 'close': 18.68}}) + '\n')

    gaps = integrity.summarize_bar_gaps(bars)
    assert [(g['leg'], g['ticker'], g['date']) for g in gaps] == [('US', 'RKLX', '2026-10-05')]

    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(tmp_path))
    book = tmp_path / 'portfolio.json'
    book.write_text(json.dumps({'portfolios': {}}))
    report = integrity.check(book, config_path=Path(__file__).resolve().parents[1] / 'config/portfolio-derivations.json')
    finding = [f for f in report['findings'] if f['code'] == 'BAR_COVERAGE']
    assert len(finding) == 1 and finding[0]['level'] == 'WARN'
    assert 'RKLX' in finding[0]['msg'] and '2026-10-05' in finding[0]['msg']
    assert 'H18.88' in finding[0]['msg'], 'the refused bar itself is part of the finding'
    assert report['ok'], 'a coverage hole is reported, never a publish blocker'

    # The hole closes when the bar lands; the log's history does not matter.
    _bar_file(bars, 'RKLX', 'US', week)
    assert not [f for f in integrity.check(book, config_path=Path(__file__).resolve().parents[1] / 'config/portfolio-derivations.json')['findings'] if f['code'] == 'BAR_COVERAGE']


def test_two_bar_writers_preserve_disjoint_sessions(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    bars = _bars_module(tmp_path, monkeypatch)
    def batch(day):
        return [{'date': day, 'open': 10, 'high': 11, 'low': 9, 'close': 10}]

    days = ['2026-01-05', '2026-01-06']
    with ThreadPoolExecutor(max_workers=2) as pool:
        added = list(pool.map(lambda day: bars.merge('TEST', batch(day), False)[0], days))
    assert added == [1, 1]
    assert sorted(bars.load_bars('TEST')['bars']) == days
