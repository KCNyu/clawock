"""Historical provider slots are separate from synthetic portfolio inputs."""
from copy import deepcopy

import pytest

from clawock import distributions
from clawock.decision import ledger, shadow
from clawock.market_data import bars, tencent_daily
from clawock.portfolio.math import CashInputError, moving_average_cost
from clawock.strategies.plugins import daily_bars


@pytest.fixture(autouse=True)
def events(tmp_path, monkeypatch):
    monkeypatch.setattr(distributions, "_path", lambda: tmp_path / "distributions.jsonl")


def action(day, text, dividend=""):
    # Only slot 7 and the date are historical in the two replays below.
    slot = {"FHcontent": dividend, "hgcgContent": text, "cqr": day}
    return tencent_daily.classify_adjusted_rows({"qfqday": [[day, *([None] * 5), slot]]})[2]


def test_rklx_historical_slot_and_raw_closes(tmp_path, monkeypatch):
    day = "2025-12-09"
    raw = [{"date": "2025-12-08", "open": 77.83, "high": 84.67, "low": 75.21, "close": 82.32},
           {"date": day, "open": 27.02, "high": 29.7, "low": 26.08, "close": 29.36}]
    monkeypatch.setattr(bars, "BARS_DIR", tmp_path)
    monkeypatch.setattr(bars, "CONFLICT_LOG", tmp_path / "conflicts.jsonl")
    monkeypatch.setattr(bars, "_last_closed_session", lambda leg: day)
    monkeypatch.setattr(ledger, "bars_dir", lambda: tmp_path)
    monkeypatch.setattr(ledger, "_BAR_CACHE", {})
    bars.merge("RKLX", raw, False)
    flagged = bars.load_bars("RKLX")["bars"][day]
    assert flagged["implausible_move"] == "64.3%"
    assert ledger.condition_execution({}, flagged)[2] == "implausible_move"
    assert ledger.bar("RKLX", day)["implausible_move"] == "64.3%"
    actions = action(day, "每1股拆分成3股")
    monkeypatch.setattr(tencent_daily, "fetch_daily_with_basis", lambda *a, **kw: ([], "adjusted", actions))
    daily_bars.DailyBars("qfq").fetch("usRKLX.OQ")
    regraded = ledger.bar("RKLX", day)
    assert regraded["split_ratio"] == 3 and "implausible_move" not in regraded
    assert ledger.condition_execution({"action": "hold"}, regraded)[2] != "implausible_move"
    bars.grade_stored("RKLX")
    assert bars.load_bars("RKLX")["bars"][day]["split_ratio"] == 3


def test_sqqq_historical_slot_with_synthetic_fractional_holding():
    distributions.record("usSQQQ.OQ", action("2025-11-20", "每5股合成1股"))
    portfolio = {"portfolios": {"us": {"holdings": [{"ticker": "SQQQ", "shares": 7}]}}}
    before = deepcopy(portfolio)
    pending = distributions.pending(portfolio["portfolios"])
    assert pending[0]["ratio"] == 0.2 and "零碎股，暂不折现" in pending[0]["note"]
    result = shadow.build_shadow_portfolio(portfolio, [], as_of="2025-11-21", matched={})
    assert result["pending_splits"] == pending
    assert portfolio == before


def test_synthetic_replay_conflict_and_bad_print():
    day = "2025-10-06"
    rows = action(day, "每1股拆分成3股", "每股分配1美元")
    distributions.record("usX.N", rows + rows)
    first = distributions.replay()
    distributions.record("usX.N", action(day, "每2股拆分成6股"))
    assert first == distributions.replay() and len(first) == 2
    assert {row["type"] for row in first} == {"split", "dividend"}
    assert first == sorted(first, key=lambda row: row["idempotency_key"])
    pair = {"2025-10-03": {"close": 90}, day: {"open": 10, "high": 11, "low": 9, "close": 10}}
    assert bars.bar_checks.flag_implausible_moves(pair, splits=distributions.splits("X"))[day]["implausible_move"]
    distributions.record("usX.N", action(day, "每1股拆分成9股") + action("2025-01-01", "未解析"))
    assert distributions.splits("X")[day] is None
    assert distributions.replay()[0]["event_date"] == "2025-01-01"
    with pytest.raises(CashInputError, match="expected buy or sell"):
        moving_average_cost([{"action": "split"}])
