#!/usr/bin/env node
/**
 * shoot_dashboard.js — build the README + OG evidence cards and capture the
 * per-tab dashboard frames for dashboard.gif.
 *
 *   node site/tools/shoot_dashboard.js
 *   python3 site/tools/assemble_dashboard_gif.py   # assembles the GIF from frames
 *
 * Env overrides:
 *   URL          live Pages origin (default https://kcnyu.github.io/clawock/)
 *   DATA_DIR     local directory holding dashboard.json & decision_audit.json
 *                (auto-detects data-plane/assets/data or assets/data, else fetches from URL)
 *   OUT_DIR      output directory (default site/assets/)
 *   FRAME_DIR    GIF frame directory (default .gifframes/)
 *   TMP_DIR      intermediates directory (default .gifframes/)
 *   CHROME_EXE   explicit Chromium binary path
 *   CAPTURE_GIF  set to '0' to skip GIF frame capture (scheduled weekly runs)
 *
 * Outputs:
 *   site/assets/social-card.png       1280x640 pearl editorial card + unclipped live Overview screenshot
 *   site/assets/shadow-backtest.png   1302x422 directional hit-rate evidence card (title, n, CI, unclipped x-axis)
 *   .gifframes/bottom-{tab}.png      separate end-of-page evidence
 *   .gifframes/f{tab}_0.png           per-tab 1280x720 first-screen captures -> assemble_dashboard_gif.py
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const URL = process.env.URL || 'https://kcnyu.github.io/clawock/';
const ROOT = path.resolve(__dirname, '../..');
const BRAND_MARK_SVG = fs.readFileSync(path.join(ROOT, 'site/assets/logo-mark.svg'), 'utf8')
  .replace('<svg ', '<svg class="brand-mark" ');
const OUT_DIR = process.env.OUT_DIR || path.join(ROOT, 'site/assets');
const FRAME_DIR = process.env.FRAME_DIR || path.join(ROOT, '.gifframes');
const TMP_DIR = process.env.TMP_DIR || path.join(ROOT, '.gifframes');
const CHROME_EXE = process.env.CHROME_EXE || undefined;
const CAPTURE_GIF = process.env.CAPTURE_GIF !== '0';
// Must match `TAB_COUNT` in assemble_dashboard_gif.py and the tabs in site/index.html.
const TABS = ['hero', 'drill', 'risk', 'market', 'plan', 'reflect'];
const MINUS = '\u2212';

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function fmtPct(v, digits = 2) {
  if (v == null || !Number.isFinite(Number(v))) return '—';
  const n = Number(v);
  return `${n < 0 ? MINUS : '+'}${Math.abs(n).toFixed(digits)}%`;
}

function fmtRate(v, digits = 1) {
  if (v == null || !Number.isFinite(Number(v))) return '—';
  return `${(Number(v) * 100).toFixed(digits)}%`;
}

function fmtDayShort(iso) {
  if (typeof iso !== 'string' || iso.length < 10) return String(iso || '');
  return iso.slice(5, 10);
}

function resolveLocalDataDir() {
  if (process.env.DATA_DIR && fs.existsSync(path.join(process.env.DATA_DIR, 'dashboard.json'))) {
    return process.env.DATA_DIR;
  }
  for (const rel of ['data-plane/assets/data', 'assets/data']) {
    const candidate = path.join(ROOT, rel);
    if (fs.existsSync(path.join(candidate, 'dashboard.json'))) return candidate;
  }
  return null;
}

async function loadJsonPayload(name) {
  const localDir = resolveLocalDataDir();
  if (localDir) {
    const file = path.join(localDir, name);
    if (fs.existsSync(file)) return JSON.parse(fs.readFileSync(file, 'utf8'));
  }
  const base = URL.replace(/\/+$/, '');
  const resp = await fetch(`${base}/assets/data/${name}`);
  if (!resp.ok) throw new Error(`failed to fetch ${name}: HTTP ${resp.status}`);
  return resp.json();
}

function extractBookSeries(dashboard, leg) {
  const cols = dashboard?.snapshots_columns;
  const rows = dashboard?.snapshots || [];
  const points = new Map();
  if (Array.isArray(cols)) {
    const dIdx = cols.indexOf('date');
    const vIdx = cols.indexOf(`${leg}_profit`);
    if (dIdx >= 0 && vIdx >= 0) {
      for (const r of rows) {
        const d = r[dIdx], v = r[vIdx];
        if (typeof d === 'string' && v != null && Number.isFinite(Number(v))) {
          points.set(d, Number(v));
        }
      }
    }
  } else {
    for (const r of rows) {
      const d = r?.date, v = r?.[`${leg}_profit`];
      if (typeof d === 'string' && v != null && Number.isFinite(Number(v))) {
        points.set(d, Number(v));
      }
    }
  }
  return [...points.entries()].sort((a, b) => a[0].localeCompare(b[0]));
}

function miniCurveSVG(points, color, gradId, w = 248, h = 92) {
  if (!points.length) return '';
  const vals = points.map(([, v]) => v);
  const lo = Math.min(...vals, 0), hi = Math.max(...vals, 0);
  const span = (hi - lo) || 1;
  const padX = 8, padY = 10;
  const px = i => padX + (points.length === 1 ? 0 : i * (w - padX * 2) / (points.length - 1));
  const py = v => (h - padY) - ((v - lo) / span) * (h - padY * 2);
  const line = points.map(([, v], i) => `${i === 0 ? 'M' : 'L'}${px(i).toFixed(1)} ${py(v).toFixed(1)}`).join(' ');
  const zeroY = py(0);
  const lastX = px(points.length - 1), lastY = py(vals[vals.length - 1]);
  const area = `${line} L${lastX.toFixed(1)} ${zeroY.toFixed(1)} L${px(0).toFixed(1)} ${zeroY.toFixed(1)} Z`;
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-hidden="true">
    <defs>
      <linearGradient id="${gradId}" x1="0" y1="${padY}" x2="0" y2="${h - padY}" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="${color}" stop-opacity="0.26"/>
        <stop offset="100%" stop-color="${color}" stop-opacity="0.02"/>
      </linearGradient>
    </defs>
    <line x1="${padX}" y1="${zeroY.toFixed(1)}" x2="${w - padX}" y2="${zeroY.toFixed(1)}" stroke="#a9b6c2" stroke-width="1" stroke-dasharray="2 4"/>
    <path d="${area}" fill="url(#${gradId})"/>
    <path d="${line}" fill="none" stroke="${color}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
    <circle cx="${lastX.toFixed(1)}" cy="${lastY.toFixed(1)}" r="10" fill="${color}" fill-opacity="0.18"/>
    <circle cx="${lastX.toFixed(1)}" cy="${lastY.toFixed(1)}" r="4.2" fill="${color}" stroke="#ffffff" stroke-width="2"/>
  </svg>`;
}

// Subtle deterministic dot-grain SVG URI matching books.svg's tactile pearl surface.
const GRAIN_BG = `url("data:image/svg+xml,${encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96">'
  + '<circle cx="14" cy="22" r=".7" fill="#22303c" fill-opacity=".09"/>'
  + '<circle cx="48" cy="12" r=".7" fill="#ffffff" fill-opacity=".55"/>'
  + '<circle cx="76" cy="34" r=".7" fill="#22303c" fill-opacity=".08"/>'
  + '<circle cx="28" cy="64" r=".7" fill="#22303c" fill-opacity=".09"/>'
  + '<circle cx="62" cy="78" r=".7" fill="#ffffff" fill-opacity=".5"/>'
  + '<circle cx="88" cy="84" r=".7" fill="#22303c" fill-opacity=".08"/>'
  + '<circle cx="8" cy="88" r=".7" fill="#ffffff" fill-opacity=".45"/>'
  + '<circle cx="38" cy="44" r=".7" fill="#22303c" fill-opacity=".07"/>'
  + '<circle cx="84" cy="14" r=".7" fill="#22303c" fill-opacity=".08"/>'
  + '</svg>'
)}")`;

async function settleOverview(page) {
  await page.waitForFunction(
    () => {
      const h = document.querySelector('[data-panel=hero]');
      return h && h.textContent.trim().length > 200 && !h.hasAttribute('aria-busy');
    },
    { timeout: 45000 },
  ).catch(() => {});
  await page.waitForFunction(
    () => !!document.querySelector('#hero-spark .hs-line'),
    { timeout: 15000 },
  ).catch(() => {});
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(900);
}

// Keep the book palette at the edges, leaving clear paper under the text.
const BOOK_FIELDS = `radial-gradient(ellipse 60% 88% at 94% 0, #3f82b53d, transparent),
      radial-gradient(ellipse 56% 70% at 80% 108%, #13865f24, transparent),
      linear-gradient(125deg,#fcfdff,#f2f6fa 52%,#e6ecf3)`;

function socialCardHTML(shotDataUri) {
  return `<!doctype html><html><head><meta charset="utf-8"><style>
  * { margin:0; padding:0; box-sizing:border-box; }
  html,body { width:1280px; height:640px; overflow:hidden; }
  body {
    font-family:-apple-system,"Segoe UI","Helvetica Neue","Noto Sans CJK SC",sans-serif;
    color:#141a21; display:flex; align-items:center; position:relative;
    background: ${BOOK_FIELDS};
  }
  .left { width:556px; padding:54px 0 60px 62px; flex:none; z-index:3; }
  .brand { display:flex; align-items:center; gap:12px; margin-bottom:28px; }
  .brand-mark { width:30px; height:30px; flex:none; }
  .brand .name { font-size:30px; font-weight:800; letter-spacing:-.5px; }
  .eyebrow { margin-bottom:16px; color:#405569; font-size:12px; font-weight:800;
    letter-spacing:.17em; }
  h1 { font-size:52px; line-height:1.08; font-weight:820; letter-spacing:-1.2px;
    margin-bottom:22px; }
  h1 .hl {
    background:linear-gradient(100deg,#18385a,#286e87);
    -webkit-background-clip:text; background-clip:text; -webkit-text-fill-color:transparent;
  }
  .sub { font-size:18px; line-height:1.5; color:#38485b; font-weight:500; max-width:444px; }
  .sub b { color:#1e2831; font-weight:750; }
  .proof { display:flex; align-items:center; gap:9px; margin-top:28px;
    color:#4c5d6b; font:800 11px/1 ui-monospace,SFMono-Regular,Menlo,monospace;
    letter-spacing:.1em; }
  .proof i { width:22px; height:1px; background:linear-gradient(90deg,#aeb9c3,#6ea0c6); }
  .repo { position:absolute; left:62px; bottom:48px; font-size:17px; font-weight:700;
    color:#334653; display:flex; align-items:center; gap:11px; }
  .repo::before { content:""; width:22px; height:2px; border-radius:2px; background:#6d9fc5; }
  /* Full 1040 × 680 Overview, framed by a translucent inset rim. */
  .shot {
    position:absolute; top:50%; right:36px; width:698px; padding:6px;
    transform:translateY(-50%) rotate(-1deg);
    border-radius:18px; border:1px solid rgba(255,255,255,.95);
    background:linear-gradient(112deg,#ffffff66 40%,#ffffffec 58%,#ffffff55 68%);
  }
  .shot img { display:block; width:100%; height:auto; border-radius:10px; }
</style></head><body>
  <div class="left">
    <div class="brand">
      ${BRAND_MARK_SVG}
      <span class="name">clawock</span>
    </div>
    <div class="eyebrow">DECISION WORKFLOWS · ANY AGENT · LIVE PROOF</div>
    <h1>Install decision<br><span class="hl">intelligence into<br>any agent.</span></h1>
    <div class="sub">Portable <b>evidence + opposition</b>, deterministic reconciliation, and outcome-linked improvement — proven on a real <b>HK + US desk.</b></div>
    <div class="proof"><span>EVIDENCE</span><i></i><span>OPPOSE</span><i></i><span>RECONCILE</span><i></i><span>IMPROVE</span></div>
    <div class="repo">github.com/KCNyu/clawock</div>
  </div>
  <div class="shot"><img src="${shotDataUri}" alt=""></div>
  </body></html>`;
}

function shadowBacktestHTML(audit) {
  const t1 = audit?.episode_backtest?.horizons?.t1 || {};
  const allStat = t1.all || {};
  const actStat = t1.active || {};
  const allCurve = t1.all_win_rate_curve || [];
  const actCurve = t1.active_win_rate_curve || [];
  const dates = [...new Set([...allCurve, ...actCurve].map(p => p.date))].sort();
  const buildSeries = curve => {
    const map = Object.fromEntries(curve.map(p => [p.date, Number(p.win_rate) * 100]));
    let last = null;
    return dates.map(d => {
      if (map[d] != null && Number.isFinite(map[d])) last = map[d];
      return last;
    });
  };
  const allVals = buildSeries(allCurve);
  const actVals = buildSeries(actCurve);

  // Generous margins so the final date label and right-hand callouts NEVER clip.
  const W = 1234, H = 266;
  const L = 58, R = 96, T = 20, B = 38;
  const plotW = W - L - R, plotH = H - T - B;
  const px = i => L + (dates.length <= 1 ? 0 : i * plotW / (dates.length - 1));
  const py = v => T + (100 - Math.max(0, Math.min(100, v))) / 100 * plotH;

  const makePath = vals => {
    const segs = [];
    vals.forEach((v, i) => {
      if (v == null) return;
      segs.push(`${segs.length ? 'L' : 'M'}${px(i).toFixed(1)} ${py(v).toFixed(1)}`);
    });
    return segs.join(' ');
  };
  const makeArea = vals => {
    const pts = vals.map((v, i) => (v == null ? null : [px(i), py(v)])).filter(Boolean);
    if (pts.length < 2) return '';
    const line = pts.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(1)} ${y.toFixed(1)}`).join(' ');
    const baseY = py(50);
    return `${line} L${pts[pts.length - 1][0].toFixed(1)} ${baseY.toFixed(1)} L${pts[0][0].toFixed(1)} ${baseY.toFixed(1)} Z`;
  };

  const allPath = makePath(allVals);
  const actPath = makePath(actVals);
  const actArea = makeArea(actVals);
  const lastAll = allVals.at(-1);
  const lastAct = actVals.at(-1);
  const lastX = px(dates.length - 1);

  const ci = Array.isArray(actStat.win_rate_ci95) ? actStat.win_rate_ci95 : null;
  const ciBand = ci
    ? `<rect x="${L}" y="${py(ci[1] * 100).toFixed(1)}" width="${plotW}" height="${Math.max(2, py(ci[0] * 100) - py(ci[1] * 100)).toFixed(1)}" fill="#3f82b5" fill-opacity="0.07"/>`
    : '';

  // Evenly spaced x-axis ticks ALWAYS including the first and exact last date.
  const tickCount = Math.min(7, dates.length);
  const tickIndices = [];
  for (let k = 0; k < tickCount; k++) {
    tickIndices.push(Math.round(k * (dates.length - 1) / Math.max(1, tickCount - 1)));
  }
  const uniqueTicks = [...new Set(tickIndices)];
  const xTicks = uniqueTicks.map((idx, k) => {
    const anchor = k === 0 ? 'start' : (k === uniqueTicks.length - 1 ? 'end' : 'middle');
    return `<text x="${px(idx).toFixed(1)}" y="${H - 12}" text-anchor="${anchor}" class="ax">${esc(fmtDayShort(dates[idx]))}</text>`;
  }).join('');

  const yTicks = [0, 25, 50, 75, 100].map(v => `
    <line x1="${L}" y1="${py(v).toFixed(1)}" x2="${W - R}" y2="${py(v).toFixed(1)}"
      stroke="${v === 50 ? '#7c8e9e' : '#dde4eb'}" stroke-width="${v === 50 ? '1.3' : '1'}"
      stroke-dasharray="${v === 50 ? '5 4' : ''}"/>
    <text x="${L - 10}" y="${(py(v) + 4).toFixed(1)}" text-anchor="end" class="ax">${v}%</text>`).join('');

  const allLabelY = lastAll != null ? py(lastAll) : py(43);
  let actLabelY = lastAct != null ? py(lastAct) : py(53);
  if (Math.abs(actLabelY - allLabelY) < 18) actLabelY = allLabelY - 20;

  const firstDate = dates[0] || '';
  const endDate = dates.at(-1) || '';
  const ciText = ci ? ` · active 95% CI ${Math.round(ci[0] * 100)}%–${Math.round(ci[1] * 100)}%` : '';

  return `<!doctype html><html><head><meta charset="utf-8"><style>
  * { margin:0; padding:0; box-sizing:border-box; }
  html,body { width:1302px; height:422px; overflow:hidden; }
  body {
    font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI","Helvetica Neue","Noto Sans CJK SC",sans-serif;
    color:#151a21; padding:18px 24px;
    background: ${BOOK_FIELDS};
  }
  .card {
    width:100%; height:100%; border-radius:18px; padding:18px 22px 14px 26px;
    position:relative; display:flex; flex-direction:column; justify-content:space-between;
    background:linear-gradient(155deg,#ffffffca,#ffffffed 46%,#ffffffbb);
    border:1px solid #ffffff;
  }
  .card::before {
    content:""; position:absolute; left:0; top:16px; bottom:16px; width:4px;
    border-radius:999px; background:linear-gradient(180deg,#3f82b5,#13865f);
  }
  .head { display:flex; align-items:center; justify-content:space-between; gap:16px; }
  .title-block h1 { font-size:18px; font-weight:780; letter-spacing:-.3px; color:#111820; }
  .title-block p { margin-top:2px; font-size:12.5px; color:#5b6875; }
  .pills { display:flex; align-items:center; gap:10px; }
  .pill {
    display:inline-flex; align-items:center; gap:7px; padding:6px 12px;
    border-radius:999px; background:#f2f6fb; border:1px solid #dce5ef;
    font:650 12.5px/1 ui-monospace,SFMono-Regular,Menlo,monospace; color:#233240;
  }
  .pill i { width:8px; height:8px; border-radius:50%; display:inline-block; }
  .pill.all i { background:#13865f; }
  .pill.act i { background:#3f82b5; }
  .pill.ref i { background:#7c8e9e; }
  .plot { flex:1; display:flex; align-items:center; margin-top:6px; }
  svg { display:block; width:100%; height:266px; }
  .ax { font:500 11.5px/1 ui-monospace,SFMono-Regular,Menlo,monospace; fill:#647482; }
  .end-lbl { font:750 12px/1 ui-monospace,SFMono-Regular,Menlo,monospace; }
  .foot {
    display:flex; align-items:center; justify-content:space-between;
    padding-top:8px; border-top:1px solid #e2e8f0;
    font:500 12px/1 ui-monospace,SFMono-Regular,Menlo,monospace; color:#5b6875;
  }
  .foot .url { color:#3f82b5; font-weight:650; }
</style></head><body>
  <div class="card">
    <div class="head">
      <div class="title-block">
        <h1>Directional Hit Rate · Cumulative Episode Win Rate</h1>
        <p>Code-settled direction accuracy vs 50% coin-flip baseline (not dollar P&amp;L)</p>
      </div>
      <div class="pills">
        <span class="pill act"><i></i>Active ${esc(fmtRate(actStat.win_rate))} (n=${esc(actStat.n_episodes ?? '—')})</span>
        <span class="pill all"><i></i>All ${esc(fmtRate(allStat.win_rate))} (n=${esc(allStat.n_episodes ?? '—')})</span>
        <span class="pill ref"><i></i>Baseline 50.0%</span>
      </div>
    </div>
    <div class="plot">
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Cumulative episode directional hit rate">
        <defs>
          <linearGradient id="sb-act-area" x1="0" y1="${T}" x2="0" y2="${H - B}" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stop-color="#3f82b5" stop-opacity="0.18"/>
            <stop offset="100%" stop-color="#3f82b5" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        <rect x="${L}" y="${py(55).toFixed(1)}" width="${plotW}" height="${(py(45) - py(55)).toFixed(1)}" fill="#94a3b8" fill-opacity="0.08"/>
        ${ciBand}
        ${yTicks}
        ${actArea ? `<path d="${actArea}" fill="url(#sb-act-area)"/>` : ''}
        ${allPath ? `<path d="${allPath}" fill="none" stroke="#13865f" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"/>` : ''}
        ${actPath ? `<path d="${actPath}" fill="none" stroke="#3f82b5" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>` : ''}
        ${lastAll != null ? `<circle cx="${lastX.toFixed(1)}" cy="${py(lastAll).toFixed(1)}" r="9" fill="#13865f" fill-opacity="0.18"/><circle cx="${lastX.toFixed(1)}" cy="${py(lastAll).toFixed(1)}" r="4" fill="#13865f" stroke="#ffffff" stroke-width="2"/><text x="${(lastX + 10).toFixed(1)}" y="${(allLabelY + 4).toFixed(1)}" class="end-lbl" fill="#13865f">All ${lastAll.toFixed(1)}%</text>` : ''}
        ${lastAct != null ? `<circle cx="${lastX.toFixed(1)}" cy="${py(lastAct).toFixed(1)}" r="9" fill="#3f82b5" fill-opacity="0.20"/><circle cx="${lastX.toFixed(1)}" cy="${py(lastAct).toFixed(1)}" r="4.2" fill="#3f82b5" stroke="#ffffff" stroke-width="2"/><text x="${(lastX + 10).toFixed(1)}" y="${(actLabelY + 4).toFixed(1)}" class="end-lbl" fill="#3f82b5">Act ${lastAct.toFixed(1)}%</text>` : ''}
        <text x="${L + 10}" y="${(py(50) - 7).toFixed(1)}" class="ax">50% baseline</text>
        ${xTicks}
      </svg>
    </div>
    <div class="foot">
      <span>n=${esc(allStat.n_episodes ?? '—')} all · n=${esc(actStat.n_episodes ?? '—')} active${esc(ciText)} · T+1 strict ledger settlement</span>
      <span>${esc(firstDate)} – ${esc(endDate)} · <span class="url">kcnyu.github.io/clawock/#reflect</span></span>
    </div>
  </div>
