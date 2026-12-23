"""Resolve publication claims against the evidence visible in one generation."""
from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from itertools import islice
from math import isfinite
from urllib.parse import urlsplit, urlunsplit

from clawock import research_records
from clawock.portfolio.breakeven_claims import DRAG_FIELD, DRAG_SUM_FIELD, priced_drag_total, validate_drag
from clawock.prose_validation import Advisory, CITATION, MEASUREMENT, bare_scalar_line, check_storytelling

FORCED_DEBT_RULE = {'hard_stop': '硬止损', 'leveraged_hard_stop': '硬止损',
                     'regime_delever': '降杠杆'}
VERSION = 2
FIELD = 'prose_claims_version'
ISSUE = '事实引用'
TOKEN = re.compile(r'\[\[([^\[\]\r\n]+)\]\]')
# Unbound numeric units are editorial diagnostics. Claims authorized for
# publication are detected by the reference grammar, not by this pattern.
_UNBOUND_UNIT = re.compile(
    r'(?<![A-Za-z0-9_.])\d+(?:[.,]\d+)*\s*(?:[%％]|港元|美元|HKD|USD|股(?!票|东))')
# Stronger check when an unchanged-slot judgment has no /ctx token at all:
# concrete readings and sourced claims must not bypass reference rendering.
_UNBOUND_READING = re.compile(
    r'(?<![A-Za-z0-9_.])\d+(?:,\d{3})*(?:\.\d+)?\s*'
    r'(?:[%％]|倍|个?百分点|基点|bp|港元|港币|美元|元|HKD|USD|股(?!票|东))'
    r'|(?<![A-Za-z0-9_.])\d+\.\d+(?![A-Za-z0-9_.])'
    r'|(?<![A-Za-z0-9_.])\d{1,3}(?:,\d{3})+(?![A-Za-z0-9_.])'
    r'|(?:站上|跌破|现价|报价|价位|目标价|支撑位?|阻力位?)\s*[:：]?\s*\d+(?:\.\d+)?',
    re.I,
)
_UNBOUND_SOURCE = re.compile(
    r'https?://\S+|www\.\S+|《[^》\n]{2,}》|'
    r'(?:来源|出处)\s*[:：]|'
    r'(?:据|根据)[^，。；;,\n]{0,20}'
    r'(?:公告|披露|财报|年报|季报|报道|新闻|快讯|文章|媒体|网站|交易所|SEC|港交所|联交所)',
    re.I,
)
_REFERENCE_SIGN = re.compile(r'[+＋\-−－负負]\s*$')
_REFERENCE_NUMBER = re.compile(r'[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?')
_REFERENCE_SCALE = re.compile(r'\s*(?:[万萬](?!一)|[亿億兆]|[千百](?!分位))')
_REFERENCE_UNIT = re.compile(
    r'\s*(?:[%％]|个(?:百分点|基点)|基[点點]|bp\b|HKD\b|USD\b|'
    r'港元|美元|元(?!旦|素|数据)|股(?!票|东|東)|倍)', re.I)
_REFERENCE_DIRECTION = re.compile(
    r'(上涨|上升|走高|涨|下跌|下降|走低|跌|净买入|净卖出|净流入|净流出)'
    r'\s*(?:了|约)?\s*[:：]?\s*$')
_POSITIVE_DIRECTIONS = {'上涨', '上升', '走高', '涨', '净买入', '净流入'}
_FLOW_DIRECTIONS = {'净买入', '净卖出', '净流入', '净流出'}
_MARKET_TOPIC = re.compile(
    r'南向|北水|港股通|[沪滬]港通|深港通|HIBOR|[银銀]行同[业業]拆息|隔夜拆息|港元拆息|'
    r'港[元币幣][汇匯][率价價]|USD/?HKD|HKD/?USD|美元[兑兌]港元|港元[兑兌]美元', re.I)
_MARKET_NUMBER = re.compile(
    r'\d+(?:,\d{3})*(?:\.\d+)?\s*(?:[%％万萬亿億兆]|港元|港币|港幣|美元|个基点|基点|基點|bp|HKD|USD|股(?!票|东|東))'
    r'|[零〇一二两兩三四五六七八九十百千万萬]+(?:[点點][零〇一二两兩三四五六七八九]+)?\s*'
    r'(?:[亿億]元|[亿億万萬]港元|个基点|基[点點]|个百分点|成(?![交分份]))'
    r'|百分之[零〇一二两兩三四五六七八九十点點]+'
    r'|\d+\.\d+|(?:[净淨](?:[买買]入|[卖賣]出|流[入出])|[报報]|为|升至|降至)\s*[+-]?\d+'
    r'(?![\d.,\-:：年月日时分周天档只家]|\s*[%％万萬亿億兆港美股]|\s*(?:个基点|基[点點]|bp|HKD|USD))', re.I)
# Keep decimal points, grouping commas and the punctuation inside JSON Pointers.
_MARKET_CLAUSE = re.compile(
    TOKEN.pattern + r'|[。；;！？!?，\n]|(?<!\d),|,(?!\d{3}(?!\d))'
    r'|(?<![A-Za-z0-9])\.|\.(?![A-Za-z0-9])')
_POSITION_METRIC = re.compile(
    r'回本|解套|仓位|持仓占比|支配度|集中度|浮亏|浮盈|盈亏|涨幅|跌幅|涨跌|回撤|(?<![升下])涨|跌')
_POSITION_PERCENT = re.compile(r'[+-]?\d+(?:\.\d+)?\s*[%％]')
_POSITION_GAP = re.compile(r'[\s:：的是为约要需须再还在到至左右上下升超逾近了+\-]*')
_POSITION_BOUNDARY = re.compile(r'同时|同時|随后|隨後|带动|帶動|推动|推動|拖累')
_FLOW_READING = re.compile(
    r'[净淨](?:[买買]入|[卖賣]出|流[入出])|成交(?:额|額)|[拨撥]入'
    r'|^\s*(?:量比前|环比|環比)'
    r'|^\s*(?:盘中|午盘|半日|截至|\d{1,2}[:：]\d{2})[^。；;]{0,16}(?:[报報]|已达|已達)')
_ACK_FIELDS = {
    'quote_coverage', 'plan_context', 'risk_debts', 'risk_followups', 'session_review',
    'semantic_state', 'semantic_delta', 'signal_count', 'strategy_checks', 'index_direction',
    'bundle_evidence', 'snapshots', 'decision_metrics', 'decision_episodes', 'current_risk', 'plans',
}
_AMOUNT = re.compile(r'[+-]?[0-9]+(?:\.[0-9]+)?')
_ESCAPED_POINTER = re.compile(r'~(?![01])')
_CITE_ROOTS = {
    'active_information_candidates', 'anomaly_search', 'catalysts', 'em_news',
    'information', 'information_full',
    'known_catalysts', 'live_information', 'mover_news', 'news_evidence_graph',
    'research',
}
_SOURCE_FIELDS = {
    'source', 'source_name', 'provider', 'publisher', 'data_source', 'quote_source',
    'exchange', 'venue', 'time_source', 'source_label', 'primary_source',
}
_TIME_FIELDS = {
    'anchor_session', 'asof', 'as_of', 'asofdate', 'capturedat', 'captured_at', 'date', 'fetched_at',
    'generated_at', 'last_update', 'observed_at', 'published_at', 'publishedat', 'review_at',
    'session', 'session_date', 'timestamp', 'used_at', 'time',
}
_ID_FIELDS = {'ticker', 'symbol', 'index_code', 'proxy_label', 'label', 'anchor_ticker', 'inherited_from', 'canonical_ticker'}
_STATUS_FIELDS = ('status', 'state', 'delivery_state', 'delivery_mode')
_STATUS_WORDS = {
    'active': '生效', 'available': '可用', 'clear': '未触发', 'closed': '已关闭',
    'empty': '未查到条目', 'fresh': '本场已更新', 'incomplete': '不完整',
    'complete': '完整', 'delivered': '已送达', 'degraded': '降级', 'error': '失败',
    'failed': '失败', 'missing': '缺失', 'no_change': '无变化', 'ok': '正常',
    'partial': '部分可用', 'pending': '待定', 'published': '已发布',
    'stale': '已过时', 'success': '成功', 'triggered': '已触发',
    'unavailable': '不可用', 'unknown': '未知', 'warning': '警告',
}
# Registered prose renderings for producer-specific enums and policy flags.
# Free-form producer notes stay evidence for paraphrase, not publication text.
_SPECIAL_DISPLAYS = {
    ('mover_news', 'tickers', '*', 'status'): {
        # Union of mover_evidence.probe and primary_disclosures.probe statuses;
        # tests/test_prose_claims.py scans both producers and keeps this exact.
        'found': '查到近期公告',
        'no_recent_filing': '本窗口未查到近期公告',
        'no_recent_disclosure': '本窗口未查到近期披露',
        'index_fund_no_issuer': '指数基金无独立发行人公告',
        'degraded': '公告资料未取全',
    },
    ('session_review', 'intraday_status'): _STATUS_WORDS,
    ('holding_policies', '*', 'forbid_reduce_advice'): {
        True: '是', False: '否',
    },
    ('strategy_conflicts', '*', 'issue'): {
        'open reduce plan conflicts with current intraday strategy':
            '旧减仓计划与现行持仓策略冲突，待复核',
    },
}
_UNREGISTERED_STATUS_DISPLAY = '状态未登记'
_TEXT_EVIDENCE = (
    ('peer_scan', '*', 'divergence_signal'),
    ('holding_policies', '*', 'strategy_note'),
)


