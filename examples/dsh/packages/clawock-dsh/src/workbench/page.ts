/**
 * The Workbench page: one host main-panel page on the Automation tasks page
 * grammar. Heading, intro line, a three-way page switcher in the heading,
 * one status filter row, one flat task list, and a right-hand detail pane.
 *
 * What is deliberately absent: accordions, a group-by toggle, a stored fold
 * map and overlay sheets for brief/log/timeline. The list is flat and the
 * detail owns its views, so a state is always one visible thing.
 *
 * The view/overlay state machine (`workbench.ts`) still owns navigation:
 * tab, phone focus, the three overview layers and the one toast are values of
 * one reducer; the filter and the detail's view tabs are local UI state.
 */
import type * as React from 'react'
import { cx, h, useEffect, useId, useRef, useState, WORKBENCH_WIDE, type Translate } from './base.ts'
import { EmptyState, FilterTab, IconButton, Row } from './primitives.ts'
import {
  hhmmOf, lastPatrolAt, useMedia,
} from './shared.ts'
import { TaskDetail } from './detail.ts'
import { ProvidersView } from './providers.ts'
import {
  historyDay, renderHistoryBody, renderPatrolBody, renderStatsBody, renderStatsBar, renderStatsSeries,
} from './overview.ts'
import { useProviderReadings, useTaskQueue, useTaskStats } from './data.ts'
import type { WorkbenchInjected, WorkbenchProps } from './injection.ts'
import {
  initialWorkbenchState, reduceWorkbench, workbenchSubscriptions,
  type WorkbenchAction, type WorkbenchPhase, type WorkbenchState, type WorkbenchTab,
} from '../workbench.ts'
import {
  _panelSources, _slotLanes, agentWindows, historyRowsView, opsFooter, panelNotices, patrolSection,
  providerAlerts, providerRowsView, splitPending, statsView, taskTitle, waitShort, waitSpoken, waitedOf,
  type BalanceRow, type ProviderRowView,
} from '../panel.ts'
import type { DispatchTask, TaskQueueResult } from '../types.ts'
import { PROVIDER_JOIN } from '../providers.ts'

const PIN_KEY = 'workbench.provider.pin.v2'
const UPDATED_MS = 1600
const TOAST_MS = 6000

function readPin(): string | null {
  try {
    if (typeof window === 'undefined' || window.localStorage === undefined) return null
    const raw = window.localStorage.getItem(PIN_KEY)
    return raw === null || raw === '' ? null : raw
  } catch { return null }
}

function savePin(value: string | null): void {
  try {
    if (typeof window === 'undefined' || window.localStorage === undefined) return
    if (value === null) window.localStorage.removeItem(PIN_KEY)
    else window.localStorage.setItem(PIN_KEY, value)
  } catch { /* private mode keeps the choice for this visit */ }
}

/** The status filter's three values; `all` is the default because it hides nothing. */
type StatusFilter = 'all' | 'pending' | 'live'
const FILTERS: readonly StatusFilter[] = ['all', 'pending', 'live']

/**
 * Render the Workbench.
 * @param props - injected data channels, write door, file preview and locale seat.
 * @returns the page.
 */
