"""The writer's brief: every citable fact, its value, and its exact ID.

Report writers used to receive file paths and mine `context.json` themselves.
That cost a dozen tool calls per run and let the model re-derive numbers the
deterministic side had already computed. This module renders one compact brief
from the same evidence catalog the binder expands, so:

* every `{{id}}` printed here is guaranteed to resolve (the catalog owns it);
* each fact is shown as a readable value plus the placeholder to repeat — the
  writer judges "+15.02%" from the value but copies the token, never the digits;
* the hard postflight obligations (anomaly attribution, peer panorama, per-name
  news cites, section coverage) are stated once with the exact token that
  satisfies them, so a draft no longer learns them from a rejected submit.

Fields postflight refuses to display (severity, grades, status booleans, action
labels) are translated into reader language here or left out: a writer that
cannot see the raw key cannot leak it into the prose.
"""

from __future__ import annotations

import re

from clawock import prose_claims, report_metrics, research_records
from clawock.report_metrics import (
    preview_num as _num, preview_pct as _pct, preview_scalar as _scalar,
)
from clawock.harness import report as report_contract
from clawock.harness.validation import action_scope, mentions_ticker

#: Keep the brief comfortably below the old 40 KiB context read. The cold
#: prompt is paid on every call of the run, so this is a budget, not taste.
MAX_BRIEF_CHARS = 16000

_META_NOTE = (
    "数据点逐字抄写 {{令牌}}，勿手写数字或英文键名；`...cite`/`research.*` 原位展开完整出处，令牌前勿重复标题；同条资讯只引一次。"
)
_RISK_LABELS = {"hard_stop": "硬止损", "soft_stop": "软止损", "trim": "减仓纪律"}
_DRIVER_LABELS = {"risk_rule": "风控纪律"}

def _news_signal_score(row: dict, ticker: str) -> int:
    """Prefer primary, current, explicitly identified records."""
    score = 100 * (row.get("grade") == "primary") + 20 * (row.get("stale") is False)
    if row.get("ticker") == ticker or mentions_ticker(row.get("title") or "", ticker):
        score += 10
    return score + 5 * (":" in str(row.get("published_at") or ""))


def _research_signal_score(row: dict, context: dict) -> int:
    score = 12 * (":" in str(row.get("published_at") or ""))
    return score - 5 * len(research_records.record_disclosures(row, context))


def _research_matches_ticker(ident: str, row: dict, ticker: str, context: dict) -> bool:
    """Join on an explicit subject or a same-packet exchange name/code pair."""
    if row.get("ticker"):
        return row["ticker"] == ticker
    title = str(row.get("title") or "")
    if ticker.casefold() in ident.casefold().split("_") or mentions_ticker(title, ticker):
        return True
    summary = (context.get("live_information") or {}).get("summary") or {}
    for source in summary.get(ticker) or []:
        if not isinstance(source, dict):
            continue
        match = re.match(r"([A-Za-z][A-Za-z0-9.-]+)[(（]" + re.escape(ticker) + r"[)）]",
                         str(source.get("title") or ""))
        if match and re.match(re.escape(match[1]) + r"(?![A-Za-z0-9.-])", title, re.I):
            return True
    return False


