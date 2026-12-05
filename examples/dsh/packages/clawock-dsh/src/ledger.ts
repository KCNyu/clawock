/**
 * Read-only readers over the OpenClaw desk's produced data: the shared
 * decision ledger, the portfolio, and recent daily plans. Pure Node, no
 * Cordis/typert dependencies — unit-testable in isolation.
 *
 * These are the files the OpenClaw runtime produces every day, so whatever
 * OpenClaw writes, this DSH plugin can show.
 */

import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import type {
  Book, DecisionRow, EnrichedTrade, Holding, JsonValue, LedgerResult, PlanRow, PlansResult,
  PortfolioResult, T1VerdictKind, TraceDecision, TraceT1, TracesResult, Trade,
} from './types.ts'

const PLAN_PATTERN = /^(\d{4}-\d{2}-\d{2})-plan\.json$/

function readJson(path: string): JsonValue | null {
  if (!existsSync(path)) return null
  try {
    return JSON.parse(readFileSync(path, 'utf8')) as JsonValue
  } catch {
    return null
  }
}

/**
 * A finite number, or null. `Number('')` is 0 and `Number('abc')` is NaN —
 * both would otherwise render a bogus "+0%" or a red "—" on a fill the desk
 * never priced. Only machine-written numbers (or their numeric-string twins)
 * are accepted; everything else reads as absent.
 */
function num(value: unknown): number | null {
  if (typeof value === 'number') return isFinite(value) ? value : null
  if (typeof value === 'string' && value.trim() !== '') {
    const n = Number(value)
    return isFinite(n) ? n : null
  }
  return null
}

/**
 * Parse the decision ledger (memory/decisions.jsonl) — one JSON object per
 * line. Malformed lines are skipped, never fatal: the desk's own writer
 * round-trips the file and this view must survive any of its states.
 * @param workspace - desk workspace root.
 * @returns Entries in file order and whether an empty result can be trusted.
 */
export function readLedger(workspace: string): LedgerResult {
  const path = join(workspace, 'memory', 'decisions.jsonl')
  let text: string
  try {
    text = readFileSync(path, 'utf8')
  } catch {
    return { entries: [], path, ledgerReadable: false }
  }

  const entries: JsonValue[] = []
  for (const line of text.split('\n')) {
    if (!line.trim()) continue
    try {
      const row = JSON.parse(line) as JsonValue
      if (row !== null && typeof row === 'object' && !Array.isArray(row)) entries.push(row)
    } catch {
      /* skip one malformed line */
    }
  }
  return { entries, path, ledgerReadable: entries.length > 0 || !text.trim() }
}

/**
 * Latest USDHKD rate from the append-only FX ledger
 * (`memory/fx-rates.jsonl`, one line per day, written by
 * `clawock.portfolio.fx`). The last valid line wins.
 *
 * This is the *actual* FX channel. The previous reader looked at
 * `portfolio.json`'s `market_context.usdhk_rate` — a field no Python writer
 * has ever produced — so `rate` was permanently null and the header's
 * "已实现 (USD 等值)" silently dropped every HKD figure (#838).
 */
export interface FxRecord {
  rate: number
  source: string | null
  day: string | null
  fetchedAt: string | null
  fallbackUsed: boolean
}

/** Same reading as `clawock.portfolio.fx.STALE_READ_HOURS`: older means the daily refresh stopped. */
export const FX_STALE_READ_HOURS = 96

/**
 * Where the rate came from and when, as one printable label: the panel folds
 * every HKD figure through this number, so it says whose it is (#2569).
 */
export function fxProvenance(fx: FxRecord, nowMs: number): string {
  const parts: string[] = []
  if (fx.source !== null) parts.push(fx.source)
  const fetched = fx.fetchedAt === null ? NaN : Date.parse(fx.fetchedAt)
  const day = fx.day ?? (isFinite(fetched) ? new Date(fetched + 8 * 3600_000).toISOString().slice(0, 10) : null)
  parts.push(day === null ? '日期未知' : day.slice(5))
  if (fx.fallbackUsed) parts.push('回退值')
  const ageHours = isFinite(fetched) ? (nowMs - fetched) / 3600_000 : null
  if (ageHours !== null && ageHours > FX_STALE_READ_HOURS) parts.push(`⚠ 缓存 ${Math.round(ageHours)}h 未刷新`)
  return parts.join(' · ')
}

