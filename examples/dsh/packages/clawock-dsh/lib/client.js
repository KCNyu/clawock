window.__ModuleLoader__.load({
  id: "clawock-dsh",
  factory: (require) => {
    var module = { exports: {} };
    var exports = module.exports;
    Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });
const { defineStore } = require("@deepseek-ai/dsh-client-store");
const React = require("react");
// node_modules/zod/v4/core/util.js
function getEnumValues(entries) {
	const numericValues = Object.values(entries).filter((v) => typeof v === "number");
	return Object.entries(entries).filter(([k, _]) => numericValues.indexOf(+k) === -1).map(([_, v]) => v);
}
function joinValues(array, separator = "|") {
	return array.map((val) => stringifyPrimitive(val)).join(separator);
}
function jsonStringifyReplacer(_, value) {
	if (typeof value === "bigint") return value.toString();
	return value;
}
var Cached = class {
	constructor(getter) {
		this._getter = getter;
		this._value = void 0;
	}
	get value() {
		const getter = this._getter;
		if (getter !== void 0) {
			this._value = getter();
			this._getter = void 0;
		}
		return this._value;
	}
};
function cached(getter) {
	return new Cached(getter);
}
function nullish(input) {
	return input === null || input === void 0;
}
function cleanRegex(source) {
	const start = source.startsWith("^") ? 1 : 0;
	const end = source.endsWith("$") ? source.length - 1 : source.length;
	return source.slice(start, end);
}
function floatSafeRemainder(val, step) {
	const ratio = val / step;
	const roundedRatio = Math.round(ratio);
	const tolerance = 4 * Number.EPSILON * Math.max(Math.abs(ratio), 1);
	if (Math.abs(ratio - roundedRatio) < tolerance) return 0;
	return ratio - roundedRatio;
}
const EVALUATING = /* @__PURE__*/ Symbol("evaluating");
function defineLazy(object, key, getter) {
	let value = void 0;
	Object.defineProperty(object, key, {
		get() {
			if (value === EVALUATING) return;
			if (value === void 0) {
				value = EVALUATING;
				value = getter();
			}
			return value;
		},
		set(v) {
			Object.defineProperty(object, key, { value: v });
		},
		configurable: true
	});
}
function assignProp(target, prop, value) {
	Object.defineProperty(target, prop, {
		value,
		writable: true,
		enumerable: true,
		configurable: true
	});
}
/**
* Whichever object a def's `shape` currently answers from: the one the caller passed until the first read, the frozen copy after it.
*
* Its keys and descriptors read without invoking anything, which is what lets a discriminated union check its discriminator, and the cycle walk read a shape, without resolving a getter that references the schema being constructed. A def that answers `shape` from an accessor of its own has none.
*/
function rawShape(def) {
	const desc = Object.getOwnPropertyDescriptor(def, "shape");
	return desc?.get ? desc.get.raw : desc?.value;
}
function sourceShape(schema) {
	return rawShape(schema._zod.def) ?? schema._zod.def.shape;
}
function deferProp(target, key, getter) {
	Object.defineProperty(target, key, {
		get() {
			const value = getter();
			assignProp(this, key, value);
			return value;
		},
		enumerable: true,
		configurable: true
	});
}
function putProp(target, key, value) {
	if (key in target) assignProp(target, key, value);
	else target[key] = value;
}
/**
* Copies `keys` of `source`'s shape onto `target`, each value passed through `wrap`.
*
* A key the source has resolved is copied through now, so the derived shape states it outright and nothing has to resolve it to learn what it holds. A key the source still defers stays deferred, and reads back through the source's own `shape`, so it resolves once and both shapes get that one schema.
*/
function mirrorShape(target, source, keys, wrap) {
	const raw = sourceShape(source);
	for (const key of keys) {
		const desc = Object.getOwnPropertyDescriptor(raw, key);
		if (!desc.enumerable) continue;
		if (desc.get) deferProp(target, key, () => {
			const value = source._zod.def.shape[key];
			return wrap ? wrap(value, key) : value;
		});
		else putProp(target, key, wrap ? wrap(desc.value, key) : desc.value);
	}
}
function mirrorProps(target, source) {
	for (const key of Reflect.ownKeys(source)) {
		const desc = Object.getOwnPropertyDescriptor(source, key);
		if (!desc.enumerable) continue;
		if (desc.get) deferProp(target, key, () => source[key]);
		else putProp(target, key, desc.value);
	}
}
function mergeDefs(...defs) {
	const mergedDescriptors = {};
	for (const def of defs) {
		const descriptors = Object.getOwnPropertyDescriptors(def);
		Object.assign(mergedDescriptors, descriptors);
	}
	return Object.defineProperties({}, mergedDescriptors);
}
function esc$1(str) {
	return JSON.stringify(str);
}
function slugify(input) {
	return input.toLowerCase().trim().replace(/[^\w\s-]/g, "").replace(/[\s_-]+/g, "-").replace(/^-+|-+$/g, "");
}
const captureStackTrace = "captureStackTrace" in Error ? Error.captureStackTrace : (..._args) => {};
function isObject(data) {
	return typeof data === "object" && data !== null && !Array.isArray(data);
}
const allowsEval = /* @__PURE__*/ cached(() => {
	if (globalConfig.jitless) return false;
	if (typeof navigator !== "undefined" && navigator?.userAgent?.includes("Cloudflare")) return false;
	try {
		new Function("");
		return true;
	} catch (_) {
		return false;
	}
});
function isPlainObject(o) {
	if (isObject(o) === false) return false;
	const ctor = o.constructor;
	if (ctor === void 0) return true;
	if (typeof ctor !== "function") return true;
	const prot = ctor.prototype;
	if (isObject(prot) === false) return false;
	if (Object.prototype.hasOwnProperty.call(prot, "isPrototypeOf") === false) return false;
	return true;
}
function shallowClone(o) {
	if (isPlainObject(o)) return { ...o };
	if (Array.isArray(o)) return [...o];
	if (o instanceof Map) return new Map(o);
	if (o instanceof Set) return new Set(o);
	return o;
}
const propertyKeyTypes = /* @__PURE__*/ new Set([
	"string",
	"number",
	"symbol"
]);
function escapeRegex(str) {
	return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
function clone(inst, def, params) {
	const cl = new inst._zod.constr(def ?? inst._zod.def);
	if (!def || params?.parent) cl._zod.parent = inst;
	return cl;
}
function normalizeParams(_params) {
	const params = _params;
	if (!params) return {};
	if (typeof params === "string") return { error: () => params };
	if (params?.message !== void 0) {
		if (params?.error !== void 0) throw new Error("Cannot specify both `message` and `error` params");
		params.error = params.message;
	}
	delete params.message;
	if (typeof params.error === "string") return {
		...params,
		error: () => params.error
	};
	return params;
}
function stringifyPrimitive(value) {
	if (typeof value === "bigint") return value.toString() + "n";
	if (typeof value === "string") return `"${value}"`;
	return `${value}`;
}
function optionalKeys(shape) {
	return Object.keys(shape).filter((k) => {
		return shape[k]._zod.optin !== void 0 && shape[k]._zod.optout === "optional";
	});
}
const NUMBER_FORMAT_RANGES = /*@__PURE__*/ (() => ({
	safeint: [Number.MIN_SAFE_INTEGER, Number.MAX_SAFE_INTEGER],
	int32: [-0x80000000, 0x7fffffff],
	uint32: [0, 0xffffffff],
	float32: [-34028234663852886e22, 34028234663852886e22],
	float64: [-Number.MAX_VALUE, Number.MAX_VALUE]
}))();
const BIGINT_FORMAT_RANGES = {
	int64: [/* @__PURE__*/ BigInt("-9223372036854775808"), /* @__PURE__*/ BigInt("9223372036854775807")],
	uint64: [/* @__PURE__*/ BigInt(0), /* @__PURE__*/ BigInt("18446744073709551615")]
};
function pick(schema, mask) {
	const currDef = schema._zod.def;
	const checks = currDef.checks;
	if (checks && checks.length > 0) throw new Error(".pick() cannot be used on object schemas containing refinements");
	const newShape = {};
	mirrorShape(newShape, schema, maskedKeys(schema, mask));
	return clone(schema, mergeDefs(currDef, {
		shape: newShape,
		checks: []
	}));
}
function maskedKeys(schema, mask) {
	const raw = sourceShape(schema);
	const keys = [];
	for (const key of Reflect.ownKeys(mask)) {
		if (!Object.getOwnPropertyDescriptor(raw, key)?.enumerable) throw new Error(`Unrecognized key: "${String(key)}"`);
		if (mask[key]) keys.push(key);
	}
	return keys;
}
function omit(schema, mask) {
	const currDef = schema._zod.def;
	const checks = currDef.checks;
	if (checks && checks.length > 0) throw new Error(".omit() cannot be used on object schemas containing refinements");
	const omitted = new Set(maskedKeys(schema, mask));
	const newShape = {};
	mirrorShape(newShape, schema, Reflect.ownKeys(sourceShape(schema)).filter((key) => !omitted.has(key)));
	return clone(schema, mergeDefs(currDef, {
		shape: newShape,
		checks: []
	}));
}
function extend(schema, shape) {
	if (!isPlainObject(shape)) throw new Error("Invalid input to extend: expected a plain object");
	const checks = schema._zod.def.checks;
	if (checks && checks.length > 0) {
		const existingShape = sourceShape(schema);
		for (const key of Reflect.ownKeys(shape)) if (Object.getOwnPropertyDescriptor(existingShape, key) !== void 0) throw new Error("Cannot overwrite keys on object schemas containing refinements. Use `.safeExtend()` instead.");
	}
	return clone(schema, mergeDefs(schema._zod.def, { shape: extended(schema, shape) }));
}
function extended(schema, shape) {
	const newShape = {};
	mirrorShape(newShape, schema, Reflect.ownKeys(sourceShape(schema)));
	mirrorProps(newShape, shape);
	return newShape;
}
function safeExtend(schema, shape) {
	if (!isPlainObject(shape)) throw new Error("Invalid input to safeExtend: expected a plain object");
	return clone(schema, mergeDefs(schema._zod.def, { shape: extended(schema, shape) }));
}
function merge(a, b) {
	if (!b?._zod?.def) throw new Error("Invalid input to merge: expected an object schema. To merge a plain shape, use `.extend()`.");
	if (a._zod.def.checks?.length) throw new Error(".merge() cannot be used on object schemas containing refinements. Use .safeExtend() instead.");
	const newShape = {};
	mirrorShape(newShape, a, Reflect.ownKeys(sourceShape(a)));
	mirrorShape(newShape, b, Reflect.ownKeys(sourceShape(b)));
	return clone(a, mergeDefs(a._zod.def, {
		shape: newShape,
		get catchall() {
			return b._zod.def.catchall;
		},
		checks: b._zod.def.checks ?? []
	}));
}
function partial(Class, schema, mask, name = "partial") {
	const checks = schema._zod.def.checks;
	if (checks && checks.length > 0) throw new Error(`.${name}() cannot be used on object schemas containing refinements`);
	const selected = mask ? new Set(maskedKeys(schema, mask)) : void 0;
	const newShape = {};
	mirrorShape(newShape, schema, Reflect.ownKeys(sourceShape(schema)), Class && ((value, key) => selected && !selected.has(key) ? value : new Class({
		type: "optional",
		innerType: value
	})));
	return clone(schema, mergeDefs(schema._zod.def, {
		shape: newShape,
		checks: []
	}));
}
function required(Class, schema, mask) {
	const selected = mask ? new Set(maskedKeys(schema, mask)) : void 0;
	const newShape = {};
	mirrorShape(newShape, schema, Reflect.ownKeys(sourceShape(schema)), (value, key) => selected && !selected.has(key) ? value : new Class({
		type: "nonoptional",
		innerType: value
	}));
	return clone(schema, mergeDefs(schema._zod.def, { shape: newShape }));
}
function aborted(x, startIndex = 0) {
	if (x.aborted === true) return true;
	for (let i = startIndex; i < x.issues.length; i++) if (x.issues[i]?.continue !== true) return true;
	return false;
}
function explicitlyAborted(x, startIndex = 0) {
	if (x.aborted === true) return true;
	for (let i = startIndex; i < x.issues.length; i++) if (x.issues[i]?.continue === false) return true;
	return false;
}
function prefixIssues(path, issues) {
	return issues.map((iss) => {
		var _a;
		(_a = iss).path ?? (_a.path = []);
		iss.path.unshift(path);
		return iss;
	});
}
function unwrapMessage(message) {
	return typeof message === "string" ? message : message?.message;
}
/** The leading size checks of `defChecks` that set an upper bound, each paired with it. */
function sizeCaps(defChecks) {
	const caps = [];
	for (const ch of defChecks ?? []) {
		const d = ch._zod.def;
		if (!/_(length|size)$|_equals$/.test(d.check)) break;
		const max = d.maximum ?? d.length ?? d.size;
		if (max >= 0) caps.push([max, ch]);
	}
	return caps;
}
function attachSchema(issues, start, inst) {
	var _a;
	for (let i = start; i < issues.length; i++) (_a = issues[i]).schema ?? (_a.schema = inst);
}
function finalizeIssue(iss, ctx, config) {
	var _a;
	const traits = iss.inst?._zod?.traits;
	if (traits?.has("$ZodType")) {
		if (traits.has("$ZodCheck")) (_a = iss).schema ?? (_a.schema = iss.inst);
		else iss.schema = iss.inst;
	}
	const schemaError = iss.schema !== iss.inst ? iss.schema?._zod.def?.error : void 0;
	const message = iss.message ? iss.message : unwrapMessage(iss.inst?._zod.def?.error?.(iss)) ?? unwrapMessage(schemaError?.(iss)) ?? unwrapMessage(ctx?.error?.(iss)) ?? unwrapMessage(config.customError?.(iss)) ?? unwrapMessage(config.localeError?.(iss)) ?? "Invalid input";
	const full = {};
	for (const k of Object.keys(iss)) {
		if (k === "inst" || k === "schema" || k === "continue" || k === "input" || k === "__proto__") continue;
		full[k] = iss[k];
	}
	full.path ?? (full.path = []);
	full.message = message;
	if (ctx?.reportInput) full.input = iss.input;
	return full;
}
const highSurrogate = /[\uD800-\uDBFF]/;
function codePointLength(str) {
	const units = str.length;
	if (!highSurrogate.test(str)) return units;
	let count = units;
	for (let i = 0; i < units - 1; i++) if ((str.charCodeAt(i) & 64512) === 55296 && (str.charCodeAt(i + 1) & 64512) === 56320) {
		count--;
		i++;
	}
	return count;
}
function getLengthableOrigin(input) {
	if (Array.isArray(input)) return "array";
	if (typeof input === "string") return "string";
	return "unknown";
}
function parsedType(data) {
	const t = typeof data;
	switch (t) {
		case "number": return Number.isNaN(data) ? "nan" : "number";
		case "object": {
			if (data === null) return "null";
			if (Array.isArray(data)) return "array";
			const obj = data;
			if (obj && Object.getPrototypeOf(obj) !== Object.prototype && "constructor" in obj && obj.constructor) return obj.constructor.name;
		}
	}
	return t;
}
function issue(...args) {
	const [iss, input, inst] = args;
	if (typeof iss === "string") return {
		message: iss,
		code: "custom",
		input,
		inst
	};
	return { ...iss };
}
/**
* Installs a trait's members on its prototype. Each value builds that member for the instance on first read; the built value shadows the accessor as an own property, so a detached `const { parse } = schema` keeps working.
*
* Call this from a `proto` initializer, which runs once per prototype — never per instance.
*/
function members(proto, table) {
	for (const key in table) {
		const desc = Object.getOwnPropertyDescriptor(table, key);
		if (desc.get) Object.defineProperty(proto, key, {
			...desc,
			enumerable: false
		});
		else defineBound(proto, key, desc.value);
	}
}
/** Shadows a prototype member with an own value, so a getter that builds from the instance runs once. */
function own(inst, key, value, enumerable = true) {
	Object.defineProperty(inst, key, {
		configurable: true,
		writable: true,
		enumerable,
		value
	});
	return value;
}
/** Like {@link own}, for a member that was never an own data property and has to stay out of `Object.keys`. */
function hide(inst, key, value) {
	return own(inst, key, value, false);
}
/** Adds members a table derives from the instance: each builds on first read and shadows as own data, and assignment shadows the same way, as when these were own properties. */
/*@__NO_SIDE_EFFECTS__*/
function derived(computes, table) {
	for (const key in computes) {
		const compute = computes[key];
		Object.defineProperty(table, key, {
			configurable: true,
			enumerable: true,
			get() {
				return own(this, key, compute(this));
			},
			set(value) {
				own(this, key, value);
			}
		});
	}
	return table;
}
function defineBound(proto, key, fn) {
	Object.defineProperty(proto, key, {
		configurable: true,
		get() {
			return this == null ? fn : own(this, key, fn.bind(this));
		},
		set(value) {
			own(this, key, value);
		}
	});
}
/** Returns the prototype to install on, or `undefined` if this group is already installed on it. */
function claim(inst, sentinel) {
	const proto = Object.getPrototypeOf(inst);
	return sentinel in proto ? void 0 : proto;
}
let installing;
let broke = false;
const breaker = {
	configurable: true,
	get() {
		broke = true;
	}
};
/**
* Installs a lazily-derived internal on the `_zod` prototype of `inst`'s
* constructor, computed from the internals object itself and cached there on
* first read. One accessor per constructor rather than one per instance.
*/
function defineLazyInternal(inst, key, compute) {
	const proto = Object.getPrototypeOf(inst._zod);
	if (key in proto && installing !== inst._zod) {
		installing = void 0;
		return;
	}
	installing = inst._zod;
	Object.defineProperty(proto, key, {
		configurable: true,
		get() {
			Object.defineProperty(this, key, breaker);
			const outer = broke;
			broke = false;
			try {
				const value = compute(this);
				if (broke) delete this[key];
				else Object.defineProperty(this, key, {
					configurable: true,
					writable: true,
					value
				});
				broke = broke || outer;
				return value;
			} catch (err) {
				delete this[key];
				broke = broke || outer;
				throw err;
			}
		},
		set(value) {
			Object.defineProperty(this, key, {
				configurable: true,
				writable: true,
				value
			});
		}
	});
}
/**
* Installs `key` on `inst`'s prototype, computed by `make` on first read and cached there as an own
* data property. One accessor per constructor rather than one per instance, because an own accessor
* puts every instance after the first into v8 dictionary mode. The key doubles as the sentinel.
*/
function installLazyProp(inst, key, make, enumerable) {
	const proto = claim(inst, key);
	if (!proto) return;
	Object.defineProperty(proto, key, {
		configurable: true,
		get() {
			const desc = {
				configurable: true,
				writable: true,
				enumerable,
				value: void 0
			};
			Object.defineProperty(this, key, desc);
			desc.value = make(this);
			Object.defineProperty(this, key, desc);
			return desc.value;
		},
		set(value) {
			Object.defineProperty(this, key, {
				configurable: true,
				writable: true,
				enumerable,
				value
			});
		}
	});
}
/** Marks the thunk `_catch` synthesises for a constant catch value. `Function.length` cannot tell that thunk from a user callback — rest and defaulted parameters both report arity 0 — and a user callback reads `ctx.error`, whose issues only finalize correctly against the caller's per-parse error map. Provenance can say what arity cannot. A plain string key rather than `Symbol.for`, whose call at module scope no bundler can prove pure — the same shape that anchored `urlCanParse` into every build. */
const CONSTANT_CATCH = "~constantCatch";
/** Wraps a constant catch value in a thunk tagged with {@link CONSTANT_CATCH}. */
function constantCatch(value) {
	const fn = () => value;
	fn[CONSTANT_CATCH] = true;
	return fn;
}
// node_modules/zod/v4/core/core.js
var _a$1;
const _zodDesc = {
	value: void 0,
	enumerable: false
};
let _E = "captureStackTrace" in Error ? Error : null;
function newError(Definition) {
	const E = _E;
	if (E) {
		const saved = E.stackTraceLimit;
		if (typeof saved === "number") {
			try {
				E.stackTraceLimit = 0;
			} catch {
				_E = null;
				return new Definition();
			}
			try {
				return new Definition();
			} finally {
				E.stackTraceLimit = saved;
			}
		}
	}
	return new Definition();
}
/*@__NO_SIDE_EFFECTS__*/
function $constructor(name, initializer,
/** This trait's members, installed once on every prototype that composes it. They cannot be declared in the initializer above: that runs per instance, and the prototype is shared. */
proto, params) {
	function Internals(def) {
		this.def = def;
		this.constr = _;
		this.traits = /* @__PURE__ */ new Set();
	}
	Internals.prototype = {};
	const protoMembers = proto;
	const initialized = protoMembers && /* @__PURE__ */ new WeakSet();
	function init(inst, def) {
		if (!inst._zod) {
			_zodDesc.value = new Internals(def);
			try {
				Object.defineProperty(inst, "_zod", _zodDesc);
			} finally {
				_zodDesc.value = void 0;
			}
		} else if (inst._zod.traits.has(name)) return;
		inst._zod.traits.add(name);
		initializer(inst, def);
		if (initialized) {
			const own = Object.getPrototypeOf(inst);
			const ctorProto = inst._zod.constr.prototype;
			let up = own;
			while (up && up !== ctorProto) up = Object.getPrototypeOf(up);
			const target = up ?? own;
			if (!initialized.has(target)) {
				initialized.add(target);
				members(target, protoMembers);
			}
		}
		const proto = _.prototype;
		for (const k in proto) {
			if (!Object.prototype.hasOwnProperty.call(proto, k)) continue;
			if (!(k in inst)) inst[k] = proto[k].bind(inst);
		}
	}
	const Parent = params?.Parent ?? Object;
	class Definition extends Parent {}
	Object.defineProperty(Definition, "name", { value: name });
	function _(def) {
		const inst = params?.Parent ? newError(Definition) : this;
		init(inst, def);
		const deferred = inst._zod.deferred;
		if (deferred) {
			for (const fn of deferred) fn();
			inst._zod.deferred = void 0;
		}
		const pp = globalThis.__zod_globalConfig?.postProcessor;
		if (pp) pp(inst);
		return inst;
	}
	Object.defineProperty(_, "init", { value: init });
	Object.defineProperty(_, Symbol.hasInstance, { value: (inst) => {
		if (params?.Parent && inst instanceof params.Parent) return true;
		return inst?._zod?.traits?.has(name);
	} });
	Object.defineProperty(_, "name", { value: name });
	return _;
}
var $ZodAsyncError = class extends Error {
	constructor() {
		super(`Encountered Promise during synchronous parse. Use .parseAsync() instead.`);
	}
};
var $ZodEncodeError = class extends Error {
	constructor(name) {
		super(`Encountered unidirectional transform during encode: ${name}`);
		this.name = "ZodEncodeError";
	}
};
(_a$1 = globalThis).__zod_globalConfig ?? (_a$1.__zod_globalConfig = {});
const globalConfig = globalThis.__zod_globalConfig;
function config(newConfig) {
	if (newConfig) Object.assign(globalConfig, newConfig);
	return globalConfig;
}
// node_modules/zod/v4/core/errors.js
function _getMessage() {
	const internals = this._zod;
	internals.message ?? (internals.message = JSON.stringify(internals.def, jsonStringifyReplacer, 2));
	return internals.message;
}
function _setMessage(value) {
	this._zod.message = value;
}
const _messageDesc = {
	get: _getMessage,
	set: _setMessage,
	enumerable: true,
	configurable: true
};
const _issuesDesc = {
	value: void 0,
	enumerable: false
};
const _installedToString = /* @__PURE__ */ new WeakSet([Object.prototype, Error.prototype]);
const initializer$1 = (inst, def) => {
	inst.name = "$ZodError";
	_issuesDesc.value = def;
	Object.defineProperty(inst, "issues", _issuesDesc);
	_issuesDesc.value = void 0;
	Object.defineProperty(inst, "message", _messageDesc);
	const proto = Object.getPrototypeOf(inst);
	if (!_installedToString.has(proto)) {
		_installedToString.add(proto);
		Object.defineProperty(proto, "toString", {
			configurable: true,
			enumerable: false,
			get() {
				const value = () => this.message;
				Object.defineProperty(this, "toString", {
					value,
					configurable: true,
					writable: true
				});
				return value;
			},
			set(value) {
				Object.defineProperty(this, "toString", {
					value,
					configurable: true,
					writable: true
				});
			}
		});
	}
};
const $ZodError = /* @__PURE__ */ $constructor("$ZodError", initializer$1);
/** Get-or-create `obj[key]` as an own data property. A path segment naming an inherited member
* ("toString", "constructor") would otherwise read through to the prototype, and assigning
* "__proto__" would hit the setter instead of creating a key. */
function node(obj, key, make) {
	if (!Object.prototype.hasOwnProperty.call(obj, key)) {
		if (key === "__proto__") Object.defineProperty(obj, key, {
			value: make(),
			writable: true,
			enumerable: true,
			configurable: true
		});
		else obj[key] = make();
	}
	return obj[key];
}
function flattenError(error, mapper = (issue) => issue.message) {
	const fieldErrors = {};
	const formErrors = [];
	for (const sub of error.issues) if (sub.path.length > 0) node(fieldErrors, sub.path[0], () => []).push(mapper(sub));
	else formErrors.push(mapper(sub));
	return {
		formErrors,
		fieldErrors
	};
}
function formatError(error, mapper = (issue) => issue.message) {
	const fieldErrors = { _errors: [] };
	const processError = (error, path = []) => {
		for (const issue of error.issues) if (issue.code === "invalid_union" && issue.errors.length) issue.errors.map((issues) => processError({ issues }, [...path, ...issue.path]));
		else if (issue.code === "invalid_key") processError({ issues: issue.issues }, [...path, ...issue.path]);
		else if (issue.code === "invalid_element") processError({ issues: issue.issues }, [...path, ...issue.path]);
		else {
			const fullpath = [...path, ...issue.path];
			if (fullpath.length === 0) fieldErrors._errors.push(mapper(issue));
			else {
				let curr = fieldErrors;
				let i = 0;
				while (i < fullpath.length) {
					const el = fullpath[i];
					const terminal = i === fullpath.length - 1;
					if (el === "_errors") {
						if (terminal) curr._errors.push(mapper(issue));
						i++;
						continue;
					}
					if (!Object.prototype.hasOwnProperty.call(curr, el)) Object.defineProperty(curr, el, {
						value: { _errors: [] },
						enumerable: true,
						writable: true,
						configurable: true
					});
					const node = curr[el];
					if (terminal) node._errors.push(mapper(issue));
					curr = node;
					i++;
				}
			}
		}
	};
	processError(error);
	return fieldErrors;
}
// node_modules/zod/v4/core/parse.js
function finalizeParams(callee, params) {
	return {
		callee: params?.callee ?? callee,
		Err: params?.Err
	};
}
const _parse = (_Err) => {
	const fn = (schema, value, _ctx, _params) => {
		const ctx = _ctx ? {
			..._ctx,
			async: false
		} : { async: false };
		const result = schema._zod.run({
			value,
			issues: []
		}, ctx);
		if (result instanceof Promise) throw new $ZodAsyncError();
		if (result.issues.length) {
			const e = new ((_params?.Err) ?? _Err)(result.issues.map((iss) => finalizeIssue(iss, ctx, config())));
			captureStackTrace(e, _params?.callee ?? fn);
			throw e;
		}
		return result.value;
	};
	return fn;
};
const _parseAsync = (_Err) => {
	const fn = async (schema, value, _ctx, params) => {
		const ctx = _ctx ? {
			..._ctx,
			async: true
		} : { async: true };
		let result = schema._zod.run({
			value,
			issues: []
		}, ctx);
		if (result instanceof Promise) result = await result;
		if (result.issues.length) {
			const e = new ((params?.Err) ?? _Err)(result.issues.map((iss) => finalizeIssue(iss, ctx, config())));
			captureStackTrace(e, params?.callee ?? fn);
			throw e;
		}
		return result.value;
	};
	return fn;
};
const _safeParse = (_Err) => (schema, value, _ctx) => {
	const ctx = _ctx ? {
		..._ctx,
		async: false
	} : { async: false };
	const result = schema._zod.run({
		value,
		issues: []
	}, ctx);
	if (result instanceof Promise) throw new $ZodAsyncError();
	return result.issues.length ? failure(_Err, result.issues, ctx) : {
		success: true,
		data: result.value
	};
};
function failure(Err, issues, ctx) {
	let error;
	return {
		success: false,
		get error() {
			if (!error) {
				error = new Err(issues.map((iss) => finalizeIssue(iss, ctx, config())));
				issues = void 0;
				ctx = void 0;
			}
			return error;
		},
		set error(e) {
			error = e;
			issues = void 0;
			ctx = void 0;
		}
	};
}
const _safeParseAsync = (_Err) => async (schema, value, _ctx) => {
	const ctx = _ctx ? {
		..._ctx,
		async: true
	} : { async: true };
	let result = schema._zod.run({
		value,
		issues: []
	}, ctx);
	if (result instanceof Promise) result = await result;
	return result.issues.length ? failure(_Err, result.issues, ctx) : {
		success: true,
		data: result.value
	};
};
const COMPILE_INVALID = /* @__PURE__ */ Symbol.for("zod.compile.invalid");
const COMPILE_FALLBACK = /* @__PURE__ */ Symbol.for("zod.compile.fallback");
const validate = ((schema, value, _ctx) => {
	const validator = schema._zod.bag.validator;
	if (validator !== void 0) {
		if (validator(value) !== COMPILE_INVALID) return true;
		if (validator.definite === true && _ctx === void 0) return false;
	}
	return validateFallback(schema, value, _ctx);
});
function validateFallback(schema, value, _ctx) {
	const ctx = _ctx ? {
		..._ctx,
		async: false,
		abortEarly: true
	} : {
		async: false,
		abortEarly: true
	};
	const fallbackRun = schema._zod.bag.fallbackRun;
	let result;
	if (fallbackRun) {
		ctx[COMPILE_FALLBACK] = true;
		result = fallbackRun({
			value,
			issues: []
		}, ctx);
	} else result = schema._zod.run({
		value,
		issues: []
	}, ctx);
	if (result instanceof Promise) throw new $ZodAsyncError();
	return result.issues.length === 0;
}
const validateAsync$1 = async (schema, value, _ctx) => {
	const ctx = _ctx ? {
		..._ctx,
		async: true,
		abortEarly: true
	} : {
		async: true,
		abortEarly: true
	};
	let result = schema._zod.run({
		value,
		issues: []
	}, ctx);
	if (result instanceof Promise) result = await result;
	return result.issues.length === 0;
};
const _encode = (_Err) => {
	const parse = _parse(_Err);
	const fn = (schema, value, _ctx, _params) => {
		const ctx = _ctx ? {
			..._ctx,
			direction: "backward"
		} : { direction: "backward" };
		return parse(schema, value, ctx, finalizeParams(fn, _params));
	};
	return fn;
};
const _decode = (_Err) => {
	const parse = _parse(_Err);
	const fn = (schema, value, _ctx, _params) => {
		return parse(schema, value, _ctx, finalizeParams(fn, _params));
	};
	return fn;
};
const _encodeAsync = (_Err) => {
	const parseAsync = _parseAsync(_Err);
	const fn = async (schema, value, _ctx, _params) => {
		const ctx = _ctx ? {
			..._ctx,
			direction: "backward"
		} : { direction: "backward" };
		return await parseAsync(schema, value, ctx, finalizeParams(fn, _params));
	};
	return fn;
};
const _decodeAsync = (_Err) => {
	const parseAsync = _parseAsync(_Err);
	const fn = async (schema, value, _ctx, _params) => {
		return await parseAsync(schema, value, _ctx, finalizeParams(fn, _params));
	};
	return fn;
};
const _safeEncode = (_Err) => (schema, value, _ctx) => {
	const ctx = _ctx ? {
		..._ctx,
		direction: "backward"
	} : { direction: "backward" };
	return _safeParse(_Err)(schema, value, ctx);
};
const _safeDecode = (_Err) => (schema, value, _ctx) => {
	return _safeParse(_Err)(schema, value, _ctx);
};
const _safeEncodeAsync = (_Err) => async (schema, value, _ctx) => {
	const ctx = _ctx ? {
		..._ctx,
		direction: "backward"
	} : { direction: "backward" };
	return _safeParseAsync(_Err)(schema, value, ctx);
};
const _safeDecodeAsync = (_Err) => async (schema, value, _ctx) => {
	return _safeParseAsync(_Err)(schema, value, _ctx);
};
// node_modules/zod/v4/core/regexes.js
/**
* @deprecated CUID v1 is deprecated by its authors due to information leakage
* (timestamps embedded in the id). Use {@link cuid2} instead.
* See https://github.com/paralleldrive/cuid.
*/
const cuid = /^[cC][0-9a-z]{6,}$/;
const cuid2 = /^[0-9a-z]+$/;
const ulid = /^[0-7][0-9A-HJKMNP-TV-Za-hjkmnp-tv-z]{25}$/;
const xid = /^[0-9a-vA-V]{20}$/;
const ksuid = /^[A-Za-z0-9]{27}$/;
const nanoid = /^[a-zA-Z0-9_-]{21}$/;
function nanoidOfLength(length) {
	return new RegExp(`^[a-zA-Z0-9_-]{${length}}$`);
}
/** ISO 8601-1 duration regex. Does not support the 8601-2 extensions like negative durations or fractional/negative components. */
const duration = /^P(?:(\d+W)|(?!.*W)(?=\d|T\d)(\d+Y)?(\d+M)?(\d+D)?(T(?=\d)(\d+H)?(\d+M)?(\d+([.,]\d+)?S)?)?)$/;
/** A regex for any UUID-like identifier: 8-4-4-4-12 hex pattern */
const guid = /^([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$/;
/** Returns a regex for validating an RFC 9562/4122 UUID.
*
* @param version Optionally specify a version 1-8. If no version is specified, all versions are supported. */
const uuid = (version) => {
	if (!version) return /^([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}|00000000-0000-0000-0000-000000000000|ffffffff-ffff-ffff-ffff-ffffffffffff)$/;
	return new RegExp(`^([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-${version}[0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12})$`);
};
/** Practical email validation */
const email = /^(?:[A-Za-z0-9_'+\-]+\.)*[A-Za-z0-9_'+\-]*[A-Za-z0-9_+-]@(?:[A-Za-z0-9][A-Za-z0-9\-]*\.)+[A-Za-z]{2,}$/;
const _emoji$1 = `^(?=[\\s\\S]*[\\p{Extended_Pictographic}\\p{Regional_Indicator}\\u20E3])[\\p{Extended_Pictographic}\\p{Emoji_Component}]+$`;
function emoji() {
	return new RegExp(_emoji$1, "u");
}
const ipv4 = /^(?:(?:25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9][0-9]|[0-9])\.){3}(?:25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9][0-9]|[0-9])$/;
const ipv6 = /^(([0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}|([0-9a-fA-F]{1,4}:){1,7}:|([0-9a-fA-F]{1,4}:){1,6}:[0-9a-fA-F]{1,4}|([0-9a-fA-F]{1,4}:){1,5}(:[0-9a-fA-F]{1,4}){1,2}|([0-9a-fA-F]{1,4}:){1,4}(:[0-9a-fA-F]{1,4}){1,3}|([0-9a-fA-F]{1,4}:){1,3}(:[0-9a-fA-F]{1,4}){1,4}|([0-9a-fA-F]{1,4}:){1,2}(:[0-9a-fA-F]{1,4}){1,5}|[0-9a-fA-F]{1,4}:((:[0-9a-fA-F]{1,4}){1,6})|:((:[0-9a-fA-F]{1,4}){1,7}|:))$/;
const cidrv4 = /^((25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9][0-9]|[0-9])\.){3}(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9][0-9]|[0-9])\/([0-9]|[1-2][0-9]|3[0-2])$/;
const cidrv6 = /^(([0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}|([0-9a-fA-F]{1,4}:){1,7}:|([0-9a-fA-F]{1,4}:){1,6}:[0-9a-fA-F]{1,4}|([0-9a-fA-F]{1,4}:){1,5}(:[0-9a-fA-F]{1,4}){1,2}|([0-9a-fA-F]{1,4}:){1,4}(:[0-9a-fA-F]{1,4}){1,3}|([0-9a-fA-F]{1,4}:){1,3}(:[0-9a-fA-F]{1,4}){1,4}|([0-9a-fA-F]{1,4}:){1,2}(:[0-9a-fA-F]{1,4}){1,5}|[0-9a-fA-F]{1,4}:((:[0-9a-fA-F]{1,4}){1,6})|:((:[0-9a-fA-F]{1,4}){1,7}|:))\/(12[0-8]|1[01][0-9]|[1-9]?[0-9])$/;
const base64 = /^$|^(?:[0-9a-zA-Z+/]{4})*(?:(?:[0-9a-zA-Z+/]{2}==)|(?:[0-9a-zA-Z+/]{3}=))?$/;
const base64url = /^(?:[A-Za-z0-9_-]{4})*(?:[A-Za-z0-9_-]{2,3})?$/;
const httpProtocol = /^https?$/;
const e164 = /^\+[1-9]\d{6,14}$/;
const dateSource = `(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))`;
/** Anchors a pattern source. The interpolation lives here rather than at the call site because
* esbuild will not drop a `@__PURE__` call whose own argument interpolates a variable, but it
* will drop `anchor(dateSource)`. Keeping it inline pinned `date` into every bundle. */
function anchor(source) {
	return new RegExp(`^${source}$`);
}
const date = /*@__PURE__*/ anchor(dateSource);
function timeSource(args) {
	const hhmm = `(?:[01]\\d|2[0-3]):[0-5]\\d`;
	return typeof args.precision === "number" ? args.precision === -1 ? `${hhmm}` : args.precision === 0 ? `${hhmm}:[0-5]\\d` : `${hhmm}:[0-5]\\d\\.\\d{${args.precision}}` : args.seconds ? `${hhmm}:[0-5]\\d(?:\\.\\d+)?` : `${hhmm}(?::[0-5]\\d(?:\\.\\d+)?)?`;
}
function time(args) {
	return new RegExp(`^${timeSource(args)}$`);
}
function datetime(args) {
	const opts = ["Z"];
	if (args.offset) opts.push(`([+-](?:[01]\\d|2[0-3]):[0-5]\\d)`);
	const qualified = `${timeSource({
		precision: args.precision,
		seconds: true
	})}(?:${opts.join("|")})`;
	const timeRegex = args.local ? `${qualified}|${timeSource({ precision: args.precision })}` : qualified;
	return new RegExp(`^${dateSource}T(?:${timeRegex})$`);
}
const anyString = /^[\s\S]{0,}$/;
const integer = /^-?\d+$/;
const number$1 = /^-?\d+(?:\.\d+)?$/;
const boolean$1 = /^(?:true|false)$/i;
const lowercase = /^[^A-Z]*$/;
const uppercase = /^[^a-z]*$/;
// node_modules/zod/v4/core/checks.js
const $ZodCheck = /*@__PURE__*/ $constructor("$ZodCheck", (inst, def) => {
	var _a;
	inst._zod ?? (inst._zod = {});
	inst._zod.def = def;
	(_a = inst._zod).onattach ?? (_a.onattach = []);
});
/** Default `when` for length-based checks: run only on non-nullish values with a `length`. */
const _whenHasLength = (payload) => {
	const val = payload.value;
	return !nullish(val) && val.length !== void 0;
};
const numericOriginMap = {
	number: "number",
	bigint: "bigint",
	object: "date"
};
const $ZodCheckLessThan = /*@__PURE__*/ $constructor("$ZodCheckLessThan", (inst, def) => {
	$ZodCheck.init(inst, def);
	const origin = numericOriginMap[typeof def.value];
	inst._zod.check = (payload) => {
		if (def.inclusive ? payload.value <= def.value : payload.value < def.value) return;
		payload.issues.push({
			origin: numericOriginMap[typeof payload.value] ?? origin,
			code: "too_big",
			maximum: typeof def.value === "object" ? def.value.getTime() : def.value,
			input: payload.value,
			inclusive: def.inclusive,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodCheckGreaterThan = /*@__PURE__*/ $constructor("$ZodCheckGreaterThan", (inst, def) => {
	$ZodCheck.init(inst, def);
	const origin = numericOriginMap[typeof def.value];
	inst._zod.check = (payload) => {
		if (def.inclusive ? payload.value >= def.value : payload.value > def.value) return;
		payload.issues.push({
			origin: numericOriginMap[typeof payload.value] ?? origin,
			code: "too_small",
			minimum: typeof def.value === "object" ? def.value.getTime() : def.value,
			input: payload.value,
			inclusive: def.inclusive,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodCheckMultipleOf = /*@__PURE__*/ $constructor("$ZodCheckMultipleOf", (inst, def) => {
	$ZodCheck.init(inst, def);
	inst._zod.check = (payload) => {
		if (typeof payload.value !== typeof def.value) throw new Error("Cannot mix number and bigint in multiple_of check.");
		if (typeof payload.value === "bigint" ? def.value !== BigInt(0) && payload.value % def.value === BigInt(0) : floatSafeRemainder(payload.value, def.value) === 0) return;
		payload.issues.push({
			origin: typeof payload.value,
			code: "not_multiple_of",
			divisor: def.value,
			input: payload.value,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodCheckNumberFormat = /*@__PURE__*/ $constructor("$ZodCheckNumberFormat", (inst, def) => {
	$ZodCheck.init(inst, def);
	def.format = def.format || "float64";
	const isInt = def.format?.includes("int");
	const origin = isInt ? "int" : "number";
	const [minimum, maximum] = NUMBER_FORMAT_RANGES[def.format];
	inst._zod.check = (payload) => {
		const input = payload.value;
		if (isInt) {
			if (!Number.isInteger(input)) {
				payload.issues.push({
					expected: origin,
					format: def.format,
					code: "invalid_type",
					continue: false,
					input,
					inst
				});
				return;
			}
			if (!Number.isSafeInteger(input)) {
				if (input > 0) payload.issues.push({
					input,
					code: "too_big",
					maximum: Number.MAX_SAFE_INTEGER,
					note: "Integers must be within the safe integer range.",
					inst,
					origin,
					inclusive: true,
					continue: !def.abort
				});
				else payload.issues.push({
					input,
					code: "too_small",
					minimum: Number.MIN_SAFE_INTEGER,
					note: "Integers must be within the safe integer range.",
					inst,
					origin,
					inclusive: true,
					continue: !def.abort
				});
				return;
			}
		}
		if (input < minimum) payload.issues.push({
			origin: "number",
			input,
			code: "too_small",
			minimum,
			inclusive: true,
			inst,
			continue: !def.abort
		});
		if (input > maximum) payload.issues.push({
			origin: "number",
			input,
			code: "too_big",
			maximum,
			inclusive: true,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodCheckMaxLength = /*@__PURE__*/ $constructor("$ZodCheckMaxLength", (inst, def) => {
	var _a;
	$ZodCheck.init(inst, def);
	(_a = inst._zod.def).when ?? (_a.when = _whenHasLength);
	inst._zod.check = (payload) => {
		const input = payload.value;
		const units = input.length;
		if ((typeof input === "string" && units > def.maximum ? codePointLength(input) : units) <= def.maximum) return;
		const origin = getLengthableOrigin(input);
		payload.issues.push({
			origin,
			code: "too_big",
			maximum: def.maximum,
			inclusive: true,
			input,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodCheckMinLength = /*@__PURE__*/ $constructor("$ZodCheckMinLength", (inst, def) => {
	var _a;
	$ZodCheck.init(inst, def);
	(_a = inst._zod.def).when ?? (_a.when = _whenHasLength);
	inst._zod.check = (payload) => {
		const input = payload.value;
		const units = input.length;
		if ((typeof input === "string" && units >= def.minimum && units < def.minimum * 2 ? codePointLength(input) : units) >= def.minimum) return;
		const origin = getLengthableOrigin(input);
		payload.issues.push({
			origin,
			code: "too_small",
			minimum: def.minimum,
			inclusive: true,
			input,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodCheckLengthEquals = /*@__PURE__*/ $constructor("$ZodCheckLengthEquals", (inst, def) => {
	var _a;
	$ZodCheck.init(inst, def);
	(_a = inst._zod.def).when ?? (_a.when = _whenHasLength);
	inst._zod.check = (payload) => {
		const input = payload.value;
		const units = input.length;
		const length = typeof input === "string" && units >= def.length && units <= def.length * 2 ? codePointLength(input) : units;
		if (length === def.length) return;
		const origin = getLengthableOrigin(input);
		const tooBig = length > def.length;
		payload.issues.push({
			origin,
			...tooBig ? {
				code: "too_big",
				maximum: def.length
			} : {
				code: "too_small",
				minimum: def.length
			},
			inclusive: true,
			exact: true,
			input: payload.value,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodCheckStringFormat = /*@__PURE__*/ $constructor("$ZodCheckStringFormat", (inst, def) => {
	var _a, _b;
	$ZodCheck.init(inst, def);
	if (def.pattern) (_a = inst._zod).check ?? (_a.check = (payload) => {
		def.pattern.lastIndex = 0;
		if (def.pattern.test(payload.value)) return;
		payload.issues.push({
			origin: "string",
			code: "invalid_format",
			format: def.format,
			input: payload.value,
			...def.pattern ? { pattern: def.pattern.toString() } : {},
			inst,
			continue: !def.abort
		});
	});
	else (_b = inst._zod).check ?? (_b.check = () => {});
});
const $ZodCheckRegex = /*@__PURE__*/ $constructor("$ZodCheckRegex", (inst, def) => {
	$ZodCheckStringFormat.init(inst, def);
	inst._zod.check = (payload) => {
		def.pattern.lastIndex = 0;
		if (def.pattern.test(payload.value)) return;
		payload.issues.push({
			origin: "string",
			code: "invalid_format",
			format: "regex",
			input: payload.value,
			pattern: def.pattern.toString(),
			inst,
			continue: !def.abort
		});
	};
});
const $ZodCheckLowerCase = /*@__PURE__*/ $constructor("$ZodCheckLowerCase", (inst, def) => {
	def.pattern ?? (def.pattern = lowercase);
	$ZodCheckStringFormat.init(inst, def);
});
const $ZodCheckUpperCase = /*@__PURE__*/ $constructor("$ZodCheckUpperCase", (inst, def) => {
	def.pattern ?? (def.pattern = uppercase);
	$ZodCheckStringFormat.init(inst, def);
});
const $ZodCheckIncludes = /*@__PURE__*/ $constructor("$ZodCheckIncludes", (inst, def) => {
	$ZodCheck.init(inst, def);
	const escapedRegex = escapeRegex(def.includes);
	def.pattern = new RegExp(typeof def.position === "number" ? `^.{${def.position},}${escapedRegex}` : escapedRegex);
	inst._zod.check = (payload) => {
		if (payload.value.includes(def.includes, def.position)) return;
		payload.issues.push({
			origin: "string",
			code: "invalid_format",
			format: "includes",
			includes: def.includes,
			input: payload.value,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodCheckStartsWith = /*@__PURE__*/ $constructor("$ZodCheckStartsWith", (inst, def) => {
	$ZodCheck.init(inst, def);
	const pattern = new RegExp(`^${escapeRegex(def.prefix)}.*`);
	def.pattern ?? (def.pattern = pattern);
	inst._zod.check = (payload) => {
		if (payload.value.startsWith(def.prefix)) return;
		payload.issues.push({
			origin: "string",
			code: "invalid_format",
			format: "starts_with",
			prefix: def.prefix,
			input: payload.value,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodCheckEndsWith = /*@__PURE__*/ $constructor("$ZodCheckEndsWith", (inst, def) => {
	$ZodCheck.init(inst, def);
	const pattern = new RegExp(`.*${escapeRegex(def.suffix)}$`);
	def.pattern ?? (def.pattern = pattern);
	inst._zod.check = (payload) => {
		if (payload.value.endsWith(def.suffix)) return;
		payload.issues.push({
			origin: "string",
			code: "invalid_format",
			format: "ends_with",
			suffix: def.suffix,
			input: payload.value,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodCheckOverwrite = /*@__PURE__*/ $constructor("$ZodCheckOverwrite", (inst, def) => {
	$ZodCheck.init(inst, def);
	inst._zod.check = (payload) => {
		payload.value = def.tx(payload.value);
	};
});
// node_modules/zod/v4/core/doc.js
var Doc = class {
	constructor(args = [], closed = {}) {
		this.content = [];
		this.indent = 0;
		this.args = args;
		this.closed = closed;
	}
	indented(fn) {
		this.indent += 1;
		try {
			fn(this);
		} finally {
			this.indent -= 1;
		}
	}
	write(arg) {
		if (typeof arg === "function") {
			arg(this, { execution: "sync" });
			arg(this, { execution: "async" });
			return;
		}
		const lines = arg.split("\n").filter((x) => x);
		const minIndent = Math.min(...lines.map((x) => x.length - x.trimStart().length));
		const dedented = lines.map((x) => x.slice(minIndent)).map((x) => " ".repeat(this.indent * 2) + x);
		for (const line of dedented) this.content.push(line);
	}
	compile() {
		const F = Function;
		const content = this?.content ?? [``];
		return new F(...Object.keys(this.closed), `return function (${this.args.join(", ")}) {\n${content.join("\n")}\n};`)(...Object.values(this.closed));
	}
};
// node_modules/zod/v4/core/versions.js
const version = {
	major: 4,
	minor: 6,
	patch: 7
};
// node_modules/zod/v4/core/schemas.js
const $ZodType = /*@__PURE__*/ $constructor("$ZodType", (inst, def) => {
	var _a;
	inst ?? (inst = {});
	inst._zod.def = def;
	inst._zod.bag = inst._zod.bag || {};
	inst._zod.version = version;
	const defChecks = inst._zod.def.checks;
	const checks = inst._zod.traits.has("$ZodCheck") ? [inst, ...defChecks ?? []] : defChecks?.length ? [...defChecks] : [];
	for (const ch of checks) for (const fn of ch._zod.onattach) fn(inst);
	if (checks.length === 0) {
		(_a = inst._zod).deferred ?? (_a.deferred = []);
		inst._zod.deferred?.push(() => {
			inst._zod.run = inst._zod.parse;
		});
	} else {
		const runChecks = (payload, checks, ctx) => {
			if (payload.memo) return payload;
			let isAborted = aborted(payload);
			let asyncResult;
			for (const ch of checks) {
				if (ch._zod.def.when) {
					if (explicitlyAborted(payload)) continue;
					if (!ch._zod.def.when(payload)) continue;
				} else if (isAborted) continue;
				const currLen = payload.issues.length;
				const _ = ch._zod.check(payload);
				if (_ instanceof Promise && ctx?.async === false) throw new $ZodAsyncError();
				if (asyncResult || _ instanceof Promise) asyncResult = (asyncResult ?? Promise.resolve()).then(async () => {
					await _;
					if (payload.issues.length === currLen) return;
					attachSchema(payload.issues, currLen, inst);
					if (!isAborted) isAborted = aborted(payload, currLen);
				});
				else {
					if (payload.issues.length === currLen) continue;
					attachSchema(payload.issues, currLen, inst);
					if (!isAborted) isAborted = aborted(payload, currLen);
				}
			}
			if (asyncResult) return asyncResult.then(() => {
				return payload;
			});
			return payload;
		};
		const handleCanaryResult = (canary, payload, ctx) => {
			if (aborted(canary)) {
				canary.aborted = true;
				return canary;
			}
			const checkResult = runChecks(payload, checks, ctx);
			if (checkResult instanceof Promise) {
				if (ctx.async === false) throw new $ZodAsyncError();
				return checkResult.then((checkResult) => inst._zod.parse(checkResult, ctx));
			}
			return inst._zod.parse(checkResult, ctx);
		};
		inst._zod.run = (payload, ctx) => {
			if (ctx.skipChecks) return inst._zod.parse(payload, ctx);
			if (ctx.direction === "backward") {
				const canary = inst._zod.parse({
					value: payload.value,
					issues: []
				}, {
					...ctx,
					skipChecks: true
				});
				if (canary instanceof Promise) return canary.then((canary) => {
					return handleCanaryResult(canary, payload, ctx);
				});
				return handleCanaryResult(canary, payload, ctx);
			}
			const result = inst._zod.parse(payload, ctx);
			if (result instanceof Promise) {
				if (ctx.async === false) throw new $ZodAsyncError();
				return result.then((result) => runChecks(result, checks, ctx));
			}
			return runChecks(result, checks, ctx);
		};
	}
}, {
	get "~standard"() {
		return hide(this, "~standard", standardProps(this));
	},
	set "~standard"(value) {
		own(this, "~standard", value);
	}
});
/** The Standard Schema surface for `inst`. Shared so wrappers can extend it without forcing it. */
const toStandardResult = (r, ctx) => r.issues.length ? { issues: r.issues.map((iss) => finalizeIssue(iss, ctx, config())) } : { value: r.value };
async function validateAsync(inst, value) {
	const ctx = { async: true };
	return toStandardResult(await inst._zod.run({
		value,
		issues: []
	}, ctx), ctx);
}
function standardProps(inst) {
	return {
		validate: (value) => {
			const ctx = { async: false };
			try {
				const r = inst._zod.run({
					value,
					issues: []
				}, ctx);
				if (!(r instanceof Promise)) return toStandardResult(r, ctx);
			} catch (_) {}
			return validateAsync(inst, value);
		},
		vendor: "zod",
		version: 1
	};
}
const $ZodString = /*@__PURE__*/ $constructor("$ZodString", (inst, def) => {
	$ZodType.init(inst, def);
	inst._zod.pattern = def.pattern ?? anyString;
	inst._zod.parse = (payload, _) => {
		if (def.coerce) try {
			payload.value = String(payload.value);
		} catch (_) {}
		if (typeof payload.value === "string") return payload;
		payload.issues.push({
			expected: "string",
			code: "invalid_type",
			input: payload.value,
			inst
		});
		return payload;
	};
});
const $ZodStringFormat = /*@__PURE__*/ $constructor("$ZodStringFormat", (inst, def) => {
	$ZodCheckStringFormat.init(inst, def);
	$ZodString.init(inst, def);
});
const $ZodGUID = /*@__PURE__*/ $constructor("$ZodGUID", (inst, def) => {
	def.pattern ?? (def.pattern = guid);
	$ZodStringFormat.init(inst, def);
});
const $ZodUUID = /*@__PURE__*/ $constructor("$ZodUUID", (inst, def) => {
	if (def.version) {
		const v = {
			v1: 1,
			v2: 2,
			v3: 3,
			v4: 4,
			v5: 5,
			v6: 6,
			v7: 7,
			v8: 8
		}[def.version];
		if (v === void 0) throw new Error(`Invalid UUID version: "${def.version}"`);
		def.pattern ?? (def.pattern = uuid(v));
	} else def.pattern ?? (def.pattern = uuid());
	$ZodStringFormat.init(inst, def);
});
const $ZodEmail = /*@__PURE__*/ $constructor("$ZodEmail", (inst, def) => {
	def.pattern ?? (def.pattern = email);
	$ZodStringFormat.init(inst, def);
});
function canParseURL(input) {
	try {
		if (typeof URL !== "undefined" && typeof URL.canParse === "function") return URL.canParse(input);
		new URL(input);
		return true;
	} catch {
		return false;
	}
}
function validateURL(trimmed, def) {
	if (!("normalize" in def) && !("hostname" in def) && !("protocol" in def)) return canParseURL(trimmed) || 2;
	return parseURLObject(trimmed, def);
}
/** Parses a URL while preserving the non-normalizing HTTP guard. */
function parseURLObject(trimmed, def) {
	if (!def.normalize && def.protocol?.source === httpProtocol.source && !/^https?:\/\//i.test(trimmed)) return 1;
	try {
		if (typeof URL !== "undefined") {
			const URLStatic = URL;
			if (typeof URLStatic.parse === "function") return URLStatic.parse(trimmed) ?? 2;
		}
		return new URL(trimmed);
	} catch {
		return 2;
	}
}
const asciiTabOrNewline = /[\t\n\r]/g;
/** The URL parser deletes every ASCII tab, LF and CR from its input before it parses, so `new URL("https://exa\nmple.com")` reports on `example.com`. Applying the same deletion to the returned value closes the half of that divergence which can move the host; the parser's other rewrite, stripping C0 controls at the edges, cannot. */
function stripTabAndNewline(value) {
	return value.replace(asciiTabOrNewline, "");
}
function urlHostnameOk(url, hostname) {
	hostname.lastIndex = 0;
	return hostname.test(url.hostname);
}
function urlProtocolOk(url, protocol) {
	protocol.lastIndex = 0;
	return protocol.test(url.protocol.endsWith(":") ? url.protocol.slice(0, -1) : url.protocol);
}
const $ZodURL = /*@__PURE__*/ $constructor("$ZodURL", (inst, def) => {
	$ZodStringFormat.init(inst, def);
	inst._zod.check = (payload) => {
		try {
			const trimmed = payload.value.trim();
			const url = validateURL(trimmed, def);
			if (url === 1) {
				payload.issues.push({
					code: "invalid_format",
					format: "url",
					note: "Invalid URL format",
					input: payload.value,
					inst,
					continue: !def.abort
				});
				return;
			}
			if (url === 2) {
				payload.issues.push({
					code: "invalid_format",
					format: "url",
					input: payload.value,
					inst,
					continue: !def.abort
				});
				return;
			}
			if (url === true) {
				payload.value = stripTabAndNewline(trimmed);
				return;
			}
			if (def.hostname && !urlHostnameOk(url, def.hostname)) payload.issues.push({
				code: "invalid_format",
				format: "url",
				note: "Invalid hostname",
				pattern: def.hostname.source,
				input: payload.value,
				inst,
				continue: !def.abort
			});
			if (def.protocol && !urlProtocolOk(url, def.protocol)) payload.issues.push({
				code: "invalid_format",
				format: "url",
				note: "Invalid protocol",
				pattern: def.protocol.source,
				input: payload.value,
				inst,
				continue: !def.abort
			});
			payload.value = def.normalize ? url.href : stripTabAndNewline(trimmed);
			return;
		} catch (_) {
			payload.issues.push({
				code: "invalid_format",
				format: "url",
				input: payload.value,
				inst,
				continue: !def.abort
			});
		}
	};
});
const $ZodEmoji = /*@__PURE__*/ $constructor("$ZodEmoji", (inst, def) => {
	def.pattern ?? (def.pattern = emoji());
	$ZodStringFormat.init(inst, def);
});
const $ZodNanoID = /*@__PURE__*/ $constructor("$ZodNanoID", (inst, def) => {
	if (def.length !== void 0 && (!Number.isInteger(def.length) || def.length < 1)) throw new Error(`Invalid nanoid length: ${def.length}`);
	def.pattern ?? (def.pattern = def.length === void 0 ? nanoid : nanoidOfLength(def.length));
	$ZodStringFormat.init(inst, def);
});
/**
* @deprecated CUID v1 is deprecated by its authors due to information leakage
* (timestamps embedded in the id). Use {@link $ZodCUID2} instead.
* See https://github.com/paralleldrive/cuid.
*/
const $ZodCUID = /*@__PURE__*/ $constructor("$ZodCUID", (inst, def) => {
	def.pattern ?? (def.pattern = cuid);
	$ZodStringFormat.init(inst, def);
});
const $ZodCUID2 = /*@__PURE__*/ $constructor("$ZodCUID2", (inst, def) => {
	def.pattern ?? (def.pattern = cuid2);
	$ZodStringFormat.init(inst, def);
});
const $ZodULID = /*@__PURE__*/ $constructor("$ZodULID", (inst, def) => {
	def.pattern ?? (def.pattern = ulid);
	$ZodStringFormat.init(inst, def);
});
const $ZodXID = /*@__PURE__*/ $constructor("$ZodXID", (inst, def) => {
	def.pattern ?? (def.pattern = xid);
	$ZodStringFormat.init(inst, def);
});
const $ZodKSUID = /*@__PURE__*/ $constructor("$ZodKSUID", (inst, def) => {
	def.pattern ?? (def.pattern = ksuid);
	$ZodStringFormat.init(inst, def);
});
const $ZodISODateTime = /*@__PURE__*/ $constructor("$ZodISODateTime", (inst, def) => {
	def.pattern ?? (def.pattern = datetime(def));
	$ZodStringFormat.init(inst, def);
});
const $ZodISODate = /*@__PURE__*/ $constructor("$ZodISODate", (inst, def) => {
	def.pattern ?? (def.pattern = date);
	$ZodStringFormat.init(inst, def);
});
const $ZodISOTime = /*@__PURE__*/ $constructor("$ZodISOTime", (inst, def) => {
	def.pattern ?? (def.pattern = time(def));
	$ZodStringFormat.init(inst, def);
});
const $ZodISODuration = /*@__PURE__*/ $constructor("$ZodISODuration", (inst, def) => {
	def.pattern ?? (def.pattern = duration);
	$ZodStringFormat.init(inst, def);
});
const $ZodIPv4 = /*@__PURE__*/ $constructor("$ZodIPv4", (inst, def) => {
	def.pattern ?? (def.pattern = ipv4);
	$ZodStringFormat.init(inst, def);
});
/** An IPv6 address is written with hex digits, colons and dots, and nothing else. The guard is what makes the check below an IPv6 check: `new URL("http://[...]")` parses an authority, not an address, so `@` and `\` re-delimit it and `"::@1\\"` validates against the host `0.0.0.1`. The URL parser also deletes ASCII tab, LF and CR rather than failing, which is how `"::1\n"` validated as `::1`. */
const ipv6Alphabet = /^[0-9a-fA-F:.]+$/;
function isValidIPv6(value) {
	if (!ipv6Alphabet.test(value)) return false;
	return canParseURL(`http://[${value}]`);
}
const $ZodIPv6 = /*@__PURE__*/ $constructor("$ZodIPv6", (inst, def) => {
	def.pattern ?? (def.pattern = ipv6);
	$ZodStringFormat.init(inst, def);
	inst._zod.check = (payload) => {
		if (!isValidIPv6(payload.value)) payload.issues.push({
			code: "invalid_format",
			format: "ipv6",
			input: payload.value,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodCIDRv4 = /*@__PURE__*/ $constructor("$ZodCIDRv4", (inst, def) => {
	def.pattern ?? (def.pattern = cidrv4);
	$ZodStringFormat.init(inst, def);
});
function isValidCIDRv6(value) {
	const parts = value.split("/");
	if (parts.length !== 2) return false;
	const [address, prefix] = parts;
	if (!prefix) return false;
	const prefixNum = Number(prefix);
	if (`${prefixNum}` !== prefix) return false;
	if (prefixNum < 0 || prefixNum > 128) return false;
	return isValidIPv6(address);
}
const $ZodCIDRv6 = /*@__PURE__*/ $constructor("$ZodCIDRv6", (inst, def) => {
	def.pattern ?? (def.pattern = cidrv6);
	$ZodStringFormat.init(inst, def);
	inst._zod.check = (payload) => {
		if (!isValidCIDRv6(payload.value)) payload.issues.push({
			code: "invalid_format",
			format: "cidrv6",
			input: payload.value,
			inst,
			continue: !def.abort
		});
	};
});
function isValidBase64(data) {
	if (data === "") return true;
	if (/\s/.test(data)) return false;
	if (data.length % 4 !== 0) return false;
	try {
		atob(data);
		return true;
	} catch {
		return false;
	}
}
const base64Charset = /^[0-9a-zA-Z+/]*={0,2}$/;
const $ZodBase64 = /*@__PURE__*/ $constructor("$ZodBase64", (inst, def) => {
	def.pattern ?? (def.pattern = base64Charset);
	$ZodStringFormat.init(inst, def);
	inst._zod.check = (payload) => {
		if (isValidBase64(payload.value)) return;
		payload.issues.push({
			code: "invalid_format",
			format: "base64",
			input: payload.value,
			inst,
			continue: !def.abort
		});
	};
});
const base64urlCharset = /^[A-Za-z0-9_-]*$/;
function isValidBase64URL(data) {
	if (!base64urlCharset.test(data)) return false;
	const base64 = data.replace(/[-_]/g, (c) => c === "-" ? "+" : "/");
	return isValidBase64(base64.padEnd(Math.ceil(base64.length / 4) * 4, "="));
}
const $ZodBase64URL = /*@__PURE__*/ $constructor("$ZodBase64URL", (inst, def) => {
	def.pattern ?? (def.pattern = base64urlCharset);
	$ZodStringFormat.init(inst, def);
	inst._zod.check = (payload) => {
		if (isValidBase64URL(payload.value)) return;
		payload.issues.push({
			code: "invalid_format",
			format: "base64url",
			input: payload.value,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodE164 = /*@__PURE__*/ $constructor("$ZodE164", (inst, def) => {
	def.pattern ?? (def.pattern = e164);
	$ZodStringFormat.init(inst, def);
});
function isValidJWT(token, algorithm = null) {
	try {
		const tokensParts = token.split(".");
		if (tokensParts.length !== 3) return false;
		const [header] = tokensParts;
		if (!header) return false;
		const parsedHeader = JSON.parse(atob(header));
		if ("typ" in parsedHeader && parsedHeader?.typ !== "JWT") return false;
		if (!parsedHeader.alg) return false;
		if (algorithm && (!("alg" in parsedHeader) || parsedHeader.alg !== algorithm)) return false;
		return true;
	} catch {
		return false;
	}
}
const $ZodJWT = /*@__PURE__*/ $constructor("$ZodJWT", (inst, def) => {
	$ZodStringFormat.init(inst, def);
	inst._zod.check = (payload) => {
		if (isValidJWT(payload.value, def.alg)) return;
		payload.issues.push({
			code: "invalid_format",
			format: "jwt",
			input: payload.value,
			inst,
			continue: !def.abort
		});
	};
});
const $ZodNumber = /*@__PURE__*/ $constructor("$ZodNumber", (inst, def) => {
	$ZodType.init(inst, def);
	inst._zod.pattern = number$1;
	inst._zod.parse = (payload, _ctx) => {
		if (def.coerce) try {
			payload.value = Number(payload.value);
		} catch (_) {}
		const input = payload.value;
		if (typeof input === "number" && !Number.isNaN(input) && Number.isFinite(input)) return payload;
		const received = typeof input === "number" ? Number.isNaN(input) ? "NaN" : !Number.isFinite(input) ? String(input) : void 0 : void 0;
		payload.issues.push({
			expected: "number",
			code: "invalid_type",
			input,
			inst,
			...received ? { received } : {}
		});
		return payload;
	};
});
const $ZodNumberFormat = /*@__PURE__*/ $constructor("$ZodNumberFormat", (inst, def) => {
	$ZodCheckNumberFormat.init(inst, def);
	$ZodNumber.init(inst, def);
});
const $ZodBoolean = /*@__PURE__*/ $constructor("$ZodBoolean", (inst, def) => {
	$ZodType.init(inst, def);
	inst._zod.pattern = boolean$1;
	inst._zod.parse = (payload, _ctx) => {
		if (def.coerce) try {
			payload.value = Boolean(payload.value);
		} catch (_) {}
		const input = payload.value;
		if (typeof input === "boolean") return payload;
		payload.issues.push({
			expected: "boolean",
			code: "invalid_type",
			input,
			inst
		});
		return payload;
	};
});
const $ZodUnknown = /*@__PURE__*/ $constructor("$ZodUnknown", (inst, def) => {
	$ZodType.init(inst, def);
	inst._zod.parse = (payload) => payload;
});
const $ZodNever = /*@__PURE__*/ $constructor("$ZodNever", (inst, def) => {
	$ZodType.init(inst, def);
	inst._zod.parse = (payload, _ctx) => {
		payload.issues.push({
			expected: "never",
			code: "invalid_type",
			input: payload.value,
			inst
		});
		return payload;
	};
});
function capSize(inst, size) {
	const caps = sizeCaps(inst._zod.def.checks);
	if (!caps.length) return;
	const cap = Math.min(...caps.map((c) => c[0]));
	const parse = inst._zod.parse;
	inst._zod.parse = (payload, ctx) => {
		const n = size(payload.value);
		if (n > cap && !ctx?.skipChecks && ctx?.direction !== "backward") {
			for (const [max, ch] of sizeCaps(inst._zod.def.checks)) if (n > max && ch._zod.def.when(payload)) {
				const start = payload.issues.length;
				ch._zod.check(payload);
				payload.issues[start].continue = false;
				attachSchema(payload.issues, start, inst);
				return payload;
			}
		}
		return parse(payload, ctx);
	};
}
const arraySize = (input) => Array.isArray(input) ? input.length : -1;
function handleArrayResult(result, final, index) {
	if (result.issues.length) final.issues.push(...prefixIssues(index, result.issues));
	final.value[index] = result.value;
}
const $ZodArray = /*@__PURE__*/ $constructor("$ZodArray", (inst, def) => {
	$ZodType.init(inst, def);
	const memo = globalConfig.memoizer;
	memo?.attach(inst);
	inst._zod.parse = (payload, ctx) => {
		const input = payload.value;
		if (!Array.isArray(input)) {
			payload.issues.push({
				expected: "array",
				code: "invalid_type",
				input,
				inst
			});
			return payload;
		}
		payload.value = memo ? memo.alloc(inst, payload, Array(input.length), ctx) : Array(input.length);
		const proms = [];
		const abortEarly = ctx?.abortEarly;
		for (let i = 0; i < input.length; i++) {
			const item = input[i];
			const result = def.element._zod.run({
				value: item,
				issues: []
			}, ctx);
			if (result instanceof Promise) proms.push(result.then((result) => handleArrayResult(result, payload, i)));
			else {
				handleArrayResult(result, payload, i);
				if (abortEarly && result.issues.length !== 0 && aborted(result)) break;
			}
		}
		if (proms.length) return Promise.all(proms).then(() => payload);
		return payload;
	};
	capSize(inst, arraySize);
});
function handlePropertyResult(result, final, key, input, optin, optout) {
	const isPresent = key in input;
	const isOptionalOut = optout === "optional";
	if (!isPresent && isOptionalOut && optin === "optional") return;
	if (result.issues.length) {
		if (optin !== void 0 && isOptionalOut && !isPresent) return;
		final.issues.push(...prefixIssues(key, result.issues));
	}
	if (!isPresent && optin === void 0) {
		if (!result.issues.length) final.issues.push({
			code: "invalid_type",
			expected: "nonoptional",
			input: void 0,
			path: [key]
		});
		return;
	}
	if (result.value === void 0) {
		if (isPresent || optin === "defaulted" && !isOptionalOut) final.value[key] = void 0;
	} else final.value[key] = result.value;
}
const NO_SYMBOL_KEYS = [];
function normalizeDef(def) {
	const keys = Object.keys(def.shape);
	const ownSymbols = Object.getOwnPropertySymbols(def.shape);
	const symbolKeys = ownSymbols.length ? ownSymbols : NO_SYMBOL_KEYS;
	const allKeys = symbolKeys.length ? [...keys, ...symbolKeys] : keys;
	for (const k of allKeys) if (!def.shape?.[k]?._zod?.traits?.has("$ZodType")) throw new Error(`Invalid element at key "${String(k)}": expected a Zod schema`);
	const okeys = optionalKeys(def.shape);
	return {
		...def,
		allKeys,
		symbolKeys,
		keySet: new Set(keys),
		numKeys: keys.length,
		optionalKeys: new Set(okeys)
	};
}
function handleCatchall(proms, input, payload, ctx, def, inst, abortEarly) {
	const unrecognized = [];
	const keySet = def.keySet;
	const _catchall = def.catchall._zod;
	const t = _catchall.def.type;
	const optin = _catchall.optin;
	const optout = _catchall.optout;
	let seen = 0;
	for (const key in input) {
		if (abortEarly && payload.issues.length !== seen) {
			if (aborted(payload, seen)) break;
			seen = payload.issues.length;
		}
		if (keySet.has(key)) continue;
		if (key === "__proto__") {
			if (t === "never") unrecognized.push(key);
			continue;
		}
		if (t === "never") {
			unrecognized.push(key);
			continue;
		}
		const r = _catchall.run({
			value: input[key],
			issues: []
		}, ctx);
		if (r instanceof Promise) proms.push(r.then((r) => handlePropertyResult(r, payload, key, input, optin, optout)));
		else handlePropertyResult(r, payload, key, input, optin, optout);
	}
	if (unrecognized.length) payload.issues.push({
		code: "unrecognized_keys",
		keys: unrecognized,
		input,
		inst,
		continue: true
	});
	if (!proms.length) return payload;
	return Promise.all(proms).then(() => {
		return payload;
	});
}
const $ZodObject = /*@__PURE__*/ $constructor("$ZodObject", (inst, def) => {
	$ZodType.init(inst, def);
	const desc = Object.getOwnPropertyDescriptor(def, "shape");
	const sh = desc?.get ? desc.get.raw : def.shape ?? {};
	if (sh) {
		const get = () => {
			const newSh = { ...sh };
			Object.defineProperty(def, "shape", { value: newSh });
			get.raw = newSh;
			return newSh;
		};
		get.raw = sh;
		Object.defineProperty(def, "shape", { get });
	}
	const _normalized = cached(() => normalizeDef(def));
	defineLazyInternal(inst, "propValues", (zod) => {
		const shape = zod.def.shape;
		const propValues = {};
		for (const key in shape) {
			const field = shape[key]._zod;
			if (field.values) {
				if (!Object.prototype.hasOwnProperty.call(propValues, key)) assignProp(propValues, key, /* @__PURE__ */ new Set());
				for (const v of field.values) propValues[key].add(v);
				if (field.optin !== void 0) propValues[key].add(void 0);
			}
		}
		return propValues;
	});
	const isObject$2 = isObject;
	const catchall = def.catchall;
	let value;
	const memo = globalConfig.memoizer;
	memo?.attach(inst);
	inst._zod.parse = (payload, ctx) => {
		value ?? (value = _normalized.value);
		const input = payload.value;
		if (!isObject$2(input)) {
			payload.issues.push({
				expected: "object",
				code: "invalid_type",
				input,
				inst
			});
			return payload;
		}
		payload.value = memo ? memo.alloc(inst, payload, {}, ctx) : {};
		const proms = [];
		const shape = value.shape;
		const abortEarly = ctx?.abortEarly;
		let seen = payload.issues.length;
		for (const key of value.allKeys) {
			if (abortEarly && payload.issues.length !== seen) {
				if (aborted(payload, seen)) break;
				seen = payload.issues.length;
			}
			if (key === "__proto__") continue;
			const el = shape[key];
			const optin = el._zod.optin;
			const optout = el._zod.optout;
			const r = el._zod.run({
				value: input[key],
				issues: []
			}, ctx);
			if (r instanceof Promise) proms.push(r.then((r) => handlePropertyResult(r, payload, key, input, optin, optout)));
			else handlePropertyResult(r, payload, key, input, optin, optout);
		}
		if (!catchall) return proms.length ? Promise.all(proms).then(() => payload) : payload;
		return handleCatchall(proms, input, payload, ctx, _normalized.value, inst, abortEarly === true);
	};
});
const $ZodObjectJIT = /*@__PURE__*/ $constructor("$ZodObjectJIT", (inst, def) => {
	$ZodObject.init(inst, def);
	const superParse = inst._zod.parse;
	const _normalized = cached(() => normalizeDef(def));
	const memo = globalConfig.memoizer;
	const generateFastpass = (shape) => {
		const normalized = _normalized.value;
		const syms = normalized.symbolKeys;
		const doc = new Doc(["payload", "ctx"], {
			shape,
			inst,
			memo,
			syms
		});
		const parseStr = (k) => `shape[${k}]._zod.run({ value: input[${k}], issues: [] }, ctx)`;
		const prefixStr = (id, k) => `
          let ${id}_ab = false;
          for (let i = 0; i < ${id}.issues.length; i++) {
            const iss = ${id}.issues[i];
            iss.path = iss.path ? [${k}, ...iss.path] : [${k}];
            payload.issues.push(iss);
            if (iss.continue !== true) ${id}_ab = true;
          }
          if (${id}_ab && ctx && ctx.abortEarly) {
            payload.value = newResult;
            return payload;
          }`;
		doc.write(`const input = payload.value;`);
		const ids = Object.create(null);
		let counter = 0;
		for (const key of normalized.allKeys) ids[key] = `key_${counter++}`;
		doc.write(memo ? `const newResult = memo.alloc(inst, payload, {}, ctx);` : `const newResult = {};`);
		for (const key of normalized.allKeys) {
			if (key === "__proto__") continue;
			const id = ids[key];
			const k = typeof key === "symbol" ? `syms[${syms.indexOf(key)}]` : esc$1(key);
			const isPresent = `${k} in input`;
			const schema = shape[key];
			const optin = schema?._zod?.optin;
			const isOptionalIn = optin !== void 0;
			const isOptionalOut = schema?._zod?.optout === "optional";
			doc.write(`const ${id} = ${parseStr(k)};`);
			if (isOptionalIn && isOptionalOut) {
				const assign = optin === "optional" ? `${id}_present` : `${id}.value !== undefined || ${id}_present`;
				doc.write(`
        const ${id}_present = ${isPresent};
        if (!${id}.issues.length || ${id}_present) {
          if (${id}.issues.length) {${prefixStr(id, k)}
          }

          if (${assign}) {
            newResult[${k}] = ${id}.value;
          }
        }

      `);
			} else if (!isOptionalIn) doc.write(`
        const ${id}_present = ${isPresent};
        if (${id}.issues.length) {${prefixStr(id, k)}
        }
        if (!${id}_present && !${id}.issues.length) {
          payload.issues.push({
            code: "invalid_type",
            expected: "nonoptional",
            input: undefined,
            path: [${k}]
          });
          if (ctx && ctx.abortEarly) {
            payload.value = newResult;
            return payload;
          }
        }

        if (${id}_present) {
          newResult[${k}] = ${id}.value;
        }

      `);
			else {
				doc.write(`
        if (${id}.issues.length) {${prefixStr(id, k)}
        }
      `);
				if (optin === "defaulted") doc.write(`newResult[${k}] = ${id}.value;`);
				else doc.write(`
        if (${id}.value !== undefined || ${isPresent}) {
          newResult[${k}] = ${id}.value;
        }
      `);
			}
		}
		doc.write(`payload.value = newResult;`);
		doc.write(`return payload;`);
		return doc.compile();
	};
	let fastpass;
	const isObject$1 = isObject;
	const jit = !globalConfig.jitless;
	const fastEnabled = jit && allowsEval.value;
	const catchall = def.catchall;
	let value;
	inst._zod.parse = (payload, ctx) => {
		value ?? (value = _normalized.value);
		const input = payload.value;
		if (!isObject$1(input)) {
			payload.issues.push({
				expected: "object",
				code: "invalid_type",
				input,
				inst
			});
			return payload;
		}
		if (jit && fastEnabled && ctx?.async === false && ctx.jitless !== true) {
			if (!fastpass) fastpass = generateFastpass(def.shape);
			payload = fastpass(payload, ctx);
			if (!catchall) return payload;
			return handleCatchall([], input, payload, ctx, value, inst, ctx?.abortEarly === true);
		}
		return superParse(payload, ctx);
	};
});
function handleUnionResults(results, final, inst, ctx) {
	for (const result of results) if (result.issues.length === 0) {
		final.value = result.value;
		return final;
	}
	const nonaborted = results.filter((r) => !aborted(r));
	if (nonaborted.length === 1) {
		final.value = nonaborted[0].value;
		return nonaborted[0];
	}
	final.issues.push({
		code: "invalid_union",
		input: final.value,
		inst,
		errors: results.map((result) => result.issues.map((iss) => finalizeIssue(iss, ctx, config())))
	});
	return final;
}
const $ZodUnion = /*@__PURE__*/ $constructor("$ZodUnion", (inst, def) => {
	$ZodType.init(inst, def);
	defineLazyInternal(inst, "optin", (zod) => zod.def.options.some((o) => o._zod.optin === "defaulted") ? "defaulted" : zod.def.options.some((o) => o._zod.optin !== void 0) ? "optional" : void 0);
	defineLazyInternal(inst, "optout", (zod) => zod.def.options.some((o) => o._zod.optout === "optional") ? "optional" : void 0);
	defineLazyInternal(inst, "values", (zod) => {
		if (zod.def.options.every((o) => o._zod.values)) return new Set(zod.def.options.flatMap((option) => Array.from(option._zod.values)));
	});
	defineLazyInternal(inst, "pattern", (zod) => {
		if (zod.def.options.every((o) => o._zod.pattern)) {
			const patterns = zod.def.options.map((o) => o._zod.pattern);
			return new RegExp(`^(${patterns.map((p) => cleanRegex(p.source)).join("|")})$`);
		}
	});
	const first = def.options.length === 1 ? def.options[0]._zod.run : null;
	inst._zod.parse = (payload, ctx) => {
		if (first) return first(payload, ctx);
		let async = false;
		const results = [];
		for (const option of def.options) {
			const result = option._zod.run({
				value: payload.value,
				issues: []
			}, ctx);
			if (result instanceof Promise) {
				results.push(result);
				async = true;
			} else {
				if (result.issues.length === 0) return result;
				results.push(result);
			}
		}
		if (!async) return handleUnionResults(results, payload, inst, ctx);
		return Promise.all(results).then((results) => {
			return handleUnionResults(results, payload, inst, ctx);
		});
	};
});
const $ZodIntersection = /*@__PURE__*/ $constructor("$ZodIntersection", (inst, def) => {
	$ZodType.init(inst, def);
	inst._zod.parse = (payload, ctx) => {
		const input = payload.value;
		const left = def.left._zod.run({
			value: input,
			issues: []
		}, ctx);
		const right = def.right._zod.run({
			value: input,
			issues: []
		}, ctx);
		if (left instanceof Promise || right instanceof Promise) return Promise.all([left, right]).then(([left, right]) => {
			return handleIntersectionResults(payload, left, right);
		});
		return handleIntersectionResults(payload, left, right);
	};
});
function mergeValues(a, b) {
	if (a === b) return {
		valid: true,
		data: a
	};
	if (a instanceof Date && b instanceof Date && +a === +b) return {
		valid: true,
		data: a
	};
	if (isPlainObject(a) && isPlainObject(b)) {
		const bKeys = Object.keys(b);
		const sharedKeys = Object.keys(a).filter((key) => bKeys.indexOf(key) !== -1);
		const newObj = {
			...a,
			...b
		};
		if (Object.prototype.hasOwnProperty.call(newObj, "__proto__")) delete newObj.__proto__;
		for (const key of sharedKeys) {
			if (key === "__proto__") continue;
			const sharedValue = mergeValues(a[key], b[key]);
			if (!sharedValue.valid) return {
				valid: false,
				mergeErrorPath: [key, ...sharedValue.mergeErrorPath]
			};
			newObj[key] = sharedValue.data;
		}
		return {
			valid: true,
			data: newObj
		};
	}
	if (Array.isArray(a) && Array.isArray(b)) {
		if (a.length !== b.length) return {
			valid: false,
			mergeErrorPath: []
		};
		const newArray = [];
		for (let index = 0; index < a.length; index++) {
			const sharedValue = mergeValues(a[index], b[index]);
			if (!sharedValue.valid) return {
				valid: false,
				mergeErrorPath: [index, ...sharedValue.mergeErrorPath]
			};
			newArray.push(sharedValue.data);
		}
		return {
			valid: true,
			data: newArray
		};
	}
	return {
		valid: false,
		mergeErrorPath: []
	};
}
function handleIntersectionResults(result, left, right) {
	const unrecKeys = /* @__PURE__ */ new Map();
	let unrecIssue;
	const keyIssues = /* @__PURE__ */ new Map();
	const collect = (iss, side) => {
		let keys;
		if (iss.code === "unrecognized_keys" && !iss.path?.length) {
			unrecIssue ?? (unrecIssue = iss);
			keys = iss.keys;
		} else if (iss.code === "invalid_key" && iss.origin === "record" && iss.path?.length === 1) {
			const k = String(iss.path[0]);
			if (!keyIssues.has(k)) keyIssues.set(k, iss);
			keys = [k];
		} else return false;
		for (const k of keys) {
			if (!unrecKeys.has(k)) unrecKeys.set(k, {});
			unrecKeys.get(k)[side] = true;
		}
		return true;
	};
	for (const iss of left.issues) if (!collect(iss, "l")) result.issues.push(iss);
	for (const iss of right.issues) if (!collect(iss, "r")) result.issues.push(iss);
	const bothKeys = [...unrecKeys].filter(([, f]) => f.l && f.r).map(([k]) => k);
	if (bothKeys.length) {
		const aggregated = unrecIssue ? bothKeys.filter((k) => unrecIssue.keys.includes(k)) : [];
		if (aggregated.length) result.issues.push({
			...unrecIssue,
			keys: aggregated
		});
		for (const k of bothKeys) if (!aggregated.includes(k) && keyIssues.has(k)) result.issues.push(keyIssues.get(k));
	}
	const merged = mergeValues(left.value, right.value);
	if (!merged.valid) {
		if (aborted(result)) return result;
		throw new Error(`Unmergable intersection. Error path: ${JSON.stringify(merged.mergeErrorPath)}`);
	}
	result.value = merged.data;
	return result;
}
const $ZodRecord = /*@__PURE__*/ $constructor("$ZodRecord", (inst, def) => {
	$ZodType.init(inst, def);
	const memo = globalConfig.memoizer;
	memo?.attach(inst);
	inst._zod.parse = (payload, ctx) => {
		const input = payload.value;
		if (!isPlainObject(input)) {
			payload.issues.push({
				expected: "record",
				code: "invalid_type",
				input,
				inst
			});
			return payload;
		}
		const proms = [];
		const values = def.keyType._zod.values;
		if (values && !def.partial) {
			payload.value = memo ? memo.alloc(inst, payload, {}, ctx) : {};
			const recordKeys = /* @__PURE__ */ new Set();
			for (const key of values) if (typeof key === "string" || typeof key === "number" || typeof key === "symbol") {
				recordKeys.add(typeof key === "number" ? key.toString() : key);
				if (key === "__proto__") continue;
				const keyResult = def.keyType._zod.run({
					value: key,
					issues: []
				}, ctx);
				if (keyResult instanceof Promise) throw new Error("Async schemas not supported in object keys currently");
				if (keyResult.issues.length) {
					payload.issues.push({
						code: "invalid_key",
						origin: "record",
						issues: keyResult.issues.map((iss) => finalizeIssue(iss, ctx, config())),
						input: key,
						path: [key],
						inst
					});
					continue;
				}
				const outKey = keyResult.value;
				if (outKey === "__proto__") continue;
				const result = def.valueType._zod.run({
					value: input[key],
					issues: []
				}, ctx);
				if (result instanceof Promise) proms.push(result.then((result) => {
					if (result.issues.length) payload.issues.push(...prefixIssues(key, result.issues));
					payload.value[outKey] = result.value;
				}));
				else {
					if (result.issues.length) payload.issues.push(...prefixIssues(key, result.issues));
					payload.value[outKey] = result.value;
				}
			}
			let unrecognized;
			for (const key in input) if (!recordKeys.has(key)) {
				if (def.mode === "loose") {
					if (key === "__proto__") continue;
					payload.value[key] = input[key];
				} else {
					unrecognized = unrecognized ?? [];
					unrecognized.push(key);
				}
			}
			if (unrecognized && unrecognized.length > 0) payload.issues.push({
				code: "unrecognized_keys",
				input,
				inst,
				keys: unrecognized,
				continue: true
			});
		} else {
			payload.value = memo ? memo.alloc(inst, payload, {}, ctx) : {};
			let unrecognized;
			for (const key of Reflect.ownKeys(input)) {
				if (key === "__proto__") continue;
				if (!Object.prototype.propertyIsEnumerable.call(input, key)) continue;
				let keyResult = def.keyType._zod.run({
					value: key,
					issues: []
				}, ctx);
				if (keyResult instanceof Promise) throw new Error("Async schemas not supported in object keys currently");
				if (typeof key === "string" && number$1.test(key) && keyResult.issues.length) {
					const retryResult = def.keyType._zod.run({
						value: Number(key),
						issues: []
					}, ctx);
					if (retryResult instanceof Promise) throw new Error("Async schemas not supported in object keys currently");
					if (retryResult.issues.length === 0) keyResult = retryResult;
				}
				if (keyResult.issues.length) {
					if (def.mode === "loose") payload.value[key] = input[key];
					else if (values) {
						unrecognized = unrecognized ?? [];
						unrecognized.push(key);
					} else payload.issues.push({
						code: "invalid_key",
						origin: "record",
						issues: keyResult.issues.map((iss) => finalizeIssue(iss, ctx, config())),
						input: key,
						path: [key],
						inst
					});
					continue;
				}
				const outKey = keyResult.value;
				if (outKey === "__proto__") continue;
				const result = def.valueType._zod.run({
					value: input[key],
					issues: []
				}, ctx);
				if (result instanceof Promise) proms.push(result.then((result) => {
					if (result.issues.length) payload.issues.push(...prefixIssues(key, result.issues));
					payload.value[outKey] = result.value;
				}));
				else {
					if (result.issues.length) payload.issues.push(...prefixIssues(key, result.issues));
					payload.value[outKey] = result.value;
				}
			}
			if (unrecognized && unrecognized.length > 0) payload.issues.push({
				code: "unrecognized_keys",
				input,
				inst,
				keys: unrecognized,
				continue: true
			});
		}
		if (proms.length) return Promise.all(proms).then(() => payload);
		return payload;
	};
});
const $ZodEnum = /*@__PURE__*/ $constructor("$ZodEnum", (inst, def) => {
	$ZodType.init(inst, def);
	const values = getEnumValues(def.entries);
	const valuesSet = new Set(values);
	inst._zod.values = valuesSet;
	defineLazyInternal(inst, "pattern", (zod) => {
		const patternValues = getEnumValues(zod.def.entries).filter((k) => propertyKeyTypes.has(typeof k));
		return new RegExp(patternValues.length ? `^(${patternValues.map((o) => escapeRegex(o.toString())).join("|")})$` : "^[^\\s\\S]$");
	});
	inst._zod.parse = (payload, _ctx) => {
		const input = payload.value;
		if (valuesSet.has(input)) return payload;
		payload.issues.push({
			code: "invalid_value",
			values,
			input,
			inst
		});
		return payload;
	};
});
const $ZodLiteral = /*@__PURE__*/ $constructor("$ZodLiteral", (inst, def) => {
	$ZodType.init(inst, def);
	const values = new Set(def.values);
	inst._zod.values = values;
	defineLazyInternal(inst, "pattern", (zod) => {
		const vals = zod.def.values;
		return new RegExp(vals.length ? `^(${vals.map((o) => typeof o === "string" ? escapeRegex(o) : o ? escapeRegex(o.toString()) : String(o)).join("|")})$` : "^[^\\s\\S]$");
	});
	inst._zod.parse = (payload, _ctx) => {
		const input = payload.value;
		if (values.has(input)) return payload;
		payload.issues.push({
			code: "invalid_value",
			values: def.values,
			input,
			inst
		});
		return payload;
	};
});
const $ZodTransform = /*@__PURE__*/ $constructor("$ZodTransform", (inst, def) => {
	$ZodType.init(inst, def);
	inst._zod.optin = "optional";
	globalConfig.memoizer?.guard(inst);
	inst._zod.parse = (payload, ctx) => {
		if (ctx.direction === "backward") throw new $ZodEncodeError(inst.constructor.name);
		const _out = def.transform(payload.value, payload);
		if (ctx.async) return (_out instanceof Promise ? _out : Promise.resolve(_out)).then((output) => {
			payload.value = output;
			return payload;
		});
		if (_out instanceof Promise) throw new $ZodAsyncError();
		payload.value = _out;
		return payload;
	};
});
function handleOptionalResult(payload, result) {
	payload.value = result.issues.length ? void 0 : result.value;
	return payload;
}
const $ZodOptional = /*@__PURE__*/ $constructor("$ZodOptional", (inst, def) => {
	$ZodType.init(inst, def);
	defineLazyInternal(inst, "optin", (zod) => zod.def.innerType._zod.optin === "defaulted" ? "defaulted" : "optional");
	inst._zod.optout = "optional";
	defineLazyInternal(inst, "values", (zod) => {
		const values = zod.def.innerType._zod.values;
		return values ? /* @__PURE__ */ new Set([...values, void 0]) : void 0;
	});
	defineLazyInternal(inst, "pattern", (zod) => {
		const pattern = zod.def.innerType._zod.pattern;
		return pattern ? new RegExp(`^(${cleanRegex(pattern.source)})?$`) : void 0;
	});
	inst._zod.parse = (payload, ctx) => {
		if (payload.value === void 0) {
			if (def.innerType._zod.optin !== "defaulted") return payload;
			const result = def.innerType._zod.run({
				value: payload.value,
				issues: []
			}, ctx);
			if (result instanceof Promise) return result.then((result) => handleOptionalResult(payload, result));
			return handleOptionalResult(payload, result);
		}
		return def.innerType._zod.run(payload, ctx);
	};
});
const $ZodExactOptional = /*@__PURE__*/ $constructor("$ZodExactOptional", (inst, def) => {
	$ZodOptional.init(inst, def);
	defineLazyInternal(inst, "values", (zod) => zod.def.innerType._zod.values);
	defineLazyInternal(inst, "pattern", (zod) => zod.def.innerType._zod.pattern);
	inst._zod.parse = (payload, ctx) => {
		return def.innerType._zod.run(payload, ctx);
	};
});
const $ZodNullable = /*@__PURE__*/ $constructor("$ZodNullable", (inst, def) => {
	$ZodType.init(inst, def);
	defineLazyInternal(inst, "optin", (zod) => zod.def.innerType._zod.optin);
	defineLazyInternal(inst, "optout", (zod) => zod.def.innerType._zod.optout);
	defineLazyInternal(inst, "pattern", (zod) => {
		const pattern = zod.def.innerType._zod.pattern;
		return pattern ? new RegExp(`^(${cleanRegex(pattern.source)}|null)$`) : void 0;
	});
	defineLazyInternal(inst, "values", (zod) => {
		return zod.def.innerType._zod.values ? /* @__PURE__ */ new Set([...zod.def.innerType._zod.values, null]) : void 0;
	});
	inst._zod.parse = (payload, ctx) => {
		if (payload.value === null) return payload;
		return def.innerType._zod.run(payload, ctx);
	};
});
const $ZodDefault = /*@__PURE__*/ $constructor("$ZodDefault", (inst, def) => {
	$ZodType.init(inst, def);
	inst._zod.optin = "defaulted";
	defineLazyInternal(inst, "values", (zod) => zod.def.innerType._zod.values);
	inst._zod.parse = (payload, ctx) => {
		if (ctx.direction === "backward") return def.innerType._zod.run(payload, ctx);
		if (payload.value === void 0) {
			payload.value = def.defaultValue;
			/**
			* $ZodDefault returns the default value immediately in forward direction.
			* It doesn't pass the default value into the validator ("prefault"). There's no reason to pass the default value through validation. The validity of the default is enforced by TypeScript statically. Otherwise, it's the responsibility of the user to ensure the default is valid. In the case of pipes with divergent in/out types, you can specify the default on the `in` schema of your ZodPipe to set a "prefault" for the pipe.   */
			return payload;
		}
		const result = def.innerType._zod.run(payload, ctx);
		if (result instanceof Promise) return result.then((result) => handleDefaultResult(result, def));
		return handleDefaultResult(result, def);
	};
});
function handleDefaultResult(payload, def) {
	if (payload.value === void 0) payload.value = def.defaultValue;
	return payload;
}
const $ZodPrefault = /*@__PURE__*/ $constructor("$ZodPrefault", (inst, def) => {
	$ZodType.init(inst, def);
	inst._zod.optin = "defaulted";
	defineLazyInternal(inst, "values", (zod) => zod.def.innerType._zod.values);
	inst._zod.parse = (payload, ctx) => {
		if (ctx.direction === "backward") return def.innerType._zod.run(payload, ctx);
		if (payload.value === void 0) payload.value = def.defaultValue;
		return def.innerType._zod.run(payload, ctx);
	};
});
const $ZodNonOptional = /*@__PURE__*/ $constructor("$ZodNonOptional", (inst, def) => {
	$ZodType.init(inst, def);
	defineLazyInternal(inst, "values", (zod) => {
		const v = zod.def.innerType._zod.values;
		return v ? new Set([...v].filter((x) => x !== void 0)) : void 0;
	});
	inst._zod.parse = (payload, ctx) => {
		const result = def.innerType._zod.run(payload, ctx);
		if (result instanceof Promise) return result.then((result) => handleNonOptionalResult(result, inst));
		return handleNonOptionalResult(result, inst);
	};
});
function handleNonOptionalResult(payload, inst) {
	if (!payload.issues.length && payload.value === void 0) payload.issues.push({
		code: "invalid_type",
		expected: "nonoptional",
		input: payload.value,
		inst
	});
	return payload;
}
function handleCatchResult(payload, result, def, ctx) {
	if (!result.issues.length) {
		payload.value = result.value;
		if (result.memo) payload.memo = true;
		return payload;
	}
	payload.value = def.catchValue({
		...result,
		value: payload.value,
		error: { issues: result.issues.map((iss) => finalizeIssue(iss, ctx, config())) },
		input: payload.value
	});
	return payload;
}
const $ZodCatch = /*@__PURE__*/ $constructor("$ZodCatch", (inst, def) => {
	$ZodType.init(inst, def);
	defineLazyInternal(inst, "optin", (zod) => zod.def.innerType._zod.optin === "defaulted" ? "defaulted" : "optional");
	defineLazyInternal(inst, "optout", (zod) => zod.def.innerType._zod.optout);
	defineLazyInternal(inst, "values", (zod) => zod.def.innerType._zod.values);
	inst._zod.parse = (payload, ctx) => {
		if (ctx.direction === "backward") return def.innerType._zod.run(payload, ctx);
		const result = def.innerType._zod.run({
			value: payload.value,
			issues: []
		}, ctx);
		if (result instanceof Promise) return result.then((result) => handleCatchResult(payload, result, def, ctx));
		return handleCatchResult(payload, result, def, ctx);
	};
});
const $ZodPipe = /*@__PURE__*/ $constructor("$ZodPipe", (inst, def) => {
	$ZodType.init(inst, def);
	defineLazyInternal(inst, "values", (zod) => zod.def.in._zod.values);
	defineLazyInternal(inst, "optin", (zod) => zod.def.in._zod.optin);
	defineLazyInternal(inst, "optout", (zod) => zod.def.out._zod.optout);
	defineLazyInternal(inst, "propValues", (zod) => zod.def.in._zod.propValues);
	inst._zod.parse = (payload, ctx) => {
		if (ctx.direction === "backward") {
			const right = def.out._zod.run(payload, ctx);
			if (right instanceof Promise) return right.then((right) => handlePipeResult(right, def.in, ctx));
			return handlePipeResult(right, def.in, ctx);
		}
		const left = def.in._zod.run(payload, ctx);
		if (left instanceof Promise) return left.then((left) => handlePipeResult(left, def.out, ctx));
		return handlePipeResult(left, def.out, ctx);
	};
});
function handlePipeResult(left, next, ctx) {
	if (left.issues.some((iss) => iss.code !== "unrecognized_keys")) {
		left.aborted = true;
		return left;
	}
	return next._zod.run({
		value: left.value,
		issues: left.issues
	}, ctx);
}
const $ZodReadonly = /*@__PURE__*/ $constructor("$ZodReadonly", (inst, def) => {
	$ZodType.init(inst, def);
	defineLazyInternal(inst, "propValues", (zod) => zod.def.innerType._zod.propValues);
	defineLazyInternal(inst, "values", (zod) => zod.def.innerType._zod.values);
	defineLazyInternal(inst, "optin", (zod) => zod.def.innerType?._zod?.optin);
	defineLazyInternal(inst, "optout", (zod) => zod.def.innerType?._zod?.optout);
	inst._zod.parse = (payload, ctx) => {
		if (ctx.direction === "backward") return def.innerType._zod.run(payload, ctx);
		const result = def.innerType._zod.run(payload, ctx);
		if (result instanceof Promise) return result.then(handleReadonlyResult);
		return handleReadonlyResult(result);
	};
});
function handleReadonlyResult(payload) {
	if (!payload.memo) payload.value = Object.freeze(payload.value);
	return payload;
}
const $ZodLazy = /*@__PURE__*/ $constructor("$ZodLazy", (inst, def) => {
	$ZodType.init(inst, def);
	defineLazy(inst._zod, "innerType", () => {
		const d = def;
		if (!d._cachedInner) d._cachedInner = def.getter();
		return d._cachedInner;
	});
	defineLazyInternal(inst, "pattern", (zod) => zod.innerType?._zod?.pattern);
	defineLazyInternal(inst, "propValues", (zod) => zod.innerType?._zod?.propValues);
	defineLazyInternal(inst, "optin", (zod) => zod.innerType?._zod?.optin ?? void 0);
	defineLazyInternal(inst, "optout", (zod) => zod.innerType?._zod?.optout ?? void 0);
	inst._zod.parse = (payload, ctx) => {
		return inst._zod.innerType._zod.run(payload, ctx);
	};
});
const $ZodCustom = /*@__PURE__*/ $constructor("$ZodCustom", (inst, def) => {
	$ZodCheck.init(inst, def);
	$ZodType.init(inst, def);
	inst._zod.parse = (payload, _) => {
		return payload;
	};
	inst._zod.check = (payload) => {
		const input = payload.value;
		const r = def.fn(input);
		if (r instanceof Promise) return r.then((r) => handleRefineResult(r, payload, input, inst));
		handleRefineResult(r, payload, input, inst);
	};
});
function handleRefineResult(result, payload, input, inst) {
	if (!result) {
		const _iss = {
			code: "custom",
			input,
			inst,
			path: [...inst._zod.def.path ?? []],
			continue: !inst._zod.def.abort
		};
		if (inst._zod.def.params) _iss.params = inst._zod.def.params;
		payload.issues.push(issue(_iss));
	}
}
// node_modules/zod/v4/core/memoizer.js
var $ZodCyclicError = class extends Error {
	constructor() {
		super(`Cannot parse a reference cycle that closes through a transform`);
		this.name = "ZodCyclicError";
	}
};
/** Keyed off the context object every schema in one parse call already shares. */
const STATE = "~memo";
const NO_ISSUES = [];
function isRef(value) {
	return value !== null && typeof value === "object";
}
function cloneIssues(issues) {
	return issues.map((iss) => iss.path ? {
		...iss,
		path: iss.path.slice()
	} : { ...iss });
}
const recursive = /*@__PURE__*/ new WeakMap();
/** What the walk established, in order of certainty: ordered so the strongest answer among children wins. */
const NONE = 0;
const ASSUMED = 1;
const PROVEN = 2;
/** Whether this schema's subtree contains a cycle, so one parse can re-enter it. */
function isRecursive(inst, stack, resolve) {
	const cached = recursive.get(inst);
	if (cached !== void 0) return cached ? PROVEN : NONE;
	if (stack.has(inst)) return PROVEN;
	stack.add(inst);
	let result = NONE;
	const check = (child) => {
		if (result !== PROVEN && child?._zod) {
			const answer = isRecursive(child, stack, resolve);
			if (answer > result) result = answer;
		}
	};
	const shape = (sh, spread) => {
		let answer = NONE;
		for (const key of Reflect.ownKeys(sh)) {
			const desc = Object.getOwnPropertyDescriptor(sh, key);
			if (spread && !desc.enumerable) continue;
			const child = desc.get ? ASSUMED : desc.value?._zod ? isRecursive(desc.value, stack, resolve) : NONE;
			if (child > answer) answer = child;
		}
		return answer;
	};
	const merge = (answer) => {
		if (answer > result) result = answer;
	};
	const def = inst._zod.def;
	switch (def.type) {
		case "object": {
			const raw = rawShape(def);
			merge(raw ? shape(raw, true) : ASSUMED);
			check(def.catchall);
			break;
		}
		case "array":
			check(def.element);
			break;
		case "tuple":
			for (const el of def.items) check(el);
			check(def.rest);
			break;
		case "record":
		case "map":
			check(def.keyType);
			check(def.valueType);
			break;
		case "set":
			check(def.valueType);
			break;
		case "union":
			for (const el of def.options) check(el);
			break;
		case "intersection":
			check(def.left);
			check(def.right);
			break;
		case "optional":
		case "nullable":
		case "default":
		case "prefault":
		case "catch":
		case "readonly":
		case "nonoptional":
		case "promise":
		case "success":
			check(def.innerType);
			break;
		case "pipe":
			check(def.in);
			check(def.out);
			break;
		case "function":
			check(def.input);
			check(def.output);
			break;
		case "lazy": {
			const inner = def._cachedInner ?? (resolve ? inst._zod.innerType : void 0);
			merge(inner ? isRecursive(inner, stack, false) : ASSUMED);
			break;
		}
		case "template_literal":
		case "string":
		case "number":
		case "int":
		case "boolean":
		case "bigint":
		case "symbol":
		case "undefined":
		case "null":
		case "void":
		case "never":
		case "any":
		case "unknown":
		case "date":
		case "nan":
		case "enum":
		case "literal":
		case "file":
		case "transform":
		case "custom": break;
		default: for (const key in def) {
			const desc = Object.getOwnPropertyDescriptor(def, key);
			if (!desc || desc.get) continue;
			const value = desc.value;
			if (!value || typeof value !== "object") continue;
			if (value._zod) check(value);
			else if (Array.isArray(value)) for (const el of value) check(el);
		}
	}
	stack.delete(inst);
	return settle(inst, result);
}
/** An assumed answer must not outlive the resolution that settles it, so only a certain one is cached. */
function settle(inst, answer) {
	if (answer !== ASSUMED) recursive.set(inst, answer === PROVEN);
	return answer;
}
function bucketFor(state, inst) {
	let bucket = state.buckets.get(inst);
	if (!bucket) {
		bucket = /* @__PURE__ */ new WeakMap();
		state.buckets.set(inst, bucket);
	}
	return bucket;
}
let handoff;
const open = [];
const memo = {
	alloc(_inst, payload, empty) {
		const bucket = handoff;
		if (!bucket) return empty;
		handoff = void 0;
		const entry = {
			value: empty,
			issues: null
		};
		bucket.set(payload.value, entry);
		open.push(entry);
		return empty;
	},
	guard(inst) {
		var _a;
		(_a = inst._zod).deferred ?? (_a.deferred = []);
		inst._zod.deferred.push(() => {
			const base = inst._zod.parse;
			const wrapped = (payload, ctx) => {
				if (ctx.direction !== "backward" && isBackEdge(ctx, payload.value)) throw new $ZodCyclicError();
				return base(payload, ctx);
			};
			inst._zod.parse = wrapped;
			if (inst._zod.run === base) inst._zod.run = wrapped;
		});
	},
	attach(inst) {
		var _a;
		let isRecursiveInst;
		let rechecked = false;
		let lastCtx;
		let lastBucket;
		(_a = inst._zod).deferred ?? (_a.deferred = []);
		inst._zod.deferred.push(() => {
			const base = inst._zod.parse;
			const wrapped = (payload, ctx) => {
				if (isRecursiveInst === void 0) {
					const walked = isRecursive(inst, /* @__PURE__ */ new Set(), false);
					if (walked === NONE) {
						inst._zod.parse = base;
						if (inst._zod.run === wrapped) inst._zod.run = base;
						return base(payload, ctx);
					}
					if (walked === PROVEN || rechecked) isRecursiveInst = true;
					else rechecked = true;
				}
				const input = payload.value;
				if (!isRef(input)) return base(payload, ctx);
				let state = ctx[STATE];
				if (!state) {
					state = {
						buckets: /* @__PURE__ */ new WeakMap(),
						backEdges: void 0
					};
					ctx[STATE] = state;
				}
				let bucket;
				if (lastCtx === ctx) bucket = lastBucket;
				else {
					bucket = bucketFor(state, inst);
					lastCtx = ctx;
					lastBucket = bucket;
				}
				const hit = bucket.get(input);
				if (hit) {
					payload.value = hit.value;
					if (hit.issues) {
						if (hit.issues.length) payload.issues.push(...cloneIssues(hit.issues));
					} else {
						payload.memo = true;
						state.backEdges ?? (state.backEdges = /* @__PURE__ */ new WeakSet());
						state.backEdges.add(hit.value);
					}
					return payload;
				}
				handoff = bucket;
				const depth = open.length;
				const result = base(payload, ctx);
				handoff = void 0;
				const entry = open.length > depth ? open.pop() : void 0;
				if (result instanceof Promise) return result.then((r) => {
					if (entry) entry.issues = r.issues.length ? cloneIssues(r.issues) : NO_ISSUES;
					return r;
				});
				if (entry) entry.issues = result.issues.length ? cloneIssues(result.issues) : NO_ISSUES;
				return result;
			};
			inst._zod.parse = wrapped;
			if (inst._zod.run === base) inst._zod.run = wrapped;
		});
	}
};
/** The memoizer that gives containers cycle support. `zod` installs it by default; `zod/mini` opts in with `config({ memoizer: memoizer() })`. */
function memoizer() {
	return memo;
}
/** Whether this value is a node a back-edge resolved to before it finished. */
function isBackEdge(ctx, value) {
	const backEdges = ctx[STATE]?.backEdges;
	return backEdges !== void 0 && isRef(value) && backEdges.has(value);
}
// node_modules/zod/v4/locales/en.js
const error = () => {
	const Sizable = {
		string: {
			unit: "characters",
			verb: "to have"
		},
		file: {
			unit: "bytes",
			verb: "to have"
		},
		array: {
			unit: "items",
			verb: "to have"
		},
		set: {
			unit: "items",
			verb: "to have"
		},
		map: {
			unit: "entries",
			verb: "to have"
		}
	};
	function getSizing(origin) {
		return Sizable[origin] ?? null;
	}
	const FormatDictionary = {
		regex: "input",
		email: "email address",
		url: "URL",
		emoji: "emoji",
		uuid: "UUID",
		uuidv4: "UUIDv4",
		uuidv6: "UUIDv6",
		nanoid: "nanoid",
		guid: "GUID",
		cuid: "cuid",
		cuid2: "cuid2",
		ulid: "ULID",
		xid: "XID",
		ksuid: "KSUID",
		datetime: "ISO datetime",
		date: "ISO date",
		time: "ISO time",
		duration: "ISO duration",
		ipv4: "IPv4 address",
		ipv6: "IPv6 address",
		mac: "MAC address",
		cidrv4: "IPv4 range",
		cidrv6: "IPv6 range",
		base64: "base64-encoded string",
		base64url: "base64url-encoded string",
		json_string: "JSON string",
		e164: "E.164 number",
		currency_code: "currency code",
		credit_card: "credit card number",
		iban: "IBAN",
		jwt: "JWT",
		template_literal: "input"
	};
	const TypeDictionary = { nan: "NaN" };
	function getTypeName(type, input) {
		if (type === "number" && typeof input === "number" && !Number.isFinite(input)) return String(input);
		return TypeDictionary[type] ?? type;
	}
	return (issue) => {
		switch (issue.code) {
			case "invalid_type": return `Invalid input: expected ${getTypeName(issue.expected)}, received ${getTypeName(parsedType(issue.input), issue.input)}`;
			case "invalid_value":
				if (issue.values.length === 1) return `Invalid input: expected ${stringifyPrimitive(issue.values[0])}`;
				return `Invalid option: expected one of ${joinValues(issue.values, "|")}`;
			case "too_big": {
				const adj = issue.exact ? "exactly " : issue.inclusive ? "<=" : "<";
				const sizing = getSizing(issue.origin);
				if (sizing) return `Too big: expected ${issue.origin ?? "value"} to have ${adj}${issue.maximum.toString()} ${sizing.unit ?? "elements"}`;
				return `Too big: expected ${issue.origin ?? "value"} to be ${adj}${issue.maximum.toString()}`;
			}
			case "too_small": {
				const adj = issue.exact ? "exactly " : issue.inclusive ? ">=" : ">";
				const sizing = getSizing(issue.origin);
				if (sizing) return `Too small: expected ${issue.origin} to have ${adj}${issue.minimum.toString()} ${sizing.unit}`;
				return `Too small: expected ${issue.origin} to be ${adj}${issue.minimum.toString()}`;
			}
			case "invalid_format": {
				const _issue = issue;
				if (_issue.format === "starts_with") return `Invalid string: must start with "${_issue.prefix}"`;
				if (_issue.format === "ends_with") return `Invalid string: must end with "${_issue.suffix}"`;
				if (_issue.format === "includes") return `Invalid string: must include "${_issue.includes}"`;
				if (_issue.format === "regex") return `Invalid string: must match pattern ${_issue.pattern}`;
				return `Invalid ${FormatDictionary[_issue.format] ?? issue.format}`;
			}
			case "not_multiple_of": return `Invalid number: must be a multiple of ${issue.divisor}`;
			case "unrecognized_keys": return `Unrecognized key${issue.keys.length > 1 ? "s" : ""}: ${joinValues(issue.keys, ", ")}`;
			case "invalid_key": return `Invalid key in ${issue.origin}`;
			case "invalid_union":
				if (issue.options && Array.isArray(issue.options) && issue.options.length > 0) return `Invalid discriminator value. Expected ${issue.options.map((o) => `'${o}'`).join(" | ")}`;
				if (issue.inclusive === false) return "Invalid input: more than one option matched";
				return "Invalid input";
			case "invalid_element": return `Invalid value in ${issue.origin}`;
			default: return `Invalid input`;
		}
	};
};
function en_default() {
	return { localeError: error() };
}
// node_modules/zod/v4/core/registries.js
var _a;
var $ZodRegistry = class {
	constructor() {
		this._map = /* @__PURE__ */ new WeakMap();
		this._idmap = /* @__PURE__ */ new Map();
	}
	add(schema, ..._meta) {
		const meta = _meta[0];
		this._map.set(schema, meta);
		if (meta && typeof meta === "object" && "id" in meta) this._idmap.set(meta.id, schema);
		return this;
	}
	clear() {
		this._map = /* @__PURE__ */ new WeakMap();
		this._idmap = /* @__PURE__ */ new Map();
		return this;
	}
	remove(schema) {
		const meta = this._map.get(schema);
		if (meta && typeof meta === "object" && "id" in meta) this._idmap.delete(meta.id);
		this._map.delete(schema);
		return this;
	}
	get(schema) {
		const p = schema._zod.parent;
		if (p) {
			const pm = { ...this.get(p) ?? {} };
			delete pm.id;
			const f = {
				...pm,
				...this._map.get(schema)
			};
			return Object.keys(f).length ? f : void 0;
		}
		return this._map.get(schema);
	}
	has(schema) {
		return this._map.has(schema);
	}
};
function registry() {
	return new $ZodRegistry();
}
(_a = globalThis).__zod_globalRegistry ?? (_a.__zod_globalRegistry = registry());
const globalRegistry = globalThis.__zod_globalRegistry;
// node_modules/zod/v4/core/api.js
function snapshotChecks(def) {
	if (def.checks) def.checks = [...def.checks];
	return def;
}
// @__NO_SIDE_EFFECTS__
function _string(Class, params) {
	return new Class(snapshotChecks({
		type: "string",
		...normalizeParams(params)
	}));
}
// @__NO_SIDE_EFFECTS__
function _email(Class, params) {
	return new Class({
		type: "string",
		format: "email",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _guid(Class, params) {
	return new Class({
		type: "string",
		format: "guid",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _uuid(Class, params) {
	return new Class({
		type: "string",
		format: "uuid",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _uuidv4(Class, params) {
	return new Class({
		type: "string",
		format: "uuid",
		check: "string_format",
		abort: false,
		version: "v4",
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _uuidv6(Class, params) {
	return new Class({
		type: "string",
		format: "uuid",
		check: "string_format",
		abort: false,
		version: "v6",
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _uuidv7(Class, params) {
	return new Class({
		type: "string",
		format: "uuid",
		check: "string_format",
		abort: false,
		version: "v7",
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _url(Class, params) {
	return new Class({
		type: "string",
		format: "url",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _emoji(Class, params) {
	return new Class({
		type: "string",
		format: "emoji",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _nanoid(Class, params) {
	return new Class({
		type: "string",
		format: "nanoid",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
/**
* @deprecated CUID v1 is deprecated by its authors due to information leakage
* (timestamps embedded in the id). Use {@link _cuid2} instead.
* See https://github.com/paralleldrive/cuid.
*/
// @__NO_SIDE_EFFECTS__
function _cuid(Class, params) {
	return new Class({
		type: "string",
		format: "cuid",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _cuid2(Class, params) {
	return new Class({
		type: "string",
		format: "cuid2",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _ulid(Class, params) {
	return new Class({
		type: "string",
		format: "ulid",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _xid(Class, params) {
	return new Class({
		type: "string",
		format: "xid",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _ksuid(Class, params) {
	return new Class({
		type: "string",
		format: "ksuid",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _ipv4(Class, params) {
	return new Class({
		type: "string",
		format: "ipv4",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _ipv6(Class, params) {
	return new Class({
		type: "string",
		format: "ipv6",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _cidrv4(Class, params) {
	return new Class({
		type: "string",
		format: "cidrv4",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _cidrv6(Class, params) {
	return new Class({
		type: "string",
		format: "cidrv6",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _base64(Class, params) {
	return new Class({
		type: "string",
		format: "base64",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _base64url(Class, params) {
	return new Class({
		type: "string",
		format: "base64url",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _e164(Class, params) {
	return new Class({
		type: "string",
		format: "e164",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _jwt(Class, params) {
	return new Class({
		type: "string",
		format: "jwt",
		check: "string_format",
		abort: false,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _isoDateTime(Class, params) {
	return new Class({
		type: "string",
		format: "datetime",
		check: "string_format",
		offset: false,
		local: false,
		precision: null,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _isoDate(Class, params) {
	return new Class({
		type: "string",
		format: "date",
		check: "string_format",
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _isoTime(Class, params) {
	return new Class({
		type: "string",
		format: "time",
		check: "string_format",
		precision: null,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _isoDuration(Class, params) {
	return new Class({
		type: "string",
		format: "duration",
		check: "string_format",
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _number(Class, params) {
	return new Class(snapshotChecks({
		type: "number",
		checks: [],
		...normalizeParams(params)
	}));
}
// @__NO_SIDE_EFFECTS__
function _int(Class, params) {
	return new Class({
		type: "number",
		check: "number_format",
		abort: false,
		format: "safeint",
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _boolean(Class, params) {
	return new Class({
		type: "boolean",
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _unknown(Class) {
	return new Class({ type: "unknown" });
}
// @__NO_SIDE_EFFECTS__
function _never(Class, params) {
	return new Class({
		type: "never",
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _lt(value, params) {
	return new $ZodCheckLessThan({
		check: "less_than",
		...normalizeParams(params),
		value,
		inclusive: false
	});
}
// @__NO_SIDE_EFFECTS__
function _lte(value, params) {
	return new $ZodCheckLessThan({
		check: "less_than",
		...normalizeParams(params),
		value,
		inclusive: true
	});
}
// @__NO_SIDE_EFFECTS__
function _gt(value, params) {
	return new $ZodCheckGreaterThan({
		check: "greater_than",
		...normalizeParams(params),
		value,
		inclusive: false
	});
}
// @__NO_SIDE_EFFECTS__
function _gte(value, params) {
	return new $ZodCheckGreaterThan({
		check: "greater_than",
		...normalizeParams(params),
		value,
		inclusive: true
	});
}
// @__NO_SIDE_EFFECTS__
function _multipleOf(value, params) {
	return new $ZodCheckMultipleOf({
		check: "multiple_of",
		...normalizeParams(params),
		value
	});
}
// @__NO_SIDE_EFFECTS__
function _maxLength(maximum, params) {
	return new $ZodCheckMaxLength({
		check: "max_length",
		...normalizeParams(params),
		maximum
	});
}
// @__NO_SIDE_EFFECTS__
function _minLength(minimum, params) {
	return new $ZodCheckMinLength({
		check: "min_length",
		...normalizeParams(params),
		minimum
	});
}
// @__NO_SIDE_EFFECTS__
function _length(length, params) {
	return new $ZodCheckLengthEquals({
		check: "length_equals",
		...normalizeParams(params),
		length
	});
}
// @__NO_SIDE_EFFECTS__
function _regex(pattern, params) {
	return new $ZodCheckRegex({
		check: "string_format",
		format: "regex",
		...normalizeParams(params),
		pattern
	});
}
// @__NO_SIDE_EFFECTS__
function _lowercase(params) {
	return new $ZodCheckLowerCase({
		check: "string_format",
		format: "lowercase",
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _uppercase(params) {
	return new $ZodCheckUpperCase({
		check: "string_format",
		format: "uppercase",
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _includes(includes, params) {
	return new $ZodCheckIncludes({
		check: "string_format",
		format: "includes",
		...normalizeParams(params),
		includes
	});
}
// @__NO_SIDE_EFFECTS__
function _startsWith(prefix, params) {
	return new $ZodCheckStartsWith({
		check: "string_format",
		format: "starts_with",
		...normalizeParams(params),
		prefix
	});
}
// @__NO_SIDE_EFFECTS__
function _endsWith(suffix, params) {
	return new $ZodCheckEndsWith({
		check: "string_format",
		format: "ends_with",
		...normalizeParams(params),
		suffix
	});
}
// @__NO_SIDE_EFFECTS__
function _overwrite(tx) {
	return new $ZodCheckOverwrite({
		check: "overwrite",
		tx
	});
}
// @__NO_SIDE_EFFECTS__
function _normalize(form) {
	return /* @__PURE__ */ _overwrite((input) => input.normalize(form));
}
// @__NO_SIDE_EFFECTS__
function _trim() {
	return /* @__PURE__ */ _overwrite((input) => input.trim());
}
// @__NO_SIDE_EFFECTS__
function _toLowerCase() {
	return /* @__PURE__ */ _overwrite((input) => input.toLowerCase());
}
// @__NO_SIDE_EFFECTS__
function _toUpperCase() {
	return /* @__PURE__ */ _overwrite((input) => input.toUpperCase());
}
// @__NO_SIDE_EFFECTS__
function _slugify() {
	return /* @__PURE__ */ _overwrite((input) => slugify(input));
}
// @__NO_SIDE_EFFECTS__
function _array(Class, element, params) {
	return new Class({
		type: "array",
		element,
		...normalizeParams(params)
	});
}
// @__NO_SIDE_EFFECTS__
function _refine(Class, fn, _params) {
	return new Class({
		type: "custom",
		check: "custom",
		fn,
		...normalizeParams(_params)
	});
}
// @__NO_SIDE_EFFECTS__
function _superRefine(fn, params) {
	const ch = /* @__PURE__ */ _check((payload) => {
		payload.addIssue = (issue$2) => {
			if (typeof issue$2 === "string") payload.issues.push(issue(issue$2, payload.value, ch._zod.def));
			else {
				const _issue = issue$2;
				if (_issue.fatal) _issue.continue = false;
				_issue.code ?? (_issue.code = "custom");
				if (!("input" in _issue)) _issue.input = payload.value;
				_issue.inst ?? (_issue.inst = ch);
				_issue.continue ?? (_issue.continue = !ch._zod.def.abort);
				payload.issues.push(issue(_issue));
			}
		};
		return fn(payload.value, payload);
	}, params);
	return ch;
}
// @__NO_SIDE_EFFECTS__
function _check(fn, params) {
	const ch = new $ZodCheck({
		check: "custom",
		...normalizeParams(params)
	});
	ch._zod.check = fn;
	return ch;
}
// node_modules/zod/v4/core/to-json-schema.js
function assignProps(target, ...sources) {
	for (const source of sources) for (const key of Reflect.ownKeys(source)) if (Object.prototype.propertyIsEnumerable.call(source, key)) assignProp(target, key, source[key]);
	return target;
}
function initializeContext(params) {
	let target = params?.target ?? "draft-2020-12";
	if (target === "draft-4") target = "draft-04";
	if (target === "draft-7") target = "draft-07";
	return {
		processors: params.processors ?? {},
		metadataRegistry: params?.metadata ?? globalRegistry,
		target,
		unrepresentable: params?.unrepresentable ?? "throw",
		override: params?.override ?? (() => {}),
		io: params?.io ?? "output",
		counter: 0,
		seen: /* @__PURE__ */ new Map(),
		sharedDefsExtractedFor: void 0,
		sharedEmitDoneFor: void 0,
		cycles: params?.cycles ?? "ref",
		reused: params?.reused ?? "inline",
		intersections: [],
		deferred: [],
		external: params?.external ?? void 0
	};
}
/**
* Applies the `unrepresentable` setting at a site that has no JSON Schema equivalent. Throws
* `message` unless the setting (or the handler's return value) says otherwise. Returns `true` if a
* custom JSON Schema was written into `json`, in which case the caller must not write its own.
*/
function handleUnrepresentable(schema, ctx, json, params, message) {
	const result = typeof ctx.unrepresentable === "function" ? ctx.unrepresentable({
		zodSchema: schema,
		path: params.path,
		message
	}) : ctx.unrepresentable;
	if (result === "any") return false;
	if (result === void 0 || result === "throw") throw new Error(message);
	Object.assign(json, result);
	return true;
}
function processSchema(schema, ctx, _params = {
	path: [],
	schemaPath: []
}) {
	var _a;
	const def = schema._zod.def;
	const seen = ctx.seen.get(schema);
	if (seen) {
		seen.count++;
		if (_params.schemaPath.includes(schema)) seen.cycle = _params.path;
		return seen.schema;
	}
	const result = {
		schema: {},
		count: 1,
		cycle: void 0,
		path: _params.path
	};
	ctx.seen.set(schema, result);
	ctx.sharedDefsExtractedFor = void 0;
	ctx.sharedEmitDoneFor = void 0;
	const overrideSchema = schema._zod.toJSONSchema?.();
	if (overrideSchema) result.schema = overrideSchema;
	else {
		const params = {
			..._params,
			schemaPath: [..._params.schemaPath, schema],
			path: _params.path
		};
		if (schema._zod.processJSONSchema) schema._zod.processJSONSchema(ctx, result.schema, params);
		else {
			const _json = result.schema;
			const processor = ctx.processors[def.type];
			if (!processor) throw new Error(`[toJSONSchema]: Non-representable type encountered: ${def.type}`);
			processor(schema, ctx, _json, params);
		}
		const parent = schema._zod.parent;
		if (parent) {
			if (!result.ref) result.ref = parent;
			processSchema(parent, ctx, params);
			ctx.seen.get(parent).isParent = true;
		}
	}
	const meta = ctx.metadataRegistry.get(schema);
	if (meta) assignProps(result.schema, meta);
	if (ctx.io === "input" && isTransforming(schema)) {
		delete result.schema.examples;
		delete result.schema.default;
	}
	if (ctx.io === "input" && "_prefault" in result.schema) (_a = result.schema).default ?? (_a.default = result.schema._prefault);
	delete result.schema._prefault;
	return ctx.seen.get(schema).schema;
}
function encodeJSONPointerSegment(segment) {
	return segment.replace(/~/g, "~0").replace(/\//g, "~1");
}
function extractDefs(ctx, schema) {
	const root = ctx.seen.get(schema);
	if (!root) throw new Error("Unprocessed schema. This is a bug in Zod.");
	if (ctx.external && ctx.sharedDefsExtractedFor === ctx.external) return;
	const idToSchema = /* @__PURE__ */ new Map();
	for (const entry of ctx.seen.entries()) {
		const id = ctx.metadataRegistry.get(entry[0])?.id;
		if (id) {
			const existing = idToSchema.get(id);
			if (existing && existing !== entry[0]) throw new Error(`Duplicate schema id "${id}" detected during JSON Schema conversion. Two different schemas cannot share the same id when converted together.`);
			idToSchema.set(id, entry[0]);
		}
	}
	const makeURI = (entry) => {
		const defsSegment = ctx.target === "draft-2020-12" ? "$defs" : "definitions";
		if (ctx.external) {
			const externalId = ctx.external.registry.get(entry[0])?.id;
			const uriGenerator = ctx.external.uri ?? ((id) => id);
			if (externalId) return { ref: uriGenerator(externalId) };
			const id = entry[1].defId ?? entry[1].schema.id ?? `schema${ctx.counter++}`;
			entry[1].defId = id;
			return {
				defId: id,
				ref: `${uriGenerator("__shared")}#/${defsSegment}/${encodeJSONPointerSegment(id)}`
			};
		}
		const uriPrefix = `#`;
		const defUriPrefix = `${uriPrefix}/${defsSegment}/`;
		if (entry[1] === root && !entry[1].schema.id) return { ref: uriPrefix };
		const defId = entry[1].schema.id ?? `__schema${ctx.counter++}`;
		return {
			defId,
			ref: defUriPrefix + encodeJSONPointerSegment(defId)
		};
	};
	const extractToDef = (entry) => {
		if (entry[1].schema.$ref) return;
		const seen = entry[1];
		const { ref, defId } = makeURI(entry);
		seen.def = { ...seen.schema };
		if (defId) seen.defId = defId;
		const schema = seen.schema;
		for (const key in schema) delete schema[key];
		schema.$ref = ref;
	};
	if (ctx.cycles === "throw") for (const entry of ctx.seen.entries()) {
		const seen = entry[1];
		if (seen.cycle) throw new Error(`Cycle detected: #/${seen.cycle?.join("/")}/<root>

Set the \`cycles\` parameter to \`"ref"\` to resolve cyclical schemas with defs.`);
	}
	for (const entry of ctx.seen.entries()) {
		const seen = entry[1];
		if (schema === entry[0]) {
			extractToDef(entry);
			continue;
		}
		if (ctx.external) {
			const ext = ctx.external.registry.get(entry[0])?.id;
			if (schema !== entry[0] && ext) {
				extractToDef(entry);
				continue;
			}
		}
		if (ctx.metadataRegistry.get(entry[0])?.id) {
			extractToDef(entry);
			continue;
		}
		if (seen.cycle) {
			extractToDef(entry);
			continue;
		}
		if (seen.count > 1) {
			if (ctx.reused === "ref") extractToDef(entry);
		}
	}
	if (ctx.external) ctx.sharedDefsExtractedFor = ctx.external;
}
/** Rewrites `anyOf: [{type: "a"}, {type: "b"}]` to `type: ["a", "b"]`, which every JSON Schema draft treats as equivalent and most consumers render far better for the nullable case. Only branches that are a bare type assertion qualify — anything carrying a constraint, `$ref`, `const` or metadata is left alone. Runs after `flattenRef`, so a branch an override decorated or `$defs` extraction turned into a `$ref` is no longer bare and correctly stays in `anyOf`. `oneOf` is excluded: `integer` and `number` overlap, so "exactly one" and "at least one" are not the same there. OpenAPI 3.0 is excluded: its `type` must be a single string. */
function compactTypeUnion(schema) {
	const options = schema.anyOf;
	if (!Array.isArray(options) || options.length === 0 || schema.type !== void 0) return;
	const types = [];
	for (const option of options) {
		if (!option || typeof option !== "object") return;
		compactTypeUnion(option);
		const keys = Object.keys(option);
		if (keys.length !== 1 || keys[0] !== "type") return;
		const type = option.type;
		for (const member of Array.isArray(type) ? type : [type]) {
			if (typeof member !== "string") return;
			if (!types.includes(member)) types.push(member);
		}
	}
	delete schema.anyOf;
	schema.type = types.length === 1 ? types[0] : types;
}
/** Keywords `foldIntersection` knows how to combine. Anything else — `$ref`, `patternProperties`,
* an annotation like `description` — makes a member unfoldable, so a constraint this does not
* understand leaves the `allOf` alone instead of being silently dropped or misattributed. */
const FOLDABLE_KEYS = /* @__PURE__ */ new Set([
	"type",
	"properties",
	"required",
	"additionalProperties"
]);
const UNION_KEYS = ["oneOf", "anyOf"];
/** A member's constraint on a key it does not declare itself. A `catchall` states one; `false`, an absent `additionalProperties`, and the empty schema a loose object emits state nothing. */
function undeclaredConstraint(member) {
	const extra = member.additionalProperties;
	if (extra === void 0 || extra === false || typeof extra !== "object" || extra === null) return null;
	return Object.keys(extra).length ? extra : null;
}
/** Combines object members into the single object they describe together, or returns `null` if any of them carries a keyword outside {@link FOLDABLE_KEYS}. */
function foldObjects(members) {
	const objects = [];
	for (const member of members) {
		if (typeof member !== "object" || member.type !== "object") return null;
		for (const key in member) if (!FOLDABLE_KEYS.has(key)) return null;
		objects.push(member);
	}
	const properties = {};
	const required = /* @__PURE__ */ new Set();
	for (const object of objects) {
		for (const key in object.properties) {
			if (Object.prototype.hasOwnProperty.call(properties, key)) continue;
			const parts = [];
			for (const other of objects) {
				const part = other.properties?.[key] ?? undeclaredConstraint(other);
				if (part === null || part === void 0) continue;
				if (!parts.some((seen) => JSON.stringify(seen) === JSON.stringify(part))) parts.push(part);
			}
			assignProp(properties, key, parts.length === 1 ? parts[0] : foldObjects(parts) ?? { allOf: parts });
		}
		for (const key of object.required ?? []) required.add(key);
	}
	const folded = {
		type: "object",
		properties
	};
	if (required.size) folded.required = [...required];
	if (objects.every((object) => object.additionalProperties === false)) folded.additionalProperties = false;
	else {
		const constraints = [];
		for (const object of objects) {
			const constraint = undeclaredConstraint(object);
			if (constraint && !constraints.some((seen) => JSON.stringify(seen) === JSON.stringify(constraint))) constraints.push(constraint);
		}
		if (constraints.length === 1) folded.additionalProperties = constraints[0];
		else if (constraints.length > 1) folded.additionalProperties = { allOf: constraints };
	}
	return folded;
}
/** `additionalProperties` in an `allOf` member sees only that member's own `properties`, so two
* closed object members reject each other's keys and the schema validates nothing. Zod's parser
* pools the key sets instead — `handleIntersectionResults` reports a key as unrecognized only when
* *every* side rejects it — so the emitted schema has to pool them too, and folding the members
* into one object is the encoding that says so on every target.
*
* This runs from `finalize`, after `extractDefs`, which is what keeps it clear of the `$ref`
* machinery: a member extracted into `$defs` is already a `$ref` by now and declines to fold, so it
* keeps its reference and its own closedness rather than being inlined as a stale copy. */
function foldIntersection(json) {
	const allOf = json.allOf;
	if (!Array.isArray(allOf) || allOf.length < 2) return;
	for (const key of FOLDABLE_KEYS) if (key in json) return;
	const unions = allOf.filter((m) => UNION_KEYS.some((k) => Array.isArray(m[k])));
	let folded = null;
	if (!unions.length) folded = foldObjects(allOf);
	else {
		const union = unions[0];
		const keyword = UNION_KEYS.find((k) => Array.isArray(union[k]));
		if (Object.keys(union).length !== 1) return;
		const rest = allOf.filter((m) => m !== union);
		const branches = union[keyword].map((branch) => foldObjects([...rest, branch]));
		if (branches.some((b) => !b)) return;
		folded = { [keyword]: branches };
	}
	if (!folded) return;
	delete json.allOf;
	assignProps(json, folded);
}
function finalize(ctx, schema) {
	const root = ctx.seen.get(schema);
	if (!root) throw new Error("Unprocessed schema. This is a bug in Zod.");
	const flattenRef = (zodSchema) => {
		const seen = ctx.seen.get(zodSchema);
		if (seen.ref === null) return;
		const schema = seen.def ?? seen.schema;
		const _cached = { ...schema };
		const ref = seen.ref;
		seen.ref = null;
		if (ref) {
			flattenRef(ref);
			const refSeen = ctx.seen.get(ref);
			const refSchema = refSeen.schema;
			if (refSchema.$ref && (ctx.target === "draft-07" || ctx.target === "draft-04" || ctx.target === "openapi-3.0")) {
				schema.allOf = schema.allOf ?? [];
				schema.allOf.push(refSchema);
			} else assignProps(schema, refSchema);
			assignProps(schema, _cached);
			if (zodSchema._zod.parent === ref) for (const key in schema) {
				if (key === "$ref" || key === "allOf") continue;
				if (!(key in _cached)) delete schema[key];
			}
			if (refSchema.$ref && refSeen.def) for (const key in schema) {
				if (key === "$ref" || key === "allOf") continue;
				if (key in refSeen.def && JSON.stringify(schema[key]) === JSON.stringify(refSeen.def[key])) delete schema[key];
			}
		}
		const parent = zodSchema._zod.parent;
		if (parent && parent !== ref) {
			flattenRef(parent);
			const parentSeen = ctx.seen.get(parent);
			if (parentSeen?.schema.$ref) {
				schema.$ref = parentSeen.schema.$ref;
				if (parentSeen.def) for (const key in schema) {
					if (key === "$ref" || key === "allOf") continue;
					if (key in parentSeen.def && JSON.stringify(schema[key]) === JSON.stringify(parentSeen.def[key])) delete schema[key];
				}
			}
		}
		ctx.override({
			zodSchema,
			jsonSchema: schema,
			path: seen.path ?? []
		});
	};
	if (!ctx.external || ctx.sharedEmitDoneFor !== ctx.external) {
		for (const entry of [...ctx.seen.entries()].reverse()) flattenRef(entry[0]);
		if (ctx.target !== "openapi-3.0") for (const entry of ctx.seen.entries()) compactTypeUnion(entry[1].def ?? entry[1].schema);
		for (const rewrite of ctx.deferred) rewrite();
		if (ctx.intersections.length) {
			const carriers = /* @__PURE__ */ new Map();
			for (const seen of ctx.seen.values()) for (const json of [seen.schema, seen.def]) {
				const allOf = json?.allOf;
				if (!Array.isArray(allOf)) continue;
				const existing = carriers.get(allOf);
				if (existing) existing.push(json);
				else carriers.set(allOf, [json]);
			}
			for (const allOf of ctx.intersections) for (const json of carriers.get(allOf) ?? []) foldIntersection(json);
		}
	}
	const result = {};
	if (ctx.target === "draft-2020-12") result.$schema = "https://json-schema.org/draft/2020-12/schema";
	else if (ctx.target === "draft-07") result.$schema = "http://json-schema.org/draft-07/schema#";
	else if (ctx.target === "draft-04") result.$schema = "http://json-schema.org/draft-04/schema#";
	else ctx.target;
	if (ctx.external?.uri) {
		const id = ctx.external.registry.get(schema)?.id;
		if (!id) throw new Error("Schema is missing an `id` property");
		result.$id = ctx.external.uri(id);
	}
	assignProps(result, root.defId ? root.schema : root.def ?? root.schema);
	const rootMetaId = ctx.metadataRegistry.get(schema)?.id;
	if (rootMetaId !== void 0 && result.id === rootMetaId) delete result.id;
	const defs = ctx.external?.defs ?? {};
	if (!ctx.external || ctx.sharedEmitDoneFor !== ctx.external) for (const entry of ctx.seen.entries()) {
		const seen = entry[1];
		if (seen.def && seen.defId) {
			if (seen.def.id === seen.defId) delete seen.def.id;
			assignProp(defs, seen.defId, seen.def);
		}
	}
	if (ctx.external) ctx.sharedEmitDoneFor = ctx.external;
	if (ctx.external) {} else if (Object.keys(defs).length > 0) {
		if (ctx.target === "draft-2020-12") result.$defs = defs;
		else result.definitions = defs;
	}
	try {
		const finalized = JSON.parse(JSON.stringify(result));
		Object.defineProperty(finalized, "~standard", {
			value: {
				...schema["~standard"],
				jsonSchema: {
					input: createStandardJSONSchemaMethod(schema, "input", ctx.processors),
					output: createStandardJSONSchemaMethod(schema, "output", ctx.processors)
				}
			},
			enumerable: false,
			writable: false
		});
		return finalized;
	} catch (_err) {
		throw new Error("Error converting schema to JSON.");
	}
}
function isTransforming(_schema, _ctx) {
	const ctx = _ctx ?? { seen: /* @__PURE__ */ new Set() };
	if (ctx.seen.has(_schema)) return false;
	ctx.seen.add(_schema);
	const def = _schema._zod.def;
	if (def.type === "transform") return true;
	if (def.type === "array") return isTransforming(def.element, ctx);
	if (def.type === "set") return isTransforming(def.valueType, ctx);
	if (def.type === "lazy") return isTransforming(def.getter(), ctx);
	if (def.type === "promise" || def.type === "optional" || def.type === "nonoptional" || def.type === "nullable" || def.type === "readonly" || def.type === "default" || def.type === "prefault" || def.type === "catch") return isTransforming(def.innerType, ctx);
	if (def.type === "intersection") return isTransforming(def.left, ctx) || isTransforming(def.right, ctx);
	if (def.type === "record" || def.type === "map") return isTransforming(def.keyType, ctx) || isTransforming(def.valueType, ctx);
	if (def.type === "pipe") {
		if (_schema._zod.traits.has("$ZodCodec")) return true;
		return isTransforming(def.in, ctx) || isTransforming(def.out, ctx);
	}
	if (def.type === "object") {
		for (const key in def.shape) if (isTransforming(def.shape[key], ctx)) return true;
		return false;
	}
	if (def.type === "union") {
		for (const option of def.options) if (isTransforming(option, ctx)) return true;
		return false;
	}
	if (def.type === "tuple") {
		for (const item of def.items) if (isTransforming(item, ctx)) return true;
		if (def.rest && isTransforming(def.rest, ctx)) return true;
		return false;
	}
	return false;
}
/**
* Creates a toJSONSchema method for a schema instance.
* This encapsulates the logic of initializing context, processing, extracting defs, and finalizing.
*/
const createToJSONSchemaMethod = (schema, processors = {}) => (params) => {
	const ctx = initializeContext({
		...params,
		processors
	});
	processSchema(schema, ctx);
	extractDefs(ctx, schema);
	return finalize(ctx, schema);
};
const createStandardJSONSchemaMethod = (schema, io, processors = {}) => (params) => {
	const { libraryOptions, target } = params ?? {};
	const ctx = initializeContext({
		...libraryOptions ?? {},
		target,
		io,
		processors
	});
	processSchema(schema, ctx);
	extractDefs(ctx, schema);
	return finalize(ctx, schema);
};
// node_modules/zod/v4/core/json-schema-processors.js
const narrowMin = (agg, key, value) => {
	if (agg[key] === void 0 || value > agg[key]) agg[key] = value;
};
const narrowMax = (agg, key, value) => {
	if (agg[key] === void 0 || value < agg[key]) agg[key] = value;
};
const narrowBoth = (agg, value) => {
	narrowMin(agg, "minimum", value);
	narrowMax(agg, "maximum", value);
};
const addDivisor = (agg, value) => {
	agg.multipleOf ?? (agg.multipleOf = []);
	if (!agg.multipleOf.includes(value)) agg.multipleOf.push(value);
};
const addPattern = (agg, pattern) => {
	agg.patterns ?? (agg.patterns = /* @__PURE__ */ new Set());
	agg.patterns.add(pattern);
};
const intersectMime = (agg, mime) => {
	agg.mime = agg.mime ? agg.mime.filter((m) => mime.includes(m)) : [...mime];
};
const setFormat = (agg, format) => {
	agg.format = format;
	if (format.includes("int")) agg.isInt = true;
};
const minContributor = (agg, def) => narrowMin(agg, "minimum", def.minimum);
const maxContributor = (agg, def) => narrowMax(agg, "maximum", def.maximum);
const formatContributor = (ranges) => (agg, def) => {
	setFormat(agg, def.format);
	const [minimum, maximum] = ranges[def.format];
	narrowMin(agg, "minimum", minimum);
	narrowMax(agg, "maximum", maximum);
};
const contributors = {
	greater_than: (agg, def) => narrowMin(agg, def.inclusive ? "minimum" : "exclusiveMinimum", def.value),
	less_than: (agg, def) => narrowMax(agg, def.inclusive ? "maximum" : "exclusiveMaximum", def.value),
	multiple_of: (agg, def) => addDivisor(agg, def.value),
	number_format: formatContributor(NUMBER_FORMAT_RANGES),
	bigint_format: formatContributor(BIGINT_FORMAT_RANGES),
	min_length: minContributor,
	max_length: maxContributor,
	length_equals: (agg, def) => narrowBoth(agg, def.length),
	min_size: minContributor,
	max_size: maxContributor,
	size_equals: (agg, def) => narrowBoth(agg, def.size),
	string_format: (agg, def) => {
		setFormat(agg, def.format);
		if (def.pattern) addPattern(agg, def.pattern);
		if (def.format === "base64" || def.format === "base64url") agg.contentEncoding = def.format;
		if (def.local || def.precision === -1) agg.laxFormat = true;
	},
	mime_type: (agg, def) => intersectMime(agg, def.mime)
};
function aggregateChecks(schema) {
	const agg = {};
	const def = schema._zod.def;
	const list = schema._zod.traits.has("$ZodCheck") ? [schema, ...def.checks ?? []] : def.checks ?? [];
	for (const ch of list) contributors[ch._zod.def.check]?.(agg, ch._zod.def);
	const bag = schema._zod.bag;
	if (bag.minimum !== void 0) narrowMin(agg, "minimum", bag.minimum);
	if (bag.exclusiveMinimum !== void 0) narrowMin(agg, "exclusiveMinimum", bag.exclusiveMinimum);
	if (bag.maximum !== void 0) narrowMax(agg, "maximum", bag.maximum);
	if (bag.exclusiveMaximum !== void 0) narrowMax(agg, "exclusiveMaximum", bag.exclusiveMaximum);
	if (bag.multipleOf !== void 0) addDivisor(agg, bag.multipleOf);
	if (bag.format !== void 0) {
		agg.format ?? (agg.format = bag.format);
		if (bag.format.includes("int")) agg.isInt = true;
	}
	if (bag.mime) intersectMime(agg, bag.mime);
	for (const pattern of bag.patterns ?? []) addPattern(agg, pattern);
	return agg;
}
const formatMap = {
	guid: "uuid",
	url: "uri",
	datetime: "date-time",
	json_string: "json-string",
	regex: ""
};
const exactPatterns = /* @__PURE__ */ new Map([[base64Charset, base64], [base64urlCharset, base64url]]);
const exactPattern = (p) => exactPatterns.get(p) ?? p;
const stringProcessor = (schema, ctx, _json, _params) => {
	const json = _json;
	json.type = "string";
	const { minimum, maximum, format, patterns, contentEncoding, laxFormat } = aggregateChecks(schema);
	if (typeof minimum === "number") json.minLength = minimum;
	if (typeof maximum === "number") json.maxLength = maximum;
	if (format) {
		json.format = formatMap[format] ?? format;
		if (json.format === "") delete json.format;
		if (format === "time" || laxFormat) delete json.format;
	}
	if (contentEncoding) json.contentEncoding = contentEncoding;
	if (patterns && patterns.size > 0) {
		const patternList = [...patterns].map(exactPattern);
		if (patternList.length === 1) json.pattern = patternList[0].source;
		else if (patternList.length > 1) json.allOf = [...patternList.map((regex) => ({
			...ctx.target === "draft-07" || ctx.target === "draft-04" || ctx.target === "openapi-3.0" ? { type: "string" } : {},
			pattern: regex.source
		}))];
	}
};
const numberProcessor = (schema, ctx, _json, params) => {
	const json = _json;
	const { minimum, maximum, multipleOf, exclusiveMaximum, exclusiveMinimum, isInt } = aggregateChecks(schema);
	json.type = isInt ? "integer" : "number";
	const exMin = typeof exclusiveMinimum === "number" && exclusiveMinimum >= (minimum ?? Number.NEGATIVE_INFINITY);
	const exMax = typeof exclusiveMaximum === "number" && exclusiveMaximum <= (maximum ?? Number.POSITIVE_INFINITY);
	const legacy = ctx.target === "draft-04" || ctx.target === "openapi-3.0";
	if (exMin) {
		if (legacy) {
			json.minimum = exclusiveMinimum;
			json.exclusiveMinimum = true;
		} else json.exclusiveMinimum = exclusiveMinimum;
	} else if (typeof minimum === "number") json.minimum = minimum;
	if (exMax) {
		if (legacy) {
			json.maximum = exclusiveMaximum;
			json.exclusiveMaximum = true;
		} else json.exclusiveMaximum = exclusiveMaximum;
	} else if (typeof maximum === "number") json.maximum = maximum;
	if (multipleOf) {
		const divisors = /* @__PURE__ */ new Set();
		for (const divisor of multipleOf) if (Number.isFinite(divisor) && divisor !== 0) divisors.add(Math.abs(divisor));
		else handleUnrepresentable(schema, ctx, json, params, `A multipleOf divisor of ${divisor} cannot be represented in JSON Schema`);
		const [first, ...rest] = divisors;
		if (first !== void 0) json.multipleOf = first;
		if (rest.length) json.allOf = [...json.allOf ?? [], ...rest.map((m) => ({ multipleOf: m }))];
	}
};
const booleanProcessor = (_schema, _ctx, json, _params) => {
	json.type = "boolean";
};
const neverProcessor = (_schema, _ctx, json, _params) => {
	json.not = {};
};
const enumProcessor = (schema, _ctx, json, _params) => {
	const values = getEnumValues(schema._zod.def.entries);
	if (values.length === 0) {
		json.not = {};
		return;
	}
	if (values.every((v) => typeof v === "number")) json.type = "number";
	if (values.every((v) => typeof v === "string")) json.type = "string";
	json.enum = values;
};
const literalProcessor = (schema, ctx, json, params) => {
	const def = schema._zod.def;
	if (def.values.length === 0) {
		json.not = {};
		return;
	}
	const vals = [];
	for (const val of def.values) if (val === void 0) {
		if (handleUnrepresentable(schema, ctx, json, params, "Literal `undefined` cannot be represented in JSON Schema")) return;
	} else if (typeof val === "bigint") {
		if (handleUnrepresentable(schema, ctx, json, params, "BigInt literals cannot be represented in JSON Schema")) return;
		vals.push(Number(val));
	} else vals.push(val);
	if (vals.length === 0) {} else if (vals.length === 1) {
		const val = vals[0];
		json.type = val === null ? "null" : typeof val;
		if (ctx.target === "draft-04" || ctx.target === "openapi-3.0") json.enum = [val];
		else json.const = val;
	} else {
		if (vals.every((v) => typeof v === "number")) json.type = "number";
		if (vals.every((v) => typeof v === "string")) json.type = "string";
		if (vals.every((v) => typeof v === "boolean")) json.type = "boolean";
		if (vals.every((v) => v === null)) json.type = "null";
		json.enum = vals;
	}
};
const customProcessor = (schema, ctx, json, params) => {
	handleUnrepresentable(schema, ctx, json, params, "Custom types cannot be represented in JSON Schema");
};
const transformProcessor = (schema, ctx, json, params) => {
	handleUnrepresentable(schema, ctx, json, params, "Transforms cannot be represented in JSON Schema");
};
const arrayProcessor = (schema, ctx, _json, params) => {
	const json = _json;
	const def = schema._zod.def;
	const { minimum, maximum } = aggregateChecks(schema);
	if (typeof minimum === "number") json.minItems = minimum;
	if (typeof maximum === "number") json.maxItems = maximum;
	json.type = "array";
	json.items = processSchema(def.element, ctx, {
		...params,
		path: [...params.path, "items"]
	});
};
function inputOptin(schema) {
	const def = schema._zod.def;
	if (def.type === "pipe" && def.in._zod.traits.has("$ZodTransform")) return inputOptin(def.out);
	if (def.type === "catch") return inputOptin(def.innerType);
	return schema._zod.optin;
}
const objectProcessor = (schema, ctx, _json, params) => {
	const json = _json;
	const def = schema._zod.def;
	const shape = def.shape;
	if (Object.getOwnPropertySymbols(shape).length && handleUnrepresentable(schema, ctx, json, params, "Symbol keys cannot be represented in JSON Schema")) return;
	json.type = "object";
	json.properties = {};
	for (const key in shape) assignProp(json.properties, key, processSchema(shape[key], ctx, {
		...params,
		path: [
			...params.path,
			"properties",
			key
		]
	}));
	const requiredKeys = [];
	for (const key of Object.keys(shape)) {
		const field = def.shape[key];
		if (ctx.io === "input" ? inputOptin(field) === void 0 : field._zod.optout === void 0) requiredKeys.push(key);
	}
	if (requiredKeys.length > 0) json.required = requiredKeys;
	if (def.catchall?._zod.def.type === "never") json.additionalProperties = false;
	else if (!def.catchall) {
		if (ctx.io === "output") json.additionalProperties = false;
	} else if (def.catchall) json.additionalProperties = processSchema(def.catchall, ctx, {
		...params,
		path: [...params.path, "additionalProperties"]
	});
};
const unionProcessor = (schema, ctx, json, params) => {
	const def = schema._zod.def;
	const isExclusive = def.inclusive === false;
	const options = def.options.map((x, i) => processSchema(x, ctx, {
		...params,
		path: [
			...params.path,
			isExclusive ? "oneOf" : "anyOf",
			i
		]
	}));
	if (isExclusive) json.oneOf = options;
	else json.anyOf = options;
};
const intersectionProcessor = (schema, ctx, json, params) => {
	const def = schema._zod.def;
	const a = processSchema(def.left, ctx, {
		...params,
		path: [
			...params.path,
			"allOf",
			0
		]
	});
	const b = processSchema(def.right, ctx, {
		...params,
		path: [
			...params.path,
			"allOf",
			1
		]
	});
	const isSimpleIntersection = (val) => "allOf" in val && Object.keys(val).length === 1;
	const allOf = [...isSimpleIntersection(a) ? a.allOf : [a], ...isSimpleIntersection(b) ? b.allOf : [b]];
	json.allOf = allOf;
	ctx.intersections.push(allOf);
};
/** JSON object keys are always strings, so a numeric record key schema is re-expressed over the
* numeric-string form the record parser matches. Deferred to `finalize`, after the flatten: a key
* behind a wrapper only carries its own `type` before then, and a union key only has its branches.
*
* A numeric bound cannot apply to a property name, so `minimum` and its siblings are dropped rather
* than carried over: keeping them beside `type: "string"` reproduces the match-nothing schema this
* exists to fix. A key that carries one therefore emits wider than the record parses — `z.record(z.number().min(5), V)`
* accepts `"3"` — which is the deliberate trade, since throwing on it would reject an ordinary schema
* outright. */
function stringifyKeyNames(bySchema, json, visited) {
	if (json.$ref) {
		if (visited.has(json)) return json;
		visited.add(json);
		const def = bySchema.get(json)?.def;
		if (!def) return json;
		const inlined = stringifyKeyNames(bySchema, def, visited);
		return inlined === def ? json : inlined;
	}
	for (const keyword of ["anyOf", "oneOf"]) {
		const branches = json[keyword];
		if (!Array.isArray(branches)) continue;
		const mapped = branches.map((branch) => stringifyKeyNames(bySchema, branch, visited));
		if (mapped.some((branch, i) => branch !== branches[i])) json = {
			...json,
			[keyword]: mapped
		};
	}
	const types = Array.isArray(json.type) ? json.type : [json.type];
	const numericType = !types.includes("string") && types.some((t) => t === "number" || t === "integer");
	const values = json.enum ?? (json.const !== void 0 ? [json.const] : void 0);
	if (!numericType && !values?.some((v) => typeof v === "number")) return json;
	const { minimum, maximum, exclusiveMinimum, exclusiveMaximum, multipleOf, format, id, ...rest } = json;
	if (rest.enum) rest.enum = rest.enum.map((v) => typeof v === "number" ? String(v) : v);
	else if (typeof rest.const === "number") rest.const = String(rest.const);
	if (!numericType) return rest;
	rest.type = "string";
	if (!values) rest.pattern = (types.includes("number") ? number$1 : integer).source;
	return rest;
}
/** Every record of one conversion, so the carriers are found in a single pass rather than once per record. */
const pendingRecords = /* @__PURE__ */ new WeakMap();
function rewriteKeyNames(ctx) {
	const bySchema = /* @__PURE__ */ new Map();
	for (const entry of ctx.seen.values()) if (entry.def && !bySchema.has(entry.schema)) bySchema.set(entry.schema, entry);
	const rewrites = /* @__PURE__ */ new Map();
	for (const record of pendingRecords.get(ctx) ?? []) {
		const seen = ctx.seen.get(record);
		const names = (seen?.def ?? seen?.schema)?.propertyNames;
		if (!names || names === true || rewrites.has(names)) continue;
		const rewritten = stringifyKeyNames(bySchema, names, /* @__PURE__ */ new Set());
		if (rewritten !== names) rewrites.set(names, rewritten);
	}
	if (!rewrites.size) return;
	for (const entry of ctx.seen.values()) for (const carrier of [entry.schema, entry.def]) {
		const rewritten = carrier && rewrites.get(carrier.propertyNames);
		if (rewritten) carrier.propertyNames = rewritten;
	}
}
const recordProcessor = (schema, ctx, _json, params) => {
	const json = _json;
	const def = schema._zod.def;
	json.type = "object";
	const keyType = def.keyType;
	const patterns = aggregateChecks(keyType).patterns;
	if (def.mode === "loose" && patterns && patterns.size > 0) {
		const valueSchema = processSchema(def.valueType, ctx, {
			...params,
			path: [
				...params.path,
				"patternProperties",
				"*"
			]
		});
		json.patternProperties = {};
		for (const pattern of patterns) assignProp(json.patternProperties, exactPattern(pattern).source, valueSchema);
	} else {
		if (ctx.target === "draft-07" || ctx.target === "draft-2020-12") {
			json.propertyNames = processSchema(def.keyType, ctx, {
				...params,
				path: [...params.path, "propertyNames"]
			});
			let pending = pendingRecords.get(ctx);
			if (!pending) {
				pending = [];
				pendingRecords.set(ctx, pending);
				ctx.deferred.push(() => rewriteKeyNames(ctx));
			}
			pending.push(schema);
		}
		json.additionalProperties = processSchema(def.valueType, ctx, {
			...params,
			path: [...params.path, "additionalProperties"]
		});
	}
	const keyValues = keyType._zod.values;
	const omittableOnInput = ctx.io === "input" && inputOptin(def.valueType) !== void 0;
	if (keyValues && !def.partial && !omittableOnInput) {
		const validKeyValues = [...keyValues].filter((v) => typeof v === "string" || typeof v === "number");
		if (validKeyValues.length > 0) json.required = validKeyValues.map(String);
	}
};
const nullableProcessor = (schema, ctx, json, params) => {
	const def = schema._zod.def;
	const inner = processSchema(def.innerType, ctx, params);
	const seen = ctx.seen.get(schema);
	if (ctx.target === "openapi-3.0") {
		seen.ref = def.innerType;
		json.nullable = true;
	} else json.anyOf = [inner, { type: "null" }];
};
const nonoptionalProcessor = (schema, ctx, _json, params) => {
	const def = schema._zod.def;
	processSchema(def.innerType, ctx, params);
	const seen = ctx.seen.get(schema);
	seen.ref = def.innerType;
};
/** Round-trips a default value through JSON so the emitted schema is guaranteed to be valid JSON.
* A BigInt has no reliable encoding, so it goes through `unrepresentable` like any other
* unrepresentable value. Returns a sentinel when the caller must not write a default of its own. */
const UNREPRESENTABLE_DEFAULT = Symbol();
function serializeDefaultValue(value, schema, ctx, json, params) {
	let unrepresentable = false;
	const serialized = JSON.stringify(value, (_, val) => {
		if (typeof val !== "bigint") return val;
		unrepresentable = true;
		return null;
	});
	if (!unrepresentable) return JSON.parse(serialized);
	handleUnrepresentable(schema, ctx, json, params, "BigInt defaults cannot be represented in JSON Schema");
	return UNREPRESENTABLE_DEFAULT;
}
const defaultProcessor = (schema, ctx, json, params) => {
	const def = schema._zod.def;
	processSchema(def.innerType, ctx, params);
	const seen = ctx.seen.get(schema);
	seen.ref = def.innerType;
	const value = serializeDefaultValue(def.defaultValue, schema, ctx, json, params);
	if (value !== UNREPRESENTABLE_DEFAULT) json.default = value;
};
const prefaultProcessor = (schema, ctx, json, params) => {
	const def = schema._zod.def;
	processSchema(def.innerType, ctx, params);
	const seen = ctx.seen.get(schema);
	seen.ref = def.innerType;
	if (ctx.io !== "input") return;
	const value = serializeDefaultValue(def.defaultValue, schema, ctx, json, params);
	if (value !== UNREPRESENTABLE_DEFAULT) json._prefault = value;
};
const catchProcessor = (schema, ctx, json, params) => {
	const def = schema._zod.def;
	processSchema(def.innerType, ctx, params);
	const seen = ctx.seen.get(schema);
	seen.ref = def.innerType;
	let catchValue;
	try {
		catchValue = def.catchValue(void 0);
	} catch {
		handleUnrepresentable(schema, ctx, json, params, "Dynamic catch values are not supported in JSON Schema");
		return;
	}
	json.default = catchValue;
};
const pipeProcessor = (schema, ctx, _json, params) => {
	const def = schema._zod.def;
	const inIsTransform = def.in._zod.traits.has("$ZodTransform");
	const innerType = ctx.io === "input" ? inIsTransform ? def.out : def.in : def.out;
	processSchema(innerType, ctx, params);
	const seen = ctx.seen.get(schema);
	seen.ref = innerType;
};
const readonlyProcessor = (schema, ctx, json, params) => {
	const def = schema._zod.def;
	processSchema(def.innerType, ctx, params);
	const seen = ctx.seen.get(schema);
	seen.ref = def.innerType;
	json.readOnly = true;
};
const optionalProcessor = (schema, ctx, _json, params) => {
	const def = schema._zod.def;
	processSchema(def.innerType, ctx, params);
	const seen = ctx.seen.get(schema);
	seen.ref = def.innerType;
};
const lazyProcessor = (schema, ctx, _json, params) => {
	const innerType = schema._zod.innerType;
	processSchema(innerType, ctx, params);
	const seen = ctx.seen.get(schema);
	seen.ref = innerType;
};
// node_modules/zod/v4/classic/errors.js
const _installedErrorProtos = /* @__PURE__ */ new WeakSet([Object.prototype, Error.prototype]);
function _lazyMethod(proto, key, make) {
	Object.defineProperty(proto, key, {
		configurable: true,
		enumerable: false,
		get() {
			const value = make(this);
			Object.defineProperty(this, key, {
				value,
				configurable: true,
				writable: true
			});
			return value;
		},
		set(value) {
			Object.defineProperty(this, key, {
				value,
				configurable: true,
				writable: true
			});
		}
	});
}
const initializer = (inst, issues) => {
	$ZodError.init(inst, issues);
	inst.name = "ZodError";
	const proto = Object.getPrototypeOf(inst);
	if (_installedErrorProtos.has(proto)) return;
	_installedErrorProtos.add(proto);
	_lazyMethod(proto, "format", (self) => (mapper) => formatError(self, mapper));
	_lazyMethod(proto, "flatten", (self) => (mapper) => flattenError(self, mapper));
	_lazyMethod(proto, "addIssue", (self) => (issue) => {
		self.issues.push(issue);
		self.message = JSON.stringify(self.issues, jsonStringifyReplacer, 2);
	});
	_lazyMethod(proto, "addIssues", (self) => (issues) => {
		self.issues.push(...issues);
		self.message = JSON.stringify(self.issues, jsonStringifyReplacer, 2);
	});
	Object.defineProperty(proto, "isEmpty", {
		configurable: true,
		enumerable: false,
		get() {
			return this.issues.length === 0;
		}
	});
};
const ZodRealError = /*@__PURE__*/ $constructor("ZodError", initializer, void 0, { Parent: Error });
// node_modules/zod/v4/classic/parse.js
const parse = /* @__PURE__ */ _parse(ZodRealError);
const parseAsync = /* @__PURE__ */ _parseAsync(ZodRealError);
const safeParse = /* @__PURE__ */ _safeParse(ZodRealError);
const safeParseAsync = /* @__PURE__ */ _safeParseAsync(ZodRealError);
const encode = /* @__PURE__ */ _encode(ZodRealError);
const decode = /* @__PURE__ */ _decode(ZodRealError);
const encodeAsync = /* @__PURE__ */ _encodeAsync(ZodRealError);
const decodeAsync = /* @__PURE__ */ _decodeAsync(ZodRealError);
const safeEncode = /* @__PURE__ */ _safeEncode(ZodRealError);
const safeDecode = /* @__PURE__ */ _safeDecode(ZodRealError);
const safeEncodeAsync = /* @__PURE__ */ _safeEncodeAsync(ZodRealError);
const safeDecodeAsync = /* @__PURE__ */ _safeDecodeAsync(ZodRealError);
// node_modules/zod/v4/classic/schemas.js
function _ensureDefaultLocale() {
	if (!globalConfig.localeError) config(en_default());
}
function _ensureDefaultMemoizer() {
	if (!globalConfig.memoizer) config({ memoizer: memoizer() });
}
const ZodType = /*@__PURE__*/ $constructor("ZodType", (inst, def) => {
	_ensureDefaultLocale();
	$ZodType.init(inst, def);
	inst.def = def;
	inst.type = def.type;
	return inst;
}, {
	check(...chks) {
		const def = this.def;
		return this.clone(mergeDefs(def, { checks: [...def.checks ?? [], ...chks.map((ch) => typeof ch === "function" ? { _zod: {
			check: ch,
			def: { check: "custom" },
			onattach: []
		} } : ch)] }), { parent: true });
	},
	with(...chks) {
		return this.check(...chks);
	},
	clone(def, params) {
		return clone(this, def, params);
	},
	brand() {
		return this;
	},
	register(reg, meta) {
		reg.add(this, meta);
		return this;
	},
	refine(check, params) {
		return this.check(refine(check, params));
	},
	superRefine(refinement, params) {
		return this.check(superRefine(refinement, params));
	},
	overwrite(fn) {
		return this.check(/* @__PURE__ */ _overwrite(fn));
	},
	optional() {
		return optional(this);
	},
	exactOptional() {
		return exactOptional(this);
	},
	nullable() {
		return nullable(this);
	},
	nullish() {
		return optional(nullable(this));
	},
	nonoptional(params) {
		return nonoptional(this, params);
	},
	array() {
		return array(this);
	},
	or(arg) {
		return union([this, arg]);
	},
	and(arg) {
		return intersection(this, arg);
	},
	transform(tx) {
		return pipe(this, transform(tx));
	},
	default(d) {
		return _default(this, d);
	},
	prefault(d) {
		return prefault(this, d);
	},
	catch(params) {
		return _catch(this, params);
	},
	pipe(target) {
		return pipe(this, target);
	},
	readonly() {
		return readonly(this);
	},
	describe(description) {
		const cl = this.clone();
		globalRegistry.add(cl, { description });
		return cl;
	},
	meta(...args) {
		if (args.length === 0) return globalRegistry.get(this);
		const cl = this.clone();
		globalRegistry.add(cl, args[0]);
		return cl;
	},
	isOptional() {
		return this.safeParse(void 0).success;
	},
	isNullable() {
		return this.safeParse(null).success;
	},
	apply(fn, ...args) {
		return args.length === 0 ? fn(this) : fn(this, ...args);
	},
	get "~standard"() {
		return hide(this, "~standard", {
			...standardProps(this),
			jsonSchema: {
				input: createStandardJSONSchemaMethod(this, "input"),
				output: createStandardJSONSchemaMethod(this, "output")
			}
		});
	},
	set "~standard"(value) {
		own(this, "~standard", value);
	},
	parse: function _parse(data, params) {
		return parse(this, data, params, { callee: _parse });
	},
	parseAsync: async function _parseAsync(data, params) {
		return await parseAsync(this, data, params, { callee: _parseAsync });
	},
	safeParse(data, params) {
		return safeParse(this, data, params);
	},
	async safeParseAsync(data, params) {
		return safeParseAsync(this, data, params);
	},
	get spa() {
		return this?.safeParseAsync;
	},
	set spa(value) {
		own(this, "spa", value);
	},
	validate(data, params) {
		return validate(this, data, params);
	},
	validateAsync(data, params) {
		return validateAsync$1(this, data, params);
	},
	encode: function _encode(data, params) {
		return encode(this, data, params, { callee: _encode });
	},
	decode: function _decode(data, params) {
		return decode(this, data, params, { callee: _decode });
	},
	encodeAsync: async function _encodeAsync(data, params) {
		return await encodeAsync(this, data, params, { callee: _encodeAsync });
	},
	decodeAsync: async function _decodeAsync(data, params) {
		return await decodeAsync(this, data, params, { callee: _decodeAsync });
	},
	safeEncode(data, params) {
		return safeEncode(this, data, params);
	},
	safeDecode(data, params) {
		return safeDecode(this, data, params);
	},
	async safeEncodeAsync(data, params) {
		return safeEncodeAsync(this, data, params);
	},
	async safeDecodeAsync(data, params) {
		return safeDecodeAsync(this, data, params);
	},
	toJSONSchema(params) {
		return createToJSONSchemaMethod(this, {})(params);
	},
	get description() {
		return globalRegistry.get(this)?.description;
	},
	get _def() {
		return this._zod.def;
	}
});
/** @internal */
const _ZodString = /*@__PURE__*/ $constructor("_ZodString", (inst, def) => {
	$ZodString.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => stringProcessor(inst, ctx, json, params);
}, /*@__PURE__*/ derived({
	format: (inst) => aggregateChecks(inst).format ?? null,
	minLength: (inst) => aggregateChecks(inst).minimum ?? null,
	maxLength: (inst) => aggregateChecks(inst).maximum ?? null
}, {
	regex(...args) {
		return this.check(/* @__PURE__ */ _regex(...args));
	},
	includes(...args) {
		return this.check(/* @__PURE__ */ _includes(...args));
	},
	startsWith(...args) {
		return this.check(/* @__PURE__ */ _startsWith(...args));
	},
	endsWith(...args) {
		return this.check(/* @__PURE__ */ _endsWith(...args));
	},
	min(...args) {
		return this.check(/* @__PURE__ */ _minLength(...args));
	},
	max(...args) {
		return this.check(/* @__PURE__ */ _maxLength(...args));
	},
	length(...args) {
		return this.check(/* @__PURE__ */ _length(...args));
	},
	nonempty(...args) {
		return this.check(/* @__PURE__ */ _minLength(1, ...args));
	},
	lowercase(params) {
		return this.check(/* @__PURE__ */ _lowercase(params));
	},
	uppercase(params) {
		return this.check(/* @__PURE__ */ _uppercase(params));
	},
	trim() {
		return this.check(/* @__PURE__ */ _trim());
	},
	normalize(...args) {
		return this.check(/* @__PURE__ */ _normalize(...args));
	},
	toLowerCase() {
		return this.check(/* @__PURE__ */ _toLowerCase());
	},
	toUpperCase() {
		return this.check(/* @__PURE__ */ _toUpperCase());
	},
	slugify() {
		return this.check(/* @__PURE__ */ _slugify());
	}
}));
const ZodString = /*@__PURE__*/ $constructor("ZodString", (inst, def) => {
	$ZodString.init(inst, def);
	_ZodString.init(inst, def);
}, {
	email(params) {
		return this.check(/* @__PURE__ */ _email(ZodEmail, params));
	},
	url(params) {
		return this.check(/* @__PURE__ */ _url(ZodURL, params));
	},
	jwt(params) {
		return this.check(/* @__PURE__ */ _jwt(ZodJWT, params));
	},
	emoji(params) {
		return this.check(/* @__PURE__ */ _emoji(ZodEmoji, params));
	},
	guid(params) {
		return this.check(/* @__PURE__ */ _guid(ZodGUID, params));
	},
	uuid(params) {
		return this.check(/* @__PURE__ */ _uuid(ZodUUID, params));
	},
	uuidv4(params) {
		return this.check(/* @__PURE__ */ _uuidv4(ZodUUID, params));
	},
	uuidv6(params) {
		return this.check(/* @__PURE__ */ _uuidv6(ZodUUID, params));
	},
	uuidv7(params) {
		return this.check(/* @__PURE__ */ _uuidv7(ZodUUID, params));
	},
	nanoid(params) {
		return this.check(/* @__PURE__ */ _nanoid(ZodNanoID, params));
	},
	cuid(params) {
		return this.check(/* @__PURE__ */ _cuid(ZodCUID, params));
	},
	cuid2(params) {
		return this.check(/* @__PURE__ */ _cuid2(ZodCUID2, params));
	},
	ulid(params) {
		return this.check(/* @__PURE__ */ _ulid(ZodULID, params));
	},
	base64(params) {
		return this.check(/* @__PURE__ */ _base64(ZodBase64, params));
	},
	base64url(params) {
		return this.check(/* @__PURE__ */ _base64url(ZodBase64URL, params));
	},
	xid(params) {
		return this.check(/* @__PURE__ */ _xid(ZodXID, params));
	},
	ksuid(params) {
		return this.check(/* @__PURE__ */ _ksuid(ZodKSUID, params));
	},
	ipv4(params) {
		return this.check(/* @__PURE__ */ _ipv4(ZodIPv4, params));
	},
	ipv6(params) {
		return this.check(/* @__PURE__ */ _ipv6(ZodIPv6, params));
	},
	cidrv4(params) {
		return this.check(/* @__PURE__ */ _cidrv4(ZodCIDRv4, params));
	},
	cidrv6(params) {
		return this.check(/* @__PURE__ */ _cidrv6(ZodCIDRv6, params));
	},
	e164(params) {
		return this.check(/* @__PURE__ */ _e164(ZodE164, params));
	},
	datetime(params) {
		return this.check(/* @__PURE__ */ _isoDateTime(ZodISODateTime, params));
	},
	date(params) {
		return this.check(/* @__PURE__ */ _isoDate(ZodISODate, params));
	},
	time(params) {
		return this.check(/* @__PURE__ */ _isoTime(ZodISOTime, params));
	},
	duration(params) {
		return this.check(/* @__PURE__ */ _isoDuration(ZodISODuration, params));
	}
});
function string(params) {
	return /* @__PURE__ */ _string(ZodString, params);
}
const ZodStringFormat = /*@__PURE__*/ $constructor("ZodStringFormat", (inst, def) => {
	$ZodStringFormat.init(inst, def);
	_ZodString.init(inst, def);
});
const ZodISODateTime = /*@__PURE__*/ $constructor("ZodISODateTime", (inst, def) => {
	$ZodISODateTime.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodISODate = /*@__PURE__*/ $constructor("ZodISODate", (inst, def) => {
	$ZodISODate.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodISOTime = /*@__PURE__*/ $constructor("ZodISOTime", (inst, def) => {
	$ZodISOTime.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodISODuration = /*@__PURE__*/ $constructor("ZodISODuration", (inst, def) => {
	$ZodISODuration.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodEmail = /*@__PURE__*/ $constructor("ZodEmail", (inst, def) => {
	$ZodEmail.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodGUID = /*@__PURE__*/ $constructor("ZodGUID", (inst, def) => {
	$ZodGUID.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodUUID = /*@__PURE__*/ $constructor("ZodUUID", (inst, def) => {
	$ZodUUID.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodURL = /*@__PURE__*/ $constructor("ZodURL", (inst, def) => {
	$ZodURL.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodEmoji = /*@__PURE__*/ $constructor("ZodEmoji", (inst, def) => {
	$ZodEmoji.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodNanoID = /*@__PURE__*/ $constructor("ZodNanoID", (inst, def) => {
	$ZodNanoID.init(inst, def);
	ZodStringFormat.init(inst, def);
});
/**
* @deprecated CUID v1 is deprecated by its authors due to information leakage
* (timestamps embedded in the id). Use {@link ZodCUID2} instead.
* See https://github.com/paralleldrive/cuid.
*/
const ZodCUID = /*@__PURE__*/ $constructor("ZodCUID", (inst, def) => {
	$ZodCUID.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodCUID2 = /*@__PURE__*/ $constructor("ZodCUID2", (inst, def) => {
	$ZodCUID2.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodULID = /*@__PURE__*/ $constructor("ZodULID", (inst, def) => {
	$ZodULID.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodXID = /*@__PURE__*/ $constructor("ZodXID", (inst, def) => {
	$ZodXID.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodKSUID = /*@__PURE__*/ $constructor("ZodKSUID", (inst, def) => {
	$ZodKSUID.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodIPv4 = /*@__PURE__*/ $constructor("ZodIPv4", (inst, def) => {
	$ZodIPv4.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodIPv6 = /*@__PURE__*/ $constructor("ZodIPv6", (inst, def) => {
	$ZodIPv6.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodCIDRv4 = /*@__PURE__*/ $constructor("ZodCIDRv4", (inst, def) => {
	$ZodCIDRv4.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodCIDRv6 = /*@__PURE__*/ $constructor("ZodCIDRv6", (inst, def) => {
	$ZodCIDRv6.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodBase64 = /*@__PURE__*/ $constructor("ZodBase64", (inst, def) => {
	$ZodBase64.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodBase64URL = /*@__PURE__*/ $constructor("ZodBase64URL", (inst, def) => {
	$ZodBase64URL.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodE164 = /*@__PURE__*/ $constructor("ZodE164", (inst, def) => {
	$ZodE164.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodJWT = /*@__PURE__*/ $constructor("ZodJWT", (inst, def) => {
	$ZodJWT.init(inst, def);
	ZodStringFormat.init(inst, def);
});
const ZodNumber = /*@__PURE__*/ $constructor("ZodNumber", (inst, def) => {
	$ZodNumber.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => numberProcessor(inst, ctx, json, params);
	inst.isFinite = true;
}, /*@__PURE__*/ derived({
	minValue: (inst) => {
		const { minimum, exclusiveMinimum } = aggregateChecks(inst);
		return Math.max(minimum ?? Number.NEGATIVE_INFINITY, exclusiveMinimum ?? Number.NEGATIVE_INFINITY);
	},
	maxValue: (inst) => {
		const { maximum, exclusiveMaximum } = aggregateChecks(inst);
		return Math.min(maximum ?? Number.POSITIVE_INFINITY, exclusiveMaximum ?? Number.POSITIVE_INFINITY);
	},
	isInt: (inst) => {
		const { isInt, multipleOf } = aggregateChecks(inst);
		return !!isInt || !!multipleOf?.some(Number.isSafeInteger);
	},
	format: (inst) => aggregateChecks(inst).format ?? null
}, {
	gt(value, params) {
		return this.check(/* @__PURE__ */ _gt(value, params));
	},
	gte(value, params) {
		return this.check(/* @__PURE__ */ _gte(value, params));
	},
	min(value, params) {
		return this.check(/* @__PURE__ */ _gte(value, params));
	},
	lt(value, params) {
		return this.check(/* @__PURE__ */ _lt(value, params));
	},
	lte(value, params) {
		return this.check(/* @__PURE__ */ _lte(value, params));
	},
	max(value, params) {
		return this.check(/* @__PURE__ */ _lte(value, params));
	},
	int(params) {
		return this.check(int(params));
	},
	safe(params) {
		return this.check(int(params));
	},
	positive(params) {
		return this.check(/* @__PURE__ */ _gt(0, params));
	},
	nonnegative(params) {
		return this.check(/* @__PURE__ */ _gte(0, params));
	},
	negative(params) {
		return this.check(/* @__PURE__ */ _lt(0, params));
	},
	nonpositive(params) {
		return this.check(/* @__PURE__ */ _lte(0, params));
	},
	multipleOf(value, params) {
		return this.check(/* @__PURE__ */ _multipleOf(value, params));
	},
	step(value, params) {
		return this.check(/* @__PURE__ */ _multipleOf(value, params));
	},
	finite() {
		return this;
	}
}));
function number(params) {
	return /* @__PURE__ */ _number(ZodNumber, params);
}
const ZodNumberFormat = /*@__PURE__*/ $constructor("ZodNumberFormat", (inst, def) => {
	$ZodNumberFormat.init(inst, def);
	ZodNumber.init(inst, def);
});
function int(params) {
	return /* @__PURE__ */ _int(ZodNumberFormat, params);
}
const ZodBoolean = /*@__PURE__*/ $constructor("ZodBoolean", (inst, def) => {
	$ZodBoolean.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => booleanProcessor(inst, ctx, json, params);
});
function boolean(params) {
	return /* @__PURE__ */ _boolean(ZodBoolean, params);
}
const ZodUnknown = /*@__PURE__*/ $constructor("ZodUnknown", (inst, def) => {
	$ZodUnknown.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => void 0;
});
function unknown() {
	return /* @__PURE__ */ _unknown(ZodUnknown);
}
const ZodNever = /*@__PURE__*/ $constructor("ZodNever", (inst, def) => {
	$ZodNever.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => neverProcessor(inst, ctx, json, params);
});
function never(params) {
	return /* @__PURE__ */ _never(ZodNever, params);
}
const ZodArray = /*@__PURE__*/ $constructor("ZodArray", (inst, def) => {
	_ensureDefaultMemoizer();
	$ZodArray.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => arrayProcessor(inst, ctx, json, params);
	inst.element = def.element;
}, {
	min(n, params) {
		return this.check(/* @__PURE__ */ _minLength(n, params));
	},
	nonempty(params) {
		return this.check(/* @__PURE__ */ _minLength(1, params));
	},
	max(n, params) {
		return this.check(/* @__PURE__ */ _maxLength(n, params));
	},
	length(n, params) {
		return this.check(/* @__PURE__ */ _length(n, params));
	},
	unwrap() {
		return this.element;
	}
});
function array(element, params) {
	return /* @__PURE__ */ _array(ZodArray, element, params);
}
const ZodObject = /*@__PURE__*/ $constructor("ZodObject", (inst, def) => {
	_ensureDefaultMemoizer();
	$ZodObjectJIT.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => objectProcessor(inst, ctx, json, params);
	installLazyProp(inst, "shape", (self) => self._zod.def.shape, false);
}, {
	keyof() {
		return _enum(Object.keys(this._zod.def.shape));
	},
	catchall(catchall) {
		return this.clone(mergeDefs(this._zod.def, { catchall }));
	},
	passthrough() {
		return this.clone(mergeDefs(this._zod.def, { catchall: unknown() }));
	},
	loose() {
		return this.clone(mergeDefs(this._zod.def, { catchall: unknown() }));
	},
	strict() {
		return this.clone(mergeDefs(this._zod.def, { catchall: never() }));
	},
	strip() {
		return this.clone(mergeDefs(this._zod.def, { catchall: void 0 }));
	},
	extend(incoming) {
		return extend(this, incoming);
	},
	safeExtend(incoming) {
		return safeExtend(this, incoming);
	},
	merge(other) {
		return merge(this, other);
	},
	pick(mask) {
		return pick(this, mask);
	},
	omit(mask) {
		return omit(this, mask);
	},
	partial(...args) {
		return partial(ZodOptional, this, args[0]);
	},
	exactPartial(...args) {
		return partial(ZodExactOptional, this, args[0], "exactPartial");
	},
	required(...args) {
		return required(ZodNonOptional, this, args[0]);
	}
});
function object(shape, params) {
	const def = {
		type: "object",
		shape: shape ?? {},
		...normalizeParams(params)
	};
	return new ZodObject(def);
}
const ZodUnion = /*@__PURE__*/ $constructor("ZodUnion", (inst, def) => {
	$ZodUnion.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => unionProcessor(inst, ctx, json, params);
	inst.options = def.options;
});
function union(options, params) {
	return new ZodUnion({
		type: "union",
		options,
		...normalizeParams(params)
	});
}
const ZodIntersection = /*@__PURE__*/ $constructor("ZodIntersection", (inst, def) => {
	$ZodIntersection.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => intersectionProcessor(inst, ctx, json, params);
});
function intersection(left, right) {
	return new ZodIntersection({
		type: "intersection",
		left,
		right
	});
}
const ZodRecord = /*@__PURE__*/ $constructor("ZodRecord", (inst, def) => {
	_ensureDefaultMemoizer();
	$ZodRecord.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => recordProcessor(inst, ctx, json, params);
	inst.keyType = def.keyType;
	inst.valueType = def.valueType;
});
function record(keyType, valueType, params) {
	if (!valueType || !valueType._zod) return new ZodRecord({
		type: "record",
		keyType: string(),
		valueType: keyType,
		...normalizeParams(valueType)
	});
	return new ZodRecord({
		type: "record",
		keyType,
		valueType,
		...normalizeParams(params)
	});
}
const ZodEnum = /*@__PURE__*/ $constructor("ZodEnum", (inst, def) => {
	$ZodEnum.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => enumProcessor(inst, ctx, json, params);
	inst.enum = def.entries;
	inst.options = [...inst._zod.values];
	const keys = new Set(Object.keys(def.entries));
	inst.extract = (values, params) => {
		const newEntries = {};
		for (const value of values) if (keys.has(value)) newEntries[value] = def.entries[value];
		else throw new Error(`Key ${value} not found in enum`);
		return new ZodEnum({
			...def,
			checks: [],
			...normalizeParams(params),
			entries: newEntries
		});
	};
	inst.exclude = (values, params) => {
		const newEntries = { ...def.entries };
		for (const value of values) if (keys.has(value)) delete newEntries[value];
		else throw new Error(`Key ${value} not found in enum`);
		return new ZodEnum({
			...def,
			checks: [],
			...normalizeParams(params),
			entries: newEntries
		});
	};
});
function _enum(values, params) {
	const entries = Array.isArray(values) ? Object.fromEntries(values.map((v) => [v, v])) : values;
	return new ZodEnum({
		type: "enum",
		entries,
		...normalizeParams(params)
	});
}
const ZodLiteral = /*@__PURE__*/ $constructor("ZodLiteral", (inst, def) => {
	$ZodLiteral.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => literalProcessor(inst, ctx, json, params);
	inst.values = new Set(def.values);
	Object.defineProperty(inst, "value", { get() {
		if (def.values.length > 1) throw new Error("This schema contains multiple valid literal values. Use `.values` instead.");
		return def.values[0];
	} });
});
function literal(value, params) {
	return new ZodLiteral({
		type: "literal",
		values: Array.isArray(value) ? value : [value],
		...normalizeParams(params)
	});
}
const ZodTransform = /*@__PURE__*/ $constructor("ZodTransform", (inst, def) => {
	_ensureDefaultMemoizer();
	$ZodTransform.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => transformProcessor(inst, ctx, json, params);
	inst._zod.parse = (payload, _ctx) => {
		if (_ctx.direction === "backward") throw new $ZodEncodeError(inst.constructor.name);
		payload.addIssue = (issue$1) => {
			if (typeof issue$1 === "string") payload.issues.push(issue(issue$1, payload.value, def));
			else {
				const _issue = issue$1;
				if (_issue.fatal) _issue.continue = false;
				_issue.code ?? (_issue.code = "custom");
				if (!("input" in _issue)) _issue.input = payload.value;
				_issue.inst ?? (_issue.inst = inst);
				payload.issues.push(issue(_issue));
			}
		};
		const output = def.transform(payload.value, payload);
		if (output instanceof Promise) return output.then((output) => {
			payload.value = output;
			return payload;
		});
		payload.value = output;
		return payload;
	};
});
function transform(fn) {
	return new ZodTransform({
		type: "transform",
		transform: fn
	});
}
const ZodOptional = /*@__PURE__*/ $constructor("ZodOptional", (inst, def) => {
	$ZodOptional.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => optionalProcessor(inst, ctx, json, params);
	inst.unwrap = () => inst._zod.def.innerType;
});
function optional(innerType) {
	return new ZodOptional({
		type: "optional",
		innerType
	});
}
const ZodExactOptional = /*@__PURE__*/ $constructor("ZodExactOptional", (inst, def) => {
	$ZodExactOptional.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => optionalProcessor(inst, ctx, json, params);
	inst.unwrap = () => inst._zod.def.innerType;
});
function exactOptional(innerType) {
	return new ZodExactOptional({
		type: "optional",
		innerType
	});
}
const ZodNullable = /*@__PURE__*/ $constructor("ZodNullable", (inst, def) => {
	$ZodNullable.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => nullableProcessor(inst, ctx, json, params);
	inst.unwrap = () => inst._zod.def.innerType;
});
function nullable(innerType) {
	return new ZodNullable({
		type: "nullable",
		innerType
	});
}
const ZodDefault = /*@__PURE__*/ $constructor("ZodDefault", (inst, def) => {
	$ZodDefault.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => defaultProcessor(inst, ctx, json, params);
	inst.unwrap = () => inst._zod.def.innerType;
	inst.removeDefault = inst.unwrap;
});
function _default(innerType, defaultValue) {
	return new ZodDefault({
		type: "default",
		innerType,
		get defaultValue() {
			return typeof defaultValue === "function" ? defaultValue() : shallowClone(defaultValue);
		}
	});
}
const ZodPrefault = /*@__PURE__*/ $constructor("ZodPrefault", (inst, def) => {
	$ZodPrefault.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => prefaultProcessor(inst, ctx, json, params);
	inst.unwrap = () => inst._zod.def.innerType;
});
function prefault(innerType, defaultValue) {
	return new ZodPrefault({
		type: "prefault",
		innerType,
		get defaultValue() {
			return typeof defaultValue === "function" ? defaultValue() : shallowClone(defaultValue);
		}
	});
}
const ZodNonOptional = /*@__PURE__*/ $constructor("ZodNonOptional", (inst, def) => {
	$ZodNonOptional.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => nonoptionalProcessor(inst, ctx, json, params);
	inst.unwrap = () => inst._zod.def.innerType;
});
function nonoptional(innerType, params) {
	return new ZodNonOptional({
		type: "nonoptional",
		innerType,
		...normalizeParams(params)
	});
}
const ZodCatch = /*@__PURE__*/ $constructor("ZodCatch", (inst, def) => {
	$ZodCatch.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => catchProcessor(inst, ctx, json, params);
	inst.unwrap = () => inst._zod.def.innerType;
	inst.removeCatch = inst.unwrap;
});
function _catch(innerType, catchValue) {
	return new ZodCatch({
		type: "catch",
		innerType,
		catchValue: typeof catchValue === "function" ? catchValue : constantCatch(catchValue)
	});
}
const ZodPipe = /*@__PURE__*/ $constructor("ZodPipe", (inst, def) => {
	$ZodPipe.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => pipeProcessor(inst, ctx, json, params);
	inst.in = def.in;
	inst.out = def.out;
});
function pipe(in_, out) {
	return new ZodPipe({
		type: "pipe",
		in: in_,
		out
	});
}
const ZodReadonly = /*@__PURE__*/ $constructor("ZodReadonly", (inst, def) => {
	$ZodReadonly.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => readonlyProcessor(inst, ctx, json, params);
	inst.unwrap = () => inst._zod.def.innerType;
});
function readonly(innerType) {
	return new ZodReadonly({
		type: "readonly",
		innerType
	});
}
const ZodLazy = /*@__PURE__*/ $constructor("ZodLazy", (inst, def) => {
	$ZodLazy.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => lazyProcessor(inst, ctx, json, params);
	inst.unwrap = () => inst._zod.def.getter();
});
function lazy(getter) {
	return new ZodLazy({
		type: "lazy",
		getter
	});
}
const ZodCustom = /*@__PURE__*/ $constructor("ZodCustom", (inst, def) => {
	$ZodCustom.init(inst, def);
	ZodType.init(inst, def);
	inst._zod.processJSONSchema = (ctx, json, params) => customProcessor(inst, ctx, json, params);
});
function refine(fn, _params = {}) {
	return /* @__PURE__ */ _refine(ZodCustom, fn, _params);
}
function superRefine(fn, params) {
	return /* @__PURE__ */ _superRefine(fn, params);
}
// lib/typert.remote-client.js
const JsonValueRemoteCodec$schema = union([
	literal(null),
	string(),
	number(),
	literal(false),
	literal(true),
	array(lazy(() => JsonValueRemoteCodec$schema)),
	record(string(), lazy(() => JsonValueRemoteCodec$schema))
]);
const JsonValueRemoteCodec$schema2 = union([
	literal(null),
	string(),
	number(),
	literal(false),
	literal(true),
	array(lazy(() => JsonValueRemoteCodec$schema2)),
	record(string(), lazy(() => JsonValueRemoteCodec$schema2))
]);
const JsonValueRemoteCodec$schema3 = union([
	literal(null),
	string(),
	number(),
	literal(false),
	literal(true),
	array(lazy(() => JsonValueRemoteCodec$schema3)),
	record(string(), lazy(() => JsonValueRemoteCodec$schema3))
]);
const clawock_dsh_clawockStudio_balance_parameter_0$schema = boolean();
const clawock_dsh_clawockStudio_balance_result$schema = object({
	"providers": array(object({
		"provider": string(),
		"label": string(),
		"result": object({
			"configured": boolean(),
			"snapshot": union([literal(null), object({
				"isAvailable": boolean(),
				"unit": string(),
				"currency": string(),
				"totalBalance": string(),
				"grantedBalance": string(),
				"toppedUpBalance": string(),
				"asOf": string(),
				"note": string(),
				"windows": array(object({
					"label": string(),
					"percent": union([number(), literal(null)]),
					"resetAt": string(),
					"durationMins": union([number(), literal(null)]),
					"resetAtMs": union([number(), literal(null)])
				}))
			})]),
			"status": union([
				literal("fresh"),
				literal("cached"),
				literal("stale"),
				literal("failed"),
				literal("no-key")
			]),
			"low": boolean(),
			"message": union([literal(null), string()]),
			"threshold": number(),
			"refreshMs": number()
		})
	})),
	"refreshMs": number()
});
const clawock_dsh_clawockStudio_queueAction_parameter_0$schema = string();
const clawock_dsh_clawockStudio_queueAction_parameter_1$schema = string();
const clawock_dsh_clawockStudio_queueAction_parameter_2$schema = string();
const clawock_dsh_clawockStudio_queueAction_result$schema = object({
	"ok": boolean(),
	"code": number(),
	"action": string(),
	"id": string(),
	"message": string(),
	"detail": string()
});
const clawock_dsh_clawockStudio_taskStats_parameter_0$schema = union([number(), literal(null)]);
const clawock_dsh_clawockStudio_taskStats_parameter_1$schema = union([string(), literal(null)]);
const clawock_dsh_clawockStudio_taskStats_parameter_2$schema = boolean();
const clawock_dsh_clawockStudio_taskStats_result$schema = object({
	"available": boolean(),
	"error": string(),
	"since": union([literal(null), string()]),
	"days": union([literal(null), number()]),
	"patrolIncluded": boolean(),
	"asOf": string(),
	"agents": array(object({
		"agent": string(),
		"tasks": number(),
		"live": number(),
		"states": array(object({
			"name": string(),
			"count": number()
		})),
		"outcomes": array(object({
			"name": string(),
			"count": number()
		})),
		"tokensTotal": number(),
		"tokensUnknown": number(),
		"costUsdEstimate": number(),
		"costUnpriced": number(),
		"costNoRun": number().optional(),
		"costFree": number()
	})),
	"daily": record(string(), record(string(), object({
		"tasks": number(),
		"tokens": number(),
		"unknown": number()
	}))).optional()
});
const clawock_dsh_clawockStudio_taskQueue_parameter_0$schema = boolean();
const clawock_dsh_clawockStudio_taskQueue_task$schema = object({
	"id": string(),
	"name": string(),
	"agent": string(),
	"model": string(),
	"state": string(),
	"waiting": string(),
	"slot": string(),
	"attempts": number(),
	"stalls": number().optional(),
	"outcome": string(),
	"startedAtMs": union([number(), literal(null)]),
	"updatedAtMs": union([number(), literal(null)]),
	"wakeAtMs": union([number(), literal(null)]),
	"patrol": boolean(),
	"summary": string(),
	"lastEvent": string(),
	"lastEventAtMs": union([number(), literal(null)]),
	"needs": string().optional(),
	"stage": string().optional(),
	"attention": string().optional(),
	"finishedAtMs": union([number(), literal(null)]).optional(),
	"question": boolean().optional(),
	"questionRecommend": number().optional(),
	"queuedAtMs": union([number(), literal(null)]).optional(),
	"waitMs": union([number(), literal(null)]).optional(),
	"position": union([number(), literal(null)]).optional(),
	"priority": number().optional(),
	"protected": boolean().optional(),
	"modelRequested": string().optional(),
	"modelUsed": string().optional(),
	"effortRequested": string().optional(),
	"effortUsed": string().optional(),
	"notify": array(string()).optional(),
	"notified": array(string()).optional(),
	"notifyFailed": array(string()).optional(),
	"notifyAtMs": union([number(), literal(null)]).optional(),
	"runnerApi": number().optional(),
	"session": string().optional(),
	"cancelling": boolean().optional(),
	"deadlineAtMs": union([number(), literal(null)]).optional(),
	"maxAttempts": union([number(), literal(null)]).optional(),
	"quotaResumes": union([number(), literal(null)]).optional(),
	"quotaResumesUsed": union([number(), literal(null)]).optional(),
	"tokensIn": union([number(), literal(null)]).optional(),
	"tokensCacheW": union([number(), literal(null)]).optional(),
	"tokensCacheR": union([number(), literal(null)]).optional(),
	"tokensOut": union([number(), literal(null)]).optional(),
	"tokensTotal": union([number(), literal(null)]).optional(),
	"costUsd": string().optional()
});
const clawock_dsh_clawockStudio_taskQueue_result$schema = object({
	"available": boolean(),
	"status": union([
		literal("fresh"),
		literal("cached"),
		literal("stale"),
		literal("failed")
	]),
	"message": union([literal(null), string()]),
	"asOf": string(),
	"refreshMs": number(),
	"maxRunning": number(),
	"slotLimits": array(object({
		"agent": string(),
		"max": number()
	})).optional(),
	"opencodePool": array(string()).optional(),
	"running": number(),
	"active": array(clawock_dsh_clawockStudio_taskQueue_task$schema),
	"recent": array(clawock_dsh_clawockStudio_taskQueue_task$schema),
	"pending": array(clawock_dsh_clawockStudio_taskQueue_task$schema).optional(),
	"pendingTotal": number().optional(),
	"patrol": object({
		"service": string(),
		"phase": union([
			literal("running"),
			literal("yielding"),
			literal("waiting"),
			literal("stopped"),
			literal("unknown")
		]),
		"round": string(),
		"detail": string(),
		"untilMs": union([number(), literal(null)]),
		"progress": object({
			"records": union([number(), literal(null)]),
			"lensInventory": boolean(),
			"areaInventory": boolean(),
			"firstAt": string(),
			"rejected": number(),
			"issuesAt": string(),
			"lenses": array(object({
				"name": string(),
				"rounds": union([number(), literal(null)]),
				"open": union([number(), literal(null)]),
				"last": union([literal(null), object({
					"endedAt": string(),
					"round": string(),
					"task": string().optional(),
					"axis": string(),
					"result": string(),
					"seconds": union([number(), literal(null)]),
					"agent": string().optional(),
					"model": string().optional()
				})])
			})),
			"areas": array(object({
				"name": string(),
				"open": union([number(), literal(null)])
			}))
		}).optional(),
		"rounds": array(object({
			"endedAt": string(),
			"round": string(),
			"task": string().optional(),
			"axis": string(),
			"result": string(),
			"seconds": union([number(), literal(null)]),
			"agent": string().optional(),
			"model": string().optional()
		}))
	}),
	"queues": array(object({
		"agent": string(),
		"held": boolean(),
		"holder": string(),
		"holderNote": string().optional(),
		"order": array(string()),
		"quotaUntilMs": union([number(), literal(null)]),
		"quotaBy": string()
	})).optional(),
	"ops": object({
		"available": boolean(),
		"version": string(),
		"repoVersion": string(),
		"api": number(),
		"runnerApi": number(),
		"fairWaitSec": number(),
		"error": string()
	}).optional(),
	"statsApi": boolean().optional(),
	"logDir": string().optional()
});
const clawock_dsh_clawockStudio_get_parameter_0$schema = string();
const clawock_dsh_clawockStudio_get_result$schema = object({
	"runId": string(),
	"request": union([
		literal(null),
		string(),
		number(),
		literal(false),
		literal(true),
		array(lazy(() => JsonValueRemoteCodec$schema2)),
		record(string(), lazy(() => JsonValueRemoteCodec$schema2))
	]),
	"decision": union([
		literal(null),
		string(),
		number(),
		literal(false),
		literal(true),
		array(lazy(() => JsonValueRemoteCodec$schema2)),
		record(string(), lazy(() => JsonValueRemoteCodec$schema2))
	]),
	"manifest": union([
		literal(null),
		string(),
		number(),
		literal(false),
		literal(true),
		array(lazy(() => JsonValueRemoteCodec$schema2)),
		record(string(), lazy(() => JsonValueRemoteCodec$schema2))
	])
});
const clawock_dsh_clawockStudio_ledger_result$schema = object({
	"entries": array(union([
		literal(null),
		string(),
		number(),
		literal(false),
		literal(true),
		array(lazy(() => JsonValueRemoteCodec$schema3)),
		record(string(), lazy(() => JsonValueRemoteCodec$schema3))
	])),
	"path": string(),
	"ledgerReadable": boolean().optional()
});
const clawock_dsh_clawockStudio_list_result$schema = object({ "runs": array(object({
	"runId": string(),
	"subject": union([literal(null), string()]),
	"decisionSubject": union([literal(null), string()]),
	"decisionAction": union([literal(null), string()]),
	"asOf": union([literal(null), string()]),
	"task": union([literal(null), string()]),
	"workflow": union([
		literal(null),
		string(),
		number(),
		literal(false),
		literal(true),
		array(lazy(() => JsonValueRemoteCodec$schema)),
		record(string(), lazy(() => JsonValueRemoteCodec$schema))
	]),
	"gates": union([
		literal(null),
		string(),
		number(),
		literal(false),
		literal(true),
		array(lazy(() => JsonValueRemoteCodec$schema)),
		record(string(), lazy(() => JsonValueRemoteCodec$schema))
	]),
	"documentCount": number(),
	"decisionPresent": boolean(),
	"receiptPresent": boolean(),
	"mtimeMs": number()
})) });
const clawock_dsh_clawockStudio_plans_result$schema = object({ "plans": array(object({
	"date": string(),
	"decisions": number(),
	"title": union([literal(null), string()])
})) });
const clawock_dsh_clawockStudio_portfolio_result$schema = object({
	"books": array(object({
		"name": string(),
		"currency": union([literal(null), string()]),
		"truePrincipal": union([literal(null), number()]),
		"holdings": array(object({
			"ticker": string(),
			"shares": number(),
			"cost": union([literal(null), number()]),
			"price": union([literal(null), number()]),
			"pnlPct": union([literal(null), number()]),
			"pnlAbs": union([literal(null), number()])
		}))
	})),
	"trades": array(object({
		"ticker": string(),
		"market": string(),
		"currency": string(),
		"date": union([literal(null), string()]),
		"action": string(),
		"shares": number(),
		"price": union([literal(null), number()]),
		"realizedPnl": union([literal(null), number()]),
		"note": union([literal(null), string()])
	})),
	"lastUpdated": union([literal(null), string()])
});
const clawock_dsh_clawockStudio_traces_result$schema = object({
	"workspaceKey": string(),
	"signature": string(),
	"trades": array(object({
		"side": union([
			literal("add"),
			literal("reduce"),
			literal(null)
		]),
		"holdPnl": union([literal(null), number()]),
		"positionOpen": boolean().optional(),
		"reconstructed": literal(true).optional(),
		"t1": union([literal(null), object({
			"date": string(),
			"price": number(),
			"delta": number(),
			"verdictKind": union([
				literal("up"),
				literal("down"),
				literal("soldEarly"),
				literal("soldRight"),
				literal("flat")
			]),
			"verdict": string(),
			"tone": union([
				literal("win"),
				literal("loss"),
				literal("flat")
			])
		})]),
		"decision": union([literal(null), object({
			"planDate": union([literal(null), string()]),
			"action": union([literal(null), string()]),
			"confidence": union([literal(null), number()]),
			"drivenBy": union([literal(null), string()]),
			"rationale": union([literal(null), string()]),
			"bull": union([literal(null), string()]),
			"bear": union([literal(null), string()]),
			"emotion": union([literal(null), string()]),
			"emotionNote": union([literal(null), string()]),
			"execution": union([literal(null), string()]),
			"condition": union([literal(null), string()]),
			"sizeShares": union([literal(null), number()]),
			"sizePct": union([literal(null), number()]),
			"plannedPrice": union([literal(null), number()]),
			"source": union([literal(null), string()]),
			"alignment": union([
				literal("same"),
				literal("opposite"),
				literal("other"),
				literal(null)
			])
		})]),
		"ticker": string(),
		"market": string(),
		"currency": string(),
		"date": union([literal(null), string()]),
		"action": string(),
		"shares": number(),
		"price": union([literal(null), number()]),
		"realizedPnl": union([literal(null), number()]),
		"note": union([literal(null), string()])
	})),
	"rate": union([literal(null), number()]),
	"rateSource": union([literal(null), string()]),
	"lastUpdated": union([literal(null), string()]),
	"portfolioReadable": boolean().optional(),
	"ledgerReadable": boolean().optional()
});
const TYPERT_REMOTE = {
	package: "clawock-dsh",
	descriptors: [
		{
			id: "clawock-dsh#clawockStudio/balance",
			service: "clawockStudio",
			namespace: "clawockStudio",
			method: "balance",
			invocation: { kind: "direct" },
			parameters: [{
				name: "force",
				wire: "force",
				source: "json",
				codec: {
					mode: "strict",
					typeSymbol: "clawock-dsh#clawockStudio/balance:force",
					create: () => clawock_dsh_clawockStudio_balance_parameter_0$schema
				}
			}],
			result: {
				mode: "strict",
				typeSymbol: "clawock-dsh/types#BalancesResult",
				create: () => clawock_dsh_clawockStudio_balance_result$schema
			},
			sourceLocation: {
				"file": "packages/clawock-dsh/src/index.ts",
				"line": 121,
				"column": 3
			}
		},
		{
			id: "clawock-dsh#clawockStudio/taskQueue",
			service: "clawockStudio",
			namespace: "clawockStudio",
			method: "taskQueue",
			invocation: { kind: "direct" },
			parameters: [{
				name: "force",
				wire: "force",
				source: "json",
				codec: {
					mode: "strict",
					typeSymbol: "clawock-dsh#clawockStudio/taskQueue:force",
					create: () => clawock_dsh_clawockStudio_taskQueue_parameter_0$schema
				}
			}],
			result: {
				mode: "strict",
				typeSymbol: "clawock-dsh/types#TaskQueueResult",
				create: () => clawock_dsh_clawockStudio_taskQueue_result$schema
			},
			sourceLocation: {
				"file": "packages/clawock-dsh/src/index.ts",
				"line": 254,
				"column": 3
			}
		},
		{
			id: "clawock-dsh#clawockStudio/queueAction",
			service: "clawockStudio",
			namespace: "clawockStudio",
			method: "queueAction",
			invocation: { kind: "direct" },
			parameters: [
				{
					name: "action",
					wire: "action",
					source: "json",
					codec: {
						mode: "strict",
						typeSymbol: "clawock-dsh#clawockStudio/queueAction:action",
						create: () => clawock_dsh_clawockStudio_queueAction_parameter_0$schema
					}
				},
				{
					name: "id",
					wire: "id",
					source: "json",
					codec: {
						mode: "strict",
						typeSymbol: "clawock-dsh#clawockStudio/queueAction:id",
						create: () => clawock_dsh_clawockStudio_queueAction_parameter_1$schema
					}
				},
				{
					name: "arg",
					wire: "arg",
					source: "json",
					codec: {
						mode: "strict",
						typeSymbol: "clawock-dsh#clawockStudio/queueAction:arg",
						create: () => clawock_dsh_clawockStudio_queueAction_parameter_2$schema
					}
				}
			],
			result: {
				mode: "strict",
				typeSymbol: "clawock-dsh/types#QueueActionResult",
				create: () => clawock_dsh_clawockStudio_queueAction_result$schema
			},
			sourceLocation: {
				"file": "packages/clawock-dsh/src/index.ts",
				"line": 281,
				"column": 3
			}
		},
		{
			id: "clawock-dsh#clawockStudio/taskStats",
			service: "clawockStudio",
			namespace: "clawockStudio",
			method: "taskStats",
			invocation: { kind: "direct" },
			parameters: [
				{
					name: "days",
					wire: "days",
					source: "json",
					codec: {
						mode: "strict",
						typeSymbol: "clawock-dsh#clawockStudio/taskStats:days",
						create: () => clawock_dsh_clawockStudio_taskStats_parameter_0$schema
					}
				},
				{
					name: "since",
					wire: "since",
					source: "json",
					codec: {
						mode: "strict",
						typeSymbol: "clawock-dsh#clawockStudio/taskStats:since",
						create: () => clawock_dsh_clawockStudio_taskStats_parameter_1$schema
					}
				},
				{
					name: "patrol",
					wire: "patrol",
					source: "json",
					codec: {
						mode: "strict",
						typeSymbol: "clawock-dsh#clawockStudio/taskStats:patrol",
						create: () => clawock_dsh_clawockStudio_taskStats_parameter_2$schema
					}
				}
			],
			result: {
				mode: "strict",
				typeSymbol: "clawock-dsh/types#TaskStats",
				create: () => clawock_dsh_clawockStudio_taskStats_result$schema
			},
			sourceLocation: {
				"file": "packages/clawock-dsh/src/index.ts",
				"line": 166,
				"column": 3
			}
		},
		{
			id: "clawock-dsh#clawockStudio/get",
			service: "clawockStudio",
			namespace: "clawockStudio",
			method: "get",
			invocation: { kind: "direct" },
			parameters: [{
				name: "runId",
				wire: "runId",
				source: "json",
				codec: {
					mode: "strict",
					typeSymbol: "clawock-dsh#clawockStudio/get:runId",
					create: () => clawock_dsh_clawockStudio_get_parameter_0$schema
				}
			}],
			result: {
				mode: "strict",
				typeSymbol: "clawock-dsh/types#RunDetailResult",
				create: () => clawock_dsh_clawockStudio_get_result$schema
			},
			sourceLocation: {
				"file": "packages/clawock-dsh/src/index.ts",
				"line": 45,
				"column": 3
			}
		},
		{
			id: "clawock-dsh#clawockStudio/ledger",
			service: "clawockStudio",
			namespace: "clawockStudio",
			method: "ledger",
			invocation: { kind: "direct" },
			parameters: [],
			result: {
				mode: "strict",
				typeSymbol: "clawock-dsh/types#LedgerResult",
				create: () => clawock_dsh_clawockStudio_ledger_result$schema
			},
			sourceLocation: {
				"file": "packages/clawock-dsh/src/index.ts",
				"line": 51,
				"column": 3
			}
		},
		{
			id: "clawock-dsh#clawockStudio/list",
			service: "clawockStudio",
			namespace: "clawockStudio",
			method: "list",
			invocation: { kind: "direct" },
			parameters: [],
			result: {
				mode: "strict",
				typeSymbol: "clawock-dsh/types#ListRunsResult",
				create: () => clawock_dsh_clawockStudio_list_result$schema
			},
			sourceLocation: {
				"file": "packages/clawock-dsh/src/index.ts",
				"line": 35,
				"column": 3
			}
		},
		{
			id: "clawock-dsh#clawockStudio/plans",
			service: "clawockStudio",
			namespace: "clawockStudio",
			method: "plans",
			invocation: { kind: "direct" },
			parameters: [],
			result: {
				mode: "strict",
				typeSymbol: "clawock-dsh/types#PlansResult",
				create: () => clawock_dsh_clawockStudio_plans_result$schema
			},
			sourceLocation: {
				"file": "packages/clawock-dsh/src/index.ts",
				"line": 63,
				"column": 3
			}
		},
		{
			id: "clawock-dsh#clawockStudio/portfolio",
			service: "clawockStudio",
			namespace: "clawockStudio",
			method: "portfolio",
			invocation: { kind: "direct" },
			parameters: [],
			result: {
				mode: "strict",
				typeSymbol: "clawock-dsh/types#PortfolioResult",
				create: () => clawock_dsh_clawockStudio_portfolio_result$schema
			},
			sourceLocation: {
				"file": "packages/clawock-dsh/src/index.ts",
				"line": 57,
				"column": 3
			}
		},
		{
			id: "clawock-dsh#clawockStudio/traces",
			service: "clawockStudio",
			namespace: "clawockStudio",
			method: "traces",
			invocation: { kind: "direct" },
			parameters: [],
			result: {
				mode: "strict",
				typeSymbol: "clawock-dsh/types#TracesResult",
				create: () => clawock_dsh_clawockStudio_traces_result$schema
			},
			sourceLocation: {
				"file": "packages/clawock-dsh/src/index.ts",
				"line": 76,
				"column": 3
			}
		}
	]
};
// \0dsh-css:src/styles.module.css.mjs
const css = ".SPgITW_wb-icon,.SPgITW_dmt,.SPgITW_pbc,.SPgITW_wb{--fs-micro:10px;--fs-xs:11px;--fs-sm:12px;--fs-md:13px;--fs-lg:14px;--fs-xl:15px;--fs-2xl:16px;--fs-3xl:20px;--fs-badge:9px;--lh-1:1;--lh-2xs:12px;--lh-micro:13px;--lh-xs:14px;--lh-sm:16px;--lh-md:18px;--lh-lg:20px;--lh-xl:22px;--lh-2xl:24px;--lh-3xl:28px;--lh-21:21px;--lh-23:23px;--lh-tight:1.2;--lh-snug:1.3;--lh-normal:1.4;--lh-mid:1.45;--lh-relaxed:1.5;--lh-prose:1.55;--lh-loose:1.6;--ls-tight:-.01em;--ls-normal:0;--ls-wide:.01em;--ls-wider:.02em;--ls-widest:.03em;--ls-caps:.04em;--ls-caps-wide:.05em;--fw-regular:400;--fw-medium:500;--fw-semibold:600;--fw-bold:700;--surface:var(--dsw-alias-bg-layer-1,#fff);--glass-saturate:1.45;--glass-card-blur:20px;--glass-header-blur:28px;--glass-chip-blur:12px;--glass-popover-blur:28px;--glass-fill-card:color-mix(in srgb, var(--surface) 74%, transparent);--glass-fill-header:color-mix(in srgb, var(--surface) 80%, transparent);--glass-fill-chip:color-mix(in srgb, var(--surface) 54%, transparent);--glass-fill-popover:color-mix(in srgb, var(--surface) 88%, transparent);--glass-sheen:linear-gradient(180deg, #ffffff61, #fff0 72px);--glass-rim:#ffffffb8;--glass-under-edge:#1018280d;--glass-border:var(--dsw-alias-border-l2,#1118271a);--glass-shadow:0 1px 2px -1px #1018281a, 0 18px 44px -20px #10182847;--glass-float-shadow:0 2px 8px -2px #10182821, 0 20px 48px -18px #10182852}body[data-ds-dark-theme] :is(.SPgITW_dmt,.SPgITW_pbc){--glass-fill-card:color-mix(in srgb, var(--surface) 70%, transparent);--glass-fill-header:color-mix(in srgb, var(--surface) 78%, transparent);--glass-fill-chip:color-mix(in srgb, var(--surface) 58%, transparent);--glass-fill-popover:color-mix(in srgb, var(--surface) 88%, transparent);--glass-sheen:linear-gradient(180deg, #ffffff1a, #fff0 72px);--glass-rim:#ffffff24;--glass-under-edge:#0000004d;--glass-shadow:0 1px 2px -1px #00000080, 0 20px 48px -22px #000000b8;--glass-float-shadow:0 2px 8px -2px #00000080, 0 22px 52px -18px #000000bf}.SPgITW_dmt{--col:var(--dsh-chat-content-width,748px);--page:var(--dsw-alias-bg-base,#f7f8fa);--text:var(--dsw-alias-label-primary,#15171b);--text2:var(--dsw-alias-label-secondary,#61666b);--text3:var(--dsw-alias-label-tertiary,#81858c);--cap:var(--dsw-alias-label-caption,#adb2b8);--ink-accent:var(--dsw-alias-label-secondary,#61666b);--border:var(--dsw-alias-border-l1,#1118270f);--border2:var(--dsw-alias-border-l2,#1118271a);--hover:var(--dsw-alias-interactive-bg-hover,#1118270d);--row-hover:color-mix(in srgb, var(--hover) 18%, transparent);--ok:#18763e;--ok-soft:#e6faed;--bad:#c01313;--bad-soft:#fdebee;--warn:#8f571b;--warn-soft:#8f571b1a;--shadow-sm:0 1px 2px #1018280a;--tint-soft:var(--dsw-alias-interactive-bg-hover,#1118270d);--tint-border:var(--dsw-alias-border-l1,#1118270f);--tint-mid:var(--dsw-alias-interactive-bg-active,#11182714);--row-press:color-mix(in srgb, var(--tint-mid) 12%, transparent);--tint-strong:color-mix(in srgb, var(--text) 12%, transparent);--t1-up-border:#18763e2e;--t1-down-border:#c013132e;--t1-warn-border:#8f571b33;--canvas:var(--dsw-static-neutral-bluish-75,#f1f3f5);--tray-fill:color-mix(in srgb, var(--dsw-static-neutral-bluish-100,#ebeef2) 58%, transparent);--tray-shadow:inset 0 1px 3px -1px #10182821;--card-solid:var(--dsw-static-neutral-bluish-60,#f5f6f7);--radius-card:12px;--radius-inset:10px;--radius-chip:6px;--panel-step:4px;--panel-gap:calc(2 * var(--panel-step));--card-gutter:calc(3 * var(--panel-step));--panel-edge:14px;--panel-hit:44px;--panel-tail:24px;--panel-composer:152px;--font:var(--dsw-font-family,-apple-system,BlinkMacSystemFont,\"Segoe UI\",\"PingFang SC\",\"Hiragino Sans GB\",\"Microsoft YaHei\",sans-serif);--mono:var(--ds-font-family-code,ui-monospace,SFMono-Regular,Menlo,Consolas,monospace);font-size:var(--fs-md);line-height:var(--lh-mid);font-family:var(--font);color:var(--text);-webkit-font-smoothing:antialiased;background-color:var(--canvas);background-image:none;min-height:100%}body[data-ds-dark-theme] .SPgITW_dmt{--ok:#3fcb74;--ok-soft:#153824;--bad:#fa716a;--bad-soft:#3b1516;--warn:#e0a752;--warn-soft:#e0a75224;--shadow-sm:0 1px 2px #0000004d;--t1-up-border:#3fcb7459;--t1-down-border:#fa716a59;--t1-warn-border:#e0a75259;--canvas:var(--page);--tray-fill:color-mix(in srgb, var(--dsw-static-neutral-bluish-950,#151517) 55%, transparent);--tray-shadow:inset 0 1px 3px -1px #00000073;--card-solid:var(--dsw-static-neutral-bluish-875,#232324)}.SPgITW_dmt .SPgITW_top{box-sizing:border-box;padding:10px 0 0}.SPgITW_dmt .SPgITW_tin{box-sizing:border-box;max-width:calc(var(--col) - 2 * var(--panel-edge));padding:10px var(--card-gutter) 11px;background:var(--surface);background:var(--glass-sheen), var(--glass-fill-header);backdrop-filter:blur(var(--glass-header-blur)) saturate(var(--glass-saturate));border:1px solid var(--border2);border-radius:var(--radius-card);box-shadow:var(--glass-shadow), inset 0 1px 0 var(--glass-rim), inset 0 -1px 0 var(--glass-under-edge);margin:0 auto}.SPgITW_dmt .SPgITW_tt{font-weight:var(--fw-semibold);font-size:var(--fs-xl);line-height:var(--lh-snug);font-family:var(--font);letter-spacing:var(--ls-tight);flex-wrap:wrap;align-items:baseline;gap:3px 8px;display:flex}.SPgITW_dmt .SPgITW_tt:before{content:\"\";background:var(--ink-accent);border-radius:3px;flex:none;align-self:center;width:8px;height:8px}.SPgITW_dmt .SPgITW_tt .SPgITW_rate{font-weight:var(--fw-regular);font-size:var(--fs-xs);line-height:var(--lh-snug);font-family:var(--font);color:var(--cap);font-variant-numeric:tabular-nums;white-space:nowrap;margin-left:auto}.SPgITW_dmt .SPgITW_ts{min-width:0;font-weight:var(--fw-regular);font-size:var(--fs-sm);line-height:var(--lh-normal);font-family:var(--font);color:var(--cap);text-overflow:ellipsis;white-space:nowrap;flex:0 auto;overflow:hidden}.SPgITW_dmt .SPgITW_stats{flex-wrap:wrap;align-items:baseline;gap:6px 18px;margin-top:8px;display:flex}.SPgITW_dmt .SPgITW_sg{align-items:baseline;gap:6px;min-width:0;display:flex}.SPgITW_dmt .SPgITW_sl{font-weight:var(--fw-medium);font-size:var(--fs-xs);line-height:var(--lh-snug);font-family:var(--font);color:var(--cap);letter-spacing:var(--ls-widest)}.SPgITW_dmt .SPgITW_sv{font-weight:var(--fw-semibold);font-size:var(--fs-lg);line-height:var(--lh-snug);font-family:var(--font);color:var(--text);font-variant-numeric:tabular-nums;white-space:nowrap}.SPgITW_dmt .SPgITW_sv.SPgITW_focus{font-weight:var(--fw-bold);font-size:var(--fs-2xl);line-height:var(--lh-tight);font-family:var(--font)}.SPgITW_dmt .SPgITW_sv.SPgITW_up,.SPgITW_dmt .SPgITW_sv>.SPgITW_up{color:var(--ok)}.SPgITW_dmt .SPgITW_sv.SPgITW_down,.SPgITW_dmt .SPgITW_sv>.SPgITW_down{color:var(--bad)}.SPgITW_dmt .SPgITW_bar{box-sizing:border-box;z-index:20;background:var(--canvas);background:color-mix(in srgb, var(--canvas) 62%, transparent);backdrop-filter:blur(var(--glass-card-blur)) saturate(var(--glass-saturate));padding:8px 0 6px;position:sticky;top:0}.SPgITW_dmt .SPgITW_bar:after{content:\"\";pointer-events:none;background:linear-gradient(180deg, color-mix(in srgb, var(--canvas) 45%, transparent), transparent);height:9px;position:absolute;top:100%;left:0;right:0}.SPgITW_dmt .SPgITW_bin{box-sizing:border-box;max-width:calc(var(--col) - 2 * var(--panel-edge));margin:0 auto}.SPgITW_dmt .SPgITW_filters{flex-wrap:wrap;gap:2px;margin-left:2px;display:flex}.SPgITW_dmt .SPgITW_ft{color:var(--text3);font-weight:var(--fw-semibold);font-size:var(--fs-sm);line-height:var(--lh-normal);font-family:var(--font);cursor:pointer;background:0 0;border:0;border-radius:7px;padding:5px 10px;transition:background .12s,color .12s,transform .16s cubic-bezier(.23,1,.32,1)}.SPgITW_dmt .SPgITW_ft:active{transform:scale(.97)}@media (hover:hover) and (pointer:fine){.SPgITW_dmt .SPgITW_ft:hover{background:var(--hover)}}.SPgITW_dmt .SPgITW_ft.SPgITW_on{color:var(--text);background:var(--hover)}.SPgITW_dmt .SPgITW_ft:focus-visible{outline:1px solid var(--ink-accent);outline-offset:1px}.SPgITW_dmt .SPgITW_list{box-sizing:border-box;max-width:var(--col);padding:0 var(--panel-edge) calc(var(--dsh-composer-height,var(--panel-composer)) + var(--panel-tail));margin:0 auto}.SPgITW_dmt .SPgITW_day{margin:var(--card-gutter) 0 var(--panel-step);padding-inline:var(--card-gutter);font-weight:var(--fw-semibold);font-size:var(--fs-sm);line-height:var(--lh-snug);font-family:var(--font);color:var(--text2);align-items:center;gap:8px;display:flex}.SPgITW_dmt .SPgITW_day .SPgITW_n{color:var(--cap);font-weight:var(--fw-regular);font-size:var(--fs-xs);line-height:var(--lh-snug);font-family:var(--mono);margin-left:auto}.SPgITW_dmt .SPgITW_day:after{content:\"\";background:var(--border);flex:1;height:1px;margin-left:6px}.SPgITW_dmt .SPgITW_day.SPgITW_fold{cursor:pointer;padding:var(--panel-step) var(--card-gutter);border-radius:8px;margin-left:0}.SPgITW_dmt .SPgITW_day.SPgITW_fold:active{background:var(--tint-mid)}@media (hover:hover) and (pointer:fine){.SPgITW_dmt .SPgITW_day.SPgITW_fold:hover{background:var(--hover)}}.SPgITW_dmt .SPgITW_day.SPgITW_fold:focus-visible{outline:1px solid var(--ink-accent);outline-offset:1px}.SPgITW_dmt .SPgITW_day.SPgITW_fold .SPgITW_chev{text-align:center;width:12px;font-size:var(--fs-micro);color:var(--cap);flex:none;margin-left:0}.SPgITW_dmt .SPgITW_group{border:1px solid var(--border2);border-radius:var(--radius-card);background:var(--surface);background:var(--glass-sheen), var(--glass-fill-card);backdrop-filter:blur(var(--glass-card-blur)) saturate(var(--glass-saturate));box-shadow:var(--glass-shadow), inset 0 1px 0 var(--glass-rim), inset 0 -1px 0 var(--glass-under-edge);grid-template-columns:2px 8px auto minmax(64px,auto) auto minmax(0,1fr) auto auto 104px 12px 2px;gap:0 10px;display:grid;overflow:hidden}.SPgITW_dmt .SPgITW_cell{grid-column:1/-1;grid-template-columns:2px 8px auto minmax(64px,auto) auto minmax(0,1fr) auto auto 104px 12px 2px;grid-template-columns:subgrid;cursor:pointer;align-items:center;gap:0 10px;padding:9px 0;display:grid;position:relative}.SPgITW_dmt .SPgITW_cell+.SPgITW_cell{border-top:1px solid var(--border)}.SPgITW_dmt .SPgITW_cell:active{background:var(--row-press)}@media (hover:hover) and (pointer:fine){.SPgITW_dmt .SPgITW_cell:hover{background:var(--row-hover)}.SPgITW_dmt .SPgITW_cell:not(.SPgITW_open):hover .SPgITW_chev{color:var(--text2);transform:translateY(1px)}}.SPgITW_dmt .SPgITW_cell:focus-visible{outline:1px solid var(--ink-accent);outline-offset:-2px}.SPgITW_dmt .SPgITW_cell.SPgITW_open:before{content:\"\";background:linear-gradient(180deg, var(--ink-accent), color-mix(in srgb, var(--ink-accent) 14%, transparent));border-radius:2px;width:3px;position:absolute;top:10px;bottom:10px;left:0}.SPgITW_dmt .SPgITW_main,.SPgITW_dmt .SPgITW_sub{display:contents}.SPgITW_dmt .SPgITW_dotm{background:var(--cap);border-radius:50%;grid-area:1/2;width:6px;height:6px}.SPgITW_dmt .SPgITW_cell.SPgITW_hasdec .SPgITW_dotm{background:var(--ink-accent)}.SPgITW_dmt .SPgITW_sub .SPgITW_date{font-weight:var(--fw-regular);font-size:var(--fs-xs);line-height:var(--lh-normal);font-family:var(--mono);color:var(--cap);font-variant-numeric:tabular-nums;white-space:nowrap;grid-area:1/3}.SPgITW_dmt .SPgITW_tk{min-width:0;font-weight:var(--fw-semibold);font-size:var(--fs-lg);line-height:var(--lh-normal);font-family:var(--font);letter-spacing:var(--ls-tight);text-overflow:ellipsis;white-space:nowrap;grid-area:1/4;overflow:hidden}.SPgITW_dmt .SPgITW_mkt{font-weight:var(--fw-bold);font-size:var(--fs-micro);line-height:var(--lh-1);font-family:var(--font);vertical-align:2px;color:var(--ink-accent);margin-left:3px}.SPgITW_dmt .SPgITW_mkt.SPgITW_hk{color:var(--text3)}.SPgITW_dmt .SPgITW_tag{border-radius:var(--radius-chip);border:1px solid var(--tint-border);background:var(--tint-soft);height:20px;font-weight:var(--fw-semibold);font-size:var(--fs-sm);line-height:var(--lh-1);font-family:var(--font);color:var(--text2);letter-spacing:var(--ls-wider);white-space:nowrap;grid-area:1/5;justify-self:start;align-items:center;padding:0 7px;display:inline-flex}.SPgITW_dmt .SPgITW_qty{min-width:0;font-weight:var(--fw-medium);font-size:var(--fs-sm);line-height:var(--lh-normal);font-family:var(--mono);color:var(--text2);font-variant-numeric:tabular-nums;white-space:nowrap;text-overflow:ellipsis;grid-area:1/6;justify-self:start;overflow:hidden}.SPgITW_dmt .SPgITW_sp{display:none}.SPgITW_dmt .SPgITW_pnl{text-align:right;font-weight:var(--fw-bold);font-size:var(--fs-2xl);line-height:var(--lh-tight);font-family:var(--font);font-variant-numeric:tabular-nums;letter-spacing:var(--ls-tight);grid-area:1/9;justify-self:end}.SPgITW_dmt .SPgITW_pnl.SPgITW_up{color:var(--ok)}.SPgITW_dmt .SPgITW_pnl.SPgITW_down{color:var(--bad)}.SPgITW_dmt .SPgITW_pnl.SPgITW_na{color:var(--cap);font-weight:var(--fw-medium);font-size:var(--fs-md)}.SPgITW_dmt .SPgITW_pnlk{font-weight:var(--fw-semibold);font-size:var(--fs-xs);line-height:var(--lh-tight);font-family:var(--font);color:var(--cap);letter-spacing:var(--ls-normal);margin-right:3px}.SPgITW_dmt .SPgITW_t1{height:19px;font-weight:var(--fw-semibold);font-size:var(--fs-xs);line-height:var(--lh-1);font-family:var(--font);white-space:nowrap;font-variant-numeric:tabular-nums;border-radius:5px;grid-area:1/8;justify-self:end;align-items:center;padding:0 6px;display:inline-flex}.SPgITW_dmt .SPgITW_t1.SPgITW_up{color:var(--ok);background:var(--ok-soft);border:1px solid var(--t1-up-border)}.SPgITW_dmt .SPgITW_t1.SPgITW_down{color:var(--bad);background:var(--bad-soft);border:1px solid var(--t1-down-border)}.SPgITW_dmt .SPgITW_t1.SPgITW_flat{color:var(--text2);background:var(--tint-soft)}.SPgITW_dmt .SPgITW_al{height:19px;font-weight:var(--fw-semibold);font-size:var(--fs-xs);line-height:var(--lh-1);font-family:var(--font);white-space:nowrap;letter-spacing:var(--ls-wider);border-radius:5px;grid-area:1/7;justify-self:end;align-items:center;padding:0 6px;display:inline-flex}.SPgITW_dmt .SPgITW_al.SPgITW_opp{color:var(--warn);background:var(--warn-soft);border:1px solid var(--t1-warn-border)}.SPgITW_dmt .SPgITW_chev{color:var(--cap);font-size:var(--fs-micro);grid-area:1/10;justify-self:end}.SPgITW_dmt .SPgITW_cell.SPgITW_open .SPgITW_chev{transform:rotate(180deg)}.SPgITW_dmt .SPgITW_detail{opacity:0;grid-area:2/1/auto/-1;grid-template-rows:0fr;display:grid;overflow:hidden}.SPgITW_dmt .SPgITW_cell.SPgITW_open .SPgITW_detail{opacity:1;grid-template-rows:1fr;margin-top:9px}.SPgITW_dmt .SPgITW_dinner{min-height:0;padding:0;overflow:hidden}.SPgITW_dmt .SPgITW_dbody{padding:var(--card-gutter);border:1px solid var(--tint-border);border-radius:var(--radius-inset);background:var(--tray-fill);box-shadow:var(--tray-shadow), inset 0 -1px 0 var(--glass-rim);margin:0 10px 10px}.SPgITW_dmt .SPgITW_trhead{font-weight:var(--fw-medium);font-size:var(--fs-xs);line-height:var(--lh-snug);font-family:var(--font);color:var(--cap);letter-spacing:var(--ls-caps-wide);align-items:center;gap:6px;margin-bottom:8px;display:flex}.SPgITW_dmt .SPgITW_trhead:before{content:\"\";background:var(--ink-accent);border-radius:50%;width:6px;height:6px}.SPgITW_dmt .SPgITW_trace{padding-left:22px;position:relative}.SPgITW_dmt .SPgITW_trace:before{content:\"\";background:var(--tint-mid);width:2px;position:absolute;top:12px;bottom:10px;left:5px}.SPgITW_dmt .SPgITW_tnode{padding:2px 0 14px;position:relative}.SPgITW_dmt .SPgITW_tnode:last-child{padding-bottom:2px}.SPgITW_dmt .SPgITW_tnode:before{content:\"\";background:var(--card-solid);border:2px solid var(--cap);box-sizing:border-box;border-radius:50%;width:10px;height:10px;position:absolute;top:5px;left:-22px}.SPgITW_dmt .SPgITW_tnode.SPgITW_dec:before{border-color:var(--ink-accent)}.SPgITW_dmt .SPgITW_tnode.SPgITW_follow:before{border-color:var(--ok)}.SPgITW_dmt .SPgITW_tnode.SPgITW_skip:before{border-color:var(--warn)}.SPgITW_dmt .SPgITW_tnode.SPgITW_win:before{border-color:var(--ok)}.SPgITW_dmt .SPgITW_tnode.SPgITW_loss:before{border-color:var(--bad)}.SPgITW_dmt .SPgITW_tnode .SPgITW_tw{font-weight:var(--fw-regular);font-size:var(--fs-micro);line-height:var(--lh-normal);font-family:var(--mono);color:var(--cap);margin-bottom:1px}.SPgITW_dmt .SPgITW_tnode .SPgITW_n{font-weight:var(--fw-medium);font-size:var(--fs-xs);line-height:var(--lh-snug);font-family:var(--font);color:var(--cap);letter-spacing:var(--ls-caps);margin-bottom:2px}.SPgITW_dmt .SPgITW_tnode .SPgITW_v{font-weight:var(--fw-semibold);font-size:var(--fs-md);line-height:var(--lh-normal);font-family:var(--font)}.SPgITW_dmt .SPgITW_tnode .SPgITW_fill-v{overflow-wrap:anywhere;flex-wrap:wrap;align-items:baseline;gap:4px 6px;display:flex}.SPgITW_dmt .SPgITW_tnode.SPgITW_win .SPgITW_v{color:var(--ok)}.SPgITW_dmt .SPgITW_tnode.SPgITW_loss .SPgITW_v{color:var(--bad)}.SPgITW_dmt .SPgITW_tnode.SPgITW_follow .SPgITW_v{color:var(--ok)}.SPgITW_dmt .SPgITW_tnode.SPgITW_skip .SPgITW_v{color:var(--warn)}.SPgITW_dmt .SPgITW_pchips{flex-wrap:wrap;gap:6px;margin:4px 0 8px;display:flex}.SPgITW_dmt .SPgITW_pc{font-weight:var(--fw-regular);font-size:var(--fs-xs);line-height:var(--lh-normal);font-family:var(--font);box-sizing:border-box;overflow-wrap:anywhere;border-radius:var(--radius-chip);background:var(--glass-fill-chip);border:1px solid var(--glass-border);min-width:0;max-width:100%;box-shadow:inset 0 1px 0 var(--glass-rim);color:var(--text2);padding:2px 8px}.SPgITW_dmt .SPgITW_tnote{border-left:3px solid var(--tint-strong);font-weight:var(--fw-regular);font-size:var(--fs-sm);line-height:var(--lh-loose);font-family:var(--font);color:var(--text2);white-space:pre-wrap;overflow-wrap:anywhere;margin:7px 0;padding:3px 0 3px 10px}.SPgITW_dmt .SPgITW_tnote.SPgITW_why{border-left-color:var(--ink-accent)}.SPgITW_dmt .SPgITW_tnote.SPgITW_emo{border-left-color:var(--warn)}.SPgITW_dmt .SPgITW_tnote .SPgITW_k{color:var(--cap);font-weight:var(--fw-semibold);font-size:var(--fs-xs);line-height:var(--lh-normal);font-family:var(--font)}.SPgITW_dmt .SPgITW_tmiss{border:1px dashed var(--border2);border-radius:var(--radius-chip);font-weight:var(--fw-regular);font-size:var(--fs-sm);line-height:var(--lh-relaxed);font-family:var(--font);color:var(--cap);margin-top:8px;padding:7px 10px}.SPgITW_dmt .SPgITW_empty{text-align:center;color:var(--cap);font-weight:var(--fw-regular);font-size:var(--fs-md);line-height:var(--lh-relaxed);font-family:var(--font);border:1px dashed var(--tint-border);border-radius:var(--radius-card);background:var(--glass-fill-card);box-shadow:inset 0 1px 0 var(--glass-rim), inset 0 -1px 0 var(--glass-under-edge);padding:48px 20px}.SPgITW_dmt .SPgITW_trace-more{border:1px dashed var(--border2);border-radius:var(--radius-inset);width:100%;color:var(--text2);font-weight:var(--fw-semibold);font-size:var(--fs-sm);line-height:var(--lh-normal);font-family:var(--font);cursor:pointer;background:0 0;margin:12px 0 0;padding:9px 12px;transition:background .12s,border-color .12s,color .12s,transform .16s cubic-bezier(.23,1,.32,1);display:block}.SPgITW_dmt .SPgITW_trace-more:active{transform:scale(.98)}@media (hover:hover) and (pointer:fine){.SPgITW_dmt .SPgITW_trace-more:hover{background:var(--hover);border-color:var(--ink-accent);color:var(--text)}}.SPgITW_dmt .SPgITW_skel{padding:13px var(--card-gutter);border:1px solid var(--border2);border-radius:var(--radius-card);background:var(--surface);background:var(--glass-sheen), var(--glass-fill-card);backdrop-filter:blur(var(--glass-card-blur)) saturate(var(--glass-saturate));box-shadow:var(--glass-shadow), inset 0 1px 0 var(--glass-rim), inset 0 -1px 0 var(--glass-under-edge);align-items:center;gap:12px;margin:8px 0;display:flex}.SPgITW_dmt .SPgITW_skel-dot{background:var(--tint-strong);border-radius:50%;flex:none;width:6px;height:6px}.SPgITW_dmt .SPgITW_skel-bar{background:var(--tint-mid);border-radius:5px;height:10px;position:relative;overflow:hidden}.SPgITW_dmt .SPgITW_skel-bar:after{content:\"\";background:linear-gradient(90deg, transparent, var(--tint-strong), transparent);animation:1.2s ease-in-out infinite SPgITW_clawock-shimmer;position:absolute;inset:0;transform:translate(-100%)}@keyframes SPgITW_clawock-shimmer{to{transform:translate(100%)}}.SPgITW_dmt .SPgITW_skel-bar.SPgITW_w40{width:40%}.SPgITW_dmt .SPgITW_skel-bar.SPgITW_w20{width:20%}@media (prefers-reduced-motion:reduce){.SPgITW_dmt .SPgITW_detail{transition:opacity .15s}.SPgITW_dmt .SPgITW_ft,.SPgITW_dmt .SPgITW_trace-more{transition:background .12s,color .12s,border-color .12s,transform}.SPgITW_dmt .SPgITW_ft:active,.SPgITW_dmt .SPgITW_trace-more:active{transform:none}.SPgITW_dmt .SPgITW_skel-bar:after{animation:none}}@media (width<=520px){.SPgITW_dmt{--panel-edge:var(--card-gutter)}.SPgITW_dmt .SPgITW_top{padding:var(--panel-gap) var(--panel-edge) 0}.SPgITW_dmt .SPgITW_bar{padding:var(--panel-gap) var(--panel-edge)}.SPgITW_dmt .SPgITW_bin{max-width:none}.SPgITW_dmt .SPgITW_tin{max-width:none;padding:10px var(--card-gutter) 9px}.SPgITW_dmt .SPgITW_ts{white-space:normal;flex:1 0 100%}.SPgITW_dmt .SPgITW_stats{margin-top:6px;display:block}.SPgITW_dmt .SPgITW_sg{justify-content:space-between;gap:10px;padding:3px 0}.SPgITW_dmt .SPgITW_sl{min-width:0}.SPgITW_dmt .SPgITW_sg+.SPgITW_sg{border-top:1px solid var(--border)}.SPgITW_dmt .SPgITW_sv{white-space:nowrap;text-align:right;flex:none}.SPgITW_dmt .SPgITW_ft{min-height:var(--panel-hit);min-width:var(--panel-hit);padding:var(--panel-step) var(--card-gutter)}.SPgITW_dmt .SPgITW_day.SPgITW_fold,.SPgITW_dmt .SPgITW_trace-more{min-height:var(--panel-hit);box-sizing:border-box}.SPgITW_dmt .SPgITW_group{display:block}.SPgITW_dmt .SPgITW_cell{padding:0;display:block}.SPgITW_dmt .SPgITW_main{padding:var(--card-gutter) var(--card-gutter) var(--panel-step);grid-template-columns:7px minmax(0,1fr) max-content;align-items:center;gap:2px 8px;display:grid}.SPgITW_dmt .SPgITW_main .SPgITW_dotm{grid-area:1/1}.SPgITW_dmt .SPgITW_main .SPgITW_tk{grid-area:1/2}.SPgITW_dmt .SPgITW_main .SPgITW_pnl{grid-area:1/3}.SPgITW_dmt .SPgITW_main .SPgITW_tag{grid-area:2/2}.SPgITW_dmt .SPgITW_main .SPgITW_qty{grid-area:2/3;justify-self:end}.SPgITW_dmt .SPgITW_sub{padding:var(--panel-step) var(--card-gutter) var(--card-gutter);align-items:center;gap:8px;display:flex}.SPgITW_dmt .SPgITW_dotm{flex:none;width:7px;height:7px}.SPgITW_dmt .SPgITW_tk{font-size:var(--fs-lg)}.SPgITW_dmt .SPgITW_tag{justify-self:start;height:19px;padding:0 6px}.SPgITW_dmt .SPgITW_qty{font-size:var(--fs-sm)}.SPgITW_dmt .SPgITW_sp{display:none}.SPgITW_dmt .SPgITW_pnl{font-size:var(--fs-xl)}.SPgITW_dmt .SPgITW_t1,.SPgITW_dmt .SPgITW_al,.SPgITW_dmt .SPgITW_sub .SPgITW_date{flex:none}.SPgITW_dmt .SPgITW_chev{flex:none;margin-left:auto}.SPgITW_dmt .SPgITW_cell.SPgITW_open .SPgITW_detail{margin-top:0}.SPgITW_dmt .SPgITW_dbody{margin:0 0 var(--panel-gap);padding:var(--panel-gap) var(--card-gutter)}.SPgITW_dmt .SPgITW_trace{padding-left:16px}.SPgITW_dmt .SPgITW_tnode:before{left:-16px}.SPgITW_dmt .SPgITW_trace:before{left:3px}.SPgITW_dmt,.SPgITW_pbc{--glass-header-blur:14px;--glass-card-blur:10px;--glass-chip-blur:8px;--glass-popover-blur:18px}}@media (pointer:coarse){.SPgITW_dmt .SPgITW_ft,.SPgITW_dmt .SPgITW_day.SPgITW_fold,.SPgITW_dmt .SPgITW_trace-more{min-height:44px}.SPgITW_dmt .SPgITW_day.SPgITW_fold{box-sizing:border-box}}@media (prefers-reduced-transparency:reduce){.SPgITW_dmt{background-image:none}.SPgITW_dmt .SPgITW_tin,.SPgITW_dmt .SPgITW_group,.SPgITW_dmt .SPgITW_skel{background:var(--surface);backdrop-filter:none;box-shadow:var(--dsw-shadow-lv2,var(--shadow-sm))}.SPgITW_dmt .SPgITW_dbody{background:var(--tint-soft);box-shadow:none}.SPgITW_dmt .SPgITW_bar{background:var(--canvas);backdrop-filter:none}.SPgITW_dmt .SPgITW_bar:after{content:none}}.SPgITW_pbc{--text:var(--dsw-alias-label-primary,#15171b);--text3:var(--dsw-alias-label-tertiary,#81858c);--cap:var(--dsw-alias-label-caption,#adb2b8);--ink-accent:var(--dsw-alias-label-secondary,#61666b);--hover:var(--dsw-alias-interactive-bg-hover,#1118270d);--ok:#18763e;--bad:#c01313;--warn:#8f571b;--bad-soft:#fcebeb;--warn-soft:#f6ede2;--label-2:var(--dsw-alias-label-secondary,#545860);--glass-separator:var(--dsw-alias-border-l2,#1118271a);--font:var(--dsw-font-family,-apple-system,BlinkMacSystemFont,\"Segoe UI\",\"PingFang SC\",\"Hiragino Sans GB\",\"Microsoft YaHei\",sans-serif);--mono:var(--ds-font-family-code,ui-monospace,SFMono-Regular,Menlo,Consolas,monospace);display:inline-flex;position:relative}body[data-ds-dark-theme] .SPgITW_pbc{--ok:#3fcb74;--bad:#fa716a;--warn:#e0a752;--bad-soft:#402628;--warn-soft:#3b3224;--label-2:var(--dsw-alias-label-secondary,#a9adb4);--glass-separator:var(--dsw-alias-border-l2,#ffffff1f)}.SPgITW_pbc .SPgITW_bchip{box-sizing:border-box;border:.5px solid var(--glass-border);background:var(--glass-sheen), var(--glass-fill-chip);height:28px;backdrop-filter:blur(var(--glass-chip-blur)) saturate(var(--glass-saturate));box-shadow:inset 0 1px 0 var(--glass-rim), inset 0 -1px 0 var(--glass-under-edge);font-weight:var(--fw-medium);font-size:var(--fs-sm);line-height:var(--lh-1);font-family:var(--font);color:var(--label-2);cursor:pointer;border-radius:14px;align-items:center;gap:10px;padding:0 11px;transition:background .12s,color .12s,transform .16s cubic-bezier(.23,1,.32,1);display:inline-flex;position:relative}.SPgITW_pbc .SPgITW_bchip:after{content:\"\";border-radius:20px;position:absolute;inset:-7px}.SPgITW_pbc .SPgITW_bchip:active{transform:scale(.96)}@media (hover:hover) and (pointer:fine){.SPgITW_pbc .SPgITW_bchip:hover{background:var(--hover)}}.SPgITW_pbc .SPgITW_bchip[aria-expanded=true]{background:var(--hover)}.SPgITW_pbc .SPgITW_bchip:focus-visible{outline:1px solid var(--ink-accent);outline-offset:1px}.SPgITW_pbc .SPgITW_bchip-item{align-items:center;gap:5px;display:inline-flex}.SPgITW_pbc .SPgITW_bchip-dot{background:var(--cap);border-radius:50%;flex:none;width:6px;height:6px;transition:background .15s}.SPgITW_pbc .SPgITW_bchip-item[data-balance-state=ok] .SPgITW_bchip-dot{background:var(--ok)}.SPgITW_pbc .SPgITW_bchip-item[data-balance-state=low] .SPgITW_bchip-dot{background:var(--bad)}.SPgITW_pbc .SPgITW_bchip-item[data-balance-state=stale] .SPgITW_bchip-dot{background:var(--warn)}.SPgITW_pbc .SPgITW_bchip-v{font-weight:var(--fw-semibold);font-size:var(--fs-sm);line-height:var(--lh-1);font-family:var(--font);font-variant-numeric:tabular-nums;letter-spacing:var(--ls-tight);white-space:nowrap;color:var(--text)}.SPgITW_pbc .SPgITW_bchip-v[data-balance-state=low]{color:var(--bad)}.SPgITW_pbc .SPgITW_bchip-v[data-balance-state=none]{color:var(--cap);font-weight:var(--fw-medium)}.SPgITW_pbc .SPgITW_bchip-v[data-used-level=ok]{color:var(--ok)}.SPgITW_pbc .SPgITW_bchip-v[data-used-level=mid]{color:var(--warn)}.SPgITW_pbc .SPgITW_bchip-v[data-used-level=low]{color:var(--bad)}.SPgITW_pbc .SPgITW_bchip-v[data-balance-state=stale]{color:var(--warn)}.SPgITW_pbc .SPgITW_bchip-reset{font-family:var(--mono);font-size:var(--fs-xs);font-weight:var(--fw-medium);font-variant-numeric:tabular-nums;white-space:nowrap;color:var(--cap)}.SPgITW_pbc .SPgITW_bchip-sub{font-weight:var(--fw-medium);font-size:var(--fs-xs);line-height:var(--lh-1);font-family:var(--font);font-variant-numeric:tabular-nums;letter-spacing:var(--ls-wide);white-space:nowrap;color:var(--text3)}.SPgITW_pbc .SPgITW_bp{--text:var(--dsw-alias-label-primary,#15171b);--text3:var(--dsw-alias-label-secondary,#61666b);--cap:var(--dsw-alias-label-secondary,#61666b);z-index:60;border:.5px solid var(--glass-border);background:var(--surface);background:var(--glass-sheen), var(--glass-fill-popover);width:max-content;min-width:min(220px,100vw - 24px);max-width:min(300px,100vw - 24px);backdrop-filter:blur(var(--glass-popover-blur)) saturate(var(--glass-saturate));box-shadow:var(--glass-float-shadow), inset 0 1px 0 var(--glass-rim), inset 0 -1px 0 var(--glass-under-edge);transform-origin:100% 0;border-radius:18px;padding:12px 14px 8px;transition:transform .16s cubic-bezier(.23,1,.32,1);position:absolute;top:calc(100% + 8px);right:0}body[data-ds-dark-theme] .SPgITW_pbc .SPgITW_bp{--text:var(--dsw-alias-label-primary,#f7f8fa);--text3:var(--dsw-alias-label-secondary,#dadee5);--cap:var(--dsw-alias-label-secondary,#dadee5)}.SPgITW_pbc .SPgITW_bp :is(.SPgITW_bp-label,.SPgITW_bp-sub,.SPgITW_bp-note,.SPgITW_bp-empty,.SPgITW_bp-win-label,.SPgITW_bp-win-reset){font-weight:var(--fw-medium);letter-spacing:var(--ls-wider)}.SPgITW_pbc .SPgITW_bp[data-open=false]{opacity:0;pointer-events:none;transform:scale(.97)translateY(-4px)}.SPgITW_pbc .SPgITW_bp[data-open=true]{opacity:1;pointer-events:auto}.SPgITW_pbc .SPgITW_bp-head{justify-content:space-between;align-items:center;margin-bottom:2px;display:flex}.SPgITW_pbc .SPgITW_bp-title{font-weight:var(--fw-semibold);font-size:var(--fs-xs);line-height:var(--lh-snug);font-family:var(--font);letter-spacing:var(--ls-caps);color:var(--text3)}.SPgITW_pbc .SPgITW_bp-row{width:100%;font:inherit;color:inherit;text-align:left;cursor:pointer;background:0 0;border:0;border-radius:8px;grid-template-columns:auto auto 1fr;align-items:center;gap:3px 8px;margin:0 -6px;padding:8px 6px;transition:background .12s,transform .16s cubic-bezier(.23,1,.32,1);display:grid}.SPgITW_pbc .SPgITW_bp-row+.SPgITW_bp-row{border-radius:0 0 8px 8px;position:relative}.SPgITW_pbc .SPgITW_bp-row+.SPgITW_bp-row:before{content:\"\";background:var(--glass-separator);height:.5px;position:absolute;top:0;left:6px;right:6px}@media (hover:hover) and (pointer:fine){.SPgITW_pbc .SPgITW_bp-row:hover{background:var(--hover)}}.SPgITW_pbc .SPgITW_bp-row:active{background:var(--hover);transform:scale(.98)}.SPgITW_pbc .SPgITW_bp-row:focus-visible{outline:1px solid var(--ink-accent);outline-offset:-1px}.SPgITW_pbc .SPgITW_bp-dot{background:var(--cap);border-radius:50%;width:7px;height:7px}.SPgITW_pbc .SPgITW_bp-dot[data-balance-state=ok]{background:var(--ok)}.SPgITW_pbc .SPgITW_bp-dot[data-balance-state=low]{background:var(--bad)}.SPgITW_pbc .SPgITW_bp-dot[data-balance-state=stale]{background:var(--warn)}.SPgITW_pbc .SPgITW_bp-label{font-weight:var(--fw-medium);font-size:var(--fs-sm);line-height:var(--lh-normal);font-family:var(--font);color:var(--text);align-items:center;gap:5px;display:inline-flex}.SPgITW_pbc .SPgITW_bp-pin{background:var(--ink-accent);border-radius:50%;flex:none;width:5px;height:5px}.SPgITW_pbc .SPgITW_bp-v{font-weight:var(--fw-semibold);font-size:var(--fs-md);line-height:var(--lh-tight);font-family:var(--font);font-variant-numeric:tabular-nums;letter-spacing:var(--ls-tight);white-space:nowrap;color:var(--text);justify-self:end}.SPgITW_pbc .SPgITW_bp-v.SPgITW_bad{color:var(--bad)}.SPgITW_pbc .SPgITW_bp-v[data-used-level=ok]{color:var(--ok)}.SPgITW_pbc .SPgITW_bp-v[data-used-level=mid]{color:var(--warn)}.SPgITW_pbc .SPgITW_bp-v[data-used-level=low]{color:var(--bad)}.SPgITW_pbc .SPgITW_bp-v[data-balance-state=stale]{color:var(--warn)}.SPgITW_pbc .SPgITW_bp-wins{flex-direction:column;grid-column:1/-1;gap:6px;margin-top:2px;display:flex}.SPgITW_pbc .SPgITW_bp-win{font-size:var(--fs-xs);flex-direction:column;gap:3px;display:flex}.SPgITW_pbc .SPgITW_bp-win-line{line-height:var(--lh-relaxed);align-items:baseline;gap:8px;display:flex}.SPgITW_pbc .SPgITW_bp-win-label{color:var(--cap);min-width:30px;letter-spacing:var(--ls-wider)}.SPgITW_pbc .SPgITW_bp-win-pct{font-weight:var(--fw-semibold);color:var(--text);font-variant-numeric:tabular-nums;margin-left:auto}.SPgITW_pbc .SPgITW_bp-win-reset{color:var(--cap);font-family:var(--mono);font-size:var(--fs-xs);text-align:right;font-variant-numeric:tabular-nums;min-width:58px}.SPgITW_pbc .SPgITW_bp-win-bar{background:color-mix(in srgb, var(--text) 9%, transparent);border-radius:2px;height:3px;overflow:hidden}.SPgITW_pbc .SPgITW_bp-win-fill{background:var(--ok);border-radius:2px;height:100%;transition:background .15s}.SPgITW_pbc .SPgITW_bp-win-fill[data-balance-state=mid]{background:var(--warn)}.SPgITW_pbc .SPgITW_bp-win-fill[data-balance-state=low]{background:var(--bad)}.SPgITW_pbc .SPgITW_bp-win-fill[data-balance-state=stale]{background:var(--warn)}.SPgITW_pbc .SPgITW_bp-note,.SPgITW_pbc .SPgITW_bp-sub{font-weight:var(--fw-regular);font-size:var(--fs-xs);line-height:var(--lh-relaxed);font-family:var(--font);overflow-wrap:anywhere;grid-column:1/-1}.SPgITW_pbc .SPgITW_bp-sub{color:var(--cap)}.SPgITW_pbc .SPgITW_bp-note.SPgITW_warn{color:var(--warn)}.SPgITW_pbc .SPgITW_bp-note.SPgITW_bad{color:var(--bad)}.SPgITW_pbc .SPgITW_bp-empty{font-weight:var(--fw-regular);font-size:var(--fs-sm);line-height:var(--lh-relaxed);font-family:var(--font);color:var(--cap);padding:8px 0 10px}.SPgITW_pbc .SPgITW_bal-rf{width:22px;height:22px;color:var(--text3);font-weight:var(--fw-semibold);font-size:var(--fs-sm);line-height:var(--lh-1);font-family:var(--font);cursor:pointer;background:0 0;border:0;border-radius:50%;justify-content:center;align-items:center;padding:0;transition:background .12s,color .12s,transform .16s cubic-bezier(.23,1,.32,1);display:inline-flex;position:relative}.SPgITW_pbc .SPgITW_bal-rf:after{content:\"\";border-radius:50%;position:absolute;inset:-9px}.SPgITW_pbc .SPgITW_bal-rf:active{transform:scale(.95)}@media (hover:hover) and (pointer:fine){.SPgITW_pbc .SPgITW_bal-rf:hover{background:var(--hover);color:var(--text)}}.SPgITW_pbc .SPgITW_bal-rf:focus-visible{outline:1px solid var(--ink-accent);outline-offset:1px}.SPgITW_pbc .SPgITW_bal-rf.SPgITW_spin{animation:.8s linear infinite SPgITW_clawock-spin}.SPgITW_pbc .SPgITW_bal-rf.SPgITW_flash-ok{color:var(--ink-accent)}.SPgITW_pbc .SPgITW_bal-rf.SPgITW_flash-same{color:var(--ok)}@keyframes SPgITW_clawock-spin{to{transform:rotate(360deg)}}@media (prefers-reduced-motion:reduce){.SPgITW_pbc .SPgITW_bchip,.SPgITW_pbc .SPgITW_bal-rf{transition:background .12s,color .12s,transform}.SPgITW_pbc .SPgITW_bp{transition:none}.SPgITW_pbc .SPgITW_bp[data-open=false],.SPgITW_pbc .SPgITW_bchip:active,.SPgITW_pbc .SPgITW_bal-rf:active{transform:none}.SPgITW_pbc .SPgITW_bal-rf.SPgITW_spin{animation:none}.SPgITW_pbc .SPgITW_bp-win-fill{transition:none}}@media (width<=520px){.SPgITW_pbc .SPgITW_bp{--glass-fill-popover:color-mix(in srgb, var(--surface) 97%, transparent)}}@media (prefers-reduced-transparency:reduce){.SPgITW_pbc .SPgITW_bp{background:var(--surface);backdrop-filter:none}}.SPgITW_pbc .SPgITW_bchip-name{font-weight:var(--fw-medium);font-size:var(--fs-sm);line-height:var(--lh-1);font-family:var(--font);color:var(--text);white-space:nowrap}.SPgITW_pbc .SPgITW_bal-lead{color:var(--text);flex:none;justify-content:center;align-items:center;display:inline-flex}.SPgITW_pbc .SPgITW_bal-glyph{display:block;overflow:visible}.SPgITW_pbc .SPgITW_bal-badge{fill:var(--cap);transition:fill .15s,stroke .15s}.SPgITW_pbc .SPgITW_bal-badge[data-balance-state=ok]{fill:var(--ok)}.SPgITW_pbc .SPgITW_bal-badge[data-balance-state=low]{fill:var(--bad)}.SPgITW_pbc .SPgITW_bal-badge[data-balance-state=stale]{fill:none;stroke:var(--warn);stroke-width:1.3px}@media (prefers-reduced-motion:reduce){.SPgITW_pbc .SPgITW_bal-badge{transition:none}}.SPgITW_pbc.SPgITW_tqf{--tq-run:var(--dsw-alias-state-business-primary);--tq-wait:var(--dsw-alias-state-warn-primary);--tq-bad:var(--dsw-alias-state-error-primary);--tq-text-warn:var(--warn);--tq-text-bad:var(--bad);--tq-idle:var(--dsw-alias-state-idle-primary);--tq-ink:var(--dsw-alias-label-primary);--tq-ink-2:var(--dsw-alias-label-secondary);--tq-ink-3:var(--dsw-alias-label-tertiary);--tq-cap:var(--dsw-alias-label-caption);--tq-fill-hover:var(--dsw-alias-interactive-bg-hover);--tq-fill-press:var(--dsw-alias-interactive-bg-active);--tq-fill-danger:var(--dsw-alias-interactive-bg-hover-danger);--tq-fill-inset:var(--dsw-alias-button-ghost-active-fill);--tq-hairline:var(--dsw-alias-border-l2);--tq-pill-border:var(--dsw-alias-border-l3);--tq-chip-fill:var(--dsw-alias-button-ghost-active-fill);--tq-chip-edge:var(--dsw-alias-border-l2);--tq-chip-run-fill:color-mix(in srgb, var(--tq-run) 10%, transparent);--tq-chip-warn-fill:var(--warn-soft);--tq-chip-bad-fill:var(--bad-soft);--tq-chart-run:color-mix(in srgb, var(--tq-run) 35%, transparent);--tq-chart-wait:color-mix(in srgb, var(--tq-wait) 35%, transparent);--tq-chart-bad:color-mix(in srgb, var(--tq-bad) 35%, transparent);--tq-chart-idle:color-mix(in srgb, var(--tq-idle) 35%, transparent);--tq-brand-claude:oklch(62% .1 50);--tq-brand-codex:oklch(62% .08 165);--tq-brand-dsh:oklch(60% .1 260);--tq-brand-opencode:oklch(62% .08 310);--tq-brand-minimax:oklch(62% .06 230);--tq-brand-deepseek:var(--tq-brand-dsh);--tq-series-1:color-mix(in oklab, var(--tq-brand-claude) 90%, transparent);--tq-series-2:color-mix(in oklab, var(--tq-brand-codex) 90%, transparent);--tq-series-3:color-mix(in oklab, var(--tq-brand-dsh) 90%, transparent);--tq-series-4:color-mix(in oklab, var(--tq-brand-opencode) 90%, transparent);--tq-series-5:color-mix(in oklab, var(--tq-brand-minimax) 90%, transparent);--tq-series-6:color-mix(in oklab, var(--tq-brand-deepseek) 90%, transparent);--tq-radius:var(--dsw-radius-md);--tq-radius-sm:var(--dsw-radius-sm);--tq-radius-xs:var(--dsw-radius-xs);--tq-press-scale:.97;--tq-focus-ring:var(--dsw-focus-ring-width) solid var(--dsw-focus-ring-color,var(--tq-run));--tq-ease:var(--ds-ease-in-out);--tq-fast:var(--ds-transition-duration-fast);--tq-ease-out:cubic-bezier(.23, 1, .32, 1);--tq-standard:.24s;--tq-mono:var(--ds-font-family-code);--tq-lead:14px;--tq-gap:8px;--tq-when:64px;--tq-took:64px;--tq-aside:104px;--tq-grid:var(--tq-lead) var(--tq-when) var(--tq-took) minmax(0, 1fr) var(--tq-aside);--tq-main-inset:calc(var(--tq-lead) + var(--tq-gap));--tq-well:var(--dsw-alias-interactive-bg-hover);--tq-text-ok:var(--ok)}.SPgITW_pbc .SPgITW_tq-detail{flex-direction:column;flex:auto;min-height:0;display:flex}.SPgITW_pbc .SPgITW_tq-caption{font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);color:var(--tq-ink-3)}.SPgITW_pbc .SPgITW_tq-scroll{overscroll-behavior:contain;scrollbar-width:thin;flex:auto;min-height:0;padding:0 12px 12px;overflow-y:auto}.SPgITW_pbc .SPgITW_tq-agent-glyph{color:var(--tq-ink-2);flex:none}.SPgITW_pbc .SPgITW_tq-agent-glyph[data-tq-agent=dsh],.SPgITW_pbc .SPgITW_tq-agent-glyph[data-pp-provider=deepseek]{color:var(--tq-brand-dsh)}.SPgITW_pbc [data-tq-row]{grid-template-columns:var(--tq-grid);column-gap:var(--tq-gap);align-content:center;align-items:baseline;row-gap:0;min-width:0;display:grid}.SPgITW_pbc .SPgITW_tq-lead{height:20px;color:var(--tq-ink-2);grid-column:1;justify-content:center;align-self:center;align-items:center;display:flex}.SPgITW_pbc .SPgITW_tq-tag{border:.5px solid var(--tq-pill-border);font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);color:var(--tq-ink-3);border-radius:999px;flex:none;padding:0 4px}.SPgITW_pbc .SPgITW_tq-notify{align-items:center;gap:8px;display:inline-flex}.SPgITW_pbc .SPgITW_tq-receipt{color:var(--tq-ink-3);align-items:center;gap:1px;display:inline-flex}.SPgITW_pbc .SPgITW_tq-receipt[data-state=sent]{color:var(--tq-text-ok)}.SPgITW_pbc .SPgITW_tq-receipt[data-state=failed]{color:var(--tq-text-bad)}.SPgITW_pbc .SPgITW_tq-notify-glyph,.SPgITW_pbc .SPgITW_tq-receipt-glyph{flex:none;display:block}.SPgITW_pbc .SPgITW_tq-mark{vertical-align:top;color:var(--tq-text-warn);align-items:center;gap:2px;margin-left:6px;display:inline-flex}.SPgITW_pbc .SPgITW_tq-actions{flex-wrap:wrap;align-items:center;gap:6px;display:flex}.SPgITW_pbc .SPgITW_tq-pill{box-sizing:border-box;border:.5px solid var(--tq-pill-border);height:26px;font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);font-variant-numeric:tabular-nums;white-space:nowrap;color:var(--tq-ink);cursor:pointer;transition:background-color var(--tq-fast) var(--tq-ease), transform var(--tq-fast) var(--tq-ease);background:0 0;border-radius:999px;justify-content:center;align-items:center;gap:4px;padding:0 10px;display:inline-flex;position:relative}.SPgITW_pbc .SPgITW_tq-pill[data-tq-kind=view]{background:var(--tq-fill-inset);color:var(--tq-ink-2);border-color:#0000;padding:0 10px 0 8px}.SPgITW_pbc .SPgITW_tq-pill-glyph{color:var(--tq-ink-3);flex:none;display:block}.SPgITW_pbc .SPgITW_tq-pill.SPgITW_tq-danger{color:var(--tq-text-bad)}.SPgITW_pbc .SPgITW_tq-pill[data-armed]{border-color:var(--tq-wait);background:var(--tq-chip-warn-fill);color:var(--tq-text-warn)}.SPgITW_pbc .SPgITW_tq-pill.SPgITW_tq-danger[data-armed]{border-color:var(--tq-bad);background:var(--tq-chip-bad-fill);color:var(--tq-text-bad)}.SPgITW_pbc .SPgITW_tq-pill:active{transform:scale(var(--tq-press-scale));background:var(--tq-fill-press)}.SPgITW_pbc .SPgITW_tq-pill:disabled{opacity:.4;cursor:default}.SPgITW_pbc .SPgITW_tq-pill:focus-visible{outline:var(--tq-focus-ring);outline-offset:1px}@media (hover:hover) and (pointer:fine){.SPgITW_pbc .SPgITW_tq-pill:hover:not(:disabled):not([data-armed]){background:var(--tq-fill-hover)}.SPgITW_pbc .SPgITW_tq-pill.SPgITW_tq-danger:hover:not(:disabled):not([data-armed]){background:var(--tq-fill-danger)}}.SPgITW_pbc .SPgITW_tq-note{min-width:0;font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);align-items:center;gap:6px;margin:4px 0;display:flex}.SPgITW_pbc .SPgITW_tq-note.SPgITW_tq-ok{color:var(--tq-ink-2)}.SPgITW_pbc .SPgITW_tq-note.SPgITW_tq-bad{color:var(--tq-text-bad)}.SPgITW_pbc .SPgITW_tq-note.SPgITW_tq-warn{color:var(--tq-text-warn)}.SPgITW_pbc .SPgITW_tq-empty{font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);color:var(--tq-ink-3);padding:4px 0 6px}.SPgITW_pbc .SPgITW_tq-chip{box-sizing:border-box;background:var(--tq-chip-fill);max-width:100%;height:20px;font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);font-variant-numeric:tabular-nums;white-space:nowrap;color:var(--tq-ink-2);border:1px solid #0000;border-radius:999px;flex:none;align-items:center;gap:4px;padding:0 8px 0 6px;display:inline-flex}.SPgITW_pbc .SPgITW_tq-chip-text{min-width:0}.SPgITW_pbc .SPgITW_tq-role-glyph{flex:none;display:block}.SPgITW_pbc .SPgITW_tq-chip[data-role=run]{background:var(--tq-chip-run-fill);color:var(--tq-run)}.SPgITW_pbc .SPgITW_tq-chip[data-role=queue]{border-color:var(--tq-run);color:var(--tq-run);background:0 0}.SPgITW_pbc .SPgITW_tq-chip:is([data-role=sleep],[data-role=partial]){background:var(--tq-chip-warn-fill);color:var(--tq-text-warn)}.SPgITW_pbc .SPgITW_tq-chip:is([data-role=wait],[data-role=fallback]){border-color:var(--tq-wait);color:var(--tq-text-warn);background:0 0}.SPgITW_pbc .SPgITW_tq-chip[data-role=fail]{background:var(--tq-chip-bad-fill);color:var(--tq-text-bad)}.SPgITW_pbc .SPgITW_tq-chip[data-role=done]{background:var(--tq-chip-fill);color:var(--tq-ink-2)}.SPgITW_pbc .SPgITW_tq-chip[data-role=off]{border-color:var(--tq-chip-edge);color:var(--tq-ink-3);background:0 0}.SPgITW_pbc .SPgITW_tq-chip[data-role=unknown]{border-style:dashed;border-color:var(--tq-pill-border);color:var(--tq-ink-3);background:0 0}.SPgITW_pbc .SPgITW_tq-fold{margin:4px 0 2px var(--tq-main-inset)}.SPgITW_pbc .SPgITW_tq-fold:not([open])>:not(summary){display:none}.SPgITW_pbc .SPgITW_tq-fold-summary{box-sizing:border-box;cursor:pointer;-webkit-user-select:none;user-select:none;transition:background-color var(--tq-fast) var(--tq-ease);list-style:none;position:relative}.SPgITW_pbc .SPgITW_tq-fold-summary::-webkit-details-marker{display:none}.SPgITW_pbc .SPgITW_tq-fold-summary::marker{content:\"\"}.SPgITW_pbc .SPgITW_tq-fold-chev{color:var(--tq-ink-3);transition:transform var(--tq-fast) var(--tq-ease);flex:none}.SPgITW_pbc .SPgITW_tq-fold[open]>.SPgITW_tq-fold-summary .SPgITW_tq-fold-chev{transform:rotate(90deg)}.SPgITW_pbc .SPgITW_tq-fold-summary:focus-visible{outline:var(--tq-focus-ring);outline-offset:1px}@media (hover:hover) and (pointer:fine){.SPgITW_pbc .SPgITW_tq-fold-summary:hover{background:var(--tq-fill-hover)}}.SPgITW_pbc .SPgITW_tq-fold-pill>.SPgITW_tq-fold-summary{max-width:100%;min-height:26px;line-height:var(--lh-sm);white-space:normal;border:.5px solid var(--tq-pill-border);font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);color:var(--tq-ink-2);transition:background-color var(--tq-fast) var(--tq-ease), transform var(--tq-fast) var(--tq-ease);border-radius:999px;align-items:flex-start;gap:4px;padding:4px 10px 4px 7px;display:inline-flex}.SPgITW_pbc .SPgITW_tq-fold-pill>.SPgITW_tq-fold-summary>.SPgITW_tq-fold-label{overflow-wrap:anywhere;min-width:0}.SPgITW_pbc .SPgITW_tq-fold-pill>.SPgITW_tq-fold-summary>.SPgITW_tq-fold-chev{margin-top:2px}.SPgITW_pbc .SPgITW_tq-fold-pill>.SPgITW_tq-fold-summary:active{transform:scale(var(--tq-press-scale));background:var(--tq-fill-press)}.SPgITW_pbc .SPgITW_tq-fold-body{margin:2px 0 0 calc(-1 * var(--tq-main-inset))}.SPgITW_pbc .SPgITW_tq-fold-body>.SPgITW_tq-log{margin:2px 0 4px var(--tq-main-inset)}.SPgITW_pbc .SPgITW_tq-fold[open]>.SPgITW_tq-fold-body{animation:SPgITW_tq-fold-in var(--tq-standard) var(--tq-ease-out) both}@keyframes SPgITW_tq-fold-in{0%{opacity:0}to{opacity:1}}.SPgITW_pbc .SPgITW_tq-patrol-kpis{margin:10px var(--tq-main-inset) 0;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;display:grid}.SPgITW_pbc .SPgITW_tq-patrol-kpi{border-radius:var(--tq-radius);background:var(--tq-well);min-width:0;padding:8px 10px}.SPgITW_pbc .SPgITW_tq-patrol-kpi-label{color:var(--tq-ink-3);font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);align-items:center;gap:5px;display:flex}.SPgITW_pbc .SPgITW_tq-patrol-kpi-dot{background:var(--tq-idle);border-radius:50%;flex:none;width:6px;height:6px}.SPgITW_pbc .SPgITW_tq-patrol-kpi-dot[data-role=done]{background:var(--tq-run)}.SPgITW_pbc .SPgITW_tq-patrol-kpi-dot[data-role=partial]{background:var(--tq-wait)}.SPgITW_pbc .SPgITW_tq-patrol-kpi-dot[data-role=fail]{background:var(--tq-bad)}.SPgITW_pbc .SPgITW_tq-patrol-kpi-dot[data-coverage-state=none]{background:var(--tq-text-ok)}.SPgITW_pbc .SPgITW_tq-patrol-kpi-dot[data-coverage-state=open]{background:var(--tq-wait)}.SPgITW_pbc .SPgITW_tq-patrol-kpi-dot[data-coverage-state=unknown]{background:var(--tq-text-warn)}.SPgITW_pbc .SPgITW_tq-patrol-kpi-value{color:var(--tq-ink);font:var(--dsw-font-s-strong-14);line-height:var(--lh-lg);font-variant-numeric:tabular-nums;overflow-wrap:anywhere;margin-top:2px}.SPgITW_pbc .SPgITW_tq-patrol-kpi-caption{color:var(--tq-ink-2);font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);overflow-wrap:anywhere;margin-top:2px}.SPgITW_pbc .SPgITW_tq-rhythm{margin:6px 0 0 var(--tq-main-inset)}.SPgITW_pbc .SPgITW_tq-rhythm-bar{background:var(--tq-hairline);border-radius:999px;gap:1px;height:6px;display:flex;overflow:hidden}.SPgITW_pbc .SPgITW_tq-rhythm-seg{background:var(--tq-idle);transform-origin:0;min-width:0;height:100%;transition:transform var(--tq-standard) var(--tq-ease-out);flex:1 1 0;transform:scaleX(1)}@starting-style{.SPgITW_pbc .SPgITW_tq-rhythm-seg{transform:scaleX(0)}}.SPgITW_pbc .SPgITW_tq-rhythm-seg[data-role=done]{background:var(--tq-chart-run)}.SPgITW_pbc .SPgITW_tq-rhythm-seg[data-role=partial]{background:var(--tq-chart-wait)}.SPgITW_pbc .SPgITW_tq-rhythm-seg[data-role=fail]{background:var(--tq-chart-bad)}.SPgITW_pbc .SPgITW_tq-rhythm-seg[data-role=idle]{background:var(--tq-chart-idle)}.SPgITW_pbc .SPgITW_tq-rhythm-summary{font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);font-variant-numeric:tabular-nums;flex-wrap:wrap;gap:2px 10px;margin-top:5px;display:flex}.SPgITW_pbc .SPgITW_tq-rhythm-item{color:var(--tq-ink-2);align-items:center;gap:4px;display:inline-flex}.SPgITW_pbc .SPgITW_tq-rhythm-sep{color:var(--tq-ink-3)}.SPgITW_pbc .SPgITW_tq-rhythm-dot{background:var(--tq-idle);border-radius:50%;flex:none;width:5px;height:5px}.SPgITW_pbc .SPgITW_tq-rhythm-item[data-role=done] .SPgITW_tq-rhythm-dot{background:var(--tq-run)}.SPgITW_pbc .SPgITW_tq-rhythm-item[data-role=partial] .SPgITW_tq-rhythm-dot{background:var(--tq-wait)}.SPgITW_pbc .SPgITW_tq-rhythm-item[data-role=fail] .SPgITW_tq-rhythm-dot{background:var(--tq-bad)}.SPgITW_pbc .SPgITW_tq-rhythm-item[data-role=idle] .SPgITW_tq-rhythm-dot{background:var(--tq-ink-3)}.SPgITW_pbc .SPgITW_tq-d-scroll{scroll-padding-block:12px}.SPgITW_pbc .SPgITW_tq-d-sec+.SPgITW_tq-d-sec{margin-top:14px}.SPgITW_pbc .SPgITW_tq-d-sec-title{margin:0 0 2px var(--tq-main-inset);font:var(--dsw-font-xxs-strong-12);line-height:var(--lh-lg);color:var(--tq-ink-3)}.SPgITW_pbc .SPgITW_tq-d-hero{grid-template-columns:var(--tq-grid);column-gap:var(--tq-gap);align-items:baseline;padding-top:2px;display:grid}.SPgITW_pbc .SPgITW_tq-d-hero>.SPgITW_tq-lead{grid-area:1/1}.SPgITW_pbc .SPgITW_tq-d-name{min-width:0;font:var(--dsw-font-s-strong-14);line-height:var(--lh-lg);overflow-wrap:anywhere;color:var(--tq-ink);grid-area:1/2/2/5}.SPgITW_pbc .SPgITW_tq-d-hero>.SPgITW_tq-chip{grid-area:1/5;justify-self:stretch}.SPgITW_pbc .SPgITW_tq-d-status{font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);overflow-wrap:anywhere;color:var(--tq-ink-2);grid-area:2/2/3/-1;padding-top:4px}.SPgITW_pbc .SPgITW_tq-d-status[data-balance-state=ok]{color:var(--tq-ink-2)}.SPgITW_pbc .SPgITW_tq-d-status[data-balance-state=stale]{color:var(--tq-text-warn)}.SPgITW_pbc .SPgITW_tq-d-status[data-balance-state=low]{color:var(--tq-text-bad)}.SPgITW_pbc .SPgITW_tq-d-fields{margin:0;padding:0}.SPgITW_pbc .SPgITW_tq-d-field{grid-template-columns:var(--tq-grid);column-gap:var(--tq-gap);align-items:baseline;padding:3px 0;display:grid}.SPgITW_pbc .SPgITW_tq-d-field>:is(dt,dd){min-width:0;margin:0}.SPgITW_pbc .SPgITW_tq-d-k{font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);overflow-wrap:break-word;color:var(--tq-ink-3);grid-area:1/2}.SPgITW_pbc .SPgITW_tq-d-v{font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);font-variant-numeric:tabular-nums;overflow-wrap:break-word;color:var(--tq-ink);grid-area:1/3/2/-1}.SPgITW_pbc .SPgITW_tq-d-has-control>.SPgITW_tq-d-v{grid-column:3/5}.SPgITW_pbc .SPgITW_tq-d-v[data-voice=warn]{color:var(--tq-text-warn)}.SPgITW_pbc .SPgITW_tq-d-v.SPgITW_tq-mono{word-break:break-all;color:var(--tq-ink-2)}.SPgITW_pbc .SPgITW_tq-d-sub{font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);overflow-wrap:break-word;color:var(--tq-ink-3);grid-area:2/3/3/-1;padding-top:2px}.SPgITW_pbc .SPgITW_tq-d-control{grid-area:1/5;justify-self:end;gap:6px;display:flex}.SPgITW_pbc .SPgITW_tq-d-control-wide{flex-wrap:wrap;grid-area:3/3/4/-1;justify-self:start;padding-top:6px}.SPgITW_pbc .SPgITW_tq-d-after{grid-area:4/2/5/-1}.SPgITW_pbc .SPgITW_tq-d-after>:first-child{margin-top:6px}.SPgITW_pbc .SPgITW_tq-d-lines{flex-direction:column;gap:4px;display:flex}.SPgITW_pbc .SPgITW_tq-d-sec>:is(.SPgITW_tq-actions,.SPgITW_tq-brief,.SPgITW_tq-log,.SPgITW_tq-d-summary,.SPgITW_tq-empty,.SPgITW_tq-note){margin-left:var(--tq-main-inset)}.SPgITW_pbc .SPgITW_tq-d-sec>:is(.SPgITW_tq-brief,.SPgITW_tq-log,.SPgITW_tq-note){margin-top:8px}.SPgITW_pbc .SPgITW_tq-confirm{flex-direction:column;align-items:flex-start;gap:6px}.SPgITW_pbc .SPgITW_tq-d-notice{border-top:.5px solid var(--tq-hairline);font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);overflow-wrap:anywhere;color:var(--tq-ink-2);flex:none;padding:8px 12px}.SPgITW_pbc .SPgITW_tq-d-notice:empty{border-top:0;padding:0}.SPgITW_pbc .SPgITW_tq-d-notice.SPgITW_tq-bad{color:var(--tq-text-bad)}@media (pointer:coarse){.SPgITW_pbc .SPgITW_tq-d-sec .SPgITW_tq-pill:not(.SPgITW_wb *):after{inset:-9px -8px}}.SPgITW_pbc .SPgITW_tq-stats-bar{background:var(--tq-hairline);border-radius:999px;width:100%;height:4px;display:flex;overflow:hidden}.SPgITW_pbc .SPgITW_tq-stats-bar-lg{height:6px}.SPgITW_pbc .SPgITW_tq-stats-seg{flex-shrink:1;flex-basis:0;min-width:0;height:100%}.SPgITW_pbc .SPgITW_tq-stats-seg-done{background:var(--tq-run)}.SPgITW_pbc .SPgITW_tq-stats-seg-partial{background:var(--tq-wait)}.SPgITW_pbc .SPgITW_tq-stats-seg-unfinished{background:var(--tq-bad)}.SPgITW_pbc .SPgITW_tq-stats-seg-live{background:var(--tq-ink-3)}.SPgITW_pbc .SPgITW_tq-stats-error{cursor:default;gap:6px}.SPgITW_pbc .SPgITW_tq-stats-error-text{font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);color:var(--tq-text-bad);overflow-wrap:anywhere}.SPgITW_pbc .SPgITW_tq-stats-retry{align-self:flex-start}.SPgITW_pbc .SPgITW_tq-stats-chart-sub{margin:0 0 4px var(--tq-main-inset);font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);color:var(--tq-ink-3)}.SPgITW_pbc .SPgITW_tq-stats-chart-wrap{margin:0 0 6px var(--tq-main-inset)}.SPgITW_pbc .SPgITW_tq-stats-chart-svg{width:100%;height:auto;display:block;overflow:visible}.SPgITW_pbc .SPgITW_tq-stats-chart-svg text{font:var(--dsw-font-xxs-12);font-size:var(--fs-micro);font-variant-numeric:tabular-nums;fill:var(--tq-ink-3)}.SPgITW_pbc .SPgITW_tq-stats-chart-grid{stroke:var(--tq-hairline);stroke-width:.5px}.SPgITW_pbc .SPgITW_tq-stats-chart-legend{margin:0 0 4px var(--tq-main-inset);font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);color:var(--tq-ink-3);flex-wrap:wrap;gap:2px 10px;display:flex}.SPgITW_pbc .SPgITW_tq-stats-chart-legend-item{white-space:nowrap;align-items:center;gap:5px;display:inline-flex}.SPgITW_pbc .SPgITW_tq-stats-chart-swatch{border-radius:2px;flex:none;width:8px;height:8px}.SPgITW_pbc .SPgITW_tq-stats-chart-note{margin:0 0 2px var(--tq-main-inset);font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);color:var(--tq-ink-3);overflow-wrap:anywhere}.SPgITW_pbc .SPgITW_tq-stats-row{margin:10px 0 0 var(--tq-main-inset);flex-direction:column;gap:5px;display:flex}.SPgITW_pbc .SPgITW_tq-stats-row-head{justify-content:space-between;align-items:baseline;gap:8px;min-width:0;display:flex}.SPgITW_pbc .SPgITW_tq-stats-agent{min-width:0;font:var(--dsw-font-xs-13);line-height:var(--lh-lg);color:var(--tq-ink);align-items:center;gap:6px;display:flex}.SPgITW_pbc .SPgITW_tq-stats-agent-name{overflow-wrap:anywhere}.SPgITW_pbc .SPgITW_tq-stats-numbers{font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);font-variant-numeric:tabular-nums;white-space:nowrap;color:var(--tq-ink-3);flex:none}.SPgITW_pbc .SPgITW_tq-stats-track{background:var(--tq-hairline);border-radius:999px;height:6px;overflow:hidden}.SPgITW_pbc .SPgITW_tq-stats-fill{border-radius:inherit;background:var(--tq-run);height:100%}.SPgITW_pbc .SPgITW_tq-stats-breakdown{font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);font-variant-numeric:tabular-nums;color:var(--tq-ink-3)}.SPgITW_pbc .SPgITW_tq-stats-legend{margin:2px 0 0 var(--tq-main-inset);flex-wrap:wrap;gap:2px 10px;display:flex}.SPgITW_pbc .SPgITW_tq-stats-legend-item{font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);color:var(--tq-ink-3);align-items:center;gap:5px;display:inline-flex}.SPgITW_pbc .SPgITW_tq-stats-swatch{border-radius:2px;flex:none;width:8px;height:8px}.SPgITW_pbc .SPgITW_tq-stats-foot{margin:14px 0 4px var(--tq-main-inset);font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);overflow-wrap:anywhere;color:var(--tq-ink-3)}.SPgITW_pbc .SPgITW_tq-inline{flex-wrap:wrap;align-items:center;gap:5px;display:inline-flex}.SPgITW_pbc .SPgITW_tq-mono{font-family:var(--tq-mono)}.SPgITW_pbc .SPgITW_tq-picker{border-radius:var(--tq-radius-sm);background:var(--tq-fill-hover);flex-direction:column;gap:6px;margin-top:8px;padding:10px;display:flex}.SPgITW_pbc .SPgITW_tq-field{font:var(--dsw-font-xxs-12);color:var(--tq-ink-3);grid-template-columns:auto minmax(0,1fr);align-items:center;gap:8px;display:grid}.SPgITW_pbc .SPgITW_tq-field select{border:.5px solid var(--tq-pill-border);border-radius:var(--tq-radius-sm);min-width:0;height:28px;font:inherit;color:var(--tq-ink-2);background:0 0;padding:0 8px}.SPgITW_pbc .SPgITW_tq-field select:focus-visible{outline:var(--tq-focus-ring);outline-offset:-2px}.SPgITW_pbc .SPgITW_tq-log-sheet,.SPgITW_pbc .SPgITW_tq-brief-sheet{flex-direction:column;flex:auto;min-width:0;display:flex}.SPgITW_pbc .SPgITW_tq-link{color:inherit;font:inherit;cursor:pointer;background:0 0;border:0;margin:0;padding:0;text-decoration:underline}.SPgITW_pbc .SPgITW_tq-file-full{align-self:flex-start;margin:2px 0 6px}.SPgITW_pbc .SPgITW_tq-log-note{margin:0 0 8px;display:block}.SPgITW_pbc .SPgITW_tq-file-item{min-width:0}.SPgITW_pbc .SPgITW_tq-log{border-radius:var(--tq-radius-sm);background:var(--tq-fill-hover);max-height:220px;font:var(--dsw-font-markdown-code-block);white-space:pre-wrap;overflow-wrap:anywhere;color:var(--tq-ink-2);margin:10px 0 0;padding:8px 10px;overflow:auto}.SPgITW_pbc .SPgITW_tq-picker-actions{gap:6px;display:flex}.SPgITW_pbc .SPgITW_tq-d-sec>.SPgITW_tq-d-summary+.SPgITW_tq-actions{margin-top:10px}.SPgITW_pbc .SPgITW_tq-d-summary{border-radius:var(--tq-radius-sm);background:var(--tq-fill-hover);font:var(--dsw-font-xxs-12);overflow-wrap:anywhere;color:var(--tq-ink);margin:0;padding:8px 10px 10px}.SPgITW_pbc .SPgITW_tq-d-summary p{margin:0 0 6px}.SPgITW_pbc .SPgITW_tq-d-summary p:last-child{margin-bottom:0}.SPgITW_pbc .SPgITW_tq-d-summary ul,.SPgITW_pbc .SPgITW_tq-d-summary ol{margin:4px 0 8px;padding-left:20px}.SPgITW_pbc .SPgITW_tq-d-summary li{margin:2px 0}.SPgITW_pbc .SPgITW_tq-d-summary code{font-family:var(--dsw-font-family-code,ui-monospace, monospace);background:var(--tq-fill-inset);border-radius:4px;padding:0 3px;font-size:.92em}.SPgITW_pbc .SPgITW_tq-d-scroll{scrollbar-width:none;-ms-overflow-style:none}.SPgITW_pbc .SPgITW_tq-d-scroll::-webkit-scrollbar{width:0;height:0}@media (prefers-reduced-motion:reduce){.SPgITW_pbc :is(.SPgITW_tq-pill,.SPgITW_tq-fold-summary):active{transform:none}.SPgITW_pbc .SPgITW_tq-fold-chev{transition:none}.SPgITW_pbc .SPgITW_tq-fold[open]>.SPgITW_tq-fold-body{animation:none}.SPgITW_pbc .SPgITW_tq-rhythm-seg,.SPgITW_pbc .SPgITW_tq-cov-fill,.SPgITW_pbc .SPgITW_tq-cov-runs-fill{transition:none}}@media (pointer:coarse){.SPgITW_pbc :is(.SPgITW_tq-pill,.SPgITW_tq-fold-pill>.SPgITW_tq-fold-summary):not(.SPgITW_wb *):after{content:\"\";position:absolute;inset:-8px}.SPgITW_pbc .SPgITW_tq-fold-pill>.SPgITW_tq-fold-summary:after{inset:-9px -8px}.SPgITW_pbc .SPgITW_tq-field select{height:36px}}.SPgITW_pbc .SPgITW_tq-brief{flex-direction:column;gap:2px;margin-top:8px;display:flex}.SPgITW_pbc .SPgITW_tq-file{border-radius:var(--tq-radius);min-height:28px;font:var(--dsw-font-xxs-12);text-align:left;color:var(--tq-ink-2);cursor:pointer;transition:background-color var(--tq-fast) var(--tq-ease), transform var(--tq-fast) var(--tq-ease);background:0 0;border:0;justify-content:space-between;align-items:center;gap:8px;margin:0 -8px;padding:4px 8px;display:flex;position:relative}.SPgITW_pbc .SPgITW_tq-file:active{background:var(--tq-fill-press)}.SPgITW_pbc .SPgITW_tq-file-name{text-overflow:ellipsis;white-space:nowrap;text-underline-offset:2px;min-width:0;text-decoration:underline;overflow:hidden}.SPgITW_pbc .SPgITW_tq-tag[data-tq-delivered=false]{border-color:var(--tq-wait);color:var(--tq-text-warn)}.SPgITW_pbc .SPgITW_tq-file-label{flex-direction:column;gap:3px;min-width:0;display:flex}.SPgITW_pbc .SPgITW_tq-file-excerpt{color:var(--tq-ink-3);overflow-wrap:anywhere;white-space:normal}.SPgITW_pbc .SPgITW_tq-timeline{margin:8px 0 0 var(--tq-main-inset);font:var(--dsw-font-xxs-12);color:var(--tq-ink-2)}.SPgITW_pbc .SPgITW_tq-timeline ol{margin:8px 0;padding:0;list-style:none}.SPgITW_pbc .SPgITW_tq-timeline li{border-left:1px solid var(--tq-hairline);overflow-wrap:anywhere;padding:0 0 12px 10px}.SPgITW_pbc .SPgITW_tq-timeline time{color:var(--tq-ink-3);font-variant-numeric:tabular-nums;display:block}.SPgITW_pbc .SPgITW_tq-timeline strong{font-weight:var(--fw-semibold);color:var(--tq-ink);display:block}.SPgITW_pbc .SPgITW_tq-cov{font:var(--dsw-font-xxs-12);line-height:var(--lh-sm);color:var(--tq-ink-2);font-variant-numeric:tabular-nums;--tq-cov-num:36px;padding:8px}.SPgITW_pbc .SPgITW_tq-cov-block+.SPgITW_tq-cov-block{border-top:.5px solid var(--tq-hairline);margin-top:10px;padding-top:10px}.SPgITW_pbc .SPgITW_tq-cov-head{font:var(--dsw-font-xxs-strong-12);line-height:var(--lh-sm);color:var(--tq-ink)}.SPgITW_pbc :is(.SPgITW_tq-cov-note,.SPgITW_tq-cov-foot,.SPgITW_tq-cov-last,.SPgITW_tq-cov-clear-label){color:var(--tq-ink-3)}.SPgITW_pbc .SPgITW_tq-cov-note{overflow-wrap:anywhere;margin-bottom:6px}.SPgITW_pbc .SPgITW_tq-cov-alert{color:var(--tq-text-warn);overflow-wrap:anywhere;margin-bottom:8px}.SPgITW_pbc .SPgITW_tq-cov-list{margin:0;padding:0;list-style:none}.SPgITW_pbc :is(.SPgITW_tq-cov-area,.SPgITW_tq-cov-lens){column-gap:var(--tq-gap);align-items:baseline;padding:4px 0;display:grid}.SPgITW_pbc .SPgITW_tq-cov-area{grid-template-columns:minmax(0, 5.5em) minmax(0, 1fr) var(--tq-cov-num)}.SPgITW_pbc .SPgITW_tq-cov-lens{grid-template-columns:minmax(0, 1fr) var(--tq-when) 56px var(--tq-cov-num)}.SPgITW_pbc .SPgITW_tq-cov-name{text-overflow:ellipsis;white-space:nowrap;max-width:100%;font:var(--dsw-font-xs-13);line-height:var(--lh-lg);color:var(--tq-ink);text-decoration:underline;text-decoration-color:var(--tq-pill-border);text-underline-offset:3px;border-radius:var(--tq-radius-xs);justify-self:start;overflow:hidden}.SPgITW_pbc .SPgITW_tq-cov a:focus-visible{outline:var(--tq-focus-ring);outline-offset:2px}.SPgITW_pbc .SPgITW_tq-cov-lens-name{align-items:center;gap:6px;min-width:0;display:flex}.SPgITW_pbc .SPgITW_tq-cov-lens-dot{background:var(--tq-idle);border-radius:50%;flex:none;width:6px;height:6px}.SPgITW_pbc .SPgITW_tq-cov-lens-dot[data-role=done]{background:var(--tq-run)}.SPgITW_pbc .SPgITW_tq-cov-lens-dot[data-role=partial]{background:var(--tq-wait)}.SPgITW_pbc .SPgITW_tq-cov-lens-dot[data-role=fail]{background:var(--tq-bad)}.SPgITW_pbc .SPgITW_tq-cov-lens-dot[data-role=idle]{background:var(--tq-ink-3)}.SPgITW_pbc .SPgITW_tq-cov-band{font:var(--dsw-font-xxs-strong-12);line-height:var(--lh-sm);color:var(--tq-ink-3);align-items:center;gap:6px;margin:8px 0 2px;display:flex}.SPgITW_pbc .SPgITW_tq-cov-band[data-band=needs]{color:var(--tq-ink-2)}.SPgITW_pbc .SPgITW_tq-cov-band-dot{background:var(--tq-ink-3);border-radius:50%;flex:none;width:6px;height:6px}.SPgITW_pbc .SPgITW_tq-cov-band[data-band=needs] .SPgITW_tq-cov-band-dot{background:var(--tq-wait)}.SPgITW_pbc .SPgITW_tq-cov-runs{justify-content:flex-end;align-items:center;gap:4px;min-height:20px;display:flex}.SPgITW_pbc .SPgITW_tq-cov-runs-bar{background:var(--tq-hairline);border-radius:2px;flex:none;width:28px;height:4px;overflow:hidden}.SPgITW_pbc .SPgITW_tq-cov-runs-fill{background:var(--tq-ink-2);transform-origin:0;height:100%;transition:transform var(--tq-standard) var(--tq-ease-out);border-radius:2px;display:block;transform:scaleX(1)}.SPgITW_pbc .SPgITW_tq-cov-runs-num{text-align:right;font-variant-numeric:tabular-nums;flex:none;min-width:16px}.SPgITW_pbc .SPgITW_tq-cov-open{background:var(--tq-chip-fill);min-width:22px;height:18px;color:var(--tq-ink-2);font:var(--dsw-font-xxs-strong-12);line-height:var(--lh-sm);font-variant-numeric:tabular-nums;border-radius:999px;justify-content:center;align-items:center;padding:0 5px;display:inline-flex}.SPgITW_pbc .SPgITW_tq-cov-open[data-open=true]{background:var(--tq-chip-warn-fill);color:var(--tq-text-warn)}.SPgITW_pbc .SPgITW_tq-cov-open[data-open=false]{color:var(--tq-ink-3);font-weight:var(--fw-regular);background:0 0}.SPgITW_pbc .SPgITW_tq-cov-open[data-open=unknown]{border:.5px dashed var(--tq-pill-border);color:var(--tq-ink-3);font-weight:var(--fw-regular);background:0 0}.SPgITW_pbc .SPgITW_tq-cov-bar{background:color-mix(in srgb, var(--text) 9%, transparent);border-radius:2px;align-self:center;height:3px;overflow:hidden}.SPgITW_pbc .SPgITW_tq-cov-fill{background:var(--tq-ink-3);transform-origin:0;height:100%;transition:transform var(--tq-standard) var(--tq-ease-out);border-radius:2px;display:block;transform:scaleX(1)}.SPgITW_pbc .SPgITW_tq-cov-clear{flex-wrap:wrap;align-items:baseline;gap:0 10px;padding-top:4px;display:flex}.SPgITW_pbc .SPgITW_tq-cov-clear .SPgITW_tq-cov-name{font:var(--dsw-font-xxs-12);line-height:var(--lh-lg);color:var(--tq-ink-2)}.SPgITW_pbc .SPgITW_tq-cov-clear-label{color:var(--tq-ink-2);align-items:center;gap:4px;display:inline-flex}.SPgITW_pbc .SPgITW_tq-cov-clear-mark{color:var(--tq-text-ok);display:inline-flex}.SPgITW_pbc .SPgITW_tq-cov-clear-label .SPgITW_tq-role-glyph{width:11px;height:11px}.SPgITW_pbc .SPgITW_tq-cov-last{flex-wrap:wrap;grid-column:1/-1;align-items:baseline;column-gap:.75em;min-width:0;display:flex}.SPgITW_pbc .SPgITW_tq-cov-state{white-space:nowrap}.SPgITW_pbc .SPgITW_tq-cov-state .SPgITW_tq-role-glyph{vertical-align:-1px;margin-right:3px;display:inline-block}.SPgITW_pbc .SPgITW_tq-cov-state[data-role=fail]{color:var(--tq-text-bad)}.SPgITW_pbc .SPgITW_tq-cov-state[data-role=partial]{color:var(--tq-text-warn)}.SPgITW_pbc .SPgITW_tq-cov-lens+.SPgITW_tq-cov-lens{border-top:.5px solid var(--tq-hairline)}.SPgITW_pbc .SPgITW_tq-cov-foot{border-top:.5px solid var(--tq-hairline);overflow-wrap:anywhere;margin-top:10px;padding-top:8px}@starting-style{.SPgITW_pbc .SPgITW_tq-cov-fill,.SPgITW_pbc .SPgITW_tq-cov-runs-fill{transform:scaleX(0)}}@media (prefers-reduced-motion:reduce){.SPgITW_pbc .SPgITW_tq-cov-fill,.SPgITW_pbc .SPgITW_tq-cov-runs-fill{transition:none}}@media (pointer:coarse){.SPgITW_pbc .SPgITW_tq-cov a{min-height:0;display:inline}}.SPgITW_wb,.SPgITW_wb-icon{--wb-space-1:4px;--wb-space-2:8px;--wb-space-3:12px;--wb-space-4:16px;--wb-space-5:20px;--wb-space-6:24px;--wb-space-7:32px;--wb-font-title:var(--fs-3xl);--wb-line-title:var(--lh-3xl);--wb-font-group:var(--fs-lg);--wb-line-group:var(--lh-xl);--wb-font-row:var(--fs-lg);--wb-line-row:var(--lh-23);--wb-font-section:var(--fs-lg);--wb-line-section:var(--lh-xl);--wb-font-ui:var(--fs-md);--wb-line-ui:var(--lh-lg);--wb-font-body:var(--fs-lg);--wb-line-body:var(--lh-xl);--wb-font-meta:var(--fs-md);--wb-line-meta:var(--lh-21);--wb-font-small:var(--fs-sm);--wb-line-small:var(--lh-md);--wb-font-label:var(--fs-xs);--wb-line-label:var(--lh-sm);--wb-font-tab:var(--fs-lg);--wb-line-tab:var(--lh-lg);--wb-font-tag:var(--fs-xs);--wb-line-tag:var(--lh-sm);--wb-font-metric:var(--fs-3xl);--wb-line-metric:var(--lh-3xl);--wb-font-count:var(--fs-sm);--wb-line-count:var(--lh-md);--wb-font-family:var(--dsw-font-family,-apple-system, BlinkMacSystemFont, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif);--wb-font-mono:var(--ds-font-family-code,ui-monospace, SFMono-Regular, Menlo, Consolas, monospace);--wb-radius-sm:8px;--wb-radius-md:12px;--wb-radius-lg:16px;--wb-radius-xl:20px;--wb-radius-panel:28px;--wb-surface-flat-bg:var(--dsw-alias-bg-base,#fff);--wb-surface-flat-border:var(--dsw-alias-border-l1,#0000000a);--wb-surface-flat-shadow:none;--wb-surface-raised-bg:var(--dsw-alias-bg-layer-1,#fff);--wb-surface-raised-border:var(--dsw-alias-border-l3,#0000001f);--wb-surface-raised-shadow:var(--dsw-shadow-lv1,0 2px 4px 0 #0000000d);--wb-surface-sheet-bg:var(--dsw-alias-bg-layer-2,#fff);--wb-surface-sheet-border:var(--dsw-alias-border-l3,#0000001f);--wb-surface-sheet-shadow:var(--dsw-shadow-lv3,0 0 1px 0 #0003, 0 0 4px 0 #00000005, 0 12px 32px 0 #00000014);--wb-modal-shadow:var(--dsw-elevation-prominent,var(--dsw-shadow-lv3,0 0 1px 0 #0003, 0 12px 32px 0 #00000014));--wb-text-1:var(--dsw-alias-label-primary,#15171b);--wb-text-2:var(--dsw-alias-label-secondary,#61666b);--wb-text-3:var(--dsw-alias-label-tertiary,#81858c);--wb-text-inverted:var(--dsw-alias-label-primary-foreground,#fff);--wb-line-1:var(--dsw-alias-border-l3,#0000001f);--wb-line-2:var(--dsw-alias-border-l4,#00000029);--wb-rule:var(--dsw-alias-border-l2,#0000001a);--wb-hover-bg:var(--dsw-alias-interactive-bg-hover,#2631480f);--wb-active-bg:var(--dsw-alias-interactive-bg-active,#2631481a);--wb-inset-bg:var(--dsw-alias-button-ghost-active-fill,#2631480f);--wb-focus:var(--dsw-focus-ring-color,var(--dsw-alias-label-primary,#15171b));--wb-focus-ring:var(--dsw-focus-ring-width,2px);--wb-ring-inset:-2px;--wb-ring-out:2px;--wb-accent:var(--dsw-alias-button-primary-fill,#15171b);--wb-accent-hover:var(--dsw-alias-button-primary-hover,#2b2b2b);--wb-accent-fg:var(--dsw-alias-label-primary-foreground,#fff);--wb-bad:var(--dsw-alias-state-error-primary,#c01313);--wb-bad-soft:var(--dsw-alias-interactive-bg-hover-danger,#fdebee);--wb-warn:var(--dsw-alias-state-warn-label,var(--dsw-alias-state-warn-primary,#8f571b));--wb-warn-soft:var(--dsw-alias-state-warn-tertiary,#fef5e7);--wb-ok:var(--dsw-alias-state-success-primary,#18763e);--wb-alert:var(--dsw-alias-state-error-primary,#bf3039);--wb-tab-bar:var(--dsw-alias-bg-module-platform,#f2f3f5);--wb-tab-on:var(--dsw-alias-bg-layer-3,#fff);--wb-scrim-bg:var(--dsw-alias-bg-mask-1,#080c1457);--wb-ease:var(--ds-ease-out,ease);--wb-ease-in-out:var(--ds-ease-in-out,ease);--wb-duration:var(--ds-transition-duration,.18s);--wb-page-max:960px;--wb-page-pad:32px;--wb-page-pad-tight:20px;--wb-page-pad-wide:40px;--wb-page-pad-max:48px;--wb-page-top:28px;--wb-head-h:28px;--wb-queue-w:320px;--wb-tab-h:34px;--wb-tab-touch:44px;--wb-group-h:44px;--wb-row-h:62px;--wb-row-pad:8px;--wb-row-title-gap:2px;--wb-list-gap:2px;--wb-btn-h:36px;--wb-btn-sm:28px;--wb-btn-pad:14px;--wb-btn-sm-pad:10px;--wb-icon-btn:28px;--wb-hit:44px;--wb-hairline:.5px;--wb-pill:999px;--wb-tag-pad:1px;--wb-visual:1px;--wb-card-pad:16px;--wb-sheet-w:560px;--wb-sheet-max:800px;--wb-sheet-head:56px;--wb-modal-inset:24px;--wb-track-h:4px;--wb-dot:6px;--wb-glyph:14px;--wb-dot-lg:8px;--wb-seg-h:6px;--wb-ring-size:64px;--wb-alert-fg:var(--wb-text-inverted);--wb-icon:16px;--wb-safe-bottom:72px;--wb-scroll-bottom:48px;--wb-detail-top:16px;--wb-field-row:minmax(0, 1fr) minmax(0, 2fr) auto;--wb-field-gap:var(--wb-space-3);--wb-heading-row:var(--wb-icon) minmax(0, 1fr) max-content;--wb-title-lines:2;--wb-log-max:220px;--wb-readable-word:normal;--wb-readable-wrap:anywhere}body[data-ds-dark-theme] :is(.SPgITW_wb,.SPgITW_wb-icon){--wb-bad-soft:var(--dsw-alias-interactive-bg-hover-danger,#3b1516);--wb-warn-soft:var(--dsw-alias-state-warn-tertiary,#27221b);--wb-alert-fg:var(--dsw-static-neutral-bluish-1000,#0f0f0f)}.SPgITW_wb{box-sizing:border-box;height:100%;min-height:0;padding-top:var(--dsh-frame-top-clearance,0);color:var(--wb-text-1);background:var(--wb-surface-flat-bg);font-family:var(--wb-font-family);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);touch-action:manipulation;flex-direction:column;display:flex;position:relative;overflow:hidden}.SPgITW_wb-icon{color:var(--wb-text-1);flex:none;justify-content:center;align-items:center;display:inline-flex;position:relative}.SPgITW_wb-icon-on{color:var(--wb-text-1)}[data-wb-rail=true] .SPgITW_wb-icon{position:relative}.SPgITW_wb-rail-alert{bottom:calc(var(--wb-space-1) * -1);left:calc(var(--wb-space-2) * -1);z-index:1;width:var(--wb-glyph);height:var(--wb-glyph);border-radius:var(--wb-radius-sm);background:var(--wb-alert);color:var(--wb-alert-fg);font-size:var(--fs-micro);line-height:var(--lh-micro);font-weight:var(--fw-bold);pointer-events:none;justify-content:center;align-items:center;display:none;position:absolute}[data-wb-rail=true] .SPgITW_wb-rail-alert{display:inline-flex}.SPgITW_wb-page{box-sizing:border-box;width:100%;max-width:calc(var(--wb-page-max) + 2 * var(--wb-page-pad-max));min-height:0;padding-inline:var(--wb-page-pad);flex-direction:column;flex:1;margin-inline:auto;display:flex}.SPgITW_wb-head{padding-top:var(--wb-page-top);flex:none}.SPgITW_wb-head-row{align-items:center;gap:var(--wb-space-2);min-height:var(--wb-head-h);display:flex}.SPgITW_wb-title{font-size:var(--wb-font-title);line-height:var(--wb-line-title);font-weight:var(--fw-medium);margin:0}.SPgITW_wb-updated{color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);white-space:nowrap;margin-left:auto}.SPgITW_wb-sub{margin-top:var(--wb-space-1);color:var(--wb-text-2);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui)}.SPgITW_wb-refresh{width:var(--wb-icon-btn);height:var(--wb-icon-btn);border-radius:var(--wb-radius-sm);color:var(--wb-text-3);cursor:pointer;background:0 0;border:0;flex:none;justify-content:center;align-items:center;margin:0;padding:0;display:inline-flex}@media (hover:hover){.SPgITW_wb-refresh:hover{background:var(--wb-hover-bg);color:var(--wb-text-1)}}.SPgITW_wb-refresh:active{background:var(--wb-active-bg)}.SPgITW_wb-refresh:focus-visible{outline:var(--wb-focus-ring) solid var(--wb-focus);outline-offset:var(--wb-ring-out)}.SPgITW_wb-tabs{gap:var(--wb-space-1);box-sizing:border-box;width:fit-content;max-width:100%;margin-top:var(--wb-space-5);padding:var(--wb-space-1);border-radius:var(--wb-radius-lg);background:var(--wb-tab-bar);flex:none;grid-auto-columns:minmax(0,auto);grid-auto-flow:column;display:inline-grid}.SPgITW_wb-tab{justify-content:center;align-items:center;gap:var(--wb-space-1);box-sizing:border-box;height:var(--wb-tab-h);min-width:0;padding:0 var(--wb-space-3);border-radius:var(--wb-radius-md);color:var(--wb-text-2);font:inherit;font-size:var(--wb-font-tab);line-height:var(--wb-line-tab);font-weight:var(--fw-regular);white-space:nowrap;cursor:pointer;transition:color var(--wb-duration) var(--wb-ease-in-out), background-color var(--wb-duration) var(--wb-ease-in-out);background:0 0;border:0;margin:0;display:inline-flex}@media (hover:hover){.SPgITW_wb-tab:hover{color:var(--wb-text-1)}}.SPgITW_wb-tab-on,.SPgITW_wb-tab-on:hover{background:var(--wb-tab-on);color:var(--wb-text-1);font-weight:var(--fw-medium);box-shadow:inset 0 0 0 var(--wb-hairline) var(--wb-line-1)}.SPgITW_wb-tab:focus-visible{outline:var(--wb-focus-ring) solid var(--wb-focus);outline-offset:var(--wb-ring-inset)}.SPgITW_wb-tab-label{text-overflow:ellipsis;min-width:0;overflow:hidden}.SPgITW_wb-tab-count{min-width:0;color:var(--wb-text-3);font-size:var(--wb-font-count);line-height:var(--wb-line-count);font-variant-numeric:tabular-nums}.SPgITW_wb-tab-alert{width:var(--wb-dot);height:var(--wb-dot);border-radius:var(--wb-pill);background:var(--wb-alert);flex:none}@media (prefers-reduced-motion:reduce){.SPgITW_wb-tab{transition:none}}.SPgITW_wb-main{flex:1;min-height:0;display:flex;overflow:hidden}.SPgITW_wb-grid{grid-template-columns:var(--wb-queue-w) minmax(0, 1fr);flex:1;min-height:0;display:grid}.SPgITW_wb-queue{border-right:var(--wb-hairline) solid var(--wb-rule);flex-direction:column;min-height:0;display:flex;overflow:hidden}.SPgITW_wb-queue>.SPgITW_wb-view{flex:1;min-height:0}.SPgITW_wb-pane{flex-direction:column;flex:1;min-width:0;min-height:0;display:flex;overflow:hidden}.SPgITW_wb-view{flex:1;min-height:0;display:block;overflow:hidden auto}.SPgITW_wb-tabpanel{min-height:0}@media (prefers-reduced-motion:no-preference){.SPgITW_wb-view{animation:SPgITW_wb-fade var(--wb-duration) linear}@keyframes SPgITW_wb-fade{0%{opacity:0}to{opacity:1}}}@media (prefers-reduced-motion:reduce){.SPgITW_wb-view{animation:none}}.SPgITW_wb-act{justify-content:center;align-items:center;gap:var(--wb-space-1);box-sizing:border-box;height:var(--wb-btn-h);padding:0 var(--wb-btn-pad);border:var(--wb-hairline) solid transparent;border-radius:var(--wb-radius-md);color:var(--wb-text-1);font:inherit;font-size:var(--wb-font-body);line-height:var(--wb-line-body);font-weight:var(--fw-medium);white-space:nowrap;cursor:pointer;background:0 0;margin:0;display:inline-flex}.SPgITW_wb-act:disabled{opacity:.4;cursor:not-allowed}.SPgITW_wb-act-primary{border-color:var(--wb-accent);background:var(--wb-accent);color:var(--wb-accent-fg)}@media (hover:hover){.SPgITW_wb-act-primary:hover:not(:disabled){border-color:var(--wb-accent-hover);background:var(--wb-accent-hover)}}.SPgITW_wb-act-secondary{border-color:var(--wb-line-1);color:var(--wb-text-1);background:0 0}@media (hover:hover){.SPgITW_wb-act-secondary:hover:not(:disabled),.SPgITW_wb-act-ghost:hover:not(:disabled){background:var(--wb-hover-bg)}}.SPgITW_wb-act-ghost{color:var(--wb-text-2);background:0 0;border-color:#0000}.SPgITW_wb-act-danger{border-color:color-mix(in srgb, var(--wb-bad) 45%, transparent);color:var(--wb-bad);background:0 0}@media (hover:hover){.SPgITW_wb-act-danger:hover:not(:disabled){border-color:var(--wb-bad);background:var(--wb-bad-soft)}}.SPgITW_wb-act-danger[data-armed=true]{border-color:var(--wb-bad);background:var(--wb-bad-soft);font-weight:var(--fw-medium)}.SPgITW_wb-act:focus-visible,.SPgITW_wb-back:focus-visible,.SPgITW_wb-refresh:focus-visible,.SPgITW_wb-sheet-close:focus-visible,.SPgITW_wb-group:focus-visible,.SPgITW_wb-row:focus-visible,.SPgITW_wb-more:focus-visible,.SPgITW_wb-hist-all:focus-visible,.SPgITW_wb-empty-link:focus-visible,.SPgITW_wb-prov-pin:focus-visible,.SPgITW_wb-title-toggle:focus-visible{outline:var(--wb-focus-ring) solid var(--wb-focus);outline-offset:var(--wb-ring-inset)}.SPgITW_wb-link{color:inherit;font:inherit;cursor:pointer;background:0 0;border:0;margin:0;padding:0;text-decoration:underline}.SPgITW_wb-group-section{margin:0}.SPgITW_wb-group{align-items:center;gap:var(--wb-space-2);box-sizing:border-box;width:100%;min-height:var(--wb-group-h);padding:0 var(--wb-row-pad);border-radius:var(--wb-radius-md);color:var(--wb-text-1);font:inherit;font-size:var(--wb-font-group);line-height:var(--wb-line-group);font-weight:var(--fw-medium);text-align:left;cursor:pointer;scroll-margin-top:var(--wb-hit);background:0 0;border:0;margin:0;display:flex;position:relative}@media (hover:hover){.SPgITW_wb-group:hover{background:var(--wb-hover-bg)}}.SPgITW_wb-group:active{background:var(--wb-active-bg)}.SPgITW_wb-group[data-wb-tone=danger]{color:var(--wb-bad)}.SPgITW_wb-group-title{white-space:nowrap;text-overflow:ellipsis;flex:1;min-width:0;overflow:hidden}.SPgITW_wb-group-summary{max-width:60%;color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);font-weight:var(--fw-regular);text-overflow:ellipsis;white-space:nowrap;flex:none;overflow:hidden}.SPgITW_wb-group-alert{flex:none;display:inline-flex}.SPgITW_wb-group-summary-inner{align-items:center;gap:var(--wb-space-2);display:inline-flex}.SPgITW_wb-group-chev{color:var(--wb-text-3);transition:transform var(--wb-duration) var(--wb-ease);flex:none;display:inline-flex}.SPgITW_wb-group[aria-expanded=true] .SPgITW_wb-group-chev{transform:rotate(90deg)}@media (prefers-reduced-motion:reduce){.SPgITW_wb-group-chev{transition:none}}.SPgITW_wb-group-body{transition:grid-template-rows var(--wb-duration) var(--wb-ease);grid-template-rows:0fr;display:grid}.SPgITW_wb-group-section[data-wb-open=true] .SPgITW_wb-group-body{grid-template-rows:1fr}.SPgITW_wb-group-body-inner{min-height:0;padding:0;overflow:hidden}@media (prefers-reduced-motion:reduce){.SPgITW_wb-group-body{transition:none}}.SPgITW_wb-more{box-sizing:border-box;width:100%;min-height:var(--wb-hit);padding:0 var(--wb-row-pad);color:var(--wb-text-2);font:inherit;font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);text-align:left;cursor:pointer;background:0 0;border:0;align-items:center;display:flex}@media (hover:hover){.SPgITW_wb-more:hover{background:var(--wb-hover-bg);color:var(--wb-text-1)}}.SPgITW_wb-source-glyph{color:var(--wb-text-2);flex:none;align-items:center;display:inline-flex}.SPgITW_wb-source-glyph svg,.SPgITW_wb-source-groups,.SPgITW_wb-status-groups{display:block}.SPgITW_wb-row,.SPgITW_wb-hist-row{align-items:flex-start;gap:var(--wb-space-3);box-sizing:border-box;width:100%;min-height:var(--wb-row-h);padding:var(--wb-row-pad);border-radius:var(--wb-radius-md);color:var(--wb-text-1);font:inherit;text-align:left;cursor:pointer;background:0 0;border:0;margin:0;display:flex}@media (hover:hover) and (pointer:fine){.SPgITW_wb-row:hover,.SPgITW_wb-hist-row:hover{background:var(--wb-hover-bg)}}.SPgITW_wb-row:active,.SPgITW_wb-hist-row:active{background:var(--wb-active-bg)}.SPgITW_wb-row[data-wb-row-solo=true]{align-items:center}.SPgITW_wb-row-on,.SPgITW_wb-row-on:hover{background:var(--wb-hover-bg)}.SPgITW_wb-row-main,.SPgITW_wb-hist-main{gap:var(--wb-row-title-gap);flex-direction:column;flex:1;min-width:0;display:flex}.SPgITW_wb-row-title,.SPgITW_wb-hist-title{min-width:0;font-size:var(--wb-font-row);line-height:var(--wb-line-row);font-weight:var(--fw-medium);text-overflow:ellipsis;white-space:nowrap;overflow:hidden}.SPgITW_wb-row-sub,.SPgITW_wb-hist-meta{min-width:0;color:var(--wb-text-3);font-size:var(--wb-font-meta);line-height:var(--wb-line-meta);text-overflow:ellipsis;white-space:nowrap;overflow:hidden}.SPgITW_wb-row-age{margin-top:var(--wb-space-1);color:var(--wb-text-2);font-size:var(--wb-font-meta);line-height:var(--wb-line-meta);font-variant-numeric:tabular-nums;flex:none;align-self:flex-start}.SPgITW_wb-hist{gap:var(--wb-list-gap);flex-direction:column;margin:0;padding:0;list-style:none;display:flex}.SPgITW_wb-hist-row{column-gap:var(--wb-space-3);grid-template-columns:minmax(0,1fr) auto auto;align-items:center;display:grid}.SPgITW_wb-hist-state{color:var(--wb-text-2);font-size:var(--wb-font-small);line-height:var(--wb-line-small);white-space:nowrap}.SPgITW_wb-hist-cost{color:var(--wb-text-2);font-size:var(--wb-font-small);line-height:var(--wb-line-small);font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}.SPgITW_wb-hist-all{margin-top:var(--wb-space-2);padding:var(--wb-space-2) 0;color:var(--wb-text-1);font:inherit;font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);font-weight:var(--fw-medium);cursor:pointer;background:0 0;border:0}.SPgITW_wb-hist-all:hover{color:var(--wb-text-2)}.SPgITW_wb-ov-chip,.SPgITW_wb-chip{box-sizing:border-box;padding:var(--wb-tag-pad) var(--wb-space-2);border:var(--wb-hairline) solid var(--wb-line-1);border-radius:var(--wb-pill);color:var(--wb-text-2);font-size:var(--wb-font-tag);line-height:var(--wb-line-tag);font-weight:var(--fw-medium);white-space:nowrap;align-items:center;display:inline-flex}.SPgITW_wb-ov-chip[data-role=done]{color:var(--wb-ok)}.SPgITW_wb-ov-chip[data-role=fail]{color:var(--wb-bad)}.SPgITW_wb-ov-chip[data-role=partial],.SPgITW_wb-ov-chip[data-role=wait]{color:var(--wb-warn)}.SPgITW_wb-card{box-sizing:border-box;padding:var(--wb-card-pad);border:var(--wb-hairline) solid var(--wb-surface-raised-border);border-radius:var(--wb-radius-lg);background:var(--wb-surface-raised-bg);box-shadow:var(--wb-surface-raised-shadow)}.SPgITW_wb-notice{margin:0 0 var(--wb-space-1);color:var(--wb-text-2);font-size:var(--wb-font-small);line-height:var(--wb-line-small);overflow-wrap:anywhere}.SPgITW_wb-notice-bad{color:var(--wb-text-1);font-weight:var(--fw-medium)}.SPgITW_wb-notices{margin:0 calc(var(--wb-row-pad) * -1) var(--wb-space-4);padding:var(--wb-space-4) var(--wb-row-pad) 0}.SPgITW_wb-notices .SPgITW_wb-notice{padding:var(--wb-space-3) var(--wb-space-4);border:var(--wb-hairline) solid color-mix(in srgb, var(--wb-warn) 40%, transparent);border-radius:var(--wb-radius-lg);background:var(--wb-warn-soft);color:var(--wb-text-1);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);margin:0}.SPgITW_wb-overlay{z-index:1000;padding:max(var(--wb-modal-inset), var(--dsh-frame-overlay-top,var(--wb-modal-inset))) var(--wb-modal-inset);justify-content:center;align-items:center;display:flex;position:fixed;inset:0}.SPgITW_wb-scrim{background:var(--wb-scrim-bg);backdrop-filter:var(--dsw-mask-blur);position:absolute;inset:0}.SPgITW_wb-sheet{z-index:1;box-sizing:border-box;width:min(var(--wb-sheet-w), 100%);max-height:min(var(--wb-sheet-max), 100%);border-radius:var(--wb-radius-panel);background:var(--wb-surface-sheet-bg);box-shadow:var(--wb-modal-shadow);border:0;flex-direction:column;display:flex;position:relative;overflow:hidden}.SPgITW_wb-sheet-head{align-items:center;gap:var(--wb-space-2);box-sizing:border-box;min-height:var(--wb-sheet-head);padding:0 var(--wb-modal-inset);flex:none;display:flex}.SPgITW_wb-sheet-title{min-width:0;font-size:var(--fs-2xl);line-height:var(--lh-2xl);font-weight:var(--fw-semibold);text-overflow:ellipsis;white-space:nowrap;flex:1;overflow:hidden}.SPgITW_wb-sheet-close{width:var(--wb-btn-sm);height:var(--wb-btn-sm);margin-right:calc(var(--wb-space-1) * -1);border-radius:var(--wb-radius-sm);color:var(--wb-text-3);font-size:var(--fs-3xl);line-height:var(--lh-lg);cursor:pointer;background:0 0;border:0;flex:none;justify-content:center;align-items:center;padding:0;display:inline-flex}@media (hover:hover){.SPgITW_wb-sheet-close:hover{background:var(--wb-hover-bg);color:var(--wb-text-1)}}.SPgITW_wb-sheet-body{min-height:0;padding:0 var(--wb-modal-inset) var(--wb-modal-inset);font-size:var(--wb-font-body);line-height:var(--wb-line-body);scrollbar-width:none;flex:1;overflow-y:auto}.SPgITW_wb-sheet-body::-webkit-scrollbar{display:none}.SPgITW_wb-empty,.SPgITW_wb-providers-empty,.SPgITW_wb-detail-empty{box-sizing:border-box;padding:var(--wb-space-7) var(--wb-space-5);color:var(--wb-text-3);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);text-align:center}.SPgITW_wb-empty-title{color:var(--wb-text-2);font-size:var(--wb-font-body);line-height:var(--wb-line-body);font-weight:var(--fw-medium)}.SPgITW_wb-empty-body,.SPgITW_wb-empty-meta{margin-top:var(--wb-space-2);color:var(--wb-text-3);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui)}.SPgITW_wb-advice{margin:var(--wb-space-2) 0 0;color:var(--wb-text-2);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);overflow-wrap:anywhere}.SPgITW_wb-empty-link{box-sizing:border-box;height:var(--wb-hit);margin-top:var(--wb-space-4);padding:0 var(--wb-btn-pad);border:var(--wb-hairline) solid var(--wb-line-1);border-radius:var(--wb-radius-md);color:var(--wb-text-1);font:inherit;font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);font-weight:var(--fw-medium);cursor:pointer;background:0 0;justify-content:center;align-items:center;display:inline-flex}@media (hover:hover){.SPgITW_wb-empty-link:hover{background:var(--wb-hover-bg)}}.SPgITW_wb-empty-glyph{margin-bottom:var(--wb-space-2);color:var(--wb-text-3);display:inline-flex}.SPgITW_wb-detail-empty{justify-content:center;align-items:center;height:100%;display:flex}.SPgITW_wb-queue-body{padding:0 0 var(--wb-space-6)}@media (width<=767px){.SPgITW_wb-queue-body{padding-bottom:calc(var(--wb-safe-bottom) + env(safe-area-inset-bottom))}}.SPgITW_wb-tabs+.SPgITW_wb-main{margin-top:var(--wb-space-4)}.SPgITW_wb-groupby{gap:var(--wb-space-3);margin:0 calc(var(--wb-row-pad) * -1) var(--wb-space-2);padding:0 var(--wb-row-pad);flex-wrap:wrap;display:flex}.SPgITW_wb-groupby-btn{box-sizing:border-box;height:var(--wb-btn-sm);padding:0 var(--wb-btn-sm-pad);border-radius:var(--wb-radius-sm);color:var(--wb-text-3);font:inherit;font-size:var(--wb-font-body);line-height:var(--wb-line-body);cursor:pointer;background:0 0;border:0}@media (hover:hover){.SPgITW_wb-groupby-btn:hover{background:var(--wb-hover-bg)}}.SPgITW_wb-groupby-on{background:var(--wb-hover-bg);color:var(--wb-text-1)}.SPgITW_wb-headline{align-items:baseline;gap:var(--wb-space-2);min-width:0;margin:0 calc(var(--wb-row-pad) * -1);padding:var(--wb-space-2) var(--wb-row-pad);border-bottom:var(--wb-hairline) solid var(--wb-rule);display:flex}.SPgITW_wb-headline[data-wb-tone=low] .SPgITW_wb-headline-value{color:var(--wb-alert)}.SPgITW_wb-headline[data-wb-tone=stale] .SPgITW_wb-headline-value{color:var(--wb-warn)}.SPgITW_wb-headline[data-wb-tone=ok] .SPgITW_wb-headline-value{color:var(--wb-ok)}.SPgITW_wb-headline-value{font-size:var(--wb-font-meta);line-height:var(--wb-line-meta);font-weight:var(--fw-semibold);font-variant-numeric:tabular-nums;flex:none}.SPgITW_wb-headline-sub{min-width:0;color:var(--wb-text-3);font-size:var(--wb-font-meta);line-height:var(--wb-line-meta);text-overflow:ellipsis;white-space:nowrap;overflow:hidden}.SPgITW_wb-providers{margin-inline:calc(var(--wb-row-pad) * -1);padding:0 var(--wb-row-pad) var(--wb-space-6);display:block}.SPgITW_wb-providers-error{margin:0 0 var(--wb-space-4);padding:var(--wb-space-3) var(--wb-space-4);border:var(--wb-hairline) solid color-mix(in srgb, var(--wb-warn) 40%, transparent);border-radius:var(--wb-radius-lg);background:var(--wb-warn-soft);color:var(--wb-text-1);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui)}.SPgITW_wb-providers-error .SPgITW_wb-advice{margin-top:var(--wb-space-1);color:var(--wb-text-1)}.SPgITW_wb-providers-error .SPgITW_wb-empty-link{margin-top:var(--wb-space-2)}.SPgITW_wb-prov{gap:var(--wb-space-1);box-sizing:border-box;width:100%;padding:var(--wb-space-3) 0;border-bottom:var(--wb-hairline) solid var(--wb-rule);color:var(--wb-text-1);flex-direction:column;display:flex}.SPgITW_wb-prov:last-child{border-bottom:0}.SPgITW_wb-prov-line{align-items:baseline;gap:var(--wb-space-2);flex-wrap:wrap;min-width:0;display:flex}.SPgITW_wb-prov-glyph{width:var(--wb-icon);height:var(--wb-icon);color:var(--wb-text-3);flex:none;justify-content:center;align-items:center;display:inline-flex}.SPgITW_wb-prov-glyph svg{display:block}.SPgITW_wb-prov-name{min-width:0;font-size:var(--wb-font-row);line-height:var(--wb-line-row);font-weight:var(--fw-medium);overflow-wrap:anywhere;flex:auto}.SPgITW_wb-prov-metrics{justify-content:flex-end;align-items:baseline;gap:var(--wb-space-2);flex-wrap:wrap;flex:none;max-width:100%;margin-left:auto;display:flex}.SPgITW_wb-prov-pin{width:var(--wb-icon-btn);height:var(--wb-icon-btn);border-radius:var(--wb-radius-sm);color:var(--wb-text-3);font-size:var(--wb-font-ui);line-height:var(--lh-1);cursor:pointer;background:0 0;border:0;flex:none;justify-content:center;align-items:center;margin:0;padding:0;display:inline-flex}@media (hover:hover){.SPgITW_wb-prov-pin:hover{background:var(--wb-hover-bg);color:var(--wb-text-1)}}.SPgITW_wb-prov-pin-on{color:var(--wb-warn)}.SPgITW_wb-prov-primary{color:var(--wb-text-1);font-size:var(--wb-font-row);line-height:var(--wb-line-row);font-weight:var(--fw-medium);font-variant-numeric:tabular-nums;white-space:nowrap;flex:none}.SPgITW_wb-prov-secondary{color:var(--wb-text-2);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);font-variant-numeric:tabular-nums;white-space:nowrap;flex:none}.SPgITW_wb-prov-meta{justify-content:space-between;align-items:center;gap:var(--wb-space-3);min-width:0;color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);font-variant-numeric:tabular-nums;display:flex}.SPgITW_wb-prov-stale{margin-right:var(--wb-space-1);color:var(--wb-warn);flex:none}.SPgITW_wb-prov-left,.SPgITW_wb-prov-right{text-overflow:ellipsis;white-space:nowrap;min-width:0;overflow:hidden}.SPgITW_wb-prov-right{text-align:right;flex:none;margin-left:auto}.SPgITW_wb-prov-note{margin-top:var(--wb-space-1);color:var(--wb-text-2);font-size:var(--wb-font-small);line-height:var(--wb-line-small);overflow-wrap:anywhere}.SPgITW_wb-prov-track{width:100%;height:var(--wb-track-h);margin-top:var(--wb-space-1);border-radius:var(--wb-pill);background:var(--wb-rule);overflow:hidden}.SPgITW_wb-prov-fill{border-radius:var(--wb-pill);background:var(--wb-ok);height:100%;display:block}.SPgITW_wb-prov-fill[data-role=warn],.SPgITW_wb-prov-fill[data-role=stale]{background:var(--wb-warn)}.SPgITW_wb-prov-fill[data-role=alert]{background:var(--wb-alert)}.SPgITW_wb-prov-primary[data-wb-tone=alert],.SPgITW_wb-prov-secondary[data-wb-tone=alert]{color:var(--wb-alert)}.SPgITW_wb-prov-primary[data-wb-tone=warn],.SPgITW_wb-prov-secondary[data-wb-tone=warn]{color:var(--wb-warn)}.SPgITW_wb-prov-primary[data-wb-tone=ok]{color:var(--wb-ok)}.SPgITW_wb-prov-primary[data-wb-tone=stale]{color:var(--wb-warn)}.SPgITW_wb-prov-primary[data-wb-tone=none]{color:var(--wb-text-3)}[class*=settingsArea]{border-top:var(--wb-hairline) solid var(--wb-rule);padding-top:var(--wb-space-2)}.SPgITW_wb-ov{margin-inline:calc(var(--wb-row-pad) * -1);padding:0 var(--wb-row-pad) var(--wb-space-6)}.SPgITW_wb-ov-group{border-bottom:var(--wb-hairline) solid var(--wb-rule)}.SPgITW_wb-ov-group .SPgITW_wb-group{padding-inline:0}.SPgITW_wb-ov-group .SPgITW_wb-group-body-inner{padding:0}.SPgITW_wb-ov-row{justify-content:space-between;align-items:center;gap:var(--wb-space-3);box-sizing:border-box;min-height:var(--wb-hit);padding:var(--wb-space-2) 0;border-bottom:var(--wb-hairline) solid var(--wb-rule);flex-wrap:wrap;display:flex}.SPgITW_wb-ov-label{min-width:0;color:var(--wb-text-2);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);flex:1}.SPgITW_wb-ov-value{justify-content:flex-end;align-items:center;gap:var(--wb-space-1);min-width:0;max-width:100%;color:var(--wb-text-1);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);font-variant-numeric:tabular-nums;flex-wrap:wrap;flex:0 auto;display:flex}.SPgITW_wb-ov-muted{color:var(--wb-text-3)}.SPgITW_wb-ov-alert{color:var(--wb-alert);font-weight:var(--fw-semibold)}.SPgITW_wb-ov-quiet{color:var(--wb-text-3)}.SPgITW_wb-ov-check{margin-left:var(--wb-space-1);color:var(--wb-ok)}.SPgITW_wb-stats-hero{margin-top:var(--wb-space-4);padding:var(--wb-space-5);background:linear-gradient(180deg, color-mix(in srgb, var(--wb-ok) 7%, var(--wb-surface-raised-bg)), var(--wb-surface-raised-bg))}.SPgITW_wb-stats-hero-head{justify-content:space-between;align-items:flex-start;gap:var(--wb-space-4);display:flex}.SPgITW_wb-stats-hero-copy{min-width:0}.SPgITW_wb-stats-eyebrow{color:var(--wb-text-3);font-size:var(--wb-font-label);line-height:var(--wb-line-label);font-weight:var(--fw-semibold);letter-spacing:var(--ls-caps)}.SPgITW_wb-stats-hero-caption{margin-top:var(--wb-space-1);color:var(--wb-text-1);font-size:var(--wb-font-body);line-height:var(--wb-line-body);font-weight:var(--fw-medium);font-variant-numeric:tabular-nums}.SPgITW_wb-stats-legend{gap:var(--wb-space-2) var(--wb-space-4);margin-top:var(--wb-space-3);flex-wrap:wrap;display:flex}.SPgITW_wb-stats-key{align-items:center;gap:var(--wb-space-1);color:var(--wb-text-2);font-size:var(--wb-font-small);line-height:var(--wb-line-small);display:inline-flex}.SPgITW_wb-stats-key-label{color:var(--wb-text-2)}.SPgITW_wb-stats-key-value{color:var(--wb-text-1);font-variant-numeric:tabular-nums;font-weight:var(--fw-medium)}.SPgITW_wb-stats-dot{width:var(--wb-dot-lg);height:var(--wb-dot-lg);border-radius:var(--wb-space-1);background:var(--wb-text-3);flex:none}.SPgITW_wb-stats-dot-done,.SPgITW_wb-stats-seg-done{background:var(--wb-ok)}.SPgITW_wb-stats-dot-partial,.SPgITW_wb-stats-seg-partial{background:var(--wb-warn)}.SPgITW_wb-stats-dot-unfinished,.SPgITW_wb-stats-seg-unfinished{background:var(--wb-bad)}.SPgITW_wb-stats-dot-live,.SPgITW_wb-stats-seg-live{background:var(--wb-text-3)}.SPgITW_wb-stats-ring{width:var(--wb-ring-size);height:var(--wb-ring-size);flex:none;position:relative}.SPgITW_wb-stats-ring svg{width:100%;height:100%;display:block}.SPgITW_wb-stats-ring-value{color:var(--wb-text-1);font-size:var(--wb-font-metric);line-height:var(--wb-line-metric);font-weight:var(--fw-medium);font-variant-numeric:tabular-nums;justify-content:center;align-items:center;display:flex;position:absolute;inset:0}.SPgITW_wb-stats-seg{gap:var(--wb-row-title-gap);height:var(--wb-seg-h);margin-top:var(--wb-space-4);border-radius:var(--wb-pill);background:var(--wb-rule);display:flex;overflow:hidden}.SPgITW_wb-stats-seg-fill{height:100%;min-width:var(--wb-row-title-gap);display:block}.SPgITW_wb-ov-metrics{margin-top:var(--wb-space-4);padding-top:var(--wb-space-4);border-top:var(--wb-hairline) solid var(--wb-rule);grid-template-columns:repeat(3,minmax(0,1fr));gap:0;display:grid}.SPgITW_wb-ov-metric{gap:var(--wb-space-1);min-width:0;padding-left:var(--wb-space-4);border-left:var(--wb-hairline) solid var(--wb-rule);flex-direction:column;display:flex}.SPgITW_wb-ov-metric:first-child{border-left:0;padding-left:0}.SPgITW_wb-ov-metric-label{color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);text-overflow:ellipsis;white-space:nowrap;overflow:hidden}.SPgITW_wb-ov-metric-value{color:var(--wb-text-1);font-size:var(--wb-font-metric);line-height:var(--wb-line-metric);font-weight:var(--fw-medium);font-variant-numeric:tabular-nums;text-overflow:ellipsis;white-space:nowrap;overflow:hidden}.SPgITW_wb-ov-cost-note{margin:var(--wb-space-2) 0 0;color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);text-align:right}.SPgITW_wb-stats-chart-card{margin-top:var(--wb-space-4);padding:var(--wb-space-5)}.SPgITW_wb-stats-card-head{justify-content:space-between;align-items:flex-start;gap:var(--wb-space-3);margin-bottom:var(--wb-space-3);display:flex}.SPgITW_wb-stats-card-copy{min-width:0}.SPgITW_wb-stats-card-title{color:var(--wb-text-1);font-size:var(--wb-font-section);line-height:var(--wb-line-section);font-weight:var(--fw-medium);margin:0}.SPgITW_wb-stats-card-sub{margin:var(--wb-space-1) 0 0;color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small)}.SPgITW_wb-stats-chart-wrap{width:100%;margin-top:var(--wb-space-2)}.SPgITW_wb-stats-chart-svg{width:100%;height:auto;display:block;overflow:visible}.SPgITW_wb-stats-chart-svg text{fill:var(--wb-text-3);font-family:var(--wb-font-family);font-size:var(--fs-micro)}.SPgITW_wb-stats-chart-xaxis{margin-top:var(--wb-space-1);gap:0;display:grid}.SPgITW_wb-stats-chart-xlabel{color:var(--wb-text-3);font-size:var(--wb-font-label);line-height:var(--wb-line-label);text-align:center;white-space:nowrap;overflow:hidden}@media (width<=767px){.SPgITW_wb-stats-chart-ytext{display:none}}.SPgITW_wb-stats-chart-grid{stroke:var(--wb-rule);stroke-dasharray:2 4}.SPgITW_wb-stats-chart-today{fill:var(--wb-hover-bg)}.SPgITW_wb-stats-chart-bar{transition:opacity var(--wb-duration) var(--wb-ease)}@media (hover:hover){.SPgITW_wb-stats-chart-bar:hover{opacity:.82}}.SPgITW_wb-stats-chart-legend{gap:var(--wb-space-2) var(--wb-space-4);margin-top:var(--wb-space-2);flex-wrap:wrap;display:flex}.SPgITW_wb-stats-chart-legend-item{align-items:center;gap:var(--wb-space-1);min-width:0;color:var(--wb-text-2);font-size:var(--wb-font-small);line-height:var(--wb-line-small);display:inline-flex}.SPgITW_wb-stats-chart-swatch{width:var(--wb-dot-lg);height:var(--wb-dot-lg);border-radius:var(--wb-space-1);flex:none}.SPgITW_wb-stats-chart-legend-label{color:var(--wb-text-2)}.SPgITW_wb-stats-chart-legend-value{color:var(--wb-text-1);font-variant-numeric:tabular-nums;font-weight:var(--fw-medium)}.SPgITW_wb-stats-chart-note{margin-top:var(--wb-space-2);color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small)}.SPgITW_wb-stats-chart-empty .SPgITW_wb-ov-note{margin-top:var(--wb-space-2)}.SPgITW_wb-stats-agents{margin-top:var(--wb-space-4);padding:var(--wb-space-5)}.SPgITW_wb-stats-agent{padding:var(--wb-space-3) 0;border-bottom:var(--wb-hairline) solid var(--wb-rule)}.SPgITW_wb-stats-agent:last-child{border-bottom:0;padding-bottom:0}.SPgITW_wb-stats-agent-head{justify-content:space-between;align-items:baseline;gap:var(--wb-space-3);min-width:0;display:flex}.SPgITW_wb-stats-agent-name{align-items:center;gap:var(--wb-space-2);min-width:0;color:var(--wb-text-1);font-size:var(--wb-font-row);line-height:var(--wb-line-row);font-weight:var(--fw-medium);display:flex}.SPgITW_wb-stats-agent-label{text-overflow:ellipsis;white-space:nowrap;min-width:0;overflow:hidden}.SPgITW_wb-stats-agent-numbers{color:var(--wb-text-2);font-size:var(--wb-font-small);line-height:var(--wb-line-small);font-variant-numeric:tabular-nums;text-align:right;flex:none}.SPgITW_wb-stats-agent .SPgITW_wb-stats-seg{margin-top:var(--wb-space-2);height:var(--wb-space-1)}.SPgITW_wb-stats-agent-foot{justify-content:space-between;align-items:baseline;gap:var(--wb-space-3);margin-top:var(--wb-space-1);color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);font-variant-numeric:tabular-nums;display:flex}.SPgITW_wb-stats-body{padding-top:0}.SPgITW_wb-stats-body .SPgITW_tq-stats-foot{margin:var(--wb-space-4) 0 0;color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);padding:0}.SPgITW_wb-ov-body{padding:var(--wb-space-2) 0 0;display:block}.SPgITW_wb .SPgITW_wb-ov-body{--tq-main-inset:0}.SPgITW_wb-ov-body .SPgITW_tq-patrol-kpis{margin-left:0;margin-right:0}.SPgITW_wb-ov-body .SPgITW_tq-stats-chart-wrap,.SPgITW_wb-ov-body .SPgITW_tq-stats-row{width:100%;margin-left:0}.SPgITW_wb-ov-body .SPgITW_tq-stats-chart-sec .SPgITW_tq-d-sec-title,.SPgITW_wb-ov-body .SPgITW_tq-stats-chart-sub{margin-left:0}.SPgITW_wb-ov-sec{margin-top:var(--wb-space-5);padding:0}.SPgITW_wb-ov-sec-head{justify-content:space-between;align-items:baseline;gap:var(--wb-space-2);min-width:0;display:flex}.SPgITW_wb-ov-sec-title{color:var(--wb-text-1);font-size:var(--wb-font-section);line-height:var(--wb-line-section);font-weight:var(--fw-medium);margin:0}.SPgITW_wb-ov-sec-count{min-width:0;color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);text-overflow:ellipsis;white-space:nowrap;overflow:hidden}.SPgITW_wb-ov-note{margin:var(--wb-space-2) 0 0;color:var(--wb-text-3);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);overflow-wrap:anywhere;hyphens:none}.SPgITW_wb-patrol-rotation{margin-top:var(--wb-space-2);padding:var(--wb-space-4)}.SPgITW_wb-patrol-row{align-items:flex-start;gap:var(--wb-space-3);padding:var(--wb-space-2) 0;border-bottom:var(--wb-hairline) solid var(--wb-rule);display:flex}.SPgITW_wb-patrol-row:first-child{padding-top:0}.SPgITW_wb-patrol-row:last-child{border-bottom:0;padding-bottom:0}.SPgITW_wb-patrol-label{min-width:var(--wb-hit);color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);flex:none}.SPgITW_wb-patrol-model{align-items:center;gap:var(--wb-space-2);min-width:0;color:var(--wb-text-1);font-size:var(--wb-font-body);line-height:var(--wb-line-body);font-weight:var(--fw-medium);display:inline-flex}.SPgITW_wb-patrol-model-text{text-overflow:ellipsis;white-space:nowrap;min-width:0;overflow:hidden}.SPgITW_wb-patrol-task{min-width:0;color:var(--wb-text-3);font-family:var(--wb-font-mono);font-size:var(--wb-font-label);line-height:var(--wb-line-label);text-overflow:ellipsis;white-space:nowrap;overflow:hidden}.SPgITW_wb-patrol-quiet{color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small)}.SPgITW_wb-patrol-pool-row{flex-wrap:wrap}.SPgITW_wb-patrol-pool{gap:var(--wb-space-1);flex-wrap:wrap;min-width:0;display:flex}.SPgITW_wb-patrol-pool-name{color:inherit}.SPgITW_wb-patrol-pool-chip{align-items:center;gap:var(--wb-space-1);height:var(--wb-btn-sm);padding:0 var(--wb-space-2);border:var(--wb-hairline) solid var(--wb-line-1);border-radius:var(--wb-pill);color:var(--wb-text-2);font-size:var(--wb-font-small);line-height:var(--wb-line-small);white-space:nowrap;display:inline-flex}.SPgITW_wb-patrol-pool-current{border-color:var(--wb-line-2);background:var(--wb-inset-bg);color:var(--wb-text-1)}.SPgITW_wb-patrol-pool-next{border-style:dashed}.SPgITW_wb-patrol-badge{color:var(--wb-text-3);font-size:var(--wb-font-tag);line-height:var(--wb-line-tag)}.SPgITW_wb-ov-round-main{flex-direction:column;gap:0;min-width:0;display:flex}.SPgITW_wb-ov-round-model{color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);text-overflow:ellipsis;white-space:nowrap;overflow:hidden}.SPgITW_tq-cov-model{color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);overflow-wrap:anywhere}.SPgITW_wb-ov-rounds{margin:0;padding:0;list-style:none}.SPgITW_wb-ov-round{column-gap:var(--wb-space-3);padding:var(--wb-space-2) 0;border-bottom:var(--wb-hairline) solid var(--wb-rule);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);overflow-wrap:anywhere;hyphens:none;grid-template-columns:minmax(0,1fr) auto auto auto;align-items:baseline;display:grid}.SPgITW_wb-ov-round:last-child{border-bottom:0}.SPgITW_wb-ov-round-name{min-width:0;color:var(--wb-text-1);text-overflow:ellipsis;white-space:nowrap;overflow:hidden}.SPgITW_wb-ov-round-state{align-items:center;gap:var(--wb-space-1);color:var(--wb-text-2);white-space:nowrap;display:inline-flex}.SPgITW_wb-ov-round-state[data-role=fail]{color:var(--wb-bad)}.SPgITW_wb-ov-round-state[data-role=partial]{color:var(--wb-warn)}.SPgITW_wb-ov-round-when,.SPgITW_wb-ov-round-took{color:var(--wb-text-3);text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}.SPgITW_wb-ov-foot{margin:var(--wb-space-4) 0 0;color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);overflow-wrap:anywhere;padding:0}.SPgITW_wb-ov-foot-bad{color:var(--wb-warn)}.SPgITW_wb-layer-head{justify-content:space-between;align-items:flex-start;gap:var(--wb-space-4);padding:var(--wb-space-4) 0 var(--wb-space-1);display:flex}.SPgITW_wb-layer-copy{min-width:0}.SPgITW_wb-layer-title{color:var(--wb-text-1);font-size:var(--wb-font-title);line-height:var(--wb-line-title);font-weight:var(--fw-medium);margin:0}.SPgITW_wb-layer-sub{margin:var(--wb-space-1) 0 0;color:var(--wb-text-2);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui)}.SPgITW_wb-layer-head .SPgITW_wb-chip{margin-top:var(--wb-space-1);flex:none}.SPgITW_wb-hist-meta{height:var(--wb-line-meta)}.SPgITW_wb-hist-wrap{padding:0 0 var(--wb-space-6)}.SPgITW_wb-hist-summary{margin:var(--wb-space-4) 0 0;padding:var(--wb-space-5);background:linear-gradient(180deg, color-mix(in srgb, var(--wb-accent) 4%, var(--wb-surface-raised-bg)), var(--wb-surface-raised-bg))}.SPgITW_wb-hist-summary-head{justify-content:space-between;align-items:flex-start;gap:var(--wb-space-4);display:flex}.SPgITW_wb-hist-summary-copy{min-width:0}.SPgITW_wb-hist-summary-value{margin-top:var(--wb-space-1);color:var(--wb-text-1);font-size:var(--wb-font-title);line-height:var(--wb-line-title);font-weight:var(--fw-medium);font-variant-numeric:tabular-nums}.SPgITW_wb-hist-summary-cost{align-items:flex-end;gap:var(--wb-space-1);text-align:right;flex-direction:column;flex:none;display:flex}.SPgITW_wb-hist-summary-label{color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small)}.SPgITW_wb-hist-summary-total{color:var(--wb-text-1);font-size:var(--wb-font-title);line-height:var(--wb-line-title);font-weight:var(--fw-medium);font-variant-numeric:tabular-nums}.SPgITW_wb-hist-summary .SPgITW_wb-stats-seg{margin-top:var(--wb-space-4)}.SPgITW_wb-hist-summary .SPgITW_wb-stats-legend{margin-top:var(--wb-space-3)}.SPgITW_wb-hist-group{margin-top:var(--wb-space-5)}.SPgITW_wb-hist-day{justify-content:space-between;align-items:baseline;gap:var(--wb-space-2);padding:0 var(--wb-row-pad) var(--wb-space-1);color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);font-weight:var(--fw-semibold);letter-spacing:var(--ls-caps);margin:0;display:flex}.SPgITW_wb-hist-day-label{min-width:0}.SPgITW_wb-hist-day-count{color:var(--wb-text-3);font-weight:var(--fw-regular);font-variant-numeric:tabular-nums;letter-spacing:var(--ls-normal)}.SPgITW_wb-hist-state{align-items:center;gap:var(--wb-space-1);height:var(--wb-line-meta);vertical-align:top;color:var(--wb-text-2);display:inline-flex}.SPgITW_wb-hist-dot{width:var(--wb-dot);height:var(--wb-dot);border-radius:var(--wb-pill);background:var(--wb-text-3);flex:none}.SPgITW_wb-hist-state[data-role=done]{color:var(--wb-ok)}.SPgITW_wb-hist-state[data-role=done] .SPgITW_wb-hist-dot{background:var(--wb-ok)}.SPgITW_wb-hist-state[data-role=partial]{color:var(--wb-warn)}.SPgITW_wb-hist-state[data-role=partial] .SPgITW_wb-hist-dot{background:var(--wb-warn)}.SPgITW_wb-hist-state[data-role=fail]{color:var(--wb-bad)}.SPgITW_wb-hist-state[data-role=fail] .SPgITW_wb-hist-dot{background:var(--wb-bad)}.SPgITW_wb-hist-sep{margin:0 var(--wb-space-1);color:var(--wb-text-3)}.SPgITW_wb-hist-agent{color:var(--wb-text-3)}.SPgITW_wb-hist-side{align-items:center;gap:var(--wb-space-2);flex:none;margin-left:auto;display:flex}.SPgITW_wb-hist-cost{color:var(--wb-text-1);font-size:var(--wb-font-small);line-height:var(--wb-line-small);font-weight:var(--fw-medium);font-variant-numeric:tabular-nums}.SPgITW_wb-hist-chev{color:var(--wb-text-3);display:inline-flex}.SPgITW_wb-hist-foot{padding:var(--wb-space-5) var(--wb-row-pad) var(--wb-scroll-bottom)}.SPgITW_wb-hist-all{align-items:center;gap:var(--wb-space-1);box-sizing:border-box;height:var(--wb-btn-h);margin-top:var(--wb-space-3);padding:0 var(--wb-btn-pad);border:var(--wb-hairline) solid var(--wb-line-1);border-radius:var(--wb-radius-md);color:var(--wb-text-1);font:inherit;font-size:var(--wb-font-body);line-height:var(--wb-line-body);font-weight:var(--fw-medium);cursor:pointer;background:0 0;display:inline-flex}@media (hover:hover){.SPgITW_wb-hist-all:hover{background:var(--wb-hover-bg)}}.SPgITW_wb-hist-all-chev{color:var(--wb-text-3)}.SPgITW_wb-returnbar{padding-top:var(--wb-page-top);flex:none;align-items:center;display:flex}.SPgITW_wb-back{align-items:center;gap:var(--wb-space-1);min-height:var(--wb-icon-btn);padding:0 var(--wb-space-2) 0 0;border-radius:var(--wb-radius-sm);color:var(--wb-text-3);font:inherit;font-size:var(--wb-font-small);line-height:var(--wb-line-small);cursor:pointer;background:0 0;border:0;margin:0;display:inline-flex}@media (hover:hover){.SPgITW_wb-back:hover{color:var(--wb-text-1)}}.SPgITW_wb-back-chev{margin-top:calc(var(--wb-space-1) * -.5);font-size:var(--fs-lg);line-height:var(--lh-lg)}.SPgITW_wb-detail,.SPgITW_wb-detail-tq{flex-direction:column;flex:1;min-height:0;display:flex}.SPgITW_wb-detail-tq>.SPgITW_tq-detail{flex:1;min-height:0}.SPgITW_wb .SPgITW_tq-detail{min-height:0;color:var(--wb-text-1);flex-direction:column;flex:1;display:flex}.SPgITW_wb .SPgITW_tq-d-scroll{min-height:0;padding:0 0 var(--wb-scroll-bottom);scroll-padding-block:var(--wb-space-3);scrollbar-width:none;flex:1;padding-inline:0;overflow-y:auto;container-type:inline-size}.SPgITW_wb-grid .SPgITW_wb-pane .SPgITW_tq-d-scroll{padding-inline:var(--wb-space-6)}.SPgITW_wb .SPgITW_tq-d-scroll::-webkit-scrollbar{width:0;height:0}.SPgITW_wb .SPgITW_tq-d-sec{margin-top:var(--wb-space-7)}.SPgITW_wb .SPgITW_tq-d-sec:first-child{margin-top:0}.SPgITW_wb [data-tq-section=view]{margin-top:var(--wb-space-4)}.SPgITW_wb .SPgITW_tq-d-sec>:is(.SPgITW_tq-actions,.SPgITW_tq-brief,.SPgITW_tq-log,.SPgITW_tq-d-summary,.SPgITW_tq-empty,.SPgITW_tq-note,.SPgITW_tq-fold),.SPgITW_wb .SPgITW_tq-fold{margin-left:0}.SPgITW_wb .SPgITW_tq-fold-pill{margin:0}.SPgITW_wb .SPgITW_tq-fold-pill>.SPgITW_tq-fold-summary{align-items:center;gap:var(--wb-space-2);box-sizing:border-box;width:100%;min-height:var(--wb-hit);padding:0 var(--wb-row-pad);border-radius:var(--wb-radius-md);color:var(--wb-text-2);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);white-space:normal;background:0 0;border:0;display:flex}@media (hover:hover){.SPgITW_wb .SPgITW_tq-fold-pill>.SPgITW_tq-fold-summary:hover{background:var(--wb-hover-bg)}}.SPgITW_wb .SPgITW_tq-fold-pill>.SPgITW_tq-fold-summary:active{background:var(--wb-active-bg);transform:none}.SPgITW_wb .SPgITW_tq-fold-pill>.SPgITW_tq-fold-summary>.SPgITW_tq-fold-chev{margin-top:0}.SPgITW_wb .SPgITW_tq-fold-pill>.SPgITW_tq-fold-summary:focus-visible{outline:var(--wb-focus-ring) solid var(--wb-focus);outline-offset:var(--wb-ring-inset)}.SPgITW_wb .SPgITW_tq-fold-body,.SPgITW_wb .SPgITW_tq-fold-body>.SPgITW_tq-log,.SPgITW_wb .SPgITW_tq-fold-body{margin-left:0}.SPgITW_wb .SPgITW_tq-d-sec-title{margin:0 0 var(--wb-space-2);color:var(--wb-text-1);font-size:var(--wb-font-section);line-height:var(--wb-line-section);font-weight:var(--fw-medium);margin-inline:0}.SPgITW_wb .SPgITW_tq-d-name{min-width:0;color:var(--wb-text-1);font-size:var(--wb-font-title);line-height:var(--wb-line-title);font-weight:var(--fw-medium);overflow-wrap:anywhere;flex:1;grid-area:1/1/2/2;margin:0}.SPgITW_wb .SPgITW_tq-d-summary{padding:var(--wb-card-pad);border:var(--wb-hairline) solid var(--wb-surface-raised-border);border-radius:var(--wb-radius-lg);background:var(--wb-surface-raised-bg);color:var(--wb-text-1);font-size:var(--wb-font-body);line-height:var(--wb-line-body);overflow-wrap:anywhere;margin:0}.SPgITW_wb .SPgITW_tq-d-summary p{margin:0 0 var(--wb-space-2)}.SPgITW_wb .SPgITW_tq-d-summary p:last-child{margin-bottom:0}.SPgITW_wb .SPgITW_tq-d-summary ul,.SPgITW_wb .SPgITW_tq-d-summary ol{margin:var(--wb-space-1) 0 var(--wb-space-2);padding-left:var(--wb-space-5)}.SPgITW_wb .SPgITW_tq-d-summary li{margin:var(--wb-space-1) 0}.SPgITW_wb-card-foot{margin-top:var(--wb-space-3);padding-top:var(--wb-space-3);border-top:var(--wb-hairline) solid var(--wb-rule);justify-content:flex-end;display:flex}.SPgITW_wb .SPgITW_wb-card-foot .SPgITW_tq-pill[data-tq-kind=view]{color:var(--wb-text-2);background:0 0;border-color:#0000}.SPgITW_wb .SPgITW_wb-card-foot .SPgITW_tq-pill[data-tq-kind=view]:hover{background:var(--wb-hover-bg);color:var(--wb-text-1);border-color:#0000}@media (hover:hover){.SPgITW_wb-card-foot .SPgITW_tq-pill:hover{background:var(--wb-hover-bg);color:var(--wb-text-1);border-color:#0000}}.SPgITW_wb .SPgITW_tq-d-summary code{padding:0 var(--wb-space-1);border-radius:var(--wb-radius-sm);background:var(--wb-hover-bg);font-family:var(--wb-font-mono);font-size:.92em}.SPgITW_wb .SPgITW_tq-d-status{padding-top:var(--wb-space-1);color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);overflow-wrap:anywhere;grid-area:2/2/3/-1}.SPgITW_wb .SPgITW_tq-d-k,.SPgITW_wb .SPgITW_tq-d-v,.SPgITW_wb .SPgITW_tq-d-sub,.SPgITW_wb .SPgITW_tq-d-field{font-size:var(--wb-font-ui);line-height:var(--wb-line-ui)}.SPgITW_wb .SPgITW_tq-d-field{grid-template-columns:var(--wb-field-row);column-gap:var(--wb-field-gap);padding:var(--wb-space-3) 0;border-bottom:var(--wb-hairline) solid var(--wb-rule);align-items:center;margin:0;display:grid}.SPgITW_wb .SPgITW_tq-d-field:last-child{border-bottom:0}.SPgITW_wb .SPgITW_tq-d-field>.SPgITW_tq-d-k{color:var(--wb-text-2);overflow-wrap:anywhere;grid-area:1/1/2/2;margin:0}.SPgITW_wb .SPgITW_tq-d-field>.SPgITW_tq-d-v{min-width:0;color:var(--wb-text-1);overflow-wrap:anywhere;grid-area:1/2/2/3;margin:0}.SPgITW_wb .SPgITW_tq-d-v{line-height:var(--wb-line-ui)}.SPgITW_wb .SPgITW_tq-d-field>.SPgITW_tq-d-sub{padding-top:var(--wb-space-1);color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);grid-area:2/2/3/-1;margin:0}.SPgITW_wb .SPgITW_tq-d-fields{gap:0;margin:0;padding:0;display:grid}.SPgITW_wb .SPgITW_tq-d-field>.SPgITW_tq-d-control{justify-content:flex-end;gap:var(--wb-space-1);flex-wrap:wrap;grid-area:1/3/2/4;display:flex}.SPgITW_wb .SPgITW_tq-d-field>.SPgITW_tq-d-control-wide{margin-top:var(--wb-space-1);grid-area:3/2/4/-1;justify-content:flex-start}.SPgITW_wb .SPgITW_tq-d-control .SPgITW_tq-pill[data-tq-kind=view]{border-color:var(--wb-line-1);color:var(--wb-text-1);background:0 0}.SPgITW_wb .SPgITW_tq-d-control .SPgITW_tq-pill[data-tq-kind=view]:hover{background:var(--wb-hover-bg)}@media (hover:hover){.SPgITW_wb .SPgITW_tq-d-control .SPgITW_tq-pill:hover{background:var(--wb-hover-bg)}}.SPgITW_wb .SPgITW_tq-d-field>.SPgITW_tq-d-after{margin-top:var(--wb-space-1);grid-area:4/2/5/-1}.SPgITW_wb .SPgITW_tq-d-lines{gap:var(--wb-space-1);flex-direction:column;display:flex}.SPgITW_wb .SPgITW_tq-d-hero{z-index:3;align-items:center;gap:var(--wb-space-3);padding:var(--wb-space-2) 0 var(--wb-space-3);background:var(--wb-surface-flat-bg);grid-template-columns:minmax(0,1fr) max-content;margin:0;display:grid;position:sticky;top:0}.SPgITW_wb .SPgITW_tq-d-hero>.SPgITW_tq-lead{width:var(--wb-icon);grid-area:1/1;justify-content:center;align-self:center;align-items:center;margin:0;display:flex}.SPgITW_wb .SPgITW_tq-d-hero>.SPgITW_tq-chip{grid-area:1/2/2/3;justify-self:end}.SPgITW_wb .SPgITW_tq-d-hero>.SPgITW_tq-d-status{grid-area:2/1/3/-1}.SPgITW_wb .SPgITW_tq-d-notice{padding:var(--wb-space-3) 0;border-top:var(--wb-hairline) solid var(--wb-rule);color:var(--wb-text-2);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);overflow-wrap:anywhere;flex:none}.SPgITW_wb .SPgITW_tq-d-notice:empty{border-top:0;padding:0}.SPgITW_wb .SPgITW_tq-d-notice[data-tq-notice=true]{color:var(--wb-text-1)}.SPgITW_wb :is(.SPgITW_tq-stats-numbers,.SPgITW_tq-stats-breakdown,.SPgITW_tq-stats-foot,.SPgITW_tq-patrol-kpi-caption,.SPgITW_tq-rhythm-sep){line-height:var(--lh-md)}.SPgITW_wb .SPgITW_tq-actions{align-items:center;gap:var(--wb-space-2);margin-top:var(--wb-space-2);flex-wrap:wrap;display:flex}.SPgITW_wb .SPgITW_tq-note{color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small)}.SPgITW_wb .SPgITW_tq-warn{color:var(--wb-warn)}.SPgITW_wb .SPgITW_tq-ok{color:var(--wb-ok)}.SPgITW_wb .SPgITW_tq-bad{color:var(--wb-bad)}.SPgITW_wb .SPgITW_tq-brief-sheet,.SPgITW_wb .SPgITW_tq-log-sheet{flex-direction:column;flex:auto;min-width:0;display:flex}.SPgITW_wb .SPgITW_tq-brief{gap:var(--wb-space-2);flex-direction:column;display:flex}.SPgITW_wb .SPgITW_tq-caption{color:var(--wb-text-2);font-size:var(--wb-font-small);line-height:var(--wb-line-small)}.SPgITW_wb .SPgITW_tq-file{justify-content:space-between;align-items:baseline;gap:var(--wb-space-2);box-sizing:border-box;width:100%;padding:var(--wb-space-3);border:var(--wb-hairline) solid var(--wb-surface-raised-border);border-radius:var(--wb-radius-md);background:var(--wb-surface-raised-bg);color:var(--wb-text-1);font:inherit;font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);text-align:left;cursor:pointer;display:flex}@media (hover:hover){.SPgITW_wb .SPgITW_tq-file:hover{background:var(--wb-hover-bg)}}.SPgITW_wb .SPgITW_tq-file-item{gap:var(--wb-space-1);flex-direction:column;min-width:0;display:flex}.SPgITW_wb .SPgITW_tq-file-label{gap:var(--wb-space-1);flex-direction:column;flex:1;min-width:0;display:flex}.SPgITW_wb .SPgITW_tq-file-name{text-overflow:ellipsis;white-space:nowrap;min-width:0;overflow:hidden}.SPgITW_wb .SPgITW_tq-file-excerpt{color:var(--wb-text-3);overflow-wrap:anywhere;white-space:normal}.SPgITW_wb .SPgITW_tq-file-full{margin:var(--wb-space-1) 0 var(--wb-space-2);align-self:flex-start}.SPgITW_wb .SPgITW_tq-chip{height:auto;min-height:var(--wb-space-5);padding:var(--wb-tag-pad) var(--wb-space-2);border:var(--wb-hairline) solid transparent;font-size:var(--wb-font-tag);line-height:var(--wb-line-tag);font-weight:var(--fw-medium)}.SPgITW_wb .SPgITW_tq-chip-text{text-overflow:ellipsis;min-width:0;overflow:hidden}.SPgITW_wb .SPgITW_tq-scale-link{color:var(--wb-text-2)}.SPgITW_wb .SPgITW_tq-fold{margin-top:var(--wb-space-2)}.SPgITW_wb .SPgITW_tq-fold-summary{justify-content:space-between;align-items:center;gap:var(--wb-space-2);padding:var(--wb-space-2) 0;color:var(--wb-text-2);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);cursor:pointer;list-style:none;display:flex}.SPgITW_wb .SPgITW_tq-fold-summary::-webkit-details-marker{display:none}.SPgITW_wb .SPgITW_tq-fold-label{min-width:0}.SPgITW_wb .SPgITW_tq-fold-chev{transition:transform var(--wb-duration) var(--wb-ease)}.SPgITW_wb .SPgITW_tq-fold[open] .SPgITW_tq-fold-chev{transform:rotate(90deg)}@media (prefers-reduced-motion:reduce){.SPgITW_wb .SPgITW_tq-fold-chev{transition:none}}.SPgITW_wb .SPgITW_tq-log{max-height:var(--wb-log-max);margin:var(--wb-space-2) 0 0;padding:var(--wb-space-3);border-radius:var(--wb-radius-md);background:var(--wb-inset-bg);color:var(--wb-text-2);font-family:var(--wb-font-mono);font-size:var(--wb-font-small);line-height:var(--wb-line-small);white-space:pre-wrap;overflow-wrap:anywhere;overflow:auto}.SPgITW_wb .SPgITW_tq-log-note{margin:0 0 var(--wb-space-2);display:block}.SPgITW_wb .SPgITW_tq-picker{gap:var(--wb-space-2);margin-top:var(--wb-space-2);padding:var(--wb-card-pad);border-radius:var(--wb-radius-md);background:var(--wb-inset-bg);flex-direction:column;display:flex}.SPgITW_wb .SPgITW_tq-picker-actions{gap:var(--wb-space-2);display:flex}.SPgITW_wb .SPgITW_tq-field{align-items:center;gap:var(--wb-space-2);color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);grid-template-columns:auto minmax(0,1fr);display:grid}.SPgITW_wb .SPgITW_tq-field select{min-width:0;height:var(--wb-btn-sm);padding:0 var(--wb-space-2);border:var(--wb-hairline) solid var(--wb-line-1);border-radius:var(--wb-radius-sm);color:var(--wb-text-2);font:inherit;font-size:var(--wb-font-ui);background:0 0}.SPgITW_wb .SPgITW_tq-timeline{margin:var(--wb-space-2) 0 0;color:var(--wb-text-2);font-size:var(--wb-font-small);line-height:var(--wb-line-small)}.SPgITW_wb .SPgITW_tq-timeline ol{margin:var(--wb-space-2) 0;padding:0;list-style:none}.SPgITW_wb .SPgITW_tq-timeline li{padding:0 0 var(--wb-space-3) var(--wb-space-3);border-left:var(--wb-hairline) solid var(--wb-line-1);overflow-wrap:anywhere}.SPgITW_wb .SPgITW_tq-timeline time{color:var(--wb-text-3);font-variant-numeric:tabular-nums;display:block}.SPgITW_wb .SPgITW_tq-timeline strong{color:var(--wb-text-1);font-weight:var(--fw-semibold);display:block}.SPgITW_wb .SPgITW_tq-tag{padding:0 var(--wb-space-2);border:var(--wb-hairline) solid var(--wb-line-1);border-radius:var(--wb-pill);color:var(--wb-text-2);font-size:var(--wb-font-tag);line-height:var(--wb-line-tag);flex:none}.SPgITW_wb .SPgITW_tq-tag[data-tq-delivered=false]{border-color:var(--wb-warn);color:var(--wb-warn)}.SPgITW_wb .SPgITW_tq-empty{padding:var(--wb-space-4) 0;color:var(--wb-text-3);font-size:var(--wb-font-ui);line-height:var(--wb-line-ui)}.SPgITW_wb .SPgITW_tq-pill{justify-content:center;align-items:center;gap:var(--wb-space-1);box-sizing:border-box;height:var(--wb-btn-sm);padding:0 var(--wb-btn-sm-pad);border:var(--wb-hairline) solid var(--wb-line-1);border-radius:var(--wb-radius-sm);color:var(--wb-text-1);font:inherit;font-size:var(--wb-font-small);line-height:var(--wb-line-small);font-weight:var(--fw-medium);white-space:nowrap;cursor:pointer;background:0 0;margin:0;display:inline-flex}@media (hover:hover){.SPgITW_wb .SPgITW_tq-pill:hover{background:var(--wb-hover-bg)}}.SPgITW_wb .SPgITW_tq-pill:disabled{opacity:.4;cursor:not-allowed}.SPgITW_wb .SPgITW_tq-pill[data-armed=true]{border-color:var(--wb-warn);color:var(--wb-warn)}.SPgITW_wb .SPgITW_tq-pill:focus-visible{outline:var(--wb-focus-ring) solid var(--wb-focus);outline-offset:var(--wb-ring-inset)}.SPgITW_wb .SPgITW_tq-pill.SPgITW_tq-danger{color:var(--wb-bad);border-color:#0000}.SPgITW_wb .SPgITW_tq-pill-glyph{flex:none}.SPgITW_wb .SPgITW_tq-danger{color:var(--wb-bad)}.SPgITW_wb .SPgITW_tq-inline{align-items:center;gap:var(--wb-space-1);display:inline-flex}.SPgITW_wb .SPgITW_tq-mark{margin-left:var(--wb-space-1);color:var(--wb-warn);font-size:var(--wb-font-small);line-height:var(--wb-line-small);align-items:center;display:inline-flex}.SPgITW_wb .SPgITW_pp-allowance,.SPgITW_wb .SPgITW_tq-d-windows{gap:var(--wb-space-1);flex-direction:column;display:flex}.SPgITW_wb .SPgITW_tq-cov{padding:0;display:block}.SPgITW_wb .SPgITW_tq-cov-block+.SPgITW_tq-cov-block{margin-top:var(--wb-space-5);padding-top:var(--wb-space-5);border-top:var(--wb-hairline) solid var(--wb-rule)}.SPgITW_wb .SPgITW_tq-cov-block:first-of-type{margin-top:var(--wb-space-2)}.SPgITW_wb .SPgITW_tq-cov-head{color:var(--wb-text-1);font-size:var(--wb-font-section);line-height:var(--wb-line-section);font-weight:var(--fw-medium);margin:0}.SPgITW_wb .SPgITW_tq-cov-note{margin:var(--wb-space-1) 0 var(--wb-space-2);color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);overflow-wrap:anywhere;hyphens:none}.SPgITW_wb .SPgITW_tq-cov-area{column-gap:var(--wb-space-2);row-gap:var(--wb-space-1);padding:var(--wb-space-2) 0;border-bottom:var(--wb-hairline) solid var(--wb-rule);grid-template-columns:minmax(0,1fr) auto;grid-template-areas:\"SPgITW_head SPgITW_head\"\"SPgITW_bar SPgITW_bar\";align-items:center;display:grid}.SPgITW_wb .SPgITW_tq-cov-area-head{justify-content:space-between;align-items:center;gap:var(--wb-space-2);grid-area:SPgITW_head;min-width:0;display:flex}.SPgITW_wb .SPgITW_tq-cov-area .SPgITW_tq-cov-bar{grid-area:SPgITW_bar;width:100%}.SPgITW_wb .SPgITW_tq-cov-lens{padding:var(--wb-space-2) 0;border-top:var(--wb-hairline) solid var(--wb-rule);display:block}.SPgITW_wb .SPgITW_tq-cov-lens:first-child{border-top:0}.SPgITW_wb .SPgITW_tq-cov-lens-head{justify-content:space-between;align-items:center;gap:var(--wb-space-2);min-width:0;display:flex}.SPgITW_wb .SPgITW_tq-cov-lens-meta{justify-content:space-between;align-items:center;gap:var(--wb-space-2);margin-top:var(--wb-space-1);color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);overflow-wrap:anywhere;display:flex}.SPgITW_wb .SPgITW_tq-cov-last{align-items:center;gap:var(--wb-space-2);flex-wrap:wrap;min-width:0;display:flex}.SPgITW_wb .SPgITW_tq-cov-foot{margin:var(--wb-space-3) 0 0;color:var(--wb-text-3);font-size:var(--wb-font-small);line-height:var(--wb-line-small);overflow-wrap:anywhere}.SPgITW_wb .SPgITW_tq-cov-clear{margin-top:var(--wb-space-2);overflow-wrap:anywhere;flex-wrap:wrap}.SPgITW_wb :is(.SPgITW_tq-d-name,.SPgITW_tq-d-status,.SPgITW_tq-d-v,.SPgITW_tq-d-sub,.SPgITW_tq-d-summary,.SPgITW_tq-file-excerpt,.SPgITW_tq-log,.SPgITW_wb-advice,.SPgITW_wb-prov-note){word-break:var(--wb-readable-word);overflow-wrap:var(--wb-readable-wrap);hyphens:none}.SPgITW_wb .SPgITW_tq-d-v.SPgITW_tq-mono{word-break:var(--wb-readable-word)}.SPgITW_wb .SPgITW_tq-file{box-sizing:border-box}@container (width<=30rem){.SPgITW_wb .SPgITW_tq-d-field{grid-template-columns:minmax(0,1fr) minmax(0,2fr)}.SPgITW_wb .SPgITW_tq-d-field>.SPgITW_tq-d-control{grid-area:3/2/4/-1;justify-content:flex-start}}.SPgITW_wb .SPgITW_wb-reading-title[data-wb-title-expanded=false]{-webkit-line-clamp:var(--wb-title-lines);-webkit-box-orient:vertical;display:-webkit-box;overflow:hidden}.SPgITW_wb .SPgITW_wb-title-toggle{min-height:var(--wb-icon-btn);color:var(--wb-text-2);font:inherit;font-size:var(--wb-font-ui);line-height:var(--wb-line-ui);cursor:pointer;background:0 0;border:0;grid-area:3/2/4/-1;justify-self:start;padding:0;text-decoration:underline}.SPgITW_wb .SPgITW_wb-reading-title[data-wb-title-identifier=true]{word-break:break-all}.SPgITW_wb :is(.SPgITW_wb-empty-title,.SPgITW_wb-empty-body,.SPgITW_wb-empty-meta){word-break:var(--wb-readable-word);overflow-wrap:var(--wb-readable-wrap)}.SPgITW_wb,.SPgITW_wb *{scrollbar-width:none}.SPgITW_wb::-webkit-scrollbar,.SPgITW_wb ::-webkit-scrollbar{display:none}@media (width>=1024px){.SPgITW_wb-page{padding-inline:var(--wb-page-pad-wide)}}@media (width>=1280px){.SPgITW_wb-page{padding-inline:var(--wb-page-pad-max)}}@media (width<=767px){.SPgITW_wb-page{padding-inline:var(--wb-page-pad-tight)}.SPgITW_wb-tabs{grid-auto-columns:minmax(0,1fr);width:100%}.SPgITW_wb-tab{height:var(--wb-tab-touch)}.SPgITW_wb-ov,.SPgITW_wb-providers,.SPgITW_wb .SPgITW_tq-d-scroll{padding-bottom:calc(var(--wb-safe-bottom) + env(safe-area-inset-bottom))}}@media (pointer:coarse){.SPgITW_wb-tab{height:var(--wb-tab-touch)}}@media (width<=1199px){.SPgITW_wb-grid{flex-direction:column;display:flex}.SPgITW_wb-queue{border-right:0}}";
const tagId = "clawock-dsh/styles.module.css";
if (typeof document !== "undefined" && document.querySelector("style[data-plugin-css=" + JSON.stringify(tagId) + "]") === null) {
	const tag = document.createElement("style");
	tag.dataset.plugin = "clawock-dsh";
	tag.dataset.pluginCss = tagId;
	tag.textContent = css;
	document.head.appendChild(tag);
}
var styles_module_css_default = {
	"al": "SPgITW_al",
	"bad": "SPgITW_bad",
	"bal-badge": "SPgITW_bal-badge",
	"bal-glyph": "SPgITW_bal-glyph",
	"bal-lead": "SPgITW_bal-lead",
	"bal-rf": "SPgITW_bal-rf",
	"bar": "SPgITW_bar",
	"bchip": "SPgITW_bchip",
	"bchip-dot": "SPgITW_bchip-dot",
	"bchip-item": "SPgITW_bchip-item",
	"bchip-name": "SPgITW_bchip-name",
	"bchip-reset": "SPgITW_bchip-reset",
	"bchip-sub": "SPgITW_bchip-sub",
	"bchip-v": "SPgITW_bchip-v",
	"bin": "SPgITW_bin",
	"bp": "SPgITW_bp",
	"bp-dot": "SPgITW_bp-dot",
	"bp-empty": "SPgITW_bp-empty",
	"bp-head": "SPgITW_bp-head",
	"bp-label": "SPgITW_bp-label",
	"bp-note": "SPgITW_bp-note",
	"bp-pin": "SPgITW_bp-pin",
	"bp-row": "SPgITW_bp-row",
	"bp-sub": "SPgITW_bp-sub",
	"bp-title": "SPgITW_bp-title",
	"bp-v": "SPgITW_bp-v",
	"bp-win": "SPgITW_bp-win",
	"bp-win-bar": "SPgITW_bp-win-bar",
	"bp-win-fill": "SPgITW_bp-win-fill",
	"bp-win-label": "SPgITW_bp-win-label",
	"bp-win-line": "SPgITW_bp-win-line",
	"bp-win-pct": "SPgITW_bp-win-pct",
	"bp-win-reset": "SPgITW_bp-win-reset",
	"bp-wins": "SPgITW_bp-wins",
	"cell": "SPgITW_cell",
	"chev": "SPgITW_chev",
	"clawock-shimmer": "SPgITW_clawock-shimmer",
	"clawock-spin": "SPgITW_clawock-spin",
	"date": "SPgITW_date",
	"day": "SPgITW_day",
	"dbody": "SPgITW_dbody",
	"dec": "SPgITW_dec",
	"detail": "SPgITW_detail",
	"dinner": "SPgITW_dinner",
	"dmt": "SPgITW_dmt",
	"dotm": "SPgITW_dotm",
	"down": "SPgITW_down",
	"emo": "SPgITW_emo",
	"empty": "SPgITW_empty",
	"fill-v": "SPgITW_fill-v",
	"filters": "SPgITW_filters",
	"flash-ok": "SPgITW_flash-ok",
	"flash-same": "SPgITW_flash-same",
	"flat": "SPgITW_flat",
	"focus": "SPgITW_focus",
	"fold": "SPgITW_fold",
	"follow": "SPgITW_follow",
	"ft": "SPgITW_ft",
	"group": "SPgITW_group",
	"hasdec": "SPgITW_hasdec",
	"head": "SPgITW_head",
	"hk": "SPgITW_hk",
	"k": "SPgITW_k",
	"list": "SPgITW_list",
	"loss": "SPgITW_loss",
	"main": "SPgITW_main",
	"mkt": "SPgITW_mkt",
	"n": "SPgITW_n",
	"na": "SPgITW_na",
	"on": "SPgITW_on",
	"open": "SPgITW_open",
	"opp": "SPgITW_opp",
	"pbc": "SPgITW_pbc",
	"pc": "SPgITW_pc",
	"pchips": "SPgITW_pchips",
	"pnl": "SPgITW_pnl",
	"pnlk": "SPgITW_pnlk",
	"pp-allowance": "SPgITW_pp-allowance",
	"qty": "SPgITW_qty",
	"rate": "SPgITW_rate",
	"sg": "SPgITW_sg",
	"skel": "SPgITW_skel",
	"skel-bar": "SPgITW_skel-bar",
	"skel-dot": "SPgITW_skel-dot",
	"skip": "SPgITW_skip",
	"sl": "SPgITW_sl",
	"sp": "SPgITW_sp",
	"spin": "SPgITW_spin",
	"stats": "SPgITW_stats",
	"sub": "SPgITW_sub",
	"sv": "SPgITW_sv",
	"t1": "SPgITW_t1",
	"tag": "SPgITW_tag",
	"tin": "SPgITW_tin",
	"tk": "SPgITW_tk",
	"tmiss": "SPgITW_tmiss",
	"tnode": "SPgITW_tnode",
	"tnote": "SPgITW_tnote",
	"top": "SPgITW_top",
	"tq-actions": "SPgITW_tq-actions",
	"tq-agent-glyph": "SPgITW_tq-agent-glyph",
	"tq-bad": "SPgITW_tq-bad",
	"tq-brief": "SPgITW_tq-brief",
	"tq-brief-sheet": "SPgITW_tq-brief-sheet",
	"tq-caption": "SPgITW_tq-caption",
	"tq-chip": "SPgITW_tq-chip",
	"tq-chip-text": "SPgITW_tq-chip-text",
	"tq-confirm": "SPgITW_tq-confirm",
	"tq-cov": "SPgITW_tq-cov",
	"tq-cov-alert": "SPgITW_tq-cov-alert",
	"tq-cov-area": "SPgITW_tq-cov-area",
	"tq-cov-area-head": "SPgITW_tq-cov-area-head",
	"tq-cov-band": "SPgITW_tq-cov-band",
	"tq-cov-band-dot": "SPgITW_tq-cov-band-dot",
	"tq-cov-bar": "SPgITW_tq-cov-bar",
	"tq-cov-block": "SPgITW_tq-cov-block",
	"tq-cov-clear": "SPgITW_tq-cov-clear",
	"tq-cov-clear-label": "SPgITW_tq-cov-clear-label",
	"tq-cov-clear-mark": "SPgITW_tq-cov-clear-mark",
	"tq-cov-fill": "SPgITW_tq-cov-fill",
	"tq-cov-foot": "SPgITW_tq-cov-foot",
	"tq-cov-head": "SPgITW_tq-cov-head",
	"tq-cov-last": "SPgITW_tq-cov-last",
	"tq-cov-lens": "SPgITW_tq-cov-lens",
	"tq-cov-lens-dot": "SPgITW_tq-cov-lens-dot",
	"tq-cov-lens-head": "SPgITW_tq-cov-lens-head",
	"tq-cov-lens-meta": "SPgITW_tq-cov-lens-meta",
	"tq-cov-lens-name": "SPgITW_tq-cov-lens-name",
	"tq-cov-list": "SPgITW_tq-cov-list",
	"tq-cov-model": "SPgITW_tq-cov-model",
	"tq-cov-name": "SPgITW_tq-cov-name",
	"tq-cov-note": "SPgITW_tq-cov-note",
	"tq-cov-open": "SPgITW_tq-cov-open",
	"tq-cov-runs": "SPgITW_tq-cov-runs",
	"tq-cov-runs-bar": "SPgITW_tq-cov-runs-bar",
	"tq-cov-runs-fill": "SPgITW_tq-cov-runs-fill",
	"tq-cov-runs-num": "SPgITW_tq-cov-runs-num",
	"tq-cov-state": "SPgITW_tq-cov-state",
	"tq-d-after": "SPgITW_tq-d-after",
	"tq-d-control": "SPgITW_tq-d-control",
	"tq-d-control-wide": "SPgITW_tq-d-control-wide",
	"tq-d-field": "SPgITW_tq-d-field",
	"tq-d-fields": "SPgITW_tq-d-fields",
	"tq-d-has-control": "SPgITW_tq-d-has-control",
	"tq-d-hero": "SPgITW_tq-d-hero",
	"tq-d-k": "SPgITW_tq-d-k",
	"tq-d-lines": "SPgITW_tq-d-lines",
	"tq-d-name": "SPgITW_tq-d-name",
	"tq-d-notice": "SPgITW_tq-d-notice",
	"tq-d-scroll": "SPgITW_tq-d-scroll",
	"tq-d-sec": "SPgITW_tq-d-sec",
	"tq-d-sec-title": "SPgITW_tq-d-sec-title",
	"tq-d-status": "SPgITW_tq-d-status",
	"tq-d-sub": "SPgITW_tq-d-sub",
	"tq-d-summary": "SPgITW_tq-d-summary",
	"tq-d-v": "SPgITW_tq-d-v",
	"tq-d-windows": "SPgITW_tq-d-windows",
	"tq-danger": "SPgITW_tq-danger",
	"tq-detail": "SPgITW_tq-detail",
	"tq-empty": "SPgITW_tq-empty",
	"tq-field": "SPgITW_tq-field",
	"tq-file": "SPgITW_tq-file",
	"tq-file-excerpt": "SPgITW_tq-file-excerpt",
	"tq-file-full": "SPgITW_tq-file-full",
	"tq-file-item": "SPgITW_tq-file-item",
	"tq-file-label": "SPgITW_tq-file-label",
	"tq-file-name": "SPgITW_tq-file-name",
	"tq-fold": "SPgITW_tq-fold",
	"tq-fold-body": "SPgITW_tq-fold-body",
	"tq-fold-chev": "SPgITW_tq-fold-chev",
	"tq-fold-in": "SPgITW_tq-fold-in",
	"tq-fold-label": "SPgITW_tq-fold-label",
	"tq-fold-pill": "SPgITW_tq-fold-pill",
	"tq-fold-summary": "SPgITW_tq-fold-summary",
	"tq-inline": "SPgITW_tq-inline",
	"tq-lead": "SPgITW_tq-lead",
	"tq-link": "SPgITW_tq-link",
	"tq-log": "SPgITW_tq-log",
	"tq-log-note": "SPgITW_tq-log-note",
	"tq-log-sheet": "SPgITW_tq-log-sheet",
	"tq-mark": "SPgITW_tq-mark",
	"tq-mono": "SPgITW_tq-mono",
	"tq-note": "SPgITW_tq-note",
	"tq-notify": "SPgITW_tq-notify",
	"tq-notify-glyph": "SPgITW_tq-notify-glyph",
	"tq-ok": "SPgITW_tq-ok",
	"tq-patrol-kpi": "SPgITW_tq-patrol-kpi",
	"tq-patrol-kpi-caption": "SPgITW_tq-patrol-kpi-caption",
	"tq-patrol-kpi-dot": "SPgITW_tq-patrol-kpi-dot",
	"tq-patrol-kpi-label": "SPgITW_tq-patrol-kpi-label",
	"tq-patrol-kpi-value": "SPgITW_tq-patrol-kpi-value",
	"tq-patrol-kpis": "SPgITW_tq-patrol-kpis",
	"tq-picker": "SPgITW_tq-picker",
	"tq-picker-actions": "SPgITW_tq-picker-actions",
	"tq-pill": "SPgITW_tq-pill",
	"tq-pill-glyph": "SPgITW_tq-pill-glyph",
	"tq-receipt": "SPgITW_tq-receipt",
	"tq-receipt-glyph": "SPgITW_tq-receipt-glyph",
	"tq-rhythm": "SPgITW_tq-rhythm",
	"tq-rhythm-bar": "SPgITW_tq-rhythm-bar",
	"tq-rhythm-dot": "SPgITW_tq-rhythm-dot",
	"tq-rhythm-item": "SPgITW_tq-rhythm-item",
	"tq-rhythm-seg": "SPgITW_tq-rhythm-seg",
	"tq-rhythm-sep": "SPgITW_tq-rhythm-sep",
	"tq-rhythm-summary": "SPgITW_tq-rhythm-summary",
	"tq-role-glyph": "SPgITW_tq-role-glyph",
	"tq-scale-link": "SPgITW_tq-scale-link",
	"tq-scroll": "SPgITW_tq-scroll",
	"tq-stats-agent": "SPgITW_tq-stats-agent",
	"tq-stats-agent-name": "SPgITW_tq-stats-agent-name",
	"tq-stats-bar": "SPgITW_tq-stats-bar",
	"tq-stats-bar-lg": "SPgITW_tq-stats-bar-lg",
	"tq-stats-breakdown": "SPgITW_tq-stats-breakdown",
	"tq-stats-chart-grid": "SPgITW_tq-stats-chart-grid",
	"tq-stats-chart-legend": "SPgITW_tq-stats-chart-legend",
	"tq-stats-chart-legend-item": "SPgITW_tq-stats-chart-legend-item",
	"tq-stats-chart-note": "SPgITW_tq-stats-chart-note",
	"tq-stats-chart-sec": "SPgITW_tq-stats-chart-sec",
	"tq-stats-chart-sub": "SPgITW_tq-stats-chart-sub",
	"tq-stats-chart-svg": "SPgITW_tq-stats-chart-svg",
	"tq-stats-chart-swatch": "SPgITW_tq-stats-chart-swatch",
	"tq-stats-chart-wrap": "SPgITW_tq-stats-chart-wrap",
	"tq-stats-error": "SPgITW_tq-stats-error",
	"tq-stats-error-text": "SPgITW_tq-stats-error-text",
	"tq-stats-fill": "SPgITW_tq-stats-fill",
	"tq-stats-foot": "SPgITW_tq-stats-foot",
	"tq-stats-legend": "SPgITW_tq-stats-legend",
	"tq-stats-legend-item": "SPgITW_tq-stats-legend-item",
	"tq-stats-numbers": "SPgITW_tq-stats-numbers",
	"tq-stats-retry": "SPgITW_tq-stats-retry",
	"tq-stats-row": "SPgITW_tq-stats-row",
	"tq-stats-row-head": "SPgITW_tq-stats-row-head",
	"tq-stats-seg": "SPgITW_tq-stats-seg",
	"tq-stats-seg-done": "SPgITW_tq-stats-seg-done",
	"tq-stats-seg-live": "SPgITW_tq-stats-seg-live",
	"tq-stats-seg-partial": "SPgITW_tq-stats-seg-partial",
	"tq-stats-seg-unfinished": "SPgITW_tq-stats-seg-unfinished",
	"tq-stats-swatch": "SPgITW_tq-stats-swatch",
	"tq-stats-track": "SPgITW_tq-stats-track",
	"tq-tag": "SPgITW_tq-tag",
	"tq-timeline": "SPgITW_tq-timeline",
	"tq-warn": "SPgITW_tq-warn",
	"tqf": "SPgITW_tqf",
	"trace": "SPgITW_trace",
	"trace-more": "SPgITW_trace-more",
	"trhead": "SPgITW_trhead",
	"ts": "SPgITW_ts",
	"tt": "SPgITW_tt",
	"tw": "SPgITW_tw",
	"up": "SPgITW_up",
	"v": "SPgITW_v",
	"w20": "SPgITW_w20",
	"w40": "SPgITW_w40",
	"warn": "SPgITW_warn",
	"wb": "SPgITW_wb",
	"wb-act": "SPgITW_wb-act",
	"wb-act-danger": "SPgITW_wb-act-danger",
	"wb-act-ghost": "SPgITW_wb-act-ghost",
	"wb-act-primary": "SPgITW_wb-act-primary",
	"wb-act-secondary": "SPgITW_wb-act-secondary",
	"wb-advice": "SPgITW_wb-advice",
	"wb-back": "SPgITW_wb-back",
	"wb-back-chev": "SPgITW_wb-back-chev",
	"wb-card": "SPgITW_wb-card",
	"wb-card-foot": "SPgITW_wb-card-foot",
	"wb-chip": "SPgITW_wb-chip",
	"wb-detail": "SPgITW_wb-detail",
	"wb-detail-empty": "SPgITW_wb-detail-empty",
	"wb-detail-tq": "SPgITW_wb-detail-tq",
	"wb-empty": "SPgITW_wb-empty",
	"wb-empty-body": "SPgITW_wb-empty-body",
	"wb-empty-glyph": "SPgITW_wb-empty-glyph",
	"wb-empty-link": "SPgITW_wb-empty-link",
	"wb-empty-meta": "SPgITW_wb-empty-meta",
	"wb-empty-title": "SPgITW_wb-empty-title",
	"wb-fade": "SPgITW_wb-fade",
	"wb-grid": "SPgITW_wb-grid",
	"wb-group": "SPgITW_wb-group",
	"wb-group-alert": "SPgITW_wb-group-alert",
	"wb-group-body": "SPgITW_wb-group-body",
	"wb-group-body-inner": "SPgITW_wb-group-body-inner",
	"wb-group-chev": "SPgITW_wb-group-chev",
	"wb-group-section": "SPgITW_wb-group-section",
	"wb-group-summary": "SPgITW_wb-group-summary",
	"wb-group-summary-inner": "SPgITW_wb-group-summary-inner",
	"wb-group-title": "SPgITW_wb-group-title",
	"wb-groupby": "SPgITW_wb-groupby",
	"wb-groupby-btn": "SPgITW_wb-groupby-btn",
	"wb-groupby-on": "SPgITW_wb-groupby-on",
	"wb-head": "SPgITW_wb-head",
	"wb-head-row": "SPgITW_wb-head-row",
	"wb-headline": "SPgITW_wb-headline",
	"wb-headline-sub": "SPgITW_wb-headline-sub",
	"wb-headline-value": "SPgITW_wb-headline-value",
	"wb-hist": "SPgITW_wb-hist",
	"wb-hist-agent": "SPgITW_wb-hist-agent",
	"wb-hist-all": "SPgITW_wb-hist-all",
	"wb-hist-all-chev": "SPgITW_wb-hist-all-chev",
	"wb-hist-chev": "SPgITW_wb-hist-chev",
	"wb-hist-cost": "SPgITW_wb-hist-cost",
	"wb-hist-day": "SPgITW_wb-hist-day",
	"wb-hist-day-count": "SPgITW_wb-hist-day-count",
	"wb-hist-day-label": "SPgITW_wb-hist-day-label",
	"wb-hist-dot": "SPgITW_wb-hist-dot",
	"wb-hist-foot": "SPgITW_wb-hist-foot",
	"wb-hist-group": "SPgITW_wb-hist-group",
	"wb-hist-main": "SPgITW_wb-hist-main",
	"wb-hist-meta": "SPgITW_wb-hist-meta",
	"wb-hist-row": "SPgITW_wb-hist-row",
	"wb-hist-sep": "SPgITW_wb-hist-sep",
	"wb-hist-side": "SPgITW_wb-hist-side",
	"wb-hist-state": "SPgITW_wb-hist-state",
	"wb-hist-summary": "SPgITW_wb-hist-summary",
	"wb-hist-summary-copy": "SPgITW_wb-hist-summary-copy",
	"wb-hist-summary-cost": "SPgITW_wb-hist-summary-cost",
	"wb-hist-summary-head": "SPgITW_wb-hist-summary-head",
	"wb-hist-summary-label": "SPgITW_wb-hist-summary-label",
	"wb-hist-summary-total": "SPgITW_wb-hist-summary-total",
	"wb-hist-summary-value": "SPgITW_wb-hist-summary-value",
	"wb-hist-title": "SPgITW_wb-hist-title",
	"wb-hist-wrap": "SPgITW_wb-hist-wrap",
	"wb-icon": "SPgITW_wb-icon",
	"wb-icon-on": "SPgITW_wb-icon-on",
	"wb-layer-copy": "SPgITW_wb-layer-copy",
	"wb-layer-head": "SPgITW_wb-layer-head",
	"wb-layer-sub": "SPgITW_wb-layer-sub",
	"wb-layer-title": "SPgITW_wb-layer-title",
	"wb-link": "SPgITW_wb-link",
	"wb-main": "SPgITW_wb-main",
	"wb-more": "SPgITW_wb-more",
	"wb-notice": "SPgITW_wb-notice",
	"wb-notice-bad": "SPgITW_wb-notice-bad",
	"wb-notices": "SPgITW_wb-notices",
	"wb-ov": "SPgITW_wb-ov",
	"wb-ov-alert": "SPgITW_wb-ov-alert",
	"wb-ov-body": "SPgITW_wb-ov-body",
	"wb-ov-check": "SPgITW_wb-ov-check",
	"wb-ov-chip": "SPgITW_wb-ov-chip",
	"wb-ov-cost-note": "SPgITW_wb-ov-cost-note",
	"wb-ov-foot": "SPgITW_wb-ov-foot",
	"wb-ov-foot-bad": "SPgITW_wb-ov-foot-bad",
	"wb-ov-group": "SPgITW_wb-ov-group",
	"wb-ov-label": "SPgITW_wb-ov-label",
	"wb-ov-metric": "SPgITW_wb-ov-metric",
	"wb-ov-metric-label": "SPgITW_wb-ov-metric-label",
	"wb-ov-metric-value": "SPgITW_wb-ov-metric-value",
	"wb-ov-metrics": "SPgITW_wb-ov-metrics",
	"wb-ov-muted": "SPgITW_wb-ov-muted",
	"wb-ov-note": "SPgITW_wb-ov-note",
	"wb-ov-quiet": "SPgITW_wb-ov-quiet",
	"wb-ov-round": "SPgITW_wb-ov-round",
	"wb-ov-round-main": "SPgITW_wb-ov-round-main",
	"wb-ov-round-model": "SPgITW_wb-ov-round-model",
	"wb-ov-round-name": "SPgITW_wb-ov-round-name",
	"wb-ov-round-state": "SPgITW_wb-ov-round-state",
	"wb-ov-round-took": "SPgITW_wb-ov-round-took",
	"wb-ov-round-when": "SPgITW_wb-ov-round-when",
	"wb-ov-rounds": "SPgITW_wb-ov-rounds",
	"wb-ov-row": "SPgITW_wb-ov-row",
	"wb-ov-sec": "SPgITW_wb-ov-sec",
	"wb-ov-sec-count": "SPgITW_wb-ov-sec-count",
	"wb-ov-sec-head": "SPgITW_wb-ov-sec-head",
	"wb-ov-sec-title": "SPgITW_wb-ov-sec-title",
	"wb-ov-value": "SPgITW_wb-ov-value",
	"wb-overlay": "SPgITW_wb-overlay",
	"wb-page": "SPgITW_wb-page",
	"wb-pane": "SPgITW_wb-pane",
	"wb-patrol-badge": "SPgITW_wb-patrol-badge",
	"wb-patrol-label": "SPgITW_wb-patrol-label",
	"wb-patrol-model": "SPgITW_wb-patrol-model",
	"wb-patrol-model-text": "SPgITW_wb-patrol-model-text",
	"wb-patrol-pool": "SPgITW_wb-patrol-pool",
	"wb-patrol-pool-chip": "SPgITW_wb-patrol-pool-chip",
	"wb-patrol-pool-current": "SPgITW_wb-patrol-pool-current",
	"wb-patrol-pool-name": "SPgITW_wb-patrol-pool-name",
	"wb-patrol-pool-next": "SPgITW_wb-patrol-pool-next",
	"wb-patrol-pool-row": "SPgITW_wb-patrol-pool-row",
	"wb-patrol-quiet": "SPgITW_wb-patrol-quiet",
	"wb-patrol-rotation": "SPgITW_wb-patrol-rotation",
	"wb-patrol-row": "SPgITW_wb-patrol-row",
	"wb-patrol-task": "SPgITW_wb-patrol-task",
	"wb-prov": "SPgITW_wb-prov",
	"wb-prov-fill": "SPgITW_wb-prov-fill",
	"wb-prov-glyph": "SPgITW_wb-prov-glyph",
	"wb-prov-left": "SPgITW_wb-prov-left",
	"wb-prov-line": "SPgITW_wb-prov-line",
	"wb-prov-meta": "SPgITW_wb-prov-meta",
	"wb-prov-metrics": "SPgITW_wb-prov-metrics",
	"wb-prov-name": "SPgITW_wb-prov-name",
	"wb-prov-note": "SPgITW_wb-prov-note",
	"wb-prov-pin": "SPgITW_wb-prov-pin",
	"wb-prov-pin-on": "SPgITW_wb-prov-pin-on",
	"wb-prov-primary": "SPgITW_wb-prov-primary",
	"wb-prov-right": "SPgITW_wb-prov-right",
	"wb-prov-secondary": "SPgITW_wb-prov-secondary",
	"wb-prov-stale": "SPgITW_wb-prov-stale",
	"wb-prov-track": "SPgITW_wb-prov-track",
	"wb-providers": "SPgITW_wb-providers",
	"wb-providers-empty": "SPgITW_wb-providers-empty",
	"wb-providers-error": "SPgITW_wb-providers-error",
	"wb-queue": "SPgITW_wb-queue",
	"wb-queue-body": "SPgITW_wb-queue-body",
	"wb-rail-alert": "SPgITW_wb-rail-alert",
	"wb-reading-title": "SPgITW_wb-reading-title",
	"wb-refresh": "SPgITW_wb-refresh",
	"wb-returnbar": "SPgITW_wb-returnbar",
	"wb-row": "SPgITW_wb-row",
	"wb-row-age": "SPgITW_wb-row-age",
	"wb-row-main": "SPgITW_wb-row-main",
	"wb-row-on": "SPgITW_wb-row-on",
	"wb-row-sub": "SPgITW_wb-row-sub",
	"wb-row-title": "SPgITW_wb-row-title",
	"wb-scrim": "SPgITW_wb-scrim",
	"wb-sheet": "SPgITW_wb-sheet",
	"wb-sheet-body": "SPgITW_wb-sheet-body",
	"wb-sheet-close": "SPgITW_wb-sheet-close",
	"wb-sheet-head": "SPgITW_wb-sheet-head",
	"wb-sheet-title": "SPgITW_wb-sheet-title",
	"wb-source-glyph": "SPgITW_wb-source-glyph",
	"wb-source-groups": "SPgITW_wb-source-groups",
	"wb-stats-agent": "SPgITW_wb-stats-agent",
	"wb-stats-agent-foot": "SPgITW_wb-stats-agent-foot",
	"wb-stats-agent-head": "SPgITW_wb-stats-agent-head",
	"wb-stats-agent-label": "SPgITW_wb-stats-agent-label",
	"wb-stats-agent-name": "SPgITW_wb-stats-agent-name",
	"wb-stats-agent-numbers": "SPgITW_wb-stats-agent-numbers",
	"wb-stats-agents": "SPgITW_wb-stats-agents",
	"wb-stats-body": "SPgITW_wb-stats-body",
	"wb-stats-card-copy": "SPgITW_wb-stats-card-copy",
	"wb-stats-card-head": "SPgITW_wb-stats-card-head",
	"wb-stats-card-sub": "SPgITW_wb-stats-card-sub",
	"wb-stats-card-title": "SPgITW_wb-stats-card-title",
	"wb-stats-chart-bar": "SPgITW_wb-stats-chart-bar",
	"wb-stats-chart-card": "SPgITW_wb-stats-chart-card",
	"wb-stats-chart-empty": "SPgITW_wb-stats-chart-empty",
	"wb-stats-chart-grid": "SPgITW_wb-stats-chart-grid",
	"wb-stats-chart-legend": "SPgITW_wb-stats-chart-legend",
	"wb-stats-chart-legend-item": "SPgITW_wb-stats-chart-legend-item",
	"wb-stats-chart-legend-label": "SPgITW_wb-stats-chart-legend-label",
	"wb-stats-chart-legend-value": "SPgITW_wb-stats-chart-legend-value",
	"wb-stats-chart-note": "SPgITW_wb-stats-chart-note",
	"wb-stats-chart-svg": "SPgITW_wb-stats-chart-svg",
	"wb-stats-chart-swatch": "SPgITW_wb-stats-chart-swatch",
	"wb-stats-chart-today": "SPgITW_wb-stats-chart-today",
	"wb-stats-chart-wrap": "SPgITW_wb-stats-chart-wrap",
	"wb-stats-chart-xaxis": "SPgITW_wb-stats-chart-xaxis",
	"wb-stats-chart-xlabel": "SPgITW_wb-stats-chart-xlabel",
	"wb-stats-chart-ytext": "SPgITW_wb-stats-chart-ytext",
	"wb-stats-dot": "SPgITW_wb-stats-dot",
	"wb-stats-dot-done": "SPgITW_wb-stats-dot-done",
	"wb-stats-dot-live": "SPgITW_wb-stats-dot-live",
	"wb-stats-dot-partial": "SPgITW_wb-stats-dot-partial",
	"wb-stats-dot-unfinished": "SPgITW_wb-stats-dot-unfinished",
	"wb-stats-eyebrow": "SPgITW_wb-stats-eyebrow",
	"wb-stats-hero": "SPgITW_wb-stats-hero",
	"wb-stats-hero-caption": "SPgITW_wb-stats-hero-caption",
	"wb-stats-hero-copy": "SPgITW_wb-stats-hero-copy",
	"wb-stats-hero-head": "SPgITW_wb-stats-hero-head",
	"wb-stats-key": "SPgITW_wb-stats-key",
	"wb-stats-key-label": "SPgITW_wb-stats-key-label",
	"wb-stats-key-value": "SPgITW_wb-stats-key-value",
	"wb-stats-legend": "SPgITW_wb-stats-legend",
	"wb-stats-ring": "SPgITW_wb-stats-ring",
	"wb-stats-ring-value": "SPgITW_wb-stats-ring-value",
	"wb-stats-seg": "SPgITW_wb-stats-seg",
	"wb-stats-seg-done": "SPgITW_wb-stats-seg-done",
	"wb-stats-seg-fill": "SPgITW_wb-stats-seg-fill",
	"wb-stats-seg-live": "SPgITW_wb-stats-seg-live",
	"wb-stats-seg-partial": "SPgITW_wb-stats-seg-partial",
	"wb-stats-seg-unfinished": "SPgITW_wb-stats-seg-unfinished",
	"wb-status-groups": "SPgITW_wb-status-groups",
	"wb-sub": "SPgITW_wb-sub",
	"wb-tab": "SPgITW_wb-tab",
	"wb-tab-alert": "SPgITW_wb-tab-alert",
	"wb-tab-count": "SPgITW_wb-tab-count",
	"wb-tab-label": "SPgITW_wb-tab-label",
	"wb-tab-on": "SPgITW_wb-tab-on",
	"wb-tabpanel": "SPgITW_wb-tabpanel",
	"wb-tabs": "SPgITW_wb-tabs",
	"wb-title": "SPgITW_wb-title",
	"wb-title-toggle": "SPgITW_wb-title-toggle",
	"wb-updated": "SPgITW_wb-updated",
	"wb-view": "SPgITW_wb-view",
	"why": "SPgITW_why",
	"win": "SPgITW_win"
};
// src/workbench-primitives.ts
/**
* Workbench primitives — the only place a Workbench page may name a visual
* class. Each primitive has one value set in `styles.module.css` (the token
* block at the bottom of the sheet), so the queue, the task detail, History
* and the brief sheet cannot drift apart again.
*
* The legacy class tokens (`wb-row`, `wb-group`, `tq-d-*`, …) are kept: the
* geometry and plugin specs address them, and renaming would turn a design
* contract into a test rewrite. A primitive owns the mapping instead, so a
* page composes a role, not a class.
*
* Plain `createElement`, matching `client.ts`: the loader supplies React at
* runtime and the bundle must stay free of JSX transforms.
*/
const { createElement: createElement$1 } = React;
const h$1 = createElement$1;
function cx$1(...tokens) {
	const out = [];
	for (const token of tokens) {
		if (token === "" || token === false || token === null || token === void 0) continue;
		out.push(styles_module_css_default[token] ?? token);
	}
	return out.join(" ");
}
function attrsOf(attrs, className) {
	const rest = { ...attrs ?? {} };
	const caller = rest.className;
	delete rest.className;
	return {
		...rest,
		className: caller === void 0 || caller === "" ? className : className + " " + String(caller)
	};
}
/** One row: the queue and History share this exact height, padding and type. */
function Row(props) {
	const attrs = { ...props.attrs ?? {} };
	const tag = typeof attrs.as === "string" ? attrs.as : "button";
	delete attrs.as;
	const dom = tag === "button" ? {
		type: "button",
		...attrs
	} : attrs;
	return h$1(tag, attrsOf(dom, cx$1("wb-row", props.variant === "history" && "wb-hist-row", props.selected && "wb-row-on")), props.children);
}
/** A disclosure or a navigation header: one 44px host row, one chevron. */
function SectionHeader(props) {
	const tone = props.tone ?? "neutral";
	return h$1("button", attrsOf({
		type: "button",
		"data-wb-tone": tone,
		...props.attrs ?? {}
	}, cx$1("wb-group")), props.lead ?? null, h$1("span", { className: cx$1("wb-group-title") }, props.title), props.summary === void 0 || props.summary === "" ? null : h$1("span", { className: cx$1("wb-group-summary") }, props.summary), h$1("span", {
		className: cx$1("wb-group-chev"),
		"aria-hidden": "true"
	}, props.chevron ?? null));
}
/** A static section label; a header you can press is `SectionHeader`. */
function SectionHeading(props) {
	return h$1("div", {
		className: cx$1("tq-d-sec-title"),
		role: "heading",
		"aria-level": 3
	}, props.title);
}
/** One control: the host's 36px md button; `pill` is the 28px sm control. */
function Button(props) {
	const variant = props.variant ?? "secondary";
	const legacy = props.plain === true ? "" : props.pill === true ? cx$1("tq-pill", variant === "danger" && "tq-danger") : cx$1("wb-act", "wb-act-" + variant);
	const attrs = {
		type: "button",
		...props.attrs ?? {}
	};
	const tag = typeof attrs.as === "string" ? attrs.as : "button";
	delete attrs.as;
	return h$1(tag, attrsOf(attrs, legacy), props.children);
}
/** One status/count chip. */
function Chip$1(props) {
	return h$1("span", attrsOf(props.attrs, cx$1("wb-ov-chip")), props.children);
}
/** One raised reading surface (a card is the page's only bordered block). */
function Card(props) {
	return h$1("div", attrsOf(props.attrs, cx$1("wb-card")), props.children);
}
/** The one overlay: host modal mask, card, a 56px head with a 28px close control. */
function Sheet(props) {
	const attrs = { ...props.attrs ?? {} };
	const sheet = typeof attrs.sheet === "string" ? attrs.sheet : "";
	delete attrs.sheet;
	return h$1("div", attrsOf({
		...attrs,
		"data-wb-overlay": "sheet"
	}, cx$1("wb-overlay")), h$1("div", {
		className: cx$1("wb-scrim"),
		"data-wb-scrim": "true",
		"aria-hidden": "true",
		onClick: props.onClose
	}), h$1("div", {
		className: cx$1("wb-sheet"),
		role: "dialog",
		"aria-modal": "true",
		"aria-label": props.title,
		...sheet === "" ? {} : { "data-wb-sheet": sheet },
		onKeyDown: (event) => {
			if (event.key !== "Tab") return;
			const controls = Array.from(event.currentTarget.querySelectorAll("button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]")).filter((el) => el.tabIndex >= 0 && el.getClientRects().length > 0);
			const first = controls[0];
			const last = controls[controls.length - 1];
			if (first === void 0 || last === void 0) {
				event.preventDefault();
				return;
			}
			if (event.shiftKey && document.activeElement === first) {
				event.preventDefault();
				last.focus();
			} else if (!event.shiftKey && document.activeElement === last) {
				event.preventDefault();
				first.focus();
			}
		}
	}, h$1("div", { className: cx$1("wb-sheet-head") }, h$1("span", { className: cx$1("wb-sheet-title") }, props.title), h$1("button", {
		type: "button",
		className: cx$1("wb-sheet-close"),
		"data-wb-sheet-back": "true",
		"aria-label": props.closeLabel,
		title: props.closeLabel,
		onClick: props.onClose
	}, "×")), h$1("div", { className: cx$1("wb-sheet-body", "pbc", "tqf") }, props.children)));
}
/** One label/value line (definition list semantics, even when visually a row). */
function Field(props) {
	const control = props.control == null || props.control.length === 0 ? null : props.control;
	return h$1("div", attrsOf({
		"data-tq-field": props.attrs?.["data-tq-field"],
		...props.attrs ?? {}
	}, cx$1("tq-d-field", control !== null && !props.wide && "tq-d-has-control")), h$1("dt", { className: cx$1("tq-d-k") }, props.label), h$1("dd", {
		className: cx$1("tq-d-v", props.mono === true && "tq-mono"),
		...props.voice === void 0 ? {} : { "data-voice": props.voice }
	}, props.value), props.sub == null || props.sub === "" ? null : h$1("dd", { className: cx$1("tq-d-sub") }, props.sub), control === null ? null : h$1("dd", { className: cx$1("tq-d-control", props.wide && "tq-d-control-wide") }, ...control), props.after == null ? null : h$1("dd", { className: cx$1("tq-d-after") }, props.after));
}
/** One empty surface: title, optional body/meta, one action. */
function EmptyState(props) {
	return h$1("div", attrsOf(props.attrs, cx$1("wb-empty")), props.glyph === void 0 ? null : h$1("span", {
		className: cx$1("wb-empty-glyph"),
		"aria-hidden": "true"
	}, props.glyph), props.title === void 0 ? null : h$1("div", { className: cx$1("wb-empty-title") }, props.title), props.body === void 0 ? null : h$1("div", { className: cx$1("wb-empty-body") }, props.body), props.meta === void 0 ? null : h$1("div", { className: cx$1("wb-empty-meta") }, props.meta), props.action === void 0 ? null : props.action);
}
/** A two-line detail title with a keyboard/touch disclosure for the full name.
* Keep the heading itself (and its focus ref) stable; only add a sibling action
* when actual rendered geometry overflows, including after a pane resize.
*/
function DetailTitle(props) {
	const title = React.useRef(null);
	const [expanded, setExpanded] = React.useState(false);
	const [overflows, setOverflows] = React.useState(false);
	const id = React.useId();
	React.useImperativeHandle(props.titleRef, () => title.current, []);
	React.useLayoutEffect(() => {
		const el = title.current;
		if (el === null) return;
		const measure = () => {
			const line = Number.parseFloat(getComputedStyle(el).lineHeight);
			setOverflows(el.scrollHeight > line * 2 + 1);
		};
		measure();
		const observer = new ResizeObserver(measure);
		observer.observe(el);
		return () => {
			observer.disconnect();
		};
	}, [props.text, expanded]);
	return h$1(React.Fragment, null, h$1("span", {
		className: cx$1("tq-d-name", "wb-reading-title"),
		role: "heading",
		"aria-level": 2,
		tabIndex: -1,
		ref: title,
		id,
		"data-wb-title-expanded": expanded,
		"data-wb-title-identifier": !/\s/u.test(props.text)
	}, props.text), overflows ? h$1("button", {
		type: "button",
		className: cx$1("wb-title-toggle"),
		"data-wb-title-toggle": "true",
		"aria-expanded": expanded,
		"aria-controls": id,
		onClick: () => {
			setExpanded((value) => !value);
		}
	}, expanded ? props.lessLabel : props.moreLabel) : null);
}
// src/brand-marks.ts
/** The marks the Workbench draws; the key is the provider or agent id. */
const BRAND_MARKS = {
	claude: {
		viewBox: "0 0 100 100",
		paths: [{ d: "M25.7146 63.2153L41.4393 54.3917L41.7025 53.6226L41.4393 53.1976H40.6705L38.0394 53.0359L29.054 52.7929L21.2624 52.4691L13.7134 52.0644L11.8111 51.6594L10.0303 49.3118L10.2123 48.138L11.8111 47.0657L14.0981 47.2681L19.1574 47.6119L26.7467 48.138L32.2516 48.4618L40.4073 49.3118H41.7025L41.8846 48.7857L41.4393 48.4618L41.0955 48.138L33.243 42.8155L24.7432 37.1894L20.2909 33.9513L17.8824 32.3119L16.6684 30.774L16.1422 27.4147L18.328 25.0062L21.2624 25.2088L22.0112 25.4112L24.9861 27.6979L31.3407 32.616L39.6381 38.7273L40.8525 39.7391L41.3381 39.395L41.399 39.1523L40.8525 38.2415L36.3394 30.0858L31.5227 21.7883L29.3775 18.3478L28.811 16.2837C28.6087 15.4334 28.4669 14.7252 28.4669 13.8549L30.9563 10.4753L32.3321 10.0303L35.6515 10.4756L37.0479 11.6897L39.112 16.4052L42.4513 23.8327L47.6321 33.9313L49.15 36.9265L49.9594 39.6991L50.2632 40.5491H50.7894V40.0632L51.2141 34.3766L52.0035 27.3944L52.7726 18.4087L53.0358 15.8793L54.2905 12.8435L56.7795 11.2041L58.7224 12.135L60.3212 14.422L60.0986 15.899L59.1474 22.0718L57.2857 31.7458L56.0713 38.2218H56.7795L57.5892 37.4121L60.8677 33.061L66.3723 26.18L68.801 23.448L71.6342 20.4325L73.4556 18.9957H76.8962L79.4255 22.7601L78.2926 26.6456L74.7509 31.1384L71.8163 34.943L67.607 40.6097L64.9758 45.1431L65.2188 45.5072L65.8464 45.4466L75.358 43.4228L80.4984 42.4917L86.6304 41.4393L89.4033 42.7346L89.7065 44.0502L88.6135 46.7419L82.0566 48.3607L74.3662 49.8989L62.9118 52.6109L62.77 52.7121L62.9321 52.9144L68.0925 53.4L70.2987 53.5214H75.7021L85.7601 54.2702L88.3912 56.0108L89.9697 58.1358L89.7065 59.7545L85.6589 61.8189L80.1949 60.5236L67.4452 57.4881L63.0735 56.3952H62.4665V56.7596L66.1093 60.3213L72.7877 66.3523L81.1461 74.1236L81.5707 76.0462L80.4984 77.5638L79.3649 77.4021L72.0186 71.8772L69.1854 69.3879L62.77 63.9844H62.3453V64.5509L63.8223 66.7164L71.6342 78.4544L72.0389 82.0567L71.4725 83.2308L69.4487 83.939L67.2222 83.534L62.6485 77.1189L57.9333 69.8937L54.1284 63.4177L53.6631 63.6809L51.4167 87.8651L50.3644 89.0995L47.9356 90.0303L45.9121 88.4924L44.8392 86.0031L45.9118 81.0852L47.2071 74.6701L48.2594 69.5699L49.2106 63.2356L49.7773 61.131L49.7367 60.9892L49.2715 61.0498L44.4954 67.607L37.23 77.4224L31.4825 83.5746L30.1063 84.1211L27.7181 82.8864L27.9408 80.6805L29.2763 78.7177L37.2297 68.5988L42.026 62.3248L45.1227 58.7025L45.1024 58.176H44.9204L23.7917 71.8975L20.0274 72.3831L18.4083 70.8655L18.6106 68.3761L19.3798 67.5664L25.7343 63.195L25.7146 63.2153Z" }]
	},
	codex: {
		viewBox: "0 0 100 100",
		paths: [{ d: "M83.7733 42.8087C84.6678 40.1149 84.9771 37.2613 84.6807 34.4385C84.3843 31.6156 83.489 28.8885 82.0544 26.4394C77.6908 18.8436 68.9203 14.9365 60.3548 16.7725C57.9831 14.1344 54.9591 12.1668 51.5864 11.0673C48.2137 9.96772 44.611 9.77498 41.1402 10.5084C37.6694 11.2418 34.4527 12.8755 31.8132 15.2455C29.1736 17.6155 27.204 20.6383 26.1024 24.0103C23.3212 24.5806 20.6938 25.738 18.3958 27.405C16.0977 29.0721 14.1819 31.2104 12.7765 33.6772C8.36538 41.2609 9.3669 50.8267 15.2527 57.3327C14.3549 60.0251 14.0424 62.8782 14.3361 65.7012C14.6298 68.5241 15.523 71.2518 16.9558 73.7017C21.325 81.3002 30.1011 85.207 38.6712 83.3686C40.5554 85.4904 42.8707 87.1858 45.4623 88.3416C48.0539 89.4975 50.8622 90.0871 53.6999 90.0713C62.4793 90.079 70.2575 84.4114 72.9393 76.0515C75.7201 75.4802 78.347 74.3225 80.6449 72.6555C82.9427 70.9886 84.8587 68.8507 86.2649 66.3846C90.6227 58.8145 89.6172 49.3005 83.7733 42.8087ZM53.6999 84.8356C50.1955 84.8411 46.801 83.6129 44.1116 81.3661L44.5848 81.098L60.5123 71.9043C60.9087 71.6718 61.2379 71.3402 61.4674 70.942C61.6969 70.5439 61.8189 70.0929 61.8215 69.6333V47.1769L68.5553 51.072C68.6225 51.1063 68.6694 51.1707 68.6814 51.2456V69.854C68.6641 78.1208 61.9667 84.8183 53.6999 84.8356ZM21.4977 71.0843C19.7402 68.0497 19.1092 64.4925 19.7156 61.0386L20.1885 61.3225L36.1321 70.5165C36.5266 70.748 36.9757 70.87 37.4331 70.87C37.8905 70.87 38.3396 70.748 38.7341 70.5165L58.21 59.2883V67.0628C58.2081 67.1031 58.1973 67.1424 58.1782 67.1779C58.1591 67.2134 58.1322 67.2441 58.0996 67.2678L41.9671 76.5722C34.798 80.7022 25.6388 78.2463 21.4977 71.0843ZM17.3026 36.3898C19.0723 33.3357 21.8655 31.0062 25.1878 29.8138V48.7376C25.1818 49.1949 25.2986 49.6453 25.5261 50.042C25.7535 50.4387 26.0833 50.7671 26.4809 50.9928L45.8622 62.1739L39.1283 66.069C39.0919 66.0883 39.0513 66.0984 39.0101 66.0984C38.9689 66.0984 38.9283 66.0883 38.8919 66.069L22.7908 56.7809C15.6359 52.6337 13.1822 43.4816 17.3026 36.3112V36.3898ZM72.624 49.2426L53.1792 37.9512L59.8976 34.0718C59.9341 34.0524 59.9747 34.0423 60.016 34.0423C60.0573 34.0423 60.0979 34.0524 60.1344 34.0718L76.2355 43.3761C78.6973 44.7966 80.7043 46.8882 82.0221 49.4065C83.3398 51.9249 83.914 54.7661 83.6775 57.5985C83.4411 60.431 82.4038 63.1377 80.6867 65.4027C78.9696 67.6677 76.6436 69.3975 73.9803 70.3901V51.466C73.9663 51.0096 73.834 50.5647 73.5962 50.1749C73.3584 49.7851 73.0234 49.4638 72.624 49.2426ZM79.3261 39.1657L78.8529 38.8815L62.9411 29.6089C62.5442 29.376 62.0924 29.2532 61.6322 29.2532C61.172 29.2532 60.7202 29.376 60.3233 29.6089L40.8629 40.8374V33.0628C40.8587 33.0233 40.8654 32.9834 40.882 32.9473C40.8987 32.9113 40.9248 32.8803 40.9575 32.8579L57.0586 23.5692C59.5263 22.1476 62.3478 21.458 65.193 21.5811C68.0382 21.7042 70.7896 22.6348 73.1253 24.2642C75.461 25.8936 77.2845 28.1543 78.3825 30.782C79.4806 33.4097 79.8077 36.2957 79.3257 39.1025V39.1657H79.3261ZM37.1888 52.9484L30.455 49.069C30.4213 49.0487 30.3925 49.0212 30.3707 48.9884C30.3488 48.9557 30.3345 48.9186 30.3286 48.8797V30.3188C30.3323 27.4714 31.1466 24.6839 32.6761 22.2822C34.2057 19.8805 36.3874 17.9639 38.9661 16.7564C41.5448 15.549 44.4139 15.1005 47.2381 15.4636C50.0622 15.8267 52.7247 16.9862 54.9141 18.8067L54.4409 19.0748L38.5134 28.2686C38.117 28.5011 37.7879 28.8327 37.5584 29.2308C37.329 29.629 37.207 30.0799 37.2045 30.5395L37.1888 52.9487V52.9484ZM40.8472 45.0632L49.5209 40.0643L58.21 45.0635V55.0615L49.5523 60.0608L40.8632 55.0615L40.8472 45.0632Z" }]
	},
	opencode: {
		viewBox: "0 0 100 100",
		paths: [{
			d: "M80 88H20V12H80V88ZM35 27H65V72H35V27Z",
			fillRule: "evenodd",
			clipRule: "evenodd"
		}]
	},
	minimax: {
		viewBox: "0 0 24 24",
		paths: [{ d: "M16.278 2c1.156 0 2.093.927 2.093 2.07v12.501a.74.74 0 00.744.709.74.74 0 00.743-.709V9.099a2.06 2.06 0 012.071-2.049A2.06 2.06 0 0124 9.1v6.561a.649.649 0 01-.652.645.649.649 0 01-.653-.645V9.1a.762.762 0 00-.766-.758.762.762 0 00-.766.758v7.472a2.037 2.037 0 01-2.048 2.026 2.037 2.037 0 01-2.048-2.026v-12.5a.785.785 0 00-.788-.753.785.785 0 00-.789.752l-.001 15.904A2.037 2.037 0 0113.441 22a2.037 2.037 0 01-2.048-2.026V18.04c0-.356.292-.645.652-.645.36 0 .652.289.652.645v1.934c0 .263.142.506.372.638.23.131.514.131.744 0a.734.734 0 00.372-.638V4.07c0-1.143.937-2.07 2.093-2.07zm-5.674 0c1.156 0 2.093.927 2.093 2.07v11.523a.648.648 0 01-.652.645.648.648 0 01-.652-.645V4.07a.785.785 0 00-.789-.78.785.785 0 00-.789.78v14.013a2.06 2.06 0 01-2.07 2.048 2.06 2.06 0 01-2.071-2.048V9.1a.762.762 0 00-.766-.758.762.762 0 00-.766.758v3.8a2.06 2.06 0 01-2.071 2.049A2.06 2.06 0 010 12.9v-1.378c0-.357.292-.646.652-.646.36 0 .653.29.653.646V12.9c0 .418.343.757.766.757s.766-.339.766-.757V9.099a2.06 2.06 0 012.07-2.048 2.06 2.06 0 012.071 2.048v8.984c0 .419.343.758.767.758.423 0 .766-.339.766-.758V4.07c0-1.143.937-2.07 2.093-2.07z" }]
	},
	antigravity: {
		viewBox: "0 0 100 100",
		paths: [{ d: "M85.2843 88.0301C90.1329 91.6664 97.4057 89.2422 90.7389 82.5755C70.7389 63.1816 74.9813 9.84827 50.1329 9.84827C25.2843 9.84827 29.5267 63.1816 9.52673 82.5755C2.25402 89.8483 10.1328 91.6664 14.9813 88.0301C33.7692 75.3028 32.5571 52.8786 50.1329 52.8786C67.7086 52.8786 66.4965 75.3028 85.2843 88.0301Z" }]
	}
};
// src/providers.ts
/**
* Rows in the order the panel lists them (kcn, 2026-09-27): the paid,
* exclusive allowances first — the two subscriptions, then the balance and
* the token plan — and the free pool last. opencode sits low not because it
* is weaker but because it is free and interchangeable: its models replace
* one another inside the pool, so it is one line for the whole pool, never a
* line per model.
*/
const PROVIDER_JOIN = [
	{
		provider: "claude",
		agent: "claude",
		kind: "windows",
		tier: "paid",
		plan: "panel.plan.anthropic"
	},
	{
		provider: "codex",
		agent: "codex",
		kind: "windows",
		tier: "paid",
		plan: "panel.plan.chatgpt"
	},
	{
		provider: "deepseek",
		agent: "dsh",
		kind: "money",
		tier: "paid",
		plan: "panel.plan.deepseek"
	},
	{
		provider: "minimax",
		agent: "mcode",
		kind: "windows",
		tier: "paid",
		plan: "panel.plan.minimax"
	},
	{
		provider: "agy",
		agent: "agy",
		kind: "windows",
		tier: "paid",
		plan: "panel.plan.gemini"
	},
	{
		provider: null,
		agent: "opencode",
		kind: "pool",
		tier: "free",
		plan: "panel.plan.freePool"
	}
];
/**
* A source's place: its row's index, times two. A provider or agent without a
* row costs an unknown amount, so it is treated as scarce: after the known
* paid rows, before the free ones (the odd slot between them).
*/
function sourceRank(key) {
	const at = PROVIDER_JOIN.findIndex((join) => key.provider != null && join.provider === key.provider || key.agent != null && join.agent === key.agent);
	if (at >= 0) return at * 2;
	const free = PROVIDER_JOIN.findIndex((join) => join.tier === "free");
	return (free < 0 ? PROVIDER_JOIN.length : free) * 2 - 1;
}
/** Items that belong to an agent (tasks, slot lanes) in the panel's order; stable, so newest-first stays newest-first within an agent. */
function byAgentRank(items) {
	return items.map((item, at) => ({
		item,
		at,
		rank: sourceRank({ agent: item.agent })
	})).sort((a, b) => a.rank - b.rank || a.at - b.at).map(({ item }) => item);
}
// src/workbench.ts
const WORKBENCH_TABS = [
	"tasks",
	"providers",
	"overview"
];
const WORKBENCH_SHEETS = [
	"brief",
	"log",
	"timeline",
	"picker"
];
const initialWorkbenchState = {
	phase: "queue",
	tab: "tasks",
	taskId: null,
	origin: null,
	sheet: null,
	toast: null
};
/**
* The legal edges, as data. `from` lists the phases an action may start in;
* `guard` names the extra condition (the reducer and tests read the same
* string, so the report and the implementation cannot drift).
*
* `to` is a description of the destination, not a literal state: the reducer
* derives tab/taskId/origin/overlay from the current state.
*/
const WORKBENCH_TRANSITIONS = {
	TAB: {
		from: ["queue"],
		to: "queue(tab)",
		guard: "sheet === null"
	},
	SELECT_TASK: {
		from: ["queue", "focus"],
		to: "same phase(id)",
		guard: "sheet === null; id not empty"
	},
	OPEN_TASK: {
		from: [
			"queue",
			"focus",
			"history"
		],
		to: "focus(id) | queue(tasks, id)",
		guard: "queue.tab in tasks|overview | history; sheet === null; id not empty"
	},
	OPEN_PATROL: {
		from: ["queue"],
		to: "patrol",
		guard: "tab === overview && sheet === null"
	},
	OPEN_STATS: {
		from: ["queue"],
		to: "stats",
		guard: "tab === overview && sheet === null"
	},
	OPEN_HISTORY: {
		from: ["queue"],
		to: "history",
		guard: "tab === overview && sheet === null"
	},
	BACK: {
		from: [
			"focus",
			"patrol",
			"stats",
			"history"
		],
		to: "queue | history",
		guard: "sheet === null"
	},
	OPEN_SHEET: {
		from: ["queue", "focus"],
		to: "same phase + sheet(kind)",
		guard: "sheet === null && kind in WORKBENCH_SHEETS; queue also needs tasks tab + selected task (desktop detail column)"
	},
	CLOSE_SHEET: {
		from: ["queue", "focus"],
		to: "same phase",
		guard: "sheet !== null"
	},
	TOAST: {
		from: [
			"queue",
			"focus",
			"patrol",
			"stats",
			"history"
		],
		to: "same phase + toast",
		guard: "text not empty"
	},
	DISMISS_TOAST: {
		from: [
			"queue",
			"focus",
			"patrol",
			"stats",
			"history"
		],
		to: "same phase",
		guard: "toast !== null"
	}
};
const WORKBENCH_EFFECTS = {
	queue: {
		enter: ["scroll:queue-restore", "subscribe:queue"],
		exit: ["scroll:layer-top"]
	},
	focus: {
		enter: [
			"focus:task-title",
			"scroll:layer-top",
			"subscribe:queue"
		],
		exit: ["focus:task-row"]
	},
	patrol: {
		enter: [
			"focus:patrol-back",
			"scroll:layer-top",
			"subscribe:queue"
		],
		exit: ["focus:overview-entry"]
	},
	stats: {
		enter: [
			"focus:stats-back",
			"scroll:layer-top",
			"subscribe:stats"
		],
		exit: ["focus:overview-entry"]
	},
	history: {
		enter: [
			"focus:history-back",
			"scroll:layer-top",
			"subscribe:queue"
		],
		exit: ["focus:overview-entry"]
	}
};
/** Phase-aware subscriptions: only the visible surface keeps its channel warm. */
function workbenchSubscriptions(state) {
	return {
		balances: state.phase === "queue" && state.tab === "providers",
		stats: state.phase === "stats" || state.phase === "queue" && state.tab === "overview",
		queue: true
	};
}
function tabOfHistory() {
	return "overview";
}
/** The one legality predicate. The reducer, the tests and the report all use it. */
function isLegalWorkbenchAction(state, action) {
	const edge = WORKBENCH_TRANSITIONS[action.type];
	if (edge === void 0 || !edge.from.includes(state.phase)) return false;
	switch (action.type) {
		case "TAB": return WORKBENCH_TABS.includes(action.tab) && state.sheet === null;
		case "SELECT_TASK": return state.sheet === null && typeof action.id === "string" && action.id !== "";
		case "OPEN_TASK":
			if (state.sheet !== null) return false;
			if (typeof action.id !== "string" || action.id === "") return false;
			if (action.from === "history") return state.phase === "history";
			if (state.phase === "focus") return true;
			return state.phase === "queue" && (state.tab === "tasks" || state.tab === "overview");
		case "OPEN_PATROL":
		case "OPEN_STATS":
		case "OPEN_HISTORY": return state.phase === "queue" && state.tab === "overview" && state.sheet === null;
		case "BACK": return state.sheet === null;
		case "OPEN_SHEET": return state.sheet === null && WORKBENCH_SHEETS.includes(action.sheet) && (state.phase === "focus" || state.phase === "queue" && state.tab === "tasks" && state.taskId !== null);
		case "CLOSE_SHEET": return state.sheet !== null && (state.phase === "focus" || state.phase === "queue");
		case "TOAST": return typeof action.text === "string" && action.text !== "";
		case "DISMISS_TOAST": return state.toast !== null;
		default: return false;
	}
}
function illegal(state, action) {
	return "illegal workbench transition: " + action.type + " at " + state.phase + "/" + state.tab + " sheet=" + String(state.sheet);
}
/**
* The single transition function. No other code may assign a view/overlay.
*/
function reduceWorkbench(state, action, options = {}) {
	const strict = options.strict !== false;
	if (!isLegalWorkbenchAction(state, action)) {
		const message = illegal(state, action);
		if (strict) throw new Error(message);
		(options.log ?? ((line) => {
			if (typeof console !== "undefined" && typeof console.warn === "function") console.warn(line);
		}))(message);
		return state;
	}
	switch (action.type) {
		case "TAB": return {
			...state,
			tab: action.tab,
			toast: state.toast
		};
		case "SELECT_TASK": return {
			...state,
			taskId: action.id,
			sheet: null,
			toast: null
		};
		case "OPEN_TASK": {
			if (state.phase === "focus") return {
				...state,
				taskId: action.id,
				sheet: null,
				toast: null
			};
			const fromHistory = state.phase === "history";
			const origin = {
				phase: fromHistory ? "history" : "queue",
				tab: fromHistory ? tabOfHistory() : state.tab,
				taskId: fromHistory ? action.id : null
			};
			return {
				...state,
				phase: action.mobile ? "focus" : "queue",
				tab: action.mobile ? state.tab : "tasks",
				taskId: action.id,
				origin,
				sheet: null,
				toast: null
			};
		}
		case "OPEN_PATROL":
		case "OPEN_STATS":
		case "OPEN_HISTORY": return {
			...state,
			phase: action.type === "OPEN_PATROL" ? "patrol" : action.type === "OPEN_STATS" ? "stats" : "history",
			origin: {
				phase: "queue",
				tab: "overview",
				taskId: null
			},
			sheet: null,
			toast: null
		};
		case "BACK": {
			const origin = state.origin;
			if (state.phase === "focus" && origin !== null && origin.phase === "history") return {
				...state,
				phase: "history",
				tab: "overview",
				taskId: origin.taskId,
				origin: null,
				sheet: null,
				toast: null
			};
			return {
				...state,
				phase: "queue",
				tab: state.phase === "focus" && origin !== null ? origin.tab : "overview",
				taskId: state.phase === "focus" ? state.taskId : origin?.taskId ?? null,
				origin: null,
				sheet: null,
				toast: null
			};
		}
		case "OPEN_SHEET": return {
			...state,
			sheet: action.sheet
		};
		case "CLOSE_SHEET": return {
			...state,
			sheet: null
		};
		case "TOAST": return {
			...state,
			toast: {
				ok: action.ok,
				text: action.text
			}
		};
		case "DISMISS_TOAST": return {
			...state,
			toast: null
		};
		default: return state;
	}
}
/**
* Which effects a transition runs. Derived from the phase table plus the
* focus-restore rule for Back and sheet close; no component invents its own.
*/
function effectsFor(previous, next) {
	const effects = [];
	if (previous.phase !== next.phase) {
		if (!(previous.phase === "focus" && next.phase === "history")) effects.push(...WORKBENCH_EFFECTS[previous.phase].exit);
		effects.push(...WORKBENCH_EFFECTS[next.phase].enter);
	}
	if (previous.sheet === null && next.sheet !== null) effects.push("focus:sheet-close");
	if (previous.sheet !== null && next.sheet === null) effects.push("focus:sheet-trigger");
	if (next.phase === "history" && previous.phase === "focus") effects.push("focus:history-row");
	if (next.phase === "queue" && previous.phase === "focus" && next.origin === null && next.taskId !== null) effects.push("focus:task-row");
	return [...new Set(effects)];
}
// src/copy.ts
/** Dictionary namespace declared by every registration in this bundle. */
const LOCALE_NS = "clawock";
/**
* This plugin's copy, in the locales the browser client ships (`zh`, `en` —
* `dsh-client-locale`'s LOCALE_IDS). Keys are grouped by surface; the two
* dictionaries must carry the same key set, which `tests/decision_studio_plugin.spec.js`
* enforces so a missing translation cannot ship.
*/
const dictionaries = {
	zh: {
		"action.buy": "买入",
		"action.add": "加仓",
		"action.trim": "减仓",
		"action.sell": "卖出",
		"action.cut": "割肉",
		"action.hold": "持有",
		"action.trim_on_rebound": "反弹减仓",
		"action.t_only": "仅T+0",
		"action.add_only_on_trigger": "触发加仓",
		"action.reject": "不加",
		"action.watch": "观望",
		"action.abstain": "弃权",
		"driver.technical": "技术面",
		"driver.fundamental": "基本面",
		"driver.sentiment": "情绪面",
		"driver.mixed": "混合",
		"driver.risk_rule": "风控规则",
		"driver.catalyst": "催化",
		"driver.influencer": "影响力",
		"driver.macro": "宏观",
		"driver.peer": "同行",
		"exe.followed": "遵守了计划",
		"exe.not_followed": "没按计划",
		"exe.unknown": "未标注",
		"align.same": "与计划同向",
		"align.opposite": "与计划反向",
		"align.other": "计划未指向买卖",
		"emo.fomo": "追高冲动",
		"emo.revenge": "报复性",
		"emo.averaging_down": "摊薄冲动",
		"emo.fear": "恐慌",
		"emo.euphoria": "亢奋",
		"emo.calm": "平静",
		"emo.mixed": "混合",
		"filter.all": "全部",
		"filter.miss": "无当日计划",
		"filter.unverified": "计划未核验",
		"filter.sold": "卖出复盘",
		"filter.dec": "有当日计划",
		"t1.up": "涨",
		"t1.down": "跌",
		"t1.soldEarly": "卖飞",
		"t1.soldRight": "卖对",
		"t1.flat": "持平",
		"time.today": "今天",
		"time.yesterday": "昨天",
		"time.daysAgo": "{days}天前",
		"time.date": "{month}月{day}日",
		"time.weekday.0": "周日",
		"time.weekday.1": "周一",
		"time.weekday.2": "周二",
		"time.weekday.3": "周三",
		"time.weekday.4": "周四",
		"time.weekday.5": "周五",
		"time.weekday.6": "周六",
		"trace.title": "决策轨迹",
		"trace.subtitle": "一笔真实成交 + 当时写下的计划 + 官方收盘给的结果",
		"trace.staleSuffix": " · 更新失败,显示此前快照",
		"trace.unreadable": "读不到工作区的 portfolio.json(CLAWOCK_WORKSPACE 未指向 clawock 工作区,或账本无法解析),不是没有成交",
		"trace.titleWithPlan": "决策轨迹 · {date}",
		"trace.titleNoPlan": "决策轨迹 · 无当日计划",
		"trace.titleLedgerUnavailable": "决策轨迹 · 计划未核验",
		"trace.ledgerUnavailable": "决策账本无法读取或解析",
		"trace.planThen": "当时的计划",
		"trace.noPlanRecord": "这一天没有该标的的计划记录",
		"trace.realFill": "真实成交",
		"trace.t1Close": "T+1 收盘",
		"trace.t1Pending": "T+1 未判",
		"trace.reconstructedFill": "建仓占位(账本之前已持有,无成交)",
		"trace.t1Reconstructed": "建仓占位 · 不判 T+1",
		"trace.unpaired": "这笔成交在决策账本里找不到前后 3 天的同标的计划:成交是真的,当时的判断没有留下记录。",
		"trace.sharesAt": " 股 @ ",
		"trace.shares": " 股",
		"trace.confidence": " · 信心 ",
		"trace.trigger": "触发条件: ",
		"trace.selfGrade": "账本自评: ",
		"trace.realized": "本笔已实现",
		"trace.pnl": "本笔盈亏",
		"trace.openPosition": "持仓中 · 盈亏未知",
		"trace.closedPosition": "该持仓已清",
		"trace.floating": "该持仓当前浮动 ({ticker} 全仓,非本笔)",
		"trace.why": "为什么 ",
		"trace.emotion": "情绪 ",
		"trace.note": "备注 ",
		"trace.holding": "持仓",
		"trace.opposite": "反向",
		"trace.market.hk": "港",
		"trace.market.us": "美",
		"trace.partial": "部分合计",
		"trace.omittedTrades": "{count} 条成交记录无法读取",
		"trace.realizedUsd": "已实现 (USD 等值)",
		"trace.realizedUsdNoRate": "已实现 (USD 等值 · HKD 未折算)",
		"trace.t1Tally": "T+1 卖飞/卖对/持平 · 判出 {rated}/{sells} 笔卖出",
		"trace.t1Sideless": " · {sideless} 笔无侧向",
		"trace.matched": "有当日计划",
		"trace.reversed": " · 反向 {reversed}",
		"trace.more": "显示更早的 {fills} 笔成交",
		"trace.less": "收起,只显示最近 {groups} 组",
		"trace.empty": "没有符合条件的成交",
		"trace.fillCount": "{count} 笔成交",
		"trace.placeholderCount": "{count} 笔建仓占位（无成交）",
		"trace.dateUnknown": "日期未知",
		"balance.loading": "余额加载中",
		"balance.unconfigured": "未配置",
		"balance.unconfiguredKey": "未配置 API Key",
		"balance.fetchFailed": "余额获取失败",
		"balance.windowsUsed": "配额窗口已使用",
		"balance.used": "已用",
		"balance.usedValue": "已用 {percent}",
		"balance.apiBalance": "API 余额",
		"balance.balanceShort": "余额",
		"balance.staleShort": "旧读数",
		"balance.granted": "赠金 ",
		"balance.toppedUp": "充值 ",
		"balance.insufficient": "官方接口判定余额不足",
		"balance.staleWith": "刷新失败,显示最近一次: {message}",
		"balance.stale": "刷新失败,显示最近一次",
		"balance.staleAt": "刷新失败,显示 {time} 的读数",
		"balance.windowAt": "窗口已使用达 {percent}%",
		"balance.lowMoney": "余额偏低,低于阈值 {amount}",
		"balance.panelTitle": "各模型服务余额",
		"balance.panelHeading": "API 余额",
		"balance.refreshAll": "刷新全部余额",
		"balance.refreshNow": "立即刷新",
		"balance.readFailed": "余额读取失败:{message}",
		"balance.reading": "正在读取各服务余额…",
		"balance.noProviders": "没有可用的余额来源",
		"balance.otherProviders": "(点击查看其他服务)",
		"balance.unknownError": "未知错误",
		"balance.windowNote": "{label} 已用 {percent}%",
		"balance.windowNoteReset": "{label} 已用 {percent}%,{reset} 重置",
		"balance.window.week": "周",
		"balance.window.days": "{n}天",
		"balance.window.hours": "{n}h",
		"balance.window.minutes": "{n}m",
		"balance.reset.today": "今天 {time}",
		"balance.reset.tomorrow": "明天 {time}",
		"balance.reset.dated": "{date} {weekday} {time}",
		"balance.reset.todayOnly": "今天",
		"balance.reset.tomorrowOnly": "明天",
		"balance.reset.dateOnly": "{date}",
		"queue.name": "任务",
		"queue.panelTitle": "派发任务队列",
		"queue.panelHeading": "派发队列",
		"queue.refresh": "刷新任务队列",
		"queue.running": "在跑 {n}",
		"queue.slotsHeading": "运行槽 · 按 agent",
		"queue.lane": "{agent} {used}/{max}",
		"queue.laneNoMax": "{agent} {used}",
		"queue.lanesTitle": "运行槽按 agent 分:每个 agent 只用自己的槽,互不挤占;排队看各自那一格",
		"queue.queued": "排队 {n}",
		"queue.memoryWait": "等内存 {n}",
		"queue.quotaWait": "等额度 {n}",
		"queue.retryWait": "等重试 {n}",
		"queue.idle": "没有在跑的任务",
		"queue.readFailed": "任务队列读取失败:{message}",
		"queue.staleWith": "刷新失败,显示最近一次: {message}",
		"queue.state.running": "运行中",
		"queue.state.runningSlot": "运行中 · 槽 {slot}",
		"queue.state.starting": "启动中",
		"queue.wait.lock": "等 {agent} 锁",
		"queue.wait.slot": "等 {agent} 运行槽",
		"queue.wait.memory": "等内存",
		"queue.wait.quota": "等额度 · {time} 续跑",
		"queue.wait.quotaNoTime": "等额度",
		"queue.wait.retry": "重试等待 · {time}",
		"queue.wait.retryNoTime": "重试等待",
		"queue.wait.later": "等待至 {time} 续跑",
		"queue.wait.laterNoTime": "延后等待",
		"queue.laterWait": "等续跑 {n}",
		"queue.meta": "{agent} · {model}",
		"queue.run": "已跑 {elapsed} · 第 {attempts} 次",
		"queue.stalls": "卡死 {n}",
		"queue.waitHeading": "排队 / 等待",
		"queue.noneRunning": "没有占用运行槽的任务",
		"queue.noneWaiting": "没有排队或等待的任务",
		"queue.recentHeading": "最近结束",
		"queue.waited": "首次排队 {time}",
		"queue.d.waited": "首次排队",
		"queue.waitUnknown": "排队耗时未记录",
		"queue.execution.ok": "执行完成",
		"queue.execution.failed": "执行失败",
		"queue.execution.cancelled": "已取消",
		"queue.execution.timeout": "已超时",
		"queue.execution.blocked": "执行受阻",
		"queue.execution.quota": "额度中止",
		"queue.execution.queued": "未启动",
		"queue.execution.unknown": "结果未明",
		"queue.report.DONE": "任务：完成",
		"queue.report.claimedDone": "任务：自报完成",
		"queue.report.PARTIAL": "任务：部分完成",
		"queue.report.BLOCKED": "任务：受阻",
		"queue.report.unknown": "任务：未报告",
		"queue.statusLegend": "前项是 runner 对执行过程的判决；“任务”是模型最终报告。执行完成但任务部分完成或受阻，表示机器运行正常、工作尚未做完。",
		"queue.patrol.waitSlot": "等空闲运行槽",
		"queue.patrol.giveWay": "让手工任务先行",
		"queue.patrol.memory": "内存不足，暂缓",
		"queue.patrol.memoryUnread": "读不到内存，暂缓",
		"queue.patrol.otherReason": "让路（原因见原始记录）",
		"queue.patrol.wrapUp": "收尾后让路",
		"queue.patrol.forTask": "等待中的任务 {id}",
		"queue.round.preempted": "让路取消",
		"queue.round.yielded": "让路收尾",
		"queue.round.name": "{round} · {axis}",
		"queue.round.candidate": "候选 {n}",
		"queue.round.digest": "汇总 {n}",
		"queue.round.comment": "补充 {n}",
		"queue.round.filed": "本轮提报：{what}",
		"queue.round.issueCount": "提报 {n}",
		"queue.round.openIssue": "查看提报 {issue}（新标签页）",
		"queue.patrol.remaining": "还剩 {time}",
		"queue.patrol.due": "已到计划时间",
		"queue.a.fullLog": "最近 80 行",
		"queue.a.fullLogTitle": "查看日志（内联最近 80 行，可打开完整文件）",
		"queue.a.logNoDir": "宿主未报告派发目录；更新插件并重启 dsh 后再看日志。",
		"queue.a.logInline80": "内联显示最近 80 行。",
		"queue.a.logNoSession": "此页没有会话，文件预览不可用；内联显示最近 80 行。",
		"queue.a.logNoService": "这个 dsh 没有文件预览；内联显示最近 80 行。",
		"queue.a.logPreviewFailed": "预览打不开：{message}；已显示最近 80 行。",
		"queue.a.openFullFile": "打开完整文件",
		"queue.chip.elapsed": "已跑 {time}",
		"queue.chip.took": "用时 {time}",
		"queue.chip.cost": "估算费用（按 API 价，非实际扣费）",
		"queue.chip.unpriced": "未定价",
		"queue.rhythm.done": "完成 {n}",
		"queue.rhythm.partial": "部分 {n}",
		"queue.rhythm.failed": "失败 {n}",
		"queue.rhythm.yielded": "让路 {n}",
		"queue.rhythm.unknown": "未明 {n}",
		"queue.coverage.title": "巡检覆盖",
		"queue.coverage.open": "打开巡检覆盖详情",
		"queue.coverage.back": "返回巡检",
		"queue.coverage.needsLook": "需要看一眼",
		"queue.coverage.byRotation": "按上次运行",
		"queue.coverage.openAreas": "{n} 个 area 有未决",
		"queue.coverage.openLenses": "{n} 个 lens 有未决",
		"queue.coverage.openNone": "无未决",
		"queue.coverage.openUnknown": "未决数未知",
		"signal.icon": "工作台",
		"signal.rowLabel": "工作台，{n} 件待处理，最旧 {time}",
		"time.minuteOne": "{n} 分钟",
		"time.minuteMany": "{n} 分钟",
		"time.hourOne": "{n} 小时",
		"time.hourMany": "{n} 小时",
		"time.hoursMinutes": "{h} 小时 {m} 分钟",
		"time.dayOne": "{n} 天",
		"time.dayMany": "{n} 天",
		"time.daysHours": "{d} 天 {h} 小时",
		"workbench.title": "工作台",
		"workbench.tab.aria": "工作台视图",
		"workbench.tab.tasks": "任务",
		"workbench.tab.providers": "提供方",
		"workbench.tab.overview": "概况",
		"workbench.sub.tasks": "待处理 {n} · 最早 {age}",
		"workbench.sub.providers": "{n} 个提供方 · {alerts} 告警",
		"workbench.sub.providersOne": "{n} 个提供方 · 1 告警",
		"workbench.sub.overview": "上轮 {time} · {n} 未决",
		"workbench.overview.patrol": "巡检",
		"workbench.overview.stats": "统计",
		"workbench.overview.lastRound": "最近轮次",
		"workbench.overview.coverage": "覆盖",
		"workbench.overview.unresolved": "未决",
		"workbench.overview.cadence": "节奏",
		"workbench.overview.areaCount": "area ×{n}",
		"workbench.overview.lensCount": "lens ×{n}",
		"workbench.overview.every": "每 {every} · 下次 {time}",
		"workbench.overview.noPatrol": "巡检还没跑过 · 下次计划 {time}",
		"workbench.overview.done": "完成 {n}",
		"workbench.overview.open": "部分或未完成 {n}",
		"workbench.overview.noData": "暂无用量数据",
		"workbench.overview.loading": "正在读取统计…",
		"workbench.overview.unavailable": "统计读取失败：{message}",
		"workbench.overview.history": "历史任务",
		"workbench.overview.historySummary": "{n} 条已结束",
		"workbench.history.limit": "仅显示宿主最近 5 条已结束任务；更早的运行不在此视图。",
		"workbench.history.costNote": "花费统一以美元显示，按 API 目录价估算。",
		"workbench.history.all": "打开任务队列",
		"workbench.history.empty": "还没有已结束的任务",
		"workbench.history.rowAria": "{title}，{state}，花费 {cost}",
		"workbench.history.today": "今天",
		"workbench.history.yesterday": "昨天",
		"workbench.provider.state.ok": "正常",
		"workbench.provider.state.warn": "接近上限",
		"workbench.provider.state.alert": "告警",
		"workbench.provider.state.exhausted": "已用尽",
		"workbench.provider.state.free": "免费",
		"workbench.provider.state.unknown": "数据不可用",
		"workbench.provider.balance": "余额 {amount}",
		"workbench.provider.credit": "赠 {amount}",
		"workbench.provider.pin": "置顶 {name}",
		"workbench.provider.unpin": "取消置顶 {name}",
		"workbench.provider.to": "至 {time}",
		"workbench.provider.noWindow": "无窗口 · 无余额",
		"workbench.overview.noHost": "此宿主没有统计接口",
		"workbench.tab.tasksAria": "任务，{n} 件待办",
		"workbench.tab.providersAria": "提供方，{n} 个异常",
		"workbench.tab.providersClear": "提供方，无异常",
		"workbench.tab.providersOne": "提供方，1 个异常",
		"workbench.refresh.tasks": "刷新巡检",
		"workbench.refresh.providers": "刷新额度",
		"workbench.provider.alert": "异常",
		"workbench.provider.alertAria": "提供方异常：{names}",
		"workbench.provider.alertCount": "{n} 个告警",
		"workbench.provider.alertCountOne": "1 个告警",
		"workbench.labelAlert": "工作台 · {alerts}",
		"workbench.provider.empty": "还没有配置 provider",
		"workbench.provider.emptyHint": "在 Settings 里添加 API Key",
		"workbench.provider.readFailed": "额度读取失败：{message}",
		"workbench.group.more": "还有 {n} 条 ›",
		"workbench.retry": "重试",
		"workbench.retryAdvice": "点「重试」或右上角刷新再试一次；仍失败请查看 dsh 日志。",
		"workbench.updated": "刚刚更新",
		"workbench.group.stuck": "卡住 {n}",
		"workbench.group.live": "活跃 {n}",
		"workbench.group.pendingOldest": "待处理 {n} · 最早 {age}",
		"workbench.groupBy.aria": "任务分组方式",
		"workbench.groupBy.status": "按状态",
		"workbench.groupBy.source": "按来源",
		"workbench.groupBy.other": "其他任务",
		"workbench.close": "关闭工作台，返回会话",
		"workbench.empty.title": "暂无待办",
		"workbench.empty.body": "需要处理的任务会出现在这里。",
		"workbench.empty.meta": "上次巡检 {time} · 无未决",
		"workbench.empty.metaUnknown": "还没有巡检记录",
		"workbench.fold.coverage": "巡检覆盖 {n} 个 area 有未决 ›",
		"workbench.fold.coverageUnknown": "巡检覆盖 未读 ›",
		"workbench.rowAria": "{title}，已等 {time}",
		"workbench.select": "选择一件任务",
		"workbench.info.none": "没有记录",
		"workbench.title.more": "展开完整标题",
		"workbench.title.less": "收起标题",
		"workbench.back": "返回队列",
		"workbench.back.overview": "返回概览",
		"queue.coverage.areas": "未决问题 · 按 area",
		"queue.coverage.areaNote": "按 issue 标签归属，不是巡检覆盖。",
		"queue.coverage.clear": "无未决",
		"queue.coverage.lenses": "轮次 · 按 lens",
		"queue.coverage.lensNote": "记录含失败/中断，不是代码覆盖率。",
		"queue.coverage.col.last": "上次",
		"queue.coverage.col.runs": "记录",
		"queue.coverage.col.open": "未决",
		"queue.coverage.records": "{n} 条轮次记录",
		"queue.coverage.rejected": "另有 {n} 条损坏未计",
		"queue.coverage.since": "自 {date} 起",
		"queue.coverage.issuesAt": "issue 快照 {date}",
		"queue.coverage.unreadable": "rounds.tsv 读不到或超出读取上限，轮次记录未知。",
		"queue.coverage.issuesUnreadable": "读不到 GitHub 的巡检 issue，未决数未知。",
		"queue.coverage.inventoryUnreadable": "读不到 lens/area 清单，下表可能不全。",
		"queue.coverage.unknown": "未知",
		"queue.coverage.notRecorded": "可读历史里没有记录（不等于没巡检过）",
		"queue.patrolHeading": "巡检",
		"queue.patrol.open": "打开巡检详情",
		"queue.patrol.back": "返回队列",
		"queue.patrolRound": "当前轮次 {round}",
		"queue.roundsHeading": "最近几轮",
		"queue.patrol.kpi.latest": "最近一轮",
		"queue.patrol.kpi.areas": "未决 area",
		"queue.patrol.kpi.lenses": "未决 lens",
		"queue.patrol.kpi.rounds": "轮次",
		"queue.patrol.kpi.roundsCaption": "最近记录",
		"queue.patrol.kpi.none": "还没有记录",
		"queue.patrol.kpi.noneOpen": "无未决",
		"queue.patrol.kpi.open": "有未决",
		"queue.patrol.kpi.unknown": "未决数未知",
		"queue.patrol.section.outcome": "结果",
		"queue.patrol.section.rounds": "轮次",
		"queue.patrol.section.coverage": "覆盖",
		"queue.patrol.section.rotation": "模型轮转",
		"queue.patrol.rotation.now": "本轮",
		"queue.patrol.rotation.last": "上一轮",
		"queue.patrol.rotation.pool": "自由池",
		"queue.patrol.rotation.poolEmpty": "自由池未配置",
		"queue.patrol.rotation.current": "轮转中",
		"queue.patrol.rotation.next": "下一个",
		"queue.patrol.rotation.none": "还没开跑",
		"queue.patrol.rotation.running": "运行中",
		"queue.patrol.rotation.waiting": "等下一轮",
		"queue.patrol.rotation.model": "模型",
		"queue.patrol.rotation.agent": "执行器",
		"queue.patrol.count.rounds": "{n} 轮",
		"queue.patrol.count.records": "{n} 条",
		"queue.patrol.running": "巡检运行中",
		"queue.patrol.yielding": "巡检让路中",
		"queue.patrol.waiting": "巡检等待下一轮",
		"queue.patrol.waitingUntil": "巡检 {time} 开下一轮",
		"queue.patrol.stopped": "巡检已停",
		"queue.patrol.unknown": "巡检状态未知",
		"queue.patrolState.running": "运行中",
		"queue.patrolState.yielding": "让路中",
		"queue.patrolState.waiting": "等下一轮",
		"queue.patrolState.waitingUntil": "{time} 开下一轮",
		"queue.patrolState.stopped": "已停",
		"queue.patrolState.unknown": "状态未知",
		"queue.duration.minutes": "{m} 分",
		"queue.duration.hours": "{h} 小时 {m} 分",
		"queue.ago.now": "刚刚",
		"queue.ago.minutes": "{m} 分钟前",
		"queue.ago.hours": "{h} 小时前",
		"queue.ago.days": "{d} 天前",
		"queue.wait.lockAt": "等 {agent} 锁 · 第 {n} 位",
		"queue.state.cancelling": "取消中",
		"queue.attempt": "第 {n} 次",
		"queue.slotCount": "槽 {used}/{max}",
		"queue.tag.running": "运行中",
		"queue.tag.runningSlot": "运行 · 槽 {slot}",
		"queue.tag.starting": "启动中",
		"queue.tag.cancelling": "取消中",
		"queue.tag.queued": "排队",
		"queue.tag.queuedAt": "排队 #{n}",
		"queue.tag.slot": "等运行槽",
		"queue.tag.memory": "等内存",
		"queue.tag.quota": "等额度",
		"queue.tag.retry": "重试等待",
		"queue.tag.later": "延后等待",
		"queue.fact.wakes": "{time} 续跑",
		"queue.fact.startedAt": "{time} 开始",
		"queue.fact.queuedAt": "{time} 起排队",
		"queue.chip.waiting": "已等 {time}",
		"queue.fallback": "fallback",
		"queue.patrolTag": "巡检",
		"queue.noRunnerApi": "无 RUNNER_API 2：不在排队顺序里，不能调整顺序或模型",
		"queue.holderOther": "锁被 {id} 占着",
		"queue.holderUnnamed": "锁被占着，但没有登记持有者（刚好在拿锁，或不是当前 runner 起的任务）",
		"queue.quotaHint": "额度用尽，{time} 恢复（{by} 触发）；其余任务等到那时再排",
		"queue.ops.missing": "ops 入口不可用，操作已停用：{error}",
		"queue.ops.skew": "ops 入口与仓库不一致（主机 {host} / 仓库 {repo}），运行 ops/host/install_task_queue_ops.sh",
		"queue.ops.version": "ops {v}",
		"queue.ops.footer": "ops {v} · runner api {runner}",
		"queue.ch.weixin": "微信",
		"queue.ch.telegram": "Telegram",
		"queue.notify.sent": "{ch} 已送达",
		"queue.notify.failed": "{ch} 失败",
		"queue.notify.planned": "{ch} 结束时通知",
		"queue.d.place": "排队",
		"queue.d.placeValue": "{agent} 队列第 {n} 位",
		"queue.d.protected": "已等满公平窗口，不会被插队",
		"queue.d.priorityValue": "优先级 {n}",
		"queue.d.queued": "开始排队",
		"queue.d.notify": "通知",
		"queue.d.notifyNone": "不通知",
		"queue.d.runner": "Runner",
		"queue.d.session": "会话",
		"queue.d.fallbackFrom": "请求 {model}，已切换",
		"queue.d.effortDefault": "默认",
		"queue.a.top": "置顶",
		"queue.a.up": "上移",
		"queue.a.upOf": "上移 {name}",
		"queue.a.down": "下移",
		"queue.a.model": "换模型",
		"queue.a.wrapup": "体面收尾",
		"queue.a.wrapupTitle": "排队一条收尾指令：做完当前一步后提交已完成的部分并输出 STATUS",
		"queue.a.cancel": "取消",
		"queue.a.cancelConfirm": "确认取消",
		"queue.a.retry": "重试",
		"queue.a.log": "日志",
		"queue.a.save": "保存",
		"queue.a.close": "关闭",
		"queue.a.modelHint": "下一次尝试生效；正在跑的这一步不受影响。",
		"queue.a.cancelQueued": "它还没开始：取消没有损失。再点一次确认。",
		"queue.a.cancelSleeping": "它在等额度/重试：取消后不再续跑，会话保留可 resume。再点一次确认。",
		"queue.a.cancelRunning": "它正在跑：本轮进度会丢；会话 {session} 可用 --resume 续。再点一次确认。",
		"queue.a.dismissConfirm": "保留原状",
		"queue.a.reading": "读取中…",
		"queue.a.readFailed": "读取失败：{message}",
		"queue.r.failed": "没成功：{message}",
		"queue.r.cancelledQueued": "已取消（尚未开始，无损失）",
		"queue.r.cancelledRunning": "已停止，本轮进度已丢；续跑：{resume}",
		"queue.r.cancelledNoSession": "已停止（还没有会话可续）",
		"queue.r.priority": "现在排第 {n} 位（共 {total}）",
		"queue.r.model": "下一次尝试：{model} · {effort}",
		"queue.r.retry": "已作为新任务续跑：{id}",
		"queue.r.wrapup": "收尾指令已排队：当前一步结束后送达",
		"queue.back": "返回额度与队列",
		"queue.d.open": "查看任务详情",
		"queue.d.live": "进行中",
		"queue.d.ended": "已结束",
		"queue.d.agent": "Agent",
		"queue.d.model": "模型",
		"queue.d.started": "开始",
		"queue.d.elapsed": "已运行",
		"queue.d.took": "用时",
		"queue.d.endedAt": "结束",
		"queue.d.resumes": "续跑",
		"queue.d.attempts": "尝试次数",
		"queue.d.stalls": "判卡死",
		"queue.d.stallsValue": "{n} 次(静默无进展,已自动重试)",
		"queue.d.latest": "最近事件",
		"queue.d.id": "任务 ID",
		"queue.d.summary": "结果摘要",
		"queue.d.noSummary": "没有留下结果摘要",
		"panel.title": "额度 · 队列",
		"panel.aria": "各 provider 的额度与派发队列",
		"panel.back": "返回侧栏",
		"panel.refresh": "刷新额度与队列",
		"panel.activeHeading": "进行中",
		"panel.quotaHeading": "额度",
		"panel.digest.idle": "空闲",
		"panel.digest.allClear": "额度正常",
		"panel.digest.patrolFailStreak": "巡检连败 {n} 轮",
		"panel.digest.opsProblem": "ops 异常",
		"panel.patrol.rhythm": "近 {n} 轮：{summary}",
		"panel.patrol.streak": "{state} ×{n}",
		"panel.patrol.streakLatest": "最近 {time}",
		"panel.patrol.streakSpan": "最近 {latest}（至 {oldest}）",
		"panel.patrol.streakAvg": "均 {time}",
		"panel.plan.anthropic": "Anthropic 订阅",
		"panel.plan.chatgpt": "ChatGPT 订阅",
		"panel.plan.freePool": "无 provider · 免费池",
		"panel.plan.gemini": "Gemini 订阅",
		"balance.staleMinutes": "刷新失败，显示 {minutes} 分钟前的读数",
		"panel.plan.deepseek": "本机 API 账户",
		"panel.plan.minimax": "Token Plan · 源：OpenClaw 配置",
		"panel.pool": "池 {current} → 下一个 {next}",
		"panel.poolOrder": "（表序）",
		"panel.poolSize": "池内 {n} 个",
		"panel.poolSwap": "{n} 个免费模型同档互替",
		"panel.poolUnread": "池文件未读到（需 host 半边新版，重启 dsh 后可见）",
		"queue.verdict.done": "完成",
		"queue.verdict.partial": "部分完成",
		"queue.verdict.blocked": "受阻",
		"queue.verdict.failed": "失败",
		"queue.verdict.timeout": "超时",
		"queue.verdict.cancelled": "已取消",
		"queue.verdict.quota": "额度中止",
		"queue.verdict.noReport": "无报告",
		"queue.verdict.notStarted": "未启动",
		"queue.verdict.unknown": "未明",
		"queue.fallbackMark": "回退",
		"queue.fallbackTitle": "回退：请求的是 {requested}",
		"queue.chip.free": "免费",
		"queue.notify.unknown": "{ch} 无回执",
		"queue.receiptLegend": "以 runner 写入 result.env 的回执为准（openclaw 发送成功/失败）；无回执 = 未知，不当作已送达",
		"panel.q.idle": "闲",
		"panel.q.run": "运行 {n}",
		"panel.q.queued": "排队 {n}",
		"panel.q.quota": "等额度 {n}",
		"panel.q.wait": "等待 {n}",
		"panel.free": "免费",
		"panel.staleAt": "刷新失败（{message}），显示 {time} 的读数",
		"panel.openGroup": "打开 {name} 的额度与队列",
		"panel.railTitle": "额度 · 队列：{summary}",
		"panel.warn": "有窗口到阈值或有任务在睡额度",
		"panel.queueLoading": "正在读取派发队列…",
		"panel.queueUnavailable": "此主机没有派发队列；额度仍可查看。",
		"panel.noSources": "没有可显示的额度或派发来源。",
		"queue.wait.quotaBoth": "等到 {time}（窗口 {reset} +{pad}m 缓冲）",
		"queue.wait.quotaNoWindow": "等到 {time}（窗口重置时刻未读到）",
		"queue.d.cost": "花费",
		"queue.d.costFree": "免费（opencode 免费池）",
		"queue.d.costUnpriced": "—（该模型没有价目，不估）",
		"queue.d.costLive": "截至上一次尝试结束",
		"queue.d.tokens": "Tokens",
		"queue.d.deadline": "截止",
		"queue.a.confirmLabel": "确认 {label}",
		"queue.a.brief": "任务书",
		"queue.a.briefTitle": "在右侧文件预览打开 prompt.md（只读）",
		"queue.a.deadline": "截止 +2h",
		"queue.a.attempts": "重试 +1",
		"queue.a.resumes": "续跑 +1",
		"queue.a.deadlineShort": "+2h",
		"queue.a.attemptsShort": "+1",
		"queue.a.resumesShort": "+1",
		"queue.a.deadlineConfirm": "延长 deadline 2 小时：该任务占用队列的时间变长（上限：派发 + 72h）。{when} 再点一次确认。",
		"queue.a.attemptsConfirm": "多给一次失败/卡死重试：再失败会多跑一轮。{when} 再点一次确认。",
		"queue.a.resumesConfirm": "多给一次额度续跑：每次都会重放会话上下文，有成本（缓存读）。{when} 再点一次确认。",
		"queue.a.whenNow": "它在排队/等待：几秒内生效。",
		"queue.a.whenNext": "它在跑：本次尝试的时限不变，下一次尝试起生效。",
		"queue.a.budgetOld": "这个任务的 runner 是 api {api}：deadline 与重试预算在启动时定死，改了不会生效（api 3 起的任务才支持）。",
		"queue.timeline.heading": "进展时间线",
		"queue.timeline.source": "按已有记录的时间排列，旧任务可能缺少部分事件。",
		"queue.timeline.older": "本机队列 ops 尚未更新，暂时没有时间线。",
		"queue.timeline.missing": "运行日志缺失，只能显示已有记录。",
		"queue.timeline.cut": "部分历史未显示：日志 {bytes} 字节、事件 {count} 条；操作记录也可能截断。完整记录请打开日志与任务目录。",
		"queue.timeline.empty": "没有带时间的事件记录。",
		"queue.timeline.created": "派发",
		"queue.timeline.started": "启动",
		"queue.timeline.ended": "结束",
		"queue.timeline.lock_wait": "等待执行锁",
		"queue.timeline.lock_acquired": "取得执行锁",
		"queue.timeline.slot_wait": "等待执行槽",
		"queue.timeline.slot_acquired": "取得执行槽",
		"queue.timeline.memory_wait": "等待主机资源",
		"queue.timeline.queue": "队列顺序",
		"queue.timeline.attempt": "开始尝试",
		"queue.timeline.attempt_end": "尝试结束",
		"queue.timeline.quota": "等待额度",
		"queue.timeline.retry_wait": "等待重试",
		"queue.timeline.stall": "看门狗判定停滞",
		"queue.timeline.append_submitted": "追加提交",
		"queue.timeline.append_delivered": "投递追加",
		"queue.timeline.append_resume": "继续追加指令",
		"queue.timeline.append_dropped": "追加未投递",
		"queue.timeline.change": "设置变更",
		"queue.timeline.notification": "最新通知回执",
		"queue.brief.heading": "任务书与追加",
		"queue.brief.prompt": "任务书 prompt.md · {kb} KB",
		"queue.brief.append": "追加 #{number} · {stamp}",
		"queue.brief.delivered": "已投递",
		"queue.brief.pending": "待投递",
		"queue.brief.undelivered": "未投递（任务已结束，指令未生效）",
		"queue.brief.big": "原文 {kb} KB（预览里是完整文件；ops 读数已截断到 64 KB）",
		"queue.brief.noSession": "此页没有会话，文件预览不可用；内容已在本页内联显示。文件：{path}",
		"queue.brief.noService": "这个 dsh 没有文件预览；内容已在本页内联显示。文件：{path}",
		"queue.brief.noDir": "插件 host 半边是旧版，没有告诉任务目录在哪；重启 dsh 后才能打开任务书。",
		"queue.brief.failed": "预览打不开：{message}。文件：{path}",
		"queue.brief.opened": "已在右侧预览打开 {file}",
		"queue.brief.appendFull": "展开全文",
		"queue.brief.openFull": "打开完整文件",
		"queue.brief.appendTruncated": "内联只到上限，完整文件见链接。",
		"queue.d.sec.run": "运行设置",
		"queue.d.sec.allowance": "额度",
		"queue.d.sec.time": "时间",
		"queue.d.sec.usage": "用量",
		"queue.d.sec.end": "结束任务",
		"queue.d.sec.again": "再跑一次",
		"queue.d.sec.raw": "原始记录",
		"queue.d.region": "{name} 的详情",
		"queue.a.viewGroup": "查看（只读）",
		"queue.a.confirm": "确认",
		"queue.d.notRecorded": "未记录",
		"queue.d.retries": "重试",
		"queue.d.quotaResumes": "额度续跑",
		"queue.d.usedOf": "已用 {used} / {max}",
		"queue.d.slotOf": "槽 {slot} / {max}",
		"queue.d.slotValue": "槽 {slot}",
		"queue.d.source": "额度来源",
		"queue.d.windows": "窗口",
		"queue.d.pool": "免费池",
		"queue.d.quotaOut": "额度用尽",
		"queue.d.costFreeShort": "免费",
		"queue.d.costEstimate": "按 API 价估算，非实际扣费",
		"queue.d.tokensTotal": "共 {total}",
		"queue.d.tokensSplit": "输入 {in} · 缓存写 {w} · 缓存读 {r} · 输出 {out}",
		"queue.brief.needsHost": "追加列表要等插件 host 半边更新（需重启 dsh）；任务书本身可以打开。",
		"queue.brief.none": "没有追加",
		"queue.brief.readOnly": "只读：要改请用 dispatch.sh append（运行中加 --queue）",
		"queue.r.needsHost": "主机上的插件 host 半边是旧版，这个动作要重启 dsh 后才可用。",
		"stats.command": "派发任务与 token 统计（默认近 7 天，巡检不计）",
		"stats.title": "派发统计",
		"stats.cardTitle": "统计",
		"stats.window.days": "近 {n} 天",
		"stats.window.since": "{date} 起",
		"stats.window.all": "全部",
		"stats.window.patrol": "{window}（含巡检）",
		"stats.tasks": "{n} 项",
		"stats.tokens": "token {tokens}",
		"stats.costEstimate": "API {cost}",
		"stats.free": "免费",
		"stats.costUnpricedCount": "+{n} 未估价",
		"stats.costNoRunCount": "未起跑 {n}",
		"stats.costUsdNote": "≈ {cost} · USD 计价（API 目录价估算，不是实际扣费）",
		"stats.costZero": "{cost} · 已知零花费：任务有 token/花费记录且 COST_USD=0.00（不是缺数据）",
		"stats.metric.tasks": "任务",
		"stats.metric.tokens": "token",
		"stats.metric.cost": "API 估价",
		"stats.card.done": "完成 {done}/{settled}",
		"stats.card.live": "进行中 {n}",
		"stats.partial": "部分 {n}",
		"stats.unfinished": "未完成 {n}",
		"stats.live": "{n} 进行中",
		"stats.open": "打开统计",
		"stats.back": "返回队列",
		"stats.cardAria": "{title} · {window} · {tasks} · {tokens} · API {cost} · 完成 {done}/{settled} · 部分 {partial} · 未完成 {unfinished} · {open}",
		"stats.reading": "读取统计…",
		"stats.retry": "重试",
		"stats.tokenHeading": "Token / API 估价",
		"stats.doneHeading": "完成情况",
		"stats.agentsHeading": "按执行器",
		"stats.agentsSub": "Token / API 估价 · 完成情况",
		"stats.chart.title": "每日 token · 按 provider",
		"stats.chart.sub": "柱是 provider 堆叠 · 总高度 = 当天总计",
		"stats.chart.zero": "{n} 天没有任务，按 0 计（不是缺数据）",
		"stats.chart.unknown": "{n} 个任务未记录 token；柱是下界",
		"stats.chart.unknownShort": "{n} 个未记录",
		"stats.chart.aria": "每日 token：{days}；总计 {total}{unknown}。柱是 provider 堆叠，柱高是当天总计。",
		"stats.legend.done": "完成",
		"stats.legend.partial": "部分",
		"stats.legend.unfinished": "未完成",
		"stats.legend.live": "进行中",
		"stats.table.agent": "Agent",
		"stats.table.settled": "已结束",
		"stats.table.done": "完成",
		"stats.table.doneSettled": "完成/已结束",
		"stats.table.partial": "部分",
		"stats.table.unfinished": "未完成",
		"stats.table.tokens": "token · API 估价",
		"stats.title.count": "{n} 项",
		"stats.title.countLive": "{n} 项（进行中 {live}）",
		"stats.table.total": "合计",
		"stats.empty": "这段时间没有已结束的任务。",
		"stats.unavailable": "统计读取失败：{message}",
		"stats.headline.failed": "{window} · 读取失败",
		"stats.note.cost": "API 估价非订阅额度",
		"stats.usage": "用法：/dispatch-stats [7d|30d|all|YYYY-MM-DD] [patrol] [plain]（默认近 7 天，巡检不计；plain 用条形降级）",
		"stats.costTitle": "按任务结束时冻结的 token，以 API 目录价估算；不是订阅额度消耗"
	},
	en: {
		"action.buy": "Buy",
		"action.add": "Add",
		"action.trim": "Trim",
		"action.sell": "Sell",
		"action.cut": "Cut",
		"action.hold": "Hold",
		"action.trim_on_rebound": "Trim on rebound",
		"action.t_only": "T+0 only",
		"action.add_only_on_trigger": "Add on trigger",
		"action.reject": "No add",
		"action.watch": "Watch",
		"action.abstain": "Abstain",
		"driver.technical": "Technical",
		"driver.fundamental": "Fundamental",
		"driver.sentiment": "Sentiment",
		"driver.mixed": "Mixed",
		"driver.risk_rule": "Risk rule",
		"driver.catalyst": "Catalyst",
		"driver.influencer": "Influencer",
		"driver.macro": "Macro",
		"driver.peer": "Peer",
		"exe.followed": "Followed the plan",
		"exe.not_followed": "Did not follow",
		"exe.unknown": "Unmarked",
		"align.same": "Same side as plan",
		"align.opposite": "Against the plan",
		"align.other": "Plan was not a trade",
		"emo.fomo": "FOMO",
		"emo.revenge": "Revenge",
		"emo.averaging_down": "Averaging down",
		"emo.fear": "Fear",
		"emo.euphoria": "Euphoria",
		"emo.calm": "Calm",
		"emo.mixed": "Mixed",
		"filter.all": "All",
		"filter.miss": "No plan that day",
		"filter.unverified": "Plan unverified",
		"filter.sold": "Sell reviews",
		"filter.dec": "Had a plan",
		"t1.up": "up",
		"t1.down": "down",
		"t1.soldEarly": "sold too early",
		"t1.soldRight": "sold well",
		"t1.flat": "flat",
		"time.today": "today",
		"time.yesterday": "yesterday",
		"time.daysAgo": "{days}d ago",
		"time.date": "{month}/{day}",
		"time.weekday.0": "Sun",
		"time.weekday.1": "Mon",
		"time.weekday.2": "Tue",
		"time.weekday.3": "Wed",
		"time.weekday.4": "Thu",
		"time.weekday.5": "Fri",
		"time.weekday.6": "Sat",
		"trace.title": "Decision trace",
		"trace.subtitle": "A real fill + the plan written at the time + the official close",
		"trace.staleSuffix": " · refresh failed, showing the previous snapshot",
		"trace.unreadable": "Could not read the workspace's portfolio.json (CLAWOCK_WORKSPACE does not point at a clawock workspace, or the ledger does not parse) — this is not an empty ledger",
		"trace.titleWithPlan": "Decision trace · {date}",
		"trace.titleNoPlan": "Decision trace · no plan that day",
		"trace.titleLedgerUnavailable": "Decision trace · plan unverified",
		"trace.ledgerUnavailable": "Decision ledger could not be read or parsed",
		"trace.planThen": "The plan at the time",
		"trace.noPlanRecord": "No plan recorded for this ticker that day",
		"trace.realFill": "Real fill",
		"trace.t1Close": "T+1 close",
		"trace.t1Pending": "T+1 unjudged",
		"trace.reconstructedFill": "Opening lot (held before the ledger, no fill)",
		"trace.t1Reconstructed": "Opening lot · no T+1",
		"trace.unpaired": "No plan for this ticker within ±3 days in the decision ledger: the fill is real, the thinking left no record.",
		"trace.sharesAt": " shares @ ",
		"trace.shares": " shares",
		"trace.confidence": " · confidence ",
		"trace.trigger": "Trigger: ",
		"trace.selfGrade": "Ledger self-grade: ",
		"trace.realized": "Realized on this fill",
		"trace.pnl": "P&L on this fill",
		"trace.openPosition": "Open · P&L unavailable",
		"trace.closedPosition": "Position closed",
		"trace.floating": "This position is floating ({ticker} whole book, not this fill)",
		"trace.why": "Why ",
		"trace.emotion": "Emotion ",
		"trace.note": "Note ",
		"trace.holding": "Position",
		"trace.opposite": "Against plan",
		"trace.market.hk": "HK",
		"trace.market.us": "US",
		"trace.partial": "partial total",
		"trace.omittedTrades": "{count} trade rows unreadable",
		"trace.realizedUsd": "Realized (USD equivalent)",
		"trace.realizedUsdNoRate": "Realized (USD equivalent · HKD unconverted)",
		"trace.t1Tally": "T+1 sold-early/sold-well/flat · {rated}/{sells} sells judged",
		"trace.t1Sideless": " · {sideless} with no side",
		"trace.matched": "Had a plan that day",
		"trace.reversed": " · {reversed} against plan",
		"trace.more": "Show {fills} earlier fills",
		"trace.less": "Collapse to the latest {groups} groups",
		"trace.empty": "No fill matches this filter",
		"trace.fillCount": "{count} fills",
		"trace.placeholderCount": "Opening placeholders ({count})",
		"trace.dateUnknown": "Unknown date",
		"balance.loading": "Loading balance",
		"balance.unconfigured": "Not set",
		"balance.unconfiguredKey": "No API key configured",
		"balance.fetchFailed": "Balance unavailable",
		"balance.windowsUsed": "Quota windows in use",
		"balance.used": "used",
		"balance.usedValue": "{percent} used",
		"balance.apiBalance": "API balance",
		"balance.balanceShort": "balance",
		"balance.staleShort": "stale",
		"balance.granted": "Granted ",
		"balance.toppedUp": "Topped up ",
		"balance.insufficient": "The provider reports insufficient balance",
		"balance.staleWith": "Refresh failed, showing the last reading: {message}",
		"balance.stale": "Refresh failed, showing the last reading",
		"balance.staleAt": "Refresh failed; showing the reading of {time}",
		"balance.windowAt": "A window is at {percent}% used",
		"balance.lowMoney": "Balance low, below the {amount} threshold",
		"balance.panelTitle": "Model service balances",
		"balance.panelHeading": "API balance",
		"balance.refreshAll": "Refresh all balances",
		"balance.refreshNow": "Refresh now",
		"balance.readFailed": "Balance read failed: {message}",
		"balance.reading": "Reading balances…",
		"balance.noProviders": "No balance source is available",
		"balance.otherProviders": "(click for other services)",
		"balance.unknownError": "unknown error",
		"balance.windowNote": "{label} {percent}% used",
		"balance.windowNoteReset": "{label} {percent}% used, resets {reset}",
		"balance.window.week": "week",
		"balance.window.days": "{n}d",
		"balance.window.hours": "{n}h",
		"balance.window.minutes": "{n}m",
		"balance.reset.today": "today {time}",
		"balance.reset.tomorrow": "tomorrow {time}",
		"balance.reset.dated": "{date} {weekday} {time}",
		"balance.reset.todayOnly": "today",
		"balance.reset.tomorrowOnly": "tomorrow",
		"balance.reset.dateOnly": "{date}",
		"queue.name": "Tasks",
		"queue.panelTitle": "Dispatch task queue",
		"queue.panelHeading": "Dispatch queue",
		"queue.refresh": "Refresh the task queue",
		"queue.running": "{n} running",
		"queue.slotsHeading": "Run slots · per agent",
		"queue.lane": "{agent} {used}/{max}",
		"queue.laneNoMax": "{agent} {used}",
		"queue.lanesTitle": "Run slots are per agent: each agent only uses its own, so a queue is about that agent alone",
		"queue.queued": "{n} queued",
		"queue.memoryWait": "{n} waiting on memory",
		"queue.quotaWait": "{n} waiting on quota",
		"queue.retryWait": "{n} waiting to retry",
		"queue.idle": "No task running",
		"queue.readFailed": "Task queue read failed: {message}",
		"queue.staleWith": "Refresh failed, showing the last read: {message}",
		"queue.state.running": "running",
		"queue.state.runningSlot": "running · slot {slot}",
		"queue.state.starting": "starting",
		"queue.wait.lock": "waiting for the {agent} lock",
		"queue.wait.slot": "waiting for a {agent} run slot",
		"queue.wait.memory": "waiting for memory",
		"queue.wait.quota": "quota wait · resumes {time}",
		"queue.wait.quotaNoTime": "quota wait",
		"queue.wait.retry": "retry wait · {time}",
		"queue.wait.retryNoTime": "retry wait",
		"queue.wait.later": "waiting to resume at {time}",
		"queue.wait.laterNoTime": "waiting to resume",
		"queue.laterWait": "{n} waiting to resume",
		"queue.meta": "{agent} · {model}",
		"queue.run": "{elapsed} · attempt {attempts}",
		"queue.stalls": "{n} stalled",
		"queue.waitHeading": "Queued / waiting",
		"queue.noneRunning": "No task holds a slot",
		"queue.noneWaiting": "Nothing queued or waiting",
		"queue.recentHeading": "Recently ended",
		"queue.waited": "first queue wait {time}",
		"queue.d.waited": "Queue wait",
		"queue.waitUnknown": "queue wait not recorded",
		"queue.execution.ok": "Execution complete",
		"queue.execution.failed": "Execution failed",
		"queue.execution.cancelled": "Cancelled",
		"queue.execution.timeout": "Timed out",
		"queue.execution.blocked": "Execution blocked",
		"queue.execution.quota": "Stopped on quota",
		"queue.execution.queued": "Never started",
		"queue.execution.unknown": "Result unknown",
		"queue.report.DONE": "Task: complete",
		"queue.report.claimedDone": "Task: reports complete",
		"queue.report.PARTIAL": "Task: partial",
		"queue.report.BLOCKED": "Task: blocked",
		"queue.report.unknown": "Task: no report",
		"queue.statusLegend": "The first status is the runner’s execution verdict. “Task” is the model’s final report. Execution can complete while the task remains partial or blocked.",
		"queue.patrol.waitSlot": "Waiting for a free run slot",
		"queue.patrol.giveWay": "Giving way to manual tasks",
		"queue.patrol.memory": "Low memory, deferred",
		"queue.patrol.memoryUnread": "Memory unreadable, deferred",
		"queue.patrol.otherReason": "Giving way (reason in the raw log)",
		"queue.patrol.wrapUp": "Wrapping up to give way",
		"queue.patrol.forTask": "Waiting task {id}",
		"queue.round.preempted": "Cancelled to give way",
		"queue.round.yielded": "Wrapped up to give way",
		"queue.round.name": "{round} · {axis}",
		"queue.round.candidate": "{n} candidates",
		"queue.round.digest": "digest {n}",
		"queue.round.comment": "{n} added",
		"queue.round.filed": "filed this round: {what}",
		"queue.round.issueCount": "{n} filed",
		"queue.round.openIssue": "Open finding {issue} (new tab)",
		"queue.patrol.remaining": "{time} remaining",
		"queue.patrol.due": "scheduled time reached",
		"queue.a.fullLog": "Last 80 lines",
		"queue.a.fullLogTitle": "View the log (last 80 lines inline; open the full file)",
		"queue.a.logNoDir": "The host did not report the dispatch directory; update the plugin and restart dsh before viewing the log.",
		"queue.a.logInline80": "The last 80 lines are shown inline.",
		"queue.a.logNoSession": "This page has no conversation, so the file preview is unavailable; the last 80 lines are shown inline.",
		"queue.a.logNoService": "This dsh has no file preview; the last 80 lines are shown inline.",
		"queue.a.logPreviewFailed": "The preview could not open: {message}; the last 80 lines are shown inline.",
		"queue.a.openFullFile": "Open full file",
		"queue.chip.elapsed": "running {time}",
		"queue.chip.took": "took {time}",
		"queue.chip.cost": "Estimate at API prices, not a bill",
		"queue.chip.unpriced": "unpriced",
		"queue.rhythm.done": "{n} done",
		"queue.rhythm.partial": "{n} partial",
		"queue.rhythm.failed": "{n} failed",
		"queue.rhythm.yielded": "{n} yielded",
		"queue.rhythm.unknown": "{n} unknown",
		"queue.coverage.title": "Patrol coverage",
		"queue.coverage.open": "Open patrol coverage",
		"queue.coverage.back": "Back to patrol",
		"queue.coverage.needsLook": "Needs a look",
		"queue.coverage.byRotation": "By last run",
		"queue.coverage.openAreas": "{n} areas with open issues",
		"queue.coverage.openLenses": "{n} lenses with open issues",
		"queue.coverage.openNone": "nothing open",
		"queue.coverage.openUnknown": "open counts unknown",
		"signal.icon": "Workbench",
		"signal.rowLabel": "Workbench, {n} pending, oldest {time}",
		"time.minuteOne": "{n} minute",
		"time.minuteMany": "{n} minutes",
		"time.hourOne": "{n} hour",
		"time.hourMany": "{n} hours",
		"time.hoursMinutes": "{h}h {m}m",
		"time.dayOne": "{n} day",
		"time.dayMany": "{n} days",
		"time.daysHours": "{d}d {h}h",
		"workbench.title": "Workbench",
		"workbench.tab.aria": "Workbench views",
		"workbench.tab.tasks": "Tasks",
		"workbench.tab.providers": "Providers",
		"workbench.tab.overview": "Overview",
		"workbench.sub.tasks": "Needs attention {n} · oldest {age}",
		"workbench.sub.providers": "{n} providers · {alerts} alerts",
		"workbench.sub.providersOne": "{n} providers · 1 alert",
		"workbench.sub.overview": "last {time} · {n} unresolved",
		"workbench.overview.patrol": "Patrol",
		"workbench.overview.stats": "Stats",
		"workbench.overview.lastRound": "Last round",
		"workbench.overview.coverage": "Coverage",
		"workbench.overview.unresolved": "Unresolved",
		"workbench.overview.cadence": "Cadence",
		"workbench.overview.areaCount": "area ×{n}",
		"workbench.overview.lensCount": "lens ×{n}",
		"workbench.overview.every": "every {every} · next {time}",
		"workbench.overview.noPatrol": "Patrol hasn't run yet · next {time}",
		"workbench.overview.done": "Done {n}",
		"workbench.overview.open": "Partial or unfinished {n}",
		"workbench.overview.noData": "No usage data yet",
		"workbench.overview.loading": "Loading stats…",
		"workbench.overview.unavailable": "Could not read stats: {message}",
		"workbench.overview.history": "History",
		"workbench.overview.historySummary": "{n} ended",
		"workbench.history.limit": "Only the host's latest 5 ended tasks; older runs are not in this view.",
		"workbench.history.costNote": "Costs are estimated in USD using API list prices.",
		"workbench.history.all": "Open task queue",
		"workbench.history.empty": "No ended tasks yet",
		"workbench.history.rowAria": "{title}, {state}, cost {cost}",
		"workbench.history.today": "Today",
		"workbench.history.yesterday": "Yesterday",
		"workbench.provider.state.ok": "OK",
		"workbench.provider.state.warn": "Near limit",
		"workbench.provider.state.alert": "Alert",
		"workbench.provider.state.exhausted": "Exhausted",
		"workbench.provider.state.free": "Free",
		"workbench.provider.state.unknown": "Unavailable",
		"workbench.provider.balance": "balance {amount}",
		"workbench.provider.credit": "credit {amount}",
		"workbench.provider.pin": "Pin {name} first",
		"workbench.provider.unpin": "Unpin {name}",
		"workbench.provider.to": "to {time}",
		"workbench.provider.noWindow": "no window · no balance",
		"workbench.overview.noHost": "This host has no stats endpoint",
		"workbench.tab.tasksAria": "Tasks, {n} pending",
		"workbench.tab.providersAria": "Providers, {n} alerts",
		"workbench.tab.providersClear": "Providers, no alerts",
		"workbench.tab.providersOne": "Providers, 1 alert",
		"workbench.refresh.tasks": "Refresh patrol",
		"workbench.refresh.providers": "Refresh allowances",
		"workbench.provider.alert": "Alert",
		"workbench.provider.alertAria": "Provider alert: {names}",
		"workbench.provider.alertCount": "{n} alerts",
		"workbench.provider.alertCountOne": "1 alert",
		"workbench.labelAlert": "Workbench · {alerts}",
		"workbench.provider.empty": "No providers configured yet",
		"workbench.provider.emptyHint": "Add an API key in Settings",
		"workbench.provider.readFailed": "Could not read allowances: {message}",
		"workbench.group.more": "{n} more ›",
		"workbench.retry": "Retry",
		"workbench.retryAdvice": "Tap Retry or Refresh at the top right to try again; if it still fails, check the DSH logs.",
		"workbench.updated": "Updated just now",
		"workbench.group.stuck": "Stuck {n}",
		"workbench.group.live": "Active {n}",
		"workbench.group.pendingOldest": "Needs attention {n} · oldest {age}",
		"workbench.groupBy.aria": "Group tasks by",
		"workbench.groupBy.status": "Status",
		"workbench.groupBy.source": "Source",
		"workbench.groupBy.other": "Other tasks",
		"workbench.close": "Close workbench and return to the conversation",
		"workbench.empty.title": "Nothing to do",
		"workbench.empty.body": "Tasks that need work appear here.",
		"workbench.empty.meta": "Last patrol {time} · nothing open",
		"workbench.empty.metaUnknown": "No patrol recorded yet",
		"workbench.fold.coverage": "Patrol coverage: {n} areas open ›",
		"workbench.fold.coverageUnknown": "Patrol coverage: unread ›",
		"workbench.rowAria": "{title}, waited {time}",
		"workbench.select": "Select a task",
		"workbench.info.none": "Not recorded",
		"workbench.title.more": "Show full title",
		"workbench.title.less": "Collapse title",
		"workbench.back": "Back to queue",
		"workbench.back.overview": "Back to overview",
		"queue.coverage.areas": "Open issues · by area",
		"queue.coverage.areaNote": "Issue labels, not patrol coverage.",
		"queue.coverage.clear": "None open",
		"queue.coverage.lenses": "Rounds · by lens",
		"queue.coverage.lensNote": "Runs include failed/interrupted; not code coverage.",
		"queue.coverage.col.last": "last",
		"queue.coverage.col.runs": "runs",
		"queue.coverage.col.open": "open",
		"queue.coverage.records": "{n} round records",
		"queue.coverage.rejected": "{n} more malformed, not counted",
		"queue.coverage.since": "since {date}",
		"queue.coverage.issuesAt": "issues as of {date}",
		"queue.coverage.unreadable": "rounds.tsv is unreadable or over the read limit; round records unknown.",
		"queue.coverage.issuesUnreadable": "GitHub patrol issues unreadable; open counts unknown.",
		"queue.coverage.inventoryUnreadable": "Lens/area inventory unreadable; the tables may be incomplete.",
		"queue.coverage.unknown": "unknown",
		"queue.coverage.notRecorded": "Not in the readable history (which does not mean never inspected)",
		"queue.patrolHeading": "Patrol",
		"queue.patrol.open": "Open patrol details",
		"queue.patrol.back": "Back to the queue",
		"queue.patrolRound": "current round {round}",
		"queue.roundsHeading": "Recent rounds",
		"queue.patrol.kpi.latest": "Latest round",
		"queue.patrol.kpi.areas": "Open areas",
		"queue.patrol.kpi.lenses": "Open lenses",
		"queue.patrol.kpi.rounds": "Rounds",
		"queue.patrol.kpi.roundsCaption": "recent records",
		"queue.patrol.kpi.none": "no records",
		"queue.patrol.kpi.noneOpen": "nothing open",
		"queue.patrol.kpi.open": "open",
		"queue.patrol.kpi.unknown": "unknown",
		"queue.patrol.section.outcome": "Outcome",
		"queue.patrol.section.rounds": "Rounds",
		"queue.patrol.section.coverage": "Coverage",
		"queue.patrol.section.rotation": "Model rotation",
		"queue.patrol.rotation.now": "This round",
		"queue.patrol.rotation.last": "Last round",
		"queue.patrol.rotation.pool": "Free pool",
		"queue.patrol.rotation.poolEmpty": "No free-pool file",
		"queue.patrol.rotation.current": "in rotation",
		"queue.patrol.rotation.next": "next",
		"queue.patrol.rotation.none": "Not running",
		"queue.patrol.rotation.running": "running",
		"queue.patrol.rotation.waiting": "between rounds",
		"queue.patrol.rotation.model": "Model",
		"queue.patrol.rotation.agent": "Agent",
		"queue.patrol.count.rounds": "{n} rounds",
		"queue.patrol.count.records": "{n} records",
		"queue.patrol.running": "patrol running",
		"queue.patrol.yielding": "patrol giving way",
		"queue.patrol.waiting": "patrol between rounds",
		"queue.patrol.waitingUntil": "patrol next round {time}",
		"queue.patrol.stopped": "patrol stopped",
		"queue.patrol.unknown": "patrol state unknown",
		"queue.patrolState.running": "running",
		"queue.patrolState.yielding": "giving way",
		"queue.patrolState.waiting": "waiting",
		"queue.patrolState.waitingUntil": "next round {time}",
		"queue.patrolState.stopped": "stopped",
		"queue.patrolState.unknown": "state unknown",
		"queue.duration.minutes": "{m}m",
		"queue.duration.hours": "{h}h {m}m",
		"queue.ago.now": "just now",
		"queue.ago.minutes": "{m}m ago",
		"queue.ago.hours": "{h}h ago",
		"queue.ago.days": "{d}d ago",
		"queue.wait.lockAt": "waiting for the {agent} lock · #{n}",
		"queue.state.cancelling": "cancelling",
		"queue.attempt": "attempt {n}",
		"queue.slotCount": "slot {used}/{max}",
		"queue.tag.running": "running",
		"queue.tag.runningSlot": "running #{slot}",
		"queue.tag.starting": "starting",
		"queue.tag.cancelling": "cancelling",
		"queue.tag.queued": "queued",
		"queue.tag.queuedAt": "queued #{n}",
		"queue.tag.slot": "slot wait",
		"queue.tag.memory": "memory wait",
		"queue.tag.quota": "quota wait",
		"queue.tag.retry": "retry wait",
		"queue.tag.later": "waiting to resume",
		"queue.fact.wakes": "resumes {time}",
		"queue.fact.startedAt": "started {time}",
		"queue.fact.queuedAt": "queued since {time}",
		"queue.chip.waiting": "waiting {time}",
		"queue.fallback": "fallback",
		"queue.patrolTag": "patrol",
		"queue.noRunnerApi": "No RUNNER_API 2: not in the queue order; its order and model cannot change",
		"queue.holderOther": "The lock is held by {id}",
		"queue.holderUnnamed": "The lock is held, but no holder is registered (one taking it right now, or a task the current runner did not start)",
		"queue.quotaHint": "Quota is out until {time} ({by} hit it); the others wait for it",
		"queue.ops.missing": "The ops entry is unavailable, actions are off: {error}",
		"queue.ops.skew": "The ops entry differs from the repository (host {host} / repo {repo}): run ops/host/install_task_queue_ops.sh",
		"queue.ops.version": "ops {v}",
		"queue.ops.footer": "ops {v} · runner api {runner}",
		"queue.ch.weixin": "WeChat",
		"queue.ch.telegram": "Telegram",
		"queue.notify.sent": "{ch} delivered",
		"queue.notify.failed": "{ch} failed",
		"queue.notify.planned": "{ch} on finish",
		"queue.d.place": "Queue",
		"queue.d.placeValue": "#{n} in the {agent} queue",
		"queue.d.protected": "past the fair wait, cannot be overtaken",
		"queue.d.priorityValue": "priority {n}",
		"queue.d.queued": "Queued",
		"queue.d.notify": "Notify",
		"queue.d.notifyNone": "none",
		"queue.d.runner": "Runner",
		"queue.d.session": "Session",
		"queue.d.fallbackFrom": "asked for {model}, switched",
		"queue.d.effortDefault": "default",
		"queue.a.top": "To top",
		"queue.a.up": "Move up",
		"queue.a.upOf": "Move {name} up",
		"queue.a.down": "Move down",
		"queue.a.model": "Model",
		"queue.a.wrapup": "Wrap up",
		"queue.a.wrapupTitle": "Queue a wrap-up instruction: after the current step, land what is done and report STATUS",
		"queue.a.cancel": "Cancel",
		"queue.a.cancelConfirm": "Confirm cancel",
		"queue.a.retry": "Retry",
		"queue.a.log": "Log",
		"queue.a.save": "Save",
		"queue.a.close": "Close",
		"queue.a.modelHint": "Applies to the next attempt; the step running now keeps its model.",
		"queue.a.cancelQueued": "It has not started: cancelling costs nothing. Tap again to confirm.",
		"queue.a.cancelSleeping": "It waits for quota or a retry: it will not resume; the session stays resumable. Tap again to confirm.",
		"queue.a.cancelRunning": "It is running: this step's progress is lost; session {session} can be resumed. Tap again to confirm.",
		"queue.a.dismissConfirm": "Keep unchanged",
		"queue.a.reading": "Loading…",
		"queue.a.readFailed": "Read failed: {message}",
		"queue.r.failed": "Did not work: {message}",
		"queue.r.cancelledQueued": "Cancelled (had not started, nothing lost)",
		"queue.r.cancelledRunning": "Stopped, this step's progress is lost; resume: {resume}",
		"queue.r.cancelledNoSession": "Stopped (no session yet)",
		"queue.r.priority": "Now #{n} of {total}",
		"queue.r.model": "Next attempt: {model} · {effort}",
		"queue.r.retry": "Continuing as a new task: {id}",
		"queue.r.wrapup": "Wrap-up queued: delivered when the current step ends",
		"queue.back": "Back to quota and queue",
		"queue.d.open": "Show task details",
		"queue.d.live": "Live",
		"queue.d.ended": "Ended",
		"queue.d.agent": "Agent",
		"queue.d.model": "Model",
		"queue.d.started": "Started",
		"queue.d.elapsed": "Running for",
		"queue.d.took": "Took",
		"queue.d.endedAt": "Finished",
		"queue.d.resumes": "Wakes at",
		"queue.d.attempts": "Attempts",
		"queue.d.stalls": "Stalled",
		"queue.d.stallsValue": "{n} (silent with no progress, retried automatically)",
		"queue.d.latest": "Latest event",
		"queue.d.id": "Task ID",
		"queue.d.summary": "Closing report",
		"queue.d.noSummary": "No closing report was left",
		"panel.title": "Quota · queue",
		"panel.aria": "Each provider's quota and the dispatch queue",
		"panel.back": "Back to the sidebar",
		"panel.refresh": "Refresh quotas and the queue",
		"panel.activeHeading": "Active",
		"panel.quotaHeading": "Quotas",
		"panel.digest.idle": "idle",
		"panel.digest.allClear": "quotas ok",
		"panel.digest.patrolFailStreak": "patrol {n} fails in a row",
		"panel.digest.opsProblem": "ops issue",
		"panel.patrol.rhythm": "last {n}: {summary}",
		"panel.patrol.streak": "{state} ×{n}",
		"panel.patrol.streakLatest": "latest {time}",
		"panel.patrol.streakSpan": "latest {latest} (since {oldest})",
		"panel.patrol.streakAvg": "avg {time}",
		"panel.plan.anthropic": "Anthropic subscription",
		"panel.plan.chatgpt": "ChatGPT subscription",
		"panel.plan.freePool": "No provider · free pool",
		"panel.plan.gemini": "Gemini subscription",
		"balance.staleMinutes": "Refresh failed; showing the reading from {minutes} min ago",
		"panel.plan.deepseek": "This host's API account",
		"panel.plan.minimax": "Token Plan · key from the OpenClaw config",
		"panel.pool": "pool {current} → next {next}",
		"panel.poolOrder": " (file order)",
		"panel.poolSize": "{n} in pool",
		"panel.poolSwap": "{n} free models, each a stand-in for the next",
		"panel.poolUnread": "pool file not read (needs the newer host half, after a dsh restart)",
		"queue.verdict.done": "done",
		"queue.verdict.partial": "partial",
		"queue.verdict.blocked": "blocked",
		"queue.verdict.failed": "failed",
		"queue.verdict.timeout": "timed out",
		"queue.verdict.cancelled": "cancelled",
		"queue.verdict.quota": "quota stop",
		"queue.verdict.noReport": "no report",
		"queue.verdict.notStarted": "not started",
		"queue.verdict.unknown": "unknown",
		"queue.fallbackMark": "fallback",
		"queue.fallbackTitle": "fallback: {requested} was requested",
		"queue.chip.free": "free",
		"queue.notify.unknown": "{ch}: no receipt",
		"queue.receiptLegend": "From the receipt the runner writes to result.env (openclaw send succeeded / failed); no receipt = unknown, never taken as delivered",
		"panel.q.idle": "idle",
		"panel.q.run": "{n} running",
		"panel.q.queued": "{n} queued",
		"panel.q.quota": "{n} on quota",
		"panel.q.wait": "{n} waiting",
		"panel.free": "free",
		"panel.staleAt": "Refresh failed ({message}); showing the reading of {time}",
		"panel.openGroup": "Open {name}'s quota and queue",
		"panel.railTitle": "Quota · queue: {summary}",
		"panel.warn": "a window is at its threshold or a task sleeps on quota",
		"panel.queueLoading": "Reading the dispatch queue…",
		"panel.queueUnavailable": "This host has no dispatch queue; quotas are still available.",
		"panel.noSources": "No quota or dispatch source is available.",
		"queue.wait.quotaBoth": "until {time} (window {reset} + {pad}m margin)",
		"queue.wait.quotaNoWindow": "until {time} (window reset not read)",
		"queue.d.cost": "Cost",
		"queue.d.costFree": "free (opencode free pool)",
		"queue.d.costUnpriced": "— (no price for this model, not estimated)",
		"queue.d.costLive": "as of the last finished attempt",
		"queue.d.tokens": "Tokens",
		"queue.d.deadline": "Deadline",
		"queue.a.confirmLabel": "Confirm {label}",
		"queue.a.brief": "Brief",
		"queue.a.briefTitle": "Open prompt.md in the file preview (read-only)",
		"queue.a.deadline": "Deadline +2h",
		"queue.a.attempts": "Retry +1",
		"queue.a.resumes": "Resume +1",
		"queue.a.deadlineShort": "+2h",
		"queue.a.attemptsShort": "+1",
		"queue.a.resumesShort": "+1",
		"queue.a.deadlineConfirm": "Two more hours: the task holds its place in the queue longer (ceiling: dispatch + 72h). {when} Tap again to confirm.",
		"queue.a.attemptsConfirm": "One more retry after a failure or stall: another failure runs one more round. {when} Tap again to confirm.",
		"queue.a.resumesConfirm": "One more quota resume: each replays the session's context, which costs cache reads. {when} Tap again to confirm.",
		"queue.a.whenNow": "It is queued or waiting: applies within seconds.",
		"queue.a.whenNext": "It is running: this attempt keeps its time cap; applies from the next attempt.",
		"queue.a.budgetOld": "This task's runner is api {api}: its deadline and retry budgets were fixed at start, a change would not apply (tasks from api 3 on accept it).",
		"queue.timeline.heading": "Progress timeline",
		"queue.timeline.source": "Sorted by recorded time. Older tasks may have missing events.",
		"queue.timeline.older": "The queue ops entry needs updating before it can supply a timeline.",
		"queue.timeline.missing": "Run log missing; only available records are shown.",
		"queue.timeline.cut": "History omitted: {bytes} log bytes, {count} events; audit records may also be truncated. Open the full log and task directory for complete records.",
		"queue.timeline.empty": "No timestamped events recorded.",
		"queue.timeline.created": "Dispatched",
		"queue.timeline.started": "Started",
		"queue.timeline.ended": "Ended",
		"queue.timeline.lock_wait": "Waiting for lock",
		"queue.timeline.lock_acquired": "Lock acquired",
		"queue.timeline.slot_wait": "Waiting for slot",
		"queue.timeline.slot_acquired": "Slot acquired",
		"queue.timeline.memory_wait": "Waiting for host resources",
		"queue.timeline.queue": "Queue order",
		"queue.timeline.attempt": "Attempt started",
		"queue.timeline.attempt_end": "Attempt ended",
		"queue.timeline.quota": "Waiting for quota",
		"queue.timeline.retry_wait": "Waiting for retry",
		"queue.timeline.stall": "Watchdog detected a stall",
		"queue.timeline.append_submitted": "Append submitted",
		"queue.timeline.append_delivered": "Append delivered",
		"queue.timeline.append_resume": "Resuming with append",
		"queue.timeline.append_dropped": "Append not delivered",
		"queue.timeline.change": "Settings changed",
		"queue.timeline.notification": "Latest notification receipt",
		"queue.brief.heading": "Brief and appends",
		"queue.brief.prompt": "Brief prompt.md · {kb} KB",
		"queue.brief.append": "Append #{number} · {stamp}",
		"queue.brief.delivered": "delivered",
		"queue.brief.pending": "pending",
		"queue.brief.undelivered": "not delivered (the task ended first)",
		"queue.brief.big": "{kb} KB (the preview shows the whole file; the ops read is capped at 64 KB)",
		"queue.brief.noSession": "This page has no conversation, so the file preview is unavailable; the content is shown inline here. File: {path}",
		"queue.brief.noService": "This dsh has no file preview; the content is shown inline here. File: {path}",
		"queue.brief.noDir": "The plugin's host half is older and does not say where task directories are: the brief opens after a dsh restart.",
		"queue.brief.failed": "The preview did not open: {message}. File: {path}",
		"queue.brief.opened": "Opened {file} in the preview",
		"queue.brief.appendFull": "Show full text",
		"queue.brief.openFull": "Open full file",
		"queue.brief.appendTruncated": "Inline text is capped; use the link for the full file.",
		"queue.d.sec.run": "Run settings",
		"queue.d.sec.allowance": "Allowance",
		"queue.d.sec.time": "Time",
		"queue.d.sec.usage": "Usage",
		"queue.d.sec.end": "End the task",
		"queue.d.sec.again": "Run again",
		"queue.d.sec.raw": "Raw record",
		"queue.d.region": "Details of {name}",
		"queue.a.viewGroup": "View (read-only)",
		"queue.a.confirm": "Confirm",
		"queue.d.notRecorded": "not recorded",
		"queue.d.retries": "Retries",
		"queue.d.quotaResumes": "Resumes",
		"queue.d.usedOf": "{used} of {max} used",
		"queue.d.slotOf": "slot {slot} of {max}",
		"queue.d.slotValue": "slot {slot}",
		"queue.d.source": "Paid by",
		"queue.d.windows": "Windows",
		"queue.d.pool": "Free pool",
		"queue.d.quotaOut": "Out of quota",
		"queue.d.costFreeShort": "free",
		"queue.d.costEstimate": "estimated at API prices, not billed",
		"queue.d.tokensTotal": "{total} total",
		"queue.d.tokensSplit": "in {in} · cache write {w} · cache read {r} · out {out}",
		"queue.brief.needsHost": "The appends list needs the updated host half (a dsh restart); the brief itself opens now.",
		"queue.brief.none": "No appends",
		"queue.brief.readOnly": "Read-only: change it with dispatch.sh append (--queue while it runs)",
		"queue.r.needsHost": "The plugin's host half on this host is older: this action works after a dsh restart.",
		"stats.command": "Task and token totals (last 7 days; patrol excluded)",
		"stats.title": "Dispatch stats",
		"stats.cardTitle": "Stats",
		"stats.window.days": "last {n} days",
		"stats.window.since": "since {date}",
		"stats.window.all": "all time",
		"stats.window.patrol": "{window} (incl. patrol)",
		"stats.tasks": "{n} tasks",
		"stats.tokens": "{tokens} tokens",
		"stats.costEstimate": "API {cost}",
		"stats.free": "free",
		"stats.costUnpricedCount": "+{n} unpriced",
		"stats.costNoRunCount": "{n} no-run",
		"stats.costUsdNote": "≈ {cost} · priced in USD (API list-price estimate, not billed)",
		"stats.costZero": "{cost} · known zero: the task has a token/cost record with COST_USD=0.00 (not missing data)",
		"stats.metric.tasks": "Tasks",
		"stats.metric.tokens": "Tokens",
		"stats.metric.cost": "API estimate",
		"stats.card.done": "{done}/{settled} done",
		"stats.card.live": "{n} live",
		"stats.partial": "{n} partial",
		"stats.unfinished": "{n} unfinished",
		"stats.live": "{n} live",
		"stats.open": "Open stats",
		"stats.back": "Back to the queue",
		"stats.cardAria": "{title} · {window} · {tasks} · {tokens} · API {cost} · {done}/{settled} done · {partial} partial · {unfinished} unfinished · {open}",
		"stats.reading": "Reading stats…",
		"stats.retry": "Retry",
		"stats.tokenHeading": "Token / API estimate",
		"stats.doneHeading": "Completion",
		"stats.agentsHeading": "By agent",
		"stats.agentsSub": "Token / API estimate · completion",
		"stats.chart.title": "Daily tokens · by provider",
		"stats.chart.sub": "Stacked provider bars · height = daily total",
		"stats.chart.zero": "{n} days had no task; drawn as 0, not missing",
		"stats.chart.unknown": "{n} tasks had no token record; the bars are lower bounds",
		"stats.chart.unknownShort": "{n} unrecorded",
		"stats.chart.aria": "Daily tokens: {days}; total {total}{unknown}. The bars stack providers; each bar height is the daily total.",
		"stats.legend.done": "Done",
		"stats.legend.partial": "Partial",
		"stats.legend.unfinished": "Unfinished",
		"stats.legend.live": "Live",
		"stats.table.agent": "Agent",
		"stats.table.settled": "Ended",
		"stats.table.done": "Done",
		"stats.table.doneSettled": "Done/ended",
		"stats.table.partial": "Partial",
		"stats.table.unfinished": "Unfinished",
		"stats.table.tokens": "token · API estimate",
		"stats.title.count": "{n} tasks",
		"stats.title.countLive": "{n} tasks ({live} live)",
		"stats.table.total": "Total",
		"stats.empty": "No task ended in this window.",
		"stats.unavailable": "Stats read failed: {message}",
		"stats.headline.failed": "{window} · read failed",
		"stats.note.cost": "API estimate, not subscription quota",
		"stats.usage": "Usage: /dispatch-stats [7d|30d|all|YYYY-MM-DD] [patrol] [plain] (default: last 7 days, patrol excluded; plain falls back to bars)",
		"stats.costTitle": "Estimated from the tokens frozen at each task end at API list prices; not subscription quota spent"
	}
};
/**
* Bind a dictionary to a lookup shaped exactly like the host's `t` seat, with
* `{name}` interpolation. The host supplies the real one through the slot
* registration (`locale: LOCALE_NS`); this factory exists so a render can be
* exercised without a locale service — the same seam the tests use.
*/
function createTranslator(dict) {
	return (key, params) => {
		const template = dict[key];
		if (template === void 0) return key;
		if (params === void 0) return template;
		return template.replace(/\{(\w+)\}/g, (whole, name) => Object.prototype.hasOwnProperty.call(params, name) ? String(params[name]) : whole);
	};
}
/**
* Window length in minutes → the label in the active locale, host string as
* fallback. The structured fields are typed `| null` but read `== null`: a
* host that predates them omits the key entirely, so the value that actually
* arrives is `undefined`. Checking only for null rendered `NaN m` against a
* previous-version host — the exact half-deployed case this fallback exists
* for, caught by the projection test rather than in the browser.
*/
function windowLabelOf(t, window) {
	const mins = window.durationMins;
	if (mins == null || mins <= 0) return window.label;
	if (mins === 10080) return t("balance.window.week");
	if (mins % 1440 === 0) return t("balance.window.days", { n: mins / 1440 });
	if (mins % 60 === 0) return t("balance.window.hours", { n: mins / 60 });
	return t("balance.window.minutes", { n: Math.round(mins) });
}
/**
* The reset instant split into the part that always stays (date) and the
* weekday/time detail the narrow provider row hides. One formatter serves
* both {@link resetStampOf} and the row, so the two cannot drift.
*/
function resetStampPartsOf(t, window, now) {
	const ms = window.resetAtMs;
	if (ms == null) return {
		date: window.resetAt,
		detail: ""
	};
	const at = new Date(ms);
	const time = String(at.getHours()).padStart(2, "0") + ":" + String(at.getMinutes()).padStart(2, "0");
	const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
	const days = Math.round((startOfDay(at) - startOfDay(new Date(now))) / 864e5);
	if (days === 0) return {
		date: t("balance.reset.todayOnly"),
		detail: time
	};
	if (days === 1) return {
		date: t("balance.reset.tomorrowOnly"),
		detail: time
	};
	return {
		date: t("balance.reset.dateOnly", { date: at.getMonth() + 1 + "/" + at.getDate() }),
		detail: t("time.weekday." + at.getDay()) + " " + time
	};
}
/** The reset instant → the stamp in the active locale, host string as fallback. */
function resetStampOf(t, window, now) {
	const parts = resetStampPartsOf(t, window, now);
	return parts.detail === "" ? parts.date : parts.date + " " + parts.detail;
}
/** Every window of a snapshot, named and stamped for the active locale. */
function windowsOf(t, result, now) {
	return (result.snapshot?.windows ?? []).map((w) => ({
		label: windowLabelOf(t, w),
		percent: w.percent,
		reset: resetStampOf(t, w, now)
	}));
}
// src/levels.ts
/**
* Colour tier for one used-percent reading against the REMAINING-watermark
* threshold (lowPct). kcn 的配色口径:已使用低 = 正常绿(--ok),逼近额度
* 上限先黄(--warn)再红(--bad)。档位从既有 lowPct 派生,不新增配置:
* warn at 100−2·lowPct, red inside 100−lowPct(默认 20 → 60% 黄 / 80% 红)。
* 档位只决定颜色,绝不增删信息(kcn 反馈 #908:变红不许吃掉任何字段)。
*/
function _usedLevel(percent, threshold) {
	if (percent === null) return "ok";
	if (percent >= 100 - threshold) return "low";
	if (percent >= 100 - 2 * threshold) return "mid";
	return "ok";
}
/** Read a decimal wire amount while preserving its original display precision. */
function balanceAmount(value) {
	if (typeof value !== "string" || !/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)$/.test(value.trim())) return null;
	const amount = Number(value);
	return Number.isFinite(amount) ? amount : null;
}
function invalidMoneyBalance(snapshot) {
	return snapshot.unit !== "pct" && (snapshot.isAvailable && balanceAmount(snapshot.totalBalance) === null || [
		snapshot.totalBalance,
		snapshot.grantedBalance,
		snapshot.toppedUpBalance
	].some((amount) => amount !== "" && balanceAmount(amount) === null));
}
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
function _rowDisplay(result, t, now = Date.now(), relativeAge = false) {
	if (result === null) return {
		tone: "none",
		value: "—",
		sub: null,
		reset: null,
		level: null,
		windows: [],
		windowsText: "",
		resets: [],
		title: t("balance.loading")
	};
	if (!result.configured) return {
		tone: "none",
		value: t("balance.unconfigured"),
		sub: null,
		reset: null,
		level: null,
		windows: [],
		windowsText: "",
		resets: [],
		title: result.message !== null ? cleanBalanceMessage(result.message) : t("balance.unconfiguredKey")
	};
	if (result.snapshot === null) return {
		tone: "none",
		value: "—",
		sub: null,
		reset: null,
		level: null,
		windows: [],
		windowsText: "",
		resets: [],
		title: result.message !== null ? cleanBalanceMessage(result.message) : t("balance.fetchFailed")
	};
	const snapshot = result.snapshot;
	const isPct = snapshot.unit === "pct";
	const symbol = isPct ? "" : snapshot.currency === "USD" ? "$" : snapshot.currency === "CNY" ? "¥" : "";
	const pctWins = isPct && Array.isArray(snapshot.windows) ? snapshot.windows.filter((w) => Number.isFinite(w.percent)) : [];
	const parsed = balanceAmount(snapshot.totalBalance) ?? NaN;
	const value = isFinite(parsed) ? isPct ? String(Math.round(parsed)) + "%" : (parsed < 0 ? "−" : "") + symbol + Math.abs(parsed).toLocaleString(void 0, { maximumFractionDigits: 2 }) : pctWins.length > 0 ? String(Math.round(pctWins[0].percent)) + "%" : "—";
	const second = pctWins.length > 1 ? pctWins[1] : null;
	const wins = windowsOf(t, result, now);
	const firstReset = wins.length > 0 ? wins[0].reset : "";
	const reset = pctWins.length > 0 && firstReset !== "" ? firstReset : null;
	const secondWin = wins.length > 1 ? wins[1] : null;
	const sub = secondWin !== null && second !== null ? "· " + secondWin.label + " " + Math.round(second.percent) + "%" + (secondWin.reset !== "" ? " ↻" + secondWin.reset : "") : null;
	const tone = result.status === "stale" ? "stale" : invalidMoneyBalance(snapshot) ? "none" : result.low || !snapshot.isAvailable ? "low" : "ok";
	const quotaTail = wins.length === 0 ? [] : snapshot.note.split(" · ").slice(snapshot.windows.length).filter((note) => note !== "");
	const quotaLine = wins.length === 0 ? snapshot.note !== "" ? snapshot.note : t("balance.windowsUsed") : [...wins.filter((w) => Number.isFinite(w.percent)).map((w) => w.reset === "" ? t("balance.windowNote", {
		label: w.label,
		percent: Math.round(w.percent)
	}) : t("balance.windowNoteReset", {
		label: w.label,
		percent: Math.round(w.percent),
		reset: w.reset
	})), ...quotaTail].join(" · ");
	const parts = [
		snapshot.unit === "pct" ? quotaLine : t("balance.apiBalance"),
		!isPct && balanceAmount(snapshot.grantedBalance) !== null ? t("balance.granted") + symbol + snapshot.grantedBalance : null,
		!isPct && balanceAmount(snapshot.toppedUpBalance) !== null ? t("balance.toppedUp") + symbol + snapshot.toppedUpBalance : null,
		snapshot.isAvailable || isPct ? null : t("balance.insufficient"),
		result.status === "stale" ? staleNote(result, t, now, relativeAge) : null,
		invalidMoneyBalance(snapshot) ? t("balance.fetchFailed") : null
	].filter((part) => part !== null);
	const winViews = wins.filter((w) => Number.isFinite(w.percent)).map((w) => ({
		label: w.label,
		percent: Math.round(w.percent),
		reset: w.reset
	}));
	const tightest = winViews.reduce((max, w) => max === null || w.percent > max.percent ? w : max, null);
	const tightestPct = tightest === null ? isFinite(parsed) ? Math.round(parsed) : null : tightest.percent;
	return {
		tone,
		value,
		sub,
		reset,
		level: isPct ? _usedLevel(tightestPct, result.threshold) : null,
		windows: winViews,
		windowsText: winViews.map((w) => `${w.label} ${w.percent}%`).join(" · "),
		resets: [...new Set(winViews.map((w) => w.reset).filter((r) => r !== ""))],
		title: parts.join(" · ")
	};
}
/**
* Strip host filesystem paths wrapped in parentheses from user-facing balance
* errors (e.g. `(/root/.claude/.credentials.json)`) so neither chat replies nor
* browser tooltips leak machine paths while keeping the actual cause intact.
*/
function cleanBalanceMessage(message) {
	let out = "";
	let i = 0;
	while (i < message.length) {
		const ch = message[i];
		if (ch === "(" || ch === "（") {
			const close = ch === "(" ? ")" : "）";
			const end = message.indexOf(close, i + 1);
			if (end > i + 1) {
				const inner = message.slice(i + 1, end).trim();
				if (!/[\s]/.test(inner) && (inner.startsWith("~/") && inner.length > 2 || inner.startsWith("/") && inner.indexOf("/", 1) > 1)) {
					out = out.trimEnd();
					i = end + 1;
					continue;
				}
			}
		}
		out += ch;
		i += 1;
	}
	return out.replace(/ {2,}/g, " ").trim();
}
/**
* What a provider row says when its refresh failed: the reason, and when the
* reading it still shows was taken. Without the time, a five-hour-old balance
* and a one-minute-old one read the same on the folded row, next to a quota
* window's own reset clock (#3119). One sentence for the folded row, its hover
* title and the open panel, so the three cannot disagree.
*/
function staleNote(result, t, now, relativeAge) {
	const message = result.message !== null ? cleanBalanceMessage(result.message) : null;
	const asOf = result.snapshot?.asOf ? Date.parse(result.snapshot.asOf) : NaN;
	if (Number.isFinite(asOf)) {
		if (relativeAge) return t("balance.staleMinutes", { minutes: Math.max(1, Math.round((now - asOf) / 6e4)) });
		const time = resetStampOf(t, {
			resetAt: "",
			resetAtMs: asOf
		}, now);
		return message !== null && message !== "" ? t("panel.staleAt", {
			message,
			time
		}) : t("balance.staleAt", { time });
	}
	return message !== null && message !== "" ? t("balance.staleWith", { message }) : t("balance.stale");
}
/**
* The one line a panel row says out loud when something is wrong — stale
* reason, unconfigured key, insufficient money balance. A healthy number
* earns no caption at all; null means silence. An exhausted quota window
* is silence too (kcn 反馈): its 100% bar and reset stamp in the per-window
* rows are the message; a caption would only replace them.
*/
function _balanceNote(result, t, now = Date.now(), relativeAge = false) {
	if (result === null) return null;
	if (!result.configured) return result.message !== null ? cleanBalanceMessage(result.message) : t("balance.unconfiguredKey");
	if (result.snapshot === null) return result.message !== null ? cleanBalanceMessage(result.message) : t("balance.fetchFailed");
	if (result.status === "stale") return staleNote(result, t, now, relativeAge);
	if (invalidMoneyBalance(result.snapshot)) return t("balance.fetchFailed");
	if (!result.snapshot.isAvailable) return result.snapshot.unit === "pct" ? null : t("balance.insufficient");
	if (result.low) {
		if (result.snapshot.unit === "pct") return (result.snapshot.windows ?? []).length > 0 ? null : t("balance.windowAt", { percent: 100 - result.threshold });
		return t("balance.lowMoney", { amount: (result.snapshot.currency === "USD" ? "$" : result.snapshot.currency === "CNY" ? "¥" : "") + result.threshold });
	}
	return null;
}
/** A live task queued for something another task of its agent holds (the backlog patrol yields to). */
const queuedFor = (task) => task.waiting === "lock" || task.waiting === "slot";
/**
* Which run slot a live task holds: `SLOT=<agent>-<n>` (slots are per agent).
* Anything else is shown verbatim under the task's own agent. (The shared
* `slot-1..2` of the runners from before 2026-09-25, a bare number, had a
* bucket of its own until 2026-09-27, when none was left.)
*/
function _slotOf(task) {
	if (task.slot === "") return null;
	const lane = /^([a-z][a-z0-9]*)-(\d+)$/.exec(task.slot);
	return lane ? {
		agent: lane[1],
		slot: lane[2]
	} : {
		agent: task.agent,
		slot: task.slot
	};
}
/**
* Each agent's run slots, in the panel's order (providers.ts), limits.env's
* agents and any agent seen holding one that limits.env does not name. A full lane with a task of that agent queued
* is amber: that is the queue's reason at a glance. A host older than
* slotLimits sends none: the lanes then come from the held slots alone,
* without a maximum.
*/
function _slotLanes(result) {
	const held = result.active.map(_slotOf).filter((slot) => slot !== null);
	const limits = new Map((result.slotLimits ?? []).map((limit) => [limit.agent, limit.max]));
	for (const slot of held) if (!limits.has(slot.agent)) limits.set(slot.agent, -1);
	return byAgentRank([...limits].map(([agent, limit]) => ({
		agent,
		limit
	}))).map(({ agent, limit }) => {
		const used = held.filter((slot) => slot.agent === agent).length;
		const max = limit >= 0 ? limit : null;
		const queued = result.active.some((task) => task.agent === agent && queuedFor(task));
		return {
			agent,
			used,
			max,
			tone: max !== null && used >= max && queued ? "stale" : used > 0 ? "ok" : "none"
		};
	});
}
function laneText(t, lane) {
	return lane.max === null ? t("queue.laneNoMax", {
		agent: lane.agent,
		used: lane.used
	}) : t("queue.lane", {
		agent: lane.agent,
		used: lane.used,
		max: lane.max
	});
}
function durationOf(t, ms) {
	const mins = Math.max(0, Math.floor(ms / 6e4));
	return mins < 60 ? t("queue.duration.minutes", { m: mins }) : t("queue.duration.hours", {
		h: Math.floor(mins / 60),
		m: mins % 60
	});
}
function agoOf(t, ms) {
	const mins = Math.max(0, Math.floor(ms / 6e4));
	if (mins < 1) return t("queue.ago.now");
	if (mins < 60) return t("queue.ago.minutes", { m: mins });
	if (mins < 2880) return t("queue.ago.hours", { h: Math.floor(mins / 60) });
	return t("queue.ago.days", { d: Math.floor(mins / 1440) });
}
/**
* One live task's status phrase and its tone. One colour, one meaning:
* 'ok' (the host's business blue) = holding its agent's lock and running,
* 'stale' (the host's warn) = waiting for something (the lock, a slot,
* memory, a quota reset, a retry or a scheduled resume), 'none' = neither yet (starting).
*/
function _taskStatus(task, t, now = Date.now(), windows) {
	const stamp = (ms) => resetStampOf(t, {
		resetAt: "",
		resetAtMs: ms
	}, now);
	const at = (key, ms) => ms === null ? t(key + "NoTime") : t(key, { time: stamp(ms) });
	if (task.cancelling) return {
		tone: "none",
		text: t("queue.state.cancelling")
	};
	switch (task.waiting) {
		case "lock": return {
			tone: "stale",
			text: task.position ? t("queue.wait.lockAt", {
				agent: task.agent,
				n: task.position
			}) : t("queue.wait.lock", { agent: task.agent })
		};
		case "slot": return {
			tone: "stale",
			text: t("queue.wait.slot", { agent: task.agent })
		};
		case "memory": return {
			tone: "stale",
			text: t("queue.wait.memory")
		};
		case "quota": {
			if (task.wakeAtMs === null || windows === void 0) return {
				tone: "stale",
				text: at("queue.wait.quota", task.wakeAtMs)
			};
			const wake = task.wakeAtMs;
			const resets = windows.map((w) => w.resetAtMs ?? null).filter((ms) => ms !== null && ms <= wake + 6e4 && wake - ms < 216e5);
			if (resets.length === 0) return {
				tone: "stale",
				text: t("queue.wait.quotaNoWindow", { time: stamp(wake) })
			};
			const reset = Math.max(...resets);
			return {
				tone: "stale",
				text: t("queue.wait.quotaBoth", {
					time: stamp(wake),
					reset: stamp(reset),
					pad: Math.max(0, Math.round((wake - reset) / 6e4))
				})
			};
		}
		case "retry": return {
			tone: "stale",
			text: at("queue.wait.retry", task.wakeAtMs)
		};
		case "later": return {
			tone: "stale",
			text: task.wakeAtMs === null ? t("queue.wait.laterNoTime") : t("queue.wait.later", { time: clockOf(task.wakeAtMs, now) })
		};
	}
	const slot = _slotOf(task);
	if (slot === null) return {
		tone: "none",
		text: t("queue.state.starting")
	};
	return {
		tone: "ok",
		text: slot.slot === "1" ? t("queue.state.running") : t("queue.state.runningSlot", { slot: slot.slot })
	};
}
/** Keep the runner's execution verdict and the model's report in separate, named slots. */
function executionText(state, t) {
	return t("queue.execution." + ({
		ok: "ok",
		partial: "ok",
		unverified: "ok",
		failed: "failed",
		cancelled: "cancelled",
		timeout: "timeout",
		blocked: "blocked",
		quota: "quota",
		queued: "queued"
	}[state] ?? "unknown"));
}
function reportText(outcome, t, executionState = "ok") {
	if (outcome === "DONE" && ![
		"ok",
		"partial",
		"unverified"
	].includes(executionState)) return t("queue.report.claimedDone");
	return t("queue.report." + ([
		"DONE",
		"PARTIAL",
		"BLOCKED"
	].includes(outcome) ? outcome : "unknown"));
}
/**
* An ended task's tone. Done is not blue (blue means running now) and not a
* dot at all: ended rows speak in words. Not-done amber, failed red.
*/
function endedTone(task) {
	if (task.state === "failed" || task.state === "timeout") return "low";
	if ([
		"partial",
		"unverified",
		"blocked",
		"quota"
	].includes(task.state) || task.state === "ok" && task.outcome !== "DONE" || task.outcome === "BLOCKED") return "stale";
	return "none";
}
function patrolPhraseOf(result, t, now) {
	const patrol = result.patrol;
	if (patrol.phase === "waiting" && patrol.untilMs !== null) return t("queue.patrol.waitingUntil", { time: resetStampOf(t, {
		resetAt: "",
		resetAtMs: patrol.untilMs
	}, now) });
	return t("queue.patrol." + patrol.phase);
}
/** The ops entry answered, and its installed copy is the repository's. '' when fine, else why not. */
function opsProblem(result, t) {
	const ops = result.ops;
	if (ops === void 0) return "";
	if (!ops.available) return t("queue.ops.missing", { error: ops.error });
	if (ops.repoVersion !== "" && ops.version !== ops.repoVersion) return t("queue.ops.skew", {
		host: ops.version,
		repo: ops.repoVersion
	});
	return "";
}
/**
* The chip's headline, the host badge's two parts: the label, and a count
* (running · queued) at the trailing edge. No n/max: slots are per agent, so a
* free slot of one agent is no room for another's task — the per-agent lanes
* are in the title and on each group of the panel. The glyph badge carries
* the one tone that matters most: red when the read failed, amber when a task
* waits, blue when something runs.
*/
function _queueHeadline(result, t, now = Date.now()) {
	const queued = result.active.filter(queuedFor).length;
	const memory = result.active.filter((task) => task.waiting === "memory").length;
	const quota = result.active.filter((task) => task.waiting === "quota").length;
	const retry = result.active.filter((task) => task.waiting === "retry").length;
	const later = result.active.filter((task) => task.waiting === "later").length;
	const waits = [
		queued > 0 ? t("queue.queued", { n: queued }) : null,
		memory > 0 ? t("queue.memoryWait", { n: memory }) : null,
		quota > 0 ? t("queue.quotaWait", { n: quota }) : null,
		retry > 0 ? t("queue.retryWait", { n: retry }) : null,
		later > 0 ? t("queue.laterWait", { n: later }) : null
	].filter((part) => part !== null);
	const parts = [...waits, patrolPhraseOf(result, t, now)];
	const value = result.active.length === 0 ? t("queue.idle") : t("queue.running", { n: result.running });
	const slots = _slotLanes(result).map((lane) => laneText(t, lane)).join(" · ");
	const tone = result.status === "stale" || result.status === "failed" ? "low" : waits.length > 0 ? "stale" : result.running > 0 ? "ok" : "none";
	const ops = result.ops?.available ? t("queue.ops.version", { v: result.ops.version }) : "";
	return {
		tone,
		value,
		sub: waits.join(" · "),
		busy: queued > 0,
		title: [
			t("queue.name"),
			value,
			slots,
			parts.join(" · "),
			opsProblem(result, t) || ops
		].filter((part) => part !== "").join(" · ")
	};
}
/** Executor names as their makers write them. */
const AGENT_LABELS = {
	claude: "Claude Code",
	codex: "Codex",
	opencode: "OpenCode",
	agy: "Antigravity",
	mcode: "MiniMax Code"
};
const _agentLabel = (agent) => AGENT_LABELS[agent] ?? agent;
/**
* The model layer, read off the model id itself (never a hand-kept model
* list), as its maker names it in full: `claude-opus-5-5` → Claude Opus 5.5 ·
* `claude-haiku-4-5-20251001` → Claude Haiku 4.5 · `gpt-6-sol` → GPT-6 Sol ·
* `opencode/nemotron-3-ultra-free` → Nemotron 3 Ultra. No letter tile in
* front (kcn, 2026-09-27: the two-letter stand-in was noise); the room goes
* to the whole name.
*/
function _modelView(id) {
	if (id === "") return {
		label: "—",
		family: ""
	};
	const bare = id.includes("/") ? id.slice(id.lastIndexOf("/") + 1) : id;
	const title = (word) => word.charAt(0).toUpperCase() + word.slice(1);
	const claude = /^claude-([a-z]+)(?:-(\d+))?(?:-(\d{1,2}))?(?:-\d{8})?$/.exec(bare);
	if (claude) {
		const version = [claude[2], claude[3]].filter(Boolean).join(".");
		return {
			label: "Claude " + title(claude[1]) + (version ? " " + version : ""),
			family: "claude"
		};
	}
	const gpt = /^gpt-([\d.]+)(?:-([a-z]+))?$/.exec(bare);
	if (gpt) return {
		label: "GPT-" + gpt[1] + (gpt[2] ? " " + title(gpt[2]) : ""),
		family: "gpt"
	};
	if (/^[a-z]+$/.test(bare) && !id.includes("/")) return {
		label: title(bare),
		family: bare
	};
	const words = bare.replace(/-(free|contributor)(?=-|$)/g, "").split("-").filter((word) => word !== "");
	return {
		label: words.map((word) => /^[a-z]/.test(word) ? title(word) : word).join(" "),
		family: words[0] ?? bare
	};
}
/** "Opus 5.5 · high", with the model the task will run on while it waits and the one it ran on after. */
function modelLine(task, _live) {
	const requested = task.modelRequested ?? task.model;
	const ran = task.attempts > 0 && (task.modelUsed ?? "") !== "";
	const used = ran ? task.modelUsed ?? "" : "";
	return {
		model: ran ? used : requested || task.model,
		effort: (ran ? task.effortUsed : "") || task.effortRequested || "",
		fallback: ran && requested !== "" && used !== requested
	};
}
function _notifyState(task, ch, live) {
	if ((task.notifyFailed ?? []).includes(ch)) return "failed";
	if ((task.notified ?? []).includes(ch)) return "sent";
	return live ? "planned" : "unknown";
}
function notifyChannels(task) {
	return [.../* @__PURE__ */ new Set([
		...task.notify ?? [],
		...task.notified ?? [],
		...task.notifyFailed ?? []
	])];
}
const STATE_ROLES = {
	run: {
		bed: "fill",
		glyph: [{
			d: "M5 2a3 3 0 1 1 0 6a3 3 0 1 1 0-6Z",
			paint: "fill"
		}]
	},
	queue: {
		bed: "edge",
		glyph: [{
			d: "M5 2.2a2.8 2.8 0 1 1 0 5.6a2.8 2.8 0 1 1 0-5.6Z",
			paint: "stroke"
		}]
	},
	sleep: {
		bed: "fill",
		glyph: [{
			d: "M6.6 1.8A3.4 3.4 0 1 0 8.4 7.6A2.8 2.8 0 0 1 6.6 1.8Z",
			paint: "fill"
		}]
	},
	wait: {
		bed: "edge",
		glyph: [{
			d: "M2.8 1.8H7.2M2.8 8.2H7.2M3.4 1.8C3.4 4 6.6 4 6.6 5S3.4 6 3.4 8.2M6.6 1.8C6.6 4 3.4 4 3.4 5S6.6 6 6.6 8.2",
			paint: "stroke"
		}]
	},
	done: {
		bed: "fill",
		glyph: [{
			d: "M2.3 5.2L4.2 7.1L7.8 3",
			paint: "stroke"
		}]
	},
	partial: {
		bed: "fill",
		glyph: [{
			d: "M5 2.2a2.8 2.8 0 1 1 0 5.6a2.8 2.8 0 1 1 0-5.6Z",
			paint: "stroke"
		}, {
			d: "M5 2.2A2.8 2.8 0 0 0 5 7.8Z",
			paint: "fill"
		}]
	},
	fail: {
		bed: "fill",
		glyph: [{
			d: "M2.8 2.8L7.2 7.2M7.2 2.8L2.8 7.2",
			paint: "stroke"
		}]
	},
	off: {
		bed: "edge",
		glyph: [{
			d: "M2.6 5H7.4",
			paint: "stroke"
		}]
	},
	unknown: {
		bed: "dashed",
		glyph: [{
			d: "M3.5 3.6a1.6 1.6 0 1 1 2.2 1.5C5.2 5.3 5 5.6 5 6.1M5 7.9V8",
			paint: "stroke"
		}]
	},
	fallback: {
		bed: "edge",
		glyph: [{
			d: "M7.6 5.6A2.7 2.7 0 1 1 6.9 2.9M7.4 1.4V3.3H5.5",
			paint: "stroke"
		}]
	}
};
/**
* An ended task's (or round's) ONE state: the runner's verdict and the
* model's report folded into the role that most needs the reader. Both axes
* stay readable: the chip's title says both, the detail layer shows both.
*/
function _endedState(state, outcome, t) {
	const title = executionText(state, t) + (outcome === "" && state !== "ok" ? "" : " · " + reportText(outcome, t, state));
	const word = state === "failed" ? "failed" : state === "timeout" ? "timeout" : state === "cancelled" ? "cancelled" : state === "queued" ? "notStarted" : state === "quota" ? "quota" : state === "blocked" || outcome === "BLOCKED" ? "blocked" : ![
		"ok",
		"partial",
		"unverified"
	].includes(state) ? "unknown" : outcome === "DONE" ? "done" : outcome === "PARTIAL" ? "partial" : "noReport";
	const role = {
		failed: "fail",
		timeout: "fail",
		cancelled: "off",
		notStarted: "off",
		quota: "partial",
		blocked: "partial",
		done: "done",
		partial: "partial",
		noReport: "unknown",
		unknown: "unknown"
	}[word];
	return {
		text: t("queue.verdict." + word),
		role,
		title
	};
}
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
const FACT_ORDER = [
	"model",
	"filed",
	"tries",
	"receipt",
	"when",
	"took",
	"cost"
];
const RESIDENT_CHIPS = 1;
/** Each fact's one cell: its line and its track (styles.module.css places `[data-tq-fact=…]` accordingly). */
const FACT_CELL = {
	model: {
		line: 2,
		track: "main"
	},
	filed: {
		line: 2,
		track: "full"
	},
	tries: {
		line: 2,
		track: "aside"
	},
	receipt: {
		line: 2,
		track: "aside"
	},
	when: {
		line: 3,
		track: "when"
	},
	took: {
		line: 3,
		track: "took"
	},
	cost: {
		line: 3,
		track: "aside"
	}
};
const ROW_KINDS = {
	source: {
		lead: true,
		value: true,
		facts: []
	},
	head: {
		lead: true,
		value: false,
		facts: []
	},
	task: {
		lead: true,
		value: false,
		facts: [
			"model",
			"tries",
			"when",
			"took",
			"cost"
		]
	},
	ended: {
		lead: true,
		value: false,
		facts: [
			"model",
			"receipt",
			"when",
			"took",
			"cost"
		]
	},
	round: {
		lead: true,
		value: false,
		facts: [
			"filed",
			"when",
			"took"
		]
	}
};
/** A clock for a fixed cell: "19:40" today, "10/4 19:40" another day. */
function clockOf(ms, now) {
	const d = new Date(ms);
	const n = new Date(now);
	const hm = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
	return d.toDateString() === n.toDateString() ? hm : `${d.getMonth() + 1}/${d.getDate()} ${hm}`;
}
/**
* A live task's state chip: the short word (the group head already names the
* agent), its role, and the whole phrase (_taskStatus: which lock, the wake
* and the window it waits for) as the chip's title. A wake time is the 'when'
* cell, where an ended task keeps when it ended.
*/
function _taskState(task, t, now = Date.now(), windows) {
	const status = _taskStatus(task, t, now, windows);
	const stamp = (ms) => resetStampOf(t, {
		resetAt: "",
		resetAtMs: ms
	}, now);
	const since = task.startedAtMs ?? task.queuedAtMs;
	const when = (task.waiting === "quota" || task.waiting === "retry" || task.waiting === "later") && task.wakeAtMs !== null ? {
		text: clockOf(task.wakeAtMs, now),
		said: t("queue.fact.wakes", { time: stamp(task.wakeAtMs) }),
		voice: "warn"
	} : since != null ? {
		text: clockOf(since, now),
		said: t(_slotOf(task) === null ? "queue.fact.queuedAt" : "queue.fact.startedAt", { time: stamp(since) })
	} : null;
	const slot = _slotOf(task);
	const word = task.cancelling ? "cancelling" : task.waiting === "lock" ? task.position ? "queuedAt" : "queued" : task.waiting === "slot" ? "slot" : task.waiting === "memory" ? "memory" : task.waiting === "quota" ? "quota" : task.waiting === "retry" ? "retry" : task.waiting === "later" ? "later" : slot === null ? "starting" : slot.slot === "1" ? "running" : "runningSlot";
	const role = word === "running" || word === "runningSlot" ? "run" : word === "queued" || word === "queuedAt" || word === "slot" ? "queue" : word === "quota" ? "sleep" : word === "cancelling" ? "off" : "wait";
	return {
		chip: {
			text: t("queue.tag." + word, {
				n: task.position ?? 0,
				slot: slot?.slot ?? ""
			}),
			role,
			title: status.text
		},
		when
	};
}
/** The model cell: the full model name and effort, and the fallback mark when it ran on another model. */
function modelFact(task, live, t) {
	const m = modelLine(task, live);
	if (m.model === "") return null;
	const label = _modelView(m.model).label;
	const redundantEffort = m.effort !== "" && new RegExp("(?:^|[\\s-])" + m.effort.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "$", "i").test(label);
	const text = label + (m.effort && !redundantEffort ? " · " + m.effort : "");
	const requested = task.modelRequested ?? "";
	return {
		text,
		title: m.model,
		said: text + (m.fallback ? " · " + t("queue.fallbackTitle", { requested: _modelView(requested).label }) : ""),
		mark: m.fallback ? {
			role: "fallback",
			text: t("queue.fallbackMark"),
			title: t("queue.fallbackTitle", { requested: _modelView(requested).label })
		} : null
	};
}
/** The cost cell: the API-price estimate, 'free', or '—' when the model has no price row (title says which). */
function costFact(task, t, live) {
	const cost = _costOf(task);
	if (cost === null) return null;
	const legend = t("queue.chip.cost") + (live ? " · " + t("queue.d.costLive") : "");
	return cost.kind === "unpriced" ? {
		text: "—",
		said: t("queue.chip.unpriced"),
		title: t("queue.chip.unpriced") + " · " + legend,
		voice: "quiet"
	} : {
		text: cost.kind === "free" ? t("queue.chip.free") : cost.short,
		said: legend + " " + cost.short,
		title: legend
	};
}
/** A live task as a row: state chip; model, tries; when it wakes, how long, cost so far. */
function taskRow(task, t, now, open, windows) {
	const state = _taskState(task, t, now, windows);
	const since = task.queuedAtMs ?? task.startedAtMs;
	const running = _slotOf(task) !== null;
	const tries = [task.attempts > 1 ? t("queue.attempt", { n: task.attempts }) : null, task.stalls ? t("queue.stalls", { n: task.stalls }) : null].filter((part) => part !== null);
	return {
		kind: "task",
		key: task.id,
		lead: {
			agent: task.agent,
			size: 12
		},
		name: task.name,
		state: state.chip,
		facts: {
			model: modelFact(task, true, t),
			tries: tries.length === 0 ? null : {
				text: tries.join(" · "),
				voice: task.stalls ? "warn" : void 0
			},
			when: state.when,
			took: since == null ? null : {
				text: durationOf(t, now - since),
				said: t(running ? "queue.chip.elapsed" : "queue.chip.waiting", { time: durationOf(t, now - since) })
			},
			cost: costFact(task, t, true)
		},
		open: () => {
			open(task.id);
		},
		attrs: {
			"data-tq-task": task.id,
			"data-tq-waiting": task.waiting
		}
	};
}
/** An ended task as a row: its one verdict; model and receipts; when, how long, what it cost. */
function endedRow(task, t, now, open) {
	const stamp = (ms) => resetStampOf(t, {
		resetAt: "",
		resetAtMs: ms
	}, now);
	return {
		kind: "ended",
		key: task.id,
		lead: {
			agent: task.agent,
			size: 12
		},
		name: task.name,
		state: _endedState(task.state, task.outcome, t),
		facts: {
			model: modelFact(task, false, t),
			receipt: notifyChannels(task).length === 0 ? null : {
				text: "",
				receipts: notifyChannels(task).map((ch) => ({
					ch,
					state: _notifyState(task, ch, false)
				})),
				said: notifyChannels(task).map((ch) => t("queue.notify." + _notifyState(task, ch, false), { ch: t("queue.ch." + ch) })).join(" · ")
			},
			when: task.updatedAtMs === null ? null : {
				text: agoOf(t, now - task.updatedAtMs),
				title: t("queue.d.endedAt") + " " + stamp(task.updatedAtMs)
			},
			took: task.startedAtMs === null || task.updatedAtMs === null ? null : {
				text: durationOf(t, task.updatedAtMs - task.startedAtMs),
				said: t("queue.chip.took", { time: durationOf(t, task.updatedAtMs - task.startedAtMs) })
			},
			cost: costFact(task, t, false)
		},
		open: () => {
			open(task.id);
		},
		attrs: {
			"data-tq-task": task.id,
			"data-tq-waiting": ""
		}
	};
}
/**
* What a round routed through the filing gate, from the third `/` field patrol.sh writes
* (`P1#2240 P2#2241 +2 digest +1 comment`, 2026-10-01): each issue with its severity, how many
* findings went to the digest, how many were added to an issue on the same root cause. A P0 is
* said as a warning. Null when the round filed nothing (or ran before the field existed).
*/
function roundFiled(filed, t) {
	const issues = [...filed.matchAll(/\b(P[0-3])#(\d+)/g)].map((m) => ({
		sev: m[1],
		n: m[2]
	}));
	const digest = Number(/\+(\d+) digest\b/.exec(filed)?.[1] ?? 0);
	const comment = Number(/\+(\d+) comment\b/.exec(filed)?.[1] ?? 0);
	const candidate = Number(/\+(\d+) candidate\b/.exec(filed)?.[1] ?? 0);
	const parts = [
		...issues.length > 0 ? [{ text: t("queue.round.issueCount", { n: issues.length }) }] : [],
		...issues.map(({ sev, n }) => ({
			text: `${sev} #${n}`,
			severity: sev,
			href: `https://github.com/KCNyu/clawock/issues/${n}`
		})),
		...digest > 0 ? [{ text: t("queue.round.digest", { n: String(digest) }) }] : [],
		...comment > 0 ? [{ text: t("queue.round.comment", { n: String(comment) }) }] : [],
		...candidate > 0 ? [{ text: t("queue.round.candidate", { n: String(candidate) }) }] : []
	];
	if (parts.length === 0) return null;
	return {
		text: parts.map((part) => part.text).join(" · "),
		parts,
		said: t("queue.round.filed", { what: parts.map((part) => part.text).join(", ") }),
		title: filed,
		voice: issues.some(({ sev }) => sev === "P0") ? "warn" : void 0
	};
}
/** A finished patrol round as a row (rounds.tsv: `[preempted:|yielded:]STATE[/OUTCOME[/FILED]]`). */
function roundRow(round, t, now) {
	const how = /^(preempted|yielded):/.exec(round.result)?.[1] ?? "";
	const [state = "", outcome = "", filed = ""] = round.result.slice(how === "" ? 0 : how.length + 1).split("/");
	const ended = localStampMs(round.endedAt);
	return {
		kind: "round",
		key: "round-" + round.endedAt + round.round,
		lead: { section: "patrol" },
		name: round.axis === "" ? round.round : t("queue.round.name", {
			round: round.round,
			axis: round.axis
		}),
		state: how === "preempted" ? {
			text: t("queue.round.preempted"),
			role: "partial",
			title: round.result
		} : how === "yielded" ? {
			text: t("queue.round.yielded"),
			role: "off",
			title: round.result
		} : {
			..._endedState(state, outcome, t),
			title: round.result
		},
		facts: {
			filed: roundFiled(filed, t),
			model: round.model === void 0 || round.model === "" ? null : {
				text: (round.agent === void 0 || round.agent === "" || round.model.startsWith(round.agent + "/") ? "" : round.agent + " · ") + round.model,
				title: round.task === void 0 || round.task === "" ? round.model : round.task
			},
			when: ended === null ? null : {
				text: agoOf(t, now - ended),
				title: t("queue.d.endedAt") + " " + round.endedAt
			},
			took: round.seconds === null ? null : {
				text: durationOf(t, round.seconds * 1e3),
				said: t("queue.chip.took", { time: durationOf(t, round.seconds * 1e3) })
			}
		},
		attrs: { "data-tq-round": round.round }
	};
}
/** A task the queue may reorder: waiting for the lock, current runner, not patrol, not protected. */
const reorderable = (task) => task.waiting === "lock" && !task.patrol && !task.protected && (task.runnerApi ?? 1) >= 2;
/** Live tasks of one agent in the order they hold / will take its lock. */
function groupOrder(tasks, queue) {
	const rank = (task) => {
		if (task.slot !== "" || queue?.holder === task.id) return 0;
		const at = queue?.order.indexOf(task.id) ?? -1;
		return at >= 0 ? 1 + at : 1e3;
	};
	return [...tasks].sort((a, b) => rank(a) - rank(b) || (a.queuedAtMs ?? a.startedAtMs ?? 0) - (b.queuedAtMs ?? b.startedAtMs ?? 0));
}
/**
* The panel's sources in providers.ts's order (sourceRank: the paid,
* exclusive allowances first, the free pool last, anything without a row
* among the paid ones). A joined row with a dispatch agent renders with its
* queue; an agent the queue reports that no row names gets a line of its own;
* a provider without an agent renders when the balance answer has it. Agent
* rows need a dispatcher (C3 ②: without one only providers render); a
* provider row needs its provider.
*/
function _panelSources(providers, queue) {
	const dispatcher = queue !== null && queue.available;
	const agents = dispatcher ? /* @__PURE__ */ new Set([...(queue.slotLimits ?? []).map((l) => l.agent), ...queue.active.map((t) => t.agent)]) : /* @__PURE__ */ new Set();
	const byId = new Map(providers.map((row) => [row.provider, row]));
	const out = [];
	const placed = /* @__PURE__ */ new Set();
	for (const join of PROVIDER_JOIN) {
		const provider = join.provider === null ? null : byId.get(join.provider) ?? null;
		if (join.agent === null ? provider === null : provider === null && !dispatcher) continue;
		if (join.agent === "agy" && provider === null && !agents.has(join.agent)) continue;
		const key = join.provider ?? join.agent;
		out.push({
			key,
			label: provider?.label ?? _agentLabel(join.agent ?? key),
			join,
			provider,
			agent: dispatcher ? join.agent : null
		});
		placed.add(key);
	}
	if (dispatcher) for (const agent of agents) {
		if (agent === "" || placed.has(agent) || PROVIDER_JOIN.some((j) => j.agent === agent)) continue;
		out.push({
			key: agent,
			label: _agentLabel(agent),
			join: null,
			provider: null,
			agent
		});
		placed.add(agent);
	}
	for (const provider of providers) {
		if (placed.has(provider.provider)) continue;
		out.push({
			key: provider.provider,
			label: provider.label,
			join: null,
			provider,
			agent: null
		});
	}
	return out.map((source, at) => ({
		source,
		at,
		rank: sourceRank({
			provider: source.provider?.provider ?? source.join?.provider,
			agent: source.agent ?? source.join?.agent
		})
	})).sort((a, b) => a.rank - b.rank || a.at - b.at).map(({ source }) => source);
}
/** Where the free pool is: the model the latest opencode task used, and the next one in file order. */
function _poolPosition(result) {
	const pool = result?.opencodePool ?? [];
	const used = [...result?.active ?? [], ...result?.recent ?? []].filter((task) => task.agent === "opencode").find((task) => (task.modelUsed ?? "") !== "" && task.attempts > 0)?.modelUsed ?? "";
	if (pool.length === 0) return used === "" ? null : {
		current: used,
		next: "",
		fromOrder: false
	};
	const at = pool.indexOf(used);
	if (at < 0) return {
		current: pool[0],
		next: pool[1] ?? pool[0],
		fromOrder: true
	};
	return {
		current: used,
		next: pool[(at + 1) % pool.length],
		fromOrder: false
	};
}
/**
* A queue's state chip, the same on the folded line and on its group's head:
* the ONE state that most needs the reader, with its count — asleep on quota,
* then queued behind the lock or a slot, then another wait, then running. A
* wait outranks running because a queue implies its holder runs. Idle is no
* chip at all. `text` is every count (the line's aria-label and title).
*/
function _queueState(t, tasks) {
	const run = tasks.filter((task) => task.slot !== "").length;
	const queued = tasks.filter(queuedFor).length;
	const quota = tasks.filter((task) => task.waiting === "quota").length;
	const other = tasks.filter((task) => task.waiting === "retry" || task.waiting === "memory" || task.waiting === "later").length;
	const present = [
		[
			"panel.q.quota",
			quota,
			"sleep"
		],
		[
			"panel.q.queued",
			queued,
			"queue"
		],
		[
			"panel.q.wait",
			other,
			"wait"
		],
		[
			"panel.q.run",
			run,
			"run"
		]
	].filter(([, n]) => n > 0);
	const text = present.length === 0 ? t("panel.q.idle") : present.map(([key, n]) => t(key, { n })).join(" · ");
	const top = present[0];
	return {
		text,
		chip: top === void 0 ? null : {
			text: t(top[0], { n: top[1] }),
			role: top[2],
			title: text
		}
	};
}
/**
* A source's value column: the allowance headline (used % of the first
* window, or the balance) and its tone; for the free pool, "free" — where
* the rotation stands is a fact of its group. `reset` (the headline window's,
* resetStampOf) is read out in the line's label; the clocks themselves are
* drawn once, on the group's window bars.
*/
function sourceReading(source, row, queue, t) {
	if (row !== void 0) return {
		value: row.view.value,
		reset: row.view.reset === null ? null : "↻ " + row.view.reset,
		tone: row.view.tone,
		level: row.view.level,
		windows: row.view.windows,
		windowsText: row.view.windowsText,
		resets: row.view.resets,
		title: row.view.title
	};
	if (source.join?.kind === "pool") {
		const pos = _poolPosition(queue);
		const size = queue?.opencodePool?.length ?? 0;
		return {
			value: t("panel.free"),
			reset: null,
			tone: "none",
			level: null,
			windows: [],
			windowsText: "",
			resets: [],
			title: (pos === null ? t("panel.poolUnread") : t("panel.pool", {
				current: pos.current,
				next: pos.next || "—"
			}) + (pos.fromOrder ? t("panel.poolOrder") : "")) + (size > 1 ? " · " + t("panel.poolSwap", { n: size }) : "")
		};
	}
	return {
		value: "—",
		reset: null,
		tone: "none",
		level: null,
		windows: [],
		windowsText: "",
		resets: [],
		title: ""
	};
}
/** The patrol phase's role: running blue, giving way amber (a wait), between rounds off, stopped red. */
const PATROL_ROLE = {
	running: "run",
	yielding: "wait",
	waiting: "off",
	stopped: "fail",
	unknown: "unknown"
};
/** rounds.tsv's local "YYYY-MM-DD HH:MM:SS" as epoch ms, null when it is not one. */
function localStampMs(stamp) {
	const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?$/.exec(stamp.trim());
	if (!m) return null;
	const y = +m[1], mo = +m[2], d = +m[3], h = +m[4], mi = +m[5], s = +(m[6] ?? 0);
	if (mo < 1 || mo > 12 || d < 1 || d > 31 || h > 23 || mi > 59 || s > 59) return null;
	const dt = new Date(y, mo - 1, d, h, mi, s);
	if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d || dt.getHours() !== h || dt.getMinutes() !== mi || dt.getSeconds() !== s) return null;
	return dt.getTime();
}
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
function _patrolReason(detail) {
	const wrap = /^asking \S+ to wrap up within \d+s: (.*)$/.exec(detail);
	const why = wrap?.[1] ?? detail.replace(/^(?:waiting: |preempting \S+?(?: after a \d+s wrap-up grace)?: )/, "");
	const manual = /^(\S+) is (?:waiting for (?:an \S+ run slot|its agent lock|the \S+ lock)|queued behind the round's \S+ lock)/.exec(why);
	return {
		kind: manual ? "manual" : /^the \S+ run slot is busy$/.test(why) ? "slot" : /^memory telemetry unavailable/.test(why) ? "memoryUnread" : /^memory (?:headroom low|pressure):/.test(why) ? "memory" : "other",
		task: manual?.[1] ?? "",
		wrapUp: wrap !== null
	};
}
/** The supervisor's live status as the patrol head's caption: when the next round is, what it runs now, or why it gives way. */
function patrolCaption(result, t, now) {
	const patrol = result.patrol;
	const reason = _patrolReason(patrol.detail);
	const current = result.active.find((task) => task.id === patrol.round);
	const dispatched = /round (\S+) \(([^)]+)\)/.exec(patrol.detail);
	const axis = dispatched?.[2] ?? /^patrol-(.+)-\d{8}-\d{6}$/.exec(patrol.round)?.[1] ?? "";
	const out = [];
	if (patrol.phase === "waiting" && patrol.untilMs !== null) {
		out.push({ text: t("queue.patrolState.waitingUntil", { time: resetStampOf(t, {
			resetAt: "",
			resetAtMs: patrol.untilMs
		}, now) }) });
		out.push({ text: t(patrol.untilMs > now ? "queue.patrol.remaining" : "queue.patrol.due", { time: durationOf(t, Math.max(0, patrol.untilMs - now)) }) });
	}
	if (patrol.phase === "yielding" || reason.wrapUp) {
		const why = reason.kind === "manual" ? t("queue.patrol.giveWay") : reason.kind === "slot" ? t("queue.patrol.waitSlot") : reason.kind === "memory" ? t("queue.patrol.memory") : reason.kind === "memoryUnread" ? t("queue.patrol.memoryUnread") : t("queue.patrol.otherReason");
		if (reason.wrapUp) out.push({
			text: t("queue.patrol.wrapUp"),
			voice: "warn"
		});
		out.push({
			text: why,
			voice: "warn",
			title: patrol.detail
		});
		if (reason.task !== "") out.push({
			text: reason.task,
			title: t("queue.patrol.forTask", { id: reason.task })
		});
	}
	if (patrol.phase === "running" || patrol.phase === "yielding" && current !== void 0) {
		if (dispatched || axis) out.push({
			text: dispatched ? t("queue.round.name", {
				round: dispatched[1],
				axis
			}) : axis,
			title: patrol.round
		});
		if (current?.startedAtMs != null) out.push({ text: t("queue.chip.elapsed", { time: durationOf(t, now - current.startedAtMs) }) });
		if (current !== void 0 && current.waiting !== "") out.push({
			text: _taskStatus(current, t, now).text,
			voice: "warn"
		});
	}
	return out;
}
/** The cost cell: an API-price estimate, 'free', or '—' when the model is unpriced; null when nothing was recorded. */
function _costOf(task) {
	if (task.tokensTotal == null) return null;
	const cost = task.costUsd ?? "";
	if (cost === "free") return {
		short: "free",
		kind: "free"
	};
	if (/^\d+(\.\d+)?$/.test(cost)) return {
		short: "$" + cost,
		kind: "usd"
	};
	return {
		short: "—",
		kind: "unpriced"
	};
}
/**
* A source as a row: the sidebar's folded line and its group's head in the
* panel are this one view (the same glyph, name and value in the same
* columns), so the line a reader taps is the line the panel opens on. The
* folded line adds the queue's one state chip (its tasks are not on screen);
* the head adds its caption — the plan, the run slots, the pool — in words.
*/
function sourceView(source, row, result, t) {
	const reading = sourceReading(source, row, result, t);
	const queue = source.agent === null || result === null || !result.available ? null : _queueState(t, result.active.filter((task) => task.agent === source.agent));
	const lane = source.agent === null || result === null || !result.available ? void 0 : _slotLanes(result).find((l) => l.agent === source.agent);
	const snapshot = row?.result.snapshot;
	return {
		kind: "source",
		key: source.key,
		lead: { source },
		name: source.label,
		value: {
			text: reading.value,
			tone: reading.tone,
			level: reading.level,
			unit: snapshot === null || snapshot === void 0 ? void 0 : snapshot.unit === "pct" ? t("balance.used") : t("balance.balanceShort"),
			foldedUnit: snapshot?.unit === "money" ? t("balance.balanceShort") : void 0,
			windows: reading.windows,
			windowsText: reading.windowsText,
			resets: reading.resets,
			stale: reading.tone === "stale"
		},
		state: queue?.chip ?? null,
		facts: {},
		caption: [{ text: source.join?.plan === void 0 ? "" : t(source.join.plan) }, lane === void 0 ? { text: "" } : {
			text: t("queue.slotCount", {
				used: lane.used,
				max: lane.max ?? "—"
			}),
			voice: lane.tone === "stale" ? "warn" : void 0,
			title: t("queue.lanesTitle")
		}],
		reading,
		queue
	};
}
/**
* A readable Providers-tab snapshot alerts when usage is unavailable, a
* window is at least 90% used, or money balance plus credit is at or below
* zero. Usage from 70% up to 90% warns. Stale is the normal overnight state
* and must never turn the dot red. The sidebar chip and task-detail hairlines use `_usedLevel`'s
* lowPct-derived tiers; this predicate only owns the quota bar/row (#3450).
*/
function providerSignal(row) {
	const result = row.result;
	if (!result.configured) return "none";
	if (result.status === "stale") return "stale";
	const snapshot = result.snapshot;
	if (snapshot === null) return "none";
	if (snapshot.unit !== "pct") {
		if (invalidMoneyBalance(snapshot)) return "none";
		const total = balanceAmount(snapshot.totalBalance);
		const credit = balanceAmount(snapshot.grantedBalance) ?? 0;
		if (total === null) return "none";
		if (!snapshot.isAvailable || total + credit <= 0) return "alert";
		return result.low || total < 10 ? "warn" : "ok";
	}
	const windows = (snapshot.windows ?? []).filter((window) => Number.isFinite(window.percent));
	if (windows.length === 0) return "none";
	if (snapshot.isAvailable === false || windows.some((window) => window.percent >= 90)) return "alert";
	return windows.some((window) => window.percent >= 70) ? "warn" : "ok";
}
/** The provider rows the panellist dot / tab dot watches: only real providers, never the free pool. */
function providerAlerts(rows) {
	return rows.filter((row) => providerSignal(row) === "alert");
}
/** A source's start→end window for the second line: the longest (last) window carries the week context. */
function providerWindowView(row, t, now) {
	const windows = row?.result.snapshot?.windows ?? [];
	if (windows.length === 0) return null;
	const window = windows[windows.length - 1];
	if (window.resetAtMs == null) return null;
	const startMs = window.durationMins != null && window.durationMins > 0 ? window.resetAtMs - window.durationMins * 6e4 : null;
	if (startMs === null) return null;
	const start = resetStampPartsOf(t, {
		resetAt: "",
		resetAtMs: startMs
	}, now);
	const end = resetStampPartsOf(t, {
		resetAt: window.resetAt,
		resetAtMs: window.resetAtMs
	}, now);
	return {
		startDate: start.date,
		startDetail: start.detail,
		endDate: end.date,
		endDetail: end.detail
	};
}
/**
* The Providers segment's view model. A percentage provider leads with its
* first (5h) window and puts the week on the right; a money provider leads
* with the balance and leaves the right column empty (heterogeneous units are
* not forced into a false alignment). `sourceReading` still owns the value,
* tone and title, so the old panel and the new row cannot disagree.
*/
function providerRowView(source, row, result, t, now) {
	const view = sourceView(source, row, result, t);
	const signal = row === void 0 ? "none" : providerSignal(row);
	const windows = row?.result.snapshot?.windows ?? [];
	const isPct = row?.result.snapshot?.unit === "pct";
	let primary = view.reading.value;
	let secondary = null;
	let secondaryIdx = 1;
	if (isPct && windows.length > 0) {
		const labels = windowsOf(t, row.result, now);
		let tightestIdx = -1;
		let tightestPct = -1;
		for (let i = 0; i < windows.length; i += 1) {
			const p = windows[i]?.percent;
			if (p !== null && p !== void 0 && Number.isFinite(p) && p > tightestPct) {
				tightestPct = p;
				tightestIdx = i;
			}
		}
		if (tightestIdx > 1 && tightestPct >= 70) secondaryIdx = tightestIdx;
		const first = labels[0];
		if (first !== void 0) primary = first.percent === null ? first.label + " —" : first.label + " " + Math.round(first.percent) + "%";
		const second = labels[secondaryIdx];
		if (second !== void 0) secondary = second.percent === null ? second.label + " —" : second.label + " " + Math.round(second.percent) + "%";
	}
	const chip = signal === "stale" ? {
		text: t("balance.staleShort"),
		role: "sleep"
	} : view.queue?.chip ?? null;
	const window = isPct ? providerWindowView(row, t, now) : null;
	const windowText = window === null ? "" : [window.startDate, window.startDetail].filter((part) => part !== "").join(" ") + " → " + [window.endDate, window.endDetail].filter((part) => part !== "").join(" ");
	const secondaryWin = windows[secondaryIdx];
	const resetWindow = secondaryWin !== void 0 && (secondaryWin.percent ?? 0) >= 90 ? secondaryWin : windows[0];
	const reset = resetWindow === void 0 ? null : resetStampPartsOf(t, {
		resetAt: resetWindow.resetAt,
		resetAtMs: resetWindow.resetAtMs
	}, now);
	const tone = signal === "alert" ? "alert" : signal === "warn" ? "warn" : signal === "stale" ? "stale" : signal === "ok" ? "ok" : "none";
	const near = (window) => window.percent !== null && window.percent >= 70 && window.percent < 90;
	const windowTone = (window) => window.percent !== null && window.percent >= 90 ? "alert" : near(window) ? "warn" : "ok";
	const primaryTone = signal === "alert" ? "alert" : signal === "stale" ? "stale" : signal === "none" ? "none" : isPct && windows[0] !== void 0 ? windowTone(windows[0]) : signal === "warn" ? "warn" : "ok";
	const secondaryTone = signal === "stale" ? "stale" : isPct && secondaryWin !== void 0 ? signal === "alert" ? "alert" : windowTone(secondaryWin) : "ok";
	const maxUsed = Math.max(0, ...windows.map((window) => window.percent ?? 0));
	const state = row === void 0 ? "free" : row.result.status === "failed" || signal === "none" || row.result.snapshot === null ? "unknown" : signal === "stale" ? "stale" : maxUsed >= 100 ? "exhausted" : signal === "alert" ? "alert" : signal === "warn" ? "warn" : "ok";
	const bar = !isPct || signal === "none" || windows.length === 0 ? null : {
		pct: Math.min(100, maxUsed),
		state: signal === "stale" ? "stale" : signal === "alert" ? "alert" : signal === "warn" ? "warn" : "ok"
	};
	if (state === "exhausted") primary = t("workbench.provider.state.exhausted");
	const aria = [
		source.label,
		primary,
		secondary,
		chip?.text,
		windowText,
		signal === "alert" ? t("workbench.provider.alert") : ""
	].filter((part) => part !== null && part !== void 0 && part !== "").join(" · ");
	return {
		key: source.key,
		source,
		label: source.label,
		provider: source.provider?.provider ?? null,
		agent: source.agent,
		primary,
		secondary,
		signal,
		state,
		tone,
		primaryTone,
		secondaryTone,
		chip,
		window,
		reset,
		bar,
		note: row?.note ?? null,
		title: view.reading.title,
		aria
	};
}
/** `4200` → `4.2k`, `83123861` → `83.1M`: token counts read at a glance, exact value in the aria text. */
function _fmtTokens(n) {
	if (n < 1e3) return String(n);
	if (n < 1e6) return (n / 1e3).toFixed(n < 1e4 ? 1 : 0) + "k";
	return (n / 1e6).toFixed(n < 1e7 ? 2 : 1) + "M";
}
/** The ended-task list: frozen result, finished time and cost, newest first (host order). */
function historyRowsView(result, t, now) {
	return (result?.recent ?? []).map((task) => {
		const chip = _endedState(task.state, task.outcome, t);
		const cost = _costOf(task);
		const costText = cost === null ? "" : cost.kind === "usd" ? "$" + (task.costUsd ?? "") : cost.kind === "free" ? t("queue.d.costFreeShort") : t("queue.d.costUnpriced");
		const at = task.finishedAtMs ?? task.updatedAtMs;
		const meta = [task.agent === "" ? "" : _agentLabel(task.agent), at === null || at === void 0 ? "" : agoOf(t, Math.max(0, now - at))].filter((part) => part !== "").join(" · ");
		const usd = cost === null ? null : cost.kind === "usd" ? task.costUsd === void 0 || task.costUsd === "" || !Number.isFinite(Number(task.costUsd)) ? null : Number(task.costUsd) : cost.kind === "free" ? 0 : null;
		return {
			id: task.id,
			title: taskTitle(task),
			stateText: chip.text,
			stateRole: chip.role,
			tone: endedTone(task),
			meta,
			cost: costText,
			atMs: at ?? null,
			agent: task.agent,
			costUsd: usd,
			aria: t("workbench.history.rowAria", {
				title: taskTitle(task),
				state: chip.text,
				cost: costText === "" ? t("workbench.info.none") : costText
			})
		};
	});
}
/** Severity order for the segment: alert first, then stale, then near-limit, then normal. */
const PROVIDER_RANK = {
	alert: 0,
	stale: 1,
	warn: 2,
	ok: 3,
	none: 4
};
/** The Providers segment: sources in severity order, same-severity rows by label. */
function providerRowsView(sources, rows, result, t, now) {
	return sources.map((source) => providerRowView(source, source.provider === null ? void 0 : rows.get(source.provider.provider), result, t, now)).sort((a, b) => PROVIDER_RANK[a.signal] - PROVIDER_RANK[b.signal] || a.label.localeCompare(b.label));
}
/** Provider rows with their display projection: what every surface of the cell reads. */
function balanceRows(result, t, now) {
	return (result?.providers ?? []).map((provider) => ({
		...provider,
		view: _rowDisplay(provider.result, t, now, provider.provider === "agy"),
		note: _balanceNote(provider.result, t, now, provider.provider === "agy")
	}));
}
/** The provider windows of an agent (a quota wait names the reset it waits for). */
function agentWindows(rows, agent) {
	const join = PROVIDER_JOIN.find((j) => j.agent === agent);
	return (join?.provider ? rows.get(join.provider) : void 0)?.result.snapshot?.windows;
}
function allowanceDetail(row, t, now) {
	const wins = row.result.snapshot === null ? [] : windowsOf(t, row.result, now);
	if (wins.length > 0) return {
		kind: "windows",
		windows: wins.map((w) => {
			const fill = w.percent === null ? null : Math.max(0, Math.min(100, Math.round(w.percent)));
			const state = row.view.tone === "stale" ? "stale" : fill === null ? "unknown" : _usedLevel(fill, row.result.threshold);
			return {
				label: w.label,
				percent: w.percent,
				fill,
				reset: w.reset,
				state
			};
		})
	};
	if (row.note !== null) return null;
	const title = row.view.title;
	if (title === "") return null;
	const prefix = t("balance.apiBalance") + " · ";
	return {
		kind: "text",
		text: title.startsWith(prefix) ? title.slice(prefix.length) : title
	};
}
function panelGroup(source, result, rows, t, now, open) {
	const row = source.provider === null ? void 0 : rows.get(source.provider.provider);
	const agent = source.agent;
	const tasks = agent === null || result === null ? [] : result.active.filter((task) => task.agent === agent);
	const queue = agent === null ? void 0 : (result?.queues ?? []).find((q) => q.agent === agent);
	const notes = [];
	if (queue?.held && tasks.every((task) => task.id !== queue.holder)) notes.push(queue.holder !== "" ? t("queue.holderOther", { id: queue.holder }) : t("queue.holderUnnamed"));
	if (queue?.quotaUntilMs) notes.push(t("queue.quotaHint", {
		time: resetStampOf(t, {
			resetAt: "",
			resetAtMs: queue.quotaUntilMs
		}, now),
		by: queue.quotaBy
	}));
	const balanceNote = row === void 0 ? null : row.note;
	const { reading: _reading, queue: _queue, ...view } = sourceView(source, row, result, t);
	let detail = row === void 0 ? null : allowanceDetail(row, t, now);
	if (detail === null && source.join?.kind === "pool") {
		const pool = _poolPosition(result);
		const poolSize = result?.opencodePool?.length ?? 0;
		const parts = [pool === null ? t("panel.poolUnread") : t("panel.pool", {
			current: _modelView(pool.current).label,
			next: pool.next === "" ? "—" : _modelView(pool.next).label
		}) + (pool.fromOrder ? t("panel.poolOrder") : ""), poolSize > 1 ? t("panel.poolSize", { n: poolSize }) : ""].filter((part) => part !== "");
		if (parts.length > 0) detail = {
			kind: "text",
			text: parts.join(" · ")
		};
	}
	return {
		source,
		head: {
			...view,
			state: null,
			key: "head-" + source.key,
			attrs: { "data-pp-head": source.key }
		},
		row,
		balanceNote,
		detail,
		notes,
		tasks: groupOrder(tasks, queue).map((task) => ({
			task,
			row: taskRow(task, t, now, open, agentWindows(rows, task.agent))
		}))
	};
}
/** Ended work, newest first across agents: every ended task is resident. */
function recentSection(result, t, now, open) {
	if (result === null || !result.available || result.recent.length === 0) return null;
	return {
		head: {
			kind: "head",
			key: "head-recent",
			lead: { section: "recent" },
			name: t("queue.recentHeading"),
			state: null,
			facts: {}
		},
		rows: result.recent.map((task) => endedRow(task, t, now, open))
	};
}
/** A token count as one cell-sized figure: 1.49B, 625.2M, 12.3k. */
function compactCount(n) {
	const trim = (s) => s.includes(".") ? s.replace(/\.?0+$/, "") : s;
	if (n >= 1e9) return trim((n / 1e9).toFixed(2)) + "B";
	if (n >= 1e6) return trim((n / 1e6).toFixed(1)) + "M";
	if (n >= 1e3) return trim((n / 1e3).toFixed(n >= 1e5 ? 0 : 1)) + "k";
	return String(n);
}
/** A cost in its provider's unit: two decimals, a floor rather than a fake 0.00 for a sub-cent estimate. */
function moneyText(n, unit = "$") {
	if (!(n > 0)) return unit + "0";
	return n < .01 ? "<" + unit + "0.01" : unit + n.toFixed(2);
}
function usdText(n) {
	return moneyText(n, "$");
}
/**
* The card total has to fit the 72px phone metric cell at 320px, where even
* 14px WebKit overflows a two-decimal amount by a few pixels. Keep at most five
* glyphs; the exact cents stay in the cell's title.
*/
function statsTotalText(n) {
	if (n >= 1e6) return "$" + (n / 1e6).toFixed(1) + "M";
	if (n >= 1e3) return "$" + (n / 1e3).toFixed(1) + "K";
	if (n >= 100) return "$" + String(Math.round(n));
	if (n >= 10) return "$" + n.toFixed(1);
	return usdText(n);
}
function statOf(counts, name) {
	return counts.find((count) => count.name === name)?.count ?? 0;
}
function statsTokensText(tokens, unknown) {
	return tokens > 0 || unknown === 0 ? compactCount(tokens) : "—";
}
/**
* Every API cost estimate is USD: task_queue_ops.py's estimate_usd prices tokens
* with the USD list-price table, so the figure and the `$` come from one source.
* A dsh *balance* is CNY and stays ¥; it is a different quantity from this
* estimate, never a conversion input.
*
* A known zero is printed as `$0` (a cancelled task with COST_USD=0.00 is
* not missing data); `—` is reserved for a task whose model has no price row.
*/
function statsCostSuffix(agent, t) {
	const parts = [];
	if (agent.costUnpriced > 0) parts.push(t("stats.costUnpricedCount", { n: agent.costUnpriced }));
	if ((agent.costNoRun ?? 0) > 0) parts.push(t("stats.costNoRunCount", { n: agent.costNoRun ?? 0 }));
	return parts;
}
function statsCostText(agent, t) {
	const noRun = agent.costNoRun ?? 0;
	if (agent.costUsdEstimate > 0) {
		const amount = usdText(agent.costUsdEstimate);
		const suffix = statsCostSuffix(agent, t);
		return suffix.length > 0 ? amount + " · " + suffix.join(" · ") : amount;
	}
	if (agent.costUnpriced > 0) return noRun > 0 ? "— · " + t("stats.costNoRunCount", { n: noRun }) : "—";
	if (agent.costFree > 0) return noRun > 0 ? t("stats.free") + " · " + t("stats.costNoRunCount", { n: noRun }) : t("stats.free");
	if (noRun > 0) return usdText(0) + " · " + t("stats.costNoRunCount", { n: noRun });
	return usdText(0);
}
function statsCostTitle(agent, t) {
	const noRun = agent.costNoRun ?? 0;
	if (agent.costUsdEstimate > 0) {
		const note = t("stats.costUsdNote", { cost: usdText(agent.costUsdEstimate) });
		const suffix = statsCostSuffix(agent, t);
		return suffix.length > 0 ? note + " · " + suffix.join(" · ") : note;
	}
	if (agent.costUnpriced > 0) return noRun > 0 ? t("queue.d.costUnpriced") + " · " + t("stats.costNoRunCount", { n: noRun }) : t("queue.d.costUnpriced");
	if (agent.costFree > 0) return noRun > 0 ? t("queue.d.costFree") + " · " + t("stats.costNoRunCount", { n: noRun }) : t("queue.d.costFree");
	if (noRun > 0) return t("stats.costZero", { cost: usdText(0) }) + " · " + t("stats.costNoRunCount", { n: noRun });
	return t("stats.costZero", { cost: usdText(0) });
}
const ratio = (part, whole) => whole > 0 ? Math.max(0, Math.min(1, part / whole)) : 0;
/** The host chart's categorical palette, in the design system's series order. */
const VIZ_COLORS = [
	"--tq-series-1",
	"--tq-series-2",
	"--tq-series-3",
	"--tq-series-4",
	"--tq-series-5",
	"--tq-series-6"
];
/** Stable provider → colour slots; the table order may change with volume, the colour should not. */
const VIZ_ORDER = [
	"claude",
	"codex",
	"dsh",
	"opencode",
	"minimax",
	"deepseek"
];
const vizColor = (agent, at) => VIZ_COLORS[(VIZ_ORDER.includes(agent) ? VIZ_ORDER.indexOf(agent) : at) % VIZ_COLORS.length];
/** Local calendar date `date` plus `n` days, as YYYY-MM-DD (noon avoids a DST midnight). */
function addDays(date, n) {
	const d = /* @__PURE__ */ new Date(date + "T12:00:00");
	d.setDate(d.getDate() + n);
	const pad = (x) => String(x).padStart(2, "0");
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
/**
* The daily chart's data. Every day in the rolling window is present; a day with no task has
* zero bars and a zero line, not a gap. Each day's total is the sum of that day's provider
* tokens (the same objects the bars read), so the line can never drift from the bars. Returns
* null on an old ops entry with no `daily` and for a window too wide to draw as seven bars.
*/
function statsSeries(stats, agents) {
	if (stats.daily === void 0 || stats.days === null || stats.since === null) return null;
	if (stats.days < 1 || stats.days > 7) return null;
	const providers = agents.map((agent, at) => ({
		agent: agent.agent,
		label: agent.label,
		colorVar: vizColor(agent.agent, at),
		tokens: 0,
		unknown: 0
	}));
	const days = [];
	for (let i = 0; i < stats.days; i++) {
		const date = addDays(stats.since, i);
		const row = stats.daily[date] ?? {};
		const tokens = {};
		const unknowns = {};
		let total = 0;
		let unknown = 0;
		let tasks = 0;
		for (const provider of providers) {
			const stat = row[provider.agent];
			const value = stat?.tokens ?? 0;
			const unrecorded = stat?.unknown ?? 0;
			tokens[provider.agent] = value;
			unknowns[provider.agent] = unrecorded;
			total += value;
			unknown += unrecorded;
			tasks += stat?.tasks ?? 0;
			provider.tokens += value;
			provider.unknown += unrecorded;
		}
		days.push({
			date,
			label: date.slice(5).replace("-", "/"),
			tokens,
			unknowns,
			total,
			unknown,
			tasks
		});
	}
	return {
		days,
		providers,
		maxTotal: Math.max(0, ...days.map((day) => day.total)),
		total: days.reduce((sum, day) => sum + day.total, 0),
		unknown: days.reduce((sum, day) => sum + day.unknown, 0),
		emptyDays: days.filter((day) => day.tasks === 0).length
	};
}
function statsView(stats, t) {
	if (stats == null) return null;
	const title = t("stats.title");
	const cardTitle = t("stats.cardTitle");
	const baseWindow = stats.days !== null ? t("stats.window.days", { n: stats.days }) : stats.since !== null ? t("stats.window.since", { date: stats.since }) : t("stats.window.all");
	const window = stats.patrolIncluded ? t("stats.window.patrol", { window: baseWindow }) : baseWindow;
	const zeroTotals = {
		agent: "",
		label: "",
		tasks: 0,
		settled: 0,
		done: 0,
		partial: 0,
		unfinished: 0,
		live: 0,
		tokens: 0,
		tokensUnknown: 0,
		tokensText: "0",
		costText: "—",
		costTitle: "",
		share: 0,
		doneShare: 0,
		partialShare: 0,
		unfinishedShare: 0,
		liveShare: 0,
		tokensUnknown: 0,
		costUsdEstimate: 0,
		costUnpriced: 0,
		costNoRun: 0,
		costFree: 0,
		costCellText: "—",
		costTitle: ""
	};
	if (!stats.available) return {
		title,
		cardTitle,
		window,
		headline: t("stats.headline.failed", { window }),
		summaryLine: window,
		agents: [],
		totals: zeroTotals,
		maxTokens: 0,
		series: null,
		empty: "",
		footnote: t("stats.unavailable", { message: stats.error })
	};
	const selected = byAgentRank(stats.agents.filter((agent) => agent.tasks > 0));
	if (selected.length === 0) return {
		title,
		cardTitle,
		window,
		headline: window,
		summaryLine: window,
		agents: [],
		totals: zeroTotals,
		maxTokens: 0,
		series: null,
		empty: t("stats.empty"),
		footnote: t("stats.note.cost")
	};
	const agents = selected.map((agent) => {
		const tasks = Math.max(0, agent.tasks);
		const live = Math.max(0, Math.min(agent.live, tasks));
		const settled = Math.max(0, tasks - live);
		const done = Math.max(0, Math.min(statOf(agent.outcomes, "DONE"), settled));
		const partial = Math.max(0, Math.min(statOf(agent.outcomes, "PARTIAL"), settled - done));
		const unfinished = Math.max(0, settled - done - partial);
		return {
			agent: agent.agent,
			label: _agentLabel(agent.agent),
			tasks,
			settled,
			done,
			partial,
			unfinished,
			live,
			tokens: agent.tokensTotal,
			tokensUnknown: agent.tokensUnknown,
			tokensText: statsTokensText(agent.tokensTotal, agent.tokensUnknown),
			costText: statsCostText(agent, t),
			costTitle: statsCostTitle(agent, t),
			share: 0,
			doneShare: ratio(done, settled),
			partialShare: ratio(partial, settled),
			unfinishedShare: ratio(unfinished, settled),
			liveShare: ratio(live, tasks)
		};
	});
	const maxTokens = Math.max(0, ...agents.map((agent) => agent.tokens));
	for (const agent of agents) agent.share = ratio(agent.tokens, maxTokens);
	const totals = { ...zeroTotals };
	for (const [at, agent] of agents.entries()) {
		const raw = selected[at];
		totals.tasks += agent.tasks;
		totals.settled += agent.settled;
		totals.done += agent.done;
		totals.partial += agent.partial;
		totals.unfinished += agent.unfinished;
		totals.live += agent.live;
		totals.tokens += agent.tokens;
		totals.tokensUnknown += raw.tokensUnknown;
		totals.costUsdEstimate += raw.costUsdEstimate;
		totals.costUnpriced += raw.costUnpriced;
		totals.costNoRun += raw.costNoRun ?? 0;
		totals.costFree += raw.costFree;
	}
	totals.tokensText = statsTokensText(totals.tokens, totals.tokensUnknown);
	totals.costText = statsCostText(totals, t);
	totals.costCellText = totals.costUsdEstimate > 0 ? statsTotalText(totals.costUsdEstimate) : totals.costText;
	totals.costTitle = statsCostTitle(totals, t);
	totals.doneShare = ratio(totals.done, totals.settled);
	totals.partialShare = ratio(totals.partial, totals.settled);
	totals.unfinishedShare = ratio(totals.unfinished, totals.settled);
	totals.liveShare = ratio(totals.live, totals.tasks);
	return {
		title,
		cardTitle,
		window,
		headline: [
			window,
			t("stats.tasks", { n: totals.tasks }),
			t("stats.tokens", { tokens: totals.tokensText }),
			t("stats.costEstimate", { cost: totals.costText })
		].join(" · "),
		summaryLine: [
			t("stats.tasks", { n: totals.tasks }),
			t("stats.tokens", { tokens: totals.tokensText }),
			t("stats.costEstimate", { cost: totals.costText })
		].join(" · "),
		agents,
		totals,
		maxTokens,
		series: statsSeries(stats, agents),
		empty: "",
		footnote: t("stats.note.cost")
	};
}
function progressView(progress, t, now) {
	if (progress === void 0) return null;
	const unknown = t("queue.coverage.unknown");
	const records = progress.records ?? null;
	const count = (n) => n === null ? unknown : String(n);
	const issues = (label) => "https://github.com/KCNyu/clawock/issues?q=" + encodeURIComponent("is:issue is:open label:patrol label:" + label);
	const stamp = (ms, raw) => ms === null || Number.isNaN(ms) ? raw : resetStampOf(t, {
		resetAt: raw,
		resetAtMs: ms
	}, now);
	const listed = progress.areas.filter((a) => a.open !== 0).sort((a, b) => (b.open ?? -1) - (a.open ?? -1) || a.name.localeCompare(b.name));
	const most = Math.max(0, ...listed.map((a) => a.open ?? 0));
	const openAreas = progress.areas.filter((a) => (a.open ?? 0) > 0).length;
	const openLenses = progress.lenses.filter((l) => (l.open ?? 0) > 0).length;
	const unread = progress.issuesAt === "" || [...progress.areas, ...progress.lenses].some((x) => x.open === null);
	const ended = (l) => (l.last === null ? null : localStampMs(l.last.endedAt)) ?? -1e400;
	const maxRuns = Math.max(0, ...progress.lenses.map((l) => l.rounds ?? 0));
	const conclusion = openAreas > 0 ? t("queue.coverage.openAreas", { n: openAreas }) : openLenses > 0 ? t("queue.coverage.openLenses", { n: openLenses }) : unread ? t("queue.coverage.openUnknown") : t("queue.coverage.openNone");
	return {
		title: t("queue.coverage.title"),
		conclusion,
		tone: openAreas > 0 || openLenses > 0 ? "open" : unread ? "unknown" : "none",
		alerts: [
			...records === null ? [t("queue.coverage.unreadable")] : [],
			...!progress.lensInventory || !progress.areaInventory ? [t("queue.coverage.inventoryUnreadable")] : [],
			...progress.issuesAt === "" ? [t("queue.coverage.issuesUnreadable")] : []
		],
		areaHeading: t("queue.coverage.areas"),
		areaNote: t("queue.coverage.areaNote"),
		areas: listed.map((a) => ({
			name: a.name,
			open: count(a.open),
			share: a.open === null || most === 0 ? null : a.open / most,
			hasOpen: a.open === null ? null : a.open > 0,
			href: issues("area:" + a.name)
		})),
		clear: {
			label: t("queue.coverage.clear"),
			names: progress.areas.filter((a) => a.open === 0).map((a) => ({
				name: a.name,
				href: issues("area:" + a.name)
			}))
		},
		lensHeading: t("queue.coverage.lenses"),
		lensNote: t("queue.coverage.lensNote"),
		columns: {
			last: t("queue.coverage.col.last"),
			runs: t("queue.coverage.col.runs"),
			open: t("queue.coverage.col.open")
		},
		lenses: [...progress.lenses].sort((a, b) => ended(b) - ended(a) || a.name.localeCompare(b.name)).map((l) => {
			const last = l.last === null ? null : roundRow(l.last, t, now);
			return {
				name: l.name,
				href: issues("lens:" + l.name),
				when: last?.facts.when ?? null,
				runs: count(l.rounds),
				runsShare: l.rounds === null || maxRuns === 0 ? null : l.rounds / maxRuns,
				open: count(l.open),
				hasOpen: l.open === null ? null : l.open > 0,
				last: last === null ? null : {
					round: l.last.round,
					state: last.state,
					filed: last.facts.filed ?? null,
					model: last.facts.model?.text ?? ""
				},
				none: l.rounds === null ? unknown : t("queue.coverage.notRecorded")
			};
		}),
		footnote: [...records === null ? [] : [
			t("queue.coverage.records", { n: records }),
			...progress.rejected > 0 ? [t("queue.coverage.rejected", { n: progress.rejected })] : [],
			...progress.firstAt === "" ? [] : [t("queue.coverage.since", { date: stamp(localStampMs(progress.firstAt), progress.firstAt) })]
		], ...progress.issuesAt === "" ? [] : [t("queue.coverage.issuesAt", { date: stamp(Date.parse(progress.issuesAt), progress.issuesAt) })]].join(" · "),
		empty: t("queue.coverage.inventoryUnreadable")
	};
}
/**
* The outcome strip. The list below is a chronological list; this is the same data as one thin
* shape: a segment per round, newest first like the list, colour is the round's verdict (the same
* role its chip uses). Duration is not a second height scale: one 44-minute round flattened the
* 2–10 minute rounds into a line, so the duration stays in the segment's title and the list, and
* the strip keeps the one thing a reader scans for — the run of failures.
*/
function patrolRhythm(rounds, t, now) {
	if (rounds.length < 2) return null;
	const bars = rounds.map((round) => {
		const view = roundRow(round, t, now);
		const role = view.state?.role ?? "unknown";
		const title = [
			round.round,
			round.axis,
			view.state?.text,
			view.facts.took?.text
		].filter((part) => part !== void 0 && part !== "").join(" · ");
		return {
			key: view.key,
			round: round.round,
			role,
			title
		};
	});
	const order = [
		"fail",
		"partial",
		"done",
		"off",
		"unknown"
	];
	const label = {
		fail: "queue.rhythm.failed",
		partial: "queue.rhythm.partial",
		done: "queue.rhythm.done",
		off: "queue.rhythm.yielded",
		unknown: "queue.rhythm.unknown"
	};
	const counts = /* @__PURE__ */ new Map();
	for (const bar of bars) counts.set(bar.role, (counts.get(bar.role) ?? 0) + 1);
	return {
		bars,
		summary: order.filter((role) => (counts.get(role) ?? 0) > 0).map((role) => ({
			role,
			text: t(label[role] ?? "queue.rhythm.unknown", { n: counts.get(role) ?? 0 })
		}))
	};
}
function patrolRuns(rounds, rows, t) {
	const out = [];
	let i = 0;
	while (i < rounds.length) {
		const r0 = rounds[i];
		const v0 = rows[i];
		if (!(v0.state !== null && v0.facts.filed == null)) {
			out.push({
				kind: "round",
				row: v0
			});
			i += 1;
			continue;
		}
		const sig = (round, view) => [
			view.state?.role ?? "",
			view.state?.text ?? "",
			round.axis
		].join("\0");
		const key = sig(r0, v0);
		let j = i + 1;
		while (j < rounds.length) {
			const rj = rounds[j];
			const vj = rows[j];
			if (vj.state === null || vj.facts.filed != null || sig(rj, vj) !== key) break;
			j += 1;
		}
		const count = j - i;
		if (count >= 3) {
			const slice = rounds.slice(i, j);
			const seconds = slice.map((r) => r.seconds).filter((s) => s !== null);
			const avgSec = seconds.length === slice.length && seconds.length > 0 ? seconds.reduce((sum, s) => sum + s, 0) / seconds.length : null;
			out.push({
				kind: "streak",
				state: v0.state,
				count,
				firstRound: r0.round,
				lastRound: rounds[j - 1].round,
				axis: r0.axis,
				model: v0.facts.model?.text ?? null,
				latestWhen: v0.facts.when?.text ?? "",
				oldestWhen: rows[j - 1].facts.when?.text ?? "",
				avgTook: avgSec === null ? null : durationOf(t, Math.round(avgSec) * 1e3)
			});
		} else for (let k = i; k < j; k += 1) out.push({
			kind: "round",
			row: rows[k]
		});
		i = j;
	}
	return out;
}
/**
* Patrol: a section head (the phase as its state chip, the live status as its
* caption), and one chronological history group. The raw supervisor journal
* is not a task conclusion; the head already projects its useful status.
*/
function patrolSection(result, t, now) {
	if (result === null || !result.available) return null;
	const patrol = result.patrol;
	const liveRound = result.active.find((task) => task.patrol) ?? null;
	const pool = _poolPosition(result);
	const rawRounds = patrol.rounds ?? [];
	const lastRound = rawRounds[0] ?? null;
	const roundRows = rawRounds.map((round) => roundRow(round, t, now));
	return {
		head: {
			kind: "head",
			key: "head-patrol",
			lead: { section: "patrol" },
			name: t("queue.patrolHeading"),
			state: {
				text: t("queue.patrolState." + patrol.phase),
				role: PATROL_ROLE[patrol.phase] ?? "unknown",
				title: patrolPhraseOf(result, t, now)
			},
			facts: {},
			caption: patrolCaption(result, t, now),
			attrs: { "data-tq-patrol": patrol.phase }
		},
		rounds: roundRows,
		runs: patrolRuns(rawRounds, roundRows, t),
		rhythm: patrolRhythm(rawRounds, t, now),
		progress: progressView(patrol.progress, t, now),
		rotation: {
			active: liveRound === null ? null : {
				agent: liveRound.agent,
				model: liveRound.model || liveRound.modelRequested || "",
				task: liveRound.id
			},
			pool: result.opencodePool ?? [],
			poolCurrent: pool?.current ?? "",
			poolNext: pool?.next ?? "",
			last: lastRound === null || lastRound.model === void 0 || lastRound.model === "" ? null : {
				agent: lastRound.agent ?? "",
				model: lastRound.model,
				round: lastRound.round
			}
		}
	};
}
/** The ops entry's footer: its version and runner api, or why it is missing / skewed. */
function opsFooter(result, t) {
	if (result === null || !result.available || result.ops === void 0) return null;
	const skew = opsProblem(result, t);
	const ops = result.ops;
	return {
		text: skew !== "" ? skew : t("queue.ops.footer", {
			v: ops.version,
			runner: ops.runnerApi
		}),
		bad: skew !== "",
		version: ops.available ? ops.version : "missing"
	};
}
/**
* Why a half of the cell is not (fully) there: a failed or stale queue read, a
* host without the dispatcher, a failed balance read. `error` is a transport
* failure (the fetch never answered); an in-band failure arrives in the result.
*/
function panelNotices(input, t) {
	const { queue, queueError, balances, balanceError, rowCount } = input;
	const queueProblem = queueError ?? (queue !== null && (queue.status === "stale" || queue.status === "failed") ? queue.message : null);
	const out = [];
	if (queueProblem !== null && queueProblem !== "") {
		const cold = queue === null || queue.status === "failed";
		const asOf = queue?.asOf ? Date.parse(queue.asOf) : NaN;
		const text = !cold && Number.isFinite(asOf) ? t("panel.staleAt", {
			message: queueProblem,
			time: resetStampOf(t, {
				resetAt: "",
				resetAtMs: asOf
			}, Date.now())
		}) : t(cold ? "queue.readFailed" : "queue.staleWith", { message: queueProblem });
		out.push({
			key: "qerr",
			bad: true,
			text
		});
	}
	if (queueProblem === null && queue === null) out.push({
		key: "qloading",
		bad: false,
		text: t("panel.queueLoading")
	});
	if (queueProblem === null && queue !== null && !queue.available) out.push({
		key: "qunavailable",
		bad: false,
		text: t("panel.queueUnavailable")
	});
	if (balanceError !== null) out.push({
		key: "berr",
		bad: true,
		text: rowCount === 0 ? t("balance.readFailed", { message: balanceError }) : t("balance.staleWith", { message: balanceError })
	});
	return out;
}
function panelDigest(groups, queue, patrol, footer, t) {
	const parts = [];
	let hasAlert = false;
	if (queue !== null && queue.available) parts.push(queue.active.length > 0 ? _queueState(t, queue.active).text : t("panel.digest.idle"));
	const alerts = [];
	const staleNames = [];
	for (const group of groups) {
		const row = group.row;
		if (row === void 0) continue;
		if (row.result.status === "stale") {
			staleNames.push(group.source.label);
			continue;
		}
		if (group.detail?.kind === "windows") {
			for (const w of group.detail.windows) if (w.state === "low" && w.percent !== null) alerts.push(`${group.source.label} ${w.label} ${Math.round(w.percent)}%`);
		} else if (row.view.tone === "low") alerts.push(`${group.source.label} ${row.view.value}`);
	}
	if (alerts.length > 0) {
		hasAlert = true;
		parts.push("⚠ " + alerts.join(" / "));
	}
	if (staleNames.length > 0) parts.push("☾" + t("balance.staleShort") + " " + staleNames.join("/"));
	if (patrol !== null) {
		if (patrol.head.state?.role === "fail") {
			hasAlert = true;
			parts.push("✕" + t("queue.patrol.stopped"));
		} else {
			let failStreak = 0;
			for (const round of patrol.rounds) if (round.state?.role === "fail") failStreak += 1;
			else break;
			if (failStreak >= 2) {
				hasAlert = true;
				parts.push("✕" + t("panel.digest.patrolFailStreak", { n: failStreak }));
			}
		}
	}
	if (footer?.bad) {
		hasAlert = true;
		parts.push("⚠ " + t("panel.digest.opsProblem"));
	}
	if (!hasAlert && staleNames.length === 0 && groups.length > 0) parts.push(t("panel.digest.allClear"));
	return {
		parts,
		text: parts.join(" · "),
		hasAlert
	};
}
function activeSection(groups, t) {
	const items = [];
	for (const group of groups) for (const entry of group.tasks) items.push({
		agentLabel: group.source.label,
		task: entry.task,
		row: entry.row,
		running: _slotOf(entry.task) !== null && entry.task.waiting === "",
		started: entry.task.startedAtMs ?? entry.task.queuedAtMs ?? 0
	});
	if (items.length === 0) return null;
	items.sort((a, b) => Number(b.running) - Number(a.running) || a.started - b.started);
	return {
		head: {
			kind: "head",
			key: "head-active",
			name: t("panel.activeHeading"),
			state: null,
			facts: {}
		},
		rows: items.map(({ agentLabel, task, row }) => ({
			agentLabel,
			task,
			row
		}))
	};
}
function panelModel(input, t, now, open = () => {}) {
	const rows = balanceRows(input.balances, t, now);
	const byProvider = new Map(rows.map((row) => [row.provider, row]));
	const sources = _panelSources(input.balances?.providers ?? [], input.queue);
	const groups = sources.map((source) => panelGroup(source, input.queue, byProvider, t, now, open));
	const patrol = patrolSection(input.queue, t, now);
	const footer = opsFooter(input.queue, t);
	const stats = input.queue?.available === true ? statsView(input.stats, t) : null;
	return {
		title: t("panel.title"),
		digest: panelDigest(groups, input.queue, patrol, footer, t),
		notices: panelNotices({
			...input,
			rowCount: rows.length
		}, t),
		empty: sources.length === 0 && input.balanceError === null ? input.balances === null ? t("balance.reading") : t("panel.noSources") : null,
		active: activeSection(groups, t),
		groups,
		recent: recentSection(input.queue, t, now, open),
		patrol,
		stats: stats !== null && (stats.agents.length > 0 || stats.empty === "") ? stats : null,
		footer
	};
}
const MINUTE_MS = 6e4;
const HOUR_MS = 60 * MINUTE_MS;
const DAY_MS = 24 * HOUR_MS;
/** The signal's compact wait: 45m / 6h / 2d, floored at one minute. */
function waitShort(ms) {
	const safe = Number.isFinite(ms) && ms > 0 ? ms : 0;
	if (safe < HOUR_MS) return Math.max(1, Math.floor(safe / MINUTE_MS)) + "m";
	if (safe < DAY_MS) return Math.floor(safe / HOUR_MS) + "h";
	return Math.floor(safe / DAY_MS) + "d";
}
/** The focus view's precise wait: 45m / 2h 14m / 2d 3h. */
function waitLong(ms) {
	const safe = Number.isFinite(ms) && ms > 0 ? ms : 0;
	const minutes = Math.floor(safe / MINUTE_MS);
	if (safe < HOUR_MS) return Math.max(1, minutes) + "m";
	if (safe < DAY_MS) {
		const hours = Math.floor(safe / HOUR_MS);
		const rest = minutes - hours * 60;
		return rest === 0 ? hours + "h" : hours + "h " + rest + "m";
	}
	const days = Math.floor(safe / DAY_MS);
	const hours = Math.floor((safe - days * DAY_MS) / HOUR_MS);
	return hours === 0 ? days + "d" : days + "d " + hours + "h";
}
/**
* The accessible wait: 45 分钟 / 6 小时 / 2 天 3 小时, through the copy table
* so the English surface never borrows the Chinese units.
*/
function waitSpoken(ms, t) {
	const safe = Number.isFinite(ms) && ms > 0 ? ms : 0;
	const minutes = Math.floor(safe / MINUTE_MS);
	if (safe < HOUR_MS) {
		const n = Math.max(1, minutes);
		return t(n === 1 ? "time.minuteOne" : "time.minuteMany", { n: String(n) });
	}
	if (safe < DAY_MS) {
		const hours = Math.floor(safe / HOUR_MS);
		const rest = minutes - hours * 60;
		if (rest === 0) return t(hours === 1 ? "time.hourOne" : "time.hourMany", { n: String(hours) });
		return t("time.hoursMinutes", {
			h: String(hours),
			m: String(rest)
		});
	}
	const days = Math.floor(safe / DAY_MS);
	const hours = Math.floor((safe - days * DAY_MS) / HOUR_MS);
	if (hours === 0) return t(days === 1 ? "time.dayOne" : "time.dayMany", { n: String(days) });
	return t("time.daysHours", {
		d: String(days),
		h: String(hours)
	});
}
/** Stuck is the red state: the runner's blocked stage or an abnormal end. */
function isStuckTask(task) {
	return (task.stage ?? "") === "person/blocked" || [
		"blocked",
		"failed",
		"timeout",
		"quota"
	].includes(task.state);
}
/** How long a pending task has waited: since it ended, else since its last write. */
function waitedOf(task, now) {
	const since = task.finishedAtMs ?? task.updatedAtMs ?? now;
	return Math.max(0, now - since);
}
function workbenchCounts(tasks, now) {
	let stuck = 0;
	let pending = 0;
	let oldestMs = 0;
	let oldestPendingMs = 0;
	for (const task of tasks) {
		const waited = waitedOf(task, now);
		if (waited > oldestMs) oldestMs = waited;
		if (isStuckTask(task)) stuck += 1;
		else {
			pending += 1;
			if (waited > oldestPendingMs) oldestPendingMs = waited;
		}
	}
	return {
		total: tasks.length,
		stuck,
		pending,
		oldestMs,
		oldestPendingMs
	};
}
/**
* The panellist badge and host-row label from one list. The badge is the
* permanent count; the footer signal row was removed (2026-11-07).
*/
function signalView(tasks, t, now) {
	const counts = workbenchCounts(tasks, now);
	return {
		...counts,
		aria: t("signal.rowLabel", {
			n: String(counts.total),
			time: waitSpoken(counts.oldestMs, t)
		}),
		red: false,
		tone: "neutral",
		badge: counts.total > 99 ? "99+" : String(counts.total)
	};
}
/** Queue sections keep the host's oldest-first order inside each group. */
function splitPending(tasks) {
	return {
		stuck: tasks.filter(isStuckTask),
		review: tasks.filter((task) => !isStuckTask(task))
	};
}
/** A row's second line: the first sentence of NEEDS, one line, bounded. */
function firstSentence(text, max = 120) {
	const flat = text.replace(/`([^`]*)`/g, "$1").replace(/\*\*([^*]+)\*\*/g, "$1").replace(/\s+/g, " ").trim();
	if (flat === "") return "";
	const match = /[。！？!?]|\.(?=\s|$)/.exec(flat);
	const sentence = match === null ? flat : flat.slice(0, match.index + (match[0] === "." ? 0 : 1));
	return sentence.length <= max ? sentence : sentence.slice(0, max).trimEnd() + "…";
}
/** A task's display title: the meta name, else its id. */
function taskTitle(task) {
	return task.name.trim() === "" ? task.id : task.name;
}
// src/client.ts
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
const { createElement, useEffect, useId, useRef, useState } = React;
const h = createElement;
/** Class tokens declared in styles.module.css, mapped to their hashed names. */
function cx(...tokens) {
	const out = [];
	for (const token of tokens) {
		if (token === "" || token === false || token === null || token === void 0) continue;
		out.push(styles_module_css_default[token] ?? token);
	}
	return out.join(" ");
}
/**
* The T+1 verdict in the active locale. `verdictKind` is the stable code; a
* host that predates it sends only the rendered text, which is passed through
* rather than dropped — the same fallback rule as the balance windows.
*/
function verdictOf(t, t1) {
	const kind = t1.verdictKind;
	if (kind == null) return t1.verdict;
	return t("t1." + kind);
}
/** Newest date groups rendered expanded; older days arrive in batches. */
const DEFAULT_VISIBLE_DATES = 3;
const BATCH_GROUPS = 5;
/**
* Store factory — called once inside `apply`. Never a module-level handle:
* the module cache would make it a singleton shared across plugin reloads.
*/
function createDecisionMindStore() {
	return defineStore({
		init: () => ({
			filter: "all",
			open: null,
			visibleDateCount: DEFAULT_VISIBLE_DATES,
			foldedDates: [],
			scrollTop: 0
		}),
		actions: {
			setFilter: (draft, value) => {
				draft.filter = value;
			},
			toggleOpen: (draft, key) => {
				draft.open = draft.open === key ? null : key;
			},
			showMoreDates: (draft, count) => {
				draft.visibleDateCount = draft.visibleDateCount + count;
			},
			resetDates: (draft) => {
				draft.visibleDateCount = DEFAULT_VISIBLE_DATES;
			},
			toggleDate: (draft, date) => {
				draft.foldedDates = draft.foldedDates.indexOf(date) >= 0 ? draft.foldedDates.filter((d) => d !== date) : draft.foldedDates.concat([date]);
			},
			setScrollTop: (draft, value) => {
				draft.scrollTop = value;
			}
		}
	});
}
/** Action code → dictionary key. The words live in the dictionary, not here. */
const ACT = {
	buy: "action.buy",
	add: "action.add",
	trim: "action.trim",
	sell: "action.sell",
	cut: "action.cut",
	hold: "action.hold",
	hold_and_watch: "action.hold",
	trim_on_rebound: "action.trim_on_rebound",
	t_only: "action.t_only",
	add_only_on_trigger: "action.add_only_on_trigger",
	reject: "action.reject",
	watch: "action.watch",
	abstain: "action.abstain"
};
const DRV = {
	technical: "driver.technical",
	fundamental: "driver.fundamental",
	sentiment: "driver.sentiment",
	mixed: "driver.mixed",
	risk_rule: "driver.risk_rule",
	catalyst: "driver.catalyst",
	influencer: "driver.influencer",
	macro: "driver.macro",
	peer: "driver.peer"
};
/**
* The ledger's `execution.status`, in words.
*
* This grades the PLAN — "was this plan followed" — and it is not a statement
* about the fill on the row, which happened either way. Rendering 「未执行」 as
* that row's 执行 verdict read as a flat contradiction on a completed buy, and
* on live data 8 rows said 已遵守 while the plan's action still differed from
* the fill's. So it renders as 账本自评 and never as the fill's own status; the
* plan-vs-fill relation is `decision.alignment` below.
*/
const EXE = {
	followed: "exe.followed",
	not_followed: "exe.not_followed",
	unknown: "exe.unknown"
};
/** The plan-vs-fill relation, stated instead of left to be inferred. */
const ALIGN = {
	same: ["align.same", "follow"],
	opposite: ["align.opposite", "skip"],
	other: ["align.other", ""]
};
const EMO = {
	fomo: "emo.fomo",
	revenge: "emo.revenge",
	averaging_down: "emo.averaging_down",
	fear: "emo.fear",
	euphoria: "emo.euphoria",
	calm: "emo.calm",
	mixed: "emo.mixed"
};
const FILTER_LABEL = {
	all: "filter.all",
	miss: "filter.miss",
	sold: "filter.sold",
	dec: "filter.dec"
};
/**
* React escapes string children itself; the old extra `<` → `&lt;` pass here
* double-escaped (the literal text "&lt;" once React escaped the ampersand).
* String coercion is all a text slot needs.
*/
function esc(value) {
	return String(value === null || value === void 0 ? "" : value);
}
/**
* The T+1 tone is decided host-side (`t1ToneOf` in ledger.ts) and shipped on
* the trace as `t1.tone`. These two helpers only map that single reading onto
* the two CSS vocabularies used here — the trace node's win/loss and the
* chip's up/down. They deliberately take no thresholds: three independent
* dead zones used to colour the same fill grey-"持平" in the chip and red in
* the node, and to paint a buy at exactly 0% green while the text read 跌.
*/
function t1NodeClass(tone) {
	return tone === "win" || tone === "loss" ? tone : "";
}
function t1ChipClass(tone) {
	if (tone === "win") return "up";
	if (tone === "loss") return "down";
	return "flat";
}
/** Dashboard-parity money formatter (test seam). */
function _fmtMoney(value, currency = "") {
	if (value === null || !isFinite(value)) return "—";
	const symbol = currency === "USD" ? "$" : currency === "HKD" ? "HK$" : "";
	const formatted = Math.abs(value) >= 1e3 ? Math.abs(value).toLocaleString("en-US", { maximumFractionDigits: 0 }) : Math.abs(value).toLocaleString("en-US", { maximumFractionDigits: 2 });
	return (value < 0 ? "−" : "") + symbol + formatted;
}
/** A fill price as written, or '—' when the ledger carried none (#1590). */
function fmtPrice(value, sym = "") {
	if (value === null || !isFinite(value)) return "—";
	return sym + value;
}
/** Dashboard-parity percentage formatter (test seam). */
function _fmtPct(value, digits = 2) {
	if (value === null || !isFinite(value)) return "—";
	return (value >= 0 ? "+" : "−") + Math.abs(value).toFixed(digits) + "%";
}
/** Display projection of one trace (test seam). */
function _displayEntry(trace) {
	return {
		ticker: trace.ticker || "?",
		market: trace.market || "US",
		currency: trace.currency || "USD",
		date: trace.date ?? null,
		action: trace.action || "?",
		shares: trace.shares || 0,
		price: trace.price ?? null,
		realizedPnl: trace.realizedPnl ?? null,
		note: trace.note ?? null,
		t1: trace.t1 ?? null,
		holdPnl: trace.holdPnl ?? null,
		positionOpen: trace.positionOpen ?? null,
		decision: trace.decision ?? null,
		side: trace.side === "reduce" || trace.side === "add" ? trace.side : null,
		reconstructed: trace.reconstructed === true
	};
}
function Chip(props) {
	return h("span", { className: cx("tag") }, props.children);
}
function positionStatus(trace, t) {
	if (trace.positionOpen === false) return t("trace.closedPosition");
	if (trace.positionOpen === true) return t("trace.openPosition");
	return "—";
}
function TraceDetail(props) {
	const t = props.t;
	const trace = props.trace;
	const decision = trace.decision;
	const sym = trace.currency === "HKD" ? "HK$" : "$";
	/** Action code → the word, falling back to the raw code the host sent. */
	const act = (code) => code === null ? "" : ACT[code] === void 0 ? code : t(ACT[code]);
	const fillText = act(trace.action) + " " + trace.shares + t("trace.sharesAt") + fmtPrice(trace.price, sym);
	if (decision === null) {
		const t1miss = trace.t1 === null ? null : h("div", { className: cx("tnode", t1NodeClass(trace.t1.tone)) }, h("div", { className: cx("tw") }, trace.t1.date), h("div", { className: cx("n") }, t("trace.t1Close")), h("div", { className: cx("v") }, _fmtPct(trace.t1.delta, 1) + " · " + verdictOf(t, trace.t1)));
		return h("div", { className: cx("dbody") }, h("div", { className: cx("trhead") }, t(props.ledgerReadable ? "trace.titleNoPlan" : "trace.titleLedgerUnavailable")), h("div", { className: cx("trace") }, h("div", { className: cx("tnode", "dec") }, h("div", { className: cx("n") }, t("trace.planThen")), h("div", {
			className: cx("v"),
			style: { color: "var(--cap)" }
		}, t(props.ledgerReadable ? "trace.noPlanRecord" : "trace.ledgerUnavailable"))), h("div", { className: cx("tnode", "follow") }, h("div", { className: cx("tw") }, trace.date ?? ""), h("div", { className: cx("n") }, t(trace.reconstructed ? "trace.reconstructedFill" : "trace.realFill")), h("div", { className: cx("v") }, fillText)), t1miss), trace.note === null ? null : h("div", { className: cx("tnote") }, esc(trace.note)), trace.reconstructed || !props.ledgerReadable ? null : h("div", { className: cx("tmiss") }, t("trace.unpaired")));
	}
	const [alignKey, alignTone] = ALIGN[decision.alignment ?? ""] ?? ["", ""];
	const alignLabel = alignKey === "" ? "" : t(alignKey);
	const planned = act(decision.action) + (decision.sizeShares === null ? "" : " " + decision.sizeShares + t("trace.shares")) + (decision.plannedPrice === null ? "" : " @ " + decision.plannedPrice) + (decision.confidence === null ? "" : t("trace.confidence") + Math.round(decision.confidence * 100) + "%") + (decision.drivenBy === null ? "" : " · " + (DRV[decision.drivenBy] === void 0 ? decision.drivenBy : t(DRV[decision.drivenBy])));
	const why = decision.rationale ?? decision.bull ?? "";
	const emotion = decision.emotion !== null && decision.emotion !== "calm" ? EMO[decision.emotion] === void 0 ? decision.emotion : t(EMO[decision.emotion]) : null;
	const chips = [];
	if (decision.condition !== null) chips.push(h("span", {
		className: cx("pc"),
		key: "c"
	}, t("trace.trigger") + decision.condition));
	if (decision.execution !== null) chips.push(h("span", {
		className: cx("pc"),
		key: "e"
	}, t("trace.selfGrade") + (EXE[decision.execution] === void 0 ? decision.execution : t(EXE[decision.execution]))));
	const t1node = trace.t1 === null ? null : h("div", { className: cx("tnode", t1NodeClass(trace.t1.tone)) }, h("div", { className: cx("tw") }, trace.t1.date), h("div", { className: cx("n") }, t("trace.t1Close")), h("div", { className: cx("v") }, _fmtPct(trace.t1.delta, 1) + " · " + verdictOf(t, trace.t1)));
	let pnlText;
	let pnlTone;
	let pnlLabel;
	if (trace.realizedPnl !== null) {
		pnlText = _fmtMoney(trace.realizedPnl, trace.currency);
		pnlTone = trace.realizedPnl >= 0 ? "win" : "loss";
		pnlLabel = t("trace.realized");
	} else if (trace.holdPnl !== null) {
		pnlText = _fmtPct(trace.holdPnl, 1);
		pnlTone = trace.holdPnl >= 0 ? "win" : "loss";
		pnlLabel = t("trace.floating", { ticker: trace.ticker });
	} else {
		pnlText = positionStatus(trace, t);
		pnlTone = "";
		pnlLabel = t("trace.pnl");
	}
	return h("div", { className: cx("dbody") }, h("div", { className: cx("trhead") }, t("trace.titleWithPlan", { date: decision.planDate ?? "" })), h("div", { className: cx("trace") }, h("div", { className: cx("tnode", "dec") }, h("div", { className: cx("tw") }, decision.planDate ?? ""), h("div", { className: cx("n") }, t("trace.planThen")), h("div", { className: cx("v") }, planned)), h("div", { className: cx("tnode", alignTone) }, h("div", { className: cx("tw") }, trace.date ?? ""), h("div", { className: cx("n") }, t(trace.reconstructed ? "trace.reconstructedFill" : "trace.realFill")), h("div", { className: cx("v", "fill-v") }, fillText, alignLabel === "" ? null : h("span", { className: cx("pc", alignTone) }, alignLabel))), t1node, h("div", { className: cx("tnode", pnlTone) }, h("div", { className: cx("n") }, pnlLabel), h("div", { className: cx("v") }, pnlText))), chips.length === 0 ? null : h("div", { className: cx("pchips") }, chips), why === "" ? null : h("div", { className: cx("tnote", "why") }, h("span", { className: cx("k") }, t("trace.why")), esc(why)), emotion === null ? null : h("div", { className: cx("tnote", "emo") }, h("span", { className: cx("k") }, t("trace.emotion")), "⚡ " + emotion), trace.note === null ? null : h("div", { className: cx("tnote") }, h("span", { className: cx("k") }, t("trace.note")), esc(trace.note)));
}
function TraceCell(props) {
	const t = props.t;
	const trace = props.trace;
	let pnl;
	if (trace.realizedPnl !== null) pnl = h("span", { className: cx("pnl", trace.realizedPnl >= 0 ? "up" : "down") }, _fmtMoney(trace.realizedPnl, trace.currency));
	else if (trace.holdPnl !== null) pnl = h("span", { className: cx("pnl", trace.holdPnl >= 0 ? "up" : "down") }, h("span", { className: cx("pnlk") }, t("trace.holding")), _fmtPct(trace.holdPnl, 1));
	else pnl = h("span", { className: cx("pnl", "na") }, positionStatus(trace, t));
	let t1tag;
	if (trace.t1 !== null) {
		const tone = t1ChipClass(trace.t1.tone);
		const label = "T+1 " + _fmtPct(trace.t1.delta, 1) + " " + verdictOf(t, trace.t1);
		t1tag = h("span", {
			className: cx("t1", tone),
			"data-tone": tone
		}, label);
	} else t1tag = h("span", {
		className: cx("t1", "flat"),
		"data-tone": "flat"
	}, t(trace.reconstructed ? "trace.t1Reconstructed" : "trace.t1Pending"));
	let alignTag = null;
	if (trace.decision?.alignment === "opposite") alignTag = h("span", {
		className: cx("al", "opp"),
		"data-align": "opposite"
	}, t("trace.opposite"));
	return h("div", {
		className: cx("cell", trace.decision !== null && "hasdec", props.open && "open"),
		"data-cell": "trace",
		role: "button",
		tabIndex: 0,
		"aria-expanded": props.open,
		onClick: props.onToggle,
		onKeyDown: props.onKeyDown
	}, h("div", { className: cx("main") }, h("span", { className: cx("dotm") }), h("span", { className: cx("tk") }, trace.ticker, h("span", { className: cx("mkt", trace.market === "HK" && "hk") }, trace.market === "HK" ? t("trace.market.hk") : t("trace.market.us"))), h(Chip, null, ACT[trace.action] === void 0 ? trace.action : t(ACT[trace.action])), h("span", { className: cx("qty") }, trace.shares + " @" + fmtPrice(trace.price)), h("span", { className: cx("sp") }), pnl), h("div", { className: cx("sub") }, t1tag, alignTag, h("span", { className: cx("date") }, (trace.date ?? "").slice(5)), h("span", { className: cx("chev") }, "▾")), h("div", { className: cx("detail") }, h("div", { className: cx("dinner") }, props.open ? h(TraceDetail, {
		trace,
		t,
		ledgerReadable: props.ledgerReadable
	}) : null)));
}
/** Stable row identities are derived before filtering, so switching filters
* cannot remount the same trade and discard its expanded state (#1603). */
function _traceKeys(traces) {
	const occurrences = /* @__PURE__ */ new Map();
	const keys = /* @__PURE__ */ new Map();
	for (const trace of traces) {
		const base = trace.ticker + trace.date + trace.shares + ":" + trace.action;
		const occurrence = occurrences.get(base) ?? 0;
		occurrences.set(base, occurrence + 1);
		keys.set(trace, base + ":" + occurrence);
	}
	return keys;
}
/** Skeleton row for the cold-start loading state (no cache yet). */
function SkeletonRow() {
	return h("div", { className: cx("skel") }, h("div", { className: cx("skel-dot") }), h("div", { className: cx("skel-bar", "w40") }), h("div", { className: cx("skel-bar", "w20") }));
}
function messageOf(error) {
	return error instanceof Error ? error.message : String(error);
}
/** The host answered without a readable portfolio. */
var LedgerUnreadable = class extends Error {};
function todayIso() {
	const now = /* @__PURE__ */ new Date();
	return now.getFullYear() + "-" + String(now.getMonth() + 1).padStart(2, "0") + "-" + String(now.getDate()).padStart(2, "0");
}
function parseIsoDay(iso) {
	const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
	if (!m) return null;
	const year = Number(m[1]), month = Number(m[2]), day = Number(m[3]);
	const utcMs = Date.UTC(year, month - 1, day);
	const dt = new Date(utcMs);
	if (dt.getUTCFullYear() !== year || dt.getUTCMonth() !== month - 1 || dt.getUTCDate() !== day) return null;
	return {
		year,
		month,
		day,
		utcMs
	};
}
function relativeDay(iso, today, t) {
	const parsed = parseIsoDay(iso);
	if (parsed === null) return t("trace.dateUnknown");
	if (iso === today) return t("time.today");
	const todayParsed = parseIsoDay(today);
	if (todayParsed !== null) {
		const days = Math.round((todayParsed.utcMs - parsed.utcMs) / 864e5);
		if (days === 1) return t("time.yesterday");
		if (days >= 2 && days <= 7) return t("time.daysAgo", { days });
	}
	return t("time.date", {
		month: parsed.month,
		day: parsed.day
	});
}
/** Store factory — called inside `apply`, never a module-level handle. */
function createBalanceStore() {
	return defineStore({
		init: () => ({ selected: null }),
		actions: { select: (draft, provider) => {
			draft.selected = provider;
		} }
	});
}
/**
* The session-header chip (#871's final home): account status is app chrome,
* not decision data and not its own tab. The pill headlines ONE provider —
* the pinned one (registration store) or the first configured row — and the
* panel lists every provider; clicking a row pins it as the headline, which
* reads as "the balance of whichever service I'm actually burning". Same
* contracts: [data-balance-state], [data-pb-provider], [data-pb-role],
* [data-refresh], no emoji.
*/
/**
* The per-provider detail under its headline: quota providers get one line
* per window — label / remaining / reset right-aligned — so the 5h and week
* resets scan as a column instead of drowning in a sentence. Money rows keep
* their granted/topped-up split. A note does NOT suppress this detail when
* readable windows exist (kcn 反馈 #908: 变色只改颜色,绝不动信息量)——
* the watermark/stale caption rides along; only data-less abnormal rows
* (unconfigured / fetch-failed) speak through the note alone.
*/
function renderRowDetail(row, t, now) {
	return renderAllowance(allowanceDetail(row, t, now), t);
}
/** panel.ts's AllowanceDetail as the window lines (label · used · reset over a hairline bar) or the money split. */
function renderAllowance(detail, t) {
	if (detail === null) return null;
	if (detail.kind === "text") return h("div", { className: cx("bp-sub") }, detail.text);
	return h("div", { className: cx("bp-wins") }, detail.windows.map((w) => h("div", {
		className: cx("bp-win"),
		key: w.label
	}, h("div", { className: cx("bp-win-line") }, h("span", { className: cx("bp-win-label") }, w.label), h("span", { className: cx("bp-win-pct") }, w.percent === null ? "—" : t("balance.usedValue", { percent: Math.round(w.percent) + "%" })), h("span", { className: cx("bp-win-reset") }, w.reset === "" ? "" : "↻ " + w.reset)), h("div", { className: cx("bp-win-bar") }, w.fill === null ? null : h("div", {
		className: cx("bp-win-fill"),
		style: { width: w.fill + "%" },
		"data-balance-state": w.state
	})))));
}
/** How often the rail's badge is checked while no reading is on screen (see `useProviderBalances`). */
const BALANCE_BADGE_MS = 9e5;
/** The poll interval for a surface: the host's cadence while its numbers are read, the badge's otherwise. */
function _balanceCadence(reading, refreshMs) {
	const host = Math.max(6e4, refreshMs ?? 6e4);
	return reading ? host : Math.max(BALANCE_BADGE_MS, host);
}
/**
* The balance channel every surface shares: cached-first state, the mount
* fetch, the refreshMs poll, the #870 refresh flash and the pinned headline.
* Lifted out of the header chip verbatim so the sidebar button and the
* global panel keep exactly its behaviour. `pollKey` re-arms the fetch the
* way the chip's `sessionId` dependency did; root-scoped surfaces pass a
* constant. A registration that supplies `subscribeBalances` also hears
* answers fetched by its sibling surface (the panel's manual refresh updates
* the foot button at once).
*
* `reading` is whether a number is on screen for someone to read. A surface
* that prints the readings (the folded lines, the open panel, the header chip)
* keeps them current at the host's cadence. The 56px rail prints none — one
* glyph and a threshold badge — so it only keeps the badge honest, at
* `BALANCE_BADGE_MS`: on a phone the rail is on screen for as long as the page
* is, and polling it every minute read all four providers 480 times in eight
* hours nobody opened the panel (measured, 2026-10-11). Becoming read (the
* panel opens, the sidebar widens) reads at once, so what is looked at is the
* host's current answer rather than the badge's last one.
*/
function useBalanceData(props, pollKey, reading) {
	const mountedRef = useRef(true);
	const answeredAtRef = useRef(0);
	const wasReadingRef = useRef(reading);
	const [data, setData] = useState(() => ({
		result: props.cachedBalances(),
		loading: false,
		error: null
	}));
	const [flash, setFlash] = useState(null);
	const flashTimerRef = useRef(null);
	const runBalances = (force) => {
		props.fetchBalances(force).then((result) => {
			if (!mountedRef.current) return;
			answeredAtRef.current = Date.now();
			setData({
				result,
				loading: false,
				error: null
			});
			if (force) {
				setFlash(result.providers.some((p) => p.result.status === "fresh") ? "ok" : "same");
				if (flashTimerRef.current !== null) clearTimeout(flashTimerRef.current);
				flashTimerRef.current = setTimeout(() => {
					setFlash(null);
				}, 1200);
			}
		}, (err) => {
			if (!mountedRef.current) return;
			const error = (err instanceof Error ? err.message : String(err)) || props.t("balance.unknownError");
			setData((current) => ({
				...current,
				loading: false,
				error
			}));
		});
	};
	useEffect(() => {
		mountedRef.current = true;
		runBalances(false);
		const unsubscribe = props.subscribeBalances === void 0 ? null : props.subscribeBalances((result) => {
			if (!mountedRef.current) return;
			answeredAtRef.current = Date.now();
			setData((current) => ({
				...current,
				result,
				error: null
			}));
		});
		return () => {
			mountedRef.current = false;
			if (unsubscribe !== null) unsubscribe();
			if (flashTimerRef.current !== null) clearTimeout(flashTimerRef.current);
		};
	}, [pollKey]);
	useEffect(() => {
		const intervalMs = _balanceCadence(reading, data.result?.refreshMs);
		const visible = () => typeof document === "undefined" || document.visibilityState === "visible";
		if (reading && !wasReadingRef.current && Date.now() - answeredAtRef.current >= _balanceCadence(true, data.result?.refreshMs)) {
			setData((current) => ({
				...current,
				loading: true
			}));
			runBalances(false);
		}
		wasReadingRef.current = reading;
		let hiddenSince = 0;
		const timer = setInterval(() => {
			if (visible()) runBalances(false);
		}, intervalMs);
		const onVisibility = () => {
			if (!visible()) {
				hiddenSince = Date.now();
				return;
			}
			if (hiddenSince !== 0 && Date.now() - hiddenSince >= intervalMs) runBalances(false);
			hiddenSince = 0;
		};
		if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisibility);
		return () => {
			clearInterval(timer);
			if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisibility);
		};
	}, [
		data.result?.refreshMs,
		pollKey,
		reading
	]);
	const refresh = () => {
		setData((current) => ({
			...current,
			loading: true
		}));
		runBalances(true);
	};
	return {
		data,
		flash,
		refresh
	};
}
/** The read side every allowance surface shares: cached-first rows, poll, manual refresh. */
function useProviderReadings(props, pollKey, reading = true) {
	const core = useBalanceData(props, pollKey, reading);
	const rows = balanceRows(core.data.result, props.t, Date.now());
	return {
		...core,
		rows
	};
}
function useProviderBalances(props, pollKey, reading = true) {
	const core = useProviderReadings(props, pollKey, reading);
	const selected = props.useStore((state) => state.selected);
	const select = (provider) => {
		props.actions.select(provider);
	};
	const primary = core.rows.find((row) => row.provider === selected) ?? core.rows[0];
	const empty = core.rows.length === 0 && core.data.error !== null && !core.data.loading ? {
		tone: "stale",
		title: props.t("balance.readFailed", { message: core.data.error })
	} : {
		tone: "none",
		title: props.t(core.data.result === null ? "balance.loading" : "balance.noProviders")
	};
	return {
		...core,
		primary,
		select,
		empty
	};
}
/**
* The sidebar-foot glyph: a quota gauge drawn with the geometry and stroke of
* the host's own `IconGaugeOutline16` (ui-primitives, MIT; redrawn inline
* because client bundles may not import another plugin's modules), so it sits
* in the same icon language as Settings and the Cordis badge beside it.
* Status rides a small badge notched out of the bottom-right corner instead
* of the whole icon being a coloured disc: round = ok, rounded square = low,
* hollow ring = stale (the number is not trustworthy), no badge while there
* is nothing to judge. Each state remains legible without relying on hue.
* The notch is an SVG mask, not a painted ring, so it stays clean over the
* host's plain row and its hover wash.
*/
function renderFootStatusBadge(tone) {
	const attrs = {
		className: cx("bal-badge"),
		"data-balance-state": tone
	};
	if (tone === "low") return h("rect", {
		...attrs,
		x: 10.15,
		y: 10.15,
		width: 5.2,
		height: 5.2,
		rx: 1.1
	});
	if (tone === "ok" || tone === "stale") return h("circle", {
		...attrs,
		cx: 12.75,
		cy: 12.75,
		r: tone === "stale" ? 2.05 : 2.6
	});
	return null;
}
function renderBalanceGlyph(tone, size, instanceId) {
	const badge = tone === "ok" || tone === "low" || tone === "stale";
	const notch = "clawock-balance-notch-" + instanceId;
	return h("svg", {
		className: cx("bal-glyph"),
		width: size,
		height: size,
		viewBox: "0 0 16 16",
		fill: "none",
		"aria-hidden": "true"
	}, badge ? h("defs", null, h("mask", {
		id: notch,
		maskUnits: "userSpaceOnUse",
		x: 0,
		y: 0,
		width: 16,
		height: 16
	}, h("rect", {
		x: 0,
		y: 0,
		width: 16,
		height: 16,
		fill: "white"
	}), h("circle", {
		cx: 12.75,
		cy: 12.75,
		r: 3.9,
		fill: "black"
	}))) : null, h("g", { mask: badge ? "url(#" + notch + ")" : void 0 }, h("path", {
		d: "M3.49 13.26A6.375 6.375 0 1 1 12.51 13.26",
		stroke: "currentColor",
		strokeWidth: 1.25,
		strokeLinecap: "round"
	}), h("path", {
		d: "M8 8.75L11.4 5.35",
		stroke: "currentColor",
		strokeWidth: 1.25,
		strokeLinecap: "round"
	}), h("circle", {
		cx: 8,
		cy: 8.75,
		r: 1.55,
		fill: "currentColor"
	})), renderFootStatusBadge(tone));
}
/** The headline reading: dot (or the foot glyph) · value · reset · weekly sub-reading. */
function renderBalanceHeadline(primary, withLabel, glyph = false, emptyTone = "none", instanceId = "") {
	const lead = (tone) => glyph ? h("span", { className: cx("bal-lead") }, renderBalanceGlyph(tone, 16, instanceId)) : h("span", { className: cx("bchip-dot") });
	return primary === void 0 ? h("span", { className: cx("bchip-item") }, lead(emptyTone), "—") : h("span", {
		className: cx("bchip-item"),
		"data-pb-provider": primary.provider,
		"data-pb-role": "chip",
		"data-balance-state": primary.view.tone
	}, lead(primary.view.tone), withLabel ? h("span", { className: cx("bchip-name") }, primary.label) : null, h("span", {
		className: cx("bchip-v"),
		"data-balance-state": primary.view.tone,
		"data-used-level": primary.view.level === null ? void 0 : primary.view.level
	}, primary.view.value), primary.view.reset === null ? null : h("span", { className: cx("bchip-reset") }, "↻ " + primary.view.reset), primary.view.sub === null ? null : h("span", {
		className: cx("bchip-sub"),
		"aria-hidden": "true"
	}, primary.view.sub));
}
/** The panel body: title + refresh, then every provider row (click = pin). */
function renderBalancePanelBody(state, t) {
	const { data, rows, primary, select, flash, refresh } = state;
	return [
		h("div", {
			className: cx("bp-head"),
			key: "head"
		}, h("span", { className: cx("bp-title") }, t("balance.panelHeading")), h("button", {
			type: "button",
			className: cx("bal-rf", data.loading && "spin", flash === "ok" && "flash-ok", flash === "same" && "flash-same"),
			"data-refresh": "true",
			"aria-label": t("balance.refreshAll"),
			title: t("balance.refreshNow"),
			onClick: refresh
		}, flash === "ok" ? "✓" : "↻")),
		rows.length > 0 && data.error !== null && !data.loading ? h("div", {
			className: cx("bp-note", "warn"),
			key: "error",
			role: "status"
		}, t("balance.staleWith", { message: data.error })) : null,
		rows.length === 0 ? h("div", {
			className: cx("bp-empty"),
			key: "empty",
			role: "status"
		}, data.error !== null && !data.loading ? t("balance.readFailed", { message: data.error }) : t("balance.reading")) : h("div", { key: "rows" }, rows.map((row) => h("button", {
			type: "button",
			key: row.provider,
			className: cx("bp-row"),
			"data-pb-provider": row.provider,
			"data-pb-role": "panel",
			"aria-pressed": row.provider === (primary !== void 0 ? primary.provider : ""),
			onClick: () => {
				select(row.provider);
			}
		}, h("span", {
			className: cx("bp-dot"),
			"data-balance-state": row.view.tone
		}), h("span", { className: cx("bp-label") }, row.label, row.provider === (primary !== void 0 ? primary.provider : "") ? h("span", { className: cx("bp-pin") }) : null), h("span", {
			className: cx("bp-v", row.view.tone === "low" ? "bad" : ""),
			"data-balance-state": row.view.tone,
			"data-used-level": row.view.level === null ? void 0 : row.view.level
		}, row.view.value), [row.note !== null ? h("div", {
			className: cx("bp-note", row.view.tone === "stale" ? "warn" : "bad"),
			key: "note"
		}, row.note) : null, renderRowDetail(row, t, Date.now())])))
	];
}
function ProviderBalanceChip(props) {
	const t = props.t;
	const state = useProviderBalances(props, props.sessionId);
	const { rows, primary } = state;
	const [open, setOpen] = useState(false);
	const instanceId = useId();
	const rootRef = useRef(null);
	useEffect(() => {
		if (!open || typeof document === "undefined") return void 0;
		const onKey = (event) => {
			if (event.key === "Escape") setOpen(false);
		};
		const onDown = (event) => {
			const root = rootRef.current;
			if (root !== null && event.target instanceof Node && !root.contains(event.target)) setOpen(false);
		};
		document.addEventListener("keydown", onKey, true);
		document.addEventListener("mousedown", onDown);
		return () => {
			document.removeEventListener("keydown", onKey, true);
			document.removeEventListener("mousedown", onDown);
		};
	}, [open]);
	return h("span", {
		className: cx("pbc"),
		ref: rootRef
	}, h("button", {
		type: "button",
		className: cx("bchip"),
		"data-balance-state": primary !== void 0 ? primary.view.tone : state.empty.tone,
		"data-pb-provider": primary !== void 0 ? primary.provider : "",
		"aria-expanded": open,
		"aria-haspopup": "dialog",
		"aria-label": t("balance.panelTitle"),
		title: primary !== void 0 ? primary.label + " · " + primary.view.title + (rows.length > 1 ? t("balance.otherProviders") : "") : state.empty.title,
		onClick: () => {
			setOpen(!open);
		}
	}, renderBalanceHeadline(primary, false, false, state.empty.tone, instanceId)), h("div", panelAttrs(open, t("balance.panelTitle")), renderBalancePanelBody(state, t)));
}
/** The main panel key and the panellist id are the same id (the host contract). */
const WORKBENCH_PANEL = "clawock-workbench";
/**
* The shared popover attributes. The closed panel is hidden with opacity +
* `pointer-events:none` (so the open/close transition keeps working), and
* `inert` is what actually removes it from interaction: opacity alone leaves
* every row button and the refresh control in the tab order, so a keyboard
* user tabbing through the sidebar used to land on five invisible controls.
*
* `inert` is written as `''`, never `true`. The host ships React 18
* (@types/react ~18.3, react ^18.2), where `inert` is not yet a known boolean
* attribute: `inert={true}` is dropped without a warning in the production
* build, which is how the first version of this fix rendered an attribute-less
* panel and changed nothing. React 19 added the boolean form; the empty-string
* form works on both, and is the idiom already used for `data-active` below.
*/
function panelAttrs(open, label, extra) {
	return {
		className: cx("bp"),
		"data-open": open ? "true" : "false",
		role: open ? "dialog" : "none",
		"aria-label": label,
		inert: open ? void 0 : "",
		...extra
	};
}
/** The chip's stats window: last seven local days, today included (task_queue_ops.py summary). */
const STATS_DAYS = 7;
/** Cached-first read, the mount fetch and the poll, like useProviderBalances in miniature. */
function useTaskQueue(props) {
	const mountedRef = useRef(true);
	const [data, setData] = useState(() => {
		const result = props.cachedTaskQueue();
		return {
			result,
			loading: result === null,
			error: null
		};
	});
	const read = (force) => {
		props.fetchTaskQueue(force).then((result) => {
			if (mountedRef.current) setData({
				result,
				loading: false,
				error: null
			});
		}, (err) => {
			if (!mountedRef.current) return;
			const error = (err instanceof Error ? err.message : String(err)) || props.t("balance.unknownError");
			setData((current) => ({
				...current,
				loading: false,
				error
			}));
		});
	};
	useEffect(() => {
		mountedRef.current = true;
		read(false);
		return () => {
			mountedRef.current = false;
		};
	}, []);
	useEffect(() => {
		const visible = () => typeof document === "undefined" || document.visibilityState === "visible";
		const timer = setInterval(() => {
			if (visible()) read(false);
		}, Math.max(5e3, data.result?.refreshMs ?? 15e3));
		const onVisible = () => {
			if (visible()) read(false);
		};
		if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisible);
		return () => {
			clearInterval(timer);
			if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisible);
		};
	}, [data.result?.refreshMs]);
	const refresh = () => {
		setData((current) => ({
			...current,
			loading: true
		}));
		read(true);
	};
	return {
		data,
		refresh
	};
}
/**
* The executor layer: a 14px outline glyph in the host's icon stroke, one
* shape per CLI. All three are plugin-drawn pictograms, not vendor marks:
* Claude a spark, Codex a terminal prompt, OpenCode brackets. The Codex
* prompt identifies the coding CLI without pretending a generic hexagon is
* OpenAI artwork. Monochrome label ink keeps these separate from status.
*/
/** Provider and agent ids that name a real mark (the data lives in brand-marks.ts). */
const BRAND_OF = {
	claude: "claude",
	codex: "codex",
	opencode: "opencode",
	minimax: "minimax",
	mcode: "minimax",
	agy: "antigravity",
	antigravity: "antigravity",
	gemini: "antigravity"
};
/** One real brand mark, bound to the surrounding ink; no hand-drawn stand-in. */
function renderBrandMark(name, size, data) {
	const mark = BRAND_MARKS[name];
	return h("svg", {
		className: cx("tq-agent-glyph"),
		width: size,
		height: size,
		viewBox: mark.viewBox,
		"aria-hidden": "true",
		...data
	}, ...mark.paths.map((part, index) => h("path", {
		key: index,
		d: part.d,
		fill: "currentColor",
		...part.fillRule === void 0 ? {} : { fillRule: part.fillRule },
		...part.clipRule === void 0 ? {} : { clipRule: part.clipRule },
		...part.transform === void 0 ? {} : { transform: part.transform }
	})));
}
/** The agent's mark: dsh keeps the host's whale; named agents use their real logo. */
function renderAgentGlyph(agent, size = 14) {
	if (agent === "dsh") return renderWhale(size, { "data-tq-agent": agent });
	const mark = BRAND_OF[agent];
	if (mark !== void 0) return renderBrandMark(mark, size, { "data-tq-agent": agent });
	return h("svg", {
		className: cx("tq-agent-glyph"),
		width: size,
		height: size,
		viewBox: "0 0 14 14",
		"aria-hidden": "true",
		"data-tq-agent": agent
	}, h("circle", {
		stroke: "currentColor",
		strokeWidth: 1.25,
		fill: "none",
		cx: 7,
		cy: 7,
		r: 5
	}));
}
const RECEIPT_GLYPH = {
	sent: "M1.6 5.2L3.6 7.2L8.4 2.4",
	failed: "M2.2 2.2L7.8 7.8M7.8 2.2L2.2 7.8",
	unknown: "M3.3 3.4a1.7 1.7 0 1 1 2.3 1.6C5.1 5.2 5 5.5 5 6M5 8v.1",
	planned: "M2.2 5H7.8"
};
function renderNotifyIcons(task, t, live) {
	return renderReceipts(notifyChannels(task).map((ch) => ({
		ch,
		state: _notifyState(task, ch, live)
	})), t);
}
function renderReceipts(receipts, t) {
	if (receipts.length === 0) return null;
	const said = receipts.map(({ ch, state }) => t("queue.notify." + state, { ch: t("queue.ch." + ch) })).join(" · ");
	return h("span", {
		className: cx("tq-notify"),
		role: "img",
		"aria-label": said,
		title: said + " — " + t("queue.receiptLegend")
	}, receipts.map(({ ch, state }) => {
		return h("span", {
			key: ch,
			className: cx("tq-receipt"),
			"data-tq-notify": ch,
			"data-state": state
		}, h("svg", {
			className: cx("tq-notify-glyph"),
			width: 12,
			height: 12,
			viewBox: "0 0 12 12",
			"aria-hidden": "true"
		}, ch === "telegram" ? h("path", {
			d: "M1.5 5.6L10.5 2L8.9 10L6.1 7.9L4.8 9.3L4.7 7L8.4 3.9L3.9 6.5Z",
			fill: "currentColor"
		}) : ch === "weixin" ? h("path", {
			d: "M4.6 2C2.6 2 1 3.3 1 5c0 .9.5 1.7 1.2 2.3L1.9 8.6l1.5-.8c.4.1.8.2 1.2.2h.2A2.8 2.8 0 0 1 7.6 5.3c.5 0 .9.1 1.3.2C8.6 3.5 6.8 2 4.6 2ZM7.6 6.1c-1.5 0-2.7 1-2.7 2.2s1.2 2.2 2.7 2.2c.3 0 .6 0 .9-.1l1.2.6-.3-1c.6-.4 1-1 1-1.7 0-1.2-1.2-2.2-2.8-2.2Z",
			fill: "currentColor"
		}) : h("circle", {
			cx: 6,
			cy: 6,
			r: 3,
			fill: "currentColor"
		})), h("svg", {
			className: cx("tq-receipt-glyph"),
			width: 10,
			height: 10,
			viewBox: "0 0 10 10",
			"aria-hidden": "true"
		}, h("path", {
			d: RECEIPT_GLYPH[state],
			stroke: "currentColor",
			strokeWidth: 1.4,
			fill: "none",
			strokeLinecap: "round",
			strokeLinejoin: "round"
		})));
	}));
}
function renderRoleGlyph(role) {
	return h("svg", {
		className: cx("tq-role-glyph"),
		width: 10,
		height: 10,
		viewBox: "0 0 10 10",
		"aria-hidden": "true"
	}, STATE_ROLES[role].glyph.map((part, i) => part.paint === "fill" ? h("path", {
		key: i,
		d: part.d,
		fill: "currentColor"
	}) : h("path", {
		key: i,
		d: part.d,
		stroke: "currentColor",
		strokeWidth: 1.3,
		fill: "none",
		strokeLinecap: "round",
		strokeLinejoin: "round"
	})));
}
/** THE chip: a row's one state, in its role (bed + glyph + word). */
function renderChip(chip, opts = {}) {
	return h("span", {
		className: cx("tq-chip"),
		key: opts.key ?? opts.slot ?? chip.text,
		"data-role": chip.role,
		"data-bed": STATE_ROLES[chip.role].bed,
		"data-tq-chip": opts.slot,
		title: chip.title ?? chip.text
	}, renderRoleGlyph(chip.role), h("span", { className: cx("tq-chip-text") }, chip.text));
}
/** The one chevron the raw-log fold and the coverage link share. */
function foldChevron() {
	return renderWorkbenchChevron(12, "tq-fold-chev");
}
/**
* The chart's four roles, the same mapping as the stats card's completion bar: done is the
* business blue, a partial/preempted round is warn amber, a failed round is error red, and
* anything with no verdict is idle grey. The chip beside a row keeps its own role; the chart
* is a summary and uses the chart scale, exactly as the stats bar does.
*/
function chartRole(role) {
	return role === "done" ? "done" : role === "partial" ? "partial" : role === "fail" ? "fail" : "idle";
}
/**
* The raw supervisor log's fold inside a task's detail. It is the only fold left on the panel:
* a native <details> whose summary is a hairline capsule. The patrol history is one list and the
* coverage is a page; neither is a fold. Opening is immediate; the content fades in.
*/
function renderFold(kind, label, children) {
	return h("details", {
		className: cx("tq-fold", "tq-fold-pill"),
		key: "fold-" + kind,
		"data-tq-fold": kind
	}, h("summary", { className: cx("tq-fold-summary") }, h("span", { className: cx("tq-fold-label") }, label), foldChevron()), h("div", { className: cx("tq-fold-body") }, ...children));
}
/**
* Brand marks the host itself ships, drawn in the glyph ink: DeepSeek's whale
* is dsh's own logo (the same path its sidebar header draws), so the plugin
* carries no artwork the host does not already show.
*/
const DEEPSEEK_WHALE = "M22.9168 1.43018C22.6713 1.31018 22.5658 1.53918 22.4223 1.65519C22.3733 1.69269 22.3318 1.74169 22.2903 1.78669C21.9317 2.1697 21.5127 2.42121 20.9657 2.39121C20.1657 2.34621 19.4827 2.59771 18.8787 3.20973C18.7502 2.45521 18.3236 2.0047 17.6746 1.71569C17.3351 1.56568 16.9916 1.41518 16.7536 1.08867C16.5876 0.856163 16.5421 0.597155 16.4591 0.341647C16.4061 0.187643 16.3536 0.0301382 16.1761 0.00363739C15.9836 -0.0263635 15.9081 0.135141 15.8326 0.270145C15.5306 0.822162 15.4136 1.43018 15.4251 2.0462C15.4516 3.43174 16.0366 4.53527 17.1991 5.3203C17.3311 5.4103 17.3651 5.5003 17.3236 5.63181C17.2441 5.90231 17.1501 6.16482 17.0671 6.43533C17.0141 6.60784 16.9351 6.64584 16.7501 6.57033C16.1121 6.30383 15.5611 5.90931 15.074 5.4328C14.2475 4.63328 13.5 3.75075 12.568 3.05973C12.349 2.89822 12.13 2.74822 11.9034 2.60522C10.9524 1.68169 12.028 0.923165 12.277 0.833162C12.5375 0.739159 12.3675 0.41615 11.5259 0.42015C10.6844 0.42365 9.91439 0.705658 8.93286 1.08117C8.78935 1.13767 8.63835 1.17867 8.48384 1.21267C7.59332 1.04367 6.66829 1.00617 5.70226 1.11517C3.88321 1.31768 2.43016 2.1777 1.36213 3.64575C0.0790928 5.4103 -0.222916 7.41536 0.146595 9.50642C0.535106 11.7105 1.66014 13.535 3.38869 14.9616C5.18125 16.4406 7.24581 17.1657 9.60138 17.0266C11.0319 16.9441 12.6245 16.7526 14.421 15.2321C14.874 15.4576 15.3496 15.5476 16.1381 15.6151C16.7456 15.6716 17.3306 15.5851 17.7836 15.4911C18.4931 15.3411 18.4441 14.6841 18.1876 14.5636C16.1081 13.595 16.5646 13.9891 16.1496 13.67C17.2061 12.42 18.8202 10.1979 19.3182 7.17235C19.3672 6.83834 19.4297 6.36783 19.4222 6.09732C19.4182 5.93231 19.4562 5.86831 19.6447 5.84931C20.1657 5.78931 20.6712 5.64681 21.1357 5.3913C22.4833 4.65528 23.0268 3.44624 23.1548 1.9972C23.1738 1.77569 23.1508 1.54668 22.9168 1.43018ZM11.1749 14.4736C9.15936 12.889 8.18184 12.3675 7.77832 12.39C7.40081 12.4125 7.46881 12.8445 7.55182 13.126C7.63882 13.404 7.75182 13.5955 7.91033 13.8396C8.01983 14.0011 8.09533 14.2411 7.80083 14.4216C7.15181 14.8231 6.02327 14.2866 5.97027 14.2601C4.65673 13.4865 3.5587 12.4655 2.78467 11.069C2.03715 9.72493 1.60314 8.28289 1.53164 6.74384C1.51264 6.37233 1.62214 6.24082 1.99215 6.17332C2.47916 6.08332 2.98118 6.06432 3.46769 6.13582C5.52476 6.43633 7.27581 7.35586 8.74385 8.8129C9.58188 9.64243 10.2159 10.634 10.8689 11.6025C11.5634 12.631 12.3105 13.611 13.262 14.4146C13.598 14.6961 13.866 14.9101 14.1225 15.0681C13.349 15.1546 12.058 15.1731 11.1749 14.4746L11.1749 14.4736ZM12.141 8.25988C12.141 8.09488 12.273 7.96338 12.439 7.96338C12.4765 7.96338 12.5105 7.97088 12.541 7.98188C12.5825 7.99688 12.6205 8.01938 12.6505 8.05338C12.7035 8.10588 12.7335 8.18088 12.7335 8.25988C12.7335 8.42489 12.6015 8.55639 12.4355 8.55639C12.2695 8.55639 12.141 8.42489 12.141 8.25988ZM15.1415 9.79893C14.949 9.87793 14.7565 9.94544 14.5715 9.95294C14.2845 9.96794 13.9715 9.85143 13.8015 9.70893C13.5375 9.48742 13.3485 9.36342 13.2695 8.97691C13.2355 8.8119 13.2545 8.55639 13.2845 8.40989C13.3525 8.09438 13.277 7.89187 13.0545 7.70787C12.8735 7.55786 12.643 7.51636 12.39 7.51636C12.2955 7.51636 12.209 7.47486 12.1445 7.44136C12.039 7.38886 11.9519 7.25735 12.035 7.09585C12.0615 7.04335 12.19 6.91584 12.22 6.89334C12.5635 6.69784 12.9595 6.76184 13.326 6.90834C13.6655 7.04735 13.9225 7.30236 14.292 7.66287C14.6695 8.09838 14.7375 8.21838 14.9525 8.54539C15.1225 8.8009 15.277 9.06341 15.3831 9.36392C15.4471 9.55142 15.3641 9.70493 15.1415 9.79893Z";
/** The whale in the glyph ink: the DeepSeek balance row and dsh's own tasks (the agent it pays for). */
function renderWhale(size, data) {
	return h("svg", {
		className: cx("tq-agent-glyph"),
		width: size,
		height: size,
		viewBox: "0 -3.06 23.16 23.16",
		"aria-hidden": "true",
		...data
	}, h("path", {
		d: DEEPSEEK_WHALE,
		fill: "currentColor"
	}));
}
/**
* The provider identity layer for a row: 14px, the executor glyphs' ink.
* DeepSeek is its whale (its queue is dsh's, whose glyph is the same whale);
* a row with an agent wears the agent's glyph; the rest keep a letterform-free
* outline — MiniMax a wave, anything else a plain ring.
*/
function renderSourceGlyph(source) {
	if (source.key === "deepseek") return renderWhale(16, { "data-pp-provider": source.key });
	const mark = BRAND_OF[source.key];
	if (mark !== void 0) return renderBrandMark(mark, 16, { "data-pp-provider": source.key });
	if (source.agent !== null || source.join?.agent) return renderAgentGlyph(source.agent ?? source.join.agent);
	return h("svg", {
		className: cx("tq-agent-glyph"),
		width: 16,
		height: 16,
		viewBox: "0 0 14 14",
		"aria-hidden": "true",
		"data-pp-provider": source.key
	}, h("circle", {
		stroke: "currentColor",
		strokeWidth: 1.25,
		fill: "none",
		cx: 7,
		cy: 7,
		r: 5
	}));
}
/**
* The patrol summary: the same rounds as the list below, drawn once. One thin segment per round,
* newest first (the list's order), colour on the stats chart's four roles. The counts underneath
* are the legend in words; the bar itself is decorative for a screen reader.
*
* This is a tinted strip, not the 14px wall of solid tiles the first pass used: the solid token
* is reserved for the 5px count dots, and the bar takes the 35% chart tint. That keeps the same
* semantic roles while dropping the saturated area by ~80%.
*/
function renderPatrolRhythm(rhythm) {
	return h("div", {
		className: cx("tq-rhythm"),
		"data-tq-rhythm": "true"
	}, h("div", {
		className: cx("tq-rhythm-bar"),
		"aria-hidden": "true"
	}, ...rhythm.bars.map((bar, at) => h("span", {
		key: bar.key,
		className: cx("tq-rhythm-seg"),
		"data-role": chartRole(bar.role),
		"data-tq-rhythm-round": bar.round,
		title: bar.title,
		style: { transitionDelay: at * 30 + "ms" }
	}))), h("div", { className: cx("tq-rhythm-summary") }, ...rhythm.summary.flatMap((item, at) => [at === 0 ? null : h("span", {
		key: "sep-" + item.role,
		className: cx("tq-rhythm-sep")
	}, " · "), h("span", {
		key: item.role,
		className: cx("tq-rhythm-item"),
		"data-role": chartRole(item.role)
	}, h("span", {
		className: cx("tq-rhythm-dot"),
		"aria-hidden": "true"
	}), item.text)].filter((part) => part !== null))));
}
/** The coverage tables, shared by the page; the page's scroll and back bar are the layer's. */
function renderCoverageTables(view, t) {
	const link = (name, href) => h("a", {
		className: cx("tq-cov-name"),
		href,
		target: "_blank",
		rel: "noopener noreferrer"
	}, name);
	const heading = (text, note) => [h("h3", {
		className: cx("tq-cov-head"),
		key: "h"
	}, text), h("p", {
		className: cx("tq-cov-note"),
		key: "n"
	}, note)];
	const nothing = h("p", { className: cx("tq-cov-note") }, view.empty);
	const badge = (open, hasOpen) => h("span", {
		className: cx("tq-cov-open"),
		"data-open": hasOpen === null ? "unknown" : String(hasOpen)
	}, open);
	const needs = view.lenses.filter((l) => l.hasOpen === true || l.last?.state?.role === "fail");
	const rest = view.lenses.filter((l) => !needs.includes(l));
	let lensAt = 0;
	const lensRow = (l) => {
		const delay = Math.min(lensAt++, 7) * 30 + "ms";
		return h("li", {
			key: l.name,
			className: cx("tq-cov-lens"),
			"data-coverage-lens": l.name
		}, h("div", { className: cx("tq-cov-lens-head") }, h("span", { className: cx("tq-cov-lens-name") }, h("span", {
			className: cx("tq-cov-lens-dot"),
			"data-role": chartRole(l.last?.state?.role),
			"aria-hidden": "true"
		}), link(l.name, l.href)), badge(l.open, l.hasOpen)), h("div", { className: cx("tq-cov-lens-meta") }, l.last === null ? h("span", { className: cx("tq-cov-last") }, l.none) : h("span", { className: cx("tq-cov-last") }, h("span", { key: "r" }, l.last.round), l.last.state === null ? null : h("span", {
			key: "s",
			className: cx("tq-cov-state"),
			"data-role": l.last.state.role,
			title: l.last.state.title
		}, renderRoleGlyph(l.last.state.role), l.last.state.text), l.when === null ? null : h("span", { key: "w" }, l.when.text), l.last.model === "" ? null : h("span", {
			key: "m",
			className: cx("tq-cov-model")
		}, l.last.model)), h("span", { className: cx("tq-cov-runs") }, h("span", {
			className: cx("tq-cov-runs-bar"),
			"aria-hidden": "true"
		}, l.runsShare === null ? null : h("span", {
			className: cx("tq-cov-runs-fill"),
			style: {
				width: Math.max(2, Math.round(l.runsShare * 28)) + "px",
				transitionDelay: delay
			}
		})), h("span", { className: cx("tq-cov-runs-num") }, l.runs + " " + view.columns.runs))));
	};
	const band = (kind, label) => h("div", {
		key: "band-" + kind,
		className: cx("tq-cov-band"),
		"data-band": kind,
		role: "heading",
		"aria-level": 5
	}, h("span", {
		className: cx("tq-cov-band-dot"),
		"aria-hidden": "true"
	}), h("span", null, label));
	return [
		...view.alerts.map((text) => h("div", {
			key: text,
			className: cx("tq-cov-alert"),
			role: "status"
		}, text)),
		h("section", {
			className: cx("tq-cov-block"),
			"data-coverage": "areas"
		}, ...heading(view.areaHeading, view.areaNote), view.areas.length === 0 && view.clear.names.length === 0 ? nothing : null, view.areas.length === 0 ? null : h("ul", { className: cx("tq-cov-list") }, ...view.areas.map((a, at) => h("li", {
			key: a.name,
			className: cx("tq-cov-area"),
			"data-coverage-area": a.name
		}, h("div", { className: cx("tq-cov-area-head") }, link(a.name, a.href), badge(a.open, a.hasOpen)), h("span", {
			className: cx("tq-cov-bar"),
			"aria-hidden": "true"
		}, a.share === null ? null : h("span", {
			className: cx("tq-cov-fill"),
			style: {
				width: Math.round(a.share * 100) + "%",
				transitionDelay: Math.min(at, 7) * 30 + "ms"
			}
		}))))), view.clear.names.length === 0 ? null : h("div", { className: cx("tq-cov-clear") }, h("span", { className: cx("tq-cov-clear-label") }, h("span", { className: cx("tq-cov-clear-mark") }, renderRoleGlyph("done")), view.clear.label), ...view.clear.names.map((a) => h("span", {
			key: a.name,
			"data-coverage-area": a.name
		}, link(a.name, a.href))))),
		h("section", {
			className: cx("tq-cov-block"),
			"data-coverage": "lenses"
		}, ...heading(view.lensHeading, view.lensNote), view.lenses.length === 0 ? nothing : [
			needs.length === 0 ? null : band("needs", t("queue.coverage.needsLook")),
			h("ul", {
				key: "needs-list",
				className: cx("tq-cov-list")
			}, ...needs.map(lensRow)),
			rest.length === 0 ? null : band("rotation", t("queue.coverage.byRotation")),
			h("ul", {
				key: "rest-list",
				className: cx("tq-cov-list")
			}, ...rest.map(lensRow))
		]),
		view.footnote === "" ? null : h("p", { className: cx("tq-cov-foot") }, view.footnote)
	];
}
/** One read-only dashboard tile: label (with its mark), value, caption. */
function renderPatrolKpi(kind, label, value, caption, dot) {
	return h("div", {
		className: cx("tq-patrol-kpi"),
		"data-tq-patrol-kpi": kind
	}, h("div", { className: cx("tq-patrol-kpi-label") }, dot, h("span", null, label)), h("div", { className: cx("tq-patrol-kpi-value") }, value), h("div", { className: cx("tq-patrol-kpi-caption") }, caption));
}
/** The patrol page opens with four tiles: latest verdict, open areas, open lenses, rounds. */
function renderPatrolKpis(patrol, t) {
	const latest = patrol.rounds[0] ?? null;
	const progress = patrol.progress;
	const latestCaption = latest === null ? t("queue.patrol.kpi.none") : [latest.state?.text ?? "", latest.facts.when?.text ?? ""].filter((part) => part !== "").join(" · ");
	const latestDot = latest === null || latest.state === null ? null : h("span", {
		className: cx("tq-patrol-kpi-dot"),
		"data-role": chartRole(latest.state.role),
		"aria-hidden": "true"
	});
	const openAreas = progress?.areas.filter((area) => Number(area.open ?? 0) > 0).length ?? null;
	const openLenses = progress === null ? null : progress.lenses.filter((lens) => lens.hasOpen === true).length;
	const areaTone = progress === null ? "unknown" : progress.tone;
	const lensTone = progress === null ? "unknown" : openLenses > 0 ? "open" : "none";
	const areaCaption = progress === null ? t("queue.patrol.kpi.unknown") : areaTone === "none" ? t("queue.patrol.kpi.noneOpen") : t("queue.patrol.kpi.open");
	const lensCaption = progress === null ? t("queue.patrol.kpi.unknown") : openLenses > 0 ? t("queue.patrol.kpi.open") : t("queue.patrol.kpi.noneOpen");
	return h("div", {
		className: cx("tq-patrol-kpis"),
		"data-tq-patrol-dashboard": "true"
	}, renderPatrolKpi("latest", t("queue.patrol.kpi.latest"), latest === null ? "—" : latest.name, latestCaption, latestDot), renderPatrolKpi("areas", t("queue.patrol.kpi.areas"), openAreas === null ? "—" : String(openAreas), areaCaption, h("span", {
		className: cx("tq-patrol-kpi-dot"),
		"data-coverage-state": areaTone,
		"aria-hidden": "true"
	})), renderPatrolKpi("lenses", t("queue.patrol.kpi.lenses"), openLenses === null ? "—" : String(openLenses), lensCaption, h("span", {
		className: cx("tq-patrol-kpi-dot"),
		"data-coverage-state": lensTone,
		"aria-hidden": "true"
	})), renderPatrolKpi("rounds", t("queue.patrol.kpi.rounds"), String(patrol.rounds.length), t("queue.patrol.kpi.roundsCaption"), null));
}
/** One patrol round: round · state · time · duration, on one line, right edges aligned. */
function renderPatrolRounds(patrol, t) {
	if (patrol.rounds.length === 0) return h("p", { className: cx("wb-ov-note") }, t("queue.patrol.kpi.none"));
	return h("ul", { className: cx("wb-ov-rounds") }, ...patrol.rounds.map((round) => h("li", {
		key: round.key,
		className: cx("wb-ov-round"),
		"data-wb-round": round.key
	}, h("span", { className: cx("wb-ov-round-main") }, h("span", { className: cx("wb-ov-round-name") }, round.name), round.facts.model === void 0 || round.facts.model === null ? null : h("span", {
		className: cx("wb-ov-round-model"),
		title: round.facts.model.title
	}, round.facts.model.text)), round.state === null ? h("span", { className: cx("wb-ov-round-state") }, "—") : h("span", {
		className: cx("wb-ov-round-state"),
		"data-role": round.state.role,
		title: round.state.title
	}, renderRoleGlyph(round.state.role), round.state.text), h("span", { className: cx("wb-ov-round-when") }, round.facts.when?.text ?? "—"), h("span", { className: cx("wb-ov-round-took") }, round.facts.took?.text ?? "—"))));
}
/** The patrol's live model: the round it is running and the free pool's rotation order. */
function renderPatrolRotation(patrol, t) {
	const rotation = patrol.rotation;
	if (rotation.active === null && rotation.pool.length === 0 && rotation.last === null) return null;
	const modelLine = (agent, model, task) => h("span", { className: cx("wb-patrol-model") }, agent === "" ? null : renderAgentGlyph(agent, 16), h("span", {
		className: cx("wb-patrol-model-text"),
		title: task === void 0 ? model : task + " · " + model
	}, model === "" ? "—" : model));
	const pool = rotation.pool.length === 0 ? h("span", { className: cx("wb-patrol-quiet") }, t("queue.patrol.rotation.poolEmpty")) : h("span", { className: cx("wb-patrol-pool") }, ...rotation.pool.map((model) => {
		const current = model === rotation.poolCurrent;
		const next = model === rotation.poolNext && !current;
		return h("span", {
			key: model,
			className: cx("wb-patrol-pool-chip", current && "wb-patrol-pool-current", next && "wb-patrol-pool-next"),
			"data-pool-model": model,
			"data-pool-current": current ? "true" : void 0,
			"data-pool-next": next ? "true" : void 0
		}, h("span", { className: cx("wb-patrol-pool-name") }, model), current ? h("span", { className: cx("wb-patrol-badge") }, t("queue.patrol.rotation.current")) : null, next ? h("span", { className: cx("wb-patrol-badge") }, t("queue.patrol.rotation.next")) : null);
	}));
	return h("section", {
		className: cx("wb-ov-sec"),
		"data-wb-ov-sec": "rotation"
	}, h("div", { className: cx("wb-ov-sec-head") }, h("h3", { className: cx("wb-ov-sec-title") }, t("queue.patrol.section.rotation")), h("span", { className: cx("wb-ov-sec-count") }, t(rotation.active === null ? "queue.patrol.rotation.waiting" : "queue.patrol.rotation.running"))), h(Card, { attrs: {
		className: cx("wb-patrol-rotation"),
		"data-wb-patrol-rotation": "true"
	} }, h("div", { className: cx("wb-patrol-row") }, h("span", { className: cx("wb-patrol-label") }, t("queue.patrol.rotation.now")), rotation.active === null ? h("span", { className: cx("wb-patrol-quiet") }, t("queue.patrol.rotation.none")) : modelLine(rotation.active.agent, rotation.active.model, rotation.active.task)), rotation.active !== null || rotation.last === null ? null : h("div", { className: cx("wb-patrol-row") }, h("span", { className: cx("wb-patrol-label") }, t("queue.patrol.rotation.last")), modelLine(rotation.last.agent, rotation.last.model, rotation.last.round)), h("div", { className: cx("wb-patrol-row", "wb-patrol-pool-row") }, h("span", { className: cx("wb-patrol-label") }, t("queue.patrol.rotation.pool")), pool)));
}
/** The patrol fold's body: the four summary rows, KPI tiles, outcome strip, rounds and coverage. */
function renderPatrolBody(summary, patrol, t) {
	return h("div", { className: cx("wb-ov-body", "pbc", "tqf") }, summary, renderPatrolKpis(patrol, t), renderPatrolRotation(patrol, t), patrol.rhythm === null ? null : h("section", {
		className: cx("wb-ov-sec"),
		"data-wb-ov-sec": "outcome"
	}, h("div", { className: cx("wb-ov-sec-head") }, h("h3", { className: cx("wb-ov-sec-title") }, t("queue.patrol.section.outcome")), h("span", { className: cx("wb-ov-sec-count") }, t("queue.patrol.count.rounds", { n: patrol.rounds.length }))), renderPatrolRhythm(patrol.rhythm)), h("section", {
		className: cx("wb-ov-sec"),
		"data-wb-ov-sec": "rounds"
	}, h("div", { className: cx("wb-ov-sec-head") }, h("h3", { className: cx("wb-ov-sec-title") }, t("queue.patrol.section.rounds")), h("span", { className: cx("wb-ov-sec-count") }, t("queue.patrol.count.records", { n: patrol.rounds.length }))), renderPatrolRounds(patrol, t)), patrol.progress === null ? null : h("section", {
		className: cx("wb-ov-sec", "tq-cov"),
		"data-wb-ov-sec": "coverage"
	}, h("div", { className: cx("wb-ov-sec-head") }, h("h3", { className: cx("wb-ov-sec-title") }, t("queue.patrol.section.coverage")), h("span", { className: cx("wb-ov-sec-count") }, patrol.progress.conclusion)), ...renderCoverageTables(patrol.progress, t)));
}
/** The stats fold's body: the old per-agent tables and stacked chart, full width. */
function renderStatsBody(stats, t) {
	const share = (agent, kind) => {
		const value = agent[kind];
		if (value <= 0) return null;
		if (agent.settled + agent.live <= 0) return null;
		return h("span", {
			key: kind,
			className: cx("wb-stats-seg-fill", "wb-stats-seg-" + kind),
			style: { flexGrow: String(value) }
		});
	};
	const agentRow = (agent) => h("div", {
		className: cx("wb-stats-agent"),
		key: "a-" + agent.agent,
		"data-tq-stats-token": agent.agent,
		"data-tq-stats-done": agent.agent
	}, h("div", { className: cx("wb-stats-agent-head") }, h("span", { className: cx("wb-stats-agent-name") }, renderAgentGlyph(agent.agent, 16), h("span", { className: cx("wb-stats-agent-label") }, agent.label)), h("span", {
		className: cx("wb-stats-agent-numbers", "tq-stats-numbers"),
		title: agent.costTitle || void 0
	}, agent.tokensText + " · " + agent.costText)), h("span", {
		className: cx("wb-stats-seg"),
		"aria-hidden": "true"
	}, share(agent, "done"), share(agent, "partial"), share(agent, "unfinished"), share(agent, "live")), h("div", { className: cx("wb-stats-agent-foot") }, h("span", null, t("stats.card.done", {
		done: agent.done,
		settled: agent.settled
	})), h("span", null, t("stats.partial", { n: agent.partial }), " · ", t("stats.unfinished", { n: agent.unfinished }), agent.live > 0 ? " · " + t("stats.live", { n: agent.live }) : "")));
	return h("div", { className: cx("wb-ov-body", "wb-stats-body", "pbc", "tqf") }, stats.series === null ? h(Card, { attrs: { className: cx("wb-stats-chart-card", "wb-stats-chart-empty") } }, h("div", { className: cx("wb-stats-card-head") }, h("h3", { className: cx("wb-stats-card-title") }, t("stats.chart.title"))), h("div", { className: cx("wb-ov-note") }, t("workbench.overview.noData"))) : renderStatsSeries(stats.series, t), h(Card, { attrs: { className: cx("wb-stats-agents") } }, h("div", { className: cx("wb-stats-card-head") }, h("h3", { className: cx("wb-stats-card-title") }, t("stats.agentsHeading")), h("span", { className: cx("wb-stats-card-sub") }, t("stats.agentsSub"))), ...stats.agents.map(agentRow)), h("p", { className: cx("tq-stats-foot") }, stats.footnote));
}
/** Day groups for the ended list: today, yesterday, then the local calendar date. */
function historyDay(ms, now, t) {
	const day = (value) => {
		const d = new Date(value);
		d.setHours(0, 0, 0, 0);
		return d.getTime();
	};
	const today = day(now);
	const at = day(ms);
	if (at >= today) return t("workbench.history.today");
	if (at >= today - 864e5) return t("workbench.history.yesterday");
	const d = new Date(ms);
	return String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
}
/** The history layer: a summary card, then one day group per ended run. */
function renderHistoryBody(rows, t, now, open, onTasks) {
	if (rows.length === 0) return h("div", { className: cx("wb-hist-wrap") }, h(EmptyState, {
		attrs: { "data-wb-history-empty": "true" },
		title: t("workbench.history.empty")
	}));
	const doneN = rows.filter((row) => row.stateRole === "done").length;
	const partialN = rows.filter((row) => row.stateRole === "partial").length;
	const failN = rows.length - doneN - partialN;
	const priced = rows.filter((row) => row.costUsd !== null);
	const totalUsd = priced.reduce((sum, row) => sum + (row.costUsd ?? 0), 0);
	const segment = (role, value) => value <= 0 ? null : h("span", {
		key: role,
		className: cx("wb-stats-seg-fill", "wb-stats-seg-" + role),
		style: { flexGrow: String(value) }
	});
	const legend = (role, label, value) => h("span", {
		key: role,
		className: cx("wb-stats-key")
	}, h("span", {
		className: cx("wb-stats-dot", "wb-stats-dot-" + role),
		"aria-hidden": "true"
	}), h("span", { className: cx("wb-stats-key-label") }, label), h("span", { className: cx("wb-stats-key-value") }, String(value)));
	const groups = /* @__PURE__ */ new Map();
	for (const row of rows) {
		const at = row.atMs ?? now;
		const key = String(new Date(at).setHours(0, 0, 0, 0));
		const group = groups.get(key);
		if (group === void 0) groups.set(key, {
			label: historyDay(at, now, t),
			rows: [row]
		});
		else group.rows.push(row);
	}
	const rowNode = (item) => h("li", { key: item.id }, h(Row, {
		variant: "history",
		attrs: {
			"data-wb-history": item.id,
			"data-wb-tone": item.tone,
			"aria-label": item.aria,
			onClick: (event) => {
				open(item.id, event?.currentTarget ?? null);
			}
		}
	}, h("span", { className: cx("wb-hist-main") }, h("span", { className: cx("wb-hist-title") }, item.title), h("span", { className: cx("wb-hist-meta") }, h("span", {
		className: cx("wb-hist-state"),
		"data-role": item.stateRole
	}, h("span", {
		className: cx("wb-hist-dot"),
		"aria-hidden": "true"
	}), item.stateText), item.meta === "" ? null : h("span", {
		className: cx("wb-hist-sep"),
		"aria-hidden": "true"
	}, "·"), item.meta === "" ? null : h("span", { className: cx("wb-hist-agent") }, item.meta))), h("span", { className: cx("wb-hist-side") }, item.cost === "" ? null : h("span", { className: cx("wb-hist-cost") }, item.cost), h("span", {
		className: cx("wb-hist-chev"),
		"aria-hidden": "true"
	}, renderWorkbenchChevron(12)))));
	return h("div", { className: cx("wb-hist-wrap") }, h(Card, { attrs: {
		className: cx("wb-hist-summary"),
		"data-wb-history-summary": "true"
	} }, h("div", { className: cx("wb-hist-summary-head") }, h("div", { className: cx("wb-hist-summary-copy") }, h("div", { className: cx("wb-stats-eyebrow") }, t("queue.recentHeading")), h("div", { className: cx("wb-hist-summary-value") }, t("workbench.overview.historySummary", { n: rows.length }))), h("div", { className: cx("wb-hist-summary-cost") }, h("span", { className: cx("wb-hist-summary-label") }, t("stats.metric.cost")), h("span", { className: cx("wb-hist-summary-total") }, priced.length === 0 ? "—" : "$" + totalUsd.toFixed(2)))), h("div", {
		className: cx("wb-stats-seg"),
		"aria-hidden": "true"
	}, segment("done", doneN), segment("partial", partialN), segment("unfinished", failN)), h("div", { className: cx("wb-stats-legend") }, legend("done", t("stats.legend.done"), doneN), legend("partial", t("stats.legend.partial"), partialN), legend("unfinished", t("stats.legend.unfinished"), failN))), ...Array.from(groups.entries()).map(([key, group]) => h("section", {
		className: cx("wb-hist-group"),
		key
	}, h("h3", { className: cx("wb-hist-day") }, h("span", { className: cx("wb-hist-day-label") }, group.label), h("span", { className: cx("wb-hist-day-count") }, String(group.rows.length))), h("ul", { className: cx("wb-hist") }, ...group.rows.map(rowNode)))), h("div", { className: cx("wb-hist-foot") }, h("p", { className: cx("wb-ov-note") }, t("workbench.history.limit")), h("p", { className: cx("wb-ov-note") }, t("workbench.history.costNote")), h("button", {
		type: "button",
		className: cx("wb-hist-all"),
		onClick: onTasks
	}, t("workbench.history.all"), h("span", {
		className: cx("wb-hist-all-chev"),
		"aria-hidden": "true"
	}, "›"))));
}
/** A clean axis top: 1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8 or 10 × 10^n. */
function statsNiceMax(n) {
	if (!(n > 0)) return 1;
	const base = Math.pow(10, Math.floor(Math.log10(n)));
	const x = n / base;
	return (x <= 1 ? 1 : x <= 1.25 ? 1.25 : x <= 1.5 ? 1.5 : x <= 2 ? 2 : x <= 2.5 ? 2.5 : x <= 3 ? 3 : x <= 4 ? 4 : x <= 5 ? 5 : x <= 6 ? 6 : x <= 8 ? 8 : 10) * base;
}
/**
* The daily chart: one stacked provider bar per day on a single left axis. Stacking makes the
* bar's full height the day total by construction, so there is no separate total line and no
* second axis. A 1px gap keeps the provider segments readable; the legend and the note carry
* the unknown/lower-bound caveat without a "+".
*/
function renderStatsSeries(series, t) {
	const L = 44;
	const T = 18;
	const plotW = 582;
	const plotH = 168;
	const max = statsNiceMax(series.maxTotal);
	const groupW = plotW / Math.max(1, series.days.length);
	const barW = Math.min(30, Math.max(14, groupW * .46));
	const grid = [
		0,
		.5,
		1
	];
	const dayText = series.days.map((day) => day.label + " " + compactCount(day.total)).join("；");
	const unknownText = series.unknown > 0 ? "（" + t("stats.chart.unknown", { n: series.unknown }) + "）" : "";
	const aria = t("stats.chart.aria", {
		days: dayText,
		total: compactCount(series.total),
		unknown: unknownText
	});
	const gradientId = (agent) => "wb-chart-" + agent.replace(/[^a-zA-Z0-9_-]/g, "-");
	const bars = [];
	for (const [at, day] of series.days.entries()) {
		let used = 0;
		const x = L + groupW * at + (groupW - barW) / 2;
		for (const provider of series.providers) {
			const value = day.tokens[provider.agent] ?? 0;
			if (value <= 0) continue;
			const height = value / max * plotH;
			const unrecorded = day.unknowns[provider.agent] ?? 0;
			const y = 186 - used - height;
			const segH = Math.max(1, height - 1);
			bars.push(h("rect", {
				key: "b-" + day.date + "-" + provider.agent,
				className: cx("tq-stats-chart-bar"),
				"data-tq-stats-bar": "true",
				"data-day": day.date,
				"data-provider": provider.agent,
				"data-tokens": value,
				"data-unknown": unrecorded > 0 ? "true" : void 0,
				x,
				y,
				width: barW,
				height: segH,
				rx: 3,
				style: { fill: "url(#" + gradientId(provider.agent) + ")" }
			}, h("title", null, provider.label + " · " + day.label + " · " + compactCount(value) + " token" + (unrecorded > 0 ? " · " + t("stats.chart.unknownShort", { n: unrecorded }) : ""))));
			used += height;
		}
	}
	const notes = [];
	if (series.emptyDays > 0) notes.push(h("div", {
		key: "zero",
		className: cx("wb-stats-chart-note")
	}, t("stats.chart.zero", { n: series.emptyDays })));
	const last = series.days.length - 1;
	return h(Card, { attrs: {
		className: cx("wb-stats-chart-card"),
		"data-tq-stats-chart": "true"
	} }, h("div", { className: cx("wb-stats-card-head") }, h("div", { className: cx("wb-stats-card-copy") }, h("h3", { className: cx("wb-stats-card-title") }, t("stats.chart.title")), h("p", { className: cx("wb-stats-card-sub") }, t("stats.chart.sub"))), h("span", { className: cx("wb-chip") }, compactCount(series.total) + " " + t("stats.metric.tokens"))), h("div", { className: cx("wb-stats-chart-wrap") }, h("svg", {
		className: cx("wb-stats-chart-svg"),
		viewBox: "0 0 640 220",
		role: "img",
		"aria-label": aria
	}, h("defs", null, ...series.providers.map((provider) => h("linearGradient", {
		key: "g-" + provider.agent,
		id: gradientId(provider.agent),
		x1: "0",
		y1: "0",
		x2: "0",
		y2: "1"
	}, h("stop", {
		offset: "0",
		style: {
			stopColor: "var(" + provider.colorVar + ")",
			stopOpacity: "1"
		}
	}), h("stop", {
		offset: "1",
		style: {
			stopColor: "var(" + provider.colorVar + ")",
			stopOpacity: ".62"
		}
	})))), last >= 0 ? h("rect", {
		key: "today",
		className: cx("wb-stats-chart-today"),
		x: L + groupW * last,
		y: T,
		width: groupW,
		height: plotH,
		rx: 6
	}) : null, ...grid.map((frac) => h("line", {
		key: "g-" + frac,
		className: cx("wb-stats-chart-grid"),
		x1: L,
		x2: 626,
		y1: 186 - frac * plotH,
		y2: 186 - frac * plotH
	})), ...grid.map((frac) => h("text", {
		key: "l-" + frac,
		className: cx("wb-stats-chart-ytext"),
		x: 36,
		y: 186 - frac * plotH + 4,
		textAnchor: "end"
	}, compactCount(max * frac))), ...bars)), h("div", {
		className: cx("wb-stats-chart-xaxis"),
		style: {
			paddingLeft: "6.875000000000001%",
			paddingRight: "2.1875%",
			gridTemplateColumns: "repeat(" + series.days.length + ", minmax(0, 1fr))"
		}
	}, ...series.days.map((day) => h("span", {
		key: "x-" + day.date,
		className: cx("wb-stats-chart-xlabel")
	}, day.label))), h("div", { className: cx("wb-stats-chart-legend") }, ...series.providers.map((provider) => h("span", {
		key: "p-" + provider.agent,
		className: cx("wb-stats-chart-legend-item")
	}, h("span", {
		className: cx("wb-stats-chart-swatch"),
		"aria-hidden": "true",
		style: { background: "var(" + provider.colorVar + ")" }
	}), h("span", { className: cx("wb-stats-chart-legend-label") }, provider.label), h("span", { className: cx("wb-stats-chart-legend-value") }, compactCount(provider.tokens))))), ...notes);
}
/**
* The stats read: fired once when the panel opens, never on the queue's 15s poll. A late
* answer after the panel closed is dropped (the request counter), the same shape as the
* detail layer's reads. A host without the taskStats method has no card.
*/
function useTaskStats(props, open) {
	const [state, setState] = useState(() => ({
		data: null,
		loading: false,
		error: null
	}));
	const request = useRef(0);
	const fetchedForOpen = useRef(false);
	const read = () => {
		if (!open || props.fetchTaskStats === void 0) return;
		const id = request.current + 1;
		request.current = id;
		setState((current) => ({
			...current,
			loading: true,
			error: null
		}));
		props.fetchTaskStats({
			days: STATS_DAYS,
			since: null,
			patrol: false
		}).then((data) => {
			if (request.current !== id) return;
			setState({
				data,
				loading: false,
				error: null
			});
		}, (err) => {
			if (request.current !== id) return;
			const message = (err instanceof Error ? err.message : String(err)) || props.t("balance.unknownError");
			setState({
				data: null,
				loading: false,
				error: message
			});
		});
	};
	useEffect(() => {
		if (!open) {
			fetchedForOpen.current = false;
			return;
		}
		if (fetchedForOpen.current) return;
		fetchedForOpen.current = true;
		read();
		return () => {
			request.current += 1;
		};
	}, [open]);
	return {
		...state,
		refresh: read
	};
}
/**
* The file-preview address of a path read through one session — dsh-util-workspace-path's
* `sessionFileAddress` grammar (an absolute path keeps its leading `/`, hence `…/<id>//root/…`).
* The preview claims only this scope: `file/absolute/…` answered "no registered tab type claims"
* on the live host (2026-09-27), so the brief opens in the conversation's own sidebar.
*/
function _sessionFileAddress(sessionId, path) {
	const seg = (part) => encodeURIComponent(part).replace(/%3A/gi, ":");
	return "dsh-resource://file/session/" + seg(sessionId) + "/" + path.split("/").map(seg).join("/");
}
const DETAIL_SECTIONS = {
	live: [
		"status",
		"view",
		"run",
		"allowance",
		"time",
		"usage",
		"notify",
		"end",
		"raw"
	],
	ended: [
		"status",
		"summary",
		"view",
		"run",
		"allowance",
		"time",
		"usage",
		"notify",
		"end",
		"raw"
	]
};
const DETAIL_FIELDS = {
	run: [
		"model",
		"place",
		"deadline",
		"retries",
		"resumes"
	],
	allowance: [
		"agent",
		"source",
		"windows",
		"pool",
		"quota"
	],
	time: [
		"queued",
		"waited",
		"started",
		"took",
		"wakes",
		"ended"
	],
	usage: [
		"attempts",
		"stalls",
		"cost",
		"tokens"
	],
	notify: ["notify"],
	raw: [
		"latest",
		"runner",
		"session",
		"id"
	]
};
const DETAIL_FOLDED = ["raw"];
const DETAIL_ACTIONS = {
	brief: {
		kind: "view",
		home: "view"
	},
	log: {
		kind: "view",
		home: "view"
	},
	timeline: {
		kind: "view",
		home: "view"
	},
	"summary-log": {
		kind: "view",
		home: "summary"
	},
	"raw-log": {
		kind: "view",
		home: "raw.id"
	},
	model: {
		kind: "write",
		home: "run.model"
	},
	top: {
		kind: "write",
		home: "run.place"
	},
	up: {
		kind: "write",
		home: "run.place"
	},
	down: {
		kind: "write",
		home: "run.place"
	},
	deadline: {
		kind: "write",
		home: "run.deadline"
	},
	attempts: {
		kind: "write",
		home: "run.retries"
	},
	resumes: {
		kind: "write",
		home: "run.resumes"
	},
	wrapup: {
		kind: "write",
		home: "end"
	},
	cancel: {
		kind: "danger",
		home: "end"
	},
	retry: {
		kind: "write",
		home: "end"
	}
};
/** A control in the detail layer: its kind (DETAIL_ACTIONS) is its look; a confirmation arms it. */
function actionPill(key, label, onClick, opts = {}) {
	const kind = opts.kind ?? DETAIL_ACTIONS[key]?.kind ?? "write";
	return h(Button, {
		key,
		pill: opts.prominent !== true,
		variant: opts.variant ?? (kind === "danger" ? "danger" : "secondary"),
		attrs: {
			"data-tq-action": key,
			"data-tq-kind": kind,
			"data-armed": opts.armed ? "true" : void 0,
			disabled: opts.disabled === true,
			title: opts.title,
			"aria-label": opts.said,
			onClick
		}
	}, key === "brief" || key === "log" || key.endsWith("-log") ? renderViewGlyph(key === "brief" ? "brief" : "log") : null, h("span", null, label));
}
/** The read-only pills' glyphs, in the executor glyphs' outline: a page (the brief), lines (the log). */
function renderViewGlyph(key) {
	const stroke = {
		stroke: "currentColor",
		strokeWidth: 1.2,
		strokeLinecap: "round",
		strokeLinejoin: "round",
		fill: "none"
	};
	return h("svg", {
		className: cx("tq-pill-glyph"),
		width: 12,
		height: 12,
		viewBox: "0 0 12 12",
		"aria-hidden": "true"
	}, key === "brief" ? h("path", {
		...stroke,
		d: "M3 1.5H7.2L9.5 3.8V10.5H3ZM7 1.6V4H9.4M4.6 6.2H7.9M4.6 8.2H7.9"
	}) : h("path", {
		...stroke,
		d: "M2 3H10M2 6H10M2 9H7"
	}));
}
/** A session-independent read of one absolute path. The live dsh `/api/file`
* route answers 200 `text/markdown` for `.md` and `text/plain` for `.log`,
* both WITHOUT a charset; Safari then decodes UTF-8 Chinese as windows-1252.
* Callers therefore fetch the bytes and decode UTF-8 themselves. */
function fileHref(path) {
	return "api/file?path=" + encodeURIComponent(path);
}
/** Read one full file as UTF-8 through dsh's session-free route. */
async function _readUtf8(path, fetchImpl = fetch) {
	const response = await fetchImpl(fileHref(path), { credentials: "same-origin" });
	if (!response.ok) throw new Error("HTTP " + response.status);
	return new TextDecoder("utf-8").decode(await response.arrayBuffer());
}
/** Minimal Markdown for the two prose surfaces (needs and closing report):
* inline code/bold, `-`/numbered lists, paragraphs, line breaks. React escapes
* every text node, so this never injects markup. */
/**
* The closing report's protocol tail is for the runner, not the reader: NEEDS is
* handled in the conversation now and the status chip already shows STATUS.
* Keep the narrative, including the RESTART/diagnostic lines, and drop only the
* two machine fields (on their own line or appended to the last line).
*/
function _cleanReport(text) {
	return text.replace(/(^|\n)\s*NEEDS:[^\n]*/gi, "$1").replace(/\s+NEEDS:\s*.*?(?=\s+STATUS:|$)/gis, "").replace(/(^|\n)\s*STATUS:\s*[^\n]*/gi, "$1").replace(/\s+STATUS:\s*[A-Za-z_-]+\s*$/i, "").replace(/[ \t]+\n/g, "\n").trim();
}
function _richText(text, keyPrefix) {
	const nodes = [];
	const inline = (line, key) => {
		const out = [];
		line.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).forEach((part, index) => {
			if (part === "") return;
			if (part.length > 1 && part.startsWith("`") && part.endsWith("`")) out.push(h("code", { key: key + "-" + index }, part.slice(1, -1)));
			else if (part.length > 4 && part.startsWith("**") && part.endsWith("**")) out.push(h("strong", { key: key + "-" + index }, part.slice(2, -2)));
			else out.push(part);
		});
		return out;
	};
	let paragraph = [];
	let list = null;
	const flushParagraph = () => {
		if (paragraph.length === 0) return;
		const key = keyPrefix + "-p" + nodes.length;
		nodes.push(h("p", { key }, ...inline(paragraph.join(" "), key)));
		paragraph = [];
	};
	const flushList = () => {
		if (list === null) return;
		const key = keyPrefix + "-l" + nodes.length;
		nodes.push(h(list.kind, { key }, ...list.items.map((item, index) => h("li", { key: key + "-" + index }, ...inline(item, key + "-" + index)))));
		list = null;
	};
	for (const raw of text.replace(/\r\n/g, "\n").split("\n")) {
		const line = raw.trimEnd();
		if (line.trim() === "") {
			flushParagraph();
			flushList();
			continue;
		}
		const unordered = /^\s*[-*]\s+(.*)$/.exec(line);
		const ordered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
		if (unordered !== null || ordered !== null) {
			flushParagraph();
			const kind = unordered !== null ? "ul" : "ol";
			if (list !== null && list.kind !== kind) flushList();
			if (list === null) list = {
				kind,
				items: []
			};
			list.items.push((unordered ?? ordered)?.[1] ?? "");
			continue;
		}
		flushList();
		paragraph.push(line.trim());
	}
	flushParagraph();
	flushList();
	return nodes;
}
/** The brief's file list and prompt text, shown in the detail sheet (not inline). */
function renderBriefBlock(task, brief, t, openPath, openTextFile, live) {
	if (brief === null) return null;
	const kbOf = (bytes) => (bytes / 1024).toFixed(bytes < 10240 ? 1 : 0);
	return h("div", {
		className: cx("tq-brief"),
		key: "brief",
		"data-tq-brief": task.id,
		role: "group",
		"aria-label": t("queue.brief.heading")
	}, h("div", { className: cx("tq-caption") }, t("queue.brief.heading") + " · " + t("queue.brief.readOnly")), h(Button, {
		plain: true,
		attrs: {
			className: cx("tq-file"),
			"data-tq-file": brief.path,
			onClick: () => {
				openPath(brief.path);
			}
		}
	}, h("span", { className: cx("tq-file-name") }, brief.needsHost ? "prompt.md" : t("queue.brief.prompt", { kb: kbOf(brief.bytes) })), brief.truncated ? h("span", { className: cx("tq-tag") }, t("queue.brief.big", { kb: kbOf(brief.bytes) })) : null), brief.truncated ? h(Button, {
		plain: true,
		attrs: {
			className: cx("tq-file"),
			"data-tq-brief-full": brief.path,
			onClick: () => {
				openTextFile(brief.path);
			}
		}
	}, h("span", { className: cx("tq-file-name") }, t("queue.brief.openFull"))) : null, brief.needsHost ? h("div", { className: cx("tq-note") }, t("queue.brief.needsHost")) : brief.appends.length === 0 ? h("div", { className: cx("tq-empty") }, t("queue.brief.none")) : brief.appends.map((append, index) => h("div", {
		className: cx("tq-file-item"),
		key: append.file
	}, h(Button, {
		plain: true,
		attrs: {
			className: cx("tq-file"),
			"data-tq-file": append.path,
			onClick: () => {
				openPath(append.path);
			}
		}
	}, h("span", { className: cx("tq-file-label") }, h("span", { className: cx("tq-file-name") }, t("queue.brief.append", {
		number: index + 1,
		stamp: append.stamp || append.file
	})), append.text?.trim() ? h("span", { className: cx("tq-file-excerpt") }, append.text.trim().split("\n").find((line) => line.trim() !== "")?.replace(/^#+\s*/, "").slice(0, 160)) : null), h("span", {
		className: cx("tq-tag"),
		"data-tq-delivered": append.delivered ? "true" : "false"
	}, t(append.delivered ? "queue.brief.delivered" : append.dropped || !live ? "queue.brief.undelivered" : "queue.brief.pending"))), h(Button, {
		plain: true,
		attrs: {
			className: cx("tq-link", "tq-file-full"),
			"data-tq-append-link": append.file,
			onClick: () => {
				openTextFile(append.path);
			}
		}
	}, t("queue.brief.openFull")), h("details", {
		className: cx("tq-fold"),
		"data-tq-append-full": append.file
	}, h("summary", { className: cx("tq-fold-summary") }, foldChevron(), h("span", { className: cx("tq-fold-label") }, t("queue.brief.appendFull"))), append.truncated ? h("div", { className: cx("tq-note") }, t("queue.brief.appendTruncated")) : null, append.text?.trim() ? h("pre", {
		className: cx("tq-log"),
		tabIndex: 0,
		role: "region",
		"aria-label": t("queue.brief.append", {
			number: index + 1,
			stamp: append.stamp || append.file
		})
	}, append.text) : null))));
}
function renderBriefText(task, brief, t) {
	if (brief === null || brief.text === "") return null;
	const kbOf = (bytes) => (bytes / 1024).toFixed(bytes < 10240 ? 1 : 0);
	return h("details", {
		className: cx("tq-fold"),
		key: "brief-text",
		"data-tq-brief-text": task.id
	}, h("summary", { className: cx("tq-fold-summary") }, foldChevron(), h("span", { className: cx("tq-fold-label") }, t("queue.brief.prompt", { kb: kbOf(brief.bytes) }))), h("pre", {
		className: cx("tq-log"),
		tabIndex: 0,
		role: "region",
		"aria-label": t("queue.brief.prompt", { kb: kbOf(brief.bytes) })
	}, brief.text));
}
function renderTimelineBlock(task, timeline, t) {
	if (timeline === null) return null;
	return h("div", {
		className: cx("tq-timeline"),
		key: "timeline",
		"data-tq-timeline": task.id
	}, h("div", { className: cx("tq-caption") }, t("queue.timeline.heading")), timeline === "older" ? h("div", { className: cx("tq-note") }, t("queue.timeline.older")) : [
		h("div", {
			className: cx("tq-note"),
			key: "source"
		}, t("queue.timeline.source")),
		timeline.log_missing ? h("div", {
			className: cx("tq-note"),
			key: "missing"
		}, t("queue.timeline.missing")) : null,
		timeline.omitted_bytes > 0 || timeline.omitted_events > 0 || timeline.audit_truncated ? h("div", {
			className: cx("tq-note"),
			key: "cut"
		}, t("queue.timeline.cut", {
			bytes: timeline.omitted_bytes,
			count: timeline.omitted_events
		})) : null,
		timeline.events.length === 0 ? h("div", {
			className: cx("tq-empty"),
			key: "empty"
		}, t("queue.timeline.empty")) : h("ol", { key: "events" }, ...timeline.events.map((event, index) => h("li", { key: index }, h("time", null, event.stamp), h("strong", null, t("queue.timeline." + event.kind)), event.text ? h("div", null, event.text) : null)))
	]);
}
function renderLogBlock(task, log, t) {
	if (log === null) return null;
	return h("pre", {
		className: cx("tq-log"),
		key: "log",
		"data-tq-log": task.id,
		tabIndex: 0,
		role: "region",
		"aria-label": t("queue.a.log")
	}, log.join("\n"));
}
function renderPickerBlock(task, picker, t, ui) {
	return h("div", {
		className: cx("tq-picker"),
		"data-tq-picker": task.id
	}, picker.allowed ? [
		h("label", {
			className: cx("tq-field"),
			key: "m"
		}, h("span", null, t("queue.d.model")), h("select", {
			value: picker.model,
			onChange: (event) => {
				const model = event.target.value;
				const efforts = picker.efforts[model] ?? [];
				ui.setPicker({
					...picker,
					model,
					effort: efforts.includes(picker.effort) ? picker.effort : ""
				});
			}
		}, picker.models.map((model) => h("option", {
			key: model,
			value: model
		}, _modelView(model).label + " (" + model + ")")))),
		h("label", {
			className: cx("tq-field"),
			key: "e"
		}, h("span", null, picker.flag), h("select", {
			value: picker.effort,
			disabled: (picker.efforts[picker.model] ?? []).length === 0,
			onChange: (event) => {
				ui.setPicker({
					...picker,
					effort: event.target.value
				});
			}
		}, [h("option", {
			key: "",
			value: ""
		}, t("queue.d.effortDefault")), ...(picker.efforts[picker.model] ?? []).map((effort) => h("option", {
			key: effort,
			value: effort
		}, effort))])),
		h("div", {
			className: cx("tq-picker-actions"),
			key: "save"
		}, actionPill("save", t("queue.a.save"), () => {
			ui.save(picker.model, picker.effort);
		}, { disabled: ui.busy }), actionPill("close", t("queue.a.close"), ui.close, { kind: "view" })),
		h("div", {
			className: cx("tq-caption"),
			key: "hint"
		}, t("queue.a.modelHint"))
	] : h("div", { className: cx("tq-note") }, picker.reason));
}
/** One field on the row grid: dt on the name's edge, dd over took…rest, its control in aside. */
function renderField(field) {
	return h(Field, {
		key: field.key,
		label: field.label,
		value: field.value,
		sub: field.sub,
		control: field.control,
		after: field.after,
		wide: field.wide,
		mono: field.mono,
		voice: field.voice,
		attrs: { "data-tq-field": field.key }
	});
}
/** A section: its caption (a heading for a screen reader's rotor) and its fields as one description list. */
function renderSection(id, title, body) {
	const present = body.filter((node) => node !== null && node !== void 0 && node !== false);
	if (present.length === 0) return null;
	return h("div", {
		className: cx("tq-d-sec"),
		key: id,
		"data-tq-section": id
	}, title === null ? null : h(SectionHeading, { title }), ...present);
}
function renderFields(fields) {
	const present = fields.filter((field) => field !== null && field.value != null && field.value !== "");
	return present.length === 0 ? null : h("dl", {
		className: cx("tq-d-fields"),
		key: "dl"
	}, ...present.map(renderField));
}
/**
* The detail layer one task row opens, laid over the list inside the same
* popover: the back bar stays put; everything else scrolls, in DETAIL_SECTIONS
* order. Dangerous writes confirm in place and say what they cost: cancelling
* a queued task is free; a running one loses the step in flight (its session
* can be resumed); a model change applies to the next attempt. The answer to
* a write lands in the layer's resident foot, in view wherever the reader
* scrolled to.
*/
function renderTaskDetail(found, t, now, ui, notice, extras = {}) {
	const { task, live } = found;
	const stamp = (ms) => ms == null ? null : resetStampOf(t, {
		resetAt: "",
		resetAtMs: ms
	}, now);
	const status = live ? _taskStatus(task, t, now, ui.windowsOf(task.agent)) : {
		tone: endedTone(task),
		text: executionText(task.state, t) + " · " + reportText(task.outcome, t, task.state)
	};
	const chip = live ? _taskState(task, t, now, ui.windowsOf(task.agent)).chip : _endedState(task.state, task.outcome, t);
	const cost = _costOf(task);
	const m = modelLine(task, live);
	const requested = task.modelRequested ?? "";
	const slot = _slotOf(task);
	const busy = ui.busy !== null;
	const reading = ui.readPending !== null;
	const running = live && (slot !== null || task.attempts > 0 && task.waiting !== "lock");
	const writable = ui.writable && live && !task.cancelling;
	const budgets = writable && !task.patrol;
	const old = (task.runnerApi ?? 1) < 3;
	const confirming = (action) => ui.confirm === action + ":" + task.id;
	const when = running ? t("queue.a.whenNext") : t("queue.a.whenNow");
	const confirmNote = (action, text) => !confirming(action) ? null : h("div", {
		className: cx("tq-note", "tq-warn", "tq-confirm"),
		role: "alert",
		"data-tq-confirm": task.id
	}, h("span", null, text), actionPill("dismiss-confirm", t("queue.a.dismissConfirm"), () => {
		ui.askConfirm(null);
	}, { kind: "view" }));
	const budget = (action, label, short, arg) => !budgets ? null : [actionPill(action, confirming(action) ? t("queue.a.confirm") : short, () => {
		if (confirming(action)) {
			ui.askConfirm(null);
			ui.act(action, task, arg);
		} else ui.askConfirm(action + ":" + task.id);
	}, {
		disabled: busy || old,
		armed: confirming(action),
		said: confirming(action) ? t("queue.a.confirmLabel", { label }) : label
	})];
	const place = live && task.waiting === "lock" && task.position ? t("queue.d.placeValue", {
		n: task.position,
		agent: task.agent
	}) : null;
	const placeSub = [task.protected ? t("queue.d.protected") : null, task.priority ? t("queue.d.priorityValue", { n: task.priority }) : null].filter((part) => part !== null).join(" · ");
	const reorder = writable && reorderable(task);
	const run = renderFields([
		m.model === "" ? null : {
			key: "model",
			label: t("queue.d.model"),
			value: h("span", null, _modelView(m.model).label + (m.effort ? " · " + m.effort : ""), m.fallback ? h("span", {
				className: cx("tq-mark"),
				"data-role": "fallback"
			}, renderRoleGlyph("fallback"), t("queue.d.fallbackFrom", { model: _modelView(requested).label })) : null),
			control: writable && (task.runnerApi ?? 2) >= 2 && !task.patrol ? [actionPill("model", ui.readPending === "choices" ? t("queue.a.reading") : t("queue.a.model"), () => {
				ui.openPicker(task);
			}, { disabled: busy || reading })] : null
		},
		place === null ? null : {
			key: "place",
			label: t("queue.d.place"),
			value: place,
			sub: placeSub,
			wide: true,
			control: !reorder ? null : [
				actionPill("top", t("queue.a.top"), () => {
					ui.act("priority", task, "top");
				}, { disabled: busy || task.position === 1 }),
				actionPill("up", t("queue.a.up"), () => {
					ui.act("priority", task, "up");
				}, { disabled: busy || task.position === 1 }),
				actionPill("down", t("queue.a.down"), () => {
					ui.act("priority", task, "down");
				}, { disabled: busy })
			]
		},
		live && (task.deadlineAtMs || budgets) ? {
			key: "deadline",
			label: t("queue.d.deadline"),
			value: stamp(task.deadlineAtMs) ?? t("queue.d.notRecorded"),
			control: budget("deadline", t("queue.a.deadline"), t("queue.a.deadlineShort"), "+2h"),
			after: confirmNote("deadline", t("queue.a.deadlineConfirm", { when }))
		} : null,
		task.maxAttempts != null || budgets ? {
			key: "retries",
			label: t("queue.d.retries"),
			value: task.maxAttempts == null ? t("queue.d.notRecorded") : t("queue.d.usedOf", {
				used: task.attempts,
				max: task.maxAttempts
			}),
			control: budget("attempts", t("queue.a.attempts"), t("queue.a.attemptsShort"), String((task.maxAttempts ?? 3) + 1)),
			after: confirmNote("attempts", t("queue.a.attemptsConfirm", { when }))
		} : null,
		task.quotaResumes != null || budgets ? {
			key: "resumes",
			label: t("queue.d.quotaResumes"),
			value: task.quotaResumes == null ? t("queue.d.notRecorded") : t("queue.d.usedOf", {
				used: task.quotaResumesUsed ?? 0,
				max: task.quotaResumes
			}),
			control: budget("resumes", t("queue.a.resumes"), t("queue.a.resumesShort"), String((task.quotaResumes ?? 3) + 1)),
			after: confirmNote("resumes", t("queue.a.resumesConfirm", { when }))
		} : null
	]);
	const budgetOld = budgets && old ? h("div", {
		className: cx("tq-note", "tq-d-note"),
		key: "old"
	}, t("queue.a.budgetOld", { api: task.runnerApi ?? 1 })) : null;
	const source = ui.sourceOf(task.agent);
	const windows = !live || source.row === void 0 ? null : renderRowDetail(source.row, t, now);
	const allowance = renderFields([
		{
			key: "agent",
			label: t("queue.d.agent"),
			value: h("span", { className: cx("tq-inline") }, renderAgentGlyph(task.agent, 12), _agentLabel(task.agent)),
			sub: slot === null ? null : source.lane?.max ? t("queue.d.slotOf", {
				slot: slot.slot,
				max: source.lane.max
			}) : t("queue.d.slotValue", { slot: slot.slot })
		},
		source.plan === null ? null : {
			key: "source",
			label: t("queue.d.source"),
			value: t(source.plan),
			sub: source.row?.note ?? null,
			voice: source.row?.note ? "warn" : void 0
		},
		windows === null ? null : {
			key: "windows",
			label: t("queue.d.windows"),
			value: h("div", { className: cx("pp-allowance", "tq-d-windows") }, windows)
		},
		!live || source.pool === void 0 ? null : {
			key: "pool",
			label: t("queue.d.pool"),
			value: source.pool === null ? t("panel.poolUnread") : t("panel.pool", {
				current: _modelView(source.pool.current).label,
				next: source.pool.next === "" ? "—" : _modelView(source.pool.next).label
			}) + (source.pool.fromOrder ? t("panel.poolOrder") : ""),
			sub: source.poolSize > 1 ? t("panel.poolSwap", { n: source.poolSize }) : null
		},
		live && source.quotaUntilMs ? {
			key: "quota",
			label: t("queue.d.quotaOut"),
			voice: "warn",
			value: t("queue.quotaHint", {
				time: stamp(source.quotaUntilMs) ?? "",
				by: source.quotaBy
			})
		} : null
	]);
	const took = live ? task.startedAtMs === null ? null : durationOf(t, now - task.startedAtMs) : task.startedAtMs !== null && task.updatedAtMs !== null ? durationOf(t, task.updatedAtMs - task.startedAtMs) : null;
	const time = renderFields([
		{
			key: "queued",
			label: t("queue.d.queued"),
			value: stamp(task.queuedAtMs)
		},
		live ? task.waitMs == null ? null : {
			key: "waited",
			label: t("queue.d.waited"),
			value: durationOf(t, task.waitMs)
		} : {
			key: "waited",
			label: t("queue.d.waited"),
			value: task.waitMs == null ? t("queue.waitUnknown") : durationOf(t, task.waitMs)
		},
		{
			key: "started",
			label: t("queue.d.started"),
			value: stamp(task.startedAtMs)
		},
		{
			key: "took",
			label: t(live ? "queue.d.elapsed" : "queue.d.took"),
			value: took
		},
		live ? {
			key: "wakes",
			label: t("queue.d.resumes"),
			value: stamp(task.wakeAtMs)
		} : null,
		live || task.updatedAtMs === null ? null : {
			key: "ended",
			label: t("queue.d.endedAt"),
			value: stamp(task.updatedAtMs) + " · " + agoOf(t, now - task.updatedAtMs)
		}
	]);
	const usage = renderFields([
		task.maxAttempts == null ? {
			key: "attempts",
			label: t("queue.d.attempts"),
			value: String(task.attempts)
		} : null,
		task.stalls ? {
			key: "stalls",
			label: t("queue.d.stalls"),
			value: t("queue.d.stallsValue", { n: task.stalls }),
			voice: "warn"
		} : null,
		cost === null ? null : {
			key: "cost",
			label: t("queue.d.cost"),
			value: cost.kind === "usd" ? "$" + (task.costUsd ?? "") : cost.kind === "free" ? t("queue.d.costFreeShort") : "—",
			sub: (cost.kind === "usd" ? t("queue.d.costEstimate") : cost.kind === "free" ? t("queue.d.costFree") : t("queue.d.costUnpriced")) + (live ? " · " + t("queue.d.costLive") : "")
		},
		task.tokensTotal == null ? null : (() => {
			const fmtOpt = (n) => n == null ? "—" : _fmtTokens(n);
			return {
				key: "tokens",
				label: t("queue.d.tokens"),
				value: t("queue.d.tokensTotal", { total: _fmtTokens(task.tokensTotal) }),
				sub: t("queue.d.tokensSplit", {
					in: fmtOpt(task.tokensIn),
					w: fmtOpt(task.tokensCacheW),
					r: fmtOpt(task.tokensCacheR),
					out: fmtOpt(task.tokensOut)
				})
			};
		})()
	]);
	const channels = notifyChannels(task);
	const notify = renderFields([{
		key: "notify",
		label: t("queue.d.notify"),
		value: channels.length === 0 ? t("queue.d.notifyNone") : h("span", { className: cx("tq-d-lines") }, channels.map((ch) => {
			const only = {
				...task,
				notify: [ch],
				notified: (task.notified ?? []).filter((c) => c === ch),
				notifyFailed: (task.notifyFailed ?? []).filter((c) => c === ch)
			};
			const said = t("queue.notify." + _notifyState(task, ch, live), { ch: t("queue.ch." + ch) });
			return h("span", {
				className: cx("tq-inline"),
				key: ch,
				"data-tq-channel": ch
			}, renderNotifyIcons(only, t, live), h("span", { "aria-hidden": "true" }, said));
		}))
	}]);
	const end = [];
	if (writable && running && task.session) end.push(actionPill("wrapup", t("queue.a.wrapup"), () => {
		ui.act("wrapup", task);
	}, {
		prominent: true,
		disabled: busy,
		title: t("queue.a.wrapupTitle")
	}));
	if (writable) end.push(actionPill("cancel", confirming("cancel") ? t("queue.a.cancelConfirm") : t("queue.a.cancel"), () => {
		if (confirming("cancel")) {
			ui.askConfirm(null);
			ui.act("cancel", task);
		} else ui.askConfirm("cancel:" + task.id);
	}, {
		prominent: true,
		disabled: busy,
		armed: confirming("cancel")
	}));
	if (ui.writable && !live && task.session && !(task.state === "ok" && (task.outcome === "DONE" || task.outcome === ""))) end.push(actionPill("retry", t("queue.a.retry"), () => {
		ui.act("retry", task);
	}, {
		prominent: true,
		variant: "primary",
		disabled: busy
	}));
	const cancelText = running ? t("queue.a.cancelRunning", { session: task.session || "—" }) : task.waiting === "quota" || task.waiting === "retry" ? t("queue.a.cancelSleeping") : t("queue.a.cancelQueued");
	const view = [actionPill("brief", ui.readPending === "brief" ? t("queue.a.reading") : t("queue.a.brief"), () => {
		ui.openBrief(task);
	}, {
		prominent: true,
		disabled: reading,
		title: t("queue.a.briefTitle")
	})];
	if (ui.writable) {
		view.push(actionPill("log", ui.readPending === "log" ? t("queue.a.reading") : t("queue.a.log"), () => {
			ui.loadLog(task);
		}, {
			prominent: true,
			disabled: reading
		}));
		view.push(actionPill("timeline", ui.readPending === "timeline" ? t("queue.a.reading") : t("queue.timeline.heading"), () => {
			ui.loadTimeline(task);
		}, {
			prominent: true,
			disabled: reading
		}));
	}
	const raw = renderFields([
		live && task.lastEvent ? {
			key: "latest",
			label: t("queue.d.latest"),
			value: task.lastEvent + (task.lastEventAtMs == null ? "" : " · " + stamp(task.lastEventAtMs)),
			mono: true
		} : null,
		{
			key: "runner",
			label: t("queue.d.runner"),
			value: live && (task.runnerApi ?? 2) < 2 ? t("queue.noRunnerApi") : task.runnerApi == null ? null : "api " + task.runnerApi,
			voice: live && (task.runnerApi ?? 2) < 2 ? "warn" : void 0
		},
		{
			key: "session",
			label: t("queue.d.session"),
			value: task.session || null,
			mono: true
		},
		{
			key: "id",
			label: t("queue.d.id"),
			value: task.id,
			mono: true,
			control: [actionPill("raw-log", t("queue.a.fullLog"), () => {
				ui.openFullLog(task);
			}, { title: t("queue.a.fullLogTitle") })]
		}
	]);
	const sections = {
		status: h("div", {
			className: cx("tq-d-sec", "tq-d-hero"),
			key: "status",
			"data-tq-section": "status"
		}, h(DetailTitle, {
			key: task.id,
			text: task.name,
			titleRef: extras.titleRef,
			moreLabel: t("workbench.title.more"),
			lessLabel: t("workbench.title.less")
		}), renderChip(chip, { slot: "status" }), status.text === chip.text || !live && task.state === "ok" && (task.outcome === "DONE" || task.outcome === "") ? null : h("div", {
			className: cx("tq-d-status"),
			"data-balance-state": status.tone,
			title: live ? void 0 : t("queue.statusLegend")
		}, status.text)),
		summary: live || !task.summary ? null : renderSection("summary", t("queue.d.summary"), [h(Card, { attrs: {
			className: cx("tq-d-summary"),
			key: "summary"
		} }, _cleanReport(task.summary) === "" ? h("p", { className: cx("wb-ov-note") }, t("queue.d.noSummary")) : _richText(_cleanReport(task.summary), "summary"), h("div", {
			className: cx("wb-card-foot"),
			key: "summary-log"
		}, actionPill("summary-log", t("queue.a.fullLog"), () => {
			ui.openFullLog(task);
		}, {
			kind: "view",
			title: t("queue.a.fullLogTitle")
		})))]),
		view: renderSection("view", null, [h("div", {
			className: cx("tq-actions"),
			key: "pills",
			role: "group",
			"aria-label": t("queue.a.viewGroup")
		}, ...view)]),
		run: renderSection("run", t("queue.d.sec.run"), [run, budgetOld]),
		allowance: renderSection("allowance", t("queue.d.sec.allowance"), [allowance]),
		time: renderSection("time", t("queue.d.sec.time"), [time]),
		usage: renderSection("usage", t("queue.d.sec.usage"), [usage]),
		notify: renderSection("notify", null, [notify]),
		end: renderSection("end", t(live ? "queue.d.sec.end" : "queue.d.sec.again"), end.length === 0 ? [] : [h("div", {
			className: cx("tq-actions"),
			key: "pills",
			role: "group",
			"aria-label": t(live ? "queue.d.sec.end" : "queue.d.sec.again")
		}, ...end), confirming("cancel") ? h("div", {
			className: cx("tq-note", "tq-warn", "tq-confirm"),
			key: "confirm",
			role: "alert",
			"data-tq-confirm": task.id
		}, h("span", null, cancelText), actionPill("dismiss-confirm", t("queue.a.dismissConfirm"), () => {
			ui.askConfirm(null);
		}, { kind: "view" })) : null]),
		raw: raw === null ? null : h("div", {
			className: cx("tq-d-sec"),
			key: "raw",
			"data-tq-section": "raw"
		}, renderFold("raw", t("queue.d.sec.raw"), [raw]))
	};
	return h("div", {
		className: cx("tq-detail"),
		"data-tq-detail": task.id,
		role: "group",
		"aria-label": task.name
	}, h("div", {
		className: cx("tq-scroll", "tq-d-scroll"),
		role: "region",
		"aria-label": t("queue.d.region", { name: task.name })
	}, extras.top ?? null, ...DETAIL_SECTIONS[live ? "live" : "ended"].map((id) => sections[id]), extras.bottom ?? null), h("div", {
		className: cx("tq-d-notice", notice !== null && (notice.ok ? "tq-ok" : "tq-bad")),
		role: "status",
		"data-tq-notice": notice === null ? void 0 : "true",
		"data-wb-toast": notice === null ? void 0 : notice.ok ? "ok" : "bad"
	}, notice === null ? null : notice.text));
}
/** What one action's answer says, in the reader's words (the ops entry's own message otherwise). */
function _describeAction(result, t) {
	let detail = {};
	try {
		detail = JSON.parse(result.detail || "{}");
	} catch {
		detail = {};
	}
	if (!result.ok) return t("queue.r.failed", { message: result.message || String(result.code) });
	switch (result.action) {
		case "cancel":
			if (detail.was === "queued") return t("queue.r.cancelledQueued");
			return detail.session ? t("queue.r.cancelledRunning", { resume: String(detail.resume ?? "") }) : t("queue.r.cancelledNoSession");
		case "priority": {
			const queue = Array.isArray(detail.queue) ? detail.queue : [];
			return detail.changed === false ? String(detail.message ?? "") : t("queue.r.priority", {
				n: String(detail.position ?? "—"),
				total: queue.length
			});
		}
		case "model": return t("queue.r.model", {
			model: String(detail.model_next ?? ""),
			effort: String(detail.effort_next || "—")
		});
		case "retry": return t("queue.r.retry", { id: String(detail.new_id ?? "") });
		case "wrapup": return t("queue.r.wrapup");
		default: return result.message;
	}
}
/** How long an in-place confirmation waits for its second tap. */
/** The width at which a 320px queue plus one readable detail column fits. */
const WORKBENCH_WIDE = "(min-width: 1200px)";
/** The detail layer's write confirmations (cancel, budgets) revert after 5s. */
const DETAIL_CONFIRM_MS = 5e3;
/** How long "刚刚更新" stays after a silent refresh. */
const WORKBENCH_UPDATED_MS = 1600;
/** Per-device group fold memory (the design review fixed this key). */
const WORKBENCH_GROUPS_KEY = "workbench.groups.v2";
/** Per-device provider pin: the reader's chosen first row in Providers. */
const WORKBENCH_PIN_KEY = "workbench.provider.pin.v1";
/** The alarm group is open until the reader folds it; the other two start closed. */
const WORKBENCH_GROUPS_DEFAULT = {
	stuck: true,
	pending: true,
	live: false
};
function readWorkbenchGroups() {
	const fallback = { ...WORKBENCH_GROUPS_DEFAULT };
	try {
		if (typeof window === "undefined" || window.localStorage === void 0) return fallback;
		const raw = window.localStorage.getItem(WORKBENCH_GROUPS_KEY);
		if (raw === null || raw === "") return fallback;
		const parsed = JSON.parse(raw);
		if (parsed === null || typeof parsed !== "object") return fallback;
		const value = parsed;
		return {
			stuck: typeof value.stuck === "boolean" ? value.stuck : WORKBENCH_GROUPS_DEFAULT.stuck,
			pending: typeof value.pending === "boolean" ? value.pending : WORKBENCH_GROUPS_DEFAULT.pending,
			live: typeof value.live === "boolean" ? value.live : WORKBENCH_GROUPS_DEFAULT.live
		};
	} catch {
		return fallback;
	}
}
function saveWorkbenchGroups(groups) {
	try {
		if (typeof window === "undefined" || window.localStorage === void 0) return;
		window.localStorage.setItem(WORKBENCH_GROUPS_KEY, JSON.stringify(groups));
	} catch {}
}
function readWorkbenchPin() {
	try {
		if (typeof window === "undefined" || window.localStorage === void 0) return null;
		const raw = window.localStorage.getItem(WORKBENCH_PIN_KEY);
		return raw === null || raw === "" ? null : raw;
	} catch {
		return null;
	}
}
function saveWorkbenchPin(provider) {
	try {
		if (typeof window === "undefined" || window.localStorage === void 0) return;
		if (provider === null) window.localStorage.removeItem(WORKBENCH_PIN_KEY);
		else window.localStorage.setItem(WORKBENCH_PIN_KEY, provider);
	} catch {}
}
function useMedia(query) {
	const read = () => typeof window !== "undefined" && typeof window.matchMedia === "function" ? window.matchMedia(query).matches : false;
	const [match, setMatch] = useState(read);
	useEffect(() => {
		if (typeof window === "undefined" || typeof window.matchMedia !== "function") return void 0;
		const mq = window.matchMedia(query);
		const onChange = () => {
			setMatch(mq.matches);
		};
		setMatch(mq.matches);
		if (typeof mq.addEventListener === "function") mq.addEventListener("change", onChange);
		else if (typeof mq.addListener === "function") mq.addListener(onChange);
		return () => {
			if (typeof mq.removeEventListener === "function") mq.removeEventListener("change", onChange);
			else if (typeof mq.removeListener === "function") mq.removeListener(onChange);
		};
	}, [query]);
	return match;
}
/** Local HH:MM for the header's patrol stamp and the recorded-at line. */
function hhmmOf(ms) {
	if (ms === null || !Number.isFinite(ms)) return "—";
	const d = new Date(ms);
	return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
}
/** The patrol's latest round end, else its progress stamp; null when neither is known. */
function lastPatrolAt(result) {
	const stamp = result?.patrol?.rounds?.[0]?.endedAt ?? "";
	if (stamp !== "") {
		const parsed = new Date(stamp.replace(" ", "T")).getTime();
		if (Number.isFinite(parsed)) return parsed;
	}
	const fallback = result?.patrol?.progress?.issuesAt ?? "";
	const parsed = fallback === "" ? NaN : new Date(fallback).getTime();
	return Number.isFinite(parsed) ? parsed : null;
}
function renderWorkbenchGlyph(size = 16) {
	return h("svg", {
		width: size,
		height: size,
		viewBox: "0 0 16 16",
		fill: "none",
		"aria-hidden": "true",
		stroke: "currentColor",
		strokeWidth: 1.35,
		strokeLinecap: "round",
		strokeLinejoin: "round"
	}, h("path", { d: "M2.2 9.2h3l1 1.6h3.6l1-1.6h3" }), h("path", { d: "M3.1 3.4h9.8l1.2 5.8v2.9a1 1 0 0 1-1 1H2.9a1 1 0 0 1-1-1V9.2z" }));
}
function renderWorkbenchChevron(size = 12, className) {
	return h("svg", {
		className: className === void 0 ? void 0 : cx(className),
		width: size,
		height: size,
		viewBox: "0 0 12 12",
		"aria-hidden": "true"
	}, h("path", {
		d: "M4.5 2.5L8 6l-3.5 3.5",
		stroke: "currentColor",
		strokeWidth: 1.4,
		fill: "none",
		strokeLinecap: "round",
		strokeLinejoin: "round"
	}));
}
/** The stuck group's warning glyph: the red text alone should not carry the alarm. */
function renderWorkbenchAlert(size = 12) {
	return h("svg", {
		width: size,
		height: size,
		viewBox: "0 0 12 12",
		"aria-hidden": "true",
		className: cx("wb-group-alert")
	}, h("path", {
		d: "M6 1.5 11 10.5H1z",
		fill: "none",
		stroke: "currentColor",
		strokeWidth: 1.2,
		strokeLinejoin: "round"
	}), h("path", {
		d: "M6 4.4v2.8M6 8.9v.1",
		stroke: "currentColor",
		strokeWidth: 1.3,
		strokeLinecap: "round"
	}));
}
/** The one group header the queue's three sections share: label, count, chevron. */
function WorkbenchGroupHeader(props) {
	const summary = props.tone === "danger" ? h("span", { className: cx("wb-group-summary-inner") }, renderWorkbenchAlert(), props.summary) : props.summary;
	return h(SectionHeader, {
		title: props.label,
		summary,
		tone: props.tone,
		chevron: renderWorkbenchChevron(),
		attrs: {
			"data-wb-group-button": props.id,
			"aria-expanded": props.open,
			"aria-controls": props.bodyId,
			ref: props.buttonRef,
			onClick: props.onToggle
		}
	});
}
/**
* A full-width entry that opens a detail layer. It looks like the fold headers
* but is navigation, not disclosure: no aria-expanded and no aria-controls,
* because the page it opens is a sibling view, not a body under this button.
*/
function WorkbenchEntryHeader(props) {
	return h(SectionHeader, {
		title: props.label,
		summary: props.summary,
		chevron: "›",
		attrs: {
			"data-wb-group-button": props.id,
			ref: props.buttonRef,
			onClick: props.onOpen
		}
	});
}
function WorkbenchIcon(props) {
	const queue = useTaskQueue(props);
	const balances = useProviderReadings(props, "workbench-icon", false);
	const tasks = queue.data.result?.pending ?? [];
	const view = tasks.length === 0 ? null : signalView(tasks, props.t, Date.now());
	const alerts = providerAlerts(balances.rows);
	const alertNames = alerts.map((row) => row.label).join(", ");
	const alertCount = alerts.length === 0 ? "" : alerts.length === 1 ? props.t("workbench.provider.alertCountOne") : props.t("workbench.provider.alertCount", { n: alerts.length });
	const alertLabel = alertNames === "" ? null : props.t("workbench.provider.alertAria", { names: alertNames });
	const iconRef = useRef(null);
	const label = view?.aria ?? props.t("signal.icon");
	const spoken = alertLabel === null ? label : label + " · " + alertLabel;
	useEffect(() => {
		const button = iconRef.current?.closest("button");
		if (typeof HTMLElement === "undefined" || !(button instanceof HTMLElement)) return void 0;
		const previous = button.getAttribute("aria-label");
		const title = button.querySelector("[class*=\"panelTitle\"]");
		const previousText = title?.textContent ?? null;
		const updateRail = () => {
			const width = button.getBoundingClientRect().width;
			if (width > 0 && width < 60) button.setAttribute("data-wb-rail", "true");
			else button.removeAttribute("data-wb-rail");
		};
		updateRail();
		const railFrame = typeof window !== "undefined" && typeof window.requestAnimationFrame === "function" ? window.requestAnimationFrame(updateRail) : null;
		if (typeof window !== "undefined") window.addEventListener("resize", updateRail);
		const railObserver = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(updateRail);
		railObserver?.observe(button);
		button.setAttribute("aria-label", spoken);
		button.setAttribute("title", spoken);
		if (title !== null) title.textContent = alertCount === "" ? previousText ?? title.textContent : props.t("workbench.labelAlert", { alerts: alertCount });
		return () => {
			if (previous === null) button.removeAttribute("aria-label");
			else button.setAttribute("aria-label", previous);
			button.removeAttribute("title");
			button.removeAttribute("data-wb-rail");
			if (title !== null && previousText !== null) title.textContent = previousText;
			if (typeof window !== "undefined") window.removeEventListener("resize", updateRail);
			railObserver?.disconnect();
			if (railFrame !== null && typeof window !== "undefined") window.cancelAnimationFrame(railFrame);
		};
	}, [
		spoken,
		alertCount,
		alertNames
	]);
	return h("span", {
		className: cx("wb-icon", props.active && "wb-icon-on"),
		"data-wb-icon": "true",
		...alertNames === "" ? {} : { "data-wb-provider-alert": alertNames },
		ref: iconRef,
		onClick: (event) => {
			const button = event.currentTarget.closest("button");
			props.rememberTrigger(button instanceof HTMLElement ? button : null);
		}
	}, renderWorkbenchGlyph(props.size), alertNames === "" ? null : h("span", {
		className: cx("wb-rail-alert"),
		"data-wb-rail-alert": "true",
		"aria-hidden": "true",
		title: alertLabel ?? ""
	}, "!"));
}
/** One queue row: title, NEEDS first sentence, wait. No icon, no dot, no pill. */
function WorkbenchRow(props) {
	const { task, t } = props;
	const said = firstSentence(task.needs ?? "").trim();
	const sub = /^(?:none|no|n\/a|—|–|-|无|暂无|没有)$/i.test(said) ? "" : said;
	return h(Row, {
		selected: props.selected,
		attrs: {
			ref: props.buttonRef,
			"data-wb-task": task.id,
			"data-wb-row-solo": sub === "" ? "true" : void 0,
			"aria-label": t("workbench.rowAria", {
				title: taskTitle(task),
				time: waitSpoken(waitedOf(task, props.now), t)
			}),
			onClick: props.onOpen,
			onKeyDown: (event) => {
				if (event.key === "Enter" || event.key === " ") {
					event.preventDefault();
					event.stopPropagation();
					props.onOpen();
					return;
				}
				if (event.key === "ArrowDown" || event.key === "ArrowUp") {
					event.preventDefault();
					event.stopPropagation();
					props.onMove(event.key === "ArrowDown" ? 1 : -1);
				}
			}
		}
	}, h("span", { className: cx("wb-row-main") }, h("span", { className: cx("wb-row-title") }, taskTitle(task)), sub === "" ? null : h("span", { className: cx("wb-row-sub") }, sub)), h("span", { className: cx("wb-row-age") }, waitShort(waitedOf(task, props.now))));
}
/**
* One provider in the Providers segment: a two-line, always-visible data row
* (72px, the task row's rhythm). Line 1 is the state dot, name and used %, with
* the week share muted on the right; line 2 is the window end and, for money
* providers, the balance/credit split. A 3px bar at the bottom uses the same
* state predicate as the drawer dot.
*/
function WorkbenchProviderRow(props) {
	const { row, t, detailRow, pinned } = props;
	const snapshot = detailRow?.result.snapshot ?? null;
	const money = snapshot?.unit === "money";
	const free = row.state === "free";
	const unknown = row.state === "unknown";
	const state = row.state;
	state === "stale" ? t("balance.staleShort") : t("workbench.provider.state." + state);
	const left = free ? t("workbench.provider.noWindow") : unknown ? t("workbench.provider.state.unknown") : money ? "" : row.reset === null ? "—" : t("workbench.provider.to", { time: [row.reset.date, row.reset.detail].filter((part) => part !== "").join(" ") });
	const credit = money && Number(snapshot?.grantedBalance) > 0 ? t("workbench.provider.credit", { amount: (snapshot?.currency === "CNY" ? "¥" : "$") + snapshot?.grantedBalance }) : null;
	const right = money && !free && !unknown ? [t("workbench.provider.balance", { amount: row.primary }), credit].filter((part) => part !== null).join(" · ") : null;
	return h("div", {
		className: cx("wb-prov", "wb-prov-" + state),
		role: "listitem",
		"data-wb-provider": row.key,
		"data-wb-provider-signal": row.signal,
		"data-wb-provider-state": state,
		"data-wb-tone": row.tone,
		"aria-label": row.aria,
		title: row.title === "" ? void 0 : row.title
	}, h("div", { className: cx("wb-prov-line") }, h("span", {
		className: cx("wb-prov-glyph"),
		"data-pp-provider": row.provider ?? row.agent ?? "",
		"aria-hidden": "true"
	}, renderSourceGlyph(row.source)), h("span", { className: cx("wb-prov-name") }, row.label), h("span", { className: cx("wb-prov-metrics") }, row.primary === "" ? null : h("span", {
		className: cx("wb-prov-primary"),
		"data-wb-tone": row.primaryTone
	}, row.primary), row.secondary === null ? null : h("span", {
		className: cx("wb-prov-secondary"),
		"data-wb-tone": row.secondaryTone
	}, row.secondary)), h("button", {
		type: "button",
		className: cx("wb-prov-pin", pinned && "wb-prov-pin-on"),
		"data-wb-provider-pin": row.key,
		"aria-pressed": pinned,
		"aria-label": t(pinned ? "workbench.provider.unpin" : "workbench.provider.pin", { name: row.label }),
		title: t(pinned ? "workbench.provider.unpin" : "workbench.provider.pin", { name: row.label }),
		onClick: () => {
			props.onPin();
		}
	}, h("span", { "aria-hidden": "true" }, pinned ? "★" : "☆"))), h("div", { className: cx("wb-prov-meta") }, h("span", { className: cx("wb-prov-left") }, state === "stale" && row.chip !== null ? h("span", { className: cx("wb-prov-stale") }, row.chip.text) : null, left), right === null ? null : h("span", { className: cx("wb-prov-right") }, right)), row.bar === null ? null : h("div", {
		className: cx("wb-prov-track"),
		"data-wb-provider-bar": row.bar.state,
		"aria-hidden": "true"
	}, h("span", {
		className: cx("wb-prov-fill"),
		"data-wb-provider-fill": String(row.bar.pct),
		"data-role": row.bar.state,
		style: { width: row.bar.pct + "%" }
	})), row.note === null ? null : h("div", {
		className: cx("wb-prov-note"),
		"data-wb-provider-note": state
	}, row.note));
}
/** The focus view's body, shared by the phone page and the desktop right column. */
function WorkbenchDetail(props) {
	return h("div", {
		className: cx("wb-detail"),
		"data-wb-detail": props.task.id
	}, h("div", { className: cx("wb-detail-tq", "pbc", "tqf") }, renderTaskDetail({
		task: props.task,
		live: props.live
	}, props.t, props.now, props.ui, props.notice, { titleRef: props.titleRef })));
}
function WorkbenchPage(props) {
	const { t } = props;
	const queue = useTaskQueue(props);
	const [nav, setNav] = useState(initialWorkbenchState);
	const tab = nav.tab;
	const view = nav.phase;
	const selected = nav.taskId;
	const navigate = (action) => {
		setNav((current) => reduceWorkbench(current, action, { strict: typeof globalThis !== "undefined" && globalThis.__CLAWOCK_WORKBENCH_STRICT__ === true }));
	};
	const showToast = (toast) => {
		navigate({
			type: "TOAST",
			ok: toast.ok,
			text: toast.text
		});
	};
	const clearToast = () => {
		if (nav.toast !== null) navigate({ type: "DISMISS_TOAST" });
	};
	const closeSheet = () => {
		const kind = nav.sheet;
		navigate({ type: "CLOSE_SHEET" });
		if (kind === "picker") setPicker(null);
		else if (kind === "log") setLog(null);
		else if (kind === "timeline") setTimeline(null);
		else if (kind === "brief") setBrief(null);
	};
	const notice = nav.toast;
	const [snapshot, setSnapshot] = useState(null);
	const [groups, setGroups] = useState(readWorkbenchGroups);
	const [showAll, setShowAll] = useState({});
	const [groupBy, setGroupBy] = useState("status");
	const [sourceOpen, setSourceOpen] = useState({});
	const [pinnedProvider, setPinnedProvider] = useState(readWorkbenchPin);
	const [updated, setUpdated] = useState(false);
	const [busy, setBusy] = useState(null);
	const [confirm, setConfirm] = useState(null);
	const [picker, setPicker] = useState(null);
	const [log, setLog] = useState(null);
	const [logNote, setLogNote] = useState(null);
	const [timeline, setTimeline] = useState(null);
	const [brief, setBrief] = useState(null);
	const [readPending, setReadPending] = useState(null);
	const desktop = useMedia(WORKBENCH_WIDE);
	const narrow = useMedia("(max-width: 359px)");
	const subs = workbenchSubscriptions(nav);
	const balances = useProviderReadings(props, "workbench-page", subs.balances);
	const stats = useTaskStats(props, subs.stats);
	const titleRef = useRef(null);
	const patrolBackRef = useRef(null);
	const statsBackRef = useRef(null);
	const historyBackRef = useRef(null);
	const patrolOpenerRef = useRef(null);
	const statsOpenerRef = useRef(null);
	const historyOpenerRef = useRef(null);
	const queueScroll = useRef(0);
	useRef(nav);
	const rowRefs = useRef(/* @__PURE__ */ new Map());
	const groupRefs = useRef(/* @__PURE__ */ new Map());
	const openedInitial = useRef(false);
	const hasStoredFold = useRef((() => {
		try {
			return typeof window !== "undefined" && window.localStorage !== void 0 && window.localStorage.getItem(WORKBENCH_GROUPS_KEY) !== null;
		} catch {
			return false;
		}
	})());
	const narrowSettled = useRef(false);
	const tabRefs = useRef(/* @__PURE__ */ new Map());
	const updatedTimer = useRef(null);
	const detailRequest = useRef(0);
	const activeDetail = useRef(null);
	const groupId = useId();
	const now = Date.now();
	const result = queue.data.result;
	const pending = (result?.pending ?? []).filter((task) => {
		const at = task.finishedAtMs ?? task.updatedAtMs;
		return at == null || now - at <= 6048e5;
	});
	const counts = workbenchCounts(pending, now);
	const split = splitPending(pending);
	const live = (result?.active ?? []).filter((task) => !task.patrol);
	const sources = _panelSources(balances.data.result?.providers ?? [], result);
	const rowMap = new Map(balances.rows.map((row) => [row.provider, row]));
	const providerRows = providerRowsView(sources, rowMap, result, t, now);
	const providers = pinnedProvider === null ? providerRows : [...providerRows.filter((row) => row.key === pinnedProvider), ...providerRows.filter((row) => row.key !== pinnedProvider)];
	const alerts = providerAlerts(balances.rows);
	const alertNames = alerts.map((row) => row.label).join(", ");
	const statsData = stats.data === null ? null : statsView(stats.data, t);
	const patrol = result === null ? null : patrolSection(result, t, now);
	const lastPatrolRound = result?.patrol.rounds?.[0] ?? null;
	const lastPatrolView = patrol?.rounds?.[0] ?? null;
	const lastPatrolTime = hhmmOf(lastPatrolAt(result));
	const lastPatrolTook = lastPatrolRound?.seconds == null ? "" : waitShort(lastPatrolRound.seconds * 1e3);
	const patrolSummary = lastPatrolRound === null ? t("workbench.overview.noPatrol", { time: hhmmOf(result?.patrol.untilMs ?? null) }) : lastPatrolTime + (lastPatrolTook === "" ? "" : " · " + lastPatrolTook) + (lastPatrolView?.state == null ? "" : " · " + lastPatrolView.state.text);
	const panelId = groupId + "-panel";
	const tabId = (id) => groupId + "-tab-" + id;
	const capRows = narrow ? 4 : 6;
	const maxOpen = narrow ? 1 : 2;
	const rowsOf = (id) => id === "stuck" ? split.stuck : id === "pending" ? split.review : live;
	const visibleRows = (id) => {
		const rows = rowsOf(id);
		return showAll[id] === true ? rows : rows.slice(0, capRows);
	};
	const rendered = [
		...groups.stuck ? visibleRows("stuck") : [],
		...groups.pending ? visibleRows("pending") : [],
		...groups.live ? visibleRows("live") : []
	];
	const shown = selected === null ? null : pending.find((task) => task.id === selected) ?? snapshot;
	const patrolAt = lastPatrolAt(result);
	const stamp = hhmmOf(patrolAt);
	const overviewOpenValues = ((result?.patrol?.progress ?? null)?.areas ?? []).map((area) => {
		const value = area.open;
		return value === null || value === void 0 || value === "" || !Number.isFinite(Number(value)) ? null : Number(value);
	});
	const overviewOpen = overviewOpenValues.length > 0 && overviewOpenValues.every((value) => value !== null) ? overviewOpenValues.reduce((sum, value) => sum + (value ?? 0), 0) : null;
	const firstRendered = rendered[0]?.id ?? null;
	useEffect(() => {
		if (openedInitial.current) return;
		if (hasStoredFold.current) {
			openedInitial.current = true;
			return;
		}
		if (pending.length === 0 && live.length === 0) return;
		if (groups.stuck && split.stuck.length > 0 || groups.pending && split.review.length > 0 || groups.live && live.length > 0) {
			openedInitial.current = true;
			return;
		}
		openedInitial.current = true;
		const first = split.stuck.length > 0 ? "stuck" : split.review.length > 0 ? "pending" : "live";
		const next = {
			stuck: first === "stuck",
			pending: first === "pending",
			live: first === "live"
		};
		setGroups(next);
		saveWorkbenchGroups(next);
	}, [
		pending.length,
		live.length,
		groups.stuck,
		groups.pending,
		groups.live
	]);
	useEffect(() => {
		if (!narrow || narrowSettled.current) return;
		if (pending.length === 0 && live.length === 0) return;
		narrowSettled.current = true;
		if ([
			"stuck",
			"pending",
			"live"
		].filter((group) => groups[group]).length <= 1) return;
		const keep = split.stuck.length > 0 ? "stuck" : split.review.length > 0 ? "pending" : "live";
		const next = {
			stuck: keep === "stuck",
			pending: keep === "pending",
			live: keep === "live"
		};
		setGroups(next);
		saveWorkbenchGroups(next);
	}, [
		narrow,
		pending.length,
		live.length,
		groups.stuck,
		groups.pending,
		groups.live
	]);
	useEffect(() => {
		if (!desktop || selected !== null || rendered.length === 0) return;
		navigate({
			type: "SELECT_TASK",
			id: rendered[0].id
		});
		setSnapshot(rendered[0]);
	}, [
		desktop,
		selected,
		firstRendered
	]);
	const previousNav = useRef(nav);
	useEffect(() => {
		const previous = previousNav.current;
		if (previous === nav) return;
		previousNav.current = nav;
		if (typeof document === "undefined") return;
		const effects = effectsFor(previous, nav);
		if (effects.length === 0) return;
		const later = (read, ms = 0) => {
			setTimeout(() => {
				read()?.focus({ preventScroll: true });
			}, ms);
		};
		const scroller = () => document.querySelector("[data-wb-scroll]");
		for (const effect of effects) switch (effect) {
			case "focus:task-title":
				if (!desktop) later(() => titleRef.current);
				break;
			case "focus:patrol-back":
				later(() => patrolBackRef.current);
				break;
			case "focus:stats-back":
				later(() => statsBackRef.current);
				break;
			case "focus:history-back":
				if (!effects.includes("focus:history-row")) later(() => historyBackRef.current);
				break;
			case "focus:task-row":
				if (nav.phase === "queue") later(() => nav.taskId === null ? null : rowRefs.current.get(nav.taskId) ?? null);
				break;
			case "focus:history-row":
				later(() => nav.taskId === null ? null : document.querySelector("[data-wb-history=\"" + CSS.escape(nav.taskId) + "\"]"), 20);
				break;
			case "focus:overview-entry": {
				const phase = previous.phase;
				if (phase === "patrol" || phase === "stats" || phase === "history") later(() => document.querySelector("[data-wb-group-button=\"overview-" + phase + "\"]"));
				break;
			}
			case "focus:sheet-close":
				later(() => document.querySelector("[data-wb-sheet-back]"));
				break;
			case "focus:sheet-trigger": {
				const key = previous.sheet === "picker" ? "model" : previous.sheet;
				if (key !== null) later(() => document.querySelector("[data-tq-action=\"" + key + "\"]"));
				break;
			}
			case "scroll:layer-top":
				if (nav.phase !== "queue") {
					const element = scroller();
					if (element !== null) element.scrollTop = 0;
				}
				break;
			case "scroll:queue-restore": if (nav.phase === "queue") {
				const element = scroller();
				if (element !== null) element.scrollTop = queueScroll.current;
			}
		}
	}, [
		nav.phase,
		nav.tab,
		nav.taskId,
		nav.sheet,
		nav.origin,
		desktop
	]);
	useEffect(() => {
		if (confirm === null) return void 0;
		const timer = setTimeout(() => {
			setConfirm(null);
		}, DETAIL_CONFIRM_MS);
		return () => clearTimeout(timer);
	}, [confirm]);
	useEffect(() => () => {
		if (updatedTimer.current !== null) clearTimeout(updatedTimer.current);
	}, []);
	const focusGroup = (id) => {
		const focus = () => {
			groupRefs.current.get(id)?.focus({ preventScroll: true });
		};
		if (typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(focus);
		else focus();
	};
	const scrollerOf = (element) => element === null ? null : element.closest("[data-wb-scroll]");
	const contentTop = (header, scroller) => header.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop;
	const toggleGroup = (id) => {
		const header = groupRefs.current.get(id) ?? null;
		const scroller = scrollerOf(header);
		const closing = groups[id];
		let before = null;
		if (closing && header !== null && scroller !== null) before = contentTop(header, scroller);
		let next = {
			...groups,
			[id]: !groups[id]
		};
		if (!closing) {
			const others = [
				"stuck",
				"pending",
				"live"
			].filter((group) => group !== id && next[group]);
			if (others.length >= maxOpen) for (const group of others.slice(0, others.length - (maxOpen - 1))) next = {
				...next,
				[group]: false
			};
		} else setShowAll((current) => ({
			...current,
			[id]: false
		}));
		setGroups(next);
		saveWorkbenchGroups(next);
		focusGroup(id);
		if (closing && before !== null && header !== null && scroller !== null) {
			const at = before;
			setTimeout(() => {
				const nowTop = contentTop(header, scroller);
				scroller.scrollTop += nowTop - at;
			}, 220);
			return;
		}
		if (!closing && header !== null && scroller !== null && typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(() => {
			const hb = header.getBoundingClientRect();
			const sb = scroller.getBoundingClientRect();
			if (hb.bottom > sb.bottom) header.scrollIntoView({ block: "start" });
		});
	};
	const selectTab = (id) => {
		if (id === tab) return;
		navigate({
			type: "TAB",
			tab: id
		});
		if (typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(() => {
			tabRefs.current.get(id)?.focus({ preventScroll: true });
		});
	};
	const onTabKey = (event, id) => {
		const order = [
			"tasks",
			"providers",
			"overview"
		];
		const at = order.indexOf(id);
		let next = null;
		if (event.key === "ArrowLeft" || event.key === "ArrowUp") next = order[(at + order.length - 1) % order.length];
		if (event.key === "ArrowRight" || event.key === "ArrowDown") next = order[(at + 1) % order.length];
		if (event.key === "Home") next = order[0];
		if (event.key === "End") next = order[order.length - 1];
		if (next === null) return;
		event.preventDefault();
		selectTab(next);
	};
	const choose = (task, mode = "open") => {
		detailRequest.current += 1;
		activeDetail.current = task.id;
		if (mode === "select") navigate({
			type: "SELECT_TASK",
			id: task.id
		});
		else navigate({
			type: "OPEN_TASK",
			id: task.id,
			mobile: !desktop,
			from: nav.phase === "history" ? "history" : "tasks"
		});
		setSnapshot(task);
		if (nav.toast !== null) navigate({ type: "DISMISS_TOAST" });
		setPicker(null);
		setLog(null);
		setLogNote(null);
		setTimeline(null);
		setBrief(null);
		setReadPending(null);
		setConfirm(null);
	};
	const open = (task) => {
		choose(task);
	};
	const openPatrol = () => {
		navigate({ type: "OPEN_PATROL" });
	};
	const openStats = () => {
		navigate({ type: "OPEN_STATS" });
	};
	const openHistory = () => {
		navigate({ type: "OPEN_HISTORY" });
	};
	const closePatrol = () => {
		navigate({ type: "BACK" });
	};
	const back = () => {
		navigate({ type: "BACK" });
		detailRequest.current += 1;
		activeDetail.current = null;
		setPicker(null);
		setLog(null);
		setLogNote(null);
		setTimeline(null);
		setBrief(null);
		setReadPending(null);
		setConfirm(null);
	};
	const move = (from, delta) => {
		const index = rendered.findIndex((task) => task.id === from.id);
		if (index < 0) return;
		const next = rendered[Math.max(0, Math.min(rendered.length - 1, index + delta))];
		if (next === void 0) return;
		choose(next, "select");
		const element = rowRefs.current.get(next.id);
		if (element !== void 0) element.focus();
	};
	useEffect(() => {
		const typing = (target) => target instanceof HTMLElement && target.closest("input, textarea, select, [contenteditable=\"\"], [contenteditable=true]") !== null;
		const onKey = (event) => {
			const root = document.querySelector("[data-wb]");
			if (root === null || root.getClientRects().length === 0) return;
			if (event.key === "Escape") {
				if (nav.sheet !== null) {
					event.preventDefault();
					closeSheet();
					return;
				}
				if (view === "patrol" || view === "stats" || view === "history") {
					event.preventDefault();
					closePatrol();
					return;
				}
				if (!desktop && view === "focus") {
					event.preventDefault();
					back();
					return;
				}
				const focused = (event.target instanceof HTMLElement ? event.target.closest("[data-wb-group]") : null)?.getAttribute("data-wb-group");
				if (focused !== "stuck" && focused !== "pending" && focused !== "live") return;
				if (!groups[focused]) return;
				event.preventDefault();
				toggleGroup(focused);
				return;
			}
			if (nav.sheet !== null || !desktop || tab !== "tasks" || typing(event.target)) return;
			if (event.key === "ArrowDown" || event.key === "ArrowUp") {
				const index = rendered.findIndex((task) => task.id === selected);
				const delta = event.key === "ArrowDown" ? 1 : -1;
				const next = index < 0 ? delta > 0 ? rendered[0] : rendered[rendered.length - 1] : rendered[Math.max(0, Math.min(rendered.length - 1, index + delta))];
				if (next === void 0) return;
				event.preventDefault();
				choose(next);
				rowRefs.current.get(next.id)?.focus();
				return;
			}
			if (event.key === "Enter" && shown !== null) {
				const target = event.target;
				if (target instanceof HTMLElement && target.closest("button, a")) return;
				event.preventDefault();
				titleRef.current?.focus({ preventScroll: true });
			}
		};
		if (typeof window === "undefined" || typeof window.addEventListener !== "function") return void 0;
		window.addEventListener("keydown", onKey);
		return () => {
			window.removeEventListener("keydown", onKey);
		};
	}, [
		desktop,
		view,
		selected,
		rendered,
		shown,
		groups,
		tab,
		nav.sheet
	]);
	const refresh = () => {
		setUpdated(false);
		const done = () => {
			setUpdated(true);
			if (updatedTimer.current !== null) clearTimeout(updatedTimer.current);
			updatedTimer.current = setTimeout(() => {
				setUpdated(false);
			}, WORKBENCH_UPDATED_MS);
		};
		if (tab === "providers") balances.refresh();
		else queue.refresh();
		setTimeout(done, 350);
	};
	const needsHost = (answer) => !answer.ok && /unknown action/.test(answer.message);
	const runAction = props.runQueueAction;
	const writable = runAction !== void 0 && result?.ops?.available === true;
	const queueAct = (action, task, arg = "") => {
		if (runAction === void 0 || busy !== null) return;
		setBusy(action + ":" + task.id);
		clearToast();
		runAction(action, task.id, arg).then((answer) => {
			setBusy(null);
			showToast({
				ok: answer.ok,
				text: needsHost(answer) ? t("queue.r.needsHost") : _describeAction(answer, t)
			});
			queue.refresh();
		}, (error) => {
			setBusy(null);
			showToast({
				ok: false,
				text: t("queue.r.failed", { message: error instanceof Error ? error.message : String(error) })
			});
		});
	};
	const openTextFile = (path) => {
		if (typeof window === "undefined") return;
		const win = window.open("", "_blank");
		if (win !== null) win.opener = null;
		_readUtf8(path).then((text) => {
			const href = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
			if (win !== null) win.location.href = href;
			else window.open(href, "_blank");
			setTimeout(() => URL.revokeObjectURL(href), 6e4);
		}, () => {
			if (win !== null) win.close();
		});
	};
	const openPath = (path) => {
		const opened = props.openFile === void 0 ? {
			ok: false,
			reason: "no-service"
		} : props.openFile(path);
		const file = path.slice(path.lastIndexOf("/") + 1);
		showToast(opened.ok ? {
			ok: true,
			text: t("queue.brief.opened", { file })
		} : {
			ok: false,
			text: opened.reason === "no-session" ? t("queue.brief.noSession", { path }) : opened.reason === "no-service" ? t("queue.brief.noService", { path }) : t("queue.brief.failed", {
				message: opened.message ?? "",
				path
			})
		});
	};
	const openBrief = (task) => {
		const logDir = result?.logDir;
		const fallback = logDir ? logDir.replace(/\/+$/, "") + "/" + task.id + "/prompt.md" : null;
		setConfirm(null);
		const noDir = () => {
			showToast({
				ok: false,
				text: t("queue.brief.noDir")
			});
		};
		if (runAction === void 0) {
			if (fallback === null) {
				noDir();
				return;
			}
			setBrief({
				id: task.id,
				path: fallback,
				bytes: 0,
				truncated: false,
				appends: [],
				needsHost: true,
				text: ""
			});
			navigate({
				type: "OPEN_SHEET",
				sheet: "brief"
			});
			return;
		}
		const request = detailRequest.current;
		setReadPending("brief");
		runAction("brief", task.id, "").then((answer) => {
			if (request !== detailRequest.current || activeDetail.current !== task.id) return;
			setReadPending(null);
			let detail = {};
			try {
				detail = JSON.parse(answer.detail || "{}");
			} catch {
				detail = {};
			}
			if (!answer.ok && !needsHost(answer)) {
				showToast({
					ok: false,
					text: t("queue.a.readFailed", { message: answer.message })
				});
				return;
			}
			const path = (answer.ok ? detail.path : void 0) ?? fallback;
			if (path === null) {
				noDir();
				return;
			}
			const view = answer.ok ? {
				id: task.id,
				path,
				bytes: detail.brief_bytes ?? 0,
				truncated: detail.truncated === true,
				appends: detail.appends ?? [],
				needsHost: false,
				text: detail.brief ?? ""
			} : {
				id: task.id,
				path,
				bytes: 0,
				truncated: false,
				appends: [],
				needsHost: true,
				text: ""
			};
			setBrief(view);
			navigate({
				type: "OPEN_SHEET",
				sheet: "brief"
			});
		}, (error) => {
			if (request !== detailRequest.current || activeDetail.current !== task.id) return;
			setReadPending(null);
			showToast({
				ok: false,
				text: t("queue.a.readFailed", { message: error instanceof Error ? error.message : String(error) })
			});
		});
	};
	const openFullLog = (task) => {
		const logDir = result?.logDir;
		if (!logDir) {
			showToast({
				ok: false,
				text: t("queue.a.logNoDir")
			});
			return;
		}
		const path = logDir.replace(/\/+$/, "") + "/" + task.id + "/run.log";
		const opened = props.openFile === void 0 ? {
			ok: false,
			reason: "no-service"
		} : props.openFile(path);
		if (!opened.ok) {
			const message = opened.reason === "no-session" ? t("queue.a.logNoSession") : opened.reason === "no-service" ? t("queue.a.logNoService") : t("queue.a.logPreviewFailed", { message: opened.message ?? "" });
			showToast({
				ok: false,
				text: message
			});
			loadLog(task, {
				text: message,
				path
			});
		}
	};
	const openPicker = (task) => {
		if (runAction === void 0) return;
		setConfirm(null);
		const request = detailRequest.current;
		setLog(null);
		setPicker(null);
		setReadPending("choices");
		runAction("choices", task.id, "").then((answer) => {
			if (request !== detailRequest.current || activeDetail.current !== task.id) return;
			setReadPending(null);
			let detail = {};
			try {
				detail = JSON.parse(answer.detail || "{}");
			} catch {
				detail = {};
			}
			setPicker({
				models: detail.models ?? [],
				efforts: detail.efforts ?? {},
				flag: detail.effort_flag ?? "effort",
				model: detail.requested?.model ?? task.modelRequested ?? task.model,
				effort: detail.requested?.effort ?? "",
				allowed: answer.ok && detail.allowed === true,
				reason: answer.ok ? detail.reason ?? "" : answer.message
			});
			navigate({
				type: "OPEN_SHEET",
				sheet: "picker"
			});
		}, (error) => {
			if (request !== detailRequest.current || activeDetail.current !== task.id) return;
			setReadPending(null);
			showToast({
				ok: false,
				text: t("queue.a.readFailed", { message: error instanceof Error ? error.message : String(error) })
			});
		});
	};
	const loadLog = (task, note) => {
		if (runAction === void 0) return;
		setConfirm(null);
		setLogNote(null);
		const request = detailRequest.current;
		setPicker(null);
		setReadPending("log");
		runAction("log", task.id, "").then((answer) => {
			if (request !== detailRequest.current || activeDetail.current !== task.id) return;
			setReadPending(null);
			let lines = [];
			try {
				lines = JSON.parse(answer.detail || "{}").lines ?? [];
			} catch {
				lines = [];
			}
			setLog(answer.ok ? lines : [answer.message]);
			const logDir = result?.logDir;
			const logPath = logDir ? logDir.replace(/\/+$/, "") + "/" + task.id + "/run.log" : "";
			setLogNote(note ?? (logPath === "" ? null : {
				text: t("queue.a.logInline80"),
				path: logPath
			}));
			navigate({
				type: "OPEN_SHEET",
				sheet: "log"
			});
		}, (error) => {
			if (request !== detailRequest.current || activeDetail.current !== task.id) return;
			setReadPending(null);
			showToast({
				ok: false,
				text: t("queue.a.readFailed", { message: error instanceof Error ? error.message : String(error) })
			});
		});
	};
	const loadTimeline = (task) => {
		if (runAction === void 0) return;
		const request = detailRequest.current;
		setReadPending("timeline");
		runAction("log", task.id, "").then((answer) => {
			if (request !== detailRequest.current || activeDetail.current !== task.id) return;
			setReadPending(null);
			if (!answer.ok) {
				showToast({
					ok: false,
					text: t("queue.a.readFailed", { message: answer.message })
				});
				return;
			}
			let reply = {};
			try {
				reply = JSON.parse(answer.detail || "{}");
			} catch {}
			setTimeline(reply.timeline ?? "older");
			navigate({
				type: "OPEN_SHEET",
				sheet: "timeline"
			});
		}, (error) => {
			if (request !== detailRequest.current || activeDetail.current !== task.id) return;
			setReadPending(null);
			showToast({
				ok: false,
				text: t("queue.a.readFailed", { message: error instanceof Error ? error.message : String(error) })
			});
		});
	};
	const windowsOf = (agent) => agentWindows(rowMap, agent);
	const sourceOf = (agent) => {
		const join = PROVIDER_JOIN.find((row) => row.agent === agent);
		const queueRow = (result?.queues ?? []).find((row) => row.agent === agent);
		return {
			plan: join?.plan ?? null,
			row: join?.provider ? rowMap.get(join.provider) : void 0,
			pool: join?.kind === "pool" ? _poolPosition(result) : void 0,
			poolSize: join?.kind === "pool" ? result?.opencodePool?.length ?? 0 : 0,
			lane: result === null ? void 0 : _slotLanes(result).find((lane) => lane.agent === agent),
			quotaUntilMs: queueRow?.quotaUntilMs ?? null,
			quotaBy: queueRow?.quotaBy ?? ""
		};
	};
	const detailUi = () => ({
		open: (id) => {
			const task = pending.find((row) => row.id === id) ?? live.find((row) => row.id === id);
			if (task !== void 0) choose(task);
		},
		act: queueAct,
		busy,
		writable,
		confirm,
		askConfirm: setConfirm,
		picker,
		openPicker,
		setPicker,
		log,
		loadLog,
		brief,
		readPending,
		openBrief,
		openFullLog,
		openPath,
		windowsOf,
		sourceOf,
		timeline,
		loadTimeline
	});
	const shownLive = shown !== null && (result?.active ?? []).some((task) => task.id === shown.id);
	const renderSheet = () => {
		const kind = nav.sheet;
		if (kind === null || shown === null) return null;
		const title = kind === "brief" ? t("queue.brief.heading") : kind === "log" ? t("queue.a.log") : kind === "timeline" ? t("queue.timeline.heading") : t("queue.d.model");
		const body = kind === "brief" ? [h("div", { className: cx("tq-brief-sheet") }, renderBriefBlock(shown, brief !== null && brief.id === shown.id ? brief : null, t, openPath, openTextFile, shownLive), renderBriefText(shown, brief !== null && brief.id === shown.id ? brief : null, t))] : kind === "log" ? [h("div", { className: cx("tq-log-sheet") }, logNote === null ? null : h("p", {
			className: cx("tq-note", "tq-log-note"),
			"data-tq-log-note": "true",
			role: "status"
		}, logNote.text, " ", h("button", {
			type: "button",
			className: cx("tq-link"),
			"data-tq-log-full": "true",
			onClick: () => {
				openTextFile(logNote.path);
			}
		}, t("queue.a.openFullFile"))), renderLogBlock(shown, log, t))] : kind === "timeline" ? [renderTimelineBlock(shown, timeline, t)] : [picker === null ? h("div", { className: cx("tq-empty") }, t("queue.a.reading")) : renderPickerBlock(shown, picker, t, {
			setPicker,
			save: (model, effort) => {
				closeSheet();
				queueAct("model", shown, model + "|" + (effort === "" ? "default" : effort));
			},
			close: closeSheet,
			busy: busy !== null
		})];
		return h(Sheet, {
			title,
			closeLabel: t("queue.a.close"),
			onClose: closeSheet,
			attrs: {
				"data-wb-sheet-kind": kind,
				sheet: kind
			}
		}, ...body);
	};
	const sheetNode = renderSheet();
	const retryButton = (onRetry, attrs = {}) => h(Button, {
		plain: true,
		attrs: {
			className: cx("wb-empty-link"),
			...attrs,
			onClick: onRetry
		}
	}, t("workbench.retry"));
	const renderQueue = () => {
		if (pending.length === 0 && live.length === 0) {
			const providersLink = h(Button, {
				plain: true,
				attrs: {
					className: cx("wb-empty-link"),
					"data-wb-empty-providers": "true",
					onClick: () => {
						selectTab("providers");
					}
				}
			}, t("workbench.tab.providers") + " ›");
			const queueProblem = queue.data.error ?? (result !== null && (result.status === "failed" || result.status === "stale") ? result.message ?? "" : null);
			const queueError = queueProblem === null ? null : queueProblem !== "" ? queueProblem : t("balance.unknownError");
			if (queue.data.loading || result === null && queueError === null) return h(EmptyState, {
				attrs: {
					"data-wb-empty": "true",
					"data-wb-queue-state": "loading",
					role: "status"
				},
				title: t("panel.queueLoading")
			});
			if (queueError !== null) return h(EmptyState, {
				attrs: {
					"data-wb-empty": "true",
					"data-wb-queue-state": "error",
					role: "alert"
				},
				title: t("queue.readFailed", { message: queueError }),
				body: t("workbench.retryAdvice"),
				action: retryButton(() => {
					queue.refresh();
				}, { "data-wb-queue-retry": "true" })
			});
			if (result !== null && !result.available) return h(EmptyState, {
				attrs: {
					"data-wb-empty": "true",
					"data-wb-queue-state": "unavailable"
				},
				title: t("panel.queueUnavailable"),
				action: providersLink
			});
			return h(EmptyState, {
				attrs: {
					"data-wb-empty": "true",
					"data-wb-queue-state": "empty"
				},
				title: t("workbench.empty.title"),
				body: t("workbench.empty.body"),
				meta: patrolAt === null ? t("workbench.empty.metaUnknown") : t("workbench.empty.meta", { time: stamp }),
				action: providersLink
			});
		}
		const bodyId = (id) => groupId + "-" + id;
		const renderRow = (task) => h(WorkbenchRow, {
			key: task.id,
			task,
			now,
			t,
			selected: selected === task.id,
			buttonRef: (element) => {
				if (element === null) rowRefs.current.delete(task.id);
				else rowRefs.current.set(task.id, element);
			},
			onOpen: () => {
				open(task);
			},
			onMove: (delta) => {
				move(task, delta);
			}
		});
		const renderLive = (task) => renderRow(task);
		const group = (id, label, rows, tone, render) => {
			const isOpen = groups[id];
			const shownRows = showAll[id] === true ? rows : rows.slice(0, capRows);
			const rest = rows.length - shownRows.length;
			return h("section", {
				className: cx("wb-group-section"),
				"data-wb-group": id,
				"data-wb-open": isOpen ? "true" : "false"
			}, h(WorkbenchGroupHeader, {
				id,
				label,
				tone,
				open: isOpen,
				bodyId: bodyId(id),
				buttonRef: (element) => {
					if (element === null) groupRefs.current.delete(id);
					else groupRefs.current.set(id, element);
				},
				onToggle: () => {
					toggleGroup(id);
				}
			}), h("div", {
				className: cx("wb-group-body"),
				id: bodyId(id),
				"data-wb-group-body": id,
				"aria-hidden": isOpen ? void 0 : "true",
				inert: isOpen ? void 0 : ""
			}, h("div", { className: cx("wb-group-body-inner") }, ...shownRows.map(render), rest > 0 ? h("button", {
				type: "button",
				className: cx("wb-more"),
				"data-wb-more": id,
				onClick: () => {
					setShowAll((current) => ({
						...current,
						[id]: true
					}));
				}
			}, t("workbench.group.more", { n: rest })) : null)));
		};
		const headline = result === null ? null : _queueHeadline(result, t, now);
		const notices = panelNotices({
			queue: result,
			queueError: queue.data.error,
			balances: null,
			balanceError: null,
			rowCount: 0
		}, t);
		const allTasks = [...pending, ...live];
		const claimed = /* @__PURE__ */ new Set();
		const bySource = sources.map((source) => {
			const agents = new Set([source.agent, source.join?.agent].filter((agent) => agent !== null && agent !== void 0 && agent !== ""));
			const rows = allTasks.filter((task) => agents.has(task.agent)).sort((a, b) => (a.queuedAtMs ?? a.startedAtMs ?? 0) - (b.queuedAtMs ?? b.startedAtMs ?? 0));
			for (const task of rows) claimed.add(task.id);
			return {
				source,
				rows
			};
		}).filter((entry) => entry.rows.length > 0);
		const otherTasks = allTasks.filter((task) => !claimed.has(task.id));
		const sourceSection = (key, label, rows, glyph) => {
			const open = sourceOpen[key] !== false;
			const bodyId = groupId + "-source-" + key;
			return h("section", {
				className: cx("wb-group-section"),
				"data-wb-group": "source-" + key,
				"data-wb-source": key,
				"data-wb-open": open ? "true" : "false"
			}, h(WorkbenchGroupHeader, {
				id: "source-" + key,
				label,
				open,
				tone: "neutral",
				bodyId,
				summary: h("span", { className: cx("wb-group-summary-inner") }, glyph, String(rows.length)),
				buttonRef: () => {},
				onToggle: () => {
					setSourceOpen((current) => ({
						...current,
						[key]: !open
					}));
				}
			}), h("div", {
				className: cx("wb-group-body"),
				id: bodyId,
				"aria-hidden": open ? void 0 : "true",
				inert: open ? void 0 : ""
			}, h("div", { className: cx("wb-group-body-inner") }, ...rows.map(renderRow))));
		};
		const sourceGroups = h("div", {
			className: cx("wb-source-groups"),
			"data-wb-source-groups": "true"
		}, ...bySource.map(({ source, rows }) => sourceSection(source.key, source.label, rows, h("span", {
			className: cx("wb-source-glyph"),
			"aria-hidden": "true"
		}, renderSourceGlyph(source)))), otherTasks.length === 0 ? null : sourceSection("other", t("workbench.groupBy.other"), otherTasks, null));
		const groupByBar = h("div", {
			className: cx("wb-groupby"),
			role: "group",
			"aria-label": t("workbench.groupBy.aria"),
			"data-wb-groupby": groupBy
		}, h("button", {
			type: "button",
			className: cx("wb-groupby-btn", groupBy === "status" && "wb-groupby-on"),
			"aria-pressed": groupBy === "status",
			onClick: () => {
				setGroupBy("status");
			}
		}, t("workbench.groupBy.status")), h("button", {
			type: "button",
			className: cx("wb-groupby-btn", groupBy === "source" && "wb-groupby-on"),
			"aria-pressed": groupBy === "source",
			onClick: () => {
				setGroupBy("source");
			}
		}, t("workbench.groupBy.source")));
		return h("div", { className: cx("wb-queue-body") }, notices.length === 0 ? null : h("div", {
			className: cx("wb-notices"),
			"data-wb-notices": "true"
		}, ...notices.map((notice) => h("p", {
			key: notice.key,
			className: cx("wb-notice", notice.bad && "wb-notice-bad"),
			role: notice.bad ? "status" : void 0
		}, notice.text)), notices.some((notice) => notice.bad) ? h("p", {
			className: cx("wb-advice"),
			"data-wb-notices-advice": "true"
		}, t("workbench.retryAdvice")) : null), headline === null ? null : h("div", {
			className: cx("wb-headline"),
			"data-wb-headline": "true",
			"data-wb-tone": headline.tone,
			title: headline.title
		}, h("span", { className: cx("wb-headline-value") }, headline.value), headline.sub === "" ? null : h("span", { className: cx("wb-headline-sub") }, headline.sub)), groupByBar, groupBy === "source" ? sourceGroups : h("div", { className: cx("wb-status-groups") }, split.stuck.length === 0 ? null : group("stuck", t("workbench.group.stuck", { n: split.stuck.length }), split.stuck, "danger", renderRow), split.review.length === 0 ? null : group("pending", t("workbench.group.pendingOldest", {
			n: counts.pending,
			age: waitShort(counts.oldestPendingMs)
		}), split.review, "neutral", renderRow), live.length === 0 ? null : group("live", t("workbench.group.live", { n: live.length }), live, "neutral", renderLive)));
	};
	const statsFailed = stats.data !== null && !stats.data.available;
	const totals = statsFailed ? null : statsData?.totals ?? null;
	const metrics = [
		[t("stats.metric.tasks"), totals === null ? "—" : String(totals.tasks)],
		[t("stats.metric.tokens"), totals === null ? "—" : totals.tokensText],
		[t("stats.metric.cost"), totals === null ? "—" : totals.costCellText]
	];
	const doneN = totals?.done ?? 0;
	const settledN = doneN + (totals === null ? 0 : Math.max(0, totals.settled - totals.done));
	const statsMessage = statsData === null ? stats.error !== null ? t("workbench.overview.unavailable", { message: stats.error }) : props.fetchTaskStats === void 0 ? t("workbench.overview.noHost") : t("workbench.overview.loading") : statsFailed ? t("workbench.overview.unavailable", { message: stats.data?.error ?? "" }) : null;
	const doneShare = settledN > 0 ? doneN / settledN : 0;
	const pct = Math.round(doneShare * 100);
	const ringR = 26;
	const ringC = 2 * Math.PI * ringR;
	const segment = (kind, value) => value <= 0 ? null : h("span", {
		key: kind,
		className: cx("wb-stats-seg-fill", "wb-stats-seg-" + kind),
		style: { flexGrow: String(value) }
	});
	const legend = (kind, label, value) => h("span", {
		className: cx("wb-stats-key"),
		key: kind
	}, h("span", {
		className: cx("wb-stats-dot", "wb-stats-dot-" + kind),
		"aria-hidden": "true"
	}), h("span", { className: cx("wb-stats-key-label") }, label), h("span", { className: cx("wb-stats-key-value") }, String(value)));
	const statsTop = h(Card, { attrs: {
		className: cx("wb-stats-hero"),
		"data-wb-overview-done": String(doneN)
	} }, h("div", { className: cx("wb-stats-hero-head") }, h("div", { className: cx("wb-stats-hero-copy") }, h("div", { className: cx("wb-stats-eyebrow") }, t("stats.doneHeading")), h("div", { className: cx("wb-stats-hero-caption") }, t("stats.card.done", {
		done: doneN,
		settled: settledN
	})), h("div", { className: cx("wb-stats-legend") }, legend("done", t("stats.legend.done"), doneN), legend("partial", t("stats.legend.partial"), totals?.partial ?? 0), legend("unfinished", t("stats.legend.unfinished"), totals?.unfinished ?? 0), legend("live", t("stats.legend.live"), totals?.live ?? 0))), h("div", {
		className: cx("wb-stats-ring"),
		role: "img",
		"aria-label": t("stats.card.done", {
			done: doneN,
			settled: settledN
		})
	}, h("svg", {
		viewBox: "0 0 64 64",
		width: 64,
		height: 64,
		"aria-hidden": "true"
	}, h("circle", {
		cx: 32,
		cy: 32,
		r: ringR,
		fill: "none",
		stroke: "var(--wb-rule)",
		strokeWidth: 6
	}), h("circle", {
		cx: 32,
		cy: 32,
		r: ringR,
		fill: "none",
		stroke: "var(--wb-ok)",
		strokeWidth: 6,
		strokeLinecap: "round",
		strokeDasharray: String(ringC),
		strokeDashoffset: String(ringC * (1 - doneShare)),
		transform: "rotate(-90 32 32)"
	})), h("span", { className: cx("wb-stats-ring-value") }, pct + "%"))), h("div", {
		className: cx("wb-stats-seg"),
		"aria-hidden": "true"
	}, segment("done", doneN), segment("partial", totals?.partial ?? 0), segment("unfinished", totals?.unfinished ?? 0), segment("live", totals?.live ?? 0)), h("div", { className: cx("wb-ov-metrics") }, ...metrics.map(([label, value], at) => h("div", {
		className: cx("wb-ov-metric"),
		key: "m" + at
	}, h("span", { className: cx("wb-ov-metric-label") }, label), h("span", {
		className: cx("wb-ov-metric-value"),
		title: at === 2 && totals?.costTitle ? totals.costTitle : void 0
	}, value)))), totals && (totals.costUnpriced > 0 || totals.costNoRun > 0) ? h("div", { className: cx("wb-ov-cost-note") }, [...totals.costUnpriced > 0 ? [t("stats.costUnpricedCount", { n: totals.costUnpriced })] : [], ...totals.costNoRun > 0 ? [t("stats.costNoRunCount", { n: totals.costNoRun })] : []].join(" · ")) : null);
	const statsError = statsFailed || statsData === null && stats.error !== null;
	const statsBody = statsError ? h("div", { className: cx("wb-ov-body", "pbc") }, h("div", {
		className: cx("tq-stats-error"),
		"data-tq-stats-error": "true",
		role: "alert"
	}, h("span", { className: cx("tq-stats-error-text") }, statsMessage ?? ""), h("button", {
		type: "button",
		className: cx("tq-pill", "tq-stats-retry"),
		"data-tq-stats-retry": "true",
		disabled: stats.loading,
		onClick: () => {
			stats.refresh();
		}
	}, t("stats.retry"))), h("p", {
		className: cx("wb-advice"),
		"data-tq-stats-advice": "true"
	}, t("workbench.retryAdvice"))) : statsMessage !== null ? h("div", { className: cx("wb-ov-body", "pbc") }, h("p", { className: cx("wb-ov-note") }, statsMessage)) : h("div", null, statsTop, statsData === null ? null : renderStatsBody(statsData, t));
	const statsSummary = statsError ? statsMessage ?? "—" : statsData?.summaryLine ?? (stats.loading ? t("workbench.overview.loading") : "—");
	const historyRows = historyRowsView(result, t, now);
	const footer = opsFooter(result, t);
	const openHistoryRow = (id, _element) => {
		const task = (result?.recent ?? []).find((row) => row.id === id);
		if (task === void 0) return;
		setSnapshot(task);
		detailRequest.current += 1;
		activeDetail.current = task.id;
		navigate({
			type: "OPEN_TASK",
			id: task.id,
			mobile: !desktop,
			from: "history"
		});
		clearToast();
	};
	const renderOverview = () => {
		const entry = (id, label, summary, ref, onOpen) => h("section", {
			className: cx("wb-group-section", "wb-ov-group"),
			"data-wb-overview-group": id,
			"data-wb-open": "false"
		}, h(WorkbenchEntryHeader, {
			id: "overview-" + id,
			label,
			summary,
			buttonRef: ref,
			onOpen
		}));
		return h("div", {
			className: cx("wb-ov"),
			"data-wb-overview": "true"
		}, entry("patrol", t("workbench.overview.patrol"), patrolSummary, (element) => {
			patrolOpenerRef.current = element;
		}, openPatrol), entry("stats", t("workbench.overview.stats"), statsSummary, (element) => {
			statsOpenerRef.current = element;
		}, openStats), entry("history", t("workbench.overview.history"), t("workbench.overview.historySummary", { n: historyRows.length }), (element) => {
			historyOpenerRef.current = element;
		}, openHistory), footer === null ? null : h("p", {
			className: cx("wb-ov-foot", footer.bad && "wb-ov-foot-bad"),
			"data-wb-ops": footer.version
		}, footer.text));
	};
	const renderProviders = () => {
		if (providers.length === 0) {
			if (balances.data.loading || balances.data.result === null && balances.data.error === null) return h("div", {
				className: cx("wb-providers-empty"),
				"data-wb-providers-loading": "true"
			}, h("div", {
				className: cx("wb-empty-body"),
				role: "status"
			}, t("balance.loading")));
			const failed = balances.data.error !== null && !balances.data.loading;
			return h(EmptyState, {
				attrs: {
					className: cx("wb-providers-empty"),
					"data-wb-providers-empty": "true",
					...failed ? { role: "alert" } : {}
				},
				glyph: renderWorkbenchGlyph(24),
				title: failed ? t("workbench.provider.readFailed", { message: balances.data.error }) : t("workbench.provider.empty"),
				body: failed ? t("workbench.retryAdvice") : t("workbench.provider.emptyHint"),
				action: failed ? retryButton(() => {
					balances.refresh();
				}, { "data-wb-providers-retry": "true" }) : void 0
			});
		}
		return h("div", {
			className: cx("wb-providers", "pbc"),
			role: "list",
			"aria-label": t("workbench.tab.providers"),
			"data-wb-providers": "true"
		}, balances.data.error !== null && !balances.data.loading ? h("div", {
			className: cx("wb-providers-error"),
			role: "alert",
			"data-wb-providers-error": "true"
		}, h("span", null, t("workbench.provider.readFailed", { message: balances.data.error })), h("div", {
			className: cx("wb-advice"),
			"data-wb-providers-advice": "true"
		}, t("workbench.retryAdvice")), retryButton(() => {
			balances.refresh();
		}, { "data-wb-providers-retry": "true" })) : null, ...providers.map((row) => h(WorkbenchProviderRow, {
			key: row.key,
			row,
			t,
			now,
			detailRow: row.provider === null ? void 0 : rowMap.get(row.provider),
			pinned: row.key === pinnedProvider,
			onPin: () => {
				const next = pinnedProvider === row.key ? null : row.key;
				setPinnedProvider(next);
				saveWorkbenchPin(next);
			}
		})));
	};
	const detail = shown === null ? h("div", { className: cx("wb-detail-empty") }, t("workbench.select")) : h(WorkbenchDetail, {
		task: shown,
		now,
		t,
		live: shownLive,
		titleRef,
		ui: detailUi(),
		notice
	});
	const renderPatrolLayer = () => {
		const nextTime = hhmmOf(result?.patrol.untilMs ?? null);
		const progress = patrol?.progress ?? null;
		const areaCount = result?.patrol.progress?.areas.length ?? progress?.areas.length ?? 0;
		const lensCount = result?.patrol.progress?.lenses.length ?? progress?.lenses.length ?? 0;
		const openValues = (result?.patrol.progress?.areas ?? progress?.areas ?? []).map((area) => {
			const value = area.open;
			return value === null || value === void 0 || value === "" || !Number.isFinite(Number(value)) ? null : Number(value);
		});
		const openCount = openValues.length > 0 && openValues.every((value) => value !== null) ? openValues.reduce((sum, value) => sum + (value ?? 0), 0) : null;
		const summary = lastPatrolRound === null ? h("div", { className: cx("wb-ov-row") }, h("span", { className: cx("wb-ov-label") }, t("workbench.overview.lastRound")), h("span", { className: cx("wb-ov-value", "wb-ov-muted") }, t("workbench.overview.noPatrol", { time: nextTime }))) : h("div", null, h("div", { className: cx("wb-ov-row") }, h("span", { className: cx("wb-ov-label") }, t("workbench.overview.lastRound")), h("span", { className: cx("wb-ov-value") }, lastPatrolTime + (lastPatrolTook === "" ? "" : " · " + lastPatrolTook), lastPatrolView?.state == null ? null : h(Chip$1, { attrs: { "data-role": lastPatrolView.state.role } }, lastPatrolView.state.text))), h("div", { className: cx("wb-ov-row") }, h("span", { className: cx("wb-ov-label") }, t("workbench.overview.coverage")), h("span", { className: cx("wb-ov-value") }, progress === null ? "—" : [h(Chip$1, { key: "a" }, t("workbench.overview.areaCount", { n: areaCount })), h(Chip$1, { key: "l" }, t("workbench.overview.lensCount", { n: lensCount }))])), h("div", { className: cx("wb-ov-row") }, h("span", { className: cx("wb-ov-label") }, t("workbench.overview.unresolved")), h("span", {
			className: cx("wb-ov-value", openCount === null ? "wb-ov-muted" : openCount > 0 ? "wb-ov-alert" : "wb-ov-quiet"),
			"data-wb-overview-open": openCount === null ? "unknown" : String(openCount)
		}, openCount === null ? "—" : openCount > 0 ? String(openCount) : h("span", null, "0 ", h("span", {
			className: cx("wb-ov-check"),
			"aria-hidden": "true"
		}, "✓")))), h("div", { className: cx("wb-ov-row") }, h("span", { className: cx("wb-ov-label") }, t("workbench.overview.cadence")), h("span", { className: cx("wb-ov-value", "wb-ov-muted") }, t("workbench.overview.every", {
			every: "6h",
			time: nextTime
		}))));
		return h("div", {
			className: cx("wb"),
			"data-wb": "true",
			"data-wb-view": "patrol"
		}, h("div", { className: cx("wb-page") }, h("div", { className: cx("wb-returnbar") }, h("button", {
			type: "button",
			className: cx("wb-back"),
			"data-wb-patrol-back": "true",
			"aria-label": t("workbench.back.overview"),
			title: t("workbench.back.overview"),
			ref: patrolBackRef,
			onClick: closePatrol
		}, h("span", {
			className: cx("wb-back-chev"),
			"aria-hidden": "true"
		}, "‹"), t("workbench.back.overview"))), h("div", { className: cx("wb-main") }, h("div", {
			className: cx("wb-view", "pbc"),
			"data-wb-scroll": "true",
			"data-wb-patrol-layer": "true"
		}, patrol === null ? h("div", { className: cx("wb-ov") }, h("p", { className: cx("wb-ov-note") }, t("workbench.overview.noPatrol", { time: nextTime }))) : h("div", { className: cx("wb-ov") }, renderPatrolBody(summary, patrol, t))))), sheetNode);
	};
	const renderStatsLayer = () => h("div", {
		className: cx("wb"),
		"data-wb": "true",
		"data-wb-view": "stats"
	}, h("div", { className: cx("wb-page") }, h("div", { className: cx("wb-returnbar") }, h("button", {
		type: "button",
		className: cx("wb-back"),
		"data-wb-stats-back": "true",
		"aria-label": t("workbench.back.overview"),
		title: t("workbench.back.overview"),
		ref: statsBackRef,
		onClick: () => {
			navigate({ type: "BACK" });
		}
	}, h("span", {
		className: cx("wb-back-chev"),
		"aria-hidden": "true"
	}, "‹"), t("workbench.back.overview"))), h("div", { className: cx("wb-main") }, h("div", {
		className: cx("wb-view", "pbc"),
		"data-wb-scroll": "true",
		"data-wb-stats-layer": "true"
	}, h("div", { className: cx("wb-layer-head") }, h("div", { className: cx("wb-layer-copy") }, h("h2", { className: cx("wb-layer-title") }, t("workbench.overview.stats")), h("p", { className: cx("wb-layer-sub") }, statsData === null ? statsMessage ?? "" : statsData.window + " · " + statsData.summaryLine)), statsData === null ? null : h("span", { className: cx("wb-chip") }, statsData.window)), h("div", { className: cx("wb-ov") }, statsBody)))), sheetNode);
	const renderHistoryLayer = () => h("div", {
		className: cx("wb"),
		"data-wb": "true",
		"data-wb-view": "history"
	}, h("div", { className: cx("wb-page") }, h("div", { className: cx("wb-returnbar") }, h("button", {
		type: "button",
		className: cx("wb-back"),
		"data-wb-history-back": "true",
		"aria-label": t("workbench.back.overview"),
		title: t("workbench.back.overview"),
		ref: historyBackRef,
		onClick: () => {
			navigate({ type: "BACK" });
		}
	}, h("span", {
		className: cx("wb-back-chev"),
		"aria-hidden": "true"
	}, "‹"), t("workbench.back.overview"))), h("div", { className: cx("wb-main") }, h("div", {
		className: cx("wb-view", "pbc"),
		"data-wb-scroll": "true",
		"data-wb-history-layer": "true"
	}, h("div", { className: cx("wb-layer-head") }, h("div", { className: cx("wb-layer-copy") }, h("h2", { className: cx("wb-layer-title") }, t("workbench.overview.history")), h("p", { className: cx("wb-layer-sub") }, t("workbench.overview.historySummary", { n: historyRows.length })))), h("div", { className: cx("wb-ov") }, renderHistoryBody(historyRows, t, now, openHistoryRow, () => {
		navigate({
			type: "TAB",
			tab: "tasks"
		});
	}))))), sheetNode);
	if (view === "patrol") return renderPatrolLayer();
	if (view === "stats") return renderStatsLayer();
	if (view === "history") return renderHistoryLayer();
	if (!desktop && view === "focus") return h("div", {
		className: cx("wb"),
		"data-wb": "true",
		"data-wb-view": "focus"
	}, h("div", { className: cx("wb-page") }, h("div", { className: cx("wb-returnbar") }, h("button", {
		type: "button",
		className: cx("wb-back"),
		"data-wb-back": "true",
		"aria-label": t("workbench.back"),
		title: t("workbench.back"),
		onClick: back
	}, h("span", {
		className: cx("wb-back-chev"),
		"aria-hidden": "true"
	}, "‹"), t("workbench.back"))), h("div", { className: cx("wb-main") }, h("div", {
		className: cx("wb-pane"),
		key: "focus"
	}, detail))), sheetNode);
	const tabs = h("div", {
		className: cx("wb-tabs"),
		role: "tablist",
		"aria-label": t("workbench.tab.aria"),
		"data-wb-tabs": "true"
	}, h("button", {
		type: "button",
		role: "tab",
		id: tabId("tasks"),
		className: cx("wb-tab", tab === "tasks" && "wb-tab-on"),
		"aria-selected": tab === "tasks",
		"aria-controls": panelId,
		tabIndex: tab === "tasks" ? 0 : -1,
		"aria-label": t("workbench.tab.tasksAria", { n: counts.total }),
		ref: (element) => {
			if (element === null) tabRefs.current.delete("tasks");
			else tabRefs.current.set("tasks", element);
		},
		onClick: () => {
			selectTab("tasks");
		},
		onKeyDown: (event) => {
			onTabKey(event, "tasks");
		}
	}, h("span", null, t("workbench.tab.tasks")), counts.total === 0 ? null : h("span", { className: cx("wb-tab-count") }, counts.total)), h("button", {
		type: "button",
		role: "tab",
		id: tabId("providers"),
		className: cx("wb-tab", tab === "providers" && "wb-tab-on"),
		"aria-selected": tab === "providers",
		"aria-controls": panelId,
		tabIndex: tab === "providers" ? 0 : -1,
		"aria-label": alerts.length === 0 ? t("workbench.tab.providersClear") : alerts.length === 1 ? t("workbench.tab.providersOne") : t("workbench.tab.providersAria", { n: alerts.length }),
		ref: (element) => {
			if (element === null) tabRefs.current.delete("providers");
			else tabRefs.current.set("providers", element);
		},
		onClick: () => {
			selectTab("providers");
		},
		onKeyDown: (event) => {
			onTabKey(event, "providers");
		}
	}, h("span", { className: cx("wb-tab-label") }, t("workbench.tab.providers")), alerts.length === 0 ? null : h("span", {
		className: cx("wb-tab-alert"),
		"data-wb-tab-alert": "true",
		"aria-hidden": "true",
		title: alertNames
	})), h("button", {
		type: "button",
		role: "tab",
		id: tabId("overview"),
		className: cx("wb-tab", tab === "overview" && "wb-tab-on"),
		"aria-selected": tab === "overview",
		"aria-controls": panelId,
		tabIndex: tab === "overview" ? 0 : -1,
		"aria-label": t("workbench.tab.overview"),
		ref: (element) => {
			if (element === null) tabRefs.current.delete("overview");
			else tabRefs.current.set("overview", element);
		},
		onClick: () => {
			selectTab("overview");
		},
		onKeyDown: (event) => {
			onTabKey(event, "overview");
		}
	}, h("span", { className: cx("wb-tab-label") }, t("workbench.tab.overview"))));
	const panel = tab === "tasks" ? renderQueue() : tab === "providers" ? renderProviders() : renderOverview();
	const tabpanel = (kind, content) => h("div", {
		role: "tabpanel",
		id: panelId,
		"aria-labelledby": tabId(kind),
		className: cx("wb-tabpanel"),
		"data-wb-panel": kind
	}, content);
	return h("div", {
		className: cx("wb"),
		"data-wb": "true",
		"data-wb-view": "queue",
		"data-wb-tab": tab
	}, h("div", { className: cx("wb-page") }, h("header", { className: cx("wb-head") }, h("div", { className: cx("wb-head-row") }, h("h1", { className: cx("wb-title") }, t("workbench.title")), h("span", {
		className: cx("wb-updated"),
		"aria-live": "polite"
	}, updated ? t("workbench.updated") : ""), h("button", {
		type: "button",
		className: cx("wb-refresh"),
		"data-wb-refresh": "true",
		"aria-label": tab === "providers" ? t("workbench.refresh.providers") : t("workbench.refresh.tasks"),
		title: tab === "providers" ? t("workbench.refresh.providers") : t("workbench.refresh.tasks"),
		onClick: refresh
	}, h("svg", {
		width: 16,
		height: 16,
		viewBox: "0 0 16 16",
		fill: "none",
		"aria-hidden": "true"
	}, h("path", {
		d: "M13 8a5 5 0 1 1-1.6-3.7M13 2.6V5h-2.4",
		stroke: "currentColor",
		strokeWidth: 1.35,
		strokeLinecap: "round",
		strokeLinejoin: "round"
	})))), h("div", { className: cx("wb-sub") }, tab === "tasks" ? t("workbench.sub.tasks", {
		n: counts.pending,
		age: counts.pending === 0 ? "—" : waitShort(counts.oldestPendingMs)
	}) : tab === "providers" ? alerts.length === 1 ? t("workbench.sub.providersOne", { n: providers.length }) : t("workbench.sub.providers", {
		n: providers.length,
		alerts: alerts.length
	}) : t("workbench.sub.overview", {
		time: stamp,
		n: overviewOpen ?? "—"
	}))), tabs, h("div", { className: cx("wb-main") }, desktop && tab === "tasks" ? h("div", { className: cx("wb-grid") }, h("aside", {
		className: cx("wb-queue"),
		"data-wb-queue": "true"
	}, h("div", {
		className: cx("wb-view"),
		key: "tasks",
		"data-wb-scroll": "true",
		"data-wb-panel": "tasks"
	}, tabpanel("tasks", panel))), h("div", {
		className: cx("wb-pane"),
		"data-wb-pane": "true"
	}, detail)) : h("div", {
		className: cx("wb-pane"),
		"data-wb-pane": "true"
	}, h("div", {
		className: cx("wb-view"),
		key: tab,
		"data-wb-scroll": "true",
		"data-wb-panel": tab
	}, tabpanel(tab, panel))))), sheetNode);
}
function DecisionMind(props) {
	const t = props.t;
	const filter = props.useStore((state) => state.filter);
	const open = props.useStore((state) => state.open);
	const visibleDateCount = props.useStore((state) => state.visibleDateCount);
	const foldedDates = props.useStore((state) => state.foldedDates);
	const scrollTop = props.useStore((state) => state.scrollTop);
	const actions = props.actions;
	const rootRef = useRef(null);
	const [data, setData] = useState(() => {
		const cached = props.cachedTraces();
		return cached === null ? {
			trades: [],
			rate: null,
			rateSource: null,
			loading: true,
			error: null,
			stale: false
		} : {
			...cached,
			loading: false,
			error: null,
			stale: false
		};
	});
	useEffect(() => {
		let alive = true;
		props.fetchTraces().then((fetched) => {
			if (!alive || !fetched.changed) return;
			setData({
				...fetched.snapshot,
				loading: false,
				error: null,
				stale: false
			});
		}, (error) => {
			if (!alive) return;
			if (props.cachedTraces() !== null) setData((current) => ({
				...current,
				stale: true
			}));
			else {
				const message = error instanceof LedgerUnreadable ? t("trace.unreadable") : messageOf(error);
				setData({
					trades: [],
					rate: null,
					rateSource: null,
					loading: false,
					error: message,
					stale: false
				});
			}
		});
		return () => {
			alive = false;
		};
	}, [props.sessionId]);
	useEffect(() => {
		if (data.loading) return;
		const root = rootRef.current;
		if (root === null) return;
		let scroller = root;
		while (scroller.parentElement !== null && scroller.scrollHeight <= scroller.clientHeight + 1) scroller = scroller.parentElement;
		if (scrollTop > 0 && scroller.scrollHeight > scroller.clientHeight + 1) scroller.scrollTop = scrollTop;
		const onScroll = () => {
			actions.setScrollTop(scroller.scrollTop);
		};
		scroller.addEventListener("scroll", onScroll, { passive: true });
		return () => {
			scroller.removeEventListener("scroll", onScroll);
		};
	}, [data.loading]);
	if (data.error !== null) return h("div", {
		className: cx("dmt"),
		ref: rootRef
	}, h("div", { className: cx("empty") }, "Decision Mind: " + data.error));
	if (data.loading) return h("div", {
		className: cx("dmt"),
		ref: rootRef
	}, h("div", { className: cx("top") }, h("div", { className: cx("tin") }, h("div", { className: cx("tt") }, t("trace.title"), h("span", { className: cx("ts") }, t("trace.subtitle"))))), h("div", { className: cx("list") }, h(SkeletonRow, { key: "sk1" }), h(SkeletonRow, { key: "sk2" }), h(SkeletonRow, { key: "sk3" })));
	const ledgerReadable = data.ledgerReadable !== false;
	const traces = data.trades.map(_displayEntry);
	const placeholders = traces.filter((trace) => trace.reconstructed).length;
	const fillCount = traces.length - placeholders;
	const omittedTradeRows = data.omittedTradeRows ?? 0;
	let filtered = traces;
	if (filter === "miss") filtered = traces.filter((trace) => trace.decision === null);
	if (filter === "sold") filtered = traces.filter((trace) => trace.side === "reduce");
	if (filter === "dec") filtered = traces.filter((trace) => trace.decision !== null);
	const sumRealized = (currency) => traces.filter((trace) => trace.realizedPnl !== null && trace.currency === currency).reduce((sum, trace) => sum + (trace.realizedPnl ?? 0), 0);
	const rate = data.rate;
	const hkdRealized = sumRealized("HKD");
	const totalUsd = sumRealized("USD") + (rate === null ? 0 : hkdRealized / rate);
	const totalLabel = (rate === null && hkdRealized !== 0 ? t("trace.realizedUsdNoRate") : t("trace.realizedUsd")) + (omittedTradeRows > 0 ? " · " + t("trace.partial") : "");
	const sells = traces.filter((trace) => trace.side === "reduce");
	const sideless = traces.filter((trace) => trace.side === null).length;
	const sellsRated = sells.filter((trace) => trace.t1 !== null).length;
	const verdictIs = (trace, kind, text) => trace.t1 === null ? false : trace.t1.verdictKind == null ? trace.t1.verdict === text : trace.t1.verdictKind === kind;
	const soldEarly = sells.filter((trace) => verdictIs(trace, "soldEarly", "卖飞")).length;
	const soldRight = sells.filter((trace) => verdictIs(trace, "soldRight", "卖对")).length;
	const soldFlat = sells.filter((trace) => verdictIs(trace, "flat", "持平")).length;
	const matched = traces.filter((trace) => trace.decision !== null).length;
	const reversed = traces.filter((trace) => trace.decision?.alignment === "opposite").length;
	const groups = {};
	const traceKeys = _traceKeys(traces);
	for (const trace of filtered) {
		const day = (trace.date ?? "").slice(0, 10);
		(groups[day] ??= []).push(trace);
	}
	const dates = Object.keys(groups).sort().reverse();
	const today = todayIso();
	const visibleDates = dates.slice(0, visibleDateCount);
	const moreFills = dates.slice(visibleDateCount, visibleDateCount + BATCH_GROUPS).reduce((sum, date) => sum + (groups[date]?.length ?? 0), 0);
	const renderDate = (date) => {
		const folded = foldedDates.indexOf(date) >= 0;
		const rows = groups[date] ?? [];
		return h("div", { key: date }, h("div", {
			className: cx("day", "fold"),
			"data-day": date,
			role: "button",
			tabIndex: 0,
			"aria-expanded": folded ? "false" : "true",
			onClick: () => {
				actions.toggleDate(date);
			},
			onKeyDown: (event) => {
				if (event.key === "Enter" || event.key === " ") {
					event.preventDefault();
					actions.toggleDate(date);
				}
			}
		}, h("span", { className: cx("chev") }, folded ? "▸" : "▾"), relativeDay(date, today, t), h("span", null, date), h("span", { className: cx("n") }, rows.length)), folded ? null : h("div", { className: cx("group") }, rows.map((trace) => {
			const key = traceKeys.get(trace);
			return h(TraceCell, {
				key,
				trace,
				t,
				ledgerReadable,
				open: open === key,
				onToggle: () => {
					actions.toggleOpen(key);
				},
				onKeyDown: (event) => {
					if (event.key === "Enter" || event.key === " ") {
						event.preventDefault();
						actions.toggleOpen(key);
					}
				}
			});
		})));
	};
	let moreButton = null;
	if (visibleDates.length < dates.length) moreButton = h("button", {
		key: "more",
		className: cx("trace-more"),
		onClick: () => {
			actions.showMoreDates(BATCH_GROUPS);
		}
	}, t("trace.more", { fills: moreFills }));
	else if (visibleDateCount > DEFAULT_VISIBLE_DATES) moreButton = h("button", {
		key: "more",
		className: cx("trace-more"),
		onClick: () => {
			actions.resetDates();
		}
	}, t("trace.less", { groups: DEFAULT_VISIBLE_DATES }));
	let body;
	if (filtered.length === 0) body = h("div", { className: cx("empty") }, t("trace.empty"));
	else {
		const kids = visibleDates.map(renderDate);
		if (moreButton !== null) kids.push(moreButton);
		body = h("div", null, kids);
	}
	const stats = h("div", { className: cx("stats") }, h("div", { className: cx("sg") }, h("span", { className: cx("sl") }, totalLabel), h("span", { className: cx("sv", "focus", totalUsd >= 0 ? "up" : "down") }, _fmtMoney(totalUsd, "USD"))), h("div", { className: cx("sg") }, h("span", { className: cx("sl") }, t("trace.t1Tally", {
		rated: sellsRated,
		sells: sells.length
	}) + (sideless === 0 ? "" : t("trace.t1Sideless", { sideless }))), h("span", { className: cx("sv") }, h("span", { className: cx("down") }, soldEarly), " / ", h("span", { className: cx("up") }, soldRight), " / ", h("span", null, soldFlat))), h("div", { className: cx("sg") }, h("span", { className: cx("sl") }, t("trace.matched") + (reversed === 0 ? "" : t("trace.reversed", { reversed }))), h("span", { className: cx("sv") }, ledgerReadable ? matched + "/" + traces.length : "—")));
	const filters = h("div", { className: cx("filters") }, [
		"all",
		"miss",
		"sold",
		"dec"
	].map((value) => h("button", {
		key: value,
		className: cx("ft", filter === value && "on"),
		"aria-pressed": filter === value,
		onClick: () => {
			actions.setFilter(value);
		}
	}, t(value === "miss" && !ledgerReadable ? "filter.unverified" : FILTER_LABEL[value]))));
	return h("div", {
		className: cx("dmt"),
		ref: rootRef
	}, h("div", { className: cx("top") }, h("div", { className: cx("tin") }, h("div", { className: cx("tt") }, t("trace.title"), h("span", { className: cx("ts") }, t(ledgerReadable ? "trace.subtitle" : "trace.ledgerUnavailable") + (data.stale ? t("trace.staleSuffix") : "")), h("span", { className: cx("rate") }, t("trace.fillCount", { count: fillCount }) + (omittedTradeRows > 0 ? " · " + t("trace.omittedTrades", { count: omittedTradeRows }) : "") + (placeholders === 0 ? "" : " · " + t("trace.placeholderCount", { count: placeholders })) + (rate === null ? "" : " · @" + rate + (data.rateSource ? " · " + data.rateSource : "")))), stats)), h("div", { className: cx("bar") }, h("div", { className: cx("bin") }, filters)), h("div", { className: cx("list") }, body));
}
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
const inject = [
	"slots",
	"remote",
	"layout",
	"locale"
];
/** Register the Decision Mind tab into the conversation view ring. */
async function apply(ctx) {
	ctx.effect(() => ctx.locale.register(LOCALE_NS, dictionaries), "clawock-dsh: dictionaries");
	await ctx.remote.$mount(TYPERT_REMOTE);
	const studioRemote = ctx.get("remote.clawockStudio");
	const layout = ctx.layout;
	let cached = null;
	let cachedBalances = null;
	const call = async (method, args = []) => {
		const result = await studioRemote[method](...args);
		if (!result.ok) throw new Error("clawockStudio." + method + " failed: " + result.error.code + ": " + result.error.message);
		return result.value;
	};
	const injected = () => ({
		cachedTraces: () => cached,
		fetchTraces: async () => {
			const result = await call("traces");
			if (!(result.portfolioReadable ?? (result.lastUpdated !== null || result.trades.length > 0))) throw new LedgerUnreadable("portfolio.json unreadable");
			const snapshot = {
				workspaceKey: result.workspaceKey,
				signature: result.signature,
				trades: result.trades,
				rate: result.rate,
				rateSource: result.rateSource ?? null,
				ledgerReadable: result.ledgerReadable,
				omittedTradeRows: result.omittedTradeRows
			};
			const changed = cached === null || cached.workspaceKey !== snapshot.workspaceKey || cached.signature !== snapshot.signature || cached.rateSource !== snapshot.rateSource || cached.ledgerReadable !== snapshot.ledgerReadable || cached.omittedTradeRows !== snapshot.omittedTradeRows;
			cached = snapshot;
			return {
				snapshot,
				changed
			};
		}
	});
	const balanceListeners = /* @__PURE__ */ new Set();
	const balancesInjected = () => ({
		cachedBalances: () => cachedBalances,
		fetchBalances: async (force) => {
			const result = await call("balance", [force]);
			cachedBalances = result;
			for (const listener of balanceListeners) listener(result);
			return result;
		},
		subscribeBalances: (listener) => {
			balanceListeners.add(listener);
			return () => {
				balanceListeners.delete(listener);
			};
		}
	});
	const store = createDecisionMindStore();
	ctx.slots.inject("conversation.view", () => ctx.slots.register({
		name: "conversation.view",
		id: "decision-studio",
		order: 30,
		label: () => "Decision Mind",
		store,
		locale: LOCALE_NS,
		inject: injected
	}, DecisionMind));
	const balancesStore = createBalanceStore();
	if (typeof layout?.selectPanel === "function") {
		let cachedTaskQueue = null;
		const queueInjected = () => ({
			cachedTaskQueue: () => cachedTaskQueue,
			fetchTaskQueue: async (force) => {
				cachedTaskQueue = await call("taskQueue", [force]);
				return cachedTaskQueue;
			},
			fetchTaskStats: typeof studioRemote.taskStats === "function" ? (query) => call("taskStats", [
				query.days,
				query.since,
				query.patrol
			]) : void 0,
			runQueueAction: typeof studioRemote.queueAction === "function" ? (action, id, arg) => call("queueAction", [
				action,
				id,
				arg
			]) : void 0
		});
		const openFile = (path) => {
			const sidebar = ctx.get("sidebarRight");
			if (sidebar === void 0 || typeof sidebar.openResource !== "function") return {
				ok: false,
				reason: "no-service"
			};
			const session = sidebar.mounted?.getSnapshot();
			if (typeof session !== "string" || session === "") return {
				ok: false,
				reason: "no-session"
			};
			try {
				sidebar.openResource(_sessionFileAddress(session, path));
				return { ok: true };
			} catch (error) {
				return {
					ok: false,
					reason: "error",
					message: error instanceof Error ? error.message : String(error)
				};
			}
		};
		let workbenchTrigger = null;
		const rememberTrigger = (element) => {
			workbenchTrigger = element;
		};
		const closeWorkbench = () => {
			layout.selectPanel(null);
			if (typeof window === "undefined") return;
			const narrow = typeof window.matchMedia === "function" && window.matchMedia("(max-width: 767px)").matches;
			if (narrow) layout.toggleSidebar?.();
			const focus = () => {
				workbenchTrigger?.focus({ preventScroll: true });
			};
			if (typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(focus);
			if (narrow) setTimeout(focus, 260);
		};
		const workbenchInjected = () => ({
			...queueInjected(),
			...balancesInjected(),
			closeWorkbench,
			openFile
		});
		const label = () => typeof ctx.locale.bind === "function" ? ctx.locale.bind(LOCALE_NS)("signal.icon") : dictionaries.en["signal.icon"] ?? "";
		ctx.slots.inject("main", () => ctx.slots.register({
			name: "main",
			key: WORKBENCH_PANEL,
			locale: LOCALE_NS,
			inject: workbenchInjected
		}, WorkbenchPage));
		ctx.slots.inject("sidebar.panellist", () => ctx.slots.register({
			name: "sidebar.panellist",
			id: WORKBENCH_PANEL,
			order: 10,
			label,
			locale: LOCALE_NS,
			inject: () => ({
				...queueInjected(),
				...balancesInjected(),
				rememberTrigger
			})
		}, WorkbenchIcon));
	} else ctx.slots.inject("conversation.session.header.utilities", () => ctx.slots.register({
		name: "conversation.session.header.utilities",
		id: "provider-balance",
		order: 90,
		store: balancesStore,
		locale: LOCALE_NS,
		inject: balancesInjected
	}, ProviderBalanceChip));
}

    Object.assign(exports, { BALANCE_BADGE_MS, DETAIL_ACTIONS, DETAIL_FIELDS, DETAIL_FOLDED, DETAIL_SECTIONS, DecisionMind, FACT_CELL, FACT_ORDER, LOCALE_NS, ProviderBalanceChip, RESIDENT_CHIPS, ROW_KINDS, STATE_ROLES, WORKBENCH_EFFECTS, WORKBENCH_PANEL, WORKBENCH_SHEETS, WORKBENCH_TABS, WORKBENCH_TRANSITIONS, WorkbenchIcon, WorkbenchPage, _agentLabel, _balanceCadence, _balanceNote, _cleanReport, _costOf, _describeAction, _displayEntry, _endedState, _fmtMoney, _fmtPct, _fmtTokens, _modelView, _notifyState, _panelSources, _patrolReason, _poolPosition, _queueHeadline, _queueState, _readUtf8, _richText, _rowDisplay, _sessionFileAddress, _slotLanes, _slotOf, _taskState, _taskStatus, _traceKeys, _usedLevel, apply, cleanBalanceMessage, createBalanceStore, createDecisionMindStore, createTranslator, dictionaries, effectsFor, firstSentence, initialWorkbenchState, inject, isLegalWorkbenchAction, localStampMs, modelFact, panelDigest, panelModel, patrolRuns, providerAlerts, providerRowView, providerRowsView, providerSignal, reduceWorkbench, resetStampOf, roundFiled, signalView, splitPending, statsView, t1ChipClass, t1NodeClass, taskTitle, verdictOf, waitLong, waitShort, waitSpoken, windowLabelOf, windowsOf, workbenchSubscriptions });
    return module.exports;
  }
});