def _confidence_label(value) -> str:
    """Render a [0, 1] model confidence as reader-facing Chinese with unit, never a bare float."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if not (0 <= number <= 1):
        return ""
    pct = report_metrics.confidence_pct(number)
    if number >= 0.70:
        band = "信心较高"
    elif number >= 0.50:
        band = "信心中等"
    else:
        band = "信心偏低"
    return f"{band}（{pct}）"


def _trim(text, limit: int = 120) -> str:
    text = str(text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


class _Refs:
    """Map context pointers to the semantic IDs the binder will expand."""

    def __init__(self, catalog: dict):
        self.catalog = catalog
        self.by_pointer = {
            str(item.get("pointer") or ""): ident
            for ident, item in catalog.items()
            if isinstance(item, dict) and item.get("pointer")
        }

    def ident(self, pointer: str) -> str:
        return self.by_pointer.get(pointer.removeprefix("/ctx/").lstrip("/"), "")

    def token(self, pointer: str) -> str:
        ident = self.ident(pointer)
        return "{{" + ident + "}}" if ident else ""

def _first_id(refs: _Refs, catalog: dict, root: str) -> str:
    """One representative reader-facing ID under `root`, or ack token when leaf-less."""
    prefix = root + "/"
    fallback = ""
    for ident, item in catalog.items():
        pointer = str(item.get("pointer") or "")
        if not pointer.startswith(prefix):
            continue
        leaf = pointer.rsplit("/", 1)[-1]
        if leaf in {"decision_id", "breach_id", "episode_id", "confidence"} or leaf.endswith("_confidence"):
            continue
        if leaf in {"condition_price", "shares", "carried_over", "ticker", "days_open", "refreshed"}:
            return "{{" + ident + "}}"
        if not fallback:
            fallback = "{{" + ident + "}}"
    if fallback:
        return fallback
    ack_ident = f"{root}.ack"
    if ack_ident in catalog:
        return "{{" + ack_ident + "}}"
    return ""


def _join(parts) -> str:
    return "；".join(part for part in parts if part)


def _holdings(context: dict, refs: _Refs) -> list[str]:
    rows = context.get("holdings") or {}
    if not isinstance(rows, dict) or not rows:
        return []
    unrefreshed = set((context.get("quote_coverage") or {}).get("unrefreshed") or ())
    mover_tickers = {
        row.get("ticker")
        for row in (context.get("anomalies") or [])
        if isinstance(row, dict) and row.get("ticker")
    }
    out = [
        "（上方持仓表已展示股数/现价/今日涨跌；正文仅在归因或风控分析需要时引用，勿逐一复述平稳持仓价格）",
        "| 代码 | 现价 | 今日 |" + (" 备注 |" if unrefreshed else ""),
        "|---|---|---|" + ("---|" if unrefreshed else ""),
    ]
    for ticker, row in rows.items():
        if not isinstance(row, dict):
            continue
        base = f"/ctx/holdings/{ticker}"
        tag = f"{ticker}（异动）" if ticker in mover_tickers else ticker
        price = _preview(_scalar(row.get("current_price", "—")), refs.token(base + "/current_price"))
        change = (
            _preview(_pct(row["today_change_pct"]), refs.token(base + "/today_change_pct"))
            if row.get("today_change_pct") is not None
            else "—"
        )
        if unrefreshed:
            note = (
                f"未刷新（{_trim(row.get('data_source') or '沿用旧价', 36)}）"
                if ticker in unrefreshed
                else "本场已刷新"
            )
            out.append(f"| {tag} | {price} | {change} | {note} |")
        else:
            out.append(f"| {tag} | {price} | {change} |")
    return out


def _preview(value, token):
    return f"{value} → {token}" if token else value


def _metric_lines(pairs):
    """Keep the copyable sentence free of the readings supplied by its tokens."""
    if not pairs:
        return []
    return [
        "预览（勿抄）：" + _join([f"{label} {value}" for label, value, _ in pairs]),
        "正文写法：" + _join([f"{label} {token}" for label, _, token in pairs]),
    ]


def _count_facts(parent, rows, refs):
    fields = report_metrics.fields_for(parent)
    return _metric_lines([
        (fields[key].name, fields[key].format(value), token)
        for key, value in rows.items() if key in fields
        if (token := refs.token(f"/ctx/{parent}/{key}"))
    ])


def _market(context: dict, refs: _Refs) -> list[str]:
    out = []
    index = context.get("index_direction") or {}
    if isinstance(index, dict):
        out.extend(_metric_lines([
            (label, _pct(index[key]), token)
            for key, label in (("hsi_pct", "恒指"), ("hstech_pct", "恒科"))
            if index.get(key) is not None and (token := refs.token(f"/ctx/index_direction/{key}"))
        ]))
    for parent, title in (("signal_count", "信号"), ("quote_coverage", "行情覆盖")):
        rows = context.get(parent)
        if isinstance(rows, dict) and (facts := _count_facts(parent, rows, refs)):
            out.extend([f"- {title}", *facts])
    return out


def _format_research_line(ident: str, row: dict, refs: _Refs, context: dict, *, priority: bool = False) -> str:
    token = refs.token(f"/ctx/research/{ident}")
    if not token:
        return ""
    title = _trim(row.get("title") or row.get("claim") or ident, 64)
    source = _trim(row.get("publisher") or row.get("source") or "", 28)
    published = _trim(row.get("published_at") or "", 16)
    meta = "，".join(part for part in (source, published) if part)
    disclosures = research_records.record_disclosures(row, context)
    caveat = f" [⚠️ {'；'.join(disclosures)}]" if disclosures else ""
    tag = "★ 优先外部催化 " if priority else ""
    return f"{tag}《{title}》" + (f"（{meta}）" if meta else "") + f"{caveat} → {token}"


def _news(context: dict, refs: _Refs, ticker: str, limit: int) -> list[str]:
    rows = ((context.get("live_information") or {}).get("summary") or {}).get(ticker)
    if not isinstance(rows, list):
        return []
    indexed = [
        (index, row)
        for index, row in enumerate(rows)
        if isinstance(row, dict)
    ]
    indexed.sort(key=lambda pair: (-_news_signal_score(pair[1], ticker), pair[0]))
    out = []
    for rank, (orig_idx, row) in enumerate(indexed[:limit], start=1):
        label = row.get("cite") or row.get("title") or ""
        token = refs.token(f"/ctx/live_information/summary/{ticker}/{orig_idx}")
        out.append(
            f"  - [{rank}] {_trim(label, 84)}" + (f" → {token}" if token else "")
        )
    return out


def _live_news_dedup_keys(context: dict) -> set[str]:
    """Normalized URL/title keys already covered by `live_information.summary`."""
    keys: set[str] = set()
    summary = (context.get("live_information") or {}).get("summary") or {}
    if not isinstance(summary, dict):
        return keys
    for rows in summary.values():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            url = str(row.get("url") or "").strip().lower().rstrip("/")
            if url:
                keys.add("url:" + url)
            title = " ".join(str(row.get("title") or "").split()).lower()
            if len(title) >= 18:
                keys.add("title:" + title[:48])
    return keys


def _research_dedup_hit(row: dict, live_keys: set[str]) -> bool:
    url = str(row.get("url") or "").strip().lower().rstrip("/")
    if url and ("url:" + url) in live_keys:
        return True
    title = " ".join(str(row.get("title") or row.get("claim") or "").split()).lower()
    if len(title) >= 18 and ("title:" + title[:48]) in live_keys:
        return True
    return False


def _hoisted_ticker_research(
    context: dict, refs: _Refs, ticker: str, *, live_keys: set[str], limit: int = 2
) -> tuple[list[str], set[str]]:
    rows = context.get("research") or {}
    if not isinstance(rows, dict) or not rows:
        return [], set()
    matched = [
        (ident, row)
        for ident, row in rows.items()
        if isinstance(row, dict)
        and refs.token(f"/ctx/research/{ident}")
        and _research_matches_ticker(ident, row, ticker, context)
        and not _research_dedup_hit(row, live_keys)
    ]
    matched.sort(key=lambda pair: -_research_signal_score(pair[1], context))
    out: list[str] = []
    used_ids: set[str] = set()
    for ident, row in matched[:limit]:
        line = _format_research_line(ident, row, refs, context, priority=True)
        if line:
            out.append(f"  - {line}")
            used_ids.add(ident)
    return out, used_ids


def _anomalies(
    context: dict, refs: _Refs, news_limit: int, *, live_keys: set[str]
) -> tuple[list[str], set[str]]:
    rows = context.get("anomalies") or []
    if not isinstance(rows, list) or not rows:
        return ["- 本档无异动。"], set()
    news = (context.get("mover_news") or {}).get("tickers") or {}
    thesis = context.get("mover_thesis") or {}
    out: list[str] = []
    hoisted_ids: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or not row.get("ticker"):
            continue
        ticker = row["ticker"]
        status = (news.get(ticker) or {}).get("status")
        thesis_status = (thesis.get(ticker) or {}).get("status")
        ticker_tok = refs.token(f"/ctx/anomalies/{index}/ticker")
        # Keep the ticker token anchored on the subject and avoid placing "近"
        # anywhere near it (eliminates "近 00100 暂无新公告" syntactic traps).
        subject = (
            f"标的 {ticker_tok}（展开为代码 {ticker}）"
            if ticker_tok
            else f"标的 {ticker}"
        )
        head = (
            f"- {subject}｜今日变动 "
            f"{_preview(_pct(row.get('move_pct')), refs.token(f'/ctx/anomalies/{index}/move_pct'))}"
            f"（{_scalar(row.get('reason') or '异动')}）"
        )
        notes = []
        if status:
            label = {
                "found": "本窗口查到近期公告",
                "no_recent_filing": "本窗口无新公告",
                "no_recent_disclosure": "本窗口无新披露",
                "index_fund_no_issuer": "指数基金无独立发行人公告",
                "degraded": "公告资料未取全",
            }.get(status, _scalar(status))
            notes.append(f"公告状态：{label}")
        if thesis_status:
            notes.append(
                "候选逻辑：未确认" if thesis_status == "unknown"
                else f"候选逻辑：{_scalar(thesis_status)}"
            )
        if notes:
            head += "｜" + _join(notes)
        out.append(head)
        # Hoist high-signal ticker-matched research records right under the mover
        # so writers prioritize broker ratings / product launches over weak noise.
        hoisted_lines, used = _hoisted_ticker_research(
            context, refs, ticker, live_keys=live_keys, limit=2
        )
        out.extend(hoisted_lines)
        hoisted_ids.update(used)
        out.extend(_news(context, refs, ticker, news_limit))
    halted = ((context.get("mover_news") or {}).get("halts") or {}).get("halted")
    if halted:
        out.append(f"- 停牌：{', '.join(map(str, halted))}")
    return out, hoisted_ids


def _peers(context: dict, refs: _Refs) -> list[str]:
    rows = context.get("peer_scan") or {}
    if not isinstance(rows, dict):
        return []
    movers = {
        row.get("ticker")
        for row in (context.get("anomalies") or [])
        if isinstance(row, dict) and row.get("ticker")
    }
    out = []
    seen_top3_sig: dict[tuple, str] = {}
    for ticker, row in rows.items():
        if not isinstance(row, dict):
            continue
        parts = [f"- {ticker}"]
        if row.get("theme"):
            parts.append(f"主题「{_trim(row['theme'], 24)}」")
        pointer = f"/ctx/peer_scan/{ticker}/top_3|snapshot"
        display = refs.catalog.get(refs.ident(pointer), {}).get("display")
        if display:
            # Preserve the verified peer detail without competing scalar examples.
            parts.append(
                f"整行预览「{display}」，引用只复制 {refs.token(pointer)}（独占一行，同行勿加前缀、标签或标点）"
            )
        elif row.get("rank") is not None and row.get("rank_size") is not None:
            parts.append(
                f"排 {refs.token(f'/ctx/peer_scan/{ticker}/rank')}/"
                f"{refs.token(f'/ctx/peer_scan/{ticker}/rank_size')}"
                f"（{_num(row['rank'])}/{_num(row['rank_size'])}）"
            )
        top = row.get("top_3") or []
        if not display and isinstance(top, list) and top:
            sig = tuple(
                (item.get("ticker"), item.get("pct_1d"))
                for item in top[:3]
                if isinstance(item, dict)
            )
            if ticker not in movers and sig in seen_top3_sig:
                parts.append(f"同 {seen_top3_sig[sig]} 板块前三")
            else:
                seen_top3_sig.setdefault(sig, ticker)
                parts.append(
                    "前三："
                    + "、".join(
                        f"{_scalar(item.get('ticker'))} {_pct(item.get('pct_1d'))} "
                        f"{refs.token(f'/ctx/peer_scan/{ticker}/top_3/{index}/pct_1d')}"
                        for index, item in enumerate(top[:3])
                        if isinstance(item, dict)
                    )
                )
        out.append(_join(parts))
        if row.get("divergence_signal"):
            anchor_session = row.get("anchor_session")
            anchor_pct = row.get("anchor_pct_1d")
            anchor_note = ""
            if anchor_session or anchor_pct is not None:
                anchor_bits = [
                    str(anchor_session) if anchor_session else "",
                    _pct(anchor_pct) if anchor_pct is not None else "",
                ]
                anchor_desc = " ".join(b for b in anchor_bits if b)
                anchor_note = (
                    f"（注意：self 为锚定标的上一场 {anchor_desc} 表现，"
                    f"并非本场 {ticker} 涨跌，切勿把同向涨跌误写为背离）"
                )
            out.append(f"  背离提示{anchor_note}：{_trim(row['divergence_signal'], 80)}")
    return out


def _plans(context: dict, refs: _Refs) -> list[str]:
    plan = context.get("plan_context")
    if not isinstance(plan, dict):
        return ["- 本代没有计划上下文，正文须说明未对账。"]
    review = context.get("session_review") or {}
    if not plan and isinstance(review, dict) and review.get("plan_status") == "unavailable":
        ack = refs.token("/ctx/plan_context|ack")
        from clawock.decision.session_review import plan_notice
        return [f"- {plan_notice(review)}，无法对账。仅据本档行情和风险记录分析，勿假定没有挂单或沿用旧计划。句末用 {ack}"]
    out = []
    rows = plan.get("open") or []
    if not isinstance(rows, list) or not rows:
        ack_tok = refs.token("/ctx/plan_context|ack")
        ack_hint = f" {ack_tok}（直接放句末确认已对账，不要套空括号）" if ack_tok else ""
        out.append(f"- 本代无未成交计划。{ack_hint}")
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        base = f"/ctx/plan_context/open/{index}"
        detail = _trim(row.get("condition_detail") or row.get("condition") or "", 80)
        parts = [f"- {_scalar(row.get('ticker'))}：{detail}" if detail
                 else f"- {_scalar(row.get('ticker'))}"]
        hold = refs.token(base + "/ticker|hold")
        if hold:
            parts.append(f"持有结论单独一行用 {hold}（含代码），勿改写")
        for kind, label in (("reduce", "计划减仓"), ("stop", "硬止损已触发及计划减仓")):
            action = refs.token(base + "/ticker|" + kind)
            if action:
                parts.append(f"{label}声明 {action}")
        if row.get("condition_price") is not None:
            parts.append(
                f"条件价 {_num(row['condition_price'])} "
                f"{refs.token(base + '/condition_price')}"
            )
        if row.get("shares") is not None:
            parts.append(
                f"{_num(row['shares'])}{report_metrics.SHARES} {refs.token(base + '/shares')}"
            )
        if row.get("pct") is not None:
            parts.append(f"{_pct(row['pct'], sign=False)} 仓位 "
                         f"{refs.token(base + '/pct')}")
        if row.get("confidence") is not None:
            conf = _confidence_label(row["confidence"])
            if conf:
                parts.append(conf)
        parts.append(_DRIVER_LABELS.get(row.get("driven_by"), "模型判断"))
        parts.append(
            "执行状态未回填" if row.get("execution_status") in (None, "", "unknown")
            else "执行状态已回填"
        )
        out.append(_join(parts))
    for index, row in enumerate(context.get("plan_triggers") or []):
        if not isinstance(row, dict):
            continue
        base = f"/ctx/plan_triggers/{index}"
        parts = [f"- 触发位 {_scalar(row.get('ticker'))}"]
        if row.get("last") is not None:
            parts.append(f"现价 {_num(row['last'])} {refs.token(base + '/last')}")
        if row.get("through_pct") is not None:
            parts.append(
                f"穿越 {_pct(row['through_pct'])} "
                f"{refs.token(base + '/through_pct')}"
            )
        if row.get("restated_count") is not None:
            parts.append(
                f"已重述 {refs.token(base + '/restated_count')} 次"
            )
        out.append(_join(parts))
    if plan.get("carried_over"):
        out.append(
            f"- 沿用旧计划 {_num(plan['carried_over'])}{report_metrics.fields_for('plan_context')['carried_over'].unit} "
            f"{refs.token('/ctx/plan_context/carried_over')}"
        )
    return out


def _risks(context: dict, refs: _Refs) -> list[str]:
    out = []
    for index, row in enumerate(context.get("risk_debts") or []):
        if not isinstance(row, dict):
            continue
        base = f"/ctx/risk_debts/{index}"
        parts = [
            f"- {_scalar(row.get('ticker') or '—')}："
            f"{_RISK_LABELS.get(row.get('type'), '风险')}，已 "
            f"{_num(row.get('days_open', '—'))}{report_metrics.DAYS} "
            f"{refs.token(base + '/days_open')}"
        ]
        for target, ticker in enumerate(row.get("targets") or []):
            breach = refs.token(f"{base}/targets/{target}|breach")
            if breach:
                parts.append(f"{ticker} 未结状态单独一行用 {breach}")
        if row.get("decision_overdue"):
            parts.append("逾期未决")
        if row.get("forces_action"):
            parts.append("要求动作")
        out.append(_join(parts))
    followups = context.get("risk_followups") or {}
    for index, row in enumerate(followups.get("rows") or []):
        if not isinstance(row, dict):
            continue
        reason = _trim(row.get("reason") or "", 36)
        why = f"（{reason}）" if reason else ""
        base = f"/ctx/risk_followups/rows/{index}"
        # A follow-up can belong to a ticker outside the protected action scope.
        # Its count still requires a whole-line receipt under the typed contract.
        snapshot = refs.token(base + "|snapshot")
        label = f"- 复查 {_scalar(row.get('ticker') or '—')}{why}"
        if snapshot:
            rule = prose_claims.FORCED_DEBT_RULE.get(row.get("type"), "风险")
            out.append(f"{label}：{rule}，日期与次数已含在整行中，只复制令牌独占一行 {snapshot}")
            continue
        date = refs.token(base + "/review_at")
        count = refs.token(base + "/recurrence_count")
        detail = f"复查日期 {date}" if date else "复查日期无可用引用"
        if count:
            detail += f"，累计 {count}"
        out.append(f"{label}：{detail}")
    if not out:
        out.append("- 本档风险账本为空。")
    return out


def _review(context: dict, refs: _Refs) -> list[str]:
    review = context.get("session_review") or {}
    if not isinstance(review, dict) or not review:
        return []
    counts = review.get("counts") or {}
    if not isinstance(counts, dict) or not counts:
        return []
    facts = _count_facts("session_review/counts", counts, refs)
    return facts


def _research(
    context: dict,
    refs: _Refs,
    *,
    exclude_ids: set[str] | None = None,
    live_keys: set[str] | None = None,
) -> list[str]:
    """External facts an agent fetched, deduplicated and ranked by signal tier."""
    rows = context.get("research") or {}
    if not isinstance(rows, dict) or not rows:
        return []
    skip = exclude_ids or set()
    seen_live = live_keys or set()
    ranked = [
        (ident, row)
        for ident, row in rows.items()
        if isinstance(row, dict)
        and ident not in skip
        and refs.token(f"/ctx/research/{ident}")
        and not _research_dedup_hit(row, seen_live)
    ]
    ranked.sort(key=lambda pair: -_research_signal_score(pair[1], context))
    out = []
    for ident, row in ranked[:4]:
        line = _format_research_line(ident, row, refs, context)
        if line:
            out.append(f"- {line}")
    return out


def _news_node(context: dict, pointer: str) -> dict | None:
    parts = pointer.removeprefix("/ctx/").split("/")
    node = context
    for part in parts:
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return None
    return node if isinstance(node, dict) else None


def _best_news_pointer(context: dict, pointers: list[str]) -> str:
    """Pick the highest-signal pointer among a ticker's mandatory news candidates."""
    best_ptr = pointers[0]
    best_score = -10**9
    for idx, ptr in enumerate(pointers):
        node = _news_node(context, ptr)
        score = _news_signal_score(node, ptr.split("/")[-2]) if node else -1000
        # Slight tie-break in favor of earlier index
        if score > best_score:
            best_score = score
            best_ptr = ptr
    return best_ptr


