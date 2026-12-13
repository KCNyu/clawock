"""CI contract for data health observability, honest unknown states, and gold backups.

All tests are offline and clock-pinned so regressions in staleness detection,
sub-source health rollups, or missing-as-unknown semantics fail fast in CI.
"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone

import pytest

from clawock.automation import llm
from clawock.market_data.gold import fetch as gold
from clawock.market_data.gold.history_status import XAU_PRIMARY_SOURCE
from clawock.publish import dashboard


def _minimal_portfolio(asof="2026-12-11", gold_dca=None):
    pf = {
        "last_updated": f"{asof}T21:05:00Z",
        "portfolios": {
            "us_stocks": {
                "cash_usd": 100.0,
                "holdings": [{
                    "ticker": "CRCL", "shares": 10, "avg_cost": 50.0,
                    "current_price": 52.0, "prev_close": 51.0,
                    "day_session_date": asof, "total_pnl": 20.0,
                }],
            },
            "hk_stocks": {
                "cash_hkd": 100.0,
                "holdings": [{
                    "ticker": "00100", "shares": 10, "avg_cost": 50.0,
                    "current_price": 52.0, "prev_close": 51.0,
                    "day_session_date": asof, "total_pnl": 20.0,
                }],
            },
        },
    }
    if gold_dca is not None:
        pf["gold_dca"] = gold_dca
    return pf


def _seed_data_dir(tmp_path, *, at, overrides=None):
    overrides = overrides or {}
    data_dir = tmp_path / "assets" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    fri_brief = datetime(2026, 12, 11, 0, 47, tzinfo=timezone.utc)
    fri_mtime = fri_brief.timestamp()
    defaults = {
        "macro.json": {
            "generated_at": "2026-12-10T23:20:30+00:00",
            "coverage": {"vix": "ok", "spx": "ok", "dxy": "ok"},
        },
        "sentiment.json": {
            "generated_at": "2026-12-11T11:12:44+00:00",
            "source_status": {"reddit": "ok", "google_news": "ok"},
            "tickers": [{"ticker": "CRCL", "reddit_status": "ok"}],
        },
        "influencer_feed.json": {
            "generated_at": "2026-12-12T06:11:32+00:00",
            "llm_filter_status": "ok",
            "source_status": {"trump": "success", "ark": "success"},
        },
        "us_news_digest.json": {
            "generated_at": "2026-12-11T14:30:00+00:00",
            "source_status": {"CRCL": {"finnhub": "success"}},
        },
        "em_news.json": {
            "generated_at": "2026-12-11T08:46:45+08:00",
            "degraded": [],
        },
    }
    for name in dashboard._FRESHNESS_POLICY:
        if name == "portfolio.json":
            continue
        if name in overrides and overrides[name] is None:
            continue  # explicitly missing
        payload = overrides.get(name, defaults.get(name, {"generated_at": fri_brief.isoformat()}))
        p = data_dir / name
        p.write_text(json.dumps(payload), encoding="utf-8")
        os.utime(p, (fri_mtime, fri_mtime))
    pf_path = tmp_path / "portfolio.json"
    pf_path.write_text("{}", encoding="utf-8")
    os.utime(pf_path, (at.timestamp() - 3600, at.timestamp() - 3600))
    return data_dir


def test_build_status_distinguishes_market_closed_stale_missing_unknown_and_degraded(
    monkeypatch, tmp_path
):
    sunday = datetime(2026, 12, 13, 7, 38, tzinfo=timezone.utc)
    gold_block = {
        "nav_date": "2026-12-11",
        "last_updated": "2026-12-12T15:51:59Z",
        "domestic_gold": {"date": "2026-12-11", "quote_status": "retained"},
        "london": {
            "dca_equiv": {"as_of": "2026-12-10", "stale": True},
            "hist_source": {
                "name": XAU_PRIMARY_SOURCE, "points": 151,
                "as_of": "2026-12-10", "status": "retained",
            },
        },
    }
    portfolio = _minimal_portfolio(gold_dca=gold_block)
    data_dir = _seed_data_dir(tmp_path, at=sunday, overrides={
        "us_news_digest.json": {
            "llm_failure_reason": "minimax_quota_exhausted",
            "generated_at": "2026-12-11T06:17:32+00:00",
            "source_status": {"CRCL": {"finnhub": "success"}},
        },
        "influencer_feed.json": {
            "generated_at": "2026-12-12T06:11:32+00:00",
            "llm_filter_status": "failed",
            "source_status": {"trump": "success", "serenity": "failed"},
        },
        "macro.json": {
            "generated_at": "2026-12-10T23:20:30+00:00",
            "coverage": {"vix": "ok", "skew": "unavailable"},
        },
        "sentiment.json": {
            # Unstamped GHA file -> unknown age.
            "source_status": {"reddit": "ok"},
        },
        "catalysts.json": None,  # missing file
    })
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)
    monkeypatch.setattr(
        "clawock.portfolio.integrity.check",
        lambda document=None: {"ok": True, "error_count": 0, "warn_count": 0, "findings": []},
    )

    bs = dashboard.compute_build_status(portfolio, data_dir, at=sunday)
    by_name = {f["name"]: f for f in bs["files"]}

    assert bs["market_closed"] is True
    assert bs["last_trading_session"] == "2026-12-11"
    # Genuine overdue refresh
    assert by_name["us_news_digest.json"]["health_state"] == "stale"
    assert "us_news_digest.json" in bs["stale_files"]
    assert "MiniMax 额度不足" in by_name["us_news_digest.json"]["status_reason"]
    assert "额度不足" not in by_name["influencer_feed.json"]["status_reason"]
    # Missing file
    assert by_name["catalysts.json"]["health_state"] == "missing"
    assert by_name["catalysts.json"]["present"] is False
    # Unstamped file -> unknown (not silently ok)
    assert by_name["sentiment.json"]["health_state"] == "unknown"
    # Fresh weekend scheduled artifact with no sub-source issues -> market_closed
    assert by_name["benchmark.json"]["health_state"] == "market_closed"
    assert "2026-12-11" in by_name["benchmark.json"]["status_reason"]
    # Sub-source degradation inside fresh files -> degraded
    assert by_name["influencer_feed.json"]["health_state"] == "degraded"
    assert any("LLM 过滤失败" in s for s in by_name["influencer_feed.json"]["subsource_issues"])
    assert any("serenity" in s for s in by_name["influencer_feed.json"]["subsource_issues"])
    assert by_name["macro.json"]["health_state"] == "degraded"
    assert any("skew=unavailable" in s for s in by_name["macro.json"]["subsource_issues"])
    assert by_name["portfolio.json#gold_dca"]["health_state"] == "degraded"
    assert any("2026-12-10" in s for s in by_name["portfolio.json#gold_dca"]["subsource_issues"])
    assert any("Au99.99" in s for s in by_name["portfolio.json#gold_dca"]["subsource_issues"])
    assert set(bs["degraded_files"]) >= {
        "influencer_feed.json", "macro.json", "portfolio.json#gold_dca",
    }


def test_swissquote_spot_backup_keeps_missing_fields_as_none(monkeypatch):
    payload = json.dumps([{
        "topo": {"platform": "SwissquoteLtd", "server": "Live5"},
        "spreadProfilePrices": [
            {"spreadProfile": "premium", "bid": 3728.9, "ask": 3729.6},
            {"spreadProfile": "elite", "bid": 3729.0, "ask": 3729.5},
        ],
        "ts": 1797026400079,  # 2026-12-11T22:00:00.079Z
    }])
    monkeypatch.setattr(gold, "_fetch_london_spot_tencent", lambda: None)
    monkeypatch.setattr(
        gold.subprocess, "run",
        lambda *a, **k: subprocess.CompletedProcess(["curl"], 0, f"{payload}\n200"),
    )

    spot = gold.fetch_london_spot()
    assert spot == {
        "xau_usd": 3729.25,
        "change_pct": None,
        "high": None,
        "low": None,
        "prev_close": None,
        "date": "2026-12-11",
        "source": "swissquote_bbo_xau",
    }


def test_usdcny_falls_back_to_exchangerate_open_and_rejects_non_usd(monkeypatch):
    now_unix = int(datetime.now(timezone.utc).timestamp())
    valid_open = json.dumps({
        "result": "success",
        "base_code": "USD",
        "time_last_update_unix": now_unix - 3600,
        "rates": {"CNY": 6.6956},
    })
    bad_base = json.dumps({
        "result": "success",
        "base_code": "EUR",
        "time_last_update_unix": now_unix - 3600,
        "rates": {"CNY": 7.25},
    })
    assert gold._parse_usdcny_open_api(valid_open) == 6.6956
    assert gold._parse_usdcny_open_api(bad_base) is None

    responses = iter([
        subprocess.CompletedProcess(["curl"], 0, "down\n503"),
        subprocess.CompletedProcess(["curl"], 0, "down\n503"),
        subprocess.CompletedProcess(["curl"], 0, "down\n503"),
        subprocess.CompletedProcess(["curl"], 0, f"{valid_open}\n200"),
    ])
    monkeypatch.setattr(gold.subprocess, "run", lambda *a, **k: next(responses))
    monkeypatch.setattr(gold.time, "sleep", lambda _s: None)

    rate, hist = gold.fetch_usdcny(None)
    assert rate == 6.6956
    assert hist == {}


def test_nav_history_falls_back_from_eastmoney_to_danjuan_and_sina(monkeypatch):
    monkeypatch.setattr(gold, "_fetch_nav_eastmoney", lambda *a, **k: [])
    monkeypatch.setattr(
        gold, "_fetch_nav_danjuan",
        lambda *a, **k: [("2026-01-22", 3.0, 0.1), ("2026-12-11", 2.6505, -2.57)],
    )
    rows, src = gold.fetch_nav_history_with_source("000217", until="2026-01-22")
    assert src == "danjuan_fund_nav"
    assert rows[-1] == ("2026-12-11", 2.6505, -2.57)

    # When Danjuan is short of `until`, fall through to Sina Fund.
    monkeypatch.setattr(gold, "_fetch_nav_danjuan", lambda *a, **k: [("2026-12-11", 2.6505, -2.57)])
    monkeypatch.setattr(
        gold, "_fetch_nav_sina",
        lambda *a, **k: [("2026-01-22", 3.0, None), ("2026-12-11", 2.6505, -11.65)],
    )
    rows2, src2 = gold.fetch_nav_history_with_source("000217", until="2026-01-22")
    assert src2 == "sina_fund_nav"
    assert rows2[0][0] == "2026-01-22"


def test_retained_xau_history_marks_dca_equiv_stale_and_syncs_point_count():
    prior = [("2026-07-01", 3700.0), ("2026-07-02", 3710.0)]
    previous = {
        "hist_series": prior,
        "hist_source": {"name": XAU_PRIMARY_SOURCE, "points": 230},
    }
    hist, eff_src, advisory = gold._select_xau_history(
        [], {"name": "unavailable", "points": 0}, previous, None
    )
    assert len(hist) == 2
    assert eff_src["points"] == 2  # matches retained points, never stale 230
    assert eff_src["status"] == "retained"
    assert eff_src["as_of"] == "2026-07-02"
    assert "2 个参考点" in advisory

    derived = {
        "current_value": 1000.0, "nav": 3.0, "avg_cost": 3.2,
        "breakeven_upside_pct": 6.67,
        "nav_history": [["2026-07-01", 3.0], ["2026-07-02", 3.0]],
    }
    london = gold.compute_london(
        derived,
        {"start_date": "2026-07-01", "daily_amount": 200},
        {"xau_usd": 3729.7, "date": "2026-12-12", "source": "tencent_hf_xau"},
        6.68,
        {"2026-07-01": 6.68, "2026-07-02": 6.68},
        hist,
        hist_source=eff_src,
    )
    assert london["dca_equiv"]["stale"] is True
    assert london["dca_equiv"]["as_of"] == "2026-07-02"
    assert london["spot_source"] == "tencent_hf_xau"


def test_llm_429_retries_past_three_attempts_within_deadline_and_never_sleeps_after_final(monkeypatch):
    sleeps = []
    statuses = [429, 429, 429, 200]
    calls = []

    class R:
        def __init__(self, code):
            self.status_code = code
            self.headers = {}
            self.text = "rate limit"

        def json(self):
            return {"content": [{"type": "text", "text": "recovered"}]}

    class S:
        def post(self, url, **kw):
            calls.append(url)
            return R(statuses.pop(0))

    monkeypatch.setattr(llm, "_SESSION", S())
    monkeypatch.setattr(llm.time, "sleep", lambda s: sleeps.append(s))

    import time
    out = llm._call_provider(
        label="minimax", base_url="https://p.example", api_key="k",
        model="m", messages=[{"role": "user", "content": "hi"}],
        max_tokens=8, timeout=30, temperature=0.5,
        json_response=False, thinking=None, deadline=time.monotonic() + 360,
    )
    assert out == "recovered"
    assert len(calls) == 4
    assert sleeps == [5.0, 15.0, 30.0]

    # Exhausting all 5 attempts must NOT sleep after the 5th attempt.
    sleeps2 = []
    monkeypatch.setattr(llm.time, "sleep", lambda s: sleeps2.append(s))

    class Always429:
        def post(self, url, **kw):
            return R(429)

    monkeypatch.setattr(llm, "_SESSION", Always429())
    with pytest.raises(RuntimeError, match="failed after 5 attempts: 429 rate limit"):
        llm._call_provider(
            label="minimax", base_url="https://p.example", api_key="k",
            model="m", messages=[{"role": "user", "content": "hi"}],
            max_tokens=8, timeout=30, temperature=0.5,
            json_response=False, thinking=None, deadline=time.monotonic() + 360,
        )
    assert len(sleeps2) == 4


def test_gold_surface_is_documented_and_registered():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    coverage = (root / "docs" / "reference" / "data-coverage.md").read_text(encoding="utf-8")
    layers = json.loads((root / "config" / "information-layers.json").read_text(encoding="utf-8"))
    assert "clawock-gold-fetch" in coverage
    assert "Swissquote" in coverage
    assert "Danjuan" in coverage
    market_layer = next(layer for layer in layers["layers"] if layer["id"] == 1)
    gold_entry = next(m for m in market_layer["modules"] if m["command"] == "clawock-gold-fetch")
    assert "Swissquote" in gold_entry["note"]


def test_confirmed_filter_quota_is_distinct_from_generic_failure():
    issues = dashboard._inspect_subsource_issues("influencer_feed.json", {
        "llm_filter_status": "failed", "llm_failure_reason": "minimax_quota_exhausted",
    })
    assert issues == ["LLM 过滤失败（MiniMax 额度不足）"]
