import json
import copy
import io
import subprocess
import threading
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
from clawock.automation import cron_heartbeat  # noqa: E402
from clawock.harness import intraday_delta as gate  # noqa: E402
from clawock.evidence import live_sources  # noqa: E402
from clawock.harness import intraday_preflight as preflight  # noqa: E402

COLLECT = preflight.intraday_information.collect



def _card_section(card, header):
    """Rows under one bold header of the sectioned card (chat_card)."""
    lines = card.splitlines()
    if header not in lines:
        return []
    rows = []
    for line in lines[lines.index(header) + 1:]:
        if not line.startswith('- '):
            break
        rows.append(line)
    return rows

def _portfolio(path):
    path.write_text(json.dumps({
        "portfolios": {
            "us_stocks": {"holdings": [
                {"ticker": "LOSS", "shares": 1, "cost_basis": 100},
                {"ticker": "OK", "shares": 1, "cost_basis": 100},
            ]},
            "hk_stocks": {"holdings": []},
        }
    }))


def test_normalized_breaches_change_only_at_material_buckets():
    holdings = [
        {"ticker": "LOSS", "cost_basis": 100},
        {"ticker": "MOVE", "cost_basis": 100},
    ]
    rows = gate.normalized_breaches(holdings, {
        "LOSS": {"price": 81.5, "pct_1d": -2.9},
        "MOVE": {"price": 100, "pct_1d": 5.1},
    })

    assert rows == [
        {"ticker": "LOSS", "kind": "pnl", "level": "hard_stop"},
        {
            "ticker": "MOVE", "kind": "move", "level": "high",
            "direction": "up",
        },
    ]


def test_snapshot_has_prices_condition_hash_and_exact_slot(monkeypatch, tmp_path):
    _portfolio(tmp_path / "portfolio.json")
    monkeypatch.setattr(gate, "WS", tmp_path)
    monkeypatch.setattr(gate, "PORTFOLIO", tmp_path / "portfolio.json")
    at = datetime(2026, 7, 24, 22, 34, tzinfo=ZoneInfo("Asia/Hong_Kong"))

    snap = gate.snapshot(
        "us",
        at=at,
        fetcher=lambda _requests, **_kwargs: {
            "LOSS": {"price": 81, "pct_1d": -4},
            "OK": {"price": 101, "pct_1d": 1},
        },
    )

    assert snap["slot"] == "2026-07-24T22:30:00+08:00"
    assert snap["quote_coverage"] == {"priced": 2, "active": 2}
    assert snap["error"] is None
    assert len(snap["condition_hash"]) == 64
    assert any(
        row["ticker"] == "LOSS" and row["level"] == "hard_stop"
        for row in snap["conditions"]["breaches"]
    )


def test_the_us_snapshot_judges_closure_on_the_us_session_date(monkeypatch, tmp_path):
    """#1927: closure was read off the HKT date, so HKT Saturday 02:00 (US
    Friday, trading) read 周末休市 and HKT Monday 02:00 (US Sunday) read open."""
    _portfolio(tmp_path / "portfolio.json")
    monkeypatch.setattr(gate, "WS", tmp_path)
    monkeypatch.setattr(gate, "PORTFOLIO", tmp_path / "portfolio.json")
    hkt = ZoneInfo("Asia/Hong_Kong")

    friday = gate.snapshot("us", at=datetime(2026, 8, 15, 2, 0, tzinfo=hkt),
                           fetcher=lambda _requests, **_kwargs: {})
    sunday = gate.snapshot("us", at=datetime(2026, 8, 17, 2, 0, tzinfo=hkt),
                           fetcher=lambda _requests, **_kwargs: {})

    assert friday["market_closed"] is False and friday["session"] == "us:2026-08-14"
    assert sunday["closed_reason"] == "周末休市" and sunday["session"] == "us:2026-08-16"


def test_no_change_heartbeat_is_terminal(monkeypatch, tmp_path):
    monkeypatch.setattr(cron_heartbeat, "LOCAL_PATH", tmp_path / "local.json")
    monkeypatch.setattr(cron_heartbeat, "PUBLIC_PATH", tmp_path / "public.json")
    event = gate.record_gate(
        "hk", "no_change", "2026-07-24T10:30:00+08:00",
        "unchanged", "abc",
    )

    assert event["state"] == "no_change"
    assert event["reasoning_invoked"] is False
    assert event["should_alert"] is False


def test_the_gate_is_no_longer_wired_in_front_of_the_cron():
    """Kept as a read-only diagnostic, removed as a pre-model gate (2026-07-27).

    `clawock-intraday-delta --market hk` still prints the
    current breach/price state, which is useful by hand. What is gone is its
    power to suppress a slot: no tracked trigger sources, and no job pinned to
    them. If this ever comes back, it comes back through the contract, not by
    someone editing a live cron.
    """
    assert not (ROOT / "config" / "cron-triggers").exists()
    contract = json.loads((ROOT / "config" / "cron-schedules.json").read_text())
    assert "trigger" not in contract["payload_profiles"]["intraday"]


def test_semantic_delta_ignores_small_quote_churn_but_sees_real_state_changes():
    previous = {
        "session": "us:2026-08-13",
        "breaches": [{"ticker": "SPCH", "kind": "move", "level": "high",
                      "direction": "down"}],
        "setups": [], "plans": [], "primary_events": {},
        "primary_source_health": {"degraded": ["RKLB"], "partial": []},
    }
    current = json.loads(json.dumps(previous))

    quiet = gate.compare_semantic_states(current, previous)
    assert quiet["changed"] is False

    current["primary_events"]["filing-1"] = {
        "issuer": "RKLB", "disposition": "reject", "blockers": ["adverse"]
    }
    changed = gate.compare_semantic_states(current, previous)
    assert changed["changed"] is True
    assert changed["changed_event_ids"] == ["filing-1"]
    assert "primary_events" in changed["components"]


