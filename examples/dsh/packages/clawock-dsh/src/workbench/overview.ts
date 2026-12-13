/**
 * The Overview surfaces: Patrol, Stats and History. They are page views of
 * their own (the same back crumb grammar as a detail), and they read the same
 * panel projections the entries summarise — one source, so an entry and the
 * page it opens cannot disagree.
 */
import type * as React from 'react'
import { h, type Translate } from './base.ts'
import styles from '../styles.module.css'
import { Card, EmptyState, Row } from './primitives.ts'
import {
  chartRole, renderAgentGlyph, renderRoleGlyph, renderWorkbenchChevron, renderWorkbenchGlyph,
} from './shared.ts'
import { compactCount, type HistoryRowView, type PanelModel, type PatrolRhythm, type CoverageView, type StatsView, type StatsSeriesView } from '../panel.ts'

/** Resolve the Overview bodies' existing `.pbc`/`.tq` classes through the sheet that defines them. */
function cx(...tokens: (string | false | null | undefined)[]): string {
  const out: string[] = []
  for (const token of tokens) {
    if (token === '' || token === false || token === null || token === undefined) continue
    out.push(styles[token] ?? token)
  }
  return out.join(' ')
}

export function renderPatrolRhythm(rhythm: PatrolRhythm): React.ReactElement {
  return h('div', { className: cx('tq-rhythm'), 'data-tq-rhythm': 'true' },
    h('div', { className: cx('tq-rhythm-bar'), 'aria-hidden': 'true' },
      ...rhythm.bars.map((bar, at) => h('span', {
        key: bar.key,
        className: cx('tq-rhythm-seg'),
        'data-role': chartRole(bar.role),
        'data-tq-rhythm-round': bar.round,
        title: bar.title,
        style: { transitionDelay: (at * 30) + 'ms' },
      }))),
    h('div', { className: cx('tq-rhythm-summary') },
      ...rhythm.summary.flatMap((item, at) => [
        at === 0 ? null : h('span', { key: 'sep-' + item.role, className: cx('tq-rhythm-sep') }, ' · '),
        h('span', { key: item.role, className: cx('tq-rhythm-item'), 'data-role': chartRole(item.role) },
          h('span', { className: cx('tq-rhythm-dot'), 'aria-hidden': 'true' }), item.text),
      ].filter((part): part is NonNullable<typeof part> => part !== null))))
}

