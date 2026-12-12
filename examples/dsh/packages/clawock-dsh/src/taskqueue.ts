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

import { execFile, spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { closeSync, existsSync, fstatSync, openSync, readFileSync, readSync, readdirSync, statSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import type {
  AgentQueue, AgentSlotLimit, AgentStats, DailyStat, DispatchTask, OpsStatus, PatrolProgress, PatrolRound, PatrolStatus,
  QueueActionResult, StatCount, TaskQueueResult, TaskStats,
} from './types.ts'
import { expandHome } from './balance.ts'

export const DEFAULT_DISPATCH_LOG_DIR = join(homedir(), 'logs', 'agent-dispatch')
export const DEFAULT_DISPATCH_LIMITS_PATH = join(homedir(), 'tools', 'agent-dispatch', 'limits.env')
export const DEFAULT_PATROL_STATE_DIR = join(homedir(), 'logs', 'clawock-patrol')
export const DEFAULT_TASK_QUEUE_OPS_PATH = join(homedir(), 'tools', 'agent-dispatch', 'task_queue_ops.py')
/** The dispatcher's public entry: the one existing door for answer/append/cancel. */
export const DEFAULT_DISPATCH_SCRIPT_PATH = join(homedir(), 'tools', 'agent-dispatch', 'dispatch.sh')
export const DEFAULT_TASK_QUEUE_REFRESH_MS = 15000
export const DEFAULT_TASK_QUEUE_RECENT = 5
/** Host-side cache: every open tab polls, the files are read once per window. */
const TTL_MS = 5000
const COMMAND_TIMEOUT_MS = 5000
// list waits for systemctl. Allow slow reads, but stop before active_ids()
// falls back to an empty active set at 10s.
const OPS_LIST_TIMEOUT_MS = 8000
/** The chip's stats fold: the last seven local calendar days, today included. */
export const DEFAULT_STATS_DAYS = 7
/** How much of a run log's end is read: every line the queue shows sits in its last few KB. */
const LOG_TAIL_BYTES = 65536
/** The detail panel's cap on the closing report (the runner already keeps only six lines). */
const SUMMARY_MAX_CHARS = 800
const PATROL_UNIT = 'clawock-patrol'

export interface TaskQueueConfig {
  logDir?: string
  limitsPath?: string
  patrolDir?: string
  refreshMs?: number
  recent?: number
  /** The installed ops entry (default ~/tools/agent-dispatch/task_queue_ops.py). */
  opsPath?: string
  /** The repository's copy of it, hashed to show a merged-but-not-installed entry ('' = skip). */
  repoOpsPath?: string
  /** The dispatcher entry (`dispatch.sh`); the workbench's continue/modify/stop calls it. */
  dispatchScriptPath?: string
}

/** The host commands, injectable so tests run without systemd. */
export interface TaskQueueDeps {
  /** Ids of the active `agent-dispatch-<id>.service` units. */
  activeTaskIds(): Promise<string[]>
  /** `systemctl is-active clawock-patrol` ('' when systemctl is unavailable). */
  patrolService(): Promise<string>
  /** The supervisor's most recent journal lines, oldest first, timestamps kept. */
  patrolLog(): Promise<string[]>
  /** Read-only GitHub patrol issue labels, with their own five-minute cache. */
  patrolIssues?(): Promise<{ labels: string[][] | null; asOf: string }>
  /** Run the ops entry: `python3 <opsPath> --json …`. Optional: tests without it get no queue order. */
  runOps?(opsPath: string, args: string[], timeoutMs: number): Promise<OpsRun>
}

/** One run of the ops entry. `code` is its exit status (-1: it did not run or timed out). */
export interface OpsRun { code: number; stdout: string; stderr: string; failure?: string }

function runOpsProcess(opsPath: string, args: string[], timeoutMs: number): Promise<OpsRun> {
  return new Promise((resolve) => {
    execFile('python3', [opsPath, '--json', ...args], { timeout: timeoutMs, maxBuffer: 4 << 20 }, (error, stdout, stderr) => {
      const code = error === null ? 0 : typeof error.code === 'number' ? error.code : -1
      // execFile also kills on maxBuffer overflow, which has its own error code.
      const failure = typeof error?.code === 'string' ? `python3 ${error.code}`
        : error?.killed ? `timed out after ${timeoutMs} ms`
        : error?.signal ? `terminated by ${error.signal}` : undefined
      resolve({ code, stdout: String(stdout ?? ''), stderr: String(stderr ?? ''), failure })
    })
  })
}

type RunResult = { out: string; failed: string | null }

/**
 * A command's stdout, and why it could not be asked when it could not.
 *
 * `failed` only when the command errored AND said nothing: `systemctl
 * is-active` exits 3 for an inactive unit and still prints the answer. A
 * swallowed error used to read as an empty answer — no live tasks, patrol
 * stopped — on a payload that still said the queue was available (#2265).
 */
function run(command: string, args: string[]): Promise<RunResult> {
  return new Promise((resolve) => {
    execFile(command, args, { timeout: COMMAND_TIMEOUT_MS }, (error, stdout) => {
      const out = String(stdout ?? '')
      resolve({ out, failed: error !== null && out.trim() === '' ? (error.message || 'command failed') : null })
    })
  })
}

let issueFetchedAt = 0
let issueCache: { labels: string[][] | null; asOf: string } | null = null

export const systemDeps: TaskQueueDeps = {
  async activeTaskIds() {
    const { out, failed } = await run('systemctl', ['list-units', 'agent-dispatch-*', '--state=active', '--no-legend', '--plain'])
    // Throwing reaches the service's stale channel: the panel keeps the last
    // read and says the read failed, instead of showing an empty queue.
    if (failed !== null) throw new Error('systemctl list-units: ' + failed)
    return out.split('\n').map((line) => line.trim().split(/\s+/)[0] ?? '')
      .filter((unit) => unit.startsWith('agent-dispatch-') && unit.endsWith('.service'))
      .map((unit) => unit.slice('agent-dispatch-'.length, -'.service'.length))
  },
  async patrolService() {
    return (await run('systemctl', ['is-active', PATROL_UNIT])).out.trim()
  },
  async patrolLog() {
    const { out } = await run('journalctl', ['-u', PATROL_UNIT, '-n', '12', '-o', 'cat', '--no-pager'])
    return out.split('\n').filter((line) => line.trim() !== '')
  },
  async patrolIssues() {
    const now = Date.now()
    if (issueCache !== null && now - issueFetchedAt < 300000) return issueCache
    const { out, failed } = await new Promise<RunResult>((resolve) => {
      execFile('gh', ['issue', 'list', '-R', 'KCNyu/clawock', '--label', 'patrol', '--state', 'open', '--limit', '1000', '--json', 'labels'],
        { timeout: COMMAND_TIMEOUT_MS, maxBuffer: 4 << 20 }, (error, stdout) => resolve({ out: String(stdout ?? ''), failed: error === null ? null : error.message }))
    })
    try {
      const rows = JSON.parse(out)
      // A saturated result cannot establish exact counts. Failure is unknown, never zero.
      if (failed !== null || !Array.isArray(rows) || rows.length >= 1000 || rows.some((r) => !Array.isArray(r.labels) || r.labels.some((l: { name?: unknown }) => typeof l.name !== 'string'))) throw new Error('incomplete labels')
      issueCache = { labels: rows.map((r) => r.labels.map((l: { name: string }) => l.name)), asOf: new Date(now).toISOString() }
    } catch (cause) {
      // Failed reads never acquire the five-minute success TTL. The queue
      // reports issue counts as unknown until a later read succeeds.
      throw new Error('gh patrol issues: ' + (failed ?? String(cause)))
    }
    issueFetchedAt = now
    return issueCache
  },
  runOps: runOpsProcess,
}

/** One `printf %q` value: '' / $'…' / backslash escapes. */
export function unquoteShell(raw: string): string {
  if (raw === "''") return ''
  if (raw.startsWith("$'") && raw.endsWith("'")) {
    return raw.slice(2, -1).replace(/\\(.)/g, (_, c: string) => ({ n: '\n', t: '\t' } as Record<string, string>)[c] ?? c)
  }
  if (raw.length >= 2 && raw.startsWith("'") && raw.endsWith("'")) return raw.slice(1, -1)
  return raw.replace(/\\(.)/g, '$1')
}

/** KEY=value lines as the runner writes them; unreadable file → {}. */
export function readEnvFile(path: string): Record<string, string> {
  let text: string
  try { text = readFileSync(path, 'utf8') } catch { return {} }
  const out: Record<string, string> = {}
  for (const line of text.split('\n')) {
    const match = /^([A-Z_][A-Z0-9_]*)=(.*)$/.exec(line)
    if (match) out[match[1]!] = unquoteShell(match[2]!)
  }
  return out
}

/** `2026-09-23 02:54:09` in the writer's local time (the runner and dsh share this host's zone). */
export function localStampMs(stamp: string | undefined): number | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})$/.exec((stamp ?? '').trim())
  if (!match) return null
  const [, y, mo, d, h, mi, s] = match.map(Number) as number[]
  if (mo! < 1 || mo! > 12 || d! < 1 || d! > 31 || h! > 23 || mi! > 59 || s! > 59) return null
  const dt = new Date(y!, mo! - 1, d!, h!, mi!, s!)
  if (
    dt.getFullYear() !== y || dt.getMonth() !== mo! - 1 || dt.getDate() !== d
    || dt.getHours() !== h || dt.getMinutes() !== mi || dt.getSeconds() !== s
  ) return null
  return dt.getTime()
}

