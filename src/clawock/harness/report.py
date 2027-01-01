"""The deterministic core of a market report: assemble, then judge.

Moved out of `scripts/harness/report_postflight.py` so it can run from the
installed package with no repository checkout. This is the part `clawock report`
executes directly — it does not shell out to the harness script, because a CLI
that re-invokes the same scripts would be a rename, not independence.

Pure functions over a context dict and the model's prose: no I/O, no git, no
delivery, no workspace paths. The postflight script re-exports them, so its own
twenty-odd regression tests keep exercising exactly this code.
"""
from __future__ import annotations

import re

from clawock import prose_claims, research_records
from clawock.prose_validation import (
    HARD_DEFECT,
    check_universal_hard_defects,
    has_han_narrative,
)
from clawock.harness.validation import (
    FORBIDDEN_PHRASES,
    PLAN_CONSISTENCY,
    REPORT_CHAR_LIMITS as CHAR_LIMITS,
    categorize_issues,
    check_identifier_leak,
    check_numeric_claims,
    with_compute_receipts,
    check_pipeline_self_reference,
    check_plan_consistency,
    has_section_marker,
    is_hard_char_limit,
    section_body,
    mentions_ticker,
    validate_forbidden_phrases,
)

REQUIRED_SECTIONS = ['▎情绪面', '▎技术面', '▎操作建议']
_SECTION_SOURCES = {
    '▎技术面': ('quote_coverage', 'signal_count', 'index_direction', 'holdings', 'peer_scan'),
    '▎操作建议': ('plan_context',),
    '▎风险提示': ('risk_debts', 'risk_followups', 'session_review'),
}
_COVERAGE_ISSUE = '正文覆盖不足'
_ANOMALY_ISSUE = '异动归因漏写'
_NEWS_ISSUE = '逐票资讯漏引'

_URL_RE = re.compile(r'https?://[^\s<>()，。！？；：（）「」《》]+', re.IGNORECASE)
_QUOTED_CITE_RE = re.compile(r'《[^》\n]*》(?:[ \t]*（[^）\n]*）)?')
# Explicit confidence float (`信心 0.55` / `置信度为0.55`): unambiguous in report
# prose because writer-brief renders confidence as Chinese band + percentage
# (`信心中等（55%）`) and evidence.build_catalog excludes raw confidence floats.
# The older 50-word negative-allowlist bare-trailing-float regex was retired
# after empirical replay proved false positives on normal trading metrics
# (`胜率 0.48`, `命中率是 0.61`, `整体胜率 0.22`).
_BARE_CONFIDENCE_RE = re.compile(r'(?:置信度?|信心)\s*(?:为|是|:|：)?\s*0\.\d+(?!\s*[%％\d.])')
_HK_5DIGIT_RE = re.compile(r'(?<![A-Za-z0-9.])(0\d{4})(?![A-Za-z0-9.])')
_US_TOKEN_RE = re.compile(r'(?<![A-Za-z0-9])([A-Z]{3,5})(?![A-Za-z0-9])')
# Garbled ticker-as-time-window phrasing when a model puts {{anomalies.i.ticker}}
# right after "近" ("近 00100 暂无新公告" / "近 CRCL 报价为").
_GARBLED_NEAR_TICKER_RE = re.compile(
    r'近\s*(0\d{4}|[A-Z]{3,5})\s*(?:暂无|无新|未见|相关|公告|的观察|报价)'
)
_COMMON_ACRONYMS = frozenset({
    'ETF', 'HBM', 'HKD', 'USD', 'HKT', 'CPI', 'FOMC', 'FED', 'GDP', 'PMI', 'PCE',
    'RSI', 'ATR', 'SEC', 'API', 'LLM', 'GPU', 'CPU', 'RAM', 'URL', 'IPO', 'EPS',
    'NAV', 'AUM', 'YTD', 'QOQ', 'YOY', 'MOM', 'TTM', 'ROE', 'ROA', 'FCF', 'WACC',
    'DCF', 'VIX', 'SPX', 'NDX', 'DJI', 'HSI', 'SPY', 'QQQ', 'IWM', 'TLT', 'GLD',
    'SLV', 'BTC', 'ETH', 'CNY', 'RMB', 'EUR', 'JPY', 'GBP', 'UTC', 'EDT', 'EST',
    'PST', 'CST', 'PDT', 'HKEX', 'NYSE', 'OTM', 'ITM', 'ATM', 'DTE', 'EMA', 'SMA',
    'MACD', 'BOLL', 'KDJ', 'VWAP', 'TWAP', 'STOP', 'WARN', 'PASS', 'FAIL', 'HOLD',
    'BUY', 'SELL', 'TRIM', 'CUT', 'ADD', 'WAIT', 'NONE', 'NULL', 'TRUE', 'FALSE',
    'MAX', 'MIN', 'AVG', 'STD', 'PCT', 'BPS', 'TBD', 'TODO', 'SKHY', 'HBM4E',
    'HSCEI', 'HIBOR', 'SOFR', 'LIBOR', 'REFS',
})


