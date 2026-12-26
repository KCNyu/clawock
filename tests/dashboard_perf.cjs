"use strict";

const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { serveWorkspace, stubLiveOrigin, waitForData, clickTab, waitForTab } =
  require("./dashboard_tab_runtime.spec.js");

function percentile(values, p) {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.ceil(sorted.length * p) - 1];
}

function observe() {
  const stats = window.bench = { longTasks: 0, longMs: 0, cls: 0, clsEvents: [], charts: 0,
    chartMs: 0, hidden: 0, repeated: 0 };
  // Test realm only. Count synchronous page parses, including cache reads.
  stats.parseMs = stats.parseCalls = 0;
  const parse = JSON.parse;
  JSON.parse = function (...args) {
    const start = performance.now();
    try {
      return Reflect.apply(parse, this, args);
    } finally {
      stats.parseMs += performance.now() - start;
      stats.parseCalls++;
    }
  };
  function watch(type, record) {
    new PerformanceObserver(list => list.getEntries().forEach(record))
      .observe({ type, buffered: true });
  }
  watch("longtask", e => { stats.longTasks++; stats.longMs += e.duration; });
  watch("largest-contentful-paint", e => { stats.lcpMs = e.startTime; });
  let start = -Infinity, last = -Infinity, score = 0;
  watch("layout-shift", e => {
    if (e.hadRecentInput) return;
    if (e.startTime - last >= 1000 || e.startTime - start >= 5000) {
      start = e.startTime;
      score = 0;
    }
    last = e.startTime;
    stats.cls = Math.max(stats.cls, score += e.value);
    const sources = (e.sources || []).map(s => {
      const el = s.node;
      const node = el && el.nodeType === 1
        ? `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${el.className && typeof el.className === "string" ? "." + el.className.trim().split(/\s+/).slice(0, 3).join(".") : ""}`
        : String(el);
      const rect = r => r ? [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)] : null;
      return { node, prev: rect(s.previousRect), curr: rect(s.currentRect) };
    });
    stats.clsEvents.push({ t: +e.startTime.toFixed(1), val: +e.value.toFixed(5), session: +score.toFixed(5), sources });
  });
}