def _news_dedup_key(context: dict, pointer: str) -> str:
    node = _news_node(context, pointer)
    if not node:
        return ""
    url = str(node.get("url") or "").strip()
    if url:
        return "url:" + url
    title = str(node.get("title") or node.get("cite") or "").strip()
    return ("title:" + title) if title else ""


def _preferred_line(key, item, catalog):
    if key.endswith(".reduce") and key.removesuffix(".reduce") + ".stop" in catalog:
        return False  # The stop declaration already includes the sized reduction.
    return bool(item.get("display"))


def _checklist(context: dict, catalog: dict, refs: _Refs, *, narrative: bool = False) -> list[str]:
    """Hard postflight obligations, each with the token that satisfies it."""
    out = ["- 异动代码令牌独占一行时自动显示标的标签。行情计数请按示例写成完整句。", "- ▎情绪面"]
    movers = []
    for index, row in enumerate(context.get("anomalies") or []):
        if isinstance(row, dict) and row.get("ticker"):
            movers.append(
                f"{row['ticker']} → {refs.token(f'/ctx/anomalies/{index}/ticker')}"
            )
    if movers:
        mover_label = (
            "  - 异动标的各引一次："
            if narrative
            else "  - 异动标的各引一次（硬性必引，必须在 ▎情绪面 正文原样出现令牌，不可只写纯文本代码）："
        )
        out.append(mover_label + "；".join(movers))
    peers = []
    first_snapshot = ""
    ordered = [*(row.get("ticker") for row in context.get("anomalies") or []
                  if isinstance(row, dict)), *(context.get("peer_scan") or {})]
    for ticker in dict.fromkeys(ordered):
        row = (context.get("peer_scan") or {}).get(ticker) or {}
        if not row.get("top_3"):
            continue
        snapshot = refs.token(f"/ctx/peer_scan/{ticker}/top_3|snapshot")
        first_snapshot = first_snapshot or snapshot
        for index in (1, 0):
            token = snapshot or refs.token(f"/ctx/peer_scan/{ticker}/top_3/{index}/pct_1d")
            if token:
                # Never prefix whole-line snapshot tokens with `ticker → `: writers
                # copy checklist lines verbatim, and any inline prefix fails postflight.
                peers.append(token if snapshot else f"{ticker} → {token}")
                break
        if len(peers) >= 4:
            break
    if peers:
        out.append("  - 板块全景（top_3）至少一条：" + "；".join(peers))
        if first_snapshot and not narrative:
            out.extend([
                "▎情绪面同业引用示例（任选一条，不重复已选行）。仅写排名或只列在 REFS 中不算：",
                first_snapshot,
                "另起一行分析相对强弱，不复写受检代码。整行令牌独占一行，同行不加前缀、项目符号、标题、解释或句末标点（如「。」）。",
            ])
    news = report_contract.live_news_references(context)
    if news:
        grouped: dict[str, tuple[list[str], str]] = {}
        order: list[str] = []
        for ticker, pointers in news.items():
            chosen = _best_news_pointer(context, pointers)
            tok = refs.token(chosen)
            if not tok:
                continue
            dkey = _news_dedup_key(context, chosen) or f"ticker:{ticker}"
            if dkey not in grouped:
                grouped[dkey] = ([ticker], tok)
                order.append(dkey)
            else:
                grouped[dkey][0].append(ticker)
        lines = [
            (f"{'/'.join(tickers)}（共用同条，只引一次） → {tok}"
             if len(tickers) > 1 else f"{tickers[0]} → {tok}")
            for dkey in order
            for tickers, tok in (grouped[dkey],)
        ]
        if lines:
            label = (
                "  - 逐票资讯至少一条（建议每项引一次）："
                if narrative
                else "  - 逐票资讯至少一条（硬性必引，下列每一项令牌都必须在 ▎情绪面 原样出现至少一次，缺任一项必退修）："
            )
            out.append(label + "；".join(lines))
    for section, fields in report_contract.section_reference_requirements(context).items():
        token = next(("{{" + key + "}}" for key, item in catalog.items()
                      if key.startswith(fields[0] + ".") and _preferred_line(key, item, catalog)), "") or _first_id(refs, catalog, fields[0])
        if token:
            if fields[0] == "quote_coverage" and "quote_coverage.refreshed" in catalog:
                metrics = report_metrics.fields_for("quote_coverage")
                token = "，".join(
                    f"{metrics[key].name} {example}"
                    for key in ("refreshed", "active")
                    if (example := refs.token(f"quote_coverage/{key}"))
                )
            out.append(f"- {section}：至少引用一条 {fields[0]} 的令牌，例如 {token}")
    policies = context.get("holding_policies") or {}
    forbidden = sorted(
        ticker
        for ticker, policy in (policies.items() if isinstance(policies, dict) else ())
        if isinstance(policy, dict) and policy.get("forbid_reduce_advice")
    )
    if forbidden:
        out.append(
            "- 禁减仓名单："
            + "、".join(forbidden)
            + "（只复制本代策略声明，禁止手写结论）"
        )
    else:
        out.append("- 禁减仓名单：无")
    return out


