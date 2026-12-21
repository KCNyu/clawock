"""Executable report presentation linter (AST guards + rendered card contracts).

Encodes the cron report & intraday card presentation invariants so regressions
fail in CI instead of slipping into WeChat/Telegram delivery:

1. `no-semantic-text-matching` — AST scan over the report rendering pipeline
   banning unregistered `re.*` regexes and Chinese semantic keyword matching
   (`硬止损`/`计划`/`条件为`/`执行状态`/`已挂账`/`转高低质` etc.). Every
   permitted pattern must carry an explicit whitelist reason; pre-existing
   legacy debt is tracked separately with migration TODOs and cannot grow.
2. `preserve-markdown-tables` — Static guard against table-flattening helpers
   (such as the removed `wechat_market_rows`) plus rendered assertions that
   summary, holdings, signals, and intraday observation tables remain valid
   Markdown tables on both WeChat and Telegram.
3. `no-internal-leak` — Rejects internal validation diagnostics, tracebacks,
   unresolved claim tokens, internal error codes, and leaked internal IDs in
   reader-facing text; degraded cards must emit `chat_card.MISSING_VIEW`.
4. `fixed-section-order` — Enforces exactly one `**我的看法**` section per
   cron report/card and canonical section ordering per slot profile, with
   source-health warnings isolated in the trailing blockquote footer.
5. `structured-action-risk-table` — Enforces one-row-per-ticker structure in
   `**操作建议与风险提示**` with no leaked raw plan/risk claim rows below it.
6. `dual-market-intraday-parity` — Enforces the unified 4-column observation
   table (`代码 | 变化/风险 | 前高/距% | z`) across HK and US intraday cards
   with zero stray signal or soft-change bullets outside the table.
7. `no-orphan-numbers-or-duplicates` — Rejects standalone number-only lines,
   duplicate lines within a section, and same-fact duplication inside vs
   outside tables (holding quotes, risk-review notices, plan/risk claim echoes).
8. Golden regression verification — Replays committed offline report/intraday
   fixtures through the linter and snapshot checks (invoked by `clawock
   lint-reports` and `tests/test_report_lint_rules.py`).
"""
from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sys

from clawock.harness import chat_card

# ── Data types ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class LintFinding:
    rule: str
    message: str
    location: str = ''

    def format(self) -> str:
        loc = f' [{self.location}]' if self.location else ''
        return f'[{self.rule}]{loc} {self.message}'


@dataclass(frozen=True)
class WhitelistEntry:
    category: str
    reason: str


@dataclass(frozen=True)
class DebtEntry:
    quarantined: bool
    reason: str
    todo: str


# ── Rule 1: AST scan scope, banned semantic keywords, whitelist & debt ───────

# Explicit files belonging to the report/card rendering & authoring chain.
RENDER_PIPELINE_FILES: tuple[str, ...] = (
    'src/clawock/harness/chat_card.py',
    'src/clawock/harness/report.py',
    'src/clawock/harness/intraday_postflight.py',
    'src/clawock/harness/brief_render.py',
    'src/clawock/harness/brief_card.py',
    'src/clawock/market_data/analysis_text.py',
)
RENDER_PIPELINE_DIRS: tuple[str, ...] = (
    'src/clawock/reporting',
)

# Files checked by Rule 2 static guard so table-flattening never returns.
TABLE_GUARD_FILES: tuple[str, ...] = (
    'src/clawock/harness/_watchdog_common.py',
    'src/clawock/harness/chat_card.py',
    'src/clawock/harness/intraday_postflight.py',
    'src/clawock/harness/report_postflight.py',
    'src/clawock/harness/brief_postflight.py',
    'src/clawock/harness/report.py',
    'src/clawock/harness/brief_render.py',
    'src/clawock/harness/brief_card.py',
)

_RE_FUNCS = frozenset({
    'compile', 'search', 'match', 'fullmatch', 'sub', 'subn',
    'findall', 'finditer', 'split',
})
_STR_METHODS = frozenset({'startswith', 'endswith', 'replace', 'find', 'index'})

# Chinese domain-semantic keywords that must NEVER be matched via regex or
# string membership in new rendering logic.
SEMANTIC_CJK_KEYWORDS: tuple[str, ...] = (
    '硬止损',
    '计划',
    '条件为',
    '执行状态',
    '已挂账',
    '转高低质',
    '追高低质',
    '尚未结案',
    '复查',
    '此前报过',
    '浮盈',
    '报价',
    '观察区间',
    '偏高位',
    '持有观察',
    '不提供减仓',
    '计划冲突',
    '持有（不下单）',
    '保留现金',
    '首入观察',
    '评级变为',
)

# Subset strictly prohibited from EVER appearing in SEMANTIC_REGEX_WHITELIST
# (prevents sneaking business-semantic parsing into the whitelist).
FORBIDDEN_WHITELIST_KEYWORDS: tuple[str, ...] = (
    '硬止损',
    '条件为',
    '执行状态',
    '已挂账',
    '转高低质',
    '追高低质',
    '尚未结案',
    '持有观察',
    '不提供减仓',
)

# Key tuple: (relative_path, enclosing_symbol, kind, ast_unparsed_pattern_or_expr)
AstKey = tuple[str, str, str, str]

