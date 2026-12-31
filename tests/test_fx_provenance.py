"""The rate that combines two currencies has to survive the day it was fetched.

Prices already do — every snapshot carries `current_price` per holding. The
USD/HKD rate did not: its only durable record was the commit history of
`assets/data/dashboard.json`, and #314 moved that file off `master`. A rebuild
of any past day would stamp it with *today's* rate and produce a combined figure
that looks entirely normal (#323).
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTANCE_HARNESS = ROOT / 'src' / 'clawock' / 'harness'
from clawock.portfolio import fx as fetch_fx


def _entry(rate, day="2026-08-05", source="Frankfurter"):
    return {"rate": rate, "pair": "USDHKD", "source": source,
            "fetched_at": f"{day}T00:01:13.000000+00:00", "fallback_used": False}


def test_a_rerun_that_agrees_records_nothing_new(tmp_path):
    """The fetcher runs up to 6x/day on a 4-hour TTL. A re-fetch that agrees
    carries no new information, and a line per run would bury the day's rate in
    repetition."""
    ledger = tmp_path / "fx-rates.jsonl"

    fetch_fx._record_rate(_entry(7.8433), str(ledger))
    fetch_fx._record_rate(_entry(7.8433), str(ledger))

    assert len(ledger.read_text().splitlines()) == 1


def test_a_rate_that_moved_within_the_day_is_kept(tmp_path):
    """The opposite case, and the reason this is not keyed on the day alone: an
    intraday move is a real observation. The reader takes the last."""
    ledger = tmp_path / "fx-rates.jsonl"

    fetch_fx._record_rate(_entry(7.8433), str(ledger))
    fetch_fx._record_rate(_entry(7.8500), str(ledger))

    assert len(ledger.read_text().splitlines()) == 2
    assert fetch_fx.read_rate_ledger(str(ledger))["2026-08-05"]["rate"] == 7.8500


def test_one_bad_line_does_not_cost_every_other_day(tmp_path):
    """Appended to over months. A record that becomes unreadable in its entirety
    because of one truncated write is not a record."""
    ledger = tmp_path / "fx-rates.jsonl"
    fetch_fx._record_rate(_entry(7.8426, day="2026-08-04"), str(ledger))
    with ledger.open("a") as handle:
        handle.write('{"day": "2026-08-05", "rate": 7.84\n')     # truncated
    fetch_fx._record_rate(_entry(7.8440, day="2026-08-06"), str(ledger))

    days = fetch_fx.read_rate_ledger(str(ledger))

    assert set(days) == {"2026-08-04", "2026-08-06"}
    assert days["2026-08-06"]["rate"] == 7.8440


def test_recording_cannot_break_a_price_fetch(tmp_path):
    """This is provenance riding along on the money path. An unwritable ledger
    must degrade to "no record", never to "no rate" — the FX rate is what values
    the HK leg, and refusing to fetch it would be a far worse failure than
    losing a line."""
    unwritable = tmp_path / "not-a-dir" / "fx-rates.jsonl"
    (tmp_path / "not-a-dir").write_text("I am a file", encoding="utf-8")

    fetch_fx._record_rate(_entry(7.8433), str(unwritable))  # must not raise

    assert fetch_fx.read_rate_ledger(str(unwritable)) == {}


def test_the_committed_ledger_is_readable_and_complete_per_entry():
    """The record only counts if it is in the repository and every line means
    something. Deliberately asserts SHAPE, not counts — a test that pinned the
    number of days would go red every morning for the wrong reason
    (`clawock-no-live-numbers-in-static-copy`).

    Entries backfilled out of `dashboard.json`'s commit history carry
    `backfilled_from`, so a reader can tell a reconstructed rate from one
    recorded at fetch time; both are equally usable, but they are not the same
    kind of evidence.
    """
    ledger = ROOT / "memory" / "fx-rates.jsonl"
    assert ledger.is_file(), "the FX provenance record is missing"

    days = fetch_fx.read_rate_ledger(str(ledger))
    assert days, "the ledger parses to nothing"
    for day, entry in days.items():
        assert len(day) == 10 and day[4] == "-", day
        assert isinstance(entry.get("rate"), (int, float)) and entry["rate"] > 0, day
        assert entry.get("pair") == "USDHKD", day
        assert entry.get("source"), day


def _cache(tmp_path, age_hours, **entry):
    import json
    import os
    import time
    from datetime import datetime, timezone
    observed = datetime.fromtimestamp(time.time() - age_hours * 3600, timezone.utc)
    path = tmp_path / "fx_rate.json"
    path.write_text(json.dumps({"rate": 7.8434, "source": "Frankfurter",
                                "fetched_at": observed.isoformat(),
                                "pair": "USDHKD", **entry}))
    stamp = time.time() - age_hours * 3600
    os.utime(path, (stamp, stamp))
    return str(path)


def _no_network(monkeypatch):
    def refuse():
        raise AssertionError("an offline reader must not call a provider")
    for name in ("_get_frankfurter", "_get_open_er_api", "_get_yahoo"):
        monkeypatch.setattr(fetch_fx, name, refuse)


def test_the_afternoon_after_the_morning_refresh_is_not_degraded(tmp_path, monkeypatch):
    """The cache is refreshed once each trading morning and Frankfurter/ECB
    publish daily, so being past the fetcher's 4h TTL is the normal afternoon
    state. Calling it degraded would put a warning on the panel every day, and
    a warning that is always there is read as none (#1781)."""
    _no_network(monkeypatch)

    fx = fetch_fx.read_cached_usdhkd(_cache(tmp_path, fetch_fx.CACHE_TTL_HOURS + 6))

    assert fx["rate"] == 7.8434
    assert fx["stale"] is False and fx["warning"] is None
    assert fx["fallback_used"] is False


def test_a_cache_the_daily_refresh_stopped_updating_is_served_but_flagged(
        tmp_path, monkeypatch):
    """The HKD peg keeps an old rate a small error, so the rate is still used —
    but the payload says it is old, instead of looking exactly like a fresh one."""
    _no_network(monkeypatch)

    fx = fetch_fx.read_cached_usdhkd(_cache(tmp_path, fetch_fx.STALE_READ_HOURS + 1))

    assert fx["rate"] == 7.8434
    assert fx["stale"] is True
    assert fx["age_hours"] > fetch_fx.STALE_READ_HOURS
    assert "stale" in fx["warning"]
    assert fx["source"] == "Frankfurter", "provenance is not rewritten"


def test_a_secondary_provider_stays_marked_as_a_fallback(tmp_path, monkeypatch):
    _no_network(monkeypatch)

    fx = fetch_fx.read_cached_usdhkd(
        _cache(tmp_path, 1, source="ExchangeRate-API Open", fallback_used=True))

    assert fx["fallback_used"] is True and fx["stale"] is False


def test_a_missing_or_torn_cache_is_null_with_a_warning_not_a_guess(
        tmp_path, monkeypatch):
    """No peg-midpoint here: an offline reader that invented a rate could not be
    told apart from one that read it."""
    _no_network(monkeypatch)
    torn = tmp_path / "torn.json"
    torn.write_text('{"rate": 7.84')

    for path in (tmp_path / "absent.json", torn):
        fx = fetch_fx.read_cached_usdhkd(str(path))
        assert fx["rate"] is None
        assert fx["warning"]


def test_failed_sources_record_only_observed_stale_use_without_refreshing_cache(tmp_path, monkeypatch):
    import json
    from datetime import datetime, timezone
    ledger = tmp_path / 'fx-rates.jsonl'
    cache = tmp_path / 'cache.json'
    monkeypatch.setattr(fetch_fx, 'LEDGER_PATH', str(ledger))
    monkeypatch.setattr(fetch_fx, 'CACHE_PATH', str(cache))
    for name in ('_get_frankfurter', '_get_open_er_api', '_get_yahoo'):
        monkeypatch.setattr(fetch_fx, name, lambda: None)
    used_day = datetime.now(timezone.utc).astimezone(fetch_fx.HKT).date().isoformat()
    result = fetch_fx.get_usdhkd(force_refresh=True)
    assert result['source'] == fetch_fx.PEG_FALLBACK_SOURCE
    assert not ledger.exists()
    assert not cache.exists()
    old = _entry(7.8011, day='2020-01-01')
    cache.write_text(json.dumps(old))
    import os
    os.utime(cache, (0, 0))
    result = fetch_fx.get_usdhkd(force_refresh=True)
    recorded = fetch_fx.read_rate_ledger()[used_day]
    assert recorded['rate'] == result['rate'] == old['rate']
    assert recorded['fetched_at'] == old['fetched_at']
    assert recorded['fallback_used'] is True
    assert 'stale cache' in recorded['source']
    assert json.loads(cache.read_text()) == old


def test_fx_paths_resolve_per_call_when_workspace_changes(tmp_path, monkeypatch):
    ws_a = tmp_path / 'ws-a'
    ws_b = tmp_path / 'ws-b'
    monkeypatch.setattr(fetch_fx, 'CACHE_PATH', None)
    monkeypatch.setattr(fetch_fx, 'LEDGER_PATH', None)

    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(ws_a))
    assert fetch_fx.cache_path() == str(ws_a / '.cache' / 'fx_rate.json')
    assert fetch_fx.ledger_path() == str(ws_a / 'memory' / 'fx-rates.jsonl')
    fetch_fx._save_cache(_entry(7.7812, day='2026-12-05'))

    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(ws_b))
    assert fetch_fx.cache_path() == str(ws_b / '.cache' / 'fx_rate.json')
    assert fetch_fx.ledger_path() == str(ws_b / 'memory' / 'fx-rates.jsonl')
    # Switching workspace must not read ws_a's cache or ledger.
    assert fetch_fx.read_cached_usdhkd()['rate'] is None
    assert fetch_fx.read_rate_ledger() == {}
    fetch_fx._save_cache(_entry(7.8025, day='2026-12-06'))
    assert fetch_fx.read_cached_usdhkd()['rate'] == 7.8025
    assert '2026-12-06' in fetch_fx.read_rate_ledger()
    assert '2026-12-05' not in fetch_fx.read_rate_ledger()


