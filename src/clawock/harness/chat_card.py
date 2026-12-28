"""Chat cards kcn reads (intraday, open/close reports), rendered from structured data.

kcn 2026-10-19: the old card was the analyzer's text with sections spliced in
and rewritten pass by pass (变化 lead, ↑ pointer, ▎持续状态, 🛰️ 加仓侧 …); it
answered "what changed" in five places and "what do I do" in none. This card
puts holdings between the account overview and pending actions on both markets.
Scheduled reports group signals in a table. Intraday cards combine changes
and radar observations. Both retain the holdings table and group passive plans.
The judgment follows the data, with an explicit notice when unavailable.

WeChat renders markdown bold, tables and lists but not headings: `## title`
arrives as literal `## ` in plain weight (kcn 2026-10-20), so every title here
is a whole-line bold. Telegram gets the same text (its tables arrive as code blocks).
Everything the card leaves out stays in the context for the model
(`analyzer_block`, `leverage_legs`, `add_side_reads`, …).
"""
from __future__ import annotations

from math import isfinite
import re

from clawock import report_metrics
from clawock.market_data.analysis_text import clean_headline

# Small bold labels, not emoji headings: in a 318px bubble six ### headers and
# their icons were most of what the eye saw (kcn 2026-10-19: 「太丑了」).
ACTION = '**待你处理**'
DEBTS = '**欠着的账**'
CHANGES = '**本档变化**'
WATCH = '**接下来盯**'
ADD_SIDE = '**加仓侧**'
JUDGMENT = '**我的看法**'
MISSING_VIEW = JUDGMENT + '\n本档未能提供可靠判断。本卡数据仅供核对，不构成新的交易建议。'
# 待你处理 moved to the bottom (kcn 2026-12-02): read what happened, then act.
SECTION_ORDER = (DEBTS, CHANGES, WATCH, ADD_SIDE, JUDGMENT, ACTION)
# A leveraged leg tracking its underlying within this gap is ordinary
# leverage; only a larger gap is worth a word.
LEVERAGE_GAP_PP = 1.0


BULLET = '- '

# The reply footer's meter alphabet and width, copied from the live
# `/root/.openclaw/usage-template.json` contract (`meter:10:block`). Cards use
# the same two lines kcn approved for direct chat; if that template changes,
# this constant and `usage_footer` change with it.
USAGE_METER = '░▏▎▍▌▋▊▉█'
USAGE_METER_WIDTH = 10


def bullet(text: str) -> str:
    return f'{BULLET}{text}'


def level(price) -> str:
    """A price the reader acts on, set off as inline code."""
    return (f'`{report_metrics.compact_num(price)}`'
            if isinstance(price, (int, float)) and not isinstance(price, bool)
            else f'`{price}`')


def ticker(name: str) -> str:
    return f'**{name}**'


def section(header: str, rows) -> list[str]:
    rows = [row for row in rows if row]
    return ['', header, *rows] if rows else []


# ── analyzer pieces ──────────────────────────────────────────────────────────

def split_analyzer(block: str) -> dict:
    """Title, index strip, book line and table lines out of the analyzer's text.

    The strip is whatever sits between the title and 📊 — HK's
    `恒指 24,321 ▲1.07%  恒科 4,130 ▲1.70%`; US has none."""
    lines = (block or '').splitlines()
    title = lines[0].strip() if lines else ''
    book = next((line.strip() for line in lines if line.strip().startswith('📊')), '')
    risk = next((line.strip() for line in lines if line.strip().startswith('📉')), '')
    table = [line for line in lines if line.strip().startswith('|') and line.strip().endswith('|')]
    strip = []
    for line in lines[1:]:
        if line.strip().startswith(('📊', '|')):
            break
        if line.strip():
            strip.append(line.strip())
    return {'title': title, 'strip': strip, 'book': book, 'risk': risk, 'table': table}


def title_line(title: str) -> str:
    """`🇺🇸 美股盯盘 | 10/19 11:04 ET` → `**🇺🇸 美股盯盘 · 10/19 11:04 ET**`.

    Shared by every chat card (intraday, reports, brief): a WeChat bubble does
    not render `#` headings, only bold."""
    title = title.replace(' | ', ' · ').replace('｜', ' · ').strip()
    return f'**{title}**' if title else ''


# Labels shortened for a 318px bubble; the numbers are untouched.
_SUMMARY_LABELS = {'亏损持仓': '亏损', '杠杆ETF敞口': '杠杆', '2x杠杆敞口': '2x杠杆'}


def table(header, rows, first='---:') -> list[str]:
    """A markdown table, numbers right-aligned (`first` aligns column one).

    WeChat renders it; Telegram's channel turns it into an aligned code block
    (`channels.telegram.markdown.tables = code`, padded by East Asian width),
    the same way the holdings table already arrives."""
    align = [first] + ['---:'] * (len(header) - 1)
    return [f"| {' | '.join(header)} |", f"|{'|'.join(align)}|",
            *(f"| {' | '.join(row)} |" for row in rows)]


SUMMARY_COLUMNS = ('市值', '浮亏', '已实现', '亏损', '杠杆')


def leg_summary_lines(currency, values, *, day_label='今日'):
    """One currency header and six cells, with the session P&L first."""
    prefix = str(day_label).strip() if day_label is not None else ''
    header = f"{prefix or '今日'} {currency}".strip()
    return ['', *table((header, *SUMMARY_COLUMNS), [values])]


def _is_finite_num(value) -> bool:
    return type(value) in (int, float) and isfinite(value)


def summary_lines(summary=None, risk='') -> list[str]:
    """Render structured account summary dict as a one-row Markdown table, today first.

    Accepts a structured dict produced by `hk_analysis.build_wechat_payload`,
    `us_analysis.build_wechat_payload`, or `_harness_common.account_summary_from_book`:
    `currency`, `today_pnl`, `market_value`, `total_pnl`, `total_pnl_pct`,
    `realized_pnl`, `loss_count`, `active_count`, `leverage_label`, `leverage_pct`.
    The row carries no `$` or `**`; the leading `今日 <CUR>` header names currency once.
    """
    if not isinstance(summary, dict) or not summary:
        return []
    currency = _safe_str(summary.get('currency'))
    header, row = [], []
    if 'today_pnl' in summary:
        header.append(f'今日 {currency}'.strip())
        today = summary.get('today_pnl')
        row.append(report_metrics.money(today, digits=0, sign=True)
                   if _is_finite_num(today) else '—')
    if 'market_value' in summary and _is_finite_num(summary.get('market_value')):
        header.append('市值')
        row.append(report_metrics.money(summary.get('market_value'), digits=0))
    if 'total_pnl' in summary and summary.get('total_pnl') is not None:
        pnl = summary.get('total_pnl')
        pnl_pct = summary.get('total_pnl_pct')
        if _is_finite_num(pnl):
            label = '浮亏' if pnl < 0 else '浮盈'
            val = report_metrics.money(pnl, digits=0, sign=True)
            if _is_finite_num(pnl_pct):
                val += f'（{report_metrics.pct(pnl_pct, digits=1)}）'
            header.append(label)
            row.append(val)
    if summary.get('realized_pnl') is not None:
        real = summary.get('realized_pnl')
        if _is_finite_num(real):
            header.append('已实现')
            row.append(report_metrics.money(real, digits=0, sign=True))
    loss_count = summary.get('loss_count')
    active_count = summary.get('active_count')
    if _is_nonneg_int(loss_count) and _is_nonneg_int(active_count):
        header.append('亏损')
        row.append(f'{loss_count}/{active_count}')
    lev_pct = summary.get('leverage_pct')
    if _is_finite_num(lev_pct):
        lev_label = _safe_str(summary.get('leverage_label')) or '杠杆'
        header.append(_SUMMARY_LABELS.get(lev_label, lev_label))
        row.append(report_metrics.pct(lev_pct, digits=0, sign=False))
    return ['', *table(header, [row])] if header else []


# ── sections ─────────────────────────────────────────────────────────────────

def order_tickers(open_orders) -> set[str]:
    """Tickers with an unfilled order line (`RKLX 清仓 10股｜开盘｜风控纪律`)."""
    return {line.partition(' ')[0] for line in open_orders}


def stop_is_action(name, *, ordered=(), held=()) -> bool:
    """Is a broken stop line one of today's questions? One rule for every card.

    Not when the ticker already has an order (that order is the answer), and
    not when today's plan holds the ticker: the analyzer's STOP is a cost-basis
    line, the plan has already weighed it, and listing it as a to-do is how
    2026-10-26's close card showed four 「止损线已破」 over prose that said 「不加
    不减」. A hard stop the plan holds is still owed; it is said under
    欠着的账 (`debt_rows`), from the risk ledger, not from this signal.
    """
    return name not in ordered and name not in held


def action_rows(*, p0_lines=(), open_orders=(), plan_trigger_rows=(), new_stops=(),
                standing_stops=(), held=()):
    """待你处理. `open_orders` are plan_surface order lines (`RKLX 清仓 10股｜开盘｜风控纪律`);
    `held` the tickers today's plan holds (`plans.plan_holds`)."""
    rows = [bullet(line.replace('P0：', '')) for line in p0_lines]
    rows += [bullet(line) for line in plan_trigger_rows]
    ordered = order_tickers(open_orders)
    for line in open_orders:
        name, _, rest = line.partition(' ')
        what, *how = rest.split('｜')
        how = [f'{h}单' if h in ('开盘', '收盘', '盘中') else h for h in how]
        # Everything under 待你处理 is unfilled by definition: no status chip.
        rows.append(bullet(f"{ticker(name)} {what} · {' · '.join(how or ['计划单'])}"))
    for name, detail in new_stops:
        if stop_is_action(name, ordered=ordered, held=held):
            rows.append(bullet(f"{ticker(name)} 跌破止损线{(' · ' + detail.strip('（）')) if detail else ''}"))
    standing = [t for t in standing_stops if stop_is_action(t, ordered=ordered, held=held)]
    if standing:
        rows.append(bullet('仍在止损线下：' + '、'.join(ticker(t) for t in standing)))
    return rows


# The rule each breach type enforces, in the reader's words (risk.py types).
_DEBT_RULE = {
    'hard_stop': '硬止损', 'leveraged_hard_stop': '硬止损', 'regime_delever': '降杠杆',
    'beta': 'β 超限', 'single_name': '单票集中', 'leveraged_exposure': '杠杆敞口',
    'factor_concentration': '因子集中',
}
HELD_BY_PLAN = '计划持有'


def debt_rows(debts, *, ordered=(), held=(), error=None) -> list[str]:
    """欠着的账: each open breach with no exit on record (`risk.open_debts`).

    Not today's order and not gone either (kcn 2026-10-26: 07226 had stood 74
    days with nothing recorded). Each row says the rule, how long it has stood
    and what today's card does about it; the last row names the three exits
    the ledger accepts. A ledger that did not read is said, not skipped.
    """
    if error:
        return [bullet(f'风控账本未读到（{error}），欠账未列')]
    rows = []
    for debt in debts or []:
        targets = debt.get('targets') or ([debt['ticker']] if debt.get('ticker') else [])
        subject = '、'.join(ticker(t) for t in targets) or ticker(debt.get('leg') or '账户')
        rule = _DEBT_RULE.get(debt.get('type'), '风控')
        text = f"{subject} {rule} · {debt.get('days_open', 0)} 天未结"
        if debt.get('decision_overdue') and debt.get('breach_id'):
            text += f" · `{debt['breach_id']}`"
        with_order = [t for t in targets if t in ordered]
        if with_order:
            text += f" · 出口：待你处理中 {'、'.join(with_order)} 的单"
        elif targets and all(t in held for t in targets):
            text += f' · 今日{HELD_BY_PLAN}'
        rows.append(bullet(text))
    if rows:
        rows.append(bullet('回复「风险待复查」查看编号，可确认承担、设到期豁免或请求重新评估。'))
    return rows


