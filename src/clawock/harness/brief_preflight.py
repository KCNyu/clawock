#!/usr/bin/env python3
"""
brief_preflight.py — deterministic data collection for daily-deep-brief harness.

Runs everything that must happen BEFORE LLM analysis. It keeps a complete audit
context, then emits a budgeted core plus generation-bound lazy bundles for the
LLM (FX rate, concentration, retrospective, etc.) so it cannot forget steps or
silently absorb an unbounded monolith.

Steps:
  1. Refresh US + HK prices (mutates portfolio.json)
  2. Fetch FX rate (3-route fallback)
  3. Snapshot portfolio.json → memory/snapshots/{date}.json
  4. Compute HHI concentration + Top2 for HK and US legs
  5. Compute USD-base / HKD-base book totals
  6. Pull SEC EDGAR fundamentals for US singles (is_leveraged_etf=false)
  7. Locate prior plan.json + compute retrospective (trigger fired + simulated PnL)
  8. Peer scan
  9. Self-calibration
 10. Risk metrics
 11. Catalyst calendar (next 14d earnings + FOMC + macro)
 12. Benchmark history (SPY + HSI/HSTECH) for equity curve overlay
 13. Load macro + sentiment snapshots (read assets/data/{macro,sentiment}.json)
 14. Write the full audit context + model-facing manifest/core/bundles

Output (stdout): step-by-step progress; final summary with issue count.
Exit: 0 if no issues, 1 if any data leg failed.
"""

from clawock.paths import bars_dir as book_bars_dir, portfolio_path as book_path, sidecar_dir, snapshots_dir
from clawock.safe_io import to_number as _share_number
from clawock.harness.artifacts import refresh_json, clawock_argv, record_checkpoint
from clawock.harness.deadline import run_bounded
from clawock.run_budgets import BRIEF_PREFLIGHT_TIMEOUT_SECONDS

from clawock.portfolio.guardrail import (  # noqa: F401  (re-export)
    GUARDRAIL_CAPS,
    LEV_1X_SWAP,
    _holding_pnl_pct,
    _is_leveraged_etf,
    _swap_suggestions,
    compute_breakeven_math,
    compute_concentration,
    compute_risk_guardrail,
)
from clawock.portfolio.math import ledger_rows

import argparse
import concurrent.futures
import copy
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, date, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from clawock import prose_claims
from clawock.workspace import workspace_root
from clawock.plugin_host import live as live_plugins
from clawock import sessions as trading_calendar
from clawock import history_store
from clawock.safe_io import safe_write_bytes, safe_write_text, jsonl_line
from clawock.context import brief as brief_context
from clawock.decision import ledger as decision_v2
from clawock.decision.book import pnl_totals
from clawock.portfolio import fx as fx_provider, integrity as portfolio_integrity
from clawock.decision import packet as brief_decision_packet
from clawock.decision import add_policy, add_side, dca_ladder, intraday_policy, left_side, preposition
from clawock.decision import signals as bar_signals
from clawock.decision import plans as decision_plans
from clawock.decision import risk as risk_discipline
from clawock.decision import theses as thesis_registry
from clawock.decision import watch_list as watch_list_scan
from clawock.evidence import live_sources, research_surface
from clawock.market_data import mover_evidence as mover_news
from clawock.market_data import peer_scan

WS = workspace_root()
TMP_DIR = WS / 'memory' / '.tmp'
SNAPSHOT_DIR = snapshots_dir(WS)

from clawock.automation import workflow_outcomes  # noqa: E402
from ._watchdog_common import slot_shipped  # noqa: E402
from clawock.instruments import get as get_instrument  # noqa: E402
from clawock.instruments import is_leveraged, is_leveraged_holding  # noqa: E402
from clawock.instruments import compute_lookthrough_exposure  # noqa: E402


def _fetch_hk_results_notices(ticker):
    """KCNyu's free HK notice feed; core only consumes injected records."""
    symbol = mover_news.tencent_symbol(ticker, "hk")
    if not symbol:
        return []
    payload = mover_news._http_json(
        f"{mover_news.TENCENT_NEWS}?symbol={symbol}&n=20&page=1&type=0"
    )
    return ((payload or {}).get("data") or {}).get("data") or []


def _run_clawock(command, args=None, timeout=120):
    """Run one package command in the selected workspace."""
    try:
        result = subprocess.run(
            clawock_argv(command, *(args or [])), cwd=WS,
            capture_output=True, text=True, timeout=timeout)
        return (result.stdout or '') + (result.stderr or ''), result.returncode == 0
    except Exception as exc:
        return f'{type(exc).__name__}: {exc}', False


def _action_track_record():
    """How each kind of advice has actually settled, for the brief to print.

    Count the whole ledger's T+1 evaluation outcomes by action. The hit rate is
    win / (win + loss + flat); it is None when no calls have settled. These
    counts change as `settle_decisions` writes outcomes, so the returned values
    are the source, not a frozen example. Keep `not_triggered` separate: a
    conditional order that never filled is not a wrong call.
    """
    try:
        rows = decision_v2.load_decisions()
    except Exception as exc:  # noqa: BLE001 — the brief must survive a bad ledger
        return {'error': f'{type(exc).__name__}: {exc}'[:160], 'by_action': {}}
    tally = {}
    for row in rows:
        action = row.get('action')
        outcome = ((row.get('evaluation') or {}).get('outcome'))
        if not action or outcome not in ('win', 'loss', 'flat', 'not_triggered'):
            continue
        seat = tally.setdefault(action, {'win': 0, 'loss': 0, 'flat': 0, 'not_triggered': 0})
        seat[outcome] += 1
    for action, seat in tally.items():
        settled = seat['win'] + seat['loss'] + seat['flat']
        seat['settled'] = settled
        seat['hit_rate'] = round(seat['win'] / settled, 4) if settled else None
    return {'horizon': 'T+1 (evaluation.outcome, fill assumed)',
            'by_action': tally}


def _opportunity_reads(open_decisions, portfolio):
    """The add side of the book, read off the settled daily bars.

    WHY THIS EXISTS. Until 2026-09-05 the brief context carried 34 fields and
    not one of them was an opportunity: portfolio, guardrail, discipline, macro,
    sentiment, quant signals — every input described risk or state. The model
    that writes the day's decisions therefore never saw a breakout, and the
    ledger shows exactly that: 789 decisions in which `risk_rule` (which does
    get an explicit "cut N shares" input) wrote 135 cuts at mean confidence
    0.81, while `catalyst`/`macro`/`sentiment`/`peer` wrote `hold_and_watch`
    145 times out of 148. Between 07-20 and 09-05 the bar store held 48
    close-confirmed breakouts across 18 names and the ledger recorded zero add
    decisions — not because the desk decided against them, because the process
    that writes decisions could not see them.

    Nothing here authorises anything, and nothing here is a new rule: the states
    come from `add_side.classify_level`, the thresholds from
    `config/add-alpha-policy.json`, the numbers from `signals.compute_signals`
    over `memory/bars`, and the verdicts from the same `add_side.read_rows` the
    intraday slot uses — with `close_confirmed=True`, because this reader is
    looking at closes the market actually printed rather than a live quote.
    """
    try:
        policy = json.loads((WS / 'config' / 'add-alpha-policy.json').read_text())
    except Exception:  # noqa: BLE001 — a missing policy must not red the brief
        policy = {}
    params = add_policy.read_params(policy)
    near_pct, no_chase_z = params['near_pct'], params['no_chase_z']
    profile = add_policy.entry_profile('brief')

    signals_by_label, unreadable = {}, []
    bars_dir = book_bars_dir(WS)
    for path in sorted(bars_dir.glob('*.json')):
        label = path.stem
        try:
            doc = json.loads(path.read_text())
            if doc.get('retired'):
                continue
            store = doc.get('bars') or {}
            rows = [{'date': day, **{k: store[day][k] for k in ('open', 'high', 'low', 'close')}}
                    for day in sorted(store)
                    if all(store[day].get(k) is not None for k in ('open', 'high', 'low', 'close'))]
            signals_by_label[label] = bar_signals.compute_signals(rows)
        except Exception as exc:  # noqa: BLE001 — one bad file is not a red cron
            unreadable.append({'label': label, 'error': f'{type(exc).__name__}: {exc}'[:160]})

    # Both entries derive row identity from actual holdings. The bar store is a
    # registry-wide cache and cannot decide whether an underlying is held.
    # If a proxy has no settled series, keep a held product's own chart.
    holdings_of = {}
    for detail in bar_signals.universe_details(portfolio=portfolio):
        label = detail['label']
        members = list(detail.get('source_holdings') or [])
        if label in signals_by_label:
            holdings_of[label] = members
        else:
            for member in members:
                if member in signals_by_label:
                    holdings_of[member] = [member]
    selected = {label: signals_by_label[label] for label in holdings_of}
    radar = add_side.radar(selected, holdings_of=holdings_of,
                           confirmed_at_close=profile['close_confirmed'],
                           left_policy=left_side.load_policy(), **params)
    reads = add_side.read_rows(radar=radar, levels=radar.get('levels'),
                               plan_context=open_decisions,
                               close_confirmed=profile['close_confirmed'],
                               # Same gates as the slot: the leveraged sleeve and the
                               # policy's size-cap quote. No information lane here
                               # (ENTRY_PROFILES['brief']['information_lane']).
                               leveraged={member for members in holdings_of.values()
                                          for member in members
                                          if is_leveraged_holding({'ticker': member})},
                               policy=policy)
    rows = reads['rows']

    # A silent zero is what produced 「为什么只有卖出」— say which of the three
    # reasons it was, so an empty add side is an answer and not an absence.
    over = [r for r in (radar.get('rows') or []) if r['state'] == 'wait_rebreak']

    def _name_for(label):
        # The radar's numbers are the signal symbol's. A held proxy named beside
        # them must say whose number it is (RKLX -6.6% was RKLB's, #2309).
        members = holdings_of.get(label, [label])
        named = '/'.join(members)
        return named if label in members else f'{named}（标的 {label}）'

    if reads['candidate_count']:
        why_none = None
    elif not signals_by_label:
        why_none = '没有可读的日线（memory/bars 空或全部不可解析）'
    elif over:
        # The most informative zero of the three: the breakout DID happen and
        # the no-chase filter demoted it. Naming the names and the z is what
        # lets kcn argue with the threshold instead of with the silence.
        names = '、'.join(
            f"{_name_for(r['label'])} z={r['zscore20']}"
            for r in over[:4])
        why_none = (f'{len(over)} 只已收盘站上前 20 日高，但 z≥{no_chase_z:g} 判为追高'
                    f'（policy: 等回踩不破再谈）：{names}')
    elif reads.get('discipline_downgraded_count') or reads['reject_count']:
        # Since 2026-09-25 discipline downgrades a read to wait (kcn:
        # 「降级 + 说明理由」) instead of rejecting it; reject is a thesis red line.
        blocked = reads.get('discipline_downgraded_count') or reads['reject_count']
        why_none = (f"{blocked} 只被未了结的纪律动作或 thesis 红线挡住"
                    f"（先把 cut/trim 走完，再谈加仓）")
    else:
        nearest = sorted(((v.get('pct_from_high'), k)
                          for k, v in (radar.get('levels') or {}).items()
                          if v.get('pct_from_high') is not None), reverse=True)[:3]
        near_txt = '、'.join(
            f"{_name_for(k)} {p:+.1f}%" for p, k in nearest
        ) or '无可比价位'
        why_none = (f'全部持仓收盘未站上前 20 日高，收盘距高最近的三只：{near_txt}'
                    f'（突破是唯一有回测边缘的加仓形态，#819）')

    return {
        'schema_version': 1,
        'confirmed_at_close': True,
        'policy': reads['policy'],
        'near_pct': near_pct,
        'no_chase_zscore': no_chase_z,
        'counts': {'candidate': reads['candidate_count'],
                   'wait': reads['wait_count'],
                   'reject': reads['reject_count']},
        'rows': rows,
        'levels': radar.get('levels') or {},
        'why_no_candidate': why_none,
        'unreadable': unreadable,
    }


def _technical_setup_usage():
    """Count every broker-observed setup tranche, regardless of alpha driver."""
    usage = {}
    for row in decision_v2.load_decisions():
        setup_id = row.get('technical_setup_id')
        campaign_id = row.get('technical_campaign_id')
        if (row.get('action') not in decision_v2.ADD_ACTIONS
                or not setup_id or not campaign_id
                or (row.get('execution') or {}).get('status') != 'followed'):
            continue
        ticker = str(row.get('ticker') or '')
        by_setup = usage.setdefault(ticker, {})
        by_setup[campaign_id] = by_setup.get(campaign_id, 0) + 1
    return usage


def fetch_fx_rate():
    try:
        result = subprocess.run(
            clawock_argv('fx', '--json'), cwd=WS, capture_output=True,
            text=True, timeout=30)
        out, ok = result.stdout, result.returncode == 0
    except Exception as exc:
        out, ok = f'{type(exc).__name__}: {exc}', False
    if ok:
        try:
            payload = json.loads(out)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict) and fx_provider.valid_rate(payload.get('rate')) is not None:
            if payload.get('source') != fx_provider.PEG_FALLBACK_SOURCE:
                return payload
            out = f"{fx_provider.PEG_FALLBACK_SOURCE}: {payload.get('warning', 'no observed rate')}"
    # A failed fetch reads the FX owner's cache: an observed rate (stale ones
    # flagged) or `rate: None`. This returned a written-in 7.80 that
    # pnl_totals accepted and the plan's book carried as a real rate (#3183).
    cached = fx_provider.read_cached_usdhkd()
    source = (f"{cached['source']} (cached; fx fetch failed)"
              if cached['rate'] is not None else 'UNAVAILABLE')
    return {**cached, 'source': source, 'error': out[-300:]}




def collect_us_fundamentals(portfolio):
    """Pull SEC EDGAR --financials for the non-leveraged US singles, in one spawn.

    One process for the whole list, not one per ticker (#918). The SEC throttle
    inside ``market_data.filings`` is an in-process ``_last_call``, so N spawns
    hold N independent limiters — which is why this loop could never simply be
    parallelised, and why the batch mode exists instead. Sequential inside that
    single process keeps the desk's request rate the one it declares.
    """
    tickers = [h['ticker'] for h in portfolio['portfolios']['us_stocks']['holdings']
               if (_share_number(h.get('shares', 0)) or 0) > 0 and not _is_leveraged_etf(h)]
    if not tickers:
        return {}
    # 单只时保持原来的单只形状；两只以上走 batch。超时按只数给，别让第五只
    # 去挤第一只的预算。
    timeout = 30 if len(tickers) == 1 else 20 * len(tickers)
    try:
        result = subprocess.run(
            clawock_argv('filings', *tickers, '--financials', '--json'),
            cwd=WS, capture_output=True, text=True, timeout=timeout,
        )
        out, ok = result.stdout, result.returncode == 0
    except Exception as exc:
        out, ok = f'{type(exc).__name__}: {exc}', False
    if not ok:
        return {ticker: {'error': out[-300:]} for ticker in tickers}
    try:
        payload = json.loads(out)
    except json.JSONDecodeError:
        return {ticker: {'error': 'parse failed', 'raw': out[:300]}
                for ticker in tickers}
    if len(tickers) == 1:
        return {tickers[0]: payload}
    batch = payload.get('batch') or {}
    return {ticker: batch.get(ticker, {'error': 'missing from batch response'})
            for ticker in tickers}