/** The coverage tables, shared by the page; the page's scroll and back bar are the layer's. */
export function renderCoverageTables(view: CoverageView, t: Translate): Array<React.ReactElement | null> {
  const link = (name: string, href: string): React.ReactElement => h('a', { className: cx('tq-cov-name'), href, target: '_blank', rel: 'noopener noreferrer' }, name)
  const heading = (text: string, note: string): React.ReactElement[] => [
    h('h3', { className: cx('tq-cov-head'), key: 'h' }, text),
    h('p', { className: cx('tq-cov-note'), key: 'n' }, note),
  ]
  const nothing = h('p', { className: cx('tq-cov-note') }, view.empty)
  const badge = (open: string, hasOpen: boolean | null): React.ReactElement =>
    h('span', { className: cx('tq-cov-open'), 'data-open': hasOpen === null ? 'unknown' : String(hasOpen) }, open)
  const needs = view.lenses.filter((l) => l.hasOpen === true || l.last?.state?.role === 'fail')
  const rest = view.lenses.filter((l) => !needs.includes(l))
  let lensAt = 0
  const lensRow = (l: (typeof view.lenses)[number]): React.ReactElement => {
    const delay = (Math.min(lensAt++, 7) * 30) + 'ms'
    return h('li', { key: l.name, className: cx('tq-cov-lens'), 'data-coverage-lens': l.name },
      h('div', { className: cx('tq-cov-lens-head') },
        h('span', { className: cx('tq-cov-lens-name') },
          h('span', { className: cx('tq-cov-lens-dot'), 'data-role': chartRole(l.last?.state?.role), 'aria-hidden': 'true' }),
          link(l.name, l.href)),
        badge(l.open, l.hasOpen)),
      h('div', { className: cx('tq-cov-lens-meta') },
        l.last === null
          ? h('span', { className: cx('tq-cov-last') }, l.none)
          : h('span', { className: cx('tq-cov-last') },
            h('span', { key: 'r' }, l.last.round),
            l.last.state === null ? null : h('span', { key: 's', className: cx('tq-cov-state'), 'data-role': l.last.state.role, title: l.last.state.title },
              renderRoleGlyph(l.last.state.role), l.last.state.text),
            l.when === null ? null : h('span', { key: 'w' }, l.when.text),
            l.last.model === '' ? null : h('span', { key: 'm', className: cx('tq-cov-model') }, l.last.model)),
        h('span', { className: cx('tq-cov-runs') },
          h('span', { className: cx('tq-cov-runs-bar'), 'aria-hidden': 'true' },
            l.runsShare === null ? null : h('span', { className: cx('tq-cov-runs-fill'), style: {
              width: Math.max(2, Math.round(l.runsShare * 28)) + 'px', transitionDelay: delay } })),
          h('span', { className: cx('tq-cov-runs-num') }, l.runs + ' ' + view.columns.runs))))
  }
  const band = (kind: 'needs' | 'rotation', label: string): React.ReactElement =>
    h('div', { key: 'band-' + kind, className: cx('tq-cov-band'), 'data-band': kind, role: 'heading', 'aria-level': 5 },
      h('span', { className: cx('tq-cov-band-dot'), 'aria-hidden': 'true' }),
      h('span', null, label))
  return [
    ...view.alerts.map((text) => h('div', { key: text, className: cx('tq-cov-alert'), role: 'status' }, text)),
    h('section', { className: cx('tq-cov-block'), 'data-coverage': 'areas' },
      ...heading(view.areaHeading, view.areaNote),
      view.areas.length === 0 && view.clear.names.length === 0 ? nothing : null,
      view.areas.length === 0 ? null : h('ul', { className: cx('tq-cov-list') }, ...view.areas.map((a, at) =>
        h('li', { key: a.name, className: cx('tq-cov-area'), 'data-coverage-area': a.name },
          h('div', { className: cx('tq-cov-area-head') },
            link(a.name, a.href),
            badge(a.open, a.hasOpen)),
          h('span', { className: cx('tq-cov-bar'), 'aria-hidden': 'true' },
            a.share === null ? null : h('span', { className: cx('tq-cov-fill'), style: {
              width: Math.round(a.share * 100) + '%', transitionDelay: (Math.min(at, 7) * 30) + 'ms' } }))))),
      view.clear.names.length === 0 ? null : h('div', { className: cx('tq-cov-clear') },
        h('span', { className: cx('tq-cov-clear-label') }, h('span', { className: cx('tq-cov-clear-mark') }, renderRoleGlyph('done')), view.clear.label),
        ...view.clear.names.map((a) => h('span', { key: a.name, 'data-coverage-area': a.name }, link(a.name, a.href))))),
    h('section', { className: cx('tq-cov-block'), 'data-coverage': 'lenses' },
      ...heading(view.lensHeading, view.lensNote),
      view.lenses.length === 0 ? nothing : [
        needs.length === 0 ? null : band('needs', t('queue.coverage.needsLook')),
        h('ul', { key: 'needs-list', className: cx('tq-cov-list') }, ...needs.map(lensRow)),
        rest.length === 0 ? null : band('rotation', t('queue.coverage.byRotation')),
        h('ul', { key: 'rest-list', className: cx('tq-cov-list') }, ...rest.map(lensRow)),
      ]),
    view.footnote === '' ? null : h('p', { className: cx('tq-cov-foot') }, view.footnote),
  ]
}

/** One read-only dashboard tile: label (with its mark), value, caption. */

export function renderPatrolKpi(kind: string, label: string, value: string, caption: string,
  dot: React.ReactElement | null): React.ReactElement {
  return h('div', { className: cx('tq-patrol-kpi'), 'data-tq-patrol-kpi': kind },
    h('div', { className: cx('tq-patrol-kpi-label') }, dot, h('span', null, label)),
    h('div', { className: cx('tq-patrol-kpi-value') }, value),
    h('div', { className: cx('tq-patrol-kpi-caption') }, caption))
}