export function readFxRate(workspace: string): FxRecord | null {
  const path = join(workspace, 'memory', 'fx-rates.jsonl')
  if (!existsSync(path)) return null
  let last: JsonValue = null
  try {
    const lines = readFileSync(path, 'utf8').split('\n')
    for (const line of lines) {
      if (!line.trim()) continue
      try {
        last = JSON.parse(line) as JsonValue
      } catch {
        /* skip one malformed line */
      }
    }
  } catch {
    return null
  }
  if (last === null || typeof last !== 'object' || Array.isArray(last)) return null
  const rate = num((last as { rate?: unknown })['rate'])
  if (rate === null || rate <= 0) return null
  const record = last as { [key: string]: unknown }
  // The ledger is USDHKD only; a row for another pair is not this rate.
  if (typeof record['pair'] === 'string' && record['pair'] !== 'USDHKD') return null
  const text = (key: string): string | null => (typeof record[key] === 'string' ? record[key] as string : null)
  return {
    rate,
    source: text('source'),
    day: text('day'),
    fetchedAt: text('fetched_at'),
    fallbackUsed: record['fallback_used'] === true,
  }
}

/**
 * Summarize the portfolio (portfolio.json): per-book holdings with the desk's
 * own money fields, plus the flattened trade log (newest first).
 * @param workspace - desk workspace root.
 * @returns `{ books, trades, lastUpdated }`.
 */
export function readPortfolio(workspace: string): PortfolioResult {
  const { books, trades, lastUpdated } = readPortfolioWithPositions(workspace)
  return { books, trades, lastUpdated }
}

type TradePosition = Pick<EnrichedTrade, 'positionOpen' | 'holdPnl'>

function readPortfolioWithPositions(
  workspace: string, positions?: Map<Trade, TradePosition>,
): PortfolioResult & { portfolioReadable: boolean } {
  const doc = readJson(join(workspace, 'portfolio.json'))
  if (doc === null || typeof doc !== 'object' || Array.isArray(doc)) {
    return { books: [], trades: [], lastUpdated: null, portfolioReadable: false }
  }
  const books: Book[] = []
  const trades: Trade[] = []
  const portfolios = (doc as { portfolios?: unknown })['portfolios']
  if (portfolios === null || typeof portfolios !== 'object' || Array.isArray(portfolios)) {
    return { books: [], trades: [], lastUpdated: null, portfolioReadable: false }
  }
  for (const [name, book] of Object.entries(portfolios as Record<string, unknown>)) {
    if (book === null || typeof book !== 'object' || Array.isArray(book)) {
      return { books: [], trades: [], lastUpdated: null, portfolioReadable: false }
    }
    const bookObj = book as { holdings?: unknown; currency?: unknown; true_principal?: unknown }
    if (!Array.isArray(bookObj['holdings'])) return { books: [], trades: [], lastUpdated: null, portfolioReadable: false }
    const rawHoldings = bookObj['holdings'].filter((h): h is Record<string, unknown> => h !== null && typeof h === 'object')
    const holdings: Holding[] = rawHoldings
      .filter((h) => (num(h['shares'] ?? h['quantity']) ?? 0) > 0) // zero-share and malformed rows are not positions
      .map((h) => ({
        ticker: String(h['ticker'] ?? h['stock_name'] ?? h['name'] ?? '?'),
        shares: num(h['shares'] ?? h['quantity']) ?? 0,
        cost: num(h['cost_basis']),
        price: num(h['current_price']),
        pnlPct: num(h['pnl_percent']),
        pnlAbs: num(h['pnl_abs']),
      }))
    // Known books map by name; an unknown one keeps its own name instead of
    // being silently filed under US (#839).
    const market = /^hk/i.test(name) ? 'HK' : (/us/i.test(name) ? 'US' : name)
    const currency = typeof bookObj['currency'] === 'string'
      ? bookObj['currency']
      : (market === 'HK' ? 'HKD' : 'USD')
    // A book with no positions is not shown — but its fills still happened,
    // so a book sold down to zero keeps its trades below (#1530).
    if (holdings.length > 0) {
      books.push({
        name,
        currency,
        truePrincipal: num(bookObj['true_principal']),
        holdings,
      })
    }
    // Actual operations: every recorded trade across all holdings, newest
    // first. This is the "what did I actually do" surface — real fills with
    // notes and realized P&L, not plan simulations.
    for (const holding of rawHoldings) {
      const rawTrades = holding['trades']
      if (!Array.isArray(rawTrades)) continue
      const currentShares = num(holding['shares'] ?? holding['quantity'])
      for (const tr of rawTrades) {
        if (tr === null || typeof tr !== 'object') continue
        const trObj = tr as Record<string, unknown>
        const shares = num(trObj['shares'])
        if (shares === null) continue // one malformed fill cannot invalidate the whole strict wire result
        const trade: Trade = {
          ticker: String(holding['ticker'] ?? holding['stock_name'] ?? holding['name'] ?? '?'),
          market,
          currency,
          date: typeof trObj['date'] === 'string' ? trObj['date'] : null,
          // An absent action stays absent: defaulting it to 'buy' silently
          // filed every unclassified fill under adds (side='add'), inflating
          // the buy-side stats (#836). '' keeps it out of both buckets.
          action: typeof trObj['action'] === 'string' ? trObj['action'] : '',
          shares,
          price: num(trObj['price']),
          realizedPnl: num(trObj['realized_pnl']),
          note: typeof trObj['note'] === 'string' ? trObj['note'] : null,
          ...(trObj['reconstructed'] === true ? { reconstructed: true as const } : {}),
        }
        trades.push(trade)
        if (positions && currentShares !== null && currentShares >= 0) {
          positions.set(trade, {
            positionOpen: currentShares > 0,
            holdPnl: currentShares > 0 ? num(holding['pnl_percent']) : null,
          })
        }
      }
    }
  }
  trades.sort((a, b) => ((a.date ?? '') < (b.date ?? '') ? 1 : -1))
  const lastUpdated = typeof (doc as { last_updated?: unknown })['last_updated'] === 'string'
    ? (doc as { last_updated?: unknown })['last_updated'] as string
    : null
  return { books, trades, lastUpdated, portfolioReadable: true }
}

