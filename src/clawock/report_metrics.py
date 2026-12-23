"""Scalar display contract for all publication claims.

Only declared paths can become measurement tokens. A # consumes a list index,
a $ consumes a ticker key. No inference from suffixes or rendered language.
"""
from dataclasses import dataclass, replace
from math import isfinite
from decimal import Decimal, InvalidOperation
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

HKD, USD = CURRENCIES['hk'], CURRENCIES['us']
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

    style: str = ''
    whole_line: bool = False
    offer: bool = True
    snapshot_only: bool = False
    reading: bool = False
    snapshot_style: str = ''
    snapshot_unit: str = ''
    inline_units: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.name.strip() or '{name}' not in self.template or '{value}' not in self.template:
            raise ValueError('指标声明须提供名称及包含指标名和数值的显示模板')

    def format(self, value, *, snapshot=False, digits=2, sign=False, currency=''):
        unit = (self.snapshot_unit or self.unit) if snapshot else self.unit
        if self.style == 'decimal':
            spec = f"{'+' if sign else ''},.{digits}f"
            return currency + format(value, spec) + unit
        if self.style == 'fixed':
            return format(value, f"{'+' if sign else ''}.{digits}f") + unit
        if self.style == 'preview_scalar':
            return format(value, f'.{digits}f').rstrip('0').rstrip('.') or '0'
        if self.style == 'preview_number':
            return format(value, f'.{digits}g')
        if self.style == 'preview_percentage':
            return format(value, f"{'+' if sign else ''}.{digits}g") + unit
        if self.style == 'price_text':
            number_value = float(value)
            return (str(int(number_value)) if number_value.is_integer()
                    else str(value)) + unit
        if self.style == 'distance':
            body = (f'{value:+.{digits}f}' if value > 0
                    else f'{abs(value):.{digits}f}')
            return body + unit
        raw = number(value)
        style = (self.snapshot_style if snapshot else '') or self.style
        if style in ('ratio', 'confidence'):
            if style == 'confidence' and not 0 <= value <= 1:
                raise ValueError('信心须在零到一之间')
            return (f'信心 {round(value * 100)}' if style == 'confidence'
                    else f'{value * 100:.{digits}f}') + unit
        if style == 'compact':
            return f'{value:g}' + unit
        if style == 'tight':
            return raw + unit.strip()
        if style == 'rank':
            return raw
        if style == 'signed':
            return ('+' if float(percent(value)) > 0 else '') + percent(value) + unit
        return (percent(value) if unit == PERCENT else raw) + unit


@dataclass(frozen=True)
class Measurement:
    subject: str
    metric: Metric

    def sentence(self, value):
        if self.metric.style == 'confidence':
            return value
        return self.metric.template.format(subject=self.subject, name=self.metric.name, value=value)


def count(name, unit):
    return Metric(name, unit, template='{subject}{name} {value}')


def price(name):
    return Metric(name, style='price')


