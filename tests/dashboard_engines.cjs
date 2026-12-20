"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium, webkit } = require("playwright");
const { serveWorkspace, stubLiveOrigin, waitForData, clickTab, waitForTab } =
  require("./dashboard_tab_runtime.spec.js");

const sizes = [[375, 812], [390, 844], [430, 932], [768, 1024], [1024, 768], [1440, 900]];
const out = "dashboard-engines";
const results = {};
const failures = [];

async function capture(browser, base, width, height, colorScheme, phase) {
  const page = await browser.newPage({ viewport: { width, height }, colorScheme,
    hasTouch: width < 1024, reducedMotion: "reduce" });
  const key = [phase, browser.browserType().name(), width, colorScheme].join("-");
  await stubLiveOrigin(page);
  // Pages strips the layout declaration before serving index.html.
  await page.route(base, async route => {
    const response = await route.fetch();
    const body = (await response.text()).replace(/^---\nlayout: null\n---\n/, "");
    await route.fulfill({ response, body });
  });
  await page.goto(base);
  await waitForData(page);
  for (const tab of ["hero", "drill", "risk", "market", "plan", "reflect"]) {
    if (tab !== "hero") {
      await clickTab(page, tab);
      await waitForTab(page, tab);
    }
    if (phase === "after") {
      const tabs = page.locator(".topbar .tab-btn");
      assert.deepEqual(await tabs.allTextContents(),
        ["Overview", "Holdings", "Risk", "Signals", "Plan", "Reflect"]);
      assert(await tabs.evaluateAll(buttons => buttons.every(button =>
        button.scrollWidth <= button.clientWidth + 1 && button.getBoundingClientRect().left >= 0 &&
        button.getBoundingClientRect().right <= innerWidth + 1)), key + "-" + tab);
    }
    const shot = suffix => page.screenshot({ path: out + "/" + key + "-" + tab + suffix + ".png",
      animations: "disabled" });
    const current = await shot("");
    if (phase === "after" && process.env.BASELINE_SITE && [375, 1440].includes(width)) {
      const file = key + "-" + tab;
      const original = fs.readFileSync(out + "/" + file.replace(/^after/, "before") + ".png");
      const diff = await page.evaluate(async sources => {
        const images = await Promise.all(sources.map(async source => {
          const img = new Image();
          img.src = "data:image/png;base64," + source;
          await img.decode();
          return img;
        }));
        const canvas = document.createElement("canvas");
        canvas.width = images[0].width;
        canvas.height = images[0].height;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(images[0], 0, 0);
        ctx.globalCompositeOperation = "difference";
        ctx.drawImage(images[1], 0, 0);
        return canvas.toDataURL().split(",")[1];
      }, [original.toString("base64"), current.toString("base64")]);
      fs.writeFileSync(out + "/" + file.replace(/^after/, "diff") + ".png", diff, "base64");
    }
    if (tab === "hero" || tab === "market") {
      const layout = () => page.evaluate(() => [
        document.querySelector(".topbar").offsetHeight,
        document.querySelector("main").getBoundingClientRect().top,
        document.querySelector(".panel.active").scrollTop,
      ]);
      const closed = await layout();
      await page.locator(".site-menu-btn").click();
      await shot("-menu");
      if (phase === "after" && width < 1280) {
        const menu = await page.evaluate(() => {
          const el = selector => document.querySelector(selector);
          const panel = el(".site-menu-panel");
          const box = panel.getBoundingClientRect();
          const items = [...panel.querySelectorAll("a")];
          return {
            tabs: getComputedStyle(el(".tabs")).visibility,
            blur: getComputedStyle(panel).backdropFilter,
            fills: [panel, el("#site-menu-scrim"), el(".site-menu-btn"), ...items]
              .map(node => getComputedStyle(node).backgroundColor),
            fits: box.bottom <= el("main").getBoundingClientRect().top &&
              panel.scrollWidth <= panel.clientWidth && panel.scrollHeight <= panel.clientHeight,
            targets: items.filter(node => node.offsetWidth >= 44 && node.offsetHeight >= 44).length,
          };
        });
        results[key + "-" + tab + "-menu"] = menu;
        assert.deepEqual(await layout(), closed);
        assert.equal(menu.tabs, "hidden");
        assert.equal(menu.blur, "none");
        assert(menu.fills.every(fill => fill === "rgba(0, 0, 0, 0)"), JSON.stringify(menu));
        assert(menu.fits && menu.targets === 4, JSON.stringify(menu));
      }
      await page.keyboard.press("Escape");
      await page.locator(".site-menu-panel").waitFor({ state: "hidden" });
    }
    const metrics = await page.evaluate(tab => {
      const el = selector => document.querySelector(selector);
      const header = el(".topbar");
      const tabs = getComputedStyle(el(".tabs"));
      const panel = el("#panel-" + tab);
      const heat = el("#book-heat");
      const scroller = innerWidth < 1024 ? panel : document.scrollingElement;
      scroller.scrollTop = 300;
      return {
        bar: getComputedStyle(header).backgroundColor,
        height: header.offsetHeight, tabs: tabs.backgroundColor, shadow: tabs.boxShadow,
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        overlap: header.getBoundingClientRect().bottom - panel.getBoundingClientRect().top,
        methodsVisible: !!document.querySelector("#dashboard-methods summary")?.offsetHeight,
        wideTables: [...panel.querySelectorAll("#quant-table, #t0-table, .add-table")]
          .filter(table => table.offsetWidth && table.scrollWidth > table.parentElement.clientWidth + 1)
          .map(table => table.id || table.className),
        riskWidth: el("#guardrail-list .risk-alert > div")?.offsetWidth,
        small: [...document.querySelectorAll(".tab-btn, #refresh-btn, .deck-dot, .site-menu-btn")]
          .filter(e => e.offsetWidth && (e.offsetHeight < 44 || e.offsetWidth < 44)).map(e => e.className),
        heatOverflow: heat ? heat.scrollWidth - heat.parentElement.clientWidth : 0,
        days: heat?.querySelector(".bh-head") ?
          [...heat.querySelectorAll(".bh-head .bh-c")].filter(e => e.offsetWidth).length : null,
        leaked: /signed_residual_ci|hit_rate_ci|generation [a-f0-9]{12}|packet \d{4}-|¥¥/.test(panel.innerText),
      };
    }, tab);
    results[key + "-" + tab] = metrics;
    await shot("-scroll");
    if (tab === "drill" && metrics.days) {
      await page.locator("#book-heat").scrollIntoViewIfNeeded();
      await shot("-heat");
    }
    await page.evaluate(() => {
      document.scrollingElement.scrollTop = 0;
      document.querySelector(".panel.active").scrollTop = 0;
    });
    if (phase === "before") continue;
    try {
      assert.equal(metrics.bar, colorScheme === "light" ? "rgba(248, 251, 254, 0.86)" : "rgba(6, 11, 20, 0.78)");
      assert.equal(metrics.tabs, "rgba(0, 0, 0, 0)");
      assert.equal(metrics.shadow, "none");
      assert.equal(metrics.overflow, 0);
      assert.deepEqual(metrics.small, []);
      assert.equal(metrics.leaked, false);
      assert(metrics.methodsVisible);
      if (width <= 430) assert.deepEqual(metrics.wideTables, []);
      if (tab === "risk" && metrics.riskWidth != null) assert(metrics.riskWidth >= 200);
      if (width < 1024) assert(metrics.height <= 92 && metrics.overlap <= 1);
      if (tab === "drill" && width <= 430) {
        assert(metrics.days > 0 && metrics.days <= 5);
        assert(metrics.heatOverflow <= 1);
      }
    } catch (error) {
      failures.push([key, tab, error.message, metrics]);
    }
  }
  await page.close();
}

async function main() {
  fs.mkdirSync(out, { recursive: true });
  for (const phase of process.env.BASELINE_SITE ? ["before", "after"] : ["after"]) {
    const server = serveWorkspace(phase === "before" ? process.env.BASELINE_SITE : undefined);
    await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
    try {
      for (const engine of [chromium, webkit]) {
        const browser = await engine.launch();
        try {
          for (const [width, height] of sizes) {
            for (const theme of ["light", "dark"]) {
              await capture(browser, "http://127.0.0.1:" + server.address().port + "/",
                width, height, theme, phase);
            }
          }
        } finally {
          await browser.close();
        }
      }
    } finally {
      server.close();
      fs.writeFileSync(out + "/metrics.json", JSON.stringify(results, null, 2));
    }
  }
  assert.deepEqual(failures, []);
}
main().catch(error => { console.error(error); process.exitCode = 1; });