/**
 * List recent daily plans (memory/YYYY-MM-DD-plan.json), newest first.
 * @param workspace - desk workspace root.
 * @param limit - how many plans to return.
 */
export function readPlans(workspace: string, limit = 14): PlansResult {
  const plans: PlanRow[] = []
  let files: string[] = []
  try {
    files = readdirSync(join(workspace, 'memory'))
  } catch {
    return { plans }
  }
  const dated = files
    .map((name) => PLAN_PATTERN.exec(name))
    .filter((m): m is RegExpExecArray => m !== null)
    .map((m) => ({ date: m[1]!, name: m[0]! }))
    .sort((a, b) => (a.date < b.date ? 1 : -1))
    .slice(0, limit)
  for (const file of dated) {
    const doc = readJson(join(workspace, 'memory', file.name))
    if (doc === null || typeof doc !== 'object' || Array.isArray(doc)) continue
    const docObj = doc as { decisions?: unknown; title?: unknown }
    plans.push({
      date: file.date,
      decisions: Array.isArray(docObj['decisions']) ? docObj['decisions'].length : 0,
      title: typeof docObj['title'] === 'string' ? docObj['title'] : null,
    })
  }
  return { plans }
}

/* ------------------------------------------------------------------ */
/* Decision trace view: the organic "one view" — real fills as the     */
/* spine, decision ledger soft-paired (±3 days) as the "why" layer,    */
/* canonical session closes (memory/bars/<ticker>.json) for T+1.       */
/* ------------------------------------------------------------------ */

/** A bar file is `memory/bars/<ticker>.json`; the ticker is a path component. */
const TICKER_PATTERN = /^[A-Za-z0-9.\-]{1,15}$/

/** Bar keys are exchange session dates. */
const SESSION_DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/

/**
 * Ordering key for ISO dates (no Date TZ pitfalls). Monotonic, so it is safe
 * for `<`/`>` comparison and sorting — but the *difference* between two of
 * these is NOT a day count (2026-08-31 → 2026-09-01 differs by 2, not 1).
 * Use `dayGap` whenever a real distance is needed.
 */