def test_delivery_state_advances_only_when_postflight_persists_it(tmp_path):
    ctx = {
        "market": "hk", "semantic_state": {"session": "hk:2026-08-14"},
        "heartbeat": {"slot": "2026-08-14T10:00:00+08:00"},
    }
    path = gate.delivered_state_path(tmp_path, "hk")

    assert gate.load_delivered_state(tmp_path, "hk") == {}
    gate.persist_delivered_state(tmp_path, ctx)

    assert path.exists()
    assert gate.load_delivered_state(tmp_path, "hk")["state"] == ctx["semantic_state"]


def test_material_move_buckets_ignore_churn_but_surface_real_repricing():
    def state(move):
        return gate.semantic_state(
            "us", "2026-08-13", signals_detail=[],
            anomalies=[{"ticker": "SPCH", "move_pct": move}], setups={},
            plans={}, active_information={},
        )

    assert gate.compare_semantic_states(state(18.8), state(18.5))["changed"] is False
    assert gate.compare_semantic_states(state(8.1), state(7.8))["changed"] is True
    assert gate.compare_semantic_states(state(23.3), state(11.6))["changed"] is True


def test_us_session_does_not_reset_at_hong_kong_midnight():
    before = datetime(2026, 8, 13, 23, 30, tzinfo=ZoneInfo("Asia/Hong_Kong"))
    after = datetime(2026, 8, 14, 0, 30, tzinfo=ZoneInfo("Asia/Hong_Kong"))

    assert gate.market_session_date("us", before) == "2026-08-13"
    assert gate.market_session_date("us", after) == "2026-08-13"
    assert gate.market_session_date("hk", after) == "2026-08-14"


def test_naive_session_time_is_explicitly_interpreted_as_hong_kong():
    naive = datetime(2026, 8, 14, 0, 30)

    assert gate.market_session_date("us", naive) == "2026-08-13"
    assert gate.market_session_date("hk", naive) == "2026-08-14"


def test_hk_us_and_overnight_first_change_quiet_and_degraded_slots():
    for market, first_at, later_at in (
        ('hk', datetime(2026, 9, 24, 10, 3, tzinfo=ZoneInfo('Asia/Hong_Kong')),
         datetime(2026, 9, 24, 10, 33, tzinfo=ZoneInfo('Asia/Hong_Kong'))),
        ('us', datetime(2026, 9, 24, 22, 3, tzinfo=ZoneInfo('Asia/Hong_Kong')),
         datetime(2026, 9, 25, 0, 33, tzinfo=ZoneInfo('Asia/Hong_Kong'))),
    ):
        session = gate.market_session_date(market, first_at)
        assert gate.market_session_date(market, later_at) == session
        current = {'session': f'{market}:{session}', 'breaches': [],
                   'soft_candidates_seen': [], 'strategy_policies': {},
                   'strategy_conflicts': []}
        assert gate.compare_semantic_states(current, {})['changed']
        unchanged = gate.compare_semantic_states(current, current)
        assert not unchanged['changed']
        healthy = {'semantic_unchanged': True, 'always_full': False,
                   'quote_coverage': {'active': 2, 'refreshed': 2,
                                      'unrefreshed': []}}
        assert preflight.can_silence(healthy)
        assert not preflight.can_silence({**healthy,
            'quote_coverage': {'active': 0, 'refreshed': 0,
                               'unrefreshed': []}})
        candidate = {**current, 'soft_candidates_seen': [
            {'ticker': 'EDGE', 'kind': 'soft_move', 'band': '1.5-2.5'}]}
        assert gate.compare_semantic_states(candidate, current)['changed']
        soft_review = {**healthy, 'semantic_unchanged': False,
                       'semantic_delta': {'components': ['soft_candidates_seen']}}
        assert preflight.can_silence(soft_review, allow_soft_review=True)
        assert not preflight.can_silence(soft_review)
        assert not preflight.can_silence({**soft_review,
            'quote_coverage': {'active': 2, 'refreshed': 1,
                               'unrefreshed': ['EDGE']}}, allow_soft_review=True)
        assert not preflight.can_silence({**healthy,
            'quote_coverage': {'active': 2, 'refreshed': 1,
                               'unrefreshed': ['EDGE']}})
        assert not preflight.can_silence({**healthy,
            'active_information_candidates': {'degraded_issuers': ['EDGE']}})


