"""Behavioral tests for build_dashboard's pure public-number derivations.

All inputs are synthetic in-memory values.  The module has no heavy third-party
imports and its filesystem orchestration is guarded by ``main()``, so importing
it does not read snapshots, portfolio data, or the network.
"""
import json
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest


ROOT = Path(__file__).resolve().parents[1]

from clawock.publish import dashboard  # noqa: E402


def _portfolio(*, us=None, hk=None):
    """A two-book ledger shaped like the real one.

    `currency` is not decoration: the legs, and the currency a combined figure is
    denominated in, are read off the books (#262 slice 3). A fixture without it
    models a ledger the money rules refuse to combine.
    """
    return {
        "portfolios": {
            "us_stocks": {"currency": "USD", **(us or {"holdings": []})},
            "hk_stocks": {"currency": "HKD", **(hk or {"holdings": []})},
        }
    }


def _snapshot(day, *, us_equity, hk_equity, us_profit=None, hk_profit=None):
    return {
        "date": day,
        "us_equity": us_equity,
        "hk_equity": hk_equity,
        "us_profit": us_profit,
        "hk_profit": hk_profit,
    }


def test_a_position_without_a_previous_close_has_no_today_change():
    """Bought today: no previous close, so「—」, not a flat「+0.00%」(#1783)."""
    fresh = {'ticker': 'AAPL', 'name': 'Apple', 'shares': 100, 'cost_basis': 170,
             'current_price': 170, 'current_value': 17000, 'trades': []}
    row = dashboard.trim_holding(fresh, 'USD')
    assert (row['today_change'], row['today_change_pct']) == (None, None)

    flat = dashboard.trim_holding({**fresh, 'prev_close': 170, 'today_change': 0.0, 'today_change_pct': 0.0}, 'USD')
    assert (flat['today_change'], flat['today_change_pct']) == (0.0, 0.0)

    moved = dashboard.trim_holding(
        {**fresh, 'prev_close': 170, 'current_price': 167.9022,
         'today_change': 123.456, 'today_change_pct': 99}, 'USD')
    assert (moved['today_change'], moved['today_change_pct']) == (123.46, -1.23)


def test_session_asof_without_a_dated_active_holding_is_none():
    assert dashboard._session_asof({"holdings": []}, 2026) is None
    assert dashboard._session_asof({
        "holdings": [{"shares": 1, "data_source": "fallback without a date"}],
    }, 2026) is None


def test_session_asof_uses_the_snapshot_day_across_new_year():
    holding = {"holdings": [{"shares": 1,
                             "data_source": "Tencent Dec 31 16:00 HKT"}]}
    assert dashboard._session_asof(holding, "2026-01-02") == "2025-12-31"
    assert dashboard._session_asof(holding, "2026-12-31") == "2026-12-31"


def test_session_asof_prefers_the_rows_own_session_and_folds_closed_days():
    # #2269: `data_source` is the fetch time, and fetchers run on closed days.
    us = {"holdings": [{"shares": 1, "day_session_date": "2026-09-04",
                        "data_source": "Nasdaq API (stocks) Sep 06, 2026 04:03 ET"}]}
    assert dashboard._session_asof(us, "2026-09-07", "us") == "2026-09-04"
    hk = {"holdings": [{"shares": 1, "data_source": "Tencent Oct 01 08:03 HKT"}]}
    assert dashboard._session_asof(hk, "2026-10-01", "hk") == "2026-09-30"
    assert dashboard._session_asof(hk, "2026-10-01") == "2026-10-01"
    open_day = {"holdings": [{"shares": 1, "data_source": "Tencent Sep 30 16:10 HKT"}]}
    assert dashboard._session_asof(open_day, "2026-09-30", "hk") == "2026-09-30"


def test_today_movers_say_which_session_each_move_belongs_to():
    rows = dashboard.compute_today_movers(
        [{"shares": 1, "ticker": "SPCH", "today_change_pct": -3.78, "current_price": 9.67}],
        [{"shares": 1, "ticker": "00100", "today_change_pct": 3.65, "current_price": 250.2}],
        sessions={("us", "SPCH"): "2026-10-01", ("hk", "00100"): "2026-09-30"})
    assert {r["ticker"]: r["session"] for r in rows} == {
        "SPCH": "2026-10-01", "00100": "2026-09-30"}


def test_every_artifact_the_page_downloads_is_judged_or_exempt_with_a_reason():
    """#2618: the freshness list was a hand copy nobody held against its readers —
    6 of the 13 artifacts the page fetches had no row and the card read 20/20."""
    import re
    root = Path(dashboard.__file__).resolve().parents[3]
    ui = (root / "site" / "assets" / "js" / "dashboard.ui.js").read_text()
    block = ui.split("const SIDECAR_TAB = {", 1)[1].split("};", 1)[0]
    downloaded = {f"{key}.json" for key in re.findall(r"([a-z][a-z0-9_]+)\s*:", block)}
    downloaded |= {"overview.json", "dashboard.json"}
    outputs = json.loads((root / "config" / "dashboard-outputs.json").read_text())["outputs"]
    downloaded |= {Path(name).name for name in outputs}
    assert len(downloaded) >= 13

    judged, exempt = set(dashboard._FRESHNESS_POLICY), dashboard._FRESHNESS_EXEMPT
    assert downloaded - judged - set(exempt) == set()
    assert not judged & set(exempt)
    assert all(reason.strip() for reason in exempt.values())


def test_a_brief_artifact_the_page_fetches_is_named_when_it_goes_stale(monkeypatch, tmp_path):
    at = datetime(2026, 8, 5, 8, 0, tzinfo=timezone.utc)      # Wednesday 16:00 HKT
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    assert dashboard.compute_build_status(portfolio, data_dir, at=at)["stale_files"] == []
    old = (at - timedelta(days=3)).timestamp()
    os.utime(data_dir / "brief_projection.json", (old, old))
    status = dashboard.compute_build_status(portfolio, data_dir, at=at)
    assert status["stale_files"] == ["brief_projection.json"]


def _stamp_scan(path, generated_at):
    path.write_text(json.dumps({"generated_at": generated_at.isoformat()}))


def _fresh_build_status_fixture(monkeypatch, tmp_path, at):
    data_dir = tmp_path / "assets" / "data"
    data_dir.mkdir(parents=True)
    for name in dashboard._FRESHNESS_POLICY:
        path = tmp_path / name if name == "portfolio.json" else data_dir / name
        if name in dashboard.GHA_DATA_FILES:
            _stamp_scan(path, at)
        else:
            path.write_text("{}")
        os.utime(path, (at.timestamp(), at.timestamp()))
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)
    integrity = SimpleNamespace(check=lambda *args, **kwargs: {
        "ok": True, "error_count": 0, "warn_count": 0, "findings": [],
    })
    monkeypatch.setitem(sys.modules, "clawock.portfolio.integrity", integrity)
    # `from clawock.portfolio import integrity` reads the package attribute once
    # any earlier test has imported the real module, and the real check judges
    # this checkout's `memory/bars` against the wall clock.
    monkeypatch.setattr(sys.modules["clawock.portfolio"], "integrity", integrity, raising=False)
    return _portfolio(), data_dir


def test_build_status_keeps_missing_audit_visible_without_a_generation(monkeypatch, tmp_path):
    at = datetime(2026, 10, 4, 9, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    (data_dir / "decision_audit.json").unlink()
    (data_dir / "evidence.json").unlink()
    status = dashboard.compute_build_status(portfolio, data_dir, at=at)
    assert {"decision_audit.json", "evidence.json"} <= set(status["stale_files"])


def test_projection_audit_freshness_uses_this_generation_on_first_and_repeat_build(monkeypatch, tmp_path):
    at = datetime.now(timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    (tmp_path / "portfolio.json").write_text(json.dumps(portfolio))
    monkeypatch.setattr(dashboard, "OUT_DIR", data_dir)
    audit = data_dir / "decision_audit.json"
    audit.unlink()
    (data_dir / "evidence.json").unlink()
    first = dashboard.build_projection()
    assert not audit.exists(), "projection must remain read-only"
    audit.write_text(first["audit"])
    # A stale previous generation must not make this generation stale either.
    os.utime(audit, (0, 0))
    second = dashboard.build_projection()
    for projection in (first, second):
        status = json.loads(projection["dashboard"])["build_status"]
        row = next(x for x in status["files"] if x["name"] == "decision_audit.json")
        assert row["present"] and not row["stale"]
        assert "evidence.json" in status["stale_files"]
        assert "decision_audit.json" not in status["stale_files"]


def test_guardrail_compute_exception_is_an_explicit_failure_dict(monkeypatch):
    def explode(*_args, **_kwargs):
        raise RuntimeError("synthetic guardrail failure")

    monkeypatch.setattr(dashboard, "_guardrail_sections", explode)

    result = dashboard.compute_guardrail_outputs(_portfolio(), risk={})

    assert isinstance(result["risk_guardrail"], dict)
    assert result["risk_guardrail"]["computed"] is False
    assert result["risk_guardrail"]["error"] == "synthetic guardrail failure"
    assert result["breakeven_math"] == {"computed": False}


def test_guardrail_is_computed_without_an_instance_provider():
    result = dashboard.compute_guardrail_outputs(_portfolio(), risk={})

    assert result["risk_guardrail"]["breach_count"] == 0
    assert result["breakeven_math"]["rows"] == []


def test_workflow_card_folds_the_published_ledger_into_counts(monkeypatch, tmp_path):
    """The published sidecar is the raw ledger; the card is its window fold.

    Handing the ledger straight to the trim produced a payload with no `counts`
    and no `recent`. Nothing went red: the presence map then treated the card as
    absent and `--previous` restored the last good one, so the dashboard kept
    showing a frozen 36h window indefinitely.
    """
    slot = datetime.now(ZoneInfo("Asia/Hong_Kong")).replace(microsecond=0)
    (tmp_path / "assets" / "data").mkdir(parents=True)
    (tmp_path / "assets" / "data" / "workflow-outcomes.json").write_text(json.dumps({
        "schema_version": 1,
        "records": [{
            "job": "港股收盘报告",
            "slot": slot.isoformat(),
            "raw_execution": {"status": "error"},
            "final_product": {"status": "recovered"},
            "stages": {"llm": {"status": "success"}},
        }],
    }))
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)

    card = dashboard.compute_workflow_outcomes()

    assert card["counts"] == {"recovered": 1}
    assert card["raw_error_but_product_usable"] == 1
    assert [r["job"] for r in card["recent"]] == ["港股收盘报告"]
    assert "stages" not in card["recent"][0]


def test_an_unreadable_schedule_leaves_the_due_slot_count_unknown_not_zero(tmp_path, monkeypatch):
    """#2609: the card read the missing count as 0 and printed 全部按时送达."""
    from clawock.publish import dashboard

    path = tmp_path / "assets/data/workflow-outcomes.json"
    path.parent.mkdir(parents=True)
    slot = datetime.now(timezone.utc) - timedelta(hours=1)
    path.write_text(json.dumps({"schema_version": 1, "records": [{
        "job": "港股收盘报告", "slot": slot.isoformat(),
        "final_product": {"status": "success"}}]}))
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))  # no config/cron-schedules.json

    card = dashboard.compute_workflow_outcomes()

    assert card["counts"] == {"success": 1}
    assert "due_no_record" in card and card["due_no_record"] is None
    overview = dashboard.compile_overview_projection({"workflow_outcomes": card})
    assert overview["workflow_outcomes"]["due_no_record"] is None


def test_overview_keeps_degradation_ledger_visible():
    from clawock.publish.dashboard import compile_overview_projection

    rows = [{'kind': 'sector_scan_missing', 'count': 8}]
    overview = compile_overview_projection({'workflow_outcomes': {'degradations': rows}})
    assert overview['workflow_outcomes']['degradations'] == rows


def test_the_overview_projection_carries_channel_truth_to_its_reader():
    """微信掉投在 summarizer 里可数（#771/#772）却从没进过 payload。

    数据健康卡要答两个问题：这一窗口掉了几档（计数）、掉的是哪几档（逐档
    通道位）。两者都只有 overview 投影能送到读者面前，所以这条闸钉的是
    「计数与逐档布尔一起过投影」，不是某个渲染字符串。
    The rows go through `trim_workflow_outcomes` first, as they do on the
    publish path: a hand-built row that still carried `stages` kept this gate
    green while every real slot projected as null (#2147).
    """
    trimmed = dashboard.trim_workflow_outcomes({'recent': [{
        'job': '港股收盘报告',
        'slot': '2026-08-25T16:00:00+08:00',
        'raw_execution': {'status': 'error'},
        'final_product': {'status': 'recovered'},
        'stages': {'primary_delivery': {
            'status': 'success', 'channel': 'wechat+telegram',
            'wechat_ok': False, 'telegram_ok': True,
        }},
    }]})
    projection = dashboard.compile_overview_projection({
        'workflow_outcomes': {
            'counts': {'success': 2},
            'raw_error_but_product_usable': 1,
            'wechat_dropped_telegram_covered': 2,
            'degraded_slots': [{
                'job': '港股收盘报告', 'slot': '2026-08-25T16:00:00+08:00',
                'status': 'recovered',
            }],
            'wechat_dropped_slots': [{
                'job': '港股收盘报告', 'slot': '2026-08-25T16:00:00+08:00',
            }],
            'recent': trimmed['recent'],
        },
    })

    card = projection['workflow_outcomes']
    assert card['wechat_dropped_telegram_covered'] == 2
    # 点名用的两张表整张过投影：卡片要答「哪一档降级」「微信掉的是哪几档」，
    # 而 recent 是尾巴（有条数上限），忙日里一条都装不下。
    assert card['degraded_slots'] == [
        {'job': '港股收盘报告', 'slot': '2026-08-25T16:00:00+08:00',
         'status': 'recovered'},
    ]
    assert card['wechat_dropped_slots'] == [
        {'job': '港股收盘报告', 'slot': '2026-08-25T16:00:00+08:00'},
    ]
    row = card['recent'][0]
    assert row['primary_delivery'] == {'wechat_ok': False, 'telegram_ok': True}
    # 心跳明细仍然不许整块跟过来（#816 的体积闸）。
    assert 'stages' not in row


def test_add_side_closest_picks_the_row_nearest_the_20d_high_not_the_biggest_mover():
    """`add_side.rows` is sorted for the Plan table by verdict tier then move
    size (decision/add_side.py), not by distance to the 20-day high. The Hero
    chip labels this row "{ticker} 距 20 日高 {pct}" (#1732), so picking
    rows[0] blindly would show the biggest mover under a "nearest to the high"
    label even when a smaller, closer mover is sitting right next to it.
    """
    projection = dashboard.compile_overview_projection({
        'add_side': {
            'counts': {'candidate': 0, 'wait': 0, 'reject': 2},
            'rows': [
                {'ticker': 'BIGMOVE', 'verdict': 'reject', 'pct_from_high': -18.0,
                 'needs': 'n/a'},
                {'ticker': 'NEARHIGH', 'verdict': 'reject', 'pct_from_high': -0.4,
                 'needs': 'breakout confirm'},
            ],
        },
    })

    assert projection['add_side']['closest']['ticker'] == 'NEARHIGH'


def test_add_side_closest_survives_a_row_with_no_distance_to_the_high():
    """Not every add-side row carries `pct_from_high`: `read_rows` books
    early-trend rows with `state` and `disposition` only, and the dashboard's
    flattening copies the absent evidence key through as None
    (`_dashboard_add_side`). The #1752 selection therefore has to rank a
    missing distance last rather than measure it — `abs(None)` raises, and the
    projection is compiled on the publish path, so the whole generation would
    fail on a shape the brief produces routinely.
    """
    projection = dashboard.compile_overview_projection({
        'add_side': {
            'counts': {'candidate': 0, 'wait': 2, 'reject': 0},
            'rows': [
                # An early-trend row: booked with no distance at all.
                {'ticker': 'EARLY', 'verdict': 'wait', 'pct_from_high': None,
                 'needs': 'trend confirm'},
                {'ticker': 'NEARHIGH', 'verdict': 'wait', 'pct_from_high': -1.2,
                 'needs': 'breakout confirm'},
            ],
        },
    })

    assert projection['add_side']['closest']['ticker'] == 'NEARHIGH'

    # And a list with no measurable row at all still projects the surface
    # instead of raising: the chip's own `pct != null` guard draws the fallback.
    only_unmeasured = dashboard.compile_overview_projection({
        'add_side': {'counts': {}, 'rows': [{'ticker': 'EARLY', 'verdict': 'wait'}]},
    })
    assert only_unmeasured['add_side']['closest']['pct_from_high'] is None