_QUOTES = {
    'current_price': price('现价'), 'price': price('现价'),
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
    'holdings/$': ('key', {**_QUOTES, **_MONEY,
                            'today_change_pct': replace(_QUOTES['today_change_pct'], reading=True)}),
    'full_holdings/#': ('row', {**_QUOTES, **_MONEY}),
    'account_summary': ('组合', {**_MONEY, 'realized_pnl': Metric('已实现盈亏', '@currency'),
                             'total_pnl_pct': Metric('浮动盈亏比例', PERCENT),
                             'leverage_pct': Metric('杠杆比例', PERCENT)}),
    'plan_context/open/#': ('row', {
        'confidence': Metric('信心', PERCENT, style='confidence', offer=False),
        'condition_price': Metric('计划触发价', echo='action'),
        'shares': Metric('计划数量', SHARES, 'action', snapshot_style='tight'),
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
        'multiple': Metric('杠杆倍数', MULTIPLE, snapshot_style='compact'), 'gap_pp': Metric('跟踪偏差', POINTS),
        'leg_pct': Metric('实际涨跌幅', PERCENT), 'expected_pct': Metric('理论涨跌幅', PERCENT),
        'underlying_pct': Metric('标的涨跌幅', PERCENT),
    }),
    'index_direction': ('指数', {'ndx_pct': Metric('纳斯达克100涨跌幅', PERCENT, reading=True),
                              'spx_pct': Metric('标普500涨跌幅', PERCENT, reading=True),
                              'dji_pct': Metric('道指涨跌幅', PERCENT, reading=True),
                              'hsi_pct': Metric('恒指涨跌幅', PERCENT, reading=True), 'hstech_pct': Metric('恒科涨跌幅', PERCENT, reading=True)}),
    'signal_count': ('本档', {key: replace(count(name, ' 只'), inline_units=('条',)) for key, name in
                            [('alert', '预警'), ('watch', '观察'), ('stop', '止损'), ('trim', '减仓')]}),
    'session_review/counts': ('计划', {key: count(name, ' 条') for key, name in
                                     [('followed', '已执行'), ('not_followed', '未执行'),
                                      ('unknown', '未知'), ('passive', '被动')]}),
    'anomalies/#': ('row', {'move_pct': Metric('异动幅度', PERCENT)}),
    'peer_scan/$': ('key', {'top_3|count': Metric('同业展示数', snapshot_only=True),
                            'rank': Metric('同业排名'), 'rank_size': Metric('同业样本数', ' 只', snapshot_style='rank'),
                            'self_pct_1d': Metric('当日涨跌幅', PERCENT),
                            'leverage_multiple': Metric('杠杆倍数', MULTIPLE, snapshot_style='compact')}),
    'peer_scan/$/top_3/#': ('peer', {'pct_1d': Metric('同业参考', PERCENT, snapshot_style='signed', template='{subject} {name}：{value}')}),
    'trigger_prices/$/#': ('key', {'price': price('触发价')}),
    'live_information': ('本档', {'items|count': count('资讯', ' 条')}),
}


_BOOK = {
    'hk_pnl_hkd': Metric('港股盈亏', HKD), 'us_pnl_usd': Metric('美股盈亏', USD),
    'usd_base_total': Metric('美元合计', USD), 'hkd_base_total': Metric('港元合计', HKD),
    'fx_used': Metric('折算汇率'),
}
_PACKET = {
    **_QUOTES, 'session_change_pct': Metric('本场涨跌幅', PERCENT),
    'pnl_pct': Metric('盈亏比例', PERCENT), 'cost_basis': price('成本价'),
    'day_high': price('日高'), 'day_low': price('日低'),
}
_NAV = {
    'total_nav_usd': Metric('总净值', USD), 'fx_rate_usdhkd': Metric('美元兑港元汇率'),
    'us_value_usd': Metric('美股市值', USD), 'us_cash_usd': Metric('美元现金', USD),
    'hk_value_hkd': Metric('港股市值', HKD), 'hk_cash_hkd': Metric('港元现金', HKD),
}
_PERIOD = {'plan_days': Metric('计划天数'), 'plan_decisions': Metric('计划决策数'),
           'decision_episodes': Metric('决策事件数')}
_RISK = {'vol_30d_annualized': Metric('年化波动率', PERCENT, style='ratio'),
         'max_dd_30d': Metric('最大回撤', PERCENT, style='ratio'),
         'sharpe_30d': Metric('夏普比率'), 'n_returns': Metric('收益样本数'),
         'expected_shortfall_95': Metric('预期尾部损失', PERCENT, style='ratio'),
         'ewma_vol_annualized': Metric('EWMA 年化波动率', PERCENT, style='ratio')}
