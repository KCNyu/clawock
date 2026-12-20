#!/usr/bin/env node
// node quota.mjs claude|codex|dsh|agy|mcode [--json] [--refresh] — the agent's allowance for the
// finish / quota-wait notifications and the panel. Quota windows print the USED share, the same
// direction as the panel and the CLI's own `已用尽` line: subscription quota for
// claude/codex/agy/mcode, the DeepSeek money balance for dsh. Reuses the clawock-dsh balance chip's
// readers (Claude OAuth usage endpoint, `codex app-server` account/rateLimits/read, DeepSeek
// /user/balance, MiniMax /v1/token_plan/remains, agy usage --json through agy-stream.py) and its window vocabulary (label from
// window length, one reset-stamp format), so WeChat and the chip read the same.
//
// Default output is one human-readable line `额度：…`, rendered from the same structured
// fields. `--json` prints the structured document the runner's notices consume:
//   windows: [{label, group, used_pct, remaining_pct, warning, reset_at, reset_at_ms,
//              duration_mins, exhausted}]
//   balance: {currency, symbol, total, granted, topped_up, available} | null
//   exhausted, exhausted_windows, recovery_at, recovery_at_ms, reason_code, reason,
//   read_error, stale_minutes, line, snapshot, message
// The quota/balance numbers come from the API-backed snapshot fields (percent, resetAtMs,
// balance strings); no consumer has to parse the display sentence. agy's panel contract
// (configured/snapshot/status/low/message/threshold/refreshMs) is kept on the same JSON.
// Never throws, never prints a token: failures come back as a structured read_error (and the
// in-band Chinese line).
//
// A one-shot probe cannot reuse the chip's in-process cache, so every call hit the endpoint with
// force=true. Anthropic answers 429 ("请求过于频繁") once that endpoint is polled too often — the
// runner probes twice in a row per event (quota wait + finish) and every task adds more, so the
// quota line went unreadable for a whole stretch on 2026-09-23. Cache the reading on disk
// (SHORT_TTL) and only refresh when it is older; a stale reading beats no reading, and the probe
// must never be the reason a task's quota cannot be read.
import { execFile } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { promisify } from 'node:util'

const LIB = process.env.AGENT_DISPATCH_BALANCE_LIB
  ?? '/root/.dsh/profiles/web/node_modules/clawock-dsh/lib/balance.js'
const CACHE_DIR = process.env.AGENT_DISPATCH_QUOTA_CACHE_DIR ?? '/root/.cache/agent-dispatch'
// dsh's headless attempt exports `refs:` from this file into its own subshell (run-agent.sh
// dsh_env); the finish probe runs in the runner's process, where those exports do not exist.
// Read the same seam here, with the same precedence: an already-set variable first, then the file.
const DSH_CREDENTIALS = process.env.AGENT_DISPATCH_DSH_CREDENTIALS ?? '/root/.dsh/.credentials.yaml'
const agent = process.argv[2]
const json = process.argv.includes('--json')
const force = process.argv.includes('--refresh')
const AGY_LOW_PCT = 20
const AGY_STREAM = fileURLToPath(new URL('./agy-stream.py', import.meta.url))
// Long enough to absorb the runner's immediate second probe and repeated status checks, short
// enough that a notification during a quota wait still quotes a current window.
const TTL_MS = Number(process.env.AGENT_DISPATCH_QUOTA_TTL_MS ?? 90_000)
// An unreadable read is cached far more briefly: it may be a transient 429 worth retrying, but
// not on every caller in the same minute.
const ERROR_TTL_MS = Number(process.env.AGENT_DISPATCH_QUOTA_ERROR_TTL_MS ?? 30_000)
// A failed read repeats the last good reading, marked with its age, while it is younger than this;
// the windows move slowly and the notification is still more useful than "读取失败".
const LAST_GOOD_MS = Number(process.env.AGENT_DISPATCH_QUOTA_LAST_GOOD_MS ?? 6 * 3600_000)
// Structured cache entries carry the fields below; older line-only entries are ignored rather
// than parsed back from their display text.
const CACHE_SCHEMA = 2
const DOC_SCHEMA = 1

const cacheFile = () => `${CACHE_DIR}/quota-${agent}.json`

