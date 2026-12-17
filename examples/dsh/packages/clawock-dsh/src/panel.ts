/**
 * The task chip's provider panel as data: every row it shows (a provider's
 * allowance, a live task, an ended one, a patrol round), its words, its state
 * role and its place — without React or the DOM. client.ts draws these rows in
 * dsh's sidebar; text.ts prints the same rows for a chat (OpenClaw's
 * `/dispatch-list`). One view model, two renderers: the chat reply cannot say
 * something the chip does not, or say it in other words.
 *
 * The parts a renderer draws for itself are named, not built here: a row's lead
 * glyph (`RowLead`), the fallback mark and the delivery receipts (`Fact`).
 */
import { PROVIDER_JOIN, byAgentRank, sourceRank, type ProviderJoin } from './providers.ts'
import { _usedLevel, balanceAmount, type UsedLevel } from './levels.ts'
import { resetStampPartsOf, resetStampOf, windowsOf, type Translate } from './copy.ts'
import type { AgentQueue, AgentStats, BalanceResult, BalanceSnapshot, BalancesResult, DispatchTask, PatrolRound, TaskQueueResult, TaskStats } from './types.ts'

/** The four visual states one provider's reading can take. */
export type BalanceTone = 'ok' | 'low' | 'stale' | 'none'

export { _usedLevel, type UsedLevel } from './levels.ts'

/** One quota window as a surface prints it: label, used percent, reset stamp. */
export type QuotaWindowView = { label: string; percent: number; reset: string }

/**
 * The sign of a printed number: U+2212, outside the currency symbol. The
 * dashboard's `fmtMoney` set the rule (#2672); the chip printed `$-12.34` and
 * the rate formatter an ASCII hyphen until #2957.
 */
export const MINUS = '−'

function invalidMoneyBalance(snapshot: BalanceSnapshot): boolean {
  return snapshot.unit !== 'pct' && (
    (snapshot.isAvailable && balanceAmount(snapshot.totalBalance) === null)
    || [snapshot.totalBalance, snapshot.grantedBalance, snapshot.toppedUpBalance].some(
      (amount) => amount !== '' && balanceAmount(amount) === null,
    )
  )
}

/**
 * Display projection of ONE provider's answer (test seam, like _displayEntry):
 * the chip and panel render only these fields, so the view never keeps
 * a second copy of the tone rules — the host already decided status and low.
 * The title is the whole hover story: split, quota windows, and — when the
 * refresh failed — the reason and the time of the reading still shown
 * (`staleNote`). Quota rows ('pct' unit) read as USED percent (kcn: 「已使用」
 * 比「剩余」直观), not money, and carry the second window ('周'/'本周') as a
 * muted pill suffix — both limits visible at the header without opening the
 * panel. An exhausted window gets no caption at all (kcn 反馈: 文案只会重复):
 * the reading itself says 100% and `reset` carries when it frees up.
 */
export function _rowDisplay(result: BalanceResult | null, t: Translate, now: number = Date.now(), relativeAge = false): { tone: BalanceTone; value: string; sub: string | null; reset: string | null; level: UsedLevel | null; windows: QuotaWindowView[]; windowsText: string; resets: string[]; title: string } {
  if (result === null) return { tone: 'none', value: '—', sub: null, reset: null, level: null, windows: [], windowsText: '', resets: [], title: t('balance.loading') }
  if (!result.configured) return { tone: 'none', value: t('balance.unconfigured'), sub: null, reset: null, level: null, windows: [], windowsText: '', resets: [], title: result.message !== null ? cleanBalanceMessage(result.message) : t('balance.unconfiguredKey') }
  if (result.snapshot === null) return { tone: 'none', value: '—', sub: null, reset: null, level: null, windows: [], windowsText: '', resets: [], title: result.message !== null ? cleanBalanceMessage(result.message) : t('balance.fetchFailed') }
  const snapshot = result.snapshot
  const isPct = snapshot.unit === 'pct'
  const symbol = isPct ? '' : snapshot.currency === 'USD' ? '$' : snapshot.currency === 'CNY' ? '¥' : ''
  // The headline reads the first window (parsers mirror it into totalBalance);
  // when the primary window is absent this cycle (Claude between sessions),
  // the first readable window steps up instead of rendering a bare '—'.
  const pctWins = isPct && Array.isArray(snapshot.windows)
    ? snapshot.windows.filter((w) => Number.isFinite(w.percent))
    : []
  const parsed = balanceAmount(snapshot.totalBalance) ?? NaN
  const value = isFinite(parsed)
    ? (isPct ? String(Math.round(parsed)) + '%' : (parsed < 0 ? MINUS : '') + symbol + Math.abs(parsed).toLocaleString(undefined, { maximumFractionDigits: 2 }))
    : pctWins.length > 0
      ? String(Math.round(pctWins[0].percent as number)) + '%'
      : '—'
  const second = pctWins.length > 1 ? pctWins[1] : null
  // 头条窗口自己的重置时刻(↻ 前缀,面板每窗一行同款):额度用尽时用户要能
  // 看到「什么时候恢复」而不是一句「已用尽」。跟头条数字同一个窗——头条
  // 缺窗时步进到第一个可读窗,重置也跟着那一个走。
  const wins = windowsOf(t, result, now)
  const firstReset = wins.length > 0 ? wins[0]!.reset : ''
  const reset = pctWins.length > 0 && firstReset !== '' ? firstReset : null
  const secondWin = wins.length > 1 ? wins[1]! : null
  const sub = secondWin !== null && second !== null
    ? '· ' + secondWin.label + ' ' + Math.round(second.percent as number) + '%' + (secondWin.reset !== '' ? ' ↻' + secondWin.reset : '')
    : null
  const tone: BalanceTone = result.status === 'stale'
    ? 'stale'
    : invalidMoneyBalance(snapshot) ? 'none' : (result.low || !snapshot.isAvailable ? 'low' : 'ok')
  // 新鲜读数不展示更新时间:轮询是静默的,手动刷新有 ✓ 反馈——时间戳只增加噪音。
  // 刷新失败时不一样:那时要说的是「显示的是几点的读数」,由 staleNote 带上(#3119)。
  // The quota line is composed from the structured windows, not from the
  // host's `note`: that string is built in the host's language, and it is the
  // one place the panel would otherwise stay monolingual. A snapshot without
  // windows carries only vendor detail, so its note passes through verbatim.
  // quotaSnapshot appends provider status after one ` · ` segment per window.
  // Re-render the windows in the active locale, but keep that non-window tail:
  // it carries Codex's limited state and Claude's extra-usage reading.
  const quotaTail = wins.length === 0
    ? []
    : snapshot.note.split(' · ').slice(snapshot.windows.length).filter((note) => note !== '')
  const quotaLine = wins.length === 0
    ? (snapshot.note !== '' ? snapshot.note : t('balance.windowsUsed'))
    : [...wins
      .filter((w) => Number.isFinite(w.percent))
      .map((w) => (w.reset === ''
        ? t('balance.windowNote', { label: w.label, percent: Math.round(w.percent as number) })
        : t('balance.windowNoteReset', { label: w.label, percent: Math.round(w.percent as number), reset: w.reset }))),
      ...quotaTail]
      .join(' · ')
  const parts = [
    snapshot.unit === 'pct' ? quotaLine : t('balance.apiBalance'),
    !isPct && balanceAmount(snapshot.grantedBalance) !== null ? t('balance.granted') + symbol + snapshot.grantedBalance : null,
    !isPct && balanceAmount(snapshot.toppedUpBalance) !== null ? t('balance.toppedUp') + symbol + snapshot.toppedUpBalance : null,
    // 用尽不再说话(kcn 反馈):配额行的进度条(100%)+重置时间自己会讲,
    // 一句「已用尽」只会把那两样顶掉。金额行没有条可讲,保留原句。
    snapshot.isAvailable || isPct ? null : t('balance.insufficient'),
    result.status === 'stale' ? staleNote(result, t, now, relativeAge) : null,
    invalidMoneyBalance(snapshot) ? t('balance.fetchFailed') : null,
  ].filter((part): part is string => part !== null)
  // 用量档位取「最紧的那个窗口」:头条只读第一个窗口时,Codex 的 5h 48%
  // 会绿着,而同一行的周 96% 已经红了。头条数字和面板里的每窗读数可以不同,
  // 但一个 provider 的整体颜色必须回答「现在最紧的那条线有多紧」。金额行没有
  // 用量语义,level 为 null,颜色仍走 tone(money low = 红)。
  const winViews: QuotaWindowView[] = wins
    .filter((w) => Number.isFinite(w.percent))
    .map((w) => ({ label: w.label, percent: Math.round(w.percent as number), reset: w.reset }))
  const tightest = winViews.reduce<QuotaWindowView | null>(
    (max, w) => (max === null || w.percent > max.percent ? w : max), null)
  const tightestPct = tightest === null
    ? (isFinite(parsed) ? Math.round(parsed) : null)
    : tightest.percent
  const level: UsedLevel | null = isPct ? _usedLevel(tightestPct, result.threshold) : null
  return {
    tone, value, sub, reset, level,
    windows: winViews,
    windowsText: winViews.map((w) => `${w.label} ${w.percent}%`).join(' · '),
    resets: [...new Set(winViews.map((w) => w.reset).filter((r) => r !== ''))],
    title: parts.join(' · '),
  }
}

/**
 * Strip host filesystem paths wrapped in parentheses from user-facing balance
 * errors (e.g. `(/root/.claude/.credentials.json)`) so neither chat replies nor
 * browser tooltips leak machine paths while keeping the actual cause intact.
 */
export function cleanBalanceMessage(message: string): string {
  // Linear scan stripping parenthesized host paths like `(/root/.claude/.credentials.json)`
  // or `(~/.claude/.credentials.json)` without regex backtracking.
  let out = ''
  let i = 0
  while (i < message.length) {
    const ch = message[i]!
    if (ch === '(' || ch === '（') {
      const close = ch === '(' ? ')' : '）'
      const end = message.indexOf(close, i + 1)
      if (end > i + 1) {
        const inner = message.slice(i + 1, end).trim()
        const hasNoSpace = !/[\s]/.test(inner)
        const isHostPath = hasNoSpace && (
          (inner.startsWith('~/') && inner.length > 2)
          || (inner.startsWith('/') && inner.indexOf('/', 1) > 1)
        )
        if (isHostPath) {
          out = out.trimEnd()
          i = end + 1
          continue
        }
      }
    }
    out += ch
    i += 1
  }
  return out.replace(/ {2,}/g, ' ').trim()
}

/**
 * What a provider row says when its refresh failed: the reason, and when the
 * reading it still shows was taken. Without the time, a five-hour-old balance
 * and a one-minute-old one read the same on the folded row, next to a quota
 * window's own reset clock (#3119). One sentence for the folded row, its hover
 * title and the open panel, so the three cannot disagree.
 */
function staleNote(result: BalanceResult, t: Translate, now: number, relativeAge: boolean): string {
  const message = result.message !== null ? cleanBalanceMessage(result.message) : null
  const asOf = result.snapshot?.asOf ? Date.parse(result.snapshot.asOf) : NaN
  if (Number.isFinite(asOf)) {
    if (relativeAge) {
      const minutes = Math.max(1, Math.round((now - asOf) / 60_000))
      return t('balance.staleMinutes', { minutes })
    }
    const time = resetStampOf(t, { resetAt: '', resetAtMs: asOf }, now)
    return message !== null && message !== ''
      ? t('panel.staleAt', { message, time })
      : t('balance.staleAt', { time })
  }
  return message !== null && message !== ''
    ? t('balance.staleWith', { message })
    : t('balance.stale')
}

/**
 * The one line a panel row says out loud when something is wrong — stale
 * reason, unconfigured key, insufficient money balance. A healthy number
 * earns no caption at all; null means silence. An exhausted quota window
 * is silence too (kcn 反馈): its 100% bar and reset stamp in the per-window
 * rows are the message; a caption would only replace them.
 */
export function _balanceNote(result: BalanceResult | null, t: Translate, now: number = Date.now(), relativeAge = false): string | null {
  if (result === null) return null
  if (!result.configured) return result.message !== null ? cleanBalanceMessage(result.message) : t('balance.unconfiguredKey')
  if (result.snapshot === null) return result.message !== null ? cleanBalanceMessage(result.message) : t('balance.fetchFailed')
  if (result.status === 'stale') return staleNote(result, t, now, relativeAge)
  if (invalidMoneyBalance(result.snapshot)) return t('balance.fetchFailed')
  if (!result.snapshot.isAvailable) {
    return result.snapshot.unit === 'pct' ? null : t('balance.insufficient')
  }
  if (result.low) {
    // threshold 是「剩余水位」(lowPct),已使用方向 = 100 − threshold。
    if (result.snapshot.unit === 'pct') {
      // With per-window lines the panel already shows which window crossed
      // the line — its label, percent and a red bar (kcn:「5h已用 周已用这些
      // 没必要重复显示,进度条都看得到」). The row's red dot and value carry
      // the warning; a caption would only repeat a line printed right below.
      // A snapshot without windows has nothing below it, so it keeps the line.
      return (result.snapshot.windows ?? []).length > 0
        ? null
        : t('balance.windowAt', { percent: 100 - result.threshold })
    }
    const symbol = result.snapshot.currency === 'USD' ? '$' : result.snapshot.currency === 'CNY' ? '¥' : ''
    return t('balance.lowMoney', { amount: symbol + result.threshold })
  }
  return null
}

/** One provider row as the chip, the foot button and the panel render it. */
export type BalanceRow = BalancesResult['providers'][number] & {
  view: ReturnType<typeof _rowDisplay>
  note: string | null
}

/** A live task queued for something another task of its agent holds (the backlog patrol yields to). */
export const queuedFor = (task: DispatchTask): boolean =>
  task.waiting === 'lock' || task.waiting === 'slot'

/**
 * Which run slot a live task holds: `SLOT=<agent>-<n>` (slots are per agent).
 * Anything else is shown verbatim under the task's own agent. (The shared
 * `slot-1..2` of the runners from before 2026-09-25, a bare number, had a
 * bucket of its own until 2026-09-27, when none was left.)
 */
export function _slotOf(task: DispatchTask): { agent: string; slot: string } | null {
  if (task.slot === '') return null
  const lane = /^([a-z][a-z0-9]*)-(\d+)$/.exec(task.slot)
  return lane ? { agent: lane[1]!, slot: lane[2]! } : { agent: task.agent, slot: task.slot }
}

export type SlotLane = { agent: string; used: number; max: number | null; tone: BalanceTone }

/**
 * Each agent's run slots, in the panel's order (providers.ts), limits.env's
 * agents and any agent seen holding one that limits.env does not name. A full lane with a task of that agent queued
 * is amber: that is the queue's reason at a glance. A host older than
 * slotLimits sends none: the lanes then come from the held slots alone,
 * without a maximum.
 */
export function _slotLanes(result: TaskQueueResult): SlotLane[] {
  const held = result.active.map(_slotOf).filter((slot): slot is NonNullable<ReturnType<typeof _slotOf>> => slot !== null)
  const limits = new Map((result.slotLimits ?? []).map((limit) => [limit.agent, limit.max] as const))
  for (const slot of held) if (!limits.has(slot.agent)) limits.set(slot.agent, -1)
  return byAgentRank([...limits].map(([agent, limit]) => ({ agent, limit }))).map(({ agent, limit }) => {
    const used = held.filter((slot) => slot.agent === agent).length
    const max = limit >= 0 ? limit : null
    const queued = result.active.some((task) => task.agent === agent && queuedFor(task))
    const tone: BalanceTone = max !== null && used >= max && queued ? 'stale' : used > 0 ? 'ok' : 'none'
    return { agent, used, max, tone }
  })
}

export function laneText(t: Translate, lane: SlotLane): string {
  return lane.max === null
    ? t('queue.laneNoMax', { agent: lane.agent, used: lane.used })
    : t('queue.lane', { agent: lane.agent, used: lane.used, max: lane.max })
}

