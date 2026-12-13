/**
 * The Providers segment: one row per subscription or paid account, on the same
 * row grammar as the task list. A row states the provider, its readable
 * balance/quota, the reset that matters, and a 3px share bar; the pin control
 * orders the reader's own first row. No card, no second table.
 */
import type * as React from 'react'
import { cx, h, type Translate } from './base.ts'
import { EmptyState } from './primitives.ts'
import { renderSourceGlyph } from './shared.ts'
import type { BalanceRow, ProviderRowView } from '../panel.ts'

/** One provider row. */
function ProviderRow(props: {
  row: ProviderRowView
  t: Translate
  detailRow: BalanceRow | undefined
  pinned: boolean
  onPin: () => void
}): React.ReactElement {
  const { row, t, detailRow, pinned } = props
  const snapshot = detailRow?.result.snapshot ?? null
  const money = snapshot?.unit === 'money'
  const free = row.state === 'free'
  const unknown = row.state === 'unknown'
  const state = row.state
  const left = free ? t('workbench.provider.noWindow')
    : unknown ? t('workbench.provider.state.unknown')
      : money ? '' : row.reset === null ? '—'
        : t('workbench.provider.to', { time: [row.reset.date, row.reset.detail].filter((part) => part !== '').join(' ') })
  const credit = money && Number(snapshot?.grantedBalance) > 0
    ? t('workbench.provider.credit', { amount: (snapshot?.currency === 'CNY' ? '¥' : '$') + snapshot?.grantedBalance })
    : null
  const right = money && !free && !unknown
    ? [t('workbench.provider.balance', { amount: row.primary }), credit].filter((part): part is string => part !== null).join(' · ')
    : null
  return h('div', {
    className: cx('provider', 'provider-' + state), role: 'listitem',
    'data-wb-provider': row.key, 'data-wb-provider-signal': row.signal, 'data-wb-provider-state': state,
    'data-wb-tone': row.tone, 'aria-label': row.aria, title: row.title === '' ? undefined : row.title,
  },
    h('div', { className: cx('providerMain') },
      h('span', { className: cx('providerGlyph'), 'data-pp-provider': row.provider ?? row.agent ?? '', 'aria-hidden': 'true' }, renderSourceGlyph(row.source)),
      h('span', { className: cx('providerName') }, row.label),
      h('span', { className: cx('providerMetrics') },
        row.primary === '' ? null : h('span', { className: cx('providerPrimary'), 'data-wb-tone': row.primaryTone }, row.primary),
        row.secondary === null ? null : h('span', { className: cx('providerSecondary'), 'data-wb-tone': row.secondaryTone }, row.secondary)),
      h('button', {
        type: 'button', className: cx('providerPin', pinned && 'providerPinOn'),
        'data-wb-provider-pin': row.key, 'aria-pressed': pinned,
        'aria-label': t(pinned ? 'workbench.provider.unpin' : 'workbench.provider.pin', { name: row.label }),
        title: t(pinned ? 'workbench.provider.unpin' : 'workbench.provider.pin', { name: row.label }),
        onClick: () => { props.onPin() },
      }, h('span', { 'aria-hidden': 'true' }, pinned ? '★' : '☆'))),
    h('div', { className: cx('providerMeta') },
      h('span', { className: cx('providerLeft') },
        state === 'stale' && row.chip !== null ? h('span', { className: cx('providerStale') }, row.chip.text) : null,
        left),
      right === null ? null : h('span', { className: cx('providerRight') }, right)),
    row.bar === null ? null : h('div', { className: cx('providerTrack'), 'data-wb-provider-bar': row.bar.state, 'aria-hidden': 'true' },
      h('span', {
        className: cx('providerFill'), 'data-wb-provider-fill': String(row.bar.pct), 'data-role': row.bar.state,
        style: { width: row.bar.pct + '%' },
      })))
}

/** The Providers page: rows, or the one empty/error state that explains itself. */
export function ProvidersView(props: {
  rows: ProviderRowView[]
  t: Translate
  now: number
  detailOf: (provider: string) => BalanceRow | undefined
  loading: boolean
  error: string | null
  pinned: string | null
  onPin: (key: string) => void
}): React.ReactElement {
  const { rows, t } = props
  if (rows.length === 0) {
    const failed = props.error !== null && !props.loading
    return failed
      ? h(EmptyState, {
        attrs: { className: cx('providersEmpty'), 'data-wb-providers-empty': 'true' },
        title: t('workbench.provider.readFailed', { message: props.error ?? '' }),
      })
      : h('div', { className: cx('providersEmpty'), 'data-wb-providers-loading': 'true', role: 'status' },
        h('p', { className: cx('note') }, props.loading ? t('balance.loading') : t('workbench.provider.empty')),
        h('p', { className: cx('note') }, t('workbench.provider.emptyHint')))
  }
  return h('div', {
    className: cx('providers'), role: 'list', 'aria-label': t('workbench.tab.providers'), 'data-wb-providers': 'true',
  },
    props.error !== null && !props.loading
      ? h('div', { className: cx('providersError'), role: 'status', 'data-wb-providers-error': 'true' },
        t('workbench.provider.readFailed', { message: props.error }))
      : null,
    ...rows.map((row) => h(ProviderRow, {
      key: row.key, row, t,
      detailRow: row.provider === null ? undefined : props.detailOf(row.provider),
      pinned: row.key === props.pinned,
      onPin: () => { props.onPin(row.key) },
    })))
}
