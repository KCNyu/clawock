/**
 * Shared Workbench presentation: the glyphs, formatters, chips and small
 * building blocks every surface uses. Split out of the client entry so the
 * page composes named pieces instead of one 4,000-line module — the same shape
 * the host's Automation tasks page uses (one page module, per-surface modules,
 * one shared set of controls).
 */
import type * as React from 'react'
import { cx, h, useEffect, useState, type Translate } from './base.ts'
import { Button, Field, SectionHeading } from './primitives.ts'
import { BRAND_MARKS, type BrandMarkName, type BrandMarkPath } from '../brand-marks.ts'
import type { DispatchTask, QueueActionResult, TaskQueueResult } from '../types.ts'
import { STATE_ROLES, _notifyState, notifyChannels, type PanelSource, type ReceiptState, type SlotChip, type StateRole } from '../panel.ts'

const BRAND_OF: Record<string, BrandMarkName> = {
  claude: 'claude',
  codex: 'codex',
  opencode: 'opencode',
  minimax: 'minimax',
  mcode: 'minimax',
  agy: 'antigravity',
  antigravity: 'antigravity',
  gemini: 'antigravity',
}

/** One real brand mark, bound to the surrounding ink; no hand-drawn stand-in. */
export function renderBrandMark(name: BrandMarkName, size: number, data: Record<string, string>): React.ReactElement {
  const mark = BRAND_MARKS[name]
  return h('svg', {
    className: cx('tq-agent-glyph'), width: size, height: size, viewBox: mark.viewBox, 'aria-hidden': 'true', ...data,
  }, ...mark.paths.map((part: BrandMarkPath, index: number) => h('path', {
    key: index, d: part.d, fill: 'currentColor',
    ...(part.fillRule === undefined ? {} : { fillRule: part.fillRule }),
    ...(part.clipRule === undefined ? {} : { clipRule: part.clipRule }),
    ...(part.transform === undefined ? {} : { transform: part.transform }),
  })))
}

/** The agent's mark: dsh keeps the host's whale; named agents use their real logo. */
export function renderAgentGlyph(agent: string, size = 14): React.ReactElement {
  if (agent === 'dsh') return renderWhale(size, { 'data-tq-agent': agent })
  const mark = BRAND_OF[agent]
  if (mark !== undefined) return renderBrandMark(mark, size, { 'data-tq-agent': agent })
  // An agent with no published mark is a neutral ring, never an invented logo.
  return h('svg', {
    className: cx('tq-agent-glyph'), width: size, height: size, viewBox: '0 0 14 14', 'aria-hidden': 'true', 'data-tq-agent': agent,
  }, h('circle', { stroke: 'currentColor', strokeWidth: 1.25, fill: 'none', cx: 7, cy: 7, r: 5 }))
}

const RECEIPT_GLYPH: Record<ReceiptState, string> = {
  sent: 'M1.6 5.2L3.6 7.2L8.4 2.4', failed: 'M2.2 2.2L7.8 7.8M7.8 2.2L2.2 7.8',
  unknown: 'M3.3 3.4a1.7 1.7 0 1 1 2.3 1.6C5.1 5.2 5 5.5 5 6M5 8v.1', planned: 'M2.2 5H7.8',
}

export function renderNotifyIcons(task: DispatchTask, t: Translate, live: boolean): React.ReactElement | null {
  return renderReceipts(notifyChannels(task).map((ch) => ({ ch, state: _notifyState(task, ch, live) })), t)
}

