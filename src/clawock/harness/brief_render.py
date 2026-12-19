"""Render the daily deep brief from the context and the model's judgment.

Until now the model wrote `memory/{date}-pre-open.md` itself: every table, every
heading, every ornament.  Two things followed from that, and both are why this
module exists.

The layout drifted.  Section order, table widths, how a number was emphasised
and where the reasoning stopped and the data started all changed from day to
day, because they were re-decided from scratch every morning by a model whose
job that was never supposed to be.

And the reasoning leaked.  A model asked to produce a finished document tends to
show its work inside it — the deliberation that belongs in the debate section
spreads into the tables, and a reader looking for "what do I do at 09:30" reads
paragraphs of thinking to find it.

So the split is now literal: the model writes the judgment JSON — assessments,
the bull and bear cases, the risk voices, the reads — and nothing else, with
`packet._layout_violation` refusing any markdown that shows up in those fields.
Every heading, table, ordering and number in the published brief is produced
here, from the deterministic context and the validated plan.  Same facts every
day, in the same place on the page.
"""
from __future__ import annotations

from clawock.safe_io import to_number as _share_number

import argparse
import json
import math
import re
from datetime import date as _date
from pathlib import Path
from itertools import zip_longest
from urllib.parse import quote as quote_url, urlsplit

from clawock.decision import brief_prose, receipts
from clawock.harness import brief_sidecars
from clawock.market_data.sentiment import news_headline_is_usable
from clawock.portfolio.breakeven_claims import DRAG_SUM_FIELD, drag_by_ticker
from clawock import prose_claims
from clawock import sessions as _cal, instruments as instrument_registry
from clawock.portfolio.math import (
    book_session_asof, ledger_rows, session_change_pct, today_pnl_for_session,
)
from clawock.automation.output_validate import escape_raw_html
from clawock.prose_validation import check_identifier_leak, check_pipeline_self_reference
from clawock.safe_io import (
    carried_value, safe_write_json, safe_write_text,
    to_finite_number, to_strict_finite_number,
)
from clawock.scheduling import BRIEF_SLOT_HKT
from clawock.publish.brief_archive import is_google_news_redirect, strip_google_news_redirects

WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
VOICE_LABELS = {
    "aggressive": "Aggressive（抓 upside）",
    "conservative": "Conservative（保本 derisk）",
    "neutral": "Neutral（拍中线）",
}
# Verdict is the one categorical column in the Confidence table, and it was
# plain text: ten rows of 看多/看空/中性 that had to be read line by line to see
# which way the book leaned (#1272).  The cell is now a badge: a glyph and the
# label inside a class the stylesheet tints.
#
# The glyph is not decoration, it is the portable half.  The brief is read on
# three surfaces: GitHub Pages renders the markdown through kramdown and gets
# the CSS class (`site/_layouts/default.html` maps `.verdict-*` onto the same
# --green/--red tokens the dashboard uses, so the colour follows the reader's
# light/dark preference); GitHub's own markdown sanitiser drops `class` and
# `style` and keeps the inner text; a plain-text reader sees neither.  A glyph
# inside the span survives all three, which a hardcoded `#10b981` — the issue's
# suggestion — survives in exactly none of them, and would be wrong in one of
# the two themes even where it did land.
VERDICT_LABELS = {
    "bullish": {"label": "看多", "glyph": "🟢"},
    "bearish": {"label": "看空", "glyph": "🔴"},
    "neutral": {"label": "中性", "glyph": "⚪"},
    "mixed": {"label": "分歧", "glyph": "🟠"},
}
MISSING = "—"


# --- formatting primitives -------------------------------------------------
# Every number in the brief goes through one of these, so a percentage looks the
# same in the header as it does in the last table.  That consistency is the
# whole point of moving rendering out of the model.

def confidence_pct(value):
    number = _numeric(value)
    return pct(number * 100 if number is not None else None, digits=0, sign=False)


def _numeric(value):
    """A number, or None when the field is absent or is not one.

    Context and plan fields are producer-owned and occasionally arrive as text
    ("4500" for a watch level, or a note where a level was expected). Rendering
    is the wrong place to reject that: the brief still has to go out, so a
    non-number falls through to its own string rather than raising.
    """
    if isinstance(value, bool) or value is None:
        return None
    if not isinstance(value, (int, float)):
        value = str(value).replace(",", "").strip()
    try:
        return float(value)
    except OverflowError:
        return math.inf
    except (TypeError, ValueError):
        return None


def pct(value, digits=2, sign=True):
    number = _numeric(value)
    if number is None:
        return MISSING if value is None else str(value)
    if not math.isfinite(number):
        return MISSING
    return f"{number:+.{digits}f}%" if sign else f"{number:.{digits}f}%"


def money(value, currency="", digits=0):
    number = _numeric(value)
    if number is None:
        return MISSING if value is None else str(value)
    if not math.isfinite(number):
        return MISSING
    body = f"{number:,.{digits}f}"
    return f"{currency}{body}" if currency else body


def num(value, digits=2):
    number = _numeric(value)
    if number is None:
        return MISSING if value is None else str(value)
    if not math.isfinite(number):
        return MISSING
    return f"{number:,.{digits}f}"


def text(value):
    """A model field on its way into a table cell.

    The validator already refused pipes and newlines-as-layout, so this only has
    to answer for an absent field: a blank cell is a hole in the report and must
    read as one rather than as an empty-looking judgment. Markup is escaped with
    the fallback writer's own rule (`escape_raw_html`), so both writers of the
    pre-open page leave the same text inert (#2187).
    """
    # A model that writes `{"theme": 5}` still gets its page: one non-string
    # field used to raise here and cost the whole day's brief (#2300). The type
    # error itself is the judgment validator's to report.
    if value is None:
        return MISSING
    value = (value if isinstance(value, str) else str(value)).strip()
    return escape_raw_html(value).replace("\n", " ") if value else MISSING


def table(headers, rows):
    """A markdown table with a fixed column count.

    Rows shorter than the header are padded rather than silently misaligned —
    a ragged table was one of the recurring symptoms of model-authored layout.
    """
    width = len(headers)
    out = ["| " + " | ".join(_cell(header) for header in headers) + " |",
           "|" + "|".join(["---"] * width) + "|"]
    for row in rows:
        cells = [_cell(cell) for cell in row][:width]
        cells += [MISSING] * (width - len(cells))
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def entries(items):
    """Rows whose content is prose, laid out as one block per row.

    Tables are for numbers. Five of this report's sixteen tables used to carry a
    prose column — a decision's rationale, a falsifier, a peer read — and on
    2026-09-11 the longest such cell was 668 characters. On the page that made
    every row 300–400px tall with the short columns floating in whitespace, and
    under the phone stylesheet's `nowrap` the same cell became one line: a
    4,880px table inside a 328px screen. The same wall is what GitHub's own
    `.md` view and a plain-text reader got, so this is a structure fix, not a
    stylesheet one.

    Each item is `{"title": str, "meta": [str], "fields": [(label, str)]}`:
    the title is the row's identity plus its short facts, `meta` is the
    secondary enums (one dim line), `fields` are the labelled prose. Markdown
    only, plus the one `entry-meta` span the stylesheet needs to set the enums
    apart — GitHub strips the class and keeps the text, same contract as
    `verdict_badge`. Wrapped in `markdown="1"` for the reason the appendix is:
    kramdown does not parse markdown inside a block HTML element otherwise.
    """
    # Every value goes through `_cell`, table or not. GFM treats a pipe in a
    # plain paragraph line as a table row too: the first render of this
    # function turned three news headlines ("HK Stock Market Alert | MINIMAX…")
    # into three one-row tables in the middle of 社交舆情. A plan rationale can
    # carry a pipe as well — it is not judgment-gated.
    blocks = []
    for item in items:
        lines = [f"- {_cell(item['title'], trusted_markup=item.get('trusted_title', False))}"]
        meta = [_cell(m) for m in (item.get("meta") or []) if m and m != MISSING]
        if meta:
            lines += ["", f'  <span class="entry-meta">{" · ".join(meta)}</span>']
        for label, value in item.get("fields") or []:
            lines += ["", f"  **{label}**　{_cell(value)}"]
        blocks.append("\n".join(lines))
    if not blocks:
        return "无。"
    return "\n".join(['<div class="brief-entries" markdown="1">', "",
                      "\n\n".join(blocks), "", "</div>"])


def card(section):
    """One subsection as one card on the page.

    A `div` the stylesheet can draw, not a new heading level: the `###`
    inside it stays the section's name, which is what postflight's
    `REQUIRED_MARKDOWN_SECTIONS` and every other reader key on. GitHub strips
    the class and shows the section as it always did.
    """
    return "\n".join(['<div class="brief-card" markdown="1">', "", section.strip(), "",
                      "</div>"])


def _cell(value, *, trusted_markup=False):
    """One table cell, escaped so its content cannot become layout.

    Not every string reaching a table is judgment-gated: a news headline out of
    the sentiment feed ("Hong Kong Stock Market Alert | MINIMAX...") and a plan
    rationale both arrive with whatever punctuation they have. An unescaped pipe
    there adds a column to that one row, which is precisely the ragged-table
    failure this module exists to end.
    """
    out = str(value) if trusted_markup else escape_raw_html(str(value))
    return out.replace("|", "\\|").replace("\n", " ")


def _inline(value):
    """Untrusted feed text on its way into an entry's prose line.

    News headlines are the one input here written by an outside party: they
    come straight out of the sentiment feed. In a table they only needed their
    pipes escaped; as running text they can also open emphasis, a link, or —
    with a `<` — raw HTML that kramdown passes through to the page. Escape what
    inline markdown would act on, so a headline can only ever be words. (Pipes
    are `entries`' job: it runs every value through `_cell`.)
    """
    out = escape_raw_html(str(value)).replace("\n", " ")
    for char in ("\\", "`", "*", "_", "[", "]"):
        out = out.replace(char, "\\" + char)
    return out


def _holdings(context, leg):
    portfolios = ((context.get("portfolio") or {}).get("portfolios") or {})
    book = portfolios.get(f"{leg}_stocks") or {}
    held = [{**row, 'name': (instrument_registry.get(row.get('ticker')) or {}).get('name') or row.get('name')}
            for row in ledger_rows(book.get('holdings')) if (_share_number(row.get('shares')) or 0) > 0]
    return book, held