def _damerau_distance(a: str, b: str) -> int:
    la, lb = len(a), len(b)
    dp = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        dp[i][0] = i
    for j in range(lb + 1):
        dp[0][j] = j
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            best = min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                best = min(best, dp[i - 2][j - 2] + 1)
            dp[i][j] = best
    return dp[la][lb]


def _grounded_codes(ctx: dict) -> tuple[set[str], set[str]]:
    """Collect (all_grounded_codes, active_holding_codes) from `ctx`."""
    grounded: set[str] = set()
    holdings: set[str] = set()

    def _add(code, *, is_holding: bool = False):
        if isinstance(code, str) and code.strip():
            clean = code.strip()
            grounded.add(clean)
            if is_holding:
                holdings.add(clean)

    for ticker, row in (ctx.get('holdings') or {}).items():
        _add(ticker, is_holding=True)
        if isinstance(row, dict):
            _add(row.get('ticker'), is_holding=True)
    for row in ctx.get('full_holdings') or []:
        if isinstance(row, dict):
            _add(row.get('ticker'), is_holding=True)
    for row in ctx.get('anomalies') or []:
        if isinstance(row, dict):
            _add(row.get('ticker'), is_holding=True)
    for ticker, row in (ctx.get('peer_scan') or {}).items():
        _add(ticker)
        if isinstance(row, dict):
            for key in ('top_3', 'peers'):
                for item in row.get(key) or []:
                    if isinstance(item, dict):
                        _add(item.get('ticker'))
            if isinstance(row.get('self'), dict):
                _add(row['self'].get('ticker'))
            for m in _HK_5DIGIT_RE.findall(str(row.get('divergence_signal') or '')):
                grounded.add(m)
    plan = ctx.get('plan_context') or {}
    if isinstance(plan, dict):
        for row in plan.get('open') or []:
            if isinstance(row, dict):
                _add(row.get('ticker'))
    for row in ctx.get('plan_triggers') or []:
        if isinstance(row, dict):
            _add(row.get('ticker'))
    for row in ctx.get('risk_debts') or []:
        if isinstance(row, dict):
            _add(row.get('ticker'))
            for target in row.get('targets') or []:
                _add(target)
    followups = ctx.get('risk_followups') or {}
    if isinstance(followups, dict):
        for row in followups.get('rows') or []:
            if isinstance(row, dict):
                _add(row.get('ticker'))
    for mapping_key in ('holding_policies', 'mover_thesis', 'trigger_prices'):
        mapping = ctx.get(mapping_key) or {}
        if isinstance(mapping, dict):
            for ticker in mapping:
                _add(ticker)
    mover_tickers = (ctx.get('mover_news') or {}).get('tickers') or {}
    if isinstance(mover_tickers, dict):
        for ticker in mover_tickers:
            _add(ticker)
    summary = (ctx.get('live_information') or {}).get('summary') or {}
    if isinstance(summary, dict):
        for ticker, rows in summary.items():
            _add(ticker)
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict):
                        blob = f"{row.get('title') or ''} {row.get('cite') or ''}"
                        for m in _HK_5DIGIT_RE.findall(blob):
                            grounded.add(m)
                        for m in _US_TOKEN_RE.findall(blob):
                            grounded.add(m)
    research = ctx.get('research') or {}
    if isinstance(research, dict):
        for row in research.values():
            if isinstance(row, dict):
                blob = str(row.get('title') or row.get('claim') or '')
                for m in _HK_5DIGIT_RE.findall(blob):
                    grounded.add(m)
                for m in _US_TOKEN_RE.findall(blob):
                    grounded.add(m)
    raw_block = str(ctx.get('raw_wechat_block') or '')
    for m in _HK_5DIGIT_RE.findall(raw_block):
        grounded.add(m)
    for m in _US_TOKEN_RE.findall(raw_block):
        grounded.add(m)
    return grounded, holdings


