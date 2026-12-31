"""The brief's WeChat card: the one composition shared by the primary send and the backstop.

`brief_postflight` sends this card and `brief_watchdog` re-sends it when the
primary send did not land, so both must build it from the same code. It used to
live in `_watchdog_common`, the delivery module. That made the brief's
presentation — which card file wins, the plan fallback, the harness-owned
early-candidate section — a delivery concern, and `brief_render` had to import
the watchdog module just to get the page link. Composition is here now.
Delivery (claim, send, receipt) stays in `_watchdog_common` and
`automation.delivery_receipts`.

Reads only workspace files the brief itself wrote (card file, plan, packet
manifest, Pages contract); no network, no send.
"""
import json

from clawock import report_metrics
from clawock.scheduling import BRIEF_SLOT_HKT
from clawock.decision.packet import preposition_limits
from clawock.decision.book import plan_totals
from clawock.workspace import workspace_root
from clawock.harness.chat_card import MISSING_VIEW, health_footer, leg_summary_lines, plan_summary, risk_review_section

WS = workspace_root()


def brief_url(date):
    """The public full-brief link for `date` (memory/{date}-pre-open.md on Pages).

    The site root is the workspace's Pages contract (`config/pages-public.json`
    `site_url`), the same value the Pages artifact is published under. Without
    one the link stays workspace-relative instead of pointing at another desk.
    """
    page = f'memory/{date}-pre-open.html'
    try:
        contract = json.loads((workspace_root() / 'config' / 'pages-public.json').read_text())
        site = str(contract.get('site_url') or '').strip().rstrip('/')
    except (OSError, ValueError, AttributeError):
        site = ''
    return f'{site}/{page}' if site else page


_EARLY_SECTION_HEADER = '**提前布局候选**'
_EARLY_BLOCKER_LABELS = {
    'needs_primary_evidence': '缺一手披露',
    'needs_information_confirmation': '缺独立消息确认',
    'overheated_wait_rebreak': '过热，等回踩再突破',
    'leveraged_requires_validated_evidence': '杠杆代理仅观察',
    'no_20d_breakout': '未突破20日高',
    'no_short_peer_leadership': '短期同业领先不足',
}
_EARLY_STATE_LABELS = {
    'exploration_ready': '可小仓试探',
    'wait_pullback_rebreak': '候选·等回踩再突破',
    'wait_information': '候选·等消息确认',
    'candidate_only': '候选·仅观察',
}


def _brief_decision_packet(today):
    manifest = (WS / 'memory' / '.tmp' / f'brief-context-{today}' / 'manifest.json')
    if not manifest.exists():
        return None
    try:
        from clawock.decision import packet as decision_packet
        return decision_packet.read_packet(manifest)
    except Exception:
        return None