def mover_rows(movers, legs, news) -> list[str]:
    """One line per new mover: its move, the underlying, whether there is news."""
    legs = {leg['ticker']: leg for leg in legs or []}
    rows = []
    for name, pct in movers:
        bits = [f'**{name} {report_metrics.pct(pct, digits=1)}**'
                if pct is not None else ticker(name)]
        leg = legs.get(name)
        if leg:
            if leg.get('underlying_pct') is None:
                under = f"{leg['underlying']} 今日涨跌本档未取到"
            else:
                under = (f"{leg['underlying']} "
                         f"{report_metrics.pct(leg['underlying_pct'], digits=leg.get('decimals', 1))}")
                gap = leg.get('gap_pp')
                if gap is not None and abs(gap) >= LEVERAGE_GAP_PP:
                    under += f"（偏离 {report_metrics.points(gap, digits=1)}）"
            bits.append(under)
        status = ((news or {}).get(name) or {}).get('status')
        if status in ('no_recent_filing', 'no_recent_disclosure'):
            bits.append('无公告')
        elif status == 'found':
            bits.append('**有公告**')
        rows.append(bullet(' · '.join(bits)))
    return rows


def soft_event_rows(soft_events) -> list[str]:
    """Structured T+0 / observation-band change bullets from `soft_events`."""
    out = []
    for event in _iter_dicts(soft_events):
        code = _safe_str(event.get('ticker'))
        if not code:
            continue
        pct_str, label = _format_soft_event(event)
        if not label:
            continue
        suffix = f'（日内 {pct_str}）' if pct_str else ''
        out.append(bullet(f'{ticker(code)} {label}{suffix}'))
    return out


def _table(headers, rows):
    def line(cells):
        return '| ' + ' | '.join(str(c).replace('|', '｜').replace('\n', ' ') for c in cells) + ' |'

    return [line(headers), line(['---'] * len(headers)), *map(line, rows)] if rows else []


def _event_section(header, rows):
    """Separate Markdown tables from a heading or adjacent list."""
    lines = section(header, rows)
    out = []
    for line in lines:
        if out and (
            line.startswith('|') != out[-1].startswith('|')
            or (out[-1].startswith(BULLET) and line and not line.startswith((BULLET, '|')))
        ):
            out.append('')
        out.append(line)
    return out


_UNDERLYING_SHORT = {'HSTECH': '恒科'}
_T0_QUALITY_SHORT = {'偏高位（追高风险）': 'T+0 首观偏高位追高险'}


def _mover_note(leg, news_entry, *, short_underlying=False) -> str:
    bits = []
    if isinstance(leg, dict):
        underlying = _safe_str(leg.get('underlying'))
        if short_underlying and underlying in _UNDERLYING_SHORT:
            underlying = _UNDERLYING_SHORT[underlying]
        if underlying:
            pct = leg.get('underlying_pct')
            if pct is None:
                bits.append(f'{underlying} 今日涨跌本档未取到')
            elif type(pct) in (int, float) and isfinite(pct):
                raw_dec = leg.get('decimals', 1)
                decimals = raw_dec if type(raw_dec) is int and 0 <= raw_dec <= 6 else 1
                under = f'{underlying} {report_metrics.pct(pct, digits=decimals)}'
                gap = leg.get('gap_pp')
                if type(gap) in (int, float) and isfinite(gap) and abs(gap) >= LEVERAGE_GAP_PP:
                    under += f'（偏离 {report_metrics.points(gap, digits=1)}）'
                bits.append(under)
    status = (news_entry or {}).get('status') if isinstance(news_entry, dict) else None
    if status in ('no_recent_filing', 'no_recent_disclosure'):
        bits.append('无公告')
    elif status == 'found':
        bits.append('有公告')
    return ' · '.join(bits)


def _format_soft_event(event: dict) -> tuple[str | None, str]:
    """Map one structured soft-candidate event dict to `(pct_str, compact_label)`."""
    kind = _safe_str(event.get('kind'))
    if kind == 'soft_move':
        pct = event.get('pct_1d')
        pct_str = (report_metrics.pct(pct, digits=1)
                   if type(pct) in (int, float) and isfinite(pct) else None)
        label = '区间变档' if event.get('prior_bands') else '首入区间'
        return pct_str, label
    if kind == 't0_grade':
        grade = _safe_str(event.get('grade'))
        if not grade:
            return None, ''
        return None, (f'T+0→{grade}' if event.get('prior_grades') else f'T+0 {grade}')
    if kind == 't0_quality':
        grade = _safe_str(event.get('grade'))
        if grade in _T0_QUALITY_SHORT:
            return None, _T0_QUALITY_SHORT[grade]
        return None, (f'T+0 首入观察·{grade}' if grade else 'T+0 首入观察')
    if kind == 'near_20d_high':
        pct_h = event.get('pct_from_high')
        suffix = (f'（{report_metrics.pct(pct_h, digits=1)}）'
                  if type(pct_h) in (int, float) and isfinite(pct_h) else '')
        return None, f'首次进入距20日高 3% 内{suffix}'
    if kind == 'zscore_watch':
        z = event.get('zscore20')
        suffix = (f'（{report_metrics.compact_num(z)}）'
                  if type(z) in (int, float) and isfinite(z) else '')
        return None, f'20日z值首次到观察线{suffix}'
    if kind == 'add_side':
        label = _safe_str(event.get('label')) or _safe_str(event.get('band'))
        return None, (f'首次成为加仓侧候选（{label}）' if label else '首次成为加仓侧候选')
    return None, '首次进入边缘候选'


def _format_signal_badge(signal: dict) -> str:
    level = _safe_str(signal.get('level')).upper()
    if not level:
        return ''
    if level == 'STOP' and signal.get('held') is True:
        return f'STOP·{HELD_BY_PLAN}'
    return level


def change_groups(movers, legs, news, soft_changes=(), *, soft_events=None, signals=()):
    """Group deterministic intraday events into unified per-ticker structured rows.

    Consumes structured `movers`, `legs`, `news`, `signals`, and `soft_events`
    (identical path for both US and HK).
    """
    legs_by_ticker = {
        _safe_str(leg.get('ticker')): leg
        for leg in _iter_dicts(legs)
        if _safe_str(leg.get('ticker'))
    }
    news_map = news if isinstance(news, dict) else {}
    groups = {}
    for name, pct in movers or ():
        code = _safe_str(name)
        if not code:
            continue
        pct_str = (report_metrics.pct(pct, digits=1)
                   if type(pct) in (int, float) and isfinite(pct) else '—')
        note = _mover_note(legs_by_ticker.get(code), news_map.get(code), short_underlying=True)
        groups[code] = [pct_str, [], note]

    for sig in _iter_dicts(signals):
        code = _safe_str(sig.get('ticker'))
        badge = _format_signal_badge(sig)
        if not code or not badge:
            continue
        row = groups.setdefault(code, ['—', [], ''])
        if badge not in row[1]:
            row[1].append(badge)

    for event in _iter_dicts(soft_events):
        code = _safe_str(event.get('ticker'))
        if not code:
            continue
        pct_str, label = _format_soft_event(event)
        row = groups.setdefault(code, ['—', [], ''])
        if pct_str and row[0] in ('—', pct_str):
            row[0] = pct_str
        if label and label not in row[1]:
            row[1].append(label)

    extra = [
        bullet(s.strip()) for s in (soft_changes or ())
        if soft_events is None and isinstance(s, str) and s.strip()
    ]
    return groups, extra


OBSERVATION_HEADER = '变化/风险'


def _format_radar_pair(high, pct) -> str:
    prior = (report_metrics.compact_num(high)
             if type(high) in (int, float) and isfinite(high) else '—')
    if type(pct) in (int, float) and isfinite(pct):
        distance = report_metrics.distance(pct, digits=1)
    else:
        distance = '—'
    return '—' if prior == distance == '—' else f'{prior}/{distance}'


def _legacy_compact_event(event: str) -> str:
    """Quarantined label shortening for direct legacy `observation_table` callers."""
    return (event.replace('首入观察·偏高位/追高风险', '首观偏高位追高险')
            .replace('首入观察区间', '首入区间')
            .replace('观察区间变档', '区间变档')
            .replace('T+0 转为', 'T+0→'))


def _legacy_compact_note(note: str) -> str:
    """Quarantined label shortening for direct legacy `observation_table` callers."""
    return re.sub(r'^HSTECH (?=[+-])', '恒科', note)


def observation_table(book, groups, radar, conflicts, limit, holdings=None):
    """Only suppress a reading when the same ticker and value are visible.

    Unified 4-column table for both US and HK intraday cards:
    `代码 | 变化/风险 | 前高/距% | z`. Uses structured `holdings` and
    `radar['rows']` / `radar['levels']` when provided.
    """
    use_structured = holdings is not None
    structured_quotes = {}
    if use_structured:
        for row in _iter_dicts(holdings):
            code = _safe_str(row.get('ticker'))
            if not code:
                continue
            structured_quotes[code] = (row.get('price'), row.get('pct_1d'))

    quotes = {}
    if not use_structured and book:
        header = [cell.strip() for cell in book[0].strip('|').split('|')]
        for line in book[2:]:
            row = dict(zip(header, map(str.strip, line.strip('|').split('|')), strict=False))
            quotes[row.get('代码')] = row

    def matches(name, field, expected):
        if use_structured:
            if name not in structured_quotes:
                return False
            price, pct_1d = structured_quotes[name]
            if field == '今日':
                return (type(pct_1d) in (int, float) and isfinite(pct_1d)
                        and report_metrics.pct(pct_1d, digits=1) == expected)
            return type(price) in (int, float) and isfinite(price) and float(price) == expected
        value = quotes.get(name, {}).get(field, '')
        try:
            if field == '今日':
                return (value.endswith('%')
                        and report_metrics.pct(float(value[:-1]), digits=1) == expected)
            return float(value) == expected
        except ValueError:
            return False

    details = {}
    for name, (pct, events, note) in groups.items():
        info = []
        if pct != '—' and not matches(name, '今日', pct):
            info.append('今日' + pct)
        for event in events:
            info.append(event if use_structured else _legacy_compact_event(event))
        if note:
            info.append(note if use_structured else _legacy_compact_note(note))
        details[name] = info or ['异动']
    candidates = (radar or {}).get('rows') or [] if isinstance(radar, dict) else []
    levels = (radar or {}).get('levels') or {} if isinstance(radar, dict) else {}
    visible = candidates[:limit]
    states = [r.get('state_zh') or r.get('state') or '—' for r in visible]
    common = states[0] if len(states) > 1 and len(set(states)) == 1 else ''
    readings = {}
    for item, label in zip(visible, states, strict=True):
        name = item.get('label')
        price, high = item.get('close'), item.get('prior_20d_high')
        pct, z = item.get('pct_from_high'), item.get('zscore20')
        info = details.setdefault(name, []).copy()
        if not common:
            info.append(label)
        held = [t for t in item.get('holdings') or [name] if t in conflicts]
        if held:
            info.insert(0, '⚠️' + ('' if held == [name] else '/'.join(held)))
        if price is None or not matches(name, '现价', price):
            info.append(f'@{report_metrics.compact_num(price)}'
                        if price is not None else '@—')
        score = (report_metrics.plain_num(z, digits=2)
                 if type(z) in (int, float) and isfinite(z) else '—')
        pair = _format_radar_pair(high, pct)
        readings.setdefault(name, []).append((' '.join(info) or '—', pair, score))

    lines = []
    if common:
        lines.append(f'雷达均为{common}，同价见持仓')
    rows = []
    for name, info in details.items():
        if name in readings:
            for reading in readings[name]:
                rows.append((name, *reading))
        else:
            lvl = levels.get(name) if isinstance(levels, dict) else None
            pair = (_format_radar_pair(lvl.get('prior_20d_high'), lvl.get('pct_from_high'))
                    if isinstance(lvl, dict) else '—')
            rows.append((name, ' '.join(info), pair, '—'))
    lines.extend(_table(('代码', OBSERVATION_HEADER, '前高/距%', 'z'), rows))
    if len(candidates) > limit:
        lines.append(bullet(f'另有 {len(candidates) - limit} 条'))
    return lines


def plan_summary(stances, *, bullet_alerts=True):
    """Group structured stance entries (`plans.stance_entries`) into alerts + compact note."""
    by_ticker, alerts = {}, []
    for item in stances or ():
        if isinstance(item, dict):
            group_key = _safe_str(item.get('group_key'))
            name = _safe_str(item.get('ticker'))
            detail = _safe_str(item.get('detail'))
            line = _safe_str(item.get('line')) or (f'{name} {detail}'.strip() if name else detail)
            if group_key and name and detail:
                by_ticker.setdefault(name, {})[detail] = None
            elif line:
                alerts.append(bullet(line) if bullet_alerts else line)
        elif isinstance(item, str) and item.strip():
            line = item.strip()
            alerts.append(bullet(line) if bullet_alerts else line)
    grouped = {}
    for name, details in by_ticker.items():
        grouped.setdefault('，'.join(details), []).append(name)
    summary = '；'.join('/'.join(names) + ' ' + detail for detail, names in grouped.items())
    return alerts, bullet('计划：' + summary) if summary else ''