_RATE = Metric('胜率', PERCENT, style='ratio', offer=False)
_SAMPLE = Metric('已结样本', offer=False, snapshot_unit=' 个样本')
_EXECUTION = {k: Metric(name, offer=False, snapshot_unit=TIMES) for k, name in
              [('followed', '执行'), ('not_followed', '未执行'), ('unknown', '判不了')]}
_CONFIDENCE = Metric('信心', PERCENT, style='confidence')
_SIZE = {'shares': Metric('计划股数', SHARES), 'pct': Metric('比例', PERCENT)}
_CONDITION = {'price': price('价格'), 'valid_for_sessions': Metric('有效交易日')}
_TRIM = {'shares_to_review_line': Metric('到复查线需减股数', SHARES),
         'remaining_shares_at_review_line': Metric('到复查线剩余股数', SHARES),
         'post_trim_weight_pct': Metric('剩余权重', PERCENT)}
_SUMMARY_ROW = {
    'n_episodes': _SAMPLE, 'win_rate': _RATE,
    'avg_benefit_pct': Metric('平均收益', PERCENT, offer=False),
    'capital_weighted_benefit_pct': Metric('资金加权收益', PERCENT, offer=False),
    'capital_coverage_pct': Metric('资金覆盖比例', PERCENT, offer=False),
}
_CALIBRATION = {
    'n': _SAMPLE,
    'brier': Metric('布里尔分数', offer=False),
    'baseline_loo': Metric('留一基准布里尔分数', offer=False),
    'baseline_constant': Metric('常数基准布里尔分数', offer=False),
    'baseline_coinflip': Metric('抛硬币基准布里尔分数', offer=False),
    'base_rate': Metric('基准胜率', PERCENT, style='ratio', offer=False),
    'mean_confidence': Metric('平均信心', PERCENT, style='ratio', offer=False),
}
_DECISION_FIELDS = {
    'confidence': _CONFIDENCE,
    'expected_move_pct': Metric('预期涨跌幅', PERCENT),
    'simulated_entry_price': price('模拟入场价'),
    'invalidation_price': price('失效价'),
    'horizon_sessions': Metric('评估期限'),
}
_EVALUATION = {
    'benefit_t1_pct': Metric('T+1 收益', PERCENT),
    'benefit_t5_pct': Metric('T+5 收益', PERCENT),
    'benefit_t20_pct': Metric('T+20 收益', PERCENT),
    'underlying_return_t1_pct': Metric('标的 T+1 涨跌', PERCENT),
    'execution_price': price('执行价'),
    'reference_price': price('参考价'),
    'capital': Metric('评估资金'),
    'episode_mean_money': Metric('事件平均金额'),
    'episode_n_settled': Metric('事件已结样本'),
}
# Absolute paths are separate evidence roots. All other paths are relative to /ctx.
SCHEMA.update({
    '/display': ('程序表格', {
        'number': Metric('数值', style='decimal', snapshot_only=True),
        'money': Metric('金额', style='decimal', snapshot_only=True),
        'percentage': Metric('百分比', PERCENT, style='fixed', snapshot_only=True),
        'confidence': Metric('信心', PERCENT, style='fixed', snapshot_only=True),
        'ratio': Metric('比例', PERCENT, style='ratio', snapshot_only=True),
        'plain_number': Metric('数值', style='fixed', snapshot_only=True),
        'compact_number': Metric('数值', style='compact', snapshot_only=True),
        'compact_percentage': Metric('百分比', PERCENT, style='compact', snapshot_only=True),
        'distance': Metric('距离', style='distance', snapshot_only=True),
        'price_text': Metric('价格', style='price_text', snapshot_only=True),
        'points': Metric('差值', 'pp', style='fixed', snapshot_only=True),
        'basis_points': Metric('基点', ' bp', style='decimal', snapshot_only=True),
        'preview_scalar': Metric('数值', style='preview_scalar', snapshot_only=True),
        'preview_number': Metric('数值', style='preview_number', snapshot_only=True),
        'preview_percentage': Metric('百分比', PERCENT, style='preview_percentage', snapshot_only=True),
    }),
    '': ('本期', {'plan_days': _PERIOD['plan_days'], 'items|count': Metric('记录数', ' 条'),
                 'decision_episodes|count': Metric('决策事件数'), 'plans|count': Metric('计划数'),
                 'snapshots|count': Metric('快照数'), 'pct_1d': _QUOTES['pct_1d'],
                 'market_value_hkd': Metric('市值', HKD), 'shares': _QUOTES['shares'],
                 'net_flow_hkd': Metric('净流入', HKD), 'net_outflow_hkd': Metric('净流出', HKD)}),
    'move': ('本场', {'today_change_pct': _QUOTES['today_change_pct']}),
    'watch': ('观察标的', {'price': price('价格')}),
    'book_totals': ('组合', _BOOK), 'fx': ('美元兑港元', {'rate': Metric('汇率')}),
    '/packet/portfolio/book_totals': ('组合', _BOOK),
    '/packet/tickers/$/facts': ('key', _PACKET),
    '/packet/swap_targets/$/facts': ('key', _PACKET),
    '/decision': ('decision', {'confidence': _CONFIDENCE}),
    '/decision/size': ('decision', _SIZE),
    '/decision/condition': ('decision', _CONDITION),
    '/decision/trim_at_mark': ('decision', {k: replace(v, name='现价' + v.name) for k, v in _TRIM.items()}),
    '/decision/trim_at_trigger': ('decision', {k: replace(v, name='触发价' + v.name) for k, v in _TRIM.items()}),
    '/compute/@': ('计算回执', {
        'value': Metric('计算值'), 'value_pct': Metric('计算比例', PERCENT),
        'value_pp': Metric('计算差值', POINTS), 'value_multiple': Metric('计算倍数', MULTIPLE),
        'value_sigma': Metric('标准差倍数', ' σ'),
    }),
    'breakeven_math/rows/#': ('row', {
        'chop_drag_pct_per_month': Metric('每月横盘衰减', PERCENT, whole_line=True),
        'pnl_pct': Metric('盈亏比例', PERCENT), 'breakeven_need_pct': Metric('回本所需涨幅', PERCENT),
        'underlying_need_if_1x_pct': Metric('无杠杆标的回本所需涨幅', PERCENT),
        'underlying_vol_pct': Metric('标的波动率', PERCENT),
        'underlying_need_2x_6m_pct': Metric('半年回本所需涨幅', PERCENT),
    }),
    'breakeven_math': ('组合', {'priced_chop_drag_sum_pct_per_month': Metric('已计价标的每月横盘衰减算术和', PERCENT, whole_line=True)}),
    'bundle_evidence': ('本周', _PERIOD),
    'bundle_evidence/nav_points/#': ('本周', _NAV),
    'bundle_evidence/nav_change': ('本周', {
        'start_total_nav_usd': Metric('期初净值', USD), 'end_total_nav_usd': Metric('期末净值', USD),
        'end_usd': Metric('期末净值', USD), 'change_usd': Metric('净值变动', USD),
        'change_pct': Metric('净值变化率', PERCENT),
    }),
    'decision_episodes/#': ('row', _DECISION_FIELDS),
    'decision_episodes/#/evaluation': ('parent', _EVALUATION),
    'decision_episodes/#/forecast': ('parent', {
        'level': price('预测价位'), 'probability': Metric('预测概率', PERCENT, style='ratio'),
        'horizon_sessions': Metric('预测期限'),
    }),
    'decision_episodes/#/calibration': ('parent', {
        'signal_size_multiplier': Metric('信号仓位倍数', MULTIPLE),
        'calibrated_probability': Metric('校准概率', PERCENT, style='ratio'),
        'resolved_level_n': Metric('分层样本数'), 'prior_episodes': Metric('先验样本数'),
    }),
    'decision_metrics': ('本期', {
        'episodes': Metric('决策事件数'), 'raw_decisions': Metric('决策数'),
        'settled_episodes': Metric('已结事件数'), 'brier': Metric('布里尔分数', offer=False),
        'brier_baseline_loo': Metric('留一基准布里尔分数', offer=False),
        'brier_baseline_constant': Metric('常数基准布里尔分数', offer=False),
        'brier_baseline_coinflip': Metric('抛硬币基准布里尔分数', offer=False),
        'window_days': Metric('统计窗口', DAYS, offer=False),
        'base_rate': Metric('基准胜率', PERCENT, style='ratio', offer=False),
        'mean_confidence': Metric('平均信心', PERCENT, style='ratio', offer=False),
        'active_overrides': Metric('主动覆盖数', offer=False),
    }),
    'decision_metrics/by_driver/@': ('key', _SUMMARY_ROW),
    'reflections/$': ('key', {'n': _SAMPLE, 'win_rate': _RATE}),
    'risk_guardrail/hard_stop_watch/#': ('row', {
        'pnl_pct': Metric('浮亏比例', PERCENT),
    }),
    'risk_guardrail/hard_stop_watch/#/standing': ('parent', {
        'days_open': Metric('风险挂账时间', DAYS), 'threshold_days': Metric('风险复查期限', DAYS),
    }),
    'risk_guardrail/hard_stop_watch/#/adaptive': ('parent', {
        'days_since_reissue': Metric('距上次重提', DAYS),
    }),
    'risk_guardrail/breaches/#': ('row', {
        'pnl_pct': Metric('浮亏比例', PERCENT),
    }),
    'risk_guardrail/breaches/#/standing': ('parent', {
        'days_open': Metric('风险挂账时间', DAYS), 'threshold_days': Metric('风险复查期限', DAYS),
    }),
    'risk_guardrail/breaches/#/adaptive': ('parent', {
        'days_since_reissue': Metric('距上次重提', DAYS),
    }),
    'risk_guardrail/concentration_reviews/#': ('row', {
        'weight_pct': Metric('持仓权重', PERCENT), 'review_pct': Metric('复核线', PERCENT),
    }),
    'risk_guardrail/concentration_reviews/#/trim_inputs': ('parent', {
        'shares': Metric('计划股数', SHARES), 'value': Metric('持仓市值'), 'total': Metric('组合腿总值'),
        'price': price('价格'), 'lot_size': Metric('每手股数', SHARES),
        'target_pct': Metric('目标权重', PERCENT),
    }),
    'risk_guardrail/concentration_reviews/#/trim_to_review_line': ('parent', {
        'shares': Metric('计划股数', SHARES), 'value': Metric('持仓市值'),
        'price': price('价格'), 'target_pct': Metric('目标权重', PERCENT),
        **_TRIM,
    }),
})
for kind, label in [('active', '主动'), ('passive', '被动')]:
    SCHEMA[f'decision_metrics/{kind}'] = (label, _SUMMARY_ROW)
    SCHEMA[f'decision_metrics/execution_by_kind/{kind}'] = (label, {
        **_EXECUTION,
        'n': Metric('总数', TIMES, offer=False),
        'known': Metric('已知', TIMES, offer=False),
        'pending': Metric('待定', TIMES, offer=False),
        'stranded': Metric('搁置', TIMES, offer=False),
        'rate': Metric('执行率', PERCENT, style='ratio', offer=False),
    })
