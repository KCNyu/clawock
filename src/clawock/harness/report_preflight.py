#!/usr/bin/env python3
"""
report_preflight.py — Mode 6 (briefing) harness preflight.

Runs deterministic work for the 6 briefing crons:
  HK: 开盘 09:30 / 午盘 12:00 / 午后 13:30 / 收盘 16:00
  US: 开盘 09:30 ET / 收盘 16:00 ET (runtime schedules are expressed in HKT)

Each invocation:
  1. Runs analyze_{hk,us}_stocks.py --wechat (refreshes prices, writes portfolio.json)
  2. Captures full script output (the data block report_postflight will PREPEND;
     the model never copies it — see report_postflight.assemble_message)
  3. Parses signals (WATCH/STOP/TRIM counts) and direction hints
  4. Detects anomalies (≥3% intraday moves, big floating losses)
  4b. Collects peer/rotation data so the 板块全景 section has real numbers
  5. Writes memory/.tmp/report-context-{market}-{phase}-{date}.json, where {date}
     is the RUN date (not the market-session date), and drops this market+phase's
     contexts from every other date
  6. Prints the full context or a receipt for bounded, lossless file parts,
     then the absolute canonical context path as the final line

The model-facing parts contain the same fields as the saved context. Scheduled
authors read the parts in parallel and write only prose. The model echoes
`context_id` back to postflight, which refuses to assemble prose against a
context that has since been replaced.

Output keys:
  raw_wechat_block:   str (script stdout; postflight prepends it verbatim)
  context_id:         str (sha256[:12] of the whole context; per-generation)
  market:             "hk" | "us"
  phase:              "open" | "mid" | "pm" | "close"
  title:              suggested WeChat title
  commit_msg:         git commit message suffix
  signal_count:       {watch, stop, trim}
  anomalies:          list of {ticker, move_pct, reason}; `quote_fresh: false`
                      when that holding's price was carried, not refreshed
  quote_coverage:     {refreshed, active, unrefreshed[]} from each holding's
                      data_source stamp; the block names `unrefreshed` too
  index_direction:    {hk_index_pct, hstech_pct} for HK; null for US
  peer_scan:          {ticker: {theme, self_pct_1d, divergence_signal,
                      listed_peers[<=5]}} for this market's active holdings
  plan_context:       {plan_date, exec_mode, open[<=12], carried_over} — what the
                      08:00 brief already decided for this leg and has not filled
                      yet; {} when there is no open decision (see plan_surface)
  holding_policies:   the intraday slot's per-holding strategies (intraday_policy);
                      a covered holding's cost-basis signals and forbidden reduce
                      orders leave the block exactly as they leave the intraday card
  strategy_conflicts: open reduce orders the holding's strategy forbids
  risk_debts:         open risk breaches on this leg with no execution,
                      acknowledgement or override on record (risk.open_debts);
                      `risk_debts_error` when the ledger did not read
  needs_risk_section: bool (true if any ALERT, or STOP+TRIM >= 2)
"""

from clawock.paths import portfolio_path as book_path
from clawock.automation import delivery_receipts
from clawock.safe_io import safe_write_text
from clawock.harness import _harness_common
from clawock.harness._harness_common import run_analyze
_DEFAULT_RUN_ANALYZE = run_analyze
from clawock.harness.deadline import supervise_preflight
from clawock.harness.report import live_news_references

import argparse
import os
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from clawock import prose_claims
from clawock.context.intraday_packet import packet_dir, parts_budget, publish_parts
from clawock.workspace import workspace_root
from clawock import sessions as trading_calendar
from clawock.decision import intraday_policy
from clawock.decision import plans as plan_surface
from clawock.decision import risk as risk_ledger
from clawock.evidence import live_sources, research_surface
from clawock.market_data import known_catalysts, mover_evidence as mover_news
from clawock.market_data import peer_scan

WS = workspace_root()
TMP = WS / 'memory' / '.tmp'

from ._watchdog_common import slot_shipped  # noqa: E402
from ._harness_common import (  # noqa: F401 — re-exported for callers/tests
    compute_context_id,
)