def _early_candidate_section(packet):
    """Compact, harness-owned candidate truth, deduplicated by underlying."""
    if not isinstance(packet, dict):
        return ''
    diagnostics = packet.get('add_alpha_diagnostics') or {}
    candidates = diagnostics.get('candidates') or []
    observed = [
        row for row in candidates
        if (row.get('early_trend') or {}).get('observed')
    ]
    by_source = {}
    for row in observed:
        source = str(row.get('source_ticker') or row.get('ticker') or '?')
        current = by_source.get(source)
        # Prefer the directly held underlying over a leveraged/proxy row.
        if current is None or (current.get('is_proxy') and not row.get('is_proxy')):
            by_source[source] = row
    idea_count = len(by_source)
    exploration_count = len({
        str(row.get('source_ticker') or row.get('ticker') or '?')
        for row in observed
        if (row.get('early_trend') or {}).get('exploration_ready')
    })
    allowed_count = sum(bool(row.get('allowed')) for row in candidates)
    lines = [
        _EARLY_SECTION_HEADER,
        f'- 出现早期趋势信号的标的 {idea_count} 只，其中可试探 {exploration_count} 只',
        f'- 登记策略允许有条件买入 {allowed_count} 只（含换仓买入，实际动作见计划）',
    ]
    ranked = sorted(
        by_source.items(),
        key=lambda item: (
            0 if (item[1].get('early_trend') or {}).get('exploration_ready') else 1,
            item[0],
        ),
    )[:2]
    for source, row in ranked:
        early = row.get('early_trend') or {}
        state = _EARLY_STATE_LABELS.get(
            early.get('state') or row.get('state'), '候选'
        )
        proxies = sorted({
            str(candidate.get('ticker')) for candidate in observed
            if str(candidate.get('source_ticker') or candidate.get('ticker')) == source
            and candidate.get('is_proxy')
        })
        name = source + (f"（{','.join(proxies)} 映射）" if proxies else '')
        blockers = [
            _EARLY_BLOCKER_LABELS.get(blocker, blocker)
            for blocker in early.get('blockers') or []
            if blocker in _EARLY_BLOCKER_LABELS
        ][:2]
        suffix = f"；{'、'.join(blockers)}" if blockers else ''
        lines.append(f'- {name}：{state}{suffix}')
    sizes = [
        f"{ticker} {limits['max_add_shares']} 股"
        for ticker, limits in preposition_limits(packet).items()
    ]
    if sizes:
        suffix = f' 等 {len(sizes)} 票' if len(sizes) > 6 else ''
        lines.append('- 预埋试验单上限（逐只计算）：' + '、'.join(sizes[:6]) + suffix)
    from clawock.market_data.stock_discovery import candidate_lines
    discovery_lines = candidate_lines(packet.get('stock_discovery'))
    if discovery_lines:
        # Part of this owned block: re-injection replaces both queues together.
        lines += [''] + discovery_lines
    return '\n'.join(lines)


def _inject_early_candidate_section(card, packet):
    section = _early_candidate_section(packet)
    if not section:
        return card
    lines = card.splitlines()
    start = next(
        (index for index, line in enumerate(lines)
         # Card files written before the 2026-10-19 restyle use the ▎ header.
         if line.strip() in (_EARLY_SECTION_HEADER, '▎提前布局候选')),
        None,
    )
    if start is not None:
        end = start + 1
        while end < len(lines):
            stripped = lines[end].strip()
            if stripped.startswith(('▎', '📈', '完整报告')) or (
                    stripped.startswith('**') and stripped.endswith('**')):
                break
            end += 1
        lines[start:end] = section.splitlines() + ['']
        return '\n'.join(lines).strip()
    insert = next(
        (index for index, line in enumerate(lines)
         if line.strip().startswith(('📈', '完整报告'))),
        len(lines),
    )
    prefix = lines[:insert]
    suffix = lines[insert:]
    if prefix and prefix[-1].strip():
        prefix.append('')
    prefix.extend(section.splitlines())
    if suffix:
        prefix.append('')
    return '\n'.join(prefix + suffix).strip()


def _with_usage_footer(card, footer):
    """One compact block at the card's foot, exactly as direct chat shows it."""
    footer = (footer or '').strip()
    return f'{card.rstrip()}\n\n{footer}' if footer else card


def _version_id(version):
    if isinstance(version, dict):
        version = version.get('id')
    return str(version or '').strip()


def _with_version(card, version):
    """Name the version this card is, matching the archived report it links to.

    A card is static; the page behind its link is always current. The id is the
    one thing that lets a reader (and the watchdog's receipt) tell which
    archived version the card showed when the page has since moved on.
    """
    version_id = _version_id(version)
    return f'{card.rstrip()}\n\n本卡版本 {version_id}' if version_id else card


