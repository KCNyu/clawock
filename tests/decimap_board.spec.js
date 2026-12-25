#!/usr/bin/env node
"use strict";

// The decision map, measured in the place it now lives.
//
// 2026-09-09: this was a standalone page at /decimap/ with its own header entry.
// It answers "which sources stood next to which action, and what happened
// after" — the question the dashboard's Reflect tab is for — so the board, the
// timeline and the drawer moved into a card there, and the page became a
// redirect. The contract did not change: it drives the same ids, now inside the
// dashboard, reached by deep-linking `#reflect`.

const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { chromium } = require("playwright");

const ROOT = path.resolve(__dirname, "..");
const SITE = path.resolve(ROOT, "site");
const PAYLOAD = path.resolve(ROOT, "assets/data/decision_map.json");
// Everything after the first paint reads the data branch. Left unrouted it puts
// a live call to raw.githubusercontent.com on CI's critical path for bytes that
// are already sitting in assets/data (same reasoning as dashboard_tab_runtime).
const LIVE_DATA_ORIGIN = "https://raw.githubusercontent.com/KCNyu/clawock/data-plane/";
const MIME = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
};

function serve() {
  return http.createServer((request, response) => {
    const urlPath = decodeURIComponent(new URL(request.url, "http://localhost").pathname);
    const relative = urlPath === "/" ? "index.html" : urlPath.replace(/^\/+/, "");
    const sourceRoot = relative.startsWith("assets/data/") ? ROOT : SITE;
    const filename = path.resolve(sourceRoot, relative);
    if (!filename.startsWith(sourceRoot + path.sep) || !fs.existsSync(filename)
        || fs.statSync(filename).isDirectory()) {
      response.writeHead(404).end("not found");
      return;
    }
    response.writeHead(200, {
      "content-type": MIME[path.extname(filename)] || "application/octet-stream",
      "cache-control": "no-store",
    });
    fs.createReadStream(filename).pipe(response);
  });
}