from clawock.automation import workflow_outcomes  # noqa: E402


def _market_closed_reason(market, phase):
    """None if the market trades now; else short reason (holiday/weekend)."""
    session = trading_calendar.phase_session(market, phase)
    return trading_calendar.closed_reason(market, session=session)


def context_path(market, phase, date):
    return TMP / f'report-context-{market}-{phase}-{date}.json'


def drop_stale_contexts(market, phase, today):
    """Delete this market+phase's context files AND per-date delivery ephemera
    (send markers, upgrade claims) from any OTHER date.

    WHY (2026-07-24 美股收盘报告): the cron payload names the file as
    `report-context-us-close-{date}.json` and the agent resolved `{date}` to the
    *market close* date (07/23) instead of the *run* date (07/24). Yesterday's
    leftover context sat at exactly that name, so the read succeeded and a
    day-old portfolio was written into the report and pushed to WeChat. Nothing
    reads a past-date context (postflight/watchdog both key on today), so the
    leftovers are pure footgun ammunition: with them gone, the same mistake is a
    loud `FileNotFoundError` instead of silently stale numbers.

    Retention would not help — the file that got misread was one day old.
    """
    # Per-date ephemera for this market+phase, cleared for every date but today's.
    # Context files are the footgun above; the send marker and the upgrade claim
    # are per-date delivery state that nothing reads across days, so left alone
    # they just accumulate in memory/.tmp forever (the report-sent-* markers from
    # 07-21 onward were all still there). Same one-run-per-day keying, same rule:
    # today's are written LATER by postflight, so dropping other-date ones is safe.
    patterns = [
        (f'report-context-{market}-{phase}-*.json', context_path(market, phase, today).name),
        (delivery_receipts.receipt_name('report', market=market, phase=phase, date='*'),
         delivery_receipts.receipt_name('report', market=market, phase=phase, date=today)),
        (f'report-upgrade-{market}-{phase}-*.claim', f'report-upgrade-{market}-{phase}-{today}.claim'),
    ]
    dropped = []
    for glob, keep in patterns:
        for path in TMP.glob(glob):
            if path.name != keep:
                try:
                    path.unlink()
                    dropped.append(path.name)
                except OSError as e:
                    print(f'   ⚠️  stale tmp cleanup failed for {path.name}: {e}',
                          file=sys.stderr)
    if dropped:
        print(f'   🧹 dropped {len(dropped)} stale report tmp file(s): {", ".join(sorted(dropped))}',
              file=sys.stderr)
    return dropped


PEER_TOP_N = 5
AUTO_PEER_TOP_N = 3


def trim_peer_scan(peers, *, structured=False):
    """Keep compact peers and compute the panorama before truncating the lists."""
    def compact(row):
        return {key: row[key] for key in ('ticker', 'name', 'pct_1d', 'pct_5d', 'quote_source')
                if key in row}

    anchor_keys = ('anchor_ticker', 'anchor_pct_1d', 'anchor_region',
                   'anchor_session', 'leverage_multiple')
    out = {}
    for ticker, scan in (peers or {}).items():
        ranked, rank = peer_scan.comparison_rows(ticker, scan) if structured else ([], None)
        out[ticker] = {
            **({key: scan[key] for key in anchor_keys if key in scan} if structured else {}),
            **({'rank_ticker': scan.get('anchor_ticker') or ticker,
                'top_3': ranked[:3], 'rank': rank, 'rank_size': len(ranked)} if structured else {}),
            'theme': scan.get('theme'),
            'self_pct_1d': scan.get('self_pct_1d'),
            'divergence_signal': scan.get('divergence_signal'),
            'listed_peers': [compact(p) if structured else _peer_line(p)
                             for p in (scan.get('listed_peers') or [])[:PEER_TOP_N]],
            'auto_peers': [
                compact(p) if structured else f'{p.get("label") or "同行业·自动"}｜{_peer_line(p)}'
                for p in (scan.get('auto_peers') or [])[:AUTO_PEER_TOP_N]
            ],
        }
    return out


