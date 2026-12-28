"""Research-only cash scenarios for the brief. Never produce a setup or order."""
from datetime import date, timedelta
from decimal import Decimal, ROUND_DOWN

from clawock.instruments import is_leveraged_holding
from clawock.safe_io import carried_value, to_finite_number


def purchases(holdings, today):
    """Gross monthly spend, including closed positions. Sales never reload it."""
    fills, previous = [], []
    start = today.replace(day=1)
    last_start = (start - timedelta(days=1)).replace(day=1)
    for holding in holdings:
        for trade in holding.get("trades") or []:
            if trade["action"] == "sell":
                continue
            day = date.fromisoformat(trade["date"][:10])
            if day > today or day < last_start:
                continue
            price = to_finite_number(trade.get("price"))
            shares = to_finite_number(trade.get("shares"))
            if trade["action"] != "buy" or min(price or 0, shares or 0) <= 0:
                raise ValueError("unknown monthly spend")
            target = fills if day >= start else previous
            target.append(dict(ticker=holding["ticker"], date=day.isoformat(),
                               price=price, shares=shares, amount=round(price * shares, 6)))
    return sorted(fills, key=lambda fill: fill["date"]), previous


def scenario(row, signal, holding, terms, capital, budget, remaining, prior):
    """Only model the next rung. Never roll a missed rung into today's amount."""
    tech, execution = row["technical"], row["execution"]
    state = row["thesis"]["state"]
    if row["constraints"]["forced_action_one_of"]:
        return "风控强制动作优先"
    if is_leveraged_holding(holding) or tech["is_proxy"]:
        return "杠杆或代理排除"
    if state == "broken":
        return "论题失效，复核减仓或退出"
    close = to_finite_number(signal.get("close"))
    ma = to_finite_number(signal.get("ma200"))
    if not tech["usable"] or min(close or 0, ma or 0) <= 0:
        return "缺有效收盘或 MA200"
    view = row["quant"].get("left_side")
    if close <= ma:
        return f"收盘 {close:g} ≤ MA200 {ma:g}，复核减仓或退出"
    if view and close <= view["invalidation_price"]:
        return "跌至失效位，复核减仓或退出"
    if row["risk"] or row["facts"].get("concentration_review"):
        return "风险复核，禁止加仓"
    if state != "intact":
        return "趋势未破，待核论题"
    info = row["information"]
    score = to_finite_number(info.get("signed_score"))
    if (info["status"] != "active" or score is None or score < 0
            or (view and view["gate"])):
        return "资讯或同业未通过"
    if not view:
        return "持有观察，未触发左侧"
    if view["mode"] not in ("observe", "authorize") or set(execution["blockers"]) - {"no_approved_setup"}:
        return "执行条件未通过"
    used = len(prior)
    weights = terms["weights"]
    if used >= min(len(weights), len(view["rungs"])):
        return "本月档位用尽"
    price = view["rungs"][used]
    if prior and price >= min(fill["price"] for fill in prior):
        return "持有观察，下一档须低于本月买价"
    if price <= max(ma, view["invalidation_price"]):
        return "下一档低于趋势保护线"
    lot = execution["lot_size"]
    room = min(remaining, capital * terms["name_fraction"] - carried_value(holding),
               execution["position_room_shares"] * price,
               budget * weights[used] / sum(weights))
    unit = Decimal(str(lot or 0)) * Decimal(str(price))
    units = Decimal(str(room)) // unit if unit > 0 else 0
    if units < 1:
        return "预算或单票余量不足一手"
    amount = (units * unit).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    status = "已到价" if close <= price else "持有待价"
    return (f"{status}，第{used+1}/{len(weights)}档 ≤{price:g}，"
            f"模拟金额 {amount:.2f}，失效位 {view['invalidation_price']:g}，"
            f"收盘须高于 MA200 {ma:g}")


def observe(packet, portfolio, signals, policy):
    """Return the per-leg audit snapshot and compact brief lines."""
    left = policy.get("left_side") or {}
    terms = left.get("cash_observation")
    if not terms or not left.get("enabled") or left.get("mode") not in ("observe", "authorize"):
        return {}, []
    today = date.fromisoformat(packet["date"][:10])
    audit, lines = {}, []
    for key, leg, currency in (("us_stocks", "US", "USD"), ("hk_stocks", "HK", "HKD")):
        holdings = (portfolio.get("portfolios", {}).get(key) or {}).get("holdings") or []
        if not holdings:
            continue
        try:
            fills, previous = purchases(holdings, today)
        except (KeyError, TypeError, ValueError):
            lines.append(f"{leg} 流水不全，暂停试算")
            continue
        active = [h for h in holdings if (h.get("shares") or 0) > 0]
        capital = sum(carried_value(h) for h in active)
        budget = min(terms["monthly_cap"][leg], capital * terms["leg_fraction"])
        cash = packet["portfolio"]["cash_available"].get(leg) or 0
        remaining = max(0, min(cash, budget - sum(f["amount"] for f in fills)))
        reads = {}
        audit[leg] = dict(currency=currency, buys=fills, previous_month_buys=previous,
                          budget=budget,
                          remaining=remaining, reads=reads)
        for holding in sorted(active, key=lambda h: h["ticker"]):
            ticker = holding["ticker"]
            row = packet["tickers"].get(ticker)
            if not row or row["leg"] != leg:
                continue
            prior = [f for f in fills if f["ticker"] == ticker]
            reads[ticker] = scenario(row, signals.get(ticker) or {}, holding, terms,
                                     capital, budget, remaining, prior)
        if reads:
            lines.append(f"{currency} 本月上限 {budget:.2f}，共享可用 {remaining:.2f}（各票互斥）")
            lines.extend(f"{ticker} · {read}" for ticker, read in reads.items())
    return audit, lines
