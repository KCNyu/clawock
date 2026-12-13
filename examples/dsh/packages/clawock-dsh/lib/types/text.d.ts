/**
 * The task chip's provider panel as conservative Markdown: the chat rendering of the same
 * panel.ts model the sidebar draws, for a chat reply (OpenClaw `/dispatch-list`).
 * It decides nothing — groups, rows, words and order all come from the model.
 * Only the drawing is its own: a role is a character where the chip has
 * a glyph, a window's used share is a bar of blocks where the chip has a
 * hairline, and nothing relies on colour or on a monospaced font (WeChat has
 * neither).
 */
import { type PanelModel, type RowView, type StateRole, type StatsView } from './panel.ts';
import type { Translate } from './copy.ts';
/** A role's glyph as one character, in the shape the chip draws (panel.ts STATE_ROLES). */
export declare const ROLE_MARK: Record<StateRole, string>;
/** A used share as a bar of blocks: ▓ used, ░ left. */
export declare function bar(fill: number | null): string;
/**
 * One row on one line, then a head's caption on the next.
 *
 * A list row (a task, an ended task, a round) LEADS with its state: a chat has no columns, so
 * the start of the line is the only place every row shares, and what a reader scans a list for
 * is the state (is anything stuck, did it fail). A head (a source, a section) leads with its
 * name, then its reading and state. `warn: false` leaves the low mark off a source's reading
 * when a window line below carries it (see panelText).
 */
export declare function rowText(view: RowView, t: Translate, opts?: {
    warn?: boolean;
}): string[];
/**
 * The message, top to bottom in the model's order. Three levels and no more:
 * the title (H1) with a one-line pulse blockquote right underneath; the four
 * sections (H2: active tasks when any, quotas, recently ended, patrol); inside
 * each section, a bold head/title line with flat list items underneath so every
 * fact keeps its own line across WeChat, Telegram and plain Markdown.
 *
 * A source's low mark sits on the window that is at its limit, not on the
 * headline reading; stale sources carry their stale badge on the headline so
 * an old reading cannot be misread as live. Consecutive zero-usage windows
 * without a reset stamp share one compact line (keeping every window label and
 * percentage); patrol uses the model's `runs` (collapsing >=3 identical
 * non-filing rounds into a single streak line) plus its `rhythm` summary.
 */
export declare function panelText(model: PanelModel, t: Translate): string;
/**
 * `/dispatch-stats`: a table by default (the WeChat channel passes tables through its
 * Markdown filter; `plain` is the bar fallback for a client that shows the pipes).
 * The title carries the total and live count; the table carries the ended-task rows.
 * No trailing prose: the only caveat is the column header's "API estimate", and the
 * chip's chart layer keeps the one-line "not subscription quota" note.
 */
export declare function statsText(view: StatsView, t: Translate, plain?: boolean): string;