def _peer_line(peer):
    """'RKLB 火箭实验室 +0.34% (5d +3.92%)' — one string per peer.

    A nested dict costs six JSON lines per peer and the report only ever quotes
    the name and the two moves. Flattening takes the context from 332 lines to
    ~90, which is the difference between an agent reading it and an agent piping
    it through `tail`.
    """
    def pct(v):
        return f'{v:+.2f}%' if isinstance(v, (int, float)) else 'n/a'
    name = ' '.join(x for x in (peer.get('ticker'), peer.get('name')) if x)
    return f'{name} {pct(peer.get("pct_1d"))} (5d {pct(peer.get("pct_5d"))})'


def announce_context_path(out_path):
    """Print the canonical context path as the FINAL stdout line.

    The model works from the printed JSON and echoes `context_id`, so it never
    needs to open the file; postflight resolves the same path itself. Kept for
    humans debugging a run, and printed last so it survives any `tail`.
    """
    print(f'context_path: {out_path}')


TITLE_TEMPLATES = {
    ('hk', 'open'):  '📊 港股开盘快报｜{date} 09:30',
    ('hk', 'mid'):   '☕ 港股午盘快报｜{date} 12:00',
    ('hk', 'pm'):    '🌤 港股午后快报｜{date} 13:30',
    ('hk', 'close'): '🔔 港股收盘日报｜{date}',
    ('us', 'open'):  '🌅 美股开盘快报｜{date} 09:30 ET',
    ('us', 'close'): '🌙 美股收盘日报｜{date}',
}

COMMIT_PHASE_CN = {
    'open': '开盘', 'mid': '午盘', 'pm': '午后', 'close': '收盘',
}


# `scripts/data` was deleted in #429 and the analysis moved into the package in
# #421, which added `clawock analyze-hk` / `analyze-us` but left these two callers
# pointing at the old path. Both preflights then failed on every run while still
# exiting 0, so the agent saw no error and went hunting through site-packages
# instead of writing a report (#447).
#
# PACKAGED_UTILITIES is the CLI's own map and is already guarded by
# test_harness_cli_contract, so resolving through it means these callers cannot
# drift from the commands again. sys.executable rather than a bare name: this
# runs under cron, whose PATH is /usr/bin:/bin (#438, #443).


def parse_signals(stdout):
    """本档的信号计数。实现在 _harness_common（#918）。

    换成语义读行之后这份计数有两处真实变化，都不是重构副作用：
    ALERT 第一次进得来（HK 渲染器 -8% 那档，此前这里一个字都不数），
    而 `WATCHDOG` 这类含有 WATCH 子串的行不再被数成 WATCH。
    US 的 `STOP-LOSS` 仍然算 STOP —— 词表认的是两个渲染器都会写的词。
    """
    counts, _detail = _harness_common.parse_signal_lines(stdout)
    return counts


def holding_policies(market):
    """The intraday slot's per-holding strategies, or {} with the reason.

    Read the same way and from the same files as the intraday slot, so a
    strategy that silences cost-basis stops or forbids reduce advice does so on
    every card (2026-10-26: the 21:33 open report said 「SPCH 止损线已破」 while
    every intraday card that day left it out). Never raises.
    """
    try:
        return intraday_policy.load(WS, market), None
    except Exception as exc:  # noqa: BLE001 — a policy file must never red a report cron
        return {}, f'{type(exc).__name__}: {exc}'[:200]


def parse_anomalies(stdout):
    """≥3% 异动行。实现在 _harness_common —— 两个 preflight 曾各存一份（#918）。"""
    return _harness_common.parse_holdings_anomalies(stdout)


def disclose_stale_quotes(block, coverage):
    """The analyzer block with its carried prices named, under its first line.

    The block is delivered as-is (and alone when the prose is rejected), so the
    disclosure has to live in it; the first line stays the watchdog's anchor.
    """
    missing = coverage.get('unrefreshed') or []
    if not missing or not block:
        return block
    lines = block.splitlines()
    warning = (f"⛔ 数据降级：{'、'.join(missing)} 本次未刷到行情"
               '（沿用上次价格与涨跌，不是本时段的数）')
    return '\n'.join([lines[0], warning, *lines[1:]])