async function replay(browser, viewport, base) {
  const page = await browser.newPage({ viewport });
  try {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Performance.enable");
    const metrics = async () => Object.fromEntries(
      (await cdp.send("Performance.getMetrics")).metrics.map(m => [m.name, m.value]));
    await page.addInitScript(observe);
    await stubLiveOrigin(page);
    page.on("pageerror", error => console.error(error.message));
    await page.addInitScript(() => {
      document.addEventListener("load", event => {
        if (event.target.src?.endsWith("/echarts.min.js")) instrumentCharts();
      }, true);
      function instrumentCharts() {
        const init = echarts.init;
        window.trackedCharts = [];
        window.echarts = { ...echarts, init: function (element, ...args) {
          if (!element.getClientRects().length) bench.hidden++;
          if (echarts.getInstanceByDom(element)) bench.repeated++;
          const start = performance.now();
          const chart = init.call(this, element, ...args);
          bench.chartMs += performance.now() - start;
          bench.charts++;
          window.trackedCharts.push(chart);
          return chart;
        } };
      }
    });
    await page.goto(base, { waitUntil: "domcontentloaded" });
    await waitForData(page);
    const initial = await page.evaluate(async () => {
      await new Promise(requestAnimationFrame);
      // Application readiness proxy: first frame after the existing overview
      // readiness check. Capture initial resources before exercising controls.
      const interactiveMs = performance.now();
      // The detail warmup starts after readiness; "eager" means what was fetched
      // by the time the page became ready, not what arrives during this 600ms wait.
      const eagerDetail = performance.getEntriesByType("resource")
        .filter(e => /(dashboard\.render\.js|echarts\.min\.js)$/.test(new URL(e.name).pathname))
        .reduce((sum, e) => sum + e.transferSize, 0);
      await new Promise(resolve => setTimeout(resolve, 600));
      const resources = performance.getEntriesByType("resource");
      const bytes = re => resources.filter(e => re.test(new URL(e.name).pathname))
        .reduce((sum, e) => sum + e.transferSize, 0);
      const [navigation] = performance.getEntriesByType("navigation");
      const [fcp] = performance.getEntriesByName("first-contentful-paint");
      return { interactiveMs, ...bench, domMs: navigation.domContentLoadedEventEnd,
        loadMs: navigation.loadEventEnd, fcpMs: fcp.startTime, elements: document.querySelectorAll("*").length,
        nodes: (() => {
          const walker = document.createTreeWalker(document, NodeFilter.SHOW_ALL);
          let count = 1;
          while (walker.nextNode()) count++;
          return count;
        })(),
        cssBytes: bytes(/\.css$/), jsBytes: bytes(/\.js$/), dataBytes: bytes(/\.json$/),
        fontBytes: bytes(/\.woff2?$/), eagerDetail };
    });
    const cold = await metrics();
    const frames = await page.evaluate(async () => {
      const plot = document.querySelector(".hs-scrub");
      const rect = plot.getBoundingClientRect();
      const move = i => plot.dispatchEvent(new PointerEvent("pointermove", {
        bubbles: true, pointerType: "mouse", clientX: rect.left + rect.width * i / 40
      }));
      const frame = () => new Promise(requestAnimationFrame);
      async function sample(action) {
        const intervals = [], work = [];
        let t = await frame();
        for (let i = 0; i < 40; i++) {
          const start = performance.now();
          action(i);
          work.push(performance.now() - start);
          const next = await frame();
          intervals.push(next - t);
          t = next;
        }
        return { intervals, work };
      }
      const hover = await sample(move);
      plot.dispatchEvent(new PointerEvent("pointerleave", { pointerType: "mouse" }));
      const root = document.scrollingElement;
      const target = root.scrollHeight > root.clientHeight ? root : plot.closest(".panel");
      const distance = target.scrollHeight - target.clientHeight;
      if (distance <= 0) throw Error("No scroll path");
      const scroll = await sample(i => target.scrollTo({ top: distance * (i + 1) / 40, behavior: "instant" }));
      target.scrollTo({ top: 0, behavior: "instant" });
      await frame();
      if (!document.querySelector(".hs-read").textContent) throw Error("No readout");
      const style = document.createElement("style");
      style.textContent = "* { backdrop-filter: none !important }";
      document.head.append(style);
      await frame();
      const flat = await sample(move);
      style.remove();
      return { hover, scroll, flat };
    });
    const before = await metrics();
    // A single JS task isolates synchronous layout from normal frame rendering.
    await page.evaluate(() => {
      const plot = document.querySelector(".hs-scrub");
      const rect = plot.getBoundingClientRect();
      for (let i = 0; i < 40; i++) plot.dispatchEvent(new PointerEvent("pointermove", {
        bubbles: true, pointerType: "mouse", clientX: rect.left + rect.width * i / 40
      }));
    });
    const after = await metrics();
    // Replay the actual polling path against the same generation. Count
    // work separately from the frame samples, including same-task event bursts.
    const diagnostics = await page.evaluate(async () => {
      const counts = { pollRenders: 0, navPaints: 0, resizeSyncs: 0 };
      const original = { render, paintMobileNav, syncChartSizes };
      try {
        window.render = (...args) => { counts.pollRenders++; return original.render(...args); };
        await loadData(false);
        window.paintMobileNav = () => { counts.navPaints++; original.paintMobileNav(); };
        window.syncChartSizes = () => { counts.resizeSyncs++; original.syncChartSizes(); };
        for (let i = 0; i < 40; i++) window.dispatchEvent(new Event("resize"));
        await new Promise(requestAnimationFrame);
        counts.resizePaints = counts.navPaints;
        counts.navPaints = 0;
        const pager = document.getElementById("pager");
        for (let i = 0; i < 40; i++) pager.dispatchEvent(new Event("scroll"));
        await new Promise(requestAnimationFrame);
        return counts;
      } finally {
        Object.assign(window, original);
      }
    });
    // Include input automation and readiness polling in this end-to-end span.
    const tabStart = performance.now();
    await clickTab(page, "reflect");
    await waitForTab(page, "reflect");
    diagnostics.reflectReadyMs = performance.now() - tabStart;
    if (await page.locator("#daily-detail").count()) {
      assert.equal(await page.locator('script[src*="echarts.min"]').count(), 0);
      await page.evaluate(() => {
        document.getElementById("daily-detail").open = true;
        document.getElementById("returns-detail").open = true;
      });
    }
    await page.waitForFunction(() => window.echarts &&
      echarts.getInstanceByDom(document.getElementById("chart-daily-pnl")) &&
      echarts.getInstanceByDom(document.getElementById("chart-realized")));
    const charts = await page.evaluate(() => {
      const { charts, chartMs, hidden, repeated } = bench;
      bench.chartsBeforeTheme = charts;
      return { charts, chartMs, hidden, repeated };
    });
    await page.emulateMedia({ colorScheme: "dark" });
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    diagnostics.disposed = await page.evaluate(() => window.trackedCharts.slice(0, bench.chartsBeforeTheme)
      .filter(chart => chart.isDisposed()).length);
    // 60 Hz runner. A 16.8 ms timestamp delta alone is not a lost refresh.
    function dropRate(intervals) {
      const lost = intervals.reduce((n, t) => n + Math.max(0, Math.round(t / (1000 / 60)) - 1), 0);
      return lost / (intervals.length + lost);
    }
    return { ...initial, ...charts, ...diagnostics, scriptMs: cold.ScriptDuration * 1000,
      heapBytes: cold.JSHeapUsedSize, layouts: cold.LayoutCount,
      styleMs: cold.RecalcStyleDuration * 1000, layoutMs: cold.LayoutDuration * 1000,
      styles: cold.RecalcStyleCount, burstLayouts: after.LayoutCount - before.LayoutCount,
      noBlurMs: frames.flat.intervals, hoverMs: frames.hover.intervals, handlerMs: frames.hover.work, scrollMs: frames.scroll.intervals,
      dropRate: dropRate(frames.scroll.intervals), hoverDropRate: dropRate(frames.hover.intervals) };
  } finally {
    await page.close();
  }
}

