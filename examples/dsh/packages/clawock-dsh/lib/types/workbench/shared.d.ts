/**
 * Shared Workbench presentation: the glyphs, formatters, chips and small
 * building blocks every surface uses. Split out of the client entry so the
 * page composes named pieces instead of one 4,000-line module — the same shape
 * the host's Automation tasks page uses (one page module, per-surface modules,
 * one shared set of controls).
 */
import type * as React from 'react';
import { type Translate } from './base.ts';
import { type BrandMarkName } from '../brand-marks.ts';
import type { DispatchTask, QueueActionResult, TaskQueueResult } from '../types.ts';
import { type PanelSource, type ReceiptState, type SlotChip, type StateRole } from '../panel.ts';
/** One real brand mark, bound to the surrounding ink; no hand-drawn stand-in. */
export declare function renderBrandMark(name: BrandMarkName, size: number, data: Record<string, string>): React.ReactElement;
/** The agent's mark: dsh keeps the host's whale; named agents use their real logo. */
export declare function renderAgentGlyph(agent: string, size?: number): React.ReactElement;
export declare function renderNotifyIcons(task: DispatchTask, t: Translate, live: boolean): React.ReactElement | null;
export declare function renderReceipts(receipts: ReadonlyArray<{
    ch: string;
    state: ReceiptState;
}>, t: Translate): React.ReactElement | null;
export declare function renderRoleGlyph(role: StateRole): React.ReactElement;
/** THE chip: a row's one state, in its role (bed + glyph + word). */
export declare function renderChip(chip: SlotChip, opts?: {
    key?: string;
    slot?: string;
}): React.ReactElement;
export declare function foldChevron(): React.ReactElement;
/**
 * The chart's four roles, the same mapping as the stats card's completion bar: done is the
 * business blue, a partial/preempted round is warn amber, a failed round is error red, and
 * anything with no verdict is idle grey. The chip beside a row keeps its own role; the chart
 * is a summary and uses the chart scale, exactly as the stats bar does.
 */
export declare function chartRole(role: StateRole | null | undefined): 'done' | 'partial' | 'fail' | 'idle';
/**
 * The raw supervisor log's fold inside a task's detail. It is the only fold left on the panel:
 * a native <details> whose summary is a hairline capsule. The patrol history is one list and the
 * coverage is a page; neither is a fold. Opening is immediate; the content fades in.
 */
export declare function renderFold(kind: string, label: string, children: Array<React.ReactElement | null>): React.ReactElement;
/** The whale in the glyph ink: the DeepSeek balance row and dsh's own tasks (the agent it pays for). */
export declare function renderWhale(size: number, data: Record<string, string>): React.ReactElement;
/**
 * The provider identity layer for a row: 14px, the executor glyphs' ink.
 * DeepSeek is its whale (its queue is dsh's, whose glyph is the same whale);
 * a row with an agent wears the agent's glyph; the rest keep a letterform-free
 * outline — MiniMax a wave, anything else a plain ring.
 */
export declare function renderSourceGlyph(source: PanelSource): React.ReactElement;
export type DetailSection = 'status' | 'summary' | 'view' | 'run' | 'allowance' | 'time' | 'usage' | 'notify' | 'end' | 'raw';
export declare const DETAIL_SECTIONS: Record<'live' | 'ended', readonly DetailSection[]>;
export declare const DETAIL_FIELDS: Partial<Record<DetailSection, readonly string[]>>;
export declare const DETAIL_FOLDED: readonly DetailSection[];
export type ActionKind = 'view' | 'write' | 'danger';
export declare const DETAIL_ACTIONS: Record<string, {
    kind: ActionKind;
    home: string;
}>;
export declare function _cleanReport(text: string): string;
export declare function _richText(text: string, keyPrefix: string): React.ReactNode[];
/** The read-only pills' glyphs, in the executor glyphs' outline: a page (the brief), lines (the log). */
export declare function renderViewGlyph(key: string): React.ReactElement;
/**
 * The file-preview address of a path read through one session — dsh-util-workspace-path's
 * `sessionFileAddress` grammar (an absolute path keeps its leading `/`, hence `.../<id>//root/...`).
 * The preview claims only this scope: `file/absolute/...` answered "no registered tab type claims"
 * on the live host (2026-09-27), so a file opens in the conversation's own sidebar.
 */
export declare function _sessionFileAddress(sessionId: string, path: string): string;
/** A session-independent read of one absolute path. The live dsh `/api/file`
 * route answers 200 `text/markdown` for `.md` and `text/plain` for `.log`,
 * both WITHOUT a charset; Safari then decodes UTF-8 Chinese as windows-1252.
 * Callers therefore fetch the bytes and decode UTF-8 themselves. */
export declare function fileHref(path: string): string;
/** Read one full file as UTF-8 through dsh's session-free route. */
export declare function _readUtf8(path: string, fetchImpl?: typeof fetch): Promise<string>;
/** A control in the detail layer: its kind (DETAIL_ACTIONS) is its look; a confirmation arms it. */
export declare function actionPill(key: string, label: string, onClick: () => void, opts?: {
    disabled?: boolean;
    title?: string;
    said?: string;
    armed?: boolean;
    kind?: ActionKind;
    prominent?: boolean;
    variant?: 'primary' | 'secondary' | 'danger';
}): React.ReactElement;
/** One field on the detail's description list. */
export type DetailField = {
    key: string;
    label: string;
    value: React.ReactNode;
    sub?: string | null;
    control?: React.ReactElement[] | null;
    wide?: boolean;
    after?: React.ReactNode;
    mono?: boolean;
    voice?: 'warn' | 'bad';
};
/** One field on the row grid: label on the name's edge, value beside it, controls in the aside. */
export declare function renderField(field: DetailField): React.ReactElement;
/** A section: its caption and its fields as one list. */
export declare function renderSection(id: DetailSection, title: string | null, body: Array<React.ReactNode>): React.ReactElement | null;
export declare function renderFields(fields: Array<DetailField | null>): React.ReactElement | null;
/** What one action's answer says, in the reader's words (the ops entry's own message otherwise). */
export declare function _describeAction(result: QueueActionResult, t: Translate): string;
export declare function useMedia(query: string): boolean;
/** Local HH:MM for the header's patrol stamp and the recorded-at line. */
export declare function hhmmOf(ms: number | null): string;
/** The patrol's latest round end, else its progress stamp; null when neither is known. */
export declare function lastPatrolAt(result: TaskQueueResult | null): number | null;
export declare function renderWorkbenchGlyph(size?: number): React.ReactElement;
export declare function renderWorkbenchChevron(size?: number, className?: string): React.ReactElement;
/** The stuck group's warning glyph: the red text alone should not carry the alarm. */
export declare function renderWorkbenchAlert(size?: number): React.ReactElement;
