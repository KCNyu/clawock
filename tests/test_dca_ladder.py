import copy
from clawock import history_store
from pathlib import Path

import pytest

from clawock.decision import dca_ladder, left_side
from clawock.harness.brief_render import opportunity_section


POLICY = left_side.load_policy(Path(__file__).parents[1] / "config/left-side-policy.json")


def inputs():
    signal = dict(close=90, prior_20d_high=100, ma200=80, atr14_pct=4)
    view = left_side.observe(signal, POLICY, leveraged=False, thesis_state="intact", blockers=[])
    row = dict(leg="US", technical=dict(usable=True, is_proxy=False),
               execution=dict(blockers=["no_approved_setup"], lot_size=1, position_room_shares=100),
               constraints=dict(forced_action_one_of=[]), thesis=dict(state="intact"),
               information=dict(status="active", signed_score=0), risk=[], facts={},
               quant=dict(left_side=view))
    packet = dict(tickers={"MSFT": row}, date="2026-06-20",
                  portfolio=dict(cash_available=dict(US=700)))
    holdings = [dict(ticker="MSFT", current_value=900, shares=10, trades=[]),
                dict(ticker="OTHER", current_value=20100, shares=100)]
    return packet, dict(portfolios=dict(us_stocks=dict(holdings=holdings))), {"MSFT": signal}


def test_observation_never_changes_authority_and_records_actual_spend(tmp_path):
    packet, portfolio, signals = inputs()
    before = copy.deepcopy(packet)
    buys = portfolio["portfolios"]["us_stocks"]["holdings"][0]["trades"]
    for n, expected in enumerate(["92.80", "178.40", "256.80", None]):
        audit, lines = dca_ladder.observe(packet, portfolio, signals, POLICY)
        rendered = opportunity_section({"opportunity": {"cash_observation": lines}})
        assert "仅观察" in rendered
        if expected:
            assert f"模拟金额 {expected}" in rendered
        else:
            assert "档位用尽" in rendered
        assert audit["US"]["remaining"] == 600 - n * 95
        buys.append(dict(date="2026-06-15", action="buy", shares=1, price=95))
    assert packet == before
    path = tmp_path / "forward.jsonl"
    left_side.record_history(packet, path, cash_observation=audit)
    assert history_store.load_series(path)[0]["cash_observation"]["US"]["buys"][0]["amount"] == 95


@pytest.mark.parametrize("key,change,reason", [
    ("technical", {"usable": False}, "缺有效"),
    ("thesis", {"state": "unknown"}, "待核"),
    ("thesis", {"state": "broken"}, "退出"),
    ("information", {"signed_score": -0.01}, "资讯"),
    ("facts", {"concentration_review": {"weight_pct": 40}}, "风险"),
    ("execution", {"blockers": ["open_add_order"]}, "执行"),
    ("constraints", {"forced_action_one_of": ["cut"]}, "强制"),
    ("execution", {"lot_size": 100}, "一手"),
    ("quant", {"left_side": None}, "持有观察"),
])
def test_gates(key, change, reason):
    packet, portfolio, signals = inputs()
    packet["tickers"]["MSFT"][key].update(change)
    _, lines = dca_ladder.observe(packet, portfolio, signals, POLICY)
    assert reason in lines[-1] and "模拟金额" not in lines[-1]


def test_break_leverage_and_closed_name_spend():
    packet, portfolio, signals = inputs()
    holdings = portfolio["portfolios"]["us_stocks"]["holdings"]
    holdings.append(dict(ticker="OLD", shares=0, trades=[
        dict(date="2026-06-01", action="buy", shares=6, price=95),
        dict(date="2026-06-02", action="sell", shares=6, price=100)]))
    assert "一手" in dca_ladder.observe(packet, portfolio, signals, POLICY)[1][-1]
    signals["MSFT"]["ma200"] = 90
    assert "退出" in dca_ladder.observe(packet, portfolio, signals, POLICY)[1][-1]
    holdings[0]["is_leveraged_etf"] = True
    assert "排除" in dca_ladder.observe(packet, portfolio, signals, POLICY)[1][-1]


def test_month_boundary_and_invalid_receipts():
    packet, portfolio, signals = inputs()
    trades = portfolio["portfolios"]["us_stocks"]["holdings"][0]["trades"]
    trades.append(dict(action="buy", price=101, shares=2, date="2026-05-31"))
    audit, lines = dca_ladder.observe(packet, portfolio, signals, POLICY)
    assert audit["US"]["previous_month_buys"][0]["amount"] == 202
    assert audit["US"]["remaining"] == 600 and "第1/3档" in lines[-1]
    trades.append(dict(action="buy", date="2026-06-01", price=None, shares=2))
    assert "暂停试算" in dca_ladder.observe(packet, portfolio, signals, POLICY)[1][-1]