@pytest.mark.parametrize('bad_rate', [None, 'x', 0, -1, 100, True, float('nan'), float('inf')])
def test_invalid_cached_rate_does_not_short_circuit_providers_or_convert(
        tmp_path, monkeypatch, bad_rate):
    """#4198: corrupt or out-of-band cached rates must miss cache, recover from
    providers, never poison the FX ledger, and never produce bogus conversions."""
    cache = tmp_path / 'fx_rate.json'
    ledger = tmp_path / 'fx-rates.jsonl'
    raw = {'rate': bad_rate, 'source': 'corrupt-cache', 'fallback_used': False}
    cache.write_text(json.dumps(raw, allow_nan=True), encoding='utf-8')
    monkeypatch.setattr(fetch_fx, 'CACHE_PATH', str(cache))
    monkeypatch.setattr(fetch_fx, 'LEDGER_PATH', str(ledger))

    offline = fetch_fx.read_cached_usdhkd()
    assert offline['rate'] is None and offline['warning']

    fetch_fx._record_rate(raw, str(ledger))
    assert not ledger.exists()

    calls = []
    monkeypatch.setattr(fetch_fx, '_get_frankfurter', lambda: calls.append(1) or 7.8)
    monkeypatch.setattr(fetch_fx, '_get_open_er_api', lambda: None)
    monkeypatch.setattr(fetch_fx, '_get_yahoo', lambda: None)

    result = fetch_fx.get_usdhkd()
    assert result['rate'] == 7.8 and len(calls) == 1
    assert fetch_fx.convert(100, 'USD', 'HKD')['amount'] == 780.0

    # If get_usdhkd were ever forced to yield an invalid rate, convert fails closed.
    monkeypatch.setattr(fetch_fx, 'get_usdhkd', lambda **_: {'rate': bad_rate, 'source': 'bad'})
    with pytest.raises(ValueError, match='invalid USDHKD rate'):
        fetch_fx.convert(100, 'USD', 'HKD')


def test_read_cache_returns_none_when_stat_fails_after_open(tmp_path, monkeypatch):
    """#4200: metadata failure on the opened legacy file remains a miss."""
    from unittest.mock import Mock

    cache = tmp_path / 'fx_rate.json'
    cache.write_text('{"rate": 7.8}', encoding='utf-8')
    # Keep the test runner's own file descriptors usable under parallel capture.
    local_os = Mock(wraps=fetch_fx.os)
    local_os.fstat.side_effect = FileNotFoundError('metadata unavailable')
    monkeypatch.setattr(fetch_fx, 'os', local_os)
    assert fetch_fx._read_cache(str(cache)) is None
    monkeypatch.setattr(fetch_fx, 'CACHE_PATH', str(cache))
    assert fetch_fx.read_cached_usdhkd()['rate'] is None
    assert local_os.fstat.call_count == 2
