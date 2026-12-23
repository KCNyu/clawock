#!/usr/bin/env python3
"""
intraday_postflight.py — Mode 7 (intraday) harness postflight.

Validates the LLM-generated intraday check-in.

Usage: `--text-file PATH` (canonical — write the report to a file first, then call
this). Stdin is still accepted for manual runs, but the cron/SKILL path must use
--text-file: heredoc/`<<<` plumbing has repeatedly failed (2026-07-23 10:00 HK:
the model called postflight with no stdin at all, the empty read produced four
misleading content issues, and the run was flagged error even though the retry
delivered fine).

Empty or stale input is reported as `status: input_error` — a plumbing failure,
distinct from `fail` (the report itself is bad). It still exits non-zero: this is
the delivery gate, and a false green is worse than a false red.

Input (the only shape, since #1279): `--context-id` + `--text-file`. The model
writes ONLY the ▎我的看法 prose; assemble_message() prepends the harness-owned
data block at send time, so the block never makes a round trip through the model.

Validates:
  1. ▎我的看法 段必须存在 + 段内容 ≥ 60 字（防敷衍 1 句话）
  2. 总长度闸与 Mode 6 共用 clawock.harness.validation.REPORT_CHAR_LIMITS（防复读死循环，不是写作目标）
  3. 若 preflight should_alert=true：正文须提到至少一个异动票，且（有本交易日未报的 ALERT/WATCH/STOP/TRIM 信号时）至少一个新信号票
  4. 无敷衍 phrases

Note: for every usable preflight context, including a slot whose prose is
rejected, Mode 7 rebuilds dashboard.json and commits only semantic changes. The
commit carries portfolio.json together with the day's snapshot (its byte copy):
the preflight's quote refresh rewrites the book every slot, and leaving it out
kept master's book a generation behind its own snapshot and kept the push-time
money gate from ever running on the busiest write path (#2325). Every slot also updates the local heartbeat ledger, which
the existing single publisher exposes without introducing another git writer.
"""

import argparse
import json
import re
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from functools import partial
from pathlib import Path
from time import monotonic

from clawock import report_metrics
from clawock.harness.intraday_recommendations import checked_message
from clawock.context.intraday_packet import packet_dir
from clawock.harness import risk_notices
from clawock.harness.intraday_trigger_prices import price_number, subject_code, trigger_prices
from clawock.harness.validation import (
    revision_issues,
    Advisory,
    FORBIDDEN_PHRASES,
    PLAN_CONSISTENCY,
    REPORT_CHAR_LIMITS,
    categorize_issues,
    check_identifier_leak,
    check_numeric_claims,
    check_plan_consistency,
    with_compute_receipts,
    check_pipeline_self_reference,
    has_section_marker,
    section_body,
    is_hard_char_limit,
    mentions_ticker,
    postflight_exit_code,
    product_status,
    split_advisory,
    validate_forbidden_phrases,
)
from ._harness_common import (  # noqa: E402
    dashboard_publication_state,
    git_cmd,
    push_with_rebase_retry,
    SIGNAL_LEVELS,
    rebuild_dashboard,
    snapshot_date_for_now,
)
from ._watchdog_common import (  # noqa: E402
    resolve_wechat_target, send_postflight_wechat,
    cosend_telegram as _cosend_telegram, already_delivered,
    delivered_channels, slot_shipped,
    claim_send, log, send_per_policy, send_under_claim,
)

from clawock.workspace import data_plane_only, workspace_root
from clawock import sessions as trading_calendar
from clawock.prose_validation import (
    HARD_DEFECT,
    check_universal_hard_defects,
    has_han_narrative,
    section_prose_lines,
)
from clawock.harness.artifacts import save_rendered
from clawock.safe_io import safe_write_json, safe_write_text

WS = workspace_root()
TMP = WS / 'memory' / '.tmp'

from clawock.automation import cron_heartbeat  # noqa: E402
from clawock.evidence import intraday_information  # noqa: E402
from clawock.automation import delivery_receipts  # noqa: E402
from clawock.harness import chat_card
from clawock import prose_claims
from clawock.decision.plans import plan_holds  # noqa: E402
from clawock.harness import intraday_delta  # noqa: E402
from clawock.harness.intraday_preflight import can_silence  # noqa: E402
from clawock.harness.run_usage import append as run_usage_append  # noqa: E402

send_wechat = partial(send_postflight_wechat, report_gateway=True)
cosend_telegram = partial(_cosend_telegram, report_gateway=True)

# A report file older than this is assumed to be a previous slot's leftover. Kept
# below the 30min slot cadence (and aligned with the already_delivered window) so a
# forgotten write is refused instead of silently re-publishing a stale report.
REPORT_MAX_AGE_MIN = 20

REQUIRED_SECTION = '▎我的看法'
# FORBIDDEN_PHRASES is the one table in `validation`: this file used to carry
# its own copy, which never gained '数据缺失（占位）' and let that placeholder
# ship intraday (#1776).
CRITICAL_KEYWORDS = [PLAN_CONSISTENCY, '缺段标记', '敷衍词', '策略冲突', '策略证据不足', prose_claims.ISSUE]
JUDGMENT_SOFT_LIMIT = 600
JUDGMENT_REVIEW_LIMIT = 900


def load_context(market):
    path = TMP / f'intraday-context-{market}-latest.json'
    if not path.exists():
        return None, f'preflight latest context 不存在: {path.name}'
    try:
        return json.loads(path.read_text()), None
    except Exception as e:
        return None, f'context 解析失败: {e}'


def read_report_text(market, text_file):
    """Return (text, input_error). Plumbing failures never reach validate()."""
    hint = (f'Step 3 应先把 ▎我的看法 散文写入 memory/.tmp/intraday-prose-{market}.md，'
            f'再用 --text-file + --context-id 调用 postflight；'
            f'不要用 heredoc/here-string 重定向喂 stdin')
    if text_file:
        path = Path(text_file)
        if not path.exists():
            return '', f'报告文件不存在: {path} — {hint}'
        age_min = (datetime.now().timestamp() - path.stat().st_mtime) / 60
        if age_min > REPORT_MAX_AGE_MIN:
            return '', (f'报告文件 {path.name} 已 {age_min:.0f} 分钟未更新 '
                        f'(> {REPORT_MAX_AGE_MIN} 分钟上限) — 疑似上一个 slot 的旧报告，'
                        f'拒绝投递；{hint}')
        text = path.read_text()
    else:
        text = sys.stdin.read()

    if not text.strip():
        src = f'--text-file {text_file}' if text_file else 'stdin'
        return '', f'空输入 ({src}) — postflight 没收到任何报告文本；{hint}'
    return text, None


def _skip_shipped_slot(market, slot, issue):
    """A retry of a slot an earlier attempt already delivered: file nothing."""
    print(f'idempotency: intraday {market} {slot} already delivered — this attempt '
          f'files no outcome over it ({issue})', file=sys.stderr)
    marker = delivery_receipts.receipt_path(TMP, 'intraday', market=market)
    _, telegram_done = delivered_channels(marker, slot=slot)
    print(json.dumps({
        'status': 'already_delivered', 'market': market, 'slot': slot,
        'issues': [issue], 'wechat_sent': True, 'telegram_sent': telegram_done,
    }, ensure_ascii=False, indent=2))
    return 0


