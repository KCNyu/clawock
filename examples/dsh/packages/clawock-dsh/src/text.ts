/**
 * The task chip's provider panel as conservative Markdown: the chat rendering of the same
 * panel.ts model the sidebar draws, for a chat reply (OpenClaw `/dispatch-list`).
 * It decides nothing — groups, rows, words and order all come from the model.
 * Only the drawing is its own: a role is a character where the chip has
 * a glyph, a window's used share is a bar of blocks where the chip has a
 * hairline, and nothing relies on colour or on a monospaced font (WeChat has
 * neither).
 */
import { FACT_ORDER, ROW_KINDS, type Fact, type FactSlot, type PanelModel, type PatrolRunItem, type ReceiptState, type RowView, type StateRole, type StatsView } from './panel.ts'
import type { Translate } from './copy.ts'

/** A role's glyph as one character, in the shape the chip draws (panel.ts STATE_ROLES). */
export const ROLE_MARK: Record<StateRole, string> = {
  run: '●', queue: '○', sleep: '☾', wait: '⌛', done: '✓', partial: '◐', fail: '✕', off: '⊖', unknown: '?', fallback: '↩',
}

const RECEIPT_MARK: Record<ReceiptState, string> = { sent: '✓', failed: '✕', unknown: '?', planned: '…' }

const BAR_CELLS = 10

/** A used share as a bar of blocks: ▓ used, ░ left. */
export function bar(fill: number | null): string {
  if (fill === null) return '░'.repeat(BAR_CELLS)
  const used = Math.max(0, Math.min(BAR_CELLS, Math.round(fill / (100 / BAR_CELLS))))
  return '▓'.repeat(used) + '░'.repeat(BAR_CELLS - used)
}

function factText(fact: Fact, t: Translate): string {
  const words = fact.receipts != null
    ? fact.receipts.map(({ ch, state }) => t('queue.ch.' + ch) + RECEIPT_MARK[state]).join(' ')
    : fact.text
  return fact.mark == null ? words : words + ' ' + ROLE_MARK[fact.mark.role] + fact.mark.text
}

/**
 * One row on one line, then a head's caption on the next.
 *
 * A list row (a task, an ended task, a round) LEADS with its state: a chat has no columns, so
 * the start of the line is the only place every row shares, and what a reader scans a list for
 * is the state (is anything stuck, did it fail). A head (a source, a section) leads with its
 * name, then its reading and state. `warn: false` leaves the low mark off a source's reading
 * when a window line below carries it (see panelText).
 */
export function rowText(view: RowView, t: Translate, opts: { warn?: boolean } = {}): string[] {
  const kind = ROW_KINDS[view.kind]
  // The same used tier as the chip: a quota reading is low when its TIGHTEST
  // window is low, not when the headline window happens to be. Money has no
  // tier and keeps its own low reading.
  const low = view.value != null && (view.value.level !== null ? view.value.level === 'low' : view.value.tone === 'low')
  const value = kind.value && view.value != null
    ? (low && opts.warn !== false ? '⚠' : '')
      + (view.value.unit === undefined ? '' : view.value.unit + ' ') + view.value.text
    : null
  const state = view.state === null ? null : ROLE_MARK[view.state.role] + view.state.text
  const facts = FACT_ORDER.filter((slot) => kind.facts.includes(slot) && view.facts[slot] != null)
    .map((slot) => factText(view.facts[slot]!, t))
    .filter((text) => text !== '')
  const listed = view.kind === 'task' || view.kind === 'ended' || view.kind === 'round'
  const line = (listed ? [state, view.name] : [view.name, value, state]).filter((part) => part !== null && part !== '').join(listed ? ' · ' : '  ')
  const caption = (view.caption ?? []).map((part) => part.text).filter((text) => text !== '')
  return [
    facts.length === 0 ? line : line + ' · ' + facts.join(' · '),
    ...(caption.length === 0 ? [] : [caption.join(' · ')]),
  ]
}