/** The patrol page opens with four tiles: latest verdict, open areas, open lenses, rounds. */
export function renderPatrolKpis(patrol: NonNullable<PanelModel['patrol']>, t: Translate): React.ReactElement {
  const latest = patrol.rounds[0] ?? null
  const progress = patrol.progress
  const latestCaption = latest === null
    ? t('queue.patrol.kpi.none')
    : [latest.state?.text ?? '', latest.facts.when?.text ?? ''].filter((part) => part !== '').join(' · ')
  const latestDot = latest === null || latest.state === null ? null
    : h('span', { className: cx('tq-patrol-kpi-dot'), 'data-role': chartRole(latest.state.role), 'aria-hidden': 'true' })
  const openAreas = progress?.areas.filter((area) => Number(area.open ?? 0) > 0).length ?? null
  const openLenses = progress === null ? null : progress.lenses.filter((lens) => lens.hasOpen === true).length
  const areaTone = progress === null ? 'unknown' : progress.tone
  const lensTone = progress === null ? 'unknown' : openLenses! > 0 ? 'open' : 'none'
  const areaCaption = progress === null
    ? t('queue.patrol.kpi.unknown')
    : areaTone === 'none' ? t('queue.patrol.kpi.noneOpen') : t('queue.patrol.kpi.open')
  const lensCaption = progress === null
    ? t('queue.patrol.kpi.unknown')
    : openLenses! > 0 ? t('queue.patrol.kpi.open') : t('queue.patrol.kpi.noneOpen')
  return h('div', { className: cx('tq-patrol-kpis'), 'data-tq-patrol-dashboard': 'true' },
    renderPatrolKpi('latest', t('queue.patrol.kpi.latest'), latest === null ? '—' : latest.name,
      latestCaption, latestDot),
    renderPatrolKpi('areas', t('queue.patrol.kpi.areas'), openAreas === null ? '—' : String(openAreas),
      areaCaption, h('span', { className: cx('tq-patrol-kpi-dot'), 'data-coverage-state': areaTone, 'aria-hidden': 'true' })),
    renderPatrolKpi('lenses', t('queue.patrol.kpi.lenses'), openLenses === null ? '—' : String(openLenses),
      lensCaption, h('span', { className: cx('tq-patrol-kpi-dot'), 'data-coverage-state': lensTone, 'aria-hidden': 'true' })),
    renderPatrolKpi('rounds', t('queue.patrol.kpi.rounds'), String(patrol.rounds.length),
      t('queue.patrol.kpi.roundsCaption'), null))
}

/** One patrol round: round · state · time · duration, on one line, right edges aligned. */
export function renderPatrolRounds(patrol: NonNullable<PanelModel['patrol']>, t: Translate): React.ReactElement {
  if (patrol.rounds.length === 0) return h('p', { className: cx('wb-ov-note') }, t('queue.patrol.kpi.none'))
  return h('ul', { className: cx('wb-ov-rounds') }, ...patrol.rounds.map((round) => h('li', {
    key: round.key, className: cx('wb-ov-round'), 'data-wb-round': round.key,
  },
    h('span', { className: cx('wb-ov-round-main') },
      h('span', { className: cx('wb-ov-round-name') }, round.name),
      round.facts.model === undefined || round.facts.model === null ? null
        : h('span', { className: cx('wb-ov-round-model'), title: round.facts.model.title }, round.facts.model.text)),
    round.state === null ? h('span', { className: cx('wb-ov-round-state') }, '—')
      : h('span', { className: cx('wb-ov-round-state'), 'data-role': round.state.role, title: round.state.title },
        renderRoleGlyph(round.state.role), round.state.text),
    h('span', { className: cx('wb-ov-round-when') }, round.facts.when?.text ?? '—'),
    h('span', { className: cx('wb-ov-round-took') }, round.facts.took?.text ?? '—'))))
}