/** Serve every payload from the tree, with `decision_map.json` optionally patched. */
async function routeData(page, patchedMap) {
  const answer = async route => {
    const name = path.basename(new URL(route.request().url()).pathname);
    if (patchedMap && name === "decision_map.json") {
      return route.fulfill({
        status: 200,
        headers: { "content-type": "application/json; charset=utf-8" },
        body: patchedMap,
      });
    }
    const file = path.resolve(ROOT, "assets/data", name);
    if (!fs.existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    await route.fulfill({
      status: 200,
      headers: { "content-type": "application/json; charset=utf-8" },
      body: fs.readFileSync(file, "utf8"),
    });
  };
  await page.route(LIVE_DATA_ORIGIN + "**", answer);
  if (patchedMap) await page.route("**/assets/data/decision_map.json*", answer);
}

async function open(browser, base, width, patchedMap) {
  const context = await browser.newContext({
    viewport: { width, height: 1000 }, hasTouch: width < 600, isMobile: width < 600 });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  await routeData(page, patchedMap);
  // The card lives in Reflect; the hash is the dashboard's own deep link.
  await page.goto(base + "#reflect", { waitUntil: "networkidle" });
  await page.locator('[aria-controls="decision-map-card"]').click();
  await page.waitForSelector("#dm-board tbody tr", { timeout: 20000 });
  return { context, page, errors };
}

async function theBoardIsATreeOverThePublishedRollUps(browser, base, payload) {
  const { context, page, errors } = await open(browser, base, 1280);
  assert.deepEqual(errors, [], `page errors: ${errors.join(" | ")}`);

  const kinds = payload.source_kind_cards.length;
  assert.equal(await page.evaluate(() =>
    document.querySelectorAll("#dm-board tbody tr").length), kinds,
    "the board opens on one row per source kind");

  // The whole reason the roll-up is published: expanding must not change what
  // the parent row says, and the parent must not be the sum of its children.
  const before = await page.textContent("#dm-board tbody tr:first-child .dm-covtext");
  await page.click("#dm-board .dm-twist");
  const rowsAfter = await page.evaluate(() =>
    document.querySelectorAll("#dm-board tbody tr").length);
  const first = payload.source_kind_cards[0];
  assert.equal(rowsAfter, kinds + first.signals.length,
    "expanding a kind reveals exactly its signals");
  assert.equal(await page.textContent("#dm-board tbody tr:first-child .dm-covtext"),
    before, "the parent row's coverage changed when it was expanded");

  const childSum = payload.info_source_cards
    .filter(card => card.source_kind === first.signal)
    .reduce((total, card) => total + card.decisions_joined, 0);
  assert(first.decisions_joined < childSum,
    `${first.signal}: the roll-up (${first.decisions_joined}) is not smaller than `
    + `the sum of its signals (${childSum}) — this fixture cannot prove the `
    + "browser is not summing");
  assert((await page.textContent("#dm-board tbody tr:first-child .dm-covtext"))
    .includes(String(first.decisions_joined)),
    "the parent row prints the published roll-up");
  await context.close();
}

async function noCellUsesColourAsItsOnlyChannel(browser, base) {
  const { context, page } = await open(browser, base, 1280);
  const cells = await page.evaluate(() =>
    [...document.querySelectorAll("#dm-board .dm-cell")].map(cell => ({
      n: cell.querySelector(".dm-n").textContent.trim(),
      median: cell.querySelector(".dm-m").textContent.trim(),
      tinted: getComputedStyle(cell).backgroundColor,
      label: cell.getAttribute("aria-label") || "",
    })));
  assert(cells.length >= 10, `only ${cells.length} cells on the board`);
  for (const cell of cells) {
    assert(/^\d+$/.test(cell.n), `cell count is not a number: ${cell.n}`);
    assert(/^[+−]/.test(cell.median) || cell.median === "—",
      `a tinted cell must print its sign, got "${cell.median}"`);
    assert(cell.label.includes("胜率"),
      "every cell carries its own numbers in an accessible label");
  }
  // And a tint actually happens, or the assertion above is vacuous.
  assert(cells.some(cell => cell.tinted !== cells[0].tinted)
    || cells.some(cell => cell.median.startsWith("+"))
      && cells.some(cell => cell.median.startsWith("−")),
    "no cell on the board is tinted at all");
  await context.close();
}

function interactivePayload(payload) {
  // The publisher can retain aggregate cards while dropping all decision rows.
  // Supply source rows and dates so the browser still measures the interactive
  // contract. The rest of this suite reads the actual published aggregate.
  const { signal: kind, by_action: buckets } = payload.source_kind_cards[0];
  const action = Object.keys(buckets).find(name => buckets[name].count > 0);
  const signal = payload.signal_order.findIndex(name => name.startsWith(kind + "."));
  assert(action && signal >= 0, "a source/action bucket is required for the fixture");

  const indices = Array.from({ length: 25 }, (_, index) => index);
  const tickers = indices.map(index => index % 2 ? "TEST-A" : "TEST-B");
  const snapshot = Array(payload.signal_order.length).fill(null);
  snapshot[signal] = 1.25;
  const fixture = {
    ...payload,
    degradation: { ...payload.degradation, level: "full" },
    codes: {},
    decisions: {
      decision_id: indices.map(index => `test-${index}`),
      action: indices.map(() => action),
      plan_date: indices.map(index => index ? `2026-01-${String(index).padStart(2, "0")}` : ""),
      ticker: tickers,
      confidence: indices.map(() => 0.8),
      snapshot_age_sessions: indices.map(() => 0),
      t1: indices.map(() => null),
      t5: indices.map(() => null),
      t20: indices.map(() => null),
    },
    decision_snapshots: indices.map(() => snapshot),
    ticker_timelines: Object.fromEntries([...new Set(tickers)].map(ticker =>
      [ticker, indices.filter(index => tickers[index] === ticker)])),
  };
  return { fixture, kind, action, signal: payload.signal_order[signal] };
}

async function aCellOpensTheDecisionsItCounts(browser, base, { fixture, kind, action, signal }) {
  const { context, page } = await open(browser, base, 1280, JSON.stringify(fixture));
  await page.click(`#dm-board .dm-cell[data-row=${JSON.stringify(kind)}]`
    + `[data-action=${JSON.stringify(action)}]`);
  await page.waitForSelector(".cw-drawer.is-open");
  const heading = await page.textContent(".cw-drawer h3");
  assert(heading.includes("·"), `drawer heading is not "source · action": ${heading}`);
  const hits = await page.evaluate(() =>
    document.querySelectorAll(".dm-hits button").length);
  assert(hits > 0, "the bucket drawer listed no decisions");
  await page.click(".dm-hits button");
  await page.waitForTimeout(120);
  const detail = await page.textContent(".cw-drawer");
  assert(detail.includes("决策时的信号") && detail.includes(signal),
    "a decision in the bucket does not open its own snapshot");
  await context.close();
}

async function theDrawerTrapsFocusAndGivesItBack(browser, base, { fixture, kind, action }) {
  /* The drawer is modal for the mouse — scrim, Escape — and until #1350 it was
     not modal for the keyboard: Tab walked straight out of it into the board
     behind the scrim, and closing dropped focus on <body>, so a reader lost
     their place in a 741-row table.

     Behavioural on purpose. `inert` is the mechanism, but asserting the
     attribute would pass on a page where the drawer never opens; what has to
     hold is that the tabbing reader cannot leave and gets their cell back. */
  const { context, page } = await open(browser, base, 1280, JSON.stringify(fixture));
  const selector = `#dm-board .dm-cell[data-row=${JSON.stringify(kind)}]`
    + `[data-action=${JSON.stringify(action)}]`;
  const opener = await page.locator(selector).textContent();
  await page.locator(selector).focus();
  await page.keyboard.press("Enter");
  await page.waitForSelector(".cw-drawer.is-open");

  // 抽屉与遮罩挂在 <body> 下（面板是 content-visibility: auto ⇒ paint
  // containment，position:fixed 的后代会被锁进面板的盒子）。所以「背景」是
  // body 的其余子节点：顶栏、tab 条、整个 pager、页脚，一个都不许留下。
  const outside = await page.evaluate(() =>
    [...document.body.children]
      .filter(el => el.id !== "cw-drawer" && el.id !== "cw-scrim"
        && el.tagName !== "SCRIPT" && !el.inert)
      .map(el => el.id || el.tagName));
  assert.deepEqual(outside, [],
    `these siblings stayed reachable behind the open drawer: ${outside.join(", ")}`);

  // 12 tabs only proves the trap holds while the drawer is long enough to
  // absorb them — that is exactly how this contract went green on a page whose
  // header links were never inerted (a smaller payload, no code change, later
  // made Tab reach them). Enumerate instead: nothing focusable anywhere on the
  // page may be reachable while the drawer is open.
  const reachable = await page.evaluate(() => {
    const drawer = document.getElementById("cw-drawer");
    const FOCUSABLE = "a[href], button, input, select, textarea, [tabindex]";
    return [...document.querySelectorAll(FOCUSABLE)]
      .filter(el => !drawer.contains(el) && !el.closest("[inert]") && !el.inert
        && el.offsetParent !== null)
      .map(el => el.id || `${el.tagName}.${el.className}`);
  });
  assert.deepEqual(reachable, [],
    `these controls stayed in the tab order behind the open drawer: ${reachable.join(", ")}`);

  // An emptied background is not a loop. A fixed 12 tabs landed on <body> —
  // out of the document, into the browser's chrome — on the day the first
  // bucket listed eleven decisions (eleven rows + 「×」 = twelve stops), and on
  // no other day. So the walk is sized by the drawer that is actually open:
  // two full laps forward and one back, focus inside after every single press.
  const stops = await page.evaluate(() =>
    [...document.querySelectorAll("#cw-drawer button, #cw-drawer a[href]")]
      .filter(el => el.offsetParent !== null).length);
  assert(stops > 1, `the open drawer has ${stops} tab stop(s); nothing to walk`);
  const focusLeft = async (key, presses) => {
    for (let i = 1; i <= presses; i++) {
      await page.keyboard.press(key);
      const inside = await page.evaluate(() =>
        document.getElementById("cw-drawer").contains(document.activeElement));
      if (!inside) return i;
    }
    return 0;
  };
  let left = await focusLeft("Tab", stops * 2 + 1);
  assert.equal(left, 0,
    `Tab #${left} of ${stops * 2 + 1} walked focus out of the open drawer (${stops} stops)`);
  left = await focusLeft("Shift+Tab", stops + 1);
  assert.equal(left, 0,
    `Shift+Tab #${left} of ${stops + 1} walked focus out of the open drawer (${stops} stops)`);

  await page.keyboard.press("Escape");
  await page.waitForTimeout(80);
  const back = await page.evaluate(() => ({
    id: document.activeElement && document.activeElement.id,
    tag: document.activeElement && document.activeElement.tagName,
    text: document.activeElement && document.activeElement.textContent.trim(),
    inertLeft: [...document.getElementById("decimap").children].filter(el => el.inert).length,
  }));
  assert.equal(back.inertLeft, 0, "closing the drawer left the page inert");
  assert.notEqual(back.tag, "BODY",
    "closing the drawer dropped focus on <body> instead of the cell that opened it");
  assert.equal(back.text, opener.trim(),
    `focus came back to ${back.tag}#${back.id}, not the cell that opened the drawer`);
  // Closed is the other half of the contract: aria-hidden alone left the
  // off-screen 「×」 in the Tab order with nothing announced (#2220).
  const closedTabStop = await page.evaluate(() =>
    !document.getElementById("cw-drawer-close").closest("[inert]"));
  assert(!closedTabStop, "the closed drawer's close button is still a Tab stop");
  await context.close();
}


// 手机上这块板一次只画一类动作。
//
// 2026-09-09 实测（真 payload，8 类动作）：宽档的板是 649px，塞进 390px 手机上
// 的一张 324px 的卡里 —— 看得见三列半，右边还有五列没有任何提示，而其中两类
// 动作（否决 / 只做 T 之一）在这段窗口里一条决策都没有。横向滚动不是交互：
// 读者心里的单位是「哪类动作旁边站着谁」，所以窄档给他一个动作切换条，板
// 必须**装得下**。宽档八列本来就都在屏幕上，一字不动。
async function theBoardFitsAPhoneOneActionAtATime(browser, base, payload) {
  const declared = payload.actions || [];
  const totals = {};
  declared.forEach(action => { totals[action] = 0; });
  (payload.source_kind_cards || []).forEach(card => {
    Object.keys(card.by_action || {}).forEach(action => {
      totals[action] = (totals[action] || 0) + (card.by_action[action].count || 0);
    });
  });
  const busiest = declared.slice().sort((a, b) => totals[b] - totals[a])[0];
  const quiet = declared.filter(action => !totals[action]);

  for (const width of [320, 390]) {
    const { context, page, errors } = await open(browser, base, width);
    const shape = await page.evaluate(() => {
      const wrap = document.querySelector(".dm-board-wrap");
      const bar = document.getElementById("dm-actions");
      return {
        page: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        board: wrap.scrollWidth - wrap.clientWidth,
        sticky: getComputedStyle(document.querySelector("#dm-board .dm-src")).position,
        barShown: !bar.hidden && bar.getBoundingClientRect().height > 0,
        chips: [...bar.querySelectorAll("button")].map(button => button.dataset.action),
        pressed: [...bar.querySelectorAll('button[aria-pressed="true"]')]
          .map(button => button.dataset.action),
        columns: [...document.querySelectorAll("#dm-board thead th")]
          .map(th => th.getAttribute("title")).filter(Boolean),
        note: (document.getElementById("dm-actionnote") || {}).textContent || "",
      };
    });
    assert.deepEqual(errors, [], `${width}px: page errors: ${errors.join(" | ")}`);
    assert(shape.page <= 1, `${width}px: the document scrolls sideways by ${shape.page}px`);
    assert.equal(shape.board, 0,
      `${width}px: the board still needs ${shape.board}px of sideways scroll — `
      + "a phone cannot read a column it has no idea is there");
    assert.equal(shape.sticky, "sticky",
      `${width}px: the source column must stay put`);
    assert(shape.barShown, `${width}px: the action switcher is not on screen`);
    assert(shape.chips.length >= 2,
      `${width}px: ${shape.chips.length} action chip(s) — nothing to switch between`);
    assert.deepEqual(shape.pressed, [busiest],
      `${width}px: the board opens on ${shape.pressed} instead of the busiest action `
      + `(${busiest}, ${totals[busiest]} decisions)`);
    assert.deepEqual(shape.columns, [busiest],
      `${width}px: the board drew ${shape.columns.length} action columns, not one`);
    // 0 条的动作不列成 chip —— 但要说出来是哪几类：一个安静消失的列读起来跟
    // 「这类动作没发生过」不分。
    for (const action of quiet) {
      assert(!shape.chips.includes(action),
        `${width}px: ${action} has no decisions in this window and is still a chip`);
      assert(shape.note.length > 0,
        `${width}px: ${action} was dropped from the switcher without a word`);
    }
    assert.deepEqual(shape.chips.filter(action => !totals[action]), [],
      `${width}px: a chip offers an action with no decisions behind it`);

    // 换一类动作，格子里的数必须跟着换 —— 否则这个开关是个装饰。
    const before = await page.textContent("#dm-board .dm-cell");
    const other = shape.chips.find(action => action !== busiest);
    await page.click(`#dm-actions button[data-action="${other}"]`);
    await page.waitForTimeout(150);
    const after = await page.evaluate(() => ({
      columns: [...document.querySelectorAll("#dm-board thead th")]
        .map(th => th.getAttribute("title")).filter(Boolean),
      cell: document.querySelector("#dm-board .dm-cell").textContent,
      board: (() => {
        const wrap = document.querySelector(".dm-board-wrap");
        return wrap.scrollWidth - wrap.clientWidth;
      })(),
    }));
    assert.deepEqual(after.columns, [other],
      `${width}px: tapping ${other} did not swap the column`);
    assert.notEqual(after.cell, before,
      `${width}px: the board prints the same numbers for ${busiest} and ${other}`);

    // 展开信号行会把 IC 那一列带回来（族的 IC 没有定义，整列是「·」）。
    // 那是这块板最宽的状态，也必须装得下。
    await page.click("#dm-expand");
    await page.waitForTimeout(200);
    const expanded = await page.evaluate(() => {
      const wrap = document.querySelector(".dm-board-wrap");
      return {
        board: wrap.scrollWidth - wrap.clientWidth,
        rows: document.querySelectorAll("#dm-board tbody tr").length,
        ic: document.querySelectorAll("#dm-board .dm-ic").length,
      };
    });
    assert(expanded.rows > 6, `${width}px: expanding revealed no signal rows`);
    assert(expanded.ic > 0,
      `${width}px: the IC column never comes back for the rows that have an IC`);
    assert.equal(expanded.board, 0,
      `${width}px: expanded, the board needs ${expanded.board}px of sideways scroll`);
    await context.close();
  }

  // ≥641px：八列全在，切换条不存在。
  const { context, page } = await open(browser, base, 1280);
  const wide = await page.evaluate(() => ({
    columns: [...document.querySelectorAll("#dm-board thead th")]
      .map(th => th.getAttribute("title")).filter(Boolean),
    bar: (() => {
      const bar = document.getElementById("dm-actions");
      return !bar.hidden && bar.getBoundingClientRect().height > 0;
    })(),
    page: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    sticky: getComputedStyle(document.querySelector("#dm-board .dm-src")).position,
  }));
  assert.deepEqual(wide.columns, declared,
    "the wide board must still carry every action the payload declares");
  assert(!wide.bar, "the action switcher is a narrow-only shape; it is showing at 1280px");
  assert(wide.page <= 1, `1280px: the document scrolls sideways by ${wide.page}px`);
  assert.equal(wide.sticky, "sticky", "1280px: the source column must stay put");
  await context.close();
}

async function theKpiStripPrintsWhatThePayloadHolds(browser, base, payload) {
  const { context, page } = await open(browser, base, 1280);
  const text = (await page.textContent("#dm-kpi")).replace(/\s+/g, "");
  for (const value of [payload.kpi.decisions, payload.kpi.sessions,
                       payload.kpi.tickers, payload.kpi.signals_referenced]) {
    assert(text.includes(String(value)),
      `the KPI strip does not print ${value}; it must echo the payload, not count`);
  }
  assert(text.includes(payload.kpi.panel_as_of),
    "the panel's own as_of is not named beside the map's");
  if (payload.degradation.level !== "full") {
    assert(text.includes(payload.degradation.level),
      "a degraded payload must say so in the strip");
  }
  await context.close();
}

// The refutation sentence is served a payload that carries the block, rather
// than whichever payload the publisher last committed. The block appears on
// master the first time the publisher runs after this merges, and a browser
// assertion that only fires once the artifact catches up is an assertion that
// has never run.
async function theCaveatReportsWhatSurvivedItsPlacebo(browser, base, payload) {
  const patched = JSON.parse(JSON.stringify(payload));
  patched.signal_panel = patched.signal_panel || {};
  patched.signal_panel.refutation = {
    t1: { signals: 33, collecting: 3, fails_placebo: 30, one_name_flips_it: 0,
          survives_refutation: 0,
          interval_clears_zero_but_placebo_does_not: ["factor.rank.relative_strength"] },
    t5: { signals: 33, collecting: 3, fails_placebo: 22, one_name_flips_it: 0,
          survives_refutation: 8, interval_clears_zero_but_placebo_does_not: [] },
    t20: { signals: 33, collecting: 27, fails_placebo: 2, one_name_flips_it: 0,
           survives_refutation: 4, interval_clears_zero_but_placebo_does_not: [] },
  };
  {
    const { context, page } = await open(browser, base, 1280, JSON.stringify(patched));
    const t5 = (await page.textContent("#dm-caveat")).replace(/\s+/g, "");
    assert(t5.includes("8/33"),
      `the caveat does not report the t5 survivor count: ${t5}`);
    assert(!t5.includes("factor.rank.relative_strength"),
      "nothing is contested at t5 in this fixture; naming a signal there is wrong");

    await page.click('#dm-horizon button[data-h="t1"]');
    await page.waitForTimeout(120);
    const t1 = (await page.textContent("#dm-caveat")).replace(/\s+/g, "");
    assert(t1.includes("0/33"),
      `switching horizon did not move the survivor count: ${t1}`);
    assert(t1.includes("factor.rank.relative_strength"),
      "a signal whose interval and whose own placebo disagree must be named");
    await context.close();
  }
}


// 给时间线传入原始日期，让浏览器计算坐标。
//
// 2026-09-09 实测：`codes.plan_date[0]` 是空串，第 0 条决策正好用它 ⇒ 轴的
// 起点是 `Date.parse('')` = NaN ⇒ 每个点的 left 都是 "NaN%" ⇒ 浏览器丢掉这条
// 声明 ⇒ 18 行里 800 多个标记全叠在 x=0。线上那张独立页也一直是这么坏着的：
// 唯一碰过时间线的断言用的是自己造的 dots（left 写死 12/34/61/88%），所以它
// 永远绿。这条闸测量浏览器从日期算出的位置。
async function theTimelineSpreadsRealDatesAcrossItsAxis(browser, base, { fixture }) {
  const { context, page } = await open(browser, base, 1280, JSON.stringify(fixture));
  const timeline = await page.evaluate(async () => {
    document.querySelector("#dm-timeline-note > summary").click();
    await new Promise(resolve => setTimeout(resolve, 60));
    const dots = [...document.querySelectorAll("#dm-timeline .dm-dot")];
    const lefts = dots.map(dot => dot.style.left);
    return {
      rows: document.querySelectorAll("#dm-timeline .dm-row").length,
      dots: dots.length,
      unplaced: lefts.filter(left => !/^-?\d+(\.\d+)?%$/.test(left)).length,
      distinct: new Set(lefts).size,
      max: Math.max(...lefts.map(parseFloat).filter(n => !isNaN(n))),
      unnamed: [...document.querySelectorAll("#dm-timeline .dm-row b")]
        .filter(name => !name.textContent.trim()).length,
      undated: (document.getElementById("dm-undated") || {}).textContent || "",
    };
  });
  assert(timeline.rows > 1 && timeline.dots > 20,
    `the timeline drew ${timeline.dots} markers over ${timeline.rows} rows`);
  assert.equal(timeline.unplaced, 0,
    `${timeline.unplaced} markers carry no usable left — they all stack on the axis origin`);
  assert(timeline.distinct > 10,
    `every marker landed on ${timeline.distinct} distinct position(s): the axis collapsed`);
  assert(timeline.max > 90,
    `the rightmost marker sits at ${timeline.max}% — the axis is not spanning its own range`);
  assert.equal(timeline.unnamed, 0, "a timeline row has no ticker name");
  // 放不上轴的那些不许无声消失。
  const undated = fixture.decisions.plan_date.filter(date => !date).length;
  if (undated) {
    assert(timeline.undated.includes(String(undated)),
      `${undated} decisions have no plan date and the card never says so: `
      + `"${timeline.undated}"`);
  }
  await context.close();
}

// #1556: the horizon switch sits in the card head, outside `.dm-controls`, so
// nothing gave its buttons a text colour — Chromium's default black on the dark
// card-2 surface (≈1.3:1) — and the pressed state hard-coded #fff on
// --accent (#36A3FF, 2.68:1). Measured as rendered, per theme, text over the
// button's own background; the narrow action bar's chips share the rule.
async function theSwitchersReadInBothThemes(browser, base) {
  for (const colorScheme of ["dark", "light"]) {
    const context = await browser.newContext({
      viewport: { width: 390, height: 1000 }, hasTouch: true, isMobile: true, colorScheme });
    const page = await context.newPage();
    await routeData(page);
    await page.goto(base + "#reflect", { waitUntil: "networkidle" });
    await page.locator('[aria-controls="decision-map-card"]').click();
    await page.waitForSelector("#dm-board tbody tr", { timeout: 20000 });
    const readings = await page.evaluate(() => {
      const parseColor = value => {
        const srgb = value.match(/^color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+))?\)$/);
        if (srgb) {
          return [
            Number(srgb[1]) * 255,
            Number(srgb[2]) * 255,
            Number(srgb[3]) * 255,
            srgb[4] === undefined ? 1 : Number(srgb[4]),
          ];
        }
        const rgba = value.match(/^rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)$/);
        if (rgba) {
          return [
            Number(rgba[1]),
            Number(rgba[2]),
            Number(rgba[3]),
            rgba[4] === undefined ? 1 : Number(rgba[4]),
          ];
        }
        return [0, 0, 0, 0];
      };
      const blend = (fg, bg) => {
        const a = fg[3];
        return [
          a * fg[0] + (1 - a) * bg[0],
          a * fg[1] + (1 - a) * bg[1],
          a * fg[2] + (1 - a) * bg[2],
          a + bg[3] * (1 - a),
        ];
      };
      const effectiveBg = el => {
        const layers = [];
        for (let cur = el; cur; cur = cur.parentElement) {
          const c = parseColor(getComputedStyle(cur).backgroundColor);
          if (c[3] > 0) layers.push(c);
          if (c[3] >= 1) break;
        }
        let acc = [255, 255, 255, 1];
        for (let i = layers.length - 1; i >= 0; i--) acc = blend(layers[i], acc);
        return acc;
      };
      const lum = ([r, g, b]) => {
        const c = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
        return 0.2126 * c(r) + 0.7152 * c(g) + 0.0722 * c(b);
      };
      const ratio = (a, b) => {
        const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
        return (hi + 0.05) / (lo + 0.05);
      };
      const read = (label, button, text = button) => {
        const bgRaw = getComputedStyle(button).backgroundColor;
        const bg = effectiveBg(button);
        const fg = blend(parseColor(getComputedStyle(text).color), bg);
        return { label, fg: getComputedStyle(text).color, bg: bgRaw, ratio: Math.round(ratio(fg, bg) * 100) / 100 };
      };
      const out = [];
      const horizon = [...document.querySelectorAll("#dm-horizon button")];
      const pressed = horizon.find(b => b.getAttribute("aria-pressed") === "true");
      const idle = horizon.find(b => b.getAttribute("aria-pressed") !== "true");
      if (pressed) out.push(read("horizon pressed", pressed));
      if (idle) out.push(read("horizon idle", idle));
      const chip = document.querySelector('#dm-actions button[aria-pressed="true"]');
      if (chip) {
        out.push(read("action chip pressed", chip));
        const count = chip.querySelector("em");
        if (count) out.push(read("action chip count", chip, count));
      }
      return out;
    });
    assert(readings.length >= 3, `${colorScheme}: the switchers were not found: ${JSON.stringify(readings)}`);
    const unreadable = readings.filter(r => r.ratio < 4.5)
      .map(r => `${r.label} text ${r.fg} on ${r.bg} is ${r.ratio}:1`);
    assert.deepEqual(unreadable, [], `${colorScheme}: below WCAG AA 4.5:1 — ${unreadable.join("; ")}`);
    await context.close();
  }
}

