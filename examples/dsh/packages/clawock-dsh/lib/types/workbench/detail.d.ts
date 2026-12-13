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
import type * as React from 'react';
import { type Translate } from './base.ts';
import type { OpenFile } from './injection.ts';
import type { BalanceRow, SlotLane } from '../panel.ts';
import { _poolPosition } from '../panel.ts';
import type { DispatchTask, QueueActionResult, TaskQueueResult } from '../types.ts';
export type DetailTabKind = 'summary' | 'brief' | 'log' | 'timeline';
/** The allowance an agent burns, as the detail's allowance section reads it. */
export interface DetailSource {
    plan: string | null;
    row: BalanceRow | undefined;
    pool: ReturnType<typeof _poolPosition> | undefined;
    poolSize: number;
    lane: SlotLane | undefined;
    quotaUntilMs: number | null;
    quotaBy: string;
}
/** Props the page hands one task's detail. */
export interface TaskDetailProps {
    readonly task: DispatchTask;
    readonly live: boolean;
    readonly now: number;
    readonly t: Translate;
    /** The host half accepts queue writes and reports `ops.available`. */
    readonly writable: boolean;
    /** The write doors; each resolves with the ops entry's envelope. */
    readonly runAction?: (action: string, id: string, arg: string) => Promise<QueueActionResult>;
    /** The last queue answer, for `logDir` (the full-file exits) and the account rows. */
    readonly queue: TaskQueueResult | null;
    readonly openFile?: OpenFile;
    readonly windowsOf: (agent: string) => ReadonlyArray<{
        resetAtMs?: number | null;
    }> | undefined;
    readonly sourceOf: (agent: string) => DetailSource;
    /** A write succeeded: the page refreshes the queue and raises its toast. */
    readonly onChanged: (text: string) => void;
    /** The page's resident status line (a toast or the last action's answer). */
    readonly notice: {
        ok: boolean;
        text: string;
    } | null;
    readonly notify: (ok: boolean, text: string) => void;
    /** Phone focus view: the back control that returns to the list. Absent in the desktop column. */
    readonly onBack?: () => void;
    readonly titleRef?: React.Ref<HTMLElement>;
    /** The detail's active view, owned by the page so a remount keeps it. */
    readonly tab: DetailTabKind;
    readonly onTabChange: (tab: DetailTabKind) => void;
}
/**
 * One task's detail.
 * @param props - the task, its live/ended state, the injected write doors and locale seat.
 * @returns the detail pane with its view tabs.
 */
export declare function TaskDetail(props: TaskDetailProps): React.ReactElement;
