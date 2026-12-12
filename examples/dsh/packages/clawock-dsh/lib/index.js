import { Remote, TypertRemoteService } from "@deepseek-ai/dsh-typert-protocol";
import { n as taskQueueConfig, t as createBalanceReader } from "./desk.js";
import { getRun, listRuns } from "./scan.js";
import { createQueueActionRunner, createTaskQueueService, createWorkbenchActionRunner } from "./taskqueue.js";
import { readLedger, readPlans, readPortfolio, readTraces } from "./ledger.js";
import { createTraceCache, workspaceKeyOf, workspaceSignature } from "./freshness.js";
// src/index.ts
/**
* Read-only Typert Remote gateway over a clawock workspace, powering the
* Decision Mind conversation-view tab in the DSH web GUI.
*
* Official Cordis service plugin: `apply` registers the service through
* `ctx.plugin` (the profile patch layer inserts the plugin row), `@Remote`
* decorators mark the Remote face, and the Typert generator emits the Host
* reflection + client Remote contribution at build time. The workspace root
* is `$CLAWOCK_WORKSPACE` when set, otherwise the dsh process cwd.
*/
var __runInitializers = (0, function(thisArg, initializers, value) {
	var useValue = arguments.length > 2;
	for (var i = 0; i < initializers.length; i++) value = useValue ? initializers[i].call(thisArg, value) : initializers[i].call(thisArg);
	return useValue ? value : void 0;
});
var __esDecorate = (0, function(ctor, descriptorIn, decorators, contextIn, initializers, extraInitializers) {
	function accept(f) {
		if (f !== void 0 && typeof f !== "function") throw new TypeError("Function expected");
		return f;
	}
	var kind = contextIn.kind, key = kind === "getter" ? "get" : kind === "setter" ? "set" : "value";
	var target = !descriptorIn && ctor ? contextIn["static"] ? ctor : ctor.prototype : null;
	var descriptor = descriptorIn || (target ? Object.getOwnPropertyDescriptor(target, contextIn.name) : {});
	var _, done = false;
	for (var i = decorators.length - 1; i >= 0; i--) {
		var context = {};
		for (var p in contextIn) context[p] = p === "access" ? {} : contextIn[p];
		for (var p in contextIn.access) context.access[p] = contextIn.access[p];
		context.addInitializer = function(f) {
			if (done) throw new TypeError("Cannot add initializers after decoration has completed");
			extraInitializers.push(accept(f || null));
		};
		var result = (0, decorators[i])(kind === "accessor" ? {
			get: descriptor.get,
			set: descriptor.set
		} : descriptor[key], context);
		if (kind === "accessor") {
			if (result === void 0) continue;
			if (result === null || typeof result !== "object") throw new TypeError("Object expected");
			if (_ = accept(result.get)) descriptor.get = _;
			if (_ = accept(result.set)) descriptor.set = _;
			if (_ = accept(result.init)) initializers.unshift(_);
		} else if (_ = accept(result)) {
			if (kind === "field") initializers.unshift(_);
			else descriptor[key] = _;
		}
	}
	if (target) Object.defineProperty(target, contextIn.name, descriptor);
	done = true;
});
const workspaceOf = () => process.env.CLAWOCK_WORKSPACE || process.cwd();
let ClawockStudioGateway = (() => {
	let _classSuper = TypertRemoteService;
	let _instanceExtraInitializers = [];
	let _list_decorators;
	let _get_decorators;
	let _ledger_decorators;
	let _portfolio_decorators;
	let _plans_decorators;
	let _traces_decorators;
	let _balance_decorators;
	let _taskQueue_decorators;
	let _taskStats_decorators;
	let _queueAction_decorators;
	let _workbenchAction_decorators;
	return class ClawockStudioGateway extends _classSuper {
		static {
			const _metadata = typeof Symbol === "function" && Symbol.metadata ? Object.create(_classSuper[Symbol.metadata] ?? null) : void 0;
			_list_decorators = [Remote];
			_get_decorators = [Remote];
			_ledger_decorators = [Remote];
			_portfolio_decorators = [Remote];
			_plans_decorators = [Remote];
			_traces_decorators = [Remote];
			_balance_decorators = [Remote];
			_taskQueue_decorators = [Remote];
			_taskStats_decorators = [Remote];
			_queueAction_decorators = [Remote];
			_workbenchAction_decorators = [Remote];
			__esDecorate(this, null, _list_decorators, {
				kind: "method",
				name: "list",
				static: false,
				private: false,
				access: {
					has: (obj) => "list" in obj,
					get: (obj) => obj.list
				},
				metadata: _metadata
			}, null, _instanceExtraInitializers);
			__esDecorate(this, null, _get_decorators, {
				kind: "method",
				name: "get",
				static: false,
				private: false,
				access: {
					has: (obj) => "get" in obj,
					get: (obj) => obj.get
				},
				metadata: _metadata
			}, null, _instanceExtraInitializers);
			__esDecorate(this, null, _ledger_decorators, {
				kind: "method",
				name: "ledger",
				static: false,
				private: false,
				access: {
					has: (obj) => "ledger" in obj,
					get: (obj) => obj.ledger
				},
				metadata: _metadata
			}, null, _instanceExtraInitializers);
			__esDecorate(this, null, _portfolio_decorators, {
				kind: "method",
				name: "portfolio",
				static: false,
				private: false,
				access: {
					has: (obj) => "portfolio" in obj,
					get: (obj) => obj.portfolio
				},
				metadata: _metadata
			}, null, _instanceExtraInitializers);
			__esDecorate(this, null, _plans_decorators, {
				kind: "method",
				name: "plans",
				static: false,
				private: false,
				access: {
					has: (obj) => "plans" in obj,
					get: (obj) => obj.plans
				},
				metadata: _metadata
			}, null, _instanceExtraInitializers);
			__esDecorate(this, null, _traces_decorators, {
				kind: "method",
				name: "traces",
				static: false,
				private: false,
				access: {
					has: (obj) => "traces" in obj,
					get: (obj) => obj.traces
				},
				metadata: _metadata
			}, null, _instanceExtraInitializers);
			__esDecorate(this, null, _balance_decorators, {
				kind: "method",
				name: "balance",
				static: false,
				private: false,
				access: {
					has: (obj) => "balance" in obj,
					get: (obj) => obj.balance
				},
				metadata: _metadata
			}, null, _instanceExtraInitializers);
			__esDecorate(this, null, _taskQueue_decorators, {
				kind: "method",
				name: "taskQueue",
				static: false,
				private: false,
				access: {
					has: (obj) => "taskQueue" in obj,
					get: (obj) => obj.taskQueue
				},
				metadata: _metadata
			}, null, _instanceExtraInitializers);
			__esDecorate(this, null, _taskStats_decorators, {
				kind: "method",
				name: "taskStats",
				static: false,
				private: false,
				access: {
					has: (obj) => "taskStats" in obj,
					get: (obj) => obj.taskStats
				},
				metadata: _metadata
			}, null, _instanceExtraInitializers);
			__esDecorate(this, null, _queueAction_decorators, {
				kind: "method",
				name: "queueAction",
				static: false,
				private: false,
				access: {
					has: (obj) => "queueAction" in obj,
					get: (obj) => obj.queueAction
				},
				metadata: _metadata
			}, null, _instanceExtraInitializers);
			__esDecorate(this, null, _workbenchAction_decorators, {
				kind: "method",
				name: "workbenchAction",
				static: false,
				private: false,
				access: {
					has: (obj) => "workbenchAction" in obj,
					get: (obj) => obj.workbenchAction
				},
				metadata: _metadata
			}, null, _instanceExtraInitializers);
			if (_metadata) Object.defineProperty(this, Symbol.metadata, {
				enumerable: true,
				configurable: true,
				writable: true,
				value: _metadata
			});
		}
		static inject = ["credentials"];
		/**
		* cordis mixes the injected services onto the instance at construction;
		* this type-only declaration types `this.credentials` without a cast,
		* and `declare` fields emit nothing at runtime.
		*/
		/**
		* Signature-keyed trace cache per workspace (see freshness.ts). Owned by the
		* service instance rather than module scope: a module-level cache would
		* outlive plugin stop/update (the module stays in the process cache), so a
		* stopped plugin could keep serving a stale enriched view through a new
		* instance. Instance lifetime follows the fiber; a hit still costs µs.
		*/
		tracesCache = (__runInitializers(this, _instanceExtraInitializers), createTraceCache());
		/**
		* Per-provider balance services, built lazily on first use — instance-scoped
		* like tracesCache, and constructed here rather than in the constructor so
		* the gateway constructor keeps the exact super(ctx, serviceKey) shape.
		*/
		balanceReader = null;
		/** The task chip's reader, lazily built and instance-scoped like the balance services. */
		taskQueueService = null;
		/** The task chip's write door (the ops entry), built with the reader. */
		queueActionRunner = null;
		/** The workbench presets' door (`dispatch.sh` answer/append/cancel), built lazily. */
		workbenchRunner = null;
		/**
		* The row config, owned by the instance. cordis constructs a class plugin as
		* `new Plugin(ctx, config)` (Fiber's runner), so the constructor already
		* receives it — no module-level handoff is involved, and two rows or a
		* plugin reload can never read each other's config.
		*/
		config;
		constructor(ctx, config = {}) {
			super(ctx, "clawockStudio");
			this.config = config;
		}
		/** @returns Prepared runs (newest first), with decision/receipt presence flags. */
		list() {
			return { runs: listRuns(workspaceOf()) };
		}
		/**
		* Full detail of one run.
		* @param runId - 32-hex run id; anything else is rejected before any path use.
		* @returns Certified request, current decision artifact and receipt manifest (null when absent).
		*/
		get(runId) {
			return getRun(workspaceOf(), runId);
		}
		/** @returns The shared decision ledger (memory/decisions.jsonl), file order. */
		ledger() {
			return readLedger(workspaceOf());
		}
		/** @returns Portfolio summary per book, with the desk's money fields. */
		portfolio() {
			return readPortfolio(workspaceOf());
		}
		/** @returns Recent daily plans, newest first. */
		plans() {
			return readPlans(workspaceOf());
		}
		/**
		* The decision-trace view: real fills as the spine with soft-paired
		* decisions (±3 days) and T+1 verdicts. Cached by workspace-freshness
		* signature — the enriched result is rebuilt when portfolio.json /
		* memory/bars / decisions.jsonl / memory/fx-rates.jsonl changed, or once a
		* minute so the FX staleness line can age; a hit returns in µs.
		* Every result carries `workspaceKey` (opaque hash) and `signature` so the
		* client can cache across tab mounts and re-fetch only on a real change.
		*/
		traces() {
			const ws = workspaceOf();
			const signature = workspaceSignature(ws);
			const hit = this.tracesCache.get(ws, signature);
			if (hit !== void 0) return hit;
			const value = {
				workspaceKey: workspaceKeyOf(ws),
				signature,
				...readTraces(ws)
			};
			this.tracesCache.set(ws, signature, value);
			return value;
		}
		/**
		* The header chip's answer: every provider's official endpoint, each
		* answered with that adapter's own key. In-band by design — never throws;
		* per-provider statuses 'no-key' / 'failed' / 'stale' carry a Chinese
		* message and a stale read keeps the last good snapshot. A provider with
		* no key configured is an honest row, not a hidden one.
		* @param force - bypass the TTL caches (the manual refresh button).
		*/
		async balance(force) {
			if (this.balanceReader === null) this.balanceReader = createBalanceReader(credentialsOf(this.ctx), this.config);
			return this.balanceReader.get(force);
		}
		/**
		* The sidebar-foot task chip: live agent-dispatch tasks and what each waits
		* for, the recently ended ones, and the clawock-patrol supervisor's phase.
		* Local files and systemctl only; in-band like balance(), never throws.
		* @param force - bypass the short host cache (the manual refresh button).
		*/
		async taskQueue(force) {
			return this.queueServices().reader.get(force);
		}
		/**
		* The stats layer's frozen totals, read on demand: the chip asks only when its
		* panel opens, never on the queue's poll. Same `summary` as /dispatch-stats;
		* it never rereads a session.
		* @param days - rolling calendar days, today included; null with `since` null = all-time.
		* @param since - first day (YYYY-MM-DD); takes precedence over `days`.
		* @param patrol - include patrol rounds (cmd_summary's --all).
		*/
		async taskStats(days, since, patrol) {
			return this.queueServices().reader.stats({
				days,
				since,
				patrol
			});
		}
		/**
		* One write from the task chip — cancel, priority, model, retry, wrapup,
		* deadline, attempts, resumes — or a read the chip needs on demand (choices,
		* log, brief, usage). Runs the versioned
		* ops entry with `--source ui` (it validates, serialises per task, audits
		* in the task directory); a double click shares one run. In-band like
		* taskQueue(): never throws, a refusal is `{ ok: false, code, message }`.
		* @param action - one of cancel | priority | model | choices | retry | wrapup | log | brief | usage | deadline | attempts | resumes.
		* @param id - the task id; anything that is not one is refused before any process runs.
		* @param arg - priority: top | up | down | reset | n; model: "<model>|<effort>" ('keep'/'default');
		*   deadline: +Nh | +Nm | "YYYY-MM-DD HH:MM" | reset; attempts/resumes: n | reset; else ''.
		*/
		async queueAction(action, id, arg) {
			return this.queueServices().act(action, id, arg);
		}
		/**
		* One workbench preset, through the dispatcher entry that already owns it.
		* In-band like queueAction(): never throws; a refusal is `{ ok: false, … }`.
		* @param action - continue | modify | stop.
		* @param id - the task id; anything that is not one is refused before any process runs.
		*/
		async workbenchAction(action, id) {
			if (this.workbenchRunner === null) {
				const config = taskQueueConfig(this.config, workspaceOf());
				this.workbenchRunner = createWorkbenchActionRunner(config);
			}
			const result = await this.workbenchRunner(action, id);
			if (result.ok) this.queueServices().reader.invalidate();
			return result;
		}
		queueServices() {
			if (this.taskQueueService === null || this.queueActionRunner === null) {
				const config = taskQueueConfig(this.config, workspaceOf());
				const reader = createTaskQueueService(config);
				this.taskQueueService = reader;
				this.queueActionRunner = createQueueActionRunner(config, void 0, () => {
					reader.invalidate();
				});
			}
			return {
				reader: this.taskQueueService,
				act: this.queueActionRunner
			};
		}
	};
})();
/**
* Services the profile mixes into this plugin's context (the function-
* plugin form — the class's `static inject` is its type mirror). The
* gateway reaches the credential seam through `this.ctx.credentials`.
*/
const inject = ["credentials"];
/**
* Typed access to the injected credentials seam. Deliberately a cast, not
* an import of @deepseek-ai/dsh-credentials: that package's cordis
* augmentation would register this package in the typert host face and
* fail the Remote-artifacts gate (see balance.ts).
*/
function credentialsOf(ctx) {
	return ctx.credentials;
}
const name = "clawock-dsh";
function apply(ctx, config = {}) {
	ctx.plugin(ClawockStudioGateway, config);
}
export { ClawockStudioGateway, apply, inject, name };