def test_a_checkout_without_the_ledger_republishes_the_last_workflow_card(
        monkeypatch, tmp_path):
    """`--previous` must actually reach the published payload, not just `preserved`.

    brief-fallback builds from a fresh checkout, where the ledger is untracked
    and absent. The card was computed after the merge ran, so the restored value
    was overwritten by the empty one while `build_status` still reported the key
    as preserved — a blank card plus telemetry saying it had been recovered.
    """
    (tmp_path / "assets" / "data").mkdir(parents=True)
    (tmp_path / "memory" / "snapshots").mkdir(parents=True)
    (tmp_path / "portfolio.json").write_text(json.dumps(_portfolio()))
    previous = tmp_path / "previous.json"
    previous.write_text(json.dumps({"workflow_outcomes": {
        "counts": {"success": 9}, "recent": [{"job": "last good"}]}}))
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)

    payload = json.loads(dashboard.build_projection(previous_source=previous)["dashboard"])

    assert payload["workflow_outcomes"]["counts"] == {"success": 9}
    assert "workflow_outcomes" in payload["build_status"]["previous_payload"]["preserved"]


def test_a_present_ledger_with_a_quiet_window_is_not_replaced_by_the_last_card(
        monkeypatch, tmp_path):
    """An empty 36h window is a reading, not a missing source (#3071).

    The ledger was on disk but its last slot was a weekend away, so the window was
    empty; presence used to ask the window, and the previous generation's
    「全部按时送达」 was published over it with `preserved` read by nobody."""
    (tmp_path / "assets" / "data").mkdir(parents=True)
    (tmp_path / "memory" / "snapshots").mkdir(parents=True)
    (tmp_path / "portfolio.json").write_text(json.dumps(_portfolio()))
    (tmp_path / "assets" / "data" / "workflow-outcomes.json").write_text(json.dumps({
        "records": [{"slot": "2026-01-02T04:03:00+08:00", "job": "old", "status": "success"}]}))
    previous = tmp_path / "previous.json"
    previous.write_text(json.dumps({"workflow_outcomes": {
        "counts": {"success": 9}, "recent": [{"job": "last good"}]}}))
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)

    payload = json.loads(dashboard.build_projection(previous_source=previous)["dashboard"])

    assert payload["workflow_outcomes"]["counts"] != {"success": 9}
    assert payload["workflow_outcomes"]["recent"] == []
    assert "workflow_outcomes" not in payload["build_status"]["previous_payload"]["preserved"]


def test_shadow_failure_replaces_stale_result_and_success_clears_marker(monkeypatch):
    previous = {
        "as_of": "2026-07-16T23:00:00+08:00",
        "cumulative_diff": {"HKD": 26428.93},
        "curves": {"HKD": {"curve": [{"date": "2026-07-16"}]}},
    }

    def explode(*_args, **_kwargs):
        raise RuntimeError("synthetic shadow failure")

    monkeypatch.setitem(
        sys.modules,
        "clawock.decision.shadow",
        SimpleNamespace(
            load_leg_config=lambda _path: {},
            build_shadow_portfolio=explode,
        ),
    )
    failed = dashboard.build_shadow_sidecar({}, [], previous)

    assert failed == {
        "computed": False,
        "error": "synthetic shadow failure",
        "stale_as_of": "2026-07-16T23:00:00+08:00",
    }, "a failed refresh keeps only the old as_of as provenance, never its curves"
    assert "curves" not in failed
    assert "cumulative_diff" not in failed
    assert all(value is not None for value in failed.values())

    def succeed(_portfolio, _decisions, **_kwargs):
        return {
            "as_of": "2026-07-17T23:00:00+08:00",
            "curves": {},
            "cumulative_diff": {},
        }

    monkeypatch.setitem(
        sys.modules,
        "clawock.decision.shadow",
        SimpleNamespace(
            load_leg_config=lambda _path: {},
            build_shadow_portfolio=succeed,
        ),
    )
    succeeded = dashboard.build_shadow_sidecar({}, [], failed)

    assert "computed" not in succeeded
    assert "error" not in succeeded
    assert "stale_as_of" not in succeeded


def test_profit_curve_max_drawdown_matches_known_peak_and_trough():
    result = dashboard._profit_extremes([
        ("2026-07-01", 100.0),
        ("2026-07-02", 180.0),
        ("2026-07-03", 135.0),
        ("2026-07-04", 220.0),  # running peak before the worst drop
        ("2026-07-05", 120.0),  # worst trough: 100 / 220 = 45.45%
        ("2026-07-06", 200.0),
    ])

    assert result["max_dd_abs"] == -100.0
    assert result["max_dd_pct"] == -45.45
    assert result["max_dd_peak_date"] == "2026-07-04"
    assert result["max_dd_trough_date"] == "2026-07-05"
    assert result["max_dd_peak_val"] == 220.0
    assert result["max_dd_trough_val"] == 120.0
    assert result["from_peak_abs"] == -20.0
    assert result["current_dd_pct"] == -9.09


def test_profit_curve_that_crosses_nonpositive_disables_percentage_drawdown():
    result = dashboard._profit_extremes([
        ("2026-07-01", 100.0),
        ("2026-07-02", 0.0),
        ("2026-07-03", -25.0),
    ])

    assert result["max_dd_abs"] == -125.0
    assert result["max_dd_pct"] is None
    assert result["current_dd_pct"] is None
    assert result["max_dd_peak_date"] == "2026-07-01"
    assert result["max_dd_trough_date"] == "2026-07-03"


@pytest.mark.xfail(
    strict=False,
    reason=(
        "OPEN display-intent question for kcn (not a confirmed bug): the inline "
        "comment says current_dd_pct is 'positive across the span', but the guard "
        "checks only the endpoints (peak>0 and cur>0), so a series that dips to 0 "
        "and recovers still reports today's peak-to-current give-back. That value "
        "is defensible; whether an intermediate zero-touch should suppress it is a "
        "public-display call, left to a human. max_dd_pct is separately None here."
    ),
)
def test_profit_curve_percentage_stays_disabled_after_recovering_from_zero():
    result = dashboard._profit_extremes([
        ("2026-07-01", 100.0),
        ("2026-07-02", 0.0),
        ("2026-07-03", 80.0),
    ])

    assert result["max_dd_pct"] is None
    assert result["current_dd_pct"] is None


def test_profit_curve_monotonic_up_has_no_drawdown():
    result = dashboard._profit_extremes([
        ("2026-07-01", 10.0),
        ("2026-07-02", 25.0),
        ("2026-07-03", 40.0),
    ])

    assert result["max_dd_abs"] == 0.0
    assert result["max_dd_pct"] == 0.0
    assert result["from_peak_abs"] == 0.0
    assert result["current_dd_pct"] == 0.0
    assert result["max_dd_peak_date"] == "2026-07-01"
    assert result["max_dd_trough_date"] == "2026-07-01"


def test_profit_curve_empty_single_and_all_zero_edges():
    assert dashboard._profit_extremes([]) is None
    assert dashboard._profit_extremes([("2026-07-01", None)]) is None

    single = dashboard._profit_extremes([("2026-07-01", 12.5)])
    assert single["max_dd_abs"] == 0.0
    assert single["max_dd_pct"] == 0.0
    assert single["current_dd_pct"] == 0.0
    assert single["peak"] == single["trough"] == single["current"]

    zeros = dashboard._profit_extremes([
        ("2026-07-01", 0.0),
        ("2026-07-02", 0.0),
    ])
    assert zeros["max_dd_abs"] == 0.0
    assert zeros["max_dd_pct"] is None
    assert zeros["current_dd_pct"] is None
    assert zeros["from_peak_abs"] == 0.0


def test_equity_extremes_report_known_positive_series_drawdown():
    result = dashboard._series_extremes([
        ("d1", 100.0),
        ("d2", 160.0),
        ("d3", 120.0),
        ("d4", 180.0),
        ("d5", 90.0),
    ])

    assert result["max_dd_abs"] == 90.0
    assert result["max_dd_pct"] == -50.0
    assert result["max_dd_peak_date"] == "d4"
    assert result["max_dd_trough_date"] == "d5"
    assert result["current_dd_pct"] == -50.0
    assert result["at_low"] is True


def test_compute_drawdown_combines_currencies_additively_after_fx_conversion():
    snapshots = [
        _snapshot("d1", us_equity=100, hk_equity=1000, us_profit=10, hk_profit=100),
        _snapshot("d2", us_equity=120, hk_equity=1100, us_profit=30, hk_profit=80),
        _snapshot("d3", us_equity=110, hk_equity=900, us_profit=20, hk_profit=60),
    ]

    result = dashboard.compute_drawdown(snapshots, fx_rate=8.0)

    # Combined profit is HKD-native: US profit * 8 + HK profit.  The points are
    # 180, 320, 220; they are added once, never compounded or raw-summed.
    combined = result["profit"]["combined"]
    assert combined["peak"] == {"value": 320.0, "date": "d2"}
    assert combined["current"] == {"value": 220.0, "date": "d3"}
    assert combined["max_dd_abs"] == -100.0
    assert combined["max_dd_pct"] == -31.25
    assert combined["max_dd_peak_date"] == "d2"
    assert combined["max_dd_trough_date"] == "d3"
    assert combined["currency"] == "HKD"
    assert combined["fx_usdhkd"] == 8.0

    # The same FX-safe addition applies to equity: 100*8+1000 = 1800, etc.
    assert result["combined"]["peak"] == {"value": 2060.0, "date": "d2"}
    assert result["combined"]["current"] == {"value": 1780.0, "date": "d3"}


def test_compute_drawdown_empty_and_all_zero_edges():
    empty = dashboard.compute_drawdown([], fx_rate=8.0)
    assert empty["us"] is None
    assert empty["hk"] is None
    assert empty["combined"] is None
    assert empty["profit"]["combined"] is None

    zeros = dashboard.compute_drawdown([
        _snapshot("d1", us_equity=0, hk_equity=0, us_profit=0, hk_profit=0),
        _snapshot("d2", us_equity=0, hk_equity=0, us_profit=0, hk_profit=0),
    ], fx_rate=8.0)
    assert zeros["us"]["max_dd_abs"] == 0.0
    assert zeros["us"]["max_dd_pct"] == 0.0
    assert zeros["profit"]["us"]["max_dd_abs"] == 0.0
    assert zeros["profit"]["us"]["max_dd_pct"] is None
    assert zeros["combined"]["current"]["value"] == 0.0


def test_pct_change_rejects_a_negative_baseline():
    # Regression: a negative baseline is invalid (no % off a <=0 profit base),
    # per the docstring and the profit-basis-curve rule — now returns None.
    assert dashboard._pct_change(5.0, -10.0) is None


def test_delta_windows_activate_only_at_exact_point_boundaries():
    seven = [
        _snapshot((dashboard.date(2026, 1, 1) + dashboard.timedelta(days=i)).isoformat(), us_equity=100 + i, hk_equity=200 + 2 * i)
        for i in range(7)
    ]
    assert dashboard.compute_delta(seven) == {
        "us": {"today_pct": 0.95, "session_date": "2026-01-07", "7d_pct": None, "30d_pct": None},
        "hk": {"today_pct": 0.95, "session_date": "2026-01-07", "7d_pct": None, "30d_pct": None},
    }

    eight = seven + [_snapshot("2026-01-08", us_equity=107, hk_equity=214)]
    assert dashboard.compute_delta(eight)["us"] == {
        "today_pct": 0.94,
        "session_date": "2026-01-08",
        "7d_pct": 7.0,
        "30d_pct": None,
    }
    assert dashboard.compute_delta(eight)["hk"]["7d_pct"] == 7.0

    thirty = [
        _snapshot((dashboard.date(2026, 1, 1) + dashboard.timedelta(days=i)).isoformat(), us_equity=100 + i, hk_equity=200 + i)
        for i in range(30)
    ]
    assert dashboard.compute_delta(thirty)["us"]["30d_pct"] is None

    thirty_one = thirty + [_snapshot("2026-01-31", us_equity=130, hk_equity=230)]
    assert dashboard.compute_delta(thirty_one)["us"]["30d_pct"] == 30.0
    assert dashboard.compute_delta(thirty_one)["hk"]["30d_pct"] == 15.0


def _cash_row(day, value, cash, flows=0.0, realized=0.0):
    return {"date": day, "hk_asof": day, "hk_total_value": value, "hk_cash": cash,
            "hk_flows": flows, "hk_equity": value + realized,
            "us_equity": 100.0}


def test_delta_does_not_read_a_buy_as_a_gain():
    """2026-10-02: a 2,594 HKD add on a day the HK book lost 2.78%. Equity leaves
    cash out, so the spent cash vanished and the page printed +0.82% (#2348)."""
    rows = [_cash_row("2026-10-01", 60615.6, 12781.0, realized=7259.16),
            _cash_row("2026-10-02", 61169.2, 10187.0, realized=7259.16)]
    assert dashboard._pct_change(rows[1]["hk_equity"], rows[0]["hk_equity"]) == 0.82
    assert dashboard.compute_delta(rows)["hk"]["today_pct"] == -2.78


def test_delta_does_not_read_a_deposit_as_a_gain():
    rows = [_cash_row("2026-01-01", 1000.0, 100.0),
            _cash_row("2026-01-02", 1010.0, 600.0, flows=500.0)]
    assert dashboard.compute_delta(rows)["hk"]["today_pct"] == 0.91  # 10 / 1100


def test_delta_never_mixes_bases_across_the_start_of_cash_tracking():
    before = {"date": "2026-01-01", "hk_total_value": 1000.0, "hk_cash": None,
              "hk_equity": 1000.0, "us_equity": 100.0}
    rows = [before, _cash_row("2026-01-02", 1100.0, 5000.0)]
    assert dashboard.compute_delta(rows)["hk"]["today_pct"] == 10.0


def test_delta_empty_single_and_zero_baseline_edges():
    expected_empty = {
        "us": {"today_pct": None, "7d_pct": None, "30d_pct": None},
        "hk": {"today_pct": None, "7d_pct": None, "30d_pct": None},
    }
    assert dashboard.compute_delta([]) == expected_empty
    assert dashboard.compute_delta([
        _snapshot("2026-01-01", us_equity=10, hk_equity=20)
    ]) == {key: {**value, "session_date": "2026-01-01"} for key, value in expected_empty.items()}

    zero_base = dashboard.compute_delta([
        _snapshot("2026-01-01", us_equity=0, hk_equity=0),
        _snapshot("2026-01-02", us_equity=10, hk_equity=20),
    ])
    assert zero_base["us"]["today_pct"] is None
    assert zero_base["hk"]["today_pct"] is None


def test_today_movers_includes_exact_threshold_and_excludes_just_inside_it():
    us = [
        {"shares": 1, "ticker": "UP", "today_change_pct": 3.0, "current_price": 10},
        {"shares": 1, "ticker": "INSIDE", "today_change_pct": 2.999, "current_price": 20},
    ]
    hk = [
        {"shares": 1, "ticker": "DOWN", "today_change_pct": -3.0, "current_price": 30},
        {"shares": 1, "ticker": "BIG", "today_change_pct": -7.125, "current_price": 40},
        {"shares": 1, "ticker": "MISSING", "today_change_pct": None, "current_price": 50},
    ]

    result = dashboard.compute_today_movers(us, hk)

    assert [row["ticker"] for row in result] == ["BIG", "UP", "DOWN"]
    assert [row["today_change_pct"] for row in result] == [-7.12, 3.0, -3.0]
    assert [row["region"] for row in result] == ["hk", "us", "hk"]


def test_today_movers_caps_output_at_ten_after_absolute_move_sorting():
    holdings = [
        {"shares": 1, "ticker": f"T{i}", "today_change_pct": float(i), "current_price": i}
        for i in range(3, 15)
    ]

    result = dashboard.compute_today_movers(holdings, [])

    assert len(result) == 10
    assert [row["ticker"] for row in result] == [f"T{i}" for i in range(14, 4, -1)]


