"""Scalar display contract for scheduled market reports and intraday judgments.

Only declared paths can become measurement tokens. A # consumes a list index,
a $ consumes a ticker key. No inference from suffixes or rendered language.
"""
from dataclasses import dataclass, replace
from math import isfinite
import re

# Suffixes include display spacing. Non-market formatters share these constants
# without acquiring the market report's field permissions.
SHARES = ' 股'
DAYS = ' 天'
TIMES = ' 次'
PERCENT = '%'
POINTS = ' 个百分点'
MULTIPLE = ' 倍'
CURRENCIES = {'hk': ' HKD', 'us': ' USD'}

TICKER = re.compile(r'[A-Za-z0-9^][A-Za-z0-9.^-]{0,15}')


def number(value):
    if type(value) not in (int, float) or isinstance(value, float) and not isfinite(value):
        raise ValueError('缺有限数值')
    return str(value)


def percent(value):
    if isinstance(value, float):
        return number(round(value, 2) or 0.0)
    return number(value)


@dataclass(frozen=True)
class Metric:
    name: str
    unit: str = ''
    echo: str = ''
    template: str = '{subject} {name}为 {value}。'

    def __post_init__(self):
        if not self.name.strip() or '{name}' not in self.template or '{value}' not in self.template:
            raise ValueError('指标声明须提供名称及包含指标名和数值的显示模板')

    def format(self, value):
        return (percent(value) if self.unit == PERCENT else number(value)) + self.unit


@dataclass(frozen=True)
class Measurement:
    subject: str
    metric: Metric

    def sentence(self, value):
        return self.metric.template.format(subject=self.subject, name=self.metric.name, value=value)


def count(name, unit):
    return Metric(name, unit, template='{subject}{name} {value}')


_QUOTES = {
    'current_price': Metric('现价'), 'price': Metric('现价'),
    'today_change_pct': Metric('今日涨跌幅', PERCENT), 'pct_1d': Metric('当日涨跌幅', PERCENT),
    'shares': Metric('持仓数量', SHARES), 'breakeven_pct': Metric('回本所需涨幅', PERCENT),
    'pnl_percent': Metric('浮动盈亏比例', PERCENT),
}
_MONEY = {
    'market_value': Metric('市值', '@currency'), 'today_pnl': Metric('今日盈亏', '@currency'),
    'total_pnl': Metric('浮动盈亏', '@currency'), 'cost_value': Metric('持仓成本', '@currency'),
}

# Parent path -> (subject source, fields). The field name is always literal.
SCHEMA = {
    'holdings/$': ('key', {**_QUOTES, **_MONEY}),
    'full_holdings/#': ('row', {**_QUOTES, **_MONEY}),
    'account_summary': ('组合', {**_MONEY, 'realized_pnl': Metric('已实现盈亏', '@currency'),
                             'total_pnl_pct': Metric('浮动盈亏比例', PERCENT),
                             'leverage_pct': Metric('杠杆比例', PERCENT)}),
    'plan_context/open/#': ('row', {
        'condition_price': Metric('计划触发价', echo='action'),
        'shares': Metric('计划数量', SHARES, 'action'),
        'pct': Metric('计划仓位比例', PERCENT),
    }),
    'plan_context': ('沿用', {'carried_over': count('旧计划', ' 条')}),
    'plan_triggers/#': ('row', {
        'last': Metric('现价'), 'through_pct': Metric('穿越幅度', PERCENT),
        'restated_count': Metric('计划重述次数', TIMES),
        'condition_price': Metric('触发价'), 'shares': Metric('触发数量', SHARES),
    }),
    'risk_debts/#': ('row', {'days_open': Metric('风险挂账时间', DAYS, 'risk'),
                             'overdue_days': Metric('逾期时间', DAYS)}),
    'risk_followups/rows/#': ('row', {'days_open': Metric('风险挂账时间', DAYS),
                                      'recurrence_count': Metric('累计次数', TIMES)}),
    'quote_coverage': ('本档', {
        'refreshed': Metric('已刷新行情', ' 只', template='{name} {value}'),
        'active': Metric('在场持仓', ' 只', template='{name} {value}'),
        'unrefreshed': Metric('未刷新行情', ' 只', template='{name} {value}'),
    }),
    'leverage_legs/#': ('row', {
        'multiple': Metric('杠杆倍数', MULTIPLE), 'gap_pp': Metric('跟踪偏差', POINTS),
        'leg_pct': Metric('实际涨跌幅', PERCENT), 'expected_pct': Metric('理论涨跌幅', PERCENT),
        'underlying_pct': Metric('标的涨跌幅', PERCENT),
    }),
    'index_direction': ('港股', {'hsi_pct': Metric('恒指涨跌幅', PERCENT), 'hstech_pct': Metric('恒科涨跌幅', PERCENT)}),
    'signal_count': ('本档', {key: count(name, ' 只') for key, name in
                            [('alert', '预警'), ('watch', '观察'), ('stop', '止损'), ('trim', '减仓')]}),
    'session_review/counts': ('计划', {key: count(name, ' 条') for key, name in
                                     [('followed', '已执行'), ('not_followed', '未执行'),
                                      ('unknown', '未知'), ('passive', '被动')]}),
    'anomalies/#': ('row', {'move_pct': Metric('异动幅度', PERCENT)}),
    'peer_scan/$': ('key', {'rank': Metric('同业排名'), 'rank_size': Metric('同业样本数', ' 只'),
                            'self_pct_1d': Metric('当日涨跌幅', PERCENT),
                            'leverage_multiple': Metric('杠杆倍数', MULTIPLE)}),
    'peer_scan/$/top_3/#': ('peer', {'pct_1d': Metric('同业参考', PERCENT, template='{subject} {name}：{value}')}),
    'trigger_prices/$/#': ('key', {'price': Metric('触发价')}),
    'live_information': ('本档', {'items|count': count('资讯', ' 条')}),
}