def build_brief_card(today, decision_packet=None, *, footer='', version=None, risk_view=None,
                     data_only=False, summary_lines=()):
    """The WeChat card for the 盘前深度简报 — single source of truth shared by
    brief_postflight (primary send) and brief_watchdog (backstop).

    Preference order:
      1. Harness-rendered card at memory/.tmp/brief-card-{date}.txt, including
         the author's 核心结论 narrative.
      2. Deterministic fallback from memory/{date}-plan.json (book + daily decisions +
         full-brief link) if the model didn't write the card file — never silent.

    In both paths the harness inserts/replaces the deterministic early-candidate
    section from the generation-bound packet. Model omission cannot hide it, and
    `version` (the archived report the card shows) is appended harness-side.
    """
    url = brief_url(today)
    if decision_packet is None:
        decision_packet = _brief_decision_packet(today)
    def finish(card):
        # render_card may already have a quoted data notice after the report link.
        body, divider, notice = card.rpartition('\n\n---\n\n> ')
        if divider:
            card = body
        card = _inject_early_candidate_section(card, decision_packet)
        if risk_view is not None:
            card = '\n'.join([card, *risk_review_section(risk_view)])
        if divider:
            card = card.rstrip() + divider + notice
        return _with_usage_footer(_with_version(health_footer(card), version), footer)

    title = f'**📊 盘前简报 · {today} {BRIEF_SLOT_HKT} HKT**'
    if data_only:
        lines = [title, '完整简报暂未发布，本卡仅列可核对的信息。未生成可用的今日行动计划。']
        lines.extend(summary_lines)
        return finish('\n'.join([*lines, '', MISSING_VIEW]))

    card_file = WS / 'memory' / '.tmp' / f'brief-card-{today}.txt'
    try:
        if card_file.exists():
            txt = card_file.read_text().strip()
            if txt:
                return finish(txt)
    except Exception:
        pass  # fall through to deterministic build
    from clawock.decision.plans import ORDER_ACTION_WORDS, condition_words, daily_entry
    lines = [title]
    try:
        plan = json.loads((WS / 'memory' / f'{today}-plan.json').read_text())
        bk = plan.get('book') or {}
        if bk:
            try:
                bk = {**bk, **plan_totals(plan)}
            except ValueError:
                bk = {}
                lines.append('账面金额未核验，见完整报告')
        if bk:
            lines.append(f"**合计盈亏 {bk.get('usd_total_pnl', '—')} USD**")
            for currency, key in (('HKD', 'hk_leg_hkd'), ('USD', 'us_leg_usd')):
                lines += leg_summary_lines(currency, ('—', '—', str(bk.get(key, '—')), '—', '—', '—'))
            lines.append(f"USDHKD {plan['fx_rate_usdhkd']}")
        acts = [a for a in (plan.get('decisions') or []) if isinstance(a, dict)
                and a.get('action') not in (None, 'hold_and_watch', 'watch')]
        from clawock.decision.plans import stance_entries
        alerts, note = plan_summary(stance_entries({'open': plan.get('decisions') or []}))
        lines.extend(alerts)
        if acts:
            lines += ['', '**今日动作**']
            for a in acts:
                entry = daily_entry(a, plan.get("decisions") or [])
                when = condition_words(entry)
                shares = entry['shares']
                conf = a.get('confidence')
                try:
                    conf = (f"信心 {report_metrics.confidence_pct(float(conf))}"
                            if conf is not None else '')
                except (TypeError, ValueError, OverflowError):
                    conf = ''
                bits = [f"**{a.get('ticker', '?')}** {ORDER_ACTION_WORDS.get(a.get('action'), a.get('action', ''))}"
                        + (f' {report_metrics.compact_num(shares)}{report_metrics.SHARES}'
                           if isinstance(shares, (int, float)) else ''), when, conf]
                lines.append('- ' + ' · '.join(b for b in bits if b))
        if note:
            lines += ['', note]
    except Exception:
        pass  # link-only fallback
    lines += ['', MISSING_VIEW, '', f'完整报告：{url}']
    return finish('\n'.join(lines))
