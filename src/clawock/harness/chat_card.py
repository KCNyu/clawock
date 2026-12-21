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

import re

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
    return f'`{price:g}`' if isinstance(price, (int, float)) else f'`{price}`'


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


def summary_lines(book: str, risk: str = '') -> list[str]:
    """Today's P&L and the standing totals as one one-row table, today first.

    `📊 市值 $3,403 | 浮盈 $-1,033 (-23.3%) | 今日 $-284 | ✅ 已实现 +$2,376`
    + `📉 亏损持仓 2/4  |  杠杆ETF敞口 90%`
    → blank, then `| 今日 USD | 市值 | 浮亏 | 已实现 | 亏损 | 杠杆 |`
      / `| -284 | 3,403 | -1,033（-23.3%） | +2,376 | 2/4 | 90% |`

    kcn 2026-10-27: 「今日+多少这些干脆一起进入到第一列表格里面去吧，方便看」.
    Until then 今日 was a whole bold line above the table (kcn 2026-10-22):
    WeChat had not bolded `**今日 $-284** · 浮亏 -$1,027（…）`, the one bold
    line with a `$` on each side of its closing `**`. In the table it needs no
    bold (Telegram shows table cells as a code block, `**` literally) and no
    `$`: the row carries no currency at all, and the 今日 header names it once
    (`今日 HKD` / `今日 USD`, from the analyzer's `HK$` / `$`), as the holdings
    table's 浮$ column does. Six columns stay inside the holdings table's width
    on both channels. The blank line in front keeps the table off the title
    line (a table cannot interrupt a paragraph) and the caller always opens
    the next block with a blank line (a plain line right under a table would
    be read as another row).
    """
    chunks = [c for c in re.split(r'\s*\|\s*', (book or '').lstrip('📊').strip()) if c]
    risks = [c for c in re.split(r'\s*\|\s*', (risk or '').lstrip('📉').strip()) if c]
    currency = 'HKD' if 'HK$' in (book or '') else 'USD' if '$' in (book or '') else ''
    header, row = [], []
    for chunk in chunks + risks:
        chunk = re.sub(r'^✅\s*', '', chunk.strip())
        match = re.search(r'浮盈\s*(\$?)(-?)\$?([\d,.]+)\s*\(([^)]*)\)', chunk)
        if match:
            # US: `浮盈 $-1,118 (-25.2%)`; HK: `浮盈 -61,313 (-53.5%)` (HK$ is in 市值).
            label = '浮亏' if match.group(2) else '浮盈'
            value = f"{'-' if match.group(2) else '+'}{match.group(3)}（{match.group(4)}）"
        else:
            label, _, value = chunk.partition(' ')
        # No currency inside the row: the 今日 header carries it once.
        cell = re.sub(r'(?:HK)?\$', '', value).strip() or '—'
        if label == '今日':
            # Today leads the row, under the one header that names the currency.
            header.insert(0, f'今日 {currency}'.strip())
            row.insert(0, cell)
            continue
        header.append(_SUMMARY_LABELS.get(label, label))
        row.append(cell)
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
        bits = [f'**{name} {pct:+.1f}%**' if pct is not None else ticker(name)]
        leg = legs.get(name)
        if leg:
            if leg.get('underlying_pct') is None:
                under = f"{leg['underlying']} 今日涨跌本档未取到"
            else:
                under = f"{leg['underlying']} {leg['underlying_pct']:+.{leg.get('decimals', 1)}f}%"
                gap = leg.get('gap_pp')
                if gap is not None and abs(gap) >= LEVERAGE_GAP_PP:
                    under += f"（偏离 {gap:+.1f}pp）"
            bits.append(under)
        status = ((news or {}).get(name) or {}).get('status')
        if status in ('no_recent_filing', 'no_recent_disclosure'):
            bits.append('无公告')
        elif status == 'found':
            bits.append('**有公告**')
        rows.append(bullet(' · '.join(bits)))
    return rows