def fields_for(parent):
    return SCHEMA[parent][1]


def units():
    return {m.unit.strip() for _, fields in SCHEMA.values() for m in fields.values()
            if m.unit and m.unit != '@currency'} | {u.strip() for u in CURRENCIES.values()}


def _subjects(ctx, path, base='/ctx', ticker=None):
    if not path:
        if isinstance(ctx, dict):
            yield base, ctx, ticker
        return
    head, *rest = path
    if head == '#' and isinstance(ctx, list):
        for i, row in enumerate(ctx):
            yield from _subjects(row, rest, f'{base}/{i}', ticker)
    elif head == '$' and isinstance(ctx, dict):
        for key, row in ctx.items():
            if isinstance(key, str) and TICKER.fullmatch(key):
                yield from _subjects(row, rest, f'{base}/{key}', key)
    elif isinstance(ctx, dict) and head in ctx:
        yield from _subjects(ctx[head], rest, f'{base}/{head}', ticker)


def catalog(ctx):
    """Bind declarations to one generation, with no wildcard lookup at expansion."""
    result = {}
    for pattern, (source, fields) in SCHEMA.items():
        for base, row, key in _subjects(ctx, pattern.split('/')):
            subject = {'key': key, 'peer': key, 'row': row.get('ticker')}.get(source, source)
            if source in ('row', 'peer') and not (isinstance(row.get('ticker'), str)
                                                  and TICKER.fullmatch(row['ticker'])):
                continue
            for field, metric in fields.items():
                leaf, _, mode = field.partition('|')
                value = row.get(leaf)
                if mode == 'count':
                    if not isinstance(value, list):
                        continue
                elif pattern == 'trigger_prices/$/#' and isinstance(value, str):
                    pass  # ClaimRenderer validates the exact price text before formatting.
                elif type(value) not in (int, float) or isinstance(value, float) and not isfinite(value):
                    continue
                if metric.unit == '@currency':
                    unit = CURRENCIES.get(ctx.get('market'))
                    if not unit:
                        continue
                    metric = replace(metric, unit=unit)
                if source == 'peer':
                    self_only = row['ticker'] == key and ctx['peer_scan'][key].get('rank_size') == 1
                    prefix = '' if self_only else row['ticker'] + ' '
                    if float(percent(value)) > 0:
                        prefix += '+'
                    metric = replace(metric, name='同业仅自身' if self_only else metric.name,
                                     template=metric.template.replace('{value}', prefix + '{value}'))
                result[f'{base}/{field}'] = Measurement(subject, metric)
    return result
