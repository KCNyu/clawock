#!/usr/bin/env python3
"""
brief_postflight.py — validate LLM outputs + commit if pass.

Runs AFTER the agent writes memory/{date}-pre-open.md + memory/{date}-plan.json.

Validates:
  1. plan.json schema (required fields, valid enums, confidence 0-1)
  2. pre-open.md required sections (Header / Tier 1 / Tier 2 / Tier 3 / Judge / Confidence / Next-Session)
  3. Currency arithmetic: the plan's two legs are bound to this generation's
     core and usd_total_pnl / hkd_total_pnl are recomputed (a mismatch is
     critical); the page's ledger block is templated from book_totals, so no
     string scan for a direct HKD+USD sum remains
  4. Sanity: concentration HHI was actually mentioned (preflight provided it)

Outputs JSON to stdout:
  {"status": "pass|warn|fail", "issues": [...], "wechat_prefix": "..."}

Side effects:
  - status=pass: rebuild dashboard, commit scoped report artifacts, deliver WeChat + Telegram
  - status=warn: same as pass but commit msg flags validation warnings
  - status=fail: no commit or delivery (preserve commit history clean); print issues
  - --dry-run: validate the normalized plan and rendered preview, and write
    the publish-gate status; do not rewrite the authored
    plan, write the decision ledger, rebuild/commit the dashboard, push, deliver
    messages, or write the delivery marker
"""

import json
import os
import re
import subprocess
import sys
from time import monotonic
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from clawock.paths import portfolio_path as book_path, sidecar_dir
from clawock.workspace import data_plane_only, workspace_root
from clawock.safe_io import safe_write_json, safe_write_text, to_finite_number, to_strict_finite_number
from clawock import instruments as instrument_registry
from clawock import sessions as trading_calendar
from clawock.context import brief as brief_context
from clawock import prose_claims
from clawock.decision import brief_prose
from clawock.decision import ledger as decision_v2
from clawock.decision import packet as brief_decision_packet
from clawock.decision import risk as risk_discipline

WS = workspace_root()
_CHECKOUT = Path(__file__).resolve().parents[3]

from clawock.automation import cron_heartbeat, workflow_outcomes  # noqa: E402
from clawock.automation import delivery_receipts  # noqa: E402

# Required concepts and the section labels the brief model may legitimately emit.
# The canonical keys preserve the existing missing-section issue text.  The aliases
# come from the prompt that is sent verbatim to the model:
#   skills/daily-deep-brief/SKILL.md
#   - Header / Tier 1 / Tier 2 / Tier 3 / Confidence / Next-Session: lines 503-515
#   - the Chinese Tier/Judge/Confidence/next-session semantics: lines 94, 155-174,
#     296-306, and 480-495
#   - 同行扫描 / Peer Rotation: lines 332-358 and 509
# The Chinese labels are the direct localized renderings of those named concepts;
# 盘前深度简报 is also the prompt's own report name (lines 3 and 635).
# The section names the rendered report must still contain. 2026-09-06 regrouped
# twenty flat sections into four parts (`brief_render.render_brief`), so the old
# names moved — and this table is a THIRD place that has to move with them, next
# to SKILL.md and the cron payload. It was the only thing that noticed: rendering
# the new layout against a real generation produced six "缺段标记" issues here
# while the markdown itself was perfectly valid.
#
# Aliases keep the old names accepted so a brief rendered before the change (or
# by a rolled-back harness) still validates rather than being called broken.
from clawock.brief_contract import REQUIRED_MARKDOWN_SECTIONS


# Readability is measured separately from substantive validation. A modestly
# long brief remains a usable product; only extreme size becomes a warning.
BRIEF_READABILITY_EXTREME_BYTES = 40_000


_LAYOUT_TAG = re.compile(r'</?(?:div|span|details|summary)\b[^>]*>')
_TABLE_RULE = re.compile(r'\|?[\s:|-]+\|?')


def reader_bytes(text):
    """Bytes of what a reader reads: the words, not the layout around them.

    Ignore front matter, layout tags, table rules, Markdown markers and spare
    whitespace. The sole warning boundary is 40KB of reader-visible text;
    smaller reports have no writing target. Assessment never truncates prose.
    """
    if text.startswith('---\n'):
        _, _, text = text[4:].partition('\n---\n')
    kept = []
    for line in _LAYOUT_TAG.sub('', text).splitlines():
        line = line.strip()
        if not line or _TABLE_RULE.fullmatch(line):
            continue
        line = re.sub(r'^(?:[-*]|\d+\.)\s+', '', line)
        line = re.sub(r'^#{1,6}\s+', '', line)
        line = line.replace('|', ' ').replace('**', '')
        kept.append(re.sub(r'\s+', ' ', line).strip())
    return len('\n'.join(kept).encode('utf-8'))


def assess_brief_readability(path):
    """Return structured size health without changing the authored brief.

    `bytes` is the reader-visible count that decides `status` (see
    `reader_bytes`) — it is what the dashboard shows beside the status and what
    the warning quotes. `file_bytes` is the raw size, kept for anyone tracking
    the artifact itself.
    """
    nbytes = file_bytes = None
    if path is not None:
        try:
            text = Path(path).read_text(encoding='utf-8')
            file_bytes = len(text.encode('utf-8'))
            nbytes = reader_bytes(text)
        except (OSError, UnicodeDecodeError):
            pass

    if nbytes is None:
        status = 'unavailable'
        over_by = None
    elif nbytes >= BRIEF_READABILITY_EXTREME_BYTES:
        status = 'extreme'
        over_by = nbytes - BRIEF_READABILITY_EXTREME_BYTES
    else:
        status = 'within_budget'
        over_by = 0

    return {
        'status': status,
        'bytes': nbytes,
        'file_bytes': file_bytes,
        'extreme_bytes': BRIEF_READABILITY_EXTREME_BYTES,
        'over_by_bytes': over_by,
    }


def readability_issues(readability):
    """Promote only an extreme overage into normal validation semantics."""
    if readability.get('status') != 'extreme':
        return []
    return [
        'pre-open.md 极端超长 '
        f'{readability.get("bytes")} bytes 正文（≥40KB，版式标记不计；完整保留但下次生成减少重复论述）'
    ]


def _section_markers(text):
    """Read heading labels and standalone bold labels outside fenced code."""
    markers = []
    for _, line in section_prose_lines(text):
        heading = re.match(r'^[ \u3000]{0,3}(?:#{1,6}\s+|▎\s*)(\S.*)$', line)
        if heading:
            label = re.sub(r'\s+#+\s*$', '', heading.group(1)).strip()
            markers.extend(label.split(' · '))
            continue
        bold = re.fullmatch(r'^[ \u3000]{0,3}\*\*(\S.*?)\*\*[ \t\u3000]*', line)
        if bold:
            markers.append(bold.group(1).strip())
    return markers


def _marker_has_alias(marker, alias):
    """Accept a standalone label or a title with an explicit separator."""
    if marker.casefold() == alias.casefold():
        return True
    # Legacy headings use em-dash subtitles. The canonical report title uses
    # a full-width vertical bar before the date.
    return re.match(rf'^{re.escape(alias)}\s*[—｜|]\s*\S', marker, re.IGNORECASE) is not None


def validate_generation_references(plan, context=None):
    """Require every plan generation reference to belong to this preflight run."""
    expected_generation = (context or {}).get('generation_id')
    if not expected_generation:
        return ['brief context generation_id 缺失'] if context is not None else []
    cited = []

    def collect_generation_ids(value):
        if isinstance(value, dict):
            for key, nested in value.items():
                if key.endswith('generation_id'):
                    cited.append(nested)
                collect_generation_ids(nested)
        elif isinstance(value, list):
            for nested in value:
                collect_generation_ids(nested)

    collect_generation_ids(plan)
    issues = []
    if plan.get('context_generation_id') != expected_generation:
        issues.append(
            'plan.json context generation_id 缺失或跨代: '
            f'expected={expected_generation}, '
            f'got={plan.get("context_generation_id")}'
        )
    foreign = sorted({
        str(value) for value in cited if value != expected_generation
    })
    if foreign:
        issues.append(
            f'plan.json context generation_id 跨代引用: {foreign}'
        )
    return issues


_NORMALIZATION_OWNED_PLAN_ERRORS = (
    re.compile(
        r'^decision\[\d+\] missing '
        r'(decision_id|episode_id|plan_date|created_at)$'
    ),
    re.compile(r'^decision\[\d+\] schema_version must be 2$'),
    # `debate` sub-fields whose normalizer never substitutes a plausible value.
    # Frame labels are model-owned; normalization only repairs their shape.
    re.compile(
        r'^decision\[\d+\] debate\.frames must be non-empty text labels$'
    ),
    re.compile(
        r'^decision\[\d+\] debate\.evidence_ids must be unique refs in '
        r'\[.*\], at most \d+$'
    ),
)


def _normalization_owned_plan_error(issue):
    """Whether deterministic v2 normalization, rather than the model, owns it.

    The distinction that matters is what normalization *does* with a bad value,
    not how bad the value is. For `action`, `condition` or `strategy_id` it has
    a default, so normalizing an authored error there would substitute a valid,
    tradeable meaning the model never wrote — laundering, and the reason
    `normalize_plan_json` refuses. For the `debate` sub-fields above it deletes
    the value and records nothing in its place, which is the honest outcome and
    the one `skills/daily-deep-brief/SKILL.md` promises the model ("丢弃不在枚举
    内的 frame", "核不上的直接丢掉并记一条 degradation").

    Keeping them out of this set inverted that promise. Because the gate in
    `normalize_plan_json` is whole-plan, one out-of-menu frame on one decision
    left *every* decision that day without its machine-owned ids — the trigger
    for both the fabricated-id inflation `decision_v2._harness_owned_ids`
    describes and the 2026-09-16 unkeyed-plan collapse. Across 2026-09-02..09-16
    host sessions, `debate.frames` was the single most common authored error to
    trip this valve (four separate days); `bad action` and `bad condition.type`
    — what the refusal was written to stop — never tripped it once.
    """
    if issue.startswith('book totals mismatch:'):
        return True  # Only the two derived totals; invalid inputs still block.
    if issue in ('duplicate decision_id None', 'duplicate decision_id '):
        return True
    return any(pattern.fullmatch(issue)
               for pattern in _NORMALIZATION_OWNED_PLAN_ERRORS)


def _dropped_debate_frames(authored):
    """Frames the authored plan wrote that `normalize_debate` will delete."""
    dropped = []
    for decision in authored.get('decisions') or []:
        if not isinstance(decision, dict):
            continue
        debate = decision.get('debate')
        frames = debate.get('frames') if isinstance(debate, dict) else None
        if isinstance(frames, str):
            frames = [frames]
        if not isinstance(frames, list):
            continue
        dropped += [
            str(frame) for frame in frames
            if not isinstance(frame, str) or not frame.strip()
        ]
    return dropped


def _dropped_debate_evidence(authored):
    """Evidence values `normalize_debate_evidence` removes from the plan.

    Context resolution happens later, after normalization.  Capture the shape
    losses here or an unknown namespace, duplicate, or over-cap reference has
    already disappeared before `prune_debate_citations` can count it.
    """
    dropped = []
    for decision in authored.get('decisions') or []:
        if not isinstance(decision, dict):
            continue
        debate = decision.get('debate')
        if not isinstance(debate, dict) or 'evidence_ids' not in debate:
            continue
        raw = debate.get('evidence_ids')
        items = raw if isinstance(raw, list) else [raw]
        survivors = list(decision_v2.normalize_debate_evidence(raw))
        for item in items:
            ref = str(item or '').strip()
            if ref in survivors:
                survivors.remove(ref)
            else:
                dropped.append(ref or repr(item))
    return dropped


def _normalization_result(issues, normalized, return_plan):
    return (issues, normalized) if return_plan else issues


class _InMemoryPlanPath:
    """Path-compatible validation input backed by a normalized in-memory plan."""

    def __init__(self, path, plan):
        self._path = Path(path)
        self._body = json.dumps(plan, ensure_ascii=False, indent=2) + '\n'

    def exists(self):
        return True

    def read_text(self, *args, **kwargs):
        return self._body

    def __fspath__(self):
        return str(self._path)


def _citable_refs(context) -> set[str]:
    """Every debate citation this morning's context can actually back (#1141).

    One set, built once per plan, in the three namespaces
    `decision.ledger.DEBATE_EVIDENCE_NAMESPACES` declares. A namespace exists
    only where the context carries something stable to point at — an event id,
    a breach, a computed signal field — because a citation nobody can resolve
    reads as evidence without being any.
    """
    refs: set[str] = set()
    context = context or {}

    graph = context.get('news_evidence_graph') or {}
    for event in graph.get('events') or []:
        # The one the row advertises first, for the same reason as the
        # guardrail rows below: it is the string the model was handed.
        advertised = str((event or {}).get('evidence_id') or '').strip()
        if advertised:
            refs.add(advertised)
        event_id = str((event or {}).get('event_id') or '').strip()
        if event_id:
            refs.add(f'news:{event_id}')

    guardrail = context.get('risk_guardrail') or {}
    for key in risk_discipline.GUARDRAIL_ROW_KEYS:
        rows = guardrail.get(key) or []
        # A list whose rows all share one `type` has an unambiguous second
        # name: the key it is filed under. `hard_stop_watch` holds only
        # `leveraged_hard_stop` rows, so `risk:hard_stop_watch:RKLX` and
        # `risk:leveraged_hard_stop:RKLX` are the same row — and the context
        # hands the model BOTH names, the key wrapping the row and the type
        # inside it. On 2026-09-10 it took the outer one twice.
        #
        # Only for a homogeneous list, and that is computed, not listed:
        # `breaches` carries four different types, so `risk:breaches:07226`
        # would name a row without saying which, and a citation that vague is
        # the thing this resolver exists to refuse. Accepting the alias is not
        # a loosening — every alias still resolves to a row that is really
        # there, and the invented ones are dropped exactly as before.
        kinds = {str((row or {}).get('type') or '').strip() for row in rows}
        kinds.discard('')
        alias = key if len(kinds) == 1 else None
        for row in rows:
            # The one the row itself advertises. Reading the same field the
            # context hands the model is what makes "copy this" true — a
            # second spelling of the grammar here is a second thing to drift.
            advertised = str((row or {}).get('evidence_id') or '').strip()
            if advertised:
                refs.add(advertised)
            kind = str((row or {}).get('type') or '').strip()
            if not kind:
                continue
            names = [kind] + ([alias] if alias and alias != kind else [])
            for name in names:
                refs.add(f'risk:{name}')
            ticker = str((row or {}).get('ticker') or '').strip()
            if ticker:
                for name in names:
                    refs.add(f'risk:{name}:{ticker}')
            # A leg-level breach (`leveraged_exposure`, `beta`) carries no
            # ticker: the cap is on the book, not on a name. Without a scoped
            # form for those rows the only way to point at "the HK one" is to
            # borrow a ticker out of the row's prose, which resolves to
            # nothing — measured, 8 of 28 dropped refs did exactly that.
            leg = str((row or {}).get('leg') or '').strip()
            if leg:
                for name in names:
                    refs.add(f'risk:{name}:{leg}')

    rows = ((context.get('quant_signals') or {}).get('rows')) or {}
    if isinstance(rows, dict):
        for ticker, row in rows.items():
            if not isinstance(row, dict):
                continue
            for field, value in row.items():
                if value is not None:
                    refs.add(f'quant:{ticker}:{field}')
    return refs