SEMANTIC_REGEX_WHITELIST: dict[AstKey, WhitelistEntry] = {
    # ── market_data/analysis_text.py ──
    ('src/clawock/market_data/analysis_text.py', '_ASCII_WORD_CHAR', 're.compile', '"[A-Za-z0-9\']"'):
        WhitelistEntry('typography', 'clean_headline word-boundary character class to avoid mid-word ASCII truncation'),
    ('src/clawock/market_data/analysis_text.py', 'clean_headline.sep', 're.search', "'[\\\\s,;:(\\\\[/\\\\-—–][^ \\\\t\\\\r\\\\n,;:(\\\\[/\\\\-—–]*$'"):
        WhitelistEntry('typography', 'clean_headline word-boundary truncation before ellipsis'),

    # ── harness/chat_card.py (pure syntax/typography/markdown formatting) ──
    ('src/clawock/harness/chat_card.py', 'summary_lines.chunks', 're.split', "'\\\\s*\\\\|\\\\s*'"):
        WhitelistEntry('syntax', 'Split pipe-delimited summary cells'),
    ('src/clawock/harness/chat_card.py', 'summary_lines.risks', 're.split', "'\\\\s*\\\\|\\\\s*'"):
        WhitelistEntry('syntax', 'Split pipe-delimited risk-metric cells'),
    ('src/clawock/harness/chat_card.py', 'summary_lines.chunk', 're.sub', "'^✅\\\\s*'"):
        WhitelistEntry('typography', 'Strip leading checkmark glyph from realized P&L cell'),
    ('src/clawock/harness/chat_card.py', 'summary_lines.cell', 're.sub', "'(?:HK)?\\\\$'"):
        WhitelistEntry('typography', 'Strip currency prefix because header row names HKD/USD once'),
    ('src/clawock/harness/chat_card.py', 'section_rows', 're.sub', "'\\\\s*\\\\|\\\\s*'"):
        WhitelistEntry('typography', 'Replace ASCII pipe with fullwidth bar inside list items'),
    ('src/clawock/harness/chat_card.py', 'trigger_text.item', 're.sub', "'^([A-Z0-9]{2,6})(?=\\\\s)'"):
        WhitelistEntry('typography', 'Bold leading ticker token in next-trigger bullet'),
    ('src/clawock/harness/chat_card.py', 'trigger_text', 're.sub', "'(?<![A-Za-z0-9_.`+*-])(\\\\d+(?:,\\\\d{3})*(?:\\\\.\\\\d+)?)(?![A-Za-z0-9_.%`*])'"):
        WhitelistEntry('typography', 'Wrap bare trigger price numbers in inline-code backticks'),
    ('src/clawock/harness/chat_card.py', '_PROSE_LABEL', 're.compile', "'▎\\\\s*([^｜|：:\\\\s]+)[｜|：:\\\\s]*(.*)$'"):
        WhitelistEntry('syntax', 'Convert ▎ section marker into bold markdown heading line'),
    ('src/clawock/harness/chat_card.py', '_STRAY_ACK_SPACE', 're.compile', "'([。；，：！？])\\\\s+(?=[\\\\u4e00-\\\\u9fff])'"):
        WhitelistEntry('typography', 'Remove stray ASCII space after CJK punctuation left by empty ack token'),
    ('src/clawock/harness/chat_card.py', '_EMPTY_PARENS_CLEAN', 're.compile', "'（\\\\s*）|\\\\(\\\\s*\\\\)'"):
        WhitelistEntry('typography', 'Drop empty parentheses left after token cleanup'),
    ('src/clawock/harness/chat_card.py', '_DOUBLE_COLON_INHERITED', 're.compile', "'：\\\\s*([A-Z0-9]{2,6})\\\\s*的消息：(?=《)'"):
        WhitelistEntry('typography', 'Collapse duplicate colon typography around inherited-news citation'),
    ('src/clawock/harness/chat_card.py', '_clean_prose_line.cleaned', 're.sub', "'^(\\\\s*)(\\\\d+)\\\\)\\\\s*'"):
        WhitelistEntry('syntax', 'Normalize `1)` numbered list prefix to CommonMark `1. `'),
    ('src/clawock/harness/chat_card.py', '_clean_prose_line.body', 're.sub', "' {2,}'"):
        WhitelistEntry('typography', 'Collapse accidental repeated spaces inside prose line'),
    ('src/clawock/harness/chat_card.py', 'prose_markdown.heading_clean', 're.sub', "'^(?:#{1,6}\\\\s+|\\\\*\\\\*)'"):
        WhitelistEntry('syntax', 'Strip leading markdown heading/bold prefix before detecting ▎ marker'),
    ('src/clawock/harness/chat_card.py', 'prose_points', 're.match', "'\\\\d+[.)] '"):
        WhitelistEntry('syntax', 'Preserve existing numbered-list items without adding extra bullet'),
    ('src/clawock/harness/chat_card.py', 'prose_points.parts', 're.split', "'(?<=[。！？])(?=[^”’」』）】。！？])'"):
        WhitelistEntry('typography', 'Split long prose paragraphs at Chinese sentence-ending punctuation'),
    ('src/clawock/harness/chat_card.py', '_signal_detail', 're.fullmatch', "'[+-]\\\\d+\\\\.\\\\d{1,2}%'"):
        WhitelistEntry('syntax', 'Validate signed percentage string format before numeric tolerance compare'),
    ('src/clawock/harness/chat_card.py', 'render_report.title', 're.sub', "'\\\\b20\\\\d\\\\d-(\\\\d\\\\d)-(\\\\d\\\\d)\\\\b'"):
        WhitelistEntry('typography', 'Shorten ISO date YYYY-MM-DD to MM/DD in card title'),

    # ── harness/report.py (prose hard-defect validators on free-form LLM output) ──
    ('src/clawock/harness/report.py', '_URL_RE', 're.compile', "'https?://[^\\\\s<>()，。！？；：（）「」《》]+'"):
        WhitelistEntry('validator', 'Strip URLs before running prose typo/float validators'),
    ('src/clawock/harness/report.py', '_QUOTED_CITE_RE', 're.compile', "'《[^》\\\\n]*》(?:[ \\\\t]*（[^）\\\\n]*）)?'"):
        WhitelistEntry('validator', 'Strip quoted news citations before checking prose ticker typos'),
    ('src/clawock/harness/report.py', '_BARE_CONFIDENCE_RE', 're.compile', "'(?:置信度?|信心)\\\\s*(?:为|是|:|：)?\\\\s*0\\\\.\\\\d+(?!\\\\s*[%％\\\\d.])'"):
        WhitelistEntry('validator', 'HARD_DEFECT validator catching raw decimal confidence in free-form LLM prose (not rendering)'),
    ('src/clawock/harness/report.py', '_HK_5DIGIT_RE', 're.compile', "'(?<![A-Za-z0-9.])(0\\\\d{4})(?![A-Za-z0-9.])'"):
        WhitelistEntry('validator', 'Extract 5-digit HK ticker tokens for prose typo verification'),
    ('src/clawock/harness/report.py', '_US_TOKEN_RE', 're.compile', "'(?<![A-Za-z0-9])([A-Z]{3,5})(?![A-Za-z0-9])'"):
        WhitelistEntry('validator', 'Extract uppercase US ticker tokens for prose typo verification'),
    ('src/clawock/harness/report.py', '_GARBLED_NEAR_TICKER_RE', 're.compile', "'近\\\\s*(0\\\\d{4}|[A-Z]{3,5})\\\\s*(?:暂无|无新|未见|相关|公告|的观察|报价)'"):
        WhitelistEntry('validator', 'HARD_DEFECT validator catching garbled `近 <ticker>` LLM phrasing (not rendering)'),

    # ── harness/intraday_postflight.py (protocol marker & LLM prose validators) ──
    ('src/clawock/harness/intraday_postflight.py', 'QUIET_JUDGMENT', 're.compile', "'无实质性?变化|没(?:有)?(?:实质性?|新)?变化|无新变化|无变化|与上次一致|无新增(?:变化|异动)'"):
        WhitelistEntry('validator', 'Validate LLM prose explicitly acknowledges quiet slot when semantic_unchanged=True'),
    ('src/clawock/harness/intraday_postflight.py', '_NEXT_TRIGGER_LINE', 're.compile', "'^[ \\\\t]*(?:\\\\*\\\\*下一触发[ \\\\t]*[:：]\\\\*\\\\*[ \\\\t]*(\\\\S.*?)|\\\\*\\\\*下一触发[ \\\\t]*[:：][ \\\\t]*(\\\\S.*?)\\\\*\\\\*|下一触发[ \\\\t]*[:：][ \\\\t]*(\\\\S.*?))[ \\\\t]*$'"):
        WhitelistEntry('protocol', 'Extract contract §4 block-11 `下一触发：` line from LLM prose'),
    ('src/clawock/harness/intraday_postflight.py', '_NEXT_TRIGGER_ITEM', 're.compile', "'[；;]|\\\\s/\\\\s'"):
        WhitelistEntry('protocol', 'Split `下一触发：` line into individual trigger items'),
    ('src/clawock/harness/intraday_postflight.py', '_TRIGGER_NUMBER', 're.compile', "'(?<![A-Za-z0-9.])(\\\\d{1,3}(?:,\\\\d{3})+|\\\\d+)(\\\\.\\\\d+)?'"):
        WhitelistEntry('validator', 'Verify numeric trigger levels against grounded context prices'),
    ('src/clawock/harness/intraday_postflight.py', '_TABLE_TICKER', 're.compile', "'^\\\\|\\\\s*([A-Z0-9]{2,6})\\\\s*\\\\|'"):
        WhitelistEntry('syntax', 'Extract ticker column from markdown holdings table for trigger subject validation'),
    ('src/clawock/harness/intraday_postflight.py', 'split_next_trigger', 're.sub', "'\\\\n{3,}'"):
        WhitelistEntry('typography', 'Collapse excess blank lines left after extracting `下一触发：`'),
    ('src/clawock/harness/intraday_postflight.py', 'drop_next_trigger', 're.sub', "'\\\\n{3,}'"):
        WhitelistEntry('typography', 'Collapse excess blank lines left after dropping `下一触发：`'),
    ('src/clawock/harness/intraday_postflight.py', 'check_next_trigger.subject', 're.match', "re.escape(name) + '(?![A-Za-z0-9])'"):
        WhitelistEntry('validator', 'Match ticker/index name prefix on trigger item during validation'),
    ('src/clawock/harness/intraday_postflight.py', 'check_stale_citation.sentences', 're.split', "'[。；\\\\n]'"):
        WhitelistEntry('validator', 'Split LLM prose into sentences for stale pre-open citation check'),
    ('src/clawock/harness/intraday_postflight.py', 'check_stale_citation', 're.search', "'\\\\d{2}-\\\\d{2} \\\\d{2}:\\\\d{2} HKT 发布，盘中实时'"):
        WhitelistEntry('validator', 'Validate LLM prose does not mislabel pre-open article as real-time intraday news'),
    ('src/clawock/harness/intraday_postflight.py', 'check_stale_citation', 're.search', "'截至|旧闻|早盘前|开盘前'"):
        WhitelistEntry('validator', 'Validate LLM prose qualifies pre-open citation age when referencing it'),

    # ── harness/brief_render.py ──
    ('src/clawock/harness/brief_render.py', 'holdings_section.change', 're.fullmatch', "'\\\\d{4}-\\\\d{2}-\\\\d{2}'"):
        WhitelistEntry('syntax', 'Check ISO YYYY-MM-DD date label format in holdings section header'),
    ('src/clawock/harness/brief_render.py', '_CLAUSE_END', 're.compile', "'[;；。!！?？\\\\n]+|\\\\.(?=\\\\s|$)'"):
        WhitelistEntry('validator', 'Split prose clauses at punctuation for brief attribution guard'),
    ('src/clawock/harness/brief_render.py', '_CLAUSE_NOISE', 're.compile', '\'[\\\\s,，、:：()（）\\\'\\\\"“”‘’`·]+\''):
        WhitelistEntry('validator', 'Normalize clause punctuation for brief attribution guard'),
    ('src/clawock/harness/brief_render.py', '_PERCENT_FIGURE', 're.compile', "'[+\\\\-−]?(\\\\d+(?:\\\\.\\\\d+)?)\\\\s*%'"):
        WhitelistEntry('validator', 'Extract percentage figures in brief prose attribution guard'),
    ('src/clawock/harness/brief_render.py', '_ATTRIBUTION_CLAUSE', 're.compile', "'([,，;；。]+)'"):
        WhitelistEntry('validator', 'Split attribution clauses on punctuation'),
    ('src/clawock/harness/brief_render.py', '_INTERNAL_NAME', 're.compile', "'[\\\\w./-]+\\\\.(?:jsonl?|py|md|tmp|ya?ml|sh)\\\\b|(?<![\\\\w.])[a-z][a-z0-9_]*\\\\.[a-z_][a-z0-9_.]*'"):
        WhitelistEntry('anti_leak', 'Detect leaked internal filenames/module paths in rendered brief'),
    ('src/clawock/harness/brief_render.py', '_level_label', 're.fullmatch', "'ma(\\\\d+)'"):
        WhitelistEntry('syntax', 'Format structured technical level key `ma<N>` -> `MA<N>`'),
    ('src/clawock/harness/brief_render.py', '_level_label', 're.fullmatch', "'zscore(\\\\d+)'"):
        WhitelistEntry('syntax', 'Format structured technical level key `zscore<N>` -> `<N>日z值`'),
    ('src/clawock/harness/brief_render.py', '_level_label', 're.fullmatch', "'\\\\d+[dy]'"):
        WhitelistEntry('syntax', 'Format structured window token `<N>d`/`<N>y`'),
    ('src/clawock/harness/brief_render.py', '_leg_session_state.has_date', 're.fullmatch', "'\\\\d{4}-\\\\d{2}-\\\\d{2}'"):
        WhitelistEntry('syntax', 'Validate ISO session date string before formatting leg day label'),
    ('src/clawock/harness/brief_render.py', '_leg_session_state', 're.fullmatch', "'\\\\d{4}-\\\\d{2}-\\\\d{2}'"):
        WhitelistEntry('syntax', 'Validate ISO session date string for prior-session MM/DD label'),

    # ── reporting/* (token syntax, researcher JSON extraction, provider error classification) ──
    ('src/clawock/reporting/brief.py', '_research_matches_ticker.match', 're.match', "'([A-Za-z][A-Za-z0-9.-]+)[(（]' + re.escape(ticker) + '[)）]'"):
        WhitelistEntry('syntax', 'Match parenthesized ticker alias `NAME(TICKER)` in research index'),
    ('src/clawock/reporting/brief.py', '_research_matches_ticker', 're.match', "re.escape(match[1]) + '(?![A-Za-z0-9.-])'"):
        WhitelistEntry('syntax', 'Word-boundary match on extracted ticker alias'),
    ('src/clawock/reporting/evidence.py', 'PLACEHOLDER', 're.compile', "'\\\\{\\\\{([A-Za-z0-9_.\\\\-]+)\\\\}\\\\}'"):
        WhitelistEntry('protocol', 'Evidence binder `{{semantic_id}}` placeholder token syntax'),
    ('src/clawock/reporting/evidence.py', '_DUP_UNIT', 're.compile', "'(\\\\[\\\\[/ctx/[^\\\\]]+\\\\]\\\\])\\\\s*(?:股|%|倍|港元|个百分点)'"):
        WhitelistEntry('typography', 'Strip redundant trailing unit adjacent to unit-bearing claim token'),
    ('src/clawock/reporting/evidence.py', '_DUP_DAYS_UNIT', 're.compile', "'(\\\\[\\\\[/ctx/[^\\\\]]+/(?:days_open|overdue_days)\\\\]\\\\])\\\\s*天'"):
        WhitelistEntry('typography', 'Strip redundant trailing `天` unit adjacent to days claim token'),
    ('src/clawock/reporting/evidence.py', '_DUP_COUNT_UNIT', 're.compile', "'(\\\\[\\\\[/ctx/[^\\\\]]+/recurrence_count\\\\]\\\\])\\\\s*次'"):
        WhitelistEntry('typography', 'Strip redundant trailing `次` unit adjacent to recurrence_count token'),
    ('src/clawock/reporting/intraday.py', '_CITE_PATH', 're.compile', "'\\\\[\\\\[(/ctx/[^\\\\]|]+)/cite\\\\]\\\\]'"):
        WhitelistEntry('protocol', 'Claim token `/cite` path normalization syntax'),
    ('src/clawock/reporting/intraday.py', '_STATUS_PATH', 're.compile', "'\\\\[\\\\[(/ctx/[^\\\\]|]+/status)(?:\\\\|status)?\\\\]\\\\]'"):
        WhitelistEntry('protocol', 'Claim token `/status` path normalization syntax'),
    ('src/clawock/reporting/intraday.py', 'save', 're.subn', "f'(?<![A-Za-z0-9./]){re.escape(ticker)}(?![A-Za-z0-9.])'"):
        WhitelistEntry('protocol', 'Bind plain ticker mention to its `[[/ctx/...]]` claim token'),
    ('src/clawock/reporting/policy.py', '_NEWS_BULLET_WITH_TOKEN', 're.compile', "'^(\\\\s*-\\\\s*(?:\\\\[\\\\d+\\\\]\\\\s*)?(?:★\\\\s*优先外部催化\\\\s*)?)《[^》\\\\n]+》[^\\\\n]*?(\\\\s*→\\\\s*\\\\{\\\\{[A-Za-z0-9_.\\\\-]+\\\\}\\\\})\\\\s*$'"):
        WhitelistEntry('protocol', 'Match news bullet carrying `→ {{token}}` placeholder in policy sanitizer'),
    ('src/clawock/reporting/researchers/mcode.py', '_JSON_ARRAY', 're.compile', "'\\\\[.*\\\\]'"):
        WhitelistEntry('protocol', 'Extract JSON array payload from researcher CLI response'),
    ('src/clawock/reporting/researchers/mcode.py', '_payload.text', 're.sub', "'^```[a-z]*\\\\s*|\\\\s*```$'"):
        WhitelistEntry('syntax', 'Strip markdown code fence wrapping researcher JSON payload'),
    ('src/clawock/reporting/writers/contract.py', '_REFS_LINE', 're.compile', "'(?m)^\\\\s*REFS\\\\s*[:：]\\\\s*(.+)$'"):
        WhitelistEntry('protocol', 'Extract trailing `REFS:` token line from single-shot writer output'),
    ('src/clawock/reporting/writers/contract.py', '_SENSITIVE_INPUT_RE', 're.compile', "'input\\\\s+new_sensitive|\\\\(1026\\\\)|new_sensitive\\\\s*\\\\(1026\\\\)'"):
        WhitelistEntry('provider_error', 'Classify upstream provider 1026 input-moderation error'),
    ('src/clawock/reporting/writers/contract.py', '_SENSITIVE_OUTPUT_RE', 're.compile', "'output\\\\s+new_sensitive|\\\\(1027\\\\)|new_sensitive\\\\s*\\\\(1027\\\\)'"):
        WhitelistEntry('provider_error', 'Classify upstream provider 1027 output-moderation error'),
    ('src/clawock/reporting/writers/contract.py', '_SENSITIVE_GENERIC_RE', 're.compile', "'new_sensitive|\\\\(102[67]\\\\)'"):
        WhitelistEntry('provider_error', 'Classify upstream provider moderation error'),
    ('src/clawock/reporting/writers/contract.py', '_RATE_LIMIT_RE', 're.compile', "'\\\\b429\\\\b|rate[_\\\\s-]?limit|too many requests|quota|overloaded'"):
        WhitelistEntry('provider_error', 'Classify upstream provider HTTP 429 / rate-limit error'),
    ('src/clawock/reporting/writers/contract.py', '_TIMEOUT_RE', 're.compile', "'timed?\\\\s*out|deadline exceeded|timeout'"):
        WhitelistEntry('provider_error', 'Classify upstream provider timeout error'),
    ('src/clawock/reporting/writers/contract.py', '_CONFIG_RE', 're.compile', '"not available for|not in this session\'s model list|not installed|needs --openclaw-agent|unknown report writer|invalid model"'):
        WhitelistEntry('provider_error', 'Classify writer CLI configuration error'),
    ('src/clawock/reporting/writers/contract.py', '_UPSTREAM_SENTINEL_RE', 're.compile', '"^(?:LLM request failed\\\\.?|Request failed\\\\.?|⚠️\\\\s*Agent couldn\'t generate a response\\\\..*|Error:\\\\s*(?:LLM|upstream|provider).*)$"'):
        WhitelistEntry('provider_error', 'Detect upstream provider error sentinel so it never ships as prose'),
    ('src/clawock/reporting/writers/contract.py', 'normalize_single_shot_output', 're.split', "'[,\\\\s，；;]+'"):
        WhitelistEntry('syntax', 'Split `REFS:` token list on punctuation/whitespace'),
}

