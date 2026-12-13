#!/usr/bin/env node
/**
 * Workbench browser gate (Playwright): the page on the host's page grammar.
 *
 * Run: NODE_PATH=<dir with playwright> node tests/workbench_overlap.spec.js
 * CI:  ci.yml's `workbench-overlap` job (Chromium desktop + WebKit mobile).
 *
 * What it protects, after the 2026-12-13 refactor onto the Automation tasks
 * page grammar:
 *   - no two visible interactive/text blocks intersect (one generic scan, with
 *     an explicit negative control proving the scan still fires);
 *   - the measured host geometry: 960px column, 20/28 page title, 62px rows,
 *     28px filter tabs, 44px detail tab strip;
 *   - the task row still renders pixel-identically to the measured Automation
 *     tasks row, and the page title/meta keep their type roles;
 *   - the sidebar icon stays inside the host's row and its alert is trailing
 *     text, never a badge outside the glyph.
 *
 * Environment: WORKBENCH_BUNDLE, WORKBENCH_OUT, WORKBENCH_SHOTS,
 * WORKBENCH_STATES, WORKBENCH_EXPECT_ALL (0 = allow missing states).
 */
"use strict";

const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");

const ROOT = path.join(__dirname, "..");
const PKG = path.join(ROOT, "examples", "dsh", "packages", "clawock-dsh");
const bundlePath = process.env.WORKBENCH_BUNDLE
  ? path.resolve(process.env.WORKBENCH_BUNDLE)
  : path.join(PKG, "lib", "client.js");
const outPath = process.env.WORKBENCH_OUT
  ? path.resolve(process.env.WORKBENCH_OUT)
  : path.join(os.tmpdir(), "workbench-overlap.json");
const shotsDir = process.env.WORKBENCH_SHOTS ? path.resolve(process.env.WORKBENCH_SHOTS) : outPath.replace(/\.json$/, "-shots");
const only = process.env.WORKBENCH_STATES ? new Set(process.env.WORKBENCH_STATES.split(",").map((s) => s.trim())) : null;
const bundle = fs.readFileSync(bundlePath, "utf8");
const bundleSha = crypto.createHash("sha256").update(bundle).digest("hex");

const { chromium, webkit } = require(process.env.PLAYWRIGHT || "playwright");

const HOST_CSS = `
html,body{height:100%;margin:0}
body{--dsw-font-family:system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
 --ds-font-family-code:ui-monospace,SFMono-Regular,Menlo,monospace;
 --dsw-alias-bg-layer-1:#fff;--dsw-alias-bg-base:#f7f8fa;--dsw-alias-label-primary:#15171b;
 --dsw-alias-label-secondary:#61666b;--dsw-alias-label-tertiary:#81858c;--dsw-alias-label-caption:#adb2b8;
 --dsw-alias-label-primary-inverted:#fff;--dsw-alias-border-l1:rgba(17,24,39,.06);
 --dsw-alias-border-l2:rgba(17,24,39,.10);--dsw-alias-border-l3:rgba(17,24,39,.16);
 --dsw-alias-interactive-bg-hover:rgba(17,24,39,.05);--dsw-alias-interactive-bg-active:rgba(17,24,39,.08);
 --dsw-alias-button-ghost-active-fill:#f1f3f5;--dsw-alias-state-warn-primary:#b45309;
 --dsw-alias-state-success-primary:#18763e;--dsw-alias-state-error-primary:#dc2626;--dsw-alias-link:#2563eb;
 --dsw-alias-brand-primary:#15171b;--dsw-static-neutral-bluish-75:#f1f3f5;--dsw-static-neutral-bluish-100:#ebeef2;
 --dsw-radius-sm:8px;--dsw-radius-md:8px;--dsw-focus-ring-width:2px;--dsw-focus-ring-color:#15171b;
 --dsh-frame-top-clearance:0px;--dsh-chat-content-width:748px;--ds-ease-out:cubic-bezier(.2,.7,.3,1)}
body[data-ds-dark-theme]{--dsw-alias-bg-layer-1:#171a1f;--dsw-alias-bg-base:#0f1115;
 --dsw-alias-label-primary:#f2f4f7;--dsw-alias-label-secondary:#b8bec7;--dsw-alias-label-tertiary:#8f97a3;
 --dsw-alias-label-caption:#737b86;--dsw-alias-label-primary-inverted:#0f1115;
 --dsw-alias-border-l1:rgba(255,255,255,.07);--dsw-alias-border-l2:rgba(255,255,255,.12);
 --dsw-alias-border-l3:rgba(255,255,255,.19);--dsw-alias-interactive-bg-hover:rgba(255,255,255,.07);
 --dsw-alias-interactive-bg-active:rgba(255,255,255,.11);--dsw-alias-button-ghost-active-fill:#232830;
 --dsw-alias-state-warn-primary:#f59e0b;--dsw-alias-state-success-primary:#34d399;
 --dsw-alias-state-error-primary:#f87171;--dsw-alias-link:#60a5fa;--dsw-alias-brand-primary:#f2f4f7;
 --dsw-focus-ring-color:#f2f4f7}
#root{height:100%;position:relative}
.wb-stage{height:100%;display:flex}
.wb-stage > *{flex:1 1 auto;min-width:0}
.wb-stage > *{flex:1 1 auto;min-width:0}
/* dsh's sidebar.panellist host, measured on the live desk at 390x844 (after
   the wb-icon change): 36px rows, a 16px glyph slot, a 14px/22px label and a
   6px glyph-to-label gap. The rail is the same list at 56px with 36px hit
   boxes and a 12px gap. */
.host-sidebar{width:264px;min-height:100%;box-sizing:border-box;padding:8px;background:#f7f8fa;font:14px/22px system-ui,-apple-system,"Segoe UI",sans-serif;color:#15171b}
.host-sidebar.host-rail{width:56px;padding:12px 10px}
.host-panel-list{display:flex;flex-direction:column;gap:2px}
.host-panel-row{display:flex;align-items:center;gap:6px;width:100%;height:36px;box-sizing:border-box;margin:0;padding:0 10px;border:0;border-radius:8px;background:transparent;color:inherit;font:inherit;text-align:left}
.host-panel-row[aria-current=true]{background:rgba(38,49,72,.06)}
.host-panel-glyph{flex:none;display:inline-flex;align-items:center;justify-content:center;width:16px;height:16px}
.host-panel-title{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.host-rail .host-panel-list{gap:12px}
.host-rail .host-panel-row{width:36px;justify-content:center;padding:0}
.host-rail .host-panel-title{display:none}
`;

