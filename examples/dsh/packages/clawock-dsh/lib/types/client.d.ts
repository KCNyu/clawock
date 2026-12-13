/**
 * clawock-dsh browser bundle: the Decision Mind conversation-view tab.
 *
 * One organic view — the decision trace: real fills as the spine, the shared
 * decision ledger (memory/decisions.jsonl) soft-paired (±3 days) as the "why"
 * layer, and canonical bar closes (memory/bars/, never snapshot current_price
 * — see readBarCloses) as the T+1 verdict. Fills without a decision say so
 * explicitly. Visual language: modern SaaS on DSH tokens, with the P&L
 * figure as the focal number and a GitHub-style vertical timeline in the
 * expandable detail.
 *
 * Official client discipline (`packages/client/AGENTS.md` in the Harness
 * tree), all four rules this file has to satisfy:
 *   - registration happens inside `apply` through `ctx.slots.register`, and
 *     the module body has no side effects — styles arrive as a CSS Modules
 *     import, whose `<style data-plugin>` tag the loader owns and removes on
 *     unload;
 *   - the store is an exported `createDecisionMindStore()` factory called in
 *     `apply`, never a module-level handle (a disguised singleton);
 *   - live data reaches render through the props shares only, so the trace
 *     cache lives in the apply closure and is read through `inject`;
 *   - components take named props and the wire types from `./types.ts`.
 */
import type { Context } from '@deepseek-ai/cordis';
import type { TypertClientRemote } from '@deepseek-ai/dsh-typert-protocol';
import type { PropsStore } from '@deepseek-ai/dsh-client-ui-slots';
import * as React from 'react';
import type { EnrichedTrade, T1VerdictKind, TraceDecision, TraceT1 } from './types.ts';
import { type Translate } from './copy.ts';
import type { BalancesInjected } from './workbench/injection.ts';
export { LOCALE_NS, type Translate, dictionaries, createTranslator, windowLabelOf, resetStampOf, windowsOf } from './copy.ts';
export { _fmtTokens } from './panel.ts';
export { WorkbenchPage } from './workbench/page.ts';
export { WorkbenchIcon, WorkbenchTrailing } from './workbench/icon.ts';
export { DETAIL_SECTIONS, DETAIL_FIELDS, DETAIL_FOLDED, DETAIL_ACTIONS, _cleanReport, _richText, _describeAction, _readUtf8, _sessionFileAddress, fileHref, } from './workbench/shared.ts';
export { BALANCE_BADGE_MS, _balanceCadence, useProviderReadings } from './workbench/data.ts';
export type { BalancesInjected, TaskQueueInjected } from './workbench/injection.ts';
export { signalView, waitShort, waitLong, waitSpoken, firstSentence, splitPending, taskTitle } from './panel.ts';
export { WORKBENCH_EFFECTS, WORKBENCH_SHEETS, WORKBENCH_TABS, WORKBENCH_TRANSITIONS, effectsFor, initialWorkbenchState, isLegalWorkbenchAction, reduceWorkbench, workbenchSubscriptions, } from './workbench.ts';
export { type BalanceTone, type UsedLevel, _usedLevel, _rowDisplay, _balanceNote, _slotOf, _slotLanes, _taskStatus, _queueHeadline, _agentLabel, _modelView, type ReceiptState, _notifyState, type StateRole, STATE_ROLES, _endedState, FACT_ORDER, type FactSlot, type RowKind, RESIDENT_CHIPS, FACT_CELL, ROW_KINDS, _taskState, type PanelSource, _panelSources, _poolPosition, _queueState, _patrolReason, _costOf, roundFiled, statsView, providerSignal, providerAlerts, providerRowsView, localStampMs } from './panel.ts';
/**
 * The T+1 verdict in the active locale. `verdictKind` is the stable code; a
 * host that predates it sends only the rendered text, which is passed through
 * rather than dropped — the same fallback rule as the balance windows.
 */