export function renderReceipts(receipts: ReadonlyArray<{ ch: string; state: ReceiptState }>, t: Translate): React.ReactElement | null {
  if (receipts.length === 0) return null
  const said = receipts.map(({ ch, state }) => t('queue.notify.' + state, { ch: t('queue.ch.' + ch) })).join(' · ')
  return h('span', { className: cx('tq-notify'), role: 'img', 'aria-label': said, title: said + ' — ' + t('queue.receiptLegend') },
    receipts.map(({ ch, state }) => {
      return h('span', { key: ch, className: cx('tq-receipt'), 'data-tq-notify': ch, 'data-state': state },
        h('svg', { className: cx('tq-notify-glyph'), width: 12, height: 12, viewBox: '0 0 12 12', 'aria-hidden': 'true' },
          ch === 'telegram'
            ? h('path', { d: 'M1.5 5.6L10.5 2L8.9 10L6.1 7.9L4.8 9.3L4.7 7L8.4 3.9L3.9 6.5Z', fill: 'currentColor' })
            : ch === 'weixin'
              ? h('path', { d: 'M4.6 2C2.6 2 1 3.3 1 5c0 .9.5 1.7 1.2 2.3L1.9 8.6l1.5-.8c.4.1.8.2 1.2.2h.2A2.8 2.8 0 0 1 7.6 5.3c.5 0 .9.1 1.3.2C8.6 3.5 6.8 2 4.6 2ZM7.6 6.1c-1.5 0-2.7 1-2.7 2.2s1.2 2.2 2.7 2.2c.3 0 .6 0 .9-.1l1.2.6-.3-1c.6-.4 1-1 1-1.7 0-1.2-1.2-2.2-2.8-2.2Z', fill: 'currentColor' })
              : h('circle', { cx: 6, cy: 6, r: 3, fill: 'currentColor' })),
        h('svg', { className: cx('tq-receipt-glyph'), width: 10, height: 10, viewBox: '0 0 10 10', 'aria-hidden': 'true' },
          h('path', { d: RECEIPT_GLYPH[state], stroke: 'currentColor', strokeWidth: 1.4, fill: 'none', strokeLinecap: 'round', strokeLinejoin: 'round' })))
    }))
}

// ---- Rows: one grid for every line of the cell -----------------------------------

export function renderRoleGlyph(role: StateRole): React.ReactElement {
  return h('svg', { className: cx('tq-role-glyph'), width: 10, height: 10, viewBox: '0 0 10 10', 'aria-hidden': 'true' },
    STATE_ROLES[role].glyph.map((part, i) => part.paint === 'fill'
      ? h('path', { key: i, d: part.d, fill: 'currentColor' })
      : h('path', { key: i, d: part.d, stroke: 'currentColor', strokeWidth: 1.3, fill: 'none', strokeLinecap: 'round', strokeLinejoin: 'round' })))
}

/** THE chip: a row's one state, in its role (bed + glyph + word). */
export function renderChip(chip: SlotChip, opts: { key?: string; slot?: string } = {}): React.ReactElement {
  return h('span', {
    className: cx('tq-chip'), key: opts.key ?? opts.slot ?? chip.text,
    'data-role': chip.role, 'data-bed': STATE_ROLES[chip.role].bed, 'data-tq-chip': opts.slot, title: chip.title ?? chip.text,
  }, renderRoleGlyph(chip.role), h('span', { className: cx('tq-chip-text') }, chip.text))
}

export function foldChevron(): React.ReactElement {
  // One chevron glyph for the workbench folds and the old detail's folds;
  // only the class that owns the rotation differs.
  return renderWorkbenchChevron(12, 'tq-fold-chev')
}

/**
 * The chart's four roles, the same mapping as the stats card's completion bar: done is the
 * business blue, a partial/preempted round is warn amber, a failed round is error red, and
 * anything with no verdict is idle grey. The chip beside a row keeps its own role; the chart
 * is a summary and uses the chart scale, exactly as the stats bar does.
 */
export function chartRole(role: StateRole | null | undefined): 'done' | 'partial' | 'fail' | 'idle' {
  return role === 'done' ? 'done' : role === 'partial' ? 'partial' : role === 'fail' ? 'fail' : 'idle'
}

/**
 * The raw supervisor log's fold inside a task's detail. It is the only fold left on the panel:
 * a native <details> whose summary is a hairline capsule. The patrol history is one list and the
 * coverage is a page; neither is a fold. Opening is immediate; the content fades in.
 */
export function renderFold(kind: string, label: string, children: Array<React.ReactElement | null>): React.ReactElement {
  return h('details', { className: cx('tq-fold', 'tq-fold-pill'), key: 'fold-' + kind, 'data-tq-fold': kind },
    h('summary', { className: cx('tq-fold-summary') },
      h('span', { className: cx('tq-fold-label') }, label),
      foldChevron()),
    h('div', { className: cx('tq-fold-body') }, ...children))
}

