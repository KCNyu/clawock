  // ── Lazy chart init (perf) ──────────────────────────────────────────────
  // Overview 首屏只剩 hero-spark（render bundle 内联 SVG），不再初始化任何 canvas；
  // 全站唯一的 native canvas 图（Equity Curve）随 Reflect 首次展示绘制。
  // The heavier ECharts bundle remains tab-lazy for analytical detail charts.
  // Never initialize a chart in display:none.
  const NATIVE_CHART_FNS = {
    risk: () => { renderRiskDrawdownChart(); },
    reflect: () => { renderEquityChart(); },
  };
  const CHART_FNS = {
    drill:   () => { renderShadowPortfolioChart(); renderWeightConfidence(); },
    reflect: () => {
      if (!document.getElementById("self-grade-card")?.hidden) renderShadowChart();
      renderRealizedChart();
      renderDailyPnlChart();
    },
  };
  const _chartTabsShown = new Set();
  let _echartsPromise = null;
  function chartHasBox(el) {
    if (!el) return false;
    if (typeof el.getClientRects === "function" && !el.getClientRects().length) return false;
    if (typeof el.clientWidth === "number" && el.clientWidth < 2) return false;
    if (typeof el.clientHeight === "number" && el.clientHeight < 2) return false;
    return true;
  }
  function initChart(key, el) {
    if (charts[key]) return charts[key];
    // Never initialize into a box that is not laid out yet (a hidden panel,
    // a collapsed card, or an off-screen pager page under content-visibility:
    // auto). The next tab paint will call the renderer again once it is visible.
    if (!chartHasBox(el)) return null;
    charts[key] = echarts.init(el, null, { renderer: "canvas" });
    return charts[key];
  }

  function whenEcharts(cb) {
    if (window.echarts) return cb();
    if (!_echartsPromise) {  // first chart tab shown → fetch the bundle once
      _echartsPromise = new Promise((resolve, reject) => {
        const s = document.createElement("script");
        s.src = "assets/js/echarts.min.js";
        s.onload = () => window.echarts
          ? resolve(true)
          : reject(new Error("ECharts loaded without a global"));
        s.onerror = () => reject(new Error("ECharts bundle failed to load"));
        document.head.appendChild(s);
      }).catch(error => {
        console.error(error);
        _echartsPromise = null;       // a later activation may retry
        return false;
      });
    }
    _echartsPromise.then(ready => { if (ready && window.echarts) cb(); });
  }
  // Overview / Risk / Signals / Plan never load the 620KB ECharts bundle.
  // Holdings (#chart-weight-conf) and Reflect (#chart-realized, #chart-daily-pnl)
  // show their analytical charts by default and lazy-load ECharts on tab entry.
  function needsChartRuntime(t) {
    if (t === "drill") return true;
    if (t === "reflect") return true;
    return false;
  }
  function paintCharts(t) {
    if (!DATA) return;
    // Native 先画（无网络依赖），ECharts 系随后到随画 —— 同一 tab 可以两类都有
    // （Reflect：Equity 是 native，其余三个是 ECharts）。
    if (NATIVE_CHART_FNS[t]) {
      readThemeCSS();
      NATIVE_CHART_FNS[t]();
    }
    if (!CHART_FNS[t] || !needsChartRuntime(t)) return;
    const drawEcharts = () => {
      if (!DATA || currentTab() !== t || !needsChartRuntime(t)) return;
      readThemeCSS();               // one style read before any ECharts DOM writes
      CHART_FNS[t]();
    };
    if (window.echarts) {
      drawEcharts();
      return;
    }
    // Defer the first 620KB ECharts fetch by one paint frame so critical panel
    // DOM + lightweight sidecars never stall behind the chart bundle on slow 3G.
    requestAnimationFrame(() => {
      if (!DATA || currentTab() !== t || !needsChartRuntime(t)) return;
      whenEcharts(drawEcharts);
    });
  }

  // Reflect owns the episode backtest. Prefer its lazy sidecar, with the old
  // dashboard.json location as a cross-version fallback while a code deploy and
  // the next cron-generated data deploy can briefly straddle schemas.
  function episodeBacktest() {
    return safe(DATA, "decision_audit", "episode_backtest")
      || safe(DATA, "episode_backtest")
      || {};
  }
  function ensureTabCharts(t) {
    if (!NATIVE_CHART_FNS[t] && !CHART_FNS[t]) return;
    _chartTabsShown.add(t);
    paintCharts(t);
  }
  // Desktop and mobile now both show ONE tab at a time, so only the active tab's
  // charts need drawing on load. Initializing a chart inside a display:none panel
  // yields a zero-width canvas, so we defer to the tab that's actually visible;
  // ensureTabCharts fires again on every tab switch (see setActiveButton).
  function ensureVisibleCharts() {
    ensureTabCharts(currentTab());
  }
  // ── The chart-resize nudge, without the storm ────────────────────────────
  // Every "the layout may have moved" moment used to be spelled
  // `window.dispatchEvent(new Event("resize"))`, and the listener behind it
  // called `resize()` on EVERY instance in `charts`. `resize()` is not a
  // no-op when nothing moved: ECharts re-runs layout for every series and
  // repaints the canvas. Measured on a throttled phone profile (4x CPU, six
  // charts alive) one such dispatch cost 94-127ms of blocked main thread —
  // and the pager fired one 120ms after every swipe settle, the desktop
  // panel fired one after every tab activation, and iOS fires a real resize
  // each time the URL bar collapses mid-scroll. That is the stutter.
  //
  // Same contract, size-aware: a chart is only resized when its own box
  // actually changed. Charts inside a hidden panel or a collapsed card
  // measure 0 and are skipped entirely — resizing them was always wasted
  // work, because the tab that reveals them paints them anyway.
  const _chartBox = new WeakMap();
  function syncChartSizes() {
    const live = Object.values(charts).filter(Boolean);
    if (!live.length) return;
    // Read every box before writing any: interleaving `resize()` (a DOM
    // write) with `clientWidth` (a layout read) forces one synchronous
    // layout per chart, which is the same read-after-write trap
    // renderShadowPortfolioChart() already had to unpick.
    const stale = [];
    live.forEach(chart => {
      let el = null;
      try { el = chart.getDom(); } catch (error) { return; }
      if (!el) return;
      const width = el.clientWidth, height = el.clientHeight;
      if (!width || !height) return;
      // First sighting always resizes: an instance initialized while its card
      // was still settling can hold a size its box no longer has, and that is
      // exactly the case the old blanket nudge existed to repair.
      const box = _chartBox.get(el);
      if (box && box.width === width && box.height === height) return;
      _chartBox.set(el, { width, height });
      stale.push(chart);
    });
    // A chart whose labels were placed in pixels places them again for the
    // new box: after a rotation the free sides are different ones.
    stale.forEach(chart => { try { chart.resize(); if (chart.__relabel) chart.__relabel(); } catch (error) {} });
  }
  // Shadow is deliberately collapsed on every load, on both desktop and mobile.
  // Do not initialize ECharts while its body is hidden: that creates 0-width
  // canvases and makes the mobile GIF capture wait forever. Expanding paints after
  // layout, then explicitly resizes any existing instances.
  function setShadowPortfolioExpanded(open) {
    const toggle = document.getElementById("shadow-portfolio-toggle");
    const expanded = document.getElementById("shadow-portfolio-expanded");
    if (!toggle || !expanded) return;
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    if (!open && expanded.contains(document.activeElement)) toggle.focus();
    expanded.inert = !open;
    expanded.hidden = !open;
    if (!open) return;
    whenEcharts(() => {
      requestAnimationFrame(() => requestAnimationFrame(() => {
        renderShadowPortfolioChart();
        charts.shadowPortfolioUsd && charts.shadowPortfolioUsd.resize();
        charts.shadowPortfolioHkd && charts.shadowPortfolioHkd.resize();
      }));
    });
  }
  // Per-market view shared by Equity Curve + Daily P&L: 'combined' | 'us' | 'hk'.
  let MARKET_VIEW = "combined";
  function setMarketView(v) {
    if (v === MARKET_VIEW) return;
    MARKET_VIEW = v;
    document.querySelectorAll(".seg-btn[data-mkt]").forEach(b =>
      b.setAttribute("aria-pressed", String(b.dataset.mkt === v)));
    const sfx = v === "us" ? "· 美股 USD" : v === "hk" ? "· 港股 HKD" : "· USD-eq";
    const et = document.getElementById("equity-title");
    if (et) et.textContent = `净值曲线 ${sfx}`;
    // Switcher 与两张图同住 Reflect：能点到按钮，面板必然可见。深链直达 Reflect
    // 的首绘由 ensureVisibleCharts 负责，这里只处理切换本身；两个渲染函数各自
    // 兜底（native 直接画，ECharts 未就绪时内部 early-return，等懒加载完成后重画）。
    if (currentTab() === "reflect") {
      renderEquityChart();
      renderDailyPnlChart();
    }
    requestAnimationFrame(() => {
      charts.equity && charts.equity.resize();
      charts.dailyPnl && charts.dailyPnl.resize();
    });
  }
  function renderShadowPortfolioChart() {
    if (!window.echarts) return;
    const expanded = document.getElementById("shadow-portfolio-expanded");
    if (!expanded || expanded.hidden) return;
    const sidecar = safe(DATA, "shadow_portfolio") || {};
    if (sidecar.computed === false) return;
    const hasData = ["USD", "HKD"].some(
      currency => (safe(sidecar, "curves", currency, "curve") || []).some(
        row => row && row.followed_sim != null && row.buy_and_hold != null
          && Number.isFinite(Number(row.followed_sim))
          && Number.isFinite(Number(row.buy_and_hold))
      )
    );
    // The card's non-chart renderer already shows "数据不足". Avoid initializing
    // ECharts inside its hidden content when the sidecar is missing or empty.
    if (!hasData) return;
    const accent = getCSS("--accent");
    const baseline = getCSS("--warning");
    const isMobile = window.innerWidth < 1024;
    const configs = [
      { currency: "USD", id: "chart-shadow-usd", key: "shadowPortfolioUsd" },
      { currency: "HKD", id: "chart-shadow-hkd", key: "shadowPortfolioHkd" },
    ].map(config => ({
      ...config,
      el: document.getElementById(config.id),
    }));
    // Measure both containers before echarts.init() mutates either one. The old
    // forEach read the HKD width after the USD canvas write, forcing a sync reflow.
    const visibleConfigs = configs.filter(config =>
      config.el && config.el.clientWidth >= 50
    );

    visibleConfigs.forEach(({ currency, key, el }) => {
      if (!charts[key] && !initChart(key, el)) return;
      const rows = (safe(sidecar, "curves", currency, "curve") || [])
        .filter(row => row && row.date);
      const dates = rows.map(row => row.date);
      const option = {
        ...baseChartOpts(),
        grid: { left: isMobile ? 55 : 66, right: 14, top: 16, bottom: dates.length > 8 ? 76 : 56 },
        legend: {
          data: ["模拟", "买入持有"], bottom: 0,
          textStyle: { color: chartTextColor(), fontSize: 10 },
        },
        tooltip: {
          ...chartTooltip("axis", "cross"),
          valueFormatter: value => value == null ? DASH : fmtMoney(value, currency),
        },
        xAxis: chartAxis({
          type: "category", data: dates, boundaryGap: false,
          axisLabel: {
            color: chartLabelColor(), fontSize: 10, fontFamily: getCSS("--mono"),
            rotate: dates.length > 8 ? 35 : 0,
          },
        }),
        yAxis: chartAxis({
          type: "value", scale: true,
          axisLabel: {
            color: chartLabelColor(), fontSize: 10, fontFamily: getCSS("--mono"),
            formatter: value => {
              const symbol = currency === "USD" ? "$" : "HK$";
              return (value < 0 ? MINUS : "") + symbol
                + (Math.abs(value) >= 1000 ? fixed(Math.abs(value) / 1000, 1) + "k" : Math.round(Math.abs(value)));
            },
          },
        }),
        series: [
          {
            name: "模拟", type: "line",
            data: rows.map(row => row.followed_sim),
            showSymbol: dates.length <= 20, symbolSize: 4, smooth: false,
            connectNulls: false,
            itemStyle: { color: accent }, lineStyle: { color: accent, width: 2.4 },
          },
          {
            name: "买入持有", type: "line",
            data: rows.map(row => row.buy_and_hold),
            showSymbol: false, smooth: false, connectNulls: false,
            itemStyle: { color: baseline },
            lineStyle: { color: baseline, width: 1.8, type: "dashed" },
          },
        ],
      };
      if (!rows.length) {
        option.graphic = [{
          type: "text", left: "center", top: "middle",
          style: { text: "样本不足，待后续交易日累积", fill: chartLabelColor(), fontSize: 13 },
        }];
      }
      charts[key].setOption(option, true);
    });
  }

  // =========================================================
  // Reflect — ECharts
  // =========================================================
  function chartTooltip(trigger = "axis", pointerType = "cross") {
    return {
      trigger,
      confine: true,
      backgroundColor: getCSS("--overlay"),
      borderColor: getCSS("--border-strong"),
      borderWidth: 1,
      padding: [10, 14],
      textStyle: {
        color: getCSS("--text-primary"),
        fontFamily: getCSS("--font"),
        fontSize: 11,
      },
      extraCssText: `border-radius:12px;box-shadow:0 18px 40px -16px ${getCSS("--shade-4")},0 2px 6px -2px ${getCSS("--shade-2")};`,
      axisPointer: {
        type: pointerType,
        lineStyle: { color: getCSS("--focus"), width: 1 },
        crossStyle: { color: getCSS("--focus"), width: 1 },
        shadowStyle: { color: echarts.color.modifyAlpha(getCSS("--accent"), .08) },
      },
    };
  }

  function chartAxis(overrides = {}) {
    return {
      axisTick: { show: false },
      axisLine: { show: false },
      splitLine: { lineStyle: { color: chartGridColor(), width: 1 } },
      axisLabel: {
        color: chartLabelColor(),
        fontSize: 10,
        fontFamily: getCSS("--mono"),
      },
      nameTextStyle: {
        color: chartLabelColor(),
        fontSize: 10,
        fontFamily: getCSS("--mono"),
      },
      ...overrides,
    };
  }

  function chartDataZoom(start, bottom = 36) {
    const accent = getCSS("--accent");
    return {
      type: "slider", start, end: 100, height: 16, bottom,
      borderColor: chartGridColor(),
      backgroundColor: "transparent",
      fillerColor: echarts.color.modifyAlpha(accent, .12),
      dataBackground: {
        lineStyle: { color: chartLabelColor(), opacity: .35 },
        areaStyle: { color: chartLabelColor(), opacity: .08 },
      },
      selectedDataBackground: {
        lineStyle: { color: accent, opacity: .8 },
        areaStyle: { color: accent, opacity: .09 },
      },
      handleStyle: { color: accent, borderColor: accent },
      moveHandleStyle: { color: accent, opacity: .55 },
      emphasis: { handleStyle: { color: getCSS("--accent-strong") } },
      handleSize: "120%",
      textStyle: { color: chartLabelColor(), fontSize: 10, fontFamily: getCSS("--mono") },
    };
  }

  // ECharts animates on a canvas, so the global `@media (prefers-reduced-motion:
  // reduce)` block in dashboard.css cannot reach it, and the bundle reads the
  // query nowhere itself (0 matchMedia references in echarts.min.js). Every
  // other motion system on this page checks the preference — CSS through that
  // block, both decks and the smooth scroll through matchMedia — so the chart
  // intro was the one place where turning motion off in the OS did nothing
  // (#1315). Queried live, not latched at load: the ECharts bundle is tab-lazy,
  // so a chart is often built minutes after the page opened.
  const CHART_RM = window.matchMedia("(prefers-reduced-motion: reduce)");

  function baseChartOpts() {
    return {
      textStyle: { color: chartTextColor(), fontFamily: getCSS("--font") },
      backgroundColor: "transparent",
      // 0 is ECharts' documented "no animation": the series lands drawn.
      animationDuration: CHART_RM.matches ? 0 : 200,
      // Animate the FIRST paint only. Data-only updates (the 60s background poll, a
      // scoped sidecar refresh, a US/HK toggle) reapply the option on the existing
      // instance; a non-zero update duration re-runs the intro animation and reads as
      // a periodic flicker. 0 = the chart just snaps to the new data, no replay.
      animationDurationUpdate: 0,
      animationEasing: "cubicOut",
      animationEasingUpdate: "cubicOut",
      grid: { left: 50, right: 20, top: 30, bottom: 40, containLabel: true },
      tooltip: chartTooltip(),
      xAxis: chartAxis(),
      yAxis: chartAxis(),
    };
  }

  // The money chart this used to draw is retired, not restyled. It plotted
  // shares x (trigger price - next recorded price) and captioned it "what
  // listening to the AI earned", but 110 of the 113 active calls in it were never
  // executed, over half of the "next recorded price" marks are not closes, and the
  // trigger verdicts behind it come from day ranges that carry across sessions.
  // The algebra was fine; the claim on top of it was not, and a relabel would not
  // fix it — answering "how much more did I make by listening" needs real fills
  // and a parallel sell-at-close book to difference against. The card now says so.
  // The win-rate chart below it is a different quantity and stays.
  function renderShadowChart() {
    const card = document.getElementById("shadow-card");
    if (!card) return;
    // decision_money_impact is no longer published at all — not just unplotted — so
    // the card's visibility keys off the win-rate record that it still shows.
    const hasRecord = safe(episodeBacktest(), "horizons", "t1") != null;
    card.style.display = hasRecord ? "" : "none";
    let benchmarkTable = card.querySelector(".benchmark-scorecard");
    if (!benchmarkTable) {
      benchmarkTable = document.createElement("div");
      benchmarkTable.className = "benchmark-scorecard";
      card.appendChild(benchmarkTable);
    }
    const formatScore = value => Number.isFinite(value) ? fixed(value, 2) : "—";
    const labels = { all: "全部", active: "主动", passive: "持有/观察", followed: "已跟随", followed_active: "已跟随主动" };
    const benchmarkRows = Object.entries(episodeBacktest().horizons || {}).flatMap(([horizon, buckets]) =>
      Object.entries(labels).map(([key, label]) => {
        const score = buckets[key] || {};
        return `<tr><td>${escapeHtml(horizon.toUpperCase())} ${label}</td>`
          + `<td>${formatScore(score.avg_benefit_pct)}%</td>`
          + `<td>${formatScore(score.excess_benefit_pct)}pp</td>`
          + `<td>${formatScore(score.benchmark_coverage_pct)}% (${score.benchmark_n_episodes || 0}/${score.n_episodes || 0})</td>`
          + `<td>${formatScore(score.benchmark_call_coverage_pct)}% (${score.benchmark_paired_calls || 0}/${score.benchmark_settled_calls || 0})</td></tr>`;
      }));
    benchmarkTable.innerHTML = `<div class="sub-block-head">大盘相对<span class="muted">US→SPY / HK→HSI · 不调杠杆</span></div>`
      + `<div class="u-overflow-x-auto"><table class="delta-table"><thead><tr><th>全历史 episode</th><th>绝对方向分</th><th>大盘相对</th><th>episode 覆盖</th><th>call 覆盖</th></tr></thead>`
      + `<tbody>${benchmarkRows.join("")}</tbody></table></div>`;
    if (!window.echarts) return;
    const green = getCSS("--positive");
    const dim = getCSS("--text-tertiary");
    const isMobile = window.innerWidth < 1024;

    // A separate chart because win rate and money are different quantities: being
    // right often and being right when it is worth something are not the same
    // claim. The 50% line is a directional-hit reference, not P&L.
    const wrEl = document.getElementById("chart-ai-winrate");
    if (hasRecord && wrEl) {
      if (!charts.aiWinRate && !initChart("aiWinRate", wrEl)) return;
      const t1 = safe(episodeBacktest(), "horizons", "t1") || {};
      const allWrCurve = t1.all_win_rate_curve || [];
      const activeWrCurve = t1.active_win_rate_curve || [];
      const wrDates = [...new Set([...allWrCurve, ...activeWrCurve].map(p => p.date))].sort();
      const wrSeries = curve => {
        const map = Object.fromEntries(curve.map(p => [p.date, p.win_rate * 100]));
        let last = null;
        return wrDates.map(d => { if (map[d] != null) last = map[d]; return last; });
      };
      // Colour encodes which line you're reading, not whether it's any good. The two
      // lines are different sample pools and must not be read as active-vs-hold: 全量
      // mixes in the passive stances. The 50% line is the only reference here.
      const activeWrColor = getCSS("--accent");
      charts.aiWinRate.setOption({
        ...baseChartOpts(),
        grid: { left: isMobile ? 42 : 52, right: isMobile ? 24 : 36, top: 18, bottom: wrDates.length > 6 ? 76 : 54, containLabel: true },
        legend: { data: ["全量AI胜率", "主动AI胜率", "50%参考"], bottom: 0,
          textStyle: { color: chartTextColor(), fontSize: isMobile ? 9 : 10 } },
        tooltip: { ...chartTooltip("axis", "cross"), valueFormatter: v => v == null ? "—" : fixed(v, 1) + "%" },
        xAxis: chartAxis({ type: "category", data: wrDates, boundaryGap: false,
          axisLabel: { color: chartLabelColor(), fontSize: 10, fontFamily: getCSS("--mono"),
            interval: "auto", showMaxLabel: true, formatter: (v) => (v || "").slice(5) } }),
        yAxis: chartAxis({ type: "value", min: 0, max: 100, interval: 50,
          axisLabel: { color: chartLabelColor(), fontSize: 10, fontFamily: getCSS("--mono"), formatter: v => v + "%" } }),
        series: [
          { name: "全量AI胜率", type: "line", data: wrSeries(allWrCurve), smooth: 0.1, showSymbol: false,
            itemStyle: { color: green }, lineStyle: { width: 2.2, color: green } },
          { name: "主动AI胜率", type: "line", data: wrSeries(activeWrCurve), smooth: 0.1, showSymbol: false,
            itemStyle: { color: activeWrColor }, lineStyle: { width: 2.2, color: activeWrColor } },
          { name: "50%参考", type: "line", data: wrDates.map(() => 50), showSymbol: false,
            itemStyle: { color: dim }, lineStyle: { width: 1.2, color: dim, type: "dashed" } },
        ],
      });
    }
  }

  function createNativeEquityChart(el) {
    el.innerHTML = `
      <canvas class="native-equity-canvas" role="img"
        aria-label="总利润、真实总资产、成本基础、基准与回撤历史图"></canvas>
      <div class="native-equity-tooltip" hidden></div>
      <label class="native-equity-window" hidden>
        <span>时间窗口</span>
        <input type="range" class="field field--range" min="0" value="0" aria-label="净值图起始日期">
      </label>`;
    const canvas = el.querySelector(".native-equity-canvas");
    const tooltip = el.querySelector(".native-equity-tooltip");
    const windowControl = el.querySelector(".native-equity-window");
    const range = windowControl.querySelector("input");
    const ctx = canvas.getContext("2d");
    let model = null;
    let hoverIndex = null;
    let userWindow = false;
    let frame = 0;

    const finite = v => v != null && Number.isFinite(Number(v));
    const moneyAxis = (v, cur) =>
      (v < 0 ? MINUS : "") + cur
        + (Math.abs(v) >= 1000 ? fixed(Math.abs(v) / 1000, 1) + "k" : Math.round(Math.abs(v)));
    const moneyTip = (v, cur) =>
      (v < 0 ? MINUS : "") + cur + Math.abs(Number(v)).toLocaleString("en-US", { maximumFractionDigits: 0 });

    function scheduleDraw() {
      if (frame) cancelAnimationFrame(frame);
      frame = requestAnimationFrame(draw);
    }

    function drawLine(points, xAt, yAt, spec) {
      ctx.beginPath();
      let started = false;
      points.forEach((v, i) => {
        if (!finite(v)) return;
        const x = xAt(i), y = yAt(Number(v));
        if (!started) { ctx.moveTo(x, y); started = true; }
        else ctx.lineTo(x, y);
      });
      if (!started) return;
      ctx.strokeStyle = spec.color;
      ctx.lineWidth = spec.width || 1.5;
      ctx.globalAlpha = spec.opacity == null ? 1 : spec.opacity;
      ctx.setLineDash(spec.dashed ? [5, 4] : []);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;
    }

    function draw() {
      frame = 0;
      if (!model) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const sliderHeight = model.dates.length > 30 ? 26 : 0;
      const width = Math.max(280, el.clientWidth);
      const height = Math.max(220, el.clientHeight - sliderHeight);
      if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
        canvas.style.width = width + "px";
        canvas.style.height = height + "px";
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      if (!model.dates.length) {
        ctx.fillStyle = chartTextColor();
        ctx.globalAlpha = .5;
        ctx.font = "13px " + (getCSS("--font") || "sans-serif");
        ctx.textAlign = "center";
        ctx.fillText("暂无快照历史", width / 2, height / 2);
        ctx.globalAlpha = 1;
        return;
      }

      const start = Math.min(Number(range.value) || 0, Math.max(0, model.dates.length - 2));
      const dates = model.dates.slice(start);
      const lines = model.lines.map(line => ({ ...line, values: line.values.slice(start) }));
      const dd = model.dd.slice(start);
      const left = width < 640 ? 48 : 68;
      const right = width < 640 ? 42 : 62;
      const top = width < 640 ? 58 : 42;
      const bottom = 28;
      const plotW = Math.max(1, width - left - right);
      const plotH = Math.max(1, height - top - bottom);
      const moneyValues = lines.flatMap(line => line.values.filter(finite).map(Number));
      if (finite(model.triggerLevel)) moneyValues.push(Number(model.triggerLevel));
      if (moneyValues.some(v => v <= 0) && moneyValues.some(v => v >= 0)) moneyValues.push(0);
      let minMoney = moneyValues.length ? Math.min(...moneyValues) : 0;
      let maxMoney = moneyValues.length ? Math.max(...moneyValues) : 1;
      const pad = Math.max((maxMoney - minMoney) * .08, 1);
      minMoney -= pad;
      maxMoney += pad;
      const minDd = Math.min(-1, ...dd.filter(finite).map(Number));
      const xAt = i => left + (dates.length <= 1 ? plotW / 2 : i * plotW / (dates.length - 1));
      const yMoney = v => top + (maxMoney - v) * plotH / (maxMoney - minMoney || 1);
      const yDd = v => top + (0 - v) * plotH / (0 - minDd || 1);

      ctx.font = "10px " + (getCSS("--mono") || "monospace");
      ctx.textBaseline = "middle";
      // 回撤轴的刻度步长随数据量级变化：minDd 只有 -1.4% 时，5 个刻度用
      // toFixed(0) 会压成 0% / -0% / -1% / -1% / -1%（实测线上就是这样）。
      // 精度跟着步长走，并把 -0 归零。
      const ddStep = Math.abs(minDd) / 4;
      const ddDigits = ddStep >= 1 ? 0 : ddStep >= 0.2 ? 1 : 2;
      const ddLabel = v => {
        const snapped = Math.abs(v) < Math.pow(10, -ddDigits) / 2 ? 0 : v;
        return fixed(snapped, ddDigits) + "%";
      };
      for (let i = 0; i <= 4; i++) {
        const y = top + i * plotH / 4;
        const value = maxMoney - i * (maxMoney - minMoney) / 4;
        ctx.strokeStyle = chartGridColor();
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(left, y);
        ctx.lineTo(width - right, y);
        ctx.stroke();
        ctx.fillStyle = chartLabelColor();
        ctx.textAlign = "right";
        ctx.fillText(moneyAxis(value, model.cur), left - 7, y);
        ctx.textAlign = "left";
        ctx.fillText(ddLabel(i * minDd / 4), width - right + 7, y);
      }

      const labelCount = Math.min(5, dates.length);
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      for (let i = 0; i < labelCount; i++) {
        const idx = labelCount === 1 ? 0 : Math.round(i * (dates.length - 1) / (labelCount - 1));
        ctx.fillStyle = chartLabelColor();
        ctx.fillText(String(dates[idx] || "").slice(5), xAt(idx), height - bottom + 8);
      }

      // Drawdown uses the secondary axis and is kept behind all money series.
      ctx.beginPath();
      let ddStarted = false;
      dd.forEach((v, i) => {
        if (!finite(v)) return;
        const x = xAt(i), y = yDd(Number(v));
        if (!ddStarted) { ctx.moveTo(x, y); ddStarted = true; }
        else ctx.lineTo(x, y);
      });
      if (ddStarted) {
        ctx.lineTo(xAt(dd.length - 1), yDd(0));
        ctx.lineTo(xAt(0), yDd(0));
        ctx.closePath();
        ctx.fillStyle = model.negative;
        ctx.globalAlpha = .13;
        ctx.fill();
        ctx.globalAlpha = 1;
      }

      // Profit remains the visual anchor with a subtle area to the zero line.
      const profit = lines[0];
      const profitPoints = profit.values.map((v, i) => finite(v) ? [xAt(i), yMoney(Number(v))] : null)
        .filter(Boolean);
      if (profitPoints.length) {
        ctx.beginPath();
        profitPoints.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
        const zeroY = Math.max(top, Math.min(top + plotH, yMoney(0)));
        ctx.lineTo(profitPoints[profitPoints.length - 1][0], zeroY);
        ctx.lineTo(profitPoints[0][0], zeroY);
        ctx.closePath();
        ctx.fillStyle = profit.color;
        ctx.globalAlpha = .08;
        ctx.fill();
        ctx.globalAlpha = 1;
      }

      lines.forEach(line => drawLine(line.values, xAt, yMoney, line));
      // Glowing endpoint halo on the profit curve (books.svg visual signature).
      if (profitPoints.length) {
        const [ex, ey] = profitPoints[profitPoints.length - 1];
        const halo = getCSS("--accent-halo");
        if (halo) {
          ctx.beginPath();
          ctx.arc(ex, ey, 9, 0, Math.PI * 2);
          ctx.fillStyle = halo;
          ctx.fill();
        }
        ctx.beginPath();
        ctx.arc(ex, ey, 4, 0, Math.PI * 2);
        ctx.fillStyle = profit.color;
        ctx.fill();
        ctx.lineWidth = 1.8;
        ctx.strokeStyle = getCSS("--bg");
        ctx.stroke();
      }
      if (minMoney <= 0 && maxMoney >= 0) {
        const y = yMoney(0);
        ctx.strokeStyle = model.positive;
        ctx.globalAlpha = .5;
        ctx.setLineDash([2, 3]);
        ctx.beginPath();
        ctx.moveTo(left, y);
        ctx.lineTo(width - right, y);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.globalAlpha = 1;
      }
      if (finite(model.triggerLevel)) {
        const y = yMoney(Number(model.triggerLevel));
        if (y >= top && y <= top + plotH) {
          ctx.strokeStyle = model.warning;
          ctx.setLineDash([5, 4]);
          ctx.beginPath();
          ctx.moveTo(left, y);
          ctx.lineTo(width - right, y);
          ctx.stroke();
          ctx.setLineDash([]);
          ctx.fillStyle = model.warning;
          ctx.textAlign = "right";
          ctx.textBaseline = "bottom";
          ctx.fillText(model.triggerLabel, width - right, y - 3);
        }
      }

      // Compact legend, wrapping naturally on narrow mobile canvases.
      let lx = 7, ly = 12;
      ctx.font = (width < 640 ? "9px " : "10px ") + (getCSS("--font") || "sans-serif");
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      // The secondary axis labels drawdown directly, leaving up to five line keys.
      ctx.fillStyle = model.negative;
      ctx.fillText("回撤", width - right + 7, top - 9);
      lines.forEach(item => {
        const itemWidth = 25 + ctx.measureText(item.name).width;
        if (lx + itemWidth > width - right) { lx = 7; ly += 16; }
        ctx.strokeStyle = item.color;
        ctx.lineWidth = item.width || 2;
        ctx.beginPath();
        ctx.moveTo(lx, ly);
        ctx.lineTo(lx + 15, ly);
        ctx.stroke();
        ctx.fillStyle = chartTextColor();
        ctx.fillText(item.name, lx + 19, ly);
        lx += itemWidth + 7;
      });

      if (hoverIndex != null && hoverIndex >= start) {
        const local = hoverIndex - start;
        const x = xAt(local);
        ctx.strokeStyle = getCSS("--focus");
        ctx.globalAlpha = .65;
        ctx.beginPath();
        ctx.moveTo(x, top);
        ctx.lineTo(x, top + plotH);
        ctx.stroke();
        ctx.globalAlpha = 1;
      }
    }

    function showTooltip(event) {
      if (!model || !model.dates.length) return;
      const rect = canvas.getBoundingClientRect();
      const left = rect.width < 640 ? 48 : 68;
      const right = rect.width < 640 ? 42 : 62;
      const start = Number(range.value) || 0;
      const count = model.dates.length - start;
      const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left - left) / Math.max(1, rect.width - left - right)));
      const local = count <= 1 ? 0 : Math.round(ratio * (count - 1));
      hoverIndex = start + local;
      const rows = model.lines.map(line => {
        const v = line.values[hoverIndex];
        return `<span class="u-ink-data" style="--data-color:${line.color}">●</span> ${escapeHtml(line.name)}: <b>${finite(v) ? moneyTip(v, model.cur) : DASH}</b>`;
      });
      const dd = model.dd[hoverIndex];
      const ddAbs = model.ddAbs[hoverIndex];
      let ddText = DASH;
      if (finite(dd)) ddText = fixed(Number(dd), 2) + "%";
      else if (finite(ddAbs)) {
        const amount = Number(ddAbs);
        ddText = `${moneyTip(amount, model.cur)}` +
          ` <span class="muted">(% 不适用)</span>`;
      }
      rows.push(`<span class="u-ink-data" style="--data-color:${model.negative}">●</span> 回撤: <b>${ddText}</b>`);
      const change = model.change[hoverIndex];
      if (finite(change)) {
        const sign = Number(change) >= 0 ? "+" : MINUS;
        const pct = model.changePct[hoverIndex];
        const pctText = finite(pct) ? ` (${sign}${fixed(Math.abs(Number(pct)), 2)}%)` : "";
        rows.push(`总利润较昨日: <b>${sign}${moneyTip(Math.abs(change), model.cur)}</b>${pctText}`);
      } else if (hoverIndex === 0) rows.push("总利润较昨日: <b>首日</b>");
      tooltip.innerHTML = `<b>${escapeHtml(model.dates[hoverIndex])}</b><br>${rows.join("<br>")}`;
      tooltip.hidden = false;
      // Measure once, then place. The old order read offsetWidth after writing
      // innerHTML and offsetHeight after writing style.left, so each mousemove
      // over the chart forced two synchronous layouts instead of one. Hoisting
      // both reads is safe because the tooltip is absolutely positioned with a
      // max-width and no `right`: its box is content-driven and `left` cannot
      // change it.
      const tipW = tooltip.offsetWidth, tipH = tooltip.offsetHeight;
      const x = event.clientX - rect.left;
      tooltip.style.left = Math.min(Math.max(8, x + 12), Math.max(8, rect.width - tipW - 8)) + "px";
      tooltip.style.top = Math.max(8, event.clientY - rect.top - tipH - 10) + "px";
      scheduleDraw();
    }

    const hideTooltip = () => {
      hoverIndex = null;
      tooltip.hidden = true;
      scheduleDraw();
    };
    // Mouse/pen hover continuously. Touch uses a tap for inspection; if that
    // touch becomes a horizontal pager swipe the browser emits pointercancel,
    // which must remove the provisional tooltip instead of leaving it stuck.
    canvas.addEventListener("pointermove", event => {
      if (event.pointerType !== "touch") showTooltip(event);
    });
    canvas.addEventListener("pointerdown", event => {
      if (event.pointerType === "touch") showTooltip(event);
    });
    canvas.addEventListener("pointerleave", event => {
      // Touch emits pointerleave when the finger lifts; keep a deliberate tap's
      // tooltip visible. A real scroll is cleared by pointercancel instead.
      if (event.pointerType !== "touch") hideTooltip();
    });
    canvas.addEventListener("pointercancel", hideTooltip);
    document.addEventListener("pointerdown", event => {
      if (event.pointerType === "touch" && event.target !== canvas) hideTooltip();
    });
    range.addEventListener("input", () => {
      userWindow = true;
      hoverIndex = null;
      tooltip.hidden = true;
      scheduleDraw();
    });

    return {
      setModel(next) {
        const marketChanged = model && model.view !== next.view;
        const lengthChanged = !model || model.dates.length !== next.dates.length;
        model = next;
        range.max = String(Math.max(0, next.dates.length - 2));
        windowControl.hidden = next.dates.length <= 30;
        if (marketChanged || !userWindow || lengthChanged) {
          range.value = String(Math.max(0, next.dates.length - 30));
          userWindow = false;
        }
        scheduleDraw();
      },
      resize: scheduleDraw,
      dispose() {
        if (frame) cancelAnimationFrame(frame);
        el.innerHTML = "";
      },
    };
  }

  // #1684 拿掉了 `|| 7.83` 的静默兜底：fx.usdhkd 缺失时，需要 HKD→USD 的口径一律
  // 不出数。一张空图不会自己说清缺的是行情还是汇率，所以每个受影响的面上留一条
  // 与「基准数据延迟」同款的被动标注（展示，不推送）。
  const FX_MISSING_NOTE = "汇率缺失（fx.usdhkd 无值），合计口径不出数";
  const fxMissingGraphic = (text, pos = { left: "center", top: "middle" }) => [{
    type: "text", ...pos,
    style: { text, fill: getCSS("--warning"), fontSize: 12 },
  }];

  const BENCH_VIS = { spy: true, hstech: true };
  function setEquityBenchmarkVisibility(key, visible) {
    if (!(key in BENCH_VIS)) return;
    BENCH_VIS[key] = Boolean(visible);
    if (DATA && currentTab() === "reflect") renderEquityChart();
  }

  // Native Canvas interactive Profit & Drawdown Curve on Risk tab (0 ECharts, <3ms render)
  let RISK_DD_VIEW = "combined";
  function renderRiskDrawdownChart(viewOverride) {
    if (viewOverride) RISK_DD_VIEW = viewOverride;
    const host = document.getElementById("chart-risk-drawdown");
    if (!host || !DATA) return;
    const view = RISK_DD_VIEW;
    const rawFx = safe(DATA, "fx", "usdhkd");
    const fx = rawFx != null && Number.isFinite(Number(rawFx)) && Number(rawFx) > 0 ? Number(rawFx) : null;
    const cur = view === "hk" ? "HK$" : "$";
    const snaps = (safe(DATA, "snapshots") || []).filter(s => s && s.date);
    const byDate = new Map();
    snaps.forEach(s => byDate.set(s.date, s));
    const ordered = Array.from(byDate.values()).sort((a, b) => a.date.localeCompare(b.date));
    const pts = [];
    let runningPeak = -Infinity;
    for (const s of ordered) {
      let val = null;
      if (view === "us") val = s.us_profit != null ? Number(s.us_profit) : null;
      else if (view === "hk") val = s.hk_profit != null ? Number(s.hk_profit) : null;
      else if (fx != null && s.us_profit != null && s.hk_profit != null) val = Number(s.us_profit) + Number(s.hk_profit) / fx;
      if (val == null || !Number.isFinite(val)) continue;
      if (val > runningPeak) runningPeak = val;
      pts.push({ date: view === "us" ? (s.us_asof || s.date) : view === "hk" ? (s.hk_asof || s.date) : s.date, val, peak: runningPeak, dd: val - runningPeak });
    }
    if (pts.length < 2) {
      host.innerHTML = `<div class="empty-state">${view === "combined" && fx == null ? FX_MISSING_NOTE : "暂无足够历史利润点绘制回撤曲线。"}</div>`;
      return;
    }
    host.innerHTML = `<div class="risk-dd-meta" id="risk-dd-readout"></div>`
      + `<div class="risk-dd-stage"><canvas class="risk-dd-canvas" role="slider" aria-valuemin="0" aria-valuemax="${pts.length - 1}" tabindex="0" aria-label="总利润与回撤交互曲线，悬停或左右方向键查看逐日读数"></canvas><div class="risk-dd-tooltip" hidden></div></div>`;
    const canvas = host.querySelector("canvas");
    const tip = host.querySelector(".risk-dd-tooltip");
    const readout = host.querySelector(".risk-dd-meta");
    const fmtM = v => (v < 0 ? MINUS : "+") + cur + Math.round(Math.abs(v)).toLocaleString("en-US");
    const last = pts[pts.length - 1];
    const maxDdPt = pts.reduce((a, b) => (b.dd < a.dd ? b : a), pts[0]);
    if (readout) {
      readout.innerHTML = `<span>最新 <b>${escapeHtml(last.date)}</b> <b class="${pnlClass(last.val)}">${fmtM(last.val)}</b></span>`
        + `<span>峰值 <b>${fmtM(last.peak)}</b></span>`
        + `<span>当前回撤 <b class="${last.dd < 0 ? "neg" : "pos"}">${fmtM(last.dd)}</b></span>`
        + `<span class="muted">期内最大回撤 ${fmtM(maxDdPt.dd)} (${escapeHtml(maxDdPt.date.slice(5))})</span>`;
    }
    let activeIdx = -1;
    function draw() {
      const width = Math.max(260, Math.round(host.clientWidth || 640));
      const height = width < 560 ? 186 : 210;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      canvas.style.width = width + "px";
      canvas.style.height = height + "px";
      const ctx = canvas.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const pad = { l: 58, r: 16, t: 16, b: 26 };
      const pw = Math.max(40, width - pad.l - pad.r);
      const ph = Math.max(40, height - pad.t - pad.b);
      const vals = pts.flatMap(p => [p.val, p.peak]);
      let lo = Math.min(...vals, 0), hi = Math.max(...vals, 0);
      if (hi - lo < 1) { lo -= 10; hi += 10; }
      const margin = (hi - lo) * 0.08;
      lo -= margin; hi += margin;
      const px = i => pad.l + (i / (pts.length - 1)) * pw;
      const py = v => pad.t + (1 - (v - lo) / (hi - lo)) * ph;

      const gridColor = getCSS("--border-subtle");
      const labelColor = getCSS("--text-tertiary");
      const accent = getCSS("--accent");
      const neg = getCSS("--negative");
      const pos = getCSS("--positive");
      const mono = getCSS("--mono");

      ctx.clearRect(0, 0, width, height);
      ctx.font = `10px ${mono}`;
      ctx.fillStyle = labelColor;
      ctx.strokeStyle = gridColor;
      ctx.lineWidth = 1;
      for (let s = 0; s <= 3; s++) {
        const v = lo + (hi - lo) * (s / 3);
        const y = py(v);
        ctx.beginPath();
        ctx.moveTo(pad.l, y);
        ctx.lineTo(width - pad.r, y);
        ctx.stroke();
        const short = (v < 0 ? MINUS : "") + cur + (Math.abs(v) >= 1000 ? fixed(Math.abs(v) / 1000, 1) + "k" : Math.round(Math.abs(v)));
        ctx.textAlign = "right";
        ctx.textBaseline = "middle";
        ctx.fillText(short, pad.l - 6, y);
      }
      // Zero line
      if (lo < 0 && hi > 0) {
        ctx.save();
        ctx.setLineDash([4, 4]);
        ctx.strokeStyle = labelColor;
        ctx.beginPath();
        ctx.moveTo(pad.l, py(0));
        ctx.lineTo(width - pad.r, py(0));
        ctx.stroke();
        ctx.restore();
      }
      // Drawdown shaded area between peak and profit curve
      ctx.beginPath();
      pts.forEach((p, i) => {
        const x = px(i), y = py(p.peak);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      for (let i = pts.length - 1; i >= 0; i--) {
        ctx.lineTo(px(i), py(pts[i].val));
      }
      ctx.closePath();
      ctx.fillStyle = neg;
      ctx.globalAlpha = 0.14;
      ctx.fill();
      ctx.globalAlpha = 1;

      // Peak envelope (dashed)
      ctx.save();
      ctx.setLineDash([3, 3]);
      ctx.strokeStyle = labelColor;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      pts.forEach((p, i) => {
        const x = px(i), y = py(p.peak);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.restore();

      // Profit line (negative ends in semantic --negative, never --accent blue)
      ctx.strokeStyle = last.val >= 0 ? pos : neg;
      ctx.lineWidth = 2.1;
      ctx.lineJoin = "round";
      ctx.beginPath();
      pts.forEach((p, i) => {
        const x = px(i), y = py(p.val);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.stroke();

      // X-axis labels
      const ticks = [0, Math.floor((pts.length - 1) / 2), pts.length - 1];
      ctx.fillStyle = labelColor;
      ctx.textBaseline = "top";
      ticks.forEach((idx, k) => {
        ctx.textAlign = k === 0 ? "left" : k === ticks.length - 1 ? "right" : "center";
        ctx.fillText(String(pts[idx].date || "").slice(5), px(idx), height - pad.b + 6);
      });

      // Crosshair on hover/keyboard scrub
      if (activeIdx >= 0 && activeIdx < pts.length) {
        const p = pts[activeIdx];
        const x = px(activeIdx), y = py(p.val), yp = py(p.peak);
        ctx.save();
        ctx.strokeStyle = getCSS("--focus") || accent;
        ctx.lineWidth = 1;
        ctx.setLineDash([2, 2]);
        ctx.beginPath();
        ctx.moveTo(x, pad.t);
        ctx.lineTo(x, height - pad.b);
        ctx.stroke();
        ctx.restore();
        ctx.fillStyle = last.val >= 0 ? pos : neg;
        ctx.beginPath();
        ctx.arc(x, y, 4, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = neg;
        ctx.beginPath();
        ctx.arc(x, yp, 3, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    function describePoint(index) {
      const p = pts[index];
      canvas.setAttribute("aria-valuenow", String(index));
      canvas.setAttribute("aria-valuetext", `${p.date} 利润 ${fmtM(p.val)} 峰值 ${fmtM(p.peak)} 回撤 ${fmtM(p.dd)}`);
    }
    describePoint(pts.length - 1);
    function setPoint(idx) {
      const next = Math.max(0, Math.min(pts.length - 1, idx));
      if (next === activeIdx) return;
      activeIdx = next;
      describePoint(next);
      draw();
      const p = pts[activeIdx];
      if (!tip) return;
      tip.innerHTML = `<div><b>${escapeHtml(p.date)}</b> ${sparkLensSVG}</div>`
        + `<div>利润 <b class="${pnlClass(p.val)}">${fmtM(p.val)}</b></div>`
        + `<div>峰值 <b>${fmtM(p.peak)}</b></div>`
        + `<div>回撤 <b class="${p.dd < 0 ? "neg" : "pos"}">${fmtM(p.dd)}</b></div>`;
      drawSparkLens(tip.querySelector("svg"), pts, activeIdx, point => point.val);
      tip.hidden = false;
      const w = canvas.clientWidth || 300;
      const padL = 58, padR = 16;
      const x = padL + (activeIdx / (pts.length - 1)) * Math.max(40, w - padL - padR);
      const tw = tip.offsetWidth || 150;
      tip.style.left = Math.max(6, Math.min(w - tw - 6, x > w * 0.6 ? x - tw - 10 : x + 10)) + "px";
      tip.style.top = "10px";
    }
    function clearPoint() {
      if (activeIdx < 0) return;
      activeIdx = -1;
      describePoint(pts.length - 1);
      if (tip) tip.hidden = true;
      draw();
    }
    function inspectPoint(e) {
      const rect = canvas.getBoundingClientRect();
      const frac = Math.max(0, Math.min(1, (e.clientX - rect.left - 58) / Math.max(40, rect.width - 74)));
      setPoint(Math.round(frac * (pts.length - 1)));
    }
    canvas.addEventListener("pointerdown", inspectPoint);
    canvas.addEventListener("pointermove", inspectPoint);
    canvas.addEventListener("pointerleave", e => { if (e.pointerType === "mouse") clearPoint(); });
    canvas.addEventListener("blur", clearPoint);
    canvas.addEventListener("pointercancel", clearPoint);
    canvas.addEventListener("keydown", e => {
      const i = activeIdx < 0 ? pts.length - 1 : activeIdx;
      const next = { ArrowLeft: i - 1, ArrowDown: i - 1, ArrowUp: i + 1, ArrowRight: i + 1,
        Home: 0, End: pts.length - 1 }[e.key];
      if (e.key === "Escape") clearPoint();
      if (next == null) return;
      e.preventDefault();
      setPoint(next);
    });
    draw();
  }

  function renderEquityChart() {
    const el = document.getElementById("chart-equity");
    if (!el) return;
    if (!charts.equity) charts.equity = createNativeEquityChart(el);

    const view = MARKET_VIEW;                       // 'combined' | 'us' | 'hk'
    const rawFx = safe(DATA, "fx", "usdhkd");
    const fx = rawFx != null && Number.isFinite(Number(rawFx)) && Number(rawFx) > 0
      ? Number(rawFx) : null;
    // 基准新鲜度被动提示 — benchmark.json 停更(抓取限流)时 SPY/恒科等值线会退化成平线，
    // 给个小字标注省得误读为"持平"。被动展示，不推送(feedback_no_individual_cron_alerts)。
    const bmStale = safe(DATA, "benchmark", "staleness");
    const bmEl = document.getElementById("benchmark-stale");
    if (bmEl) {
      const notes = [];
      if (bmStale && bmStale.is_stale) {
        const delayed = (bmStale.delayed || []).map(row =>
          `${row.symbol} 止于 ${row.last_session}，落后 ${row.sessions_behind} 个交易日（正常滞后 ${row.expected_lag_sessions} 场）`);
        notes.push(`基准数据延迟（${delayed.join("；")}）`);
      }
      if (bmStale && (bmStale.unknown || []).length) {
        notes.push(`基准新鲜度未测到（${bmStale.unknown.join(" / ")}）`);
      }
      // 合计口径才折 HKD；美股/港股单市场视图不需要汇率，也就不标。
      if (view === "combined" && fx == null) notes.push(FX_MISSING_NOTE);
      bmEl.textContent = notes.join("　");
      bmEl.style.display = notes.length ? "" : "none";
    }
    const snaps = (safe(DATA, "overview_equity") || safe(DATA, "snapshots") || [])
      .filter(s => s.us_total_value != null || s.hk_total_value != null);
    const byDate = new Map();
    snaps.forEach(s => byDate.set(s.date, s));
    let series = Array.from(byDate.values()).sort((a, b) => a.date.localeCompare(b.date));
    // Collapse same-session snapshots (US session straddles HK midnight → two HK-dated
    // snapshots for ONE US session; weekend copies repeat Fri). Mirror renderDailyPnlChart:
    // key on us_asof/hk_asof per view, keep the LAST (most-settled) of consecutive dupes —
    // for a value curve that means no duplicate point for the same session. (cross-day fix,
    // 见 openclaw-us-crossday-double-count)
    const sameSession = (a, b) => {
      if (view === "us") return !!a.us_asof && a.us_asof === b.us_asof;
      if (view === "hk") return !!a.hk_asof && a.hk_asof === b.hk_asof;
      return !!a.us_asof && a.us_asof === b.us_asof && !!a.hk_asof && a.hk_asof === b.hk_asof;
    };
    series = series.filter((s, i) => {
      const next = series[i + 1];
      if (!next) return true;
      if (s.us_asof && s.hk_asof && next.us_asof && next.hk_asof) return !sameSession(s, next);
      return true;
    });
    // Per-market views label the x-axis by the true session date (≠ filename date).
    const dates = series.map(s =>
      view === "us" ? (s.us_asof || s.date) : view === "hk" ? (s.hk_asof || s.date) : s.date);
    const r2 = v => Math.round(v * 100) / 100;

    // ── Per-market basis ──────────────────────────────────────────────────
    // equity = 持仓市值 + 累计已实现 (so sells, holdings→cash, don't drop the curve).
    // US/combined in USD ($); HK in native HKD (HK$); combined folds HK→USD at FX.
    const cur = view === "hk" ? "HK$" : "$";
    const showSPY = view !== "hk" && BENCH_VIS.spy;      // SPY overlay toggleable
    const showHSTECH = view !== "us" && BENCH_VIS.hstech; // 恒科 overlay toggleable
    const taName = view === "us" ? "美股总资产" : view === "hk" ? "港股总资产" : "真实总资产";
    // 真实总资产 = 持仓市值 + 现金 (trade-invariant 的"现在值多少钱"，加减仓不动它)。
    // 现金没记录的早期快照 → null → 线在该点断开(connectNulls 跨过)。这是替代旧"净值"线
    // (市值+已实现,会被加仓虚抬、对现金视而不见) 的纠正口径。US 自 6/12、HK/合计 自 6/18 起有。
    const ta = series.map(s => {
      if (view === "us") return (s.us_cash != null && s.us_total_value != null) ? r2(s.us_total_value + s.us_cash) : null;
      if (view === "hk") return (s.hk_cash != null && s.hk_total_value != null) ? r2(s.hk_total_value + s.hk_cash) : null;
      if (fx == null || s.us_cash == null || s.hk_cash == null || s.us_total_value == null || s.hk_total_value == null) return null;
      return r2((s.us_total_value + s.us_cash) + ((s.hk_total_value + s.hk_cash) / fx));
    });
    // 净值(市值+已实现) — 不再画出(对现金视而不见、被加仓虚抬，对用户没用)，仅保留作
    // benchmark "SPY/恒科等值" 的归一锚点(全历史、value-scale)，故仍需算出但不进 seriesArr。
    const eq = series.map(s => {
      if (view === "us") return s.us_equity != null ? r2(s.us_equity) : null;
      if (view === "hk") return s.hk_equity != null ? r2(s.hk_equity) : null;
      if (fx == null) return null;
      return r2((s.us_equity ?? 0) + ((s.hk_equity ?? 0) / fx));
    });
    const cost = series.map(s => {
      let t;
      if (view === "us") t = s.us_total_cost;
      else if (view === "hk") t = s.hk_total_cost;
      else t = fx == null ? null : (s.us_total_cost ?? 0) + ((s.hk_total_cost ?? 0) / fx);
      return (t != null && t > 0) ? r2(t) : null;
    });
    // 总利润 = 浮盈 + 已实现 ( = 净值 − 成本基础 ). Nets out deployed capital, so its
    // peak is the TRUE profit peak — market value peaks when capital is most deployed,
    // which is not the same as making the most money (5/16 市值峰 ≠ 5/29 利润峰).
    // Same money axis as 净值; can go negative (HK underwater), which is the point.
    const profit = series.map(s => {
      if (view === "us") return s.us_profit != null ? r2(s.us_profit) : null;
      if (view === "hk") return s.hk_profit != null ? r2(s.hk_profit) : null;
      if (fx == null || s.us_profit == null || s.hk_profit == null) return null;
      return r2(s.us_profit + (s.hk_profit / fx));
    });

    // 回撤 — 用 PROFIT(净化本金) 口径而非 净值。净值会被加仓虚抬(花掉的现金不计),
    // 使回撤恒显示 ~0%(假新高);profit 是 trade-invariant 的真回撤,与下方"历史利润极值"
    // 卡一致。% 仅在利润峰值和当前利润都为正时给，否则 null=无红色填充。
    // 负利润阶段仍保留“峰值至当前”的金额差，tooltip 用它代替误导的负分母 %。
    let peak = -Infinity;
    const ddAbs = [];
    const ddPct = profit.map(v => {
      if (v == null) {
        ddAbs.push(null);
        return null;
      }
      if (v > peak) peak = v;
      ddAbs.push(r2(v - peak));
      return (peak > 0 && v > 0) ? Math.round(((v - peak) / peak) * 10000) / 100 : null;
    });
    // 总利润较昨日 — 用总利润(trade-invariant)算日变化，在 tooltip 与"回撤"分列，
    // 避免连续新高时回撤恒 0% 看起来像卡住。(原用净值,会被加仓污染)
    const chg = profit.map((v, i) =>
      (i > 0 && v != null && profit[i - 1] != null) ? r2(v - profit[i - 1]) : null);
    const chgPct = profit.map((v, i) =>
      (i > 0 && v != null && profit[i - 1] != null && profit[i - 1] !== 0)
        ? Math.round(((v - profit[i - 1]) / Math.abs(profit[i - 1])) * 10000) / 100 : null);

    // Benchmark overlay — "what if I bought N at the same amount on day 0?" Normalized
    // so bench[base] === eq[base], then scaled by close[i]/close[base], so it lands in
    // the SAME currency axis as the portfolio and the visual gap IS cumulative alpha.
    // Forward-fills across non-trading days so the line stays continuous.
    function benchLine(key) {
      const bm = safe(DATA, "benchmark", "series", key) || [];
      const bd = new Map(bm.map(b => [b.date, b.close]));
      let bIdx = -1, bClose = null;
      for (let i = 0; i < dates.length; i++) {
        if (eq[i] == null) continue;
        const c = bd.get(dates[i]);
        if (c != null) { bIdx = i; bClose = c; break; }
      }
      let last = null;
      const line = dates.map((d, i) => {
        if (bIdx < 0 || i < bIdx || !bClose) return null;
        const c = bd.get(d);
        if (c != null) last = c;
        if (last == null) return null;
        return r2(eq[bIdx] * (last / bClose));
      });
      return { line, bIdx, bClose };
    }
    const spy = showSPY ? benchLine("SPY") : { line: [], bIdx: -1, bClose: null };
    const hst = showHSTECH ? benchLine("HSTECH") : { line: [], bIdx: -1, bClose: null };

    const lr = safe(DATA, "lev_regime") || {};
    const hstech200 = lr.ma ?? safe(DATA, "lev_regime", "hk", "ma");
    const hstechClose = lr.close ?? safe(DATA, "lev_regime", "hk", "close");
    // 恒科200日线触发位 in the chart's currency (where the 恒科等值 line lands if HSTECH
    // reclaims its 200DMA → re-leverage cue).
    const triggerLvl = (showHSTECH && hstech200 && hst.bClose && hst.bIdx >= 0)
      ? r2(eq[hst.bIdx] * (hstech200 / hst.bClose)) : null;
    const reclaimPct = (hstech200 && hstechClose) ? (hstech200 / hstechClose - 1) * 100 : null;

    const accent = getCSS("--accent");
    const red = getCSS("--negative");
    const green = getCSS("--positive");
    const dim = getCSS("--text-tertiary");
    const benchColor = getCSS("--viz-1");
    // A series is a category, not a state: its hue comes off the chart palette,
    // so the HK line does not read as "this one is warning".
    const hkColor = getCSS("--viz-warm");

    const lines = [
      { name: "总利润", values: profit, color: green, width: 2.6 },
      { name: taName, values: ta, color: accent, width: 1.8 },
      { name: "成本基础", values: cost, color: dim, width: 1, dashed: true },
    ];
    if (showSPY) lines.push(
      { name: "SPY 等值", values: spy.line, color: benchColor, width: 1.4, opacity: .85 });
    if (showHSTECH) lines.push(
      { name: "恒科等值", values: hst.line, color: hkColor, width: 1.4, opacity: .85 });
    const triggerLabel = triggerLvl == null ? "" :
      `恒科200线触发 ${Math.round(hstech200)}` +
      (reclaimPct != null ? `（需${reclaimPct >= 0 ? "+" : ""}${fixed(reclaimPct)}%）` : "");
    charts.equity.setModel({
      view, dates, lines, dd: ddPct, ddAbs, change: chg, changePct: chgPct, cur,
      positive: green, negative: red, warning: hkColor,
      triggerLevel: triggerLvl, triggerLabel,
    });
    const eqReadout = document.getElementById("equity-readout");
    if (eqReadout) {
      const valid = profit.map((v, i) => ({ v, d: dates[i], dd: ddAbs[i] })).filter(x => x.v != null);
      if (!valid.length) {
        eqReadout.replaceChildren();
      } else {
        const last = valid[valid.length - 1];
        const peakVal = Math.max(...valid.map(x => x.v));
        const maxDd = Math.min(...valid.map(x => x.dd ?? 0));
        const fmtS = v => (v < 0 ? MINUS : "+") + cur + Math.round(Math.abs(v)).toLocaleString("en-US");
        eqReadout.innerHTML = `<span>最新总利润 <b class="${pnlClass(last.v)}">${fmtS(last.v)}</b></span>`
          + `<span>峰值 <b>${fmtS(peakVal)}</b></span>`
          + `<span>当前回撤 <b class="${(last.dd ?? 0) < 0 ? "neg" : "pos"}">${fmtS(last.dd ?? 0)}</b></span>`
          + `<span class="muted">最大回撤 ${fmtS(maxDd)}</span>`;
      }
    }
  }

  function renderWeekSummary(week, view) {
    const box = document.getElementById("weekly-summary");
    if (!box) return;
    box.hidden = !week;
    if (!week) { box.replaceChildren(); return; }
    const amount = fmtMoney(week.pnl, view === "hk" ? "HKD" : "USD");
    const breadth = week.pnl == null ? DASH : `${week.up} / ${week.days}`;
    // Decisions have no reliable exchange key. Only pair them with the
    // combined book, and label the bounded sample rather than infer totals.
    const recent = safe(DATA, "recent_decisions") || [];
    const sample = recent.filter(d => d.date >= week.date && d.date <= week.last);
    const risk = sample.filter(d => d.driven_by === "risk_rule").length;
    const decisions = view === "combined" && sample.length
      ? `<br>该周决策 ${sample.length} 条（近 ${recent.length} 条样本） · 风控驱动 ${risk} 条` : "";
    box.innerHTML = `<div>最新周盈亏<strong class="${pnlClass(week.pnl)}">${week.pnl > 0 ? "+" : ""}${amount}</strong></div>
      <div>盈利日 / 观测日<strong>${breadth}</strong></div>
      <div class="week-coverage">${escapeHtml(week.first)} 至 ${escapeHtml(week.last)} · 周一起算，仅计已有交易日${decisions}</div>`;
  }

  function renderDailyPnlChart() {
    const el = document.getElementById("chart-daily-pnl");
    if (!el || !window.echarts) return;
    if (!charts.dailyPnl && !initChart("dailyPnl", el)) return;

    const view = MARKET_VIEW;                       // 'combined' | 'us' | 'hk'
    const rawFx = safe(DATA, "fx", "usdhkd");
    const fx = rawFx != null && Number.isFinite(Number(rawFx)) && Number(rawFx) > 0
      ? Number(rawFx) : null;
    const cur = view === "hk" ? "HK$" : "$";
    const daily = sessionDailyPnl(safe(DATA, "snapshots") || [], view, fx);
    const weekly = PNL_PERIOD === "weekly";
    const series = weekly ? sessionWeeklyPnl(daily) : daily;
    const period = weekly ? "每周" : "每日";
    const unit = view === "us" ? "美股 USD" : view === "hk" ? "港股 HKD" : "USD-eq";
    document.getElementById("dailypnl-title").textContent =
      `${period}与累计盈亏 · ${unit}`;
    renderWeekSummary(weekly && series[series.length - 1], view);
    const dates = series.map(s => s.date);
    const dailyPnl = series.map(s => s.pnl == null ? null : Math.round(s.pnl * 100) / 100);
    // Cumulative running sum
    let running = 0;
    const cumulative = dailyPnl.map(v => {
      if (v == null) return null;
      running += v;
      return Math.round(running * 100) / 100;
    });

    // The running sum starts at zero on the first embedded snapshot, not at
    // inception: the payload carries a capped window. Name the window on the
    // series and say how much history sits outside it (#2264).
    const cumName = weekly ? "累计盈亏" : `累计（近 ${dates.length} 根）`;
    const pnlWindow = document.getElementById("daily-pnl-window");
    if (pnlWindow) {
      const total = safe(DATA, "snapshots_total");
      const embedded = (safe(DATA, "snapshots") || []).length;
      const outside = Number.isFinite(total) && total > embedded
        ? ` · 全期 ${total} 天` : "";
      pnlWindow.textContent = dates.length
        ? `累计自 ${daily[0].date} · ${dates.length} ${weekly ? "周" : "根"}${outside}` : "";
    }
    const pnlReadout = document.getElementById("daily-pnl-readout");
    if (pnlReadout) {
      const lastVal = [...dailyPnl].reverse().find(v => v != null);
      const lastCum = [...cumulative].reverse().find(v => v != null);
      let cPeak = -Infinity, maxDd = 0;
      cumulative.forEach(v => {
        if (v == null) return;
        if (v > cPeak) cPeak = v;
        if (v - cPeak < maxDd) maxDd = v - cPeak;
      });
      if (lastVal == null && lastCum == null) {
        pnlReadout.replaceChildren();
      } else {
        const fmtS = v => v == null ? DASH : (v < 0 ? MINUS : "+") + cur + Math.round(Math.abs(v)).toLocaleString("en-US");
        pnlReadout.innerHTML = `<span>最新${weekly ? "周" : "日"} <b class="${pnlClass(lastVal)}">${fmtS(lastVal)}</b></span>`
          + `<span>区间累计 <b class="${pnlClass(lastCum)}">${fmtS(lastCum)}</b></span>`
          + `<span class="muted">期内最大回撤 ${fmtS(maxDd)}</span>`;
      }
    }

    const accent = getCSS("--accent");
    const green = getCSS("--positive");
    const red = getCSS("--negative");

    const bars = dailyPnl.map(v => ({
      value: v,
      itemStyle: { color: v == null ? accent : (v >= 0 ? green : red), opacity: 0.85 },
    }));
    const axisMoney = v => (v < 0 ? MINUS : "") + cur +
      (Math.abs(v) >= 1000 ? fixed(Math.abs(v) / 1000, 1) + "k" : Math.abs(v));
    const tipMoney = v => (v < 0 ? MINUS : "") + cur
      + Math.abs(v).toLocaleString("en-US", { maximumFractionDigits: 0 });

    const isMobile = window.innerWidth < 1024;
    // 天数 >30 后启用底部缩放滑块，默认显示最近 ~30 天，可拖动看全程。
    const manyPts = dates.length > 30;
    const zoomStart = manyPts ? Math.max(0, (1 - 30 / dates.length) * 100) : 0;
    // Reserve distinct bottom bands: legend at bottom (0..18px), 18px gap,
    // dataZoom slider above it (36..52px), and xAxis labels cleanly above the slider.
    const opt = {
      ...baseChartOpts(),
      grid: { left: isMobile ? 56 : 70, right: isMobile ? 56 : 70, top: 34, bottom: manyPts ? 94 : 54 },
      legend: { data: [`${period} P&L`, cumName], textStyle: { color: chartTextColor(), fontSize: 10 }, bottom: 0, padding: [2, 0], itemGap: 12 },
      tooltip: {
        ...chartTooltip("axis", "cross"),
        formatter: (params) => {
          const date = params[0]?.axisValue || "";
          const lines = params.map(p => {
            const v = p.value;
            return `${p.marker} ${p.seriesName}: <b>${v != null ? tipMoney(v) : "—"}</b>`;
          });
          const point = series[params[0]?.dataIndex];
          const range = weekly && point ? `${point.first} 至 ${point.last}` : date;
          return [escapeHtml(range), ...lines].join("<br>");
        },
      },
      xAxis: chartAxis({
        type: "category", data: dates,
        // Horizontal labels let the category axis measure their full width
        // when choosing an interval, including after zoom/resize. Rotated
        // labels collided on narrow plots; the slim ECharts bundle has no
        // LabelLayout extension, so hideOverlap cannot rescue those labels.
        axisLabel: { color: chartLabelColor(), fontSize: 10, fontFamily: getCSS("--mono"),
          interval: "auto", formatter: (v) => (v || "").slice(5) },
      }),
      dataZoom: manyPts ? [
        chartDataZoom(zoomStart),
      ] : undefined,
      yAxis: [
        chartAxis({
          type: "value", name: `${period} ${cur}`,
          axisLabel: { color: chartLabelColor(), fontSize: 10, fontFamily: getCSS("--mono"), formatter: axisMoney },
        }),
        chartAxis({
          type: "value", name: `累计 ${cur}`, position: "right",
          // A level, not a flow: it has no reason to start at zero, and an axis
          // pinned there leaves the line against one edge. The range is what is
          // in view plus a margin on each side.
          scale: true, boundaryGap: ["8%", "8%"],
          splitLine: { show: false },
          axisLabel: { color: chartLabelColor(), fontSize: 10, fontFamily: getCSS("--mono"), formatter: axisMoney },
        }),
      ],
      series: [
        { name: `${period} P&L`, type: "bar", data: bars, yAxisIndex: 0, barWidth: "55%" },
        { name: cumName, type: "line", data: cumulative, yAxisIndex: 1,
          itemStyle: { color: accent }, lineStyle: { width: 2 },
          symbol: dates.length > 45 ? "none" : "circle", symbolSize: 4, smooth: 0.1, z: 3 },
      ],
    };
    if (!dates.length) {
      opt.graphic = [{
        type: "text", left: "center", top: "middle",
        style: { text: `暂无${period}盈亏历史，待交易日结算后展示`, fill: chartLabelColor(), fontSize: 13 },
      }];
    } else if (view === "combined" && fx == null) {
      opt.graphic = fxMissingGraphic(FX_MISSING_NOTE);
    }
    charts.dailyPnl.setOption(opt, true);
  }

  function renderRealizedChart() {
    const el = document.getElementById("chart-realized");
    if (!el || !window.echarts) return;
    if (!charts.realized && !initChart("realized", el)) return;

    const r = safe(DATA, "realized_vs_unrealized") || {};
    const rawFx = safe(DATA, "fx", "usdhkd");
    const fx = rawFx != null && Number.isFinite(Number(rawFx)) && Number(rawFx) > 0
      ? Number(rawFx) : null;
    const us = r.us || {}; const hk = r.hk || {}; const cb = r.combined_usd || {};

    // Single USD-eq view, horizontal bars per region
    const cats = ["US", "HK", "合计"];
    const realized = [
      us.realized,
      hk.realized != null && fx != null ? hk.realized / fx : null,
      cb.realized,
    ];
    const unrealized = [
      us.unrealized,
      hk.unrealized != null && fx != null ? hk.unrealized / fx : null,
      cb.unrealized,
    ];

    const green = getCSS("--positive");
    const red = getCSS("--negative");
    const accent = getCSS("--accent");
    const signedBars = (vals, posColor) => vals.map(v => v == null ? null : {
      value: v,
      itemStyle: { color: v < 0 ? red : posColor, opacity: 0.9 },
      label: { color: v < 0 ? red : chartTextColor() },
    });

    const opt = {
      ...baseChartOpts(),
      grid: { left: window.innerWidth < 1024 ? 44 : 70, right: 50, top: 16, bottom: 56 },
      legend: { data: ["已实现", "浮动"], textStyle: { color: chartTextColor(), fontSize: 10 }, bottom: 0, itemGap: 10 },
      tooltip: {
        ...chartTooltip("axis", "shadow"),
        formatter: (params) => {
          const cat = params[0]?.axisValue || "";
          const lines = params.map(p =>
            `${p.marker} ${p.seriesName}: <b>${p.value == null ? DASH : fmtMoney(Math.round(p.value), "USD")}</b>`
          );
          return [cat + " (USD-eq)", ...lines].join("<br>");
        },
      },
      xAxis: chartAxis({
        type: "value",
        axisLabel: { color: chartLabelColor(), fontSize: 10, fontFamily: getCSS("--mono"), hideOverlap: true,
          formatter: (v) => (v < 0 ? MINUS : "") + "$"
            + (Math.abs(v) >= 1000 ? fixed(Math.abs(v) / 1000, 1) + "k" : Math.abs(v)) },
      }),
      yAxis: chartAxis({
        type: "category", data: cats, inverse: true,
        splitLine: { show: false },
        axisLabel: { color: chartLabelColor(), fontSize: 10, fontFamily: getCSS("--mono"), fontWeight: 600 },
      }),
      series: [
        { name: "已实现", type: "bar", data: signedBars(realized, green),
          color: green, itemStyle: { color: green, opacity: 0.9 }, barWidth: 18, barGap: "10%",
          label: { show: true, position: "right", color: chartTextColor(), fontSize: 10,
            formatter: (p) => p.value != null ? fmtMoney(Math.round(p.value), "USD") : "" } },
        { name: "浮动", type: "bar", data: signedBars(unrealized, accent),
          color: accent, itemStyle: { color: accent, opacity: 0.9 }, barWidth: 18,
          label: { show: true, position: "right", color: chartTextColor(), fontSize: 10,
            formatter: (p) => p.value != null ? fmtMoney(Math.round(p.value), "USD") : "" } },
      ],
    };
    // 这张图的 HK 腿永远要折成 USD，所以无论市场切换在哪都标。
    // US 腿照常画，所以标注贴底，不盖在柱子上。
    if (fx == null) {
      opt.graphic = fxMissingGraphic("汇率缺失（fx.usdhkd 无值），HK 腿与合计不出数",
        { left: "center", bottom: 2 });
    }
    charts.realized.setOption(opt, true);
  }

  // =========================================================
  // Weight × Confidence Scatter (Drill, ECharts)
  // =========================================================
  // Small positions pile up in one corner and their names land on each other,
  // on a neighbour's bubble, or on the axis figures. The trimmed ECharts bundle
  // carries no label layout, so each name takes the first side of its bubble
  // that is still free — largest position first — stepping one and then two
  // label heights out when the near sides are taken. A name with no free place
  // at all is written in the line under the chart, so every position is named
  // without a tap.
  function placeBubbleLabels(chart, data, sizeOf) {
    const note = document.getElementById("wc-unlabelled");
    if (typeof chart.convertToPixel !== "function" || !data.length) return;
    const at = value => chart.convertToPixel({ seriesIndex: 0 }, [value[0], value[1]]);
    const origin = at([0, data[0].value[1]]);
    if (!origin) return;
    const minX = origin[0] + 2, maxX = chart.getWidth() - 2;
    const bubbles = data.map(d => { const [x, y] = at(d.value); return { d, x, y, r: sizeOf(d.value) / 2 }; });
    const taken = [];
    const hits = (a, b) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
    const onBubble = (box, b) => {
      const dx = Math.max(box.x0 - b.x, 0, b.x - box.x1), dy = Math.max(box.y0 - b.y, 0, b.y - box.y1);
      return dx * dx + dy * dy < b.r * b.r;
    };
    const height = 12, maxY = chart.getHeight() - 2, unnamed = [];
    bubbles.slice().sort((a, b) => b.r - a.r).forEach(b => {
      const width = String(b.d.name).length * 6.4 + 2;
      let placed = null;
      for (const gap of [4, 4 + height + 2, 4 + 2 * (height + 2)]) {
        const sides = {
          bottom: { x0: b.x - width / 2, y0: b.y + b.r + gap },
          right: { x0: b.x + b.r + gap, y0: b.y - height / 2 },
          top: { x0: b.x - width / 2, y0: b.y - b.r - gap - height },
          left: { x0: b.x - b.r - gap - width, y0: b.y - height / 2 },
        };
        const side = Object.keys(sides).find(name => {
          const box = sides[name];
          box.x1 = box.x0 + width; box.y1 = box.y0 + height;
          return box.x0 >= minX && box.x1 <= maxX && box.y0 >= 2 && box.y1 <= maxY &&
            !taken.some(t => hits(box, t)) && !bubbles.some(other => other !== b && onBubble(box, other));
        });
        if (side) { placed = { position: side, distance: gap }; taken.push(sides[side]); break; }
      }
      if (!placed) unnamed.push(b.d);
      b.d.label = placed || { show: false };
    });
    chart.setOption({ series: [{ data }] });
    if (note) {
      note.hidden = !unnamed.length;
      note.textContent = unnamed.length ? "未标注：" + unnamed.map(d => d.name).join(" · ") : "";
      const detail = unnamed.length ? unnamed.map(d =>
        `${d.name} ${String(d._region || "").toUpperCase()} ${d.value[0]}% · ${d._quad === "no_data" ? "—" : `信心 ${Math.round(d.value[1])}%`}`).join("；") : "";
      note.title = detail;
      note.setAttribute("aria-label", detail);
    }
  }

  function renderWeightConfidence() {
    const el = document.getElementById("chart-weight-conf");
    if (!el || !window.echarts) return;
    if (!charts.weightConf) {
      if (typeof el.getClientRects === "function" && !el.getClientRects().length) return;
      if (typeof el.clientWidth === "number" && el.clientWidth < 2) return;
      if (typeof el.clientHeight === "number" && el.clientHeight < 2) return;
      charts.weightConf = echarts.init(el, null, { renderer: "canvas" });
    }

    const list = safe(DATA, "weight_confidence") || [];
    const quadrantColor = {
      high_risk:      getCSS("--negative"),
      conviction:     getCSS("--accent"),
      low_conv_small: getCSS("--warning"),
      comfort:        getCSS("--positive"),
      no_data:        getCSS("--neutral"),
    };
    const points = list.map(p => ({
      name: p.ticker,
      value: [p.weight_pct, (p.avg_confidence != null ? p.avg_confidence * 100 : null), p.n_actions],
      itemStyle: { color: quadrantColor[p.quadrant] || quadrantColor.no_data },
      _confidence: p.avg_confidence * 100,
      _quad: p.quadrant,
      _region: p.region,
    })).filter(p => p.value[1] != null);

    // No-data tickers: plot at conf=50 (mid) as grey ghost dots — still visible
    const ghosts = list.filter(p => p.avg_confidence == null).map(p => ({
      name: p.ticker,
      value: [p.weight_pct, 50, 0],
      itemStyle: { color: quadrantColor.no_data, opacity: 0.6 },
      _confidence: null,
      _quad: "no_data",
      _region: p.region,
    }));

    // Reserve 20% of the axis for the capped bubble radius and ticker label.
    const maxWeight = Math.max(0, ...list.map(p => Number(p.weight_pct) || 0));
    const weightAxisMax = Math.max(70, Math.ceil(maxWeight / 0.8 / 10) * 10);
    const bubbleSize = (v) => Math.max(14, Math.min(42, 14 + v[0] * 0.6));
    const opt = {
      ...baseChartOpts(),
      grid: { left: 50, right: 30, top: 30, bottom: 50, containLabel: true },
      tooltip: {
        ...chartTooltip("item", "line"),
        formatter: (p) => {
          const q = p.data._quad === "high_risk" ? "高风险"
                  : p.data._quad === "conviction" ? "高信心重仓"
                  : p.data._quad === "low_conv_small" ? "低信心轻仓"
                  : p.data._quad === "comfort" ? "高信心轻仓"
                  : "未结算";
          return `<b>${escapeHtml(p.data.name)}</b> ${p.data._region.toUpperCase()}<br>
            ${p.value[0]}% · 信心 ${p.data._confidence == null ? "—" : fixed(p.data._confidence, 1) + "%"} · n=${p.value[2]}<br>
            <span class="u-ink-data" style="--data-color:${p.color}">${q}</span>`;
        },
      },
      xAxis: chartAxis({
        name: "权重 %", nameLocation: "middle", nameGap: 28,
        type: "value", min: 0, max: weightAxisMax,
        splitLine: { lineStyle: { color: chartGridColor(), opacity: 0.5 } },
        axisLabel: { color: chartLabelColor(), fontSize: 10, fontFamily: getCSS("--mono"), formatter: "{value}%" },
      }),
      yAxis: chartAxis({
        name: "信心 %", nameLocation: "middle", nameGap: 40,
        type: "value", min: 30, max: 100,
        splitLine: { lineStyle: { color: chartGridColor(), opacity: 0.5 } },
        axisLabel: { color: chartLabelColor(), fontSize: 10, fontFamily: getCSS("--mono"), formatter: "{value}%" },
      }),
      // Reference lines: weight=20%, conf=65%
      series: [{
        type: "scatter",
        // Radius is capped; axis headroom follows the largest current weight.
        symbolSize: bubbleSize,
        data: [...points, ...ghosts],
        label: {
          // bottom position avoids label colliding with neighbouring bubbles
          // (notably 00100/07226 cluster) and never overflows the right edge
          show: true, position: "bottom", distance: 4,
          fontSize: 10, color: chartTextColor(),
          formatter: (p) => p.data.name,
        },

        markLine: {
          silent: true,
          symbol: "none",
          lineStyle: { color: chartGridColor(), type: "dashed", width: 1 },
          label: { show: false },
          data: [
            { xAxis: 20 },
            { yAxis: 65 },
          ],
        },
        markArea: {
          silent: true,
          itemStyle: { color: echarts.color.modifyAlpha(quadrantColor.high_risk, .06) },
          data: [[{ xAxis: 20, yAxis: 30 }, { xAxis: weightAxisMax, yAxis: 65 }]],
        },
      }],
    };
    if (!points.length && !ghosts.length) {
      opt.graphic = [{
        type: "text", left: "center", top: "middle",
        style: { text: "暂无数据", fill: chartLabelColor(), fontSize: 13 },
      }];
    }
    charts.weightConf.setOption(opt, true);
    if (typeof charts.weightConf.on === "function" && !charts.weightConf.__clickBound) {
      charts.weightConf.__clickBound = true;
      charts.weightConf.on("click", params => {
        const ticker = params?.data?.name;
        if (ticker && typeof window !== "undefined" && typeof window.openHoldingDrawer === "function") {
          window.openHoldingDrawer(ticker, el);
        }
      });
    }
    charts.weightConf.__relabel = () => placeBubbleLabels(charts.weightConf, opt.series[0].data, bubbleSize);
    charts.weightConf.__relabel();
  }