def _opening_auction_tickers(context):
    return {row["ticker"] for row in _holdings(context, "hk")[1]
            if row.get("quote_phase") == "opening_auction" and row.get("ticker")}


def _judgments(judgment):
    return {
        str(row.get("ticker")): row
        for row in (judgment.get("ticker_judgments") or [])
    }


def _narrative(judgment):
    return judgment.get("narrative") or {}


# --- sections --------------------------------------------------------------

def header_section(context, judgment):
    book = context.get("book_totals") or {}
    fx = context.get("fx") or {}
    macro = context.get("macro") or {}
    regime = (macro.get("regime") or {}).get("label")
    hk_book, _ = _holdings(context, "hk")
    us_book, _ = _holdings(context, "us")

    lines = ["### 双币账本（HK + USD 不能直接相加）", ""]
    lines.append(f"**🧭 Regime**: {text(regime)} · {text(_narrative(judgment).get('regime_read'))}")
    lines.append("")
    lines.append(
        f"**FX**: USDHKD = **{num(fx.get('rate'), 4)}**"
        f"（{text(fx.get('source'))}，抓取于 {text(fx.get('fetched_at'))}）")
    lines.append("")
    lines.append("```")
    lines.append(f"真实总浮亏: USD${money(book.get('usd_base_total'), digits=2)}"
                 f"  ≈  HKD${money(book.get('hkd_base_total'), digits=2)}")
    lines.append(f"  ├─ HK 段: HKD${money(book.get('hk_pnl_hkd'), digits=2)}"
                 f"  ({pct(hk_book.get('total_pnl_percent'))})")
    lines.append(f"  └─ US 段: USD${money(book.get('us_pnl_usd'), digits=2)}"
                 f"  ({pct(us_book.get('total_pnl_percent'))})")
    lines.append(f"HK 现金: {money(hk_book.get('cash_hkd'))} HKD"
                 f" | US 现金: {money(us_book.get('cash_usd'), digits=2)} USD")
    lines.append("```")
    return "\n".join(lines)


def valuation_notes(context):
    lines = []
    for leg in ("hk", "us"):
        valuation = ((context.get("concentration") or {}).get(leg) or {}).get("valuation") or {}
        if not valuation:
            continue
        rows = valuation.get("rows") or []
        carried = valuation.get("cost_count", 0)
        missing = valuation.get("unavailable_count", 0)
        share = valuation.get("cost_carried_pct")
        share_text = f"{share:g}%" if share is not None else "不可计算"
        lines.append(f"{leg.upper()} 估值依据：成本结转 {carried} 只，占可计值合计 {share_text}；无法估值 {missing} 只。"
                     + ("权重含成本结转或缺口，请按混合/不完整口径解读。" if carried or missing else "均为账本报价估值。"))
        for row in rows:
            provenance = " · ".join(str(row.get(k)) for k in ("source", "session") if row.get(k))
            lines.append(f"- {text(row.get('ticker'))}：{text(row.get('label'))}"
                         + (f"（{text(provenance)}）" if provenance else ""))
        lines.append("报价估值不代表新鲜度已核验；来源和场次沿用同代账本。")
    return "\n".join(lines)


def concentration_section(context):
    rows = []
    for leg in ("hk", "us"):
        row = (context.get("concentration") or {}).get(leg) or {}
        rows.append([
            leg.upper(),
            num(row.get("hhi"), 3),
            text(row.get("verdict")),
            pct(row.get("top2_pct"), sign=False),
            money(row.get("leg_total"), digits=0),
        ])
    return "### 集中度\n\n" + table(
        ["Leg", "HHI", "判定", "Top2", "腿总值(原币)"], rows) + "\n\n" + valuation_notes(context)


def _track_record_line(context, actions):
    """One line: how this kind of advice has actually settled.

    A cut printed at confidence 0.92 reads differently beside "历史 52.6%
    (n=213)", and the number was already in the ledger — it just never appeared
    next to the sentence it qualifies.
    """
    record = (context.get("action_track_record") or {}).get("by_action") or {}
    parts = []
    for action in actions:
        seat = record.get(action) or {}
        if not seat.get("settled"):
            continue
        parts.append(f"`{action}` {seat['hit_rate'] * 100:.1f}% "
                     f"({seat['win']}胜/{seat['loss']}负, n={seat['settled']}"
                     + (f", 持平 {seat['flat']}" if seat.get("flat") else "")
                     + (f", 未触发 {seat['not_triggered']}" if seat.get("not_triggered") else "")
                     + ")")
    if not parts:
        return "_历史命中率：台账里还没有已结算样本_"
    return ("**这类建议的历史命中率**（T+1，假设成交）：" + " · ".join(parts)
            + "　— 命中率不是执行理由，是读这条建议时的先验")


def opportunity_section(context):
    """The add side, printed whether or not it has anything to say.

    Before 2026-09-05 this section did not exist and neither did its input: the
    brief context held 34 fields, all of them risk or state, so a breakout the
    bar store had recorded could not reach the model that writes the day's
    decisions. Between 07-20 and 09-05 that was 48 close-confirmed breakouts
    across 18 names against zero add decisions. An empty add side is fine; a
    silent one is what made the advice stream read as sell-only.
    """
    read = context.get("opportunity") or {}
    counts = read.get("counts") or {}
    lines = ["### 加仓面（收盘确认）", ""]
    if not read:
        return "\n".join(lines + ["_context 里没有 opportunity 读数（preflight 版本过旧）_"])
    lines.append(
        f"candidate **{counts.get('candidate', 0)}** / wait {counts.get('wait', 0)} "
        f"/ reject {counts.get('reject', 0)}　·　{text(read.get('policy'))}")
    lines.append("")
    if read.get("why_no_candidate"):
        lines.append(f"**今天没有 candidate 的原因**：{text(read['why_no_candidate'])}")
        lines.append("")
    rows = []
    for row in (read.get("rows") or [])[:8]:
        evidence = row.get("evidence") or {}
        level = evidence.get("prior_20d_high") or evidence.get("proxy_prior_20d_high")
        rows.append([text(row.get("ticker")), text(row.get("verdict")),
                     text(row.get("why")), text(row.get("needs")),
                     text(f"{level:g}" if isinstance(level, (int, float)) else "—")])
    if rows:
        lines.append(table(["标的", "判定", "为什么", "要什么才算数", "前20日高"], rows))
    else:
        lines.append("_没有任何名字进入加仓读数区间_")
    lines.append("")
    lines.append(_track_record_line(context, ("add_only_on_trigger",)))

    act = context.get("add_alpha_activation") or {}
    families = act.get("families") or {}
    if families:
        lines += ["", "**三个证据族的开机状态**（任意两族成立才授权试探仓；"
                      "两族没上线时「任意两族」就退化成「必须追涨」）：", ""]
        rows = []
        for name, row in families.items():
            progress = row.get("progress") or {}
            counters = "、".join(
                f"{k} {v[0]}/{v[1]}" for k, v in progress.items()
                # `isinstance(False, int)` is True, so bool checks would render
                # as "membership_history False/True" — a pass/fail flag is not a
                # counter and has nothing to count down.
                if isinstance(v, list) and len(v) == 2
                and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)
                and v[0] < v[1]) or "—"
            rows.append([name, "✅ 已激活" if row.get("active") else "⏳ 预热中",
                         counters, "、".join(row.get("blockers") or []) or "—"])
        lines.append(table(["证据族", "状态", "还差", "blocker"], rows))
        if act.get("cold_start"):
            lines += ["", "_冷启动期：单族 + 价格确认 + 非杠杆 ⇒ 半个试探仓（policy "
                          "`cold_start_single_family_enabled`）；计数器填满后此例外自动失效_"]
    return "\n".join(lines)


def market_trend_section(context):
    """Both legs' trend reads, each with the window it was measured over.

    The brief printed one 「趋势OFF：杠杆敞口上限砍半」 line and nothing else about
    market direction. That line is HSTECH against its 200-day mean, and it caps
    the HK leveraged sleeve only — `portfolio/guardrail.py` has applied the US
    leg's own per-name dial since it was written. Read as a market call it says
    the desk thinks nothing is going up, which on 2026-09-05 was not what the US
    book looked like at all. Printing both legs with their windows turns an
    implicit market call into a stated one that can be argued with.
    """
    regime = ((context.get("risk_guardrail") or {}).get("lev_regime")) or {}
    history = regime.get("regime_history") or {}
    meta = history.get("meta") or {}
    lines = ["### 大盘趋势（两条腿各自的读数）", ""]
    rows = []

    dist = regime.get("dist_ma_pct")
    rows.append([
        f"HK · {text(regime.get('index') or 'HSTECH')}",
        f"{regime.get('ma_window', 200)}日线",
        f"{dist:+.1f}%" if isinstance(dist, (int, float)) else "—",
        "ON" if regime.get("trend_on") else "OFF",
        text(regime.get("label")),
    ])

    us_days = history.get("us") or {}
    latest = us_days.get(max(us_days)) if us_days else {}
    trend_on = latest.get("trend_on")
    us_dist = latest.get("dist_ma_pct")
    rows.append([
        f"US · {text(meta.get('us_index') or '—')}",
        (f"{meta.get('ma_window', 200)}日线" if trend_on is not None
         else f"近{meta.get('mom_window', 10)}日动量"),
        (f"{us_dist:+.1f}%" if isinstance(us_dist, (int, float))
         else (f"{latest['mom_pct']:+.1f}%" if isinstance(latest.get("mom_pct"), (int, float)) else "—")),
        ("ON" if trend_on else "OFF") if trend_on is not None else "未知",
        text(latest.get("regime3") or "—"),
    ])

    lines.append(table(["腿", "窗口", "距均线/动量", "趋势", "读数"], rows))
    if meta.get("note"):
        lines += ["", f"_{text(meta['note'])}_"]
    lines += ["", "_HK 的趋势闸只收紧 HK 杠杆腿的上限；US 杠杆腿走它自己的 per-name dial_"]
    return "\n".join(lines)


