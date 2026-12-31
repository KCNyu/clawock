  // =========================================================
  // Utilities — null-safe formatters
  // =========================================================
  const DASH = "—"; // em-dash for missing values

  // The sign of a printed number has one owner, and it is this line. `toFixed`,
  // `String()` and `toLocaleString` all write a loss with the ASCII hyphen, so
  // a rate formatted in place read -7.27% under an amount that read −$7,269
  // (#2957). Text the page formats goes through `fixed` / `numText` or a
  // formatter built on them; a `toFixed` that feeds CSS or SVG stays as it is.
  const MINUS = "−";
  const fixed = (v, digits = 0) => v == null || !Number.isFinite(v) ? DASH : v.toFixed(digits).replace("-", MINUS);

  // A trailing currency can qualify an amount as well as a share price.
  function watchLevelAmountCurrency(key) {
    const match = key.match(/^(.*)_(usd|hkd)$/);
    if (!match || !(match[1].split("_").some(t => ["amount", "budget", "cash", "notional"].includes(t))
        || /_(cumulative_add|rearm_reduction|swap_cap|swap_buy_cap|swap_max_remaining)$/.test(match[1])))
      return null;
    return match[2].toUpperCase();
  }

  const finiteNumber = (value) => {
    if (typeof value !== "number" && !(typeof value === "string" && value.trim())) return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  };
  const fmtMoney = (v, ccy) => {
    const amount = finiteNumber(v);
    if (amount == null) return DASH;
    const sym = ccy === "USD" ? "$" : ccy === "HKD" ? "HK$" : "";
    const abs = Math.abs(amount);
    const n = abs >= 1000
      ? abs.toLocaleString("en-US", { maximumFractionDigits: 0 })
      : abs.toLocaleString("en-US", { maximumFractionDigits: 2 });
    // The minus goes outside the currency symbol, here and nowhere else: one
    // loss used to print as −$7,269 on the command deck and $-7,269 two cards
    // down (#2672).
    return (amount < 0 ? MINUS : "") + sym + n;
  };
  const fmtPct = (v, digits = 2) => {
    const n = finiteNumber(v);
    if (n == null) return DASH;
    return (n >= 0 ? "+" : "") + fixed(n, digits) + "%";
  };
  function deltaSession(delta, leg) {
    const row = delta?.[leg] || {};
    return { value: row.today_pct, text: fmtPct(row.today_pct),
      date: escapeHtml(row.session_date || "日期未核实") };
  }
  // A number or escaped legacy text for HTML. Missing values use DASH. For the
  // places that interpolate a raw field (`${r.pnl_pct}%`) instead of formatting it:
  // there a missing field used to print "undefined%" / "null @ $null" (2026-09-12,
  // found by rendering every tab with the numbers nulled out and then removed).
  const numText = (v) => (v == null || (typeof v === "number" && !isFinite(v))) ? DASH
    : typeof v === "number" ? String(v).replace("-", MINUS) : escapeHtml(v);
  // 「数据健康」那条读数行把每个事实包成一个 .dh-meta-bit（nowrap），折行只允许
  // 发生在 bit 之间。这条规则的前提是**每一段都比屏幕窄**：2026-09-12 的
  // crawl_visibility 一行四个事实挤成一段，390px 实测把整块牌顶宽 158px，顺带
  // 把「逐项」按钮推出卡外（浏览器契约因此变红，而它只有在 UI lane 跑时才会被
  // 看见）。复合读数一律先在这里按分隔点拆短，让 nowrap 的前提由代码保证，
  // 而不是靠下一个人记得。
  const metaBits = (...lines) => lines
    .flatMap(line => String(line == null ? "" : line).split(" · "))
    .map(part => part.trim())
    .filter(Boolean);
  // The decision trail (fills, their scope, the plan timeline) ships in its own
  // sidecar since 2026-09-12. A generation published before the move still has
  // the sections on the main document, so read the sidecar first and fall back.
  const trail = (key) => {
    const side = DATA && DATA.decision_trail;
    if (side && side[key] != null) return side[key];
    return DATA ? DATA[key] : undefined;
  };
  const fmtNum = (v, digits = 2) => {
    if (v == null || !isFinite(v)) return DASH;
    return fixed(v, digits);
  };
  const pnlClass = (v) => {
    const n = finiteNumber(v);
    if (n > 0) return "pos";
    if (n < 0) return "neg";
    return "neutral";
  };
  const sparkLensSVG = `<svg aria-hidden="true" width="52" height="18" viewBox="0 0 52 18" fill="none">`
      + `<polyline stroke="currentColor" stroke-width="1.5"/><circle r="2.5" fill="currentColor"/></svg>`;
  function drawSparkLens(svg, points, i, valueOf) {
    // Magnify up to seven adjacent sessions. Keep the selected point on
    // the real observation even at the two ends of the series.
    const start = Math.max(0, Math.min(i - 3, points.length - 7));
    const values = points.slice(start, start + 7).map(valueOf);
    const low = Math.min(...values), span = Math.max(...values) - low;
    const x = j => 3 + 46 * j / (values.length - 1);
    const y = v => span ? 15 - 12 * (v - low) / span : 9;
    svg.querySelector("polyline").setAttribute("points", values.map((v, j) => `${x(j)},${y(v)}`).join(" "));
    const marker = svg.querySelector("circle");
    marker.setAttribute("cx", x(i - start));
    marker.setAttribute("cy", y(values[i - start]));
  }

  // Inline-SVG sparkline. Handles null gaps and degenerate (flat / 1-point) series.
  // Renders up to 30 observations with soft area wash + glowing endpoint dot (books.svg language).
  // Carries data-spark-* attributes so delegated SparkHover provides interactive crosshair readouts.
  function sparklineSVG(series, w = 56, h = 18, opts = null) {
    const raw = (series || []).filter(v => v != null && isFinite(v));
    const pts = raw.length > 30 ? raw.slice(-30) : raw;
    if (pts.length < 2) {
      return `<svg width="${w}" height="${h}" class="spark muted-spark" aria-hidden="true"><line x1="2" y1="${h/2}" x2="${w-2}" y2="${h/2}" stroke="currentColor" stroke-width="1" opacity="0.3"/></svg>`;
    }
    const min = Math.min(...pts), max = Math.max(...pts);
    const flat = min === max;
    const range = max - min || 1;
    const padX = 2.5, padY = 2.5;
    const stepX = (w - padX * 2) / (pts.length - 1);
    const coords = pts.map((v, i) => [
      padX + i * stepX,
      flat ? h / 2 : h - padY - ((v - min) / range) * (h - padY * 2),
    ]);
    const path = coords.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
    const first = pts[0], last = pts[pts.length - 1];
    const cls = last > first ? "spark-up" : (last < first ? "spark-down" : "spark-flat");
    const [lastX, lastY] = coords[coords.length - 1];
    const [firstX] = coords[0];
    const base = Math.min(h - 1, Math.max(...coords.map(c => c[1])) + 1);
    const area = flat ? "" : `<path class="spark-area" d="${path} L${lastX.toFixed(1)},${base.toFixed(1)} L${firstX.toFixed(1)},${base.toFixed(1)} Z"/>`;
    const label = opts && opts.label ? escapeHtml(opts.label) : "近期走势";
    const unit = opts && opts.unit ? escapeHtml(opts.unit) : "";
    const flatNote = flat ? escapeHtml((opts && opts.flatNote) || "无变化") : "";
    const ptsAttr = pts.map(v => Number(v).toFixed(3)).join(",");
    const ariaBase = label.endsWith("走势") ? label : `${label}走势`;
    const aria = flat ? `${ariaBase}（${flatNote}）` : ariaBase;
    const role = opts?.inspect
      ? `role="slider" tabindex="0" aria-valuemin="0" aria-valuemax="${pts.length - 1}" aria-valuenow="${pts.length - 1}" aria-valuetext="${unit}${last}"`
      : 'role="img"';
    return `<svg width="${w}" height="${h}" class="spark ${cls} is-scrub-spark" ${role} aria-label="${aria}" data-spark-pts="${ptsAttr}" data-spark-label="${label}" data-spark-unit="${unit}"${flat ? ` data-spark-flat="${flatNote}"` : ""} viewBox="0 0 ${w} ${h}">
      ${area}
      <path d="${path}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"/>
      <line class="spark-xhair" x1="${lastX.toFixed(1)}" y1="1" x2="${lastX.toFixed(1)}" y2="${(h - 1).toFixed(1)}" stroke="currentColor" stroke-width="1" stroke-dasharray="2 2" opacity="0"/>
      <circle class="spark-hover-dot" cx="${lastX.toFixed(1)}" cy="${lastY.toFixed(1)}" r="2.6" fill="currentColor" opacity="0"/>
      <circle cx="${lastX.toFixed(1)}" cy="${lastY.toFixed(1)}" r="3.2" fill="currentColor" fill-opacity="0.22"/>
      <circle cx="${lastX.toFixed(1)}" cy="${lastY.toFixed(1)}" r="1.7" fill="currentColor"/>
    </svg>`;
  }

  function uiIcon(id, cls = "") {
    return `<svg class="ui-ic${cls ? " " + cls : ""}" aria-hidden="true" focusable="false"><use href="#${id}"/></svg>`;
  }

  // Highlight decision-contract keywords subtly in risk/plan narratives.
  function highlightKeywords(escapedHtml) {
    return String(escapedHtml || "").replace(
      /(硬止损|杠杆|集中度|证据|反方|对账)/g,
      '<mark class="kw-hl">$1</mark>'
    ).replace(
      /\((green|red|yellow|amber|ok|warn|bad)\)/gi,
      '<span class="u-white-space-nowrap">($1)</span>'
    );
  }

  // 数据串里混进来的 emoji（风控指令、数据检查）一律不渲染：
  // 状态由文字和颜色承担，emoji 只会把面板拉回「AI 生成」的观感。(#869 #874)
  const EMOJI_RE = /[#*0-9]\uFE0F?\u20E3|[\p{Extended_Pictographic}\p{Emoji_Presentation}\p{Emoji_Modifier}\uFE0F\u200D\u{E0020}-\u{E007F}]/gu;
  const stripEmoji = (s) => String(s == null ? "" : s).replace(EMOJI_RE, "").replace(/\s{2,}/g, " ").trim();

  // Preserve whitespace in multiline details and attributes.
  const escapeHtml = (s) => String(s == null ? "" : s).replace(EMOJI_RE, "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  const safe = (obj, ...path) => {
    let cur = obj;
    for (const k of path) {
      if (cur == null) return null;
      cur = cur[k];
    }
    return cur == null ? null : cur;
  };

  // =========================================================
  // Theme detection — for ECharts dark/light
  // =========================================================
  const isDark = () => window.matchMedia("(prefers-color-scheme: dark)").matches;
  const THEME_CSS_KEYS = [
    "--accent", "--accent-soft", "--accent-halo", "--accent-strong", "--bg", "--border-strong", "--border-subtle", "--focus",
    "--font", "--mono", "--negative", "--neutral", "--overlay", "--positive",
    "--shade-2", "--shade-4", "--surface-1", "--text-primary", "--text-secondary",
    "--text-tertiary", "--warning",
    // Chart-only categorical hues (docs/design/dashboard-css-spec.md §2.7).
    "--viz-1", "--viz-2", "--viz-3", "--viz-4", "--viz-5", "--viz-6", "--viz-warm",
  ];
  let _themeCSS = null;
  function readThemeCSS() {
    if (_themeCSS) return _themeCSS;
    const styles = getComputedStyle(document.documentElement);
    _themeCSS = Object.fromEntries(
      THEME_CSS_KEYS.map(k => [k, styles.getPropertyValue(k).trim()])
    );
    return _themeCSS;
  }
  const getCSS = (varName) => readThemeCSS()[varName] || "";
  const invalidateThemeCSS = () => { _themeCSS = null; };
  const chartTextColor = () => getCSS("--text-primary") || (isDark() ? "#F2F6FB" : "#101821");
  const chartLabelColor = () => getCSS("--text-tertiary") || (isDark() ? "#818EA0" : "#5E6D7D");
  const chartGridColor = () => getCSS("--border-subtle") || (isDark() ? "#1D2937" : "#D8E0E8");

  // =========================================================
  // State
  // =========================================================
  let DATA = null;
  let PNL_PERIOD = "daily";
  let holdingsSort = { key: "current_value", dir: "desc" };
  const charts = {
    equity: null, dailyPnl: null, realized: null, sector: null,
    weightConf: null, shadow: null, aiWinRate: null,
    shadowPortfolioUsd: null, shadowPortfolioHkd: null,
  };
  // Lightweight no-op stubs replaced when dashboard.charts.js loads on demand
  // for chart-bearing tabs (Holdings / Reflect). Overview uses inline SVG only.
  function ensureTabCharts() {}
  function ensureVisibleCharts() {}
  function syncChartSizes() {}
  function paintCharts() {}
  function setShadowPortfolioExpanded() {}
  function setMarketView() {}
  function renderDailyPnlChart() {}
  function renderRiskDrawdownChart() {}
  function setEquityBenchmarkVisibility() {}


  // Daily P&L is a flow: each market session contributes its latest reading
  // once, even when the other market has moved to its next session. Equity
  // and total-profit snapshots are stocks and keep their separate collapse.
  function sessionDailyPnl(snapshots, view, fx) {
    const byDate = new Map();
    snapshots.forEach(s => byDate.set(s.date, s));
    const rows = Array.from(byDate.values()).sort((a, b) => a.date.localeCompare(b.date));
    const legs = view === "us" ? ["us"] : view === "hk" ? ["hk"] : ["us", "hk"];
    const latest = new Map();
    rows.forEach(s => legs.forEach(leg => {
      if (s[leg + "_today_change"] == null) return;
      const date = s[leg + "_asof"] || s.date;
      latest.set(leg + ":" + date, { leg, date, value: Number(s[leg + "_today_change"]) });
    }));
    const days = new Map();
    latest.forEach(({ leg, date, value }) => {
      const pnl = view === "combined" && fx == null ? null
        : view === "combined" && leg === "hk" ? value / fx : value;
      const previous = days.get(date) || 0;
      days.set(date, pnl == null ? null : previous + pnl);
    });
    return Array.from(days, ([date, pnl]) => ({ date, pnl }))
      .sort((a, b) => a.date.localeCompare(b.date));
  }

  // Group the already deduplicated exchange dates. UTC keeps Monday stable
  // across viewer time zones and DST. Sum the same cents as the daily chart.
  function sessionWeeklyPnl(days) {
    const weeks = [];
    for (const { date, pnl } of days) {
      const day = new Date(date + "T00:00:00Z");
      if (!Number.isFinite(day.getTime())) continue;
      day.setUTCDate(day.getUTCDate() - (day.getUTCDay() + 6) % 7);
      const monday = day.toISOString().slice(0, 10);
      let week = weeks[weeks.length - 1];
      if (!week || week.date !== monday) {
        week = { date: monday, first: date, last: date, days: 0, up: 0, pnl: 0 };
        weeks.push(week);
      }
      week.last = date;
      week.days++;
      const cents = Number.isFinite(pnl) ? Math.round(pnl * 100) : null;
      if (cents > 0) week.up++;
      week.pnl = cents == null || week.pnl == null ? null
        : (Math.round(week.pnl * 100) + cents) / 100;
    }
    return weeks;
  }