def _wire_preflight(monkeypatch, tmp_path, *, healthy=False):
    """Run the real main while replacing unrelated network/analysis producers."""
    now = datetime(2026, 8, 14, 1, 33, tzinfo=ZoneInfo("Asia/Hong_Kong"))
    (tmp_path / 'assets/data').mkdir(parents=True)
    (tmp_path / 'config').mkdir(exist_ok=True)
    (tmp_path / 'config/intraday-delivery.json').write_text('{"always_full": false}')
    (tmp_path / 'assets/data/t0_setups.json').write_text('{"rows": {}}')
    signals = [{"ticker": "RKLX", "level": "STOP", "line": "STOP RKLX"}]
    setups = {"rows": [{
        "label": "SPCH", "setup_id": "confirmed_breakout",
        "holdings": ["SPCH"], "entry_price": 7.2,
        "invalidation_price": 6.8,
    }]}
    active = {
        "collection": {"cache_hit": False},
        "candidates": [{
            "event_id": "filing-1", "issuer": "CRCL",
            "disposition": "wait", "category": "results",
            "direction": "unknown", "detail": "8-K awaiting detail",
        }],
        "degraded_issuers": ["BAD"],
        "partially_degraded_issuers": ["CRCL"],
    }
    if healthy:
        (tmp_path / 'memory').mkdir(exist_ok=True)
        (tmp_path / 'memory/risk_breaches.json').write_text('{"schema_version": 1, "records": []}')
        active['degraded_issuers'] = []
        active['partially_degraded_issuers'] = []
    block = "🇺🇸 美股盯盘 | 08/13 13:33 ET\n| SPCH | 10 | 6 | 7 | +1% | +2% | +3 |"

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(preflight, "WS", tmp_path)
    monkeypatch.setattr(preflight.intraday_policy, "load", lambda *_a: {})
    monkeypatch.setattr(preflight.quant_signals, "universe_details", lambda: [])
    monkeypatch.setattr(preflight, "TMP", tmp_path / "memory" / ".tmp")
    monkeypatch.setattr(preflight, "datetime", FixedDateTime)
    monkeypatch.setattr(preflight.trading_calendar, "closed_reason", lambda *_a, **_k: None)
    monkeypatch.setattr(
        preflight.cron_heartbeat, "record",
        lambda *_a, **_k: {"job": "US intraday", "slot": now.isoformat()},
    )
    monkeypatch.setattr(preflight, "run_analyze", lambda _m: (0, block, ""))
    monkeypatch.setattr(preflight, "parse_signals", lambda _s: (
        {"alert": 0, "watch": 0, "stop": 1, "trim": 0}, signals,
    ))
    monkeypatch.setattr(preflight, "parse_anomalies", lambda _s: [])
    monkeypatch.setattr(
        preflight.subprocess, "run",
        lambda *_a, **_k: subprocess.CompletedProcess([], 0),
    )
    monkeypatch.setattr(preflight.active_information, "scan_workspace", lambda *_a, **_k: active)
    monkeypatch.setattr(preflight.research_surface, "movers_thesis_context", lambda *_a: {})
    monkeypatch.setattr(preflight.mover_news, "probe", lambda *_a, **_k: {})
    monkeypatch.setattr(
        preflight.plan_surface, "open_decisions_context", lambda **_k: {"open": []},
    )
    monkeypatch.setattr(preflight.known_catalysts, "for_movers", lambda *_a, **_k: {})
    monkeypatch.setattr(preflight, "collect_provisional_setups", lambda _m: setups)
    monkeypatch.setattr(
        preflight, "collect_early_trend_candidates", lambda _m: {"rows": []})
    # #611: the radar and reinvest collectors run the real universe + Tencent
    # fetches when left unpatched, so the suite depended on the live market
    # (radar empty today, full_delta tomorrow) and the network. Both are pure
    # producers here: empty radar rows, identity pass-through for the plan ctx.
    monkeypatch.setattr(
        preflight, "collect_opportunity_radar", lambda _m: {"rows": []})
    monkeypatch.setattr(
        preflight, "attach_reinvest_candidates",
        lambda ctx, radar, signals_detail=None: ctx)
    monkeypatch.setattr(preflight, "quote_coverage", lambda *_a, **_k: {
        "refreshed": 1, "active": 1, "unrefreshed": [],
    })
    monkeypatch.setattr(preflight, "collect_peers", lambda _m: {})
    # The information lane reads workspace files and one 7x24 fetch; a healthy
    # read here, its degraded path has its own test.
    monkeypatch.setattr(preflight.anomaly_search, "search_anomalies",
                        lambda *_a, **_k: {})
    monkeypatch.setattr(preflight.intraday_information, "collect",
                        lambda *_a, **_k: {"summary": {}, "full": {}, "degraded": []})
    # Tier 2 fetches live feeds; never from a test.
    monkeypatch.setattr(preflight.intraday_information, "collect_live",
                        lambda *_a, **_k: {"sources": {}, "tickers": {}, "flashes": [],
                                           "requests": [], "raw": {}, "degraded": []})
    current = gate.semantic_state(
        "us", "2026-08-13", signals_detail=signals, anomalies=[],
        setups=setups, plans={"open": []}, active_information=active,
    )
    current['strategy_policies'] = {}
    current['strategy_conflicts'] = []
    current['soft_candidates_seen'] = []

    def run(previous):
        path = gate.delivered_state_path(tmp_path, "us")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"state": previous}))
        with redirect_stdout(io.StringIO()):
            assert preflight._collect(["--market", "us"]) == 0
        return json.loads((preflight.TMP / "intraday-context-us-latest.json").read_text())

    return current, run


def test_intraday_preflight_publishes_plan_context(monkeypatch, tmp_path):
    current, run = _wire_preflight(monkeypatch, tmp_path, healthy=True)
    monkeypatch.setattr(
        preflight.plan_surface, "open_decisions_context",
        lambda **kwargs: {"plan_date": "2026-08-13", "open": [{"ticker": "SPCH"}],
                          "carried_over": 0, "_leg": kwargs["leg"]},
    )
    ctx = run(current)
    assert ctx["plan_context"]["open"][0]["ticker"] == "SPCH"
    assert ctx["plan_context"]["_leg"] == "US"


def test_preflight_main_selects_receipt_for_equal_delivered_state(
    monkeypatch, tmp_path
):
    current, run = _wire_preflight(monkeypatch, tmp_path, healthy=True)
    current["strategy_policies"] = {}

    ctx = run(current)

    assert ctx["delivery_mode"] == "no_change"
    assert "本轮无新的加仓/减仓条件" in ctx["raw_wechat_block"]
    assert "一级源降级：BAD" not in ctx["raw_wechat_block"]


