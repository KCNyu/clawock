/**
 * The Workbench's two sidebar contributions, both on the host's own seats:
 * the panellist icon (a decorative glyph — the sidebar owns the row's label)
 * and the `sidebar.panellist.trailing` text that states an active provider
 * alert after it. The plugin no longer rewrites the host button's label or
 * title from an effect; the trailing seat exists for exactly this count, its
 * text is part of the button's accessible name, and the collapsed rail places
 * it over the icon corner itself.
 */
import type * as React from 'react';
import type { BalancesInjected, WorkbenchIconProps } from './injection.ts';
/**
 * The panel icon: one glyph at the size the sidebar asks for. It is decorative;
 * the row's accessible name is the registered panel label.
 * @param props - the panellist's size/active share plus the trigger hand-off.
 * @returns the glyph inside the row's icon slot.
 */
export declare function WorkbenchIcon(props: WorkbenchIconProps): React.ReactElement;
/** The trailing alert text's injected face: the same cached balance channel as the page. */
export type WorkbenchTrailingInjected = BalancesInjected;
/**
 * The alert count at the end of the Workbench row: "· 3 alerts" in the
 * reader's locale, or nothing while every provider is readable. It polls at
 * the rail's badge cadence (no number is on screen), and the host makes its
 * text part of the row button's accessible name.
 * @param props - balances channel and the dictionary seat.
 * @returns the trailing text node, or null.
 */
export declare function WorkbenchTrailing(props: WorkbenchTrailingInjected & {
    wide: boolean;
    active: boolean;
    t: (key: string, params?: Record<string, unknown>) => string;
}): React.ReactElement | null;