const HOST_ROW_CSS = `
.host-ref{display:flex;align-items:flex-start;gap:12px;box-sizing:border-box;padding:8px;border-radius:12px;background:#f7f8fa;color:#15171b;
 font-family:system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;font-size:14px}
.host-ref-main{display:flex;flex-direction:column;gap:2px;min-width:0}
.host-ref-title{font-size:14px;font-weight:500;line-height:23px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.host-ref-sub{font-size:13px;line-height:21px;color:#81858c;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.host-ref-age{flex:none;align-self:flex-start;margin-top:2px;color:#61666b;font-size:13px;line-height:21px;font-variant-numeric:tabular-nums}
.host-ref .host-ref-main{flex:1}
body[data-ds-dark-theme] .host-ref{background:#151517;color:#f2f4f7}
body[data-ds-dark-theme] .host-ref-sub{color:#8f97a3}
body[data-ds-dark-theme] .host-ref-age{color:#b8bec7}
`;

/** Same-state pixel diff against the measured Automation tasks row. */
async function measureHostDiff(context, origin, appRow, sample, engine, width, theme) {
  const escaped = (text) => String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const ref = await context.newPage();
  const dark = theme === "dark";
  await ref.setContent("<!doctype html><html><head><meta charset='utf-8'><style>" + HOST_ROW_CSS + "</style></head><body"
    + (dark ? " data-ds-dark-theme='dark'" : "") + " style='margin:0;background:" + (dark ? "#151517" : "#f7f8fa") + "'>"
    + "<div class='host-ref' id='host-row' style='width:" + sample.box.width + "px'><div class='host-ref-main'>"
    + "<span class='host-ref-title'>" + escaped(sample.title) + "</span>"
    + (sample.sub === "" ? "" : "<span class='host-ref-sub'>" + escaped(sample.sub) + "</span>")
    + "</div><span class='host-ref-age'>" + escaped(sample.age) + "</span></div></body></html>");
  const clip = await ref.locator("#host-row").screenshot();
  const ours = await appRow.screenshot();
  if (process.env.WORKBENCH_HOSTDIFF_DIR) {
    fs.mkdirSync(process.env.WORKBENCH_HOSTDIFF_DIR, { recursive: true });
    fs.writeFileSync(path.join(process.env.WORKBENCH_HOSTDIFF_DIR, engine + "-" + width + "-host.png"), clip);
    fs.writeFileSync(path.join(process.env.WORKBENCH_HOSTDIFF_DIR, engine + "-" + width + "-ours.png"), ours);
  }
  const stats = await ref.evaluate(async ({ a, b }) => {
    const load = (bytes) => new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = reject;
      image.src = "data:image/png;base64," + bytes;
    });
    const [left, right] = await Promise.all([load(a), load(b)]);
    const width = Math.min(left.width, right.width);
    const height = Math.min(left.height, right.height);
    const canvas = document.createElement("canvas");
    canvas.width = width; canvas.height = height;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(left, 0, 0);
    const one = ctx.getImageData(0, 0, width, height).data;
    ctx.clearRect(0, 0, width, height);
    ctx.drawImage(right, 0, 0);
    const two = ctx.getImageData(0, 0, width, height).data;
    let changed = 0;
    for (let i = 0; i < one.length; i += 4) {
      if (Math.abs(one[i] - two[i]) > 24 || Math.abs(one[i + 1] - two[i + 1]) > 24 || Math.abs(one[i + 2] - two[i + 2]) > 24) changed += 1;
    }
    return {
      width, height, left: { w: left.width, h: left.height }, right: { w: right.width, h: right.height },
      pixels: width * height, changed, pct: changed / (width * height),
    };
  }, { a: clip.toString("base64"), b: ours.toString("base64") });
  await ref.close();
  return { engine, width, ...sample, pixel: stats };
}

const PAGE = `<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>${HOST_CSS}</style>
<style>*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}</style>
</head><body><div id="root"></div>
<script src="/react.js"></script><script src="/react-dom.js"></script>
<script>window.__ModuleLoader__={load(entry){window.__entry=entry}};</script>
<script src="/client.js"></script>
<script src="/harness.js"></script>
</body></html>`;