# Pre-existing text-parsing debt in `chat_card.py`: tracked explicitly so it
# can ONLY shrink, never grow, and every item carries a concrete migration TODO.
LEGACY_DEBT_REGISTRY: dict[AstKey, DebtEntry] = {
    # ── Quarantined _legacy_* fallbacks (never run on primary structured path) ──
    ('src/clawock/harness/chat_card.py', '_LEGACY_PLAN_ORDER', 're.compile', "'(?:(硬止损已触发)，)?计划([^，]+)，条件为([^，]+)，执行状态(.+)'"):
        DebtEntry(True, 'Quarantined fallback for historical callers lacking structured plan_context',
                  'TODO(report-lint): delete once all legacy callers/tests pass structured plan_context'),
    ('src/clawock/harness/chat_card.py', '_LEGACY_HOLD_PLANS', 'legacy_const', "frozenset({'今日计划持有观察', '今日保留现金，观察不下单', '按策略不提供减仓建议'})"):
        DebtEntry(True, 'Quarantined fallback hold-plan phrases when structured plan_context is absent',
                  'TODO(report-lint): delete alongside _LEGACY_PLAN_ORDER'),
    ('src/clawock/harness/chat_card.py', '_LEGACY_RISK_RECORD', 're.compile', "'([^ ]+) · 已挂账 (\\\\d+) 天，(.+) 复查，(累计 \\\\d+ 次)'"):
        DebtEntry(True, 'Quarantined fallback for historical callers lacking structured risk_followups',
                  'TODO(report-lint): delete once all legacy callers/tests pass structured risk_followups'),
    ('src/clawock/harness/chat_card.py', '_LEGACY_RISK_BREACH', 're.compile', "'([^ ，]+)已触发，尚未结案'"):
        DebtEntry(True, 'Quarantined fallback for historical callers lacking structured risk_debts',
                  'TODO(report-lint): delete once all legacy callers/tests pass structured risk_debts'),
    ('src/clawock/harness/chat_card.py', '_legacy_read_plan_rows', 're.fullmatch', "'[A-Z0-9.-]+'"):
        DebtEntry(True, 'Quarantined ticker check inside legacy plan text parser',
                  'TODO(report-lint): delete alongside _LEGACY_PLAN_ORDER'),
    ('src/clawock/harness/chat_card.py', '_legacy_read_risk_rows', 're.fullmatch', "'[A-Z0-9.-]+'"):
        DebtEntry(True, 'Quarantined ticker check inside legacy risk text parser',
                  'TODO(report-lint): delete alongside _LEGACY_RISK_RECORD'),
    ('src/clawock/harness/chat_card.py', '_legacy_format_risk_notes.single_hard_stop', 'compare', "list(by_rule) Eq ['硬止损']"):
        DebtEntry(True, 'Quarantined Chinese rule-label check in legacy risk note formatter',
                  'TODO(report-lint): delete alongside _LEGACY_RISK_RECORD'),
    ('src/clawock/harness/chat_card.py', '_legacy_format_risk_notes', 'compare', "rule Eq '硬止损'"):
        DebtEntry(True, 'Quarantined Chinese rule-label check in legacy risk note formatter',
                  'TODO(report-lint): delete alongside _LEGACY_RISK_RECORD'),
    ('src/clawock/harness/chat_card.py', '_legacy_parse_section_row', 're.fullmatch', "'[A-Z0-9.-]+'"):
        DebtEntry(True, 'Quarantined ticker check inside legacy standalone section parser',
                  'TODO(report-lint): delete once standalone sections always consume structured context'),
    ('src/clawock/harness/chat_card.py', '_legacy_parse_section_row', 'compare', "detail In ('今日计划持有观察', '今日保留现金，观察不下单')"):
        DebtEntry(True, 'Quarantined hold-plan phrase match inside legacy standalone section parser',
                  'TODO(report-lint): delete alongside _LEGACY_HOLD_PLANS'),
    ('src/clawock/harness/chat_card.py', '_legacy_parse_section_row', 'compare', "detail Eq '按策略不提供减仓建议'"):
        DebtEntry(True, 'Quarantined forbid-reduce phrase match inside legacy standalone section parser',
                  'TODO(report-lint): delete alongside _LEGACY_HOLD_PLANS'),
    ('src/clawock/harness/chat_card.py', '_legacy_parse_soft_changes.match', 're.fullmatch', "'- [*]{2}([A-Z0-9]{2,6})[*]{2} (.+)'"):
        DebtEntry(True, 'Quarantined soft-change text parser used only when soft_events is None',
                  'TODO(report-lint): delete once all intraday callers pass structured soft_events'),
    ('src/clawock/harness/chat_card.py', '_legacy_parse_soft_changes.move', 're.search', "'（日内 ([+-][0-9.]+%)）$'"):
        DebtEntry(True, 'Quarantined intraday move suffix parser used only when soft_events is None',
                  'TODO(report-lint): delete alongside _legacy_parse_soft_changes'),
    ('src/clawock/harness/chat_card.py', '_legacy_parse_soft_changes', 'str.replace', "'进入另一观察区间'"):
        DebtEntry(True, 'Quarantined soft-change text shortening used only when soft_events is None',
                  'TODO(report-lint): delete alongside _legacy_parse_soft_changes'),
    ('src/clawock/harness/chat_card.py', '_legacy_parse_soft_changes', 'str.replace', "'首次进入观察区间'"):
        DebtEntry(True, 'Quarantined soft-change text shortening used only when soft_events is None',
                  'TODO(report-lint): delete alongside _legacy_parse_soft_changes'),
    ('src/clawock/harness/chat_card.py', '_legacy_parse_soft_changes', 'str.replace', "'（偏高位（追高风险））'"):
        DebtEntry(True, 'Quarantined soft-change text shortening used only when soft_events is None',
                  'TODO(report-lint): delete alongside _legacy_parse_soft_changes'),
    ('src/clawock/harness/chat_card.py', '_legacy_compact_event', 'str.replace', "'观察区间变档'"):
        DebtEntry(True, 'Quarantined label shortening used only when holdings is None',
                  'TODO(report-lint): delete once direct observation_table callers pass structured holdings'),
    ('src/clawock/harness/chat_card.py', '_legacy_compact_event', 'str.replace', "'首入观察·偏高位/追高风险'"):
        DebtEntry(True, 'Quarantined label shortening used only when holdings is None',
                  'TODO(report-lint): delete alongside _legacy_compact_event'),
    ('src/clawock/harness/chat_card.py', '_legacy_compact_event', 'str.replace', "'首入观察区间'"):
        DebtEntry(True, 'Quarantined label shortening used only when holdings is None',
                  'TODO(report-lint): delete alongside _legacy_compact_event'),
    ('src/clawock/harness/chat_card.py', '_legacy_compact_note', 're.sub', "'^HSTECH (?=[+-])'"):
        DebtEntry(True, 'Quarantined HSTECH note shortening used only when holdings is None',
                  'TODO(report-lint): delete alongside _legacy_compact_event'),

    # ── Remaining non-quarantined legacy text parsers (tracked with TODOs) ──
    ('src/clawock/harness/chat_card.py', 'summary_lines.match', 're.search', "'浮盈\\\\s*(\\\\$?)(-?)\\\\$?([\\\\d,.]+)\\\\s*\\\\(([^)]*)\\\\)'"):
        DebtEntry(False, 'Parses analyzer `📊 ... 浮盈 ...` summary line into table cells',
                  'TODO(report-lint): pass structured account summary dict from analyzer/preflight to chat_card'),
    ('src/clawock/harness/chat_card.py', 'soft_rows.text', 're.sub', "'（此前[^（）]*(?:（[^（）]*）[^（）]*)*）'"):
        DebtEntry(False, 'Strips history suffix on non-compact intraday soft-change text lines',
                  'TODO(report-lint): retire non-compact soft_rows once all intraday paths use soft_events'),
    ('src/clawock/harness/chat_card.py', 'soft_rows.text', 're.sub', "'，此前报过[^）]*'"):
        DebtEntry(False, 'Strips prior-reported clause on non-compact intraday soft-change text lines',
                  'TODO(report-lint): retire alongside soft_rows'),
    ('src/clawock/harness/chat_card.py', 'soft_rows.text', 'str.replace', "'T+0 评级变为'"):
        DebtEntry(False, 'Rewrites T+0 grade phrase on non-compact soft-change text lines',
                  'TODO(report-lint): retire alongside soft_rows'),
    ('src/clawock/harness/chat_card.py', 'soft_rows', 're.sub', "'^([A-Z0-9]{2,6})(?=\\\\s)'"):
        DebtEntry(False, 'Bolds leading ticker in non-compact soft_rows text helper',
                  'TODO(report-lint): retire alongside soft_rows'),
    ('src/clawock/harness/chat_card.py', 'plan_summary', 'compare', "detail In ('持有（不下单）', '保留现金，观察（不下单）')"):
        DebtEntry(False, 'Groups passive plan stances by rendered Chinese phrase',
                  'TODO(report-lint): pass structured stance tuples/dicts from plan_surface instead of matching Chinese text'),
    ('src/clawock/harness/chat_card.py', 'plan_summary', 'str.startswith', "'计划冲突，以'"):
        DebtEntry(False, 'Groups plan-conflict stances by rendered Chinese prefix',
                  'TODO(report-lint): pass structured stance kind=`conflict` from plan_surface'),
    ('src/clawock/harness/chat_card.py', '_SIGNAL_LINE', 're.compile', "'^[^\\\\w\\\\s]*\\\\s*(STOP-LOSS|STOP\\\\?|TAKE-PROFIT|TRIM|WATCH|ADD|[A-Z?+-]+)\\\\s+(\\\\S+)\\\\s*\\\\|?\\\\s*(.*)$'"):
        DebtEntry(False, 'Parses analyzer text signal block inside parse_report_block',
                  'TODO(report-lint): pass structured signals_detail directly into render_report'),
    ('src/clawock/harness/chat_card.py', '_NEWS_LINE', 're.compile', "'📰(✅|⚠\\\\ufe0f?)?\\\\s*(\\\\S+)\\\\s*\\\\((\\\\d+)条\\\\)'"):
        DebtEntry(False, 'Parses analyzer text news header inside parse_report_block',
                  'TODO(report-lint): pass structured news counts/titles directly into render_report'),
    ('src/clawock/harness/chat_card.py', 'parse_report_block', 're.search', "'盯盘\\\\s*\\\\|'"):
        DebtEntry(False, 'Drops analyzer title line duplicating scheduled report title',
                  'TODO(report-lint): pass structured analyzer fields instead of raw_wechat_block text'),
    ('src/clawock/harness/chat_card.py', 'parse_report_block', 'str.startswith', "'📋 未成交计划'"):
        DebtEntry(False, 'Detects legacy text open-orders block header inside parse_report_block',
                  'TODO(report-lint): read open orders from structured plan_context directly'),
    ('src/clawock/harness/chat_card.py', '_report_points.match', 're.fullmatch', "'报价 ([\\\\d.]+)，当日涨跌 ([+-]?[\\\\d.]+)%'"):
        DebtEntry(False, 'Collapses prose quote line duplicating holdings table price & day change',
                  'TODO(report-lint): consume ClaimRenderer structured quote claim metadata instead of matching Chinese quote text'),
    ('src/clawock/harness/chat_card.py', '_report_points', 're.fullmatch', "'(?:异动标的 )?[A-Z0-9.-]+'"):
        DebtEntry(False, 'Bolds standalone anomaly ticker subheading in **情绪面**',
                  'TODO(report-lint): emit bold heading directly from ClaimRenderer structured anomaly label'),
    ('src/clawock/harness/chat_card.py', '_signal_detail.quote', 're.fullmatch', "'(?:(.+?)\\\\s*\\\\|\\\\s*)?今日([+-]\\\\d+\\\\.\\\\d%) 浮([+-]\\\\d+\\\\.\\\\d%)'"):
        DebtEntry(False, 'Strips duplicate today/pnl quote suffix from parsed analyzer signal line',
                  'TODO(report-lint): render signal rows from structured signals_detail + full_holdings'),
}


