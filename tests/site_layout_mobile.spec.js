#!/usr/bin/env node
"use strict";

// The Jekyll chrome, measured on a phone.
//
// `site/index.html` is `layout: null` — the dashboard is its own document, and
// `tests/dashboard_tab_runtime.spec.js` covers its header. Everything else on
// the site (briefs, evidence, faq, and now the decision map) is rendered into
// `site/_layouts/default.html`, and that header had no coverage at all. It
// showed: the brand plus five nav links come to roughly 382px, a 375px phone
// wrapped them onto a second line, and `justify-content: space-between` pushed
// that line hard against the right edge on every non-dashboard page.
//
// A CSS rule cannot be asserted by reading it, so this renders the real layout
// (Liquid resolved the way Jekyll would for a static link) and measures boxes.
//
// The layout links `assets/css/dashboard.css` rather than inlining a copy of it
// (#1702), and the server below serves `site/` — so what this measures is the
// page's real stylesheet, not a fixture's idea of it.

const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { chromium } = require("playwright");

const ROOT = path.resolve(__dirname, "..");
const LAYOUT = path.resolve(ROOT, "site/_layouts/default.html");

// The phones this has to hold: the narrowest still in use, and a current one.
const WIDTHS = [320, 390];

/** Resolve the subset of Liquid the layout uses, as Jekyll would for a page. */
function render(content, { url = "/briefs.html" } = {}) {
  let html = fs.readFileSync(LAYOUT, "utf8");
  // if / elsif / else, because the menu's own label is written that way: a
  // resolver that only understands `if` renders the trigger with no text, and
  // then every width measured below is the width of a button with nothing in
  // it — the one thing on this bar that a page name can make wider.
  const truthy = condition =>
    [...condition.matchAll(/contains '([^']+)'/g)].some(m => url.includes(m[1]))
    || [...condition.matchAll(/page\.url == '([^']+)'/g)].some(m => url === m[1]);
  html = html
    // {{ '/briefs.html' | relative_url }} -> /briefs.html
    .replace(/\{\{\s*'([^']*)'\s*\|\s*relative_url\s*\}\}/g, "$1")
    .replace(/\{%\s*if ([^%]*?)\s*%\}([\s\S]*?)\{%\s*endif\s*%\}/g,
      (_, condition, body) => {
        const branches = [{ condition, body: "" }];
        let cursor = branches[0], last = 0, match;
        const clause = /\{%\s*(?:elsif ([^%]*?)|else)\s*%\}/g;
        while ((match = clause.exec(body))) {
          cursor.body = body.slice(last, match.index);
          cursor = { condition: match[1] || null, body: "" };
          branches.push(cursor);
          last = match.index + match[0].length;
        }
        cursor.body = body.slice(last);
        const hit = branches.find(b => b.condition === null || truthy(b.condition));
        return hit ? hit.body : "";
      })
    .replace(/\{\{\s*content\s*\}\}/g, content)
    .replace(/\{%[\s\S]*?%\}/g, "")
    .replace(/\{\{[\s\S]*?\}\}/g, "");
  return html;
}

/** A timeline dense enough to aim at, drawn by the page's own stylesheet. */
function decimapFixture() {
  const dots = [12, 34, 61, 88].map(left =>
    `<button class="dm-dot is-buy" style="left:${left}%"></button>`).join("");
  return `
    <div class="decimap">
      <h1>Decision Map</h1>
      <div class="dm-timeline">
        <div class="dm-row"><b>0700.HK</b><div class="dm-track" id="track">${dots}</div></div>
      </div>
      <div class="dm-board-wrap"><table class="dm-board"><tr><th class="dm-src">bar</th><td class="dm-cell">1</td></tr></table></div>
      <aside class="cw-drawer" id="drawer"><div class="cw-drawer-body">body</div></aside>
    </div>`;
}

function serve(html) {
  return http.createServer((request, response) => {
    const name = new URL(request.url, "http://localhost").pathname;
    if (name === "/dashboard") {
      const dashboard = fs.readFileSync(path.resolve(ROOT, "site/index.html"), "utf8")
        .replace(/^---\n[\s\S]*?\n---\n/, "");
      response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
      response.end(dashboard);
      return;
    }
    if (name === "/faq-doc.html") {
      response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
      response.end(render(
        `<h1>FAQ</h1>
         <h2 id="q1">What is clawock?</h2><p>An open-source decision workflow.</p>
         <h2 id="q2">How is it graded?</h2><p>Python settles every entry.</p>`,
        { url: "/faq.html" }));
      return;
    }
    if (name === "/memory/2026-12-18-pre-open.html") {
      response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
      response.end(render(
        `<h1>盘前深度简报</h1>
         <div class="brief-card">
           <h3>回本测算</h3>
           <table>
             <thead><tr><th>Ticker</th><th>浮%</th><th>2x chop drag/月</th><th>回本需</th><th>半年窗含 drag 等效标的需</th></tr></thead>
             <tbody><tr><td>07226</td><td>-25.7%</td><td>0.41%</td><td>+34.7%</td><td>+17.5%</td></tr></tbody>
           </table>
         </div>`,
        { url: "/memory/2026-12-18-pre-open.html" }));
      return;
    }
    if (name === "/" || name === "/decimap/" || name === "/briefs.html" || name === "/faq.html") {
      response.writeHead(200, { "content-type": "text/html; charset=utf-8" });
      response.end(name === "/faq.html"
        ? render(decimapFixture(), { url: "/faq.html" })
        : html);
      return;
    }
    const file = path.resolve(ROOT, "site", name.replace(/^\/+/, ""));
    if (!file.startsWith(path.resolve(ROOT, "site") + path.sep) || !fs.existsSync(file)
        || fs.statSync(file).isDirectory()) {
      response.writeHead(404).end("not found");
      return;
    }
    // A stylesheet served as octet-stream is a stylesheet the browser refuses
    // to apply — which would make every measurement below the geometry of an
    // unstyled page, and every assertion pass or fail for the wrong reason.
    const TYPES = { ".css": "text/css", ".js": "text/javascript",
                    ".json": "application/json", ".svg": "image/svg+xml" };
    response.writeHead(200, {
      "content-type": TYPES[path.extname(file)] || "application/octet-stream" });
    fs.createReadStream(file).pipe(response);
  });
}

async function globalHeaderAnchorsDoNotJumpBetweenPages(browser, origin) {
  for (const width of [1440, 390, 320]) {
    const measured = [];
    for (const route of ["/dashboard", "/briefs.html", "/faq.html"]) {
      const context = await browser.newContext({
        viewport: { width, height: 720 }, hasTouch: width <= 390, isMobile: width <= 390,
      });
      const page = await context.newPage();
      await page.goto(origin + route, { waitUntil: "domcontentloaded" });
      measured.push(await page.evaluate(() => {
        const box = selector => document.querySelector(selector).getBoundingClientRect();
        const brand = box(".brand-mark");
        const menu = box(".site-menu-btn");
        return { brandLeft: brand.left, brandTop: brand.top,
                 menuRight: menu.right, menuTop: menu.top };
      }));
      await context.close();
    }
    const dashboard = measured[0];
    for (const [index, pageName] of ["Briefs", "FAQ"].entries()) {
      const readingPage = measured[index + 1];
      for (const key of ["brandLeft", "brandTop", "menuRight", "menuTop"]) {
        const drift = Math.abs(readingPage[key] - dashboard[key]);
        assert(drift <= 1,
          `${width}px ${pageName}: ${key} jumps ${drift}px from the dashboard`);
      }
    }
  }
}

async function navOpensVerticallyWithoutSidewaysScroll(browser, base) {
  for (const width of WIDTHS) {
    const context = await browser.newContext({
      viewport: { width, height: 720 }, hasTouch: true, isMobile: true });
    const page = await context.newPage();
    await page.goto(base, { waitUntil: "load" });

    // The four destinations live in a <details> panel, which the UA hides
    // until it is open — so open it before measuring, exactly as a reader
    // would. Measuring a closed panel yields four zero-height boxes and the
    // touch-target assertion below would pass on nothing.
    await page.click(".site-menu-btn");
    await page.waitForTimeout(120);

    const nav = await page.evaluate(() =>
      [...document.querySelectorAll(".site-menu-item")].map(link => {
        const box = link.getBoundingClientRect();
        return { text: link.textContent.trim(), top: Math.round(box.top),
                 left: Math.round(box.left), right: Math.round(box.right),
                 height: Math.round(box.height) };
      }));
    // Four since FAQ became a first-class destination instead of a dashboard-
    // footer-only link. The count stays asserted rather than derived, so that
    // dropping a link is a decision someone makes here.
    // The validation ledger stopped being its own page (2026-09-12, #1472):
    // `证据台账` is an in-page anchor now, and a same-page link is not a nav
    // destination.
    assert.equal(nav.length, 4, `expected four destinations, got ${nav.length}`);
    assert.deepEqual(nav.map(link => link.text).sort(),
      ["Briefs", "Dashboard", "FAQ", "GitHub"],
      "the shared header's destinations changed without this assertion");

    for (const [i, item] of nav.entries()) {
      assert(item.right - item.left >= 44 && item.left >= 0 && item.right <= width,
        JSON.stringify(item));
      assert.equal(item.left, nav[0].left);
      if (i) assert(item.top >= nav[i - 1].top + nav[i - 1].height, JSON.stringify(nav));
    }

    // 44px, the floor the trigger already held: on a phone the items are the
    // target, and a 35px row in a menu opened by a 44px button is the one place
    // on the page where "where can I go" is the hardest thing to hit.
    for (const link of nav) {
      assert(link.height >= 44,
        `${width}px: "${link.text}" is ${link.height}px tall; a touch target is not a mouse target`);
    }
    const triggerReach = await page.evaluate(() => {
      const el = document.querySelector(".site-menu-btn");
      const box = el.getBoundingClientRect();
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
      return { painted: Math.round(box.height), w: left + right + 1, h: up + down + 1 };
    });
    assert(triggerReach.w >= 44 && triggerReach.h >= 44,
      `${width}px: the menu trigger reach is ${triggerReach.w}x${triggerReach.h}px (painted ${triggerReach.painted}px)`);

    // The panel must fit even on the narrowest phone.
    const overflow = await page.evaluate(() => ({
      page: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      menuRight: Math.round(document.querySelector(".site-menu-panel").getBoundingClientRect().right),
      viewport: document.documentElement.clientWidth,
    }));
    assert(overflow.page <= 1,
      `${width}px: the document scrolls sideways by ${overflow.page}px`);
    assert(overflow.menuRight <= overflow.viewport + 1,
      `${width}px: the open menu runs ${overflow.menuRight - overflow.viewport}px past the viewport`);

    // All destinations sit below the brand.
    const brand = await page.evaluate(() =>
      Math.round(document.querySelector(".brand").getBoundingClientRect().bottom));
    assert(nav[0].top >= brand - 2,
      `${width}px: nav overlaps the brand`);
    await context.close();
  }
}

async function timelineDotsAreAimableWithAFinger(browser, base) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 720 }, hasTouch: true, isMobile: true });
  const page = await context.newPage();
  await page.goto(base, { waitUntil: "load" });

  const reach = await page.evaluate(() => {
    const dot = document.querySelector("#track .dm-dot");
    const box = dot.getBoundingClientRect();
    const x = box.left + box.width / 2;
    const centre = box.top + box.height / 2;
    let above = 0;
    while (above < 40 && document.elementFromPoint(x, centre - above - 1) === dot) above += 1;
    let below = 0;
    while (below < 40 && document.elementFromPoint(x, centre + below + 1) === dot) below += 1;
    return { width: Math.round(box.width), reachable: above + below + 1 };
  });

  // 9px of dot was the whole target before; the pointer-coarse block adds
  // vertical slop, where there is nothing else to hit.
  assert(reach.width >= 12,
    `the timeline dot is ${reach.width}px across on a touch screen`);
  assert(reach.reachable >= 30,
    `a finger has ${reach.reachable}px of vertical reach on a timeline dot`);

  // The slop must not reach the neighbouring dot: on a busy ticker they sit a
  // few pixels apart, and horizontal slop only moves the mis-taps around.
  const bleeds = await page.evaluate(() => {
    const [first, second] = document.querySelectorAll("#track .dm-dot");
    const a = first.getBoundingClientRect();
    const b = second.getBoundingClientRect();
    const midpoint = (a.right + b.left) / 2;
    return document.elementFromPoint(midpoint, a.top + a.height / 2) !== document.body
      && (a.right + b.left) / 2 - a.right < 3;
  });
  assert(!bleeds, "a dot's hit area reaches halfway to its neighbour");
  await context.close();
}