/** The patrol's live model: the round it is running and the free pool's rotation order. */
export function renderPatrolRotation(patrol: NonNullable<PanelModel['patrol']>, t: Translate): React.ReactElement | null {
  const rotation = patrol.rotation
  if (rotation.active === null && rotation.pool.length === 0 && rotation.last === null) return null
  const modelLine = (agent: string, model: string, task?: string): React.ReactElement => h('span', { className: cx('wb-patrol-model') },
    agent === '' ? null : renderAgentGlyph(agent, 16),
    h('span', { className: cx('wb-patrol-model-text'), title: task === undefined ? model : task + ' · ' + model },
      model === '' ? '—' : model))
  const pool = rotation.pool.length === 0
    ? h('span', { className: cx('wb-patrol-quiet') }, t('queue.patrol.rotation.poolEmpty'))
    : h('span', { className: cx('wb-patrol-pool') }, ...rotation.pool.map((model) => {
      const current = model === rotation.poolCurrent
      const next = model === rotation.poolNext && !current
      return h('span', {
        key: model, className: cx('wb-patrol-pool-chip', current && 'wb-patrol-pool-current', next && 'wb-patrol-pool-next'),
        'data-pool-model': model, 'data-pool-current': current ? 'true' : undefined, 'data-pool-next': next ? 'true' : undefined,
      },
        h('span', { className: cx('wb-patrol-pool-name') }, model),
        current ? h('span', { className: cx('wb-patrol-badge') }, t('queue.patrol.rotation.current')) : null,
        next ? h('span', { className: cx('wb-patrol-badge') }, t('queue.patrol.rotation.next')) : null)
    }))
  return h('section', { className: cx('wb-ov-sec'), 'data-wb-ov-sec': 'rotation' },
    h('div', { className: cx('wb-ov-sec-head') },
      h('h3', { className: cx('wb-ov-sec-title') }, t('queue.patrol.section.rotation')),
      h('span', { className: cx('wb-ov-sec-count') }, t(rotation.active === null ? 'queue.patrol.rotation.waiting' : 'queue.patrol.rotation.running'))),
    h(Card, { attrs: { className: cx('wb-patrol-rotation'), 'data-wb-patrol-rotation': 'true' } },
      h('div', { className: cx('wb-patrol-row') },
        h('span', { className: cx('wb-patrol-label') }, t('queue.patrol.rotation.now')),
        rotation.active === null
          ? h('span', { className: cx('wb-patrol-quiet') }, t('queue.patrol.rotation.none'))
          : modelLine(rotation.active.agent, rotation.active.model, rotation.active.task)),
      rotation.active !== null || rotation.last === null ? null : h('div', { className: cx('wb-patrol-row') },
        h('span', { className: cx('wb-patrol-label') }, t('queue.patrol.rotation.last')),
        modelLine(rotation.last.agent, rotation.last.model, rotation.last.round)),
      h('div', { className: cx('wb-patrol-row', 'wb-patrol-pool-row') },
        h('span', { className: cx('wb-patrol-label') }, t('queue.patrol.rotation.pool')),
        pool)))
}

/** The patrol fold's body: the four summary rows, KPI tiles, outcome strip, rounds and coverage. */
export function renderPatrolBody(summary: React.ReactNode, patrol: NonNullable<PanelModel['patrol']>, t: Translate): React.ReactElement {
  return h('div', { className: cx('wb-ov-body', 'pbc', 'tqf') },
    summary,
    renderPatrolKpis(patrol, t),
    renderPatrolRotation(patrol, t),
    patrol.rhythm === null ? null : h('section', { className: cx('wb-ov-sec'), 'data-wb-ov-sec': 'outcome' },
      h('div', { className: cx('wb-ov-sec-head') },
        h('h3', { className: cx('wb-ov-sec-title') }, t('queue.patrol.section.outcome')),
        h('span', { className: cx('wb-ov-sec-count') }, t('queue.patrol.count.rounds', { n: patrol.rounds.length }))),
      renderPatrolRhythm(patrol.rhythm)),
    h('section', { className: cx('wb-ov-sec'), 'data-wb-ov-sec': 'rounds' },
      h('div', { className: cx('wb-ov-sec-head') },
        h('h3', { className: cx('wb-ov-sec-title') }, t('queue.patrol.section.rounds')),
        h('span', { className: cx('wb-ov-sec-count') }, t('queue.patrol.count.records', { n: patrol.rounds.length }))),
      renderPatrolRounds(patrol, t)),
    patrol.progress === null ? null : h('section', { className: cx('wb-ov-sec', 'tq-cov'), 'data-wb-ov-sec': 'coverage' },
      h('div', { className: cx('wb-ov-sec-head') },
        h('h3', { className: cx('wb-ov-sec-title') }, t('queue.patrol.section.coverage')),
        h('span', { className: cx('wb-ov-sec-count') }, patrol.progress.conclusion)),
      ...renderCoverageTables(patrol.progress, t)))
}