def soft_rows(changes) -> list[str]:
    """T+0 / observation-band changes, without the `（此前 …）` history."""
    out = []
    for text in changes or []:
        text = re.sub(r'（此前[^（）]*(?:（[^（）]*）[^（）]*)*）', '', text)
        text = re.sub(r'，此前报过[^）]*', '', text)
        text = text.replace('T+0 评级变为', 'T+0 转为').strip()
        out.append(bullet(re.sub(r'^([A-Z0-9]{2,6})(?=\s)', r'**\1**', text)))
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
        if out and line.startswith('|') != out[-1].startswith('|'):
            out.append('')
        out.append(line)
    return out


def change_groups(movers, legs, news, soft_changes):
    """Group only deterministic price/shape events. Keep free text outside the table."""
    groups = {}
    for (name, pct), line in zip(movers, mover_rows(movers, legs, news), strict=True):
        note = line.partition(' · ')[2].replace('**', '')
        groups[name] = [f'{pct:+.1f}%' if pct is not None else '—', [], note]
    extra = []
    for line in soft_rows(soft_changes):
        match = re.fullmatch(r'- [*]{2}([A-Z0-9]{2,6})[*]{2} (.+)', line)
        if not match:
            extra.append(line)
            continue
        name, event = match.groups()
        row = groups.setdefault(name, ['—', [], ''])
        move = re.search(r'（日内 ([+-][0-9.]+%)）$', event)
        if move and row[0] in ('—', move[1]):
            row[0] = move[1]
            event = event[:move.start()]
        row[1].append(event.replace('T+0 形态首次进入观察', 'T+0 首入观察')
                      .replace('（偏高位（追高风险））', '·偏高位/追高风险')
                      .replace('首次进入观察区间', '首入观察区间').replace('进入另一观察区间', '观察区间变档'))
    return groups, extra


OBSERVATION_HEADER = '变化/风险'


def observation_table(book, groups, radar, conflicts, limit):
    """Only suppress a reading when the same ticker and value are visible."""
    quotes = {}
    if book:
        header = [cell.strip() for cell in book[0].strip('|').split('|')]
        for line in book[2:]:
            row = dict(zip(header, map(str.strip, line.strip('|').split('|')), strict=False))
            quotes[row.get('代码')] = row

    def matches(name, field, expected):
        value = quotes.get(name, {}).get(field, '')
        try:
            if field == '今日':
                return value.endswith('%') and f'{float(value[:-1]):+.1f}%' == expected
            return float(value) == expected
        except ValueError:
            return False

    details = {}
    for name, (pct, events, note) in groups.items():
        info = []
        if pct != '—' and not matches(name, '今日', pct):
            info.append('今日' + pct)
        for event in events:
            info.append(event.replace('首入观察·偏高位/追高风险', '首观偏高位追高险')
                        .replace('首入观察区间', '首入区间').replace('观察区间变档', '区间变档')
                        .replace('T+0 转为', 'T+0→'))
        if note:
            info.append(re.sub(r'^HSTECH (?=[+-])', '恒科', note))
        details[name] = info or ['异动']
    candidates = (radar or {}).get('rows') or []
    visible = candidates[:limit]
    states = [r.get('state_zh') or r.get('state') or '—' for r in visible]
    common = states[0] if len(states) > 1 and len(set(states)) == 1 else ''
    readings = {}
    for item, label in zip(visible, states, strict=True):
        name = item.get('label')
        price, high = item.get('close'), item.get('prior_20d_high')
        pct, z = item.get('pct_from_high'), item.get('zscore20')
        prior = f'{high:g}' if high is not None else '—'
        distance = '—'
        if isinstance(pct, (int, float)):
            distance = f'{pct:+.1f}' if pct > 0 else f'{abs(pct):.1f}'
        info = details.setdefault(name, []).copy()
        if not common:
            info.append(label)
        held = [t for t in item.get('holdings') or [name] if t in conflicts]
        if held:
            info.insert(0, '⚠️' + ('' if held == [name] else '/'.join(held)))
        if price is None or not matches(name, '现价', price):
            info.append(f'@{price:g}' if price is not None else '@—')
        score = f'{z:.2f}' if z is not None else '—'
        pair = '—' if prior == distance == '—' else f'{prior}/{distance}'
        readings.setdefault(name, []).append((' '.join(info) or '—', pair, score))

    lines = []
    if common:
        lines.append(f'雷达均为{common}，同价见持仓')
    rows = [(name, *reading)
            for name, info in details.items()
            for reading in readings.get(name, [(' '.join(info), '—', '—')])]
    lines.extend(_table(('代码', OBSERVATION_HEADER, '前高/距%', 'z'), rows))
    if len(candidates) > limit:
        lines.append(bullet(f'另有 {len(candidates) - limit} 条'))
    return lines