</body></html>`;
}

function gifCoverHTML(dashboard) {
  const npr = dashboard?.net_principal_return || {};
  const comb = npr.combined_usd || {};
  const us = npr.us || {};
  const hk = npr.hk || {};
  const usPts = extractBookSeries(dashboard, 'us');
  const hkPts = extractBookSeries(dashboard, 'hk');
  const lastDate = usPts.at(-1)?.[0] || hkPts.at(-1)?.[0] || 'live';

  return `<!doctype html><html><head><meta charset="utf-8"><style>
  * { margin:0; padding:0; box-sizing:border-box; }
  html,body { width:960px; height:540px; overflow:hidden; }
  body {
    font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI","Helvetica Neue","Noto Sans CJK SC",sans-serif;
    color:#151a21; padding:36px 42px; display:flex; flex-direction:column; justify-content:space-between;
    background:
      ${GRAIN_BG},
      radial-gradient(50% 70% at 86% 12%, rgba(63,130,181,.24), transparent 65%),
      radial-gradient(48% 64% at 10% 88%, rgba(184,82,74,.14), transparent 60%),
      linear-gradient(135deg,#f7f9fc 0%,#eef2f7 56%,#e4ecf4 100%);
  }
  .top { display:flex; align-items:center; justify-content:space-between; }
  .brand { display:flex; align-items:center; gap:10px; font-size:22px; font-weight:800; letter-spacing:-.4px; }
  .brand-mark { width:26px; height:26px; }
  .tag {
    font:650 12px/1 ui-monospace,SFMono-Regular,Menlo,monospace; color:#3f82b5;
    padding:6px 12px; border-radius:999px; background:rgba(63,130,181,.12);
  }
  .mid {
    display:grid; grid-template-columns:1.05fr 1fr; gap:28px; align-items:center;
    padding:26px 28px; border-radius:20px; position:relative;
    background:linear-gradient(180deg,rgba(255,255,255,.90),rgba(248,251,255,.80));
    border:1px solid #d9e3ed; box-shadow:0 20px 44px -22px rgba(24,42,64,.22);
  }
  .mid::before {
    content:""; position:absolute; left:0; top:20px; bottom:20px; width:4px;
    border-radius:999px; background:linear-gradient(180deg,#3f82b5,#6f64a8);
  }
  .kicker { font-size:11.5px; font-weight:750; letter-spacing:.12em; color:#5b6875; }
  h1 { margin-top:8px; font-size:34px; font-weight:820; letter-spacing:-.8px; line-height:1.12; }
  .big-ret {
    margin-top:14px; font-size:46px; font-weight:820; letter-spacing:-1.2px;
    font-variant-numeric:tabular-nums; color:#b8524a;
  }
  .big-ret.pos { color:#13865f; }
  .sub-legs {
    margin-top:10px; font:650 14px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace; color:#4b5b69;
  }
  .sub-legs .u { color:#3f82b5; }
  .sub-legs .h { color:#b8524a; }
  .curves { display:flex; flex-direction:column; gap:12px; }
  .c-box {
    padding:12px 14px; border-radius:12px; background:#ffffff; border:1px solid #e1e8f0;
  }
  .c-head {
    display:flex; justify-content:space-between; font:700 11.5px/1 ui-monospace,SFMono-Regular,Menlo,monospace;
    margin-bottom:4px;
  }
  .c-head.u { color:#3f82b5; }
  .c-head.h { color:#b8524a; }
  .tabs-bar {
    display:flex; align-items:center; justify-content:space-between; gap:10px;
  }
  .tabs-pills { display:flex; gap:8px; }
  .tabs-pills span {
    padding:6px 12px; border-radius:999px; font-size:12.5px; font-weight:650;
    background:rgba(255,255,255,.78); border:1px solid #d8e2ec; color:#3a4a58;
  }
  .tabs-pills span:first-child { background:#1468c7; color:#ffffff; border-color:#1468c7; }
  .stamp { font:600 12px/1 ui-monospace,SFMono-Regular,Menlo,monospace; color:#5b6875; }
</style></head><body>
  <div class="top">
    <div class="brand">${BRAND_MARK_SVG}<span>clawock</span></div>
    <span class="tag">LIVE DASHBOARD WALKTHROUGH · 6 VIEWS</span>
  </div>
  <div class="mid">
    <div>
      <div class="kicker">LIVE HK + US DESK · COMBINED RETURN (÷ ${esc(comb.return_basis || 'mixed')})</div>
      <h1>Live HK + US desk</h1>
      <div class="big-ret ${Number(comb.return_pct) >= 0 ? 'pos' : ''}">${esc(fmtPct(comb.return_pct))}</div>
      <div class="sub-legs">US <span class="u">${esc(fmtPct(us.return_pct))}</span> · HK <span class="h">${esc(fmtPct(hk.return_pct))}</span> · losses left unedited</div>
    </div>
    <div class="curves">
      <div class="c-box"><div class="c-head u"><span>US BOOK</span><span>${esc(fmtPct(us.return_pct))}</span></div>${miniCurveSVG(usPts, '#3f82b5', 'gc-us', 332, 66)}</div>
      <div class="c-box"><div class="c-head h"><span>HK BOOK</span><span>${esc(fmtPct(hk.return_pct))}</span></div>${miniCurveSVG(hkPts, '#b8524a', 'gc-hk', 332, 66)}</div>
    </div>
  </div>
  <div class="tabs-bar">
    <div class="tabs-pills"><span>Overview</span><span>Holdings</span><span>Risk</span><span>Signals</span><span>Plan</span><span>Reflect</span></div>
    <span class="stamp">as of ${esc(lastDate)} · kcnyu.github.io/clawock</span>
  </div>
</body></html>`;
}

(async () => {
  [OUT_DIR, FRAME_DIR, TMP_DIR].forEach(d => fs.mkdirSync(d, { recursive: true }));
  const [dashboard, audit] = await Promise.all([
    loadJsonPayload('dashboard.json'),
    loadJsonPayload('decision_audit.json').catch(() => ({})),
  ]);

  const browser = await chromium.launch(CHROME_EXE ? { executablePath: CHROME_EXE, args: ['--no-sandbox'] } : {});
  try {
    // 1) Shadow backtest / directional hit-rate evidence card (1302x422)
    const sbCtx = await browser.newContext({ viewport: { width: 1302, height: 422 }, deviceScaleFactor: 1 });
    const sbp = await sbCtx.newPage();
    await sbp.setContent(shadowBacktestHTML(audit), { waitUntil: 'networkidle' });
    await sbp.waitForTimeout(200);
    await sbp.screenshot({ path: `${OUT_DIR}/shadow-backtest.png` });
    await sbCtx.close();

    // 2) Social card: preserve the original pearl/graphite editorial layout + framed
    //    real Overview screenshot, fixing the old 53% cover-crop and corner bleed by
    //    capturing at 1040x680 @2x and preserving its intrinsic aspect ratio.
    const socialDesk = await browser.newContext({
      viewport: { width: 1040, height: 680 },
      deviceScaleFactor: 2,
      colorScheme: 'light',
      reducedMotion: 'reduce',
    });
    const sp = await socialDesk.newPage();
    await sp.goto(URL, { waitUntil: 'networkidle', timeout: 45000 });
    await settleOverview(sp);
    await sp.screenshot({
      path: `${TMP_DIR}/dashboard-preview.png`,
      clip: { x: 0, y: 0, width: 1040, height: 680 },
      animations: 'disabled',
    });
    // Branch artifacts also document the live page without GIF capture CSS.
    if (CAPTURE_GIF && process.env.REVIEW_DIR) {
      fs.mkdirSync(process.env.REVIEW_DIR, { recursive: true });
      for (const colorScheme of ['light', 'dark']) {
        for (const [width, height] of [[1440, 900], [390, 844]]) {
          await sp.emulateMedia({ colorScheme });
          await sp.setViewportSize({ width, height });
          // Start at this width with a fresh data projection and pager.
          await sp.goto(URL, { waitUntil: 'networkidle', timeout: 45000 });
          await settleOverview(sp);
          const shot = `${process.env.REVIEW_DIR}/overview-${colorScheme}-${width}`;
          await sp.screenshot({ path: `${shot}.png`, animations: 'disabled' });
          const scrub = sp.locator('#hero-spark .hs-scrub');
          if (await scrub.isVisible()) {
            await scrub.press('ArrowLeft');
            await sp.screenshot({ path: `${shot}-scrub.png`, animations: 'disabled' });
            await scrub.press('Escape');
            await scrub.blur();
          }
          const bars = sp.locator('.ht-chart .rc-bars[role="slider"]');
          if (await bars.isVisible()) {
            await bars.press('PageDown');
            await sp.screenshot({ path: `${shot}-bars.png`, animations: 'disabled' });
            await bars.press('Escape');
            await bars.blur();
          }
          for (const [tab, host] of [['drill', '#book-heat'], ['risk', '#chart-risk-drawdown']]) {
            await sp.locator(`#tab-${tab}`).click();
            const panel = sp.locator(`#panel-${tab}.active:not([aria-busy="true"])`);
            await panel.waitFor();
            const plot = panel.locator(host);
            await plot.evaluate(el => el.scrollIntoView({ block: 'center' }));
            // A mobile panel may still be offscreen when its active flag flips.
            // Only a rendered empty state establishes that the history is short.
            await plot.locator('[role="slider"], .empty-state').first().waitFor();
            if (await plot.locator('.empty-state').isVisible()) {
              await sp.screenshot({ path: `${shot}-${tab}-empty.png`, animations: 'disabled' });
              continue;
            }
            const chart = plot.locator('[role="slider"]').first();
            await chart.evaluate(el => el.scrollIntoView({ block: 'center' }));
            await chart.press('ArrowLeft');
            await sp.locator(tab === 'risk' ? '.risk-dd-tooltip' : '#cw-spark-tip').waitFor();
            await sp.screenshot({ path: `${shot}-${tab}.png`, animations: 'disabled' });
            await chart.press('Escape');
          }
        }
      }
    }
    await socialDesk.close();

    const shotUri = 'data:image/png;base64,' + fs.readFileSync(`${TMP_DIR}/dashboard-preview.png`).toString('base64');
    const cardCtx = await browser.newContext({ viewport: { width: 1280, height: 640 }, deviceScaleFactor: 1 });
    const cp = await cardCtx.newPage();
    await cp.setContent(socialCardHTML(shotUri), { waitUntil: 'networkidle' });
    await cp.waitForTimeout(250);
    await cp.screenshot({ path: `${OUT_DIR}/social-card.png` });
    await cardCtx.close();

    // 3) Short continuous scroll previews with a pinned nav.
    if (CAPTURE_GIF) {
      for (const existing of fs.readdirSync(FRAME_DIR)) {
        if (/^f\d+_\d+\.png$/.test(existing) || existing === 'cover.png') {
          fs.unlinkSync(path.join(FRAME_DIR, existing));
        }
      }

      const gifCtx = await browser.newContext({
        viewport: { width: 1280, height: 720 },
        deviceScaleFactor: 1,
        colorScheme: 'light',
        reducedMotion: 'reduce',
      });
      const gp = await gifCtx.newPage();
      await gp.goto(URL, { waitUntil: 'networkidle', timeout: 45000 });
      await gp.evaluate(() => document.fonts.ready);
      // Keep the canvas stationary during the short GIF scroll, just like
      // the pinned navigation. Moving dither otherwise dirties every frame.
      await gp.addStyleTag({ content: 'html.dashboard > body { background-attachment: fixed; }' });
      const chrome = await gp.evaluate((tabs) => {
        const header = document.querySelector('.topbar').getBoundingClientRect();
        const tabsEl = document.querySelector('.topbar .tabs');
        const tabsBottom = tabsEl ? tabsEl.getBoundingClientRect().bottom : 0;
        const headerBottom = Math.ceil(header.bottom);
        return {
          width: innerWidth,
          height: Math.ceil(header.bottom + 4),
          buttons: tabs.map(tab => {
            const r = document.querySelector(`[data-tab=${tab}]`).getBoundingClientRect();
            // Include the 2px .tab-lens underline at the bottom of .tabs plus a 2px
            // downscale guard so LANCZOS resizing never leaves a 1px active-tab line
            // behind in the pinned navigation bar.
            return {
              left: Math.max(0, Math.floor(r.left) - 1),
              top: Math.max(0, Math.floor(r.top)),
              right: Math.min(innerWidth, Math.ceil(r.right) + 1),
              bottom: Math.min(headerBottom, Math.ceil(Math.max(r.bottom, tabsBottom)) + 2),
            };
          }),
        };
      }, TABS);
      const captures = [];
      for (let i = 0; i < TABS.length; i++) {
        await gp.locator(`[data-tab=${TABS[i]}]`).click();
        await gp.waitForFunction((tab) => {
          const panel = document.querySelector(`[data-panel=${tab}]`);
          if (!panel?.classList.contains('active') || panel.textContent.trim().length < 100) return false;
          if (panel.getAttribute('aria-busy') === 'true') return false;
          if (document.querySelector(`[data-tab=${tab}]`)?.getAttribute('aria-selected') !== 'true') return false;
          return [...panel.querySelectorAll('canvas')].every(c => c.width > 50 && c.height > 50);
        }, TABS[i], { timeout: 45000 });
        await gp.evaluate(async (tab) => {
          const panel = document.querySelector(`[data-panel=${tab}]`);
          await Promise.all([...panel.querySelectorAll('img')].map(img => img.decode().catch(() => {})));
          document.scrollingElement.scrollTop = 0;
        }, TABS[i]);
        await gp.waitForTimeout(500);
        const maxScroll = await gp.evaluate(() => {
          const se = document.scrollingElement;
          return Math.max(0, Math.round(se.scrollHeight - window.innerHeight));
        });
        // Bound displacement independently of page length. Multiples of four
        // CSS pixels map to whole pixels at 960/1280, avoiding resampling shimmer.
        const travel = Math.min(136, 4 * Math.floor(maxScroll / 4));
        const offsets = [0];
        while (offsets.at(-1) < travel) {
          const y = offsets.at(-1);
          offsets.push(y + (y < 12 || travel - y <= 12 ? 4 : 8));
        }
        for (const [j, y] of offsets.entries()) {
          const actual = await gp.evaluate((scrollY) => {
            const root = document.scrollingElement;
            root.scrollTop = scrollY;
            return root.scrollTop;
          }, y);
          if (actual !== y) throw new Error(`${TABS[i]} scroll ${actual} instead of ${y}`);
          await gp.waitForTimeout(j === 0 ? 120 : 40);
          await gp.screenshot({ path: `${FRAME_DIR}/f${i}_${j}.png`, animations: 'disabled' });
        }
        // Keep true bottom evidence separate from the preview to avoid a jump cut.
        await gp.evaluate(y => { document.scrollingElement.scrollTop = y; }, maxScroll);
        await gp.waitForTimeout(120);
        const bottom = await gp.evaluate(() => document.scrollingElement.scrollTop);
        const bottomPath = path.join(FRAME_DIR, `bottom-${TABS[i]}.png`);
        await gp.screenshot({ path: bottomPath, animations: 'disabled' });
        captures.push({ tab: TABS[i], frames: offsets.length, top: 0, offsets, bottom });
      }
      // The reduced-motion poster is the same capture, with no extra navigation.
      fs.copyFileSync(path.join(FRAME_DIR, 'f0_0.png'), path.join(OUT_DIR, 'dashboard-still.png'));
      const theme = await gp.evaluate(() => ({
        accent: getComputedStyle(document.documentElement).getPropertyValue('--accent').trim(),
      }));
      fs.writeFileSync(`${FRAME_DIR}/capture-manifest.json`, JSON.stringify({ chrome, theme, captures, hasCover: false }, null, 2));
      await gifCtx.close();
      const totalFrames = captures.reduce((s, c) => s + c.frames, 0);
      console.log(`✓ win-rate card + social card; ${totalFrames} smooth 16:9 gif frames across ${TABS.length} tabs → ${FRAME_DIR}`);
    } else {
      console.log('✓ win-rate card + social card; GIF frame capture skipped');
    }
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
