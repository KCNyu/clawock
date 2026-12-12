/**
 * Remote wire types for the clawock-dsh Typert face. Every type here is
 * JSON-representable and within the generator's Zod subset: plain objects,
 * arrays, primitives, unions, and the recursive JsonValue for the ledger's
 * heterogeneous records.
 */
/** JSON-compatible recursive value — the decisions.jsonl records are heterogeneous. */
export type JsonValue = string | number | boolean | null | JsonValue[] | {
    [key: string]: JsonValue;
};
export interface RunRow {
    runId: string;
    subject: string | null;
    decisionSubject: string | null;
    decisionAction: string | null;
    asOf: string | null;
    task: string | null;
    workflow: JsonValue | null;
    gates: JsonValue | null;
    documentCount: number;
    decisionPresent: boolean;
    receiptPresent: boolean;
    mtimeMs: number;
}
export interface ListRunsResult {
    runs: RunRow[];
}
export interface RunDetailResult {
    runId: string;
    request: JsonValue | null;
    decision: JsonValue | null;
    manifest: JsonValue | null;
}
export interface LedgerResult {
    entries: JsonValue[];
    path: string;
    ledgerReadable: boolean;
}
export interface Holding {
    ticker: string;
    shares: number;
    cost: number | null;
    price: number | null;
    pnlPct: number | null;
    pnlAbs: number | null;
}
export interface Trade {
    ticker: string;
    market: string;
    currency: string;
    date: string | null;
    action: string;
    shares: number;
    price: number | null;
    realizedPnl: number | null;
    note: string | null;
    /**
     * An opening lot that predates the ledger (`"reconstructed": true` in
     * portfolio.json, #462): the price is solved back from cost, the date is a
     * sort placeholder, and no fill happened. Present only when true. The trace
     * view gives these no T+1 verdict (#3118).
     */
    reconstructed?: true;
}
export interface Book {
    name: string;
    currency: string | null;
    truePrincipal: number | null;
    holdings: Holding[];
}
export interface PortfolioResult {
    books: Book[];
    trades: Trade[];
    lastUpdated: string | null;
}
/** One decision-ledger row indexed for soft pairing, with its plan date. */
export interface DecisionRow {
    date: string;
    entry: JsonValue;
}
export interface PlanRow {
    date: string;
    decisions: number;
    title: string | null;
}
export interface PlansResult {
    plans: PlanRow[];
}
/** Stable T+1 verdict identity; the renderer owns the words. */
export type T1VerdictKind = 'up' | 'down' | 'soldEarly' | 'soldRight' | 'flat';
export interface TraceT1 {
    date: string;
    price: number;
    delta: number;
    /**
     * The verdict as a stable code, so a renderer can name it in the active
     * locale AND count on it without matching display text. The client used to
     * count with `verdict === '卖飞'`, which made a Chinese string load-bearing
     * logic: translating the host's copy would have silently zeroed the tally.
     */
    verdictKind: T1VerdictKind;
    /** Host-rendered verdict text ('涨' | '跌' | '卖飞' | '卖对' | '持平'); the fallback for a client without `verdictKind`. */
    verdict: string;
    /**
     * Good/bad/flat reading, decided host-side so the chip and the trace node
     * cannot colour the same fill differently. Renderers must not re-derive it.
     */
    tone: 'win' | 'loss' | 'flat';
}
export interface TraceDecision {
    planDate: string | null;
    action: string | null;
    confidence: number | null;
    drivenBy: string | null;
    rationale: string | null;
    bull: string | null;
    bear: string | null;
    emotion: string | null;
    emotionNote: string | null;
    execution: string | null;
    condition: string | null;
    sizeShares: number | null;
    sizePct: number | null;
    plannedPrice: number | null;
    source: string | null;
    /**
     * How the plan's direction relates to the fill that actually happened.
     * 'same' | 'opposite' | 'other' (the plan pointed at neither side), or null
     * when either action is missing.
     *
     * Load-bearing, not decorative: on live data 22 of 40 traces were outright
     * reversals of their own plan, and the panel showed nothing about it — the
     * reader had to infer "risk said cut, I bought" from two adjacent lines.
     * `execution.status` does NOT answer this: it is the plan's own self-report
     * and stays available separately as 账本自评.
     */
    alignment: 'same' | 'opposite' | 'other' | null;
}
export interface EnrichedTrade extends Trade {
    holdPnl: number | null;
    /** Current shares on the source holding row, when known. */
    positionOpen?: boolean;
    t1: TraceT1 | null;
    decision: TraceDecision | null;
    /**
     * What this fill did to the position, decided host-side by `isSellAction`.
     *
     * Shipped so the browser half never keeps its own copy of the action set: the
     * client used to test `action === 'sell'`, which silently dropped the verdict
     * for cut / trim / trim_on_rebound, and a second copy of that set is how the
     * two implementations drifted in #739. Null means the action is in neither
     * bucket — the fill is kept out of both sides rather than guessed into one.
     */
    side: 'add' | 'reduce' | null;
}
export interface TracesResult {
    workspaceKey: string;
    signature: string;
    trades: EnrichedTrade[];
    rate: number | null;
    rateSource: string | null;
    lastUpdated: string | null;
    /** Absent when the host still uses lastUpdated as its read sentinel. */
    portfolioReadable?: boolean;
    /** Trade rows that could not be represented on the strict trace wire. */
    omittedTradeRows?: number;
    /** Absent on hosts that predate decision-ledger health reporting. */
    ledgerReadable?: boolean;
}
/**
 * One quota window worth its own line in the panel's per-window grid.
 *
 * `label` and `resetAt` are HOST-formatted strings and so carry the host's
 * language. They stay on the wire as the fallback, and everything that can be
 * rendered in the reader's own locale is sent structurally as well:
 * `durationMins` lets the client name the window, `resetAtMs` lets it stamp
 * the reset. That tolerance is not decoration — the two halves deploy
 * independently (a client bundle swap takes effect on the next page load,
 * while a host change needs a dsh restart), so each side has to render
 * correctly against the other's previous version.
 */
