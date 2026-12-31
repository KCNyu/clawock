#!/usr/bin/env node
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { chromium } = require("playwright");
const { browserShard } = require("./browser_shard.cjs");

const ROOT = path.resolve(__dirname, "..");
const DETAIL_PATH = "/assets/js/dashboard.render.js";
// Every detail tab: all of them share one lazy bundle and one full-dashboard
// fetch, and every one of them is walked by the missing-number sweep below.
const TABS = ["drill", "risk", "market", "plan", "reflect"];
// Everything after the first paint reads the data branch instead of this origin
// (#367). Every page here stubs it: left unrouted it would put a live call to
// raw.githubusercontent.com on CI's critical path, and the bytes it would return
// are the ones already sitting in assets/data.
const LIVE_DATA_ORIGIN = "https://raw.githubusercontent.com/KCNyu/clawock/data-plane/";
const MIME = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
};

function serveWorkspace(siteRoot = path.resolve(ROOT, "site"), gzip = false, pages = false) {
  return http.createServer((request, response) => {
    const urlPath = decodeURIComponent(new URL(request.url, "http://localhost").pathname);
    const relative = urlPath === "/" ? "index.html" : urlPath.replace(/^\/+/, "");
    const sourceRoot = relative.startsWith("assets/data/")
      ? ROOT
      : siteRoot;
    const filename = path.resolve(sourceRoot, relative);
    if (!filename.startsWith(sourceRoot + path.sep) || !fs.existsSync(filename) || fs.statSync(filename).isDirectory()) {
      response.writeHead(404).end("not found");
      return;
    }
    response.writeHead(200, {
      ...(gzip ? { "content-encoding": "gzip" } : {}),
      "content-type": MIME[path.extname(filename)] || "application/octet-stream",
      "cache-control": "no-store",
    });
    if (pages && relative === "index.html") {
      const html = fs.readFileSync(filename, "utf8").replace(/^---\nlayout: null\n---\n/, "");
      response.end(gzip ? require("node:zlib").gzipSync(html) : html);
      return;
    }
    const stream = fs.createReadStream(filename);
    if (gzip) stream.pipe(require("node:zlib").createGzip()).pipe(response);
    else stream.pipe(response);
  });
}

// Activate one dashboard view the way a reader does: click its tab.
async function clickTab(page, tab) {
  await page.click(`.tab-btn[data-tab="${tab}"]`);
}

// Records which data files were served from the live branch, so a test can
// assert both that the first paint never went there and that a poll always does.
async function stubLiveOrigin(page, options = {}) {
  const served = [];
  // 首帧的 overview.json 走同源（index.html 里那条 head 抢跑的 fetch），
  // 只拦 LIVE origin 的话 patch 会漏掉第一帧、断言跑在真实数据上。
  if (options.patch) {
    await page.route("**/assets/data/*.json", async route => {
      const name = path.basename(new URL(route.request().url()).pathname);
      const file = path.resolve(ROOT, "assets/data", name);
      if (!fs.existsSync(file)) return route.fallback();
      const patched = options.patch(name, JSON.parse(fs.readFileSync(file, "utf8")));
      if (!patched) return route.fallback();
      await route.fulfill({
        status: 200,
        headers: { "content-type": "application/json; charset=utf-8" },
        body: JSON.stringify(patched),
      });
    });
  }
  await page.route(LIVE_DATA_ORIGIN + "**", async route => {
    const name = path.basename(new URL(route.request().url()).pathname);
    served.push(name);
    if (options.fail) return route.abort("failed");
    const file = path.resolve(ROOT, "assets/data", name);
    if (!fs.existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    let body = fs.readFileSync(file, "utf8");
    // 有些断言要的是「某个形状的 payload 会被渲染成什么」，而不是今天这份
    // 数据长什么样。patch 让用例自己造那个形状，免得闸随当日数据时灵时不灵。
    if (options.patch) {
      const patched = options.patch(name, JSON.parse(body));
      if (patched) body = JSON.stringify(patched);
    }
    await route.fulfill({
      status: 200,
      headers: {
        "content-type": "application/json; charset=utf-8",
        "access-control-allow-origin": "*",
      },
      body,
    });
  });
  return served;
}

// After the first paint the page warms the detail path on idle (the renderers,
// the full document, the first tab's sidecars). A case that counts requests
// would otherwise be counting a timer, so it loads as a data-saver reader —
// the one reader the warm-up is contractually skipped for.
async function withoutWarmup(page) {
  await page.addInitScript(() => {
    Object.defineProperty(Navigator.prototype, "connection", {
      configurable: true,
      get: () => ({ saveData: true, effectiveType: "4g" }),
    });
  });
}

function observe(page) {
  const result = { detailRequests: 0, fullRequests: 0, overviewRequests: 0, failures: [], errors: [] };
  page.on("request", request => {
    const pathname = new URL(request.url()).pathname;
    if (pathname === DETAIL_PATH) result.detailRequests += 1;
    // Counted on either origin: the point of the assertion is that detail tabs
    // share one request for the full document, not where it was served from.
    if (pathname.endsWith("/assets/data/dashboard.json")) result.fullRequests += 1;
    // Same either-origin rule: the cold load must fetch the LCP projection
    // exactly once no matter who started it (head boot fetch vs loadData).
    if (pathname.endsWith("/assets/data/overview.json")) result.overviewRequests += 1;
  });
  page.on("response", response => {
    const url = new URL(response.url());
    if (url.hostname === "127.0.0.1" && response.status() >= 400) {
      result.failures.push(`${response.status()} ${url.pathname}`);
    }
  });
  page.on("pageerror", error => result.errors.push(error.message));
  return result;
}

async function waitForData(page) {
  await page.waitForFunction(() => {
    const panel = document.querySelector('.panel[data-panel="hero"]');
    return DATA?.projection === "overview" &&
      !panel?.hasAttribute("aria-busy") &&
      !panel?.querySelector(":is(.hero-section,.card).is-pending");
  });
}

async function waitForTab(page, tab) {
  // A bare `waitForFunction` timeout says only "30s elapsed", and the four
  // conditions it waits on (panel active / core data / aria-busy / a pending
  // card) fail for completely different reasons. Report which one held. This
  // was added while moving the switcher into the picker, where a mis-aimed
  // synthetic click produced exactly this timeout three times.
  const readState = () => page.evaluate((t) => {
    const d = (typeof DATA === "undefined") ? null : DATA;
    const panel = document.querySelector(`.panel[data-panel="${t}"]`);
    const snaps = d && d.snapshots;
    return {
      dataLoaded: !!d,
      projection: (d && d.projection) || null,
      snapshots: Array.isArray(snaps) ? `${snaps.length} rows` : typeof snaps,
      rowsHaveDate: Array.isArray(snaps) && snaps.length
        ? snaps.slice(0, 3).every(r => r && !Array.isArray(r) && typeof r.date === "string")
        : null,
      panelActive: panel ? panel.classList.contains("active") : null,
      ariaBusy: panel ? panel.hasAttribute("aria-busy") : null,
      pendingCard: panel ? !!panel.querySelector(":is(.hero-section,.card).is-pending") : null,
      loadError: panel ? !!panel.querySelector(".panel-load-retry") : null,
      siteMenuOpen: !!document.getElementById("site-menu")?.open,
      activeTab: document.querySelector(".tab-btn.active")?.dataset.tab || null,
    };
  }, tab).catch(e => ({ probeFailed: e.message }));

  try {
    await page.waitForFunction(tab => {
      const panel = document.querySelector(`.panel[data-panel="${tab}"]`);
      // Rows, not merely an array (#1215): the equity series ships column-packed
      // and `Array.isArray` is true of both shapes, so the old check would have
      // gone on passing with the loader's unpack removed and every chart blank.
      const snaps = DATA?.snapshots;
      const coreReady = tab === "hero"
        ? DATA?.projection === "overview"
        : Array.isArray(snaps) && snaps.length > 0 &&
          snaps.every(row => row && typeof row === "object" &&
                      !Array.isArray(row) && typeof row.date === "string");
      return panel?.classList.contains("active") &&
        coreReady &&
        !panel.hasAttribute("aria-busy") &&
        !panel.querySelector(":is(.hero-section,.card).is-pending");
    }, tab);
  } catch (error) {
    throw new Error(
      `waitForTab(${tab}) timed out: ${JSON.stringify(await readState())} — ${error.message}`);
  }
}

async function dispatchTouch(session, type, points) {
  await session.send("Input.dispatchTouchEvent", { type, touchPoints: points });
}

async function testRuntime(browser, base) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const state = observe(page);
  await withoutWarmup(page);
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await page.waitForFunction(() =>
    document.getElementById("latest-brief-link")?.getAttribute("href")?.startsWith("memory/"));
  const latestBrief = await page.evaluate(() => ({
    date: document.getElementById("latest-brief-date").textContent.trim(),
    summary: document.getElementById("latest-brief-summary").textContent.trim(),
    href: document.getElementById("latest-brief-link").getAttribute("href"),
  }));
  const projection = JSON.parse(fs.readFileSync(
    path.resolve(ROOT, "assets/data/brief_projection.json"), "utf8"));
  assert(latestBrief.date.startsWith(projection.as_of),
    `latest brief card shows ${latestBrief.date}, expected ${projection.as_of}`);
  assert.equal(latestBrief.summary, projection.portfolio_judgment.assessment,
    "latest brief card does not expose the brief's current assessment");
  assert.equal(latestBrief.href, `memory/${projection.as_of}-pre-open.html`,
    "latest brief card does not link straight to the dated brief");
  assert.equal(state.detailRequests, 0, "Overview downloaded the detail renderer");
  assert.equal(state.fullRequests, 0, "Overview downloaded the full dashboard document");
  // The head boot fetch and the loadData() fetch must dedupe into one request:
  // two downloads of the LCP projection would mean the adoption handoff broke
  // and every cold visitor pays the projection twice.
  assert.equal(state.overviewRequests, 1,
    "cold load fetched the Overview projection more than once");
  await page.evaluate(() => {
    const original = window.render;
    window.__coreRenderCalls = 0;
    window.render = (...args) => {
      window.__coreRenderCalls += 1;
      return original(...args);
    };
  });
  await page.evaluate(() => loadData(false));
  assert.equal(await page.evaluate(() => window.__coreRenderCalls), 0,
    "unchanged Overview poll replayed the core renderer");
  // The boot handle is gone after the cold load, so this poll does its own fetch.
  assert.equal(state.overviewRequests, 2,
    "the poll did not issue its own Overview request (boot handle leaked?)");

  for (const tab of TABS) {
    await clickTab(page, tab);
    await waitForTab(page, tab);
  }
  assert.equal(state.detailRequests, 1, "detail tabs did not share one bundle request");
  assert.equal(state.fullRequests, 1, "detail tabs did not share one full dashboard request");
  assert.deepEqual(state.failures, []);
  assert.deepEqual(state.errors, []);

  const deep = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const deepState = observe(deep);
  await withoutWarmup(deep);
  await stubLiveOrigin(deep);
  await deep.goto(base + "#reflect", { waitUntil: "domcontentloaded" });
  await waitForTab(deep, "reflect");
  assert.equal(deepState.detailRequests, 1, "deep link did not load one detail bundle");
  assert.equal(deepState.fullRequests, 1, "deep link did not load one full dashboard");
  assert.deepEqual(deepState.failures, []);
  assert.deepEqual(deepState.errors, []);

  const rapid = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const rapidState = observe(rapid);
  await withoutWarmup(rapid);
  await stubLiveOrigin(rapid);
  await rapid.route(`**${DETAIL_PATH}`, async route => {
    await new Promise(resolve => setTimeout(resolve, 250));
    await route.continue();
  });
  await rapid.goto(base, { waitUntil: "networkidle" });
  await waitForData(rapid);
  await rapid.evaluate(tabs => tabs.forEach(tab =>
    document.querySelector(`.tab-btn[data-tab="${tab}"]`).click()), TABS);
  // The click order above makes the LAST tab in `TABS` the active one, and this
  // used to be spelled "reflect" — the tab that happened to be last. Adding a tab
  // then waited on a panel the test had already navigated away from, which reads
  // as a timeout in the runtime, not as the stale assumption it is.
  await waitForTab(rapid, TABS[TABS.length - 1]);
  assert.equal(rapidState.detailRequests, 1, "rapid activation duplicated the bundle request");
  assert.equal(rapidState.fullRequests, 1, "rapid activation duplicated the full dashboard request");
  assert.deepEqual(rapidState.failures, []);
  assert.deepEqual(rapidState.errors, []);

  const mismatch = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const mismatchState = observe(mismatch);
  await withoutWarmup(mismatch);
  await stubLiveOrigin(mismatch);
  let fullAttempt = 0;
  await mismatch.route(/\/assets\/data\/dashboard\.json(?:\?.*)?$/, async route => {
    fullAttempt += 1;
    if (fullAttempt > 1) return route.continue();
    const response = await route.fetch();
    const body = await response.json();
    body.generated_at = "1999-01-01T00:00:00Z";
    await route.fulfill({
      status: response.status(),
      headers: { ...response.headers(), "content-type": "application/json" },
      body: JSON.stringify(body),
    });
  });
  await mismatch.goto(base + "#risk", { waitUntil: "domcontentloaded" });
  await waitForTab(mismatch, "risk");
  assert.equal(fullAttempt, 2,
    "generation mismatch was not rejected and retried without cache");
  assert.deepEqual(mismatchState.failures, []);
  assert.deepEqual(mismatchState.errors, []);
}

async function testGuardrailTallyFollowsTheRows(browser, base) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await withoutWarmup(page);
  await stubLiveOrigin(page, {
    patch: (name, json) => {
      if (!["overview.json", "dashboard.json"].includes(name)) return null;
      json.risk_guardrail = {
        computed: true, breach_count: 0,
        breaches: [{ detail: "Limit crossed", severity: "high" }],
        hard_stop_watch: [{ detail: "Hard stop crossed", severity: "critical" }],
      };
      return json;
    },
  });
  await page.goto(base, { waitUntil: "domcontentloaded" });
  await waitForTab(page, "hero");
  assert.equal(await page.locator("#overview-guardrail-count").textContent(), "2 项触发");
  assert.equal(await page.locator("#overview-guardrail-list .risk-alert").count(), 2);
  await clickTab(page, "risk");
  await waitForTab(page, "risk");
  assert.equal(await page.locator("#guardrail-count").textContent(), "2 项触发");
  assert.equal(await page.locator("#guardrail-list .risk-alert").count(), 2);
  await page.close();
}

// #2140: the first-paint bundle's light renderers must not write another panel's card.
// A reader deep-linked into Risk / Reflect who visits Overview and comes back used to
// find the Overview pass's copy (no "连续 N 天" chips, no 幅度校准 row), and the tab's
// render-version gate never painted the full one back.
async function testOverviewDoesNotOverwriteTheDetailPanelsCards(browser, base) {
  const cases = [
    { tab: "risk", sel: "#guardrail-list", probe: ".risk-age" },
    { tab: "reflect", sel: "#honesty-body", probe: null },
  ];
  for (const { tab, sel, probe } of cases) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const state = observe(page);
    await stubLiveOrigin(page, {
      // Give every hard-gate row an age so the Risk card has chips to lose,
      // whatever today's data holds.
      patch: (name, json) => {
        if (name !== "dashboard.json" || !json.risk_guardrail) return null;
        (json.risk_guardrail.breaches || []).forEach(b => { b.age_days = 5; });
        return json;
      },
    });
    await page.goto(base + "#" + tab, { waitUntil: "domcontentloaded" });
    await waitForTab(page, tab);
    const read = () => page.evaluate(({ sel, probe }) => {
      const el = document.querySelector(sel);
      return { html: el ? el.innerHTML : null, probes: probe && el ? el.querySelectorAll(probe).length : null };
    }, { sel, probe });
    const before = await read();
    assert.ok(before.html && before.html.trim(), `${sel} rendered nothing on ${tab}`);
    if (probe) assert.ok(before.probes > 0, `${sel} carries no ${probe} to lose`);
    await clickTab(page, "hero");
    // waitForTab("hero") wants the overview projection; DATA is the full document by now.
    await page.waitForFunction(() => {
      const panel = document.querySelector('.panel[data-panel="hero"]');
      return panel?.classList.contains("active") && !panel.hasAttribute("aria-busy")
        && !panel.querySelector(":is(.hero-section,.card).is-pending");
    });
    await page.waitForTimeout(300);
    await clickTab(page, tab);
    await waitForTab(page, tab);
    const after = await read();
    assert.equal(after.html, before.html,
      `${sel} on ${tab} changed after a visit to Overview (probes ${before.probes} → ${after.probes})`);
    assert.deepEqual(state.errors, []);
    await page.close();
  }
}

// The publisher reads the FX cache offline and still serves one the daily
// refresh stopped updating — the peg keeps that a small error — but the hero's
// provenance line has to say so instead of looking like a fresh quote (#1781).
async function testAStaleFxRateSaysSoOnTheHero(browser, base) {
  const warning = "USDHKD cache is 121h old (not refreshed within 96h); using the stale cached rate";
  const context = await browser.newContext({ viewport: { width: 375, height: 812 } });
  const page = await context.newPage();
  const state = observe(page);
  await stubLiveOrigin(page, {
    patch: (_name, payload) => payload.fx ? ({
      ...payload,
      fx: { ...payload.fx, stale: true, age_hours: 121.4, warning },
    }) : null,
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  const fx = page.locator("#fx-rate-usd");
  assert.match(await fx.textContent(), /USDHKD \d\.\d{4} .*缓存 121h 未刷新$/,
    "a stale FX cache rendered like a fresh quote");
  assert.equal(await fx.getAttribute("title"), warning);
  assert.deepEqual(state.errors, []);
  await context.close();

  const freshContext = await browser.newContext({ viewport: { width: 375, height: 812 } });
  const fresh = await freshContext.newPage();
  await stubLiveOrigin(fresh, {
    patch: (_name, payload) => payload.fx ? ({
      ...payload,
      fx: { ...payload.fx, stale: false, age_hours: 9.5, warning: null },
    }) : null,
  });
  await fresh.goto(base, { waitUntil: "networkidle" });
  await waitForData(fresh);
  assert.doesNotMatch(await fresh.locator("#fx-rate-usd").textContent(), /未刷新/,
    "a cache inside its tolerance was flagged as degraded");
  await freshContext.close();
}

// The first-screen curve can be read day by day: hover, press-and-drag, or the
// arrow keys. What it prints must be a day the page already states — parked on
// the low-point marker it has to print the footnote's own 最低, and at the right
// edge the headline itself. A readout that interpolated between snapshots, or
// mapped the pointer onto a different series, would print neither.
async function testTheHeroCurveReadsOutTheDayUnderThePointer(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  const state = observe(page);
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await page.waitForSelector("#hero-spark .hs-scrub");
  const at = await page.evaluate(() => {
    const host = document.getElementById("hero-spark");
    const plot = host.querySelector(".hs-scrub").getBoundingClientRect();
    const curve = host.querySelector(".hs-line");
    const vertices = curve.getAttribute("d").slice(1).split("L")
      .map(pair => pair.trim().split(" ").map(Number));
    const low = vertices.reduce((a, b) => b[1] > a[1] ? b : a);
    return {
      lowX: new DOMPoint(...low).matrixTransform(curve.getScreenCTM()).x, rightX: plot.right - 1, y: plot.top + plot.height / 2,
      foot: host.querySelector(".hs-foot-low").textContent,
      headline: document.getElementById("hero-pnl").textContent.trim(),
      idle: getComputedStyle(host.querySelector(".hs-read")).visibility,
    };
  });
  assert.equal(at.idle, "hidden", "the readout shows before anything points at the curve");
  const readout = () => page.evaluate(() => {
    const host = document.getElementById("hero-spark");
    const read = host.querySelector(".hs-read"), plot = host.querySelector(".hs-scrub");
    const r = read.getBoundingClientRect(), p = plot.getBoundingClientRect();
    return {
      text: read.textContent.trim(),
      visible: getComputedStyle(read).visibility,
      inside: r.left >= p.left - 0.5 && r.right <= p.right + 0.5
        && r.top >= p.top - 1 && r.bottom <= p.bottom + 1,
      lens: read.querySelector("polyline").points.numberOfItems,
      point: read.querySelector("circle").cx.baseVal.value,
      spoken: plot.getAttribute("aria-valuetext"),
    };
  });
  const footLow = /最低\s*(\S+?)（(\d\d-\d\d)）/.exec(at.foot);
  assert(footLow, `no 最低 in the footnote to compare with: ${at.foot}`);

  await page.mouse.move(at.lowX, at.y);
  const onLow = await readout();
  assert.equal(onLow.visible, "visible", "hovering the curve shows no readout");
  assert.equal(onLow.text, `${footLow[2]} ${footLow[1]}`,
    "on the low-point marker the readout disagrees with the footnote's 最低");
  assert.equal(onLow.spoken, onLow.text, "the slider announces a different day than it prints");

  await page.mouse.move(at.rightX, at.y);
  const onLast = await readout();
  assert(onLast.text.endsWith(" " + at.headline),
    `at the right edge the readout (${onLast.text}) is not the headline (${at.headline})`);
  assert(onLast.inside && onLow.inside, "the readout runs past the edge of the plot");
  assert.equal(onLast.lens, 7);
  assert.equal(onLast.point, 49, "the zoomed marker must follow the last observation");

  await page.mouse.move(at.rightX, at.y + 400);
  assert.equal((await readout()).visible, "hidden", "the readout stays after the pointer left");

  // Keyboard: one day back from today, and Escape puts it away.
  await page.focus("#hero-spark .hs-scrub");
  await page.keyboard.press("ArrowLeft");
  const stepped = await readout();
  assert.equal(stepped.visible, "visible", "ArrowLeft on the curve reads nothing");
  assert.notEqual(stepped.text, onLast.text, "ArrowLeft did not leave today");
  assert(stepped.point < onLast.point, "keyboard movement must also move the zoomed marker");
  await page.keyboard.press("ArrowRight");
  assert.equal((await readout()).text, onLast.text, "ArrowRight did not return to today");
  await page.keyboard.press("Escape");
  assert.equal((await readout()).visible, "hidden", "Escape left the readout up");

  const bars = page.locator(".ht-chart .rc-bars");
  const caption = page.locator(".ht-chart .rc-cap");
  const original = await caption.textContent();
  await bars.press("Home");
  assert.equal(await bars.getAttribute("aria-valuenow"), "0");
  assert.equal(await caption.textContent(), await bars.locator("i").first().getAttribute("data-reading"));
  await bars.press("End");
  assert.equal(await caption.textContent(), await bars.getAttribute("aria-valuetext"));
  assert.equal(await bars.locator("i.picked:last-child").count(), 1);
  await bars.press("Escape");
  assert.equal(await caption.textContent(), original);
  await bars.hover({ position: { x: 1, y: 14 } });
  assert.equal(await bars.locator("i.picked:first-child").count(), 1);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await bars.press("ArrowRight");
  assert.equal(await bars.getAttribute("aria-valuenow"), "1");
  assert.equal(await bars.locator(".picked").evaluate(el => getComputedStyle(el).scale), "none");
  assert.deepEqual(state.errors, []);
  await context.close();
}

// The profit detail contains a ruler from the lowest profit on record to the highest,
// with today marked on it. Its two ends are those two numbers whatever their
// sign, and the percentage printed beside it is the marker's own position: a
// second derivation of "where am I" is how a gap to the high once read as
// recovered (#2881).
async function testTheProfitRulerPrintsThePositionItDraws(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  const leg = (low, high, now, currency) => ({
    peak: { value: high, date: "2026-10-06" }, trough: { value: low, date: "2026-07-29" },
    current: { value: now, date: "2026-10-09" }, from_peak_abs: now - high, at_low: now === low, currency,
  });
  await stubLiveOrigin(page, {
    patch: (_name, payload) => payload.drawdown ? ({
      ...payload,
      totals: { ...payload.totals, hk: { ...payload.totals?.hk, value_hkd: null, cash_hkd: 1200 } },
      drawdown: { ...payload.drawdown, profit: {
        us: leg(-21.05, 2420.77, 1870.33, "USD"),          // crosses break-even
        hk: leg(-50304.24, -13820.68, -48309.84, "HKD"),   // never above zero
        combined: leg(-40000, -2000, -2100, "HKD"),        // a hair under the high
      } },
    }) : null,
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "risk");
  await waitForTab(page, "risk");
  const extFold = page.locator(".reading-fold:has(#ext-grid) > summary");
  if (await extFold.count()) await extFold.click();
  const read = key => page.evaluate(id => {
    const root = document.getElementById(id);
    const more = root.querySelector(".pr-more");
    if (more) more.open = true;
    const track = root.querySelector(".pr-range-track").getBoundingClientRect();
    const dot = root.querySelector(".pr-dot").getBoundingClientRect();
    const loss = root.querySelector(".pr-loss").getBoundingClientRect();
    return {
      at: (dot.left + dot.width / 2 - track.left) / track.width,
      loss: loss.width / track.width,
      printed: root.querySelector(".pr-pos b").textContent,
      ends: [...root.querySelectorAll(".pr-ends b")].map(node => node.textContent),
      zero: root.querySelector(".pr-zero").textContent,
      zeroLine: !!root.querySelector(".pr-zero-line"),
      flag: root.querySelector(".ext-flag")?.textContent || "",
    };
  }, `ext-region-${key}`);

  // 69 days from trough to peak out of 72 calendar days. Money position
  // differs across markets, but these dates must align on the same axis.
  for (const width of [360, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const rows = await page.locator("#ext-grid .profit-time").evaluateAll(nodes => nodes.map(root => {
      const axis = root.querySelector(".profit-axis").getBoundingClientRect();
      const fraction = sel => {
        const event = root.querySelector(sel);
        const x = parseFloat(getComputedStyle(event, "::before").left);
        const label = event.querySelector("span").getBoundingClientRect();
        return label.left >= axis.left - 1 && label.right <= axis.right + 1 ? x / axis.width : -1;
      };
      return [fraction(".low"), fraction(".high")];
    }));
    assert.equal(rows.length, 3);
    for (const [low, high] of rows) {
      assert(Math.abs(low) < .01 && Math.abs(high - 69 / 72) < .01,
        `profit dates or labels misplaced at ${width}px: ${low}, ${high}`);
    }
  }
  const us = await read("us");
  assert.deepEqual(us.ends, ["−$21", "+$2,421"], "the ruler's ends are not the two extremes");
  assert.equal(us.printed, "77%");
  assert(Math.abs(us.at - 0.7746) < 0.01, `the marker sits at ${us.at}, the card prints ${us.printed}`);
  assert(us.zeroLine && us.zero === "0" && us.loss > 0 && us.loss < 0.02,
    "break-even is inside this range and was not drawn where it falls");

  const hkTotal = page.locator("#ext-region-hk .ext-row")
    .filter({ hasText: "＝真实总资产" }).locator(".v");
  assert.equal(await hkTotal.textContent(), "—", "HK cash alone must not become total assets");
  await hkTotal.evaluate(node => {
    const fold = node.closest("details");
    if (fold) fold.open = true;
    node.textContent = "−HK$123,456,789,012,345.67";
  });
  for (const width of [360, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    assert(await hkTotal.evaluate(node => {
      const row = node.closest(".ext-row").getBoundingClientRect();
      const box = node.getBoundingClientRect();
      return box.width > 0 && box.left >= row.left - 1 && box.right <= row.right + 1
        && node.scrollWidth <= node.clientWidth + 1 && node.scrollHeight <= node.clientHeight + 1;
    }), `long HK amount clipped at ${width}px`);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  const hk = await read("hk");
  assert.deepEqual(hk.ends, ["−HK$50,304", "−HK$13,821"],
    "a high that is still a loss must be drawn as itself, not dropped or zeroed");
  assert.equal(hk.printed, "5%");
  assert(Math.abs(hk.at - 0.0547) < 0.01, `the marker sits at ${hk.at}, the card prints ${hk.printed}`);
  assert(!hk.zeroLine && hk.zero === "0 →" && hk.loss > 0.99,
    "a range wholly below zero must say break-even lies off its high end");

  const combined = await read("combined");
  assert.equal(combined.printed, ">99%", "rounding claimed the high while a gap to it remains");
  assert.equal(combined.flag, "", "the card flagged a record high it has not reached");
  await context.close();
}

async function testDrawdownUsesPublishedHistory(browser, base) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await stubLiveOrigin(page, {
    patch: (name, payload) => name === "dashboard.json" ? {
      ...payload,
      fx: { ...payload.fx, usdhkd: 8 },
      drawdown: {
        ...payload.drawdown,
        combined: { peak: { value: 80000 }, max_dd_pct: -40, max_dd_abs: 32000 },
        profit: {
          ...payload.drawdown?.profit,
          combined: {
            peak: { value: 16000, date: "2026-01-01" },
            trough: { value: -8000, date: "2026-02-01" },
            current: { value: 4000, date: "2026-03-01" },
          },
        },
      },
    } : null,
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "reflect");
  await waitForTab(page, "reflect");
  assert.equal(await page.locator("#kpi-maxdd").textContent(), "−40.0%");
  assert.equal(await page.locator("#kpi-maxdd-sub").textContent(), "−$4,000 · 峰值 $10,000");

  await clickTab(page, "risk");
  await waitForTab(page, "risk");
  const curve = page.locator(".risk-dd-canvas");
  await curve.press("Home");
  assert.equal(await page.locator(".risk-dd-tooltip circle").getAttribute("cx"), "3");
  await curve.press("End");
  assert.equal(await page.locator(".risk-dd-tooltip circle").getAttribute("cx"), "49");
  assert.match(await curve.getAttribute("aria-valuetext"), /利润.*回撤/);
  await curve.press("Escape");
  assert.equal(await page.locator(".risk-dd-tooltip").isVisible(), false);
  assert.equal((await page.locator("#ext-region-combined")
    .locator("xpath=../preceding-sibling::*[1]").textContent()).trim(), "总利润走势");
  await context.close();
}

async function testMissingFxDoesNotFabricateCombinedValues(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  const state = observe(page);
  await stubLiveOrigin(page, {
    patch: (_name, payload) => ({
      ...payload,
      fx: { ...(payload.fx || {}), usdhkd: null },
    }),
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  assert.equal(await page.locator("#fx-rate-usd").textContent(), "FX unavailable");

  await clickTab(page, "reflect");
  await waitForTab(page, "reflect");
  if (await page.locator("#returns-detail > summary").count()) await page.locator("#returns-detail > summary").click();
  if (await page.locator("#daily-detail > summary").count()) await page.locator("#daily-detail > summary").click();
  await page.waitForFunction(() => window.echarts &&
    window.echarts.getInstanceByDom(document.getElementById("chart-daily-pnl")) &&
    window.echarts.getInstanceByDom(document.getElementById("chart-realized")));

  const values = await page.evaluate(() => {
    const option = id => window.echarts.getInstanceByDom(document.getElementById(id)).getOption();
    const daily = option("chart-daily-pnl").series;
    const realized = option("chart-realized").series;
    return {
      floatPct: document.getElementById("kpi-floatpct").textContent.trim(),
      maxDrawdown: document.getElementById("kpi-maxdd").textContent.trim(),
      bestDayDate: document.getElementById("kpi-bestday-date").textContent.trim(),
      worstDayDate: document.getElementById("kpi-worstday-date").textContent.trim(),
      combinedAssets: document.getElementById("ext-region-combined").textContent,
      daily: daily.flatMap(s => s.data.map(v => v && typeof v === "object" ? v.value : v)),
      realizedHk: realized.map(s => s.data[1]),
    };
  });

  assert.equal(values.floatPct, "—", "Reflect fabricated a combined floating return without FX");
  assert.equal(values.maxDrawdown, "—", "Reflect fabricated a combined drawdown without FX");
  assert.equal(values.bestDayDate, "no data", "the best-day tile dated a day it could not judge");
  assert.equal(values.worstDayDate, "no data", "the worst-day tile dated a day it could not judge");
  assert(!values.combinedAssets.includes("真实总资产"),
    "the combined asset card silently converted HKD without FX");
  assert(values.daily.length > 0 && values.daily.every(v => v == null),
    "the combined daily P&L chart silently converted HKD without FX");
  assert(values.realizedHk.length > 0 && values.realizedHk.every(v => v == null),
    "the realized chart silently converted its HK leg without FX");

  // Not fabricating is half the rule; the other half is saying why the numbers
  // are gone. An unexplained empty chart reads as "no data", not "no FX".
  const notes = await page.evaluate(() => {
    const option = id => window.echarts.getInstanceByDom(document.getElementById(id)).getOption();
    const bm = document.getElementById("benchmark-stale");
    return {
      equityLine: bm.style.display === "none" ? "" : bm.textContent,
      daily: JSON.stringify(option("chart-daily-pnl").graphic || []),
      realized: JSON.stringify(option("chart-realized").graphic || []),
    };
  });
  assert(notes.equityLine.includes("汇率缺失"),
    `the equity card did not say why the combined curve is empty: ${JSON.stringify(notes.equityLine)}`);
  assert(notes.daily.includes("汇率缺失"),
    "the combined daily P&L chart went blank without naming the missing FX rate");
  assert(notes.realized.includes("汇率缺失"),
    "the realized chart dropped its HK leg without naming the missing FX rate");
  assert.deepEqual(state.errors, [], `missing FX raised page errors: ${state.errors.join(" | ")}`);
  await context.close();
}

async function testNewsDigestGeneratedTimeUsesHkt(browser, base) {
  const context = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    timezoneId: "America/Los_Angeles",
  });
  const page = await context.newPage();
  await stubLiveOrigin(page, {
    patch: (name, payload) => {
      if (name !== "us_news_digest.json") return null;
      return {
        ...payload,
        generated_at: "2026-09-20T03:37:35.717Z",
        digest_markdown: "## Test\n- material update\n\n### Risk\n- watch closely",
      };
    },
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "market");
  await waitForTab(page, "market");
  await page.waitForFunction(() =>
    document.querySelector("#news-digest .digest-meta")?.textContent.includes("generated:"));

  await page.locator("#open-news-digest-btn").click();
  const digest = page.locator("#cw-drawer-body");
  assert.deepEqual((await digest.locator("h3").allTextContents()).slice(0, 2), ["Test", "Risk"],
    "both accepted digest heading levels must render as headings");
  assert(!(await digest.textContent()).includes("## Test"),
    "the digest printed an accepted heading as literal markdown");
  await page.keyboard.press("Escape");

  const meta = (await page.locator("#news-digest .digest-meta").textContent()).trim();
  assert(meta.includes("2026/9/20 11:37:35"),
    `news digest generated time did not render in HKT: ${meta}`);
  assert(!meta.includes("2026/9/19"),
    `news digest generated time leaked the viewer's local date: ${meta}`);
  // An unlabelled timestamp still reads as local time to a viewer outside HKT —
  // the same " HKT" suffix every other timestamp on this page carries.
  assert(meta.endsWith("HKT"),
    `news digest generated time did not name its zone: ${meta}`);
  await context.close();
}

async function testAnEmptyRadarAndBriefCardSayWhatFailed(browser, base) {
  // #2189: both readers ignored the status the producers write. The radar
  // blamed a source that fails from CI every run, and the brief card kept
  // its static copy while its date moved to a day with no valid judgment.
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await stubLiveOrigin(page, {
    patch: (name, json) => {
      if (name === "influencer_feed.json") {
        return {
          ...json,
          items: [{ author: "Fixture author" }],
          source_status: {},
          llm_filter_status: "ok",
        };
      }
      if (name === "brief_projection.json") {
        return { ...json, judgment_status: "invalid", portfolio_judgment: null };
      }
      return null;
    },
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await page.waitForFunction(() =>
    document.getElementById("latest-brief-link")?.getAttribute("href")?.startsWith("memory/"));
  const summary = (await page.locator("#latest-brief-summary").textContent()).trim();
  assert(summary.includes("未通过校验"),
    `brief card kept its fallback copy for an invalid judgment: ${summary}`);

  await clickTab(page, "market");
  await waitForTab(page, "market");
  await page.waitForFunction(() => document.getElementById("infl-roster")?.textContent === "Fixture author");
  await page.evaluate(() => {
    DATA.influencer_feed = { ...DATA.influencer_feed, llm_filter_status: "failed_kept_previous" };
    refreshTab("market");
  });
  const empty = (await page.locator("#infl-feed .empty-state").textContent()).trim();
  assert(empty.includes("LLM 相关性筛选本轮失败"),
    `influencer radar did not say its filter failed: ${empty}`);
  assert((await page.locator("#infl-asof").textContent()).includes("本轮筛选失败"),
    "influencer radar timestamp did not flag the failed run");
  assert.equal(await page.locator("#infl-roster").textContent(), "",
    "influencer radar kept the previous authors after the filter failed");
  await page.close();
}

async function testCurrentHoldingsOwnDecisionMatrixMembership(browser, base) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const state = observe(page);
  await stubLiveOrigin(page);
  await page.route(/\/assets\/data\/brief_projection\.json(?:\?.*)?$/, async route => {
    const payload = JSON.parse(fs.readFileSync(
      path.resolve(ROOT, "assets/data/brief_projection.json"), "utf8"));
    const dashboard = JSON.parse(fs.readFileSync(
      path.resolve(ROOT, "assets/data/dashboard.json"), "utf8"));
    const active = [...(dashboard.holdings?.us || []), ...(dashboard.holdings?.hk || [])]
      .filter(row => row && row.is_active !== false && (row.shares ?? 0) > 0);
    assert(active.length > 1, "fixture needs current holdings");
    // Remove a genuinely active name and add a zero-share name. The old
    // implementation rendered the sidecar verbatim, so it both retained
    // CLOSED and silently dropped the active name.
    payload.tickers = (payload.tickers || [])
      .filter(row => row.ticker !== active[0].ticker)
      .concat([{
        ticker: "CLOSED", leg: "US", facts: {}, technical: {}, risk: {},
        status: { rank: 5, label: "stale", state: "neutral" },
      }]);
    payload.add_campaign = {
      status: "current", packet_generated_at: "2026-08-13T08:00:00+08:00",
      diagnostics: { held_names: active.length, authority_candidate_count: 0,
        observed_candidate_count: 2, observed_idea_count: 1,
        early_exploration_ready_count: 0, early_exploration_ready_idea_count: 0,
        tier_counts: { validated: 0, exploration: 0, none: active.length } },
      candidates: [
        { ticker: active[0].ticker, leg: "US", state: "insufficient_evidence",
          tier: "none", evidence_families: [], authority_blockers:
          ["independent_evidence_families"], execution_blockers: [],
          target_tranche_level: 0, max_add_shares: 0 },
        { ticker: active[1].ticker, leg: "HK", state: "waiting_timing",
          source_ticker: active[1].ticker, is_proxy: false,
          tier: "exploration", evidence_families:
          ["price_relative", "point_in_time_information"],
          sources: ["factor", "information"], authority_blockers: [],
          execution_blockers: [], target_tranche_level: 0.25, max_add_shares: 1 },
      ],
      run_card: { run_id: "add_alpha_walkforward-fixture", coverage: {
        factor_dates: 11, information_dates: 12, overlap_dates: 10,
        prospective_information_dates: 0,
        authority_classifications: { none: 186, exploration: 6, validated: 0 },
        early_trend: { observed_candidates: 2, information_confirmed: 1,
          exploration_ready: 0 },
      }, markets: {
        us: { t1: { n: 4, mean_return: .03, hit_rate: 1 },
          t5: { n: 0, status: "collecting" }, t20: { n: 0, status: "collecting" } },
        hk: { t1: { n: 2, mean_return: .01, hit_rate: .5 },
          t5: { n: 0, status: "collecting" }, t20: { n: 0, status: "collecting" } },
      }, early_trend: {
        us: { observed: { t1: { n: 1, mean_return: .02, hit_rate: 1 },
          t5: { n: 1, mean_return: .05, hit_rate: 1 } } },
        hk: { observed: { t1: { n: 1, mean_return: -.01, hit_rate: 0 },
          t5: { n: 0, status: "collecting" } } },
      }},
    };
    await route.fulfill({ status: 200, contentType: "application/json",
      body: JSON.stringify(payload) });
  });
  await page.goto(base + "#drill", { waitUntil: "domcontentloaded" });
  await waitForTab(page, "drill");

  const membership = await page.evaluate(() => {
    const active = [...(DATA.holdings?.us || []), ...(DATA.holdings?.hk || [])]
      .filter(row => row && row.is_active !== false && (row.shares ?? 0) > 0)
      .map(row => row.ticker).sort();
    const rendered = [...document.querySelectorAll("#book-tbody tr.book-row td:first-child .ticker")]
      .map(cell => cell.textContent.trim()).sort();
    return { active, rendered };
  });
  assert.deepEqual(membership.rendered, membership.active,
    "stale brief projection still owns current-holdings membership");
  assert(!membership.rendered.includes("CLOSED"), "sold-out projection row survived");
  await page.locator("#changes > summary").click();
  assert.match(await page.locator("#add-campaign-card").innerText(), /US ·|HK ·/,
    "campaign did not keep markets separate");
  assert.match(await page.locator("#add-campaign-card").innerText(), /样本中 · n=0/,
    "zero sample was rendered as performance instead of collecting");
  assert.match(await page.locator("#add-campaign-card").innerText(), /早期候选/,
    "early candidate evidence stayed hidden from the rendered campaign");
  assert.match(await page.locator("#add-campaign-card").innerText(), /想法 1/,
    "underlying-deduplicated early idea count was not rendered");

  await clickTab(page, "reflect");
  await waitForTab(page, "reflect");
  const legacy = page.locator("#plan-bucket-bars .name", {
    hasText: "触发才加",
  });
  if (await legacy.count()) assert.match(await legacy.first().innerText(), /历史混合口径/);
  assert.deepEqual(state.failures, []);
  assert.deepEqual(state.errors, []);
  await page.close();
}

async function testLiveDataOrigin(browser, base) {
  // The first paint must stay on this origin. `overview.json` is the only fetch
  // on the LCP path, so a second origin's handshake there is paid by every cold
  // visit — Lighthouse included — to save a wait nobody is watching yet.
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const state = observe(page);
  await withoutWarmup(page);
  const served = await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  assert.deepEqual(served, [], "the first paint reached across origins for its data");

  // Every poll after it must read the branch, which is ~14 minutes ahead of
  // this origin during a session (#367). A poll that keeps reading Pages is the
  // regression this whole change exists to prevent.
  await page.evaluate(() => loadData(false));
  assert.deepEqual(served, ["overview.json"],
    "the background poll did not read the data branch");

  // The full document has to follow overview.json across, or the two halves of
  // one generation come from origins ~14 minutes apart and never line up.
  await clickTab(page, "risk");
  await waitForTab(page, "risk");
  assert.ok(served.includes("dashboard.json"),
    "the full document was not read from the data branch");
  assert.equal(state.fullRequests, 1, "the full document was fetched more than once");
  await clickTab(page, "market");
  await waitForTab(page, "market");
  for (const sidecar of ["macro", "sentiment", "influencer_feed", "us_news_digest", "em_news"]) {
    assert.ok(served.includes(sidecar + ".json"), sidecar + " did not use the live origin");
  }
  assert.deepEqual(state.failures, []);
  assert.deepEqual(state.errors, []);
  await page.close();

  // A data branch we cannot reach must cost one attempt, not one per poll, and
  // must leave a working page behind.
  const offline = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const offlineState = observe(offline);
  await withoutWarmup(offline);
  const attempts = await stubLiveOrigin(offline, { fail: true });
  await offline.goto(base, { waitUntil: "networkidle" });
  await waitForData(offline);
  await offline.evaluate(() => loadData(false));
  // Asserted here, before the next poll succeeds and repairs the label: the one
  // honest statement on screen is how old the generation being rendered is, and
  // a failed background poll must not overwrite it with a string that says
  // nothing about it.
  assert.match(await offline.evaluate(() =>
    document.getElementById("last-updated").textContent), /更新 · /,
    "a failed poll replaced the age of the generation still on screen");
  // Three polls, not two. The second falls back and succeeds, and it is the
  // third that catches a fallback which forgets — re-promoting the dead origin
  // after every recovery makes every other poll fail.
  await offline.evaluate(() => loadData(false));
  await offline.evaluate(() => loadData(false));
  assert.equal(attempts.length, 1,
    "an unreachable data branch was retried on every poll instead of being dropped");
  await waitForData(offline);
  assert.deepEqual(offlineState.failures, []);
  assert.deepEqual(offlineState.errors, []);
  await offline.close();
}

async function testEquityTouch(browser, base) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
  });
  const page = await context.newPage();
  const state = observe(page);
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  // Equity Curve 已从 Overview 挪进 Reflect（首屏曲线减负），触屏契约跟着卡片走。
  await clickTab(page, "reflect");
  await waitForTab(page, "reflect");
  await page.locator(".native-equity-canvas").scrollIntoViewIfNeeded();
  const box = await page.locator(".native-equity-canvas").boundingBox();
  assert(box, "equity canvas has no layout box");
  const session = await context.newCDPSession(page);
  const y = box.y + box.height / 2;

  await dispatchTouch(session, "touchStart", [{ x: box.x + box.width / 2, y }]);
  await dispatchTouch(session, "touchEnd", []);
  await page.waitForTimeout(100);
  assert(await page.locator(".native-equity-tooltip").isVisible(), "chart tap did not open its tooltip");

  await page.locator('.seg-btn[data-mkt="hk"]').first().click();
  await page.waitForFunction(() =>
    document.querySelector("#equity-title")?.textContent.includes("港股 HKD"));
  await dispatchTouch(session, "touchStart", [{ x: box.x + box.width / 2, y }]);
  await dispatchTouch(session, "touchEnd", []);
  await page.waitForTimeout(100);
  const hkTooltip = await page.locator(".native-equity-tooltip").innerText();
  assert.match(hkTooltip, /回撤:\s*(?:−?HK\$[\d,]+|[-\d.]+%)/,
    "HK drawdown still rendered as an empty dash");
  assert.match(hkTooltip, /% 不适用/,
    "negative-profit HK drawdown did not explain its amount fallback");

  // Reflect 已是 pager 最后一页：向左滑没有下一页，改为向右滑回上一页（plan），
  // 验证的仍是「离开图表所在页后，悬停/点选留下的 tooltip 必须清掉」。
  const xs = [45, 100, 150, 200, 250, 300, box.x + box.width - 5];
  await dispatchTouch(session, "touchStart", [{ x: xs[0], y }]);
  for (const x of xs.slice(1)) {
    await dispatchTouch(session, "touchMove", [{ x, y }]);
    await page.waitForTimeout(20);
  }
  await dispatchTouch(session, "touchEnd", []);
  await page.waitForFunction(() => {
    const pager = document.getElementById("pager");
    const panel = document.querySelector('.panel[data-panel="plan"]');
    return document.querySelector(".tab-btn.active")?.dataset.tab === "plan" &&
      Math.abs(panel.getBoundingClientRect().left - pager.getBoundingClientRect().left) <= 1;
  }, null, { polling: "raf", timeout: 5000 });
  assert.equal(await page.locator(".native-equity-tooltip").isVisible(), false,
    "pager swipe left a stale chart tooltip");
  assert.deepEqual(state.failures, []);
  assert.deepEqual(state.errors, []);
  await context.close();
}

// `currentTab()` used to read pager.scrollLeft/clientWidth, which forces layout,
// and the hero render loop calls it between renderers — right after each one's
// DOM writes. That interleave cost 162ms of the 1,016ms spent in layout on a
// mobile startup profile (#442). It now reads an index updated only by explicit
// navigation or after native scrolling settles.
//
// The guard exists to stop a render in flight when the user navigates away, so
// "it no longer forces layout" is only half of what has to hold: the cache must
// also still tell the truth about where the pager is.
async function testTabGuardWithoutForcedLayout(browser, base) {
  const context = await browser.newContext({
    viewport: { width: 412, height: 823 }, isMobile: true, hasTouch: true,
  });
  const page = await context.newPage();
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);

  // 1. A full hero render must not read the pager's geometry at all. Counting on
  //    the element shadows the prototype getter, so this measures real accesses
  //    rather than trusting the source.
  const reads = await page.evaluate(async () => {
    const pager = document.getElementById("pager");
    const descriptor = Object.getOwnPropertyDescriptor(Element.prototype, "scrollLeft");
    let count = 0;
    Object.defineProperty(pager, "scrollLeft", {
      configurable: true,
      get() { count += 1; return descriptor.get.call(this); },
    });
    loadData(false);
    await new Promise(resolve => setTimeout(resolve, 1500));
    delete pager.scrollLeft;
    return count;
  });
  assert.equal(reads, 0,
    `hero render forced ${reads} layout-inducing read(s) of pager.scrollLeft`);

  // 2. The guard must observe a tab change immediately. This is stricter than
  //    the geometry was: scrollTo is smooth, so scrollLeft kept reporting the
  //    OLD tab for the length of the animation, and the render it was supposed
  //    to abort carried on until the scroll caught up.
  const afterGoTo = await page.evaluate(() => {
    goToTab("risk");
    return currentTab();
  });
  assert.equal(afterGoTo, "risk", "currentTab() did not follow goToTab synchronously");

  // 3. And it must follow a scroll the code did not initiate once the browser
  //    says native momentum + snap have settled. Live gesture frames deliberately
  //    do no application-state or layout work.
  //
  //    Wait for the browser to emit the instant navigation's scroll event so
  //    the next write starts from a fully committed page rather than racing
  //    the cached index update.
  await page.waitForFunction(() => {
    const pager = document.getElementById("pager");
    const at = Math.round(pager.scrollLeft / (pager.clientWidth || 1));
    // Arrived AND stopped: keep the assertion about a committed position, not
    // merely the first frame whose rounded index happens to match.
    if (at !== TAB_ORDER.indexOf("risk")) { window.__settleAt = null; return false; }
    const stable = window.__settleAt === pager.scrollLeft;
    window.__settleAt = pager.scrollLeft;
    return stable;
  }, null, { polling: "raf", timeout: 5000 });
  await page.evaluate(() => {
    const pager = document.getElementById("pager");
    pager.scrollLeft = TAB_ORDER.indexOf("market") * pager.clientWidth;
    pager.dispatchEvent(new Event("scroll"));
    pager.dispatchEvent(new Event("scrollend"));
  });
  await page.waitForFunction(() => currentTab() === "market", null, { timeout: 4000 })
    .catch(() => { throw new Error("currentTab() drifted from an uninstrumented scroll"); });

  await context.close();
}

// The nav follows a horizontal drag while expensive panel activation waits for
// native snap. The settled position uses the real panel offset; JS never
// corrects native momentum afterward.
async function testMobilePagerCommitsStateAtTheRealSnapPoint(browser, base) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
  });
  const page = await context.newPage();
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);

  const duringGesture = await page.evaluate(async () => {
    const pager = document.getElementById("pager");
    // Hold a deterministic in-between position; this test is for the JS state
    // boundary, while CI's native swipe cases keep CSS snap on.
    pager.style.scrollSnapType = "none";
    pager.dispatchEvent(new Event("touchstart"));
    const indicator = document.querySelector(".tab-lens");
    indicator.style.transition = "none";
    const before = new DOMMatrix(getComputedStyle(indicator).transform).m41;
    pager.scrollLeft = pager.clientWidth * 0.6;
    pager.dispatchEvent(new Event("scroll"));
    await new Promise(requestAnimationFrame);
    return {
      active: document.querySelector(".tab-btn.active")?.dataset.tab,
      current: currentTab(),
      panel: document.querySelector(".panel.active")?.dataset.panel,
      // Read the single lens directly with interpolation disabled.
      indicatorDelta: new DOMMatrix(getComputedStyle(indicator).transform).m41 - before,
    };
  });
  assert.equal(duringGesture.current, "hero",
    "application state changed before native scrolling settled");
  assert.equal(duringGesture.active, "drill",
    "the nav did not follow the visually dominant page during the gesture");
  assert.equal(duringGesture.panel, "hero",
    "panel rendering changed while the touch gesture still owned the pager");
  assert(duringGesture.indicatorDelta > 0,
    "the mobile indicator did not move with the finger");

  const settled = await page.evaluate(async () => {
    const pager = document.getElementById("pager");
    const panel = document.querySelector('.panel[data-panel="drill"]');
    const target = () => pager.scrollLeft
      + panel.getBoundingClientRect().left - pager.getBoundingClientRect().left;
    const nativeScrollTo = pager.scrollTo.bind(pager);
    let positionWrites = 0;
    pager.scrollTo = (...args) => {
      positionWrites += 1;
      return nativeScrollTo(...args);
    };
    pager.scrollLeft = target() + 7;
    pager.dispatchEvent(new Event("scroll"));
    pager.dispatchEvent(new Event("touchend"));
    pager.dispatchEvent(new Event("scrollend"));
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const result = {
      active: document.querySelector(".tab-btn.active")?.dataset.tab,
      error: Math.abs(pager.scrollLeft - target()),
      positionWrites,
    };
    pager.scrollTo = nativeScrollTo;
    return result;
  });
  assert.equal(settled.active, "drill", "the settled page did not become active");
  assert.equal(await page.locator('.panel[data-panel="drill"]').evaluate(
    panel => getComputedStyle(panel).contentVisibility), "auto",
    "settling toggled content visibility and repainted the page");
  assert.equal(settled.positionWrites, 0,
    "JS rewrote the position after a native gesture instead of observing it");
  assert(settled.error >= 6,
    "the synthetic off-snap position was hidden by a forced correction");

  // A tab click may cross several pages. `scroll-snap-stop: always` correctly
  // keeps a finger swipe to one page, but it also forced the old smooth
  // programmatic scroll to stop at each intermediate snap point: Overview →
  // Risk visibly stranded on Holdings in mobile WebKit. Direct selection must
  // be atomic without weakening the one-page gesture contract.
  await page.evaluate(() => {
    document.getElementById("pager").style.scrollSnapType = "";
    document.querySelector('.tab-btn[data-tab="reflect"]').click();
  });
  await page.waitForFunction(() => {
    const pager = document.getElementById("pager");
    const panel = document.querySelector('.panel[data-panel="reflect"]');
    return document.querySelector(".tab-btn.active")?.dataset.tab === "reflect"
      && Math.abs(panel.getBoundingClientRect().left - pager.getBoundingClientRect().left) <= 1;
  }, null, { polling: "raf", timeout: 5000 }).catch(() => {
    throw new Error("a cross-page tab click stopped at an intermediate snap point");
  });
  await context.close();
}

// Exercise the browser-owned path rather than simulating scrollLeft: successive
// flicks must remain interruptible, a vertical/cancelled gesture must not turn
// into a page change, and an outward edge gesture must return to the edge snap.
async function testNativePagerGestureSequences(browser, base) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
  });
  const page = await context.newPage();
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  const session = await context.newCDPSession(page);
  const box = await page.locator("#pager").boundingBox();
  assert(box, "pager has no layout box");
  // Start the finger in the active panel's own top padding: ordinary page
  // chrome, not a nested table/chart scroller whose existing contract contains
  // horizontal overscroll. Measure the pager each time — the desk rail shows on
  // detail tabs only and pushes the pager down, so Overview's box would put
  // the finger on the rail, outside the pager.
  const gestureY = async () => {
    const now = await page.locator("#pager").boundingBox();
    return now.y + 5;
  };

  const flickLeft = async () => {
    const y = await gestureY();
    // The nav can reach the next label before momentum ends. Wait for the
    // browser's settle signal before starting another native finger gesture.
    const settled = page.evaluate(() => new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("pager did not emit scrollend")), 5000);
      document.getElementById("pager").addEventListener("scrollend", () => {
        clearTimeout(timer);
        resolve();
      }, { once: true });
    }));
    for (const [i, x] of [385, 325, 265, 205, 145, 85, 5].entries()) {
      await dispatchTouch(session, i ? "touchMove" : "touchStart", [{ x, y }]);
      if (i) await page.waitForTimeout(20);
    }
    await dispatchTouch(session, "touchEnd", []);
    await settled;
  };
  const waitAligned = async tab => page.waitForFunction(t => {
    const pager = document.getElementById("pager");
    const panel = document.querySelector(`.panel[data-panel="${t}"]`);
    return document.querySelector(".tab-btn.active")?.dataset.tab === t
      && Math.abs(panel.getBoundingClientRect().left - pager.getBoundingClientRect().left) <= 1;
  }, tab, { polling: "raf", timeout: 5000 }).catch(async () => {
    const state = await page.evaluate(() => ({
      active: document.querySelector(".tab-btn.active")?.dataset.tab,
      left: document.getElementById("pager").scrollLeft,
    }));
    throw new Error(`native pager did not align ${tab}: ${JSON.stringify(state)}`);
  });

  assert.equal(await page.locator('.panel[data-panel="risk"]').evaluate(
    panel => getComputedStyle(panel).contentVisibility), "auto",
    "a second-away page was forced hidden before a rapid follow-up swipe");
  await flickLeft();
  await waitAligned("drill");
  await page.waitForTimeout(50);
  await flickLeft();
  await waitAligned("risk");

  // Predominantly vertical motion is owned by the panel scroller. Ending it as
  // cancelled covers Safari handing the stream to vertical scrolling/system UI.
  const y = await gestureY();
  await dispatchTouch(session, "touchStart", [{ x: 205, y: y + 150 }]);
  await dispatchTouch(session, "touchMove", [{ x: 195, y: y + 20 }]);
  await dispatchTouch(session, "touchCancel", []);
  await page.waitForTimeout(250);
  await waitAligned("risk");

  // At the leading edge the native scroller may rubber-band visually, but it
  // must settle back to the real first snap without a JS position correction.
  await page.locator('.tab-btn[data-tab="hero"]').click();
  await waitAligned("hero");
  for (const [i, x] of [45, 100, 165, 235, 300, 350].entries()) {
    await dispatchTouch(session, i ? "touchMove" : "touchStart", [{ x, y }]);
    if (i) await page.waitForTimeout(12);
  }
  await dispatchTouch(session, "touchEnd", []);
  await page.waitForTimeout(250);
  await waitAligned("hero");
  await context.close();
}

// The refresh button is a ghost icon now: no label to swap, so the old CJK
// line-break failure mode is structurally gone. What must still hold is the
// geometry contract the old test guarded: clicking never changes the button's
// footprint (36px desktop / 44px touch circle), the brand never overlaps the nav links, and the
// flash classes (ok-flash / fresh-flash) still toggle as shape feedback.
// Measure geometry, don't grep stylesheet properties.
async function testTopbarFitsWhenRefreshLabelSwaps(browser, base) {
  // 360px is the narrowest width the wordmark is promised in full. 320px is
  // past that: there the brand may reach its ellipsis, but it still may not be
  // painted over the links — an un-clipped h1 in a shrunk flex item overlaps
  // them instead of getting narrower.
  const phones = [{ width: 320, mayTruncate: true }, { width: 360 },
                  { width: 390 }, { width: 412 }];
  for (const { width, mayTruncate } of phones) {
    const context = await browser.newContext({
      viewport: { width, height: 800 }, isMobile: true, hasTouch: true,
    });
    const page = await context.newPage();
    await stubLiveOrigin(page);
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);

    const idle = await page.locator("#refresh-btn").boundingBox();
    await page.click("#refresh-btn");
    // Click must toggle one of the two outcome flashes (new generation vs
    // already current) — the icon carries the feedback now, no text swap.
    await page.waitForFunction(
      () => {
        const b = document.querySelector("#refresh-btn");
        return b.classList.contains("fresh-flash") || b.classList.contains("ok-flash");
      },
      null, { timeout: 5000 },
    ).catch(() => { throw new Error(`refresh at ${width}px never flashed`); });

    const box = await page.evaluate(() => {
      const rect = el => el.getBoundingClientRect();
      const btn = document.getElementById("refresh-btn");
      const h1 = document.querySelector(".brand h1");
      // The four destinations are one disclosure in the top-right now. Its
      // panel is measured (it is where the four live), and the trigger is what
      // must not collide with the wordmark when the row is squeezed to 320px.
      const links = [...document.querySelectorAll("#site-menu .site-menu-item")];
      const nav = document.querySelector("#site-menu .site-menu-btn");
      const h1Box = rect(h1);
      const overlapsBrand = links.some(item => {
        const box = rect(item);
        return box.left < h1Box.right && box.right > h1Box.left &&
          box.top < h1Box.bottom && box.bottom > h1Box.top;
      });
      return {
        hasLabel: !!btn.querySelector(".lbl"),
        height: rect(btn).height,
        width: rect(btn).width,
        nav: links.map(item => item.textContent.trim()),
        linkHeights: links.map(item => rect(item).height),
        trigger: { left: Math.round(rect(nav).left), right: Math.round(rect(nav).right),
                   height: Math.round(rect(nav).height) },
        pageName: (nav.querySelector(".site-menu-label") || nav).textContent.trim(),
        overlapsBrand,
        stripOverflow: document.querySelector(".tabs").scrollWidth -
          document.querySelector(".tabs").clientWidth,
        clipped: h1.scrollWidth > h1.clientWidth + 0.5,
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        // What a finger gets, which is not what the eye gets: layout and hit testing must both reach 44px.
        reach: (() => {
          const measure = node => {
            const box = rect(node);
            const x = box.left + box.width / 2, y = box.top + box.height / 2;
            const owns = (dx, dy) => {
              const hit = document.elementFromPoint(x + dx, y + dy);
              return hit === node || node.contains(hit);
            };
            let up = 0, down = 0, left = 0, right = 0;
            while (up < 60 && owns(0, -up - 1)) up += 1;
            while (down < 60 && owns(0, down + 1)) down += 1;
            while (left < 60 && owns(-left - 1, 0)) left += 1;
            while (right < 60 && owns(right + 1, 0)) right += 1;
            return [left + right + 1, up + down + 1];
          };
          return measure(btn);
        })(),
        triggerReach: (() => {
          const box = rect(nav);
          const x = box.left + box.width / 2, y = box.top + box.height / 2;
          const owns = (dx, dy) => {
            const hit = document.elementFromPoint(x + dx, y + dy);
            return hit === nav || nav.contains(hit);
          };
          let up = 0, down = 0, left = 0, right = 0;
          while (up < 60 && owns(0, -up - 1)) up += 1;
          while (down < 60 && owns(0, down + 1)) down += 1;
          while (left < 60 && owns(-left - 1, 0)) left += 1;
          while (right < 60 && owns(right + 1, 0)) right += 1;
          return [left + right + 1, up + down + 1];
        })(),
      };
    });
    assert(box.hasLabel === false, `refresh button must be icon-only at ${width}px`);
    assert(box.height <= idle.height + 1 && box.width <= idle.width + 1,
      `refresh button grew to ${box.width}x${box.height} at ${width}px (idle ${idle.width}x${idle.height})`);
    assert.deepEqual(box.nav, ["Dashboard", "Briefs", "FAQ", "GitHub"],
      `the site menu's destinations differ at ${width}px`);
    assert(box.height >= 44 && box.width >= 44 && box.trigger.height >= 44);
    assert(box.triggerReach[0] >= 44 && box.triggerReach[1] >= 44,
      `the site menu trigger touch target reaches ${box.triggerReach.join("x")} at ${width}px `
      + `(painted height ${box.trigger.height}px)`);
    assert(box.reach[0] >= 44 && box.reach[1] >= 44,
      `refresh touch target reaches ${box.reach.join("x")} at ${width}px `
      + `(painted box ${box.width}x${box.height})`);
    assert.equal(box.pageName, "Dashboard",
      `the trigger names "${box.pageName}" at ${width}px — it has to answer "where am I"`);
    assert(box.stripOverflow <= 1, `view tabs overflow by ${box.stripOverflow}px at ${width}px`);
    assert(!box.overlapsBrand, `brand overlaps the site menu at ${width}px`);
    assert(idle.x + idle.width <= box.trigger.left + 1 && box.trigger.right <= width + 1,
      `refresh and site menu overlap or run past the viewport at ${width}px`);
    assert(mayTruncate || !box.clipped, `brand wordmark is truncated at ${width}px`);
    assert(box.overflow <= 1, `page overflows by ${box.overflow}px at ${width}px`);
    await context.close();
  }

  // The button is icon-only at every width now — no label to drop on phones,
  // no text to wrap on desktops. The geometry contract is the same everywhere:
  // the click never changes the footprint, and the two outcomes stay apart by
  // shape (✓ only for a new generation), not by colour alone.
  const desktop = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await stubLiveOrigin(desktop);
  await desktop.goto(base, { waitUntil: "networkidle" });
  await waitForData(desktop);
  await desktop.locator("#tab-hero").focus();
  for (const [key, id] of [["End", "tab-reflect"], ["Home", "tab-hero"], ["ArrowRight", "tab-drill"]]) {
    await desktop.keyboard.press(key);
    assert.deepEqual(await desktop.evaluate(() => [
      document.activeElement.id,
      ...Array.from(document.querySelectorAll(".tab-btn"), b => b.tabIndex === 0 ? b.id : null).filter(Boolean),
      document.querySelector('.tab-btn[aria-selected="true"]').id,
    ]), [id, id, id]);
  }
  assert(await desktop.locator("#status-banner").evaluate(node =>
    node.checkVisibility() && !node.closest("[hidden], [inert], [aria-hidden=true]")));
  assert(await desktop.locator("#refresh-btn .lbl").count() === 0,
    "refresh button must be icon-only on desktop too");
  await desktop.close();

  // Shape separates the outcomes: ok-flash keeps the ↻ (coloured green),
  // fresh-flash morphs it to ✓ (accent). Colour is never the sole carrier.
  const feedback = await browser.newPage({ viewport: { width: 390, height: 800 } });
  await stubLiveOrigin(feedback);
  await feedback.goto(base, { waitUntil: "networkidle" });
  await waitForData(feedback);
  const marks = await feedback.evaluate(() => {
    const btn = document.getElementById("refresh-btn");
    const ic = btn.querySelector(".ic");
    const visibleMark = state => {
      btn.classList.remove("ok-flash", "fresh-flash");
      if (state) btn.classList.add(state);
      // A zeroed font size means the element's own text is gone and whatever
      // ::after draws is what the user actually sees.
      return getComputedStyle(ic).fontSize === "0px"
        ? getComputedStyle(ic, "::after").content
        : ic.textContent;
    };
    return { idle: visibleMark(null), ok: visibleMark("ok-flash"), fresh: visibleMark("fresh-flash") };
  });
  assert(marks.ok !== marks.fresh,
    `both refresh outcomes draw the same mark (${marks.ok})`);
  assert(marks.fresh !== marks.idle,
    "a new generation left the refresh icon unchanged");
  await feedback.close();

  // The old label wrap failure mode is structurally gone (no text), so the
  // geometry stress it guarded becomes: a click at any width must not grow
  // the button.
  const stress = await browser.newPage({ viewport: { width: 600, height: 900 } });
  await stubLiveOrigin(stress);
  await stress.goto(base, { waitUntil: "networkidle" });
  await waitForData(stress);
  const grew = await stress.evaluate(() => {
    const btn = document.getElementById("refresh-btn");
    const before = btn.getBoundingClientRect().height;
    btn.click();
    return btn.getBoundingClientRect().height - before;
  });
  assert(grew <= 1, `refresh button changed its footprint by ${grew}px after a click`);
  await stress.close();
}

// Reuse the exact same data generation for both stylesheets.
async function testDashboardGuides(browser, base) {
  let dir = process.env.GUIDE_ARTIFACTS;
  if (dir) {
    const baselineHtml = path.join(ROOT, "baseline.html");
    // A revert of the workspace redesign runs on top of that redesign: the
    // parent document has a different data contract, so the before/after
    // overlay cannot render it and must not take this layout check down with
    // it. Keep the after-only checks; the comparison returns as soon as the
    // parent is the tabbed layout again.
    if (fs.existsSync(baselineHtml) &&
        fs.readFileSync(baselineHtml, "utf8").includes('class="section-layout"')) {
      dir = "";
    } else {
      fs.mkdirSync(dir, { recursive: true });
    }
  }
  for (const width of [1920, 1600, 1440, 1280, 1180, 820, 768, 390]) {
    // Tablet holdings expand to a single column taller than 1200px.
    const height = width === 390 ? 2400 : width < 1024 ? 1600 : 1200;
    let beforeSamples;
    for (const phase of dir ? ["before", "after"] : ["after"]) {
      const page = await browser.newPage({ viewport: { width, height },
        deviceScaleFactor: width === 390 ? 2 : 1, reducedMotion: "reduce" });
      await stubLiveOrigin(page);
      // The local server serves source files. Pages consumes the YAML front matter.
      await page.route(base, route => route.fulfill({ contentType: "text/html",
        body: fs.readFileSync(path.join(ROOT, phase === "before" ? "baseline.html" : "site/index.html"), "utf8").replace(/^---\nlayout: null\n---\n/, "") }));
      if (phase === "before") {
        for (const file of ["hero", "render", "ui", "charts"]) {
          const asset = "site/assets/js/dashboard." + file + ".js";
          const body = require("node:child_process").execFileSync("git", ["show", "HEAD^1:" + asset], { cwd: ROOT });
          await page.route("**/assets/js/dashboard." + file + ".js", route =>
            route.fulfill({ body, contentType: "text/javascript" }));
        }
        await page.route("**/assets/css/dashboard.css", route =>
          route.fulfill({ path: "baseline.css", contentType: "text/css" }));
      }
      await page.goto(base, { waitUntil: "networkidle" });
      await waitForData(page);
      if (phase === "after") await page.locator("#data-health").evaluate(el => { el.closest("details").open = true; });
      const metrics = await page.evaluate(async () => {
        await document.fonts.ready;
        const edges = selector => {
          const el = document.querySelector(selector);
          const r = el.getBoundingClientRect(), s = getComputedStyle(el);
          return [r.left + parseFloat(s.paddingLeft) + parseFloat(s.borderLeftWidth),
            r.right - parseFloat(s.paddingRight) - parseFloat(s.borderRightWidth)];
        };
        const spread = values => Math.max(...values) - Math.min(...values);
        const guides = selectors => {
          const boxes = selectors.map(edges);
          return { selectors, boxes, range: [0, 1].map(i => spread(boxes.map(pair => pair[i]))) };
        };
        const frame = guides([".topbar-row", ".tabs", ".overview-command"]);
        const content = guides([".hero-deck-lead", ".hero-rail", ".latest-brief-head",
          "#data-health > .overview-card-kicker", "#dh-title"]);
        const strip = [edges(".overview-strip-cell:first-child")[0], edges(".overview-strip-cell:last-child")[1]];
        content.boxes.push(strip);
        content.selectors.push("overview strip outer cells");
        content.range = [0, 1].map(i => spread(content.boxes.map(pair => pair[i])));
        return { frame, content, overflow: document.documentElement.scrollWidth - innerWidth };
      });
      if (dir) {
        const file = path.join(dir, phase + "-" + width + "x" + height);
        fs.writeFileSync(file + ".json", JSON.stringify(metrics, null, 2));
        await page.screenshot({ path: file + ".png", animations: "disabled" });
      }
      if (dir && [390, 1440].includes(width)) {
        for (const colorScheme of ["dark", "light"]) {
          await page.emulateMedia({ colorScheme });
          const file = path.join(dir, phase + "-glass-" + colorScheme + "-" + width);
          await page.screenshot({ path: file + ".png", animations: "disabled" });
          const controls = await page.evaluate(() => {
            const active = document.querySelector(".tab-btn.active");
            const style = getComputedStyle(active);
            const beam = document.querySelector(".tab-lens");
            const br = beam?.getBoundingClientRect(), ar = active.getBoundingClientRect();
            return {
              buttons: [...document.querySelectorAll(".overview-jump, .seg-btn, #book-view-trigger, #book-view-panel .site-menu-item, #book-table .sort-btn, .site-menu-btn")]
                .filter(el => el.offsetWidth).map(el => {
                  const css = getComputedStyle(el);
                  return [el.id || el.textContent.trim(), el.offsetWidth, el.offsetHeight,
                    css.paddingLeft, css.borderTopWidth, el.scrollWidth - el.clientWidth];
                }),
              blur: getComputedStyle(document.querySelector(".topbar")).backdropFilter,
              flatSurfaces: [".tabs", ".overview-strip",
                ".deck-dots", ".seg, .mkt-seg"].map(selector => {
                const surface = getComputedStyle(document.querySelector(selector));
                return [selector, surface.boxShadow, surface.borderBottomColor, surface.backgroundColor];
              }),
              menuBtn: (() => {
                const s = getComputedStyle(document.querySelector(".site-menu-btn"));
                return {
                  bg: s.backgroundColor,
                  border: s.borderTopColor,
                  radius: s.borderRadius,
                  shadow: s.boxShadow,
                };
              })(),
              elevated: [...document.querySelectorAll(
                ".overview-command > .hero-deck, .overview-command .deck-card, .overview-command > .latest-brief-card, .overview-command .overview-strip-cell"
              )].filter(el => el.offsetWidth > 0).map(el => {
                const s = getComputedStyle(el);
                return {
                  cls: el.className,
                  shadow: s.boxShadow,
                  borderTop: s.borderTopWidth,
                  blur: s.backdropFilter,
                  bg: s.backgroundColor,
                };
              }),
              heroPnlSize: parseFloat(getComputedStyle(document.getElementById("hero-pnl")).fontSize),
              sheen: style.backgroundImage,
              shadow: style.boxShadow,
              lens: style.backgroundColor,
              ink: style.color,
              beam: beam ? {
                display: getComputedStyle(beam).display,
                width: +br.width.toFixed(2),
                centerDelta: +Math.abs((br.left + br.width / 2) - (ar.left + ar.width / 2)).toFixed(2),
              } : null,
              overflow: document.documentElement.scrollWidth - innerWidth,
              clipped: [...document.querySelectorAll(".tab-btn, .site-menu-btn, .seg-btn, .fold-inline > summary")]
                .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1)
                .map(el => el.className),
            };
          });
          fs.writeFileSync(file + ".json", JSON.stringify(controls, null, 2));
          if (phase === "after") {
            const planBox = controls.buttons.find(([name]) => name === "查看计划");
            assert(controls.buttons.filter(([name]) => name === "查看计划").every(box => box[1] <= 80));
            assert(planBox && planBox[5] <= 1 && planBox[2] <= (width === 390 ? 44 : 28),
              JSON.stringify(controls.buttons));
            assert.match(controls.blur, /blur\(/);
            for (const [selector, shadow, edge, fill] of controls.flatSurfaces) {
              assert.equal(shadow, "none", selector);
              assert.equal(edge, "rgba(0, 0, 0, 0)", selector);
              assert.equal(fill, "rgba(0, 0, 0, 0)", selector);
            }
            assert.equal(controls.menuBtn.bg, "rgba(0, 0, 0, 0)", "closed menu blends into the header");
            assert.equal(controls.menuBtn.border, "rgba(0, 0, 0, 0)");
            assert.equal(controls.menuBtn.shadow, "none");
            if (width === 1440) {
              const plan = page.locator(".overview-jump.btn--primary");
              await plan.hover();
              const ink = await plan.evaluate(async el => {
                await Promise.all(el.getAnimations().map(a => a.finished));
                return getComputedStyle(el).color;
              });
              assert.equal(ink, colorScheme === "light" ? "rgb(10, 66, 131)" : "rgb(210, 235, 255)",
                "generic hover must not override plan ink");
              await page.mouse.move(0, 0);
            }
            assert.equal(controls.menuBtn.radius, "10px", "menu trigger uses the action radius");
            if (width >= 1024) {
              // Overview paper trial: transparent reading surface with zero box-shadows or blur.
              const lifted = controls.elevated.filter(x => x.shadow !== "none");
              assert.equal(lifted.length, 0,
                `Overview paper trial expects zero shadowed blocks, got ${lifted.length}: ${JSON.stringify(controls.elevated)}`);
              for (const item of controls.elevated) {
                assert.equal(item.bg, "rgba(0, 0, 0, 0)", `Overview block must sit on transparent paper: ${item.cls}`);
                assert.equal(item.blur, "none", `content block must not use backdrop blur: ${item.cls}`);
              }
              assert(controls.heroPnlSize >= 38,
                `hero-pnl font size ${controls.heroPnlSize}px < 38px at ${width}px`);
            }
            assert.equal(controls.sheen, "none");
            assert.equal(controls.shadow, "none");
            assert.equal(controls.lens, "rgba(0, 0, 0, 0)");
            assert(controls.beam && controls.beam.display !== "none" && controls.beam.width >= 12,
              "the sliding tab lens is missing: " + JSON.stringify(controls.beam));
            assert(controls.beam.centerDelta <= 1.5,
              `the tab lens is ${controls.beam.centerDelta}px off the active tab`);
            assert.equal(controls.overflow, 0);
            assert.deepEqual(controls.clipped, []);
          }
        }
      }
      // Keep only hashes in the artifact. A reviewer can compare rendered
      // text and controls without conflating intentional copy changes with
      // layout failures on future PRs.
      const views = {};
      const rendered = {};
      for (const tab of ["hero", ...TABS]) {
        if (tab !== "hero") {
          await clickTab(page, tab);
          await waitForTab(page, tab);
        }
        const panel = page.locator("#panel-" + tab);
        if (phase === "after" && tab !== "hero") {
          assert.equal(await panel.locator(".view-index, [data-section]").count(), 0);
          const reachable = await panel.evaluate(root => {
            const cards = [...root.querySelectorAll(":scope > :is(.section-group, .book-group)")].filter(el => el.offsetWidth);
            const last = cards.at(-1);
            if (!last) return false;
            last.scrollIntoView({ block: "end", behavior: "instant" });
            const box = last.getBoundingClientRect();
            return box.top < innerHeight && box.bottom > 0;
          });
          assert(reachable, tab + " final card reachable by scrolling");
        }
        if (dir && tab !== "hero" && [390, 1440].includes(width)) {
          await panel.evaluate(root => {
            window.scrollTo(0, 0);
            root.scrollTop = 0;
          });
          for (const colorScheme of ["dark", "light"]) {
            await page.emulateMedia({ colorScheme });
            const capture = name => page.screenshot({
              path: path.join(dir, `${phase}-${name}-${colorScheme}-${width}.png`),
              animations: "disabled", scale: "css",
            });
            await capture(tab === "drill" ? "holdings" : tab);
            if (tab !== "drill") continue;
            const snapshot = () => page.evaluate(() => {
              const r = selector => {
                const b = document.querySelector(selector).getBoundingClientRect();
                return { x: +b.x.toFixed(2), y: +b.y.toFixed(2),
                         w: +b.width.toFixed(2), h: +b.height.toFixed(2) };
              };
              return {
                topbar: r(".topbar"), tabs: r(".tabs"),
                main: r("#main"), panel: r(".panel.active"),
              };
            });
            const closed = await snapshot();
            await page.locator("#site-menu .site-menu-btn").click();
            await page.locator("#site-menu-panel").waitFor({ state: "visible" });
            await capture("menu");
            const geometry = await page.evaluate(() => {
              const rect = selector => document.querySelector(selector).getBoundingClientRect();
              const round = el => ({ x: +el.x.toFixed(2), y: +el.y.toFixed(2),
                                     w: +el.width.toFixed(2), h: +el.height.toFixed(2) });
              const menu = rect("#site-menu-panel");
              const trigger = rect("#site-menu .site-menu-btn");
              const tabs = rect(".tabs");
              return {
                triggerGap: menu.top - trigger.bottom,
                triggerBottom: trigger.bottom,
                menuTop: menu.top,
                aligned: Math.abs(menu.right - trigger.right) < 1,
                inViewport: menu.left >= 0 && menu.right <= innerWidth + 1
                  && menu.top >= 0 && menu.bottom <= innerHeight + 1,
                menuBottom: menu.bottom,
                tabsBottom: tabs.bottom,
                items: [...document.querySelectorAll("#site-menu .site-menu-item")].map(el => {
                  const { top, bottom, left, height } = el.getBoundingClientRect();
                  return { top, bottom, left, height };
                }),
                open: {
                  topbar: round(rect(".topbar")), tabs: round(rect(".tabs")),
                  main: round(rect("#main")), panel: round(rect(".panel.active")),
                },
                clipped: [...document.querySelectorAll("#site-menu-panel, #site-menu .site-menu-item, #book-table th")]
                  .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1)
                  .map(el => el.textContent.trim()),
                overflow: document.documentElement.scrollWidth - innerWidth,
              };
            });
            fs.writeFileSync(path.join(dir, `${phase}-menu-${colorScheme}-${width}.json`),
              JSON.stringify({ ...geometry, closed }, null, 2));
            await page.keyboard.press("Escape");
            await page.locator("#site-menu-panel").waitFor({ state: "hidden" });
            const afterClose = await snapshot();
            afterClose.activeOnTrigger = await page.evaluate(() =>
              document.activeElement?.matches?.("#site-menu .site-menu-btn"));
            if (phase === "after") {
              assert(geometry.triggerGap >= 4 && geometry.triggerGap <= 12 && geometry.aligned,
                JSON.stringify(geometry));
              if (width < 1280) {
                assert(geometry.menuTop < geometry.tabsBottom &&
                  geometry.menuTop >= geometry.triggerBottom + 4,
                `narrow menu must cover the tab strip from below its trigger: ${JSON.stringify(geometry)}`);
              }
              assert.equal(geometry.items.length, 4);
              for (const [i, item] of geometry.items.entries()) {
                assert.equal(item.left, geometry.items[0].left);
                assert(item.height >= 44, `menu item ${i} is ${item.height}px tall`);
                if (i) assert(item.top >= geometry.items[i - 1].bottom, JSON.stringify(geometry));
              }
              assert(geometry.inViewport, JSON.stringify(geometry));
              assert(geometry.menuBottom > geometry.tabsBottom);
              for (const key of ["topbar", "tabs", "main", "panel"]) {
                assert.deepEqual(geometry.open[key], closed[key],
                  `${key} moved when the menu opened: `
                  + JSON.stringify({ closed: closed[key], open: geometry.open[key] }));
              }
              assert.deepEqual(geometry.clipped, []);
              assert.equal(geometry.overflow, 0);
              assert.deepEqual(afterClose, { ...closed, activeOnTrigger: true });
            }
            if (phase === "after" && width === 390) {
              await page.locator("#site-menu .site-menu-btn").click();
              await page.locator("#site-menu-panel").waitFor({ state: "visible" });
              await page.mouse.click(12, height - 12);
              await page.locator("#site-menu-panel").waitFor({ state: "hidden" });
              assert.equal(await page.locator("#site-menu-panel").isHidden(), true,
                "clicking outside did not close the menu");
            }
          }
        }
        if (tab === "risk" && dir && [390, 1440].includes(width)) {
          const fold = panel.locator(".reading-fold:has(#ext-grid) > summary");
          if (await fold.count()) await fold.click();
          const block = panel.locator("#ext-grid");
          for (const colorScheme of ["dark", "light"]) {
            await page.emulateMedia({ colorScheme });
            await block.screenshot({ path: path.join(dir, `${phase}-profit-${colorScheme}-${width}.png`),
              animations: "disabled" });
          }
        }
        if (tab === "reflect" && phase === "after" && [390, 1440].includes(width)) {
          if (await panel.locator("#daily-detail > summary").count()) await panel.locator("#daily-detail > summary").click();
          const card = panel.locator("#daily-performance");
          await page.waitForFunction(() =>
            window.echarts?.getInstanceByDom(document.getElementById("chart-daily-pnl")));
          await card.locator('[data-period="weekly"]').click();
          const week = card.locator("#weekly-summary");
          await week.waitFor({ state: "visible" });
          assert.match(await week.innerText(), /盈利日/);
          assert.match(await card.locator("h3").innerText(), /每周/);
          const clipped = await card.evaluate(root => [root, ...root.querySelectorAll(
            "h3, button, #weekly-summary, #weekly-summary div, strong, #daily-pnl-window"
          )].filter(el => el.scrollWidth > el.clientWidth + 1 && el.clientWidth)
            .map(el => el.outerHTML.slice(0, 120)));
          assert.deepEqual(clipped, [], `weekly content clipped at ${width}px`);
          if (dir) await card.screenshot({
            path: path.join(dir, "after-weekly-" + width + ".png"), animations: "disabled" });
          await panel.locator('button[data-mkt="hk"]').click();
          assert.match(await card.locator("h3").innerText(), /每周.*HKD/);
          assert.equal(await card.locator('[data-period="weekly"]').getAttribute("aria-pressed"), "true");
          await panel.locator('button[data-mkt="combined"]').click();
          await card.locator('[data-period="daily"]').click();
          assert.equal(await week.isVisible(), false);
          assert.match(await card.locator("h3").innerText(), /每日.*USD-eq/);
        }
        if (tab === "hero" && phase === "after") {
          await panel.locator(".reading-fold:has(#portfolio-legs) > summary").click();
          assert.match(await panel.locator("#portfolio-legs").innerText(), /总成本/);
          assert.equal(await panel.locator("#hero-spark svg").count() > 0, true);
          if (dir) await panel.locator("#portfolio-review").screenshot({
            path: path.join(dir, phase + "-history-" + width + ".png"), animations: "disabled" });
        }
        if (tab === "drill") {
          if (phase === "after") {
            const scan = () => panel.evaluate(root => [...root.querySelectorAll("#book-card *, #today-action-card *")]
              .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth && el.textContent.trim()
                && !(el.matches(".book-name") && el.title === el.textContent.trim()
                  && getComputedStyle(el).textOverflow === "ellipsis")
                && !el.matches(".table-wrap") && !el.closest('.book-detail[data-open="0"]'))
              .map(el => [el.id || el.className, el.scrollWidth - el.clientWidth]));
            const clipping = { book: await scan() };
            if (dir) fs.writeFileSync(path.join(dir, "after-clipping-" + width + ".json"),
              JSON.stringify(clipping, null, 2));
            assert.deepEqual(Object.values(clipping).flat(), []);
          }
          for (const sign of ["gain", "loss"]) {
            const ticker = await page.evaluate(sign => Object.values(DATA.holdings).flat()
              .find(h => h.shares > 0 && h.is_active !== false &&
                (sign === "gain" ? h.pnl_abs > 0 : h.pnl_abs < 0))?.ticker, sign);
            if (!ticker) continue;
            const row = panel.locator(`.book-row[data-ticker="${ticker}"]`);
            // A full-width table row can move the horizontal pager when
            // Playwright focuses it. Keep keyboard coverage without scrolling it.
            const pressRow = async key => {
              if (width >= 1024) return row.press(key);
              await row.evaluate(el => el.focus({ preventScroll: true }));
              await page.keyboard.press(key);
            };
            await pressRow("Enter");
            const hasDrawer = await page.locator("#cw-drawer").count() > 0;
            const drawer = page.locator("#cw-drawer");
            const detail = hasDrawer
              ? page.locator("#cw-drawer-body")
              : row.locator("xpath=following-sibling::tr[1]");
            if (hasDrawer) {
              await drawer.waitFor({ state: "visible" });
              await detail.locator(".bd-grid").waitFor({ state: "visible" });
            } else {
              await detail.locator(".bd-inner").waitFor({ state: "visible" });
            }
            await page.evaluate(() => document.fonts.ready);
            if (phase === "after") {
              const content = await detail.innerText();
              for (const key of ["成本价", "当日盈亏", "个股风控规则", "占总持仓市值"]) assert(content.includes(key));
              assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
            }
            const geometry = await detail.evaluate((root, inDrawer) => {
              const grid = root.querySelector(".bd-grid");
              const lines = [...grid.querySelectorAll(".bd-kv")];
              const baseline = span => {
                const probe = document.createElement("i");
                probe.style.display = "inline-block";
                span.prepend(probe);
                const y = probe.getBoundingClientRect().top;
                probe.remove();
                return y;
              };
              const errors = lines.filter(line => line.firstElementChild.textContent && line.lastElementChild.textContent)
                .map(line => Math.abs(baseline(line.firstElementChild) - baseline(line.lastElementChild)));
              const clipped = [...grid.querySelectorAll("*")].filter(el => el.clientWidth &&
                el.scrollWidth > el.clientWidth && el.textContent.trim()).map(el => el.className);
              const bounds = grid.getBoundingClientRect();
              let innerLeft, innerRight;
              if (inDrawer) {
                const host = root.getBoundingClientRect();
                const style = getComputedStyle(root);
                innerLeft = host.left + parseFloat(style.paddingLeft || 0);
                innerRight = host.left + root.clientWidth - parseFloat(style.paddingRight || 0);
              } else {
                const tools = document.querySelector("#book-card .table-wrap").getBoundingClientRect();
                innerLeft = tools.left;
                innerRight = tools.right;
              }
              return { baseline: Math.max(0, ...errors), pairs: errors.length, clipped,
                edges: [Math.abs(bounds.left - innerLeft), Math.abs(bounds.right - innerRight)],
                scrollWidth: document.documentElement.scrollWidth, innerWidth };
            }, hasDrawer);
            if (dir) fs.writeFileSync(path.join(dir, phase + "-" + sign + "-" + width + ".json"),
              JSON.stringify(geometry, null, 2));
            if (phase === "after") {
              assert(geometry.pairs && geometry.baseline <= 1 && geometry.edges.every(n => n <= 2),
                JSON.stringify(geometry));
              assert.deepEqual(geometry.clipped, []);
            }
            if (dir) {
              const options = { path: path.join(dir, phase + "-" + sign + "-" + width + ".png"),
                animations: "disabled" };
              if (hasDrawer) {
                await drawer.screenshot(options);
              } else {
                const inner = detail.locator(".bd-inner");
                if (width < 1024) {
                  await inner.evaluate(el => {
                    const panel = el.closest(".panel");
                    panel.scrollTop += el.getBoundingClientRect().top - panel.getBoundingClientRect().top;
                  });
                  const clip = await inner.boundingBox();
                  assert(clip && clip.width > 0 && clip.height > 0 && clip.x >= -1 &&
                    clip.x + clip.width <= width + 1 && clip.y >= -1 && clip.y + clip.height <= height + 1,
                    JSON.stringify({ phase, sign, width, clip }));
                  await page.screenshot({ ...options, clip });
                } else await inner.screenshot(options);
              }
            }
            if (hasDrawer) {
              await page.keyboard.press("Escape");
              await page.waitForFunction(() => !document.getElementById("cw-drawer")?.classList.contains("is-open"));
            } else {
              await pressRow("Space");
            }
          }
          if (await page.evaluate(() => currentTab() !== "drill")) {
            await clickTab(page, tab);
            await waitForTab(page, tab);
          }
          assert.equal(await page.evaluate(() => currentTab()), "drill");
        }
        if (dir) {
          const targets = await panel.evaluate(root => [...root.querySelectorAll("[id]")]
            .filter(el => !el.closest("svg"))
            .map(el => [el.id, [
              el.textContent.replace(/\s+/g, " ").trim(),
              el.getAttribute("href"), el.getAttribute("aria-controls"),
              el.querySelectorAll("button, a, summary, input, select").length,
            ]]));
          rendered[tab] = Object.fromEntries(targets.map(([id, value]) => [id,
            require("node:crypto").createHash("sha256").update(JSON.stringify(value)).digest("hex")]));
        }
        if (tab === "drill" && phase === "after") {
          const indexed = await page.evaluate(() => {
            const original = DATA.anomalies;
            const ticker = document.querySelector(".book-row").dataset.ticker;
            try {
              DATA.anomalies = [ticker, ticker, "off-book"].map((ticker, i) =>
                ({ ticker, detail: "event " + i, type: "source", severity: "high" }));
              refreshTab("drill");
              document.querySelector("#anomaly-list .event-link").click();
              const drawerBody = document.getElementById("cw-drawer-body");
              const result = [drawerBody ? drawerBody.querySelectorAll(".anomaly").length : 0,
                document.querySelector("#anomaly-list .anomaly").textContent.includes("event 2")];
              window.ClawockDrawer?.close(false);
              return result;
            } finally {
              window.ClawockDrawer?.close(false);
              DATA.anomalies = original;
              refreshTab("drill");
            }
          });
          assert.deepEqual(indexed, [2, true]);
          const evidence = await page.evaluate(() => {
            const original = DATA.risk_guardrail;
            const ticker = document.querySelector(".book-row").dataset.ticker;
            try {
              DATA.risk_guardrail = { computed: true, breaches: [
                { ticker, detail: "first limit" }, { ticker, detail: "second limit" },
              ], hard_stop_watch: [{ ticker, detail: "stop watch" }] };
              refreshTab("drill");
              const row = document.querySelector(".book-row[data-ticker=\"" + ticker + "\"]");
              if (row) row.click();
              const drawerBody = document.getElementById("cw-drawer-body");
              return drawerBody ? drawerBody.textContent : "";
            } finally {
              window.ClawockDrawer?.close(false);
              DATA.risk_guardrail = original;
              refreshTab("drill");
            }
          });
          assert(evidence.length > 0);
          for (const label of ["first limit", "second limit", "stop watch"]) assert(evidence.includes(label));
        }
        if (tab === "hero") continue;
        await panel.evaluate(root => {
          root.scrollTop = 0;
          window.scrollTo({ top: 0, behavior: "instant" });
        });
        if (phase === "after" && tab === "market" && width >= 1024) {
          const gaps = await panel.locator("#macro-row .sig-row").evaluateAll(rows =>
            rows.map(row => {
              const l = (row.querySelector(".sig-lbl") || row.querySelector(".lbl"))?.getBoundingClientRect();
              const v = (row.querySelector(".sig-val") || row.querySelector(".val"))?.getBoundingClientRect();
              return l && v ? Math.round(v.left - l.right) : 0;
            }));
          assert(gaps.length > 0 && gaps.every(g => g <= 320),
            `Signals label-to-value gap exceeds 320px at ${width}px: ${JSON.stringify(gaps)}`);
        }
        if (phase === "after" && tab === "risk") {
          const fills = await panel.locator("#riskm .risk-grid, #riskm .risk-cell")
            .evaluateAll(nodes => nodes.map(node => getComputedStyle(node).backgroundColor));
          assert(fills.length > 1 && fills.every(fill => fill === "rgba(0, 0, 0, 0)"),
            "both the risk grid and its cells must share the canvas");
        }
        views[tab] = await panel.evaluate(root => {
          const boxes = [...root.querySelectorAll(":scope > :is(.section-group, .book-group)")]
            .map(el => el.getBoundingClientRect()).filter(r => r.width);
          const spread = key => Math.max(...boxes.map(r => r[key])) - Math.min(...boxes.map(r => r[key]));
          const sections = [...root.querySelectorAll(".reading-section")].filter(el => el.offsetWidth);
          const offsets = sections.map(el => {
            const parent = el.parentElement, s = getComputedStyle(parent);
            const outer = parent.getBoundingClientRect();
            // Compare a split row at its two outside edges. Individual
            // columns share an internal gutter, not the page edges.
            const row = getComputedStyle(parent).display === "grid"
              ? sections.filter(child => child.parentElement === parent) : [el];
            const rects = row.map(child => child.getBoundingClientRect());
            const box = { left: Math.min(...rects.map(r => r.left)),
              right: Math.max(...rects.map(r => r.right)) };
            return Math.max(Math.abs(box.left - outer.left - parent.clientLeft - parseFloat(s.paddingLeft)),
              Math.abs(outer.right - box.right - parseFloat(s.borderRightWidth) - parseFloat(s.paddingRight)));
          });
          return {
            cards: boxes.length, range: [spread("left"), spread("right")],
            insetError: Math.max(0, ...offsets),
            overflow: Math.max(root.scrollWidth - root.clientWidth, document.documentElement.scrollWidth - innerWidth),
            sections: sections.map(el => el.id),
          };
        });
        if (dir) {
          await page.screenshot({ path: path.join(dir, phase + "-" + tab + "-" + width + ".png"),
            animations: "disabled" });
        }
      }
      if (dir) {
        fs.writeFileSync(path.join(dir, phase + "-views-" + width + ".json"), JSON.stringify(views, null, 2));
        fs.writeFileSync(path.join(dir, phase + "-targets-" + width + ".json"), JSON.stringify(rendered, null, 2));
      }
      if (dir) {
        const samples = await page.evaluate(() => Object.fromEntries(
          ["hero-pnl", "fx-rate-usd", "book-count", "risk-beta-us", "risk-beta-hk",
            "risk-vol", "risk-sharpe", "risk-margin", "plan-total", "brier-val"]
            .map(id => [id, document.getElementById(id).textContent.trim()])));
        fs.writeFileSync(path.join(dir, phase + "-samples-" + width + ".json"), JSON.stringify(samples, null, 2));
        // The Holdings count became an independent badge (10 instead of (10));
        // compare the same published number, not the retired parentheses.
        const comparable = Object.fromEntries(Object.entries(samples).map(([id, text]) =>
          [id, id === "book-count" ? text.replace(/[()]/g, "") : text]));
        if (phase === "before") beforeSamples = comparable;
        else assert.deepEqual(comparable, beforeSamples, "same published numbers and formatting");
      }
      if (dir && width === 390) {
        await page.setViewportSize({ width, height: 844 });
        const gaps = {};
        for (const tab of ["hero", ...TABS]) {
          await clickTab(page, tab);
          await waitForTab(page, tab);
          const root = page.locator("#panel-" + tab);
          gaps[tab] = await root.evaluate(el => {
            el.scrollTo({ top: el.scrollHeight, behavior: "instant" });
            const last = [...el.children].filter(child => child.offsetHeight).at(-1);
            return innerHeight - last.getBoundingClientRect().bottom;
          });
          if (tab === "reflect") await page.screenshot({
            path: path.join(dir, phase + "-bottom-390.png"), scale: "css", animations: "disabled",
          });
        }
        fs.writeFileSync(path.join(dir, phase + "-bottom-390.json"), JSON.stringify(gaps));
        if (phase === "after") assert(Object.values(gaps).every(n => n >= 56), JSON.stringify(gaps));
      }
      if (phase === "after") for (const [tab, view] of Object.entries(views)) {
        assert(view.cards && view.range.every(x => x <= 1) && view.insetError <= 1 && view.overflow <= 0,
          JSON.stringify({ width, tab, view }));
        assert(view.sections.every(Boolean), tab + " visible sections remain identifiable");
      }
      await page.close();
      if (phase === "after") {
        assert(metrics.overflow <= 1, JSON.stringify({ width, metrics }));
        for (const group of [metrics.frame, metrics.content]) {
          assert(group.range.every(x => x <= 1), JSON.stringify({ width, group }));
        }
      }
    }
  }
}

// The header is full-bleed by design — background, shadow and rule cross the
// whole viewport — but everything it holds belongs to the same column as the
// cards. `main` stops at 1600px; the header's padding did not, so past that
// width the wordmark and whatever sat at the right kept walking outward while
// the content stood still (172px of drift at 1920, 492px at 2560).
//
// The left anchor is the wordmark; the right edge is Refresh, with the site
// menu just inside it. The view tabs occupy the center of that column.
async function testDashboardShellAndFilters(browser, base) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 },
    reducedMotion: "reduce" });
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  for (const tab of ["hero", "drill", "risk", "market", "plan", "reflect"]) {
    await page.evaluate(t => document.querySelector(`.tab-btn[data-tab="${t}"]`).click(), tab);
    await page.waitForTimeout(tab === "reflect" ? 700 : 300);
    const state = await page.evaluate(t => {
      const panel = document.getElementById("panel-" + t);
      const h2 = panel.querySelector(":scope > h2");
      const meta = panel.querySelector(":scope > .page-meta");
      const desk = document.querySelector(".desk-rail");
      return {
        titleHeight: h2 ? h2.getBoundingClientRect().height : 0,
        metaVisible: !!meta && getComputedStyle(meta).display !== "none",
        deskVisible: !!desk && getComputedStyle(desk).display !== "none",
        viewVisible: !!document.querySelector("#book-view-seg")?.offsetWidth,
        active: document.querySelector(".tab-btn.active")?.dataset.tab,
        hash: location.hash,
      };
    }, tab);
    assert(state.titleHeight <= 2, `${tab}: the page title is still visible`);
    assert.equal(state.metaVisible, false, `${tab}: the page meta is still visible`);
    assert.equal(state.deskVisible, false, `${tab}: the desk pulse is still visible`);
    assert.equal(state.viewVisible, tab === "drill", `${tab}: view menu visibility`);
    assert.equal(state.active, tab, `${tab}: the active tab did not follow the click`);
    assert.equal(state.hash, tab === "hero" ? "" : "#" + tab, `${tab}: URL did not follow the tab`);
  }
  await page.click("#tab-risk");
  await page.waitForTimeout(300);
  assert.equal(await page.locator("#book-compare").count(), 0, "the cross-tab card dock is gone");
  await page.goBack();
  await page.waitForTimeout(500);
  assert.equal(await page.locator(".tab-btn.active").getAttribute("data-tab"), "reflect",
    "Back did not return to the previous tab");
  await page.click("#tab-drill");
  await page.waitForTimeout(500);
  const visibleRows = await page.evaluate(() =>
    [...document.querySelectorAll(".book-row")].filter(row => !row.hidden).length);
  assert.equal(visibleRows, 10, "the table should show the full book without a filter");
  await page.close();
}

async function testHeaderSharesTheContentColumn(browser, base) {
  for (const width of [1280, 1920, 2560]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    await stubLiveOrigin(page);
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    const m = await page.evaluate(() => {
      const box = el => el.getBoundingClientRect();
      const main = document.querySelector("main");
      const style = getComputedStyle(main);
      return {
        columnLeft: box(main).left + parseFloat(style.paddingLeft),
        columnRight: box(main).right - parseFloat(style.paddingRight),
        brandLeft: box(document.querySelector(".brand-mark")).left,
        brandBottom: box(document.querySelector(".topbar-row")).bottom,
        tabsLeft: box(document.querySelector(".tab-btn")).left,
        tabsTop: box(document.querySelector(".tab-btn")).top,
        tabsRight: box([...document.querySelectorAll(".tab-btn")].at(-1)).right,
        brandRight: box(document.querySelector(".brand")).right,
        menuLeft: box(document.querySelector("#site-menu .site-menu-btn")).left,
        tabsPadding: parseFloat(getComputedStyle(document.querySelector(".tabs")).paddingLeft),
        menuRight: box(document.querySelector("#site-menu .site-menu-btn")).right,
        refreshLeft: box(document.getElementById("refresh-btn")).left,
        refreshRight: box(document.getElementById("refresh-btn")).right,
      };
    });
    const off = (a, b) => Math.abs(a - b);
    assert(off(m.brandLeft, m.columnLeft) <= 1,
      `wordmark is ${off(m.brandLeft, m.columnLeft)}px off the content column at ${width}px`);
    assert(off(m.menuRight, m.columnRight) <= 1,
      `site menu is ${off(m.menuRight, m.columnRight)}px off the column's right edge at ${width}px`);
    assert(off(m.tabsLeft, m.columnLeft) <= 1,
      `tabs are not aligned with the content column left edge at ${width}px: ${JSON.stringify(m)}`);
    assert(m.tabsTop >= m.brandBottom - 1 && m.brandRight <= m.refreshLeft - 12,
      `desktop topbar must keep clean two-row alignment without collision at ${width}px: ${JSON.stringify(m)}`);
    assert(m.tabsPadding >= 28,
      `the strip's inline padding is ${m.tabsPadding}px at ${width}px — below the column inset`);
    assert(m.refreshRight <= m.menuLeft + 1,
      `refresh overlaps the site menu at ${width}px: ${JSON.stringify(m)}`);
    await page.close();
  }
}

// #736: the decision-trace summary row is a nowrap flex line whose min-content
// is ~367px — wider than any phone — and .tr-row clips instead of scrolling, so
// on a 390px iPhone the P&L number lost its last characters and at 320px it sat
// entirely outside the row, together with the disclosure arrow. Measured, not
// eyeballed: scrollWidth vs clientWidth on the summary, plus every child's right
// edge against the row's.
async function testTraceRowsFitPhoneWidths(browser, base) {
  for (const width of [320, 360, 390, 414]) {
    const page = await browser.newPage({ viewport: { width, height: 780 } });
    await stubLiveOrigin(page);
    await page.goto(base + "#reflect", { waitUntil: "domcontentloaded" });
    await waitForTab(page, "reflect");
    const m = await page.evaluate(() => {
      const rows = [...document.querySelectorAll("#trace-list .tr-row")];
      if (!rows.length) return {rows: 0};
      const overflow = [];
      const outside = [];
      for (const row of rows) {
        const summary = row.querySelector("summary, .tr-row-btn");
        if (summary.scrollWidth > summary.clientWidth + 1) {
          overflow.push(`${row.querySelector(".tr-tk")?.textContent}: ${summary.scrollWidth} > ${summary.clientWidth}`);
        }
        const right = row.getBoundingClientRect().right;
        for (const child of summary.children) {
          const box = child.getBoundingClientRect();
          if (box.width > 0 && box.right > right + 1) {
            outside.push(`${child.className} (${Math.round(box.right)} > ${Math.round(right)})`);
          }
        }
      }
      // The card exists at all only when the payload carries traces.
      const card = document.getElementById("decision-traces-card");
      return {rows: rows.length, overflow, outside, docWidth: document.documentElement.scrollWidth,
              cardHidden: card ? card.style.display === "none" : true};
    });
    if (m.rows === 0) {
      assert(m.cardHidden !== false, "the trace card is showing with no rows in it");
      await page.close();
      continue;
    }
    assert.deepEqual(m.overflow, [], `clipped trace summary rows at ${width}px`);
    assert.deepEqual(m.outside, [], `trace summary children outside their row at ${width}px`);
    assert(m.docWidth <= width, `the page scrolls horizontally at ${width}px (${m.docWidth})`);
    await page.close();
  }
}

// 首屏与持仓表的「截断」回归闸（2026-08-24）。三个缺陷都不是布局取舍，
// 而是数字/证据被切掉后页面看起来仍然正常，所以只有量出来才发现：
//   1 hero 副行 `nowrap + ellipsis` 在 390px 上稳定截在「今日 +$807.18…」，
//     今日涨跌幅从来没显示过。
//   2 冻结列写的是 `background`（一个简写），行 hover/active 的半透明 tint
//     把它整个替换掉 ⇒ 横向滚动时下面的单元格透上来和 ticker 叠字。
//   3 展开的证据行是一个和整张表一样宽的 td，也匹配 `td:first-child` 的
//     sticky 规则，但没有可走的距离 ⇒ 跟着表滚出去，左半边被切（实测
//     left = -363px）。
async function testHoldingsAndHeroNeverTruncate(browser, base) {
  // — 首屏副行：三段都必须完整，且必须带上今日涨跌幅 —
  {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const page = await context.newPage();
    await stubLiveOrigin(page);
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    const peek = await page.evaluate(() => {
      const summary = document.querySelector("#hero-rail summary");
      const fold = summary?.closest("details");
      const target = summary?.querySelector(".hr-peek");
      return summary ? {
        open: fold.open,
        foldHeight: fold.getBoundingClientRect().height,
        height: summary.getBoundingClientRect().height,
        clipped: summary.scrollWidth > summary.clientWidth + 1,
        numbers: (target?.textContent.match(/\d+(?:[.,]\d+)?/g) || []).length,
      } : null;
    });
    assert(peek && peek.open === false, "the rail should start as one compact summary");
    assert(Math.abs(peek.foldHeight - peek.height) <= 1,
      "the closed rail should occupy only its summary height");
    assert(peek.height >= 44, `rail summary is ${peek.height}px tall, below the 44px target`);
    assert.equal(peek.clipped, false, "the compact rail summary clips its primary metric");
    assert.equal(peek.numbers, 1, "the compact rail summary must show one primary number");
    const sub = await page.evaluate(() => {
      const el = document.getElementById("hero-sub");
      const segs = [...el.querySelectorAll(".hds-seg")];
      return {
        text: el.textContent,
        lineClipped: el.scrollWidth > el.clientWidth + 1,
        segClipped: segs.filter(s => s.scrollWidth > s.clientWidth + 1).map(s => s.textContent),
        segCount: segs.length,
      };
    });
    // 副行现在是两段：「今日」连同它的涨跌幅搬进了统计轨自己的一格（#911，
    // 去掉一屏内说两遍同一个数）。这条闸守的是「数字不许被静默切掉」，所以
    // 它跟着搬 —— 断言从「副行里有 %」改成「今日那个 % 仍然在首屏、且没被
    // 截断」。只放松不跟随，等于把闸删了。
    assert.equal(sub.segCount, 2, "hero sub-line should render 已实现 / 浮动 as two segments");
    assert.equal(sub.lineClipped, false, "hero sub-line is clipped at 390px");
    assert.deepEqual(sub.segClipped, [], "a hero sub-line segment is clipped");

    // 「今日」在 #911 里从统计轨的一格搬成了自己一行（柱图挤在 ~230px 的格子
    // 里缩略看像随机方块），同时把美股/港股当日分项补了回来 —— 并成一格时
    // 那两个数被合掉了。闸跟着搬：合计的 %、两个市场的分项、以及那张柱图，
    // 三样都必须在首屏且不被截断。
    const today = await page.evaluate(() => {
      const row = document.getElementById("hero-today");
      if (!row || !row.textContent.trim()) return null;
      const parts = [...row.querySelectorAll(".ht-total, .ht-leg, .rc-cap")];
      const generated = new Date(DATA.generated_at || "");
      const hktDay = isNaN(generated) ? "" : new Intl.DateTimeFormat("en-CA", {
        timeZone: "Asia/Hong_Kong", year: "numeric", month: "2-digit", day: "2-digit",
      }).format(generated);
      return {
        text: row.textContent,
        legs: row.querySelectorAll(".ht-leg").length,
        clipped: parts.filter(p => p.scrollWidth > p.clientWidth + 1).map(p => p.textContent),
        bars: row.querySelectorAll(".rc-bars > i").length,
        kicker: row.querySelector(".overview-card-kicker").textContent,
        legText: [...row.querySelectorAll(".ht-leg")].map(el => el.textContent),
        delta: ["us", "hk"].map(leg => (DATA.delta || {})[leg] || {}),
        hktDay,
      };
    });
    assert(today, "the 今日 row is gone — today's move left the first screen");
    // The percentages are the payload's own `delta.<leg>.today_pct` (#2632): a
    // leg whose session is not today prints no percentage and names its session.
    today.delta.forEach((d, i) => {
      if (d.today_pct != null) {
        assert.match(today.legText[i], /%/, "a leg with a today percentage in the payload did not print it");
        if (today.hktDay && d.session_date && d.session_date !== today.hktDay) {
          assert.ok(today.legText[i].includes(d.session_date.slice(5)),
            "a leg whose percentage belongs to an earlier session did not name that session");
        }
      } else {
        assert.doesNotMatch(today.legText[i], /%/, "a leg the payload gives no today percentage printed its own");
        if (d.session_date) assert.ok(today.legText[i].includes(d.session_date.slice(5)),
          "a leg showing an earlier session's move did not name that session");
      }
    });
    const bothToday = today.delta.every(d => d.today_pct != null
      && (!today.hktDay || d.session_date === today.hktDay));
    assert.equal(today.kicker.startsWith("今日"), bothToday,
      "the row is labelled 今日 only when both legs' sessions are today");
    assert.equal(today.legs, 2, "the 今日 row must keep the US / HK split, not just the total");
    assert.match(today.text, /美股/, "the 今日 row lost the US leg");
    assert.match(today.text, /港股/, "the 今日 row lost the HK leg");
    assert.deepEqual(today.clipped, [], "the 今日 row truncates a value");
    assert(today.bars > 5, `今日 row drew ${today.bars} daily bars — the chart is missing`);

    // 统计轨每一格的说明行同理：它们带着样本量和「未能核验」的条数，
    // nowrap + ellipsis 一挤就把这些数字整段吃掉。
    await page.locator("#hero-rail summary").click();
    await page.waitForFunction(() => {
      const fold = document.querySelector("#hero-rail details");
      return fold?.open && fold.getAnimations().length === 0 && fold.style.overflow === "";
    });
    const caps = await page.evaluate(() => [...document.querySelectorAll(".hero-rail .rc-cap, .hero-today .rc-cap")]
      .filter(c => c.scrollWidth > c.clientWidth + 1).map(c => c.textContent));
    assert.deepEqual(caps, [], "a hero rail caption is truncated at 390px");
    const verification = await page.evaluate(() => {
      const caption = document.querySelector("#hero-rail .hero-rail-cell:last-child .rc-cap");
      caption.textContent = "n=1282 · 未核 123 · 待核 456";
      const parent = caption.closest(".hero-rail-s");
      const meter = parent.querySelector(".rc-meter");
      const captionBox = caption.getBoundingClientRect();
      const parentBox = parent.getBoundingClientRect();
      return {
        text: caption.textContent,
        wraps: getComputedStyle(caption).whiteSpace === "normal",
        parentOverflow: getComputedStyle(parent).overflowX,
        fits: parent.scrollWidth <= parent.clientWidth + 1
          && captionBox.bottom <= parentBox.bottom + 1
          && meter.getBoundingClientRect().bottom <= captionBox.top,
      };
    });
    assert.match(verification.text, /未核 123 · 待核 456$/);
    assert.deepEqual([verification.wraps, verification.parentOverflow, verification.fits],
      [true, "visible", true], "the parent must leave both verification counts and the meter visible");
    await context.close();
  }

  // Compact rows must fit with evidence open. Wider tables still freeze the ticker on scroll.
  for (const width of [375, 390, 430, 960]) {
    const context = await browser.newContext({
      viewport: { width, height: 844 }, isMobile: true, hasTouch: true,
    });
    const page = await context.newPage();
    await stubLiveOrigin(page);
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    await clickTab(page, "drill");
    await waitForTab(page, "drill");
    await page.waitForSelector("table.book-table tbody tr.book-row");
    await page.click("table.book-table tbody tr.book-row");
    await page.waitForFunction(() => {
      const row = document.querySelector("table.book-table tbody tr.book-row");
      const drawer = document.getElementById("cw-drawer");
      return row && row.dataset.selected === "1"
        && drawer && drawer.classList.contains("is-open")
        && document.getElementById("cw-drawer-body")?.textContent?.trim().length > 20;
    }, null, { timeout: 5000 });
    const openedTicker = await page.locator("table.book-table tbody tr.book-row[data-selected='1']")
      .getAttribute("data-ticker");
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.getElementById("cw-drawer")?.classList.contains("is-open"));
    if (width <= 900) await page.evaluate(() => document.querySelector("table.book-table thead button").click());
    else await page.click("table.book-table thead button");
    // A re-render must not drop keyboard focus off the row it rebuilds (#1624).
    const refocused = await page.evaluate((ticker) => {
      const row = document.querySelector(`table.book-table tbody tr.book-row[data-ticker="${ticker}"]`);
      row.focus();
      document.querySelector("table.book-table thead button").click();
      return document.activeElement?.matches?.(`tr.book-row[data-ticker="${ticker}"]`)
        && document.activeElement.isConnected;
    }, openedTicker);
    assert.ok(refocused, "re-rendering the book must keep focus on the same row");
    if (width <= 430) {
      const layout = await page.locator("#book-table").evaluate(table => {
        const wrap = table.closest(".table-wrap");
        const row = table.querySelector(".book-row");
        return {
          overflow: wrap.scrollWidth - wrap.clientWidth,
          clipped: [...table.querySelectorAll(".book-row td, .sort-btn")]
            .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1)
            .map(el => el.textContent),
          visible: [...row.cells].filter(cell => cell.clientWidth).length,
          background: getComputedStyle(row.cells[0]).backgroundColor,
        };
      });
      assert.deepEqual(layout, {
        overflow: 0, clipped: [], visible: 5, background: "rgba(0, 0, 0, 0)",
      }, `compact holdings at ${width}px`);
      await context.close();
      continue;
    }
    await page.evaluate(() => {
      const wrap = document.querySelector("table.book-table").closest(".table-wrap");
      // Force an overflowing wide ledger even with short fixture values.
      document.querySelector("table.book-table").style.minWidth = "750px";
      wrap.style.maxWidth = "600px";
      wrap.scrollLeft = wrap.scrollWidth;
      wrap.dispatchEvent(new Event("scroll"));
    });
    await page.waitForFunction(() => {
      const wrap = document.querySelector("table.book-table").closest(".table-wrap");
      return wrap.scrollLeft > 1 && wrap.classList.contains("is-scrolled");
    }, null, { timeout: 3000 });

    const m = await page.evaluate(() => {
      const table = document.querySelector("table.book-table");
      const wrap = table.closest(".table-wrap");
      const firstCell = table.querySelector("tbody tr.book-row td:first-child");
      return {
        scrolled: wrap.scrollLeft,
        frozenBg: getComputedStyle(firstCell).backgroundColor,
        frozenShadow: getComputedStyle(firstCell).boxShadow,
      };
    });

    assert(m.scrolled > 1, "the holdings table did not scroll horizontally at 960px");
    // 「不透明」= 不是 rgba(...,0) 也不是 transparent。半透明底就是漏字的那个 bug。
    assert(/^rgb\(/.test(m.frozenBg),
      `frozen column is not opaque while scrolled (${m.frozenBg})`);
    assert.notEqual(m.frozenShadow, "none",
      "frozen column shows no scroll edge while the table is scrolled");
    await context.close();
  }

  // — 统计轨不得重复副行已经给过的数字 —
  // 「已实现 · USD-eq」和「浮动 · USD-eq」曾各占一格，而它们和主数下面那行
  // 是逐字相同的两个值，相距 30px。同一个数字在一屏内说两遍不是信息更全。
  {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await stubLiveOrigin(page);
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    const dup = await page.evaluate(() => {
      const sub = document.getElementById("hero-sub").textContent.replace(/\s+/g, "");
      return [...document.querySelectorAll(".hero-rail-cell")]
        .map(cell => ({
          k: cell.querySelector(".hero-rail-k")?.textContent.trim(),
          // 只比「值」本身，不含它自己的变化幅度：变化幅度是这一格独有的。
          v: (cell.querySelector(".hero-rail-v")?.firstChild?.textContent || "").trim(),
        }))
        .filter(c => c.v && sub.includes(c.v.replace(/\s+/g, "")));
    });
    assert.deepEqual(dup, [],
      "a hero rail cell restates a number the sub-line already shows");
    await context.close();
  }

  // — 首屏统计轨必须自己占住高度 —
  // 数据到达前 #hero-rail 是空的。在给它 min-height 之前它高 1px，填满后
  // 85px（桌面），每次加载都跳一次 —— 实测这一下就是整页 CLS 的大头
  // (0.26 -> 0.04)。这里量的是「预留 == 实测」，比断言一个 CLS 数字稳。
  // 六格 → 四格 → 今日搬进自己那一行后是美股/港股/距峰值/遵守率四格。
  // 这条闸量的从来不是格数本身，而是「预留 == 实测」，格数只是用来钉住
  // 某次改版没有把断点改塌。紧凑态只占一行，展开后才显示四格。
  for (const [width, expectCols] of [[390, 2], [900, 4], [1440, 4]]) {
    const context = await browser.newContext({ viewport: { width, height: 900 } });
    const page = await context.newPage();
    await stubLiveOrigin(page);
    // 必须在数据到达之前量，所以不能等 networkidle。
    await page.goto(base, { waitUntil: "domcontentloaded" });
    const reserved = await page.evaluate(() =>
      Math.round(document.querySelector(".hero-rail").getBoundingClientRect().height));
    await waitForData(page);
    await page.waitForFunction(() =>
      document.querySelectorAll(".hero-rail .hero-rail-cell").length > 0,
      null, { timeout: 5000 });
    const after = await page.evaluate(() => {
      const rail = document.querySelector(".hero-rail");
      const fold = rail.querySelector("details");
      const summary = rail.querySelector("summary");
      const grid = rail.querySelector(".hero-rail-grid");
      return {
        height: Math.round(rail.getBoundingClientRect().height),
        summaryHeight: Math.round(summary.getBoundingClientRect().height),
        foldHeight: Math.round(fold.getBoundingClientRect().height),
        open: fold.open,
        overflow: rail.scrollWidth - rail.clientWidth,
      };
    });
    assert.equal(reserved, after.height,
      `hero rail shifts by ${after.height - reserved}px when data lands at ${width}px`);
    assert.equal(after.open, false, "the rail starts compact");
    assert(after.summaryHeight >= 44, `rail summary is ${after.summaryHeight}px tall`);
    assert(Math.abs(after.foldHeight - after.summaryHeight) <= 1,
      "compact rail should paint only its summary row");
    assert.equal(after.overflow, 0, `compact rail overflows by ${after.overflow}px at ${width}px`);
    const opened = await page.evaluate(() => {
      const rail = document.querySelector(".hero-rail");
      const fold = rail.querySelector("details");
      const grid = rail.querySelector(".hero-rail-grid");
      fold.open = true;
      return {
        cols: getComputedStyle(grid).gridTemplateColumns.split(" ").length,
        cells: [...grid.querySelectorAll(".hero-rail-cell")].filter(cell => cell.offsetWidth).length,
        height: Math.round(rail.getBoundingClientRect().height),
        overflow: rail.scrollWidth - rail.clientWidth,
        clipped: [...grid.querySelectorAll(".hero-rail-cell, .hero-rail-d, .rc-cap")]
          .filter(el => el.offsetWidth && el.scrollWidth > el.clientWidth + 1)
          .map(el => el.textContent.trim()),
      };
    });
    assert.equal(opened.cols, expectCols, `hero rail column count changed at ${width}px`);
    assert.equal(opened.cells, 4, "expanding the rail should reveal all four breakdowns");
    assert(opened.height > after.height, `expanding the rail should reveal more than the ${after.height}px summary`);
    assert.equal(opened.overflow, 0, `expanded rail overflows by ${opened.overflow}px at ${width}px`);
    assert.deepEqual(opened.clipped, [], `expanded rail truncates at ${width}px`);

    // 每日盈亏柱必须整体落在自己的槽位容器里：柱子按槽位中心对齐后，首末
    // 柱两侧各留半个槽位。此前 left:i/n 把第一根柱的中心压在容器左缘，
    // max-width 9px 的柱有一半（4.5px）悬在容器外 —— 修的是落点，不是粗细：
    // 「疏密随宽度变、粗细不变」的规矩由 max-width 继续承担，这里只闸
    // 「柱体不得溢出容器左右缘」。
    const barFit = await page.evaluate(() => {
      const bars = document.querySelector(".ht-chart .rc-bars");
      if (!bars) return null;
      const bc = bars.getBoundingClientRect();
      let minL = Infinity, maxR = -Infinity, count = 0;
      for (const b of bars.querySelectorAll("i")) {
        const r = b.getBoundingClientRect();
        minL = Math.min(minL, r.left); maxR = Math.max(maxR, r.right); count += 1;
      }
      // clearance 语义：≥0 = 柱体在容器内，负数 = 溢出该侧的像素数。
      return count ? { clearL: minL - bc.left, clearR: bc.right - maxR, count } : null;
    });
    assert(barFit && barFit.count > 5, `daily bars missing at ${width}px`);
    assert(barFit.clearL >= -0.5 && barFit.clearR >= -0.5,
      `daily bars overflow their container at ${width}px ` +
      `(left ${barFit.clearL.toFixed(1)}px, right ${barFit.clearR.toFixed(1)}px)`);

    // 数据健康里「正常」的槽位必须是品牌蓝，不是灰墨也不是涨跌色（#920 判据：
    // 数据状态不参与赚亏表述）。color-mix 的计算值序列化成 color(srgb …)，
    // 和 rgb() 形式的 token 比字符串永不相等 —— 期望值用探针走同一条
    // color-mix 路径解析出来，两边同一序列化才比得出真伪。
    const health = await page.evaluate(() => {
      const probe = document.createElement("span");
      document.body.appendChild(probe);
      const tint = c => {
        probe.style.color = "";
        probe.style.color = c;
        return getComputedStyle(probe).color;
      };
      const okSegs = [...document.querySelectorAll(".dh-slots i[data-s='ok']")];
      const fills = okSegs.map(s => getComputedStyle(s).backgroundColor);
      // 同一张卡的「正常」徽标与槽位同色（#2612：徽标曾单独取涨跌绿）。
      const okBadges = [...document.querySelectorAll('.dh-state[data-tone="ok"]')];
      const badgeDots = okBadges.map(b => getComputedStyle(b, "::before").backgroundColor);
      const badgeInks = okBadges.map(b => getComputedStyle(b).color);
      // 探针读完再摘：摘掉之后 getComputedStyle 读的是游离节点，颜色恒为空。
      const accentBlue = tint("var(--accent)");
      const oldGrey = tint("color-mix(in srgb, var(--text) 38%, transparent)");
      const negRed = tint("var(--negative)");
      const accentInk = tint("var(--accent-ink)");
      probe.remove();
      return { accentBlue, oldGrey, negRed, fills, accentInk, badgeDots, badgeInks };
    });
    if (health.fills.length) {
      assert(health.fills.every(f => f === health.accentBlue),
        `in-period health segments drifted off the brand blue: ${health.fills[0]} vs ${health.accentBlue}`);
      assert(health.fills[0] !== health.oldGrey,
        "in-period health segments render as plain ink — the ok state went back to grey");
      assert(health.fills[0] !== health.negRed,
        "in-period health segments carry a P&L colour — data state is not an up/down");
    }
    assert(health.badgeDots.every(c => c === health.accentBlue) && health.badgeInks.every(c => c === health.accentInk),
      `a healthy badge is not the brand blue its own slots are: ${health.badgeDots[0]} / ${health.badgeInks[0]}`);
    await context.close();
  }

  // — 首屏缩略走势：必须画的是主数自己，而且必须由首帧 bundle 画出来 —
  // 这条走势线在 dashboard.hero.js（首屏加载的那份）和 dashboard.render.js
  // 之间是手工双份。本轮第一次实现时只落进了 render.js，于是生产路径上
  // 它根本不存在，而页面零报错。这里在**没有进过任何详情 tab**的状态下断言，
  // 走的就是首帧那条路。
  {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await stubLiveOrigin(page);
    await page.goto(base, { waitUntil: "domcontentloaded" });
    // 数据到达前容器就得占住高度，否则它一画出来就是一次 CLS。
    const reserved = await page.evaluate(() =>
      Math.round(document.getElementById("hero-spark").getBoundingClientRect().height));
    assert(reserved > 40, `hero spark reserves no height before data (${reserved}px)`);
    await waitForData(page);
    await page.waitForSelector(".hero-spark-svg", { timeout: 5000 });

    const spark = await page.evaluate(() => {
      const host = document.getElementById("hero-spark");
      const svg = host.querySelector(".hero-spark-svg");
      const area = svg.querySelector(".hs-area");
      const cs = area && getComputedStyle(area);
      const root = getComputedStyle(document.documentElement);
      const probe = document.createElement("span");
      document.body.appendChild(probe);
      const tint = c => {
        probe.style.color = "";
        probe.style.color = root.getPropertyValue(c).trim();
        return getComputedStyle(probe).color;
      };
      return {
        height: Math.round(host.getBoundingClientRect().height),
        label: svg.getAttribute("aria-label") || "",
        points: (svg.querySelector(".hs-line")?.getAttribute("d") || "").split("L").length,
        // The low point has the largest SVG y coordinate.
        lowIndex: (svg.querySelector(".hs-line")?.getAttribute("d") || "")
          .slice(1).split("L").map(p => Number(p.trim().split(" ")[1]))
          .reduce((low, y, i, ys) => y > ys[low] ? i : low, 0),
        areaFill: cs?.fill,
        opacity: Number(cs?.fillOpacity),
        endpoint: host.querySelector(".hs-axis.end")?.textContent,
        ticks: host.querySelectorAll(".hs-axis:not(.end)").length,
        // token 值经探针解析成 rgb() 再比：直接比 `#F05B67` 和 `rgb(240,91,103)`
        // 永远不相等，那样的断言是恒真的，等于没闸。
        pnlTokens: ["--positive", "--negative", "--text-primary"].map(tint),
        foot: host.querySelector(".hs-foot")?.textContent.trim() || "",
        // 脚注横向溢出＝数字被静默切掉。带数字的那半句必须整段在框内。
        footLowFits: (() => {
          const f = host.querySelector(".hs-foot");
          const low = host.querySelector(".hs-foot-low");
          if (!f || !low) return false;
          const fb = f.getBoundingClientRect(), lb = low.getBoundingClientRect();
          return low.scrollWidth <= Math.ceil(lb.width) + 1
            && lb.right <= Math.ceil(fb.right) + 1 && lb.left >= Math.floor(fb.left) - 1;
        })(),
        lowMark: !!svg.querySelector(".hs-low"),
        headline: document.getElementById("hero-pnl").textContent.trim(),
        tone: svg.classList.contains("neg") ? "neg"
          : svg.classList.contains("pos") ? "pos" : "flat",
      };
    });
    // 探针留在页面上会污染后面的断言，evaluate 里取完就删。
    await page.evaluate(() => document.body.lastElementChild?.remove());

    assert.equal(spark.height, reserved,
      `hero spark shifts by ${spark.height - reserved}px when it draws`);
    assert(spark.points > 10, `hero spark drew only ${spark.points} points`);
    // 画的必须是主数本身：aria-label 的「当前」值要和大数字逐字相同。
    // 不比对的话，这条线画成「账面市值」「净值」都不会有人发现。
    const current = /当前\s*(\S+)$/.exec(spark.label);
    assert(current, `hero spark aria-label has no 当前 value: ${spark.label}`);
    assert.equal(current[1], spark.headline,
      "hero spark does not end at the headline number — it is plotting a different series");
    // 面积是材质不是信号：不许带涨跌色。以前它按零轴分成红/绿两段，那是为了
    // 「别把盈利期涂成亏损色」；现在整片中性，结构上就撒不了那个谎，代价是
    // 得钉住「没人后来又把涨跌色加回填充里」——首屏那片红正是这么来的。
    const [posRGB, negRGB, inkRGB] = spark.pnlTokens;
    // 反空转：三个 token 必须解析成互不相同的 rgb()，否则下面那条比对
    // 会因为「什么都相等/什么都不等」而恒真。
    assert(posRGB && negRGB && inkRGB && posRGB !== inkRGB && negRGB !== inkRGB,
      `P&L / ink tokens did not resolve distinctly: ${spark.pnlTokens.join(" | ")}`);
    assert.match(spark.areaFill, /^rgb\(/);
    assert(spark.opacity > 0 && spark.opacity <= 0.1);
    assert(![posRGB, negRGB].includes(spark.areaFill));
    assert.equal(spark.endpoint, spark.headline);
    assert(spark.ticks >= 1 && spark.ticks <= 3);
    // 脚注三件事：区间、最低点、自最低回来多少。少一件这条线就退回纯形状。
    // 最低点就在最后两个点上时没有「回升」可说（hero.js 同一条规则）：
    // 那天的已发布数据不能把这条契约判红。
    assert(spark.lowIndex >= 0, "hero spark low-point marker sits on no point of the line");
    const recovers = spark.lowIndex < spark.points - 2;
    for (const want of ["日", "最低", ...(recovers ? ["回升"] : [])]) {
      assert(spark.foot.includes(want),
        `hero spark footer is missing 「${want}」: ${spark.foot}`);
    }
    if (!recovers) assert(!spark.foot.includes("回升"),
      `hero spark footer prints 回升 for a low on the latest points: ${spark.foot}`);
    assert(!spark.lowMark, "the low-point line cuts through the area");
    assert(spark.footLowFits,
      "hero spark footer clips the numbers — 最低/回升 must never be truncated");
    await context.close();
  }

  // — 名称列：可以省略号，但完整名字必须留在 title 里 —
  for (const width of [1024, 1280, 1440]) {
    const context = await browser.newContext({ viewport: { width, height: 900 } });
    const page = await context.newPage();
    await stubLiveOrigin(page);
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    await clickTab(page, "drill");
    await waitForTab(page, "drill");
    await page.waitForSelector("table.book-table .book-name");
    const lost = await page.evaluate(() =>
      [...document.querySelectorAll("table.book-table .book-name")]
        .filter(c => c.scrollWidth > c.clientWidth + 1)
        .filter(c => c.getAttribute("title") !== c.textContent.trim())
        .map(c => c.textContent.trim()));
    assert.deepEqual(lost, [],
      `holdings name is truncated with no full value in title at ${width}px`);
    await context.close();
  }
}

// 判定牌组第八次迭代（kcn：「几张卡留白很多，切来切去其实就几个文字」）钉两条：
//   1. 牌是绝对定位、撑满台面的，所以「牌里有多少空高」= 地板 − 正文。正文
//      必须吃满盒子，剩余高度归异动条那一带 —— 否则地板每抬一档就多一段空气。
//   2. 牌上只有三个槽位，选哪三条必须按数据自己的严重度，不按数组下标：
//      hard stop（critical，已跌穿 -18% 硬止损线）不能被同为 high 的限额条挤掉。
async function testVerdictDeckFillsItsBoxAndRanksGatesBySeverity(browser, base) {
  const RANK = { critical: 3, high: 2, medium: 1 };
  for (const [width, height] of [[1200, 900], [390, 844]]) {
    const context = await browser.newContext({ viewport: { width, height } });
    const page = await context.newPage();
    // The test measures chart layout, so it supplies bars even on a quiet session.
    await stubLiveOrigin(page, { patch: (name, payload) => {
      if (name !== "overview.json" && name !== "dashboard.json") return null;
      payload.today_movers = [
        {ticker: "NVDA", region: "us", today_change_pct: 3.5},
        {ticker: "07226", region: "hk", today_change_pct: -2.5},
        {ticker: "07709", region: "hk", today_change_pct: 1.5},
      ];
      return payload;
    } });
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    await page.waitForSelector("#today-movers .hl-movers", { timeout: 5000 });
    // The top card's contents arrive from 6px low (`.deck-enter`). This
    // measures where they come to rest: sampled while they travel it reads the
    // entrance offset as overflow (-6px), and whether it lands inside that
    // window is decided by how long the first frames took, not by the layout.
    // The class alone is not the end of it — it comes off on a 450ms timer,
    // while the transition counts from the first frame painted after it went
    // on, so on a starved renderer the class is gone and the contents are
    // still 6px low. Wait for the travel itself to finish. Waiting and
    // measuring are one evaluation, so nothing can restart it in between.
    const fill = await (await page.waitForFunction(() => {
      const card = document.querySelector(".verdict-deck .deck-card");
      const movers = document.querySelector("#today-movers .hl-movers");
      if (!card || !movers) return null;
      if (card.classList.contains("deck-enter")
        || card.getAnimations({ subtree: true }).length) return null;
      const bars = document.querySelectorAll("#today-movers .hl-mv-bar i");
      const cs = getComputedStyle(card);
      const inner = card.getBoundingClientRect().bottom - parseFloat(cs.paddingBottom);
      return {
        slack: inner - movers.getBoundingClientRect().bottom,
        moversHeight: movers.getBoundingClientRect().height,
        bars: bars.length,
        widest: Math.max(0, ...[...bars].map(b => b.getBoundingClientRect().width)),
      };
    })).jsonValue();
    // 反空转：没有柱就谈不上「柱区吃满」，这条断言必须有东西可量。
    assert(fill.bars > 0, `no mover bars rendered at ${width}px`);
    assert(fill.widest > 1, `mover bars have no width at ${width}px`);
    assert(fill.slack <= 16 && fill.slack >= -1,
      `verdict card leaves ${Math.round(fill.slack)}px of dead air below its content `
      + `at ${width}px — the reserved floor must be spent on the chart, not on air`);

    const gate = await page.evaluate(() => {
      // DATA 是脚本顶层的 let，不是 window 的属性 —— 走 window.DATA 会恒空，
      // 于是下面的排序断言变成「空 vs 空」的恒真闸。
      const g = (typeof DATA === "undefined" ? null : DATA.risk_guardrail) || {};
      const all = [
        ...(g.breaches || []).map(b => b.severity || "high"),
        ...(g.hard_stop_watch || []).map(s => s.severity || "critical"),
      ];
      const list = document.getElementById("overview-guardrail-list");
      const shown = [...list.querySelectorAll(".risk-alert")]
        .map(el => [...el.classList].find(c => c !== "risk-alert") || "high");
      const more = list.querySelector(".overview-gates-more");
      const dir = document.getElementById("overview-guardrail-directive");
      return { all, shown, more: more ? more.textContent.trim() : null,
        directive: g.directive || "", dirText: dir.textContent, dirTitle: dir.title };
    });
    // The directive also exposes its full text in the title (#3074).
    if (gate.directive) {
      assert(gate.dirText && gate.dirTitle === gate.dirText,
        `directive has no full-text title at ${width}px: ${JSON.stringify(gate.dirTitle)}`);
    }
    assert(gate.all.length > 0 && gate.shown.length > 0,
      `gate card rendered nothing to rank at ${width}px`);
    const ranked = gate.all.map(s => RANK[s] || 0).sort((a, b) => b - a);
    const shownRanks = gate.shown.map(s => RANK[s] || 0).sort((a, b) => b - a);
    assert.deepEqual(shownRanks, ranked.slice(0, gate.shown.length),
      `gate card shows ${gate.shown.join("/")} but the payload's worst are `
      + `${gate.all.slice().sort((a, b) => (RANK[b] || 0) - (RANK[a] || 0)).slice(0, gate.shown.length).join("/")}`);
    const hidden = gate.all.length - gate.shown.length;
    if (hidden > 0) {
      assert(gate.more && gate.more.includes(String(hidden)),
        `gate card hides ${hidden} rows without saying so (tail: ${gate.more})`);
    }
    await context.close();
  }
}

// The first-paint Brier chip follows the Reflect badge's sample rule (#2541): it
// names `calibration.active.n`, and a score on fewer than 8 episodes — or on an
// unknown number — is not painted as beating the baseline.
async function testHeroBrierChipNamesItsSample(browser, base) {
  const cases = [
    { n: 2, tone: "tone-flat", text: /n=2 样本少/ },
    { n: 12, tone: "tone-ok", text: /n=12$/ },
    { n: null, tone: "tone-flat", text: /样本量未知/ },
  ];
  for (const c of cases) {
    const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
    await stubLiveOrigin(page, {
      patch: (name, json) => {
        if (name !== "overview.json" && name !== "dashboard.json") return null;
        // The chip yields its slot when five live inputs are present.
        json.add_side = null;
        json.catalysts = {};
        json.decision_metrics = {
          ...(json.decision_metrics || {}),
          brier: 0.4004, brier_baseline_loo: 1.0, brier_beats_baseline: true,
          calibration: { active: c.n == null ? { baseline_loo: 1.0 } : { baseline_loo: 1.0, n: c.n } },
        };
        return json;
      },
    });
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    const chip = page.locator("#today-highlights .hl-chip", { hasText: "Brier · 30 日" });
    assert.equal(await chip.count(), 1, `n=${c.n}: the first-paint verdict lost its Brier chip`);
    assert.match((await chip.innerText()).trim(), c.text,
      `n=${c.n}: the Brier chip does not name its sample`);
    assert((await chip.getAttribute("class")).split(/\s+/).includes(c.tone),
      `n=${c.n}: expected ${c.tone}, got ${await chip.getAttribute("class")}`);
    await page.close();
  }
}

// The pager number, the exposed card and the picture must name one card while
// the deck is moving — not only after its spring happens to settle. This also
// pins the DOM-order labels and the compact add-side decision input added to the
// first card; detail-only add-side tables do not belong in the first-paint deck.
async function testVerdictDeckPagerTracksTheVisualCard(browser, base) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, reducedMotion: "no-preference",
  });
  const page = await context.newPage();
  await stubLiveOrigin(page, {
    patch: (name, json) => {
      if (name !== "overview.json" && name !== "dashboard.json") return null;
      json.add_side = {
        pending: false, cold_start: true,
        counts: { candidate: 0, wait: 7, reject: 0 },
        why_no_candidate: "全部持仓未站上前 20 日高，最接近 QQQ -0.4%",
        closest: { ticker: "QQQ", verdict: "wait", pct_from_high: -0.37,
                   needs: "站上 724.13" },
        rows: [{ ticker: "QQQ", verdict: "wait", pct_from_high: -0.37,
                 needs: "站上 724.13" }],
      };
      return json;
    },
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);

  const read = () => page.evaluate(() => {
    const stage = document.getElementById("verdict-deck-stage");
    const dots = document.getElementById("verdict-deck-dots");
    return {
      stageHeight: Math.round(stage.getBoundingClientRect().height),
      cards: [...stage.querySelectorAll(".deck-card")].map(el => ({
        top: Math.round(el.getBoundingClientRect().top),
        bottom: Math.round(el.getBoundingClientRect().bottom),
        height: Math.round(el.getBoundingClientRect().height),
        theme: el.dataset.theme, hidden: el.getAttribute("aria-hidden"), inert: el.inert,
        vis: getComputedStyle(el).visibility,
      })),
      dotsVisible: !!(dots && dots.offsetWidth > 0 && dots.offsetHeight > 0),
    };
  });

  const addChip = page.locator("#today-highlights .hl-chip", { hasText: "加仓面" });
  assert.equal(await addChip.count(), 1, "the first-paint verdict lost its add-side input");
  assert.match(await addChip.innerText(), /等 7.*QQQ 收盘距 20 日高.*−0\.4%/s,
    "the compact add-side verdict lost its count or nearest actionable name");
  assert.match(await addChip.getAttribute("title"), /全部持仓未站上前 20 日高/,
    "the ellipsized add-side reason is not recoverable");

  // P0-1 mobile stacked layout: both cards are visible vertically with no carousel void.
  const state = await read();
  assert.equal(state.cards.length, 2, "Overview verdict deck must render both decision cards");
  assert.equal(state.dotsVisible, false, "mobile Overview must hide carousel dots when cards are stacked");
  for (const card of state.cards) {
    assert.equal(card.hidden, "false", "both stacked mobile cards must be exposed");
    assert.equal(card.inert, false, "both stacked mobile cards must be interactive");
    assert.equal(card.vis, "visible", "both stacked mobile cards must be visible");
  }
  assert(state.cards[1].top >= state.cards[0].bottom - 1,
    "stacked mobile cards must not overlap vertically");
  assert(state.stageHeight <= state.cards[0].height + state.cards[1].height + 40,
    `mobile deck stage has unexpected blank void (${state.stageHeight}px vs ${state.cards[0].height}+${state.cards[1].height}px)`);
  await context.close();
}

// 数据健康卡：降级/恢复必须点名是哪一档（kcn 2026-08-25：「如果有降级的应该
// 标注出来是哪个」），微信单通道掉投必须可数、可点名（#771 让它在 summarizer
// 里可数，但那个计数从没进过任何读者能看到的地方）。
// 点名的位置从判词挪到了「投递」泳道（kcn 2026-09-01：「我也不知道该怎么看」
// ⇒ 判词只回答「页面上的数字能不能信」，一个任务没落地不改变这个答案）。
// 断言跟着挪，但要求不变：**不展开就能读到是哪一档、发生了什么**。
async function testAddSideCardExplainsWhyThereIsNoAdd(browser, base) {
  // 47 天里 48 次收盘突破对 0 条加仓建议，而面板上没有任何地方能问「为什么」。
  // 这张牌就是那个答案，它有三部分且三部分都是数字：证据族开机到哪了、今天的
  // 读数是什么、每种入场形态历史上值多少。这里钉住的是最容易被做丢的那两样：
  // 无候选的读数必须直接显示（原因说明保留在 title；静默的零就是当初那 47 天），以及形态表必须
  // 带基线行（命中 50% 在基线也是 50% 的地方毫无意义）。
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  await stubLiveOrigin(page, {
    patch: (name, json) => {
      if (name !== "overview.json" && name !== "dashboard.json") return null;
      json.add_side = {
        as_of: "2026-09-05", pending: false, cold_start: true,
        counts: { candidate: 0, wait: 9, reject: 1 },
        why_no_candidate: "3 只已收盘站上前 20 日高，但 z≥2 判为追高：ROBN z=2.96",
        families: [
          { name: "price_relative_factor", active: false,
            progress: { counter: "prospective_dates", have: 8, need: 24 },
            blockers: ["prospective_dates"] },
          { name: "point_in_time_information", active: false,
            progress: { counter: "history_dates", have: 16, need: 24 },
            blockers: ["history_dates"] },
        ],
        rows: [{ ticker: "CRCL", verdict: "wait", why: "窗口内无一手公告",
                 needs: "站上 96.4", prior_20d_high: 96.4, pct_from_high: -7.09 }],
        shapes: {
          names: 25, run_id: "add_shapes-20260905-deadbeef",
          shapes: {
            breakout: { t1: [93, .548, 1.44], t5: [93, .591, 3.77], t20: [84, .655, 20.06] },
            pullback_in_uptrend: { t1: [436, .456, -.24], t5: [413, .455, .64], t20: [313, .383, 3.99] },
          },
          baseline: { t1: [3135, .506, .26], t5: [3035, .486, 1.13], t20: [2660, .501, 5.24] },
        },
        track_record: { cut: { hit_rate: .3636, win: 12, loss: 20, flat: 1, settled: 33 } },
      };
      return json;
    },
  });
  const state = observe(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "plan");
  await waitForTab(page, "plan");

  const card = page.locator("#add-side-card");
  await card.waitFor({ state: "visible" });
  for (const summary of await card.locator(".reading-fold > summary").all()) await summary.click();
  const text = await card.innerText();
  assert.match(text, /3 只已收盘站上前 20 日高，但 z≥2 判为追高：ROBN z=2\.96/,
    "a silent zero add side is exactly the 47 days this card exists to end");
  assert(!text.includes("今天没有候选的原因"),
    "the self-describing prefix should live in the title, not the reading surface");
  assert.equal(await card.locator(".add-why").getAttribute("title"), "今天没有候选的原因");
  assert.match(text, /假设成交/, "the assumed-fill basis should appear once at card level");
  assert.match(text, /历史命中率（T\+1）：砍仓 36\.4%/, "the shortened track-record line lost its data");
  assert.match(text, /基线 · 随便哪一天/,
    "the shape table lost its baseline row — every hit rate now reads as better than it is");
  assert.match(text, /12胜\/20负\/持平1, n=33/);
  assert.match(text, /冷启动/, "the cold-start state was not surfaced");
  assert.match(text, /8\/24|16\/24/, "the family warm-up counters are not rendered");

  const bars = await page.locator("#add-side-card .add-family-bar i").evaluateAll(
    nodes => nodes.map(node => node.style.width));
  assert(bars.length >= 2 && bars.every(width => /%$/.test(width)),
    "the warm-up bars carry no width, so the progress is invisible");

  assert.deepEqual(state.failures, []);
  assert.deepEqual(state.errors, []);
  await page.close();
}

async function testALeveragedRowWithoutVolatilityPrintsNoUndefined(browser, base) {
  // 2026-09-11 live, Holdings tab: SPCH is a 2x whose underlying (SPCX) has no
  // volatility yet, so `compute_breakeven_math` leaves its drag figures out —
  // and the book card printed「横盘 decay ≈undefined%/月」. The Risk tab's copy
  // of the same row already skipped it. Every holding gets such a row here so
  // the case does not depend on which tickers the CI build happens to carry.
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  await stubLiveOrigin(page, {
    patch: (name, json) => {
      if (name !== "dashboard.json") return null;
      const holdings = [...((json.holdings || {}).us || []), ...((json.holdings || {}).hk || [])];
      json.breakeven_math = {
        rows: holdings.map(h => ({ ticker: h.ticker, pnl_pct: -18.8,
                                    breakeven_need_pct: 23.2, leveraged: true, swap_1x: "SPCX", underlying_need_if_1x_pct: 23.2 })),
        note: "",
      };
      return json;
    },
  });
  const state = observe(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "drill");
  await waitForTab(page, "drill");
  await page.locator("#book-table .book-row").first().click();
  const drawerBody = await page.locator("#cw-drawer-body").textContent();
  assert.match(drawerBody, /回本需\s*\+23\.2%/, "the breakeven row itself must still render");
  await page.keyboard.press("Escape");
  await clickTab(page, "risk");
  await waitForTab(page, "risk");
  const pageText = await page.evaluate(() =>
    [...document.querySelectorAll(".panel")].map(panel => panel.textContent).join("\n") +
    "\n" + (document.getElementById("cw-drawer-body")?.textContent || ""));
  assert.doesNotMatch(pageText, /(?:undefined|NaN)\s*%/,
    "a missing number was formatted as text instead of being left out");

  const breakeven = await page.locator("#breakeven-list").textContent();
  assert.match(breakeven, /SPCX/, "swap target remains available without volatility");
  // #2982: the main line and the swap line print the same figure; they used
  // to read +23.2% and +23.20%.
  assert.match(breakeven, /回本需\s*\+23\.2%[\s\S]*换 1x\(SPCX\) 后需 \+23\.2%/,
    "the breakeven figure prints with one precision on both lines");
  assert.deepEqual(state.failures, []);
  assert.deepEqual(state.errors, []);
  await page.close();
}

// Every numeric field of every object in the payload, nulled out ("null") or
// removed ("absent"). Array elements are left alone — a series of nulls is a
// different contract (the charts own it) — and so are the counters the loader
// itself validates.
function sparsePayload(value, mode) {
  if (Array.isArray(value)) {
    return value.map(item => (item && typeof item === "object") ? sparsePayload(item, mode) : item);
  }
  if (!value || typeof value !== "object") return value;
  const keep = /version|^v$|count$|_n$|^n$|^known$|limit|window|size|bytes/;
  const out = {};
  for (const [key, item] of Object.entries(value)) {
    if (typeof item === "number" && !keep.test(key)) {
      if (mode === "null") out[key] = null;
      continue;
    }
    out[key] = sparsePayload(item, mode);
  }
  return out;
}

// 「缺失数字」的判据：这些词只有在**值的位置**才算漏格式化。
//
// 判红过两次，两次都不是渲染器的错，是**被引用的正文**：
//   · `https://truthsocial.com/users/…/117255718355537976I am calling…`
//     —— 帖子 id 的结尾正好是 `null`，紧跟一个字母（#1473 扩源后第一次出现）
//   · `…the so-called “Infinity” sculpture that stands…`
//     —— 一条帖子正文里的英文单词
//
// 原来的写法是「正文里出现这些词就报」，于是这条闸会随着**被引用的内容**漂移：
// 谁转发一条含 "Infinity" 的帖子，它就把 master 判红。而它本来盯的是渲染器。
//
// 值的位置 = 整段就是它 / 出现在末尾 / 前面是货币或数值运算符。
// 逐条验过 18 个用例（10 条真值 + 8 条散文）：**0 判错**。
// 有意不把 `=` 和 `:` 算作值前运算符 —— 模型在散文里写
// `swap_mandate = null 无 1x 替代` 是描述字段为空，不是漏格式化的数字，
// 而「末尾的值」那条已经覆盖了真正拼在句子尾部的漏格式化。
//
// 模式写成字符串：这段代码跑在 page.evaluate 里（浏览器上下文），Node 作用域的
// 常量过不去，所以传进去再 new RegExp。
const VALUE_LEAK_PATTERNS = [
  "\\[object Object\\]",
  "^(?:undefined|NaN|[-+]?Infinity|null)(?:%| ?(?:bps|股|倍))?$",
  "(?:^|[\\s:：,，、=(（])(?:undefined|NaN|[-+]?Infinity|null)(?:%| ?(?:bps|股|倍))?[\\s.。)]*$",
  "[@$/≈]\\s*(?:undefined|NaN|[-+]?Infinity|null)(?![\\w-])",
  "[+=−-]\\s*(?:undefined|NaN|[-+]?Infinity)\\b",
];

async function testNoTabPrintsAMissingNumber(browser, base) {
  // 2026-09-11 live: 「横盘 decay ≈undefined%/月」 on the Holdings tab, because one
  // renderer guarded a field and its twin did not. Rendering every tab with the
  // numbers taken away found eleven more of the same shape the next day —
  // `浮亏 undefined% → 回本需 +undefined%`, `卖出 null 股 @ $null`, `p10 null`…
  // — none visible on real data, all one missing field away. `numText` /
  // `fmtNum` / `fmtPct` / `fmtMoney` print DASH for a missing number; a raw
  // `${field}` does not.
  for (const mode of ["null", "absent"]) {
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const page = await context.newPage();
    await stubLiveOrigin(page, { patch: (_name, json) => sparsePayload(json, mode) });
    const state = observe(page);
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    const hits = [];
    for (const tab of TABS) {
      await clickTab(page, tab);
      await waitForTab(page, tab);
      hits.push(...(await page.evaluate(patterns => {
        const out = [];
        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        let node;
        while ((node = walker.nextNode())) {
          if (node.parentElement.closest("script, style")) continue;
          const text = node.textContent.trim();
          if (patterns.some(src => new RegExp(src).test(text))) {
            const holder = node.parentElement.closest("[id]");
            out.push(`${holder ? holder.id : "?"}: ${text.slice(0, 80)}`);
          }
        }
        return out;
      }, VALUE_LEAK_PATTERNS)));
    }
    assert.deepEqual([...new Set(hits)], [],
      `a missing number was printed as text (mode=${mode}) — format it with numText/fmtNum`);
    assert.deepEqual(state.errors, [], `a renderer threw on a payload with ${mode} numbers`);
    await context.close();
  }
}

async function testALossReadsWithOneMinusOnEveryTab(browser, base) {
  // #2957: `−$7,269` sat on the float-rate card directly above `-7.27%` — the
  // amount through `fmtMoney` (U+2212), the rate through `toFixed` (ASCII
  // hyphen). A reader takes two glyphs for two kinds of number. The fix gave
  // the sign one owner (`MINUS` / `fixed` in dashboard.core.js); this is what
  // keeps the next formatter written in place from forking it again.
  //
  // Measured where a number is the whole cell: a KPI value, a table cell, a
  // chip. A sentence is not judged — rationale, guardrail and narrative lines
  // arrive in the payload as their producer wrote them, hyphens included, and
  // a gate over quoted prose goes red on what somebody said, not on what the
  // page formatted (the lesson VALUE_LEAK_PATTERNS records above).
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  await stubLiveOrigin(page);
  const state = observe(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  const scan = () => page.evaluate(() => {
    const NUMBER = /^-(?:HK\$|[$¥])?[\d.,]+\s*(?:%|pp|bps|k|×|x|σ|倍|股)?$|^(?:HK)?[$¥]-[\d.]/;
    const out = { hits: [], signed: 0 };
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      if (node.parentElement.closest("script, style, noscript")) continue;
      const text = node.textContent.trim();
      if (/^−(?:HK\$|[$¥])?[\d.]/.test(text)) out.signed += 1;
      if (!NUMBER.test(text)) continue;
      const holder = node.parentElement.closest("[id]");
      out.hits.push(`${holder ? holder.id : "?"}: ${text.slice(0, 40)}`);
    }
    return out;
  });
  const hits = [];
  let signed = 0;
  for (const tab of ["hero", ...TABS]) {
    if (tab !== "hero") {
      await clickTab(page, tab);
      await waitForTab(page, tab);
    }
    // Rows that open on a tap and cards that fold are the page too.
    await page.evaluate(() => {
      document.querySelectorAll("details").forEach(d => { d.open = true; });
      document.querySelectorAll('tr.book-row[data-open="0"]').forEach(row => row.click());
    });
    const found = await scan();
    hits.push(...found.hits.map(hit => `${tab} · ${hit}`));
    signed += found.signed;
  }
  assert.deepEqual([...new Set(hits)], [],
    "a negative number was printed with an ASCII hyphen — format it with fixed/numText/fmtPct/fmtMoney");
  // Vacuous on a book with no losses, so say so instead of passing.
  assert(signed > 0, "no cell on any tab printed a negative number; the payload cannot exercise this contract");
  assert.deepEqual(state.errors, [], "a renderer threw while every tab was walked");
  await context.close();
}

// 验证台账（Reflect）。这张卡的可读性就是它的全部价值：判定分三种、样本/来源
// 各一行、每节 6–9 个数字行、最后一段读数。原来的独立页把这些压进一张
// markdown 表，所以这里断言的是**结构**——判定可见、tone 正确、读数里没有
// markdown 的星号漏出来（那正是搬到看板时最容易炸的地方）、窄屏不横滚。
async function testTheValidationLedgerRendersItsVerdictsAndFitsAPhone(browser, base) {
  const payload = {
    schema_version: 1,
    generated_at: "2026-09-12T00:00:00Z",
    sections: [
      {
        title: "杠杆刻度盘（生产 tier 映射）",
        verdict: "🔴 未通过", verdict_key: "failed", tone: "bad",
        sample: "1370 根日线 · 2021-01-04 → 2026-07-31",
        source: "run card `regime_dial_validation-20260802-896b2145`",
        reading: "观测到的改善比随机重排同一条敞口路径的中位数还差（10.2%）。"
          + "p = 0.925 是未能拒绝原假设，不是证伪。",
        rows: [
          { label: "样本内改善（对比一直 2x）", value: "-91.6% vs -95.5%，即 +3.9pp" },
          { label: "置换检验 p 值（回撤 / 收益）", value: "0.925 / 0.970" },
        ],
      },
      {
        title: "截面因子（预注册）",
        verdict: "⏳ 尚未到期", verdict_key: "pending", tone: "wait",
        sample: "预注册于 2026-08-16",
        source: "`assets/data/cross_sectional_factor.json`",
        reading: "这不是一条没通过的检验，是还没到期。",
        rows: [{ label: "`registered_at`", value: "0 / 需要 20 · ⚪ 未达标" }],
      },
    ],
  };

  for (const [label, width] of [["desktop", 1280], ["mobile", 390]]) {
    const context = await browser.newContext({ viewport: { width, height: 844 } });
    const page = await context.newPage();
    const state = observe(page);
    await stubLiveOrigin(page, {
      patch: (name, json) => (name === "evidence.json" ? payload : null),
    });
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    await clickTab(page, "reflect");
    await waitForTab(page, "reflect");

    await page.locator('[aria-controls="ledger-card"]').click();
    const seen = await page.evaluate(() => {
      const card = document.getElementById("ledger-card");
      if (!card) return { missing: true };
      const sections = [...card.querySelectorAll(".lg-section")];
      return {
        sections: sections.length,
        verdicts: sections.map(s => s.querySelector(".lg-verdict").textContent.trim()),
        tones: sections.map(s => s.dataset.tone),
        rows: sections.map(s => s.querySelectorAll(".lg-row").length),
        // 读数里不许出现 markdown 的强调标记 —— 看板把文本当文本印。
        stars: (card.innerText.match(/\*\*/g) || []).length,
        codeSpans: card.querySelectorAll(".lg-reading code, .lg-row code").length,
        sampleShown: !!card.querySelector(".lg-metabar"),
        overflow: card.scrollWidth - card.clientWidth,
        pageOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        height: Math.round(card.getBoundingClientRect().height),
      };
    });

    assert(!seen.missing, `${label}: the ledger card is not in the Reflect panel`);
    assert.equal(seen.sections, 2, `${label}: the ledger dropped a section`);
    // The producer writes 🔴/⏳; the page draws the tone as the row dot and
    // keeps the words (design system §4.4).
    assert.deepEqual(seen.verdicts, ["未通过", "尚未到期"],
      `${label}: the verdict is not stated on the section, or a coloured emoji leaked into it`);
    assert.deepEqual(seen.tones, ["bad", "wait"],
      `${label}: the verdict tone is not carried through — a failed test and a
       not-yet-due one would paint the same`);
    assert.deepEqual(seen.rows, [2, 1], `${label}: the numbers are missing`);
    assert.equal(seen.stars, 0,
      `${label}: markdown emphasis leaked into the card — the reading prints literal asterisks`);
    assert(seen.codeSpans >= 1, `${label}: identifiers lost their monospace span`);
    assert(seen.sampleShown, `${label}: the section printed no sample/source line`);
    assert.equal(seen.overflow, 0, `${label}: the ledger card scrolls sideways`);
    assert.equal(seen.pageOverflow, 0, `${label}: the ledger widened the page`);
    assert.deepEqual(state.errors, [], `${label}: a ledger renderer threw`);
    await context.close();
  }
}

// 搜索可见性的独立小卡（Overview）。它原本是数据健康卡里的一条 meta，那条 bit
// 在窄屏上固定 428px 宽 —— 比容器还宽，占满一整行，把卡顶高。抽出来之后判据是
// **一个数字一格，换行交给 grid**，所以这里量的是格数与溢出，不是某段文字。
// Every row inside an Add Campaign panel starts on the same line.
//
// `.add-campaign-leg` (Holdings) and `.campaign-market` (its run-card evidence)
// are the same inset panel, and each row type wrote its own horizontal padding:
// the header 11px, the run-card horizon rows 10px, and the collapsed fold — a
// `<summary>` styled 600 lines away with the rest of the fold — 0. So the
// one-line 「全部 N 只同态」 summary sat flush against the panel's border while
// the header directly above it was indented, which is the left edge kcn saw on
// the Holdings 量化 × 信息 card.
//
// Measured rather than read off the sheet: the offending declaration was valid
// CSS in a rule that never mentions the panel, so only the rendered result
// says whether a row is on the line. Both fold states, because the rows under
// the summary only exist when it is open.
async function testEveryAddCampaignRowStartsOnTheSameLine(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "drill");
  await page.locator("#changes > summary").click();
  await page.waitForSelector(".add-campaign-leg", { timeout: 10000 });

  const measure = () => page.evaluate(() => {
    const inset = (el, origin) => {
      const cs = getComputedStyle(el), r = el.getBoundingClientRect();
      return +(r.left + (parseFloat(cs.borderLeftWidth) || 0)
        + (parseFloat(cs.paddingLeft) || 0) - origin).toFixed(1);
    };
    // Every element that paints a row's text directly in the panel. Listed by
    // role, not by class, so a row type added later is measured too.
    const ROWS = ":scope > h4, :scope > .add-campaign-row, :scope > .campaign-horizon,"
      + " :scope > .empty-state, :scope > .campaign-fold > summary,"
      + " :scope > .campaign-fold > .add-campaign-row";
    return [...document.querySelectorAll(".add-campaign-leg, .campaign-market")].map(panel => {
      const ps = getComputedStyle(panel), pr = panel.getBoundingClientRect();
      const origin = pr.left + (parseFloat(ps.borderLeftWidth) || 0)
        + (parseFloat(ps.paddingLeft) || 0);
      const rows = [...panel.querySelectorAll(ROWS)]
        .filter(el => getComputedStyle(el).display !== "none"
          && el.getBoundingClientRect().width > 10)
        .map(el => ({
          what: el.tagName.toLowerCase()
            + (el.className ? "." + String(el.className).split(/\s+/)[0] : ""),
          inset: inset(el, origin),
        }));
      return { panel: String(panel.className).split(/\s+/)[0], rows };
    }).filter(p => p.rows.length > 1);
  });

  const check = async label => {
    const panels = await measure();
    assert.ok(panels.length, `${label}: no Add Campaign panel had rows to measure`);
    for (const panel of panels) {
      const insets = [...new Set(panel.rows.map(row => row.inset))];
      assert.equal(insets.length, 1,
        `${label}: rows in .${panel.panel} start at different left edges — `
        + panel.rows.map(row => `${row.what}=${row.inset}`).join(", "));
      assert.ok(insets[0] > 0,
        `${label}: rows in .${panel.panel} sit flush against the panel border `
        + `(inset ${insets[0]})`);
    }
  };

  await check("fold closed");
  await page.evaluate(() => document.querySelectorAll(".campaign-fold")
    .forEach(fold => { fold.open = true; }));
  await page.waitForTimeout(300);
  await check("fold open");

  await context.close();
}

async function testTheSearchVisibilityCardFitsWithoutOverflowing(browser, base) {
  for (const [label, width, expectedCols] of [["desktop", 1280, 4], ["mobile", 390, 2]]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    const state = observe(page);
    // The figures are pinned in the payload, not read from the published
    // generation: the weekly reading moves (28 天 51 → 53 on 2026-09-17) and a
    // layout check must not go red because Google counted two more impressions.
    await stubLiveOrigin(page, {
      patch: (name, json) => {
        if (name !== "overview.json" && name !== "dashboard.json") return null;
        json.crawl_visibility = {
          available: true, as_of: "2026-09-11", window_days: 7,
          impressions: 44, clicks: 0, impressions_28d: 51, position: 6.98,
          pages_with_impressions: 1, queries_reported: 5, sitemap_fetched: null, sitemap_status: "pending",
          url_count: 121,
        };
        return json;
      },
    });
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    const searchFold = page.locator("details.reading-fold:has(#search-card)");
    if (!(await searchFold.evaluate(el => el.open))) {
      await searchFold.locator("> summary").click();
    }
    await page.waitForSelector("#search-card", { timeout: 5000 });

    const seen = await page.evaluate(() => {
      const card = document.getElementById("search-card");
      const cells = [...card.querySelectorAll(".sv-cell")];
      const cols = new Set(cells.map(c => Math.round(c.getBoundingClientRect().left)));
      const meta = document.getElementById("dh-meta");
      const bits = [...document.querySelectorAll("#dh-meta .dh-meta-bit")];
      return {
        footer: card.querySelector(".sv-foot").innerText,
        cells: cells.length,
        columns: cols.size,
        texts: cells.map(c => c.innerText.replace(/\s+/g, " ").trim()),
        cellOverflow: cells.filter(c => c.scrollWidth > c.clientWidth + 1).length,
        cardOverflow: card.scrollWidth - card.clientWidth,
        cardHeight: Math.round(card.getBoundingClientRect().height),
        // 数据健康卡那一行：搜索那一段必须已经不在里面了，而且剩下的段不被切。
        metaText: meta ? meta.innerText : "",
        metaClipped: bits.filter(b => b.scrollWidth > b.clientWidth + 1).length,
        metaOverflow: meta ? meta.scrollWidth - meta.clientWidth : 0,
        pageOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      };
    });

    assert.match(seen.footer, /sitemap 待处理/);
    assert.equal(seen.cells, 4, `${label}: the card lost a figure`);
    assert.equal(seen.columns, expectedCols,
      `${label}: expected ${expectedCols} columns, found ${seen.columns}`);
    assert.deepEqual(seen.texts, [
      "曝光 · 7 天 44 28 天 51",
      "点击 · 7 天 0 没有点击",
      "有曝光的页 1 全站 121 条 URL",
      "平均排名 6.98 5 个搜索词有曝光",
    ], `${label}: the figures changed shape`);
    assert.equal(seen.cellOverflow, 0, `${label}: a cell's content overflows its box`);
    assert.equal(seen.cardOverflow, 0, `${label}: the card scrolls sideways`);
    assert(seen.cardHeight <= 300,
      `${label}: the card is ${seen.cardHeight}px — it was supposed to be a small card`);
    assert(!/搜索/.test(seen.metaText),
      `${label}: the search line is still in the data-health meta — that is the 428px box this card replaced`);
    assert.equal(seen.metaClipped, 0, `${label}: a data-health meta bit is clipped`);
    assert.equal(seen.metaOverflow, 0, `${label}: the data-health meta overflows`);
    assert.equal(seen.pageOverflow, 0, `${label}: the page scrolls sideways`);
    assert.deepEqual(state.errors, [], `${label}: a renderer threw`);
    await page.close();
  }
}

async function testAPanelSaysWhenItsDataDidNotLoad(browser, base) {
  // A detail tab needs dashboard.json (191 KB, normally from the data branch)
  // before it can paint. When that request failed the only trace was
  // `console.error`: `aria-busy` came back off and the panel kept its card
  // chrome and an empty table, which reads as "you hold nothing" rather than
  // "this did not load". Refuse the document on both origins and check the
  // panel says so — then let it through and check 重试 actually fills it.
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await stubLiveOrigin(page);
  let refuse = true;
  await page.route(/\/assets\/data\/dashboard\.json(?:\?.*)?$/, async route => {
    if (refuse) return route.abort("failed");
    const body = fs.readFileSync(path.resolve(ROOT, "assets/data/dashboard.json"), "utf8");
    await route.fulfill({
      status: 200,
      headers: {
        "content-type": "application/json; charset=utf-8",
        "access-control-allow-origin": "*",
      },
      body,
    });
  });
  await page.goto(base, { waitUntil: "domcontentloaded" });
  await waitForData(page);

  await clickTab(page, "drill");
  const panel = page.locator('.panel[data-panel="drill"]');
  const box = panel.locator(".panel-load-error");
  await box.waitFor({ state: "visible", timeout: 15000 });
  assert.equal(await panel.getAttribute("data-load-error"), "true",
    "the state the CSS selects on must be on the panel itself");
  assert.equal(await panel.getAttribute("aria-busy"), null,
    "a panel that failed is not still busy");
  const retry = box.locator("button");
  assert.equal(await retry.count(), 1, "the retry must be one real button");
  assert.equal(
    await retry.evaluate(el => el === document.activeElement ||
      el.tagName === "BUTTON" && !el.disabled),
    true, "the retry has to be reachable by keyboard");
  assert.equal(await panel.locator("#book-table tbody tr").count(), 0,
    "nothing painted, which is exactly why the message has to be there");

  refuse = false;
  await retry.click();
  await waitForTab(page, "drill");
  assert.equal(await box.count(), 0, "the message must clear once the data lands");
  assert.ok(await panel.locator("#book-table tbody tr").count() > 0,
    "retry did not actually re-fetch");
  await page.close();
}

// ── 数据健康 ─────────────────────────────────────────────────────────────
// 这块牌三层：判词 + 四个领域读数 → 定时任务监测板 → 选中后就地展开的明细。
// payload 由用例自己造（形状固定，不随当日数据时灵时不灵），量的是浏览器
// 真排出来的东西。
function dataHealthFixture(json, { stale = false, outcomes = null, preserved = null, now }) {
  json.build_status = json.build_status || {};
  if (preserved) json.build_status.previous_payload = { source: "previous.json", preserved };
  json.build_status.integrity = { error_count: 0, warn_count: 1, top: [
    { level: "WARN", code: "quote.us_stale", msg: "SKHY 报价 3 小时未更新" }] };
  // Keep real sub-source outages out of this isolated schedule scenario.
  json.build_status.files = (json.build_status.files || []).map(f => ({
    ...f, present: true, stale: false, health_state: "ok", status_reason: null, subsource_issues: [],
  }));
  json.workflow_outcomes = {
    window_hours: 36,
    counts: { success: 9, recovered: 1 },
    wechat_dropped_telegram_covered: 3,
    degraded_slots: [{ job: "港股收盘报告", slot: "2026-08-25T16:00:00+08:00", status: "recovered", reason: "数据面 push 丢了" }],
    wechat_dropped_slots: [
      { job: "港股收盘报告", slot: "2026-08-25T16:00:00+08:00" },
      { job: "盘中盯盘", slot: "2026-08-25T15:30:00+08:00" },
    ],
  };
  if (outcomes) json.workflow_outcomes = outcomes;
  const hkt = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Hong_Kong" }).format(now);
  json.cron_schedule = { date: stale ? "2026-09-20" : hkt, jobs: [
    { job: "正常任务", last_success_at: "2026-09-24T08:05:00+08:00",
      slots: [{ at: "08:00", state: "ok" }, { at: "08:30", state: "ok" }] },
    { job: "港股休市任务", slots: [{ at: "09:33", state: "closed" }, { at: "13:33", state: "closed" }] },
    { job: "静默任务", slots: [{ at: "10:33", state: "quiet" }] },
    { job: "尚未到期任务", slots: [{ at: "23:50", state: "upcoming" }] },
    { job: "需关注任务", slots: [{ at: "09:00", state: "degraded",
      note: { disposition: "watch", text: "已送达，但发布延迟" } }] },
    { job: "失败任务", slots: [{ at: "10:00", state: "failed",
      note: { disposition: "needs_action", text: "成品没有送达" } }] },
    { job: "状态未知的很长很长很长很长很长很长很长的任务名称 with-an-english-suffix",
      slots: [{ at: "12:00", state: "unknown" }] },
    { job: "Memory Dreaming Promotion", unmonitored: true, slots: [{ at: "03:00", state: "unmonitored",
      note: { disposition: "normal", text: "这个 job 没有 harness，账本本来就看不到它的记录，不代表没跑" } }] },
  ] };
  return json;
}

async function openDataHealth(browser, base, width, options = {}) {
  const context = await browser.newContext({ viewport: { width, height: 900 },
    isMobile: width < 768, hasTouch: width < 768 });
  const page = await context.newPage();
  const state = observe(page);
  const now = new Date("2026-12-04T23:59:00+08:00");
  await page.clock.setFixedTime(now);
  await stubLiveOrigin(page, { patch: (name, json) =>
    (name === "overview.json" || name === "dashboard.json") ? dataHealthFixture(json, { ...options, now }) : null });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  const healthFold = page.locator("details.reading-fold:has(#data-health)");
  if (!(await healthFold.evaluate(el => el.open))) {
    await healthFold.locator("> summary").click();
  }
  await page.waitForSelector("#data-health:not(.is-pending)", { timeout: 5000 });
  return { context, page, state };
}

async function testHealthFoldAutoExpandsOnlyOnWarnOrBad(browser, base) {
  const probe = async (mode) => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const page = await context.newPage();
    const now = new Date("2026-12-04T23:59:00+08:00");
    await page.clock.setFixedTime(now);
    const hkt = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Hong_Kong" }).format(now);
    await stubLiveOrigin(page, { patch: (name, json) => {
      if (name !== "overview.json" && name !== "dashboard.json") return null;
      if (mode === "bad") return dataHealthFixture(json, { now });
      json.build_status = json.build_status || {};
      json.build_status.files = (json.build_status.files || []).map(f => ({
        ...f, present: true, stale: false, health_state: "ok", status_reason: null, subsource_issues: [],
      }));
      json.build_status.integrity = mode === "warn"
        ? { error_count: 0, warn_count: 1, top: [{ level: "WARN", code: "quote.us_stale", msg: "报价稍旧" }] }
        : { error_count: 0, warn_count: 0, top: [] };
      json.workflow_outcomes = {
        window_hours: 36, counts: { success: 12 }, due_no_record: 0, no_record_slots: [], degraded_slots: [],
      };
      json.cron_schedule = { date: hkt, jobs: [
        { job: "正常任务", last_success_at: "2026-12-04T08:05:00+08:00",
          slots: [{ at: "08:00", state: "ok" }] },
      ] };
      return json;
    } });
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    const fold = page.locator("details.reading-fold:has(#data-health)");
    const initial = await page.evaluate(() => {
      const f = document.querySelector("details.reading-fold:has(#data-health)");
      const card = document.getElementById("data-health");
      const ops = f?.querySelector(".hero-ops-group");
      return {
        open: !!f?.open,
        tone: card?.dataset.tone || "",
        pending: !!ops?.classList.contains("is-pending"),
        summary: (document.getElementById("health-summary")?.textContent || "").trim(),
      };
    });
    if (initial.open) {
      await fold.locator("> summary").click();
    }
    const afterToggle = await fold.evaluate(el => el.open);
    await context.close();
    return { initial, afterToggle };
  };

  // All-clear: stays collapsed on initial load.
  const ok = await probe("ok");
  assert.equal(ok.initial.open, false, `ok health should stay collapsed: ${JSON.stringify(ok)}`);
  assert.match(ok.initial.summary, /一切正常/);

  // Warning: auto-expands and hydrates on load, still manually collapsible.
  const warn = await probe("warn");
  assert.equal(warn.initial.open, true, `warn health should auto-expand: ${JSON.stringify(warn)}`);
  assert.equal(warn.initial.tone, "warn");
  assert.equal(warn.initial.pending, false);
  assert.equal(warn.afterToggle, false, "user must be able to collapse auto-opened warn fold");

  // Bad: auto-expands and hydrates on load, still manually collapsible.
  const bad = await probe("bad");
  assert.equal(bad.initial.open, true, `bad health should auto-expand: ${JSON.stringify(bad)}`);
  assert.equal(bad.initial.tone, "bad");
  assert.equal(bad.initial.pending, false);
  assert.equal(bad.afterToggle, false, "user must be able to collapse auto-opened bad fold");
}

// 没有一样东西伸出卡片的内容边：不横滚、不被切、不贴边。
function dataHealthEdges() {
  const card = document.getElementById("data-health");
  const box = card.getBoundingClientRect();
  const style = getComputedStyle(card);
  const left = box.left + parseFloat(style.paddingLeft) - 0.5;
  const right = box.right - parseFloat(style.paddingRight) + 0.5;
  const shown = el => el.getClientRects().length && getComputedStyle(el).visibility !== "hidden";
  return {
    overflow: card.scrollWidth - card.clientWidth,
    page: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    outside: [...card.querySelectorAll("*")].filter(shown).filter(el => {
      const r = el.getBoundingClientRect();
      return r.width && (r.left < left || r.right > right);
    }).map(el => `${el.tagName}.${el.className}`).slice(0, 5),
    clipped: [...card.querySelectorAll("*")].filter(shown).filter(el =>
      el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0
      && getComputedStyle(el).textOverflow !== "ellipsis"
      && getComputedStyle(el).webkitLineClamp === "none").map(el => el.className).slice(0, 5),
  };
}

// #2609：排程契约读不到时「到期无记录」没算出来（发布端写 null），卡片曾照印
// 「全部按时送达 · 正常」；算出来是 0 才是按时。
async function testUncountedDueSlotsAreNotAllDelivered(browser, base) {
  const cellOf = async dueNoRecord => {
    const { context, page } = await openDataHealth(browser, base, 1280, { outcomes: {
      window_hours: 36, counts: { success: 12 }, due_no_record: dueNoRecord, no_record_slots: [] } });
    const cell = await page.evaluate(() => {
      const el = document.querySelector('#dh-cells .dh-cell[data-key="delivery"]');
      return { tone: el.dataset.tone, note: el.querySelector(".dh-cell-note").textContent.trim() };
    });
    await context.close();
    return cell;
  };
  const uncounted = await cellOf(null);
  assert.equal(uncounted.tone, "warn");
  assert.ok(!uncounted.note.includes("全部按时送达") && uncounted.note.includes("未核对"), uncounted.note);
  assert.deepEqual(await cellOf(0), { tone: "ok", note: "全部按时送达" });
}

// #3071：投递读数整块抄自上一代（preserved 点名 workflow_outcomes）时，抄来的
// 「1/1 送达 · 全部按时送达」曾照印成正常；现在说明来源并降成观察，页脚同样标出。
async function testACopiedDeliveryReadingSaysSo(browser, base) {
  const { context, page } = await openDataHealth(browser, base, 1280, {
    preserved: ["workflow_outcomes"],
    outcomes: { window_hours: 36, counts: { success: 1 }, due_no_record: 0, no_record_slots: [],
      generated_at: "2026-10-18T14:40:04+08:00" } });
  const seen = await page.evaluate(() => {
    const el = document.querySelector('#dh-cells .dh-cell[data-key="delivery"]');
    return { tone: el.dataset.tone, note: el.querySelector(".dh-cell-note").textContent.trim(),
      footer: document.getElementById("build-status").textContent };
  });
  assert.equal(seen.tone, "warn");
  assert.ok(seen.note.includes("来自上一次发布") && seen.note.includes("14:40 HKT")
    && !seen.note.includes("全部按时送达"), seen.note);
  assert.ok(seen.footer.includes("报告状态沿用上次发布结果"), seen.footer);
  await context.close();
}

// #2056：artifact_only（产物在、投递未确认）曾整类掉出分母，1 成功 + 2 未确认
// 印成「1/1 送达 · 全部按时送达 · 正常」，同页页脚却是黄点。
async function testUnconfirmedDeliveryIsNotAllDelivered(browser, base) {
  const { context, page } = await openDataHealth(browser, base, 1280, { outcomes: {
    window_hours: 36,
    counts: { success: 1, artifact_only: 2, no_change: 4, skipped: 1 },
    degraded_slots: [
      { job: "盘中盯盘", slot: "2026-09-27T10:30:00+08:00", status: "artifact_only" },
      { job: "盘中盯盘", slot: "2026-09-27T11:30:00+08:00", status: "artifact_only" }],
  } });
  const cell = await page.evaluate(() => {
    const el = document.querySelector('#dh-cells .dh-cell[data-key="delivery"]');
    const text = sel => el.querySelector(sel).textContent.replace(/\s+/g, " ").trim();
    return { tone: el.dataset.tone, value: text(".dh-cell-value"), note: text(".dh-cell-note") };
  });
  assert.equal(cell.value, "1/3送达", "unconfirmed slots belong in the denominator; no_change/skipped do not");
  assert.equal(cell.tone, "warn");
  assert.ok(!cell.note.includes("全部按时送达"), cell.note);
  assert.ok(cell.note.includes("盘中盯盘") && cell.note.includes("投递未确认"), cell.note);
  await page.locator('#dh-cells .dh-cell[data-key="delivery"]').click();
  const panel = await page.locator("#dh-panel-delivery").textContent();
  assert.ok(panel.includes("仅存档"), "the named rows list the unconfirmed slots");
  await context.close();
}

async function testIndependentProductEvidenceInDeliveryPanel(browser, base) {
  const { context, page } = await openDataHealth(browser, base, 1280, { outcomes: {
    window_hours: 36, counts: { degraded: 1, artifact_only: 1, recovered: 1 }, due_no_record: 0,
    product_evidence: {
      primary_delivery: { wechat: 1, telegram: 1, any_channel: 1, both: 1, neither: 1, unknown: 1 },
      judgment: { valid: 2, flagged: 0, unavailable: 1, unknown: 0 },
      actionable: { changed: 1, unchanged: 0, unknown: 2 },
    },
  } });
  try {
    const cell = page.locator('#dh-cells .dh-cell[data-key="delivery"]');
    assert.equal((await cell.locator(".dh-cell-value").textContent()).trim(), "1/3主投送达");
    await cell.click();
    const panel = page.locator("#dh-panel-delivery");
    const text = await panel.textContent();
    assert.ok(text.includes("主渠道送达") && text.includes("双渠道 1"));
    assert.ok(text.includes("有效判断") && text.includes("通过 2"));
    assert.ok(text.includes("可执行变化") && text.includes("未核 2"));
  } finally {
    await context.close();
  }
}

async function testCrashedCollectionFallbackNeedsAttention(browser, base) {
  const { context, page } = await openDataHealth(browser, base, 1280, { outcomes: {
    window_hours: 36, counts: { degraded: 1 }, fallback_only: 1, due_no_record: 0,
    degraded_slots: [{ job: "盘中盯盘", slot: "2026-10-20T10:00:00+08:00",
      status: "degraded", fallback_only: true, reason: "采集崩了，兜底卡代替" }],
  } });
  const cell = page.locator('#dh-cells .dh-cell[data-key="delivery"]');
  assert.equal(await cell.getAttribute("data-tone"), "bad");
  assert.equal((await cell.locator(".dh-cell-value").textContent()).trim(), "0/1送达");
  const text = await cell.textContent();
  assert.ok(text.includes("采集崩了，兜底卡代替") && !text.includes("报告已送达"), text);
  assert.ok((await page.locator("#dh-title").textContent()).includes("需处理"));
  await context.close();
}

// #2058：降级台账是终身、按条数轮换的事故史。页脚那一位曾把 5~26 天前的旧行
// 全部加起来印「24 次降级记录」、黄点永远灭不掉；现在只数与成品同窗的那几条。
async function testFooterDegradationsCountOnlyTheWindow(browser, base) {
  const at = "2026-09-27T16:00:00+00:00";
  const ago = hours => new Date(Date.parse(at) - hours * 3.6e6).toISOString();
  const footer = async degradations => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const page = await context.newPage();
    await stubLiveOrigin(page, { patch: (name, json) => {
      if (name !== "overview.json" && name !== "dashboard.json") return null;
      json.build_status = { ...(json.build_status || {}), generated_at: at, stale_files: [],
        integrity: { error_count: 0, warn_count: 0, top: [] },
        files: (json.build_status && json.build_status.files || []).map(f => ({ ...f, present: true, stale: false })) };
      json.workflow_outcomes = { window_hours: 36, counts: { success: 3 }, degradations };
      return json;
    } });
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    const seen = await page.evaluate(() => {
      const el = document.getElementById("build-status");
      return { tone: el.querySelector(".bs-dot").dataset.tone,
               label: el.querySelector(".bs-label").textContent, title: el.title };
    });
    await context.close();
    return seen;
  };
  const old = { kind: "sector_scan_missing", detail: "x", count: 8, first_at: ago(24 * 9), last_at: ago(24 * 5) };
  const quiet = await footer([old]);
  assert.equal(quiet.tone, "ok", `five-day-old degradations must not light the dot: ${quiet.label}`);
  assert.ok(!quiet.label.includes("降级记录"), quiet.label);
  assert.ok(quiet.title.includes("sector_scan_missing: 累计 8 次 · 最后 5 天前"), "history stays readable in the tooltip");
  const recent = await footer([old, { kind: "heartbeat_bridge_failed", detail: "y", count: 2,
    first_at: ago(3), last_at: ago(2), hits: [ago(3), ago(2)], hits_incomplete: false }]);
  assert.equal(recent.tone, "warn");
  assert.ok(recent.label.includes("36h 内 2 次降级记录"), recent.label);
  const aggregated = await footer([{ kind: "legacy_fold", count: 15,
    first_at: ago(24 * 20), last_at: ago(2), hits: [ago(24 * 20), ago(2)], hits_incomplete: true }]);
  assert.ok(aggregated.label.includes("36h 内 至少 1 次降级记录"), aggregated.label);
  assert.ok(!aggregated.label.includes("15 次降级记录"), aggregated.label);
  assert.ok(aggregated.title.includes("累计 15 次"), aggregated.title);
}

async function testDataHealthAnswersIsAnythingWrongAtEveryWidth(browser, base) {
  for (const width of [390, 1280]) {
    const { context, page, state } = await openDataHealth(browser, base, width);
    const seen = await page.evaluate(() => {
      const card = document.getElementById("data-health");
      const text = el => (el ? el.textContent.replace(/\s+/g, " ").trim() : "");
      const dot = el => getComputedStyle(el, "::before");
      const rows = [...card.querySelectorAll(".dh-job")];
      const sum = text(document.getElementById("dh-board-sum"));
      return {
        verdict: text(document.getElementById("dh-title")),
        meta: text(document.getElementById("dh-meta")),
        cells: [...card.querySelectorAll(".dh-cell")].map(c => ({ key: c.dataset.key, tag: c.tagName,
          label: text(c.querySelector(".dh-cell-label")), state: text(c.querySelector(".dh-state")),
          value: text(c.querySelector(".dh-cell-value")), note: text(c.querySelector(".dh-cell-note")),
          expanded: c.getAttribute("aria-expanded") })),
        todo: [...card.querySelectorAll("#dh-todo .dh-item")].map(r => ({
          name: text(r.querySelector(".dh-item-name")), why: text(r.querySelector(".dh-item-detail")),
          next: text(r.querySelector(".dh-item-next")), shown: r.getBoundingClientRect().height > 0 })),
        rows: rows.map(r => ({ job: r.dataset.job, tone: r.dataset.tone,
          state: text(r.querySelector(".dh-job-row > .dh-state")),
          last: text(r.querySelector(".dh-job-last")),
          slots: r.querySelectorAll(".dh-slots i").length,
          height: Math.round(r.querySelector(".dh-job-row").getBoundingClientRect().height),
          sameLine: r.querySelector(".dh-job-row > .dh-state").getBoundingClientRect().top
            < r.querySelector(".dh-job-name").getBoundingClientRect().bottom })),
        okDot: dot(card.querySelector(".dh-job[data-tone='ok'] .dh-state")).backgroundColor,
        pendingDot: dot(card.querySelector(".dh-job[data-tone='pending'] .dh-state")).backgroundColor,
        total: Number((sum.match(/(\d+) 槽/) || [])[1]),
        parts: [...sum.matchAll(/(\d+) (落地|兜底|降级|没落地|进行中|待跑|账本看不到|休市跳过|无变化·静默|未知)/g)]
          .reduce((a, m) => a + Number(m[1]), 0),
        caption: text(document.getElementById("dh-caption")),
      };
    });
    const label = `${width}px`;
    // 一件事一处说：一个任务没落地是「需处理」，但页面上的数字仍然可用（#1270）。
    assert.match(seen.verdict, /^1 项需处理 · \d+ 项观察$/, `${label}: verdict ${seen.verdict}`);
    assert(seen.meta.startsWith("页面数字可用"), `${label}: a failed task moved the trust line: ${seen.meta}`);
    assert(/微信未送达 3 档/.test(seen.meta), `${label}: the WeChat drop count is gone: ${seen.meta}`);
    assert.deepEqual(seen.cells.map(c => c.key), ["files", "integrity", "delivery", "cron"]);
    assert.deepEqual(seen.cells.map(c => c.tag), ["BUTTON", "BUTTON", "BUTTON", "DIV"]);
    assert.equal(seen.cells.find(c => c.key === "cron").value, "4/6落地", "holiday skips must leave the due denominator; quiet slots are landed");
    assert(seen.cells.every(c => c.state && c.value && c.note), `${label}: a reading lacks its state: ${JSON.stringify(seen.cells)}`);
    const delivery = seen.cells.find(c => c.key === "delivery");
    assert.equal(delivery.state, "观察", `${label}: a recovered slot is watch-only`);
    assert(/港股收盘报告 恢复/.test(delivery.note), `${label}: the recovered slot is not named: ${delivery.note}`);
    assert(delivery.note.includes("数据面 push 丢了"), `${label}: degradation reason is hidden: ${delivery.note}`);
    assert.equal(seen.cells.find(c => c.key === "cron").state, "需处理");
    // 需处理不藏在点击后面；watch 级的槽不混进来。
    assert.deepEqual(seen.todo.map(t => t.name), ["失败任务"], `${label}: ${JSON.stringify(seen.todo)}`);
    assert(seen.todo[0].shown && seen.todo[0].why.includes("成品没有送达"));
    assert.match(seen.todo[0].next, /宿主机 memory\/\.tmp\/workflow-outcomes\.json/);
    // 每个任务一行、自己的状态；有事的在上，安静的按时刻表原序。
    assert.deepEqual(seen.rows.map(r => r.tone), ["bad", "warn", "stale", "idle", "idle", "ok", "ok", "pending"],
      `${label}: row order ${JSON.stringify(seen.rows.map(r => r.job))}`);
    assert.deepEqual(seen.rows.map(r => r.state), ["需处理", "观察", "状态未知", "休市跳过", "账本看不到", "正常", "正常", "待跑"]);
    assert.deepEqual(seen.rows.map(r => r.slots), [1, 1, 1, 2, 1, 2, 1, 1], `${label}: a row lost its slots`);
    assert(seen.rows.every(r => r.last), `${label}: a row has no last-success reading`);
    assert(seen.rows.every(r => r.sameLine), `${label}: a status fell onto its own line`);
    assert(seen.rows.every(r => r.height >= 44), `${label}: a row is below a thumb-sized target`);
    // #1816：健康永远不长得像「还没到点」。
    assert.notEqual(seen.okDot, seen.pendingDot, `${label}: a healthy row reads like a not-yet-due one`);
    assert.equal(seen.parts, seen.total, `${label}: the slot breakdown does not add up to its total`);
    ["需处理", "观察", "暂不处理"].forEach(word => assert(seen.caption.includes(word),
      `${label}: the disposition legend does not explain ${word}`));
    const edges = await page.evaluate(dataHealthEdges);
    assert.deepEqual(edges, { overflow: 0, page: 0, outside: [], clipped: [] }, `${label}: ${JSON.stringify(edges)}`);
    assert.deepEqual(state.errors, [], `${label}: a renderer threw`);
    await context.close();
  }
}

async function testDataHealthDrillsDownWhereYouTapAndSurvivesARefresh(browser, base) {
  for (const width of [390, 1280]) {
    const { context, page, state } = await openDataHealth(browser, base, width);
    const label = `${width}px`;
    // 一个任务：键盘就能打开，明细就地摊开，带原始字段与来源。
    const job = page.locator(".dh-job[data-job='失败任务']");
    const row = job.locator(".dh-job-row");
    await row.focus();
    await page.keyboard.press("Enter");
    assert.equal(await row.getAttribute("aria-expanded"), "true", `${label}: Enter did not open the row`);
    const detail = job.locator(".dh-job-detail");
    assert(await detail.isVisible(), `${label}: the row's detail stayed hidden`);
    assert.match(await detail.innerText(), /10:00[\s\S]*未送达[\s\S]*成品没有送达/);
    assert.match(await detail.innerText(), /last_success_at:[\s\S]*schedule\.date:/);
    assert.equal(await detail.locator("a").count(), 1, `${label}: the detail has no source artifact`);

    // 一个领域：像 tab，一次只开一个，再按一次收起。
    await page.click("button.dh-cell[data-key='files']");
    const panels = () => page.evaluate(() => [...document.querySelectorAll(".dh-panel")]
      .filter(p => !p.hidden).map(p => p.id));
    assert.deepEqual(await panels(), ["dh-panel-files"]);
    const files = await page.evaluate(() => ({
      rows: document.querySelectorAll("#dh-panel-files .dh-item").length,
      expected: document.querySelectorAll("#dh-panel-files .dh-state").length,
      below: document.getElementById("dh-panel-files").getBoundingClientRect().top
        >= document.getElementById("dh-cells").getBoundingClientRect().bottom - 1,
    }));
    assert(files.rows > 0 && files.rows === files.expected, `${label}: the file ledger is empty or stateless`);
    assert(files.below, `${label}: the ledger does not open under the readings`);
    await page.click("button.dh-cell[data-key='integrity']");
    assert.deepEqual(await panels(), ["dh-panel-integrity"], `${label}: two ledgers are open at once`);
    assert.match(await page.locator("#dh-panel-integrity").innerText(), /SKHY 报价 3 小时未更新/);
    const edges = await page.evaluate(dataHealthEdges);
    assert.deepEqual(edges, { overflow: 0, page: 0, outside: [], clipped: [] }, `${label} open: ${JSON.stringify(edges)}`);

    // 刷新是每几分钟一次的事：读者刚打开的东西不能被合回去。
    await page.clock.setFixedTime(new Date("2026-12-05T00:01:00+08:00"));
    await page.evaluate(() => renderDataHealth());
    assert.deepEqual(await panels(), ["dh-panel-integrity"], `${label}: a refresh closed the ledger`);
    assert.equal(await page.locator(".dh-job").first().getAttribute("data-job"), "正常任务",
      `${label}: a stale timetable should return to its original order`);
    assert.equal(await row.getAttribute("aria-expanded"), "true",
      `${label}: a refresh closed the open row`);
    await page.click("button.dh-cell[data-key='integrity']");
    assert.deepEqual(await panels(), [], `${label}: pressing the open reading again did not close it`);
    assert.deepEqual(state.errors, []);
    await context.close();
  }
}

async function testAnOldScheduleIsOneWatchItemNotOnePerJob(browser, base) {
  const { context, page } = await openDataHealth(browser, base, 390, { stale: true });
  const seen = await page.evaluate(() => ({
    verdict: document.getElementById("dh-title").textContent.trim(),
    states: [...document.querySelectorAll(".dh-job-row > .dh-state")].map(el => el.textContent.trim()),
    sum: document.getElementById("dh-board-sum").textContent,
    todo: document.querySelectorAll("#dh-todo .dh-item").length,
  }));
  assert(seen.states.every(s => s === "过期"), `stale schedule rows: ${seen.states}`);
  assert(/时刻表停在 2026-09-20/.test(seen.sum), seen.sum);
  // 旧时刻表上的「失败」不是今天的待办；它和其它观察项合起来也只算一件。
  assert.equal(seen.todo, 0);
  assert.equal(seen.verdict, "3 项观察中", seen.verdict);
  await page.evaluate(() => {
    DATA.build_status.files.push({ name: "us_news_digest.json", present: true, stale: true,
      health_state: "stale", freshness_mode: "scheduled_fire", deadline_at: "2026-12-03T20:00:00Z",
      subsource_issues: ["摘要未更新（MiniMax 额度不足）"] });
    renderDataHealth();
  });
  assert.match(await page.locator("#dh-todo").textContent(), /应于.*前刷新.*MiniMax 额度不足/);
  await context.close();
}

async function testMoversSayWhichSessionTheyAreFrom(browser, base) {
  // 「今日异动」印的是 portfolio.json 里的 today_change_pct，也就是最近一次
  // 报价的涨跌。周末打开面板，那是周五的数字，却顶着「今日」；周一开盘前同样。
  // 一周里大约三分之一的时间这两个字是错的。同一张牌下面十行的 catalyst 块
  // 早就拒绝用浏览器的「今天」（它从 last_updated 取日期），这里是同一条拒绝。
  for (const [label, lastUpdated, generatedAt, expected] of [
    ["weekend", "2026/09/05 04:03 HKT", "2026-09-06T16:40:05Z", "异动 · 最近收盘"],
    ["live session", "2026/09/04 16:10 HKT", "2026-09-04T08:15:00Z", "今日异动"],
  ]) {
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const page = await context.newPage();
    await stubLiveOrigin(page, {
      patch: (name, json) => {
        if (name !== "overview.json" && name !== "dashboard.json") return null;
        json.last_updated = lastUpdated;
        json.generated_at = generatedAt;
        json.today_movers = [
          { ticker: "SKHY", name: "SK", region: "us", today_change_pct: 8.14, current_price: 177 },
          { ticker: "07226", name: "XL", region: "hk", today_change_pct: 4.4, current_price: 3.18 },
        ];
        return json;
      },
    });
    const state = observe(page);
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);

    const head = page.locator(".hl-mv-head");
    await head.waitFor({ state: "visible" });
    assert.equal((await head.innerText()).trim(), expected,
      `${label}: the movers card claims the wrong session`);

    const aria = await page.locator(".hl-movers").getAttribute("aria-label");
    assert(aria && aria.startsWith(expected),
      `${label}: the screen-reader label still says something else: ${aria}`);
    // #2076: one today_change_pct, one string — the strip printed 4.4 as
    // "+4.4%" while the Drill movers card and the book printed "+4.40%".
    assert.deepEqual(await page.locator(".hl-mv-p").allInnerTexts(), ["+8.14%", "+4.40%"],
      `${label}: the movers strip must use the site's one percentage format`);
    assert(aria.includes("07226 +4.40%"), `${label}: ${aria}`);

    assert.deepEqual(state.failures, []);
    assert.deepEqual(state.errors, []);
    await context.close();
  }
}

// 手机上打开一个「有 sidecar 的 tab」，那份 sidecar 必须真的落到卡上。
//
// 实测的坏法：mobile 的 tab 切换走 pager 滚动，activateTabData 的 promise 常
// 常在 pager 还没停稳时兑现 ⇒ `currentTab() !== t` ⇒ 整个 .then 直接 return，
// 于是抓回来的 sidecar 从来没被写进 DATA。之后每次再进这个 tab 都走「什么都
// 不缺」的快路径（sidecar 确实 ready 了），而那条路径也不写 DATA —— 于是那张
// 卡在这一整个会话里都是空的，只有整页刷新能救。桌面宽度不复现（没有 pager）。
// 辩论留痕：一场辩论一行，点开看全文。
//
// 2026-09-09 实测线上 390px：30 场辩论的全文一次全摊开 = **8908px** 的一块，
// 自评卡整张 12287px（十四个屏幕）。一场辩论是读者心里的一个单位，所以摘要
// 行印「谁 · 哪天 · 置信度 · 决策动作」，全文在展开后一个字不改。
//
// payload 是这个用例自己造的：`decision_audit.json` 不进仓库，CI 上根本没有
// 这份文件，靠当日数据的断言在那里等于没跑。造的是**输入的形状**（多少场、
// 每场多长），量的仍然是浏览器真排出来的高度与可达性。
// Plan Timeline：先扫得动，再读得下去。
//
// 2026-09-09 实测线上 390px：15 条决策卡把 rationale 全文一次全摊开 =
// **4615px**（一条 209-369px），一张卡五个屏幕。理由的第一行往往就是那句话的
// 要点，所以是**夹**（两行 + 展开）而不是藏；卡的尾巴照例折起来。
async function testThePlanTimelineClampsItsRationales(browser, base) {
  const total = 15, head = 6;
  const long = "这条是为了让理由确实超过两行而写的长文：" + "因为".repeat(120);
  const plan = [];
  for (let i = 0; i < total; i++) {
    plan.push({
      date: "2026-09-0" + (i % 9 + 1), ticker: `T${1000 + i}`, action: "hold_and_watch",
      strategy_id: "core_position", condition: { type: "manual" }, confidence: 0.5,
      outcome: ["pending", "win", "loss", "flat", "not_triggered", "unknown", "unexpected"][i % 7], execution: "unknown",
      // 最后一条故意是短理由：短理由不该配一个什么都不展开的按钮。
      rationale: i === total - 1 ? "一句话就说完了。" : `第 ${i + 1} 条：${long}`,
    });
  }
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
  });
  const page = await context.newPage();
  await stubLiveOrigin(page, {
    patch: (name, json) => {
      // The timeline is a sidecar; recent actions still belong to the main payload.
      if (name === "dashboard.json" || name === "overview.json") {
        json.recent_decisions = plan;
        return json;
      }
      if (name !== "decision_trail.json") return null;
      json.plan_timeline = plan;
      return json;
    },
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "plan");
  await waitForTab(page, "plan");
  await page.locator("details.reading-fold:has(#plan-timeline) > summary").click();
  await page.waitForFunction(() => document.querySelectorAll("#plan-timeline .pt-row").length > 0,
    null, { timeout: 15000 })
    .catch(() => { throw new Error("the plan timeline never rendered") });

  const outcomes = await page.evaluate(() => {
    const read = selector => [...document.querySelectorAll(selector)].map(el => ({
      label: el.textContent, color: getComputedStyle(el).color,
      background: getComputedStyle(el).backgroundColor,
    }));
    // 近 5 日动作 printed the first eight of these rows a second time; it is
    // gone, and the timeline is the one place a decision's outcome is read.
    return { timeline: read("#plan-timeline .outcome"), actions: read("#plan-actions .outcome") };
  });
  assert.deepEqual(outcomes.actions, [], "the duplicate recent-actions card came back");
  const expected = ["待确认", "获益", "损失", "持平", "未触发", "不可判定", "不可判定"];
  for (const readings of [outcomes.timeline]) {
    assert.deepEqual(readings.slice(0, 7).map(x => x.label), expected);
    assert(readings[4].background !== "rgba(0, 0, 0, 0)");
    assert(readings[5].color !== readings[0].color, "unavailable must differ from pending");
  }

  const shape = await page.evaluate(() => {
    const wrap = document.getElementById("plan-timeline");
    const rows = [...wrap.querySelectorAll(".pt-row")];
    const fold = wrap.querySelector(".pt-fold");
    const collapsed = [...wrap.querySelectorAll(".pt-rationale[hidden]")];
    return {
      rows: rows.length,
      onScreen: rows.filter(row => row.getBoundingClientRect().height > 0).length,
      cardHeight: Math.round(wrap.closest(".section-group").getBoundingClientRect().height),
      rowHeights: rows.slice(0, 4).map(r => Math.round(r.getBoundingClientRect().height)),
      collapsed: collapsed.length,
      visibleRationales: collapsed.filter(el => el.getClientRects().length).length,
      expands: wrap.querySelectorAll(".pt-expand").length,
      controls: [...wrap.querySelectorAll(".pt-expand")]
        .filter(b => document.getElementById(b.getAttribute("aria-controls"))).length,
      fold: fold ? fold.textContent.trim() : null,
    };
  });
  assert.equal(shape.rows, total, `the timeline rendered ${shape.rows} of ${total} actions`);
  assert.equal(shape.onScreen, head,
    `${shape.onScreen} actions are on screen before any tap — the newest ${head} are the list`);
  assert.equal(shape.collapsed, total - 1,
    `${shape.collapsed} rationales are collapsed; the short one must not be`);
  assert.equal(shape.expands, total - 1,
    "a short rationale was given an expander that opens nothing");
  assert.equal(shape.controls, shape.expands,
    "an expander does not point at the rationale it opens");
  assert.equal(shape.visibleRationales, 0, "a closed rationale leaked text");
  assert(shape.rowHeights.every(h => h > 0 && h <= 260),
    `a collapsed row is ${shape.rowHeights.join("/")}px tall`);
  // 不夹不折是 4600px 起。这条断言是这次改动的全部理由。
  assert(shape.cardHeight <= 1600,
    `the plan timeline is ${shape.cardHeight}px on a phone — five screens of one card`);
  assert(shape.fold && shape.fold.includes(String(total - head)),
    `the tail does not say how many actions it is holding: ${shape.fold}`);

  const opened = await page.evaluate(async () => {
    const wrap = document.getElementById("plan-timeline");
    wrap.querySelector(".pt-expand").click();
    await new Promise(resolve => setTimeout(resolve, 150));
    const first = wrap.querySelector(".pt-rationale");
    return {
      collapsedLeft: wrap.querySelectorAll(".pt-rationale[hidden]").length,
      label: wrap.querySelector(".pt-expand").textContent.trim(),
      expanded: wrap.querySelector(".pt-expand").getAttribute("aria-expanded"),
      grew: first.clientHeight > 0 && first.scrollHeight <= first.clientHeight + 1,
    };
  });
  assert.equal(opened.collapsedLeft, total - 2, "expanding one rationale opened the others");
  assert.equal(opened.expanded, "true", "the expander did not report itself as open");
  assert(opened.grew, "the rationale is still cut off after being expanded");
  assert(opened.label.includes("收起"),
    `the expander still says "${opened.label}" after opening`);

  const tail = await page.evaluate(async () => {
    document.querySelector("#plan-timeline .pt-fold").click();
    await new Promise(resolve => setTimeout(resolve, 150));
    return [...document.querySelectorAll("#plan-timeline .pt-row")]
      .filter(row => row.getBoundingClientRect().height > 0).length;
  });
  assert.equal(tail, total, `opening the tail showed ${tail} of ${total} actions`);

  // Keep the baseline disclosure/height contract above; now exercise the added scenario.
  plan[0].trim_projection = { shares: 40, price: 178.1, post_trim_weight_pct: 39.53,
    target_pct: 35, shares_to_review_line: 60, price_basis: "plan_trigger" };
  plan[0].plan_warnings = ["作者减仓后占比 33% 与当前账本联立解 39.53% 不一致；请复核"];
  await page.reload({ waitUntil: "networkidle" });
  // Reload retains #plan and its full projection; the overview-only wait is
  // deliberately inapplicable once a detail tab is selected.
  await waitForTab(page, "plan");
  await page.locator(".reading-fold:has(#plan-timeline) > summary").click();
  const scenarioRow = page.locator("#plan-timeline .pt-row").first();
  await scenarioRow.scrollIntoViewIfNeeded();
  const scenarioText = await scenarioRow.innerText();
  assert.match(scenarioText, /按当前账本、计划触发价 178.1 测算：卖 40 股 → 投资腿占比 39.53%/);
  assert.match(scenarioText, /到 35% 复核线需卖 60 股/);
  assert.match(scenarioText, /作者减仓后占比 33%/);

  await context.close();
}

async function testTheDebateTrailIsAListOfCasesNotAWallOfText(browser, base) {
  const total = 12, head = 6;
  const long = "这一段是为了让每一场辩论在展开时确实很高而写的长文：" + "论据".repeat(60);
  const rows = [];
  for (let i = 0; i < total; i++) {
    rows.push({
      ticker: `T${1000 + i}`, date: "2026-09-0" + (i % 9 + 1), action: "hold_and_watch",
      confidence: 0.5, bull: long, bear: long, attacked_consensus: long,
      judge: `第 ${i + 1} 场的判词：` + long, frames: ["mean_reversion"],
    });
  }
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
  });
  const page = await context.newPage();
  await stubLiveOrigin(page);
  // stubLiveOrigin 之后注册：playwright 后注册的路由先匹配，反过来的话这份
  // 造出来的 payload 会被真实文件盖掉（实测：断言拿到的是当日的 30 场）。
  await page.route("**/decision_audit.json*", route => route.fulfill({
    status: 200,
    headers: { "content-type": "application/json; charset=utf-8",
               "access-control-allow-origin": "*" },
    body: JSON.stringify({ debates: { rows, limit: total } }),
  }));
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "reflect");
  await waitForTab(page, "reflect");
  await page.locator('[aria-controls="self-grade-card"]').click();
  await page.waitForFunction(() => document.querySelectorAll(".dbt-case").length > 0,
    null, { timeout: 15000 })
    .catch(() => { throw new Error("the debate trail never rendered") });

  const shape = await page.evaluate(() => {
    const cases = [...document.querySelectorAll(".dbt-case")];
    const block = document.getElementById("debate-body");
    const more = document.querySelector(".dbt-more");
    return {
      cases: cases.length,
      onScreen: cases.filter(c => c.getBoundingClientRect().height > 0).length,
      openBodies: [...document.querySelectorAll(".dbt-body")]
        .filter(body => !body.hidden).length,
      rowHeights: cases.slice(0, 3).map(c => Math.round(c.getBoundingClientRect().height)),
      blockHeight: Math.round(block.getBoundingClientRect().height),
      toggles: document.querySelectorAll(".dbt-toggle").length,
      gists: [...document.querySelectorAll(".dbt-gist")]
        .map(g => g.textContent.trim()).filter(Boolean).length,
      firstGist: (document.querySelector(".dbt-gist") || {}).textContent || "",
      more: more ? more.textContent.trim() : null,
      moreExpanded: more ? more.getAttribute("aria-expanded") : null,
    };
  });

  assert.equal(shape.cases, total, `the trail rendered ${shape.cases} of ${total} debates`);
  assert.equal(shape.onScreen, head,
    `${shape.onScreen} debates are on screen before any tap — the newest ${head} are the list`);
  assert.equal(shape.openBodies, 0, "a debate starts with its full text open");
  assert.equal(shape.toggles, total, "a debate case is not a button you can open");
  assert.equal(shape.gists, total,
    "a collapsed case does not say what the debate concluded");
  assert.equal(shape.firstGist, "Judge · 持有观察",
    `the summary line must carry the Judge's verdict, got "${shape.firstGist.slice(0, 30)}"`);
  assert(shape.rowHeights.every(h => h > 0 && h <= 110),
    `a collapsed case is ${shape.rowHeights.join("/")}px tall — that is not one row`);
  // 不折是 3000px 起（每场 250-420px）。这条断言是这次改动的全部理由。
  assert(shape.blockHeight <= 900,
    `the debate trail is ${shape.blockHeight}px on a phone — it is a wall again`);
  assert(shape.more && shape.more.includes(String(total - head)),
    `the tail does not say how many debates it is holding: ${shape.more}`);
  assert.equal(shape.moreExpanded, "false", "the older debates start unfolded");

  // 点一场，只开那一场；再点尾巴，其余的才出来。
  const opened = await page.evaluate(async () => {
    document.querySelector(".dbt-toggle").click();
    await new Promise(resolve => setTimeout(resolve, 150));
    const first = document.querySelector(".dbt-case");
    return {
      open: [...document.querySelectorAll(".dbt-body")].filter(b => !b.hidden).length,
      expanded: first.querySelector(".dbt-toggle").getAttribute("aria-expanded"),
      height: Math.round(first.getBoundingClientRect().height),
      hasBull: !!first.querySelector(".dbt-bull .dbt-text"),
      judgeInFull: (first.querySelector(".dbt-body") || {}).textContent.includes("第 1 场的判词"),
    };
  });
  assert.equal(opened.open, 1, `tapping one case opened ${opened.open} of them`);
  assert.equal(opened.expanded, "true", "the case did not report itself as open");
  assert(opened.height > 150, `the opened case is only ${opened.height}px — nothing came out`);
  assert(opened.hasBull && opened.judgeInFull,
    "the opened case is missing the argument it was hiding");

  const tail = await page.evaluate(async () => {
    document.querySelector(".dbt-more").click();
    await new Promise(resolve => setTimeout(resolve, 150));
    return [...document.querySelectorAll(".dbt-case")]
      .filter(c => c.getBoundingClientRect().height > 0).length;
  });
  assert.equal(tail, total, `opening the tail showed ${tail} of ${total} debates`);
  await context.close();
}

// 政策模拟卡：sidecar 每轮自己判这条曲线还代不代表这条政策
// （coverage.representative），页面此前没有任何一处读它 —— 322 条腿只成交 28
// 条（8.7%）的那天，折叠标题行照样印「累计差 = 模拟 timing alpha」（#2337）。
// payload 是用例自己造的：这份 sidecar 不进仓库。
async function testAnUnrepresentativeShadowReplayIsNotCalledTimingAlpha(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "drill");
  await waitForTab(page, "drill");
  // The detail bundle is an IIFE: its renderers are reached through the tab
  // registry, the way the page itself re-renders after a refresh.
  await page.waitForFunction(() => hasTabRenderer("drill"));

  const read = coverage => page.evaluate(cov => {
    DATA.shadow_portfolio = {
      as_of: "2026-10-02T14:04:40+08:00",
      coverage: cov,
      cumulative_diff: { USD: -447.81, HKD: 27544.17 },
      net_cumulative_diff: { USD: -464.78, HKD: 27299.81 },
      fill_counts: { real_trade: 0, ohlc_assumption: 28, canonical_close_fallback: 0, skipped: 294 },
      curves: {},
    };
    refreshTab("drill");
    return {
      summary: document.getElementById("shadow-portfolio-summary").textContent,
      headline: document.getElementById("shadow-estimand-headline").textContent,
    };
  }, coverage);

  const thin = await read({
    filled_legs: 28, skipped_legs: 294, fill_rate: 0.087,
    minimum_representative_fill_rate: 0.5, representative: false,
  });
  for (const [where, text] of Object.entries(thin)) {
    assert(text.includes("28/322") && text.includes("8.7%") && text.includes("50%"),
      `${where} must print the fill rate with its denominator and floor: ${text}`);
  }
  assert(!thin.headline.includes("累计差=模拟 timing alpha"),
    `an unrepresentative replay still calls its difference timing alpha: ${thin.headline}`);

  const full = await read({
    filled_legs: 200, skipped_legs: 122, fill_rate: 0.621,
    minimum_representative_fill_rate: 0.5, representative: true,
  });
  assert(full.headline.includes("累计差=模拟 timing alpha"),
    `a representative replay keeps the estimand: ${full.headline}`);
  assert(!full.summary.includes("门槛"), `no coverage caveat when representative: ${full.summary}`);
  const counts = await page.evaluate(() => {
    DATA.shadow_portfolio.curves = { USD: { curve: [
      { date: "2026-10-01", followed_sim: 100, buy_and_hold: 100 },
      { date: "2026-10-02", followed_sim: 101, buy_and_hold: 100 },
    ] } };
    const readCounts = value => {
      DATA.shadow_portfolio.fill_counts = value;
      refreshTab("drill");
      return ["real", "ohlc", "close", "skipped"].map(
        key => document.getElementById(`shadow-fill-${key}`).textContent);
    };
    return {
      known: readCounts({ real_trade: 0, ohlc_assumption: 29, canonical_close_fallback: 0, skipped: 309 }),
      missing: readCounts(undefined),
      malformed: readCounts({ real_trade: null, ohlc_assumption: "", canonical_close_fallback: false, skipped: "bad" }),
    };
  });
  assert.deepEqual(counts.known, ["0", "29", "0", "309"]);
  assert.deepEqual(counts.missing, ["—", "—", "—", "—"]);
  assert.deepEqual(counts.malformed, counts.missing);
  // The net figure's note reads the cost model as published (#3073): the account's commission,
  // the stamp duty and regulatory fees it deducts, and never a literal null.
  const titles = await page.evaluate(() => {
    DATA.shadow_portfolio.cost_assumptions = {
      assumed_commission_bps: {}, assumed_minimum_commission: {}, spread_bps: { hk: 12, us: 4 },
      spread_share: 0.5, impact_source: "off",
      account_commission: { markets: ["hk", "us"], commission_bps: { hk: 0, us: 0 },
        scenario: "within_monthly_allowance", usage_verified: false },
      regulatory_fees: { as_of: "2026-10-18",
        hk: { stamp_duty: { bps: 10 }, sfc: { bps: 0.27 } },
        us: { sec: { bps: 0.206, side: "sell" }, taf: { per_share: 0, side: "sell", effective_through: "2026-12-31" } } },
    };
    refreshTab("drill");
    return ["hkd", "usd"].map(ccy => document.getElementById(`shadow-diff-${ccy}`).title);
  });
  for (const title of titles) {
    assert(!title.includes("null") && title.includes("佣金 0bps（账户申报"), `cost note: ${title}`);
  }
  assert(titles[0].includes("印花税 10bps/边") && titles[0].includes("半点差 6bps"), titles[0]);
  assert(titles[1].includes("SEC 0.206bps（卖出）") && titles[1].includes("TAF 暂免至 2026-12-31"), titles[1]);
  await context.close();
}

async function testASidecarStillReachesItsCardWhenThePagerIsStillSettling(browser, base) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
  });
  const page = await context.newPage();
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "reflect");
  await waitForTab(page, "reflect");

  await page.locator('[aria-controls="decision-map-card"]').click();
  // 决策地图整块牌就是 decision_map 这个 sidecar 的消费者：它有行，就说明
  // sidecar 被应用了；它印着「没有载入」，就说明这条路径又断了。
  await page.waitForFunction(
    () => document.querySelectorAll("#dm-board tbody tr").length > 0,
    null, { timeout: 15000 },
  ).catch(() => { throw new Error("the decision map never got its sidecar on a phone"); });

  const state = await page.evaluate(() => ({
    rows: document.querySelectorAll("#dm-board tbody tr").length,
    kpi: document.getElementById("dm-kpi").textContent.trim(),
    applied: !!(DATA && DATA.decision_map),
  }));
  assert(state.applied, "DATA.decision_map is null although the payload was fetched");
  assert(state.rows > 0, "the board rendered no rows");
  assert(!state.kpi.includes("没有载入"),
    `the card is showing its load-failure copy with the payload in hand: ${state.kpi}`);
  await context.close();
}

async function testFailedSidecarRefreshKeepsTheLastGoodValue(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  await stubLiveOrigin(page);
  let requests = 0;
  let failRefresh = true;
  await page.route("**/decision_audit.json*", route => {
    requests += 1;
    if (!failRefresh) {
      return route.fulfill({
        status: 200,
        headers: { "content-type": "application/json; charset=utf-8",
                   "access-control-allow-origin": "*" },
        body: JSON.stringify({ sentinel: "last-good-sidecar" }),
      });
    }
    return route.abort("failed");
  });

  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "reflect");
  await waitForTab(page, "reflect");
  const panel = page.locator('.panel[data-panel="reflect"]');
  const error = panel.locator(".panel-load-error");
  await error.waitFor({ state: "visible" });
  assert.match(await error.textContent(), /未能载入/);
  assert.ok(await page.evaluate(() => DATA?.decision_audit == null));
  failRefresh = false;
  await error.getByRole("button", { name: "重试" }).click();
  await error.waitFor({ state: "detached" });
  await page.waitForFunction(() => DATA?.decision_audit?.sentinel === "last-good-sidecar");

  // Refresh marks loaded sidecars stale. The live request and its same-origin
  // fallback both fail, reproducing the deployment-window/network-error path.
  failRefresh = true;
  const beforeRefresh = requests;
  await page.click("#refresh-btn");
  for (let i = 0; i < 50 && requests < beforeRefresh + 2; i += 1) await page.waitForTimeout(50);
  assert(requests >= beforeRefresh + 2, "the failed sidecar revalidation did not exercise both origins");
  await error.waitFor({ state: "visible" });
  assert.match(await error.textContent(), /沿用上次数据/);
  const retained = await page.evaluate(() => DATA?.decision_audit?.sentinel || null);
  assert.equal(retained, "last-good-sidecar",
    "a failed sidecar refresh replaced the last good value with null");
  // Identical recovered bytes still clear the warning.
  failRefresh = false;
  await error.getByRole("button", { name: "重试" }).click();
  await error.waitFor({ state: "detached" });
  await page.waitForFunction(() => DATA?.decision_audit?.sentinel === "last-good-sidecar");
  assert.equal(await panel.getAttribute("data-load-error"), null);
  await context.close();
}

// 卡片节奏：同一个宽度下，六个 tab 的「卡与卡之间」必须是同一档，分节间距
// 必须明显大于卡间距。kcn：「我所有卡片之间的间距…现在间距都不统一，可以适当
// 的收紧，但不要完全统一」。
//
// 收敛前 1440×900 的渲染实测：Overview 走 .overview-command 的 16，其余五个
// tab 走 masonry 的 22 —— 同一个宽度、同一种关系，换个 tab 就换一个值；分隔线
// 下方的留白三个值（Risk 18 / Holdings 14 / 手机 4）；指挥台网格与紧随其后的
// 那张卡是 0px（网格的 gap 管不到自己的外沿）；卡内分块两份配方
// （sub-block 18+16，trig-block 16+16）。
//
// 这条闸量几何，不读 CSS 文本：换 token、改选择器、重排规则全都照样过，只有
// 渲染出来的间距真的变了才红。分节间距用「分隔线到它前后最远 / 最近一块的
// 距离」—— 分隔线在桌面上是 column-span:all，两列收尾高度不同，逐列配对量到
// 的是较短的那列，会得到一个比真实值大的数。
const RHYTHM_SAMPLE = ({ tabs }) => {
  const round = n => Math.round(n * 10) / 10;
  const out = {};
  for (const tab of tabs) {
    const panel = document.querySelector(`.panel[data-panel="${tab}"]`);
    if (!panel || getComputedStyle(panel).display === "none") continue;
    // Hero 的指挥台卡片在 .overview-command 里；摊平之后六个 tab 的「顶层块」
    // 才是同一种东西。
    const blocks = [];
    for (const el of panel.children) {
      const group = el.classList.contains("overview-command") ? [...el.children] : [el];
      for (const item of group) {
        const r = item.getBoundingClientRect();
        const cs = getComputedStyle(item);
        if (cs.display === "none" || cs.visibility === "hidden") continue;
        if (r.height < 2 || r.width < 2) continue; // 视觉隐藏的 <h2> 不参与
        blocks.push({
          cls: typeof item.className === "string" ? item.className : "",
          left: round(r.left), width: round(r.width),
          top: round(r.top + window.scrollY), bottom: round(r.bottom + window.scrollY),
        });
      }
    }
    const cards = blocks.filter(b => !b.cls.includes("sect-divider"));
    const dividers = blocks.filter(b => b.cls.includes("sect-divider"));
    // 同列配对：先按列分组（桌面 masonry 的 DOM 顺序不等于视觉顺序），再在
    // 同一列里按 y 排。列内相邻两张卡之间的空白就是读者看到的「卡与卡之间」。
    const gaps = [];
    const columns = new Map();
    for (const b of cards) {
      if (!columns.has(b.left)) columns.set(b.left, []);
      columns.get(b.left).push(b);
    }
    for (const column of columns.values()) {
      column.sort((a, b) => a.top - b.top);
      for (let i = 1; i < column.length; i += 1) {
        const gap = round(column[i].top - column[i - 1].bottom);
        if (gap < 0 || gap >= 200) continue;
        // 中间隔着分节线的两张卡量到的是「分节」，不是卡片节奏：分开算，
        // 它只需要比卡片节奏松。
        const straddles = dividers.some(d => d.top >= column[i - 1].bottom - 1 && d.top <= column[i].top + 1);
        gaps.push({ gap, straddles, from: column[i - 1].cls, to: column[i].cls });
      }
    }
    const above = [];
    const below = [];
    for (const d of dividers) {
      const before = blocks.filter(b => b !== d && b.top < d.top);
      const after = blocks.filter(b => b !== d && b.top > d.bottom);
      if (before.length) above.push(round(d.top - Math.max(...before.map(b => b.bottom))));
      if (after.length) below.push(round(Math.min(...after.map(b => b.top)) - d.bottom));
    }
    // 每个 tab 的第一块：面板开头可能有按数据显隐的卡（Plan 的 add-side /
    // watch-levels），它们不占位置但会把「第一块」的位置占掉 —— 真正露出来的
    // 那一张如果按普通卡片推一档，这个 tab 的首块就会比别的 tab 低一格。
    const first = blocks.slice().sort((a, b) => a.top - b.top)[0] || null;
    out[tab] = {
      cards: cards.length,
      readingGroups: panel.querySelectorAll(":scope > :is(.book-group,.section-group)").length,
      sectionGaps: [...panel.querySelectorAll(".book-group > * + *")].map(el =>
        round(el.getBoundingClientRect().top - el.previousElementSibling.getBoundingClientRect().bottom)),
      gaps: gaps.map(g => g.gap),
      gapDetail: gaps,
      above, below,
      panelTop: round(panel.getBoundingClientRect().top + window.scrollY),
      firstTop: first ? first.top : null,
      firstKind: first ? (first.cls.includes("sect-divider") ? "divider" : "block") : null,
    };
  }
  return out;
};

async function rhythmOf(browser, base, { width, height, isMobile, tabs, settle = 350 }) {
  const context = await browser.newContext({
    viewport: { width, height }, isMobile: !!isMobile, hasTouch: !!isMobile,
  });
  const page = await context.newPage();
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  const seen = {};
  for (const tab of tabs) {
    if (tab !== "hero") {
      await clickTab(page, tab);
      await waitForTab(page, tab);
    }
    // The first hero pass has no click to wait on; its cards still settle
    // after the first paint, so measure the same rhythm on every tier.
    await page.waitForTimeout(settle);
    Object.assign(seen, await page.evaluate(RHYTHM_SAMPLE, { tabs: [tab] }));
  }
  await context.close();
  return seen;
}

async function testCardRhythmIsOneScalePerTier(browser, base) {
  const tabs = ["hero", "drill", "risk", "market", "plan", "reflect"];
  // 桌面档：卡间距 16（--space-4）、分节线上方 24（--space-5）、线下方 16
  const desktop = await rhythmOf(browser, base, { width: 1440, height: 900, tabs });
  for (const tab of tabs) {
    const sample = desktop[tab];
    if (tab === "drill") {
      assert.equal(sample.readingGroups, 1);
      assert.deepEqual(sample.sectionGaps, [16, 16]);
      continue;
    }
    assert(sample, `${tab}: the panel never rendered`);
    const within = sample.gapDetail.filter(row => !row.straddles);
    assert(within.length > 0,
      `${tab}: no two cards share a column — the rhythm check went vacuous`);
    for (const row of within) {
      assert.equal(row.gap, 16,
        `${tab}: ${row.from} → ${row.to} is ${row.gap}px apart; the desktop card rhythm is 16px. ` +
        `Whole tab: ${JSON.stringify(sample.gapDetail.map(r => r.gap))}`);
    }
    for (const row of sample.gapDetail.filter(r => r.straddles)) {
      assert(row.gap > 16,
        `${tab}: a section break measures ${row.gap}px, no looser than the 16px card gap — ` +
        `the grouping it draws would disappear`);
    }
    for (const gap of sample.above) {
      assert.equal(gap, 24,
        `${tab}: the section divider sits ${gap}px below the previous card, expected 24px (--space-5)`);
    }
    for (const gap of sample.below) {
      assert.equal(gap, 16,
        `${tab}: the first card of a section sits ${gap}px below the divider, expected 16px (--space-4)`);
    }
  }
  // 首块的位置：同类首块在六个 tab 里必须落在同一条线上。Hero 的上面挂着
  // 桌面摘要条（只在 Overview 显示），所以它不参与这条比较。
  const byKind = { block: [], divider: [] };
  for (const tab of tabs) {
    if (tab === "hero") continue;
    const sample = desktop[tab];
    if (!sample.firstTop) continue;
    byKind[sample.firstKind].push({ tab, top: sample.firstTop });
  }
  // Only Reflect still draws section dividers, and it opens with a card, so no
  // tab has to start with a divider; at least one has to start with a card.
  assert(byKind.block.length > 0, "no tab starts with a card — the first-block check went vacuous");
  for (const [kind, rows] of Object.entries(byKind)) {
    if (!rows.length) continue;
    const tops = rows.map(r => r.top);
    assert(Math.max(...tops) - Math.min(...tops) <= 2,
      `the first ${kind} does not line up across tabs: ${rows.map(r => `${r.tab}@${r.top}`).join(", ")} — ` +
      `a block that is hidden by data still occupies the "first block" position, so the first visible one must not be pushed down an extra tier`);
  }

  // .sect-divider was removed across the dashboard; Reflect's switcher is a .seg
  // following the same card rhythm as the surrounding sections.
  const withDivider = tabs.map(t => desktop[t]).filter(t => t.above.length);
  assert.equal(withDivider.length, 0,
    "deleted .sect-divider unexpectedly reappeared in a tab");

  // 窄屏档：同一套节奏的密档 —— 卡间距 12（--space-3）。
  const phone = await rhythmOf(browser, base, {
    width: 390, height: 844, isMobile: true, tabs: ["hero", "drill", "reflect"],
  });
  for (const tab of ["hero", "drill", "reflect"]) {
    const sample = phone[tab];
    if (tab === "drill") {
      assert.equal(sample.readingGroups, 1);
      assert.deepEqual(sample.sectionGaps, [16, 16]);
      continue;
    }
    const within = sample ? sample.gapDetail.filter(row => !row.straddles) : [];
    assert(within.length > 0, `${tab} (phone): no stacked cards to measure`);
    for (const row of within) {
      assert.equal(row.gap, 12, `${tab} (phone): ${row.from} → ${row.to} is ${row.gap}px apart, expected 12px`);
    }
  }
  assert.equal(phone.reflect.above.length, 0, "reflect (phone): deleted .sect-divider reappeared");
}


/** Every control a finger has to hit, measured on a phone.

    The widget audit (2026-09-20) found the header holding 44px while the
    controls inside the cards ran 30–38px: `.mkt-seg-btn` 30, `.dh-toggle` 32,
    `.dm-actionbar button` 32, `.dm-controls select` 36, `.desk-rail-toggle` 38.
    Each was individually plausible and collectively a page where the hit area
    depends on which card you are in. A stylesheet rule cannot be asserted by
    reading it, so this opens the real page at 390px with touch and measures.

    `.deck-dot` is the exception and stays one: six pager dots sit on a 12px
    pitch, so a 44px box would swallow its neighbours — the same trade the
    timeline dots already make. It is checked on reach, not on box height. */
// Every control answers a press, and answers it the same way.
//
// `--press-scale` exists so a press feels identical everywhere; its own comment
// says an inconsistent one reads as "some buttons are softer". Seven components
// wrote it. The sort headers, every fold and toggle, the Overview jump links,
// the retry, the decision-map controls and the drawer's buttons did not move at
// all — and the static gate above could not see it, because it only checks that
// a press which *exists* uses the token.
//
// Read out of the CSSOM rather than by synthesising a press: WebKit does not
// reliably put `:active` on an element under an automated mouse-down, so a
// press-and-measure gate would report engine noise as a design defect. This
// asks the question the stylesheet can answer exactly — does a rule that is
// live at this viewport give this element a press?
async function testEveryControlAnswersAPress(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);

  // R-105 restrained press feedback: every interactive control answers :active
  // with immediate subtle background-color/color feedback rather than whole-block
  // transform scaling.
  const scan = () => page.evaluate(() => {
    const tintRules = [];
    const scaledRules = [];
    const collect = (rules, live) => {
      for (const rule of rules) {
        if (rule.media) { collect(rule.cssRules, live && matchMedia(rule.conditionText).matches); continue; }
        if (rule.cssRules && !rule.selectorText) { collect(rule.cssRules, live); continue; }
        if (!live || !rule.selectorText || !rule.selectorText.includes(":active")) continue;
        const bg = rule.style && (rule.style.backgroundColor || rule.style.background);
        const transform = rule.style && rule.style.transform;
        for (const part of rule.selectorText.split(",")) {
          if (!part.includes(":active")) continue;
          const base = part.replace(/:active/g, "").trim();
          if (bg) tintRules.push(base);
          if (transform && /scale\(/.test(transform)) scaledRules.push(base);
        }
      }
    };
    for (const sheet of document.styleSheets) {
      let rules; try { rules = sheet.cssRules; } catch { continue; }
      collect(rules, true);
    }
    const scope = [
      ".topbar button", ".topbar summary", ".tabs button",
      ".panel.active button", ".panel.active summary",
      ".panel.active [role='button']",
      ".site-menu[open] .site-menu-item", ".cw-drawer.is-open button",
    ].join(",");
    const out = [];
    for (const el of new Set(document.querySelectorAll(scope))) {
      const box = el.getBoundingClientRect();
      const style = getComputedStyle(el);
      if (!box.width || !box.height || style.visibility === "hidden"
          || style.display === "none" || el.closest("[inert]")) continue;
      const matches = list => list.some(selector => { try { return el.matches(selector); } catch { return false; } });
      const cls = typeof el.className === "string"
        ? el.className.trim().split(/\s+/)[0] : "";
      out.push({
        name: el.tagName.toLowerCase() + (cls ? "." + cls : ""),
        pressed: matches(tintRules),
        scaled: matches(scaledRules),
      });
    }
    return out;
  });

  const missing = new Set(), scaled = new Set();
  for (const tab of ["hero", "drill", "risk", "market", "plan", "reflect"]) {
    await page.evaluate(name => document.getElementById(`tab-${name}`)?.click(), tab);
    await page.waitForTimeout(400);
    for (const row of await scan()) {
      if (!row.pressed) missing.add(`${tab} ${row.name}`);
      if (row.scaled) scaled.add(`${tab} ${row.name}`);
    }
  }
  await page.locator("#site-menu .site-menu-btn").click();
  await page.waitForTimeout(300);
  for (const row of await scan()) {
    if (!row.pressed) missing.add(`site-menu-open ${row.name}`);
    if (row.scaled) scaled.add(`site-menu-open ${row.name}`);
  }
  await page.keyboard.press("Escape");

  assert.deepEqual([...missing], [],
    "these controls do not answer :active with restrained tint feedback: "
    + [...missing].join(", "));
  assert.deepEqual([...scaled], [],
    "R-105 forbids whole-block :active scale() on buttons/summaries/menu items: "
    + [...scaled].join(", "));

  await context.close();
}

async function testEveryPhoneControlIsAFingerTarget(browser, base) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const page = await context.newPage();
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);

  const FLOOR = 44;
  const short = [];
  const scan = scope => page.evaluate(sel => {
    const selector = sel || [
      ".topbar button", ".topbar summary", ".tabs button",
      ".panel.active button:not(.deck-dot):not(.dm-dot)",
      ".panel.active summary", ".panel.active select", ".panel.active input",
      ".panel.active [role='button']", ".panel.active [tabindex='0']",
      ".site-menu[open] .site-menu-item", ".cw-drawer.is-open button",
    ].join(",");
    window.__targets = [...new Set(document.querySelectorAll(selector))]
      .filter(el => {
        const box = el.getBoundingClientRect(), style = getComputedStyle(el);
        const closedFold = el.closest("details:not([open])");
        if (closedFold && el !== closedFold.querySelector(":scope > summary")) return false;
        return box.width > 0 && box.height > 0 && style.visibility !== "hidden"
          && style.display !== "none" && !el.closest("[inert]");
      });
    return window.__targets.map((el, index) => {
      const box = el.getBoundingClientRect();
      const name = (el.getAttribute("aria-label") || el.textContent || "")
        .trim().replace(/\s+/g, " ").slice(0, 36);
      const cls = typeof el.className === "string"
        ? el.className.trim().split(/\s+/).slice(0, 2).join(".") : "";
      return { index, element: `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ""}`
        + `${cls ? `.${cls}` : ""}[${name}]`,
        width: Math.round(box.width), height: Math.round(box.height) };
    });
  }, scope);
  // A control may paint smaller than it is touchable — the refresh glyph has an
  // invisible pseudo-element for a target, which is the right shape for an
  // icon-only control (draw the mark, not a picture of the hit area). So a box
  // under the floor is re-measured through `elementFromPoint` before it counts
  // as a defect; only a control a finger really cannot reach is reported.
  const reachOf = selectorIndex => page.evaluate(index => {
    const el = window.__targets[index];
    el.scrollIntoView({ block: "center", behavior: "instant" });
    const box = el.getBoundingClientRect();
    if (box.top < 0 || box.bottom > innerHeight) return null;
    const x = box.left + box.width / 2, y = box.top + box.height / 2;
    const owns = (dx, dy) => {
      const hit = document.elementFromPoint(x + dx, y + dy);
      return hit === el || el.contains(hit);
    };
    let up = 0, down = 0, left = 0, right = 0;
    while (up < 60 && owns(0, -up - 1)) up += 1;
    while (down < 60 && owns(0, down + 1)) down += 1;
    while (left < 60 && owns(-left - 1, 0)) left += 1;
    while (right < 60 && owns(right + 1, 0)) right += 1;
    return [left + right + 1, up + down + 1];
  }, selectorIndex);
  const collect = async (label, scope = null) => {
    const rows = await scan(scope);
    for (const row of rows) {
      if (row.width >= FLOOR && row.height >= FLOOR) continue;
      const reach = await reachOf(row.index);
      if (reach && reach[0] >= FLOOR && reach[1] >= FLOOR) continue;
      short.push(`${label} ${row.element}: ${row.width}×${row.height}px`
        + (reach ? ` (reach ${reach.join("×")})` : ""));
    }
  };
  for (const tab of ["hero", "drill", "risk", "market", "plan", "reflect"]) {
    await page.evaluate(name => document.getElementById(`tab-${name}`)?.click(), tab);
    await page.waitForTimeout(400);
    if (tab === "hero") {
      await page.evaluate(() => document.querySelectorAll("#data-health button.dh-cell, #data-health .dh-job-row")
        .forEach(el => el.click()));
      await page.waitForTimeout(200);
    }
    await collect(tab);
  }

  // The menu and drawer do not exist in the painted interaction tree until a
  // reader opens them. Scan those overlay targets directly (the scrim covers
  // background controls while the overlay is open).
  await page.locator("#site-menu .site-menu-btn").click();
  await page.waitForTimeout(300);
  await collect("site-menu-open", ".site-menu[open] .site-menu-item");
  await page.keyboard.press("Escape");
  await page.evaluate(() => document.getElementById("tab-reflect")?.click());
  await page.waitForTimeout(500);
  await page.locator('[aria-controls="decision-map-card"]').click();
  const bucket = page.locator(".dm-cell[tabindex='0']").first();
  if (await bucket.count()) {
    await bucket.click();
    await page.waitForTimeout(300);
    await collect("drawer-open", ".cw-drawer.is-open button");
    await page.keyboard.press("Escape");
  }
  assert.deepEqual(short, [],
    `these controls are mouse-sized on a phone (the floor is ${FLOOR}px): ` + short.join(", "));

  // The pager dots: a 5px dot with the reach of a 5px dot is a dot nobody hits.
  await page.evaluate(name => document.getElementById(`tab-${name}`)?.click(), "hero");
  await page.waitForTimeout(400);
  // Scroll first and settle, then measure: `elementFromPoint` answers about the
  // *viewport*, so a dot below the fold reports no reach at all — which is how
  // this assertion failed on CI while passing locally, on identical CSS.
  await page.evaluate(() => document.querySelector(".deck-dot")
    ?.scrollIntoView({ block: "center", behavior: "instant" }));
  await page.waitForTimeout(300);
  const dot = await page.evaluate(() => {
    const el = document.querySelector(".deck-dot");
    if (!el) return null;
    const box = el.getBoundingClientRect();
    const onscreen = box.top >= 0 && box.bottom <= innerHeight
      && box.left >= 0 && box.right <= innerWidth;
    const size = [Math.round(box.width), Math.round(box.height)];
    if (!onscreen) return { size, onscreen };
    const x = box.left + box.width / 2, y = box.top + box.height / 2;
    const owns = (dx, dy) => {
      const hit = document.elementFromPoint(x + dx, y + dy);
      return hit === el || el.contains(hit);
    };
    let up = 0, down = 0, left = 0, right = 0;
    while (up < 40 && owns(0, -up - 1)) up += 1;
    while (down < 40 && owns(0, down + 1)) down += 1;
    while (left < 20 && owns(-left - 1, 0)) left += 1;
    while (right < 20 && owns(right + 1, 0)) right += 1;
    const dots = [...document.querySelectorAll(".deck-dot")];
    let bleeds = false;
    if (dots.length > 1) {
      const a = dots[0].getBoundingClientRect(), b = dots[1].getBoundingClientRect();
      const midpoint = (a.right + b.left) / 2;
      const hit = document.elementFromPoint(midpoint, a.top + a.height / 2);
      bleeds = (hit === dots[0] || dots[0].contains(hit))
        && (hit === dots[1] || dots[1].contains(hit));
    }
    return { size, onscreen, reachV: up + down + 1, reachH: left + right + 1, bleeds,
      clips: dots.map(d => getComputedStyle(d).backgroundClip) };
  });
  if (dot) {
    // The box is what the stylesheet decides, so it is asserted either way: a
    // 5×5 button is the defect this exists for. The reach is what the browser
    // decides, and `elementFromPoint` answers about the viewport — so it is
    // only asserted when the dot really is in it. (Measuring a dot below the
    // fold is how this assertion failed on CI while passing locally, on
    // identical CSS.)
    assert(dot.size[0] >= 44 && dot.size[1] >= 44,
      `the deck dot's touch box is ${dot.size.join("×")}px; a 5px dot is a 5px target`);
    assert(dot.clips.every(clip => clip === "content-box"),
      `a deck dot paints its tall touch box (${dot.clips.join("/")}) instead of its 5px content box`);
    if (dot.onscreen) {
      assert(dot.reachV >= 20,
        `a finger has ${dot.reachV}px of vertical reach on a deck dot`);
      assert(dot.reachH >= 10,
        `a finger has ${dot.reachH}px of horizontal reach on a deck dot`);
      assert(!dot.bleeds, "a deck dot's hit area reaches its neighbour");
    }
    // The regression follows aria-current: before the fix the newly current
    // dot's `background` shorthand reset background-clip to border-box, so the
    // 11×33px invisible touch target became a visible vertical ellipse.
    await page.locator(".deck-dot").nth(1).click();
    await page.waitForFunction(() =>
      document.querySelectorAll(".deck-dot")[1]?.getAttribute("aria-current") === "true");
    const switchedClips = await page.locator(".deck-dot").evaluateAll(dots =>
      dots.map(dot => getComputedStyle(dot).backgroundClip));
    assert(switchedClips.every(clip => clip === "content-box"),
      `switching cards paints the dot's tall touch box: ${switchedClips.join("/")}`);
  }
  await context.close();
}

// Both user-visible age labels contain CJK prose. Exercise the short and longer
// states at actual iPhone widths, assert each glyph advances, and — separately
// — assert the market age never occupies the title's rectangle. The latter is
// the iOS Safari regression: both strings fit, but a fixed top offset placed
// them on top of each other.
// `generated_at` is UTC ISO; the `last_updated` fallback is an HKT wall clock.
async function testTabGlint(browser, base) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, reducedMotion: "no-preference" });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  const rule = () => page.locator(".overview-command > .hero-deck").evaluate(el => {
    const css = getComputedStyle(el, "::after");
    return [css.opacity, css.transform];
  });
  await page.locator("#tab-risk").hover();
  await page.waitForFunction(() =>
    getComputedStyle(document.querySelector(".overview-command > .hero-deck"), "::after").opacity === "1");
  assert.notEqual((await rule())[1], "none");
  assert.equal(await page.locator(".tab-btn.active").getAttribute("id"), "tab-hero");
  await page.emulateMedia({ reducedMotion: "reduce" });
  assert.deepEqual(await rule(), ["1", "none"]);
  await page.evaluate(() => {
    window.motionLog = [];
    document.addEventListener("animationstart", e => window.motionLog.push(e.animationName));
    document.addEventListener("transitionrun", e => window.motionLog.push(e.propertyName));
  });
  await clickTab(page, "risk");
  await waitForTab(page, "risk");
  assert.equal(await page.evaluate(() => motionLog.some(n => ["--light-x", "heading-rise", "enter-rise"].includes(n))), false);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await clickTab(page, "drill");
  await page.waitForFunction(() => ["--light-x", "heading-rise", "enter-rise"].every(n => motionLog.includes(n)));
  await page.close();
}

// The tail must keep the zone of the string it was cut from (#2998).
async function testTheAgeTailUsesHongKongTime(browser, base) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  assert.deepEqual(await page.locator("#status-capsule").evaluate(el => {
    const css = getComputedStyle(el);
    return [css.backgroundColor, css.borderBottomWidth, css.boxShadow];
  }), ["rgba(0, 0, 0, 0)", "0px", "none"]);
  const [utc, hkt] = await page.evaluate(() => {
    const el = document.getElementById("last-updated");
    const keep = [DATA.generated_at, DATA.last_updated];
    DATA.generated_at = "2026-10-15T20:50:05.618860Z";
    _updateAgeLabel();
    const utcText = el.textContent;
    const now = new Date(Date.now() - 5 * 60e3 + 8 * 3600e3).toISOString();
    DATA.generated_at = undefined;
    DATA.last_updated = `${now.slice(0, 10).replace(/-/g, "/")} ${now.slice(11, 16)} HKT`;
    _updateAgeLabel();
    const hktText = el.textContent;
    [DATA.generated_at, DATA.last_updated] = keep;
    _updateAgeLabel();
    return [utcText, hktText];
  });
  assert.match(utc, /· 04:50 HKT$/, utc);
  assert.match(hkt, /^(5|6) 分钟前更新 · \d{2}:\d{2} HKT$/, hkt);
  await page.close();
}

async function testRelativeAgeLabelsKeepTheirGlyphsApart(browser, base) {
  for (const width of [1200, 430, 393, 390, 375, 320]) {
    const context = await browser.newContext({ viewport: { width, height: 844 } });
    const page = await context.newPage();
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    const collisions = await page.evaluate(() => {
      const samples = {
        "market-asof": ["(行情 10-02)", "(刚刚)", "(3 分钟前)", "(2 小时前)", "(1 天前)"],
        "last-updated": innerWidth < 430 ? [
          document.getElementById("last-updated").textContent,
          "59 分钟前", "部分刷新失败", "已刷新",
        ] : [
          "刚刚更新 · 06:44 UTC",
          "3 分钟前更新 · 06:41 UTC",
          "2 小时前更新 · 04:44 UTC",
        ],
      };
      const bad = [];
      for (const [id, values] of Object.entries(samples)) {
        const el = document.getElementById(id);
        for (const value of values) {
          el.textContent = value;
          const node = el.firstChild, boxes = [];
          for (let i = 0; i < value.length; i++) {
            const range = document.createRange();
            range.setStart(node, i); range.setEnd(node, i + 1);
            boxes.push(range.getBoundingClientRect());
          }
          for (let i = 1; i < boxes.length; i++) {
            if (boxes[i].left < boxes[i - 1].right - .25)
              bad.push(`${id} ${value}: glyph ${i} starts before glyph ${i - 1} ends`);
          }
          if (getComputedStyle(el).display !== "none" && el.scrollWidth > el.clientWidth + 1)
            bad.push(`${id} ${value}: ${el.scrollWidth}px text is squeezed into ${el.clientWidth}px`);
          if (id === "market-asof") {
            const title = el.closest(".overview-strip-link")
              ?.querySelector(".overview-strip-heading > span:first-child");
            const a = el.getBoundingClientRect(), b = title?.getBoundingClientRect();
            if (b && !(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top))
              bad.push(`${id} ${value}: age overlaps the market title`);
          }
        }
      }
      return bad;
    });
    assert.deepEqual(collisions, [],
      `relative-time glyphs overlap at ${width}px: ${collisions.join("; ")}`);
    await context.close();
  }
}


/** No rounded block on the page is painted the colour of what it sits on.

    The static check in `tests/test_dashboard_component_language.py` catches a
    rule that fills with the card's own colour. It cannot catch the other half
    of the same mistake — a block filled with `--fill-inset` *inside* another
    block that is already `--fill-inset`, which is how `.risk-age`, `.tr-chip`
    and `.tr-align.na` came out invisible the moment their containers stopped
    being card-coloured. Nesting is a DOM fact, so this measures the DOM.

    Skipped, with reasons: translucent fills (a tint resolves against whatever
    it lands on and is checked for contrast elsewhere), gradient surfaces (the
    card material's sheen), pills (`border-radius >= height/2`, which read as
    chips without a fill step), and anything under 12×8px. */
async function testNoBlockIsPaintedTheColourOfWhatItSitsOn(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);

  const scan = () => {
    const rgb = value => (value.match(/[\d.]+/g) || []).slice(0, 3).map(Number);
    const alpha = value => Number((value.match(/[\d.]+/g) || [])[3] ?? 1);
    const luminance = channels => {
      const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
      return 0.2126 * f(channels[0]) + 0.7152 * f(channels[1]) + 0.0722 * f(channels[2]);
    };
    const ratio = (a, b) => {
      const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
      return Math.round(((hi + 0.05) / (lo + 0.05)) * 1000) / 1000;
    };
    const found = [];
    for (const el of document.querySelectorAll(
      ".panel.active *, .desk-rail *, .topbar *, .site-menu[open] *, "
      + ".dm-drawer.is-open, .dm-drawer.is-open *, .native-equity-tooltip:not([hidden])")) {
      // The open disclosure is signalled by its rotated chevron and the
      // adjacent visible panel. Its quiet fill is a pressed/open state, not a
      // nested block that needs a separate surface rung.
      if (el.matches(".site-menu-btn")) continue;
      const style = getComputedStyle(el), box = el.getBoundingClientRect();
      if (box.width < 12 || box.height < 8) continue;
      if (alpha(style.backgroundColor) < 1) continue;
      if (style.backgroundImage !== "none") continue;
      const radius = parseFloat(style.borderTopLeftRadius) || 0;
      if (radius < 4 || radius >= box.height / 2) continue;
      let node = el.parentElement, behind = null;
      while (node && !behind) {
        const parent = getComputedStyle(node);
        if (parent.backgroundColor && alpha(parent.backgroundColor) === 1
            && parent.backgroundColor !== "transparent") behind = rgb(parent.backgroundColor);
        node = node.parentElement;
      }
      if (!behind) continue;
      const separation = ratio(rgb(style.backgroundColor), behind);
      if (separation < 1.02) {
        found.push(`${(el.className || "").toString().split(" ").slice(0, 2).join(".")}: ${separation}`);
      }
    }
    return [...new Set(found)];
  };

  const invisible = new Set();
  for (const tab of ["hero", "drill", "risk", "market", "plan", "reflect"]) {
    await page.evaluate(name => document.getElementById(`tab-${name}`)?.click(), tab);
    await page.waitForTimeout(700);
    // Open the data-health rows; their details only lay out once expanded.
    await page.evaluate(() => document.querySelectorAll("#data-health button.dh-cell, #data-health .dh-job-row")
      .forEach(el => el.click()));
    await page.waitForTimeout(300);
    for (const row of await page.evaluate(scan)) invisible.add(`${tab} ${row}`);
  }
  await page.locator("#site-menu .site-menu-btn").click();
  await page.waitForTimeout(300);
  for (const row of await page.evaluate(scan)) invisible.add(`site-menu-open ${row}`);
  await page.keyboard.press("Escape");
  await page.locator('[aria-controls="decision-map-card"]').click();
  const bucket = page.locator(".dm-cell[tabindex='0']").first();
  if (await bucket.count()) {
    await bucket.click();
    await page.waitForTimeout(300);
    for (const row of await page.evaluate(scan)) invisible.add(`drawer-open ${row}`);
    await page.keyboard.press("Escape");
  }
  const canvas = page.locator(".native-equity-canvas").first();
  if (await canvas.count()) {
    await canvas.hover({ position: { x: 120, y: 80 } });
    await page.waitForTimeout(300);
    assert(await page.locator(".native-equity-tooltip").isVisible(),
      "the interaction scan never opened the equity tooltip");
    for (const row of await page.evaluate(scan)) invisible.add(`tooltip-open ${row}`);
  }
  assert.deepEqual([...invisible], [],
    "these rounded blocks are the colour of the surface under them — step to "
    + "var(--fill-inset) or var(--fill-inset-2): " + [...invisible].join(", "));
  await context.close();
}


// #2233: the headline Brier population is active calls; passive HOLD episodes
// must not inflate either the displayed denominator or the confidence tier.
async function testSessionLabelsAndReflectUnits(browser, base) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await stubLiveOrigin(page, { patch: (name, json) => {
    if (name === "overview.json") {
      json.indices = {
        SPX: { price: 100, session: "2026-11-17", intraday: false },
        DJI: { price: 90, session: "2026-11-17" },
        HSI: { price: 50, session: "2026-11-18", intraday: true },
      };
    } else if (name === "dashboard.json") {
      json.decision_metrics = { raw_decisions: 195, episodes: 51, settled_episodes: 43 };
      json.realized_vs_unrealized = {
        us: { realized: null, unrealized: 20 },
        hk: { realized: 0, unrealized: 20 },
      };
      json.totals = { ...json.totals, us: { ...json.totals?.us, cost_usd: 100 },
        hk: { ...json.totals?.hk, cost_hkd: 100 } };
    }
    return json;
  } });
  await page.goto(base, { waitUntil: "domcontentloaded" });
  await waitForData(page);
  const session = index => page.locator("#market-grid .market-cell")
    .filter({ has: page.locator(".lbl", { hasText: index }) }).locator(".sess").textContent();
  assert.equal(await session("SPX"), "11-17 收盘");
  assert.equal(await session("DJI"), "11-17");
  assert.equal(await session("HSI"), "11-18 盘中");

  await clickTab(page, "reflect");
  await waitForTab(page, "reflect");
  assert.equal(await page.locator("#plan-total").textContent(), "195");
  assert.equal(await page.locator("#plan-total-sub").textContent(), "30 天 · 策略线程已结算 43/51");
  const us = page.locator('.mkt-card[data-mkt="us"]');
  assert.equal(await us.locator(".mkt-stat").filter({ hasText: "总盈亏" }).locator(".v").textContent(), "—");
  assert.equal(await us.locator(".mkt-chip").filter({ hasText: "总回报率" }).locator("b").textContent(), "—");
  const hk = page.locator('.mkt-card[data-mkt="hk"]');
  assert.equal(await hk.locator(".mkt-chip").filter({ hasText: "总回报率" }).locator("b").textContent(), "+20.0%");
  await page.close();
}

async function testCalibrationUsesTheActiveSampleCount(browser, base) {
  const cases = [
    { n: 4, brier: 0.2418, total: 18, tier: "样本少" },
    { n: 8, brier: 0.2418, total: 40, tier: "有信息量" },
    { n: 0, brier: null, total: 18, tier: "n/a" },
    { n: null, brier: 0.2418, total: 18, tier: "样本量未知" },
  ];
  for (const c of cases) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const state = observe(page);
    await stubLiveOrigin(page, { patch: (name, json) => {
      if (name !== "dashboard.json") return null;
      json.decision_metrics = {
        brier: c.brier, brier_baseline_loo: 0.3333, base_rate: 0.75,
        mean_confidence: 0.7725, settled_episodes: c.total,
        calibration: { active: { n: c.n }, all: { n: c.total } },
      };
      return json;
    } });
    await page.goto(base + "#reflect", { waitUntil: "domcontentloaded" });
    await waitForTab(page, "reflect");
    const rendered = await page.evaluate(() => ({
      value: document.getElementById("brier-val").textContent,
      meta: document.getElementById("brier-meta").textContent,
      tier: document.getElementById("brier-tier").textContent,
      title: document.getElementById("brier-tier").title,
    }));
    assert.ok(rendered.meta.includes(`n=${c.n ?? "—"}（主动）`), rendered.meta);
    assert.ok(!rendered.meta.includes(`n=${c.total}`), rendered.meta);
    assert.equal(rendered.tier, c.tier);
    if (c.brier != null) assert.equal(rendered.value, "0.242");
    if (c.n === 4) assert.match(rendered.title, /少于 8/);
    assert.deepEqual(state.errors, []);
    await page.close();
  }
}


async function testOnlyActivePanelAcceptsFocus(browser, base) {
  for (const width of [390, 1023, 1280]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    try {
      await stubLiveOrigin(page);
      await page.goto(base);
      for (const tab of ["hero", ...TABS]) {
        await clickTab(page, tab);
        await page.waitForFunction(t => document.querySelector(`.panel[data-panel="${t}"]`).classList.contains("active"), tab);
        const state = await page.evaluate(() => {
          const panels = [...document.querySelectorAll('.panel')];
          const inactive = panels.filter(p => !p.classList.contains('active'));
          const target = inactive.flatMap(p => [...p.querySelectorAll('a,button,[tabindex]')])
            .find(el => !el.disabled);
          if (target) target.focus();
          return { exposed: panels.filter(p => !p.inert).length,
            hidden: inactive.every(p => p.inert && p.getAttribute('aria-hidden') === 'true'),
            hiddenFocused: inactive.some(p => p.contains(document.activeElement)) };
        });
        assert.equal(state.exposed, 1);
        assert.equal(state.hidden, true);
        assert.equal(state.hiddenFocused, false);
      }
    } finally { await page.close(); }
  }
}

// ── Leaving Overview for the first time ────────────────────────────────
// 用户报的是「首次加载时 overview 左右切换会卡住 / 很久加载不出来，像死机」。
// 量出来三个原因，下面一条用例钉一个。

function liveBody(name, edit) {
  const file = path.resolve(ROOT, "assets/data", name);
  if (!fs.existsSync(file)) return null;
  const json = JSON.parse(fs.readFileSync(file, "utf8"));
  if (edit) edit(name, json);
  return JSON.stringify(json);
}

async function testTheFirstTabAwayFromOverviewIsWarmedBeforeItIsOpened(browser, base) {
  // The renderers, the full document and Holdings' sidecars used to START
  // downloading when the first swipe settled, so that swipe always ended on a
  // network wait. They are fetched on idle after the first paint instead; the
  // two speculative feeds leave the decision trail for the actual switch.
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const state = observe(page);
  await stubLiveOrigin(page);
  const data = [];
  page.on("request", request => {
    const pathname = new URL(request.url()).pathname;
    if (pathname.includes("/assets/data/")) data.push(path.basename(pathname));
  });
  await page.goto(base, { waitUntil: "domcontentloaded" });
  await waitForData(page);
  await page.waitForFunction(() =>
    hasTabRenderer("drill") && !!FULL_DASHBOARD &&
    ["em_news", "brief_projection"].every(k =>
      SIDECAR_STATE.get(k)?.ready), null, { timeout: 15000 })
    .catch(() => { throw new Error("the detail path was not warmed after the first paint"); });
  assert.equal(await page.evaluate(() => DATA?.projection), "overview",
    "warming the detail path replaced the Overview document on screen");
  assert.equal(await page.evaluate(() => !!SIDECAR_STATE.get("shadow_portfolio")?.ready), false,
    "heavy shadow_portfolio sidecar should stay deferred until Policy Simulation is opened");

  const before = data.length;
  await clickTab(page, "drill");
  await waitForTab(page, "drill");
  assert(!data.slice(before).includes("shadow_portfolio.json"),
    "shadow_portfolio.json must stay deferred on normal Holdings tab activation");
  assert.equal(state.detailRequests, 1, "the warm-up and the tab did not share one bundle request");
  assert.equal(state.fullRequests, 1, "the warm-up and the tab did not share one full document");
  // The Overview brief card and Holdings read the same file.
  assert.equal(data.filter(name => name === "brief_projection.json").length, 1,
    "brief_projection.json was downloaded once per reader");
  assert.deepEqual(state.failures, []);
  assert.deepEqual(state.errors, []);
  await page.close();
}

async function testADataBranchAheadOfPagesDoesNotFailTheFirstTab(browser, base) {
  // The first paint reads this origin; everything after it reads the data
  // branch, which is a generation ahead of Pages for most of a session (#367).
  // The first tab opened after a cold load therefore asked the branch for the
  // full document of a generation the branch had already replaced. It
  // re-downloaded it, failed, and showed "这一页的数据没能载入" until the next
  // 60 s poll — measured 57 s, and the message then stayed above the content.
  const NEWER = "2099-01-01T00:00:00Z";
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const state = observe(page);
  await withoutWarmup(page);
  const served = [];
  await page.route(LIVE_DATA_ORIGIN + "**", async route => {
    const name = path.basename(new URL(route.request().url()).pathname);
    served.push(name);
    const body = liveBody(name, (file, json) => {
      if (file !== "dashboard.json" && file !== "overview.json") return;
      json.generated_at = NEWER;
      if (json.generation_id) json.generation_id = NEWER;
    });
    if (body == null) return route.fulfill({ status: 404, body: "not found" });
    await route.fulfill({
      status: 200,
      headers: { "content-type": "application/json; charset=utf-8",
                 "access-control-allow-origin": "*" },
      body,
    });
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  assert.notEqual(await page.evaluate(() => DATA.generated_at), NEWER,
    "fixture: the first paint must come from this origin's older generation");

  await clickTab(page, "drill");
  await waitForTab(page, "drill");
  const panel = page.locator('.panel[data-panel="drill"]');
  assert.equal(await panel.locator(".panel-load-error").count(), 0,
    "a newer generation on the data branch was reported as a failed load");
  assert.ok(await panel.locator("#book-table tbody tr").count() > 0,
    "the tab did not paint from the newer generation");
  assert.deepEqual(await page.evaluate(() =>
    [DATA.generated_at, OVERVIEW_DATA.generated_at]), [NEWER, NEWER],
    "Overview and the full document are not the same generation");
  assert.equal(served.filter(name => name === "dashboard.json").length, 1,
    "the newer full document was downloaded more than once");
  assert.equal(served.filter(name => name === "overview.json").length, 1,
    "resyncing Overview took more than one request");
  assert.deepEqual(state.errors, []);
  await page.close();
}

async function testADataBranchThatNeverAnswersFallsBackToThisOrigin(browser, base) {
  // A route that swallows packets to the second origin leaves `fetch` pending.
  // Nothing bounded it: the tab stayed `aria-busy` (measured: still busy after
  // 30 s) and every poll queued one more pending request, so the fallback to
  // this origin never ran. The read is now bounded and the tab must paint.
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const state = observe(page);
  await withoutWarmup(page);
  let swallowed = 0;
  await page.route(LIVE_DATA_ORIGIN + "**", () => { swallowed += 1; });   // never answered
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);

  await clickTab(page, "drill");
  const panel = page.locator('.panel[data-panel="drill"]');
  assert.equal(await panel.getAttribute("aria-busy"), "true",
    "a tab waiting on its data must say so");
  assert.ok(await panel.locator(".skeleton").isVisible());
  assert.notEqual(
    await panel.evaluate(el => getComputedStyle(el, "::before").content), "none",
    "the busy state has no visible label");
  await waitForTab(page, "drill");
  assert.ok(await panel.locator(".skeleton").isHidden());
  assert.ok(swallowed > 0, "fixture: the data branch was never asked");
  assert.equal(await panel.locator(".panel-load-error").count(), 0,
    "falling back to this origin still ended on the failure message");
  assert.ok(await panel.locator("#book-table tbody tr").count() > 0,
    "the tab did not paint from this origin");
  const asked = swallowed;
  await page.evaluate(() => loadData(false));
  assert.equal(swallowed, asked, "a data branch that timed out was asked again by the next poll");
  assert.deepEqual(state.failures, []);
  assert.deepEqual(state.errors, []);
  await page.close();
}

async function testASidecarFallbackThatNeverAnswersReleasesTheTab(browser, base) {
  // The sidecar's own-origin fallback was the one read left without a deadline
  // (#2643): once it hung, `inFlight` never cleared and the tab stayed
  // `aria-busy` for the rest of the visit, with no error box to retry from.
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const state = observe(page);
  await withoutWarmup(page);
  await page.route(LIVE_DATA_ORIGIN + "**", () => {});                     // never answered
  let held = 0;
  await page.route("**/assets/data/em_news.json*", route => {              // never answered
    if (!route.request().url().startsWith(LIVE_DATA_ORIGIN)) held += 1;
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);

  await clickTab(page, "drill");
  await page.waitForFunction(() => {
    const panel = document.querySelector('.panel[data-panel="drill"]');
    return panel.classList.contains("active") && !panel.hasAttribute("aria-busy");
  }, null, { timeout: 45000 });
  assert.ok(held > 0, "fixture: the sidecar's own-origin fallback was never asked");
  assert.deepEqual(state.errors, []);
  await page.close();
}

async function testAStaleSidecarDoesNotHoldAPaintedTabOnTheNetwork(browser, base) {
  // Every poll marks loaded sidecars stale, so a minute into a visit every tab
  // switch waited for a revalidation round trip before it would paint — with
  // the previous copy of every sidecar already in memory.
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const state = observe(page);
  await withoutWarmup(page);
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "market");
  await waitForTab(page, "market");
  await clickTab(page, "hero");
  await waitForTab(page, "hero");
  await page.evaluate(() => loadData(false));              // a poll: sidecars go stale
  let held = 0;
  await page.route("**/assets/data/macro.json*", () => { held += 1; });   // never answered
  await clickTab(page, "market");
  await page.waitForFunction(() =>
    document.querySelector('.panel[data-panel="market"]').classList.contains("active"));
  for (let i = 0; i < 40 && !held; i += 1) await page.waitForTimeout(50);
  assert.ok(held > 0, "fixture: the stale sidecar was not revalidated at all");
  const panel = page.locator('.panel[data-panel="market"]');
  assert.equal(await panel.getAttribute("aria-busy"), null,
    "a tab with every sidecar in memory waited on a revalidation before painting");
  assert.equal(await page.evaluate(() => !!DATA?.macro), true,
    "the previous sidecar was not applied while its revalidation was in flight");
  assert.deepEqual(state.errors, []);
  await page.close();
}

async function testDailyPnlUsesOneLatestReadingPerMarketSession(browser, base) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const snapshots = [
    { date: "2026-10-07", us_asof: "2026-10-07", hk_asof: "2026-10-07", us_today_change: 90, hk_today_change: -100, us_total_value: 1000, hk_total_value: 2000 },
    { date: "2026-10-08", us_asof: "2026-10-07", hk_asof: "2026-10-08", us_today_change: -100, hk_today_change: 300, us_total_value: 1000, hk_total_value: 2000 },
  ];
  try {
    await stubLiveOrigin(page, { patch: (name, payload) => ["dashboard.json", "overview.json"].includes(name)
      ? { ...payload, snapshots, snapshots_columns: null, fx: { ...(payload.fx || {}), usdhkd: 2 } } : null });
    await page.goto(base);
    await waitForData(page);
    await clickTab(page, "reflect");
    await waitForTab(page, "reflect");
    if (await page.locator("#daily-detail > summary").count()) await page.locator("#daily-detail > summary").click();
    await page.waitForFunction(() => window.echarts?.getInstanceByDom(document.getElementById("chart-daily-pnl")));
    const values = await page.evaluate(() => {
      const chart = window.echarts.getInstanceByDom(document.getElementById("chart-daily-pnl")).getOption();
      return { dates: chart.xAxis[0].data, bars: chart.series[0].data.map(v => v.value),
        cumulative: chart.series[1].data,
        wins: document.getElementById("kpi-windays-sub").textContent,
        best: document.getElementById("kpi-bestday-date").textContent,
        worst: document.getElementById("kpi-worstday-date").textContent };
    });
    assert.deepEqual(values.dates, ["2026-10-07", "2026-10-08"]);
    assert.deepEqual(values.bars, [-150, 150]);
    assert.deepEqual(values.cumulative, [-150, 0]);
    assert.match(values.wins, /1\/2/);
    assert.match(values.best, /10-08/);
    assert.match(values.worst, /10-07/);
  } finally { await page.close(); }
}


// Remembers every string painted on a canvas, as the quad it covers in CSS px.
// A full-canvas clearRect starts a new frame, so what is left is the last one.
function recordCanvasText() {
  const proto = CanvasRenderingContext2D.prototype;
  const frames = new WeakMap();
  window.__canvasText = canvas => (frames.get(canvas) || []).slice();
  const clearRect = proto.clearRect;
  proto.clearRect = function (x, y, w, h) {
    const m = this.getTransform();
    if (Math.abs(w * m.a * h * m.d) >= this.canvas.width * this.canvas.height * 0.9) frames.set(this.canvas, []);
    return clearRect.apply(this, arguments);
  };
  const fillText = proto.fillText;
  proto.fillText = function (text, x, y) {
    const canvas = this.canvas;
    if (canvas && String(text).trim() && this.globalAlpha > 0.05) {
      const m = this.getTransform();
      const size = parseFloat((this.font.match(/([\d.]+)px/) || [0, 10])[1]);
      const width = this.measureText(text).width;
      const x0 = this.textAlign === "center" ? x - width / 2
        : (this.textAlign === "right" || this.textAlign === "end") ? x - width : x;
      const y0 = (this.textBaseline === "top" || this.textBaseline === "hanging") ? y
        : this.textBaseline === "middle" ? y - size / 2
        : this.textBaseline === "bottom" ? y - size : y - size * 0.8;
      const k = canvas.clientWidth ? canvas.width / canvas.clientWidth : 1;
      const at = (px, py) => [(m.a * px + m.c * py + m.e) / k, (m.b * px + m.d * py + m.f) / k];
      if (!frames.has(canvas)) frames.set(canvas, []);
      frames.get(canvas).push({ text: String(text),
        quad: [at(x0, y0), at(x0 + width, y0), at(x0 + width, y0 + size), at(x0, y0 + size)] });
    }
    return fillText.apply(this, arguments);
  };
}

// The last painted frame of every chart in the open view: which strings sit on
// each other, and which run off the canvas.
function chartTextFaults() {
  const overlap = (a, b) => [a, b].every(quad => [0, 1].every(i => {
    const [x1, y1] = quad[i], [x2, y2] = quad[i + 1];
    const length = Math.hypot(x2 - x1, y2 - y1) || 1;
    const along = q => q.map(([x, y]) => (x * -(y2 - y1) + y * (x2 - x1)) / length);
    const pa = along(a), pb = along(b);
    return Math.min(Math.max(...pa), Math.max(...pb)) - Math.max(Math.min(...pa), Math.min(...pb)) >= 1.5;
  }));
  const faults = [], painted = {};
  for (const canvas of document.querySelectorAll(".panel.active canvas")) {
    if (!canvas.clientWidth || !canvas.getClientRects().length) continue;
    const name = canvas.closest("[id]").id;
    const texts = window.__canvasText(canvas);
    painted[name] = texts.map(t => t.text);
    texts.forEach((t, i) => {
      const xs = t.quad.map(p => p[0]), ys = t.quad.map(p => p[1]);
      if (Math.min(...xs) < -1.5 || Math.max(...xs) > canvas.clientWidth + 1.5 ||
          Math.min(...ys) < -1.5 || Math.max(...ys) > canvas.clientHeight + 1.5) {
        faults.push(`${name}: "${t.text}" runs off the canvas`);
      }
      texts.slice(i + 1).forEach(u => {
        const sameSpot = u.text === t.text && Math.hypot(u.quad[0][0] - t.quad[0][0], u.quad[0][1] - t.quad[0][1]) < 1;
        if (!sameSpot && overlap(t.quad, u.quad)) faults.push(`${name}: "${t.text}" is painted over "${u.text}"`);
      });
    });
  }
  return { faults, painted };
}

// 敞口卡：板块占比只在自己那条货币腿里比。旧的合并饼图把美股 USD 金额和港股
// HKD 金额塞进同一个分母，美股 95% 的航天板块画成一条细缝，比例要悬停才看得
// 到。现在每一行都印出腿内占比，条长就是那个数；两腿各自加起来是 100%。
async function testExposureComparesSharesWithinEachLeg(browser, base) {
  const sectors = {
    us: [{ sector: "Crypto / Stablecoin", value: 171.82, pct: 5.43, tickers: ["CRCL"] },
         { sector: "Aerospace", value: 2993.89, pct: 94.57, tickers: ["RKLX", "SPCX", "SPCH"] }],
    hk: [{ sector: "AI / 大模型", value: 26264, pct: 50.71, tickers: ["00100"] },
         { sector: "恒生科技 ETF", value: 20743.2, pct: 40.05, tickers: ["03032", "07226", "03033"] },
         { sector: "新能源", value: 2920, pct: 5.64, tickers: ["02208"] },
         { sector: "Semiconductor ETF", value: 1865, pct: 3.6, tickers: ["07709"] }],
  };
  for (const width of [320, 1280]) {
    const context = await browser.newContext({ viewport: { width, height: 900 } });
    const page = await context.newPage();
    await stubLiveOrigin(page, {
      patch: (_name, payload) => payload.sector_exposure ? {
        ...payload, sector_exposure: sectors,
        concentration: { ...payload.concentration, us: { ...payload.concentration.us,
          valuation: { cost_count: 1, unavailable_count: 1, cost_carried_pct: 25,
            rows: [{ ticker: "TEST", label: "成本结转" },
                   { ticker: "QUOTE", label: "报价估值", source: "fixture", session: "2026-10-30" }] } } },
      } : null,
    });
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    await clickTab(page, "risk");
    await waitForTab(page, "risk");
    const expoFold = page.locator(".reading-fold:has(#exposure-card) > summary");
    if (await expoFold.count()) await expoFold.click();
    await page.waitForSelector("#expo-us .expo-sectors li", { timeout: 10000 });
    const sector = page.locator("#expo-us .expo-sector-btn").first();
    await sector.scrollIntoViewIfNeeded();
    await sector.focus();
    const pop = page.locator("#cw-popover");
    for (const key of ["Enter", "Space"]) {
      await sector.press(key);
      assert.equal(await sector.getAttribute("aria-describedby"), "cw-popover");
      assert.match(await pop.innerText(), /RKLX.*SPCX/);
      assert.equal(await page.locator("#expo-us .expo-seg.is-linked").count(), 1);
      assert.equal(await sector.evaluate(el => el.classList.contains("is-linked")), true);
      await page.keyboard.press("Escape");
      assert(await pop.isHidden());
      assert.equal(await sector.getAttribute("aria-describedby"), null);
      assert(await sector.evaluate(el => el === document.activeElement));
    }
    await sector.press("Enter");
    await page.keyboard.press("Tab");
    assert.equal(await sector.getAttribute("aria-describedby"), null);
    const legs = await page.evaluate(() => ["us", "hk"].map(leg => {
      const root = document.getElementById(`expo-${leg}`);
      return {
        verdict: root.querySelector(".expo-verdict").textContent.trim(),
        stats: [...root.querySelectorAll(".expo-stats dd")].map(dd => dd.textContent.trim()),
        rows: [...root.querySelectorAll(".expo-sectors li")].map(li => {
          const track = li.querySelector(".expo-bar").getBoundingClientRect();
          const fill = li.querySelector(".expo-bar > i").getBoundingClientRect();
          return {
            name: li.querySelector(".expo-sector-name").textContent,
            pct: li.querySelector(".expo-sector-pct").textContent,
            share: fill.width / track.width,
            overflow: li.scrollWidth - li.clientWidth,
          };
        }),
      };
    }));
    const basis = await page.locator("#expo-us .expo-valuation").textContent();
    assert(basis.includes("成本结转 1 只（25.0%）") && basis.includes("无法估值 1 只"));
    await page.locator("#expo-us-val-btn").click();
    const details = await page.locator("#cw-popover").textContent();
    assert(details.includes("QUOTE：报价估值 · fixture · 2026-10-30"));
    assert(details.includes("不代表新鲜度已核验"));
    const label = `${width}px`;
    const [us, hk] = legs;
    assert.deepEqual(us.rows.map(r => r.name), ["Aerospace", "Crypto / Stablecoin"],
      `${label}: the US leg is not ranked by its own share`);
    assert.deepEqual(us.rows.map(r => r.pct), ["94.6%", "5.4%"], `${label}: a share is not printed`);
    assert(Math.abs(us.rows[0].share - 0.9457) < 0.02,
      `${label}: the bar draws ${us.rows[0].share}, the row prints ${us.rows[0].pct}`);
    const hkSum = hk.rows.reduce((sum, r) => sum + parseFloat(r.pct), 0);
    assert(Math.abs(hkSum - 100) < 0.5, `${label}: the HK leg's shares add to ${hkSum}, not 100`);
    for (const leg of legs) {
      assert(leg.verdict && leg.verdict !== "—", `${label}: a leg has no concentration verdict`);
      assert.equal(leg.stats.length, 3, `${label}: a leg lost one of HHI / top two / leveraged`);
      assert.deepEqual(leg.rows.filter(r => r.overflow > 1), [], `${label}: a sector row overflows`);
    }
    assert.equal(await page.locator("#exposure-card canvas").count(), 0,
      `${label}: the exposure card is back to a chart whose shares need a hover`);
    const firstLeg = () => page.locator("#expo-legs [data-rank-id]").first().getAttribute("data-rank-id");
    const handle = page.locator('[data-rank-handle="us"]');
    await handle.press("ArrowRight");
    assert.equal(await firstLeg(), "hk");
    await handle.press("ArrowLeft");
    assert.equal(await firstLeg(), "us");
    if (width === 1280) {
      await handle.scrollIntoViewIfNeeded();
      await page.evaluate(() => Promise.all([...document.querySelectorAll(".expo-leg")]
        .flatMap(el => el.getAnimations().map(m => m.finished))));
      const from = await handle.boundingBox();
      const to = await page.locator('[data-rank-handle="hk"]').boundingBox();
      await page.mouse.move(from.x + 8, from.y + 8);
      await page.mouse.down();
      await page.mouse.move(to.x + 8, to.y + 8, { steps: 4 });
      await page.mouse.up();
      assert.equal(await firstLeg(), "hk", "side-by-side exposure legs should drag horizontally");
    }
    await context.close();
  }
}

async function testNoChartPaintsOneLabelOverAnother(browser, base) {
  // Shapes that used to collide, whatever today's book looks like: a long
  // cumulative window on the daily chart, and small positions sharing a corner
  // of the weight × confidence plot (two of them on the same spot).
  const columns = ["date", "us_total_value", "us_today_change", "hk_total_value", "hk_today_change", "us_asof", "hk_asof"];
  const day = i => new Date(Date.UTC(2026, 5, 9) + i * 86400000).toISOString().slice(0, 10);
  const snapshots = Array.from({ length: 89 }, (_, i) =>
    [day(i), 3000, Math.round(900 * Math.sin(i * 1.7)), 60000, Math.round(-2600 * Math.cos(i * 0.9)), day(i), day(i)]);
  const book = [["BIG", 86, 0.63], ["MID", 52, 0.53], ["AAAA", 3, 0.5], ["BBBB", 3, 0.5], ["CCCC", 5, 0.46],
    ["DDDD", 2, 0.41], ["EEEE", 6, 0.38], ["FFFF", 4, 0.58]].map(([ticker, weight_pct, avg_confidence]) =>
    ({ ticker, region: "us", weight_pct, avg_confidence, n_actions: 2, quadrant: weight_pct >= 20 ? "high_risk" : "low_conv_small" }));
  for (const width of [320, 390, 1280]) {
    const context = await browser.newContext({ viewport: { width, height: 844 } });
    await context.addInitScript(recordCanvasText);
    const page = await context.newPage();
    try {
      await stubLiveOrigin(page, { patch: (name, payload) => ["dashboard.json", "overview.json"].includes(name)
        ? { ...payload, snapshots, snapshots_columns: columns, snapshots_total: 109, weight_confidence: book } : null });
      await page.goto(base);
      await waitForData(page);
      const seen = {};
      // Bars and their value labels travel during the entry animation; judge
      // the frame they come to rest on.
      const settled = async () => {
        let before = "", result = null;
        for (let i = 0; i < 40; i++) {
          await page.waitForTimeout(250);
          result = await page.evaluate(chartTextFaults);
          const now = JSON.stringify(result);
          if (i >= 4 && now === before) break;
          before = now;
        }
        return result;
      };
      // Every position is named without a tap: on the plot, or in the line
      // under it when no side of its bubble is free.
      const unnamed = async painted => {
        const note = await page.evaluate(() => {
          const el = document.getElementById("wc-unlabelled");
          return el.hidden ? "" : el.textContent;
        });
        return book.map(row => row.ticker).filter(ticker => !painted.includes(ticker) && !note.includes(ticker));
      };
      for (const tab of ["drill", "reflect"]) {
        await page.evaluate(t => document.querySelector(`.tab-btn[data-tab="${t}"]`).click(), tab);
        await waitForTab(page, tab);
        if (tab === "drill") {
          if (await page.locator("#changes > summary").count()) await page.locator("#changes > summary").click();
        } else {
          if (await page.locator("#returns-detail > summary").count()) await page.locator("#returns-detail > summary").click();
          if (await page.locator("#daily-detail > summary").count()) await page.locator("#daily-detail > summary").click();
        }
        if (tab === "reflect") await page.locator('[aria-controls="self-grade-card"]').click();
        const result = await settled();
        assert.deepEqual(result.faults, [], `${width}px ${tab}`);
        if (tab === "reflect") {
          // The date axis must also remeasure at the widest history window
          // and when a phone rotates, without hiding the entire date scale.
          await page.evaluate(() => echarts.getInstanceByDom(
            document.getElementById("chart-daily-pnl")).dispatchAction({
            type: "dataZoom", start: 0, end: 100,
          }));
          const full = await settled();
          assert.deepEqual(full.faults, [], `${width}px reflect, full history`);
          assert(full.painted["chart-daily-pnl"].filter(t => /^\d{2}-\d{2}$/.test(t)).length >= 2,
            `${width}px: the date scale disappeared`);
          if (width < 1024) {
            await page.setViewportSize({ width: 844, height: width });
            const turned = await settled();
            assert.deepEqual(turned.faults, [], `${width}px reflect, turned`);
            await page.setViewportSize({ width, height: 844 });
            const restored = await settled();
            assert.deepEqual(restored.faults, [], `${width}px reflect, restored`);
          }
        }
        if (tab === "drill") {
          assert.deepEqual(await unnamed(result.painted["chart-weight-conf"]), [], `${width}px: a position has no name`);
          if (width < 1024) {
            // Turning the phone moves every bubble; the names are placed again
            // for the new plot instead of staying where the old one put them.
            await page.setViewportSize({ width: 844, height: width });
            const turned = await settled();
            assert.deepEqual(turned.faults, [], `${width}px drill, turned`);
            assert.deepEqual(await unnamed(turned.painted["chart-weight-conf"]), [], `${width}px turned: a position has no name`);
            await page.setViewportSize({ width, height: 844 });
            await settled();
          }
        }
        Object.assign(seen, result.painted);
      }
      if (width < 1024) {
        // Nothing inside a view is wider than the view: a card that pushes
        // past its column gives the whole page a sideways scroll.
        for (const tab of ["plan", "reflect"]) {
          await page.evaluate(t => document.querySelector(`.tab-btn[data-tab="${t}"]`).click(), tab);
          await waitForTab(page, tab);
          await page.waitForTimeout(400);
          const extra = await page.evaluate(() => {
            const panel = document.querySelector(".panel.active");
            const events = document.getElementById("timing-events");
            return { panel: panel.scrollWidth - panel.clientWidth,
                     events: events && events.clientWidth ? events.scrollWidth - events.clientWidth : 0 };
          });
          assert.ok(extra.panel <= 1, `${width}px ${tab}: the view scrolls ${extra.panel}px sideways`);
          if (width >= 390) assert.ok(extra.events <= 1, `${width}px ${tab}: the timing table scrolls ${extra.events}px sideways`);
        }
      }
      // The gate measured something: each chart painted the labels it is about.
      for (const chart of ["chart-weight-conf", "chart-ai-winrate", "chart-realized", "chart-daily-pnl"]) {
        assert.ok((seen[chart] || []).length >= 4, `${width}px: ${chart} painted ${JSON.stringify(seen[chart])}`);
      }
      assert.ok(seen["chart-daily-pnl"].includes("累计（近 89 根）"), "the daily chart lost its windowed legend entry");
      assert.ok(seen["chart-daily-pnl"].some(text => /^累计 \S+$/.test(text)), "the right-hand axis lost its title");
      assert.ok(seen["chart-weight-conf"].includes("BIG"), "the largest position lost its name");

    } finally { await context.close(); }
  }
}

async function testButtonDefaultsDoNotOverrideComponentFonts(browser) {
  const page = await browser.newPage({ viewport: { width: 1000, height: 900 } });
  try {
    await page.setContent('<button id="plain">plain</button><button class="refresh-btn btn btn--icon btn--ghost">↻</button>' +
      '<div class="dm-drawer"><button class="dm-close btn btn--icon btn--ghost">×</button></div>' +
      '<button class="dbt-more btn btn--ghost btn--block">more</button><button class="pt-expand btn btn--ghost btn--sm">expand</button>');
    await page.addStyleTag({ path: path.join(ROOT, 'site/assets/css/dashboard.css') });
    const sizes = () => page.evaluate(() => Object.fromEntries(
      ['#plain', '.refresh-btn', '.dm-close', '.dbt-more', '.pt-expand'].map(selector =>
        [selector, getComputedStyle(document.querySelector(selector)).fontSize])));
    assert.deepEqual(await sizes(), { '#plain': '13px', '.refresh-btn': '13px',
      '.dm-close': '13px', '.dbt-more': '13px', '.pt-expand': '12px' });
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal((await sizes())['.dm-close'], '13px');
  } finally { await page.close(); }
}

async function testGoldHistoryDetailsExpandFromOneLine(browser, base) {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const summary = "伦敦金历史使用 COMEX 期货补位 · 美元兑人民币历史沿用上次数据";
  const advisory = "沿用 106 个已结算点；最大新旧偏差 1.45%（2026-07-30，源 eastmoney_gc00y_fallback）";
  try {
    await stubLiveOrigin(page, {
      patch: (name, payload) => {
        if (!["overview.json", "dashboard.json"].includes(name)) return null;
        payload.gold_dca = {
          nav: 3, principal_invested: 100, avg_cost: 3.2, fund_code: "000217", fund_name: "黄金",
          projection: [{ days: 20, avg_cost: 3.15, breakeven_upside_pct: 5.0 }],
          london: {
            xau_usd: 2000, usdcny: 7, hist_summary: summary, hist_advisory: advisory,
            dca_equiv: {
              avg_cost_usd_oz: 1950, spot_usd_oz: 2000, breakeven_upside_pct: -2.5, pnl_pct: 2.5,
              projection: [{ days: 20, avg_cost_usd_oz: 1960, breakeven_upside_pct: -2.0 }],
            },
          },
        };
        return payload;
      },
    });
    await page.goto(base + "#overview");
    await page.locator(".reading-fold:has(#gold-london) > summary").click();
    // D-2: zero nested fold-inline disclosures inside #gold-dca-card.
    assert.equal(await page.locator("#gold-dca-card details.fold-inline").count(), 0);
    // History note opens via ClawockPopover (hover/focus/click) without pushing layout.
    const trigger = page.locator('#gold-london button[data-popover-target="gold-hist-pop"]');
    await trigger.waitFor({ state: "visible" });
    assert.equal((await trigger.innerText()).trim(), summary);
    const pop = page.locator("#cw-popover");
    assert.equal(await pop.isVisible(), false);
    await trigger.click();
    await pop.waitFor({ state: "visible" });
    assert.equal(await pop.getByText(advisory).isVisible(), true);
    await page.keyboard.press("Escape");
    assert.equal(await pop.isVisible(), false);
    // Bottom R-63 .seg switches cleanly between 定投摊薄测算 and 伦敦金模拟对照.
    const segProj = page.locator('#gold-calc-seg button[data-gold-tab="proj"]');
    const segLondon = page.locator('#gold-calc-seg button[data-gold-tab="london"]');
    assert.equal(await segProj.getAttribute("aria-pressed"), "true");
    assert.equal(await page.locator("#gold-calc-proj").isVisible(), true);
    assert.equal(await page.locator("#gold-calc-london").isVisible(), false);
    await segLondon.click();
    assert.equal(await segLondon.getAttribute("aria-pressed"), "true");
    assert.equal(await page.locator("#gold-calc-london").isVisible(), true);
    assert.equal(await page.locator("#gold-calc-proj").isVisible(), false);
  } finally {
    await page.close();
  }
}

async function testSessionMoneyAndPassiveCoverageAreExplicit(browser, base) {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  try {
    await stubLiveOrigin(page, { patch: (name, payload) => {
      if (name !== "dashboard.json") return null;
      payload.decision_metrics = {
        active: {win_rate: 0.5714, n_episodes: 14}, passive: {win_rate: 0.1923, n_episodes: 26},
        coverage_active: {episodes_total: 22, episodes_graded: 14, episodes_partial: 0,
          episodes_not_triggered: 6, episodes_unresolved: 2,
          unresolved_reasons: {not_triggered: 7, market_closed: 2, "pending:session_not_final": 1}},
        coverage_passive: {episodes_total: 29, episodes_graded: 20, episodes_partial: 6,
          episodes_unresolved: 3, graded_pct: 89.7,
          unresolved_reasons: {market_closed: 2, "pending:session_not_final": 1}},
      };
      const holding = (payload.holdings.hk || [])[0];
      if (holding) { holding.today_change = -85; holding.today_change_pct = 2.73; }
      return payload;
    } });
    await page.goto(base + "#reflect", { waitUntil: "domcontentloaded" });
    await waitForTab(page, "reflect");
    const coverage = await page.locator("#plan-winrate-sub").textContent();
    assert.match(coverage, /被动胜率 19\.23%（n=26）/);
    assert.match(coverage, /20 可判 \/ 6 半判 \/ 29 总数；0 全部未触发 \/ 3 待判/);
    assert.match(coverage, /89\.7%/);
    assert.match(coverage, /8 条没进胜率：6 条全部未触发 \/ 2 条待判/);
    assert.match(coverage, /未触发 7 \/ 休市 2 \/ 未收盘 1/);
    await clickTab(page, "drill");
    await waitForTab(page, "drill");
    const book = await page.locator("#book-tbody").textContent();
    assert.match(book, /当日/);
    assert.match(book, /2\.73%/);
    const detail = await page.evaluate(() => {
      const holding = Object.values(DATA.holdings).flat()
        .find(h => h.today_change_pct === 2.73);
      return document.getElementById("book-tbody")._bookDetailBuilders.get(holding.ticker)();
    });
    assert.match(detail, /当日盈亏/);
    assert.match(detail, /标的涨跌/);
  } finally { await page.close(); }
}

async function testBenchmarkScoresShowBothDenominators(browser, base) {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  try {
    await stubLiveOrigin(page, { patch: (name, payload) => {
      if (name !== "decision_audit.json") return payload;
      payload.episode_backtest = { horizons: { t1: {
        passive: { avg_benefit_pct: -3, excess_benefit_pct: 2, n_episodes: 4,
          benchmark_n_episodes: 2, benchmark_coverage_pct: 50,
          benchmark_paired_calls: 3, benchmark_settled_calls: 10,
          benchmark_call_coverage_pct: 30 },
        followed_active: { avg_benefit_pct: 1, excess_benefit_pct: null,
          n_episodes: 2, benchmark_n_episodes: 0, benchmark_coverage_pct: 0,
          benchmark_paired_calls: 0, benchmark_settled_calls: 2,
          benchmark_call_coverage_pct: 0 },
      } } };
      return payload;
    } });
    await page.goto(base + "#reflect", { waitUntil: "domcontentloaded" });
    await waitForTab(page, "reflect");
    await page.locator('[aria-controls="self-grade-card"]').click();
    await page.waitForSelector(".benchmark-scorecard tbody tr");
    const rows = await page.locator(".benchmark-scorecard tbody tr").allTextContents();
    assert.equal(rows.length, 5);
    assert.match(rows[2], /−3\.00%2\.00pp50\.00% \(2\/4\)30\.00% \(3\/10\)/);
    assert.match(rows[4], /1\.00%—pp0\.00% \(0\/2\)/);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
}

async function testPeerDivergenceNamesEachQuoteSession(browser, base) {
  const page = await browser.newPage();
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "market");
  await waitForTab(page, "market");
  const result = await page.evaluate(() => {
    DATA.build_status = { markets: { us: { newest_quote_session: "2026-10-16" } } };
    DATA.peer_divergence = { items: [{ ticker: "RKLX", region: "us", session: "2026-10-14",
      self_pct_1d: -5, peer_pct_1d: 2, divergence_pp: 7, best_peer: "RKLB" }] };
    refreshTab("market");
    return { label: document.getElementById("peer-div-asof").textContent,
      color: getComputedStyle(document.getElementById("peer-div-asof")).color,
      warning: getComputedStyle(document.documentElement).getPropertyValue("--warning").trim(),
      row: document.getElementById("peer-div-list").textContent };
  });
  assert.match(result.label, /2026-10-14 收盘 1d.*持仓已是 2026-10-16/);
  const rgb = result.warning.match(/[a-f0-9]{2}/gi).map(hex => parseInt(hex, 16));
  assert.equal(result.color, `rgb(${rgb.join(", ")})`);
  assert.match(result.row, /RKLX · 2026-10-14/);
  await page.close();
}

async function testOverviewRailIslandMorphsCompactAndExpanded(browser, base) {
  const errors = [];
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, reducedMotion: "no-preference",
  });
  const page = await context.newPage();
  page.on("pageerror", error => errors.push(error.message));
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  const summary = page.locator("#hero-rail summary");
  const read = () => page.evaluate(() => {
    const fold = document.querySelector("#hero-rail details");
    const summary = fold.querySelector("summary");
    const grid = fold.querySelector(".hero-rail-grid");
    const visibleNumbers = root => {
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      let text = "";
      while (walker.nextNode()) {
        const node = walker.currentNode;
        const parent = node.parentElement;
        if (!parent || !parent.offsetWidth || !parent.getClientRects().length) continue;
        if (parent.closest("details:not([open])") && !parent.closest("summary")) continue;
        text += " " + node.nodeValue;
      }
      return (text.match(/\d+(?:[.,]\d+)?/g) || []).length;
    };
    return {
      open: fold.open,
      summaryTop: summary.getBoundingClientRect().top,
      summaryHeight: summary.getBoundingClientRect().height,
      foldHeight: fold.getBoundingClientRect().height,
      folded: Math.abs(fold.getBoundingClientRect().height -
        summary.getBoundingClientRect().height) <= 1,
      cells: fold.open
        ? [...grid.querySelectorAll(".hero-rail-cell")].filter(cell => cell.offsetWidth).length : 0,
      peekNumbers: (summary.querySelector(".hr-peek")?.textContent.match(/\d+(?:[.,]\d+)?/g) || []).length,
      visibleNumbers: visibleNumbers(document.getElementById("hero-rail")),
      overflow: document.documentElement.scrollWidth - innerWidth,
      animations: fold.getAnimations().length,
      inlineOverflow: fold.style.overflow,
      focus: document.activeElement === summary,
    };
  });
  const settle = () => page.waitForFunction(() => {
    const fold = document.querySelector("#hero-rail details");
    return fold && fold.getAnimations().length === 0 && fold.style.overflow === "";
  });
  const summaryContrast = () => page.evaluate(() => {
    const parse = value => {
      const match = value.match(/rgba?\(([^)]+)\)/);
      if (!match) return null;
      const parts = match[1].split(",").map(Number);
      return [parts[0], parts[1], parts[2], parts[3] ?? 1];
    };
    const luminance = ([r, g, b]) => {
      const channel = value => {
        value /= 255;
        return value <= 0.03928 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4);
      };
      return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
    };
    const summary = document.querySelector("#hero-rail summary");
    let background = null;
    for (let node = summary; node && !background; node = node.parentElement) {
      const bg = parse(getComputedStyle(node).backgroundColor);
      if (bg && bg[3] === 1) background = bg;
    }
    return [...summary.querySelectorAll("*")]
      .filter(el => el.children.length === 0 && el.textContent.trim() && el.offsetWidth)
      .map(el => {
        const foreground = parse(getComputedStyle(el).color);
        const la = luminance(foreground), lb = luminance(background);
        return {
          text: el.textContent.trim(),
          ratio: (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05),
        };
      });
  });

  await summary.scrollIntoViewIfNeeded();
  const closed = await read();
  assert.equal(closed.open, false, "the rail island starts compact");
  assert.equal(closed.folded, true, "compact rail keeps its breakdown folded");
  assert.equal(closed.cells, 0);
  assert.equal(closed.peekNumbers, 1, "compact rail exposes one primary metric");
  assert.equal(closed.visibleNumbers, 1, "compact rail paints only one number");
  assert(closed.summaryHeight >= 44, `rail summary is ${closed.summaryHeight}px tall`);
  let ratios = await summaryContrast();
  assert(ratios.length >= 3 && ratios.every(row => row.ratio >= 4.5),
    "dark rail summary contrast: " + JSON.stringify(ratios));

  // Keyboard opens it. Instrument the WAAPI call so the morph is measured,
  // not inferred from a class name.
  await page.evaluate(() => {
    const fold = document.querySelector("#hero-rail details");
    window.__railAnims = [];
    const native = fold.animate.bind(fold);
    fold.animate = (frames, options) => {
      window.__railAnims.push({ frames, options });
      return native(frames, options);
    };
  });
  await summary.focus();
  await page.keyboard.press("Enter");
  await settle();
  const open = await read();
  assert.equal(open.open, true);
  assert.equal(open.folded, false);
  assert.equal(open.cells, 4, "expanding reveals all four breakdown cells");
  assert(open.visibleNumbers >= closed.visibleNumbers + 8,
    `expanded rail should expose the secondary numbers (${closed.visibleNumbers} -> ${open.visibleNumbers})`);
  assert.equal(open.focus, true, "focus stays on the summary after keyboard open");
  assert(Math.abs(open.summaryTop - closed.summaryTop) <= 1, "expanding moves the summary");
  assert(open.foldHeight > closed.foldHeight);
  assert.equal(open.overflow, 0);
  assert.equal(open.inlineOverflow, "");
  const anims = await page.evaluate(() => window.__railAnims);
  assert.equal(anims.length, 1, "the morph runs one in-place height animation");
  assert(anims[0].options.duration <= 250, "morph duration exceeds the 250ms cap");
  assert(/linear\(|cubic-bezier/.test(anims[0].options.easing), "morph must read an easing token");
  ratios = await summaryContrast();
  assert(ratios.length >= 2 && ratios.every(row => row.ratio >= 4.5),
    "dark open summary contrast: " + JSON.stringify(ratios));

  // A refresh re-render keeps the open state and the summary focus.
  await summary.focus();
  await page.evaluate(() => { refreshTab("hero"); });
  await settle();
  const persisted = await read();
  assert.equal(persisted.open, true, "re-render collapses the rail");
  assert.equal(persisted.folded, false);
  assert.equal(persisted.cells, 4);
  assert.equal(persisted.focus, true, "re-render drops focus from the rail summary");

  await summary.click();
  await settle();
  const closedAgain = await read();
  assert.equal(closedAgain.open, false);
  assert.equal(closedAgain.folded, true);
  assert.equal(closedAgain.cells, 0);
  assert(Math.abs(closedAgain.summaryTop - closed.summaryTop) <= 1);
  assert.equal(closedAgain.inlineOverflow, "");

  // Reversing mid-morph ends in the compact state without a stuck inline height.
  await page.evaluate(() => {
    const fold = document.querySelector("#hero-rail details");
    window.__railAnims = [];
    const native = fold.animate.bind(fold);
    fold.animate = (frames, options) => {
      window.__railAnims.push(options);
      return native(frames, options);
    };
    const button = document.querySelector("#hero-rail summary");
    button.click();
    button.click();
  });
  await settle();
  const reversed = await read();
  assert.equal(reversed.open, false, "a second click mid-open must reverse to compact");
  assert.equal(reversed.folded, true);
  assert.equal(reversed.inlineOverflow, "");
  assert.equal(reversed.overflow, 0);

  // Light theme contrast for the summary.
  await page.emulateMedia({ colorScheme: "light" });
  ratios = await summaryContrast();
  assert(ratios.length >= 3 && ratios.every(row => row.ratio >= 4.5),
    "light rail summary contrast: " + JSON.stringify(ratios));

  // Reduced motion: no animation, information still reachable.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.evaluate(() => {
    const fold = document.querySelector("#hero-rail details");
    window.__railAnims = [];
    const native = fold.animate.bind(fold);
    fold.animate = (frames, options) => {
      window.__railAnims.push(options);
      return native(frames, options);
    };
  });
  await summary.click();
  const reducedOpen = await read();
  assert.equal(reducedOpen.open, true);
  assert.equal(reducedOpen.folded, false);
  assert.equal(reducedOpen.cells, 4);
  assert.equal(reducedOpen.animations, 0);
  assert.equal(await page.evaluate(() => window.__railAnims.length), 0);
  await summary.click();
  assert.equal((await read()).open, false);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  assert.deepEqual(errors, []);
  await context.close();

  // Without WAAPI (or our binding), the native details element still toggles.
  const fallback = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await fallback.addInitScript(() => { Element.prototype.animate = undefined; });
  await stubLiveOrigin(fallback);
  await fallback.goto(base, { waitUntil: "networkidle" });
  await waitForData(fallback);
  await fallback.locator("#hero-rail summary").click();
  const nativeOpen = await fallback.evaluate(() => {
    const fold = document.querySelector("#hero-rail details");
    return {
      open: fold.open,
      visible: fold.querySelector(".hero-rail-grid").offsetHeight > 0,
      overflow: document.documentElement.scrollWidth - innerWidth,
    };
  });
  assert.equal(nativeOpen.open, true);
  assert.equal(nativeOpen.visible, true);
  assert.equal(nativeOpen.overflow, 0);
  await fallback.locator("#hero-rail summary").click();
  assert.equal(await fallback.locator("#hero-rail details").evaluate(fold => fold.open), false);
  await fallback.close();
}

async function testDashboardTraysKeepTheirSummariesAnchored(browser, base) {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, hasTouch: true });
  await stubLiveOrigin(page);
  await page.goto(base);
  await waitForData(page);
  await clickTab(page, "drill");
  await waitForTab(page, "drill");

  await page.locator("#changes > summary").click();
  for (const id of ["shadow-portfolio-toggle"]) {
    const button = page.locator("#" + id);
    const trayId = await button.getAttribute("aria-controls");
    const tray = page.locator("#" + trayId);
    await button.scrollIntoViewIfNeeded();
    const settled = () => page.waitForFunction(id =>
      !document.getElementById(id).getAnimations().length, trayId);
    const read = () => button.evaluate(el => {
      const body = document.getElementById(el.getAttribute("aria-controls"));
      return {
        top: el.getBoundingClientRect().top,
        open: el.getAttribute("aria-expanded") === "true",
        excluded: body.hidden && body.inert,
        rendered: getComputedStyle(body).display !== "none",
        animating: body.getAnimations().length > 0,
      };
    });

    const closed = await read();
    assert(closed.excluded && !closed.rendered, id + " starts collapsed");
    await button.tap();
    await settled();
    const open = await read();
    assert(open.open && open.rendered && !open.excluded, id + " exposes its details");
    assert.equal(open.top, closed.top, id + " does not move on open");

    // A close updates accessibility immediately. Reversing it before its
    // display transition finishes must keep the tray in flow.
    const exit = await button.evaluate(el => {
      const body = document.getElementById(el.getAttribute("aria-controls"));
      el.click();
      const closing = body.hidden && body.inert && getComputedStyle(body).display !== "none";
      el.click();
      return closing;
    });
    assert(exit, id + " has a visible but inert exit");
    await settled();
    assert((await read()).open, id + " reopens during exit");

    await button.press("Enter");
    const keyboard = await read();
    assert(keyboard.excluded && !keyboard.rendered && !keyboard.animating,
      id + " closes immediately from the keyboard");

    await page.emulateMedia({ reducedMotion: "reduce" });
    await button.tap();
    const reduced = await read();
    assert(reduced.open && reduced.rendered && !reduced.animating,
      id + " opens immediately with reduced motion");
    await button.tap();
    assert(!(await read()).rendered, id + " closes immediately with reduced motion");
    await page.emulateMedia({ reducedMotion: "no-preference" });
  }
  await page.close();
}

async function testBookViewMenuAndHeaderSort(browser, base) {
  // Desktop: one anchored view popover modelled on .site-menu; column sorting
  // lives in the table headers with a conditional restore-default ghost action.
  const desktop = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await desktop.newPage();
  await stubLiveOrigin(page);
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await clickTab(page, "drill");
  await page.waitForTimeout(300);

  // Legacy chip row / custom sort select / bottom sheet are gone.
  assert.equal(await page.locator("#book-filters").count(), 0);
  assert.equal(await page.locator("#book-sort").count(), 0);
  assert.equal(await page.locator("#book-sort-menu").count(), 0);
  assert.equal(await page.locator(".cw-select").count(), 0);
  assert.equal(await page.locator(".cw-select-scrim").count(), 0);
  assert.equal(await page.locator("#book-card .filter-tab").count(), 0);

  // Desktop (>=901px) uses the unified #book-view-seg segmented control; mobile keeps #book-view popover.
  const seg = page.locator("#book-view-seg");
  const segAll = seg.locator('[data-view="all"]');
  const segAlert = seg.locator('[data-view="alert"]');
  assert.equal(await seg.isVisible(), true, "desktop must show #book-view-seg");
  assert.equal(await page.locator("#book-view").isHidden(), true, "desktop hides mobile #book-view popover");
  assert.equal(await segAll.getAttribute("aria-pressed"), "true");
  assert.equal(await segAlert.getAttribute("aria-pressed"), "false");

  // sr-only bridge selects stay hidden (display:none, 0x0) and keep only all/alert.
  const hiddenSelects = await page.evaluate(() => ["book-filter", "dm-ticker"].map(id => {
    const el = document.getElementById(id);
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return { id, display: cs.display, w: r.width, h: r.height };
  }));
  for (const s of hiddenSelects) {
    assert.equal(s.display, "none", `${s.id} must remain display:none`);
    assert.equal(s.w, 0);
    assert.equal(s.h, 0);
  }
  const filterOptions = await page.locator("#book-filter option").evaluateAll(opts =>
    opts.map(opt => [opt.value, opt.textContent.trim()]));
  assert.deepEqual(filterOptions, [["all", "全部持仓"], ["alert", "需处理"]]);

  const optionState = () => page.evaluate(() =>
    [...document.querySelectorAll("#book-view-panel [data-view]")].map(opt => ({
      view: opt.dataset.view,
      label: opt.querySelector(".view-menu-label")?.textContent.trim(),
      n: opt.querySelector(".n")?.textContent.trim(),
      selected: opt.getAttribute("aria-selected"),
      current: opt.classList.contains("is-current"),
      disabled: opt.disabled,
    })));
  const initialOptions = await optionState();
  assert.equal(initialOptions.length, 2);
  assert.deepEqual(initialOptions.map(o => o.label), ["全部持仓", "需处理"]);
  assert.deepEqual(initialOptions.map(o => o.selected), ["true", "false"]);
  assert.deepEqual(initialOptions.map(o => o.current), [true, false]);
  const totalRows = await page.locator("#book-tbody .book-row").count();
  assert.match(initialOptions[0].n, /^\d+$/);
  assert.equal(Number(initialOptions[0].n), totalRows);
  assert.match(initialOptions[1].n, /^\d+$/);
  assert.equal(await page.locator("#book-result").textContent(), "");
  assert.equal(await page.locator("#book-result").isHidden(), true,
    "the all-holdings view hides the duplicate tool-row count");

  // Desktop keyboard ArrowRight / Home / End switches #book-view-seg and filters rows + heat map.
  await segAll.focus();
  await page.keyboard.press("ArrowRight");
  await page.waitForTimeout(150);
  assert.equal(await segAlert.getAttribute("aria-pressed"), "true");
  assert.equal(await segAll.getAttribute("aria-pressed"), "false");
  assert.equal(await page.locator("#book-filter").inputValue(), "alert");
  assert.match(await page.locator("#book-result").textContent(), /^需处理 · \d+\/\d+$/);
  const alertState = await optionState();
  assert.deepEqual(alertState.map(o => o.selected), ["false", "true"]);
  assert.deepEqual(alertState.map(o => o.current), [false, true]);
  const alertCount = Number(alertState.find(o => o.view === "alert").n);
  const visibleAfterAlert = await page.evaluate(() =>
    [...document.querySelectorAll("#book-tbody .book-row")].filter(r => !r.hidden).length);
  assert.equal(visibleAfterAlert, alertCount, "visible rows must match the alert count");
  const heatAfterAlert = await page.evaluate(() =>
    [...document.querySelectorAll("#book-heat .bh-row:not(.bh-head) .bh-tk")]
      .map(el => el.textContent.trim()).filter(Boolean));
  const tickersAfterAlert = await page.evaluate(() =>
    [...document.querySelectorAll("#book-tbody .book-row")].filter(r => !r.hidden).map(r => r.dataset.ticker));
  assert(heatAfterAlert.every(t => tickersAfterAlert.includes(t)),
    "heat map must follow the alert filter");
  await page.keyboard.press("Home");
  await page.waitForTimeout(150);
  assert.equal(await segAll.getAttribute("aria-pressed"), "true");
  assert.equal(await page.locator("#book-filter").inputValue(), "all");
  assert.equal(await page.locator("#book-result").isHidden(), true);

  // Mobile (<=900px) preserves the anchored glass popover (#book-view) with full listbox keyboard UX.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(150);
  assert.equal(await seg.isHidden(), true, "mobile hides desktop #book-view-seg");
  const trigger = page.locator("#book-view-trigger");
  const details = page.locator("#book-view");
  const panel = page.locator("#book-view-panel");
  assert.equal(await trigger.getAttribute("aria-haspopup"), "listbox");
  assert.equal(await trigger.getAttribute("aria-controls"), "book-view-panel");
  assert.equal(await trigger.getAttribute("aria-label"), "持仓显示范围");
  assert.equal(await details.evaluate(el => el.open), false);
  assert.equal(await panel.isHidden(), true);
  assert.equal((await page.locator("#book-view-label").textContent()).trim(), "全部持仓");
  assert.equal(await page.locator("#book-card .card-head details.site-menu").count(), 1,
    "the card head holds one popover trigger");
  assert.equal(await page.locator("#book-card .card-head .site-menu-panel").count(), 1);

  const closedTrigger = await trigger.evaluate(el => {
    const cs = getComputedStyle(el);
    return {
      background: cs.backgroundColor, borderWidth: cs.borderTopWidth,
      borderColor: cs.borderTopColor, radius: cs.borderRadius,
      display: cs.display, height: el.offsetHeight,
    };
  });
  assert(closedTrigger.background === "rgba(0, 0, 0, 0)" &&
    closedTrigger.borderWidth === "1px" &&
    /rgba\(0, 0, 0, 0\)|transparent/.test(closedTrigger.borderColor) &&
    closedTrigger.radius === "10px" && closedTrigger.height >= 44,
  `closed view trigger must match the quiet topbar site-menu-btn exemplar: ${JSON.stringify(closedTrigger)}`);

  // Keyboard opens onto the selected option and anchors the panel to its trigger.
  await trigger.focus();
  const wrapTopBefore = await page.locator("#book-table").evaluate(el =>
    el.closest(".table-wrap").getBoundingClientRect().top);
  const layoutState = () => page.evaluate(() => ({
    wrapTop: Math.round(document.querySelector("#book-card .table-wrap").getBoundingClientRect().top),
    toolsTop: Math.round(document.querySelector(".book-tools").getBoundingClientRect().top),
    toolsHeight: Math.round(document.querySelector(".book-tools").getBoundingClientRect().height),
    scrollY: Math.round(scrollY),
    bodyClass: document.body.className,
    bodyOverflow: getComputedStyle(document.body).overflow,
  }));
  const layoutBefore = await layoutState();
  await page.keyboard.press("Enter");
  await panel.waitFor({ state: "visible" });
  await panel.evaluate(el => Promise.all(el.getAnimations().map(a => a.finished)));
  assert.equal(await details.evaluate(el => el.open), true);
  assert.equal(await panel.isVisible(), true);
  assert.equal(await page.evaluate(() => document.activeElement?.dataset?.view), "all",
    "Enter opens the view menu on the selected option");
  assert.equal(await page.locator("#book-table").evaluate(el =>
    el.closest(".table-wrap").getBoundingClientRect().top), wrapTopBefore,
  "opening the view menu must not reflow the page");
  assert.deepEqual(await layoutState(), layoutBefore, "the anchored view menu must float above static layout");

  const menuPaint = await page.evaluate(() => {
    const panel = document.getElementById("book-view-panel");
    const trigger = document.getElementById("book-view-trigger");
    const p = panel.getBoundingClientRect();
    const t = trigger.getBoundingClientRect();
    const pcs = getComputedStyle(panel);
    const tcs = getComputedStyle(trigger);
    const options = [...panel.querySelectorAll('[role="option"]')].map(opt => {
      const r = opt.getBoundingClientRect();
      const cs = getComputedStyle(opt);
      const after = getComputedStyle(opt, "::after");
      return {
        view: opt.dataset.view, left: r.left, right: r.right, top: r.top, bottom: r.bottom,
        height: r.height, background: cs.backgroundColor, after: after.content,
        scrollWidth: opt.scrollWidth, clientWidth: opt.clientWidth,
      };
    });
    return {
      panel: { left: p.left, right: p.right, top: p.top, bottom: p.bottom,
        width: p.width, height: p.height, position: pcs.position,
        background: pcs.backgroundColor, blur: pcs.backdropFilter,
        borderWidth: pcs.borderTopWidth, borderColor: pcs.borderTopColor,
        radius: pcs.borderRadius, shadow: pcs.boxShadow,
        placement: panel.getAttribute("data-placement") },
      trigger: { right: t.right, bottom: t.bottom, background: tcs.backgroundColor,
        color: tcs.color, border: tcs.borderTopColor,
        chevron: getComputedStyle(trigger.querySelector(".site-menu-chevron")).transform },
      gap: p.top - t.bottom, align: Math.abs(p.right - t.right),
      options,
      scrims: document.querySelectorAll(".cw-select-scrim, .cw-select-menu, [data-placement='sheet']").length,
    };
  });
  assert.equal(menuPaint.panel.position, "absolute", "view menu must anchor to the trigger");
  assert.equal(menuPaint.panel.placement, null, "view menu has no data-placement sheet/top state");
  assert.notEqual(menuPaint.panel.background, "rgba(0, 0, 0, 0)");
  assert.equal(menuPaint.panel.borderWidth, "1px");
  assert.equal(menuPaint.panel.radius, "10px");
  assert.match(menuPaint.panel.blur, /blur\(10px\).*saturate\(1\.4\)/);
  assert(menuPaint.align <= 1, `view menu must right-align to its trigger: ${JSON.stringify(menuPaint)}`);
  assert(menuPaint.gap >= 0 && menuPaint.gap <= 12, `view menu anchor gap: ${JSON.stringify(menuPaint)}`);
  assert(menuPaint.panel.left >= 0 && menuPaint.panel.right <= 390 && menuPaint.panel.bottom <= 844);
  assert.equal(menuPaint.scrims, 0, "the view menu must not mount a scrim or sheet");
  assert.notEqual(menuPaint.trigger.background, closedTrigger.background,
    "open trigger uses the --glass-lens state");
  assert.notEqual(menuPaint.trigger.chevron, "none", "open trigger rotates its chevron");
  assert.equal(menuPaint.options.length, 2);
  for (const opt of menuPaint.options) {
    assert(opt.height >= 44, `view option is ${opt.height}px tall`);
    assert(opt.scrollWidth <= opt.clientWidth + 1, "view option clipped");
    if (opt.view === "all") {
      assert.equal(opt.after.replaceAll('"', ""), "✓", "current option shows the accent check");
      assert.equal(opt.background, "rgba(0, 0, 0, 0)", "current option stays quiet transparent like topbar site-menu");
    }
  }

  // Arrow navigation and Escape keep focus inside the listbox and return it.
  await page.keyboard.press("ArrowDown");
  assert.equal(await page.evaluate(() => document.activeElement?.dataset?.view), "alert");
  await page.keyboard.press("ArrowUp");
  assert.equal(await page.evaluate(() => document.activeElement?.dataset?.view), "all");
  await page.keyboard.press("End");
  assert.equal(await page.evaluate(() => document.activeElement?.dataset?.view), "alert");
  await page.keyboard.press("Home");
  assert.equal(await page.evaluate(() => document.activeElement?.dataset?.view), "all");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await page.waitForTimeout(150);
  assert.equal(await details.evaluate(el => el.open), false);
  assert.equal(await panel.isHidden(), true);
  assert.equal(await page.evaluate(() => document.activeElement?.id), "book-view-trigger",
    "focus returns to the trigger after selecting a view");
  assert.equal((await page.locator("#book-view-label").textContent()).trim(), "需处理");
  assert.equal(await page.locator("#book-filter").inputValue(), "alert");
  assert.match(await page.locator("#book-result").textContent(), /^需处理 · \d+\/\d+$/);

  // Space opens on the current selection; Escape and Tab close and restore focus.
  await page.keyboard.press(" ");
  await page.waitForTimeout(120);
  assert.equal(await details.evaluate(el => el.open), true);
  assert.equal(await page.evaluate(() => document.activeElement?.dataset?.view), "alert");
  await page.keyboard.press("Escape");
  await page.waitForTimeout(100);
  assert.equal(await details.evaluate(el => el.open), false);
  assert.equal(await page.evaluate(() => document.activeElement?.id), "book-view-trigger",
    "Escape closes the view menu and focuses the trigger");
  await page.keyboard.press("ArrowDown");
  await page.waitForTimeout(100);
  assert.equal(await details.evaluate(el => el.open), true);
  await page.keyboard.press("Tab");
  await page.waitForTimeout(100);
  assert.equal(await details.evaluate(el => el.open), false);
  assert.equal(await page.evaluate(() => document.activeElement?.id), "book-view-trigger",
    "Tab closes the view menu and restores focus to the trigger");

  // Mouse click outside closes without changing the selection.
  await trigger.click();
  await page.waitForTimeout(100);
  assert.equal(await panel.isVisible(), true);
  await page.locator("#book-card h3").click();
  await page.waitForTimeout(100);
  assert.equal(await panel.isHidden(), true);
  assert.equal(await page.locator("#book-filter").inputValue(), "alert");

  // Return to all through the menu, then restore desktop viewport for header sort checks.
  await trigger.click();
  await panel.locator('[data-view="all"]').click();
  await page.waitForTimeout(150);
  assert.equal((await page.locator("#book-view-label").textContent()).trim(), "全部持仓");
  assert.equal(await page.locator("#book-filter").inputValue(), "all");
  assert.equal(await page.locator("#book-result").textContent(), "");
  assert.equal(await page.locator("#book-result").isHidden(), true);

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForTimeout(150);

  // Column sorting (table headers) shows the restore ghost only while active.
  const defaultSort = page.locator("#book-default-sort");
  assert.equal(await defaultSort.isHidden(), true);
  assert.equal((await defaultSort.textContent()).trim(), "恢复默认排序");
  assert.equal(await defaultSort.getAttribute("title"), "恢复默认排序（需动作优先）");
  assert.equal(await defaultSort.getAttribute("aria-label"), "恢复默认排序（需动作优先）");
  const defaultOrder = await page.locator("#book-tbody .book-row").evaluateAll(rows =>
    rows.map(row => row.dataset.ticker));
  const priceHead = page.locator('#book-table thead th[data-sort="current_price"]');
  await priceHead.locator("button").click();
  await page.waitForTimeout(150);
  assert.equal(await priceHead.getAttribute("aria-sort"), "descending");
  assert.equal(await defaultSort.isVisible(), true);
  assert.equal(await priceHead.locator(".arr").innerText(), "▼");
  const basis = await page.locator("#book-meta").evaluate(el => ({
    text: el.textContent.trim(), title: el.title, width: el.offsetWidth,
  }));
  assert(basis.width > 0 && basis.title === "金额按本币显示" &&
    /^(按 USD 等值排序（显示本币）|无汇率，按币种分组排序)$/.test(basis.text),
  `sort basis note must stay visible text with the full currency basis in title: ${JSON.stringify(basis)}`);
  await priceHead.locator("button").click();
  await page.waitForTimeout(150);
  assert.equal(await priceHead.getAttribute("aria-sort"), "ascending");
  assert.equal(await priceHead.locator(".arr").innerText(), "▲");
  assert.match(await page.locator("#book-meta").textContent(),
    /^(按 USD 等值排序（显示本币）|无汇率，按币种分组排序)$/);
  await defaultSort.click();
  await page.waitForTimeout(150);
  assert.equal(await priceHead.getAttribute("aria-sort"), "none");
  assert.equal(await page.locator("#book-table .arr").count(), 0);
  assert.equal(await defaultSort.isHidden(), true);
  assert.equal((await page.locator("#book-meta").textContent()).trim(), "本币");
  assert.equal(await page.locator("#book-meta").getAttribute("title"), "金额按本币显示");
  assert.equal(await page.locator("#book-meta").getAttribute("aria-label"), "金额按本币显示");
  assert.equal(await page.evaluate(() => document.activeElement?.closest("th")?.dataset?.sort),
    "current_price", "restoring the default sort moves focus to the sorted header");
  assert.deepEqual(await page.locator("#book-tbody .book-row").evaluateAll(rows =>
    rows.map(row => row.dataset.ticker)), defaultOrder,
  "restoring the default sort restores the needs-action-first order");

  // Cmd+K search input suppresses native appearance.
  await page.keyboard.press("Control+k");
  const cmdkApp = await page.locator("#cw-cmdk-input").evaluate(el => getComputedStyle(el).appearance);
  assert.equal(cmdkApp, "none", "#cw-cmdk-input must suppress native search appearance");
  await page.keyboard.press("Escape");
  await desktop.close();

  // Mobile 390px: the same anchored glass popover, never a bottom sheet or scrim.
  const mobile = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const mpage = await mobile.newPage();
  await stubLiveOrigin(mpage);
  await mpage.goto(base, { waitUntil: "networkidle" });
  await waitForData(mpage);
  await mpage.evaluate(() => document.getElementById("tab-drill")?.click());
  await mpage.waitForTimeout(300);

  const mTrigger = mpage.locator("#book-view-trigger");
  const mPanel = mpage.locator("#book-view-panel");
  const mBox = await mTrigger.boundingBox();
  assert(mBox && mBox.height >= 44 && mBox.width >= 44,
    `mobile #book-view-trigger must reserve a 44px target, got ${mBox?.height}`);
  const mClosed = await mTrigger.evaluate(el => {
    const cs = getComputedStyle(el);
    return [cs.borderTopWidth, cs.borderBottomWidth, cs.borderLeftWidth, cs.borderRightWidth,
      cs.borderTopColor, cs.borderLeftColor, cs.backgroundColor, cs.backgroundClip].join("|");
  });
  const [btw, bbw, blw, brw, btc, blc, mbg, clip] = mClosed.split("|");
  assert([btw, bbw, blw, brw].every(w => w === "1px") && btc === blc &&
    /rgba\(0, 0, 0, 0\)|transparent/.test(btc) && mbg === "rgba(0, 0, 0, 0)" &&
    !clip.includes("padding-box"),
  `mobile view trigger must match the quiet topbar site-menu-btn exemplar, got ${mClosed}`);
  const mobileLayout = () => mpage.evaluate(() => ({
    wrapTop: Math.round(document.querySelector("#book-card .table-wrap").getBoundingClientRect().top),
    bodyClass: document.body.className,
    bodyOverflow: getComputedStyle(document.body).overflow,
    htmlOverflow: getComputedStyle(document.documentElement).overflow,
  }));
  const mobileLayoutBefore = await mobileLayout();
  await mTrigger.click();
  await mpage.waitForTimeout(220);
  assert.deepEqual(await mobileLayout(), mobileLayoutBefore,
    "opening the mobile view menu must not reflow or lock scrolling");
  const mobileMenu = await mPanel.evaluate(el => {
    const r = el.getBoundingClientRect();
    const trigger = document.getElementById("book-view-trigger").getBoundingClientRect();
    const cs = getComputedStyle(el);
    const opts = [...el.querySelectorAll('[role="option"]')].map(opt => {
      const box = opt.getBoundingClientRect();
      return { view: opt.dataset.view, height: box.height, width: box.width,
        scrollWidth: opt.scrollWidth, clientWidth: opt.clientWidth };
    });
    return {
      position: cs.position, fixed: cs.position === "fixed", background: cs.backgroundColor,
      blur: cs.backdropFilter, radius: cs.borderRadius, placement: el.getAttribute("data-placement"),
      left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width,
      triggerRight: trigger.right, triggerBottom: trigger.bottom,
      aligned: Math.abs(r.right - trigger.right) <= 1,
      gap: r.top - trigger.bottom,
      bottomPinned: Math.abs(r.bottom - innerHeight) <= 1,
      fits: r.left >= 0 && r.right <= innerWidth + 1 && r.top >= 0 && r.bottom <= innerHeight,
      overflow: el.scrollWidth - el.clientWidth,
      scrims: document.querySelectorAll(".cw-select-scrim, .cw-select-menu, [data-placement='sheet']").length,
      options: opts,
    };
  });
  assert.equal(mobileMenu.position, "absolute", "mobile uses the anchored popover, not fixed positioning");
  assert.equal(mobileMenu.fixed, false);
  assert.equal(mobileMenu.placement, null, "mobile view menu must not enter data-placement sheet");
  assert.equal(mobileMenu.bottomPinned, false, "mobile view menu must not dock to the viewport bottom");
  assert.equal(mobileMenu.scrims, 0, "mobile view menu must not mount a scrim or sheet");
  assert.equal(mobileMenu.aligned, true, "mobile view menu must right-align to the trigger");
  assert(mobileMenu.gap >= 4 && mobileMenu.gap <= 12, `mobile menu gap: ${JSON.stringify(mobileMenu)}`);
  assert(mobileMenu.fits && mobileMenu.overflow <= 1, `mobile view menu out of bounds: ${JSON.stringify(mobileMenu)}`);
  assert(mobileMenu.width <= 220, `mobile view menu width: ${JSON.stringify(mobileMenu)}`);
  assert.notEqual(mobileMenu.background, "rgba(0, 0, 0, 0)");
  assert.match(mobileMenu.blur, /blur\(10px\).*saturate\(1\.4\)/);
  assert.equal(mobileMenu.radius, "10px");
  assert.equal(mobileMenu.options.length, 2);
  for (const opt of mobileMenu.options) {
    assert(opt.height >= 44, `mobile view option must be >=44px, got ${opt.height}`);
    assert(opt.scrollWidth <= opt.clientWidth + 1, "mobile view option clipped");
  }
  await mPanel.locator('[data-view="alert"]').click();
  await mpage.waitForTimeout(150);
  assert.equal(await mPanel.isHidden(), true);
  assert.equal((await mpage.locator("#book-view-label").textContent()).trim(), "需处理");
  assert.match(await mpage.locator("#book-result").textContent(), /^需处理 · \d+\/\d+$/);
  await mTrigger.click();
  await mpage.waitForTimeout(120);
  await mpage.keyboard.press("Escape");
  await mpage.waitForTimeout(100);
  assert.equal(await mPanel.isHidden(), true);
  assert.equal(await mpage.evaluate(() => document.activeElement?.id), "book-view-trigger",
    "mobile Escape returns focus to the trigger");
  await mobile.close();

  // Risk data unavailable: 需处理 is disabled with the muted unavailable note, and
  // the trigger stays on 全部持仓 (no invalid selected state).
  const unavailable = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const upage = await unavailable.newPage();
  await stubLiveOrigin(upage, {
    patch: (name, json) => {
      if (name !== "dashboard.json") return null;
      json.risk_guardrail = { ...(json.risk_guardrail || {}), computed: false, error: "unavailable" };
      return json;
    },
  });
  await upage.goto(base, { waitUntil: "networkidle" });
  await waitForData(upage);
  await upage.evaluate(() => document.getElementById("tab-drill")?.click());
  await upage.waitForTimeout(300);
  await upage.locator("#book-view-trigger").click();
  await upage.waitForTimeout(150);
  const unavailableState = await upage.evaluate(() => {
    const alertOpt = document.querySelector('#book-view-panel [data-view="alert"]');
    return {
      label: document.getElementById("book-view-label").textContent.trim(),
      filter: document.getElementById("book-filter").value,
      disabled: alertOpt.disabled,
      ariaDisabled: alertOpt.getAttribute("aria-disabled"),
      text: alertOpt.querySelector(".view-menu-label")?.textContent.trim(),
      n: alertOpt.querySelector(".n")?.textContent,
      selected: alertOpt.getAttribute("aria-selected"),
      warning: document.getElementById("book-result").hasAttribute("data-warning"),
    };
  });
  assert.deepEqual(unavailableState, {
    label: "全部持仓", filter: "all", disabled: true, ariaDisabled: "true",
    text: "需处理 · 风控数据不可用", n: "", selected: "false", warning: true,
  }, "risk-unavailable state");
  await unavailable.close();
}

// Holdings controls stay on one compact track, verdict badges stay on one line,
// money matches Overview precision, and explanatory copy lives in titles or
// disclosures instead of the reading surface.
async function testHoldingsControlsAndCopyStayCompact(browser, base) {
  for (const [label, width, height] of [["desktop", 1440, 900], ["phone", 390, 844], ["phone-small", 375, 812]]) {
    const context = await browser.newContext({
      viewport: { width, height },
      ...(width <= 430 ? { isMobile: true, hasTouch: true } : {}),
    });
    const page = await context.newPage();
    await stubLiveOrigin(page);
    await page.goto(base, { waitUntil: "networkidle" });
    await waitForData(page);
    const railOpen = page.locator("#hero-rail details > summary");
    if (await railOpen.count()) {
      await railOpen.click();
      await page.waitForFunction(() => {
        const fold = document.querySelector("#hero-rail details");
        return fold?.open && !fold.style.overflow;
      });
    }
    const hero = await page.evaluate(() => {
      const foot = document.querySelector(".hs-foot")?.textContent || "";
      const rail = [...document.querySelectorAll("#hero-rail .hero-rail-cell")].map(cell => ({
        text: cell.innerText,
        title: cell.title,
      }));
      return {
        kicker: document.querySelector(".hero-deck-copy .overview-card-kicker")?.textContent.trim() || "",
        command: document.querySelector(".overview-command")?.innerText || "",
        foot,
        rail,
        chips: [...document.querySelectorAll("#today-highlights .hl-chip")].map(c => c.innerText),
        workflow: document.querySelector(".workflow-rail")?.innerText || "",
      };
    });
    assert.equal(hero.kicker, "总盈亏 · USD", `${label}: Overview kicker still names 等值`);
    assert(!hero.command.includes("USD 等值"), `${label}: Overview still says USD 等值`);
    assert(!/个交易日|自最低/.test(hero.foot), `${label}: hero footnote still carries long copy: ${hero.foot}`);
    assert(hero.rail.every(cell => !/仅计主动建议|占账面|峰值日/.test(cell.text)),
      `${label}: hero rail still prints its captions: ${JSON.stringify(hero.rail)}`);
    for (const kept of ["占账面", "峰值日", "仅计主动建议"]) {
      assert(hero.rail.some(cell => cell.title.includes(kept)),
        `${label}: hero rail forgot the ${kept} explanation from its title`);
    }
    assert(hero.chips.every(text => !text.includes("按常规条件判断") && !text.includes("无触发")),
      `${label}: Overview chip still carries explanatory copy: ${JSON.stringify(hero.chips)}`);
    assert(!/来源留痕|多空对辩|代码结算|校准闭环/.test(hero.workflow),
      `${label}: workflow rail still prints decorative explanations`);

    await clickTab(page, "drill");
    await waitForTab(page, "drill");
    await page.waitForSelector("#book-table .book-row");
    const drill = await page.evaluate(() => {
      const card = document.getElementById("book-card");
      const head = card.querySelector(".card-head");
      const title = head.querySelector("h3");
      const trigger = document.getElementById("book-view-trigger");
      const options = [...document.querySelectorAll("#book-view-panel [data-view]")];
      const result = document.getElementById("book-result");
      const statuses = [...document.querySelectorAll("#book-table .matrix-status")];
      const rows = [...document.querySelectorAll("#book-table .book-row")];
      const probe = document.createElement("span");
      document.body.append(probe);
      const allowedFonts = [...new Set(["--fs-display", "--fs-xxl", "--fs-xl", "--fs-lg",
        "--fs-md", "--fs-sm", "--fs-xs"].map(token => {
        probe.style.fontSize = `var(${token})`;
        return getComputedStyle(probe).fontSize;
      }))];
      probe.remove();
      const triggerCss = getComputedStyle(trigger);
      return {
        legacySelectors: {
          filters: !!document.getElementById("book-filters"),
          sort: !!document.getElementById("book-sort") || !!document.getElementById("book-sort-menu"),
          chips: card.querySelectorAll(".filter-tab").length,
          customSelect: document.querySelectorAll(".cw-select, .cw-select-scrim, [data-placement='sheet']").length,
        },
        cardHeadPopovers: head.querySelectorAll("details.site-menu").length,
        cardHeadPanels: head.querySelectorAll(".site-menu-panel").length,
        closedTriggerStyle: {
          height: trigger.offsetHeight,
          width: trigger.offsetWidth,
          background: triggerCss.backgroundColor,
          borderWidth: triggerCss.borderTopWidth,
          borderColor: triggerCss.borderTopColor,
          radius: triggerCss.borderRadius,
          label: document.getElementById("book-view-label").textContent.trim(),
          chevronWidth: trigger.querySelector(".site-menu-chevron")?.getBoundingClientRect().width || 0,
          chevronHeight: trigger.querySelector(".site-menu-chevron")?.getBoundingClientRect().height || 0,
        },
        viewOptions: options.map(opt => ({
          view: opt.dataset.view,
          label: opt.querySelector(".view-menu-label")?.textContent.trim(),
          n: opt.querySelector(".n")?.textContent.trim(),
          selected: opt.getAttribute("aria-selected"),
          current: opt.classList.contains("is-current"),
        })),
        openDetails: document.getElementById("book-view").open,
        panelDisplay: getComputedStyle(document.getElementById("book-view-panel")).display,
        cardHeadHeight: Math.round(head.getBoundingClientRect().height),
        titleMid: title.getBoundingClientRect().top + title.getBoundingClientRect().height / 2,
        triggerMid: trigger.getBoundingClientRect().top + trigger.getBoundingClientRect().height / 2,
        tableTop: Math.round(card.querySelector(".table-wrap").getBoundingClientRect().top),
        triggerText: trigger.textContent.trim(),
        defaultSortHidden: document.getElementById("book-default-sort").hidden,
        defaultSortText: document.getElementById("book-default-sort").textContent.trim(),
        defaultSortTitle: document.getElementById("book-default-sort").title,
        defaultSortAria: document.getElementById("book-default-sort").getAttribute("aria-label"),
        resultHidden: result.hidden,
        resultDisplay: getComputedStyle(result).display,
        resultText: result.textContent,
        resultTitle: result.title,
        metaTitle: document.getElementById("book-meta").title,
        metaAria: document.getElementById("book-meta").getAttribute("aria-label"),
        titleFonts: {
          h3: getComputedStyle(title).fontSize,
          count: getComputedStyle(document.getElementById("book-count")).fontSize,
          date: getComputedStyle(document.getElementById("book-date")).fontSize,
          countText: document.getElementById("book-count").textContent.trim(),
        },
        fonts: [...new Set([...card.querySelectorAll("*")]
          .filter(el => el.offsetWidth && el.textContent.trim())
          .map(el => getComputedStyle(el).fontSize))],
        allowedFonts,
        heatTitles: [...document.querySelectorAll("#book-heat .bh-col-btn")].map(b => b.title),
        statusClasses: statuses.map(s => ({ label: s.innerText.trim(), cls: s.className })),
        statusHeights: [...new Set(statuses.map(s => s.offsetHeight))],
        statusWidths: statuses.map(s => [s.clientWidth, s.scrollWidth]),
        statusLabels: statuses.map(s => s.innerText.trim()),
        statusHints: statuses.map(s => s.getAttribute("title")),
        statusFulls: statuses.map(s => s.parentElement.querySelector(".book-status-full")).filter(Boolean),
        rowHeights: rows.map(r => r.offsetHeight),
        tbodyText: document.getElementById("book-tbody").innerText,
        metaText: document.getElementById("book-meta").textContent.trim(),
        heatMeta: document.getElementById("book-heat-meta").textContent.trim(),
        legend: [...document.querySelectorAll(".wc-legend span")]
          .map(s => ({ text: s.textContent.trim(), title: s.title })),
        unnamed: document.getElementById("wc-unlabelled")?.textContent || "",
        unnamedTitle: document.getElementById("wc-unlabelled")?.title || "",
        cardText: card.innerText,
      };
    });
    assert.deepEqual(drill.legacySelectors,
      { filters: false, sort: false, chips: 0, customSelect: 0 }, label);
    assert.equal(drill.cardHeadPopovers, 1, `${label}: card head must hold one popover trigger`);
    assert.equal(drill.cardHeadPanels, 1, label);
    assert.equal(drill.openDetails, false, label);
    assert.equal(drill.panelDisplay, "none", `${label}: closed view menu must be hidden`);
    const cardHeadCheck = await page.evaluate(() => {
      const seg = document.getElementById("book-view-seg");
      const segButtons = [...document.querySelectorAll("#book-view-seg [data-view]")];
      return {
        segVisible: !!seg && seg.offsetWidth > 0,
        segButtons: segButtons.map(b => ({
          view: b.dataset.view,
          label: b.querySelector(".view-seg-label")?.textContent.trim(),
          n: b.querySelector(".n")?.textContent.trim(),
          pressed: b.getAttribute("aria-pressed"),
          height: b.offsetHeight,
        })),
      };
    });
    if (width <= 900) {
      assert.equal(cardHeadCheck.segVisible, false, `${label}: mobile hides desktop seg`);
      assert.equal(drill.closedTriggerStyle.label, "全部持仓", label);
      assert.equal(drill.triggerText, "全部持仓", label);
      const triggerStyle = drill.closedTriggerStyle;
      assert(triggerStyle.background === "rgba(0, 0, 0, 0)" && triggerStyle.borderWidth === "1px" &&
        /rgba\(0, 0, 0, 0\)|transparent/.test(triggerStyle.borderColor) &&
        triggerStyle.radius === "10px",
      `${label}: view trigger must match the quiet topbar site-menu-btn exemplar: ${JSON.stringify(triggerStyle)}`);
      assert.equal(triggerStyle.chevronWidth, 12, label);
      assert.equal(triggerStyle.chevronHeight, 12, label);
      assert(triggerStyle.width >= 44 && triggerStyle.height >= 44,
        `${label}: view trigger target too small: ${JSON.stringify(triggerStyle)}`);
      assert(Math.abs(drill.titleMid - drill.triggerMid) <= 8,
        `${label}: title and view trigger not aligned`);
    } else {
      assert.equal(cardHeadCheck.segVisible, true, `${label}: desktop shows segmented control`);
      assert.equal(drill.closedTriggerStyle.width, 0, `${label}: desktop hides mobile view popover`);
      assert.deepEqual(cardHeadCheck.segButtons.map(b => b.view), ["all", "alert"], label);
      assert.deepEqual(cardHeadCheck.segButtons.map(b => b.label), ["全部持仓", "需处理"], label);
      assert.deepEqual(cardHeadCheck.segButtons.map(b => b.pressed), ["true", "false"], label);
      assert.equal(Number(cardHeadCheck.segButtons[0].n), drill.rowHeights.length,
        `${label}: desktop seg all count drifted`);
      assert.match(cardHeadCheck.segButtons[1].n, /^\d+$/, label);
    }
    assert.equal(drill.defaultSortHidden, true, label);
    assert.equal(drill.defaultSortText, "恢复默认排序", label);
    assert.equal(drill.defaultSortTitle, "恢复默认排序（需动作优先）", label);
    assert.equal(drill.defaultSortAria, "恢复默认排序（需动作优先）", label);
    assert.deepEqual(drill.viewOptions.map(o => o.view), ["all", "alert"], label);
    assert.deepEqual(drill.viewOptions.map(o => o.label), ["全部持仓", "需处理"], label);
    assert.deepEqual(drill.viewOptions.map(o => o.selected), ["true", "false"], label);
    assert.deepEqual(drill.viewOptions.map(o => o.current), [true, false], label);
    assert.match(drill.viewOptions[0].n, /^\d+$/, label);
    assert.equal(Number(drill.viewOptions[0].n), drill.rowHeights.length,
      `${label}: all count drifted`);
    assert.match(drill.viewOptions[1].n, /^\d+$/, label);
    assert(drill.cardHeadHeight <= 52,
      `${label}: view control wrapped off the heading row (${drill.cardHeadHeight}px)`);
    assert.equal(drill.resultHidden, true, `${label}: all-holdings result count must be hidden`);
    assert.equal(drill.resultDisplay, "none", `${label}: empty result slot is still painted`);
    assert.equal(drill.resultText, "", `${label}: all-holdings result count duplicated the header`);
    assert.equal(drill.resultTitle, "", label);
    assert.equal(drill.metaText, "本币", label);
    assert.equal(drill.metaTitle, "金额按本币显示", `${label}: full currency basis missing from title`);
    assert.equal(drill.metaAria, "金额按本币显示", `${label}: full currency basis missing from aria-label`);
    assert.deepEqual(drill.titleFonts.h3, width >= 1024 ? "21px" : "17px", label);
    assert.deepEqual([drill.titleFonts.count, drill.titleFonts.date], ["13px", "13px"], label);
    assert.match(drill.titleFonts.countText, /^\d+$/, `${label}: count is not a structured badge: ${drill.titleFonts.countText}`);
    assert(drill.fonts.every(size => drill.allowedFonts.includes(size)),
      `${label}: computed font-size outside --fs-* tokens: ${JSON.stringify({ fonts: drill.fonts, allowed: drill.allowedFonts })}`);
    assert(drill.heatTitles.length > 0 && drill.heatTitles.every(t => t.includes("点击按当日收益排序")),
      `${label}: heat column headers lost their sort hint: ${JSON.stringify(drill.heatTitles)}`);
    assert(drill.statusClasses.every(s => !/观望/.test(s.label) || /elevated/.test(s.cls)),
      `${label}: 观望 must be visually distinct from neutral: ${JSON.stringify(drill.statusClasses)}`);
    assert(drill.statusClasses.every(s => !/数据不足/.test(s.label) || /neutral/.test(s.cls)),
      `${label}: 数据不足 must stay neutral: ${JSON.stringify(drill.statusClasses)}`);
    assert.deepEqual(drill.statusHeights.length, 1, `${label}: status badges differ in height`);
    assert(drill.statusHeights[0] <= 28, `${label}: status badge wrapped vertically`);
    assert(drill.statusWidths.every(([cw, sw]) => sw <= cw + 1),
      `${label}: a status badge overflows its cell`);
    assert(drill.statusLabels.every(t => !t || (t.length > 0 && t.length <= 12)),
      `${label}: verdict label out of range: ${JSON.stringify(drill.statusLabels)}`);
    assert(drill.statusLabels.every(t => !t || !/趋势未确认·观望|历史数据不足|止损\/转无杠杆|超卖·观望/.test(t)),
      `${label}: the badge still prints the full verdict: ${JSON.stringify(drill.statusLabels)}`);
    assert(drill.statusHints.every((h, i) => h && h.length >= drill.statusLabels[i].length),
      `${label}: shortened verdict lost its full title`);
    assert(drill.statusHints.some(h => /趋势未确认·观望|历史数据不足|止损\/转无杠杆|超卖·观望/.test(h || "")),
      `${label}: the badge title must carry the full verdict: ${JSON.stringify(drill.statusHints)}`);
    if (width <= 430) {
      assert(drill.rowHeights.every(h => h >= 76 && h <= 140),
        `${label}: narrow card row heights out of range: ${JSON.stringify(drill.rowHeights)}`);
    } else {
      assert(drill.rowHeights.every(h => h === 44),
        `${label}: row heights are not the fixed tier height: ${JSON.stringify(drill.rowHeights)}`);
    }
    if (width <= 430) {
      assert.match(drill.tbodyText, /市值\s*[\d,]+/, `${label}: market value missing on mobile`);
      assert.match(drill.tbodyText, /当日\s*[+−-]?[\d,.]+%/, `${label}: today move missing on mobile`);
      assert.match(drill.tbodyText, /累计\s*[+−-]?[\d,.]+%/, `${label}: cumulative P&L missing on mobile`);
      assert.equal(drill.statusFulls.length, 0,
        `${label}: verdict must not be printed twice: ${JSON.stringify(drill.statusFulls)}`);
    }
    assert(drill.heatMeta.startsWith("±") && !drill.heatMeta.includes("色阶"),
      `${label}: heat caption lost its scale subject: ${drill.heatMeta}`);
    assert.deepEqual(drill.legend.map(x => x.text),
      ["高风险", "高信心重仓", "低信心轻仓", "高信心轻仓", "未结算"],
      `${label}: legend labels not shortened`);
    assert(drill.legend.every(x => x.title.length > 3), `${label}: legend threshold title missing`);
    assert(!drill.unnamed || drill.unnamed.startsWith("未标注："),
      `${label}: unnamed note still explains: ${drill.unnamed}`);
    assert(!/（|%/.test(drill.unnamed), `${label}: unnamed note still prints values`);
    assert(!drill.unnamed || drill.unnamedTitle.includes("%"),
      `${label}: unnamed note values left no title`);
    assert(!/点击行看依据|色阶参考|市场内权重|当日收益：|高风险（仓位/.test(drill.cardText),
      `${label}: explanatory copy still in Holdings`);

    if (width <= 900) {
      const viewTrigger = page.locator("#book-view-trigger");
      await viewTrigger.click();
      const viewPanel = page.locator("#book-view-panel");
      await viewPanel.waitFor({ state: "visible" });
      await viewPanel.evaluate(el => Promise.all(el.getAnimations().map(a => a.finished)));
      const openState = await page.evaluate(() => {
        const trigger = document.getElementById("book-view-trigger");
        const panel = document.getElementById("book-view-panel");
        const tr = trigger.getBoundingClientRect(), pr = panel.getBoundingClientRect();
        const tcs = getComputedStyle(trigger), pcs = getComputedStyle(panel);
        const current = panel.querySelector('[data-view="all"]');
        return {
          open: document.getElementById("book-view").open,
          label: document.getElementById("book-view-label").textContent.trim(),
          panelPosition: pcs.position,
          blur: pcs.backdropFilter,
          borderWidth: pcs.borderTopWidth,
          radius: pcs.borderRadius,
          align: Math.abs(pr.right - tr.right),
          gap: pr.top - tr.bottom,
          fits: pr.left >= 0 && pr.right <= innerWidth + 1 && pr.bottom <= innerHeight,
          triggerBackground: tcs.backgroundColor,
          chevron: getComputedStyle(trigger.querySelector(".site-menu-chevron")).transform,
          currentBackground: current ? getComputedStyle(current).backgroundColor : "",
          currentCheck: current ? getComputedStyle(current, "::after").content : "",
          currentHeight: current ? current.getBoundingClientRect().height : 0,
          optionsHeight: [...panel.querySelectorAll('[role="option"]')].map(o => o.getBoundingClientRect().height),
          optionsWidth: [...panel.querySelectorAll('[role="option"]')].map(o => [o.scrollWidth, o.clientWidth]),
          panelBg: pcs.backgroundColor,
          panelPlacement: panel.getAttribute("data-placement"),
          fixed: pcs.position === "fixed",
          scrims: document.querySelectorAll(".cw-select-scrim, .cw-select-menu, [data-placement='sheet']").length,
          tableTop: Math.round(document.querySelector("#book-card .table-wrap").getBoundingClientRect().top),
        };
      });
      assert.equal(openState.open, true, label);
      assert.equal(openState.label, "全部持仓", label);
      assert.equal(openState.panelPosition, "absolute", `${label}: view popover must anchor`);
      assert.equal(openState.fixed, false, label);
      assert.equal(openState.panelPlacement, null, label);
      assert.equal(openState.scrims, 0, `${label}: view popover must not add a scrim`);
      assert.match(openState.blur, /blur\(10px\).*saturate\(1\.4\)/, `${label}: view popover blur`);
      assert.equal(openState.borderWidth, "1px", label);
      assert.equal(openState.radius, "10px", label);
      assert(openState.align <= 1 && openState.gap >= 4 && openState.gap <= 12,
        `${label}: view popover not anchored to trigger: ${JSON.stringify(openState)}`);
      assert(openState.fits, `${label}: view popover leaves viewport`);
      assert.notEqual(openState.triggerBackground, drill.closedTriggerStyle.background,
        `${label}: open trigger must change background`);
      assert(openState.chevron !== "none", `${label}: open trigger rotates its chevron`);
      assert.equal(openState.currentBackground, "rgba(0, 0, 0, 0)",
        `${label}: current option stays quiet transparent like topbar site-menu`);
      assert.equal(openState.currentCheck.replaceAll('"', ""), "✓", `${label}: current option check`);
      assert(openState.currentHeight >= 44, label);
      assert(openState.optionsHeight.every(h => h >= 44), `${label}: view options under 44px`);
      assert(openState.optionsWidth.every(([sw, cw]) => sw <= cw + 1), `${label}: view option clipped`);
      assert.notEqual(openState.panelBg, "rgba(0, 0, 0, 0)", label);
      assert(Math.abs(openState.tableTop - drill.tableTop) <= 1, `${label}: opening view popover reflowed`);
      await page.locator('#book-view-panel [data-view="alert"]').click();
    } else {
      await page.locator('#book-view-seg [data-view="alert"]').click();
    }
    const active = await page.evaluate(() => {
      const result = document.getElementById("book-result");
      return {
        display: getComputedStyle(result).display, text: result.textContent, title: result.title,
        label: document.getElementById("book-view-label").textContent.trim(),
        panelHidden: !document.getElementById("book-view").open &&
          getComputedStyle(document.getElementById("book-view-panel")).display === "none",
        state: [...document.querySelectorAll("#book-view-panel [data-view]")].map(opt => ({
          view: opt.dataset.view, selected: opt.getAttribute("aria-selected"),
          current: opt.classList.contains("is-current"),
        })),
        segState: [...document.querySelectorAll("#book-view-seg [data-view]")].map(btn => btn.getAttribute("aria-pressed")),
        scrims: document.querySelectorAll(".cw-select-scrim, .cw-select-menu, [data-placement='sheet']").length,
      };
    });
    assert.notEqual(active.display, "none", `${label}: active filter has no result line`);
    assert(/^需处理 · \d+\/\d+$/.test(active.text) || active.text === "需处理 · 风控数据不可用",
      `${label}: active filter result is not the structured count: ${JSON.stringify(active)}`);
    assert.equal(active.title, "", label);
    assert.equal(active.label, "需处理", label);
    assert.equal(active.panelHidden, true, `${label}: selecting a view closes the popover`);
    assert.deepEqual(active.state.map(o => o.selected), ["false", "true"], label);
    assert.deepEqual(active.state.map(o => o.current), [false, true], label);
    assert.deepEqual(active.segState, ["false", "true"], label);
    assert.equal(active.scrims, 0, `${label}: no scrim/sheet after selecting a view`);
    const heatAfterFilter = await page.evaluate(() => ({
      table: [...document.querySelectorAll("#book-table tbody tr.book-row")]
        .filter(tr => tr.getBoundingClientRect().height > 1).map(tr => tr.dataset.ticker),
      heat: [...document.querySelectorAll("#book-heat .bh-row:not(.bh-head)")]
        .map(row => row.querySelector(".bh-tk")?.textContent?.trim() || "").filter(Boolean),
    }));
    assert(heatAfterFilter.heat.every(t => heatAfterFilter.table.includes(t)),
      `${label}: the heat map still lists filtered-out holdings: ${JSON.stringify(heatAfterFilter)}`);
    if (width <= 900) {
      await page.locator("#book-view-trigger").click();
      await page.locator('#book-view-panel [data-view="all"]').click();
    } else {
      await page.locator('#book-view-seg [data-view="all"]').click();
    }
    const all = await page.evaluate(() => {
      const result = document.getElementById("book-result");
      return {
        display: getComputedStyle(result).display, hidden: result.hidden, text: result.textContent,
        label: document.getElementById("book-view-label").textContent.trim(),
        rows: [...document.querySelectorAll("#book-table tbody tr.book-row")].filter(r => !r.hidden).length,
      };
    });
    assert.equal(all.hidden, true, label);
    assert.equal(all.display, "none", `${label}: all-filter result line must disappear: ${JSON.stringify(all)}`);
    assert.equal(all.text, "", `${label}: all-filter result not cleared: ${JSON.stringify(all)}`);
    assert.equal(all.label, "全部持仓", label);
    assert.equal(all.rows, drill.rowHeights.length, `${label}: all view must restore every row`);
    await context.close();
  }
}

async function testR5DeepStateLifecycleAndOverlayContracts(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 840 } });
  const page = await context.newPage();
  const now = new Date("2026-12-04T23:59:00+08:00");
  await page.clock.setFixedTime(now);
  const hkt = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Hong_Kong" }).format(now);
  let healthMode = "ok";
  let gen = 1;
  await stubLiveOrigin(page, {
    patch: (name, json) => {
      if (name !== "overview.json" && name !== "dashboard.json") return null;
      json.generation_id = `r5deep-gen-${gen}`;
      json.generated_at = `2026-12-04T23:59:${String(gen).padStart(2, "0")}+08:00`;
      if (healthMode === "bad") return dataHealthFixture(json, { now });
      json.build_status = json.build_status || {};
      json.build_status.files = (json.build_status.files || []).map(f => ({
        ...f, present: true, stale: false, health_state: "ok", status_reason: null, subsource_issues: [],
      }));
      json.build_status.integrity = { error_count: 0, warn_count: 0, top: [] };
      json.workflow_outcomes = {
        window_hours: 36, counts: { success: 12 }, due_no_record: 0, no_record_slots: [], degraded_slots: [],
      };
      json.cron_schedule = { date: hkt, jobs: [
        { job: "正常任务", last_success_at: "2026-12-04T08:05:00+08:00",
          slots: [{ at: "08:00", state: "ok" }] },
      ] };
      return json;
    },
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);

  // P2-15: data-tone is populated even on ok/summaryOnly path.
  const initHealth = await page.evaluate(() => {
    const fold = document.querySelector("details.reading-fold:has(#data-health)");
    const card = document.getElementById("data-health");
    const sum = document.getElementById("health-summary");
    return {
      open: !!fold?.open,
      tone: card?.dataset.tone || "",
      sumVisible: sum ? getComputedStyle(sum).display !== "none" : false,
    };
  });
  assert.equal(initHealth.open, false);
  assert.equal(initHealth.tone, "ok");
  assert.equal(initHealth.sumVisible, true);

  // P1-1 & D-5: expanding during ok must not permanently silence future alerts,
  // and open fold hides #health-summary to avoid repeating #dh-title.
  const healthSummary = page.locator("details.reading-fold:has(#data-health) > summary");
  await healthSummary.click();
  const afterOpenOk = await page.evaluate(() => {
    const fold = document.querySelector("details.reading-fold:has(#data-health)");
    const sum = document.getElementById("health-summary");
    return {
      open: !!fold?.open,
      userToggled: fold?.dataset.userToggled || "",
      sumDisplay: sum ? getComputedStyle(sum).display : "",
    };
  });
  assert.equal(afterOpenOk.open, true);
  assert.equal(afterOpenOk.userToggled, "", "manual expand must not set userToggled");
  assert.equal(afterOpenOk.sumDisplay, "none", "D-5: open fold must hide duplicate #health-summary");

  // Manual collapse during ok -> ok refresh clears userToggled -> bad refresh auto-expands!
  await healthSummary.click();
  gen += 1;
  await page.evaluate(() => loadData(true));
  await page.waitForFunction(() => !document.querySelector("details.reading-fold:has(#data-health)")?.dataset.userToggled);
  healthMode = "bad";
  gen += 1;
  await page.evaluate(() => loadData(true));
  await page.waitForFunction(() => document.getElementById("data-health")?.dataset.tone === "bad");
  assert.equal(await page.evaluate(() => !!document.querySelector("details.reading-fold:has(#data-health)")?.open), true,
    "P1-1: degrading to bad after earlier ok interaction must auto-expand");

  // Manual collapse during bad -> subsequent bad refresh respects manual collapse.
  await healthSummary.click();
  gen += 1;
  await page.evaluate(() => loadData(true));
  await page.waitForFunction(() => document.getElementById("data-health")?.dataset.tone === "bad");
  assert.equal(await page.evaluate(() => !!document.querySelector("details.reading-fold:has(#data-health)")?.open), false,
    "P1-1: manual collapse during bad must survive refresh while still bad");

  // Recover to ok (clears userToggled) -> degrade to bad again -> auto-expands again!
  healthMode = "ok";
  gen += 1;
  await page.evaluate(() => loadData(true));
  await page.waitForFunction(() => document.getElementById("data-health")?.dataset.tone === "ok");
  healthMode = "bad";
  gen += 1;
  await page.evaluate(() => loadData(true));
  await page.waitForFunction(() => document.getElementById("data-health")?.dataset.tone === "bad");
  assert.equal(await page.evaluate(() => !!document.querySelector("details.reading-fold:has(#data-health)")?.open), true,
    "P1-1: new bad episode after recovery to ok must auto-expand again");

  // P1-3 & P2-07 & P2-11: site-menu -> ⌘K -> Esc restores focus to site-menu summary (not BODY).
  await page.locator("#site-menu > summary").click();
  await page.locator("#site-menu .site-menu-item").first().focus();
  await page.keyboard.press("Control+k");
  const cmdkState = await page.evaluate(() => {
    const inp = document.getElementById("cw-cmdk-input");
    const firstLi = document.querySelector("#cw-cmdk-list > li");
    return {
      open: !!window.ClawockCmdk?.isOpen?.(),
      menuOpen: !!document.getElementById("site-menu")?.open,
      role: inp?.getAttribute("role"),
      expanded: inp?.getAttribute("aria-expanded"),
      controls: inp?.getAttribute("aria-controls"),
      liRole: firstLi?.getAttribute("role"),
    };
  });
  assert.equal(cmdkState.open, true);
  assert.equal(cmdkState.menuOpen, false);
  assert.equal(cmdkState.role, "combobox");
  assert.equal(cmdkState.expanded, "true");
  assert.equal(cmdkState.controls, "cw-cmdk-list");
  assert.equal(cmdkState.liRole, "none");

  await page.keyboard.press("Escape");
  const focusAfterEsc = await page.evaluate(() => ({
    cmdkOpen: !!window.ClawockCmdk?.isOpen?.(),
    activeTag: document.activeElement?.tagName,
    inSiteMenuSummary: !!document.activeElement?.closest("#site-menu > summary"),
  }));
  assert.equal(focusAfterEsc.cmdkOpen, false);
  assert.equal(focusAfterEsc.inSiteMenuSummary, true,
    `P1-3: Esc after ⌘K from site-menu must focus summary, got ${JSON.stringify(focusAfterEsc)}`);

  // P1-2: bidirectional exclusivity — opening popover closes ⌘K.
  await clickTab(page, "risk");
  await waitForTab(page, "risk");
  await page.keyboard.press("Control+k");
  assert.equal(await page.evaluate(() => !!window.ClawockCmdk?.isOpen?.()), true);
  const afterPop = await page.evaluate(() => {
    const trig = document.querySelector("#panel-risk [data-pop-title], #panel-risk [data-popover-target]");
    if (!trig) return { skipped: true };
    window.ClawockPopover.show(trig, { instant: true, pin: true });
    return {
      skipped: false,
      cmdkOpen: !!window.ClawockCmdk?.isOpen?.(),
      popOpen: !document.getElementById("cw-popover")?.hidden,
    };
  });
  assert.equal(afterPop.skipped, false, "expected a popover trigger on Risk tab");
  assert.equal(afterPop.cmdkOpen, false, "P1-2: ClawockPopover.show must close #cw-cmdk");
  assert.equal(afterPop.popOpen, true);
  await context.close();
}

async function testR5DeepFlagshipInteractionsAndDensity(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 840 } });
  const page = await context.newPage();
  let gen = 1;
  await stubLiveOrigin(page, {
    patch: (name, json) => {
      if (name === "overview.json") {
        json.generation_id = `r5deep-flag-gen-${gen}`;
        json.generated_at = `2026-12-25T10:00:${String(gen).padStart(2, "0")}+08:00`;
        return json;
      }
      if (name === "dashboard.json") {
        json.generation_id = `r5deep-flag-gen-${gen}`;
        json.generated_at = `2026-12-25T10:00:${String(gen).padStart(2, "0")}+08:00`;
        json.today_movers = [
          { ticker: "NVDA", name: "NVIDIA", region: "us", today_change_pct: 4.5, current_price: 135 },
          { ticker: "00700", name: "Tencent", region: "hk", today_change_pct: -3.2, current_price: 410 },
        ];
        json.anomalies = [{ ticker: "TQQQ", severity: "high", type: "leveraged_etf_stop", detail: "test" }];
        json.daily_actions = [{
          market: "us", session: "pre",
          lines: ["Action 1", "Action 2", "Action 3", "Action 4", "Action 5"],
        }];
        json.influencer_feed = {
          generated_at: new Date().toISOString(),
          items: Array.from({ length: 5 }, (_, i) => ({
            author: "Musk", stance: "neutral", relevance: 0.8,
            summary_cn: `Signal item ${i + 1}`, origin: "truthsocial",
          })),
        };
        json.quant_signals = { rows: { NVDA: { signal: "HOLD", rsi: 55 }, AAPL: { signal: "HOLD", rsi: 50 } } };
        json.t0_setups = { rows: { NVDA: { signal: "WATCH", range_pos: 0.5 } } };
        json.catalysts = {
          earnings: [{ ticker: "NVDA", date: "2026-12-28", detail: "Q4 财报" }],
          fomc: [{ date: "2026-12-30", detail: "FOMC" }],
          macro_events: [],
          summary: { earnings_count: 1, fomc_in_window: 1 },
        };
        json.recent_decisions = Array.from({ length: 8 }, (_, i) => ({
          date: `2026-11-${String(20 + i).padStart(2, "0")}`,
          ticker: "NVDA", action: "hold", outcome: "pending", confidence: 0.7,
        }));
        json.recent_plans = [{
          date: "2026-11-30",
          file: "2026-11-30-plan.json",
          plan: {
            date: "2026-11-30",
            decisions_count: 13,
            watch_levels: {
              "00100_oversold_reclaim_trigger_hkd": 110.1,
              "00100_preposition_entry_hkd": 110.1,
              "00100_20d_low_hkd": 86.8,
              "00100_preposition_invalidation_hkd": 58.7053,
              "07226_day_low_hkd": 1.73,
              "03033_20d_low_hkd": 3.3,
              "03032_20d_low_hkd": 3.366,
              "spcX_20d_low_usd": 112.93,
              "spcX_20d_high_usd": 147.6,
              "hk_leg_float_loss_pct": -64.28,
              "hk_leg_force_derisk_hkd": -90000,
            },
          },
        }];
        json.bear_cases = [{
          ticker: "00100",
          thesis: "占港股腿重仓，需观察均线收复",
          falsifier: "收复 200 日线",
          watch: "110.10 港元",
        }];
        return json;
      }
      if (name === "influencer_feed.json") {
        return {
          generated_at: new Date().toISOString(),
          items: Array.from({ length: 5 }, (_, i) => ({
            author: "Musk", stance: "neutral", relevance: 0.8,
            summary_cn: `Signal item ${i + 1}`, origin: "truthsocial",
          })),
        };
      }
      if (name === "decision_trail.json") {
        json.plan_timeline = Array.from({ length: 8 }, (_, i) => ({
          date: `2026-11-${String(20 + i).padStart(2, "0")}`,
          ticker: "NVDA", action: "hold", outcome: "pending", confidence: 0.7,
        }));
        return json;
      }
      if (name === "evidence.json") {
        return {
          generated_at: new Date().toISOString(),
          sections: [
            { id: "s1", title: "Section 1", verdict: "pass", reading: "ok", items: [{ label: "k1", value: "v1" }] },
            { id: "s2", title: "Section 2", verdict: "warn", reading: "check", items: [{ label: "k2", value: "v2" }] },
          ],
        };
      }
      return null;
    },
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);

  // D-15: Overview hero-deck integrates total P&L + 已实现/浮动 into a single 3-cell strip
  // compressing hero-deck-lead vertically without losing display font size or clipping.
  const heroD15 = await page.evaluate(() => {
    const lead = document.querySelector(".hero-deck-lead");
    const strip = document.querySelector(".hero-deck-strip");
    const pnl = document.getElementById("hero-pnl");
    const sub = document.getElementById("hero-sub");
    const pills = [...sub.querySelectorAll(".hds-seg.hds-pill")];
    return {
      leadH: Math.round(lead.getBoundingClientRect().height),
      pnlFont: parseFloat(getComputedStyle(pnl).fontSize),
      pillCount: pills.length,
      sameBand: pills.length === 2 && Math.abs(pills[0].getBoundingClientRect().bottom - pnl.getBoundingClientRect().bottom) <= 10,
      stripClipped: strip.scrollWidth > strip.clientWidth + 1,
    };
  });
  assert(heroD15.leadH <= 200, `D-15: hero-deck-lead should be compressed <=200px on desktop, got ${heroD15.leadH}px`);
  assert(heroD15.pnlFont >= 38, `D-15: hero-pnl display font must stay >=38px, got ${heroD15.pnlFont}px`);
  assert.equal(heroD15.pillCount, 2, "D-15: 已实现/浮动 must remain 2 segments in the 3-cell strip");
  assert.equal(heroD15.sameBand, true, "D-15: 已实现/浮动 pills must sit inline with #hero-pnl on desktop");
  assert.equal(heroD15.stripClipped, false, "D-15: .hero-deck-strip must not overflow");

  // Holdings: D-1 (#anom-count removed) + N2 (adaptive log-scaled bars + anomaly dot matrix)
  // + N5 (#cw-spark-tip reachable by hovering visible #book-heat svg.is-scrub-spark).
  await clickTab(page, "drill");
  await waitForTab(page, "drill");
  const drillCheck = await page.evaluate(() => {
    const svg = document.querySelector("#changes-summary-meta svg.fold-spark");
    const lines = svg ? [...svg.querySelectorAll("line")].map(l => ({
      x: Number(l.getAttribute("x1")),
      h: Number(l.getAttribute("y2")) - Number(l.getAttribute("y1")),
    })) : [];
    const circles = svg ? [...svg.querySelectorAll("circle")].map(c => ({
      cx: Number(c.getAttribute("cx")),
      cy: Number(c.getAttribute("cy")),
    })) : [];
    const heatSparks = [...document.querySelectorAll("#book-heat svg.is-scrub-spark[data-spark-pts]")]
      .filter(s => { const r = s.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
    return {
      hasAnomBadge: !!document.getElementById("anom-count"),
      hasChangesSpark: !!svg,
      svgW: svg ? Number(svg.getAttribute("width")) : 0,
      lines,
      circles,
      heatSparkCount: heatSparks.length,
      changesText: document.getElementById("changes-summary-meta")?.textContent?.trim() || "",
    };
  });
  assert.equal(drillCheck.hasAnomBadge, false, "D-1: duplicate #anom-count badge must be removed");
  assert.equal(drillCheck.hasChangesSpark, true, "N2: #changes-summary-meta must render adaptive micro-spark");
  assert(drillCheck.svgW > 0 && drillCheck.svgW < 40,
    `N2: spark SVG width must adapt to bar+dot count (not hardcoded 48), got ${drillCheck.svgW}`);
  assert.equal(drillCheck.lines.length, 2, "N2: 2 mover bars expected");
  assert(drillCheck.lines[0].h < 12 && drillCheck.lines[0].h > drillCheck.lines[1].h,
    `N2: moderate mover bars must use log/relative heights, got ${JSON.stringify(drillCheck.lines)}`);
  assert.equal(drillCheck.circles.length, 1, "N2: anomalies must render as dot matrix circles, not equal-height bars");
  assert(drillCheck.circles[0].cx < 30, `N2: anomaly dot must sit adaptively beside bars, not at x=42: ${JSON.stringify(drillCheck.circles)}`);
  assert.match(drillCheck.changesText, /2 异动.*1 异常/);

  // N5: prove #cw-spark-tip is genuinely reachable on visible #book-heat sparklines.
  assert(drillCheck.heatSparkCount > 0, "N5: #book-heat must render visible scrub sparklines");
  await page.locator("#book-heat svg.is-scrub-spark[data-spark-pts]").first().hover();
  const sparkTipOpen = await page.evaluate(() => {
    const tip = document.getElementById("cw-spark-tip");
    return tip ? {
      hidden: tip.hidden,
      text: tip.textContent?.trim() || "",
      maxHeight: tip.style.maxHeight,
      overflowY: getComputedStyle(tip).overflowY,
    } : null;
  });
  assert(sparkTipOpen && sparkTipOpen.hidden === false, `N5: hovering sparkline must show #cw-spark-tip: ${JSON.stringify(sparkTipOpen)}`);
  assert(sparkTipOpen.text.length > 4, "N5: #cw-spark-tip must display scrub readout");
  assert(parseInt(sparkTipOpen.maxHeight, 10) >= 80, `N5: #cw-spark-tip maxHeight missing: ${sparkTipOpen.maxHeight}`);
  const spark = page.locator('#book-heat svg[role="slider"]').first();
  await spark.press("Home");
  assert.equal(await page.locator("#cw-spark-tip circle").getAttribute("cx"), "3");
  await spark.press("End");
  assert.equal(await page.locator("#cw-spark-tip circle").getAttribute("cx"), "49");
  assert.equal(sparkTipOpen.overflowY, "auto", "N5: #cw-spark-tip must scroll vertically when clamped");
  await page.keyboard.press("Control+k");
  assert.equal(await page.evaluate(() => document.getElementById("cw-spark-tip")?.hidden), true,
    "N5: opening #cw-cmdk must dismiss #cw-spark-tip");
  await page.keyboard.press("Escape");

  // Signals: P2-16 #tape-view-seg + D-2 embedded counts + P2-01/P2-18 .infl-more-btn persistence + D-9 catalysts.
  await clickTab(page, "market");
  await waitForTab(page, "market");
  await page.locator("#market-tape-fold > summary").click();
  const tapeBefore = await page.evaluate(() => ({
    segViews: document.getElementById("tape-view-seg")?.classList.contains("seg--views"),
    qText: document.querySelector('#tape-view-seg [data-tape="quant"]')?.textContent?.trim(),
    tText: document.querySelector('#tape-view-seg [data-tape="t0"]')?.textContent?.trim(),
    catBtns: document.querySelectorAll("#catalysts-list .cat-plan-btn").length,
  }));
  assert.equal(tapeBefore.segViews, true, "P2-02: #tape-view-seg uses .seg--views");
  assert.match(tapeBefore.qText, /量化因子\s*2/);
  assert.match(tapeBefore.tText, /T\+0 盘面\s*1/);
  assert.equal(tapeBefore.catBtns, 0, "D-9: per-row catalyst 查看计划 buttons must be removed");
  await page.locator('#tape-view-seg [data-tape="t0"]').click();
  const tapeAfter = await page.evaluate(() => ({
    qDisp: getComputedStyle(document.getElementById("quant-card")).display,
    tDisp: getComputedStyle(document.getElementById("t0-card")).display,
  }));
  assert.equal(tapeAfter.qDisp, "none");
  assert.notEqual(tapeAfter.tDisp, "none");

  await page.locator("#infl-feed .infl-more-btn").click();
  assert.equal(await page.locator("#infl-feed .infl-more-btn").getAttribute("aria-expanded"), "true");
  gen += 1;
  await page.evaluate(() => loadData(true));
  await page.waitForTimeout(150);
  assert.equal(await page.locator("#infl-feed .infl-more-btn").getAttribute("aria-expanded"), "true",
    "P2-01: .infl-more-btn expanded state must persist across re-render");
  await clickTab(page, "plan");
  await waitForTab(page, "plan");
  // Plan: .wl-more-btn expand + persistence across refresh + D-3/D-12 micro-histogram.
  await page.locator("#watch-levels-list .wl-more-btn").click();
  assert.equal(await page.locator("#watch-levels-list .wl-more-btn").getAttribute("aria-expanded"), "true");
  gen += 1;
  await page.evaluate(() => loadData(true));
  await page.waitForTimeout(150);
  assert.equal(await page.locator("#watch-levels-list .wl-more-btn").getAttribute("aria-expanded"), "true",
    "P2-01: .wl-more-btn expanded state must persist across re-render");
  const tlMeta = await page.evaluate(() => {
    const planText = document.getElementById("panel-plan")?.innerText || "";
    const ctxBar = document.getElementById("plan-context-bar");
    const wlText = document.getElementById("watch-levels-list")?.innerText || "";
    const bearText = document.getElementById("bear-cases-body")?.innerText || "";
    const bearRef = document.querySelector("#bear-cases-body .plan-ctx-ref");
    const mergedRows = [...document.querySelectorAll("#watch-levels-list .wl-merged")].map(r => ({
      text: (r.innerText || "").replace(/\s+/g, " ").trim(),
      distCount: r.querySelectorAll(".wl-dist").length,
    }));
    return {
      hasSpark: !!document.querySelector("#plan-timeline-meta svg.fold-spark"),
      text: document.getElementById("plan-timeline-meta")?.textContent?.trim() || "",
      panelEmptyCount: document.querySelectorAll("#panel-plan .plan-panel-empty").length,
      groupEmptyCount: document.querySelectorAll("#panel-plan .plan-group-empty").length,
      ctxVisible: !!(ctxBar && !ctxBar.hidden && ctxBar.getBoundingClientRect().height > 0),
      ctxHead: ctxBar?.querySelector(".plan-ctx-head")?.innerText?.replace(/\s+/g, " ").trim() || "",
      ctxText: ctxBar?.innerText?.trim() || "",
      ctxDistCount: ctxBar ? ctxBar.querySelectorAll(".wl-dist").length : 0,
      wlHas00100: /00100/.test(wlText),
      wlHasDayLow: /当日低/.test(wlText),
      mergedRows,
      bearText,
      bearHasRefTicker: !!bearRef?.hasAttribute("data-ref-ticker"),
      bearHasArrow: /↑/.test(bearText),
      low20Count: (planText.match(/20日\s*低点/g) || []).length,
    };
  });
  assert.equal(tlMeta.panelEmptyCount, 0, "N1: unreachable .plan-panel-empty dead node must be removed");
  assert.equal(tlMeta.groupEmptyCount, 1, "N1: only #plan-opposition-card carries a reachable .plan-group-empty");
  assert.equal(tlMeta.ctxVisible, true, "D-10: #plan-context-bar must render for active focus ticker");
  assert.match(tlMeta.ctxHead, /13 条决策/, "P2-5: context bar head must keep decision count");
  assert.doesNotMatch(tlMeta.ctxHead, /2026-11-30|-plan/, "P2-5: context bar head must not repeat card date or raw -plan suffix");
  assert.match(tlMeta.ctxText, /00100[\s\S]*现\s*HK\$/, "D-10: #plan-context-bar must anchor focus ticker & price");
  assert(tlMeta.ctxDistCount >= 3, `P2-1: context bar must keep per-level distances for all 3 levels, got ${tlMeta.ctxDistCount}`);
  assert.equal(tlMeta.wlHas00100, false, "D-10: focus ticker 00100 must not repeat in #watch-levels-list");
  assert.equal(tlMeta.wlHasDayLow, true, "P2-4: day low must read 当日低 (distinct from 20日低)");
  const spcxRow = tlMeta.mergedRows.find(r => /SPCX/.test(r.text));
  assert(spcxRow && spcxRow.distCount === 2, `P2-1: SPCX merged row must carry both per-level distances: ${JSON.stringify(spcxRow)}`);
  const hkBookRow = tlMeta.mergedRows.find(r => /账面 HK/.test(r.text));
  assert(hkBookRow && hkBookRow.distCount === 2 && /\//.test(hkBookRow.text),
    `P2-1/P2-4: mixed pct/money merged row must keep both distances and separate with /: ${JSON.stringify(hkBookRow)}`);
  assert.match(tlMeta.bearText, /00100[\s\S]*见计划上下文/, "P2-2: #bear-cases-body must keep ticker text + static context tag");
  assert.equal(tlMeta.bearHasRefTicker, false, "P2-2: static context tag must not carry unused data-ref-ticker");
  assert.equal(tlMeta.bearHasArrow, false, "P2-2: static context tag must not show clickable ↑ arrow");
  assert(tlMeta.low20Count <= 1, `D-10: repeated '20日 低点' labels must be consolidated, got ${tlMeta.low20Count}`);
  assert.equal(tlMeta.hasSpark, true, "N3: >=3 distinct dates must render real-span micro-histogram");
  assert.match(tlMeta.text, /8 条 · 最新 11-27/, "N3: #plan-timeline-meta must retain latest MM-DD date");

  // Reflect: D-8 (single 净本金回报率) + D-14 (readouts) + P2-16 (.lg-toggle-all) + P2-03 stagger.
  await clickTab(page, "reflect");
  await waitForTab(page, "reflect");
  const reflectCheck = await page.evaluate(() => {
    const mktLabels = [...document.querySelectorAll("#mkt-cards .mkt-ret-label")].map(e => e.textContent.trim());
    return {
      mktLabels,
      eqReadout: document.getElementById("equity-readout")?.textContent?.trim() || "",
      pnlReadout: document.getElementById("daily-pnl-readout")?.textContent?.trim() || "",
    };
  });
  assert(reflectCheck.mktLabels.every(l => l !== "净本金回报率"),
    `D-8: #mkt-cards must not repeat 净本金回报率: ${JSON.stringify(reflectCheck.mktLabels)}`);
  assert.match(reflectCheck.eqReadout, /最新总利润/, "D-14: equity readout missing");
  assert.match(reflectCheck.pnlReadout, /区间累计/, "D-14: daily P&L readout missing");

  // Ledger batch toggle (P2-16).
  await page.locator('.review-switch button[aria-controls="ledger-card"]').click();
  await page.locator("#ledger-body .lg-toggle-all").waitFor({ state: "visible" });
  const lgDelay = await page.evaluate(() => getComputedStyle(document.getElementById("ledger-card")).animationDelay);
  assert.notEqual(lgDelay, "0s", "P2-03: #ledger-card must not get 0s stagger");
  await page.locator("#ledger-body .lg-toggle-all").click();
  const lgExpanded = await page.evaluate(() =>
    document.querySelector("#ledger-body .lg-toggle-all")?.getAttribute("aria-expanded")
  );
  assert.ok(lgExpanded === "true" || lgExpanded === "false");
  await context.close();

  // P2-3: 1024px desktop table widens ticker column so long holding names fit without truncation or row growth.
  {
    const dCtx = await browser.newContext({ viewport: { width: 1024, height: 844 } });
    const dPage = await dCtx.newPage();
    await stubLiveOrigin(dPage);
    await dPage.goto(base, { waitUntil: "networkidle" });
    await waitForData(dPage);
    await clickTab(dPage, "drill");
    await waitForTab(dPage, "drill");
    const book1024 = await dPage.evaluate(() => {
      const names = [...document.querySelectorAll("#book-table .book-name")];
      const rows = [...document.querySelectorAll("#book-table .book-row")];
      return {
        overflowX: document.documentElement.scrollWidth - window.innerWidth,
        truncated: names.filter(n => n.scrollWidth > n.clientWidth + 1).map(n => n.textContent.trim()),
        rowHeights: [...new Set(rows.map(r => r.offsetHeight))],
      };
    });
    assert.equal(book1024.overflowX, 0, "P2-3 (1024px drill): overflowX must be 0");
    assert.deepEqual(book1024.truncated, [], `P2-3 (1024px): .book-name must not truncate: ${JSON.stringify(book1024.truncated)}`);
    assert(book1024.rowHeights.every(h => h >= 44 && h <= 46), `P2-3 (1024px): desktop rows must stay single-line (44-46px), got ${JSON.stringify(book1024.rowHeights)}`);
    await dCtx.close();
  }

  // P2-13 (320px brand vs first tab alignment), P2-14 (footer details links >= 44px),
  // N3 (<3 distinct days omits histogram while keeping latest date), and N4 (narrow .book-name wraps cleanly).
  for (const width of [320, 390]) {
    const mCtx = await browser.newContext({ viewport: { width, height: 844 } });
    const mPage = await mCtx.newPage();
    await stubLiveOrigin(mPage, {
      patch: (name, json) => {
        const twoDays = [
          { date: "2026-11-30", ticker: "NVDA", action: "hold", outcome: "pending", confidence: 0.7 },
          { date: "2026-11-27", ticker: "AAPL", action: "hold", outcome: "pending", confidence: 0.7 },
        ];
        if (name === "dashboard.json") { json.recent_decisions = twoDays; return json; }
        if (name === "influencer_feed.json") {
        return {
          generated_at: new Date().toISOString(),
          items: Array.from({ length: 5 }, (_, i) => ({
            author: "Musk", stance: "neutral", relevance: 0.8,
            summary_cn: `Signal item ${i + 1}`, origin: "truthsocial",
          })),
        };
      }
      if (name === "decision_trail.json") { json.plan_timeline = twoDays; return json; }
        return null;
      },
    });
    await mPage.goto(base, { waitUntil: "networkidle" });
    await waitForData(mPage);
    const geom = await mPage.evaluate(() => {
      const brand = document.querySelector(".brand")?.getBoundingClientRect();
      const firstTab = document.querySelector(".topbar .tabs .tab-btn")?.getBoundingClientRect();
      const det = document.querySelector(".site-footer-links details");
      if (det) det.open = true;
      const linkHeights = [...document.querySelectorAll(".site-footer-links details > a")]
        .map(a => Math.round(a.getBoundingClientRect().height));
      return {
        overflowX: document.documentElement.scrollWidth - window.innerWidth,
        brandLeft: brand?.left ?? 0,
        tabLeft: firstTab?.left ?? 0,
        linkHeights,
      };
    });
    assert.equal(geom.overflowX, 0, `${width}px overflowX must be 0`);
    assert(Math.abs(geom.tabLeft - geom.brandLeft) <= 1,
      `P2-13 (${width}px): tabLeft=${geom.tabLeft} must align with brandLeft=${geom.brandLeft}`);
    assert(geom.linkHeights.length >= 3 && geom.linkHeights.every(h => h >= 44),
      `P2-14 (${width}px): footer details links must be >=44px, got ${JSON.stringify(geom.linkHeights)}`);

    await clickTab(mPage, "drill");
    await waitForTab(mPage, "drill");
    const bookNames = await mPage.evaluate(() => {
      const names = [...document.querySelectorAll("#book-table .book-name")];
      return {
        overflowX: document.documentElement.scrollWidth - window.innerWidth,
        count: names.length,
        truncated: names.filter(n => n.scrollWidth > n.clientWidth + 1).map(n => n.textContent.trim()),
        whiteSpaces: [...new Set(names.map(n => getComputedStyle(n).whiteSpace))],
      };
    });
    assert.equal(bookNames.overflowX, 0, `N4 (${width}px drill): overflowX must be 0`);
    assert(bookNames.count > 0, `N4 (${width}px): expected holding rows`);
    assert.deepEqual(bookNames.truncated, [], `N4 (${width}px): .book-name must wrap instead of truncating`);
    assert.deepEqual(bookNames.whiteSpaces, ["normal"], `N4 (${width}px): .book-name must allow wrapping`);

    await clickTab(mPage, "plan");
    await waitForTab(mPage, "plan");
    const sparseTl = await mPage.evaluate(() => ({
      hasSpark: !!document.querySelector("#plan-timeline-meta svg.fold-spark"),
      text: document.getElementById("plan-timeline-meta")?.textContent?.trim() || "",
    }));
    assert.equal(sparseTl.hasSpark, false, `N3 (${width}px): <3 distinct dates must not draw misleading 2-bar histogram`);
    assert.match(sparseTl.text, /2 条 · 最新 11-30/, `N3 (${width}px): sparse timeline must keep latest date`);
    await mCtx.close();
  }

  // 8-P2-1 / 9-P2-1: sub-320px narrow viewports keep watch-levels rows overflow-free without collapsing cells or vertical 1-char stacking.
  {
    const nCtx = await browser.newContext({ viewport: { width: 160, height: 844 } });
    const nPage = await nCtx.newPage();
    await stubLiveOrigin(nPage, {
      patch: (name, json) => {
        if (name === "dashboard.json") {
          json.recent_plans = [{
            date: "2026-11-30",
            file: "2026-11-30-plan.json",
            plan: {
              date: "2026-11-30",
              decisions_count: 13,
              watch_levels: {
                "00100_oversold_reclaim_trigger_hkd": 110.1,
                "00100_20d_low_hkd": 86.8,
                "00100_preposition_invalidation_hkd": 58.7053,
                "07226_day_low_hkd": 1.73,
                "03033_20d_low_hkd": 3.3,
                "01810_stop_loss_hkd": 11.69,
                "spcX_20d_low_usd": 112.93,
                "spcX_20d_high_usd": 147.6,
                "hk_leg_float_loss_pct": -64.28,
                "hk_leg_force_derisk_hkd": -90000,
              },
            },
          }];
          return json;
        }
        return null;
      },
    });
    await nPage.goto(base, { waitUntil: "networkidle" });
    await waitForData(nPage);
    await nPage.evaluate(() => document.querySelector('[role="tab"][data-tab="plan"]')?.click());
    await waitForTab(nPage, "plan");
    for (const width of [160, 201, 240, 265, 280, 290, 320]) {
      await nPage.setViewportSize({ width, height: 844 });
      await nPage.waitForTimeout(40);
      const narrowPlan = await nPage.evaluate(() => {
        const overflows = [];
        const vertical = [];
        for (const row of document.querySelectorAll("#watch-levels-list .wl-row")) {
          const rr = row.getBoundingClientRect();
          if (!rr.width || !rr.height) continue;
          for (const ch of row.children) {
            const cs = getComputedStyle(ch);
            const txt = ch.textContent.trim();
            if (cs.display === "none" || !txt) continue;
            const cr = ch.getBoundingClientRect();
            const ov = Math.round(ch.scrollWidth - ch.clientWidth);
            if (ov > 1 || cr.width <= 0 || cr.right > rr.right + 1) {
              overflows.push({ cls: ch.className, ov, w: Math.round(cr.width), txt: txt.slice(0, 40) });
            }
            const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.2 || 16;
            const lines = Math.round(cr.height / lh);
            const chars = txt.replace(/\s/g, "").length;
            if (chars >= 3 && lines >= 2 && cr.width <= (parseFloat(cs.fontSize) || 12) * 1.9) {
              vertical.push({ cls: ch.className, w: Math.round(cr.width), lines, txt: txt.slice(0, 40) });
            }
          }
        }
        return {
          overflowX: document.documentElement.scrollWidth - window.innerWidth,
          rowCount: document.querySelectorAll("#watch-levels-list .wl-row").length,
          overflows,
          vertical,
        };
      });
      assert.equal(narrowPlan.overflowX, 0, `9-P2-1 (${width}px plan): overflowX must be 0`);
      assert(narrowPlan.rowCount > 0, `9-P2-1 (${width}px plan): expected watch-level rows`);
      assert.deepEqual(narrowPlan.overflows, [],
        `9-P2-1 (${width}px plan): watch-level cells must not overflow or collapse: ${JSON.stringify(narrowPlan.overflows)}`);
      assert.deepEqual(narrowPlan.vertical, [],
        `9-P2-1 (${width}px plan): watch-level cells must not stack 1-char per line: ${JSON.stringify(narrowPlan.vertical)}`);
    }
    await nCtx.close();
  }
}

async function testHeroBarsLedgerAndSparklineContracts(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  const fx = 7.8416;
  const overview_equity = [
    {
      date: "2026-12-29", us_asof: "2026-12-29", hk_asof: "2026-12-29",
      us_total_value: 3400, hk_total_value: 54000, us_cash: 180, hk_cash: 2500,
      us_equity: 5800, hk_equity: 61200, us_total_cost: 4700, hk_total_cost: 120000,
      us_profit: 1100, hk_profit: -58800, us_today_change: 40, hk_today_change: 156.832,
    },
    {
      date: "2026-12-30", us_asof: "2026-12-30", hk_asof: "2026-12-30",
      us_total_value: 3266.76, hk_total_value: 54618.4, us_cash: 178.37, hk_cash: 2482.02,
      us_equity: 5664.51, hk_equity: 61877.56, us_total_cost: 4741.59, hk_total_cost: 120483.5,
      // Deliberate profit-diff vs canonical today_change divergence (sign flip)
      us_profit: 758.17, hk_profit: -56351.92, us_today_change: -151.6, hk_today_change: 2448.08,
    },
    {
      date: "2026-12-31", us_asof: "2026-12-30", hk_asof: "2026-12-31",
      us_total_value: 3266.76, hk_total_value: 53393.2, us_cash: 178.37, hk_cash: 2482.02,
      us_equity: 5664.51, hk_equity: 60652.36, us_total_cost: 4741.59, hk_total_cost: 120483.5,
      us_profit: 736.89, hk_profit: -57577.12, us_today_change: -151.6, hk_today_change: -1225.2,
    },
  ];
  await stubLiveOrigin(page, {
    patch: (name, payload) => {
      if (name !== "overview.json" && name !== "dashboard.json") return null;
      return {
        ...payload,
        generated_at: "2026-12-31T03:33:41Z",
        fx: { ...(payload.fx || {}), usdhkd: fx },
        totals: {
          us: { ...(payload.totals?.us || {}), value_usd: 3266.76, cost_usd: 4741.59, pnl_usd: -1474.82, realized_usd: 2397.75, today_change_usd: -151.6, cash_usd: 178.37 },
          hk: { ...(payload.totals?.hk || {}), value_hkd: 53393.2, cost_hkd: 120483.5, pnl_hkd: -67090.3, realized_hkd: 7259.16, today_change_hkd: -1225.2, cash_hkd: 2482.02 },
        },
        delta: {
          us: { ...(payload.delta?.us || {}), session_date: "2026-12-30", today_pct: null },
          hk: { ...(payload.delta?.hk || {}), session_date: "2026-12-31", today_pct: -2.15 },
        },
        overview_equity,
        ...(name === "dashboard.json" ? { snapshots: overview_equity, snapshots_columns: null } : {}),
      };
    },
  });
  await page.goto(base, { waitUntil: "networkidle" });
  await waitForData(page);
  await page.locator(".reading-fold:has(#portfolio-legs) > summary").click();
  const res = await page.evaluate(() => {
    const bars = [...document.querySelectorAll(".ht-chart .rc-bars > i")].map(el => ({
      cls: el.className,
      reading: el.getAttribute("data-reading"),
    }));
    const ths = [...document.querySelectorAll("#portfolio-legs thead th")].map(el => el.textContent.trim());
    const rows = [...document.querySelectorAll("#portfolio-legs tbody tr")].map(tr => ({
      th: tr.querySelector("th").textContent.trim(),
      sessionTd: tr.querySelectorAll("td")[4]?.textContent.replace(/^最近交易日|^当日盈亏/, "").trim(),
      sessionTitle: tr.querySelectorAll("td")[4]?.getAttribute("title") || "",
    }));
    const spark = document.querySelector("#portfolio-history svg.spark");
    const htKicker = document.querySelector("#hero-today .overview-card-kicker")?.textContent.trim() || "";
    const htTotal = document.querySelector("#hero-today .ht-total");
    return {
      bars,
      ths,
      rows,
      htKicker,
      htTotalText: htTotal ? htTotal.textContent.trim() : "",
      htTotalTitle: htTotal ? (htTotal.getAttribute("title") || "") : "",
      sparkAria: spark ? spark.getAttribute("aria-label") : null,
      sparkDataLabel: spark ? spark.getAttribute("data-spark-label") : null,
    };
  });
  // #4572: 12-30 bar is positive (+160.59 USD canonical), 12-31 bar is HK-only (-156.24 USD)
  assert.equal(res.bars.length, 3);
  assert.equal(res.bars[1].cls, "up");
  assert.match(res.bars[1].reading, /^12-30 · \+\$160\.59$/);
  assert.equal(res.bars[2].cls, "down");
  assert.match(res.bars[2].reading, /^12-31 · −\$156\.24$/);
  // #4581: cross-session hero headline aligns with canonical last bar instead of summing US 12-30 + HK 12-31
  assert.equal(res.htKicker, "最近交易日 12-31 · USD");
  assert.equal(res.htTotalText, "−$156.24");
  assert.match(res.htTotalTitle, /12-30.*12-31.*不跨日合计/);
  // #4574: cross-session ledger header is 最近交易日 and combined cell is —
  assert.equal(res.ths[5], "最近交易日");
  assert.equal(res.rows[0].sessionTd, "—");
  assert.match(res.rows[0].sessionTitle, /12-30.*12-31/);
  assert.match(res.rows[1].sessionTd, /12-30/);
  assert.match(res.rows[2].sessionTd, /12-31/);
  // #4573: sparkline aria-label does not duplicate 走势
  assert.equal(res.sparkAria, "近期走势");
  assert.equal(res.sparkDataLabel, "近期走势");
  await context.close();
}

async function main() {
  const server = serveWorkspace();
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const base = `http://127.0.0.1:${server.address().port}/`;
  const executablePath = process.env.CHROME_EXE || undefined;
  const browser = await chromium.launch(executablePath ? {
    executablePath, args: ["--no-sandbox"],
  } : {});
  // `SPEC_ONLY=name,name` runs a subset. A browser contract measured before the
  // layout settles is load-sensitive (see the verdict-deck case), and re-running
  // one case used to mean editing this list and remembering to put it back.
  const only = (process.env.SPEC_ONLY || "").split(",").map(s => s.trim()).filter(Boolean);
  const selected = browserShard();
  const run = async (name, fn) => {
    if (!selected(name)) return;
    if (only.length && !only.includes(name)) return;
    const started = Date.now();
    await fn();
    console.log(`${name}: ${Date.now() - started}ms`);
  };
  try {
    await run("testDashboardTraysKeepTheirSummariesAnchored", () =>
      testDashboardTraysKeepTheirSummariesAnchored(browser, base));
    await run("testOverviewRailIslandMorphsCompactAndExpanded", () =>
      testOverviewRailIslandMorphsCompactAndExpanded(browser, base));
    await run("testGoldHistoryDetailsExpandFromOneLine", () => testGoldHistoryDetailsExpandFromOneLine(browser, base));
    await run("testSessionMoneyAndPassiveCoverageAreExplicit", () => testSessionMoneyAndPassiveCoverageAreExplicit(browser, base));
    await run("testBenchmarkScoresShowBothDenominators", () => testBenchmarkScoresShowBothDenominators(browser, base));
    await run("testDailyPnlUsesOneLatestReadingPerMarketSession", () => testDailyPnlUsesOneLatestReadingPerMarketSession(browser, base));
    await run("testNoChartPaintsOneLabelOverAnother", () => testNoChartPaintsOneLabelOverAnother(browser, base));
    await run("testOnlyActivePanelAcceptsFocus", () => testOnlyActivePanelAcceptsFocus(browser, base));
    await run("runtime", () => testRuntime(browser, base));
    await run("testSessionLabelsAndReflectUnits", () => testSessionLabelsAndReflectUnits(browser, base));
    await run("testCalibrationUsesTheActiveSampleCount", () => testCalibrationUsesTheActiveSampleCount(browser, base));
    await run("testAStaleFxRateSaysSoOnTheHero", () => testAStaleFxRateSaysSoOnTheHero(browser, base));
    await run("testTheHeroCurveReadsOutTheDayUnderThePointer", () =>
      testTheHeroCurveReadsOutTheDayUnderThePointer(browser, base));
    await run("testDrawdownUsesPublishedHistory", () => testDrawdownUsesPublishedHistory(browser, base));
    await run("testMissingFxDoesNotFabricateCombinedValues", () => testMissingFxDoesNotFabricateCombinedValues(browser, base));
    await run("testPeerDivergenceNamesEachQuoteSession", () => testPeerDivergenceNamesEachQuoteSession(browser, base));
    await run("testTheProfitRulerPrintsThePositionItDraws", () => testTheProfitRulerPrintsThePositionItDraws(browser, base));
    await run("testExposureComparesSharesWithinEachLeg", () => testExposureComparesSharesWithinEachLeg(browser, base));
    await run("testNewsDigestGeneratedTimeUsesHkt", () => testNewsDigestGeneratedTimeUsesHkt(browser, base));
    await run("testCurrentHoldingsOwnDecisionMatrixMembership", () => testCurrentHoldingsOwnDecisionMatrixMembership(browser, base));
    await run("testLiveDataOrigin", () => testLiveDataOrigin(browser, base));
    await run("testTheFirstTabAwayFromOverviewIsWarmedBeforeItIsOpened", () =>
      testTheFirstTabAwayFromOverviewIsWarmedBeforeItIsOpened(browser, base));
    await run("testADataBranchAheadOfPagesDoesNotFailTheFirstTab", () =>
      testADataBranchAheadOfPagesDoesNotFailTheFirstTab(browser, base));
    await run("testADataBranchThatNeverAnswersFallsBackToThisOrigin", () =>
      testADataBranchThatNeverAnswersFallsBackToThisOrigin(browser, base));
    await run("testASidecarFallbackThatNeverAnswersReleasesTheTab", () =>
      testASidecarFallbackThatNeverAnswersReleasesTheTab(browser, base));
    await run("testAStaleSidecarDoesNotHoldAPaintedTabOnTheNetwork", () =>
      testAStaleSidecarDoesNotHoldAPaintedTabOnTheNetwork(browser, base));
    await run("testGuardrailTallyFollowsTheRows", () => testGuardrailTallyFollowsTheRows(browser, base));
    await run("testOverviewDoesNotOverwriteTheDetailPanelsCards", () => testOverviewDoesNotOverwriteTheDetailPanelsCards(browser, base));
    await run("testEquityTouch", () => testEquityTouch(browser, base));
    await run("testTabGuardWithoutForcedLayout", () => testTabGuardWithoutForcedLayout(browser, base));
    await run("testMobilePagerCommitsStateAtTheRealSnapPoint", () =>
      testMobilePagerCommitsStateAtTheRealSnapPoint(browser, base));
    await run("testNativePagerGestureSequences", () =>
      testNativePagerGestureSequences(browser, base));
    await run("testTopbarFitsWhenRefreshLabelSwaps", () => testTopbarFitsWhenRefreshLabelSwaps(browser, base));
    await run("testDashboardGuides", () => testDashboardGuides(browser, base));
    await run("testDashboardShellAndFilters", () => testDashboardShellAndFilters(browser, base));
    await run("testHeaderSharesTheContentColumn", () => testHeaderSharesTheContentColumn(browser, base));
    await run("testTraceRowsFitPhoneWidths", () => testTraceRowsFitPhoneWidths(browser, base));
    await run("testHoldingsAndHeroNeverTruncate", () => testHoldingsAndHeroNeverTruncate(browser, base));
    await run("testVerdictDeckFillsItsBoxAndRanksGatesBySeverity", () => testVerdictDeckFillsItsBoxAndRanksGatesBySeverity(browser, base));
    await run("testVerdictDeckPagerTracksTheVisualCard", () => testVerdictDeckPagerTracksTheVisualCard(browser, base));
    await run("testHeroBrierChipNamesItsSample", () => testHeroBrierChipNamesItsSample(browser, base));
    await run("testASidecarStillReachesItsCardWhenThePagerIsStillSettling", () => testASidecarStillReachesItsCardWhenThePagerIsStillSettling(browser, base));
    await run("testFailedSidecarRefreshKeepsTheLastGoodValue", () => testFailedSidecarRefreshKeepsTheLastGoodValue(browser, base));
    await run("testTheDebateTrailIsAListOfCasesNotAWallOfText", () => testTheDebateTrailIsAListOfCasesNotAWallOfText(browser, base));
    await run("testThePlanTimelineClampsItsRationales", () => testThePlanTimelineClampsItsRationales(browser, base));
    await run("testAddSideCardExplainsWhyThereIsNoAdd", () => testAddSideCardExplainsWhyThereIsNoAdd(browser, base));
    await run("testALeveragedRowWithoutVolatilityPrintsNoUndefined", () => testALeveragedRowWithoutVolatilityPrintsNoUndefined(browser, base));
    await run("testNoTabPrintsAMissingNumber", () => testNoTabPrintsAMissingNumber(browser, base));
    await run("testALossReadsWithOneMinusOnEveryTab", () => testALossReadsWithOneMinusOnEveryTab(browser, base));
    await run("testDataHealthAnswersIsAnythingWrongAtEveryWidth", () => testDataHealthAnswersIsAnythingWrongAtEveryWidth(browser, base));
    await run("testHealthFoldAutoExpandsOnlyOnWarnOrBad", () => testHealthFoldAutoExpandsOnlyOnWarnOrBad(browser, base));
    await run("testCrashedCollectionFallbackNeedsAttention", () => testCrashedCollectionFallbackNeedsAttention(browser, base));
    await run("testUnconfirmedDeliveryIsNotAllDelivered", () => testUnconfirmedDeliveryIsNotAllDelivered(browser, base));
    await run("testIndependentProductEvidenceInDeliveryPanel", () => testIndependentProductEvidenceInDeliveryPanel(browser, base));
    await run("testUncountedDueSlotsAreNotAllDelivered", () => testUncountedDueSlotsAreNotAllDelivered(browser, base));
    await run("testACopiedDeliveryReadingSaysSo", () => testACopiedDeliveryReadingSaysSo(browser, base));
    await run("testFooterDegradationsCountOnlyTheWindow", () => testFooterDegradationsCountOnlyTheWindow(browser, base));
    await run("testDataHealthDrillsDownWhereYouTapAndSurvivesARefresh", () => testDataHealthDrillsDownWhereYouTapAndSurvivesARefresh(browser, base));
    await run("testAnOldScheduleIsOneWatchItemNotOnePerJob", () => testAnOldScheduleIsOneWatchItemNotOnePerJob(browser, base));
    await run("testTheSearchVisibilityCardFitsWithoutOverflowing", () => testTheSearchVisibilityCardFitsWithoutOverflowing(browser, base));
    await run("testEveryAddCampaignRowStartsOnTheSameLine", () => testEveryAddCampaignRowStartsOnTheSameLine(browser, base));
    await run("testTheValidationLedgerRendersItsVerdictsAndFitsAPhone", () => testTheValidationLedgerRendersItsVerdictsAndFitsAPhone(browser, base));
    await run("testAPanelSaysWhenItsDataDidNotLoad", () => testAPanelSaysWhenItsDataDidNotLoad(browser, base));
    await run("testAnEmptyRadarAndBriefCardSayWhatFailed", () => testAnEmptyRadarAndBriefCardSayWhatFailed(browser, base));
    await run("testMoversSayWhichSessionTheyAreFrom", () => testMoversSayWhichSessionTheyAreFrom(browser, base));
    await run("testAnUnrepresentativeShadowReplayIsNotCalledTimingAlpha", () => testAnUnrepresentativeShadowReplayIsNotCalledTimingAlpha(browser, base));
    await run("testCardRhythmIsOneScalePerTier", () => testCardRhythmIsOneScalePerTier(browser, base));
    await run("testEveryPhoneControlIsAFingerTarget", () => testEveryPhoneControlIsAFingerTarget(browser, base));
    await run("testEveryControlAnswersAPress", () => testEveryControlAnswersAPress(browser, base));
    await run("testButtonDefaultsDoNotOverrideComponentFonts", () => testButtonDefaultsDoNotOverrideComponentFonts(browser));
    await run("testRelativeAgeLabelsKeepTheirGlyphsApart", () => testRelativeAgeLabelsKeepTheirGlyphsApart(browser, base));
    await run("testTabGlint", () => testTabGlint(browser, base));
    await run("testTheAgeTailUsesHongKongTime", () => testTheAgeTailUsesHongKongTime(browser, base));
    await run("testNoBlockIsPaintedTheColourOfWhatItSitsOn", () => testNoBlockIsPaintedTheColourOfWhatItSitsOn(browser, base));
    await run("testBookViewMenuAndHeaderSort", () => testBookViewMenuAndHeaderSort(browser, base));
    await run("testHoldingsControlsAndCopyStayCompact", () => testHoldingsControlsAndCopyStayCompact(browser, base));
    await run("testHeroBarsLedgerAndSparklineContracts", () =>
      testHeroBarsLedgerAndSparklineContracts(browser, base));
    await run("testR5DeepStateLifecycleAndOverlayContracts", () =>
      testR5DeepStateLifecycleAndOverlayContracts(browser, base));
    await run("testR5DeepFlagshipInteractionsAndDensity", () =>
      testR5DeepFlagshipInteractionsAndDensity(browser, base));
  } finally {
    await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
}

module.exports = { serveWorkspace, stubLiveOrigin, waitForData, clickTab, waitForTab };
if (require.main === module) main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
