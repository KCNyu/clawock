/**
 * The task chip's provider panel as data: every row it shows (a provider's
 * allowance, a live task, an ended one, a patrol round), its words, its state
 * role and its place — without React or the DOM. client.ts draws these rows in
 * dsh's sidebar; text.ts prints the same rows for a chat (OpenClaw's
 * `/dispatch-list`). One view model, two renderers: the chat reply cannot say
 * something the chip does not, or say it in other words.
 *
 * The parts a renderer draws for itself are named, not built here: a row's lead
 * glyph (`RowLead`), the fallback mark and the delivery receipts (`Fact`).
 */
import { type ProviderJoin } from './providers.ts';
import { type UsedLevel } from './levels.ts';
import { type Translate } from './copy.ts';
import type { AgentQueue, BalanceResult, BalancesResult, DispatchTask, PatrolRound, TaskQueueResult, TaskStats } from './types.ts';
/** The four visual states one provider's reading can take. */
export type BalanceTone = 'ok' | 'low' | 'stale' | 'none';
export { _usedLevel, type UsedLevel } from './levels.ts';
/** One quota window as a surface prints it: label, used percent, reset stamp. */
export type QuotaWindowView = {
    label: string;
    percent: number;
    reset: string;
};
/**
 * The sign of a printed number: U+2212, outside the currency symbol. The
 * dashboard's `fmtMoney` set the rule (#2672); the chip printed `$-12.34` and
 * the rate formatter an ASCII hyphen until #2957.
 */
export declare const MINUS = "\u2212";
/**
 * Display projection of ONE provider's answer (test seam, like _displayEntry):
 * the chip and panel render only these fields, so the view never keeps
 * a second copy of the tone rules — the host already decided status and low.
 * The title is the whole hover story: split, quota windows, and — when the
 * refresh failed — the reason and the time of the reading still shown
 * (`staleNote`). Quota rows ('pct' unit) read as USED percent (kcn: 「已使用」
 * 比「剩余」直观), not money, and carry the second window ('周'/'本周') as a
 * muted pill suffix — both limits visible at the header without opening the
 * panel. An exhausted window gets no caption at all (kcn 反馈: 文案只会重复):
 * the reading itself says 100% and `reset` carries when it frees up.
 */
export declare function _rowDisplay(result: BalanceResult | null, t: Translate, now?: number, relativeAge?: boolean): {
    tone: BalanceTone;
    value: string;
    sub: string | null;
    reset: string | null;
    level: UsedLevel | null;
    windows: QuotaWindowView[];
    windowsText: string;
    resets: string[];
    title: string;
};
/**
 * Strip host filesystem paths wrapped in parentheses from user-facing balance
 * errors (e.g. `(/root/.claude/.credentials.json)`) so neither chat replies nor
 * browser tooltips leak machine paths while keeping the actual cause intact.
 */
export declare function cleanBalanceMessage(message: string): string;
/**
 * The one line a panel row says out loud when something is wrong — stale
 * reason, unconfigured key, insufficient money balance. A healthy number
 * earns no caption at all; null means silence. An exhausted quota window
 * is silence too (kcn 反馈): its 100% bar and reset stamp in the per-window
 * rows are the message; a caption would only replace them.
 */
export declare function _balanceNote(result: BalanceResult | null, t: Translate, now?: number, relativeAge?: boolean): string | null;
/** One provider row as the chip, the foot button and the panel render it. */
export type BalanceRow = BalancesResult['providers'][number] & {
    view: ReturnType<typeof _rowDisplay>;
    note: string | null;
};
/** A live task queued for something another task of its agent holds (the backlog patrol yields to). */
export declare const queuedFor: (task: DispatchTask) => boolean;
/**
 * Which run slot a live task holds: `SLOT=<agent>-<n>` (slots are per agent).
 * Anything else is shown verbatim under the task's own agent. (The shared
 * `slot-1..2` of the runners from before 2026-09-25, a bare number, had a
 * bucket of its own until 2026-09-27, when none was left.)
 */
export declare function _slotOf(task: DispatchTask): {
    agent: string;
    slot: string;
} | null;
export type SlotLane = {
    agent: string;
    used: number;
    max: number | null;
    tone: BalanceTone;
};
/**
 * Each agent's run slots, in the panel's order (providers.ts), limits.env's
 * agents and any agent seen holding one that limits.env does not name. A full lane with a task of that agent queued
 * is amber: that is the queue's reason at a glance. A host older than
 * slotLimits sends none: the lanes then come from the held slots alone,
 * without a maximum.
 */
export declare function _slotLanes(result: TaskQueueResult): SlotLane[];
export declare function laneText(t: Translate, lane: SlotLane): string;
export declare function durationOf(t: Translate, ms: number): string;
export declare function agoOf(t: Translate, ms: number): string;
/**
 * One live task's status phrase and its tone. One colour, one meaning:
 * 'ok' (the host's business blue) = holding its agent's lock and running,
 * 'stale' (the host's warn) = waiting for something (the lock, a slot,
 * memory, a quota reset, a retry or a scheduled resume), 'none' = neither yet (starting).
 */
