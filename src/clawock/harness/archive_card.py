"""Read-only replay of pre-structured cards. Never imported by publishers."""
import re

from . import chat_card
from .chat_card import _section_bounds, _table, _normalize_shown_risks, observation_table


def replay_observations(book, groups, radar, conflicts, limit):
    compact = {code: (pct, [_legacy_compact_event(e) for e in events], _legacy_compact_note(note or ''))
               for code, (pct, events, note) in groups.items()}
    return observation_table(book, compact, radar, conflicts, limit)


def replay_report(title, block, prose, *, risk_followups=None):
    shown = chat_card._shown_risk_notices(risk_followups)
    body = replay_sections(chat_card.prose_markdown(prose), shown_risks=shown)
    return chat_card.render_report(title, block, body, risk_followups=risk_followups)


def replay_sections(body, table=(), *, shown_risks=()):
    shown = _normalize_shown_risks(shown_risks)
    lines = _legacy_merge_plan_risks_from_text(body.splitlines(), shown=shown)
    section = headers = None
    out, rows = [], []
    for line in [*lines, '']:
        if line.startswith('**') and line.endswith('**'):
            section = line
        code, _, detail = line.partition(' ')
        columns, records = _legacy_parse_section_row(section, code, detail, shown)
        if rows and columns != headers:
            out.extend(['', *_table(headers, rows), ''])
            rows.clear()
        if columns:
            headers = columns
            rows.extend(records)
        else:
            out.append(line)
    return chat_card._report_points('\n'.join(out), table)


def _legacy_compact_event(event: str) -> str:
    """Quarantined label shortening for direct legacy `observation_table` callers."""
    return (event.replace('首入观察·偏高位/追高风险', '首观偏高位追高险')
            .replace('首入观察区间', '首入区间')
            .replace('观察区间变档', '区间变档')
            .replace('T+0 转为', 'T+0→'))


def _legacy_compact_note(note: str) -> str:
    """Quarantined label shortening for direct legacy `observation_table` callers."""
    return re.sub(r'^HSTECH (?=[+-])', '恒科', note)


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