GUARDRAIL_HISTORY = sidecar_dir(WS) / 'guardrail_history.jsonl'


def _concentration_line(conc):
    """One leg's [5] log line. compute_concentration answers {} for an empty
    leg and {'error': ...} for a zero-value one; `None:.3f` crashed the whole
    preflight on either (#1869)."""
    hhi = conc.get('hhi')
    if hhi is None:
        return f"HHI=n/a ({conc.get('error') or 'no holdings'})"
    return f"HHI={hhi:.3f} {conc.get('verdict')} (Top2 {conc.get('top2_pct')}%)"


def _append_guardrail_history(today, guardrail, hk_conc, us_conc, risk):
    """Persist the day's guardrail verdict so its value becomes measurable.

    The caps are the part of this system that demonstrably works — the 2026-06
    drawdown was a construction problem, and they exist to stop it recurring. But
    they were recomputed into gitignored tmp every morning and thrown away, so
    "what did the guardrail prevent?" had no data behind it while every timing
    call was scored to four decimals. One row per brief, appended, idempotent by
    date. Nothing can be reconstructed retroactively, so this starts today and
    accrues; do not expect a verdict from it for some weeks.
    """
    try:
        row = {
            'date': today,
            'breach_count': guardrail.get('breach_count'),
            'breaches': [{k: b.get(k) for k in ('type', 'leg', 'ticker', 'severity', 'detail')}
                         for b in (guardrail.get('breaches') or [])],
            'hard_stop_watch': [{k: h.get(k) for k in ('ticker', 'leg', 'pnl_pct')}
                                for h in (guardrail.get('hard_stop_watch') or [])],
            'eff_lev_caps': guardrail.get('eff_lev_caps'),
            'lev_regime_tier': ((guardrail.get('lev_regime') or {}).get('tier')),
            'hk_top2_pct': (hk_conc or {}).get('top2_pct'),
            'us_top2_pct': (us_conc or {}).get('top2_pct'),
            'us_beta_spx': ((risk or {}).get('us') or {}).get('beta_spx'),
        }
        existing = []
        if GUARDRAIL_HISTORY.exists():
            existing = [l for l in GUARDRAIL_HISTORY.read_text().splitlines()
                        if l.strip() and json.loads(l).get('date') != today]
        GUARDRAIL_HISTORY.parent.mkdir(parents=True, exist_ok=True)
        safe_write_text(
            str(GUARDRAIL_HISTORY),
            ''.join(l + '\n' for l in existing)
            + jsonl_line(row, label='guardrail_history'))
        print(f'  guardrail_history: {today} ({row["breach_count"]} breaches)')
    except Exception as e:  # never block the brief on bookkeeping
        print(f'warn: guardrail history append failed: {e}', file=sys.stderr)




def find_prior_plan(today_iso):
    """Most recent memory/*-plan.json with filename date < today."""
    candidates = sorted((WS / 'memory').glob('*-plan.json'))
    today_filename = f'{today_iso}-plan.json'
    prior = [p for p in candidates if p.name < today_filename]
    return prior[-1] if prior else None


def compute_retrospective(prior_plan_path, portfolio, ledger_decisions=None):
    """Yesterday's plan, scored by the settled ledger — never by a snapshot.

    Until #964 this function recomputed its own trigger verdicts from the
    portfolio snapshot's ``current_price`` / ``day_open`` / ``day_high`` /
    ``day_low``. Those fields carry the vintage of whichever cron last fetched,
    not of a trading session — the repo's own ``market_data/bars`` docstring
    lists the damage (00100 showed one identical (high, low) across four
    different sessions; ``current_price`` was the previous close in half the
    snapshots). So the same decision could carry two contradictory verdicts in
    one context bundle: the ledger's, settled against canonical bars, and this
    one's. The LLM was fed both and asked to calibrate confidence on them.

    There is now one verdict per decision, and it is the ledger's. This function
    only *joins*: plan-side facts (what was authorised, at what confidence) meet
    ``evaluation`` (what the bars say happened), and every scored field carries
    ``verdict_source`` so a reader can tell join from judgement. The money-shaped
    ``simulated_pnl`` is gone with the snapshot prices it was made of;
    ``benefit_t1_pct`` from the ledger is the same question answered against
    session-dated bars.
    """
    if not prior_plan_path:
        return {'prior_plan_date': None, 'decisions': [], 'note': 'first run (no prior plan)'}

    try:
        prior = json.loads(prior_plan_path.read_text())
    except Exception as e:
        return {'error': f'parse prior plan failed: {e}', 'path': str(prior_plan_path)}

    all_holdings = (portfolio['portfolios']['hk_stocks']['holdings'] +
                    portfolio['portfolios']['us_stocks']['holdings'])
    held = {h['ticker'] for h in all_holdings}

    by_id = {}
    by_plan = {}
    for settled in ledger_decisions or []:
        if settled.get('decision_id'):
            by_id[settled['decision_id']] = settled
        by_plan.setdefault(
            (settled.get('plan_date'), settled.get('ticker'), settled.get('action')),
            settled,
        )

    results = []
    for action in prior.get('decisions', []):
        ticker = action.get('ticker')
        bucket = action.get('action', '')
        condition = action.get('condition') or {}
        # decision_id is the join key; the (date, ticker, action) fallback covers
        # plans authored before ids existed. A miss is reported as a miss — an
        # unsettled decision must not be silently scored here, because "score it
        # myself" is exactly the second implementation #964 removed.
        settled = (by_id.get(action.get('decision_id'))
                   or by_plan.get((prior.get('date'), ticker, bucket)))
        evaluation = (settled or {}).get('evaluation') or {}

        session = evaluation.get('trigger_session')
        if settled is not None and not session:
            session, _reason = decision_v2.evaluation_session(settled)
        day_bar = decision_v2.bar(ticker, session) if session else None

        results.append({
            'ticker':                   ticker,
            'decision_id':              action.get('decision_id'),
            'episode_id':               action.get('episode_id'),
            'thesis_id':                action.get('thesis_id'),
            'strategy_id':              action.get('strategy_id'),
            'action':                   bucket,
            'plan_trigger_type':        condition.get('type', 'manual'),
            'plan_trigger_price':       condition.get('price'),
            'plan_size_shares':         (action.get('size') or {}).get('shares'),
            'plan_confidence':          action.get('confidence'),
            'plan_rationale':           action.get('rationale'),
            'still_held':               ticker in held,
            # —— 以下全部来自 decision_v2 的结算，本函数不自己判 ——
            'trigger_fired':            evaluation.get('triggered'),
            'trigger_session':          session,
            'settlement_status':        evaluation.get('status'),
            'outcome':                  evaluation.get('outcome'),
            'execution_price':          (evaluation.get('execution_price')
                                         if evaluation.get('execution_price') is not None
                                         else evaluation.get('reference_price')),
            'benefit_t1_pct':           evaluation.get('benefit_t1_pct'),
            'session_bar':              ({k: day_bar[k] for k in ('open', 'high', 'low', 'close')}
                                         if day_bar else None),
            'verdict_source':           ('decision_ledger' if settled is not None
                                         else 'unsettled_no_ledger_row'),
            'verdict_basis':            'memory/bars (session-dated, unadjusted)',
            'verdict_note':             (evaluation.get('not_evaluable_reason')
                                         or evaluation.get('pending_reason')
                                         or evaluation.get('fill_reason')),
        })

    # Confidence calibration buckets
    def _calib(lo, hi):
        scored = [r for r in results
                  if r.get('plan_confidence') is not None
                  and lo <= r['plan_confidence'] < hi
                  and r['trigger_fired'] is not None]
        fired = sum(1 for r in scored if r['trigger_fired'])
        return f'{fired}/{len(scored)}' if scored else 'n/a'

    return {
        'prior_plan_date': prior.get('date'),
        'prior_plan_path': str(prior_plan_path),
        'verdict_source': 'decision_v2 ledger settled against memory/bars',
        'decisions':       results,
        'confidence_calibration': {
            'conf_80_100':  _calib(0.80, 1.01),
            'conf_60_79':   _calib(0.60, 0.80),
            'conf_below_60': _calib(0.0,  0.60),
        },
    }


def collect_peer_scan(portfolio):
    """Delegates to the shared peer scanner (also used by report_preflight)."""
    return peer_scan.collect(portfolio, preserve_divergence=True)


@lru_cache(maxsize=180)
def _shares_snapshot(directory: Path, date_iso: str):
    """Use the latest available snapshot at or before the requested date."""
    date.fromisoformat(date_iso)
    snapshots = {path.stem: path for path in (directory / history_store.ARCHIVE_DIR_NAME).glob('*.json')}
    snapshots.update({path.stem: path for path in directory.glob('*.json')})
    selected = max((day for day in snapshots if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day)
                    and day <= date_iso), default=None)
    if selected is None:
        return None, {}
    try:
        data = json.loads(snapshots[selected].read_bytes())
        rows = [holding for leg in ('hk_stocks', 'us_stocks')
                for holding in data['portfolios'][leg]['holdings']]
        amounts = {holding['ticker']: int(holding['shares']) for holding in rows}
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return None, {}
    return selected, amounts


def _shares_at_date(ticker, date_iso):
    _selected, amounts = _shares_snapshot(SNAPSHOT_DIR, date_iso)
    return amounts.get(ticker)


def _detect_followed(row, min_window_days=None):
    """Compare shares on plan_date vs T+N. Return 'true' / 'false' / 'unknown'.

    Bucket → expected delta:
      cut / trim_on_rebound → shares should DECREASE
      add_only_on_trigger / add_on_breakout → shares should INCREASE
      hold_and_watch / watch / t_only → shares should be UNCHANGED

    min_window_days defaults to `decision_v2.verification_window_days`:
      hold_and_watch / watch / t_only → T+1 (held by next day = followed)
      cut / trim / add → T+2 (give user a working day to actually trade)
    """
    plan_date = row.get('plan_date')
    ticker = row.get('ticker')
    bucket = row.get('bucket', '').lower()
    if not (plan_date and ticker):
        return 'unknown'

    if min_window_days is None:
        # One definition, in decision_v2: _exec_rate needs the identical rule to
        # separate "not verifiable yet" from "never will be", and a second copy
        # here would drift without anything failing.
        condition = row.get('condition') or {}
        min_window_days = decision_v2.verification_window_days(
            bucket,
            plan_date=plan_date,
            leg=row.get('leg'),
            valid_for_sessions=condition.get('valid_for_sessions'),
        )

    # Day before plan_date anchors the comparison to the preceding book.
    try:
        plan_dt = datetime.strptime(plan_date, '%Y-%m-%d')
        before_dt = (plan_dt - timedelta(days=1)).strftime('%Y-%m-%d')
        after_dt = (plan_dt + timedelta(days=min_window_days)).strftime('%Y-%m-%d')
    except Exception:
        return 'unknown'

    # don't look ahead if window end is in the future — same HKT-date rule as
    # decision_v2._exec_rate (ledger.py:1805), so scorecard "stranded" and this
    # resolver never disagree on "not verifiable yet" vs "will never be" (#1749).
    if trading_calendar.hkt_today() < plan_dt.date() + timedelta(days=min_window_days):
        return 'unknown'  # too early; will retry next preflight

    shares_before = _shares_at_date(ticker, before_dt)
    shares_after  = _shares_at_date(ticker, after_dt)
    if shares_before is None or shares_after is None:
        return 'unknown'

    before_source, _ = _shares_snapshot(SNAPSHOT_DIR, before_dt)
    after_source, _ = _shares_snapshot(SNAPSHOT_DIR, after_dt)
    row['share_snapshots'] = {
        'before': {'requested': before_dt, 'as_of': before_source},
        'after': {'requested': after_dt, 'as_of': after_source},
    }
    if before_source is not None and before_source == after_source:
        return 'unknown'
    delta = shares_after - shares_before

    # Apply bucket rule
    if bucket in ('cut', 'trim_on_rebound'):
        return 'true' if delta < 0 else 'false'
    if bucket in ('add_only_on_trigger', 'add_on_breakout'):
        return 'true' if delta > 0 else 'false'
    if bucket in ('hold_and_watch', 'watch', 't_only'):
        return 'true' if delta == 0 else 'false'  # you held → followed; you bought/sold → didn't follow plan
    return 'unknown'  # 未识别 bucket




def compute_reflections(portfolio):
    """Episode-level lessons for currently held tickers, same-ticker and cross-ticker.

    The per-ticker axis answers "what did this name do last time"; a thin name
    (n=1/2) cannot answer "what does this action do across the book". The
    `cross_ticker` axis supplies that baseline without the ticker's own rows
    (#3460). It is deterministic, a few dozen bytes per bucket, and never
    enters the packet projection.
    """
    rows = decision_v2.episode_representatives(decision_v2.load_decisions(), 't1')
    settled_all = [
        r for r in rows
        if (r.get('evaluation') or {}).get('outcome') in ('win', 'loss', 'flat')
    ]
    buckets_all = {}
    for r in settled_all:
        buckets_all.setdefault(r['action'], []).append(r)

    held = {h['ticker'] for leg in ('hk_stocks', 'us_stocks')
            for h in ledger_rows(portfolio['portfolios'][leg]['holdings']) if (_share_number(h.get('shares', 0)) or 0) > 0}
    out = {}
    for tk in sorted(held):
        # flat is a settled outcome: it counts in n, never as a win (#3154/#3157).
        settled = [r for r in rows if r['ticker'] == tk and (r.get('evaluation') or {}).get('outcome') in ('win', 'loss', 'flat')]
        if not settled:
            continue
        settled.sort(key=lambda r: r['plan_date'])
        wins = sum(1 for r in settled if (r.get('evaluation') or {}).get('outcome') == 'win')
        # dominant bucket history + a plain lesson
        by_b = {}
        for r in settled:
            by_b.setdefault(r['action'], []).append(r)
        lessons = []
        for b, rs in by_b.items():
            w = sum(1 for r in rs if (r.get('evaluation') or {}).get('outcome') == 'win')
            verb = {'cut': '清', 'trim_on_rebound': '减', 'add_only_on_trigger': '加',
                    'hold_and_watch': '持', 't_only': 'T'}.get(b, b)
            lessons.append(f'{verb}×{len(rs)} 胜{w}')
        recent = settled[-3:]
        # A name with a thin bucket cannot see the book's base rate for that
        # action from its own rows. Only the buckets that are thin (n<10) and
        # have at least five rows elsewhere are worth the bytes.
        cross = []
        for action, own_rows in by_b.items():
            if len(own_rows) >= 10:
                continue
            others = [r for r in buckets_all.get(action, []) if r['ticker'] != tk]
            if len(others) < 5:
                continue
            other_wins = sum(1 for r in others
                             if (r.get('evaluation') or {}).get('outcome') == 'win')
            cross.append({'action': action, 'n': len(others), 'win': other_wins,
                          'win_rate': round(other_wins / len(others), 2)})
        cross.sort(key=lambda row: (-row['n'], row['action']))
        out[tk] = {
            'n': len(settled),
            'win_rate': round(wins / len(settled), 2),
            'bucket_history': '; '.join(lessons),
            **({'cross_ticker': cross[:3]} if cross else {}),
            'recent': [{'date': r['plan_date'], 'strategy_id': r.get('strategy_id'),
                        'action': r['action'], 'conf': r.get('confidence'),
                        'outcome': (r.get('evaluation') or {}).get('outcome'),
                        'benefit_pct': (r.get('evaluation') or {}).get('benefit_t1_pct')} for r in recent],
            'lesson': (f'{tk}: 过去 {len(settled)} 个策略 episode 胜率 {wins/len(settled):.0%}'
                       + ('（主动 call 多半没跑赢持有，本次谨慎）' if wins / len(settled) < 0.5 else '')),
        }
    return out