def _protected_lines(context, catalog):
    scope = action_scope(context)
    if not scope:
        return []
    out = [
        "## 受检标的：" + "、".join(scope),
        "全篇优先遵守：含这些代码的行（含令牌展开、标题、同业、技术、复查）只能是纯令牌。"
        "下列整行按段复制，不加项目符号、加粗、标签或解释；每段另写不点名的分析，不另写交易指令。",
        "同业整行已含标的、排名和同业明细，复查整行已含风险类别、天数、日期和次数，禁止再抄一遍。"
        "异动代码和新闻引用也各自独占一行。",
    ]
    for section in dict.fromkeys(prose_claims.LINE_SECTIONS.values()):
        lines = []
        for key, item in catalog.items():
            if item.get("section") == section and item.get("value") in scope and _preferred_line(key, item, catalog):
                lines.append("{{" + key + "}}")
        if lines:
            out.extend(["▎" + section, *lines])
    return out


def build_brief(
    context: dict,
    catalog: dict,
    *,
    market: str,
    phase: str,
    budget: int,
    news_limit: int = 2,
    narrative: bool = False,
) -> str:
    """Render the writer brief. Every `{{id}}` in it resolves through `catalog`."""
    refs = _Refs(catalog)
    live_keys = _live_news_dedup_keys(context)
    anomaly_lines, hoisted_research_ids = _anomalies(
        context, refs, news_limit, live_keys=live_keys
    )
    checklist_title = (
        "## 写作素材与建议引用（narrative 模式；不强制，缺了不退修）"
        if narrative
        else "## 硬性引用清单（submit 会逐条核；缺一条就退修）"
    )
    lines = [
        f"# 本代写作包 · {market} {phase} · {context.get('date') or ''}".strip(),
        "",
        f"预算：正文 ≤ {budget} 字（引用展开后）；数据代 {context.get('context_id') or '—'}。",
        "",
        *_protected_lines(context, catalog),
        checklist_title,
        *_checklist(context, catalog, refs, narrative=narrative),
        "",
        "## 本档行情与持仓（箭头左侧仅供判断，正文只复制右侧令牌，不手写数字或单位）",
        *_market(context, refs),
        *_holdings(context, refs),
        "",
        "## 异动与逐票消息（写进 ▎情绪面；优先引用标 ★ 的高信号外部催化）",
        *anomaly_lines,
        "",
        "## 同业与板块全景（写进 ▎情绪面）",
        *_peers(context, refs),
        "",
        "## 计划对账（写进 ▎操作建议）",
        prose_claims.LINE_RULE,
        *(item["display"] + " → {{" + key + "}}" for key, item in catalog.items()
          if key.startswith("decision_metrics.execution_by_kind.") and key.endswith(".snapshot")),
        *(f"策略声明 {{{{{key}}}}}" for key in catalog if key.startswith("holding_policies.") and key.endswith(".hold")),
        *_plans(context, refs),
        "",
        "## 风险与复查（写进 ▎风险提示）",
        *_risks(context, refs),
    ]
    research = _research(
        context, refs, exclude_ids=hoisted_research_ids, live_keys=live_keys
    )
    if research:
        lines += [
            "",
            "## 外部研究事实与宏观背景（写进 ▎情绪面，建议选用 1–2 条宏观/流动性与标的催化；整条用 {{research.*}} 引用，勿复述其中数字）",
            "（无百分比定性标题或带 ⚠️ 时效提示须对照上方实测自查，冲突勿用。）",
            *research,
        ]
    review = _review(context, refs)
    if review:
        lines += ["", "## 会话复盘（可选用）", *review]
    lines += ["", _META_NOTE]
    text = "\n".join(lines).rstrip() + "\n"
    if len(text) > MAX_BRIEF_CHARS:
        text = text[:MAX_BRIEF_CHARS].rstrip() + "\n…（写作包已截断）\n"
    return text