/** The end of a task's run.log (a cut first line dropped); '' when there is none. */
function logTail(dir: string): string {
  let fd: number
  try { fd = openSync(join(dir, 'run.log'), 'r') } catch { return '' }
  try {
    const size = fstatSync(fd).size
    const start = Math.max(0, size - LOG_TAIL_BYTES)
    const buffer = Buffer.alloc(size - start)
    readSync(fd, buffer, 0, buffer.length, start)
    const text = buffer.toString('utf8')
    return start === 0 ? text : text.slice(text.indexOf('\n') + 1)
  } catch { return '' } finally { closeSync(fd) }
}

/** When a quota/retry wait ends: the last `sleeping until` line of the run log. */
function wakeAt(log: string): number | null {
  const matches = [...log.matchAll(/sleeping until (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})/g)]
  const last = matches[matches.length - 1]
  return last === undefined ? null : localStampMs(last[1])
}

/**
 * The agent's closing words: the last run of `final | ` lines the runner
 * echoes after an attempt (its final report's tail, already redacted), minus
 * blank lines and the STATUS line the outcome field carries anyway.
 */
export function finalSummary(log: string): string {
  const lines = log.split('\n')
  const isFinal = (line: string): boolean => /^final \|( |$)/.test(line)
  let end = lines.length - 1
  while (end >= 0 && !isFinal(lines[end]!)) end -= 1
  if (end < 0) return ''
  let start = end
  while (start > 0 && isFinal(lines[start - 1]!)) start -= 1
  return lines.slice(start, end + 1)
    .map((line) => line.replace(/^final \| ?/, '').trimEnd())
    .filter((line) => line.trim() !== '' && !/^STATUS:\s/.test(line.trim()))
    .join('\n')
    .slice(0, SUMMARY_MAX_CHARS)
}

/** The runner's latest stamped event (`<ts> got run slot 1`, `---- <ts> attempt 2/3 …`). */
export function lastLogEvent(log: string): { text: string; atMs: number | null } {
  const lines = log.split('\n')
  for (let i = lines.length - 1; i >= 0; i -= 1) {
    const match = /^(?:---- )?(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (.+)$/.exec(lines[i]!)
    if (match) return { text: match[2]!.trim(), atMs: localStampMs(match[1]) }
  }
  return { text: '', atMs: null }
}

/** Only the file's beginning can establish the FIRST slot; a tail may contain a later retry. */
function firstRunSlotMs(dir: string): number | null {
  let fd: number
  try { fd = openSync(join(dir, 'run.log'), 'r') } catch { return null }
  try {
    const buffer = Buffer.alloc(Math.min(fstatSync(fd).size, 65536))
    readSync(fd, buffer, 0, buffer.length, 0)
    const first = /^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) got run slot /m.exec(buffer.toString('utf8'))
    return first === null ? null : localStampMs(first[1])
  } catch { return null } finally { closeSync(fd) }
}

/** `weixin,telegram` → ['weixin', 'telegram']; 'none' and blanks dropped, each once. */
export function channelList(raw: string | undefined): string[] {
  return [...new Set((raw ?? '').split(',').map((part) => part.trim().toLowerCase()).filter((part) => part !== '' && part !== 'none'))]
}

const epochMs = (raw: string | undefined): number | null => {
  const value = Number.parseInt(raw ?? '', 10)
  return Number.isFinite(value) && value > 0 ? value * 1000 : null
}

/** A result.env count: null when the runner did not write it (older runner, no session record yet). */
const countOf = (raw: string | undefined): number | null => {
  if (raw === undefined || raw === '') return null
  const value = Number.parseInt(raw, 10)
  return Number.isFinite(value) && value >= 0 ? value : null
}