export declare function verdictOf(t: Translate, t1: {
    verdictKind?: T1VerdictKind | null;
    verdict: string;
}): string;
/** The four trace filters offered above the list. */
export type TraceFilter = 'all' | 'miss' | 'sold' | 'dec';
/**
 * Per-session UI state that survives tab unmounts: the ring remounts the view
 * on every switch (`only: active.id`), so open row / filter / batch / folded
 * days / scroll position must live in the registration store (kept alive for
 * the registration's lifetime), not in component state.
 */
export interface DecisionMindState {
    filter: TraceFilter;
    open: string | null;
    visibleDateCount: number;
    foldedDates: string[];
    scrollTop: number;
}
/**
 * Store factory — called once inside `apply`. Never a module-level handle:
 * the module cache would make it a singleton shared across plugin reloads.
 */
export declare function createDecisionMindStore(): import("@deepseek-ai/dsh-client-store").EngineStoreHandle<DecisionMindState, {
    setFilter: (draft: DecisionMindState, value: TraceFilter) => void;
    toggleOpen: (draft: DecisionMindState, key: string) => void;
    showMoreDates: (draft: DecisionMindState, count: number) => void;
    resetDates: (draft: DecisionMindState) => void;
    toggleDate: (draft: DecisionMindState, date: string) => void;
    setScrollTop: (draft: DecisionMindState, value: number) => void;
}>;
/** The registration's store handle type — the props store share derives from it. */
export type DecisionMindStore = ReturnType<typeof createDecisionMindStore>;
/** One fetched trace result, kept across tab mounts by the apply closure. */
export interface TraceSnapshot {
    workspaceKey: string;
    signature: string;
    trades: EnrichedTrade[];
    rate: number | null;
    /** Who gave the rate and for which day (host-built label); null when unknown. */
    rateSource: string | null;
    ledgerReadable?: boolean;
    omittedTradeRows?: number;
}
/** What the registration's `inject` factory hands the view. */
export interface DecisionMindInjected {
    /** The last snapshot this registration fetched, or null on a cold mount. */
    cachedTraces: () => TraceSnapshot | null;
    /** Fetch traces; `changed` is false when the host answered the same signature. */
    fetchTraces: () => Promise<{
        snapshot: TraceSnapshot;
        changed: boolean;
    }>;
}
/**
 * The view's props. The store share is derived from the declared handle
 * (`PropsStore`); `sessionId` is the session-scope runtime seat, hand-declared
 * because deriving it would need `SlotMap['conversation.view']` from the
 * conversation package — a cross-plugin value/type import the client rules
 * forbid.
 */
export type DecisionMindProps = PropsStore<DecisionMindStore> & DecisionMindInjected & {
    sessionId: string;
    /** Dictionary seat from declaring `locale: LOCALE_NS` on the registration. */
    t: Translate;
};
/**
 * The T+1 tone is decided host-side (`t1ToneOf` in ledger.ts) and shipped on
 * the trace as `t1.tone`. These two helpers only map that single reading onto
 * the two CSS vocabularies used here — the trace node's win/loss and the
 * chip's up/down. They deliberately take no thresholds: three independent
 * dead zones used to colour the same fill grey-"持平" in the chip and red in
 * the node, and to paint a buy at exactly 0% green while the text read 跌.
 */
export declare function t1NodeClass(tone: TraceT1['tone']): string;
export declare function t1ChipClass(tone: TraceT1['tone']): 'up' | 'down' | 'flat';
/** Dashboard-parity money formatter (test seam). */
export declare function _fmtMoney(value: number | null, currency?: string): string;
/** Dashboard-parity percentage formatter (test seam). */
export declare function _fmtPct(value: number | null, digits?: number): string;
/** One row of the list: the wire trade projected onto what the view renders. */
export interface DisplayEntry {
    ticker: string;
    market: string;
    currency: string;
    date: string | null;
    action: string;
    shares: number;
    price: number | null;
    realizedPnl: number | null;
    note: string | null;
    t1: TraceT1 | null;
    holdPnl: number | null;
    positionOpen: boolean | null;
    decision: TraceDecision | null;
    /**
     * 'add' | 'reduce' decided host-side (see EnrichedTrade.side), or null when
     * the payload carried no side at all.
     *
     * Nullable on purpose. Defaulting an unknown side to 'add' silently files
     * every sell under buys and the sell scorecard then reads a confident
     * "判出 0/0 笔卖出" — wrong, not degraded. Null keeps those fills out of both
     * sides and makes the header say how many it could not place.
     */
    side: 'add' | 'reduce' | null;
    /** A pre-ledger opening lot, not a fill: labelled as such, never T+1-judged (#3118). */
    reconstructed: boolean;
}
/** Display projection of one trace (test seam). */
export declare function _displayEntry(trace: EnrichedTrade): DisplayEntry;
/** Stable row identities are derived before filtering, so switching filters
 * cannot remount the same trade and discard its expanded state (#1603). */