def setup_rows(setups) -> list[str]:
    rows = []
    for row in (setups or {}).get('rows') or []:
        if row.get('entry_price') is None:
            continue
        name = row.get('label_zh') or row.get('setup_id')
        text = f"{ticker(row['label'])} {name} · 收盘站稳 {level(row['entry_price'])}"
        if row.get('invalidation_price') is not None:
            text += f" · 破 {level(row['invalidation_price'])} 作废"
        rows.append(bullet(text))
    return rows


def section_rows(block_text: str) -> list[str]:
    """Rows of an older `◆`-style section (header dropped) as list items."""
    rows = []
    for line in (block_text or '').splitlines()[1:]:
        text = line.strip().lstrip('◆·').strip()
        if text:
            rows.append(bullet('｜'.join(part.strip() for part in text.split('|'))))
    return rows


def _review_stamp(value):
    """Display ledger timestamps in the reader's timezone, without changing deadlines."""
    from datetime import datetime
    from clawock.sessions import HKT
    if not value:
        return '未知'
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if len(value) == 10:
            return stamp.strftime('%m/%d') + '（UTC 日）'
        if stamp.tzinfo is None:
            return '时区未知'
        return stamp.astimezone(HKT).strftime('%m/%d %H:%M') + ' 港时'
    except (ValueError, TypeError, AttributeError):
        return '未知'


def risk_notice(item):
    subject = ticker(item.get('ticker') or item.get('leg') or '账户')
    due = item.get('review_at')
    when = f' · 复查 {_review_stamp(due)}' if due else ''
    rule = _DEBT_RULE.get(item.get('type'), '风控')
    overdue = ' · 处置已逾期' if item.get('decision_overdue') else ''
    days_open = item.get('days_open')
    age = f' · {days_open} 天未结' if _is_nonneg_int(days_open) and days_open else ''
    reason = _safe_str(item.get('reason')) or '待复查'
    if item.get('acknowledged') and item.get('state') != 'watch':
        reason += ' · 已确认承担'
    severity = ' · 严重' if item.get('severity') == 'critical' else ''
    return bullet(f"{subject} {rule}{severity} · {reason}{age}{overdue}{when}")


def risk_review_section(view):
    if not isinstance(view, dict) or view.get('status') != 'ok':
        return section('**风险待复查**', [bullet('风控账本未读到，待复查事项未知')])
    rows = [risk_notice(item) for item in _iter_dicts(view.get('notices'))]
    if view.get('notice_omitted'):
        rows.append(bullet(f"另有 {view['notice_omitted']} 项状态变化。"))
    if rows:
        rows.append(bullet('回复「风险待复查」查看编号和处置选项。'))
    return section('**风险待复查**', rows)


def review_sections(session_review=None, risk_followups=None, *, compact=False, execution_summary=None) -> list[str]:
    """Deterministic recap/review blocks shared by intraday and report cards."""
    lines = []
    if session_review is not None:
        view = session_review
        rows = []
        if view.get('plan_status') != 'ok':
            rows.append(bullet('本交易日盘前计划未读到，无法对照；不沿用其他日期计划'))
        else:
            day = view.get('session', '').partition(':')[2]
            if not compact:
                rows.append(bullet(f'对照 {day} 盘前计划（当前版本）'))
            counts = view['counts']
            if execution_summary:
                rows.append(bullet(execution_summary))
            elif compact:
                totals = '，'.join(f'{label} {counts[key]}' for key, label in (
                    ('unknown', '待核验'), ('followed', '已执行'), ('not_followed', '已记未执行'))
                    if counts[key])
                if totals:
                    rows.append(bullet('执行账：' + totals))
            elif any(counts[key] for key in ('followed', 'not_followed', 'unknown')):
                rows.append(bullet(f"执行账记录：已执行 {counts['followed']}，已记未执行 {counts['not_followed']}，"
                                   f"待核验 {counts['unknown']}"))
            changes = [r for r in view.get('rows', []) if r['execution'] in {'followed', 'not_followed'}]
            if changes:
                labels = {'followed': '已执行', 'not_followed': '已记未执行'}
                rows.append(bullet('；'.join(f"{ticker(r['ticker'])} {labels[r['execution']]}" for r in changes[:3])
                                   + ('（仅列前三项）' if len(changes) > 3 else '')))
            if view.get('execution_status') != 'ok':
                rows.append(bullet('执行账未读到，不能确认是否成交'))
            hits = view.get('current_triggers') or []
            if hits:
                rows.append(bullet('当前行情满足盘前价格条件：' + '、'.join(ticker(t) for t in hits[:3])
                                   + ('等' if len(hits) > 3 else '') + '（触价不等于成交）'))
            elif not compact:
                rows.append(bullet('本档无已验证的盘前价格条件命中，不代表盘中从未触发'))
        if view.get('intraday_status') == 'ok':
            signals = view.get('observed_signals') or []
            if signals and not compact:
                names = sorted({r['ticker'] for r in signals})
                rows.append(bullet('盘中已报信号：' + '、'.join(ticker(t) for t in names[:3])
                                   + ('等' if len(names) > 3 else '') + '（历史观察，不代表当前仍触发）'))
        else:
            rows.append(bullet('本交易日盘中送达记录未取得，无法回顾已报信号'))
        if view.get('omitted') or view.get('trigger_omitted') or view.get('signal_omitted'):
            rows.append(bullet('摘要仅列部分，完整记录见当日计划、执行账与盘中记录'))
        lines += section('**盘前至本档**', rows)
    if risk_followups is not None:
        view = risk_followups
        if not isinstance(view, dict):
            return lines + section('**风险待复查**', [bullet('风控账本未读到，待复查事项未知')])
        if 'notices' in view:
            return lines + risk_review_section(view)
        if view.get('status') != 'ok':
            rows = [bullet('风控账本未读到，待复查事项未知')]
        else:
            rows = []
            for item in list(_iter_dicts(view.get('rows')))[:3]:
                subject = ticker(item.get('ticker') or item.get('leg') or '账户')
                due = item.get('review_at')
                when = f" · 复查 {_review_stamp(due)}" if due else ''
                rows.append(bullet(f"{subject} {_safe_str(item.get('reason')) or '待复查'}{when}"))
            remaining = max(0, (view.get('total') if _is_nonneg_int(view.get('total')) else 0) - len(rows))
            if remaining:
                rows.append(bullet(f'另有 {remaining} 项，可问「风险待复查」查看'))
            if not rows:
                rows = [bullet('账本当前没有未结风险项')]
            stamp = _review_stamp(view.get('ledger_updated_at'))
            rows.append(bullet(f'账本核对于 {stamp}；复查事项不是新的买卖指令'))
        lines += section('**风险待复查**', rows)
    return lines


def render(*, analyzer: str, health=(), action=(), recommendation='', debts=(), changes=(),
           watch=(), add_side=(), session_review=None, risk_followups=None,
           compact=False, plan_note='', observations=None,
           account_summary=None, index_strip=None, holdings_table=None) -> str:
    parts = split_analyzer(analyzer)
    lines = [title_line(parts['title'])]
    lines += summary_lines(account_summary)
    strip = list(index_strip) if index_strip is not None else parts['strip']
    if strip:
        lines += ['', *strip]
    tbl = list(holdings_table) if holdings_table is not None else parts['table']
    if tbl:
        lines += ['', *tbl]
    health = [line for line in health if line]
    if health and not compact:
        lines += ["", *health]
    if compact:
        lines += section(ACTION, action)
        lines += review_sections(session_review, risk_followups, compact=True)
    lines += section(DEBTS, debts)
    if observations:
        changes = [*changes, *observation_table(tbl, *observations)]
    lines += _event_section(CHANGES, changes or [bullet('本档无新变化')])
    if not compact:
        lines += review_sections(session_review, risk_followups)
    lines += _event_section(WATCH, watch)
    lines += section(ADD_SIDE, add_side)
    if plan_note:
        lines += ['', plan_note]
    if not compact:
        lines += section(ACTION, action)
    if recommendation:
        lines += ['', recommendation]
    if health and compact:
        lines += ['', *health]
    return '\n'.join(lines)


_HEALTH_PREFIXES = (
    '⛔ 资讯缺口', '⛔ 一级源降级', '⛔ 数据降级',
    '△ SEC直连降级、镜像已检查：', '△ 一级源部分降级、镜像已检查：',
)


def health_footer(card: str) -> str:
    """Move standalone source warnings below judgment, before usage metadata."""
    body, warnings = [], []
    for line in card.split('\n'):
        if line.strip().startswith(_HEALTH_PREFIXES):
            warnings.append(line.strip())
        elif line or not warnings or (body and body[-1]):
            body.append(line)
    if not warnings:
        return card
    # Separate quote paragraphs so Markdown soft breaks cannot merge warnings.
    footer = '\n>\n'.join(quote(line) for line in warnings)
    return '\n'.join(body).rstrip() + '\n\n---\n\n' + footer


def trigger_text(item: str) -> str:
    """A checked 下一触发 item in card style: leading ticker bold, levels as code."""
    item = re.sub(r'^([A-Z0-9]{2,6})(?=\s)', r'**\1**', item.strip())
    return re.sub(r'(?<![A-Za-z0-9_.`+*-])(\d+(?:,\d{3})*(?:\.\d+)?)(?![A-Za-z0-9_.%`*])', r'`\1`', item)


def split_action_tail(card: str) -> tuple[str, str]:
    """Lift the trailing 待你处理 section (plus the T+0 recommendation right
    after it) out of a card, so the caller can append it below the judgment.

    kcn 2026-12-02: 待你处理 no longer opens the card; it sits at the bottom.
    `render()` puts it last in the block, and the postflight joins the model's
    我的看法 after the block — this split lets the message end with the action
    items instead of leaving them mid-message. Only the trailing section moves;
    a card whose 待你处理 is not last is returned unchanged.
    """
    lines = card.split('\n')
    if ACTION not in lines:
        return card, ''
    at = lines.index(ACTION)
    if any(line.strip() for line in lines[at + 1:] if line.strip() and
           not line.strip().startswith(BULLET) and not line.startswith('#')):
        return card, ''
    tail = '\n'.join(lines[at:]).strip('\n')
    head = '\n'.join(lines[:at]).rstrip()
    return head, tail


def quote(text: str) -> str:
    """Every line of `text` inside one blockquote (blank lines kept as `>`)."""
    return '\n'.join(f'> {line}' if line.strip() else '>' for line in text.strip().split('\n'))


def add_watch_rows(card: str, rows) -> str:
    """Append rows to **接下来盯**, creating it before 加仓侧 / the end."""
    rows = [row for row in rows if row]
    if not rows:
        return card
    lines = card.split('\n')
    if WATCH in lines:
        at = lines.index(WATCH) + 1
        while at < len(lines) and lines[at].startswith(BULLET):
            at += 1
        if at + 1 < len(lines) and not lines[at] and lines[at + 1].startswith('|'):
            at += 1
            while at < len(lines) and lines[at].startswith('|'):
                at += 1
            rows = ['', *rows]
        lines[at:at] = rows
        return '\n'.join(lines)
    at = lines.index(ADD_SIDE) - 1 if ADD_SIDE in lines else len(lines)
    lines[at:at] = ['', WATCH, *rows]
    return '\n'.join(lines)


# ── open / close reports ─────────────────────────────────────────────────────

SIGNALS = '**信号**'
NEWS = '**新闻**'


def _extract_block_table_and_health(block: str) -> tuple[list[str], list[str], list[str]]:
    """Extract pre-rendered Markdown table lines, source-health notices, and plain lines."""
    tbl: list[str] = []
    health: list[str] = []
    plain: list[str] = []
    for raw in (block or '').splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith('|') and line.endswith('|'):
            tbl.append(raw)
        elif line.startswith(_HEALTH_PREFIXES):
            health.append(line)
        else:
            plain.append(line)
    return tbl, health, plain