def check_prose_hard_defects(text: str, ctx: dict) -> list[str]:
    """Catch unambiguous prose defects that stay critical in BOTH strict and narrative mode.

    Context-free universal defects (opaque internal IDs, missing day units on
    overdue counts, verbatim duplicate citations in one paragraph) are shared
    with intraday and brief via `prose_validation.check_universal_hard_defects`.
    Report-specific checks add explicit confidence floats, context-grounded
    stock-code typo detection, and cited research tape-conflict checks.
    """
    if not isinstance(text, str) or not text.strip():
        return []
    issues: list[str] = list(check_universal_hard_defects(text, label='散文', structured=prose_claims.typed(ctx)))
    if prose_claims.typed(ctx):
        return issues
    no_url = _URL_RE.sub(' ', text)
    plain = _QUOTED_CITE_RE.sub(' ', no_url)

    # 1. Explicit bare confidence floats (e.g. 置信 0.55 / 信心为0.55)
    bad_floats = list(dict.fromkeys(m.group(0).strip() for m in _BARE_CONFIDENCE_RE.finditer(plain)))
    if bad_floats:
        issues.append(
            f'{HARD_DEFECT}：出现无单位信心浮点（{"、".join(bad_floats[:4])}）—— 改写成百分比或中文信心表述'
        )

    # 1b. Garbled ticker placed after "近" (e.g. "近 00100 暂无新公告")
    grounded, holdings = _grounded_codes(ctx or {})
    garbled_near = [
        m.group(0).strip() for m in _GARBLED_NEAR_TICKER_RE.finditer(plain)
        if m.group(1) in holdings
    ]
    if garbled_near:
        issues.append(
            f'{HARD_DEFECT}：股票代码误置于「近」字后形成语病（{"、".join(list(dict.fromkeys(garbled_near))[:4])}）—— 改写为「<代码> 近 240 分钟暂无新公告」'
        )

    # 2. Stock code typos / ungrounded 5-digit HK codes
    bad_codes: list[str] = []
    hk_holdings = sorted(h for h in holdings if _HK_5DIGIT_RE.fullmatch(h))
    if hk_holdings:
        for code in dict.fromkeys(_HK_5DIGIT_RE.findall(plain)):
            if code in grounded:
                continue
            close = [
                h for h in hk_holdings
                if _damerau_distance(code, h) <= 2 or sorted(code) == sorted(h)
            ]
            if close:
                best = min(close, key=lambda h: (_damerau_distance(code, h), h))
                bad_codes.append(f'{code}（疑似 {best} 笔误）')
            else:
                bad_codes.append(f'{code}（本代无此标的）')
    us_holdings = sorted(
        h for h in holdings if h.isascii() and h.isalpha() and 3 <= len(h) <= 5
    )
    if us_holdings:
        for tok in dict.fromkeys(_US_TOKEN_RE.findall(plain)):
            if tok in grounded or tok in _COMMON_ACRONYMS:
                continue
            close = [
                h for h in us_holdings
                if len(tok) == len(h) and _damerau_distance(tok, h) == 1
            ]
            if close:
                bad_codes.append(f'{tok}（疑似 {close[0]} 笔误）')
    if bad_codes:
        issues.append(
            f'{HARD_DEFECT}：疑似股票代码错误（{"、".join(bad_codes[:4])}）—— 核对本代持仓与同业代码'
        )

    # 3. Cited research records that conflict with today's audited tape or date
    research = (ctx or {}).get('research') or {}
    if isinstance(research, dict):
        bad_research: list[str] = []
        norm_text = ' '.join(text.split()).replace('|', '｜')
        for key, row in research.items():
            if not isinstance(row, dict):
                continue
            title = ' '.join(str(row.get('title') or row.get('claim') or '').split()).replace('|', '｜')
            if not title or title[:30] not in norm_text:
                continue
            conflicts = research_records.record_conflicts(key, row, ctx)
            if conflicts:
                bad_research.append(f'{key}（{conflicts[0]}）')
        if bad_research:
            issues.append(
                f'{HARD_DEFECT}：引用了错日或与当日盘面冲突的研究记录（{"；".join(bad_research[:3])}）—— 删除该条研究引用'
            )

    return issues