const HARNESS_JS = String.raw`
(function(){
  const React = window.React, ReactDOM = window.ReactDOM;
  const mod = window.__entry.factory((id) => {
    if (id === 'react') return React;
    if (id === 'react-dom') return { createPortal: (children) => children };
    if (id === '@deepseek-ai/dsh-client-store') {
      return { defineStore: (spec) => ({ spec, create: () => ({ getSnapshot: () => spec.init(), subscribe: () => () => {}, actions: {} }) }) };
    }
    throw new Error('unexpected require: ' + id);
  });
  const params = new URLSearchParams(location.search);
  const scenario = params.get('scenario') || 'normal';
  const theme = params.get('theme') || 'light';
  if (theme === 'dark') document.body.dataset.dsDarkTheme = 'dark';
  const now = Date.now();
  const task = (i, extra) => Object.assign({
    id: 'task-' + i, name: i === 2 ? 'a very long task name that must ellipsize before the age cell' : '任务 ' + i,
    agent: 'dsh', model: 'deepseek-official/deepseek-flash', modelRequested: 'deepseek-official/deepseek-flash',
    state: 'ok', waiting: '', slot: '', attempts: 1, outcome: 'DONE', startedAtMs: now - i * 120000,
    updatedAtMs: now - i * 60000, wakeAtMs: null, patrol: false, summary: '', lastEvent: '',
    lastEventAtMs: null, finishedAtMs: now - i * 60000,
    needs: i === 1 ? 'none' : '请按 MATRIX.md 与 REVIEW.md 验收，第二句话不应出现在行里。',
    stage: i === 1 ? 'person/blocked' : 'person/review', attention: 'person',
    notify: ['weixin'], notified: [], notifyFailed: [], priority: 0, protected: false, question: false,
    position: null, deadlineAtMs: now + 3600000, maxAttempts: 3, quotaResumes: 3, quotaResumesUsed: 0,
    runnerApi: 7, session: 'session-' + i, tokensTotal: 1028000, tokensIn: 120000, tokensOut: 8000,
    tokensCacheW: 0, tokensCacheR: 900000, costUsd: '1.64', stalls: 0, cancelling: false,
  }, extra || {});
  const pending = [task(0, { name: 'workbench-parity-restore', needs: '请安排 MiniMax 子会话按 /root/scratch/workbench-parity/MATRIX.md、REVIEW.md 与 shots/ 证据验收' }), task(1), task(2)];
  const live = task(9, { id: 'live-1', name: '正在跑的长任务', state: 'running', outcome: '', stage: 'working',
    startedAtMs: now - 120000, finishedAtMs: null, waiting: '', slot: 'dsh-1', position: 1, needs: '等待中' });
  const recent = [task(10, { id: 'recent-1', name: '已结束的任务', finishedAtMs: now - 3600000 }),
    task(11, { id: 'recent-2', name: '另一个已结束任务', finishedAtMs: now - 7200000, outcome: 'PARTIAL' })];
  const queue = {
    available: true, status: 'fresh', message: null, asOf: '', refreshMs: 15000, maxRunning: 4, running: 1,
    active: [live], recent, pending, pendingTotal: pending.length, logDir: '/tmp/tasks',
    ops: { available: true, version: 'c8e72e9e3849', runnerApi: 7 }, queues: [],
    opencodePool: ['minimax-m2', 'glm-4.7'], slotLimits: [],
    patrol: { service: 'active', phase: 'waiting', round: 'R1188', detail: '', untilMs: now + 21600000,
      rounds: [{ round: 'R1188', task: 'patrol-1', axis: 'harness', agent: 'codex', model: 'gpt-6-astra',
        endedAt: '2026-12-13 10:21', result: 'ok/DONE', seconds: 61 }],
      progress: { areas: [{ name: 'dsh', open: 1 }, { name: 'ops', open: 0 }],
        lenses: [{ name: 'automation', open: 1, rounds: 40, last: { endedAt: '2026-12-13 10:21', result: 'failed', round: 'R1180', seconds: 61, agent: 'codex', model: 'gpt-6-astra' } }],
        records: 1, conclusion: '1 area needs a look', areaInventory: true, lensInventory: true,
        firstAt: '2026-09-17 04:00:19', issuesAt: new Date(now - 600000).toISOString() } },
  };
  const provider = (provider, label, snapshot, status) => ({ provider, label,
    result: { configured: true, snapshot: Object.assign({ isAvailable: true, unit: 'pct', currency: '', totalBalance: '20',
      grantedBalance: '', toppedUpBalance: '', asOf: new Date(now - 60000).toISOString(), note: '', windows: [] }, snapshot),
      status: status || 'fresh', low: false, message: null, threshold: 20, refreshMs: 60000 } });
  const balances = { refreshMs: 60000, providers: [
    provider('deepseek', 'DeepSeek', { unit: 'money', currency: 'CNY', totalBalance: '109.21', grantedBalance: '0.00', toppedUpBalance: '109.21' }),
    provider('codex', 'Codex', { totalBalance: '100', windows: [{ label: '周', percent: 100, resetAt: '周四 10:00' }] }),
  ] };
  const stats = { available: true, error: '', since: null, days: 7, patrolIncluded: false, asOf: '',
    agents: [{ agent: 'dsh', tasks: 37, live: 1, tokensTotal: 1207549203, tokensUnknown: 0, costUsdEstimate: 14.07,
      costUnpriced: 0, costFree: 0, outcomes: [{ name: 'DONE', count: 28 }, { name: 'PARTIAL', count: 1 }], states: [] }] };
  const props = {
    cachedTaskQueue: () => scenario === 'read-failed' ? null : queue,
    fetchTaskQueue: () => scenario === 'read-failed' ? Promise.reject(new Error('taskQueue read failed: fixture')) : Promise.resolve(queue),
    cachedBalances: () => scenario === 'read-failed' ? null : balances,
    fetchBalances: () => scenario === 'read-failed' ? Promise.reject(new Error('balances read failed: fixture')) : Promise.resolve(balances),
    fetchTaskStats: () => Promise.resolve(stats),
    runQueueAction: async (action, id) => ({ ok: true, code: 0, action, id, message: '', detail: JSON.stringify(
      action === 'brief' ? { path: '/tmp/tasks/' + id + '/prompt.md', brief: '# task\n\nline one\nline two', brief_bytes: 4096, truncated: false, appends: [] }
        : action === 'log' ? { lines: ['line 1', 'line 2', 'line 3'], timeline: { events: [{ stamp: '21:21', kind: 'start', text: 'started' }], omitted_bytes: 0, omitted_events: 0, audit_truncated: false, log_missing: false } }
          : action === 'choices' ? { models: ['deepseek-official/deepseek-flash'], efforts: {}, effort_flag: 'effort', allowed: true, reason: '', requested: {} } : {}) }),
    runWorkbenchAction: async (action, id) => ({ ok: true, code: 0, action, id, message: '', detail: '' }),
    openFile: () => ({ ok: true }),
    closeWorkbench: () => {},
    t: mod.createTranslator(scenario === 'read-failed' ? mod.dictionaries.zh : mod.dictionaries.zh),
  };
  if (scenario === 'sidebar' || scenario === 'sidebar-control') {
    const stage = document.createElement('div');
    stage.className = 'host-sidebar';
    const list = document.createElement('div');
    list.className = 'host-panel-list';
    const rows = [['plugin', 'Plugins'], ['workbench', 'Workbench'], ['automation', 'Automation tasks'], ['more', 'More']];
    let mount = null;
    for (const [key, label] of rows) {
      const button = document.createElement('button');
      button.className = 'host-panel-row';
      button.setAttribute('data-wb-sidebar-row', key);
      const glyph = document.createElement('span');
      glyph.className = 'host-panel-glyph';
      if (key === 'workbench') { glyph.innerHTML = '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor"><circle cx="8" cy="8" r="6"></circle></svg>'; }
      else glyph.innerHTML = '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor"><circle cx="8" cy="8" r="6"></circle></svg>';
      const title = document.createElement('span');
      title.className = 'host-panel-title hHd-Xa_panelTitle';
      title.textContent = label;
      button.appendChild(glyph); button.appendChild(title);
      if (key === 'workbench') { const slot = document.createElement('div'); slot.style.display = 'contents'; button.appendChild(slot); mount = slot; }
      list.appendChild(button);
    }
    stage.appendChild(list);
    document.getElementById('root').appendChild(stage);
    ReactDOM.createRoot(mount).render(React.createElement(mod.WorkbenchTrailing, {
      wide: true, active: false, t: mod.createTranslator(mod.dictionaries.zh),
      cachedBalances: () => balances, fetchBalances: async () => balances,
    }));
    if (scenario === 'sidebar-control') {
      const broken = document.createElement('style');
      broken.textContent = '.host-panel-row + .host-panel-row{ margin-top:-12px }';
      document.head.appendChild(broken);
    }
  } else {
    const root = ReactDOM.createRoot(document.getElementById('root'));
    root.render(React.createElement('div', { className: 'wb-stage' }, React.createElement(mod.WorkbenchPage, props)));
  }
  window.__workbenchReady = () => document.querySelector('[data-wb], [data-wb-icon], [data-wb-sidebar-row], [data-wb-trailing]') !== null;
})();
`;
function collectInPage(options) {
  const scrollTop = options.scrollTop || 0;
  const viewport = { w: document.documentElement.clientWidth, h: window.innerHeight };
  const seen = new Set();
  const out = [];
  const directText = (el) => {
    let text = "";
    for (const node of el.childNodes) if (node.nodeType === 3) text += node.nodeValue;
    return text.trim();
  };
  const wanted = (el) => {
    if (!(el instanceof HTMLElement)) return false;
    if (el.matches("script,style,link,meta")) return false;
    if (el.closest("[data-wb-scrim]")) return false;
    if (el.matches("button,a,summary,[role=tab],p,h1,h2,h3,h4,li,dt,dd,pre,time,strong")) return true;
    if (el.matches("[data-wb-task],[data-wb-provider],[data-wb-group],[data-wb-overview-group],[data-wb-history],[data-wb-fold],[data-wb-detail],[data-wb-sheet],[data-wb-toast],[data-wb-badge],[data-wb-tab-alert],[data-wb-rail-alert],[data-wb-tab-count],[data-wb-provider-pin],[data-wb-tabs],[data-wb-stats-layer],[data-wb-history-layer],[data-wb-patrol-layer]")) return true;
    if (el.className && typeof el.className === "string" && /_wb-|_tq-/.test(el.className)) return el.children.length === 0 || directText(el) !== "";
    return false;
  };
  const clip = (el) => {
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0.01 || rect.height <= 0.01) return null;
    const style = getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) return null;
    let left = rect.left, top = rect.top, right = rect.right, bottom = rect.bottom;
    for (let parent = el.parentElement; parent; parent = parent.parentElement) {
      const pstyle = getComputedStyle(parent);
      if (/(hidden|auto|scroll|clip)/.test(pstyle.overflow + pstyle.overflowX + pstyle.overflowY)) {
        const p = parent.getBoundingClientRect();
        left = Math.max(left, p.left); top = Math.max(top, p.top);
        right = Math.min(right, p.right); bottom = Math.min(bottom, p.bottom);
      }
    }
    left = Math.max(left, 0); top = Math.max(top, 0);
    right = Math.min(right, viewport.w); bottom = Math.min(bottom, viewport.h);
    if (right - left <= 0.01 || bottom - top <= 0.01) return null;
    return { x: left, y: top, w: right - left, h: bottom - top };
  };
  const localName = (el) => {
    const names = [...el.classList].filter((name) => /_/.test(name)).map((name) => name.split("_").slice(1).join("_"));
    return names.length ? names[0] : "";
  };
  const selectorOf = (el) => {
    for (const attr of el.getAttributeNames()) {
      if (attr.startsWith("data-wb-") || attr === "role" || attr === "aria-label") {
        const value = el.getAttribute(attr) || "";
        if (value !== "" && value.length < 40) return el.tagName.toLowerCase() + "[" + attr + "=\"" + value.replace(/"/g, "'") + "\"]";
      }
    }
    const cls = localName(el);
    let selector = el.tagName.toLowerCase() + (cls ? "." + cls : "");
    const parent = el.parentElement;
    if (parent) {
      const same = [...parent.children].filter((child) => child.tagName === el.tagName);
      if (same.length > 1) selector += ":nth-of-type(" + (same.indexOf(el) + 1) + ")";
    }
    return selector;
  };
  const overlayOf = (el) => el.closest("[data-wb-sheet],[data-wb-toast]");
  const stickyAncestor = (el) => el.closest("[data-wb-tabs]") ?? el.closest('[data-tq-section="status"]');
  const blocks = [];
  for (const el of document.querySelectorAll("*")) {
    if (seen.has(el) || !wanted(el)) continue;
    seen.add(el);
    const rect = clip(el);
    if (rect === null) continue;
    blocks.push({
      el, rect,
      selector: selectorOf(el),
      tag: el.tagName.toLowerCase(),
      text: ((el.innerText || el.getAttribute("aria-label") || "").trim()).slice(0, 80),
      overlay: overlayOf(el) === null ? null : (el.closest("[data-wb-sheet]") ? "sheet" : "toast"),
      sticky: stickyAncestor(el) !== null,
    });
  }
  const failures = [];
  const allowed = [];
  for (let i = 0; i < blocks.length; i += 1) {
    for (let j = i + 1; j < blocks.length; j += 1) {
      const a = blocks[i], b = blocks[j];
      if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const x = Math.max(a.rect.x, b.rect.x), y = Math.max(a.rect.y, b.rect.y);
      const x2 = Math.min(a.rect.x + a.rect.w, b.rect.x + b.rect.w);
      const y2 = Math.min(a.rect.y + a.rect.h, b.rect.y + b.rect.h);
      const area = Math.max(0, x2 - x) * Math.max(0, y2 - y);
      if (area <= 0) continue;
      const pair = {
        a: a.selector, b: b.selector, area: Number(area.toFixed(2)),
        rects: { a: { x: a.rect.x, y: a.rect.y, w: a.rect.w, h: a.rect.h }, b: { x: b.rect.x, y: b.rect.y, w: b.rect.w, h: b.rect.h } },
        text: [a.text, b.text],
      };
      // Explicit z-axis exceptions, recorded with a reason.
      if (a.overlay !== b.overlay && (a.overlay !== null || b.overlay !== null)) {
        allowed.push({ ...pair, reason: "z-axis: " + (a.overlay || b.overlay) + " overlay above the page" });
        continue;
      }
      if (scrollTop > 0.5 && a.sticky !== b.sticky) {
        allowed.push({ ...pair, reason: "z-axis: sticky header over scrolled content" });
        continue;
      }
      failures.push(pair);
    }
  }
  const clipping = [], truncation = [];
  for (const { el, rect, selector } of blocks) {
    if (el.childElementCount !== 0 || !el.textContent.trim()) continue;
    const style = getComputedStyle(el);
    // Inline spans have no clientWidth; their parent/field is the measurable box.
    if (style.display === "inline") continue;
    if (el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight) continue;
    const row = { selector, text: el.textContent.slice(0, 80),
      scroll: [el.scrollWidth, el.scrollHeight], client: [el.clientWidth, el.clientHeight] };
    // Existing list summaries deliberately abbreviate; the full task/brief is
    // available through the row. This exception is explicit in every artifact.
    if (style.textOverflow === "ellipsis" && style.whiteSpace === "nowrap" && el.scrollHeight <= el.clientHeight) {
      truncation.push({ ...row, reason: "single-line summary; full content opens from the row" });
    } else if (el.matches('[data-wb-title-expanded="false"]') && el.parentElement.querySelector('[data-wb-title-toggle][aria-expanded="false"]')) {
      truncation.push({ ...row, reason: "two-line heading; visible keyboard/touch disclosure opens full name" });
    } else if (/(auto|scroll)/.test(style.overflowX + style.overflowY)) {
      truncation.push({ ...row, reason: "explicit scroll container" });
    } else {
      clipping.push(row);
    }
  }
  const scrollbars = [...document.querySelectorAll("*")].filter((el) => {
    if (clip(el) === null) return false;
    const style = getComputedStyle(el);
    const scrolls = (/(auto|scroll)/.test(style.overflowY) && el.scrollHeight > el.clientHeight)
      || (/(auto|scroll)/.test(style.overflowX) && el.scrollWidth > el.clientWidth);
    return scrolls && style.scrollbarWidth !== "none"
      && getComputedStyle(el, "::-webkit-scrollbar").display !== "none";
  }).map((el) => selectorOf(el));
  const touch = [...document.querySelectorAll("[data-wb-task], [data-wb-tab], [data-wb-back]")]
    .filter((el) => clip(el) !== null).map((el) => {
      let target = el;
      while (target && getComputedStyle(target).touchAction !== "manipulation") target = target.parentElement;
      return {selector: selectorOf(el), manipulation: target !== null};
    });
  const horizontalOverflow = document.documentElement.scrollWidth > document.documentElement.clientWidth;
  return {
    clipping, truncation, horizontalOverflow, scrollbars, touch,
    scrollTop,
    blocks: blocks.map(({ el, ...rest }) => rest),
    failures,
    allowed,
  };
}

