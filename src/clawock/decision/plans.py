"""What the 08:03 brief already decided, for the crons that run after it.

The daily deep brief writes `memory/{date}-plan.json` and appends its decisions to
`memory/decisions.jsonl`. Until this module existed, nothing downstream read either
one: the 09:30 report and every 30-minute intraday slot rebuilt their view of the
day from prices alone.

That gap is not cosmetic. A later market report can otherwise attach a timing
condition to a position the morning plan already classified as a mandatory risk
reduction. Downstream runs must consume the decision ledger instead of rebuilding
the day's intent from prices.

The ledger is the source of truth, not the plan file: `clawock mark-followed` writes
execution status back to `decisions.jsonl` only. Reading the plan file alone would
keep proposing an order that already filled.

Nothing here may raise. A brief artifact must never be able to red a
market-reporting cron, so every failure path degrades to "no plan context" and the
report is written from prices, exactly as it was before this module.
"""
from __future__ import annotations

import json
from pathlib import Path

from clawock import sessions as _cal
from clawock.decision import daily_action
from clawock.decision import ledger as decision_v2
from clawock.decision.actions import PASSIVE_ACTIONS
from clawock.decision import risk as risk_ledger
from clawock.workspace import workspace_root

WS = workspace_root()
MEMORY = WS / "memory"
LEDGER = MEMORY / "decisions.jsonl"

# A day's plan is 7 decisions; a backlog of hanging swaps has run to 5 on top of
# that. Past ~12 the context stops being a checklist and starts being a document.
MAX_DECISIONS = 12
RATIONALE_CHARS = 180
EXEC_MODE_CHARS = 240

# An order still waiting on the market. `followed`/`not_followed` are terminal:
# `clawock mark-followed` has already recorded what happened, so re-proposing the action
# would be arguing with the ledger.
OPEN_EXECUTION = "unknown"
ADD_ACTIONS = {"add_only_on_trigger", "add_on_breakout"}


def _trim(text, limit):
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _load_ledger(path):
    """Read one generation for both the tolerant display and strict add gate."""
    rows = []
    tickers = set()
    error = None
    if not path.exists():
        return rows, [], error
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            if error is None:
                error = f"ValueError: decision ledger line {line_no} is unreadable"
            # Display has always accepted extra whitespace and skipped torn rows.
            try:
                rows.append(json.loads(line.strip()))
            except json.JSONDecodeError:
                pass
            continue
        rows.append(row)
        if error is None:
            try:
                if _is_open(row) and row.get("action") in ADD_ACTIONS:
                    tickers.add(str(row.get("ticker") or ""))
            except Exception as exc:  # noqa: BLE001 — never return a partial safety view
                error = f"{type(exc).__name__}: {exc}"[:200]
    return rows, [] if error else sorted(tickers - {""}), error


def _is_open(row):
    execution = (row.get("execution") or {}).get("status")
    evaluation = (row.get("evaluation") or {}).get("status")
    return execution == OPEN_EXECUTION and evaluation == "pending"


def _overridden_risk_tickers(ledger_path=None):
    """Tickers whose risk_rule discipline the user has explicitly overridden.

    `clawock risk override <breach_id>` marks a breach record as overridden
    (status=overridden, override.status=active, TTL-bound). A user who keeps
    adding to SPCH while the system daily re-hangs a "SPCH cut" risk_rule order
    is not going to execute it — repeating it every slot is the #552 churn. This
    returns the tickers with an active override so `open_decisions_context` can
    stop carrying their risk_rule cuts while every other gate stays untouched.
    """
    try:
        ledger = risk_ledger.load_ledger(
            Path(ledger_path) if ledger_path else risk_ledger.LEDGER)
    except Exception:  # noqa: BLE001 — a broken breach ledger must not red a report cron
        return set()
    overridden = set()
    for row in ledger.get("records") or []:
        if risk_ledger.override_is_active(row) and row.get("ticker"):
            overridden.add(str(row["ticker"]))
    return overridden