for table in ('by_action', 'by_condition', 'by_strategy', 'by_technical_setup'):
    SCHEMA[f'decision_metrics/{table}/@'] = ('key', _SUMMARY_ROW)
for window in ('active', 'passive', 'all'):
    SCHEMA[f'decision_metrics/calibration/{window}'] = ('校准', _CALIBRATION)
for parent in ('risk_metrics', 'current_risk'):
    SCHEMA[parent + '/correlation'] = ('组合', {
        'diversification_ratio': Metric('分散比'), 'effective_names': Metric('有效持仓数'),
        'effective_bets': Metric('有效风险来源数'), 'var_95': Metric('在险价值', PERCENT, style='ratio'),
        'expected_shortfall_95': _RISK['expected_shortfall_95'],
        'cluster_rho': Metric('平均相关性', PERCENT, style='ratio'),
        'covered_weight_pct': Metric('覆盖权重', PERCENT),
    })
    SCHEMA[parent + '/combined'] = ('组合', _RISK)
    SCHEMA[parent + '/leveraged_exposure'] = ('组合', {
        'combined_avg': Metric('平均杠杆', MULTIPLE), 'margin_at_risk_pct': Metric('保证金风险占比', PERCENT),
        'us_leverage_factor_avg': Metric('美股平均杠杆', MULTIPLE),
        'hk_leverage_factor_avg': Metric('港股平均杠杆', MULTIPLE),
    })
    for leg, label, beta in [('hk', '港股', 'beta_hsi'), ('us', '美股', 'beta_spx')]:
        SCHEMA[f'{parent}/{leg}'] = (label, {**_RISK, beta: Metric('市场贝塔')})