/** An open ask block on an ended task: question.json exists and answer.json does not. */
function openQuestion(dir: string): { open: boolean; recommend: number } {
  if (!existsSync(join(dir, 'question.json')) || existsSync(join(dir, 'answer.json'))) return { open: false, recommend: 0 }
  try {
    const raw = JSON.parse(readFileSync(join(dir, 'question.json'), 'utf8')) as { recommend?: unknown; options?: unknown }
    const options = Array.isArray(raw.options) ? raw.options.length : 0
    const recommend = typeof raw.recommend === 'number' && Number.isInteger(raw.recommend) && raw.recommend >= 0 && raw.recommend < options
      ? raw.recommend : 0
    return { open: true, recommend }
  } catch {
    return { open: true, recommend: 0 }
  }
}

function readTask(logDir: string, id: string, alive: boolean): DispatchTask {
  const dir = join(logDir, id)
  const meta = readEnvFile(join(dir, 'meta.env'))
  const result = readEnvFile(join(dir, 'result.env'))
  const override = readEnvFile(join(dir, 'override.env'))
  const waiting = alive ? (result.WAITING ?? '') : ''
  const log = logTail(dir)
  const wakeAtMs = waiting === 'quota' || waiting === 'retry'
    ? epochMs(result.WAKE_AT) ?? wakeAt(log)
    : waiting === 'later' ? epochMs(result.WAKE_AT) : null
  const queuedAtMs = epochMs(result.QUEUED_AT)
  const firstSlotMs = alive ? null : firstRunSlotMs(dir)
  const question = alive ? { open: false, recommend: 0 } : openQuestion(dir)
  // A live task shows where it is now; an ended one shows how it closed.
  const event = alive ? lastLogEvent(log) : { text: '', atMs: null }
  let cancelling = false
  if (alive) {
    try { cancelling = Date.now() - statSync(join(dir, 'cancel-requested')).mtimeMs < 60000 } catch { /* none */ }
  }
  return {
    id,
    name: meta.NAME ?? id,
    agent: meta.AGENT ?? '',
    model: result.MODEL_USED || meta.MODEL || '',
    state: result.STATE ?? 'queued',
    // An ended task waits for nothing, whatever an interrupted runner left behind.
    waiting,
    slot: alive ? (result.SLOT ?? '') : '',
    attempts: Number.parseInt(result.ATTEMPTS ?? '0', 10) || 0,
    stalls: Number.parseInt(result.STALLS ?? '0', 10) || 0,
    outcome: result.OUTCOME ?? '',
    startedAtMs: localStampMs(result.STARTED ?? meta.CREATED),
    updatedAtMs: localStampMs(result.UPDATED),
    wakeAtMs,
    patrol: id.startsWith('patrol-'),
    summary: alive ? '' : finalSummary(log),
    lastEvent: event.text,
    lastEventAtMs: event.atMs,
    needs: result.NEEDS ?? '',
    stage: result.STAGE ?? '',
    attention: result.ATTENTION ?? '',
    finishedAtMs: alive ? null : epochMs(result.FINISHED_EPOCH),
    question: question.open,
    questionRecommend: question.recommend,
    queuedAtMs,
    waitMs: !alive && queuedAtMs !== null && firstSlotMs !== null && firstSlotMs >= queuedAtMs
      ? firstSlotMs - queuedAtMs : null,
    position: null,
    priority: Number.parseInt(override.PRIORITY ?? '0', 10) || 0,
    protected: false,
    modelRequested: override.MODEL || meta.MODEL || '',
    modelUsed: result.MODEL_USED ?? '',
    effortRequested: override.EFFORT || meta.EFFORT || '',
    effortUsed: result.EFFORT_USED ?? '',
    notify: channelList(meta.NOTIFY),
    notified: channelList(result.NOTIFIED),
    notifyFailed: channelList(result.NOTIFY_FAILED),
    notifyAtMs: localStampMs(result.NOTIFY_AT),
    runnerApi: Number.parseInt(result.RUNNER_API ?? '1', 10) || 1,
    session: result.SESSION ?? '',
    // Runner api 3: what the runner uses now (task_queue_ops.py deadline/attempts/resumes), and
    // the usage as of the last finished attempt. Absent from an older runner's result.env.
    deadlineAtMs: epochMs(override.DEADLINE_EPOCH) ?? epochMs(result.DEADLINE_EPOCH) ?? epochMs(meta.DEADLINE_EPOCH),
    maxAttempts: countOf(override.MAX_ATTEMPTS) ?? countOf(result.MAX_ATTEMPTS) ?? countOf(meta.MAX_ATTEMPTS),
    quotaResumes: countOf(override.QUOTA_RESUMES) ?? countOf(result.QUOTA_RESUMES) ?? countOf(meta.QUOTA_RESUMES),
    quotaResumesUsed: countOf(result.QUOTA_RESUMES_USED),
    tokensIn: countOf(result.TOKENS_IN),
    tokensCacheW: countOf(result.TOKENS_CACHE_W),
    tokensCacheR: countOf(result.TOKENS_CACHE_R),
    tokensOut: countOf(result.TOKENS_OUT),
    tokensTotal: countOf(result.TOKENS_TOTAL),
    costUsd: result.COST_USD ?? '',
    cancelling,
  }
}

function readLimits(path: string): { maxRunning: number; slotLimits: AgentSlotLimit[] } {
  const env = readEnvFile(path)
  const count = (raw: string | undefined): number => {
    const value = Number.parseInt(raw ?? '', 10)
    return Number.isFinite(value) && value > 0 ? value : 0
  }
  const slotLimits = Object.keys(env).filter((key) => /^MAX_RUNNING_[A-Z0-9]+$/.test(key))
    .map((key) => ({ agent: key.slice('MAX_RUNNING_'.length).toLowerCase(), max: count(env[key]) }))
  return { maxRunning: count(env.MAX_RUNNING), slotLimits }
}

/** The free opencode pool (one model per word, `#` comments), in the order the runner rotates. */
function readPool(limitsPath: string): string[] {
  let text: string
  try { text = readFileSync(join(limitsPath, '..', 'opencode-fallback-models'), 'utf8') } catch { return [] }
  return text.split('\n').flatMap((line) => (line.split('#')[0] ?? '').split(/\s+/)).filter((word) => word !== '')
}

