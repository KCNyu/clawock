/**
 * What feeds the task chip's provider panel, assembled once for every host that
 * shows it: the balance services in display order, and the task queue reader's
 * configuration. The dsh gateway (index.ts) serves these to the sidebar; the
 * OpenClaw `/dispatch-list` command (chat.ts) reads the same services in
 * its own process. Neither host builds its own list of providers or paths.
 */
import { execFile } from 'node:child_process'
import { existsSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { promisify } from 'node:util'
import type { BalanceResult, BalanceSnapshot, BalancesResult } from './types.ts'
import {
  createBalanceService,
  createClaudeService,
  createCodexService,
  createMinimaxService,
  quotaIsLow,
  readLastGood,
  writeLastGood,
  type BalanceCredentials,
  type BalanceService,
} from './balance.ts'
import type { TaskQueueConfig } from './taskqueue.ts'

/**
 * Row-level config the profile patch may set (see cordis.patch.yml).
 */
export interface ClawockStudioConfig {
  /** DeepSeek upstream root for the balance chip; /user/balance is appended. */
  balanceBaseUrl?: string
  /** Red-dot threshold in the displayed entry's currency (CNY/USD units). */
  balanceThreshold?: number
  /** Suggested client poll interval in ms. */
  balanceRefreshMs?: number
  /** MiniMax upstream root; /v1/token_plan/remains is appended. */
  minimaxBaseUrl?: string
  /** Credentials seam reference for the MiniMax key (env fallback same name). */
  minimaxKeyRef?: string
  /**
   * Red dot watermark in REMAINING terms: warn when MiniMax windows'
   * remaining percent falls to/below this (default 20 = ≥80% used). The
   * chip displays used percent; this field's meaning is unchanged.
   */
  minimaxLowPct?: number
  /** openclaw gateway config fallback for provider keys (models.providers.*). */
  minimaxOpenclawConfigPath?: string
  /** Claude Code OAuth credentials file (claudeAiOauth.accessToken). */
  claudeCredentialsPath?: string
  /** The undocumented /api/oauth/usage endpoint; overridable for tests. */
  claudeUsageUrl?: string
  /**
   * Red dot watermark in REMAINING terms for the Claude session window
   * (default 20 = ≥80% used); displayed number is used percent.
   */
  claudeLowPct?: number
  /** Codex CLI executable used for the official app-server quota RPC. */
  codexCommand?: string
  /** Red dot watermark in REMAINING terms (default 20 = >=80% used). */
  codexLowPct?: number
  /** Codex app-server polling/cache cadence in ms (default 5 minutes). */
  codexRefreshMs?: number
  /**
   * agent-dispatch task directories (default ~/logs/agent-dispatch). The task
   * chip exists only where this directory does.
   */
  dispatchLogDir?: string
  /** The dispatcher's shared slot policy (default ~/tools/agent-dispatch/limits.env). */
  dispatchLimitsPath?: string
  /** clawock-patrol state: current-round, rounds.tsv (default ~/logs/clawock-patrol). */
  patrolStateDir?: string
  /** Suggested client poll interval for the task chip in ms (default 15s). */
  taskQueueRefreshMs?: number
  /** How many recently ended tasks the chip lists (default 5). */
  taskQueueRecent?: number
  /**
   * The versioned queue ops entry every chip write goes through (default
   * ~/tools/agent-dispatch/task_queue_ops.py, installed by
   * ops/host/install_task_queue_ops.sh). Its hash is compared with the
   * workspace's ops/host/task_queue_ops.py so skew shows on the chip.
   */
  taskQueueOpsPath?: string
  /**
   * The dispatcher entry the workbench's continue/modify/stop presets run
   * (default ~/tools/agent-dispatch/dispatch.sh). Those three call `answer`,
   * `append` and `cancel` — the existing paths — rather than a new channel.
   */
  dispatchScriptPath?: string
}

const agyQuotaPath = (): string =>
  process.env.AGENT_DISPATCH_QUOTA_SCRIPT ?? join(homedir(), 'tools', 'agent-dispatch', 'quota.mjs')

function createAgyService(
  _deps: { credentials: BalanceCredentials },
  _config: ClawockStudioConfig,
  lastGoodPath?: string,
): BalanceService {
  let snapshot: BalanceSnapshot | null = null
  const recall = (): void => {
    if (lastGoodPath === undefined) return
    const kept = readLastGood(lastGoodPath)
    if (kept === null) return
    const at = Date.parse(kept.asOf)
    if (at > Date.now() || (snapshot !== null && at <= Date.parse(snapshot.asOf))) return
    snapshot = kept
  }
  return {
    async get(force) {
      recall()
      try {
        const args = [agyQuotaPath(), 'agy', '--json']
        if (force) args.push('--refresh')
        const { stdout } = await promisify(execFile)(process.execPath, args, { timeout: 16_000 })
        const result = JSON.parse(stdout) as BalanceResult
        if ((result.status === 'fresh' || result.status === 'cached') && result.snapshot !== null) {
          snapshot = result.snapshot
          if (lastGoodPath !== undefined) writeLastGood(lastGoodPath, result.snapshot)
          return result
        }
        if (result.status === 'stale' && result.snapshot !== null) {
          if (snapshot === null || Date.parse(result.snapshot.asOf) >= Date.parse(snapshot.asOf)) {
            snapshot = result.snapshot
          }
          return result
        }
        if (result.snapshot === null && snapshot !== null) {
          const threshold = typeof result.threshold === 'number' && isFinite(result.threshold) ? result.threshold : 20
          return {
            ...result,
            snapshot,
            status: 'stale',
            low: quotaIsLow(snapshot, threshold),
          }
        }
        return result
      } catch {
        const threshold = 20
        return {
          configured: true,
          snapshot,
          status: snapshot !== null ? 'stale' : 'failed',
          low: snapshot !== null ? quotaIsLow(snapshot, threshold) : false,
          message: '读取 Gemini 周额度失败',
          threshold,
          refreshMs: 90_000,
        }
      }
    },
  }
}

/**
 * The providers the balance chip lists, in display order. Adding one is one
 * row here plus its service in balance.ts — the gateway method below iterates
 * this table instead of naming each provider in four places (#1480 had to
 * touch the service map, the Promise.all, the row list and the refresh min).
 */
export const BALANCE_PROVIDERS: readonly {
  id: string
  label: string
  create(deps: { credentials: BalanceCredentials }, config: ClawockStudioConfig, lastGoodPath: string): BalanceService
}[] = [
  {
    id: 'deepseek',
    label: 'DeepSeek',
    create: (deps, config, lastGoodPath) => createBalanceService(deps, {
      baseUrl: config.balanceBaseUrl, threshold: config.balanceThreshold, refreshMs: config.balanceRefreshMs, lastGoodPath,
    }),
  },
  {
    id: 'minimax',
    label: 'MiniMax',
    create: (deps, config, lastGoodPath) => createMinimaxService(deps, {
      lastGoodPath,
      baseUrl: config.minimaxBaseUrl,
      keyRef: config.minimaxKeyRef,
      lowPct: config.minimaxLowPct,
      openclawConfigPath: config.minimaxOpenclawConfigPath,
    }),
  },
  {
    id: 'claude',
    label: 'Claude',
    create: (deps, config, lastGoodPath) => createClaudeService(deps, {
      credentialsPath: config.claudeCredentialsPath, usageUrl: config.claudeUsageUrl, lowPct: config.claudeLowPct, lastGoodPath,
    }),
  },
  {
    id: 'codex',
    label: 'Codex',
    create: (deps, config, lastGoodPath) => createCodexService(deps, {
      command: config.codexCommand, lowPct: config.codexLowPct, refreshMs: config.codexRefreshMs, lastGoodPath,
    }),
  },
  { id: 'agy', label: 'Antigravity', create: createAgyService },
]

/**
 * Where each provider's last good reading is kept between processes (one file per provider,
 * no secrets in it). Both hosts of the panel resolve the same directory, so the OpenClaw
 * command falls back on what the dsh gateway last read and the other way round.
 * `CLAWOCK_DSH_STATE_DIR` moves it (the spec points it at a temp dir).
 */
const balanceStateDir = (): string =>
  process.env.CLAWOCK_DSH_STATE_DIR || join(homedir(), '.cache', 'clawock-dsh')

/** Every provider's balance, read together (each service keeps its own cache and TTL). */
export type BalanceReader = { get(force: boolean): Promise<BalancesResult> }

export function createBalanceReader(credentials: BalanceCredentials, config: ClawockStudioConfig): BalanceReader {
  const dir = balanceStateDir()
  const providers = BALANCE_PROVIDERS.filter((provider) => provider.id !== 'agy' || existsSync(agyQuotaPath()))
  const services = providers.map((provider) => provider.create({ credentials }, config, join(dir, `balance-${provider.id}.json`)))
  return {
    async get(force) {
      const results = await Promise.all(services.map((service) => service.get(force)))
      return {
        providers: providers.map((provider, i) => ({ provider: provider.id, label: provider.label, result: results[i]! })),
        refreshMs: Math.min(...results.map((result) => result.refreshMs)),
      }
    },
  }
}

/** The task queue reader's (and write door's) configuration; `workspace` holds the repository's copy of the ops entry. */
export function taskQueueConfig(config: ClawockStudioConfig, workspace: string): TaskQueueConfig {
  return {
    logDir: config.dispatchLogDir,
    limitsPath: config.dispatchLimitsPath,
    patrolDir: config.patrolStateDir,
    refreshMs: config.taskQueueRefreshMs,
    recent: config.taskQueueRecent,
    opsPath: config.taskQueueOpsPath,
    dispatchScriptPath: config.dispatchScriptPath,
    repoOpsPath: join(workspace, 'ops', 'host', 'task_queue_ops.py'),
  }
}