def risk_section(context, plan=None):
    from clawock.portfolio.guardrail import plan_trim_projections
    guard = context.get("risk_guardrail") or {}
    discipline = context.get("risk_discipline") or {}
    rows = []
    for item in (guard.get("hard_stop_watch") or []):
        # The row's own `type`, not a label invented here: this column is where
        # the plan author reads the name it must cite as `risk:<type>[:…]`, and
        # printing `hard_stop` over a `leveraged_hard_stop` row taught it a name
        # that resolves to nothing (11 of 28 dropped refs, 09-01…09-07).
        rows.append([text(item.get("type") or "hard_stop"),
                     text(item.get("ticker")), text(item.get("severity")),
                     text(item.get("detail")), text(item.get("breach_id"))])
    for item in (guard.get("breaches") or []):
        rows.append([text(item.get("type")), text(item.get("ticker") or item.get("leg")),
                     text(item.get("severity")), text(item.get("detail")),
                     text(item.get("breach_id"))])

    lines = ["### 风控硬闸", "", valuation_notes(context), ""]
    lines.append(_track_record_line(context, ("cut", "trim_on_rebound")))
    lines.append("")
    lines.append(
        f"open **{discipline.get('open_count', 0)}** / overridden "
        f"{discipline.get('overridden_count', 0)} / unacknowledged "
        f"{discipline.get('unacknowledged_count', 0)} / oldest "
        f"{discipline.get('oldest_open_days', 0)}d / decision_overdue "
        f"{discipline.get('decision_overdue_count', 0)}")
    if discipline.get("decision_overdue_count"):
        lines += ["", "在私聊回复「风险待复查」查看编号，可确认承担、设到期豁免或请求重新评估。"]
    lines.append("")
    if rows:
        lines.append(table(["闸", "标的", "严重度", "detail", "breach_id"], rows))
    else:
        lines.append("✅ 仓位硬闸无触发。")
    directive = guard.get("directive")
    if directive:
        lines += ["", f"**directive**: {text(directive)}"]
    standing = _standing_entries(guard, plan)
    if standing:
        lines += ["", "**长期未执行 · 自适应**（证据由账本算，今天提不提由模型判断，护栏到了必须提）",
                  "", entries(standing)]
    for row in plan_trim_projections(context, plan):
        pct = row['post_trim_weight_pct']
        result = (f"{pct:.2f}%" if pct is not None else "空腿，无占比")
        relation = ("仍高于" if pct is not None and pct > row['target_pct'] else "不高于")
        price = ("计划触发价" if row.get('price_basis') == 'plan_trigger' else "简报时现价")
        lines += ["", f"{row['ticker']}：按{price} {row['price']:g} {row['currency']} 卖 {row['shares']:g} 股，"
                  f"减仓后 {row['leg']} 腿支配度 {result}，{relation} {row['target_pct']:g}% 复核线；"
                  f"达到该线需卖 {row['shares_to_review_line']:g} 股，"
                  f"卖后剩 {row['remaining_shares_at_review_line']:g} 股。"
                  "（账本取本次简报生成时，其余持仓价格不变，卖出款留现金；仅情景计算，不强制减仓。）"]
    return "\n".join(lines)


_STANCE_WORDS = {
    "declined": "同期在别的票有成交（最近 {last_trade_elsewhere}），这几只一股没减",
    "contrary": "被要求减仓期间反向买入 {buys_on_target} 次（最近 {last_buy_on_target}）",
}


def _standing_entries(guard, plan):
    """One block per breach the book keeps declining: evidence, today's call, rails."""
    decisions = (plan or {}).get("decisions") or []
    rows = []
    for item in (guard.get("hard_stop_watch") or []) + (guard.get("breaches") or []):
        adaptive = item.get("adaptive") or {}
        if not adaptive.get("eligible"):
            continue
        stance = adaptive.get("stance") or {}
        targets = set(stance.get("target_tickers") or [])
        cuts = [d for d in decisions if str(d.get("ticker")) in targets
                and d.get("action") in ("cut", "trim_on_rebound")]
        if adaptive.get("must_reissue"):
            today = f"必须重提：{text(adaptive.get('must_reason'))}"
        elif cuts:
            today = "模型判断今天重提"
        else:
            today = "模型判断今天维持，不重提"
        words = _STANCE_WORDS.get(stance.get("stance"), "{stance}")
        rows.append({
            "title": (f"**{text(item.get('ticker') or item.get('leg'))}** · "
                      f"{text(item.get('type'))} · 挂 {(item.get('standing') or {}).get('days_open', '?')} 个日历日"),
            "meta": [text(item.get("breach_id"))],
            "fields": [
                ("你的做法", words.format(**{
                    k: text(v) if isinstance(v, str) or v is None else str(v)
                    for k, v in stance.items()})),
                ("今天", today),
                ("护栏", f"{text(adaptive.get('rearm_at'))} 或到 {text(adaptive.get('forced_on'))}"
                         " 必须重提"),
            ],
        })
    return rows


def breakeven_section(context):
    math_block = context.get("breakeven_math") or {}
    measured = drag_by_ticker(math_block.get("rows") or [])
    rows = []
    for row in (math_block.get("rows") or []):
        rows.append([
            text(row.get("ticker")),
            pct(row.get("pnl_pct")),
            pct(measured.get(row.get("ticker")), sign=False),
            pct(row.get("breakeven_need_pct")),
            pct(row.get("underlying_need_2x_6m_pct"))
            if row.get("underlying_need_2x_6m_pct") is not None else MISSING,
        ])
    if not rows:
        return ""
    out = ["### 回本测算", "",
           table(["Ticker", "浮%", "2x chop drag/月", "回本需", "半年窗含 drag 等效标的需"], rows)]
    for row in (math_block.get("rows") or []):
        if row.get("vol_unavailable_reason"):
            out += ["", f"{text(row.get('ticker'))}：这只的衰减算不出来（{text(row['vol_unavailable_reason'])}）"]
    if math_block.get(DRAG_SUM_FIELD) is not None:
        names = "、".join(math_block.get("priced_chop_drag_tickers") or [])
        out += ["", f"已测算标的（{names}）的月衰减算术和为 {pct(math_block[DRAG_SUM_FIELD], sign=False)}。"]
    note = math_block.get("note")
    if note:
        out += ["", f"注：{text(note)}"]
    return "\n".join(out)


def holdings_section(context, *, date=None):
    out = ["### 仓位明细"]
    brief_date = date or context.get("date")
    for leg, currency in (("hk", "HKD"), ("us", "USD")):
        book, held = _holdings(context, leg)
        if not held:
            continue
        rows = []
        for row in held:
            rows.append([
                f"{text(row.get('ticker'))} {text(row.get('name'))}",
                num(row.get("shares"), 0),
                num(row.get("cost_basis")),
                num(row.get("current_price")),
                pct(session_change_pct(row)),
                pct(row.get("pnl_percent")),
                money(row.get("pnl_abs"), digits=0),
            ])
        session_kind, leg_asof, leg_pnl = _leg_session_state(book, brief_date, leg)
        day_change = money(leg_pnl, digits=0)
        if session_kind == "today":
            day_cell = (f"仓位当日 {day_change} {currency}"
                        if day_change != MISSING else f"仓位当日 {MISSING}")
        elif session_kind == "prior":
            day_cell = (f"上一场({leg_asof[5:]}) {day_change} {currency}"
                        if day_change != MISSING else f"上一场({leg_asof[5:]}) {MISSING}")
        else:
            day_cell = f"仓位场次 {MISSING}"
        rows.append([f"**小计 {leg.upper()}**", "", "", "",
                     day_cell,
                     pct(book.get("total_pnl_percent")),
                     f"**{money(book.get('total_pnl'), digits=0)}**"])
        # A quote stamp is free text off the feed ("Tencent+Eastmoney Oct 16 09:50
        # HKT"), so it goes through the same inline escape as a headline (#3001).
        # "Eastmoney (alt-prefix)" is the same feed as "Eastmoney" from the
        # exchange-prefix retry. Printing both in one header read like two
        # providers and made the reader pick a price source (#3367).
        sources = sorted({_inline(row["data_source"]).replace(" (alt-prefix)", "")
                          for row in held if row.get("data_source")})
        # The column is a percentage against the previous close, so the header
        # names a change and the session it belongs to, never a price (#2579).
        sessions = {str(row.get("day_session_date") or "") for row in held}
        session = sessions.pop() if len(sessions) == 1 else ""
        auction_count = sum(row.get("quote_phase") == "opening_auction" for row in held)
        label = ("竞价涨跌" if auction_count == len(held)
                 else "场次涨跌" if auction_count else "收盘涨跌")
        change = (f"{label}({session[5:]})"
                  if re.fullmatch(r"\d{4}-\d{2}-\d{2}", session) else f"{label}%")
        out += ["", f"**{leg.upper()} leg**（{currency}；报价源 {', '.join(sources) or MISSING}）", "",
                table(["代码", "股", "成本", "现价", change, "浮%", f"浮$ {currency}"], rows)]
    return "\n".join(out)


def retrospective_section(context):
    retro = context.get("retrospective") or {}
    rows = []
    for row in (retro.get("decisions") or []):
        rows.append([
            text(row.get("ticker")),
            text(row.get("action")),
            text(row.get("strategy_id")),
            num(row.get("plan_size_shares"), 0) if row.get("plan_size_shares") else MISSING,
            confidence_pct(row.get("plan_confidence")),
            text(row.get("followed") if row.get("followed") is not None
                 else row.get("outcome") or row.get("verdict")),
        ])
    prior = retro.get("prior_plan_date")
    head = f"### 昨日兑现（{text(prior)} 的 plan）"
    if not rows:
        return head + "\n\n上一份 plan 无可对账决策。"
    return head + "\n\n" + table(
        ["票", "Action", "Strategy", "计划股数", "计划信心", "兑现"], rows)


def _quant_sources(context):
    """Signals keyed by the holding they speak for.

    `quant_signals.rows` is keyed by the instrument actually measured — a
    leveraged holding is scored on its underlying — and names its consumers in
    `source_holdings`. Reading it by holding is what keeps a proxy row from
    silently going missing for the ticker it was computed for.
    """
    for key, row in ((context.get("quant_signals") or {}).get("rows") or {}).items():
        for holding in (row.get("source_holdings") or [key]):
            yield str(holding), key, row