def trim_abstaining_calibrators(metrics):
    """Inject only the calibrator rows that can still change a sizing decision.

    `hierarchical_calibration.current_group_calibrators` is one row of beta-binomial
    posterior state per `action + driver + condition + regime` group. On 2026-07-27
    that was 42 rows / 27KB — 10.7% of the whole injected context, re-sent on every
    turn of a 17-minute multi-turn run. `build_dashboard.trim_decision_metrics`
    already drops the same block from the public payload (#102); the brief, which
    pays for it far more often, kept shipping all of it.

    Dropping the abstaining rows is behaviour-preserving because every reader
    defines a missing row and an abstaining row as the same fact: the skills say
    a group absent from the table has too little evidence, and
    `decision_v2.bind_plan_calibration` stamps an unmatched decision as
    `abstain_insufficient_evidence`.

    The filter is `evidence_sufficient`, not `edge_supported`, on purpose.
    decision_v2 defines `edge_supported = not abstain and ci[0] > 0.5` while
    `evidence_sufficient = not abstain`, so evidence-sufficient is the strictly
    weaker predicate and *cannot* drop a row that would have multiplied size — it
    also leaves the rows that are one settled episode away from clearing the bar.
    Filtering on `edge_supported` would ship nothing at all on a day like
    2026-07-27, and the table would silently reappear as load-bearing later.

    Counts and reasons for everything dropped stay in the payload, so a shrinking
    table reads as evidence being thin rather than as data going missing.
    """
    if not isinstance(metrics, dict):
        return metrics
    calibration = metrics.get('hierarchical_calibration')
    if not isinstance(calibration, dict):
        return metrics
    groups = calibration.get('current_group_calibrators')
    if not isinstance(groups, list):
        return metrics

    kept = [g for g in groups if isinstance(g, dict) and g.get('evidence_sufficient')]
    omitted = [g for g in groups if g not in kept]
    reasons = {}
    for g in omitted:
        if isinstance(g, dict):
            reason = g.get('abstain_reason') or 'unspecified'
            reasons[reason] = reasons.get(reason, 0) + 1

    trimmed = dict(calibration)
    trimmed['current_group_calibrators'] = kept
    trimmed['current_group_calibrator_count'] = len(groups)
    trimmed['current_group_calibrators_omitted'] = len(omitted)
    trimmed['omitted_abstain_reasons'] = reasons
    trimmed['omitted_rule'] = (
        'Rows with evidence_sufficient=false are omitted; treat any group absent '
        'from this table as abstain (signal_size_multiplier=0), which is what both '
        'skills already require for a missing row.')
    return {**metrics, 'hierarchical_calibration': trimmed}


def compute_decision_metrics():
    """Settle the v2 ledger and return episode-level decision metrics."""
    # Held across load..write (#1482): a manual mark-followed between the two
    # would otherwise be erased by this run's stale copy.
    with decision_v2.ledger_lock():
        decisions = decision_v2.load_decisions()
        writeback_input = copy.deepcopy(decisions)
        # Detect only against this batch's trigger, never yesterday's cached verdict.
        decision_v2.settle_decisions(decisions)
        # Preserve execution ground truth while migrating; prospective detection is
        # applied only to triggered decisions whose execution is still unknown.
        for d in decisions:
            if (d.get('execution') or {}).get('status') != 'unknown':
                continue
            if (d.get('evaluation') or {}).get('triggered') is not True:
                continue
            legacy_view = {
                'plan_date': d.get('plan_date'), 'ticker': d.get('ticker'),
                'bucket': d.get('action'), 'leg': d.get('leg'),
                'condition': d.get('condition') or {},
            }
            verdict = _detect_followed(legacy_view)
            if verdict in ('true', 'false'):
                d['execution'] = {'status': 'followed' if verdict == 'true' else 'not_followed',
                                  'detected_at': datetime.now().isoformat(), 'source': 'snapshot_shares_diff',
                                  'share_snapshots': legacy_view.get('share_snapshots')}
        decision_v2.write_decisions(decisions)
    from clawock import scorecard_provenance
    metrics = trim_abstaining_calibrators(decision_v2.compute_metrics(decisions))
    scorecard_provenance.record_live_snapshot(
        metrics['provenance'], decisions, WS, writeback_input=writeback_input)
    # By method and by whether the registered policy agreed (#2844). A report,
    # never a gate: a failure here leaves the brief without it, not red.
    try:
        from clawock.decision import method_evaluation, proposals
        metrics['method_evaluation'] = method_evaluation.brief_view(
            method_evaluation.evaluate(decisions, proposals.load(WS)))
    except Exception as exc:  # noqa: BLE001
        print(f'   ⚠ method evaluation failed: {type(exc).__name__}: {exc}')
    return metrics


def refresh_daily_bars():
    """Append newly closed sessions to `memory/bars/` before anything settles.

    The canonical bar store is what decision_v2 settles against, and settling only
    *reads* it — nothing in the ledger path ever fetches. The store was backfilled
    once (8aad505, every bar stamped 2026-07-15T23:39) and then had no writer at
    all: no cron, no contract entry, no workflow called the daily-bar writer. So each
    new session was invisible to the ledger, its decisions stayed `pending`
    forever, and the dashboard kept refreshing around a win rate that could no
    longer move. This is that writer, and it has to run ahead of [10].

    Non-fatal by design: a stale store degrades to `pending`, which is bad but
    honest — losing the whole morning brief to a provider hiccup is worse. A
    non-zero exit means the provider reported an actionable bar disagreement;
    daily-bars keeps the settled store immutable and reports small rounding/wick
    differences as information rather than asking for a needless repair.
    """
    cmd = clawock_argv('daily-bars')
    try:
        r = subprocess.run(cmd, cwd=WS, capture_output=True, text=True, timeout=300)
    except Exception as e:
        return {'ok': False, 'error': f'{type(e).__name__}: {e}'}
    out = (r.stdout or '') + (r.stderr or '')
    res = {'ok': r.returncode == 0, 'returncode': r.returncode}
    m = re.search(r'(\d+) bars added, (\d+) revised', out)
    if m:
        res['added'], res['revised'] = int(m.group(1)), int(m.group(2))
    if r.returncode != 0:
        res['conflicts'] = [ln.strip() for ln in out.splitlines()
                            if ' vs fetched ' in ln or 'insane OHLC' in ln][:10]
    res['stale'] = bars_staleness()
    return res


def _last_closed_session(market):
    """The newest date `market` actually traded and has since closed (17:00 local).

    Walks back through trading_calendar rather than subtracting a day: a missing bar
    is not a closed market. Conflating the two is what once deleted 10 live US rows,
    and on any Monday a naive "yesterday" would report the whole weekend as missing.
    """
    d = datetime.now(ZoneInfo(trading_calendar.MARKET_TZ[market]))
    cur = d.date() if d.hour >= 17 else d.date() - timedelta(days=1)
    for _ in range(14):  # a two-week hole is a broken store, not a holiday
        if trading_calendar.is_trading_day(market, cur):
            return cur
        cur -= timedelta(days=1)
    return None