def prune_debate_citations(plan, context):
    """Drop debate citations the context cannot resolve. Returns what was cut.

    Dropped rather than rejected, on purpose. `validate_plan` is a publish
    gate: a plan that fails it does not degrade to a thinner brief, it degrades
    to no brief, and an invented reference in an annotation is not worth that
    trade. But dropping in silence would leave the debate looking better
    sourced than it is, so every cut is returned for the caller to file as a
    degradation — the same detect-but-never-silence shape the rest of this
    harness uses.
    """
    dropped: list[str] = []
    if not context:
        return plan, dropped
    citable = _citable_refs(context)
    for decision in plan.get('decisions') or []:
        debate = (decision or {}).get('debate')
        if not isinstance(debate, dict):
            continue
        cited = debate.get('evidence_ids')
        if not isinstance(cited, list) or not cited:
            continue
        kept = [ref for ref in cited if ref in citable]
        for ref in cited:
            if ref not in citable:
                dropped.append(f"{decision.get('decision_id') or '?'}:{ref}")
        if kept:
            debate['evidence_ids'] = kept
        else:
            debate.pop('evidence_ids', None)
    return plan, dropped


def normalize_plan_json(path, ledger_path=None, *, decision_packet=None,
                        write=True, return_plan=False, context=None):
    """Fill only machine-owned v2 fields before validation.

    ``normalize_authored_plan`` also canonicalizes legacy/default values.  Never
    run it over an authored semantic error in a field it can *default*: doing so
    could turn a bad action or condition into a valid default and let a retry
    pass without the model actually fixing its plan.  Raw v2 validation therefore
    runs first, and only what ``_normalization_owned_plan_error`` accepts is
    exempted — missing deterministic ids/linkage/timestamps, plus the `debate`
    sub-fields normalization canonicalizes or deletes rather than defaults,
    which invent no claim and whose leniency SKILL.md already promises the
    model.

    The gate is whole-plan on purpose — a plan is normalized or it is not — so
    anything left in it blocks every decision's ids, not just the offending
    one's.  That blast radius is why the exemption list has to be exactly the
    errors normalization genuinely owns: 2026-09-16 lost all nine decisions'
    ids to one out-of-menu frame on decision[7].

    JSON parse/missing-file diagnostics remain owned by ``validate_plan_json``
    so callers do not receive duplicate issues. With ``write=False`` the
    normalized document stays in memory; ``return_plan=True`` exposes it to the
    validator while preserving the default issue-list return contract.
    """
    if not path.exists():
        return _normalization_result([], None, return_plan)
    try:
        authored = json.loads(path.read_text())
    except json.JSONDecodeError:
        return _normalization_result([], None, return_plan)

    if (authored.get('schema_version') != 2
            or not isinstance(authored.get('decisions'), list)):
        return _normalization_result([], authored, return_plan)

    authored_on_disk = authored
    core_book = (context or {}).get('book_totals') or {}
    if (isinstance(authored.get('book'), dict) and all(k in core_book for k in
            ('hk_pnl_hkd', 'us_pnl_usd', 'fx_used'))):
        # Use this generation's deterministic inputs, not a second model-authored
        # copy. Validation below still rejects invalid source inputs.
        fx_ctx = (context or {}).get('fx')
        fx_source = fx_ctx.get('source') if isinstance(fx_ctx, dict) else None
        book_updates = {
            'fx_rate_usdhkd': core_book['fx_used'],
            'book': {**(authored.get('book') or {}),
                     'hk_leg_hkd': core_book['hk_pnl_hkd'],
                     'us_leg_usd': core_book['us_pnl_usd']},
        }
        if isinstance(fx_source, str) and fx_source.strip():
            book_updates['fx_source'] = fx_source.strip()
        authored = {**authored, **book_updates}

    authored_issues = decision_v2.validate_plan(authored, path, publication=True)
    semantic_issues = [
        issue for issue in authored_issues
        if not _normalization_owned_plan_error(issue)
    ]
    if semantic_issues:
        issues = [f'plan.json authored: {issue}' for issue in semantic_issues]
        return _normalization_result(issues, authored, return_plan)

    try:
        normalized = decision_v2.normalize_authored_plan(
            authored,
            ledger_path or (WS / 'memory' / 'decisions.jsonl'),
        )
        if decision_packet:
            normalized = brief_decision_packet.bind_plan_provenance(
                normalized, decision_packet
            )
            normalized = brief_decision_packet.bind_full_position_cuts(
                normalized, decision_packet
            )
            # Where the plan departs from the registered policy, said on the
            # decision itself. The departure is kept; nothing is rewritten.
            normalized = brief_decision_packet.bind_policy_review(
                normalized, decision_packet,
                exempt_breach_ids=_durable_override_ids(context),
            )
        normalized = decision_v2.bind_plan_calibration(
            normalized,
            ((context or {}).get('decision_metrics') or {}).get('hierarchical_calibration'),
        )
        dropped_frames = _dropped_debate_frames(authored)
        if dropped_frames:
            workflow_outcomes.note_degradation(
                None, 'debate_frames_invalid',
                f"{len(dropped_frames)} empty or non-text debate frame(s) "
                f"were discarded: " + ', '.join(sorted(set(dropped_frames))[:5]),
                group='invalid_shape')
        dropped_evidence = _dropped_debate_evidence(authored)
        if dropped_evidence:
            # These values are gone before context resolution, so the prune
            # below cannot observe them. Keep the same public degradation kind:
            # both are citations the published debate cannot substantiate.
            # The detail names this morning's refs; `group` keeps one row per
            # mechanism so its count reads as a rate (#2172).
            workflow_outcomes.note_degradation(
                None, 'debate_citation_unresolved',
                f"{len(dropped_evidence)} debate evidence ref(s) were invalid, "
                f"duplicate, or above the {decision_v2.DEBATE_EVIDENCE_MAX}-ref "
                f"cap and were discarded: "
                + ', '.join(dropped_evidence[:5]),
                group='discarded_before_resolution')
        normalized, dropped_citations = prune_debate_citations(normalized, context)
        if dropped_citations:
            workflow_outcomes.note_degradation(
                None, 'debate_citation_unresolved',
                f"{len(dropped_citations)} debate evidence ref(s) matched "
                f"nothing in this generation's context: "
                + ', '.join(dropped_citations[:5]),
                group='unmatched_in_context')
        if write and normalized != authored_on_disk:
            # Atomic write: this process is SIGTERM-prone (60s exec timeout,
            # #508/#765) and a torn plan.json would fail every downstream
            # consumer the same day.
            safe_write_json(str(path), normalized)
    except Exception as exc:
        return _normalization_result(
            [f'plan.json 标准化失败: {exc}'], authored, return_plan
        )
    return _normalization_result([], normalized, return_plan)


def _durable_override_ids(context):
    """Breaches kcn declined on the record, with a reason and an unexpired TTL."""
    discipline = (context or {}).get('risk_discipline') or {}
    return {
        row.get('breach_id')
        for row in discipline.get('records') or []
        if risk_discipline.override_is_active(row)
    }


def record_proposals(plan, decision_packet, context, status, workspace=None):
    """Append this plan's proposals to the immutable log (`decision.proposals`).

    Refused and unpublished proposals are recorded too: they are the
    denominator a later method comparison needs, and the ledger never sees
    them. A failure here must not cost the brief — the log is evidence about
    the day, not part of delivering it.
    """
    from clawock.decision import proposals
    from clawock.market_data import compute

    root = Path(workspace) if workspace else WS
    if not isinstance(plan, dict) or not plan.get('decisions'):
        return []
    try:
        findings = (brief_decision_packet.review_plan(
            plan, decision_packet, exempt_breach_ids=_durable_override_ids(context))
            if decision_packet else [])
        # The off-host fallback knows which provider answered and says so in
        # its receipt; the host cron's model is chosen by the runtime and is
        # recorded only when the runner exports it.
        model = None
        try:
            fallback = json.loads((root / 'memory' / '.tmp' /
                                   f'brief-fallback-receipt-{plan.get("date")}.json').read_text())
            if fallback.get('context_generation_id') == plan.get('context_generation_id'):
                model = fallback.get('author_model')
        except (OSError, ValueError):
            pass
        return proposals.record(
            root, plan, findings, plan_status=status,
            author=proposals.authorship(root, model=model),
            load_receipt=lambda receipt_id: compute.load_receipt(root, receipt_id),
            observation_snapshot=decision_packet, reviewed=bool(decision_packet))
    except Exception as exc:  # noqa: BLE001 — see docstring
        print(f'warn: proposal log not written: {type(exc).__name__}: {exc}', file=sys.stderr)
        return []


def tool_receipt_issues(decisions, plan_date, workspace=None):
    """Computations a decision cites that are not what it says they are.

    A cited receipt has to exist, replay on the stored bars, and stand at a
    session no later than the plan's date: a number computed from a later bar
    is not something the plan could have known. These are fact errors — the
    reference is false — whatever the decision built on it.
    """
    from clawock.market_data import compute

    root = Path(workspace) if workspace else WS
    issues = []
    for index, decision in enumerate(decisions or []):
        if not isinstance(decision, dict):
            continue
        tag = f'decision[{index}] {decision.get("ticker", "?")}'
        for receipt_id in decision.get('tool_receipts') or []:
            receipt = compute.load_receipt(root, receipt_id)
            if receipt is None:
                issues.append(f'{tag}: tool receipt {receipt_id} does not exist '
                              '[FACT_UNKNOWN_RECEIPT]')
                continue
            if plan_date and str(receipt.get('as_of') or '') > str(plan_date):
                issues.append(f'{tag}: tool receipt {receipt_id} is as of '
                              f'{receipt.get("as_of")}, after the plan date {plan_date} '
                              '[FACT_RECEIPT_FROM_THE_FUTURE]')
                continue
            for problem in compute.verify(receipt, load=compute.workspace_loader(root)):
                issues.append(f'{tag}: tool receipt {receipt_id} {problem} '
                              '[FACT_RECEIPT_DOES_NOT_REPLAY]')
    return issues


# A watch level is a price the plan wants quoted daily. A value an order of
# magnitude away from that ticker's own quote is not a view — it is another
# subject's number (2026-11-13: SPCX's 120.39 copied into SPCH at 7.97, a 15x
# gap published as an executable trim trigger, #3447). Ticker prefixes and
# registered display-name prefixes (`minimax` for 00100) both resolve; unknown
# names and percentage/money keys stay outside this gate.
WATCH_LEVEL_MAX_RATIO = 10.0
_WATCH_LEVEL_NON_PRICE_TOKENS = {
    'pct', 'percent', 'usd', 'hkd', 'zscore', 'yield', 'book',
}


def _price_scale_ratio(tickers, ticker, value):
    facts = (tickers.get(ticker) or {}).get('facts') or {}
    price = to_strict_finite_number(facts.get('current_price'))
    if price is None or price <= 0 or value is None or value <= 0:
        return None
    return max(value / price, price / value), price


_STOP_NUMBER = r'(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?'
_OWN_STOP_PRICE = re.compile(
    r'(?:它自己的|本(?:票|股|产品)的?|自身的?)止损(?:线|价|位)\s*(?:为|在|[:：=])?\s*'
    rf'(?:(?:HK\$|US\$|\$|USD|HKD)\s*({_STOP_NUMBER})'
    rf'|({_STOP_NUMBER})\s*(?:美元|港元|港币|USD|HKD))',
    re.IGNORECASE,
)


def _rationale_stop_scale_issues(decisions, decision_packet):
    """Compare explicitly self-attributed, currency-denominated stops to the row quote."""
    tickers = decision_packet.get('tickers') or {}
    issues = []
    for index, row in enumerate(decisions):
        if not isinstance(row, dict):
            continue
        ticker = str(row.get('ticker') or '').upper()
        condition = row.get('condition')
        description = condition.get('description') if isinstance(condition, dict) else None
        for field, text in (('rationale', row.get('rationale')), ('condition.description', description)):
            if not isinstance(text, str):
                continue
            for match in _OWN_STOP_PRICE.finditer(text):
                value = to_finite_number((match.group(1) or match.group(2)).replace(',', ''))
                comparison = _price_scale_ratio(tickers, ticker, value)
                if comparison and comparison[0] >= WATCH_LEVEL_MAX_RATIO:
                    ratio, price = comparison
                    issues.append(
                        f'plan.json decision[{index}] {ticker} {field}: 本票止损 {value:g} 与'
                        f'现价 {price:g} 相差 {ratio:.1f} 倍 [RATIONALE_PRICE_SCALE]（critical）。'
                        '若引用标的止损，请明确标注标的。')
    return issues