export function durationOf(t: Translate, ms: number): string {
  const mins = Math.max(0, Math.floor(ms / 60000))
  return mins < 60
    ? t('queue.duration.minutes', { m: mins })
    : t('queue.duration.hours', { h: Math.floor(mins / 60), m: mins % 60 })
}

export function agoOf(t: Translate, ms: number): string {
  const mins = Math.max(0, Math.floor(ms / 60000))
  if (mins < 1) return t('queue.ago.now')
  if (mins < 60) return t('queue.ago.minutes', { m: mins })
  if (mins < 48 * 60) return t('queue.ago.hours', { h: Math.floor(mins / 60) })
  return t('queue.ago.days', { d: Math.floor(mins / 1440) })
}

/**
 * One live task's status phrase and its tone. One colour, one meaning:
 * 'ok' (the host's business blue) = holding its agent's lock and running,
 * 'stale' (the host's warn) = waiting for something (the lock, a slot,
 * memory, a quota reset, a retry or a scheduled resume), 'none' = neither yet (starting).
 */
export function _taskStatus(task: DispatchTask, t: Translate, now: number = Date.now(),
  windows?: ReadonlyArray<{ resetAtMs?: number | null }>): { tone: BalanceTone; text: string } {
  const stamp = (ms: number): string => resetStampOf(t, { resetAt: '', resetAtMs: ms }, now)
  const at = (key: string, ms: number | null): string => ms === null
    ? t(key + 'NoTime')
    : t(key, { time: stamp(ms) })
  if (task.cancelling) return { tone: 'none', text: t('queue.state.cancelling') }
  switch (task.waiting) {
    case 'lock': return {
      tone: 'stale',
      text: task.position ? t('queue.wait.lockAt', { agent: task.agent, n: task.position }) : t('queue.wait.lock', { agent: task.agent }),
    }
    case 'slot': return { tone: 'stale', text: t('queue.wait.slot', { agent: task.agent }) }
    case 'memory': return { tone: 'stale', text: t('queue.wait.memory') }
    case 'quota': {
      // Two facts, both shown (never one standing in for the other): when the runner wakes, and
      // the provider window's reset it waits for — the one that resets last at or before the wake.
      if (task.wakeAtMs === null || windows === undefined) return { tone: 'stale', text: at('queue.wait.quota', task.wakeAtMs) }
      const wake = task.wakeAtMs
      const resets = windows.map((w) => w.resetAtMs ?? null)
        .filter((ms): ms is number => ms !== null && ms <= wake + 60000 && wake - ms < 6 * 3600000)
      if (resets.length === 0) return { tone: 'stale', text: t('queue.wait.quotaNoWindow', { time: stamp(wake) }) }
      const reset = Math.max(...resets)
      return { tone: 'stale', text: t('queue.wait.quotaBoth', { time: stamp(wake), reset: stamp(reset), pad: Math.max(0, Math.round((wake - reset) / 60000)) }) }
    }
    case 'retry': return { tone: 'stale', text: at('queue.wait.retry', task.wakeAtMs) }
    case 'later': return {
      tone: 'stale',
      text: task.wakeAtMs === null
        ? t('queue.wait.laterNoTime')
        : t('queue.wait.later', { time: clockOf(task.wakeAtMs, now) }),
    }
    default: break
  }
  const slot = _slotOf(task)
  if (slot === null) return { tone: 'none', text: t('queue.state.starting') }
  // One slot per agent: the group header already says whose it is.
  return { tone: 'ok', text: slot.slot === '1' ? t('queue.state.running') : t('queue.state.runningSlot', { slot: slot.slot }) }
}

/** Keep the runner's execution verdict and the model's report in separate, named slots. */
export function executionText(state: string, t: Translate): string {
  const key = ({ ok: 'ok', partial: 'ok', unverified: 'ok', failed: 'failed', cancelled: 'cancelled',
    timeout: 'timeout', blocked: 'blocked', quota: 'quota', queued: 'queued' } as Record<string, string>)[state] ?? 'unknown'
  return t('queue.execution.' + key)
}

export function reportText(outcome: string, t: Translate, executionState = 'ok'): string {
  if (outcome === 'DONE' && !['ok', 'partial', 'unverified'].includes(executionState)) return t('queue.report.claimedDone')
  const key = ['DONE', 'PARTIAL', 'BLOCKED'].includes(outcome) ? outcome : 'unknown'
  return t('queue.report.' + key)
}

/**
 * An ended task's tone. Done is not blue (blue means running now) and not a
 * dot at all: ended rows speak in words. Not-done amber, failed red.
 */
export function endedTone(task: DispatchTask): BalanceTone {
  if (task.state === 'failed' || task.state === 'timeout') return 'low'
  if (['partial', 'unverified', 'blocked', 'quota'].includes(task.state)
    || (task.state === 'ok' && task.outcome !== 'DONE') || task.outcome === 'BLOCKED') return 'stale'
  return 'none'
}

export function patrolPhraseOf(result: TaskQueueResult, t: Translate, now: number): string {
  const patrol = result.patrol
  if (patrol.phase === 'waiting' && patrol.untilMs !== null) {
    return t('queue.patrol.waitingUntil', { time: resetStampOf(t, { resetAt: '', resetAtMs: patrol.untilMs }, now) })
  }
  return t('queue.patrol.' + patrol.phase)
}

/** The ops entry answered, and its installed copy is the repository's. '' when fine, else why not. */
export function opsProblem(result: TaskQueueResult, t: Translate): string {
  const ops = result.ops
  if (ops === undefined) return ''
  if (!ops.available) return t('queue.ops.missing', { error: ops.error })
  if (ops.repoVersion !== '' && ops.version !== ops.repoVersion) return t('queue.ops.skew', { host: ops.version, repo: ops.repoVersion })
  return ''
}

/**
 * The chip's headline, the host badge's two parts: the label, and a count
 * (running · queued) at the trailing edge. No n/max: slots are per agent, so a
 * free slot of one agent is no room for another's task — the per-agent lanes
 * are in the title and on each group of the panel. The glyph badge carries
 * the one tone that matters most: red when the read failed, amber when a task
 * waits, blue when something runs.
 */
export function _queueHeadline(result: TaskQueueResult, t: Translate, now: number = Date.now()): { tone: BalanceTone; value: string; sub: string; busy: boolean; title: string } {
  const queued = result.active.filter(queuedFor).length
  // Only patrol admission waits for memory: a reason of its own, not a queue behind a task.
  const memory = result.active.filter((task) => task.waiting === 'memory').length
  const quota = result.active.filter((task) => task.waiting === 'quota').length
  // A retry back-off holds nothing either, but it is still a live task waiting (#1772).
  const retry = result.active.filter((task) => task.waiting === 'retry').length
  const later = result.active.filter((task) => task.waiting === 'later').length
  // Every kind of wait is counted on the row itself (a retry back-off hidden from it was #1772);
  // the patrol phase is context, so it lives in the title and the panel.
  const waits = [
    queued > 0 ? t('queue.queued', { n: queued }) : null,
    memory > 0 ? t('queue.memoryWait', { n: memory }) : null,
    quota > 0 ? t('queue.quotaWait', { n: quota }) : null,
    retry > 0 ? t('queue.retryWait', { n: retry }) : null,
    later > 0 ? t('queue.laterWait', { n: later }) : null,
  ].filter((part): part is string => part !== null)
  const parts = [...waits, patrolPhraseOf(result, t, now)]
  const value = result.active.length === 0 ? t('queue.idle') : t('queue.running', { n: result.running })
  const slots = _slotLanes(result).map((lane) => laneText(t, lane)).join(' · ')
  const tone: BalanceTone = result.status === 'stale' || result.status === 'failed'
    ? 'low'
    : waits.length > 0 ? 'stale' : result.running > 0 ? 'ok' : 'none'
  const ops = result.ops?.available ? t('queue.ops.version', { v: result.ops.version }) : ''
  return {
    tone, value, sub: waits.join(' · '), busy: queued > 0,
    title: [t('queue.name'), value, slots, parts.join(' · '), opsProblem(result, t) || ops]
      .filter((part) => part !== '').join(' · '),
  }
}

/** Executor names as their makers write them. */
export const AGENT_LABELS: Record<string, string> = { claude: 'Claude Code', codex: 'Codex', opencode: 'OpenCode', agy: 'Antigravity', mcode: 'MiniMax Code' }

export const _agentLabel = (agent: string): string => AGENT_LABELS[agent] ?? agent

/**
 * The model layer, read off the model id itself (never a hand-kept model
 * list), as its maker names it in full: `claude-opus-5-5` → Claude Opus 5.5 ·
 * `claude-haiku-4-5-20251001` → Claude Haiku 4.5 · `gpt-6-sol` → GPT-6 Sol ·
 * `opencode/nemotron-3-ultra-free` → Nemotron 3 Ultra. No letter tile in
 * front (kcn, 2026-09-27: the two-letter stand-in was noise); the room goes
 * to the whole name.
 */
export function _modelView(id: string): { label: string; family: string } {
  if (id === '') return { label: '—', family: '' }
  const bare = id.includes('/') ? id.slice(id.lastIndexOf('/') + 1) : id
  const title = (word: string): string => word.charAt(0).toUpperCase() + word.slice(1)
  const claude = /^claude-([a-z]+)(?:-(\d+))?(?:-(\d{1,2}))?(?:-\d{8})?$/.exec(bare)
  if (claude) {
    const version = [claude[2], claude[3]].filter(Boolean).join('.')
    return { label: 'Claude ' + title(claude[1]!) + (version ? ' ' + version : ''), family: 'claude' }
  }
  const gpt = /^gpt-([\d.]+)(?:-([a-z]+))?$/.exec(bare)
  if (gpt) return { label: 'GPT-' + gpt[1] + (gpt[2] ? ' ' + title(gpt[2]) : ''), family: 'gpt' }
  if (/^[a-z]+$/.test(bare) && !id.includes('/')) return { label: title(bare), family: bare }
  const words = bare.replace(/-(free|contributor)(?=-|$)/g, '').split('-').filter((word) => word !== '')
  const label = words.map((word) => /^[a-z]/.test(word) ? title(word) : word).join(' ')
  return { label, family: words[0] ?? bare }
}

/** "Opus 5.5 · high", with the model the task will run on while it waits and the one it ran on after. */
export function modelLine(task: DispatchTask, _live: boolean): { model: string; effort: string; fallback: boolean } {
  const requested = task.modelRequested ?? task.model
  // MODEL_USED is written before the first attempt too (the default), so it only says what ran
  // once an attempt has: a task cancelled while queued never "switched" anything.
  const ran = task.attempts > 0 && (task.modelUsed ?? '') !== ''
  const used = ran ? task.modelUsed ?? '' : ''
  const model = ran ? used : requested || task.model
  const effort = (ran ? task.effortUsed : '') || task.effortRequested || ''
  return { model, effort, fallback: ran && requested !== '' && used !== requested }
}

/**
 * The notification layer: one receipt mark per channel the task asked for,
 * the channel's glyph followed by what its receipt says. Delivered = the
 * runner's NOTIFIED list (`openclaw message send` returned success for that
 * leg), failed = NOTIFY_FAILED, unknown = the task asked for the channel but
 * result.env holds no receipt for it (a runner older than the receipts, or a
 * leg that never ran). Colour is only the paint: the mark's glyph (✓ ✕ ?)
 * and its words say the same thing, and a mark is green only because a
 * receipt says so — never inferred from the task's own state.
 */
export type ReceiptState = 'sent' | 'failed' | 'unknown' | 'planned'

export function _notifyState(task: DispatchTask, ch: string, live: boolean): ReceiptState {
  if ((task.notifyFailed ?? []).includes(ch)) return 'failed'
  if ((task.notified ?? []).includes(ch)) return 'sent'
  return live ? 'planned' : 'unknown'
}

export function notifyChannels(task: DispatchTask): string[] {
  return [...new Set([...(task.notify ?? []), ...(task.notified ?? []), ...(task.notifyFailed ?? [])])]
}

/**
 * A state's ROLE (2026-09-28 redesign, kcn: 「都是灰色 chip 没有区分度」). A role
 * is a colour AND a bed AND a glyph AND its word, so it survives a dark
 * theme and a greyscale screen: fill vs outline vs dashed edge, and a shape
 * per role. The colours are the host's role tokens (styles.module.css
 * `--tq-run|wait|bad` and the panel's text roles), nothing plugin-picked.
 *
 *   run       blue, filled bed, solid dot      holds its slot and runs
 *   queue     blue, outlined, ring             in line for its agent's lock or a slot
 *   sleep     amber, filled bed, moon          asleep until a quota window resets
 *   wait      amber, outlined, hourglass       any other wait (memory, retry, starting)
 *   done      neutral bed, check               ended, and the model reported done
 *   partial   amber, filled bed, half disc     ended but the work is not done (partial, blocked, no quota)
 *   fail      red, filled bed, cross           execution failed or timed out
 *   off       neutral, outlined, bar           cancelled / not running (patrol between rounds)
 *   unknown   neutral, dashed, question mark   nothing recorded to judge by
 *   fallback  amber, outlined, return arrow    ran on a fallback model (a mark on the model line)
 *
 * Done is deliberately NOT green: it rests on the model's own report. The one
 * green on a row is a delivery receipt (renderNotifyIcons).
 */
export type StateRole = 'run' | 'queue' | 'sleep' | 'wait' | 'done' | 'partial' | 'fail' | 'off' | 'unknown' | 'fallback'

export type GlyphPart = { d: string; paint: 'fill' | 'stroke' }

export const STATE_ROLES: Record<StateRole, { bed: 'fill' | 'edge' | 'dashed'; glyph: readonly GlyphPart[] }> = {
  run: { bed: 'fill', glyph: [{ d: 'M5 2a3 3 0 1 1 0 6a3 3 0 1 1 0-6Z', paint: 'fill' }] },
  queue: { bed: 'edge', glyph: [{ d: 'M5 2.2a2.8 2.8 0 1 1 0 5.6a2.8 2.8 0 1 1 0-5.6Z', paint: 'stroke' }] },
  sleep: { bed: 'fill', glyph: [{ d: 'M6.6 1.8A3.4 3.4 0 1 0 8.4 7.6A2.8 2.8 0 0 1 6.6 1.8Z', paint: 'fill' }] },
  wait: { bed: 'edge', glyph: [{ d: 'M2.8 1.8H7.2M2.8 8.2H7.2M3.4 1.8C3.4 4 6.6 4 6.6 5S3.4 6 3.4 8.2M6.6 1.8C6.6 4 3.4 4 3.4 5S6.6 6 6.6 8.2', paint: 'stroke' }] },
  done: { bed: 'fill', glyph: [{ d: 'M2.3 5.2L4.2 7.1L7.8 3', paint: 'stroke' }] },
  partial: { bed: 'fill', glyph: [{ d: 'M5 2.2a2.8 2.8 0 1 1 0 5.6a2.8 2.8 0 1 1 0-5.6Z', paint: 'stroke' }, { d: 'M5 2.2A2.8 2.8 0 0 0 5 7.8Z', paint: 'fill' }] },
  fail: { bed: 'fill', glyph: [{ d: 'M2.8 2.8L7.2 7.2M7.2 2.8L2.8 7.2', paint: 'stroke' }] },
  off: { bed: 'edge', glyph: [{ d: 'M2.6 5H7.4', paint: 'stroke' }] },
  unknown: { bed: 'dashed', glyph: [{ d: 'M3.5 3.6a1.6 1.6 0 1 1 2.2 1.5C5.2 5.3 5 5.6 5 6.1M5 7.9V8', paint: 'stroke' }] },
  fallback: { bed: 'edge', glyph: [{ d: 'M7.6 5.6A2.7 2.7 0 1 1 6.9 2.9M7.4 1.4V3.3H5.5', paint: 'stroke' }] },
}

export type SlotChip = { text: string; role: StateRole; title?: string }