def _standing_risk_tickers(ledger_path=None):
    """Tickers whose breach today's brief chose to let stand (risk.py `_adaptive`).

    Same carry-over problem as an override (#552): once the morning plan holds a
    breach the book keeps declining, every intraday slot re-reading last week's open
    "SPCH cut" as an unfilled swap is the nagging the choice was made to stop. Unlike an
    override these rows are NOT settled — nobody declined them explicitly, so they keep
    their own evaluation — they are only not re-announced. Reads the choice the brief
    postflight filed, so a day the model re-raised the breach carries it as before.
    """
    try:
        ledger = risk_ledger.load_ledger(
            Path(ledger_path) if ledger_path else risk_ledger.LEDGER)
    except Exception:  # noqa: BLE001 — a broken breach ledger must not red a report cron
        return set()
    tickers = set()
    for row in ledger.get("records") or []:
        adaptive = row.get("adaptive") or {}
        choices = adaptive.get("stances") or []
        if (row.get("status") == "open" and adaptive.get("may_stand")
                and choices and choices[-1].get("choice") == "stand"):
            tickers |= risk_ledger._targets(row)
    return tickers


def paired(row, decisions):
    """Bind the funding leg before market, execution and display filters."""
    group = row.get("decision_group_id")
    if not group or row.get("action") not in ADD_ACTIONS or "sell_legs" in row:
        return row
    sellers = [{"ticker": other["ticker"],
                "status": other.get("execution_status") or (other.get("execution") or {}).get("status")}
               for other in decisions if isinstance(other, dict) and other.get("ticker")
               and other.get("decision_group_id") == group
               and other.get("plan_date") == row.get("plan_date")
               and daily_action.DIRECTIONS.get(other.get("action")) in ("reduce", "exit")]
    return {**row, "sell_legs": sellers} if sellers else row


def execution_label(status):
    return {"pending": "待执行", "submitted": "已委托", "placed": "已委托", "filled": "已成交",
            "followed": "已执行", "not_followed": "未执行", "partial": "部分执行",
            "cancelled": "已取消", "expired": "已过期"}.get(status, "执行待核验")


def prerequisite(row):
    return "；".join(f"仅在 {leg['ticker']} 卖出成交后买入（卖腿{execution_label(leg.get('status'))}）"
                    for leg in row.get("sell_legs", ()))


def daily_entry(row, decisions=()):
    """One normalized plan/ledger row for every consumer."""
    size = row.get("size") or {}
    condition = row.get("condition") or {}
    return {
        **daily_action.lineage(row),
        **({"sell_legs": legs} if (legs := paired(row, decisions).get("sell_legs")) else {}),
        "decision_id":      row.get("decision_id"),
        "plan_date":        row.get("plan_date"),
        "decision_group_id": row.get("decision_group_id"),
        "direction": daily_action.DIRECTIONS.get(row.get("action")),
        "ticker":           row.get("ticker"),
        "leg":              row.get("leg"),
        "action":           row.get("action"),
        "valid_for_sessions": condition.get("valid_for_sessions"),
        "condition":        condition.get("type"),
        "condition_detail": _trim(condition.get("description"), 80),
        # The number the condition IS. Projected for the same reason sizes are
        # (#120): a downstream slot that has to restate it from memory gets it
        # wrong, and one that cannot see it at all says nothing. Dropping it
        # cost the 2026-09-07 HK session — 00100 carried `price_above 365`,
        # traded to 393 in the morning, and all eight intraday slots could only
        # report a generic 异动 because the context said "price_above" with no
        # price. It closed at 350.8 and the trim never happened, for the second
        # session running.
        "condition_price":  condition.get("price"),
        # Sizes are quoted, never restated from memory: the 2026-07-27 slot said
        # "6200 股" for a swap the plan sized at 1000 (issue #120).
        "shares":           0 if row.get("action") in PASSIVE_ACTIONS else size.get("shares"),
        "pct":              0 if row.get("action") in PASSIVE_ACTIONS else size.get("pct"),
        "confidence":       row.get("confidence"),
        "driven_by":        row.get("driven_by"),
        "execution_status": (row.get("execution") or {}).get("status"),
        "rationale":        _trim(row.get("rationale"), RATIONALE_CHARS),
    }