# `▎情绪面｜正文…` (US) or `▎情绪面` alone on its line (HK).
_PROSE_LABEL = re.compile(r'▎\s*([^｜|：:\s]+)[｜|：:\s]*(.*)$')


_STRAY_ACK_SPACE = re.compile(r'([。；，：！？])\s+(?=[\u4e00-\u9fff])')
_EMPTY_PARENS_CLEAN = re.compile(r'（\s*）|\(\s*\)')
_DOUBLE_COLON_INHERITED = re.compile(r'：\s*([A-Z0-9]{2,6})\s*的消息：(?=《)')


def _clean_prose_line(line: str) -> str:
    """Remove residual spacing/punctuation glitches left after token expansion."""
    cleaned = re.sub(r'^(\s*)(\d+)\)\s*', r'\1\2. ', line)
    while cleaned.startswith(('- - ', '- • ', '• - ', '• • ')):
        cleaned = cleaned[2:]
    cleaned = _EMPTY_PARENS_CLEAN.sub('', cleaned)
    cleaned = _DOUBLE_COLON_INHERITED.sub(r'：（\1）', cleaned)
    cleaned = _STRAY_ACK_SPACE.sub(r'\1', cleaned)
    # Collapse accidental double spaces inside prose (preserve leading indent).
    lead = len(cleaned) - len(cleaned.lstrip(' '))
    body = re.sub(r' {2,}', ' ', cleaned[lead:]).rstrip()
    return (' ' * lead) + body


def prose_markdown(prose: str) -> str:
    """The model's report prose: each ▎ marker becomes a small bold label on
    its own line with the paragraph under it plain, and `1)` lists become `1.`.

    kcn 2026-10-20 「太多加粗了」: bolding the whole ▎ line turned four
    paragraphs of the close report into solid bold.
    Keep spacing identical to `section()` (one blank line before each bold
    heading, zero blank lines between heading and first content line, no
    consecutive blank lines)."""
    out: list[str] = []
    just_headed = False
    for line in (prose or '').strip().split('\n'):
        stripped = line.strip()
        heading_clean = re.sub(r'^(?:#{1,6}\s+|\*\*)', '', stripped)
        if heading_clean.startswith('▎'):
            heading_clean = heading_clean.rstrip('*').strip()
            match = _PROSE_LABEL.match(heading_clean)
            if match:
                while out and not out[-1].strip():
                    out.pop()
                if out:
                    out.append('')
                out.append(f'**{match.group(1)}**')
                inline = _clean_prose_line(match.group(2)) if match.group(2) else ''
                if inline:
                    out.append(inline)
                    just_headed = False
                else:
                    just_headed = True
            continue
        if not stripped:
            if just_headed or not out or not out[-1].strip():
                continue
            out.append('')
            continue
        just_headed = False
        cleaned = _clean_prose_line(line)
        if cleaned.strip():
            out.append(cleaned)
    return '\n'.join(out).strip()


def prose_points(text: str, *, bullets: bool = True) -> str:
    """Keep short copy and existing Markdown intact. Never summarize a claim."""
    result = []
    for line in text.split('\n'):
        if (len(line) < 48 or line.startswith(('|', '>', '-', '*', '#', ' ', *_HEALTH_PREFIXES))
                or re.match(r'\d+[.)] ', line)):
            result.append(line)
        else:
            parts = re.split(r'(?<=[。！？])(?=[^”’」』）】。！？])', line)
            result.extend(bullet(part) if bullets else part for part in parts)
    return '\n'.join(result)


def _holding_quotes(table):
    rows = [[cell.strip() for cell in line.strip().strip('|').split('|')] for line in table]
    if not rows or rows[0][:1] != ['代码'] or not {'现价', '今日'} <= set(rows[0]):
        return {}
    price, day = rows[0].index('现价'), rows[0].index('今日')
    return {row[0]: (row[price], row[day]) for row in rows[2:] if len(row) == len(rows[0])}


def _same_quote(held, price, change):
    from decimal import Decimal, InvalidOperation
    if not held or not held[1].endswith('%'):
        return False
    try:
        return Decimal(held[0]) == Decimal(price) and Decimal(held[1][:-1]) == Decimal(change)
    except InvalidOperation:
        return False


_PEER_TAGS = (' 同业排名 ', ' 同业仅自身：', ' 同业参考：')

# ── Structured action / risk table rendering (primary path) ──────────────────
# Render **操作建议与风险提示** directly from structured report-context objects
# (`plan_context`, `holding_policies`, `risk_followups`, `risk_debts`,
# `strategy_conflicts`). Never parse prose strings with regex to infer plan
# action, condition, execution status, or risk age/review dates.

_PLAN_CONDITIONS = {
    'open': '开盘',
    'close': '收盘',
    'manual': '手动确认',
    'event': '事件触发',
    'index_breakdown': '指数破位',
    'always': '随时',
    'price_above': '价格≥',
    'price_below': '价格≤',
}
_EXECUTION_STATUS = {
    'unknown': '未回填',
    'pending': '待执行',
    'followed': '已执行',
    'not_followed': '已记未执行',
    'partial': '部分执行',
    'cancelled': '已取消',
    'expired': '已过期',
}
_ACTIVE_ACTION_LABELS = {
    'add_only_on_trigger': '触发加仓',
    'add_on_breakout': '突破加仓',
    't_only': '做T',
}
_CONFLICT_LABELS = {
    'open reduce plan conflicts with current intraday strategy': '旧减仓计划与现行持仓策略冲突，待复核',
}
_HARD_STOP_TYPES = frozenset({'hard_stop', 'leveraged_hard_stop'})
_CLOSED_RISK_STATES = frozenset({'closed', 'resolved'})


def _safe_str(value) -> str:
    return value.strip() if isinstance(value, str) else ''


def _is_nonneg_int(value) -> bool:
    return type(value) is int and value >= 0


def _iter_dicts(items):
    if not isinstance(items, (list, tuple)):
        return
    for item in items:
        if isinstance(item, dict):
            yield item


def _debt_targets(debt: dict) -> list[str]:
    raw_targets = debt.get('targets')
    if isinstance(raw_targets, (list, tuple)):
        targets = [_safe_str(t) for t in raw_targets if _safe_str(t)]
        if targets:
            return targets
    subject = _safe_str(debt.get('ticker')) or _safe_str(debt.get('leg'))
    return [subject] if subject else ['账户']


def _canonical_risk_type(risk_type) -> tuple[str, str]:
    raw = _safe_str(risk_type)
    if raw in _HARD_STOP_TYPES:
        return 'hard_stop', '硬止损'
    return raw or 'unknown', _DEBT_RULE.get(raw, '风控')


def _shown_risk_notices(risk_followups) -> dict:
    """Structured index of risk items already rendered in top **风险待复查**."""
    index = {'ids': set(), 'keys': set(), 'rule_keys': set(), 'legacy_keys': set()}
    if not isinstance(risk_followups, dict) or risk_followups.get('status') != 'ok':
        return index
    if 'notices' not in risk_followups:
        return index
    for item in _iter_dicts(risk_followups.get('notices')):
        subject = _safe_str(item.get('ticker')) or _safe_str(item.get('leg')) or '账户'
        rule_key, rule_label = _canonical_risk_type(item.get('type'))
        days = item.get('days_open') if _is_nonneg_int(item.get('days_open')) else None
        due = _safe_str(item.get('review_at'))
        breach_id = _safe_str(item.get('breach_id'))
        if breach_id:
            index['ids'].add(breach_id)
        index['keys'].add((subject, rule_key, days, due))
        index['rule_keys'].add((subject, rule_key))
        index['legacy_keys'].add((subject, rule_label, days, due))
    return index


def _normalize_shown_risks(shown_risks, risk_followups=None) -> dict:
    if isinstance(shown_risks, dict) and {'ids', 'keys', 'rule_keys', 'legacy_keys'} <= set(shown_risks):
        return shown_risks
    if shown_risks:
        index = {'ids': set(), 'keys': set(), 'rule_keys': set(), 'legacy_keys': set()}
        for item in shown_risks:
            if isinstance(item, tuple) and len(item) == 4:
                subject, rule_label, days, due = item
                index['legacy_keys'].add((subject, rule_label, days, due))
        return index
    return _shown_risk_notices(risk_followups)


def _has_structured_plan(plan_context, holding_policies, strategy_conflicts) -> bool:
    if isinstance(plan_context, dict):
        if plan_context.get('error') or plan_context.get('open_add_gate_error'):
            return False
        if isinstance(plan_context.get('open'), list):
            return True
    if isinstance(holding_policies, dict) and any(
            isinstance(p, dict) and p.get('forbid_reduce_advice') is True
            for p in holding_policies.values()):
        return True
    if isinstance(strategy_conflicts, (list, tuple)) and any(
            isinstance(c, dict) and _safe_str(c.get('ticker'))
            for c in strategy_conflicts):
        return True
    return False


def _followups_usable(risk_followups) -> bool:
    if not isinstance(risk_followups, dict):
        return False
    status = risk_followups.get('status')
    if status is not None and status != 'ok':
        return False
    return isinstance(risk_followups.get('rows'), list)


def _has_structured_risk(risk_followups, risk_debts) -> bool:
    if _followups_usable(risk_followups):
        return True
    return isinstance(risk_debts, (list, tuple))


def _format_plan_condition(row: dict) -> str:
    cond = _safe_str(row.get('condition'))
    detail = _safe_str(row.get('condition_detail'))
    if cond in ('price_above', 'price_below'):
        prefix = _PLAN_CONDITIONS[cond]
        price = report_metrics.positive_price(row.get('condition_price'))
        if price:
            return prefix + price
        return detail or prefix
    if cond in _PLAN_CONDITIONS:
        return _PLAN_CONDITIONS[cond]
    if detail:
        return detail
    return cond


def _format_execution_status(row: dict) -> str:
    raw = _safe_str(row.get('execution_status'))
    if not raw:
        return _EXECUTION_STATUS['unknown']
    return _EXECUTION_STATUS.get(raw, raw)


def _hard_stop_tickers(risk_debts, risk_followups) -> set[str]:
    tickers: set[str] = set()
    for debt in _iter_dicts(risk_debts):
        if _safe_str(debt.get('type')) in _HARD_STOP_TYPES:
            tickers.update(_debt_targets(debt))
    if _followups_usable(risk_followups):
        for row in _iter_dicts(risk_followups.get('rows')):
            if (_safe_str(row.get('type')) in _HARD_STOP_TYPES
                    and _safe_str(row.get('state')) not in _CLOSED_RISK_STATES):
                code = _safe_str(row.get('ticker'))
                if code:
                    tickers.add(code)
    return tickers


def _build_structured_plans(plan_context, holding_policies, risk_debts,
                            risk_followups, strategy_conflicts, summarized=(), *,
                            metrics=None, action_echoes=None) -> dict[str, list[dict]]:
    plans: dict[str, list[dict]] = {}
    policies = holding_policies if isinstance(holding_policies, dict) else {}
    hard_stops = _hard_stop_tickers(risk_debts, risk_followups)

    def add_entry(code: str, text: str, *, is_hard_stop: bool = False, prepend: bool = False):
        items = plans.setdefault(code, [])
        if any(item['text'] == text for item in items):
            return
        entry = {'text': text, 'is_hard_stop': is_hard_stop}
        if prepend:
            items.insert(0, entry)
        else:
            items.append(entry)

    plan_ok = (isinstance(plan_context, dict)
               and not plan_context.get('error')
               and not plan_context.get('open_add_gate_error'))
    today = _safe_str(plan_context.get('plan_date')) if plan_ok else ''
    open_rows = plan_context.get('open') if plan_ok else None
    for index, row in enumerate(open_rows if isinstance(open_rows, (list, tuple)) else ()):
        if not isinstance(row, dict):
            continue
        code = _safe_str(row.get('ticker'))
        action = _safe_str(row.get('action'))
        if not code or not action:
            continue
        policy = policies.get(code)
        forbidden = isinstance(policy, dict) and policy.get('forbid_reduce_advice') is True
        if (code, action) in summarized:
            continue
        if action == 'hold_and_watch':
            add_entry(code, '今日计划持有观察')
            continue
        if action == 'watch':
            add_entry(code, '今日保留现金，观察不下单')
            continue
        shares = report_metrics.positive_shares(row.get('shares'))
        cond = _format_plan_condition(row)
        exec_status = _format_execution_status(row)
        row_date = _safe_str(row.get('plan_date'))
        if action in ('cut', 'trim_on_rebound', 'reduce'):
            is_stop = (action == 'cut'
                       and _safe_str(row.get('driven_by')) == 'risk_rule'
                       and code in hard_stops
                       and not forbidden)
            what = f'减仓{shares}股' if shares else ('清仓' if action == 'cut' else '减仓')
            parts = ['硬止损已触发', what] if is_stop else [f'计划{what}']
        elif action in _ACTIVE_ACTION_LABELS:
            is_stop = False
            label = _ACTIVE_ACTION_LABELS[action]
            parts = [f'{label}{shares}股' if shares else label]
        else:
            is_stop = False
            parts = [f'计划{action}{shares}股' if shares else f'计划{action}']
        if action_echoes is not None and (metric := (metrics or {}).get(f'/ctx/plan_context/open/{index}/pct')):
            sentence, name, value = metric
            parts.append(f'{name} {value}')
            action_echoes.add(sentence)
        if cond:
            parts.append(f'条件为{cond}')
        parts.append(f'执行状态{exec_status}')
        if today and row_date and row_date != today:
            parts.append(f'{row_date} 挂起')
        add_entry(code, ' · '.join(parts), is_hard_stop=is_stop)

    for code, policy in policies.items():
        clean = _safe_str(code)
        if clean and isinstance(policy, dict) and policy.get('forbid_reduce_advice') is True:
            add_entry(clean, '按策略不提供减仓建议', prepend=True)

    for conflict in _iter_dicts(strategy_conflicts):
        code = _safe_str(conflict.get('ticker'))
        if not code:
            continue
        issue = _safe_str(conflict.get('issue'))
        add_entry(code, _CONFLICT_LABELS.get(issue, '计划与持仓策略冲突，待复核'))

    return plans


