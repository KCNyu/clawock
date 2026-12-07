"""A fill belongs to the session it traded in, not to the date it was typed.

`realized_as_of` decides which sells a dated snapshot reflects, and
`clawock.publish.dashboard.load_snapshots` **overrides** each snapshot's stored
realized with its answer — so this function, which had no test at all, writes the
published equity curve.

The defect (#454): a US session runs 21:30–04:00 in Hong Kong time, so a fill
reported at 01:08 HKT on a Saturday belongs to Friday's session while the ledger
stamps it with Saturday's date. Comparing that raw date against a snapshot named
for the session dropped the fill from the very session containing it, and the
published curve carried two artificial steps because of it:

    2026-06-12  us_realized 1372.88  (snapshot: 1567.23)  understated 194.35
    2026-08-07  us_realized 2180.35  (snapshot: 2220.56)  understated  40.21

Against the live book, the repair tool went from "would change 2/64 snapshots"
to 0/64 — the snapshots were right the whole time.
"""
import pytest

from clawock.portfolio.snapshots import (
    realized_as_of,
    session_date,
    snapshot_shares,
)


FRIDAY = "2026-06-12"      # a US session
SATURDAY = "2026-06-13"    # not a session in any market


def _holding(ticker, trades):
    return {"ticker": ticker, "trades": trades}


def _closed_position(ticker, sell_date, realized):
    return _holding(ticker, [
        {"date": "2026-05-01", "action": "buy", "shares": 5, "price": 80.0},
        {"date": sell_date, "action": "sell", "shares": 5, "price": 100.0,
         "realized_pnl": realized},
    ])


def test_a_weekend_stamped_us_fill_belongs_to_the_session_before_it():
    ledger = [_closed_position("RKLB", SATURDAY, 145.85)]
    snapshot = {"holdings": [{"ticker": "RKLB", "shares": 0}]}

    total, note = realized_as_of(
        ledger, FRIDAY, snapshot_shares(snapshot), market="us")

    assert total == 145.85, note

    # Without the calendar the same fill reads as belonging to a later day,
    # which is what put two artificial steps in the published equity curve.
    blind, _ = realized_as_of(ledger, FRIDAY, snapshot_shares(snapshot))
    assert blind == 0


def test_a_fill_on_a_real_session_is_not_moved():
    """Only impossible dates shift. A Thursday fill stays on Thursday, so a
    snapshot taken before that session still excludes it."""
    thursday = "2026-06-11"
    ledger = [_closed_position("RKLB", thursday, 100.0)]

    assert session_date("us", thursday) == thursday
    held_before, _ = realized_as_of(
        ledger, "2026-06-10", {"RKLB": 5}, market="us")
    assert held_before == 0


@pytest.mark.parametrize("market, day, expected", [
    ("us", SATURDAY, FRIDAY),
    ("us", "2026-08-08", "2026-08-07"),          # the PLTU fill in #454
    ("hk", SATURDAY, "2026-06-12"),
    ("us", FRIDAY, FRIDAY),                       # a session date is untouched
    (None, SATURDAY, SATURDAY),                   # no market claimed, no guess
    ("jp", SATURDAY, SATURDAY),                   # no calendar for this market
    ("us", "2021-06-12", "2021-06-12"),           # outside the holiday tables
    ("us", "not-a-date", "not-a-date"),
])
def test_session_date_only_moves_what_it_can_justify(market, day, expected):
    assert session_date(market, day) == expected


def test_an_incomplete_trade_list_still_credits_a_closed_sell():
    """RKLB records a 5-share sell with no buy beside it, so the running balance
    goes to -5. The same-day tie-break asks whether the snapshot has been drawn
    down to the post-sell level; against an impossible balance it can never be,
    and a real fully-closed sell was dropped. Shares cannot be negative, so the
    test is read at zero."""
    ledger = [_holding("RKLB", [
        {"date": SATURDAY, "action": "sell", "shares": 5, "price": 100.17,
         "realized_pnl": 145.85},
    ])]

    total, _ = realized_as_of(ledger, FRIDAY, {"RKLB": 0}, market="us")
    assert total == 145.85

    # The tie-break still means something: a snapshot that still holds the
    # position has not been drawn down, so the sell is not yet reflected.
    still_held, _ = realized_as_of(ledger, FRIDAY, {"RKLB": 5}, market="us")
    assert still_held == 0