def test_hhi_uses_value_weights_and_reports_top_two_concentration():
    holdings = [
        {"ticker": "A", "name": "A", "is_active": True, "current_value": 60.0},
        {"ticker": "B", "name": "B", "is_active": True, "current_value": 30.0},
        {"ticker": "C", "name": "C", "is_active": True, "current_value": 10.0},
        {"ticker": "EXIT", "name": "X", "is_active": False, "current_value": 999.0},
    ]

    result = dashboard.compute_hhi(holdings)

    assert result["total"] == 100.0
    assert result["hhi"] == 0.46  # .6^2 + .3^2 + .1^2
    assert result["top2"] == 0.9
    assert [row["ticker"] for row in result["positions"]] == ["A", "B", "C"]


def test_latest_completed_session_skips_holiday_weekend_before_close():
    from clawock import sessions as trading_calendar

    before_close = datetime(
        2026, 7, 6, 15, 0, tzinfo=ZoneInfo("America/New_York")
    )
    after_close = datetime(
        2026, 7, 6, 17, 0, tzinfo=ZoneInfo("America/New_York")
    )

    assert dashboard._latest_completed_session(
        "us", trading_calendar, before_close
    ).isoformat() == "2026-07-02"
    assert dashboard._latest_completed_session(
        "us", trading_calendar, after_close
    ).isoformat() == "2026-07-06"


SESSION_PHASES = [
    # (market, local hour, phase, the newest session that has conservatively
    #  finished at that moment). 2026-08-11 is a Tuesday; both markets traded on
    #  Monday the 10th, so "yesterday" is unambiguous in either timezone.
    ("hk", 8, "pre-open", "2026-08-10"),
    ("hk", 12, "mid-session", "2026-08-10"),
    ("hk", 16, "just after the close", "2026-08-10"),
    ("hk", 18, "after-hours", "2026-08-11"),
    ("us", 8, "pre-open", "2026-08-10"),
    ("us", 12, "mid-session", "2026-08-10"),
    ("us", 16, "just after the close", "2026-08-10"),
    ("us", 18, "after-hours", "2026-08-11"),
]


@pytest.mark.parametrize("market, hour, phase, expected", SESSION_PHASES)
def test_completed_session_is_resolved_per_market_across_the_whole_day(
        market, hour, phase, expected):
    """Freshness is judged against the newest *completed* session, so which one
    that is has to be right at every hour of the day, in each market's own
    clock.

    The hour after the close is the interesting row and it is deliberate: at
    16:00 local the session has ended but the quotes that settle it have not
    necessarily arrived, so the bar stays at yesterday until 17:00. Moving it
    earlier would mark a leg fresh on today's session before today's prices
    could possibly be in the book — the failure this whole check exists to
    catch.
    """
    from clawock import sessions as trading_calendar

    at = datetime(2026, 8, 11, hour, 0,
                  tzinfo=ZoneInfo(trading_calendar.MARKET_TZ[market]))
    resolved = dashboard._latest_completed_session(market, trading_calendar, at)

    assert resolved.isoformat() == expected, (
        f"{market} {phase} ({hour}:00 local) resolved to {resolved}")


def test_the_two_markets_disagree_at_the_same_instant():
    """One clock cannot serve both legs.

    18:00 in Hong Kong is 06:00 in New York on the same date: Hong Kong has
    finished the 11th while New York has not yet opened it. A single UTC (or
    host-local) cutoff would give both legs the same answer and silently mark
    one of them fresh against a session it has no prices for.
    """
    from clawock import sessions as trading_calendar

    instant = datetime(2026, 8, 11, 18, 0, tzinfo=ZoneInfo("Asia/Hong_Kong"))

    hk = dashboard._latest_completed_session("hk", trading_calendar, instant)
    us = dashboard._latest_completed_session("us", trading_calendar, instant)

    assert (hk.isoformat(), us.isoformat()) == ("2026-08-11", "2026-08-10")


def test_market_leg_freshness_exposes_one_frozen_holding():
    from clawock import sessions as trading_calendar

    at = datetime(
        2026, 7, 24, 17, 0, tzinfo=ZoneInfo("America/New_York")
    )
    leg = {
        "last_updated": "Jun 24, 2026 16:00 ET close",
        "holdings": [
            {
                "ticker": "FRESH",
                "shares": 1,
                "data_source": "Nasdaq API Jul 24, 2026 16:00 ET",
            },
            {
                "ticker": "FROZEN",
                "shares": 1,
                "data_source": "Nasdaq API Jul 23, 2026 16:00 ET",
            },
            {"ticker": "EXITED", "shares": 0, "data_source": "old"},
        ],
    }

    status = dashboard._market_leg_freshness(
        leg, "us", trading_calendar, at=at
    )

    assert status["expected_completed_session"] == "2026-07-24"
    assert status["fresh"] is False
    assert status["stale_tickers"] == ["FROZEN"]
    assert status["quote_sessions"]["FRESH"] == "2026-07-24"
    assert "EXITED" not in status["quote_sessions"]


def test_stale_market_leg_makes_build_unhealthy(monkeypatch, tmp_path):
    data_dir = tmp_path / "assets" / "data"
    data_dir.mkdir(parents=True)
    for name in dashboard._FRESHNESS_SLA_H:
        path = tmp_path / name if name == "portfolio.json" else data_dir / name
        if name in dashboard.GHA_DATA_FILES:
            _stamp_scan(path, datetime.now(timezone.utc))
        else:
            path.write_text("{}")
        os.utime(path, None)
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)
    monkeypatch.setitem(
        sys.modules,
        "clawock.portfolio.integrity",
        SimpleNamespace(check=lambda *args, **kwargs: {
            "ok": True, "error_count": 0, "warn_count": 0, "findings": [],
        }),
    )
    portfolio = _portfolio(
        us={"holdings": [{
            "ticker": "US", "shares": 1, "data_source": "Nasdaq Jan 01, 2026"
        }]},
        hk={"holdings": [{
            "ticker": "HK", "shares": 1, "data_source": "Tencent Jan 01 2026"
        }]},
    )

    status = dashboard.compute_build_status(portfolio, data_dir)

    assert status["stale_files"] == []
    assert status["stale_markets"] == ["us", "hk"]
    assert status["healthy"] is False


@pytest.mark.parametrize("at", [
    datetime(2026, 8, 1, 6, 0, tzinfo=timezone.utc),
    datetime(2026, 8, 2, 6, 0, tzinfo=timezone.utc),
])
def test_weekday_scan_newer_than_friday_fire_stays_fresh_on_weekend(
    monkeypatch, tmp_path, at,
):
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    # Friday-HKT producers fire Thursday UTC.  These commits landed after their
    # nominal fires but are 31-55h old when inspected over the weekend.
    mtimes = {
        "macro.json": datetime(2026, 7, 30, 22, 15, tzinfo=timezone.utc),
        "sentiment.json": datetime(2026, 7, 30, 22, 0, tzinfo=timezone.utc),
        "us_news_digest.json": datetime(2026, 7, 31, 15, 15, tzinfo=timezone.utc),
        "influencer_feed.json": datetime(2026, 7, 31, 15, 15, tzinfo=timezone.utc),
    }
    friday_brief = datetime(2026, 7, 31, 1, 0, tzinfo=timezone.utc)
    mtimes.update({name: friday_brief for name in dashboard._BRIEF_FRESHNESS_ARTIFACTS})
    for name, mtime in mtimes.items():
        if name in dashboard.GHA_DATA_FILES:
            _stamp_scan(data_dir / name, mtime)
        else:
            os.utime(data_dir / name, (mtime.timestamp(), mtime.timestamp()))

    status = dashboard.compute_build_status(portfolio, data_dir, at=at)

    assert "macro.json" not in status["stale_files"]
    assert "sentiment.json" not in status["stale_files"]
    assert status["healthy"] is True


