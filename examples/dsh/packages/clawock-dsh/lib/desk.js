import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";
import { createBalanceService, createClaudeService, createCodexService, createMinimaxService, quotaIsLow, readLastGood, writeLastGood } from "./balance.js";
// src/desk.ts
/**
* What feeds the task chip's provider panel, assembled once for every host that
* shows it: the balance services in display order, and the task queue reader's
* configuration. The dsh gateway (index.ts) serves these to the sidebar; the
* OpenClaw `/dispatch-list` command (chat.ts) reads the same services in
* its own process. Neither host builds its own list of providers or paths.
*/
const agyQuotaPath = () => process.env.AGENT_DISPATCH_QUOTA_SCRIPT ?? join(homedir(), "tools", "agent-dispatch", "quota.mjs");
function createAgyService(_deps, _config, lastGoodPath) {
	let snapshot = null;
	const recall = () => {
		if (lastGoodPath === void 0) return;
		const kept = readLastGood(lastGoodPath);
		if (kept === null) return;
		const at = Date.parse(kept.asOf);
		if (at > Date.now() || snapshot !== null && at <= Date.parse(snapshot.asOf)) return;
		snapshot = kept;
	};
	return { async get(force) {
		recall();
		try {
			const args = [
				agyQuotaPath(),
				"agy",
				"--json"
			];
			if (force) args.push("--refresh");
			const { stdout } = await promisify(execFile)(process.execPath, args, { timeout: 16e3 });
			const result = JSON.parse(stdout);
			if ((result.status === "fresh" || result.status === "cached") && result.snapshot !== null) {
				snapshot = result.snapshot;
				if (lastGoodPath !== void 0) writeLastGood(lastGoodPath, result.snapshot);
				return result;
			}
			if (result.status === "stale" && result.snapshot !== null) {
				if (snapshot === null || Date.parse(result.snapshot.asOf) >= Date.parse(snapshot.asOf)) snapshot = result.snapshot;
				return result;
			}
			if (result.snapshot === null && snapshot !== null) {
				const threshold = typeof result.threshold === "number" && isFinite(result.threshold) ? result.threshold : 20;
				return {
					...result,
					snapshot,
					status: "stale",
					low: quotaIsLow(snapshot, threshold)
				};
			}
			return result;
		} catch {
			const threshold = 20;
			return {
				configured: true,
				snapshot,
				status: snapshot !== null ? "stale" : "failed",
				low: snapshot !== null ? quotaIsLow(snapshot, threshold) : false,
				message: "读取 Gemini 周额度失败",
				threshold,
				refreshMs: 9e4
			};
		}
	} };
}
/**
* The providers the balance chip lists, in display order. Adding one is one
* row here plus its service in balance.ts — the gateway method below iterates
* this table instead of naming each provider in four places (#1480 had to
* touch the service map, the Promise.all, the row list and the refresh min).
*/
const BALANCE_PROVIDERS = [
	{
		id: "deepseek",
		label: "DeepSeek",
		create: (deps, config, lastGoodPath) => createBalanceService(deps, {
			baseUrl: config.balanceBaseUrl,
			threshold: config.balanceThreshold,
			refreshMs: config.balanceRefreshMs,
			lastGoodPath
		})
	},
	{
		id: "minimax",
		label: "MiniMax",
		create: (deps, config, lastGoodPath) => createMinimaxService(deps, {
			lastGoodPath,
			baseUrl: config.minimaxBaseUrl,
			keyRef: config.minimaxKeyRef,
			lowPct: config.minimaxLowPct,
			openclawConfigPath: config.minimaxOpenclawConfigPath
		})
	},
	{
		id: "claude",
		label: "Claude",
		create: (deps, config, lastGoodPath) => createClaudeService(deps, {
			credentialsPath: config.claudeCredentialsPath,
			usageUrl: config.claudeUsageUrl,
			lowPct: config.claudeLowPct,
			lastGoodPath
		})
	},
	{
		id: "codex",
		label: "Codex",
		create: (deps, config, lastGoodPath) => createCodexService(deps, {
			command: config.codexCommand,
			lowPct: config.codexLowPct,
			refreshMs: config.codexRefreshMs,
			lastGoodPath
		})
	},
	{
		id: "agy",
		label: "Antigravity",
		create: createAgyService
	}
];
/**
* Where each provider's last good reading is kept between processes (one file per provider,
* no secrets in it). Both hosts of the panel resolve the same directory, so the OpenClaw
* command falls back on what the dsh gateway last read and the other way round.
* `CLAWOCK_DSH_STATE_DIR` moves it (the spec points it at a temp dir).
*/
const balanceStateDir = () => process.env.CLAWOCK_DSH_STATE_DIR || join(homedir(), ".cache", "clawock-dsh");
function createBalanceReader(credentials, config) {
	const dir = balanceStateDir();
	const providers = BALANCE_PROVIDERS.filter((provider) => provider.id !== "agy" || existsSync(agyQuotaPath()));
	const services = providers.map((provider) => provider.create({ credentials }, config, join(dir, `balance-${provider.id}.json`)));
	return { async get(force) {
		const results = await Promise.all(services.map((service) => service.get(force)));
		return {
			providers: providers.map((provider, i) => ({
				provider: provider.id,
				label: provider.label,
				result: results[i]
			})),
			refreshMs: Math.min(...results.map((result) => result.refreshMs))
		};
	} };
}
/** The task queue reader's (and write door's) configuration; `workspace` holds the repository's copy of the ops entry. */
function taskQueueConfig(config, workspace) {
	return {
		logDir: config.dispatchLogDir,
		limitsPath: config.dispatchLimitsPath,
		patrolDir: config.patrolStateDir,
		refreshMs: config.taskQueueRefreshMs,
		recent: config.taskQueueRecent,
		opsPath: config.taskQueueOpsPath,
		dispatchScriptPath: config.dispatchScriptPath,
		repoOpsPath: join(workspace, "ops", "host", "task_queue_ops.py")
	};
}
export { taskQueueConfig as n, createBalanceReader as t };