def _build_structured_risks(risk_followups, risk_debts) -> dict[str, list[dict]]:
    risks: dict[str, list[dict]] = {}
    if _followups_usable(risk_followups):
        for row in _iter_dicts(risk_followups.get('rows')):
            subject = _safe_str(row.get('ticker')) or _safe_str(row.get('leg')) or '账户'
            rule_key, rule_label = _canonical_risk_type(row.get('type'))
            breach_id = _safe_str(row.get('breach_id'))
            days_open = row.get('days_open') if _is_nonneg_int(row.get('days_open')) else None
            review_at = _safe_str(row.get('review_at'))
            recurrence_count = (row.get('recurrence_count')
                                if _is_nonneg_int(row.get('recurrence_count')) else None)
            state = _safe_str(row.get('state'))
            reason = _safe_str(row.get('reason'))
            acknowledged = row.get('acknowledged') is True
            decision_overdue = row.get('decision_overdue') is True
            entries = risks.setdefault(subject, [])
            dup = next((
                e for e in entries
                if (breach_id and e['breach_id'] == breach_id)
                or (not breach_id and not e['breach_id']
                    and e['rule_key'] == rule_key
                    and e['days_open'] == days_open
                    and e['review_at'] == review_at)
            ), None)
            if dup is not None:
                continue
            entries.append({
                'breach_id': breach_id,
                'rule_key': rule_key,
                'rule_label': rule_label,
                'days_open': days_open,
                'review_at': review_at,
                'recurrence_count': recurrence_count,
                'state': state,
                'reason': reason,
                'acknowledged': acknowledged,
                'decision_overdue': decision_overdue,
                'has_followup': True,
                'has_debt': False,
                'is_open': state not in _CLOSED_RISK_STATES,
            })

    for debt in _iter_dicts(risk_debts):
        rule_key, rule_label = _canonical_risk_type(debt.get('type'))
        breach_id = _safe_str(debt.get('breach_id'))
        days_open = debt.get('days_open') if _is_nonneg_int(debt.get('days_open')) else None
        decision_overdue = debt.get('decision_overdue') is True
        for subject in _debt_targets(debt):
            entries = risks.setdefault(subject, [])
            matched = next((
                e for e in entries
                if (breach_id and e['breach_id'] == breach_id)
                or ((not breach_id or not e['breach_id']) and e['rule_key'] == rule_key)
            ), None)
            if matched is not None:
                matched['has_debt'] = True
                matched['is_open'] = True
                if matched['days_open'] is None and days_open is not None:
                    matched['days_open'] = days_open
                matched['decision_overdue'] = matched['decision_overdue'] or decision_overdue
            else:
                entries.append({
                    'breach_id': breach_id,
                    'rule_key': rule_key,
                    'rule_label': rule_label,
                    'days_open': days_open,
                    'review_at': '',
                    'recurrence_count': None,
                    'state': '',
                    'reason': '',
                    'acknowledged': False,
                    'decision_overdue': decision_overdue,
                    'has_followup': False,
                    'has_debt': True,
                    'is_open': True,
                })
    return risks


def _format_structured_risk_cell(subject: str, entries: list[dict],
                                 has_hard_stop_plan: bool, shown: dict) -> str:
    if not entries:
        return '—'
    single_hard_stop = (has_hard_stop_plan
                        and len(entries) == 1
                        and entries[0]['rule_key'] == 'hard_stop')
    notes = []
    cited_top = False
    for entry in entries:
        in_top = (
            bool(entry['breach_id'] and entry['breach_id'] in shown['ids'])
            or (subject, entry['rule_key'], entry['days_open'], entry['review_at']) in shown['keys']
            or (not entry['has_followup'] and (subject, entry['rule_key']) in shown['rule_keys'])
        )
        closed = entry['state'] in _CLOSED_RISK_STATES and not entry['has_debt']
        if in_top:
            cited_top = True
            tags = []
            if closed:
                tags.append('已结')
            elif entry['is_open']:
                tags.append('未结')
            if entry['recurrence_count'] is not None:
                tags.append(f"累计 {entry['recurrence_count']} 次")
            notes.append(f"{entry['rule_label']}（{' · '.join(tags)}）" if tags else entry['rule_label'])
            continue

        parts = []
        if not single_hard_stop:
            parts.append(entry['rule_label'])
        if entry['days_open'] is not None:
            parts.append(f"已挂账 {entry['days_open']} 天")
        if entry['review_at']:
            parts.append(f"{entry['review_at']} 复查")
        if entry['recurrence_count'] is not None:
            parts.append(f"累计 {entry['recurrence_count']} 次")
        if entry['reason']:
            parts.append(entry['reason'])
        if entry['acknowledged'] and entry['state'] != 'watch':
            parts.append('已确认承担')

        if entry['decision_overdue'] and entry['is_open'] and not closed:
            parts.append('处置已逾期')
        has_details = len(parts) > (0 if single_hard_stop else 1)
        if closed:
            parts.append('已结案')
        elif entry['state'] == 'watch':
            parts.append('观察未结')
        elif entry['is_open']:
            if has_details:
                parts.append('尚未结案')
            elif single_hard_stop:
                parts = ['尚未结案']
            elif has_hard_stop_plan and entry['rule_key'] == 'hard_stop':
                parts = ['硬止损尚未结案']
            else:
                parts = [f"{entry['rule_label']}已触发，尚未结案"]
        notes.append(' · '.join(parts))

    text = '；'.join(notes)
    if text and cited_top:
        text += ' · 详见上方风险待复查'
    return text or '—'


def _structured_claim_echoes(plan_context, holding_policies, risk_followups,
                             risk_debts) -> tuple[set[str], set[str]]:
    """Forward-project exact claim strings emitted by `prose_claims` for these inputs.

    Used strictly to suppress already-rendered duplicate claim echoes in prose
    when `suppressed_claim_lines` was not supplied by `ClaimRenderer`. Never
    extracts data or semantics from prose text.
    """
    action_echoes: set[str] = set()
    risk_echoes: set[str] = set()
    policies = holding_policies if isinstance(holding_policies, dict) else {}
    hard_stops = _hard_stop_tickers(risk_debts, risk_followups)

    for code, policy in policies.items():
        clean = _safe_str(code)
        if clean and isinstance(policy, dict) and policy.get('forbid_reduce_advice') is True:
            action_echoes.add(f'{clean} 按策略不提供减仓建议')

    if (isinstance(plan_context, dict)
            and not plan_context.get('error')
            and not plan_context.get('open_add_gate_error')):
        for row in _iter_dicts(plan_context.get('open')):
            code = _safe_str(row.get('ticker'))
            action = _safe_str(row.get('action'))
            if not code or not action:
                continue
            if action == 'hold_and_watch':
                action_echoes.add(f'{code} 今日计划持有观察')
            elif action == 'watch':
                action_echoes.add(f'{code} 今日保留现金，观察不下单')
            elif action in ('cut', 'trim_on_rebound', 'reduce'):
                shares = report_metrics.positive_shares(row.get('shares'))
                conds = []
                cond = _format_plan_condition(row)
                if cond:
                    conds.append(cond)
                raw_cond = _safe_str(row.get('condition'))
                raw_price = row.get('condition_price')
                if (raw_cond in ('price_above', 'price_below')
                        and type(raw_price) in (int, float) and isfinite(raw_price) and raw_price > 0):
                    raw_str = _PLAN_CONDITIONS[raw_cond] + report_metrics.positive_price(raw_price)
                    if raw_str not in conds:
                        conds.append(raw_str)
                if shares and conds:
                    for c in conds:
                        action_echoes.add(f'{code} 计划减仓{shares}股，条件为{c}，执行状态未回填')
                        if action == 'cut' and _safe_str(row.get('driven_by')) == 'risk_rule' and code in hard_stops:
                            action_echoes.add(
                                f'{code} 硬止损已触发，计划减仓{shares}股，条件为{c}，执行状态未回填'
                            )

    if _followups_usable(risk_followups):
        for row in _iter_dicts(risk_followups.get('rows')):
            code = _safe_str(row.get('ticker'))
            _, rule_label = _canonical_risk_type(row.get('type'))
            days = row.get('days_open')
            due = _safe_str(row.get('review_at'))
            count = row.get('recurrence_count')
            if code and due and _is_nonneg_int(days) and _is_nonneg_int(count):
                risk_echoes.add(f'{code} {rule_label} · 已挂账 {days} 天，{due} 复查，累计 {count} 次')

    for debt in _iter_dicts(risk_debts):
        _, rule_label = _canonical_risk_type(debt.get('type'))
        for target in _debt_targets(debt):
            risk_echoes.add(f'{target} {rule_label}已触发，尚未结案')

    return action_echoes, risk_echoes


def claim_echo_sets(*, plan_context=None, holding_policies=None,
                    risk_followups=None, risk_debts=None,
                    suppressed_claim_lines=None) -> tuple[set[str], set[str]]:
    """Structured plan/risk claim echoes shared by scheduled reports and intraday cards."""
    action_echoes, risk_echoes = _structured_claim_echoes(
        plan_context, holding_policies, risk_followups, risk_debts)
    if isinstance(suppressed_claim_lines, dict):
        for key, target in (('action', action_echoes), ('risk', risk_echoes)):
            values = suppressed_claim_lines.get(key)
            if isinstance(values, (set, frozenset, list, tuple)):
                target.update(v for v in values if isinstance(v, str) and v)
    return action_echoes, risk_echoes


def format_intraday_judgment(body: str, *, plan_context=None, holding_policies=None,
                             risk_followups=None, risk_debts=None,
                             suppressed_claim_lines=None) -> str:
    """Suppress already-displayed plan/risk claim echoes and quote intraday judgment."""
    action_echoes, risk_echoes = claim_echo_sets(
        plan_context=plan_context,
        holding_policies=holding_policies,
        risk_followups=risk_followups,
        risk_debts=risk_debts,
        suppressed_claim_lines=suppressed_claim_lines,
    )
    kept = _filter_section_commentary((body or '').splitlines(), action_echoes | risk_echoes)
    if not kept:
        return ''
    cleaned: list[str] = []
    for line in kept:
        if not line.strip() and cleaned and not cleaned[-1].strip():
            continue
        cleaned.append(line)
    return quote(prose_points('\n'.join(cleaned), bullets=False))


def _filter_section_commentary(section_lines: list[str], echoes: set[str]) -> list[str]:
    kept = []
    for line in section_lines:
        stripped = line.strip()
        if stripped and (stripped in echoes or stripped.removesuffix('。').rstrip() in echoes):
            continue
        kept.append(line)
    while kept and not kept[0].strip():
        kept.pop(0)
    while kept and not kept[-1].strip():
        kept.pop()
    return kept


