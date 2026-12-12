"""A failed daily-bar update must retain the last complete settlement input."""
import errno
import io
import json

import pytest

from clawock.market_data import bars


def test_interrupted_bar_write_retains_previous_store(tmp_path, monkeypatch):
    monkeypatch.setattr(bars, "BARS_DIR", tmp_path)
    old = {"ticker": "TEST", "bars": {"2026-09-10": {"close": 10}}}
    bars.write_bars("TEST", old)
    before = bars.bars_path("TEST").read_bytes()
    real_open = io.open

    class InterruptedWriter:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.handle.__exit__(*args)

        def write(self, text):
            self.handle.write(text[:len(text) // 2])
            self.handle.flush()
            raise OSError(errno.ENOSPC, "injected disk full after partial write")

    def interrupted_open(file, mode="r", *args, **kwargs):
        handle = real_open(file, mode, *args, **kwargs)
        return InterruptedWriter(handle) if "w" in mode else handle

    # io.open is shared by Path.write_text and os.fdopen: inject the same real
    # partial-write failure regardless of whether the writer stages its bytes.
    monkeypatch.setattr(io, "open", interrupted_open)
    with pytest.raises(OSError, match="injected disk full"):
        bars.write_bars("TEST", {"ticker": "TEST", "bars": {
            **old["bars"], "2026-09-11": {"close": 11}}})
    assert bars.bars_path("TEST").read_bytes() == before
    assert bars.load_bars("TEST") == old
    assert list(tmp_path.iterdir()) == [bars.bars_path("TEST")]


def test_successful_bar_write_preserves_sorted_storage_format(tmp_path, monkeypatch):
    monkeypatch.setattr(bars, "BARS_DIR", tmp_path)
    doc = {"ticker": "TEST", "bars": {
        "2026-09-11": {"close": 11}, "2026-09-10": {"close": 10}}}
    bars.write_bars("TEST", doc)
    assert list(bars.load_bars("TEST")["bars"]) == ["2026-09-10", "2026-09-11"]
    assert bars.bars_path("TEST").read_text() == json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def test_merge_flags_a_jump_against_the_prior_stored_close(tmp_path, monkeypatch):
    # #2274: the >50% detector needs the prior close; merge() never passed it.
    monkeypatch.setattr(bars, "BARS_DIR", tmp_path)
    monkeypatch.setattr(bars, "CONFLICT_LOG", tmp_path / "bar-conflicts.jsonl")
    monkeypatch.setitem(bars.MANIFEST, "TEST", {"tencent": "usTEST", "leg": "us"})
    monkeypatch.setattr(bars, "_last_closed_session", lambda leg: "2026-09-11")
    monkeypatch.setattr(bars, "_sync_manifest_flags", lambda ticker: None, raising=False)

    def bar(day, close):
        return {"date": day, "open": close, "high": close * 1.01,
                "low": close * 0.99, "close": close}

    added, _, conflicts = bars.merge(
        "TEST", [bar("2026-09-09", 10.0), bar("2026-09-10", 10.5), bar("2026-09-11", 16.6)], False)
    stored = bars.load_bars("TEST")["bars"]

    assert added == 3 and conflicts == []
    assert "implausible_move" not in stored["2026-09-10"]
    assert stored["2026-09-11"]["implausible_move"].startswith("58.")
    logged = [json.loads(line) for line in
              (tmp_path / "bar-conflicts.jsonl").read_text().splitlines()]
    assert [(r["ticker"], r["date"], r["kind"]) for r in logged] == [
        ("TEST", "2026-09-11", "implausible_move")]


def test_grade_stored_is_idempotent_and_never_rewrites_prices(tmp_path, monkeypatch):
    monkeypatch.setattr(bars, 'BARS_DIR', tmp_path)
    monkeypatch.setattr(bars, 'CONFLICT_LOG', tmp_path / 'conflicts.jsonl')
    doc = {'ticker': 'TEST', 'bars': {
        '2026-09-10': {'open': 10, 'high': 11, 'low': 9, 'close': 10},
        '2026-09-11': {'open': 16, 'high': 18, 'low': 15, 'close': 17}}}
    bars.write_bars('TEST', doc)
    assert bars.grade_stored('TEST') == 1
    assert bars.grade_stored('TEST') == 0
    stored = bars.load_bars('TEST')['bars']
    for day, old in doc['bars'].items():
        assert {key: stored[day][key] for key in old} == old
    assert stored['2026-09-11']['implausible_move'] == '70.0%'
    assert len((tmp_path / 'conflicts.jsonl').read_text().splitlines()) == 1


def test_grade_stored_can_retry_after_conflict_log_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    doc = {'ticker': 'TEST', 'bars': {
        '2026-09-10': {'open': 10, 'high': 11, 'low': 9, 'close': 10},
        '2026-09-11': {'open': 16, 'high': 18, 'low': 15, 'close': 17}}}
    bars.write_bars('TEST', doc)
    log = bars.conflict_log_path()
    log.mkdir()
    with pytest.raises(IsADirectoryError):
        bars.grade_stored('TEST')
    assert bars.load_bars('TEST') == doc
    log.rmdir()
    assert bars.grade_stored('TEST') == 1
    assert len(log.read_text().splitlines()) == 1


def test_bar_paths_follow_workspace_after_import(tmp_path, monkeypatch):
    first, second = tmp_path / "first", tmp_path / "second"
    for workspace, close in [(first, 10), (second, 20)]:
        monkeypatch.setenv("CLAWOCK_WORKSPACE", str(workspace))
        bars.write_bars("TEST", {"bars": {"2026-09-10": {"close": close}}})
        assert bars.bars_path("TEST") == workspace / "memory/bars/TEST.json"
        bars.record_conflicts("TEST", [{"date": "2026-09-10", "kind": "test"}])
        assert bars.conflict_log_path().is_file()
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(first))
    assert bars.load_bars("TEST")["bars"]["2026-09-10"]["close"] == 10


def test_ledger_grades_legacy_unflagged_bars_without_mutating_the_store(tmp_path, monkeypatch):
    from clawock.decision import ledger
    monkeypatch.setattr(ledger, "bars_dir", lambda: tmp_path)
    monkeypatch.setattr(ledger, '_BAR_CACHE', {})
    path = tmp_path / 'PLTU.json'
    path.write_text(json.dumps({'bars': {
        '2026-08-03': {'open': 28, 'high': 29, 'low': 27, 'close': 28.39},
        '2026-08-04': {'open': 36.98, 'high': 45, 'low': 36, 'close': 44.82}}}))
    before = path.read_bytes()
    assert ledger.bar('PLTU', '2026-08-04')['implausible_move'] == '57.9%'
    assert path.read_bytes() == before


def test_ledger_grades_a_leveraged_fund_with_its_underlying_from_the_same_store(tmp_path, monkeypatch):
    """With PLTR's two closes beside it, PLTU's +57.9% is its multiple, not a suspect bar (#2595)."""
    from clawock.decision import ledger
    monkeypatch.setattr(ledger, "bars_dir", lambda: tmp_path)
    monkeypatch.setattr(ledger, '_BAR_CACHE', {})
    (tmp_path / 'PLTU.json').write_text(json.dumps({'bars': {
        '2026-08-03': {'open': 28, 'high': 29, 'low': 27, 'close': 28.39},
        '2026-08-04': {'open': 36.98, 'high': 45, 'low': 36, 'close': 44.82,
                       'implausible_move': '57.9%'}}}))
    (tmp_path / 'PLTR.json').write_text(json.dumps({'bars': {
        '2026-08-03': {'open': 125, 'high': 127, 'low': 124, 'close': 125.65},
        '2026-08-04': {'open': 150, 'high': 165, 'low': 149, 'close': 162.66}}}))
    assert 'implausible_move' not in ledger.bar('PLTU', '2026-08-04')
    assert 'implausible_move' not in ledger.bar('PLTR', '2026-08-04')


def test_hstech_leveraged_fund_can_use_its_registered_one_x_substitute():
    fund = {
        '2026-08-03': {'open': 100, 'low': 99, 'high': 101, 'close': 100},
        '2026-08-04': {'open': 157, 'low': 156, 'high': 159, 'close': 158},
    }
    proxy = {'2026-08-03': {'close': 100}, '2026-08-04': {'close': 129.5}}
    from clawock.market_data.integrity import flag_implausible_moves

    without = bars.leverage_context('07226', bars_of={}.get)
    assert 'implausible_move' in flag_implausible_moves(fund, **without)['2026-08-04']
    with_proxy = bars.leverage_context('07226', bars_of={'03033': proxy}.get)
    assert 'implausible_move' not in flag_implausible_moves(fund, **with_proxy)['2026-08-04']


def test_merge_grades_a_batch_in_date_order_not_input_order(tmp_path, monkeypatch):
    """#3416: a provider response is not guaranteed to be chronological.

    Out of order, 01-03 was compared with 01-01 (+10%, plausible) before 01-02
    was stored; the -63% move against its real prior was never flagged.
    """
    monkeypatch.setattr(bars, "BARS_DIR", tmp_path)
    monkeypatch.setattr(bars, "CONFLICT_LOG", tmp_path / "bar-conflicts.jsonl")
    monkeypatch.setitem(bars.MANIFEST, "TEST", {"tencent": "usTEST", "leg": "us"})
    monkeypatch.setattr(bars, "_last_closed_session", lambda leg: "2026-01-03")
    monkeypatch.setattr(bars, "_sync_manifest_flags", lambda ticker: None, raising=False)
    bars.write_bars("TEST", {"ticker": "TEST", "bars": {
        "2026-01-01": {"open": 10, "high": 11, "low": 9, "close": 10}}})

    def bar(day, close):
        return {"date": day, "open": close, "high": close, "low": close, "close": close}

    bars.merge("TEST", [bar("2026-01-03", 11.0), bar("2026-01-02", 30.0)], False)
    stored = bars.load_bars("TEST")["bars"]
    assert stored["2026-01-02"]["implausible_move"] == "200.0%"
    assert stored["2026-01-03"]["implausible_move"] == "63.3%"


def test_ledger_bars_and_session_cache_follow_the_active_data_dir(monkeypatch, tmp_path):
    from clawock.decision import ledger

    a, b = tmp_path / 'a', tmp_path / 'b'
    for desk, day, close in [(a, '2026-01-05', 10), (b, '2026-01-06', 11)]:
        path = desk / 'memory/bars/CACHE.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({
            'leg': 'us', 'retired': desk == b,
            'bars': {day: {'open': close, 'high': close, 'low': close, 'close': close}},
        }))

    monkeypatch.delenv('CLAWOCK_DATA_DIR', raising=False)
    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(a))
    assert ledger.bar('CACHE', '2026-01-05')['close'] == 10
    assert ledger.leg_sessions('us') == ['2026-01-05']
    assert not ledger.ticker_retired('CACHE')

    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(b))
    assert ledger.ledger_path().is_relative_to(b)
    assert ledger.bar('CACHE', '2026-01-06')['close'] == 11
    assert ledger.leg_sessions('us') == ['2026-01-06']
    assert ledger.ticker_retired('CACHE')

    monkeypatch.setenv('CLAWOCK_DATA_DIR', str(a))
    assert ledger.ledger_path().is_relative_to(b)
    assert ledger.bar('CACHE', '2026-01-05')['close'] == 10
    assert ledger.leg_sessions('us') == ['2026-01-05']