def test_the_dashboard_asks_with_a_market():
    """The curve is only correct if the caller passes one; a build that forgets
    reverts to the defect without any test here failing."""
    import inspect

    from clawock.publish import dashboard

    source = inspect.getsource(dashboard.load_snapshots)
    assert "market=leg.key" in source, (
        "load_snapshots must resolve fill dates against the leg's calendar, or "
        "the published equity curve silently returns to raw ledger dates")


@pytest.mark.parametrize("date", [None, 20260612])
def test_an_undated_fill_does_not_take_the_dashboard_build_down(date):
    """#2179: a null or numeric trade date used to raise out of the ledger sort,
    killing `build_projection` while the integrity report stayed green. It reads
    as undated — the same branch a missing date key has always taken."""
    ledger = [_holding("RKLB", [
        {"date": "2026-05-01", "action": "buy", "shares": 5, "price": 80.0},
        {"date": date, "action": "sell", "shares": 5, "price": 100.0,
         "realized_pnl": 100.0},
    ])]
    missing_key = [_holding("RKLB", [
        ledger[0]["trades"][0],
        {k: v for k, v in ledger[0]["trades"][1].items() if k != "date"},
    ])]

    assert (realized_as_of(ledger, FRIDAY, {"RKLB": 0}, market="us")
            == realized_as_of(missing_key, FRIDAY, {"RKLB": 0}, market="us"))


def test_snapshot_shares_skips_a_row_that_is_not_an_object():
    # #2631: a snapshot is a byte copy of portfolio.json, whose gate only names
    # such a row; here it raised and aborted the whole dashboard build.
    assert snapshot_shares({"holdings": [{"ticker": "A", "shares": 3}, "oops", None]}) == {"A": 3}
    assert snapshot_shares({"holdings": None}) == {}


def test_quoted_fill_numbers_are_read_as_numbers():
    """#3411: a hand-entered `"125.00"` used to abort the dashboard build."""
    ledger = [_closed_position("SPCH", "2026-06-10", "125.00")]
    ledger[0]["trades"][-1]["price"] = "12.5"
    snapshot = {"holdings": [{"ticker": "SPCH", "shares": "0"}]}

    total, note = realized_as_of(
        ledger, FRIDAY, snapshot_shares(snapshot), market="us")

    assert total == 125.0
    assert "SPCH" in note and "12.5" in note


def test_an_unusable_realized_leaf_is_skipped_not_fatal():
    ledger = [_closed_position("SPCH", "2026-06-10", "not a number")]
    snapshot = {"holdings": [{"ticker": "SPCH", "shares": 0}]}

    total, note = realized_as_of(
        ledger, FRIDAY, snapshot_shares(snapshot), market="us")

    assert total == 0 and note == ""


def test_realized_entries_share_the_live_contract_without_replaying_adjustments_as_sales():
    from clawock.portfolio.realized import recompute
    trades = [
        {'date': '2026-06-10', 'action': 'buy', 'shares': 10, 'realized_pnl': 50},
        {'date': '2026-06-11', 'action': 'sell', 'shares': 2, 'realized_pnl': 200},
        {'date': '2026-06-12', 'action': 'correction', 'shares': 123, 'realized_pnl': -10},
    ]
    holdings = [_holding('TEST', trades)]
    doc = {'portfolios': {'us': {'holdings': holdings}}}
    assert recompute(doc)['us']['realized_pnl'] == 240
    assert realized_as_of(holdings, '2026-06-13', {'TEST': 8})[0] == 240
    assert realized_as_of(holdings, '2026-06-10', {'TEST': 0})[0] == 0
    assert realized_as_of(holdings, '2026-06-10', {'TEST': 10})[0] == 50
    assert realized_as_of(holdings, '2026-06-12', {'TEST': 8})[0] == 240


def test_undated_trade_does_not_replay_first_or_backdate_snapshots():
    from clawock.portfolio.math import moving_average_cost

    trades = [
        {'date': '2026-01-05', 'action': 'buy', 'shares': 100, 'price': 10.0},
        {'date': None, 'action': 'sell', 'shares': 50, 'price': 12.0, 'realized_pnl': 100.0},
    ]
    dated = [trades[0], {**trades[1], 'date': '2026-01-06'}]
    assert moving_average_cost(trades) == moving_average_cost(dated) == (10.0, 50.0)
    total, note = realized_as_of([{'ticker': 'X', 'trades': trades}], '2025-12-01', {'X': 0})
    assert total == 0 and note == ''