def bars_staleness():
    """Per-leg gap between the newest stored bar and the last session that closed.

    Reported per leg, never as one number: HK and US close on different days, so a
    shared cutoff would flag one of them as stale every single morning. This is the
    check that would have caught the store going a month without a writer — the
    fetch reporting "+0 bars" looks identical to "nothing to do".

    Two levels, because they mean different things and only one is an alarm:

    * leg — the leg's newest bar vs its calendar. The whole leg falling behind means
      the writer is dead or the provider is blocked. That is the regression guard.
    * `laggards` — tickers behind their own leg, reported but never raised. A thin
      name legitimately prints no bar on a day it never traded (a freshly listed line
      may have only one bar), so flagging those would cry wolf every morning until nobody reads
      the warnings. A real per-ticker outage shows up as a laggard that keeps
      growing, which is a question for a human, not an exit code.
    """
    bars_dir = book_bars_dir(WS)
    out = {}
    for leg, market in (('HK', 'hk'), ('US', 'us')):
        per_ticker = {}
        for p in bars_dir.glob('*.json'):
            try:
                doc = json.loads(p.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            if (doc.get('leg') or '') != leg or not doc.get('bars'):
                continue
            per_ticker[doc.get('ticker') or p.stem] = max(doc['bars'])
        if not per_ticker:
            continue
        newest = max(per_ticker.values())
        expected = _last_closed_session(market)
        missing = []
        # Past the holiday table's horizon `is_trading_day` has no data and answers
        # True for everything, so it would file 2027-01-01 as a missing session every
        # January until someone extends the table. Unlike `closed_reason` it does not
        # fail open. The table is extended each December by convention; until then the
        # honest report is "the calendar expired", not an invented list of holes.
        expired = bool(expected and expected.year > trading_calendar.LATEST_YEAR)
        if expected and not expired:
            cur = date.fromisoformat(newest) + timedelta(days=1)
            while cur <= expected:
                if trading_calendar.is_trading_day(market, cur):
                    missing.append(cur.isoformat())
                cur += timedelta(days=1)
        out[leg] = {'newest_bar': newest,
                    'last_closed_session': expected.isoformat() if expected else None,
                    'missing_sessions': missing,
                    'calendar_expired': expired,
                    'laggards': {t: d for t, d in sorted(per_ticker.items()) if d < newest}}
    return out


def _recent_price_moves(tickers, lookback_sessions=5):
    """Per-ticker price move over the last N closed sessions — fuels the
    'is this news already priced in?' judgement (2026-05-30). A bull market
    prices good news fast: if the stock already ran on a catalyst, acting on
    that headline is chasing. Returns {ticker: {'px_pct': float, 'n_sessions': int}}.

    Source discipline (2026-08 audit, #963): this used to string together
    `current_price` from the last few memory/snapshots/*.json files, but that
    field carries fetch vintage, not session identity — across 15 snapshots,
    00100's current_price was the previous close 7 times, that day's close 3,
    an intraday print 5 (see market_data/bars.py header). A priced-in signal
    built from it can read "already ran" or "hasn't moved" purely as an
    artefact of when each cron happened to fetch. The move now reads closes
    from the canonical bar store: session-dated, raw, completed sessions only,
    and [9] refreshes it earlier in this same preflight. A ticker the store
    does not cover gets no move at all — SKILL.md already defines a null
    recent_move as 无快照 — never a snapshot-vintage substitute."""
    want = set(tickers)
    if not want:
        return {}
    out = {}
    for tk in sorted(want):
        try:
            doc = json.loads((book_bars_dir(WS) / f'{tk}.json').read_text())
            closes = [bar.get('close') for _, bar in sorted((doc.get('bars') or {}).items())]
        except (OSError, json.JSONDecodeError, ValueError):
            continue
        closes = [c for c in closes if isinstance(c, (int, float)) and c]
        window = closes[-(lookback_sessions + 1):]
        if len(window) < 2 or not window[0]:
            continue
        out[tk] = {'px_pct': round((window[-1] / window[0] - 1) * 100, 1),
                   'n_sessions': len(window) - 1}
    return out


def load_em_news(issues):
    """Read em_news.json (Eastmoney Chinese-language info layer) → LLM-friendly subset.

    Widens the brief's information inputs where clawock is thinnest: HK-holding
    Chinese news + market 7x24 快讯. Catalyst-grade (dated, company-specific), so
    it feeds the catalyst-gate. Stale/missing → {} (warn-only, never blocks).
    The read, the staleness rule and the trim are the `scans` service's."""
    answer = live_plugins.service('scans').em_news(WS)
    status, detail = answer['status'], answer['detail']
    if status == 'missing':
        issues.append('em_news.json 缺失 — clawock em-news 未跑(中文消息源)')
    elif status == 'stale':
        # Same gate as macro / sentiment / influencer (#2081): a sidecar the
        # fetch did not refresh must not reach the model as today's news.
        # Omitted, not an issue — see the macro note in the sentiment loader.
        print(f"   ⚠ em_news stale/unknown ({_age_str(answer['age_hours'])}) "
              f'— omitting from brief (non-fatal)')
    elif status == 'unreadable':
        issues.append(f"em_news.json 解析失败: {detail['message']}")
    elif answer['reading'].get('degraded'):
        # Which sources did not answer — for the model to say the layer is
        # thin today, not a preflight issue (same doctrine as live sources).
        print(f"   ⚠ em_news: {len(answer['reading']['degraded'])} 个中文消息源未取到")
    return answer['reading']


def _age_str(age):
    return f'{age:.0f}h' if age is not None else 'unknown-age (no generated_at)'


def load_macro_and_sentiment(today, issues):
    """Read GH-Action-produced macro.json + sentiment.json; trim to LLM-friendly subset.

    Files are written daily by sentiment-scan.yml / macro-scan.yml. Stale (past the configured cutoff)
    or missing files emit a non-fatal warn — brief still runs, just without these
    sections.

    Returns: (macro_trim, sentiment_trim) — either may be {} on miss.
    """

    answer = live_plugins.service('scans').macro(WS)
    status, detail, macro_trim = answer['status'], answer['detail'], answer['reading']
    if status == 'missing':
        print('   ⚠ macro.json missing — sentiment-scan never ran')
        issues.append('macro snapshot missing')
    elif status == 'stale':
        # OMIT stale/unknown-age data — do NOT feed it as fresh, and do NOT
        # append to `issues` (main() returns exit 1 on any issue, which
        # under the fallback workflow's pipefail would hard-fail the entire
        # brief — a worse outage than a missing macro section). The brief
        # runs without macro; downstream postflight sees no macro context.
        behind = detail.get('sessions_behind') or {}
        if behind:
            lag = ', '.join(f"{market} {row['session']} < {row['expected']}"
                            for market, row in sorted(behind.items()))
            print(f"   ⚠ macro behind the latest completed session ({lag}; "
                  f"{_age_str(answer['age_hours'])} old) — omitting from brief (non-fatal)")
        else:
            print(f"   ⚠ macro stale/unknown ({_age_str(answer['age_hours'])}, cutoff "
                  f"{detail['stale_after_hours']:g}h) — omitting from brief (non-fatal)")
    elif status == 'unreadable':
        print(f"   ⚠ macro load failed: {detail['message']}")
        issues.append(f"macro load exception: {detail['error']}")
    else:
        fg = macro_trim['fear_greed'] or {}
        print(f'   macro: VIX {(macro_trim["vix"] or {}).get("price","?")}, '
              f'F&G {fg.get("score","?")} ({fg.get("rating","?")}), '
              f'fed_press {len(macro_trim["fed_press"])}')

    sentiment_trim = _sentiment_reading(issues)

    return macro_trim, sentiment_trim


def _strategy_scores(portfolio):
    """What each lab strategy says about the holdings, under its registered parameters.

    Reference for the research bundle, never an issue: a lab that cannot be
    mounted leaves the block saying so and the brief runs without it.
    """
    held = sorted({detail['label'] for detail in bar_signals.universe_details(portfolio=portfolio)}
                  | {member for detail in bar_signals.universe_details(portfolio=portfolio)
                     for member in detail.get('source_holdings') or []})
    try:
        reading = live_plugins.service('strategy_scores').read(WS, held)
    except Exception as exc:  # noqa: BLE001 — the row itself did not mount
        reading = {'status': 'unavailable', 'reason': f'{type(exc).__name__}: {exc}',
                   'live_permission': False, 'strategies': {}}
    if reading['status'] != 'ok':
        print(f"   ⚠ strategy scores unavailable: {reading.get('reason')} — omitted (non-fatal)")
    else:
        print('   strategy scores: ' + ', '.join(
            f"{name} ranks {block['ranked']} names" for name, block in reading['strategies'].items()))
    return reading


def _sentiment_reading(issues):
    """The attention scan through the `sentiment` service, reported as before."""
    answer = live_plugins.service('sentiment').attention(WS, _recent_price_moves)
    status, age, detail = answer['status'], answer['age_hours'], answer['detail']
    if status == 'missing':
        print('   ⚠ sentiment.json missing — sentiment-scan never ran')
        issues.append('sentiment snapshot missing')
    elif status == 'stale':
        # Omit stale/unknown sentiment (non-fatal — see macro note above).
        print(f'   ⚠ sentiment stale/unknown ({_age_str(age)}, cutoff '
              f"{detail['stale_after_hours']:g}h) — omitting from brief (non-fatal)")
    elif status == 'unreadable':
        print(f"   ⚠ sentiment load failed: {detail['message']}")
        issues.append(f"sentiment load exception: {detail['error']}")
    else:
        unanswered = detail['unanswered']
        print(f"   sentiment: {detail['with_signal']}/{detail['scanned']} tickers "
              f'have news or attention signals'
              + (f'; reddit did not answer for {unanswered}' if unanswered else ''))
    return answer['reading']


def load_influencer_feed(issues):
    """Read GH-Action-produced influencer_feed.json (Trump/Musk/ARK/人物雷达).

    Written by influencer-scan.yml before the brief. Stale (past the configured cutoff)/missing → warn,
    brief still runs without the 名人异动 section. A failed relevance filter
    returns just its status and age so the brief can explain the missing reading.
    The read, the staleness rule and the trim are the `sentiment` service's.
    """
    answer = live_plugins.service('sentiment').statements(WS)
    status, detail = answer['status'], answer['detail']
    if status == 'missing':
        print('   ⚠ influencer_feed.json missing — influencer-scan never ran')
        issues.append('influencer feed missing')
    elif status == 'stale':
        # Omit stale/unknown influencer feed (non-fatal — see macro note above);
        # brief runs without the 名人异动 section rather than on stale statements.
        print(f"   ⚠ influencer feed stale/unknown ({_age_str(answer['age_hours'])}) "
              f'— omitting from brief (non-fatal)')
    elif status == 'unreadable':
        print(f"   ⚠ influencer feed load failed: {detail['message']}")
        issues.append(f"influencer load exception: {detail['error']}")
        if detail.get('llm_filter_status') == 'failed':
            return {'llm_filter_status': 'failed', 'age_hours': answer['age_hours']}
    else:
        c = answer['reading']['counts']
        print(f'   influencer: {c.get("held_hits",0)} held-hits, '
              f'{c.get("new_ideas",0)} new-ideas, {c.get("sector_hits",0)} sector')
    return answer['reading']


def analyze_us():
    # [1] Refresh prices
    issues = []
    print('\n[1/14] Refresh US prices')
    us_out, us_ok = _run_clawock('analyze-us', ['--no-news'])
    if not us_ok:
        issues.append(f'US refresh failed: {us_out[-200:]}')
        print(f'   ⚠️  {issues[-1]}')
    else:
        print('   ✓ done')
    return None, issues


def analyze_hk():
    issues = []
    print('[2/14] Refresh HK prices')
    hk_out, hk_ok = _run_clawock('analyze-hk', ['--no-news'])
    if not hk_ok:
        issues.append(f'HK refresh failed: {hk_out[-200:]}')
        print(f'   ⚠️  {issues[-1]}')
    else:
        print('   ✓ done')
    return None, issues


def fx_rate():
    # [3] FX
    issues = []
    print('[3/14] FX rate')
    fx = fetch_fx_rate()
    if 'error' in fx:
        issues.append(f'FX fallback used: {fx["source"]}: {fx["error"][-200:]}')
    elif fx.get('fallback_used') or fx.get('warning'):
        issues.append(f'FX fallback used: {fx["source"]}: {fx.get("warning") or "secondary provider"}')
    print(f'   USDHKD = {fx["rate"]}  ({fx["source"]})')
    return fx, issues


def _node_filings(portfolio):
    # [6] SEC EDGAR
    issues = []
    print('[6/14] SEC EDGAR US singles')
    us_fund = collect_us_fundamentals(portfolio)
    for t, data in us_fund.items():
        if 'error' in data:
            print(f'   ⚠️  {t}: {data["error"][:80]}')
            issues.append(f'SEC EDGAR {t} failed')
        else:
            kf = data.get('key_financials', {})
            print(f'   ✓ {t}: {len(kf)} concepts')
    return us_fund, issues


def peer_scan_node(portfolio):
    # [8] Peer scan — for each active holding, fetch peer prices + flag divergence
    issues = []
    print('[8/14] Peer scan')
    peer_scan = collect_peer_scan(portfolio)
    print(f'   {len(peer_scan)} holdings with peer data; {sum(1 for h in peer_scan.values() if h.get("divergence_signal"))} divergence signals')
    return peer_scan, issues


def daily_bars_node():
    # [9] Canonical bars — must precede [10]: settling only reads this store.
    issues = []
    print('[9/14] Refresh canonical daily bars')
    bars = refresh_daily_bars()
    if not bars.get('ok'):
        if bars.get('conflicts'):
            # Stored bars the ledger already settled against now disagree with the
            # provider. Never auto-applied — see `clawock daily-bars --repair`.
            print(f'   ⚠ {len(bars["conflicts"])} provider conflicts, nothing overwritten:')
            for c in bars['conflicts'][:5]:
                print(f'     {c}')
            issues.append(f'{len(bars["conflicts"])} bar conflicts need --repair')
        else:
            print(f'   ⚠ bar refresh failed: {bars.get("error", "")[:150]}')
            issues.append('daily bar refresh failed')
    else:
        print(f'   +{bars.get("added", 0)} bars, {bars.get("revised", 0)} revised')
    for leg, st in (bars.get('stale') or {}).items():
        miss = st.get('missing_sessions') or []
        if st.get('calendar_expired'):
            # Actionable and specific: the check is blind, rather than quietly
            # inventing a holiday-shaped hole every January.
            print(f'   ⚠ {leg}: trading calendar table ends at '
                  f'{trading_calendar.LATEST_YEAR}; freshness unverifiable')
            issues.append(f'trading_calendar table expired past '
                          f'{trading_calendar.LATEST_YEAR} — extend it; {leg} bar '
                          f'freshness cannot be checked')
        elif miss:
            # "+0 bars" and "the store has no writer" print identically; only the
            # calendar tells them apart, so an unfetched session is an issue here.
            print(f'   ⚠ {leg}: newest bar {st["newest_bar"]}, last close '
                  f'{st["last_closed_session"]} — {len(miss)} session(s) missing: {miss}')
            issues.append(f'{leg} bars missing {len(miss)} session(s); '
                          f'those decisions cannot settle')
        else:
            print(f'   ✓ {leg}: current through {st["newest_bar"]}')
        if st.get('laggards'):
            # Informational: thin names skip sessions legitimately. See bars_staleness.
            print(f'     {leg} behind leg: '
                  + ', '.join(f'{t}@{d}' for t, d in st['laggards'].items()))
    return None, issues


def portfolio_risk_node():
    # Risk metrics share the successful-refresh gate with the leverage dial.
    risk = {}
    print('[11/14] Risk metrics')
    try:
        risk = refresh_json('portfolio-risk', sidecar_dir(WS) / 'risk.json',
                            timeout=180, cwd=WS)
        alerts = risk.get('alerts', [])
        print(f'   US β={risk.get("us",{}).get("beta_spx","?")}, combined vol={risk.get("combined",{}).get("vol_30d_annualized","?")}, alerts={len(alerts)}')
        for alert in alerts[:5]:
            print(f'   ⚠ {alert["type"]:18s} ({alert["severity"]:6s}) {alert["detail"][:80]}')
        record_checkpoint(WS, 'portfolio-risk')
    except Exception as e:
        record_checkpoint(WS, 'portfolio-risk', error=e)
        risk = {}
        print(f'   ⚠ risk metrics failed: {e}')
    return risk, []


def regime_node():
    # [10b] Leverage dial — HSTECH 200DMA trend + 20d vol → leveraged-ETF cap multiplier
    issues = []
    lev_regime = None
    try:
        lev_regime = refresh_json('regime', sidecar_dir(WS) / 'lev_regime.json',
                                  timeout=60, cwd=WS)
        expected = trading_calendar.latest_completed_session('hk')
        if expected is None or lev_regime.get('as_of') != expected.isoformat():
            lev_regime = None
            raise ValueError('regime is not from the latest completed HK session')
        print(f'   🧭 lev_regime: {lev_regime.get("tier")} (×{lev_regime.get("lev_cap_mult")}) — {lev_regime.get("label","")}')
        record_checkpoint(WS, 'regime')
    except Exception as e:
        record_checkpoint(WS, 'regime', error=e)
        lev_regime = None
        print(f'   ⚠ lev_regime compute failed: {e}')
    return lev_regime, issues


def quant_node():
    # [10b2] 量化因子层 — 趋势/动量/RSI/z-score/ATR吊灯止损/vol-target（纯算术，
    # LLM 技术面判断只准引用此表）。merge-not-overwrite，单只抓空保留旧值。
    issues = []
    quant_signals = {}
    try:
        quant_signals = refresh_json('quant', sidecar_dir(WS) / 'quant_signals.json',
                                     timeout=120, cwd=WS)
        tags = {k: v.get('tag') for k, v in (quant_signals.get('rows') or {}).items()
                if v.get('status') in (None, 'fresh')}
        nonfresh = [k for k, v in (quant_signals.get('rows') or {}).items()
                    if v.get('status') not in (None, 'fresh')]
        print(f'   📊 quant_signals: {len(tags)} fresh symbols'
              f' / {len(nonfresh)} unavailable — '
              + '; '.join(f'{k}:{v}' for k, v in list(tags.items())[:4]) + ' …')
        record_checkpoint(WS, 'quant')
    except Exception as e:
        record_checkpoint(WS, 'quant', error=e)
        # Optional data: omit on failure rather than consuming yesterday's fresh
        # rows. Like stale macro, this must not enter issues (fatal to the brief).
        quant_signals = {}
        detail = (e.stderr or '').strip()[-500:] if isinstance(e, subprocess.CalledProcessError) else str(e)
        print(f'   ⚠ quant_signals compute failed: {detail or str(e)} — omitting from brief (non-fatal)')
    return quant_signals, issues


def quant_review_node():
    # [10b3] 因子 edge 自检 — 历史留痕 vs forward return 对账（自迭代：MIN_N=20
    # 样本闸 + 聚类 CI 越线才解锁，#934 与 t0_setup_review 同纪律；反向只展示
    # 不入决策）。纯本地文件运算。
    issues = []
    quant_review = {}
    try:
        quant_review = refresh_json('quant-review', sidecar_dir(WS) / 'quant_signal_review.json',
                                    timeout=60, cwd=WS)
        print(f'   📐 factor edge: {quant_review.get("summary", "")[:80]}')
        record_checkpoint(WS, 'quant-review')
    except Exception as e:
        record_checkpoint(WS, 'quant-review', error=e)
        quant_review = {}
        print(f'   ⚠ quant_signal_review failed: {e}')
    return quant_review, issues


def cross_factor_node(portfolio):
    # [10b3b] Cross-sectional factor research — curated peers + 1x underlyings,
    # sector-neutral ranks and strictly prospective activation. The full artifact
    # stays on disk; context gets a compact view to avoid spending brief tokens on
    # 38 complete research rows. `usable_for_decisions=false` is a hard boundary.
    issues = []
    cross_sectional_factor = {}
    cross_sectional_factor_ctx = {}
    try:
        cross_sectional_factor = refresh_json('cross-factor', sidecar_dir(WS) / 'cross_sectional_factor.json',
                                              timeout=240, cwd=WS)
        activation = cross_sectional_factor.get('activation') or {}
        rankings = cross_sectional_factor.get('live_rankings') or {}
        held = {
            h.get('ticker')
            for book in portfolio.get('portfolios', {}).values()
            for h in book.get('holdings', [])
            if (_share_number(h.get('shares', 0)) or 0) > 0
        }
        signal_names = {
            str((get_instrument(ticker) or {}).get('signal_symbol') or '')
            for ticker in held
        }
        held_rows = {
            ticker: row for ticker, row in rankings.items()
            if ticker in held or ticker in signal_names
        }
        leaders = sorted(
            rankings.items(),
            key=lambda item: item[1].get('composite_score') or -999,
            reverse=True,
        )[:8]
        cross_sectional_factor_ctx = {
            'as_of': cross_sectional_factor.get('as_of'),
            'activation': activation,
            'validation': cross_sectional_factor.get('validation'),
            'held_rankings': held_rows,
            'sector_leaders': dict(leaders),
            'leveraged_proxy_decay': cross_sectional_factor.get(
                'leveraged_proxy_decay'
            ),
        }
        print(
            f'   🧪 cross-sectional: active={activation.get("active", False)}, '
            f'blockers={",".join(activation.get("blockers") or [])}'
        )
        universe = cross_sectional_factor.get('universe') or {}
        failed = universe.get('failed')
        error = None
        if failed and not universe.get('priced_symbols'):
            error = RuntimeError(f'no prices available; {len(failed)} symbol fetches failed')
        record_checkpoint(WS, 'cross-factor', error=error)
    except Exception as e:
        record_checkpoint(WS, 'cross-factor', error=e)
        cross_sectional_factor_ctx = {}
        print(f'   ⚠ cross-sectional factor failed: {e}')
    return cross_sectional_factor_ctx, issues


def evidence_node():
    # 验证台账：读上面刚刷新的产物重新生成，保证「测了什么、什么没通过」不落后于事实。
    # 产物是 assets/data/evidence.json（看板 Reflect 读它），markdown 页同源保留。
    issues = []
    try:
        result = subprocess.run(clawock_argv('evidence'),
                                capture_output=True, text=True, timeout=60, check=False)
        if result.returncode:
            detail = f'evidence exit {result.returncode}: {result.stderr[-600:]}'
            print(f'   ⚠ {detail}')
            workflow_outcomes.note_degradation(None, 'evidence_unavailable', detail)
    except Exception as e:
        detail = f'evidence page rebuild failed: {e}'
        print(f'   ⚠ {detail}')
        workflow_outcomes.note_degradation(None, 'evidence_unavailable', detail)
    # Optional research evidence is visible as degraded, never a daily delivery blocker.
    return None, issues


def peer_residual_node(portfolio):
    # [10b3c] Curated peer residual/leadership research. HK taxonomy is explicitly
    # manual-only; leveraged products are folded to 1x before basket construction.
    # As with the broader cross-sectional layer, inactive rules are display-only.
    issues = []
    peer_residual_ctx = {}
    try:
        peer_residual = refresh_json('peer-residual', sidecar_dir(WS) / 'peer_residual.json',
                                     timeout=180, cwd=WS)
        peer_live = peer_residual.get('live') or {}
        held = {
            h.get('ticker')
            for book in portfolio.get('portfolios', {}).values()
            for h in book.get('holdings', [])
            if (_share_number(h.get('shares', 0)) or 0) > 0
        }
        signal_names = {
            str((get_instrument(ticker) or {}).get('signal_symbol') or '')
            for ticker in held
        }
        peer_residual_ctx = {
            'as_of': peer_residual.get('as_of'),
            'taxonomy': peer_residual.get('taxonomy'),
            'calibration': peer_residual.get('calibration'),
            'rule_activation': peer_residual.get('rule_activation'),
            'held': {
                ticker: row for ticker, row in peer_live.items()
                if ticker in held or ticker in signal_names
            },
        }
        active_peer_rules = [
            rule for rule, state in
            (peer_residual.get('rule_activation') or {}).items()
            if state.get('active')
        ]
        print(
            f'   🧭 peer residual: active_rules='
            f'{",".join(active_peer_rules) or "none"}, HK_auto=false'
        )
        record_checkpoint(WS, 'peer-residual')
    except Exception as e:
        record_checkpoint(WS, 'peer-residual', error=e)
        peer_residual_ctx = {}
        print(f'   ⚠ peer residual engine failed: {e}')
    return peer_residual_ctx, issues


def t0_node():
    # [10b4] T+0 牌面评级 — 零额外请求（从已抓字段 + quant ATR 推导），追高检测。
    # 紧跟 quant_signals 之后跑（依赖其 ATR 刷新）。
    issues = []
    t0_setups = {}
    try:
        t0_setups = refresh_json('t0', sidecar_dir(WS) / 't0_setups.json',
                                 timeout=60, cwd=WS)
        chase = [k for k, v in (t0_setups.get('rows') or {}).items() if v.get('grade') == '🔴']
        print(f'   🎯 T+0 牌面: {len(t0_setups.get("rows", {}))} 票'
              + (f' — 🔴 追高: {", ".join(chase)}' if chase else ''))
        record_checkpoint(WS, 't0')
    except Exception as e:
        record_checkpoint(WS, 't0', error=e)
        t0_setups = {}
        print(f'   ⚠ t0_setups compute failed: {e}')
    return t0_setups, issues


def t0_review_node():
    # [10b4b] T+0 牌面 edge 自检 — 牌面评级对账 T+1 forward return（数据背书）。
    # 零网络：结算用历史留痕的 close，绝不每分钟抓价。
    issues = []
    t0_review = {}
    try:
        t0_review = refresh_json('t0-review', sidecar_dir(WS) / 't0_setup_review.json',
                                 timeout=60, cwd=WS)
        print(f'   🎯 T+0 牌面背书: {t0_review.get("summary", "")[:80]}')
        record_checkpoint(WS, 't0-review')
    except Exception as e:
        record_checkpoint(WS, 't0-review', error=e)
        t0_review = {}
        print(f'   ⚠ t0_setup_review failed: {e}')
    return t0_review, issues


def em_news_node():
    # [10b6] 中文消息源 — Eastmoney HK 持仓新闻 + 7x24 快讯（信息广度，喂 catalyst-gate）。
    # 借鉴 UZI-Skill 的数据源广度；信息收集是 LLM 强项 + kcn token 充足。失败 fail-soft。
    issues = []
    try:
        subprocess.run(clawock_argv('em-news'), cwd=WS,
                       capture_output=True, text=True, timeout=60, check=False)
    except Exception as e:
        print(f'   ⚠ clawock em-news failed: {e}')
    return None, issues


#: Live sources the brief reads — the same harness-neutral module the intraday
#: slot calls (`clawock.evidence.live_sources`; docs/architecture/harness.md
#: § Live information sources). The two 7×24 feeds are left out: em-news
#: (WAVE1, this run) already writes Eastmoney's 7×24 into em_news.json, and a
#: market flash scroll is what an open session needs, not a pre-open read.
BRIEF_LIVE_SOURCES = ('hkexnews', 'sec_fulltext', 'google_news', 'yahoo_rss', 'deepseek_search')


def _live_story_keys(row):
    """Comparable `(url, normalized_title)` keys for one live news row."""
    if not isinstance(row, dict):
        return '', ''
    url = str(row.get('url') or '').strip()
    title = live_sources._title_key(
        row.get('title') or row.get('headline') or row.get('cite') or ''
    )
    return url, title


def _live_story_matches(keys_a, keys_b):
    url_a, title_a = keys_a
    url_b, title_b = keys_b
    return bool((url_a and url_a == url_b) or (title_a and title_a == title_b))


def _escape_pointer_segment(segment):
    return str(segment).replace('~', '~0').replace('/', '~1')


def converge_inherited_live_information(live_information, *, covered_tickers=None):
    """Deduplicate inherited live news when a parent or sibling is in the report.

    Preserves full provenance:
    - When `inherited_from` is in `covered_tickers` and carries the same story,
      the parent row records `affected_tickers` and the child row converges to a
      lightweight reference stub without repeating title/URL/cite.
    - When `inherited_from` is NOT in `covered_tickers`, one canonical covered
      child keeps the full inherited row (with `inherited_from` and
      `affected_tickers`) so the unique source is never lost; additional covered
      siblings converge to that canonical row, and redundant unheld-parent copies
      are pruned with explicit provenance in `inheritance_map`.
    """
    projected = {}
    for market, answer in (live_information or {}).items():
        if not isinstance(answer, dict):
            continue
        item = {}
        for key in ('as_of', 'sources', 'degraded', 'summary'):
            if key in answer:
                item[key] = copy.deepcopy(answer[key])
        projected[market] = item

    if covered_tickers is None:
        covered = {
            str(ticker)
            for answer in projected.values()
            for ticker in (answer.get('summary') or {})
        }
    else:
        covered = {str(ticker) for ticker in covered_tickers if ticker}

    # Pass 1: index direct (non-inherited) rows of covered tickers across markets.
    covered_direct = {}
    for market in sorted(projected):
        summary = projected[market].get('summary')
        if not isinstance(summary, dict):
            continue
        for ticker in sorted(summary):
            if ticker not in covered:
                continue
            rows = summary.get(ticker) or []
            if not isinstance(rows, list):
                continue
            for idx, row in enumerate(rows):
                if not isinstance(row, dict) or row.get('deduped') or row.get('inherited_from'):
                    continue
                keys = _live_story_keys(row)
                if keys != ('', ''):
                    covered_direct.setdefault(ticker, []).append((market, ticker, idx, keys))

    # Pass 2: converge covered children onto covered parents or canonical covered siblings.
    sibling_carriers = {}
    affected_by_canonical = {}
    inheritance_map = {}

    covered_entries = [
        (market, ticker)
        for market in sorted(projected)
        for ticker in sorted((projected[market].get('summary') or {}))
        if ticker in covered
    ]
    covered_entries.sort(key=lambda item: (bool(is_leveraged(item[1])), item[1], item[0]))

    def _record_affected(target_key, child_ticker):
        c_ticker = target_key[1]
        tickers = affected_by_canonical.setdefault(target_key, [c_ticker])
        if child_ticker not in tickers:
            tickers.append(child_ticker)

    def _record_child_map(market, child_ticker, parent, parent_in_report,
                          child_idx, target_market, target_ticker, target_idx):
        m_map = inheritance_map.setdefault(market, {})
        entry = m_map.setdefault(child_ticker, {
            'inherited_from': parent,
            'canonical_ticker': target_ticker,
            'parent_in_report': parent_in_report,
            'converged_count': 0,
            'items': [],
        })
        if target_market != market:
            entry['canonical_market'] = target_market
        pointer = (
            f'/ctx/live_information/{_escape_pointer_segment(target_market)}'
            f'/summary/{_escape_pointer_segment(target_ticker)}/{target_idx}'
        )
        entry['items'].append({
            'child_index': child_idx,
            'canonical_ticker': target_ticker,
            'canonical_index': target_idx,
            'canonical_pointer': pointer,
            **({'canonical_market': target_market} if target_market != market else {}),
        })
        entry['converged_count'] = len(entry['items'])

    for market, ticker in covered_entries:
        summary = projected[market].get('summary') or {}
        rows = summary.get(ticker)
        if not isinstance(rows, list):
            continue
        new_rows = []
        for idx, row in enumerate(rows):
            if not isinstance(row, dict) or row.get('deduped') or not row.get('inherited_from'):
                new_rows.append(row)
                continue
            parent = str(row['inherited_from'])
            keys = _live_story_keys(row)
            matched_parent = None
            if parent in covered and keys != ('', ''):
                for candidate in covered_direct.get(parent) or ():
                    if _live_story_matches(keys, candidate[3]):
                        matched_parent = candidate
                        break
            if matched_parent is not None:
                p_market, p_ticker, p_idx, _ = matched_parent
                _record_affected((p_market, p_ticker, p_idx), ticker)
                stub = {
                    'inherited_from': parent,
                    'canonical_ticker': p_ticker,
                    'canonical_index': p_idx,
                    'deduped': True,
                    **({'canonical_market': p_market} if p_market != market else {}),
                }
                new_rows.append(stub)
                _record_child_map(market, ticker, parent, True, idx, p_market, p_ticker, p_idx)
                continue

            matched_sibling = None
            if keys != ('', ''):
                for candidate in sibling_carriers.get(parent) or ():
                    if candidate[1] != ticker and _live_story_matches(keys, candidate[3]):
                        matched_sibling = candidate
                        break
            if matched_sibling is not None:
                c_market, c_ticker, c_idx, _ = matched_sibling
                _record_affected((c_market, c_ticker, c_idx), ticker)
                stub = {
                    'inherited_from': parent,
                    'canonical_ticker': c_ticker,
                    'canonical_index': c_idx,
                    'deduped': True,
                    **({'canonical_market': c_market} if c_market != market else {}),
                }
                new_rows.append(stub)
                _record_child_map(market, ticker, parent, parent in covered,
                                  idx, c_market, c_ticker, c_idx)
                continue

            # Sole or first covered carrier for this inherited story: keep full row.
            new_rows.append(row)
            carrier_idx = len(new_rows) - 1
            if keys != ('', ''):
                sibling_carriers.setdefault(parent, []).append(
                    (market, ticker, carrier_idx, keys)
                )
            affected_by_canonical.setdefault((market, ticker, carrier_idx), [ticker])

        summary[ticker] = new_rows

    # Pass 3: attach `affected_tickers` on canonical rows and prune redundant unheld parents.
    for (c_market, c_ticker, c_idx), affected in affected_by_canonical.items():
        row = projected[c_market]['summary'][c_ticker][c_idx]
        row['affected_tickers'] = list(affected)

    for market in sorted(projected):
        summary = projected[market].get('summary')
        if not isinstance(summary, dict):
            continue
        for u_ticker in list(summary):
            if u_ticker in covered:
                continue
            carriers = sibling_carriers.get(u_ticker) or []
            if not carriers:
                continue
            rows = summary.get(u_ticker)
            if not isinstance(rows, list):
                continue
            kept = []
            pruned = 0
            carried_by = []
            for row in rows:
                keys = _live_story_keys(row)
                match = next(
                    (c for c in carriers if keys != ('', '') and _live_story_matches(keys, c[3])),
                    None,
                )
                if match is not None:
                    pruned += 1
                    c_market, c_ticker, c_idx, _ = match
                    for affected_ticker in affected_by_canonical.get((c_market, c_ticker, c_idx), [c_ticker]):
                        if affected_ticker not in carried_by:
                            carried_by.append(affected_ticker)
                else:
                    kept.append(row)
            if pruned:
                if kept:
                    summary[u_ticker] = kept
                else:
                    summary.pop(u_ticker, None)
                m_map = inheritance_map.setdefault(market, {})
                m_map[u_ticker] = {
                    'role': 'unheld_parent_pruned',
                    'parent_in_report': False,
                    'carried_by': carried_by,
                    'pruned_count': pruned,
                }

    for market, m_map in inheritance_map.items():
        if m_map:
            projected[market]['inheritance_map'] = m_map

    return projected


def _brief_live_projection(live_information, *, covered_tickers=None):
    """Keep only the live facts the decision packet reads from brief context,
    converging duplicated `inherited_from` rows onto in-report parents/siblings."""
    return converge_inherited_live_information(
        live_information, covered_tickers=covered_tickers
    )


def live_sources_node():
    # [10b7] Live news and disclosures since each market's last close: one
    # bounded `clawock live-sources` call for both books. A source that did not
    # answer is carried in `live_information.<market>.degraded` and reaches the
    # model through the packet — it is not a preflight issue, because an issue
    # exits this preflight 1 and the cron reads that as a failed tool. Only the
    # command itself failing is an issue.
    issues = []
    live = {}
    try:
        result = subprocess.run(
            clawock_argv('live-sources', '--market', 'both',
                         '--sources', ','.join(BRIEF_LIVE_SOURCES),
                         '--fresh-since', 'last_close', '--json'),
            cwd=WS, capture_output=True, text=True, timeout=90)
        if result.returncode != 0:
            issues.append('live sources failed')
        else:
            live = json.loads(result.stdout)
            for market, answer in sorted(live.items()):
                for line in answer.get('degraded') or []:
                    print(f'   ⚠ 实时资讯源未取到（{market.upper()}）：{line}')
    except Exception as e:
        print(f'   ⚠ live sources step failed: {e}')
        issues.append(f'live sources exception: {type(e).__name__}')
    return live, issues


def stock_discovery_node():
    # Optional research ideas cannot fail the book/quote preflight. Provider
    # failure remains explicit in the generation-bound packet and rendered card.
    from clawock.market_data.stock_discovery import compact_coverage, unavailable

    try:
        result = subprocess.run(clawock_argv('research-inbox', 'collect'),
                                cwd=WS, capture_output=True, text=True, timeout=90)
        if result.returncode != 0:
            return unavailable('US/HK discovery command failed'), []
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict) or 'status' not in payload:
            raise ValueError('discovery command returned no status')
        return compact_coverage(payload), []
    except Exception as exc:
        return unavailable(f'US/HK discovery failed ({type(exc).__name__})'), []