def test_write_bars_rejects_nonfinite_price_without_replacing_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(bars, "BARS_DIR", tmp_path)
    row = {"open": 10, "high": 11, "low": 9, "close": 10}
    doc = {"bars": {"2026-07-01": row}}
    bars.write_bars("TEST", doc)
    path = bars.bars_path("TEST")
    before = path.read_bytes()
    row["close"] = float("nan")
    with pytest.raises(ValueError, match="Out of range float"):
        bars.write_bars("TEST", doc)
    assert path.read_bytes() == before


def test_invalid_provider_dates_are_conflicts_and_cannot_enter_the_store(tmp_path, monkeypatch):
    monkeypatch.setattr(bars, 'BARS_DIR', tmp_path)
    monkeypatch.setitem(bars.MANIFEST, 'TEST', {'tencent': 'usTEST', 'leg': 'US'})
    monkeypatch.setattr(bars, '_last_closed_session', lambda leg: '2026-03-03')
    quote = {'open': 10, 'high': 11, 'low': 9, 'close': 10}
    added, revised, conflicts = bars.merge('TEST', [
        {**quote, 'date': '2026-02-27'}, {**quote, 'date': '2026-02-30'},
        {**quote, 'date': 20260227}, quote,
    ], False)
    assert (added, revised) == (1, 0)
    assert [c['kind'] for c in conflicts] == ['invalid_date'] * 3
    assert list(bars.load_bars('TEST')['bars']) == ['2026-02-27']