def plan_summary(stances, *, bullet_alerts=True):
    grouped, alerts = {}, []
    for line in stances:
        name, _, detail = line.partition(' ')
        if detail in ('持有（不下单）', '保留现金，观察（不下单）') or detail.startswith('计划冲突，以'):
            grouped.setdefault(detail, []).append(name)
        else:
            alerts.append(bullet(line) if bullet_alerts else line)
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
            rows.append(bullet(re.sub(r'\s*\|\s*', '｜', text)))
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
    overdue = ' · 处置已逾期' if item['decision_overdue'] else ''
    age = f" · {item['days_open']} 天未结" if item['days_open'] else ''
    reason = item['reason']
    if item.get('acknowledged') and item['state'] != 'watch':
        reason += ' · 已确认承担'
    severity = ' · 严重' if item.get('severity') == 'critical' else ''
    return bullet(f"{subject} {rule}{severity} · {reason}{age}{overdue}{when}")


def risk_review_section(view):
    if view.get('status') != 'ok':
        return section('**风险待复查**', [bullet('风控账本未读到，待复查事项未知')])
    rows = [risk_notice(item) for item in view['notices']]
    if view.get('notice_omitted'):
        rows.append(bullet(f"另有 {view['notice_omitted']} 项状态变化。"))
    if rows:
        rows.append(bullet('回复「风险待复查」查看编号和处置选项。'))
    return section('**风险待复查**', rows)


def review_sections(session_review=None, risk_followups=None, *, compact=False) -> list[str]:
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
            if compact:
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
        if 'notices' in view:
            return lines + risk_review_section(view)
        if view.get('status') != 'ok':
            rows = [bullet('风控账本未读到，待复查事项未知')]
        else:
            rows = []
            for item in view.get('rows', [])[:3]:
                subject = ticker(item.get('ticker') or item.get('leg') or '账户')
                due = item.get('review_at')
                when = f" · 复查 {_review_stamp(due)}" if due else ''
                rows.append(bullet(f"{subject} {item['reason']}{when}"))
            remaining = view.get('total', 0) - len(rows)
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
           compact=False, plan_note='', observations=None) -> str:
    parts = split_analyzer(analyzer)
    lines = [title_line(parts['title'])]
    lines += summary_lines(parts['book'], parts['risk'])
    if parts['strip']:
        lines += ['', *parts['strip']]
    if parts['table']:
        lines += ['', *parts['table']]
    health = [line for line in health if line]
    if health and not compact:
        lines += ["", *health]
    if compact:
        lines += section(ACTION, action)
        lines += review_sections(session_review, risk_followups, compact=True)
    lines += section(DEBTS, debts)
    if observations:
        changes = [*changes, *observation_table(parts['table'], *observations)]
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
# Any leading glyph: US writes `▼ STOP-LOSS` / `△ WATCH` / `▽ TRIM`, HK
# `✋ STOP?` / `⚠️ ALERT` / `▲ HOLD+` (hk_analysis.signal, us_analysis.SIGNAL_COLOR).
_SIGNAL_LINE = re.compile(r'^[^\w\s]*\s*(STOP-LOSS|STOP\?|TAKE-PROFIT|TRIM|WATCH|ADD|[A-Z?+-]+)\s+(\S+)\s*\|?\s*(.*)$')


_NEWS_LINE = re.compile(r'📰(✅|⚠\ufe0f?)?\s*(\S+)\s*\((\d+)条\)')