def _repo_root(root: Path | None = None) -> Path:
    if root is not None:
        return Path(root).resolve()
    return Path(__file__).resolve().parents[3]


def _enclosing_symbol(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> str:
    cur = node
    names: list[str] = []
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(cur.name)
        elif isinstance(cur, ast.Assign):
            for target in cur.targets:
                if isinstance(target, ast.Name):
                    names.append(target.id)
    return '.'.join(reversed(names)) or '<module>'


def _string_literals(node: ast.AST) -> list[str]:
    return [
        sub.value for sub in ast.walk(node)
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str)
    ]


def collect_render_ast_entries(source: str, relpath: str) -> list[tuple[int, AstKey]]:
    """Enumerate all `re.*` calls and CJK semantic string tests in one Python file."""
    tree = ast.parse(source, filename=relpath)
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    hits: list[tuple[int, AstKey]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            if (isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
                    and fn.value.id == 're' and fn.attr in _RE_FUNCS):
                pat = ast.unparse(node.args[0]) if node.args else ''
                hits.append((node.lineno, (relpath, _enclosing_symbol(node, parents), f're.{fn.attr}', pat)))
            elif isinstance(fn, ast.Attribute) and fn.attr in _STR_METHODS and node.args:
                lits = _string_literals(node.args[0])
                if any(kw in lit for lit in lits for kw in SEMANTIC_CJK_KEYWORDS):
                    hits.append((node.lineno, (relpath, _enclosing_symbol(node, parents), f'str.{fn.attr}', ast.unparse(node.args[0]))))
        elif isinstance(node, ast.Compare):
            for op, comp in zip(node.ops, node.comparators):
                if isinstance(op, (ast.In, ast.NotIn, ast.Eq, ast.NotEq)):
                    lits = _string_literals(node.left) + _string_literals(comp)
                    if any(kw in lit for lit in lits for kw in SEMANTIC_CJK_KEYWORDS):
                        expr = f'{ast.unparse(node.left)} {op.__class__.__name__} {ast.unparse(comp)}'
                        hits.append((node.lineno, (relpath, _enclosing_symbol(node, parents), 'compare', expr)))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id.startswith('_LEGACY_'):
                    if (isinstance(node.value, ast.Call)
                            and isinstance(node.value.func, ast.Attribute)
                            and node.value.func.attr == 'compile'):
                        continue
                    lits = _string_literals(node.value)
                    if any(kw in lit for lit in lits for kw in SEMANTIC_CJK_KEYWORDS):
                        hits.append((node.lineno, (relpath, target.id, 'legacy_const', ast.unparse(node.value))))
    hits.sort(key=lambda item: (item[0], item[1]))
    return hits


def _iter_pipeline_files(root: Path) -> list[str]:
    files = list(RENDER_PIPELINE_FILES)
    for rel_dir in RENDER_PIPELINE_DIRS:
        base = root / rel_dir
        if base.is_dir():
            for path in sorted(base.rglob('*.py')):
                files.append(path.relative_to(root).as_posix())
    return list(dict.fromkeys(files))


def lint_semantic_regex_source(source: str, relpath: str, *, allow_registered: bool = True) -> list[LintFinding]:
    """Run Rule 1 AST check on a single source string (usable for synthetic tests)."""
    findings: list[LintFinding] = []
    for lineno, key in collect_render_ast_entries(source, relpath):
        if allow_registered and (key in SEMANTIC_REGEX_WHITELIST or key in LEGACY_DEBT_REGISTRY):
            continue
        _, sym, kind, pat = key
        findings.append(LintFinding(
            rule='no-semantic-text-matching',
            location=f'{relpath}:{lineno} ({sym})',
            message=(
                f'Unregistered {kind}({pat}) in report rendering chain. '
                'Drive rendering from structured fields instead of regex/Chinese text matching '
                '(or register pure syntax/typography regexes with an explicit reason).'
            ),
        ))
    return findings


def lint_table_flattening_source(source: str, relpath: str) -> list[LintFinding]:
    """Rule 2 static AST guard: forbid table-to-rows conversion helpers."""
    findings: list[LintFinding] = []
    tree = ast.parse(source, filename=relpath)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name == 'wechat_market_rows' or ('wechat' in node.name and 'row' in node.name and 'table' in node.name):
                findings.append(LintFinding(
                    rule='preserve-markdown-tables',
                    location=f'{relpath}:{node.lineno}',
                    message=f'Forbidden table-flattening helper `{node.name}`: Markdown tables must be preserved on both WeChat and Telegram.',
                ))
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == 'wechat_market_rows':
                    findings.append(LintFinding(
                        rule='preserve-markdown-tables',
                        location=f'{relpath}:{node.lineno}',
                        message='Forbidden import of `wechat_market_rows`: do not flatten Markdown tables for WeChat.',
                    ))
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == 'wechat_market_rows':
                findings.append(LintFinding(
                    rule='preserve-markdown-tables',
                    location=f'{relpath}:{node.lineno}',
                    message='Forbidden call to `wechat_market_rows`: do not flatten Markdown tables for WeChat.',
                ))
            elif (isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
                  and node.func.value.id == 're' and node.func.attr == 'sub' and node.args):
                lits = _string_literals(node.args[0])
                if any('^\\|[^\\n]*\\|' in lit or r'^\|[^\n]*\|' in lit for lit in lits):
                    findings.append(LintFinding(
                        rule='preserve-markdown-tables',
                        location=f'{relpath}:{node.lineno}',
                        message='Forbidden regex table-block rewrite (`re.sub` matching Markdown table blocks).',
                    ))
    return findings


def lint_source_tree(root: Path | None = None) -> list[LintFinding]:
    """Run Rule 1 & Rule 2 static AST guards across the repository source tree."""
    base = _repo_root(root)
    findings: list[LintFinding] = []

    # Validate registry integrity first (no empty reasons, no forbidden semantic keywords in whitelist).
    overlap = set(SEMANTIC_REGEX_WHITELIST) & set(LEGACY_DEBT_REGISTRY)
    for key in sorted(overlap):
        findings.append(LintFinding(
            rule='no-semantic-text-matching',
            location=f'{key[0]} ({key[1]})',
            message=f'Key registered in both SEMANTIC_REGEX_WHITELIST and LEGACY_DEBT_REGISTRY: {key[2]}({key[3]})',
        ))
    for key, entry in SEMANTIC_REGEX_WHITELIST.items():
        if not entry.reason.strip() or not entry.category.strip():
            findings.append(LintFinding(
                rule='no-semantic-text-matching',
                location=f'{key[0]} ({key[1]})',
                message=f'Whitelist entry missing category/reason: {key[2]}({key[3]})',
            ))
        for bad_kw in FORBIDDEN_WHITELIST_KEYWORDS:
            if bad_kw in key[3]:
                findings.append(LintFinding(
                    rule='no-semantic-text-matching',
                    location=f'{key[0]} ({key[1]})',
                    message=f'Whitelist entry contains forbidden Chinese semantic keyword `{bad_kw}`: {key[3]}',
                ))
    for key, entry in LEGACY_DEBT_REGISTRY.items():
        if not entry.reason.strip() or not entry.todo.strip():
            findings.append(LintFinding(
                rule='no-semantic-text-matching',
                location=f'{key[0]} ({key[1]})',
                message=f'Legacy debt entry missing reason/todo: {key[2]}({key[3]})',
            ))

    seen_keys: set[AstKey] = set()
    for relpath in _iter_pipeline_files(base):
        path = base / relpath
        if not path.exists():
            findings.append(LintFinding(
                rule='no-semantic-text-matching',
                location=relpath,
                message='Expected render-pipeline source file is missing.',
            ))
            continue
        source = path.read_text(encoding='utf-8')
        entries = collect_render_ast_entries(source, relpath)
        for lineno, key in entries:
            seen_keys.add(key)
            if key not in SEMANTIC_REGEX_WHITELIST and key not in LEGACY_DEBT_REGISTRY:
                _, sym, kind, pat = key
                findings.append(LintFinding(
                    rule='no-semantic-text-matching',
                    location=f'{relpath}:{lineno} ({sym})',
                    message=(
                        f'Unregistered {kind}({pat}) in report rendering chain. '
                        'Use structured fields instead of regex/Chinese text matching.'
                    ),
                ))

    # Ratchet: fail on stale whitelist or legacy debt entries so retired debt is deleted.
    for registry_name, registry in (
        ('SEMANTIC_REGEX_WHITELIST', SEMANTIC_REGEX_WHITELIST),
        ('LEGACY_DEBT_REGISTRY', LEGACY_DEBT_REGISTRY),
    ):
        for key in sorted(set(registry) - seen_keys):
            findings.append(LintFinding(
                rule='no-semantic-text-matching',
                location=f'{key[0]} ({key[1]})',
                message=f'Stale {registry_name} entry no longer present in AST: {key[2]}({key[3]}). Remove it.',
            ))

    # Rule 2 static guard over delivery/rendering files.
    for relpath in TABLE_GUARD_FILES:
        path = base / relpath
        if path.exists():
            findings.extend(lint_table_flattening_source(path.read_text(encoding='utf-8'), relpath))

    return findings


# ── Markdown parsing helpers for rendered-card rules (Rules 2–7) ─────────────


@dataclass(frozen=True)
class MarkdownTable:
    start_line: int
    end_line: int
    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    section: str


_ALIGN_CELL_RE = re.compile(r'^:?-{3,}:?$')


def _strip_code_fences(lines: list[str]) -> list[tuple[int, str]]:
    """Return `(line_no_1based, line)` for lines outside ``` fenced blocks."""
    out: list[tuple[int, str]] = []
    in_fence = False
    for idx, line in enumerate(lines, 1):
        if line.strip().startswith('```'):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append((idx, line))
    return out


def _strip_bold(text: str) -> str:
    return text.replace('**', '').strip()


def _parse_pipe_row(line: str) -> tuple[str, ...] | None:
    stripped = line.strip()
    if not (stripped.startswith('|') and stripped.endswith('|')):
        return None
    cells = [cell.strip() for cell in stripped[1:-1].split('|')]
    return tuple(cells) if len(cells) >= 2 else None


def extract_markdown_tables(text: str) -> list[MarkdownTable]:
    """Extract well-formed GFM pipe tables outside fenced code blocks."""
    visible = _strip_code_fences(text.splitlines())
    tables: list[MarkdownTable] = []
    current_section = '<top>'
    i = 0
    while i < len(visible):
        lineno, line = visible[i]
        stripped = line.strip()
        if stripped.startswith('**') and stripped.endswith('**') and len(stripped) > 4:
            current_section = stripped
        header = _parse_pipe_row(line)
        if header and i + 1 < len(visible):
            divider = _parse_pipe_row(visible[i + 1][1])
            if (divider and len(divider) == len(header)
                    and all(_ALIGN_CELL_RE.fullmatch(c) for c in divider)):
                rows: list[tuple[str, ...]] = []
                j = i + 2
                while j < len(visible):
                    row = _parse_pipe_row(visible[j][1])
                    if row is None or len(row) != len(header):
                        break
                    rows.append(row)
                    j += 1
                tables.append(MarkdownTable(
                    start_line=lineno,
                    end_line=visible[j - 1][0],
                    header=tuple(_strip_bold(c) for c in header),
                    rows=tuple(rows),
                    section=current_section,
                ))
                i = j
                continue
        i += 1
    return tables


def _extract_sections(text: str) -> list[tuple[int, str, list[tuple[int, str]]]]:
    """Split visible lines into `(start_line, heading, [(lineno, line), ...])`."""
    visible = _strip_code_fences(text.splitlines())
    sections: list[tuple[int, str, list[tuple[int, str]]]] = []
    cur_heading = '<top>'
    cur_start = 1
    cur_lines: list[tuple[int, str]] = []
    for idx, (lineno, line) in enumerate(visible):
        stripped = line.strip()
        if idx > 0 and stripped == '---':
            sections.append((cur_start, cur_heading, cur_lines))
            cur_heading = '<footer_warnings>'
            cur_start = lineno
            cur_lines = []
            continue
        if idx > 0 and stripped.startswith('**') and stripped.endswith('**') and len(stripped) > 4:
            sections.append((cur_start, cur_heading, cur_lines))
            cur_heading = stripped
            cur_start = lineno
            cur_lines = []
            continue
        cur_lines.append((lineno, line))
    sections.append((cur_start, cur_heading, cur_lines))
    return sections


# ── Rule 2 (rendered): Markdown tables preserved on both channels ────────────

_FLATTENED_HOLDING_ROW_RE = re.compile(r'^[A-Z0-9]{2,6}\s+·\s+\d+(?:\.\d+)?股\s+·\s+成本\s+')
_FLATTENED_SUMMARY_ROW_RE = re.compile(r'^今日\s+(?:HKD|USD)\s+[+\-]?[\d,.]+\s+·\s+市值\s+')


def _lint_tables_rendered(
    text: str,
    tables: list[MarkdownTable],
    *,
    kind: str,
    expect_summary_table: bool = True,
    expect_holdings_table: bool = True,
) -> list[LintFinding]:
    findings: list[LintFinding] = []
    for lineno, line in _strip_code_fences(text.splitlines()):
        stripped = line.strip()
        if _FLATTENED_HOLDING_ROW_RE.match(stripped):
            findings.append(LintFinding(
                rule='preserve-markdown-tables',
                location=f'L{lineno}',
                message=f'Holdings table was flattened into line text: {stripped!r}',
            ))
        elif _FLATTENED_SUMMARY_ROW_RE.match(stripped):
            findings.append(LintFinding(
                rule='preserve-markdown-tables',
                location=f'L{lineno}',
                message=f'Summary table was flattened into line text: {stripped!r}',
            ))

    has_summary = any(
        t.header and (t.header[0].startswith('今日') or '市值' in t.header or '浮亏' in t.header or '浮盈' in t.header)
        for t in tables
    )
    has_holdings = any(
        t.header and t.header[0] == '代码' and '现价' in t.header and '今日' in t.header
        for t in tables
    )
    if expect_summary_table and not has_summary:
        findings.append(LintFinding(
            rule='preserve-markdown-tables',
            message='Missing account summary Markdown table (`| 今日 HKD/USD | 市值 | ... |`).',
        ))
    if expect_holdings_table and not has_holdings:
        findings.append(LintFinding(
            rule='preserve-markdown-tables',
            message='Missing holdings Markdown table (`| 代码 | ... | 现价 | 今日 | ... |`).',
        ))

    # Signals section must render as a table when present.
    sections = _extract_sections(text)
    for start, heading, sec_lines in sections:
        if heading == chat_card.SIGNALS:
            has_sig_table = any(t.section == chat_card.SIGNALS and t.header == ('代码', '信号', '状态 / 说明') for t in tables)
            if not has_sig_table:
                findings.append(LintFinding(
                    rule='preserve-markdown-tables',
                    location=f'L{start}',
                    message='`**信号**` section must render as a Markdown table (`| 代码 | 信号 | 状态 / 说明 |`).',
                ))
        elif heading == chat_card.CHANGES and kind == 'intraday_compact':
            non_empty = [line.strip() for _, line in sec_lines if line.strip()]
            is_quiet = non_empty == ['- 本档无新变化']
            has_obs_table = any(t.section == chat_card.CHANGES for t in tables)
            if not is_quiet and not has_obs_table:
                # Allowed only if every line is a meta/plan-note/first-slot line with no ticker moves.
                has_ticker_bullet = any(
                    re.match(r'^-\s+(?:\*\*)?(?:WATCH|STOP|TRIM|ALERT|[A-Z0-9]{3,6})\b', line)
                    for line in non_empty
                )
                if has_ticker_bullet:
                    findings.append(LintFinding(
                        rule='preserve-markdown-tables',
                        location=f'L{start}',
                        message='`**本档变化**` rendered changes as bullet text instead of the 4-column Markdown table.',
                    ))
    return findings


def lint_channel_pair(
    wechat_text: str,
    telegram_text: str,
    *,
    kind: str,
    slot: str | None = None,
) -> list[LintFinding]:
    """Verify both WeChat and Telegram preserve Markdown tables and match modulo `**` bolding."""
    findings: list[LintFinding] = []
    wc_tables = extract_markdown_tables(wechat_text)
    tg_tables = extract_markdown_tables(telegram_text)
    if len(wc_tables) != len(tg_tables):
        findings.append(LintFinding(
            rule='preserve-markdown-tables',
            location=slot or kind,
            message=f'Channel table count mismatch: WeChat has {len(wc_tables)} tables, Telegram has {len(tg_tables)}.',
        ))
    else:
        for idx, (wt, tt) in enumerate(zip(wc_tables, tg_tables), 1):
            if wt.header != tt.header or len(wt.rows) != len(tt.rows):
                findings.append(LintFinding(
                    rule='preserve-markdown-tables',
                    location=f'{slot or kind}:table#{idx}',
                    message=f'Table #{idx} differs between WeChat {wt.header} ({len(wt.rows)} rows) and Telegram {tt.header} ({len(tt.rows)} rows).',
                ))
    if wechat_text.replace('**', '') != telegram_text.replace('**', ''):
        findings.append(LintFinding(
            rule='preserve-markdown-tables',
            location=slot or kind,
            message='WeChat and Telegram payloads differ beyond `**` bold highlighting.',
        ))
    return findings


# ── Rule 3: No internal text leaks ───────────────────────────────────────────

_INTERNAL_LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('Validation FAILED', re.compile(r'Validation\s+FAILED', re.IGNORECASE)),
    ('HARD_DEFECT', re.compile(r'\bHARD_DEFECT\b|正文硬伤')),
    ('[omitted]', re.compile(r'\[omitted\]', re.IGNORECASE)),
    ('Python traceback', re.compile(r'Traceback \(most recent call last\):')),
    ('Python exception', re.compile(r'\b(?:KeyError|ValueError|TypeError|AttributeError|RuntimeError|IndexError|ZeroDivisionError):')),
    ('Internal status/error code', re.compile(r'\b(?:input_error|preflight_failed|postflight_failed|market_closed|semantic_unchanged|raw_wechat_block|prose_claims|bind_revise|Errno\s+\d+)\b')),
    ('Unresolved claim token', re.compile(r'\[\[/ctx/|\[\[/decision/|\{\{[A-Za-z0-9_.-]+\}\}')),
)
_RAW_INTERNAL_ID_RE = re.compile(r'\b(?:dec|risk|evt|sig|plan)-[0-9a-f]{8,}\b')