def test_old_invalid_session_is_diagnosed_without_rewriting_history(tmp_path, monkeypatch):
    from clawock.decision import ledger

    monkeypatch.setattr(bars, 'BARS_DIR', tmp_path)
    path = bars.bars_path('TEST')
    old = {'bars': {'2026-02-27': {'close': 10}, '2026-02-30': {'close': 11}}}
    path.write_text(json.dumps(old))
    source = path.read_bytes()
    assert bars.incremental_beg('TEST') == '2026-02-25'
    with pytest.raises(ValueError, match='2026-02-30'):
        ledger._read_bar_file(path)
    with pytest.raises(ValueError, match='2026-02-30'):
        bars.write_bars('TEST', old)
    assert path.read_bytes() == source


def test_stored_bar_conflict_survives_interruption_without_a_false_or_duplicate_log(tmp_path, monkeypatch):
    monkeypatch.setattr(bars, "BARS_DIR", tmp_path)
    log = tmp_path / "bar-conflicts.jsonl"
    monkeypatch.setattr(bars, "CONFLICT_LOG", log)
    monkeypatch.setitem(bars.MANIFEST, "TEST", {"tencent": "usTEST", "leg": "us"})
    monkeypatch.setattr(bars, "_last_closed_session", lambda leg: "2026-09-11")

    def bar(day, close):
        return {"date": day, "open": close, "high": close * 1.01,
                "low": close * 0.99, "close": close}

    fresh = [bar("2026-09-10", 10), bar("2026-09-11", 17)]
    write = bars.write_bars

    def interrupted(ticker, doc):
        raise OSError("interrupted")

    monkeypatch.setattr(bars, "write_bars", interrupted)
    with pytest.raises(OSError, match="interrupted"):
        bars.merge("TEST", fresh, False)
    assert not log.exists()
    assert not bars.bars_path("TEST").exists()

    def interrupted_cleanup(ticker, doc):
        if log.exists():
            interrupted(ticker, doc)
        write(ticker, doc)

    monkeypatch.setattr(bars, "write_bars", interrupted_cleanup)
    with pytest.raises(OSError, match="interrupted"):
        bars.merge("TEST", fresh, False)
    assert bars.load_bars("TEST")["bars"]["2026-09-11"]["implausible_move"]
    rows = log.read_text().splitlines()
    assert len(rows) == 1

    monkeypatch.setattr(bars, "write_bars", write)
    bars.merge("TEST", [], False)
    assert log.read_text().splitlines() == rows
    assert "pending_stored_conflicts" not in bars.load_bars("TEST")