export function WorkbenchPage(props: WorkbenchProps): React.ReactElement {
  const { t } = props
  const queue = useTaskQueue(props)
  const [nav, setNav] = useState<WorkbenchState>(initialWorkbenchState)
  const desktop = useMedia(WORKBENCH_WIDE)
  const [filter, setFilter] = useState<StatusFilter>('all')
  const [pinned, setPinned] = useState<string | null>(readPin)
  // The detail's view is page state so it survives a detail remount and a queue refresh.
  const [detailTab, setDetailTab] = useState<'summary' | 'brief' | 'log' | 'timeline'>('summary')
  const [updated, setUpdated] = useState(false)
  const updatedTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const groupId = useId()
  const panelId = groupId + '-panel'
  const subs = workbenchSubscriptions(nav)
  const balances = useProviderReadings(props, 'workbench-page', subs.balances)
  const stats = useTaskStats(props, subs.stats)

  const navigate = (action: WorkbenchAction): void => {
    setNav((current) => reduceWorkbench(current, action, {
      strict: typeof globalThis !== 'undefined' && (globalThis as { __CLAWOCK_WORKBENCH_STRICT__?: boolean }).__CLAWOCK_WORKBENCH_STRICT__ === true,
      log: () => { /* production ignores an edge that a stale reply raced; the visible state stays legal */ },
    }))
  }
  const notify = (ok: boolean, text: string): void => { navigate({ type: 'TOAST', ok, text }) }
  const refresh = (): void => {
    if (nav.tab === 'providers') balances.refresh()
    else queue.refresh()
    setUpdated(true)
    if (updatedTimer.current !== null) clearTimeout(updatedTimer.current)
    updatedTimer.current = setTimeout(() => { setUpdated(false) }, UPDATED_MS)
  }
  useEffect(() => () => { if (updatedTimer.current !== null) clearTimeout(updatedTimer.current) }, [])
  useEffect(() => {
    if (nav.toast === null) return undefined
    const timer = setTimeout(() => { navigate({ type: 'DISMISS_TOAST' }) }, TOAST_MS)
    return () => { clearTimeout(timer) }
  }, [nav.toast])

  const result = queue.data.result
  const now = Date.now()
  const pending = result?.pending ?? []
  const split = splitPending(pending)
  const live = (result?.active ?? []).filter((task) => !task.patrol)
  const counts = { pending: split.review.length + split.stuck.length, live: live.length }
  const rows: DispatchTask[] = filter === 'pending' ? [...split.stuck, ...split.review]
    : filter === 'live' ? live
      : [...split.stuck, ...split.review, ...live]
  const selected = nav.taskId === null ? null : [...pending, ...live, ...(result?.recent ?? [])].find((task) => task.id === nav.taskId) ?? null
  const selectedLive = selected !== null && live.some((task) => task.id === selected.id)
  const alerts = providerAlerts(balances.rows)
  const sources = _panelSources(balances.data.result?.providers ?? [], result)
  const rowMap = new Map(balances.rows.map((row) => [row.provider, row] as const))
  const providerRows = providerRowsView(sources, rowMap, result, t, now)
  const providers: ProviderRowView[] = pinned === null ? providerRows
    : [...providerRows.filter((row) => row.key === pinned), ...providerRows.filter((row) => row.key !== pinned)]
  const statsData = stats.data === null ? null : statsView(stats.data, t)
  const patrol = result === null ? null : patrolSection(result, t, now)
  const historyRows = historyRowsView(result, t, now)
  const footer = opsFooter(result, t)
  const lastPatrol = result?.patrol?.rounds?.[0] ?? null
  const patrolSummary = lastPatrol === null
    ? t('workbench.overview.noPatrol', { time: hhmmOf(result?.patrol?.untilMs ?? null) })
    : hhmmOf(lastPatrolAt(result)) + (lastPatrol.seconds == null ? '' : ' · ' + waitShort(lastPatrol.seconds * 1000))
  const statsSummary = statsData?.summaryLine ?? (stats.loading ? t('workbench.overview.loading')
    : stats.error !== null ? t('workbench.overview.unavailable', { message: stats.error }) : '—')
  const patrolOpen = (result?.patrol?.progress?.areas ?? []).map((area) => (area as { open?: unknown }).open)
  const openCount = patrolOpen.length === 0 || patrolOpen.some((value) => value === null || value === undefined || !Number.isFinite(Number(value)))
    ? null : patrolOpen.reduce<number>((sum, value) => sum + Number(value), 0)
  const intro = nav.tab === 'tasks'
    ? t('workbench.sub.tasks', { n: counts.pending, age: counts.pending === 0 ? '—' : waitShort(Math.min(...[...split.stuck, ...split.review].map((task) => waitedOf(task, now)), Infinity)) })
    : nav.tab === 'providers'
      ? t(alerts.length === 1 ? 'workbench.sub.providersOne' : 'workbench.sub.providers', { n: providers.length, alerts: alerts.length })
      : t('workbench.sub.overview', { time: hhmmOf(lastPatrolAt(result)), n: openCount ?? '—' })

  const openTask = (task: DispatchTask, fromHistory = false): void => {
    setDetailTab('summary')
    if (fromHistory) {
      navigate({ type: 'OPEN_TASK', id: task.id, mobile: !desktop, from: 'history' })
      return
    }
    if (desktop) navigate({ type: 'SELECT_TASK', id: task.id })
    else navigate({ type: 'OPEN_TASK', id: task.id, mobile: true })
  }
  const back = (): void => { navigate({ type: 'BACK' }) }

  // The desktop column shows the oldest task until the reader picks another:
  // a list beside an empty pane would waste half the page on first paint.
  useEffect(() => {
    if (!desktop || nav.phase !== 'queue' || nav.tab !== 'tasks' || nav.taskId !== null) return
    const first = rows[0]
    if (first !== undefined) navigate({ type: 'SELECT_TASK', id: first.id })
  }, [desktop, nav.phase, nav.tab, nav.taskId, rows.length])

  // Escape returns from a layer or the phone focus view; it never leaves the page.
  useEffect(() => {
    const onKey = (event: KeyboardEvent): void => {
      if (event.key !== 'Escape' || event.defaultPrevented) return
      if (nav.phase === 'focus' || nav.phase === 'patrol' || nav.phase === 'stats' || nav.phase === 'history') {
        event.preventDefault()
        back()
      }
    }
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return undefined
    window.addEventListener('keydown', onKey)
    return () => { window.removeEventListener('keydown', onKey) }
  }, [nav.phase])

  const titleRef = useRef<HTMLHeadingElement | null>(null)
  useEffect(() => {
    if (nav.phase !== 'focus') return undefined
    titleRef.current?.focus({ preventScroll: true })
  }, [nav.phase, nav.taskId])

  const pageTabs: Array<{ id: WorkbenchTab; label: string; count?: number }> = [
    { id: 'tasks', label: t('workbench.tab.tasks'), count: counts.pending + counts.live },
    { id: 'providers', label: t('workbench.tab.providers'), count: alerts.length },
    { id: 'overview', label: t('workbench.tab.overview') },
  ]

  const heading = h('header', { className: cx('pageHeading') },
    h('div', { className: cx('pageHeadingText') },
      h('h1', { className: cx('pageTitle') }, t('workbench.title')),
      h('p', { className: cx('pageIntro'), 'aria-live': 'polite' }, updated ? t('workbench.updated') : intro)),
    h('div', { className: cx('headingActions') },
      h(IconButton, {
        label: nav.tab === 'providers' ? t('workbench.refresh.providers') : t('workbench.refresh.tasks'),
        icon: h('svg', { width: 16, height: 16, viewBox: '0 0 16 16', fill: 'none', 'aria-hidden': 'true' },
          h('path', { d: 'M13 8a5 5 0 1 1-1.6-3.7M13 2.6V5h-2.4', stroke: 'currentColor', strokeWidth: 1.35, strokeLinecap: 'round', strokeLinejoin: 'round' })),
        attrs: { 'data-wb-refresh': 'true', onClick: refresh },
      }),
      h('div', { className: cx('pageTabs'), role: 'group', 'aria-label': t('workbench.tab.aria') },
        ...pageTabs.map((tab) => h(FilterTab, {
          key: tab.id,
          label: tab.label,
          pressed: nav.tab === tab.id,
          count: tab.count === undefined || tab.count === 0 ? undefined : tab.count,
          attrs: {
            'data-wb-page-tab': tab.id,
            onClick: () => { if (nav.tab !== tab.id) navigate({ type: 'TAB', tab: tab.id }) },
          },
        })))))

  const filterRow = h('div', { className: cx('filters'), role: 'group', 'aria-label': t('workbench.filter.aria') },
    ...FILTERS.map((value) => h(FilterTab, {
      key: value,
      label: t('workbench.filter.' + value),
      pressed: filter === value,
      attrs: { 'data-wb-filter': value, onClick: () => { setFilter(value) } },
    })))

  const list = rows.length === 0
    ? h(EmptyState, {
      attrs: { 'data-wb-empty': 'true' },
      title: t('workbench.empty.title'),
      body: t('workbench.empty.body'),
      meta: t('workbench.empty.meta', { time: hhmmOf(lastPatrolAt(result)) }),
    })
    : h('ul', { className: cx('list'), 'aria-label': t('workbench.list.aria') },
      ...rows.map((task) => {
        const stuck = split.stuck.some((row) => row.id === task.id)
        const said = (task.needs ?? '').split('\n')[0]?.trim() ?? ''
        const sub = /^(?:none|no|n\/a|—|–|-|无|暂无|没有)$/i.test(said) ? '' : said
        return h('li', { key: task.id },
          h(Row, {
            selected: nav.taskId === task.id,
            attrs: {
              'data-wb-task': task.id,
              'data-wb-stuck': stuck ? 'true' : undefined,
              'data-wb-row-solo': sub === '' ? 'true' : undefined,
              'aria-label': t('workbench.rowAria', { title: taskTitle(task), time: waitSpoken(waitedOf(task, now), t) }),
              'aria-expanded': nav.taskId === task.id,
              onClick: () => { openTask(task) },
            },
          },
            h('span', { className: cx('rowMain') },
              h('span', { className: cx('rowTitle') }, taskTitle(task)),
              sub === '' ? null : h('span', { className: cx('rowSub') }, sub)),
            h('span', { className: cx('rowAge') }, waitShort(waitedOf(task, now)))))
      }))

  const overview = h('ul', { className: cx('list', 'overviewList'), 'aria-label': t('workbench.tab.overview') },
    ...[
      { key: 'patrol', label: t('workbench.overview.patrol'), summary: patrolSummary, open: () => { navigate({ type: 'OPEN_PATROL' }) } },
      { key: 'stats', label: t('workbench.overview.stats'), summary: statsSummary, open: () => { navigate({ type: 'OPEN_STATS' }) } },
      { key: 'history', label: t('workbench.overview.history'), summary: t('workbench.overview.historySummary', { n: historyRows.length }), open: () => { navigate({ type: 'OPEN_HISTORY' }) } },
    ].map((entry) => h('li', { key: entry.key },
      h(Row, {
        attrs: { 'data-wb-entry': entry.key, onClick: entry.open },
      },
        h('span', { className: cx('rowMain') },
          h('span', { className: cx('rowTitle') }, entry.label),
          h('span', { className: cx('rowSub') }, entry.summary)),
        h('span', { className: cx('rowChev'), 'aria-hidden': 'true' }, '›')))))

  const overviewFooter = footer === null ? null : h('p', {
    className: cx('opsFooter'), 'data-wb-ops': footer.version,
  }, footer.text)

  const notices = nav.phase === 'queue' && nav.tab === 'tasks'
    ? panelNotices({ queue: result, queueError: queue.data.error, balances: null, balanceError: null, rowCount: 0 }, t)
    : []
  const noticeBlock = notices.length === 0 ? null : h('div', { className: cx('notices'), 'data-wb-notices': 'true' },
    ...notices.map((notice) => h('p', { key: notice.key, className: cx('note', notice.bad && 'noteBad'), role: notice.bad ? 'status' : undefined }, notice.text)))

  const detail = selected === null ? null : h(TaskDetail, {
    key: selected.id,
    task: selected,
    live: selectedLive,
    now,
    t,
    writable: result?.ops?.available === true && props.runQueueAction !== undefined,
    runAction: props.runQueueAction,
    queue: result,
    openFile: props.openFile,
    windowsOf: (agent) => agentWindowsOf(result, rowMap, agent),
    sourceOf: (agent) => sourceOf(result, rowMap, agent),
    onChanged: () => { queue.refresh() },
    notice: nav.toast,
    notify,
    onBack: nav.phase === 'focus' ? back : undefined,
    titleRef,
    tab: detailTab,
    onTabChange: setDetailTab,
  })

  const backRow = (label: string, onClick: () => void): React.ReactElement =>
    h('div', { className: cx('returnBar') },
      h('button', { type: 'button', className: cx('returnButton'), 'data-wb-back': 'true', 'aria-label': label, title: label, onClick },
        h('span', { className: cx('returnChev'), 'aria-hidden': 'true' }, '‹'), label))

  const patrolLayer = h('div', { className: cx('layer'), 'data-wb-patrol-layer': 'true' },
    backRow(t('workbench.back.overview'), back),
    h('div', { className: cx('layerBody'), 'data-wb-scroll': 'true' },
      patrol === null
        ? h('p', { className: cx('note') }, t('workbench.overview.noPatrol', { time: hhmmOf(result?.patrol?.untilMs ?? null) }))
        : renderPatrolBody(patrolSummaryRows(result, t, now, openCount), patrol, t)))

  const statsLayer = h('div', { className: cx('layer'), 'data-wb-stats-layer': 'true' },
    backRow(t('workbench.back.overview'), back),
    h('div', { className: cx('layerBody'), 'data-wb-scroll': 'true' },
      stats.data === null
        ? h('p', { className: cx('note') }, stats.loading ? t('workbench.overview.loading') : t('workbench.overview.unavailable', { message: stats.error ?? '' }))
        : statsData === null ? h('p', { className: cx('note') }, t('workbench.overview.unavailable', { message: stats.data.error ?? '' }))
          : h('div', null, statsHero(statsData, t), renderStatsBody(statsData, t))))

  const historyLayer = h('div', { className: cx('layer'), 'data-wb-history-layer': 'true' },
    backRow(t('workbench.back.overview'), back),
    h('div', { className: cx('layerBody'), 'data-wb-scroll': 'true' },
      renderHistoryBody(historyRows, t, now, (id) => {
        const task = (result?.recent ?? []).find((row) => row.id === id)
        if (task !== undefined) openTask(task, true)
      }, () => { navigate({ type: 'TAB', tab: 'tasks' }) })))

  const pageContent = nav.phase === 'patrol' ? patrolLayer
    : nav.phase === 'stats' ? statsLayer
      : nav.phase === 'history' ? historyLayer
        : nav.phase === 'focus' ? h('div', { className: cx('focusPage'), 'data-wb-focus': 'true' }, detail)
          : h('div', null,
            heading,
            noticeBlock,
            nav.tab === 'tasks' ? filterRow : null,
            nav.tab === 'tasks' ? list
              : nav.tab === 'providers' ? h(ProvidersView, {
                rows: providers, t, now,
                detailOf: (provider: string) => rowMap.get(provider),
                loading: balances.data.loading, error: balances.data.error,
                pinned,
                onPin: (key) => {
                  const next = pinned === key ? null : key
                  setPinned(next)
                  savePin(next)
                },
              })
                : h('div', null, overview, overviewFooter))

  return h('section', {
    className: cx('page'), 'data-wb': 'true', 'data-wb-view': nav.phase, 'data-wb-tab': nav.tab,
    'aria-label': t('workbench.title'),
  },
    h('div', { className: cx('listPane') },
      h('div', { className: cx('pageScroll'), 'data-wb-scroll': nav.phase === 'queue' ? 'true' : undefined },
        h('div', { className: cx('pageContent', nav.phase === 'focus' && 'focusContent') }, pageContent))),
    desktop && nav.phase === 'queue' && nav.tab === 'tasks' && detail !== null
      ? h('aside', { className: cx('detailPane'), 'data-wb-pane': 'true' }, detail)
      : null,
    h('div', { className: cx('toastHost'), role: 'status', 'data-wb-toast': nav.toast === null ? undefined : (nav.toast.ok ? 'ok' : 'bad') },
      nav.toast === null ? null : nav.toast.text))
}