_entry = daily_entry  # historical replay callers


PRICE_CONDITIONS = {"price_above": "≥", "price_below": "≤"}


# Printed by the harness on the report and intraday cards (#2840). An order's
# size used to reach the reader only through the model's prose, which the skill
# told it to copy from `open[].shares`; anything the model can copy the card
# can print.
ORDER_BLOCK_HEADER = "📋 未成交计划（账本原样，不是新建议）"
ORDER_ACTION_WORDS = {
    "cut": "清仓", "trim_on_rebound": "反弹减仓", "t_only": "做T",
    "add_only_on_trigger": "触发加仓", "add_on_breakout": "突破加仓",
}
ORDER_CONDITION_WORDS = {
    "open": "开盘", "index_breakdown": "指数破位", "event": "事件触发",
    "manual": "手动", "always": "随时",
}
MAX_ORDER_LINES = 6


def condition_words(row):
    return " · ".join(filter(None, (_timing(row), prerequisite(row))))


def _timing(row):
    kind, price = row.get("condition"), row.get("condition_price")
    if kind in PRICE_CONDITIONS and type(price) in (float, int):
        return PRICE_CONDITIONS[kind] + str(price).removesuffix(".0")
    return ORDER_CONDITION_WORDS.get(kind, "条件见简报")


def order_rows(plan_context):
    """Structured display rows with a separate overflow count.

    An order is an open decision with a positive share count. `hold_and_watch`
    / `watch` rows carry no size and are a stance, not something waiting to
    fill, so they are not printed as pending trades. Every value is the
    ledger's own; nothing is derived here.
    """
    context = plan_context or {}
    if context.get("error") or context.get("open_add_gate_error"):
        return []
    today = context.get("plan_date")
    orders = [row for row in (context.get("open") if isinstance(context.get("open"), list) else [])
              if isinstance(row, dict)
              and row.get("action") not in PASSIVE_ACTIONS and isinstance(row.get("shares"), (int, float))
              and not isinstance(row.get("shares"), bool)
              and row["shares"] == row["shares"] and row["shares"] not in (float("inf"), float("-inf"))
              and row["shares"] > 0]
    limit = len(orders) if context.get("daily_generation") else MAX_ORDER_LINES
    rows = [{**paired(row, orders), "carried": bool(today and row.get("plan_date") and row["plan_date"] != today)}
            for row in orders[:limit]]
    if len(orders) > limit:
        rows.append({"omitted": len(orders) - limit})
    return rows


def order_text(row, *, card=False):
    if row.get("omitted"):
        return f"另有 {row['omitted']} 条未列出"
    name = row.get("ticker")
    action = ORDER_ACTION_WORDS.get(row.get("action"), row.get("action"))
    bits = [f"{action} {int(row['shares'])}股", condition_words(row)]
    if row.get("driven_by") == "risk_rule":
        bits.append("风控纪律")
    if row.get("carried"):
        bits.append(f"{row['plan_date']} 挂起")
    if card or row.get("execution_status") not in (None, "unknown"):
        bits.append(execution_label(row.get("execution_status")))
    return " · ".join(bits) if card else f"{name} " + "｜".join(bits)


def order_lines(plan_context):
    return [order_text(row) for row in order_rows(plan_context)]


def plan_holds(plan_context):
    """Tickers today's open plan holds: every open decision on them is a stance.

    `hold_and_watch` / `watch` is the plan's answer for the name, not an order,
    so a card must not list a cost-basis stop on it as something to do today
    (2026-10-26 港股收盘: four 「止损线已破」 rows over prose that said 「不加不减」,
    the plan holding all four). A name with any sized or active decision is not
    held. Legacy truncated contexts can hide a conflicting order. The
    daily view resolves conflicts for the whole ledger before truncation.
    """
    if (plan_context or {}).get("truncated") and not plan_context.get("daily_generation"):
        return set()
    rulings = {}
    for row in (plan_context or {}).get("open") or []:
        if row.get("ticker"):
            rulings.setdefault(str(row["ticker"]), set()).add(row.get("action"))
    return {ticker for ticker, actions in rulings.items() if actions <= PASSIVE_ACTIONS}