def test_scan_does_not_become_due_inside_its_measured_grace(monkeypatch, tmp_path):
    at = datetime(2026, 8, 3, 2, 30, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    friday_commit = datetime(2026, 7, 30, 22, 15, tzinfo=timezone.utc)
    _stamp_scan(data_dir / "macro.json", friday_commit)

    status = dashboard.compute_build_status(portfolio, data_dir, at=at)
    macro = next(row for row in status["files"] if row["name"] == "macro.json")

    assert macro["latest_due_at"] == "2026-07-30T21:45:00+00:00"
    assert macro["stale"] is False


def test_missed_monday_scan_becomes_stale_after_grace(monkeypatch, tmp_path):
    at = datetime(2026, 8, 3, 2, 46, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    friday_commit = datetime(2026, 7, 30, 22, 15, tzinfo=timezone.utc)
    _stamp_scan(data_dir / "macro.json", friday_commit)

    status = dashboard.compute_build_status(portfolio, data_dir, at=at)
    macro = next(row for row in status["files"] if row["name"] == "macro.json")

    assert macro["stale"] is True
    assert macro["latest_due_at"] == "2026-08-02T21:45:00+00:00"
    assert macro["deadline_at"] == "2026-08-03T02:45:00+00:00"
    assert macro["grace_hours"] == 5
    assert "macro.json" in status["stale_files"]
    assert status["healthy"] is False


@pytest.mark.parametrize("at", [
    datetime(2026, 8, 1, 6, 0, tzinfo=timezone.utc),
    datetime(2026, 8, 2, 6, 0, tzinfo=timezone.utc),
])
def test_genuine_friday_miss_remains_stale_through_weekend(
    monkeypatch, tmp_path, at,
):
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    thursday_commit = datetime(2026, 7, 29, 22, 15, tzinfo=timezone.utc)
    _stamp_scan(data_dir / "macro.json", thursday_commit)

    status = dashboard.compute_build_status(portfolio, data_dir, at=at)

    assert "macro.json" in status["stale_files"]


def test_missed_friday_brief_artifact_remains_stale_through_weekend(
    monkeypatch, tmp_path,
):
    at = datetime(2026, 8, 1, 6, 0, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    old = datetime(2026, 7, 30, 1, 0, tzinfo=timezone.utc)
    os.utime(data_dir / "risk.json", (old.timestamp(), old.timestamp()))

    status = dashboard.compute_build_status(portfolio, data_dir, at=at)

    assert "risk.json" in status["stale_files"]


def test_flat_sla_portfolio_keeps_age_based_behavior_on_weekend(monkeypatch, tmp_path):
    at = datetime(2026, 8, 1, 6, 0, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    old = at - timedelta(hours=27)
    os.utime(tmp_path / "portfolio.json", (old.timestamp(), old.timestamp()))

    status = dashboard.compute_build_status(portfolio, data_dir, at=at)
    row = next(row for row in status["files"] if row["name"] == "portfolio.json")

    assert row["freshness_mode"] == "max_age"
    assert row["sla_hours"] == 26
    assert row["stale"] is True


def test_weekday_market_holiday_still_expects_scan(monkeypatch, tmp_path):
    # Christmas is a market holiday, but the GitHub scan cron still fires.
    at = datetime(2026, 12, 25, 3, 0, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    old = datetime(2026, 12, 23, 22, 15, tzinfo=timezone.utc)
    _stamp_scan(data_dir / "macro.json", old)

    status = dashboard.compute_build_status(portfolio, data_dir, at=at)

    assert "macro.json" in status["stale_files"]


@pytest.mark.parametrize("day, prior_brief, expected_due, stale", [
    # At the Monday fire ET is still Sunday, but the US session that night trades.
    ("2026-04-06", "2026-04-02", "2026-04-06", True),
    # At the Christmas fire ET is still the 24th; both exchanges close on the 25th.
    ("2026-12-25", "2026-12-24", "2026-12-24", False),
])
def test_brief_artifact_due_date_matches_producer_calendar(
    monkeypatch, tmp_path, day, prior_brief, expected_due, stale,
):
    from clawock import sessions

    at = datetime.fromisoformat(f"{day}T07:00:00+00:00")
    fire_at = datetime.fromisoformat(f"{day}T00:03:00+00:00")
    producer_runs = not all(sessions.brief_closed_reasons(sessions.hkt_today(fire_at)))
    assert producer_runs == (expected_due == day)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    written = datetime.fromisoformat(f"{prior_brief}T01:00:00+00:00").timestamp()
    os.utime(data_dir / "risk.json", (written, written))

    status = dashboard.compute_build_status(portfolio, data_dir, at=at)
    risk = next(row for row in status["files"] if row["name"] == "risk.json")

    assert risk["latest_due_at"] == f"{expected_due}T00:03:00+00:00"
    assert risk["stale"] is stale


def test_brief_artifact_turns_stale_after_next_required_fire(monkeypatch, tmp_path):
    # Tuesday's HK leg is closed too, but Tuesday's US session is open.
    at = datetime(2026, 4, 7, 7, 0, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    monday_commit = datetime(2026, 4, 6, 1, 0, tzinfo=timezone.utc).timestamp()
    os.utime(data_dir / "risk.json", (monday_commit, monday_commit))

    status = dashboard.compute_build_status(portfolio, data_dir, at=at)
    risk = next(row for row in status["files"] if row["name"] == "risk.json")

    assert risk["latest_due_at"] == "2026-04-07T00:03:00+00:00"
    assert risk["stale"] is True


@pytest.mark.parametrize("at, stale", [
    (datetime(2026, 8, 1, 6, 0, tzinfo=timezone.utc), False),    # Saturday
    (datetime(2026, 8, 3, 7, 0, tzinfo=timezone.utc), True),     # Monday 15:00 HKT
])
def test_benchmark_is_judged_by_the_brief_that_writes_it(monkeypatch, tmp_path, at, stale):
    """A flat 80h allowance outlasted the 72h weekend gap, so a Monday brief
    that never ran left Friday's benchmark reading fresh (#2539)."""
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    friday_brief = datetime(2026, 7, 31, 0, 5, tzinfo=timezone.utc)
    os.utime(data_dir / "benchmark.json",
             (friday_brief.timestamp(), friday_brief.timestamp()))

    status = dashboard.compute_build_status(portfolio, data_dir, at=at)
    row = next(row for row in status["files"] if row["name"] == "benchmark.json")

    assert row["freshness_mode"] == "scheduled_fire"
    assert row["stale"] is stale


def test_multiple_daily_fires_use_latest_due_schedule(monkeypatch, tmp_path):
    at = datetime(2026, 7, 31, 19, 0, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    after_early_fire = datetime(2026, 7, 30, 22, 0, tzinfo=timezone.utc)
    _stamp_scan(data_dir / "influencer_feed.json", after_early_fire)

    status = dashboard.compute_build_status(portfolio, data_dir, at=at)
    influencer = next(
        row for row in status["files"] if row["name"] == "influencer_feed.json"
    )

    assert influencer["latest_due_at"] == "2026-07-31T12:50:00+00:00"
    assert influencer["deadline_at"] == "2026-07-31T18:50:00+00:00"
    assert influencer["grace_hours"] == 6
    assert influencer["stale"] is True


def test_digest_uses_its_own_seven_hour_grace(monkeypatch, tmp_path):
    friday_commit = datetime(2026, 7, 31, 15, 15, tzinfo=timezone.utc)
    before_deadline = datetime(2026, 8, 3, 19, 59, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(
        monkeypatch, tmp_path, before_deadline
    )
    _stamp_scan(data_dir / "us_news_digest.json", friday_commit)

    before = dashboard.compute_build_status(portfolio, data_dir, at=before_deadline)
    row = next(r for r in before["files"] if r["name"] == "us_news_digest.json")
    assert row["latest_due_at"] == "2026-07-31T13:00:00+00:00"
    assert row["stale"] is False

    after_deadline = datetime(2026, 8, 3, 20, 1, tzinfo=timezone.utc)
    after = dashboard.compute_build_status(portfolio, data_dir, at=after_deadline)
    row = next(r for r in after["files"] if r["name"] == "us_news_digest.json")
    assert row["latest_due_at"] == "2026-08-03T13:00:00+00:00"
    assert row["deadline_at"] == "2026-08-03T20:00:00+00:00"
    assert row["stale"] is True


def test_scheduled_producer_stamp_boundary_and_missing_file(monkeypatch, tmp_path):
    at = datetime(2026, 8, 3, 2, 46, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    due = datetime(2026, 8, 2, 21, 45, tzinfo=timezone.utc)
    macro = data_dir / "macro.json"

    _stamp_scan(macro, due)
    exact = dashboard.compute_build_status(portfolio, data_dir, at=at)
    row = next(r for r in exact["files"] if r["name"] == "macro.json")
    assert row["stale"] is False

    _stamp_scan(macro, due - timedelta(seconds=1))
    one_second_old = dashboard.compute_build_status(portfolio, data_dir, at=at)
    row = next(r for r in one_second_old["files"] if r["name"] == "macro.json")
    assert row["stale"] is True

    macro.unlink()
    missing = dashboard.compute_build_status(portfolio, data_dir, at=at)
    row = next(r for r in missing["files"] if r["name"] == "macro.json")
    assert row["present"] is False
    assert row["stale"] is True
    assert "macro.json" in missing["stale_files"]


def _cron_python_weekdays(field):
    names = {name: i for i, name in enumerate(
        ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
    )}

    def cron_day(value):
        value = value.upper()
        if value in names:
            return names[value]
        number = int(value)
        return 6 if number in (0, 7) else number - 1

    if field == "*":
        return tuple(range(7))
    days = set()
    for part in field.split(","):
        start, sep, end = part.partition("-")
        if sep:
            first, last = cron_day(start), cron_day(end)
            if first <= last:
                days.update(range(first, last + 1))
            else:
                days.update(range(first, 7))
                days.update(range(0, last + 1))
        else:
            days.add(cron_day(start))
    return tuple(sorted(days))


def test_gha_freshness_registry_matches_workflow_crons():
    workflow_for_artifact = {
        "macro.json": "macro-scan.yml",
        "sentiment.json": "sentiment-scan.yml",
        "us_news_digest.json": "news-digest.yml",
        "influencer_feed.json": "influencer-scan.yml",
    }
    expected_graces = {
        "macro.json": [5],
        "sentiment.json": [6],
        "us_news_digest.json": [7],
        "influencer_feed.json": [6, 6],
    }

    scheduled = {
        name for name, policy in dashboard._FRESHNESS_POLICY.items()
        if policy.get("schedule")
    }
    assert scheduled - dashboard._BRIEF_FRESHNESS_ARTIFACTS == set(
        workflow_for_artifact
    )

    for artifact, workflow in workflow_for_artifact.items():
        text = (ROOT / ".github" / "workflows" / workflow).read_text()
        expressions = re.findall(
            r"^\s*-\s+cron:\s*['\"]([^'\"]+)['\"]\s*$", text, re.MULTILINE
        )
        assert len(expressions) == text.count("- cron:"), (
            f"unsupported cron syntax in {workflow}"
        )
        def _key(expression):
            minute, hour, dom, month, dow = expression.split()
            assert dom == month == "*"
            assert minute.isdigit() and hour.isdigit()
            return ("UTC", _cron_python_weekdays(dow), int(hour), int(minute))

        keys = [_key(expression) for expression in expressions]
        policy = dashboard._FRESHNESS_POLICY[artifact]["schedule"]
        expected = {
            (fire["timezone"], tuple(fire["weekdays"]), fire["hour"], fire["minute"])
            for fire in policy["fires"]
        }
        # Multi-tier workflows (the brief-fallback pattern): every declared
        # fire keeps a verbatim cron tier, but extra LATER same-day tiers are
        # allowed as idempotent retries. A retry must never move the freshness
        # expectation — on a low-drift day the primary already committed and
        # the retry no-ops, so demanding data newer than the retry would
        # false-red every calm day.
        missing = expected - set(keys)
        assert not missing, f"{artifact} lost its cron for {missing}"
        assert len(keys) == len(set(keys)), (
            f"{workflow}: duplicated identical cron tiers are always a typo"
        )
        extras = [key for key in keys if key not in expected]
        for _, weekdays, hour, minute in extras:
            earlier = [
                e for e in expected
                if e[1] == weekdays and (e[2], e[3]) < (hour, minute)
            ]
            assert earlier, (
                f"{workflow}: extra tier {(hour, minute)} on {weekdays} is not "
                f"a later same-day retry of a declared fire"
            )
        assert sorted(fire["grace_hours"] for fire in policy["fires"]) == (
            expected_graces[artifact]
        )


def test_brief_freshness_registry_matches_host_cron_contract():
    contract = json.loads((ROOT / "config" / "cron-schedules.json").read_text())
    job = next(job for job in contract["jobs"] if job["name"] == "盘前深度简报")

    assert job["schedule"] == {
        "kind": "cron",
        "expr": "3 8 * * 1-5",
        "tz": "Asia/Shanghai",
    }
    assert dashboard._BRIEF_FIRE == {
        "weekdays": (0, 1, 2, 3, 4),
        "hour": 8,
        "minute": 3,
        "grace_hours": 6,
        "timezone": "Asia/Shanghai",
        "required_when": "any_market_open",
    }


def test_dashboard_tooltip_distinguishes_schedule_deadlines_from_age_slas():
    renderer = (ROOT / "site" / "assets" / "js" / "dashboard.hero.js").read_text()
    block = renderer.split("// tooltip：逐文件年龄", 1)[1].split(
        "(ig.top || [])", 1
    )[0]

    assert "f.freshness_mode === 'scheduled_fire'" in block
    assert "f.deadline_at" in block
    assert "timeZone: 'Asia/Hong_Kong'" in block
    assert "HKT 前刷新" in block
    assert "/ SLA ${f.sla_hours}h" in block


def test_dashboard_market_tooltip_uses_canonical_quote_sessions():
    renderer = (ROOT / "site" / "assets" / "js" / "dashboard.hero.js").read_text()
    helper = renderer.split("function quoteSessionLabel", 1)[1].split(
        "// ── A2 系统健康卡", 1
    )[0]
    market_block = renderer.split("if (bs.markets)", 1)[1].split(
        "(wf.recent || [])", 1
    )[0]

    assert "market.oldest_quote_session" in helper
    assert "market.newest_quote_session" in helper
    assert "oldest === newest" in helper
    assert "${oldest} → ${newest}" in helper
    assert "行情会话未知" in helper
    assert "quoteSessionLabel(v)" in market_block
    assert "v.closed_today" in market_block
    assert "last_updated" not in market_block


@pytest.mark.parametrize("holdings", [[], [
    {"ticker": "ZERO", "name": "Z", "is_active": True, "current_value": 0.0},
]])
def test_hhi_empty_and_all_zero_books_have_zero_concentration(holdings):
    assert dashboard.compute_hhi(holdings) == {
        "hhi": 0,
        "top2": 0,
        "positions": [],
        "total": 0,
        "verdict": {"level": "healthy", "label": "健康"},
    }


def test_hhi_verdict_boundaries_are_strict_and_two_dimensional():
    assert dashboard.hhi_verdict(0.1499, 0.3999)["level"] == "healthy"
    assert dashboard.hhi_verdict(0.15, 0.3999)["level"] == "moderate"
    assert dashboard.hhi_verdict(0.2499, 0.60)["level"] == "concentrated"
    assert dashboard.hhi_verdict(0.3999, 0.75)["level"] == "danger"


def test_realized_unrealized_attribution_keeps_legs_native_and_converts_combined():
    portfolio = _portfolio(
        us={"holdings": [], "realized_pnl": 30.0, "total_pnl": -10.0},
        hk={"holdings": [], "realized_pnl": 80.0, "total_pnl": 20.0},
    )

    result = dashboard.compute_realized_vs_unrealized(portfolio, fx_rate=8.0)

    assert result["us"] == {"realized": 30.0, "unrealized": -10.0}
    assert result["hk"] == {"realized": 80.0, "unrealized": 20.0}
    assert result["combined_usd"] == {"realized": 40.0, "unrealized": -7.5}
    assert result["combined_usd"]["realized"] != 110.0  # never raw-sum USD + HKD


def test_realized_unrealized_all_zero_book_stays_zero():
    result = dashboard.compute_realized_vs_unrealized(_portfolio(), fx_rate=8.0)

    assert result["us"] == {"realized": 0.0, "unrealized": 0.0}
    assert result["hk"] == {"realized": 0.0, "unrealized": 0.0}
    assert result["combined_usd"] == {"realized": 0.0, "unrealized": 0.0}


def test_a_ledger_with_different_books_publishes_its_own_legs():
    """#262 slice 3 acceptance, in miniature: the leg shape comes from the ledger,
    not from this file. A workspace whose books are not `us_stocks`/`hk_stocks`
    still produces a payload — keyed by its own legs, denominated in its own base
    currency."""
    ledger = {"portfolios": {
        "jp_stocks": {"currency": "JPY", "holdings": [], "realized_pnl": 300.0,
                      "total_pnl": -100.0},
        "eu_stocks": {"currency": "EUR", "holdings": [], "realized_pnl": 80.0,
                      "total_pnl": 20.0},
    }}

    assert [leg.key for leg in dashboard.resolve_legs(ledger)] == ["jp", "eu"], (
        "publication order is the ledger's — the payload is serialized unsorted")

    result = dashboard.compute_realized_vs_unrealized(ledger, fx_rate=4.0)

    assert result["jp"] == {"realized": 300.0, "unrealized": -100.0}
    assert result["eu"] == {"realized": 80.0, "unrealized": 20.0}
    assert result["combined_jpy"] == {"realized": 320.0, "unrealized": -95.0}
    assert "us" not in result and "combined_usd" not in result


def test_a_book_without_a_declared_currency_is_never_combined():
    """The iron rule is that two currencies may not be added. A book that never
    said which currency it holds cannot be folded into a total, and the total
    must not be labelled as if it had — the per-leg values still publish."""
    ledger = {"portfolios": {
        "us_stocks": {"holdings": [], "realized_pnl": 30.0, "total_pnl": -10.0},
        "hk_stocks": {"currency": "HKD", "holdings": [], "realized_pnl": 80.0,
                      "total_pnl": 20.0},
    }}

    assert dashboard.leg_pair(ledger) == (None, None)

    result = dashboard.compute_realized_vs_unrealized(ledger, fx_rate=8.0)

    assert result["us"] == {"realized": 30.0, "unrealized": -10.0}
    assert result["hk"] == {"realized": 80.0, "unrealized": 20.0}
    assert result["combined"] == {"realized": None, "unrealized": None}
    assert "combined_" not in result, "an unlabelled currency must not become a key"


def test_capital_deployed_adds_cost_and_realized_without_compounding():
    portfolio = _portfolio(
        us={"holdings": [], "total_cost": 100.0, "realized_pnl": 20.0},
        hk={"holdings": [], "total_cost": 800.0, "realized_pnl": -80.0},
    )

    result = dashboard.compute_capital_deployed(portfolio, fx_rate=8.0)

    assert result["us"] == {"native": 120.0, "usd": 120.0}
    assert result["hk"] == {"native": 720.0, "usd": 90.0}
    assert result["combined_usd"] == 210.0


def test_sector_exposure_groups_values_within_each_currency_leg():
    portfolio = _portfolio(
        us={"holdings": [
            {"ticker": "NVDA", "shares": 1, "current_value": 60.0},
            {"ticker": "SOXL", "shares": 1, "current_value": 40.0},
            {"ticker": "EXIT", "shares": 0, "current_value": 900.0},
        ]},
        hk={"holdings": [
            {"ticker": "00100", "shares": 1, "current_value": 75.0},
            {"ticker": "03032", "shares": 1, "current_value": 25.0},
        ]},
    )

    result = dashboard.compute_sector_exposure(portfolio)

    assert result["us"] == [
        {"sector": "Semiconductor", "value": 60.0, "pct": 60.0, "tickers": ["NVDA"]},
        {"sector": "Semiconductor ETF", "value": 40.0, "pct": 40.0, "tickers": ["SOXL"]},
    ]
    assert result["hk"] == [
        {"sector": "AI / 大模型", "value": 75.0, "pct": 75.0, "tickers": ["00100"]},
        {"sector": "恒生科技 ETF", "value": 25.0, "pct": 25.0, "tickers": ["03032"]},
    ]


def test_leveraged_exposure_combined_total_is_fx_safe():
    portfolio = _portfolio(
        us={"holdings": [
            {"ticker": "PLTU", "shares": 1, "current_value": 100.0},
            {"ticker": "AAPL", "shares": 1, "current_value": 100.0},
        ]},
        hk={"holdings": [
            {"ticker": "07226", "shares": 1, "current_value": 800.0},
            {"ticker": "00100", "shares": 1, "current_value": 800.0},
        ]},
    )

    result = dashboard.compute_leveraged_etf_exposure(portfolio, fx_rate=8.0)

    assert result == {
        "us_pct": 50.0,
        "hk_pct": 50.0,
        "combined_pct": 50.0,
        "tickers": ["07226", "PLTU"],
    }


def test_today_ranges_uses_current_price_denominator_and_strict_top_n():
    portfolio = _portfolio(
        us={"holdings": [
            {"ticker": "A", "shares": 1, "day_high": 12, "day_low": 8, "current_price": 10},
            {"ticker": "FLAT", "shares": 1, "day_high": 5, "day_low": 5, "current_price": 5},
        ]},
        hk={"holdings": [
            {"ticker": "B", "shares": 1, "day_high": 21, "day_low": 19, "current_price": 20},
            {"ticker": "EXIT", "shares": 0, "day_high": 99, "day_low": 1, "current_price": 2},
        ]},
    )

    assert dashboard.compute_today_ranges(portfolio, top_n=1) == [{
        "ticker": "A",
        "region": "us",
        "high": 12.0,
        "low": 8.0,
        "current": 10.0,
        "range_pct": 40.0,
    }]


# ── the previous published payload as an explicit input (#262) ──────────────
#
# The merge is the one part of the output that does not come from the workspace,
# so what it took and where it came from have to be answerable. Since slice 2 it
# is also opt-in: a build reads a previously published payload only when a caller
# names the file.


def test_merge_takes_only_the_keys_whose_source_was_absent_and_names_them():
    out = {"anomalies": [], "status_banner": "fresh"}
    previous = {"anomalies": ["yesterday"], "status_banner": "stale", "totals": {"hk": 1}}

    taken = dashboard.merge_previous_payload(
        out, previous, {"anomalies": False, "status_banner": True})

    assert out["anomalies"] == ["yesterday"], "absent source must not blank the card"
    assert out["status_banner"] == "fresh", "a present source must win over the old payload"
    assert taken == ["anomalies"]
    assert "totals" not in out, "only the listed cards may come from the previous payload"


def test_an_absent_source_with_nothing_published_before_stays_absent():
    """The fallback is 'keep the last non-empty value', not 'invent one'."""
    out = {"anomalies": []}

    taken = dashboard.merge_previous_payload(out, {"anomalies": []}, {"anomalies": False})

    assert out["anomalies"] == []
    assert taken == []


def test_the_default_build_reads_no_previously_published_file():
    """Acceptance criterion for #262: no output depends on a previously published
    file unless that file is passed in explicitly. A bare invocation resolves to
    no source at all, so the merge is a no-op even where every sidecar is absent
    — which is what makes a workspace the complete input to a build."""
    assert dashboard.resolve_previous_source(dashboard.parse_args([])) is None
    assert dashboard.resolve_previous_source(dashboard.parse_args(["--no-previous"])) is None
    assert dashboard.resolve_previous_source(
        dashboard.parse_args(["--previous", "assets/data/dashboard.json"])
    ) == Path("assets/data/dashboard.json"), "a named file must still be honoured"

    out = {"anomalies": []}
    assert dashboard.load_previous_payload(None) == (None, False)
    assert dashboard.merge_previous_payload(out, None, {"anomalies": False}) == []
    assert out["anomalies"] == []


def test_a_missing_ledger_is_a_clean_exit_not_a_traceback(monkeypatch, capsys):
    """`main` turns an unbuildable input into the exit code the pre-push
    buildability gate and every postflight already read. Letting the exception
    escape would change a handled failure into a crash."""
    def no_ledger(*_args, **_kwargs):
        raise dashboard.MissingPortfolio("portfolio.json")

    monkeypatch.setattr(dashboard, "build_projection", no_ledger)

    assert dashboard.main([]) == 1
    assert "FATAL: portfolio.json missing" in capsys.readouterr().err


def test_a_ledger_of_the_wrong_shape_says_so_instead_of_claiming_it_is_missing(
    monkeypatch, capsys,
):
    """Both input failures exit 1, but they are not the same failure. Reporting a
    three-book ledger as "portfolio.json missing" would send whoever reads the
    gate looking for a file that is sitting right there."""
    def wrong_shape(*_args, **_kwargs):
        raise dashboard.UnsupportedLegShape(
            "portfolio.json must declare exactly two books, each with a currency; "
            "found [('us_stocks', 'USD'), ('hk_stocks', 'HKD'), ('jp_stocks', '')]")

    monkeypatch.setattr(dashboard, "build_projection", wrong_shape)

    assert dashboard.main([]) == 1
    err = capsys.readouterr().err
    assert "exactly two books" in err and "jp_stocks" in err
    assert "portfolio.json missing" not in err


def test_a_wrapper_card_is_not_restored_when_its_previous_items_were_empty():
    """peer_divergence is a dict that stays truthy after its items list empties;
    republishing that is not preservation, it is publishing an empty card as if
    it had been kept."""
    out = {"peer_divergence": {"as_of": "2026-08-04", "items": []}}
    usable = {"peer_divergence": lambda v: isinstance(v, dict) and bool(v.get("items"))}

    empty = dashboard.merge_previous_payload(
        out, {"peer_divergence": {"as_of": "2026-08-01", "items": []}},
        {"peer_divergence": False}, usable=usable)
    assert empty == []
    assert out["peer_divergence"]["as_of"] == "2026-08-04", "must not adopt an empty older card"

    filled = dashboard.merge_previous_payload(
        out, {"peer_divergence": {"as_of": "2026-08-01", "items": [{"ticker": "AAPL"}]}},
        {"peer_divergence": False}, usable=usable)
    assert filled == ["peer_divergence"]
    assert out["peer_divergence"]["items"] == [{"ticker": "AAPL"}]


def test_the_published_source_is_workspace_relative(monkeypatch, tmp_path):
    """Two publishers build this file — the live host and the brief-fallback
    Actions job. An absolute path would differ between them, and semantic_value()
    does not strip it, so the two would alternate a commit for no reader-visible
    change."""
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)

    assert dashboard.workspace_relative(
        tmp_path / "assets" / "data" / "dashboard.json") == "assets/data/dashboard.json"
    assert dashboard.workspace_relative(None) is None


def test_the_empty_case_is_recorded_so_never_fired_has_a_denominator(tmp_path, monkeypatch):
    """Telemetry answers 'has the merge fired in N days'. A line only on the
    interesting case would make silence ambiguous between 'did not fire' and
    'did not build'."""
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)
    (tmp_path / "memory" / ".tmp").mkdir(parents=True)

    at = datetime(2026, 8, 4, 12, 0, tzinfo=timezone.utc)
    dashboard.record_preservation(
        {"anomalies": True}, [], Path("dashboard.json"), "out.json", at=at)

    # Dated, because gc_sessions ages memory/.tmp out by whole-file mtime: one
    # append-only file would refresh its own mtime forever and never be collected.
    written = sorted(p.name for p in (tmp_path / "memory" / ".tmp").iterdir())
    assert written == ["preserve-absent-2026-08-04.jsonl"]

    line = json.loads((tmp_path / "memory" / ".tmp" / written[0]).read_text())
    assert line["preserved"] == []
    assert line["absent_sources"] == []
    assert line["previous_source"] == "dashboard.json"


def test_telemetry_never_creates_the_directory_or_raises(tmp_path, monkeypatch):
    """A fresh checkout has no memory/.tmp — measurement must not manufacture a
    workspace, and must never be able to fail a publish."""
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)

    dashboard.record_preservation({"anomalies": False}, ["anomalies"], None, "out.json")

    assert not (tmp_path / "memory").exists()


def test_anomaly_order_follows_the_ledger_not_the_brief_context():
    """The high-weight-loss loop appends to a list nothing sorts afterwards, so
    the order it iterates legs in IS the published order of the card.

    The brief-context happens to carry its concentration keys as `hk, us` — the
    reverse of the ledger. Reading legs off that dict looks equivalent and is
    invisible until both legs have an entry on the same day, which is exactly
    when the card would silently reorder.
    """
    brief_ctx = {"concentration": {  # deliberately hk-first, like the real file
        "hk": {"weights": [{"ticker": "09660", "weight_pct": 30.0}]},
        "us": {"weights": [{"ticker": "SOXL", "weight_pct": 30.0}]},
    }}
    us_h = [{"ticker": "SOXL", "pnl_percent": -15.0, "shares": 1}]
    hk_h = [{"ticker": "09660", "pnl_percent": -15.0, "shares": 1}]

    ordered = dashboard.extract_anomalies(
        brief_ctx, us_h, hk_h, leg_keys=["us", "hk"])
    tickers = [a["ticker"] for a in ordered if a["type"] == "high_weight_loss"]
    assert tickers == ["SOXL", "09660"], (
        "leg order must come from the ledger, not from the brief-context's dict")

    reversed_ledger = dashboard.extract_anomalies(
        brief_ctx, us_h, hk_h, leg_keys=["hk", "us"])
    assert [a["ticker"] for a in reversed_ledger
            if a["type"] == "high_weight_loss"] == ["09660", "SOXL"]


def test_anomaly_weight_is_the_one_the_concentration_card_prints():
    """The brief-context is written before the open. A same-day add left the
    anomaly card on the morning weight and the concentration card on the live
    one, a screen apart (#2349); the 25% threshold was judged on the old book."""
    brief_ctx = {"concentration": {"hk": {"weights": [
        {"ticker": "00100", "weight_pct": 57.8},
        {"ticker": "07226", "weight_pct": 24.0}]}}}
    hk_h = [{"ticker": "00100", "pnl_percent": -52.2},
            {"ticker": "07226", "pnl_percent": -36.8}]
    live = {"us": {"positions": []}, "hk": {"positions": [
        {"ticker": "00100", "weight": 0.5557},
        {"ticker": "07226", "weight": 0.3065}]}}

    rows = dashboard.extract_anomalies(
        brief_ctx, [], hk_h, leg_keys=["us", "hk"], concentration=live)
    assert [(a["ticker"], a["detail"]) for a in rows] == [
        ("00100", "weight 55.6% + pnl -52.2%"),
        ("07226", "weight 30.6% + pnl -36.8%"),
    ]


def test_a_risk_card_prints_the_loss_the_hard_stop_card_prints(monkeypatch, tmp_path):
    """#2986: the public row keeps pnl_percent at 2dp, and rounding that again
    at 1dp printed RKLX's -75.8503 as -75.8 while the hard-stop card, rounding
    the ledger once, printed -75.9 on the same page."""
    from clawock.portfolio.guardrail import _holding_pnl_pct

    (tmp_path / "assets" / "data").mkdir(parents=True)
    (tmp_path / "memory" / "snapshots").mkdir(parents=True)
    (tmp_path / "memory" / ".tmp").mkdir(parents=True)
    rklx = {"ticker": "RKLX", "shares": 10, "cost_basis": 49.69, "current_price": 12.0,
            "current_value": 120.0, "pnl_abs": -376.9, "pnl_percent": -75.8503,
            "trades": []}
    (tmp_path / "portfolio.json").write_text(json.dumps(_portfolio(us={"holdings": [rklx]})))
    (tmp_path / "memory" / ".tmp" / "brief-context-2026-10-15.json").write_text(
        json.dumps({"peer_scan": {"RKLX": {}}}))
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)

    payload = json.loads(dashboard.build_projection()["dashboard"])

    assert dashboard.trim_holding(rklx, "USD")["pnl_percent"] == -75.85
    assert _holding_pnl_pct(rklx) == -75.9
    assert [(a["type"], a["detail"]) for a in payload["anomalies"]] == [
        ("high_weight_loss", "weight 100.0% + pnl -75.9%"),
        ("leveraged_etf_stop", "leveraged ETF: pnl -75.9%"),
    ]


def _leg(bucket, key, currency):
    return dashboard.Leg(bucket=bucket, key=key, currency=currency)


def test_the_equity_series_follows_the_ledger_legs_not_us_and_hk():
    """#262 slice 3 acceptance for the snapshot chain: `load_snapshots` writes
    `<leg>_equity` / `<leg>_profit`, and the cards that read them back take the
    same leg list. A ledger of JPY and EUR books gets its own curves."""
    legs = [_leg("jp_stocks", "jp", "JPY"), _leg("eu_stocks", "eu", "EUR")]
    snapshots = [
        {"date": "2026-08-01", "jp_equity": 100.0, "eu_equity": 200.0,
         "jp_profit": 10.0, "eu_profit": 20.0},
        {"date": "2026-08-02", "jp_equity": 110.0, "eu_equity": 180.0,
         "jp_profit": 20.0, "eu_profit": 0.0},
    ]

    delta = dashboard.compute_delta(snapshots, legs=legs)
    assert set(delta) == {"jp", "eu"}
    assert delta["jp"]["today_pct"] == 10.0
    assert delta["eu"]["today_pct"] == -10.0

    dd = dashboard.compute_drawdown(snapshots, fx_rate=2.0, legs=legs)
    assert dd["jp"]["currency"] == "JPY"
    assert dd["eu"]["currency"] == "EUR"
    assert dd["combined"]["currency"] == "EUR", (
        "the combined equity series is denominated in the QUOTE leg's currency")
    assert dd["combined"]["fx_jpyeur"] == 2.0
    assert "us" not in dd and "combined_usd" not in dd


def test_the_legacy_drawdown_keys_keep_their_quote_leg_first_order():
    """`max_pct_30d_*` and `current_pct_*` have always been emitted quote-leg
    first — the reverse of every other block. The payload is serialized unsorted,
    so tidying that would rewrite the whole card for nothing a reader can see."""
    legs = [_leg("jp_stocks", "jp", "JPY"), _leg("eu_stocks", "eu", "EUR")]

    keys = list(dashboard.compute_drawdown([], legs=legs))

    assert keys[:4] == [
        "max_pct_30d_eu", "max_pct_30d_jp", "current_pct_eu", "current_pct_jp",
    ]
    assert keys[4:6] == ["jp", "eu"], "the per-leg block stays in ledger order"


def test_an_explicit_out_dir_keeps_the_generation_together(monkeypatch, tmp_path):
    """#262 slice 3 step 4. The manifest-listed outputs are one generation, so the thing
    that can actually break here is not "does --out-dir work" but "can a stray
    environment variable move one of the four somewhere else".

    The env redirects are inherited from whatever invoked the build —
    system_check sets one, the Actions validation jobs set others — so a caller
    that named a directory must win over all of them.
    """
    monkeypatch.setenv("BUILD_DASHBOARD_OUT", str(tmp_path / "env" / "dashboard.json"))
    monkeypatch.setenv("DECISION_AUDIT_OUT", str(tmp_path / "env" / "decision_audit.json"))
    monkeypatch.setenv("SHADOW_PORTFOLIO_OUT", str(tmp_path / "env" / "shadow.json"))

    paths = dashboard.resolve_output_paths(tmp_path / "cli")

    assert set(paths) == {"overview", "dashboard", "audit", "shadow", "trail"}
    assert {p.parent for p in paths.values()} == {tmp_path / "cli"}, (
        "an inherited redirect must not split one generation across two directories")
    assert sorted(p.name for p in paths.values()) == [
        "dashboard.json", "decision_audit.json", "decision_trail.json", "overview.json",
        "shadow_portfolio.json",
    ]


def test_without_an_out_dir_the_environment_redirects_still_hold(monkeypatch, tmp_path):
    """system_check's buildability gate redirects the write target so a *check*
    never mutates the published artifact. That behaviour predates --out-dir and
    has to survive it."""
    monkeypatch.setenv("BUILD_DASHBOARD_OUT", str(tmp_path / "check.json"))
    monkeypatch.delenv("DECISION_AUDIT_OUT", raising=False)
    monkeypatch.delenv("SHADOW_PORTFOLIO_OUT", raising=False)

    paths = dashboard.resolve_output_paths()

    assert paths["dashboard"] == tmp_path / "check.json"
    assert paths["overview"] == tmp_path / "overview.json", (
        "the siblings follow the redirected target, not the published directory")
    assert paths["audit"].parent == tmp_path
    assert paths["shadow"].parent == tmp_path


def test_a_named_previous_that_is_not_there_is_reported_not_swallowed(tmp_path, capsys):
    """#314. Both a workspace-only build and a build whose recovery file vanished
    end up with `preserved: []` — they are the same reading and opposite states.

    The one caller where `--previous` does anything is brief-fallback, whose whole
    job is recovery. So the day the path stops resolving — which is the day the
    outputs move off master — recovery stops silently, and the payload still looks
    healthy. This is what makes that visible.
    """
    payload, missing = dashboard.load_previous_payload(tmp_path / "gone.json")

    assert payload is None
    assert missing is True
    assert "does not exist" in capsys.readouterr().err

    present = tmp_path / "there.json"
    present.write_text('{"anomalies": ["kept"]}', encoding="utf-8")
    assert dashboard.load_previous_payload(present) == ({"anomalies": ["kept"]}, False)


def test_the_fresh_checkout_population_is_reported_by_its_only_producer():
    """#302's detector was "scan master's history for a build whose payload has a
    non-empty `build_status.previous_payload.preserved`". #314 replaced that
    history with a force-updated branch holding one generation, so the scan
    cannot be moved — only replaced.

    The replacement is better than what it replaced, and this pins it: the
    population has exactly ONE producer — `brief-fallback.yml`, the only caller
    where `--previous` does anything — so it reports on itself, on the run that
    did it, instead of a corpus scan days later. The host telemetry
    (`memory/.tmp/preserve-absent-*.jsonl`) is blind to this population by
    construction: a runner has no `memory/.tmp`.
    """
    workflow = (ROOT / ".github/workflows/brief-fallback.yml").read_text()

    assert "previous_payload" in workflow, (
        "brief-fallback no longer reports what the recovery restored; the "
        "fresh-checkout population is unobservable again")
    assert "GITHUB_STEP_SUMMARY" in workflow
    # It must run whether or not the build published, and must not be able to
    # fail the job — this is a record, not a gate. Recovering the cards is this
    # workflow's purpose, so doing it is not an error condition.
    report = workflow.split("Report which cards the recovery restored", 1)[1]
    assert "raise SystemExit(0)" in report.split("Commit + push", 1)[0], (
        "a missing payload must end the report, not fail the run")


# --- bear_case ticker resolution (#341) ------------------------------------
#
# `validate_insights` is the hallucination guard for the LLM-authored insights
# sidecar: a bear_case on a name that isn't in the book must never reach the
# public dashboard. On 2026-08-06 that guard also ate a legitimate paired thesis
# written as `RKLX+SPCH` — both real holdings — so a third of the day's bear
# cases vanished with no trace on the page. The guard is about membership, not
# formatting; these pin both halves of that distinction.

def _bear(ticker):
    return {"bear_cases": [{"ticker": ticker, "thesis": "levered pair unwinds together"}]}


def test_composite_bear_case_survives_when_every_component_is_held():
    out = dashboard.validate_insights(_bear("RKLX+SPCH"), {"RKLX", "SPCH", "00100"})
    assert [c["ticker"] for c in out["bear_cases"]] == ["RKLX+SPCH"]


def test_composite_bear_case_is_dropped_when_any_component_is_unknown():
    """The guard must not weaken: one fabricated leg poisons the whole entry."""
    out = dashboard.validate_insights(_bear("RKLX+NVDA"), {"RKLX", "SPCH"})
    assert out["bear_cases"] == []


def test_single_ticker_bear_case_membership_is_unchanged():
    known = {"RKLX", "SPCH"}
    assert dashboard.validate_insights(_bear("RKLX"), known)["bear_cases"][0]["ticker"] == "RKLX"
    assert dashboard.validate_insights(_bear("NVDA"), known)["bear_cases"] == []


def test_the_published_fx_says_when_its_cache_is_old_or_missing(
        monkeypatch, tmp_path, capsys):
    """The publisher read `.cache/fx_rate.json` raw, so a rate the daily refresh
    had stopped updating and no rate at all were both published without a mark
    (#1781). It stays offline — the cache is still served — but says so."""
    import os
    import time

    (tmp_path / "assets" / "data").mkdir(parents=True)
    (tmp_path / "memory" / "snapshots").mkdir(parents=True)
    (tmp_path / "portfolio.json").write_text(json.dumps(_portfolio()))
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)

    missing = json.loads(dashboard.build_projection()["dashboard"])["fx"]
    assert missing["usdhkd"] is None and missing["warning"]
    assert "USDHKD cache missing" in capsys.readouterr().err

    cache = tmp_path / ".cache" / "fx_rate.json"
    cache.parent.mkdir()
    cache.write_text(json.dumps({"rate": 7.8434, "source": "Frankfurter",
                                 "fetched_at": "2026-09-18T00:03:31+00:00"}))
    old = time.time() - (dashboard.fx_rates.STALE_READ_HOURS + 2) * 3600
    os.utime(cache, (old, old))

    stale = json.loads(dashboard.build_projection()["dashboard"])["fx"]
    assert stale["usdhkd"] == 7.8434
    assert stale["stale"] is True and stale["warning"]
    assert stale["source"] == "Frankfurter"


def test_gold_dca_freshness_is_judged_by_its_own_stamp_not_the_file_mtime(monkeypatch, tmp_path):
    # #2268: portfolio.json's mtime is moved by the HK/US refreshers all day.
    at = datetime(2026, 8, 3, 2, 30, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)

    def gold_row(last_updated):
        portfolio["gold_dca"] = {"nav_date": "2026-07-31", "last_updated": last_updated}
        (tmp_path / "portfolio.json").write_text(json.dumps(
            {"gold_dca": {"nav_date": "2000-01-01", "last_updated": "2000-01-01T00:00:00Z"}}))
        os.utime(tmp_path / "portfolio.json", (at.timestamp(), at.timestamp()))
        status = dashboard.compute_build_status(portfolio, data_dir, at=at)
        return status, next(r for r in status["files"]
                            if r["name"] == "portfolio.json#gold_dca")

    status, fresh = gold_row("2026-08-01T15:50:54Z")
    assert fresh["stale"] is False and "portfolio.json#gold_dca" not in status["stale_files"]
    status, frozen = gold_row("2026-07-20T15:50:54Z")
    assert frozen["stale"] is True and "portfolio.json#gold_dca" in status["stale_files"]


def test_the_price_series_is_session_closes_not_file_dated_snapshots(monkeypatch, tmp_path):
    # #2301: a closed day repeats the last close across two snapshot files, so
    # the newest heat cell read 0.0% for a session the table above put at +3.65%.
    (tmp_path / "memory" / "bars").mkdir(parents=True)
    (tmp_path / "memory" / "bars" / "00100.json").write_text(json.dumps({"bars": {
        "2026-09-28": {"close": 250.2}, "2026-09-29": {"close": 241.4},
        "2026-09-30": {"close": 250.2}}}))
    # The book whose legs the series is built over is this workspace's own.
    (tmp_path / "portfolio.json").write_text(json.dumps({"portfolios": {"hk_stocks": {"holdings": [
        {"ticker": "00100"}, {"ticker": "NOBARS"}]}}}))
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)
    paths = []
    for day, price, prev in (("2026-09-29", 241.4, 250.2), ("2026-09-30", 250.2, 241.4),
                             ("2026-10-01", 250.2, 241.4)):
        path = tmp_path / f"{day}.json"
        path.write_text(json.dumps({"portfolios": {"hk_stocks": {"holdings": [
            {"ticker": "00100", "current_price": price, "prev_close": prev},
            {"ticker": "NOBARS", "current_price": price, "prev_close": prev}]}}}))
        paths.append(str(path))

    series = dashboard.build_holdings_history(paths, days=3)

    assert series["00100"] == [250.2, 241.4, 250.2], "ends on prev_close → current"
    assert series["NOBARS"] == [241.4, 250.2, 250.2], "no bars: the snapshot series stays"
    assert dashboard._session_close_series(
        "00100", {"current_price": 250.2, "prev_close": 241.4}, 8
    ) == [250.2, 241.4, 250.2], "short canonical history still wins"


    # Mid-session: the quote is newer than the last stored close.
    live = tmp_path / "2026-10-02.json"
    live.write_text(json.dumps({"portfolios": {"hk_stocks": {"holdings": [
        {"ticker": "00100", "current_price": 255.0, "prev_close": 250.2}]}}}))
    assert dashboard.build_holdings_history(paths[1:] + [str(live)], days=3)["00100"] == [
        241.4, 250.2, 255.0]


def test_delta_today_ignores_previous_intraday_value():
    rows = [_cash_row("2026-10-01", 10000, 0),
            _cash_row("2026-10-02", 3393.44, 574.36)]
    rows[-1]["hk_today_change"] = 116.88
    assert dashboard.compute_delta(rows)["hk"]["today_pct"] == 3.04
    rows[0]["hk_total_value"] = 2
    assert dashboard.compute_delta(rows)["hk"]["today_pct"] == 3.04


def test_delta_calendar_windows_with_weekend_gaps():
    rows = [_cash_row("2026-09-02", 100, 0),
            _cash_row("2026-09-23", 110, 0),
            _cash_row("2026-09-25", 120, 0),
            _cash_row("2026-10-02", 130, 0)]
    result = dashboard.compute_delta(rows)["hk"]
    assert result["7d_pct"] == 8.33
    assert result["30d_pct"] == 30.0


def test_snapshot_cash_flows_use_ledger_numeric_coercion(tmp_path, monkeypatch):
    from types import SimpleNamespace
    snapshots = tmp_path / 'memory' / 'snapshots'
    snapshots.mkdir(parents=True)
    book = {'total_current_value': 100, 'cash_hkd': 30000,
            'cash_adjustments': [{'amount': '30000'}, {'amount': 'unreadable'}, None]}
    (snapshots / '2026-07-07.json').write_text(json.dumps({'portfolios': {'hk_stocks': book}}))
    monkeypatch.setattr(dashboard, 'WS_ROOT', tmp_path)
    monkeypatch.setattr(dashboard, '_canonical_ledger', lambda: {})
    monkeypatch.setattr(dashboard, '_ledger_legs', lambda: [SimpleNamespace(key='hk', bucket='hk_stocks', currency='HKD')])
    assert dashboard.load_snapshots()[0]['hk_flows'] == 30000


def test_the_snapshot_of_the_books_own_day_is_read_from_that_book(tmp_path, monkeypatch):
    """Between postflights only the publisher runs; the day's snapshot file is
    an older copy of the book its totals came from (#3006)."""
    snapshots = tmp_path / 'memory' / 'snapshots'
    snapshots.mkdir(parents=True)

    def doc(stamp, value, change):
        return {'last_updated': stamp, 'portfolios': {
            'us_stocks': {'currency': 'USD', 'total_current_value': 10},
            'hk_stocks': {'currency': 'HKD', 'total_current_value': value,
                          'today_total_change': change}}}

    (snapshots / '2026-10-15.json').write_text(json.dumps(doc('2026/10/15 16:10 HKT', 50720.4, 0)))
    (snapshots / '2026-10-16.json').write_text(json.dumps(doc('2026/10/16 09:33 HKT', 53169.6, 2449.2)))
    monkeypatch.setattr(dashboard, 'WS_ROOT', tmp_path)
    live = doc('2026/10/16 09:39 HKT', 52939.2, 2218.8)

    rows = dashboard.load_snapshots(live_book=live)
    assert [(r['date'], r['hk_total_value'], r['hk_today_change']) for r in rows] == [
        ('2026-10-15', 50720.4, 0), ('2026-10-16', 52939.2, 2218.8)]
    # A book that has moved on to a day with no snapshot yet leaves history alone.
    live['last_updated'] = '2026/10/17 09:39 HKT'
    assert dashboard.load_snapshots(live_book=live)[-1]['hk_total_value'] == 53169.6


def test_narrative_exposure_numbers_must_match_the_same_book():
    data = {
        'hidden_concentration': {'headline': '中国 AI 集中', 'factor': 'AI',
            'exposure_pct': 57.79, 'detail': '中国 AI 45.13% / 恒生科技 50.27%'},
        'bear_cases': [{'ticker': 'MINIMAX', 'thesis': '仓位占比 45.13% 偏高'}],
    }
    weights = [57.79, 36.33, 8.28]
    bad = dashboard.validate_insights(data, {'MINIMAX'}, weights=weights)
    assert bad['hidden_concentration'] is None
    assert bad['bear_cases'] == []
    data['hidden_concentration']['detail'] = '中国 AI 57.79% / 恒生科技 36.33%'
    data['bear_cases'][0]['thesis'] = '仓位占比 57.79% 偏高'
    good = dashboard.validate_insights(data, {'MINIMAX'}, weights=weights)
    assert good['hidden_concentration']['exposure_pct'] == 57.79
    assert len(good['bear_cases']) == 1
    # Business-growth hypotheses are not portfolio exposure claims.
    data['bear_cases'][0]['thesis'] = '若营收增长低于 20%，则需重审估值'
    assert dashboard.validate_insights(data, {'MINIMAX'}, weights=weights)['bear_cases']


@pytest.mark.parametrize("asof", ["2026-09-30", None, ""])
def test_delta_today_does_not_repeat_unverified_session_pnl(asof):
    rows = [_cash_row("2026-09-30", 10000, 0),
            _cash_row("2026-10-01", 10000, 500)]
    rows[-1].update(hk_asof=asof, hk_today_change=1324.8, hk_flows=500)
    assert dashboard.compute_delta(rows)["hk"]["today_pct"] is None


def test_delta_today_does_not_label_overnight_us_session_today():
    rows = [{"date": "2026-10-03", "us_asof": "2026-10-02",
             "us_total_value": 1000, "us_cash": 100, "us_today_change": 50}]
    assert dashboard.compute_delta(rows)["us"]["today_pct"] is None


def test_delta_stale_session_does_not_fallback_to_asset_changes():
    rows = [_cash_row("2026-09-30", 10000, 0),
            _cash_row("2026-10-01", 11000, 0)]
    rows[-1]["hk_asof"] = "2026-09-30"
    assert dashboard.compute_delta(rows)["hk"]["today_pct"] is None


def test_leg_exposure_claims_do_not_confuse_return_percentages():
    thesis = '占港股段55.57%，近6个月-74.7%、3个月-27.8%，52周位置5.5%'
    data = {'bear_cases': [{'ticker': 'MINIMAX', 'thesis': thesis}]}
    assert dashboard.validate_insights(data, {'MINIMAX'}, weights=[55.57])['bear_cases']
    data['bear_cases'][0]['thesis'] = thesis.replace('55.57', '57.8')
    assert not dashboard.validate_insights(data, {'MINIMAX'}, weights=[55.57])['bear_cases']


def test_a_weight_written_number_first_is_still_reconciled():
    # #2640: the 2026-10-05 SPCH card; the same payload's concentration was 87.93.
    pool = [1.35, 3.83, 30.82, 87.93]
    check = lambda thesis: dashboard.validate_insights(  # noqa: E731
        {'bear_cases': [{'ticker': 'SPCH', 'thesis': thesis}]}, {'SPCH'}, weights=pool)['bear_cases']
    assert not check('z20 +2.53 的极端超买里，86.64% 单名占比下一次回吐就直接打在美股段上')
    assert check('z20 +2.53 的极端超买里，87.93% 单名占比下一次回吐就直接打在美股段上')
    assert not check('86.64% 的美股段占比过高')
    # #2669: the 2026-10-06 card dropped 「占比」 and kept only 「单名」.
    assert check('单名 87.93%、美股 β 4.43，2x 每日重置')
    assert not check('单名 86.64%、美股 β 4.43，2x 每日重置')
    assert not check('86.64% 单名，2x 每日重置')
    # Returns, volatility and decay in the same cards are not weights.
    assert check('5 日 -13.0% 落后智谱 -1.88% 十一个百分点，叠加 99.7% 年化波动')
    assert check('衰减在横盘里每月白付 0.3%，回本门槛却随标的下跌从 26.9% 一路抬')
    assert check('年化波动 99.7%，仓位过重')


def test_intraday_status_has_one_truncation_contract(tmp_path):
    from clawock.harness.intraday_postflight import normalize_intraday_insights
    data = {'status_banner': '板' * 200, 'movers': {'MINIMAX': '归' * 150}}
    path = tmp_path / 'insights.json'
    path.write_text(json.dumps(data))
    assert normalize_intraday_insights(path)
    saved = json.loads(path.read_text())
    published = dashboard.validate_intraday_insights(data, {'MINIMAX'})
    assert saved['status_banner'] == published['status_banner'] == '板' * 160
    assert saved['movers'] == published['movers'] == {'MINIMAX': '归' * 120}


def test_restore_stage_restores_absent_cards_and_rederives_what_belongs_to_this_book():
    """The restore phase on its own: absent cards come back, but numbers of the
    previous book do not (#430, #2353). It used to be reachable only through a
    whole `build_projection` run."""
    previous = {
        "anomalies": [{"type": "high_weight_loss", "ticker": "OLD", "weight": 0.9},
                      {"type": "leveraged_etf_stop", "ticker": "SPCH", "detail": "old stop"},
                      {"type": "peer_gap", "ticker": "00100"}],
        "market_context": {"data_as_of": "prev"},
        "peer_divergence": {"as_of": "2026-10-02", "items": [{"ticker": "00100"}]},
        "workflow_outcomes": {"counts": {"success": 1}},
    }
    out = {"anomalies": [], "market_context": None, "workflow_outcomes": {"counts": {"success": 3}},
           "peer_divergence": {"as_of": "", "items": []}, "concentration": {},
           "bear_cases": [], "hidden_concentration": None, "behavioral_review": None}
    presence = {"anomalies": False, "market_context": False, "peer_divergence": False,
                "workflow_outcomes": True}

    preserved = dashboard._restore_previous_cards(
        out, previous, presence, {"portfolios": {}}, [], [], set(), [])

    assert sorted(preserved) == ["anomalies", "market_context", "peer_divergence"]
    assert out["market_context"] == {"data_as_of": "prev"}
    assert out["peer_divergence"]["items"] == [{"ticker": "00100"}]
    # A card this build did compute is not replaced by the previous one.
    assert out["workflow_outcomes"] == {"counts": {"success": 3}}
    # The brief-derived entry is restored; the previous book's weight entry is not.
    assert out["anomalies"] == [{"type": "peer_gap", "ticker": "00100"}]


def _hidden(basis, pct, detail):
    card = {'headline': '名义分散，实际同一条因子', 'factor': '恒科 + 中国 AI',
            'exposure_pct': pct, 'detail': detail}
    if basis:
        card['basis'] = basis
    return {'hidden_concentration': card}


def test_a_hidden_concentration_card_is_checked_against_the_basis_it_declares():
    """One leg, two partitions (#2560): market value says 57.79 / 36.33 / 5.88, look-through
    says 50.27 / 45.13 / 4.6. A card is held to the one it names, an integer is a rounded
    sum of that basis's buckets, and a card that names none cannot be published."""
    values = {'market_value': [57.79, 36.33, 5.88, 94.12, 63.67, 42.21, 100.0],
              'lookthrough': [50.27, 45.13, 4.6, 95.4, 54.87, 49.73, 100.0]}
    check = lambda data: dashboard.validate_insights(  # noqa: E731
        data, set(), weights=values['market_value'], basis_values=values)['hidden_concentration']

    through = check(_hidden('lookthrough', 95, '穿透后恒生科技 50.27% 加中国 AI 45.13%，合计 95.4%'))
    assert through['basis'] == 'lookthrough' and through['exposure_pct'] == 95
    market = check(_hidden('market_value', 94, 'AI 大模型 57.79% 加恒生科技 ETF 36.33%'))
    assert market['basis'] == 'market_value'
    # The other basis's numbers do not pass, however close a market weight happens to sit.
    assert check(_hidden('market_value', 95, '恒生科技 50.27% 加中国 AI 45.13%')) is None
    assert check(_hidden('lookthrough', 94, 'AI 大模型 57.79% 加恒生科技 ETF 36.33%')) is None
    # An invented figure, a figure from no projection, and a card without a basis are all dropped.
    assert check(_hidden('lookthrough', 88, '恒生科技 50.27% 加中国 AI 45.13%')) is None
    assert check(_hidden('lookthrough', 95, '00100 占 37.2% 权重却吃 54.7% 风险')) is None
    assert check(_hidden(None, 95, '恒生科技 50.27% 加中国 AI 45.13%')) is None
    assert check(_hidden('gross', 95, '恒生科技 50.27% 加中国 AI 45.13%')) is None


def test_basis_vocabularies_come_from_the_two_projections_of_the_same_book():
    portfolio = {'portfolios': {
        'hk_stocks': {'holdings': [
            {'ticker': '00100', 'shares': 10, 'current_value': 6000.0},
            {'ticker': '07226', 'shares': 10, 'current_value': 4000.0}]},
        'us_stocks': {'holdings': []}}}
    payload = {'sector_exposure': {'hk': [{'sector': 'a', 'pct': 60.0}, {'sector': 'b', 'pct': 40.0}]},
               'concentration': {'hk': {'positions': [{'weight': 0.6}, {'weight': 0.4}]}},
               'leveraged_etf': {'hk_pct': 40.0}}
    values = dashboard.insight_basis_values(payload, portfolio)

    # 07226 is a 2x product: 4000 of capital is 8000 of notional, 8000/14000 = 57.14%.
    assert 57.14 in values['lookthrough'] and 42.86 in values['lookthrough']
    assert 57.14 not in values['market_value']
    assert {60.0, 40.0, 100.0} <= set(values['market_value'])


def test_a_mover_note_carries_the_time_it_was_written(monkeypatch):
    # #2641: the row is recomputed every refresh, the note is the sidecar's.
    sidecar = {'status_banner': '盘中平稳', 'movers': {'SPCX': '现价 167.07 在当日高位'},
               'generated_at': '2026-10-05T18:33:55Z', '_source': 'intraday-insights-2026-10-06.json'}
    monkeypatch.setattr(dashboard, 'load_tmp_sidecar',
                        lambda name, **kwargs: sidecar if name == 'intraday-insights' else {})
    monkeypatch.setattr(dashboard, 'intraday_status_outlived', lambda *args, **kwargs: False)
    holding = {'ticker': 'SPCX', 'shares': 1, 'current_price': 171.09, 'current_value': 171.09}
    portfolio = {'portfolios': {'us_stocks': {'holdings': [holding]}, 'hk_stocks': {'holdings': []}}}
    out = {'today_movers': [{'ticker': 'SPCX', 'current_price': 171.09},
                            {'ticker': 'SPCH', 'current_price': 12.74}]}

    dashboard._narrative_cards(out, {}, portfolio, [holding], [], {}, 7.8)

    noted, bare = out['today_movers']
    assert noted['note'] == '现价 167.07 在当日高位'
    assert noted['note_at'] == '2026-10-05T18:33:55Z'
    assert 'note' not in bare and 'note_at' not in bare


def test_an_intraday_banner_ends_with_the_session_it_was_written_in():
    """#3009: written 14:34 ET, published 09:40 HKT beside the US close."""
    at = datetime(2026, 10, 16, 1, 40, 6, tzinfo=timezone.utc)
    assert dashboard.intraday_status_outlived('2026-10-15T18:34:11Z', at=at)
    # Inside the session it was written in it stands, however long ago.
    assert not dashboard.intraday_status_outlived('2026-10-15T13:40:00Z', at=datetime(
        2026, 10, 15, 19, 55, tzinfo=timezone.utc))
    assert not dashboard.intraday_status_outlived(
        '2026-10-16T03:35:41Z', at=datetime(2026, 10, 16, 7, 50, tzinfo=timezone.utc))
    # The HK close settles; the 11:35 HKT banner is that session's.
    assert dashboard.intraday_status_outlived(
        '2026-10-16T03:35:41Z', at=datetime(2026, 10, 16, 9, 5, tzinfo=timezone.utc))
    for unknown in (None, '', 'yesterday', '2026-10-16T03:35:41'):
        assert dashboard.intraday_status_outlived(unknown, at=at)


def test_an_outlived_intraday_banner_is_not_published(monkeypatch):
    sidecar = {'status_banner': '今日账面主要亏在两倍腿 RKLX -19.7% 与 SPCH -7.5%。',
               'movers': {'RKLX': '两倍腿 -19.7%'}, 'generated_at': '2026-10-15T18:34:11Z',
               '_source': 'intraday-insights-2026-10-16.json'}
    monkeypatch.setattr(dashboard, 'load_tmp_sidecar',
                        lambda name, **kwargs: dict(sidecar) if name == 'intraday-insights' else {})
    holding = {'ticker': 'RKLX', 'shares': 1, 'current_price': 10.0, 'current_value': 10.0}
    portfolio = {'portfolios': {'us_stocks': {'holdings': [holding]}, 'hk_stocks': {'holdings': []}}}
    out, presence = {'today_movers': [{'ticker': 'RKLX', 'current_price': 10.0}]}, {}

    dashboard._narrative_cards(out, presence, portfolio, [holding], [], {}, 7.8)

    assert out['status_banner'] is None
    assert out['status_banner_meta']['stale'] is True
    assert 'note' not in out['today_movers'][0]
    # Present but outlived: the previous payload's banner is not restored either.
    assert presence['status_banner'] is True


@pytest.mark.parametrize('shares', [100, '100', 'invalid', None, '0'])
def test_dashboard_share_reads_keep_ledger_value_and_do_not_crash(shares):
    import copy
    from clawock import sessions as trading_calendar
    from clawock.portfolio import risk
    from clawock.market_data.calendar import us_earnings_tickers
    holding = {'ticker': 'MSFU', 'shares': shares, 'current_value': 1000,
               'current_price': 10, 'cost_basis': 10, 'trades': [],
               'data_source': 'Nasdaq API Jul 24, 2026 16:00 ET'}
    portfolio = _portfolio(us={'holdings': [holding]})
    before = copy.deepcopy(portfolio)
    active = shares in (100, '100')
    assert dashboard.trim_holding(holding, 'USD')['is_active'] == active
    status = dashboard._market_leg_freshness(
        portfolio['portfolios']['us_stocks'], 'us',
        trading_calendar,
        at=datetime(2026, 7, 24, 17, 0, tzinfo=ZoneInfo('America/New_York')))
    assert ('MSFU' in status['quote_sessions']) == active
    assert bool(risk.active_holdings(portfolio, 'us_stocks')) == active
    assert risk._shares_on(holding, '2026-07-24') == (100 if active else 0)
    assert bool(us_earnings_tickers(portfolio)) == active
    assert dashboard.compute_guardrail_outputs(portfolio, risk={})['risk_guardrail'].get('computed') is not False
    assert portfolio == before


# kcn's 2026-10-11 card: the deepest decline (06-17 high → 07-29 low) had been
# regained, profit then made a new high on 10-06 and fell back. One recovery
# number was measured against the old bracket and labelled as the new high.
_NEW_HIGH_THEN_PULLBACK = [
    ("2026-06-17", 1865.66),   # high the deepest decline started from
    ("2026-07-29", -21.05),    # its low
    ("2026-10-05", 1990.00),   # first close back over that high
    ("2026-10-06", 2420.77),   # new all-time high
    ("2026-10-08", 1800.00),   # low of the decline in progress
    ("2026-10-09", 1870.33),
]


def _says_back_at_the_high(block):
    """True when a reader of `block` is told the high has been regained."""
    open_dd = block["open_dd"]
    return (block["from_peak_abs"] >= 0 or open_dd["status"] == "none"
            or (open_dd["recovery_pct"] or 0) >= 100)


def test_below_the_high_and_recovered_cannot_both_be_published():
    result = dashboard._profit_extremes(_NEW_HIGH_THEN_PULLBACK)
    deepest, open_dd = result["deepest_dd"], result["open_dd"]

    assert result["from_peak_abs"] == -550.44
    # The decline in progress is measured from the same high as that gap…
    assert open_dd["peak"] == result["peak"] == {"value": 2420.77, "date": "2026-10-06"}
    assert open_dd["to_peak_abs"] == result["from_peak_abs"]
    assert open_dd["trough"] == {"value": 1800.0, "date": "2026-10-08"}
    assert open_dd["depth_abs"] == -620.77
    # …so it reads 11%, not the 100% the old bracket produced.
    assert open_dd["status"] == "recovering"
    assert open_dd["recovery_pct"] == 11.33
    assert open_dd["reclaimed_date"] is None

    # The deepest decline is a different, settled question with its own bracket.
    assert deepest["peak"] == {"value": 1865.66, "date": "2026-06-17"}
    assert deepest["trough"] == {"value": -21.05, "date": "2026-07-29"}
    assert deepest["status"] == "reclaimed"
    assert deepest["reclaimed_date"] == "2026-10-05"
    # Today is over that episode's own start high, and the overflow is kept.
    assert deepest["recovery_pct"] == 100.25
    assert deepest["to_peak_abs"] == 4.67


def test_reclaimed_deepest_decline_can_sit_back_under_its_own_high():
    result = dashboard._profit_extremes(
        _NEW_HIGH_THEN_PULLBACK + [("2026-10-12", 1500.0)])
    deepest, open_dd = result["deepest_dd"], result["open_dd"]

    assert deepest["status"] == "reclaimed"
    assert deepest["to_peak_abs"] == -365.66 and deepest["recovery_pct"] == 80.62
    assert open_dd["status"] == "at_trough" and open_dd["recovery_pct"] == 0.0
    assert open_dd["to_peak_abs"] == result["from_peak_abs"] == -920.77


def test_new_high_reanchors_the_open_decline():
    series = _NEW_HIGH_THEN_PULLBACK[:4]
    at_high = dashboard._profit_extremes(series)
    assert at_high["from_peak_abs"] == 0.0
    assert at_high["open_dd"]["status"] == "none"
    assert at_high["open_dd"]["recovery_pct"] is None

    after = dashboard._profit_extremes(series + [("2026-10-07", 2400.0)])
    assert after["open_dd"]["peak"]["date"] == "2026-10-06"
    assert after["open_dd"]["status"] == "at_trough"
    assert after["deepest_dd"] == at_high["deepest_dd"] | {
        "to_peak_abs": 534.34, "recovery_pct": 128.32}


def test_unrecovered_deepest_decline_is_the_open_one_even_below_zero():
    # HK leg shape: the high itself is a loss, and the series never comes back.
    result = dashboard._profit_extremes([
        ("d1", -20000.0), ("d2", -13820.68), ("d3", -50304.24), ("d4", -48309.84),
    ])

    assert result["max_dd_pct"] is None and result["current_dd_pct"] is None
    assert result["deepest_dd"] == result["open_dd"]
    assert result["open_dd"]["status"] == "recovering"
    assert result["open_dd"]["recovery_pct"] == 5.47      # 1994.40 / 36483.56
    assert result["open_dd"]["to_peak_abs"] == result["from_peak_abs"] == -34489.16
    # Money over money: shifting the whole series does not change the share.
    shifted = dashboard._profit_extremes([
        ("d1", 80000.0), ("d2", 86179.32), ("d3", 49695.76), ("d4", 51690.16)])
    assert shifted["open_dd"]["recovery_pct"] == 5.47


def test_drawdown_contract_never_pairs_a_gap_with_a_recovered_reading():
    import random
    from clawock.publish.artifacts import _assert_drawdown_episodes

    rng = random.Random(20261011)
    for _ in range(400):
        level, series = rng.uniform(-500, 500), []
        for day in range(rng.randint(1, 40)):
            level += rng.choice([-1, 1]) * rng.choice([0.0, 0.01, 5.0, 80.0, 400.0])
            series.append((f"d{day:02d}", round(level, 2)))
        equity = [(d, v + 5000.0) for d, v in series]
        blocks = {"us": dashboard._series_extremes(equity),
                  "profit": {"us": dashboard._profit_extremes(series)}}
        for block in (blocks["us"], blocks["profit"]["us"]):
            below = block["from_peak_abs"] < 0
            assert below != _says_back_at_the_high(block), (series, block)
            deepest = block["deepest_dd"]
            # Today can never be under the deepest low: that would be the new deepest.
            assert deepest["recovery_pct"] is None or deepest["recovery_pct"] >= 0
        _assert_drawdown_episodes({"drawdown": blocks})


def test_publish_gate_rejects_a_recovered_reading_under_the_high():
    from clawock.publish.artifacts import _assert_drawdown_episodes

    block = dashboard._profit_extremes(_NEW_HIGH_THEN_PULLBACK)
    _assert_drawdown_episodes({"drawdown": {"profit": {"us": block}}})
    _assert_drawdown_episodes({"drawdown": {"us": None, "profit": {"basis": "x"}}})

    # The defect as it shipped: the open reading taken from the deepest bracket.
    wrong = dict(block, open_dd=dict(block["deepest_dd"], recovery_pct=100.0))
    with pytest.raises(AssertionError, match="same high"):
        _assert_drawdown_episodes({"drawdown": {"profit": {"us": wrong}}})
    wrong = dict(block, open_dd=dict(block["open_dd"], recovery_pct=100.0))
    with pytest.raises(AssertionError, match="under the high"):
        _assert_drawdown_episodes({"drawdown": {"profit": {"us": wrong}}})


def test_compute_drawdown_publishes_both_episodes_for_every_leg_and_basis():
    from types import SimpleNamespace

    snapshots = [
        {"date": d, "us_equity": 5000 + v, "us_profit": v,
         "hk_equity": 60000 - v, "hk_profit": -v - 100}
        for d, v in _NEW_HIGH_THEN_PULLBACK
    ]
    legs = [SimpleNamespace(key="hk", currency="HKD"),
            SimpleNamespace(key="us", currency="USD")]
    result = dashboard.compute_drawdown(snapshots, fx_rate=7.8, legs=legs)

    for block in (result["us"], result["hk"], result["combined"],
                  *(result["profit"][k] for k in ("us", "hk", "combined"))):
        assert block["open_dd"]["to_peak_abs"] == block["from_peak_abs"]
        assert (block["from_peak_abs"] < 0) != _says_back_at_the_high(block)
    assert result["profit"]["us"]["open_dd"]["recovery_pct"] == 11.33


def test_the_health_card_judges_the_book_the_totals_were_printed_from(monkeypatch, tmp_path):
    """#3007: the disk copy changed between the two reads; the card must not
    report a 07709 the totals beside it never printed."""
    at = datetime(2026, 10, 16, 1, 40, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    (tmp_path / 'portfolio.json').write_text(json.dumps({'portfolios': {'hk_stocks': {
        'holdings': [{'ticker': '07709', 'shares': 100, 'cost_basis': 29.5348}]}}}))

    def check(portfolio_path=None, *, config_path=None, document=None):
        book = document if document is not None else json.loads(
            (tmp_path / 'portfolio.json').read_text())
        held = [h['ticker'] for leg in book['portfolios'].values()
                for h in leg.get('holdings') or [] if h.get('shares')]
        findings = [{'code': 'COST_BASIS', 'level': 'ERROR', 'msg': '07709'}] if '07709' in held else []
        return {'ok': not findings, 'error_count': len(findings), 'warn_count': 0,
                'findings': findings}

    monkeypatch.setattr(sys.modules['clawock.portfolio.integrity'], 'check', check)
    status = dashboard.compute_build_status(portfolio, data_dir, at=at)
    assert status['integrity']['ok'] is True and status['integrity']['top'] == []


def test_calendar_bar_outage_makes_otherwise_fresh_dashboard_unhealthy(monkeypatch, tmp_path):
    at = datetime(2026, 8, 1, 6, 0, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    rows = [{'market': 'us', 'newest_bar': '2026-07-29',
             'last_completed_session': '2026-07-31', 'status': 'behind',
             'missing_sessions': ['2026-07-30', '2026-07-31']}]
    monkeypatch.setitem(sys.modules, 'clawock.portfolio.integrity', SimpleNamespace(check=lambda *args, **kwargs: {
        'ok': True, 'error_count': 0, 'warn_count': 1,
        'findings': [{'code': 'BAR_STALENESS', 'level': 'WARN', 'msg': 'bar store behind calendar'}],
        'bar_staleness': rows,
    }))
    import clawock.portfolio
    monkeypatch.setattr(clawock.portfolio, 'integrity', sys.modules['clawock.portfolio.integrity'], raising=False)
    status = dashboard.compute_build_status(portfolio, data_dir, at=at)
    assert status['stale_files'] == status['stale_markets'] == []
    assert not status['healthy']
    assert status['integrity']['bar_staleness'] == rows
    assert status['integrity']['top'][0]['code'] == 'BAR_STALENESS'


def test_session_display_is_independent_of_new_lot_pnl():
    holding = {'ticker': '07709', 'shares': 100, 'current_price': 19.19,
               'prev_close': 18.68, 'cost_basis': 20.04, 'today_change': -85,
               'today_change_pct': -4.24, 'pnl_percent': -4.24,
               'day_session_date': '2026-10-16'}
    row = dashboard.trim_holding(holding, 'HKD')
    assert row['today_change_pct'] == 2.73
    assert row['today_change'] == -85 and row['pnl_percent'] == -4.24
    assert dashboard.compute_today_movers([], [row]) == []  # below the 3% cutoff
    assert holding['today_change_pct'] == -4.24
    from clawock.harness.brief_render import holdings_section
    rendered = holdings_section({'portfolio': _portfolio(hk={'holdings': [holding]})})
    assert '+2.73%' in rendered and '-4.24%' in rendered


@pytest.mark.parametrize("current, quote_flags, expected_pct, severity", [
    (102.96, {}, 2.96, None),
    (95.04, {"quote_incomplete": True, "quote_incomplete_range": True}, -4.96, "medium"),
    (105.04, {}, 5.04, "high"),
    (106.0, {"quote_incomplete": True, "quote_incomplete_prev_close": True}, None, None),
    (106.0, {"quote_incomplete": True, "quote_stale_asof": True}, None, None),
])
def test_session_moves_match_hk_us_reports_and_dashboard(
    monkeypatch, capsys, current, quote_flags, expected_pct, severity,
):
    from clawock.harness import _harness_common, intraday_preflight, report_preflight
    from clawock.market_data import hk_analysis, us_analysis

    us = {"ticker": "RKLB", "shares": 10, "current_price": current,
          "prev_close": 100, "today_change_pct": -8, **quote_flags}
    hk = {**us, "ticker": "00100"}
    book = _portfolio(us={"holdings": [us]}, hk={"holdings": [hk]})
    monkeypatch.setattr(hk_analysis, "fetch_indices", dict)
    hk_analysis.print_wechat_report(book, md_table=True)
    hk_report = capsys.readouterr().out
    us_analysis.print_wechat_report(
        book, [{"holding": us, "signal": "HOLD", "news": []}], md_table=True,
    )
    us_report = capsys.readouterr().out
    us_row = dashboard.trim_holding(us, "USD")
    hk_row = dashboard.trim_holding(hk, "HKD")
    assert us_row["today_change_pct"] == hk_row["today_change_pct"] == expected_pct
    movers = dashboard.compute_today_movers([us_row], [hk_row])
    assert {r["ticker"]: r["today_change_pct"] for r in movers} == (
        {us["ticker"]: expected_pct, hk["ticker"]: expected_pct} if severity else {}
    )
    for text, ticker in ((hk_report, hk["ticker"]), (us_report, us["ticker"])):
        assert [(row["ticker"], row["move_pct"])
                for row in _harness_common.parse_holdings_rows(text)] == [(ticker, expected_pct)]
        anomalies = report_preflight.parse_anomalies(text)
        assert anomalies == intraday_preflight.parse_anomalies(text)
        assert [(row["ticker"], row["move_pct"], row["severity"]) for row in anomalies] == (
            [(ticker, expected_pct, severity)] if severity else []
        )


@pytest.mark.parametrize('prev', [None, 0, -1, float('nan'), float('inf'), True])
def test_session_display_without_usable_prior_close_is_missing(prev):
    row = dashboard.trim_holding({'shares': 1, 'prev_close': prev, 'current_price': 10,
                                  'today_change_pct': 99}, 'USD')
    assert row['today_change_pct'] is None


@pytest.mark.parametrize('shares', [0, -1, '0', None])
def test_closed_positions_cannot_reappear_as_movers(shares):
    row = dashboard.trim_holding({'ticker': 'SOLD', 'shares': shares,
                                 'prev_close': 100, 'current_price': 120,
                                 'today_change_pct': 0, 'today_change': 0}, 'USD')
    assert row['today_change_pct'] == 0
    assert dashboard.compute_today_movers([row], []) == []
    assert dashboard.compute_today_movers([{**row, 'today_change_pct': 20}], []) == []
    assert dashboard.compute_today_movers([{'ticker': 'SOLD', 'shares': shares,
                                           'today_change_pct': 99}], []) == []


def test_peer_divergence_uses_frozen_quote_provenance_not_scan_time():
    row = {'self_pct_1d': -5, 'self_session': '2026-10-14', 'region': 'us',
           'divergence_signal': 'lagging',
           'listed_peers': [{'ticker': 'PEER', 'pct_1d': 2}]}
    ctx = {'date': '2026-10-16', 'generated_at': '2026-10-16T08:03:00+08:00',
           'peer_scan': {'HELD': row}}
    assert dashboard.extract_peer_divergence(ctx)[0]['session'] == '2026-10-14'
    del row['self_session']
    assert dashboard.extract_peer_divergence(ctx)[0]['session'] is None
    ctx['portfolio'] = {'last_updated': '2026-10-16', 'portfolios': {
        'us_stocks': {'currency': 'USD', 'holdings': [
            {'ticker': 'HELD', 'day_session_date': '2026-10-13'}]}}}
    assert dashboard.extract_peer_divergence(ctx)[0]['session'] == '2026-10-13'
    del ctx['portfolio']
    del ctx['generated_at']
    assert dashboard.extract_peer_divergence(ctx)[0]['session'] is None


def test_built_timeline_uses_the_same_generation_risk_inputs(monkeypatch, tmp_path):
    """A helper-only check misses risk cards being assembled after the timeline."""
    for relative in ('assets/data', 'memory/snapshots', 'memory/.tmp'):
        (tmp_path / relative).mkdir(parents=True, exist_ok=True)
    holding = {'ticker': '00100', 'name': 'MINIMAX-W', 'shares': 140, 'lot_size': 20,
               'cost_basis': 200, 'current_price': 171.5, 'current_value': 24010,
               'pnl_abs': -3990, 'pnl_percent': -14.25, 'trades': []}
    other = {'ticker': '00700', 'shares': 100, 'cost_basis': 272.442,
             'current_price': 272.442, 'current_value': 27244.2, 'trades': []}
    (tmp_path / 'portfolio.json').write_text(json.dumps(_portfolio(hk={'holdings': [holding, other]})))
    row = {'ticker': '00100', 'action': 'trim_on_rebound', 'size': {'shares': 40},
           'condition': {'type': 'price_above', 'price': 178.1},
           'rationale': '卖 40 股后回到 33% 附近。', 'plan_date': '2026-10-21'}
    monkeypatch.setattr(dashboard, 'WS_ROOT', tmp_path)
    monkeypatch.setattr(dashboard.decision_v2, 'load_decisions', lambda *args, **kwargs: [row])
    from clawock.decision import intraday_policy
    monkeypatch.setattr(intraday_policy, 'reduce_exempt_strategies', lambda *args: set())
    built = dashboard.build_projection()
    trail = json.loads(built['trail'])['plan_timeline'][0]
    risk = next(r for r in json.loads(built['dashboard'])['risk_guardrail']['concentration_reviews']
                if r['ticker'] == '00100')
    from clawock.portfolio.guardrail import trim_projection
    inputs = dict(risk['trim_inputs'], price=178.1)
    expected = trim_projection(**inputs, sell_shares=40)
    assert trail['trim_projection'] is not None
    assert trail['trim_projection']['post_trim_weight_pct'] == expected['post_trim_weight_pct'] == 39.53
    assert trail['trim_projection']['shares_to_review_line'] == 60
    assert trail['rationale'] == row['rationale']
    assert trail['plan_warnings']


@pytest.mark.parametrize('ranges', [
    {}, {'day_high': None, 'day_low': None},
    {'day_high': 12, 'day_low': None}, {'day_high': None, 'day_low': 8},
])
def test_missing_daily_range_stays_missing_in_holdings_and_range_card(ranges):
    holding = {'ticker': 'TEST', 'shares': 1, 'current_price': 10, **ranges}
    row = dashboard.trim_holding(holding, 'USD')
    for field in ('day_high', 'day_low'):
        assert row[field] == ranges.get(field)
    assert dashboard.compute_today_ranges(_portfolio(us={'holdings': [holding]})) == []


@pytest.mark.parametrize('value,expected', [(0, 0), (12.34567, 12.3457)])
def test_daily_range_preserves_observed_zero_and_four_decimal_precision(value, expected):
    row = dashboard.trim_holding({'shares': 1, 'day_high': value, 'day_low': value}, 'USD')
    assert row['day_high'] == row['day_low'] == expected


def test_a_weekend_book_stamp_updates_the_latest_session_snapshot(tmp_path, monkeypatch):
    """#3502: the 2026-11-14 Saturday refresh moved the top-level stamp to
    2026-11-14 while the newest snapshot (and every holding's session) was
    2026-11-13. Matching only the stamp left that row on disk, so the equity
    chart's last point and the same generation's totals disagreed."""
    snapshots = tmp_path / 'memory' / 'snapshots'
    snapshots.mkdir(parents=True)

    def doc(stamp, value, change, day):
        return {'last_updated': stamp, 'portfolios': {
            'us_stocks': {'currency': 'USD', 'total_current_value': 10,
                          'holdings': [{'ticker': 'U', 'shares': 1,
                                        'day_session_date': day}]},
            'hk_stocks': {'currency': 'HKD', 'total_current_value': value,
                          'today_total_change': change,
                          'holdings': [{'ticker': 'H', 'shares': 1,
                                        'day_session_date': day}]}}}

    (snapshots / '2026-10-15.json').write_text(
        json.dumps(doc('2026/10/15 16:10 HKT', 50720.4, 0, '2026-10-15')))
    (snapshots / '2026-10-16.json').write_text(
        json.dumps(doc('2026/10/16 09:33 HKT', 53169.6, 2449.2, '2026-10-16')))
    monkeypatch.setattr(dashboard, 'WS_ROOT', tmp_path)
    live = doc('2026/10/17 09:39 HKT', 52939.2, 2218.8, '2026-10-16')

    rows = dashboard.load_snapshots(live_book=live)
    assert [(r['date'], r['hk_total_value'], r['hk_today_change']) for r in rows] == [
        ('2026-10-15', 50720.4, 0), ('2026-10-16', 52939.2, 2218.8)]


@pytest.mark.parametrize('ctx', [None, {}, {'peer_scan': {}}, {'peer_scan': {'SPCH': {'self_pnl_pct': -99}}}])
def test_leverage_stops_enumerate_live_holdings_without_peer_membership(ctx):
    rows = [{'ticker': '07709', 'shares': 10, 'pnl_percent': -31.64,
             'current_price': 8.536, 'prev_close': 10},
            {'ticker': '07747', 'shares': 0, 'pnl_percent': -40}]
    anomalies = dashboard.extract_anomalies(ctx, [], rows)
    stops = [a for a in anomalies if a['type'] == 'leveraged_etf_stop']
    assert [a['ticker'] for a in stops] == ['07709']
    assert stops[0]['severity'] == 'high'
    assert 'today -14.6%' in stops[0]['detail']


def test_restore_cannot_drop_new_or_keep_closed_leverage_stops():
    out = {'anomalies': [], 'concentration': {}, 'bear_cases': [], 'hidden_concentration': None}
    previous = {'anomalies': [{'type': 'leveraged_etf_stop', 'ticker': 'SPCH'}]}
    dashboard._restore_previous_cards(
        out, previous, {'anomalies': False}, {'portfolios': {}}, [],
        [{'ticker': '07709', 'shares': 10, 'pnl_percent': -30}], set(), [])
    assert [a['ticker'] for a in out['anomalies']] == ['07709']


def test_delta_keeps_an_explicitly_unknown_day_change_unknown():
    leg = dashboard.Leg('hk_stocks', 'hk', 'HKD')
    rows = [_cash_row('2026-11-26', 1000, 600), _cash_row('2026-11-27', 1100, 600)]
    rows[-1]['hk_today_change'] = None
    assert dashboard.compute_delta(rows, legs=[leg])['hk']['today_pct'] is None
    rows[-1]['hk_today_change'] = 0
    assert dashboard.compute_delta(rows, legs=[leg])['hk']['today_pct'] == 0


@pytest.mark.parametrize('flow', [500, -500])
def test_delta_session_pnl_excludes_same_session_external_cash_flow(flow):
    rows = [_cash_row("2026-11-26", 1000, 600, flows=300),
            _cash_row("2026-11-27", 1010, 600 + flow, flows=300 + flow)]
    rows[-1]["hk_today_change"] = 10
    assert dashboard.compute_delta(rows, legs=[dashboard.Leg('hk_stocks', 'hk', 'HKD')])[
        "hk"]["today_pct"] == 0.62  # 10 / 1600, regardless of deposits or withdrawals


@pytest.mark.parametrize("stamp, expected_age", [
    ("2026-11-27T21:41:00Z", 59.3),
    ("invalid", None),
    (None, None),
])
def test_republished_scan_keeps_producer_age(monkeypatch, tmp_path, stamp, expected_age):
    at = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)
    portfolio, data_dir = _fresh_build_status_fixture(monkeypatch, tmp_path, at)
    path = data_dir / "influencer_feed.json"
    path.write_text(json.dumps({"generated_at": stamp}))
    os.utime(path, (at.timestamp(), at.timestamp()))

    status = dashboard.compute_build_status(portfolio, data_dir, at=at)
    row = next(row for row in status["files"] if row["name"] == path.name)
    assert row["present"] and row["stale"]
    assert row.get("age_hours") == expected_age
    assert not status["healthy"]


def test_behavioral_review_drops_claims_contradicting_the_projected_metrics():
    points = [
        {"tag": "bias", "text": "催化 3 个 0% 胜率"},
        {"tag": "bias", "text": "催化 3 个胜率 33.33%"},
    ]
    output = {
        "decision_metrics": {"by_driver": {"catalyst": {"n_episodes": 3, "win_rate": 0.3333}}},
        "behavioral_review": {"verdict": "继续观察", "points": points},
    }
    dashboard._check_behavioral_review(output)
    assert output["behavioral_review"]["points"] == points[1:]


def test_drawdown_looks_past_the_embedded_snapshot_window(monkeypatch, tmp_path):
    monkeypatch.setattr(dashboard, 'WS_ROOT', tmp_path)
    monkeypatch.setattr(dashboard, 'MAX_SNAPSHOTS_EMBEDDED', 2)
    snapshots = tmp_path / 'memory' / 'snapshots'
    archive = snapshots / '_archive'
    archive.mkdir(parents=True)
    for day, amount in enumerate((120, 70, 50), start=1):
        portfolio = _portfolio(hk={'total_current_value': amount, 'total_cost': 90, 'holdings': []})
        directory = archive if day == 1 else snapshots
        (directory / f'2026-11-0{day}.json').write_text(json.dumps(portfolio))
    # An old duplicate must not override the hot copy or count the day twice.
    (archive / '2026-11-02.json').write_text(json.dumps(_portfolio(hk={'total_current_value': 999})))
    (tmp_path / 'portfolio.json').write_text(json.dumps(portfolio))
    cache = tmp_path / '.cache'
    cache.mkdir()
    (cache / 'fx_rate.json').write_text(json.dumps({'rate': 7.8, 'source': 'fixture', 'fetched_at': '2026-11-03T10:00:00+00:00'}))

    data = json.loads(dashboard.build_projection()['dashboard'])
    date_column = data[dashboard.SNAPSHOTS_PACKED_COLUMNS_KEY].index('date')
    assert [row[date_column] for row in data['snapshots']] == ['2026-11-02', '2026-11-03']
    assert data['snapshots_total'] == 3
    assert data['drawdown']['hk']['peak'] == {'date': '2026-11-01', 'value': 120}
    profit = data['drawdown']['profit']['combined']
    assert profit['peak'] == {'date': '2026-11-01', 'value': 30}
    assert profit['trough'] == {'date': '2026-11-03', 'value': -40}


def test_net_principal_return_keeps_combined_net_principal_consistent_with_per_leg():
    """#4203: combined.net_principal must sum per-leg net_principal, while
    principal_basis carries the actual return denominator (true_principal override
    when configured, else net_principal) on both per-leg and combined blocks."""
    fx = 7.8338
    portfolio = {
        "portfolios": {
            "us_stocks": {
                "currency": "USD",
                "total_cost": 4741.59,
                "realized_pnl": 2397.75,
                "total_pnl": -2063.57,
                "true_principal": 2491.36,
            },
            "hk_stocks": {
                "currency": "HKD",
                "total_cost": 120483.5,
                "realized_pnl": 7259.16,
                "total_pnl": -67841.1,
            },
        }
    }
    res = dashboard.compute_net_principal_return(portfolio, fx)
    us, hk, combined = res["us"], res["hk"], res["combined_usd"]

    assert us["net_principal"] == 2343.84
    assert us["true_principal"] == 2491.36
    assert us["principal_basis"] == 2491.36
    assert hk["net_principal"] == 113224.34
    assert hk["principal_basis"] == 113224.34

    expected_net = round(us["net_principal"] + hk["net_principal"] / fx, 2)
    expected_basis = round(us["principal_basis"] + hk["principal_basis"] / fx, 2)
    assert combined["net_principal"] == expected_net
    assert combined["principal_basis"] == expected_basis
    assert combined["return_basis"] == "mixed"
    assert combined["return_pct"] == round(combined["total_profit"] / expected_basis * 100, 2)