/** The agent's quota windows, or undefined when no balance row knows the agent. */
function agentWindowsOf(_result: TaskQueueResult | null, rowMap: Map<string, BalanceRow>, agent: string): ReadonlyArray<{ resetAtMs?: number | null }> | undefined {
  return agentWindows(rowMap, agent)
}

/** What pays for an agent's work, from the provider join and the queue row. */
function sourceOf(result: TaskQueueResult | null, rowMap: Map<string, BalanceRow>, agent: string) {
  const join = PROVIDER_JOIN.find((row) => row.agent === agent)
  const queueRow = (result?.queues ?? []).find((row) => row.agent === agent)
  return {
    plan: join?.plan ?? null,
    row: join?.provider ? rowMap.get(join.provider) : undefined,
    pool: join?.kind === 'pool' ? _poolPositionOf(result) : undefined,
    poolSize: join?.kind === 'pool' ? result?.opencodePool?.length ?? 0 : 0,
    lane: result === null ? undefined : _slotLanes(result).find((lane) => lane.agent === agent),
    quotaUntilMs: queueRow?.quotaUntilMs ?? null,
    quotaBy: queueRow?.quotaBy ?? '',
  }
}

// panel.ts owns the pool projection; this thin wrapper keeps the page's
// import list to one module.
import { _poolPosition as _poolPositionOf } from '../panel.ts'

