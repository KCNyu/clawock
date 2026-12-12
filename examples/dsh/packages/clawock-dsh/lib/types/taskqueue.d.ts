/**
 * The dispatch queue behind the sidebar-foot task chip: which agent-dispatch
 * tasks are alive, what each one waits for, what just finished, and what the
 * clawock-patrol supervisor is doing (running a round, giving way, or waiting
 * for its next one). Everything is read from this host — files the runner and
 * the supervisor write, plus systemctl/journalctl. Coverage alone reads GitHub open patrol labels
 * through gh, cached for five minutes; no patrol state is written.
 *
 *   <logDir>/<id>/meta.env, result.env   bash `printf %q` assignments
 *   <logDir>/<id>/run.log                `---- <ts> quota; sleeping until <ts>`,
 *                                        `<ts> <event>` lines, `final | <text>` (the agent's closing lines)
 *   <limitsPath>                         `MAX_RUNNING_<AGENT>=<n>` (each agent's own slots) and
 *                                        their display-only sum `MAX_RUNNING`, shared with both
 *   <patrolDir>/current-round, rounds.tsv
 *   agent-dispatch-<id>.service          active = the task is still alive
 *   clawock-patrol.service + its journal the supervisor's own last words
 *   <logDir>/<id>/override.env           PRIORITY / MODEL / EFFORT / budgets set from the chip (read only here)
 *   <dirname(limitsPath)>/opencode-fallback-models   the free opencode pool, in rotation order
 *   task_queue_ops.py --json list        per-agent lock holder and queue order
 *   task_queue_ops.py --json summary     per-agent frozen tokens/cost + per-day buckets, read-only
 *
 * Every WRITE (cancel, priority, model, retry, wrap-up) goes through the
 * versioned ops entry `task_queue_ops.py` (ops/host in the clawock repo,
 * installed next to the runner): this module never runs systemctl stop,
 * flock or edits a task directory. `runQueueAction` is that one door.
 *
 * The chip only exists on a host that runs the dispatcher: without `logDir`
 * the answer is `available: false` and the client renders nothing, so the
 * published plugin stays inert elsewhere. Same in-band contract as the
 * balance services: `get()` never throws, a failed read keeps the last good
 * snapshot as 'stale'.
 */
import { spawn } from 'node:child_process';
import type { PatrolProgress, PatrolRound, PatrolStatus, QueueActionResult, TaskQueueResult, TaskStats } from './types.ts';
export declare const DEFAULT_DISPATCH_LOG_DIR: string;
export declare const DEFAULT_DISPATCH_LIMITS_PATH: string;
export declare const DEFAULT_PATROL_STATE_DIR: string;
export declare const DEFAULT_TASK_QUEUE_OPS_PATH: string;
/** The dispatcher's public entry: the one existing door for answer/append/cancel. */
export declare const DEFAULT_DISPATCH_SCRIPT_PATH: string;
export declare const DEFAULT_TASK_QUEUE_REFRESH_MS = 15000;
export declare const DEFAULT_TASK_QUEUE_RECENT = 5;
/** The chip's stats fold: the last seven local calendar days, today included. */
export declare const DEFAULT_STATS_DAYS = 7;
export interface TaskQueueConfig {
    logDir?: string;
    limitsPath?: string;
    patrolDir?: string;
    refreshMs?: number;
    recent?: number;
    /** The installed ops entry (default ~/tools/agent-dispatch/task_queue_ops.py). */
    opsPath?: string;
    /** The repository's copy of it, hashed to show a merged-but-not-installed entry ('' = skip). */
    repoOpsPath?: string;
    /** The dispatcher entry (`dispatch.sh`); the workbench's continue/modify/stop calls it. */
    dispatchScriptPath?: string;
}
/** The host commands, injectable so tests run without systemd. */
export interface TaskQueueDeps {
    /** Ids of the active `agent-dispatch-<id>.service` units. */
    activeTaskIds(): Promise<string[]>;
    /** `systemctl is-active clawock-patrol` ('' when systemctl is unavailable). */
    patrolService(): Promise<string>;
    /** The supervisor's most recent journal lines, oldest first, timestamps kept. */
    patrolLog(): Promise<string[]>;
    /** Read-only GitHub patrol issue labels, with their own five-minute cache. */
    patrolIssues?(): Promise<{
        labels: string[][] | null;
        asOf: string;
    }>;
    /** Run the ops entry: `python3 <opsPath> --json …`. Optional: tests without it get no queue order. */
    runOps?(opsPath: string, args: string[], timeoutMs: number): Promise<OpsRun>;
}
/** One run of the ops entry. `code` is its exit status (-1: it did not run or timed out). */
export interface OpsRun {
    code: number;
    stdout: string;
    stderr: string;
    failure?: string;
}
export declare const systemDeps: TaskQueueDeps;
/** One `printf %q` value: '' / $'…' / backslash escapes. */
export declare function unquoteShell(raw: string): string;
/** KEY=value lines as the runner writes them; unreadable file → {}. */
export declare function readEnvFile(path: string): Record<string, string>;
/** `2026-09-23 02:54:09` in the writer's local time (the runner and dsh share this host's zone). */
export declare function localStampMs(stamp: string | undefined): number | null;
/**
 * The agent's closing words: the last run of `final | ` lines the runner
 * echoes after an attempt (its final report's tail, already redacted), minus
 * blank lines and the STATUS line the outcome field carries anyway.
 */
