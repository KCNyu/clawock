#!/usr/bin/env node
// node quota.mjs claude|codex|dsh|agy — one line of the agent's allowance for the finish / quota-wait
// notifications. Quota windows print the USED share, the same direction as the panel and the
// CLI's own `已用尽` line: subscription quota for claude/codex, the DeepSeek money balance for
// dsh. Reuses the clawock-dsh balance chip's readers (Claude OAuth usage endpoint, `codex
// app-server` account/rateLimits/read, DeepSeek /user/balance) and its window vocabulary (label
// from window length, one reset-stamp format), so WeChat and the chip read the same.
// Never throws, never prints a token: failures come back as one in-band Chinese line.
//
// A one-shot probe cannot reuse the chip's in-process cache, so every call hit the endpoint with
// force=true. Anthropic answers 429 ("请求过于频繁") once that endpoint is polled too often — the
// runner probes twice in a row per event (quota wait + finish) and every task adds more, so the
// quota line went unreadable for a whole stretch on 2026-09-23. Cache the rendered line on disk
// (SHORT_TTL) and only refresh when it is older; a stale line beats no line, and the probe must
// never be the reason a task's quota cannot be read.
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
const json = agent === 'agy' && process.argv.includes('--json')
const force = agent === 'agy' && process.argv.includes('--refresh')
const AGY_LOW_PCT = 20
const AGY_STREAM = fileURLToPath(new URL('./agy-stream.py', import.meta.url))
// Long enough to absorb the runner's immediate second probe and repeated status checks, short
// enough that a notification during a quota wait still quotes a current window.
const TTL_MS = Number(process.env.AGENT_DISPATCH_QUOTA_TTL_MS ?? 90_000)
// An unreadable read is cached far more briefly: it may be a transient 429 worth retrying, but
// not on every caller in the same minute.
const ERROR_TTL_MS = Number(process.env.AGENT_DISPATCH_QUOTA_ERROR_TTL_MS ?? 30_000)
// A failed read repeats the last good line, marked with its age, while it is younger than this;
// the windows move slowly and the notification is still more useful than "读取失败".
const LAST_GOOD_MS = Number(process.env.AGENT_DISPATCH_QUOTA_LAST_GOOD_MS ?? 6 * 3600_000)

const cacheFile = () => `${CACHE_DIR}/quota-${agent}.json`