def _watch_level_scale_issues(plan, decision_packet):
    levels = plan.get('watch_levels') if isinstance(plan, dict) else None
    if not isinstance(levels, dict) or not decision_packet:
        return []
    tickers = decision_packet.get('tickers') or {}
    issues = []
    for key, value in levels.items():
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or value <= 0):
            continue
        level_key = str(key).lower()
        tokens = level_key.split('_')
        if len(tokens) > 1 and tokens[-1] in {'usd', 'hkd'}:
            # A terminal currency qualifies both prices and amounts. Past plans
            # use swap caps and cumulative additions for position-level amounts.
            tokens.pop()
            level_key = '_'.join(tokens)
        if (instrument_registry.watch_level_amount_key(level_key)
                or _WATCH_LEVEL_NON_PRICE_TOKENS.intersection(tokens)):
            continue
        ticker = tokens[0].upper()
        if ticker not in tickers:
            # The plan also writes display-name prefixes (`minimax_trim_trigger`
            # for 00100). Resolve only registered, unambiguous names; an unknown
            # name keeps the old skip so the ratio is never applied to a guess.
            owner = instrument_registry.watch_level_owner(level_key)
            if owner in tickers:
                ticker = owner
        comparison = _price_scale_ratio(tickers, ticker, value)
        if comparison and comparison[0] >= WATCH_LEVEL_MAX_RATIO:
            ratio, price = comparison
            issues.append(
                f'plan.json watch_levels: {key}={value:g} 与 {ticker} 现价 '
                f'{price:g} 相差 {ratio:.1f} 倍 [WATCH_LEVEL_SCALE]（critical）')
    return issues


def validate_plan_json(path, context=None, decision_packet=None, *,
                       normalized=True):
    """Validate the plan on disk.

    ``normalized=False`` says normalization was skipped because the authored
    plan already had semantic errors. The file then still lacks every field
    normalization fills, and listing those — six per decision, 48 of 62 issues
    on 2026-09-11 — tells the model to write ids itself. It did, on eleven
    briefs, and the ledger kept them (see `decision_v2._harness_owned_ids`).
    The model is shown only what it owns; the semantic issues that stopped
    normalization are already reported by `normalize_plan_json`.
    """
    if not path.exists():
        return ['plan.json 缺失（critical）']
    try:
        plan = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        return [f'plan.json 解析失败: {e}']

    issues = [
        f'plan.json v2: {x}' for x in decision_v2.validate_plan(plan, path, publication=True)
        if normalized or not _normalization_owned_plan_error(x)
    ]
    issues += validate_generation_references(plan, context)
    protected = ((context or {}).get('open_decisions') or {}).get('forbid_reduce', [])
    for decision in plan.get('decisions') or []:
        if (isinstance(decision, dict) and decision.get('ticker') in protected
                and decision.get('action') in ('cut', 'trim_on_rebound', 't_only')):
            issues.append(f"plan.json {decision['ticker']} 持仓政策禁止减持，须重新裁决")
    if decision_packet:
        issues += [
            f'plan.json harness: {item}'
            for item in brief_decision_packet.validate_plan_constraints(
                plan, decision_packet,
                exempt_breach_ids=_durable_override_ids(context),
            )
        ]
        issues += _watch_level_scale_issues(plan, decision_packet)
    decisions = plan.get('decisions', []) if isinstance(plan.get('decisions'), list) else []
    if decision_packet and prose_claims.typed(context):
        for row in decisions:
            if not isinstance(row, dict) or not isinstance(row.get('condition'), dict):
                continue
            ticker = row.get('ticker')
            value = to_strict_finite_number(row['condition'].get('price'))
            comparison = _price_scale_ratio(decision_packet.get('tickers') or {}, ticker, value)
            if comparison and comparison[0] >= WATCH_LEVEL_MAX_RATIO:
                issues.append(f'plan.json {ticker} condition.price 价格量级错误 [WATCH_LEVEL_SCALE]（critical）')
    if decision_packet and not prose_claims.typed(context):
        issues += _rationale_stop_scale_issues(decisions, decision_packet)
    issues += [f'plan.json harness: {x}'
               for x in tool_receipt_issues(decisions, plan.get('date'))]
    # Unpriceable calls score for direction but never reach the money chart.
    issues += [f'plan.json size: {x}' for x in decision_v2.missing_size_warnings(decisions)]
    issues += [
        f'plan.json calibration: {x}'
        for x in decision_v2.missing_regime_warnings(decisions)
    ]
    # With a packet, whether an active call has a catalyst and whether its
    # event was escalated are the packet review's findings: a real but
    # unescalated event is a strategy objection kept on the decision, a
    # reference to no event is a fact error (`packet.review_plan`). The two
    # gates below are the pre-packet rules and apply only when there is none.
    for i, d in enumerate(decisions if decision_packet is None else []):
        tag = f'plan.json decision[{i}] ({d.get("ticker", "?")}/{d.get("strategy_id", "?")})'
        # Active timing calls need either a hard catalyst or a harness-approved
        # technical tactical-entry setup. The packet validator above owns the
        # exact setup/trigger/size/lot match; free-text technical calls still fail.
        technical_entry = (
            d.get('strategy_id') == 'tactical_entry'
            and d.get('driven_by') == 'technical'
            and d.get('action') in {'add_only_on_trigger', 'add_on_breakout'}
            and decision_packet is not None
        )
        if (d.get('action') in decision_v2.ACTIVE_ACTIONS
                and d.get('strategy_id') != 'risk_rebalance'
                and d.get('driven_by') != 'catalyst'
                and not technical_entry):
            issues.append(f'{tag}: catalyst-gate — 主动 {d.get("action")} 必须 driven_by=catalyst；'
                          '只有 packet 批准的 tactical_entry 技术 setup 或 '
                          'risk_rebalance 可例外')

        # When the deterministic evidence graph is present, "catalyst" is no
        # longer a free-text escape hatch. An active discretionary call must cite
        # a current, primary/reliable, novel, price/volume-confirmed negative
        # event that the graph explicitly admitted.
        graph = (context or {}).get('news_evidence_graph') or {}
        if (graph and d.get('action') in decision_v2.ACTIVE_ACTIONS
                and d.get('strategy_id') != 'risk_rebalance'
                and d.get('driven_by') == 'catalyst'):
            event_id = d.get('evidence_event_id')
            actionable = {
                event.get('event_id'): event
                for event in graph.get('events') or []
                if event.get('actionable_escalation')
            }
            event = actionable.get(event_id)
            if not event:
                issues.append(
                    f'{tag}: news-evidence-gate — 主动 catalyst 动作必须填写 '
                    'evidence_event_id，且对应事件 actionable_escalation=true'
                )
            elif d.get('ticker') not in (
                    event.get('ticker'), event.get('reported_ticker')):
                issues.append(
                    f'{tag}: news-evidence-gate — {event_id} 属于 '
                    f'{event.get("reported_ticker") or event.get("ticker")}，'
                    f'不能驱动 {d.get("ticker")}'
                )

    # 仓位/杠杆硬闸闭环 (warn): context.risk_guardrail 的硬止损与 regime_delever
    # 必须在 plan 里有对应的减仓动作；四类上限（risk.RESPOND_ONLY_TYPES）必须有一条
    # 带理由的回应。见 SKILL「🚦 仓位/杠杆硬闸」。
    gr = (context or {}).get('risk_guardrail') or {}
    discipline = (context or {}).get('risk_discipline') or {}
    portfolio = (context or {}).get('portfolio') or {}
    issues += [
        f'风险增仓冻结: {issue}'
        for issue in risk_discipline.validate_exposure_increases(
            decisions, discipline, portfolio, decision_packet=decision_packet)
    ]
    if gr.get('breach_count'):
        TRIM = {'trim_on_rebound', 'cut'}
        def _leg(t): return 'HK' if str(t).isdigit() else 'US'
        trims = [d for d in decisions if d.get('action') in TRIM and d.get('strategy_id') == 'risk_rebalance']
        trim_tickers = {d.get('ticker') for d in trims}
        trim_legs = {_leg(d.get('ticker')) for d in trims}
        durable_overrides = _durable_override_ids(context)
        for b in gr.get('breaches', []):
            tk, leg = b.get('ticker'), b.get('leg')
            # A breach the book keeps declining may stand today — holding it is the
            # plan writer's call, not an omission (risk.py `_adaptive`).
            if b.get('breach_id') in durable_overrides or risk_discipline.may_stand(b):
                continue
            if not risk_discipline.forces_action(b):
                # A cap with no destination is answered, not obeyed (#2839):
                # a decision on one of its names that says why it trims or holds.
                names = set((b.get('required_reduction') or {}).get('target_tickers') or [])
                if tk:
                    names.add(tk)
                if not any(d.get('ticker') in names and str(d.get('rationale') or '').strip()
                           for d in decisions):
                    issues.append(
                        f'仓位超限未回应: {b["type"]} {tk or leg} ({b["detail"]}) — '
                        f'plan 里 {"/".join(sorted(map(str, names)))} 没有一条带理由的决策'
                        '（减仓或写明理由的持有都算回应）')
                continue
            if tk and tk not in trim_tickers:
                issues.append(f'仓位硬闸未处理: {b["type"]} {tk} ({b["detail"]}) — '
                              f'plan 里 {tk} 没有 trim/cut 动作（SKILL 要求每条 breach 出对应动作）')
            elif not tk and leg and leg not in trim_legs:
                targets = set((b.get('required_reduction') or {}).get('target_tickers') or [])
                if leg == 'BOOK' and targets & trim_tickers:
                    continue
                issues.append(f'仓位硬闸未处理: {b["type"]}/{leg} ({b["detail"]}) — '
                              f'plan 里没有任何目标 ticker 的 trim/cut 动作')
        for s in gr.get('hard_stop_watch', []):
            if s.get('breach_id') in durable_overrides or risk_discipline.may_stand(s):
                continue
            cut_tickers = {
                d.get('ticker') for d in trims if d.get('action') == 'cut'
            }
            if s.get('ticker') not in cut_tickers:
                issues.append(f'杠杆硬止损未处理: {s["ticker"]} ({s["detail"]}) — plan 里没有对应 cut')
    return issues


def load_preflight_context(ctx_path):
    """Return (context, blocking_issue) for today's preflight bundle.

    Fail closed: with a missing or unparseable context every context-dependent
    gate in main() would silently no-op while the ledger still recorded
    ``success`` — so both cases surface as a critical issue ('解析失败' /
    '缺失' are in CRITICAL_KEYWORDS) instead of a quiet None.
    """
    if not ctx_path.exists():
        return None, 'brief context 缺失（preflight 未产出 memory/.tmp bundle）'
    try:
        return json.loads(ctx_path.read_text()), None
    except Exception as exc:
        return None, f'brief context 解析失败: {exc}'


def validate_markdown(path, context=None):
    if not path.exists():
        return ['pre-open.md 缺失（critical）']
    try:
        text = path.read_text()
    except Exception as e:
        return [f'pre-open.md 读取失败: {e}']

    issues = []
    markers = _section_markers(text)
    for concept, aliases in REQUIRED_MARKDOWN_SECTIONS.items():
        if not any(_marker_has_alias(marker, alias)
                   for marker in markers for alias in aliases):
            issues.append(f'pre-open.md 缺段标记 "{concept}"')

    if 'HHI' not in text and 'hhi' not in text:
        issues.append('pre-open.md 未提及 HHI（集中度风险段漏掉？）')

    if 'USDHKD' not in text and 'FX' not in text and '汇率' not in text:
        issues.append('pre-open.md 未提及 FX rate / 汇率')

    # Markdown table column consistency — Pages renderer breaks if header/sep/data
    # rows diverge in pipe-segment count (same class of bug as the WeChat one
    # caught by intraday/report postflights).
    for issue in check_md_table_column_consistency(text):
        issues.append(f'pre-open.md {issue}')

    # NEW: 大盘速读 / 社交舆情速读 段落检查 (warn-only — 数据 fresh 但 LLM 漏写时提醒)
    # context.macro / context.sentiment 由 brief_preflight [13] 写入，stale > 36h 时
    # age_hours 字段已经标了，模板允许 LLM 写"⚠️ 数据 stale, 跳过"代替具体内容
    STALE_H = 36
    if context and context.get('macro'):
        m = context['macro']
        age = m.get('age_hours')
        # Only enforce when macro is known-fresh. age None = unknown/stale (preflight
        # now omits stale sidecars, but if one reaches here, don't demand the section
        # off unprovable-fresh data — that would fail a correctly-omitted section).
        if (age is not None and age <= STALE_H and m.get('vix')
                and not any(_marker_has_alias(marker, '大盘速读') for marker in markers)):
            issues.append('pre-open.md 缺 ▎大盘速读 段（context.macro 有 fresh 数据 '
                          f'age={age}h 但 LLM 没写）')
    if context and context.get('sentiment'):
        s = context['sentiment']
        age = s.get('age_hours')
        tickers = s.get('tickers') or []
        if (age is not None and age <= STALE_H and tickers
                and not any(_marker_has_alias(marker, '社交舆情') for marker in markers)):
            issues.append(f'pre-open.md 缺「社交舆情」段（context.sentiment '
                          f'{len(tickers)} 个 ticker 有信号 age={age}h 但 LLM 没写）')

    # 敷衍词 —— 与 report/intraday 同一张表、同一档（critical）。简报的模型文本
    # 自 2026-08-31 起是 judgment JSON + plan，`brief_render` 原样渲染进这份
    # markdown 与微信卡 ▎核心结论，所以占位符只有在成品文件上才拦得住。
    if not prose_claims.typed(context):
        issues.extend(validate_forbidden_phrases(text, FORBIDDEN_PHRASES, label='pre-open.md'))

    return issues