def parse_report_block(block: str) -> dict:
    """The analyzer's report block, grouped. Lines it does not recognise are
    kept, in order, in `other` — the card reorganises, it never drops a line."""
    out = {'book': '', 'risk': '', 'table': [], 'signals': [], 'news': [], 'orders': [], 'other': []}
    lines = (block or '').splitlines()
    # The analyzer's own title (`🇺🇸 美股盯盘 | 10/19 09:34 ET`) repeats the
    # report title; any other first line (an index strip) is data and stays.
    if lines and re.search(r'盯盘\s*\|', lines[0]):
        lines = lines[1:]
    mode = None
    for raw in lines:
        line = raw.strip()
        if not line:
            mode = None if mode != 'news' else mode
            continue
        if line.startswith('|') and line.endswith('|'):
            out['table'].append(raw)
            continue
        if line.startswith('📊'):
            out['book'] = line
        elif line.startswith('📉'):
            out['risk'] = line
        elif line == '⚠️ 信号':
            mode = 'signals'
        elif line == '📰 新闻':
            mode = 'news'
        elif line.startswith('📋 未成交计划'):
            mode = 'orders'
        elif line.startswith(_HEALTH_PREFIXES):
            out['other'].append(line)
        elif mode == 'signals' and line.startswith('·'):
            if out['signals']:
                out['signals'][-1]['reasons'].append(line.lstrip('·').strip())
        elif mode == 'signals':
            match = _SIGNAL_LINE.match(line)
            kind, name, detail = (match.groups() if match else ('', '', line))
            out['signals'].append({'kind': kind, 'ticker': name, 'detail': detail, 'reasons': []})
        elif mode == 'news' and line.startswith('📰'):
            # The analyzer marks a ticker's news sentiment: 📰✅ positive,
            # 📰⚠️ negative, bare 📰 neutral (us_analysis / hk_analysis).
            match = _NEWS_LINE.match(line)
            if match:
                out['news'].append({'ticker': match.group(2), 'mark': match.group(1) or '',
                                    'count': int(match.group(3)), 'titles': []})
            else:
                out['other'].append(raw)
        elif mode == 'news' and line.startswith('·') and out['news']:
            out['news'][-1]['titles'].append(line.lstrip('·').strip())
        elif mode == 'orders' and line.startswith('◆'):
            out['orders'].append(line.lstrip('◆').strip())
        else:
            mode = None
            out['other'].append(line)
    return out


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


_ASCII_WORD_CHAR = re.compile(r"[A-Za-z0-9']")


def clean_headline(text: str, max_len: int = 80) -> str:
    """Normalize whitespace and truncate at a word boundary with `…` (never mid-word)."""
    clean = ' '.join(str(text or '').split())
    if not clean or max_len <= 0 or len(clean) <= max_len:
        return clean
    cut = clean[:max_len]
    if _ASCII_WORD_CHAR.fullmatch(cut[-1]) and _ASCII_WORD_CHAR.fullmatch(clean[max_len]):
        sep = re.search(r'[\s,;:(\[/\-—–][^ \t\r\n,;:(\[/\-—–]*$', cut)
        if sep and sep.start() >= max_len // 2:
            cut = cut[:sep.start()]
    cut = cut.rstrip(" \t.,;:-—–(/‘“\"'")
    return (cut or clean[:max_len].rstrip()) + '…'


def prose_points(text: str) -> str:
    """Keep short copy and existing Markdown intact. Never summarize a claim."""
    result = []
    for line in text.split('\n'):
        if (len(line) < 48 or line.startswith(('|', '>', '-', '*', '#', ' ', *_HEALTH_PREFIXES))
                or re.match(r'\d+[.)] ', line)):
            result.append(line)
        else:
            result.extend(bullet(part) for part in re.split(r'(?<=[。！？])(?=[^”’」』）】。！？])', line))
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