for leg, label, currency in [('us', '美股', USD), ('hk', '港股', HKD)]:
    SCHEMA[f'bundle_evidence/nav_change/legs/{leg}_{currency.strip().lower()}'] = (label, {
        'start': Metric('期初净值', currency), 'end': Metric('期末净值', currency),
        'change': Metric('净值变动', currency), 'change_pct': Metric('净值变化率', PERCENT),
    })
    parent = f'snapshots/#/portfolios/{leg}_stocks'
    SCHEMA[parent] = (label, {'total_current_value': Metric('市值', currency),
                              'cash': Metric('现金', currency), 'total_pnl': Metric('盈亏', currency),
                              'today_total_change': Metric('当日变化', currency)})
    SCHEMA[parent + '/holdings/#'] = ('row', {**_QUOTES, 'current_value': Metric('市值', currency)})
    morning = f'portfolio/portfolios/{leg}_stocks'
    SCHEMA[morning] = (label, {
        'total_current_value': Metric('市值', currency), 'total_pnl': Metric('盈亏', currency),
        'total_pnl_percent': Metric('浮动盈亏比例', PERCENT),
        'today_total_change': Metric('当日变化', currency),
        f'cash_{leg}': Metric('现金', currency),
    })
    SCHEMA[morning + '/holdings/#'] = ('row', {
        **_QUOTES, 'current_value': Metric('市值', currency), 'market_value': Metric('市值', currency),
        'pnl_abs': Metric('浮动盈亏', currency), 'cost_basis': price('成本'),
    })
    SCHEMA[f'concentration/{leg}'] = ('组合', {
        'hhi': Metric('集中度 HHI'),
        'top2_pct': Metric('前二集中度', PERCENT),
        'leg_total': Metric('腿总值', currency),
    })
    SCHEMA[f'concentration/{leg}/valuation'] = ('组合', {
        'cost_carried_pct': Metric('成本结转占比', PERCENT),
        'cost_count': Metric('成本结转标的数'),
        'unavailable_count': Metric('无法估值标的数'),
    })
    SCHEMA[f'concentration/{leg}/weights/#'] = ('row', {
        'value': Metric('持仓市值', currency),
        'weight_pct': Metric('持仓权重', PERCENT),
    })