def _append_trailing_lines(out: list[str], tail: list[str]) -> None:
    if not tail:
        return
    if out and out[-1].strip() and tail[0].strip():
        out.append('')
    out.extend(tail)


def _section_bounds(lines: list[str], headings: list[int], heading_pos: int) -> int:
    idx = headings.index(heading_pos)
    return headings[idx + 1] if idx + 1 < len(headings) else len(lines)


def _merge_structured_plan_risks(lines: list[str], *, plan_context, holding_policies,
                                 risk_followups, risk_debts, strategy_conflicts,
                                 shown: dict, suppressed_claim_lines=None, summarized=(), metrics=None) -> tuple[list[str], set[str]]:
    """Build action/risk tables directly from structured inputs; keep prose commentary."""
    has_plan = _has_structured_plan(plan_context, holding_policies, strategy_conflicts)
    has_risk = _has_structured_risk(risk_followups, risk_debts)
    if not has_plan and not has_risk:
        return _legacy_merge_plan_risks_from_text(lines, shown=shown), set()

    action_hdr, risk_hdr = '**操作建议**', '**风险提示**'
    headings = [i for i, line in enumerate(lines) if line.startswith('**') and line.endswith('**')]
    has_action_sec = lines.count(action_hdr) == 1
    has_risk_sec = lines.count(risk_hdr) == 1

    action_echoes, risk_echoes = claim_echo_sets(
        plan_context=plan_context,
        holding_policies=holding_policies,
        risk_followups=risk_followups,
        risk_debts=risk_debts,
        suppressed_claim_lines=suppressed_claim_lines,
    )

    structured_plans = (_build_structured_plans(
        plan_context, holding_policies, risk_debts, risk_followups, strategy_conflicts, summarized,
        metrics=metrics, action_echoes=action_echoes)
        if has_plan else {})
    structured_risks = (_build_structured_risks(risk_followups, risk_debts)
                        if has_risk else {})

    handled: set[str] = set()
    if has_plan:
        handled.add(action_hdr)
    if has_risk:
        handled.add(risk_hdr)

    def passive_sections(commentary, risk_rows, notes):
        sections = [action_hdr, '', *commentary] if commentary else []
        if risk_rows or notes:
            _append_trailing_lines(sections, [risk_hdr])
            if risk_rows:
                sections.extend(['', *_table(['标的', '风险记录'], risk_rows)])
            if notes:
                sections.extend(['', *notes])
        return sections

    # Case 1: Adjacent **操作建议** and **风险提示** -> merged **操作建议与风险提示** table.
    if has_action_sec and has_risk_sec:
        start, split = lines.index(action_hdr), lines.index(risk_hdr)
        if headings.index(split) == headings.index(start) + 1:
            end = _section_bounds(lines, headings, split)
            legacy_plans = {}
            legacy_risks = {}
            if has_plan:
                plan_commentary = _filter_section_commentary(lines[start + 1:split], action_echoes)
            else:
                plan_end = _legacy_read_plan_rows(lines, start + 1, split, legacy_plans)
                plan_commentary = lines[plan_end:split]
            if has_risk:
                risk_commentary = _filter_section_commentary(lines[split + 1:end], risk_echoes)
            else:
                risk_end = _legacy_read_risk_rows(lines, split + 1, end, legacy_risks)
                risk_commentary = lines[risk_end:end]

            plan_tickers = list(structured_plans) if has_plan else list(legacy_plans)
            risk_tickers = list(structured_risks) if has_risk else list(legacy_risks)
            all_tickers = list(dict.fromkeys([*plan_tickers, *risk_tickers]))
            if not all_tickers and not summarized:
                return lines, handled

            rows = []
            for code in all_tickers:
                if has_plan:
                    plan_items = structured_plans.get(code, [])
                    action_texts = [item['text'] for item in plan_items]
                    has_hard_stop = any(item['is_hard_stop'] for item in plan_items)
                else:
                    action_texts = _legacy_format_plan_actions(legacy_plans.get(code, []))
                    has_hard_stop = any(item[0] == 'stop' for item in legacy_plans.get(code, []))
                if has_risk:
                    risk_text = _format_structured_risk_cell(
                        code, structured_risks.get(code, []), has_hard_stop, shown)
                else:
                    risk_text = _legacy_format_risk_notes(
                        code, legacy_risks.get(code, []), has_hard_stop, shown)
                rows.append((code, '；'.join(action_texts) or '—', risk_text))

            out = lines[:start]
            if not plan_tickers:
                out.extend(passive_sections(plan_commentary, [(c, r) for c, _, r in rows], risk_commentary))
            else:
                grid = _table(['标的', '计划与执行', '风险记录'], rows)
                out.extend(['**操作建议与风险提示**', '', *grid])
                if plan_commentary:
                    out.extend(['', *plan_commentary])
                if risk_commentary:
                    out.extend(['', *risk_commentary])
            _append_trailing_lines(out, lines[end:])
            return out, handled | {action_hdr, risk_hdr}

    # Case 2 & 3: Standalone or non-adjacent **操作建议** / **风险提示** sections.
    # Process in descending index order so splicing never shifts earlier headings.
    targets = []
    if has_action_sec and has_plan:
        targets.append((lines.index(action_hdr), 'action'))
    if has_risk_sec and has_risk:
        targets.append((lines.index(risk_hdr), 'risk'))
    if not targets:
        return lines, handled

    out = list(lines)
    for start, kind in sorted(targets, key=lambda pair: pair[0], reverse=True):
        cur_headings = [i for i, line in enumerate(out) if line.startswith('**') and line.endswith('**')]
        end = _section_bounds(out, cur_headings, start)
        if kind == 'action':
            commentary = _filter_section_commentary(out[start + 1:end], action_echoes)
            include_risks = (not has_risk_sec) and bool(structured_risks)
            all_tickers = (list(dict.fromkeys([*structured_plans, *structured_risks]))
                           if include_risks else list(structured_plans))
            if not all_tickers and not summarized:
                continue
            if not structured_plans:
                rows = [(code, _format_structured_risk_cell(code, entries, False, shown))
                        for code, entries in structured_risks.items()] if include_risks else []
                replacement = passive_sections(commentary, rows, [])
                _append_trailing_lines(replacement, out[end:])
                out[start:] = replacement
                continue
            elif include_risks:
                rows = []
                for code in all_tickers:
                    plan_items = structured_plans.get(code, [])
                    action_texts = [item['text'] for item in plan_items]
                    has_hard_stop = any(item['is_hard_stop'] for item in plan_items)
                    risk_text = _format_structured_risk_cell(
                        code, structured_risks.get(code, []), has_hard_stop, shown)
                    rows.append((code, '；'.join(action_texts) or '—', risk_text))
                grid = _table(['标的', '计划与执行', '风险记录'], rows)
                header = '**操作建议与风险提示**'
            else:
                rows = [(code, '；'.join(item['text'] for item in items) or '—')
                        for code, items in structured_plans.items()]
                grid = _table(['标的', '计划与执行'], rows)
                header = action_hdr
        else:
            commentary = _filter_section_commentary(out[start + 1:end], risk_echoes)
            if not structured_risks:
                continue
            rows = [(code, _format_structured_risk_cell(code, entries, False, shown))
                    for code, entries in structured_risks.items()]
            grid = _table(['标的', '风险记录'], rows)
            header = risk_hdr
        replacement = [header, '', *grid] if grid or commentary else []
        if commentary:
            replacement.extend(['', *commentary])
        tail = out[end:]
        new_out = [*out[:start], *replacement]
        _append_trailing_lines(new_out, tail)
        out = new_out
    return out, handled


# ── Quarantined legacy fallback (historical / degraded inputs WITHOUT structured
# plan_context / risk_followups / risk_debts ONLY — NEVER used as primary logic) ──

_LEGACY_PLAN_ORDER = re.compile(r'(?:(硬止损已触发)，)?计划([^，]+)，条件为([^，]+)，执行状态(.+)')
_LEGACY_HOLD_PLANS = frozenset({'今日计划持有观察', '今日保留现金，观察不下单', '按策略不提供减仓建议'})
_LEGACY_RISK_RECORD = re.compile(r'([^ ]+) · 已挂账 (\d+) 天，(.+) 复查，(累计 \d+ 次)')
_LEGACY_RISK_BREACH = re.compile(r'([^ ，]+)已触发，尚未结案')


def _legacy_read_plan_rows(lines: list[str], pos: int, limit: int, target: dict) -> int:
    while pos < limit and not lines[pos]:
        pos += 1
    while pos < limit:
        code, _, detail = lines[pos].partition(' ')
        if not re.fullmatch(r'[A-Z0-9.-]+', code) or '|' in detail:
            break
        trade = _LEGACY_PLAN_ORDER.fullmatch(detail)
        if trade:
            trigger, what, cond, status = trade.groups()
            item = ('stop' if trigger else 'reduce', what, cond, status)
        elif detail in _LEGACY_HOLD_PLANS:
            item = ('text', detail)
        else:
            break
        target.setdefault(code, []).append(item)
        pos += 1
    return pos


def _legacy_read_risk_rows(lines: list[str], pos: int, limit: int, target: dict) -> int:
    while pos < limit and not lines[pos]:
        pos += 1
    while pos < limit:
        code, _, detail = lines[pos].partition(' ')
        if not re.fullmatch(r'[A-Z0-9.-]+', code) or '|' in detail:
            break
        record = _LEGACY_RISK_RECORD.fullmatch(detail)
        if record:
            rule, days_str, review_at, count_str = record.groups()
            item = ('record', rule, int(days_str), review_at, count_str)
        elif breach := _LEGACY_RISK_BREACH.fullmatch(detail):
            item = ('breach', breach[1])
        else:
            break
        target.setdefault(code, []).append(item)
        pos += 1
    return pos


def _legacy_format_plan_actions(items) -> list[str]:
    stop_keys = {(w, c, s) for kind, *rest in items if kind == 'stop' for w, c, s in [rest]}
    actions = []
    for kind, *rest in items:
        if kind == 'reduce':
            w, c, s = rest
            if (w, c, s) in stop_keys:
                continue
            value = f'计划{w} · 条件为{c} · 执行状态{s}'
        elif kind == 'stop':
            w, c, s = rest
            value = f'硬止损已触发 · {w} · 条件为{c} · 执行状态{s}'
        else:
            value = rest[0]
        if value not in actions:
            actions.append(value)
    return actions


def _legacy_format_risk_notes(code, items, has_stop_action: bool, shown: dict) -> str:
    shown_legacy = shown['legacy_keys']
    by_rule: dict[str, dict] = {}
    for kind, *rest in items:
        rule = rest[0]
        entry = by_rule.setdefault(rule, {'recs': [], 'breach': False})
        if kind == 'record':
            rec = tuple(rest[1:])
            if rec not in entry['recs']:
                entry['recs'].append(rec)
        else:
            entry['breach'] = True
    single_hard_stop = has_stop_action and list(by_rule) == ['硬止损']
    notes = []
    cited_top = False
    for rule, entry in by_rule.items():
        recs, has_breach = entry['recs'], entry['breach']
        if recs:
            for days, review_at, count_str in recs:
                if (code, rule, days, review_at) in shown_legacy:
                    cited_top = True
                    status = '未结 · ' if has_breach else ''
                    notes.append(f'{rule}（{status}{count_str}）')
                else:
                    prefix = '' if single_hard_stop else f'{rule} · '
                    suffix = ' · 尚未结案' if has_breach else ''
                    notes.append(f'{prefix}已挂账 {days} 天 · {review_at} 复查 · {count_str}{suffix}')
        elif has_breach:
            if any(s[0] == code and s[1] == rule for s in shown_legacy):
                cited_top = True
                notes.append(f'{rule}（未结）')
            elif single_hard_stop:
                notes.append('尚未结案')
            elif has_stop_action and rule == '硬止损':
                notes.append('硬止损尚未结案')
            else:
                notes.append(f'{rule}已触发，尚未结案')
    text = '；'.join(notes)
    if text and cited_top:
        text += ' · 详见上方风险待复查'
    return text or '—'