async function main() {
  if (!fs.existsSync(PAYLOAD)) {
    console.log("decimap board contract: skipped, no assets/data/decision_map.json");
    return;
  }
  const payload = JSON.parse(fs.readFileSync(PAYLOAD, "utf8"));
  const server = serve();
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const base = `http://127.0.0.1:${server.address().port}/`;
  const executablePath = process.env.CHROME_EXE || undefined;
  const browser = await chromium.launch(executablePath ? {
    executablePath, args: ["--no-sandbox"],
  } : {});
  try {
    await theBoardIsATreeOverThePublishedRollUps(browser, base, payload);
    await noCellUsesColourAsItsOnlyChannel(browser, base);
    const interactive = interactivePayload(payload);
    await aCellOpensTheDecisionsItCounts(browser, base, interactive);
    await theDrawerTrapsFocusAndGivesItBack(browser, base, interactive);
    await theBoardFitsAPhoneOneActionAtATime(browser, base, payload);
    await theTimelineSpreadsRealDatesAcrossItsAxis(browser, base, interactive);
    await theKpiStripPrintsWhatThePayloadHolds(browser, base, payload);
    await theCaveatReportsWhatSurvivedItsPlacebo(browser, base, payload);
    await theSwitchersReadInBothThemes(browser, base);
    console.log("decimap board contract: ok");
  } finally {
    await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
