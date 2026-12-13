/**
 * One task's detail: the host detail pane's grammar — a sticky title row, a
 * 44px view-tab strip, then one 24px-gutter scroller — over the same data the
 * old sheet stack read. Brief, log and progress are views now, not overlays;
 * the model picker is the only dialog, and it keeps the host Modal contract.
 *
 * The content itself is still table-driven: DETAIL_SECTIONS and DETAIL_FIELDS
 * say what every section draws and in which order, so the plugin spec can
 * check the rendered order against one table instead of hunting markup.
 */
import type * as React from 'react'
import { cx, h, useEffect, useId, useMemo, useRef, useState, type Translate } from './base.ts'
import { Button, Card, Chip, EmptyState, Field as FieldControl, Section, SectionHeading, Sheet, DetailTab } from './primitives.ts'
import {
  DETAIL_ACTIONS, DETAIL_FIELDS, DETAIL_SECTIONS, actionPill, fileHref, lastPatrolAt, renderAgentGlyph,
  renderChip, renderFields, renderNotifyIcons, renderSection, renderSourceGlyph, renderViewGlyph, _cleanReport, _richText,
  _readUtf8, type DetailField,
} from './shared.ts'
import type { OpenFile } from './injection.ts'
import type { BalanceRow, SlotLane, AllowanceDetail } from '../panel.ts'
import {
  _agentLabel, _costOf, _endedState, _fmtTokens, _modelView, _notifyState, _poolPosition, _slotOf, _taskState,
  _taskStatus, agoOf, durationOf, endedTone, executionText, modelLine, notifyChannels, reportText, reorderable, waitShort,
} from '../panel.ts'
import { resetStampOf } from '../copy.ts'
import type { DispatchTask, QueueActionResult, TaskQueueResult } from '../types.ts'

export type DetailTabKind = 'summary' | 'brief' | 'log' | 'timeline'

/** The allowance an agent burns, as the detail's allowance section reads it. */
export interface DetailSource {
  plan: string | null
  row: BalanceRow | undefined
  pool: ReturnType<typeof _poolPosition> | undefined
  poolSize: number
  lane: SlotLane | undefined
  quotaUntilMs: number | null
  quotaBy: string
}

type ModelPicker = { models: string[]; efforts: Record<string, string[]>; flag: string; model: string; effort: string; allowed: boolean; reason: string }
type BriefView = {
  id: string
  path: string
  bytes: number
  truncated: boolean
  text: string
  appends: Array<{ file: string; path: string; stamp: string; delivered: boolean; dropped?: boolean; bytes: number; text?: string; truncated?: boolean }>
  needsHost: boolean
}
type TaskTimeline = {
  events: Array<{ stamp: string; kind: string; text: string }>
  omitted_bytes: number
  omitted_events: number
  audit_truncated: boolean
  log_missing: boolean
}

/** Props the page hands one task's detail. */
export interface TaskDetailProps {
  readonly task: DispatchTask
  readonly live: boolean
  readonly now: number
  readonly t: Translate
  /** The host half accepts queue writes and reports `ops.available`. */
  readonly writable: boolean
  /** The write doors; each resolves with the ops entry's envelope. */
  readonly runAction?: (action: string, id: string, arg: string) => Promise<QueueActionResult>
  /** The last queue answer, for `logDir` (the full-file exits) and the account rows. */
  readonly queue: TaskQueueResult | null
  readonly openFile?: OpenFile
  readonly windowsOf: (agent: string) => ReadonlyArray<{ resetAtMs?: number | null }> | undefined
  readonly sourceOf: (agent: string) => DetailSource
  /** A write succeeded: the page refreshes the queue and raises its toast. */
  readonly onChanged: (text: string) => void
  /** The page's resident status line (a toast or the last action's answer). */
  readonly notice: { ok: boolean; text: string } | null
  readonly notify: (ok: boolean, text: string) => void
  /** Phone focus view: the back control that returns to the list. Absent in the desktop column. */
  readonly onBack?: () => void
  readonly titleRef?: React.Ref<HTMLElement>
  /** The detail's active view, owned by the page so a remount keeps it. */
  readonly tab: DetailTabKind
  readonly onTabChange: (tab: DetailTabKind) => void
}

const VIEW_TABS: readonly { id: DetailTabKind; label: string }[] = [
  { id: 'summary', label: 'summary' },
  { id: 'brief', label: 'brief' },
  { id: 'log', label: 'log' },
  { id: 'timeline', label: 'timeline' },
]

/** Confirmations revert after 5s, so a single stray tap cannot end a run later. */
const CONFIRM_MS = 5000

/**
 * One task's detail.
 * @param props - the task, its live/ended state, the injected write doors and locale seat.
 * @returns the detail pane with its view tabs.
 */