def apply_policies(context, policies):
    from clawock.decision import intraday_policy
    conflicts = intraday_policy.plan_conflicts(policies, context)
    if not conflicts:
        return context
    view = intraday_policy.without_conflicting_orders(policies, context)
    groups = {row['decision_group_id'] for row in context['open']
              if row.get('decision_group_id') and row not in view['open']}
    view['open'] = [row for row in view['open'] if row.get('decision_group_id') not in groups]
    added_lines = [f"{c['ticker']} 持仓政策优先，暂停冲突计划" for c in conflicts]
    view['rulings'] = [*context.get('rulings', []), *added_lines]
    existing_entries = context.get('ruling_entries')
    if isinstance(existing_entries, list):
        base_entries = list(existing_entries)
    else:
        base_entries = [
            {'kind': 'ruling', 'ticker': None, 'detail': msg, 'group_key': None, 'line': msg}
            for msg in context.get('rulings', []) if isinstance(msg, str) and msg.strip()
        ]
    view['ruling_entries'] = [
        *base_entries,
        *(
            {
                'kind': 'policy_conflict', 'ticker': c['ticker'],
                'detail': '持仓政策优先，暂停冲突计划', 'group_key': None,
                'line': f"{c['ticker']} 持仓政策优先，暂停冲突计划",
            }
            for c in conflicts
        ),
    ]
    view['daily_generation'] = daily_action.generation(view['open'])
    return view


def stance_entries(context) -> list[dict]:
    """Structured plan stance & ruling entries for rendering without Chinese text parsing."""
    ctx = context or {}
    if ctx.get('error') or ctx.get('open_add_gate_error'):
        msg = '计划账本未核验，暂停操作并复核'
        return [{'kind': 'error', 'ticker': None, 'detail': msg, 'group_key': None, 'line': msg}]
    entries: list[dict] = []
    raw_entries = ctx.get('ruling_entries')
    if isinstance(raw_entries, list):
        for item in raw_entries:
            if isinstance(item, dict):
                entries.append(dict(item))
    else:
        for msg in ctx.get('rulings') or []:
            if isinstance(msg, str) and msg.strip():
                clean = msg.strip()
                entries.append({
                    'kind': 'ruling', 'ticker': None, 'detail': clean,
                    'group_key': None, 'line': clean,
                })
    for name in ctx.get('overridden_by_user') or []:
        detail = '用户覆盖生效，旧风控单已收回'
        entries.append({
            'kind': 'override', 'ticker': str(name), 'detail': detail,
            'group_key': None, 'line': f'{name} {detail}',
        })
    for name in ctx.get('standing_by_choice') or []:
        detail = '沿用已登记的风控复核决定，旧单不重挂'
        entries.append({
            'kind': 'standing', 'ticker': str(name), 'detail': detail,
            'group_key': None, 'line': f'{name} {detail}',
        })
    if ctx.get('truncated'):
        msg = '计划超出展示上限，须核对完整账本'
        entries.append({'kind': 'truncated', 'ticker': None, 'detail': msg, 'group_key': None, 'line': msg})
    open_rows = ctx.get('open') if isinstance(ctx.get('open'), list) else []
    for row in open_rows:
        if isinstance(row, dict) and row.get('action') in PASSIVE_ACTIONS:
            detail = '持有（不下单）' if row['action'] == 'hold_and_watch' else '保留现金，观察（不下单）'
            code = str(row.get('ticker') or '')
            if code:
                entries.append({
                    'kind': 'hold' if row['action'] == 'hold_and_watch' else 'watch',
                    'ticker': code, 'detail': detail,
                    'group_key': detail, 'line': f'{code} {detail}',
                })
    return entries


