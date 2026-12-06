"""The pre-open brief labels a day change with the session it belongs to (#2550).

The brief runs at 08:03 HKT, before either market trades, so every day change in
it is the previous close. #2531 said so on the sector table; the peer scan and the
holdings table print the same number (`peer_scan` copies `today_change_pct`) and
kept calling it 今日.
"""
from datetime import datetime

import pytest

from clawock.harness import brief_render
from clawock.market_data import hk_analysis


def test_the_same_number_carries_the_same_session_label_in_every_table():
    holding = {"ticker": "07226", "shares": 100, "cost_basis": 5.0, "current_price": 5.2,
               "prev_close": 5.2 / 1.0015, "today_change_pct": 0.15, "pnl_percent": 4.0, "pnl_abs": 20.0}
    context = {
        "portfolio": {"portfolios": {"hk_stocks": {"holdings": [holding]}}},
        "peer_scan": {"07226": {"self_pct_1d": 0.15, "theme": "tech", "listed_peers": []}},
    }

    holdings = brief_render.holdings_section(context)
    peers = brief_render.peer_section(context, {})

    assert "| 收盘涨跌% |" in holdings and "上一场收盘" not in holdings
    assert "**07226** · 上一场收盘 +0.15%" in peers
    assert "今日" not in holdings + peers


def test_the_holdings_column_names_a_change_and_its_session_not_a_price():
    def leg(*sessions):
        return {"holdings": [
            {"ticker": f"T{i}", "shares": 1, "prev_close": 100, "current_price": 97.04,
             "today_change_pct": -2.96, "day_session_date": day}
            for i, day in enumerate(sessions)]}

    context = {"portfolio": {"portfolios": {
        "hk_stocks": leg("2026-10-02", "2026-10-02"),
        "us_stocks": leg("2026-10-02", "2026-10-01"),
    }}}
    hk, us = brief_render.holdings_section(context).split("**US leg**")

    assert "| 收盘涨跌(10-02) |" in hk and "-2.96%" in hk
    # Rows from two sessions cannot share one date; the header still says percent.
    assert "| 收盘涨跌% |" in us


@pytest.mark.parametrize('hour, minute, session, previous, label, price, prev_close', [
    (8, 59, '2026-12-03', '2026-12-02', '收盘涨跌(12-03)', 132.60, 111.30),
    (9, 0, '2026-12-04', '2026-12-03', '竞价涨跌(12-04)', 152.40, 132.60),
    (9, 16, '2026-12-04', '2026-12-03', '竞价涨跌(12-04)', 152.40, 132.60),
    (9, 30, '2026-12-04', '2026-12-03', '收盘涨跌(12-04)', 152.40, 132.60),
])
def test_hk_auction_quote_uses_its_own_session_across_brief_tables(
        hour, minute, session, previous, label, price, prev_close):
    now = datetime(2026, 12, 4, hour, minute, tzinfo=hk_analysis.trading_calendar.HKT)
    holding = {'ticker': '00100', 'shares': 160, 'cost_basis': 459.51,
               'day_session_date': '2026-12-03', 'day_high': 137.30}
    quote = {'c': price, 'pc': prev_close, 'dp': hk_analysis._pct(price, prev_close), 'o': price}
    hk_analysis._hk_apply_quote(
        holding, quote, now, hk_analysis._hk_prev_close_session(now).isoformat(), [])
    assert holding['day_session_date'] == session
    assert holding['prev_close_date'] == previous
    assert holding['day_open'] == price
    if session == '2026-12-04':
        assert 'day_high' not in holding
        assert holding['today_change'] == 3168.0
    context = {'portfolio': {'portfolios': {'hk_stocks': {'holdings': [holding]}}}}
    rendered = brief_render.holdings_section(context)
    assert f'| {price:.2f} | {quote["dp"]:+.2f}% |' in rendered
    assert f'| {label} |' in rendered

    context['peer_scan'] = {'00100': {'self_pct_1d': quote['dp']}}
    sectors = {'sectors': [{'theme': 'tech', 'self': [{'ticker': '00100', 'pct': quote['dp']}]}]}
    peers = brief_render.peer_section(context, {})
    if hour == 9 and minute < 30:
        assert f'**00100** · 竞价涨跌 {quote["dp"]:+.2f}%' in peers
        auction_tickers = brief_render._opening_auction_tickers(context)
        board = brief_render.sector_section(sectors, {}, auction_tickers=auction_tickers)
        assert '| 场次涨跌 |' in board
        assert f'| {quote["dp"]:+.2f}%（竞价） |' in board
    else:
        assert '**00100** · 上一场收盘' in peers
        assert '| 上一场收盘 |' in brief_render.sector_section(sectors, {})
