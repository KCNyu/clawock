"""Regression checks for isolated builds and scheduled retries."""
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest

from clawock.decision import ledger
from clawock.harness import brief_versions
from clawock.market_data import primary_disclosures, filings
from clawock.portfolio import fx
from clawock.publish import dashboard
from clawock.reporting import intraday, run
from clawock.reporting.writers.contract import NormalizedUsage
from clawock.strategy_lab.plugins import signal_panel


def test_barrier_series_is_local_to_each_panel(tmp_path, monkeypatch):
    panel = signal_panel
    (tmp_path / "sample").touch()
    monkeypatch.setattr(panel, "SOURCES", [("sample", lambda _: [("A", "s", 1)])])
    days = [f"2026-01-{i:02}" for i in range(1, 29)]
    monkeypatch.setattr(panel.history_store, "load_series", lambda _: [{"as_of": d} for d in days[:2]])
    seen = []
    original = panel.triple_barrier.precompute_chandelier_stops

    def stops(series):
        seen.append((len(series), series[-1]["high"]))
        return original(series)

    monkeypatch.setattr(panel.triple_barrier, "precompute_chandelier_stops", stops)
    results = []
    for value in (1, 2, 1):
        bars = {d: {"close": 10 + i % 2, "high": 11 + value, "low": 10 - value}
                for i, d in enumerate(days)}
        monkeypatch.setattr(panel, "load_ticker_bars", lambda _: bars)
        monkeypatch.setattr(panel, "leg_sessions", lambda _: days[:-value])
        results.append(panel.build_panel(tmp_path, {"A": {"leg": "US"}}))
    assert results[0] and results[0] == results[2]
    assert seen == [(27, 12), (26, 13), (27, 12)]