export interface BalanceWindow {
    /** Label derived from the window's length, same for every provider: '5h' | '4h' | '周'. */
    label: string;
    /** Used percent of this window (0-100); null when the plan doesn't report it. */
    percent: number | null;
    /** LOCAL reset stamp in the one shared format ('今天 21:00' / '明天 09:00' / '9/20 周日 20:00'); '' when unknown. */
    resetAt: string;
    /** Window length in minutes, so the client can name it in the active locale; null when the vendor doesn't say. */
    durationMins: number | null;
    /** The reset instant as epoch ms, so the client can stamp it in the active locale; null when unknown. */
    resetAtMs: number | null;
}
/**
 * One account/quota reading as answered by the provider's official endpoint,
 * with the entry the host picked to display. Numeric readings stay strings so
 * no rounding happens on the wire; the client formats for display only.
 */
export interface BalanceSnapshot {
    /** Whether the API reports the account usable (sufficient balance / quota left). */
    isAvailable: boolean;
    /**
     * How `totalBalance` reads: 'money' carries a currency symbol via
     * `currency` ('CNY' | 'USD' | ''), 'pct' carries a used-percent number
     * (quota windows; utilization direction — kcn 口径). '' defaults to 'money'.
     */
    unit: string;
    /** 'CNY' | 'USD' | '' — the displayed entry's currency (money unit only). */
    currency: string;
    /** Total available balance ("110.00") or used percent ("62"). */
    totalBalance: string;
    /** Not-expired granted balance (DeepSeek money accounts; '' elsewhere). */
    grantedBalance: string;
    /** Topped-up balance (DeepSeek money accounts; '' elsewhere). */
    toppedUpBalance: string;
    /** ISO timestamp of the upstream fetch that produced this snapshot. */
    asOf: string;
    /** One context line for the panel (quota windows, resets); '' when none. */
    note: string;
    /** Per-window grid for the panel; money accounts send []. */
    windows: BalanceWindow[];
}
/** One provider's row in the balance panel: identity plus the same in-band answer. */
export interface ProviderBalance {
    /** Stable id: 'deepseek' | 'minimax' | 'claude' | 'codex'. */
    provider: string;
    /** Human label rendered verbatim ('DeepSeek', 'MiniMax', 'Claude', 'Codex'). */
    label: string;
    result: BalanceResult;
}
/**
 * The whole balance answer across providers. In-band by design: balance()
 * never throws — per-provider 'no-key' / 'failed' / 'stale' statuses carry a
 * Chinese message the view renders verbatim, and a stale read keeps the last
 * good snapshot so a transient 429 cannot erase a real number.
 */