_PLAN_ORDER = re.compile(r'(?:(硬止损已触发)，)?计划([^，]+)，条件为([^，]+)，执行状态(.+)')
_HOLD_PLANS = frozenset({'今日计划持有观察', '今日保留现金，观察不下单', '按策略不提供减仓建议'})
_RISK_RECORD = re.compile(r'([^ ]+) · 已挂账 (\d+) 天，(.+) 复查，(累计 \d+ 次)')
_RISK_BREACH = re.compile(r'([^ ，]+)已触发，尚未结案')
_PEER_TAGS = (' 同业排名 ', ' 同业仅自身：', ' 同业参考：')


def _shown_risk_notices(risk_followups) -> set[tuple[str, str, int | None, str]]:
    """Keys `(ticker, rule, days_open, review_at)` already rendered in top **风险待复查**."""
    if not isinstance(risk_followups, dict) or risk_followups.get('status') != 'ok':
        return set()
    if 'notices' not in risk_followups:
        return set()
    shown = set()
    for item in risk_followups.get('notices') or []:
        if not isinstance(item, dict):
            continue
        subject = item.get('ticker') or item.get('leg') or '账户'
        rule = _DEBT_RULE.get(item.get('type'), '风控')
        days = item.get('days_open')
        due = str(item.get('review_at') or '')
        shown.add((subject, rule, days, due))
    return shown


def _format_plan_actions(items) -> list[str]:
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


def _format_risk_notes(code, items, actions, shown_risks) -> str:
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
    has_stop_action = any(a.startswith('硬止损已触发 · ') for a in actions)
    single_hard_stop = has_stop_action and list(by_rule) == ['硬止损']
    notes = []
    cited_top = False
    for rule, entry in by_rule.items():
        recs, has_breach = entry['recs'], entry['breach']
        if recs:
            for days, review_at, count_str in recs:
                if (code, rule, days, review_at) in shown_risks:
                    cited_top = True
                    status = '未结 · ' if has_breach else ''
                    notes.append(f'{rule}（{status}{count_str}）')
                else:
                    prefix = '' if single_hard_stop else f'{rule} · '
                    suffix = ' · 尚未结案' if has_breach else ''
                    notes.append(f'{prefix}已挂账 {days} 天 · {review_at} 复查 · {count_str}{suffix}')
        elif has_breach:
            if any(s[0] == code and s[1] == rule for s in shown_risks):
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


def _merge_plan_risks(lines, *, shown_risks=()):
    """Merge only adjacent sections with structured leading rows. Keep commentary in order."""
    action, risk = '**操作建议**', '**风险提示**'
    headings = [i for i, line in enumerate(lines) if line.startswith('**') and line.endswith('**')]
    if lines.count(action) != 1 or lines.count(risk) != 1:
        return lines
    start, split = lines.index(action), lines.index(risk)
    if headings.index(split) != headings.index(start) + 1:
        return lines

    plans, risks = {}, {}

    def read_rows(pos, target):
        while pos < len(lines) and not lines[pos]:
            pos += 1
        while pos < len(lines):
            code, _, detail = lines[pos].partition(' ')
            if not re.fullmatch(r'[A-Z0-9.-]+', code) or '|' in detail:
                break
            if target is plans:
                trade = _PLAN_ORDER.fullmatch(detail)
                if trade:
                    trigger, what, cond, status = trade.groups()
                    item = ('stop' if trigger else 'reduce', what, cond, status)
                elif detail in _HOLD_PLANS:
                    item = ('text', detail)
                else:
                    break
            else:
                record = _RISK_RECORD.fullmatch(detail)
                if record:
                    rule, days_str, review_at, count_str = record.groups()
                    item = ('record', rule, int(days_str), review_at, count_str)
                elif breach := _RISK_BREACH.fullmatch(detail):
                    item = ('breach', breach[1])
                else:
                    break
            target.setdefault(code, []).append(item)
            pos += 1
        return pos

    plan_end = read_rows(start + 1, plans)
    risk_end = read_rows(split + 1, risks)
    if not plans or not risks:
        return lines
    shown = set(shown_risks)
    rows = []
    for code in dict.fromkeys([*plans, *risks]):
        actions = _format_plan_actions(plans.get(code, []))
        notes = _format_risk_notes(code, risks.get(code, []), actions, shown)
        rows.append((code, '；'.join(actions) or '—', notes))
    grid = _table(['标的', '计划与执行', '风险记录'], rows)
    return [*lines[:start], '**操作建议与风险提示**', '', *grid, '',
            *lines[plan_end:split], '', *lines[risk_end:]]