def parse_hk_indices(stdout):
    """Extract 恒指 / 恒科 day move from HK script header."""
    m = re.search(r'恒指\s+[\d,]+\s+[▲▼]([\d\.]+)%\s+恒科\s+[\d,]+\s+[▲▼]([\d\.]+)%', stdout)
    if not m:
        return None
    hsi_pct, hstech_pct = float(m.group(1)), float(m.group(2))
    if '恒指 ' in stdout:
        hsi_dir = -1 if '恒指' in stdout and '▼' in stdout.split('恒指')[1].split('恒科')[0] else 1
        hstech_dir = -1 if '▼' in stdout.split('恒科')[1][:30] else 1
        return {'hsi_pct': hsi_dir * hsi_pct, 'hstech_pct': hstech_dir * hstech_pct}
    return None


def collect_peers(market):
    """Peer/rotation data for this market's holdings, for the 板块全景 section.

    The Mode 6 SKILL asks for a sector Top 5 but preflight never supplied the
    numbers, so the agent had to improvise a peer fetch at report time. Peer
    trouble must never fail the report: any problem degrades to an empty scan.
    """
    leg = 'hk_stocks' if market == 'hk' else 'us_stocks'
    try:
        portfolio = json.loads((book_path(WS)).read_text())
        # Scope to this market's leg *before* fetching: filtering the result
        # afterwards would still pay the full cross-market network fan-out.
        # stdout is the context JSON the agent parses; diagnostics go to stderr.
        return peer_scan.collect(portfolio, log=lambda m: print(m, file=sys.stderr),
                                 legs=(leg,))
    except Exception as e:
        print(f'   ⚠️  peer scan skipped: {e}', file=sys.stderr)
        return {}


_DEFAULT_COLLECT_PEERS = collect_peers


def _prefetch_peers(market):
    leg = 'hk_stocks' if market == 'hk' else 'us_stocks'
    try:
        portfolio = json.loads((book_path(WS)).read_text())
        return peer_scan.prefetch_quotes(
            portfolio, log=lambda m: print(m, file=sys.stderr), legs=(leg,)
        )
    except Exception as e:
        print(f'   ⚠️  peer prefetch skipped: {e}', file=sys.stderr)
        return None


def _finalize_peers(prefetched, market):
    leg = 'hk_stocks' if market == 'hk' else 'us_stocks'
    try:
        portfolio = json.loads((book_path(WS)).read_text())
        return peer_scan.finalize_rows(
            prefetched, portfolio, log=lambda m: print(m, file=sys.stderr), legs=(leg,)
        )
    except Exception as e:
        print(f'   ⚠️  peer finalize skipped: {e}', file=sys.stderr)
        return {}


#: The live sources a report reads (docs/architecture/harness.md § Live
#: information sources) — the brief's set: per-name filings and news. The
#: market-level 7×24 feeds are the intraday slot's instrument.
REPORT_LIVE_SOURCES = ('hkexnews', 'sec_fulltext', 'google_news', 'yahoo_rss', 'deepseek_search')


def live_information(market, *, now=None):
    """This leg's live news and disclosures, bounded, labelled against the
    session open. The same harness-neutral call the brief and the intraday
    slot make; never raises. A source that did not answer is in `degraded`."""
    try:
        tickers = live_sources.book_tickers(WS, market)
    except Exception as exc:  # noqa: BLE001 — no book: say so
        return {'as_of': None, 'sources': {}, 'summary': {},
                'degraded': [f'实时资讯（{type(exc).__name__}）']}
    result = live_sources.collect(market, tickers, now=now, sources=REPORT_LIVE_SOURCES)
    return {'as_of': result.get('as_of'), 'sources': result.get('sources') or {},
            'degraded': result.get('degraded') or [],
            'summary': live_sources.summarize(result.get('tickers'), per_ticker=4)}