def _unusable_context(ctx):
    """Reason string if the context can't back a report, else None.

    preflight writes blockless sentinels (status preflight_failed / market_closed)
    that carry none of the deterministic fields postflight assembles from. Anything
    but a 'ok' status with a nonempty raw block + title + commit_msg + context_id
    is not a report context.
    """
    if ctx.get('status') != 'ok':
        return f'context status={ctx.get("status")!r}（preflight 未产出可用数据），跳过投递+commit'
    missing = [k for k in ('raw_wechat_block', 'title', 'commit_msg', 'context_id')
               if not (ctx.get(k) or '').strip()]
    if missing:
        return f'context 缺字段 {missing}，跳过投递+commit'
    return None


def assemble_message(ctx, prose, *, suppressed_claim_lines=None):
    """Build the delivered report from harness-owned data + model-owned prose.

    The 2026-07-24 incident happened because the deterministic data block made a
    round trip through the LLM: preflight put it in the context, the payload
    ordered the model to copy it verbatim, and validate() checked the copy. A
    model that read the wrong context therefore published wrong numbers, and the
    verbatim check could only notice *after* the send.

    Prepending it here removes the round trip: the numbers in the delivered
    message come from the context file at send time, so they cannot be stale,
    paraphrased, or table-mangled — no instruction and no validation rule needed.
    """
    # kcn 2026-10-19: the same sectioned card as the intraday check-in
    # (chat_card) — open orders and broken stops first, then the table,
    # signals, news one line per ticker, and the prose under bold labels.
    from clawock.harness.chat_card import render_report
    from clawock.decision.plans import plan_holds
    review = ctx.get('risk_followups')
    legacy_debts = not (isinstance(review, dict) and 'notices' in review)
    raw_debts = None if ctx.get('risk_debts_error') else ctx.get('risk_debts')
    return render_report(ctx.get('title', '').strip(),
                         (ctx.get('raw_wechat_block') or '').strip(), prose,
                         held=plan_holds(ctx.get('plan_context')),
                         debts=(ctx.get('risk_debts') or ()) if legacy_debts else (),
                         debts_error=ctx.get('risk_debts_error') if legacy_debts else None,
                         session_review=ctx.get('session_review'),
                         risk_followups=review,
                         plan_context=ctx.get('plan_context'),
                         holding_policies=None if ctx.get('holding_policies_error') else ctx.get('holding_policies'),
                         risk_debts=raw_debts,
                         strategy_conflicts=ctx.get('strategy_conflicts'),
                         suppressed_claim_lines=suppressed_claim_lines,
                         account_summary=ctx.get('account_summary'),
                         index_strip=ctx.get('index_strip'),
                         holdings_table=ctx.get('holdings_table'),
                         signals=ctx.get('analyzer_signals'),
                         news=ctx.get('analyzer_news'),
                         holdings=ctx.get('holdings'),
                         full_holdings=ctx.get('full_holdings'),
                         anomalies=ctx.get('anomalies'),
                         extra_lines=ctx.get('extra_lines'))