export declare function _taskStatus(task: DispatchTask, t: Translate, now?: number, windows?: ReadonlyArray<{
    resetAtMs?: number | null;
}>): {
    tone: BalanceTone;
    text: string;
};
/** Keep the runner's execution verdict and the model's report in separate, named slots. */
export declare function executionText(state: string, t: Translate): string;
export declare function reportText(outcome: string, t: Translate, executionState?: string): string;
/**
 * An ended task's tone. Done is not blue (blue means running now) and not a
 * dot at all: ended rows speak in words. Not-done amber, failed red.
 */
export declare function endedTone(task: DispatchTask): BalanceTone;
export declare function patrolPhraseOf(result: TaskQueueResult, t: Translate, now: number): string;
/** The ops entry answered, and its installed copy is the repository's. '' when fine, else why not. */
export declare function opsProblem(result: TaskQueueResult, t: Translate): string;
/**
 * The chip's headline, the host badge's two parts: the label, and a count
 * (running · queued) at the trailing edge. No n/max: slots are per agent, so a
 * free slot of one agent is no room for another's task — the per-agent lanes
 * are in the title and on each group of the panel. The glyph badge carries
 * the one tone that matters most: red when the read failed, amber when a task
 * waits, blue when something runs.
 */
export declare function _queueHeadline(result: TaskQueueResult, t: Translate, now?: number): {
    tone: BalanceTone;
    value: string;
    sub: string;
    busy: boolean;
    title: string;
};
/** Executor names as their makers write them. */
export declare const AGENT_LABELS: Record<string, string>;
export declare const _agentLabel: (agent: string) => string;
/**
 * The model layer, read off the model id itself (never a hand-kept model
 * list), as its maker names it in full: `claude-opus-5-5` → Claude Opus 5.5 ·
 * `claude-haiku-4-5-20251001` → Claude Haiku 4.5 · `gpt-6-sol` → GPT-6 Sol ·
 * `opencode/nemotron-3-ultra-free` → Nemotron 3 Ultra. No letter tile in
 * front (kcn, 2026-09-27: the two-letter stand-in was noise); the room goes
 * to the whole name.
 */
export declare function _modelView(id: string): {
    label: string;
    family: string;
};
/** "Opus 5.5 · high", with the model the task will run on while it waits and the one it ran on after. */
export declare function modelLine(task: DispatchTask, _live: boolean): {
    model: string;
    effort: string;
    fallback: boolean;
};
/**
 * The notification layer: one receipt mark per channel the task asked for,
 * the channel's glyph followed by what its receipt says. Delivered = the
 * runner's NOTIFIED list (`openclaw message send` returned success for that
 * leg), failed = NOTIFY_FAILED, unknown = the task asked for the channel but
 * result.env holds no receipt for it (a runner older than the receipts, or a
 * leg that never ran). Colour is only the paint: the mark's glyph (✓ ✕ ?)
 * and its words say the same thing, and a mark is green only because a
 * receipt says so — never inferred from the task's own state.
 */
export type ReceiptState = 'sent' | 'failed' | 'unknown' | 'planned';
export declare function _notifyState(task: DispatchTask, ch: string, live: boolean): ReceiptState;
export declare function notifyChannels(task: DispatchTask): string[];
/**
 * A state's ROLE (2026-09-28 redesign, kcn: 「都是灰色 chip 没有区分度」). A role
 * is a colour AND a bed AND a glyph AND its word, so it survives a dark
 * theme and a greyscale screen: fill vs outline vs dashed edge, and a shape
 * per role. The colours are the host's role tokens (styles.module.css
 * `--tq-run|wait|bad` and the panel's text roles), nothing plugin-picked.
 *
 *   run       blue, filled bed, solid dot      holds its slot and runs
 *   queue     blue, outlined, ring             in line for its agent's lock or a slot
 *   sleep     amber, filled bed, moon          asleep until a quota window resets
 *   wait      amber, outlined, hourglass       any other wait (memory, retry, starting)
 *   done      neutral bed, check               ended, and the model reported done
 *   partial   amber, filled bed, half disc     ended but the work is not done (partial, blocked, no quota)
 *   fail      red, filled bed, cross           execution failed or timed out
 *   off       neutral, outlined, bar           cancelled / not running (patrol between rounds)
 *   unknown   neutral, dashed, question mark   nothing recorded to judge by
 *   fallback  amber, outlined, return arrow    ran on a fallback model (a mark on the model line)
 *
 * Done is deliberately NOT green: it rests on the model's own report. The one
 * green on a row is a delivery receipt (renderNotifyIcons).
 */
export type StateRole = 'run' | 'queue' | 'sleep' | 'wait' | 'done' | 'partial' | 'fail' | 'off' | 'unknown' | 'fallback';
export type GlyphPart = {
    d: string;
    paint: 'fill' | 'stroke';
};
export declare const STATE_ROLES: Record<StateRole, {
    bed: 'fill' | 'edge' | 'dashed';
    glyph: readonly GlyphPart[];
}>;
export type SlotChip = {
    text: string;
    role: StateRole;
    title?: string;
};
/** A BalanceTone (the dots, the rail badge) as the role it means. */
export declare const TONE_ROLE: Record<BalanceTone, StateRole>;
/**
 * An ended task's (or round's) ONE state: the runner's verdict and the
 * model's report folded into the role that most needs the reader. Both axes
 * stay readable: the chip's title says both, the detail layer shows both.
 */