def validate_shared_memory_sources(path, today=None):
    """Reject a brief that transcribes a private shared-memory topic.

    The brief may quote a `publish: public` topic or runtime data (portfolio,
    plan, preflight context). The provenance guard fails closed on an exact
    private-topic line/paragraph. A missing store means there is no private
    corpus to copy, so the check is skipped; a store with no guard is an error.
    """
    if not path.exists():
        return []  # validate_markdown already reports the missing product
    store = Path(os.environ.get('SHARED_MEMORY_DIR', '~/.shared-memory')).expanduser()
    if not store.is_dir():
        return []
    guard = _CHECKOUT / 'ops/host/shared-memory/scripts/provenance.py'
    if not guard.is_file():
        return ['pre-open.md 来源校验缺失（critical）: ops/host/shared-memory/scripts/provenance.py']
    allowed = [book_path(WS)]
    if today:
        allowed += [WS / 'memory' / f'{today}-plan.json',
                    WS / 'memory' / '.tmp' / f'brief-context-{today}.json']
    command = [sys.executable, str(guard), '--artifact', str(path), '--store', str(store)]
    for item in allowed:
        if item.is_file():
            command += ['--allow', str(item)]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        return [f'pre-open.md 来源校验失败（critical）: {exc}']
    if proc.returncode == 0:
        return []
    detail = (proc.stderr or proc.stdout).strip().replace('provenance: ', '')
    detail = detail.splitlines()[-1] if detail else f'exit {proc.returncode}'
    return [f'pre-open.md 引用了 private topic 正文（critical）: {detail}']


CRITICAL_KEYWORDS = [
    '缺失', '解析失败', '表格 #', 'generation_id', '敷衍词',
    'plan.json harness', 'plan.json 标准化失败', 'decision packet 不可用',
    'book inputs invalid', 'book totals mismatch:',
    '仓位支配度不符', '判断与计划股数冲突', '执行计数口径不符',
    'plan.json watch_levels', '[RATIONALE_PRICE_SCALE]',
    '引用了 private topic', prose_claims.ISSUE,
]  # table mismatch, cross-generation output and placeholder prose are critical


def categorize(issues):
    return categorize_issues(issues, CRITICAL_KEYWORDS, warn_max=4)


from clawock.prose_validation import check_universal_hard_defects, peer_style_issues
from clawock.harness.validation import (
    Advisory,
    FORBIDDEN_PHRASES,  # one table for all three entries
    categorize_issues,
    check_identifier_leak,
    check_numeric_claims,
    with_compute_receipts,
    check_md_table_column_consistency,
    check_pipeline_self_reference,
    mentions_ticker,
    postflight_exit_code,
    product_status,
    section_prose_lines,
    split_advisory,
    validate_forbidden_phrases,
)
from ._harness_common import (  # noqa: E402
    dashboard_publication_state,
    git_cmd as _git,
    push_with_rebase_retry,
    rebuild_dashboard,
)
from . import brief_versions  # noqa: E402
from clawock.harness.brief_versions import (
    REVISION_NOTICE_PREFIX, report_sha256, without_revision_notice as _without_revision_notice,
)
from .brief_card import brief_url, build_brief_card  # noqa: E402
from . import risk_notices  # noqa: E402
from .run_usage import footer as run_usage_footer  # noqa: E402
from ._watchdog_common import (  # noqa: E402
    resolve_wechat_target, send_postflight_wechat,
    cosend_telegram as _cosend_telegram, already_delivered,
    delivered_channels, slot_shipped,
    claim_send, log, send_per_policy, send_under_claim,
    brief_delivered_channels, brief_delivery_lock,
)
from clawock.harness import brief_render, brief_sidecars  # noqa: E402

send_wechat = partial(send_postflight_wechat, report_gateway=True)
cosend_telegram = partial(_cosend_telegram, report_gateway=True)


def log_decisions(today):
    """Upsert today's validated, normalized plan into the v2 decision ledger.

    Return ``False`` when the plan is absent/unreadable or a non-empty v2
    plan cannot be booked safely.
    ``maybe_commit`` treats that as a publication failure after delivery, so the
    run is visible and retryable instead of committing a day whose decisions
    silently never reached the ledger.

    `simulated_entry_price` is never backfilled here (#1003): it used to be
    filled from portfolio.json `current_price`, whose docstring justified the
    write with `brief_preflight._resolve_pending_outcomes` — a function the v2
    refactor (a563b3c0) deleted. The live resolver, decision_v2.settle_decisions,
    derives every entry/fill from canonical memory/bars and never reads this
    field; the only consumers left render it as the public dashboard's
    plannedPrice when execution_price is absent. Backfilling it meant publishing
    a fetch-vintage quote (bars.py: previous close 7/15, intraday 5/15 on 00100)
    as a price nobody ever planned. What the LLM authored stays; nothing is
    invented."""
    plan_path = WS / 'memory' / f'{today}-plan.json'

    if not plan_path.exists():
        return False
    try:
        plan = json.loads(plan_path.read_text())
    except Exception:
        return False
    if plan.get('schema_version') != 2 or not plan.get('decisions'):
        return True
    # `normalize_plan_json` skips normalization when the plan carries an authored
    # semantic error, on purpose (it must not launder a bad action into a valid
    # default). This function re-reads the same file from disk, so on such a run
    # it sees the raw plan — every decision still without its machine-owned ids.
    # Booking that is worse than not booking it: the upsert is keyed on
    # decision_id, so the whole plan collapses onto one unaddressable row that
    # then fails the ledger check in `.githooks/pre-push` and blocks every push
    # from the host (2026-09-16, one `debate.frames` error on decision[7]).
    # Skip the booking and refuse the day's commit. Delivery happens before
    # maybe_commit, so the reader still gets the brief; the non-zero postflight
    # result then forces this plan to be fixed and re-run. The delivery marker
    # makes that retry idempotent, and the corrected run books every decision.
    # Settlement is skipped with booking — they share one locked write.
    unkeyed = [d for d in plan['decisions'] if not d.get('decision_id')]
    if unkeyed:
        print(f'warn: plan.json not normalized ({len(unkeyed)} decision(s) without '
              'decision_id) — decisions not booked this run', file=sys.stderr)
        return False
    # One load, mutate in memory, write once only if something changed (#916):
    # the old sequence was upsert(load+write) then load+settle+write — two full
    # rewrites per brief even on the common no-new-decisions day.
    # The lock spans load..write so `mark-followed` cannot land in between and be
    # overwritten by this run's older copy (#1482).
    # A raise here (disk full, lock, a malformed row) used to escape maybe_commit
    # after delivery; it is the same unbooked day as above and gets the same
    # visible, retryable refusal (#1876). write_decisions is atomic, so nothing
    # was half-written.
    try:
        with decision_v2.ledger_lock():
            ledger = decision_v2.load_decisions()
            before = json.dumps(ledger, ensure_ascii=False, sort_keys=True)
            inserted, updated = decision_v2.upsert_plan_decisions(
                plan, ledger=ledger, write=False)
            settled = decision_v2.settle_decisions(ledger)
            after = json.dumps(ledger, ensure_ascii=False, sort_keys=True)
            if after != before:
                decision_v2.write_decisions(ledger)
    except Exception as exc:  # noqa: BLE001 — every failure means "not booked"
        print(f'warn: decisions.jsonl booking failed ({type(exc).__name__}: {exc}) '
              '— decisions not booked this run', file=sys.stderr)
        return False
    print(f'  decisions.jsonl: +{inserted}, updated {updated}, settled {settled} ({len(ledger)} total)')
    return True


def write_publish_gate(status, today, *, reason=None):
    """Machine-readable publish gate the off-host fallback workflow reads before it
    commits. The fallback runs on a fresh GH-Action checkout where a broad
    `git add … && commit && push` is its own committer and cannot see maybe_commit's
    `status == 'fail'` refusal — so a failing brief was published anyway. This file
    carries the same verdict across the process boundary. Fail-closed by contract:
    the workflow must treat a MISSING file (postflight crashed before here) as
    do-not-publish, so only an explicit publish_ok=true releases a commit."""
    gate = {'today': today, 'status': status, 'publish_ok': status != 'fail',
            'written_at': datetime.now().isoformat()}
    if reason:
        gate['reason'] = reason
    p = WS / 'logs' / 'brief_postflight_status.json'
    p.parent.mkdir(parents=True, exist_ok=True)
    safe_write_text(str(p), json.dumps(gate, ensure_ascii=False) + '\n')
    return gate


def record_risk_stances(today, workspace=None):
    """File what today's plan did with each breach allowed to stand (reissue/stand).

    The harness writes it, from the validated plan — the model never touches the
    breach ledger (#1433 is what a model-written ledger field looks like). A failure
    here must not cost the day's commit: the rails then count from the last filed
    reissue, which errs toward raising the breach again sooner, not later.
    """
    ws = Path(workspace) if workspace else WS
    try:
        plan = json.loads((ws / 'memory' / f'{today}-plan.json').read_text(encoding='utf-8'))
        return risk_discipline.record_stances(
            ws / 'memory' / 'risk_breaches.json', today, plan.get('decisions') or [])
    except Exception as exc:  # noqa: BLE001 — see docstring
        print(f'warn: risk stance filing failed: {type(exc).__name__}: {exc}', file=sys.stderr)
        return []



def _existing(*paths):
    """The paths that exist under the workspace (for an optional `git add`)."""
    return [path for path in paths if (WS / path).exists()]

#: The whole research run: 28 adjusted series fetched, then the walk-forward.
#: About a minute on the host; the bound is for a provider that hangs.
STRATEGY_LAB_TIMEOUT_SECONDS = 300


def record_strategy_lab():
    """Run the strategy lab on the bars this brief just settled, into its ledger.

    `memory/bars` gained yesterday's sessions in preflight, so this is the
    first moment the lab can see them. The run appends one row per mounted
    strategy to `memory/strategy-lab/ledger.jsonl` (and registers a cleared
    candidate); the `memory/` pathspec of the commit below publishes both.
    Research evidence must not cost the brief its commit: any failure is a
    warning on stderr.
    """
    if os.environ.get('CLAWOCK_STRATEGY_LAB_RECORD_DISABLED') == '1':
        return False
    try:
        done = subprocess.run(
            [sys.executable, '-m', 'clawock', 'strategy-lab', 'record'], cwd=str(WS),
            capture_output=True, text=True, timeout=STRATEGY_LAB_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f'  warn: strategy lab not recorded: {type(exc).__name__}', file=sys.stderr)
        return False
    for line in done.stdout.splitlines():
        print(f'  strategy lab: {line}')
    if done.returncode:
        print(f'  warn: strategy lab exited {done.returncode}: {done.stderr.strip()[-300:]}',
              file=sys.stderr)
    return done.returncode == 0


