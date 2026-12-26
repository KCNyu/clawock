"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium, webkit } = require("playwright");
const { serveWorkspace, stubLiveOrigin, waitForData, clickTab, waitForTab } =
  require("./dashboard_tab_runtime.spec.js");

const effects = require("./dashboard_effects.json");
const sizes = [[320, 720], [375, 812], [390, 844], [430, 932], [768, 1024], [1024, 768], [1280, 800], [1440, 900]];
const out = "dashboard-engines";
const results = {};
const failures = [];

async function holdings(page, key, width, verify) {
  const row = page.locator("#book-tbody .book-row").first();
  const styles = await row.evaluate(tr => {
    const wrap = tr.closest(".table-wrap");
    const num = getComputedStyle(tr.lastElementChild);
    const group = wrap.closest(".book-group") || wrap;
    const heatCell = [...document.querySelectorAll(".bh-row:not(.bh-head) .bh-c")].find(e => e.offsetWidth);
    return {
      edges: [...document.querySelectorAll("#book-view,#book-card .table-wrap")].map(w => ({
        id: w.id || w.firstElementChild.id, overflow: w.scrollWidth - w.clientWidth,
        radius: getComputedStyle(w).borderRadius, mask: getComputedStyle(w).maskImage,
        background: getComputedStyle(w).backgroundColor,
        first: getComputedStyle(w.querySelector(".bh-tk,td,button") || w).backgroundColor,
      })),
      canvas: getComputedStyle(group).backgroundColor,
      shadow: getComputedStyle(group).boxShadow,
      rail: getComputedStyle(group, "::before").width,
      viewTrigger: (() => {
        const trigger = document.querySelector("#book-view-trigger");
        if (!trigger) return null;
        const cs = getComputedStyle(trigger);
        const r = trigger.getBoundingClientRect();
        return {
          width: r.width, height: r.height,
          label: document.getElementById("book-view-label")?.textContent.trim(),
          background: cs.backgroundColor, border: cs.borderTopWidth,
          borderColor: cs.borderTopColor, radius: cs.borderRadius,
        };
      })(),
      viewSeg: [...document.querySelectorAll("#book-view-seg [data-view]")].map(btn => ({
        view: btn.dataset.view,
        label: btn.querySelector(".view-seg-label")?.textContent.trim(),
        count: btn.querySelector(".n")?.textContent.trim(),
        pressed: btn.getAttribute("aria-pressed"),
        width: btn.offsetWidth, height: btn.offsetHeight,
      })),
      viewOptions: [...document.querySelectorAll("#book-view-panel [data-view]")].map(opt => ({
        view: opt.dataset.view,
        label: opt.querySelector(".view-menu-label")?.textContent.trim(),
        count: opt.querySelector(".n")?.textContent.trim(),
        selected: opt.getAttribute("aria-selected"),
      })),
      names: [...tr.parentNode.querySelectorAll(".book-name")].every(n =>
        n.scrollWidth <= n.clientWidth + 1 ||
        (n.title === n.textContent.trim() && getComputedStyle(n).textOverflow === "ellipsis")),
      radius: getComputedStyle(group).borderRadius,
      groupInset: parseFloat(getComputedStyle(group).paddingLeft),
      wrapper: getComputedStyle(wrap).borderRadius,
      rule: getComputedStyle(wrap.querySelector("th")).borderBottomWidth,
      status: tr.querySelector(".matrix-status").offsetHeight,
      session: tr.querySelector(".book-session")?.offsetWidth,
      heatRadius: heatCell && parseFloat(getComputedStyle(heatCell).borderRadius),
      heatHeight: heatCell?.offsetHeight,
      result: {
        hidden: document.querySelector("#book-result").hidden,
        display: getComputedStyle(document.querySelector("#book-result")).display,
        text: document.querySelector("#book-result").textContent.trim(),
      },
      meta: {
        text: document.querySelector("#book-meta").textContent.trim(),
        title: document.querySelector("#book-meta").title,
      },
      maxHeight: Math.max(...Array.from(tr.parentElement.querySelectorAll(".book-row"), r => r.offsetHeight)),
      rowHeights: [...new Set(Array.from(tr.parentElement.querySelectorAll(".book-row"), r => Math.round(r.offsetHeight)))],
      table: (() => {
        const table = tr.closest("table");
        const card = tr.closest("#book-card");
        const rows = [...tr.parentElement.querySelectorAll(".book-row")].filter(r => !r.hidden);
        const cellsOf = row => [...row.cells].filter(el => el.offsetWidth);
        const heads = [...table.querySelectorAll("thead th")].filter(el => el.offsetWidth);
        const inkBox = cell => {
          let min = Infinity, max = -Infinity;
          const take = rect => {
            if (!rect.width) return;
            min = Math.min(min, rect.left);
            max = Math.max(max, rect.right);
          };
          const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
          while (walker.nextNode()) {
            const node = walker.currentNode;
            if (!node.nodeValue.trim()) continue;
            const parent = node.parentElement;
            if (!parent || !parent.offsetWidth) continue;
            const css = getComputedStyle(parent);
            if (css.display === "none" || css.visibility === "hidden") continue;
            const range = document.createRange();
            range.selectNodeContents(node);
            take(range.getBoundingClientRect());
          }
          cell.querySelectorAll("svg").forEach(svg => take(svg.getBoundingClientRect()));
          return max > min ? { left: min, right: max, width: max - min } : { left: null, right: null, width: 0 };
        };
        const columns = heads.map((head, i) => {
          const boxes = rows.map(row => inkBox(cellsOf(row)[i]));
          const headBox = inkBox(head);
          const dataRight = Math.max(...boxes.map(box => box.right == null ? -Infinity : box.right));
          return {
            label: head.innerText.trim(),
            width: Math.round(head.getBoundingClientRect().width),
            ink: Math.round(Math.max(0, ...boxes.map(box => box.width))),
            edge: head.matches(".num[data-sort]") && headBox.right != null && Number.isFinite(dataRight)
              ? Math.round(Math.abs(headBox.right - dataRight)) : 0,
          };
        });
        const tableRect = table.getBoundingClientRect();
        const headRect = table.querySelector("thead").getBoundingClientRect();
        const tools = card.querySelector(".book-tools");
        const toolsRect = tools.getBoundingClientRect();
        const toolKids = [...tools.children].filter(el => el.offsetWidth);
        const lastToolRight = Math.max(...toolKids.map(el => el.getBoundingClientRect().right));
        const totalInk = columns.reduce((sum, column) => sum + column.ink, 0);
        return {
          width: Math.round(tableRect.width), cardWidth: card.clientWidth,
          headerWidth: Math.round(headRect.width),
          headerDataEdge: Math.max(0, ...columns.map(column => column.edge)),
          columns, inkRatio: Number((totalInk / tableRect.width).toFixed(3)),
          rowHeightSet: [...new Set(rows.map(r => Math.round(r.offsetHeight)))],
          toolsDeadRight: Math.round(toolsRect.right - lastToolRight),
        };
      })(),
      surface: getComputedStyle(wrap).backgroundColor,
      header: getComputedStyle(wrap.querySelector("th")).backgroundColor,
      inset: getComputedStyle(tr.firstElementChild).paddingLeft,
      end: num.paddingRight, align: num.textAlign, digits: num.fontVariantNumeric, font: num.fontFamily,
      chip: getComputedStyle(tr.querySelector(".matrix-status")).borderRadius,
      heat: getComputedStyle(document.querySelector("#book-heat").parentElement).borderRadius,
      separator: num.borderBottom, height: tr.offsetHeight,
      overflow: wrap.scrollWidth - wrap.clientWidth,
    };
  });
  results[key + "-holdings"] = styles;
  const shot = name => page.screenshot({ path: out + "/" + key + "-" + name + ".png" });
  if ([375, 390, 1440].includes(width)) {
    if (verify) {
      for (const edge of styles.edges)
        if (edge.overflow <= 1) assert.equal(edge.mask, "none", key + edge.id);
      if (styles.heatHeight) assert.equal(styles.edges[2].first, "rgba(0, 0, 0, 0)", key);
      assert.equal(styles.edges[0].radius, "0px", key);
      assert.equal(styles.edges[0].background, "rgba(0, 0, 0, 0)", key);
    }
    // Exercise real scrollports even when the published data fits in full.
    for (const id of width <= 600 ? ["book-heat"] : ["book-table"]) {
      const port = page.locator("#" + id);
      const wrap = port.locator("..");
      if (id === "book-heat") await port.evaluate(el => { el.style.minWidth = "360px"; });
      await wrap.evaluate(w => { w.style.maxWidth = "210px"; });
      await wrap.scrollIntoViewIfNeeded();
      for (const fraction of [0, .5, 1]) {
        const state = await wrap.evaluate(async (w, fraction) => {
          w.scrollLeft = (w.scrollWidth - w.clientWidth) * fraction;
          await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
          if (w.querySelector(".bh-tk")?.offsetWidth) {
            const first = w.querySelector(".bh-tk");
            const css = getComputedStyle(first);
            if (Math.abs(first.getBoundingClientRect().left - w.getBoundingClientRect().left) > 1 ||
                (css.boxShadow !== "none") !== (fraction > 0) ||
                (fraction > 0 && css.backgroundColor !== getComputedStyle(document.body).backgroundColor))
              return [css.backgroundColor, css.boxShadow, first.getBoundingClientRect().left];
          }
          return [w.scrollWidth > w.clientWidth, w.classList.contains("is-scrolled"),
            w.classList.contains("has-more"), getComputedStyle(w).maskImage !== "none"];
        }, fraction);
        if (verify) assert.deepEqual(state, [true, fraction > 0, fraction < 1,
          fraction < 1], key + id + fraction);
        if (fraction === .5) await shot(id + "-narrow");
      }
      await wrap.evaluate(w => { w.scrollLeft = 0; w.style.removeProperty("max-width"); });
      if (id === "book-heat") await port.evaluate(el => el.style.removeProperty("min-width"));
    }
  }
  if (width >= 1024) {
    await row.hover();
    styles.hover = await row.evaluate(el => getComputedStyle(el).backgroundColor);
    await shot("hover");
    await page.mouse.move(0, 0);
  }
  const price = page.locator('#book-table th[data-sort="current_price"]');
  if (width <= 900) await price.locator("button").evaluate(el => el.click());
  else await price.locator("button").click();
  await shot("sort");
  if ([375, 390, 1440].includes(width) && verify) {
    const defaultSort = page.locator("#book-default-sort");
    const trigger = page.locator("#book-view-trigger");
    assert.equal(await price.getAttribute("aria-sort"), "descending", key);
    assert(await price.locator(".arr").isVisible() || await price.locator(".arr").count() === 1, key);
    assert.equal(await defaultSort.isVisible(), true, key);
    assert.equal((await defaultSort.innerText()).trim(), "恢复默认排序", key);
    assert.equal(await defaultSort.getAttribute("title"), "恢复默认排序（需动作优先）", key);
    assert.equal(await defaultSort.getAttribute("aria-label"), "恢复默认排序（需动作优先）", key);
    assert.equal(await page.locator("#book-sort, #book-sort-menu, .cw-select, .cw-select-scrim, [data-placement='sheet']").count(), 0, key);
    const layoutState = () => page.evaluate(() => {
      const wrap = document.querySelector("#book-card .table-wrap").getBoundingClientRect();
      const tools = document.querySelector(".book-tools").getBoundingClientRect();
      return { wrapTop: Math.round(wrap.top), toolsTop: Math.round(tools.top),
        toolsHeight: Math.round(tools.height), scrollY: Math.round(scrollY) };
    });
    if (width <= 900) {
      await trigger.evaluate(el => el.scrollIntoView({ block: "center", behavior: "instant" }));
      const layoutBefore = await layoutState();
      await trigger.click();
      const menu = page.locator("#book-view-panel");
      await menu.evaluate(el => Promise.all(el.getAnimations().map(a => a.finished)));
      await shot("more-view");
      const layoutAfterOpen = await layoutState();
      results[key + "-view-layout"] = { before: layoutBefore, afterOpen: layoutAfterOpen };
      if (verify) assert.deepEqual(layoutAfterOpen, layoutBefore, key + " view menu reflowed the page");
      const measure = () => menu.evaluate(el => {
        const r = el.getBoundingClientRect();
        const button = document.getElementById("book-view-trigger").getBoundingClientRect();
        const gutter = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--gutter"));
        const cs = getComputedStyle(el);
        return {
          left: r.left, right: innerWidth - r.right, gutter, top: r.top, bottom: innerHeight - r.bottom,
          triggerLeft: button.left, width: r.width, height: r.height, anchorGap: button.right - r.right,
          placement: el.getAttribute("data-placement"), position: cs.position,
          bottomPinned: Math.abs(r.bottom - innerHeight) <= 1,
          blur: cs.backdropFilter, background: cs.backgroundColor,
          options: [...el.querySelectorAll('[role="option"]')].map(o => ({
            view: o.dataset.view, height: o.offsetHeight, selected: o.getAttribute("aria-selected"),
            count: o.querySelector(".n")?.textContent.trim(),
            fits: o.scrollWidth <= o.clientWidth + 1,
          })),
          separate: r.top >= button.bottom || r.bottom <= button.top,
          overflow: el.scrollWidth - el.clientWidth,
          scrims: document.querySelectorAll(".cw-select-scrim, .cw-select-menu, [data-placement='sheet']").length,
        };
      });
      const opened = results[key + "-view-menu"] = await measure();
      if (verify) {
        assert.deepEqual(opened.options.map(o => o.view), ["all", "alert"], key);
        assert.deepEqual(opened.options.map(o => o.selected), ["true", "false"], key);
        assert.equal(opened.options[0].count, String(await page.locator("#book-tbody .book-row").count()), key);
        assert.deepEqual(await layoutState(), layoutBefore, key + " open view menu moved layout");
        assert.equal(opened.position, "absolute", key + JSON.stringify(opened));
        assert.equal(opened.placement, null, key + JSON.stringify(opened));
        assert.equal(opened.bottomPinned, false, key + JSON.stringify(opened));
        assert.equal(opened.scrims, 0, key + JSON.stringify(opened));
        assert.notEqual(opened.background, "rgba(0, 0, 0, 0)", key);
        assert.match(opened.blur, /blur\(10px\).*saturate\(1\.4\)/, key);
        assert(Math.abs(opened.anchorGap) <= 1 && opened.width >= 140 && opened.width <= 220,
          key + JSON.stringify(opened));
        assert(opened.separate && opened.options.every(o => o.height >= 44 && o.fits) && opened.overflow <= 1,
          key + JSON.stringify(opened));
        const edgesOk = width < 400
          ? opened.left >= 0 && opened.right >= 0
          : opened.left >= opened.gutter - 1 && opened.right >= opened.gutter - 1;
        assert(edgesOk && opened.top >= 0 && opened.bottom >= 0, key + JSON.stringify(opened));
      }
      if (await menu.locator('[data-view="alert"]').isDisabled()) {
        if (verify) {
          assert.equal(await menu.locator('[data-view="alert"]').getAttribute("aria-disabled"), "true", key);
          assert.equal((await page.locator("#book-view-label").innerText()).trim(), "全部持仓", key);
        }
        await page.keyboard.press("Escape");
        if (verify) assert(await trigger.evaluate(el => el === document.activeElement), key);
      } else {
        await menu.locator('[data-view="alert"]').click();
        await page.waitForTimeout(120);
        const filtered = results[key + "-view-filter"] = await page.evaluate(() => ({
          open: document.getElementById("book-view").open,
          label: document.getElementById("book-view-label").textContent.trim(),
          result: document.getElementById("book-result").textContent.trim(),
          visible: [...document.querySelectorAll("#book-tbody .book-row")].filter(r => !r.hidden).length,
          selected: [...document.querySelectorAll('#book-view-panel [data-view]')]
            .map(o => [o.dataset.view, o.getAttribute("aria-selected"), o.classList.contains("is-current")]),
          defaultSortVisible: !document.getElementById("book-default-sort").hidden,
          scrims: document.querySelectorAll(".cw-select-scrim, .cw-select-menu, [data-placement='sheet']").length,
        }));
        if (verify) {
          assert.equal(filtered.open, false, key);
          assert.equal(filtered.label, "需处理", key);
          assert(/^需处理 · \d+\/\d+$/.test(filtered.result) || filtered.result === "需处理 · 风控数据不可用", key + filtered.result);
          assert.equal(filtered.visible, Number(opened.options[1].count), key);
          assert.deepEqual(filtered.selected, [["all", "false", false], ["alert", "true", true]], key);
          assert.equal(filtered.defaultSortVisible, true, key);
          assert.equal(filtered.scrims, 0, key);
        }
        await shot("selected-view");
        await trigger.click();
        await page.locator('#book-view-panel [data-view="all"]').click();
        await page.waitForTimeout(120);
        if (verify) {
          assert.equal((await page.locator("#book-view-label").innerText()).trim(), "全部持仓", key);
          assert.equal(await page.locator("#book-result").isHidden(), true, key);
          assert.equal((await page.locator("#book-result").textContent()).trim(), "", key);
        }
      }
    } else {
      const seg = page.locator("#book-view-seg");
      await seg.evaluate(el => el.scrollIntoView({ block: "center", behavior: "instant" }));
      const layoutBefore = await layoutState();
      const alertBtn = seg.locator('[data-view="alert"]');
      const allBtn = seg.locator('[data-view="all"]');
      if (await alertBtn.isDisabled()) {
        if (verify) assert.equal(await alertBtn.getAttribute("aria-disabled"), "true", key);
      } else {
        await alertBtn.click();
        await page.waitForTimeout(120);
        if (verify) {
          assert.equal(await alertBtn.getAttribute("aria-pressed"), "true", key);
          assert.equal(await allBtn.getAttribute("aria-pressed"), "false", key);
          assert.deepEqual(await layoutState(), layoutBefore, key + " desktop view seg reflowed");
        }
        await shot("selected-view");
        await allBtn.click();
        await page.waitForTimeout(120);
        if (verify) {
          assert.equal(await allBtn.getAttribute("aria-pressed"), "true", key);
          assert.equal(await page.locator("#book-result").isHidden(), true, key);
        }
      }
    }
    await defaultSort.click();
    await page.waitForTimeout(120);
    if (verify) {
      assert.equal(await price.getAttribute("aria-sort"), "none", key);
      assert.equal(await page.locator("#book-table .arr").count(), 0, key);
      assert.equal(await defaultSort.isHidden(), true, key);
      assert.equal((await page.locator("#book-meta").innerText()).trim(), "本币", key);
      assert.equal(await page.locator("#book-meta").getAttribute("title"), "金额按本币显示", key);
    }
    // Keep a column sort active for the column-alignment checks below.
    if (width <= 900) await price.locator("button").evaluate(el => el.click());
    else await price.locator("button").click();
    await page.waitForTimeout(120);
  }
  if (verify) {
    const target = row.locator(".book-status");
    const box = await target.boundingBox();
    assert(box.height >= 44 && box.width >= 44, key);
    await target.click({ position: { x: Math.floor(box.width / 2), y: 2 } });
    assert.equal(await row.getAttribute("data-selected"), "1", key);
    await shot("drawer");
    assert(await page.locator("#cw-drawer-body .bd-risk b").evaluateAll(labels =>
      labels.every(el => el.offsetHeight <= 2 * parseFloat(getComputedStyle(el).lineHeight))), key);
    styles.drawerCards = await page.locator("#cw-drawer-body").evaluate(body => {
      // The sorted holding may have no events. Exercise every card style anyway.
      const probes = ["mover-card up", "anomaly high", "anomaly medium", "anomaly low", "drw-stat"]
        .map(name => Object.assign(document.createElement("div"), { className: name }));
      body.append(...probes);
      const cards = Array.from(body.querySelectorAll(".mover-card,.anomaly,.drw-stat"), el => {
        const css = getComputedStyle(el);
        return [el.className, css.backgroundColor, css.backgroundImage, css.borderRadius];
      });
      probes.forEach(el => el.remove());
      return cards;
    });
    assert(styles.drawerCards.length >= 5, key);
    for (const [name, ...surface] of styles.drawerCards)
      assert.deepEqual(surface, ["rgba(0, 0, 0, 0)", "none", "0px"], key + " " + name);
    await page.keyboard.press("Escape");
    await page.locator("#book-heat").scrollIntoViewIfNeeded();
    await shot("heat");
    await page.locator("#changes > summary").click();
    await page.locator("#changes").scrollIntoViewIfNeeded();
    await shot("changes");
    assert(await page.locator("#changes :is(.anomaly,.mover-card,.add-campaign-leg)").evaluateAll(items =>
      items.every(el => {
        const cs = getComputedStyle(el);
        return cs.borderRadius === "0px" && cs.backgroundColor === "rgba(0, 0, 0, 0)";
      })), key);
    await page.locator("#changes > summary").click();
    if (width <= 900) {
      const viewTrigger = page.locator("#book-view-trigger");
      const viewPanel = page.locator("#book-view-panel");
      await viewTrigger.focus();
      await page.keyboard.press("ArrowDown");
      assert.equal(await page.evaluate(() => document.activeElement?.dataset?.view), "all", key);
      if (await viewPanel.locator('[data-view="alert"]').isDisabled()) {
        assert.equal(await viewPanel.locator('[data-view="alert"]').getAttribute("aria-disabled"), "true", key);
        await shot("filter");
        await page.keyboard.press("Escape");
      } else {
        await page.keyboard.press("ArrowDown");
        await page.keyboard.press("Enter");
        await page.waitForTimeout(120);
        assert.equal((await page.locator("#book-view-label").innerText()).trim(), "需处理", key);
        await shot("filter");
      }
    } else {
      const segAll = page.locator('#book-view-seg [data-view="all"]');
      const segAlert = page.locator('#book-view-seg [data-view="alert"]');
      await segAll.focus();
      if (await segAlert.isDisabled()) {
        assert.equal(await segAlert.getAttribute("aria-disabled"), "true", key);
        await shot("filter");
      } else {
        await page.keyboard.press("ArrowRight");
        await page.waitForTimeout(120);
        assert.equal(await segAlert.getAttribute("aria-pressed"), "true", key);
        await shot("filter");
      }
    }
    // Drive the real zero-match branch without relying on today's portfolio.
    await page.locator("#book-filter").evaluate(select => {
      select.add(new Option("fixture", "empty-fixture"));
      select.value = "empty-fixture";
      select.dispatchEvent(new Event("change"));
    });
    assert(await page.locator(".book-empty").evaluate(row => row.innerText && row.offsetHeight >= 144), key);
    await shot("empty");
    await page.locator("#book-filter").evaluate(select => {
      select.value = "all";
      select.dispatchEvent(new Event("change"));
    });
    await page.locator("#book-filter option[value=empty-fixture]").evaluate(el => el.remove());
    assert.equal((await page.locator("#book-view-label").innerText()).trim(), "全部持仓", key);
    const panel = page.locator("#panel-drill");
    const painted = await panel.getAttribute("data-painted");
    const busy = await panel.getAttribute("aria-busy");
    await panel.evaluate(el => {
      el.removeAttribute("data-painted");
      el.setAttribute("aria-busy", "true");
      el.scrollTop = 0;
      el.scrollIntoView({ block: "start", behavior: "instant" });
    });
    assert(await panel.locator(".skeleton").evaluate(el =>
      el.children.length >= 9 && el.lastElementChild.offsetHeight === 48), key);
    await shot("loading-fixture");
    await panel.evaluate((el, attrs) => {
      for (const [name, value] of Object.entries(attrs)) {
        if (value == null) el.removeAttribute(name);
        else el.setAttribute(name, value);
      }
    }, { "data-painted": painted, "aria-busy": busy });
    assert(await page.locator("#book-table").evaluate(table => {
      const chip = table.querySelector(".matrix-status").cloneNode(true);
      table.querySelector(".book-status").append(chip);
      const colors = ["critical", "elevated", "positive", "neutral"].map(level => {
        chip.className = "matrix-status " + level;
        return getComputedStyle(chip).backgroundColor;
      });
      chip.remove();
      return new Set(colors).size === 4;
    }), key);
    const geometry = await page.locator("#book-table").evaluate(table => {
      const row = table.querySelector(".book-row");
      const cells = [...row.cells].filter(el => el.offsetWidth);
      const heads = [...table.querySelectorAll("thead th")].filter(el => el.offsetWidth);
      const center = box => box.y + box.height / 2;
      const right = el => el.getBoundingClientRect().right - parseFloat(getComputedStyle(el).paddingRight);
      const statusHead = heads.find(th => th.matches(".book-status"));
      const priceBtn = heads.find(th => th.matches('th[data-sort="current_price"]'))?.querySelector("button");
      return {
        baseline: heads.length && statusHead && priceBtn
          ? Math.abs(center(statusHead.getBoundingClientRect()) - center(priceBtn.getBoundingClientRect())) : 0,
        edge: Math.max(0, ...heads.map((th, i) => th.matches(".num[data-sort]") && cells[i]
          ? Math.abs(right(th.querySelector("button")) - right(cells[i])) : 0)),
        statusWidth: heads.length ? statusHead.getBoundingClientRect().width : cells[1].offsetWidth,
        tickerWidth: cells[0].offsetWidth,
        chipHeight: Math.max(...Array.from(table.querySelectorAll(".matrix-status"), el => el.offsetHeight)),
      };
    });
    styles.geometry = geometry;
    assert(geometry.baseline <= 1 && geometry.edge <= 1, JSON.stringify(geometry));
    if (width >= 1024) assert(geometry.statusWidth <= styles.table.width * 0.2 && geometry.tickerWidth <= styles.table.width * 0.35, JSON.stringify(geometry));
    else assert(geometry.chipHeight <= 44, JSON.stringify(geometry));
    assert.equal(styles.canvas, "rgba(0, 0, 0, 0)", key);
    assert.equal(styles.shadow, "none", key);
    assert.equal(styles.rail, "2px", key);
    if (width <= 600) {
      assert(styles.names, key);
      assert(geometry.statusWidth >= 120 && geometry.tickerWidth >= 120, key + " " + JSON.stringify(geometry));
      assert.equal(await page.locator("#book-tbody sup").count(), 0, key);
    }
    if (width >= 1024) {
      assert.deepEqual(styles.table.rowHeightSet, [44],
        key + " row heights " + JSON.stringify(styles.table));
    } else {
      assert(styles.table.rowHeightSet.every(h => h >= 76 && h <= 140),
        key + " narrow card row heights " + JSON.stringify(styles.table));
    }
    if (width <= 900) {
      const card = await page.locator("#book-card").evaluate(card => {
        const tbody = card.querySelector("#book-tbody");
        const rows = [...tbody.querySelectorAll(".book-row")];
        const fields = [".col-price", ".col-session", ".col-pnl"].map(sel => {
          const el = rows[0]?.querySelector(sel);
          return el ? { visible: el.offsetWidth > 0, text: el.innerText.replace(/\s+/g, " ").trim() } : null;
        });
        return {
          thead: getComputedStyle(card.querySelector("#book-table thead")).display,
          text: tbody.innerText, fields,
          chips: [...tbody.querySelectorAll(".matrix-status")].map(el => el.innerText.trim()),
        };
      });
      results[key + "-holdings-card"] = card;
      assert.equal(card.thead, "none", key);
      assert(card.fields.every(f => f && f.visible), key + " missing mobile field " + JSON.stringify(card.fields));
      assert.match(card.fields[0].text, /市值\s*[\d,]+/, key);
      assert.match(card.fields[1].text, /当日\s*[+−-]?[\d,.]+%/, key);
      assert.match(card.fields[2].text, /累计\s*[+−-]?[\d,.]+%/, key);
      assert(card.chips.length > 0 && card.chips.every(t => t && card.text.includes(t)),
        key + " verdict missing on mobile " + JSON.stringify(card.chips));
      assert.equal(await page.locator(".book-status-full").count(), 0, key);
      assert.match(card.text, /市值\s*[\d,]+/);
      assert.match(card.text, /当日\s*[+−-]?[\d,.]+%/);
    }
    if (width >= 1024) {
      assert(styles.table.width <= styles.table.cardWidth + 1 && styles.table.width >= styles.table.cardWidth - 4,
        key + " table should fill the card " + JSON.stringify(styles.table));
      assert(Math.abs(styles.table.headerWidth - styles.table.width) <= 1,
        key + " header width " + JSON.stringify(styles.table));
      assert(styles.table.columns.every(column => column.ink >= column.width * 0.15),
        key + " a column is all corridor " + JSON.stringify(styles.table));
      assert(styles.table.headerDataEdge <= 1, key + " header/data edge " + JSON.stringify(styles.table));
    }
    assert.equal(styles.radius, "0px", key);
    assert.equal(styles.heat, "0px", key);
    assert.equal(styles.wrapper, "0px", key);
    assert.equal(styles.rule, "1px", key);
    assert(styles.groupInset === 0 && styles.status >= 24, key);
    assert(styles.session > 0, key);
    if (width <= 900) {
      const view = styles.viewTrigger;
      assert(view && view.label === "全部持仓" && view.background === "rgba(0, 0, 0, 0)" &&
        view.border === "1px" && /rgba\(0, 0, 0, 0\)|transparent/.test(view.borderColor) &&
        view.radius === "10px", key + " view trigger " + JSON.stringify(view));
      assert(view.width >= 44 && view.height >= 44, key + " view target " + JSON.stringify(view));
    } else {
      assert.deepEqual(styles.viewSeg.map(b => b.view), ["all", "alert"], key);
      assert.deepEqual(styles.viewSeg.map(b => b.label), ["全部持仓", "需处理"], key);
      assert.deepEqual(styles.viewSeg.map(b => b.pressed), ["true", "false"], key);
      assert(styles.viewSeg.every(b => b.width > 0 && b.height >= 30), key + " view seg " + JSON.stringify(styles.viewSeg));
    }
    assert.deepEqual(styles.viewOptions.map(o => o.view), ["all", "alert"], key);
    assert.deepEqual(styles.viewOptions.map(o => o.label), ["全部持仓", "需处理"], key);
    assert.deepEqual(styles.viewOptions.map(o => o.selected), ["true", "false"], key);
    assert(styles.viewOptions.every(o => /^\d+$/.test(o.count)),
      key + " view counts " + JSON.stringify(styles.viewOptions));
    assert(styles.result.hidden && styles.result.display === "none" && styles.result.text === "",
      key + " result " + JSON.stringify(styles.result));
    assert(styles.meta.text === "本币" && styles.meta.title === "金额按本币显示",
      key + " meta " + JSON.stringify(styles.meta));
    if (width >= 1024) assert(styles.table.toolsDeadRight <= 200,
      key + " tools dead right " + styles.table.toolsDeadRight);
    if (styles.heatHeight) {
      assert(styles.heatRadius >= 4 && styles.heatRadius <= 6 && styles.heatRadius < styles.heatHeight / 2, key);
      assert(styles.heatHeight >= (width < 1024 ? 32 : 24), key);
    }
    if (width <= 900) {
      assert(await page.locator("#book-view-trigger").evaluate(el => el.offsetHeight >= 44 && el.offsetWidth >= 44), key);
    } else {
      assert(await price.locator("button").evaluate(el => el.offsetHeight >= 44 && el.offsetWidth >= 44), key);
    }
    assert.equal(styles.chip, "6px", key);
    assert(parseFloat(styles.inset) >= 8 && parseFloat(styles.end) >= 8, key);
    assert.equal(styles.align, "right", key);
    assert.match(styles.font, /mono/i, key);
    assert.equal(styles.digits, "tabular-nums", key);
    assert.match(await price.getAttribute("aria-sort"), /^(ascending|descending)$/, key);
    if (width <= 900) assert(styles.overflow <= 1, key);
  }
}