def _parse_args(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument('--market', choices=['hk', 'us'], required=True)
    parser.add_argument('--phase', choices=['open', 'mid', 'pm', 'close'], required=True)
    parser.add_argument('--packet-files', action='store_true')
    return parser.parse_args(argv)


def _collect(argv=None):
    args = _parse_args(argv)

    if (args.market, args.phase) not in TITLE_TEMPLATES:
        print(f'❌ invalid market+phase combo: {args.market}/{args.phase}', file=sys.stderr)
        return 2

    today = trading_calendar.hkt_today().isoformat()
    job_name = workflow_outcomes.job_for(args.market, args.phase)
    slot = workflow_outcomes.slot_for_job(job_name, datetime.fromisoformat(os.environ['CLAWOCK_PREFLIGHT_STARTED_AT']) if os.environ.get('CLAWOCK_PREFLIGHT_STARTED_AT') else None)
    # A re-run of a slot an earlier attempt already delivered still rebuilds the
    # context, but files no preflight stage: the slot's row belongs to the
    # attempt that delivered it (see slot_shipped).
    shipped = slot_shipped(TMP, 'report', market=args.market, phase=args.phase, date=today)

    def record_preflight(status, **details):
        if shipped:
            print(f'note: {args.market}-{args.phase} already delivered today — preflight '
                  f'{status} not filed over it', file=sys.stderr)
            return {}
        return workflow_outcomes.record_stage(job_name, 'preflight', status, slot=slot,
                                              **details)

    record_preflight('pending')

    # --- Holiday/weekend gate (before any fetch): on a closed market, skip the
    # price refresh entirely (stale closes must NOT be written as a new session)
    # and write a market_closed sentinel with NO raw_wechat_block — the report
    # watchdog treats a blockless context as "never ran" and won't re-send. ---
    reason = _market_closed_reason(args.market, args.phase)
    if reason:
        record_preflight('skipped', reason=reason)
        result = {'status': 'market_closed', 'market': args.market,
                  'phase': args.phase, 'date': today, 'reason': reason, 'skip': True}
        TMP.mkdir(parents=True, exist_ok=True)
        drop_stale_contexts(args.market, args.phase, today)
        out_path = context_path(args.market, args.phase, today)
        safe_write_text(str(out_path), json.dumps(result, ensure_ascii=False, indent=2))
        market_cn = '港股' if args.market == 'hk' else '美股'
        print(f'=== MARKET CLOSED — {market_cn}今日{reason} ({today}) ===')
        print('SKIP：不要生成报告、不要调用任何 send/postflight、本回合到此结束。')
        print(json.dumps(result, ensure_ascii=False, indent=2))
        announce_context_path(out_path)
        return 0

    started_at = datetime.now(trading_calendar.HKT)
    t_total = time.monotonic()
    # Start live news/disclosures AND peer quote prefetch before the quote
    # refresh: both depend only on the active holdings list, not refreshed
    # prices, so their network waits overlap with run_analyze() instead of
    # running serially. Respect monkeypatched collect_peers in tests.
    use_peer_prefetch = collect_peers is _DEFAULT_COLLECT_PEERS
    early_pool = ThreadPoolExecutor(max_workers=2 if use_peer_prefetch else 1)
    live_lane = early_pool.submit(live_information, args.market)
    peer_prefetch_lane = (
        early_pool.submit(_prefetch_peers, args.market) if use_peer_prefetch else None
    )
    early_pool.shutdown(wait=False)

    t_analyze = time.monotonic()
    analyzer_payload = None
    if run_analyze is _DEFAULT_RUN_ANALYZE:
        rc, stdout, stderr, analyzer_payload = _harness_common.run_analyze_structured(args.market)
    else:
        rc, stdout, stderr = run_analyze(args.market)
    analyze_s = round(time.monotonic() - t_analyze, 2)

    if rc != 0:
        record_preflight('failed', return_code=rc)
        result = {
            'status': 'preflight_failed',
            'market': args.market,
            'phase':  args.phase,
            'error':  stderr[-500:] if stderr else f'rc={rc}',
        }
        TMP.mkdir(parents=True, exist_ok=True)
        drop_stale_contexts(args.market, args.phase, today)
        out_path = context_path(args.market, args.phase, today)
        safe_write_text(str(out_path), json.dumps(result, ensure_ascii=False, indent=2))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        announce_context_path(out_path)
        return 1

    policies, policy_error = holding_policies(args.market)
    source_counts, source_detail = _harness_common.parse_signal_lines(stdout)
    signals, _ = intraday_policy.actionable_signals(source_counts, source_detail, policies)
    anomalies = parse_anomalies(stdout)
    movers = [a['ticker'] for a in anomalies]
    indices = parse_hk_indices(stdout) if args.market == 'hk' else None

    # Mover news probe runs concurrently alongside local context preparation;
    # peer scan was already prefetched concurrently with run_analyze() above.
    lanes = ThreadPoolExecutor(max_workers=2)
    peer_lane = None if peer_prefetch_lane is not None else lanes.submit(collect_peers, args.market)
    mover_news_lane = lanes.submit(mover_news.probe, movers, market=args.market)

    title = TITLE_TEMPLATES[(args.market, args.phase)].format(date=today)
    # Which rows this run actually refreshed. The analyzer keeps the previous
    # price for a holding no provider answered and its one "Failed:" line is
    # swallowed in --wechat mode, so the block alone reads as today (#2176).
    coverage = _harness_common.quote_coverage(
        args.market, book_path(WS),
        now=datetime.now(trading_calendar.HKT), started_at=started_at)
    raw_wechat_block = disclose_stale_quotes(
        intraday_policy.strip_suppressed_signal_lines(stdout.strip(), policies), coverage)
    market_cn = '港股' if args.market == 'hk' else '美股'
    commit_msg = f'portfolio: {market_cn}{COMMIT_PHASE_CN[args.phase]}价格更新'

    mover_thesis = research_surface.movers_thesis_context(movers)

    # Join independent peer/mover lanes started above.
    t_join = time.monotonic()
    try:
        if peer_prefetch_lane is not None:
            peers = _finalize_peers(peer_prefetch_lane.result(), args.market)
        else:
            peers = peer_lane.result()
        mover_news_ctx = mover_news_lane.result()
    finally:
        lanes.shutdown(wait=False)
    lanes_join_s = round(time.monotonic() - t_join, 2)

    # What the 08:00 brief already decided for this leg and has not filled yet.
    # Without it the prose re-derives the day from prices and can contradict the
    # plan it is supposed to be executing (issue #119). Never raises.
    from clawock.harness.intraday_delta import market_session_date
    plan_ctx = plan_surface.open_decisions_context(
        leg='HK' if args.market == 'hk' else 'US', today=market_session_date(args.market, started_at),
    )

    # The orders themselves are printed under the analyzer block, so the prose
    # reconciles against them without restating a size (#2840). A reduce order
    # the holding's strategy forbids is left out, as on the intraday card; the
    # disagreement stays in `strategy_conflicts`.
    strategy_conflicts = intraday_policy.plan_conflicts(policies, plan_ctx)
    plan_ctx = plan_surface.apply_policies(plan_ctx, policies)
    if policy_error and plan_ctx.get('daily_generation'):
        plan_ctx = {**plan_ctx, 'open': [], 'error': '持仓策略未核验'}
    exception_lines = []
    if args.market == 'us' and raw_wechat_block and not policy_error:
        from clawock.harness.intraday_recommendations import current_exception, render_card
        exception = current_exception(WS, plan_ctx, policies)
        if exception:
            plan_ctx = {**plan_ctx, 'exception': exception['rows'][0]}
            exc_card = render_card(exception)
            if exc_card:
                exception_lines = exc_card.splitlines()
                raw_wechat_block += '\n\n' + exc_card
    if raw_wechat_block and (stances := plan_surface.stance_lines(plan_ctx)):
        raw_wechat_block += '\n\n' + '\n'.join(stances)
    raw_wechat_block = plan_surface.append_order_block(
        raw_wechat_block, intraday_policy.without_conflicting_orders(policies, plan_ctx))
    debts, debts_error = risk_ledger.leg_debts(
        args.market.upper(), WS / 'memory' / 'risk_breaches.json')

    # Which of those conditions this phase's quotes already satisfy. Data only
    # here: the block above lists the orders, not whether a price was met —
    # the report's prose is written from this context. intraday_preflight also
    # renders the met conditions as a section and wakes on it.
    plan_triggers = plan_surface.triggered_conditions(
        plan_ctx,
        {row['ticker']: row['price']
         for row in _harness_common.parse_holdings_rows(stdout)
         if row.get('price') is not None},
    )
    # Disclosure only: a carried price still counts, the prose must say so.
    stale = set(coverage['unrefreshed'])
    for row in [*anomalies, *plan_triggers]:
        if row.get('ticker') in stale:
            row['quote_fresh'] = False

    try:
        live_ctx = live_lane.result()
    except Exception as exc:  # noqa: BLE001 — never raises; belt and braces
        live_ctx = {'as_of': None, 'sources': {}, 'summary': {},
                    'degraded': [f'实时资讯（{type(exc).__name__}）']}

    from clawock.decision import session_review
    from clawock.scheduling import before_first_intraday_run
    review = session_review.build(
        WS, args.market, now=started_at, plan_triggers=plan_triggers,
        before_first_run=before_first_intraday_run(args.market, started_at),
        unrefreshed=coverage['unrefreshed'])
    from clawock.harness import risk_notices
    followups = risk_notices.review(WS, leg=args.market.upper(), now=started_at)

    ledger = None
    try:
        ledger = json.loads((book_path(WS)).read_text(encoding='utf-8'))
        bucket = (ledger.get('portfolios') or {}).get(f'{args.market}_stocks') or {}
        holdings = {
            row['ticker']: {key: row.get(key) for key in (
                'ticker', 'shares', 'current_price', 'market_value', 'total_pnl',
                'pnl_percent', 'today_change_pct', 'today_pnl', 'data_source')}
            for row in bucket.get('holdings') or []
            if isinstance(row, dict) and row.get('ticker') and row.get('shares')
        }
    except (OSError, ValueError, TypeError, AttributeError):
        holdings = {}

    session_day = market_session_date(args.market, started_at)
    account_summary = (
        analyzer_payload.get('summary')
        if isinstance(analyzer_payload, dict) and isinstance(analyzer_payload.get('summary'), dict)
        else _harness_common.account_summary_from_book(ledger, args.market, session_day)
    )
    analyzer_signals = None
    analyzer_news = None
    index_strip = None
    holdings_table = None
    if isinstance(analyzer_payload, dict):
        raw_sigs = analyzer_payload.get('signals') or []
        _, analyzer_signals = intraday_policy.actionable_signals(source_counts, raw_sigs, policies)
        analyzer_news = analyzer_payload.get('news') or []
        index_strip = analyzer_payload.get('indices') or []
        holdings_table = analyzer_payload.get('holdings_table') or None

    result = {
        'prose_claims_version': prose_claims.VERSION,
        'status':             'ok',
        'market':             args.market,
        'phase':              args.phase,
        'date':               today,
        'session_date':       session_day,
        # microseconds so two runs in the same wall-clock second still get distinct
        # context_ids — the id is strictly per-invocation (2026-07-24 review).
        'generated_at':       datetime.now().isoformat(timespec='microseconds'),
        'raw_wechat_block':   raw_wechat_block,
        'account_summary':    account_summary,
        'index_strip':        index_strip,
        'holdings_table':     holdings_table,
        'analyzer_signals':   analyzer_signals,
        'analyzer_news':      analyzer_news,
        'extra_lines':        exception_lines,
        'title':              title,
        'commit_msg':         commit_msg,
        'signal_count':       signals,
        'anomalies':          anomalies,
        # Holdings whose price this run did not refresh (carried from the
        # last success); the block names them and so must the prose.
        'quote_coverage':     coverage,
        'index_direction':    indices,
        'peer_scan':          trim_peer_scan(peers, structured=True),
        'holdings':           holdings,
        'plan_context':       plan_ctx,
        'plan_triggers':      plan_triggers,
        'holding_policies':   policies,
        'strategy_conflicts': strategy_conflicts,
        'holding_policies_error': policy_error,
        'risk_debts':         debts,
        'risk_debts_error':   debts_error,
        'session_review':     review,
        'risk_followups':     followups,
        'mover_thesis':       mover_thesis,
        'mover_news':         mover_news_ctx,
        'known_catalysts':    known_catalysts.for_movers(
            [a['ticker'] for a in anomalies], today=today, tmp_dir=TMP),
        # Live filings and news per holding (cite carries each item's own
        # time); `degraded` names a source that did not answer.
        'live_information':   live_ctx,
        # 语义分档，不是数数（kcn 2026-08-26：「根据合适的语意来告警，不要做
        # 硬匹配」）：ALERT 是渲染端最严重的一行（当日 -8%），它单独一条就压
        # 过两条 STOP/TRIM，所以它自己就要一段风险提示。
        'needs_risk_section': (signals['alert'] >= 1
                               or (signals['stop'] + signals['trim']) >= 2),
    }
    result['context_id'] = compute_context_id(result)

    TMP.mkdir(parents=True, exist_ok=True)
    drop_stale_contexts(args.market, args.phase, today)
    out_path = context_path(args.market, args.phase, today)
    audit = json.dumps(result, ensure_ascii=False, indent=2)
    safe_write_text(str(out_path), audit)
    if args.packet_files:
        try:
            model_output = write_report_packet(TMP, result, audit)
        except (OSError, ValueError) as exc:
            detail = str(exc)[:400]
            record_preflight('failed', reason=detail, failure_stage='core_packet')
            print(json.dumps({'status': 'preflight_failed', 'context_id': result['context_id'],
                              'error': detail}, ensure_ascii=False))
            announce_context_path(out_path)
            return 2
    else:
        model_output = result
    timings_s = {
        'analyze_s': analyze_s,
        'lanes_join_s': lanes_join_s,
        'total_s': round(time.monotonic() - t_total, 2),
    }
    record_preflight('success', context_id=result['context_id'], timings_s=timings_s)

    print(json.dumps(model_output, ensure_ascii=False, indent=2))
    announce_context_path(out_path)
    return 0


def write_report_packet(tmp, context, audit):
    """Return paths for one parallel read batch, bound to this report run."""
    identity = {key: context[key] for key in ('context_id', 'market', 'phase', 'date')}
    target = packet_dir(tmp, identity['market'], identity['context_id'], namespace='report-packets')
    parts = publish_parts(target, context, identity, audit)
    refs = live_news_references(context)
    return {'status': 'ok', **identity, 'parts': parts, 'complete': True,
            'context_budget': parts_budget(parts),
            'prose_path': str(target / 'report-prose.md'),
            'coverage_refs': {field: f'[[/ctx/{field}|ack]]'
                              for field in ('quote_coverage', 'plan_context', 'risk_debts')
                              if field in context},
            'reference_modes': {'status': 'Use |status on an existing status field',
                                'ack': 'Use coverage_refs for context acknowledgments',
                                'cite': 'Use news_cites for original news records',
                                'ticker': 'Use mover_tickers or an actual /ticker field'},
            'news_cites': {ticker: f'[[{paths[0]}|cite]]' for ticker, paths in refs.items()},
            'mover_tickers': [f'[[/ctx/anomalies/{i}/ticker]]'
                              for i, _ in enumerate(context.get('anomalies') or [])]}


def main(argv=None):
    # The parent records preflight_crashed if the collector leaves no outcome.
    args = _parse_args(argv)
    if (args.market, args.phase) not in TITLE_TEMPLATES:
        return 2
    now = datetime.now(trading_calendar.HKT)
    job = workflow_outcomes.job_for(args.market, args.phase)
    slot = workflow_outcomes.slot_for_job(job, now)
    shipped = slot_shipped(TMP, 'report', market=args.market, phase=args.phase,
                           date=now.date().isoformat())
    return supervise_preflight('clawock.harness.report_preflight', argv, workspace=WS, job=job,
                               slot=slot, started=now, shipped=shipped)


if __name__ == '__main__':
    sys.exit(main())