def stance_lines(context):
    return [entry['line'] for entry in stance_entries(context)]


def append_order_block(block, plan_context):
    """`block` with the open orders under their own header; unchanged when none."""
    lines = order_lines(plan_context)
    if not lines or not block:
        return block
    return "\n".join([block, "", ORDER_BLOCK_HEADER, *(f"  ◆ {line}" for line in lines)])


def triggered_conditions(plan_context, prices):
    """Which of the plan's open price conditions this quote set satisfies.

    Pure and total: `prices` is `{ticker: last}`, the return is a list of rows
    the caller renders and alerts on. Nothing here reads the tape or the clock,
    so the rule can be asserted rather than observed on a live slot.

    Only `price_above` / `price_below` are evaluated — 223 of the 245 priced
    conditions in the ledger, and the only two whose subject is a holding the
    holdings table quotes. `index_breakdown` carries a price for an INDEX; a
    holding's last is not an answer to it, and guessing would be worse than
    staying quiet.

    A missing or unparseable quote yields no row. "I could not check" and "the
    condition is not met" must not be the same output — that conflation is the
    2026-09-07 defect one layer down.
    """
    if (plan_context or {}).get("open_add_gate_error"):
        return []
    hits = {}
    for entry in (plan_context or {}).get("open") or []:
        if entry.get("action") in PASSIVE_ACTIONS:
            continue
        kind = entry.get("condition")
        target = entry.get("condition_price")
        if kind not in PRICE_CONDITIONS:
            continue
        if not isinstance(target, (int, float)) or isinstance(target, bool):
            continue
        last = prices.get(entry.get("ticker")) if prices else None
        if not isinstance(last, (int, float)) or isinstance(last, bool):
            continue
        if not (last >= target if kind == "price_above" else last <= target):
            continue
        # One line per condition, not per row that restates it. The 08:03 brief
        # re-hangs an unfilled order under a fresh decision_id, so on
        # 2026-09-07 the same 00100 trim at ≥365 was open twice — today's and
        # the 9/4 one it had already failed to execute. Printing it twice is
        # noise; printing it once and SAYING it is the second session is the
        # sentence that day needed.
        key = (entry.get("ticker"), entry.get("action"), kind, float(target))
        row = hits.get(key)
        if row is None:
            hits[key] = {
                "decision_id": entry.get("decision_id"),
                "plan_date": entry.get("plan_date"),
                "ticker": entry.get("ticker"),
                "action": entry.get("action"),
                "condition": kind,
                "condition_price": float(target),
                "last": float(last),
                # Signed distance past the line, so a slot can say how far the
                # trigger is blown rather than only that it is.
                "through_pct": round((last - target) / target * 100, 2) if target else None,
                "shares": entry.get("shares"),
                **({"sell_legs": entry["sell_legs"]} if entry.get("sell_legs") else {}),
                "execution_status": entry.get("execution_status"),
                "open_since": entry.get("open_since", entry.get("plan_date")),
                "restated_count": entry.get("restated_count", 1),
            }
            continue
        row["restated_count"] += 1
        # The oldest plan_date is the one that matters: it dates how long this
        # condition has been met-and-unexecuted.
        for field in ("open_since",):
            if entry.get("plan_date") and (
                    not row[field] or str(entry["plan_date"]) < str(row[field])):
                row[field] = entry["plan_date"]
    return list(hits.values())


def _plan_extras(plan_date, memory_dir):
    """exec_mode from the plan file — the one field the ledger does not carry.

    2026-07-27's was 'ALL SWAPS USE MARKET-ON-OPEN (MOO), NOT LIMIT ORDERS', which
    is exactly the instruction a later slot must not contradict with a limit-style
    'wait for a pullback' suggestion.
    """
    path = memory_dir / f"{plan_date}-plan.json"
    if not path.exists():
        return None
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    override = (plan.get("exec_mode") or {}).get("today_override")
    return _trim(override, EXEC_MODE_CHARS) or None