/** Read every valid record once; malformed rows are disclosed, not silently counted. */
function roundRecords(patrolDir: string): { rows: PatrolRound[] | null; rejected: number } {
  let text: string
  try {
    const file = join(patrolDir, 'rounds.tsv')
    // Refuse an oversized source instead of silently taking a tail as all-history coverage.
    if (statSync(file).size > (8 << 20)) return { rows: null, rejected: 0 }
    text = readFileSync(file, 'utf8')
  } catch { return { rows: null, rejected: 0 } }
  const rows: PatrolRound[] = []
  let rejected = 0
  for (const line of text.split('\n')) {
    const content = line.trimStart()
    if (content === '' || content.startsWith('#')) continue
    const fields = line.split('\t')
    const [endedAt = '', round = '', axis = '', task = '', result = '', took = ''] = fields
    if (fields.length !== 6 || !/^R\d+$/.test(round) || !axis || !task || !result || localStampMs(endedAt) === null) { rejected++; continue }
    const seconds = /^\d+s$/.test(took) ? Number(took.slice(0, -1)) : null
    rows.push({ endedAt, round, axis, result, seconds })
  }
  return { rows, rejected }
}

export function readPatrolProgress(patrolDir: string, axesPath: string, issues: { labels: string[][] | null; asOf: string }): { rounds: PatrolRound[]; progress: PatrolProgress } {
  const { rows, rejected } = roundRecords(patrolDir)
  let axes: string[] = []
  let known: string[] = []
  let lensInventory = false
  let areaInventory = false
  try { axes = readFileSync(axesPath, 'utf8').split('\n').filter((l) => l.includes('\t') && !l.startsWith('#')).map((l) => l.split('\t')[0]!); lensInventory = axes.length > 0 } catch { /* inventory unavailable */ }
  try { const labels: unknown = JSON.parse(readFileSync(join(patrolDir, 'labels-known.json'), 'utf8')); if (Array.isArray(labels)) { known = labels.filter((l): l is string => typeof l === 'string'); areaInventory = known.some((l) => l.startsWith('area:')) } } catch { /* inventory unavailable */ }
  const count = (label: string): number | null => issues.labels === null ? null : issues.labels.filter((ls) => ls.includes(label)).length
  const observed = issues.labels?.flat() ?? []
  const lenses = [...new Set([...axes, ...(rows ?? []).map((r) => r.axis), ...observed.filter((l) => l.startsWith('lens:')).map((l) => l.slice(5))])].sort()
  const areas = [...new Set([...known, ...observed].filter((l) => l.startsWith('area:')).map((l) => l.slice(5)))].sort()
  const newest = [...(rows ?? [])].reverse().sort((a, b) => (localStampMs(b.endedAt) ?? 0) - (localStampMs(a.endedAt) ?? 0))
  return {
    rounds: newest.slice(0, 8),
    progress: {
      records: rows === null ? null : rows.length, lensInventory, areaInventory, firstAt: newest.at(-1)?.endedAt ?? '', rejected,
      lenses: lenses.map((name) => ({ name, rounds: rows === null ? null : rows.filter((r) => r.axis === name).length, last: newest.find((r) => r.axis === name) ?? null, open: count('lens:' + name) })),
      areas: areas.map((name) => ({ name, open: count('area:' + name) })), issuesAt: issues.asOf,
    },
  }
}

/**
 * What the supervisor is doing, from its own last log line: `waiting: <why>`
 * (giving way before a round), `preempting …` (cancelling one for a user
 * task), `next round in Ns` (gap or backoff), a dispatched/adopted round.
 */
export function patrolPhase(service: string, round: string, roundAlive: boolean, log: string[]): Omit<PatrolStatus, 'rounds'> {
  const lines = log.map((line) => /^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (.*)$/.exec(line))
    .filter((match): match is RegExpExecArray => match !== null)
  const last = lines[lines.length - 1]
  const detail = last?.[2] ?? ''
  const base = { service: service || 'unknown', round, detail, untilMs: null as number | null }
  // No answer is not an answer of "stopped": only what systemctl actually said
  // (inactive / failed / …) is. An unanswered probe stays unknown (#2265).
  if (service === '') return { ...base, phase: 'unknown' }
  if (service !== 'active') return { ...base, phase: 'stopped' }
  if (round !== '' && roundAlive && !/^preempting /.test(detail)) return { ...base, phase: 'running' }
  if (last === undefined) return { ...base, phase: 'unknown' }
  if (/^(waiting: |preempting )/.test(detail)) return { ...base, phase: 'yielding' }
  const gap = /^next round in (\d+)s$/.exec(detail)
  if (gap) {
    const from = localStampMs(last[1])
    return { ...base, phase: 'waiting', untilMs: from === null ? null : from + Number(gap[1]) * 1000 }
  }
  return { ...base, phase: round !== '' ? 'running' : 'unknown' }
}

/** One full read. Throws only when the dispatch log directory itself is unreadable. */
type QueueRead = Omit<TaskQueueResult, 'status' | 'message' | 'refreshMs'>

/** sha256 of a file, 12 hex — the same hash the ops entry reports as its ops_version. */
export function fileVersion(path: string): string {
  if (path === '') return ''
  try { return createHash('sha256').update(readFileSync(path)).digest('hex').slice(0, 12) } catch { return '' }
}

type OpsList = {
  ops_version?: string; api?: number; fair_wait_sec?: number; runner?: { api?: number | null }
  agents?: Record<string, {
    holder?: { held?: boolean; id?: string | null; note?: string }
    queue?: Array<{ id: string; position: number; priority: number; protected: boolean; queued_at?: number }>
    quota?: { until: number; by: string } | null
  }>
}

/** The ops entry's `list`, or why it could not be read. */
async function readOps(config: Required<TaskQueueConfig>, deps: TaskQueueDeps): Promise<{ ops: OpsStatus; list: OpsList | null }> {
  const base: OpsStatus = {
    available: false, version: '', repoVersion: fileVersion(config.repoOpsPath), api: 0, runnerApi: 0, fairWaitSec: 0, error: '',
  }
  if (deps.runOps === undefined) return { ops: { ...base, error: 'no ops runner' }, list: null }
  if (!existsSync(config.opsPath)) return { ops: { ...base, error: `ops entry not installed at ${config.opsPath}` }, list: null }
  let r: OpsRun
  try {
    r = await deps.runOps(config.opsPath, ['list'], OPS_LIST_TIMEOUT_MS)
  } catch (cause) {
    const reason = cause instanceof Error ? cause.message : String(cause)
    return { ops: { ...base, error: `ops list failed: ${reason.slice(-300)}` }, list: null }
  }
  let list: OpsList | null = null
  try { list = JSON.parse(r.stdout) as OpsList } catch { list = null }
  if (r.code !== 0 || list === null) {
    const reason = r.failure ?? (r.code === 0 ? 'returned invalid JSON' : `exited ${r.code}`)
    const tail = r.stderr.trim().slice(-300)
    return { ops: { ...base, error: `ops list ${reason}${tail ? ': ' + tail : ''}` }, list: null }
  }
  return {
    ops: {
      ...base, available: true, version: list.ops_version ?? '', api: list.api ?? 0,
      runnerApi: list.runner?.api ?? 0, fairWaitSec: list.fair_wait_sec ?? 0,
    },
    list,
  }
}