export declare function _traceKeys(traces: DisplayEntry[]): Map<DisplayEntry, string>;
/**
 * Which provider the pill headlines. null = auto (first configured row);
 * a click on a panel row pins that provider. Registration-store state, so
 * the choice survives the ring's remounts.
 */
export interface BalanceUiState {
    selected: string | null;
}
/** Store factory — called inside `apply`, never a module-level handle. */
export declare function createBalanceStore(): import("@deepseek-ai/dsh-client-store").EngineStoreHandle<BalanceUiState, {
    select: (draft: BalanceUiState, provider: string) => void;
}>;
/** The chip's registration store handle type (derived, like DecisionMind's). */
export type BalanceStore = ReturnType<typeof createBalanceStore>;
export type BalanceChipProps = BalancesInjected & PropsStore<BalanceStore> & {
    sessionId: string;
    /** Dictionary seat from declaring `locale: LOCALE_NS` on the registration. */
    t: Translate;
};
export declare function ProviderBalanceChip(props: BalanceChipProps): React.ReactElement;
/** The main panel key and the panellist id are the same id (the host contract). */
export declare const WORKBENCH_PANEL = "clawock-workbench";
/** Cached-first read, the mount fetch and the poll, like useProviderBalances in miniature. */
export declare function DecisionMind(props: DecisionMindProps): React.ReactElement;
/**
 * `layout` is listed even though the plugin only *probes* it, and that is not
 * an oversight — it is the one thing `ctx.get` cannot do here. The probe runs
 * inside `apply`, and `ctx.get` does not wait: it returns `undefined` when the
 * providing fiber has not activated yet, so the chip silently fell back to the
 * session-header seat (verified live, 2026-09-19 — `[data-clawock-action]`
 * count 0 while the header chip rendered). `inject` is the mechanism that
 * holds the plugin until the service exists.
 *
 * The cost is real and accepted: on a host with no `layout` at all, the whole
 * client half waits and the Decision Mind tab does not mount either. Every
 * shipped host provides it, and the alternative trades a hypothetical
 * older-host degradation for a measured one on the host we run.
 */
export declare const inject: string[];
/** Client contribution context: the face the slot renderer hands us. */
interface ClientContributionContext {
    slots: {
        inject: (name: string, register: () => unknown) => unknown;
        register: (definition: Record<string, unknown>, component: unknown) => unknown;
    };
    remote: TypertClientRemote;
    /** Locale registry: this bundle owns one dictionary namespace (see LOCALE_NS). */
    locale: {
        register: (ns: string, dicts: Record<string, Record<string, string>>) => () => void;
        /** Optional only for the test harness and a host older than this service face. */
        bind?: (ns: string) => Translate;
    };
    /** Injected host layout face; `selectPanel` exists only where `main` is keyed (DSH >= 0.1.5-rc.1). */
    layout?: LayoutProbe;
    /** Service lookup; each call site narrows the face it asked for. */
    get: (name: string) => unknown;
}
/** `selectPanel` exists only where `main` is keyed (DSH >= 0.1.5-rc.1). */
type LayoutProbe = {
    selectPanel?: (panelId: string | null) => void;
    /** Open/close the left column; below 768px that is the drawer. */
    toggleSidebar?: () => void;
};
/** Register the Decision Mind tab into the conversation view ring. */
export declare function apply(ctx: Context & ClientContributionContext): Promise<void>;