def maybe_commit(status, today, dry_run=False, *, after_delivery=False, timings=None):
    if status == 'fail':
        return False, 'skipped (status=fail)'
    # --dry-run used to reach ONLY send_wechat/cosend_telegram, so `postflight --dry-run`
    # still ran log_decisions + rebuilt the dashboard + committed + PUSHED — i.e. it
    # published for real while reporting itself as a dry run (2026-07-16: a --dry-run
    # meant as a validation check pushed the day's brief to origin). A dry run must not
    # write to the ledger or to origin.
    if dry_run:
        return False, 'skipped (dry-run)'

    # Refuse to publish if today's non-empty v2
    # plan cannot be addressed in the ledger: returning success here would make
    # those decisions permanently disappear because no later job backfills old
    # plan files. A retry after the model fixes the authored semantic error skips
    # duplicate delivery via its marker, normalizes the plan, and books it.
    started = monotonic()
    booked = log_decisions(today)
    if timings is not None:
        timings['decisions_s'] = round(monotonic() - started, 3)
    if not booked:
        return False, 'ledger booking blocked: plan.json decisions were not booked (see stderr)'
    started = monotonic()
    record_risk_stances(today)
    if timings is not None:
        timings['risk_stances_s'] = round(monotonic() - started, 3)
    # The strategy lab reads settled memory/bars and writes its own ledger; the
    # dashboard build reads neither. Run both so the daily brief's publication
    # wait is the slower step instead of their sum, joining both before any
    # commit add so the committed set still contains the lab's row.
    pool = ThreadPoolExecutor(max_workers=1)
    lab_timing = {}

    def run_strategy_lab():
        lab_started = monotonic()
        try:
            lab_timing['recorded'] = record_strategy_lab()
        finally:
            lab_timing['s'] = round(monotonic() - lab_started, 3)

    lab_future = pool.submit(run_strategy_lab)
    dashboard_started = monotonic()
    dashboard_error = None
    try:
        publication = rebuild_dashboard(brief_path=f'memory/{today}-pre-open.md')
    except BaseException as exc:  # preserve the dashboard error after joining
        dashboard_error = exc
        publication = None
    finally:
        if timings is not None:
            timings['dashboard_s'] = round(monotonic() - dashboard_started, 3)
        try:
            lab_future.result()
            lab_error = None
        except BaseException as exc:
            lab_error = exc
        finally:
            pool.shutdown(wait=True)
            if timings is not None and 's' in lab_timing:
                timings['strategy_lab_s'] = lab_timing['s']
    if os.environ.get('CLAWOCK_STRATEGY_LAB_RECORD_DISABLED') != '1':
        try:
            from clawock.strategy_lab import daily
            ready = lab_timing.get('recorded') and publication and publication[0]
            daily.write(WS, datetime.now(daily.HK), bool(ready and not lab_error))
        except Exception as exc:
            print(f'  warn: daily research receipt failed: {exc}', file=sys.stderr)
    if dashboard_error is not None:
        raise dashboard_error
    if lab_error is not None:
        raise lab_error
    if data_plane_only():
        archive_ok, archive_detail = publication
        return archive_ok, archive_detail

    msg_suffix = ' (validation warnings)' if status == 'warn' else ''
    # risk.json / lev_regime.json / benchmark.json are rebuilt fresh by this
    # preflight every morning but were never committed — origin's copies went
    # stale, so GH-Action dashboard rebuilds (fresh checkout) regressed the 🚦
    # guardrail / 🧭 regime / benchmark curve to day-old values until the next
    # local push overwrote them again (found 2026-06-10; same class as the
    # 06-05 sidecar-strip bug). The daily brief commit is their natural ride.
    # The rest of preflight's write set, added 2026-07-16 for the same reason and
    # found the same way: each is built fresh every morning and was never committed,
    # so origin only moved when an unrelated commit happened to sweep it up
    # (t0_setups/em_news last rode in on a docs commit, 940aaa9). Between those
    # accidents the public dashboard served stale Chinese news and a T0 history with
    # holes, and guardrail_history — which README leans on for the "风控纪律" claim —
    # silently lost samples on every fresh checkout. macro/sentiment/influencer/
    # us_news_digest are deliberately NOT here: GH Actions own those, preflight only
    # reads them, and committing them from this side would fight the workflow.
    # The manifest-listed dashboard outputs are deliberately absent: #314 untracked them,
    # and `git add` on a gitignored path fails rather than skipping — it would
    # abort this entire commit, which carries portfolio.json, the decision
    # ledger and the whole preflight write set.
    # The evidence artifact joined 2026-08-06 (#345) as the next instance of
    # exactly the failure above: preflight rebuilds it every morning via
    # build_evidence.py and nothing ever staged it, so the published copy sat on
    # numbers from 08-02 (claiming "留痕 38 天" against artifacts saying 42) while
    # live carried a permanently dirty file for other pushes to trip over. It
    # lived at `site/evidence.md`, outside every directory-scoped `git add` above
    # — the same gap MEMORY.md/DREAMS.md needed commit_dreaming.sh for.
    #
    # It moved to `assets/data/evidence.json` on 2026-09-12 when the standalone
    # page was retired. The path changed; the reason this line exists did not, and
    # a reader who finds this comment should not have to rediscover it.
    # This generation owns today's plan, page, snapshot and the single-file
    # ledgers it appended to. The old whole-directory `memory/` staged whatever
    # a timed-out earlier run had left behind, so 2026-11-09's page was published
    # under 2026-11-10's commit title (#3354). Bars and strategy-lab are
    # directory-scoped because their files are not day-named, but they still
    # only receive this generation's writes.
    day_paths = _existing(f'memory/{today}-plan.json',
                          f'memory/{today}-pre-open.md',
                          # Directory-scoped: today's snapshot AND the cold-file
                          # moves preflight's roll makes (#1040). A single
                          # `{today}.json` path left both the archive adds and
                          # the tracked deletions behind.
                          'memory/snapshots/',
                          'memory/bars/', 'memory/strategy-lab/',
                          'memory/decisions.jsonl',
                          # The ledgers THIS generation appends to. They are
                          # append-only, not day-named, so staging the whole file
                          # is the same contract as decisions.jsonl (#3409).
                          'memory/risk_breaches.json',
                          'memory/proposals.jsonl',
                          'memory/fx-rates.jsonl',
                          'memory/bar-conflicts.jsonl')
    # Today's immutable renders and the pointer the page matches. The directory
    # is staged only once capture wrote its index: an empty leftover directory
    # would make `git add` fail and take the whole commit with it. Older dates'
    # archives are never swept into this commit.
    version_dir = f'memory/brief-versions/{today}/'
    if (WS / version_dir / 'index.json').is_file():
        day_paths.append(version_dir)
    add_args = ['add', *day_paths, 'portfolio.json',
                'assets/data/risk.json',
                'assets/data/lev_regime.json', 'assets/data/benchmark.json',
                'assets/data/quant_signals.json',
                'assets/data/quant_signals_history.jsonl',
                'assets/data/quant_signal_review.json',
                'assets/data/cross_sectional_factor.json',
                'assets/data/cross_sectional_factor_history.jsonl',
                'assets/data/bar_signal_history.jsonl',
                'assets/data/decision_map.json',
                'assets/data/peer_residual.json',
                'assets/data/peer_residual_history.jsonl',
                'assets/data/catalysts.json',
                'assets/data/news_evidence_graph.json',
                'assets/data/news_evidence_history.jsonl',
                # 滚动窗口的冷段（#951）。目录里有 .gitkeep，所以
                # 归档还没生成的日子这条 pathspec 也匹配得到 ——
                # 匹配不到 git add 会失败，而失败会带走整次提交。
                'assets/data/archive/',
                'assets/data/em_news.json',
                'assets/data/guardrail_history.jsonl',
                'assets/data/t0_setups.json',
                'assets/data/t0_setups_history.jsonl',
                'assets/data/t0_setup_review.json',
                'assets/data/brief_projection.json',
                'logs/dashboard_build_status.json',
                'assets/data/evidence.json',
                # Left-side forward sample (observe mode). Staged only
                # once preflight has written it: an unmatched pathspec
                # fails the whole add, and the commit with it.
                *_existing('assets/data/left_side_history.jsonl')]
    add_ok, add_out = _git(*add_args)
    if not add_ok:
        return False, f'git add failed: {add_out[-200:]}'

    subject = 'revise daily deep brief' if after_delivery else 'daily deep brief'
    commit_paths = add_args[1:]
    commit_ok, commit_out = _git('commit', '-m', f'memory: {subject} {today}{msg_suffix}',
                                 '--', *commit_paths)
    if not commit_ok:
        # git words "nothing staged" by whatever else is dirty in the checkout
        # ("no changes added to commit" on the live host), so the index is
        # asked instead (0 = no diff), as intraday_postflight does.
        clean, _ = _git('diff', '--cached', '--quiet')
        if clean:
            return True, 'nothing to commit (idempotent)'
        return False, commit_out[-200:]

    # Push so Pages picks it up; rebase + retry handles races with GH Action commits
    push_ok, push_out = push_with_rebase_retry()
    if push_ok:
        return True, 'committed + pushed'
    return False, f'committed (push failed: {push_out[-150:]})'


def classify_commit_outcome(commit_ok, commit_msg):
    """The data-plane state maybe_commit's outcome settles on its own.

    `None` means it settles nothing — the commit landed, so the dashboard build
    status file is the authority on whether the public data plane is current.

    maybe_commit returns False for three different things, and #1457 printed all
    three as `failed`: a push that did not reach origin (a real failure), but also
    a dry run and a brief that was rejected before any commit was attempted —
    neither of which touched the data plane. A `--dry-run` is the run you make
    specifically to check the wiring, and it was reporting
    `data_plane_status: failed` next to `commit_msg: skipped (dry-run)`: the same
    run, two contradictory claims. `committed_local` is the vocabulary
    report_postflight.classify_data_plane and intraday_postflight.publish_data_plane
    already use for a commit that exists locally but lost its push.
    """
    if commit_msg.startswith('skipped'):
        return 'skipped'
    if 'push failed' in commit_msg:
        return 'committed_local'
    if not commit_ok:
        return 'failed'
    return None


def _ensure_jekyll_front_matter(md_path, date):
    """Prepend Jekyll front matter so Pages can render the brief in-site (not via github.com blob)."""
    if not md_path.exists():
        return
    try:
        content = md_path.read_text()
    except Exception:
        return
    # Already has valid front matter?
    if content.startswith('---\n') and 'layout:' in content.split('---', 2)[1][:200]:
        return
    # Strip stale empty `---\n\n` if present
    if content.startswith('---\n\n') and 'layout:' not in content[:200]:
        content = content[5:].lstrip()
    # Per-page meta description → unique, keyword-rich (the `default` layout emits it
    # as <meta name=description>). Without this every brief falls back to the site-wide
    # description = duplicate meta across all pages = near-zero long-tail SEO. The date
    # makes each one unique; the keywords target the topics people actually search.
    desc = (f'clawock 盘前深度简报 {date}：港股 + 美股真实持仓的多空辩论、量化因子、'
            f'风控硬闸与 AI 自评战绩（诚实公开，承认主动操作跑输躺平）。')
    fm = (f'---\nlayout: default\ntitle: 盘前深度简报 · {date}\n'
          f'description: "{desc}"\n---\n\n')
    # Atomic write — the GHA fallback publishes this file straight to Pages; a
    # torn write here would ship half a brief.
    safe_write_text(str(md_path), fm + content)


# A re-run after the card shipped re-renders the report, and the skill sends
# the agent back exactly once to do that (`projection_status: invalid`). The
# card kcn already has then links to a page that no longer says what it said
# at delivery, and nothing said so: the 2026-10-20 card warned that the
# judgment layer was dropped while the page behind its link had it restored
# five minutes later, unsourced figures removed (#3105). The re-send stays
# skipped (2026-07-11 dup fix); the revision is said on the page and counted.
def _hkt_clock(at):
    return at.astimezone(workflow_outcomes.HKT).strftime('%H:%M')


def _write_revision_notice(md_path, notice):
    """Put `notice` under the page title (None: take any notice out)."""
    original = md_path.read_text(encoding='utf-8')
    lines = _without_revision_notice(original).split('\n')
    if notice:
        # Under the title: the first thing a reader arriving from the card sees.
        at = next((i + 1 for i, line in enumerate(lines) if line.startswith('# ')), None)
        if at is None:
            at = (lines.index('---', 1) + 1
                  if lines and lines[0] == '---' and '---' in lines[1:] else 0)
        if at < len(lines) and lines[at] == '':
            at += 1
        lines[at:at] = [notice, '']
    updated = '\n'.join(lines)
    if updated != original:
        safe_write_text(str(md_path), updated)


def _receipt_sent_at(receipt):
    """The HKT instant a delivery receipt records, or None if it cannot tell."""
    try:
        return datetime.fromtimestamp(int(receipt['ts']) / 1000, workflow_outcomes.HKT)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def _bind_legacy_delivery(receipt, receipt_path, today):
    """Name the archived version a pre-version-chain receipt delivered.

    Receipts written before this module carry only `report_sha256`.  When that
    digest still names an archived version, the binding is a fact, not a guess:
    record it so the notice and later readers can say `v1` instead of a digest.
    A digest no archived version matches is left alone.
    """
    delivered = receipt.get('report_sha256')
    if not delivered or receipt.get('brief_version'):
        return None
    row = brief_versions.find_by_sha(WS, today, delivered)
    if row is None:
        return None
    sent = _receipt_sent_at(receipt)
    try:
        brief_versions.record_delivery(
            WS, today, row['id'], at=sent,
            channels={'wechat': receipt.get('sent_ok') is True,
                      'telegram': receipt.get('tg_ok') is True},
            receipt_name=Path(receipt_path).name)
        receipt.update({'brief_version': row['id'],
                        'brief_version_path': row.get('path'),
                        'brief_version_sha256': row.get('sha256')})
        safe_write_json(str(receipt_path), receipt)
    except Exception as exc:  # noqa: BLE001 — the notice can still use the digest
        print(f'warn: could not bind the delivered brief version: '
              f'{type(exc).__name__}: {exc}', file=sys.stderr)
        return row
    return row


def _revision_notice(delivered_id, current_id, sent_at, revised_at, archive):
    """One blockquote naming both sides of the rewrite, with the archive if any."""
    if delivered_id and current_id:
        body = (f'{REVISION_NOTICE_PREFIX}：'
                + (f'今天的卡片 {sent_at} HKT 送达 {delivered_id}；' if sent_at
                   else f'今天的卡片送达 {delivered_id}；')
                + f'本页于 {revised_at} HKT 更新为 {current_id}。'
                + (f'送达版存档：{archive}。' if archive else '')
                + '卡片内容以送达版为准，本页始终展示当前版。')
    else:
        body = (f'{REVISION_NOTICE_PREFIX}：'
                + (f'今天的卡片 {sent_at} HKT 送达后，' if sent_at
                   else '今天的卡片送达后，')
                + f'本页于 {revised_at} HKT 按修正后的判断重新生成；'
                + '卡片内容是送达时的版本，与本页如有出入，以本页为准。')
    return body