def _quant_rows(context):
    return {holding: row for holding, _, row in _quant_sources(context)}


def _pnl_by_ticker(context):
    out = {}
    for leg in ("hk", "us"):
        _, held = _holdings(context, leg)
        for row in held:
            out[str(row.get("ticker"))] = row.get("pnl_percent")
    return out


def tier1_section(context, judgment):
    judgments = _judgments(judgment)
    quant = _quant_rows(context)
    pnl = _pnl_by_ticker(context)
    live = context.get("live_information")
    renderer = prose_claims.ClaimRenderer(context) if live is not None else None
    rows = []
    for ticker, row in sorted(judgments.items()):
        source = _brief_live_citation(context, ticker, renderer) if renderer else None
        sentiment = text(row.get("sentiment_read"))
        if source and source not in sentiment:
            sentiment = f"{sentiment}　{source}" if sentiment != MISSING else source
        signal = quant.get(ticker) or {}
        stale = signal.get("status") not in (None, "fresh")
        market = " / ".join(filter(None, [
            pct(pnl.get(ticker)) if pnl.get(ticker) is not None else None,
            f"RSI {num(signal.get('rsi14'), 1)}" if signal.get("rsi14") is not None else None,
            signal.get("tag"),
            f"距 MA200 {pct(signal.get('dist_ma200_pct'))}"
            if signal.get("dist_ma200_pct") is not None else None,
            f"⚠️{signal.get('status')}" if stale else None,
        ])) or MISSING
        rows.append({
            "title": f"**{ticker}**",
            "meta": [market],
            "fields": [("Fundamentals", text(row.get("fundamentals"))),
                       ("Sentiment", sentiment),
                       ("Cross-Market", text(row.get("cross_market")))],
        })
    return "### 分析师四格\n\n" + entries(rows)


def tier2_section(judgment):
    narrative = _narrative(judgment)
    return "\n".join([
        "### 多空对辩",
        "",
        "**看多**", "", text(narrative.get("bull")),
        "",
        "**看空**", "", text(narrative.get("bear")),
        "",
        f"**魔鬼代言人** — 攻击的共识：{text(narrative.get('attacked_consensus'))}",
        "", text(narrative.get("devils_advocate")),
    ])


def risk_voices_section(judgment):
    """The three risk officers, in the rotation the model declared."""
    narrative = _narrative(judgment)
    voices = ("aggressive", "conservative", "neutral")
    first = narrative.get("risk_voice_first")
    if first not in voices:
        # The rotation is the model's to state; a missing value must still
        # produce three named voices rather than a section headed "None".
        first = voices[0]
    ordered = [first] + [voice for voice in voices if voice != first]
    out = ["### 风险官三票", ""]
    for index, voice in enumerate(ordered):
        label = VOICE_LABELS.get(voice, voice)
        suffix = " · 今日首位表态" if index == 0 else ""
        out += [f"**{label}{suffix}**", "", text(narrative.get(voice)), ""]
    return "\n".join(out).rstrip()


def judge_section(plan, judgment=None):
    """The calls themselves — what the harness validated and the ledger records.

    Split out of the old `Tier 3 — 3 Risk Voices + Judge` because those are two
    different questions: the voices are the argument, this is the answer. Under
    the four-part layout the answer opens the report and the argument follows it.

    One entry per call, confidence and verdict included. 信心与判定 used to be a
    second section with its own entry per ticker, and the two rationales it
    printed side by side were largely the same text: on 2026-09-11 the 07226
    entry of both ended in the same forty characters (「cut 释放 17,707 HKD 留现
    金；03033 1x 替代 buy 腿 blocked…」), and the two sections together were
    12.5KB of a 44KB brief that had crossed the 40KB extreme line. The judgment's
    rationale now prints only the clauses the call's own rationale did not
    already say (`_unsaid`), under 判定; the falsifier stays whole.
    """
    from clawock.decision import plans
    judgments = _judgments(judgment or {})
    displayed = set()
    rows = []
    for decision in (plan.get("decisions") or []):
        ticker = str(decision.get("ticker"))
        debate = decision.get("debate") or {}
        row = judgments.get(ticker) or {}
        confidence = decision.get("confidence")
        rationale = text(decision.get("rationale"))
        entry = plans.daily_entry(decision)
        view = {"open": [entry]}
        fields = [("操作", text(line)) for line in plans.order_lines(view) + plans.stance_lines(view)]
        fields.append(("理由", rationale))
        for label, key in (("评估", "assessment"), ("最强反方", "counterargument"),
                           ("下一证据", "next_evidence"), ("判定", "rationale")):
            extra = _unsaid(row.get(key), decision.get("rationale"))
            identity = (ticker, label, extra)
            if extra and identity not in displayed:
                fields.append((label, text(extra)))
                displayed.add(identity)
        if row.get("falsifier"):
            fields.append(("证伪条件", text(row.get("falsifier"))))
        if decision.get("hypothesis"):
            fields.append(("假设", text(decision.get("hypothesis"))))
        if decision.get("method"):
            fields.append(("方法", text(decision.get("method"))))
        departures = receipts.review_words(decision.get("policy_review"))
        if departures:
            # The plan's call is printed as written; this says which registered
            # rule it departs from, so the reader weighs both.
            fields.append(("与登记策略不同", text("；".join(departures))))
        title = f"**{text(ticker)}** · **{text(decision.get('action'))}**"
        if confidence is not None:
            title += f" · 信心 {confidence_pct(confidence)}"
        judgment_confidence = row.get("confidence")
        if judgment_confidence is not None and judgment_confidence != confidence:
            title += f" · 判断信心 {confidence_pct(judgment_confidence)}（与行动信心不同）"
        if row.get("verdict"):
            title += f" · {verdict_badge(row.get('verdict'))}"
        rows.append({
            "title": title,
            # The sole raw HTML in an entry title is verdict_badge(), built by
            # this module. Every variable segment above passed through text().
            "trusted_title": True,
            "meta": [" + ".join(debate.get("frames") or []) or MISSING,
                     text(decision.get("strategy_id")),
                     text(decision.get("driven_by"))],
            "fields": fields,
        })
    return f"### {PAGE_ACTION_HEADING} · {PAGE_CONFIDENCE_HEADING}\n\n" + entries(rows)


# A clause ends at CJK/ASCII sentence punctuation — but a period only when a
# space or the end follows it, or "-71.8%" would be cut in two.
_CLAUSE_END = re.compile(r"[;；。!！?？\n]+|\.(?=\s|$)")
_CLAUSE_NOISE = re.compile(r"[\s,，、:：()（）'\"“”‘’`·]+")


def _unsaid(extra, said):
    """The clauses of `extra` that `said` does not already contain, in order.

    Compared with spacing and punctuation folded away, so "cut 释放 17,707 HKD"
    and "cut 释放 17,707 HKD," are one clause. Containment, not equality: the
    call's rationale often carries a clause verbatim inside a longer sentence.
    """
    if not extra:
        return ""
    folded = _CLAUSE_NOISE.sub("", str(said or "")).lower()
    kept = []
    for clause in _CLAUSE_END.split(str(extra)):
        clause = clause.strip()
        key = _CLAUSE_NOISE.sub("", clause).lower()
        if key and key not in folded and clause not in kept:
            kept.append(clause)
    return "；".join(kept)


_PERCENT_FIGURE = re.compile(r"[+\-−]?(\d+(?:\.\d+)?)\s*%")
_ATTRIBUTION_CLAUSE = re.compile(r"([,，;；。]+)")


def _drop_quoted_figure(attribution, figure):
    """`attribution` without the clauses that quote `figure` as a percentage.

    The figure is the one the model wrote in the row's own column and the
    harness has just replaced, so a clause repeating it ("10-16 收 19.19 跌
    4.24%") is a second, contrary statement of the same session (#3116). The
    sign is not compared: the model writes 跌 4.24% as often as -4.24%. Returns
    `(kept, dropped)`; separators stay with the clause they close.
    """
    if not isinstance(attribution, str) or not attribution:
        return attribution, []
    try:
        magnitude = abs(float(figure))
    except (TypeError, ValueError):
        return attribution, []
    pieces = _ATTRIBUTION_CLAUSE.split(attribution)
    kept, dropped = [], []
    for i in range(0, len(pieces), 2):
        clause = pieces[i]
        tail = pieces[i + 1] if i + 1 < len(pieces) else ""
        if any(abs(float(m.group(1)) - magnitude) < 0.005
               for m in _PERCENT_FIGURE.finditer(clause)):
            dropped.append(clause.strip())
        else:
            kept.append(clause + tail)
    if not dropped:
        return attribution, []
    return "".join(kept).strip().rstrip("，,；;").strip(), dropped


def bind_sector_self(sector_scan, context, *, rank_updates=None):
    """Put the session's own change on each held row of the sector sweep.

    The model writes `sectors[].self[].pct` under a 「上一场收盘」 label, and on
    2026-10-20 copied 07709's position-day figure (-4.24%, a lot bought that
    session) where the session was +2.73% (#3107). The number is the harness's:
    `session_change_pct` of this generation's book, the same one 仓位明细 and
    the peer scan print, `None` when the quote cannot say. Rows for names the
    book does not hold are left as written.

    The same row's `attribution` had said "10-16 收 19.19 跌 4.24%" (#3116):
    on a row whose number was replaced, the clauses that quote the replaced
    figure are dropped, so the column and the sentence no longer state two
    different sessions. Returns `[(ticker, written, bound, dropped_clauses)]`
    for the rows it changed.
    """
    sessions = {}
    for leg in ("hk", "us"):
        for row in _holdings(context, leg)[1]:
            change = session_change_pct(row)
            sessions[str(row.get("ticker"))] = None if change is None else round(change, 2)
    changed = []
    for sector in (sector_scan or {}).get("sectors") or []:
        if not isinstance(sector, dict):
            continue
        for own in sector.get("self") or []:
            if not isinstance(own, dict):
                continue
            ticker = str(own.get("ticker") or "")
            source = (context.get("peer_scan") or {}).get(ticker) or {}
            rank = brief_sidecars.sector_rank(
                ticker, source.get("self_pct_1d"),
                [*(source.get("listed_peers") or []), *(source.get("auto_peers") or [])])
            if own.get("rank_text") != rank:
                own["rank_text"] = rank
                if rank_updates is not None:
                    rank_updates.append(ticker)
            if ticker in sessions and own.get("pct") != sessions[ticker]:
                written = own.get("pct")
                own["pct"] = sessions[ticker]
                kept, dropped = _drop_quoted_figure(own.get("attribution"), written)
                if dropped:
                    own["attribution"] = kept
                changed.append((ticker, written, sessions[ticker], dropped))
    return changed