def test_network_lanes_wait_side_by_side_and_land_where_they_did(
    monkeypatch, tmp_path
):
    # Issuer filings and the peer scan each only need the analyzer's output;
    # serially their waits added up after the analyzer (~7 s + ~3 s a slot).
    # The barrier opens only if both are in flight at once, and each result
    # still reaches the context through its original field.
    _current, run = _wire_preflight(monkeypatch, tmp_path, healthy=True)
    together = threading.Barrier(2, timeout=5)
    scan = preflight.active_information.scan_workspace

    def _scan(*a, **k):
        together.wait()
        return scan(*a, **k)

    def _peers(_m):
        together.wait()
        return {"SPCH": {"theme": "space"}}
    monkeypatch.setattr(preflight.active_information, "scan_workspace", _scan)
    monkeypatch.setattr(preflight, "collect_peers", _peers)

    ctx = run(None)

    assert ctx["peer_scan"] == {"SPCH": {"theme": "space"}}
    assert ctx["active_information_candidates"]["candidates"][0]["event_id"] == "filing-1"


def test_the_live_information_lane_waits_alongside_the_analyzer_and_states_its_gaps(
    monkeypatch, tmp_path
):
    """Contract §6 tier 2: the live feeds need only the book, so they are in
    flight while the analyzer runs (the barrier opens only if both are), and a
    source that did not answer is on the ⛔ line while what did answer reaches
    the model's `information.live`."""
    current, _ = _wire_preflight(monkeypatch, tmp_path, healthy=True)
    together = threading.Barrier(2, timeout=5)
    analyze = preflight.run_analyze
    monkeypatch.setattr(preflight, "run_analyze",
                        lambda m: (together.wait(), analyze(m))[1])
    published = datetime(2026, 8, 14, 1, 3, tzinfo=ZoneInfo("Asia/Hong_Kong"))  # 13:03 ET
    now = datetime(2026, 8, 14, 1, 33, tzinfo=ZoneInfo("Asia/Hong_Kong"))

    def _yahoo(_symbol):
        raise TimeoutError("read timed out")
    live = live_sources.collect(
        "us", ["SPCH"], targets=lambda _t: {"kind": "look_through", "issuer": "SPCX"},
        names={}, now=now, sources=("google_news", "yahoo_rss", "em_724"),
        fetchers={"google_news": lambda _q, _l: [
            {"title": "SpaceX wins contract", "published_at": published.isoformat(),
             "publisher": "Reuters"}], "yahoo_rss": _yahoo, "em_724": lambda: []})

    def _live(*_a, **_k):
        together.wait()
        return live
    monkeypatch.setattr(preflight.intraday_information, "collect_live", _live)
    monkeypatch.setattr(preflight.intraday_information, "collect", COLLECT)
    path = gate.delivered_state_path(tmp_path, "us")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"state": copy.deepcopy(current)}))
    out = io.StringIO()
    with redirect_stdout(out):
        assert preflight._collect(["--market", "us", "--judgment-packet"]) == 0
    packet = json.loads(out.getvalue())

    banner = [line for line in packet["raw_wechat_block"].splitlines()
              if line.startswith("⛔ 资讯缺口：")]
    assert banner and "Yahoo财经" in banner[0] and banner[0].endswith("未取到（不是无消息）")
    # The exception class is for the audit trail, not for the reader (#2805).
    assert "TimeoutError" not in packet["raw_wechat_block"]
    stored = json.loads((preflight.TMP / "intraday-context-us-latest.json").read_text())
    assert "Yahoo财经（TimeoutError）" in stored["information_full"]["degraded"]
    rows = packet["information"]["live"]["SPCH"]
    assert rows[0]["title"] == "SpaceX wins contract"
    assert rows[0]["cite"].endswith("（Google新闻·Reuters，08-14 01:03 HKT 发布，盘中实时）")
    assert packet["information"]["sources"]["yahoo_rss"]["status"] == "failed"


def test_a_failing_filing_lane_still_degrades_in_place(monkeypatch, tmp_path):
    _current, run = _wire_preflight(monkeypatch, tmp_path, healthy=True)

    def _boom(*_a, **_k):
        raise TimeoutError("sec down")
    monkeypatch.setattr(preflight.active_information, "scan_workspace", _boom)

    ctx = run(None)

    assert ctx["active_information_candidates"]["error"] == "TimeoutError: sec down"


def test_first_slot_with_no_delivered_state_is_a_full_card(monkeypatch, tmp_path):
    _current, run = _wire_preflight(monkeypatch, tmp_path)
    ctx = run(None)
    assert ctx['delivery_mode'] == 'full_delta'
    assert _card_section(ctx['raw_wechat_block'], '**本档变化**')[0] == '- 本交易日首档'


def test_preflight_main_selects_full_delta_and_preserves_primary_context(
    monkeypatch, tmp_path
):
    current, run = _wire_preflight(monkeypatch, tmp_path)
    previous = copy.deepcopy(current)
    previous["setups"] = []

    ctx = run(previous)

    assert ctx["delivery_mode"] == "full_delta"
    assert ctx["semantic_delta"]["components"] == ["setups"]
    # Information already delivered (`↳ 仍有效`) is not this slot's change;
    # the model still has it whole.
    assert "仍有效" not in ctx["raw_wechat_block"]
    assert "CRCL" in json.dumps(ctx["active_information_candidates"], ensure_ascii=False)
    assert "8-K awaiting detail" not in ctx["raw_wechat_block"]
    assert "一级源降级：BAD" in ctx["raw_wechat_block"]
    # The mirror list equals the last delivered card's: nothing printed.
    assert "名单未变" not in ctx["raw_wechat_block"]
    assert "△ SEC直连降级" not in ctx["raw_wechat_block"]