def test_disclosure_clock_rollback_and_ttl(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(primary_disclosures, "probe", lambda *a, **kw: calls.append(1) or {})
    now = datetime.now(timezone.utc)

    def collect(seconds):
        return primary_disclosures.probe_cached(
            ["A"], market="US", now=now + timedelta(seconds=seconds), window_minutes=30,
            budget_s=1, max_issuers=1, cache_path=tmp_path / "cache")["collection"]

    assert collect(0)["cache_reason"] == "absent"
    assert collect(1)["cache_hit"]
    assert collect(-0.1)["cache_reason"] == "future"
    assert collect(299.9)["cache_reason"] == "expired"
    assert len(calls) == 3


def test_restored_fx_file_keeps_observation_age(tmp_path, monkeypatch):
    path = tmp_path / "fx"
    monkeypatch.setattr(fx, "CACHE_PATH", str(path))
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(fx.time, "time", lambda: now.timestamp())
    for hours in (-1, 4, 96):
        stamp = (now - timedelta(hours=hours)).isoformat()
        path.write_text(json.dumps({"rate": 7.8, "fetched_at": stamp}))
        assert fx._from_cache() is None
        offline = fx.read_cached_usdhkd()
        assert offline["stale"] == (hours == 96)
        assert (offline["rate"] is None) == (hours < 0)


@pytest.mark.parametrize("missing", [True, False])
def test_generation_and_brief_integrity(tmp_path, missing):
    paths = dashboard.resolve_output_paths(tmp_path)
    for path in paths.values():
        path.write_text("ok")
    dashboard._write_fingerprint_cache(tmp_path, "key", dashboard._generation_digest(paths))
    assert dashboard._read_fingerprint_cache(tmp_path, paths) == "key"
    day = "2026-12-01"
    row = brief_versions.capture(tmp_path, day, "ok")
    for path in [paths["trail"], tmp_path / row["path"]]:
        if missing:
            path.unlink()
        else:
            path.write_text("no")
    assert dashboard._read_fingerprint_cache(tmp_path, paths) is None
    with pytest.raises(brief_versions.VersionStoreError):
        brief_versions.capture(tmp_path, day, "ok")
    assert brief_versions.record_delivery(tmp_path, day, row["id"]) is None


def test_ledger_reuses_only_exact_text(tmp_path):
    path = tmp_path / "ledger"
    parsed = {}
    for value in (1, 1, 2, 1):
        new = tmp_path / "replacement"
        new.write_text(json.dumps({"value": value}))
        new.replace(path)
        assert ledger.load_decisions(path, parsed=parsed) == [{"value": value}]
    assert len(parsed) == 2
    path.write_text("{")
    with pytest.raises(ValueError, match="ledger:1"):
        ledger.load_decisions(path, parsed=parsed)


def test_sec_batch_coalesces_only_matching_requests(monkeypatch):
    calls = []
    monkeypatch.setattr(filings, "lookup_cik", lambda ticker: "CIK0000000001")
    monkeypatch.setattr(filings, "_throttle", lambda: None)

    def get(url, **kwargs):
        calls.append(url)
        return SimpleNamespace(status_code=200, headers={}, content=b"{}",
                               json=lambda: {"facts": {"us-gaap": {"x": 1}}})

    monkeypatch.setattr(filings.requests, "get", get)
    for count in (1, 2):
        filings.main(["A", "A", "--financials", "--json"])
        assert len(calls) == count


def test_writer_reports_missing_usage_and_separates_costs(tmp_path):
    args = SimpleNamespace(ledger=tmp_path / "log")
    usage = NormalizedUsage.from_raw({"input": 1000, "cacheRead": 1000, "cost": {"total": 2},
                                      "billed_cost_usd": 0}, model="minimax-m3.1-flash")
    run._ledger(args, {"event": "intraday_retry_failed"})
    run._ledger(args, {"event": "write", "normalized_usage": usage.to_dict()})
    missing, measured = map(json.loads, args.ledger.read_text().splitlines())
    assert missing["usage_status"] == "missing" and missing["billing_status"] == "unknown"
    assert measured["usage_status"] == "recorded" and usage.cache_hit_pct == 50
    assert usage.cost_usd_billed == 0 and usage.cost_usd_reported == 2
    assert usage.cost_usd_list == 0.000154


def test_local_repair_keeps_policies_and_rejects_duplicate_keys():
    draft = json.dumps({"prose": "one\ntwo", "sidecar": {}})
    choices = {str(i): "snapshot" * 10 for i in range(20)}
    packet = {"fields": [[["holding_policies"], "limit"]],
              "authoring": {"snapshot_choices": choices, "observations": {"unrelated": "z" * 500}}}
    issue = {"repair_lines": [1, 2], "repair_tickers": ["1", "2"], "declaration_only": True}
    brief = json.dumps(packet)
    prompt = intraday.targeted_repair_prompt(brief, draft, [issue])
    assert len(prompt) < 0.7 * len(brief) and "limit" in prompt and "unrelated" not in prompt
    assert set(json.loads(prompt.splitlines()[-1])["snapshot_choices"]) == {"1", "2"}
    assert not intraday.apply_repair(draft, '{"1":"a","1":"b","2":"c"}', [1, 2])
    assert intraday.targeted_repair_prompt(brief, draft, [issue, {}]) is None


def test_sec_rechecks_authority_and_does_not_reuse_failures(monkeypatch):
    calls = []
    auth = SimpleNamespace(headers={"User-Agent": "one"})
    monkeypatch.setattr(filings, "SESSION", auth)

    def get(url):
        calls.append(url)
        if len(calls) == 1:
            return None
        headers = {"Cache-Control": "no-store"} if len(calls) == 2 else {}
        return SimpleNamespace(headers=headers, content=b"{}", json=lambda: {"facts": {"n": len(calls)}})

    monkeypatch.setattr(filings, "_get", get)
    token = filings._batch.set({})
    try:
        for n in (0, 2, 3, 3):
            assert filings._company_json("a", "facts").get("facts", {}).get("n", 0) == n
        auth.headers["User-Agent"] = "two"
        assert filings._company_json("a", "facts")["facts"]["n"] == 4
        assert filings._company_json("b", "facts")["facts"]["n"] == 5
    finally:
        filings._batch.reset(token)


def test_isolated_display_repair_keeps_referenced_sources(tmp_path):
    from clawock.reporting.writers.base import WriterDraft, build_revise_prompt

    brief = tmp_path / "brief"
    packet = {"authoring": {"snapshot_choices": {"A": "token"}}, "reference_fields": {},
              "fields": [[["information"], "retained"], [["index"], "unrelated" * 500]]}
    brief.write_text("rules\n" + json.dumps(packet))
    draft = WriterDraft(tmp_path / "draft")
    draft.prose_path.write_text(json.dumps(dict(prose="[[/ctx/information/live/0|bad]]", sidecar={})))
    request = SimpleNamespace(phase="intraday", options={"packet_prompt": True}, brief=brief)
    prompt = build_revise_prompt(request, draft, [{"display_only": True}])
    assert "retained" in prompt and "unrelated" not in prompt
    assert "unrelated" in build_revise_prompt(request, draft, [{"display_only": True}, {}])