/** A BalanceTone (the dots, the rail badge) as the role it means. */
export const TONE_ROLE: Record<BalanceTone, StateRole> = { ok: 'run', stale: 'wait', low: 'fail', none: 'off' }

/**
 * An ended task's (or round's) ONE state: the runner's verdict and the
 * model's report folded into the role that most needs the reader. Both axes
 * stay readable: the chip's title says both, the detail layer shows both.
 */
export function _endedState(state: string, outcome: string, t: Translate): SlotChip {
  const title = executionText(state, t) + (outcome === '' && state !== 'ok' ? '' : ' · ' + reportText(outcome, t, state))
  const word = state === 'failed' ? 'failed' : state === 'timeout' ? 'timeout' : state === 'cancelled' ? 'cancelled'
    : state === 'queued' ? 'notStarted' : state === 'quota' ? 'quota' : state === 'blocked' || outcome === 'BLOCKED' ? 'blocked'
      : !['ok', 'partial', 'unverified'].includes(state) ? 'unknown'
        : outcome === 'DONE' ? 'done' : outcome === 'PARTIAL' ? 'partial' : 'noReport'
  const role: StateRole = ({ failed: 'fail', timeout: 'fail', cancelled: 'off', notStarted: 'off', quota: 'partial', blocked: 'partial',
    done: 'done', partial: 'partial', noReport: 'unknown', unknown: 'unknown' } as Record<string, StateRole>)[word]!
  return { text: t('queue.verdict.' + word), role, title }
}

/**
 * THE row grid (2026-09-28 redesign, kcn: 「很多地方都没有对齐显示导致 chip 过多显示杂乱」).
 * Every line of the open panel — a source's head, a section head, a live
 * task, an ended task, a patrol round — sits on the same five tracks
 * (styles.module.css `--tq-grid`), and every fact has ONE fixed cell:
 *
 *            lead   when       took       rest        aside
 *   line 1   glyph  name ─────────────────────────   state chip | value
 *   line 2          model (+ fallback mark) ───────   receipts | tries
 *   line 3          when       took                    cost
 *
 * `when`, `took` and `aside` are fixed widths, so a time, a duration, a cost,
 * a state are on one vertical line in every row that has them; a row without
 * a fact leaves its cell empty, never shifts the next one in. A head
 * (source/section) has a caption line in line 2 instead of facts.
 *
 * RESIDENT_CHIPS: a row carries at most ONE chip, its state. Everything else
 * is words in a fixed cell or a mark (receipts, fallback). What has no cell
 * here is not squeezed in, wrapped or ellipsised: it lives in the detail layer
 * one tap away (the report axis on its own, attempts' budget, the first queue
 * wait, the patrol tag, the session). ROW_KINDS says which facts each kind
 * shows; FACT_CELL where each one sits; the spec checks every rendered row
 * against both, and that no row has a second chip.
 */
export const FACT_ORDER = ['model', 'filed', 'tries', 'receipt', 'when', 'took', 'cost'] as const

export type FactSlot = typeof FACT_ORDER[number]

export type RowKind = 'source' | 'head' | 'task' | 'ended' | 'round'

export const RESIDENT_CHIPS = 1

/** Each fact's one cell: its line and its track (styles.module.css places `[data-tq-fact=…]` accordingly). */
export const FACT_CELL: Record<FactSlot, { line: 2 | 3; track: 'main' | 'full' | 'when' | 'took' | 'aside' }> = {
  model: { line: 2, track: 'main' },
  filed: { line: 2, track: 'full' },
  tries: { line: 2, track: 'aside' },
  receipt: { line: 2, track: 'aside' },
  when: { line: 3, track: 'when' },
  took: { line: 3, track: 'took' },
  cost: { line: 3, track: 'aside' },
}

export const ROW_KINDS: Record<RowKind, { lead: boolean; value: boolean; facts: readonly FactSlot[] }> = {
  // A provider/agent: the sidebar's folded line, and the same line heading its group in the panel.
  source: { lead: true, value: true, facts: [] },
  // A section of the panel (what just ended, patrol).
  head: { lead: true, value: false, facts: [] },
  // Every row fills the shared lead track; a task repeats its executor for scanning within a group.
  task: { lead: true, value: false, facts: ['model', 'tries', 'when', 'took', 'cost'] },
  // Ended tasks are listed across agents, so each carries its executor.
  ended: { lead: true, value: false, facts: ['model', 'receipt', 'when', 'took', 'cost'] },
  // A round uses the patrol section's glyph, just as an ended task carries its executor. Its line 2
  // is what it routed through the filing gate (issues with their severity, digest, comments).
  round: { lead: true, value: false, facts: ['filed', 'when', 'took'] },
}

/** A fact: its words, what a reader hears (the words with their unit), and a voice when it is a warning. */
export type Fact = {
  text: string; said?: string; title?: string; voice?: 'warn' | 'quiet'
  /** Filing evidence: words/links, not additional state chips. Same text in chat. */
  parts?: Array<{ text: string; severity?: string; href?: string }>
  /** A mark after the words: the fallback model's return arrow (a role glyph, drawn by the renderer). */
  mark?: { role: StateRole; text: string; title: string } | null
  /** Delivery receipts, one per channel, in place of words (the renderer draws each channel's glyph). */
  receipts?: Array<{ ch: string; state: ReceiptState }> | null
}

/** What the lead track shows: an executor, a section, or a source's own glyph. Drawn by the renderer. */
export type RowLead = { agent: string; size?: number } | { section: 'recent' | 'patrol' } | { source: PanelSource }

export type RowView = {
  kind: RowKind
  key: string
  lead?: RowLead | null
  name: string
  value?: {
    text: string; tone: BalanceTone; level: UsedLevel | null; unit?: string
    /** The folded line's shorter measure word: money says balance; quota relies on the window label. */
    foldedUnit?: string
    /** Every readable window, in the snapshot's order; the folded line prints them all. */
    windows?: QuotaWindowView[]
    /** The same windows on one line (`5h 48% · 周 96%`), localized. */
    windowsText?: string
    /** Each window's reset stamp, in the same order (only the folded line prints them). */
    resets?: string[]
    /** The refresh failed; the folded line says so next to the reading. */
    stale?: boolean
  } | null
  /** True for the sidebar's folded line (not the panel's head); it prints all windows and their resets. */
  folded?: boolean
  state: SlotChip | null
  facts: Partial<Record<FactSlot, Fact | null>>
  /** A head's line 2: what the source is (plan · slots · pool) or what a section is doing. Words, never chips. */
  caption?: Array<{ text: string; voice?: 'warn'; title?: string }>
  /** Opens the detail layer; a row without one is not a button. */
  open?: () => void
  attrs?: Record<string, string | undefined>
}

/** A clock for a fixed cell: "19:40" today, "10/4 19:40" another day. */
export function clockOf(ms: number, now: number): string {
  const d = new Date(ms)
  const n = new Date(now)
  const hm = String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0')
  return d.toDateString() === n.toDateString() ? hm : `${d.getMonth() + 1}/${d.getDate()} ${hm}`
}

/**
 * A live task's state chip: the short word (the group head already names the
 * agent), its role, and the whole phrase (_taskStatus: which lock, the wake
 * and the window it waits for) as the chip's title. A wake time is the 'when'
 * cell, where an ended task keeps when it ended.
 */
export function _taskState(task: DispatchTask, t: Translate, now: number = Date.now(),
  windows?: ReadonlyArray<{ resetAtMs?: number | null }>): { chip: SlotChip; when: Fact | null } {
  const status = _taskStatus(task, t, now, windows)
  const stamp = (ms: number): string => resetStampOf(t, { resetAt: '', resetAtMs: ms }, now)
  // The when cell: the wake of a sleeping task, else when it started (or joined the queue).
  const since = task.startedAtMs ?? task.queuedAtMs
  const when: Fact | null = (task.waiting === 'quota' || task.waiting === 'retry' || task.waiting === 'later') && task.wakeAtMs !== null
    ? { text: clockOf(task.wakeAtMs, now), said: t('queue.fact.wakes', { time: stamp(task.wakeAtMs) }), voice: 'warn' }
    : since != null ? { text: clockOf(since, now), said: t(_slotOf(task) === null ? 'queue.fact.queuedAt' : 'queue.fact.startedAt', { time: stamp(since) }) } : null
  const slot = _slotOf(task)
  const word = task.cancelling ? 'cancelling'
    : task.waiting === 'lock' ? (task.position ? 'queuedAt' : 'queued')
      : task.waiting === 'slot' ? 'slot' : task.waiting === 'memory' ? 'memory'
        : task.waiting === 'quota' ? 'quota' : task.waiting === 'retry' ? 'retry'
          : task.waiting === 'later' ? 'later'
            : slot === null ? 'starting' : slot.slot === '1' ? 'running' : 'runningSlot'
  const role: StateRole = word === 'running' || word === 'runningSlot' ? 'run'
    : word === 'queued' || word === 'queuedAt' || word === 'slot' ? 'queue'
      : word === 'quota' ? 'sleep' : word === 'cancelling' ? 'off' : 'wait'
  return { chip: { text: t('queue.tag.' + word, { n: task.position ?? 0, slot: slot?.slot ?? '' }), role, title: status.text }, when }
}

/** The model cell: the full model name and effort, and the fallback mark when it ran on another model. */
export function modelFact(task: DispatchTask, live: boolean, t: Translate): Fact | null {
  const m = modelLine(task, live)
  if (m.model === '') return null
  const label = _modelView(m.model).label
  const redundantEffort = m.effort !== ''
    && new RegExp('(?:^|[\\s-])' + m.effort.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '$', 'i').test(label)
  const text = label + (m.effort && !redundantEffort ? ' · ' + m.effort : '')
  const requested = task.modelRequested ?? ''
  return {
    text, title: m.model,
    said: text + (m.fallback ? ' · ' + t('queue.fallbackTitle', { requested: _modelView(requested).label }) : ''),
    mark: m.fallback ? { role: 'fallback', text: t('queue.fallbackMark'), title: t('queue.fallbackTitle', { requested: _modelView(requested).label }) } : null,
  }
}

/** The cost cell: the API-price estimate, 'free', or '—' when the model has no price row (title says which). */
export function costFact(task: DispatchTask, t: Translate, live: boolean): Fact | null {
  const cost = _costOf(task)
  if (cost === null) return null
  const legend = t('queue.chip.cost') + (live ? ' · ' + t('queue.d.costLive') : '')
  return cost.kind === 'unpriced'
    ? { text: '—', said: t('queue.chip.unpriced'), title: t('queue.chip.unpriced') + ' · ' + legend, voice: 'quiet' }
    : { text: cost.kind === 'free' ? t('queue.chip.free') : cost.short, said: legend + ' ' + cost.short, title: legend }
}

/** A live task as a row: state chip; model, tries; when it wakes, how long, cost so far. */
export function taskRow(task: DispatchTask, t: Translate, now: number, open: (id: string) => void,
  windows?: ReadonlyArray<{ resetAtMs?: number | null }>): RowView {
  const state = _taskState(task, t, now, windows)
  const since = task.queuedAtMs ?? task.startedAtMs
  const running = _slotOf(task) !== null
  const tries = [task.attempts > 1 ? t('queue.attempt', { n: task.attempts }) : null, task.stalls ? t('queue.stalls', { n: task.stalls }) : null]
    .filter((part): part is string => part !== null)
  return {
    kind: 'task',
    key: task.id,
    lead: { agent: task.agent, size: 12 },
    name: task.name,
    state: state.chip,
    facts: {
      model: modelFact(task, true, t),
      tries: tries.length === 0 ? null : { text: tries.join(' · '), voice: task.stalls ? 'warn' : undefined },
      when: state.when,
      took: since == null ? null
        : { text: durationOf(t, now - since), said: t(running ? 'queue.chip.elapsed' : 'queue.chip.waiting', { time: durationOf(t, now - since) }) },
      cost: costFact(task, t, true),
    },
    open: () => { open(task.id) },
    attrs: { 'data-tq-task': task.id, 'data-tq-waiting': task.waiting },
  }
}

/** An ended task as a row: its one verdict; model and receipts; when, how long, what it cost. */
export function endedRow(task: DispatchTask, t: Translate, now: number, open: (id: string) => void): RowView {
  const stamp = (ms: number): string => resetStampOf(t, { resetAt: '', resetAtMs: ms }, now)
  return {
    kind: 'ended',
    key: task.id,
    lead: { agent: task.agent, size: 12 },
    name: task.name,
    state: _endedState(task.state, task.outcome, t),
    facts: {
      model: modelFact(task, false, t),
      receipt: notifyChannels(task).length === 0 ? null : { text: '', receipts: notifyChannels(task).map((ch) => ({ ch, state: _notifyState(task, ch, false) })),
        said: notifyChannels(task).map((ch) => t('queue.notify.' + _notifyState(task, ch, false), { ch: t('queue.ch.' + ch) })).join(' · ') },
      when: task.updatedAtMs === null ? null : { text: agoOf(t, now - task.updatedAtMs), title: t('queue.d.endedAt') + ' ' + stamp(task.updatedAtMs) },
      took: task.startedAtMs === null || task.updatedAtMs === null ? null
        : { text: durationOf(t, task.updatedAtMs - task.startedAtMs), said: t('queue.chip.took', { time: durationOf(t, task.updatedAtMs - task.startedAtMs) }) },
      cost: costFact(task, t, false),
    },
    open: () => { open(task.id) },
    attrs: { 'data-tq-task': task.id, 'data-tq-waiting': '' },
  }
}

/**
 * What a round routed through the filing gate, from the third `/` field patrol.sh writes
 * (`P1#2240 P2#2241 +2 digest +1 comment`, 2026-10-01): each issue with its severity, how many
 * findings went to the digest, how many were added to an issue on the same root cause. A P0 is
 * said as a warning. Null when the round filed nothing (or ran before the field existed).
 */