def _lint_internal_leaks(text: str) -> list[LintFinding]:
    findings: list[LintFinding] = []
    sections = _extract_sections(text)
    for _, heading, sec_lines in sections:
        for lineno, line in sec_lines:
            for label, pat in _INTERNAL_LEAK_PATTERNS:
                match = pat.search(line)
                if match:
                    findings.append(LintFinding(
                        rule='no-internal-leak',
                        location=f'L{lineno}',
                        message=f'Leaked internal text ({label}): {match.group(0)!r}',
                    ))
            # `**欠着的账**` intentionally displays backticked `risk-...` IDs for overdue breaches.
            if heading != chat_card.DEBTS:
                match = _RAW_INTERNAL_ID_RE.search(line)
                if match:
                    findings.append(LintFinding(
                        rule='no-internal-leak',
                        location=f'L{lineno}',
                        message=f'Leaked raw internal ID outside `{chat_card.DEBTS}`: {match.group(0)!r}',
                    ))
    # If degraded summary heading appears, MISSING_VIEW must be present.
    if '**本档摘要**' in text.splitlines() and chat_card.MISSING_VIEW not in text:
        findings.append(LintFinding(
            rule='no-internal-leak',
            message='Degraded card with `**本档摘要**` must include user-facing `chat_card.MISSING_VIEW`.',
        ))
    return findings