export declare function _endedState(state: string, outcome: string, t: Translate): SlotChip;
/**
 * THE row grid (2026-09-28 redesign, kcn: 「很多地方都没有对齐显示导致 chip 过多显示杂乱」).
 * Every line of the open panel — a source's head, a section head, a live
 * task, an ended task, a patrol round — sits on the same five tracks
 * (styles.module.css `--tq-grid`), and every fact has ONE fixed cell:
 *
 *            lead   when       took       rest        aside
 *   line 1   glyph  name ─────────────────────────   state chip | value
 *   line 2          model (+ fallback mark) ───────   receipts | tries
 *   line 3          when       took                    cost
 *
 * `when`, `took` and `aside` are fixed widths, so a time, a duration, a cost,
 * a state are on one vertical line in every row that has them; a row without
 * a fact leaves its cell empty, never shifts the next one in. A head
 * (source/section) has a caption line in line 2 instead of facts.
 *
 * RESIDENT_CHIPS: a row carries at most ONE chip, its state. Everything else
 * is words in a fixed cell or a mark (receipts, fallback). What has no cell
 * here is not squeezed in, wrapped or ellipsised: it lives in the detail layer
 * one tap away (the report axis on its own, attempts' budget, the first queue
 * wait, the patrol tag, the session). ROW_KINDS says which facts each kind
 * shows; FACT_CELL where each one sits; the spec checks every rendered row
 * against both, and that no row has a second chip.
 */
export declare const FACT_ORDER: readonly ['model', 'filed', 'tries', 'receipt', 'when', 'took', 'cost'];
export type FactSlot = typeof FACT_ORDER[number];
export type RowKind = 'source' | 'head' | 'task' | 'ended' | 'round';
export declare const RESIDENT_CHIPS = 1;
/** Each fact's one cell: its line and its track (styles.module.css places `[data-tq-fact=…]` accordingly). */
export declare const FACT_CELL: Record<FactSlot, {
    line: 2 | 3;
    track: 'main' | 'full' | 'when' | 'took' | 'aside';
}>;
export declare const ROW_KINDS: Record<RowKind, {
    lead: boolean;
    value: boolean;
    facts: readonly FactSlot[];
}>;
/** A fact: its words, what a reader hears (the words with their unit), and a voice when it is a warning. */
export type Fact = {
    text: string;
    said?: string;
    title?: string;
    voice?: 'warn' | 'quiet';
    /** Filing evidence: words/links, not additional state chips. Same text in chat. */
    parts?: Array<{
        text: string;
        severity?: string;
        href?: string;
    }>;
    /** A mark after the words: the fallback model's return arrow (a role glyph, drawn by the renderer). */
    mark?: {
        role: StateRole;
        text: string;
        title: string;
    } | null;
    /** Delivery receipts, one per channel, in place of words (the renderer draws each channel's glyph). */
    receipts?: Array<{
        ch: string;
        state: ReceiptState;
    }> | null;
};
/** What the lead track shows: an executor, a section, or a source's own glyph. Drawn by the renderer. */
export type RowLead = {
    agent: string;
    size?: number;
} | {
    section: 'recent' | 'patrol';
} | {
    source: PanelSource;
};
export type RowView = {
    kind: RowKind;
    key: string;
    lead?: RowLead | null;
    name: string;
    value?: {
        text: string;
        tone: BalanceTone;
        level: UsedLevel | null;
        unit?: string;
        /** The folded line's shorter measure word: money says balance; quota relies on the window label. */
        foldedUnit?: string;
        /** Every readable window, in the snapshot's order; the folded line prints them all. */
        windows?: QuotaWindowView[];
        /** The same windows on one line (`5h 48% · 周 96%`), localized. */
        windowsText?: string;
        /** Each window's reset stamp, in the same order (only the folded line prints them). */
        resets?: string[];
        /** The refresh failed; the folded line says so next to the reading. */
        stale?: boolean;
    } | null;
    /** True for the sidebar's folded line (not the panel's head); it prints all windows and their resets. */
    folded?: boolean;
    state: SlotChip | null;
    facts: Partial<Record<FactSlot, Fact | null>>;
    /** A head's line 2: what the source is (plan · slots · pool) or what a section is doing. Words, never chips. */
    caption?: Array<{
        text: string;
        voice?: 'warn';
        title?: string;
    }>;
    /** Opens the detail layer; a row without one is not a button. */
    open?: () => void;
    attrs?: Record<string, string | undefined>;
};
/** A clock for a fixed cell: "19:40" today, "10/4 19:40" another day. */
export declare function clockOf(ms: number, now: number): string;
/**
 * A live task's state chip: the short word (the group head already names the
 * agent), its role, and the whole phrase (_taskStatus: which lock, the wake
 * and the window it waits for) as the chip's title. A wake time is the 'when'
 * cell, where an ended task keeps when it ended.
 */