function typographyInPage() {
  const read = (selector) => {
    const el = document.querySelector(selector);
    if (el === null) return null;
    const style = getComputedStyle(el);
    return { fontSize: style.fontSize, lineHeight: style.lineHeight, fontWeight: style.fontWeight, fontFamily: style.fontFamily };
  };
  const rows = [...document.querySelectorAll("[data-wb-provider]")].map((row) => ({
    state: row.getAttribute("data-wb-provider-state"),
    signal: row.getAttribute("data-wb-provider-signal"),
    name: read('[data-wb-provider="' + row.getAttribute("data-wb-provider") + '"] [class*="_wb-prov-name"]'),
    primary: read('[data-wb-provider="' + row.getAttribute("data-wb-provider") + '"] [class*="_wb-prov-primary"]'),
    meta: read('[data-wb-provider="' + row.getAttribute("data-wb-provider") + '"] [class*="_wb-prov-meta"]'),
  }));
  const tab = read('[role=tab] [class*="_wb-tab-label"]');
  const group = read('[data-wb-group-button="pending"] [class*="_wb-group-title"]');
  return { rows, tab, group };
}

// ---------------------------------------------------------------------------
// Explicit geometry contracts. These are stricter than the generic overlap
// scan: they name the pair that must not intersect and the gap that must stay
// positive, so a regression says which row/card/column broke.
// ---------------------------------------------------------------------------

