import { execFile, spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { closeSync, existsSync, fstatSync, openSync, readFileSync, readSync, readdirSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { expandHome } from "./balance.js";
// src/taskqueue.ts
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
const DEFAULT_DISPATCH_LOG_DIR = join(homedir(), "logs", "agent-dispatch");
const DEFAULT_DISPATCH_LIMITS_PATH = join(homedir(), "tools", "agent-dispatch", "limits.env");
const DEFAULT_PATROL_STATE_DIR = join(homedir(), "logs", "clawock-patrol");
const DEFAULT_TASK_QUEUE_OPS_PATH = join(homedir(), "tools", "agent-dispatch", "task_queue_ops.py");
/** The dispatcher's public entry: the one existing door for answer/append/cancel. */
const DEFAULT_DISPATCH_SCRIPT_PATH = join(homedir(), "tools", "agent-dispatch", "dispatch.sh");
const DEFAULT_TASK_QUEUE_REFRESH_MS = 15e3;
const DEFAULT_TASK_QUEUE_RECENT = 5;
/** Host-side cache: every open tab polls, the files are read once per window. */
const TTL_MS = 5e3;
const COMMAND_TIMEOUT_MS = 5e3;
const OPS_LIST_TIMEOUT_MS = 8e3;
/** The chip's stats fold: the last seven local calendar days, today included. */
const DEFAULT_STATS_DAYS = 7;
/** How much of a run log's end is read: every line the queue shows sits in its last few KB. */
const LOG_TAIL_BYTES = 65536;
/** The detail panel's cap on the closing report (the runner already keeps only six lines). */
const SUMMARY_MAX_CHARS = 800;
const PATROL_UNIT = "clawock-patrol";
function runOpsProcess(opsPath, args, timeoutMs) {
	return new Promise((resolve) => {
		execFile("python3", [
			opsPath,
			"--json",
			...args
		], {
			timeout: timeoutMs,
			maxBuffer: 4 << 20
		}, (error, stdout, stderr) => {
			const code = error === null ? 0 : typeof error.code === "number" ? error.code : -1;
			const failure = typeof error?.code === "string" ? `python3 ${error.code}` : error?.killed ? `timed out after ${timeoutMs} ms` : error?.signal ? `terminated by ${error.signal}` : void 0;
			resolve({
				code,
				stdout: String(stdout ?? ""),
				stderr: String(stderr ?? ""),
				failure
			});
		});
	});
}
/**
* A command's stdout, and why it could not be asked when it could not.
*
* `failed` only when the command errored AND said nothing: `systemctl
* is-active` exits 3 for an inactive unit and still prints the answer. A
* swallowed error used to read as an empty answer — no live tasks, patrol
* stopped — on a payload that still said the queue was available (#2265).
*/
function run(command, args) {
	return new Promise((resolve) => {
		execFile(command, args, { timeout: COMMAND_TIMEOUT_MS }, (error, stdout) => {
			const out = String(stdout ?? "");
			resolve({
				out,
				failed: error !== null && out.trim() === "" ? error.message || "command failed" : null
			});
		});
	});
}
let issueFetchedAt = 0;
let issueCache = null;
const systemDeps = {
	async activeTaskIds() {
		const { out, failed } = await run("systemctl", [
			"list-units",
			"agent-dispatch-*",
			"--state=active",
			"--no-legend",
			"--plain"
		]);
		if (failed !== null) throw new Error("systemctl list-units: " + failed);
		return out.split("\n").map((line) => line.trim().split(/\s+/)[0] ?? "").filter((unit) => unit.startsWith("agent-dispatch-") && unit.endsWith(".service")).map((unit) => unit.slice(15, -8));
	},
	async patrolService() {
		return (await run("systemctl", ["is-active", PATROL_UNIT])).out.trim();
	},
	async patrolLog() {
		const { out } = await run("journalctl", [
			"-u",
			PATROL_UNIT,
			"-n",
			"12",
			"-o",
			"cat",
			"--no-pager"
		]);
		return out.split("\n").filter((line) => line.trim() !== "");
	},
	async patrolIssues() {
		const now = Date.now();
		if (issueCache !== null && now - issueFetchedAt < 3e5) return issueCache;
		const { out, failed } = await new Promise((resolve) => {
			execFile("gh", [
				"issue",
				"list",
				"-R",
				"KCNyu/clawock",
				"--label",
				"patrol",
				"--state",
				"open",
				"--limit",
				"1000",
				"--json",
				"labels"
			], {
				timeout: COMMAND_TIMEOUT_MS,
				maxBuffer: 4 << 20
			}, (error, stdout) => resolve({
				out: String(stdout ?? ""),
				failed: error === null ? null : error.message
			}));
		});
		try {
			const rows = JSON.parse(out);
			if (failed !== null || !Array.isArray(rows) || rows.length >= 1e3 || rows.some((r) => !Array.isArray(r.labels) || r.labels.some((l) => typeof l.name !== "string"))) throw new Error("incomplete labels");
			issueCache = {
				labels: rows.map((r) => r.labels.map((l) => l.name)),
				asOf: new Date(now).toISOString()
			};
		} catch (cause) {
			throw new Error("gh patrol issues: " + (failed ?? String(cause)));
		}
		issueFetchedAt = now;
		return issueCache;
	},
	runOps: runOpsProcess
};
/** One `printf %q` value: '' / $'…' / backslash escapes. */
function unquoteShell(raw) {
	if (raw === "''") return "";
	if (raw.startsWith("$'") && raw.endsWith("'")) return raw.slice(2, -1).replace(/\\(.)/g, (_, c) => ({
		n: "\n",
		t: "	"
	})[c] ?? c);
	if (raw.length >= 2 && raw.startsWith("'") && raw.endsWith("'")) return raw.slice(1, -1);
	return raw.replace(/\\(.)/g, "$1");
}
/** KEY=value lines as the runner writes them; unreadable file → {}. */
function readEnvFile(path) {
	let text;
	try {
		text = readFileSync(path, "utf8");
	} catch {
		return {};
	}
	const out = {};
	for (const line of text.split("\n")) {
		const match = /^([A-Z_][A-Z0-9_]*)=(.*)$/.exec(line);
		if (match) out[match[1]] = unquoteShell(match[2]);
	}
	return out;
}
/** `2026-09-23 02:54:09` in the writer's local time (the runner and dsh share this host's zone). */
function localStampMs(stamp) {
	const match = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})$/.exec((stamp ?? "").trim());
	if (!match) return null;
	const [, y, mo, d, h, mi, s] = match.map(Number);
	if (mo < 1 || mo > 12 || d < 1 || d > 31 || h > 23 || mi > 59 || s > 59) return null;
	const dt = new Date(y, mo - 1, d, h, mi, s);
	if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d || dt.getHours() !== h || dt.getMinutes() !== mi || dt.getSeconds() !== s) return null;
	return dt.getTime();
}
/** The end of a task's run.log (a cut first line dropped); '' when there is none. */
function logTail(dir) {
	let fd;
	try {
		fd = openSync(join(dir, "run.log"), "r");
	} catch {
		return "";
	}
	try {
		const size = fstatSync(fd).size;
		const start = Math.max(0, size - LOG_TAIL_BYTES);
		const buffer = Buffer.alloc(size - start);
		readSync(fd, buffer, 0, buffer.length, start);
		const text = buffer.toString("utf8");
		return start === 0 ? text : text.slice(text.indexOf("\n") + 1);
	} catch {
		return "";
	} finally {
		closeSync(fd);
	}
}
/** When a quota/retry wait ends: the last `sleeping until` line of the run log. */
function wakeAt(log) {
	const matches = [...log.matchAll(/sleeping until (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})/g)];
	const last = matches[matches.length - 1];
	return last === void 0 ? null : localStampMs(last[1]);
}
/**
* The agent's closing words: the last run of `final | ` lines the runner
* echoes after an attempt (its final report's tail, already redacted), minus
* blank lines and the STATUS line the outcome field carries anyway.
*/
function finalSummary(log) {
	const lines = log.split("\n");
	const isFinal = (line) => /^final \|( |$)/.test(line);
	let end = lines.length - 1;
	while (end >= 0 && !isFinal(lines[end])) end -= 1;
	if (end < 0) return "";
	let start = end;
	while (start > 0 && isFinal(lines[start - 1])) start -= 1;
	return lines.slice(start, end + 1).map((line) => line.replace(/^final \| ?/, "").trimEnd()).filter((line) => line.trim() !== "" && !/^STATUS:\s/.test(line.trim())).join("\n").slice(0, SUMMARY_MAX_CHARS);
}
/** The runner's latest stamped event (`<ts> got run slot 1`, `---- <ts> attempt 2/3 …`). */
function lastLogEvent(log) {
	const lines = log.split("\n");
	for (let i = lines.length - 1; i >= 0; i -= 1) {
		const match = /^(?:---- )?(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (.+)$/.exec(lines[i]);
		if (match) return {
			text: match[2].trim(),
			atMs: localStampMs(match[1])
		};
	}
	return {
		text: "",
		atMs: null
	};
}
/** Only the file's beginning can establish the FIRST slot; a tail may contain a later retry. */
function firstRunSlotMs(dir) {
	let fd;
	try {
		fd = openSync(join(dir, "run.log"), "r");
	} catch {
		return null;
	}
	try {
		const buffer = Buffer.alloc(Math.min(fstatSync(fd).size, 65536));
		readSync(fd, buffer, 0, buffer.length, 0);
		const first = /^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) got run slot /m.exec(buffer.toString("utf8"));
		return first === null ? null : localStampMs(first[1]);
	} catch {
		return null;
	} finally {
		closeSync(fd);
	}
}
/** `weixin,telegram` → ['weixin', 'telegram']; 'none' and blanks dropped, each once. */
function channelList(raw) {
	return [...new Set((raw ?? "").split(",").map((part) => part.trim().toLowerCase()).filter((part) => part !== "" && part !== "none"))];
}
const epochMs = (raw) => {
	const value = Number.parseInt(raw ?? "", 10);
	return Number.isFinite(value) && value > 0 ? value * 1e3 : null;
};
/** A result.env count: null when the runner did not write it (older runner, no session record yet). */
const countOf = (raw) => {
	if (raw === void 0 || raw === "") return null;
	const value = Number.parseInt(raw, 10);
	return Number.isFinite(value) && value >= 0 ? value : null;
};
/** An open ask block on an ended task: question.json exists and answer.json does not. */
function openQuestion(dir) {
	if (!existsSync(join(dir, "question.json")) || existsSync(join(dir, "answer.json"))) return {
		open: false,
		recommend: 0
	};
	try {
		const raw = JSON.parse(readFileSync(join(dir, "question.json"), "utf8"));
		const options = Array.isArray(raw.options) ? raw.options.length : 0;
		return {
			open: true,
			recommend: typeof raw.recommend === "number" && Number.isInteger(raw.recommend) && raw.recommend >= 0 && raw.recommend < options ? raw.recommend : 0
		};
	} catch {
		return {
			open: true,
			recommend: 0
		};
	}
}
function readTask(logDir, id, alive) {
	const dir = join(logDir, id);
	const meta = readEnvFile(join(dir, "meta.env"));
	const result = readEnvFile(join(dir, "result.env"));
	const override = readEnvFile(join(dir, "override.env"));
	const waiting = alive ? result.WAITING ?? "" : "";
	const log = logTail(dir);
	const wakeAtMs = waiting === "quota" || waiting === "retry" ? epochMs(result.WAKE_AT) ?? wakeAt(log) : waiting === "later" ? epochMs(result.WAKE_AT) : null;
	const queuedAtMs = epochMs(result.QUEUED_AT);
	const firstSlotMs = alive ? null : firstRunSlotMs(dir);
	const question = alive ? {
		open: false,
		recommend: 0
	} : openQuestion(dir);
	const event = alive ? lastLogEvent(log) : {
		text: "",
		atMs: null
	};
	let cancelling = false;
	if (alive) try {
		cancelling = Date.now() - statSync(join(dir, "cancel-requested")).mtimeMs < 6e4;
	} catch {}
	return {
		id,
		name: meta.NAME ?? id,
		agent: meta.AGENT ?? "",
		model: result.MODEL_USED || meta.MODEL || "",
		state: result.STATE ?? "queued",
		waiting,
		slot: alive ? result.SLOT ?? "" : "",
		attempts: Number.parseInt(result.ATTEMPTS ?? "0", 10) || 0,
		stalls: Number.parseInt(result.STALLS ?? "0", 10) || 0,
		outcome: result.OUTCOME ?? "",
		startedAtMs: localStampMs(result.STARTED ?? meta.CREATED),
		updatedAtMs: localStampMs(result.UPDATED),
		wakeAtMs,
		patrol: id.startsWith("patrol-"),
		summary: alive ? "" : finalSummary(log),
		lastEvent: event.text,
		lastEventAtMs: event.atMs,
		needs: result.NEEDS ?? "",
		needsAck: existsSync(join(dir, "needs-ack.json")),
		stage: result.STAGE ?? "",
		attention: result.ATTENTION ?? "",
		finishedAtMs: alive ? null : epochMs(result.FINISHED_EPOCH),
		question: question.open,
		questionRecommend: question.recommend,
		queuedAtMs,
		waitMs: !alive && queuedAtMs !== null && firstSlotMs !== null && firstSlotMs >= queuedAtMs ? firstSlotMs - queuedAtMs : null,
		position: null,
		priority: Number.parseInt(override.PRIORITY ?? "0", 10) || 0,
		protected: false,
		modelRequested: override.MODEL || meta.MODEL || "",
		modelUsed: result.MODEL_USED ?? "",
		effortRequested: override.EFFORT || meta.EFFORT || "",
		effortUsed: result.EFFORT_USED ?? "",
		notify: channelList(meta.NOTIFY),
		notified: channelList(result.NOTIFIED),
		notifyFailed: channelList(result.NOTIFY_FAILED),
		notifyAtMs: localStampMs(result.NOTIFY_AT),
		runnerApi: Number.parseInt(result.RUNNER_API ?? "1", 10) || 1,
		session: result.SESSION ?? "",
		deadlineAtMs: epochMs(override.DEADLINE_EPOCH) ?? epochMs(result.DEADLINE_EPOCH) ?? epochMs(meta.DEADLINE_EPOCH),
		maxAttempts: countOf(override.MAX_ATTEMPTS) ?? countOf(result.MAX_ATTEMPTS) ?? countOf(meta.MAX_ATTEMPTS),
		quotaResumes: countOf(override.QUOTA_RESUMES) ?? countOf(result.QUOTA_RESUMES) ?? countOf(meta.QUOTA_RESUMES),
		quotaResumesUsed: countOf(result.QUOTA_RESUMES_USED),
		tokensIn: countOf(result.TOKENS_IN),
		tokensCacheW: countOf(result.TOKENS_CACHE_W),
		tokensCacheR: countOf(result.TOKENS_CACHE_R),
		tokensOut: countOf(result.TOKENS_OUT),
		tokensTotal: countOf(result.TOKENS_TOTAL),
		costUsd: result.COST_USD ?? "",
		cancelling
	};
}
function readLimits(path) {
	const env = readEnvFile(path);
	const count = (raw) => {
		const value = Number.parseInt(raw ?? "", 10);
		return Number.isFinite(value) && value > 0 ? value : 0;
	};
	const slotLimits = Object.keys(env).filter((key) => /^MAX_RUNNING_[A-Z0-9]+$/.test(key)).map((key) => ({
		agent: key.slice(12).toLowerCase(),
		max: count(env[key])
	}));
	return {
		maxRunning: count(env.MAX_RUNNING),
		slotLimits
	};
}
/** The free opencode pool (one model per word, `#` comments), in the order the runner rotates. */
function readPool(limitsPath) {
	let text;
	try {
		text = readFileSync(join(limitsPath, "..", "opencode-fallback-models"), "utf8");
	} catch {
		return [];
	}
	return text.split("\n").flatMap((line) => (line.split("#")[0] ?? "").split(/\s+/)).filter((word) => word !== "");
}
/** Read every valid record once; malformed rows are disclosed, not silently counted. */
function roundRecords(patrolDir) {
	let text;
	try {
		const file = join(patrolDir, "rounds.tsv");
		if (statSync(file).size > 8 << 20) return {
			rows: null,
			rejected: 0
		};
		text = readFileSync(file, "utf8");
	} catch {
		return {
			rows: null,
			rejected: 0
		};
	}
	const rows = [];
	let rejected = 0;
	for (const line of text.split("\n")) {
		const content = line.trimStart();
		if (content === "" || content.startsWith("#")) continue;
		const fields = line.split("	");
		const [endedAt = "", round = "", axis = "", task = "", result = "", took = ""] = fields;
		if (fields.length !== 6 || !/^R\d+$/.test(round) || !axis || !task || !result || localStampMs(endedAt) === null) {
			rejected++;
			continue;
		}
		const seconds = /^\d+s$/.test(took) ? Number(took.slice(0, -1)) : null;
		rows.push({
			endedAt,
			round,
			axis,
			result,
			seconds
		});
	}
	return {
		rows,
		rejected
	};
}
function readPatrolProgress(patrolDir, axesPath, issues) {
	const { rows, rejected } = roundRecords(patrolDir);
	let axes = [];
	let known = [];
	let lensInventory = false;
	let areaInventory = false;
	try {
		axes = readFileSync(axesPath, "utf8").split("\n").filter((l) => l.includes("	") && !l.startsWith("#")).map((l) => l.split("	")[0]);
		lensInventory = axes.length > 0;
	} catch {}
	try {
		const labels = JSON.parse(readFileSync(join(patrolDir, "labels-known.json"), "utf8"));
		if (Array.isArray(labels)) {
			known = labels.filter((l) => typeof l === "string");
			areaInventory = known.some((l) => l.startsWith("area:"));
		}
	} catch {}
	const count = (label) => issues.labels === null ? null : issues.labels.filter((ls) => ls.includes(label)).length;
	const observed = issues.labels?.flat() ?? [];
	const lenses = [.../* @__PURE__ */ new Set([
		...axes,
		...(rows ?? []).map((r) => r.axis),
		...observed.filter((l) => l.startsWith("lens:")).map((l) => l.slice(5))
	])].sort();
	const areas = [...new Set([...known, ...observed].filter((l) => l.startsWith("area:")).map((l) => l.slice(5)))].sort();
	const newest = [...rows ?? []].reverse().sort((a, b) => (localStampMs(b.endedAt) ?? 0) - (localStampMs(a.endedAt) ?? 0));
	return {
		rounds: newest.slice(0, 8),
		progress: {
			records: rows === null ? null : rows.length,
			lensInventory,
			areaInventory,
			firstAt: newest.at(-1)?.endedAt ?? "",
			rejected,
			lenses: lenses.map((name) => ({
				name,
				rounds: rows === null ? null : rows.filter((r) => r.axis === name).length,
				last: newest.find((r) => r.axis === name) ?? null,
				open: count("lens:" + name)
			})),
			areas: areas.map((name) => ({
				name,
				open: count("area:" + name)
			})),
			issuesAt: issues.asOf
		}
	};
}
/**
* What the supervisor is doing, from its own last log line: `waiting: <why>`
* (giving way before a round), `preempting …` (cancelling one for a user
* task), `next round in Ns` (gap or backoff), a dispatched/adopted round.
*/
function patrolPhase(service, round, roundAlive, log) {
	const lines = log.map((line) => /^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (.*)$/.exec(line)).filter((match) => match !== null);
	const last = lines[lines.length - 1];
	const detail = last?.[2] ?? "";
	const base = {
		service: service || "unknown",
		round,
		detail,
		untilMs: null
	};
	if (service === "") return {
		...base,
		phase: "unknown"
	};
	if (service !== "active") return {
		...base,
		phase: "stopped"
	};
	if (round !== "" && roundAlive && !/^preempting /.test(detail)) return {
		...base,
		phase: "running"
	};
	if (last === void 0) return {
		...base,
		phase: "unknown"
	};
	if (/^(waiting: |preempting )/.test(detail)) return {
		...base,
		phase: "yielding"
	};
	const gap = /^next round in (\d+)s$/.exec(detail);
	if (gap) {
		const from = localStampMs(last[1]);
		return {
			...base,
			phase: "waiting",
			untilMs: from === null ? null : from + Number(gap[1]) * 1e3
		};
	}
	return {
		...base,
		phase: round !== "" ? "running" : "unknown"
	};
}
/** sha256 of a file, 12 hex — the same hash the ops entry reports as its ops_version. */
function fileVersion(path) {
	if (path === "") return "";
	try {
		return createHash("sha256").update(readFileSync(path)).digest("hex").slice(0, 12);
	} catch {
		return "";
	}
}
/** The ops entry's `list`, or why it could not be read. */
async function readOps(config, deps) {
	const base = {
		available: false,
		version: "",
		repoVersion: fileVersion(config.repoOpsPath),
		api: 0,
		runnerApi: 0,
		fairWaitSec: 0,
		error: ""
	};
	if (deps.runOps === void 0) return {
		ops: {
			...base,
			error: "no ops runner"
		},
		list: null
	};
	if (!existsSync(config.opsPath)) return {
		ops: {
			...base,
			error: `ops entry not installed at ${config.opsPath}`
		},
		list: null
	};
	let r;
	try {
		r = await deps.runOps(config.opsPath, ["list"], OPS_LIST_TIMEOUT_MS);
	} catch (cause) {
		const reason = cause instanceof Error ? cause.message : String(cause);
		return {
			ops: {
				...base,
				error: `ops list failed: ${reason.slice(-300)}`
			},
			list: null
		};
	}
	let list = null;
	try {
		list = JSON.parse(r.stdout);
	} catch {
		list = null;
	}
	if (r.code !== 0 || list === null) {
		const reason = r.failure ?? (r.code === 0 ? "returned invalid JSON" : `exited ${r.code}`);
		const tail = r.stderr.trim().slice(-300);
		return {
			ops: {
				...base,
				error: `ops list ${reason}${tail ? ": " + tail : ""}`
			},
			list: null
		};
	}
	return {
		ops: {
			...base,
			available: true,
			version: list.ops_version ?? "",
			api: list.api ?? 0,
			runnerApi: list.runner?.api ?? 0,
			fairWaitSec: list.fair_wait_sec ?? 0
		},
		list
	};
}
/** Local calendar day `days - 1` before `now`, YYYY-MM-DD: cmd_summary compares CREATED's date. */
function sinceDay(days, now = Date.now()) {
	const d = new Date(now);
	d.setDate(d.getDate() - (Math.max(1, days) - 1));
	const pad = (n) => String(n).padStart(2, "0");
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
const integerOf = (raw) => typeof raw === "number" && Number.isInteger(raw) && raw >= 0 ? raw : null;
const amountOf = (raw) => typeof raw === "number" && Number.isFinite(raw) && raw >= 0 ? raw : null;
/** `{"ok": 3, "failed": 1}` as a list; null when any count is not a non-negative integer. */
function statCounts(raw) {
	if (raw === null || typeof raw !== "object" || Array.isArray(raw)) return null;
	const out = [];
	for (const [name, count] of Object.entries(raw)) {
		const n = integerOf(count);
		if (name === "" || n === null) return null;
		out.push({
			name,
			count: n
		});
	}
	return out;
}
/**
* The frozen-result summary, read through the same versioned ops entry as the queue (never
* from session files: that is how cmd_summary avoids counting a continued session twice).
* Never throws: a failed or unreadable answer is `available: false` with the reason, so the
* surface can say "unknown" instead of drawing zeros.
*/
async function readStats(config, deps, options = {}) {
	const days = options.days ?? null;
	const since = options.since !== void 0 && options.since !== null ? options.since : days === null ? null : sinceDay(days);
	const patrolIncluded = options.patrol === true;
	const base = {
		available: false,
		error: "",
		since,
		days,
		patrolIncluded,
		asOf: (/* @__PURE__ */ new Date()).toISOString(),
		agents: []
	};
	if (deps.runOps === void 0) return {
		...base,
		error: "no ops runner"
	};
	if (!existsSync(config.opsPath)) return {
		...base,
		error: `ops entry not installed at ${config.opsPath}`
	};
	const args = [
		"summary",
		...since === null ? [] : ["--since", since],
		...patrolIncluded ? ["--all"] : []
	];
	let r;
	try {
		r = await deps.runOps(config.opsPath, args, COMMAND_TIMEOUT_MS);
	} catch (cause) {
		return {
			...base,
			error: cause instanceof Error ? cause.message : String(cause)
		};
	}
	let raw;
	try {
		raw = JSON.parse(r.stdout);
	} catch {
		return {
			...base,
			error: (r.stderr || r.stdout).trim().slice(-300) || `ops summary exited ${r.code}`
		};
	}
	if (r.code !== 0 || raw === null || raw.ok !== true) return {
		...base,
		error: (raw?.error ?? (r.stderr || r.stdout).trim()).slice(-300) || `ops summary exited ${r.code}`
	};
	if (raw.agents === null || typeof raw.agents !== "object" || Array.isArray(raw.agents)) return {
		...base,
		error: "ops summary returned no agents"
	};
	const agents = [];
	for (const [agent, row] of Object.entries(raw.agents)) {
		const tasks = integerOf(row?.tasks);
		const live = integerOf(row?.live);
		const states = statCounts(row?.states);
		const outcomes = statCounts(row?.outcomes);
		const tokensTotal = integerOf(row?.tokens_total);
		const tokensUnknown = integerOf(row?.tokens_unknown);
		const costUsdEstimate = amountOf(row?.cost_usd_estimate);
		const costUnpriced = integerOf(row?.cost_unpriced);
		const costNoRun = row?.cost_no_run === void 0 ? 0 : integerOf(row.cost_no_run);
		const costFree = integerOf(row?.cost_free);
		if ([
			tasks,
			live,
			tokensTotal,
			tokensUnknown,
			costUsdEstimate,
			costUnpriced,
			costNoRun,
			costFree
		].some((n) => n === null) || states === null || outcomes === null) return {
			...base,
			error: `ops summary returned an unreadable ${agent} row`
		};
		agents.push({
			agent,
			tasks,
			live,
			states,
			outcomes,
			tokensTotal,
			tokensUnknown,
			costUsdEstimate,
			costUnpriced,
			costNoRun,
			costFree
		});
	}
	let daily;
	if (raw.daily !== void 0) {
		if (raw.daily === null || typeof raw.daily !== "object" || Array.isArray(raw.daily)) return {
			...base,
			error: "ops summary returned an unreadable daily series"
		};
		daily = {};
		for (const [date, agentsRaw] of Object.entries(raw.daily)) {
			if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || agentsRaw === null || typeof agentsRaw !== "object" || Array.isArray(agentsRaw)) return {
				...base,
				error: `ops summary returned an unreadable daily row (${date})`
			};
			const row = {};
			for (const [agent, statRaw] of Object.entries(agentsRaw)) {
				if (agent === "" || statRaw === null || typeof statRaw !== "object" || Array.isArray(statRaw)) return {
					...base,
					error: `ops summary returned an unreadable daily row (${date} ${agent})`
				};
				const day = statRaw;
				const tasks = integerOf(day.tasks);
				const tokens = integerOf(day.tokens);
				const unknown = integerOf(day.unknown);
				if (tasks === null || tokens === null || unknown === null) return {
					...base,
					error: `ops summary returned an unreadable daily row (${date} ${agent})`
				};
				row[agent] = {
					tasks,
					tokens,
					unknown
				};
			}
			daily[date] = row;
		}
	}
	return {
		...base,
		available: true,
		since: typeof raw.since === "string" && /^\d{4}-\d{2}-\d{2}$/.test(raw.since) ? raw.since : since,
		patrolIncluded: raw.patrol_included === true ? true : patrolIncluded,
		agents,
		...daily === void 0 ? {} : { daily }
	};
}
async function readTaskQueue(config, deps) {
	const asOf = (/* @__PURE__ */ new Date()).toISOString();
	const empty = {
		service: "unknown",
		phase: "unknown",
		round: "",
		detail: "",
		untilMs: null,
		rounds: []
	};
	if (!existsSync(config.logDir)) return {
		available: false,
		asOf,
		maxRunning: 0,
		slotLimits: [],
		running: 0,
		active: [],
		recent: [],
		pending: [],
		pendingTotal: 0,
		patrol: empty
	};
	const noIssues = {
		labels: null,
		asOf: ""
	};
	const [activeIds, service, log, opsRead, issues] = await Promise.all([
		deps.activeTaskIds(),
		deps.patrolService(),
		deps.patrolLog(),
		readOps(config, deps),
		deps.patrolIssues?.().catch(() => noIssues) ?? noIssues
	]);
	const alive = new Set(activeIds.filter((id) => existsSync(join(config.logDir, id))));
	const since = (task) => task.queuedAtMs ?? task.startedAtMs ?? Number.MAX_SAFE_INTEGER;
	const active = [...alive].map((id) => readTask(config.logDir, id, true)).sort((a, b) => since(a) - since(b));
	const queues = [];
	for (const [agent, group] of Object.entries(opsRead.list?.agents ?? {})) {
		const order = (group.queue ?? []).map((row) => row.id);
		for (const row of group.queue ?? []) {
			const task = active.find((candidate) => candidate.id === row.id);
			if (task !== void 0) Object.assign(task, {
				position: row.position,
				protected: row.protected,
				priority: row.priority
			});
		}
		queues.push({
			agent,
			held: group.holder?.held === true,
			holder: group.holder?.id ?? "",
			order,
			holderNote: group.holder?.note ?? "",
			quotaUntilMs: group.quota ? group.quota.until * 1e3 : null,
			quotaBy: group.quota?.by ?? ""
		});
	}
	active.sort((a, b) => since(a) - since(b));
	const terminal = readdirSync(config.logDir, { withFileTypes: true }).filter((entry) => entry.isDirectory() && !alive.has(entry.name) && !entry.name.startsWith("patrol-")).map((entry) => {
		const result = readEnvFile(join(config.logDir, entry.name, "result.env"));
		const state = result.STATE ?? "";
		if (![
			"ok",
			"partial",
			"unverified",
			"failed",
			"blocked",
			"timeout",
			"quota",
			"cancelled"
		].includes(state)) return null;
		return {
			id: entry.name,
			at: localStampMs(result.UPDATED) ?? 0,
			finishedAtMs: epochMs(result.FINISHED_EPOCH),
			state,
			attention: result.ATTENTION ?? "",
			stage: result.STAGE ?? ""
		};
	}).filter((row) => row !== null);
	const ended = terminal.slice().sort((a, b) => b.at - a.at || a.id.localeCompare(b.id)).slice(0, config.recent).map((row) => readTask(config.logDir, row.id, false));
	const childIds = /* @__PURE__ */ new Set();
	for (const entry of readdirSync(config.logDir, { withFileTypes: true })) {
		if (!entry.isDirectory()) continue;
		const meta = readEnvFile(join(config.logDir, entry.name, "meta.env"));
		for (const key of ["PARENT_TASK_ID", "ANSWER_OF"]) {
			const parent = meta[key];
			if (parent !== void 0 && parent !== "") childIds.add(parent);
		}
	}
	const needsPerson = (row) => row.attention === "person" || row.attention === "" && row.stage !== "" && [
		"blocked",
		"failed",
		"timeout",
		"quota",
		"partial",
		"unverified"
	].includes(row.state);
	const pendingRows = terminal.filter((row) => needsPerson(row) && !childIds.has(row.id) && !existsSync(join(config.logDir, row.id, "answer.json")) && !existsSync(join(config.logDir, row.id, "needs-ack.json"))).sort((a, b) => (a.finishedAtMs ?? a.at) - (b.finishedAtMs ?? b.at) || a.id.localeCompare(b.id));
	const pending = pendingRows.slice(0, 100).map((row) => readTask(config.logDir, row.id, false));
	let round = "";
	try {
		round = readFileSync(join(config.patrolDir, "current-round"), "utf8").trim();
	} catch {}
	return {
		available: true,
		asOf,
		...readLimits(config.limitsPath),
		opencodePool: readPool(config.limitsPath),
		running: active.filter((task) => task.slot !== "").length,
		active,
		recent: ended,
		pending,
		pendingTotal: pendingRows.length,
		patrol: {
			...patrolPhase(service, round, alive.has(round), log),
			...readPatrolProgress(config.patrolDir, join(config.limitsPath, "..", "..", "clawock-patrol", "axes.tsv"), issues)
		},
		queues,
		ops: opsRead.ops,
		logDir: config.logDir,
		statsApi: true
	};
}
/** What `continue` says when the task left no ask block: resume its session and do the rest. */
const WORKBENCH_CONTINUE_TEXT = "继续：按 NEEDS 里写的事项继续完成剩余工作；先核对当前真实状态（git/PR/CI/文件），复用已有产物，不要重复已完成的步骤。";
/** What `modify` says when the task left no ask block: talk before touching anything. */
const WORKBENCH_MODIFY_TEXT = "需要修改：先说明你打算改什么、为什么，不要直接动手；等我确认后再继续。";
const WORKBENCH_ID = /^[a-z0-9][a-z0-9-]{0,80}$/;
/** The exact argv (and stdin, when any) each preset runs. Exported so a test can pin the mapping. */
function workbenchCommand(action, id, question) {
	if (!WORKBENCH_ID.test(id)) return `not a task id: ${JSON.stringify(id)}`;
	if (action === "continue") return question.open ? {
		args: [
			"answer",
			id,
			String(question.recommend + 1)
		],
		stdin: ""
	} : {
		args: ["append", id],
		stdin: "继续：按 NEEDS 里写的事项继续完成剩余工作；先核对当前真实状态（git/PR/CI/文件），复用已有产物，不要重复已完成的步骤。\n"
	};
	if (action === "modify") return question.open ? {
		args: [
			"answer",
			id,
			"--text",
			WORKBENCH_MODIFY_TEXT
		],
		stdin: ""
	} : {
		args: ["append", id],
		stdin: WORKBENCH_MODIFY_TEXT + "\n"
	};
	return question.open ? {
		args: [
			"answer",
			id,
			"--resolve"
		],
		stdin: ""
	} : {
		args: ["cancel", id],
		stdin: ""
	};
}
/**
* Run one preset through `dispatch.sh` (never through a new store or service).
* Never throws: a missing entry, timeout or refusal is an in-band failure. The
* 120 s bound covers `append` after an ended task, which dispatches the new
* task synchronously before returning.
*/
function createWorkbenchActionRunner(config = {}, deps = {}) {
	const script = expandHome(config.dispatchScriptPath ?? DEFAULT_DISPATCH_SCRIPT_PATH);
	const logDir = expandHome(config.logDir ?? DEFAULT_DISPATCH_LOG_DIR);
	const run = deps.spawn ?? spawn;
	return async (action, id) => {
		const fail = (code, message) => ({
			ok: false,
			code,
			action,
			id,
			message,
			detail: ""
		});
		if (![
			"continue",
			"modify",
			"stop"
		].includes(action)) return fail(2, `unknown workbench action ${JSON.stringify(action)}`);
		const command = workbenchCommand(action, id, openQuestion(join(logDir, id)));
		if (typeof command === "string") return fail(2, command);
		if (!existsSync(script)) return fail(-1, `dispatch entry not installed at ${script}`);
		return await new Promise((resolve) => {
			let stdout = "";
			let stderr = "";
			let settled = false;
			const finish = (code) => {
				if (settled) return;
				settled = true;
				const lines = (stdout + "\n" + stderr).split("\n").map((line) => line.trim()).filter((line) => line !== "");
				const text = lines[lines.length - 1] ?? "";
				resolve({
					ok: code === 0,
					code,
					action,
					id,
					message: text,
					detail: stdout.trim()
				});
			};
			const child = run(script, command.args, {
				cwd: homedir(),
				env: process.env
			});
			const timer = setTimeout(() => {
				try {
					child.kill("SIGTERM");
				} catch {}
				finish(-1);
			}, 12e4);
			child.stdout?.on("data", (chunk) => {
				stdout += chunk.toString("utf8");
			});
			child.stderr?.on("data", (chunk) => {
				stderr += chunk.toString("utf8");
			});
			child.on("error", () => {
				clearTimeout(timer);
				finish(-1);
			});
			child.on("close", (code) => {
				clearTimeout(timer);
				finish(code ?? -1);
			});
			if (command.stdin !== "" && child.stdin !== null) child.stdin.end(command.stdin);
			else child.stdin?.end();
		});
	};
}
/** TTL cache + in-flight join + stale-on-failure, the balance services' cadence shell in miniature. */
function createTaskQueueService(config = {}, deps = systemDeps) {
	const resolved = {
		logDir: expandHome(config.logDir ?? DEFAULT_DISPATCH_LOG_DIR),
		limitsPath: expandHome(config.limitsPath ?? DEFAULT_DISPATCH_LIMITS_PATH),
		patrolDir: expandHome(config.patrolDir ?? DEFAULT_PATROL_STATE_DIR),
		refreshMs: config.refreshMs ?? 15e3,
		recent: config.recent ?? 5,
		opsPath: expandHome(config.opsPath ?? DEFAULT_TASK_QUEUE_OPS_PATH),
		repoOpsPath: config.repoOpsPath ?? "",
		dispatchScriptPath: expandHome(config.dispatchScriptPath ?? DEFAULT_DISPATCH_SCRIPT_PATH)
	};
	let last = null;
	let fetchedAt = 0;
	let lastError = null;
	let inFlight = null;
	const answer = (status, message) => ({
		available: false,
		asOf: "",
		maxRunning: 0,
		slotLimits: [],
		running: 0,
		active: [],
		recent: [],
		patrol: {
			service: "unknown",
			phase: "unknown",
			round: "",
			detail: "",
			untilMs: null,
			rounds: []
		},
		...last ?? {},
		status,
		message,
		refreshMs: resolved.refreshMs
	});
	const exec = async () => {
		try {
			last = await readTaskQueue(resolved, deps);
			fetchedAt = Date.now();
			lastError = null;
			return answer("fresh", null);
		} catch (cause) {
			const message = cause instanceof Error ? cause.message : String(cause);
			if (last !== null) lastError = message;
			return answer(last !== null ? "stale" : "failed", message);
		}
	};
	return {
		invalidate() {
			fetchedAt = 0;
		},
		async stats(options = {}) {
			return readStats(resolved, deps, options);
		},
		async get(force) {
			if (!force && last !== null && Date.now() - fetchedAt < TTL_MS) return lastError !== null ? answer("stale", lastError) : answer("cached", null);
			if (inFlight !== null) return inFlight;
			inFlight = exec();
			try {
				return await inFlight;
			} finally {
				inFlight = null;
			}
		}
	};
}
/** The actions the chip may run, and how each maps onto the ops entry's arguments. */
const QUEUE_ACTIONS = [
	"cancel",
	"priority",
	"model",
	"choices",
	"retry",
	"wrapup",
	"log",
	"brief",
	"usage",
	"deadline",
	"attempts",
	"resumes",
	"ack"
];
/** The actions that only read: never deduplicated as a double click, never invalidate the queue read. */
const READ_ACTIONS = [
	"choices",
	"log",
	"brief",
	"usage"
];
const TASK_ID = /^[a-z0-9][a-z0-9-]{0,80}$/;
const PRIORITY_ARG = /^(top|up|down|reset|-?\d{1,2})$/;
const MODEL_TOKEN = /^[A-Za-z0-9._/:@-]{1,120}$/;
const DEADLINE_ARG = /^(\+\d{1,3}[hm]|\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?|reset)$/;
const COUNT_ARG = /^(\d{1,2}|reset)$/;
/** Queued, not interrupting: the task finishes its current step, then lands what it has. */
const WRAPUP_TEXT = "请体面收尾：不要再开新的工作。把已经完成的部分提交/推送（按原任务的流程），写清楚做了什么、没做什么和下一步，然后输出 STATUS 行（没做完就是 STATUS: PARTIAL）。";
/** The ops arguments for one chip action, or why the input is refused before anything runs. */
function opsArgsFor(action, id, arg) {
	if (!QUEUE_ACTIONS.includes(action)) return `unknown action ${JSON.stringify(action)}`;
	if (!TASK_ID.test(id)) return `not a task id: ${JSON.stringify(id)}`;
	switch (action) {
		case "priority": return PRIORITY_ARG.test(arg) ? [
			"priority",
			id,
			arg
		] : `priority takes top, up, down, reset or an integer (got ${JSON.stringify(arg)})`;
		case "model": {
			const [model = "", effort = "keep"] = arg.split("|");
			if (!MODEL_TOKEN.test(model) || !MODEL_TOKEN.test(effort)) return `model takes "<model|keep|default>|<effort|keep|default>" (got ${JSON.stringify(arg)})`;
			return [
				"model",
				id,
				model,
				effort
			];
		}
		case "wrapup": return [
			"append",
			id,
			"--queue",
			"--text",
			WRAPUP_TEXT
		];
		case "log": return [
			"log",
			id,
			"--lines",
			"80"
		];
		case "deadline": return DEADLINE_ARG.test(arg) ? [
			"deadline",
			id,
			arg
		] : `deadline takes +Nh, +Nm, "YYYY-MM-DD HH:MM" or reset (got ${JSON.stringify(arg)})`;
		case "attempts":
		case "resumes": return COUNT_ARG.test(arg) ? [
			action,
			id,
			arg
		] : `${action} takes an integer or reset (got ${JSON.stringify(arg)})`;
		default: return [action, id];
	}
}
const ACTION_TIMEOUT_MS = 3e4;
/** A second identical write inside this window returns the first one's answer (a double click). */
const REPEAT_WINDOW_MS = 2e3;
/**
* The chip's write path: validate, then run the ops entry with --source ui.
* Identical calls in flight share one run, and a repeat within 2 s gets the
* same answer, so a double click can never cancel or reorder twice (the ops
* entry also serialises writes per task and treats a repeat cancel as a no-op).
* Never throws: every failure is an in-band `{ ok: false, code, message }`.
*/
function createQueueActionRunner(config = {}, deps = systemDeps, onWrite = () => {}) {
	const opsPath = expandHome(config.opsPath ?? DEFAULT_TASK_QUEUE_OPS_PATH);
	const inFlight = /* @__PURE__ */ new Map();
	const recent = /* @__PURE__ */ new Map();
	const exec = async (action, id, args) => {
		const fail = (code, message) => ({
			ok: false,
			code,
			action,
			id,
			message,
			detail: ""
		});
		if (deps.runOps === void 0) return fail(-1, "no ops runner");
		if (!existsSync(opsPath)) return fail(-1, `ops entry not installed at ${opsPath} (ops/host/install_task_queue_ops.sh)`);
		const r = await deps.runOps(opsPath, [
			"--source",
			"ui",
			...args
		], ACTION_TIMEOUT_MS);
		const answer = (() => {
			try {
				return JSON.parse(r.stdout);
			} catch {
				return null;
			}
		})();
		if (answer === null) return fail(r.code === 0 ? -1 : r.code, (r.stderr || r.stdout).trim().slice(-300) || `ops entry exited ${r.code}`);
		const ok = r.code === 0 && answer.ok === true;
		return {
			ok,
			code: r.code,
			action,
			id,
			message: (ok ? answer.message : answer.error ?? answer.message) ?? "",
			detail: r.stdout.trim()
		};
	};
	return async (action, id, arg) => {
		const args = opsArgsFor(action, id, arg);
		if (typeof args === "string") return {
			ok: false,
			code: 2,
			action,
			id,
			message: args,
			detail: ""
		};
		const key = [
			action,
			id,
			arg
		].join("\0");
		const read = READ_ACTIONS.includes(action);
		const last = recent.get(key);
		if (!read && last !== void 0 && Date.now() - last.at < REPEAT_WINDOW_MS) return last.result;
		const pending = inFlight.get(key);
		if (pending !== void 0) return pending;
		const job = exec(action, id, args).then((result) => {
			if (!read) {
				recent.set(key, {
					at: Date.now(),
					result
				});
				onWrite();
			}
			return result;
		}).finally(() => {
			inFlight.delete(key);
		});
		inFlight.set(key, job);
		return job;
	};
}
export { DEFAULT_DISPATCH_LIMITS_PATH, DEFAULT_DISPATCH_LOG_DIR, DEFAULT_DISPATCH_SCRIPT_PATH, DEFAULT_PATROL_STATE_DIR, DEFAULT_STATS_DAYS, DEFAULT_TASK_QUEUE_OPS_PATH, DEFAULT_TASK_QUEUE_RECENT, DEFAULT_TASK_QUEUE_REFRESH_MS, QUEUE_ACTIONS, WORKBENCH_CONTINUE_TEXT, WORKBENCH_MODIFY_TEXT, WRAPUP_TEXT, channelList, createQueueActionRunner, createTaskQueueService, createWorkbenchActionRunner, fileVersion, finalSummary, lastLogEvent, localStampMs, opsArgsFor, patrolPhase, readEnvFile, readPatrolProgress, readStats, readTaskQueue, sinceDay, systemDeps, unquoteShell, workbenchCommand };
