/**
 * The Overview surfaces: Patrol, Stats and History. They are page views of
 * their own (the same back crumb grammar as a detail), and they read the same
 * panel projections the entries summarise — one source, so an entry and the
 * page it opens cannot disagree.
 */
import type * as React from 'react';
import { type Translate } from './base.ts';
import { type HistoryRowView, type PanelModel, type PatrolRhythm, type CoverageView, type StatsView, type StatsSeriesView } from '../panel.ts';
export declare function renderPatrolRhythm(rhythm: PatrolRhythm): React.ReactElement;
/** The coverage tables, shared by the page; the page's scroll and back bar are the layer's. */
export declare function renderCoverageTables(view: CoverageView, t: Translate): Array<React.ReactElement | null>;
/** One read-only dashboard tile: label (with its mark), value, caption. */
export declare function renderPatrolKpi(kind: string, label: string, value: string, caption: string, dot: React.ReactElement | null): React.ReactElement;
/** The patrol page opens with four tiles: latest verdict, open areas, open lenses, rounds. */
export declare function renderPatrolKpis(patrol: NonNullable<PanelModel['patrol']>, t: Translate): React.ReactElement;
/** One patrol round: round · state · time · duration, on one line, right edges aligned. */
export declare function renderPatrolRounds(patrol: NonNullable<PanelModel['patrol']>, t: Translate): React.ReactElement;
/** The patrol's live model: the round it is running and the free pool's rotation order. */
export declare function renderPatrolRotation(patrol: NonNullable<PanelModel['patrol']>, t: Translate): React.ReactElement | null;
/** The patrol fold's body: the four summary rows, KPI tiles, outcome strip, rounds and coverage. */
export declare function renderPatrolBody(summary: React.ReactNode, patrol: NonNullable<PanelModel['patrol']>, t: Translate): React.ReactElement;
/** The stats fold's body: the old per-agent tables and stacked chart, full width. */
export declare function renderStatsBody(stats: StatsView, t: Translate): React.ReactElement;
/** Day groups for the ended list: today, yesterday, then the local calendar date. */
export declare function historyDay(ms: number, now: number, t: Translate): string;
/** The history layer: a summary card, then one day group per ended run. */
export declare function renderHistoryBody(rows: HistoryRowView[], t: Translate, now: number, open: (id: string, element: HTMLElement | null) => void, onTasks: () => void): React.ReactElement;
type StatsBarCounts = {
    done: number;
    partial: number;
    unfinished: number;
    live: number;
};
/** The one stacked bar: done · partial · unfinished · live, each segment proportional to its count. */
export declare function renderStatsBar(counts: StatsBarCounts, large?: boolean): React.ReactElement;
/** A clean axis top: 1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8 or 10 × 10^n. */
export declare function statsNiceMax(n: number): number;
/**
 * The daily chart: one stacked provider bar per day on a single left axis. Stacking makes the
 * bar's full height the day total by construction, so there is no separate total line and no
 * second axis. A 1px gap keeps the provider segments readable; the legend and the note carry
 * the unknown/lower-bound caveat without a "+".
 */
export declare function renderStatsSeries(series: StatsSeriesView, t: Translate): React.ReactElement;
export {};
/**
 * The stats read: fired once when the panel opens, never on the queue's 15s poll. A late
 * answer after the panel closed is dropped (the request counter), the same shape as the
 * detail layer's reads. A host without the taskStats method has no card.
 */