def catalysts_node():
    # [11] Catalyst calendar — next 14d earnings + FOMC + macro
    issues = []
    catalysts = {}
    try:
        result = subprocess.run(
            clawock_argv('catalysts', '--json'), cwd=WS,
            capture_output=True, text=True, timeout=60)
        cat_out, cat_ok = result.stdout, result.returncode == 0
        if not cat_ok:
            print(f'   ⚠ catalysts fetch failed: {cat_out[-150:]}')
            issues.append('catalysts fetch failed')
        else:
            catalysts = json.loads(cat_out)
            summary = catalysts.get('summary', {})
            print(f'   earnings: {summary.get("earnings_count", 0)}, '
                  f'FOMC: {summary.get("fomc_in_window", 0)}, '
                  f'macro: {summary.get("macro_count", 0)}')
            hi = summary.get('highest_impact_within_7d')
            if hi:
                print(f'   highest impact 7d: {hi}')
            if 'error' in catalysts:
                print(f'   ⚠ partial errors: {list(catalysts["error"].keys())}')
    except Exception as e:
        print(f'   ⚠ catalysts step failed: {e}')
        issues.append(f'catalysts step exception: {type(e).__name__}')
    return catalysts, issues


def news_evidence_node():
    # [11b] News evidence graph — normalize filings/news/calendar nodes, expire
    # repeated summaries and apply deterministic source/novelty/confirmation
    # gates. Only a compact decision envelope enters the LLM context.
    issues = []
    news_evidence_ctx = {}
    try:
        graph_run = subprocess.run(
            clawock_argv('news-evidence'), capture_output=True, text=True,
            timeout=150, check=False,
        )
        graph_out = (graph_run.stdout or '') + (graph_run.stderr or '')
        graph_ok = graph_run.returncode == 0
        graph_path = sidecar_dir(WS) / 'news_evidence_graph.json'
        if not graph_ok:
            print(f'   ⚠ news evidence graph failed: {graph_out[-150:]}')
            issues.append('news evidence graph failed')
        elif graph_path.exists():
            graph = json.loads(graph_path.read_text())
            current_events = [
                event for event in graph.get('events') or []
                if event.get('status') in ('active', 'upcoming')
            ]
            current_events.sort(
                key=lambda event: (
                    bool(event.get('actionable_escalation')),
                    bool(event.get('high_impact')),
                    event.get('source_reliability') or 0,
                    event.get('publication_time', {}).get('iso') or '',
                ),
                reverse=True,
            )
            decision_fields = (
                'event_id', 'ticker', 'reported_ticker', 'event_type',
                'title', 'publication_time', 'event_time', 'source_type', 'primary_source', 'source_url',
                'source_reliability', 'novelty_score', 'novelty_reason',
                'status', 'expires_at', 'impact_direction', 'confirmation',
                'high_impact', 'actionable_escalation',
                'actionable_blockers', 'decision_permission',
            )
            news_evidence_ctx = {
                'as_of': graph.get('as_of'),
                'summary': graph.get('summary'),
                'summary_scope': 'canonical_graph_before_projection_and_budget_trimming',
                # `attach_event_ids` for the same reason `attach_breach_ids`
                # exists next to the guardrail: the model should copy an id,
                # not compose one. Applied to the PROJECTION, not the source —
                # what the model can cite is exactly what it was handed.
                'events': risk_discipline.attach_event_ids([
                    {key: event.get(key) for key in decision_fields}
                    for event in current_events[:40]
                ]),
                'actionable_events': graph.get('actionable_events') or [],
                'information_overlay': graph.get('information_overlay') or {},
                'tavily_resolution_queue': (
                    graph.get('tavily_resolution_queue') or []
                ),
                'policy': graph.get('policy'),
            }
            summary = graph.get('summary') or {}
            print(
                f'   🧾 news evidence: {summary.get("events", 0)} events, '
                f'{summary.get("actionable_escalations", 0)} actionable, '
                f'{summary.get("tavily_resolution_queue", 0)} unresolved'
            )
    except Exception as e:
        print(f'   ⚠ news evidence graph step failed: {e}')
        issues.append(
            f'news evidence graph exception: {type(e).__name__}'
        )
    return news_evidence_ctx, issues