/** The stats fold's body: the old per-agent tables and stacked chart, full width. */

export function renderStatsBody(stats: StatsView, t: Translate): React.ReactElement {
  const share = (agent: { settled: number; live: number; done: number; partial: number; unfinished: number }, kind: 'done' | 'partial' | 'unfinished' | 'live'): React.ReactElement | null => {
    const value = agent[kind]
    if (value <= 0) return null
    const total = agent.settled + agent.live
    if (total <= 0) return null
    return h('span', {
      key: kind, className: cx('wb-stats-seg-fill', 'wb-stats-seg-' + kind),
      style: { flexGrow: String(value) },
    })
  }
  const agentRow = (agent: StatsView['agents'][number]): React.ReactElement => h('div', {
    className: cx('wb-stats-agent'), key: 'a-' + agent.agent,
    'data-tq-stats-token': agent.agent, 'data-tq-stats-done': agent.agent,
  },
    h('div', { className: cx('wb-stats-agent-head') },
      h('span', { className: cx('wb-stats-agent-name') }, renderAgentGlyph(agent.agent, 16),
        h('span', { className: cx('wb-stats-agent-label') }, agent.label)),
      h('span', { className: cx('wb-stats-agent-numbers', 'tq-stats-numbers'), title: agent.costTitle || undefined },
        agent.tokensText + ' · ' + agent.costText)),
    h('span', { className: cx('wb-stats-seg'), 'aria-hidden': 'true' },
      share(agent, 'done'), share(agent, 'partial'), share(agent, 'unfinished'), share(agent, 'live')),
    h('div', { className: cx('wb-stats-agent-foot') },
      h('span', null, t('stats.card.done', { done: agent.done, settled: agent.settled })),
      h('span', null,
        t('stats.partial', { n: agent.partial }), ' · ', t('stats.unfinished', { n: agent.unfinished }),
        agent.live > 0 ? ' · ' + t('stats.live', { n: agent.live }) : '')))
  return h('div', { className: cx('wb-ov-body', 'wb-stats-body', 'pbc', 'tqf') },
    stats.series === null
      ? h(Card, { attrs: { className: cx('wb-stats-chart-card', 'wb-stats-chart-empty') } },
        h('div', { className: cx('wb-stats-card-head') },
          h('h3', { className: cx('wb-stats-card-title') }, t('stats.chart.title'))),
        h('div', { className: cx('wb-ov-note') }, t('workbench.overview.noData')))
      : renderStatsSeries(stats.series, t),
    h(Card, { attrs: { className: cx('wb-stats-agents') } },
      h('div', { className: cx('wb-stats-card-head') },
        h('h3', { className: cx('wb-stats-card-title') }, t('stats.agentsHeading')),
        h('span', { className: cx('wb-stats-card-sub') }, t('stats.agentsSub'))),
      ...stats.agents.map(agentRow)),
    h('p', { className: cx('tq-stats-foot') }, stats.footnote))
}

/** Day groups for the ended list: today, yesterday, then the local calendar date. */

export function historyDay(ms: number, now: number, t: Translate): string {
  const day = (value: number): number => { const d = new Date(value); d.setHours(0, 0, 0, 0); return d.getTime() }
  const today = day(now)
  const at = day(ms)
  if (at >= today) return t('workbench.history.today')
  if (at >= today - 86400_000) return t('workbench.history.yesterday')
  const d = new Date(ms)
  return String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0')
}