def input_error(market, err):
    """Exit path for empty/stale/missing input: loud, single-cause, still non-zero."""
    # Attribute the failure to the slot the preflight context was built for, not to
    # whatever slot the wall clock happens to be in now. A run that starts at 10:00
    # and hits empty input at 10:31 would otherwise stamp a phantom 10:30 failure,
    # and the retry that succeeds would mark 10:00 completed — leaving a slot in the
    # health ledger that never actually failed. Context is best-effort here: an
    # input error must still be recorded when the context is missing too.
    ctx, _ = load_context(market)
    hb = (ctx or {}).get('heartbeat') or {}
    # An earlier attempt of this slot already delivered it: that attempt's
    # outcome stands, and this one's broken input is not the slot's (#2961).
    job_name, slot = hb.get('job'), hb.get('slot')
    if not slot:
        job_name, slot = cron_heartbeat.slot_for(market)
    if slot_shipped(TMP, 'intraday', market=market, slot=slot):
        return _skip_shipped_slot(market, slot, err)
    cron_heartbeat.record(market, 'postflight_failed', failure_stage='input',
                          job_name=job_name, slot=slot)
    print(f'error: {err}', file=sys.stderr)
    result = {
        'status':        'input_error',
        'market':        market,
        'time':          datetime.now().strftime('%H:%M'),
        'issues':        [err],
        'wechat_prefix': '',
        'n_chars':       0,
        'wechat_sent':   None,
        'telegram_sent': None,
        'dashboard_published': False,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2


def normalize_intraday_insights(path, generated_at=None, *, written_after=None, output_path=None,
                                context=None, receipts=()):
    """Replace model metadata with the current harness generation timestamp.

    The model owns narrative only. Malformed/missing sidecars are dashboard
    degradation, never a reason to suppress the deterministic market report.
    """
    if not path.exists():
        return False
    try:
        if written_after:
            cutoff = datetime.fromisoformat(str(written_after).replace('Z', '+00:00'))
            # New preflights always carry HKT offset. Older stored contexts may
            # be naive; they cannot provide a trustworthy cutoff.
            if cutoff.tzinfo is not None and path.stat().st_mtime < cutoff.timestamp() - 1:
                raise ValueError('sidecar predates this preflight')
        payload = json.loads(path.read_text())
        if not isinstance(payload, dict):
            raise ValueError('top-level JSON must be an object')
        from clawock.intraday_status import normalize_status
        if prose_claims.enabled(context):
            renderer = prose_claims.ClaimRenderer(context, receipts=receipts)
            payload['status_banner'] = renderer.render(payload.get('status_banner'), '横幅')
            if isinstance(payload.get('movers'), dict):
                payload['movers'] = {ticker: renderer.render(prose, f'异动 {ticker}')
                                     for ticker, prose in payload['movers'].items()}
            if renderer.issues:
                raise ValueError('；'.join(renderer.issues))
            for advisory in renderer.advisories:
                print(advisory, file=sys.stderr)
        canonical = {
            **normalize_status(payload),
            'generated_at': generated_at or datetime.now(timezone.utc).isoformat(
                timespec='seconds').replace('+00:00', 'Z'),
        }
        safe_write_json(str(output_path or path), canonical)
        return True
    except Exception as exc:
        print(f'warn: {path.name} 解析/规范化失败 — dashboard status_banner 将忽略: '
              f'{exc}', file=sys.stderr)
        return False


# Card block 11 (docs/architecture/intraday-agent.md §4): the model's next
# trigger, pulled out of the judgment into one structured, checkable line that
# sits above ▎我的看法. It used to be the last clause of a paragraph
# (「…下一触发：恒科 4,300 / 07226 3.0 / 02208 8.84（已破，待收线对账）」,
# 2026-09-25 14:33), where nothing could check it and kcn had to find it.
NEXT_TRIGGER = '下一触发：'
QUIET_JUDGMENT = re.compile(
    r'无实质性?变化|没(?:有)?(?:实质性?|新)?变化|无新变化|无变化|与上次一致|无新增(?:变化|异动)'
)
JUDGMENT_FLOOR_CHARS = 60


def _honest_quiet(ctx, prose):
    return bool(ctx.get('semantic_unchanged')) and bool(QUIET_JUDGMENT.search(prose or ''))


# Paired bold may wrap the label or the whole standalone line.
_NEXT_TRIGGER_LINE = re.compile(
    r'^[ \t]*(?:\*\*下一触发[ \t]*[:：]\*\*[ \t]*(\S.*?)'
    r'|\*\*下一触发[ \t]*[:：][ \t]*(\S.*?)\*\*'
    r'|下一触发[ \t]*[:：][ \t]*(\S.*?))[ \t]*$', re.MULTILINE)
_NEXT_TRIGGER_ITEM = re.compile(r'[；;]|\s/\s')
_TRIGGER_NUMBER = re.compile(r'(?<![A-Za-z0-9.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?')
_TABLE_TICKER = re.compile(r'^\|\s*([A-Z0-9]{2,6})\s*\|', re.MULTILINE)
# Names a trigger may be about besides the tickers the context carries.
TRIGGER_INDEX_NAMES = ('恒指', '恒生指数', '恒科', '恒生科技', 'HSI', 'HSTECH', '纳指',
                       '纳斯达克', '标普', 'SPX', 'NDX', 'VIX', '组合', '账户')


def _extract_next_trigger(text):
    """Extract `_NEXT_TRIGGER_LINE` payloads only outside Markdown code fences (#4206)."""
    prose_offsets = {offset for offset, _ in section_prose_lines(text)}
    captured = []
    kept = []
    offset = 0
    for raw_line in text.splitlines(keepends=True):
        if offset in prose_offsets:
            match = _NEXT_TRIGGER_LINE.match(raw_line.rstrip('\r\n'))
            if match:
                captured.append(next(v for v in match.groups() if v is not None))
                offset += len(raw_line)
                continue
        kept.append(raw_line)
        offset += len(raw_line)
    return captured, ''.join(kept)


def _collapse_blank_lines(text: str) -> str:
    while '\n\n\n' in text:
        text = text.replace('\n\n\n', '\n\n')
    return text


def split_next_trigger(prose):
    """`(line, prose_without_it)`; `line` is None when the prose has none.

    Every 下一触发 line outside Markdown code fences is pulled out and merged
    into one (items joined by ；), so each item goes through check_next_trigger.
    Taking only the first let a second line reach the card unchecked (#2077);
    matching inside fences turned example code into a trigger line and left an
    empty fence in the card (#4206)."""
    text = prose or ''
    captured, rest = _extract_next_trigger(text)
    if not captured:
        return None, text
    line = NEXT_TRIGGER + '；'.join(captured)
    return line, _collapse_blank_lines(rest.strip('\n'))


def drop_next_trigger(text):
    """The card without its 下一触发 line(s) outside code fences; everything else untouched."""
    raw = text or ''
    captured, rest = _extract_next_trigger(raw)
    if not captured:
        return raw
    return _collapse_blank_lines(rest)


def _context_tickers(ctx):
    names = {row.get('ticker') for row in (ctx.get('full_holdings') or [])}
    names |= {row.get('ticker') for row in (ctx.get('anomalies') or [])}
    names |= {row.get('ticker') for row in
              ((ctx.get('add_side_reads') or {}).get('rows') or [])}
    names |= {row.get('label') for row in
              ((ctx.get('opportunity_radar') or {}).get('rows') or [])}
    names |= set((ctx.get('holding_policies') or {}))
    for block in (ctx.get('raw_wechat_block'), ctx.get('analyzer_block')):
        names |= set(_TABLE_TICKER.findall(block or ''))
    return {str(name) for name in names if name and name != '代码'}


def _subject_prices(ctx, subject):
    recorded = ctx.get('trigger_prices')
    entries = (recorded if recorded is not None else trigger_prices(ctx)).get(subject_code(subject), [])
    levels = {price_number(row['price']) for row in entries}
    current = {price_number(row['price']) for row in entries if row.get('current')}
    return levels, current


def check_next_trigger(prose, ctx):
    """One escalating issue when the 下一触发 line is missing or unverifiable.

    Structured means each item (split on ；/ ` / `) names a subject — a ticker
    in the context or an index — and quotes one level. It must be sourced
    for that subject or within 5% of its current quote. A single issue
    covers all unverifiable items on the line.
    """
    line, _ = split_next_trigger(prose)
    if line is None:
        inline = '下一触发' in (prose or '')
        return [('「下一触发」没有单独成行' if inline else '缺「下一触发」行')
                + '（单独一行：下一触发：<标的> <条件><价位>；…）']
    registered = ctx.get('trigger_prices')
    if registered is None:
        registered = trigger_prices(ctx)
    subjects = sorted(_context_tickers(ctx) | set(registered) | set(TRIGGER_INDEX_NAMES),
                      key=lambda name: (-len(name), name))
    problems = []
    for item in [part.strip() for part in _NEXT_TRIGGER_ITEM.split(line[len(NEXT_TRIGGER):])
                 if part.strip()]:
        # One explicitly named owner per entry. Strip the owner only at the
        # beginning, so a number equal to an HK ticker is still a price.
        subject = next((name for name in subjects
                        if re.match(re.escape(name) + r'(?![A-Za-z0-9])', item, re.I)), None)
        if subject is None:
            problems.append(f'无标的「{item[:16]}」')
            continue
        numbers = [whole + frac for whole, frac in _TRIGGER_NUMBER.findall(item[len(subject):])]
        if not numbers:
            problems.append(f'无价位「{item[:16]}」')
            continue
        if len(numbers) > 1:
            problems.append(f'「{subject}」条目含多个数字，每项只写一个价位，多项请用分号分隔')
            continue
        levels, current = _subject_prices(ctx, subject)
        raw = numbers[0]
        number = price_number(raw)
        if number not in levels and not any(
                abs(number / quote - 1) <= Decimal('0.05') for quote in current):
            problems.append(f'价位无本标的依据或超出当前价 ±5%：{raw}')
    if not problems:
        return []
    return ['「下一触发」无法核对（' + '；'.join(problems[:3]) + '）']


def check_stale_citation(prose, ctx):
    """One escalating issue when prose quotes a pre-session item unlabelled.

    The information lane's morning files are hours old by the US night
    (contract §6); quoted without its time, a 08:10 headline reads as live.
    A sentence that carries a stale item's cited title must
    also carry 「截至」 or 「旧闻」 — the words the item's own `cite` gives.
    """
    titles = [t for t in intraday_information.stale_titles(
        ctx.get('information'), ctx.get('information_full')) if len(t) >= 8]
    live_rows = [row for rows in ((ctx.get('information') or {}).get('live') or {}).values()
                 for row in rows if row.get('stale') is False]
    found = []
    sentences = re.split(r'[。；\n]', prose or '')
    for index, sentence in enumerate(sentences):
        context = sentence + (sentences[index + 1] if index + 1 < len(sentences) else '')
        for title in titles:
            # The cite prints at most 60 characters. Eight-character prefixes
            # collide with unrelated live headlines about the same ticker.
            if title[:60] not in sentence:
                continue
            live_match = any(str(row.get('title') or '')[:60] == title[:60]
                             for row in live_rows)
            if (live_match and re.search(r'\d{2}-\d{2} \d{2}:\d{2} HKT 发布，盘中实时', context)):
                continue
            if not re.search(r'截至|旧闻|早盘前|开盘前', context):
                found.append(title[:12])
    if not found:
        return []
    return [f"引用开盘前旧闻未标时间（{'、'.join(dict.fromkeys(found))}）—— 照抄条目的 cite"]


# Issue classes the model can fix in one rewrite (contract §7). Kept to the
# unambiguous ones: an identifier, the missing/unverifiable 下一触发 line, a
# stale headline without its time, a ▎我的看法 marker that does not open a line.
REVISABLE = ('字段名/内部标识', HARD_DEFECT, '下一触发', '开盘前旧闻', '缺段标记', PLAN_CONSISTENCY, prose_claims.ISSUE)


def claim_revise(market, context_id, issues):
    """True once per context: records that this generation was sent back."""
    if not context_id:
        return False
    generation = packet_dir(TMP, market, context_id)
    if generation.is_dir():
        try:
            with (generation / 'revise.json').open('x', encoding='utf-8') as receipt:
                json.dump({'context_id': context_id, 'issues': issues}, receipt, ensure_ascii=False)
            return True
        except OSError:
            return False
    path = TMP / f'intraday-revise-{market}.json'
    try:
        prior = json.loads(path.read_text())
    except (OSError, ValueError):
        prior = {}
    if prior.get('context_id') == context_id:
        return False
    try:
        safe_write_text(str(path), json.dumps({
            'context_id': context_id, 'issues': issues,
            'at': datetime.now().isoformat(timespec='seconds')}, ensure_ascii=False))
    except OSError:
        return False
    return True


def assemble_message(ctx, prose, *, suppressed_claim_lines=None):
    """Build the delivered check-in from harness-owned data + model-owned prose.

    Mode 7 used to make the deterministic data block round-trip through the LLM:
    preflight put it in the context, the payload ordered the model to retype it
    character for character, and validate() diffed the copy. Mode 6 dropped that
    on 2026-07-24; Mode 7 was left behind and kept paying for it — on 2026-07-28
    00:30 the model padded RKLX's 浮$ cell with one extra space, the strict
    substring check raised a CRITICAL, and the whole ▎我的看法 段 was dropped in
    favour of the bare data block. The table was correct; only its whitespace
    was not.

    Prepending here removes the round trip: the numbers in the delivered message
    come from the context file at send time, so they cannot be paraphrased or
    table-mangled — no copy instruction and no verbatim rule needed. Mode 7 has
    no separate `title`; raw_wechat_block already opens with the titled first
    line, so the block alone is the prefix.
    """
    # Layout contract (intraday_preflight): the data block comes first and the
    # judgment follows the table and the rest of the block (kcn 2026-09-25,
    # after #1863 had moved it above the table: 「表格位置怎么倒置了？」).
    # Block 11 before block 12: the structured 下一触发 line leaves the
    # judgment and sits directly above ▎我的看法.
    trigger, judgment = split_next_trigger(prose)
    block = (ctx.get('raw_wechat_block') or '').strip()
    judgment = (judgment or '').strip()
    if chat_card.WATCH in block.split('\n') or chat_card.ACTION in block.split('\n') \
            or chat_card.CHANGES in block.split('\n'):
        # The sectioned card (chat_card): each 下一触发 item is one more
        # row under 接下来盯, and the model's ▎我的看法 marker becomes the card's
        # own bold heading. 待你处理 already closes the block; it is lifted
        # out and re-appended below the judgment so the message ends with the
        # action items (kcn 2026-12-02).
        block, action_tail = chat_card.split_action_tail(block)
        if trigger:
            items = [item.strip() for item in _NEXT_TRIGGER_ITEM.split(trigger[len(NEXT_TRIGGER):])
                     if item.strip()]
            block = chat_card.add_watch_rows(block, [chat_card.bullet(chat_card.trigger_text(i))
                                                         for i in items])
        head, marker, body = judgment.partition(REQUIRED_SECTION)
        if marker:
            rendered_body = chat_card.format_intraday_judgment(
                body,
                plan_context=ctx.get('plan_context'),
                holding_policies=(None if ctx.get('holding_policies_error')
                                  else ctx.get('holding_policies')),
                risk_followups=ctx.get('risk_followups'),
                risk_debts=(None if ctx.get('risk_debts_error')
                            else ctx.get('risk_debts')),
                suppressed_claim_lines=suppressed_claim_lines,
            )
            judgment = '\n'.join(p for p in (head.strip(), chat_card.JUDGMENT, rendered_body) if p)
        return chat_card.health_footer('\n\n'.join(p for p in (block, judgment, action_tail) if p))
    parts = [block, trigger or '', judgment]
    return '\n\n'.join(p for p in parts if p)


WECHAT_BOLD = '**'


def _bold_cell(cell):
    body = cell.strip()
    if not body:
        return cell
    lead, trail = cell[:len(cell) - len(cell.lstrip())], cell[len(cell.rstrip()):]
    return f'{lead}{WECHAT_BOLD}{body}{WECHAT_BOLD}{trail}'


def render_for_channel(message, ctx, channel):
    """The card as one channel shows it (contract §4, channels).

    WeChat renders markdown bold inside a table, so the rows the `↑` line
    names as new move/trigger (`card_marks.new`) are bolded cell by cell there, except that the compact changes table
    highlights just the code.
    Telegram shows the table as a fixed-width block where `**` would be
    literal and break the alignment, so it always gets the plain card. Bold is
    the only difference: with `**` removed the two payloads are equal, and a
    table cell's text never changes.
    """
    rows = set(((ctx or {}).get('card_marks') or {}).get('new') or [])
    if channel != 'wechat' or not rows:
        return message
    out = []
    marked = observations = False
    for line in message.splitlines():
        stripped = line.strip()
        cells = line.split('|')
        table_row = stripped.startswith('|') and stripped.endswith('|') and len(cells) > 2
        if not table_row:
            observations = False
        elif cells[2].strip() == chat_card.OBSERVATION_HEADER:
            observations = True
        # A blank code continues the preceding observation in the same table.
        if not table_row or cells[1].strip():
            marked = table_row and cells[1].strip() in rows
        if marked and observations:
            cells[1] = _bold_cell(cells[1])
            line = '|'.join(cells)
        elif marked:
            line = '|'.join([cells[0], *[_bold_cell(c) for c in cells[1:-1]], cells[-1]])
        out.append(line)
    return '\n'.join(out)


def _length_warnings(text, model_text):
    """Soft length findings published as counts and thresholds."""
    warnings = {}
    chars = len(model_text)
    if chars > JUDGMENT_SOFT_LIMIT:
        limit = JUDGMENT_REVIEW_LIMIT if chars > JUDGMENT_REVIEW_LIMIT else JUDGMENT_SOFT_LIMIT
        warnings['judgment'] = {'chars': chars, 'limit': limit}
    chars = len(text)
    if REPORT_CHAR_LIMITS['soft'] < chars <= REPORT_CHAR_LIMITS['hard']:
        warnings['report'] = {'chars': chars, 'limit': REPORT_CHAR_LIMITS['soft']}
    return warnings


def required_signal_tickers(ctx):
    """Signal tickers the alert contract asks this generation's prose to name.

    Shared by validate() and the writer authoring hint so the model sees the same
    requirement the gate enforces.
    """
    seen_signals = intraday_delta.seen_signal_identities(
        ctx.get('semantic_state') or {}, ctx.get('prior_semantic_state') or {})
    # A STOP on a name today's plan holds is not one of today's questions
    # (`chat_card.stop_is_action`): the card prints it 「计划持有」 and any
    # owed hard stop under 欠着的账, and Mode 7 tells the model not to
    # restate either. Demanding it in prose put 🟠 on 25 cards in two weeks,
    # all but one for RKLX's 100-day hard stop on the first US slot.
    held = plan_holds(ctx.get('plan_context'))
    return [
        row.get('ticker') for row in (ctx.get('signals_detail') or [])
        if row.get('ticker') and str(row.get('level', '')).upper()
        in SIGNAL_LEVELS
        and (row.get('level'), row.get('ticker')) not in seen_signals
        and not (str(row.get('level', '')).upper() == 'STOP'
                 and row.get('ticker') in held)
    ]


def validate(text, ctx, model_text, *, action_lines=()):
    """Validate the delivered check-in.

    `text` is what gets sent; `model_text` is the part the MODEL wrote — the prose
    alone. The content rules — 我的看法 段, anomaly mention, forbidden phrases,
    numeric claims — MUST run against model_text, never the assembled body. The
    prepended block itself contains the anomaly tickers and section-looking tokens,
    so checking the body would let prose that names none of the movers pass because
    the table does. Only the length limit is a property of the assembled body.
    (Same split as report_postflight.validate — see its docstring.)

    Three tiers, and which one a rule sits in is deliberate:

    - critical (`CRITICAL_KEYWORDS`, hard length): the report fails outright;
    - escalating: counted against `warn_max` — the alert-slot rules (anomaly and
      signal tickers must be named in prose) live here, because naming what
      fired is what an alert slot is for, and so do context field names in the
      prose (an identifier is never trading language);
    - advisory: logged, never counted — secondary reads such as
      plan triggers and add-side verdicts, numeric provenance, pipeline jargon.

    `fail` is never silence: it delivers the fail-closed data block with a
    banner (#135). Moving a rule to a looser tier is a policy change, not a
    consistency fix (#1635).
    """
    issues = []
    checked = model_text
    # The 下一触发 line is its own block; the judgment's floor is measured
    # without it.
    _, judgment = split_next_trigger(checked)

    # The marker must open a line; named inside a sentence it is prose (#2049).
    if not has_section_marker(checked, REQUIRED_SECTION):
        issues.append(f'缺段标记 "{REQUIRED_SECTION}"')
    else:
        prose = section_body(judgment, REQUIRED_SECTION)
        if prose_claims.enabled(ctx):
            if not has_han_narrative(prose, structured=prose_claims.typed(ctx)):
                issues.append(f'缺段标记 "{REQUIRED_SECTION}" 的正文须说明本档变化、关注条件或数据缺口')
        elif len(prose) < JUDGMENT_FLOOR_CHARS and not _honest_quiet(ctx, prose):
            issues.append(
                f'"{REQUIRED_SECTION}" 段仅 {len(prose)} 字，太敷衍 '
                f'(< {JUDGMENT_FLOOR_CHARS} 软下限)；需引用具体票 + 一行判断'
            )

    # Judgment length measures the model slot. The channel limit measures
    # the complete card, including the harness-owned table.
    for kind, warning in _length_warnings(text, checked).items():
        label = '判断段' if kind == 'judgment' else '报告'
        issues.append(f'{label}长度 {warning["chars"]} 字 > {warning["limit"]} 软上限 (warn)')
    hard = REPORT_CHAR_LIMITS['hard']
    if len(text) > hard:
        issues.append(f'报告长度 {len(text)} 字 > {hard} 上限')

    # Two independent requirements, not a fallback chain. An alert slot can
    # carry anomalies AND signals; the signal check used to live in an `elif`
    # under "no anomalies", so naming one mover let every STOP/ALERT line go
    # unmentioned (#1630). Only unseen signal identities need new prose; the
    # card keeps delivered signals in its standing-state block (#2829).
    prose_only = '\n'.join(line for _, line in section_prose_lines(checked))
    if ctx.get('should_alert'):
        anomaly_tickers = [a['ticker'] for a in ctx.get('anomalies', [])]
        mentioned = [t for t in anomaly_tickers if mentions_ticker(prose_only, t)]
        if anomaly_tickers and not mentioned:
            issues.append(f'should_alert=true 但报告未提任何异动票 ({", ".join(anomaly_tickers)})')
        signal_tickers = required_signal_tickers(ctx)
        if signal_tickers and not any(
                mentions_ticker(prose_only, ticker) for ticker in signal_tickers):
            issues.append(
                'should_alert=true 但报告未提任何信号票 '
                f'({", ".join(signal_tickers[:3])})')

    # 加仓侧的读数 (#755)。它的三条输入(异动/机会雷达/早期趋势)以前全都算好了却从没
    # 进过正文,所以模板加了要求之后必须配一条闸——否则就是又一个「写了没人写」。
    # advisory:它只能提醒漏写,不许把一份已经可发的报告变成不发
    # (feedback-detect-but-never-silence)。
    # 计划触发线已破却一个字没写 (2026-09-07)。那天 00100 的 ≥365 减仓线被打穿
    # 7.7%,八个槽的正文一句没提;块里已经印了那一行,这条闸管的是正文有没有认。
    # 与加仓侧同档:advisory —— 只提醒漏写,不许把一份已经可发的报告变成不发
    # (feedback-detect-but-never-silence)。
    trigger_rows = ctx.get('plan_triggers') or []
    if trigger_rows and not any(mentions_ticker(prose_only, row.get('ticker')) for row in trigger_rows):
        named = '/'.join(
            f"{row['ticker']} {report_metrics.compact_num(row['condition_price'])}"
            for row in trigger_rows[:3])
        issues.append(Advisory(f'计划触发线已破但报告一个都没写 ({named})'))

    add_rows = (ctx.get('add_side_reads') or {}).get('rows') or []
    if add_rows and not any(mentions_ticker(prose_only, row.get('ticker')) for row in add_rows):
        verdicts = '/'.join(f"{row['ticker']} {row['verdict']}" for row in add_rows[:3])
        issues.append(Advisory(f'加仓侧读数非空但报告一个都没写 ({verdicts})'))

    if not prose_claims.typed(ctx):
        issues.extend(validate_forbidden_phrases(checked, FORBIDDEN_PHRASES))

    # Older contexts still carry authored amounts, trigger lines and citations.
    structured = prose_claims.enabled(ctx)
    numeric_context = ctx if structured else with_compute_receipts(ctx, WS)
    issues.extend(check_numeric_claims(checked, numeric_context))
    if not structured:
        issues.extend(check_next_trigger(checked, ctx))
        issues.extend(check_stale_citation(checked, ctx))

    # 管线术语 —— advisory，见 check_pipeline_self_reference
    issues.extend(check_pipeline_self_reference(checked))
    # 字段名/枚举值 —— escalating，见 check_identifier_leak (2026-09-25 14:33
    # 「semantic_unchanged」原样印进正文、上面那条词表没拦住)
    issues.extend(check_identifier_leak(checked))
    # 跨入口通用硬伤（裸内部 ID / 逾期缺「天」 / 同段重复引用）—— escalating + revisable
    issues.extend(check_universal_hard_defects(checked, label='判断段', structured=prose_claims.typed(ctx)))

    issues.extend(check_plan_consistency(checked, ctx, intraday=True, action_lines=action_lines))

    return issues


def prepare_prose(ctx, model_text, workspace):
    """Resolve and validate the author's prose using its own context."""
    issues, receipts, action_lines, suppressed_claim_lines = [], (), (), None
    if prose_claims.enabled(ctx):
        receipts = with_compute_receipts(ctx, workspace).get('compute_receipts', ())
        renderer = prose_claims.ClaimRenderer(
            ctx, receipts=receipts, plan_holds=plan_holds(ctx.get('plan_context')))
        trigger, judgment = split_next_trigger(model_text)
        trigger = renderer.triggers(trigger, NEXT_TRIGGER)
        authored = judgment
        judgment = renderer.render(authored, '盘中判断', report_labels=True)
        action_lines = [*renderer.action_lines, *([trigger] if trigger else [])]
        suppressed_claim_lines = renderer.section_claim_lines
        body = section_body(authored, REQUIRED_SECTION)
        # A changed judgment must ground itself in this generation. An unchanged
        # slot may keep the prior view without a token, but it still cannot carry
        # unbound numbers or sourced claims: those need a same-generation reference.
        if prose_claims.typed(ctx) and not has_han_narrative(body, structured=True):
            issues.append(f'{prose_claims.ISSUE} 缺少独立判断正文，事实字段不计入正文')
        if ctx.get('full_holdings'):
            refs = prose_claims.resolved_in(body, renderer)
            if not refs:
                if ctx.get('semantic_unchanged'):
                    unbound = () if prose_claims.typed(ctx) else prose_claims.unbound_claims(body)
                    if unbound:
                        issues.append(
                            f'{prose_claims.ISSUE} 语义未变且无引用的判断含'
                            f'{unbound[0]}，请改用本代引用或删去具体读数/来源'
                        )
                else:
                    issues.append(f'{prose_claims.ISSUE} 盘中判断需引用本代标的、变化或数据缺口')
        model_text = '\n'.join(part for part in (judgment, trigger) if part)
        issues.extend([*renderer.issues, *renderer.advisories])
    text = (assemble_message(ctx, model_text, suppressed_claim_lines=suppressed_claim_lines)
            if suppressed_claim_lines is not None else assemble_message(ctx, model_text))
    issues.extend(validate(text, ctx, model_text, action_lines=action_lines))
    return text, model_text, issues, receipts


def categorize(issues):
    return categorize_issues(
        issues, CRITICAL_KEYWORDS, warn_max=2, extra_critical=is_hard_char_limit,
    )


def delivery_marker_payload(ctx, *, ts, sent_ok, tg_ok, first_line, market, out,
                            delivery_state='delivered', wechat_message=None, telegram_message=None):
    """Build the watchdog marker with the preflight slot as its identity.

    `delivery_state` distinguishes a full report from the fail-closed data block
    (#135): both are real deliveries — the watchdog must not re-send either —
    but only one of them carried the model's prose.

    `context_id` and `context_generated_at` name the preflight invocation this
    body was built from. Without them the only link back to the delivered report
    was its first line, which carries the generation minute — so when openclaw
    auto-retried a run that had already delivered, the retry's preflight rewrote
    the context, the first lines disagreed, and the watchdog mirrored a report kcn
    already had (#458, 2026-08-10 HK 10:30 and 11:30). Mode 6's marker has carried
    both fields since 2026-08-03; Mode 7's context always had them and threw them
    away here.
    """
    heartbeat = ctx.get('heartbeat') or {}
    return delivery_receipts.build_receipt(
        ts=ts, sent_ok=sent_ok, tg_ok=tg_ok, out=out,
        first_line=first_line,
        market=market,
        job=heartbeat.get('job'),
        slot=heartbeat.get('slot'),
        context_id=ctx.get('context_id'),
        context_generated_at=ctx.get('generated_at'),
        delivery_state=delivery_state,
        **delivery_receipts.failed_wechat_body(sent_ok, wechat_message),
        **delivery_receipts.failed_wechat_failure(sent_ok, out),
        **delivery_receipts.failed_telegram_body(tg_ok, telegram_message),
    )


@contextmanager
def _timed(timings, stage):
    started = monotonic()
    try:
        yield
    finally:
        timings[stage] = round(monotonic() - started, 3)


def publish_data_plane(market, *, timings=None):
    """Publish deterministic dashboard outputs, returning status, published, and push diagnostics."""
    if timings is None:
        timings = {}
    try:
        with _timed(timings, 'dashboard_build'):
            ok, _ = rebuild_dashboard()
        publication_state = dashboard_publication_state(WS)
        if data_plane_only():
            if ok:
                return 'published', True, None
            return ('publish_failed' if publication_state == 'published' else publication_state), False, None
        # No dashboard outputs here: #314 untracked them, and `git add` on a
        # gitignored path fails rather than skipping, which would abort the
        # snapshot commit too. The book is written atomically (`mutate_json`),
        # so a refresh landing between the snapshot and this commit only makes
        # the committed book newer than the snapshot, never torn.
        with _timed(timings, 'runtime_commit'):
            paths = ['portfolio.json', 'logs/dashboard_build_status.json']
            snap = snapshot_date_for_now()
            if snap:
                paths.append(f'memory/snapshots/{snap}.json')
            added, _ = git_cmd('add', '--', *paths)
            if not added:
                return 'git_add_failed', False, None
            msg = (
                f"dashboard: intraday refresh "
                f"({market} {datetime.now().strftime('%H:%M HKT')})"
            )
            committed, _ = git_cmd('commit', '-m', msg, '--', *paths)
            if not committed:
                # "Nothing staged" and "commit rejected" both exit non-zero, and git
                # words the first by whatever else is dirty in the checkout, so the
                # index is asked (0 = no diff). Only this branch asks, and it never
                # reaches the push: the path that does push stays at the two git
                # steps `run_budgets.POST_DELIVERY_STEPS` charges (#2608).
                clean, _ = git_cmd('diff', '--cached', '--quiet', '--', *paths)
                if clean:
                    return ('current' if ok else publication_state), False, None
                return 'commit_failed', False, None
        with _timed(timings, 'runtime_push'):
            pushed, detail = push_with_rebase_retry(keep_failure_log=True)
        if not pushed:
            return 'committed_local', False, detail
        # The status file must reach master even when the data-plane push failed;
        # otherwise the off-host health check keeps reading the previous green
        # record. Report the actual public outcome after that diagnostic commit.
        return ('published' if ok else publication_state), ok, None
    except Exception as exc:
        print(f'warn: dashboard auto-publish failed: {exc}', file=sys.stderr)
        return 'publish_failed', False, None


def finish_no_change(ctx, args, *, shipped=False, allow_soft_review=False):
    if args.context_id != ctx.get('context_id') or not can_silence(
            ctx, allow_soft_review=allow_soft_review):
        return input_error(args.market, 'no_change context 不匹配或健康闸未通过')
    timings = {}
    if data_plane_only():
        ok, detail = rebuild_dashboard(defer=True)
        data_plane_status, dashboard_published, push_detail = (
            ('deferred', False, None) if ok else ('publish_failed', False, detail))
    else:
        data_plane_status, dashboard_published, push_detail = publish_data_plane(
            args.market, timings=timings)
    if data_plane_status not in {'published', 'current', 'deferred'}:
        detail = f' ({push_detail})' if push_detail else ''
        return input_error(args.market, f'no_change dashboard 发布失败: {data_plane_status}{detail}')
    try:
        if not intraday_delta.persist_delivered_state(WS, ctx):
            return input_error(args.market, 'no_change 语义游标未写入')
    except OSError as exc:
        return input_error(args.market, f'no_change 语义游标写入失败: {exc}')
    heartbeat = ctx.get('heartbeat') or {}
    if shipped:
        # A retry after the delivering attempt persisted its cursor reads as
        # "unchanged". Its quiet marker would overwrite the delivery receipt,
        # and its heartbeat would file the delivered slot as no send owed.
        return _skip_shipped_slot(args.market, heartbeat.get('slot'), 'no_change on a retry')
    marker = delivery_receipts.receipt_path(TMP, 'intraday', market=args.market)
    first = (ctx.get('raw_wechat_block') or '').splitlines()
    try:
        safe_write_text(str(marker), json.dumps(delivery_marker_payload(
            ctx, ts=int(datetime.now().timestamp() * 1000), sent_ok=None,
            tg_ok=None, first_line=first[0] if first else '',
            market=args.market, out='healthy semantic no_change',
            delivery_state='no_change'), ensure_ascii=False))
    except OSError as exc:
        return input_error(args.market, f'no_change marker 写入失败: {exc}')
    with _timed(timings, 'heartbeat_record'):
        cron_heartbeat.record(args.market, 'no_change',
                              job_name=heartbeat.get('job'), slot=heartbeat.get('slot'),
                              should_alert=False, reasoning_invoked=allow_soft_review,
                              dashboard_published=dashboard_published,
                              data_plane_status=data_plane_status)
    print(json.dumps({
        'status': 'no_change', 'market': args.market, 'mode': 'no_change',
        'wechat_sent': None, 'telegram_sent': None,
        'dashboard_published': dashboard_published,
        'data_plane_status': data_plane_status,
        'heartbeat': {'job': heartbeat.get('job'), 'slot': heartbeat.get('slot'),
                      'state': 'no_change'},
        'timings_seconds': timings,
    }, ensure_ascii=False, indent=2))
    return 0


def _card_error(ctx, args):
    active_id = (ctx or {}).get('context_id')
    if not active_id or args.context_id != active_id:
        # Never file a stale attempt's failure against the replacement slot.
        print(json.dumps({'status': 'input_error', 'context_id': args.context_id,
                          'issues': ['data-only generation mismatch'],
                          'wechat_sent': None, 'telegram_sent': None}))
        return 2
    if (ctx.get('status') != 'ok'
            or not (ctx.get('raw_wechat_block') or '').strip()
            or ctx.get('delivery_mode') not in ('full_delta', 'review_candidate')
            or ctx.get('market') != args.market):
        return input_error(args.market, 'data-only requires a current, nonempty intraday card')
    try:
        stamp = datetime.fromisoformat(ctx['generated_at'])
        age = datetime.now().timestamp() - stamp.timestamp()
    except (ValueError, TypeError, KeyError, OverflowError):
        return input_error(args.market, 'missing intraday generation time')
    if not 0 <= age <= REPORT_MAX_AGE_MIN * 60:
        return input_error(args.market, 'expired intraday generation')
    return None


def main(argv=None):
    started = monotonic()
    timings = {}
    parser = argparse.ArgumentParser()
    parser.add_argument('--market', choices=['hk', 'us'], required=True)
    parser.add_argument('--text-file',
                        help='report text file (canonical path; stdin only for manual runs)')
    parser.add_argument('--artifact-file', type=Path)
    parser.add_argument('--data-only', action='store_true')
    parser.add_argument('--context-id', required=True,
                        help='the context_id printed by intraday_preflight; must equal '
                             'the context on disk. The file holds ONLY the ▎我的看法 '
                             'prose and the harness prepends the data block.')
    args = parser.parse_args(argv)

    # A matching preflight that started before an early close may finish
    # after it. A closed sentinel has no context_id and cannot use this path.
    ctx, err = load_context(args.market)
    text_path = Path(args.text_file).resolve() if args.text_file else None
    active_id = (ctx or {}).get('context_id')
    generation = packet_dir(TMP, args.market, active_id) if active_id else None
    scoped = text_path is not None and text_path.parent.parent == TMP / 'intraday-packets'
    authoring = ctx and ctx.get('delivery_mode') not in {'no_change', 'unchanged_receipt'}
    scoped = scoped or bool(authoring and generation and generation.is_dir())
    if args.data_only:
        error = _card_error(ctx, args)
        if error is not None:
            return error
    if scoped and not args.data_only and (active_id != args.context_id or text_path != generation
                   / f'intraday-prose-{args.market}.md'):
        print(json.dumps({'status': 'input_error', 'context_id': args.context_id,
                          'issues': ['prose path or context_id does not match the active generation'],
                          'wechat_sent': None, 'telegram_sent': None,
                          'dashboard_published': False, 'data_plane_status': 'unavailable'}))
        return 2
    started_at = None
    if ctx and ctx.get('context_id') == args.context_id:
        try:
            started_at = datetime.fromisoformat(ctx.get('generated_at'))
        except (TypeError, ValueError):
            pass
    closed = trading_calendar.intraday_closed_reason(args.market, started_at=started_at)
    if closed:
        market_cn = '港股' if args.market == 'hk' else '美股'
        result = {'status': 'market_closed', 'market': args.market, 'reason': closed,
                  'wechat_sent': False, 'wechat_prefix': '',
                  'issues': [f'{market_cn}{closed}，跳过投递+publish']}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if ctx is None:
        job_name, slot = cron_heartbeat.slot_for(args.market)
        if slot_shipped(TMP, 'intraday', market=args.market, slot=slot):
            return _skip_shipped_slot(args.market, slot, err)
        cron_heartbeat.record(
            args.market, 'postflight_failed', failure_stage='context_load',
            job_name=job_name, slot=slot,
        )
        result = {
            'status': 'fail',
            'issues': [err],
            'wechat_prefix': '',
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2

    # Asked before this run can send: see slot_shipped.
    shipped = slot_shipped(TMP, 'intraday', market=args.market,
                           slot=(ctx.get('heartbeat') or {}).get('slot'))
    if ctx.get('delivery_mode') == 'no_change':
        return finish_no_change(ctx, args, shipped=shipped)

    if not args.data_only and ctx.get('delivery_mode') == 'review_candidate':
        selection, selection_error = read_report_text(args.market, args.text_file)
        if selection_error:
            return input_error(args.market, selection_error)
        if selection.strip() == 'SILENT':
            return finish_no_change(ctx, args, shipped=shipped, allow_soft_review=True)

    if authoring and not args.data_only and prose_claims.archive_only(ctx):
        error = _card_error(ctx, args)
        if error is not None:
            return error
        args.data_only = True

    receipt_only = args.data_only or ctx.get('delivery_mode') == 'unchanged_receipt'
    if receipt_only:
        # No model prose exists on this path.  Requiring a dummy text file would
        # turn the cheapest healthy slot back into tool churn and stale-file risk.
        text, in_err = (ctx.get('raw_wechat_block') or '').strip(), None
    else:
        text, in_err = read_report_text(args.market, args.text_file)
    if in_err:
        return input_error(args.market, in_err)

    # ── Generation gate (prose mode only) ────────────────────────────────────
    # The model echoes the context_id it wrote against. A mismatch means the
    # context on disk was replaced after the prose was written — the agent ran
    # preflight a second time mid-turn. Assembling fresh numbers under stale
    # prose would produce an internally contradictory check-in that LOOKS clean,
    # so refuse to assemble and fall through to the data-block-only path.
    stale_generation = (
        not receipt_only and args.context_id != ctx.get('context_id')
    )

    validation_started = monotonic()
    # Keep the model's own text for the content rules; assemble the delivered
    # body separately, so the prepended block never satisfies a rule on the
    # model's behalf.
    model_text = '' if args.data_only else text
    issues = []
    receipts = ()
    if stale_generation:
        issues = [f'context_id 不匹配: 模型基于 {args.context_id}，当前 context 是 '
                  f'{ctx.get("context_id")} — 散文与数据不同代，拒绝拼装']
    elif receipt_only:
        text = (ctx.get('raw_wechat_block') or '').strip()
    else:
        text, model_text, issues, receipts = prepare_prose(ctx, model_text, WS)
    status = 'fail' if stale_generation else categorize(issues)
    length_warnings = ({} if stale_generation or receipt_only
                       else _length_warnings(text, model_text))

    timings['validation'] = round(monotonic() - validation_started, 3)

    # ── Revise once (contract §7) ───────────────────────────────────────────
    # A rule the model keeps breaking becomes a gate, and a gate that only
    # prints a banner leaves the breach on kcn's card: field names leaked into
    # 14 of 17 judgments on 2026-09-24/25. For the classes the model can fix
    # itself, postflight hands the findings back once, sends nothing, and the
    # model rewrites and calls again; the second call always delivers (with
    # its banner if still broken). Never on a slot already delivered, never
    # twice for one context.
    revisable = [issue for issue in split_advisory(issues)[0]
                 if any(key in issue for key in REVISABLE)]
    this_slot_marker = delivery_receipts.receipt_path(TMP, 'intraday', market=args.market)
    if (revisable and not receipt_only and not stale_generation
            and not already_delivered(this_slot_marker, within_ms=20 * 60 * 1000,
                                      slot=(ctx.get('heartbeat') or {}).get('slot'))
            and claim_revise(args.market, ctx.get('context_id'), revisable)):
        print(json.dumps({
            'status': 'revise', 'market': args.market, 'issues': revisable,
            'revision_issues': revision_issues(revisable),
            'wechat_sent': None, 'telegram_sent': None,
            'timings_seconds': timings,
            'instruction': ('按 issues 改写 prose 文件（只改被指出的地方），再用同一条 postflight '
                            '命令调用一次；只要求改这一次，第二次无论结果都会投递。不要重跑 preflight。' + prose_claims.LINE_RULE),
        }, ensure_ascii=False, indent=2))
        return 0

    # Step 2.5 sidecar liveness (warn-only, stderr — NOT in the WeChat report):
    # the dashboard status banner went dark 06-04→06-10 when a payload rewrite
    # dropped Step 2.5 and nothing noticed for 6 days. A missing narrative
    # sidecar must never block/clutter the report (kcn: no per-cron alerts),
    # but it should leave a visible trace in the cron run log + result JSON.
    sidecar_date = ctx.get('date')
    try:
        datetime.strptime(str(sidecar_date), '%Y-%m-%d')
    except (TypeError, ValueError):
        sidecar_date = datetime.now().strftime('%Y-%m-%d')
    insights_path = TMP / f'intraday-insights-{sidecar_date}.json'
    # A receipt has no new model judgement.  Re-normalizing yesterday's file
    # would stamp old prose with the current UTC time and make it look fresh.
    author_sidecar = text_path.with_name(insights_path.name) if scoped and text_path else insights_path
    insights_written = (False if receipt_only or stale_generation else normalize_intraday_insights(
        author_sidecar, written_after=ctx.get('generated_at'), output_path=insights_path,
        context=ctx, receipts=receipts))
    if not insights_written and not receipt_only:
        print(f'warn: {insights_path.name} 缺失或不可用 — dashboard status_banner 将过期隐藏 '
              f'(SKILL Mode 7 Step 2.5 / cron payload Step 2.5)', file=sys.stderr)

    # Validation diagnostics stay in the run result and stage counters.
    escalating, advisories = split_advisory(issues)
    # What shipped, not what the checker noticed — see product_status (#1076).
    if args.data_only:
        status = 'warn'
    product = 'warn' if args.data_only else product_status(status, escalating)
    # A 下一触发 problem that survived the revise is a model miss, not news for
    # kcn: an unsourced level is cut from the card instead of printed under a
    # banner explaining why it cannot be trusted (kcn 2026-10-19). The issue
    # stays in `issues`, the status and the ledger.
    if status == 'warn' and any('下一触发' in issue for issue in escalating):
        text = assemble_message(ctx, drop_next_trigger(model_text))
    wechat_prefix = ''  # Keep validation details in the receipt only.

    # ── WeChat delivery (decoupled from the cron's announce) ──────────────────
    # The cron's announce fires at the END of a long agent turn using a token
    # captured at turn START → expires mid-turn (#61174) → silent drop. We instead
    # send here, in a short-lived `openclaw message send` that grabs a FRESH token
    # (the path kcn confirmed lands when announce didn't). The 3 intraday crons run
    # --no-deliver so this is the SOLE send → no double, no long-turn drop. We
    # record the real send result to a marker so intraday_watchdog only re-sends on
    # a CONFIRMED failure (never doubles a report that went out here).
    delivery_started = monotonic()
    wechat_sent = None
    # Why the WeChat leg did not land, when it did not. `wechat_sent=false` is
    # what a health surface counts; without the reason next to it, a channel
    # that is DOWN and a channel that drops one now and then are the same row
    # (#1231 made exactly this argument for the Telegram co-send).
    send_out = ''
    tg_ok = None
    # Set when claim_send refuses this process the send right: it then has no
    # evidence about whether delivery happened and must not file a
    # primary_delivery verdict over the concurrent holder's (#1006).
    send_claim_declined = False
    marker = delivery_receipts.receipt_path(TMP, 'intraday', market=args.market)
    # Idempotency: if openclaw auto-retried this run (post-turn summary-gen failure),
    # the report already went out on the prior attempt — skip the re-send. Intraday's
    # marker is per-market, so use a 20min window (< the 30min slot cadence, > the
    # few-min retry gap) to tell a retry from the next legit slot. See already_delivered.
    # The window is not enough on its own — a slot that landed late leaves a
    # marker still inside it when the next slot's postflight runs — so the
    # marker's slot must also be this context's slot (#1555).
    # WeChat and Telegram are judged separately (2026-09-17): a retry after a slot
    # that landed only Telegram re-sends WeChat alone.
    delivered_this_run = False
    rendered = {}
    this_slot = (ctx.get('heartbeat') or {}).get('slot')
    _, telegram_done = delivered_channels(
        marker, within_ms=20 * 60 * 1000, slot=this_slot)
    # Re-read at send time: a concurrent attempt may have finished since.
    retry_of_shipped = already_delivered(marker, within_ms=20 * 60 * 1000, slot=this_slot)
    raw_block = (ctx.get('raw_wechat_block', '') or '').strip()
    data_plane_ready = ctx.get('status') == 'ok' and bool(raw_block)
    publication = None
    if data_plane_only():
        publication = (publish_data_plane(args.market, timings=timings) if data_plane_ready
                       else ('unavailable', False, None))
    publication_blocked = publication is not None and publication[0] not in {'published', 'current'}
    if retry_of_shipped:
        print('idempotency: intraday already delivered this slot — skip re-send', file=sys.stderr)
        wechat_sent = True
        tg_ok = telegram_done
    elif publication_blocked:
        wechat_sent, send_out = False, publication[2] or publication[0]
    else:
        # Fail-closed, not silent (#135). A rejected report used to send nothing
        # at all, leaving a market slot indistinguishable from a dead cron until
        # the watchdog mirrored a block to Telegram 10-40 minutes later. Deliver
        # the harness-owned data block instead — every number in it is
        # trustworthy by construction — and drop the prose that failed. Same
        # shape as report_postflight's fail-closed body selection.
        block_first = raw_block.splitlines()
        block_first = block_first[0] if block_first else ''
        body = raw_block if status == 'fail' else text
        if body and (args.data_only or status == 'fail'):
            body += '\n\n' + chat_card.MISSING_VIEW
        elif body and receipt_only:
            body += '\n\n' + chat_card.JUDGMENT + '\n本档无新变化，未另作判断。'
        if status == 'fail' and not raw_block:
            # Nothing trustworthy to deliver: the banner alone is the scary empty
            # send this harness already fixed once (2026-06-17). Leave it to the
            # watchdog rather than push a message with no content.
            print('warn: validation failed and the context carries no data block — '
                  'nothing sent, watchdog owns this slot', file=sys.stderr)
        else:
            body = chat_card.health_footer(checked_message(WS, ctx, body))
            message = (wechat_prefix + body).strip()
            # Same two-line footer as direct chat, appended after validation and
            # stored in the marker so a backstop re-send keeps it. No live run
            # (manual/dry) means no footer, never a zero placeholder.
            message = run_usage_append(
                message, job=(ctx.get('heartbeat') or {}).get('job'))
            # Same race as #508 on the report path: the marker is written only
            # after both sends return, so a second postflight started inside
            # that window sees "not delivered" and doubles the slot. The claim
            # is taken before the send.
            #
            # Named with this slot (#1742), the same one the marker is matched
            # on (#1555): per-market alone, a claim this slot's crashed sender
            # left behind was indistinguishable from the previous slot's, and
            # the next watchdog announced a WeChat delivery it could not confirm
            # for a send that had never started. The staleness window stays at
            # 20min — shorter than the 30min slot, so a same-slot retry after a
            # dead holder is still arbitrated rather than waiting a full slot.
            claim_path = delivery_receipts.claim_path(
                TMP, 'intraday', market=args.market, slot=this_slot)
            won, claim_reason = claim_send(claim_path, stale_after_ms=20 * 60 * 1000)
            if not won:
                print(f'concurrency: intraday {args.market} send is already claimed '
                      f'({claim_reason}) — not sending a second copy; the watchdog owns '
                      f'this slot if the first one did not land', file=sys.stderr)
                log({'tag': f'intraday-{args.market}', 'action': 'send-claim-declined',
                     'reason': claim_reason})
                wechat_sent, send_out = False, f'send-claim-declined: {claim_reason}'
                send_claim_declined = True
            else:
                # WeChat, then Telegram (cold-proof — WeChat can't confirm real
                # delivery), per the delivery policy. The Telegram result is recorded:
                # it's the mirror intraday_watchdog backstops to (WeChat is re-sent only on
                # a recorded failure, once), so
                # it needs to know if TG already got this.
                wechat_message = render_for_channel(message, ctx, 'wechat')
                rendered = save_rendered(args.artifact_file, wechat_message)
                telegram_message = render_for_channel(message, ctx, 'telegram')

                def _skip_if_delivered():
                    # Re-read under the shared per-slot claim: a concurrent
                    # wechat_backstop may have landed WeChat between the outer
                    # check and claim_send (#4204).
                    wechat_done, tg_done = delivered_channels(
                        marker, within_ms=20 * 60 * 1000, slot=this_slot)
                    if wechat_done:
                        return True, 'already delivered', tg_done
                    return None

                def send():
                    _, current_tg_done = delivered_channels(
                        marker, within_ms=20 * 60 * 1000, slot=this_slot)
                    with _timed(timings, 'channel_send'):
                        return send_per_policy(
                            'intraday', wechat_message,
                            tag=f'intraday-{args.market}', market=args.market,
                            wechat=send_wechat, telegram=cosend_telegram,
                            resolve=resolve_wechat_target,
                            telegram_done=telegram_done or current_tg_done,
                            telegram_message=telegram_message,
                            telegram_receipt=delivery_receipts.telegram_path(
                                TMP, 'intraday', market=args.market, slot=this_slot))

                # Only the process that actually sent may write the marker. A
                # declined claim writing one would tell intraday_watchdog this
                # slot was handled while nothing went out (#508).
                def write_receipt(sent):
                    wechat_ok, out, telegram_ok = sent
                    payload = delivery_marker_payload(
                        ctx,
                        ts=int(datetime.now().timestamp() * 1000),
                        sent_ok=wechat_ok,
                        tg_ok=telegram_ok,
                        first_line=block_first,
                        market=args.market,
                        out=out,
                        delivery_state='failed' if args.data_only or status == 'fail' else 'delivered',
                        wechat_message=wechat_message, telegram_message=telegram_message,
                    )
                    prior = delivery_receipts.read_receipt(marker)
                    if (isinstance(prior, dict)
                            and (not this_slot or prior.get('slot') == this_slot)
                            and isinstance(prior.get('wechat_backstop'), dict)):
                        payload['wechat_backstop'] = prior['wechat_backstop']
                    safe_write_text(str(marker), json.dumps(payload, ensure_ascii=False))
                    return True

                # The marker owns idempotency from here — but only if it exists
                # (#1743, `send_under_claim`). Keeping the claim when it does not
                # costs nothing a later slot needs: since #1742 the claim carries
                # this slot, so it refuses a re-send of THIS slot and no other.
                (wechat_sent, send_out, tg_ok), receipt_written = send_under_claim(
                    claim_path, send, write_receipt, receipt_label='marker',
                    skip_if=_skip_if_delivered)
                if receipt_written:
                    timings['delivery_receipt_elapsed'] = round(monotonic() - started, 3)
                delivered_this_run = bool(wechat_sent or tg_ok)
                if not wechat_sent:
                    print(f'warn: WeChat send failed (watchdog will retry): {send_out[:200]}',
                          file=sys.stderr)

    timings['delivery'] = round(monotonic() - delivery_started, 3)

    # A failed generation delivers the deterministic block so the slot remains
    # visible, but it has not delivered the intended semantic report.  Keep the
    # old cursor so the next slot retries the full delta instead of collapsing
    # it into an unchanged receipt.
    if delivered_this_run:
        risk_notices.record(WS, ctx.get('risk_followups'), wechat_message)
    if delivered_this_run and status != 'fail' and not args.data_only:
        try:
            intraday_delta.persist_delivered_state(WS, ctx)
        except OSError as exc:
            print(f'warn: intraday delivered-state write failed: {exc}', file=sys.stderr)

    heartbeat = ctx.get('heartbeat') or {}
    if publication is not None:
        data_plane_status, dashboard_published, push_detail = publication
    elif data_plane_ready:
        data_plane_status, dashboard_published, push_detail = publish_data_plane(
            args.market, timings=timings)
    else:
        data_plane_status, dashboard_published, push_detail = 'unavailable', False, None

    result = {
        'status':        status,
        'market':        args.market,
        'mode':          'data_only' if args.data_only else 'unchanged_receipt' if receipt_only else 'prose',
        'time':          datetime.now().strftime('%H:%M'),
        'issues':        issues,
        'wechat_prefix': wechat_prefix,
        'n_chars':       len(text),
        'n_chars_model': len(model_text) if model_text is not None else len(text),
        'wechat_sent':   wechat_sent,
        'telegram_sent': tg_ok,
        **delivery_receipts.failed_wechat_failure(wechat_sent, send_out),
        'dashboard_published': dashboard_published,
        'data_plane_status': data_plane_status,
        'files_checked':    rendered,
        'narrative_status': 'failed' if args.data_only else {
            'pass': 'success', 'warn': 'warning', 'fail': 'failed',
        }[product],
        'insights_sidecar': insights_written,
    }
    heartbeat = ctx.get('heartbeat') or {}
    publication_ok = data_plane_status in {'published', 'current', 'deferred'}
    if data_plane_ready and publication_ok:
        heartbeat_state = 'completed'
    elif data_plane_ready:
        heartbeat_state = 'publish_failed'
    else:
        heartbeat_state = 'postflight_failed'
    # The heartbeat projects into the slot's llm/postflight/primary stages, which
    # belong to the attempt that delivered it; a retry's prose verdict is not
    # what kcn received (#2961's shape on the intraday path).
    if retry_of_shipped:
        print(f'idempotency: intraday {args.market} already delivered — this attempt '
              f'({status}, {heartbeat_state}) files no heartbeat over the delivered slot',
              file=sys.stderr)
    else:
        with _timed(timings, 'heartbeat_fetch'):
            unpushed_commits = cron_heartbeat.unpushed_commits(refresh=True)
            unpushed_oldest_h = cron_heartbeat.unpushed_oldest_hours()
        heartbeat_started = monotonic()
        cron_heartbeat.record(
            args.market,
            heartbeat_state,
            job_name=heartbeat.get('job'), slot=heartbeat.get('slot'),
            postflight_status='fail' if args.data_only else product, wechat_sent=wechat_sent,
            # Only when it failed: a reason field on a send that worked is noise in
            # a record read by eye, and the same rule the co-send log follows.
            wechat_detail=(send_out or 'no output from the transport')[-200:]
            if wechat_sent is False else None,
            wechat_failure_kind=(delivery_receipts.wechat_failure_kind(send_out)
                                 if wechat_sent is False else None),
            telegram_sent=tg_ok, dashboard_published=dashboard_published,
            data_plane_status=data_plane_status,
            reason=push_detail,
            insights_sidecar=insights_written, issue_count=len(issues),
            # Published so a gate that runs elsewhere can see a lane only this
            # machine can measure: commits made here that never reached the remote
            # (#1241). `None` when it cannot be determined — never 0.
            unpushed_commits=unpushed_commits, unpushed_oldest_h=unpushed_oldest_h,
            timings_seconds=dict(timings),
            # The ledger needs the same escalating/advisory split as product_status:
            # an advisory-only slot delivered a clean report (#764).
            escalating_count=len(escalating), advisory_count=len(advisories),
            length_warnings=length_warnings,
            # None is dropped by record(): only a genuine decline carries the flag
            # that tells the outcome bridge this process holds no delivery verdict.
            send_claim_declined=send_claim_declined or None,
        )
        timings['heartbeat_record'] = round(monotonic() - heartbeat_started, 3)
    timings['total'] = round(monotonic() - started, 3)
    result['timings_seconds'] = timings
    result['heartbeat'] = {
        'job': heartbeat.get('job'), 'slot': heartbeat.get('slot'),
        'state': heartbeat_state,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not publication_ok or (args.data_only and not (wechat_sent or tg_ok)):
        return 2
    return postflight_exit_code(product)


if __name__ == '__main__':
    sys.exit(main())