async function theDrawerBecomesASheetInsteadOfCoveringThePage(browser, base) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 720 }, hasTouch: true, isMobile: true });
  const page = await context.newPage();
  await page.goto(base, { waitUntil: "load" });
  const drawer = await page.evaluate(() => {
    const element = document.querySelector("#drawer");
    element.classList.add("is-open");
    const box = element.getBoundingClientRect();
    const body = element.querySelector(".cw-drawer-body");
    return { width: Math.round(box.width), top: Math.round(box.top),
             bottom: Math.round(box.bottom), viewport: window.innerHeight,
             overflowX: body ? getComputedStyle(body).overflowX : "" };
  });
  assert.equal(drawer.width, 390,
    `the phone drawer is ${drawer.width}px wide; a 6% sliver of scrim is not a panel`);
  assert.equal(drawer.top, 0,
    `the unified drawer starts at ${drawer.top}px instead of filling the phone viewport`);
  assert(drawer.bottom >= drawer.viewport - 1,
    "the drawer does not reach the bottom of the screen");
  assert.equal(drawer.overflowX, "auto",
    `drawer body overflow-x is ${drawer.overflowX}, expected auto`);
  await context.close();
}

async function faqDisclosuresAndBriefTablesStayContainedOnMobile(browser, origin) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 720 }, hasTouch: true, isMobile: true });
  const page = await context.newPage();

  // FAQ progressive folds: first open, click toggles second, toggle-all works
  await page.goto(origin + "/faq-doc.html", { waitUntil: "load" });
  const folds = page.locator("article details.faq-fold");
  assert.equal(await folds.count(), 2, "expected FAQ h2 headings to upgrade to .faq-fold");
  assert.equal(await folds.nth(0).evaluate(el => el.open), true, "first FAQ fold opens by default");
  assert.equal(await folds.nth(1).evaluate(el => el.open), false, "second FAQ fold starts closed");
  await folds.nth(1).locator("> summary").click();
  assert.equal(await folds.nth(1).evaluate(el => el.open), true, "clicking second FAQ opens it");
  await page.click(".faq-toggle-all");
  assert.equal(await folds.nth(0).evaluate(el => el.open), false, "toggle-all collapses all when all open");
  await page.click(".faq-toggle-all");
  assert.equal(await folds.nth(1).evaluate(el => el.open), true, "toggle-all expands all");
  const faqOverflow = await page.evaluate(() =>
    document.documentElement.scrollWidth - document.documentElement.clientWidth);
  assert(faqOverflow <= 1, `FAQ overflows 390px viewport by ${faqOverflow}px`);

  // Brief article: back link exists and wide table is wrapped without viewport overflow
  await page.goto(origin + "/memory/2026-12-18-pre-open.html", { waitUntil: "load" });
  const briefMetrics = await page.evaluate(() => ({
    hasBack: Boolean(document.querySelector("article .page-back")),
    hasWrap: Boolean(document.querySelector("article .brief-table-wrap > table")),
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    wrapRight: Math.round(document.querySelector("article .brief-table-wrap").getBoundingClientRect().right),
    vw: window.innerWidth,
  }));
  assert(briefMetrics.hasBack, "brief article missing back link to Briefs");
  assert(briefMetrics.hasWrap, "brief table not wrapped in .brief-table-wrap");
  assert(briefMetrics.overflow <= 1, `brief article overflows 390px by ${briefMetrics.overflow}px`);
  assert(briefMetrics.wrapRight <= briefMetrics.vw + 1,
    `brief table wrap extends past viewport: ${briefMetrics.wrapRight} > ${briefMetrics.vw}`);

  await context.close();
}

async function main() {
  const html = render(decimapFixture());
  const server = serve(html);
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const base = `${origin}/briefs.html`;
  const executablePath = process.env.CHROME_EXE || undefined;
  const browser = await chromium.launch(executablePath ? {
    executablePath, args: ["--no-sandbox"],
  } : {});
  try {
    await globalHeaderAnchorsDoNotJumpBetweenPages(browser, origin);
    await navOpensVerticallyWithoutSidewaysScroll(browser, base);
    await timelineDotsAreAimableWithAFinger(browser, base);
    await theDrawerBecomesASheetInsteadOfCoveringThePage(browser, base);
    await faqDisclosuresAndBriefTablesStayContainedOnMobile(browser, origin);
    console.log("site layout mobile contract: ok");
  } finally {
    await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