function loadCache() {
  try {
    const raw = JSON.parse(readFileSync(cacheFile(), 'utf8'))
    return typeof raw?.line === 'string' && typeof raw?.at === 'number' ? raw : null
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
  if (raw?.ok === true) {
    const { line, at, snapshot, low } = raw
    return { line, at, snapshot, low }
  }
  const good = raw?.good
  return typeof good?.line === 'string' && typeof good?.at === 'number' ? good : null
}

function usableGood(good) {
  return good !== null && Date.now() - good.at < LAST_GOOD_MS
}

function settle({ line, ok, snapshot, low }, raw) {
  const good = ok ? null : lastGood(raw)
  const entry = { line, at: Date.now(), ok, good, snapshot, low }
  if (agent !== 'agy' && usableGood(good)) entry.line = staleLine(good)
  writeCache(entry)
  return entry
}

function staleLine(good) {
  const minutes = Math.max(1, Math.round((Date.now() - good.at) / 60_000))
  return `${good.line}（${minutes} 分钟前的读数；刚才没读到，额度读不到不代表任务异常）`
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

async function probe() {
  if (!existsSync(LIB)) return { line: `额度：读取失败（找不到余额芯片模块 ${LIB}）`, ok: false }
  const balance = await import(pathToFileURL(LIB).href)
  let service
  if (agent === 'agy') return agyProbe(balance)
  if (agent === 'claude') {
    const home = process.env.CLAUDE_CONFIG_DIR ?? '/root/.claude'
    service = balance.createClaudeService({ credentials }, { credentialsPath: `${home}/.credentials.json` })
  } else if (agent === 'codex') {
    service = balance.createCodexService({ credentials }, { command: process.env.CODEX_COMMAND ?? 'codex' })
  } else if (agent === 'dsh') {
    service = balance.createBalanceService({ credentials })
  } else {
    return { line: '', ok: true }
  }
  const result = await service.get(true)
  if (agent === 'dsh') return moneyLine(result)
  const windows = result.snapshot?.windows ?? []
  if (result.status !== 'fresh' || windows.length === 0) {
    return { line: `额度：读取失败（${result.message ?? '没有额度窗口'}）`, ok: false }
  }
  // One direction everywhere: the chip, this line and the panel all print the used share, so
  // 'week 88%' cannot read as remaining 88% while the other surface says 12%. The warning mark
  // comes from the same `_usedLevel` the chip and the panel use (exported through lib/balance.js),
  // so a window that the UI paints red is not a calm number in the notification.
  const threshold = Number.isFinite(result.threshold) ? result.threshold : 20
  const usedLevel = typeof balance._usedLevel === 'function'
    ? balance._usedLevel
    : (percent) => (percent >= 100 - threshold ? 'low' : percent >= 100 - 2 * threshold ? 'mid' : 'ok')
  const parts = windows.map((w) => {
    const percent = Math.round(w.percent)
    return `${w.label} 已用 ${percent}%${usedLevel(percent, threshold) === 'low' ? ' ⚠' : ''}`
      + (w.resetAt ? `（${w.resetAt} 重置）` : '')
  })
  return { line: '额度：' + parts.join(' · ') + (result.snapshot.isAvailable ? '' : ' · ' + unavailable(windows)), ok: true }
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
    if (windows.length === 0) return { line: '额度：读取失败（未取得 Antigravity 额度）', ok: false }

    // Never conflate 3P exhaustion with Gemini availability: each group is independent.
    const groupAvailable = (ws) => ws.length > 0 && ws.every((w) => (w.percent ?? 0) < 100)
    const isAvailable = groupAvailable(geminiWindows) || (tpWindows.length > 0 && groupAvailable(tpWindows))
    const snapshot = balance.quotaSnapshot(windows, new Date().toISOString(), { isAvailable })
    const geminiMaxUsed = Math.max(0, ...geminiWindows.map((w) => Math.round(w.percent)))
    const tpMaxUsed = tpWindows.length > 0 ? Math.max(...tpWindows.map((w) => Math.round(w.percent))) : 0
    const geminiLow = balance._usedLevel(geminiMaxUsed, AGY_LOW_PCT) === 'low'
    const tpLow = tpWindows.length > 0 && balance._usedLevel(tpMaxUsed, AGY_LOW_PCT) === 'low'
    const low = geminiLow || tpLow

    const fmtWindow = (w, stripPrefix) => {
      const used = Math.round(w.percent)
      const warning = balance._usedLevel(used, AGY_LOW_PCT) === 'low' ? ' ⚠' : ''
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
    return { line, ok: true, snapshot, low }
  } catch {
    return { line: '额度：读取失败（未取得 Antigravity 额度）', ok: false }
  }
}

// DeepSeek is money, not quota: its snapshot has unit 'money' and no windows, so the window path
// above would call a perfectly good balance "没有额度窗口". The panel's _rowDisplay reads the same
// three amounts; this is the notification-shaped version, keeping the vendor's raw cents (「0.00」
// stays 「0.00」). The service gets no lastGoodPath on purpose: quota.mjs's disk cache is the one
// place a stale line is marked with its age, and a panel snapshot reused here would read as fresh.
function moneyLine(result) {
  const snapshot = result.snapshot
  const total = snapshot?.unit === 'money' ? snapshot.totalBalance : ''
  if (result.status !== 'fresh' || !isFinite(Number.parseFloat(total))) {
    return { line: `额度：读取失败（${result.message ?? '没有余额读数'}）`, ok: false }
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
  return { line: '额度：' + parts.join(' · '), ok: true }
}

// Why the account cannot be used right now. This line used to end in a bare 「当前不可用」, which
// reads like a broken login; the windows were just read with that login, so say what it is.
function unavailable(windows) {
  const spent = windows.filter((w) => w.percent >= 100)
  if (spent.length === 0) return '当前不可用（窗口未用尽，是账号侧限用；登录正常）'
  // The account is back when the LAST exhausted window resets.
  const last = spent.reduce((a, b) => ((b.resetAtMs ?? 0) > (a.resetAtMs ?? 0) ? b : a))
  return `${spent.map((w) => w.label).join('、')}额度已用尽` + (last.resetAt ? `，${last.resetAt} 恢复` : '') + '（登录正常，不用重新登录）'
}

// Both panel hosts consume the same cached snapshot and its original timestamp.
function print(entry, cached) {
  const good = entry.ok ? null : lastGood(entry)
  const fallback = usableGood(good) ? good : null
  if (json) {
    const snapshot = (entry.ok ? entry.snapshot : fallback?.snapshot) ?? null
    const low = (entry.ok ? entry.low : fallback?.low) ?? false
    console.log(JSON.stringify({
      configured: true,
      snapshot,
      status: entry.ok ? (cached ? 'cached' : 'fresh') : snapshot === null ? 'failed' : 'stale',
      low,
      message: entry.ok ? null : entry.line,
      threshold: AGY_LOW_PCT,
      refreshMs: TTL_MS,
    }))
  } else {
    console.log(agent === 'agy' && fallback !== null ? staleLine(fallback) : entry.line)
  }
}

const raw = loadCache()
const cached = readCache(raw)
if (cached !== null) {
  print(cached, true)
} else {
  const result = await probe().catch((cause) => ({
    line: agent === 'agy' ? '额度：读取失败（未取得 Gemini 额度）'
      : `额度：读取失败（${cause instanceof Error ? cause.message : String(cause)}）`,
    ok: false,
  }))
  if (result.line) print(settle(result, agent === 'agy' ? loadCache() : raw), false)
}