function dayNum(iso: string | null): number | null {
  if (typeof iso !== 'string') return null
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso)
  if (!m) return null
  return Number(m[1]) * 400 + Number(m[2]) * 32 + Number(m[3])
}

/** UTC midnight epoch for an ISO date, for real calendar-day arithmetic. */
function utcDay(iso: string | null): number | null {
  if (typeof iso !== 'string') return null
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso)
  if (!m) return null
  return Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
}

/** Signed calendar-day distance `to - from`; null when either side is unparseable. */
export function dayGap(from: string | null, to: string | null): number | null {
  const a = utcDay(from)
  const b = utcDay(to)
  if (a === null || b === null) return null
  return Math.round((b - a) / 86_400_000)
}

/**
 * How far after a fill a close may sit and still be called "T+1".
 * A Friday fill settles against Monday (3 calendar days); one intervening
 * public holiday makes 4. Anything beyond that is a different horizon and
 * must not be labelled T+1 — see the snapshot-coverage note on `futureClose`.
 */
export const T1_MAX_GAP_DAYS = 4

/**
 * Shared dead zone for T+1 readings: a move smaller than this reads as flat
 * for every action. Host-side single source of truth so the chip, the trace
 * node and the verdict text can never disagree (they used to: three separate
 * thresholds coloured the same fill two different ways).
 */
export const T1_FLAT_BAND_PCT = 1

/** Actions that reduce a position — a rising price is bad news for these. */
const SELL_ACTIONS = new Set(['sell', 'cut', 'trim', 'trim_on_rebound'])

export function isSellAction(action: string): boolean {
  return SELL_ACTIONS.has(action)
}

/** Actions that add to a position. */
const ADD_ACTIONS = new Set(['buy', 'add'])

/**
 * 'same' | 'opposite' | 'other' — the plan's direction against the fill's.
 *
 * Mirrors `_plan_fill_alignment` in src/clawock/publish/dashboard.py; the two
 * implementations are pinned together by tests/test_decision_trace_parity.py.
 */
export function planFillAlignment(
  planAction: string | null | undefined,
  fillAction: string | null | undefined,
): 'same' | 'opposite' | 'other' | null {
  if (typeof planAction !== 'string' || typeof fillAction !== 'string') return null
  if (planAction === fillAction) return 'same'
  const sideOf = (action: string): 'add' | 'reduce' | null =>
    ADD_ACTIONS.has(action) ? 'add' : (SELL_ACTIONS.has(action) ? 'reduce' : null)
  const planSide = sideOf(planAction)
  const fillSide = sideOf(fillAction)
  if (planSide === null || fillSide === null) return 'other'
  return planSide === fillSide ? 'same' : 'opposite'
}

/**
 * A rationale fit for a reader: the risk engine's internal breach ids stripped.
 *
 * The raw field carries things like "硬止损 -27.23% ≤ -18% (breach
 * risk-95ac7f6cd591 30d)" — the hash says nothing to anyone outside the
 * process, and it is sitting in the one field a reader opens to understand
 * *why*. Mirrors `_readable_rationale` in dashboard.py, minus the 140-char
 * truncation: that exists to fit a published payload cap, which this panel
 * (reading the workspace at runtime) does not have.
 */