def _matches(pattern, path):
    return len(path) == len(pattern) and all(
        expected == '*' or expected == actual for expected, actual in zip(pattern, path)
    )


def _status_display(path, value):
    """Return ``(matched, display)`` for a status field and value.

    ``display`` is None when the path is a registered status field but the
    value has no registered rendering. Callers choose between strict rejection
    (reference advertising, bare-path hints) and the lenient author rendering.
    """
    field = path[-1].lower()
    if len(path) >= 2 and path[0] == 'ctx':
        for pattern, displays in _SPECIAL_DISPLAYS.items():
            if _matches(pattern, path[1:]):
                # Equality of bool and integer is not policy evidence.
                if type(value) in (bool, str) and value in displays:
                    return True, displays[value]
                if field in _STATUS_FIELDS and isinstance(value, str) and value in _STATUS_WORDS:
                    return True, _STATUS_WORDS[value]
                return True, None
    if field in _STATUS_FIELDS:
        if isinstance(value, str) and value in _STATUS_WORDS:
            return True, _STATUS_WORDS[value]
        return True, None
    return False, None


_TIME_VALUE = re.compile(
    r'\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?'
    r'(?:Z|[+-]\d{2}:?\d{2}| HKT| ET)?)?|\d{2}:\d{2}')
_DECISION_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}')
_ID_VALUE = re.compile(r'[A-Za-z0-9^][A-Za-z0-9.^-]{0,15}')


def enabled(context):
    value = (context or {}).get(FIELD)
    return type(value) is int and value in (1, VERSION)


def archive_only(context):
    """Only the active preflight contract may author or publish prose."""
    return not typed(context)


def typed(context):
    value = (context or {}).get(FIELD)
    return type(value) is int and value == VERSION


# Numeric literals in authored text cannot acquire a subject, unit or basis
# by proximity. Dates, instrument identifiers and unscaled periods are not
# monetary or rate fields. Only scan the source outside reference syntax.
_LITERAL = re.compile(
    r'(?<![A-Za-z0-9_.])(?:[+−-]?\d+(?:,\d{3})*(?:\.\d+)?\s*'
    r'(?:[%％]|股(?!票|东)|美元|港元|港币|HKD|USD|元|万|亿|次|笔|倍|个?百分点|基点|bp\b)'
    r'|[零〇一二三四五六七八九十百千万两]+[万亿](?:港元|美元|元)?'
    r'|[+−-]?\d+\.\d+(?![A-Za-z0-9_.]))|(?:HK\$|US\$|[$¥])\s*\d+', re.I)


def literal_issue(source):
    match = _LITERAL.search(TOKEN.sub(' ', source))
    if match:
        return f'{ISSUE} 未绑定数值或外部市场读数「{match[0]}」需要本代字段或计算回执'
    return None


FIELD_RULE = (
    '分析只写定性判断。金额、价格小数、股数、比例、执行次数及倍数必须引用本代字段，'
    '没有字段就说明证据缺口。执行统计、排名、风险与受检标的报价只用整行令牌。'
    '事实和判断分行。令牌外不补符号、单位或交易指令。'
)


def _segments(pointer):
    if not pointer.startswith('/') or _ESCAPED_POINTER.search(pointer):
        raise ValueError('需要 JSON Pointer（/ctx/…）')
    return [part.replace('~1', '/').replace('~0', '~') for part in pointer[1:].split('/')]


class MissingField(ValueError):
    def __init__(self, prefix, node):
        super().__init__('本代没有该字段')
        self.prefix = prefix
        self.node = node


def _resolve(roots, segments):
    node = roots
    for index, part in enumerate(segments):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif (isinstance(node, list) and re.fullmatch(r'0|[1-9][0-9]{0,8}', part)
              and int(part) < len(node)):
            node = node[int(part)]
        else:
            raise MissingField(segments[:index], node)
    return node


