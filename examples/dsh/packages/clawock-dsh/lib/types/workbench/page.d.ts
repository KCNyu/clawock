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
import type * as React from 'react';
import type { WorkbenchProps } from './injection.ts';
/**
 * Render the Workbench.
 * @param props - injected data channels, write door, file preview and locale seat.
 * @returns the page.
 */
export declare function WorkbenchPage(props: WorkbenchProps): React.ReactElement;