def fallback_block(ctx):
    """Keep the analyzer first line used by receipts; include deterministic reviews."""
    from clawock.harness.chat_card import review_sections
    block = (ctx.get('raw_wechat_block') or '').strip()
    if ctx.get('title') and block:
        return assemble_message(ctx, '')
    risk_debts = None if ctx.get('risk_debts_error') else ctx.get('risk_debts')
    extra = review_sections(ctx.get('session_review'), ctx.get('risk_followups'), risk_debts=risk_debts)
    return block + ('\n' + '\n'.join(extra) if extra else '')


def validate(body, ctx, model_text, *, narrative=False, action_lines=()):
    """Validate the delivered message.

    `body` is what gets sent; `model_text` is the part the MODEL wrote — the prose
    alone. The content rules — sections, risk section, anomaly mention, forbidden
    phrases — MUST run against model_text, never body: assemble_message has already
    prepended the raw data block, and that block itself contains the anomaly tickers
    and (potentially) section-looking tokens, so checking body would let prose that
    mentions none of the movers pass because the table does. Only the length limit
    is a property of the assembled body. (2026-07-24 review.)
    """
    issues = []
    checked = model_text

    # 1. 必有三段标记（模型文本）
    # 标记须自成一行开头，句中点名不算（#2049）
    for sec in REQUIRED_SECTIONS:
        if not has_section_marker(checked, sec):
            issues.append(f'缺段标记 "{sec}"')

    # 2. 风险提示段（若 preflight 标了 needs；模型文本）
    if ctx.get('needs_risk_section') and not has_section_marker(checked, '▎风险提示'):
        issues.append('preflight 标 needs_risk_section=true 但未见 "▎风险提示" 段')

    # 3. 长度 —— 按投递全文 (per-market)
    n_chars = len(body)
    soft, hard = CHAR_LIMITS['soft'], CHAR_LIMITS['hard']
    if n_chars > hard:
        issues.append(f'报告长度 {n_chars} 字 > {hard} 上限')
    elif n_chars > soft:
        issues.append(f'报告长度 {n_chars} 字 > {soft} 软上限 (warn)')

    # The generated data block already names movers. Each belongs in the
    # sentiment narrative, where the reader can see what explains the move.
    if not narrative:
        sentiment = section_body(checked, '▎情绪面')
        missing = [row['ticker'] for row in (ctx.get('anomalies') or [])
                   if not mentions_ticker(sentiment, row['ticker'])]
        if missing:
            issues.append(f'{_ANOMALY_ISSUE}（情绪面）：{"、".join(missing)}')

    if prose_claims.enabled(ctx) and not narrative:
        sections = [*REQUIRED_SECTIONS, '▎风险提示'] if ctx.get('needs_risk_section') else REQUIRED_SECTIONS
        for section in sections:
            prose = section_body(checked, section)
            if has_section_marker(checked, section) and not has_han_narrative(prose, structured=prose_claims.typed(ctx)):
                issues.append(f'{_COVERAGE_ISSUE}：{section}')
        for extra in ('▎异动归因', '▎证据'):
            if has_section_marker(checked, extra):
                issues.append(f'{_COVERAGE_ISSUE}：把 {extra} 写入对应段落')

    # 5. 敷衍 phrases（模型文本）
    if not prose_claims.typed(ctx):
        issues.extend(validate_forbidden_phrases(checked, FORBIDDEN_PHRASES))

    # 6. Reconcile explicit numeric fields. Legacy prose also gets a provenance advisory.
    # Narrative mode treats the generated card as the source of record and lets
    # the prose describe the tape in its own words; it does not reconcile digits.
    if not narrative:
        issues.extend(check_numeric_claims(checked, ctx))

    # 7. 管线术语（模型文本）—— advisory，见 check_pipeline_self_reference
    issues.extend(check_pipeline_self_reference(checked))

    # 8. 字段名/枚举值（模型文本）—— escalating，与盘中（#1870）和简报同一把闸。
    # 词表点不到每个 key：2026-09-29 港股开盘/午盘/收盘三份报告都把
    # `hold_and_watch` 原样发进了微信，postflight 印 pass（#2146）。
    issues.extend(check_identifier_leak(checked, label='散文'))

    # 9. 正文与今日计划、风控账本、持仓策略说反话（模型文本）—— escalating，
    # 一条聚合，见 check_plan_consistency（2026-10-26 港股收盘 / 美股开盘）。
    issues.extend(check_plan_consistency(checked, ctx, action_lines=action_lines))

    # 10. 硬伤闸（裸内部 ID / 无单位裸浮点尾缀 / 明显错误的股票代码 / 逾期缺单位 /
    # 同段重复引用 / 错日或冲突研究引用）—— 无论 strict 还是 narrative 模式一律拦，
    # 触发一次 revise（不属于 #4291 放宽的语义闸）。
    issues.extend(check_prose_hard_defects(checked, ctx))

    return issues