export declare function finalSummary(log: string): string;
/** The runner's latest stamped event (`<ts> got run slot 1`, `---- <ts> attempt 2/3 …`). */
export declare function lastLogEvent(log: string): {
    text: string;
    atMs: number | null;
};
/** `weixin,telegram` → ['weixin', 'telegram']; 'none' and blanks dropped, each once. */
export declare function channelList(raw: string | undefined): string[];
export declare function readPatrolProgress(patrolDir: string, axesPath: string, issues: {
    labels: string[][] | null;
    asOf: string;
}): {
    rounds: PatrolRound[];
    progress: PatrolProgress;
};
/**
 * What the supervisor is doing, from its own last log line: `waiting: <why>`
 * (giving way before a round), `preempting …` (cancelling one for a user
 * task), `next round in Ns` (gap or backoff), a dispatched/adopted round.
 */
export declare function patrolPhase(service: string, round: string, roundAlive: boolean, log: string[]): Omit<PatrolStatus, 'rounds'>;
/** One full read. Throws only when the dispatch log directory itself is unreadable. */
type QueueRead = Omit<TaskQueueResult, 'status' | 'message' | 'refreshMs'>;
/** sha256 of a file, 12 hex — the same hash the ops entry reports as its ops_version. */
export declare function fileVersion(path: string): string;
/** What the stats surface asks for: a rolling window, a since-date, or every retained task. */
export type StatsOptions = {
    /** Rolling calendar days, today included. Ignored when `since` is set. */
    days?: number | null;
    /** First day (YYYY-MM-DD); null/undefined with no days = every retained task. */
    since?: string | null;
    /** Include patrol rounds (cmd_summary's `--all`). Default false. */
    patrol?: boolean;
};
/** Local calendar day `days - 1` before `now`, YYYY-MM-DD: cmd_summary compares CREATED's date. */
export declare function sinceDay(days: number, now?: number): string;
/**
 * The frozen-result summary, read through the same versioned ops entry as the queue (never
 * from session files: that is how cmd_summary avoids counting a continued session twice).
 * Never throws: a failed or unreadable answer is `available: false` with the reason, so the
 * surface can say "unknown" instead of drawing zeros.
 */
export declare function readStats(config: Required<TaskQueueConfig>, deps: TaskQueueDeps, options?: StatsOptions): Promise<TaskStats>;
export declare function readTaskQueue(config: Required<TaskQueueConfig>, deps: TaskQueueDeps): Promise<QueueRead>;
/** The three presets the workbench offers. They are not a second approval channel:
 * each one calls the dispatcher entry that already owns that step. */