def benchmark_node():
    # Benchmark history (SPY + HSI/HSTECH) for the Equity Curve overlay.
    # Refreshed once per day at brief time; consumed by build_dashboard.
    issues = []
    print('[13/14] Fetch benchmark history')
    try:
        bm_out, bm_ok = _run_clawock('benchmark', timeout=30)
        if not bm_ok:
            print(f'   ⚠ benchmark fetch failed: {bm_out[-150:]}')
            issues.append('benchmark history fetch failed')
        else:
            # Surface a one-line summary
            tail = bm_out.strip().splitlines()[-1] if bm_out.strip() else ''
            print(f'   {tail}')
    except Exception as e:
        print(f'   ⚠ benchmark step failed: {e}')
        issues.append(f'benchmark step exception: {type(e).__name__}')
    return None, issues


NODE_ORDER = [
    # Every spawn node in today's textual execution order (#916). After each
    # wave joins, the parent extends `issues` from the wave's results in this
    # order — so an identical failure set produces a byte-identical
    # context['issues'] (and therefore generation_id) regardless of thread
    # completion order.
    # Order follows actual wave-append sequence (#941 + J-P1-1): news-evidence
    # joined WAVE3 so it never races cross-factor's rewrite of its input file.
    'analyze_us', 'analyze_hk', '_node_filings', 'fx_rate',
    'peer_scan_node', 'daily_bars_node', 'portfolio_risk_node',
    'regime_node', 'quant_node', 'quant_review_node',
    'cross_factor_node', 'evidence_node', 'peer_residual_node',
    't0_node', 't0_review_node', 'em_news_node',
    'catalysts_node', 'benchmark_node', 'news_evidence_node',
    'live_sources_node', 'stock_discovery_node',
]


def _timed(fn):
    """Run one node callable; return (payload, issues, wall_s).

    Timing only — deliberately no try/except here: every node keeps its own
    original except branch and timeout cap verbatim, and a wrapper handler
    would change per-node failure semantics (#916)."""
    started = time.monotonic()
    payload, node_issues = fn()
    return payload, node_issues, time.monotonic() - started


def _wave_max_workers() -> int:
    """Default 2 for the 2C/2GB host (#916); larger CI runners may raise via env."""
    raw = os.environ.get('CLAWOCK_BRIEF_PREFLIGHT_WORKERS', '').strip()
    if raw:
        try:
            return max(1, min(6, int(raw)))
        except ValueError:
            pass
    return 2


def _run_wave(nodes, *, max_workers=None):
    """Run one DAG wave of subprocess nodes concurrently.

    nodes maps a NODE_ORDER name to a zero-arg callable returning
    (payload, issues); returns {name: (payload, issues, wall_s)}. Process
    isolation is unchanged — still one clawock subprocess per node; only the
    scheduling is concurrent, capped at max_workers=2 by default for the
    2C/2GB host (#916) and overrideable on larger runners via
    CLAWOCK_BRIEF_PREFLIGHT_WORKERS.
    """
    workers = _wave_max_workers() if max_workers is None else max_workers
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {pool.submit(_timed, fn): name for name, fn in nodes.items()}
        for future in concurrent.futures.as_completed(pending):
            results[pending[future]] = future.result()
    return results


def _held_tickers(portfolio):
    return {
        str(row.get('ticker'))
        for book in (portfolio.get('portfolios') or {}).values()
        for row in ledger_rows((book or {}).get('holdings') or [])
        if (_share_number(row.get('shares', 0)) or 0) > 0
    }


def proposal_universe(portfolio, *, bars_dir=None, today=None):
    """Unheld names with stored daily bars: `{ticker: {leg, close, session}}`.

    A plan may propose buying a name the book does not hold only if the
    proposal can later be scored, and settlement scores from `memory/bars`. So
    the store is the universe; the packet prices each name at this last close
    (`packet._proposal_universe`). A retired or empty file is skipped, as is
    one that does not parse — a broken bar file must not red the brief.
    """
    directory = Path(bars_dir) if bars_dir else book_bars_dir(WS)
    from clawock.decision.entry import proposal_authorizations
    gates = proposal_authorizations(directory.parent.parent, today=today) if today else {}
    held = _held_tickers(portfolio)
    rows = {}
    for path in sorted(directory.glob('*.json')):
        try:
            doc = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        ticker = str(doc.get('ticker') or path.stem)
        bars = doc.get('bars') if isinstance(doc, dict) else None
        if ticker in held or doc.get('retired') or not isinstance(bars, dict) or not bars:
            continue
        session = max(bars)
        close = (bars[session] or {}).get('close') if isinstance(bars[session], dict) else None
        if isinstance(close, (int, float)) and not isinstance(close, bool) and close > 0:
            rows[ticker] = {'leg': doc.get('leg') or ('HK' if ticker.isdigit() else 'US'),
                            'close': close, 'session': session,
                            **({'entry_gate': gates[ticker]} if ticker in gates else {})}
    return rows


def unheld_quotes(guardrail, portfolio, *, today, universe=(), fetch_hk=None):
    """Price and board lot of each HK name the plan may buy without holding it.

    Two kinds of unheld name can be written into a plan: the target of a
    hard-stop or regime swap (`packet._swap_target_rows`) and a name in the
    proposal universe. A US name is priced from stored closes and trades in
    single shares; an HK one needs its board lot, which only arrives with a
    quote. Fails soft: a name with no quote keeps an unsized row and the
    packet refuses the leg.
    """
    held = _held_tickers(portfolio)
    targets = {
        str((row.get('required_reduction') or {}).get('swap_to') or '')
        for key in ('breaches', 'hard_stop_watch')
        for row in guardrail.get(key) or []
    } | {str(ticker) for ticker in universe}
    codes = sorted(code for code in targets - held - {''} if code.isdigit())
    if not codes:
        return {}
    if fetch_hk is None:
        from clawock.market_data.hk_analysis import fetch_hk_quotes as fetch_hk
    try:
        quotes = fetch_hk(codes) or {}
    except Exception as exc:  # noqa: BLE001 — a missing quote is a refused leg, not a red brief
        print(f'   ⚠ unheld quotes failed: {type(exc).__name__}')
        return {}
    return {
        code: {'price': quote.get('c'), 'lot_size': quote.get('lot_size'),
               'name': quote.get('name') or '', 'as_of': today}
        for code, quote in quotes.items()
        if code in codes and isinstance(quote, dict) and (quote.get('c') or 0) > 0
    }



BRIEF_JOB = '盘前深度简报'


def _record_preflight(shipped, status, **details):
    """File this run's preflight stage, unless today's brief already shipped.

    A preflight re-run after the card went out (an openclaw retry of the whole
    turn, a later manual run) maps to the same daily slot. Its start marker
    once emptied a delivered brief's diagnostics (#2960); its own failure or
    fresh diagnostics replace them just the same, and a warning slot then reads
    as a clean success. The slot's row belongs to the attempt that delivered it
    (see slot_shipped); this run still writes its context and exits as before.
    """
    if shipped:
        print(f"note: today's brief already shipped — preflight {status} not filed "
              f"over the delivered slot", file=sys.stderr)
        return {}
    return workflow_outcomes.record_stage(BRIEF_JOB, 'preflight', status, **details)