for parent in ('decision_episodes/#', 'plans/#/data/decisions/#'):
    SCHEMA[parent + '/size'] = ('parent', _SIZE)
    SCHEMA[parent + '/condition'] = ('parent', _CONDITION)
SCHEMA['plans/#/data/decisions/#'] = ('parent', _DECISION_FIELDS)
SCHEMA['plans/#/data/decisions/#/forecast'] = ('parent', {
    'level': price('预测价位'), 'probability': Metric('预测概率', PERCENT, style='ratio'),
    'horizon_sessions': Metric('预测期限'),
})
SCHEMA['plans/#/data'] = ('本周', {'fx_rate_usdhkd': Metric('美元兑港元汇率')})
SCHEMA['plans/#/data/book'] = ('本周', {
    'usd_total_pnl': Metric('美元合计盈亏', USD), 'hkd_total_pnl': Metric('港元合计盈亏', HKD),
    'hk_leg_hkd': Metric('港股腿盈亏', HKD), 'us_leg_usd': Metric('美股腿盈亏', USD),
})


def numeric(value):
    """Coerce numeric table cells only. Author tokens require typed measurements."""
    if isinstance(value, bool) or value is None:
        return None
    if not isinstance(value, (int, float)):
        value = str(value).replace(',', '').strip()
    try:
        return float(value)
    except OverflowError:
        return float('inf')
    except (TypeError, ValueError):
        return None