function kindFor(name) {
  if (name === 'dsh') return 'balance'
  if (name === 'mcode' || name === 'agy' || name === 'claude' || name === 'codex') return 'quota'
  return 'none'
}

function loadCache() {
  try {
    const raw = JSON.parse(readFileSync(cacheFile(), 'utf8'))
    return raw?.schema === CACHE_SCHEMA && raw.doc?.kind === kindFor(agent) && typeof raw?.at === 'number'
      && typeof raw?.ok === 'boolean' && raw?.doc && typeof raw.doc === 'object' ? raw : null
  } catch { return null }
}

function readCache(raw) {
  if (raw === null || force) return null
  const ttl = raw.ok === false ? ERROR_TTL_MS : TTL_MS
  return Date.now() - raw.at < ttl ? raw : null
}

// `good` carries the last successful reading across failures. Written via rename so a
// concurrent reader never sees a half-written file.
function writeCache(entry) {
  try {
    mkdirSync(CACHE_DIR, { recursive: true })
    const tmp = `${cacheFile()}.${process.pid}.tmp`
    writeFileSync(tmp, JSON.stringify(entry))
    renameSync(tmp, cacheFile())
  } catch { /* a read-only cache dir must not break the probe */ }
}

function lastGood(raw) {
  const fromEntry = (entry, at) => {
    if (!entry.doc || typeof entry.doc !== 'object') return null
    const snapshot = entry.snapshot !== undefined ? entry.snapshot : entry.doc.snapshot
    return {
      at,
      doc: {
        ...entry.doc,
        line: typeof entry.line === 'string' ? entry.line : entry.doc.line,
        snapshot: snapshot ?? null,
        low: typeof entry.low === 'boolean' ? entry.low : entry.doc.low,
      },
    }
  }
  if (raw?.ok === true) return fromEntry(raw, raw.at)
  const good = raw?.good
  return good && typeof good.at === 'number' ? fromEntry(good, good.at) : null
}

function usableGood(good) {
  return good !== null && Date.now() - good.at < LAST_GOOD_MS
}

function settle(reading, raw) {
  const good = reading.ok ? null : lastGood(raw)
  // Keep line/snapshot/low at the top level alongside the structured doc: the panel's agy
  // cache contract reads them, and older readers of the file keep finding the snapshot.
  const entry = {
    schema: CACHE_SCHEMA,
    at: Date.now(),
    ok: reading.ok,
    doc: reading,
    line: reading.line,
    snapshot: reading.snapshot ?? null,
    low: Boolean(reading.low),
    good,
  }
  writeCache(entry)
  return entry
}

function staleLine(good) {
  const minutes = Math.max(1, Math.round((Date.now() - good.at) / 60_000))
  const line = typeof good.doc?.line === 'string' ? good.doc.line : ''
  return `${line}（${minutes} 分钟前的读数；刚才没读到，额度读不到不代表任务异常）`
}