def sector_section(sector_scan, judgment, *, auction_tickers=()):
    """板块全景 — the sweep the model runs with web search, laid out here.

    The scan lands in `memory/.tmp/sector-scan-{date}.json` because the
    dashboard reads it too; rendering the report from the same file keeps the
    page and the panel telling one story, and keeps the peer detail kcn asked
    never to compress.
    """
    sectors = (sector_scan or {}).get("sectors") or []
    read = text(_narrative(judgment).get("sector_read"))
    if not sectors:
        return "\n".join(["### 板块全景", "", read])
    rows = []
    includes_auction = False
    for sector in sectors:
        movers = "、".join(
            f"{text(m.get('ticker'))} {text(m.get('name'))} {pct(m.get('pct'))}"
            for m in (sector.get("top_movers") or [])[:3])
        for own in (sector.get("self") or []):
            auction = own.get("ticker") in auction_tickers
            includes_auction |= auction
            change = pct(own.get("pct"))
            rows.append([
                text(sector.get("theme")),
                text(own.get("ticker")),
                f"{change}（竞价）" if auction else change,
                text(own.get("rank_text")),
                movers or MISSING,
                text(own.get("attribution")),
            ])
    change_label = "场次涨跌" if includes_auction else "上一场收盘"
    out = ["### 板块全景", "",
           table(["板块", "持仓", change_label, "位置", "板块 Top", "归因"], rows), "", read]
    return "\n".join(out)


def peer_section(context, judgment):
    judgments = _judgments(judgment)
    auction_tickers = _opening_auction_tickers(context)
    rows = []
    for ticker, row in sorted((context.get("peer_scan") or {}).items()):
        comparison = row.get("panorama") or row
        anchor = row.get("anchor_ticker") or ticker
        peers = [
            peer for peer in comparison.get("listed_peers") or []
            if peer.get("ticker") != anchor and not instrument_registry.is_leveraged(peer.get("ticker"))
        ]
        best = max(peers, key=lambda p: p.get("pct_1d") if p.get("pct_1d") is not None else -1e9,
                   default=None)
        gap = None
        if best and best.get("pct_1d") is not None and row.get("self_pct_1d") is not None:
            gap = row["self_pct_1d"] - best["pct_1d"]
        strongest = (f"{text(best.get('ticker'))} {text(best.get('name'))} "
                     f"{pct(best.get('pct_1d'))}") if best else MISSING
        change_label = "竞价涨跌" if ticker in auction_tickers else "上一场收盘"
        rows.append({
            "title": (f"**{ticker}** · {change_label} {pct(row.get('self_pct_1d'))} · "
                      f"差距 {f'{gap:+.2f}pp' if gap is not None else MISSING}"),
            "meta": [text(row.get("theme")), f"最强同行 {strongest}"],
            "fields": [("判断", text((judgments.get(ticker) or {}).get("peer_read")))],
        })
    return "### 同行扫描\n\n" + entries(rows)


def macro_section(context, judgment):
    macro = context.get("macro") or {}
    if not macro:
        # Preflight omitted a stale or missing snapshot (#2988): no readings
        # line, only what the model said about it.
        read = _narrative(judgment).get("macro_read")
        return f"### 大盘速读\n\n{text(read)}" if read else ""

    def quote(key, label):
        row = macro.get(key) or {}
        if not row:
            return None
        if row.get("change_pct") is None:
            # No day change for this row (pre-open repeat of the last close, or a
            # source without a previous close): never print it as 0.00%.
            session = f"{row['session']} 收盘，" if row.get("session") else ""
            return f"{label} **{num(row.get('price'))}**（{session}当日涨跌未知）"
        return f"{label} **{num(row.get('price'))}** ({pct(row.get('change_pct'))})"

    parts = [quote(key, label) for key, label in (
        ("vix", "VIX"), ("hsi", "HSI"), ("hstech", "HSTECH"),
        ("spx", "SPX"), ("nasdaq", "纳指"), ("dxy", "DXY"))]
    fear = macro.get("fear_greed") or {}
    if fear:
        parts.append(f"F&G **{num(fear.get('score'), 1)}** {text(fear.get('rating'))}")
    if macro.get("treasury_10y_yield_pct") is not None:
        parts.append(f"10Y **{pct(macro.get('treasury_10y_yield_pct'), sign=False)}**")
    curve = macro.get('treasury_curve') or {}
    if curve.get('spread_10y_2y_bps') is not None:
        parts.append(f"美债 10Y−2Y **{num(curve['spread_10y_2y_bps'])} bp**（{text(curve.get('as_of'))}）")
    volatility = macro.get('volatility') or {}
    for key, label in (('vix9d', 'VIX9D'), ('vix3m', 'VIX3M'), ('skew', 'SKEW')):
        row = volatility.get(key)
        if row:
            parts.append(f"{label} **{num(row.get('price'))}**（{text(row.get('as_of'))} 收盘）")
    labels = {'treasury_curve': '美债收益率曲线', 'vix': 'VIX', 'treasury_10y': '10Y 美债收益率', 'dxy': 'DXY',
              'hsi': 'HSI', 'hstech': 'HSTECH', 'spx': 'SPX', 'nasdaq': '纳指',
              'volatility.vix': 'Cboe VIX 日线', 'volatility.vix9d': 'VIX9D',
              'volatility.vix3m': 'VIX3M', 'volatility.skew': 'SKEW'}
    missing = [labels.get(key, key) for key, status in (macro.get('coverage') or {}).items()
               if status != 'ok']
    if missing:
        parts.append('数据缺失或过期：' + ', '.join(missing))
    body = " · ".join(part for part in parts if part)
    return "\n".join([
        "### 大盘速读", "",
        f"{body}（as_of {text(macro.get('as_of'))}, age {num(macro.get('age_hours'), 1)}h）",
        "", text(_narrative(judgment).get("macro_read")),
    ])


def _news_headline(item):
    if not isinstance(item, dict):
        return _inline(item) if item else ''
    title = _inline(item.get("title") or item.get("headline") or "")
    if not title:
        return ''
    url = item.get("url")
    if isinstance(url, str):
        try:
            parts = urlsplit(url)
            if (parts.scheme in ("http", "https") and parts.hostname and not parts.username
                    and not is_google_news_redirect(url)):
                target = quote_url(url, safe=":/?#&=+%@,;~")
                title = f"[{title}]({target})"
        except ValueError:
            pass
    source = _inline(item["source"]) if item.get("source") else ''
    published = _inline(item["published"]) if item.get("published") else ''
    byline = " · ".join(filter(None, (source, published)))
    return f"{title}（{byline}）" if byline else title


def _brief_live_citation(context, ticker, renderer):
    live_info = context.get("live_information") or {}
    for market, payload in live_info.items():
        rows = (payload.get("summary") or {}).get(ticker) or []
        eligible = [i for i, row in enumerate(rows) if isinstance(row, dict)
                    and row.get("cite") and news_headline_is_usable(row)]
        if eligible:
            # Use this holding's actual context record. Live collection already
            # orders fresh/primary stories, preserving precision in cite.
            key = ticker.replace("~", "~0").replace("/", "~1")
            pointer = f"/ctx/live_information/{market}/summary/{key}/{eligible[0]}"
            return renderer.render(f"[[{pointer}|cite]]", "逐票实时资讯")
        for i, row in enumerate(rows):
            if not (isinstance(row, dict) and row.get("deduped") and row.get("inherited_from")):
                continue
            canon_market = row.get("canonical_market") or market
            canon_ticker = row.get("canonical_ticker")
            canon_idx = row.get("canonical_index")
            canon_rows = ((live_info.get(canon_market) or {}).get("summary") or {}).get(canon_ticker) or []
            if (type(canon_idx) is int and 0 <= canon_idx < len(canon_rows)
                    and isinstance(canon_rows[canon_idx], dict)
                    and canon_rows[canon_idx].get("cite")
                    and news_headline_is_usable(canon_rows[canon_idx])):
                key = ticker.replace("~", "~0").replace("/", "~1")
                pointer = f"/ctx/live_information/{market}/summary/{key}/{i}"
                return renderer.render(f"[[{pointer}|cite]]", "逐票实时资讯")
    return "没有可用新闻" if live_info else None


def sentiment_section(context, judgment):
    judgments = _judgments(judgment)
    rows = []
    renderer = prose_claims.ClaimRenderer(context)
    for row in ((context.get("sentiment") or {}).get("tickers") or []):
        ticker = str(row.get("ticker"))
        news = [item for item in row.get("news_top") or [] if news_headline_is_usable(item)]
        headlines = "；".join(filter(None, map(_news_headline, news[:3])))
        if len(news) < 3:
            live = _brief_live_citation(context, ticker, renderer)
            if live and live != "没有可用新闻":
                headlines = "；".join(filter(None, (headlines, _inline(live))))
        reddit_label = "Reddit 7 日标题样本" if row.get("reddit_sampled") else "Reddit 7d"
        mentions = (f"{reddit_label} {row['reddit_mentions_7d']} mentions"
                    if row.get("reddit_mentions_7d") is not None else MISSING)
        # brief_preflight._recent_price_moves writes {px_pct, n_sessions} (#963);
        # this read `pct_5d` and printed 近 5 日 — every day (#1892).
        recent = row.get("recent_move") if isinstance(row.get("recent_move"), dict) else {}
        move = pct(recent.get("px_pct"), 1)
        sessions = recent.get("n_sessions") if isinstance(recent.get("n_sessions"), int) else 5
        rows.append({
            "title": f"**{ticker}** · 近 {sessions} 日 {move}",
            "meta": [mentions],
            "fields": [("新闻", headlines or "没有可用新闻"),
                       ("信号判断", text((judgments.get(ticker) or {}).get("sentiment_read")))],
        })
    if not rows:
        return ""
    return "### 社交舆情\n\n" + entries(rows)