def display(field, value, *, digits=2, sign=False, currency=''):
    spec = fields_for('/display')[field]
    parsed = numeric(value)
    if parsed is None:
        return '—' if value is None else str(value)
    if not isfinite(parsed):
        return '—'
    return spec.format(parsed, digits=digits, sign=sign, currency=currency)


def _cell(field, value, digits, **options):
    return display(field, value, digits=digits, **options)


def pct(value, digits=2, sign=True):
    return _cell('percentage', value, digits, sign=sign)


def money(value, currency='', digits=0, sign=False):
    return _cell('money', value, digits, currency=currency or '', sign=sign)


def num(value, digits=2):
    return _cell('number', value, digits)


def plain_num(value, digits=2, sign=False):
    return _cell('plain_number', value, digits, sign=sign)


def compact_num(value):
    return _cell('compact_number', value, 0)


def compact_pct(value):
    return _cell('compact_percentage', value, 0)


def ratio_pct(value, digits=2):
    return _cell('ratio', value, digits)


def points(value, digits=2, sign=True):
    return _cell('points', value, digits, sign=sign)


def basis_points(value, digits=2):
    return _cell('basis_points', value, digits)


def distance(value, digits=1):
    return _cell('distance', value, digits)


def price_text(value):
    return _cell('price_text', value, 0)


def positive_shares(value):
    if type(value) not in (int, float) or not isfinite(value) or value <= 0:
        return ''
    return compact_num(value)


def positive_price(value):
    if type(value) not in (int, float) or not isfinite(value) or value <= 0:
        return ''
    return price_text(value)


def confidence_pct(value):
    parsed = numeric(value)
    return _cell('confidence', parsed * 100 if parsed is not None else None, 0)


def preview_scalar(value, digits=6):
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, float):
        return fields_for('/display')['preview_scalar'].format(value, digits=digits)
    return str(value)


def preview_num(value, digits=6):
    try:
        number_value = float(value)
    except (TypeError, ValueError, OverflowError):
        return preview_scalar(value, digits=digits)
    return fields_for('/display')['preview_number'].format(number_value, digits=digits)


def preview_pct(value, digits=6, sign=True):
    try:
        number_value = float(value)
    except (TypeError, ValueError, OverflowError):
        return preview_scalar(value, digits=digits)
    return fields_for('/display')['preview_percentage'].format(
        number_value, digits=digits, sign=sign)


def snapshot_value(parent, field, value):
    metric = SCHEMA.get(parent, (None, {}))[1].get(field)
    if not metric:
        raise ValueError(f'未声明快照指标 {parent}/{field}')
    return metric.format(value, snapshot=True)


# Alternative spellings are input-only. They confer no permission to emit a value.
_UNIT_ALIASES = {
    '%': ('％',), 'USD': ('美元',), 'HKD': ('港元', '港币', '港幣'),
    '个百分点': ('百分点', '基点', '基點', '个基点', 'bp'),
    '次': ('笔',), '倍': ('倍数',),
}