// Sample the browser's composite, including the dot texture. Keep layout intact
// and run after the last tab so the probe cannot affect timing or captures.
async function checkCanvas(page, key, colorScheme, tab) {
  // Hide ink without collapsing layout or hiding the light attached to the number.
  const mask = await page.addStyleTag({ content: `
    /* WebKit paints a native scroll indicator even with scrollbar-width: none. */
    html, .panel.active { overflow: hidden !important; }
    body *, body *::before, body *::after { visibility: hidden !important; }
    #panel-hero.active #hero-pnl::before { visibility: visible !important; }
  ` });
  const png = await page.screenshot({ animations: "disabled" });
  await mask.evaluate(el => el.remove());
  const stats = await page.evaluate(async data => {
    const image = new Image();
    image.src = "data:image/png;base64," + data;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = image.width;
    canvas.height = image.height;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(image, 0, 0);
    const pixels = ctx.getImageData(0, 0, image.width, image.height).data;
    function luminance(rgb) {
      const [r, g, b] = rgb.map(c => c / 255).map(c =>
        c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4);
      return .2126 * r + .7152 * g + .0722 * b;
    }
    const probe = document.createElement("span");
    document.querySelector("main").append(probe);
    function rgb(token) {
      probe.style.color = "var(--" + token + ")";
      return getComputedStyle(probe).color.match(/[\d.]+/g).map(Number);
    }
    const base = rgb("bg");
    const paper = luminance(base);
    const baseChroma = Math.max(...base) - Math.min(...base);
    const hues = new Set();
    let low = 1, high = 0, peak = 0, tinted = 0, maxTile = 0, changed = 0;
    const { width, height } = image;
    // Cache repeated RGB values on the flat paper. Include partial edge tiles.
    const colors = new Map();
    for (let top = 0; top < height; top += 64) {
      for (let left = 0; left < width; left += 64) {
        const bottom = Math.min(top + 64, height), right = Math.min(left + 64, width);
        let count = 0;
        for (let y = top; y < bottom; y++) {
          for (let x = left; x < right; x++) {
            const i = 4 * (y * width + x);
            const r = pixels[i], g = pixels[i + 1], b = pixels[i + 2];
            const id = (r << 16) | (g << 8) | b;
            if (!colors.has(id)) {
              const l = luminance([r, g, b]);
              low = Math.min(low, l);
              high = Math.max(high, l);
              const max = Math.max(r, g, b), c = max - Math.min(r, g, b);
              peak = Math.max(peak, c);
              if (c) {
                const h = max === r ? (g - b) / c : max === g ? 2 + (b - r) / c : 4 + (r - g) / c;
                hues.add((360 + h * 60) % 360);
              }
              colors.set(id, c > baseChroma + 4);
            }
            if (colors.get(id)) count++;
            if (r !== base[0] || g !== base[1] || b !== base[2]) changed++;
          }
        }
        tinted += count;
        maxTile = Math.max(maxTile, count / ((bottom - top) * (right - left)));
      }
    }
    const angles = [...hues].sort((a, b) => a - b);
    let gap = 360 + angles[0] - angles.at(-1);
    for (let i = 1; i < angles.length; i++) gap = Math.max(gap, angles[i] - angles[i - 1]);
    const focus = document.querySelector("#panel-hero.active #hero-pnl");
    const layers = css => (css.backgroundImage.match(/gradient\(|url\(/g) || []).length;
    const field = layers(getComputedStyle(document.body));
    const glow = focus ? layers(getComputedStyle(focus, "::before")) : 0;
    let blocks = field + glow;
    for (const node of document.querySelectorAll("main, .panel.active, .panel.active > :is(.section-group,.book-group,.overview-command), .panel.active .card")) {
      const rect = node.getBoundingClientRect();
      if (!rect.height || rect.top >= innerHeight || rect.bottom <= 0) continue;
      const css = getComputedStyle(node);
      blocks += layers(css) + Number(css.backgroundColor !== "rgba(0, 0, 0, 0)");
    }
    const report = {};
    for (const token of ["text-primary", "text-secondary", "text-tertiary", "accent",
      "positive", "negative", "warning", "neutral"]) {
      const ink = luminance(rgb(token));
      report[token] = Math.max(1, (ink + .05) / (high + .05), (low + .05) / (ink + .05));
    }
    // G-7: Each tab carries 1-2 neutral opaque carrying surfaces (>= 8% viewport,
    // lightness delta >= 3% vs canvas, chroma <= 10, single 1px hairline, no shadow/gradient).
    const hslL = c => (Math.max(...c) + Math.min(...c)) / 510;
    const baseL = hslL(base);
    const panelEl = document.querySelector(".panel.active");
    const vw = innerWidth * innerHeight;
    const surfaces = [];
    if (panelEl) {
      for (const el of panelEl.querySelectorAll("*")) {
        if (el.matches("svg, svg *, canvas, img, script, style")) continue;
        const rect = el.getBoundingClientRect();
        if (!rect.width || !rect.height) continue;
        const visW = Math.max(0, Math.min(innerWidth, rect.right) - Math.max(0, rect.left));
        const visH = Math.max(0, Math.min(innerHeight, rect.bottom) - Math.max(0, rect.top));
        const areaFrac = (visW * visH) / vw;
        if (areaFrac < 0.08) continue;
        const css = getComputedStyle(el);
        const m = css.backgroundColor.match(/rgba?\(\s*([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\s*\)/);
        if (!m) continue;
        const alpha = m[4] === undefined ? 1 : Number(m[4]);
        if (alpha < 0.99) continue;
        const col = [Number(m[1]), Number(m[2]), Number(m[3])];
        if (col[0] === base[0] && col[1] === base[1] && col[2] === base[2]) continue;
        const chroma = Math.max(...col) - Math.min(...col);
        const deltaL = Math.abs(hslL(col) - baseL);
        const surfLum = luminance(col);
        const minSurfaceContrast = Math.min(...["text-primary", "text-secondary", "text-tertiary",
          "accent", "positive", "negative", "warning", "neutral"].map(token => {
          const ink = luminance(rgb(token));
          return Math.max(1, (ink + .05) / (surfLum + .05), (surfLum + .05) / (ink + .05));
        }));
        const borders = [css.borderTopWidth, css.borderRightWidth, css.borderBottomWidth, css.borderLeftWidth]
          .filter(w => parseFloat(w) > 0);
        surfaces.push({
          id: el.id || el.className || el.tagName.toLowerCase(),
          areaFrac: +areaFrac.toFixed(3),
          rgb: col,
          chroma,
          deltaL: +deltaL.toFixed(4),
          shadow: css.boxShadow,
          gradients: layers(css),
          borders,
          minSurfaceContrast: +minSurfaceContrast.toFixed(2),
        });
      }
    }
    probe.remove();
    const minimum = Math.min(...Object.values(report));
    return { report, minimum, margin: minimum / 4.5 - 1, low, high, paper, changed,
      span: angles.length ? 360 - gap : 0, peak, added: peak - baseChroma,
      tinted: tinted / (width * height), maxTile, blocks, field, glow, surfaces };
  }, png.toString("base64"));
  const light = colorScheme === "light";
  const hero = tab === "hero";
  results[key + "-" + tab + "-canvas"].light = stats;
  const label = key + "-" + tab + JSON.stringify(stats);
  assert.equal(stats.changed > 0, hero, "G-1 " + label);
  assert.deepEqual([stats.field, stats.glow], hero ? [1, 1] : [0, 0], "G-1 " + label);
  assert(stats.span <= 60 && stats.added <= (light ? 8 : 12), "G-2 " + label);
  assert(!light || stats.low >= stats.paper, "G-3 " + label);
  assert(stats.tinted <= .35 && stats.maxTile <= .55, "G-4 " + label);
  assert(stats.minimum >= (light ? 4.5 : 5.18), "G-5 " + label);
  assert(stats.blocks <= 3, "G-6 " + label);
  assert(stats.surfaces.length >= 1 && stats.surfaces.length <= 2, "G-7 count " + label);
  for (const s of stats.surfaces) {
    assert(s.areaFrac >= 0.08, "G-7 area " + label);
    assert(s.deltaL >= 0.03, "G-7 deltaL " + label);
    assert(s.chroma <= 10, "G-7 chroma " + label);
    assert.equal(s.shadow, "none", "G-7 shadow " + label);
    assert.equal(s.gradients, 0, "G-7 gradient " + label);
    assert(s.borders.length === 1 && s.borders[0] === "1px", "G-7 hairline " + label);
    assert(s.minSurfaceContrast >= (light ? 4.5 : 5.18), "G-7 contrast " + label);
  }
}

async function checkCanvasFallbacks(page, key, colorScheme) {
  await clickTab(page, "hero");
  await waitForTab(page, "hero");
  const session = await page.context().newCDPSession(page);
  for (const [name, value] of [["prefers-reduced-transparency", "reduce"],
    ["prefers-contrast", "more"], ["forced-colors", "active"], ["print", ""]]) {
    await session.send("Emulation.setEmulatedMedia", { media: name === "print" ? "print" : "screen",
      features: [{ name: "prefers-color-scheme", value: colorScheme },
        ...(value ? [{ name, value }] : [])] });
    assert.deepEqual(await page.evaluate(query => [matchMedia(query).matches,
      getComputedStyle(document.body).backgroundImage,
      getComputedStyle(document.querySelector("#hero-pnl"), "::before").content],
    value ? "(" + name + ": " + value + ")" : name), [true, "none", "none"], key + name);
  }
}

async function capture(browser, base, width, height, colorScheme, phase) {
  const page = await browser.newPage({ viewport: { width, height }, colorScheme,
    hasTouch: width < 1024, reducedMotion: "reduce" });
  const key = [phase, browser.browserType().name(), width, colorScheme].join("-");
  await stubLiveOrigin(page);
  await page.addInitScript(() => {
    window.vitals = { cls: 0, longTasks: 0 };
    for (const type of ["largest-contentful-paint", "layout-shift", "longtask"]) {
      if (!PerformanceObserver.supportedEntryTypes.includes(type)) continue;
      new PerformanceObserver(list => {
        for (const entry of list.getEntries()) {
          if (type === "largest-contentful-paint") window.vitals.lcp = entry.startTime;
          if (type === "layout-shift" && !entry.hadRecentInput) window.vitals.cls += entry.value;
          if (type === "longtask") window.vitals.longTasks++;
        }
      }).observe({ type, buffered: true });
    }
  });
  await page.goto(base);
  await waitForData(page);
  for (const tab of ["hero", "drill", "risk", "market", "plan", "reflect"]) {
    const start = Date.now();
    if (tab !== "hero") {
      await clickTab(page, tab);
      await waitForTab(page, tab);
    }
    const readyMs = Date.now() - start;
    if (phase === "after") {
      const panel = page.locator("#panel-" + tab);
      assert.equal(await panel.locator(".card").count(), tab === "hero" ? 2 : 0, key);
      assert.equal(await panel.locator(".book-group").count(), tab === "drill" ? 1 : 0, key);
      if (tab === "hero") {
        assert.equal(await panel.locator(".card:is(.hero-deck,.latest-brief-card)").count(), 2, key);
        const deltas = page.locator("#hero-rail .hero-rail-d");
        assert.equal(await deltas.count(), 2);
        if (phase === "before") {
          assert(await deltas.evaluateAll(rows => rows.every(el =>
            el.scrollWidth <= el.clientWidth + 1)), key + " exposure change overflow");
        }
      }
      if (tab === "market") {
        for (const id of ["catalysts-list", "infl-feed", "news-digest"]) {
          assert.equal(await page.locator("#" + id).evaluate(el => getComputedStyle(el).maxHeight), "none");
        }
      }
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
    const canvas = await page.locator("#panel-" + tab).evaluate(panel => {
      const visible = selector => [...panel.querySelectorAll(selector)].filter(el => el.offsetWidth && el.offsetHeight);
      const rect = el => el.getBoundingClientRect();
      const headings = visible(".overview-card-kicker, .book-group h3, .section-group h3");
      const lead = rect(headings[0]);
      const bounds = rect(panel);
      const checked = visible(":scope > .section-group, :scope > .book-group, .reading-section, .hero-deck, .latest-brief-card");
      const clipped = [...checked, ...headings].filter(el => {
        const r = rect(el);
        return r.left < Math.max(0, bounds.left) - 1 || r.right > Math.min(innerWidth, bounds.right) + 1 ||
          el.scrollWidth > el.clientWidth + 1;
      }).map(el => el.id || el.className || el.innerText.slice(0, 20));
      return {
        x: lead.left, topGap: lead.top - document.querySelector(".topbar").getBoundingClientRect().bottom,
        overflow: panel.scrollWidth - panel.clientWidth, clipped,
        columns: visible("#book-table .book-row:first-child .ticker, #book-heat-block .sub-block-head, #book-heat .bh-tk")
          .map(el => rect(el).left),
      };
    });
    results[key + "-" + tab + "-canvas"] = canvas;
    // Sample the first viewport before the scroll test moves it by 300px.
    if (phase === "after") await checkCanvas(page, key, colorScheme, tab);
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
      await page.locator("#site-menu .site-menu-btn").click();
      await shot("-menu");
      if (phase === "after" && width < 1280) {
        const menu = await page.evaluate(() => {
          const el = selector => document.querySelector(selector);
          const panel = el("#site-menu-panel");
          const trigger = el("#site-menu .site-menu-btn").getBoundingClientRect();
          const box = panel.getBoundingClientRect();
          const pnl = el("#hero-pnl")?.getBoundingClientRect();
          const items = [...panel.querySelectorAll("a")];
          const tabsBottom = el(".tabs").getBoundingClientRect().bottom;
          const gap = box.top - trigger.bottom;
          return {
            tabs: getComputedStyle(el(".tabs")).visibility,
            blur: getComputedStyle(panel).backdropFilter,
            fills: [panel, ...items]
              .map(node => getComputedStyle(node).backgroundColor),
            triggerFill: getComputedStyle(el("#site-menu .site-menu-btn")).backgroundColor,
            triggerBorder: getComputedStyle(el("#site-menu .site-menu-btn")).borderTopColor,
            gap,
            coversTabs: box.top < tabsBottom && box.top >= trigger.bottom + 4,
            aligned: Math.abs(box.right - trigger.right) <= 1,
            clearsHeroPnl: !pnl || !pnl.width || box.left >= pnl.right || box.bottom <= pnl.top || box.top >= pnl.bottom,
            fits: gap >= 4 && gap <= 12 && box.left >= 0 && box.right <= innerWidth + 1 &&
              box.bottom <= innerHeight &&
              panel.scrollWidth <= panel.clientWidth && panel.scrollHeight <= panel.clientHeight,
            targets: items.filter(node => node.offsetWidth >= 44 && node.offsetHeight >= 44).length,
          };
        });
        results[key + "-" + tab + "-menu"] = menu;
        assert.deepEqual(await layout(), closed);
        assert.equal(menu.tabs, "visible");
        assert.notEqual(menu.blur, "none");
        assert(menu.fills.slice(1).every(fill => fill === "rgba(0, 0, 0, 0)"), JSON.stringify(menu));
        assert.notEqual(menu.triggerFill, "rgba(0, 0, 0, 0)", JSON.stringify(menu));
        assert.notEqual(menu.triggerBorder, "rgba(0, 0, 0, 0)", JSON.stringify(menu));
        assert(menu.aligned && menu.coversTabs && menu.clearsHeroPnl && menu.fits && menu.targets === 4,
          JSON.stringify(menu));
      }
      await page.keyboard.press("Escape");
      await page.locator("#site-menu-panel").waitFor({ state: "hidden" });
    }
    const metrics = await page.evaluate(tab => {
      const el = selector => document.querySelector(selector);
      const header = el(".topbar");
      const tabs = getComputedStyle(el(".tabs"));
      const panel = el("#panel-" + tab);
      const heat = el("#book-heat");
      const scroller = innerWidth < 1024 ? panel : document.scrollingElement;
      // Record computed values for each view, theme, width and engine.
      const variants = (selector, read) => [...new Set([...panel.querySelectorAll(selector)]
        .filter(node => node.offsetWidth).map(node => read(getComputedStyle(node), node)))];
      const leadTitle = ":is(#book-card, #guardrail-card, #macro-card, #curve-card) > .card-head h3, #watch-levels-card > h3";
      const roles = {
        heading: variants(`:is(.section-group,.book-group,.hero-section,.card) h3:not(${leadTitle})`, s => s.fontSize),
        leadTitle: variants(leadTitle, s => s.fontSize),
        chip: variants(".infl-chip,.infl-tag,.infl-who,.tier,.outcome,.mkt-chip,.tr-chip,.dbt-lbl,.bear-lbl",
          s => [s.fontSize, s.borderRadius, s.borderTopWidth].join("/")),
        filter: variants(".filter-tab", (s, node) =>
          [node.offsetHeight, node.offsetHeight - parseFloat(s.borderTopWidth) - parseFloat(s.borderBottomWidth),
            s.fontSize, s.borderRadius].join("/")),
        dot: variants(".risk-alert .icon", s => s.width + "/" + s.height),
        muted: variants(".muted", s => s.color),
      };
      scroller.scrollTop = 300;
      return {
        ...window.vitals, roles,
        contentHeight: panel.scrollHeight,
        resources: performance.getEntriesByType("resource").length,
        bytes: performance.getEntriesByType("resource").reduce((n, r) => n + r.transferSize, 0),
        blurFraction: header.offsetHeight * header.offsetWidth / (innerHeight * innerWidth),
        restingLoops: document.getAnimations().filter(a =>
          a.effect?.getTiming().iterations === Infinity &&
          !a.effect.target?.matches(".skeleton, .refresh-btn.is-loading .ic")).length,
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
          .filter(e => {
            if (!e.offsetWidth) return false;
            if (innerWidth >= 1024) return false;
            if (e.offsetHeight >= 44 && e.offsetWidth >= 44) return false;
            const r = e.getBoundingClientRect();
            const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
            const owns = (dx, dy) => {
              const hit = document.elementFromPoint(cx + dx, cy + dy);
              return hit === e || e.contains(hit);
            };
            let u = 0, d = 0, l = 0, ri = 0;
            while (u < 60 && owns(0, -u - 1)) u++;
            while (d < 60 && owns(0, d + 1)) d++;
            while (l < 60 && owns(-l - 1, 0)) l++;
            while (ri < 60 && owns(ri + 1, 0)) ri++;
            return (l + ri + 1) < 44 || (u + d + 1) < 44;
          }).map(e => e.className),
        desktop44: innerWidth >= 1024
          ? [...document.querySelectorAll(".tab-btn, #refresh-btn, .site-menu-btn")]
              .filter(e => e.offsetWidth && e.offsetHeight >= 44).map(e => e.className)
          : [],
        heatOverflow: heat ? heat.scrollWidth - heat.parentElement.clientWidth : 0,
        heatWrapped: heat ? [...heat.querySelectorAll(".bh-row:not(.bh-head) .bh-v")]
          .filter(e => e.offsetWidth && (e.offsetHeight > 34 || e.scrollWidth > e.clientWidth + 1))
          .map(e => `${e.textContent.trim()}(${e.offsetHeight}px)`) : [],
        days: heat?.querySelector(".bh-head") ?
          [...heat.querySelectorAll(".bh-head .bh-c")].filter(e => e.offsetWidth).length : null,
        leaked: /signed_residual_ci|hit_rate_ci|generation [a-f0-9]{12}|packet \d{4}-|¥¥/.test(panel.innerText),
      };
    }, tab);
    results[key + "-" + tab] = { ...metrics, readyMs };
    if (canvas.light) results[key + "-" + tab].canvasContrast = canvas.light.report;
    if (width <= 430 && metrics.contentHeight >= 2000) {
      for (const fraction of [0.5, 1]) {
        await page.locator(".panel.active").evaluate((panel, pos) => {
          panel.scrollTop = (panel.scrollHeight - panel.clientHeight) * pos;
        }, fraction);
        await shot(fraction === 1 ? "-end" : "-middle");
      }
    }
    await shot("-scroll");
    if (tab === "drill") await holdings(page, key, width, phase === "after");
    if (tab === "drill" && metrics.days) {
      await page.locator("#book-heat").scrollIntoViewIfNeeded();
      await shot("-heat");
    }
    canvas.bottomGap = await page.locator("#panel-" + tab).evaluate(panel => {
      const scroller = innerWidth < 1024 ? panel : document.scrollingElement;
      scroller.scrollTo({ top: scroller.scrollHeight, behavior: "instant" });
      const items = [...panel.children].filter(el => el.offsetHeight > 1);
      return innerHeight - Math.max(...items.map(el => el.getBoundingClientRect().bottom));
    });
    await page.evaluate(() => {
      document.scrollingElement.scrollTop = 0;
      document.querySelector(".panel.active").scrollTop = 0;
    });
    if (tab === "hero") {
    const countNumbers = await page.evaluate(() => {
      const panel = document.getElementById("panel-hero");
      const count = (root, firstScreenOnly) => {
        let total = 0;
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        while (walker.nextNode()) {
          const node = walker.currentNode;
          const el = node.parentElement;
          if (!el || !el.offsetWidth || !el.getClientRects().length) continue;
          if (el.closest("details:not([open])") && !el.closest("summary")) continue;
          if (firstScreenOnly) {
            const rect = el.getBoundingClientRect();
            if (rect.bottom <= 0 || rect.top >= innerHeight) continue;
          }
          total += (node.nodeValue.match(/\d[\d,.]*/g) || []).length;
        }
        return total;
      };
      const rail = document.getElementById("hero-rail");
      return {
        viewport: count(panel, true),
        heroDeck: count(panel.querySelector(".hero-deck"), false),
        rail: count(rail, false),
      };
    });
    results[key + "-hero-numbers"] = countNumbers;
    if (tab === "hero" && phase === "after") {
      assert(countNumbers.rail <= 2,
        `${key} compact rail still paints ${countNumbers.rail} numbers`);
      await page.locator("#hero-rail summary").scrollIntoViewIfNeeded();
      const closed = await page.evaluate(() => {
        const fold = document.querySelector("#hero-rail details");
        const summary = fold.querySelector("summary");
        return {
          top: summary.getBoundingClientRect().top,
          summaryHeight: summary.getBoundingClientRect().height,
          height: fold.getBoundingClientRect().height,
          open: fold.open,
        };
      });
      assert.equal(closed.open, false, `${key} rail starts collapsed`);
      assert(closed.summaryHeight >= 44, `${key} rail summary target ${closed.summaryHeight}px`);
      await page.locator("#hero-rail summary").click();
      await page.evaluate(() => new Promise(resolve =>
        requestAnimationFrame(() => requestAnimationFrame(resolve))));
      const expanded = await page.evaluate(() => {
        const fold = document.querySelector("#hero-rail details");
        const summary = fold.querySelector("summary");
        const grid = fold.querySelector(".hero-rail-grid");
        let numbers = 0;
        const walker = document.createTreeWalker(
          document.getElementById("hero-rail"), NodeFilter.SHOW_TEXT);
        while (walker.nextNode()) {
          const node = walker.currentNode;
          const el = node.parentElement;
          if (!el || !el.offsetWidth || !el.getClientRects().length) continue;
          if (el.closest("details:not([open])") && !el.closest("summary")) continue;
          numbers += (node.nodeValue.match(/\d[\d,.]*/g) || []).length;
        }
        return {
          open: fold.open,
          top: summary.getBoundingClientRect().top,
          height: fold.getBoundingClientRect().height,
          cells: [...grid.querySelectorAll(".hero-rail-cell")]
            .filter(cell => cell.offsetWidth).length,
          clipped: [...grid.querySelectorAll(".hero-rail-d, .hero-rail-cell, .rc-cap")]
            .filter(el => el.offsetWidth && el.scrollWidth > el.clientWidth + 1)
            .map(el => el.textContent.trim().slice(0, 40)),
          numbers,
          overflow: document.documentElement.scrollWidth - innerWidth,
        };
      });
      results[key + "-hero-expanded"] = {
        closed,
        expanded,
        deltaNumbers: expanded.numbers - countNumbers.rail,
      };
      if ([375, 390, 1440].includes(width)) {
        await page.screenshot({
          path: out + "/" + key + "-hero-expanded.png", animations: "disabled",
        });
      }
      assert(expanded.open && expanded.cells === 4, `${key} rail did not expand`);
      assert.deepEqual(expanded.clipped, [], `${key} expanded rail truncates a cell`);
      assert(expanded.height > closed.height, `${key} rail did not grow`);
      assert(Math.abs(expanded.top - closed.top) <= 1, `${key} rail summary moved on expand`);
      assert(expanded.overflow <= 1, `${key} expanded rail overflows`);
      assert(expanded.numbers > countNumbers.rail + 8,
        `${key} expanded rail kept too few numbers`);
      await page.locator("#hero-rail summary").click();
      await page.evaluate(() => new Promise(resolve =>
        requestAnimationFrame(() => requestAnimationFrame(resolve))));
      assert(await page.locator("#hero-rail details").evaluate(fold => !fold.open),
        `${key} rail did not close`);
      await page.evaluate(() => {
        document.scrollingElement.scrollTop = 0;
        document.querySelector(".panel.active").scrollTop = 0;
      });
    }
    }
    if (phase === "before") continue;
    if (["risk", "market", "plan", "reflect"].includes(tab)) {
      const groups = page.locator("#panel-" + tab + " .section-group");
      assert.equal(await groups.count(), {risk: 3, market: 3, plan: 3, reflect: 5}[tab], key);
      assert(await groups.evaluateAll(nodes => {
        const direct = nodes.filter(node => node.parentElement.matches(".panel"));
        return nodes.every(node => {
          const css = getComputedStyle(node);
          const idx = direct.indexOf(node);
          const isLead = idx === 0;
          const topSibling = idx > 0;
          const railOk = isLead
            ? getComputedStyle(node, "::before").width === "2px"
            : getComputedStyle(node, "::before").content === "none";
          return !node.parentElement.closest(".section-group") && parseFloat(css.paddingInlineStart) > 0 &&
            css.paddingInlineStart === css.paddingInlineEnd && css.borderRadius === "0px" &&
            css.borderTopWidth === (topSibling ? "1px" : "0px") && css.boxShadow === "none" &&
            css.backgroundColor === "rgba(0, 0, 0, 0)" && railOk;
        });
      }), key + " " + tab);
    }
    if (["market", "plan", "reflect"].includes(tab)) {
      assert(await page.evaluate(tab => {
        const target = document.querySelector({
          market: "#peer-div-list", plan: "#plan-timeline", reflect: "#trace-list",
        }[tab]).closest(".sub-block, #decision-traces-card, .section-group");
        const saved = [DATA.peer_divergence, DATA.decision_trail, DATA.recent_decisions];
        try {
          DATA.peer_divergence = { items: [] };
          DATA.decision_trail = { ...DATA.decision_trail, plan_timeline: [], decision_traces: [] };
          DATA.recent_decisions = [];
          target.style.display = "";
          refreshTab(tab);
          return target.style.display === "none";
        } finally {
          [DATA.peer_divergence, DATA.decision_trail, DATA.recent_decisions] = saved;
          refreshTab(tab);
        }
      }, tab), key + " empty " + tab);
    }
    if (tab === "hero") assert.equal(await page.locator('script[src*="echarts.min"]').count(), 0);
    try {
      const origin = results[key + "-hero-canvas"].x;
      assert(Math.abs(canvas.x - origin) <= 1 && canvas.columns.every(x => Math.abs(x - origin) <= 1),
        JSON.stringify(canvas) + " expected x " + origin);
      assert(canvas.topGap >= -1 && canvas.bottomGap >= -1 && canvas.overflow <= 1, JSON.stringify(canvas));
      assert.deepEqual(canvas.clipped, []);
      assert.equal(metrics.bar, colorScheme === "light" ? "rgba(237, 243, 251, 0.92)" : "rgba(6, 11, 20, 0.88)");
      assert(metrics.blurFraction <= effects.maxRestingBlurViewportFraction, key);
      assert(metrics.restingLoops <= effects.maxRestingLoops, key);
      assert.equal(metrics.tabs, "rgba(0, 0, 0, 0)");
      assert.equal(metrics.shadow, "none");
      assert.equal(metrics.overflow, 0);
      assert.deepEqual(metrics.small, []);
      for (const [role, expected] of Object.entries({
        chip: "12px/6px/0px", dot: "7px/7px", heading: "17px",
        leadTitle: width >= 1024 ? "21px" : "17px", filter: "44/30/13px/6px",
      })) {
        const values = metrics.roles[role];
        assert(values.every(value => value === expected), key + " " + tab + " " + role + " " + values);
      }
      assert.deepEqual(metrics.desktop44, []);
      assert.equal(metrics.leaked, false);
      assert(metrics.methodsVisible);
      if (width <= 430) {
        assert.deepEqual(metrics.wideTables, []);
        const folds = page.locator(".panel.active .reading-fold:not(#changes, #daily-detail, #returns-detail)");
        await folds.evaluateAll(items => items.forEach(item => { item.open = true; }));
        const clipped = await page.locator(".panel.active :is(.ledger-mini-table, .add-table, #quant-table, #t0-table, .tr-row summary)")
          .evaluateAll(nodes => nodes.filter(el => el.offsetWidth &&
            (el.clientWidth < 40 || el.scrollWidth > el.clientWidth + 1 ||
             el.getBoundingClientRect().right > innerWidth)).map(el => el.id || el.className));
        assert.deepEqual(clipped, []);
        await folds.evaluateAll(items => items.forEach(item => { item.open = false; }));
      }
      if (tab === "risk" && metrics.riskWidth != null) assert(metrics.riskWidth >= 200);
      if (width < 1024) assert(metrics.height <= 92 && metrics.overlap <= 1);
      if (tab === "drill" && width <= 430) {
        assert(metrics.days > 0 && metrics.days <= 5);
        assert(metrics.heatOverflow <= 1);
        assert.deepEqual(metrics.heatWrapped, [], key + " heat summary wrapped: " + JSON.stringify(metrics.heatWrapped));
      }
    } catch (error) {
      failures.push([key, tab, error.message, metrics]);
    }
  }
  if (phase === "after" && browser.browserType() === chromium) await checkCanvasFallbacks(page, key, colorScheme);
  await page.close();
}

async function loadingStates(browser, base) {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const prefix = out + "/" + browser.browserType().name();
  await stubLiveOrigin(page);
  let release;
  const hold = new Promise(resolve => { release = resolve; });
  await page.route("**/overview.json*", async route => {
    await hold;
    await route.fulfill({ status: 503, body: "" });
  });
  await page.goto(base, { waitUntil: "domcontentloaded" });
  await page.locator("#panel-hero .skeleton").waitFor();
  await page.emulateMedia({ reducedMotion: "reduce" });
  const skeleton = page.locator("#panel-hero .skeleton");
  assert(await skeleton.evaluate(el => {
    const box = el.firstElementChild.getBoundingClientRect();
    return box.left > 0 && box.right < innerWidth &&
      getComputedStyle(el).animationName === "none" &&
      getComputedStyle(el.parentElement, "::before").height === "2px" &&
      getComputedStyle(el.parentElement, "::before").animationName === "none" &&
      getComputedStyle(document.querySelector(".status-dot")).animationName === "none" &&
      document.querySelector("#last-updated").offsetWidth <= 1 &&
      [...el.children].every(row => parseFloat(getComputedStyle(row).borderRadius) >= 6);
  }));
  await page.screenshot({ path: prefix + "-loading.png" });
  release();
  await page.locator("#load-notice button").waitFor();
  assert.equal(await page.locator(".panel[aria-busy=true]").count(), 0);
  await page.screenshot({ path: prefix + "-failed.png" });
  await page.unroute("**/overview.json*");
  await page.locator("#load-notice button").click();
  await waitForData(page);
  const prior = await page.locator("#hero-pnl").innerText();
  let finish;
  const delay = new Promise(resolve => { finish = resolve; });
  await page.route("**/overview.json*", async route => {
    await delay;
    await route.fulfill({ status: 503, body: "" });
  });
  const feedback = await page.evaluate(() => {
    const button = document.querySelector("#refresh-btn");
    const start = performance.now();
    button.click();
    return button.disabled && button.getAttribute("aria-busy") === "true" && performance.now() - start <= 100;
  });
  assert(feedback);
  assert(await skeleton.isHidden());
  assert.equal(await page.locator("#panel-hero .overview-command").evaluate(el =>
    getComputedStyle(el).opacity), "1");
  await page.screenshot({ path: prefix + "-refresh.png" });
  finish();
  await page.locator("#load-notice button").waitFor();
  assert.equal(await page.locator("#hero-pnl").innerText(), prior);
  assert(await page.locator("#refresh-btn").isEnabled());
  await page.close();
}

// Compare the same published generation over gzip. Keep the network and
// CPU trials separate, so a late response does not look like render time.
async function constrained(browser, phase) {
  const server = serveWorkspace(phase === "before" ? process.env.BASELINE_SITE : undefined, true, true);
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, hasTouch: true });
  try {
    await stubLiveOrigin(page);
    await page.addInitScript(() => {
      window.lcp = 0;
      new PerformanceObserver(list => {
        window.lcp = list.getEntries().at(-1).startTime;
      }).observe({ type: "largest-contentful-paint", buffered: true });
    });
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Network.enable");
    await cdp.send("Network.emulateNetworkConditions", {
      offline: false, latency: 300, downloadThroughput: 200000, uploadThroughput: 100000,
    });
    const base = "http://127.0.0.1:" + server.address().port + "/";
    await page.goto(base, { waitUntil: "commit" });
    if (phase === "after") await page.locator("#panel-hero .skeleton").waitFor();
    await page.screenshot({ path: out + "/" + phase + "-slow.png" });
    await page.waitForLoadState("domcontentloaded");
    await waitForData(page);
    await page.waitForTimeout(400);
    const report = await page.evaluate(() => {
      const entries = performance.getEntriesByType("resource");
      return { lcp: window.lcp, requests: entries.length,
        bytes: entries.reduce((sum, e) => sum + e.transferSize, 0), cpu4x: {} };
    });
    await cdp.send("Network.emulateNetworkConditions", {
      offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1,
    });
    await cdp.send("Emulation.setCPUThrottlingRate", { rate: 4 });
    for (const tab of ["drill", "risk", "market", "plan", "reflect"]) {
      const start = Date.now();
      await clickTab(page, tab);
      await waitForTab(page, tab);
      report.cpu4x[tab] = Date.now() - start;
    }
    await page.waitForTimeout(500);
    report.allBytes = await page.evaluate(() =>
      performance.getEntriesByType("resource").reduce((sum, e) => sum + e.transferSize, 0));
    fs.writeFileSync(out + "/" + phase + "-constrained.json", JSON.stringify(report, null, 2));
  } finally {
    await page.close();
    server.close();
  }
}

async function main() {
  fs.mkdirSync(out, { recursive: true });
  for (const phase of process.env.BASELINE_SITE ? ["before", "after"] : ["after"]) {
    const server = serveWorkspace(phase === "before" ? process.env.BASELINE_SITE : undefined, false, true);
    await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
    try {
      for (const engine of [chromium, webkit]) {
        const browser = await engine.launch();
        try {
          if (engine === chromium) await constrained(browser, phase);
          if (phase === "after") await loadingStates(browser, "http://127.0.0.1:" + server.address().port + "/");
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