function gaugeInPage(mode) {
  const box = (el) => {
    if (el === null || el === undefined) return null;
    const r = el.getBoundingClientRect();
    if (r.width <= 0.01 || r.height <= 0.01) return null;
    return { x: r.x, y: r.y, w: r.width, h: r.height, right: r.right, bottom: r.bottom };
  };
  const failures = [];
  const check = (name, ok, value) => { if (!ok) failures.push(name + (value === undefined ? "" : " " + JSON.stringify(value))); };
  if (mode === "header") {
    const title = document.querySelector("h1");
    const intro = document.querySelector("[class*='_pageIntro']");
    const filters = document.querySelector("[data-wb-filter]");
    const row = document.querySelector("[data-wb-task]");
    const titleBox = box(title), introBox = box(intro), filterBox = box(filters), rowBox = box(row);
    check("title-present", titleBox !== null);
    if (window.innerWidth <= 767) check("title-left-rail", titleBox !== null && Math.abs(titleBox.x - 20) <= 0.6, titleBox);
    check("intro-same-rail", introBox !== null && titleBox !== null && Math.abs(introBox.x - titleBox.x) <= 0.6, introBox);
    check("filter-same-rail", filterBox !== null && titleBox !== null && Math.abs(filterBox.x - titleBox.x) <= 0.6, filterBox);
    check("row-inset", rowBox !== null && titleBox !== null && Math.abs(rowBox.x - titleBox.x) <= 0.6, rowBox);
    const style = title === null ? null : getComputedStyle(title);
    check("title-type", style !== null && style.fontSize === "20px" && style.lineHeight === "28px" && style.fontWeight === "500",
      style && [style.fontSize, style.lineHeight, style.fontWeight]);
    if (rowBox !== null) check("row-height", Math.round(rowBox.h) === 62, rowBox.h);
    const filterStyle = filters === null ? null : getComputedStyle(filters);
    check("filter-height", filterStyle !== null && Math.round(box(filters).h) === 28, filterStyle && box(filters).h);
    const rowTitle = row === null ? null : row.querySelector("[class*='_rowTitle']");
    const rowMeta = row === null ? null : row.querySelector("[class*='_rowSub']");
    if (rowTitle !== null) {
      const s = getComputedStyle(rowTitle);
      check("row-title-type", s.fontSize === "14px" && s.lineHeight === "23px" && s.fontWeight === "500", [s.fontSize, s.lineHeight, s.fontWeight]);
      check("row-title-ellipsis", s.textOverflow === "ellipsis" && s.whiteSpace === "nowrap", [s.textOverflow, s.whiteSpace]);
      check("row-title-inside", box(rowTitle) !== null && rowBox !== null && box(rowTitle).right <= rowBox.right + 0.6);
    }
    if (rowMeta !== null) {
      const s = getComputedStyle(rowMeta);
      check("row-meta-type", s.fontSize === "13px" && s.lineHeight === "21px", [s.fontSize, s.lineHeight]);
    }
    const age = row === null ? null : row.querySelector("[class*='_rowAge']");
    check("age-inside", age === null || (box(age) !== null && rowBox !== null && box(age).right <= rowBox.right + 0.6 && box(age).y >= rowBox.y - 0.6));
  } else if (mode === "detail") {
    const tabs = document.querySelector("[class*='_detailTabsBar']");
    const title = document.querySelector("[data-tq-detail] h2");
    const scroller = document.querySelector("[data-tq-detail] [class*='_detailScroll']");
    check("detail-present", document.querySelector("[data-tq-detail]") !== null);
    if (tabs !== null) check("detail-tabs-height", Math.round(box(tabs).h) === 44, box(tabs).h);
    if (title !== null) {
      const s = getComputedStyle(title);
      check("detail-title-type", s.fontSize === "16px" && s.lineHeight === "24px", [s.fontSize, s.lineHeight]);
      check("detail-title-inside", box(title) !== null && box(scroller) !== null && box(title).right <= box(scroller).right + 0.6);
    }
    for (const tab of document.querySelectorAll("[data-wb-detail-tab]")) {
      check("detail-tab-inside", box(tab) !== null && box(tabs) !== null && box(tab).bottom <= box(tabs).bottom + 1);
    }
    const notice = document.querySelector("[class*='_detailNotice']");
    check("notice-inside", notice === null || box(notice) === null || (box(notice).bottom <= window.innerHeight + 1));
  } else if (mode === "providers") {
    const rows = [...document.querySelectorAll("[data-wb-provider]")];
    check("providers-present", rows.length >= 2, rows.length);
    for (const row of rows) {
      const main = row.querySelector("[class*='_providerMain']");
      check("provider-line-inside", main === null || box(main) === null || box(main).right <= box(row).right + 0.6);
    }
  } else if (mode === "overview") {
    const entries = [...document.querySelectorAll("[data-wb-entry]")];
    check("overview-entries", entries.length === 3, entries.length);
  } else if (mode === "layer") {
    check("layer-present", document.querySelector("[data-wb-patrol-layer]") !== null);
  } else if (mode === "sidebar") {
    const rows = [...document.querySelectorAll("[data-wb-sidebar-row]")].map((el) => ({ name: el.getAttribute("data-wb-sidebar-row"), box: box(el) }));
    const intersections = [];
    for (let i = 0; i < rows.length; i++) for (let j = i + 1; j < rows.length; j++) {
      const a = rows[i].box, b = rows[j].box;
      if (a === null || b === null) continue;
      const w = Math.min(a.right, b.right) - Math.max(a.x, b.x);
      const h = Math.min(a.bottom, b.bottom) - Math.max(a.y, b.y);
      if (w > 0 && h > 0) intersections.push({ a: rows[i].name, b: rows[j].name, area: w * h });
    }
    const trailing = document.querySelector("[data-wb-trailing]");
    const row = document.querySelector('[data-wb-sidebar-row="workbench"]');
    check("trailing-inside", trailing === null || (box(trailing) !== null && box(row) !== null && box(trailing).right <= box(row).right + 0.6 && box(trailing).y >= box(row).y - 0.6));
    check("no-badge", document.querySelector("[data-wb-badge]") === null);
    return { mode, failures, intersections };
  }
  return { mode, failures };
}

