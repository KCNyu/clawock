/**
 * The Workbench's data channels: cached-first reads with the host's poll
 * cadence, one channel per surface (queue, balances, frozen stats). They are
 * plain hooks owned by the page; no module-level cache and no store for
 * business data, so a plugin reload cannot leave a stale reader behind.
 */
import type { Translate } from './base.ts';
import type { BalancesResult, TaskQueueResult, TaskStats } from '../types.ts';
import type { BalancesInjected, TaskQueueInjected } from './injection.ts';
/** How often the rail's badge is checked while no reading is on screen (see `useProviderBalances`). */
export declare const BALANCE_BADGE_MS: number;
/** The poll interval for a surface: the host's cadence while its numbers are read, the badge's otherwise. */
export declare function _balanceCadence(reading: boolean, refreshMs: number | undefined): number;
/**
 * The balance channel every surface shares: cached-first state, the mount
 * fetch, the refreshMs poll, the #870 refresh flash and the pinned headline.
 * Lifted out of the header chip verbatim so the sidebar button and the
 * global panel keep exactly its behaviour. `pollKey` re-arms the fetch the
 * way the chip's `sessionId` dependency did; root-scoped surfaces pass a
 * constant. A registration that supplies `subscribeBalances` also hears
 * answers fetched by its sibling surface (the panel's manual refresh updates
 * the foot button at once).
 *
 * `reading` is whether a number is on screen for someone to read. A surface
 * that prints the readings (the folded lines, the open panel, the header chip)
 * keeps them current at the host's cadence. The 56px rail prints none — one
 * glyph and a threshold badge — so it only keeps the badge honest, at
 * `BALANCE_BADGE_MS`: on a phone the rail is on screen for as long as the page
 * is, and polling it every minute read all four providers 480 times in eight
 * hours nobody opened the panel (measured, 2026-10-11). Becoming read (the
 * panel opens, the sidebar widens) reads at once, so what is looked at is the
 * host's current answer rather than the badge's last one.
 */
export declare function useBalanceData(props: BalancesInjected & {
    t: Translate;
}, pollKey: string, reading: boolean): {
    data: {
        result: BalancesResult | null;
        loading: boolean;
        error: string | null;
    };
    flash: "ok" | "same" | null;
    refresh: () => void;
};
/** The read side every allowance surface shares: cached-first rows, poll, manual refresh. */
export declare function useProviderReadings(props: BalancesInjected & {
    t: Translate;
}, pollKey: string, reading?: boolean): {
    data: {
        result: BalancesResult | null;
        loading: boolean;
        error: string | null;
    };
    flash: "ok" | "same" | null;
    refresh: () => void;
    rows: import("../panel.ts").BalanceRow[];
};
export declare function useTaskQueue(props: TaskQueueInjected & {
    t: Translate;
}): {
    data: {
        result: TaskQueueResult | null;
        loading: boolean;
        error: string | null;
    };
    refresh: () => void;
};
/** The chip's stats window: last seven local days, today included (task_queue_ops.py summary). */
export declare const STATS_DAYS = 7;
/**
 * The stats read: fired once when the panel opens, never on the queue's 15s poll.
 * A late answer after the panel closed is dropped (the request counter); a host
 * without the taskStats method has no card.
 */
export declare function useTaskStats(props: TaskQueueInjected & {
    t: Translate;
}, open: boolean): {
    data: TaskStats | null;
    loading: boolean;
    error: string | null;
    refresh: () => void;
};