def _collect(argv=None):
    # This script took no arguments at all, so `--help` was not "unsupported" —
    # it was ignored, and the full preflight ran: live price fetches, SEC EDGAR,
    # Tavily. A probe meant to cost nothing did a minutes-long real run.
    #
    # CI wraps this call in `|| true`, which reads like the case was handled. It
    # is not: `|| true` catches a non-zero exit, and this never exited non-zero —
    # it hung. On 2026-08-06 that consumed the validate job's entire 10-minute
    # budget and failed a PR that had nothing to do with it.
    #
    # Parsing argv also restores the contract the repo relies on when an agent
    # probes a script: `--help` exits 0 having done nothing, and an unknown flag
    # exits 2 rather than being silently ignored — the latter is what turns
    # "mistyped argument plus valid input" into a successful-looking no-op.
    argparse.ArgumentParser(
        description=(
            "Deterministic data collection for the daily-deep-brief harness. "
            "Takes no arguments; the date comes from TODAY or HKT now()."
        ),
    ).parse_args(argv)

    # Date in HKT (the system's canonical TZ), or honor the TODAY env that the
    # brief-fallback workflow exports — so the context filename here always matches
    # the date the fallback script reads. Naive now() = runner UTC, which mismatched
    # HKT in the 16:00–23:59 UTC window and broke off-schedule fallback runs.
    today = (os.environ.get('TODAY')
             or trading_calendar.hkt_today().isoformat())
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    issues = []
    job_name = BRIEF_JOB
    slot = workflow_outcomes.slot_for_job(job_name)
    shipped = slot_shipped(TMP_DIR, 'brief', date=today)
    _record_preflight(shipped, 'pending', slot=slot)

    # Holiday/weekend gate: the brief covers both markets, so skip ONLY when both
    # HK and US are closed (still runs if either trades). Both are asked about
    # the brief's own HKT day — see `sessions.brief_closed_reasons`.
    hk_closed, us_closed = trading_calendar.brief_closed_reasons()
    if hk_closed and us_closed:
        _record_preflight(
            shipped, 'skipped', slot=slot,
            reason=f'港股{hk_closed}+美股{us_closed}',
        )
        result = {'status': 'market_closed', 'date': today,
                  'reason': f'港股{hk_closed}+美股{us_closed}', 'skip': True}
        (TMP_DIR / f'brief-context-{today}.json').write_text(
            json.dumps(result, ensure_ascii=False, indent=2))
        print(f'=== MARKET CLOSED — 港股{hk_closed} + 美股{us_closed} ({today}) ===')
        print('SKIP：两市均休市，不生成简报、不调用 send/postflight，本回合结束。')
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    print(f'═════ brief_preflight.py | {today} ═════')

    step_timings = {}

    def _join(results):
        """Merge one wave into `issues`/`step_timings`; return {name: payload}.

        Issue strings are appended by the parent AFTER the wave join, in
        NODE_ORDER (= today's textual order), so an identical failure set
        yields a byte-identical context['issues'] — and therefore generation_id
        — regardless of thread completion order (#916)."""
        payloads = {}
        for name in NODE_ORDER:
            if name not in results:
                continue
            payload, node_issues, wall_s = results[name]
            issues.extend(node_issues)
            step_timings[name] = {'ok': not node_issues, 'wall_s': wall_s}
            payloads[name] = payload
        return payloads

    def _run_serial(name, fn):
        """Serial-prefix node: identical accounting to waved nodes."""
        return _join({name: _timed(fn)})[name]

    # [1]+[2] Price refreshes are STRICTLY SERIAL, never parallel: analyze-us
    # then analyze-hk each read-modify-write the SAME portfolio.json
    # (us_analysis.update_us_portfolio writes it; hk_analysis writes the same
    # path), so concurrent execution would lose one side's update (#916 §1.2).
    _run_serial('analyze_us', analyze_us)
    _run_serial('analyze_hk', analyze_hk)
    if issues:
        # Overwrite any earlier successful generation for this date. No partial
        # book may reach snapshots, decision packets or either publisher.
        ctx_path = TMP_DIR / f'brief-context-{today}.json'
        failure = {'status': 'price_refresh_failed', 'date': today, 'issues': issues}
        brief_context.write_run_bundle(failure, ctx_path)
        _record_preflight(
            shipped, 'failed', slot=slot,
            reason='price_refresh_failed', issue_count=len(issues),
            context_path=os.path.relpath(ctx_path, WS), step_timings=step_timings,
        )
        print(json.dumps(failure, ensure_ascii=False, indent=2))
        return 1

    portfolio_path = book_path(WS)
    try:
        raw_portfolio = portfolio_path.read_bytes()
        portfolio = json.loads(raw_portfolio)
        integrity = portfolio_integrity.require_publishable_book(portfolio, workspace=WS)
    except (OSError, ValueError) as exc:
        ctx_path = TMP_DIR / f'brief-context-{today}.json'
        failure = {'status': 'portfolio_integrity_failed', 'date': today, 'issues': [str(exc)]}
        brief_context.write_run_bundle(failure, ctx_path)
        _record_preflight(shipped, 'failed', slot=slot, reason='portfolio_integrity_failed',
                          issue_count=1, context_path=os.path.relpath(ctx_path, WS),
                          step_timings=step_timings)
        print(json.dumps(failure, ensure_ascii=False, indent=2))
        return 1

    # [4] Snapshot
    print('[4/14] Portfolio snapshot')
    snapshot_path  = SNAPSHOT_DIR / f'{today}.json'
    safe_write_bytes(snapshot_path, raw_portfolio)
    print(f'   ✓ {snapshot_path.name}')

    # Roll cold snapshots into _archive/ (#1040): readers look at ≤90 entries,
    # storage was unbounded. Runs HERE and only here — the brief postflight
    # stages the directory-scoped `memory/snapshots/`, which carries both the
    # archived adds and the tracked originals' deletions; the intraday/report
    # postflights stage explicit paths and would strand the moves.
    try:
        rolled = history_store.roll_dated_files(SNAPSHOT_DIR, today=today)
        if rolled:
            print(f'   ✓ archived {len(rolled)} cold snapshot(s)')
    except Exception as exc:  # non-fatal: rolling must never kill the brief
        print(f'   ! snapshot roll skipped: {exc}')

    # [5] Concentration
    print('[5/14] Concentration')
    hk_conc = compute_concentration(portfolio['portfolios']['hk_stocks']['holdings'])
    us_conc = compute_concentration(portfolio['portfolios']['us_stocks']['holdings'])
    lookthrough = compute_lookthrough_exposure(portfolio)
    print(f'   HK: {_concentration_line(hk_conc)}')
    print(f'   US: {_concentration_line(us_conc)}')
    print(f'   Look-through: HK factor HHI={lookthrough["hk"]["factor_hhi"]:.3f}; '
          f'US factor HHI={lookthrough["us"]["factor_hhi"]:.3f}')

    # [7] Retrospective — only the plan lookup happens here. The scoring moved
    # below the settle step (#964): the verdicts are the ledger's now, and the
    # ledger is not settled against today's bars until [10].
    prior_plan = find_prior_plan(today)

    # [6]+[8]-[13] DAG waves (#916 §1.2/§1.3): serial prefix done, now three
    # concurrent waves separated by barriers (default max_workers=2 on host).
    # Wave membership carries every true dependency edge:
    #   WAVE1 — inputs are self-sufficient (filings [single batch process so the
    #           SEC rate limiter stays strictly serial], fx, peers, bars, risk,
    #           quant, em-news, catalysts, live-sources, stock-discovery,
    #           peer-residual); write targets are pairwise disjoint.
    #   barrier
    #   WAVE2 — quant-review/cross-factor/t0 read quant's outputs from WAVE1;
    #           regime reads QQQ/SPY closes from the bar store daily-bars
    #           refreshed in WAVE1 — same-wave, its US leg saw yesterday's or
    #           today's closes depending on thread timing (#1893).
    #   barrier
    #   WAVE3 — t0-review reconciles t0's history jsonl from WAVE2; evidence
    #           rebuilds the page from the quant-review + cross-factor
    #           artifacts finalized at the barrier; benchmark STARTS only after
    #           regime FINISHED at the barrier — regime must read YESTERDAY'S
    #           benchmark.json while the benchmark node rewrites that same
    #           file, so this ordering is a byte-determinism constraint, not a
    #           data dependency (#916 §1.2).
    w1 = _join(_run_wave({
        '_node_filings': lambda: _node_filings(portfolio),
        'fx_rate': fx_rate,
        'peer_scan_node': lambda: peer_scan_node(portfolio),
        'daily_bars_node': daily_bars_node,
        'portfolio_risk_node': portfolio_risk_node,
        'quant_node': quant_node,
        'em_news_node': em_news_node,
        'catalysts_node': catalysts_node,
        'live_sources_node': live_sources_node,
        'stock_discovery_node': stock_discovery_node,
        'peer_residual_node': lambda: peer_residual_node(portfolio),
    }))
    us_fund = w1['_node_filings']
    fx = w1['fx_rate']
    peer_scan = w1['peer_scan_node']
    risk = w1['portfolio_risk_node']
    quant_signals = w1['quant_node']
    catalysts = w1['catalysts_node']
    live_information = w1['live_sources_node']
    peer_residual_ctx = w1['peer_residual_node']

    # Book totals (FX-aware) — moved here from the old [5] block: fx now
    # completes in WAVE1 and rate is its only input (pure arithmetic; nothing
    # between the prefix and this point consumes it).
    rate = fx['rate']
    # A missing leg total is not a zero: defaulting it drops the whole leg out
    # of the book total while every gate still reconciles (#2267).
    hk_pnl_hkd = portfolio['portfolios']['hk_stocks']['total_pnl']
    us_pnl_usd = portfolio['portfolios']['us_stocks']['total_pnl']
    # No rate, no combined total: the legs stay, and postflight's book check
    # refuses a plan whose fx_rate_usdhkd is missing (#3183).
    totals = (pnl_totals(hk_pnl_hkd, us_pnl_usd, rate) if rate is not None
              else {'usd_total_pnl': None, 'hkd_total_pnl': None})
    book = {
        'hk_pnl_hkd':      round(hk_pnl_hkd, 2),
        'us_pnl_usd':      round(us_pnl_usd, 2),
        'usd_base_total':  totals['usd_total_pnl'],
        'hkd_base_total':  totals['hkd_total_pnl'],
        'fx_used':         rate,
    }

    # news-evidence sits in WAVE3, not WAVE2: it reads
    # cross_sectional_factor.json for its confirmation gate (J-P1-1), which
    # cross-factor rewrites atomically in WAVE2 — same-wave scheduling would
    # silently feed yesterday's factors when news-evidence reached its read
    # first. em-news/catalysts inputs were satisfied at the WAVE1 barrier.
    w2 = _join(_run_wave({
        'quant_review_node': quant_review_node,
        'cross_factor_node': lambda: cross_factor_node(portfolio),
        't0_node': t0_node,
        'regime_node': regime_node,
    }))
    quant_review = w2['quant_review_node']
    cross_sectional_factor_ctx = w2['cross_factor_node']
    t0_setups = w2['t0_node']
    lev_regime = w2['regime_node']

    w3 = _join(_run_wave({
        't0_review_node': t0_review_node,
        'evidence_node': evidence_node,
        'news_evidence_node': news_evidence_node,
        'benchmark_node': benchmark_node,
    }))
    t0_review = w3['t0_review_node']
    news_evidence_ctx = w3['news_evidence_node']

    # [10] V2 episode metrics — triggered-only, strategy-aware, cluster-bootstrap.
    # Settle runs only AFTER daily-bars finished at the WAVE1 barrier: settling
    # reads the canonical bar store and never fetches (#916 §1.2).
    print('[10/14] Decision metrics v2')
    decision_metrics = compute_decision_metrics()
    # Brier is never printed bare: alone it reads as "0.295, close enough to 0".
    # It only means something against the constant-forecast baseline it has to beat.
    active_n = ((decision_metrics.get("calibration") or {}).get("active") or {}).get("n")
    print(f'   {decision_metrics.get("settled_episodes", 0)} settled episodes / '
          f'{decision_metrics.get("raw_decisions", 0)} raw decisions; '
          f'active calibration n={active_n if active_n is not None else "unavailable"}; '
          f'active Brier={decision_metrics.get("brier")} vs leave-one-out constant-forecast baseline '
          f'{decision_metrics.get("brier_baseline_loo")} '
          f'({"beats" if decision_metrics.get("brier_beats_baseline") else "LOSES to"} it)')
    hierarchical = decision_metrics.get('hierarchical_calibration') or {}
    prequential = hierarchical.get('after_warmup') or {}
    print(f'   hierarchical prequential: n={prequential.get("n", 0)} '
          f'Brier={prequential.get("calibrated_brier")} vs raw '
          f'{prequential.get("raw_brier")}; '
          f'{hierarchical.get("abstained_predictions", 0)} historical abstentions / '
          f'{hierarchical.get("edge_supported_predictions", 0)} edge-supported')
    active_v2 = decision_metrics.get('active') or {}
    print(f'   active: n={active_v2.get("n_episodes", 0)} '
          f'avg benefit={active_v2.get("avg_benefit_pct")}%, '
          f'cluster CI={active_v2.get("cluster_ci95")}')

    # [7b] Retrospective — deliberately after [10]. It reads the settled ledger
    # (which reads canonical bars) instead of scoring yesterday's plan against
    # the portfolio snapshot, so there is one verdict per decision rather than
    # two contradictory ones in the same context bundle (#964).
    print('[7b/14] Retrospective')
    retro = compute_retrospective(prior_plan, portfolio, decision_v2.load_decisions())
    if retro.get('prior_plan_date'):
        actions = retro['decisions']
        fired = sum(1 for a in actions if a.get('trigger_fired') is True)
        not_fired = sum(1 for a in actions if a.get('trigger_fired') is False)
        ambiguous = sum(1 for a in actions if a.get('trigger_fired') is None)
        print(f'   prior plan: {retro["prior_plan_date"]} (verdicts from the v2 ledger)')
        print(f'   fired: {fired}   not fired: {not_fired}   unsettled/ambiguous: {ambiguous}')
        print(f'   conf cal: 80%+ {retro["confidence_calibration"]["conf_80_100"]}, '
              f'60-79% {retro["confidence_calibration"]["conf_60_79"]}')
    else:
        print('   first run (no prior plan)')

    # [9b] Reflection memory — per held ticker, prior call outcomes (TradingAgents-style)
    reflections = compute_reflections(portfolio)
    if reflections:
        print(f'[9b/11] Reflections: {len(reflections)} held tickers with prior-call history')

    # The same verified book drives the snapshot, packet and output.
    print(f'   Portfolio integrity passed ({integrity["warn_count"]} warnings)')

    # [10c] Risk guardrails — position-sizing / leverage hard caps → trim/cut directives
    guardrail = compute_risk_guardrail(
        portfolio['portfolios']['hk_stocks']['holdings'],
        portfolio['portfolios']['us_stocks']['holdings'],
        hk_conc, us_conc, risk, lev_regime=lev_regime,
        reduce_exempt_strategies=intraday_policy.reduce_exempt_strategies(WS))
    guardrail = risk_discipline.attach_breach_ids(guardrail)
    _append_guardrail_history(today, guardrail, hk_conc, us_conc, risk)
    discipline = {}
    try:
        discipline = risk_discipline.reconcile_guardrail(
            guardrail, portfolio)
    except Exception as e:
        discipline = {'error': f'{type(e).__name__}: {e}', 'records': []}
        issues.append(f'risk discipline reconcile failed: {type(e).__name__}')
    else:
        # The packet reads each row's durable state (`standing`, `adaptive`) off
        # these rows; without this join every one of them arrived empty.
        guardrail = risk_discipline.attach_discipline(guardrail, discipline)
    print(f'   guardrail: {guardrail["breach_count"]} breaches/stops — {guardrail["directive"][:64]}')
    if discipline.get('error'):
        print(f'   🔴 durable risk ledger failed: {discipline["error"]}')
    else:
        print(f'   durable risk ledger: {discipline.get("open_count", 0)} open / '
              f'{discipline.get("overridden_count", 0)} overridden / '
              f'oldest {discipline.get("oldest_open_days", 0)}d / '
              f'may stand {discipline.get("may_stand_count", 0)} / '
              f'must reissue {discipline.get("must_reissue_count", 0)}')
    for b in guardrail['breaches']:
        print(f'   ⛔ {b["type"]:20s} ({b["severity"]:6s}) {b["detail"][:78]}')
    for s in guardrail['hard_stop_watch']:
        print(f'   🛑 {s["detail"][:78]}')

    # [10d] 解套数学 — 纯算术回本表（浮亏持仓回本所需涨幅 / 2x 横盘 decay 成本）
    breakeven = compute_breakeven_math(
        portfolio['portfolios']['hk_stocks']['holdings'],
        portfolio['portfolios']['us_stocks']['holdings'], lev_regime=lev_regime)
    print(f'   breakeven: {len(breakeven["rows"])} 只浮亏持仓入表')

    # [13] Macro + sentiment snapshots — written by GH Action (macro-scan / sentiment-scan).
    # Read-only here; brief LLM consumes the trimmed subset so "▎大盘速读" and
    # "▎社交舆情速读" sections aren't flying blind.
    print('[14/14] Load macro + sentiment + influencer snapshots')
    macro_trim, sentiment_trim = load_macro_and_sentiment(today, issues)
    influencer_trim = load_influencer_feed(issues)
    em_news_trim = load_em_news(issues)
    # [15] Non-held AI watch list (智谱/迅策 等) — 只扫描机会,绝不产生 add 授权 (#556).
    watch_list_ctx = watch_list_scan.collect()

    # Write the complete audit context plus a budgeted, generation-bound model
    # boundary. The full JSON remains available for postflight/audit; the skill
    # reads manifest+core and lazy-loads feature bundles.
    # 黄金历史流水和供故障排查的校验明细由黄金刷新及看板消费。简报只需要模拟状态。
    portfolio_ctx = portfolio
    _g = portfolio.get('gold_dca')
    if isinstance(_g, dict):
        _g_trim = dict(_g)
        if _g.get('nav_history'):
            _g_trim['nav_history_omitted'] = len(_g_trim.pop('nav_history'))
        if isinstance(_g.get('london'), dict):
            _g_trim['london'] = {
                k: v for k, v in _g['london'].items()
                if k not in ('hist_advisory', 'hist_series', 'fx_hist_series')
            }
        portfolio_ctx = {**portfolio, 'gold_dca': _g_trim}

    active_tickers = [
        str(holding.get('ticker'))
        for region in ('hk_stocks', 'us_stocks')
        for holding in portfolio['portfolios'].get(region, {}).get('holdings', [])
        if (_share_number(holding.get('shares', 0)) or 0) > 0
    ]
    thesis_registry_ctx = thesis_registry.registry_summary(
        WS / 'memory' / 'theses', active_tickers
    )
    thesis_docs, _ = thesis_registry.load_registry(WS / 'memory' / 'theses')
    if isinstance(retro.get('decisions'), list):
        retro['decisions'] = thesis_registry.resolve_decision_links(
            retro['decisions'], thesis_docs
        )

    # Research lifecycle work queue: a reported quarter with no primary-source
    # artifact, a management promise past its due date, a position no gate cleared.
    # Read-only — the brief reports these, it does not resolve them.
    # hk_watch costs two Tencent calls a day (HK operating companies only) and is
    # the only advance warning we have that HK results are near — see issue #99.
    research_surface_ctx = research_surface.summarize(
        portfolio=portfolio,
        catalysts=catalysts,
        hk_watch=True,
        hk_results_fetch=_fetch_hk_results_notices,
    )

    open_decisions = decision_plans.open_decisions_context(today=today)
    open_decisions = {**open_decisions, 'forbid_reduce': sorted({
        ticker for market in ('hk', 'us')
        for ticker, policy in intraday_policy.load(WS, market).items()
        if policy.get('forbid_reduce_advice')})}
    universe = proposal_universe(portfolio, today=today)
    opportunity = _opportunity_reads(open_decisions, portfolio)
    track_record = _action_track_record()
    _c = opportunity['counts']
    print(f"   🎯 加仓面: candidate {_c['candidate']} / wait {_c['wait']} / reject {_c['reject']}"
          + (f" — {opportunity['why_no_candidate']}" if opportunity['why_no_candidate'] else ''))

    context = {
        'prose_claims_version': prose_claims.VERSION,
        'generated_at':  datetime.now(trading_calendar.HKT).isoformat(),
        'date':          today,
        'fx':            fx,
        'portfolio_path': str(portfolio_path),
        'snapshot_path': str(snapshot_path),
        'portfolio':     portfolio_ctx,
        'book_totals':   book,
        'concentration': {'hk': hk_conc, 'us': us_conc},
        'lookthrough_exposure': lookthrough,
        'risk_guardrail': guardrail,
        # The ledger keeps each breach's full stance history; the context gets
        # the view (`risk.discipline_view`), so standing longer does not grow it.
        'risk_discipline': risk_discipline.discipline_view(discipline),
        'breakeven_math': breakeven,
        'quant_signals': quant_signals,
        'quant_signal_review': quant_review,
        'cross_sectional_factor': cross_sectional_factor_ctx,
        'peer_residual': peer_residual_ctx,
        't0_setups': t0_setups,
        't0_setup_review': t0_review,
        'integrity': integrity,
        'us_fundamentals': us_fund,
        'retrospective': retro,
        'peer_scan':     peer_scan,
        'stock_discovery': w1['stock_discovery_node'],
        'decision_metrics': decision_metrics,
        'reflections':   reflections,
        'risk_metrics':  risk,
        'catalysts':     catalysts,
        'news_evidence_graph': news_evidence_ctx,
        # The packet reads only summary rows and source health. Raw ticker and
        # request rows can exceed the 96 KiB evidence-bundle budget (#1954).
        'live_information': _brief_live_projection(
            live_information, covered_tickers=active_tickers,
        ),
        'thesis_registry': thesis_registry_ctx,
        'open_decisions': open_decisions,
        'proposal_universe': universe,
        'unheld_quotes': unheld_quotes(guardrail, portfolio, today=today, universe=universe),
        # The add side. Sits next to open_decisions deliberately: the discipline
        # half of the same question has been in this context since the start.
        'opportunity': opportunity,
        # Where each add-side evidence family is in its warm-up. The packet has
        # carried this for a while; the brief never printed it, so a zero add
        # side read as "nothing qualified" when it meant "two of the three
        # families are still collecting their first 24 prospective dates".
        'add_alpha_activation': brief_decision_packet.add_alpha_activation({
            'cross_sectional_factor': cross_sectional_factor_ctx,
            'peer_residual': peer_residual_ctx,
            'news_evidence_graph': news_evidence_ctx,
        }),
        # What each kind of advice has actually been worth. Sits in the context
        # rather than only on the dashboard because the sentence it qualifies
        # ("cut 700 股, confidence 0.92") is printed in the brief.
        'action_track_record': track_record,
        'technical_setup_usage': _technical_setup_usage(),
        'strategy_scores': _strategy_scores(portfolio),
        'preposition_inputs': preposition.measurements(WS, portfolio),
        'preposition_policy': preposition.load_policy(),
        'research_surface': research_surface_ctx,
        'macro':         macro_trim,
        'sentiment':     sentiment_trim,
        'influencer':    influencer_trim,
        'em_news':       em_news_trim,
        'watch_list':    watch_list_ctx,
        'issues':        issues,
    }
    ctx_path = TMP_DIR / f'brief-context-{today}.json'
    # Before the generation id: the packet and the bundles must see the same
    # events, and a news-heavy day must not cost the whole brief (2026-10-23).
    context, dropped_events = brief_context.fit_evidence_bundle(context)
    if dropped_events:
        print(f'   🧾 news evidence: {dropped_events} lowest-ranked events '
              'dropped to fit the evidence bundle budget')
    # #3484: a research/market/calibration bundle past the per-load budget used
    # to stop the whole brief. Drop only whole fields whose facts the packet
    # already carries in actionable form (or that are reference-only), record
    # them in the manifest, and keep every risk-critical field fail-closed.
    bundle_fields, dropped_bundle_fields = brief_context.fit_lazy_bundles(context)
    for name, fields in dropped_bundle_fields.items():
        issues.append(
            f'{name} bundle 超出单次加载预算，已省略 {", ".join(fields)}；'
            '被省略的字段本次不可读取，不得假定 decision packet 含有其完整事实；'
            '涉及该输入的判断须明确说明不可用，不能用其它字段冒充。'
        )
        print(f'   🧾 {name} bundle: omitted {", ".join(fields)} to fit '
              'the per-load budget')
    try:
        generation_id = brief_context.compute_generation_id(context)
        decision_packet = brief_decision_packet.compile_packet(
            context, generation_id=generation_id
        )
        cash_observation = {}
        try:
            cash_observation, lines = dca_ladder.observe(
                decision_packet, portfolio, quant_signals.get("rows") or {},
                left_side.load_policy())
            if lines:
                context["opportunity"]["cash_observation"] = lines
                generation_id = brief_context.compute_generation_id(context)
                decision_packet["_meta"]["generation_id"] = generation_id
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            print(f"左侧试算不可用: {exc}", file=sys.stderr)
        # Read-budget warning is part of this generation: append it before the
        # bundle's deepcopy, so audit/core, data_holes and the ledger's
        # issue_count all carry the same list (#3343).
        read_budget = brief_decision_packet.read_budget_report(decision_packet)
        over_budget = read_budget['over_budget']
        for read in over_budget:
            issues.append(f'decision packet read `{read}` 超出预算，工具会拒读；'
                          '模型只能逐票 decision_packet_query')
        if over_budget:
            # `issues` is context['issues'], so the warning above moved the
            # generation after the packet was compiled. Recompute it now and
            # re-stamp the packet, whose `_meta` is its only generation field;
            # otherwise write_run_bundle rejects the packet as cross-generation
            # (#3402).
            generation_id = brief_context.compute_generation_id(context)
            decision_packet['_meta']['generation_id'] = generation_id
        context, bundle_manifest = brief_context.write_run_bundle(
            context,
            ctx_path,
            tool_artifacts={"decision_packet": decision_packet},
            bundle_fields=bundle_fields,
        )
    except Exception as exc:
        print(f'FATAL: brief context boundary failed: {exc}', file=sys.stderr)
        _record_preflight(
            shipped, 'failed', slot=slot,
            reason='context_budget', detail=str(exc),
        )
        return 2

    # Left side, observe mode: the forward sample a sized form would be judged
    # on (`left_side.record_history`). One row per brief date, zero rows included.
    # A failed write is a warning, never a red brief.
    try:
        left_side.record_history(decision_packet, cash_observation=cash_observation)
    except Exception as exc:  # noqa: BLE001
        print(f'   ⚠ left_side_history not written: {type(exc).__name__}: {exc}'[:200])

    # A read the tool will refuse is known now, not after the model's turn has
    # started (#3109). It stays an issue rather than a failed generation: the
    # off-host fallback inlines the whole packet and can still write the brief.
    print(f'\n═════ preflight done | {len(issues)} issues ═════')
    print(f'context: {ctx_path}')
    print(json.dumps({'context_budget': brief_context.context_budget(bundle_manifest)},
                     ensure_ascii=False))
    print(
        'model context: '
        f'{bundle_manifest["budget"]["always_loaded_bytes"]:,} / '
        f'{bundle_manifest["budget"]["max_always_loaded_bytes"]:,} bytes '
        f'({bundle_manifest["budget"]["actual_reduction_pct"]}% reduction; '
        f'≈{bundle_manifest["budget"]["estimated_tokens"]:,} est. tokens)'
    )
    for section, size in sorted(
            bundle_manifest['source_section_bytes'].items(),
            key=lambda item: item[1], reverse=True):
        print(f'  context bytes {section}: {size:,}')
    for row in read_budget['reads']:
        print(f"  model read {row['read']}: {row['bytes']:,} / {row['budget']:,} bytes "
              f"({row['ratio']:.0%})" + (' ⚠️ near budget' if row['near_budget'] else '')
              + (f" · folded {', '.join(row['folded'])}" if row.get('folded') else ''))
    if issues:
        for i in issues:
            print(f'  ⚠️  {i}')
    _record_preflight(
        shipped,
        'success' if not issues else 'warning',
        slot=slot,
        issue_count=len(issues),
        # Workspace-relative: this ledger is published to the data plane, and
        # an absolute path there names the host's directories to anyone (#2200).
        context_path=os.path.relpath(ctx_path, WS),
        context_generation_id=context['generation_id'],
        model_context_bytes=bundle_manifest['budget']['always_loaded_bytes'],
        # How full each model-facing packet read is (#2816): the same numbers
        # `ops/system_check.py` warns on, kept per slot so growth has a trend.
        packet_read_ratios={row['read'].split(':')[0] if row['read'].count(':') != 2
                            else 'ticker_section': row['ratio']
                            for row in read_budget['reads']},
        step_timings=step_timings,  # additive detail: per-node ok/wall_s (#916 §1.5)
    )
    print(json.dumps({'status': 'warning' if issues else 'ok',
                      'context_id': context['generation_id']}, ensure_ascii=False))
    return 0 if not issues else 1