def live_news_references(ctx):
    """Exact report pointers for current per-holding news, preferring filings."""
    references = {}
    for ticker, rows in ((ctx.get('live_information') or {}).get('summary') or {}).items():
        # Same-day filings with incomplete clock precision have stale=None.
        # Retain them without treating them as intraday news.
        current = []
        for i, row in enumerate(rows):
            if not (row.get('stale') is False
                    or (row.get('stale') is None and row.get('filed_date'))):
                continue
            try:
                prose_claims.citation(row, market=ctx.get('market'))
            except ValueError:
                # A row that cannot be cited cannot be a mandatory reference.
                continue
            current.append(i)
        primary = [i for i in current if rows[i].get('grade') == 'primary']
        if current:
            escaped = ticker.replace('~', '~0').replace('/', '~1')
            references[ticker] = [f'/ctx/live_information/summary/{escaped}/{i}'
                                  for i in (primary or current)]
    return references


def _live_news_item_key(ctx, pointer: str) -> str:
    """Identity key (URL or title) for a `/ctx/live_information/summary/<t>/<i>` pointer."""
    parts = pointer.removeprefix('/ctx/').split('/')
    node = ctx
    for part in parts:
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return ''
    if not isinstance(node, dict):
        return ''
    url = str(node.get('url') or '').strip()
    if url:
        return f'url:{url}'
    title = str(node.get('title') or node.get('cite') or '').strip()
    return f'title:{title}' if title else ''


def _live_news_coverage(refs, ctx):
    cited_keys = {
        key
        for ref in refs
        if isinstance(ref, str) and ref.startswith('/ctx/live_information/summary/') and ref.endswith('|cite')
        for key in (_live_news_item_key(ctx, ref[:-5]),)
        if key
    }
    missing = []
    for ticker, paths in live_news_references(ctx).items():
        if any(path + '|cite' in refs for path in paths):
            continue
        if any(_live_news_item_key(ctx, path) in cited_keys for path in paths):
            continue
        missing.append(ticker)
    return [f'{_NEWS_ISSUE}（情绪面）：{"、".join(missing)}'] if missing else []


def section_reference_requirements(ctx):
    """Sections that must carry a same-generation reference, and the roots that count.

    One owner for the draft-side obligation: `_reference_coverage` judges a draft
    with it, and the writer brief states it to the writer before the draft exists.
    Sections whose first root is absent from the context carry no obligation
    (older generations and narrow CLI fixtures), and the risk section only
    applies when this slot asks for it.
    """
    requirements = {}
    for section, fields in _SECTION_SOURCES.items():
        if section == '▎风险提示' and not ctx.get('needs_risk_section'):
            continue
        if fields[0] not in ctx:
            continue
        requirements[section] = fields
    return requirements