export interface BalancesResult {
    /** Rows in stable display order: DeepSeek, MiniMax, Claude, Codex. */
    providers: ProviderBalance[];
    /** Suggested client poll interval in ms. */
    refreshMs: number;
}
/** One provider's answer. Same in-band contract the single-provider box had. */
export interface BalanceResult {
    /** Whether this provider's API key is configured at all (seam or env). */
    configured: boolean;
    /** Last good snapshot, kept across failed refreshes (null on cold start). */
    snapshot: BalanceSnapshot | null;
    /** 'fresh' | 'cached' | 'stale' | 'failed' | 'no-key' — decided host-side. */
    status: 'fresh' | 'cached' | 'stale' | 'failed' | 'no-key';
    /** Balance/quota at or below the low threshold (only when readable). */
    low: boolean;
    /** Human-readable reason for failed/no-key, null while good. */
    message: string | null;
    /** Effective low threshold, in the displayed entry's unit. */
    threshold: number;
    /** Suggested client poll interval in ms. */
    refreshMs: number;
}
/**
 * One agent-dispatch task as the task-queue chip shows it (see taskqueue.ts).
 * Strings are the runner's own result.env/meta.env values, '' when unset.
 */
export interface DispatchTask {
    /** Task id, `<name>-<yyyymmdd>-<hhmmss>`. */
    id: string;
    name: string;
    /** 'claude' | 'codex' | 'opencode' | 'dsh' | 'agy' | 'mcode'. */
    agent: string;
    /** The model the latest attempt used, else the requested one. */
    model: string;
    /** 'queued' | 'running' | 'ok' | 'partial' | 'blocked' | 'timeout' | 'quota' | 'cancelled' | … */
    state: string;
    /** What a live task waits for: 'lock' | 'slot' | 'quota' | 'retry' | 'memory' | ''. Always '' once ended. */
    waiting: string;
    /** Run slot the live attempt holds, '' when none: `<agent>-<n>` (slots are per agent). */
    slot: string;
    attempts: number;
    /**
     * Attempts the runner stopped as stalled (silent, no tool at work) and retried.
     * Optional on the wire, like slotLimits: a client bundle installed without a
     * dsh restart still talks to the previous host, which sends neither.
     */
    stalls?: number;
    /** The agent's own STATUS line: 'DONE' | 'PARTIAL' | 'BLOCKED' | ''. */
    outcome: string;
    startedAtMs: number | null;
    updatedAtMs: number | null;
    /** When a quota/retry wait resumes (live tasks only). */
    wakeAtMs: number | null;
    /** A clawock-patrol round (the dispatcher reserves the `patrol-` prefix). */
    patrol: boolean;
    /** An ended task's closing report (the runner's `final |` lines, STATUS dropped); '' while live. */
    summary: string;
    /** A live task's latest run-log event, timestamp stripped; '' once ended. */
    lastEvent: string;
    lastEventAtMs: number | null;
    /** The agent's own NEEDS line from its final report (≤300 chars); '' when it did not report one. */
    needs?: string;
    /** working/queued, working, person/review, person/blocked, idle or ended. */
    stage?: string;
    /** person, none or unknown: the runner's recorded attention fact. */
    attention?: string;
    /** When the task ended (FINISHED_EPOCH); null while live or when an older runner did not record it. */
    finishedAtMs?: number | null;
    /** A validated open ask block is waiting on a person (question.json without answer.json). */
    question?: boolean;
    /** The question's recommended option index (0-based), when it carries one. */
    questionRecommend?: number;
    /** When the runner first waited for its agent lock (result.env QUEUED_AT); the queue's order. */
    queuedAtMs?: number | null;
    /** Ended task: first run-slot acquisition minus QUEUED_AT, when both were recorded; null if unknown. Older hosts omit it. */
    waitMs?: number | null;
    /** 1-based place in its agent's queue (task_queue_ops.py order); null when not waiting for the lock. */
    position?: number | null;
    /** override.env PRIORITY (0 when unset). */
    priority?: number;
    /** Waited past the fair wait: nothing can be placed ahead of it any more. */
    protected?: boolean;
    /** What the next attempt will use: override.env MODEL, else meta.env MODEL. */
    modelRequested?: string;
    /** What the latest attempt ran on (result.env MODEL_USED); '' before the first attempt. */
    modelUsed?: string;
    /** override.env EFFORT, else meta.env EFFORT ('' = the agent's own default / no variant). */
    effortRequested?: string;
    /** The latest attempt's effort (result.env EFFORT_USED). */
    effortUsed?: string;
    /** meta.env NOTIFY, split: the channels this task tells when it ends ('none' → []). */
    notify?: string[];
    /** The legs of the latest notification that were delivered / failed (result.env NOTIFIED / NOTIFY_FAILED). */
    notified?: string[];
    notifyFailed?: string[];
    notifyAtMs?: number | null;
    /** result.env RUNNER_API: 2 honours the queue order and override.env; 1 (older runner) does not. */
    runnerApi?: number;
    /** The session id ('' before one exists): what `--resume` continues after a cancel. */
    session?: string;
    /** A cancel was requested less than a minute ago and the unit has not stopped yet. */
    cancelling?: boolean;
    /** The deadline the runner enforces now (result.env DEADLINE_EPOCH, else meta.env). */
    deadlineAtMs?: number | null;
    /** The retry budget the runner uses now (result.env MAX_ATTEMPTS). */
    maxAttempts?: number | null;
    /** The quota-resume budget the runner uses now, and how many are spent. */
    quotaResumes?: number | null;
    quotaResumesUsed?: number | null;
    /** Tokens as of the last finished attempt (task_queue_ops.py usage, kept in result.env). */
    tokensIn?: number | null;
    tokensCacheW?: number | null;
    tokensCacheR?: number | null;
    tokensOut?: number | null;
    tokensTotal?: number | null;
    /** API-price estimate in USD ("3.12"), 'free', or '' when the model has no price or nothing was found. */
    costUsd?: string;
}
/** One agent's lock and queue, from task_queue_ops.py `list`. */
export interface AgentQueue {
    agent: string;
    /** The lock is held (by `holder`, or by a process no live holder file names: holder ''). */
    held: boolean;
    holder: string;
    /** The ops entry's explanation for the holder ('' when plain). */
    holderNote?: string;
    /** Waiting task ids in the order they will take the lock. */
    order: string[];
    /** A quota wait of this agent (the account is out) until this time, hit by `quotaBy`. */
    quotaUntilMs: number | null;
    quotaBy: string;
}
/** The versioned ops entry the chip's actions go through. */
export interface OpsStatus {
    /** The entry answered `list`. */
    available: boolean;
    /** Its ops_version (hash of the installed file), '' when unavailable. */
    version: string;
    /** The same hash of the repository's copy in the workspace ('' when not found). */
    repoVersion: string;
    api: number;
    /** run-agent.sh's RUNNER_API (2 = queue + override aware). */
    runnerApi: number;
    fairWaitSec: number;
    /** Why it is unavailable. */
    error: string;
}
/** One write through the ops entry (queueAction). In-band: never throws. */
export interface QueueActionResult {
    ok: boolean;
    /** The entry's exit code: 0 ok, 2 bad input, 3 refused, 4 unknown task, 5 host failure, 6 busy; -1 not run. */
    code: number;
    action: string;
    id: string;
    message: string;
    /** The entry's full JSON answer (choices, log lines, cancel details), '' when none. */
    detail: string;
}
/** One finished patrol round, from rounds.tsv. */
export interface PatrolRound {
    endedAt: string;
    /** 'R140'. */
    round: string;
    /** The dispatch task this round ran (rounds.tsv field 4); optional on the wire for pre-model hosts. */
    task?: string;
    axis: string;
    /** 'ok/DONE', 'preempted:cancelled', … verbatim. */
    result: string;
    seconds: number | null;
    /** The round task's agent/model, joined from its env; '' when the task dir is gone. */
    agent?: string;
    model?: string;
}
/** Coverage of recorded lens rounds, independent of the eight-row history view.
 * Area labels describe findings, not inspection rounds; no area coverage is inferred. */