// Dynamic row words are literal text, never Markdown markup supplied by a task name.
const literal = (text: string): string => text.replace(/([\\`*_[\]<>])/g, '\\$1').replace(/[\r\n]+/g, ' ')
const prose = (lines: string[]): string[] => lines.map(literal)

const CHAT_ACTIVE_FACTS: readonly FactSlot[] = ['model', 'tries', 'when', 'took', 'cost']
const CHAT_ENDED_FACTS: readonly FactSlot[] = ['model', 'when', 'took', 'cost', 'receipt']

function rowFacts(view: RowView, order: readonly FactSlot[], t: Translate): string[] {
  const allowed = ROW_KINDS[view.kind].facts
  return order
    .filter((slot) => allowed.includes(slot) && view.facts[slot] != null)
    .map((slot) => factText(view.facts[slot]!, t))
    .filter((text) => text !== '')
}

function taskBlock(out: string[], view: RowView, order: readonly FactSlot[], t: Translate, leadMeta?: string): void {
  const state = view.state === null ? null : ROLE_MARK[view.state.role] + view.state.text
  const title = (state === null ? '' : literal(state) + ' · ') + '**' + literal(view.name) + '**'
  const meta = [
    ...(leadMeta !== undefined && leadMeta !== '' ? [leadMeta] : []),
    ...rowFacts(view, order, t),
  ]
  out.push('', title)
  if (meta.length > 0) out.push('- ' + literal(meta.join(' · ')))
}

function patrolRunLine(item: PatrolRunItem, t: Translate): string {
  if (item.kind === 'round') return '- ' + literal(rowText(item.row, t)[0]!)
  const stateLabel = ROLE_MARK[item.state.role] + t('panel.patrol.streak', { state: item.state.text, n: item.count })
  const range = item.firstRound + '–' + item.lastRound
  const whenPart = item.latestWhen === '' ? ''
    : item.oldestWhen !== '' && item.oldestWhen !== item.latestWhen
      ? t('panel.patrol.streakSpan', { latest: item.latestWhen, oldest: item.oldestWhen })
      : t('panel.patrol.streakLatest', { time: item.latestWhen })
  const tookPart = item.avgTook === null ? '' : t('panel.patrol.streakAvg', { time: item.avgTook })
  const parts = [stateLabel, range, item.axis, whenPart, tookPart].filter((part) => part !== '')
  return '- ' + literal(parts.join(' · '))
}

/**
 * The message, top to bottom in the model's order. Three levels and no more:
 * the title (H1) with a one-line pulse blockquote right underneath; the four
 * sections (H2: active tasks when any, quotas, recently ended, patrol); inside
 * each section, a bold head/title line with flat list items underneath so every
 * fact keeps its own line across WeChat, Telegram and plain Markdown.
 *
 * A source's low mark sits on the window that is at its limit, not on the
 * headline reading; stale sources carry their stale badge on the headline so
 * an old reading cannot be misread as live. Consecutive zero-usage windows
 * without a reset stamp share one compact line (keeping every window label and
 * percentage); patrol uses the model's `runs` (collapsing >=3 identical
 * non-filing rounds into a single streak line) plus its `rhythm` summary.
 */
export function panelText(model: PanelModel, t: Translate): string {
  const out: string[] = ['# ' + literal(model.title)]
  if (model.digest.text !== '') out.push('> ' + literal(model.digest.text))
  for (const note of model.notices) out.push((note.bad ? '⚠ ' : '') + literal(note.text))
  if (model.empty !== null) out.push(literal(model.empty))
  if (model.active !== null) {
    out.push('', '## ' + literal(model.active.head.name))
    for (const { agentLabel, row } of model.active.rows) {
      taskBlock(out, row, CHAT_ACTIVE_FACTS, t, agentLabel)
    }
  }
  if (model.groups.length > 0) {
    out.push('', '## ' + literal(t('panel.quotaHeading')))
  }
  for (const group of model.groups) {
    out.push('')
    const windows = group.detail?.kind === 'windows' ? group.detail.windows : []
    const [head, ...caption] = rowText(group.head, t, { warn: !windows.some((w) => w.state === 'low') })
    const name = group.head.name
    const reading = '**' + literal(name) + '**' + literal(head!.slice(name.length).replace(/^ +/, ' '))
    const staleMark = group.head.value?.stale ? [ROLE_MARK.sleep + literal(t('balance.staleShort'))] : []
    out.push([reading, ...staleMark, ...prose(caption)].join(' · '))
    if (group.balanceNote !== null) out.push('- ⚠ ' + literal(group.balanceNote))
    let wi = 0
    while (wi < windows.length) {
      const w = windows[wi]!
      const isQuietZero = w.percent === 0 && w.reset === '' && w.state !== 'low'
      if (isQuietZero) {
        const zeroRun: typeof windows = [w]
        let wj = wi + 1
        while (wj < windows.length) {
          const next = windows[wj]!
          if (next.percent === 0 && next.reset === '' && next.state !== 'low') {
            zeroRun.push(next)
            wj += 1
          } else {
            break
          }
        }
        out.push('- ' + zeroRun.map((item) => `**${literal(item.label)}** ${t('balance.usedValue', { percent: '0%' })}`).join(' · '))
        wi = wj
        continue
      }
      const pct = w.percent === null ? '—' : t('balance.usedValue', { percent: Math.round(w.percent) + '%' })
      out.push(`- **${literal(w.label)}** ${bar(w.fill)} ${pct}` + (w.state === 'low' ? ' ⚠' : '') + (w.reset === '' ? '' : ' ↻' + literal(w.reset)))
      wi += 1
    }
    if (group.detail?.kind === 'text') out.push('- ' + literal(group.detail.text))
    for (const note of group.notes) out.push('- ' + literal(note))
    if (model.active === null) {
      for (const { row } of group.tasks) out.push('- ' + literal(rowText(row, t)[0]!))
    }
  }
  if (model.recent !== null) {
    out.push('', '## ' + literal(rowText(model.recent.head, t)[0]!))
    for (const row of model.recent.rows) {
      taskBlock(out, row, CHAT_ENDED_FACTS, t)
    }
  }
  if (model.patrol !== null) {
    const patrolState = model.patrol.head.state === null ? null
      : ROLE_MARK[model.patrol.head.state.role] + model.patrol.head.state.text
    const patrolHeading = [model.patrol.head.name, patrolState].filter((part): part is string => part !== null && part !== '').join(' · ')
    const [, ...caption] = rowText(model.patrol.head, t)
    const rhythmPart = model.patrol.rhythm === null ? []
      : [t('panel.patrol.rhythm', { n: model.patrol.rounds.length, summary: model.patrol.rhythm.summary.map((s) => s.text).join(' · ') })]
    const captionLine = [...prose(caption), ...prose(rhythmPart)].filter((part) => part !== '').join(' · ')
    out.push('', '## ' + literal(patrolHeading))
    if (captionLine !== '') out.push(captionLine)
    for (const item of model.patrol.runs) out.push(patrolRunLine(item, t))
    for (const alert of model.patrol.progress?.alerts ?? []) out.push('- ⚠ ' + literal(alert))
  }
  if (model.footer !== null) out.push('', '---', literal((model.footer.bad ? '⚠ ' : '') + model.footer.text))
  return out.join('\n')
}

/** One Markdown table cell: a literal `|` would open a column, so escape it. */
const cell = (text: string): string => text.replace(/([\\`*_[\]<>|])/g, '\\$1').replace(/[\r\n]+/g, ' ')

