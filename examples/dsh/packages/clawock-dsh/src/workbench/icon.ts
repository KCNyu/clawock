/**
 * The Workbench's two sidebar contributions, both on the host's own seats:
 * the panellist icon (a decorative glyph — the sidebar owns the row's label)
 * and the `sidebar.panellist.trailing` text that states an active provider
 * alert after it. The plugin no longer rewrites the host button's label or
 * title from an effect; the trailing seat exists for exactly this count, its
 * text is part of the button's accessible name, and the collapsed rail places
 * it over the icon corner itself.
 */
import type * as React from 'react'
import { h } from './base.ts'
import { renderWorkbenchGlyph } from './shared.ts'
import { useProviderReadings } from './data.ts'
import type { BalancesInjected, WorkbenchIconProps } from './injection.ts'
import { providerAlerts } from '../panel.ts'

/**
 * The panel icon: one glyph at the size the sidebar asks for. It is decorative;
 * the row's accessible name is the registered panel label.
 * @param props - the panellist's size/active share plus the trigger hand-off.
 * @returns the glyph inside the row's icon slot.
 */
export function WorkbenchIcon(props: WorkbenchIconProps): React.ReactElement {
  return h('span', {
    className: 'wb-icon-glyph',
    'data-wb-icon': 'true',
    onClick: (event: { currentTarget: HTMLElement }) => {
      const button = event.currentTarget.closest('button')
      props.rememberTrigger(button instanceof HTMLElement ? button : null)
    },
  }, renderWorkbenchGlyph(props.size))
}

/** The trailing alert text's injected face: the same cached balance channel as the page. */
export type WorkbenchTrailingInjected = BalancesInjected

/**
 * The alert count at the end of the Workbench row: "· 3 alerts" in the
 * reader's locale, or nothing while every provider is readable. It polls at
 * the rail's badge cadence (no number is on screen), and the host makes its
 * text part of the row button's accessible name.
 * @param props - balances channel and the dictionary seat.
 * @returns the trailing text node, or null.
 */
export function WorkbenchTrailing(props: WorkbenchTrailingInjected & { wide: boolean; active: boolean; t: (key: string, params?: Record<string, unknown>) => string }): React.ReactElement | null {
  const balances = useProviderReadings(props, 'workbench-trailing', false)
  const alerts = providerAlerts(balances.rows)
  if (alerts.length === 0) return null
  const names = alerts.map((row) => row.label).join(', ')
  const count = alerts.length === 1 ? props.t('workbench.provider.alertCountOne') : props.t('workbench.provider.alertCount', { n: alerts.length })
  return h('span', {
    className: 'wb-trailing',
    'data-wb-trailing': 'true',
    title: props.t('workbench.provider.alertAria', { names }),
  }, '· ', count)
}