/** The history layer: a summary card, then one day group per ended run. */
export function renderHistoryBody(rows: HistoryRowView[], t: Translate, now: number,
  open: (id: string, element: HTMLElement | null) => void, onTasks: () => void): React.ReactElement {
  if (rows.length === 0) {
    return h('div', { className: cx('wb-hist-wrap') },
      h(EmptyState, { attrs: { 'data-wb-history-empty': 'true' }, title: t('workbench.history.empty') }))
  }
  const doneN = rows.filter((row) => row.stateRole === 'done').length
  const partialN = rows.filter((row) => row.stateRole === 'partial').length
  const failN = rows.length - doneN - partialN
  const priced = rows.filter((row) => row.costUsd !== null)
  const totalUsd = priced.reduce((sum, row) => sum + (row.costUsd ?? 0), 0)
  const segment = (role: string, value: number): React.ReactElement | null => value <= 0 ? null
    : h('span', { key: role, className: cx('wb-stats-seg-fill', 'wb-stats-seg-' + role), style: { flexGrow: String(value) } })
  const legend = (role: string, label: string, value: number): React.ReactElement =>
    h('span', { key: role, className: cx('wb-stats-key') },
      h('span', { className: cx('wb-stats-dot', 'wb-stats-dot-' + role), 'aria-hidden': 'true' }),
      h('span', { className: cx('wb-stats-key-label') }, label),
      h('span', { className: cx('wb-stats-key-value') }, String(value)))
  const groups = new Map<string, { label: string; rows: HistoryRowView[] }>()
  for (const row of rows) {
    const at = row.atMs ?? now
    const key = String(new Date(at).setHours(0, 0, 0, 0))
    const group = groups.get(key)
    if (group === undefined) groups.set(key, { label: historyDay(at, now, t), rows: [row] })
    else group.rows.push(row)
  }
  const rowNode = (item: HistoryRowView): React.ReactElement => h('li', { key: item.id },
    h(Row, {
      attrs: {
        'data-wb-history': item.id,
        'data-wb-tone': item.tone, 'aria-label': item.aria,
        onClick: (event?: { currentTarget?: HTMLElement }) => { open(item.id, event?.currentTarget ?? null) },
      },
    },
      h('span', { className: cx('wb-hist-main') },
        h('span', { className: cx('wb-hist-title') }, item.title),
        h('span', { className: cx('wb-hist-meta') },
          h('span', { className: cx('wb-hist-state'), 'data-role': item.stateRole },
            h('span', { className: cx('wb-hist-dot'), 'aria-hidden': 'true' }), item.stateText),
          item.meta === '' ? null : h('span', { className: cx('wb-hist-sep'), 'aria-hidden': 'true' }, '·'),
          item.meta === '' ? null : h('span', { className: cx('wb-hist-agent') }, item.meta))),
      h('span', { className: cx('wb-hist-side') },
        item.cost === '' ? null : h('span', { className: cx('wb-hist-cost') }, item.cost),
        h('span', { className: cx('wb-hist-chev'), 'aria-hidden': 'true' }, renderWorkbenchChevron(12)))))
  return h('div', { className: cx('wb-hist-wrap') },
    h(Card, { attrs: { className: cx('wb-hist-summary'), 'data-wb-history-summary': 'true' } },
      h('div', { className: cx('wb-hist-summary-head') },
        h('div', { className: cx('wb-hist-summary-copy') },
          h('div', { className: cx('wb-stats-eyebrow') }, t('queue.recentHeading')),
          h('div', { className: cx('wb-hist-summary-value') }, t('workbench.overview.historySummary', { n: rows.length }))),
        h('div', { className: cx('wb-hist-summary-cost') },
          h('span', { className: cx('wb-hist-summary-label') }, t('stats.metric.cost')),
          h('span', { className: cx('wb-hist-summary-total') }, priced.length === 0 ? '—' : '$' + totalUsd.toFixed(2)))),
      h('div', { className: cx('wb-stats-seg'), 'aria-hidden': 'true' },
        segment('done', doneN), segment('partial', partialN), segment('unfinished', failN)),
      h('div', { className: cx('wb-stats-legend') },
        legend('done', t('stats.legend.done'), doneN),
        legend('partial', t('stats.legend.partial'), partialN),
        legend('unfinished', t('stats.legend.unfinished'), failN))),
    ...Array.from(groups.entries()).map(([key, group]) => h('section', { className: cx('wb-hist-group'), key },
      h('h3', { className: cx('wb-hist-day') },
        h('span', { className: cx('wb-hist-day-label') }, group.label),
        h('span', { className: cx('wb-hist-day-count') }, String(group.rows.length))),
      h('ul', { className: cx('wb-hist') }, ...group.rows.map(rowNode)))),
    h('div', { className: cx('wb-hist-foot') },
      h('p', { className: cx('wb-ov-note') }, t('workbench.history.limit')),
      h('p', { className: cx('wb-ov-note') }, t('workbench.history.costNote')),
      h('button', { type: 'button', className: cx('wb-hist-all'), onClick: onTasks },
        t('workbench.history.all'), h('span', { className: cx('wb-hist-all-chev'), 'aria-hidden': 'true' }, '›'))))
}