export interface PatrolProgress {
    records: number | null;
    lensInventory: boolean;
    areaInventory: boolean;
    firstAt: string;
    rejected: number;
    lenses: {
        name: string;
        rounds: number | null;
        last: PatrolRound | null;
        open: number | null;
    }[];
    areas: {
        name: string;
        open: number | null;
    }[];
    issuesAt: string;
}
/** What the clawock-patrol supervisor is doing now. */
export interface PatrolStatus {
    /** `systemctl is-active` verbatim ('active' | 'inactive' | 'failed' | 'unknown'). */
    service: string;
    /** running a round / giving way to user tasks / waiting for its next round / stopped. */
    phase: 'running' | 'yielding' | 'waiting' | 'stopped' | 'unknown';
    /** The current round's task id, '' between rounds. */
    round: string;
    /** The supervisor's last log line without its timestamp. */
    detail: string;
    /** When the next round is due (phase 'waiting'). */
    untilMs: number | null;
    /** Newest first, at most eight. */
    rounds: PatrolRound[];
    progress?: PatrolProgress;
}
/** How many run slots one agent has (limits.env `MAX_RUNNING_<AGENT>`). */
export interface AgentSlotLimit {
    /** 'claude' | 'codex' | 'opencode' | 'dsh' | 'agy' | 'mcode', lower case. */
    agent: string;
    max: number;
}
/** One name/count pair from `task_queue_ops.py summary`: a runner STATE or a model OUTCOME. */
export interface StatCount {
    name: string;
    count: number;
}
/** One agent's frozen-result totals for the summary window (`task_queue_ops.py summary`). */
export interface AgentStats {
    agent: string;
    /** Tasks created in the window, live ones included. */
    tasks: number;
    /** Tasks that had not ended: counted as tasks, excluded from tokens/cost by cmd_summary. */
    live: number;
    /** Runner STATE counts (live states included), verbatim from the ops entry. */
    states: StatCount[];
    /** Model OUTCOME counts; only terminal tasks have one. */
    outcomes: StatCount[];
    /** Sum of TOKENS_TOTAL over terminal tasks; 0 is a real 0, unknown is `tokensUnknown`. */
    tokensTotal: number;
    /** Terminal tasks whose TOKENS_TOTAL was empty: unknown, never 0. */
    tokensUnknown: number;
    /** Sum of COST_USD over terminal tasks: an API list-price estimate in USD, not quota spent. */
    costUsdEstimate: number;
    /** Terminal tasks with token usage whose model has no published API price (or missing split). */
    costUnpriced: number;
    /** Terminal tasks that never started a model call or consumed no tokens (0 attempts / no usage). */
    costNoRun?: number;
    /** Terminal tasks whose COST_USD said `free`. */
    costFree: number;
}
/**
 * The frozen-result summary (`task_queue_ops.py summary`) over the window a surface shows.
 * Read-only and never reread from sessions: a later task continuing one session would be
 * counted twice. `available: false` is a read failure, not an empty window.
 */
