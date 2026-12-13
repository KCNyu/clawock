/**
 * The faces the Workbench registrations receive from the plugin entry.
 *
 * They live beside the components instead of in the 4,000-line entry so a
 * surface imports the one seam it needs: data hooks (queue, balances, stats),
 * the two write doors (queue ops and workbench presets), and the host's file
 * preview. Everything optional stays optional, matching a host half that may
 * predate the method.
 */
import type { Translate } from './base.ts';
import type { BalancesResult, QueueActionResult, TaskQueueResult, TaskStats } from '../types.ts';
/** What the balance registrations' `inject` factory hands the component. */
export interface BalancesInjected {
    /** The last multi-provider answer this registration fetched, or null cold. */
    cachedBalances: () => BalancesResult | null;
    /** Fetch all providers; `force` bypasses the host TTLs (the manual refresh). */
    fetchBalances: (force: boolean) => Promise<BalancesResult>;
    /** Hear answers fetched by a sibling surface; returns the unsubscribe. */
    subscribeBalances?: (listener: (result: BalancesResult) => void) => () => void;
}
/** What the task registrations' `inject` factory hands the component. */
export interface TaskQueueInjected {
    /** The last answer this registration fetched, or null cold. */
    cachedTaskQueue: () => TaskQueueResult | null;
    /** Read the queue; `force` bypasses the short host cache (the manual refresh). */
    fetchTaskQueue: (force: boolean) => Promise<TaskQueueResult>;
    /**
     * Frozen task/token totals, read only when the panel opens. Optional: a host
     * half older than the `taskStats` method has no stats card.
     */
    fetchTaskStats?: (query: {
        days: number | null;
        since: string | null;
        patrol: boolean;
    }) => Promise<TaskStats>;
    /**
     * One write (or on-demand read) through the host's versioned ops entry.
     * Optional: without it the panel is read-only.
     */
    runQueueAction?: (action: string, id: string, arg: string) => Promise<QueueActionResult>;
}
/** Open a brief/log in dsh's own preview; absent on a host without the sidebar service. */
export type OpenFile = (path: string) => {
    ok: true;
} | {
    ok: false;
    reason: 'no-session' | 'no-service' | 'error';
    message?: string;
};
/** Everything the page's registration injects. */
export type WorkbenchInjected = TaskQueueInjected & BalancesInjected & {
    /** Return to the conversation and put focus back on the control that opened the page. */
    closeWorkbench: () => void;
    /** Open a brief/log in dsh's own preview. */
    openFile?: OpenFile;
    /** The page's write door for the continue/modify/stop presets (`workbenchAction` on the host half). */
    runWorkbenchAction?: (action: string, id: string) => Promise<QueueActionResult>;
};
export type WorkbenchProps = WorkbenchInjected & {
    t: Translate;
};
/** The panellist icon's injected share, plus the trigger remembered for focus return. */
export type WorkbenchIconInjected = TaskQueueInjected & BalancesInjected & {
    rememberTrigger: (element: HTMLElement | null) => void;
};
export type WorkbenchIconProps = WorkbenchIconInjected & {
    size: number;
    active: boolean;
    t: Translate;
};