def test_the_sec_mirror_line_prints_only_when_its_list_changes(monkeypatch, tmp_path):
    """kcn 2026-09-25: the △ line was on 9 of 11 US sessions, 2–6 slots a day.
    A changed list (or the session's first slot) prints it whole."""
    current, run = _wire_preflight(monkeypatch, tmp_path)
    previous = copy.deepcopy(current)
    previous["primary_source_health"]["partial"] = []
    ctx = run(previous)
    assert "△ SEC直连降级、镜像已检查：CRCL" in ctx["raw_wechat_block"].splitlines()
    assert "名单未变" not in ctx["raw_wechat_block"]
    other_day = copy.deepcopy(current)
    other_day["session"] = "us:2026-08-12"
    assert "△ SEC直连降级、镜像已检查：CRCL" in run(other_day)["raw_wechat_block"]


def test_preflight_main_expands_a_changed_primary_event(monkeypatch, tmp_path):
    current, run = _wire_preflight(monkeypatch, tmp_path)
    previous = copy.deepcopy(current)
    previous["primary_events"] = {}

    ctx = run(previous)

    assert ctx["delivery_mode"] == "full_delta"
    assert ctx["semantic_delta"]["changed_event_ids"] == ["filing-1"]
    assert "8-K awaiting detail" in ctx["raw_wechat_block"]


def test_preflight_main_selects_full_delta_for_risk_change(monkeypatch, tmp_path):
    current, run = _wire_preflight(monkeypatch, tmp_path)
    previous = copy.deepcopy(current)
    previous["breaches"] = []

    ctx = run(previous)

    assert ctx["delivery_mode"] == "full_delta"
    assert ctx["semantic_delta"]["components"] == ["breaches"]


def test_a_breach_flicker_back_to_a_state_seen_this_session_stays_quiet(
    monkeypatch, tmp_path
):
    """2026-09-25 HK: 07226 sat at -5% and flipped STOP/WATCH and medium/high
    every slot, and each flip sent the same full card again."""
    current, run = _wire_preflight(monkeypatch, tmp_path, healthy=True)
    watch = {"ticker": "RKLX", "kind": "signal", "level": "WATCH"}
    previous = copy.deepcopy(current)
    previous["breaches"] = [watch]  # last slot: WATCH
    previous["breaches_seen"] = [*current["breaches"], watch]  # STOP seen at 10:03

    ctx = run(previous)

    assert ctx["delivery_mode"] == "no_change"
    assert watch in ctx["semantic_state"]["breaches_seen"]
    assert ctx["semantic_state"]["breaches"] == current["breaches"]


def test_a_breach_first_seen_this_session_still_sends_a_full_card(
    monkeypatch, tmp_path
):
    current, run = _wire_preflight(monkeypatch, tmp_path, healthy=True)
    previous = copy.deepcopy(current)
    previous["breaches"] = []
    previous["breaches_seen"] = [{"ticker": "RKLX", "kind": "signal", "level": "WATCH"}]

    ctx = run(previous)

    assert ctx["delivery_mode"] == "full_delta"
    assert ctx["semantic_delta"]["components"] == ["breaches"]
    card = ctx["raw_wechat_block"]
    assert any("RKLX" in row for row in _card_section(card, "**待你处理**")
               + _card_section(card, "**本档变化**"))


def test_setup_sub_state_churn_is_not_a_delta():
    """#610: opportunity/early_trend sub-states flip on raw quote churn around
    a threshold (close vs prior, zscore20 vs 2.0). The gate compares the lane
    identity, not the churny sub-state; row appearance/disappearance still
    counts, and non-lane setup ids keep their full identity.

    #645: early_trend:exploration_ready is NOT quote churn — it is driven by
    primary_ids / the information layer, and its unlock jump must stay a delta.
    Only the churny sub-states collapse to the lane identity."""
    base = dict(market="hk", session_date="2026-08-14",
                signals_detail=[], anomalies=[], plans={"open": []},
                active_information={})
    row = {"label": "00100", "holdings": ["00100"]}

    s_breakout = gate.semantic_state(
        **base, setups={"rows": [{**row, "setup_id": "opportunity:breakout"}]})
    s_wait = gate.semantic_state(
        **base, setups={"rows": [{**row, "setup_id": "opportunity:wait_rebreak"}]})
    s_early = gate.semantic_state(
        **base, setups={"rows": [{**row, "setup_id": "early_trend:wait_information"}]})
    s_early_pullback = gate.semantic_state(
        **base, setups={"rows": [{**row, "setup_id":
                                  "early_trend:wait_pullback_rebreak"}]})
    s_early_ready = gate.semantic_state(
        **base, setups={"rows": [{**row, "setup_id":
                                  "early_trend:exploration_ready"}]})

    # quote-churn sub-states within a lane collapse to the lane identity
    assert s_breakout["setups"] == s_wait["setups"]
    assert s_early["setups"] == s_early_pullback["setups"]
    assert gate.compare_semantic_states(s_breakout, s_wait)["changed"] is False
    assert gate.compare_semantic_states(
        s_early, s_early_pullback)["changed"] is False

    # #645: the wait_information→exploration_ready unlock (and its loss) is a
    # decision-relevant delta, not churn to be folded away.
    assert s_early["setups"] != s_early_ready["setups"]
    assert gate.compare_semantic_states(s_early, s_early_ready)["changed"] is True
    assert gate.compare_semantic_states(
        s_early_ready, s_early_pullback)["changed"] is True

    # appearance/disappearance is a real delta
    s_none = gate.semantic_state(**base, setups={"rows": []})
    assert s_none["setups"] != s_breakout["setups"]
    assert "setups" in gate.compare_semantic_states(s_breakout, s_none)["components"]

    # non-lane setup ids keep their full identity (e.g. provisional entry rules)
    s_conf = gate.semantic_state(
        **base, setups={"rows": [{**row, "setup_id": "confirmed_breakout"}]})
    assert s_conf["setups"][0]["setup_id"] == "confirmed_breakout"
    assert gate.compare_semantic_states(s_breakout, s_conf)["changed"] is True