export function readableRationale(text: string | null | undefined): string | null {
  if (typeof text !== 'string') return null
  const cleaned = text
    .replace(/\s*[（(](?:breach(?:_id\s*=\s*|\s+))?risk-[0-9a-f]{6,}(?:\s+\d+d)?[)）]/gi, '')
    .replace(/([（(])\s*(?:breach(?:_id\s*=\s*|\s+))?risk-[0-9a-f]{6,}(?![A-Za-z0-9_])(?:\s+\d+d\b)?\s*[,，]?\s*/gi, '$1')
    .replace(/(?<![A-Za-z0-9_])(?:breach(?:_id\s*=\s*|\s+))?risk-[0-9a-f]{6,}(?![A-Za-z0-9_])(?:\s+\d+d\b)?/gi, '')
    .replace(/[ \t]{2,}/g, ' ')
    .trim()
  return cleaned === '' ? null : cleaned
}

/** Good/bad/flat reading of a T+1 move, action-aware and dead-zoned. */
export function t1ToneOf(action: string, delta: number): 'win' | 'loss' | 'flat' {
  if (Math.abs(delta) < T1_FLAT_BAND_PCT) return 'flat'
  const up = delta > 0
  return isSellAction(action) ? (up ? 'loss' : 'win') : (up ? 'win' : 'loss')
}

/**
 * Stable verdict identity for a T+1 move, on the same dead zone as
 * `t1ToneOf`. This is what renderers switch on; `t1VerdictOf` only spells it
 * out in the host's language.
 */
export function t1VerdictKindOf(action: string, delta: number): T1VerdictKind {
  if (Math.abs(delta) < T1_FLAT_BAND_PCT) return 'flat'
  const up = delta > 0
  if (isSellAction(action)) return up ? 'soldEarly' : 'soldRight'
  return up ? 'up' : 'down'
}

/** Host-rendered verdict text for a T+1 move, on the same dead zone as `t1ToneOf`. */
export function t1VerdictOf(action: string, delta: number): string {
  if (Math.abs(delta) < T1_FLAT_BAND_PCT) return '持平'
  const up = delta > 0
  return isSellAction(action) ? (up ? '卖飞' : '卖对') : (up ? '涨' : '跌')
}

/**
 * Session close per ticker from the canonical bar store: { ticker: { date: close } }.
 *
 * Reads `memory/bars/<ticker>.json`, the same store the Python settlement path
 * uses — deliberately NOT `memory/snapshots/*.json`.
 *
 * A snapshot is a *portfolio* file whose `current_price` carries the vintage of
 * whichever cron happened to write it. `src/clawock/market_data/bars.py`
 * measured it on 00100 across 15 snapshots: the previous close 7 times, that
 * day's close 3 times, an intraday print 5 times. Worse, the field is carried
 * forward once a position is closed — NVDA sat at a frozen 213 for five
 * straight sessions while its real closes ran 222.32 / 220.61 / 223.47 /
 * 219.51 / 215.33. Settlement migrated off snapshots for exactly this reason;
 * this view stayed behind and marked 82% of its T+1 deltas against a price the
 * rest of the system had already disowned, flipping 10 verdicts outright.
 *
 * Bars are session-dated, unadjusted, and never contain an unfinished session,
 * so a close read here is the same number the ledger settles against. Only the
 * tickers actually traded are read, which is also why this is cheaper than the
 * full snapshot scan it replaces.
 *
 * @param workspace - desk workspace root.
 * @param tickers - the tickers to load; anything else on disk is not read.
 */
export function readBarCloses(workspace: string, tickers: Iterable<string>): Record<string, Record<string, number>> {
  const byTicker: Record<string, Record<string, number>> = {}
  for (const ticker of new Set(tickers)) {
    // The ticker is a path component here, so it has to be constrained before
    // the join — the same boundary `runIdOf` draws in scan.ts.
    if (!TICKER_PATTERN.test(ticker)) continue
    const doc = readJson(join(workspace, 'memory', 'bars', `${ticker}.json`))
    if (doc === null || typeof doc !== 'object' || Array.isArray(doc)) continue
    const bars = (doc as { bars?: unknown })['bars']
    if (bars === null || typeof bars !== 'object' || Array.isArray(bars)) continue
    const closes: Record<string, number> = {}
    for (const [date, bar] of Object.entries(bars as Record<string, unknown>)) {
      if (!SESSION_DATE_PATTERN.test(date)) continue
      if (bar === null || typeof bar !== 'object' || Array.isArray(bar)) continue
      const close = (bar as { close?: unknown })['close']
      if (typeof close === 'number' && isFinite(close)) closes[date] = close
    }
    if (Object.keys(closes).length > 0) byTicker[ticker] = closes
  }
  return byTicker
}

/**
 * The n-th snapshot close strictly after `date` for `ticker` — but only when
 * it actually lands inside `maxGapDays` calendar days of the fill.
 *
 * The snapshot series is not a trading calendar: it starts the day the desk
 * began writing `memory/snapshots/`, and it has holes whenever the daily job
 * missed a run. Without the gap ceiling this function happily returns "the
 * next close we happen to own", which for fills predating the series is
 * months later — those were being rendered under a literal "T+1" label. A
 * horizon we cannot actually observe must read as unknown, not as a verdict.
 */
function futureClose(
  byTicker: Record<string, Record<string, number>>,
  ticker: string,
  date: string | null,
  n: number,
  maxGapDays: number = T1_MAX_GAP_DAYS,
): { date: string; price: number } | null {
  const days = byTicker[ticker]
  if (!days) return null
  const base = dayNum(date)
  if (base === null) return null
  const later = Object.keys(days).filter((d) => (dayNum(d) ?? 0) > base).sort()
  const hit = later[n - 1]
  if (hit === undefined) return null
  const gap = dayGap(date, hit)
  if (gap === null || gap > maxGapDays) return null
  return { date: hit, price: days[hit]! }
}

/** One real fill, enriched for the trace view. */
function enrichTrade(
  trade: Trade,
  byTicker: Record<string, Record<string, number>>,
  decByTicker: Record<string, DecisionRow[]>,
  position: TradePosition | undefined,
): EnrichedTrade {
  const out = {
    ...trade, holdPnl: null, ...position, t1: null, decision: null,
    // Unknown actions stay null, never defaulted to 'add': the client treats a
    // null side as "could not place this fill" and keeps it out of both the
    // sell scorecard and the add bucket. Filling it with 'add' would silently
    // file every unclassified action under buys.
    side: isSellAction(trade.action) ? 'reduce' : (ADD_ACTIONS.has(trade.action) ? 'add' : null),
  } as EnrichedTrade
  // T+1 reading: tone and verdict both come from the shared dead zone in
  // `t1ToneOf`/`t1VerdictOf`, so the chip, the trace node and the text can
  // never disagree about the same fill. A reconstructed opening lot has no
  // fill to mark: its date is a sort placeholder and its price is solved from
  // cost, so the next close against it read 07747 as "跌 64.9%" on a −0.28%
  // session (#3118).
  const t1 = trade.reconstructed === true ? null : futureClose(byTicker, trade.ticker, trade.date, 1)
  if (t1 !== null && trade.price != null && trade.price > 0) {
    const delta = Math.round(((t1.price - trade.price) / trade.price) * 100 * 100) / 100
    out.t1 = {
      date: t1.date,
      price: Math.round(t1.price * 100) / 100,
      delta,
      verdictKind: t1VerdictKindOf(trade.action, delta),
      verdict: t1VerdictOf(trade.action, delta),
      tone: t1ToneOf(trade.action, delta),
    } satisfies TraceT1
  }
  // Soft-pair the decision ledger: same ticker, plan date within ±3 *calendar*
  // days. Indexed by ticker so this stays O(decisions for this ticker) instead
  // of rescanning every ledger key for every fill.
  let best: JsonValue | null = null
  let bestDiff = Number.POSITIVE_INFINITY
  for (const row of decByTicker[trade.ticker] ?? []) {
    const gap = dayGap(row.date, trade.date)
    if (gap === null) continue
    const diff = Math.abs(gap)
    if (diff <= 3 && diff < bestDiff) {
      best = row.entry
      bestDiff = diff
    }
  }
  if (best !== null && typeof best === 'object' && !Array.isArray(best)) {
    const b = best as { [key: string]: unknown }
    const mind = (b['mind'] ?? {}) as { [key: string]: unknown }
    const emotion = (b['emotion'] ?? {}) as { [key: string]: unknown }
    const size = (b['size'] ?? {}) as { [key: string]: unknown }
    const evaluation = (b['evaluation'] ?? {}) as { [key: string]: unknown }
    // Same source order as the site's row (`dashboard.py` build_decision_traces):
    // `mind.<side>.summary` first, the debate's prose when it is empty. Nearly
    // every ledger row carries the argument in `debate` only (#2571).
    const debate = (b['debate'] ?? {}) as { [key: string]: unknown }
    const argument = (side: 'bull' | 'bear'): string | null => {
      const summary = ((mind[side] ?? {}) as { [key: string]: unknown })['summary']
      if (typeof summary === 'string' && summary !== '') return summary
      const debated = debate[side]
      return typeof debated === 'string' && debated !== '' ? debated : null
    }
    const execution = (b['execution'] ?? {}) as { [key: string]: unknown }
    const condition = (b['condition'] ?? {}) as { [key: string]: unknown }
    const planDate = typeof b['plan_date'] === 'string'
      ? b['plan_date']
      : (typeof b['decided_at'] === 'string' ? b['decided_at'].slice(0, 10) : null)
    const decision: TraceDecision = {
      planDate: planDate as string | null,
      action: typeof b['action'] === 'string' ? b['action'] : null,
      confidence: num(b['confidence']),
      drivenBy: typeof b['driven_by'] === 'string' ? b['driven_by'] : null,
      rationale: readableRationale(typeof b['rationale'] === 'string' ? b['rationale'] : null),
      bull: argument('bull'),
      bear: argument('bear'),
      emotion: typeof emotion['pressure'] === 'string' ? emotion['pressure'] : null,
      emotionNote: typeof emotion['note'] === 'string' ? emotion['note'] : null,
      execution: typeof execution['status'] === 'string' ? execution['status'] : null,
      condition: typeof condition['description'] === 'string' ? condition['description'] : null,
      sizeShares: num(size['shares']),
      sizePct: num(size['pct']),
      plannedPrice: num(evaluation['execution_price']) ?? num(b['simulated_entry_price']),
      source: typeof b['source'] === 'string' ? b['source'] : 'brief',
      alignment: planFillAlignment(
        typeof b['action'] === 'string' ? b['action'] : null, trade.action),
    }
    out.decision = decision
  }
  return out
}

/**
 * The decision trace data: every real fill as a trace node with its
 * soft-paired decision and T+1 verdict, newest first. This is the organic
 * view the plugin shows — one list, one spine (real fills), decisions as
 * the "why" layer, no parallel tabs.
 * @param workspace - desk workspace root.
 * @returns `{ trades, rate, rateSource, lastUpdated, portfolioReadable, ledgerReadable }` — `trades` is the
 *          enriched fill list; `rate` is the USD/HKD FX rate when the desk
 *          published one in memory/fx-rates.jsonl (readFxRate) (else null).
 */
export function readTraces(workspace: string): Omit<TracesResult, 'workspaceKey' | 'signature'> {
  const positions = new Map<Trade, TradePosition>()
  const { trades, lastUpdated, portfolioReadable } = readPortfolioWithPositions(workspace, positions)
  const byTicker = readBarCloses(workspace, trades.map((t) => t.ticker))
  const decByKey: Record<string, JsonValue[]> = {}
  const { entries, ledgerReadable } = readLedger(workspace)
  for (const e of entries) {
    if (e === null || typeof e !== 'object' || Array.isArray(e)) continue
    const eObj = e as { [key: string]: unknown }
    const subject = eObj['subject'] as { ticker?: unknown } | null | undefined
    const tk = typeof eObj['ticker'] === 'string'
      ? eObj['ticker']
      : (subject !== null && subject !== undefined && typeof subject['ticker'] === 'string' ? subject['ticker'] : undefined)
    const dt = typeof eObj['plan_date'] === 'string'
      ? eObj['plan_date']
      : (typeof eObj['decided_at'] === 'string' ? eObj['decided_at'].slice(0, 10) : undefined)
    if (typeof tk !== 'string' || typeof dt !== 'string' || !dt) continue
    decByKey[tk + ':' + dt] ??= []
    decByKey[tk + ':' + dt]!.push(e)
  }
  // Flatten `ticker:date` keys into a per-ticker index, keeping the previous
  // semantics exactly: the last ledger row wins for a given ticker+date, and
  // among equally-distant dates the earliest-seen one wins.
  const decByTicker: Record<string, DecisionRow[]> = {}
  for (const [key, rows] of Object.entries(decByKey)) {
    const sep = key.lastIndexOf(':')
    const ticker = key.slice(0, sep)
    const entry = rows[rows.length - 1]
    if (entry === undefined) continue
    ;(decByTicker[ticker] ??= []).push({ date: key.slice(sep + 1), entry })
  }
  const enriched = trades.map((t) => enrichTrade(t, byTicker, decByTicker, positions.get(t)))
  const fx = readFxRate(workspace)
  return {
    trades: enriched,
    rate: fx === null ? null : fx.rate,
    rateSource: fx === null ? null : fxProvenance(fx, Date.now()),
    lastUpdated,
    portfolioReadable,
    ledgerReadable,
  }
}