def influencer_section(context):
    influencer = context.get("influencer") or {}
    counts = influencer.get("counts") or {}
    # A quiet day may drop the section; a failed relevance filter may not, or
    # the reader cannot tell the two apart (#2189).
    filter_failed = influencer.get("llm_filter_status") in ("failed", "failed_kept_previous")
    heading = f"### 名人异动 / 政策风向（{num(influencer.get('age_hours'), 1)}h 前）"
    if filter_failed:
        return "\n".join([heading, "", "⚠️ LLM 相关性筛选本轮失败，未发布未评分条目。"])
    if not counts.get("total"):
        return ""
    out = [heading, "",
           f"撞持仓 **{counts.get('held_hits', 0)}** · 新机会 {counts.get('new_ideas', 0)}"
           f" · 板块相关 {counts.get('sector_hits', 0)}", ""]
    for bucket, label in (("held_hits", "撞持仓"), ("new_ideas", "新机会"),
                          ("sector_hits", "板块相关")):
        for row in (influencer.get(bucket) or [])[:3]:
            out.append(f"- [{label}] {text(row.get('author'))}"
                       f"（{text(row.get('stance'))}）：{text(row.get('summary_cn'))}")
    return "\n".join(out)


def verdict_badge(value):
    """A verdict cell: glyph + label, tinted by the site's own tokens.

    An unknown verdict falls through to its own text rather than being dropped
    or coloured — `packet.VERDICTS` is the enum's authority and rendering is the
    wrong place to reject one, same rule as every other cell here.
    """
    spec = VERDICT_LABELS.get(value)
    if spec is None:
        return text(value)
    return (f'<span class="verdict verdict-{value}">'
            f'{spec["glyph"]} {spec["label"]}</span>')


def _interval(bounds):
    """A confidence interval in the same units as the benefit beside it.

    A raw `[0.3744, 6.7355]` on the page invites the reader to take it as a
    probability; these are percentage points, and the column next to it already
    reads as percent.
    """
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
        return MISSING
    low, high = (_numeric(bound) for bound in bounds)
    if not all(bound is not None and math.isfinite(bound) for bound in (low, high)):
        return MISSING
    return f"[{low:+.2f}%, {high:+.2f}%]"


def calibration_section(context, judgment):
    metrics = context.get("decision_metrics") or {}
    active_n = ((metrics.get("calibration") or {}).get("active") or {}).get("n")
    head = (f"过去 {metrics.get('window_days', MISSING)} 天：全体已结算 "
            f"**{metrics.get('settled_episodes', MISSING)}** 个 episode"
            f"（{metrics.get('raw_decisions', MISSING)} 条原始决策）；主动校准样本 "
            f"**{active_n if active_n is not None else MISSING}**；主动口径 Brier "
            f"{num(metrics.get('brier'), 4)} vs 留一常数基准 "
            f"{num(metrics.get('brier_baseline_loo'), 4)}")
    active_rate = to_finite_number((metrics.get("active") or {}).get("win_rate"))
    if active_rate is not None:
        head += f"；主动胜率 {active_rate:.2%}"
    execution = (metrics.get("execution_by_kind") or {}).get("active") or {}
    if all(type(execution.get(key)) is int for key in ("followed", "not_followed", "unknown")):
        head += (f"；主动建议执行 {execution['followed']} 次、未执行 "
                 f"{execution['not_followed']} 次、判不了 {execution['unknown']} 次")
    rows = []
    for driver, row in sorted((metrics.get("by_driver") or {}).items()):
        rate = to_finite_number(row.get("win_rate"))
        rows.append([
            driver,
            row.get("n_episodes", MISSING),
            f"{rate:.2%}" if rate is not None else MISSING,
            pct(row.get("avg_benefit_pct")) if row.get("avg_benefit_pct") is not None else MISSING,
            _interval(row.get("cluster_ci95")),
            "✅" if row.get("edge_significant") else "—",
        ])
    out = ["### 决策校准", "", head, ""]
    if active_n is None or active_n < 8:
        out += ["主动校准样本未填满，只作方向性参考。", ""]
    if rows:
        out += [table(["driven_by", "n", "胜率", "avg benefit", "cluster CI95", "edge"], rows), ""]
    out.append(text(_narrative(judgment).get("calibration_read")))
    return "\n".join(out)


def next_session_section(judgment):
    steps = _narrative(judgment).get("next_session") or []
    body = "\n".join(f"{index}. {text(step)}" for index, step in enumerate(steps, 1))
    return "### 下一节点\n\n" + (body or "无。")


# A file of the pipeline (`core.json`, `memory/.tmp/x.jsonl`) or a dotted field
# path (`quant.left_side`): neither is a thing a reader of the brief can act on.
_INTERNAL_NAME = re.compile(
    r'[\w./-]+\.(?:jsonl?|py|md|tmp|ya?ml|sh)\b|(?<![\w.])[a-z][a-z0-9_]*\.[a-z_][a-z0-9_.]*')


def _reader_facing(diagnostic):
    """A preflight diagnostic as it may appear on the public page, or None.

    `context.issues` and the research-surface errors are written for whoever
    debugs the pipeline: they name files, field paths and stages. The model's
    own prose is gated for exactly those words; these lines reached the same
    page ungated (#2260). One that names internals is published as a count,
    not as text.
    """
    line = str(diagnostic)
    if (check_identifier_leak(line) or check_pipeline_self_reference(line)
            or _INTERNAL_NAME.search(line)):
        return None
    return line


def _gold_history_notice(context):
    gold = (context.get("portfolio") or {}).get("gold_dca") or {}
    if "london" not in gold:
        return None
    london = gold.get("london") or {}
    simulation = london.get("dca_equiv") or {}
    if simulation.get("stale") is True:
        as_of = simulation.get("as_of")
        date_note = f"截至 {as_of}" if as_of else "估值日期未记录"
        return f"伦敦金定投沿用上次模拟结果（{date_note}）"
    if not simulation and (not london or "dca_equiv" in london):
        return "伦敦金定投模拟暂无足够的参考数据"
    return None


def data_holes_section(context, judgment):
    holes = list(_narrative(judgment).get("data_holes") or [])
    surface = (context.get("research_surface") or {}).get("errors") or []
    diagnostics = [_reader_facing(row)
                   for row in list(context.get("issues") or []) + list(surface)]
    holes += [row for row in diagnostics if row]
    gold_notice = _gold_history_notice(context)
    if gold_notice:
        holes.append(gold_notice)
    withheld = sum(1 for row in diagnostics if row is None)
    if withheld:
        holes.append(f"另有 {withheld} 条数据准备阶段的内部诊断，已记入运行日志，不在此展开")
    if not holes:
        return "### 待补\n\n无。"
    return "### 待补\n\n" + "\n".join(f"- {text(hole)}" for hole in holes)


# --- documents -------------------------------------------------------------

#: Section names the page and the card share. They exist as constants because the
#: two surfaces are rendered by two functions, and a reader taps from one to the
#: other: renaming a heading in only one of them is how they drift into looking
#: like different reports. `test_the_card_and_the_page_agree` pins the pair.
PAGE_ACTION_HEADING = "今日动作"
PAGE_CONFIDENCE_HEADING = "信心与判定"
PAGE_BOOK_PART = "这本账现在什么样"
CARD_BOOK_HEADING = "这本账"


def stock_discovery_section(context):
    from clawock.market_data.stock_discovery import candidate_lines

    lines = candidate_lines(context.get("stock_discovery"), limit=6)
    return "### " + "\n\n".join(lines) if lines else ""


def render_brief(context, judgment, plan, *, date=None, sector_scan=None):
    """The full pre-open report.  Order is fixed here and nowhere else."""
    date = date or context.get("date") or ""
    weekday = ""
    try:
        weekday = WEEKDAYS[_date.fromisoformat(date).weekday()]
    except ValueError:
        pass
    title = f"盘前深度简报｜{date} {weekday} {BRIEF_SLOT_HKT} HKT".strip()

    # Four parts, in this order and nowhere else (2026-09-06, kcn: 「就和盘中一样」).
    #
    # It used to be twenty flat `##` sections with four heading conventions
    # competing in one document — `## Header — Book 双视角`, `### 集中度
    # （core.concentration）`, `## ▎仓位明细`, `## Tier 1 — 4 Analyst 大表` — and
    # the layout stylesheet draws a rule above every `h2`, so the page arrived as
    # twenty equally-weighted slabs with internal field names printed in the
    # headings. Nothing told a reader which block was the decision and which was
    # background.
    #
    # Every section still renders; none of the analysis was cut (kcn: 「内容可以
    # 稍微精简，但该有的输出决策分析都要有，不要砍」). What changed is that the
    # twenty are grouped under four `##` parts with one `###` convention beneath
    # them, and the reference material moves inside a `<details>` so the page
    # opens on the call rather than on the book.
    #
    # The intraday check-in is the model this follows: harness data block plus
    # one model paragraph, and the reader never wonders where to start.
    parts = [
        ("今天做什么", [
            judge_section(plan, judgment),
            next_session_section(judgment),
            stock_discovery_section(context),
        ]),
        ("我的看法", [
            tier2_section(judgment),
            risk_voices_section(judgment),
            tier1_section(context, judgment),
        ]),
        (PAGE_BOOK_PART, [
            header_section(context, judgment),
            concentration_section(context),
            risk_section(context, plan),
            opportunity_section(context),
            breakeven_section(context),
            holdings_section(context, date=date),
            market_trend_section(context),
        ]),
    ]
    appendix = [
        retrospective_section(context),
        peer_section(context, judgment),
        sector_section(sector_scan, judgment, auction_tickers=_opening_auction_tickers(context)),
        macro_section(context, judgment),
        sentiment_section(context, judgment),
        influencer_section(context),
        calibration_section(context, judgment),
        data_holes_section(context, judgment),
    ]

    blocks = [
        "---",
        "layout: default",
        f"title: {title}",
        f'description: "clawock 盘前深度简报 {date}：港股 + 美股真实持仓的多空辩论、'
        '量化因子、风控硬闸与决策校准。"',
        "---",
        "",
        f"# {title}",
        "",
        '<div class="brief-card brief-lede" markdown="1">',
        "",
        text(judgment.get("portfolio_assessment")),
        "",
        f"**反方**：{text(judgment.get('portfolio_counterargument'))}",
        "",
        "</div>",
        "",
    ]
    for heading, sections in parts:
        rendered = [section for section in sections if section and section.strip()]
        if not rendered:
            continue
        blocks += [f"## {heading}", ""]
        for section in rendered:
            blocks += [card(section), ""]

    # `<details>` rather than a fifth part: this is the material a reader consults
    # when a number above surprises them, not material they read every morning.
    #
    # `markdown="1"` is load-bearing, not decoration. The site runs kramdown with
    # `input: GFM` and kramdown does NOT parse markdown inside a block-level HTML
    # element unless the element says so — without the attribute every table in
    # this appendix ships to the page as literal pipe characters, and nothing in
    # the markdown validator would notice because the markdown itself is fine.
    # `test_brief_render_layout` pins it for that reason.
    kept = [section for section in appendix if section and section.strip()]
    if kept:
        blocks += [
            "<details class=\"brief-appendix\" markdown=\"1\">",
            "<summary>背景与校准</summary>",
            "",
        ]
        for section in kept:
            blocks += [card(section), ""]
        blocks += ["</details>", ""]

    body = "\n".join(block for block in blocks if block is not None)
    # Collapse the blank lines an omitted section leaves behind, so a quiet day
    # does not publish a page full of gaps.
    while "\n\n\n" in body:
        body = body.replace("\n\n\n", "\n\n")
    return strip_google_news_redirects(body).rstrip() + "\n"