/** What the stats surface asks for: a rolling window, a since-date, or every retained task. */
export type StatsOptions = {
  /** Rolling calendar days, today included. Ignored when `since` is set. */
  days?: number | null
  /** First day (YYYY-MM-DD); null/undefined with no days = every retained task. */
  since?: string | null
  /** Include patrol rounds (cmd_summary's `--all`). Default false. */
  patrol?: boolean
}

/** Local calendar day `days - 1` before `now`, YYYY-MM-DD: cmd_summary compares CREATED's date. */
export function sinceDay(days: number, now: number = Date.now()): string {
  const d = new Date(now)
  d.setDate(d.getDate() - (Math.max(1, days) - 1))
  const pad = (n: number): string => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/** cmd_summary's JSON: snake_case and nested maps, kept as the entry wrote them. */
type OpsSummary = {
  ok?: boolean
  error?: string
  since?: string | null
  patrol_included?: boolean
  agents?: Record<string, {
    tasks?: unknown; states?: unknown; outcomes?: unknown; live?: unknown
    tokens_total?: unknown; tokens_unknown?: unknown; cost_usd_estimate?: unknown
    cost_unpriced?: unknown; cost_no_run?: unknown; cost_free?: unknown
  }>
  /** Present only for a bounded --since window; old entries omit it. */
  daily?: unknown
}

const integerOf = (raw: unknown): number | null =>
  typeof raw === 'number' && Number.isInteger(raw) && raw >= 0 ? raw : null
const amountOf = (raw: unknown): number | null =>
  typeof raw === 'number' && Number.isFinite(raw) && raw >= 0 ? raw : null

/** `{"ok": 3, "failed": 1}` as a list; null when any count is not a non-negative integer. */
function statCounts(raw: unknown): StatCount[] | null {
  if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) return null
  const out: StatCount[] = []
  for (const [name, count] of Object.entries(raw as Record<string, unknown>)) {
    const n = integerOf(count)
    if (name === '' || n === null) return null
    out.push({ name, count: n })
  }
  return out
}

/**
 * The frozen-result summary, read through the same versioned ops entry as the queue (never
 * from session files: that is how cmd_summary avoids counting a continued session twice).
 * Never throws: a failed or unreadable answer is `available: false` with the reason, so the
 * surface can say "unknown" instead of drawing zeros.
 */
export async function readStats(config: Required<TaskQueueConfig>, deps: TaskQueueDeps, options: StatsOptions = {}): Promise<TaskStats> {
  const days = options.days ?? null
  const since = options.since !== undefined && options.since !== null
    ? options.since
    : days === null ? null : sinceDay(days)
  const patrolIncluded = options.patrol === true
  const base: TaskStats = {
    available: false, error: '', since, days, patrolIncluded, asOf: new Date().toISOString(), agents: [],
  }
  if (deps.runOps === undefined) return { ...base, error: 'no ops runner' }
  if (!existsSync(config.opsPath)) return { ...base, error: `ops entry not installed at ${config.opsPath}` }
  const args = ['summary', ...(since === null ? [] : ['--since', since]), ...(patrolIncluded ? ['--all'] : [])]
  let r: OpsRun
  try {
    r = await deps.runOps(config.opsPath, args, COMMAND_TIMEOUT_MS)
  } catch (cause) {
    return { ...base, error: cause instanceof Error ? cause.message : String(cause) }
  }
  let raw: OpsSummary
  try {
    raw = JSON.parse(r.stdout) as OpsSummary
  } catch {
    return { ...base, error: (r.stderr || r.stdout).trim().slice(-300) || `ops summary exited ${r.code}` }
  }
  if (r.code !== 0 || raw === null || raw.ok !== true) {
    return { ...base, error: (raw?.error ?? (r.stderr || r.stdout).trim()).slice(-300) || `ops summary exited ${r.code}` }
  }
  if (raw.agents === null || typeof raw.agents !== 'object' || Array.isArray(raw.agents)) {
    return { ...base, error: 'ops summary returned no agents' }
  }
  const agents: AgentStats[] = []
  for (const [agent, row] of Object.entries(raw.agents)) {
    const tasks = integerOf(row?.tasks)
    const live = integerOf(row?.live)
    const states = statCounts(row?.states)
    const outcomes = statCounts(row?.outcomes)
    const tokensTotal = integerOf(row?.tokens_total)
    const tokensUnknown = integerOf(row?.tokens_unknown)
    const costUsdEstimate = amountOf(row?.cost_usd_estimate)
    const costUnpriced = integerOf(row?.cost_unpriced)
    const costNoRun = row?.cost_no_run === undefined ? 0 : integerOf(row.cost_no_run)
    const costFree = integerOf(row?.cost_free)
    if ([tasks, live, tokensTotal, tokensUnknown, costUsdEstimate, costUnpriced, costNoRun, costFree].some((n) => n === null) || states === null || outcomes === null) {
      return { ...base, error: `ops summary returned an unreadable ${agent} row` }
    }
    agents.push({
      agent, tasks: tasks!, live: live!, states, outcomes,
      tokensTotal: tokensTotal!, tokensUnknown: tokensUnknown!,
      costUsdEstimate: costUsdEstimate!, costUnpriced: costUnpriced!, costNoRun: costNoRun!, costFree: costFree!,
    })
  }
  let daily: Record<string, Record<string, DailyStat>> | undefined
  if (raw.daily !== undefined) {
    if (raw.daily === null || typeof raw.daily !== 'object' || Array.isArray(raw.daily)) {
      return { ...base, error: 'ops summary returned an unreadable daily series' }
    }
    daily = {}
    for (const [date, agentsRaw] of Object.entries(raw.daily as Record<string, unknown>)) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || agentsRaw === null || typeof agentsRaw !== 'object' || Array.isArray(agentsRaw)) {
        return { ...base, error: `ops summary returned an unreadable daily row (${date})` }
      }
      const row: Record<string, DailyStat> = {}
      for (const [agent, statRaw] of Object.entries(agentsRaw as Record<string, unknown>)) {
        if (agent === '' || statRaw === null || typeof statRaw !== 'object' || Array.isArray(statRaw)) {
          return { ...base, error: `ops summary returned an unreadable daily row (${date} ${agent})` }
        }
        const day = statRaw as Record<string, unknown>
        const tasks = integerOf(day.tasks)
        const tokens = integerOf(day.tokens)
        const unknown = integerOf(day.unknown)
        if (tasks === null || tokens === null || unknown === null) {
          return { ...base, error: `ops summary returned an unreadable daily row (${date} ${agent})` }
        }
        row[agent] = { tasks, tokens, unknown }
      }
      daily[date] = row
    }
  }
  return {
    ...base, available: true,
    since: typeof raw.since === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(raw.since) ? raw.since : since,
    patrolIncluded: raw.patrol_included === true ? true : patrolIncluded,
    agents,
    ...(daily === undefined ? {} : { daily }),
  }
}