export declare function _taskState(task: DispatchTask, t: Translate, now?: number, windows?: ReadonlyArray<{
    resetAtMs?: number | null;
}>): {
    chip: SlotChip;
    when: Fact | null;
};
/** The model cell: the full model name and effort, and the fallback mark when it ran on another model. */
export declare function modelFact(task: DispatchTask, live: boolean, t: Translate): Fact | null;
/** The cost cell: the API-price estimate, 'free', or '—' when the model has no price row (title says which). */
export declare function costFact(task: DispatchTask, t: Translate, live: boolean): Fact | null;
/** A live task as a row: state chip; model, tries; when it wakes, how long, cost so far. */
export declare function taskRow(task: DispatchTask, t: Translate, now: number, open: (id: string) => void, windows?: ReadonlyArray<{
    resetAtMs?: number | null;
}>): RowView;
/** An ended task as a row: its one verdict; model and receipts; when, how long, what it cost. */
export declare function endedRow(task: DispatchTask, t: Translate, now: number, open: (id: string) => void): RowView;
/**
 * What a round routed through the filing gate, from the third `/` field patrol.sh writes
 * (`P1#2240 P2#2241 +2 digest +1 comment`, 2026-10-01): each issue with its severity, how many
 * findings went to the digest, how many were added to an issue on the same root cause. A P0 is
 * said as a warning. Null when the round filed nothing (or ran before the field existed).
 */
export declare function roundFiled(filed: string, t: Translate): Fact | null;
/** A finished patrol round as a row (rounds.tsv: `[preempted:|yielded:]STATE[/OUTCOME[/FILED]]`). */
export declare function roundRow(round: PatrolRound, t: Translate, now: number): RowView;
/** A task the queue may reorder: waiting for the lock, current runner, not patrol, not protected. */
export declare const reorderable: (task: DispatchTask) => boolean;
/** Live tasks of one agent in the order they hold / will take its lock. */
export declare function groupOrder(tasks: DispatchTask[], queue: AgentQueue | undefined): DispatchTask[];
/** One line of the fused cell: a provider, an agent, or both joined (see providers.ts). */
export type PanelSource = {
    /** Stable key: the provider id, else the agent id. */
    key: string;
    label: string;
    join: ProviderJoin | null;
    provider: BalancesResult['providers'][number] | null;
    agent: string | null;
};
/**
 * The panel's sources in providers.ts's order (sourceRank: the paid,
 * exclusive allowances first, the free pool last, anything without a row
 * among the paid ones). A joined row with a dispatch agent renders with its
 * queue; an agent the queue reports that no row names gets a line of its own;
 * a provider without an agent renders when the balance answer has it. Agent
 * rows need a dispatcher (C3 ②: without one only providers render); a
 * provider row needs its provider.
 */
export declare function _panelSources(providers: BalancesResult['providers'], queue: TaskQueueResult | null): PanelSource[];
/** Where the free pool is: the model the latest opencode task used, and the next one in file order. */
export declare function _poolPosition(result: TaskQueueResult | null): {
    current: string;
    next: string;
    fromOrder: boolean;
} | null;
/**
 * A queue's state chip, the same on the folded line and on its group's head:
 * the ONE state that most needs the reader, with its count — asleep on quota,
 * then queued behind the lock or a slot, then another wait, then running. A
 * wait outranks running because a queue implies its holder runs. Idle is no
 * chip at all. `text` is every count (the line's aria-label and title).
 */
export declare function _queueState(t: Translate, tasks: DispatchTask[]): {
    text: string;
    chip: SlotChip | null;
};
/**
 * A source's value column: the allowance headline (used % of the first
 * window, or the balance) and its tone; for the free pool, "free" — where
 * the rotation stands is a fact of its group. `reset` (the headline window's,
 * resetStampOf) is read out in the line's label; the clocks themselves are
 * drawn once, on the group's window bars.
 */
export declare function sourceReading(source: PanelSource, row: BalanceRow | undefined, queue: TaskQueueResult | null, t: Translate): {
    value: string;
    reset: string | null;
    tone: BalanceTone;
    level: UsedLevel | null;
    windows: QuotaWindowView[];
    windowsText: string;
    resets: string[];
    title: string;
};
/** The patrol phase's role: running blue, giving way amber (a wait), between rounds off, stopped red. */
export declare const PATROL_ROLE: Record<string, StateRole>;
/** rounds.tsv's local "YYYY-MM-DD HH:MM:SS" as epoch ms, null when it is not one. */
export declare function localStampMs(stamp: string): number | null;
/**
 * Why the supervisor gives way, read off its journal line. The patterns are
 * the reasons the supervisor can actually write — `others_need_slot` and
 * `round_blocks_someone` in ops/host/patrol.sh, `memory_pressure_reason` in
 * ops/host/agent-dispatch/resource-pressure.sh — and the spec instantiates
 * every one of those templates from the files themselves (#2071):
 *   manual = a manual task waits for the lock or a slot the patrol would use
 *            (the id is that task, shown so the reader knows whom it waits for);
 *   slot   = the patrol's own admission: its agent's run slots are all taken;
 *   memory = admission deferred on memory headroom, pressure or telemetry.
 * `asking <round> to wrap up …: <demand>` is the grace before a preemption.
 */
export declare function _patrolReason(detail: string): {
    kind: 'manual' | 'slot' | 'memory' | 'memoryUnread' | 'other';
    task: string;
    wrapUp: boolean;
};
/** The supervisor's live status as the patrol head's caption: when the next round is, what it runs now, or why it gives way. */
export declare function patrolCaption(result: TaskQueueResult, t: Translate, now: number): NonNullable<RowView['caption']>;
/** The cost cell: an API-price estimate, 'free', or '—' when the model is unpriced; null when nothing was recorded. */
export declare function _costOf(task: DispatchTask): {
    short: string;
    kind: 'usd' | 'free' | 'unpriced';
} | null;
/**
 * A source as a row: the sidebar's folded line and its group's head in the
 * panel are this one view (the same glyph, name and value in the same
 * columns), so the line a reader taps is the line the panel opens on. The
 * folded line adds the queue's one state chip (its tasks are not on screen);
 * the head adds its caption — the plan, the run slots, the pool — in words.
 */