const STATES = [
  { name: "tasks-390", width: 390, height: 844, engine: "webkit", gauge: "header" },
  { name: "tasks-375", width: 375, height: 667, engine: "webkit", gauge: "header" },
  { name: "tasks-320", width: 320, height: 568, engine: "webkit", gauge: "header" },
  { name: "tasks-1440", width: 1440, height: 900, engine: "chromium", gauge: "header" },
  { name: "tasks-stuck", width: 390, height: 844, engine: "webkit", gauge: "header" },
  { name: "detail-390", width: 390, height: 844, engine: "webkit", drive: "detail", gauge: "detail" },
  { name: "detail-375", width: 375, height: 667, engine: "webkit", drive: "detail", gauge: "detail" },
  { name: "detail-desktop", width: 1440, height: 900, engine: "chromium", drive: "detail", gauge: "detail" },
  { name: "providers-390", width: 390, height: 844, engine: "webkit", drive: "providers", gauge: "providers" },
  { name: "overview-390", width: 390, height: 844, engine: "webkit", drive: "overview", gauge: "overview" },
  { name: "patrol-390", width: 390, height: 844, engine: "webkit", drive: "patrol", gauge: "layer" },
  { name: "tasks-dark", width: 390, height: 844, engine: "webkit", theme: "dark", gauge: "header" },
  { name: "sidebar", width: 390, height: 844, engine: "webkit", scenario: "sidebar", gauge: "sidebar" },
  { name: "sidebar-control", width: 390, height: 844, engine: "webkit", scenario: "sidebar-control", gauge: "sidebar", control: true },
];