const DEEPSEEK_WHALE = 'M22.9168 1.43018C22.6713 1.31018 22.5658 1.53918 22.4223 1.65519C22.3733 1.69269 22.3318 1.74169 22.2903 1.78669C21.9317 2.1697 21.5127 2.42121 20.9657 2.39121C20.1657 2.34621 19.4827 2.59771 18.8787 3.20973C18.7502 2.45521 18.3236 2.0047 17.6746 1.71569C17.3351 1.56568 16.9916 1.41518 16.7536 1.08867C16.5876 0.856163 16.5421 0.597155 16.4591 0.341647C16.4061 0.187643 16.3536 0.0301382 16.1761 0.00363739C15.9836 -0.0263635 15.9081 0.135141 15.8326 0.270145C15.5306 0.822162 15.4136 1.43018 15.4251 2.0462C15.4516 3.43174 16.0366 4.53527 17.1991 5.3203C17.3311 5.4103 17.3651 5.5003 17.3236 5.63181C17.2441 5.90231 17.1501 6.16482 17.0671 6.43533C17.0141 6.60784 16.9351 6.64584 16.7501 6.57033C16.1121 6.30383 15.5611 5.90931 15.074 5.4328C14.2475 4.63328 13.5 3.75075 12.568 3.05973C12.349 2.89822 12.13 2.74822 11.9034 2.60522C10.9524 1.68169 12.028 0.923165 12.277 0.833162C12.5375 0.739159 12.3675 0.41615 11.5259 0.42015C10.6844 0.42365 9.91439 0.705658 8.93286 1.08117C8.78935 1.13767 8.63835 1.17867 8.48384 1.21267C7.59332 1.04367 6.66829 1.00617 5.70226 1.11517C3.88321 1.31768 2.43016 2.1777 1.36213 3.64575C0.0790928 5.4103 -0.222916 7.41536 0.146595 9.50642C0.535106 11.7105 1.66014 13.535 3.38869 14.9616C5.18125 16.4406 7.24581 17.1657 9.60138 17.0266C11.0319 16.9441 12.6245 16.7526 14.421 15.2321C14.874 15.4576 15.3496 15.5476 16.1381 15.6151C16.7456 15.6716 17.3306 15.5851 17.7836 15.4911C18.4931 15.3411 18.4441 14.6841 18.1876 14.5636C16.1081 13.595 16.5646 13.9891 16.1496 13.67C17.2061 12.42 18.8202 10.1979 19.3182 7.17235C19.3672 6.83834 19.4297 6.36783 19.4222 6.09732C19.4182 5.93231 19.4562 5.86831 19.6447 5.84931C20.1657 5.78931 20.6712 5.64681 21.1357 5.3913C22.4833 4.65528 23.0268 3.44624 23.1548 1.9972C23.1738 1.77569 23.1508 1.54668 22.9168 1.43018ZM11.1749 14.4736C9.15936 12.889 8.18184 12.3675 7.77832 12.39C7.40081 12.4125 7.46881 12.8445 7.55182 13.126C7.63882 13.404 7.75182 13.5955 7.91033 13.8396C8.01983 14.0011 8.09533 14.2411 7.80083 14.4216C7.15181 14.8231 6.02327 14.2866 5.97027 14.2601C4.65673 13.4865 3.5587 12.4655 2.78467 11.069C2.03715 9.72493 1.60314 8.28289 1.53164 6.74384C1.51264 6.37233 1.62214 6.24082 1.99215 6.17332C2.47916 6.08332 2.98118 6.06432 3.46769 6.13582C5.52476 6.43633 7.27581 7.35586 8.74385 8.8129C9.58188 9.64243 10.2159 10.634 10.8689 11.6025C11.5634 12.631 12.3105 13.611 13.262 14.4146C13.598 14.6961 13.866 14.9101 14.1225 15.0681C13.349 15.1546 12.058 15.1731 11.1749 14.4746L11.1749 14.4736ZM12.141 8.25988C12.141 8.09488 12.273 7.96338 12.439 7.96338C12.4765 7.96338 12.5105 7.97088 12.541 7.98188C12.5825 7.99688 12.6205 8.01938 12.6505 8.05338C12.7035 8.10588 12.7335 8.18088 12.7335 8.25988C12.7335 8.42489 12.6015 8.55639 12.4355 8.55639C12.2695 8.55639 12.141 8.42489 12.141 8.25988ZM15.1415 9.79893C14.949 9.87793 14.7565 9.94544 14.5715 9.95294C14.2845 9.96794 13.9715 9.85143 13.8015 9.70893C13.5375 9.48742 13.3485 9.36342 13.2695 8.97691C13.2355 8.8119 13.2545 8.55639 13.2845 8.40989C13.3525 8.09438 13.277 7.89187 13.0545 7.70787C12.8735 7.55786 12.643 7.51636 12.39 7.51636C12.2955 7.51636 12.209 7.47486 12.1445 7.44136C12.039 7.38886 11.9519 7.25735 12.035 7.09585C12.0615 7.04335 12.19 6.91584 12.22 6.89334C12.5635 6.69784 12.9595 6.76184 13.326 6.90834C13.6655 7.04735 13.9225 7.30236 14.292 7.66287C14.6695 8.09838 14.7375 8.21838 14.9525 8.54539C15.1225 8.8009 15.277 9.06341 15.3831 9.36392C15.4471 9.55142 15.3641 9.70493 15.1415 9.79893Z'