def _inline(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('缺可显示的文字')
    return ' '.join(value.split()).replace('|', '｜')


def _number(value):
    if type(value) not in (int, float) or isinstance(value, float) and not isfinite(value):
        raise ValueError('缺有限数值')
    return str(value)


def _pct_text(value) -> str:
    """Render percentage floats cleanly (at most 2 decimal places, matching tables)."""
    if isinstance(value, float):
        rounded = round(value, 2)
        if rounded == 0:
            rounded = 0.0
        return str(rounded)
    return _number(value)


def _numeric_display(value, path, roots):
    text = _number(value)
    name = next((part.lower() for part in reversed(path) if not part.isdecimal()), '')
    if name == 'shares' or name.endswith('_shares') or name.startswith('shares_'):
        return text + ' 股'
    if name in {'days_open', 'overdue_days'}:
        return text + ' 天'
    if name == 'recurrence_count':
        return text + ' 次'
    if (name == 'confidence' or name.endswith('_confidence')) and 0 <= float(value) <= 1:
        return f'信心 {round(float(value) * 100)}%'
    if name == 'pct' or name.endswith('_pct') or '_pct_' in name or name.startswith('pct_'):
        return _pct_text(value) + '%'
    if name in {'pp', 'value_pp'} or name.endswith('_pp'):
        return text + ' 个百分点'
    if name in {'value_multiple', 'range_used_atr', 'leverage_multiple'}:
        return text + ' 倍'
    for currency in ('HKD', 'USD'):
        if currency.lower() in name.split('_'):
            return text + ' ' + currency
    if name in {'market_value', 'total_pnl', 'today_pnl', 'cost_value'}:
        market = (roots.get('ctx') or {}).get('market')
        if market == 'hk' or 'hk_stocks' in path:
            return text + ' HKD'
        if market == 'us' or 'us_stocks' in path:
            return text + ' USD'
    return text


def _measurement_edit(before, after, value, pointer, *, structured=False):
    # Markdown list markers are separated from their contents by whitespace.
    if _REFERENCE_SIGN.search(before) and not re.fullmatch(r'\s*[-+]\s+', before):
        return '请直接使用引用内的数值符号'
    number = _REFERENCE_NUMBER.match(value)
    if not number:
        return None
    unit = _REFERENCE_SCALE.match(after)
    if not unit and value.endswith(' 天'):
        unit = re.match(r'\s*天', after)
    if not unit and value.endswith(' 次'):
        unit = re.match(r'\s*次', after)
    if not unit and number.end() < len(value):
        unit = _REFERENCE_UNIT.match(after)
    if unit:
        return f'请直接使用引用内的数值单位，删去引用后紧邻的「{unit[0].strip()}」'
    if structured:
        return None
    direction = _REFERENCE_DIRECTION.search(before)
    if direction:
        verb = direction[1]
        field = pointer.rsplit('/', 1)[-1]
        flow = verb in _FLOW_DIRECTIONS
        compatible_field = field.startswith('net_') if flow else value.endswith('%')
        amount = Decimal(number[0])
        if compatible_field and amount and (amount > 0) != (verb in _POSITIVE_DIRECTIONS):
            return f'「{verb}」与本代数值的方向不一致'
    return None


_MOVER_SOURCES = {
    'exchange_filing': '交易所公告', 'hkexnews_filing': '港交所公告',
    'sec_filing': 'SEC 文件', 'sec_filing_mirror': 'SEC 文件', 'sec_fulltext': 'SEC 文件',
    'finnhub_filing': '公司公告（Finnhub）', 'market_flash': '市场快讯',
}
_NEWS_SOURCE_LABELS = {
    'em_news': '东方财富',
    'news_evidence_graph': '新闻证据汇总（发布方未取到）',
    'us_news_digest': '美股资讯汇总（发布方未取到）',
}


def _stamp_is_prior_day(stamp: str, session_date: str | None) -> bool:
    if not (isinstance(session_date, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', session_date)):
        return False
    m = re.match(r'(\d{4}-\d{2}-\d{2})', str(stamp or ''))
    return bool(m and m.group(1) < session_date)


def _citation(row, *, session_date=None):
    if not isinstance(row, dict):
        raise ValueError('需要一条来源记录')
    if row.get('cite'):
        return _inline(row['cite'])
    title = _inline(row.get('title') or row.get('headline') or row.get('detail'))
    source = _inline(_MOVER_SOURCES.get(row.get('source_class')) or
                     next((row[key] for key in ('publisher', *sorted(_SOURCE_FIELDS - {'publisher'}))
                           if isinstance(row.get(key), str) and row[key].strip()), '来源未取到'))
    clocks = (
        ('published_at', '发布'), ('publishedAt', '发布'), ('published_date', '发布'),
        ('capturedAt', '采集'), ('captured_at', '采集'), ('observed_at', '观测'),
        ('date', '来源日期'), ('as_of', '截至'), ('asOf', '截至'),
    )
    published = (row.get('publication_time') or {}).get('iso')
    when_raw = next(((kind, row[key]) for key, kind in clocks
                     if isinstance(row.get(key), str) and _TIME_VALUE.fullmatch(row[key])),
                    ('发布', published) if isinstance(published, str) and _TIME_VALUE.fullmatch(published)
                    else None)
    if when_raw is None:
        when = '时间未知（未核对当日盘面）' if session_date else '时间未知'
    else:
        kind, stamp = when_raw
        notes = []
        if len(stamp) == 10:
            notes.append('时刻未知')
        if _stamp_is_prior_day(stamp, session_date):
            notes.append('非当日')
        suffix = f'（{"，".join(notes)}）' if notes else ''
        when = f'{kind} {stamp}{suffix}'
    return f'《{title[:60]}》（{source}，{when}）'



def _has_market_reading(text):
    return isinstance(text, str) and _MARKET_TOPIC.search(text) and _MARKET_NUMBER.search(text)


def _source_citation(row, title, *, advise=None, session_date=None):
    # kcn 2026-12-01: the reader sees the headline, source and time. The raw
    # article URL stays in the context record (row['url']), not in the message
    # — a 200-char Google News redirect adds noise, not provenance, on WeChat.
    source = next((row[key] for key in ('publisher', 'source', 'source_name', 'primary_source', 'provider')
                   if isinstance(row.get(key), str) and row[key].strip()), None)
    timestamp = (row.get('published_at') or row.get('filed_date') or row.get('published_date')
                 or row.get('date') or (row.get('publication_time') or {}).get('iso'))
    has_time = isinstance(timestamp, str) and _TIME_VALUE.fullmatch(timestamp)
    degraded = not (source and has_time)
    if degraded and advise:
        advise('新闻来源未取到完整的来源和日期')
    display_source = row.get('publisher') or row.get('source_label')
    if not display_source and row.get('cite'):
        # Old live summaries kept the readable provider label only in the
        # normalized citation, before source_label was projected separately.
        display_source = row['cite'].rpartition('》（')[2].split('，', 1)[0].removesuffix('）')
    display_source = display_source or source
    display_source = _inline(display_source) if display_source else '来源未取到'
    display_source = _NEWS_SOURCE_LABELS.get(display_source, display_source)
    clock = timestamp if has_time else ('时间未取到（未核对当日盘面）' if session_date else '时间未取到')
    if has_time and len(clock) == 10:
        notes = ['时刻未知']
        if _stamp_is_prior_day(timestamp, session_date):
            notes.append('非当日')
        clock += f'（{"，".join(notes)}）'
    elif has_time and row.get('time_precision') == 'date':
        # An old evidence projection may have kept the graph's normalized
        # timestamp for a date. The clock in that timestamp is artificial.
        clock = '发布时刻未知（非当日）' if _stamp_is_prior_day(timestamp, session_date) else '发布时刻未知'
    elif has_time and _stamp_is_prior_day(timestamp, session_date):
        clock += '（非当日）'
    fields = [display_source, clock]
    if row.get('stale') is True or '开盘前旧闻' in (row.get('cite') or ''):
        fields.append('旧闻')
    return f'《{_inline(title)}》（{"，".join(fields)}）'


def citation(row, *, market=None, advise=None, session_date=None, structured=False):
    if isinstance(row, dict) and row.get('deduped') and row.get('inherited_from') and not (
            row.get('cite') or row.get('title') or row.get('headline')):
        parent = _inline(row['inherited_from'])
        canonical = _inline(row.get('canonical_ticker') or '')
        if canonical and canonical != parent:
            return f'同 {parent} 消息（见 {canonical}）'
        return f'同 {parent} 消息'
    value = _citation(row, session_date=session_date)
    title = row.get('title') or row.get('headline') or ''
    external_reading = not structured and market in ('hk', 'us') and (
        _has_market_reading(title) or _has_market_reading(value))
    if external_reading and not _has_market_reading(title):
        raise ValueError('外部市场读数需要同代原始标题中的数值')
    if external_reading or ((structured or row.get('grade')) and title):
        value = _source_citation(row, title, advise=advise, session_date=session_date)
    if row.get('inherited_from'):
        value = f"{_inline(row['inherited_from'])} 的消息：{value}"
    return value


def _market_clauses(text):
    start = 0
    for match in _MARKET_CLAUSE.finditer(text):
        if match[1] is None:
            yield text[start:match.start()], match[0] in ',，'
            start = match.end()
    yield text[start:], False


def _is_position_reading(clause, start, end, token, boundaries, positions, metrics):
    # A separate subject between the reading and a position breaks attribution.
    # Check both directions so "回本需涨 30% 的 03032" works like "03032 涨 30%".
    left = max((match.end() for match in boundaries if match.end() <= start), default=0)
    right = min((match.start() for match in boundaries if match.start() >= end), default=len(clause))
    owners = [prefix for mention, prefix in positions if left <= mention.start() < right]
    if not owners:
        return False
    if token is not None and not any(token.startswith(prefix) for prefix in owners):
        return False
    for metric in metrics:
        if left <= metric.start() and metric.end() <= start:
            gap = clause[metric.end():start]
        elif end <= metric.start() and metric.end() <= right:
            gap = clause[end:metric.start()]
        else:
            continue
        if _POSITION_GAP.fullmatch(gap):
            return True
    return False


def _has_unbound_market_reading(text, measurements, holdings):
    """The first clause with an unbound external market reading, else None."""
    aliases = {ticker.casefold(): prefix for ticker, prefix in holdings.items()}
    alternatives = '|'.join(map(re.escape, sorted(aliases, key=len, reverse=True)))
    names = re.compile(rf'(?<![A-Za-z0-9])(?:{alternatives})(?![A-Za-z0-9])', re.I) if aliases else None
    pending_flow = False
    for clause, continues in _market_clauses(text):
        # Blank refs without moving offsets. Only numeric refs are candidates,
        # and a holding name inside a JSON Pointer is not a prose subject.
        raw = TOKEN.sub(lambda match: ' ' * len(match[0]), clause)
        topics = list(_MARKET_TOPIC.finditer(raw))
        inherits_flow = pending_flow and (
            _FLOW_READING.search(raw) or _MARKET_NUMBER.match(raw.lstrip())
        )
        pending_flow = continues and (pending_flow or any(
            topic[0] in {'南向', '北水', '港股通', '沪港通', '滬港通', '深港通'} for topic in topics))
        if not topics and not inherits_flow:
            continue
        positions = ([(match, aliases[match[0].casefold()]) for match in names.finditer(raw)]
                     if names else [])
        # "港股通标的" describes membership and can sit inside a holding clause.
        anchors = [topic for topic in topics
                   if not raw[topic.end():].startswith(('标的', '標的', '成分', '名单', '名單'))]
        anchors.extend(_POSITION_BOUNDARY.finditer(raw))
        metrics = list(_POSITION_METRIC.finditer(raw))
        # A holding's code is an anchor even after "净买入", where a bare digit
        # match would otherwise count the code as a liquidity reading.
        number_text = list(raw)
        for mention, _ in positions:
            number_text[mention.start():mention.end()] = ' ' * len(mention[0])
        number_text = ''.join(number_text)
        readings = [(match.start(), match.end(), None) for match in _MARKET_NUMBER.finditer(number_text)]
        readings.extend((match.start(), match.end(), match[1]) for match in TOKEN.finditer(clause)
                        if match[1] in measurements)
        for start, end, token in readings:
            if (token is None and not _POSITION_PERCENT.fullmatch(raw[start:end])
                    or not _is_position_reading(number_text, start, end, token, anchors, positions, metrics)):
                return clause.strip()
    return None


def _trigger_price(row):
    try:
        price = Decimal(str(row['price']))
    except (InvalidOperation, KeyError, TypeError):
        raise ValueError('触发位缺有效价格') from None
    if not price.is_finite() or price <= 0:
        raise ValueError('触发位缺有效价格')
    return price


def _trigger(roots, path, spec):
    if len(path) != 4 or path[:2] != ['ctx', 'trigger_prices']:
        raise ValueError('触发位需要指定标的及其 trigger_prices 行')
    row = _resolve(roots, path)
    direction, _, proposed = spec.partition('=')
    if direction not in ('above', 'below'):
        raise ValueError('触发方向须为 above 或 below')
    price = _trigger_price(row)
    result = str(row['price'])
    if '=' in spec:
        if not _AMOUNT.fullmatch(proposed) or len(proposed) > 24 or row.get('current') is not True:
            raise ValueError('前瞻位需要本档同标的现价')
        if abs(Decimal(proposed) - price) > price * Decimal('0.05'):
            raise ValueError('前瞻位超过同标的现价 ±5%')
        result = proposed
    verb = '站上' if direction == 'above' else '跌破'
    return f'{path[2]} {verb}{result}'


ACTION_MODES = {'hold', 'reduce', 'stop', 'breach'}
_LINE_MODES = ACTION_MODES | {'snapshot'}
LINE_REQUIRED = '须单独一行，不可改写'
_CONDITIONS = {'open': '开盘', 'manual': '手动确认', 'event': '事件触发',
               'index_breakdown': '指数破位', 'price_above': '价格≥', 'price_below': '价格≤'}


def _action(context, held, pointer, kind):
    """Resolve the referenced ledger row, never an author-supplied verdict."""
    path = _segments(pointer)
    if (len(path) == 4 and path[:2] == ['ctx', 'holding_policies']
            and path[3] == 'forbid_reduce_advice' and kind == 'hold'
            and _ID_VALUE.fullmatch(path[2]) and _resolve(context, path[1:]) is True):
        return path[2], f'{path[2]} 按策略不提供减仓建议', [path[1:], True]
    if len(path) != 5 or path[0] != 'ctx':
        raise ValueError('动作需要本代计划或风险目标')
    ticker = _resolve(context, path[1:])
    if not isinstance(ticker, str) or not _ID_VALUE.fullmatch(ticker):
        raise ValueError('动作缺少有效标的')
    forbidden = ((context.get('holding_policies') or {}).get(ticker) or {}).get('forbid_reduce_advice')
    if path[1] == 'risk_debts' and path[3] == 'targets':
        debt = _resolve(context, path[1:3])
        rule = FORCED_DEBT_RULE.get(debt.get('type'))
        if (kind != 'breach' or not rule or context.get('risk_debts_error')
                or not isinstance(debt.get('targets'), list)):
            raise ValueError('未结风险只能声明已触发')
        if forbidden and debt['type'] in ('hard_stop', 'leveraged_hard_stop'):
            raise ValueError('策略冲突：不适用硬止损')
        return ticker, f'{ticker} {rule}已触发，尚未结案', [debt.get('breach_id'), debt['type']]
    if path[1:3] != ['plan_context', 'open'] or path[4] != 'ticker':
        raise ValueError('需要本代未结计划')
    plan = context['plan_context']
    row = _resolve(context, path[1:4])
    if plan.get('truncated') or plan.get('error') or plan.get('open_add_gate_error') or row.get('execution_status') not in (None, 'unknown'):
        raise ValueError('计划不完整或已处置')
    identity = [row.get('decision_id'), row.get('action'), row.get('condition'), row.get('condition_price')]
    if kind == 'hold' and ticker in held:
        identity.extend([row.get('shares'), row.get('condition_detail')])
        if row.get('action') == 'watch':
            return ticker, f'{ticker} 今日保留现金，观察不下单', identity
        return ticker, f'{ticker} 今日计划持有观察', identity
    if forbidden:
        raise ValueError('策略冲突：不允许减仓或止损')
    shares = row.get('shares')
    if (kind not in ('reduce', 'stop') or ticker in held or not row.get('decision_id')
            or row.get('action') not in ('cut', 'trim_on_rebound')
            or type(shares) is not int or shares <= 0 or row.get('execution_status') != 'unknown'):
        raise ValueError('本代无对应未执行减仓计划')
    condition = _CONDITIONS.get(row.get('condition'))
    if not condition:
        raise ValueError('未知减仓条件')
    if row['condition'] in ('price_above', 'price_below'):
        price = row.get('condition_price')
        if type(price) not in (float, int) or not isfinite(price) or price <= 0:
            raise ValueError('条件价不可用')
        condition += str(price)
    identity.append(shares)
    prefix = ''
    if kind == 'stop':
        debt = next((d for d in context.get('risk_debts') or []
                     if isinstance(d, dict) and d.get('type') in ('hard_stop', 'leveraged_hard_stop')
                     and isinstance(d.get('targets'), list) and ticker in d['targets']
                     and d.get('breach_id')), None)
        if not debt or context.get('risk_debts_error') or row['action'] != 'cut' or row.get('driven_by') != 'risk_rule':
            raise ValueError('止损需要同票未结硬止损和风控减仓计划')
        identity.append(debt['breach_id'])
        prefix = '硬止损已触发，'
    return ticker, f'{ticker} {prefix}计划减仓{shares}股，条件为{condition}，执行状态未回填', identity


def action_claim(context, held, pointer, kind):
    ticker, display, identity = _action(context, held, pointer, kind)
    # Bind even when an index is reused after a change of condition or target.
    encoded = json.dumps([context.get('context_id'), ticker, kind, identity], separators=(',', ':'))
    stamp = hashlib.sha256(encoded.encode()).hexdigest()[:16]
    return {'pointer': pointer[5:] + '|' + kind, 'value': ticker,
            'token': f'[[{pointer}|{kind}.{stamp}]]', 'display': display}


def report_facts(context):
    """Closed, generation-bound observations. Never include authored labels or source prose."""
    facts = {}
    generation = context.get('context_id') or context.get('generation_id')
    if not generation:
        return facts

    def offer(name, pointer, ticker, display, identity):
        payload = json.dumps([generation, pointer, display, identity], separators=(',', ':'))
        stamp = hashlib.sha256(payload.encode()).hexdigest()[:16]
        facts[name] = {'pointer': pointer[5:] + '|snapshot', 'value': ticker,
                       'token': f'[[{pointer}|snapshot.{stamp}]]', 'display': display}

    stale = (context.get('quote_coverage') or {}).get('unrefreshed') or []
    for root, key, field in (('holdings', 'current_price', 'today_change_pct'),
                             ('full_holdings', 'price', 'pct_1d')):
        rows = context.get(root) or {}
        for index, row in (rows.items() if isinstance(rows, dict) else enumerate(rows)):
            if not isinstance(row, dict):
                continue
            ticker, price, move = row.get('ticker'), row.get(key), row.get(field)
            if (not isinstance(ticker, str) or not _ID_VALUE.fullmatch(ticker)
                    or isinstance(rows, dict) and index != ticker
                    or ticker in stale or row.get('quote_fresh') is False
                    or not all(type(v) in (float, int) and isfinite(v) for v in (price, move))
                    or price <= 0):
                continue
            offer(f'{root}.{index}.snapshot', f'/ctx/{root}/{index}', ticker,
                  f'{ticker} 报价 {price}，当日涨跌 {_pct_text(move)}%', [price, move])
            facts[f'{root}.{index}.snapshot']['quote'] = {
                'ticker': ticker, 'price': str(price), 'change_pct': _pct_text(move),
            }

    if typed(context):
        for index, leg in enumerate(context.get('leverage_legs') or []):
            if not isinstance(leg, dict):
                continue
            ticker, underlying, multiple = (leg.get(field) for field in ('ticker', 'underlying', 'multiple'))
            if (all(isinstance(code, str) and _ID_VALUE.fullmatch(code) and code not in stale
                    for code in (ticker, underlying)) and ticker != underlying
                    and type(multiple) in (int, float) and 0 < abs(multiple) <= 100):
                offer(f'leverage_legs.{index}.snapshot', f'/ctx/leverage_legs/{index}', ticker,
                      f'{ticker} 跟踪 {underlying}，杠杆 {multiple:g} 倍', [ticker, underlying, multiple])

    for ticker, row in (context.get('peer_scan') or {}).items():
        if not isinstance(row, dict) or not isinstance(ticker, str) or not _ID_VALUE.fullmatch(ticker):
            continue
        rank, size, top = row.get('rank'), row.get('rank_size'), row.get('top_3')
        if not (type(rank) is int and type(size) is int and 1 <= rank <= size
                and isinstance(top, list) and 1 <= len(top) <= 3):
            continue
        peers = []
        for peer in top:
            if not isinstance(peer, dict):
                break
            code, move = peer.get('ticker'), peer.get('pct_1d')
            if not (isinstance(code, str) and _ID_VALUE.fullmatch(code)
                    and (type(move) is int or type(move) is float and isfinite(move))):
                break
            value = _pct_text(move)
            peers.append(f"{code} {'+' if float(value) > 0 else ''}{value}%")
        else:
            subject = ticker
            anchor, session = row.get('rank_ticker'), row.get('anchor_session')
            if isinstance(anchor, str) and _ID_VALUE.fullmatch(anchor) and anchor != ticker:
                stamp = f'，{session}' if isinstance(session, str) and re.fullmatch(r'20[0-9]{2}-[0-9]{2}-[0-9]{2}', session) else ''
                subject = f'{ticker}（标的 {anchor}{stamp}）'
            display = f'{subject} 同业排名 {rank}/{size}，前{len(peers)}名：' + '、'.join(peers)
            offer(f'peer_scan.{ticker}.snapshot', f'/ctx/peer_scan/{ticker}/top_3',
                  ticker, display, [rank, size, [p['pct_1d'] for p in top]])

    for i, row in enumerate((context.get('risk_followups') or {}).get('rows') or []):
        if not isinstance(row, dict):
            continue
        ticker, date = row.get('ticker'), row.get('review_at')
        days, count = row.get('days_open'), row.get('recurrence_count')
        rule = FORCED_DEBT_RULE.get(row.get('type'))
        if (rule and isinstance(ticker, str) and _ID_VALUE.fullmatch(ticker)
                and isinstance(date, str) and _TIME_VALUE.fullmatch(date)
                and type(days) is int and days >= 0 and type(count) is int and count >= 0):
            display = f'{ticker} {rule} · 已挂账 {days} 天，{date} 复查，累计 {count} 次'
            offer(f'risk_followups.rows.{i}.snapshot', f'/ctx/risk_followups/rows/{i}',
                  ticker, display, [row.get('breach_id'), row.get('type')])
    for i, row in unavailable_checks(context):
        ticker = row.get('ticker')
        window = {'session': '单日', 'five_sessions': '五交易日'}.get(row.get('window'))
        if window and isinstance(ticker, str) and _ID_VALUE.fullmatch(ticker):
            offer(f'strategy_checks.{i}.snapshot', f'/ctx/strategy_checks/{i}', ticker,
                  f'{ticker} {window}策略证据不足，无法判断升级条件',
                  [row.get('holding'), row.get('window'), row['status'], row.get('threshold_pct')])

    metrics = context.get('decision_metrics') or {}
    if typed(context):
        def offer_rate(pointer, label, row, count_key):
            if not isinstance(row, dict):
                return
            n, rate = row.get(count_key), row.get('win_rate')
            if (type(n) is int and n > 0 and type(rate) in (int, float) and 0 <= rate <= 1):
                offer(pointer.replace('/', '.') + '.snapshot', '/ctx/' + pointer, label,
                      f'{label} 已结 {n} 个样本，胜率 {rate:.2%}', [n, rate])

        for key, label in (('active', '主动'), ('passive', '被动')):
            offer_rate('decision_metrics/' + key, label, metrics.get(key), 'n_episodes')
        for key, row in (metrics.get('by_driver') or {}).items():
            if isinstance(key, str) and re.fullmatch('[a-z_]{1,32}', key):
                offer_rate('decision_metrics/by_driver/' + key, key, row, 'n_episodes')
        for key, row in (context.get('reflections') or {}).items():
            if isinstance(key, str) and _ID_VALUE.fullmatch(key):
                offer_rate('reflections/' + key, key, row, 'n')
    populations = metrics.get('execution_by_kind') or {}
    for kind, label in (('active', '主动'), ('passive', '被动')):
        row = populations.get(kind)
        if not isinstance(row, dict):
            continue
        counts = [row.get(k) for k in ('followed', 'not_followed', 'unknown')]
        if all(type(n) is int and n >= 0 for n in counts):
            display = f'{label}建议执行 {counts[0]} 次、未执行 {counts[1]} 次、判不了 {counts[2]} 次'
            offer(f'decision_metrics.execution_by_kind.{kind}.snapshot',
                  f'/ctx/decision_metrics/execution_by_kind/{kind}', kind, display, counts)
    return facts


LINE_RULE = (
    FIELD_RULE + '受检标的全篇逐行核对，含中性点名和引用展开。动作、策略、风险与整行事实只复制本代对应令牌，'
    '独占一行，不加标题、项目符号或说明。普通事实行只用同代字段令牌和中文逗号。'
    '另起行写不点名的分析，不追加交易指令。没有匹配记录就删去该行，不能替换成含义不同的声明。'
)


def _candidates(context, held):
    """Scope precedes eligibility. A damaged plan still protects its subject."""
    for ticker, policy in (context.get('holding_policies') or {}).items():
        if (policy or {}).get('forbid_reduce_advice'):
            yield ticker, f'holding_policies.{ticker}', f'/ctx/holding_policies/{ticker}/forbid_reduce_advice', 'hold'
    for i, row in enumerate((context.get('plan_context') or {}).get('open') or []):
        ticker = row.get('ticker')
        if not ticker:
            continue
        base = (ticker, f'plan_context.open.{i}', f'/ctx/plan_context/open/{i}/ticker')
        if ticker in held:
            yield *base, 'hold'
        elif row.get('action') in ('cut', 'trim_on_rebound'):
            yield *base, 'reduce'
            if row.get('driven_by') == 'risk_rule':
                yield *base, 'stop'
    for i, debt in enumerate(context.get('risk_debts') or []):
        if not isinstance(debt, dict) or debt.get('type') not in FORCED_DEBT_RULE:
            continue
        for j, ticker in enumerate(debt.get('targets') or []):
            yield ticker, f'risk_debts.{i}.targets.{j}', f'/ctx/risk_debts/{i}/targets/{j}', 'breach'


def unavailable_checks(context):
    for index, row in enumerate(context.get('strategy_checks') or []):
        if isinstance(row, dict) and row.get('status') == 'unavailable':
            yield index, row


def unavailable_subjects(context):
    rows = list(unavailable_checks(context))
    if not rows:
        return set()
    return {'P0'} | {row['ticker'] for _, row in rows if isinstance(row.get('ticker'), str) and row['ticker']}


def action_scope(context, held):
    return sorted(unavailable_subjects(context) | {
        ticker for ticker, *_ in _candidates(context, held) if isinstance(ticker, str) and ticker
    })


def action_catalog(context, held):
    out = {}
    for _, ident, pointer, kind in _candidates(context, held):
        try:
            out[ident + '.' + kind] = action_claim(context, held, pointer, kind)
        except ValueError:
            continue
    return out


LINE_SECTIONS = {
    'leverage_legs': '技术面', 'reflections': '技术面', 'peer_scan': '情绪面', 'holdings': '技术面', 'full_holdings': '技术面',
    'plan_context': '操作建议', 'holding_policies': '操作建议', 'decision_metrics': '操作建议',
    'risk_debts': '风险提示', 'risk_followups': '风险提示', 'strategy_checks': '风险提示',
}


_MEASURE_ROLES = {
    'shares': '计划股数', 'pct': '比例', 'price': '价格', 'confidence': '信心',
    'valid_for_sessions': '有效交易日', 'shares_to_review_line': '到复查线需减股数',
    'remaining_shares_at_review_line': '到复查线剩余股数',
    'post_trim_weight_pct': '剩余权重', 'chop_drag_pct_per_month': '每月横盘衰减',
    'priced_chop_drag_sum_pct_per_month': '已计价标的每月横盘衰减算术和',
}


def _bound_measurement(roots, parts, owner, text, match, value):
    """Resolve subject and basis before granting a receipt for a numeric token."""
    if (owner and parts[:2] in (['ctx', 'holdings'], ['packet', 'tickers'])
            and (len(parts) < 3 or parts[2] != owner)):
        raise ValueError('数值引用与当前标的不符')
    field = parts[-1]
    if parts[0] != 'decision' and field not in (DRAG_FIELD, DRAG_SUM_FIELD):
        return value
    role = _MEASURE_ROLES.get(field)
    if not role:
        raise ValueError('未登记的计划数值角色')
    row = _resolve(roots, parts[:-1])
    if not isinstance(row, dict):
        raise ValueError('数值引用缺来源记录')
    subject = row.get('ticker')
    if field == DRAG_FIELD:
        if len(parts) != 5 or parts[:3] != ['ctx', 'breakeven_math', 'rows'] or not subject:
            raise ValueError('衰减需要同代逐票测算行')
        if row.get('vol_unavailable_reason'):
            raise ValueError('未测量的标的不能引用衰减')
    elif field == DRAG_SUM_FIELD:
        if parts[:-1] != ['ctx', 'breakeven_math'] or owner or row[field] != priced_drag_total(row.get('rows') or []):
            raise ValueError('合计仅能在组合层使用实测算术和')
    if subject and owner and subject != owner:
        raise ValueError('数值引用与当前标的不符')
    line = text[text.rfind('\n', 0, match.start()) + 1:].split('\n', 1)[0]
    if line.strip().removesuffix('。').rstrip() != match[0]:
        raise ValueError('计划和周期数值须独立填写，不能改写口径')
    basis = {'trim_at_trigger': '触发价', 'trim_at_mark': '现价'}.get(parts[1], '')
    return f'{subject or owner or ""} {basis}{role} {value}'.strip()


def restricted_field(path):
    return (path[:1] == ['ctx'] and len(path) > 1
            and (path[1] in {'market_readings', 'decision_metrics', 'reflections'}
                 or path[1] == 'risk_followups' and path[-1] in {'days_open', 'recurrence_count'}))


def line_mode(token):
    return token.partition('|')[2].partition('.')[0] in _LINE_MODES


def line_receipt(source, display, resolved):
    """A successful reference elsewhere never certifies authored words here."""
    tokens = TOKEN.findall(source)
    if not tokens or not all(t in resolved for t in tokens):
        return None
    if any(map(line_mode, tokens)):
        if len(tokens) != 1 or source.strip().removesuffix('。').rstrip() != '[[' + tokens[0] + ']]':
            return None
    elif TOKEN.sub('', source).strip(' \t，、：。'):
        return None
    return display.strip().removesuffix('。').rstrip()


# Standalone measurements are not whole-line claims. Only suppress facts
# already owned by the structured plan/risk tables; keep trigger evidence.
_REPORT_MEASUREMENTS = {
    ('plan_context', 'open'): {
        'condition_price': ('计划触发价', 'action'),
        'shares': ('计划数量', 'action'),
        'pct': ('计划仓位比例', None),
    },
    ('plan_triggers',): {
        'last': ('现价', None),
        'through_pct': ('穿越幅度', None),
        'restated_count': ('计划重述次数', None),
    },
    ('risk_debts',): {'days_open': ('风险挂账时间', 'risk')},
}


class ClaimRenderer:
    """Read exact paths from trusted inputs and collect authoring errors."""

    def __init__(self, context, *, packet=None, receipts=(), plan_holds=()):
        self.plan_holds = plan_holds
        self.roots = {'ctx': context, 'packet': packet or {}, 'compute': {
            row['receipt_id']: row for row in receipts if isinstance(row.get('receipt_id'), str)
        }}
        self.issues = []
        self.advisories = []
        self.references = []
        self.resolved_tokens = set()
        self.action_lines = []
        self.section_claim_lines = {
            'action': set(), 'risk': set(), 'quotes': {}, 'anomaly_headings': set(),
        }
        self._snapshots = None
        self._snapshot_quotes = {}
        self.measurements_by_scope = {}

    @property
    def blocking_issues(self):
        return [issue for issue in self.issues if not isinstance(issue, Advisory)]

    def _claim(self, token, roots, *, _allow_hint=True, _lenient_status=False):
        pointer, _, mode = token.partition('|')
        path = _segments(pointer)
        if len(path) < 2:
            raise ValueError('需要具体字段')
        field = path[-1].lower()
        if typed(roots['ctx']) and path[:2] == ['ctx', 'research']:
            if mode != 'cite' or len(path) != 3:
                raise ValueError('研究记录只能按原始记录整条引用')
            conflicts = research_records.record_conflicts(path[2], _resolve(roots, path), roots['ctx'])
            if conflicts:
                raise ValueError(conflicts[0])
        if mode == 'cite':
            allowed = (any(part in _CITE_ROOTS for part in path[1:-1])
                       or path[0] == 'packet' and 'evidence' in path[1:-1])
            if not allowed:
                raise ValueError('需要资讯来源字段')
            return citation(
                _resolve(roots, path), market=roots['ctx'].get('market'), structured=typed(roots['ctx']),
                advise=lambda issue: self.advisories.append(Advisory(f'{pointer}：{issue}')),
                session_date=roots['ctx'].get('date') if path[0] == 'ctx' and len(path) >= 2 and path[1] == 'research' else None,
            ), False
        value = _resolve(roots, path)
        kind = mode.partition('.')[0]
        if kind == 'snapshot':
            if self._snapshots is None:
                facts = report_facts(roots['ctx'])
                self._snapshots = {item['token']: item['display'] for item in facts.values()}
                self._snapshot_quotes = {
                    item['token']: item['quote']
                    for item in facts.values() if isinstance(item.get('quote'), dict)
                }
            full_tok = f'[[{token}]]'
            display = self._snapshots.get(full_tok)
            if display is None:
                raise ValueError('整行事实已过期或被改写')
            if full_tok in self._snapshot_quotes:
                self.section_claim_lines['quotes'][display] = self._snapshot_quotes[full_tok]
            return display, False
        if kind in ACTION_MODES:
            claim = action_claim(roots['ctx'], self.plan_holds, pointer, kind)
            if claim['token'] != f'[[{token}]]':
                raise ValueError('动作引用已过期或被改写')
            return claim['display'], False
        if mode == 'ack' and len(path) == 2 and path[0] == 'ctx' and field in _ACK_FIELDS:
            if value is None or isinstance(value, (dict, list)):
                return '', False
            raise ValueError('确认字段需要本代状态对象或列表')
        if typed(roots['ctx']) and restricted_field(path):
            raise ValueError('外部市场读数用 |cite，统计与风险字段用完整本代事实行')
        if mode == 'count':
            if isinstance(value, list):
                return str(len(value)), True
            raise ValueError('计数需要一个结构化列表')
        if mode == 'status':
            matched, display = _status_display(path, value)
            if matched:
                if display is not None:
                    return display, False
                if _lenient_status:
                    return _UNREGISTERED_STATUS_DISPLAY, False
                raise ValueError('缺已登记的状态')
        elif not mode and _lenient_status and field in _STATUS_FIELDS:
            # Intraday keeps an unregistered bare /status path untouched; render
            # it without voiding the surrounding prose.
            matched, display = _status_display(path, value)
            if matched and display is None:
                return _UNREGISTERED_STATUS_DISPLAY, False
        if mode:
            if _allow_hint:
                if mode.startswith('cite|'):
                    candidate = f'{pointer}|cite'
                    try:
                        self._claim(candidate, roots, _allow_hint=False)
                    except ValueError:
                        pass
                    else:
                        raise ValueError(f'未知显示方式；请改为 [[{candidate}]]')
                elif '/' not in mode and '|' not in mode:
                    candidate = f'{pointer}/{mode}'
                    try:
                        self._claim(candidate, roots, _allow_hint=False)
                    except ValueError:
                        pass
                    else:
                        raise ValueError(f'未知显示方式；数值字段请用斜杠：[[{candidate}]]')
                try:
                    self._claim(pointer, roots, _allow_hint=False)
                except ValueError:
                    pass
                else:
                    raise ValueError(f'未知显示方式；请改为 [[{pointer}]]')
            raise ValueError('未知显示方式；请检查字段或改写为证据缺口')
        if len(path) == 5 and path[:2] == ['ctx', 'trigger_prices'] and field == 'price':
            # This producer preserves quote precision as text. Apply the same
            # finite, positive price gate used by the next-trigger renderer.
            _trigger_price(_resolve(roots, path[:-1]))
            return str(value), True
        if field == 'cite' and any(part in _CITE_ROOTS for part in path[1:-1]):
            if typed(roots['ctx']):
                raise ValueError('外部市场读数等资讯请引用原始记录的 |cite')
            if roots['ctx'].get('market') in ('hk', 'us') and _has_market_reading(value):
                raise ValueError('外部市场读数请用原始记录的 |cite')
            if path[:3] == ['ctx', 'live_information', 'summary']:
                raise ValueError('实时资讯请用原始记录的 |cite')
            return _inline(value), False
        if field in _SOURCE_FIELDS:
            return _inline(value), False
        if isinstance(value, str) and (
                (field in _ID_FIELDS and _ID_VALUE.fullmatch(value))
                or (field in _TIME_FIELDS and _TIME_VALUE.fullmatch(value))):
            return value, False
        try:
            return _numeric_display(value, path, roots), True
        except ValueError:
            if _allow_hint:
                candidate = f'{pointer}|status'
                try:
                    self._claim(candidate, roots, _allow_hint=False)
                except ValueError:
                    pass
                else:
                    raise ValueError(f'缺有限数值；状态字段请用 [[{candidate}]]')
                raise ValueError('缺有限数值；请删除该引用并说明证据缺口') from None
            raise

    def _reference_hint(self, token, error, roots):
        pointer, sep, mode = token.partition('|')
        if not error.prefix or not isinstance(error.node, dict) or mode not in ('', 'status', 'count'):
            return ''
        missing = _segments(pointer)[-1]

        def options(node, path, depth, *, same_name):
            for key, value in node.items():
                if not same_name or key == missing:
                    candidate = '/' + '/'.join(part.replace('~', '~0').replace('/', '~1')
                                               for part in (*path, key))
                    if re.search(r'[\s|\[\]：]', candidate):
                        continue
                    candidate += sep + mode
                    if len(candidate) > 150:
                        continue
                    try:
                        self._claim(candidate, roots)
                    except ValueError:
                        continue
                    yield f'[[{candidate}]]'
                elif depth and isinstance(value, dict):
                    yield from options(value, (*path, key), depth - 1, same_name=True)

        matches = list(islice(options(error.node, error.prefix, 3, same_name=True), 3))
        if matches:
            return '；同名可引用字段：' + '、'.join(matches)
        siblings = list(islice(options(error.node, error.prefix, 0, same_name=False), 5))
        if siblings:
            return '；最近可引用字段（仅在语义相符时使用）：' + '、'.join(siblings)
        return '；请改为说明证据缺口'

    def render(self, text, label, *, decision=None, ticker=None, scope=None,
               dense_measurements=True, narrative=False, report_labels=False):
        if not isinstance(text, str):
            return text
        roots = self.roots if decision is None else {**self.roots, 'decision': decision}

        measurements = {}
        citations = set()
        expanded_measurements = {}
        subjects = {}
        numerical_keys = []
        seen_cites_by_para: dict[int, set[tuple[str, str]]] = {}
        dup_cite_sentinel = '\uFFF2'

        def _cite_keys(pointer: str, rendered_value: str) -> list[tuple[str, str]]:
            keys = [('text', rendered_value.strip())]
            target = pointer[:-len('/cite')] if pointer.endswith('/cite') else pointer
            try:
                node = _resolve(roots, _segments(target))
            except ValueError:
                node = None
            if isinstance(node, dict):
                raw_url = str(node.get('url') or node.get('source_url') or '').strip()
                if raw_url:
                    try:
                        parts = urlsplit(raw_url)
                        norm_url = urlunsplit((
                            parts.scheme.lower(), parts.netloc.lower(),
                            parts.path.rstrip('/'), parts.query, '',
                        ))
                    except ValueError:
                        norm_url = raw_url
                    keys.append(('url', norm_url))
            return keys

        def replace(match):
            try:
                value, measurement = self._claim(match[1], roots, _lenient_status=True)
                pointer, _, mode = match[1].partition('|')
                if line_mode(match[1]):
                    before = text[:match.start()].rsplit('\n', 1)[-1]
                    after = text[match.end():].split('\n', 1)[0]
                    if before.strip() or after.strip() not in ('', '。'):
                        name = '整行事实' if mode.startswith('snapshot.') else '计划或风险声明'
                        raise ValueError(name + LINE_REQUIRED)
                if measurement and typed(roots['ctx']):
                    owner = ticker or (decision or {}).get('ticker')
                    value = _bound_measurement(roots, _segments(pointer), owner, text, match, value)
                self.resolved_tokens.add(match[1])
                if measurement:
                    measurements[match.start()] = match[1]
                    numerical_keys.append((match[1], value))
                    before = text[:match.start()].rsplit('\n', 1)[-1]
                    after = text[match.end():].split('\n', 1)[0]
                    legacy_percent = value.endswith('%') and after.startswith(('%', '％'))
                    suffix = after[1:] if legacy_percent else after
                    if issue := _measurement_edit(before, suffix, value, match[1], structured=typed(roots['ctx'])):
                        self.issues.append(f'{ISSUE} {label} {match[1][:150]}：{issue}')
                    if legacy_percent:
                        value = value[:-1]
                    expanded_measurements[match.start()] = value
                if pointer.endswith('/ticker'):
                    before = text[:match.start()].rsplit('\n', 1)[-1]
                    if (value and _ID_VALUE.fullmatch(value)
                            and re.search(rf'(?<![A-Za-z0-9]){re.escape(value)}$', before)):
                        self.issues.append(
                            f'{ISSUE} {label} {match[1][:150]}：引用本身会展开为 {value}，'
                            f'请去掉紧邻前置的重复代码「{value}」，直接写 [[{match[1]}]]'
                        )
                    expanded_measurements[match.start()] = value
                    subjects[match.start()] = value
                if mode == 'cite' or pointer.endswith('/cite'):
                    citations.add(match.start())
                    para_idx = len(re.findall(r'\n\s*\n', text[:match.start()]))
                    seen = seen_cites_by_para.setdefault(para_idx, set())
                    cite_keys = _cite_keys(pointer, value)
                    if any(key in seen for key in cite_keys):
                        return dup_cite_sentinel
                    seen.update(cite_keys)
                if match[1].startswith(('/decision/trim_at_mark/', '/decision/trim_at_trigger/')):
                    self.references.append(match[1].partition('|')[0])
                # Name scalar fields at expansion, before recording the verified
                # line. Inline references already have author-supplied context.
                if report_labels and not mode:
                    before = text[:match.start()].rsplit('\n', 1)[-1]
                    after = text[match.end():].split('\n', 1)[0]
                    if not before.strip() and not after.strip():
                        if pointer == '/ctx/plan_context/carried_over':
                            return f'沿用旧计划 {value} 条'
                        if pointer == '/ctx/quote_coverage/refreshed':
                            return f'已刷新行情 {value} 只'
                        if pointer == '/ctx/quote_coverage/active':
                            return f'在场持仓 {value} 只'
                        if pointer.startswith('/ctx/anomalies/') and pointer.endswith('/ticker'):
                            heading = f'异动标的 {value}'
                            self.section_claim_lines['anomaly_headings'].add(heading)
                            return heading
                        segs = _segments(pointer)
                        if measurement and len(segs) >= 4 and segs[0] == 'ctx' and segs[-2].isdecimal():
                            fields = _REPORT_MEASUREMENTS.get(tuple(segs[1:-2]), {})
                            row = _resolve(roots, segs[:-1])
                            code = row.get('ticker') if isinstance(row, dict) else None
                            if segs[-1] in fields and isinstance(code, str) and _ID_VALUE.fullmatch(code):
                                name, echo = fields[segs[-1]]
                                display = f'{code} {name}为 {value}。'
                                if echo:
                                    self.section_claim_lines[echo].add(display.removesuffix('。'))
                                return display
                        if (len(segs) == 6 and segs[:2] == ['ctx', 'peer_scan']
                                and segs[3] == 'top_3' and segs[5] == 'pct_1d'):
                            subject = segs[2]
                            scan_row = (roots['ctx'].get('peer_scan') or {}).get(subject)
                            top_row = _resolve(roots, segs[:5]) if isinstance(scan_row, dict) else None
                            if isinstance(top_row, dict) and _ID_VALUE.fullmatch(subject):
                                peer_code = top_row.get('ticker')
                                signed = value
                                if value.endswith('%') and not value.startswith(('+', '-')):
                                    try:
                                        if float(value[:-1]) > 0:
                                            signed = '+' + value
                                    except ValueError:
                                        pass
                                if peer_code == subject and scan_row.get('rank_size') == 1:
                                    return f'{subject} 同业仅自身：{signed}'
                                if isinstance(peer_code, str) and _ID_VALUE.fullmatch(peer_code):
                                    return f'{subject} 同业参考：{peer_code} {signed}'
                return value
            except ValueError as exc:
                hint = self._reference_hint(match[1], exc, roots) if isinstance(exc, MissingField) else ''
                self.issues.append(f'{ISSUE} {label} {match[1][:150]}：{exc}{hint}')
                return '—'

        raw = TOKEN.sub('', text)
        if typed(roots['ctx']):
            if issue := literal_issue(text):
                self.issues.append(f'{issue}（{label}）')
        elif not narrative and (bad := _UNBOUND_UNIT.search(raw)):
            self.advisories.append(Advisory(f'{label}含未绑定读数「{bad[0]}」，请核同代字段'))
        if '[[' in raw or ']]' in raw:
            fragment = ''
            if stray := re.search(r'\[\[[^\]]*$|\A[^[]*\]\]', raw):
                fragment = stray[0]
            elif stray := re.search(r'\]\]', raw):
                fragment = raw[max(0, stray.start() - 20):stray.end() + 20]
            elif stray := re.search(r'\[\[', raw):
                fragment = raw[stray.start():stray.end() + 20]
            if fragment:
                self.issues.append(f'{ISSUE} {label} 引用格式不完整（片段：…{fragment}…）')
            else:
                self.issues.append(f'{ISSUE} {label} 引用格式不完整')
        result = TOKEN.sub(replace, text)
        if dup_cite_sentinel in result:
            result = re.sub(rf'[、，,;；/ \t]*{dup_cite_sentinel}', '', result)
        if report_labels:
            for number, line in enumerate(result.splitlines(), 1):
                if bare_scalar_line(line):
                    self.issues.append(f'{ISSUE} {label} 第 {number} 行：数值须放入表格或含指标名的句子，不能独占一行')
        if not typed(roots['ctx']) and not narrative and roots['ctx'].get('market') in ('hk', 'us'):
            holdings = {ticker: f'/ctx/holdings/{ticker}/' for ticker in roots['ctx'].get('holdings') or {}}
            holdings.update({row['ticker']: f'/ctx/full_holdings/{index}/'
                             for index, row in enumerate(roots['ctx'].get('full_holdings') or [])
                             if row.get('ticker')})
            market_text = TOKEN.sub(lambda match: subjects.get(match.start(), match[0]), text)
            if clause := _has_unbound_market_reading(market_text, set(measurements.values()), holdings):
                # Quote the offending clause so the model edits exactly that
                # sentence instead of re-hunting through the draft.
                self.issues.append(Advisory(f'{ISSUE} {label} 外部市场读数须使用本代源记录的 |cite，'
                                   f'缺资料请说明（原句：{clause[:80]}）'))
        owner = ticker or (decision or {}).get('ticker')
        pointers = {token.partition('|')[0] for token, _ in numerical_keys}
        if not typed(roots['ctx']) and not narrative:
            # Quoted source headlines are not the author's own decay estimates.
            authored = TOKEN.sub(lambda match: expanded_measurements.get(match.start(), ''), text)
            self.issues.extend(f'{ISSUE} {label} {issue}' for issue in
                               validate_drag(authored, roots['ctx'], ticker=owner,
                                             references=pointers, require_context=True))
        repeated = len(set(numerical_keys)) < len(numerical_keys)
        if scope or owner:
            prior = self.measurements_by_scope.setdefault(scope or owner, set())
            repeated |= any(key in prior for key in numerical_keys)
            prior.update(numerical_keys)
        # Strip reference syntax and quoted news from the style check. The
        # pattern sees only the author's words and the positions of measurements.
        draft = TOKEN.sub(lambda match: MEASUREMENT if match.start() in measurements
                          else CITATION if match.start() in citations else ' ', text)
        self.advisories.extend(check_storytelling(
            draft, label, dense_measurements=dense_measurements,
            repeated_measurement=repeated))
        # A whole line composed exclusively of resolved evidence references
        # carries no author-supplied predicate. Never exempt surrounding words.
        if '[[' in text and text.count('\n') == result.count('\n'):
            for source, display in zip(text.split('\n'), result.split('\n')):
                if receipt := line_receipt(source, display, self.resolved_tokens):
                    self.action_lines.append(receipt)
                    tokens = TOKEN.findall(source)
                    if len(tokens) == 1 and line_mode(tokens[0]):
                        root = tokens[0].split('|', 1)[0].removeprefix('/ctx/').split('/', 1)[0]
                        if root in ('plan_context', 'holding_policies'):
                            self.section_claim_lines['action'].add(receipt)
                        elif root in ('risk_followups', 'risk_debts'):
                            self.section_claim_lines['risk'].add(receipt)
        return result

    def triggers(self, line, prefix):
        if not line:
            self.issues.append(f'{ISSUE} 下一触发：缺少结构化触发位')
            return ''
        rows = []
        for item in line.removeprefix(prefix).split('；'):
            try:
                match = TOKEN.fullmatch(item.strip())
                if not match:
                    # A lone token wrapped in prose is one mechanical step from
                    # valid: say the exact pure token to write.
                    bare = TOKEN.findall(item)
                    hint = f'，应为纯令牌 [[{bare[0]}]]' if len(bare) == 1 else ''
                    raise ValueError(f'每项需要一个 trigger_prices 引用{hint}')
                pointer, _, spec = match[1].partition('|')
                rows.append(_trigger(self.roots, _segments(pointer), spec))
            except ValueError as exc:
                # Name the offending item: the model must fix exactly that one
                # (2026-12-02 01:33: four identical, item-less errors, the
                # patch then made a fifth).
                self.issues.append(f'{ISSUE} 下一触发：{exc}（当前项：{item.strip()[:60]}）')
        return prefix + '；'.join(rows) if rows else ''


def status_display(context, pointer):
    """Return the registered display for ``[[pointer|status]]``, else None."""
    try:
        path = _segments(pointer)
        value = _resolve({'ctx': context}, path)
    except (ValueError, TypeError, KeyError):
        return None
    matched, display = _status_display(path, value)
    return display if matched and display is not None else None


def trigger_references(context):
    """A copy-ready trigger row per ticker, with both supported directions."""
    triggers = {}
    for ticker, rows in (context.get('trigger_prices') or {}).items():
        for i, row in enumerate(rows):
            try:
                _trigger_price(row)
            except ValueError:
                continue
            key = ticker.replace('~', '~0').replace('/', '~1')
            pointer = f'/ctx/trigger_prices/{key}/{i}'
            triggers[ticker] = {mode: f'[[{pointer}|{mode}]]' for mode in ('above', 'below')}
            break
    return triggers


def reference_contract(context):
    """Compact type/mode schema and exact references for ambiguous fields.

    Structural rules cover every leaf without repeating a schema for each
    quote or headline. Registered exceptions travel with their actual paths.
    """
    modes = {
        'number': {'display': [''], 'rule': '数值字段属于路径：[[/ctx/full_holdings/0/pct_1d]]，不加竖线；触发价行加 /price'},
        'date': {'display': [''], 'keys': sorted(_TIME_FIELDS), 'rule': '仅有效日期、时刻'},
        'text': {'display': [''], 'keys': sorted(_SOURCE_FIELDS | _ID_FIELDS),
                 'rule': '仅列出的标识和来源；其余文字从证据转述，无显示令牌'},
        'status': {'display': ['status'], 'keys': list(_STATUS_FIELDS),
                   'values': sorted(_STATUS_WORDS), 'rule': '仅登记值或 reference_fields 明示的路径'},
        'list': {'display': ['count'], 'rule': '按列表计数'},
        'ack': {'display': ['ack'], 'keys': sorted(_ACK_FIELDS), 'rule': '仅 /ctx 根字段，不输出文字'},
        'cite': {'display': ['cite'], 'roots': sorted(_CITE_ROOTS),
                 'rule': '引用有出处的资讯记录本身；合格 cite 叶字段也可用裸路径'},
        'trigger': {'display': ['above', 'below'],
                    'rule': '仅下一触发引用 /ctx/trigger_prices/代码/行号；散文读数加 /price'},
        'other': {'display': [], 'rule': '空值、普通对象、布尔或未登记枚举按证据理解，不直接引用'},
    }
    renderer = ClaimRenderer(context)
    fields = {}

    def visit(node, path, pattern, kind, mode):
        if not pattern:
            pointer = '/ctx/' + '/'.join(key.replace('~', '~0').replace('/', '~1') for key in path)
            token = f'{pointer}|{mode}' if mode else pointer
            entry = {'type': kind, 'display': []}
            if mode is not None:
                try:
                    renderer._claim(token, renderer.roots)
                except ValueError:
                    pass
                else:
                    entry.update(display=[mode], token=f'[[{token}]]')
            fields[pointer] = entry
            return
        key, *rest = pattern
        if key == '*':
            entries = node.items() if isinstance(node, dict) else (
                enumerate(node) if isinstance(node, list) else ())
            for name, value in entries:
                visit(value, [*path, str(name)], rest, kind, mode)
        elif isinstance(node, dict) and key in node:
            visit(node[key], [*path, key], rest, kind, mode)

    for pattern in _SPECIAL_DISPLAYS:
        kind = 'enum' if pattern[-1] in {'issue', 'forbid_reduce_advice'} else 'status'
        visit(context, [], pattern, kind, 'status')
    for pattern in _TEXT_EVIDENCE:
        visit(context, [], pattern, 'text', None)
    visit(context, [], ('risk_followups', 'rows', '*', 'review_at'), 'date', '')
    # Citation-only evidence records (e.g. anomaly_search items) have no cite
    # leaf: the token is the record itself with the registered |cite display.
    visit(context, [], ('anomaly_search', '*', 'items', '*'), 'cite', 'cite')
    return modes, fields


def resolved_in(text, renderer):
    """Reference tokens successfully resolved in this authored section."""
    return {match[1] for match in TOKEN.finditer(text) if match[1] in renderer.resolved_tokens}


def unbound_claims(text):
    """Uncited numeric readings or source claims in authored prose."""
    raw = TOKEN.sub(' ', text or '')
    found = []
    for pattern in (_UNBOUND_UNIT, _UNBOUND_READING):
        if bad := pattern.search(raw):
            found.append(f'未绑定读数「{bad[0]}」')
            raw = pattern.sub(' ', raw)
    if bad := _UNBOUND_SOURCE.search(raw):
        found.append(f'未绑定来源「{bad[0]}」')
    return found