/** One agent's frozen tokens on one local calendar day (the stats chart's bar). */
export interface DailyStat {
    /** Tasks created that day, live ones included. */
    tasks: number;
    /** Sum of TOKENS_TOTAL over that day's terminal tasks; 0 is a real 0. */
    tokens: number;
    /** That day's terminal tasks with no token record: the bar is a lower bound. */
    unknown: number;
}
export interface TaskStats {
    available: boolean;
    /** Why the read failed; '' when available. */
    error: string;
    /** First day in the window (YYYY-MM-DD); null = every retained task. */
    since: string | null;
    /** The rolling window in days; null when the window is `since` or all-time. */
    days: number | null;
    patrolIncluded: boolean;
    asOf: string;
    /** In the ops entry's AGENTS order, zero-task agents included (the view filters). */
    agents: AgentStats[];
    /**
     * Per-day frozen tokens for the stats chart, keyed by local date then agent. Optional: an
     * older ops entry (or an all-time window) omits it, and the chart is then hidden; the totals
     * and the card are unaffected. Days with no task are absent and read as a real 0.
     */
    daily?: Record<string, Record<string, DailyStat>>;
}
/** The task-queue chip's answer. In-band like BalancesResult: taskQueue() never throws. */
export interface TaskQueueResult {
    /** False on a host without the dispatcher: the chip renders nothing. */
    available: boolean;
    /** 'fresh' | 'cached' | 'stale' | 'failed' — decided host-side. */
    status: 'fresh' | 'cached' | 'stale' | 'failed';
    message: string | null;
    asOf: string;
    /** Suggested client poll interval in ms. */
    refreshMs: number;
    /**
     * limits.env MAX_RUNNING (0 when unreadable): only the sum of the per-agent
     * slots, not a pool any task can take; kept for older clients.
     */
    maxRunning: number;
    /** limits.env MAX_RUNNING_<AGENT>, in file order: each agent's own run slots. */
    slotLimits?: AgentSlotLimit[];
    /** opencode-fallback-models beside limits.env: the free pool in rotation order ([] when unreadable). */
    opencodePool?: string[];
    /** Live tasks that report holding a run slot. */
    running: number;
    /** Live tasks, by QUEUED_AT (when they first waited), oldest first. */
    active: DispatchTask[];
    /** Most recently ended non-patrol tasks, newest first. */
    recent: DispatchTask[];
    /**
     * Ended non-patrol tasks whose runner recorded `ATTENTION=person` and that
     * no continuation has picked up (no `answer.json`, no child task naming
     * this one in PARENT_TASK_ID/ANSWER_OF). Oldest wait first, at most 100.
     * Optional on the wire: an older host sends no list.
     */
    pending?: DispatchTask[];
    /** How many tasks match `pending` before the 100-row cap. */
    pendingTotal?: number;
    patrol: PatrolStatus;
    /** Per agent: lock holder, queue order, quota wait (optional on the wire, see DispatchTask). */
    queues?: AgentQueue[];
    ops?: OpsStatus;
    /** The host's dispatch directory (config `dispatchLogDir`): where task briefs live when the ops entry cannot say. */
    logDir?: string;
    /** True when this host half has the on-demand `taskStats` method (older hosts omit it). */
    statsApi?: boolean;
}