// The dsh credentials seam's `refs:` block is a flat NAME: value mapping at the top level; the
// file also holds other blocks. An already-set environment variable wins, exactly like dsh_env.
function dshRef(name) {
  const ambient = process.env[name]
  if (ambient !== undefined && ambient !== '') return ambient
  try {
    let inRefs = false
    for (const line of readFileSync(DSH_CREDENTIALS, 'utf8').split(/\r?\n/)) {
      if (/^refs:\s*$/.test(line)) { inRefs = true; continue }
      if (!inRefs) continue
      if (/^\S/.test(line)) break
      const match = /^\s+([A-Z][A-Z0-9_]*):\s*(.*?)\s*$/.exec(line)
      if (match === null || match[1] !== name) continue
      const value = match[2].replace(/^(['"])(.*)\1$/, '$2')
      return value === '' ? undefined : value
    }
  } catch { /* no readable seam file: the library then falls back to the environment */ }
  return undefined
}

// The library asks the seam by name (`resolve`); the old placeholder answered only `get`, which
// Claude and Codex happened not to call. dsh is the first caller that uses this object.
const credentials = {
  resolve: async (ref) => {
    const value = dshRef(ref)
    return value === undefined ? undefined : { value }
  },
}

function usedLevelFor(balance, threshold) {
  return typeof balance._usedLevel === 'function'
    ? balance._usedLevel
    : (percent, limit) => (percent >= 100 - limit ? 'low' : percent >= 100 - 2 * limit ? 'mid' : 'ok')
}

// One snapshot window → the structured notice window. Every field comes from the snapshot's
// numeric/epoch fields; `warning` uses the same `_usedLevel` rule as the chip.
function windowReading(w, threshold, usedLevel, group) {
  const percent = typeof w.percent === 'number' && isFinite(w.percent) ? Math.round(w.percent) : null
  const resetAtMs = typeof w.resetAtMs === 'number' && isFinite(w.resetAtMs) ? w.resetAtMs : null
  return {
    label: w.label,
    group: group ?? null,
    used_pct: percent,
    remaining_pct: percent === null ? null : 100 - percent,
    warning: percent !== null && usedLevel(percent, threshold) === 'low',
    reset_at: w.resetAt || null,
    reset_at_ms: resetAtMs,
    duration_mins: typeof w.durationMins === 'number' && isFinite(w.durationMins) ? w.durationMins : null,
    exhausted: percent !== null && percent >= 100,
  }
}

// Exhaustion/recovery/reason derived from the structured windows, not from a rendered sentence.
function quotaState(windows, isAvailable) {
  const spent = windows.filter((w) => w.exhausted)
  let reasonCode = null
  let reason = null
  let recoveryAt = null
  let recoveryAtMs = null
  if (spent.length > 0) {
    // The account is back when the LAST exhausted window resets (same rule as before).
    const last = spent.reduce((a, b) => ((b.reset_at_ms ?? 0) > (a.reset_at_ms ?? 0) ? b : a))
    recoveryAt = last.reset_at || null
    recoveryAtMs = last.reset_at_ms
    reasonCode = 'windows_exhausted'
    reason = `${spent.map((w) => w.label).join('、')}额度已用尽`
      + (recoveryAt ? `，${recoveryAt} 恢复` : '')
      + (isAvailable ? '' : '（登录正常，不用重新登录）')
  } else if (isAvailable === false) {
    reasonCode = 'account_unavailable'
    reason = '当前不可用（窗口未用尽，是账号侧限用；登录正常）'
  }
  return {
    exhausted: spent.length > 0,
    exhausted_windows: spent.map((w) => w.label),
    recovery_at: recoveryAt,
    recovery_at_ms: recoveryAtMs,
    reason_code: reasonCode,
    reason,
  }
}

function balanceState(balance) {
  const unavailable = balance !== null && balance.available === false
  return {
    exhausted: unavailable,
    exhausted_windows: [],
    recovery_at: null,
    recovery_at_ms: null,
    reason_code: unavailable ? 'balance_insufficient' : null,
    reason: unavailable ? '官方接口判定余额不足' : null,
  }
}

function successReading({ kind, line, snapshot, low, threshold, windows = [], balance = null, state }) {
  return {
    ok: true,
    kind,
    line,
    snapshot: snapshot ?? null,
    low: Boolean(low),
    threshold,
    windows,
    balance,
    ...state,
    read_error: null,
    stale_minutes: null,
  }
}

function failureReading(kind, rawMessage, threshold = AGY_LOW_PCT) {
  const reason = `读取失败（${rawMessage}）`
  return {
    ok: false,
    kind,
    line: `额度：${reason}`,
    snapshot: null,
    low: false,
    threshold,
    windows: [],
    balance: null,
    exhausted: false,
    exhausted_windows: [],
    recovery_at: null,
    recovery_at_ms: null,
    reason_code: 'read_failed',
    reason,
    read_error: { code: 'read_failed', message: reason, raw: rawMessage },
    stale_minutes: null,
  }
}

async function probe() {
  if (!existsSync(LIB)) {
    return failureReading(kindFor(agent), `找不到余额芯片模块 ${LIB}`)
  }
  const balance = await import(pathToFileURL(LIB).href)
  let service
  if (agent === 'agy') return agyProbe(balance)
  if (agent === 'claude') {
    const home = process.env.CLAUDE_CONFIG_DIR ?? '/root/.claude'
    service = balance.createClaudeService({ credentials }, { credentialsPath: `${home}/.credentials.json` })
  } else if (agent === 'codex') {
    service = balance.createCodexService({ credentials }, { command: process.env.CODEX_COMMAND ?? 'codex' })
  } else if (agent === 'mcode') {
    service = balance.createMinimaxService({ credentials })
  } else if (agent === 'dsh') {
    service = balance.createBalanceService({ credentials })
  } else {
    return successReading({
      kind: 'none', line: '', snapshot: null, low: false, threshold: AGY_LOW_PCT,
      state: {
        exhausted: false, exhausted_windows: [], recovery_at: null, recovery_at_ms: null,
        reason_code: null, reason: null,
      },
    })
  }
  const result = await service.get(true)
  if (agent === 'dsh') return moneyLine(result)
  const rawWindows = result.snapshot?.windows ?? []
  if (result.status !== 'fresh' || rawWindows.length === 0) {
    return failureReading('quota', result.message ?? '没有额度窗口',
      Number.isFinite(result.threshold) ? result.threshold : AGY_LOW_PCT)
  }
  // One direction everywhere: the chip, this line and the panel all print the used share, so
  // 'week 88%' cannot read as remaining 88% while the other surface says 12%. The warning mark
  // comes from the same `_usedLevel` the chip and the panel use (exported through lib/balance.js),
  // so a window that the UI paints red is not a calm number in the notification.
  const threshold = Number.isFinite(result.threshold) ? result.threshold : 20
  const usedLevel = usedLevelFor(balance, threshold)
  const snapshot = result.snapshot
  const windows = rawWindows.map((w) => windowReading(w, threshold, usedLevel, null))
  const state = quotaState(windows, snapshot.isAvailable === true)
  const parts = rawWindows.map((w) => {
    const percent = Math.round(w.percent)
    return `${w.label} 已用 ${percent}%${usedLevel(percent, threshold) === 'low' ? ' ⚠' : ''}`
      + (w.resetAt ? `（${w.resetAt} 重置）` : '')
  })
  const line = '额度：' + parts.join(' · ')
    + (snapshot.isAvailable || !state.reason ? '' : ' · ' + state.reason)
  return successReading({
    kind: 'quota', line, snapshot, low: result.low, threshold, windows, state,
  })
}

// The stream helper owns vendor JSON parsing and the 12 s CLI timeout. Normalized
// per-group (Gemini and optional 3P/Claude) weekly and 5h readings cross this boundary.
async function agyProbe(balance) {
  try {
    const { stdout } = await promisify(execFile)('python3', [AGY_STREAM, 'quota', '--json'], { timeout: 14_000 })
    const data = JSON.parse(stdout)
    const groups = data.groups && typeof data.groups === 'object' ? data.groups : null
    const geminiGroup = groups?.gemini ?? {
      weekly: data.weekly ?? (typeof data.remaining === 'number'
        ? { remaining: data.remaining, reset: data.reset ?? null }
        : null),
      five_hour: data.five_hour ?? null,
    }
    const weekly = geminiGroup?.weekly ?? null
    const fiveHour = geminiGroup?.five_hour ?? null
    const tpGroup = groups?.['3p'] ?? null
    const tpWeekly = tpGroup?.weekly ?? null
    const tpFiveHour = tpGroup?.five_hour ?? null
    const hasThirdParty = Boolean(tpWeekly || tpFiveHour)

    const buildWindow = (bucket, durationMins, fallbackLabel, groupPrefix) => {
      if (!bucket || typeof bucket.remaining !== 'number') return null
      // When both Gemini and 3P groups are present, pass durationMins: null so /dispatch-list
      // and the sidebar keep the explicit group-prefixed label (e.g. "Gemini 5h", "3P 5h").
      return balance.quotaWindow({
        usedPercent: (1 - bucket.remaining) * 100,
        durationMins: groupPrefix ? null : durationMins,
        resetsAt: bucket.reset ?? null,
        fallbackLabel: groupPrefix ? `${groupPrefix} ${fallbackLabel}` : fallbackLabel,
      })
    }

    const geminiWindows = [
      buildWindow(fiveHour, 300, '5h', hasThirdParty ? 'Gemini' : ''),
      buildWindow(weekly, 7 * 24 * 60, '周', hasThirdParty ? 'Gemini' : ''),
    ].filter(Boolean)
    const tpWindows = hasThirdParty ? [
      buildWindow(tpFiveHour, 300, '5h', '3P'),
      buildWindow(tpWeekly, 7 * 24 * 60, '周', '3P'),
    ].filter(Boolean) : []
    const windows = [...geminiWindows, ...tpWindows]
    if (windows.length === 0) return failureReading('quota', '未取得 Antigravity 额度')

    // Never conflate 3P exhaustion with Gemini availability: each group is independent.
    const groupAvailable = (ws) => ws.length > 0 && ws.every((w) => (w.percent ?? 0) < 100)
    const isAvailable = groupAvailable(geminiWindows) || (tpWindows.length > 0 && groupAvailable(tpWindows))
    const snapshot = balance.quotaSnapshot(windows, new Date().toISOString(), { isAvailable })
    const geminiMaxUsed = Math.max(0, ...geminiWindows.map((w) => Math.round(w.percent)))
    const tpMaxUsed = tpWindows.length > 0 ? Math.max(...tpWindows.map((w) => Math.round(w.percent))) : 0
    const usedLevel = usedLevelFor(balance, AGY_LOW_PCT)
    const geminiLow = usedLevel(geminiMaxUsed, AGY_LOW_PCT) === 'low'
    const tpLow = tpWindows.length > 0 && usedLevel(tpMaxUsed, AGY_LOW_PCT) === 'low'
    const low = geminiLow || tpLow
    const structured = [
      ...geminiWindows.map((w) => windowReading(w, AGY_LOW_PCT, usedLevel, 'gemini')),
      ...tpWindows.map((w) => windowReading(w, AGY_LOW_PCT, usedLevel, '3p')),
    ]
    const state = quotaState(structured, isAvailable)

    const fmtWindow = (w, stripPrefix) => {
      const used = Math.round(w.percent)
      const warning = usedLevel(used, AGY_LOW_PCT) === 'low' ? ' ⚠' : ''
      const label = stripPrefix ? w.label.replace(new RegExp(`^${stripPrefix}\\s+`), '') : w.label
      const resetPart = w.resetAt ? `（${w.resetAt} 重置）` : '（未消耗）'
      return `${label} 已用 ${used}%${warning}${resetPart}`
    }

    let line
    if (!hasThirdParty) {
      line = weekly && geminiWindows.length === 1
        ? `额度：已用 ${Math.round(geminiWindows[0].percent)}% · Gemini 订阅${geminiLow ? ' ⚠' : ''}（${geminiWindows[0].resetAt} 重置）`
        : '额度：Gemini 订阅 · ' + geminiWindows.map((w) => fmtWindow(w, '')).join(' · ')
    } else {
      const tpText = '3P(Claude) ' + tpWindows.map((w) => fmtWindow(w, '3P')).join(' · ')
      const gemText = geminiWindows.length
        ? 'Gemini ' + geminiWindows.map((w) => fmtWindow(w, 'Gemini')).join(' · ') + ' | '
        : ''
      line = `额度：${gemText}${tpText}`
    }
    return successReading({
      kind: 'quota', line, snapshot, low, threshold: AGY_LOW_PCT, windows: structured, state,
    })
  } catch {
    return failureReading('quota', '未取得 Antigravity 额度')
  }
}

// DeepSeek is money, not quota: its snapshot has unit 'money' and no windows, so the window path
// above would call a perfectly good balance "没有额度窗口". The panel's _rowDisplay reads the same
// three amounts; this is the notification-shaped version, keeping the vendor's raw cents (「0.00」
// stays 「0.00」). The service gets no lastGoodPath on purpose: quota.mjs's disk cache is the one
// place a stale line is marked with its age, and a panel snapshot reused here would read as fresh.
function moneyLine(result) {
  const threshold = Number.isFinite(result.threshold) ? result.threshold : AGY_LOW_PCT
  const snapshot = result.snapshot
  const total = snapshot?.unit === 'money' ? snapshot.totalBalance : ''
  if (result.status !== 'fresh' || !isFinite(Number.parseFloat(total))) {
    return failureReading('balance', result.message ?? '没有余额读数', threshold)
  }
  const symbol = snapshot.currency === 'USD' ? '$' : snapshot.currency === 'CNY' ? '¥' : ''
  const amount = (value) => {
    const parsed = Number.parseFloat(value)
    if (!isFinite(parsed)) return null
    return (parsed < 0 ? '−' : '') + symbol + value.replace(/^-/, '')
  }
  const parts = ['余额 ' + amount(snapshot.totalBalance)]
  for (const [label, value] of [['赠金', snapshot.grantedBalance], ['充值', snapshot.toppedUpBalance]]) {
    const shown = amount(value)
    if (shown !== null) parts.push(`${label} ${shown}`)
  }
  if (!snapshot.isAvailable) parts.push('官方接口判定余额不足')
  const readingBalance = {
    currency: snapshot.currency || null,
    symbol: symbol || null,
    total: snapshot.totalBalance,
    granted: snapshot.grantedBalance ?? '',
    topped_up: snapshot.toppedUpBalance ?? '',
    available: snapshot.isAvailable === true,
  }
  return successReading({
    kind: 'balance',
    line: '额度：' + parts.join(' · '),
    snapshot,
    low: result.low,
    threshold,
    balance: readingBalance,
    state: balanceState(readingBalance),
  })
}

// Both panel hosts consume the same cached snapshot and its original timestamp, and the
// runner's notices consume the structured fields added alongside them.
function composeDoc(entry, cached) {
  const good = entry.ok ? null : lastGood(entry)
  const fallback = usableGood(good) ? good : null
  const base = entry.ok ? entry.doc : (fallback ? fallback.doc : null)
  const failure = entry.ok ? null : entry.doc
  const status = entry.ok ? (cached ? 'cached' : 'fresh') : (base === null ? 'failed' : 'stale')
  const staleMinutes = status === 'stale'
    ? Math.max(1, Math.round((Date.now() - fallback.at) / 60_000))
    : null
  if (base === null) {
    return {
      schema: DOC_SCHEMA,
      agent,
      kind: failure.kind,
      status,
      ok: false,
      as_of: null,
      threshold: failure.threshold ?? AGY_LOW_PCT,
      low: false,
      configured: true,
      refreshMs: TTL_MS,
      windows: [],
      balance: null,
      exhausted: false,
      exhausted_windows: [],
      recovery_at: null,
      recovery_at_ms: null,
      reason_code: failure.reason_code ?? 'read_failed',
      reason: failure.reason ?? null,
      read_error: failure.read_error ?? null,
      stale_minutes: null,
      line: failure.line,
      snapshot: null,
      message: failure.line,
    }
  }
  const snapshot = (entry.ok && entry.snapshot !== undefined ? entry.snapshot : base.snapshot) ?? null
  return {
    schema: DOC_SCHEMA,
    agent,
    kind: base.kind,
    status,
    ok: entry.ok,
    as_of: snapshot?.asOf ?? null,
    threshold: base.threshold ?? AGY_LOW_PCT,
    low: Boolean(entry.ok && typeof entry.low === 'boolean' ? entry.low : base.low),
    configured: true,
    refreshMs: TTL_MS,
    windows: base.windows ?? [],
    balance: base.balance ?? null,
    exhausted: base.exhausted === true,
    exhausted_windows: base.exhausted_windows ?? [],
    recovery_at: base.recovery_at ?? null,
    recovery_at_ms: base.recovery_at_ms ?? null,
    reason_code: base.reason_code ?? null,
    reason: base.reason ?? null,
    read_error: failure?.read_error ?? null,
    stale_minutes: staleMinutes,
    line: status === 'stale' ? staleLine(fallback) : base.line,
    snapshot,
    message: entry.ok ? null : failure?.line ?? null,
  }
}

function print(entry, cached) {
  const doc = composeDoc(entry, cached)
  if (json) {
    console.log(JSON.stringify(doc))
  } else {
    console.log(doc.line)
  }
}

const raw = loadCache()
const cached = readCache(raw)
if (cached !== null) {
  print(cached, true)
} else {
  const result = await probe().catch((cause) => failureReading(
    kindFor(agent),
    agent === 'agy' ? '未取得 Gemini 额度' : (cause instanceof Error ? cause.message : String(cause)),
  ))
  if (result.line || json) print(settle(result, agent === 'agy' ? loadCache() : raw), false)
}