export function TaskDetail(props: TaskDetailProps): React.ReactElement {
  const { task, live, now, t, writable } = props
  const tab = props.tab
  const setTab = props.onTabChange
  const [busy, setBusy] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<string | null>(null)
  const [readPending, setReadPending] = useState<string | null>(null)
  const [brief, setBrief] = useState<BriefView | null>(null)
  const [log, setLog] = useState<string[] | null>(null)
  const [logNote, setLogNote] = useState<{ text: string; path: string } | null>(null)
  const [timeline, setTimeline] = useState<TaskTimeline | 'older' | null>(null)
  const [picker, setPicker] = useState<ModelPicker | null>(null)
  const [pickerReason, setPickerReason] = useState('')
  const request = useRef(0)
  const groupId = useId()
  const panelId = groupId + '-panel'
  const tabId = (id: DetailTabKind): string => groupId + '-tab-' + id

  useEffect(() => {
    if (confirm === null) return undefined
    const timer = setTimeout(() => { setConfirm(null) }, CONFIRM_MS)
    return () => { clearTimeout(timer) }
  }, [confirm])

  const show = (ok: boolean, text: string): void => { props.notify(ok, text) }
  const failed = (error: unknown): void => {
    show(false, t('queue.r.failed', { message: error instanceof Error ? error.message : String(error) }))
  }
  const write = (action: string, arg = ''): void => {
    if (props.runAction === undefined || busy !== null) return
    setBusy(action + ':' + task.id)
    setConfirm(null)
    props.runAction(action, task.id, arg).then((answer) => {
      setBusy(null)
      const text = /unknown action/.test(answer.message) ? t('queue.r.needsHost') : describe(answer, t)
      show(answer.ok, text)
      if (answer.ok) props.onChanged(text)
    }, (error: unknown) => { setBusy(null); failed(error) })
  }
  const forget = (): void => {
    request.current += 1
    setPicker(null); setLog(null); setLogNote(null); setTimeline(null); setBrief(null); setReadPending(null); setConfirm(null)
  }
  const loadBrief = (): void => {
    if (props.runAction === undefined) return
    const id = ++request.current
    const fallback = props.queue?.logDir ? props.queue.logDir.replace(/\/+$/, '') + '/' + task.id + '/prompt.md' : null
    setReadPending('brief')
    props.runAction('brief', task.id, '').then((answer) => {
      if (request.current !== id) return
      setReadPending(null)
      type Answer = { path?: string; brief?: string; brief_bytes?: number; truncated?: boolean; appends?: BriefView['appends'] }
      let detail: Answer = {}
      try { detail = JSON.parse(answer.detail || '{}') as Answer } catch { detail = {} }
      if (!answer.ok && !/unknown action/.test(answer.message)) { show(false, t('queue.a.readFailed', { message: answer.message })); return }
      const path = (answer.ok ? detail.path : null) ?? fallback
      if (path === null) { show(false, t('queue.brief.noDir')); return }
      setBrief({
        id: task.id, path, bytes: detail.brief_bytes ?? 0, truncated: detail.truncated === true,
        appends: detail.appends ?? [], needsHost: !answer.ok, text: detail.brief ?? '',
      })
    }, (error: unknown) => { if (request.current === id) { setReadPending(null); failed(error) } })
  }
  const loadLog = (): void => {
    if (props.runAction === undefined) return
    const id = ++request.current
    setReadPending('log')
    props.runAction('log', task.id, '').then((answer) => {
      if (request.current !== id) return
      setReadPending(null)
      let lines: string[] = []
      try { lines = (JSON.parse(answer.detail || '{}') as { lines?: string[] }).lines ?? [] } catch { lines = [] }
      setLog(answer.ok ? lines : [answer.message])
      const logDir = props.queue?.logDir
      const path = logDir ? logDir.replace(/\/+$/, '') + '/' + task.id + '/run.log' : ''
      setLogNote(answer.ok ? (path === '' ? null : { text: t('queue.a.logInline80'), path }) : null)
    }, (error: unknown) => { if (request.current === id) { setReadPending(null); failed(error) } })
  }
  const loadTimeline = (): void => {
    if (props.runAction === undefined) return
    const id = ++request.current
    setReadPending('timeline')
    props.runAction('log', task.id, '').then((answer) => {
      if (request.current !== id) return
      setReadPending(null)
      if (!answer.ok) { show(false, t('queue.a.readFailed', { message: answer.message })); return }
      let reply: { timeline?: TaskTimeline } = {}
      try { reply = JSON.parse(answer.detail || '{}') as typeof reply } catch { /* older ops */ }
      setTimeline(reply.timeline ?? 'older')
    }, (error: unknown) => { if (request.current === id) { setReadPending(null); failed(error) } })
  }
  useEffect(() => {
    if (tab === 'brief' && brief === null && readPending === null) loadBrief()
    else if (tab === 'log' && log === null && readPending === null) loadLog()
    else if (tab === 'timeline' && timeline === null && readPending === null) loadTimeline()
    // The loaders are stable per task; the tab is the trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, task.id])

  const openPicker = (): void => {
    if (props.runAction === undefined) return
    const id = ++request.current
    setReadPending('choices')
    props.runAction('choices', task.id, '').then((answer) => {
      if (request.current !== id) return
      setReadPending(null)
      type Answer = { models?: string[]; efforts?: Record<string, string[]>; effort_flag?: string; allowed?: boolean; reason?: string; requested?: { model?: string; effort?: string } }
      let detail: Answer = {}
      try { detail = JSON.parse(answer.detail || '{}') as Answer } catch { detail = {} }
      setPicker({
        models: detail.models ?? [], efforts: detail.efforts ?? {}, flag: detail.effort_flag ?? 'effort',
        model: detail.requested?.model ?? task.modelRequested ?? task.model, effort: detail.requested?.effort ?? '',
        allowed: answer.ok && detail.allowed === true, reason: answer.ok ? detail.reason ?? '' : answer.message,
      })
      setPickerReason(answer.ok ? '' : answer.message)
    }, (error: unknown) => { if (request.current === id) { setReadPending(null); failed(error) } })
  }
  const openTextFile = (path: string): void => {
    if (typeof window === 'undefined') return
    const win = window.open('', '_blank')
    if (win !== null) win.opener = null
    _readUtf8(path).then((text) => {
      const href = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
      if (win !== null) win.location.href = href
      else window.open(href, '_blank')
      setTimeout(() => URL.revokeObjectURL(href), 60000)
    }, () => { if (win !== null) win.close() })
  }
  const openFullLog = (): void => {
    const logDir = props.queue?.logDir
    if (!logDir) { show(false, t('queue.a.logNoDir')); return }
    const path = logDir.replace(/\/+$/, '') + '/' + task.id + '/run.log'
    const opened = props.openFile === undefined ? { ok: false as const, reason: 'no-service' as const } : props.openFile(path)
    if (opened.ok) { show(true, t('queue.a.logOpened', { file: path.slice(path.lastIndexOf('/') + 1) })); return }
    const message = opened.reason === 'no-session' ? t('queue.a.logNoSession')
      : opened.reason === 'no-service' ? t('queue.a.logNoService')
        : t('queue.a.logPreviewFailed', { message: opened.message ?? '' })
    setLogNote({ text: message, path })
    show(false, message)
  }
  const openPath = (path: string): void => {
    const opened = props.openFile === undefined ? { ok: false as const, reason: 'no-service' as const } : props.openFile(path)
    const file = path.slice(path.lastIndexOf('/') + 1)
    show(opened.ok, opened.ok ? t('queue.brief.opened', { file })
      : opened.reason === 'no-session' ? t('queue.brief.noSession', { path })
        : opened.reason === 'no-service' ? t('queue.brief.noService', { path })
          : t('queue.brief.failed', { message: opened.message ?? '', path }))
  }

  // ---- The task's facts, in the same order and wording the old sheet stack used.
  const stamp = (ms: number | null | undefined): string | null => ms == null ? null : resetStampOf(t, { resetAt: '', resetAtMs: ms }, now)
  const status = live ? _taskStatus(task, t, now, props.windowsOf(task.agent))
    : { tone: endedTone(task), text: executionText(task.state, t) + ' · ' + reportText(task.outcome, t, task.state) }
  const chip = live ? _taskState(task, t, now, props.windowsOf(task.agent)).chip : _endedState(task.state, task.outcome, t)
  const cost = _costOf(task)
  const m = modelLine(task, live)
  const requested = task.modelRequested ?? ''
  const slot = _slotOf(task)
  const reading = readPending !== null
  const running = live && (slot !== null || (task.attempts > 0 && task.waiting !== 'lock'))
  const canWrite = writable && live && !task.cancelling
  const budgets = canWrite && !task.patrol
  const old = (task.runnerApi ?? 1) < 3
  const confirming = (action: string): boolean => confirm === action
  const when = running ? t('queue.a.whenNext') : t('queue.a.whenNow')
  const confirmNote = (action: string, text: string): React.ReactElement | null => !confirming(action) ? null
    : h('div', { className: cx('note', 'noteWarn'), role: 'alert', 'data-tq-confirm': task.id },
      h('span', null, text),
      actionPill('dismiss-confirm', t('queue.a.dismissConfirm'), () => { setConfirm(null) }, { kind: 'view' }))
  const budget = (action: string, label: string, short: string, arg: string): React.ReactElement[] | null => !budgets ? null : [
    actionPill(action, confirming(action) ? t('queue.a.confirm') : short, () => {
      if (confirming(action)) { setConfirm(null); write(action, arg) } else setConfirm(action)
    }, { disabled: busy !== null || old, armed: confirming(action), said: confirming(action) ? t('queue.a.confirmLabel', { label }) : label }),
  ]
  const place = live && task.waiting === 'lock' && task.position ? t('queue.d.placeValue', { n: task.position, agent: task.agent }) : null
  const placeSub = [task.protected ? t('queue.d.protected') : null, task.priority ? t('queue.d.priorityValue', { n: task.priority }) : null]
    .filter((part): part is string => part !== null).join(' · ')
  const reorder = canWrite && reorderable(task)
  const run = renderFields([
    m.model === '' ? null : {
      key: 'model', label: t('queue.d.model'),
      value: h('span', null, _modelView(m.model).label + (m.effort ? ' · ' + m.effort : ''),
        m.fallback ? h('span', { className: cx('mark'), 'data-role': 'fallback' }, t('queue.d.fallbackFrom', { model: _modelView(requested).label })) : null),
      control: canWrite && (task.runnerApi ?? 2) >= 2 && !task.patrol
        ? [actionPill('model', readPending === 'choices' ? t('queue.a.reading') : t('queue.a.model'), openPicker, { disabled: busy !== null || reading })]
        : null,
    },
    place === null ? null : {
      key: 'place', label: t('queue.d.place'), value: place, sub: placeSub, wide: true,
      control: !reorder ? null : [
        actionPill('top', t('queue.a.top'), () => { write('priority', 'top') }, { disabled: busy !== null || task.position === 1 }),
        actionPill('up', t('queue.a.up'), () => { write('priority', 'up') }, { disabled: busy !== null || task.position === 1 }),
        actionPill('down', t('queue.a.down'), () => { write('priority', 'down') }, { disabled: busy !== null }),
      ],
    },
    live && (task.deadlineAtMs || budgets) ? {
      key: 'deadline', label: t('queue.d.deadline'), value: stamp(task.deadlineAtMs) ?? t('queue.d.notRecorded'),
      control: budget('deadline', t('queue.a.deadline'), t('queue.a.deadlineShort'), '+2h'),
      after: confirmNote('deadline', t('queue.a.deadlineConfirm', { when })),
    } : null,
    task.maxAttempts != null || budgets ? {
      key: 'retries', label: t('queue.d.retries'),
      value: task.maxAttempts == null ? t('queue.d.notRecorded') : t('queue.d.usedOf', { used: task.attempts, max: task.maxAttempts }),
      control: budget('attempts', t('queue.a.attempts'), t('queue.a.attemptsShort'), String((task.maxAttempts ?? 3) + 1)),
      after: confirmNote('attempts', t('queue.a.attemptsConfirm', { when })),
    } : null,
    task.quotaResumes != null || budgets ? {
      key: 'resumes', label: t('queue.d.quotaResumes'),
      value: task.quotaResumes == null ? t('queue.d.notRecorded') : t('queue.d.usedOf', { used: task.quotaResumesUsed ?? 0, max: task.quotaResumes }),
      control: budget('resumes', t('queue.a.resumes'), t('queue.a.resumesShort'), String((task.quotaResumes ?? 3) + 1)),
      after: confirmNote('resumes', t('queue.a.resumesConfirm', { when })),
    } : null,
  ])
  const budgetOld = budgets && old ? h('div', { className: cx('note'), key: 'old' }, t('queue.a.budgetOld', { api: task.runnerApi ?? 1 })) : null

  const source = props.sourceOf(task.agent)
  const windows = !live || source.row === undefined ? null : renderAllowanceRow(source.row, t, now)
  const allowance = renderFields([
    { key: 'agent', label: t('queue.d.agent'), value: h('span', { className: cx('inline') }, renderAgentGlyph(task.agent, 12), _agentLabel(task.agent)),
      sub: slot === null ? null : source.lane?.max ? t('queue.d.slotOf', { slot: slot.slot, max: source.lane.max }) : t('queue.d.slotValue', { slot: slot.slot }) },
    source.plan === null ? null : { key: 'source', label: t('queue.d.source'), value: t(source.plan), sub: source.row?.note ?? null, voice: source.row?.note ? 'warn' : undefined },
    windows === null ? null : { key: 'windows', label: t('queue.d.windows'), value: h('div', { className: cx('windows') }, windows) },
    !live || source.pool === undefined ? null : {
      key: 'pool', label: t('queue.d.pool'),
      value: source.pool === null ? t('panel.poolUnread')
        : t('panel.pool', { current: _modelView(source.pool.current).label, next: source.pool.next === '' ? '—' : _modelView(source.pool.next).label })
          + (source.pool.fromOrder ? t('panel.poolOrder') : ''),
      sub: source.poolSize > 1 ? t('panel.poolSwap', { n: source.poolSize }) : null,
    },
    live && source.quotaUntilMs ? { key: 'quota', label: t('queue.d.quotaOut'), voice: 'warn',
      value: t('queue.quotaHint', { time: stamp(source.quotaUntilMs) ?? '', by: source.quotaBy }) } : null,
  ])
  const took = live ? (task.startedAtMs === null ? null : durationOf(t, now - task.startedAtMs))
    : task.startedAtMs !== null && task.updatedAtMs !== null ? durationOf(t, task.updatedAtMs - task.startedAtMs) : null
  const time = renderFields([
    { key: 'queued', label: t('queue.d.queued'), value: stamp(task.queuedAtMs) },
    live ? (task.waitMs == null ? null : { key: 'waited', label: t('queue.d.waited'), value: durationOf(t, task.waitMs) })
      : { key: 'waited', label: t('queue.d.waited'), value: task.waitMs == null ? t('queue.waitUnknown') : durationOf(t, task.waitMs) },
    { key: 'started', label: t('queue.d.started'), value: stamp(task.startedAtMs) },
    { key: 'took', label: t(live ? 'queue.d.elapsed' : 'queue.d.took'), value: took },
    live ? { key: 'wakes', label: t('queue.d.resumes'), value: stamp(task.wakeAtMs) } : null,
    live || task.updatedAtMs === null ? null
      : { key: 'ended', label: t('queue.d.endedAt'), value: stamp(task.updatedAtMs) + ' · ' + agoOf(t, now - task.updatedAtMs) },
  ])
  const usage = renderFields([
    task.maxAttempts == null ? { key: 'attempts', label: t('queue.d.attempts'), value: String(task.attempts) } : null,
    task.stalls ? { key: 'stalls', label: t('queue.d.stalls'), value: t('queue.d.stallsValue', { n: task.stalls }), voice: 'warn' } : null,
    cost === null ? null : {
      key: 'cost', label: t('queue.d.cost'),
      value: cost.kind === 'usd' ? '$' + (task.costUsd ?? '') : cost.kind === 'free' ? t('queue.d.costFreeShort') : '—',
      sub: (cost.kind === 'usd' ? t('queue.d.costEstimate') : cost.kind === 'free' ? t('queue.d.costFree') : t('queue.d.costUnpriced'))
        + (live ? ' · ' + t('queue.d.costLive') : ''),
    },
    task.tokensTotal == null ? null : {
      key: 'tokens', label: t('queue.d.tokens'), value: t('queue.d.tokensTotal', { total: _fmtTokens(task.tokensTotal) }),
      sub: t('queue.d.tokensSplit', {
        in: task.tokensIn == null ? '—' : _fmtTokens(task.tokensIn), w: task.tokensCacheW == null ? '—' : _fmtTokens(task.tokensCacheW),
        r: task.tokensCacheR == null ? '—' : _fmtTokens(task.tokensCacheR), out: task.tokensOut == null ? '—' : _fmtTokens(task.tokensOut),
      }),
    },
  ])
  const channels = notifyChannels(task)
  const notify = renderFields([{
    key: 'notify', label: t('queue.d.notify'),
    value: channels.length === 0 ? t('queue.d.notifyNone') : h('span', { className: cx('lines') }, channels.map((ch) => {
      const said = t('queue.notify.' + _notifyState(task, ch, live), { ch: t('queue.ch.' + ch) })
      return h('span', { className: cx('inline'), key: ch, 'data-tq-channel': ch }, renderNotifyIcons(task, t, live), h('span', { 'aria-hidden': 'true' }, said))
    })),
  }])
  const end: React.ReactElement[] = []
  if (canWrite && running && task.session) end.push(actionPill('wrapup', t('queue.a.wrapup'), () => { write('wrapup') }, { prominent: true, disabled: busy !== null, title: t('queue.a.wrapupTitle') }))
  if (canWrite) {
    end.push(actionPill('cancel', confirming('cancel') ? t('queue.a.cancelConfirm') : t('queue.a.cancel'), () => {
      if (confirming('cancel')) { setConfirm(null); write('cancel') } else setConfirm('cancel')
    }, { prominent: true, disabled: busy !== null, armed: confirming('cancel') }))
  }
  if (writable && !live && task.session && !(task.state === 'ok' && (task.outcome === 'DONE' || task.outcome === ''))) {
    end.push(actionPill('retry', t('queue.a.retry'), () => { write('retry') }, { prominent: true, variant: 'primary', disabled: busy !== null }))
  }
  const cancelText = running ? t('queue.a.cancelRunning', { session: task.session || '—' })
    : task.waiting === 'quota' || task.waiting === 'retry' ? t('queue.a.cancelSleeping') : t('queue.a.cancelQueued')
  const raw = renderFields([
    live && task.lastEvent ? { key: 'latest', label: t('queue.d.latest'), value: task.lastEvent + (task.lastEventAtMs == null ? '' : ' · ' + stamp(task.lastEventAtMs)), mono: true } : null,
    { key: 'runner', label: t('queue.d.runner'), value: live && (task.runnerApi ?? 2) < 2 ? t('queue.noRunnerApi') : task.runnerApi == null ? null : 'api ' + task.runnerApi, voice: live && (task.runnerApi ?? 2) < 2 ? 'warn' : undefined },
    { key: 'session', label: t('queue.d.session'), value: task.session || null, mono: true },
    { key: 'id', label: t('queue.d.id'), value: task.id, mono: true, control: [actionPill('raw-log', t('queue.a.fullLog'), openFullLog, { title: t('queue.a.fullLogTitle') })] },
  ])

  const said = (task.needs ?? '').trim()
  // A bare "none" is the runner's protocol word, not a request for the reader.
  const needs = said === '' || /^(?:none|no|n\/a|—|–|-|无|暂无|没有)$/i.test(said) ? null : said
  const hero = h('div', { className: cx('detailHero'), 'data-tq-section': 'status' },
    h('div', { className: cx('detailTitleRow') },
      props.onBack === undefined ? null : h('button', {
        type: 'button', className: cx('detailBack'), 'data-wb-back': 'true',
        'aria-label': t('workbench.back'), title: t('workbench.back'), onClick: props.onBack,
      }, h('span', { 'aria-hidden': 'true' }, '‹')),
      h('h2', { className: cx('detailTitle'), ref: props.titleRef as React.Ref<HTMLHeadingElement>, tabIndex: -1, title: task.name }, task.name),
      renderChip(chip, { slot: 'status' })),
    status.text === chip.text || (!live && task.state === 'ok' && (task.outcome === 'DONE' || task.outcome === '')) ? null
      : h('div', { className: cx('detailStatus'), title: live ? undefined : t('queue.statusLegend') }, status.text))
  const summaryBody = h('div', null,
    needs === null ? null : h(Section, { attrs: { className: cx('needsBlock'), 'data-wb-needs': 'true' }, title: t('workbench.needs') },
      needs === null ? h('p', { className: cx('note') }, t('workbench.needs.empty')) : h('div', { className: cx('prose') }, ..._richText(needs, 'needs')),
      !live && needs !== null ? h(Button, {
        variant: 'ghost', size: 'sm', attrs: { className: cx('dismiss'), disabled: busy !== null, 'data-wb-dismiss': 'true', title: t('queue.a.dismissTitle'), onClick: () => { write('ack') } },
      }, busy === 'ack:' + task.id ? t('workbench.busy') : t('queue.a.dismiss')) : null,
      null),
    !live && task.summary ? renderSection('summary', t('queue.d.summary'), [
      h(Card, { attrs: { className: cx('summaryCard'), key: 'summary' } },
        _cleanReport(task.summary) === '' ? h('p', { className: cx('note') }, t('queue.d.noSummary')) : h('div', { className: cx('prose') }, ..._richText(_cleanReport(task.summary), 'summary')),
        h('div', { className: cx('cardFoot') }, actionPill('summary-log', t('queue.a.fullLog'), openFullLog, { kind: 'view', title: t('queue.a.fullLogTitle') }))),
    ]) : null,
    renderSection('run', t('queue.d.sec.run'), [run, budgetOld]),
    renderSection('allowance', t('queue.d.sec.allowance'), [allowance]),
    renderSection('time', t('queue.d.sec.time'), [time]),
    renderSection('usage', t('queue.d.sec.usage'), [usage]),
    renderSection('notify', null, [notify]),
    renderSection('end', t(live ? 'queue.d.sec.end' : 'queue.d.sec.again'), end.length === 0 ? [] : [
      h('div', { className: cx('actions'), key: 'pills', role: 'group', 'aria-label': t(live ? 'queue.d.sec.end' : 'queue.d.sec.again') }, ...end),
      confirming('cancel') ? h('div', { className: cx('note', 'noteWarn'), key: 'confirm', role: 'alert', 'data-tq-confirm': task.id },
        h('span', null, cancelText),
        actionPill('dismiss-confirm', t('queue.a.dismissConfirm'), () => { setConfirm(null) }, { kind: 'view' })) : null,
    ]),
    raw === null ? null : renderSection('raw', null, [h('details', { className: cx('fold'), 'data-tq-fold': 'raw' },
      h('summary', { className: cx('foldSummary') }, t('queue.d.sec.raw')),
      h('div', { className: cx('foldBody') }, raw))]))

  const tabBody = tab === 'summary' ? summaryBody
    : tab === 'brief' ? BriefBody({ task, brief, live, t, openPath, openTextFile, readPending })
      : tab === 'log' ? LogBody({ task, log, logNote, t, openTextFile, readPending })
        : TimelineBody({ task, timeline, t, readPending })

  return h('div', { className: cx('detail'), 'data-tq-detail': task.id, role: 'group', 'aria-label': task.name },
    h('div', { className: cx('detailTabsBar') },
      h('div', { className: cx('detailTabs'), role: 'tablist', 'aria-label': t('workbench.tab.aria') },
        ...VIEW_TABS.map((view) => DetailTab({
          id: tabId(view.id), label: t('workbench.detail.' + view.id), selected: tab === view.id, panelId,
          attrs: { onClick: () => { setTab(view.id) }, 'data-wb-detail-tab': view.id },
        })))),
    h('div', { className: cx('detailScroll'), role: 'tabpanel', id: panelId, 'aria-labelledby': tabId(tab), 'data-wb-scroll': 'true' },
      hero, tabBody),
    h('div', {
      className: cx('detailNotice', props.notice !== null && (props.notice.ok ? 'noticeOk' : 'noticeBad')),
      role: 'status',
      'data-tq-notice': props.notice === null ? undefined : 'true',
      'data-wb-toast': props.notice === null ? undefined : (props.notice.ok ? 'ok' : 'bad'),
    }, props.notice === null ? null : props.notice.text),
    picker === null ? null : h(Sheet, {
      title: t('queue.d.model'), closeLabel: t('queue.a.close'), onClose: () => { setPicker(null) },
      attrs: { 'data-wb-sheet-kind': 'picker' },
    }, PickerBody({ picker, pickerReason, t, busy: busy !== null, onSave: (model, effort) => {
      setPicker(null)
      write('model', model + '|' + (effort === '' ? 'default' : effort))
    } })))
}

/** A provider's readable windows, drawn as one line per window over a hairline bar. */
function renderAllowanceRow(row: BalanceRow, t: Translate, now: number): React.ReactElement | null {
  const detail = allowanceDetailOf(row, t, now)
  if (detail === null) return null
  if (detail.kind === 'text') return h('div', { className: cx('note') }, detail.text)
  return h('div', { className: cx('windows') },
    detail.windows.map((w) => h('div', { className: cx('window'), key: w.label },
      h('div', { className: cx('windowLine') },
        h('span', { className: cx('windowLabel') }, w.label),
        h('span', { className: cx('windowPct') }, w.percent === null ? '—' : t('balance.usedValue', { percent: Math.round(w.percent) + '%' })),
        h('span', { className: cx('windowReset') }, w.reset === '' ? '' : '↻ ' + w.reset)),
      h('div', { className: cx('windowBar') },
        w.fill === null ? null : h('div', { className: cx('windowFill'), style: { width: w.fill + '%' }, 'data-balance-state': w.state })))))
}

// The allowance projection lives in panel.ts; imported lazily through this
// wrapper so the detail keeps one import list for its data.
import { allowanceDetail as allowanceDetailOf } from '../panel.ts'

/** The brief view: the prompt, then every append file with a usable exit. */
function BriefBody(props: {
  task: DispatchTask; brief: BriefView | null; live: boolean; t: Translate; readPending: string | null
  openPath: (path: string) => void; openTextFile: (path: string) => void
}): React.ReactElement {
  const { task, brief, t } = props
  if (brief === null) {
    return h('div', { className: cx('reading'), role: 'status' },
      props.readPending === 'brief' ? t('queue.a.reading') : t('queue.brief.noDir'))
  }
  return h('div', { className: cx('brief') },
    brief.needsHost ? h('div', { className: cx('note'), role: 'status' }, t('queue.brief.needsHost')) : null,
    h('div', { className: cx('briefFiles') },
      h('button', { type: 'button', className: cx('fileRow'), onClick: () => { props.openPath(brief.path) } },
        h('span', { className: cx('fileName') }, 'prompt.md'),
        h('span', { className: cx('fileMeta') }, brief.bytes > 0 ? Math.round(brief.bytes / 1024) + ' KB' : '—'),
        h('span', { className: cx('fileOpen'), 'aria-hidden': 'true' }, '↗')),
      ...(brief.appends ?? []).map((append) => h('button', {
        type: 'button', key: append.file, className: cx('fileRow'), 'data-tq-append': append.file,
        onClick: () => { props.openPath(append.path) },
      },
        h('span', { className: cx('fileName') }, append.file),
        h('span', { className: cx('fileMeta') }, [append.stamp, append.delivered ? t('queue.brief.delivered') : null, append.dropped ? t('queue.brief.dropped') : null].filter(Boolean).join(' · ')),
        h('span', { className: cx('fileOpen'), 'aria-hidden': 'true' }, '↗')))),
    h('div', { className: cx('prose', 'briefText') },
      brief.truncated ? h('p', { className: cx('note') }, t('queue.brief.truncated')) : null,
      ..._richText(brief.text, 'brief')),
    h('div', { className: cx('cardFoot') },
      h(Button, { variant: 'ghost', size: 'sm', attrs: { onClick: () => { props.openTextFile(brief.path) } } }, t('queue.a.openFullFile'))))
}

/** The log view: the ops read (80 lines) plus an honest full-file exit. */
function LogBody(props: {
  task: DispatchTask; log: string[] | null; logNote: { text: string; path: string } | null; t: Translate
  readPending: string | null; openTextFile: (path: string) => void
}): React.ReactElement {
  const { t } = props
  if (props.log === null) {
    return h('div', { className: cx('reading'), role: 'status' }, props.readPending === 'log' ? t('queue.a.reading') : t('queue.a.logNoDir'))
  }
  return h('div', { className: cx('log') },
    props.logNote === null ? null : h('p', { className: cx('note'), 'data-tq-log-note': 'true', role: 'status' },
      props.logNote.text, ' ',
      h('button', { type: 'button', className: cx('link'), 'data-tq-log-full': 'true', onClick: () => { props.openTextFile(props.logNote!.path) } }, t('queue.a.openFullFile'))),
    h('pre', { className: cx('logBody') }, props.log.join('\n')))
}

/** The progress view: the ops timeline, or the explicit "older task" fallback. */
function TimelineBody(props: {
  task: DispatchTask; timeline: TaskTimeline | 'older' | null; t: Translate; readPending: string | null
}): React.ReactElement {
  const { t } = props
  if (props.timeline === null) {
    return h('div', { className: cx('reading'), role: 'status' }, props.readPending === 'timeline' ? t('queue.a.reading') : t('queue.timeline.heading'))
  }
  if (props.timeline === 'older') return h('div', { className: cx('reading') }, t('queue.timeline.older'))
  const view = props.timeline
  return h('div', { className: cx('timeline') },
    view.events.length === 0 ? h('p', { className: cx('note') }, t('queue.timeline.empty')) : null,
    h('ol', { className: cx('timelineList') }, ...view.events.map((event, at) => h('li', { key: at, className: cx('timelineRow') },
      h('span', { className: cx('timelineWhen') }, event.stamp),
      h('span', { className: cx('timelineText') }, event.text)))),
    view.omitted_events > 0 || view.omitted_bytes > 0
      ? h('p', { className: cx('note') }, t('queue.timeline.omitted', { events: view.omitted_events, bytes: view.omitted_bytes }))
      : null,
    view.log_missing ? h('p', { className: cx('note') }, t('queue.timeline.noLog')) : null,
    view.audit_truncated ? h('p', { className: cx('note') }, t('queue.timeline.truncated')) : null)
}

/** The model picker: the host's list of choices in a Modal, not a form. */
function PickerBody(props: {
  picker: ModelPicker; pickerReason: string; t: Translate; busy: boolean
  onSave: (model: string, effort: string) => void
}): React.ReactElement {
  const [model, setModel] = useState(props.picker.model)
  const [effort, setEffort] = useState(props.picker.effort)
  const efforts = props.picker.efforts[model] ?? []
  const t = props.t
  return h('div', { className: cx('picker') },
    props.picker.reason === '' ? null : h('p', { className: cx('note'), role: 'status' }, props.picker.reason || props.pickerReason),
    h('div', { className: cx('pickerModels'), role: 'listbox', 'aria-label': t('queue.d.model') },
      ...props.picker.models.map((name) => h('button', {
        type: 'button', key: name, role: 'option', 'aria-selected': name === model,
        className: cx('pickerRow', name === model && 'pickerRowOn'),
        onClick: () => { setModel(name); setEffort('') },
      }, h('span', { className: cx('pickerName') }, _modelView(name).label),
        name === props.picker.model ? h('span', { className: cx('pickerBadge') }, t('queue.p.current')) : null))),
    efforts.length === 0 ? null : h('div', { className: cx('pickerEfforts'), role: 'listbox', 'aria-label': t('queue.d.effort') },
      ...efforts.map((level) => h('button', {
        type: 'button', key: level, role: 'option', 'aria-selected': level === effort,
        className: cx('pickerRow', level === effort && 'pickerRowOn'), onClick: () => { setEffort(level) },
      }, level))),
    h('div', { className: cx('pickerActions') },
      h(Button, { variant: 'outline', size: 'md', attrs: { onClick: () => { props.onSave(model, effort) }, disabled: props.busy || !props.picker.allowed } }, t('queue.a.save'))))
}

/** One action's answer, in the reader's words (the ops entry's own message otherwise). */
function describe(result: QueueActionResult, t: Translate): string {
  let detail: Record<string, unknown> = {}
  try { detail = JSON.parse(result.detail || '{}') as Record<string, unknown> } catch { detail = {} }
  if (!result.ok) return t('queue.r.failed', { message: result.message || String(result.code) })
  switch (result.action) {
    case 'cancel':
      if (detail.was === 'queued') return t('queue.r.cancelledQueued')
      return detail.session ? t('queue.r.cancelledRunning', { resume: String(detail.resume ?? '') }) : t('queue.r.cancelledQueued')
    case 'priority': {
      const queue = Array.isArray(detail.queue) ? detail.queue as string[] : []
      return detail.changed === false ? String(detail.message ?? '') : t('queue.r.priority', { n: String(detail.position ?? queue.length) })
    }
    case 'model': return t('queue.r.model', { model: String(detail.model_next ?? ''), effort: String(detail.effort_next ?? '') })
    case 'retry': return t('queue.r.retry', { id: String(detail.new_id ?? '') })
    case 'wrapup': return t('queue.r.wrapup')
    default: return result.message
  }
}