export declare function sourceView(source: PanelSource, row: BalanceRow | undefined, result: TaskQueueResult | null, t: Translate): RowView & {
    reading: ReturnType<typeof sourceReading>;
    queue: ReturnType<typeof _queueState> | null;
};
/** How a provider's allowance reads in the Providers segment: alert, near a limit, stale, fine, or unconfigured. */
export type ProviderSignal = 'alert' | 'warn' | 'stale' | 'ok' | 'none';
/** One provider row in the Providers segment (data table, never a button). */
export type ProviderRowView = {
    key: string;
    /** The source row this provider/agent is drawn from (glyph, label, plan, pool). */
    source: PanelSource;
    label: string;
    provider: string | null;
    agent: string | null;
    primary: string;
    secondary: string | null;
    signal: ProviderSignal;
    /** The row's one visual state: the six provider states, stale kept apart from warn. */
    state: 'ok' | 'warn' | 'alert' | 'exhausted' | 'free' | 'unknown' | 'stale';
    tone: 'ok' | 'warn' | 'alert' | 'stale' | 'none';
    primaryTone: 'ok' | 'warn' | 'alert' | 'stale' | 'none';
    secondaryTone: 'ok' | 'warn' | 'alert' | 'stale' | 'none';
    chip: {
        text: string;
        role: StateRole;
    } | null;
    window: {
        startDate: string;
        startDetail: string;
        endDate: string;
        endDetail: string;
    } | null;
    /** The window reset the row prints on line 2 (the 5h unless the week is near its cap). */
    reset: {
        date: string;
        detail: string;
    } | null;
    /**
     * The one progress bar every provider shares: filled to the fullest window's
     * used percentage, null when the row has no percentage to draw (money, free
     * pool, unreadable). `state` is the colour role; stale is amber.
     */
    bar: {
        pct: number;
        state: 'ok' | 'warn' | 'alert' | 'stale';
    } | null;
    /** The same abnormal-state reason the panel row prints, so a phone can read it without hover. */
    note: string | null;
    title: string;
    aria: string;
};
/**
 * A readable Providers-tab snapshot alerts when usage is unavailable, a
 * window is at least 90% used, or money balance plus credit is at or below
 * zero. Usage from 70% up to 90% warns. Stale is the normal overnight state
 * and must never turn the dot red. The sidebar chip and task-detail hairlines use `_usedLevel`'s
 * lowPct-derived tiers; this predicate only owns the quota bar/row (#3450).
 */
export declare function providerSignal(row: BalanceRow): ProviderSignal;
/** The provider rows the panellist dot / tab dot watches: only real providers, never the free pool. */
export declare function providerAlerts(rows: readonly BalanceRow[]): BalanceRow[];
/**
 * The Providers segment's view model. A percentage provider leads with its
 * first (5h) window and puts the week on the right; a money provider leads
 * with the balance and leaves the right column empty (heterogeneous units are
 * not forced into a false alignment). `sourceReading` still owns the value,
 * tone and title, so the old panel and the new row cannot disagree.
 */
export declare function providerRowView(source: PanelSource, row: BalanceRow | undefined, result: TaskQueueResult | null, t: Translate, now: number): ProviderRowView;
/** `4200` → `4.2k`, `83123861` → `83.1M`: token counts read at a glance, exact value in the aria text. */
export declare function _fmtTokens(n: number): string;
/**
 * One row of the Overview's history fold. The row is a button that opens the
 * same task detail as the queue; it still prints the two facts a reader came
 * for (what it ended as, what it cost) without opening anything.
 */
export type HistoryRowView = {
    id: string;
    title: string;
    stateText: string;
    stateRole: StateRole;
    tone: BalanceTone;
    meta: string;
    cost: string;
    /** When it ended, for the day groups; null on a host that never recorded it. */
    atMs: number | null;
    /** The dispatch agent, for the row's real mark. */
    agent: string;
    /** The USD API estimate, or null when the run left no price; free runs are 0. */
    costUsd: number | null;
    aria: string;
};
/** The ended-task list: frozen result, finished time and cost, newest first (host order). */
export declare function historyRowsView(result: TaskQueueResult | null, t: Translate, now: number): HistoryRowView[];
/** The Providers segment: sources in severity order, same-severity rows by label. */
export declare function providerRowsView(sources: readonly PanelSource[], rows: ReadonlyMap<string, BalanceRow>, result: TaskQueueResult | null, t: Translate, now: number): ProviderRowView[];
/** Provider rows with their display projection: what every surface of the cell reads. */
export declare function balanceRows(result: BalancesResult | null, t: Translate, now: number): BalanceRow[];
/** The provider windows of an agent (a quota wait names the reset it waits for). */
export declare function agentWindows(rows: ReadonlyMap<string, BalanceRow>, agent: string): ReadonlyArray<{
    resetAtMs?: number | null;
}> | undefined;
/**
 * The per-provider detail under its headline: quota providers get one line
 * per window — label / used / reset — so the 5h and week resets scan as a
 * column instead of drowning in a sentence. Money rows keep their
 * granted/topped-up split. A note does NOT suppress this detail when
 * readable windows exist (kcn 反馈 #908: 变色只改颜色,绝不动信息量)——
 * the watermark/stale caption rides along; only data-less abnormal rows
 * (unconfigured / fetch-failed) speak through the note alone.
 */