def _is_prose_bullet(line: str) -> bool:
    return (line.startswith(BULLET)
            and not ('《' in line and '》（' in line)
            and not any(tag in line for tag in _PEER_TAGS))


def _report_points(body, table, *, shown_risks=()):
    """Reflow consecutive published lines only. Unknown formats keep their wording."""
    held = _holding_quotes(table)
    shown = set(shown_risks)
    out, rows = [], []
    section_name = headers = None

    def flush():
        if rows:
            out.extend(['', *_table(headers, rows), ''])
            rows.clear()

    for line in _merge_plan_risks(body.splitlines(), shown_risks=shown):
        if line.startswith('**') and line.endswith('**'):
            section_name = line
        code, _, detail = line.partition(' ')
        columns = None
        records = []
        if section_name == '**技术面**':
            match = re.fullmatch(r'报价 ([\d.]+)，当日涨跌 ([+-]?[\d.]+)%', detail)
            if match:
                price, change = match.groups()
                if _same_quote(held.get(code), price, change):
                    if out and out[-1] == section_name:
                        out.append('报价与当日涨跌见持仓表。')
                    continue
                columns = ['代码', '报价', '当日涨跌']
                records.append((code, price, change + '%'))
        elif section_name == '**操作建议**' and re.fullmatch(r'[A-Z0-9.-]+', code):
            trade = _PLAN_ORDER.fullmatch(detail)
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
                columns = ['标的', '项目', '内容']
        elif section_name == '**风险提示**' and re.fullmatch(r'[A-Z0-9.-]+', code):
            risk = _RISK_RECORD.fullmatch(detail)
            if risk:
                rule, days_str, review_at, count_str = risk.groups()
                columns = ['标的', '风险', '记录']
                if (code, rule, int(days_str), review_at) in shown:
                    records = [(code, rule, f'{count_str} · 详见上方风险待复查')]
                else:
                    records = [(code, rule, value) for value in
                               (f'已挂账 {days_str} 天', f'{review_at} 复查', count_str)]
            elif breach := _RISK_BREACH.fullmatch(detail):
                columns = ['标的', '风险', '记录']
                rule = breach[1]
                if any(s[0] == code and s[1] == rule for s in shown):
                    records.append((code, rule, '未结 · 详见上方风险待复查'))
                else:
                    records.append((code, rule, '已触发，尚未结案'))
        elif section_name == '**情绪面**':
            if re.fullmatch(r'(?:异动标的 )?[A-Z0-9.-]+', line):
                line = f'**{line}**'
            elif '《' in line and '》（' in line:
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
    return '\n'.join(out).strip()


def _holding_returns(table):
    rows = [[cell.strip() for cell in line.strip().strip('|').split('|')] for line in table]
    if not rows or rows[0][:1] != ['代码'] or not {'今日', '浮%'} <= set(rows[0]):
        return {}
    day, pnl = rows[0].index('今日'), rows[0].index('浮%')
    return {row[0]: (row[day], row[pnl]) for row in rows[2:] if len(row) == len(rows[0])}


def _signal_detail(detail, returns):
    """Remove only a matching analyzer quote. HK includes a name, US does not."""
    quote = re.fullmatch(r'(?:(.+?)\s*\|\s*)?今日([+-]\d+\.\d%) 浮([+-]\d+\.\d%)', detail)
    if not quote or not returns:
        return detail
    name, day, pnl = quote.groups()
    holding_day, holding_pnl = returns
    if pnl != holding_pnl or not re.fullmatch(r'[+-]\d+\.\d{1,2}%', holding_day):
        return detail
    # A two-decimal holding and a one-decimal signal can straddle a rounding tie.
    if abs(float(day[:-1]) - float(holding_day[:-1])) > 0.050001:
        return detail
    return name or ''