# Labels for code-owned price fields and their actual subjects.
_LEVEL_WORDS = {
    "hstech": "恒科", "恒生科技指数": "恒科", "hsi": "恒指", "book": "账面", "us": "美", "hk": "港",
    "stop": "止损", "support": "支撑", "breakdown": "破位", "breakout": "突破",
    "target": "目标", "force": "强制", "derisk": "减仓", "trim": "减仓",
    "trigger": "触发", "resist": "压力", "resistance": "压力", "reclaim": "收复",
    "reentry": "重回", "floor": "底线", "ma": "均线", "low": "低点",
    "high": "高点", "close": "收盘", "prior": "前", "yield": "收益率", "alert": "预警",
    "date": "日期", "next": "下次", "breakeven": "回本", "chandelier": "吊灯",
    "usd": "USD", "hkd": "HKD", "pct": "%",
    "recovery": "收复", "underlying": "正股", "single": "单", "day": "日",
    "weekly": "单周", "daily": "单日", "escalation": "升级线",
}


def _level_label(key):
    """`spch_single_day_escalation_pct` → `SPCH 单日升级线`: Chinese words run
    together, a space only next to a Latin word (`RKLB 正股破位`)."""
    words = []
    for i, token in enumerate(str(key).lower().replace("-", "_").split("_")):
        if not token or token == "pct":
            continue
        if token in _LEVEL_WORDS:
            words.append(_LEVEL_WORDS[token])
        elif re.fullmatch(r"ma(\d+)", token):
            words.append(f"{token[2:]}日线")
        elif re.fullmatch(r"zscore(\d+)", token):
            words.append(f"{token[6:]}日 z 值")
        elif re.fullmatch(r"\d+[dy]", token):
            words.append(token[:-1] + ("日" if token[-1] == "d" else "年"))
        elif i == 0:
            words.append(token.upper())
        else:
            words.append(token)
    out = ""
    for word in words:
        if out and (out[-1].isascii() or word[0].isascii()):
            out += " "
        out += word
    return out or str(key)


def _level_value(key, value):
    """`3950` → `3,950`; a `_pct` key carries its unit: `-15` → `-15%`."""
    try:
        number = float(value)
    except OverflowError:
        return MISSING
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(number):
        return MISSING
    shown = f"{number:,.0f}" if number.is_integer() else f"{number:,.2f}"
    return shown + ("%" if str(key).lower().endswith("pct") else "")


_DRIVER_WORDS = {"risk_rule": "风控纪律", "technical": "技术面", "catalyst": "催化",
                 "fundamental": "基本面", "event": "事件", "macro": "宏观",
                 "sentiment": "情绪", "peer": "同行"}


def _leg_session_state(book, brief_date, leg):
    """Single owner of fail-closed session classification for both page and card.

    Returns ``(kind, session_date, pnl)`` where ``kind`` is:
    - ``"today"`` when ``brief_date`` is a valid YYYY-MM-DD and ``leg_asof == brief_date``;
    - ``"prior"`` when ``brief_date`` is valid and ``leg_asof`` is a valid YYYY-MM-DD
      strictly earlier than ``brief_date``;
    - ``"unknown"`` (fail-closed, ``pnl`` from ``today_pnl_for_session`` or ``None``)
      whenever ``brief_date`` is invalid, ``leg_asof`` is missing/malformed, or
      ``leg_asof > brief_date``.
    """
    has_date = isinstance(brief_date, str) and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", brief_date))
    if not has_date:
        return "unknown", None, today_pnl_for_session(book, brief_date, leg)
    leg_asof = book_session_asof(book, brief_date, leg)
    if leg_asof is None:
        return "unknown", None, today_pnl_for_session(book, brief_date, leg)
    if leg_asof == brief_date:
        return "today", leg_asof, today_pnl_for_session(book, brief_date, leg)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", leg_asof) and leg_asof < brief_date:
        return "prior", leg_asof, to_strict_finite_number(book.get("today_total_change"))
    return "unknown", None, None


def _card_leg_session(book, brief_date, leg):
    """Label and fail-closed session P&L for the brief card's first column.

    The 08:03 HKT pre-open brief always runs before either market opens on
    ``brief_date``. Showing a prior session under ``今日`` mislabels it (#4187),
    while forcing every prior session to ``—`` under ``今日`` leaves both legs
    permanently blank on every scheduled morning brief. Share ``_leg_session_state``
    with ``holdings_section``: keep ``今日`` for ``brief_date``, label a verified
    earlier session with its ``MM/DD`` date, and fail closed (``今日``, None)
    when undated, invalid, or ahead of ``brief_date``.
    """
    kind, leg_asof, pnl = _leg_session_state(book, brief_date, leg)
    if kind == "prior" and leg_asof:
        return leg_asof[5:].replace("-", "/"), pnl
    return "今日", pnl


def _card_leg_summary(context, leg, *, date=None):
    book, held = _holdings(context, leg)
    if 'holdings' not in book:
        return '今日', (MISSING,) * 6
    market_value = to_finite_number(book.get('total_current_value'))
    leverage = None if market_value is None else 0
    if market_value:
        leverage = 100 * sum(carried_value(row) for row in held
                             if instrument_registry.is_leveraged_holding(row)) / market_value
    losses = sum((to_finite_number(row.get('pnl_percent')) or 0) < 0 for row in held)
    standing = money(book.get('total_pnl'))
    if to_finite_number(book.get('total_pnl_percent')) is not None:
        standing += f"（{pct(book['total_pnl_percent'], 1)}）"
    day_label, today_chg = _card_leg_session(book, date or context.get('date'), leg)
    return day_label, (
        money(today_chg), money(market_value), standing,
        money(book.get('realized_pnl')), f'{losses}/{len(held)}',
        pct(leverage, 0, sign=False),
    )


def _card_leg(context, leg, *, date=None):
    return _card_leg_summary(context, leg, date=date)[1]


def _card_levels(context):
    """One fresh technical level per measured instrument, alternating legs."""
    quant = {holding: (subject, row) for holding, subject, row in _quant_sources(context)}
    legs = []
    seen = set()
    fields = ('prior_20d_low', 'chandelier_stop', 'prior_5d_low', 'prior_20d_high')
    for leg in ('hk', 'us'):
        levels = []
        _, holdings = _holdings(context, leg)
        for ticker in sorted(row['ticker'] for row in holdings if row.get('ticker')):
            subject, row = quant.get(ticker, (ticker, {}))
            if row.get('status') != 'fresh' or subject in seen:
                continue
            for field in fields:
                level = to_finite_number(row.get(field))
                if level is not None and level > 0:
                    levels.append((f'{subject}_{field}', level))
                    seen.add(subject)
                    break
        legs.append(levels)
    return [level for pair in zip_longest(*legs) for level in pair if level is not None][:8]


