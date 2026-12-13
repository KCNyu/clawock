"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {execFileSync} = require("node:child_process");

// Layout contract for the 2026-12-13 dashboard redesign (spec v2). It replaces
// the old guide test, which measured the single-column Overview alignment this
// redesign removes: every check below is one of the spec's acceptance items.
//
// The comparison always renders the branch's parent commit as "before", so the
// PR's own diff is the only thing being judged. CI checks out with depth 2.

// Fields are rendered data cells, not typography, punctuation or chart labels.
// The same selectors and published generation are used on both revisions.
function measure() {
  const shown = el => {
    if (el.closest('[hidden], [inert], .book-detail[data-open="0"]')) return false;
    for (let p = el; p; p = p.parentElement) {
      const s = getComputedStyle(p);
      if (s.display === "none" || s.visibility === "hidden") return false;
      if (p.matches('details:not([open])') && !p.querySelector('summary')?.contains(el)) return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const fields = [...document.querySelectorAll(
    '.panel td, .panel .bd-kv, .panel .kpi-cell, .panel .risk-cell, .panel .lg-row,' +
    '.panel .dh-job-row, .panel .hero-rail-cell, .panel .ext-stat, .panel .dh-cell')]
    .filter(shown);
  const leafText = [...document.querySelectorAll('.panel *')].filter(el =>
    !el.children.length && el.textContent.trim() && shown(el));
  const box = selector => {
    const el = document.querySelector(selector);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return {x:r.x, y:r.y + scrollY, width:r.width, height:r.height};
  };
  // Data-shaped presentation forms. A screen counts shapes, not cards, so a
  // number block and a dense table in the same card still count twice.
  const shapes = {
    numbers: '.hero-deck-pnl, .ht-total, .kpi-grid, .risk-grid, .calib-badge, #portfolio-legs,' +
      ' .ext-stat, .dr-kpi, .dh-cell-value, .expo-stats',
    table: 'table, .lg-rows, #portfolio-history, .bd-grid',
    series: '.chart-box, .wc-chart-box, .hero-spark, .spark-cell, .shadow-chart-box, .gt-trend',
    comparison: '.bucket-row, .trig-row, .ext-row, .value-comparison, .expo-row, .rc-meter, .trig-bar',
    matrix: '.book-heat, #quant-table, .dm-board',
    timeline: '.plan-timeline, .trace-line, .catalysts-list, .dm-timeline',
    status: '.risk-alerts, .dh-board, .macro-row, .campaign-state, .matrix-status,' +
      ' .risk-banner, .regime-badge, .today-highlights',
    segmented: '.mkt-seg, .dm-seg',
  };
  const formBoxes = Object.entries(shapes).flatMap(([shape, selector]) =>
    [...document.querySelectorAll(selector)].filter(shown).map(el => {
      const r = el.getBoundingClientRect();
      return {shape, panel: el.closest(".panel")?.id, top:r.top + scrollY, bottom:r.bottom + scrollY};
    }));
  const panels = [...document.querySelectorAll(".panel.active")].map(panel => {
    const r = panel.getBoundingClientRect();
    return {id:panel.id, top:r.top + scrollY, bottom:r.bottom + scrollY, width:r.width};
  });
  // "One screen" is the first viewport of a section, measured from its heading.
  const firstScreenShapes = Object.fromEntries(panels.map(panel => {
    const end = panel.top + innerHeight;
    return [panel.id, [...new Set(formBoxes.filter(f => f.panel === panel.id &&
      f.top < end && f.bottom > panel.top).map(f => f.shape))]];
  }));
  // The same published numbers and formatting, before and after.
  const samples = Object.fromEntries(["hero-pnl", "fx-rate-usd", "book-count", "risk-beta-us",
    "risk-beta-hk", "risk-vol", "risk-sharpe", "risk-margin", "plan-total", "brier-val"]
    .map(id => [id, document.getElementById(id)?.textContent.trim() ?? null]));
  const rails = [...document.querySelectorAll(".section-layout")].map(el => {
    const child = selector => {
      const node = el.querySelector(":scope > " + selector);
      if (!node) return null;
      const r = node.getBoundingClientRect();
      return {x:r.x, width:r.width, height:r.height, top:r.top + scrollY};
    };
    return {
      main: child(".section-main"), side: child(".section-side"),
      cards: ["main", "side"].flatMap(key => {
        const node = el.querySelector(":scope > .section-" + key);
        if (!node) return [];
        return [...node.children].filter(card => shown(card) &&
          (card.classList.contains("card") || card.classList.contains("overview-strip"))).map(card => {
          const r = card.getBoundingClientRect();
          return {rail:key, id:card.id || card.className, width:r.width, height:r.height};
        });
      }),
    };
  });
  return {
    height:document.documentElement.scrollHeight,
    overflow:document.documentElement.scrollWidth - innerWidth,
    fields:fields.length,
    leafText:leafText.length,
    firstFields:leafText.filter(el => el.getBoundingClientRect().bottom <= innerHeight + 0.5).length,
    first:Object.fromEntries(["#chart-equity","#portfolio-legs","#movers-scroll","#book-table thead"]
      .map(selector => [selector, box(selector)])),
    samples,
    rails,
    panels,
    firstScreenShapes,
    nav:{position:getComputedStyle(document.querySelector(".topbar")).position},
  };
}

function chineseProse(html) {
  // Walk the document rather than run an HTML-stripping regex: this is a test
  // helper, and an incomplete sanitizer is also a CodeQL finding. Tags (and
  // whole comments) are skipped; the text between them is what a reader sees.
  const chunks = [];
  let cursor = 0;
  while (cursor < html.length) {
    const open = html.indexOf("<", cursor);
    if (open < 0) {
      chunks.push(html.slice(cursor));
      break;
    }
    chunks.push(html.slice(cursor, open));
    if (html.startsWith("<!--", open)) {
      const close = html.indexOf("-->", open + 4);
      cursor = close < 0 ? html.length : close + 3;
    } else {
      const close = html.indexOf(">", open);
      cursor = close < 0 ? html.length : close + 1;
    }
  }
  return chunks.map(text => text.replace(/\s+/g, " ").trim())
    .filter(text => /[\u4e00-\u9fff]/.test(text));
}

// The only new visible label the redesign is allowed to add: the column
// switch combines three existing column names and explains nothing.
const ALLOWED_NEW_PROSE = ["名称 · 股数 · 成本"];

module.exports = async function redesignContract(browser, base, helpers) {
  const {ROOT, stubLiveOrigin, waitForData, waitForTab} = helpers;
  const dir = process.env.GUIDE_ARTIFACTS;
  if (dir) fs.mkdirSync(dir, {recursive:true});
  const baseline = process.env.DASHBOARD_BASELINE || "HEAD^1";
  const readBase = file => execFileSync("git", ["show", baseline + ":" + file], {cwd:ROOT}).toString();
  const currentHtml = fs.readFileSync(path.join(ROOT, "site/index.html"), "utf8");
  const oldHtml = readBase("site/index.html");

  // Existing ids and content contracts survive the layout change.
  const ids = html => [...html.matchAll(/\bid="([^"]+)"/g)].map(match => match[1]);
  const currentIds = ids(currentHtml);
  assert.equal(new Set(currentIds).size, currentIds.length, "ids stay unique");
  for (const id of ids(oldHtml)) assert(currentIds.includes(id), `removed field target ${id}`);

  const oldProse = new Set(chineseProse(oldHtml));
  const newProse = [...new Set(chineseProse(currentHtml).filter(text => !oldProse.has(text)))];
  assert.deepEqual(newProse.filter(text => !ALLOWED_NEW_PROSE.includes(text)), [],
    "no new explanatory Chinese prose");
  assert.deepEqual(newProse.filter(text => ALLOWED_NEW_PROSE.includes(text)), ALLOWED_NEW_PROSE,
    "the column switch keeps its existing labels");

  const results = {};
  for (const width of [1280, 1440, 1600, 390, 768, 1180]) {
    results[width] = {};
    for (const phase of ["before", "after"]) {
      const page = await browser.newPage({viewport:{width, height:900}, reducedMotion:"reduce"});
      await stubLiveOrigin(page);
      const html = phase === "before" ? oldHtml : currentHtml;
      await page.route(base, route => route.fulfill({
        contentType:"text/html", body:html.replace(/^---\nlayout: null\n---\n/, ""),
      }));
      if (phase === "before") {
        for (const suffix of ["css/dashboard.css", ...["core","hero","render","charts","ui"]
          .map(name => "js/dashboard." + name + ".js")]) {
          const body = readBase("site/assets/" + suffix);
          await page.route("**/assets/" + suffix, route => route.fulfill({
            body, contentType:suffix.endsWith(".css") ? "text/css" : "text/javascript",
          }));
        }
      }
      await page.goto(base, {waitUntil:"networkidle"});
      await waitForData(page);
      await waitForTab(page, "drill");
      await page.evaluate(async () => {
        await document.fonts.ready;
        for (const panel of document.querySelectorAll(".panel")) {
          panel.scrollIntoView();
          await new Promise(resolve => setTimeout(resolve, 60));
        }
        scrollTo(0, 0);
      });
      await page.waitForTimeout(150);
      const metrics = await page.evaluate(measure);
      results[width][phase] = metrics;
      if (dir) {
        const stem = path.join(dir, `redesign-${phase}-${width}`);
        fs.writeFileSync(stem + ".json", JSON.stringify(metrics, null, 2));
        await page.screenshot({path:stem + ".png", animations:"disabled"});
        await page.screenshot({path:stem + "-full.png", fullPage:true, animations:"disabled"});
      }
      if (phase === "after") {
        // (3) Six widths: no horizontal overflow, no half-width card and no
        // empty or lopsided rail. Two-column geometry only applies above the
        // phone breakpoint.
        assert(metrics.overflow <= 1, `${width}: document overflow ${metrics.overflow}`);
        if (width > 760) {
          assert.equal(metrics.rails.length, 6, `${width}: every section owns a two-rail spine`);
          for (const rail of metrics.rails) {
            assert(rail.main && rail.side, `${width}: missing rail`);
            assert(rail.main.height > 0 && rail.side.height > 0, `${width}: empty rail`);
            const ratio = Math.min(rail.main.height, rail.side.height) /
              Math.max(rail.main.height, rail.side.height);
            assert(ratio >= 0.5, `${width}: lopsided rails (${ratio.toFixed(2)})`);
            for (const card of rail.cards) {
              assert(card.width > 0, `${width}: empty card ${card.id}`);
              const railWidth = rail[card.rail].width;
              assert(Math.abs(card.width - railWidth) <= 1,
                `${width}: half-width card ${card.id} (${card.width} in ${railWidth})`);
            }
          }
        }
        if (width >= 1280) {
          for (const rail of metrics.rails) {
            const ratio = rail.main.width / (rail.main.width + rail.side.width);
            assert(ratio > 0.6 && ratio < 0.68, `${width}: main/side ratio ${ratio}`);
          }
          assert.notEqual(metrics.nav.position, "static", `${width}: section nav is not sticky`);
          // (4) A section's opening screen presents at least three data shapes.
          for (const [panel, shapes] of Object.entries(metrics.firstScreenShapes)) {
            assert(shapes.length >= 3,
              `${width}: ${panel} opens with ${shapes.length} shapes (${shapes.join(", ")})`);
          }
        }
        // (2) Height and visible-field budget, against the rendered parent.
        assert(metrics.fields >= results[width].before.fields,
          `${width}: fields ${metrics.fields} < ${results[width].before.fields}`);
        assert.deepEqual(metrics.samples, results[width].before.samples,
          `${width}: published numbers or their formatting changed`);
        if (width === 1440) {
          assert(metrics.height <= 13000, `height ${metrics.height} > 13000`);
          assert(metrics.firstFields > results[width].before.firstFields * 1.25,
            `first screen density ${metrics.firstFields} vs ${results[width].before.firstFields}`);
          // (1) The four opening surfaces are all above the fold.
          for (const [selector, r] of Object.entries(metrics.first)) {
            assert(r, `missing ${selector}`);
            assert(r.y + r.height <= 900,
              `${selector} bottom ${Math.round(r.y + r.height)} below the first screen`);
          }
        }
        await page.close();
        continue;
      }
      await page.close();
    }
  }

  // (5) The six legacy hashes land on their sections and the sticky nav follows
  // the scroll position (not only the click that started it).
  const page = await browser.newPage({viewport:{width:1440, height:900}, reducedMotion:"reduce"});
  await stubLiveOrigin(page);
  await page.goto(base, {waitUntil:"networkidle"});
  await waitForData(page);
  for (const tab of ["hero","drill","risk","market","plan","reflect"]) {
    await page.evaluate(next => { location.hash = next; }, tab);
    await page.waitForTimeout(150);
    assert.equal(await page.locator(".tab-btn.active").getAttribute("data-tab"), tab,
      `#${tab} did not activate its section`);
    if (tab !== "hero") {
      const top = await page.evaluate(next =>
        document.getElementById("panel-" + next).getBoundingClientRect().top, tab);
      assert(top < 200, `#${tab} did not scroll to its section (top ${top})`);
    }
    const last = await page.evaluate(next => {
      const panel = document.getElementById("panel-" + next);
      panel.scrollIntoView({block:"start"});
      return new Promise(resolve => setTimeout(() => resolve(
        document.querySelector(".tab-btn.active")?.dataset.tab), 250));
    }, tab);
    assert.equal(last, tab, `scroll-spy lost ${tab}`);
  }
  // A plain scroll (no click, no hash) must still move the highlight once the
  // programmed-nav lock has expired.
  await page.waitForTimeout(1000);
  await page.evaluate(() => {
    const panel = document.getElementById("panel-market");
    const top = panel.getBoundingClientRect().top + window.scrollY;
    window.scrollTo({top:top + 200, behavior:"instant"});
  });
  await page.waitForTimeout(350);
  assert.equal(await page.locator(".tab-btn.active").getAttribute("data-tab"), "market",
    "plain scroll did not move the section highlight");
  if (dir) await page.screenshot({path:path.join(dir, "after-nav.png"), animations:"disabled"});

  // (6) Interactions: expand, sort, column switch, segmented market switch,
  // folds, hover detail, filtering, focus visibility and the holdings compare
  // round-trip that depends on card identity.
  await page.evaluate(() => { location.hash = "drill"; });
  await page.waitForTimeout(200);
  await page.locator("#book-columns").uncheck();
  assert.equal(await page.locator("#book-table").getAttribute("data-columns"), "compact");
  await page.locator("#book-columns").check();
  assert.equal(await page.locator("#book-table").getAttribute("data-columns"), "all");

  const row = page.locator(".book-row").first();
  await row.press("Enter");
  assert.equal(await row.getAttribute("aria-expanded"), "true");
  const details = await row.locator("xpath=following-sibling::tr[1]").innerText();
  for (const label of ["成本价", "仓位当日", "单票硬闸"]) assert(details.includes(label));
  await row.press("Space");
  assert.equal(await row.getAttribute("aria-expanded"), "false");

  await page.locator('[data-sort="ticker"] .sort-btn').click();
  assert.notEqual(await page.locator('[data-sort="ticker"]').getAttribute("aria-sort"), "none",
    "sort header did not expose its state");

  await page.locator("#book-filter").selectOption("alert");
  assert.match(await page.locator("#book-result").innerText(), /\/\s*\d+/);
  await page.locator("#book-filter").selectOption("all");

  let requests = 0;
  page.on("request", request => {
    if (request.url().includes("/assets/data/")) requests++;
  });
  await page.locator('.mkt-seg-btn[data-mkt="us"]').click();
  assert(await page.locator('.mkt-seg-btn[data-mkt="us"]').evaluate(el =>
    el.classList.contains("active")));
  assert.equal(requests, 0, "market switch must use loaded data");

  const compare = page.locator("#book-compare");
  await compare.selectOption("risk");
  assert.equal(await page.locator("#book-context #guardrail-card").count(), 1);
  await compare.selectOption("");
  assert.equal(await page.locator('#panel-risk #guardrail-card').count(), 1);

  await page.locator("#review-ledger summary").press("Enter");
  assert.notEqual(await page.locator("#review-ledger").getAttribute("open"), null);
  await page.locator("#shadow-portfolio-toggle").press("Enter");
  assert.equal(await page.locator("#shadow-portfolio-toggle").getAttribute("aria-expanded"), "true");

  if (await page.locator("#movers-scroll .event-link").count()) {
    assert(await page.locator("#movers-scroll .event-link").first().getAttribute("title"),
      "mover index has no hover detail");
  }
  await page.locator("#book-columns").focus();
  assert.notEqual(await page.locator("#book-columns").evaluate(el =>
    getComputedStyle(el).outlineStyle), "none", "focused control has no visible ring");
  await page.close();

  if (dir) fs.writeFileSync(path.join(dir, "redesign-summary.json"), JSON.stringify(results, null, 2));
};