async function main() {
  const browser = await chromium.launch();
  const servers = { after: serveWorkspace() };
  if (process.env.BASELINE_SITE) servers.before = serveWorkspace(require("node:path").resolve(process.env.BASELINE_SITE));
  try {
    for (const server of Object.values(servers)) {
      await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
    }
    for (const [width, height] of [[1440, 900], [390, 844]]) {
      const results = { before: [], after: [] };
      for (let i = 0; i < 5; i++) {
        const order = Object.keys(servers);
        for (const phase of i % 2 ? order : order.reverse()) {
          const base = "http://127.0.0.1:" + servers[phase].address().port;
          results[phase].push(await replay(browser, { width, height }, base));
        }
      }
      for (const phase of ["before", "after"]) {
        const runs = results[phase];
        if (!runs.length) continue;
        const summary = {};
        for (const key of Object.keys(runs[0])) {
          if (key === "clsEvents") continue;
          const values = runs.flatMap(r => r[key]);
          assert(values.every(Number.isFinite), key);
          summary[key] = [0.5, 0.95].map(p => +percentile(values, p).toFixed(4));
        }
        const clsValues = runs.map(r => r.cls);
        const clsSummary = {
          p50: +percentile(clsValues, 0.5).toFixed(4),
          p75: +percentile(clsValues, 0.75).toFixed(4),
          p95: +percentile(clsValues, 0.95).toFixed(4),
          runs: clsValues.map(v => +v.toFixed(5)),
          sources: runs.slice(0, 3).map(r => r.clsEvents),
        };
        console.log("PERF", phase, width, JSON.stringify(summary));
        console.log("CLS", phase, width, JSON.stringify(clsSummary));
        assert(summary.lcpMs[0] > 0 && summary.charts[0] >= 2);
        if (phase === "after") {
          assert(runs.every(run => run.disposed === run.charts), "Theme change leaked a chart");
          assert(clsSummary.p50 <= 0.1, width + " cls p50 exceeds 0.1: " + JSON.stringify(clsSummary));
          assert(clsSummary.p75 <= 0.1, width + " cls p75 exceeds 0.1: " + JSON.stringify(clsSummary));
          // Five runs make p95 the worst cold start. Gate noisy timings on
          // medians and structural violations on the worst observation.
          for (const [key, limit] of Object.entries({
            interactiveMs: 1500, longMs: 500, cls: 0.1, dropRate: 0.05, hoverDropRate: 0.05,
            hoverMs: 16.7, scrollMs: 16.7
          })) assert(summary[key][0] <= limit, width + " " + key + " median exceeds " + limit);
          for (const [key, limit] of Object.entries({
            charts: 3, hidden: 0, repeated: 0, eagerDetail: 0, burstLayouts: 2,
            pollRenders: 0, resizePaints: 1, navPaints: 1, resizeSyncs: 1
          })) assert(summary[key][1] <= limit, width + " " + key + " p95 exceeds " + limit);
        }
      }
    }
  } finally {
    await browser.close();
    for (const server of Object.values(servers)) server.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