type StatsBarCounts = { done: number; partial: number; unfinished: number; live: number }

/** The one stacked bar: done · partial · unfinished · live, each segment proportional to its count. */
export function renderStatsBar(counts: StatsBarCounts, large = false): React.ReactElement {
  const part = (n: number, kind: string): React.ReactElement | null => n > 0
    ? h('span', { className: cx('tq-stats-seg', 'tq-stats-seg-' + kind), style: { flexGrow: String(n) }, key: kind })
    : null
  return h('span', { className: cx('tq-stats-bar', large && 'tq-stats-bar-lg'), 'aria-hidden': 'true' },
    part(counts.done, 'done'), part(counts.partial, 'partial'), part(counts.unfinished, 'unfinished'), part(counts.live, 'live'))
}

/** A clean axis top: 1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8 or 10 × 10^n. */
export function statsNiceMax(n: number): number {
  if (!(n > 0)) return 1
  const base = Math.pow(10, Math.floor(Math.log10(n)))
  const x = n / base
  const step = x <= 1 ? 1 : x <= 1.25 ? 1.25 : x <= 1.5 ? 1.5 : x <= 2 ? 2 : x <= 2.5 ? 2.5
    : x <= 3 ? 3 : x <= 4 ? 4 : x <= 5 ? 5 : x <= 6 ? 6 : x <= 8 ? 8 : 10
  return step * base
}

/**
 * The daily chart: one stacked provider bar per day on a single left axis. Stacking makes the
 * bar's full height the day total by construction, so there is no separate total line and no
 * second axis. A 1px gap keeps the provider segments readable; the legend and the note carry
 * the unknown/lower-bound caveat without a "+".
 */