def _settle_override_backlog(dropped_rows, ledger_path):
    """Batch-settle risk_rule cuts hidden by an active user override (#609).

    #552 only filtered the read side: the ledger kept accumulating a daily
    "SPCH cut" as `unknown` forever, and the moment the override TTL expired
    the whole backlog re-entered the open queue and could crowd out the day's
    fresh decisions. Settling writes `execution.status=overridden_by_user` in
    the same pass that hides the rows — the ledger stays append-consistent,
    the unknown bucket stops growing, and expired overrides have nothing left
    to flood back. Idempotent: settled rows are no longer open, so later calls
    find nothing to settle.
    """
    settled_ids = {row.get("decision_id") for row in dropped_rows
                   if row.get("decision_id")}
    if not settled_ids:
        return
    with decision_v2.ledger_lock(ledger_path):
        full = decision_v2.load_decisions(ledger_path)
        changed = 0
        for row in full:
            if row.get("decision_id") not in settled_ids:
                continue
            execution = dict(row.get("execution") or {})
            if execution.get("status") != OPEN_EXECUTION:
                continue
            execution["status"] = "overridden_by_user"
            execution["source"] = "risk_override"
            row["execution"] = execution
            changed += 1
        if changed:
            decision_v2.write_decisions(full, ledger_path)