export type AllowanceDetail = {
    kind: 'windows';
    windows: Array<{
        label: string;
        percent: number | null;
        fill: number | null;
        reset: string;
        state: UsedLevel | 'stale' | 'unknown';
    }>;
} | {
    kind: 'text';
    text: string;
} | null;
export declare function allowanceDetail(row: BalanceRow, t: Translate, now: number): AllowanceDetail;
/**
 * One provider group of the open panel (2026-09-28, kcn: 「任务现在和 provider
 * 那个上下好像都不明显了」). Two levels, never mixed: the allowance is the
 * group's head (name and reading, the caption, the window lines); the queue
 * that allowance feeds is a list below it, one step down.
 */
export type PanelGroup = {
    source: PanelSource;
    /** The group's head row: the source's folded line without its state chip (its tasks are right below). */
    head: RowView;
    row: BalanceRow | undefined;
    /** Abnormal balance rows say so, with the last good reading and when it was taken (① stale). */
    balanceNote: string | null;
    detail: AllowanceDetail;
    /** The lock held by a task of another listing, a quota stop: words under the head. */
    notes: string[];
    /** Live tasks of the agent, in the order they hold / will take its lock. */
    tasks: Array<{
        task: DispatchTask;
        row: RowView;
    }>;
};
export declare function panelGroup(source: PanelSource, result: TaskQueueResult | null, rows: ReadonlyMap<string, BalanceRow>, t: Translate, now: number, open: (id: string) => void): PanelGroup;
/** Ended work, newest first across agents: every ended task is resident. */
export declare function recentSection(result: TaskQueueResult | null, t: Translate, now: number, open: (id: string) => void): {
    head: RowView;
    rows: RowView[];
} | null;
/** A token count as one cell-sized figure: 1.49B, 625.2M, 12.3k. */
export declare function compactCount(n: number): string;
/** A cost in its provider's unit: two decimals, a floor rather than a fake 0.00 for a sub-cent estimate. */
export declare function moneyText(n: number, unit?: '¥' | '$'): string;
export declare function usdText(n: number): string;
/** One agent's totals as the stats card and its chart layer read them. */
export type StatsAgentView = {
    agent: string;
    label: string;
    /** Tasks in the window, live included. */
    tasks: number;
    /** Ended tasks: the denominator of the completion bar and the table's 已结束 column. */
    settled: number;
    done: number;
    partial: number;
    /** Everything settled that is neither done nor partial (blocked, failed, cancelled, quota, …). */
    unfinished: number;
    live: number;
    tokens: number;
    /** Terminal tasks without a token record; the chart's daily bars are lower bounds. */
    tokensUnknown: number;
    tokensText: string;
    costText: string;
    /** Why the cost cell reads what it does: USD estimate, free, unpriced or known zero. */
    costTitle: string;
    /** Token length against the largest agent, 0..1 (the token bar's fill). */
    share: number;
    doneShare: number;
    partialShare: number;
    unfinishedShare: number;
    liveShare: number;
};
export type StatsTotalsView = Omit<StatsAgentView, 'agent' | 'label' | 'share'> & {
    tokensUnknown: number;
    costUsdEstimate: number;
    costUnpriced: number;
    costNoRun: number;
    costFree: number;
    /** The compact USD total for the 72px phone metric cell; `costText` stays exact for text. */
    costCellText: string;
    /** Why the cell reads what it does: USD estimate, free, unpriced or known zero. */
    costTitle: string;
};
/**
 * The stats surface's one view: the card's three readings, its completion bar, and the
 * chart layer's per-agent bars. It is a projection of `task_queue_ops.py summary`, never a
 * second count: DONE/PARTIAL are the model's OUTCOME, the rest of the settled tasks are the
 * remainder. The footnote carries the caveats once, in one line.
 */