def render_card(context, judgment, plan, *, date=None, page_url=None):
    """The WeChat/Telegram card: the same facts, cut to what fits a phone.

    Two surfaces, one report. The card is the trimmed one and the page is what a
    reader opens when the card makes them want more, so the two must agree on
    what comes first and on what things are called — a reader who taps through
    should land on the same words in the same order, not on a different document.

    So this follows the page's four-part order (2026-09-06): the call, then the
    book, then the levels. It used to lead with the book, which put 1.3KB of
    balance between the reader and the four cuts the brief exists to state.
    Exception (kcn 2026-12-02, same as the report/intraday cards): 今日动作
    moved to the bottom, after 触发位, so the card reads what happened before
    it asks for anything. The page keeps its own order.

    What the card deliberately drops, recorded here so the trim is a decision
    rather than an omission nobody re-examined:

    * `**反方**` — the page opens with the assessment and its counterargument;
      the card keeps only the assessment. Both are the model's longest prose and
      two of them is a wall on a phone.
    * every argument section (多空对辩 / 风险官三票 / 分析师四格) and the whole
      背景与校准 appendix — that is what the link at the bottom is for.

    `▎` is the card's own ornament and stays here. It was removed from the page
    headings, where markdown already carries the hierarchy.
    """
    from clawock.decision.plans import ORDER_ACTION_WORDS, condition_words, daily_entry
    from clawock.harness.chat_card import bullet, leg_summary_lines, quote, title_line
    date = date or context.get("date") or ""
    book = context.get("book_totals") or {}
    fx = context.get("fx") or {}
    short_date = date[5:].replace("-", "/") if len(date) == 10 else date
    hk_label, hk_values = _card_leg_summary(context, 'hk', date=date)
    us_label, us_values = _card_leg_summary(context, 'us', date=date)
    lines = [title_line(f"📊 盘前简报 · {short_date} {BRIEF_SLOT_HKT} HKT"),
             f"**合计盈亏 {money(book.get('usd_base_total'))} USD**",
             *leg_summary_lines('HKD', hk_values, day_label=hk_label),
             *leg_summary_lines('USD', us_values, day_label=us_label),
             "", f"USDHKD {num(fx.get('rate'), 4)}", ""]
    gold_notice = _gold_history_notice(context)
    if gold_notice:
        lines += [gold_notice, ""]
    lines += ["**核心结论**", quote(text(judgment.get("portfolio_assessment"))), ""]

    actions = [d for d in (plan.get("decisions") or [])
               if d.get("action") not in (None, "hold_and_watch", "watch")]
    holds = [d for d in (plan.get("decisions") or [])
             if d.get("action") in ("hold_and_watch", "watch")]

    levels = _card_levels(context)
    if levels:
        lines.append("**触发位**")
        for key, value in levels:
            lines.append(bullet(f"{_level_label(key)} `{_level_value(key, value)}`"))
        lines.append("")
    # 今日动作 last (kcn 2026-12-02): 核心结论 and 触发位 come first.
    lines.append(f"**{PAGE_ACTION_HEADING}**")
    for decision in actions:
        entry = daily_entry(decision)
        size = entry["shares"]
        when = condition_words(entry)
        bits = [f"**{text(decision.get('ticker'))}** "
                f"{ORDER_ACTION_WORDS.get(decision.get('action'), text(decision.get('action')))}"
                f"{f' {num(size, 0)} 股' if size else ''}",
                when, _DRIVER_WORDS.get(decision.get("driven_by")),
                f"信心 {confidence_pct(decision.get('confidence'))}"]
        lines.append(bullet(" · ".join(bit for bit in bits if bit)))
        departures = receipts.review_words(decision.get("policy_review"))
        if departures:
            lines[-1] += f" · 与登记策略不同：{'；'.join(departures)}"
    if not actions:
        lines.append(bullet("无主动动作"))
    if holds:
        for kind, label in (("hold_and_watch", "持有观察"), ("watch", "保留现金，观察")):
            names = [str(d.get("ticker")) for d in holds if d["action"] == kind]
            if names:
                lines.append(label + "：" + "、".join(names))
    lines.append("")
    if page_url:
        lines += [f"完整报告：{page_url}"]
    return "\n".join(lines).rstrip() + "\n"


# --- workspace wiring ------------------------------------------------------

def artifact_paths(workspace, date):
    """Where the harness keeps this generation's inputs and outputs."""
    tmp = Path(workspace) / "memory" / ".tmp"
    return {
        "context": tmp / f"brief-context-{date}.json",
        "judgment": tmp / f"brief-judgment-{date}.json",
        "plan": Path(workspace) / "memory" / f"{date}-plan.json",
        "brief": Path(workspace) / "memory" / f"{date}-pre-open.md",
        "card": tmp / f"brief-card-{date}.txt",
        "sector_scan": tmp / f"sector-scan-{date}.json",
    }


#: Worded identically every morning, because the consumer aggregates on the
#: text: an issue carrying the date would file a new row each day and never
#: show a count — the same rule the publisher's failure classes follow (#1409).
SECTOR_SCAN_MISSING = (
    "板块全景 没有落盘 sector-scan：本篇只有 sector_read 文字，没有表")


def render_from_workspace(workspace, date, *, context=None, plan=None, judgment=None, page_url=None, write=True, claims=None):
    """Render both artifacts for one date. Returns (issues, brief_markdown).

    `plan` lets the caller hand in the normalized plan it already holds, so the
    published report is rendered from the same decisions the ledger records
    rather than from the model's pre-normalization file.
    """
    paths = artifact_paths(workspace, date)
    issues = []
    try:
        if context is None:
            context = _load(paths["context"])
        if prose_claims.enabled(context) and (judgment is None or plan is None):
            from clawock.decision import packet
            from clawock.harness.validation import with_compute_receipts

            source = packet.read_packet(paths["context"].with_suffix('') / 'manifest.json')
            ctx = with_compute_receipts(context, workspace)
            renderer = prose_claims.ClaimRenderer(ctx, packet=source, receipts=ctx.get('compute_receipts', ()))
            if plan is None:
                draft = _load(brief_prose.plan_draft_path(workspace, date))
                if draft.get('context_generation_id') != context.get('generation_id'):
                    return (['plan context_generation_id 缺失或跨代'], None)
                plan = brief_prose.render_plan(packet.bind_full_position_cuts(draft, source), renderer)
            elif prose_claims.typed(context):
                if plan.get('context_generation_id') != context.get('generation_id'):
                    return (['plan context_generation_id 缺失或跨代'], None)
                plan = brief_prose.render_plan(plan, renderer)
            if judgment is None:
                judgment = brief_prose.render_judgment(_load(paths["judgment"]), renderer)
            elif prose_claims.typed(context):
                judgment = brief_prose.render_judgment(judgment, renderer)
            claims = renderer
            if (judgment.get('context_generation_id') != context.get('generation_id')
                    or renderer.blocking_issues):
                return (renderer.blocking_issues or ['judgment context_generation_id 缺失或跨代'], None)
        elif prose_claims.typed(context) and claims is None:
            # Standalone callers supply drafts. Only postflight already has a
            # renderer and materialized plan. Never trust expanded text by itself.
            from clawock.context.brief import compute_generation_id

            generation = context.get('generation_id') or compute_generation_id(context)
            if any(obj.get('context_generation_id') != generation for obj in (plan, judgment)):
                return (['简报 context_generation_id 缺失或跨代'], None)
            context = {**context, 'generation_id': generation}
            claims = prose_claims.ClaimRenderer(context, receipts=context.get('compute_receipts', ()))
            plan = brief_prose.render_plan(plan, claims)
            judgment = brief_prose.render_judgment(judgment, claims)
        else:
            if judgment is None:
                judgment = _load(paths["judgment"])
            if plan is None:
                plan = _load(paths["plan"])
    except (OSError, ValueError) as exc:
        return ([f"简报渲染跳过（输入不可读: {exc}）；保留现有 pre-open.md"], None)

    from clawock.decision.plan_prose import judgment_plan_share_conflicts
    if prose_claims.typed(context):
        if claims is None or claims.roots['ctx'].get('generation_id') != context.get('generation_id'):
            return ['简报缺少同代事实回执'], None
        conflicts = claims.blocking_issues
    else:
        conflicts = judgment_plan_share_conflicts(plan, judgment)
    if conflicts:
        # Do not overwrite today's files with contradictory trade sizes, even
        # when the renderer is invoked without postflight's publication gate.
        return conflicts, None

    if not prose_claims.enabled(context):
        findings = brief_prose.legacy_drag_issues(context, plan, judgment)
        if findings:
            return findings, None

    if write and prose_claims.archive_only(context):
        return ['archived brief is read-only, regenerate preflight'], None

    # The sector sweep is optional: a day the search quota was spent still has
    # to publish, with the section carrying the model's read and no table.
    # Note a missing scan so the caller can count days without a table.
    if prose_claims.enabled(context):
        if claims is None:
            claims = prose_claims.ClaimRenderer(context)
        issue_start = len(claims.blocking_issues)
        sector_scan = brief_sidecars.sector_scan(
            context, paths["sector_scan"].with_name(f'brief-sector-draft-{date}.json'), claims,
            narrative=_narrative(judgment).get('sector_read'))
        if findings := claims.blocking_issues[issue_start:]:
            return findings, None
    else:
        try:
            sector_scan = _load(paths["sector_scan"])
        except (OSError, ValueError):
            sector_scan = None
    if not (sector_scan or {}).get("sectors"):
        issues.append(SECTOR_SCAN_MISSING)
    elif prose_claims.enabled(context):
        if write:
            safe_write_json(str(paths["sector_scan"]), sector_scan)
    else:
        rank_updates = []
        rebound = bind_sector_self(sector_scan, context, rank_updates=rank_updates)
        if rebound:
            issues.append("板块全景 持仓涨跌改用场次口径（模型所写→场次）: " + "；".join(
                f"{ticker} {written}→{bound}" + (
                    f"（归因删去「{'；'.join(dropped)}」）" if dropped else "")
                for ticker, written, bound, dropped in rebound))
            # The dashboard card reads this file, so it says the same number.
        if write and (rebound or rank_updates):
            safe_write_json(str(paths["sector_scan"]), sector_scan)

    body = render_brief(context, judgment, plan, date=date, sector_scan=sector_scan)
    card = render_card(context, judgment, plan, date=date, page_url=page_url)
    if write:
        paths["brief"].parent.mkdir(parents=True, exist_ok=True)
        safe_write_text(str(paths["brief"]), body)
        paths["card"].parent.mkdir(parents=True, exist_ok=True)
        paths["card"].write_text(card, encoding="utf-8")
    return issues, body


# --- CLI -------------------------------------------------------------------

def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv=None):
    from clawock.workspace import workspace_root

    parser = argparse.ArgumentParser(
        description="Render the daily deep brief from context + judgment + plan. "
                    "The model writes the judgment; every heading, table and "
                    "number below is produced here.")
    parser.add_argument("--date", help="brief date (default: today in HKT)")
    parser.add_argument("--workspace", help="workspace root (default: resolved)")
    parser.add_argument("--page-url",
                        help="URL printed at the foot of the card "
                             "(default: this date's published page)")
    parser.add_argument("--dry-run", action="store_true",
                        help="render to stdout without writing the artifacts")
    args, _unknown = parser.parse_known_args(argv)

    workspace = Path(args.workspace) if args.workspace else workspace_root()
    # The desk date, not the host's — on a UTC runner a manual render between
    # 00:00 and 08:00 HKT would otherwise overwrite yesterday's published brief
    # (#1709: ledger, plans and postflight all anchor to the HK calendar day).
    date = args.date or _cal.hkt_today().isoformat()
    from clawock.harness.brief_card import brief_url

    issues, body = render_from_workspace(
        workspace, date,
        page_url=args.page_url or brief_url(date),
        write=not args.dry_run)
    for issue in issues:
        print(issue)
    if body is None:
        return 1
    if args.dry_run:
        print(body)
    else:
        paths = artifact_paths(workspace, date)
        print(f'wrote {paths["brief"]} ({paths["brief"].stat().st_size} bytes) '
              f'and {paths["card"].name}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
