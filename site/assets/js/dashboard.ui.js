  const TAB_ORDER = Array.from(document.querySelectorAll(".tab-btn")).map(b => b.dataset.tab);

  const pager = document.getElementById("pager");
  const PANELS = Array.from(document.querySelectorAll(".panel"));
  const DESKTOP_MQ = window.matchMedia("(min-width: 1024px)");
  const WEBKIT = /AppleWebKit/i.test(navigator.userAgent || "") &&
    /Apple/i.test(navigator.vendor || "");
  document.documentElement.classList.toggle("is-webkit", WEBKIT);
  const pagerLive = () => !!pager && !DESKTOP_MQ.matches;

  const REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const SCROLL_BEHAVIOR = REDUCED_MOTION ? "auto" : "smooth";

  let enteringTimer = 0;
  function markPanelEntering(panel) {
    if (!DATA) return;
    clearTimeout(enteringTimer);
    PANELS.forEach(p => p.classList.remove("is-entering"));
    panel.classList.add("is-entering");
    requestAnimationFrame(() => {
      clearTimeout(enteringTimer);
      enteringTimer = setTimeout(() => panel.classList.remove("is-entering"), 140);
    });
  }

  // Mobile panels own their vertical scroll. Keep one disclosure reachable
  // at the end of that scroll, including after a swipe or a viewport change.
  function placeMethods(panel) {
    const host = pagerLive() ? panel : document.querySelector("footer");
    const methods = document.getElementById("dashboard-methods");
    if (methods && host && methods.parentElement !== host) host.append(methods);
  }

  function setActiveButton(t) {
    if (!TAB_ORDER.includes(t)) return;
    document.querySelectorAll(".tab-btn").forEach(b => {
      const on = b.dataset.tab === t;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on);
      b.tabIndex = on ? 0 : -1;
    });
    const activeIndex = TAB_ORDER.indexOf(t);
    placeMethods(PANELS[activeIndex]);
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
      activateTabData(t);
    } else if (t !== TAB_ORDER[0] && !document.body.classList.contains("load-failed")) {
      document.querySelector(`.panel[data-panel="${t}"]`)?.setAttribute("aria-busy", "true");
    }
    if (tabLens) scheduleTabLens();
    const btn = document.querySelector(`.tab-btn[data-tab="${t}"]`);
    if (btn && !pagerLive()) requestAnimationFrame(() => {
      const strip = btn.parentElement;
      if (!strip || strip.scrollWidth <= strip.clientWidth + 1) return;
      btn.scrollIntoView({ block: "nearest", inline: "center", behavior: SCROLL_BEHAVIOR });
    });
    const want = t === TAB_ORDER[0] ? "" : "#" + t;
    if ((location.hash || "") !== want) {
      history.replaceState(null, "", want || location.pathname + location.search);
    }
    clearTimeout(setActiveButton._metaTimer);
    setActiveButton._metaTimer = setTimeout(updatePageMeta, 80);
  }

  let pagerIndex = 0;

  const tabButtons = Array.from(document.querySelectorAll(".tab-btn"));
  const tabStrip = tabButtons[0]?.parentElement;
  const tabLens = tabStrip && document.createElement("span");
  if (tabLens) {
    tabLens.className = "tab-lens";
    tabLens.setAttribute("aria-hidden", "true");
    tabStrip.append(tabLens);
  }
  // Capture the source before a filter or sort can rebuild its buttons.
  // The destination owns the decoration only for the duration of the move.
  document.addEventListener("click", event => {
    const button = event.target.closest?.(".filter-tab, .mkt-seg-btn, .review-switch button, .sort-btn");
    if (!button || !button.animate || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const table = button.closest("table");
    const group = button.matches(".sort-btn") ? table?.parentElement.parentElement : button.parentElement;
    if (!group || group.id === "equity-bench-toggles") return;
    const selected = table && button.matches(".sort-btn")
      ? 'th:is([aria-sort="ascending"], [aria-sort="descending"]) .sort-btn'
      : ':scope > :is(.filter-tab[aria-pressed="true"], .mkt-seg-btn.active, button[aria-pressed="true"])';
    const previous = group.querySelector(selected);
    if (!previous || previous === button) return;
    const from = previous.getBoundingClientRect();
    requestAnimationFrame(() => {
      const target = group.querySelector(selected);
      if (!target || target === previous || !from.width || target.matches(".lens-moving")) return;
      const to = target.getBoundingClientRect();
      if (!to.width || Math.abs(to.top - from.top) > to.height / 2) return;
      const slide = document.createElement("span");
      slide.className = "selection-slide";
      slide.setAttribute("aria-hidden", "true");
      target.classList.add("lens-moving");
      target.append(slide);
      const dx = from.left - to.left + (from.width - to.width) / 2;
      const motion = slide.animate([
        { transform: `translateX(${dx}px) scaleX(${from.width / to.width})` },
        { transform: "none" },
      ], { duration: 160, easing: "ease-out" });
      motion.oncancel = motion.onfinish = () => {
        slide.remove();
        target.classList.remove("lens-moving");
      };
    });
  }, true);

  let lensReady = false, lensFrame = 0;
  function positionTabLens() {
    if (!tabLens || !tabStrip) return;
    const active = tabStrip.querySelector(".tab-btn.active");
    if (!active) return;
    const stripRect = tabStrip.getBoundingClientRect();
    const btnRect = active.getBoundingClientRect();
    if (btnRect.width < 2) return;
    const border = parseFloat(getComputedStyle(tabStrip).borderLeftWidth) || 0;
    const width = btnRect.width;
    const x = btnRect.left - stripRect.left - border + tabStrip.scrollLeft;
    tabLens.style.width = width + "px";
    tabLens.style.transform = `translateX(${x}px)`;
    if (!lensReady) {
      lensReady = true;
      requestAnimationFrame(() => tabStrip.classList.add("is-lens-ready"));
    }
  }
  function scheduleTabLens() {
    if (lensFrame) return;
    lensFrame = requestAnimationFrame(() => {
      lensFrame = 0;
      positionTabLens();
    });
  }
  if (tabLens) {
    scheduleTabLens();
    window.addEventListener("resize", scheduleTabLens, { passive: true });
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(scheduleTabLens);
  }
  let tabCenters = [], pageWidth = 1, stripWidth = 0, stripViewport = 0;
  let navFrame = 0, navNeedsMeasure = false;
  function measureMobileNav() {
    if (!pagerLive() || !tabStrip) return;
    pageWidth = pager.clientWidth || 1;
    tabCenters = tabButtons.map(button => button.offsetLeft + button.offsetWidth / 2);
    stripWidth = tabStrip.scrollWidth;
    stripViewport = tabStrip.clientWidth;
    paintMobileNav();
  }
  function paintMobileNav() {
    if (!pagerLive()) return;
    if (!tabCenters.length) {
      if (!tabStrip) return;
      pageWidth = pager.clientWidth || 1;
      tabCenters = tabButtons.map(button => button.offsetLeft + button.offsetWidth / 2);
      stripWidth = tabStrip.scrollWidth;
      stripViewport = tabStrip.clientWidth;
      if (!tabCenters.length) return;
    }
    const progress = Math.max(0, Math.min(TAB_ORDER.length - 1, pager.scrollLeft / pageWidth));
    const lo = Math.floor(progress), hi = Math.min(lo + 1, tabCenters.length - 1);
    const center = tabCenters[lo] + (tabCenters[hi] - tabCenters[lo]) * (progress - lo);
    const nearest = Math.round(progress);
    if (tabLens) {
      const width = tabButtons[lo].offsetWidth * (hi - progress)
        + tabButtons[hi].offsetWidth * (1 - hi + progress);
      tabLens.style.width = width + "px";
      tabLens.style.transform = `translateX(${center - width / 2}px)`;
    }
    tabButtons.forEach((button, i) => {
      button.classList.toggle("active", i === nearest);
      button.tabIndex = i === nearest ? 0 : -1;
      button.setAttribute("aria-selected", i === nearest ? "true" : "false");
    });
    if (stripWidth > stripViewport) {
      tabStrip.scrollLeft = Math.max(0, Math.min(stripWidth - stripViewport,
        center - stripViewport / 2));
    }
  }
  function scheduleMobileNav() {
    if (navFrame) return;
    navFrame = requestAnimationFrame(() => {
      navFrame = 0;
      if (navNeedsMeasure) {
        navNeedsMeasure = false;
        measureMobileNav();
      } else {
        paintMobileNav();
      }
    });
  }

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
      pager.scrollTo({ left: pagerPageLeft(idx), behavior: "auto" });
    } else if (from !== t && window.scrollY > 0) {
      window.scrollTo({ top: 0, behavior: "auto" });
    }
    setActiveButton(t);          // desktop / immediate highlight; scroll listener re-confirms
    return true;
  }
  const brandHome = document.querySelector(".brand-home");
  if (brandHome) {
    brandHome.addEventListener("click", e => {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
      e.preventDefault();
      if (currentTab() === TAB_ORDER[0]) {
        const panel = document.querySelector(`.panel[data-panel="${TAB_ORDER[0]}"]`);
        (pagerLive() && panel ? panel : window).scrollTo({ top: 0, behavior: SCROLL_BEHAVIOR });
      } else {
        goToTab(TAB_ORDER[0]);
      }
    });
  }

  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      if (btn.dataset.tab === currentTab()) {
        const panel = document.querySelector(`.panel[data-panel="${btn.dataset.tab}"]`);
        (pagerLive() && panel ? panel : window).scrollTo({ top: 0, behavior: SCROLL_BEHAVIOR });
      }
      goToTab(btn.dataset.tab);
    });
  });

  document.addEventListener("click", event => {
    const summary = event.target.closest?.("summary");
    const fold = summary?.parentElement;
    if (!fold || fold.tagName !== "DETAILS" || fold.open) return;
    fold.setAttribute("data-opening", "");
    setTimeout(() => fold.removeAttribute("data-opening"), 400);
  });

  const MARK_SKIP = "time, .muted, .sr-only, [class*='asof'], [class*='-time'], [class*='-age'], #last-updated";
  const MARK_LIMIT = 24;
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
  function _parseNumText(str) {
    const clean = String(str || "").replace(/[,$%HK\s]/g, "").replace("−", "-");
    const m = clean.match(/-?\d+(?:\.\d+)?/);
    return m ? Number(m[0]) : NaN;
  }
  function _markChangedFigures(panel, before) {
    const changed = [];
    _figures(panel).forEach((el, key) => {
      const next = _ownText(el);
      if (before.has(key) && before.get(key) !== next) {
        const a = _parseNumText(before.get(key));
        const b = _parseNumText(next);
        const dir = Number.isFinite(a) && Number.isFinite(b) && a !== b
          ? (b > a ? "is-sliding-up" : "is-sliding-down") : "";
        changed.push([el, dir]);
      }
    });
    if (!changed.length || changed.length > MARK_LIMIT) return;
    const fresh = changed.filter(([el]) => !el.classList.contains("is-changed"));
    if (!fresh.length) return;
    fresh.forEach(([el, dir]) => {
      el.classList.add("is-changed");
      if (dir) el.classList.add(dir);
    });
    clearTimeout(_markClear);
    _markClear = setTimeout(() => panel.querySelectorAll(".is-changed").forEach(
      el => el.classList.remove("is-changed", "is-sliding-up", "is-sliding-down")), 1700);
  }

  // Layout coordinates, including the visible slice after pinch zoom.
  function floatBounds() {
    const v = window.visualViewport;
    const gutter = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--gutter")) || 12;
    const x = v?.offsetLeft || 0, y = v?.offsetTop || 0;
    const width = Math.min(document.documentElement.clientWidth, v?.width || innerWidth);
    return { left: x + gutter, right: x + width - gutter, top: y + 8, bottom: y + (v?.height || innerHeight) - 8 };
  }

  function alignFloat(element, anchor, bounds, centered = false, cap = Infinity) {
    element.style.maxWidth = Math.min(cap, bounds.right - bounds.left) + "px";
    element.style.minWidth = Math.min(156, bounds.right - bounds.left) + "px";
    // offsetWidth ignores the entrance scale.
    const width = element.offsetWidth;
    const preferred = centered ? anchor.left + (anchor.width - width) / 2 : anchor.right - width;
    const left = Math.max(bounds.left, Math.min(bounds.right - width, preferred));
    if (centered) element.style.left = left + "px";
    else element.style.right = (anchor.right - left - width) + "px";
    return left;
  }

  function watchViewport(update) {
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, { passive: true, capture: true });
    window.visualViewport?.addEventListener("resize", update);
    window.visualViewport?.addEventListener("scroll", update);
  }

  const siteMenu = document.getElementById("site-menu");
  if (siteMenu) {
    const siteMenuScrim = document.getElementById("site-menu-scrim");
    const panel = siteMenu.querySelector(".site-menu-panel");
    const positionSiteMenu = () => {
      if (!siteMenu.open || !panel) return;
      const bounds = floatBounds();
      const anchor = siteMenu.getBoundingClientRect();
      alignFloat(panel, anchor, bounds);
      const panelTop = anchor.top + panel.offsetTop;
      panel.style.maxHeight = Math.max(0, bounds.bottom - panelTop) + "px";
    };
    watchViewport(positionSiteMenu);
    const syncSiteMenuScrim = () => {
      positionSiteMenu();
      if (siteMenuScrim) siteMenuScrim.hidden = !siteMenu.open;
    };
    siteMenu.addEventListener("toggle", syncSiteMenuScrim);
    syncSiteMenuScrim();
    // Keep the menu stable until the pressed target receives its click.
    const closeSiteMenu = () => {
      siteMenu.open = false;
      syncSiteMenuScrim();
    };
    document.addEventListener("click", e => {
      if (siteMenu.open && !siteMenu.contains(e.target)) closeSiteMenu();
    });
    siteMenu.querySelectorAll(".site-menu-item").forEach(link => {
      link.addEventListener("click", closeSiteMenu);
    });
    siteMenu.addEventListener("keydown", e => {
      if (e.key === "Escape" && siteMenu.open) {
        e.preventDefault();
        closeSiteMenu();
        const summary = siteMenu.querySelector("summary");
        if (summary) summary.focus();
      }
    });
  }

  if (pager) {
    let settleTimer = 0, chartTimer = 0;
    let gestureActive = false;
    const supportsScrollEnd = "onscrollend" in pager;

    navNeedsMeasure = true;
    scheduleMobileNav();
    window.addEventListener("resize", () => {
      navNeedsMeasure = true;
      scheduleMobileNav();
    }, { passive: true });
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
      pager.addEventListener("scroll", scheduleFallbackSettle, { passive: true });
    }
  }

  document.addEventListener("keydown", e => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    if (!tabButtons.includes(e.target)) return;
    const at = tabButtons.indexOf(e.target);
    const count = tabButtons.length;
    const next = { Home: 0, End: count - 1, ArrowLeft: (at + count - 1) % count,
                   ArrowRight: (at + 1) % count }[e.key];
    if (!Number.isInteger(next)) return;
    e.preventDefault();
    goToTab(TAB_ORDER[next]);
    tabButtons[next].focus();
  });

  function activateTab(t) { return goToTab(t); }

  function ensurePageMeta(panel) {
    const targets = panel ? [panel] : PANELS;
    targets.forEach(p => {
      const h2 = p.querySelector(":scope > h2");
      if (!h2) return;
      if (!h2.hasAttribute("tabindex")) h2.setAttribute("tabindex", "-1");
      if (h2.nextElementSibling?.classList.contains("page-meta")) return;
      const meta = document.createElement("p");
      meta.className = "page-meta";
      meta.id = "page-meta-" + p.dataset.panel;
      h2.after(meta);
    });
  }

  function updatePageMeta(onlyTab) {
    const tab = onlyTab || currentTab();
    const activePanel = document.querySelector(`.panel[data-panel="${tab}"]`);
    ensurePageMeta(activePanel);
    const text = selector =>
      document.querySelector(selector)?.textContent.replace(/\s+/g, " ").trim() || "";
    const set = (t, value) => {
      const el = document.getElementById("page-meta-" + t);
      if (el && el.textContent !== value) el.textContent = value;
    };
    if (tab === "hero") {
      set("hero", [
        text("#hero-pnl") ? `总盈亏 ${text("#hero-pnl")}` : "",
      ].filter(Boolean).join(" · ") || "组合 · 今日异动");
    } else if (tab === "drill") {
      const filters = document.getElementById("book-filters");
      set("drill", filters?.dataset.meta || "持仓 · 今日异动");
    } else if (tab === "risk") {
      const n = document.querySelectorAll("#panel-risk #guardrail-list .risk-alert").length;
      set("risk", [
        n ? `触发 ${n}` : "",
        text("#lev-regime-label"),
      ].filter(Boolean).join(" · ") || "风控规则 · 市场环境 · 再入场");
    } else if (tab === "market") {
      set("market", [text("#market-asof"), "宏观与情绪 · 盘面"].filter(Boolean).join(" · "));
    } else if (tab === "plan") {
      const n = document.querySelectorAll("#panel-plan .pt-row").length;
      set("plan", [n ? `${n} 条计划` : "", "触发位 · 加仓面 · 时间线"].filter(Boolean).join(" · "));
    } else if (tab === "reflect") {
      set("reflect", [
        text("#kpi-totalret") ? `总回报 ${text("#kpi-totalret")}` : "",
        text("#brier-val") ? `Brier ${text("#brier-val")}` : "",
      ].filter(Boolean).join(" · ") || "回报 · 自评 · 决策 · 账本");
    }
  }
  window.updatePageMeta = updatePageMeta;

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

  DESKTOP_MQ.addEventListener("change", () => {
    placeMethods(document.querySelector(".panel.active"));
    if (DATA && DESKTOP_MQ.matches && !document.getElementById("build-status")?.hasChildNodes()) {
      renderBuildStatus();
    }
    if (DATA) ensureVisibleCharts();
  });

  const shadowPortfolioToggle = document.getElementById("shadow-portfolio-toggle");
  if (shadowPortfolioToggle) {
    shadowPortfolioToggle.addEventListener("click", () => {
      setShadowPortfolioExpanded(shadowPortfolioToggle.getAttribute("aria-expanded") !== "true");
    });
  }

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
    if (b?.dataset.period && b.dataset.period !== PNL_PERIOD) {
      PNL_PERIOD = b.dataset.period;
      document.querySelectorAll(".mkt-seg-btn[data-period]").forEach(button => {
        button.classList.toggle("active", button === b);
        button.setAttribute("aria-pressed", String(button === b));
      });
      renderDailyPnlChart();
    }
    const jump = e.target.closest("[data-jump-tab]");
    if (jump && jump.dataset.jumpTab) goToTab(jump.dataset.jumpTab);
  });

  let LAST_LOADED_AT = null;
  let AUTO_REFRESH_TIMER = null;
  const SIDECAR_TAB = {
    macro: "market", sentiment: "market", influencer_feed: "market",
    us_news_digest: "market", em_news: ["market", "drill"],
    decision_audit: "reflect", decision_map: "reflect", shadow_portfolio: "drill",
    brief_projection: "drill",
    decision_trail: ["drill", "plan", "reflect"],
    evidence: "reflect",
  };
  // Heavy optional sidecar (~280-494 KB): never block Holdings first paint or
  // eager warmup; load on demand when the user opens #changes / Policy Simulation.
  const DEFERRED_SIDECARS = new Set(["shadow_portfolio"]);
  const SIDECAR_STATE = new Map();
  let TAB_ACTIVATION_VERSION = 0;
  let DETAIL_RENDERERS_PROMISE = null;
  let CHARTS_RUNTIME_PROMISE = null;
  const CHART_TABS = new Set(["drill", "risk", "reflect"]);
  let OVERVIEW_DATA = null;
  let FULL_DASHBOARD = null;
  let FULL_DASHBOARD_INFLIGHT = null;
  let FULL_DASHBOARD_SPARE = null;
  let OVERVIEW_FROM_LIVE = false;

  // ── Stale-While-Revalidate Client Cache (instant repeat loads & tab switches) ──
  const IS_RELOAD = (() => {
    try {
      const nav = performance.getEntriesByType?.("navigation")?.[0];
      return nav ? nav.type === "reload" : false;
    } catch (_) { return false; }
  })();
  const SWR_PREFIX = "clawock:swr:v1:" + (location.origin || "") + (location.pathname || "/") + ":";
  const SWR_MAX_AGE_MS = 6 * 60 * 60 * 1000;
  const SWR_MAX_BYTES = 240000;
  function _swrRead(storage, key) {
    try {
      const raw = storage.getItem(SWR_PREFIX + key);
      if (!raw) return null;
      const entry = JSON.parse(raw);
      if (!entry || !entry.ts || Date.now() - entry.ts > SWR_MAX_AGE_MS) return null;
      return entry.value || null;
    } catch (_) { return null; }
  }
  function _swrWrite(storage, key, value) {
    try {
      const payload = JSON.stringify({ ts: Date.now(), value });
      if (payload.length > SWR_MAX_BYTES) return;
      storage.setItem(SWR_PREFIX + key, payload);
    } catch (_) {}
  }
  function _swrHydrateOverview() {
    if (IS_RELOAD) return null;
    const cached = _swrRead(localStorage, "overview");
    if (!cached || cached.schema_version !== 1 || cached.projection !== "overview" || !_generation(cached)) {
      return null;
    }
    return cached;
  }
  function _swrHydrateDashboard(generation) {
    if (IS_RELOAD) return null;
    const cached = _swrRead(sessionStorage, "dashboard:" + generation);
    if (!cached || _generation(cached) !== generation) return null;
    return _unpackSnapshots(cached);
  }
  function _swrHydrateSidecar(k, generation) {
    if (IS_RELOAD || DEFERRED_SIDECARS.has(k)) return null;
    return _swrRead(sessionStorage, "sc:" + generation + ":" + k);
  }

  const DATA_PLANE_ORIGIN = "https://raw.githubusercontent.com/KCNyu/clawock/data-plane/";
  const DATA_PLANE_FILES = new Set([
    "dashboard", "overview",
    "brief_projection", "decision_audit", "decision_map", "decision_trail",
    "em_news", "evidence", "influencer_feed", "macro", "sentiment",
    "shadow_portfolio", "us_news_digest",
  ]);
  let LIVE_ORIGIN = null;
  let LIVE_ORIGIN_BLOCKED = false;

  function _isLiveUrl(url) {
    return url.startsWith(DATA_PLANE_ORIGIN);
  }

  function _blockLiveOrigin() {
    LIVE_ORIGIN_BLOCKED = true;
    LIVE_ORIGIN = null;
  }

  const LIVE_FETCH_TIMEOUT_MS = 8000;
  async function _fetchText(url, init) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), LIVE_FETCH_TIMEOUT_MS);
    try {
      const response = await fetch(url, { ...init, signal: controller.signal });
      return {
        ok: response.ok, status: response.status,
        text: response.ok ? await response.text() : null,
      };
    } finally {
      clearTimeout(timer);
    }
  }

  async function _fetchJson(url, init) {
    const res = await _fetchText(url, init);
    return {
      ok: res.ok, status: res.status,
      value: res.ok ? JSON.parse(res.text) : null,
    };
  }

  function _dataUrl(name, bust) {
    const relative = "assets/data/" + name + ".json";
    if (LIVE_ORIGIN && DATA_PLANE_FILES.has(name)) return LIVE_ORIGIN + relative;
    return relative + (bust || "");
  }

  function _generation(value) {
    return value && (value.generation_id || value.generated_at);
  }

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
    if (!triggeredByUser) {
      const cached = _swrHydrateDashboard(generation);
      if (cached) {
        FULL_DASHBOARD = cached;
        return Promise.resolve(cached);
      }
    }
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
        error.liveOrigin = live;
        throw error;
      }
      const rawValue = response.value;
      const value = _unpackSnapshots(rawValue);
      if (_generation(value) !== generation) {
        const crossOrigin = live && !OVERVIEW_FROM_LIVE;
        const current = _generation(OVERVIEW_DATA);
        const superseded = current !== generation;
        if (superseded && _generation(value) === current) FULL_DASHBOARD = value;
        else if (crossOrigin) FULL_DASHBOARD_SPARE = value;
        if (!retry && !crossOrigin && !superseded) return fetchGeneration(true);
        const error = new Error(
          `dashboard generation mismatch: wanted ${generation}, got ${_generation(value)}`);
        error.incompleteGeneration = live || superseded;
        throw error;
      }
      if (_generation(OVERVIEW_DATA) === generation) {
        FULL_DASHBOARD = value;
        _swrWrite(sessionStorage, "dashboard:" + generation, value);
      }
      return value;
    };
    const promise = fetchGeneration(false).finally(() => {
      if (FULL_DASHBOARD_INFLIGHT?.promise === promise) FULL_DASHBOARD_INFLIGHT = null;
    });
    FULL_DASHBOARD_INFLIGHT = { generation, promise };
    return promise;
  }

  function _loadChartsRuntime() {
    if (typeof window.createNativeEquityChart === "function") return Promise.resolve();
    if (CHARTS_RUNTIME_PROMISE) return CHARTS_RUNTIME_PROMISE;
    CHARTS_RUNTIME_PROMISE = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "assets/js/dashboard.charts.js";
      script.async = true;
      script.onload = () => typeof window.createNativeEquityChart === "function"
        ? resolve()
        : reject(new Error("charts runtime registration failed"));
      script.onerror = () => reject(new Error("charts runtime load failed"));
      document.head.appendChild(script);
    }).catch(error => {
      CHARTS_RUNTIME_PROMISE = null;
      throw error;
    });
    return CHARTS_RUNTIME_PROMISE;
  }

  function _loadTabRuntime(t) {
    if (t === "hero") return Promise.resolve();
    const tasks = [];
    if (!hasTabRenderer(t)) {
      if (!DETAIL_RENDERERS_PROMISE) {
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
      }
      tasks.push(DETAIL_RENDERERS_PROMISE);
    }
    if (CHART_TABS.has(t)) tasks.push(_loadChartsRuntime());
    return tasks.length ? Promise.all(tasks) : Promise.resolve();
  }

  function _sidecarsForTab(t, includeDeferred = false) {
    return Object.keys(SIDECAR_TAB).filter(k =>
      [].concat(SIDECAR_TAB[k]).includes(t) && (includeDeferred || !DEFERRED_SIDECARS.has(k)));
  }

  function _loadDeferredSidecar(k, tab) {
    const state = _sidecarState(k);
    if (state.ready && !state.stale) return Promise.resolve(false);
    return _fetchSidecar(k, false, Date.now()).then(changed => {
      if (changed && DATA) {
        _applySidecars(DATA);
        if (currentTab() === tab && typeof refreshTab === "function") {
          refreshTab(tab);
          ensureTabCharts(tab);
        }
      }
      return changed;
    });
  }
  window._loadDeferredSidecar = _loadDeferredSidecar;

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
      if (state.ready && !state.inFlight) state.stale = true;
    });
  }

  function _fetchSidecar(k, triggeredByUser, requestStamp, { sameOrigin = false } = {}) {
    const state = _sidecarState(k);
    if (state.inFlight) return state.inFlight;
    if (state.ready && !state.stale) return Promise.resolve(false);
    const gen = _generation(OVERVIEW_DATA || DATA);
    if (!triggeredByUser && gen && !state.ready) {
      const cached = _swrHydrateSidecar(k, gen);
      if (cached) {
        state.value = cached;
        state.serialized = JSON.stringify(cached);
        state.ready = true;
        state.stale = false;
        state.failed = false;
        return Promise.resolve(true);
      }
    }

    const bust = triggeredByUser ? "?t=" + requestStamp : "";
    const init = { cache: triggeredByUser ? "no-store" : "no-cache" };
    const load = async () => {
      const url = sameOrigin ? "assets/data/" + k + ".json" + bust : _dataUrl(k, bust);
      try {
        const response = await _fetchText(url, init);
        if (response.ok) return response.text;
        state.reason = "HTTP " + response.status;
      } catch (error) {
        state.reason = failureReason(error);
        if (!_isLiveUrl(url)) return null;
      }
      if (!_isLiveUrl(url)) return null;
      try {
        const response = await _fetchText("assets/data/" + k + ".json" + bust, init);
        if (!response.ok) state.reason = "HTTP " + response.status;
        return response.ok ? response.text : null;
      } catch (error) {
        state.reason = failureReason(error);
        return null;
      }
    };
    state.inFlight = load()
      .then(raw => {
        if (raw === null) {
          state.failed = true;
          return false;
        }
        const changed = !state.ready || raw !== state.serialized;
        if (changed) {
          state.value = JSON.parse(raw);
          state.serialized = raw;
        }
        state.ready = true;
        state.stale = false;
        state.failed = false;
        const curGen = _generation(OVERVIEW_DATA || DATA);
        if (curGen && !DEFERRED_SIDECARS.has(k)) _swrWrite(sessionStorage, "sc:" + curGen + ":" + k, state.value);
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
    // Share in-flight requests, but leave network slots for the active renderer.
    const pending = [...keys];
    const worker = async () => {
      let changed = false;
      while (pending.length) {
        const result = await _fetchSidecar(pending.shift(), triggeredByUser, requestStamp);
        changed ||= result;
      }
      return changed;
    };
    const results = await Promise.all(Array.from({ length: Math.min(4, keys.length) }, worker));
    return results.some(Boolean);
  }

  function _panelErrorBox(panel) {
    return panel.querySelector(":scope > .panel-load-error");
  }

  function _lockLoadingBtn(btn) {
    if (!btn) return () => {};
    const w = btn.getBoundingClientRect().width;
    if (w > 0) btn.style.minWidth = Math.ceil(w) + "px";
    btn.disabled = true;
    btn.setAttribute("aria-busy", "true");
    return () => {
      btn.disabled = false;
      btn.removeAttribute("aria-busy");
      btn.style.minWidth = "";
    };
  }

  function _showPanelLoadError(panel, t, kind = "page", reason = "") {
    if (!panel) return;
    const messages = {
      page: "刷新失败 · 沿用上次数据",
      retained: "部分刷新失败 · 沿用上次数据",
      missing: "部分数据未能载入",
    };
    if (!panel.dataset.painted && kind === "page") {
      messages.page = "数据未载入";
    }
    const detail = [reason, dhHktClock(new Date()) + " HKT"].filter(Boolean).join(" · ");
    const existing = _panelErrorBox(panel);
    if (existing) {
      existing.title = detail;
      existing.querySelector("span").textContent = messages[kind];
      return;
    }
    const box = document.createElement("div");
    box.className = "panel-load-error";
    box.title = detail;
    box.setAttribute("role", "status");
    const text = document.createElement("span");
    text.textContent = messages[kind];
    const retry = document.createElement("button");
    retry.type = "button";
    retry.className = "panel-load-retry btn btn--secondary btn--sm";
    retry.textContent = "重试";
    retry.addEventListener("click", () => {
      const unlock = _lockLoadingBtn(retry);
      Promise.resolve(activateTabData(t, true)).finally(unlock);
    });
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
      _showPanelLoadError(panel, t, kind, failures[0].reason);
    } else {
      _clearPanelLoadError(panel);
    }
  }

  function _paintActivatedTab(t, force = false) {
    if (!DATA || currentTab() !== t) return;
    if (force && typeof refreshTab === "function") refreshTab(t);
    else renderTab(t);
    ensureTabCharts(t);
    updatePageMeta();
    const panel = document.querySelector(`.panel[data-panel="${t}"]`);
    if (panel) markPainted(panel);
    _syncPanelSidecarError(t, panel);
    if (!pagerLive()) requestAnimationFrame(() =>
      requestAnimationFrame(syncChartSizes));
  }

  function activateTabData(t, triggeredByUser = false, recovery = 0) {
    const version = ++TAB_ACTIVATION_VERSION;
    const keys = _sidecarsForTab(t);
    const needsFetch = keys.some(k => {
      const state = _sidecarState(k);
      return !state.ready || state.stale || state.inFlight;
    });
    const panel = document.querySelector(`.panel[data-panel="${t}"]`);
    const needsRuntime = !hasTabRenderer(t) || (CHART_TABS.has(t) && typeof window.createNativeEquityChart !== "function");
    const generation = _generation(OVERVIEW_DATA || DATA);
    const needsFull = t !== "hero" && _generation(FULL_DASHBOARD) !== generation;
    const applyCore = () => {
      if (t === "hero" && OVERVIEW_DATA) DATA = OVERVIEW_DATA;
      else if (t !== "hero" && FULL_DASHBOARD) DATA = FULL_DASHBOARD;
    };
    const paintable = !needsRuntime && !needsFull &&
      keys.every(k => _sidecarState(k).ready);
    if (!paintable && panel) panel.setAttribute("aria-busy", "true");
    if (paintable) {
      applyCore();
      _applySidecars(DATA);
      _paintActivatedTab(t);
      if (!needsFetch) return;
      return _loadTabSidecars(t, triggeredByUser).then(sidecarsChanged => {
        if (version !== TAB_ACTIVATION_VERSION || !DATA) return;
        if (sidecarsChanged) _applySidecars(DATA);
        if (currentTab() !== t) return;
        if (sidecarsChanged) _paintActivatedTab(t, true);
        else _syncPanelSidecarError(t, panel);
      });
    }
    const coreReadyPromise = Promise.all([
      _loadTabRuntime(t),
      needsFull
        ? _loadFullDashboard(generation, triggeredByUser)
        : Promise.resolve(FULL_DASHBOARD),
    ]);
    const sidecarsPromise = _loadTabSidecars(t, triggeredByUser);

    // Progressive core paint: show real content as soon as dashboard.json +
    // renderer arrive (eliminates blank skeleton wait while lightweight sidecars
    // finish streaming), keeping aria-busy until sidecars settle so tests stay deterministic.
    if (keys.length && panel && panel.dataset.painted !== "true") {
      coreReadyPromise.then(() => {
        if (version !== TAB_ACTIVATION_VERSION || !DATA || currentTab() !== t) return;
        applyCore();
        _applySidecars(DATA);
        renderTab(t);
        ensureTabCharts(t);
        panel.dataset.painted = "true";
      }).catch(() => {});
    }

    return Promise.all([coreReadyPromise, sidecarsPromise])
      .then(([, sidecarsChanged]) => {
        if (version !== TAB_ACTIVATION_VERSION || !DATA) return;
        applyCore();
        _applySidecars(DATA);
        if (currentTab() !== t) return;
        _paintActivatedTab(t, !!sidecarsChanged);
      })
      .catch(error => {
        if (version !== TAB_ACTIVATION_VERSION) return;
        if (recovery < 2 && (error?.liveOrigin || error?.incompleteGeneration)) {
          return _resyncPair(error).then(() => {
            if (version === TAB_ACTIVATION_VERSION && currentTab() === t) {
              return activateTabData(t, triggeredByUser, recovery + 1);
            }
          });
          return;
        }
        console.error(error);
        if (!panel) return;
        panel.removeAttribute("aria-busy");
        _showPanelLoadError(panel, t, "page", failureReason(error));
      });
  }

  let PAIR_RESYNC = null;
  function _resyncPair(error) {
    if (error.liveOrigin) _blockLiveOrigin();
    if (!PAIR_RESYNC) {
      PAIR_RESYNC = loadData(false, true).finally(() => { PAIR_RESYNC = null; });
    }
    return PAIR_RESYNC;
  }

  let DETAIL_PATH_WARMED = false;
  function _warmDetailPath() {
    if (DETAIL_PATH_WARMED || !OVERVIEW_DATA) return;
    const connection = navigator.connection;
    if (connection && (connection.saveData || /(^|-)2g$/.test(connection.effectiveType || ""))) return;
    DETAIL_PATH_WARMED = true;
    // Warm detail renderers + lightweight charts runtime (NOT echarts.min.js).
    if (!hasTabRenderer(TAB_ORDER[1]) && !DETAIL_RENDERERS_PROMISE) {
      DETAIL_RENDERERS_PROMISE = new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = "assets/js/dashboard.render.js";
        script.async = true;
        script.onload = () => hasTabRenderer(TAB_ORDER[1])
          ? resolve()
          : reject(new Error("detail renderer registration failed"));
        script.onerror = () => reject(new Error("detail renderer load failed"));
        document.head.appendChild(script);
      }).catch(() => { DETAIL_RENDERERS_PROMISE = null; });
    }
    _loadChartsRuntime().catch(() => {});
    // Warm dashboard.json first (highest value across all 5 detail tabs), then
    // stream lightweight sidecars in idle waves without touching 494KB shadow_portfolio.
    const warmFull = recovery => _loadFullDashboard(_generation(OVERVIEW_DATA)).catch(error => {
      if (recovery >= 2 || !(error?.liveOrigin || error?.incompleteGeneration)) return null;
      return _resyncPair(error).then(() => warmFull(recovery + 1));
    });
    (PAIR_RESYNC || Promise.resolve()).then(() => warmFull(0)).then(() => {
      const stamp = Date.now();
      for (const key of _sidecarsForTab(TAB_ORDER[1]).slice(0, 2)) {
        _fetchSidecar(key, false, stamp);
      }
      const wave2 = () => {
        for (const key of ["macro", "sentiment", "decision_trail", "decision_audit"]) {
          _fetchSidecar(key, false, Date.now());
        }
      };
      if ("requestIdleCallback" in window) requestIdleCallback(wave2, { timeout: 2000 });
      else setTimeout(wave2, 200);
    });
  }
  function _scheduleDetailWarmup() {
    document.querySelectorAll(".tab-btn:not(#tab-hero), [data-jump-tab]").forEach(el => {
      el.addEventListener("pointerdown", _warmDetailPath, { once: true, passive: true });
      el.addEventListener("pointerenter", _warmDetailPath, { once: true, passive: true });
      el.addEventListener("focus", _warmDetailPath, { once: true, passive: true });
    });
    // Safely after the 600ms eagerDetail perf window, warm the detail path so
    // the first tab switch is instant. A slow runner can observe readiness well
    // after the paint; leave room so the warmup never lands inside that window.
    setTimeout(() => {
      if ("requestIdleCallback" in window) requestIdleCallback(_warmDetailPath, { timeout: 1500 });
      else _warmDetailPath();
    }, 2000);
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

  const compactAge = window.matchMedia("(max-width: 429px)");
  compactAge.addEventListener("change", _updateAgeLabel);
  function _updateAgeLabel() {
    const el = document.getElementById("last-updated");
    if (!el || !DATA) return;
    const gen = DATA.generated_at || DATA.last_updated;
    const hkt = /^(\d{4})\/(\d{2})\/(\d{2}) (\d{2}:\d{2}) HKT$/.exec(gen || "");
    const rel = _formatRelative(hkt ? `${hkt[1]}-${hkt[2]}-${hkt[3]}T${hkt[4]}:00+08:00` : gen);
    const absTail = hkt ? `${hkt[4]} HKT`
      : Number.isFinite(Date.parse(gen)) ? dhHktClock(new Date(gen)) + " HKT" : "时间待确认";
    el.textContent = compactAge.matches ? rel : `· 生成于 ${rel} · ${absTail}`;
    el.title = hkt ? gen : Number.isFinite(Date.parse(gen)) ? dhHktDay(new Date(gen)) + " " + absTail : absTail;
  }

  function _announceDataRefresh(message) {
    const status = document.getElementById("data-refresh-status");
    if (status) status.textContent = message;
  }

  function markPainted(panel) {
    panel.dataset.painted = "true";
    panel.removeAttribute("aria-busy");
  }

  function failureReason(error) {
    if (error?.name === "AbortError") return "请求超时";
    if (error instanceof SyntaxError) return "数据格式错误";
    return /^HTTP [0-9]{3}$/.test(error?.message) ? error.message : "数据源暂不可用";
  }

  const notice = document.getElementById("load-notice");
  const noticeRetryBtn = notice.querySelector("button");
  noticeRetryBtn.addEventListener("click", () => {
    const unlock = _lockLoadingBtn(noticeRetryBtn);
    Promise.resolve(loadData(true)).finally(unlock);
  });
  let loading = false;
  async function loadData(triggeredByUser = false, resync = false) {
    if (loading && !resync) return;
    loading = true;
    notice.hidden = true;
    if (!DATA) PANELS.forEach(panel => {
      if (panel.getAttribute("aria-busy") !== "true") panel.setAttribute("aria-busy", "true");
    });
    document.body.classList.remove("load-failed");
    const age = document.getElementById("last-updated");
    if (triggeredByUser) _announceDataRefresh("正在刷新数据");
    const capsule = document.getElementById("status-capsule");
    if (capsule) {
      capsule.classList.remove("is-error", "is-fresh");
      capsule.classList.add("is-loading");
    }
    const btn = document.getElementById("refresh-btn");
    btn.classList.remove("fresh-flash", "ok-flash");
    btn.classList.add("is-loading");
    btn.disabled = true;
    btn.setAttribute("aria-busy", "true");
    try {
      let json = window.__overviewBoot && !triggeredByUser
        ? await window.__overviewBoot : null;
      delete window.__overviewBoot;
      let overviewFromLive = false;
      if (!json) {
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
      const firstLoad = DATA == null;
      const hasNew = newAt && newAt !== LAST_LOADED_AT;
      OVERVIEW_DATA = json;
      OVERVIEW_FROM_LIVE = overviewFromLive;
      _swrWrite(localStorage, "overview", json);
      let landing = currentTab();
      if (!firstLoad && !resync) _markLoadedSidecarsStale();
      if (firstLoad || hasNew) {
        do {
          landing = currentTab();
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
        const painted = document.querySelector(`.panel[data-panel="${landing}"]`);
        render(() => {
          if (currentTab() !== landing) return;
          markPainted(painted);
          _syncPanelSidecarError(landing, painted);
        });
        updatePageMeta();
        if (figuresBefore) _markWhenPainted(livePanel, figuresBefore);
        if (firstLoad) {
          const command = document.querySelector(".overview-command");
          if (command && landing === "hero") {
            command.classList.add("is-first-paint");
            setTimeout(() => command.classList.remove("is-first-paint"), 2000);
          }
        }
      }
      _updateAgeLabel();
      // Pair recovery must not paint the overview projection into a detail
      // renderer while its full snapshot is still being retried.
      if (!firstLoad && !hasNew && !resync && DATA === FULL_DASHBOARD && _sidecarsForTab(landing).length) {
        const expectedData = DATA;
        await _loadTabSidecars(landing, triggeredByUser).then(sidecarsChanged => {
          if (DATA !== expectedData || currentTab() !== landing) return;
          if (sidecarsChanged) {
            _applySidecars(DATA);
            refreshTab(landing);
          }
          const panel = document.querySelector(`.panel[data-panel="${landing}"]`);
          _syncPanelSidecarError(landing, panel);
        });
      }
      const partial = _sidecarsForTab(landing).some(k => _sidecarState(k).failed);
      if (triggeredByUser) {
        age.textContent = partial ? "部分刷新失败" : "已刷新";
        setTimeout(_updateAgeLabel, 4000);
      }
      if (capsule) {
        capsule.classList.toggle("is-fresh", !partial);
        capsule.classList.toggle("is-error", partial);
      }
      if (btn && !partial) {
        if (triggeredByUser) {
          btn.removeAttribute("disabled");
          btn.classList.add(hasNew ? "fresh-flash" : "ok-flash");
          setTimeout(() => btn.classList.remove("fresh-flash", "ok-flash"), 1800);
        } else if (hasNew) {
          btn.classList.add("fresh-flash");
          setTimeout(() => btn.classList.remove("fresh-flash"), 1500);
        }
      }
      LAST_LOADED_AT = newAt;
      if (partial) _announceDataRefresh("部分数据未载入，请重试");
      else if (!firstLoad && hasNew) {
        _announceDataRefresh(`数据已更新，生成时间 ${newAt}`);
      } else if (!firstLoad && triggeredByUser) {
        _announceDataRefresh("刷新完成，当前已是最新数据");
      }
      if (!LIVE_ORIGIN_BLOCKED) LIVE_ORIGIN = DATA_PLANE_ORIGIN;
    } catch (e) {
      if (LIVE_ORIGIN && !e?.incompleteGeneration) _blockLiveOrigin();
      console.error("Failed to load Overview projection:", e);
      const message = DATA ? "刷新失败，保留上次数据" : "数据未载入";
      if (DATA) _updateAgeLabel();
      else age.textContent = "未更新";
      notice.querySelector("span").textContent = `${message} · ${failureReason(e)}`;
      notice.title = dhHktClock(new Date()) + " HKT";
      notice.hidden = false;
      if (!DATA) PANELS.forEach(panel => panel.removeAttribute("aria-busy"));
      document.body.classList.toggle("load-failed", !DATA);
      if (capsule) capsule.classList.add("is-error");
      _announceDataRefresh(message);
    } finally {
      if (capsule) capsule.classList.remove("is-loading");
      btn.classList.remove("is-loading");
      btn.disabled = false;
      btn.removeAttribute("aria-busy");
      loading = false;
    }
  }

  function _scheduleAutoRefresh() {
    if (AUTO_REFRESH_TIMER) clearInterval(AUTO_REFRESH_TIMER);
    AUTO_REFRESH_TIMER = setInterval(() => {
      if (document.visibilityState !== "hidden") loadData(false);
    }, 60000);
    setInterval(_updateAgeLabel, 15000);
  }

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
        summary.textContent = brief.judgment_status === "invalid"
          ? "摘要未通过校验"
          : "摘要缺失";
        summary.hidden = false;
      }
      if (asOf) {
        date.textContent = `${asOf} · ${briefCardStamp(brief.generated_at)} HKT`;
        link.href = `memory/${asOf}-pre-open.html`;
      }
    } catch (_error) {
    }
  }

  let chartResizeFrame = 0;
  window.addEventListener("resize", () => {
    if (chartResizeFrame) return;
    chartResizeFrame = requestAnimationFrame(() => {
      chartResizeFrame = 0;
      syncChartSizes();
    });
  }, { passive: true });
  document.getElementById("refresh-btn").addEventListener("click", () => loadData(true));

  (function wireTableScrollEdge() {
    document.querySelectorAll(".table-wrap").forEach(w => {
      const book = w.closest("#book-card");
      const sync = () => {
        // Rubber-band scrolling can report offsets beyond either edge.
        const range = w.scrollWidth - w.clientWidth;
        const left = Math.max(0, Math.min(range, w.scrollLeft));
        w.classList.toggle("is-scrolled", left > 1);
        if (book) w.classList.toggle("has-more", range - left > 1);
      };
      w.addEventListener("scroll", sync, { passive: true });
      if (!book) return;
      // Filters and heat cells are replaced on refresh, even at a fixed viewport.
      const sizes = new ResizeObserver(sync);
      const observe = () => {
        sizes.disconnect();
        sizes.observe(w);
        for (const child of w.children) sizes.observe(child);
      };
      new MutationObserver(observe).observe(w, { childList: true, subtree: true });
      observe();
    });
  })();

  // Non-blocking undo toast for reversible actions (Principle 10)
  const ClawockToast = (function () {
    const host = document.getElementById("cw-toast");
    let timer = 0;
    function hide() {
      clearTimeout(timer);
      if (host) {
        host.hidden = true;
        host.replaceChildren();
      }
    }
    function show(message, undoFn) {
      if (!host) return;
      clearTimeout(timer);
      const msg = document.createElement("span");
      msg.textContent = message;
      const nodes = [msg];
      if (typeof undoFn === "function") {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "cw-toast-undo btn btn--ghost btn--sm";
        btn.textContent = "撤销";
        btn.addEventListener("click", () => {
          hide();
          undoFn();
        });
        nodes.push(btn);
      }
      host.replaceChildren(...nodes);
      host.hidden = false;
      timer = setTimeout(hide, 6000);
    }
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && host && !host.hidden) hide();
    });
    return { show, hide };
  })();
  window.ClawockToast = ClawockToast;

  // On-demand ⌘K / Ctrl+K quick jump & ticker search (Principles 3, 8, 11)
  (function wireCommandPalette() {
    const scrim = document.getElementById("cw-cmdk-scrim");
    const box = document.getElementById("cw-cmdk");
    const input = document.getElementById("cw-cmdk-input");
    const list = document.getElementById("cw-cmdk-list");
    const closeBtn = document.getElementById("cw-cmdk-close");
    if (!box || !input || !list) return;
    let triggerEl = null;
    let items = [];
    let selected = 0;
    let composing = false;

    function buildEntries() {
      const out = [];
      const tabLabels = {
        hero: "Overview · 总览", drill: "Holdings · 持仓", risk: "Risk · 风险",
        market: "Signals · 信号", plan: "Plan · 计划", reflect: "Reflect · 复盘",
      };
      TAB_ORDER.forEach(t => out.push({
        label: tabLabels[t] || t, kind: "视图",
        search: (t + " " + (tabLabels[t] || "")).toLowerCase(),
        run: () => goToTab(t),
      }));
      const holdings = (FULL_DASHBOARD || DATA)?.holdings || [];
      if (Array.isArray(holdings)) {
        holdings.forEach(h => {
          if (!h || !h.ticker) return;
          const label = `${h.ticker}${h.name ? " · " + h.name : ""}`;
          out.push({
            label, kind: h.market || "持仓",
            search: label.toLowerCase(),
            run: () => {
              goToTab("drill");
              setTimeout(() => window.openHoldingDrawer?.(h.ticker), 120);
            },
          });
        });
      }
      out.push(
        { label: "Briefs · 每日盘前简报", kind: "页面", search: "briefs 简报 盘前", run: () => { location.href = "briefs.html"; } },
        { label: "FAQ · 常见问题", kind: "页面", search: "faq 常见问题 帮助", run: () => { location.href = "faq.html"; } },
        { label: "刷新数据", kind: "操作", search: "refresh 刷新 数据", run: () => loadData(true) }
      );
      return out;
    }

    function renderList() {
      const q = (input.value || "").trim().toLowerCase();
      items = buildEntries().filter(it => !q || it.search.includes(q)).slice(0, 12);
      if (selected >= items.length) selected = 0;
      list.replaceChildren();
      if (!items.length) {
        const li = document.createElement("li");
        li.className = "cw-cmdk-empty";
        li.textContent = q ? `未找到「${input.value.trim()}」，试试证券代码或视图名。` : "暂无可跳转项。";
        list.appendChild(li);
        return;
      }
      items.forEach((it, idx) => {
        const li = document.createElement("li");
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "cw-cmdk-item btn btn--ghost";
        btn.setAttribute("role", "option");
        btn.setAttribute("aria-selected", String(idx === selected));
        const name = document.createElement("span");
        name.textContent = stripEmoji(it.label);
        const kind = document.createElement("span");
        kind.className = "cw-cmdk-kind";
        kind.textContent = it.kind;
        btn.append(name, kind);
        btn.addEventListener("click", () => { close(false); it.run(); });
        li.appendChild(btn);
        list.appendChild(li);
      });
    }

    function open() {
      triggerEl = document.activeElement;
      if (scrim) scrim.hidden = false;
      box.hidden = false;
      box.setAttribute("aria-hidden", "false");
      input.value = "";
      selected = 0;
      renderList();
      input.focus();
    }
    function close(restoreFocus = true) {
      if (box.hidden) return;
      box.hidden = true;
      box.setAttribute("aria-hidden", "true");
      if (scrim) scrim.hidden = true;
      if (restoreFocus && triggerEl && triggerEl.isConnected && typeof triggerEl.focus === "function") {
        triggerEl.focus({ preventScroll: true });
      }
      triggerEl = null;
    }

    input.addEventListener("compositionstart", () => { composing = true; });
    input.addEventListener("compositionend", () => { composing = false; renderList(); });
    input.addEventListener("input", () => { if (!composing) { selected = 0; renderList(); } });
    input.addEventListener("keydown", e => {
      if (composing || e.isComposing || e.keyCode === 229) return;
      if (e.key === "ArrowDown" && items.length) {
        e.preventDefault();
        selected = (selected + 1) % items.length;
        renderList();
      } else if (e.key === "ArrowUp" && items.length) {
        e.preventDefault();
        selected = (selected - 1 + items.length) % items.length;
        renderList();
      } else if (e.key === "Enter" && items[selected]) {
        e.preventDefault();
        const target = items[selected];
        close(false);
        target.run();
      } else if (e.key === "Escape") {
        e.preventDefault();
        close(true);
      }
    });
    if (closeBtn) closeBtn.addEventListener("click", () => close(true));
    if (scrim) scrim.addEventListener("click", () => close(true));
    document.addEventListener("keydown", e => {
      if (e.isComposing || e.keyCode === 229) return;
      if ((e.metaKey || e.ctrlKey) && (e.key === "k" || e.key === "K")) {
        e.preventDefault();
        if (box.hidden) open();
        else close(true);
      } else if (e.key === "Escape" && !box.hidden) {
        e.preventDefault();
        close(true);
      }
    });
  })();

  // =========================================================================
  // Shared Vanilla Interaction Primitives (Drawer, Popover, SparkHover, DragRank)
  // Reused across Holdings, Risk, Signals, and Plan — zero external dependencies.
  // =========================================================================
  const ClawockDrawer = (function () {
    const scrim = document.getElementById("cw-scrim");
    const drawer = document.getElementById("cw-drawer");
    const closeBtn = document.getElementById("cw-drawer-close");
    const titleEl = document.getElementById("cw-drawer-title");
    const kickerEl = document.getElementById("cw-drawer-kicker");
    const bodyEl = document.getElementById("cw-drawer-body");
    let triggerEl = null;
    let onCloseCb = null;
    const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

    function isOpen() {
      return Boolean(drawer && drawer.classList.contains("is-open"));
    }
    function close(restoreFocus = true) {
      if (!drawer || !isOpen()) return;
      drawer.classList.remove("is-open");
      drawer.setAttribute("aria-hidden", "true");
      drawer.inert = true;
      if (scrim) scrim.hidden = true;
      const cb = onCloseCb;
      onCloseCb = null;
      if (typeof cb === "function") cb();
      if (restoreFocus && triggerEl && triggerEl.isConnected && typeof triggerEl.focus === "function") {
        triggerEl.focus({ preventScroll: true });
      }
      triggerEl = null;
    }
    function open({ title = "详情", kicker = "", html = "", trigger = null, onClose = null } = {}) {
      if (!drawer || !bodyEl) return;
      if (typeof onCloseCb === "function") {
        const prev = onCloseCb;
        onCloseCb = null;
        prev();
      }
      triggerEl = trigger || document.activeElement;
      onCloseCb = onClose || null;
      if (titleEl) titleEl.textContent = title;
      if (kickerEl) {
        kickerEl.textContent = kicker;
        kickerEl.hidden = !kicker;
      }
      bodyEl.innerHTML = html;
      bodyEl.scrollTop = 0;
      if (scrim) scrim.hidden = false;
      drawer.inert = false;
      drawer.setAttribute("aria-hidden", "false");
      drawer.classList.add("is-open");
      if (closeBtn) closeBtn.focus({ preventScroll: true });
    }
    if (closeBtn) closeBtn.addEventListener("click", () => close(true));
    if (scrim) scrim.addEventListener("click", () => close(true));
    document.addEventListener("keydown", e => {
      if (!isOpen()) return;
      if (e.key === "Escape") {
        e.preventDefault();
        close(true);
        return;
      }
      if (e.key === "Tab" && drawer) {
        const items = [...drawer.querySelectorAll(FOCUSABLE)].filter(el => el.offsetWidth > 0 || el.offsetHeight > 0);
        if (!items.length) return;
        const first = items[0], last = items[items.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    });
    return { open, close, isOpen };
  })();
  window.ClawockDrawer = ClawockDrawer;

  const ClawockPopover = (function () {
    const pop = document.getElementById("cw-popover");
    let activeTrigger = null;
    let openTimer = 0;
    let closeTimer = 0;
    let lastClosedAt = 0;
    let lastOpenedAt = 0;
    let pinned = false;

    function hide() {
      clearTimeout(openTimer);
      clearTimeout(closeTimer);
      if (!pop || pop.hidden) return;
      pop.hidden = true;
      pop.classList.remove("is-open");
      if (activeTrigger) {
        activeTrigger.removeAttribute("aria-describedby");
        activeTrigger = null;
      }
      pinned = false;
      lastClosedAt = Date.now();
    }
    function position(trigger) {
      if (!pop || !trigger) return;
      const r = trigger.getBoundingClientRect();
      pop.hidden = false;
      const left = alignFloat(pop, r, floatBounds(), true, 340);
      const pr = { width: pop.offsetWidth, height: pop.offsetHeight };
      const spaceBelow = window.innerHeight - r.bottom;
      const placeAbove = spaceBelow < pr.height + 16 && r.top > pr.height + 16;
      const top = placeAbove ? r.top - pr.height - 8 : r.bottom + 8;
      const originX = Math.max(12, Math.min(pr.width - 12, r.left + r.width / 2 - left));
      pop.style.top = Math.round(Math.max(8, top)) + "px";
      pop.style.transformOrigin = `${Math.round(originX)}px ${placeAbove ? "100%" : "0%"}`;
    }
    function renderIntoPopover(trigger) {
      if (!pop || !trigger) return false;
      // Tiny stack segments mirror the keyboard-accessible sector rows.
      if (trigger.dataset.sectorTrigger) {
        trigger = document.getElementById(trigger.dataset.sectorTrigger);
        if (!trigger) return false;
      }
      const targetId = trigger.getAttribute("data-popover-target");
      if (targetId) {
        const src = document.getElementById(targetId);
        if (!src) return false;
        const clone = src.cloneNode(true);
        pop.replaceChildren(...clone.childNodes);
        return pop.childNodes.length > 0;
      }
      const title = trigger.getAttribute("data-pop-title") || "";
      const body = trigger.getAttribute("data-pop-body") || "";
      if (!title && !body) return false;
      const frag = document.createDocumentFragment();
      if (title) {
        const h = document.createElement("div");
        h.className = "pop-title";
        h.textContent = title;
        frag.appendChild(h);
      }
      if (body) {
        body.split("\n").filter(Boolean).forEach(line => {
          const p = document.createElement("div");
          p.className = "pop-line";
          p.textContent = line;
          frag.appendChild(p);
        });
      }
      pop.replaceChildren(frag);
      return true;
    }
    function show(trigger, { instant = false, pin = false } = {}) {
      if (!pop || !trigger) return;
      clearTimeout(closeTimer);
      clearTimeout(openTimer);
      const run = () => {
        if (!renderIntoPopover(trigger)) return;
        if (activeTrigger && activeTrigger !== trigger) activeTrigger.removeAttribute("aria-describedby");
        activeTrigger = trigger;
        pinned = pin;
        pop.toggleAttribute("data-instant", instant || Date.now() - lastClosedAt < 350);
        trigger.setAttribute("aria-describedby", "cw-popover");
        position(trigger);
        pop.classList.add("is-open");
        lastOpenedAt = Date.now();
      };
      const delay = instant || !pop.hidden || Date.now() - lastClosedAt < 350 ? 0 : 110;
      if (delay) openTimer = setTimeout(run, delay);
      else run();
    }
    const POP_SEL = "[data-sector-trigger], [data-popover-target], [data-pop-title], [data-pop-body]";
    function scheduleHide() {
      if (pinned) return;
      clearTimeout(openTimer);
      clearTimeout(closeTimer);
      closeTimer = setTimeout(hide, 120);
    }
    document.addEventListener("pointerover", e => {
      if (e.pointerType === "touch") return;
      const trigger = e.target?.closest?.(POP_SEL);
      if (!trigger) return;
      show(trigger, { pin: false });
    });
    document.addEventListener("pointerout", e => {
      if (e.pointerType === "touch") return;
      const trigger = e.target?.closest?.(POP_SEL);
      if (!trigger) return;
      if (e.relatedTarget && (trigger.contains(e.relatedTarget) || pop?.contains(e.relatedTarget))) return;
      scheduleHide();
    });
    if (pop) {
      pop.addEventListener("pointerenter", () => clearTimeout(closeTimer));
      pop.addEventListener("pointerleave", scheduleHide);
    }
    document.addEventListener("focusin", e => {
      const trigger = e.target?.closest?.(POP_SEL);
      if (!trigger) return;
      show(trigger, { instant: true, pin: false });
    });
    document.addEventListener("focusout", e => {
      const trigger = e.target?.closest?.(POP_SEL);
      if (trigger === activeTrigger && trigger?.matches("#panel-risk button[data-pop-body]")) {
        hide();
        return;
      }
      if (trigger && (!e.relatedTarget || !pop?.contains(e.relatedTarget))) scheduleHide();
    });
    document.addEventListener("click", e => {
      const trigger = e.target?.closest?.(POP_SEL);
      if (trigger) {
        if (activeTrigger === trigger && pinned && !pop.hidden) {
          hide();
          return;
        }
        show(trigger, { instant: true, pin: true });
        return;
      }
      if (pop && !pop.hidden && !pop.contains(e.target)) hide();
    });
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && pop && !pop.hidden) hide();
    });
    window.addEventListener("scroll", () => {
      if (Date.now() - lastOpenedAt < 120) return;
      hide();
    }, { passive: true, capture: true });
    watchViewport(() => {
      if (activeTrigger && !pop.hidden) position(activeTrigger);
    });
    return { show, hide };
  })();
  window.ClawockPopover = ClawockPopover;

  // Reusable custom select listbox (zero deps, keyboard + touch + ARIA + focus return)
  const ClawockSelect = (function () {
    const instances = new Set();
    let globalWired = false;

    function closeAll(except) {
      instances.forEach(inst => { if (inst !== except) inst.close(false); });
    }
    function ensureGlobal() {
      if (globalWired) return;
      globalWired = true;
      watchViewport(event => {
        for (const inst of instances)
          if (inst.isOpen() && !inst.root.contains(event.target instanceof Node ? event.target : null))
            inst.position();
      });
      document.addEventListener("pointerdown", e => {
        instances.forEach(inst => {
          if (inst.isOpen() && !inst.root.contains(e.target)) inst.close(false);
        });
      });
      document.addEventListener("keydown", e => {
        if (e.isComposing || e.keyCode === 229 || e.key !== "Escape") return;
        instances.forEach(inst => {
          if (inst.isOpen()) {
            e.preventDefault();
            e.stopPropagation();
            inst.close(true);
          }
        });
      });
    }

    function bind(root, { onSelect, defaultLabel, baseAriaLabel } = {}) {
      if (!root) return null;
      if (root._cwSelectCtrl) return root._cwSelectCtrl;
      const trigger = root.querySelector(".cw-select-btn");
      const menu = root.querySelector(".cw-select-menu");
      if (!trigger || !menu) return null;
      const labelEl = trigger.querySelector(".cw-select-label");
      const opts = () => [...menu.querySelectorAll('.cw-select-opt[role="option"]')];
      const fallbackLabel = defaultLabel || (labelEl ? labelEl.textContent.trim() : "");
      const fallbackAria = baseAriaLabel || trigger.getAttribute("aria-label") || fallbackLabel;
      let activeValue = "";
      let activeDir = "";

      const isOpen = () => !menu.hidden;
      const isBook = !!root.closest("#book-card");
      const sheetScrim = isBook ? (() => {
        const scrim = document.createElement("div");
        scrim.className = "cw-select-scrim";
        scrim.hidden = true;
        scrim.addEventListener("click", () => close());
        root.appendChild(scrim);
        return scrim;
      })() : null;

      function position() {
        const r = root.getBoundingClientRect();
        const bounds = floatBounds();
        const panel = root.closest(".panel")?.getBoundingClientRect();
        const bar = document.querySelector(".topbar")?.getBoundingClientRect();
        menu.style.removeProperty("left");
        menu.style.removeProperty("right");
        menu.style.removeProperty("maxWidth");
        menu.style.removeProperty("minWidth");
        if (isBook && window.matchMedia("(max-width: 600px)").matches) {
          menu.style.maxHeight = "min(60dvh, 360px)";
          menu.dataset.placement = "sheet";
          if (sheetScrim) sheetScrim.hidden = false;
          return;
        }
        if (sheetScrim) sheetScrim.hidden = true;
        const above = r.top - Math.max(bounds.top, panel?.top || 0, bar?.bottom || 0) - 6;
        const below = Math.min(bounds.bottom, panel?.bottom ?? Infinity) - r.bottom - 6;
        alignFloat(menu, r, bounds);
        menu.style.maxHeight = "";
        const height = menu.offsetHeight;
        const placeAbove = (isBook && above >= height) || (below < height && above > below);
        const limit = Math.max(0, Math.min(height, placeAbove ? above : below));
        menu.style.maxHeight = limit + "px";
        menu.dataset.placement = placeAbove ? "top" : "bottom";
      }

      function focusAt(index) {
        const list = opts();
        if (!list.length) return;
        const target = list[((index % list.length) + list.length) % list.length];
        target.focus({ preventScroll: true });
        const delta = target.offsetTop - menu.scrollTop;
        if (delta < 0) menu.scrollTop = target.offsetTop;
        else if (delta + target.offsetHeight > menu.clientHeight)
          menu.scrollTop += delta + target.offsetHeight - menu.clientHeight;
      }

      function sync(value = "", dir = "") {
        activeValue = value || "";
        activeDir = dir || "";
        let matchedLabel = "";
        opts().forEach(opt => {
          const isMatch = !!activeValue && opt.dataset.value === activeValue;
          opt.setAttribute("aria-selected", String(isMatch));
          const oldMark = opt.querySelector(".cw-select-mark");
          if (oldMark) oldMark.remove();
          if (isMatch) {
            matchedLabel = (opt.querySelector("span")?.textContent || opt.textContent || "").trim();
            const mark = document.createElement("span");
            mark.className = "cw-select-mark";
            mark.setAttribute("aria-hidden", "true");
            mark.textContent = (activeDir === "asc" ? "↑" : "↓");
            opt.append(mark);
          }
        });
        if (matchedLabel) {
          const arrow = activeDir === "asc" ? "↑" : "↓";
          const dirText = activeDir === "asc" ? "升序" : "降序";
          if (labelEl) labelEl.textContent = `${matchedLabel} ${arrow}`;
          trigger.dataset.active = "true";
          trigger.setAttribute("aria-label", `${fallbackAria}：当前按${matchedLabel}${dirText}`);
        } else {
          if (labelEl) labelEl.textContent = fallbackLabel;
          delete trigger.dataset.active;
          trigger.setAttribute("aria-label", fallbackAria);
        }
      }

      function open(mode = "selected") {
        closeAll(ctrl);
        if (window.ClawockPopover) window.ClawockPopover.hide();
        menu.hidden = false;
        trigger.setAttribute("aria-expanded", "true");
        position();
        const list = opts();
        let idx = 0;
        if (mode === "last") idx = Math.max(0, list.length - 1);
        else if (mode === "selected") {
          const selIdx = list.findIndex(o => o.getAttribute("aria-selected") === "true");
          idx = selIdx >= 0 ? selIdx : 0;
        }
        focusAt(idx);
      }

      function close(restoreFocus = false) {
        if (menu.hidden) return;
        menu.hidden = true;
        if (sheetScrim) sheetScrim.hidden = true;
        trigger.setAttribute("aria-expanded", "false");
        if (restoreFocus && trigger.isConnected) trigger.focus({ preventScroll: true });
      }

      function choose(opt, restoreFocus = true) {
        if (!opt) return;
        const val = opt.dataset.value || "";
        close(restoreFocus);
        if (typeof onSelect === "function") onSelect(val);
      }

      trigger.addEventListener("click", () => {
        if (isOpen()) close(false);
        else open("selected");
      });
      trigger.addEventListener("keydown", e => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.key === "ArrowDown") { e.preventDefault(); open(activeValue ? "selected" : "first"); }
        else if (e.key === "ArrowUp") { e.preventDefault(); open("last"); }
        else if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          if (isOpen()) close(true);
          else open("selected");
        } else if (e.key === "Escape" && isOpen()) {
          e.preventDefault();
          close(true);
        }
      });
      menu.addEventListener("click", e => {
        const opt = e.target.closest('.cw-select-opt[role="option"]');
        if (opt && menu.contains(opt)) choose(opt, true);
      });
      menu.addEventListener("keydown", e => {
        if (e.isComposing || e.keyCode === 229) return;
        const list = opts();
        const at = list.indexOf(document.activeElement);
        if (e.key === "ArrowDown") { e.preventDefault(); focusAt(at < 0 ? 0 : at + 1); }
        else if (e.key === "ArrowUp") { e.preventDefault(); focusAt(at < 0 ? list.length - 1 : at - 1); }
        else if (e.key === "Home") { e.preventDefault(); focusAt(0); }
        else if (e.key === "End") { e.preventDefault(); focusAt(list.length - 1); }
        else if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          if (at >= 0) choose(list[at], true);
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          close(true);
        } else if (e.key === "Tab") {
          close(false);
        }
      });
      root.addEventListener("focusout", e => {
        if (isOpen() && e.relatedTarget && !root.contains(e.relatedTarget)) close(false);
      });

      const ctrl = { root, open, close, isOpen, sync, position };
      root._cwSelectCtrl = ctrl;
      instances.add(ctrl);
      ensureGlobal();
      return ctrl;
    }

    return { bind, closeAll };
  })();
  window.ClawockSelect = ClawockSelect;

  // Shared delegated Sparkline Crosshair Scrub (Holdings 20 sparklines + Signals)
  (function wireSparkHover() {
    const tip = document.getElementById("cw-spark-tip");
    if (!tip) return;
    let activeSvg = null;

    function clear() {
      if (activeSvg) {
        const line = activeSvg.querySelector(".spark-xhair");
        const dot = activeSvg.querySelector(".spark-hover-dot");
        if (line) line.setAttribute("opacity", "0");
        if (dot) dot.setAttribute("opacity", "0");
        activeSvg = null;
      }
      tip.hidden = true;
    }
    function inspect(svg, clientX) {
      const raw = svg.getAttribute("data-spark-pts");
      if (!raw) return;
      const pts = raw.split(",").map(Number).filter(Number.isFinite);
      if (pts.length < 2) return;
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      const vb = (svg.getAttribute("viewBox") || "0 0 56 18").split(/\s+/).map(Number);
      const w = vb[2] || 56, h = vb[3] || 18;
      const ratio = clientX == null ? 1 : Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
      const idx = Math.round(ratio * (pts.length - 1));
      const min = Math.min(...pts), max = Math.max(...pts), range = max - min || 1;
      const flat = min === max;
      const padX = 2.5, padY = 2.5;
      const x = padX + (idx / (pts.length - 1)) * (w - padX * 2);
      const y = flat ? h / 2 : h - padY - ((pts[idx] - min) / range) * (h - padY * 2);
      const line = svg.querySelector(".spark-xhair");
      const dot = svg.querySelector(".spark-hover-dot");
      if (line) { line.setAttribute("x1", x.toFixed(1)); line.setAttribute("x2", x.toFixed(1)); line.setAttribute("opacity", "0.75"); }
      if (dot) { dot.setAttribute("cx", x.toFixed(1)); dot.setAttribute("cy", y.toFixed(1)); dot.setAttribute("opacity", "1"); }
      activeSvg = svg;

      const first = pts[0], cur = pts[idx];
      const deltaPct = first > 0 ? ((cur / first) - 1) * 100 : null;
      const unit = svg.getAttribute("data-spark-unit") || "";
      const label = svg.getAttribute("data-spark-label") || "走势";
      const fmtV = v => unit + (Math.abs(v) >= 100 ? fixed(v, 1) : fixed(v, 2));
      const head = document.createElement("div");
      head.className = "sp-head";
      const lblEl = document.createElement("b");
      lblEl.textContent = label;
      const stepEl = document.createElement("span");
      stepEl.textContent = `${idx + 1}/${pts.length}`;
      head.append(lblEl, stepEl);

      const valRow = document.createElement("div");
      valRow.className = "sp-val";
      valRow.append(document.createTextNode(`${fmtV(first)} → `));
      const curEl = document.createElement("b");
      curEl.textContent = fmtV(cur);
      valRow.appendChild(curEl);
      if (deltaPct != null) {
        const dEl = document.createElement("span");
        dEl.className = pnlClass(deltaPct);
        dEl.textContent = " " + fmtPct(deltaPct, 1);
        valRow.appendChild(dEl);
      }

      const rangeRow = document.createElement("div");
      rangeRow.className = "sp-range";
      rangeRow.textContent = svg.getAttribute("data-spark-flat") || `区间 ${fmtV(min)} – ${fmtV(max)}`;

      tip.replaceChildren(head, valRow, rangeRow);
      tip.hidden = false;
      positionTip(rect);
    }
    function positionTip(rect) {
      alignFloat(tip, rect, floatBounds(), true);
      const tr = tip.getBoundingClientRect();
      const top = rect.top > tr.height + 12 ? rect.top - tr.height - 8 : rect.bottom + 8;
      tip.style.top = Math.round(top) + "px";
    }
    watchViewport(() => {
      if (activeSvg && !tip.hidden) positionTip(activeSvg.getBoundingClientRect());
    });
    document.addEventListener("pointermove", e => {
      if (e.pointerType === "touch") return;
      const svg = e.target?.closest?.("svg.is-scrub-spark");
      if (!svg) { if (activeSvg) clear(); return; }
      inspect(svg, e.clientX);
    }, { passive: true });
    document.addEventListener("pointerout", e => {
      if (activeSvg && !activeSvg.contains(e.relatedTarget)) clear();
    });
    document.addEventListener("focusin", e => {
      const svg = e.target?.closest?.("svg.is-scrub-spark");
      if (svg) inspect(svg, null);
    });
    document.addEventListener("focusout", e => {
      if (activeSvg && e.target === activeSvg) clear();
    });
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && activeSvg) clear();
    });
  })();

  // Shared Draggable + Keyboard-Sortable Rank (WCAG 2.1.1 compliant + localStorage)
  window.ClawockDragRank = function initDragRank(container, storageKey) {
    if (!container || container.dataset.rankWired === "1") return;
    container.dataset.rankWired = "1";
    const items = () => [...container.querySelectorAll(":scope > [data-rank-id]")];
    function saveOrder() {
      try {
        localStorage.setItem(storageKey, JSON.stringify(items().map(el => el.dataset.rankId)));
      } catch (_) {}
    }
    function applyOrder(order) {
      if (!Array.isArray(order) || !order.length) return;
      const byId = new Map(items().map(el => [el.dataset.rankId, el]));
      const foot = container.querySelector(":scope > .expo-foot");
      order.forEach(id => {
        const el = byId.get(id);
        if (el) container.insertBefore(el, foot || null);
      });
    }
    function restoreOrder() {
      try {
        const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
        applyOrder(saved);
      } catch (_) {}
    }
    function moveItem(el, delta) {
      const list = items();
      const prevOrder = list.map(n => n.dataset.rankId);
      const idx = list.indexOf(el);
      const nextIdx = idx + delta;
      if (idx < 0 || nextIdx < 0 || nextIdx >= list.length) return false;
      const target = list[nextIdx];
      if (delta < 0) container.insertBefore(el, target);
      else container.insertBefore(el, target.nextSibling);
      saveOrder();
      const label = el.querySelector("h4")?.textContent || el.dataset.rankId;
      _announceDataRefresh(`已将${label}移至第 ${nextIdx + 1} 位`);
      window.ClawockToast?.show(`已将${label}移至第 ${nextIdx + 1} 位`, () => {
        applyOrder(prevOrder);
        saveOrder();
      });
      return true;
    }
    restoreOrder();

    container.addEventListener("keydown", e => {
      if (e.isComposing || e.keyCode === 229) return;
      const handle = e.target?.closest?.("[data-rank-handle]");
      if (!handle) return;
      const item = handle.closest("[data-rank-id]");
      if (!item) return;
      if (e.key === "ArrowUp" || e.key === "ArrowLeft") {
        e.preventDefault();
        if (moveItem(item, -1)) handle.focus();
      } else if (e.key === "ArrowDown" || e.key === "ArrowRight") {
        e.preventDefault();
        if (moveItem(item, 1)) handle.focus();
      }
    });

    let dragItem = null, startY = 0, startX = 0;
    container.addEventListener("pointerdown", e => {
      const handle = e.target?.closest?.("[data-rank-handle]");
      if (!handle || (e.pointerType === "mouse" && e.button !== 0)) return;
      const item = handle.closest("[data-rank-id]");
      if (!item) return;
      e.preventDefault();
      dragItem = item;
      startY = e.clientY;
      startX = e.clientX;
      item.classList.add("is-rank-dragging");
      try { handle.setPointerCapture(e.pointerId); } catch (_) {}
    });
    container.addEventListener("pointermove", e => {
      if (!dragItem) return;
      const dy = e.clientY - startY;
      const dx = e.clientX - startX;
      dragItem.style.transform = `translate3d(${(dx * 0.2).toFixed(1)}px, ${(dy * 0.45).toFixed(1)}px, 0)`;
      const list = items();
      const idx = list.indexOf(dragItem);
      const myRect = dragItem.getBoundingClientRect();
      const myMid = myRect.top + myRect.height / 2;
      for (let i = 0; i < list.length; i++) {
        if (i === idx) continue;
        const r = list[i].getBoundingClientRect();
        const mid = r.top + r.height / 2;
        if (i < idx && myMid < mid) {
          container.insertBefore(dragItem, list[i]);
          startY = e.clientY;
          saveOrder();
          break;
        }
        if (i > idx && myMid > mid) {
          container.insertBefore(dragItem, list[i].nextSibling);
          startY = e.clientY;
          saveOrder();
          break;
        }
      }
    });
    const finishDrag = () => {
      if (!dragItem) return;
      dragItem.classList.remove("is-rank-dragging");
      dragItem.style.transform = "";
      dragItem = null;
    };
    container.addEventListener("pointerup", finishDrag);
    container.addEventListener("pointercancel", finishDrag);
  };

  function boot() {
    ensurePageMeta(document.querySelector(".panel.active"));
    const changesFold = document.getElementById("changes");
    if (changesFold) {
      changesFold.addEventListener("toggle", () => {
        if (!changesFold.open || !changesFold.closest(".panel.active")) return;
        _loadDeferredSidecar("shadow_portfolio", "drill");
        ensureVisibleCharts();
        syncChartSizes();
      });
    }
    if (shadowPortfolioToggle) {
      shadowPortfolioToggle.addEventListener("click", () => {
        _loadDeferredSidecar("shadow_portfolio", "drill");
      });
    }
    const benchToggles = document.getElementById("equity-bench-toggles");
    if (benchToggles) {
      benchToggles.addEventListener("click", e => {
        const btn = e.target.closest("[data-bench]");
        if (!btn) return;
        const next = btn.getAttribute("aria-pressed") !== "true";
        btn.setAttribute("aria-pressed", String(next));
        setEquityBenchmarkVisibility(btn.dataset.bench, next);
      });
    }
    const riskSeg = document.getElementById("risk-dd-seg");
    if (riskSeg) {
      riskSeg.addEventListener("click", e => {
        const btn = e.target.closest("[data-risk-mkt]");
        if (!btn) return;
        riskSeg.querySelectorAll("[data-risk-mkt]").forEach(b => {
          const on = b === btn;
          b.classList.toggle("active", on);
          b.setAttribute("aria-pressed", String(on));
        });
        renderRiskDrawdownChart(btn.dataset.riskMkt);
      });
    }
    const reviews = document.querySelectorAll(".review-switch button");
    for (const button of reviews) button.addEventListener("click", () => {
      for (const item of reviews) {
        item.setAttribute("aria-pressed", String(item === button));
        document.getElementById(item.getAttribute("aria-controls")).hidden = item !== button;
      }
      const target = button.getAttribute("aria-controls");
      if (target === "self-grade-card") paintCharts("reflect");
      else if (target === "decision-map-card") window._paintDecisionMap?.();
      else if (target === "ledger-card") window._paintLedger?.();
      syncChartSizes();
    });
    // Hero uses a lightweight native Canvas. The ECharts bundle is fetched only
    // for analytical detail charts when their tab is activated.
    const t0 = tabFromHash();
    if (t0) goToTab(t0, false);
    else setActiveButton(TAB_ORDER[0]);

    // Stale-While-Revalidate instant paint on repeat visits (0ms skeleton flash!)
    const cachedOverview = !t0 ? _swrHydrateOverview() : null;
    if (cachedOverview) {
      OVERVIEW_DATA = cachedOverview;
      DATA = cachedOverview;
      LAST_LOADED_AT = _generation(cachedOverview);
      const heroPanel = document.getElementById("panel-hero");
      render(() => {
        if (heroPanel) markPainted(heroPanel);
      });
      _updateAgeLabel();
      updatePageMeta();
    }

    loadData().then(loadLatestBriefCard).then(_scheduleDetailWarmup);
    _scheduleAutoRefresh();
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