# ── Rule 4: Fixed sections & canonical ordering contract ─────────────────────

SECTION_PROFILES: dict[str, tuple[str, ...]] = {
    'scheduled_report': (
        '<top>',
        chat_card.ACTION,
        chat_card.DEBTS,
        '**盘前至本档**',
        '**风险待复查**',
        chat_card.SIGNALS,
        chat_card.NEWS,
        '**本档摘要**',
        chat_card.JUDGMENT,
        '<footer_warnings>',
    ),
    'intraday_compact': (
        '<top>',
        chat_card.ACTION,
        '**盘前至本档**',
        '**风险待复查**',
        chat_card.DEBTS,
        chat_card.CHANGES,
        chat_card.WATCH,
        chat_card.ADD_SIDE,
        chat_card.JUDGMENT,
        '<footer_warnings>',
    ),
    'intraday_full': (
        '<top>',
        chat_card.DEBTS,
        chat_card.CHANGES,
        '**盘前至本档**',
        '**风险待复查**',
        chat_card.WATCH,
        chat_card.ADD_SIDE,
        chat_card.JUDGMENT,
        chat_card.ACTION,
        '<footer_warnings>',
    ),
}


def _lint_section_order(
    text: str,
    tables: list[MarkdownTable],
    *,
    kind: str,
    allowed_order: tuple[str, ...] | None = None,
) -> list[LintFinding]:
    findings: list[LintFinding] = []
    visible = _strip_code_fences(text.splitlines())
    if not visible:
        return [LintFinding(rule='fixed-section-order', message='Rendered report is empty.')]

    # Line 1 must be bold title.
    first_line = visible[0][1].strip()
    if not (first_line.startswith('**') and first_line.endswith('**') and len(first_line) > 4):
        findings.append(LintFinding(
            rule='fixed-section-order',
            location='L1',
            message=f'First line must be a bold title (`**...**`), got: {first_line!r}',
        ))

    # Exactly one `**我的看法**` heading.
    judgment_lines = [lineno for lineno, line in visible if line.strip() == chat_card.JUDGMENT]
    if len(judgment_lines) != 1:
        findings.append(LintFinding(
            rule='fixed-section-order',
            message=f'Expected exactly 1 `{chat_card.JUDGMENT}` section, found {len(judgment_lines)} (lines {judgment_lines}).',
        ))

    # Top block ordering: summary table -> (optional index strip) -> holdings table -> first body section.
    summary_t = next((t for t in tables if t.section == '<top>' and (t.header[0].startswith('今日') or '市值' in t.header)), None)
    holdings_t = next((t for t in tables if t.section == '<top>' and t.header[0] == '代码' and '现价' in t.header), None)
    if summary_t and holdings_t and summary_t.end_line >= holdings_t.start_line:
        findings.append(LintFinding(
            rule='fixed-section-order',
            location=f'L{holdings_t.start_line}',
            message='Holdings table must come after the account summary table.',
        ))

    # Verify holdings table sits above every body section.
    sections = _extract_sections(text)
    body_sections = [s for s in sections if s[1] != '<top>']
    if holdings_t and body_sections and holdings_t.end_line >= body_sections[0][0]:
        findings.append(LintFinding(
            rule='fixed-section-order',
            location=f'L{holdings_t.start_line}',
            message=f'Holdings table must appear before `{body_sections[0][1]}`.',
        ))

    # Canonical section sequence check.
    order = allowed_order or SECTION_PROFILES.get(kind, SECTION_PROFILES['scheduled_report'])
    rank = {name: idx for idx, name in enumerate(order)}
    seen_judgment = False
    last_rank = -1
    last_name = ''
    prose_sub_order = {'**情绪面**': 0, '**技术面**': 1, '**操作建议**': 2, '**风险提示**': 3, '**操作建议与风险提示**': 2}
    last_prose_sub = -1
    last_prose_name = ''

    for start, heading, sec_lines in sections:
        if heading == chat_card.JUDGMENT:
            seen_judgment = True
        if heading in rank:
            cur_rank = rank[heading]
            if cur_rank < last_rank:
                findings.append(LintFinding(
                    rule='fixed-section-order',
                    location=f'L{start}',
                    message=f'Section `{heading}` appeared after `{last_name}` (violates `{kind}` order).',
                ))
            else:
                last_rank = cur_rank
                last_name = heading
        elif seen_judgment and kind == 'scheduled_report':
            if heading in prose_sub_order:
                sub_rank = prose_sub_order[heading]
                if sub_rank < last_prose_sub:
                    findings.append(LintFinding(
                        rule='fixed-section-order',
                        location=f'L{start}',
                        message=f'Report prose subsection `{heading}` appeared after `{last_prose_name}`.',
                    ))
                else:
                    last_prose_sub = sub_rank
                    last_prose_name = heading
        # Health warning lines must live in trailing `<footer_warnings>` blockquote, never mid-card.
        if heading != '<footer_warnings>':
            for lineno, line in sec_lines:
                if line.strip().startswith(chat_card._HEALTH_PREFIXES):
                    findings.append(LintFinding(
                        rule='fixed-section-order',
                        location=f'L{lineno}',
                        message=f'Source health warning must be moved to the trailing `---` footer: {line.strip()!r}',
                    ))
        else:
            for lineno, line in sec_lines:
                stripped = line.strip()
                if stripped and not stripped.startswith('>'):
                    findings.append(LintFinding(
                        rule='fixed-section-order',
                        location=f'L{lineno}',
                        message=f'Trailing footer warning must be a blockquote line (`> ...`), got: {stripped!r}',
                    ))

    return findings


# ── Rule 5: Structured merged action/risk table ──────────────────────────────

_RAW_PLAN_OR_RISK_LINE_RE = re.compile(
    r'^(?:-\s+)?[A-Z0-9.-]{2,10}\s+(?:'
    r'(?:硬止损已触发，)?计划[^，]+，条件为[^，]+，执行状态'
    r'|今日计划持有观察$'
    r'|今日保留现金，观察不下单$'
    r'|按策略不提供减仓建议$'
    r'|[^ ]+\s+·\s+已挂账\s+\d+\s+天，'
    r'|[^ ，]+已触发，尚未结案$'
    r')'
)