def test_preflight_main_never_rewrites_the_analyzer_table(monkeypatch, tmp_path):
    """Layout contract, through the real main(): marks and header lines sit
    around the analyzer's table, never inside it (kcn 2026-09-25)."""
    current, run = _wire_preflight(monkeypatch, tmp_path)
    table = ['| 代码  |    股 |   成本 |   现价 |   今日 |    浮% |     浮$ |',
             '|:------|------:|-------:|-------:|-------:|-------:|--------:|',
             '| SPCH  |    10 |   6.00 |   7.00 |  -4.1% | +16.7% |     +10 |',
             '| RKLX  |    10 |  49.69 |  18.17 |  +3.6% | -63.4% |    -315 |']
    block = '\n'.join(['🇺🇸 美股盯盘 | 08/13 13:33 ET', '', '📊 市值 $3,386', '', *table,
                       '', '⚠️ 信号', '  ▼ STOP-LOSS RKLX | 今日+3.6% 浮-63.4%', '',
                       '📉 亏损持仓 1/2'])
    monkeypatch.setattr(preflight, "run_analyze", lambda _m: (0, block, ""))
    monkeypatch.setattr(preflight, "parse_anomalies", lambda _s: [
        {"ticker": "SPCH", "move_pct": -4.1, "severity": "medium"}])
    monkeypatch.setattr(preflight, "quote_coverage", lambda *_a, **_k: {
        "refreshed": 1, "active": 2, "unrefreshed": ["RKLX"]})
    previous = copy.deepcopy(current)
    ctx = run(previous)

    lines = ctx["raw_wechat_block"].splitlines()
    start = lines.index(table[0])
    assert lines[start:start + len(table)] == table
    # The new mover is this slot's change; the unverified one is said once, in ⛔.
    assert start + len(table) <= lines.index("**本档变化**")
    assert any(row.startswith("| SPCH |") for row in lines[lines.index("**本档变化**"):])
    assert [line for line in lines if "行情未证实" in line] == [
        "⛔ 数据降级：RKLX 行情未证实（沿用上一笔）"]
    # The same kinds reach postflight, which bolds the `new` rows for WeChat.
    assert ctx["card_marks"] == {"new": ["SPCH"], "stale": ["RKLX"]}
    # Postflight quotes data health after the judgment.
    assert lines[0].startswith("**🇺🇸")
    assert lines.index("⛔ 数据降级：RKLX 行情未证实（沿用上一笔）") > lines.index("**本档变化**")
    # The model keeps the analyzer's output whole, whatever the card folds.
    assert ctx["analyzer_block"] == block

    # The next slot with the same gap says since when, not the same line again;
    # the table is still untouched.
    again = run(copy.deepcopy(current))["raw_wechat_block"].splitlines()
    assert "⛔ 数据降级：RKLX 行情未证实（沿用上一笔，自 01:33 起）" in again
    assert again[again.index(table[0]):again.index(table[0]) + len(table)] == table


def test_incomplete_strategy_evidence_sits_on_its_holding_not_the_banner(
    monkeypatch, tmp_path
):
    """kcn 2026-09-25 preview: evidence that only concerns SPCH goes on SPCH's
    add-side row; block 4 keeps a bare pointer so the slot is still marked
    degraded (never silent)."""
    current, run = _wire_preflight(monkeypatch, tmp_path, healthy=True)

    def escalations(*_a, errors=None, checks=None, **_k):
        errors.append("SPCH: quote not freshly verified")
        checks.append({"holding": "SPCH", "ticker": "SPCH", "status": "unavailable"})
        return []

    monkeypatch.setattr(preflight.intraday_policy, "escalations", escalations)
    ctx = run(copy.deepcopy(current))

    lines = ctx["raw_wechat_block"].splitlines()
    assert "⛔ 数据降级：SPCH 策略升级证据未取全（原因见 加仓侧）" in lines
    assert ("- SPCH 观望：策略升级证据未取全（行情未证实刷新）→ 本档不给尺寸"
            in _card_section(ctx["raw_wechat_block"], "**加仓侧**"))
    assert ctx["delivery_mode"] == "full_delta"
    assert ctx["policy_evidence_errors"] == ["SPCH: quote not freshly verified"]


def test_with_the_live_config_an_unchanged_healthy_slot_still_sends_honestly(
    monkeypatch, tmp_path
):
    """kcn 2026-09-25: no silent slots. Reads the repository's own
    config/intraday-delivery.json, so turning always_full off turns this red;
    the silence path itself stays covered by the tests that force it off."""
    import shutil
    current, run = _wire_preflight(monkeypatch, tmp_path, healthy=True)
    (tmp_path / 'config').mkdir(exist_ok=True)
    shutil.copy(ROOT / 'config' / 'intraday-delivery.json',
                tmp_path / 'config' / 'intraday-delivery.json')
    ctx = run(copy.deepcopy(current))

    assert ctx["semantic_unchanged"] is True
    assert ctx["delivery_mode"] == "full_delta"
    assert _card_section(ctx["raw_wechat_block"], "**本档变化**") == ["- 本档无新变化"]
    # The same slot with the switch off is the audited silence it was.
    (tmp_path / 'config' / 'intraday-delivery.json').write_text('{"always_full": false}')
    assert run(copy.deepcopy(current))["delivery_mode"] == "no_change"