/** The whale in the glyph ink: the DeepSeek balance row and dsh's own tasks (the agent it pays for). */
export function renderWhale(size: number, data: Record<string, string>): React.ReactElement {
  return h('svg', {
    className: cx('tq-agent-glyph'), width: size, height: size, viewBox: '0 -3.06 23.16 23.16', 'aria-hidden': 'true', ...data,
  }, h('path', { d: DEEPSEEK_WHALE, fill: 'currentColor' }))
}

/**
 * The provider identity layer for a row: 14px, the executor glyphs' ink.
 * DeepSeek is its whale (its queue is dsh's, whose glyph is the same whale);
 * a row with an agent wears the agent's glyph; the rest keep a letterform-free
 * outline — MiniMax a wave, anything else a plain ring.
 */
export function renderSourceGlyph(source: PanelSource): React.ReactElement {
  if (source.key === 'deepseek') return renderWhale(16, { 'data-pp-provider': source.key })
  const mark = BRAND_OF[source.key]
  if (mark !== undefined) return renderBrandMark(mark, 16, { 'data-pp-provider': source.key })
  if (source.agent !== null || source.join?.agent) return renderAgentGlyph(source.agent ?? source.join!.agent!)
  // A provider without a published mark is a neutral ring, never an invented logo.
  return h('svg', {
    className: cx('tq-agent-glyph'), width: 16, height: 16, viewBox: '0 0 14 14', 'aria-hidden': 'true', 'data-pp-provider': source.key,
  }, h('circle', { stroke: 'currentColor', strokeWidth: 1.25, fill: 'none', cx: 7, cy: 7, r: 5 }))
}


export type DetailSection = 'status' | 'summary' | 'view' | 'run' | 'allowance' | 'time' | 'usage' | 'notify' | 'end' | 'raw'
export const DETAIL_SECTIONS: Record<'live' | 'ended', readonly DetailSection[]> = {
  live: ['status', 'view', 'run', 'allowance', 'time', 'usage', 'notify', 'end', 'raw'],
  ended: ['status', 'summary', 'view', 'run', 'allowance', 'time', 'usage', 'notify', 'end', 'raw'],
}
export const DETAIL_FIELDS: Partial<Record<DetailSection, readonly string[]>> = {
  run: ['model', 'place', 'deadline', 'retries', 'resumes'],
  allowance: ['agent', 'source', 'windows', 'pool', 'quota'],
  time: ['queued', 'waited', 'started', 'took', 'wakes', 'ended'],
  usage: ['attempts', 'stalls', 'cost', 'tokens'],
  notify: ['notify'],
  raw: ['latest', 'runner', 'session', 'id'],
}
export const DETAIL_FOLDED: readonly DetailSection[] = ['raw']
export type ActionKind = 'view' | 'write' | 'danger'
export const DETAIL_ACTIONS: Record<string, { kind: ActionKind; home: string }> = {
  brief: { kind: 'view', home: 'view' },
  log: { kind: 'view', home: 'view' },
  timeline: { kind: 'view', home: 'view' },
  'summary-log': { kind: 'view', home: 'summary' },
  'raw-log': { kind: 'view', home: 'raw.id' },
  model: { kind: 'write', home: 'run.model' },
  top: { kind: 'write', home: 'run.place' },
  up: { kind: 'write', home: 'run.place' },
  down: { kind: 'write', home: 'run.place' },
  deadline: { kind: 'write', home: 'run.deadline' },
  attempts: { kind: 'write', home: 'run.retries' },
  resumes: { kind: 'write', home: 'run.resumes' },
  wrapup: { kind: 'write', home: 'end' },
  cancel: { kind: 'danger', home: 'end' },
  retry: { kind: 'write', home: 'end' },
}