def unit_pattern():
    spelling = units()
    for suffix in tuple(spelling):
        spelling.update(_UNIT_ALIASES.get(suffix, ()))
    # Avoid matching 股 in 股票/股东, and 元 in dates and prose such as 元旦.
    guards = {'股': r'(?!票|东|東)', '元': r'(?!旦|素|数据)'}
    spelling.add('元')
    return '(?:' + '|'.join(re.escape(s) + guards.get(s, '') for s in
                            sorted(spelling, key=lambda x: (-len(x), x))) + ')'


def fields_for(parent):
    return SCHEMA[parent][1]


def units():
    return {
        text.strip() for _, fields in SCHEMA.values() for m in fields.values()
        for text in (m.unit, m.snapshot_unit)
        if text and text != '@currency'
    } | {u.strip() for u in CURRENCIES.values()}


def _subjects(ctx, path, base='/ctx', ticker=None):
    if not path:
        if isinstance(ctx, dict):
            yield base, ctx, ticker
        return
    head, *rest = path
    if head == '#' and isinstance(ctx, list):
        for i, row in enumerate(ctx):
            yield from _subjects(row, rest, f'{base}/{i}', ticker)
    elif head in ('$', '@') and isinstance(ctx, dict):
        for key, row in ctx.items():
            if isinstance(key, str) and (TICKER.fullmatch(key) if head == '$' else re.fullmatch(r'[a-zA-Z0-9._-]+', key)):
                yield from _subjects(row, rest, f'{base}/{key}', key)
    elif isinstance(ctx, dict) and head in ctx:
        yield from _subjects(ctx[head], rest, f'{base}/{head}', ticker)


def catalog(ctx, root='ctx'):
    """Bind declarations to one generation, with no wildcard lookup at expansion."""
    result = {}
    for pattern, (source, fields) in SCHEMA.items():
        path = pattern.split('/') if pattern else []
        if pattern.startswith('/'):
            if path[1] != root:
                continue
            path = path[2:]
        elif root != 'ctx':
            continue
        for base, row, key in _subjects(ctx, path, '/' + root):
            subject = {'key': key, 'peer': key, 'row': row.get('ticker')}.get(source, source)
            if source == 'decision':
                subject = ctx.get('ticker')
            if source == 'parent':
                subject = None
                parts = base.split('/')[2:]
                for cut in range(len(parts), 0, -1):
                    node = ctx
                    try:
                        for part in parts[:cut]:
                            node = (node[int(part)] if isinstance(node, list)
                                    else node[part])
                    except (KeyError, IndexError, TypeError, ValueError):
                        continue
                    if isinstance(node, dict) and isinstance(node.get('ticker'), str):
                        subject = node['ticker']
                        break
            if source in ('parent', 'decision') and not (isinstance(subject, str) and TICKER.fullmatch(subject)):
                continue
            if source in ('row', 'peer') and not (isinstance(row.get('ticker'), str)
                                                  and TICKER.fullmatch(row['ticker'])):
                continue
            for field, metric in fields.items():
                if source == 'decision':
                    metric = replace(metric, whole_line=True)
                if metric.snapshot_only:
                    continue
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


def bare_scalar_line(line: str) -> bool:
    payload = line.strip().lstrip('>').strip()
    if payload.startswith(('- ', '* ', '• ')):
        payload = payload[2:].strip()
    payload = payload.strip('*`。 \t').replace('％', '%').replace('−', '-')
    if not payload or not (payload[0].isdigit() or payload[0] in '+-.'):
        return False
    for unit in sorted(units(), key=len, reverse=True):
        if payload.endswith(unit):
            payload = payload.removesuffix(unit).rstrip()
            break
    try:
        return Decimal(payload.replace(',', '')).is_finite()
    except InvalidOperation:
        return False