def test_the_model_packet_keeps_reason_lines_the_card_folded(monkeypatch, tmp_path):
    """Regression (#1862 → #1863): folding a signal already delivered today
    also removed its reason lines, and the only copy was the card — the model
    lost '价格高于MA20 +25.7%'. Read what the model is actually handed (the
    printed `--judgment-packet`), not the file on disk."""
    current, _ = _wire_preflight(monkeypatch, tmp_path)
    block = '\n'.join(['🇺🇸 美股盯盘 | 08/13 13:33 ET', '',
                       '| SPCH | 10 | 6 | 7 | +1% | +2% | +3 |', '',
                       '⚠️ 信号', '  ▼ STOP-LOSS RKLX | 今日+10.9% 浮-60.8%',
                       '     · 价格高于MA20 +25.7%', '', '📉 亏损持仓 1/2'])
    monkeypatch.setattr(preflight, "run_analyze", lambda _m: (0, block, ""))
    previous = copy.deepcopy(current)
    previous["breaches_seen"] = [{"ticker": "RKLX", "kind": "signal", "level": "STOP"}]
    path = gate.delivered_state_path(tmp_path, "us")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"state": previous}))
    out = io.StringIO()
    with redirect_stdout(out):
        assert preflight._collect(["--market", "us", "--judgment-packet"]) == 0
    packet = json.loads(out.getvalue())

    assert '- 仍在止损线下：**RKLX**' in packet["raw_wechat_block"]
    assert '价格高于MA20 +25.7%' not in packet["raw_wechat_block"]
    assert '价格高于MA20 +25.7%' in packet["analyzer_block"]


def test_preflight_prints_the_add_side_read_it_hands_the_model(monkeypatch, tmp_path):
    """Through the real main(): a mover produces an add-side row, and the card
    carries the same ticker and verdict the model's `add_side_reads` has."""
    current, run = _wire_preflight(monkeypatch, tmp_path)
    monkeypatch.setattr(preflight, "parse_anomalies", lambda _s: [
        {"ticker": "SPCH", "move_pct": -4.1, "severity": "medium"}])
    ctx = run(copy.deepcopy(current))

    rows = ctx["add_side_reads"]["rows"]
    assert [row["ticker"] for row in rows] == ["SPCH"]
    shown = _card_section(ctx["raw_wechat_block"], "**加仓侧**")
    word = preflight.ADD_SIDE_WORDS[rows[0]["verdict"]]
    assert len(shown) == 1
    assert shown[0].startswith(f"- SPCH {word}：")
    # Historical research stays in the context, off the card (kcn 2026-10-19).
    assert "策略研究" not in ctx["raw_wechat_block"]
    assert ctx["intraday_research"]["live_permission"] is False


def test_a_degraded_information_source_is_on_the_card_and_the_lane_in_the_packet(
    monkeypatch, tmp_path
):
    """Contract §6: a source that could not be read is a ⛔ line (not fetched is
    not "no news"), and never lets a slot pass as healthy; the summary is core,
    the whole lane is a reference entry."""
    current, _ = _wire_preflight(monkeypatch, tmp_path, healthy=True)
    monkeypatch.setattr(preflight.intraday_information, "collect", lambda *_a, **_k: {
        "summary": {"sources": {"em_724_live": {"status": "empty_or_failed"}}},
        "full": {"tickers": {}}, "degraded": ["东财7×24（empty_or_failed）"]})
    path = gate.delivered_state_path(tmp_path, "us")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"state": copy.deepcopy(current)}))
    out = io.StringIO()
    with redirect_stdout(out):
        assert preflight._collect(["--market", "us", "--judgment-packet"]) == 0
    packet = json.loads(out.getvalue())
    assert "⛔ 资讯缺口：东财7×24 未取到（不是无消息）" in \
        packet["raw_wechat_block"].splitlines()
    assert packet["delivery_mode"] == "full_delta"
    assert "information" in packet and "information_full" not in packet
    assert "information_full" in {ref["name"] for ref in packet["index"]["references"]}


def test_a_search_that_did_not_answer_is_on_the_card(monkeypatch, tmp_path):
    current, _ = _wire_preflight(monkeypatch, tmp_path)
    monkeypatch.setattr(preflight, "parse_anomalies", lambda _s: [
        {"ticker": "SPCH", "move_pct": -4.1, "severity": "medium"}])
    monkeypatch.setattr(preflight.anomaly_search, "search_anomalies", lambda *_a, **_k: {
        "SPCH": {"status": "unavailable", "items": [], "reason": "budget exhausted"}})
    path = gate.delivered_state_path(tmp_path, "us")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"state": copy.deepcopy(current)}))
    out = io.StringIO()
    with redirect_stdout(out):
        assert preflight._collect(["--market", "us", "--judgment-packet"]) == 0
    packet = json.loads(out.getvalue())
    assert "⛔ 数据降级：异动检索：SPCH（未取到）（不是无消息）" in packet["raw_wechat_block"].splitlines()
    assert packet["anomaly_search"]["SPCH"]["status"] == "unavailable"