/**
 * `/dispatch-stats`: a table by default (the WeChat channel passes tables through its
 * Markdown filter; `plain` is the bar fallback for a client that shows the pipes).
 * The title carries the total and live count; the table carries the ended-task rows.
 * No trailing prose: the only caveat is the column header's "API estimate", and the
 * chip's chart layer keeps the one-line "not subscription quota" note.
 */
export function statsText(view: StatsView, t: Translate, plain = false): string {
  const hasRows = view.agents.length > 0
  const title = view.title + ' · ' + view.window + (hasRows
    ? ' · ' + (view.totals.live > 0
      ? t('stats.title.countLive', { n: view.totals.tasks, live: view.totals.live })
      : t('stats.title.count', { n: view.totals.tasks }))
    : '')
  const out = ['# ' + literal(title)]
  if (view.empty !== '') {
    out.push('', literal(view.empty))
    return out.join('\n')
  }
  if (!hasRows) {
    out.push('', literal(view.headline), '', literal(view.footnote))
    return out.join('\n')
  }
  if (plain) {
    out.push('', literal([t('stats.tokens', { tokens: view.totals.tokensText }), t('stats.costEstimate', { cost: view.totals.costText })].join(' · ')))
    for (const agent of view.agents) {
      out.push('', literal(agent.label + '  ' + bar(agent.share * 100) + '  ' + agent.tokensText + ' · ' + agent.costText))
      const parts = [
        t('stats.table.settled') + ' ' + agent.settled,
        t('stats.table.done') + ' ' + agent.done,
        t('stats.table.partial') + ' ' + agent.partial,
        t('stats.table.unfinished') + ' ' + agent.unfinished,
        ...(agent.live > 0 ? [t('stats.card.live', { n: agent.live })] : []),
      ]
      out.push(literal(parts.join(' · ')))
    }
    return out.join('\n')
  }
  const header = [
    t('stats.table.agent'), t('stats.table.doneSettled'),
    t('stats.table.partial'), t('stats.table.unfinished'), t('stats.table.tokens'),
  ]
  const row = (label: string, a: { settled: number; done: number; partial: number; unfinished: number; tokensText: string; costText: string }): string[] =>
    [label, a.done + '/' + a.settled, String(a.partial), String(a.unfinished), a.tokensText + ' · ' + a.costText]
  // Match clawock.visual_width for the raw CJK/ASCII table. Prose uses no padding.
  const width = (text: string): number => Array.from(text).reduce((n, ch) =>
    n + (/\p{Mark}/u.test(ch) ? 0 : /[\p{Script=Han}\p{Script=Hangul}\p{Script=Hiragana}\p{Script=Katakana}、-〿！-～\p{Emoji_Presentation}]/u.test(ch) ? 2 : 1), 0)
  const rows = [header, ...view.agents.map(a => row(a.label, a)), row(t('stats.table.total'), view.totals)]
    .map(cells => cells.map(cell))
  const widths = header.map((_, i) => Math.max(3, ...rows.map(cells => width(cells[i]!))))
  out.push('')
  rows.forEach((cells, r) => {
    out.push('| ' + cells.map((value, i) => {
      const spaces = ' '.repeat(widths[i]! - width(value))
      return i === 0 ? value + spaces : spaces + value
    }).join(' | ') + ' |')
    if (r === 0) out.push('|' + widths.map(w => '-'.repeat(w + 2)).join('|') + '|')
  })
  return out.join('\n')
}