def lint_structured_action_risk_table(text: str, tables: list[MarkdownTable] | None = None) -> list[LintFinding]:
    """Rule 5: `**操作建议与风险提示**` is one row per ticker with no leaked raw claim lines."""
    findings: list[LintFinding] = []
    all_tables = tables if tables is not None else extract_markdown_tables(text)
    sections = _extract_sections(text)

    for start, heading, sec_lines in sections:
        if heading != '**操作建议与风险提示**':
            continue
        sec_tables = [t for t in all_tables if t.section == '**操作建议与风险提示**']
        if len(sec_tables) != 1:
            findings.append(LintFinding(
                rule='structured-action-risk-table',
                location=f'L{start}',
                message=f'`{heading}` must contain exactly 1 merged Markdown table, found {len(sec_tables)}.',
            ))
            continue
        grid = sec_tables[0]
        if grid.header != ('标的', '计划与执行', '风险记录'):
            findings.append(LintFinding(
                rule='structured-action-risk-table',
                location=f'L{grid.start_line}',
                message=f'Merged action/risk table header must be `标的 | 计划与执行 | 风险记录`, got {grid.header}.',
            ))
        seen_tickers: set[str] = set()
        for row_idx, row in enumerate(grid.rows):
            code = _strip_bold(row[0])
            if not code:
                findings.append(LintFinding(
                    rule='structured-action-risk-table',
                    location=f'L{grid.start_line + 2 + row_idx}',
                    message='Merged action/risk table row has empty ticker cell.',
                ))
            elif code in seen_tickers:
                findings.append(LintFinding(
                    rule='structured-action-risk-table',
                    location=f'L{grid.start_line + 2 + row_idx}',
                    message=f'Duplicate ticker row `{code}` in merged action/risk table (must be 1 row per ticker).',
                ))
            seen_tickers.add(code)
            if any(not cell.strip() for cell in row):
                findings.append(LintFinding(
                    rule='structured-action-risk-table',
                    location=f'L{grid.start_line + 2 + row_idx}',
                    message=f'Empty cell in merged action/risk table row for `{code}`.',
                ))
        # No raw plan/risk claim lines leaked outside the merged table.
        for lineno, line in sec_lines:
            if grid.start_line <= lineno <= grid.end_line:
                continue
            stripped = line.strip()
            if _RAW_PLAN_OR_RISK_LINE_RE.match(stripped):
                findings.append(LintFinding(
                    rule='structured-action-risk-table',
                    location=f'L{lineno}',
                    message=f'Raw plan/risk claim line leaked outside merged table: {stripped!r}',
                ))
    return findings


# ── Rule 6: Dual-market HK/US intraday parity ────────────────────────────────

EXPECTED_INTRADAY_OBS_HEADER: tuple[str, ...] = ('代码', chat_card.OBSERVATION_HEADER, '前高/距%', 'z')
_STRAY_INTRADAY_BULLET_RE = re.compile(
    r'^-\s+(?:'
    r'(?:STOP-LOSS|STOP\??|TAKE-PROFIT|TRIM|WATCH|ADD|ALERT)\s+[A-Z0-9]{2,6}\b'
    r'|\*\*[A-Z0-9]{2,6}\*\*\s+(?:[+-]\d|\s*T\+0|首次进入|进入另一)'
    r')'
)


def _lint_intraday_changes(text: str, tables: list[MarkdownTable], *, kind: str) -> list[LintFinding]:
    if kind != 'intraday_compact':
        return []
    findings: list[LintFinding] = []
    sections = _extract_sections(text)
    for start, heading, sec_lines in sections:
        if heading != chat_card.CHANGES:
            continue
        obs_tables = [t for t in tables if t.section == chat_card.CHANGES]
        for t in obs_tables:
            if t.header != EXPECTED_INTRADAY_OBS_HEADER:
                findings.append(LintFinding(
                    rule='dual-market-intraday-parity',
                    location=f'L{t.start_line}',
                    message=f'Intraday `{chat_card.CHANGES}` table header must be {EXPECTED_INTRADAY_OBS_HEADER}, got {t.header}.',
                ))
        for lineno, line in sec_lines:
            stripped = line.strip()
            if _STRAY_INTRADAY_BULLET_RE.match(stripped):
                findings.append(LintFinding(
                    rule='dual-market-intraday-parity',
                    location=f'L{lineno}',
                    message=f'Stray signal/soft-change bullet outside `{chat_card.CHANGES}` table: {stripped!r}',
                ))
    return findings


def lint_intraday_market_parity(hk_text: str, us_text: str) -> list[LintFinding]:
    """Rule 6 cross-market check: HK & US intraday cards share identical 4-column table schema."""
    findings: list[LintFinding] = []
    hk_tables = [t for t in extract_markdown_tables(hk_text) if t.section == chat_card.CHANGES]
    us_tables = [t for t in extract_markdown_tables(us_text) if t.section == chat_card.CHANGES]
    if not hk_tables:
        findings.append(LintFinding(
            rule='dual-market-intraday-parity',
            location='HK',
            message=f'HK intraday card missing `{chat_card.CHANGES}` observation table.',
        ))
    if not us_tables:
        findings.append(LintFinding(
            rule='dual-market-intraday-parity',
            location='US',
            message=f'US intraday card missing `{chat_card.CHANGES}` observation table.',
        ))
    if hk_tables and us_tables:
        if hk_tables[0].header != EXPECTED_INTRADAY_OBS_HEADER:
            findings.append(LintFinding(
                rule='dual-market-intraday-parity',
                location='HK',
                message=f'HK header {hk_tables[0].header} != {EXPECTED_INTRADAY_OBS_HEADER}',
            ))
        if us_tables[0].header != EXPECTED_INTRADAY_OBS_HEADER:
            findings.append(LintFinding(
                rule='dual-market-intraday-parity',
                location='US',
                message=f'US header {us_tables[0].header} != {EXPECTED_INTRADAY_OBS_HEADER}',
            ))
        if hk_tables[0].header != us_tables[0].header:
            findings.append(LintFinding(
                rule='dual-market-intraday-parity',
                message=f'HK header {hk_tables[0].header} does not match US header {us_tables[0].header}.',
            ))
    findings.extend(_lint_intraday_changes(hk_text, extract_markdown_tables(hk_text), kind='intraday_compact'))
    findings.extend(_lint_intraday_changes(us_text, extract_markdown_tables(us_text), kind='intraday_compact'))
    return findings


# ── Rule 7: No standalone number-only lines or duplicate lines/facts ─────────

_NUMBER_ONLY_RE = re.compile(r'^[+\-−]?\d[\d,.]*(?:\s*[%％])?$')
_PROSE_QUOTE_ECHO_RE = re.compile(r'^(?:>\s*|-\s+)?([A-Z0-9.-]{2,10})\s+报价\s+([\d.]+)，当日涨跌\s+([+-]?[\d.]+)%$')
_TOP_RISK_DAYS_RE = re.compile(r'^-\s+\*\*([A-Z0-9.-]{2,10})\*\*\s+([^ ·]+).*?·\s+(\d+)\s+天未结')


def _same_decimal(a: str, b: str) -> bool:
    try:
        return Decimal(a.rstrip('%')) == Decimal(b.rstrip('%'))
    except InvalidOperation:
        return False


def _lint_orphans_and_duplicates(text: str, tables: list[MarkdownTable], *, kind: str) -> list[LintFinding]:
    findings: list[LintFinding] = []
    sections = _extract_sections(text)

    # Extract holdings quotes from the top holdings table.
    holdings_quotes: dict[str, tuple[str, str]] = {}
    for t in tables:
        if t.header and t.header[0] == '代码' and '现价' in t.header and '今日' in t.header:
            p_idx = t.header.index('现价')
            d_idx = t.header.index('今日')
            for row in t.rows:
                holdings_quotes[_strip_bold(row[0])] = (_strip_bold(row[p_idx]), _strip_bold(row[d_idx]))
            break

    # Extract top `**风险待复查**` `(ticker, rule, days)` entries for cross-table dedup check.
    top_risk_days: set[tuple[str, str, str]] = set()
    for _, heading, sec_lines in sections:
        if heading == '**风险待复查**':
            for _, line in sec_lines:
                m = _TOP_RISK_DAYS_RE.match(line.strip())
                if m:
                    top_risk_days.add((m.group(1), m.group(2), m.group(3)))

    in_judgment = False
    for _, heading, sec_lines in sections:
        if heading == chat_card.JUDGMENT:
            in_judgment = True
        seen_in_section: dict[str, int] = {}
        for lineno, line in sec_lines:
            stripped = line.strip()
            if not stripped or stripped == '>' or stripped == '---':
                continue
            # Table rows are validated structurally elsewhere.
            if stripped.startswith('|') and stripped.endswith('|'):
                # Cross-check merged action/risk table against top `**风险待复查**`.
                if heading == '**操作建议与风险提示**' and top_risk_days:
                    parsed = _parse_pipe_row(stripped)
                    if parsed and len(parsed) == 3:
                        code = _strip_bold(parsed[0])
                        risk_cell = parsed[2]
                        for t_code, t_rule, t_days in top_risk_days:
                            if t_code == code and f'已挂账 {t_days} 天' in risk_cell:
                                findings.append(LintFinding(
                                    rule='no-orphan-numbers-or-duplicates',
                                    location=f'L{lineno}',
                                    message=f'Duplicate risk age `已挂账 {t_days} 天` for `{code}` ({t_rule}) already shown in top `**风险待复查**`.',
                                ))
                continue

            # 1. No standalone number-only lines.
            payload = stripped
            if payload.startswith('>'):
                payload = payload.lstrip('>').strip()
            if payload.startswith(('- ', '* ', '• ')):
                payload = payload[2:].strip()
            payload = _strip_bold(payload).strip('`')
            if payload and _NUMBER_ONLY_RE.fullmatch(payload):
                findings.append(LintFinding(
                    rule='no-orphan-numbers-or-duplicates',
                    location=f'L{lineno}',
                    message=f'Standalone number-only line is forbidden: {stripped!r}',
                ))

            # 2. No exact duplicate lines within the same section.
            if stripped in seen_in_section:
                findings.append(LintFinding(
                    rule='no-orphan-numbers-or-duplicates',
                    location=f'L{lineno}',
                    message=f'Duplicate line inside `{heading}` (first seen at L{seen_in_section[stripped]}): {stripped!r}',
                ))
            else:
                seen_in_section[stripped] = lineno

            # 3. Same-info table vs prose duplication: holding quote echoed verbatim in **技术面**.
            if heading == '**技术面**':
                qm = _PROSE_QUOTE_ECHO_RE.match(stripped)
                if qm and qm.group(1) in holdings_quotes:
                    h_price, h_day = holdings_quotes[qm.group(1)]
                    if _same_decimal(h_price, qm.group(2)) and _same_decimal(h_day, qm.group(3)):
                        findings.append(LintFinding(
                            rule='no-orphan-numbers-or-duplicates',
                            location=f'L{lineno}',
                            message=f'Holding quote for `{qm.group(1)}` ({qm.group(2)}, {qm.group(3)}%) duplicates top holdings table.',
                        ))

            # 4. Intraday judgment must not echo raw plan/risk claim lines already in structured card blocks.
            if in_judgment and kind.startswith('intraday'):
                inner = stripped.lstrip('>').strip()
                if _RAW_PLAN_OR_RISK_LINE_RE.match(inner):
                    findings.append(LintFinding(
                        rule='no-orphan-numbers-or-duplicates',
                        location=f'L{lineno}',
                        message=f'Intraday `{chat_card.JUDGMENT}` echoed raw plan/risk claim already in structured blocks: {inner!r}',
                    ))
    return findings