def _reference_coverage(draft, rendered, ctx, renderer):
    sentiment = prose_claims.resolved_in(section_body(draft, '▎情绪面'), renderer)
    issues = _live_news_coverage(sentiment, ctx)
    if any(row.get('top_3') for row in (ctx.get('peer_scan') or {}).values()) and not any(
            token.startswith('/ctx/peer_scan/') and ('/top_3/' in token or '/top_3|snapshot.' in token)
            for token in sentiment):
        issues.append(f'{_COVERAGE_ISSUE}：▎情绪面需要本代 peer_scan 板块全景引用')
    for section in (*REQUIRED_SECTIONS, '▎风险提示'):
        if (has_han_narrative(section_body(rendered, section), structured=prose_claims.typed(ctx))
                and not has_han_narrative(section_body(draft, section), structured=prose_claims.typed(ctx))):
            issues.append(f'{_COVERAGE_ISSUE}：{section} 需有自己的判断')
    # Successful ticker refs bind the visible subject to its same-generation row.
    movers = [row['ticker'] for i, row in enumerate(ctx.get('anomalies') or [])
              if f'/ctx/anomalies/{i}/ticker' not in sentiment
              and f"/ctx/holdings/{row['ticker']}/ticker" not in sentiment]
    if movers:
        issues.append(f'{_ANOMALY_ISSUE}（情绪面缺异动标的引用）：{"、".join(movers)}')
    for section, fields in section_reference_requirements(ctx).items():
        # Generations preceding this contract and narrow CLI fixtures may lack
        # these roots; the helper already filtered those out.
        required = fields[0]
        rendered = prose_claims.resolved_in(section_body(draft, section), renderer)
        roots = {token.split('|', 1)[0].split('/')[2] for token in rendered
                 if token.startswith('/ctx/')}
        if not roots.intersection(fields):
            issues.append(f'{_COVERAGE_ISSUE}：{section} 需要本代 {required} 的引用或确认')
    return issues


def prepare_report(ctx, draft, workspace, *, validator=validate, narrative=False):
    """Resolve authored references before assembling and checking the reader text."""
    ctx = with_compute_receipts(ctx, workspace)
    issues, action_lines, suppressed_claim_lines = [], (), None
    if prose_claims.enabled(ctx):
        from clawock.decision.plans import plan_holds

        renderer = prose_claims.ClaimRenderer(
            ctx, receipts=ctx.get('compute_receipts', ()),
            plan_holds=plan_holds(ctx.get('plan_context')))
        authored = draft
        draft = renderer.render(authored, '报告', narrative=narrative, report_labels=True)
        action_lines = renderer.action_lines
        suppressed_claim_lines = renderer.section_claim_lines
        coverage = [] if narrative else _reference_coverage(authored, draft, ctx, renderer)
        issues = [*renderer.issues, *renderer.advisories, *coverage]
    body = assemble_message(ctx, draft, suppressed_claim_lines=suppressed_claim_lines)
    options = dict(narrative=narrative, action_lines=action_lines) if narrative or action_lines else {}
    checked = validator(body, ctx, draft, **options)
    return body, [*issues, *checked]


CRITICAL_KEYWORDS = [
    '缺段标记', '敷衍词', 'needs_risk_section=true', prose_claims.ISSUE,
    PLAN_CONSISTENCY, HARD_DEFECT, '仓位支配度不符', _COVERAGE_ISSUE, _ANOMALY_ISSUE, _NEWS_ISSUE,
]


def categorize(issues):
    return categorize_issues(
        issues, CRITICAL_KEYWORDS, warn_max=3, extra_critical=is_hard_char_limit,
    )
