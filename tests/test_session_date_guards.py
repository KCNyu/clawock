"""Session-date guards across brief/analyze rendering, stooq HK fallback, and leveraged stops.

Covers:
- #4187: stale-session ``today_total_change`` must not be printed as ``今日`` / ``仓位当日``
  in brief page, brief card, or HK/US analyzer outputs.
- #4188: ``_fetch_stooq`` must reject old-dated or invalid CSV dates, and ``_hk_apply_quote``
  must refuse stale-dated quotes without overwriting current price/session fields.
- #4189: ``extract_anomalies`` ``leveraged_etf_stop`` must only trigger/print ``today``
  when the holding's session matches the snapshot date; accumulated ``pnl`` stop stays active.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime

import pytest

from clawock.harness import brief_render, chat_card
from clawock.market_data import hk_analysis, us_analysis
from clawock.portfolio.math import (
    book_session_asof,
    holding_session_matches_date,
    today_pnl_for_session,
)
from clawock.publish import dashboard


def _fixed_clock(instant: datetime):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            local = instant.astimezone(tz) if tz else instant.replace(tzinfo=None)
            return cls.fromisoformat(local.isoformat())
    return Clock


# ── #4187: today_total_change session guards ────────────────────────────────


def test_today_pnl_for_session_requires_matching_session_for_active_book():
    book = {
        "holdings": [{"ticker": "CRCL", "shares": 2, "day_session_date": "2026-12-04"}],
        "today_total_change": -289.85,
    }
    assert book_session_asof(book, "2026-12-07", "us") == "2026-12-04"
    assert today_pnl_for_session(book, "2026-12-07", "us") is None
    assert today_pnl_for_session(book, "2026-12-04", "us") == -289.85
    # Same session with explicitly None amount stays None.
    assert today_pnl_for_session({**book, "today_total_change": None}, "2026-12-04", "us") is None
    # Active book without any session stamp fails closed.
    undated = {"holdings": [{"ticker": "CRCL", "shares": 2}], "today_total_change": -289.85}
    assert today_pnl_for_session(undated, "2026-12-07", "us") is None
    # Empty book keeps its zero (no session mismatch).
    assert today_pnl_for_session({"holdings": [], "today_total_change": 0}, "2026-12-07", "hk") == 0


def test_brief_card_and_holdings_section_label_prior_session_instead_of_today():
    ctx = {
        "date": "2026-12-07",
        "portfolio": {
            "portfolios": {
                "hk_stocks": {
                    "holdings": [{
                        "ticker": "07226", "name": "XL二南方恒科", "shares": 100,
                        "cost_basis": 4.0, "current_price": 4.2, "prev_close": 4.0,
                        "pnl_percent": 5.0, "pnl_abs": 20.0,
                        "day_session_date": "2026-12-07",
                        "data_source": "Tencent Dec 07 12:00 HKT",
                    }],
                    "today_total_change": 2759.6,
                    "total_current_value": 54000.0,
                    "total_pnl": -71594.7,
                    "total_pnl_percent": -57.0,
                    "realized_pnl": 1000.0,
                },
                "us_stocks": {
                    "holdings": [{
                        "ticker": "CRCL", "name": "Circle", "shares": 2,
                        "cost_basis": 100.0, "current_price": 80.0, "prev_close": 90.0,
                        "pnl_percent": -20.0, "pnl_abs": -40.0,
                        "day_session_date": "2026-12-04",
                        "data_source": "Nasdaq Dec 04, 2026 16:00 ET",
                    }],
                    "today_total_change": -289.85,
                    "total_current_value": 2678.01,
                    "total_pnl": -2063.57,
                    "total_pnl_percent": -43.52,
                    "realized_pnl": 2397.75,
                },
            }
        },
        "book_totals": {},
        "fx": {"rate": 7.8338},
        "concentration": {},
        "quant_signals": {},
    }

    card_lines = brief_render.render_card(
        ctx, {"portfolio_assessment": ""}, {"decisions": []}, date="2026-12-07"
    ).splitlines()
    hk_idx = next(i for i, l in enumerate(card_lines) if l.startswith("| 今日 HKD"))
    us_idx = next(i for i, l in enumerate(card_lines) if l.startswith("| 12/04 USD"))
    assert not any(l.startswith("| 今日 USD") for l in card_lines)
    hk_first = card_lines[hk_idx + 2].strip("|").split("|")[0].strip()
    us_first = card_lines[us_idx + 2].strip("|").split("|")[0].strip()
    assert hk_first == "2,760"
    assert us_first == "-290"

    # Same-day session with None today_total_change renders em-dash too.
    ctx_none = copy.deepcopy(ctx)
    ctx_none["portfolio"]["portfolios"]["hk_stocks"]["today_total_change"] = None
    card_none = brief_render.render_card(
        ctx_none, {"portfolio_assessment": ""}, {"decisions": []}, date="2026-12-07"
    ).splitlines()
    hk_none_idx = next(i for i, l in enumerate(card_none) if l.startswith("| 今日 HKD"))
    assert card_none[hk_none_idx + 2].strip("|").split("|")[0].strip() == "—"

    # Prior session with None today_total_change keeps its session date label and renders em-dash.
    ctx_prior_none = copy.deepcopy(ctx)
    ctx_prior_none["portfolio"]["portfolios"]["us_stocks"]["today_total_change"] = None
    card_prior_none = brief_render.render_card(
        ctx_prior_none, {"portfolio_assessment": ""}, {"decisions": []}, date="2026-12-07"
    ).splitlines()
    us_none_idx = next(i for i, l in enumerate(card_prior_none) if l.startswith("| 12/04 USD"))
    assert card_prior_none[us_none_idx + 2].strip("|").split("|")[0].strip() == "—"

    # Holdings page table: same-day HK keeps 仓位当日; prior-session US labels 上一场(12-04).
    section = brief_render.holdings_section(ctx)
    hk_part, us_part = section.split("**US leg**")
    assert "仓位当日 2,760 HKD" in hk_part
    assert "上一场(12-04) -290 USD" in us_part
    assert "仓位当日" not in us_part


def test_brief_card_preopen_labels_prior_sessions_and_stays_fail_closed():
    """Scheduled 08:03 HKT briefs run before either market opens on brief_date.

    Both legs carry the previous trading session's P&L; labeling them with
    their verified session date (`12/11 HKD` / `12/11 USD`) avoids permanently
    rendering `—` without mislabeling a prior session as `今日`, while undated
    or future-dated books still fail closed to `—`.
    """
    ctx = {
        "date": "2026-12-14",
        "portfolio": {
            "portfolios": {
                "hk_stocks": {
                    "holdings": [{
                        "ticker": "00100", "name": "MINIMAX-W", "shares": 160,
                        "cost_basis": 459.51, "current_price": 227.60, "prev_close": 186.40,
                        "pnl_percent": -50.47, "pnl_abs": -37106.0,
                        "day_session_date": "2026-12-11",
                        "data_source": "Tencent Dec 14 08:03 HKT",
                    }],
                    "today_total_change": 6180.0,
                    "total_current_value": 61176.0,
                    "total_pnl": -59307.0,
                    "total_pnl_percent": -49.22,
                    "realized_pnl": 7259.0,
                },
                "us_stocks": {
                    "holdings": [{
                        "ticker": "SPCH", "name": "SPCH", "shares": 320,
                        "cost_basis": 11.75, "current_price": 8.16, "prev_close": 7.57,
                        "pnl_percent": -30.55, "pnl_abs": -1148.0,
                        "day_session_date": "2026-12-11",
                        "data_source": "Finnhub Dec 13, 2026 19:03 ET",
                    }],
                    "today_total_change": 182.34,
                    "total_current_value": 3105.0,
                    "total_pnl": -1637.0,
                    "total_pnl_percent": -34.52,
                    "realized_pnl": 2398.0,
                },
            }
        },
        "book_totals": {"usd_base_total": -9208.0},
        "fx": {"rate": 7.8328},
        "concentration": {},
        "quant_signals": {},
    }

    card_lines = brief_render.render_card(
        ctx, {"portfolio_assessment": ""}, {"decisions": []}, date="2026-12-14"
    ).splitlines()
    assert "| 12/11 HKD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |" in card_lines
    assert "| 12/11 USD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |" in card_lines
    assert not any(l.startswith(("| 今日 HKD", "| 今日 USD")) for l in card_lines)
    hk_idx = card_lines.index("| 12/11 HKD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |")
    us_idx = card_lines.index("| 12/11 USD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |")
    hk_row = card_lines[hk_idx + 2]
    us_row = card_lines[us_idx + 2]
    assert hk_row.strip("|").split("|")[0].strip() == "6,180"
    assert us_row.strip("|").split("|")[0].strip() == "182"
    # Currency stays only in each leg's own header, never in cells or the other leg.
    assert "USD" not in card_lines[hk_idx] and "HKD" not in card_lines[us_idx]
    assert not any(token in hk_row + us_row for token in ("HKD", "USD", "$"))

    # Legacy row without day_session_date fetched on Sunday Dec 13 folds to Fri 12/11.
    ctx_legacy = copy.deepcopy(ctx)
    ctx_legacy["portfolio"]["portfolios"]["hk_stocks"]["holdings"][0].pop("day_session_date")
    ctx_legacy["portfolio"]["portfolios"]["hk_stocks"]["holdings"][0]["data_source"] = "Tencent Dec 13 08:03 HKT"
    legacy_lines = brief_render.render_card(
        ctx_legacy, {"portfolio_assessment": ""}, {"decisions": []}, date="2026-12-14"
    ).splitlines()
    leg_idx = legacy_lines.index("| 12/11 HKD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |")
    assert legacy_lines[leg_idx + 2].strip("|").split("|")[0].strip() == "6,180"

    # Undated active book fails closed to `今日 HKD` + `—`.
    ctx_undated = copy.deepcopy(ctx)
    ctx_undated["portfolio"]["portfolios"]["hk_stocks"]["holdings"][0].pop("day_session_date")
    ctx_undated["portfolio"]["portfolios"]["hk_stocks"]["holdings"][0]["data_source"] = "Tencent"
    undated_lines = brief_render.render_card(
        ctx_undated, {"portfolio_assessment": ""}, {"decisions": []}, date="2026-12-14"
    ).splitlines()
    u_idx = undated_lines.index("| 今日 HKD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |")
    assert undated_lines[u_idx + 2].strip("|").split("|")[0].strip() == "—"

    # Future-dated session (> brief_date) fails closed to `今日 HKD` + `—` on card
    # and `仓位场次 —` in holdings_section (same guard).
    ctx_future = copy.deepcopy(ctx)
    ctx_future["portfolio"]["portfolios"]["hk_stocks"]["holdings"][0]["day_session_date"] = "2026-12-15"
    future_lines = brief_render.render_card(
        ctx_future, {"portfolio_assessment": ""}, {"decisions": []}, date="2026-12-14"
    ).splitlines()
    f_idx = future_lines.index("| 今日 HKD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |")
    assert future_lines[f_idx + 2].strip("|").split("|")[0].strip() == "—"
    future_hk, _ = brief_render.holdings_section(ctx_future, date="2026-12-14").split("**US leg**")
    assert "仓位场次 —" in future_hk
    assert "上一场(" not in future_hk

    # Non-finite / bool today_total_change fails closed to `—` on both card and table.
    for bad in (True, float("nan"), float("inf")):
        ctx_bad = copy.deepcopy(ctx)
        ctx_bad["portfolio"]["portfolios"]["hk_stocks"]["today_total_change"] = bad
        bad_lines = brief_render.render_card(
            ctx_bad, {"portfolio_assessment": ""}, {"decisions": []}, date="2026-12-14"
        ).splitlines()
        b_idx = bad_lines.index("| 12/11 HKD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |")
        assert bad_lines[b_idx + 2].strip("|").split("|")[0].strip() == "—"
        bad_hk, _ = brief_render.holdings_section(ctx_bad, date="2026-12-14").split("**US leg**")
        assert "上一场(12-11) —" in bad_hk

    # Malformed brief_date fails closed on both card and holdings_section.
    malformed_lines = brief_render.render_card(
        ctx, {"portfolio_assessment": ""}, {"decisions": []}, date="bad-date"
    ).splitlines()
    m_idx = malformed_lines.index("| 今日 HKD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |")
    assert malformed_lines[m_idx + 2].strip("|").split("|")[0].strip() == "—"
    malformed_section = brief_render.holdings_section(ctx, date="bad-date")
    assert "上一场(" not in malformed_section
    assert malformed_section.count("仓位场次 —") == 2

    # leg_summary_lines defaults to `今日` and accepts an explicit day_label.
    assert chat_card.leg_summary_lines("HKD", ("1", "2", "3", "4", "5", "6"))[1] == (
        "| 今日 HKD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |"
    )
    assert chat_card.leg_summary_lines("HKD", ("1", "2", "3", "4", "5", "6"), day_label="12/11")[1] == (
        "| 12/11 HKD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |"
    )
    assert chat_card.leg_summary_lines("HKD", ("1", "2", "3", "4", "5", "6"), day_label="")[1] == (
        "| 今日 HKD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |"
    )


@pytest.mark.parametrize("session_day, expect_today_text", [
    ("2026-12-04", "—"),
    ("2026-12-07", "$-290"),
])
def test_us_analysis_printers_guard_today_total_change_by_et_date(
    monkeypatch, capsys, session_day, expect_today_text
):
    # 2026-12-07 10:30 ET (= 23:30 HKT): ET date is 2026-12-07.
    now_et = datetime(2026, 12, 7, 10, 30, tzinfo=us_analysis.ET_TZ)
    monkeypatch.setattr(us_analysis, "datetime", _fixed_clock(now_et))
    holding = {
        "ticker": "CRCL", "shares": 2, "cost_basis": 100.0,
        "current_price": 80.0, "prev_close": 90.0, "current_value": 160.0,
        "pnl_abs": -40.0, "pnl_percent": -20.0,
        "day_session_date": session_day,
    }
    data = {
        "portfolios": {
            "us_stocks": {
                "currency": "USD", "holdings": [holding],
                "total_cost": 200.0, "total_current_value": 160.0,
                "total_pnl": -40.0, "total_pnl_percent": -20.0,
                "today_total_change": -289.85, "realized_pnl": 0.0,
            }
        }
    }
    analyses = [{"holding": holding, "tech": {}, "signal": "HOLD", "reasons": [], "news": []}]

    us_analysis.print_report(data, analyses)
    report_out = capsys.readouterr().out
    today_line = next(l for l in report_out.splitlines() if l.strip().startswith("今日:"))
    if session_day == "2026-12-04":
        assert today_line.strip() == "今日:    —"
    else:
        assert "-289.85" in today_line

    us_analysis.print_wechat_report(data, analyses, md_table=True)
    wechat_out = capsys.readouterr().out
    book_line = next(l for l in wechat_out.splitlines() if l.startswith("📊"))
    assert f"今日 {expect_today_text}" in book_line
    payload = us_analysis.build_wechat_payload(data, analyses, md_table=True)
    summary = chat_card.summary_lines(payload["summary"])
    first_cell = summary[-1].strip("|").split("|")[0].strip()
    assert first_cell == ("—" if session_day == "2026-12-04" else "-290")


@pytest.mark.parametrize("session_day, expect_shown", [
    ("2026-12-04", False),
    ("2026-12-07", True),
])
def test_hk_analysis_printers_guard_today_total_change_by_hkt_date(
    monkeypatch, capsys, session_day, expect_shown
):
    now_hkt = datetime(2026, 12, 7, 12, 0, tzinfo=hk_analysis.trading_calendar.HKT)
    monkeypatch.setattr(hk_analysis, "datetime", _fixed_clock(now_hkt))
    monkeypatch.setattr(hk_analysis, "fetch_indices", lambda: {})
    holding = {
        "ticker": "07226", "stock_name": "恒科2x", "shares": 100,
        "cost_basis": 4.0, "current_price": 4.2, "prev_close": 4.0,
        "current_value": 420.0, "pnl_abs": 20.0, "pnl_percent": 5.0,
        "day_session_date": session_day,
    }
    data = {
        "portfolios": {
            "hk_stocks": {
                "currency": "HKD", "holdings": [holding],
                "total_cost": 400.0, "total_current_value": 420.0,
                "total_pnl": 20.0, "total_pnl_percent": 5.0,
                "today_total_change": 2400.0,
            }
        }
    }

    hk_analysis.print_report(data, {})
    report_out = capsys.readouterr().out
    today_line = next(l for l in report_out.splitlines() if l.strip().startswith("今日:"))
    if expect_shown:
        assert "+2,400" in today_line
    else:
        assert today_line.strip() == "今日:    —"

    hk_analysis.print_wechat_report(data, {}, md_table=True)
    wechat_out = capsys.readouterr().out
    book_line = next(l for l in wechat_out.splitlines() if l.startswith("📊"))
    assert ("今日 +2,400" in book_line) if expect_shown else ("今日 —" in book_line)


# ── #4188: _fetch_stooq CSV Date & _hk_apply_quote stale-date guard ────────


class _FakeResponse:
    def __init__(self, text: str):
        self.text = text


class _FakeSession:
    def __init__(self, csv_text: str):
        self.csv_text = csv_text

    def get(self, *args, **kwargs):
        return _FakeResponse(self.csv_text)


@pytest.mark.parametrize("csv_date, close_str, expect_ok", [
    ("2026-12-04", "10.5", False),      # previous trading session
    ("2026-12-08", "10.5", False),      # future date
    ("2026-02-30", "10.5", False),      # invalid calendar date
    ("20261207", "10.5", False),        # non-ISO date format
    ("N/D", "10.5", False),             # missing date
    ("2026-12-07", "0", False),         # non-positive close
    ("2026-12-07", "nan", False),       # non-finite close
    ("2026-12-07", "10.5", True),       # exact current HK session
])
def test_fetch_stooq_validates_csv_date_against_current_hk_session(
    monkeypatch, csv_date, close_str, expect_ok
):
    now_hkt = datetime(2026, 12, 7, 12, 0, tzinfo=hk_analysis.trading_calendar.HKT)
    monkeypatch.setattr(hk_analysis, "datetime", _fixed_clock(now_hkt))
    csv = f"Symbol,Date,Time,Open,High,Low,Close,Volume\n0001.HK,{csv_date},16:00,10,11,9,{close_str},100\n"
    monkeypatch.setattr(hk_analysis, "SESSION", _FakeSession(csv))

    quote = hk_analysis._fetch_stooq("0001")
    if expect_ok:
        assert quote is not None
        assert quote["c"] == 10.5
        assert quote["asof_date"] == "2026-12-07"
        assert quote["_pc_quality"] == "open-as-pc"
    else:
        assert quote is None


def test_hk_apply_quote_refuses_stale_dated_quote_and_preserves_last_good():
    hkt = hk_analysis.trading_calendar.HKT
    now_hkt = datetime(2026, 12, 7, 12, 0, tzinfo=hkt)
    holding = {
        "ticker": "0001", "shares": 100, "cost_basis": 1.0,
        "current_price": 11.0, "current_value": 1100.0,
        "pnl_abs": 1000.0, "pnl_percent": 1000.0,
        "prev_close": 9.9, "prev_close_date": "2026-12-04",
        "trades": [], "day_session_date": "2026-12-04",
    }
    before = copy.deepcopy(holding)
    stale_quote = {
        "name": "0001", "c": 10.5, "pc": 10.0, "o": 10.0, "dp": 5.0,
        "_pc_quality": "open-as-pc", "_src": "stooq", "asof_date": "2026-12-04",
    }

    applied = hk_analysis._hk_apply_quote(holding, stale_quote, now_hkt, "2026-12-04", [])
    assert applied is False
    assert holding == before

    fresh_quote = {**stale_quote, "asof_date": "2026-12-07"}
    applied_fresh = hk_analysis._hk_apply_quote(holding, fresh_quote, now_hkt, "2026-12-04", [])
    assert applied_fresh is not False
    assert holding["current_price"] == 10.5
    assert holding["day_session_date"] == "2026-12-07"


def test_stale_stooq_csv_leaves_portfolio_unmodified_on_full_refresh(monkeypatch, tmp_path):
    now_hkt = datetime(2026, 12, 7, 12, 0, tzinfo=hk_analysis.trading_calendar.HKT)
    monkeypatch.setattr(hk_analysis, "datetime", _fixed_clock(now_hkt))
    monkeypatch.setattr(hk_analysis, "_fetch_tencent_hk", lambda codes: {})
    monkeypatch.setattr(hk_analysis, "_fetch_eastmoney_hk", lambda codes: {})
    monkeypatch.setattr(hk_analysis, "_fetch_yfinance", lambda code: None)
    csv = "Symbol,Date,Time,Open,High,Low,Close,Volume\n0100.HK,2026-12-04,16:00,10,11,9,10.5,100\n"
    monkeypatch.setattr(hk_analysis, "SESSION", _FakeSession(csv))

    portfolio = {
        "portfolios": {
            "hk_stocks": {
                "currency": "HKD",
                "holdings": [{
                    "ticker": "00100", "shares": 100, "cost_basis": 1.0,
                    "current_price": 11.0, "current_value": 1100.0,
                    "pnl_abs": 1000.0, "pnl_percent": 1000.0,
                    "day_session_date": "2026-12-04",
                }]
            }
        }
    }
    path = tmp_path / "portfolio.json"
    path.write_text(json.dumps(portfolio))
    monkeypatch.setattr(hk_analysis, "PORTFOLIO_PATH", str(path))

    assert hk_analysis.fetch_hk_quotes(["00100"]) == {}
    with pytest.raises(RuntimeError, match="HK quote refresh incomplete: 00100"):
        hk_analysis.update_hk_portfolio(dry_run=False)
    assert json.loads(path.read_text()) == portfolio


# ── #4189: leveraged_etf_stop session-date guard ───────────────────────────


def test_leveraged_etf_stop_ignores_previous_session_today_component_and_trigger():
    # Previous session (-9.1% day move, only -5% total pnl): must NOT trigger at all.
    prior_mild = {
        "ticker": "RKLX", "shares": 1, "pnl_percent": -5.0,
        "current_price": 10.0, "prev_close": 11.0,
        "day_session_date": "2026-12-04",
    }
    assert holding_session_matches_date(prior_mild, "2026-12-07", "us") is False
    assert [
        a for a in dashboard.extract_anomalies({}, [prior_mild], [], snapshot_date="2026-12-07")
        if a.get("type") == "leveraged_etf_stop"
    ] == []

    # Previous session with hard-stop pnl (-59.9%) AND old -14.0% move:
    # pnl stop stays active, but old-session `today` component is omitted.
    prior_deep = {
        "ticker": "RKLX", "shares": 1, "pnl_percent": -59.9,
        "current_price": 8.6, "prev_close": 10.0,
        "day_session_date": "2026-12-04",
    }
    deep_stops = [
        a for a in dashboard.extract_anomalies({}, [prior_deep], [], snapshot_date="2026-12-07")
        if a.get("type") == "leveraged_etf_stop"
    ]
    assert deep_stops == [{
        "type": "leveraged_etf_stop",
        "ticker": "RKLX",
        "detail": "leveraged ETF: pnl -59.9%",
        "severity": "high",
    }]

    # Same-session (-9.1% day move, -5% pnl): triggers on today move.
    same_day_mild = {**prior_mild, "day_session_date": "2026-12-07"}
    same_stops = [
        a for a in dashboard.extract_anomalies({}, [same_day_mild], [], snapshot_date="2026-12-07")
        if a.get("type") == "leveraged_etf_stop"
    ]
    assert same_stops == [{
        "type": "leveraged_etf_stop",
        "ticker": "RKLX",
        "detail": "leveraged ETF: today -9.1%",
        "severity": "medium",
    }]

    # Same-session deep loss: both pnl and today components present.
    same_day_deep = {**prior_deep, "day_session_date": "2026-12-07"}
    both_stops = [
        a for a in dashboard.extract_anomalies({}, [same_day_deep], [], snapshot_date="2026-12-07")
        if a.get("type") == "leveraged_etf_stop"
    ]
    assert both_stops == [{
        "type": "leveraged_etf_stop",
        "ticker": "RKLX",
        "detail": "leveraged ETF: pnl -59.9%, today -14.0%",
        "severity": "high",
    }]

    # Explicit snapshot_date with missing session stamp fails closed on `today`.
    undated = {k: v for k, v in prior_mild.items() if k != "day_session_date"}
    assert [
        a for a in dashboard.extract_anomalies({}, [undated], [], snapshot_date="2026-12-07")
        if a.get("type") == "leveraged_etf_stop"
    ] == []


def test_build_projection_omits_previous_session_today_from_leveraged_etf_stop(
    monkeypatch, tmp_path
):
    (tmp_path / "assets" / "data").mkdir(parents=True)
    (tmp_path / "memory" / "snapshots").mkdir(parents=True)
    (tmp_path / "memory" / ".tmp").mkdir(parents=True)
    rklx = {
        "ticker": "RKLX", "shares": 10, "cost_basis": 25.0,
        "current_price": 10.0, "prev_close": 11.628, "current_value": 100.0,
        "pnl_abs": -150.0, "pnl_percent": -60.0,
        "today_change": -16.28, "today_change_pct": -14.0,
        "day_session_date": "2026-12-04",
        "data_source": "Nasdaq Dec 04, 2026 16:00 ET",
        "trades": [],
    }
    portfolio = {
        "last_updated": "2026/12/07 12:03 HKT",
        "portfolios": {
            "us_stocks": {
                "currency": "USD", "cash_usd": 100.0, "holdings": [rklx],
                "total_cost": 250.0, "total_current_value": 100.0,
                "total_pnl": -150.0, "total_pnl_percent": -60.0,
                "today_total_change": -16.28, "realized_pnl": 0.0,
            },
            "hk_stocks": {
                "currency": "HKD", "cash_hkd": 1000.0, "holdings": [],
                "total_cost": 0.0, "total_current_value": 0.0,
                "total_pnl": 0.0, "total_pnl_percent": 0.0,
                "today_total_change": 0.0, "realized_pnl": 0.0,
            },
        },
    }
    (tmp_path / "portfolio.json").write_text(json.dumps(portfolio))
    (tmp_path / "memory" / "snapshots" / "2026-12-07.json").write_text(json.dumps(portfolio))
    (tmp_path / "memory" / ".tmp" / "brief-context-2026-12-07.json").write_text(
        json.dumps({"date": "2026-12-07", "peer_scan": {}})
    )
    monkeypatch.setattr(dashboard, "WS_ROOT", tmp_path)

    payload = json.loads(dashboard.build_projection()["dashboard"])
    assert payload["delta"]["us"]["today_pct"] is None
    assert payload["delta"]["us"]["session_date"] == "2026-12-04"
    stops = [a for a in payload["anomalies"] if a.get("type") == "leveraged_etf_stop"]
    assert stops == [{
        "type": "leveraged_etf_stop",
        "ticker": "RKLX",
        "detail": "leveraged ETF: pnl -60.0%",
        "severity": "high",
    }]


# ── #4196: packet _ticker_facts & T+0 setups session-date guards ────────────


def test_packet_ticker_facts_nulls_prior_session_today_change_pct():
    from clawock.decision.packet import _ticker_facts

    base = {
        "ticker": "RKLX", "shares": 10, "cost_basis": 20.0,
        "current_price": 8.82, "prev_close": 10.25, "pnl_percent": -30.0,
        "today_change_pct": -13.95, "day_high": 10.9, "day_low": 8.7,
        "data_source": "Yahoo Dec 04 16:00 ET",
    }
    prior = _ticker_facts(
        {**base, "day_session_date": "2026-12-04"},
        {"date": "2026-12-07"}, "RKLX", 10, market="us",
    )
    assert prior["today_change_pct"] is None
    assert prior["session_change_pct"] == -13.95

    same = _ticker_facts(
        {**base, "day_session_date": "2026-12-07"},
        {"date": "2026-12-07"}, "RKLX", 10, market="us",
    )
    assert same["today_change_pct"] == -13.95
    assert same["session_change_pct"] == -13.95

    # Context without a date keeps legacy unit-test behavior.
    undated_ctx = _ticker_facts(
        {**base, "day_session_date": "2026-12-04"},
        {}, "RKLX", 10, market="us",
    )
    assert undated_ctx["today_change_pct"] == -13.95


def test_t0_setups_guards_prior_session_today_and_position_day_pct(monkeypatch, tmp_path):
    import datetime as _dt
    from clawock import sessions as tc
    from clawock.decision import setups

    portfolio_path = tmp_path / "portfolio.json"
    us_prior = {
        "ticker": "RKLX", "shares": 1, "cost_basis": 20.0,
        "current_price": 8.82, "prev_close": 10.25,
        "today_change_pct": -13.95, "day_session_date": "2026-12-04",
        "quote_stale_asof": False, "quote_incomplete_prev_close": False,
    }
    hk_today = {
        "ticker": "07226", "shares": 100, "cost_basis": 4.0,
        "current_price": 4.2, "prev_close": 4.0,
        "today_change_pct": 5.0, "day_session_date": "2026-12-07",
        "quote_stale_asof": False, "quote_incomplete_prev_close": False,
    }
    undated = {
        "ticker": "CRCL", "shares": 2, "cost_basis": 100.0,
        "current_price": 98.0, "prev_close": 100.0,
        "today_change_pct": -2.0,
    }
    portfolio_path.write_text(json.dumps({
        "portfolios": {
            "us_stocks": {"holdings": [us_prior, undated]},
            "hk_stocks": {"holdings": [hk_today]},
        }
    }), encoding="utf-8")

    monkeypatch.setattr(setups, "PORTFOLIO", portfolio_path)
    monkeypatch.setattr(setups, "QUANT", tmp_path / "missing-quant.json")
    monkeypatch.setattr(tc, "in_session", lambda market: market == "hk")
    monkeypatch.setattr(tc, "latest_completed_session", lambda market: (
        _dt.date(2026, 12, 4) if market == "us" else _dt.date(2026, 12, 7)))
    monkeypatch.setattr(tc, "_today_in_market", lambda market: _dt.date(2026, 12, 7))
    monkeypatch.setattr(tc, "hkt_today", lambda: _dt.date(2026, 12, 7))

    data = setups.compute()
    rklx = data["rows"]["RKLX"]
    assert rklx["today_change_pct"] is None
    assert rklx["position_day_pct"] is None
    assert rklx["session_change_pct"] == -13.95

    crcl = data["rows"]["CRCL"]
    assert crcl["today_change_pct"] is None
    assert crcl["position_day_pct"] is None
    assert crcl["session_change_pct"] == -2.0

    hk = data["rows"]["07226"]
    assert hk["today_change_pct"] == 5.0
    assert hk["position_day_pct"] == 5.0
    assert hk["session_change_pct"] == 5.0

    # Live US session crossing HKT midnight (ET 12-07, HKT 12-08) still matches ET date.
    monkeypatch.setattr(tc, "in_session", lambda market: market == "us")
    monkeypatch.setattr(tc, "_today_in_market", lambda market: _dt.date(2026, 12, 7))
    monkeypatch.setattr(tc, "hkt_today", lambda: _dt.date(2026, 12, 8))
    portfolio_path.write_text(json.dumps({
        "portfolios": {
            "us_stocks": {"holdings": [{**us_prior, "day_session_date": "2026-12-07"}]},
        }
    }), encoding="utf-8")
    live_us = setups.compute()["rows"]["RKLX"]
    assert live_us["today_change_pct"] == -13.95
    assert live_us["position_day_pct"] == -13.95
    assert live_us["session_change_pct"] == -13.95

