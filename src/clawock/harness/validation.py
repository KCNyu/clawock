"""Text and numeric validation primitives shared by every report path.

Moved out of `scripts/harness/_harness_common.py` so the report core can live in
the installed package: a wheel cannot reach `scripts/`, and `clawock report` must
work with no repository checkout at all.

These are pure functions over text and context dicts — no I/O, no git, no
workspace. `_harness_common` re-exports them, so all ten in-repo importers are
untouched.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from clawock import prose_claims
from clawock.prose_validation import (
    ADVISORY_MARK as ADVISORY_MARK,
    Advisory,
    PIPELINE_TERMS as PIPELINE_TERMS,
    check_identifier_leak as check_identifier_leak,
    check_pipeline_self_reference as check_pipeline_self_reference,
    section_prose_lines as section_prose_lines,
)


_TABLE_SEP_ROW = re.compile(
    r'^\s*(?:\|\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?|:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?)\s*$'
)


def _is_outer_piped(line):
    stripped = line.strip()
    return stripped.startswith('|') and stripped.endswith('|')


def _extract_md_tables(text):
    """Yield lists of consecutive lines forming markdown pipe tables.

    Recognizes both outer-piped tables (`| a | b |`) and GFM/Kramdown pipe
    tables without outer pipes (`a | b` followed by a separator row `--- | ---`).
    """
    blocks = []
    cur_block = []
    previous_end = 0
    for offset, line in section_prose_lines(text):
        if cur_block and text[previous_end:offset].strip():
            blocks.append(cur_block)
            cur_block = []
        previous_end = offset + len(line)
        if line.strip():
            cur_block.append(line)
        elif cur_block:
            blocks.append(cur_block)
            cur_block = []
    if cur_block:
        blocks.append(cur_block)

    for block in blocks:
        idx = 0
        n = len(block)
        while idx < n:
            line = block[idx]
            if idx + 1 < n and _cell_separators(line) > 0 and _TABLE_SEP_ROW.match(block[idx + 1]):
                tbl = [line, block[idx + 1]]
                idx += 2
                while idx < n and _cell_separators(block[idx]) > 0:
                    tbl.append(block[idx])
                    idx += 1
                yield tbl
            elif _is_outer_piped(line):
                tbl = [line]
                idx += 1
                while idx < n and _is_outer_piped(block[idx]):
                    tbl.append(block[idx])
                    idx += 1
                yield tbl
            else:
                idx += 1


def check_md_table_column_consistency(text):
    """Verify every markdown table inside text has uniform column counts
    across its header/separator/data rows.

    Use this when there's no canonical `raw_wechat_block` to compare against —
    e.g. LLM-authored pre-open.md where tables are composed (not copied).
    A diverging segment count breaks markdown renderers.

    Returns list of issue strings.
    """
    issues = []
    for i, tbl in enumerate(_extract_md_tables(text), start=1):
        counts = {_table_cell_count(ln) for ln in tbl}
        if len(counts) > 1:
            issues.append(f'markdown 表格 #{i} 列数不一致: pipe-segments={sorted(counts)}')
    return issues


_TABLE_CODE_SPAN = re.compile(r'(?<![`\\])(`+)(?!`).*?(?<!`)\1(?!`)')


def _cell_separators(line):
    r"""Pipes that actually divide cells.

    `\|` is the markdown escape for a literal pipe and renders inside one cell,
    so counting it as a separator reports a broken table for content that is
    correct — which is what a news headline ("Market Alert | MINIMAX...") or a
    quoted rationale does to any renderer that escapes its cells properly.
    """
    # Kramdown parses code spans before splitting the remaining table text.
    text = _TABLE_CODE_SPAN.sub('code', line)
    return len(re.findall(r'(?<!\\)\|', text))


def _table_cell_count(line):
    """Column count for a markdown table row with or without outer pipes."""
    text = _TABLE_CODE_SPAN.sub('code', line.strip())
    if text.startswith('|'):
        text = text[1:]
    if text.endswith('|'):
        # Only strip an unescaped trailing pipe (even number of preceding backslashes).
        bs = len(text) - 1 - len(text[:-1].rstrip('\\'))
        if bs % 2 == 0:
            text = text[:-1]
    return len(re.findall(r'(?<!\\)\|', text)) + 1


def mentions_ticker(text, ticker):
    """True when `ticker` stands in `text` as its own code, not inside another.

    A bare substring test let one code vouch for another: QQQ is inside TQQQ
    and SPCX inside "SPCH 2xSPCX" in real pre-open prose, and an HK code can
    sit inside a longer digit run (00100 in 1500100). Only a neighbour of the
    same kind breaks a mention — the prose glues codes to numbers and CJK
    ("SPCH44.71%单名", "SPCH2x在趋势OFF"), and those are mentions (#1557).
    """
    ticker = str(ticker or '')
    if not ticker:
        return False
    code = re.escape(ticker)
    if ticker.isascii() and ticker.isdigit():
        kind = r'0-9'
        # HKEX's five-digit spelling permits omitted padding zeros. Normalize
        # only fullwidth digits, keeping the existing neighbouring-code rule.
        text = (text or '').translate(str.maketrans('０１２３４５６７８９', '0123456789'))
        if len(ticker) == 5 and ticker.startswith('0') and ticker.strip('0'):
            bare = ticker.lstrip('0')
            padding = len(ticker) - len(bare)
            if len(bare) >= 4:
                code = rf'0{{0,{padding}}}{bare}'
            else:
                # A short unqualified number could be a quantity or a price.
                shortened = rf'0{{0,{padding}}}{bare}'
                four_digits = rf'0{{{4 - len(bare)},{padding}}}{bare}'
                code = (rf'(?:{four_digits}|(?<=(?i:HK:)){shortened}|'
                        rf'{shortened}(?=(?i:\.HK)(?![A-Za-z0-9])))')
    elif ticker.isalpha():
        kind = r'A-Za-z'
    else:
        kind = r'A-Za-z0-9'
    pattern = rf'(?<![{kind}]){code}(?![{kind}])'
    return re.search(pattern, text or '') is not None


def section_marker_end(text, marker):
    """End offset of `marker` where it opens a line, or -1.

    A required section opens a line (≤3 horizontal spaces, including CJK
    ideographic spaces, and an optional `#` heading or `**`), never the marker named inside a sentence:
    「本报告不含 ▎情绪面、▎技术面…」 used to satisfy every required section
    at once (#2049). Same rule as the brief's section-marker lines.
    """
    pattern = re.compile(rf'^[ \u3000]{{0,3}}(?:#{{1,6}}[ \t\u3000]+|\*\*)?{re.escape(marker)}')
    for offset, line in section_prose_lines(text):
        if match := pattern.match(line):
            return offset + match.end()
    return -1


def section_body(text, marker):
    """Reader prose below a named section, ending at the next card heading."""
    start = section_marker_end(text, marker)
    if start < 0:
        return ''
    lines = []
    for offset, line in section_prose_lines(text[start:]):
        if offset and re.match(r'^\s*(?:#{1,6}\s+|\*\*)?▎', line):
            break
        lines.append(line.removeprefix('**') if not offset else line)
    return '\n'.join(lines).strip()


def has_section_marker(text, marker):
    return section_marker_end(text, marker) >= 0


def _contains_phrase(text, phrase):
    """Literal phrases (except directly negated waiting); standalone ASCII words.

    A model writes `todo`/`tbd` as readily as `TODO`/`TBD` (#1771). The
    Case-insensitive matching avoids matching identifiers such as TODO_123 or
    numbered references such as TBD-456 while still catching "TODO:" in prose.
    """
    text = ''.join(char for char in text if unicodedata.category(char) != 'Cf')
    if not phrase.isascii():
        # A direct refusal to wait is an executable judgment, not a placeholder.
        # Inspect every occurrence: an earlier negation cannot excuse a later
        # affirmative placeholder in another clause. Other phrases stay exact.
        for match in re.finditer(re.escape(phrase), text):
            prefix = text[max(0, match.start() - 12):match.start()]
            if phrase == '等待数据' and re.search(r'(?:无需|不用|不必|不需要)\s*$', prefix):
                if not re.search(r'(?:并非|不是|不能|并不)(?:无需|不用|不必|不需要)\s*$', prefix):
                    continue
            return True
        return False
    pattern = rf'(?<![A-Za-z0-9_]){re.escape(phrase)}(?![A-Za-z0-9_]|[-.:][A-Za-z0-9_])'
    return re.search(pattern, text, re.IGNORECASE) is not None


# Placeholder prose. One table for every entry that ships model text — brief,
# report and intraday all hold `敷衍词` critical, so a copy of this list inside
# one entry is how intraday once refused fewer words than report (#1776). It
# lived in `harness/report.py` until the brief and intraday postflights stopped
# importing a sibling entry to reach it.
FORBIDDEN_PHRASES = ['数据待获取', '等待数据', '数据缺失（占位）', 'TODO', 'TBD']


def validate_forbidden_phrases(text, phrases, label='报告'):
    """Return one issue per forbidden phrase found in text."""
    return [f'{label}含敷衍词 "{p}"' for p in phrases if _contains_phrase(text, p)]


# SCOPE, stated plainly: this catches magnitudes that appear NOWHERE in the
# context. It cannot catch a real number attached to the wrong thing — the same
# report's "07226 + 03033 各 1000 股" quotes a share count that genuinely exists
# (03033 holds 1000), it is simply not 07226's. That class is addressed by not
# restating position sizes at all (SKILL rule) and by handing the prose the plan's
# own numbers (plan_context, issue #119), not by a regex.
_MAGNITUDE = {'百万': 1_000_000, '千万': 10_000_000,
              '万': 10_000, '亿': 100_000_000, 'w': 10_000}
_MAG = r'(?:百万|千万|万|亿)'
# Bare currency codes and 元 are how an analyst writes a cross-border target
# ("4.26 百万美元"); they are currency claims too (#3342).
_CURRENCY = r'(?:HK\$|US\$|RMB|USD|HKD|CNY|\$|¥|港元|美元|港币|元)'
# A thousands separator groups exactly three digits. `\d[\d,]*` also swallowed a
# list comma — 2026-09-08 hk-pm "跌得接近 00100,12pp 背离" was reported as the
# unverifiable number "00100,12pp".
_DIGITS = r'(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)'
_NUM = rf'-?{_DIGITS}(?:\.\d+)?'
_UNIT_NUM = rf'[+-]?{_DIGITS}(?:\.\d+)?'
_SHARE_CLAIM = re.compile(rf'({_UNIT_NUM})\s*({_MAG})?\s*(?:股|shares?(?![A-Za-z0-9_]))')
_CURRENCY_CLAIM = re.compile(
    rf'{_CURRENCY}\s*({_UNIT_NUM})\s*({_MAG})?|({_UNIT_NUM})\s*({_MAG})?\s*{_CURRENCY}'
)
_CASH_DIRECTION = re.compile(r'(盈利|浮盈|亏损|浮亏)\s*[:：]?\s*$')
_HAS_DIGIT = re.compile(r'\d')
_SHARE_KEY = re.compile(r'(?:^|_)(?:shares?|quantity|qty|size_shares)(?:_|$)')
_MONEY_KEY = re.compile(
    r'(?:^|_)(?:amount|value|cash|cost|pnl|profit|loss|principal|exposure|market_value)(?:_|$)'
)
# Analyzer holdings rows have ticker, share count, price, then P&L columns.
# The second cell is a share count even though the rendered block omits 股.
_HOLDING_SHARES = re.compile(r'^\s*\|\s*[^|]+\|\s*(' + _NUM + r')\s*\|', re.MULTILINE)
# A range whose endpoints run backwards describes nothing real. The ASCII hyphen is
# deliberately NOT a separator here: HK tickers are numeric, so "07226 -3.5%" —
# the most common phrase in these reports — parsed as a range from 07226 to 3.5.
# Checked against 23 real sent reports: that one character was every false
# positive. `~` is what the observed defect ("+0.3~-0.4%") actually used.
_RANGE = re.compile(rf'({_UNIT_NUM})\s*(?:~|～|—|–|到|至)\s*({_UNIT_NUM})\s*%')
_UNIT_CLAIMS = {
    'percent': re.compile(rf'({_UNIT_NUM})\s*[%％]'),
    'pp': re.compile(rf'({_UNIT_NUM})\s*(?:pp(?![A-Za-z0-9_])|个百分点|百分点)', re.IGNORECASE),
    # `×` followed by another number is a multiplication the prose wrote out,
    # not a multiple it claims: "300×$9.79 ≈ $2,940" was reported as "300x".
    'multiple': re.compile(
        rf'({_UNIT_NUM})\s*(?:[xX×](?![A-Za-z])(?!\s*(?:HK\$|US\$|\$|¥)?\s*\d)|倍)'),
    'sigma': re.compile(rf'({_UNIT_NUM})\s*(?:σ|sigma(?![A-Za-z0-9_]))', re.IGNORECASE),
}
_UNIT_LABELS = {'percent': '%', 'pp': 'pp', 'multiple': 'x', 'sigma': 'σ'}
# 0..1 ratios the prose states as percentages.
_RATIO_AS_PERCENT = frozenset({'win_rate', 'vol20_annualized'})
_UNIT_KEY_HINTS = {
    # ``range_pos`` is the T+0 strategy's 0–100 intraday range percentile.
    # It is rendered and discussed with ``%`` even though its established JSON
    # key predates the otherwise-consistent ``*_pct`` naming convention.
    # The quant rows' momentum leaves are percentages under names that predate
    # ``*_pct`` too; without them a copied "1 个月 -29.1%" and an invented one
    # got the same verdict (#2636).
    'percent': re.compile(r'(?:^|_)(?:pct|percent|percentage|range_pos)(?:_|$)'
                          r'|^mom_(?:1m|3m|6m|12_1)$'),
    'pp': re.compile(r'(?:^|_)(?:pp|percentage_points?)(?:_|$)'),
    'multiple': re.compile(r'(?:^|_)(?:multiple|multiplier|leverage|leverage_ratio)(?:_|$)'
                           r'|^range_used_atr$'),
    'sigma': re.compile(r'(?:^|_)(?:sigma|z_?score\d*)(?:_|$)'),
}
# A hypothetical percentage is not a claim about current evidence. Keep the
# long-standing low-noise boundary: "若再跌 2%" may be scenario prose, while an
# asserted "今日 -2%" must quote the context.
_HYPOTHETICAL = re.compile(r'(?:若|如果|假如|一旦|假设|情景|scenario|\bif\b)', re.IGNORECASE)

# A narrow exception for arithmetic whose complete multiplication is visible.
# This deliberately requires the operator and an equality marker; merely putting
# two numbers in the same sentence must not authorize a third one.  It covers
# the two recurring forms the live corpus exposed:
#   -1.92% × 2 ≈ -3.84%       300 × $9.79 ≈ $2,940
_PRODUCT = re.compile(
    rf'(?<![A-Za-z0-9_./])'
    rf'(?P<a_cur>{_CURRENCY})?\s*(?P<a>{_UNIT_NUM})\s*(?P<a_pct>[%％])?\s*'
    rf'[×*]\s*'
    rf'(?P<b_cur>{_CURRENCY})?\s*(?P<b>{_UNIT_NUM})\s*(?P<b_pct>[%％])?\s*'
    rf'(?P<eq>≈|=)\s*'
    rf'(?P<result_cur>{_CURRENCY})?\s*(?P<result>{_UNIT_NUM})'
    rf'\s*(?P<result_mag>{_MAG})?'
    rf'\s*(?P<result_pct>[%％])?'
)
# Only book-scale currency figures are checked. US price talk is conventionally
# written with the symbol — "跌破 $65，下一支撑 $60" is a level, not a claim about
# the book, and flagging it would make the gate noise on ordinary technical
# analysis. Book amounts in this portfolio are five figures; the fabricated
# estimate this gate exists for (1.5-2 万 HK$ = 20,000) is far above the line.
MIN_CHECKED_AMOUNT = 1_000


def _cash_direction(text, start, raw):
    if raw.startswith(('+', '-')):
        return raw[0]
    direction = _CASH_DIRECTION.search(text[max(0, start - 10):start])
    if direction:
        return '-' if direction[1] in {'亏损', '浮亏'} else '+'
    return ''


def _rounding_tolerance(raw, magnitude=None):
    """Half a unit of the last digit the model actually wrote.

    A report that writes "+8%" where the context says 8.2 has rounded for
    readability; it has not invented a number. Demanding an exact match made
    that indistinguishable from a fabrication, and the result was noise at a
    rate nobody could keep reading past: over three days of live runs, 26 of 64
    slots carried an advisory and every one of them was a rounding — measured,
    not estimated.

    The width is derived from the writing, not configured: "8" claims one
    significant place and admits [7.5, 8.5]; "8.2" claims a tenth and admits
    [8.15, 8.25]. Writing more precisely therefore buys a tighter gate, which
    is the right incentive. A magnitude suffix scales it with the value, so
    "1.5 万" admits ±500 rather than ±0.05.
    """
    text = str(raw)
    decimals = len(text.split('.', 1)[1]) if '.' in text else 0
    return 0.5 * (10 ** -decimals) * _MAGNITUDE.get(magnitude, 1)


def _states(known, value, tolerance, *, signed=False):
    """Does `known` hold a number `value` could be a rounding of?

    An unsigned number may be a magnitude with direction carried by prose.
    An explicit sign must agree with the source.
    """
    if value is None:
        return True
    target = round(value if signed else abs(value), 4)
    if target in known or (not signed and -target in known):
        return True
    if signed:
        return any(candidate * value >= 0 and abs(candidate - target) <= tolerance
                   for candidate in known)
    return any(abs(abs(candidate) - target) <= tolerance for candidate in known)


def _as_number(raw, magnitude=None):
    try:
        value = float(str(raw).replace(',', ''))
    except (TypeError, ValueError):
        return None
    return value * _MAGNITUDE.get(magnitude, 1)


@lru_cache(maxsize=512)
def _number_key_units(key):
    return tuple(unit for unit, hint in _UNIT_KEY_HINTS.items() if hint.search(key))


@lru_cache(maxsize=512)
def _quantity_key_units(key):
    return tuple(unit for unit, hint in (('shares', _SHARE_KEY), ('currency', _MONEY_KEY))
                 if hint.search(key))


def _context_numbers(ctx):
    """Index the explicitly attached units in one traversal of the context.

    Quantity keys can also carry a numeric string. Percentages, multiples and
    other units on string leaves require an explicit unit in the string.
    """
    seen = {unit: set() for unit in (*_UNIT_CLAIMS, 'shares', 'currency')}

    def add(unit, raw, magnitude=None):
        value = _as_number(raw, magnitude)
        if value is not None:
            seen[unit].add(round(value, 4))

    def walk(node, key=''):
        if isinstance(node, dict):
            for child_key, value in node.items():
                walk(value, str(child_key).lower())
        elif isinstance(node, (list, tuple)):
            for value in node:
                walk(value, key)
        elif isinstance(node, bool):
            return
        elif isinstance(node, (int, float)):
            if key in _RATIO_AS_PERCENT and 0 <= node <= 1:
                add('percent', node * 100)
            for unit in _number_key_units(key):
                add(unit, node)
            for unit in _quantity_key_units(key):
                add(unit, node)
        elif isinstance(node, str):
            for unit in _quantity_key_units(key):
                add(unit, node)
            if not _HAS_DIGIT.search(node):
                return
            for unit, pattern in _UNIT_CLAIMS.items():
                for raw in pattern.findall(node):
                    add(unit, raw)
            for raw, magnitude in _SHARE_CLAIM.findall(node):
                add('shares', raw, magnitude)
            for match in _CURRENCY_CLAIM.finditer(node):
                raw = match.group(1) or match.group(3)
                direction = _cash_direction(node, match.start(), raw)
                add('currency', direction + raw.lstrip('+-'),
                    match.group(2) or match.group(4))
            if key == 'raw_wechat_block':
                for raw in _HOLDING_SHARES.findall(node):
                    add('shares', raw)

    walk(ctx)
    return seen


def _is_hypothetical_percent(text, start):
    clause_start = max(text.rfind(mark, 0, start) for mark in '\n。！？；;') + 1
    return bool(_HYPOTHETICAL.search(text[max(clause_start, start - 16):start]))


def _shown_product_results(text, known_quantities):
    """Positions of correct, explicitly written product results, by unit.

    ``≈`` gets a small relative allowance for presentation rounding (2937 ->
    2,940); ``=`` only gets the precision the result itself states.  Unit shape
    is part of the check, so a percent cannot validate a currency result or vice
    versa.
    """
    results = {'percent': set(), 'currency': set()}
    for match in _PRODUCT.finditer(text):
        a = _as_number(match.group('a'))
        b = _as_number(match.group('b'))
        result = _as_number(match.group('result'))
        if a is None or b is None or result is None:
            continue
        # "$2,940万" is 29,400,000, not the 2,937 the operands multiply to.
        if match.group('result_mag'):
            continue
        currencies = bool(match.group('a_cur')) + bool(match.group('b_cur'))
        percents = bool(match.group('a_pct')) + bool(match.group('b_pct'))
        if match.group('result_pct') and percents == 1 and currencies == 0:
            unit = 'percent'
        elif match.group('result_cur') and currencies == 1 and percents == 0:
            unit = 'currency'
            # Require a sourced share count and a sourced currency operand.
            # A ticker or date fragment cannot make a forged product valid.
            share, share_raw, money, money_raw = (
                (b, match.group('b'), a, match.group('a'))
                if match.group('a_cur') else
                (a, match.group('a'), b, match.group('b'))
            )
            if not (_states(known_quantities['shares'], share,
                            _rounding_tolerance(share_raw)) and
                    _states(known_quantities['currency'], money,
                            _rounding_tolerance(money_raw))):
                continue
        else:
            continue
        expected = a * b
        tolerance = _rounding_tolerance(match.group('result'))
        if match.group('eq') == '≈':
            tolerance = max(tolerance, abs(expected) * 0.002)
        if abs(result - expected) <= tolerance:
            results[unit].add(match.start('result'))
    return results


# Shown work is not invented. Replaying every report and intraday slot sent
# 2026-08-31..09-14, most figures this gate called "not in the context" were
# computed correctly from two numbers the same sentence had just quoted —
# "07226 -3.7% / 恒科 -1.92% 倍数 1.93x", "现价 359.20 高出 MA20 (324.9) 10.6%",
# "07226 -1.91% vs 恒科 -1.03% 杠杆差 0.88pp". 31 of 56 reports carried a
# notice, mostly for figures like these, and a notice that is usually wrong
# stops being read — including on the day it is right ("+6.3% alpha" for what
# was 5.25pp).
#
# So a derived figure passes when it is the difference (pp), ratio (x) or
# relative distance (%) of two numbers written EARLIER IN ITS OWN SENTENCE,
# within the rounding all three were written with. Arithmetic without its
# operands on the page ("杠杆放大比 ≈1.8x") still reports, and so does wrong
# arithmetic with them. Only the nearest few numbers qualify, so a long
# sentence of figures cannot vouch for an arbitrary one.
_OPERAND = re.compile(
    rf'(?<![A-Za-z0-9_./])({_UNIT_NUM})(?![\d/])\s*([%％]|pp(?![A-Za-z0-9_])|个百分点|百分点)?',
    re.IGNORECASE)
# A letter touching the number makes it a label ("5d", "M3"); a unit after a
# space still counts ("6200 股", "20 日线"), but a word does not ("HK$533 vs").
_NOT_A_QUANTITY_AFTER = re.compile(r'[A-Za-z]|\s*[σ×股万亿日天月年号条只手次]')
DERIVED_OPERANDS = 4
_DERIVED_FROM = {'pp': ('pct',), 'multiple': ('pct',), 'percent': ('plain',)}


def _sentence_operands(text, start, kinds):
    """The nearest DERIVED_OPERANDS numbers of `kinds` before `start`, same sentence."""
    begin = max(text.rfind(mark, 0, start) for mark in '\n。！？；;') + 1
    operands = []
    for match in _OPERAND.finditer(text, begin, start):
        raw, unit = match.group(1), match.group(2)
        if re.match(r'[+-]?0\d', raw):  # a numeric ticker, not a quantity
            continue
        if not unit and _NOT_A_QUANTITY_AFTER.match(text, match.end(1), start):
            continue
        kind = 'plain' if not unit else 'pct' if unit in '%％' else 'pp'
        if kind in kinds:
            operands.append((_as_number(raw), _rounding_tolerance(raw)))
    return operands[-DERIVED_OPERANDS:]


def _derived_range(unit, a, ta, b, tb):
    """|f(a, b)| over every rounding of both operands, as (low, high)."""
    if unit != 'pp' and b - tb <= 0 <= b + tb:
        return None
    op = {'pp': lambda x, y: x - y,
          'multiple': lambda x, y: x / y,
          'percent': lambda x, y: (x / y - 1) * 100}[unit]
    values = [op(x, y) for x in (a - ta, a + ta) for y in (b - tb, b + tb)]
    low, high = min(values), max(values)
    if low <= 0 <= high:
        return 0.0, max(-low, high)
    return min(abs(low), abs(high)), max(abs(low), abs(high))


def _derived_in_sentence(text, at, unit, raw):
    kinds = _DERIVED_FROM.get(unit)
    claim = _as_number(raw)
    if not kinds or claim is None:
        return False
    target, tolerance = abs(claim), _rounding_tolerance(raw)
    operands = _sentence_operands(text, at, kinds)
    for i, (a, ta) in enumerate(operands):
        for j, (b, tb) in enumerate(operands):
            span = None if i == j else _derived_range(unit, a, ta, b, tb)
            if span and span[0] <= target + tolerance and span[1] >= target - tolerance:
                return True
    return False


def _runs_backwards(lo, hi):
    """A range that describes nothing — not one ordered by size of a fall.

    "-1~-2%" / "0~-3.69%" is how a fall is said (跌 1 到 2 个点): 7 runs sent
    2026-08-31..09-14 were told such a range was "区间自相矛盾", every one of
    them an ordinary read. Only a range starting above zero and
    ending below its start — the shipped "+0.3~-0.4%", or "5~1%" — is
    backwards.
    """
    return lo is not None and hi is not None and lo > 0 and lo > hi


from clawock.decision.reflection_claims import (  # noqa: E402,F401
    _EPISODE_CLAIM, decision_win_rate_claims, episode_claim_mismatches,
)


def _episode_claim_mismatches(text, ctx):
    return episode_claim_mismatches(text, (ctx or {}).get('reflections'))


def with_compute_receipts(ctx, workspace):
    """`ctx` plus the receipts the model computed during this run.

    A number from `clawock tool compute` is not in the preflight context — the
    model asked for it afterwards — so the gate below would report a correctly
    quoted result as one "the context never states". The receipts carry their
    unit in the key (`value_pct`, `value_sigma`, …) like every other source.
    """
    if not isinstance(ctx, dict):
        return ctx
    from clawock.market_data import compute  # noqa: PLC0415

    receipts = compute.receipts_since(workspace, ctx.get('generated_at'))
    if not receipts:
        return ctx
    return {**ctx, 'compute_receipts': [
        {key: value for key, value in receipt.items() if key != 'inputs'}
        for receipt in receipts]}


def _unique_ticker_projections(rows):
    """A portfolio-level claim has no decision identity to resolve different sells."""
    by_ticker = {}
    for row in rows:
        ticker = row['ticker']
        if by_ticker.setdefault(ticker, row) != row:
            by_ticker[ticker] = None
    return by_ticker


def _concentration_claim_issues(text, ctx, scoped_prose=()):
    from clawock.portfolio.trim_claims import (
        position_fragments, position_subjects, trim_claim_warnings,
    )

    reviews = {row['ticker']: row for row in
               (ctx.get('risk_guardrail') or {}).get('concentration_reviews') or []
               if row.get('ticker')}
    if not reviews:
        return []
    projections = _unique_ticker_projections(ctx.get('plan_trim_projections') or [])
    book_projections = _unique_ticker_projections(ctx.get('plan_book_trim_projections') or [])
    subjects = position_subjects(ctx, (ticker for ticker, _, _, _ in scoped_prose))
    review_books = {
        ticker: {**row['trim_to_review_line'], 'price_basis': 'book_mark', 'review_only': True}
        for ticker, row in reviews.items() if row.get('trim_to_review_line')
    }
    issues = {}

    def check(fragment, ticker, own_ticker, own_projection, own_book):
        review = reviews.get(ticker)
        if not review or not any(unit in fragment for unit in ('%', '％', '复核线')):
            return
        if own_ticker == ticker:
            projection, book = own_projection, own_book
        else:
            projection, book = projections.get(ticker), book_projections.get(ticker)
        # A review without a planned sale still supplies a minimum-sale scenario.
        book = book or review_books.get(ticker)
        if projection is None and (own_ticker == ticker or ticker not in projections):
            projection = book
        for warning in trim_claim_warnings(fragment, projection or {}, book, review=review):
            issues[f'仓位支配度不符: {ticker} {warning}'] = None

    for ticker, fragment in position_fragments(text, subjects):
        check(fragment, ticker, None, None, None)
    for own_ticker, prose, projection, book in scoped_prose:
        for ticker, fragment in position_fragments(prose, subjects, own_ticker):
            check(fragment, ticker, own_ticker, projection, book)
    return list(issues)


_EXECUTION_LABELS = {
    '执行': 'followed', '已执行': 'followed', '未执行': 'not_followed',
    '判不了': 'unknown', '无法判定': 'unknown',
}
_EXECUTION_LABEL = '|'.join(_EXECUTION_LABELS)
_EXECUTION_NUMBER = r'\d+(?:,\d{3})*'
_EXECUTION_COUNT = rf'(?:{_EXECUTION_LABEL})\s*{_EXECUTION_NUMBER}\s*[次条笔]'
_EXECUTION_SCOPE = re.compile(
    rf'(主动|被动)\s*(?:建议|决策)\s*({_EXECUTION_COUNT}(?:\s*[、，,]\s*{_EXECUTION_COUNT})*)')
_EXECUTION_ITEM = re.compile(rf'({_EXECUTION_LABEL})\s*({_EXECUTION_NUMBER})')


def execution_count_issues(text, context):
    """Compare explicit execution counts with their stated population."""
    populations = ((context.get('decision_metrics') or {}).get('execution_by_kind') or {})
    issues = {}
    for scope, counts in _EXECUTION_SCOPE.findall(text):
        row = populations.get('active' if scope == '主动' else 'passive') or {}
        for label, raw in _EXECUTION_ITEM.findall(counts):
            expected = row.get(_EXECUTION_LABELS[label])
            if type(expected) is int and int(raw.replace(',', '')) != expected:
                issues[f'执行计数口径不符: {scope}建议{label} {raw} 次，同代台账为 {expected} 次'] = None
    return list(issues)


def check_numeric_claims(text, ctx, *, scoped_prose=()):
    """Reconcile bound concentration claims and aggregate weak provenance clues.

    Explicit concentration and execution contradictions retain their own verdict.
    Legacy prose also gets one advisory for unknown values or reversed ranges.
    Structured drafts check external market readings while resolving their
    citations, before this rendered-text check.
    """
    concentration_issues = _concentration_claim_issues(text, ctx or {}, scoped_prose)
    if scoped_prose:
        text = '\n'.join([text, *(f"- **{ticker or ''}** ·\n{prose}"
                                  for ticker, prose, _, _ in scoped_prose)])
    concentration_issues.extend(execution_count_issues(text, ctx or {}))
    portfolio_claims = list(decision_win_rate_claims(text, (ctx or {}).get('decision_metrics')))
    concentration_issues.extend(f'{prose_claims.ISSUE} 决策胜率口径不符: {finding}'
                                for _, finding in portfolio_claims if finding)
    # Per-ticker pairs and explicitly named portfolio populations have different owners.
    episode_text = text
    for (start, end), _ in sorted(portfolio_claims, reverse=True):
        episode_text = episode_text[:start] + ' ' * (end - start) + episode_text[end:]
    episode_mismatches = _episode_claim_mismatches(episode_text, ctx)
    if prose_claims.enabled(ctx):
        if episode_mismatches:
            concentration_issues.append(Advisory('context 里没有的数字: ' + ', '.join(episode_mismatches)))
        return concentration_issues
    known = _context_numbers(ctx)
    shown_products = _shown_product_results(text, known)
    unverified = []

    def check(value, label, tolerance, unit, at=None, *, signed=False):
        if at in shown_products['currency']:
            return
        if _states(known[unit], value, tolerance, signed=signed):
            return
        if label not in unverified:
            unverified.append(label)

    for raw, magnitude in _SHARE_CLAIM.findall(text):
        check(_as_number(raw, magnitude), f'{raw}{magnitude or ""}股',
              _rounding_tolerance(raw, magnitude), 'shares', signed=raw.startswith(('+', '-')))
    for match in _CURRENCY_CLAIM.finditer(text):
        if match.group(1):
            raw, magnitude, at = match.group(1), match.group(2), match.start(1)
        else:
            raw, magnitude, at = match.group(3), match.group(4), match.start(3)
        direction = _cash_direction(text, match.start(), raw)
        amount = _as_number(direction + raw.lstrip('+-'), magnitude)
        if amount is not None and abs(amount) >= MIN_CHECKED_AMOUNT:
            check(amount, f'{raw}{magnitude or ""}',
                  _rounding_tolerance(raw, magnitude), 'currency', at, signed=bool(direction))

    def check_unit(unit, raw, at):
        if unit == 'percent' and _is_hypothetical_percent(text, at):
            return
        if unit == 'percent' and at in shown_products['percent']:
            return
        # The unit set stays exact-per-unit on purpose: a rounding is a rounding
        # of the SAME quantity, so widening tolerance must not also let a percent
        # authorize a multiple. Only the width changes here.
        if _states(known[unit], _as_number(raw), _rounding_tolerance(raw),
                   signed=raw.startswith(("+", "-"))):
            return
        # An operand of a written-out product ("0.38% × 6200 × 现价") is not a
        # claimed multiple; the formula is what the SKILL asks prose to show.
        if unit == 'multiple' and re.search(r'[×*]\s*$', text[max(0, at - 4):at]):
            return
        if _derived_in_sentence(text, at, unit, raw):
            return
        label = f'{raw}{_UNIT_LABELS[unit]}'
        if label not in unverified:
            unverified.append(label)

    for unit, pattern in _UNIT_CLAIMS.items():
        for match in pattern.finditer(text):
            check_unit(unit, match.group(1), match.start())

    # A range carries its unit once, at the end: `_UNIT_CLAIMS['percent']` only
    # ever saw the upper bound, so the lower bound of "0.2~0.5%" was never
    # checked against anything. That blind spot was invisible while the upper
    # bound alone kept these findings alive — the shipped "+0.3~-0.4%" defect
    # this gate exists for is a fabricated LOWER bound as much as an upper one.
    for match in _RANGE.finditer(text):
        # The bound's own position: `text.find(raw)` located "0" of "0~-0.1%"
        # at the first zero anywhere in the report.
        check_unit('percent', match.group(1), match.start(1))
        check_unit('percent', match.group(2), match.start(2))

    for label in episode_mismatches:
        if label not in unverified:
            unverified.insert(0, label)

    impossible = [
        f'{lo}~{hi}%' for lo, hi in _RANGE.findall(text)
        if _runs_backwards(_as_number(lo), _as_number(hi))
    ]

    parts = []
    if unverified:
        shown = ', '.join(unverified)
        parts.append(f'context 里没有的数字: {shown}')
    if impossible:
        parts.append(f'区间自相矛盾: {", ".join(impossible)}')
    if not parts:
        return concentration_issues
    return concentration_issues + [Advisory(f'{"；".join(parts)} —— 数字只能引用 context，不许心算')]




def is_advisory(issue):
    """An advisory issue is reported but never escalates.

    Without this, an advisory check still counts toward `warn_max` and can push a
    report from `warn` (delivered) to `fail` (not delivered) purely by coexisting
    with two unrelated soft issues — verified: intraday `[soft-length, thin
    section, numeric]` categorised as `fail` while the same list minus the numeric
    line categorised as `warn`. An advisory heuristic that can silently cost kcn a
    report is worse than the cosmetic problem it reports.
    """
    return isinstance(issue, Advisory)


def split_advisory(issues):
    """Separate findings that can escalate from findings kept for diagnostics."""
    return ([i for i in issues if not is_advisory(i)],
            [i for i in issues if is_advisory(i)])


def product_status(status, escalating):
    """What the run PRODUCED, as opposed to what the checker noticed.

    An advisory-only run is a passing product. Escalating warnings remain
    visible in the workflow ledger. A failure still rejects the prose.
    """
    if status == 'warn' and not escalating:
        return 'pass'
    return status


def postflight_exit_code(product):
    """The exit code of a postflight that got as far as filing its verdict.

    An exec's exit code is read as the verdict on the whole cron turn: any
    non-zero, even one the model recovered from, files the run as `error`.
    `warn` means the product shipped with findings and the workflow ledger
    records the stage as `warning`. 2026-09-11's brief ended its turn on
    `ERR: Exec failed: clawock brief postflight` from the very run that had
    delivered, committed and published it — exit 1 on a size warning (the
    same family as #1429/#1430). Only `fail`
    — nothing committed — is a failure. Callers keep their own earlier
    `return 2` for a publication that did not land.
    """
    return 2 if product == 'fail' else 0


def categorize_issues(issues, critical_substrings, warn_max=2, extra_critical=None):
    """Common pass/warn/fail decision used by all postflights.

    - empty issues → pass
    - any issue containing any critical_substring OR matching extra_critical(i) → fail
    - advisory issues (see is_advisory) are reported but never counted or escalated
    - otherwise warn if ≤ warn_max non-advisory issues else fail

    extra_critical: optional callable(issue_str) -> bool for compound checks
    (e.g. hard char limit detection that can't be a simple substring).
    """
    if not issues:
        return 'pass'
    escalating = [i for i in issues if not is_advisory(i)]
    has_critical = any(
        any(c in i for c in critical_substrings)
        or (extra_critical is not None and extra_critical(i))
        for i in escalating
    )
    if has_critical:
        return 'fail'
    if not escalating:
        return 'warn'
    return 'warn' if sum(not is_soft_char_limit(i) for i in escalating) <= warn_max else 'fail'



# ── prose against the plan, the risk ledger and the holding strategy ──────────
#
# 2026-10-26: the close card listed 07226 under 「止损线已破」, its prose said
# 「纪律不触发，维持不动」, and the risk ledger had the hard stop open 74 days;
# the 21:33 open report wrote 「SPCH 硬止损信号挂着」 about a holding whose
# strategy is exempt from the hard stop. The card is fixed in code
# (chat_card.stop_is_action / debt_rows); these rules hold the model's prose to
# the same three records instead of asking it to read them right every time.
# They flag; the model keeps the judgment and the wording.

_REDUCE_SIZE = (
    r'(?:减|砍)\s*(?:到|至)?\s*(?:'
    r'\d+(?:\.\d+)?\s*(?:股|[%％]|成)|\d+\s*/\s*\d+(?!\d)'
    r'|[零〇一二两兩三四五六七八九十百千万萬]+\s*(?:股|成))')
_REDUCTION = re.compile(r'砍仓|砍掉|清仓|减仓|减持|减半|减一半|降仓|降低仓位|'
           r'卖出一部分|卖掉一半|卖掉部分|止损|'
           r'(?<![A-Za-z])(?:cut|trim)(?![A-Za-z])|' + _REDUCE_SIZE, re.IGNORECASE)
_DIRECTIVE_ADVERBS = r'立即|立刻|马上|及时|现在|继续'
_DIRECTIVE_WORD = re.compile(rf'建议|应当|应该|必须|{_DIRECTIVE_ADVERBS}|执行|先砍|先减|' + _REDUCE_SIZE)
# Here 执行 describes a plan's status. Other directive words in the same
# clause still count, including a separate instruction to execute that plan.
_PLAN_PENDING = re.compile(
    rf'(?:待|未)执行的?(?=\s*(?:{_REDUCTION.pattern})\s*(?:计划|旧单))', re.IGNORECASE)
_NON_ACTIONABLE_REDUCE = re.compile(
    rf'(?<!并非)(?<!不是)(?:不|无需|无须)\s*'
    rf'(?:(?:再|要|应当|应该|应|建议|重复|考虑|执行|提出|给出|设置|涉及|新增|增加|安排|进行|做|任何|{_DIRECTIVE_ADVERBS}|先|必|对\s*[A-Z0-9]+)\s*)*'
    rf'(?:{_REDUCTION.pattern})(?:\s*[、/或与及和]\s*(?:{_REDUCTION.pattern}))*(?:\s*(?:建议|动作|指令))?',
    re.IGNORECASE)
# A plan that holds a name usually names the line that would change that
# (「收盘失守 2.156 后重评换仓」); prose restating the condition is the plan.
_CONDITIONAL_REDUCE_PREFIX = re.compile(
    r'(?!.*(?:再谈|再说|再聊))'
    r'(?:(?:若|如果|假如|一旦|假设).+?\s*(?:则|就|才|再|后)?'
    r'|(?:失守|跌破|破位|反弹到|回升到|涨到|跌到)\s*\d+(?:\.\d+)?\s*(?:则|就|才|再|后))'
    rf'\s*(?:(?:建议|应当|应该|必须|{_DIRECTIVE_ADVERBS}|执行|考虑|先|分批)\s*)*$')
_CONDITIONAL_CLAUSE = re.compile(r'若|如果|假如|一旦|假设')
_DENIED_STOP = re.compile(
    r'(?:纪律|硬止损|止损|风控)[^。；，,\n]{0,6}(?:不触发|未触发|没触发|没有触发|不成立|已解除|未破|没破)'
    r'|(?:未|没|没有|不)(?:触发|破)[^。；，,\n]{0,4}(?:纪律|硬止损|止损)')
# The same denial said as a price still ahead: 「对硬止损 2.156」「离纪律线 2.156
# 只剩」「收盘压在 2.156 之下才是纪律触发」(2026-10-26 open, midday, afternoon).
# A percentage rule (「硬止损 -18%」) is the rule itself and passes.
_STOP_AS_LEVEL = re.compile(
    r'(?:硬止损|纪律线|纪律位|止损价|止损位|止损线)(?:价|位|线)?\s*(?:在|是|为)?\s*'
    r'\d+\.\d+(?![\d.]|\s*[%％])'
    r'|(?:才|再)(?:是|算|会)?[^。；，,\n]{0,4}(?:纪律|硬止损|止损)[^。；，,\n]{0,3}触发')
# An honest sentence says the level is already behind us: 「硬止损 2.156 早已
# 破线」「现价已收回…上方」. Those are exactly the facts the risk ledger wants,
# not the denial the gate targets; without this guard the price-shaped check
# read them as 「写成一条没破的价位」 (#3475).
_STOP_BREACH_ACK = re.compile(
    r'(?:已(?:经)?|早已|早于|此前|之前|当时|上月|昨天|上周)[^。；，,\n]{0,10}'
    r'(?:跌破|破线?|失守|击穿|穿破)'
    r'|(?:跌破|破线?|失守|击穿|穿破)了')
_STOP_RECOVERY_ACK = re.compile(
    r'(?:收(?:回|复)|站上|回到|重新站上|升破)(?:[^。；，,\n]{0,12}(?:上方|之上))?')
# A second ticker in the acknowledging clause makes it another holding's story
# (`...，RKLX 昨天跌破了`). The prose spells tickers in capitals; the owed
# tickers themselves are handled by `mentions_ticker` before this pattern.
_OTHER_SUBJECT = re.compile(r'(?<![A-Za-z])[A-Z]{2,6}(?![A-Za-z])')


def _acknowledges_owed_stop(sentence, ticker):
    """Is the acknowledgement about *this* owed holding, not a neighbour's move?

    #3475 admitted an honest 「早已破线」 so the price-shaped denial check would
    not fire on it. The first cut tested any acknowledgement anywhere in the
    sentence, so a cross-ticker clause (「…，RKLX 昨天跌破了」) or a subjectless
    recovery (「…，虽然收回上方了」) silenced the whole debt gate (#3493).
    Binding it per clause keeps the honest shapes:
    - same clause as the owed ticker or the stop level;
    - subjectless pure breach acknowledgement (「早在上月破了」);
    and refuses:
    - a clause naming another ticker;
    - a subjectless *recovery* claim, which says the level was reclaimed
      rather than that the breach happened.
    """
    for clause in re.split(r'[，,]', sentence):
        recovered = _STOP_RECOVERY_ACK.search(clause)
        if not recovered and not _STOP_BREACH_ACK.search(clause):
            continue
        if mentions_ticker(clause, ticker) or _STOP_AS_LEVEL.search(clause):
            return True
        if _OTHER_SUBJECT.search(clause):
            continue
        if recovered:
            continue
        return True
    return False


_HARD_STOP_EXEMPT = re.compile(
    r'(?:豁免|不适用|不受|免于|没有|无|不设|不走|不按)[^。；，,\n]{0,6}硬止损'
    r'|硬止损[^。；，,\n]{0,20}(?<![不未])(?:策略)?豁免'
    r'|硬止损[^。；，,\n]{0,20}不适用')
PLAN_CONSISTENCY = '与计划/账本不一致'


def _sentences(text):
    return [s for s in re.split(r'[。；\n]', text or '') if s.strip()]


def is_reduce_directive(sentence, *, allow_conditional=False):
    """Does some clause of `sentence` tell the reader to cut, trim or stop out?

    A clause that only names the old order (「旧计划仍挂 cut」) or refuses it
    (「不重复减仓建议」) is not one; each clause is read on its own so a factual
    first half cannot exempt a directive second half.
    """
    previous_condition = False
    for clause in re.split(r'([，,；;。\n])', sentence):
        if clause in ('，', ','):
            continue
        if clause in ('；', ';', '。', '\n'):
            previous_condition = False
            continue
        actionable = _NON_ACTIONABLE_REDUCE.sub(' ', clause)
        reduction = _REDUCTION.search(actionable)
        # Only a terminal nominal object can end a non-action phrase.
        # A following predicate (按止损线卖出) or a direct command
        # (执行硬止损) must remain visible. Never mask the rest of a clause.
        if reduction and reduction[0] == '止损':
            noun = actionable[reduction.end():].partition('与')[0].strip()
            if noun in ('线', '位', '状态', '确认'):
                prefix = actionable[:reduction.start()].rstrip().removesuffix('硬').rstrip()
                if not any(m.end() == len(prefix) or m[0] == '执行'
                           for m in _DIRECTIVE_WORD.finditer(prefix)):
                    reduction = _REDUCTION.search(actionable, reduction.end())
        if reduction and (_DIRECTIVE_WORD.search(_PLAN_PENDING.sub(' ', actionable))
                          or ('并' in actionable and _REDUCTION.fullmatch(actionable.rpartition('并')[2].strip()))):
            if not allow_conditional or not (
                previous_condition or _CONDITIONAL_REDUCE_PREFIX.search(actionable[:reduction.start()])
            ):
                return True
        # A comma can connect an explicit condition to the very next clause
        # (「若跌破前低，建议减半」). An action never supplies this condition.
        previous_condition = bool(allow_conditional and _CONDITIONAL_CLAUSE.search(actionable)
                                  and not reduction and not _DIRECTIVE_WORD.search(actionable)
                                  and not re.search(r'再谈|再说|再聊', actionable))
    return False


def check_plan_consistency(text, ctx, *, intraday=False, action_lines=()):
    """One finding naming every place the prose says the opposite of the record.

    - a name today's plan holds (`plans.plan_holds`) told to cut or stop out,
      outside a sentence that states the plan's own re-evaluation condition;
    - a breach the risk ledger still owes (`risk_debts`, hard stop or regime
      de-lever) called 「纪律/止损未触发」, or written as a price not yet broken;
    - a holding whose strategy forbids reduce advice described as under a hard
      stop, or told to reduce. Intraday keeps its stricter 策略冲突 severity.

    Program-rendered declarations were checked at resolution. Only exact
    whole lines are excluded from the legacy unbound-prose checks.
    Reports aggregate findings. Intraday also names each strategy conflict.
    """
    from clawock.decision.plans import plan_holds

    policies = ctx.get('holding_policies') or {}
    exempt = {t for t, policy in policies.items() if (policy or {}).get('forbid_reduce_advice')}
    held = plan_holds(ctx.get('plan_context')) - exempt
    owed = {}
    for debt in ctx.get('risk_debts') or []:
        rule = prose_claims.FORCED_DEBT_RULE.get(debt.get('type'))
        for target in (debt.get('targets') or []) if rule else []:
            owed.setdefault(target, (rule, debt.get('days_open') or 0))
    if action_lines:
        text = '\n'.join(line for line in text.split('\n')
                         if line.strip().removesuffix('。').rstrip() not in action_lines)
    found = {}
    conflicts = {} if intraday else None
    # The issue retains only the first offender per ticker. Repeated
    # sentences in the summary and the plan cannot add a finding.
    for sentence in dict.fromkeys(_sentences(text)):
        for ticker in held:
            if mentions_ticker(sentence, ticker) and is_reduce_directive(sentence, allow_conditional=True):
                found.setdefault(ticker, f'{ticker} 今日计划持有，正文却给了砍仓/减仓/止损指令')
        for ticker, (rule, days) in owed.items():
            if mentions_ticker(sentence, ticker) and (
                    _DENIED_STOP.search(sentence)
                    or (_STOP_AS_LEVEL.search(sentence)
                        and not _acknowledges_owed_stop(sentence, ticker))):
                found.setdefault(ticker, f'{ticker} 账本里{rule}已破 {days} 天未结，'
                                         '正文却说纪律/止损未触发或写成一条没破的价位')
        for ticker in exempt:
            if not mentions_ticker(sentence, ticker):
                continue
            if conflicts is not None and ticker not in conflicts and is_reduce_directive(sentence):
                conflicts[ticker] = (f'{ticker} 策略冲突：盘中判断建议了砍仓/减仓/止损'
                                     f'（原句：{sentence.strip()[:60]}）')
            if prose_claims.FORCED_DEBT_RULE['hard_stop'] in sentence and not _HARD_STOP_EXEMPT.search(sentence):
                found.setdefault(ticker, f'{ticker} 持仓策略不设硬止损，正文却按硬止损在说')
            elif not intraday and is_reduce_directive(sentence):
                found.setdefault(ticker, f'{ticker} 持仓策略不给减仓建议，正文却建议了砍仓/减仓/止损')
    issues = [conflicts[t] for t in policies if t in conflicts] if conflicts else []
    if found:
        issues.append(f'{PLAN_CONSISTENCY}：' + '；'.join(found[t] for t in sorted(found)))
    return issues


# The only length numbers in the system. One pair, shared by Mode 6 (open /
# midday / close reports) and Mode 7 (intraday) — they used to be two copies of
# the same 3000/3500, one here per market and one hardcoded in
# intraday_postflight, which is how they could drift apart unnoticed.
#
# The channel ceiling is measured after assembly. Prepare supplies the remaining
# room for rendered prose as an upper budget, with no minimum implied.
REPORT_CHAR_LIMITS = {'soft': 5_000, 'hard': 6_000}


def is_soft_char_limit(issue):
    return bool(re.fullmatch(r'(?:报告|判断段)长度 [0-9]+ 字 > [0-9]+ 软上限 \(warn\)', issue))


def is_hard_char_limit(issue):
    """The hard length ceiling above is critical; the soft one is not.

    Compound, so it cannot be a `critical_substrings` entry: both limit issues
    say `字 >` and `上限`, and only the soft one says `软上限`. Report and
    intraday pass it to `categorize_issues` as `extra_critical`.
    """
    return '字 >' in issue and '上限' in issue and '软上限' not in issue