def _legacy_merge_plan_risks_from_text(lines: list[str], *, shown: dict) -> list[str]:
    """Quarantined fallback: merge adjacent prose sections when structured context is absent."""
    action, risk = '**操作建议**', '**风险提示**'
    headings = [i for i, line in enumerate(lines) if line.startswith('**') and line.endswith('**')]
    if lines.count(action) != 1 or lines.count(risk) != 1:
        return lines
    start, split = lines.index(action), lines.index(risk)
    if headings.index(split) != headings.index(start) + 1:
        return lines
    end = _section_bounds(lines, headings, split)

    plans, risks = {}, {}
    plan_end = _legacy_read_plan_rows(lines, start + 1, split, plans)
    risk_end = _legacy_read_risk_rows(lines, split + 1, end, risks)
    if not plans or not risks:
        return lines
    rows = []
    for code in dict.fromkeys([*plans, *risks]):
        actions = _legacy_format_plan_actions(plans.get(code, []))
        has_stop = any(item[0] == 'stop' for item in plans.get(code, []))
        notes = _legacy_format_risk_notes(code, risks.get(code, []), has_stop, shown)
        rows.append((code, '；'.join(actions) or '—', notes))
    grid = _table(['标的', '计划与执行', '风险记录'], rows)
    return [*lines[:start], '**操作建议与风险提示**', '', *grid, '',
            *lines[plan_end:split], '', *lines[risk_end:]]


def _legacy_parse_section_row(section_name: str, code: str, detail: str, shown: dict):
    """Quarantined fallback for standalone **操作建议** / **风险提示** without structured context."""
    shown_legacy = shown['legacy_keys']
    if section_name == '**操作建议**' and re.fullmatch(r'[A-Z0-9.-]+', code):
        trade = _LEGACY_PLAN_ORDER.fullmatch(detail)
        records = []
        if trade:
            trigger, what, cond, status = trade.groups()
            pairs = [('触发', trigger)] if trigger else []
            pairs.extend([('计划', what), ('条件', cond), ('执行状态', status)])
            records = [(code, label, value) for label, value in pairs]
        elif detail in ('今日计划持有观察', '今日保留现金，观察不下单'):
            records.append((code, '今日计划', detail.removeprefix('今日计划').removeprefix('今日')))
        elif detail == '按策略不提供减仓建议':
            records.append((code, '按策略', '不提供减仓建议'))
        if records:
            return ['标的', '项目', '内容'], records
    elif section_name == '**风险提示**' and re.fullmatch(r'[A-Z0-9.-]+', code):
        risk = _LEGACY_RISK_RECORD.fullmatch(detail)
        if risk:
            rule, days_str, review_at, count_str = risk.groups()
            if (code, rule, int(days_str), review_at) in shown_legacy:
                records = [(code, rule, f'{count_str} · 详见上方风险待复查')]
            else:
                records = [(code, rule, value) for value in
                           (f'已挂账 {days_str} 天', f'{review_at} 复查', count_str)]
            return ['标的', '风险', '记录'], records
        if breach := _LEGACY_RISK_BREACH.fullmatch(detail):
            rule = breach[1]
            if any(s[0] == code and s[1] == rule for s in shown_legacy):
                return ['标的', '风险', '记录'], [(code, rule, '未结 · 详见上方风险待复查')]
            return ['标的', '风险', '记录'], [(code, rule, '已触发，尚未结案')]
    return None, []


def _is_prose_bullet(line: str) -> bool:
    return (line.startswith(BULLET)
            and not ('《' in line and '》（' in line)
            and not any(tag in line for tag in _PEER_TAGS))


def _structured_quote_claims(holdings, full_holdings, suppressed_claim_lines) -> dict[str, dict]:
    """Build exact `display_line -> {ticker, price, change_pct}` from structured sources."""
    claims: dict[str, dict] = {}
    if isinstance(holdings, dict):
        for ticker_key, row in holdings.items():
            if not isinstance(row, dict):
                continue
            code = _safe_str(row.get('ticker')) or _safe_str(ticker_key)
            price = row.get('current_price')
            move = row.get('today_change_pct')
            if code and _is_finite_num(price) and price > 0 and _is_finite_num(move):
                quote = report_metrics.snapshot_value('holdings/$', 'current_price', price)
                change = report_metrics.snapshot_value('holdings/$', 'today_change_pct', move)
                claims[f'{code} 报价 {quote}，当日涨跌 {change}'] = {
                    'ticker': code, 'price': quote,
                    'change_pct': change.removesuffix(report_metrics.PERCENT),
                }
    for row in _iter_dicts(full_holdings):
        code = _safe_str(row.get('ticker'))
        price = row.get('price')
        move = row.get('pct_1d')
        if code and _is_finite_num(price) and price > 0 and _is_finite_num(move):
            quote = report_metrics.snapshot_value('full_holdings/#', 'price', price)
            change = report_metrics.snapshot_value('full_holdings/#', 'pct_1d', move)
            claims[f'{code} 报价 {quote}，当日涨跌 {change}'] = {
                'ticker': code, 'price': quote,
                'change_pct': change.removesuffix(report_metrics.PERCENT),
            }
    if isinstance(suppressed_claim_lines, dict):
        raw_quotes = suppressed_claim_lines.get('quotes')
        if isinstance(raw_quotes, dict):
            for line, meta in raw_quotes.items():
                if isinstance(line, str) and isinstance(meta, dict):
                    code = _safe_str(meta.get('ticker'))
                    price = _safe_str(str(meta.get('price', '')))
                    change_pct = _safe_str(str(meta.get('change_pct', '')))
                    if code and price and change_pct:
                        claims[line] = {'ticker': code, 'price': price, 'change_pct': change_pct}
    return claims


def _structured_anomaly_headings(anomalies, suppressed_claim_lines) -> set[str]:
    headings: set[str] = set()
    for row in _iter_dicts(anomalies):
        code = _safe_str(row.get('ticker'))
        if code:
            headings.add(code)
            headings.add(f'异动标的 {code}')
    if isinstance(suppressed_claim_lines, dict):
        raw = suppressed_claim_lines.get('anomaly_headings')
        if isinstance(raw, (set, frozenset, list, tuple)):
            headings.update(v for v in raw if isinstance(v, str) and v)
    return headings


def _report_points(body, table, *, shown_risks=(), plan_context=None,
                   holding_policies=None, risk_followups=None, risk_debts=None,
                   strategy_conflicts=None, suppressed_claim_lines=None,
                   holdings=None, full_holdings=None, anomalies=None, summarized=(), metrics=None):
    """Reflow consecutive published lines only. Unknown formats keep their wording."""
    held = _holding_quotes(table)
    quote_claims = _structured_quote_claims(holdings, full_holdings, suppressed_claim_lines)
    anomaly_headings = _structured_anomaly_headings(anomalies, suppressed_claim_lines)
    shown = _normalize_shown_risks(shown_risks, risk_followups)
    merged_lines, structured_sections = _merge_structured_plan_risks(
        body.splitlines(),
        plan_context=plan_context,
        holding_policies=holding_policies,
        risk_followups=risk_followups,
        risk_debts=risk_debts,
        strategy_conflicts=strategy_conflicts,
        shown=shown, summarized=summarized, metrics=metrics,
        suppressed_claim_lines=suppressed_claim_lines,
    )
    out, rows = [], []
    section_name = headers = None

    def flush():
        if rows:
            out.extend(['', *_table(headers, rows), ''])
            rows.clear()

    pending_anomalies = []
    for line in [*merged_lines, '']:
        if section_name == '**情绪面**' and line in anomaly_headings:
            pending_anomalies.append(line.rsplit(' ', 1)[-1])
            continue
        if pending_anomalies:
            if len(pending_anomalies) == 1 and line and not line.startswith('**'):
                out.append(f'**异动标的 {pending_anomalies[0]}**')
            else:
                out.append(bullet('异动标的 ' + '、'.join(dict.fromkeys(pending_anomalies))))
            pending_anomalies.clear()
        if line.startswith('**') and line.endswith('**'):
            section_name = line
        code, _, detail = line.partition(' ')
        columns = None
        records = []
        if section_name == '**技术面**':
            quote_meta = quote_claims.get(line)
            if quote_meta is not None:
                q_code = quote_meta['ticker']
                q_price = quote_meta['price']
                q_change = quote_meta['change_pct']
                if _same_quote(held.get(q_code), q_price, q_change):
                    continue
                columns = ['代码', '报价', '当日涨跌']
                records.append((q_code, q_price, q_change + '%'))
        elif section_name in ('**操作建议**', '**风险提示**') and section_name not in structured_sections:
            columns, records = _legacy_parse_section_row(section_name, code, detail, shown)
        elif section_name == '**情绪面**':
            if '《' in line and '》（' in line:
                line = bullet(line)
            elif any(tag in line for tag in _PEER_TAGS):
                line = bullet(line)
        if rows and headers != columns:
            flush()
        if columns:
            headers = columns
            rows.extend(records)
        elif line or (out and out[-1]):
            if line:
                rendered = prose_points(line)
                first = rendered.split('\n', 1)[0]
                if (_is_prose_bullet(first)
                        and len(out) >= 2 and not out[-1] and _is_prose_bullet(out[-2])):
                    out.pop()
                out.extend(rendered.split('\n'))
            else:
                out.append('')
    flush()
    if '**技术面**' in out:
        start = out.index('**技术面**')
        following = next((line for line in out[start + 1:] if line), '')
        if not following or (following.startswith('**') and following.endswith('**')):
            out.pop(start)
    return '\n'.join(out).strip()


def _parse_pct_cell(cell: str) -> float | None:
    text = cell.strip()
    if not text.endswith('%'):
        return None
    try:
        val = float(text[:-1])
    except ValueError:
        return None
    return val if isfinite(val) else None


def _holding_returns(table, holdings=None, full_holdings=None) -> dict[str, tuple[float, float]]:
    """Map `ticker -> (today_pct, pnl_pct)` from structured holdings (or table cells)."""
    out: dict[str, tuple[float, float]] = {}
    if isinstance(holdings, dict):
        for ticker_key, row in holdings.items():
            if not isinstance(row, dict):
                continue
            code = _safe_str(row.get('ticker')) or _safe_str(ticker_key)
            day = row.get('today_change_pct')
            pnl = row.get('pnl_percent')
            if code and _is_finite_num(day) and _is_finite_num(pnl):
                out[code] = (float(day), float(pnl))
    for row in _iter_dicts(full_holdings):
        code = _safe_str(row.get('ticker'))
        day = row.get('pct_1d')
        pnl = row.get('pnl_percent') if row.get('pnl_percent') is not None else row.get('pnl_pct')
        if code and code not in out and _is_finite_num(day) and _is_finite_num(pnl):
            out[code] = (float(day), float(pnl))
    if table:
        rows = [[cell.strip() for cell in line.strip().strip('|').split('|')] for line in table]
        if rows and rows[0][:1] == ['代码'] and {'今日', '浮%'} <= set(rows[0]):
            day_i, pnl_i = rows[0].index('今日'), rows[0].index('浮%')
            for row in rows[2:]:
                if len(row) == len(rows[0]) and row[0] not in out:
                    d_val = _parse_pct_cell(row[day_i])
                    p_val = _parse_pct_cell(row[pnl_i])
                    if d_val is not None and p_val is not None:
                        out[row[0]] = (d_val, p_val)
    return out


def _structured_signal_detail(sig: dict, holding_ret: tuple[float, float] | None) -> str:
    """Format signal detail from structured fields; omit quote when matching holding."""
    name = _safe_str(sig.get('name'))
    s_day = sig.get('today_pct')
    s_pnl = sig.get('pnl_pct')
    has_day = _is_finite_num(s_day)
    has_pnl = _is_finite_num(s_pnl)
    if holding_ret is not None and has_day and has_pnl:
        h_day, h_pnl = holding_ret
        # A two-decimal holding and a one-decimal signal can straddle a rounding tie.
        if (abs(round(float(s_day), 1) - h_day) <= 0.050001
                and abs(round(float(s_pnl), 1) - round(h_pnl, 1)) <= 0.050001):
            return name
    bits = []
    if name:
        bits.append(name)
    quote_parts = []
    if has_day:
        quote_parts.append(f'今日{report_metrics.pct(float(s_day), digits=1)}')
    if has_pnl:
        quote_parts.append(f'浮{report_metrics.pct(float(s_pnl), digits=1)}')
    if quote_parts:
        bits.append(' '.join(quote_parts))
    return ' | '.join(bits)