def render_report(title: str, block: str, prose: str, *, held=(), debts=(),
                  debts_error=None, session_review=None, risk_followups=None) -> str:
    """The open/mid/pm/close card. `held` and `debts` are the same inputs the
    intraday card gets (`plans.plan_holds`, `risk.open_debts`), so a stop is a
    to-do, a held stance or an owed exit by one rule on both."""
    parts = parse_report_block(block)
    title = re.sub(r'\b20\d\d-(\d\d)-(\d\d)\b', r'\1/\2', title or '')
    lines = [title_line(title)] if title else []
    lines += summary_lines(parts['book'], parts['risk'])
    other, note = plan_summary(parts['other'], bullet_alerts=False)
    if other:
        lines += ['', *other]
    if parts['table']:
        lines += ['', *parts['table']]
    open_orders = [order.replace(' | ', '｜') for order in parts['orders']]
    ordered = order_tickers(open_orders)
    action = action_rows(open_orders=open_orders)
    # As in the intraday card: a stop whose ticker already has an order is that
    # order, and one the plan holds stays a signal (`stop_is_action`).
    stops = [sig for sig in parts['signals'] if sig['kind'].startswith('STOP')
             and stop_is_action(sig['ticker'], ordered=ordered, held=held)]
    for sig in stops:
        why = '；'.join(sig['reasons'])
        action.append(bullet(f"{ticker(sig['ticker'])} 止损线已破 · {sig['detail']}"
                             + (f' · {why}' if why else '')))
    lines += section(ACTION, action)
    if note:
        lines += ['', note]
    lines += section(DEBTS, debt_rows(debts, ordered=ordered, held=held, error=debts_error))
    lines += review_sections(session_review, risk_followups, compact=True)

    returns = _holding_returns(parts['table'])

    def signal_row(sig):
        notes = []
        if sig['kind'].startswith('STOP') and sig['ticker'] in held:
            notes.append(HELD_BY_PLAN)
        detail = _signal_detail(sig['detail'], returns.get(sig['ticker']))
        if detail:
            notes.append(detail)
        notes.extend(sig['reasons'])
        return sig['ticker'], sig['kind'], ' · '.join(notes) or '—'

    signals = [signal_row(sig) for sig in parts['signals']
               if sig not in stops and not (sig['kind'].startswith('STOP') and sig['ticker'] in ordered)]
    lines += _event_section(SIGNALS, _table(['代码', '信号', '状态 / 说明'], signals))
    lines += section(NEWS, [
        bullet(f"{ticker(item['ticker'])}{' ' + item['mark'] if item['mark'] else ''} · {item['count']} 条"
               + (' · ' + '；'.join(clean_headline(t) for t in item['titles'] if clean_headline(t))
                  if item['titles'] else ''))
        for item in parts['news']])
    body = _report_points(prose_markdown(prose), parts['table'],
                          shown_risks=_shown_risk_notices(risk_followups))
    if body and body.strip() != JUDGMENT:
        if JUDGMENT not in body.splitlines():
            lines += ['', JUDGMENT]
        lines += ['', body]
    else:
        summary = f'本档有 {len(action)} 项待核对，请先确认订单执行情况。' if action else '本卡未列出新的待处理项。'
        if signals:
            summary += f'另有 {len(signals)} 条观察信号，触发信号不代表成交。'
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


def _usd(value, digits: int) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float('inf'), float('-inf')) or value < 0:
        return None
    return f'{value:.{digits}f}'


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
        first = f'{first}  [{usage_meter(pct)}] {pct}%'
    second = []
    turn = _usd(turn_usd, 4)
    if turn is not None:
        second.append(f'↑{turn}$')
    day = _usd(day_usd, 3)
    if day is not None:
        second.append(f'Σ{day}$')
    if (isinstance(cache_hit_pct, (int, float)) and not isinstance(cache_hit_pct, bool)):
        second.append(f'hit {_js_round(max(0.0, min(100.0, float(cache_hit_pct))))}%')
    lines = ([first] if first else []) + (['  '.join(second)] if second else [])
    if not lines:
        return ''
    return '```text\n' + '\n'.join(lines) + '\n```'