def watch_levels(*, today=None, memory_dir=None) -> dict:
    """The book- and index-level lines this morning's plan wrote down.

    Carried into the intraday context for the same reason `condition_price` is:
    **the process that watches the tape could not see the numbers the process
    that wrote the plan set.** On 2026-09-08 the plan named
    `hstech_breakdown: 4500` and `book_force_derisk_usd: -3500`; HSTECH traded
    around 4460–4530 and the book sat at −5,401 USD, and not one of the day's
    intraday slots could quote either line, because `watch_levels` existed only
    in the morning card and the plan file (#1337 is the same shape one level
    down: context full of risk and state, none of the day's own levels).

    Carried verbatim, and deliberately not evaluated here. `plan_surface.
    triggered_conditions` can do arithmetic on a decision's `price_above`
    because that field is typed and its subject is a holding the quote table
    prices. These keys are free text the model invents each morning — the same
    name could mean a level, a daily move or a cumulative P&L — so computing a
    breach would be inventing a meaning nobody declared. Naming what the plan
    said is the part that is true.
    """
    try:
        memory = Path(memory_dir) if memory_dir else MEMORY
        today = today or _cal.hkt_today().isoformat()
        plan = json.loads((memory / f"{today}-plan.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    levels = plan.get("watch_levels")
    return dict(levels) if isinstance(levels, dict) else {}


def open_decisions_context(*, leg=None, today=None, ledger=None, memory_dir=None, settle=True):
    """Open decisions the report/intraday prose has to reconcile against.

    `leg` scopes to 'HK' or 'US' so a港股 slot is not handed five US swaps. Rows
    carried over from an earlier plan date are kept — a swap that never filled is
    the single most important thing a later slot can tell kcn about.
    """
    try:
        ledger_path = Path(ledger) if ledger else LEDGER
        memory = Path(memory_dir) if memory_dir else MEMORY
        today = today or _cal.hkt_today().isoformat()

        rows, open_add_tickers, open_add_gate_error = _load_ledger(ledger_path)
        all_markets = rows
        if leg:
            rows = [row for row in rows if str(row.get("leg", "")).upper() == leg.upper()]
        # User-overridden risk discipline is not carried over (#552): the breach
        # ledger's active override already says the user knows and keeps the
        # position, so re-hanging the same risk_rule cut every slot is churn, not
        # discipline. Other decisions on the same ticker stay untouched.
        overridden_tickers = _overridden_risk_tickers(
            ledger_path=memory / "risk_breaches.json")
        standing_tickers = _standing_risk_tickers(
            ledger_path=memory / "risk_breaches.json") - overridden_tickers
        standing_hidden = sorted({
            str(row.get("ticker")) for row in rows
            if _is_open(row) and str(row.get("ticker") or "") in standing_tickers
            and row.get("driven_by") == "risk_rule"
            and row.get("action") in ("cut", "trim_on_rebound")})
        if standing_tickers:
            rows = [row for row in rows
                    if not (str(row.get("ticker") or "") in standing_tickers
                            and row.get("driven_by") == "risk_rule"
                            and row.get("action") in ("cut", "trim_on_rebound"))]
        dropped = []
        if overridden_tickers:
            def _is_overridden_cut(row):
                return (str(row.get("ticker") or "") in overridden_tickers
                        and row.get("driven_by") == "risk_rule"
                        and row.get("action") in ("cut", "trim_on_rebound"))
            dropped_rows = [row for row in rows if _is_open(row) and _is_overridden_cut(row)]
            dropped = sorted({str(row.get("ticker"))
                              for row in dropped_rows})
            rows = [row for row in rows if not _is_overridden_cut(row)]
            if dropped_rows and settle:
                # #609: settle, not just hide — see _settle_override_backlog.
                _settle_override_backlog(dropped_rows, ledger_path)
        rows, notices, ruling_entries = daily_action.resolve_structured(rows, today, _is_open)
        if not rows:
            if open_add_gate_error:
                return {"open_add_tickers": [], "open_add_gate_error": open_add_gate_error}
            quiet = {"rulings": notices, "ruling_entries": ruling_entries} if notices else {}
            if dropped:
                quiet["overridden_by_user"] = sorted(set(dropped))
            if standing_hidden:
                # Said, not dropped: a slot must be able to write "SPCH 的 cut 今天维持
                # 不重提" rather than read as if there were nothing on the book.
                quiet["standing_by_choice"] = standing_hidden
            return {"open_add_tickers": [], **quiet} if quiet else {}

        # Today's plan first, then the oldest carried-over orders: a swap hanging
        # since Friday is more urgent than one written this morning, but the
        # morning's plan is what the prose is being asked to execute.
        rows.sort(
            key=lambda row: (
                row.get("plan_date") != today,
                str(row.get("plan_date") or ""),
                -float(row.get("confidence") or 0),
            )
        )
        selected = rows[:MAX_DECISIONS]
        carried = [row for row in selected if row.get("plan_date") != today]

        context = {
            "plan_date":    today,
            "open":         [daily_entry(row, all_markets) for row in selected],
            "carried_over": len(carried),
            # Unlike `open`, this safety projection is never truncated.
            "open_add_tickers": open_add_tickers,
        }
        context["daily_generation"] = daily_action.generation(context["open"])
        context["rulings"] = notices
        context["ruling_entries"] = ruling_entries
        if dropped:
            context["overridden_by_user"] = sorted(set(dropped))
        if standing_hidden:
            context["standing_by_choice"] = standing_hidden
        if open_add_gate_error:
            context["open_add_gate_error"] = open_add_gate_error
        if len(rows) > MAX_DECISIONS:
            context["truncated"] = len(rows) - MAX_DECISIONS
        exec_mode = _plan_extras(today, memory)
        if exec_mode:
            context["exec_mode"] = exec_mode
        return context
    except Exception as exc:  # noqa: BLE001 — a plan artifact must never red a report cron
        # Fail soft, but as a VALUE, not as silence (#136). `{}` is also the
        # legitimate "no open decisions today" answer, so a read that throws used
        # to be indistinguishable from a clean day — and the report would write
        # prose accordingly. That is exactly the #119 defect coming back with no
        # signal: on 2026-07-27 the 09:30 report advised waiting for a pullback
        # while the day's plan held the same position as a risk_rule swap.
        message = f"{type(exc).__name__}: {exc}"[:200]
        return {"error": message, "open_add_tickers": [],
                "open_add_gate_error": message}


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(prog='clawock plan-context', description=__doc__)
    parser.add_argument("--leg", choices=["HK", "US"])
    parser.add_argument("--date")
    args = parser.parse_args(argv)
    print(json.dumps(
        open_decisions_context(leg=args.leg, today=args.date),
        ensure_ascii=False, indent=2,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