def _midday_stances(entries):
    """One line per shared ruling or stance, preserving ungrouped warnings."""
    grouped = {}
    alerts = []
    for entry in entries:
        code, detail = _safe_str(entry.get('ticker')), _safe_str(entry.get('detail'))
        if entry.get('group_key') and code and detail:
            grouped.setdefault(detail, {})[code] = None
        elif line := _safe_str(entry.get('line')) or f'{code} {detail}'.strip():
            alerts.append(bullet(line))
    return alerts + [bullet(f"{detail} · {'、'.join(codes)}") for detail, codes in grouped.items()]


def _midday_metrics(prose, metrics, review):
    """Move only complete groups of standalone receipts. Keep inline analysis intact."""
    lines = (prose or '').splitlines()
    present = {line.strip().removesuffix('。') for line in lines}
    moved = set()

    def group(root, keys, labels=None):
        cells = []
        for key in keys:
            item = metrics.get(f'/ctx/{root}/{key}')
            if not item or item[0] not in present:
                return ''
            sentence, name, value = item
            cells.append((sentence, (labels or {}).get(key, name), value))
        moved.update(sentence for sentence, _, _ in cells)
        return ' · '.join(f'{name} {value}' for _, name, value in cells)

    coverage = group('quote_coverage', ('refreshed', 'active'))
    totals = group('signal_count', ('alert', 'watch', 'stop', 'trim'))
    execution = ''
    if review and review.get('plan_status') == 'ok':
        counts = group('session_review/counts', ('unknown', 'followed', 'not_followed', 'passive'),
                       {'unknown': '待核验', 'not_followed': '已记未执行'})
        if counts:
            execution = '执行账：' + counts
    summary = [bullet(coverage)] if coverage else []
    if totals:
        summary.append(bullet('本档 · ' + totals))
    return '\n'.join(line for line in lines if line.strip().removesuffix('。') not in moved), summary, execution


def render_report(title: str, block: str, prose: str, *, held=(), debts=(),
                  debts_error=None, session_review=None, risk_followups=None,
                  plan_context=None, holding_policies=None, risk_debts=None,
                  strategy_conflicts=None, suppressed_claim_lines=None,
                  account_summary=None, index_strip=None, holdings_table=None,
                  signals=None, news=None, open_orders=None,
                  holdings=None, full_holdings=None, anomalies=None,
                  extra_lines=None, hk_mid=False) -> str:
    """The open/mid/pm/close card, rendered from structured context fields.

    `held` and `debts` are the same inputs the intraday card gets
    (`plans.plan_holds`, `risk.open_debts`), so a stop is a to-do, a held stance
    or an owed exit by one rule on both.
    """
    from clawock.decision import intraday_policy, plans as plan_surface

    block_table, block_health, block_plain = _extract_block_table_and_health(block)
    tbl = list(holdings_table) if holdings_table is not None else block_table
    title = re.sub(r'\b20\d\d-(\d\d)-(\d\d)\b', r'\1/\2', title or '')
    lines = [title_line(title)] if title else []
    lines += summary_lines(account_summary)

    has_structured_analyzer = any(
        x is not None for x in (account_summary, index_strip, signals, news)
    )
    stance_entries = plan_surface.stance_entries(plan_context) if isinstance(plan_context, dict) else []
    top_extra = [*(index_strip or ()), *(extra_lines or ())]
    if not has_structured_analyzer and not tbl and block_plain:
        top_extra = [*block_plain, *top_extra]
    if top_extra:
        lines += ['', *top_extra]
    if tbl:
        lines += ['', *tbl]

    if open_orders is None and isinstance(plan_context, dict):
        safe_open = [r for r in (plan_context.get('open') if isinstance(plan_context.get('open'), list) else [])
                     if isinstance(r, dict)]
        safe_plan = {**plan_context, 'open': safe_open}
        safe_policies = ({k: v for k, v in holding_policies.items() if isinstance(v, dict)}
                         if isinstance(holding_policies, dict) else {})
        effective_plan = (intraday_policy.without_conflicting_orders(safe_policies, safe_plan)
                          if safe_policies else safe_plan)
        open_orders = plan_surface.order_lines(effective_plan)
    order_list = [order.replace(' | ', '｜') for order in (open_orders or ())]
    ordered = order_tickers(order_list)
    action = action_rows(open_orders=order_list)

    sig_list = [sig for sig in _iter_dicts(signals) if _safe_str(sig.get('ticker'))]

    def _is_stop_sig(sig: dict) -> bool:
        return (_safe_str(sig.get('level')).upper() == 'STOP'
                or _safe_str(sig.get('kind')).startswith('STOP'))

    # As in the intraday card: a stop whose ticker already has an order is that
    # order, and one the plan holds stays a signal (`stop_is_action`).
    stops = [sig for sig in sig_list if _is_stop_sig(sig)
             and stop_is_action(_safe_str(sig.get('ticker')), ordered=ordered, held=held)]
    for sig in stops:
        detail = _structured_signal_detail(sig, None)
        reasons = [r for r in (sig.get('reasons') or ()) if isinstance(r, str) and r.strip()]
        why = '；'.join(reasons)
        bits = [f"{ticker(_safe_str(sig.get('ticker')))} 止损线已破"]
        if detail:
            bits.append(detail)
        if why:
            bits.append(why)
        action.append(bullet(' · '.join(bits)))
    lines += section(ACTION, action)
    metrics, signal_summary, execution = {}, [], ''
    if hk_mid:
        lines += section('**计划**', _midday_stances(stance_entries))
        metrics = (suppressed_claim_lines or {}).get('metrics', {})
        prose, signal_summary, execution = _midday_metrics(prose, metrics, session_review)
    else:
        stance_alerts, note = plan_summary(stance_entries, bullet_alerts=False)
        if stance_alerts:
            lines += ['', *(bullet(a) for a in stance_alerts)]
        if note:
            lines += ['', note]
    if block_health:
        lines += ['', *block_health]
    lines += section(DEBTS, debt_rows(debts, ordered=ordered, held=held, error=debts_error))
    lines += review_sections(session_review, risk_followups, compact=True, execution_summary=execution)

    returns = _holding_returns(tbl, holdings=holdings, full_holdings=full_holdings)

    def signal_row(sig):
        code = _safe_str(sig.get('ticker'))
        kind = _safe_str(sig.get('kind')) or _safe_str(sig.get('level'))
        notes = []
        if _is_stop_sig(sig) and code in held:
            notes.append(HELD_BY_PLAN)
        detail = _structured_signal_detail(sig, returns.get(code))
        if detail:
            notes.append(detail)
        notes.extend(r for r in (sig.get('reasons') or ()) if isinstance(r, str) and r.strip())
        return code, kind, ' · '.join(notes) or '—'

    sig_rows = [signal_row(sig) for sig in sig_list
                if sig not in stops and not (_is_stop_sig(sig) and _safe_str(sig.get('ticker')) in ordered)]
    if hk_mid:
        routed = list(dict.fromkeys(_safe_str(sig.get('ticker')) for sig in sig_list
                                    if _is_stop_sig(sig) and _safe_str(sig.get('ticker')) in ordered))
        if routed:
            signal_summary.append(bullet(f"{'、'.join(routed)} 已有订单，表中省略其止损信号"))
        if stops:
            signal_summary.append(bullet('止损提醒已列入待你处理：' + '、'.join(_safe_str(sig.get('ticker')) for sig in stops)))
    lines += _event_section(SIGNALS, [*signal_summary, *_table(['代码', '信号', '状态 / 说明'], sig_rows)])
    lines += section(NEWS, [
        bullet(f"{ticker(_safe_str(item.get('ticker')))}{' ' + _safe_str(item.get('mark')) if _safe_str(item.get('mark')) else ''} · {item.get('count', 0)} 条"
               + ('（Finnhub 按代码检索）' if item.get('feed') == 'finnhub_company_news' else '')
               + (' · ' + '；'.join(clean_headline(t) for t in (item.get('titles') or ()) if clean_headline(t))
                  if item.get('titles') else ''))
        for item in _iter_dicts(news) if _safe_str(item.get('ticker'))])
    body = _report_points(
        prose_markdown(prose),
        tbl,
        shown_risks=_shown_risk_notices(risk_followups), metrics=metrics,
        summarized={(item['ticker'], 'hold_and_watch' if item['kind'] == 'hold' else 'watch')
                    for item in stance_entries if item.get('kind') in ('hold', 'watch')
                    and item.get('ticker') and item.get('group_key') and item.get('detail')},
        plan_context=plan_context,
        holding_policies=holding_policies,
        risk_followups=risk_followups,
        risk_debts=risk_debts,
        strategy_conflicts=strategy_conflicts,
        suppressed_claim_lines=suppressed_claim_lines,
        holdings=holdings,
        full_holdings=full_holdings,
        anomalies=anomalies,
    )
    if body and body.strip() != JUDGMENT:
        if JUDGMENT not in body.splitlines():
            lines += ['', JUDGMENT]
        lines += ['', body]
    else:
        summary = f'本档有 {len(action)} 项待核对，请先确认订单执行情况。' if action else '本卡未列出新的待处理项。'
        if sig_rows:
            summary += f'另有 {len(sig_rows)} 条观察信号，触发信号不代表成交。'
        lines += ['', '**本档摘要**', summary, '', MISSING_VIEW]
    return health_footer('\n'.join(lines))


# ── usage footer ─────────────────────────────────────────────────────────────

def _js_round(value: float) -> int:
    """`Math.round` for the non-negative values a meter uses (half rounds up)."""
    return int(value + 0.5)


def usage_meter(value, width: int = USAGE_METER_WIDTH) -> str:
    """The template's `meter:10:block`: a 10-cell bar, partial cell included."""
    try:
        pct = max(0.0, min(100.0, float(value)))
    except (TypeError, ValueError):
        return ''
    total = pct / 100 * width
    full = int(total)
    cells = [USAGE_METER[-1]] * min(full, width)
    if len(cells) < width:
        cells.append(USAGE_METER[_js_round((total - full) * (len(USAGE_METER) - 1))])
    while len(cells) < width:
        cells.append(USAGE_METER[0])
    return ''.join(cells[:width])


def usage_footer(usage=None, *, model=None, context_pct=None, turn_usd=None,
                 day_usd=None, cache_hit_pct=None) -> str:
    """The same two-line block the reply footer shows, for a delivered card.

    `usage` may be a `providers.openclaw.RunUsage`; keyword arguments override
    it, which keeps this module free of a provider import. Pieces the runtime
    could not prove are omitted, never rendered as 0 or a placeholder. An empty
    string means "no footer at all".
    """
    if usage is not None:
        model = model if model is not None else getattr(usage, 'model', None)
        context_pct = (context_pct if context_pct is not None
                       else getattr(usage, 'context_pct', None))
        turn_usd = turn_usd if turn_usd is not None else getattr(usage, 'turn_usd', None)
        day_usd = day_usd if day_usd is not None else getattr(usage, 'day_usd', None)
        cache_hit_pct = (cache_hit_pct if cache_hit_pct is not None
                         else getattr(usage, 'cache_hit_pct', None))
    first = model.strip() if isinstance(model, str) and model.strip() else ''
    if first and isinstance(context_pct, (int, float)) and not isinstance(context_pct, bool):
        pct = _js_round(max(0.0, min(100.0, float(context_pct))))
        first = f'{first}  [{usage_meter(pct)}] {report_metrics.pct(pct, digits=0, sign=False)}'
    second = []
    turn = (report_metrics.plain_num(turn_usd, digits=4)
            if (isinstance(turn_usd, (int, float)) and not isinstance(turn_usd, bool)
                and isfinite(turn_usd) and turn_usd >= 0) else None)
    if turn is not None:
        second.append(f'↑{turn}$')
    day = (report_metrics.plain_num(day_usd, digits=3)
           if (isinstance(day_usd, (int, float)) and not isinstance(day_usd, bool)
               and isfinite(day_usd) and day_usd >= 0) else None)
    if day is not None:
        second.append(f'Σ{day}$')
    if (isinstance(cache_hit_pct, (int, float)) and not isinstance(cache_hit_pct, bool)):
        second.append('hit ' + report_metrics.pct(
            _js_round(max(0.0, min(100.0, float(cache_hit_pct)))), digits=0, sign=False))
    lines = ([first] if first else []) + (['  '.join(second)] if second else [])
    if not lines:
        return ''
    return '```text\n' + '\n'.join(lines) + '\n```'
