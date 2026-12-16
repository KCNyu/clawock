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

from clawock import research_records
from clawock.harness import report as report_contract

#: Keep the brief comfortably below the old 40 KiB context read. The cold
#: prompt is paid on every call of the run, so this is a budget, not taste.
MAX_BRIEF_CHARS = 16000

_META_NOTE = (
    "写作包里的英文键名、severity/grade/status 等字样只用于帮助你判断；"
    "正文写交易语言，需要数据时逐字抄写对应 {{令牌}}，不要手写数字。"
    "`...cite` 与 `research.*` 令牌会原位展开为完整《标题》（出处，时间），令牌前不要重复手写标题。"
    "同一条资讯只引一次；多只票共用同一条消息时合并成一句，不要重复引用。"
)
_SIGNAL_LABELS = {"alert": "预警", "watch": "观察", "stop": "止损", "trim": "减仓"}
_COVERAGE_LABELS = {"refreshed": "已刷新", "active": "在场", "unrefreshed": "未刷新"}
_REVIEW_LABELS = {
    "followed": "已执行",
    "not_followed": "未执行",
    "unknown": "未知",
    "passive": "被动",
}
_RISK_LABELS = {"hard_stop": "硬止损", "soft_stop": "软止损", "trim": "减仓纪律"}
_DRIVER_LABELS = {"risk_rule": "风控纪律"}

# Signal-tier ranking so higher-value analyst ratings, pricing, earnings and
# filings outrank low-signal patent notices or generic daily roundups.
_HIGH_SIGNAL_RE = re.compile(
    r"评级|目标价|跑赢行业|买入|增持|下调|上调|中金|开源|高盛|摩根|瑞银|大摩|小摩|Stifel|Goldman|Morgan|"
    r"财报|业绩|营收|利润|盈利|定价|API价格|翻倍|高速版|第一梯队|模型发布|中标|合同|订单|收购|增发|配售|"
    r"沽空|拆息|HIBOR|南向|北水|CPI|PPI|PCE|FOMC|利率",
    re.IGNORECASE,
)
_LOW_SIGNAL_RE = re.compile(
    r"专利|每日简报|缩写版|财经早餐|早知道|午间公告|盘前必读",
    re.IGNORECASE,
)
_TICKER_NAME_HINTS: dict[str, tuple[str, ...]] = {
    "00100": ("00100", "minimax", "稀宇"),
    "02208": ("02208", "金风", "goldwind"),
    "03032": ("03032", "恒生科技", "hstech"),
    "03033": ("03033", "南方恒生科技", "hstech"),
    "07226": ("07226", "南方两倍", "南方2倍", "hstech"),
    "07709": ("07709", "海力士", "skhy", "hynix", "存储", "hbm"),
    "CRCL": ("crcl", "circle", "usdc"),
    "RKLX": ("rklx", "rklb", "rocket lab"),
    "SPCX": ("spcx", "spacex", "starlink"),
    "SPCH": ("spch", "spacex", "starlink"),
}


def _news_signal_score(row: dict) -> int:
    score = 0
    if row.get("grade") == "primary":
        score += 100
    blob = f"{row.get('title') or ''} {row.get('cite') or ''}"
    if _HIGH_SIGNAL_RE.search(blob):
        score += 40
    if _LOW_SIGNAL_RE.search(blob):
        score -= 25
    if row.get("stale") is False:
        score += 10
    pub = str(row.get("published_at") or "")
    if ":" in pub:
        score += 5
    return score


def _research_signal_score(ident: str, row: dict, context: dict) -> int:
    score = 0
    blob = f"{ident} {row.get('title') or ''} {row.get('claim') or ''}"
    if _HIGH_SIGNAL_RE.search(blob):
        score += 45
    if _LOW_SIGNAL_RE.search(blob):
        score -= 20
    pub = str(row.get("published_at") or "")
    if ":" in pub:
        score += 12
    disclosures = research_records.record_disclosures(row, context)
    if disclosures:
        score -= 5 * len(disclosures)
    return score


def _research_matches_ticker(ident: str, row: dict, ticker: str) -> bool:
    blob = f"{ident} {row.get('title') or ''} {row.get('claim') or ''}".lower()
    hints = _TICKER_NAME_HINTS.get(ticker, (ticker.lower(),))
    return any(hint in blob for hint in hints)


def _scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        text = f"{value:.6f}".rstrip("0").rstrip(".")
        return text or "0"
    return str(value)