export function _cleanReport(text: string): string {
  return text
    .replace(/(^|\n)\s*NEEDS:[^\n]*/gi, '$1')
    .replace(/\s+NEEDS:\s*.*?(?=\s+STATUS:|$)/gis, '')
    .replace(/(^|\n)\s*STATUS:\s*[^\n]*/gi, '$1')
    .replace(/\s+STATUS:\s*[A-Za-z_-]+\s*$/i, '')
    .replace(/[ \t]+\n/g, '\n')
    .trim()
}

export function _richText(text: string, keyPrefix: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = []
  const inline = (line: string, key: string): React.ReactNode[] => {
    const out: React.ReactNode[] = []
    line.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).forEach((part, index) => {
      if (part === '') return
      if (part.length > 1 && part.startsWith('`') && part.endsWith('`')) out.push(h('code', { key: key + '-' + index }, part.slice(1, -1)))
      else if (part.length > 4 && part.startsWith('**') && part.endsWith('**')) out.push(h('strong', { key: key + '-' + index }, part.slice(2, -2)))
      else out.push(part)
    })
    return out
  }
  let paragraph: string[] = []
  let list: { kind: 'ul' | 'ol'; items: string[] } | null = null
  const flushParagraph = (): void => {
    if (paragraph.length === 0) return
    const key = keyPrefix + '-p' + nodes.length
    nodes.push(h('p', { key }, ...inline(paragraph.join(' '), key)))
    paragraph = []
  }
  const flushList = (): void => {
    if (list === null) return
    const key = keyPrefix + '-l' + nodes.length
    nodes.push(h(list.kind, { key }, ...list.items.map((item, index) => h('li', { key: key + '-' + index }, ...inline(item, key + '-' + index)))))
    list = null
  }
  for (const raw of text.replace(/\r\n/g, '\n').split('\n')) {
    const line = raw.trimEnd()
    if (line.trim() === '') { flushParagraph(); flushList(); continue }
    const unordered = /^\s*[-*]\s+(.*)$/.exec(line)
    const ordered = /^\s*\d+[.)]\s+(.*)$/.exec(line)
    if (unordered !== null || ordered !== null) {
      flushParagraph()
      const kind = unordered !== null ? 'ul' : 'ol'
      if (list !== null && list.kind !== kind) flushList()
      if (list === null) list = { kind, items: [] }
      list.items.push((unordered ?? ordered)?.[1] ?? '')
      continue
    }
    flushList()
    paragraph.push(line.trim())
  }
  flushParagraph(); flushList()
  return nodes
}


/** The read-only pills' glyphs, in the executor glyphs' outline: a page (the brief), lines (the log). */
export function renderViewGlyph(key: string): React.ReactElement {
  const stroke = { stroke: 'currentColor', strokeWidth: 1.2, strokeLinecap: 'round', strokeLinejoin: 'round', fill: 'none' }
  return h('svg', { className: cx('tq-pill-glyph'), width: 12, height: 12, viewBox: '0 0 12 12', 'aria-hidden': 'true' },
    key === 'brief'
      ? h('path', { ...stroke, d: 'M3 1.5H7.2L9.5 3.8V10.5H3ZM7 1.6V4H9.4M4.6 6.2H7.9M4.6 8.2H7.9' })
      : h('path', { ...stroke, d: 'M2 3H10M2 6H10M2 9H7' }))
}

/**
 * The file-preview address of a path read through one session — dsh-util-workspace-path's
 * `sessionFileAddress` grammar (an absolute path keeps its leading `/`, hence `.../<id>//root/...`).
 * The preview claims only this scope: `file/absolute/...` answered "no registered tab type claims"
 * on the live host (2026-09-27), so a file opens in the conversation's own sidebar.
 */