# ── Unified rendered-card entrypoint ─────────────────────────────────────────


def lint_rendered_report(
    text: str,
    *,
    kind: str = 'scheduled_report',
    slot: str | None = None,
    expect_summary_table: bool = True,
    expect_holdings_table: bool = True,
    allowed_order: tuple[str, ...] | None = None,
) -> list[LintFinding]:
    """Run Rules 2, 3, 4, 5, 6, and 7 against one rendered report/intraday card."""
    tables = extract_markdown_tables(text)
    findings: list[LintFinding] = []
    findings.extend(_lint_tables_rendered(
        text, tables, kind=kind,
        expect_summary_table=expect_summary_table,
        expect_holdings_table=expect_holdings_table,
    ))
    findings.extend(_lint_internal_leaks(text))
    findings.extend(_lint_section_order(text, tables, kind=kind, allowed_order=allowed_order))
    findings.extend(lint_structured_action_risk_table(text, tables))
    findings.extend(_lint_intraday_changes(text, tables, kind=kind))
    findings.extend(_lint_orphans_and_duplicates(text, tables, kind=kind))
    if slot:
        findings = [
            LintFinding(f.rule, f.message, f'{slot}:{f.location}' if f.location else slot)
            for f in findings
        ]
    return findings


# ── Rule 8: Golden baseline replay & verification ────────────────────────────

GOLDENS_REL_PATH = 'tests/fixtures/report_lint_goldens.json'


def replay_golden_case(case: dict) -> tuple[str, str]:
    """Deterministically re-render `(wechat, telegram)` for one golden fixture case."""
    kind = case['kind']
    inputs = case['inputs']
    if kind == 'scheduled_report':
        from clawock.harness import report as report_mod
        from clawock import prose_claims

        ctx = dict(inputs['ctx'])
        prose = inputs.get('prose', '')
        suppressed = None
        rendered_prose = prose
        if prose_claims.enabled(ctx) and prose:
            from clawock.decision.plans import plan_holds

            renderer = prose_claims.ClaimRenderer(
                ctx,
                receipts=ctx.get('compute_receipts', ()),
                plan_holds=plan_holds(ctx.get('plan_context')),
            )
            rendered_prose = renderer.render(prose, case['slot'], report_labels=True)
            suppressed = renderer.section_claim_lines
        msg = report_mod.assemble_message(ctx, rendered_prose, suppressed_claim_lines=suppressed)
        return msg, msg

    if kind == 'intraday_compact':
        from clawock.harness import intraday_postflight, intraday_preflight, intraday_trigger_prices
        from clawock import prose_claims
        from clawock.decision.plans import plan_holds

        ctx = dict(inputs['ctx'])
        seen_signals = {tuple(pair) for pair in inputs.get('seen_signals', ())}
        movers = [tuple(item) for item in inputs.get('movers', ())]
        card_parts = intraday_preflight.card_inputs(
            signals_detail=ctx.get('signals_detail') or [],
            holding_policies=ctx.get('holding_policies') or {},
            seen_signals=seen_signals,
            p0_lines=inputs.get('p0_lines') or [],
            plan_ctx=ctx.get('plan_context') or {},
            plan_triggers=ctx.get('plan_triggers') or [],
            movers=movers,
            leverage=ctx.get('leverage_legs') or [],
            mover_news=ctx.get('mover_news') or {},
            soft_changes=[],
            first_slot=bool(inputs.get('first_slot', False)),
            active_information=inputs.get('active_information', ''),
            setups=ctx.get('provisional_setups') or {},
            early=inputs.get('early', ''),
            radar=ctx.get('opportunity_radar') or {},
            add_side_reads=ctx.get('add_side_reads') or {},
            health=inputs.get('health') or [],
            debts=inputs.get('debts') or (),
            debts_error=ctx.get('risk_debts_error'),
            compact=True,
            soft_events=inputs.get('soft_events') or [],
            full_holdings=ctx.get('full_holdings') or [],
        )
        raw_block = chat_card.render(
            session_review=ctx.get('session_review'),
            risk_followups=ctx.get('risk_followups'),
            analyzer=ctx.get('analyzer_block') or '',
            **card_parts,
        )
        ctx_re = {**ctx, 'raw_wechat_block': raw_block}
        if not ctx_re.get('trigger_prices'):
            ctx_re['trigger_prices'] = intraday_trigger_prices.trigger_prices(ctx_re)
        prose = inputs.get('prose', '')
        suppressed = None
        rendered_prose = prose
        if prose_claims.enabled(ctx_re) and prose:
            renderer = prose_claims.ClaimRenderer(
                ctx_re,
                receipts=ctx_re.get('compute_receipts', ()),
                plan_holds=plan_holds(ctx_re.get('plan_context')),
            )
            trigger, judgment = intraday_postflight.split_next_trigger(prose)
            trigger = renderer.triggers(trigger, intraday_postflight.NEXT_TRIGGER)
            judgment = renderer.render(judgment, '盘中判断', report_labels=True)
            suppressed = renderer.section_claim_lines
            rendered_prose = '\n'.join(part for part in (judgment, trigger) if part)
        msg = intraday_postflight.assemble_message(
            ctx_re, rendered_prose, suppressed_claim_lines=suppressed,
        )
        wechat = intraday_postflight.render_for_channel(msg, ctx_re, 'wechat')
        telegram = intraday_postflight.render_for_channel(msg, ctx_re, 'telegram')
        return wechat, telegram

    raise ValueError(f'Unsupported golden case kind: {kind!r}')


def lint_golden_fixtures(root: Path | None = None) -> list[LintFinding]:
    """Replay all golden baseline cases and enforce linter rules + golden snapshots."""
    base = _repo_root(root)
    path = base / GOLDENS_REL_PATH
    if not path.exists():
        return [LintFinding(
            rule='golden-baseline',
            location=GOLDENS_REL_PATH,
            message='Golden fixtures file is missing.',
        )]
    payload = json.loads(path.read_text(encoding='utf-8'))
    cases = payload.get('cases') or []
    if not cases:
        return [LintFinding(
            rule='golden-baseline',
            location=GOLDENS_REL_PATH,
            message='Golden fixtures contain zero cases.',
        )]

    findings: list[LintFinding] = []
    intraday_by_market: dict[str, list[tuple[str, str]]] = {'hk': [], 'us': []}
    for case in cases:
        slot = case['slot']
        kind = case['kind']
        wechat, telegram = replay_golden_case(case)
        for ch_name, body in (('wechat', wechat), ('telegram', telegram)):
            findings.extend(lint_rendered_report(body, kind=kind, slot=f'{slot}:{ch_name}'))
        findings.extend(lint_channel_pair(wechat, telegram, kind=kind, slot=slot))
        if wechat != case.get('expected_wechat'):
            findings.append(LintFinding(
                rule='golden-baseline',
                location=f'{slot}:wechat',
                message='Rendered WeChat output drifted from golden snapshot.',
            ))
        if telegram != case.get('expected_telegram'):
            findings.append(LintFinding(
                rule='golden-baseline',
                location=f'{slot}:telegram',
                message='Rendered Telegram output drifted from golden snapshot.',
            ))
        if kind == 'intraday_compact' and case.get('market') in intraday_by_market:
            intraday_by_market[case['market']].append((slot, telegram))

    # Rule 6 cross-market parity across every HK/US golden intraday pair.
    for hk_slot, hk_body in intraday_by_market['hk']:
        for us_slot, us_body in intraday_by_market['us']:
            for f in lint_intraday_market_parity(hk_body, us_body):
                findings.append(LintFinding(f.rule, f.message, f'{hk_slot}<->{us_slot}'))

    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='clawock lint-reports',
        description='Run AST and golden presentation lint rules for cron reports and intraday cards.',
    )
    parser.add_argument('--root', type=Path, default=None,
                        help='Repository root to scan (defaults to checkout owning this module).')
    parser.add_argument('--source-only', action='store_true',
                        help='Run only static AST guards (Rules 1–2); skip golden replay.')
    parser.add_argument('--file', type=Path, default=None,
                        help='Lint one rendered Markdown report file directly.')
    parser.add_argument('--kind', default='scheduled_report',
                        choices=sorted(SECTION_PROFILES),
                        help='Slot profile when linting a single rendered file with --file.')
    parser.add_argument('--json', dest='as_json', action='store_true',
                        help='Emit findings as JSON.')
    args = parser.parse_args(argv)

    findings: list[LintFinding] = []
    if args.file is not None:
        text = args.file.read_text(encoding='utf-8')
        findings.extend(lint_rendered_report(text, kind=args.kind, slot=args.file.name))
    else:
        findings.extend(lint_source_tree(args.root))
        if not args.source_only:
            findings.extend(lint_golden_fixtures(args.root))

    if args.as_json:
        print(json.dumps({
            'ok': not findings,
            'count': len(findings),
            'whitelist_count': len(SEMANTIC_REGEX_WHITELIST),
            'legacy_debt_count': len(LEGACY_DEBT_REGISTRY),
            'findings': [{'rule': f.rule, 'location': f.location, 'message': f.message} for f in findings],
        }, ensure_ascii=False, indent=2))
    elif findings:
        for finding in findings:
            print(f'::error::{finding.format()}', file=sys.stderr)
        print(f'FAIL: {len(findings)} report-lint violation(s)', file=sys.stderr)
    else:
        mode = 'file' if args.file else ('source' if args.source_only else 'source+goldens')
        print(
            f'OK: report-lint passed ({mode}; '
            f'whitelist={len(SEMANTIC_REGEX_WHITELIST)}, legacy_debt={len(LEGACY_DEBT_REGISTRY)})'
        )
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main())