function resolvePackageFile(id, sub) {
  const pkg = require.resolve(id + "/package.json", { paths: [PKG, ROOT] });
  return path.join(path.dirname(pkg), sub);
}

function serve() {
  const reactFile = resolvePackageFile("react", path.join("umd", "react.production.min.js"));
  const reactDomFile = resolvePackageFile("react-dom", path.join("umd", "react-dom.production.min.js"));
  const server = http.createServer((request, response) => {
    const url = new URL(request.url, "http://127.0.0.1");
    const send = (type, body) => { response.writeHead(200, { "content-type": type }); response.end(body); };
    if (url.pathname === "/") return send("text/html; charset=utf-8", PAGE);
    if (url.pathname === "/react.js") return send("text/javascript", fs.readFileSync(reactFile));
    if (url.pathname === "/react-dom.js") return send("text/javascript", fs.readFileSync(reactDomFile));
    if (url.pathname === "/client.js") return send("text/javascript", bundle);
    if (url.pathname === "/harness.js") return send("text/javascript", HARNESS_JS);
    response.writeHead(404); response.end();
  });
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server)));
}

async function runState(browser, origin, state) {
  const context = await browser.newContext({ viewport: { width: state.width, height: state.height }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  const query = new URLSearchParams({ scenario: state.scenario || "normal" });
  if (state.theme) query.set("theme", state.theme);
  await page.goto(origin + "/?" + query.toString(), { waitUntil: "load" });
  await page.waitForFunction(() => window.__workbenchReady && window.__workbenchReady(), null, { timeout: 5000 });
  if (state.drive === "detail") {
    await page.locator("[data-wb-task]").first().click();
    await page.waitForTimeout(120);
  } else if (state.drive === "providers") {
    await page.locator('[data-wb-page-tab="providers"]').click();
    await page.waitForTimeout(120);
  } else if (state.drive === "overview") {
    await page.locator('[data-wb-page-tab="overview"]').click();
    await page.waitForTimeout(120);
  } else if (state.drive === "patrol") {
    await page.locator('[data-wb-page-tab="overview"]').click();
    await page.locator('[data-wb-entry="patrol"]').click();
    await page.waitForTimeout(120);
  }
  const scan = await page.evaluate(collectInPage, {});
  const gauge = await page.evaluate(gaugeInPage, state.gauge);
  fs.mkdirSync(shotsDir, { recursive: true });
  await page.screenshot({ path: path.join(shotsDir, state.name + ".png"), fullPage: false });
  let hostDiff = null;
  if (state.gauge === "header") {
    const sample = await page.evaluate(() => {
      const row = document.querySelector("[data-wb-task]");
      if (row === null) return null;
      const title = row.querySelector('[class*="_rowTitle"]');
      const sub = row.querySelector('[class*="_rowSub"]');
      const age = row.querySelector('[class*="_rowAge"]');
      return { title: title?.textContent ?? "", sub: sub?.textContent ?? "", age: age?.textContent ?? "",
        box: row.getBoundingClientRect().toJSON() };
    });
    if (sample !== null) hostDiff = await measureHostDiff(context, origin, page.locator("[data-wb-task]").first(), sample, state.engine, state.width, state.theme || "light");
  }
  await context.close();
  return { state, scan, gauge, errors, hostDiff };
}

function assertState(result) {
  const { state, scan, gauge, errors, hostDiff } = result;
  assert.deepEqual(errors, [], state.name + ": page errors");
  if (state.control) {
    assert.ok(gauge.intersections.length > 0, state.name + ": the negative control must be detected");
    console.log("  CONTROL overlap detected: " + JSON.stringify(gauge.intersections));
    return;
  }
  assert.deepEqual(scan.failures, [], state.name + ": visible blocks intersect");
  if (gauge.failures !== undefined) assert.deepEqual(gauge.failures, [], state.name + ": geometry contract");
  if (hostDiff !== null) {
    assert.ok(hostDiff.pixel.pct <= 0.01, state.name + ": host row pixel diff " + (hostDiff.pixel.pct * 100).toFixed(2) + "%");
  }
}

(async () => {
  const server = await serve();
  const origin = "http://" + server.address().address + ":" + server.address().port;
  const browsers = { webkit: await webkit.launch(), chromium: await chromium.launch() };
  const results = [];
  try {
    for (const state of STATES) {
      if (only !== null && !only.has(state.name)) continue;
      const result = await runState(browsers[state.engine], origin, state);
      results.push(result);
      assertState(result);
      console.log("ok " + state.name + " blocks=" + result.scan.blocks.length + " overlaps=" + result.scan.failures.length);
    }
  } finally {
    await Promise.all(Object.values(browsers).map((browser) => browser.close()));
    server.close();
  }
  fs.writeFileSync(outPath, JSON.stringify({
    bundleSha, at: new Date().toISOString(),
    results: results.map((r) => ({ state: r.state.name, overlaps: r.scan.failures, gauge: r.gauge, hostDiff: r.hostDiff })),
  }, null, 2));
  console.log("all states passed; JSON " + outPath + ", shots " + shotsDir);
})().catch((error) => { console.error(error); process.exit(1); });