export async function readTaskQueue(config: Required<TaskQueueConfig>, deps: TaskQueueDeps): Promise<QueueRead> {
  const asOf = new Date().toISOString()
  const empty: PatrolStatus = { service: 'unknown', phase: 'unknown', round: '', detail: '', untilMs: null, rounds: [] }
  if (!existsSync(config.logDir)) {
    return { available: false, asOf, maxRunning: 0, slotLimits: [], running: 0, active: [], recent: [], pending: [], pendingTotal: 0, patrol: empty }
  }
  const noIssues = { labels: null, asOf: '' }
  const [activeIds, service, log, opsRead, issues] = await Promise.all([
    deps.activeTaskIds(), deps.patrolService(), deps.patrolLog(), readOps(config, deps),
    deps.patrolIssues?.().catch(() => noIssues) ?? noIssues,
  ])
  const alive = new Set(activeIds.filter((id) => existsSync(join(config.logDir, id))))
  // QUEUED_AT is the order tasks started waiting in (directory mtime is not: a task that was
  // written to later sorted after one that queued later, 2026-09-26); a task that has not
  // queued yet (starting, or a patrol round waiting for memory) falls back to its start stamp.
  const since = (task: DispatchTask): number => task.queuedAtMs ?? task.startedAtMs ?? Number.MAX_SAFE_INTEGER
  const active = [...alive].map((id) => readTask(config.logDir, id, true)).sort((a, b) => since(a) - since(b))
  const queues: AgentQueue[] = []
  for (const [agent, group] of Object.entries(opsRead.list?.agents ?? {})) {
    const order = (group.queue ?? []).map((row) => row.id)
    for (const row of group.queue ?? []) {
      const task = active.find((candidate) => candidate.id === row.id)
      if (task !== undefined) Object.assign(task, { position: row.position, protected: row.protected, priority: row.priority })
    }
    queues.push({
      agent, held: group.holder?.held === true, holder: group.holder?.id ?? '', order,
      holderNote: group.holder?.note ?? '',
      quotaUntilMs: group.quota ? group.quota.until * 1000 : null, quotaBy: group.quota?.by ?? '',
    })
  }
  active.sort((a, b) => since(a) - since(b))
  // Read every result stamp before capping. mtime can change on takeover or restoration;
  // preselecting by it can discard the most recently ended task (#2417).
  // Only read the heavy task/log details for the selected rows.
  const terminal = readdirSync(config.logDir, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && !alive.has(entry.name) && !entry.name.startsWith('patrol-'))
    .map((entry) => {
      const result = readEnvFile(join(config.logDir, entry.name, 'result.env'))
      const state = result.STATE ?? ''
      if (!['ok', 'partial', 'unverified', 'failed', 'blocked', 'timeout', 'quota', 'cancelled'].includes(state)) return null
      return {
        id: entry.name,
        at: localStampMs(result.UPDATED) ?? 0,
        finishedAtMs: epochMs(result.FINISHED_EPOCH),
        state,
        attention: result.ATTENTION ?? '',
        stage: result.STAGE ?? '',
      }
    })
    .filter((row): row is { id: string; at: number; finishedAtMs: number | null; state: string; attention: string; stage: string } => row !== null)
  const ended = terminal
    .slice()
    .sort((a, b) => b.at - a.at || a.id.localeCompare(b.id))
    .slice(0, config.recent)
    .map((row) => readTask(config.logDir, row.id, false))
  // The workbench's queue: the runner's own ATTENTION=person fact (or the same
  // legacy terminal states task_queue_ops.py summary folds into needs_person),
  // minus any task a continuation has already picked up. The child set is what
  // append/answer create (PARENT_TASK_ID / ANSWER_OF); answer.json covers a
  // resolved ask that started no continuation. This reads only meta.env files,
  // never prompts or sessions, and adds no storage.
  const childIds = new Set<string>()
  for (const entry of readdirSync(config.logDir, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue
    const meta = readEnvFile(join(config.logDir, entry.name, 'meta.env'))
    for (const key of ['PARENT_TASK_ID', 'ANSWER_OF']) {
      const parent = meta[key]
      if (parent !== undefined && parent !== '') childIds.add(parent)
    }
  }
  // Only a runner that wrote the structured end state can answer this. An
  // older task's empty ATTENTION plus a bare `partial` is history, not a
  // request: without the STAGE marker the legacy fallback would pour every
  // pre-api-5 task into the queue (62 on this host when it was first tried).
  const needsPerson = (row: { state: string; attention: string; stage: string }): boolean =>
    row.attention === 'person'
    || (row.attention === '' && row.stage !== '' && ['blocked', 'failed', 'timeout', 'quota', 'partial', 'unverified'].includes(row.state))
  // `needs-ack.json` is a legacy local dismissal: the UI no longer writes one
  // (approvals happen in the conversation), but an old marker still retires a
  // row so upgrading does not resurrect a task a person already dismissed.
  const pendingRows = terminal
    .filter((row) => needsPerson(row) && !childIds.has(row.id) && !existsSync(join(config.logDir, row.id, 'answer.json'))
      && !existsSync(join(config.logDir, row.id, 'needs-ack.json')))
    .sort((a, b) => (a.finishedAtMs ?? a.at) - (b.finishedAtMs ?? b.at) || a.id.localeCompare(b.id))
  const pending = pendingRows.slice(0, 100).map((row) => readTask(config.logDir, row.id, false))
  let round = ''
  try { round = readFileSync(join(config.patrolDir, 'current-round'), 'utf8').trim() } catch { /* no round */ }
  return {
    available: true,
    asOf,
    ...readLimits(config.limitsPath),
    opencodePool: readPool(config.limitsPath),
    running: active.filter((task) => task.slot !== '').length,
    active,
    recent: ended,
    pending,
    pendingTotal: pendingRows.length,
    patrol: { ...patrolPhase(service, round, alive.has(round), log), ...readPatrolProgress(config.patrolDir, join(config.limitsPath, '..', '..', 'clawock-patrol', 'axes.tsv'), issues) },
    queues,
    ops: opsRead.ops,
    logDir: config.logDir,
    statsApi: true,
  }
}


/** The three presets the workbench offers. They are not a second approval channel:
 * each one calls the dispatcher entry that already owns that step. */
export type WorkbenchAction = 'continue' | 'modify' | 'stop'

/** What `continue` says when the task left no ask block: resume its session and do the rest. */
export const WORKBENCH_CONTINUE_TEXT = '继续：按 NEEDS 里写的事项继续完成剩余工作；先核对当前真实状态（git/PR/CI/文件），复用已有产物，不要重复已完成的步骤。'
/** What `modify` says when the task left no ask block: talk before touching anything. */
export const WORKBENCH_MODIFY_TEXT = '需要修改：先说明你打算改什么、为什么，不要直接动手；等我确认后再继续。'

const WORKBENCH_ID = /^[a-z0-9][a-z0-9-]{0,80}$/

/** The exact argv (and stdin, when any) each preset runs. Exported so a test can pin the mapping. */
export function workbenchCommand(
  action: WorkbenchAction, id: string, question: { open: boolean; recommend: number },
): { args: string[]; stdin: string } | string {
  if (!WORKBENCH_ID.test(id)) return `not a task id: ${JSON.stringify(id)}`
  if (action === 'continue') {
    return question.open
      ? { args: ['answer', id, String(question.recommend + 1)], stdin: '' }
      : { args: ['append', id], stdin: WORKBENCH_CONTINUE_TEXT + '\n' }
  }
  if (action === 'modify') {
    return question.open
      ? { args: ['answer', id, '--text', WORKBENCH_MODIFY_TEXT], stdin: '' }
      : { args: ['append', id], stdin: WORKBENCH_MODIFY_TEXT + '\n' }
  }
  // Terminating a question resolves it without resuming; anything else is the
  // dispatcher's own stop. A stop on an ended task is refused by the ops entry;
  // that refusal is a failure with its real reason, never a silent success.
  return question.open
    ? { args: ['answer', id, '--resolve'], stdin: '' }
    : { args: ['cancel', id], stdin: '' }
}

export type WorkbenchActionRunner = (action: WorkbenchAction, id: string) => Promise<QueueActionResult>

/**
 * Run one preset through `dispatch.sh` (never through a new store or service).
 * Never throws: a missing entry, timeout or refusal is an in-band failure. The
 * 120 s bound covers `append` after an ended task, which dispatches the new
 * task synchronously before returning.
 */
export function createWorkbenchActionRunner(
  config: Pick<TaskQueueConfig, 'dispatchScriptPath' | 'logDir'> = {},
  deps: { spawn?: typeof spawn } = {},
): WorkbenchActionRunner {
  const script = expandHome(config.dispatchScriptPath ?? DEFAULT_DISPATCH_SCRIPT_PATH)
  const logDir = expandHome(config.logDir ?? DEFAULT_DISPATCH_LOG_DIR)
  const run = deps.spawn ?? spawn
  return async (action, id) => {
    const fail = (code: number, message: string): QueueActionResult => ({ ok: false, code, action, id, message, detail: '' })
    if (!['continue', 'modify', 'stop'].includes(action)) return fail(2, `unknown workbench action ${JSON.stringify(action)}`)
    const question = openQuestion(join(logDir, id))
    const command = workbenchCommand(action, id, question)
    if (typeof command === 'string') return fail(2, command)
    if (!existsSync(script)) return fail(-1, `dispatch entry not installed at ${script}`)
    return await new Promise<QueueActionResult>((resolve) => {
      let stdout = ''
      let stderr = ''
      let settled = false
      const finish = (code: number): void => {
        if (settled) return
        settled = true
        const lines = (stdout + '\n' + stderr).split('\n').map((line) => line.trim()).filter((line) => line !== '')
        const text = lines[lines.length - 1] ?? ''
        resolve({ ok: code === 0, code, action, id, message: text, detail: stdout.trim() })
      }
      const child = run(script, command.args, { cwd: homedir(), env: process.env })
      const timer = setTimeout(() => {
        try { child.kill('SIGTERM') } catch { /* already gone */ }
        finish(-1)
      }, 120000)
      child.stdout?.on('data', (chunk: Buffer) => { stdout += chunk.toString('utf8') })
      child.stderr?.on('data', (chunk: Buffer) => { stderr += chunk.toString('utf8') })
      child.on('error', () => { clearTimeout(timer); finish(-1) })
      child.on('close', (code: number | null) => { clearTimeout(timer); finish(code ?? -1) })
      if (command.stdin !== '' && child.stdin !== null) {
        child.stdin.end(command.stdin)
      } else {
        child.stdin?.end()
      }
    })
  }
}

export type TaskQueueService = {
  get(force: boolean): Promise<TaskQueueResult>
  /** Frozen-result totals for one window; independent of get()'s cache, never throws. */
  stats(options?: StatsOptions): Promise<TaskStats>
  /** Forget the cached read: the next get() reads the files again (after a write). */
  invalidate(): void
}

/** TTL cache + in-flight join + stale-on-failure, the balance services' cadence shell in miniature. */
export function createTaskQueueService(config: TaskQueueConfig = {}, deps: TaskQueueDeps = systemDeps): TaskQueueService {
  const resolved: Required<TaskQueueConfig> = {
    logDir: expandHome(config.logDir ?? DEFAULT_DISPATCH_LOG_DIR),
    limitsPath: expandHome(config.limitsPath ?? DEFAULT_DISPATCH_LIMITS_PATH),
    patrolDir: expandHome(config.patrolDir ?? DEFAULT_PATROL_STATE_DIR),
    refreshMs: config.refreshMs ?? DEFAULT_TASK_QUEUE_REFRESH_MS,
    recent: config.recent ?? DEFAULT_TASK_QUEUE_RECENT,
    opsPath: expandHome(config.opsPath ?? DEFAULT_TASK_QUEUE_OPS_PATH),
    repoOpsPath: config.repoOpsPath ?? '',
    dispatchScriptPath: expandHome(config.dispatchScriptPath ?? DEFAULT_DISPATCH_SCRIPT_PATH),
  }
  let last: QueueRead | null = null
  let fetchedAt = 0
  // The last read's failure, cleared only by a successful one: `fetchedAt`
  // dates the last SUCCESS, so a poll inside the TTL after a failed forced
  // refresh would otherwise answer 'cached' (the balance services' #1546).
  let lastError: string | null = null
  let inFlight: Promise<TaskQueueResult> | null = null
  const answer = (status: TaskQueueResult['status'], message: string | null): TaskQueueResult => ({
    available: false, asOf: '', maxRunning: 0, slotLimits: [], running: 0, active: [], recent: [],
    patrol: { service: 'unknown', phase: 'unknown', round: '', detail: '', untilMs: null, rounds: [] },
    ...(last ?? {}),
    status,
    message,
    refreshMs: resolved.refreshMs,
  })
  const exec = async (): Promise<TaskQueueResult> => {
    try {
      last = await readTaskQueue(resolved, deps)
      fetchedAt = Date.now()
      lastError = null
      return answer('fresh', null)
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : String(cause)
      if (last !== null) lastError = message
      return answer(last !== null ? 'stale' : 'failed', message)
    }
  }
  return {
    invalidate(): void { fetchedAt = 0 },
    async stats(options: StatsOptions = {}): Promise<TaskStats> {
      return readStats(resolved, deps, options)
    },
    async get(force: boolean): Promise<TaskQueueResult> {
      if (!force && last !== null && Date.now() - fetchedAt < TTL_MS) {
        return lastError !== null ? answer('stale', lastError) : answer('cached', null)
      }
      if (inFlight !== null) return inFlight
      inFlight = exec()
      try { return await inFlight } finally { inFlight = null }
    },
  }
}


// ---------------------------------------------------------------------------
// Writes: one door, the versioned ops entry.
// ---------------------------------------------------------------------------

/** The actions the chip may run, and how each maps onto the ops entry's arguments. */
export const QUEUE_ACTIONS = ['cancel', 'priority', 'model', 'choices', 'retry', 'wrapup', 'log',
  'brief', 'usage', 'deadline', 'attempts', 'resumes', 'ack'] as const
/** The actions that only read: never deduplicated as a double click, never invalidate the queue read. */
const READ_ACTIONS: readonly string[] = ['choices', 'log', 'brief', 'usage']
export type QueueAction = typeof QUEUE_ACTIONS[number]

const TASK_ID = /^[a-z0-9][a-z0-9-]{0,80}$/
const PRIORITY_ARG = /^(top|up|down|reset|-?\d{1,2})$/
const MODEL_TOKEN = /^[A-Za-z0-9._/:@-]{1,120}$/
const DEADLINE_ARG = /^(\+\d{1,3}[hm]|\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?|reset)$/
const COUNT_ARG = /^(\d{1,2}|reset)$/
/** Queued, not interrupting: the task finishes its current step, then lands what it has. */
export const WRAPUP_TEXT = '请体面收尾：不要再开新的工作。把已经完成的部分提交/推送（按原任务的流程），' +
  '写清楚做了什么、没做什么和下一步，然后输出 STATUS 行（没做完就是 STATUS: PARTIAL）。'

/** The ops arguments for one chip action, or why the input is refused before anything runs. */
export function opsArgsFor(action: string, id: string, arg: string): string[] | string {
  if (!(QUEUE_ACTIONS as readonly string[]).includes(action)) return `unknown action ${JSON.stringify(action)}`
  if (!TASK_ID.test(id)) return `not a task id: ${JSON.stringify(id)}`
  switch (action as QueueAction) {
    case 'priority':
      return PRIORITY_ARG.test(arg) ? ['priority', id, arg] : `priority takes top, up, down, reset or an integer (got ${JSON.stringify(arg)})`
    case 'model': {
      const [model = '', effort = 'keep'] = arg.split('|')
      if (!MODEL_TOKEN.test(model) || !MODEL_TOKEN.test(effort)) return `model takes "<model|keep|default>|<effort|keep|default>" (got ${JSON.stringify(arg)})`
      return ['model', id, model, effort]
    }
    case 'wrapup': return ['append', id, '--queue', '--text', WRAPUP_TEXT]
    case 'log': return ['log', id, '--lines', '80']
    case 'deadline':
      return DEADLINE_ARG.test(arg) ? ['deadline', id, arg] : `deadline takes +Nh, +Nm, "YYYY-MM-DD HH:MM" or reset (got ${JSON.stringify(arg)})`
    case 'attempts':
    case 'resumes':
      return COUNT_ARG.test(arg) ? [action, id, arg] : `${action} takes an integer or reset (got ${JSON.stringify(arg)})`
    default: return [action, id]
  }
}

const ACTION_TIMEOUT_MS = 30000
/** A second identical write inside this window returns the first one's answer (a double click). */
const REPEAT_WINDOW_MS = 2000

export type QueueActionRunner = (action: string, id: string, arg: string) => Promise<QueueActionResult>

/**
 * The chip's write path: validate, then run the ops entry with --source ui.
 * Identical calls in flight share one run, and a repeat within 2 s gets the
 * same answer, so a double click can never cancel or reorder twice (the ops
 * entry also serialises writes per task and treats a repeat cancel as a no-op).
 * Never throws: every failure is an in-band `{ ok: false, code, message }`.
 */
export function createQueueActionRunner(config: TaskQueueConfig = {}, deps: Pick<TaskQueueDeps, 'runOps'> = systemDeps,
  onWrite: () => void = () => {}): QueueActionRunner {
  const opsPath = expandHome(config.opsPath ?? DEFAULT_TASK_QUEUE_OPS_PATH)
  const inFlight = new Map<string, Promise<QueueActionResult>>()
  const recent = new Map<string, { at: number; result: QueueActionResult }>()
  const exec = async (action: string, id: string, args: string[]): Promise<QueueActionResult> => {
    const fail = (code: number, message: string): QueueActionResult => ({ ok: false, code, action, id, message, detail: '' })
    if (deps.runOps === undefined) return fail(-1, 'no ops runner')
    if (!existsSync(opsPath)) return fail(-1, `ops entry not installed at ${opsPath} (ops/host/install_task_queue_ops.sh)`)
    const r = await deps.runOps(opsPath, ['--source', 'ui', ...args], ACTION_TIMEOUT_MS)
    type Answer = { ok?: boolean; error?: string; message?: string }
    const answer = ((): Answer | null => { try { return JSON.parse(r.stdout) as Answer } catch { return null } })()
    if (answer === null) return fail(r.code === 0 ? -1 : r.code, (r.stderr || r.stdout).trim().slice(-300) || `ops entry exited ${r.code}`)
    const ok = r.code === 0 && answer.ok === true
    return { ok, code: r.code, action, id, message: (ok ? answer.message : answer.error ?? answer.message) ?? '', detail: r.stdout.trim() }
  }
  return async (action, id, arg) => {
    const args = opsArgsFor(action, id, arg)
    if (typeof args === 'string') return { ok: false, code: 2, action, id, message: args, detail: '' }
    const key = [action, id, arg].join('\u0000')
    const read = READ_ACTIONS.includes(action)
    const last = recent.get(key)
    if (!read && last !== undefined && Date.now() - last.at < REPEAT_WINDOW_MS) return last.result
    const pending = inFlight.get(key)
    if (pending !== undefined) return pending
    const job = exec(action, id, args).then((result) => {
      if (!read) { recent.set(key, { at: Date.now(), result }); onWrite() }
      return result
    }).finally(() => { inFlight.delete(key) })
    inFlight.set(key, job)
    return job
  }
}