def test_preflight_prints_the_leverage_line_from_the_t0_map(monkeypatch, tmp_path):
    """Through the real main(): the leveraged map comes from t0_setups, the
    held underlying's move from the table; the table bytes stay the same and
    the model gets the same rows."""
    current, run = _wire_preflight(monkeypatch, tmp_path)
    table = ['| SPCX  |     1 | 147.50 | 146.53 |  -1.0% |  -0.7% |      -1 |',
             '| SPCH  |   300 |  12.06 |   9.50 |  -2.3% | -21.2% |    -768 |']
    block = '\n'.join(['🇺🇸 美股盯盘 | 09/25 11:04 ET', '', *table, '', '📉 亏损持仓 1/2'])
    monkeypatch.setattr(preflight, "run_analyze", lambda _m: (0, block, ""))
    (tmp_path / 'assets/data/t0_setups.json').write_text(json.dumps(
        {"rows": {"SPCH": {"leveraged": "2x SPCX"}, "SPCX": {}}}))
    ctx = run(copy.deepcopy(current))
    lines = ctx["raw_wechat_block"].splitlines()
    assert lines[lines.index(table[0]):lines.index(table[0]) + 2] == table
    # A leg tracking its underlying within 1pp is ordinary leverage: the card
    # says nothing, the model keeps the row.
    assert "差 -0.30pp" not in ctx["raw_wechat_block"]
    assert ctx["leverage_legs"][0]["gap_pp"] == -0.3
    assert ctx["analyzer_block"] == block


def test_missing_policy_sends_full_card_instead_of_silencing(monkeypatch, tmp_path, capsys):
    current, run = _wire_preflight(monkeypatch, tmp_path, healthy=True)
    (tmp_path / 'config/intraday-delivery.json').unlink()
    assert run(copy.deepcopy(current))['delivery_mode'] == 'full_delta'
    assert 'always_full' in capsys.readouterr().err


def test_session_reviews_are_frozen_in_context_and_card(monkeypatch, tmp_path):
    current, run = _wire_preflight(monkeypatch, tmp_path)
    previous = copy.deepcopy(current)
    previous['setups'] = []
    ctx = run(previous)
    assert ctx['session_review']['session'] == 'us:2026-08-13'
    assert ctx['risk_followups']['status'] == 'unavailable'
    assert '**盘前至本档**' in ctx['raw_wechat_block']
    assert '**风险待复查**' in ctx['raw_wechat_block']
    from clawock.harness._harness_common import compute_context_id
    original = ctx.pop('context_id')
    assert compute_context_id(ctx) == original
    ctx['risk_followups']['status'] = 'ok'
    assert compute_context_id(ctx) != original


def test_same_second_preflights_bind_distinct_generations(monkeypatch, tmp_path):
    current, run = _wire_preflight(monkeypatch, tmp_path)
    clock = preflight.datetime

    class MicrosecondClock(clock):
        tick = 100

        @classmethod
        def now(cls, tz=None):
            result = super().now(tz).replace(microsecond=cls.tick)
            cls.tick += 1
            return result

    monkeypatch.setattr(preflight, 'datetime', MicrosecondClock)
    first = run(copy.deepcopy(current))
    second = run(copy.deepcopy(current))
    assert first['generated_at'][:19] == second['generated_at'][:19]
    assert first['context_id'] != second['context_id']


def test_actionable_change_requires_fresh_sized_condition_and_dedupes_within_session():
    session = "hk:2026-11-19"
    hit = {"ticker": "00100", "action": "trim_on_rebound", "condition": "price_above",
           "condition_price": 115.0, "shares": 100}
    plan = {"plan_date": "2026-11-19", "open": [hit]}
    prices = {"00100": 116.0}
    first = {"session": session}
    count = gate.actionable_price_changes
    assert count(first, {}, [], plan, {}, [], slot="10:05") is None
    assert count(first, {}, [hit], plan, prices, ["00100"], slot="10:05") is None
    assert count(first, {}, [hit, {**hit, "shares": 0}], plan, prices, [], slot="10:05") == 1

    retry = {"session": session}
    assert count(retry, first, [], plan, prices, [], slot="10:05") == 1
    next_slot = {"session": session}
    assert count(next_slot, retry, [hit], plan, prices, [], slot="10:35") == 0
    assert count(next_slot, retry, [{**hit, "condition_price": 116.0}], plan, prices,
                 [], slot="10:35") == 1
    assert count({"session": "hk:2026-11-20"}, next_slot, [hit], plan, prices,
                 [], slot="10:05") == 1


def test_scheduled_packet_keeps_the_us_plan_date_across_hkt_midnight(monkeypatch, tmp_path):
    _wire_preflight(monkeypatch, tmp_path)
    now = '2026-08-14T00:03:01+08:00'
    monkeypatch.setenv('CLAWOCK_PREFLIGHT_STARTED_AT', now)
    monkeypatch.setenv('CLAWOCK_PREFLIGHT_JOB', '美股盘中盯盘-overnight')
    monkeypatch.setenv('CLAWOCK_PREFLIGHT_SLOT', '2026-08-14T00:00:00+08:00')
    monkeypatch.setattr(preflight.cron_heartbeat, 'record',
                        lambda *a, job_name, slot, **k: {'job': job_name, 'slot': slot})
    monkeypatch.setattr(preflight.plan_surface, 'open_decisions_context',
                        lambda *, leg, today: {'plan_date': today, 'open': []})
    watch_dates = []
    monkeypatch.setattr(preflight.plan_surface, 'watch_levels',
                        lambda *, today: (watch_dates.append(today) or {'spch_trim_trigger': 8.9}))
    out = io.StringIO()
    with redirect_stdout(out):
        assert preflight._collect(['--market', 'us', '--packet-files']) == 0
    receipt = json.loads(out.getvalue())
    ctx = json.loads((preflight.TMP / 'intraday-context-us-latest.json').read_text())
    assert ctx['plan_context']['plan_date'] == watch_dates[0] == '2026-08-13'
    assert receipt['context_id'] == ctx['context_id']
    assert receipt['slot'] == '2026-08-14T00:00:00+08:00'
    assert receipt['sidecar_path'].endswith('intraday-insights-2026-08-14.json')