export function _sessionFileAddress(sessionId: string, path: string): string {
  const seg = (part: string): string => encodeURIComponent(part).replace(/%3A/gi, ':')
  return 'dsh-resource://file/session/' + seg(sessionId) + '/' + path.split('/').map(seg).join('/')
}

/** A session-independent read of one absolute path. The live dsh `/api/file`
 * route answers 200 `text/markdown` for `.md` and `text/plain` for `.log`,
 * both WITHOUT a charset; Safari then decodes UTF-8 Chinese as windows-1252.
 * Callers therefore fetch the bytes and decode UTF-8 themselves. */
export function fileHref(path: string): string {
  return 'api/file?path=' + encodeURIComponent(path)
}

/** Read one full file as UTF-8 through dsh's session-free route. */
export async function _readUtf8(path: string, fetchImpl: typeof fetch = fetch): Promise<string> {
  const response = await fetchImpl(fileHref(path), { credentials: 'same-origin' })
  if (!response.ok) throw new Error('HTTP ' + response.status)
  return new TextDecoder('utf-8').decode(await response.arrayBuffer())
}

/** A control in the detail layer: its kind (DETAIL_ACTIONS) is its look; a confirmation arms it. */
export function actionPill(key: string, label: string, onClick: () => void,
  opts: { disabled?: boolean; title?: string; said?: string; armed?: boolean; kind?: ActionKind; prominent?: boolean; variant?: 'primary' | 'secondary' | 'danger' } = {}): React.ReactElement {
  const kind = opts.kind ?? DETAIL_ACTIONS[key]?.kind ?? 'write'
  return h(Button, {
    key,
    // Section-level actions are the host's 36px md buttons; field controls keep
    // the 28px sm control beside their fact.
    size: opts.prominent === true ? 'lg' : 'sm',
    pill: opts.prominent !== true,
    variant: opts.variant ?? (kind === 'danger' ? 'danger' : 'outline'),
    attrs: {
      'data-tq-action': key, 'data-tq-kind': kind,
      'data-armed': opts.armed ? 'true' : undefined, disabled: opts.disabled === true, title: opts.title,
      'aria-label': opts.said, onClick,
    },
  }, key === 'brief' || key === 'log' || key.endsWith('-log') ? renderViewGlyph(key === 'brief' ? 'brief' : 'log') : undefined,
  label)
}

/** One field on the detail's description list. */
export type DetailField = {
  key: string
  label: string
  value: React.ReactNode
  sub?: string | null
  control?: React.ReactElement[] | null
  wide?: boolean
  after?: React.ReactNode
  mono?: boolean
  voice?: 'warn' | 'bad'
}

/** One field on the row grid: label on the name's edge, value beside it, controls in the aside. */
export function renderField(field: DetailField): React.ReactElement {
  return h(Field, {
    key: field.key,
    label: field.label,
    value: field.value,
    sub: field.sub,
    control: field.control,
    after: field.after,
    wide: field.wide,
    mono: field.mono,
    voice: field.voice,
    attrs: { 'data-tq-field': field.key },
  })
}

/** A section: its caption and its fields as one list. */
export function renderSection(id: DetailSection, title: string | null, body: Array<React.ReactNode>): React.ReactElement | null {
  const present = body.filter((node) => node !== null && node !== undefined && node !== false)
  if (present.length === 0) return null
  return h('div', { className: cx('tq-d-sec'), key: id, 'data-tq-section': id },
    title === null ? null : h(SectionHeading, { title }),
    ...present)
}

export function renderFields(fields: Array<DetailField | null>): React.ReactElement | null {
  const present = fields.filter((field): field is DetailField => field !== null && field.value != null && field.value !== '')
  return present.length === 0 ? null : h('div', { className: cx('tq-d-fields'), key: 'dl' }, ...present.map(renderField))
}