/** One day's provider tokens (the chart's bars) and their exact sum (the line). */
export type StatsDayView = {
    /** YYYY-MM-DD, the window's local calendar day. */
    date: string;
    /** MM/DD for the axis. */
    label: string;
    /** tokens by agent, the same order as `providers`. */
    tokens: Record<string, number>;
    /** Terminal tasks with no token record, by agent: that provider's bar is a lower bound. */
    unknowns: Record<string, number>;
    /** Sum of `tokens`: the stack's full height; never recalculated from another source. */
    total: number;
    /** Terminal tasks on this day without a token record; the bar is a lower bound. */
    unknown: number;
    /** Tasks created that day, live included; 0 is a real quiet day. */
    tasks: number;
};
export type StatsProviderView = {
    agent: string;
    label: string;
    /** The design system's categorical chart token (`--viz-*`), stable per provider. */
    colorVar: string;
    /** Sum over the window; the legend's number. */
    tokens: number;
    unknown: number;
};
export type StatsSeriesView = {
    days: StatsDayView[];
    providers: StatsProviderView[];
    /** Largest daily total: the stacked bar's full height (one left axis now). */
    maxTotal: number;
    /** Sum over the window; should equal the selected agents' token totals. */
    total: number;
    unknown: number;
    /** Days with no task at all: drawn at 0, not skipped. */
    emptyDays: number;
};
export type StatsView = {
    title: string;
    /** The card's shorter name; the layer and the command use `title`. */
    cardTitle: string;
    /** The window as words: 近 7 天 / 10/12 起 / 全部（含巡检）. */
    window: string;
    /** Window + totals, for the card's aria and the text fallback. */
    headline: string;
    /** Totals without the window (the layer's header already says the window). */
    summaryLine: string;
    agents: StatsAgentView[];
    totals: StatsTotalsView;
    maxTokens: number;
    /** The 7-day daily chart; null on an old ops entry or a window wider than 7 days. */
    series: StatsSeriesView | null;
    empty: string;
    footnote: string;
};
export declare function statsView(stats: TaskStats | null | undefined, t: Translate): StatsView | null;
/**
 * Patrol coverage as two short tables behind one fold (2026-10-04 redesign, kcn: 「area 那个做的就
 * 很多很杂乱」). The fold's summary is the headline, so a reader who never opens it still learns
 * whether anything is open: its key is the title, its value on the right is the conclusion. Inside,
 * every number has a column and is said once:
 *
 *   areas   open filed issues per area, most first, each with its share of the largest; the areas
 *           with none share one line. This is where findings belong, NOT where patrol looked
 *           (rounds.tsv has no area), and the one caption under the heading says so.
 *   lenses  one row per lens. Lenses with an open issue or a failed last run come first ("needs a
 *           look"), then the rest most recently run first, so the rotation gap reads down the
 *           `when` column: last run, recorded attempts, open issues; under it the last round with
 *           its verdict and what it filed (the same words and links as a round row). The number of
 *           recorded attempts also carries a bar against the busiest lens; no count is inferred.
 *
 * What is wrong with the sources (unreadable history, inventory or issue labels) is `alerts`,
 * said only when it happens; the provenance every reading has (how many records, since when, the
 * issue snapshot's time) is the one `footnote` line. No count is inferred: unknown stays unknown.
 */
export type CoverageView = {
    title: string;
    /** The fold's conclusion: how many areas (or lenses) have open issues, or that it is unknown. */
    conclusion: string;
    /**
     * Why the conclusion has weight: `open` (strong ink), `unknown` (the issue source could not be
     * read; warn) or `none` (quiet ink). Colour is never the only channel — `conclusion` says it.
     */
    tone: 'none' | 'open' | 'unknown';
    alerts: string[];
    areaHeading: string;
    areaNote: string;
    /** Areas with open issues (or an unknown count), most first; `share` is the bar against the largest. */
    areas: Array<{
        name: string;
        open: string;
        share: number | null;
        hasOpen: boolean | null;
        href: string;
    }>;
    /** Areas with none, on one line. */
    clear: {
        label: string;
        names: Array<{
            name: string;
            href: string;
        }>;
    };
    lensHeading: string;
    lensNote: string;
    columns: {
        last: string;
        runs: string;
        open: string;
    };
    lenses: Array<{
        name: string;
        href: string;
        /** When it last ran, as a round row says it; null when no round is recorded. */
        when: Fact | null;
        runs: string;
        /** The runs bar against the busiest lens; null when the count or the scale is unknown. */
        runsShare: number | null;
        open: string;
        /** Open issues exist (the count is drawn strong); null when unknown. */
        hasOpen: boolean | null;
        /** The last round: its id, its verdict, what it filed and the model it ran on. */
        last: {
            round: string;
            state: SlotChip | null;
            filed: Fact | null;
            model: string;
        } | null;
        /** In place of `last` when there is none. */
        none: string;
    }>;
    footnote: string;
    empty: string;
};
/** The last rounds as one thin outcome strip: one segment per round, in the list's order. */
export type PatrolRhythm = {
    /** Newest → oldest, the same order as the list below. */
    bars: Array<{
        key: string;
        round: string;
        role: StateRole;
        title: string;
    }>;
    /** Nonzero outcome counts, worst first; the words carry the colour. */
    summary: Array<{
        role: StateRole;
        text: string;
    }>;
};
/**
 * One item in the patrol round list after collapsing consecutive identical
 * non-filing runs (length >= 3) into a single streak summary. Keeps every
 * round range, axis, latest/oldest time and average duration without turning a
 * stuck loop into 8 near-identical lines.
 */
export type PatrolRunItem = {
    kind: 'round';
    row: RowView;
} | {
    kind: 'streak';
    state: SlotChip;
    count: number;
    firstRound: string;
    lastRound: string;
    axis: string;
    model: string | null;
    latestWhen: string;
    oldestWhen: string;
    avgTook: string | null;
};
export declare function patrolRuns(rounds: readonly PatrolRound[], rows: readonly RowView[], t: Translate): PatrolRunItem[];
/**
 * Patrol: a section head (the phase as its state chip, the live status as its
 * caption), and one chronological history group. The raw supervisor journal
 * is not a task conclusion; the head already projects its useful status.
 */