/** The stats layer's hero: the same three metrics and completion bar as the entry. */
function statsHero(view: NonNullable<ReturnType<typeof statsView>>, t: Translate): React.ReactElement {
  const totals = view.totals
  const settled = totals.settled
  return h('div', { className: cx('hero') },
    h('div', { className: cx('heroMetrics') },
      ...[
        [t('stats.metric.tasks'), String(totals.tasks)],
        [t('stats.metric.tokens'), totals.tokensText],
        [t('stats.metric.cost'), totals.costCellText],
      ].map(([label, value], at) => h('div', { className: cx('heroMetric'), key: 'm' + at },
        h('span', { className: cx('heroLabel') }, label),
        h('span', { className: cx('heroValue'), title: at === 2 && totals.costTitle ? totals.costTitle : undefined }, value)))),
    h('div', { className: cx('heroBar'), 'aria-hidden': 'true' }, renderStatsBar({
      done: totals.done, partial: Math.max(0, settled - totals.done), unfinished: 0, live: totals.live,
    }, true)),
    h('p', { className: cx('note') }, t('workbench.overview.done', { n: totals.done }) + ' · ' + t('workbench.overview.open', { n: Math.max(0, settled - totals.done) })))
}

/** The patrol layer's four summary rows above its tiles. */
function patrolSummaryRows(result: TaskQueueResult | null, t: Translate, now: number, openCount: number | null): React.ReactNode {
  const round = result?.patrol?.rounds?.[0] ?? null
  const progress = result?.patrol?.progress ?? null
  return h('div', { className: cx('summaryRows') },
    h('div', { className: cx('summaryRow') },
      h('span', null, t('workbench.overview.lastRound')),
      h('span', null, round === null ? t('workbench.overview.noPatrol', { time: hhmmOf(result?.patrol?.untilMs ?? null) })
        : hhmmOf(lastPatrolAt(result)) + (round.seconds == null ? '' : ' · ' + waitShort(round.seconds * 1000)))),
    h('div', { className: cx('summaryRow') },
      h('span', null, t('workbench.overview.coverage')),
      h('span', null, progress === null ? '—' : t('workbench.overview.areaCount', { n: progress.areas.length }) + ' · ' + t('workbench.overview.lensCount', { n: progress.lenses.length }))),
    h('div', { className: cx('summaryRow') },
      h('span', null, t('workbench.overview.unresolved')),
      h('span', { 'data-wb-overview-open': openCount === null ? 'unknown' : String(openCount) }, openCount === null ? '—' : String(openCount))),
    h('div', { className: cx('summaryRow') },
      h('span', null, t('workbench.overview.cadence')),
      h('span', null, t('workbench.overview.every', { every: '6h', time: hhmmOf(result?.patrol?.untilMs ?? null) }))))
}