export function roundFiled(filed: string, t: Translate): Fact | null {
  const issues = [...filed.matchAll(/\b(P[0-3])#(\d+)/g)].map((m) => ({ sev: m[1]!, n: m[2]! }))
  const digest = Number(/\+(\d+) digest\b/.exec(filed)?.[1] ?? 0)
  const comment = Number(/\+(\d+) comment\b/.exec(filed)?.[1] ?? 0)
  const candidate = Number(/\+(\d+) candidate\b/.exec(filed)?.[1] ?? 0)
  const parts: NonNullable<Fact['parts']> = [
    ...(issues.length > 0 ? [{ text: t('queue.round.issueCount', { n: issues.length }) }] : []),
    ...issues.map(({ sev, n }) => ({ text: `${sev} #${n}`, severity: sev, href: `https://github.com/KCNyu/clawock/issues/${n}` })),
    ...(digest > 0 ? [{ text: t('queue.round.digest', { n: String(digest) }) }] : []),
    ...(comment > 0 ? [{ text: t('queue.round.comment', { n: String(comment) }) }] : []),
    ...(candidate > 0 ? [{ text: t('queue.round.candidate', { n: String(candidate) }) }] : []),
  ]
  if (parts.length === 0) return null
  return {
    text: parts.map((part) => part.text).join(' · '),
    parts,
    said: t('queue.round.filed', { what: parts.map((part) => part.text).join(', ') }),
    title: filed,
    voice: issues.some(({ sev }) => sev === 'P0') ? 'warn' : undefined,
  }
}

/** A finished patrol round as a row (rounds.tsv: `[preempted:|yielded:]STATE[/OUTCOME[/FILED]]`). */
export function roundRow(round: PatrolRound, t: Translate, now: number): RowView {
  const how = /^(preempted|yielded):/.exec(round.result)?.[1] ?? ''
  const [state = '', outcome = '', filed = ''] = round.result.slice(how === '' ? 0 : how.length + 1).split('/')
  const ended = localStampMs(round.endedAt)
  return {
    kind: 'round',
    key: 'round-' + round.endedAt + round.round,
    lead: { section: 'patrol' },
    name: round.axis === '' ? round.round : t('queue.round.name', { round: round.round, axis: round.axis }),
    state: how === 'preempted' ? { text: t('queue.round.preempted'), role: 'partial', title: round.result }
      : how === 'yielded' ? { text: t('queue.round.yielded'), role: 'off', title: round.result }
        : { ..._endedState(state, outcome, t), title: round.result },
    facts: {
      filed: roundFiled(filed, t),
      model: round.model === undefined || round.model === '' ? null : {
        text: (round.agent === undefined || round.agent === '' || round.model.startsWith(round.agent + '/') ? '' : round.agent + ' · ') + round.model,
        title: round.task === undefined || round.task === '' ? round.model : round.task,
      },
      when: ended === null ? null : { text: agoOf(t, now - ended), title: t('queue.d.endedAt') + ' ' + round.endedAt },
      took: round.seconds === null ? null : { text: durationOf(t, round.seconds * 1000), said: t('queue.chip.took', { time: durationOf(t, round.seconds * 1000) }) },
    },
    attrs: { 'data-tq-round': round.round },
  }
}

/** A task the queue may reorder: waiting for the lock, current runner, not patrol, not protected. */
export const reorderable = (task: DispatchTask): boolean =>
  task.waiting === 'lock' && !task.patrol && !task.protected && (task.runnerApi ?? 1) >= 2

/** Live tasks of one agent in the order they hold / will take its lock. */
export function groupOrder(tasks: DispatchTask[], queue: AgentQueue | undefined): DispatchTask[] {
  const rank = (task: DispatchTask): number => {
    if (task.slot !== '' || (queue?.holder === task.id)) return 0
    const at = queue?.order.indexOf(task.id) ?? -1
    return at >= 0 ? 1 + at : 1000
  }
  return [...tasks].sort((a, b) => rank(a) - rank(b) || (a.queuedAtMs ?? a.startedAtMs ?? 0) - (b.queuedAtMs ?? b.startedAtMs ?? 0))
}

// ---- The provider panel (2026-09-27): quota and queue as one cell -------------------------

/** One line of the fused cell: a provider, an agent, or both joined (see providers.ts). */
export type PanelSource = {
  /** Stable key: the provider id, else the agent id. */
  key: string
  label: string
  join: ProviderJoin | null
  provider: BalancesResult['providers'][number] | null
  agent: string | null
}

/**
 * The panel's sources in providers.ts's order (sourceRank: the paid,
 * exclusive allowances first, the free pool last, anything without a row
 * among the paid ones). A joined row with a dispatch agent renders with its
 * queue; an agent the queue reports that no row names gets a line of its own;
 * a provider without an agent renders when the balance answer has it. Agent
 * rows need a dispatcher (C3 ②: without one only providers render); a
 * provider row needs its provider.
 */
export function _panelSources(providers: BalancesResult['providers'], queue: TaskQueueResult | null): PanelSource[] {
  const dispatcher = queue !== null && queue.available
  const agents = dispatcher ? new Set([...(queue.slotLimits ?? []).map((l) => l.agent), ...queue.active.map((t) => t.agent)]) : new Set<string>()
  const byId = new Map(providers.map((row) => [row.provider, row] as const))
  const out: PanelSource[] = []
  const placed = new Set<string>()
  for (const join of PROVIDER_JOIN) {
    const provider = join.provider === null ? null : byId.get(join.provider) ?? null
    if (join.agent === null ? provider === null : provider === null && !dispatcher) continue
    if (join.agent === 'agy' && provider === null && !agents.has(join.agent)) continue
    const key = join.provider ?? join.agent!
    out.push({ key, label: provider?.label ?? _agentLabel(join.agent ?? key), join, provider, agent: dispatcher ? join.agent : null })
    placed.add(key)
  }
  if (dispatcher) {
    for (const agent of agents) {
      if (agent === '' || placed.has(agent) || PROVIDER_JOIN.some((j) => j.agent === agent)) continue
      out.push({ key: agent, label: _agentLabel(agent), join: null, provider: null, agent })
      placed.add(agent)
    }
  }
  for (const provider of providers) {
    if (placed.has(provider.provider)) continue
    out.push({ key: provider.provider, label: provider.label, join: null, provider, agent: null })
  }
  return out.map((source, at) => ({ source, at, rank: sourceRank({ provider: source.provider?.provider ?? source.join?.provider, agent: source.agent ?? source.join?.agent }) }))
    .sort((a, b) => a.rank - b.rank || a.at - b.at)
    .map(({ source }) => source)
}

/** Where the free pool is: the model the latest opencode task used, and the next one in file order. */
export function _poolPosition(result: TaskQueueResult | null): { current: string; next: string; fromOrder: boolean } | null {
  const pool = result?.opencodePool ?? []
  const tasks = [...(result?.active ?? []), ...(result?.recent ?? [])].filter((task) => task.agent === 'opencode')
  const latest = tasks.find((task) => (task.modelUsed ?? '') !== '' && task.attempts > 0)
  const used = latest?.modelUsed ?? ''
  if (pool.length === 0) return used === '' ? null : { current: used, next: '', fromOrder: false }
  const at = pool.indexOf(used)
  if (at < 0) return { current: pool[0]!, next: pool[1] ?? pool[0]!, fromOrder: true }
  return { current: used, next: pool[(at + 1) % pool.length]!, fromOrder: false }
}

/**
 * A queue's state chip, the same on the folded line and on its group's head:
 * the ONE state that most needs the reader, with its count — asleep on quota,
 * then queued behind the lock or a slot, then another wait, then running. A
 * wait outranks running because a queue implies its holder runs. Idle is no
 * chip at all. `text` is every count (the line's aria-label and title).
 */
export function _queueState(t: Translate, tasks: DispatchTask[]): { text: string; chip: SlotChip | null } {
  const run = tasks.filter((task) => task.slot !== '').length
  const queued = tasks.filter(queuedFor).length
  const quota = tasks.filter((task) => task.waiting === 'quota').length
  const other = tasks.filter((task) => task.waiting === 'retry' || task.waiting === 'memory' || task.waiting === 'later').length
  const parts: Array<[string, number, StateRole]> = [
    ['panel.q.quota', quota, 'sleep'], ['panel.q.queued', queued, 'queue'], ['panel.q.wait', other, 'wait'], ['panel.q.run', run, 'run'],
  ]
  const present = parts.filter(([, n]) => n > 0)
  const text = present.length === 0 ? t('panel.q.idle') : present.map(([key, n]) => t(key, { n })).join(' · ')
  const top = present[0]
  return { text, chip: top === undefined ? null : { text: t(top[0], { n: top[1] }), role: top[2], title: text } }
}

/**
 * A source's value column: the allowance headline (used % of the first
 * window, or the balance) and its tone; for the free pool, "free" — where
 * the rotation stands is a fact of its group. `reset` (the headline window's,
 * resetStampOf) is read out in the line's label; the clocks themselves are
 * drawn once, on the group's window bars.
 */
export function sourceReading(source: PanelSource, row: BalanceRow | undefined, queue: TaskQueueResult | null, t: Translate): {
  value: string; reset: string | null; tone: BalanceTone; level: UsedLevel | null
  windows: QuotaWindowView[]; windowsText: string; resets: string[]; title: string
} {
  if (row !== undefined) return {
    value: row.view.value,
    reset: row.view.reset === null ? null : '↻ ' + row.view.reset,
    tone: row.view.tone,
    level: row.view.level,
    windows: row.view.windows,
    windowsText: row.view.windowsText,
    resets: row.view.resets,
    title: row.view.title,
  }
  if (source.join?.kind === 'pool') {
    const pos = _poolPosition(queue)
    const size = queue?.opencodePool?.length ?? 0
    return { value: t('panel.free'), reset: null, tone: 'none', level: null, windows: [], windowsText: '', resets: [],
      title: (pos === null ? t('panel.poolUnread') : t('panel.pool', { current: pos.current, next: pos.next || '—' }) + (pos.fromOrder ? t('panel.poolOrder') : ''))
        + (size > 1 ? ' · ' + t('panel.poolSwap', { n: size }) : '') }
  }
  return { value: '—', reset: null, tone: 'none', level: null, windows: [], windowsText: '', resets: [], title: '' }
}

/** The patrol phase's role: running blue, giving way amber (a wait), between rounds off, stopped red. */
export const PATROL_ROLE: Record<string, StateRole> = { running: 'run', yielding: 'wait', waiting: 'off', stopped: 'fail', unknown: 'unknown' }

/** rounds.tsv's local "YYYY-MM-DD HH:MM:SS" as epoch ms, null when it is not one. */
export function localStampMs(stamp: string): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?$/.exec(stamp.trim())
  if (!m) return null
  const y = +m[1]!, mo = +m[2]!, d = +m[3]!, h = +m[4]!, mi = +m[5]!, s = +(m[6] ?? 0)
  if (mo < 1 || mo > 12 || d < 1 || d > 31 || h > 23 || mi > 59 || s > 59) return null
  const dt = new Date(y, mo - 1, d, h, mi, s)
  if (
    dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d
    || dt.getHours() !== h || dt.getMinutes() !== mi || dt.getSeconds() !== s
  ) return null
  return dt.getTime()
}

/**
 * Why the supervisor gives way, read off its journal line. The patterns are
 * the reasons the supervisor can actually write — `others_need_slot` and
 * `round_blocks_someone` in ops/host/patrol.sh, `memory_pressure_reason` in
 * ops/host/agent-dispatch/resource-pressure.sh — and the spec instantiates
 * every one of those templates from the files themselves (#2071):
 *   manual = a manual task waits for the lock or a slot the patrol would use
 *            (the id is that task, shown so the reader knows whom it waits for);
 *   slot   = the patrol's own admission: its agent's run slots are all taken;
 *   memory = admission deferred on memory headroom, pressure or telemetry.
 * `asking <round> to wrap up …: <demand>` is the grace before a preemption.
 */
export function _patrolReason(detail: string): { kind: 'manual' | 'slot' | 'memory' | 'memoryUnread' | 'other'; task: string; wrapUp: boolean } {
  const wrap = /^asking \S+ to wrap up within \d+s: (.*)$/.exec(detail)
  const why = wrap?.[1] ?? detail.replace(/^(?:waiting: |preempting \S+?(?: after a \d+s wrap-up grace)?: )/, '')
  const manual = /^(\S+) is (?:waiting for (?:an \S+ run slot|its agent lock|the \S+ lock)|queued behind the round's \S+ lock)/.exec(why)
  const kind = manual ? 'manual'
    : /^the \S+ run slot is busy$/.test(why) ? 'slot'
      : /^memory telemetry unavailable/.test(why) ? 'memoryUnread'
        : /^memory (?:headroom low|pressure):/.test(why) ? 'memory' : 'other'
  return { kind, task: manual?.[1] ?? '', wrapUp: wrap !== null }
}

/** The supervisor's live status as the patrol head's caption: when the next round is, what it runs now, or why it gives way. */
export function patrolCaption(result: TaskQueueResult, t: Translate, now: number): NonNullable<RowView['caption']> {
  const patrol = result.patrol
  const reason = _patrolReason(patrol.detail)
  const current = result.active.find((task) => task.id === patrol.round)
  const dispatched = /round (\S+) \(([^)]+)\)/.exec(patrol.detail)
  const axis = dispatched?.[2] ?? /^patrol-(.+)-\d{8}-\d{6}$/.exec(patrol.round)?.[1] ?? ''
  const out: NonNullable<RowView['caption']> = []
  if (patrol.phase === 'waiting' && patrol.untilMs !== null) {
    out.push({ text: t('queue.patrolState.waitingUntil', { time: resetStampOf(t, { resetAt: '', resetAtMs: patrol.untilMs }, now) }) })
    out.push({ text: t(patrol.untilMs > now ? 'queue.patrol.remaining' : 'queue.patrol.due', {
      time: durationOf(t, Math.max(0, patrol.untilMs - now)),
    }) })
  }
  if (patrol.phase === 'yielding' || reason.wrapUp) {
    const why = reason.kind === 'manual' ? t('queue.patrol.giveWay') : reason.kind === 'slot' ? t('queue.patrol.waitSlot')
      : reason.kind === 'memory' ? t('queue.patrol.memory') : reason.kind === 'memoryUnread' ? t('queue.patrol.memoryUnread')
        : t('queue.patrol.otherReason')
    if (reason.wrapUp) out.push({ text: t('queue.patrol.wrapUp'), voice: 'warn' })
    out.push({ text: why, voice: 'warn', title: patrol.detail })
    if (reason.task !== '') out.push({ text: reason.task, title: t('queue.patrol.forTask', { id: reason.task }) })
  }
  if (patrol.phase === 'running' || (patrol.phase === 'yielding' && current !== undefined)) {
    if (dispatched || axis) out.push({ text: dispatched ? t('queue.round.name', { round: dispatched[1]!, axis }) : axis, title: patrol.round })
    if (current?.startedAtMs != null) out.push({ text: t('queue.chip.elapsed', { time: durationOf(t, now - current.startedAtMs) }) })
    // The executor's row already shows the model. Use this space for an actual wait.
    if (current !== undefined && current.waiting !== '') out.push({ text: _taskStatus(current, t, now).text, voice: 'warn' })
  }
  return out
}

/** The cost cell: an API-price estimate, 'free', or '—' when the model is unpriced; null when nothing was recorded. */
export function _costOf(task: DispatchTask): { short: string; kind: 'usd' | 'free' | 'unpriced' } | null {
  if (task.tokensTotal == null) return null
  const cost = task.costUsd ?? ''
  if (cost === 'free') return { short: 'free', kind: 'free' }
  if (/^\d+(\.\d+)?$/.test(cost)) return { short: '$' + cost, kind: 'usd' }
  return { short: '—', kind: 'unpriced' }
}

/**
 * A source as a row: the sidebar's folded line and its group's head in the
 * panel are this one view (the same glyph, name and value in the same
 * columns), so the line a reader taps is the line the panel opens on. The
 * folded line adds the queue's one state chip (its tasks are not on screen);
 * the head adds its caption — the plan, the run slots, the pool — in words.
 */
export function sourceView(source: PanelSource, row: BalanceRow | undefined, result: TaskQueueResult | null, t: Translate): RowView & { reading: ReturnType<typeof sourceReading>; queue: ReturnType<typeof _queueState> | null } {
  const reading = sourceReading(source, row, result, t)
  const queue = source.agent === null || result === null || !result.available ? null
    : _queueState(t, result.active.filter((task) => task.agent === source.agent))
  const lane = source.agent === null || result === null || !result.available ? undefined : _slotLanes(result).find((l) => l.agent === source.agent)
  const snapshot = row?.result.snapshot
  return {
    kind: 'source',
    key: source.key,
    lead: { source },
    name: source.label,
    // A bare '88%' does not say which direction it runs; kcn read the panel's
    // used share against the CLI's remaining share (2026-11-06). The unit word
    // rides on the value in every surface, from the same percent as the bar.
    value: {
      text: reading.value,
      tone: reading.tone,
      level: reading.level,
      // The unit states the measure before the number: quota rows are used
      // percent, money rows are the account's remaining balance. A bare
      // ¥145.71 next to used percentages read as one more usage figure.
      unit: snapshot === null || snapshot === undefined ? undefined
        : snapshot.unit === 'pct' ? t('balance.used') : t('balance.balanceShort'),
      // The folded line has one row per provider; a quota row's window label already
      // states what the number is, and `used 5h 48% · 周 96%` does not fit the
      // 264px sidebar next to the name. Money keeps its word because ¥ alone could
      // be a remaining balance or a spend.
      foldedUnit: snapshot?.unit === 'money' ? t('balance.balanceShort') : undefined,
      windows: reading.windows,
      windowsText: reading.windowsText,
      resets: reading.resets,
      stale: reading.tone === 'stale',
    },
    state: queue?.chip ?? null,
    facts: {},
    caption: [
      { text: source.join?.plan === undefined ? '' : t(source.join.plan) },
      lane === undefined ? { text: '' }
        : { text: t('queue.slotCount', { used: lane.used, max: lane.max ?? '—' }), voice: lane.tone === 'stale' ? 'warn' : undefined, title: t('queue.lanesTitle') },
    ],
    reading,
    queue,
  }
}

/** How a provider's allowance reads in the Providers segment: alert, near a limit, stale, fine, or unconfigured. */
export type ProviderSignal = 'alert' | 'warn' | 'stale' | 'ok' | 'none'

/** One provider row in the Providers segment (data table, never a button). */
export type ProviderRowView = {
  key: string
  /** The source row this provider/agent is drawn from (glyph, label, plan, pool). */
  source: PanelSource
  label: string
  provider: string | null
  agent: string | null
  primary: string
  secondary: string | null
  signal: ProviderSignal
  /** The row's one visual state: the six provider states, stale kept apart from warn. */
  state: 'ok' | 'warn' | 'alert' | 'exhausted' | 'free' | 'unknown' | 'stale'
  tone: 'ok' | 'warn' | 'alert' | 'stale' | 'none'
  primaryTone: 'ok' | 'warn' | 'alert' | 'stale' | 'none'
  secondaryTone: 'ok' | 'warn' | 'alert' | 'stale' | 'none'
  chip: { text: string; role: StateRole } | null
  window: { startDate: string; startDetail: string; endDate: string; endDetail: string } | null
  /** The window reset the row prints on line 2 (the 5h unless the week is near its cap). */
  reset: { date: string; detail: string } | null
  /**
   * The one progress bar every provider shares: filled to the fullest window's
   * used percentage, null when the row has no percentage to draw (money, free
   * pool, unreadable). `state` is the colour role; stale is amber.
   */
  bar: { pct: number; state: 'ok' | 'warn' | 'alert' | 'stale' } | null
  /** The same abnormal-state reason the panel row prints, so a phone can read it without hover. */
  note: string | null
  title: string
  aria: string
}

/**
 * A readable Providers-tab snapshot alerts when usage is unavailable, a
 * window is at least 90% used, or money balance plus credit is at or below
 * zero. Usage from 70% up to 90% warns. Stale is the normal overnight state
 * and must never turn the dot red. The sidebar chip and task-detail hairlines use `_usedLevel`'s
 * lowPct-derived tiers; this predicate only owns the quota bar/row (#3450).
 */
export function providerSignal(row: BalanceRow): ProviderSignal {
  const result = row.result
  if (!result.configured) return 'none'
  if (result.status === 'stale') return 'stale'
  const snapshot = result.snapshot
  if (snapshot === null) return 'none'
  if (snapshot.unit !== 'pct') {
    if (invalidMoneyBalance(snapshot)) return 'none'
    const total = balanceAmount(snapshot.totalBalance)
    const credit = balanceAmount(snapshot.grantedBalance) ?? 0
    if (total === null) return 'none'
    if (!snapshot.isAvailable || total + credit <= 0) return 'alert'
    return result.low || total < 10 ? 'warn' : 'ok'
  }
  const windows = (snapshot.windows ?? []).filter((window) => Number.isFinite(window.percent))
  if (windows.length === 0) return 'none'
  if (snapshot.isAvailable === false || windows.some((window) => (window.percent as number) >= 90)) return 'alert'
  return windows.some((window) => (window.percent as number) >= 70) ? 'warn' : 'ok'
}

/** The provider rows the panellist dot / tab dot watches: only real providers, never the free pool. */
export function providerAlerts(rows: readonly BalanceRow[]): BalanceRow[] {
  return rows.filter((row) => providerSignal(row) === 'alert')
}

/** A source's start→end window for the second line: the longest (last) window carries the week context. */
function providerWindowView(row: BalanceRow | undefined, t: Translate, now: number): ProviderRowView['window'] {
  const windows = row?.result.snapshot?.windows ?? []
  if (windows.length === 0) return null
  const window = windows[windows.length - 1]!
  if (window.resetAtMs == null) return null
  const startMs = window.durationMins != null && window.durationMins > 0
    ? window.resetAtMs - window.durationMins * 60000
    : null
  if (startMs === null) return null
  const start = resetStampPartsOf(t, { resetAt: '', resetAtMs: startMs }, now)
  const end = resetStampPartsOf(t, { resetAt: window.resetAt, resetAtMs: window.resetAtMs }, now)
  return { startDate: start.date, startDetail: start.detail, endDate: end.date, endDetail: end.detail }
}

/**
 * The Providers segment's view model. A percentage provider leads with its
 * first (5h) window and puts the week on the right; a money provider leads
 * with the balance and leaves the right column empty (heterogeneous units are
 * not forced into a false alignment). `sourceReading` still owns the value,
 * tone and title, so the old panel and the new row cannot disagree.
 */
export function providerRowView(source: PanelSource, row: BalanceRow | undefined, result: TaskQueueResult | null, t: Translate, now: number): ProviderRowView {
  const view = sourceView(source, row, result, t)
  const signal = row === undefined ? 'none' : providerSignal(row)
  const windows = row?.result.snapshot?.windows ?? []
  const isPct = row?.result.snapshot?.unit === 'pct'
  let primary = view.reading.value
  let secondary: string | null = null
  let secondaryIdx = 1
  if (isPct && windows.length > 0) {
    const labels = windowsOf(t, row!.result, now)
    // When a provider exposes >2 windows (e.g. Gemini + 3P), promote a 3rd/4th
    // window that is warning/alerting into the secondary slot so the Workbench
    // row never paints a row red while hiding the window that triggered it.
    let tightestIdx = -1
    let tightestPct = -1
    for (let i = 0; i < windows.length; i += 1) {
      const p = windows[i]?.percent
      if (p !== null && p !== undefined && Number.isFinite(p) && p > tightestPct) {
        tightestPct = p
        tightestIdx = i
      }
    }
    if (tightestIdx > 1 && tightestPct >= 70) secondaryIdx = tightestIdx
    const first = labels[0]
    if (first !== undefined) primary = first.percent === null ? first.label + ' —' : first.label + ' ' + Math.round(first.percent) + '%'
    const second = labels[secondaryIdx]
    if (second !== undefined) secondary = second.percent === null ? second.label + ' —' : second.label + ' ' + Math.round(second.percent) + '%'
  }
  const stale = signal === 'stale'
  const chip = stale
    ? { text: t('balance.staleShort'), role: 'sleep' as StateRole }
    : view.queue?.chip ?? null
  const window = isPct ? providerWindowView(row, t, now) : null
  const windowText = window === null
    ? ''
    : [window.startDate, window.startDetail].filter((part) => part !== '').join(' ') + ' → '
      + [window.endDate, window.endDetail].filter((part) => part !== '').join(' ')
  const secondaryWin = windows[secondaryIdx]
  const resetWindow = secondaryWin !== undefined && (secondaryWin.percent ?? 0) >= 90 ? secondaryWin : windows[0]
  const reset = resetWindow === undefined ? null
    : resetStampPartsOf(t, { resetAt: resetWindow.resetAt, resetAtMs: resetWindow.resetAtMs }, now)
  const tone: ProviderRowView['tone'] = signal === 'alert' ? 'alert'
    : signal === 'warn' ? 'warn'
      : signal === 'stale' ? 'stale'
        : signal === 'ok' ? 'ok' : 'none'
  // Colour the reading that caused the state: a near/exhausted week is amber/red
  // on the right, while a healthy 5h headline stays green. An alert still paints
  // the headline red (the review's row rule), so the eye lands on the row first.
  const near = (window: { percent: number | null; durationMins?: number | null }): boolean =>
    window.percent !== null && window.percent >= 70 && window.percent < 90
  const windowTone = (window: { percent: number | null; durationMins?: number | null }): 'ok' | 'warn' | 'alert' =>
    window.percent !== null && window.percent >= 90 ? 'alert' : near(window) ? 'warn' : 'ok'
  const primaryTone: ProviderRowView['primaryTone'] = signal === 'alert' ? 'alert'
    : signal === 'stale' ? 'stale'
      : signal === 'none' ? 'none'
        : isPct && windows[0] !== undefined ? windowTone(windows[0]) : (signal === 'warn' ? 'warn' : 'ok')
  const secondaryTone: ProviderRowView['secondaryTone'] = signal === 'stale' ? 'stale'
    : isPct && secondaryWin !== undefined ? (signal === 'alert' ? 'alert' : windowTone(secondaryWin)) : 'ok'
  // The row state and the one bar's fill are decided here, not in the renderer:
  // every provider gets the same track, and only the colour/width changes.
  const maxUsed = Math.max(0, ...windows.map((window) => window.percent ?? 0))
  const state: ProviderRowView['state'] = row === undefined ? 'free'
    : row.result.status === 'failed' || signal === 'none' || row.result.snapshot === null ? 'unknown'
      : signal === 'stale' ? 'stale'
        : maxUsed >= 100 ? 'exhausted'
          : signal === 'alert' ? 'alert'
            : signal === 'warn' ? 'warn' : 'ok'
  const bar = !isPct || signal === 'none' || windows.length === 0 ? null
    : { pct: Math.min(100, maxUsed), state: signal === 'stale' ? 'stale' as const
      : signal === 'alert' ? 'alert' as const : signal === 'warn' ? 'warn' as const : 'ok' as const }
  // A used-up window is the row's headline, not a secondary percentage: the
  // reader must not have to add 5h 18% + week 100% to see why it is red.
  if (state === 'exhausted') primary = t('workbench.provider.state.exhausted')
  const aria = [
    source.label,
    primary,
    secondary,
    chip?.text,
    windowText,
    signal === 'alert' ? t('workbench.provider.alert') : '',
  ].filter((part): part is string => part !== null && part !== undefined && part !== '').join(' · ')
  return {
    key: source.key,
    source,
    label: source.label,
    provider: source.provider?.provider ?? null,
    agent: source.agent,
    primary,
    secondary,
    signal,
    state,
    tone,
    primaryTone,
    secondaryTone,
    chip,
    window,
    reset,
    bar,
    note: row?.note ?? null,
    title: view.reading.title,
    aria,
  }
}

/** `4200` → `4.2k`, `83123861` → `83.1M`: token counts read at a glance, exact value in the aria text. */
export function _fmtTokens(n: number): string {
  if (n < 1000) return String(n)
  if (n < 1e6) return (n / 1e3).toFixed(n < 1e4 ? 1 : 0) + 'k'
  return (n / 1e6).toFixed(n < 1e7 ? 2 : 1) + 'M'
}

/**
 * One row of the Overview's history fold. The row is a button that opens the
 * same task detail as the queue; it still prints the two facts a reader came
 * for (what it ended as, what it cost) without opening anything.
 */
export type HistoryRowView = {
  id: string
  title: string
  stateText: string
  stateRole: StateRole
  tone: BalanceTone
  meta: string
  cost: string
  /** When it ended, for the day groups; null on a host that never recorded it. */
  atMs: number | null
  /** The dispatch agent, for the row's real mark. */
  agent: string
  /** The USD API estimate, or null when the run left no price; free runs are 0. */
  costUsd: number | null
  aria: string
}

/** The ended-task list: frozen result, finished time and cost, newest first (host order). */
export function historyRowsView(result: TaskQueueResult | null, t: Translate, now: number): HistoryRowView[] {
  const rows = result?.recent ?? []
  return rows.map((task) => {
    const chip = _endedState(task.state, task.outcome, t)
    const cost = _costOf(task)
    const costText = cost === null ? ''
      : cost.kind === 'usd' ? '$' + (task.costUsd ?? '')
        : cost.kind === 'free' ? t('queue.d.costFreeShort') : t('queue.d.costUnpriced')
    const at = task.finishedAtMs ?? task.updatedAtMs
    const meta = [task.agent === '' ? '' : _agentLabel(task.agent), at === null || at === undefined ? '' : agoOf(t, Math.max(0, now - at))]
      .filter((part) => part !== '').join(' · ')
    const usd = cost === null ? null
      : cost.kind === 'usd' ? (task.costUsd === undefined || task.costUsd === '' || !Number.isFinite(Number(task.costUsd)) ? null : Number(task.costUsd))
        : cost.kind === 'free' ? 0 : null
    return {
      id: task.id,
      title: taskTitle(task),
      stateText: chip.text,
      stateRole: chip.role,
      tone: endedTone(task),
      meta,
      cost: costText,
      atMs: at ?? null,
      agent: task.agent,
      costUsd: usd,
      aria: t('workbench.history.rowAria', { title: taskTitle(task), state: chip.text, cost: costText === '' ? t('workbench.info.none') : costText }),
    }
  })
}

/** Severity order for the segment: alert first, then stale, then near-limit, then normal. */
const PROVIDER_RANK: Record<ProviderSignal, number> = { alert: 0, stale: 1, warn: 2, ok: 3, none: 4 }

/** The Providers segment: sources in severity order, same-severity rows by label. */
export function providerRowsView(sources: readonly PanelSource[], rows: ReadonlyMap<string, BalanceRow>, result: TaskQueueResult | null, t: Translate, now: number): ProviderRowView[] {
  return sources
    .map((source) => providerRowView(source, source.provider === null ? undefined : rows.get(source.provider.provider), result, t, now))
    .sort((a, b) => PROVIDER_RANK[a.signal] - PROVIDER_RANK[b.signal] || a.label.localeCompare(b.label))
}

// ---- The open panel as data (2026-09-29) -------------------------------------------------
// Everything the provider panel shows, decided once: which groups in which order, each
// group's head, allowance, notes and task rows; what just ended; patrol; the ops footer.
// client.ts draws it in the sidebar; text.ts prints the same model as plain text for chat
// (the OpenClaw `/dispatch-list` command). A rule about WHAT the cell says belongs here,
// never in one of the two renderers.

/** Provider rows with their display projection: what every surface of the cell reads. */
export function balanceRows(result: BalancesResult | null, t: Translate, now: number): BalanceRow[] {
  return (result?.providers ?? []).map((provider) => ({
    ...provider,
    view: _rowDisplay(provider.result, t, now, provider.provider === 'agy'),
    note: _balanceNote(provider.result, t, now, provider.provider === 'agy'),
  }))
}

/** The provider windows of an agent (a quota wait names the reset it waits for). */
export function agentWindows(rows: ReadonlyMap<string, BalanceRow>, agent: string): ReadonlyArray<{ resetAtMs?: number | null }> | undefined {
  const join = PROVIDER_JOIN.find((j) => j.agent === agent)
  const row = join?.provider ? rows.get(join.provider) : undefined
  return row?.result.snapshot?.windows
}

/**
 * The per-provider detail under its headline: quota providers get one line
 * per window — label / used / reset — so the 5h and week resets scan as a
 * column instead of drowning in a sentence. Money rows keep their
 * granted/topped-up split. A note does NOT suppress this detail when
 * readable windows exist (kcn 反馈 #908: 变色只改颜色,绝不动信息量)——
 * the watermark/stale caption rides along; only data-less abnormal rows
 * (unconfigured / fetch-failed) speak through the note alone.
 */
export type AllowanceDetail =
  | { kind: 'windows'; windows: Array<{ label: string; percent: number | null; fill: number | null; reset: string; state: UsedLevel | 'stale' | 'unknown' }> }
  | { kind: 'text'; text: string }
  | null

export function allowanceDetail(row: BalanceRow, t: Translate, now: number): AllowanceDetail {
  const wins = row.result.snapshot === null ? [] : windowsOf(t, row.result, now)
  if (wins.length > 0) {
    // percent 是已使用方向(kcn 定的口径),填充按用量档位走(kcn 配色):低=绿、≥60% 黄、
    // ≥80% 红,stale 黄盖过(数字不可信优先于用量档)。档位只染色——label/百分比/reset
    // 在任何档位都完整保留。
    return {
      kind: 'windows',
      windows: wins.map((w) => {
        const fill = w.percent === null ? null : Math.max(0, Math.min(100, Math.round(w.percent)))
        const state = row.view.tone === 'stale' ? 'stale'
          : fill === null ? 'unknown' : _usedLevel(fill, row.result.threshold)
        return { label: w.label, percent: w.percent, fill, reset: w.reset, state }
      }),
    }
  }
  // 无窗的异常行(未配置/拉取失败)note 即全部内容,不再走正文重复一遍。
  if (row.note !== null) return null
  const title = row.view.title
  if (title === '') return null
  // Money rows: drop the leading 'API 余额' label — the row already says who.
  const prefix = t('balance.apiBalance') + ' · '
  return { kind: 'text', text: title.startsWith(prefix) ? title.slice(prefix.length) : title }
}

/**
 * One provider group of the open panel (2026-09-28, kcn: 「任务现在和 provider
 * 那个上下好像都不明显了」). Two levels, never mixed: the allowance is the
 * group's head (name and reading, the caption, the window lines); the queue
 * that allowance feeds is a list below it, one step down.
 */
export type PanelGroup = {
  source: PanelSource
  /** The group's head row: the source's folded line without its state chip (its tasks are right below). */
  head: RowView
  row: BalanceRow | undefined
  /** Abnormal balance rows say so, with the last good reading and when it was taken (① stale). */
  balanceNote: string | null
  detail: AllowanceDetail
  /** The lock held by a task of another listing, a quota stop: words under the head. */
  notes: string[]
  /** Live tasks of the agent, in the order they hold / will take its lock. */
  tasks: Array<{ task: DispatchTask; row: RowView }>
}

export function panelGroup(source: PanelSource, result: TaskQueueResult | null, rows: ReadonlyMap<string, BalanceRow>, t: Translate, now: number,
  open: (id: string) => void): PanelGroup {
  const row = source.provider === null ? undefined : rows.get(source.provider.provider)
  const agent = source.agent
  const tasks = agent === null || result === null ? [] : result.active.filter((task) => task.agent === agent)
  const queue = agent === null ? undefined : (result?.queues ?? []).find((q) => q.agent === agent)
  const notes: string[] = []
  if (queue?.held && tasks.every((task) => task.id !== queue.holder)) {
    notes.push(queue.holder !== '' ? t('queue.holderOther', { id: queue.holder }) : t('queue.holderUnnamed'))
  }
  if (queue?.quotaUntilMs) notes.push(t('queue.quotaHint', { time: resetStampOf(t, { resetAt: '', resetAtMs: queue.quotaUntilMs }, now), by: queue.quotaBy }))
  // The row's note already carries a stale reading's time (`staleNote`).
  const balanceNote = row === undefined ? null : row.note
  const { reading: _reading, queue: _queue, ...view } = sourceView(source, row, result, t)
  let detail: AllowanceDetail = row === undefined ? null : allowanceDetail(row, t, now)
  if (detail === null && source.join?.kind === 'pool') {
    const pool = _poolPosition(result)
    const poolSize = result?.opencodePool?.length ?? 0
    const parts = [
      pool === null
        ? t('panel.poolUnread')
        : t('panel.pool', { current: _modelView(pool.current).label, next: pool.next === '' ? '—' : _modelView(pool.next).label }) + (pool.fromOrder ? t('panel.poolOrder') : ''),
      poolSize > 1 ? t('panel.poolSize', { n: poolSize }) : '',
    ].filter((part) => part !== '')
    if (parts.length > 0) detail = { kind: 'text', text: parts.join(' · ') }
  }
  return {
    source,
    head: { ...view, state: null, key: 'head-' + source.key, attrs: { 'data-pp-head': source.key } },
    row,
    balanceNote,
    detail,
    notes,
    tasks: groupOrder(tasks, queue).map((task) => ({ task, row: taskRow(task, t, now, open, agentWindows(rows, task.agent)) })),
  }
}

/** Ended work, newest first across agents: every ended task is resident. */
export function recentSection(result: TaskQueueResult | null, t: Translate, now: number, open: (id: string) => void): { head: RowView; rows: RowView[] } | null {
  if (result === null || !result.available || result.recent.length === 0) return null
  return {
    head: { kind: 'head', key: 'head-recent', lead: { section: 'recent' }, name: t('queue.recentHeading'), state: null, facts: {} },
    rows: result.recent.map((task) => endedRow(task, t, now, open)),
  }
}

/** A token count as one cell-sized figure: 1.49B, 625.2M, 12.3k. */
export function compactCount(n: number): string {
  const trim = (s: string): string => (s.includes('.') ? s.replace(/\.?0+$/, '') : s)
  if (n >= 1e9) return trim((n / 1e9).toFixed(2)) + 'B'
  if (n >= 1e6) return trim((n / 1e6).toFixed(1)) + 'M'
  if (n >= 1e3) return trim((n / 1e3).toFixed(n >= 1e5 ? 0 : 1)) + 'k'
  return String(n)
}

/** A cost in its provider's unit: two decimals, a floor rather than a fake 0.00 for a sub-cent estimate. */
export function moneyText(n: number, unit: '¥' | '$' = '$'): string {
  if (!(n > 0)) return unit + '0'
  return n < 0.01 ? '<' + unit + '0.01' : unit + n.toFixed(2)
}

export function usdText(n: number): string {
  return moneyText(n, '$')
}

/**
 * The card total has to fit the 72px phone metric cell at 320px, where even
 * 14px WebKit overflows a two-decimal amount by a few pixels. Keep at most five
 * glyphs; the exact cents stay in the cell's title.
 */
function statsTotalText(n: number): string {
  if (n >= 1e6) return '$' + (n / 1e6).toFixed(1) + 'M'
  if (n >= 1e3) return '$' + (n / 1e3).toFixed(1) + 'K'
  if (n >= 100) return '$' + String(Math.round(n))
  if (n >= 10) return '$' + n.toFixed(1)
  return usdText(n)
}

function statOf(counts: ReadonlyArray<{ name: string; count: number }>, name: string): number {
  return counts.find((count) => count.name === name)?.count ?? 0
}

function statsTokensText(tokens: number, unknown: number): string {
  return tokens > 0 || unknown === 0 ? compactCount(tokens) : '—'
}

/**
 * Every API cost estimate is USD: task_queue_ops.py's estimate_usd prices tokens
 * with the USD list-price table, so the figure and the `$` come from one source.
 * A dsh *balance* is CNY and stays ¥; it is a different quantity from this
 * estimate, never a conversion input.
 *
 * A known zero is printed as `$0` (a cancelled task with COST_USD=0.00 is
 * not missing data); `—` is reserved for a task whose model has no price row.
 */
function statsCostSuffix(agent: Pick<AgentStats, 'costUnpriced' | 'costNoRun'>, t: Translate): string[] {
  const parts: string[] = []
  if (agent.costUnpriced > 0) parts.push(t('stats.costUnpricedCount', { n: agent.costUnpriced }))
  if ((agent.costNoRun ?? 0) > 0) parts.push(t('stats.costNoRunCount', { n: agent.costNoRun ?? 0 }))
  return parts
}

function statsCostText(agent: Pick<AgentStats, 'costUsdEstimate' | 'costUnpriced' | 'costNoRun' | 'costFree'>, t: Translate): string {
  const noRun = agent.costNoRun ?? 0
  if (agent.costUsdEstimate > 0) {
    const amount = usdText(agent.costUsdEstimate)
    const suffix = statsCostSuffix(agent, t)
    return suffix.length > 0 ? amount + ' · ' + suffix.join(' · ') : amount
  }
  if (agent.costUnpriced > 0) {
    return noRun > 0 ? '— · ' + t('stats.costNoRunCount', { n: noRun }) : '—'
  }
  if (agent.costFree > 0) {
    return noRun > 0 ? t('stats.free') + ' · ' + t('stats.costNoRunCount', { n: noRun }) : t('stats.free')
  }
  if (noRun > 0) return usdText(0) + ' · ' + t('stats.costNoRunCount', { n: noRun })
  return usdText(0)
}

function statsCostTitle(agent: Pick<AgentStats, 'costUsdEstimate' | 'costUnpriced' | 'costNoRun' | 'costFree'>, t: Translate): string {
  const noRun = agent.costNoRun ?? 0
  if (agent.costUsdEstimate > 0) {
    const note = t('stats.costUsdNote', { cost: usdText(agent.costUsdEstimate) })
    const suffix = statsCostSuffix(agent, t)
    return suffix.length > 0 ? note + ' · ' + suffix.join(' · ') : note
  }
  if (agent.costUnpriced > 0) {
    return noRun > 0 ? t('queue.d.costUnpriced') + ' · ' + t('stats.costNoRunCount', { n: noRun }) : t('queue.d.costUnpriced')
  }
  if (agent.costFree > 0) {
    return noRun > 0 ? t('queue.d.costFree') + ' · ' + t('stats.costNoRunCount', { n: noRun }) : t('queue.d.costFree')
  }
  if (noRun > 0) return t('stats.costZero', { cost: usdText(0) }) + ' · ' + t('stats.costNoRunCount', { n: noRun })
  return t('stats.costZero', { cost: usdText(0) })
}

const ratio = (part: number, whole: number): number => (whole > 0 ? Math.max(0, Math.min(1, part / whole)) : 0)

/** One agent's totals as the stats card and its chart layer read them. */
export type StatsAgentView = {
  agent: string
  label: string
  /** Tasks in the window, live included. */
  tasks: number
  /** Ended tasks: the denominator of the completion bar and the table's 已结束 column. */
  settled: number
  done: number
  partial: number
  /** Everything settled that is neither done nor partial (blocked, failed, cancelled, quota, …). */
  unfinished: number
  live: number
  tokens: number
  /** Terminal tasks without a token record; the chart's daily bars are lower bounds. */
  tokensUnknown: number
  tokensText: string
  costText: string
  /** Why the cost cell reads what it does: USD estimate, free, unpriced or known zero. */
  costTitle: string
  /** Token length against the largest agent, 0..1 (the token bar's fill). */
  share: number
  doneShare: number
  partialShare: number
  unfinishedShare: number
  liveShare: number
}

export type StatsTotalsView = Omit<StatsAgentView, 'agent' | 'label' | 'share'> & {
  tokensUnknown: number
  costUsdEstimate: number
  costUnpriced: number
  costNoRun: number
  costFree: number
  /** The compact USD total for the 72px phone metric cell; `costText` stays exact for text. */
  costCellText: string
  /** Why the cell reads what it does: USD estimate, free, unpriced or known zero. */
  costTitle: string
}

/**
 * The stats surface's one view: the card's three readings, its completion bar, and the
 * chart layer's per-agent bars. It is a projection of `task_queue_ops.py summary`, never a
 * second count: DONE/PARTIAL are the model's OUTCOME, the rest of the settled tasks are the
 * remainder. The footnote carries the caveats once, in one line.
 */
/** One day's provider tokens (the chart's bars) and their exact sum (the line). */
export type StatsDayView = {
  /** YYYY-MM-DD, the window's local calendar day. */
  date: string
  /** MM/DD for the axis. */
  label: string
  /** tokens by agent, the same order as `providers`. */
  tokens: Record<string, number>
  /** Terminal tasks with no token record, by agent: that provider's bar is a lower bound. */
  unknowns: Record<string, number>
  /** Sum of `tokens`: the stack's full height; never recalculated from another source. */
  total: number
  /** Terminal tasks on this day without a token record; the bar is a lower bound. */
  unknown: number
  /** Tasks created that day, live included; 0 is a real quiet day. */
  tasks: number
}

export type StatsProviderView = {
  agent: string
  label: string
  /** The design system's categorical chart token (`--viz-*`), stable per provider. */
  colorVar: string
  /** Sum over the window; the legend's number. */
  tokens: number
  unknown: number
}

export type StatsSeriesView = {
  days: StatsDayView[]
  providers: StatsProviderView[]
  /** Largest daily total: the stacked bar's full height (one left axis now). */
  maxTotal: number
  /** Sum over the window; should equal the selected agents' token totals. */
  total: number
  unknown: number
  /** Days with no task at all: drawn at 0, not skipped. */
  emptyDays: number
}

export type StatsView = {
  title: string
  /** The card's shorter name; the layer and the command use `title`. */
  cardTitle: string
  /** The window as words: 近 7 天 / 10/12 起 / 全部（含巡检）. */
  window: string
  /** Window + totals, for the card's aria and the text fallback. */
  headline: string
  /** Totals without the window (the layer's header already says the window). */
  summaryLine: string
  agents: StatsAgentView[]
  totals: StatsTotalsView
  maxTokens: number
  /** The 7-day daily chart; null on an old ops entry or a window wider than 7 days. */
  series: StatsSeriesView | null
  empty: string
  footnote: string
}

/** The host chart's categorical palette, in the design system's series order. */
const VIZ_COLORS = ['--tq-series-1', '--tq-series-2', '--tq-series-3', '--tq-series-4', '--tq-series-5', '--tq-series-6'] as const
/** Stable provider → colour slots; the table order may change with volume, the colour should not. */
const VIZ_ORDER = ['claude', 'codex', 'dsh', 'opencode', 'minimax', 'deepseek']
const vizColor = (agent: string, at: number): string =>
  VIZ_COLORS[(VIZ_ORDER.includes(agent) ? VIZ_ORDER.indexOf(agent) : at) % VIZ_COLORS.length]!

/** Local calendar date `date` plus `n` days, as YYYY-MM-DD (noon avoids a DST midnight). */
function addDays(date: string, n: number): string {
  const d = new Date(date + 'T12:00:00')
  d.setDate(d.getDate() + n)
  const pad = (x: number): string => String(x).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/**
 * The daily chart's data. Every day in the rolling window is present; a day with no task has
 * zero bars and a zero line, not a gap. Each day's total is the sum of that day's provider
 * tokens (the same objects the bars read), so the line can never drift from the bars. Returns
 * null on an old ops entry with no `daily` and for a window too wide to draw as seven bars.
 */
function statsSeries(stats: TaskStats, agents: StatsAgentView[]): StatsSeriesView | null {
  if (stats.daily === undefined || stats.days === null || stats.since === null) return null
  if (stats.days < 1 || stats.days > 7) return null
  const providers: StatsProviderView[] = agents.map((agent, at) => ({
    agent: agent.agent, label: agent.label, colorVar: vizColor(agent.agent, at), tokens: 0, unknown: 0,
  }))
  const days: StatsDayView[] = []
  for (let i = 0; i < stats.days; i++) {
    const date = addDays(stats.since, i)
    const row = stats.daily[date] ?? {}
    const tokens: Record<string, number> = {}
    const unknowns: Record<string, number> = {}
    let total = 0
    let unknown = 0
    let tasks = 0
    for (const provider of providers) {
      const stat = row[provider.agent]
      const value = stat?.tokens ?? 0
      const unrecorded = stat?.unknown ?? 0
      tokens[provider.agent] = value
      unknowns[provider.agent] = unrecorded
      total += value
      unknown += unrecorded
      tasks += stat?.tasks ?? 0
      provider.tokens += value
      provider.unknown += unrecorded
    }
    days.push({ date, label: date.slice(5).replace('-', '/'), tokens, unknowns, total, unknown, tasks })
  }
  return {
    days, providers,
    maxTotal: Math.max(0, ...days.map((day) => day.total)),
    total: days.reduce((sum, day) => sum + day.total, 0),
    unknown: days.reduce((sum, day) => sum + day.unknown, 0),
    emptyDays: days.filter((day) => day.tasks === 0).length,
  }
}

export function statsView(stats: TaskStats | null | undefined, t: Translate): StatsView | null {
  if (stats == null) return null
  const title = t('stats.title')
  const cardTitle = t('stats.cardTitle')
  const baseWindow = stats.days !== null ? t('stats.window.days', { n: stats.days })
    : stats.since !== null ? t('stats.window.since', { date: stats.since })
      : t('stats.window.all')
  const window = stats.patrolIncluded ? t('stats.window.patrol', { window: baseWindow }) : baseWindow
  const zeroAgent: StatsAgentView = {
    agent: '', label: '', tasks: 0, settled: 0, done: 0, partial: 0, unfinished: 0, live: 0,
    tokens: 0, tokensUnknown: 0, tokensText: '0', costText: '—', costTitle: '', share: 0, doneShare: 0, partialShare: 0, unfinishedShare: 0, liveShare: 0,
  }
  const zeroTotals: StatsTotalsView = {
    ...zeroAgent, tokensUnknown: 0, costUsdEstimate: 0, costUnpriced: 0, costNoRun: 0, costFree: 0,
    costCellText: '—', costTitle: '',
  }
  if (!stats.available) {
    return {
      title, cardTitle, window, headline: t('stats.headline.failed', { window }), summaryLine: window,
      agents: [], totals: zeroTotals, maxTokens: 0, series: null, empty: '',
      footnote: t('stats.unavailable', { message: stats.error }),
    }
  }
  const selected = byAgentRank(stats.agents.filter((agent) => agent.tasks > 0))
  if (selected.length === 0) {
    return {
      title, cardTitle, window, headline: window, summaryLine: window, agents: [], totals: zeroTotals, maxTokens: 0, series: null,
      empty: t('stats.empty'), footnote: t('stats.note.cost'),
    }
  }
  const agents: StatsAgentView[] = selected.map((agent) => {
    const tasks = Math.max(0, agent.tasks)
    const live = Math.max(0, Math.min(agent.live, tasks))
    const settled = Math.max(0, tasks - live)
    const done = Math.max(0, Math.min(statOf(agent.outcomes, 'DONE'), settled))
    const partial = Math.max(0, Math.min(statOf(agent.outcomes, 'PARTIAL'), settled - done))
    const unfinished = Math.max(0, settled - done - partial)
    return {
      agent: agent.agent, label: _agentLabel(agent.agent), tasks, settled, done, partial, unfinished, live,
      tokens: agent.tokensTotal, tokensUnknown: agent.tokensUnknown, tokensText: statsTokensText(agent.tokensTotal, agent.tokensUnknown),
      costText: statsCostText(agent, t), costTitle: statsCostTitle(agent, t), share: 0,
      doneShare: ratio(done, settled), partialShare: ratio(partial, settled),
      unfinishedShare: ratio(unfinished, settled), liveShare: ratio(live, tasks),
    }
  })
  const maxTokens = Math.max(0, ...agents.map((agent) => agent.tokens))
  for (const agent of agents) agent.share = ratio(agent.tokens, maxTokens)
  const totals: StatsTotalsView = { ...zeroTotals }
  for (const [at, agent] of agents.entries()) {
    const raw = selected[at]!
    totals.tasks += agent.tasks
    totals.settled += agent.settled
    totals.done += agent.done
    totals.partial += agent.partial
    totals.unfinished += agent.unfinished
    totals.live += agent.live
    totals.tokens += agent.tokens
    totals.tokensUnknown += raw.tokensUnknown
    totals.costUsdEstimate += raw.costUsdEstimate
    totals.costUnpriced += raw.costUnpriced
    totals.costNoRun += raw.costNoRun ?? 0
    totals.costFree += raw.costFree
  }
  totals.tokensText = statsTokensText(totals.tokens, totals.tokensUnknown)
  totals.costText = statsCostText(totals, t)
  totals.costCellText = totals.costUsdEstimate > 0 ? statsTotalText(totals.costUsdEstimate) : totals.costText
  totals.costTitle = statsCostTitle(totals, t)
  totals.doneShare = ratio(totals.done, totals.settled)
  totals.partialShare = ratio(totals.partial, totals.settled)
  totals.unfinishedShare = ratio(totals.unfinished, totals.settled)
  totals.liveShare = ratio(totals.live, totals.tasks)
  const headline = [
    window,
    t('stats.tasks', { n: totals.tasks }),
    t('stats.tokens', { tokens: totals.tokensText }),
    t('stats.costEstimate', { cost: totals.costText }),
  ].join(' · ')
  return {
    title, cardTitle, window, headline,
    summaryLine: [t('stats.tasks', { n: totals.tasks }), t('stats.tokens', { tokens: totals.tokensText }), t('stats.costEstimate', { cost: totals.costText })].join(' · '),
    agents, totals, maxTokens, series: statsSeries(stats, agents), empty: '',
    footnote: t('stats.note.cost'),
  }
}

/**
 * Patrol coverage as two short tables behind one fold (2026-10-04 redesign, kcn: 「area 那个做的就
 * 很多很杂乱」). The fold's summary is the headline, so a reader who never opens it still learns
 * whether anything is open: its key is the title, its value on the right is the conclusion. Inside,
 * every number has a column and is said once:
 *
 *   areas   open filed issues per area, most first, each with its share of the largest; the areas
 *           with none share one line. This is where findings belong, NOT where patrol looked
 *           (rounds.tsv has no area), and the one caption under the heading says so.
 *   lenses  one row per lens. Lenses with an open issue or a failed last run come first ("needs a
 *           look"), then the rest most recently run first, so the rotation gap reads down the
 *           `when` column: last run, recorded attempts, open issues; under it the last round with
 *           its verdict and what it filed (the same words and links as a round row). The number of
 *           recorded attempts also carries a bar against the busiest lens; no count is inferred.
 *
 * What is wrong with the sources (unreadable history, inventory or issue labels) is `alerts`,
 * said only when it happens; the provenance every reading has (how many records, since when, the
 * issue snapshot's time) is the one `footnote` line. No count is inferred: unknown stays unknown.
 */
export type CoverageView = {
  title: string
  /** The fold's conclusion: how many areas (or lenses) have open issues, or that it is unknown. */
  conclusion: string
  /**
   * Why the conclusion has weight: `open` (strong ink), `unknown` (the issue source could not be
   * read; warn) or `none` (quiet ink). Colour is never the only channel — `conclusion` says it.
   */
  tone: 'none' | 'open' | 'unknown'
  alerts: string[]
  areaHeading: string
  areaNote: string
  /** Areas with open issues (or an unknown count), most first; `share` is the bar against the largest. */
  areas: Array<{ name: string; open: string; share: number | null; hasOpen: boolean | null; href: string }>
  /** Areas with none, on one line. */
  clear: { label: string; names: Array<{ name: string; href: string }> }
  lensHeading: string
  lensNote: string
  columns: { last: string; runs: string; open: string }
  lenses: Array<{
    name: string; href: string
    /** When it last ran, as a round row says it; null when no round is recorded. */
    when: Fact | null
    runs: string
    /** The runs bar against the busiest lens; null when the count or the scale is unknown. */
    runsShare: number | null
    open: string
    /** Open issues exist (the count is drawn strong); null when unknown. */
    hasOpen: boolean | null
    /** The last round: its id, its verdict, what it filed and the model it ran on. */
    last: { round: string; state: SlotChip | null; filed: Fact | null; model: string } | null
    /** In place of `last` when there is none. */
    none: string
  }>
  footnote: string
  empty: string
}

function progressView(progress: TaskQueueResult['patrol']['progress'], t: Translate, now: number): CoverageView | null {
  if (progress === undefined) return null
  const unknown = t('queue.coverage.unknown')
  const records = progress.records ?? null
  const count = (n: number | null): string => n === null ? unknown : String(n)
  const issues = (label: string): string => 'https://github.com/KCNyu/clawock/issues?q=' + encodeURIComponent('is:issue is:open label:patrol label:' + label)
  const stamp = (ms: number | null, raw: string): string => ms === null || Number.isNaN(ms) ? raw : resetStampOf(t, { resetAt: raw, resetAtMs: ms }, now)
  const listed = progress.areas.filter((a) => a.open !== 0).sort((a, b) => (b.open ?? -1) - (a.open ?? -1) || a.name.localeCompare(b.name))
  const most = Math.max(0, ...listed.map((a) => a.open ?? 0))
  const openAreas = progress.areas.filter((a) => (a.open ?? 0) > 0).length
  const openLenses = progress.lenses.filter((l) => (l.open ?? 0) > 0).length
  const unread = progress.issuesAt === '' || [...progress.areas, ...progress.lenses].some((x) => x.open === null)
  const ended = (l: (typeof progress.lenses)[number]): number => (l.last === null ? null : localStampMs(l.last.endedAt)) ?? -Infinity
  const maxRuns = Math.max(0, ...progress.lenses.map((l) => l.rounds ?? 0))
  const conclusion = openAreas > 0 ? t('queue.coverage.openAreas', { n: openAreas })
    : openLenses > 0 ? t('queue.coverage.openLenses', { n: openLenses })
      : unread ? t('queue.coverage.openUnknown') : t('queue.coverage.openNone')
  return {
    title: t('queue.coverage.title'),
    conclusion,
    tone: openAreas > 0 || openLenses > 0 ? 'open' : unread ? 'unknown' : 'none',
    alerts: [
      ...(records === null ? [t('queue.coverage.unreadable')] : []),
      ...(!progress.lensInventory || !progress.areaInventory ? [t('queue.coverage.inventoryUnreadable')] : []),
      ...(progress.issuesAt === '' ? [t('queue.coverage.issuesUnreadable')] : []),
    ],
    areaHeading: t('queue.coverage.areas'),
    areaNote: t('queue.coverage.areaNote'),
    areas: listed.map((a) => ({ name: a.name, open: count(a.open), share: a.open === null || most === 0 ? null : a.open / most,
      hasOpen: a.open === null ? null : a.open > 0, href: issues('area:' + a.name) })),
    clear: { label: t('queue.coverage.clear'), names: progress.areas.filter((a) => a.open === 0).map((a) => ({ name: a.name, href: issues('area:' + a.name) })) },
    lensHeading: t('queue.coverage.lenses'),
    lensNote: t('queue.coverage.lensNote'),
    columns: { last: t('queue.coverage.col.last'), runs: t('queue.coverage.col.runs'), open: t('queue.coverage.col.open') },
    lenses: [...progress.lenses].sort((a, b) => ended(b) - ended(a) || a.name.localeCompare(b.name)).map((l) => {
      const last = l.last === null ? null : roundRow(l.last, t, now)
      return {
        name: l.name, href: issues('lens:' + l.name),
        when: last?.facts.when ?? null,
        runs: count(l.rounds), runsShare: l.rounds === null || maxRuns === 0 ? null : l.rounds / maxRuns,
        open: count(l.open), hasOpen: l.open === null ? null : l.open > 0,
        last: last === null ? null : { round: l.last!.round, state: last.state, filed: last.facts.filed ?? null, model: last.facts.model?.text ?? '' },
        none: l.rounds === null ? unknown : t('queue.coverage.notRecorded'),
      }
    }),
    footnote: [
      ...(records === null ? [] : [
        t('queue.coverage.records', { n: records }),
        ...(progress.rejected > 0 ? [t('queue.coverage.rejected', { n: progress.rejected })] : []),
        ...(progress.firstAt === '' ? [] : [t('queue.coverage.since', { date: stamp(localStampMs(progress.firstAt), progress.firstAt) })]),
      ]),
      ...(progress.issuesAt === '' ? [] : [t('queue.coverage.issuesAt', { date: stamp(Date.parse(progress.issuesAt), progress.issuesAt) })]),
    ].join(' · '),
    empty: t('queue.coverage.inventoryUnreadable'),
  }
}

/** The last rounds as one thin outcome strip: one segment per round, in the list's order. */
export type PatrolRhythm = {
  /** Newest → oldest, the same order as the list below. */
  bars: Array<{ key: string; round: string; role: StateRole; title: string }>
  /** Nonzero outcome counts, worst first; the words carry the colour. */
  summary: Array<{ role: StateRole; text: string }>
}

/**
 * The outcome strip. The list below is a chronological list; this is the same data as one thin
 * shape: a segment per round, newest first like the list, colour is the round's verdict (the same
 * role its chip uses). Duration is not a second height scale: one 44-minute round flattened the
 * 2–10 minute rounds into a line, so the duration stays in the segment's title and the list, and
 * the strip keeps the one thing a reader scans for — the run of failures.
 */
function patrolRhythm(rounds: PatrolRound[], t: Translate, now: number): PatrolRhythm | null {
  if (rounds.length < 2) return null
  const bars = rounds.map((round) => {
    const view = roundRow(round, t, now)
    const role = view.state?.role ?? 'unknown'
    const title = [round.round, round.axis, view.state?.text, view.facts.took?.text]
      .filter((part): part is string => part !== undefined && part !== '').join(' · ')
    return { key: view.key, round: round.round, role, title }
  })
  const order: StateRole[] = ['fail', 'partial', 'done', 'off', 'unknown']
  const label: Partial<Record<StateRole, string>> = {
    fail: 'queue.rhythm.failed', partial: 'queue.rhythm.partial', done: 'queue.rhythm.done',
    off: 'queue.rhythm.yielded', unknown: 'queue.rhythm.unknown',
  }
  const counts = new Map<StateRole, number>()
  for (const bar of bars) counts.set(bar.role, (counts.get(bar.role) ?? 0) + 1)
  const summary = order.filter((role) => (counts.get(role) ?? 0) > 0)
    .map((role) => ({ role, text: t(label[role] ?? 'queue.rhythm.unknown', { n: counts.get(role) ?? 0 }) }))
  return { bars, summary }
}

/**
 * One item in the patrol round list after collapsing consecutive identical
 * non-filing runs (length >= 3) into a single streak summary. Keeps every
 * round range, axis, latest/oldest time and average duration without turning a
 * stuck loop into 8 near-identical lines.
 */
export type PatrolRunItem =
  | { kind: 'round'; row: RowView }
  | {
    kind: 'streak'
    state: SlotChip
    count: number
    firstRound: string
    lastRound: string
    axis: string
    model: string | null
    latestWhen: string
    oldestWhen: string
    avgTook: string | null
  }

export function patrolRuns(rounds: readonly PatrolRound[], rows: readonly RowView[], t: Translate): PatrolRunItem[] {
  const out: PatrolRunItem[] = []
  let i = 0
  while (i < rounds.length) {
    const r0 = rounds[i]!
    const v0 = rows[i]!
    const canGroup = v0.state !== null && v0.facts.filed == null
    if (!canGroup) {
      out.push({ kind: 'round', row: v0 })
      i += 1
      continue
    }
    const sig = (round: PatrolRound, view: RowView): string => [
      view.state?.role ?? '',
      view.state?.text ?? '',
      round.axis,
    ].join('\0')
    const key = sig(r0, v0)
    let j = i + 1
    while (j < rounds.length) {
      const rj = rounds[j]!
      const vj = rows[j]!
      if (vj.state === null || vj.facts.filed != null || sig(rj, vj) !== key) break
      j += 1
    }
    const count = j - i
    if (count >= 3) {
      const slice = rounds.slice(i, j)
      const seconds = slice.map((r) => r.seconds).filter((s): s is number => s !== null)
      const avgSec = seconds.length === slice.length && seconds.length > 0
        ? seconds.reduce((sum, s) => sum + s, 0) / seconds.length
        : null
      out.push({
        kind: 'streak',
        state: v0.state!,
        count,
        firstRound: r0.round,
        lastRound: rounds[j - 1]!.round,
        axis: r0.axis,
        model: v0.facts.model?.text ?? null,
        latestWhen: v0.facts.when?.text ?? '',
        oldestWhen: rows[j - 1]!.facts.when?.text ?? '',
        avgTook: avgSec === null ? null : durationOf(t, Math.round(avgSec) * 1000),
      })
    } else {
      for (let k = i; k < j; k += 1) out.push({ kind: 'round', row: rows[k]! })
    }
    i = j
  }
  return out
}

/**
 * Patrol: a section head (the phase as its state chip, the live status as its
 * caption), and one chronological history group. The raw supervisor journal
 * is not a task conclusion; the head already projects its useful status.
 */
export function patrolSection(result: TaskQueueResult | null, t: Translate, now: number): {
  head: RowView; rounds: RowView[]; runs: PatrolRunItem[]; rhythm: PatrolRhythm | null; progress: CoverageView | null
  rotation: {
    active: { agent: string; model: string; task: string } | null
    pool: string[]
    poolCurrent: string
    poolNext: string
    last: { agent: string; model: string; round: string } | null
  }
} | null {
  if (result === null || !result.available) return null
  const patrol = result.patrol
  const liveRound = result.active.find((task) => task.patrol) ?? null
  const pool = _poolPosition(result)
  const rawRounds = patrol.rounds ?? []
  const lastRound = rawRounds[0] ?? null
  const roundRows = rawRounds.map((round) => roundRow(round, t, now))
  return {
    head: {
      kind: 'head', key: 'head-patrol', lead: { section: 'patrol' }, name: t('queue.patrolHeading'),
      state: { text: t('queue.patrolState.' + patrol.phase), role: PATROL_ROLE[patrol.phase] ?? 'unknown', title: patrolPhraseOf(result, t, now) },
      facts: {},
      caption: patrolCaption(result, t, now),
      attrs: { 'data-tq-patrol': patrol.phase },
    },
    rounds: roundRows,
    runs: patrolRuns(rawRounds, roundRows, t),
    rhythm: patrolRhythm(rawRounds, t, now),
    progress: progressView(patrol.progress, t, now),
    rotation: {
      active: liveRound === null ? null : {
        agent: liveRound.agent, model: liveRound.model || liveRound.modelRequested || '', task: liveRound.id,
      },
      pool: result.opencodePool ?? [],
      poolCurrent: pool?.current ?? '',
      poolNext: pool?.next ?? '',
      last: lastRound === null || lastRound.model === undefined || lastRound.model === '' ? null : {
        agent: lastRound.agent ?? '', model: lastRound.model, round: lastRound.round,
      },
    },
  }
}

/** The ops entry's footer: its version and runner api, or why it is missing / skewed. */
export function opsFooter(result: TaskQueueResult | null, t: Translate): { text: string; bad: boolean; version: string } | null {
  if (result === null || !result.available || result.ops === undefined) return null
  const skew = opsProblem(result, t)
  const ops = result.ops
  return { text: skew !== '' ? skew : t('queue.ops.footer', { v: ops.version, runner: ops.runnerApi }), bad: skew !== '', version: ops.available ? ops.version : 'missing' }
}

/**
 * Why a half of the cell is not (fully) there: a failed or stale queue read, a
 * host without the dispatcher, a failed balance read. `error` is a transport
 * failure (the fetch never answered); an in-band failure arrives in the result.
 */
export function panelNotices(input: { queue: TaskQueueResult | null; queueError: string | null; balances: BalancesResult | null; balanceError: string | null; rowCount: number },
  t: Translate): Array<{ key: string; text: string; bad: boolean }> {
  const { queue, queueError, balances, balanceError, rowCount } = input
  const queueProblem = queueError ?? (queue !== null && (queue.status === 'stale' || queue.status === 'failed') ? queue.message : null)
  const out: Array<{ key: string; text: string; bad: boolean }> = []
  if (queueProblem !== null && queueProblem !== '') {
    // 'failed' is a cold in-band failure: nothing was ever read, so there is no "last read" to show (#2053).
    const cold = queue === null || queue.status === 'failed'
    const asOf = queue?.asOf ? Date.parse(queue.asOf) : NaN
    const text = !cold && Number.isFinite(asOf)
      ? t('panel.staleAt', { message: queueProblem, time: resetStampOf(t, { resetAt: '', resetAtMs: asOf }, Date.now()) })
      : t(cold ? 'queue.readFailed' : 'queue.staleWith', { message: queueProblem })
    out.push({ key: 'qerr', bad: true, text })
  }
  if (queueProblem === null && queue === null) out.push({ key: 'qloading', bad: false, text: t('panel.queueLoading') })
  if (queueProblem === null && queue !== null && !queue.available) out.push({ key: 'qunavailable', bad: false, text: t('panel.queueUnavailable') })
  if (balanceError !== null) {
    out.push({ key: 'berr', bad: true, text: rowCount === 0 ? t('balance.readFailed', { message: balanceError }) : t('balance.staleWith', { message: balanceError }) })
  }
  return out
}

/** One-line pulse of the whole panel: queue state, quota alerts, stale readings, patrol failures. */
export type PanelDigest = {
  parts: string[]
  text: string
  hasAlert: boolean
}

export function panelDigest(
  groups: readonly PanelGroup[],
  queue: TaskQueueResult | null,
  patrol: ReturnType<typeof patrolSection>,
  footer: ReturnType<typeof opsFooter>,
  t: Translate,
): PanelDigest {
  const parts: string[] = []
  let hasAlert = false
  if (queue !== null && queue.available) {
    parts.push(queue.active.length > 0 ? _queueState(t, queue.active).text : t('panel.digest.idle'))
  }
  const alerts: string[] = []
  const staleNames: string[] = []
  for (const group of groups) {
    const row = group.row
    if (row === undefined) continue
    if (row.result.status === 'stale') {
      staleNames.push(group.source.label)
      continue
    }
    if (group.detail?.kind === 'windows') {
      for (const w of group.detail.windows) {
        if (w.state === 'low' && w.percent !== null) {
          alerts.push(`${group.source.label} ${w.label} ${Math.round(w.percent)}%`)
        }
      }
    } else if (row.view.tone === 'low') {
      alerts.push(`${group.source.label} ${row.view.value}`)
    }
  }
  if (alerts.length > 0) {
    hasAlert = true
    parts.push('⚠ ' + alerts.join(' / '))
  }
  if (staleNames.length > 0) {
    parts.push('☾' + t('balance.staleShort') + ' ' + staleNames.join('/'))
  }
  if (patrol !== null) {
    if (patrol.head.state?.role === 'fail') {
      hasAlert = true
      parts.push('✕' + t('queue.patrol.stopped'))
    } else {
      let failStreak = 0
      for (const round of patrol.rounds) {
        if (round.state?.role === 'fail') failStreak += 1
        else break
      }
      if (failStreak >= 2) {
        hasAlert = true
        parts.push('✕' + t('panel.digest.patrolFailStreak', { n: failStreak }))
      }
    }
  }
  if (footer?.bad) {
    hasAlert = true
    parts.push('⚠ ' + t('panel.digest.opsProblem'))
  }
  if (!hasAlert && staleNames.length === 0 && groups.length > 0) {
    parts.push(t('panel.digest.allClear'))
  }
  return { parts, text: parts.join(' · '), hasAlert }
}

/** All live tasks across providers, running first then queued/waiting, with their executor label. */
export type ActiveSection = {
  head: RowView
  rows: Array<{ agentLabel: string; task: DispatchTask; row: RowView }>
}

export function activeSection(groups: readonly PanelGroup[], t: Translate): ActiveSection | null {
  const items: Array<{ agentLabel: string; task: DispatchTask; row: RowView; running: boolean; started: number }> = []
  for (const group of groups) {
    for (const entry of group.tasks) {
      items.push({
        agentLabel: group.source.label,
        task: entry.task,
        row: entry.row,
        running: _slotOf(entry.task) !== null && entry.task.waiting === '',
        started: entry.task.startedAtMs ?? entry.task.queuedAtMs ?? 0,
      })
    }
  }
  if (items.length === 0) return null
  items.sort((a, b) => Number(b.running) - Number(a.running) || a.started - b.started)
  return {
    head: { kind: 'head', key: 'head-active', name: t('panel.activeHeading'), state: null, facts: {} },
    rows: items.map(({ agentLabel, task, row }) => ({ agentLabel, task, row })),
  }
}

/** The whole open panel as data: title, digest, notices, active tasks, a group per source, recent, patrol, footer. */
export type PanelModel = {
  title: string
  digest: PanelDigest
  notices: Array<{ key: string; text: string; bad: boolean }>
  /** Nothing to show yet (or at all) — said instead of the groups. */
  empty: string | null
  active: ActiveSection | null
  groups: PanelGroup[]
  recent: ReturnType<typeof recentSection>
  patrol: ReturnType<typeof patrolSection>
  /** The frozen-result stats fold; null when there is no window to show (an empty window is hidden). */
  stats: StatsView | null
  footer: ReturnType<typeof opsFooter>
}

/** Both halves of the cell as one read left them: an answer, or why there is none. */
export type PanelInput = {
  balances: BalancesResult | null
  balanceError: string | null
  queue: TaskQueueResult | null
  queueError: string | null
  /** The stats layer's own read; absent on a host without the taskStats method. */
  stats?: TaskStats | null
}

export function panelModel(input: PanelInput,
  t: Translate, now: number, open: (id: string) => void = () => {}): PanelModel {
  const rows = balanceRows(input.balances, t, now)
  const byProvider = new Map(rows.map((row) => [row.provider, row] as const))
  const sources = _panelSources(input.balances?.providers ?? [], input.queue)
  const groups = sources.map((source) => panelGroup(source, input.queue, byProvider, t, now, open))
  const patrol = patrolSection(input.queue, t, now)
  const footer = opsFooter(input.queue, t)
  const stats = input.queue?.available === true ? statsView(input.stats, t) : null
  return {
    title: t('panel.title'),
    digest: panelDigest(groups, input.queue, patrol, footer, t),
    notices: panelNotices({ ...input, rowCount: rows.length }, t),
    empty: sources.length === 0 && input.balanceError === null ? (input.balances === null ? t('balance.reading') : t('panel.noSources')) : null,
    active: activeSection(groups, t),
    groups,
    recent: recentSection(input.queue, t, now, open),
    patrol,
    // An empty window is noise in the chip; a failed read is not (its notes say so).
    stats: stats !== null && (stats.agents.length > 0 || stats.empty === '') ? stats : null,
    footer,
  }
}

// ---------------------------------------------------------------------------
// The workbench's signal and queue projections (2026-11-07). Pure functions so
// the sidebar row, the panel icon and the page cannot disagree, and so the
// exact copy the design review fixed can be asserted without a browser.
// ---------------------------------------------------------------------------

const MINUTE_MS = 60_000
const HOUR_MS = 60 * MINUTE_MS
const DAY_MS = 24 * HOUR_MS

/** The signal's compact wait: 45m / 6h / 2d, floored at one minute. */
export function waitShort(ms: number): string {
  const safe = Number.isFinite(ms) && ms > 0 ? ms : 0
  if (safe < HOUR_MS) return Math.max(1, Math.floor(safe / MINUTE_MS)) + 'm'
  if (safe < DAY_MS) return Math.floor(safe / HOUR_MS) + 'h'
  return Math.floor(safe / DAY_MS) + 'd'
}

/** The focus view's precise wait: 45m / 2h 14m / 2d 3h. */
export function waitLong(ms: number): string {
  const safe = Number.isFinite(ms) && ms > 0 ? ms : 0
  const minutes = Math.floor(safe / MINUTE_MS)
  if (safe < HOUR_MS) return Math.max(1, minutes) + 'm'
  if (safe < DAY_MS) {
    const hours = Math.floor(safe / HOUR_MS)
    const rest = minutes - hours * 60
    return rest === 0 ? hours + 'h' : hours + 'h ' + rest + 'm'
  }
  const days = Math.floor(safe / DAY_MS)
  const hours = Math.floor((safe - days * DAY_MS) / HOUR_MS)
  return hours === 0 ? days + 'd' : days + 'd ' + hours + 'h'
}

/**
 * The accessible wait: 45 分钟 / 6 小时 / 2 天 3 小时, through the copy table
 * so the English surface never borrows the Chinese units.
 */
export function waitSpoken(ms: number, t: Translate): string {
  const safe = Number.isFinite(ms) && ms > 0 ? ms : 0
  const minutes = Math.floor(safe / MINUTE_MS)
  if (safe < HOUR_MS) {
    const n = Math.max(1, minutes)
    return t(n === 1 ? 'time.minuteOne' : 'time.minuteMany', { n: String(n) })
  }
  if (safe < DAY_MS) {
    const hours = Math.floor(safe / HOUR_MS)
    const rest = minutes - hours * 60
    if (rest === 0) return t(hours === 1 ? 'time.hourOne' : 'time.hourMany', { n: String(hours) })
    return t('time.hoursMinutes', { h: String(hours), m: String(rest) })
  }
  const days = Math.floor(safe / DAY_MS)
  const hours = Math.floor((safe - days * DAY_MS) / HOUR_MS)
  if (hours === 0) return t(days === 1 ? 'time.dayOne' : 'time.dayMany', { n: String(days) })
  return t('time.daysHours', { d: String(days), h: String(hours) })
}

/** Stuck is the red state: the runner's blocked stage or an abnormal end. */
export function isStuckTask(task: DispatchTask): boolean {
  const stage = task.stage ?? ''
  return stage === 'person/blocked' || ['blocked', 'failed', 'timeout', 'quota'].includes(task.state)
}

/** How long a pending task has waited: since it ended, else since its last write. */
export function waitedOf(task: DispatchTask, now: number): number {
  const since = task.finishedAtMs ?? task.updatedAtMs ?? now
  return Math.max(0, now - since)
}

/** Total work for the badges, with stuck and review counts for their own labels. */
export type WorkbenchCounts = {
  total: number
  stuck: number
  /** Not stuck: the `待你处理` group. */
  pending: number
  oldestMs: number
  /** The oldest wait among `待你处理` only; it prints on that group's header. */
  oldestPendingMs: number
}

export function workbenchCounts(tasks: DispatchTask[], now: number): WorkbenchCounts {
  let stuck = 0
  let pending = 0
  let oldestMs = 0
  let oldestPendingMs = 0
  for (const task of tasks) {
    const waited = waitedOf(task, now)
    if (waited > oldestMs) oldestMs = waited
    if (isStuckTask(task)) {
      stuck += 1
    } else {
      pending += 1
      if (waited > oldestPendingMs) oldestPendingMs = waited
    }
  }
  return { total: tasks.length, stuck, pending, oldestMs, oldestPendingMs }
}

export type SignalView = WorkbenchCounts & {
  /** The host row's aria-label and title: 工作台，7 件待处理，最旧 5 天. */
  aria: string
  /** At least one stuck task: the badge takes the error colour. */
  red: boolean
  /** danger with a stuck task, neutral otherwise; zero never renders a badge. */
  tone: 'danger' | 'neutral'
  /** The badge is the count itself, so both surfaces agree without a second format. */
  badge: string
}

/**
 * The panellist badge and host-row label from one list. The badge is the
 * permanent count; the footer signal row was removed (2026-11-07).
 */
export function signalView(tasks: DispatchTask[], t: Translate, now: number): SignalView {
  const counts = workbenchCounts(tasks, now)
  return {
    ...counts,
    aria: t('signal.rowLabel', { n: String(counts.total), time: waitSpoken(counts.oldestMs, t) }),
    // The count is not an alarm (kcn's review): red belongs to a broken
    // provider only, so the badge stays neutral even when a task is stuck.
    red: false,
    tone: 'neutral',
    badge: counts.total > 99 ? '99+' : String(counts.total),
  }
}

/** Queue sections keep the host's oldest-first order inside each group. */
export function splitPending(tasks: DispatchTask[]): { stuck: DispatchTask[]; review: DispatchTask[] } {
  return { stuck: tasks.filter(isStuckTask), review: tasks.filter((task) => !isStuckTask(task)) }
}

/** A row's second line: the first sentence of NEEDS, one line, bounded. */
export function firstSentence(text: string, max = 120): string {
  const flat = text.replace(/`([^`]*)`/g, '$1').replace(/\*\*([^*]+)\*\*/g, '$1').replace(/\s+/g, ' ').trim()
  if (flat === '') return ''
  const match = /[。！？!?]|\.(?=\s|$)/.exec(flat)
  const sentence = match === null ? flat : flat.slice(0, match.index + (match[0] === '.' ? 0 : 1))
  return sentence.length <= max ? sentence : sentence.slice(0, max).trimEnd() + '…'
}

/** A task's display title: the meta name, else its id. */
export function taskTitle(task: DispatchTask): string {
  return task.name.trim() === '' ? task.id : task.name
}