def note_revision_after_delivery(md_path, receipt_path, today, *, job_name,
                                 version=None):
    """Say so when the report about to be committed is not the one delivered.

    The receipt carries `report_sha256` and, since the version chain, the
    `brief_version` whose card went out. A different current version now gets a
    notice under the page title naming both versions and linking the archived
    delivered one; it is re-added on every later re-run of that version. Each
    distinct revision is counted once in `brief-revision-{date}.json` and as a
    `content_revised_after_delivery` degradation. A receipt from before the
    chain is bound to its archived digest when that digest still exists; one
    that cannot be resolved keeps the digest-only wording rather than inventing
    a version.
    """
    receipt = delivery_receipts.read_receipt(receipt_path) or {}
    delivered = receipt.get('report_sha256')
    current = report_sha256(md_path)
    if not delivered or not current:
        return None

    _bind_legacy_delivery(receipt, receipt_path, today)
    delivered_id = receipt.get('brief_version')
    current_row = version
    if not isinstance(current_row, dict) and current != delivered:
        current_row = brief_versions.find_by_sha(WS, today, current)
    current_id = (current_row or {}).get('id') if current != delivered else delivered_id

    if current == delivered:
        # Back to the delivered text (or a render that kept the old file):
        # nothing to say, and no stale notice either.
        _write_revision_notice(md_path, None)
        return None
    state_path = Path(receipt_path).parent / f'brief-revision-{today}.json'
    try:
        state = json.loads(state_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        state = {}
    if not isinstance(state, dict) or state.get('delivered_report_sha256') != delivered:
        state = {'delivered_report_sha256': delivered, 'revisions': []}
    revisions = [row for row in state.get('revisions') or [] if isinstance(row, dict)]
    revision = next((row for row in revisions if row.get('report_sha256') == current), None)
    first_seen = revision is None
    if first_seen:
        revision = {'at': datetime.now(workflow_outcomes.HKT).isoformat(timespec='seconds'),
                    'report_sha256': current}
        if current_id:
            revision['brief_version'] = current_id
        revisions.append(revision)
        state['revisions'] = revisions
        safe_write_json(str(state_path), state)
    sent = _receipt_sent_at(receipt)
    sent_at = _hkt_clock(sent) if sent else None
    revised_at = _hkt_clock(datetime.fromisoformat(revision['at']))
    delivered_row = (brief_versions.find_by_sha(WS, today, delivered)
                     if delivered_id else None)
    archive = brief_versions.archive_url(WS, delivered_row) if delivered_row else ''
    _write_revision_notice(md_path, _revision_notice(
        delivered_id, current_id, sent_at, revised_at, archive))
    if first_seen:
        delivered_name = delivered_id or delivered[:12]
        current_name = current_id or current[:12]
        workflow_outcomes.note_degradation(
            None, 'content_revised_after_delivery',
            f'{today} 简报卡{f" {sent_at}" if sent_at else ""} 送达后报告被改写'
            f'（{delivered_name} → {current_name}，第 {len(revisions)} 版修订）；'
            f'原投递版本保留，页面已加修订说明',
            group=job_name)
    return {'delivered_at': sent_at, 'revised_at': revision['at'],
            'delivered_report_sha256': delivered, 'report_sha256': current,
            'delivered_version': delivered_id, 'current_version': current_id,
            'archive': archive or None,
            'revision': len(revisions), 'counted': first_seen}


def _judgment_gap_issues(judgment_path, decision_packet):
    """What the reader will be missing, said before the brief ships.

    Split deliberately: an absent judgment leaves the rendered report's Tier
    2/3, sector, macro and calibration sections empty, while an invalid one
    still renders (the renderer reads what is there) but is dropped from the
    Pages projection. Those are different losses and the operator should not
    have to guess which one happened.

    An unparseable file (a truncated write) is worse than both: the renderer
    cannot load it, writes nothing and leaves yesterday's pre-open.md on disk,
    which validate_markdown then passes. So its wording carries `解析失败`, the
    same critical keyword as the plan side, and the brief fails closed (#2078).
    """
    try:
        overlay = json.loads(Path(judgment_path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return ['judgment 缺失：报告的辩论段（Tier 2/3、板块、大盘、校准）会是空的']
    except (OSError, ValueError) as exc:
        return [f'judgment 解析失败（{exc}）：简报无法重新渲染，pre-open.md 会保留上一次的内容']
    if decision_packet is None:
        return []
    overlay_issues = brief_decision_packet.validate_judgment_overlay(
        decision_packet, overlay)
    if not overlay_issues:
        return []
    shown = '；'.join(overlay_issues[:2])
    more = f'（共 {len(overlay_issues)} 条）' if len(overlay_issues) > 2 else ''
    return [f'judgment 未通过校验{more}：{shown} —— 报告按原文渲染，'
            'Pages projection 会丢掉整个判断层']


def _card_self_reference_issues(judgment_path):
    """Pipeline vocabulary in the one model-written line of the WeChat card.

    The card's 核心结论 is `judgment.portfolio_assessment` verbatim; every other
    card line is rendered by brief_render (its `driven_by=` / `hold_and_watch`
    are harness-owned and deliberate), so only this field is checked. The page's
    debate sections quote the decision packet on purpose and are left alone.
    """
    try:
        overlay = json.loads(Path(judgment_path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []  # _judgment_gap_issues already reports it
    assessment = overlay.get('portfolio_assessment') if isinstance(overlay, dict) else None
    if not isinstance(assessment, str):
        return []
    return check_pipeline_self_reference(assessment, label='微信卡核心结论')


# The per-ticker judgment prose `brief_render` prints on the page (#2139: the
# first version of this gate read only the portfolio-level prose, so every
# field below reached the page and the card unchecked). Verdict/disposition
# are the contract's enums, not prose. tests/test_brief_plan_leak.py renders a
# row with every field marked and holds this list equal to what shows up.
JUDGMENT_ROW_PROSE = ('fundamentals', 'sentiment_read', 'cross_market',
                      'rationale', 'falsifier', 'peer_read',
                      'assessment', 'counterargument', 'next_evidence')


def _judgment_fields(overlay):
    narrative = overlay.get('narrative') or {}
    texts = [overlay.get('portfolio_assessment'),
             overlay.get('portfolio_counterargument')]
    if isinstance(narrative, dict):
        for key, value in narrative.items():
            if key == 'risk_voice_first':  # controls ordering; not displayed as prose
                continue
            if isinstance(value, str):
                texts.append(value)
            elif isinstance(value, list):
                texts.extend(item for item in value if isinstance(item, str))
    for row in overlay.get('ticker_judgments') or []:
        if isinstance(row, dict):
            texts.extend(row.get(key) for key in JUDGMENT_ROW_PROSE)
    return [value for value in texts if isinstance(value, str)]


def _judgment_text(overlay):
    return '\n'.join(_judgment_fields(overlay))


def _judgment_blocks(overlay):
    """Join independent JSON fields with blank lines so separate rows are distinct paragraphs."""
    return '\n\n'.join(_judgment_fields(overlay))


def _peer_divergence_issues(judgment_path, context, *, overlay=None):
    tickers = [t for t, row in (context.get('peer_scan') or {}).items()
               if row.get('divergence_signal')]
    if not tickers:
        return []
    try:
        if overlay is None:
            overlay = json.loads(judgment_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        overlay = {}
    if not isinstance(overlay, dict):
        overlay = {}
    prose = _judgment_text(overlay)
    # A dedicated peer read already identifies its ticker in the judgment row.
    peer_reads = {row.get('ticker') for row in overlay.get('ticker_judgments') or []
                  if isinstance(row, dict) and isinstance(row.get('peer_read'), str)
                  and row['peer_read'].strip()}
    missing = [t for t in tickers if t not in peer_reads and not mentions_ticker(prose, t)]
    if missing:
        return [f'简报判断正文漏写 divergence 信号 ticker: {missing} '
                f'(preflight 标了 {len(tickers)} 个，正文漏 {len(missing)} 个)']
    return []


def _judgment_identifier_issues(judgment_path):
    """Flag internal field names and universal hard defects in published brief prose."""
    try:
        overlay = json.loads(Path(judgment_path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []  # _judgment_gap_issues reports unreadable judgment
    if not isinstance(overlay, dict):
        return []
    prose = _judgment_text(overlay)
    blocks = _judgment_blocks(overlay)
    return (check_identifier_leak(prose, label='简报判断正文')
            + check_universal_hard_defects(blocks, label='简报判断正文'))


# Published plan prose: rationale/condition also flow through `decision.plans._entry`
# into `plan_context`; hypothesis/method appear directly in the brief. The context
# is carried by later reports and intraday contexts, whose prose repeats them
# to kcn. Replaying 2026-08-31..09-14: all 13 delivered leaks had the term in
# their plan_context, 166 of 189 slot contexts carried "packet", and every
# plan.json since 08-26 wrote it into a rationale. The report-side rule and
# check (#1512) only see the copy; this is where it enters.
PLAN_DOWNSTREAM_TEXT = (('rationale',), ('condition', 'description'),
                        ('hypothesis',), ('method',))


def _plan_self_reference_issues(plan, *, structured=False):
    rows = plan.get('decisions') if isinstance(plan, dict) else None
    texts = []
    for row in rows or []:
        for path in PLAN_DOWNSTREAM_TEXT:
            node = row
            for key in path:
                node = node.get(key) if isinstance(node, dict) else None
            if isinstance(node, str):
                texts.append(node)
    prose = '\n'.join(texts)
    blocks = '\n\n'.join(texts)
    return (check_pipeline_self_reference(prose, label='plan 理由/触发条件')
            + check_identifier_leak(prose, label='plan 理由/触发条件')
            + check_universal_hard_defects(blocks, label='plan 理由/触发条件', structured=structured))


def _brief_numeric_issues(judgment_path, plan, context, *, overlay=None):
    """Check all published model prose, with each ticker row's identity intact."""
    if prose_claims.typed(context):
        return []
    from clawock.portfolio.guardrail import plan_trim_projections
    context = {**(context or {}), 'plan_trim_projections': [], 'plan_book_trim_projections': []}
    if overlay is None:
        try:
            overlay = json.loads(Path(judgment_path).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            overlay = {}
    texts = []
    if isinstance(overlay, dict):
        texts.extend(overlay.get(key) for key in
                     ('portfolio_assessment', 'portfolio_counterargument'))
        narrative = overlay.get('narrative') or {}
        if isinstance(narrative, dict):
            for value in narrative.values():
                texts.extend(value if isinstance(value, list) else [value])
        for row in overlay.get('ticker_judgments') or []:
            if isinstance(row, dict):
                prose = '\n'.join(row[key] for key in JUDGMENT_ROW_PROSE
                                  if isinstance(row.get(key), str))
                texts.append(f"- **{row.get('ticker', '')}** ·\n{prose}")
    # A decision's own machine fields are a source for its own prose: the
    # rationale restating `size.shares` was reported as a number the context
    # never states (#2636). Numbers only — `size.note` is model prose.
    own_fields = []
    scoped_prose = []
    for row in (plan or {}).get('decisions') or []:
        if isinstance(row, dict):
            prose = '\n'.join(value for value in (row.get('rationale'),
                             (row.get('condition') or {}).get('description'),
                             row.get('hypothesis'), row.get('method'))
                             if isinstance(value, str))
            one_decision = {'decisions': [row]}
            projections = plan_trim_projections(context, one_decision)
            book_projections = plan_trim_projections(context, one_decision, at_book_mark=True)
            context['plan_trim_projections'].extend(projections)
            context['plan_book_trim_projections'].extend(book_projections)
            scoped_prose.append((row.get('ticker'), prose, next(iter(projections), None),
                                 next(iter(book_projections), None)))
            size = row.get('size')
            if isinstance(size, dict):
                own_fields.append({key: value for key, value in size.items()
                                   if isinstance(value, (int, float)) and not isinstance(value, bool)})
    if own_fields and isinstance(context, dict):
        context = {**context, 'plan_decision_sizes': own_fields}
    from clawock.decision.plan_prose import judgment_plan_share_conflicts
    numeric_context = context if prose_claims.enabled(context) else with_compute_receipts(context, WS)
    return (judgment_plan_share_conflicts(plan, overlay)
            + check_numeric_claims('\n'.join(value for value in texts if isinstance(value, str)),
                                   numeric_context, scoped_prose=scoped_prose))


def _reject_failed_preflight(today, context, job_name, slot, *, shipped, dry_run, preview_only):
    """Keep a failed preflight generation out of publication and delivery."""
    if context and context.get('status') in {'price_refresh_failed', 'portfolio_integrity_failed', 'preflight_timeout'}:
        failure_reason = context['status']
        # What is on disk now is a failed generation, whoever shipped today:
        # the off-host committer must not publish it either way.
        if not preview_only:
            write_publish_gate('fail', today, reason=failure_reason)
        if shipped:
            print(f'idempotency: brief already delivered today — {failure_reason} on this '
                  f'attempt is not filed over the delivered slot', file=sys.stderr)
            print(json.dumps({'status': 'already_delivered', 'date': today,
                              'issues': context.get('issues', []),
                              'publication_ready': False, 'wechat_sent': True,
                              'reason': failure_reason}, ensure_ascii=False))
            return 0
        workflow_outcomes.record_stage(
            job_name, 'postflight', 'failed', slot=slot, dry_run=dry_run,
            reason=failure_reason,
        )
        print(json.dumps({'status': 'fail', 'date': today,
                          'issues': context.get('issues', []),
                          'publication_ready': False,
                          'reason': failure_reason}, ensure_ascii=False))
        return 2
    return None


@dataclass
class _BriefDraft:
    issues: list
    decision_packet: dict | None
    structured: bool
    judgment_path: Path
    resolved_judgment: dict | None
    renderer: prose_claims.ClaimRenderer | None
    authored_plan_path: Path | _InMemoryPlanPath
    normalized_plan: dict | None
    normalization_issues: list


def _read_brief_draft(today, plan_path, ctx_path, context, context_issue, *, dry_run):
    """Load the generation bundle and validate the authored plan and judgment."""
    issues = []
    if context_issue:
        issues.append(context_issue)
    manifest_path = ctx_path.with_suffix('') / 'manifest.json'
    decision_packet = None
    if context is not None:
        issues += brief_context.validate_run_bundle(ctx_path, manifest_path)
        try:
            decision_packet = brief_decision_packet.read_packet(manifest_path)
        except Exception as exc:
            issues.append(f'decision packet 不可用: {exc}')
    structured = prose_claims.enabled(context)
    judgment_path = WS / 'memory' / '.tmp' / f'brief-judgment-{today}.json'
    resolved_judgment = None
    renderer = None
    authored_plan_path = plan_path
    if structured:
        try:
            draft = json.loads(brief_prose.plan_draft_path(WS, today).read_text(encoding='utf-8'))
            overlay = json.loads(judgment_path.read_text(encoding='utf-8'))
            ctx = with_compute_receipts(context, WS)
            renderer = prose_claims.ClaimRenderer(
                ctx, packet=decision_packet, receipts=ctx.get('compute_receipts', ()))
            if decision_packet:
                draft = brief_decision_packet.bind_full_position_cuts(draft, decision_packet)
            authored_plan_path = _InMemoryPlanPath(plan_path, brief_prose.render_plan(draft, renderer))
            resolved_judgment = brief_prose.render_judgment(overlay, renderer)
            issues.extend(renderer.issues)
            if overlay.get('context_generation_id') != context['generation_id']:
                issues.append(f'{prose_claims.ISSUE} judgment context_generation_id 缺失或跨代')
            if decision_packet:
                findings = brief_decision_packet.validate_judgment_overlay(
                    decision_packet, resolved_judgment)
                if findings:
                    issues.append(f'judgment 未通过校验：{"；".join(findings[:2])}')
        except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
            issues.append(f'{prose_claims.ISSUE} 简报草稿不可用：{exc}')

    normalization_issues, normalized_plan = normalize_plan_json(
        authored_plan_path,
        decision_packet=decision_packet,
        write=not dry_run and not structured,
        return_plan=True,
        context=context,
    )
    issues += normalization_issues
    if structured and resolved_judgment is not None:
        issues.extend(_brief_numeric_issues(
            judgment_path, normalized_plan, context, overlay=resolved_judgment))
        issues.extend(check_pipeline_self_reference(
            resolved_judgment.get('portfolio_assessment') or '', label='微信卡核心结论'))
        issues.extend(check_identifier_leak(_judgment_text(resolved_judgment), label='简报判断正文'))
        issues.extend(check_universal_hard_defects(_judgment_blocks(resolved_judgment), label='简报判断正文',
                                                   structured=prose_claims.typed(context)))
        issues.extend(_peer_divergence_issues(judgment_path, context, overlay=resolved_judgment))
    elif not structured:
        issues.extend(_judgment_gap_issues(judgment_path, decision_packet))
        issues.extend(_card_self_reference_issues(judgment_path))
        issues.extend(_judgment_identifier_issues(judgment_path))
        issues.extend(_peer_divergence_issues(judgment_path, context or {}))
        issues.extend(_brief_numeric_issues(judgment_path, normalized_plan, context))
    issues.extend(_plan_self_reference_issues(normalized_plan, structured=prose_claims.typed(context)))
    peer_overlay = resolved_judgment if structured else None
    if peer_overlay is None:
        try:
            peer_overlay = json.loads(judgment_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            peer_overlay = {}
    if isinstance(peer_overlay, dict):
        for row in peer_overlay.get('ticker_judgments') or []:
            if isinstance(row, dict):
                issues.extend(peer_style_issues(row.get('peer_read')))
    return _BriefDraft(issues, decision_packet, structured, judgment_path, resolved_judgment,
                       renderer, authored_plan_path, normalized_plan, normalization_issues)


def _render_and_validate_brief(today, md_path, plan_path, context, draft, *, dry_run, preview_only):
    """Render the brief and run checks against the canonical report or its dry-run preview."""
    issues = draft.issues
    # Both the rendered report and the Pages projection must be current before
    # the off-host committer can publish (#520). Clear any previous verdict first.
    if not preview_only:
        write_publish_gate('fail', today, reason='pending_render_and_pages_projection')

    # The report is rendered here, from the judgment and the normalized plan —
    # the model no longer writes markdown at all (see clawock.harness.
    # brief_render for why). Rendering after normalization is deliberate: the
    # published tables then show the same decisions the ledger records.
    rendered_markdown = None
    renderer = draft.renderer
    render_issue_start = len(renderer.issues) if renderer is not None else 0
    try:
        if draft.structured and (
            not draft.resolved_judgment or draft.authored_plan_path is plan_path
            or any(issue.startswith(prose_claims.ISSUE) for issue in issues)
        ):
            render_issues = [issue for issue in issues if issue.startswith(prose_claims.ISSUE)]
        else:
            render_input = ({'context': context, 'judgment': draft.resolved_judgment, 'claims': renderer}
                            if draft.structured else {})
            render_issues, rendered_markdown = brief_render.render_from_workspace(
                WS, today, plan=draft.normalized_plan,
                page_url=brief_url(today),
                write=not dry_run, **render_input)
    except Exception as exc:
        render_issues = [f'{type(exc).__name__}: {exc}']
    if renderer is not None:
        issues.extend(renderer.advisories)
        issues.extend(renderer.issues[render_issue_start:])
    render_failed = rendered_markdown is None
    if render_failed:
        issues.append(f"简报渲染失败: {'；'.join(render_issues) or '未生成正文'}")
    else:
        for issue in render_issues:
            print(f'warn: {issue}', file=sys.stderr)
        # One of them is counted rather than only printed. The sector sweep is
        # written by the model, and it stopped after 2026-08-27: eight sessions
        # with no `sector-scan-*.json`, the report's 板块全景 quietly degrading
        # to the read alone, and the only trace anywhere a grey 「12天前 · 待
        # brief 刷新」 on one dashboard card. A cron log nobody reads twice
        # cannot answer "since when, and how often" (#1146).
        if brief_render.SECTOR_SCAN_MISSING in render_issues and not preview_only:
            workflow_outcomes.note_degradation(
                None, 'sector_scan_missing', brief_render.SECTOR_SCAN_MISSING)

    with ExitStack() as preview:
        markdown_to_check = None if render_failed else md_path
        if not render_failed and dry_run:
            # The provenance guard also reads a file. Give every check
            # the same preview without touching the canonical report.
            directory = preview.enter_context(TemporaryDirectory(prefix='clawock-brief-'))
            markdown_to_check = Path(directory) / md_path.name
            markdown_to_check.write_text(rendered_markdown, encoding='utf-8')
        elif not render_failed:
            _ensure_jekyll_front_matter(md_path, today)

        readability = assess_brief_readability(markdown_to_check)
        if markdown_to_check is not None:
            issues += validate_markdown(markdown_to_check, context=context)
            issues += validate_shared_memory_sources(markdown_to_check, today)
            issues += readability_issues(readability)
    validation_path = (
        _InMemoryPlanPath(plan_path, draft.normalized_plan)
        if (dry_run or draft.structured) and draft.normalized_plan is not None
        else plan_path
    )
    issues += validate_plan_json(
        validation_path, context=context, decision_packet=draft.decision_packet,
        normalized=not draft.normalization_issues,
    )

    status = 'fail' if render_failed else categorize(issues)
    return status, readability, render_failed


def _materialize_brief_artifacts(today, md_path, plan_path, context, draft, status, *, dry_run):
    """Persist structured artifacts and capture the immutable delivery version."""
    issues = draft.issues
    if draft.structured and status in ('pass', 'warn') and not dry_run:
        safe_write_json(str(plan_path), draft.normalized_plan)
        sidecars = draft.judgment_path.parent
        renderer = draft.renderer
        insights_issue_start = len(renderer.issues)
        insights_advisory_start = len(renderer.advisories)
        try:
            insights = brief_sidecars.insights(sidecars / f'brief-insights-draft-{today}.json',
                                               context, renderer)
            if insights is not None:
                safe_write_json(str(sidecars / f'insights-{today}.json'), insights)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            issues.append(Advisory(f'简报复盘不可用：{exc}'))
        issues.extend(Advisory(f'简报复盘侧卡正文省略：{issue}')
                      for issue in renderer.issues[insights_issue_start:])
        issues.extend(renderer.advisories[insights_advisory_start:])
        status = categorize(issues)
    # Keep what is about to be delivered as an immutable version. This runs
    # before the card is composed (it needs the id) and before the revision
    # notice (which compares the delivered version with this one). It fails
    # open: a broken version store must not cost the day's brief.
    brief_version = None
    brief_version_error = None
    if status in ('pass', 'warn') and not dry_run:
        try:
            page_text = _without_revision_notice(md_path.read_text(encoding='utf-8'))
            brief_version = brief_versions.capture(
                WS, today, page_text,
                generation_id=(context or {}).get('generation_id'),
                at=datetime.now(workflow_outcomes.HKT))
        except Exception as exc:  # noqa: BLE001 — delivery outranks traceability
            brief_version_error = f'{type(exc).__name__}: {exc}'
            print(f'warn: brief version not recorded: {brief_version_error}',
                  file=sys.stderr)
    return status, brief_version, brief_version_error


@dataclass
class _BriefProjection:
    path: Path
    status: str
    issues: list
    ready: bool
    publication_status: str


def _write_brief_projection(today, context, draft, status, product, render_failed, *, dry_run):
    """Compile the Pages projection and write the off-host publication gate."""
    # Pages consumes a versioned projection, not the model's raw files.  Missing
    # or invalid prose is isolated: deterministic technical/risk rows still
    # publish with judgment_status=missing/invalid, and a projection exception
    # never blocks the report/plan commit.
    projection_path = sidecar_dir(WS) / 'brief_projection.json'
    projection_status = 'skipped'
    projection_issues = []
    if status in ('pass', 'warn') and draft.decision_packet and not dry_run:
        try:
            projection, projection_issues = (
                brief_decision_packet.write_pages_projection(
                    draft.decision_packet, draft.judgment_path, projection_path, plan=draft.normalized_plan,
                    **({'resolved_overlay': draft.resolved_judgment} if draft.structured else {}),
                )
            )
            projection_status = projection.get('judgment_status') or 'written'
        except Exception as exc:
            projection_status = 'failed'
            projection_issues = [str(exc)]
            print(f'warn: brief Pages projection failed: {exc}', file=sys.stderr)

    projection_ready = (
        dry_run
        or status == 'fail'
        or projection_status in {'valid', 'missing', 'invalid'}
    )
    publication_status = product if projection_ready else 'fail'
    if draft.structured and publication_status != 'fail' and not dry_run:
        try:
            brief_versions.record_artifacts(WS, today, context['generation_id'])
        except OSError as exc:
            print(f'warn: 简报产物回执未落盘：{exc}', file=sys.stderr)
    # This is the only release of the off-host committer.  Judgment validity is
    # deliberately not required: missing/invalid prose still writes a complete
    # deterministic projection.  A writer exception or absent decision packet is
    # different — no current generation was produced.
    publication_reason = None if projection_ready else 'pages_projection_failed'
    if render_failed:
        publication_reason = 'brief_render_failed'
    write_publish_gate(
        publication_status,
        today,
        reason=publication_reason,
    )
    return _BriefProjection(projection_path, projection_status, projection_issues,
                            projection_ready, publication_status)


def _write_brief_delivery_receipt(
    sent, *, dry_run, today, brief_marker, md_path, brief_version, message, card_footer,
    telegram_done, prior_receipt, receipt_delivered, data_only=False,
):
    """Persist the send result while preserving any previously delivered version."""
    # Dry-run transport returns success without sending. Keep its result
    # out of the receipt so it cannot suppress a real backstop (#1742).
    first_line = message.strip().splitlines()[0] if message.strip() else ''
    if dry_run:
        print('dry-run: skipping brief-sent marker write', file=sys.stderr)
        return False
    wechat_ok, out, telegram_ok = sent
    telegram_sent = telegram_ok and not telegram_done
    delivered = bool(wechat_ok or telegram_sent)
    # Preserve the prior card's identity on a channel retry. The
    # watchdog flag proves Telegram delivered but identifies no
    # archived version; only a new send can bind this version.
    previous_sha = prior_receipt.get('report_sha256') if receipt_delivered else None
    version_fields = {}
    if previous_sha:
        version_fields = {
            key: prior_receipt[key]
            for key in ('brief_version', 'brief_version_path',
                        'brief_version_sha256')
            if prior_receipt.get(key)
        }
    elif delivered and brief_version:
        version_fields = {
            'brief_version': brief_version.get('id'),
            'brief_version_path': brief_version.get('path'),
            'brief_version_sha256': brief_version.get('sha256'),
        }
    brief_marker.parent.mkdir(parents=True, exist_ok=True)
    safe_write_text(str(brief_marker), json.dumps(
        delivery_receipts.build_receipt(
            ts=(prior_receipt.get('ts') if previous_sha
                else int(datetime.now().timestamp() * 1000)),
            sent_ok=wechat_ok, tg_ok=telegram_ok, out=out,
            first_line=first_line,
            # Reused verbatim by brief_watchdog's backstop card.
            **({'usage_footer': card_footer} if card_footer else {}),
            # What the card's link showed when it went out (#3105).
            report_sha256=previous_sha or (report_sha256(md_path) if delivered and not data_only else None),
            **version_fields,
            # The exact bytes a failed WeChat send tried to deliver
            # (#3443), same field the report/intraday receipts keep.
            **delivery_receipts.failed_wechat_body(wechat_ok, message),
            **delivery_receipts.failed_wechat_failure(wechat_ok, out)),
        ensure_ascii=False))
    if delivered and brief_version and not previous_sha:
        try:
            brief_versions.record_delivery(
                WS, today, brief_version['id'],
                channels={'wechat': wechat_ok, 'telegram': telegram_sent},
                receipt_name=brief_marker.name)
        except Exception as exc:  # noqa: BLE001 — the send already landed
            print(f'warn: delivered brief version not bound: '
                  f'{type(exc).__name__}: {exc}', file=sys.stderr)
    return True


@dataclass
class _BriefDelivery:
    wechat_sent: bool | None
    telegram_sent: bool | None
    send_out: str | None
    claim_declined: bool
    revision: dict | None
    publication: tuple[bool, str]
    timings_s: dict[str, float]


def _deliver_brief(today, job_name, md_path, status, publication_status, decision_packet,
                   brief_version, *, dry_run, data_only=False, verified_context=None):
    """Release the brief and bind channel evidence under the slot's send claim."""
    timings = {}

    def timed(key, function, *args, **kwargs):
        start = monotonic()
        result = function(*args, **kwargs)
        timings[key] = round(monotonic() - start, 3)
        return result

    # ── WeChat delivery (decoupled from the cron's announce) ──────────────────
    # The cron now runs delivery=none. The announce used to fire at the END of a
    # long agent turn with a token captured at turn START → expired mid-turn
    # (#61174) → silent drop while delivered=true (see memory:
    # openclaw-wechat-longturn-token-expiry; brief turns run 173–975s, ALWAYS
    # >160s). We instead send HERE in a short-lived `openclaw message send` that
    # grabs a FRESH token — the SOLE send, so no double, no long-turn drop. Mirrors
    # intraday_postflight. The real result goes to a marker so brief_watchdog only
    # re-sends on a CONFIRMED miss. Card = LLM's brief-card-{date}.txt, else a
    # deterministic compact card from plan.json (build_brief_card).
    wechat_sent = None
    tg_ok = None
    send_out = None
    # Set when claim_send refuses this process the send right: it then holds no
    # delivery evidence and must not file a primary_delivery verdict over the
    # concurrent holder's (#1006).
    claim_declined = False
    brief_marker = delivery_receipts.receipt_path(WS / 'memory' / '.tmp', 'brief', date=today)
    # Idempotency: brief marker is per-date, fires once/day. If it already shows a
    # WeChat delivery this run is an openclaw auto-retry of a turn that errored only
    # in post-turn summary-gen — the card already went out. Skip re-send. See
    # already_delivered (2026-07-11 retry-storm dup fix). A prior run that landed
    # only Telegram still needs WeChat (2026-09-17), but counts for revision notices.
    revision = None
    publication = None
    after_delivery = False
    if data_only:
        # No authored page exists. Never publish or stamp it as a completed brief.
        publication = (False, 'data only')
    if status in ('pass', 'warn') and not data_only:
        with brief_delivery_lock(brief_marker, dry_run):
            after_delivery = any(brief_delivered_channels(brief_marker, today))
            # A rerender can change the page behind an already delivered card
            # even when neither channel sends this run (#3105).
            if after_delivery and not dry_run and any(delivered_channels(brief_marker)):
                try:
                    revision = note_revision_after_delivery(
                        md_path, brief_marker, today, job_name=job_name,
                        version=brief_version)
                except Exception as exc:
                    workflow_outcomes.note_degradation(
                        None, 'content_revised_after_delivery',
                        f'{today} 修订核对失败: {type(exc).__name__}: {exc}',
                        group=f'{job_name}/check_failed')
    if (data_only or status in ('pass', 'warn')) and already_delivered(brief_marker):
        print('idempotency: brief already delivered today — skip re-send', file=sys.stderr)
        wechat_sent = True
        _, tg_ok = brief_delivered_channels(brief_marker, today)
    elif data_only or status in ('pass', 'warn'):
        # Same two-line footer as direct chat. The watchdog reads it back from
        # the receipt and reuses it on a backstop send.
        card_footer = run_usage_footer(job=job_name)
        risk_view = risk_notices.review(WS)
        summary = brief_render.market_summary_lines(verified_context, today) if data_only and verified_context else []
        message = build_brief_card(today, decision_packet=decision_packet,
                                   footer=card_footer, version=brief_version, risk_view=risk_view,
                                   **({"data_only": True, "summary_lines": summary} if data_only else {}))
        # Take the send right before sending, not after (#508). The marker below
        # is written only once both channels have returned, so two postflights
        # racing on the same day would both read "not delivered yet" and both
        # send the card. A dry run sends nothing, so it takes no claim.
        claim_path = delivery_receipts.claim_path(brief_marker.parent, 'brief', date=today)
        # WeChat, then Telegram (cold-proof — WeChat can't confirm real delivery), per
        # the delivery policy. The Telegram result is recorded: it's the backstop
        # brief_watchdog mirrors to (WeChat is re-sent only on a recorded failure,
        # once), so it needs to know if TG got this card.
        def send():
            return timed('delivery_s', send_per_policy,
                'brief', message, tag='brief', dry_run=dry_run,
                wechat=send_wechat, telegram=cosend_telegram,
                resolve=resolve_wechat_target, telegram_done=telegram_done)

        def write_receipt(sent):
            return _write_brief_delivery_receipt(
                sent, dry_run=dry_run, today=today, brief_marker=brief_marker, md_path=md_path,
                brief_version=brief_version, message=message, card_footer=card_footer,
                telegram_done=telegram_done, prior_receipt=prior_receipt,
                receipt_delivered=receipt_delivered, data_only=data_only)

        with brief_delivery_lock(brief_marker, dry_run):
            # Re-read delivery evidence inside the lock, before taking the
            # postflight claim. A watchdog may have sent while we validated.
            wechat_done, telegram_done = brief_delivered_channels(brief_marker, today)
            after_delivery = wechat_done or telegram_done
            prior_receipt = delivery_receipts.read_receipt(brief_marker) or {}
            receipt_delivered = any(delivered_channels(brief_marker))
            if wechat_done and not dry_run:
                wechat_sent, send_out, tg_ok = True, 'already delivered', telegram_done
            else:
                if dry_run:
                    claim_won, claim_reason = True, 'dry-run'
                else:
                    claim_won, claim_reason = claim_send(claim_path)
                if not claim_won:
                    print(f'concurrency: brief send is already claimed ({claim_reason}) — not '
                          f'sending a second card; the watchdog owns today if the first one '
                          f'did not land', file=sys.stderr)
                    log({'tag': 'brief', 'action': 'send-claim-declined', 'reason': claim_reason})
                    wechat_sent, send_out = False, f'send-claim-declined: {claim_reason}'
                    claim_declined = True
                else:
                    if not data_only and data_plane_only() and not dry_run:
                        publication = timed('publication_s', maybe_commit,
                            publication_status, today, after_delivery=after_delivery,
                            timings=timings)
                    if not data_only and publication is not None and not publication[0]:
                        claim_path.unlink(missing_ok=True)
                        wechat_sent, send_out = False, publication[1]
                    else:
                        (wechat_sent, send_out, tg_ok), _ = send_under_claim(
                            None if dry_run else claim_path, send, write_receipt,
                            receipt_label='brief-sent marker')
        if (not dry_run and not wechat_done
                and (wechat_sent or (tg_ok and not telegram_done))):
            risk_notices.record(WS, risk_view, message)
        if not claim_declined and not wechat_sent:
            print(f'warn: WeChat send failed (watchdog will retry): {str(send_out)[:200]}',
                  file=sys.stderr)

    if publication is None:
        publication = timed('publication_s', maybe_commit,
            publication_status, today, dry_run=dry_run, after_delivery=after_delivery,
            timings=timings)
    commit_ok, commit_msg = publication
    return _BriefDelivery(wechat_sent, tg_ok, send_out, claim_declined, revision, publication, timings)


def _record_delivery_outcome(result, delivery, projection, product, job_name, slot, *,
                             shipped, dry_run, escalating_count, advisory_count):
    """Record only outcomes owned by this attempt."""
    status = result['status']
    data_plane_status = result['data_plane_status']
    if not shipped:
        workflow_outcomes.record_stage(
            job_name,
            'postflight',
            ('success'
             if (product == 'pass' and projection.ready
                 and data_plane_status in {'published', 'skipped'})
             else ('warning'
                   if (product == 'warn' and projection.ready
                       and data_plane_status in {'published', 'skipped'})
                   else 'failed')),
            slot=slot,
            dry_run=dry_run,
            issue_count=len(result['issues']),
            escalating_count=escalating_count,
            advisory_count=advisory_count,
            commit_ok=result['commit_ok'],
            readability=result['readability'],
            # Same field the report leg records: without it the schedule board
            # cannot say the dashboard publish is what degraded this slot (#2283).
            data_plane_status=data_plane_status,
            unpushed_commits=cron_heartbeat.unpushed_commits(refresh=True),
            unpushed_oldest_h=cron_heartbeat.unpushed_oldest_hours(),
        )
    # A declined claim process never sent, so it must not file the primary
    # verdict — the concurrent holder owns it, and a false `failed` written
    # after the holder's `success` would stand (reconciliation only fills
    # unknown stages) even though kcn got the card (#1006).
    if not shipped and not delivery.claim_declined:
        workflow_outcomes.record_primary_delivery(
            job_name,
            slot=slot,
            dry_run=dry_run,
            wechat_ok=delivery.wechat_sent,
            telegram_ok=delivery.telegram_sent,
            failed_status='not_required' if status == 'fail' else 'failed',
            wechat_detail=delivery.send_out,
        )


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true',
                    help='normalize in memory and validate without rewriting plan.json, '
                         'ledger writes, dashboard rebuild/commit, push, message delivery, '
                         'or delivery-marker writes; validates the rendered preview and still '
                         'writes the publish-gate status')
    ap.add_argument('--data-only', action='store_true')
    ap.add_argument('--context-id')
    ap.add_argument('--preview-only', action='store_true', help='validate without publish-gate or outcome writes')
    ap.add_argument('--result-json', type=Path, help='write the machine receipt to this file')
    args = ap.parse_args(argv)
    if args.preview_only:
        args.dry_run = True

    def emit(result):
        if args.result_json is not None:
            safe_write_json(args.result_json, result, strict=True)
        print(json.dumps(result, ensure_ascii=False, indent=2))

    today = trading_calendar.hkt_today().isoformat()
    job_name = '盘前深度简报'
    slot = workflow_outcomes.slot_for_job(job_name)

    # Holiday/weekend gate: skip send/commit only when BOTH markets are closed
    # (mirrors brief_preflight; brief still ships if either market trades).
    if all(trading_calendar.brief_closed_reasons()):
        workflow_outcomes.record_stage(
            job_name, 'preflight', 'skipped', slot=slot, dry_run=args.dry_run,
            reason='both markets closed',
        )
        result = {'status': 'market_closed', 'date': today, 'wechat_sent': False,
                  'issues': ['港股+美股均休市，跳过简报投递+commit']}
        emit(result)
        return 0

    md_path   = WS / 'memory' / f'{today}-pre-open.md'
    plan_path = WS / 'memory' / f'{today}-plan.json'
    # Asked before anything below can fail or send: an attempt that runs after
    # today's card went out (an openclaw retry, a later re-run) is not the one
    # the slot's ledger row describes, so it files no stage over it (#2961's
    # shape on this path; see slot_shipped).
    shipped = slot_shipped(WS / 'memory' / '.tmp', 'brief', date=today)

    # Load preflight context (for cross-validation). Fail closed: a missing or
    # unparseable context would silently skip every context-dependent hard gate
    # below (generation pin, position/leverage回查, peer divergence,
    # macro/sentiment) while the ledger still recorded success.
    ctx_path = WS / 'memory' / '.tmp' / f'brief-context-{today}.json'
    context, context_issue = load_preflight_context(ctx_path)
    failed_preflight = _reject_failed_preflight(
        today, context, job_name, slot, shipped=shipped,
        dry_run=args.dry_run, preview_only=args.preview_only)
    if failed_preflight is not None:
        return failed_preflight

    if context and prose_claims.archive_only(context) and not args.data_only:
        if args.dry_run:
            args.preview_only = True
        else:
            args.data_only = True
    if args.data_only:
        if (context_issue or not args.context_id or not context
                or args.context_id != context.get('generation_id')):
            emit({'status': 'input_error'})
            return 2
        manifest = ctx_path.with_suffix('') / 'manifest.json'
        if brief_context.validate_run_bundle(ctx_path, manifest):
            emit({'status': 'input_error'})
            return 2
        packet = brief_decision_packet.read_packet(manifest)
        delivery = _deliver_brief(today, job_name, md_path, 'data_only', 'fail', packet,
                                  None, dry_run=args.dry_run, data_only=True, verified_context=context)
        emit({'status': 'data_only', 'context_id': args.context_id, 'timings_s': delivery.timings_s,
              'wechat_sent': delivery.wechat_sent, 'telegram_sent': delivery.telegram_sent,
              'commit_ok': False})
        return 2  # The watchdog must still recover the missing full brief.

    draft = _read_brief_draft(today, plan_path, ctx_path, context, context_issue, dry_run=args.dry_run)
    issues = draft.issues
    status, readability, render_failed = _render_and_validate_brief(
        today, md_path, plan_path, context, draft, dry_run=args.dry_run, preview_only=args.preview_only)
    if args.preview_only:
        emit({'status': status, 'issues': issues, 'date': today,
              'context_id': (context or {}).get('generation_id')})
        return 2 if status == 'fail' else 0
    status, brief_version, brief_version_error = _materialize_brief_artifacts(
        today, md_path, plan_path, context, draft, status, dry_run=args.dry_run)
    if not args.dry_run:
        record_proposals(draft.normalized_plan, draft.decision_packet, context, status)
    # A present context means the preflight ran and filed its own stage —
    # status (warning included), issue_count, generation id, step_timings.
    # Rewriting it here replaced all of that with {success, context_present}
    # (#1875). Only the absence is postflight's to record.
    if not context and not shipped:
        workflow_outcomes.record_stage(
            job_name,
            'preflight',
            'failed',
            slot=slot,
            dry_run=args.dry_run,
            context_present=False,
        )
    # Same escalating/advisory split as report and intraday: an
    # advisory-only slot delivers a clean product and must not be filed as a
    # degraded one (#764).
    escalating, advisories = split_advisory(issues)
    # What shipped, not what the checker noticed — the same correction #768 made
    # to final_product, applied to the stage and the commit subject (#1076).
    product = product_status(status, escalating)
    # On a slot that already shipped this attempt's verdict is printed below
    # and goes no further: the delivered card's own stages stand.
    if shipped:
        print(f'idempotency: brief already delivered today — this attempt ({status}) '
              f'files no stage over the delivered slot', file=sys.stderr)
    else:
        workflow_outcomes.record_stage(
            job_name,
            'llm',
            'success' if product == 'pass' else ('warning' if product == 'warn' else 'failed'),
            slot=slot,
            dry_run=args.dry_run,
            issue_count=len(issues),
            escalating_count=len(escalating),
            advisory_count=len(advisories),
            readability=readability,
        )
    projection = _write_brief_projection(
        today, context, draft, status, product, render_failed, dry_run=args.dry_run)

    wechat_prefix = ''  # Keep validation details in the receipt only.

    delivery = _deliver_brief(
        today, job_name, md_path, status, projection.publication_status, draft.decision_packet,
        brief_version, dry_run=args.dry_run)
    commit_ok, commit_msg = delivery.publication
    settled = classify_commit_outcome(commit_ok, commit_msg)
    if settled is not None:
        data_plane_status = settled
    elif (status in ('pass', 'warn') and projection.ready
            and not args.dry_run):
        data_plane_status = 'published' if data_plane_only() else dashboard_publication_state(WS)
    else:
        data_plane_status = 'skipped'

    result = {
        'status':        status,
        'date':          today,
        'issues':        issues,
        'wechat_prefix': wechat_prefix,
        'timings_s':     delivery.timings_s,
        'wechat_sent':   delivery.wechat_sent,
        'telegram_sent': delivery.telegram_sent,
        **delivery_receipts.failed_wechat_failure(delivery.wechat_sent, delivery.send_out),
        'content_revised_after_delivery': delivery.revision,
        'brief_version': (brief_version or {}).get('id'),
        'brief_version_path': (brief_version or {}).get('path'),
        'brief_version_error': brief_version_error,
        'commit_ok':     commit_ok,
        'commit_msg':    commit_msg,
        'data_plane_status': data_plane_status,
        'projection_status': projection.status,
        'projection_issues': projection.issues,
        'publication_ready': projection.publication_status != 'fail',
        'readability': readability,
        'files_checked': {
            'pre_open_md':  str(md_path),
            'card': str(brief_render.artifact_paths(WS, today)['card']),
            'plan_json':    str(plan_path),
            'judgment_json': str(draft.judgment_path),
            'pages_projection': str(projection.path),
            'brief_versions': str(brief_versions.index_path(WS, today)),
        },
    }
    _record_delivery_outcome(
        result, delivery, projection, product, job_name, slot, shipped=shipped,
        dry_run=args.dry_run, escalating_count=len(escalating), advisory_count=len(advisories))
    emit(result)
    if (not args.dry_run and status in ('pass', 'warn')
            and (not projection.ready or data_plane_status != 'published')):
        return 2
    return postflight_exit_code(product)


if __name__ == '__main__':
    sys.exit(main())