export type WorkbenchAction = 'continue' | 'modify' | 'stop';
/** What `continue` says when the task left no ask block: resume its session and do the rest. */
export declare const WORKBENCH_CONTINUE_TEXT = "\u7EE7\u7EED\uFF1A\u6309 NEEDS \u91CC\u5199\u7684\u4E8B\u9879\u7EE7\u7EED\u5B8C\u6210\u5269\u4F59\u5DE5\u4F5C\uFF1B\u5148\u6838\u5BF9\u5F53\u524D\u771F\u5B9E\u72B6\u6001\uFF08git/PR/CI/\u6587\u4EF6\uFF09\uFF0C\u590D\u7528\u5DF2\u6709\u4EA7\u7269\uFF0C\u4E0D\u8981\u91CD\u590D\u5DF2\u5B8C\u6210\u7684\u6B65\u9AA4\u3002";
/** What `modify` says when the task left no ask block: talk before touching anything. */
export declare const WORKBENCH_MODIFY_TEXT = "\u9700\u8981\u4FEE\u6539\uFF1A\u5148\u8BF4\u660E\u4F60\u6253\u7B97\u6539\u4EC0\u4E48\u3001\u4E3A\u4EC0\u4E48\uFF0C\u4E0D\u8981\u76F4\u63A5\u52A8\u624B\uFF1B\u7B49\u6211\u786E\u8BA4\u540E\u518D\u7EE7\u7EED\u3002";
/** The exact argv (and stdin, when any) each preset runs. Exported so a test can pin the mapping. */
export declare function workbenchCommand(action: WorkbenchAction, id: string, question: {
    open: boolean;
    recommend: number;
}): {
    args: string[];
    stdin: string;
} | string;
export type WorkbenchActionRunner = (action: WorkbenchAction, id: string) => Promise<QueueActionResult>;
/**
 * Run one preset through `dispatch.sh` (never through a new store or service).
 * Never throws: a missing entry, timeout or refusal is an in-band failure. The
 * 120 s bound covers `append` after an ended task, which dispatches the new
 * task synchronously before returning.
 */
export declare function createWorkbenchActionRunner(config?: Pick<TaskQueueConfig, 'dispatchScriptPath' | 'logDir'>, deps?: {
    spawn?: typeof spawn;
}): WorkbenchActionRunner;
export type TaskQueueService = {
    get(force: boolean): Promise<TaskQueueResult>;
    /** Frozen-result totals for one window; independent of get()'s cache, never throws. */
    stats(options?: StatsOptions): Promise<TaskStats>;
    /** Forget the cached read: the next get() reads the files again (after a write). */
    invalidate(): void;
};
/** TTL cache + in-flight join + stale-on-failure, the balance services' cadence shell in miniature. */
export declare function createTaskQueueService(config?: TaskQueueConfig, deps?: TaskQueueDeps): TaskQueueService;
/** The actions the chip may run, and how each maps onto the ops entry's arguments. */
export declare const QUEUE_ACTIONS: readonly ['cancel', 'priority', 'model', 'choices', 'retry', 'wrapup', 'log', 'brief', 'usage', 'deadline', 'attempts', 'resumes', 'ack'];
export type QueueAction = typeof QUEUE_ACTIONS[number];
/** Queued, not interrupting: the task finishes its current step, then lands what it has. */
export declare const WRAPUP_TEXT: string;
/** The ops arguments for one chip action, or why the input is refused before anything runs. */
export declare function opsArgsFor(action: string, id: string, arg: string): string[] | string;
export type QueueActionRunner = (action: string, id: string, arg: string) => Promise<QueueActionResult>;
/**
 * The chip's write path: validate, then run the ops entry with --source ui.
 * Identical calls in flight share one run, and a repeat within 2 s gets the
 * same answer, so a double click can never cancel or reorder twice (the ops
 * entry also serialises writes per task and treats a repeat cancel as a no-op).
 * Never throws: every failure is an in-band `{ ok: false, code, message }`.
 */
export declare function createQueueActionRunner(config?: TaskQueueConfig, deps?: Pick<TaskQueueDeps, 'runOps'>, onWrite?: () => void): QueueActionRunner;
export {};