/** What one action's answer says, in the reader's words (the ops entry's own message otherwise). */
export function _describeAction(result: QueueActionResult, t: Translate): string {
  let detail: Record<string, unknown> = {}
  try { detail = JSON.parse(result.detail || '{}') as Record<string, unknown> } catch { detail = {} }
  if (!result.ok) return t('queue.r.failed', { message: result.message || String(result.code) })
  switch (result.action) {
    case 'cancel':
      if (detail.was === 'queued') return t('queue.r.cancelledQueued')
      return detail.session ? t('queue.r.cancelledRunning', { resume: String(detail.resume ?? '') }) : t('queue.r.cancelledNoSession')
    case 'priority': {
      const queue = Array.isArray(detail.queue) ? detail.queue as string[] : []
      return detail.changed === false ? String(detail.message ?? '') : t('queue.r.priority', { n: String(detail.position ?? '—'), total: queue.length })
    }
    case 'model': return t('queue.r.model', { model: String(detail.model_next ?? ''), effort: String(detail.effort_next || '—') })
    case 'retry': return t('queue.r.retry', { id: String(detail.new_id ?? '') })
    case 'wrapup': return t('queue.r.wrapup')
    default: return result.message
  }
}

export function useMedia(query: string): boolean {
  const read = (): boolean => typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    ? window.matchMedia(query).matches
    : false
  const [match, setMatch] = useState<boolean>(read)
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return undefined
    const mq = window.matchMedia(query)
    const onChange = (): void => { setMatch(mq.matches) }
    setMatch(mq.matches)
    if (typeof mq.addEventListener === 'function') mq.addEventListener('change', onChange)
    else if (typeof mq.addListener === 'function') mq.addListener(onChange)
    return () => {
      if (typeof mq.removeEventListener === 'function') mq.removeEventListener('change', onChange)
      else if (typeof mq.removeListener === 'function') mq.removeListener(onChange)
    }
  }, [query])
  return match
}

/** Local HH:MM for the header's patrol stamp and the recorded-at line. */
export function hhmmOf(ms: number | null): string {
  if (ms === null || !Number.isFinite(ms)) return '—'
  const d = new Date(ms)
  return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0')
}

/** The patrol's latest round end, else its progress stamp; null when neither is known. */
export function lastPatrolAt(result: TaskQueueResult | null): number | null {
  const stamp = result?.patrol?.rounds?.[0]?.endedAt ?? ''
  if (stamp !== '') {
    const parsed = new Date(stamp.replace(' ', 'T')).getTime()
    if (Number.isFinite(parsed)) return parsed
  }
  const fallback = result?.patrol?.progress?.issuesAt ?? ''
  const parsed = fallback === '' ? NaN : new Date(fallback).getTime()
  return Number.isFinite(parsed) ? parsed : null
}

export function renderWorkbenchGlyph(size = 16): React.ReactElement {
  return h('svg', {
    width: size, height: size, viewBox: '0 0 16 16', fill: 'none', 'aria-hidden': 'true',
    stroke: 'currentColor', strokeWidth: 1.35, strokeLinecap: 'round', strokeLinejoin: 'round',
  },
    h('path', { d: 'M2.2 9.2h3l1 1.6h3.6l1-1.6h3' }),
    h('path', { d: 'M3.1 3.4h9.8l1.2 5.8v2.9a1 1 0 0 1-1 1H2.9a1 1 0 0 1-1-1V9.2z' }))
}

export function renderWorkbenchChevron(size = 12, className?: string): React.ReactElement {
  return h('svg', {
    className: className === undefined ? undefined : cx(className),
    width: size, height: size, viewBox: '0 0 12 12', 'aria-hidden': 'true',
  },
    h('path', {
      d: 'M4.5 2.5L8 6l-3.5 3.5', stroke: 'currentColor', strokeWidth: 1.4,
      fill: 'none', strokeLinecap: 'round', strokeLinejoin: 'round',
    }))
}

/** The stuck group's warning glyph: the red text alone should not carry the alarm. */
export function renderWorkbenchAlert(size = 12): React.ReactElement {
  return h('svg', { width: size, height: size, viewBox: '0 0 12 12', 'aria-hidden': 'true', className: cx('wb-group-alert') },
    h('path', {
      d: 'M6 1.5 11 10.5H1z', fill: 'none', stroke: 'currentColor', strokeWidth: 1.2, strokeLinejoin: 'round',
    }),
    h('path', {
      d: 'M6 4.4v2.8M6 8.9v.1', stroke: 'currentColor', strokeWidth: 1.3, strokeLinecap: 'round',
    }))
}