export function renderStatsSeries(series: StatsSeriesView, t: Translate): React.ReactElement {
  const W = 640
  const H = 220
  const L = 44
  const R = 14
  const T = 18
  const B = 34
  const plotW = W - L - R
  const plotH = H - T - B
  const max = statsNiceMax(series.maxTotal)
  const groupW = plotW / Math.max(1, series.days.length)
  const barW = Math.min(30, Math.max(14, groupW * 0.46))
  const center = (i: number): number => L + groupW * (i + 0.5)
  const grid = [0, 0.5, 1]
  const dayText = series.days.map((day) => day.label + ' ' + compactCount(day.total)).join('；')
  const unknownText = series.unknown > 0 ? '（' + t('stats.chart.unknown', { n: series.unknown }) + '）' : ''
  const aria = t('stats.chart.aria', { days: dayText, total: compactCount(series.total), unknown: unknownText })
  const gradientId = (agent: string): string => 'wb-chart-' + agent.replace(/[^a-zA-Z0-9_-]/g, '-')
  const bars: React.ReactElement[] = []
  for (const [at, day] of series.days.entries()) {
    let used = 0
    const x = L + groupW * at + (groupW - barW) / 2
    for (const provider of series.providers) {
      const value = day.tokens[provider.agent] ?? 0
      if (value <= 0) continue
      const height = (value / max) * plotH
      const unrecorded = day.unknowns[provider.agent] ?? 0
      const y = T + plotH - used - height
      const segH = Math.max(1, height - 1)
      bars.push(h('rect', {
        key: 'b-' + day.date + '-' + provider.agent, className: cx('tq-stats-chart-bar'),
        'data-tq-stats-bar': 'true', 'data-day': day.date, 'data-provider': provider.agent,
        'data-tokens': value, 'data-unknown': unrecorded > 0 ? 'true' : undefined,
        x, y, width: barW, height: segH, rx: 3,
        style: { fill: 'url(#' + gradientId(provider.agent) + ')' },
      }, h('title', null,
        provider.label + ' · ' + day.label + ' · ' + compactCount(value) + ' token'
        + (unrecorded > 0 ? ' · ' + t('stats.chart.unknownShort', { n: unrecorded }) : ''))))
      used += height
    }
  }
  const notes: React.ReactElement[] = []
  if (series.emptyDays > 0) notes.push(h('div', { key: 'zero', className: cx('wb-stats-chart-note') }, t('stats.chart.zero', { n: series.emptyDays })))
  const last = series.days.length - 1
  return h(Card, { attrs: { className: cx('wb-stats-chart-card'), 'data-tq-stats-chart': 'true' } },
    h('div', { className: cx('wb-stats-card-head') },
      h('div', { className: cx('wb-stats-card-copy') },
        h('h3', { className: cx('wb-stats-card-title') }, t('stats.chart.title')),
        h('p', { className: cx('wb-stats-card-sub') }, t('stats.chart.sub'))),
      h('span', { className: cx('wb-chip') }, compactCount(series.total) + ' ' + t('stats.metric.tokens'))),
    h('div', { className: cx('wb-stats-chart-wrap') },
      h('svg', {
        className: cx('wb-stats-chart-svg'), viewBox: '0 0 ' + W + ' ' + H,
        role: 'img', 'aria-label': aria,
      },
        h('defs', null, ...series.providers.map((provider) => h('linearGradient', {
          key: 'g-' + provider.agent, id: gradientId(provider.agent), x1: '0', y1: '0', x2: '0', y2: '1',
        },
          h('stop', { offset: '0', style: { stopColor: 'var(' + provider.colorVar + ')', stopOpacity: '1' } }),
          h('stop', { offset: '1', style: { stopColor: 'var(' + provider.colorVar + ')', stopOpacity: '.62' } })))),
        last >= 0 ? h('rect', {
          key: 'today', className: cx('wb-stats-chart-today'),
          x: L + groupW * last, y: T, width: groupW, height: plotH, rx: 6,
        }) : null,
        ...grid.map((frac) => h('line', {
          key: 'g-' + frac, className: cx('wb-stats-chart-grid'),
          x1: L, x2: W - R, y1: T + plotH - frac * plotH, y2: T + plotH - frac * plotH,
        })),
        ...grid.map((frac) => h('text', {
          key: 'l-' + frac, className: cx('wb-stats-chart-ytext'),
          x: L - 8, y: T + plotH - frac * plotH + 4, textAnchor: 'end',
        }, compactCount(max * frac))),
        ...bars)),
    h('div', {
      className: cx('wb-stats-chart-xaxis'),
      style: {
        paddingLeft: (L / W * 100) + '%', paddingRight: (R / W * 100) + '%',
        gridTemplateColumns: 'repeat(' + series.days.length + ', minmax(0, 1fr))',
      },
    }, ...series.days.map((day) => h('span', { key: 'x-' + day.date, className: cx('wb-stats-chart-xlabel') }, day.label))),
    h('div', { className: cx('wb-stats-chart-legend') },
      ...series.providers.map((provider) => h('span', {
        key: 'p-' + provider.agent, className: cx('wb-stats-chart-legend-item'),
      },
        h('span', {
          className: cx('wb-stats-chart-swatch'), 'aria-hidden': 'true',
          style: { background: 'var(' + provider.colorVar + ')' },
        }),
        h('span', { className: cx('wb-stats-chart-legend-label') }, provider.label),
        h('span', { className: cx('wb-stats-chart-legend-value') }, compactCount(provider.tokens))))),
    ...notes)
}

/**
 * The stats read: fired once when the panel opens, never on the queue's 15s poll. A late
 * answer after the panel closed is dropped (the request counter), the same shape as the
 * detail layer's reads. A host without the taskStats method has no card.
 */