export declare function patrolSection(result: TaskQueueResult | null, t: Translate, now: number): {
    head: RowView;
    rounds: RowView[];
    runs: PatrolRunItem[];
    rhythm: PatrolRhythm | null;
    progress: CoverageView | null;
    rotation: {
        active: {
            agent: string;
            model: string;
            task: string;
        } | null;
        pool: string[];
        poolCurrent: string;
        poolNext: string;
        last: {
            agent: string;
            model: string;
            round: string;
        } | null;
    };
} | null;
/** The ops entry's footer: its version and runner api, or why it is missing / skewed. */
export declare function opsFooter(result: TaskQueueResult | null, t: Translate): {
    text: string;
    bad: boolean;
    version: string;
} | null;
/**
 * Why a half of the cell is not (fully) there: a failed or stale queue read, a
 * host without the dispatcher, a failed balance read. `error` is a transport
 * failure (the fetch never answered); an in-band failure arrives in the result.
 */
export declare function panelNotices(input: {
    queue: TaskQueueResult | null;
    queueError: string | null;
    balances: BalancesResult | null;
    balanceError: string | null;
    rowCount: number;
}, t: Translate): Array<{
    key: string;
    text: string;
    bad: boolean;
}>;
/** One-line pulse of the whole panel: queue state, quota alerts, stale readings, patrol failures. */
export type PanelDigest = {
    parts: string[];
    text: string;
    hasAlert: boolean;
};
export declare function panelDigest(groups: readonly PanelGroup[], queue: TaskQueueResult | null, patrol: ReturnType<typeof patrolSection>, footer: ReturnType<typeof opsFooter>, t: Translate): PanelDigest;
/** All live tasks across providers, running first then queued/waiting, with their executor label. */
export type ActiveSection = {
    head: RowView;
    rows: Array<{
        agentLabel: string;
        task: DispatchTask;
        row: RowView;
    }>;
};
export declare function activeSection(groups: readonly PanelGroup[], t: Translate): ActiveSection | null;
/** The whole open panel as data: title, digest, notices, active tasks, a group per source, recent, patrol, footer. */
export type PanelModel = {
    title: string;
    digest: PanelDigest;
    notices: Array<{
        key: string;
        text: string;
        bad: boolean;
    }>;
    /** Nothing to show yet (or at all) — said instead of the groups. */
    empty: string | null;
    active: ActiveSection | null;
    groups: PanelGroup[];
    recent: ReturnType<typeof recentSection>;
    patrol: ReturnType<typeof patrolSection>;
    /** The frozen-result stats fold; null when there is no window to show (an empty window is hidden). */
    stats: StatsView | null;
    footer: ReturnType<typeof opsFooter>;
};
/** Both halves of the cell as one read left them: an answer, or why there is none. */
export type PanelInput = {
    balances: BalancesResult | null;
    balanceError: string | null;
    queue: TaskQueueResult | null;
    queueError: string | null;
    /** The stats layer's own read; absent on a host without the taskStats method. */
    stats?: TaskStats | null;
};
export declare function panelModel(input: PanelInput, t: Translate, now: number, open?: (id: string) => void): PanelModel;
/** The signal's compact wait: 45m / 6h / 2d, floored at one minute. */
export declare function waitShort(ms: number): string;
/** The focus view's precise wait: 45m / 2h 14m / 2d 3h. */
export declare function waitLong(ms: number): string;
/**
 * The accessible wait: 45 分钟 / 6 小时 / 2 天 3 小时, through the copy table
 * so the English surface never borrows the Chinese units.
 */
export declare function waitSpoken(ms: number, t: Translate): string;
/** Stuck is the red state: the runner's blocked stage or an abnormal end. */
export declare function isStuckTask(task: DispatchTask): boolean;
/** How long a pending task has waited: since it ended, else since its last write. */
export declare function waitedOf(task: DispatchTask, now: number): number;
/** Total work for the badges, with stuck and review counts for their own labels. */
export type WorkbenchCounts = {
    total: number;
    stuck: number;
    /** Not stuck: the `待你处理` group. */
    pending: number;
    oldestMs: number;
    /** The oldest wait among `待你处理` only; it prints on that group's header. */
    oldestPendingMs: number;
};
export declare function workbenchCounts(tasks: DispatchTask[], now: number): WorkbenchCounts;
export type SignalView = WorkbenchCounts & {
    /** The host row's aria-label and title: 工作台，7 件待处理，最旧 5 天. */
    aria: string;
    /** At least one stuck task: the badge takes the error colour. */
    red: boolean;
    /** danger with a stuck task, neutral otherwise; zero never renders a badge. */
    tone: 'danger' | 'neutral';
    /** The badge is the count itself, so both surfaces agree without a second format. */
    badge: string;
};
/**
 * The panellist badge and host-row label from one list. The badge is the
 * permanent count; the footer signal row was removed (2026-11-07).
 */
export declare function signalView(tasks: DispatchTask[], t: Translate, now: number): SignalView;
/** Queue sections keep the host's oldest-first order inside each group. */
export declare function splitPending(tasks: DispatchTask[]): {
    stuck: DispatchTask[];
    review: DispatchTask[];
};
/** A row's second line: the first sentence of NEEDS, one line, bounded. */
export declare function firstSentence(text: string, max?: number): string;
/** A task's display title: the meta name, else its id. */
export declare function taskTitle(task: DispatchTask): string;