def main(argv=None):
    # Parse in the caller as well: help and bad flags must never start collection.
    argparse.ArgumentParser(description='Deterministic daily brief preflight.').parse_args(argv)
    today = os.environ.get('TODAY') or trading_calendar.hkt_today().isoformat()
    command = [sys.executable, '-u', '-c',
               'from clawock.harness.brief_preflight import _collect; '
               'raise SystemExit(_collect([]))']
    started = datetime.now(timezone.utc)
    shipped = slot_shipped(TMP_DIR, 'brief', date=today)
    try:
        code = run_bounded(command, timeout=BRIEF_PREFLIGHT_TIMEOUT_SECONDS, cwd=WS,
                           env={**os.environ, 'TODAY': today})
    except subprocess.TimeoutExpired:
        ctx_path = TMP_DIR / f'brief-context-{today}.json'
        failure = {'status': 'preflight_timeout', 'date': today,
                   'issues': [f'brief preflight exceeded {BRIEF_PREFLIGHT_TIMEOUT_SECONDS}s']}
        brief_context.write_run_bundle(failure, ctx_path)
        _record_preflight(
            shipped, 'failed', reason='preflight_timeout',
            context_path=os.path.relpath(ctx_path, WS), issue_count=1)
        print(json.dumps(failure, ensure_ascii=False))
        return 1
    if code:
        # `_collect` records its own outcome, including the failures it knows
        # about. A collector that died (an uncaught exception, a SIGKILL from
        # outside) recorded nothing, and its slot stayed `pending` for good
        # (#2962), so it gets one here unless this run already has an outcome.
        died = (f'signal {signal.Signals(-code).name}'
                if -code in set(signal.Signals) else f'exit {code}')
        _record_preflight(
            shipped, 'failed', reason='preflight_crashed',
            detail=f'collector ended without an outcome ({died})',
            return_code=code, unless_terminal_since=started)
    return code


if __name__ == '__main__':
    sys.exit(main())