def _num(value) -> str:
    try:
        return f"{float(value):.6g}"
    except (TypeError, ValueError):
        return _scalar(value)


def _pct(value, *, signed: bool = True) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return _scalar(value)
    return f"{number:+.6g}%" if signed else f"{number:.6g}%"


def _confidence_label(value) -> str:
    """Render a [0, 1] model confidence as reader-facing Chinese with unit, never a bare float."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if not (0 <= number <= 1):
        return ""
    pct = round(number * 100)
    if number >= 0.70:
        band = "信心较高"
    elif number >= 0.50:
        band = "信心中等"
    else:
        band = "信心偏低"
    return f"{band}（{pct}%）"


def _trim(text, limit: int = 120) -> str:
    text = str(text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


class _Refs:
    """Map context pointers to the semantic IDs the binder will expand."""

    def __init__(self, catalog: dict):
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

    def fact(self, pointer: str, value) -> str:
        """`value {{id}}` when the catalog owns the field, else just `value`."""
        token = self.token(pointer)
        return f"{_scalar(value)} {token}" if token else _scalar(value)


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
    out = ["| 代码 | 股数 | 现价 | 今日 | 来源 |", "|---|---|---|---|---|"]
    for ticker, row in rows.items():
        if not isinstance(row, dict):
            continue
        base = f"/ctx/holdings/{ticker}"
        out.append(
            "| {ticker} | {shares} | {price} | {change} | {source} |".format(
                ticker=refs.fact(base + "/ticker", ticker),
                shares=(
                    f"{_num(row['shares'])} 股 {refs.token(base + '/shares')}"
                    if row.get("shares") is not None
                    else "—"
                ),
                price=refs.fact(base + "/current_price", row.get("current_price", "—")),
                change=(
                    f"{_pct(row['today_change_pct'])} "
                    f"{refs.token(base + '/today_change_pct')}"
                )
                if row.get("today_change_pct") is not None
                else "—",
                source=_trim(row.get("data_source") or "—", 60),
            )
        )
    return out


def _market(context: dict, refs: _Refs) -> list[str]:
    out = []
    index = context.get("index_direction") or {}
    if isinstance(index, dict):
        parts = []
        if index.get("hsi_pct") is not None:
            parts.append(
                f"恒指 {_pct(index['hsi_pct'])} "
                f"{refs.token('/ctx/index_direction/hsi_pct')}"
            )
        if index.get("hstech_pct") is not None:
            parts.append(
                f"恒科 {_pct(index['hstech_pct'])} "
                f"{refs.token('/ctx/index_direction/hstech_pct')}"
            )
        if parts:
            out.append("- " + _join(parts))
    signals = context.get("signal_count") or {}
    if isinstance(signals, dict) and signals:
        out.append(
            "- 信号："
            + _join([
                f"{_SIGNAL_LABELS.get(key, key)} {_num(value)} "
                f"{refs.token(f'/ctx/signal_count/{key}')}"
                for key, value in signals.items()
            ])
        )
    coverage = context.get("quote_coverage") or {}
    if isinstance(coverage, dict) and coverage:
        parts = [
            f"{_COVERAGE_LABELS.get(key, key)} {_num(value)} "
            f"{refs.token(f'/ctx/quote_coverage/{key}')}"
            for key, value in coverage.items()
            if not isinstance(value, (dict, list))
        ]
        if parts:
            out.append("- 行情覆盖：" + _join(parts))
    return out


def _format_research_line(ident: str, row: dict, refs: _Refs, context: dict, *, priority: bool = False) -> str:
    token = refs.token(f"/ctx/research/{ident}")
    if not token:
        return ""
    title = _trim(row.get("title") or row.get("claim") or ident, 90)
    source = _trim(row.get("publisher") or row.get("source") or "", 50)
    published = _trim(row.get("published_at") or "", 24)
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
    # Rank by signal tier so pricing/rating/filing items lead over weak patent
    # or roundup hits, while keeping the exact original index for the token.
    indexed.sort(key=lambda pair: (-_news_signal_score(pair[1]), pair[0]))
    out = []
    for rank, (orig_idx, row) in enumerate(indexed[:limit], start=1):
        label = row.get("cite") or row.get("title") or ""
        token = refs.token(f"/ctx/live_information/summary/{ticker}/{orig_idx}")
        out.append(
            f"  - [{rank}] {_trim(label)}" + (f" → {token}" if token else "")
        )
    return out


def _hoisted_ticker_research(context: dict, refs: _Refs, ticker: str, limit: int = 2) -> list[str]:
    rows = context.get("research") or {}
    if not isinstance(rows, dict) or not rows:
        return []
    matched = [
        (ident, row)
        for ident, row in rows.items()
        if isinstance(row, dict)
        and refs.token(f"/ctx/research/{ident}")
        and _research_matches_ticker(ident, row, ticker)
    ]
    matched.sort(key=lambda pair: -_research_signal_score(pair[0], pair[1], context))
    out = []
    for ident, row in matched[:limit]:
        line = _format_research_line(ident, row, refs, context, priority=True)
        if line:
            out.append(f"  - {line}")
    return out


def _anomalies(context: dict, refs: _Refs, news_limit: int) -> list[str]:
    rows = context.get("anomalies") or []
    if not isinstance(rows, list) or not rows:
        return ["- 本档无异动。"]
    news = (context.get("mover_news") or {}).get("tickers") or {}
    thesis = context.get("mover_thesis") or {}
    out = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or not row.get("ticker"):
            continue
        ticker = row["ticker"]
        status = (news.get(ticker) or {}).get("status")
        thesis_status = (thesis.get(ticker) or {}).get("status")
        ticker_tok = refs.token(f"/ctx/anomalies/{index}/ticker")
        # Keep the ticker token anchored on the subject, never adjacent to
        # "近 240 分钟无新公告" (which previously caused writers to emit
        # garbled Chinese like "近 00100 暂无新公告").
        subject = (
            f"标的 {ticker_tok}（展开为代码 {ticker}，勿写在「近」字后）"
            if ticker_tok
            else f"标的 {ticker}"
        )
        head = (
            f"- {subject}｜今日变动 "
            f"{_pct(row.get('move_pct'))} {refs.token(f'/ctx/anomalies/{index}/move_pct')}"
            f"（{_scalar(row.get('reason') or '异动')}）"
        )
        notes = []
        if status:
            notes.append(
                "公告状态：近 240 分钟无新公告" if status == "no_recent_filing"
                else f"公告状态：{_scalar(status)}"
            )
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
        out.extend(_hoisted_ticker_research(context, refs, ticker, limit=2))
        out.extend(_news(context, refs, ticker, news_limit))
    halted = ((context.get("mover_news") or {}).get("halts") or {}).get("halted")
    if halted:
        out.append(f"- 停牌：{', '.join(map(str, halted))}")
    return out


def _peers(context: dict, refs: _Refs) -> list[str]:
    rows = context.get("peer_scan") or {}
    if not isinstance(rows, dict):
        return []
    out = []
    for ticker, row in rows.items():
        if not isinstance(row, dict):
            continue
        parts = [f"- {ticker}"]
        if row.get("theme"):
            parts.append(f"主题「{row['theme']}」")
        if row.get("rank") is not None and row.get("rank_size") is not None:
            parts.append(
                f"排名第 {refs.token(f'/ctx/peer_scan/{ticker}/rank')} 名"
                f"（共 {refs.token(f'/ctx/peer_scan/{ticker}/rank_size')} 只，"
                f"本代 {_num(row['rank'])}/{_num(row['rank_size'])}）"
            )
        top = row.get("top_3") or []
        if isinstance(top, list) and top:
            parts.append(
                "板块前三："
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
            out.append(f"  背离提示{anchor_note}：{_trim(row['divergence_signal'])}")
    return out


def _plans(context: dict, refs: _Refs) -> list[str]:
    plan = context.get("plan_context")
    if not isinstance(plan, dict):
        return ["- 本代没有计划上下文，正文须说明未对账。"]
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
        if row.get("condition_price") is not None:
            parts.append(
                f"条件价 {_num(row['condition_price'])} "
                f"{refs.token(base + '/condition_price')}"
            )
        if row.get("shares") is not None:
            parts.append(
                f"{_num(row['shares'])} 股 {refs.token(base + '/shares')}"
            )
        if row.get("pct") is not None:
            parts.append(f"{_pct(row['pct'], signed=False)} 仓位 "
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
            f"- 沿用旧计划 {_num(plan['carried_over'])} 条 "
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
            f"{_num(row.get('days_open', '—'))} 天 "
            f"{refs.token(base + '/days_open')}"
        ]
        if row.get("decision_overdue"):
            parts.append("逾期未决")
        if row.get("forces_action"):
            parts.append("要求动作")
        out.append(_join(parts))
    followups = context.get("risk_followups") or {}
    for index, row in enumerate(followups.get("rows") or []):
        if not isinstance(row, dict):
            continue
        out.append(
            f"- 复查 {_scalar(row.get('ticker') or '—')}："
            f"{_scalar(row.get('review_at') or '未定')} "
            f"{refs.token(f'/ctx/risk_followups/rows/{index}/review_at')}，累计 "
            f"{_num(row.get('recurrence_count', '—'))} 次 "
            f"{refs.token(f'/ctx/risk_followups/rows/{index}/recurrence_count')}"
        )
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
    return [
        "- "
        + _join([
            f"{_REVIEW_LABELS.get(key, key)} {_num(value)} "
            f"{refs.token(f'/ctx/session_review/counts/{key}')}"
            for key, value in counts.items()
        ])
    ]


def _research(context: dict, refs: _Refs) -> list[str]:
    """External facts an agent fetched, ranked by signal tier as citable records."""
    rows = context.get("research") or {}
    if not isinstance(rows, dict) or not rows:
        return []
    ranked = [
        (ident, row)
        for ident, row in rows.items()
        if isinstance(row, dict) and refs.token(f"/ctx/research/{ident}")
    ]
    ranked.sort(key=lambda pair: -_research_signal_score(pair[0], pair[1], context))
    out = []
    for ident, row in ranked:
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
        score = _news_signal_score(node) if node else -1000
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


def _checklist(context: dict, catalog: dict, refs: _Refs, *, narrative: bool = False) -> list[str]:
    """Hard postflight obligations, each with the token that satisfies it."""
    out = ["- ▎情绪面"]
    movers = []
    for index, row in enumerate(context.get("anomalies") or []):
        if isinstance(row, dict) and row.get("ticker"):
            movers.append(
                f"{row['ticker']} → {refs.token(f'/ctx/anomalies/{index}/ticker')}"
            )
    if movers:
        out.append("  - 异动标的各引一次：" + "；".join(movers))
    peers = []
    ordered = [*(row.get("ticker") for row in context.get("anomalies") or []
                  if isinstance(row, dict)), *(context.get("peer_scan") or {})]
    for ticker in dict.fromkeys(ordered):
        row = (context.get("peer_scan") or {}).get(ticker) or {}
        if not row.get("top_3"):
            continue
        for index in (1, 0):
            token = refs.token(f"/ctx/peer_scan/{ticker}/top_3/{index}/pct_1d")
            if token:
                peers.append(f"{ticker} → {token}")
                break
        if len(peers) >= 4:
            break
    if peers:
        out.append("  - 板块全景（top_3）至少一条：" + "；".join(peers))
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
        token = _first_id(refs, catalog, fields[0])
        if token:
            out.append(f"- {section}：至少引用一条 {fields[0]} 的令牌，例如 {token}")
    policies = context.get("holding_policies") or {}
    forbidden = sorted(
        ticker
        for ticker, policy in (policies.items() if isinstance(policies, dict) else ())
        if isinstance(policy, dict) and policy.get("forbid_reduce_advice")
    )
    out.append("- 禁减仓名单：" + ("、".join(forbidden) if forbidden else "无"))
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
        checklist_title,
        *_checklist(context, catalog, refs, narrative=narrative),
        "",
        "## 本档行情与持仓（数值 → 令牌）",
        *_market(context, refs),
        *_holdings(context, refs),
        "",
        "## 异动与逐票消息（写进 ▎情绪面；优先引用标 ★ 的高信号外部催化）",
        *_anomalies(context, refs, news_limit),
        "",
        "## 同业与板块全景（写进 ▎情绪面）",
        *_peers(context, refs),
        "",
        "## 计划对账（写进 ▎操作建议）",
        *_plans(context, refs),
        "",
        "## 风险与复查（写进 ▎风险提示）",
        *_risks(context, refs),
    ]
    research = _research(context, refs)
    if research:
        lines += [
            "",
            "## 外部研究事实（已按信号优先级排序；整条用 {{research.*}} 引用，禁止无出处转述或复述其中数字）",
            "（规则仅过滤明显日期/百分比冲突；无百分比的定性标题或带 ⚠️ 时效提示的记录须对照上方本档实测自查，冲突则不采用。）",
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
