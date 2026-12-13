  // =========================================================
  // Tab switching
  // =========================================================
  // Tab order follows the button order in the tablist.
  const TAB_ORDER = Array.from(document.querySelectorAll(".tab-btn")).map(b => b.dataset.tab);

  const pager = document.getElementById("pager");
  const PANELS = Array.from(document.querySelectorAll(".panel"));
  const DESKTOP_MQ = window.matchMedia("(min-width: 1024px)");
  // Safari/WebKit can synchronously stall when ECharts canvases are initialized
  // inside Reflect's desktop multi-column formatting context. Mark WebKit once;
  // CSS applies a Reflect-only ordinary-flow fallback at the desktop breakpoint.
  // Chromium keeps the balanced masonry layout, and mobile pager geometry is
  // untouched because the fallback lives inside the desktop media query.
  const WEBKIT = /AppleWebKit/i.test(navigator.userAgent || "") &&
    /Apple/i.test(navigator.vendor || "");
  document.documentElement.classList.toggle("is-webkit", WEBKIT);
  // The CSS breakpoint is the source of truth; matchMedia avoids a forced style
  // calculation after setActiveButton() has just changed panel classes.
  const pagerLive = () => !!pager && !DESKTOP_MQ.matches;

  // Respect OS-level reduced-motion: swap every smooth scroll for an instant one.
  const REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const SCROLL_BEHAVIOR = REDUCED_MOTION ? "auto" : "smooth";

  // Detail-tab desk rail: collapsed is the default at every breakpoint, with
  // the user's explicit disclosure choice persisted. Hero hides it because the
  // command center already promotes the same canonical KPIs.
  const DESK_RAIL_KEY = "clawock:desk-rail";
  const deskRail = document.getElementById("desk-rail");
  const deskRailToggle = document.getElementById("desk-rail-toggle");
  const deskRailExpanded = document.getElementById("desk-rail-expanded");
  function setDeskRailExpanded(open, persist = false) {
    if (!deskRail || !deskRailToggle || !deskRailExpanded) return;
    deskRail.classList.toggle("is-collapsed", !open);
    deskRailToggle.setAttribute("aria-expanded", open ? "true" : "false");
    if (!open && deskRailExpanded.contains(document.activeElement)) deskRailToggle.focus();
    deskRailExpanded.inert = !open;
    deskRailExpanded.hidden = !open;
    if (persist) {
      try { localStorage.setItem(DESK_RAIL_KEY, open ? "open" : "closed"); } catch (e) {}
    }
  }
  function setDeskRailTab(t) {
    if (deskRail) deskRail.classList.toggle("is-overview", t === TAB_ORDER[0]);
  }
  let deskRailOpen = false;
  try { deskRailOpen = localStorage.getItem(DESK_RAIL_KEY) === "open"; } catch (e) {}
  setDeskRailExpanded(deskRailOpen);
  if (deskRailToggle) {
    deskRailToggle.addEventListener("click", () =>
      setDeskRailExpanded(deskRailToggle.getAttribute("aria-expanded") !== "true", true));
  }

  // A desktop tab switch swaps the whole view in place; the arriving panel's
  // blocks fade in in turn (`.panel.is-entering`, dashboard.css ④). Not on the
  // phone pager, where the finger already moves the page, and not before the
  // first data: that paint has its own entrance.
  let enteringTimer = 0;
  function markPanelEntering(panel) {
    if (!DATA || pagerLive()) return;
    clearTimeout(enteringTimer);
    PANELS.forEach(p => p.classList.remove("is-entering"));
    panel.classList.add("is-entering");
    // Count from the first frame the panel is actually painted in: rendering
    // a detail tab can hold the main thread for longer than the entrance
    // lasts, and a timer started here would take the class away before the
    // animation had shown a frame.
    requestAnimationFrame(() => {
      clearTimeout(enteringTimer);
      enteringTimer = setTimeout(() => panel.classList.remove("is-entering"), 700);
    });
  }

  // The lit patch under the pointer on a hovered card (`--mx`/`--my`,
  // dashboard.css `.card:where(:hover)`). One listener, one write per frame.
  if (window.matchMedia("(hover: hover) and (pointer: fine)").matches) {
    let spotFrame = 0, spotEvent = null;
    document.addEventListener("pointermove", e => {
      spotEvent = e;
      if (spotFrame) return;
      spotFrame = requestAnimationFrame(() => {
        spotFrame = 0;
        const card = spotEvent.target.closest?.(".panel.active > .card");
        if (!card) return;
        const r = card.getBoundingClientRect();
        card.style.setProperty("--mx", Math.round(spotEvent.clientX - r.left) + "px");
        card.style.setProperty("--my", Math.round(spotEvent.clientY - r.top) + "px");
      });
    }, { passive: true });
  }

  // Reflect the active tab in the button bar + a11y + desktop CSS. Does NOT move
  // the pager (the scroll position is the source of truth on mobile).
  function setActiveButton(t) {
    if (!TAB_ORDER.includes(t)) return;
    setDeskRailTab(t);
    document.querySelectorAll(".tab-btn").forEach(b => {
      const on = b.dataset.tab === t;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on);
    });
    const activeIndex = TAB_ORDER.indexOf(t);
    PANELS.forEach(p => {
      const panelIndex = TAB_ORDER.indexOf(p.dataset.panel);
      const on = panelIndex === activeIndex;
      if (on && !p.classList.contains("active")) markPanelEntering(p);
      if (!on && p.contains(document.activeElement)) {
        document.querySelector(`.tab-btn[data-tab="${t}"]`)?.focus({ preventScroll: true });
      }
      p.classList.toggle("active", on);
      p.inert = !on;
      p.setAttribute("aria-hidden", String(!on));
    });
    if (DATA) {
      // Activation is the consumer boundary: mapped sidecars load first, then
      // this tab alone renders. Rapid swipes share in-flight fetches and the last
      // visible tab wins, so no hidden panel receives runtime DOM.
      activateTabData(t);
    } else if (t !== TAB_ORDER[0]) {
      // Switched (or deep-linked) before the first projection landed: loadData()
      // paints whichever tab is showing when it finishes, and until then this
      // panel is card chrome with nothing in it. Say it is loading.
      document.querySelector(`.panel[data-panel="${t}"]`)?.setAttribute("aria-busy", "true");
    }
    const btn = document.querySelector(`.tab-btn[data-tab="${t}"]`);
    // Keep the chosen tab inside the strip — but `scrollIntoView` is a layout
    // read, and calling it HERE means calling it one statement after the panel
    // classes and the whole activated tab's DOM were written. That is the
    // classic layout thrash: the browser has to lay the new panel out
    // synchronously, inside the click/scroll handler, before it can answer
    // where the button is. On desktop that synchronous layout is the balanced
    // multi-column panel — the single most expensive layout on the page (~100ms
    // on a throttled profile), and it was paid on every tab switch even though
    // the desktop strip is a full-width nav that never scrolls at all.
    //
    // Ask on the next frame instead, when the layout the browser was going to
    // do anyway is already done, and only when the strip really overflows.
    if (btn && !pagerLive()) requestAnimationFrame(() => {
      const strip = btn.parentElement;
      if (!strip || strip.scrollWidth <= strip.clientWidth + 1) return;
      btn.scrollIntoView({ block: "nearest", inline: "center", behavior: SCROLL_BEHAVIOR });
      syncTabEdges();
    });
    // Deep-link: keep the URL hash in sync (replaceState → no history spam while
    // swiping). Refresh / bookmark / shared link then lands on the same tab
    // instead of always resetting to Hero. Hero itself keeps a clean URL.
    const want = t === TAB_ORDER[0] ? "" : "#" + t;
    if ((location.hash || "") !== want) {
      history.replaceState(null, "", want || location.pathname + location.search);
    }
    clearTimeout(setActiveButton._metaTimer);
    setActiveButton._metaTimer = setTimeout(updatePageMeta, 80);
  }

  // Which page the pager is on, without asking the layout engine.
  //
  // Reading scrollLeft/clientWidth is layout-forcing, and the render loop calls
  // this between renderers — immediately after each one's DOM writes. That
  // read-after-write interleave forced a synchronous layout once per renderer:
  // 162ms of the 1,016ms spent in layout on a mobile startup profile (#442),
  // across two call sites, `renderLandingTab`'s step() and ensureVisibleCharts.
  //
  // It changes only at an explicit navigation or a native-scroll settle. Keeping
  // all DOM/state work out of live touch + momentum frames is more important than
  // reporting the visually dominant page before the browser has committed it.
  let pagerIndex = 0;

  // Paint the mobile nav from the pager's live scroll position. This path only
  // changes the small header controls; panel activation and data rendering stay
  // at scrollend, outside the gesture frames.
  const tabButtons = Array.from(document.querySelectorAll(".tab-btn"));
  const tabStrip = tabButtons[0]?.parentElement;
  const mobileIndicator = tabStrip && document.createElement("span");
  if (mobileIndicator) {
    mobileIndicator.className = "tab-progress-indicator";
    mobileIndicator.setAttribute("aria-hidden", "true");
    tabStrip.append(mobileIndicator);
  }
  let tabCenters = [], pageWidth = 1, stripWidth = 0, stripViewport = 0;
  let navFrame = 0;
  function measureMobileNav() {
    if (!pagerLive() || !tabStrip) return;
    pageWidth = pager.clientWidth || 1;
    tabCenters = tabButtons.map(button => button.offsetLeft + button.offsetWidth / 2);
    stripWidth = tabStrip.scrollWidth;
    stripViewport = tabStrip.clientWidth;
    paintMobileNav();
  }
  function paintMobileNav() {
    if (!pagerLive() || !tabCenters.length) return;
    const progress = Math.max(0, Math.min(TAB_ORDER.length - 1, pager.scrollLeft / pageWidth));
    const lo = Math.floor(progress), hi = Math.min(lo + 1, tabCenters.length - 1);
    const center = tabCenters[lo] + (tabCenters[hi] - tabCenters[lo]) * (progress - lo);
    mobileIndicator.style.transform = `translateX(${center - 11}px)`;
    const nearest = Math.round(progress);
    tabButtons.forEach((button, i) => {
      button.classList.toggle("active", i === nearest);
      button.setAttribute("aria-selected", i === nearest ? "true" : "false");
    });
    // Keep the moving indicator in view as the gesture reaches tabs outside
    // the visible strip, with no second smooth animation trailing the finger.
    if (stripWidth > stripViewport) {
      tabStrip.scrollLeft = Math.max(0, Math.min(stripWidth - stripViewport,
        center - stripViewport / 2));
    }
    syncTabEdges();
  }
  function scheduleMobileNav() {
    if (navFrame) return;
    navFrame = requestAnimationFrame(() => {
      navFrame = 0;
      paintMobileNav();
    });
  }
  function syncTabEdges() {
    if (!tabStrip) return;
    tabStrip.classList.toggle("is-scrolled", tabStrip.scrollLeft > 1);
  }
  if (tabStrip) {
    tabStrip.addEventListener("scroll", syncTabEdges, { passive: true });
    syncTabEdges();
  }

  // A page is not necessarily `index * clientWidth`: fractional CSS pixels,
  // scrollbar geometry and a viewport resize can all make that product differ
  // from the snap point the browser laid out. Read the panel's real position
  // only at navigation/settle boundaries, never in the live scroll loop.
  function pagerPageLeft(index) {
    const panel = PANELS[index];
    if (!pager || !panel) return index * (pager ? pager.clientWidth : 0);
    const pagerBox = pager.getBoundingClientRect();
    const panelBox = panel.getBoundingClientRect();
    return pager.scrollLeft + panelBox.left - pagerBox.left;
  }

  function currentTab() {
    if (pagerLive()) {
      return TAB_ORDER[Math.max(0, Math.min(TAB_ORDER.length - 1, pagerIndex))];
    }
    const active = document.querySelector(".tab-btn.active");
    return active ? active.dataset.tab : TAB_ORDER[0];
  }

  // Native scroll-snap does the gesture, preview, momentum & easing for free.
  // We just drive scrollLeft for button/keyboard nav and read it back for the indicator.
  function goToTab(t, push = true) {
    if (!TAB_ORDER.includes(t)) return false;
    const from = currentTab();
    if (push && from !== t) {
      const want = t === TAB_ORDER[0] ? location.pathname + location.search : "#" + t;
      history.pushState({ tab: t }, "", want);
    }
    const idx = TAB_ORDER.indexOf(t);
    pagerIndex = idx;                          // keep the cache ahead of the scroll
    if (pagerLive()) {
      // A tab click is a frequent direct-selection action, not a gesture to
      // animate. In mobile WebKit, combining a multi-page smooth scroll with
      // mandatory snap can stop on the first intermediate page (Overview →
      // Risk lands on Holdings). Native finger swipes keep their momentum;
      // explicit tab/keyboard navigation lands atomically on the requested
      // panel's real snap point.
      pager.scrollTo({ left: pagerPageLeft(idx), behavior: "auto" });
    }
    setActiveButton(t);          // desktop / immediate highlight; scroll listener re-confirms
    return true;
  }
  function shiftTab(step) {
    const idx = TAB_ORDER.indexOf(currentTab());
    const next = idx + step;
    if (next < 0 || next >= TAB_ORDER.length) return false;
    return goToTab(TAB_ORDER[next]);
  }

  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      // Tapping the tab you are already on takes that page back to its top —
      // the status-bar tap of an app with tabs. On the phone each panel is its
      // own vertical scroller; on desktop the window is.
      if (btn.dataset.tab === currentTab()) {
        const panel = document.querySelector(`.panel[data-panel="${btn.dataset.tab}"]`);
        (pagerLive() && panel ? panel : window).scrollTo({ top: 0, behavior: SCROLL_BEHAVIOR });
      }
      goToTab(btn.dataset.tab);
    });
  });

  // A fold the reader opens fades its content in (`details[data-opening]` in
  // the stylesheet). Marked on the click rather than on `toggle`: `toggle` also
  // fires for every already-open <details> a re-render inserts, and those must
  // not all flash each time a new generation lands.
  document.addEventListener("click", event => {
    const summary = event.target.closest?.("summary");
    const fold = summary?.parentElement;
    if (!fold || fold.tagName !== "DETAILS" || fold.open) return;
    fold.setAttribute("data-opening", "");
    setTimeout(() => fold.removeAttribute("data-opening"), 400);
  });

  // =========================================================
  // "This number just changed"
  // =========================================================
  // A new generation replaces the DOM in one frame, so a reader looking at the
  // page cannot tell which figures moved. Snapshot the active panel's figures
  // before the repaint, compare after, and mark the ones whose text differs
  // (`.is-changed`). The figure itself is never tweened: every value on screen
  // is a real one. The mark says "changed", not which way — the sign and the
  // gain/loss colour of the figure already say that.
  const MARK_SKIP = "time, .muted, .sr-only, [class*='asof'], [class*='-time'], [class*='-age'], #last-updated";
  const MARK_LIMIT = 24;
  // The text an element prints itself, without its children's: `+$337.18` of
  // `<div>+$337.18 <span>+2.67%</span></div>` is one figure and the span another.
  function _ownText(el) {
    let text = "";
    for (const node of el.childNodes) if (node.nodeType === 3) text += node.nodeValue;
    return text.trim();
  }
  function _figures(panel) {
    const figures = new Map();
    if (!panel) return figures;
    const seen = new Map();
    panel.querySelectorAll("*").forEach(el => {
      if (!/\d/.test(_ownText(el))) return;
      if (el.matches(MARK_SKIP) || el.closest("svg, canvas, [aria-hidden='true'], .sr-only")) return;
      // Addressed by the nearest id plus tag order beneath it, so a figure is
      // compared with what now stands in the same place.
      const anchor = el.closest("[id]");
      const base = (anchor ? anchor.id : "") + ">" + el.tagName + "." + el.className;
      const n = seen.get(base) || 0;
      seen.set(base, n + 1);
      figures.set(base + "#" + n, el);
    });
    return figures;
  }
  function _snapshotFigures(panel) {
    const before = new Map();
    _figures(panel).forEach((el, key) => before.set(key, _ownText(el)));
    return before;
  }
  // The landing tab paints in stages across several tasks, and a later render
  // can replace nodes an earlier one drew — taking any mark with them. So the
  // comparison is not a single moment: it runs once now and again after each
  // burst of changes for the next two seconds, and a figure that was redrawn
  // is simply found changed again.
  let _markWatch = null;
  function _markWhenPainted(panel, before) {
    if (_markWatch) _markWatch();
    if (!panel || typeof MutationObserver !== "function") return;
    let quiet = null;
    const compare = () => _markChangedFigures(panel, before);
    const observer = new MutationObserver(() => {
      clearTimeout(quiet);
      quiet = setTimeout(compare, 120);
    });
    const stop = () => {
      observer.disconnect(); clearTimeout(quiet); clearTimeout(deadline);
      _markWatch = null;
    };
    const deadline = setTimeout(stop, 2000);
    _markWatch = stop;
    observer.observe(panel, { childList: true, subtree: true, characterData: true });
    compare();
  }
  let _markClear = null;
  function _markChangedFigures(panel, before) {
    const changed = [];
    _figures(panel).forEach((el, key) => {
      if (before.has(key) && before.get(key) !== _ownText(el)) changed.push(el);
    });
    // When most of a page moved, marking all of it marks nothing.
    if (!changed.length || changed.length > MARK_LIMIT) return;
    const fresh = changed.filter(el => !el.classList.contains("is-changed"));
    if (!fresh.length) return;
    fresh.forEach(el => el.classList.add("is-changed"));
    clearTimeout(_markClear);
    _markClear = setTimeout(() => panel.querySelectorAll(".is-changed").forEach(
      el => el.classList.remove("is-changed")), 1700);
  }

  // =========================================================
  // Site menu — a native <details>, plus the two things it does not do
  // =========================================================
  // <details>/<summary> already gives open/close, keyboard activation, and
  // focus behaviour with no script. What it does not give is "close when the
  // pointer goes elsewhere" or "close on Escape", and a menu that stays open
  // after you have moved on reads as stuck. `toggle` is not used to guard the
  // listeners: they check `open` and return, which keeps them cheap and keeps
  // the element free of a second source of truth.
  const siteMenu = document.getElementById("site-menu");
  if (siteMenu) {
    document.addEventListener("pointerdown", e => {
      if (siteMenu.open && !siteMenu.contains(e.target)) siteMenu.open = false;
    });
    siteMenu.addEventListener("keydown", e => {
      if (e.key === "Escape" && siteMenu.open) {
        e.preventDefault();
        siteMenu.open = false;
        const summary = siteMenu.querySelector("summary");
        if (summary) summary.focus();
      }
    });
  }

  // Do not run state changes or position writes while native touch scrolling,
  // momentum and snap own the pager. `setActiveButton()` changes the desk rail
  // and can lazy-render a large DOM on first visit; doing that in a gesture frame
  // is enough to make WebKit visibly hitch. The browser alone decides the final
  // snap point, then we commit application state to the nearest real panel.
  if (pager) {
    let settleTimer = 0, chartTimer = 0;
    let gestureActive = false;
    const supportsScrollEnd = "onscrollend" in pager;

    measureMobileNav();
    window.addEventListener("resize", measureMobileNav, { passive: true });
    pager.addEventListener("scroll", scheduleMobileNav, { passive: true });

    function settlePager() {
      if (!pagerLive() || gestureActive) return;
      clearTimeout(settleTimer);
      let idx = 0, nearest = Infinity;
      PANELS.forEach((_, candidate) => {
        const distance = Math.abs(pager.scrollLeft - pagerPageLeft(candidate));
        if (distance < nearest) {
          idx = candidate;
          nearest = distance;
        }
      });
      pagerIndex = idx;
      setActiveButton(TAB_ORDER[idx]);
      scheduleMobileNav();
      clearTimeout(chartTimer);
      chartTimer = setTimeout(syncChartSizes, 120);
    }

    function scheduleFallbackSettle() {
      clearTimeout(settleTimer);
      settleTimer = setTimeout(() => {
        if (!gestureActive) settlePager();
      }, 180);
    }

    pager.addEventListener("touchstart", () => {
      gestureActive = true;
      clearTimeout(settleTimer);
    }, { passive: true, capture: true });
    const releaseGesture = () => {
      gestureActive = false;
      if (!supportsScrollEnd) scheduleFallbackSettle();
    };
    pager.addEventListener("touchend", releaseGesture, { passive: true, capture: true });
    pager.addEventListener("touchcancel", releaseGesture, { passive: true, capture: true });

    if (supportsScrollEnd) {
      pager.addEventListener("scrollend", settlePager, { passive: true });
    } else {
      // Older engines have no settle event. Debounce is only installed there;
      // current iOS Safari executes no JS at all in live scroll frames.
      pager.addEventListener("scroll", scheduleFallbackSettle, { passive: true });
    }
  }

  // Keyboard arrows mirror the swipe. They keep working while the site menu is
  // open: the menu holds links, not a roving list, so an arrow key there means
  // the same thing it means anywhere else on the page.
  document.addEventListener("keydown", e => {
    if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    // Arrows belong to the focused control or content. Tab navigation is
    // scoped to its own tablist; a scrollable table must retain native keys.
    const tab = e.target?.closest?.('[role="tab"]');
    if (!tab) return;
    e.preventDefault();
    shiftTab(e.key === "ArrowLeft" ? -1 : 1);
    document.querySelector('[role="tab"][aria-selected="true"]')?.focus();
  });

  // back-compat alias (older call sites used activateTab)
  function activateTab(t) { return goToTab(t); }

  function ensurePageMeta() {
    PANELS.forEach(panel => {
      const h2 = panel.querySelector(":scope > h2");
      if (!h2) return;
      h2.setAttribute("tabindex", "-1");
      if (h2.nextElementSibling?.classList.contains("page-meta")) return;
      const meta = document.createElement("p");
      meta.className = "page-meta";
      meta.id = "page-meta-" + panel.dataset.panel;
      h2.after(meta);
    });
  }

  function updatePageMeta() {
    ensurePageMeta();
    const text = selector =>
      document.querySelector(selector)?.textContent.replace(/\s+/g, " ").trim() || "";
    const set = (tab, value) => {
      const el = document.getElementById("page-meta-" + tab);
      if (el) el.textContent = value;
    };
    const filters = document.getElementById("book-filters");
    set("hero", [
      text("#hero-pnl") ? `总盈亏 ${text("#hero-pnl")}` : "",
      text("#dr-book") ? `持仓 ${text("#dr-book")}` : "",
    ].filter(Boolean).join(" · ") || "组合 · 今日异动");
    set("drill", filters?.dataset.meta || "持仓 · 今日异动");
    set("risk", [
      document.querySelectorAll("#panel-risk #guardrail-list .risk-alert").length
        ? `触发 ${document.querySelectorAll("#panel-risk #guardrail-list .risk-alert").length}` : "",
      text("#lev-regime-label"),
    ].filter(Boolean).join(" · ") || "硬闸 · 制度 · 再入场");
    set("market", [
      text("#market-asof"),
      "宏观与情绪 · 盘面",
    ].filter(Boolean).join(" · "));
    set("plan", [
      document.querySelectorAll("#panel-plan .pt-row").length
        ? `${document.querySelectorAll("#panel-plan .pt-row").length} 条计划` : "",
      "触发位 · 加仓面 · 时间线",
    ].filter(Boolean).join(" · "));
    set("reflect", [
      text("#kpi-totalret") ? `总回报 ${text("#kpi-totalret")}` : "",
      text("#brier-val") ? `Brier ${text("#brier-val")}` : "",
    ].filter(Boolean).join(" · ") || "回报 · 自评 · 决策 · 账本");
  }
  window.updatePageMeta = updatePageMeta;

  // Deep-link IN: land on the tab named in the URL hash (e.g. /#gold), and follow
  // browser back/forward across tab switches (hashchange fires on those since we
  // only write the hash via replaceState while swiping).
  function tabFromHash() {
    const t = (location.hash || "").slice(1);
    return TAB_ORDER.includes(t) ? t : null;
  }
  window.addEventListener("hashchange", () => {
    if (!location.hash) {
      if (currentTab() !== TAB_ORDER[0]) goToTab(TAB_ORDER[0], false);
      return;
    }
    const t = tabFromHash();
    if (t && t !== currentTab()) goToTab(t, false);
  });

  DESKTOP_MQ.addEventListener("change", () => { if (DATA) ensureVisibleCharts(); });

  const shadowPortfolioToggle = document.getElementById("shadow-portfolio-toggle");
  if (shadowPortfolioToggle) {
    shadowPortfolioToggle.addEventListener("click", () => {
      setShadowPortfolioExpanded(shadowPortfolioToggle.getAttribute("aria-expanded") !== "true");
    });
  }

  // Instant re-theme on OS dark/light flip (phones auto-switch at sunset): CSS vars
  // flip immediately but cached ECharts instances keep the old palette until the
  // next 60s poll. Dispose them so render() re-inits with the new theme colors.
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    invalidateThemeCSS();
    Object.keys(charts).forEach(k => {
      try { if (charts[k]) charts[k].dispose(); } catch (e) {}
      charts[k] = null;
    });
    if (DATA) render();
  });

  document.addEventListener("click", (e) => {
    const b = e.target.closest(".mkt-seg-btn");
    if (b && b.dataset.mkt) setMarketView(b.dataset.mkt);
    const jump = e.target.closest("[data-jump-tab]");
    if (jump && jump.dataset.jumpTab) goToTab(jump.dataset.jumpTab);
  });

  // =========================================================
  // Data load
  // =========================================================
  // Tracks the last `generated_at` we successfully rendered so we can tell the
  // user whether a refresh actually pulled new data vs. they got the same JSON.
  let LAST_LOADED_AT = null;
  let AUTO_REFRESH_TIMER = null;
  // A value may list several tabs. `decision_trail` (fills, their scope and the
  // plan timeline — out of dashboard.json on 2026-09-12) is read by Holdings'
  // per-name drawer, Plan's timeline and Reflect's trace card. Keep comments out of
  // the object literal: tests read its keys with a regex.
  const SIDECAR_TAB = {
    macro: "market", sentiment: "market", influencer_feed: "market",
    us_news_digest: "market", em_news: ["market", "drill"],
    decision_audit: "reflect", decision_map: "reflect", shadow_portfolio: "drill",
    brief_projection: "drill",
    decision_trail: ["drill", "plan", "reflect"],
    // 每日一次，由 brief preflight 的 evidence 节点重算。它挂在 Reflect 而不是
    // 自己的页面：台账里的判定是自评/校准的**证据**，两者分开放就没人对得起来
    // （独立页 180 天 0 曝光，首页同期 118）。
    evidence: "reflect",
  };
  const SIDECAR_STATE = new Map();
  let TAB_ACTIVATION_VERSION = 0;
  let DETAIL_RENDERERS_PROMISE = null;
  let OVERVIEW_DATA = null;
  let FULL_DASHBOARD = null;
  let FULL_DASHBOARD_INFLIGHT = null;
  // A full document that arrived under a generation nobody had asked for yet.
  // See _loadFullDashboard: it is the other half of the Overview the next
  // resync is about to read, so that resync must not download it again.
  let FULL_DASHBOARD_SPARE = null;
  // Whether OVERVIEW_DATA itself was read from the data branch. The first one
  // never is (the LCP fetch stays on this origin), and that decides how a
  // generation mismatch against the branch has to be read.
  let OVERVIEW_FROM_LIVE = false;

  // Dashboard outputs and lazy sidecars reach `data-plane` and only
  // reach this origin through a Pages deployment. Measured 2026-08-06: the
  // deployment reports success within seconds but its content becomes visible
  // ~14 minutes later, and a deployment created while another is still
  // propagating is dropped outright — so the site lands roughly every other
  // generation while the publisher writes one every 20 minutes (#367).
  // Everything after the first paint therefore reads the branch directly, where
  // the same bytes are readable seconds after the push.
  //
  // The first paint deliberately stays on this origin. `overview.json` is the
  // only fetch on the LCP path, and a second origin's DNS/TCP/TLS handshake
  // there would be paid by every cold visit — including Lighthouse — to save a
  // wait that nobody is watching yet. A `preconnect` would not help either: the
  // first cross-origin request is the idle warm-up after that paint (see
  // _warmDetailPath), which nobody is waiting on, and a handshake started in
  // the head would compete with the stylesheet for the connection that matters.
  const DATA_PLANE_ORIGIN = "https://raw.githubusercontent.com/KCNyu/clawock/data-plane/";
  const DATA_PLANE_FILES = new Set([
    "dashboard", "overview",
    "brief_projection", "decision_audit", "decision_map", "decision_trail",
    "em_news", "evidence", "influencer_feed", "macro", "sentiment",
    "shadow_portfolio", "us_news_digest",
  ]);
  // null until the first paint succeeds, and back to null for good if that
  // origin ever fails us — in which case the page degrades to reading Pages, as
  // before. The block has to be sticky: re-promoting on the next successful
  // same-origin poll would make every second poll fail against a broken origin.
  let LIVE_ORIGIN = null;
  let LIVE_ORIGIN_BLOCKED = false;

  function _isLiveUrl(url) {
    return url.startsWith(DATA_PLANE_ORIGIN);
  }

  function _blockLiveOrigin() {
    LIVE_ORIGIN_BLOCKED = true;
    LIVE_ORIGIN = null;
  }

  // Every read of the data branch is bounded. A route that swallows packets to
  // that host (it is a second origin, and not every network reaches it) leaves
  // `fetch` pending for as long as the OS keeps the socket — measured: a detail
  // tab still `aria-busy` after 30 s, and the 60 s poll stacking one more
  // pending request behind it each minute, so the fallback to this origin never
  // ran at all. The deadline covers the body too: headers arriving is not the
  // document arriving. A normal read is well under a second.
  const LIVE_FETCH_TIMEOUT_MS = 8000;
  async function _fetchJson(url, init, bounded) {
    const live = bounded || _isLiveUrl(url);
    const controller = live ? new AbortController() : null;
    const timer = live ? setTimeout(() => controller.abort(), LIVE_FETCH_TIMEOUT_MS) : 0;
    try {
      const response = await fetch(url, live ? { ...init, signal: controller.signal } : init);
      return {
        ok: response.ok, status: response.status,
        value: response.ok ? await response.json() : null,
      };
    } finally {
      clearTimeout(timer);
    }
  }

  // `bust` is dropped for the live origin on purpose: raw.githubusercontent.com
  // normalizes query strings out of its cache key (a `?t=` request comes back
  // `x-cache: HIT` under the unchanged etag), so it would be noise on the wire
  // and nothing else. `cache: "no-store"` is what actually forces a fresh hop.
  function _dataUrl(name, bust) {
    const relative = "assets/data/" + name + ".json";
    if (LIVE_ORIGIN && DATA_PLANE_FILES.has(name)) return LIVE_ORIGIN + relative;
    return relative + (bust || "");
  }

  function _generation(value) {
    return value && (value.generation_id || value.generated_at);
  }

  // The equity series ships column-packed (#1215): 58% of that section's bytes
  // were the same eighteen field names on every row, and the cap's only answer
  // to the growth was to delete the oldest rows. Rebuilt into the row objects
  // here, once, at the single place the document enters the page — the six
  // readers of DATA.snapshots see exactly what they always did, and there is no
  // second shape for one of them to forget about.
  function _unpackSnapshots(value) {
    const columns = value?.snapshots_columns;
    if (!Array.isArray(columns) || !columns.length) return value;
    const rows = Array.isArray(value.snapshots) ? value.snapshots : [];
    value.snapshots = rows.map(row => {
      if (!Array.isArray(row)) return row;
      const out = {};
      columns.forEach((name, i) => { out[name] = row[i]; });
      return out;
    });
    return value;
  }

  function _loadFullDashboard(generation, triggeredByUser = false) {
    if (_generation(FULL_DASHBOARD) === generation) return Promise.resolve(FULL_DASHBOARD);
    if (_generation(FULL_DASHBOARD_SPARE) === generation &&
        _generation(OVERVIEW_DATA) === generation) {
      FULL_DASHBOARD = FULL_DASHBOARD_SPARE;
      FULL_DASHBOARD_SPARE = null;
      return Promise.resolve(FULL_DASHBOARD);
    }
    if (FULL_DASHBOARD_INFLIGHT?.generation === generation) {
      return FULL_DASHBOARD_INFLIGHT.promise;
    }
    const fetchGeneration = async retry => {
      const bust = triggeredByUser || retry ? "?t=" + Date.now() : "";
      const url = _dataUrl("dashboard", bust);
      const live = _isLiveUrl(url);
      let response;
      try {
        response = await _fetchJson(url, {
          cache: triggeredByUser || retry ? "no-store" : "no-cache",
        });
        if (!response.ok) throw new Error("dashboard HTTP " + response.status);
      } catch (error) {
        // Lets the caller tell "the data branch let us down" (drop it and read
        // this origin) from "this origin has no document either".
        error.liveOrigin = live;
        throw error;
      }
      const value = _unpackSnapshots(response.value);
      if (_generation(value) !== generation) {
        // The Overview on screen came from this origin and the full document
        // from the data branch, which is a generation ahead of Pages for most
        // of a trading session (#367). That is not an edge still catching up:
        // re-hopping returns the same newer document, and the first tab opened
        // after a cold load used to fail on it and sit on the error box until
        // the next 60 s poll moved Overview across. Keep the document and let
        // the caller resync Overview to it instead of downloading it twice.
        const crossOrigin = live && !OVERVIEW_FROM_LIVE;
        // Overview moved on while this request was in the air (a poll, or the
        // resync a sibling request started). Nobody wants `generation` any
        // more, so re-hopping for it is a wasted download; if what arrived is
        // the half Overview now needs, it is simply the answer.
        const current = _generation(OVERVIEW_DATA);
        const superseded = current !== generation;
        if (superseded && _generation(value) === current) FULL_DASHBOARD = value;
        else if (crossOrigin) FULL_DASHBOARD_SPARE = value;
        // Both halves from the live origin: it caches each file independently
        // for 300 s, so they can be minutes apart at the edge. `no-store`
        // re-hops it. If the pair still does not line up, this generation is
        // simply not assembled yet — say so in a way the caller can tell apart
        // from a real failure, and let the next poll pick it up.
        if (!retry && !crossOrigin && !superseded) return fetchGeneration(true);
        const error = new Error(
          `dashboard generation mismatch: wanted ${generation}, got ${_generation(value)}`);
        error.incompleteGeneration = live || superseded;
        throw error;
      }
      // A slower request for the previous Overview generation must not replace
      // the cache after a newer poll has already become canonical.
      if (_generation(OVERVIEW_DATA) === generation) FULL_DASHBOARD = value;
      return value;
    };
    const promise = fetchGeneration(false).finally(() => {
      if (FULL_DASHBOARD_INFLIGHT?.promise === promise) FULL_DASHBOARD_INFLIGHT = null;
    });
    FULL_DASHBOARD_INFLIGHT = { generation, promise };
    return promise;
  }

  function _loadTabRuntime(t) {
    if (t === "hero" || hasTabRenderer(t)) return Promise.resolve();
    if (DETAIL_RENDERERS_PROMISE) return DETAIL_RENDERERS_PROMISE;
    DETAIL_RENDERERS_PROMISE = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "assets/js/dashboard.render.js";
      script.async = true;
      script.onload = () => hasTabRenderer(t)
        ? resolve()
        : reject(new Error("detail renderer registration failed"));
      script.onerror = () => reject(new Error("detail renderer load failed"));
      document.head.appendChild(script);
    }).catch(error => {
      DETAIL_RENDERERS_PROMISE = null;
      throw error;
    });
    return DETAIL_RENDERERS_PROMISE;
  }

  function _sidecarsForTab(t) {
    return Object.keys(SIDECAR_TAB).filter(k => [].concat(SIDECAR_TAB[k]).includes(t));
  }

  function _sidecarState(k) {
    if (!SIDECAR_STATE.has(k)) {
      SIDECAR_STATE.set(k, {
        value: null, serialized: null, ready: false, stale: true, failed: false, inFlight: null,
      });
    }
    return SIDECAR_STATE.get(k);
  }

  function _applySidecars(target) {
    Object.keys(SIDECAR_TAB).forEach(k => {
      const state = _sidecarState(k);
      target[k] = state.ready ? state.value : null;
    });
  }

  function _markLoadedSidecarsStale() {
    SIDECAR_STATE.forEach(state => {
      // An in-flight request is already revalidating this consumer. Do not make
      // a second request race it merely because dashboard.json landed first.
      if (state.ready && !state.inFlight) state.stale = true;
    });
  }

  function _fetchSidecar(k, triggeredByUser, requestStamp, { sameOrigin = false } = {}) {
    const state = _sidecarState(k);
    if (state.inFlight) return state.inFlight;
    if (state.ready && !state.stale) return Promise.resolve(false);

    const bust = triggeredByUser ? "?t=" + requestStamp : "";
    const init = { cache: triggeredByUser ? "no-store" : "no-cache" };
    const load = async () => {
      const url = sameOrigin ? "assets/data/" + k + ".json" + bust : _dataUrl(k, bust);
      try {
        const response = await _fetchJson(url, init);
        if (response.ok) return response.value;
      } catch (error) {
        if (!_isLiveUrl(url)) return null;
      }
      // Sidecars carry no generation to check against, so they cannot ride the
      // poll's fallback. If the live origin let one down, take the older copy
      // this origin still serves: a tab rendered a few minutes behind beats an
      // empty one. Same-origin failures keep the existing null contract.
      if (!_isLiveUrl(url)) return null;
      // Bounded like the read it replaces: this is the only way out once the
      // live origin failed, and a pending fetch here pinned `inFlight` — the
      // tab stayed `aria-busy` with no error box and no retry (#2643).
      try {
        const response = await _fetchJson("assets/data/" + k + ".json" + bust, init, true);
        return response.ok ? response.value : null;
      } catch (error) {
        return null;
      }
    };
    state.inFlight = load()
      .then(value => {
        // A transient 404/network failure must not replace a sidecar that was
        // already rendered. Keep it stale so the next activation can retry.
        if (value === null) {
          state.failed = true;
          return false;
        }
        // Sidecars publish independently from dashboard.json. Revalidate them,
        // but do not replay a tab's DOM when its serialized value is identical
        // to the value it already rendered.
        const serialized = JSON.stringify(value);
        const changed = !state.ready || serialized !== state.serialized;
        state.value = value;
        state.serialized = serialized;
        state.ready = true;
        state.stale = false;
        state.failed = false;
        return changed;
      })
      .catch(() => {
        state.failed = true;
        return false;
      })
      .finally(() => { state.inFlight = null; });
    return state.inFlight;
  }

  async function _loadTabSidecars(t, triggeredByUser = false) {
    const keys = _sidecarsForTab(t);
    if (!keys.length) return false;
    const requestStamp = Date.now();
    const changed = await Promise.all(
      keys.map(k => _fetchSidecar(k, triggeredByUser, requestStamp)));
    return changed.some(Boolean);
  }

  // An async panel has three states and the DOM only ever had a picture for
  // one of them. `aria-busy` was set and removed with nothing styled on it, and
  // the failure path below wrote to the console — so a tab whose data never
  // arrived showed its card chrome and an empty table, which reads as "you hold
  // nothing" rather than "this did not load". The retry is a real <button> for
  // the same reason the sort headers became ones in #1316.
  function _panelErrorBox(panel) {
    return panel.querySelector(":scope > .panel-load-error");
  }

  function _showPanelLoadError(panel, t, kind = "page") {
    if (!panel) return;
    const messages = {
      page: "这一页的数据没能载入 —— 下面显示的是上一次载入的内容。",
      retained: "部分数据刷新失败，仍显示上一次载入的内容。",
      missing: "部分数据未能载入，请重试。",
    };
    const existing = _panelErrorBox(panel);
    if (existing) {
      existing.querySelector("span").textContent = messages[kind];
      return;
    }
    const box = document.createElement("div");
    box.className = "panel-load-error";
    box.setAttribute("role", "status");
    const text = document.createElement("span");
    text.textContent = messages[kind];
    const retry = document.createElement("button");
    retry.type = "button";
    retry.className = "panel-load-retry";
    retry.textContent = "重试";
    retry.addEventListener("click", () => activateTabData(t, true));
    box.append(text, retry);
    panel.prepend(box);
    panel.setAttribute("data-load-error", "true");
  }

  function _clearPanelLoadError(panel) {
    if (!panel) return;
    panel.removeAttribute("data-load-error");
    const box = _panelErrorBox(panel);
    if (box) box.remove();
  }

  function _syncPanelSidecarError(t, panel) {
    const failures = _sidecarsForTab(t).map(_sidecarState).filter(state => state.failed);
    if (failures.length) {
      const kind = failures.some(state => !state.ready) ? "missing" : "retained";
      _showPanelLoadError(panel, t, kind);
    } else {
      _clearPanelLoadError(panel);
    }
  }

  // `force` is for the case where this tab already painted once at the current
  // RENDER_VERSION with a sidecar that had not landed yet: renderTab() would
  // treat that as "already drawn" and keep the empty card.
  function _paintActivatedTab(t, force = false) {
    if (!DATA || currentTab() !== t) return;
    if (force && typeof refreshTab === "function") refreshTab(t);
    else renderTab(t);
    ensureTabCharts(t);
    updatePageMeta();
    const panel = document.querySelector(`.panel[data-panel="${t}"]`);
    if (panel) panel.removeAttribute("aria-busy");
    _syncPanelSidecarError(t, panel);
    // Desktop shows one panel at a time. Let its layout settle before resizing
    // an existing chart; mobile's scroll-settle listener owns the same nudge.
    if (!pagerLive()) requestAnimationFrame(() =>
      requestAnimationFrame(syncChartSizes));
  }

  // `triggeredByUser` is what the retry button passes: both loaders below take
  // it and turn it into `no-store`, so pressing 重试 re-hops the network instead
  // of revalidating its way back to the same failure.
  function activateTabData(t, triggeredByUser = false, recovery = 0) {
    const version = ++TAB_ACTIVATION_VERSION;
    const keys = _sidecarsForTab(t);
    const needsFetch = keys.some(k => {
      const state = _sidecarState(k);
      return !state.ready || state.stale || state.inFlight;
    });
    const panel = document.querySelector(`.panel[data-panel="${t}"]`);
    const needsRuntime = !hasTabRenderer(t);
    const generation = _generation(OVERVIEW_DATA || DATA);
    const needsFull = t !== "hero" && _generation(FULL_DASHBOARD) !== generation;
    const applyCore = () => {
      if (t === "hero" && OVERVIEW_DATA) DATA = OVERVIEW_DATA;
      else if (t !== "hero" && FULL_DASHBOARD) DATA = FULL_DASHBOARD;
    };
    // Every poll marks the loaded sidecars stale, so "needs a fetch" is true of
    // almost every activation a minute into a visit. Stale is not missing: when
    // the renderers, the document and a previous copy of each sidecar are all
    // here, paint now and revalidate behind the paint. Holding the tab on a
    // round trip to learn that nothing changed is what made a switch feel stuck
    // long after the first one.
    const paintable = !needsRuntime && !needsFull &&
      keys.every(k => _sidecarState(k).ready);
    if (!paintable && panel) panel.setAttribute("aria-busy", "true");
    if (paintable) {
      applyCore();
      // The sidecars are ready — but "ready" is not "already on DATA". A tab
      // whose activation resolved while the pager was still settling never got
      // them applied (the paint below is the only writer), and from then on it
      // took this fast path forever: the card stayed empty until a full reload.
      _applySidecars(DATA);
      _paintActivatedTab(t);
      if (!needsFetch) return;
      _loadTabSidecars(t, triggeredByUser).then(sidecarsChanged => {
        if (version !== TAB_ACTIVATION_VERSION || !DATA) return;
        if (sidecarsChanged) _applySidecars(DATA);
        if (currentTab() !== t) return;
        if (sidecarsChanged) _paintActivatedTab(t, true);
        else _syncPanelSidecarError(t, panel);
      });
      return;
    }
    // The chart bundle is the largest download a detail tab owns and nothing
    // below depends on it, so it must not wait in line behind the render: it
    // used to start only after the tab had painted.
    preloadTabCharts(t);
    Promise.all([
      _loadTabRuntime(t),
      needsFull
        ? _loadFullDashboard(generation, triggeredByUser)
        : Promise.resolve(FULL_DASHBOARD),
      _loadTabSidecars(t, triggeredByUser),
    ])
      .then(([, , sidecarsChanged]) => {
        if (version !== TAB_ACTIVATION_VERSION || !DATA) return;
        // Apply before the "is this still the tab" check: writing fetched
        // sidecars onto DATA is safe wherever the reader has scrolled to, and
        // dropping them here is what left a phone's Reflect card empty for the
        // rest of the session (mobile resolves this promise while the pager is
        // still settling, so currentTab() is briefly the neighbouring tab).
        applyCore();
        _applySidecars(DATA);
        if (currentTab() !== t) return;
        _paintActivatedTab(t, !!sidecarsChanged);
      })
      .catch(error => {
        // Two failures are recoverable without the reader doing anything, and
        // both end in the same move — read Overview again from wherever the
        // data now comes from, then activate this tab against that pair:
        //   · the branch is unreachable or timed out → drop it, use this origin;
        //   · the branch's full document belongs to a newer generation than the
        //     Overview on screen → take the branch's Overview as well.
        // The panel stays busy meanwhile. Bounded, so a pair that really cannot
        // be assembled still ends on the message and its retry button.
        // A superseded activation leaves all of it to the one that replaced it.
        if (version !== TAB_ACTIVATION_VERSION) return;
        if (recovery < 2 && (error?.liveOrigin || error?.incompleteGeneration)) {
          _resyncPair(error).then(() => {
            if (version === TAB_ACTIVATION_VERSION && currentTab() === t) {
              activateTabData(t, triggeredByUser, recovery + 1);
            }
          });
          return;
        }
        console.error(error);
        if (!panel) return;
        panel.removeAttribute("aria-busy");
        _showPanelLoadError(panel, t);
      });
  }

  // One resync however many callers hit the same failure: a click is followed
  // by the pager's settle, and both activations share the rejected request.
  let PAIR_RESYNC = null;
  function _resyncPair(error) {
    if (error.liveOrigin) _blockLiveOrigin();
    if (!PAIR_RESYNC) {
      PAIR_RESYNC = loadData(false, true).finally(() => { PAIR_RESYNC = null; });
    }
    return PAIR_RESYNC;
  }

  // ── Warm the detail path while Overview is being read ─────────────────
  // Leaving Overview for the first time used to START three downloads at the
  // moment the swipe settled: the detail renderers (~104 KB gzip), the full
  // document (~39 KB) and the tab's sidecars, with the chart bundle queued
  // behind them. Nothing could paint until all of that had crossed the network,
  // which on a phone is the "it froze" second. The first two are the same for
  // every detail tab, so fetch them once Overview has painted and the main
  // thread is idle. It also settles which origin and generation the full
  // document comes from before anyone is waiting on the answer.
  //
  // Not on the first-paint path (it runs after it, on idle), not for a reader
  // who asked for less data, and not the chart bundle: that one is twice the
  // size of everything here and three of the six tabs never need it.
  let DETAIL_PATH_WARMED = false;
  function _warmDetailPath() {
    if (DETAIL_PATH_WARMED || !OVERVIEW_DATA) return;
    const connection = navigator.connection;
    if (connection && (connection.saveData || /(^|-)2g$/.test(connection.effectiveType || ""))) return;
    DETAIL_PATH_WARMED = true;
    _loadTabRuntime(TAB_ORDER[1]).catch(() => {});
    // The one tab a single swipe from Overview reaches gets its sidecars too,
    // so that swipe ends on a render instead of a request.
    _loadTabSidecars(TAB_ORDER[1]);
    const warmFull = recovery => _loadFullDashboard(_generation(OVERVIEW_DATA)).catch(error => {
      if (recovery >= 2 || !(error?.liveOrigin || error?.incompleteGeneration)) return null;
      return _resyncPair(error).then(() => warmFull(recovery + 1));
    });
    // An activation may already be recovering the pair; join it, do not race it.
    (PAIR_RESYNC || Promise.resolve()).then(() => warmFull(0));
  }
  function _scheduleDetailWarmup() {
    // A press anywhere is intent: do not make that reader wait for idle.
    document.addEventListener("pointerdown", _warmDetailPath, { once: true, passive: true });
    setTimeout(() => {
      if ("requestIdleCallback" in window) requestIdleCallback(_warmDetailPath, { timeout: 3000 });
      else _warmDetailPath();
    }, 1500);
  }

  function _formatRelative(iso) {
    if (!iso) return "—";
    const t = new Date(iso);
    if (isNaN(t)) return iso;
    const secs = Math.max(0, Math.round((Date.now() - t.getTime()) / 1000));
    if (secs < 60) return "刚刚";
    if (secs < 3600) return `${Math.round(secs / 60)} 分钟前`;
    if (secs < 86400) return `${Math.round(secs / 3600)} 小时前`;
    return `${Math.round(secs / 86400)} 天前`;
  }

  function _updateAgeLabel() {
    const el = document.getElementById("last-updated");
    if (!el || !DATA) return;
    const gen = DATA.generated_at || DATA.last_updated;
    // `generated_at` is UTC ISO; the `last_updated` fallback is an HKT wall
    // clock ("2026/10/16 04:50 HKT"), so its tail keeps its own zone (#2998).
    const hkt = /^(\d{4})\/(\d{2})\/(\d{2}) (\d{2}:\d{2}) HKT$/.exec(gen || "");
    const rel = _formatRelative(hkt ? `${hkt[1]}-${hkt[2]}-${hkt[3]}T${hkt[4]}:00+08:00` : gen);
    // Two-line form: relative time + absolute timestamp tail
    const absTail = hkt ? `${hkt[4]} HKT`
      : gen && gen.length > 16 ? gen.slice(11, 16) + " UTC" : (gen || "");
    el.textContent = `· 生成于 ${rel} · ${absTail}`;
    el.title = gen || "";
  }

  function _announceDataRefresh(message) {
    const status = document.getElementById("data-refresh-status");
    if (status) status.textContent = message;
  }

  // `resync` is the recovery above re-reading Overview on behalf of a tab that
  // is already loading: the sidecars that tab just fetched are not made stale
  // by it, so they are not downloaded a second time.
  async function loadData(triggeredByUser = false, resync = false) {
    const btn = document.getElementById("refresh-btn");
    if (btn) btn.classList.add("is-loading");
    if (triggeredByUser && btn) btn.setAttribute("disabled", "true");
    try {
      // index.html starts the first overview.json fetch while the head is still
      // parsing, because this deferred script only runs after every stylesheet
      // has downloaded. Adopt that promise on the cold automatic load so the
      // request overlaps the CSS/JS download instead of serializing behind it.
      // The handle is consumed once and deleted: polls and manual refreshes
      // always take the fetch below, and so does a null adoption (offline,
      // non-200, bad JSON at boot time) — same contract, one request saved.
      let json = window.__overviewBoot && !triggeredByUser
        ? await window.__overviewBoot : null;
      delete window.__overviewBoot;
      let overviewFromLive = false;
      if (!json) {
        // Auto-polls revalidate the small Overview projection via ETag/Last-Modified.
        // The full cross-tab document is fetched only at the detail consumer boundary.
        // A user-initiated refresh keeps the old cache-buster so it ALWAYS punches
        // through stale intermediary caches (WeChat webview / carrier proxies).
        const url = _dataUrl("overview", triggeredByUser ? "?t=" + Date.now() : "");
        const res = await _fetchJson(url, { cache: triggeredByUser ? "no-store" : "no-cache" });
        if (!res.ok) throw new Error("HTTP " + res.status);
        json = res.value;
        overviewFromLive = _isLiveUrl(url);
      }
      if (json.schema_version !== 1 || json.projection !== "overview" ||
          !_generation(json)) {
        throw new Error("invalid Overview projection envelope");
      }
      const newAt = _generation(json);
      const firstLoad = OVERVIEW_DATA == null;
      const hasNew = newAt && newAt !== LAST_LOADED_AT;
      OVERVIEW_DATA = json;
      OVERVIEW_FROM_LIVE = overviewFromLive;
      // Tab activation is the only sidecar consumer boundary. A normal Hero
      // landing therefore puts no full-dashboard or sidecar request on its
      // first paint (_warmDetailPath fetches the shared ones afterwards, on
      // idle); a deep link waits for one generation-compatible full document
      // and its mapped dependencies before the first render.
      let landing = currentTab();
      if (!firstLoad && !resync) _markLoadedSidecarsStale();
      if (firstLoad || hasNew) {
        // A user can click/swipe while projection dependencies are in flight. Keep the
        // first paint complete for whichever tab is actually visible when its
        // dependencies finish, rather than rendering a partial new landing tab.
        do {
          landing = currentTab();
          preloadTabCharts(landing);
          await Promise.all([
            _loadTabRuntime(landing),
            landing === "hero"
              ? Promise.resolve(json)
              : _loadFullDashboard(newAt, triggeredByUser),
            _loadTabSidecars(landing, triggeredByUser),
          ]);
        } while (currentTab() !== landing);
      }
      if (firstLoad || hasNew) {
        DATA = landing === "hero" ? json : FULL_DASHBOARD;
        _applySidecars(DATA);
        const livePanel = document.querySelector(`.panel[data-panel="${landing}"]`);
        const figuresBefore = firstLoad ? null : _snapshotFigures(livePanel);
        render();
        updatePageMeta();
        if (figuresBefore) _markWhenPainted(livePanel, figuresBefore);
        if (firstLoad) {
          // The placeholders give way to figures once; ease that one swap.
          const command = document.querySelector(".overview-command");
          if (command && landing === "hero") {
            command.classList.add("is-first-paint");
            // Long enough for the slowest entrance it gates (the curve's
            // --duration-draw plus the bars' stagger).
            setTimeout(() => command.classList.remove("is-first-paint"), 2000);
          }
        }
        // An older activation error can clear after paint. Keep a warning
        // for any sidecar that still shows its previous value.
        const painted = document.querySelector(`.panel[data-panel="${landing}"]`);
        if (painted) {
          painted.removeAttribute("aria-busy");
          _syncPanelSidecarError(landing, painted);
        }
      }
      // An unchanged generation still updates relative-time copy and refresh
      // feedback, but must not replace DATA or replay the same DOM every minute.
      _updateAgeLabel();
      if (!firstLoad && !hasNew && _sidecarsForTab(landing).length) {
        const expectedData = DATA;
        _loadTabSidecars(landing, triggeredByUser).then(sidecarsChanged => {
          if (DATA !== expectedData || currentTab() !== landing) return;
          if (sidecarsChanged) {
            _applySidecars(DATA);
            refreshTab(landing);
          }
          const panel = document.querySelector(`.panel[data-panel="${landing}"]`);
          _syncPanelSidecarError(landing, panel);
        });
      }
      if (btn) {
        btn.classList.remove("is-loading");
        if (triggeredByUser) {
          btn.removeAttribute("disabled");
          // The icon carries the outcome (shape: ✓ only when a new generation
          // landed; colour: green=already current, accent=new) and resets on
          // its own — the button has no text to swap.
          btn.classList.add(hasNew ? "fresh-flash" : "ok-flash");
          setTimeout(() => btn.classList.remove("fresh-flash", "ok-flash"), 1800);
        } else if (hasNew) {
          // Quiet auto-refresh: just a soft accent tint, no label flicker
          btn.classList.add("fresh-flash");
          setTimeout(() => btn.classList.remove("fresh-flash"), 1500);
        }
      }
      LAST_LOADED_AT = newAt;
      if (!firstLoad && hasNew) {
        _announceDataRefresh(`数据已更新，生成时间 ${newAt}`);
      } else if (!firstLoad && triggeredByUser) {
        _announceDataRefresh("刷新完成，当前已是最新数据");
      }
      // The shell is painted and the LCP path is done. Everything from here on
      // reads the data branch directly, which is ~14 minutes ahead of this
      // origin during a trading session (#367).
      if (!LIVE_ORIGIN_BLOCKED) LIVE_ORIGIN = DATA_PLANE_ORIGIN;
    } catch (e) {
      // A generation whose two halves have not both propagated yet is not a
      // failure — the next poll gets it. Anything else means we cannot rely on
      // that origin, so fall back to this one for good. `LIVE_ORIGIN` is set
      // here only if this cycle actually read from it.
      if (LIVE_ORIGIN && !e?.incompleteGeneration) _blockLiveOrigin();
      console.error("Failed to load Overview projection:", e);
      // Blanking the age label on a background poll would replace the one honest
      // statement on screen — how old the rendered generation is — with a string
      // that says nothing about it. Keep it; a label that visibly stops advancing
      // is the accurate signal. The first load has nothing to preserve.
      if (DATA == null) {
        document.getElementById("last-updated").textContent = "load failed";
        _announceDataRefresh("数据载入失败");
        // Nothing is on its way any more; a pulsing panel would say otherwise.
        PANELS.forEach(panel => panel.removeAttribute("aria-busy"));
      } else {
        _updateAgeLabel();
        if (triggeredByUser) {
          _announceDataRefresh("刷新失败，继续显示上一次数据");
        }
      }
      if (btn) {
        btn.classList.remove("is-loading");
        btn.removeAttribute("disabled");
      }
    }
  }

  function _scheduleAutoRefresh() {
    // Re-pull overview.json every 60 s in the background so the user doesn't
    // have to keep clicking. Pauses while the tab is hidden to be polite.
    if (AUTO_REFRESH_TIMER) clearInterval(AUTO_REFRESH_TIMER);
    AUTO_REFRESH_TIMER = setInterval(() => {
      if (document.visibilityState !== "hidden") loadData(false);
    }, 60000);
    // Refresh "age" label more often than the data — keeps "X 分钟前" honest
    setInterval(_updateAgeLabel, 15000);
  }

  // A brief's cron slot is 08:03 HKT, but a late or fallback delivery is not:
  // the projection's generated_at is the only recorded send time, so print
  // that. Only a missing/unparseable stamp falls back to the slot.
  function briefCardStamp(generatedAt) {
    const at = new Date(generatedAt || "");
    if (isNaN(at)) return "08:03";
    return at.toLocaleTimeString("zh-CN", {
      hour: "2-digit", minute: "2-digit", hour12: false,
      timeZone: "Asia/Hong_Kong",
    });
  }

  async function loadLatestBriefCard() {
    const date = document.getElementById("latest-brief-date");
    const summary = document.getElementById("latest-brief-summary");
    const link = document.getElementById("latest-brief-link");
    if (!date || !summary || !link) return;
    try {
      // The boot card shares the sidecar cache with the detail tabs. Keep its
      // initial request on Pages with Overview. Later refreshes can revalidate
      // the saved sidecar through the live origin.
      await _fetchSidecar("brief_projection", false, Date.now(), { sameOrigin: true });
      const brief = _sidecarState("brief_projection").value;
      if (!brief) return;
      const asOf = typeof brief.as_of === "string" && /^\d{4}-\d{2}-\d{2}$/.test(brief.as_of)
        ? brief.as_of : "";
      const assessment = brief?.portfolio_judgment?.assessment;
      if (typeof assessment === "string" && assessment.trim()) {
        summary.textContent = assessment.trim();
        summary.hidden = false;
      } else if (brief.judgment_status === "invalid" || brief.judgment_status === "missing") {
        // The date and link below still move to that day; an empty summary
        // would read as if its judgment were fine (#2189).
        summary.textContent = brief.judgment_status === "invalid"
          ? "当日组合判断未通过校验，没有可显示的摘要；简报的数据部分照常。"
          : "当日组合判断缺失，没有可显示的摘要；简报的数据部分照常。";
        summary.hidden = false;
      }
      if (asOf) {
        date.textContent = `${asOf} · ${briefCardStamp(brief.generated_at)} HKT`;
        link.href = `memory/${asOf}-pre-open.html`;
      }
    } catch (_error) {
      // The card's archive link and fallback copy remain complete without data.
    }
  }

  // =========================================================
  // Wire up resize (theme changes are handled by the cache/dispose listener above)
  // =========================================================
  // A real viewport change is still a reason to re-measure — but iOS fires one
  // every time the URL bar collapses or expands during a scroll, and a burst of
  // them arrives during an orientation flip. Coalesce to one frame and let
  // syncChartSizes() decide which instances actually moved.
  let chartResizeFrame = 0;
  window.addEventListener("resize", () => {
    if (chartResizeFrame) return;
    chartResizeFrame = requestAnimationFrame(() => {
      chartResizeFrame = 0;
      syncChartSizes();
    });
  }, { passive: true });
  document.getElementById("refresh-btn").addEventListener("click", () => loadData(true));

  // =========================================================
  // Frozen-column scroll edge
  // =========================================================
  // 冻结列只有在「右边真的还有东西」时才该投影。CSS 没法读 scrollLeft，
  // 所以由这里在滚动时给 .table-wrap 打 .is-scrolled；未滚动时不留阴影，
  // 免得静态表格凭空多一条竖线。passive + rAF，滚动路径上不做布局读写。
  // =========================================================
  // Frozen-column scroll edge
  // =========================================================
  // 冻结列只有在「右边真的还有列」时才该投影，否则静态表格凭空多一条竖线。
  // CSS 读不到 scrollLeft，所以在滚动时给 .table-wrap 打 .is-scrolled。
  //
  // 监听器直接挂在这 5 个 .table-wrap 上（index.html 里是静态节点，渲染只换
  // tbody），**不能**用 `document` 上的捕获委托：实测在 document 上加任何
  // scroll 捕获监听器（passive 也一样）会改变 pager 的滚动时序 —— 分页器
  // 那次 smooth scrollTo 还在飞的时候被写 scrollLeft，落点会跑到最后一页，
  // dashboard_tab_runtime.spec.js 的 "uninstrumented scroll" 断言因此变红。
  (function wireTableScrollEdge() {
    const sync = w => w.classList.toggle("is-scrolled", w.scrollLeft > 1);
    document.querySelectorAll(".table-wrap").forEach(w => {
      let queued = false;
      w.addEventListener("scroll", () => {
        if (queued) return;
        queued = true;
        requestAnimationFrame(() => { queued = false; sync(w); });
      }, { passive: true });
      sync(w);
    });
  })();

  // =========================================================
  // Boot — text and native Hero chart paint without waiting for ECharts
  // =========================================================
  function boot() {
    ensurePageMeta();
    // Hero uses a lightweight native Canvas. The ECharts bundle is fetched only
    // after a user enters a detail tab that owns an analytical chart.
    // Land on the deep-linked tab BEFORE first paint of data (instant, no animation).
    const t0 = tabFromHash();
    if (t0) goToTab(t0, false);
    else setActiveButton(TAB_ORDER[0]);
    loadData().then(loadLatestBriefCard).then(_scheduleDetailWarmup);
    _scheduleAutoRefresh();
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
