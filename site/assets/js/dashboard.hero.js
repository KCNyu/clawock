  function computeWatchRows() {
    const plans = (safe(DATA, "recent_plans") || []).slice()
      .sort((a, b) => String(b.date || "").localeCompare(String(a.date || "")));
    const latest = plans[0];
    const wl = latest ? safe(latest, "plan", "watch_levels") : null;
    if (!wl || typeof wl !== "object" || !Object.keys(wl).length) return { date: null, rows: [] };

    const hmap = {};
    const watchHoldings = safe(DATA, "watch_holdings");
    (Array.isArray(watchHoldings) ? watchHoldings : flatHoldings())
      .forEach(h => { if (h.ticker) hmap[String(h.ticker).toUpperCase()] = h; });
    const idx = safe(DATA, "indices") || {};
    const hkTot = safe(DATA, "totals", "hk") || {};
    const LABELS = { stop:"止损", support:"支撑", breakdown:"破位", target:"目标",
      derisk:"强制减仓", force:"强制减仓", trim_trigger:"减仓触发", trim:"减仓",
      trigger:"触发", resist:"压力", resistance:"压力" };
    const FIRES_BELOW = ["stop", "breakdown", "derisk", "support", "floor"];
    const FIRES_ABOVE = ["breakout", "reclaim", "reentry", "resist", "resistance", "target", "trim"];
    const WORDS = { hstech:"恒科", hsi:"恒指", book:"账面", us:"美", hk:"港", stop:"止损",
      support:"支撑", breakdown:"破位", breakout:"突破", target:"目标", force:"强制",
      derisk:"减仓", trim:"减仓", trigger:"触发", resist:"压力", resistance:"压力",
      reclaim:"收复", reentry:"重回", floor:"底线", ma:"均线", low:"低点", high:"高点",
      prior:"前", close:"收盘", yield:"收益率", alert:"预警", date:"日期", next:"下次",
      breakeven:"回本", chandelier:"吊灯", swap:"换仓", cap:"额度",
      budget:"预算", cash:"现金", amount:"金额", notional:"名义金额" };

    function resolve(key, val) {
      const k = key.toLowerCase();
      const amountCurrency = watchLevelAmountCurrency(k);
      if (amountCurrency)
        return { cur: null, ccy: amountCurrency, who: null, strip: [k.split("_")[0]] };
      // The unit belongs to the key even when its subject is an index.
      let index = null;
      if (k.includes("hstech")) index = { cur: safe(idx,"HSTECH","price"), who:"恒科", strip:["hstech"] };
      else if (k.includes("hsi") || k.includes("hang") || k.includes("seng")) index = { cur: safe(idx,"HSI","price"), who:"恒指", strip:["hsi","hang","hangseng","seng"] };
      else if (k.includes("spx") || k.includes("sp500")) index = { cur: safe(idx,"SPX","price"), who:"SPX", strip:["spx","sp500"] };
      else if (k.includes("ndx") || k.includes("nasdaq")) index = { cur: safe(idx,"NDX","price"), who:"NDX", strip:["ndx","nasdaq"] };
      if (index) {
        const isPct = /(^|[_\-])(pct|percent)([_\-]|$)/.test(k);
        return { ...index, cur: isPct ? null : index.cur, ccy: isPct ? "%" : "", isPct,
                 strip: index.strip.concat(isPct ? ["pct", "percent"] : []) };
      }
      const legLoss = /^(hk|us)_leg_float_loss_pct$/.exec(k);
      if (legLoss) {
        const leg = legLoss[1];
        return { cur: safe(DATA, "totals", leg, "pnl_pct") ?? null, ccy: "%", isPct: true,
                 who: "账面 " + leg.toUpperCase(), strip: [leg, "leg", "pct"] };
      }
      if (k.includes("book") || k.includes("derisk")) {
        // book_force_derisk_{hk,us}_pct = 账面回撤到 X% 强制减仓。是百分比阈值，
        // 不是价格 → 拿对应区域的账面回报率% 比较（旧代码误用绝对 HKD 金额→显示 -22042%）。
        const usTot = safe(DATA, "totals", "us") || {};
        const isUs = k.includes("us");
        const toks = k.split(/[_\-]/);
        // book_force_derisk_{usd,hkd} 是账面浮亏金额阈值（-300 = -$300，不是 -300%）
        // → 拿对应区域的 pnl_{usd,hkd} 比较，按金额渲染（#1531）。带 pct 的仍按百分比。
        if (!toks.includes("pct") && (toks.includes("usd") || toks.includes("hkd"))) {
          return { cur: isUs ? usTot.pnl_usd : hkTot.pnl_hkd, ccy: isUs ? "USD" : "HKD",
                   who: isUs ? "账面 US" : "账面 HK", strip:["book","hk","us"] };
        }
        const cur = isUs ? usTot.pnl_pct : hkTot.pnl_pct;
        // keep force/derisk tokens so labelOf → "强制减仓"; strip only who/unit tokens.
        return { cur, ccy:"%", who: isUs ? "账面 US" : "账面 HK",
                 strip:["book","hk","us","pct"], isPct:true };
      }
      const tokens = key.split(/[_\-]/);
      const tok = tokens.find(t => hmap[t.toUpperCase()]) || tokens[0];
      // Names are supplied by the same holding projection as ticker/quote.
      // Resolve a unique name only; an ambiguous prefix has no price basis.
      const named = Object.values(hmap).filter(h => {
        const name = String(h.name || "").replace(/[-－](W|SW|B)$/i, "").toLowerCase();
        return name && name === tok.toLowerCase();
      });
      const h = hmap[tok.toUpperCase()] || (named.length === 1 ? named[0] : null);
      // spch_breakdown_pct: -4 is a percent threshold whose base the key does
      // not name (cost? today's open?), so it gets no current value and no
      // distance — printed as $-4.00 against the price it read +340% (#2196).
      if (/(^|[_\-])(pct|percent)([_\-]|$)/.test(k))
        return { cur: null, ccy:"%", who: h ? tok.toUpperCase() : null,
                 strip: (h ? [tok.toLowerCase()] : []).concat(["pct", "percent"]), isPct:true };
      if (h) {
        // A price an order of magnitude away from the instrument's own quote
        // is another subject's number, not a distance: `spch_prior_20d_low`
        // (SPCX's 120.39) read against the SPCH ETF at 7.84 printed -93.5%
        // (#3495). Same 10x threshold as brief_postflight's
        // WATCH_LEVEL_MAX_RATIO; the target still prints, the false distance
        // does not.
        const px = h.current_price == null ? null : Number(h.current_price), lv = Number(val);
        if (px > 0 && lv > 0 && Math.max(px / lv, lv / px) >= 10)
          return { cur: null, ccy: h.region === "hk" ? "HKD" : "USD",
                   who: tok.toUpperCase(), strip:[tok.toLowerCase()] };
        return { cur: px, ccy: h.region === "hk" ? "HKD" : "USD", who: tok.toUpperCase(), strip:[tok.toLowerCase()] };
      }
      // Unresolved subject: `who` falls back to this same first token, so strip
      // it here too or the row reads 「RKLB | rklb ma200 reclaim」 (#2211).
      return { cur: null, ccy:"", who: null, strip: [tok.toLowerCase()] };
    }
    const labelOf = (toks) => {
      const joined = toks.join("_");
      for (const k in LABELS) if (joined.includes(k)) return LABELS[k];
      // No single label fits: say each word the way the WeChat card does
      // (brief_render._LEVEL_WORDS, #2194) instead of echoing the raw key.
      const words = toks.map(t => WORDS[t]
        || (/^ma\d+$/.test(t) ? `${t.slice(2)}日线`
          : /^zscore\d+$/.test(t) ? `${t.slice(6)}日 z 值`
          : /^\d+[dy]$/.test(t) ? t.slice(0, -1) + (t.endsWith("d") ? "日" : "年") : t));
      return words.length ? words.join(" ") : "触发位";
    };

    // A level the plan left empty has nothing to watch; printed, it read 「null」
    // (the sparse-payload spec caught it once #2134 put the levels back).
    const rows = Object.entries(wl).filter(([, val]) => val != null).map(([key, val]) => {
      const r = resolve(key, val);
      const who = r.who || key.split(/[_\-]/)[0].toUpperCase();
      const toks = key.toLowerCase().split(/[_\-]/).filter(t => !r.strip.includes(t) && t !== "hkd" && t !== "usd");
      const label = labelOf(toks);
      const numeric = (typeof val === "number" && isFinite(val));
      const cur = (numeric && r.cur != null && isFinite(r.cur)) ? r.cur : null;
      let dist = null, ad = null, fired = false, side = null;
      // % thresholds (book derisk guards): distance is percentage POINTS (cur - val);
      // price levels: relative distance to the level.
      if (cur != null) {
        dist = r.isPct ? (cur - val) : (cur - val) / Math.abs(val) * 100;
        ad = Math.abs(dist);
        // |dist| alone painted a derisk line crossed by 232% as the calmest
        // row on the card (#2195). A key that says which way it fires is
        // fired once the current value is past it on that side.
        const allToks = key.toLowerCase().split(/[_\-]/);
        const down = allToks.some(t => FIRES_BELOW.includes(t));
        const up = allToks.some(t => FIRES_ABOVE.includes(t));
        if (down !== up) {
          side = down ? "below" : "above";
          fired = down ? cur <= val : cur >= val;
        }
      }
      return { who, label, val, cur, ccy: r.ccy, numeric, dist, ad, fired, side, isPct: !!r.isPct,
               cond: numeric ? null : String(val) };
    });
    // fired risk guard → other fired level → nearest resolvable numeric →
    // numeric-without-current → condition-only
    rows.sort((a, b) => {
      const rank = x => (x.fired ? (x.side === "below" ? -2 : -1)
        : x.ad != null ? 0 : (x.numeric ? 1 : 2));
      const ra = rank(a), rb = rank(b);
      if (ra !== rb) return ra - rb;
      return ra <= 0 ? a.ad - b.ad : 0;
    });
    return { date: latest.date || null, rows };
  }

  function decisionDeltaSummary() {
    const summary = safe(DATA, "decision_delta_summary");
    if (summary) return summary;
    const delta = safe(DATA, "decision_delta") || {};
    return {
      new_count: (delta.new || []).length,
      changed_count: (delta.changed || []).length,
      triggered_count: (delta.triggered || []).length,
      active_overrides_count: (delta.active_overrides || []).length,
      has_material_change: !!delta.has_material_change,
    };
  }

  function moversHeadLabel(DATA, movers) {
    const sessions = [...new Set((movers || [])
      .map(x => x && x.session).filter(Boolean))];
    if (sessions.length > 1) return "异动 · 最近收盘";
    const generated = new Date(safe(DATA, "generated_at") || "");
    if (sessions.length === 1 && !isNaN(generated)) {
      return sessions[0] === dhHktDay(generated) ? "今日异动" : "异动 · 最近收盘";
    }
    var stamp = String(safe(DATA, "last_updated") || "");
    var match = stamp.match(/^(\d{4})[\/-](\d{2})[\/-](\d{2})\s+(\d{2}):(\d{2})/);
    var built = Date.parse(String(safe(DATA, "generated_at") || ""));
    if (!match || !isFinite(built)) return "今日异动";
    var session = Date.parse(
      match[1] + "-" + match[2] + "-" + match[3] + "T" + match[4] + ":" + match[5] + ":00+08:00");
    if (!isFinite(session) || built - session < 20 * 3600 * 1000) return "今日异动";
    return "异动 · 最近收盘";
  }

  function renderTodayHighlights() {
    const el = document.getElementById("today-highlights");
    const mvEl = document.getElementById("today-movers");
    if (!el) return;
    const chips = [];
    const chip = (tone, k, v, d, meterPct, title) =>
      `<div class="hl-chip tone-${tone}"${title ? ` title="${escapeHtml(title)}"` : ""}>`
      + `<div class="hl-row"><span class="hl-k">${k}</span>`
      + (v ? `<span class="hl-v">${v}</span>` : "") + `</div>`
      + (d ? `<div class="hl-d">${d}</div>` : "")
      + (meterPct == null ? ""
        : `<span class="hl-meter" aria-hidden="true"><i style="width:${meterPct.toFixed(1)}%"></i></span>`)
      + `</div>`;

    const rg = safe(DATA, "regime");
    if (rg && rg.label) {
      const map = { risk_on:  { tone:"ok",   stance:"默认持有", title:"默认持有" },
                    neutral:  { tone:"flat", stance:"", title:"按常规条件判断" },
                    risk_off: { tone:"bad",  stance:"先减杠杆", title:"偏防御·先减杠杆" } };
      const r = map[rg.label] || map.neutral;
      chips.push(chip(r.tone, "市场",
        ({ risk_on: "偏进取", risk_off: "偏防御", neutral: "中性" })[rg.label] || "待确认",
        escapeHtml(r.stance), null, r.title));
    }

    const dd = decisionDeltaSummary();
    const changedN = dd.changed_count || 0;
    const newN = dd.new_count || 0;
    const triggeredN = dd.triggered_count || 0;
    if (dd.has_material_change || changedN || newN || triggeredN) {
      const deltaValue = triggeredN
        ? `${triggeredN} 触发`
        : `${newN + changedN} 项变动`;
      const deltaDetail = triggeredN
        ? `新增 ${newN} · 调整 ${changedN}`
        : `新增 ${newN} · 调整 ${changedN}`;
      chips.push(chip(triggeredN ? "bad" : changedN || newN ? "warn" : "ok",
        "决策变化", deltaValue, deltaDetail));
    }

    const add = safe(DATA, "add_side");
    if (add) {
      const counts = add.counts || {};
      const closest = add.closest || (add.rows || [])[0] || {};
      if (add.pending) {
        chips.push(chip("flat", "加仓面", "待生成", "盘前简报后更新"));
      } else {
        const candidateN = counts.candidate || 0;
        const waitN = counts.wait || 0;
        const rejectN = counts.reject || 0;
        const pct = closest.pct_from_high;
        const nearText = closest.ticker && pct != null
          ? `${escapeHtml(closest.ticker)} 收盘距 20 日高 ${fmtPct(Number(pct), 1)}`
          : (add.why_no_candidate ? escapeHtml(add.why_no_candidate) : "");
        const value = candidateN ? `候选 ${candidateN}` : rejectN ? `挡住 ${rejectN}`
          : add.cold_start && !waitN ? "冷启动" : `等 ${waitN}`;
        chips.push(chip(candidateN ? "ok" : rejectN ? "bad" : "warn", "加仓面",
          value, nearText, null, add.why_no_candidate || closest.needs || ""));
      }
    }

    const near = (computeWatchRows().rows || []).find(r => r.ad != null);
    if (near) {
      const fire = near.fired || near.ad < 2;
      const meter = near.fired ? 100 : Math.max(0, Math.min(100, 100 - near.ad * 10));
      const fmtVal = (v) => near.isPct ? fmtPct(v, 1) : fmtMoney(v, near.ccy);
      const distTxt = near.isPct ? `${near.dist >= 0 ? "+" : ""}${fixed(near.dist, 1)}pp` : fmtPct(near.dist, 1);
      chips.push(chip(fire ? "bad" : near.ad < 5 ? "warn" : "flat",
        `${escapeHtml(near.who)}·${escapeHtml(near.label)}`,
        fmtVal(near.val),
        `现 ${fmtVal(near.cur)} ${distTxt}${near.fired ? " 已触发" : fire ? " 临近" : ""}`,
        meter));
    }

    const movers = (safe(DATA, "today_movers") || []).slice(0, 3);

    const cat = safe(DATA, "catalysts") || {};
    const today = (String(safe(DATA, "last_updated") || "").slice(0,10).replace(/\//g, "-"))
      || new Date().toISOString().slice(0,10);
    const todays = [];
    (cat.macro_events||[]).forEach(e => { if (e.date === today) todays.push(`${e.type} ${e.detail}`); });
    (cat.earnings||[]).forEach(e => { if (String(e.date||"").slice(0,10) === today) todays.push(`财报 ${e.ticker||e.symbol||""}`); });
    (cat.fomc||[]).forEach(e => { if (String(e.date||"").slice(0,10) === today) todays.push(`FOMC ${e.detail||""}`); });
    if (todays.length) {
      const head = todays[0].split(" ")[0] || "";
      const rest = todays[0].slice(head.length).trim();
      chips.push(chip("flat", "今日事件", escapeHtml(head), escapeHtml(rest)));
    }

    const dm = safe(DATA, "decision_metrics") || {};
    if (dm.brier != null) {
      const brierN = safe(dm, "calibration", "active", "n");
      const thin = brierN == null || brierN < 8;
      const sample = brierN == null ? "样本量未知" : `n=${brierN}${thin ? " 样本少" : ""}`;
      const baseline = dm.brier_baseline_loo == null ? "" : `基线 ${fixed(Number(dm.brier_baseline_loo), 3)}`;
      chips.push(chip(thin ? "flat" : dm.brier_beats_baseline ? "ok" : "warn", "Brier · 30 日",
        fixed(Number(dm.brier), 3), [baseline, sample].filter(Boolean).join(" · ")));
    }

    if (!chips.length && !movers.length) {
      el.style.display = "";
      el.replaceChildren();
      if (mvEl) mvEl.replaceChildren();
      return;
    }
    el.style.display = "";
    const maxAbs = Math.max(...movers.map(x => Math.abs(x.today_change_pct || 0)), 1);
    const mvRow = x => {
      const pct = x.today_change_pct || 0;
      const w = Math.abs(pct) / maxAbs * 46;
      const sess = x.session ? `${escapeHtml(String(x.session).slice(5))} 场` : "";
      return `<div class="hl-mv">`
        + `<span class="hl-mv-t">${escapeHtml(x.ticker || DASH)}</span>`
        + `<span class="hl-mv-bar"><i class="${pct >= 0 ? "up" : "down"}"`
        + ` style="width:${w.toFixed(1)}%"></i></span>`
        + `<span class="hl-mv-p ${pct >= 0 ? "pos" : "neg"}">${fmtPct(pct)}</span>`
        + (sess ? `<span class="hl-mv-s">${sess}</span>` : "")
        + `</div>`;
    };
    const moversHead = moversHeadLabel(DATA, movers);
    const moversRow = movers.length
      ? `<div class="hl-movers" role="img" aria-label="${escapeHtml(moversHead)}前 ${movers.length}：`
        + movers.map(x => `${escapeHtml(x.ticker || DASH)} ${fmtPct(x.today_change_pct)}`).join("、")
        + `"><div class="hl-mv-head">${escapeHtml(moversHead)}</div>${movers.map(mvRow).join("")}</div>`
      : "";
    el.innerHTML = chips.slice(0, 5).join("");
    if (mvEl) mvEl.innerHTML = moversRow;
  }

  function formatAnomalyDetail(detail) {
    const clean = stripEmoji(detail || "").trim();
    if (!clean) return "";
    return clean
      .replace(/\bleveraged ETF:\s*/gi, "杠杆 ETF · ")
      .replace(/\bweight\s+/gi, "仓位 ")
      .replace(/\s*\+\s*pnl\s+/gi, " · 盈亏 ")
      .replace(/\bpnl\s+/gi, "盈亏 ")
      .replace(/-(?=\d)/g, MINUS);
  }

  function renderOverviewSummaries() {
    const anomalyCount = document.getElementById("overview-anomaly-count");
    const anomalySummary = document.getElementById("overview-anomaly-summary");
    const anomalies = safe(DATA, "anomalies") || [];
    if (anomalyCount) {
      const sevClass = anomalies.some(a => a.severity === "high")
        ? "neg" : anomalies.length ? "warn-text" : "pos";
      anomalyCount.className = "overview-anomaly-count " + sevClass;
      anomalyCount.innerHTML = `${anomalies.length}<span class="overview-anomaly-unit">项</span>`;
    }
    if (anomalySummary) {
      const highN = anomalies.filter(a => a.severity === "high").length;
      const top = anomalies.find(a => a.severity === "high") || anomalies[0];
      if (!anomalies.length) {
        anomalySummary.textContent = "无异常";
      } else {
        const detail = formatAnomalyDetail(top?.detail || "");
        const badge = highN ? `<span class="oa-sev">${highN} 项高危</span>` : "";
        const lead = `<span class="oa-top"><span class="oa-tk">${escapeHtml(top?.ticker || DASH)}</span>`
          + (detail ? ` ${escapeHtml(detail)}` : "") + `</span>`;
        anomalySummary.innerHTML = badge + lead;
      }
    }
  }

  const _heroFoldVersion = new WeakMap();

  function renderHeroHealthFold(forceOpen = false) {
    const fold = document.getElementById("data-health")?.closest("details.reading-fold");
    if (fold && !fold.open && !forceOpen) {
      const tone = renderDataHealth(true);
      if (tone === "ok") delete fold.dataset.userToggled;
      if ((tone === "warn" || tone === "bad") && !fold.dataset.userToggled) {
        fold.open = true;
      } else {
        return;
      }
    }
    const tone = renderDataHealth(false);
    if (fold && tone === "ok") delete fold.dataset.userToggled;
    renderSearchVisibility();
    if (fold) {
      _heroFoldVersion.set(fold, RENDER_VERSION);
      fold.querySelectorAll(".hero-section.is-pending").forEach(card => card.classList.remove("is-pending"));
    }
  }

  function renderHeroLedgerFold(forceOpen = false) {
    const fold = document.getElementById("portfolio-review")?.closest("details.reading-fold");
    if (fold && !fold.open && !forceOpen) return;
    renderPortfolioReview();
    renderGoldDca();
    if (fold) {
      _heroFoldVersion.set(fold, RENDER_VERSION);
      fold.querySelectorAll(".hero-section.is-pending").forEach(card => card.classList.remove("is-pending"));
    }
  }

  function bindHeroFolds() {
    const panel = document.getElementById("panel-hero");
    if (!panel || panel.dataset.foldsBound) return;
    panel.dataset.foldsBound = "1";
    panel.querySelectorAll("details.reading-fold").forEach(fold => {
      const hydrate = forceOpen => {
        if (!DATA || _heroFoldVersion.get(fold) === RENDER_VERSION) return;
        if (fold.querySelector("#data-health")) renderHeroHealthFold(forceOpen);
        else if (fold.querySelector("#portfolio-review")) renderHeroLedgerFold(forceOpen);
      };
      const summary = fold.querySelector(":scope > summary");
      if (summary) {
        summary.addEventListener("click", () => {
          if (fold.open) {
            fold.dataset.userToggled = "1";
          } else {
            delete fold.dataset.userToggled;
            hydrate(true);
          }
        });
      }
      fold.addEventListener("toggle", () => {
        if (fold.open) hydrate(false);
      });
    });
  }

  const TAB_RENDERERS = {
    hero: [
      renderCommandDeck, renderHeroHealthFold, renderRiskGuardrail,
      renderOverviewSummaries, renderMarketSnapshot, renderTodayHighlights,
      renderHeroLedgerFold, setupVerdictDeck, bindHeroFolds,
    ],
  };
  let RENDER_VERSION = 0;
  const _tabRenderVersion = new Map();

  function registerDetailRenderers(renderers) {
    Object.entries(renderers || {}).forEach(([tab, functions]) => {
      if (tab === "hero" || !Array.isArray(functions)) return;
      TAB_RENDERERS[tab] = functions;
    });
  }
  window.registerDetailRenderers = registerDetailRenderers;

  function hasTabRenderer(t) {
    return Array.isArray(TAB_RENDERERS[t]);
  }

  function renderTab(t, version = RENDER_VERSION) {
    if (!DATA || !hasTabRenderer(t) || _tabRenderVersion.get(t) === version) return;
    TAB_RENDERERS[t].forEach(fn => fn());
    _tabRenderVersion.set(t, version);
    const panel = document.querySelector(`.panel[data-panel="${t}"]`);
    if (panel) panel.querySelectorAll(".hero-section.is-pending").forEach(card =>
      card.classList.remove("is-pending"));
  }

  function renderLandingTab(t, version, done) {
    if (version !== RENDER_VERSION) return;
    if (currentTab() !== t) {
      done();
      return;
    }
    renderTab(t, version);
    done();
  }

  function refreshTab(t) {
    if (!DATA || !hasTabRenderer(t) || currentTab() !== t) return;
    TAB_RENDERERS[t].forEach(fn => fn());
    _tabRenderVersion.set(t, RENDER_VERSION);
    const panel = document.querySelector(`.panel[data-panel="${t}"]`);
    if (panel) panel.querySelectorAll(".hero-section.is-pending").forEach(card =>
      card.classList.remove("is-pending"));
    if (currentTab() === t) ensureTabCharts(t);
  }

  function render(onPaint) {
    if (!DATA) return;
    const version = ++RENDER_VERSION;
    const activeTab = currentTab();
    renderHeader();
    renderStatusBanner();
    renderLandingTab(activeTab, version, () => {
      if (!window.matchMedia("(max-width: 1023px)").matches) renderBuildStatus();
      ensureVisibleCharts();
      onPaint?.();
    });
  }

  function quoteSessionLabel(market) {
    const oldest = market && market.oldest_quote_session;
    const newest = market && market.newest_quote_session;
    if (!oldest && !newest) return '行情会话未知';
    if (!oldest) return String(newest);
    if (!newest) return String(oldest);
    return oldest === newest ? String(newest) : `${oldest} → ${newest}`;
  }

  function workflowOutcomesCopied(wf) {
    const preserved = safe(DATA, "build_status", "previous_payload", "preserved");
    if (!Array.isArray(preserved) || !preserved.includes("workflow_outcomes")) return "";
    const at = new Date(safe(wf, "generated_at") || "");
    return isNaN(at) ? "时刻未知" : at.toLocaleString("zh-CN", {
      month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
      hour12: false, timeZone: "Asia/Hong_Kong",
    }) + " HKT";
  }

  function renderBuildStatus() {
    const el = document.getElementById('build-status');
    if (!el) return;
    const bs = safe(DATA, 'build_status');
    if (!bs) { el.style.display = 'none'; return; }
    const wf = safe(DATA, 'workflow_outcomes') || {};
    const wfCounts = wf.counts || {};
    const degradations = wf.degradations || [];
    const degWinH = Number(wf.window_hours) > 0 ? Number(wf.window_hours) : null;
    const degAsOf = Date.parse(bs && bs.generated_at) || Date.now();
    const degAgeH = row => (degAsOf - Date.parse(row.last_at)) / 3.6e6;
    const recentDegradations = degWinH === null ? [] : degradations
      .filter(row => degAgeH(row) >= 0 && degAgeH(row) <= degWinH);
    const degradationUnknown = recentDegradations.some(row => row.hits_incomplete || !Array.isArray(row.hits));
    const degradationCount = recentDegradations.reduce((sum, row) => sum +
      (Array.isArray(row.hits) ? row.hits : [row.last_at]).filter(at => {
        const age = (degAsOf - Date.parse(at)) / 3.6e6;
        return age >= 0 && age <= degWinH;
      }).length, 0);
    el.style.display = '';
    const ig = bs.integrity || {};
    const stale = bs.stale_files || [];
    const recovered = (wfCounts.recovered || 0) + (wfCounts.degraded || 0);
    const artifactOnly = wfCounts.artifact_only || 0;
    let dot, label;
    if ((wfCounts.failed || 0) > 0) {
      dot = 'bad'; label = `${wfCounts.failed} 个报告任务失败`;
    }
    else if (ig.error_count > 0) { dot = 'bad'; label = `数据检查 ${ig.error_count} ERROR`; }
    else if (stale.length || ig.warn_count > 0 || recovered || artifactOnly || degradationCount) {
      dot = 'warn';
      const bits = [];
      if (stale.length) bits.push(`${stale.length} 文件 stale`);
      if (ig.warn_count > 0) bits.push(`数据检查 ${ig.warn_count} WARN`);
      if (recovered) bits.push(`${recovered} 份报告已恢复或降级`);
      if (artifactOnly) bits.push(`${artifactOnly} 仅产物未确认投递`);
      if (degradationCount) bits.push(`${degWinH}h 内 ${degradationUnknown ? "至少 " : ""}${degradationCount} 次降级记录${degradationUnknown ? "（旧历史不完整）" : ""}`);
      label = bits.join(' · ');
    } else { dot = 'ok'; label = '数据检查通过'; }
    const wfCopied = workflowOutcomesCopied(wf);
    if (wfCopied) {
      if (dot === 'ok') { dot = 'warn'; label = `报告状态沿用上次发布结果（${wfCopied}）`; }
      else label += ` · 报告状态沿用上次发布结果（${wfCopied}）`;
    }
    if (wf.raw_error_but_product_usable) {
      label += ` · ${wf.raw_error_but_product_usable} 次执行报错，但报告可用`;
    }
    // tooltip：逐文件年龄 + 体检 top + 每市场时点
    const lines = [];
    (bs.files || []).forEach(f => {
      if (!f.present) lines.push(`${f.name} 缺失`);
      else if (f.freshness_mode === 'scheduled_fire') {
        const deadline = f.deadline_at
          ? new Date(f.deadline_at).toLocaleString('zh-CN', {
              month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
              hour12: false, timeZone: 'Asia/Hong_Kong',
            })
          : '未知';
        lines.push(`${f.stale ? '逾期' : '·'} ${f.name}  ${f.age_hours}h · 应于 ${deadline} HKT 前刷新`);
      }
      else lines.push(`${f.stale ? '逾期' : '·'} ${f.name}  ${f.age_hours}h / SLA ${f.sla_hours}h`);
    });
    (ig.top || []).forEach(t => lines.push(`${t.level === 'ERROR' ? '[ERROR]' : '[WARN]'} ${t.code}: ${stripEmoji(t.msg)}`));
    degradations.forEach(row => {
      const age = degAgeH(row);
      const when = Number.isFinite(age) ? ` · 最后 ${age < 48 ? `${Math.max(0, Math.round(age))} 小时` : `${Math.round(age / 24)} 天`}前` : '';
      lines.push(`[降级] ${row.kind}${row.group ? ` / ${row.group}` : ''}: 累计 ${row.count} 次${when}${row.hits_incomplete || !Array.isArray(row.hits) ? " · 逐次历史不完整" : ""}`);
    });
    if (bs.markets) {
      Object.entries(bs.markets).forEach(([m, v]) =>
        lines.push(`${m.toUpperCase()}: 行情会话 ${quoteSessionLabel(v)}${v.closed_today ? ' (休市)' : ''}`));
    }
    (wf.recent || []).slice(0, 8).forEach(r => {
      const raw = (r.raw_execution || {}).status || 'unknown';
      const final = (r.final_product || {}).status || 'pending';
      const slot = (r.slot || '').replace('T', ' ').slice(5, 16);
      const readability = r.readability || {};
      const readabilityDetail = readability.status
        ? ` / 可读性=${readability.status}${Number.isFinite(readability.bytes) ? ` ${fixed(readability.bytes / 1000, 1)}KB` : ''}`
        : '';
      lines.push(`流程 ${r.job} ${slot}: 执行=${raw} / 报告=${final}${readabilityDetail}`);
    });
    const gen = bs.generated_at ? bs.generated_at.replace('T', ' ').slice(0, 16) : '';
    el.innerHTML = `<span class="bs-dot" data-tone="${dot}" aria-hidden="true"></span> <span class="bs-label">${label}</span>` +
      `<span class="bs-gen">构建 ${gen}</span>`;
    el.title = lines.join('\n');
  }

  function renderHeader() {
    _updateAgeLabel();
  }

  const MARKET_INDICES = ["SPX", "NDX", "DJI", "HSI", "HSTECH"];

  function renderMarketSnapshot() {
    const idx = safe(DATA, "indices") || {};
    const grid = document.getElementById("market-grid");
    const asof = document.getElementById("market-asof");
    const rsRow = document.getElementById("market-rs");
    if (!grid) return;

    const cells = MARKET_INDICES.filter(k => idx[k]).map(k => {
      const r = idx[k];
      const pct = r.change_pct;
      const cls = (pct == null) ? "neutral" : (pct > 0 ? "pos" : (pct < 0 ? "neg" : "neutral"));
      const stale = r.stale === true;
      const priceTxt = (r.price != null)
        ? r.price.toLocaleString("en-US", { maximumFractionDigits: r.price < 100 ? 2 : 0 })
        : DASH;
      const pctTxt = (pct == null) ? DASH : `${pct > 0 ? "+" : ""}${fixed(pct, 2)}%`;
      const source = r.source || "";
      const sourceLabel = source.split(/[@(]|\s+\d{4}[/-]\d{2}[/-]\d{2}\b/, 1)[0].trim();
      const sess = (typeof r.session === "string" && /^\d{4}-\d{2}-\d{2}$/.test(r.session))
        ? [r.session.slice(5), r.intraday === true ? "盘中" : r.intraday === false ? "收盘" : ""]
            .filter(Boolean).join(" ") : "";
      return `
        <div class="market-cell ${stale ? "stale" : ""}" title="${escapeHtml(source)}">
          <div class="lbl">${escapeHtml(r.is_etf_proxy || k)}</div>
          <div class="val">${priceTxt}</div>
          <div class="pct ${cls}">${pctTxt}</div>
          <div class="src">${stale ? "行情已过期 " : ""}${escapeHtml(sourceLabel)}</div>
          ${sess ? `<div class="sess">${escapeHtml(sess)}</div>` : ""}
        </div>`;
    });
    grid.innerHTML = cells.length ? cells.join("") : `<div class="empty-state">指数行情待同步</div>`;

    const sessions = [...new Set(MARKET_INDICES
      .map(k => idx[k] && idx[k].session)
      .filter(s => typeof s === "string" && /^\d{4}-\d{2}-\d{2}$/.test(s)))].sort();
    if (sessions.length && asof) {
      asof.textContent = sessions.length > 1
        ? `(行情 ${sessions[0].slice(5)} ~ ${sessions[sessions.length - 1].slice(5)})`
        : `(行情 ${sessions[0].slice(5)})`;
    }

    if (rsRow) {
      const delta = safe(DATA, "delta") || {};
      const parts = [["us", "SPX"], ["hk", "HSI"]].map(([leg, key]) => {
        const session = deltaSession(delta, leg);
        const quote = idx[key];
        const benchmark = quote?.change_pct;
        const label = escapeHtml(quote?.is_etf_proxy || key);
        const prefix = `${leg.toUpperCase()} 组合 ${session.text} vs ${label} ${fmtPct(benchmark)}`;
        const title = `${leg.toUpperCase()} 组合 ${session.date} 收盘`;
        if (!Number.isFinite(session.value) || !Number.isFinite(benchmark)) {
          return `<span class="rs-leg" title="${title}">${prefix}</span>`;
        }
        const rs = session.value - benchmark;
        return `<span class="rs-leg" title="${title}">${prefix} → <b class="${rs >= 0 ? "pos" : "neg"}">${rs > 0 ? "+" : ""}${fixed(rs, 2)}pp</b></span>`;
      });
      rsRow.innerHTML = `<span class="rs-k">RS</span>` + parts.join("");
    }
  }

  const DATA_FILE_CN = {
    "portfolio.json": "持仓与账本",
    "benchmark.json": "基准对照",
    "catalysts.json": "催化剂日程",
    "cross_sectional_factor.json": "横截面因子",
    "em_news.json": "港股中文消息",
    "evidence.json": "验证台账",
    "influencer_feed.json": "影响力雷达",
    "lev_regime.json": "杠杆刻度盘",
    "macro.json": "宏观指标",
    "news_evidence_graph.json": "新闻证据图",
    "peer_residual.json": "同行残差",
    "quant_signal_review.json": "因子自检",
    "quant_signals.json": "量化因子",
    "risk.json": "风险指标",
    "sentiment.json": "市场情绪",
    "us_news_digest.json": "美股新闻摘要",
    "t0_setups.json": "T+0 信号",
    "t0_setup_review.json": "T+0 复盘",
    "decision_audit.json": "择时诊断",
    "shadow_portfolio.json": "政策模拟",
    "brief_projection.json": "简报投影",
    "decision_map.json": "决策地图",
    "workflow-outcomes.json": "流程账本",
    "cron-heartbeats.json": "定时心跳",
    "portfolio.json#gold_dca": "黄金定投净值",
    "coverage.json": "测试覆盖率",
    "readme_metrics.json": "README 指标",
    "overview.json": "总览快照",
    "dashboard.json": "面板数据",
  };
  const dataFileCn = name => DATA_FILE_CN[name] || String(name || "").replace(/\.json$/, "");

  function heroMoney(v, ccy) {
    if (v == null || !isFinite(v)) return DASH;
    return (v > 0 ? "+" : "") + fmtMoney(v, ccy);
  }

  function heroSummaryMoney(v, ccy) {
    const amount = finiteNumber(v);
    if (amount == null) return DASH;
    const sym = ccy === "USD" ? "$" : ccy === "HKD" ? "HK$" : "";
    const abs = Math.abs(amount);
    const digits = abs >= 1000 || Number.isInteger(abs) ? 0 : 2;
    const n = abs.toLocaleString("en-US", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
    return (amount > 0 ? "+" : amount < 0 ? MINUS : "") + sym + n;
  }

  function renderCommandDeck() {
    const pnlEl = document.getElementById("hero-pnl");
    const subEl = document.getElementById("hero-sub");
    const railEl = document.getElementById("hero-rail");
    if (!pnlEl || !subEl || !railEl) return;

    const us = safe(DATA, "totals", "us") || {};
    const hk = safe(DATA, "totals", "hk") || {};
    const fx = safe(DATA, "fx", "usdhkd");
    const fxMeta = safe(DATA, "fx") || {};
    const rv = safe(DATA, "realized_vs_unrealized") || {};
    const m = safe(DATA, "decision_metrics") || {};

    const has = v => v != null && isFinite(v);
    const eq = (usd, hkd) => (fx && has(usd) && has(hkd)) ? usd + hkd / fx : null;
    const unrealUsd = eq(us.pnl_usd, hk.pnl_hkd);
    const realUsd = has(safe(rv, "combined_usd", "realized"))
      ? safe(rv, "combined_usd", "realized")
      : eq(us.realized_usd, hk.realized_hkd);
    const totalUsd = (has(realUsd) && has(unrealUsd)) ? realUsd + unrealUsd : unrealUsd;
    const bookUsd = eq(us.value_usd, hk.value_hkd);
    const todayUsd = eq(us.today_change_usd, hk.today_change_hkd);
    const {
      legDelta, usTodayPct, hkTodayPct, legIsToday, usSession, hkSession, sameSession, bothPct, bothToday,
    } = heroSessionState();
    const assetsUsd = eq((us.value_usd || 0) + (us.cash_usd || 0), (hk.value_hkd || 0) + (hk.cash_hkd || 0));
    const todayPct = (sameSession && bothPct && has(assetsUsd) && has(todayUsd) && (assetsUsd - todayUsd) > 0)
      ? todayUsd / (assetsUsd - todayUsd) * 100 : null;

    const prevTotal = Number(pnlEl.dataset.numVal);
    const nextText = heroMoney(totalUsd, "USD");
    const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    pnlEl.className = "hero-deck-pnl " + pnlClass(totalUsd);
    if (!reduced && has(totalUsd) && Number.isFinite(prevTotal) && prevTotal !== totalUsd) {
      // Live refresh tween: 220ms ease-out count-up only when value actually changed.
      const startTs = performance.now();
      const dur = 220;
      const fromVal = prevTotal;
      const tick = now => {
        const p = Math.min(1, (now - startTs) / dur);
        const eased = 1 - Math.pow(1 - p, 3);
        pnlEl.textContent = p >= 1 ? nextText : heroMoney(fromVal + (totalUsd - fromVal) * eased, "USD");
        if (p < 1) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    } else if (!reduced && !pnlEl.dataset.animated && nextText !== DASH) {
      // First paint: staggered sliding-digit reveal — innerText is 100% exact from frame 0.
      pnlEl.innerHTML = Array.from(nextText).map((ch, i) =>
        `<span class="num-glyph" style="--gi:${i}">${escapeHtml(ch)}</span>`).join("");
      pnlEl.dataset.animated = "1";
    } else {
      pnlEl.textContent = nextText;
    }
    if (has(totalUsd)) pnlEl.dataset.numVal = String(totalUsd);
    subEl.innerHTML =
      `<span class="hds-seg hds-pill"><span class="hds-k">已实现</span> <b class="${pnlClass(realUsd)}">${heroMoney(realUsd, "USD")}</b></span>`
      + `<span class="hds-seg hds-pill"><span class="hds-k">浮动</span> <b class="${pnlClass(unrealUsd)}">${heroMoney(unrealUsd, "USD")}</b></span>`;

    const fxEl = document.getElementById("fx-rate-usd");
    if (fxEl) {
      if (fx) {
        const at = fxMeta.fetched_at ? new Date(fxMeta.fetched_at) : null;
        const stamp = at && !isNaN(at) ? at.toLocaleString("zh-CN", {
          year: "numeric", month: "2-digit", day: "2-digit",
          hour: "2-digit", minute: "2-digit", hour12: false,
          timeZone: "Asia/Hong_Kong",
        }) + " HKT" : "";
        const segs = [`USDHKD ${fmtNum(fx, 4)}`];
        if (fxMeta.source) segs.push(String(fxMeta.source));
        if (stamp) segs.push(stamp);
        if (fxMeta.stale) segs.push(`缓存 ${Math.round(fxMeta.age_hours)}h 未刷新`);
        fxEl.innerHTML = segs
          .map((t, i) => `<span>${escapeHtml(t)}${i < segs.length - 1 ? " · " : ""}</span>`
            + (i < segs.length - 1 ? "<wbr>" : ""))
          .join("");
      } else {
        fxEl.textContent = "FX unavailable";
      }
      fxEl.title = fxMeta.warning || "";
    }

    const activeExec = safe(m, "execution_by_kind", "active") || {};
    const cell = (k, unit, v, subLine, s, market = "", tone = "accent", title = "") =>
      `<div class="hero-rail-cell" data-market="${market}" data-tone="${tone}"${title ? ` title="${escapeHtml(title)}"` : ""}>`
      + `<div class="hero-rail-head"><span class="hero-rail-k">${k}</span>`
      + (unit ? `<span class="hero-rail-u">${unit}</span>` : "") + `</div>`
      + `<div class="hero-rail-v">${v}</div>`
      + subLine
      + (s ? `<div class="hero-rail-s">${s}</div>` : "") + `</div>`;
    const deltaLine = (amount, pct, cls) =>
      `<div class="hero-rail-d ${cls || ""}"><span>${amount}</span><span>${pct}</span></div>`;
    const metaLine = (text) => `<div class="hero-rail-meta">${text}</div>`;

    const railMeter = (pct, caption) => {
      const w = (pct == null || !isFinite(pct)) ? null : Math.max(0, Math.min(100, pct));
      return `<div class="rc-meter" aria-hidden="true">`
        + (w == null ? "" : `<i style="width:${w.toFixed(1)}%"></i>`)
        + `</div><div class="rc-cap">${caption}</div>`;
    };

    const ptsAll = heroProfitSeries();
    const dailyAll = heroDailyPnlSeries(ptsAll);
    const dailyBars = (n) => {
      if (dailyAll.length < 2) return `<div class="rc-bars" aria-hidden="true"></div>`;
      const d = dailyAll.slice(-n);
      const label = x => escapeHtml(`${heroSparkDay(x.date)} · ${heroMoney(x.v, "USD")}`);
      const maxAbs = Math.max(...d.map(x => Math.abs(x.v)), 1);
      const w = 100 / d.length;
      const bars = d.map((x, i) => {
        const h = Math.max(4, Math.abs(x.v) / maxAbs * 46);
        const cls = x.v > 0 ? "up" : x.v < 0 ? "down" : "flat";
        return `<i class="${cls}" data-reading="${label(x)}" style="--i:${i};left:${((i + 0.5) * w).toFixed(2)}%;`
          + `width:${Math.max(1.2, w * 0.58).toFixed(2)}%;--bar-height:${h.toFixed(1)}%"></i>`;
      }).join("");
      const up = d.filter(x => x.v > 0).length;
      const down = d.filter(x => x.v < 0).length;
      const flat = d.length - up - down;
      const summary = flat > 0 ? `${up} 涨 ${down} 跌 ${flat} 平` : `${up} 涨 ${down} 跌`;
      return `<div class="rc-bars" role="slider" tabindex="0" aria-label="每日盈亏 · USD"`
        + ` aria-valuemin="0" aria-valuemax="${d.length - 1}" aria-valuenow="${d.length - 1}"`
        + ` aria-valuetext="${label(d.at(-1))}">`
        + `${bars}</div><div class="rc-cap">近 ${d.length} 日 · ${summary}</div>`;
    };
    const shareUs = (has(us.value_usd) && has(bookUsd) && bookUsd > 0)
      ? us.value_usd / bookUsd * 100 : null;
    const shareHk = (has(hk.value_hkd) && has(bookUsd) && fx && bookUsd > 0)
      ? (hk.value_hkd / fx) / bookUsd * 100 : null;
    let peakCell = null;
    let peakDd = null;
    if (ptsAll.length >= 3) {
      let hi = -Infinity, hiAt = "", lo = Infinity;
      ptsAll.forEach(p => {
        if (p.v > hi) { hi = p.v; hiAt = p.date; }
        if (p.v < lo) lo = p.v;
      });
      const nowV = ptsAll[ptsAll.length - 1].v;
      const dd = nowV - hi;
      peakDd = dd;
      const span = hi - lo;
      const recov = span > 0 ? Math.max(0, Math.min(100, (nowV - lo) / span * 100)) : null;
      const recovTxt = recov == null ? "" : ` · 修复 ${fixed(recov, 0)}%`;
      const peakDate = String(hiAt || "").slice(5);
      peakCell = cell("距峰值", "USD",
        `<span class="${pnlClass(dd)}">${heroMoney(dd, "USD")}</span>`,
        metaLine(`峰值 ${heroMoney(hi, "USD")}`),
        railMeter(recov, `${peakDate}${recovTxt}`), "", pnlClass(dd), `峰值日 ${peakDate}${recovTxt}`);
    }
    const shareTxt = share => share == null ? DASH : fixed(share) + "%";
    const execCount = activeExec.known == null ? DASH : activeExec.known;
    const execCap = `n=${execCount}`
      + (activeExec.stranded ? ` · 未核 ${activeExec.stranded}` : "")
      + (activeExec.pending ? ` · 待核 ${activeExec.pending}` : "");
    const execTitle = "仅计主动建议 · 主动 call · n=" + execCount
      + (activeExec.stranded ? ` · ${activeExec.stranded} 未能核验` : "")
      + (activeExec.pending ? ` · ${activeExec.pending} 待核验` : "");
    const railCells = [
      cell("美股", "USD", fmtMoney(us.value_usd, "USD"),
        deltaLine(heroMoney(us.pnl_usd, "USD"), fmtPct(us.pnl_pct, 1), pnlClass(us.pnl_usd)),
        railMeter(shareUs, `占 ${shareTxt(shareUs)}`), "us", pnlClass(us.pnl_usd), `占账面 ${shareTxt(shareUs)}`),
      cell("港股", "HKD", fmtMoney(hk.value_hkd, "HKD"),
        deltaLine(heroMoney(hk.pnl_hkd, "HKD"), fmtPct(hk.pnl_pct, 1), pnlClass(hk.pnl_hkd)),
        railMeter(shareHk, `占 ${shareTxt(shareHk)}`), "hk", pnlClass(hk.pnl_hkd), `占账面 ${shareTxt(shareHk)}`),
      peakCell,
      cell("遵守率 30 日", "主动", activeExec.rate == null ? DASH : fixed(activeExec.rate * 100, 1) + "%",
        "", railMeter(activeExec.rate == null ? null : activeExec.rate * 100, execCap), "", "accent", execTitle),
    ].filter(Boolean);
    const peek = peakCell
      ? { label: "距峰值", unit: "USD", value: heroMoney(peakDd, "USD"), tone: pnlClass(peakDd) }
      : { label: "美股", unit: "USD", value: fmtMoney(us.value_usd, "USD"), tone: pnlClass(us.pnl_usd) };
    const prevFold = railEl.querySelector("details.hero-rail-island");
    const railWasOpen = prevFold
      ? (prevFold._railAnim ? prevFold.dataset.railOpen === "1" : prevFold.open) : false;
    const railHadFocus = !!prevFold && document.activeElement === prevFold.querySelector("summary");
    railEl.innerHTML =
      `<details class="hero-rail-island"${railWasOpen ? " open" : ""}>`
      + `<summary><span class="hero-rail-k">分项指标</span>`
      + `<span class="hr-peek"><span class="hero-rail-k">${peek.label}</span>`
      + `<span class="hero-rail-v ${peek.tone}">${peek.value}</span>`
      + `<span class="hero-rail-u">${peek.unit}</span></span>`
      + `<span class="hr-open">展开</span><span class="hr-close">收起</span></summary>`
      + `<div class="hero-rail-grid">${railCells.join("")}</div></details>`;
    const fold = railEl.querySelector("details.hero-rail-island");
    if (fold) {
      fold.open = railWasOpen;
      hydrateHeroRailIsland(fold);
      if (railHadFocus) fold.querySelector("summary")?.focus({ preventScroll: true });
    }

    const todayEl = document.getElementById("hero-today");
    if (todayEl) {
      const legName = (name, d) => ((d.today_pct == null || !legIsToday(d)) && d.session_date)
        ? `${name} <span class="ht-leg-date">${escapeHtml(String(d.session_date).slice(5))}</span>` : name;
      const leg = (k, v, pct, cls) =>
        `<span class="ht-leg"><span class="ht-leg-k">${k}</span>`
        + `<b class="${cls}">${v}</b>`
        + (pct == null ? "" : ` <span class="ht-leg-pct ${pnlClass(pct)}">${fmtPct(pct)}</span>`)
        + `</span>`;
      const latestDaily = dailyAll.length ? dailyAll[dailyAll.length - 1] : null;
      const latestSession = usSession && hkSession
        ? (usSession > hkSession ? usSession : hkSession) : (usSession || hkSession);
      const crossSessionValue = (!sameSession && latestDaily && has(latestDaily.v)
        && (!latestSession || latestDaily.date === latestSession))
        ? latestDaily.v : null;
      const headlineUsd = sameSession ? todayUsd : crossSessionValue;
      const headlinePct = sameSession ? todayPct : null;
      const latestDay = !sameSession && crossSessionValue != null ? heroSparkDay(latestDaily.date) : "";
      const headlineKicker = bothToday
        ? "今日 · USD"
        : (latestDay ? `最近交易日 ${latestDay} · USD` : "最近交易日 · USD");
      const headlineTitle = (!sameSession && usSession && hkSession)
        ? (crossSessionValue != null
          ? `仅计 ${latestDay || "最近"} 场次（美股 ${String(usSession).slice(5)} 与港股 ${String(hkSession).slice(5)} 分属不同交易日，不跨日合计）`
          : `美股 ${String(usSession).slice(5)} 与港股 ${String(hkSession).slice(5)} 分属不同交易日，不跨日合计`)
        : "";
      const headlineTitleAttr = headlineTitle ? ` title="${escapeHtml(headlineTitle)}"` : "";
      const keepBarFocus = document.activeElement?.matches(".rc-bars") && todayEl.contains(document.activeElement);
      todayEl.innerHTML =
        `<div class="ht-nums">`
        + `<div class="overview-card-kicker">${headlineKicker}</div>`
        + `<div class="ht-total ${pnlClass(headlineUsd)}"${headlineTitleAttr}>${heroSummaryMoney(headlineUsd, "USD")}`
        + (headlinePct == null ? "" : ` <span class="ht-total-pct">${fmtPct(headlinePct)}</span>`)
        + `</div>`
        + `<div class="ht-legs">`
        + leg(legName("美股", legDelta.us), heroSummaryMoney(us.today_change_usd, "USD"), usTodayPct,
          pnlClass(us.today_change_usd))
        + `<span class="hds-sep" aria-hidden="true">·</span>`
        + leg(legName("港股", legDelta.hk), heroSummaryMoney(hk.today_change_hkd, "HKD"), hkTodayPct,
          pnlClass(hk.today_change_hkd))
        + `</div></div>`
        + `<div class="ht-chart">${dailyBars(20)}</div>`;
      const bars = todayEl.querySelector('.rc-bars[role="slider"]');
      if (bars) {
        bindDailyBars(bars);
        if (keepBarFocus) bars.focus({ preventScroll: true });
      }
    }

    renderHeroSpark(totalUsd, ptsAll);
  }

  function hydrateHeroRailIsland(fold) {
    if (!fold || fold.dataset.bound) return;
    fold.dataset.bound = "1";
    const summary = fold.querySelector("summary");
    if (!summary) return;
    const sync = () => { fold.dataset.railOpen = fold.open ? "1" : "0"; };
    sync();
    fold.addEventListener("toggle", () => { if (!fold._railAnim) sync(); });
    summary.addEventListener("click", e => {
      if (e.target.closest("a,button")) return;
      if (!fold.animate) return;
      if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      const cs = getComputedStyle(fold);
      const duration = parseFloat(cs.getPropertyValue("--duration-fold"));
      const easing = cs.getPropertyValue("--ease-spring").trim().replace(/\s+/g, " ");
      if (!duration || !easing) return;
      e.preventDefault();
      const wantOpen = fold.dataset.railOpen !== "1";
      // Reverse from the visible height before cancellation restores the layout.
      const startH = fold.getBoundingClientRect().height;
      if (fold._railAnim) { fold._railAnim.cancel(); fold._railAnim = null; }
      if (wantOpen) fold.open = true;
      const summaryH = summary.getBoundingClientRect().height;
      const endH = wantOpen ? fold.getBoundingClientRect().height : summaryH;
      fold.dataset.railOpen = wantOpen ? "1" : "0";
      fold.style.overflow = "hidden";
      let anim;
      try {
        anim = fold.animate(
          [{ height: startH + "px" }, { height: endH + "px" }],
          { duration, easing }
        );
      } catch (_) {
        fold.style.overflow = "";
        fold.open = wantOpen;
        return;
      }
      fold._railAnim = anim;
      anim.addEventListener("finish", () => {
        if (fold._railAnim !== anim) return;
        fold._railAnim = null;
        fold.style.overflow = "";
        if (!wantOpen) fold.open = false;
      });
      anim.addEventListener("cancel", () => {
        if (fold._railAnim === anim) fold._railAnim = null;
      });
    });
  }

  function heroSessionState() {
    const legDelta = { us: safe(DATA, "delta", "us") || {}, hk: safe(DATA, "delta", "hk") || {} };
    const has = v => v != null && isFinite(v);
    const usTodayPct = has(legDelta.us.today_pct) ? legDelta.us.today_pct : null;
    const hkTodayPct = has(legDelta.hk.today_pct) ? legDelta.hk.today_pct : null;
    const generatedAt = new Date(safe(DATA, "generated_at") || "");
    const generatedHktDay = !isNaN(generatedAt) ? dhHktDay(generatedAt) : "";
    const legIsToday = d => !generatedHktDay || d.session_date === generatedHktDay;
    const usSession = legDelta.us.session_date || "";
    const hkSession = legDelta.hk.session_date || "";
    const sameSession = !usSession || !hkSession || usSession === hkSession;
    const bothPct = usTodayPct != null && hkTodayPct != null;
    const bothToday = bothPct && sameSession && legIsToday(legDelta.us) && legIsToday(legDelta.hk);
    return {
      legDelta, usTodayPct, hkTodayPct, generatedHktDay, legIsToday,
      usSession, hkSession, sameSession, bothPct, bothToday,
    };
  }

  function renderPortfolioReview() {
    const legs = document.getElementById("portfolio-legs");
    if (!legs) return;
    const us = safe(DATA, "totals", "us") || {};
    const hk = safe(DATA, "totals", "hk") || {};
    const fx = safe(DATA, "fx", "usdhkd");
    const rv = safe(DATA, "realized_vs_unrealized") || {};
    const has = v => v != null && isFinite(v);
    const eq = (usd, hkd) => (fx && has(usd) && has(hkd)) ? usd + hkd / fx : null;
    const unrealUsd = eq(us.pnl_usd, hk.pnl_hkd);
    const realUsd = has(safe(rv, "combined_usd", "realized"))
      ? safe(rv, "combined_usd", "realized")
      : eq(us.realized_usd, hk.realized_hkd);
    const bookUsd = eq(us.value_usd, hk.value_hkd);
    const {
      legDelta, legIsToday, usSession, hkSession, sameSession, bothToday,
    } = heroSessionState();
    const sessionColLabel = bothToday ? "当日盈亏" : "最近交易日";
    const sessionUsd = sameSession ? eq(us.today_change_usd, hk.today_change_hkd) : null;
    const combinedMeta = !sameSession && usSession && hkSession
      ? { title: `美股 ${String(usSession).slice(5)} 与港股 ${String(hkSession).slice(5)} 分属不同交易日，不跨日合计` }
      : (!bothToday && sameSession && usSession ? { date: String(usSession).slice(5) } : null);
    const legMeta = d => ((!sameSession || d.today_pct == null || !legIsToday(d)) && d.session_date)
      ? { date: String(d.session_date).slice(5) } : null;
    if (legs) {
      const ledgerRow = (title, currency, amounts, sessionMeta = null) => {
        const signedIdx = new Set([2, 3, 4]);
        const labels = ["持仓市值", "总成本", "浮动盈亏", "已实现", sessionColLabel, "现金"];
        return `<tr><th scope="row">${title}</th>` +
          amounts.map((amount, i) => {
            const cls = signedIdx.has(i) ? ` class="num ${pnlClass(amount)}"` : ` class="num"`;
            const titleAttr = (i === 4 && sessionMeta && sessionMeta.title)
              ? ` title="${escapeHtml(sessionMeta.title)}"` : "";
            const dateBadge = (i === 4 && sessionMeta && sessionMeta.date)
              ? ` <span class="ht-leg-date">${escapeHtml(sessionMeta.date)}</span>` : "";
            return `<td${cls}${titleAttr}><span class="ledger-heading">${labels[i]}</span>${fmtMoney(amount, currency)}${dateBadge}</td>`;
          }).join("") + `</tr>`;
      };
      legs.innerHTML = `<div class="table-wrap"><table class="ledger-mini-table">` +
        `<thead><tr><th>账户</th><th class="num">持仓市值</th><th class="num">总成本</th><th class="num">浮动盈亏</th><th class="num">已实现</th><th class="num">${sessionColLabel}</th><th class="num">现金</th></tr></thead>` +
        `<tbody>` +
        ledgerRow("合计 · USD", "USD", [bookUsd, eq(us.cost_usd, hk.cost_hkd),
          unrealUsd, realUsd, sessionUsd, eq(us.cash_usd, hk.cash_hkd)], combinedMeta) +
        ledgerRow("美股 · USD", "USD", [us.value_usd, us.cost_usd, us.pnl_usd, us.realized_usd,
          us.today_change_usd, us.cash_usd], legMeta(legDelta.us)) +
        ledgerRow("港股 · HKD", "HKD", [hk.value_hkd, hk.cost_hkd, hk.pnl_hkd, hk.realized_hkd,
          hk.today_change_hkd, hk.cash_hkd], legMeta(legDelta.hk)) +
        `</tbody></table></div>`;
      const group = (name, rows) => rows.length
        ? `<div class="bd-col"><div class="bd-k">${name}</div>${rows.join("")}</div>` : "";
      const entry = (k, v, cls = "") => `<div class="bd-kv"><span class="k">${escapeHtml(k)}</span>` +
        `<span class="v${cls ? " " + cls : ""}">${escapeHtml(v)}</span></div>`;
      const ranked = (DATA.watch_holdings || flatHoldings()).filter(h => Number.isFinite(h.pnl_percent))
        .sort((a, b) => a.pnl_percent - b.pnl_percent);
      const maxAbsPnl = Math.max(10, ...ranked.map(h => Math.abs(h.pnl_percent)));
      const pnlBarRow = h => {
        const w = Math.abs(h.pnl_percent) / maxAbsPnl * 50;
        const cls = pnlClass(h.pnl_percent);
        return `<div class="pr-bar-row"><span class="pr-tk">${escapeHtml(h.ticker)}</span>` +
          `<span class="pr-track" aria-hidden="true"><i class="${cls}" style="width:${w}%"></i></span>` +
          `<span class="pr-pct ${cls}">${escapeHtml(fmtPct(h.pnl_percent))}</span></div>`;
      };
      const dd = DATA.equity_review || DATA.drawdown?.combined;
      const activity = DATA.recent_activity || DATA;
      const events = ["recent_decisions", "decision_traces"].flatMap((key, i) =>
        (activity[key] || []).slice(0, 4).map(r => ({ ...r, kind: i ? "成交" : "决策" })))
        .sort((a, b) => String(b.date).localeCompare(String(a.date)));
      const review = document.getElementById("portfolio-history");
      const equity = (DATA.overview_equity || DATA.snapshots || [])
        .filter(s => fx > 0 && Number.isFinite(s.us_equity) && Number.isFinite(s.hk_equity))
        .map(s => s.us_equity * fx + s.hk_equity);
      const curve = equity.length > 1 ? sparklineSVG(equity, 240, 64) : "";
      review.innerHTML = group("持仓浮盈亏率", ranked.map(pnlBarRow)) +
        group("组合净值与回撤 · HKD", dd ? [curve,
          `<div class="pr-dd-grid">` +
          entry("当前", fmtPct(dd.current_dd_pct), pnlClass(dd.current_dd_pct)) +
          entry("历史最深", fmtPct(dd.max_dd_pct), pnlClass(dd.max_dd_pct)) +
          entry("峰值日", dd.max_dd_peak_date || DASH) +
          entry("谷底日", dd.max_dd_trough_date || DASH) +
          `</div>`,
        ] : [curve].filter(Boolean)) + group("近期决策与成交", events.map(r =>
          entry(`${String(r.date || DASH).slice(5)} · ${r.kind}`, `${r.ticker || DASH} · ${r.action || DASH}`)));
    }
  }

  function collapseSameSession(series) {
    return series.filter((s, i) => {
      const next = series[i + 1];
      if (!next) return true;
      if (s.us_asof && s.hk_asof && next.us_asof && next.hk_asof) {
        return !(s.us_asof === next.us_asof && s.hk_asof === next.hk_asof);
      }
      return true;
    });
  }

  function heroProfitSeries() {
    const fx = safe(DATA, "fx", "usdhkd");
    if (!fx) return [];
    const snaps = (safe(DATA, "overview_equity") || safe(DATA, "snapshots") || [])
      .filter(s => s.us_total_value != null || s.hk_total_value != null);
    const byDate = new Map();
    snaps.forEach(s => byDate.set(s.date, s));
    const series = collapseSameSession(
      Array.from(byDate.values()).sort((a, b) => a.date.localeCompare(b.date)));
    return series
      .map(s => (s.us_profit == null || s.hk_profit == null)
        ? null
        : { date: s.date, v: s.us_profit + s.hk_profit / fx })
      .filter(p => p && isFinite(p.v));
  }

  function heroDailyPnlSeries(fallbackProfitPts) {
    const rawFx = safe(DATA, "fx", "usdhkd");
    const fx = rawFx != null && Number.isFinite(Number(rawFx)) && Number(rawFx) > 0
      ? Number(rawFx) : null;
    if (fx != null) {
      const primary = safe(DATA, "overview_equity") || [];
      const full = safe(DATA, "snapshots") || [];
      const hasSessionFlow = rows => Array.isArray(rows)
        && rows.some(r => r && (r.us_today_change != null || r.hk_today_change != null));
      const source = hasSessionFlow(primary) ? primary : hasSessionFlow(full) ? full : null;
      if (source) {
        return sessionDailyPnl(source, "combined", fx)
          .filter(d => d.pnl != null && Number.isFinite(d.pnl))
          .map(d => ({ date: d.date, v: Math.round(d.pnl * 100) / 100 }));
      }
    }
    // Rollout fallback only for pre-migration overview.json generations that
    // predate per-leg `*_today_change` in `overview_equity`.
    const pts = fallbackProfitPts || heroProfitSeries();
    if (pts.length < 3) return [];
    const d = [];
    for (let i = 1; i < pts.length; i++) {
      d.push({ date: pts[i].date, v: pts[i].v - pts[i - 1].v });
    }
    return d;
  }

  function heroSparkDay(iso) {
    return typeof iso === "string" && iso.length >= 10 ? iso.slice(5) : String(iso || "");
  }

  function renderHeroSpark(currentProfit, precomputedPts) {
    const host = document.getElementById("hero-spark");
    if (!host) return;
    const pts = precomputedPts ? precomputedPts.map(p => ({ ...p })) : heroProfitSeries();
    host.classList.remove("is-scrubbing");
    if (pts.length < 3) { heroScrub = null; host.replaceChildren(); return; }

    const generated = new Date(DATA.generated_at || DATA.last_updated || "");
    if (currentProfit != null && isFinite(currentProfit) && !isNaN(generated)) {
      const date = dhHktDay(generated);
      const latest = pts[pts.length - 1];
      if (date >= latest.date) latest.v = currentProfit;
    }
    const vals = pts.map(p => p.v);
    const W = 1000, H = 200, PAD = 6;            // viewBox 坐标，实际尺寸由 CSS 给
    const lo = Math.min(...vals, 0), hi = Math.max(...vals, 0);
    const span = (hi - lo) || 1;
    const x = i => PAD + i * (W - PAD * 2) / (vals.length - 1);
    const y = v => PAD + (hi - v) * (H - PAD * 2) / span;
    const line = vals.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join(" ");
    const zeroY = y(0);
    const area = `${line} L${x(vals.length - 1).toFixed(1)} ${zeroY.toFixed(1)} L${x(0).toFixed(1)} ${zeroY.toFixed(1)} Z`;
    const last = vals[vals.length - 1];
    const tone = last > 0 ? "pos" : last < 0 ? "neg" : "flat";

    let li = 0;
    for (let i = 1; i < vals.length; i++) if (vals[i] < vals[li]) li = i;
    const lowest = vals[li];
    const recovered = li < vals.length - 2 ? last - lowest : null;

    const label = `总盈亏 ${vals.length} 日走势：最低 ${heroMoney(lowest, "USD")}`
      + `（${pts[li].date}）`
      + (recovered != null ? `，回升 ${heroMoney(recovered, "USD")}` : "")
      + `，最高 ${heroMoney(Math.max(...vals), "USD")}，当前 ${heroMoney(last, "USD")}`;

    const foot =
      `<span class="hs-foot-range">${escapeHtml(heroSparkDay(pts[0].date))} → `
      + `${escapeHtml(heroSparkDay(pts[pts.length - 1].date))} · ${vals.length} 日</span>`
      + `<span class="hs-foot-low">最低 ${escapeHtml(heroMoney(lowest, "USD"))}`
      + `（${escapeHtml(heroSparkDay(pts[li].date))}）`
      + (recovered != null
        ? ` · 回升 ${escapeHtml(heroMoney(recovered, "USD"))}`
        : "")
      + `</span>`;

    const gridYs = [y(hi), y(lo)].filter(gy => Math.abs(gy - zeroY) > 22);
    const gridLines = gridYs.map(gy =>
      `<line class="hs-grid" x1="0" y1="${gy.toFixed(1)}" x2="${W}" y2="${gy.toFixed(1)}"/>`
    ).join("");
    const endX = (x(vals.length - 1) / W * 100).toFixed(2) + "%";
    const endY = (y(last) / H * 100).toFixed(2) + "%";

    const lowX = x(li), lowY = y(lowest);
    const lowGuide = `<line class="hs-low-guide" x1="${lowX.toFixed(1)}" y1="${lowY.toFixed(1)}" x2="${lowX.toFixed(1)}" y2="${H}" stroke-dasharray="2 3"/>`
      + `<circle class="hs-low-dot" cx="${lowX.toFixed(1)}" cy="${lowY.toFixed(1)}" r="3.2"/>`;
    host.innerHTML =
      `<div class="hs-plot">`
      + `<svg class="hero-spark-svg ${tone}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"`
      + ` role="img" aria-label="${escapeHtml(label)}">`
      + `<defs><linearGradient id="hs-area-grad" x1="0" y1="${hi === 0 ? 1 : 0}" x2="0" y2="${hi === 0 ? 0 : 1}">`
      + `<stop offset="0%" stop-color="var(--accent)" stop-opacity="0.26"/>`
      + `<stop offset="100%" stop-color="var(--accent)" stop-opacity="0.00"/>`
      + `</linearGradient></defs>`
      + gridLines
      + `<path class="hs-area-sheen" d="${area}"/>`
      + `<path class="hs-area" d="${area}"/>`
      + `<line class="hs-zero" x1="0" y1="${zeroY.toFixed(1)}" x2="${W}" y2="${zeroY.toFixed(1)}"/>`
      + lowGuide
      + `<path class="hs-line" d="${line}"/>`
      + `</svg>`
      + [...new Set([0, hi, lo])].filter(v => !v || Math.abs(y(v) - zeroY) > 30)
        .map(v => `<span class="hs-axis u-top-data" style="--data-top:${y(v) / H * 100}%">${heroMoney(v, "USD")}</span>`).join("")
      + `<span class="hs-axis end u-top-data" style="--data-top:clamp(12px, calc(${endY} ${y(last) < H / 2 ?"+" : "-"} 20px), 100% - 12px)">${heroMoney(last, "USD")}</span>`
      + `<div class="hs-scrub" role="slider" tabindex="0" aria-label="总盈亏逐日读数"`
      + ` aria-valuemin="0" aria-valuemax="${vals.length - 1}"`
      + ` aria-valuenow="${vals.length - 1}"`
      + ` aria-valuetext="${escapeHtml(heroSparkDay(pts[pts.length - 1].date))} `
      + `${escapeHtml(heroMoney(last, "USD"))}">`
      + `<i class="hs-end" style="--ex:${endX};--ey:${endY}" aria-hidden="true"></i>`
      + `<i class="hs-cursor"></i><i class="hs-dot"></i></div>`
      + `<output class="hs-read" aria-hidden="true">`
      + sparkLensSVG
      + `<span></span><b></b></output></div>`
      + `<div class="hs-foot">${foot}</div>`;
    heroScrub = {
      pts,
      fx: pts.map((_, i) => x(i) / W),
      fy: vals.map(v => y(v) / H),
      at: -1,
    };
    bindChartScrub(host, ".hs-scrub", () => heroScrub, heroScrubShow, heroScrubHide);
  }

  let heroScrub = null;
  function heroScrubShow(host, i, width) {
    const s = heroScrub;
    const layer = host.querySelector(".hs-scrub");
    const read = host.querySelector(".hs-read");
    if (!s || !layer || !read) return;
    i = Math.max(0, Math.min(s.pts.length - 1, i));
    if (i === s.at && host.classList.contains("is-scrubbing")) return;
    const w = width ?? layer.getBoundingClientRect().width;
    s.at = i;
    const p = s.pts[i];
    const day = heroSparkDay(p.date), money = heroMoney(p.v, "USD");
    layer.style.setProperty("--sx", (s.fx[i] * 100).toFixed(2) + "%");
    layer.style.setProperty("--sy", (s.fy[i] * 100).toFixed(2) + "%");
    layer.setAttribute("aria-valuenow", String(i));
    layer.setAttribute("aria-valuetext", `${day} ${money}`);
    drawSparkLens(read.querySelector("svg"), s.pts, i, point => point.v);
    read.querySelector("span").textContent = day + " ";
    const amount = read.querySelector("b");
    amount.className = pnlClass(p.v);
    amount.textContent = money;
    host.classList.add("is-scrubbing");
    read.classList.toggle("is-below", s.fy[i] < .5);
    read.style.transform = `translateX(clamp(0px, ${s.fx[i] * w}px - 50%, ${w}px - 100%))`;
  }
  function heroScrubHide(host) {
    host.classList.remove("is-scrubbing");
    if (!heroScrub) return;
    heroScrub.at = -1;
    const layer = host.querySelector(".hs-scrub");
    const s = heroScrub, n = s.pts.length - 1;
    if (!layer) return;
    layer.setAttribute("aria-valuenow", String(n));
    layer.setAttribute("aria-valuetext",
      `${heroSparkDay(s.pts[n].date)} ${heroMoney(s.pts[n].v, "USD")}`);
  }
  function bindDailyBars(bars) {
    const points = [...bars.children];
    const cap = bars.nextElementSibling;
    const summary = cap.textContent;
    const last = points.length - 1;
    const state = { at: -1, fx: points.map((_, i) => (i + .5) / points.length) };
    const select = i => {
      points[state.at]?.classList.remove("picked");
      state.at = i;
      const text = points[i < 0 ? last : i].dataset.reading;
      bars.setAttribute("aria-valuenow", String(i < 0 ? last : i));
      bars.setAttribute("aria-valuetext", text);
      bars.classList.toggle("is-scrubbing", i >= 0);
      points[i]?.classList.add("picked");
      cap.textContent = i < 0 ? summary : text;
    };
    bars.addEventListener("focus", () => { if (state.at < 0) select(last); });
    bindChartScrub(bars, ".rc-bars", () => state, (_, index) => {
      const i = Math.max(0, Math.min(index, last));
      if (state.at !== i) select(i);
    }, () => select(-1));
  }

  function bindChartScrub(host, selector, state, show, hide) {
    if (host.dataset.scrubBound) return;
    host.dataset.scrubBound = "1";
    const layerOf = e => e.target.closest && e.target.closest(selector);
    let measuredLayer, rect;
    const showAt = (layer, clientX) => {
      if (measuredLayer !== layer) {
        measuredLayer = layer;
        rect = layer.getBoundingClientRect();
        requestAnimationFrame(() => { measuredLayer = rect = null; });
      }
      const r = rect, s = state();
      const f = r.width ? (clientX - r.left) / r.width : 0;
      const first = s.fx[0], step = (s.fx[s.fx.length - 1] - first) / (s.fx.length - 1);
      show(host, Math.round((f - first) / step), r.width);
    };
    host.addEventListener("pointerdown", e => {
      const layer = layerOf(e);
      if (!layer || !state()) return;
      if (e.pointerType !== "mouse") { try { layer.setPointerCapture(e.pointerId); } catch (_) {} }
      showAt(layer, e.clientX);
    });
    host.addEventListener("pointermove", e => {
      const layer = layerOf(e);
      if (!layer || !state()) return;
      if (e.pointerType !== "mouse" && !host.classList.contains("is-scrubbing")) return;
      showAt(layer, e.clientX);
    });
    const end = e => {
      if (e.type === "pointerleave" && e.pointerType !== "mouse") return;
      hide(host);
    };
    host.addEventListener("pointerup", e => { if (e.pointerType !== "mouse") end(e); });
    host.addEventListener("pointercancel", end);
    host.addEventListener("pointerleave", end, !host.matches(selector));
    host.addEventListener("focusout", () => hide(host));
    host.addEventListener("keydown", e => {
      if (!layerOf(e) || !state()) return;
      const s = state(), n = s.fx.length - 1;
      const at = s.at < 0 ? n : s.at;
      const to = { ArrowLeft: at - 1, ArrowRight: at + 1, ArrowDown: at - 1, ArrowUp: at + 1,
        PageDown: at - 5, PageUp: at + 5, Home: 0, End: n }[e.key];
      if (e.key === "Escape") { hide(host); return; }
      if (to == null) return;
      e.preventDefault();
      show(host, to);
    });
  }

  const DH_SLOT = {
    ok:          ["ok",      "正常"],
    recovered:   ["warn",    "兜底补上"],
    degraded:    ["warn",    "降级送达"],
    failed:      ["bad",     "未送达"],
    missed:      ["bad",     "没跑"],
    running:     ["live",    "进行中"],
    upcoming:    ["pending", "待跑"],
    closed:      ["idle",    "休市跳过"],
    quiet:       ["ok",      "无变化·静默"],
    unconfirmed: ["warn",    "仅存档·投递未确认"],
    unmonitored: ["idle",    "账本看不到"],
    unknown:     ["stale",   "状态未知"],
  };
  const DH_RANK = { bad: 0, warn: 1, stale: 2, idle: 3, live: 4, pending: 4, ok: 4 };
  const DH_UNMONITORED = "这个 job 没有 harness，账本本来就看不到它的记录，不代表没跑";
  const DH_RAW_URL = "https://raw.githubusercontent.com/KCNyu/clawock/data-plane/assets/data/dashboard.json";

  function dhSlotState(s) {
    return DH_SLOT[s && s.state] ? s.state : "unknown";
  }

  function dhSlotDisposition(s) {
    if (s.note && s.note.disposition && s.note.disposition !== "normal") return s.note.disposition;
    const st = dhSlotState(s);
    if (st === "failed" || st === "missed") return "needs_action";
    if (st === "degraded" || st === "recovered" || st === "unconfirmed") return "watch";
    return null;
  }

  function dhHktDay(now) {
    const parts = new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Hong_Kong",
      year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(now);
    return ["year", "month", "day"].map(type => parts.find(p => p.type === type).value).join("-");
  }

  function dhHktClock(now) {
    const parts = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Hong_Kong",
      hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(now);
    return ["hour", "minute"].map(type => parts.find(p => p.type === type).value).join(":");
  }

  function dhAgo(date, now) {
    const minutes = Math.max(0, Math.floor((now - date) / 60000));
    if (minutes < 60) return `${minutes} 分钟前`;
    if (minutes < 1440) return `${Math.floor(minutes / 60)} 小时前`;
    return `${Math.floor(minutes / 1440)} 天前`;
  }

  function dhState(tone, label) {
    return `<span class="dh-state" data-tone="${tone}">${escapeHtml(label)}</span>`;
  }

  function dhJobVerdict(j, stale) {
    const slots = j.slots || [];
    const disps = slots.map(dhSlotDisposition);
    const noteOf = disp => {
      const hit = slots.find(s => dhSlotDisposition(s) === disp && s.note && s.note.text);
      return hit ? hit.note.text : "";
    };
    if (stale) return { tone: "stale", label: "过期", why: "" };
    if (disps.includes("needs_action")) {
      const bad = slots.find(s => dhSlotDisposition(s) === "needs_action");
      return { tone: "bad", label: "需处理",
               why: noteOf("needs_action") || `${bad.at} ${DH_SLOT[dhSlotState(bad)][1]}` };
    }
    if (disps.includes("watch")) {
      const soft = slots.find(s => dhSlotDisposition(s) === "watch");
      return { tone: "warn", label: "观察",
               why: noteOf("watch") || `${soft.at} ${DH_SLOT[dhSlotState(soft)][1]}，报告已送达` };
    }
    if (disps.includes("known_not_fixed")) return { tone: "idle", label: "暂不处理", why: noteOf("known_not_fixed") };
    const states = slots.map(dhSlotState);
    if (j.unmonitored || states.includes("unmonitored")) return { tone: "idle", label: "账本看不到", why: DH_UNMONITORED };
    if (states.includes("unknown")) return { tone: "stale", label: "状态未知", why: "账本里没有可判定的结果" };
    if (states.length && states.every(s => s === "closed")) return { tone: "idle", label: "休市跳过", why: "" };
    if (states.includes("running")) return { tone: "live", label: "运行中", why: "" };
    if (states.length && states.every(s => s === "upcoming")) return { tone: "pending", label: "待跑", why: "" };
    return { tone: "ok", label: "正常", why: "" };
  }

  function dhJobRow(j, v, cs, now, index, open) {
    const slots = j.slots || [];
    const last = new Date(j.last_success_at || "");
    const lastText = isNaN(last) ? "" : last.toLocaleString("zh-CN", { timeZone: "Asia/Hong_Kong",
      month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });
    const next = slots.find(s => ["upcoming", "running"].includes(dhSlotState(s)));
    const counts = {};
    slots.forEach(s => { const st = dhSlotState(s); counts[st] = (counts[st] || 0) + 1; });
    const slotLabel = `今天 ${slots.length} 个槽位：` + Object.keys(counts)
      .map(st => `${counts[st]} ${DH_SLOT[st][1]}`).join("、");
    const id = `dh-job-${index}`;
    const why = v.why && !["ok", "pending", "live", "bad"].includes(v.tone) ? v.why : "";
    const detail = slots.map(s => {
      const [tone, cn] = DH_SLOT[dhSlotState(s)];
      return `<li><time>${escapeHtml(s.at)}</time>${dhState(tone, cn)}`
        + `<span class="dh-slot-note">${escapeHtml((s.note || {}).text || "")}</span></li>`;
    }).join("");
    return `<li class="dh-job" data-tone="${v.tone}" data-job="${escapeHtml(j.job)}">`
      + `<button type="button" class="dh-job-row" aria-expanded="${open ? "true" : "false"}" aria-controls="${id}">`
      + `<span class="dh-job-name">${escapeHtml(j.job)}</span>`
      + dhState(v.tone, v.label)
      + `<span class="dh-slots" role="img" aria-label="${escapeHtml(slotLabel)}">`
      + slots.map(s => `<i data-s="${dhSlotState(s)}"></i>`).join("") + `</span>`
      + `<span class="dh-job-when">`
      + `<span class="dh-job-last">${lastText
          ? `<span class="dh-k">送达 </span><span class="dh-abs">${escapeHtml(lastText)} · </span>${escapeHtml(dhAgo(last, now))}`
          : "暂无送达记录"}</span>`
      + `<span class="dh-job-next${next ? "" : " is-none"}">${next
          ? `<span class="dh-k">下次 </span>${escapeHtml(next.at)}` : "—"}</span>`
      + `</span>`
      + (why ? `<span class="dh-job-why">${escapeHtml(why)}</span>` : "")
      + `</button>`
      + `<div class="dh-job-detail" id="${id}"${open ? "" : " hidden"}>`
      + `<ol class="dh-slotlist">${detail}</ol>`
      + `<p class="dh-raw"><span>last_success_at: ${escapeHtml(j.last_success_at || "—")}</span>`
      + `<span>schedule.date: ${escapeHtml(cs.date || "—")}</span>`
      + `<a href="${DH_RAW_URL}" target="_blank" rel="noopener noreferrer">查看 dashboard.json</a></p>`
      + `</div></li>`;
  }

  function renderSearchVisibility() {
    const host = document.getElementById("search-body");
    if (!host) return;
    const sv = safe(DATA, "crawl_visibility");
    if (!sv || !sv.available) {
      host.innerHTML = '<p class="muted">待周一 14:30 更新</p>';
      return;
    }
    const cells = [
      ["曝光 · 7 天", numText(sv.impressions), `28 天 ${numText(sv.impressions_28d)}`],
      ["点击 · 7 天", numText(sv.clicks), sv.clicks ? "有人点进来" : "没有点击"],
      ["有曝光的页", numText(sv.pages_with_impressions),
        sv.url_count == null ? "全站 URL 数未量" : `全站 ${numText(sv.url_count)} 条 URL`],
      ["平均排名", sv.position == null ? DASH : numText(sv.position),
        `${numText(sv.queries_reported)} 个搜索词有曝光`],
    ];
    const sitemap = sv.sitemap_fetched ? "sitemap 已下载"
      : sv.sitemap_status === "pending" ? "sitemap 待处理"
      : sv.sitemap_status === "not_returned" ? "未返回 sitemap"
      : "sitemap 无下载时间";
    host.innerHTML = `<div class="sv-grid">`
      + cells.map(([k, v, sub]) =>
        `<div class="sv-cell"><div class="sv-k">${escapeHtml(k)}</div>`
        + `<div class="sv-v">${escapeHtml(v)}</div>`
        + `<div class="sv-sub">${escapeHtml(sub)}</div></div>`).join("")
      + `</div><div class="sv-foot">${escapeHtml(sitemap)}`
      + ` · 截止 ${escapeHtml(String(sv.as_of || "").slice(0, 10))}</div>`;
  }

  function renderDataHealth(summaryOnly = false) {
    const root = document.getElementById("data-health");
    if (!root) return "ok";
    const bs = safe(DATA, "build_status");
    if (!bs) { root.style.display = "none"; return "ok"; }
    root.style.display = "";
    const now = new Date();

    const ig = bs.integrity || {};
    const igErr = ig.error_count || 0;
    const igWarn = ig.warn_count || 0;
    const igTop = ig.top || [];
    const levelOf = t => String(t.level || "").toUpperCase() || "INFO";
    const igFinding = igTop.find(t => ["ERROR", "WARN"].includes(levelOf(t)));
    const files = (bs.files || []).slice();
    const late = files.filter(f => f.present === false || f.stale);
    const degraded = files.filter(f => f.present !== false && !f.stale && f.health_state === "degraded");
    const marketClosed = bs.market_closed === true;
    const lastSession = bs.last_trading_session || "";
    const wf = safe(DATA, "workflow_outcomes") || {};
    const wc = wf.counts || {};
    const wfCopied = workflowOutcomesCopied(wf);
    const failed = wc.failed || 0;
    const soft = (wc.recovered || 0) + (wc.degraded || 0);
    const okCount = wc.success || 0;
    const pending = wc.pending || 0;
    const unconfirmed = wc.artifact_only || 0;
    const noRecord = wf.due_no_record || 0;
    const noRecordUnknown = wf.due_no_record == null;
    const noRecordNames = (wf.no_record_slots || [])
      .map(r => `${r.job} ${String(r.slot || "").slice(5, 16).replace("T", " ")}`).join("、");
    const slotTotal = okCount + soft + failed + pending + unconfirmed + noRecord;
    const winH = Number(wf.window_hours) > 0 ? Number(wf.window_hours) : null;
    const dropped = wf.wechat_dropped_slots || [];
    const droppedTotal = wf.wechat_dropped_telegram_covered || dropped.length;
    const SOFT_CN = { recovered: "恢复", degraded: "降级", artifact_only: "仅存档", failed: "未送达" };
    const slotsWith = (...states) => (wf.degraded_slots || [])
      .filter(r => states.includes((r || {}).status))
      .map(r => ({ job: r.job || "未具名任务", what: SOFT_CN[r.status] || r.status || "",
                   status: r.status, fallback_only: !!r.fallback_only, reason: String(r.reason || ""), slot: String(r.slot || "").slice(0, 16).replace("T", " ") }));
    const nameThem = (total, rows) => {
      if (!rows.length) return "";
      const groups = [];
      rows.forEach(r => {
        const hit = groups.find(g => g.job === r.job && g.what === r.what);
        if (hit) {
          hit.n += 1;
          if (r.reason && !hit.reasons.includes(r.reason)) hit.reasons.push(r.reason);
        } else groups.push({ job: r.job, what: r.what, n: 1, reasons: r.reason ? [r.reason] : [] });
      });
      const head = groups.slice(0, 2).map(g => `${g.job} ${g.what}${g.n > 1 ? ` ${g.n} 档` : ""}${g.reasons.length ? `（${g.reasons.join(" / ")}）` : ""}`).join("、");
      return groups.length > 2 || total > rows.length ? `${head} 等 ${total} 档` : head;
    };

    const usage = f => {
      if (f.present === false || f.stale) return 1;
      if (f.health_state === "degraded") return 0.92;
      if (f.health_state === "unknown") return 0.9;
      if (f.freshness_mode === "scheduled_fire") {
        const d = f.deadline_at ? new Date(f.deadline_at) : null;
        if (!d || isNaN(d)) return 0.4;
        const left = (d.getTime() - now.getTime()) / 3600000;
        return left <= 0 ? 0.7 : 1 - Math.min(left, 24) / 24;
      }
      if (!f.sla_hours || f.age_hours == null) return 0.4;
      return Math.min(0.99, f.age_hours / f.sla_hours);
    };
    const ageText = f => (f.age_hours == null ? DASH : `${f.age_hours}h`);
    const detailOf = f => {
      if (f.present === false) return "文件缺失";
      if (f.health_state === "degraded" && f.status_reason) {
        return `${ageText(f)} · ${f.status_reason}`;
      }
      if (f.health_state === "unknown") {
        return f.status_reason || "缺少有效时间戳，无法判定";
      }
      if (f.health_state === "market_closed" && f.status_reason) {
        return `${ageText(f)} · ${f.status_reason}`;
      }
      if (f.freshness_mode === "scheduled_fire") {
        const d = f.deadline_at ? new Date(f.deadline_at) : null;
        const when = d && !isNaN(d)
          ? d.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit",
              minute: "2-digit", hour12: false, timeZone: "Asia/Hong_Kong" }) + " HKT"
          : "未知";
        const issues = f.subsource_issues?.join("；");
        return `${ageText(f)} · 应于 ${when} 前刷新${issues ? " · " + issues : ""}`;
      }
      return `${ageText(f)} / 期限 ${f.sla_hours}h`;
    };

    const cs = safe(DATA, "cron_schedule") || {};
    const jobs = (cs.jobs || []).filter(j => (j.slots || []).length);
    const scheduleStale = !!(jobs.length && cs.date && cs.date !== dhHktDay(now));
    const verdicts = jobs.map(j => dhJobVerdict(j, scheduleStale));
    const cells = [];
    jobs.forEach(j => (j.slots || []).forEach(s => cells.push({ job: j.job, at: s.at, state: dhSlotState(s), slot: s })));
    cells.sort((a, b) => a.at.localeCompare(b.at));
    const n = st => cells.filter(c => c.state === st).length;

    const todo = [];
    const crashedFallbacks = slotsWith("degraded").filter(r => r.fallback_only);
    late.forEach(f => todo.push({ name: dataFileCn(f.name), where: f.name, why: detailOf(f),
      next: f.present === false ? "文件没生成，查它的生成任务" : "页面上这块是旧数字，查它的生成任务" }));
    igTop.filter(t => levelOf(t) === "ERROR").forEach(t => todo.push({
      name: "数据检查", where: String(t.code || ""), why: String(t.msg || ""),
      next: "按本行错误代码和说明核对账本" }));
    const cronTodo = scheduleStale ? [] : cells.filter(c => dhSlotDisposition(c.slot) === "needs_action");
    const seen = new Set(cronTodo.map(c => `${c.job}@${cs.date} ${c.at}`));
    slotsWith("failed").filter(r => !seen.has(`${r.job}@${r.slot}`)).forEach(r => todo.push({
      name: r.job, where: r.slot, why: "报告未送达（final_product=failed）",
      next: "按档位时间查宿主机 memory/.tmp/workflow-outcomes.json 的阶段回执" }));
    crashedFallbacks.filter(r => !seen.has(`${r.job}@${r.slot}`)).forEach(r => todo.push({
      name: r.job, where: r.slot, why: r.reason,
      next: "按档位时间查宿主机 memory/.tmp/workflow-outcomes.json 的预检回执" }));
    cronTodo.forEach(c => todo.push({
      name: c.job, where: c.at, why: (c.slot.note || {}).text || `${DH_SLOT[c.state][1]}`,
      next: c.state === "missed" ? "检查 OpenClaw 定时任务是否停滞" : "按档位时间查宿主机 memory/.tmp/workflow-outcomes.json 的阶段回执" }));
    const todoNames = new Set(todo.map(t => t.name));

    const watch = new Set();
    if (!igErr && igWarn) watch.add("数据检查");
    degraded.forEach(f => watch.add(dataFileCn(f.name)));
    slotsWith("recovered", "degraded", "artifact_only").forEach(r => watch.add(r.job));
    if (scheduleStale) watch.add("定时任务时刻表");
    else jobs.forEach((j, i) => { if (["warn", "stale"].includes(verdicts[i].tone)) watch.add(j.job); });
    todoNames.forEach(name => watch.delete(name));

    const tone = todo.length ? "bad" : (watch.size ? "warn" : "ok");
    const summaryText = todo.length
      ? `${todo.length} 项需处理${watch.size ? ` · ${watch.size} 项观察` : ""}`
      : (watch.size ? `${watch.size} 项观察中` : "一切正常");
    const summaryEl = document.getElementById("health-summary");
    if (summaryEl) {
      if (tone === "warn" || tone === "bad") {
        summaryEl.innerHTML = `<span class="dh-dot" data-tone="${tone}" aria-hidden="true"></span>${escapeHtml(summaryText)}`;
      } else {
        summaryEl.textContent = "· " + summaryText;
      }
    }
    root.dataset.tone = tone;
    if (summaryOnly) return tone;
    const title = document.getElementById("dh-title");
    if (title) {
      title.innerHTML = `<span class="dh-dot" data-tone="${tone}" aria-hidden="true"></span>${escapeHtml(summaryText)}`;
    }
    const trustBroken = late.length || igErr;
    const meta = document.getElementById("dh-meta");
    if (meta) {
      const trust = trustBroken
        ? `页面数据可能不准确：${[late.length ? `${late.length} 个数据源逾期` : "", igErr ? `数据检查 ${igErr} 项 ERROR` : ""]
            .filter(Boolean).join("，")}`
        : "页面数字可用";
      const bits = metaBits(
        bs.generated_at ? `构建 ${String(bs.generated_at).replace("T", " ").slice(5, 16)}` : "",
        droppedTotal ? `微信未送达 ${droppedTotal} 档（TG 已送）` : "");
      meta.innerHTML = `<span class="dh-trust" data-trust="${trustBroken ? "broken" : "ok"}">${escapeHtml(trust)}</span>`
        + bits.map(b => `<span class="dh-meta-sep" aria-hidden="true"> · </span><span class="dh-meta-bit">${escapeHtml(b)}</span>`).join("");
    }

    const tightest = files.slice().sort((a, b) => usage(b) - usage(a))[0];
    const fallbackOnly = Number(wf.fallback_only) || crashedFallbacks.length;
    const deliveredCount = okCount + soft - fallbackOnly;
    const productEvidence = wf.product_evidence;
    const primary = productEvidence?.primary_delivery;
    const deliveryAttention = wfCopied || soft || unconfirmed || noRecordUnknown || !slotTotal
      || primary?.unknown || primary?.neither;
    const landed = n("ok") + n("recovered") + n("degraded") + n("quiet");
    const due = cells.length - n("upcoming") - n("running") - n("unmonitored") - n("closed");
    const nowAt = dhHktClock(now);
    const nextCell = scheduleStale ? null
      : cells.find(c => ["upcoming", "running"].includes(c.state) && c.at >= nowAt)
        || cells.find(c => c.state === "running");
    const jobTones = verdicts.map(v => v.tone);
    const cronTone = jobTones.includes("bad") ? "bad"
      : (scheduleStale || jobTones.includes("warn") || jobTones.includes("stale")) ? "warn" : "ok";
    const cronClosedIdle = !scheduleStale && marketClosed && due === 0 && landed === 0 && cronTone === "ok";
    const filesTone = late.length ? "bad" : (degraded.length ? "warn" : "ok");
    const filesState = late.length ? "需处理" : (degraded.length ? "观察" : (marketClosed ? "休市" : "正常"));
    const filesNote = late.length
      ? `逾期：${late.map(f => dataFileCn(f.name)).join("、")}`
      : degraded.length
        ? `子源降级：${degraded.map(f => dataFileCn(f.name)).join("、")}`
        : marketClosed
          ? (lastSession ? `休市无新数据 · 最近交易日 ${lastSession}` : "休市无新数据")
          : (tightest ? `最接近更新期限的文件：${dataFileCn(tightest.name)} · ${ageText(tightest)}` : "没有登记的数据源");
    const domains = [
      { key: "files", label: "数据源",
        tone: filesTone, state: filesState,
        value: files.length ? `${files.length - late.length}/${files.length}` : DASH, unit: "在期",
        note: filesNote },
      { key: "integrity", label: "数据检查",
        tone: igErr ? "bad" : (igWarn ? "warn" : "ok"), state: igErr ? "需处理" : (igWarn ? "观察" : "正常"),
        value: String(igErr || igWarn || 0), unit: igErr ? "ERROR" : (igWarn ? "WARN" : "异常"),
        note: igFinding ? String(igFinding.msg || igFinding.code || "")
          : `本轮没有 ERROR 也没有 WARN${igTop.length ? `，另有 ${igTop.length} 条 INFO` : ""}` },
      { key: "delivery", label: winH ? `报告 · ${winH}h` : "报告",
        tone: failed || noRecord || fallbackOnly ? "bad" : (deliveryAttention ? "warn" : "ok"),
        state: failed || noRecord || fallbackOnly ? "需处理" : (deliveryAttention ? "观察" : "正常"),
        value: slotTotal ? `${numText(primary?.any_channel ?? deliveredCount)}/${slotTotal}` : DASH,
        unit: primary ? "主投送达" : "送达",
        note: wfCopied ? `这一格来自上一次发布（${wfCopied}），本次构建没读到投递台账`
          : failed ? `${nameThem(failed, slotsWith("failed")) || `${failed} 个任务失败`}，报告未送达`
          : noRecord ? `${noRecord} 档到期无记录${noRecordNames ? `（${noRecordNames}${noRecord > (wf.no_record_slots || []).length ? " 等" : ""}）` : ""}`
          : unconfirmed ? `${nameThem(unconfirmed, slotsWith("artifact_only")) || `${unconfirmed} 档仅存档`}，投递未确认`
          : fallbackOnly ? `${nameThem(fallbackOnly, crashedFallbacks) || `${fallbackOnly} 档采集失败、只有兜底卡`}，需处理`
          : soft ? `${nameThem(soft, slotsWith("recovered", "degraded")) || `${soft} 档恢复或降级`}，报告已送达`
          : noRecordUnknown && slotTotal ? "到期槽位未核对（排程契约读不到），只数了已有记录"
          : (pending ? `${pending} 档进行中` : (slotTotal
            ? (primary ? `主投双渠道 ${numText(primary.both)} 档 · ${numText(primary.unknown)} 档回执不全` : "全部按时送达")
            : "窗口内没有报告投递记录")) },
      { key: "cron", label: "定时任务 · 今天", static: true,
        tone: cronTone,
        state: scheduleStale ? "过期" : cronTone === "bad" ? "需处理" : cronTone === "warn" ? "观察" : (cronClosedIdle ? "休市" : "正常"),
        value: cronClosedIdle ? "休市" : (jobs.length ? `${landed}/${Math.max(due, landed)}` : DASH),
        unit: cronClosedIdle ? "" : "落地",
        note: scheduleStale ? `时刻表停在 ${cs.date}`
          : cronClosedIdle ? (lastSession ? `休市无交易槽 · 最近交易日 ${lastSession}` : "休市无交易槽")
          : nextCell ? `下一槽 ${nextCell.at} ${nextCell.job}` : "今天没有待跑的槽位了" },
    ];
    const openDomain = root.dataset.open || "";
    const cellsEl = document.getElementById("dh-cells");
    if (cellsEl) {
      const focused = document.activeElement && document.activeElement.closest
        ? document.activeElement.closest(".dh-cell") : null;
      const focusKey = focused ? focused.dataset.key : "";
      cellsEl.innerHTML = domains.map(d => {
        const inner = `<span class="dh-cell-head"><span class="dh-cell-label">${escapeHtml(d.label)}</span>`
          + dhState(d.tone, d.state) + `</span>`
          + `<span class="dh-cell-value">${escapeHtml(d.value)}<small>${escapeHtml(d.unit)}</small></span>`
          + `<span class="dh-cell-note">${escapeHtml(d.note)}</span>`;
        return d.static
          ? `<div class="dh-cell" data-key="${d.key}" data-tone="${d.tone}">${inner}</div>`
          : `<button type="button" class="dh-cell" data-key="${d.key}" data-tone="${d.tone}"`
            + ` aria-expanded="${openDomain === d.key ? "true" : "false"}" aria-controls="dh-panel-${d.key}">${inner}</button>`;
      }).join("");
      if (focusKey) {
        const again = cellsEl.querySelector(`.dh-cell[data-key="${focusKey}"]`);
        if (again) again.focus({ preventScroll: true });
      }
    }

    const item = (name, where, detail, state) => `<li class="dh-item">`
      + `<span class="dh-item-name">${escapeHtml(name)}</span>`
      + `<span class="dh-item-where">${escapeHtml(where)}</span>`
      + `<span class="dh-item-detail">${escapeHtml(detail)}</span>${state}</li>`;
    const filesPanel = files.slice().sort((a, b) => usage(b) - usage(a)).map(f => {
      const bad = f.present === false || f.stale;
      const isDegraded = !bad && f.health_state === "degraded";
      const isUnknown = !bad && f.health_state === "unknown";
      const isClosed = !bad && f.health_state === "market_closed";
      const fTone = bad ? "bad" : (isDegraded ? "warn" : (isUnknown ? "stale" : (isClosed ? "idle" : "ok")));
      const fLabel = f.present === false ? "缺失"
        : (f.stale ? "逾期"
          : (isDegraded ? "子源降级"
            : (isUnknown ? "未知" : (isClosed ? "休市" : "在期"))));
      return item(dataFileCn(f.name), f.name, detailOf(f), dhState(fTone, fLabel));
    }).join("");
    const integrityPanel = (igFinding ? "" : item("无异常", "", "这一轮数据检查没有 ERROR 也没有 WARN", dhState("ok", "正常")))
      + igTop.map(t => {
        const level = levelOf(t);
        return item(level, String(t.code || ""), String(t.msg || ""),
          level === "ERROR" ? dhState("bad", "需处理") : level === "WARN" ? dhState("warn", "观察")
            : dhState("idle", "仅供参考"));
      }).join("");
    const softRows = slotsWith("failed", "artifact_only", "recovered", "degraded").map(r => item(r.job, r.slot,
      r.status === "failed" ? "报告未送达" : r.status === "artifact_only" ? `${r.what}，投递未确认` : `${r.what}${r.reason ? `（${r.reason}）` : ""}，报告已送达`,
      dhState(r.status === "failed" ? "bad" : "warn", r.status === "failed" ? "需处理" : "观察"))).join("");
    const unnamed = Math.max(0, droppedTotal - dropped.length);
    const dropRows = dropped.map(r => item(r.job || "未具名任务",
      String(r.slot || "").slice(0, 16).replace("T", " "), "微信 sendMessage ret=-2，Telegram 已送达",
      dhState("idle", "暂不处理"))).join("")
      + (unnamed ? item(`另有 ${unnamed} 档`, "", "公开摘要仅列近期档位，较早回执见宿主机日志", "") : "");
    const countBits = [[okCount, "成功"], [wc.recovered || 0, "恢复"], [wc.degraded || 0, "降级"],
      [failed, "未送达"], [unconfirmed, "仅存档"], [pending, "进行中"]].filter(([v]) => v).map(([v, k]) => `${v} ${k}`).join(" · ");
    const judgment = productEvidence?.judgment;
    const actionable = productEvidence?.actionable;
    const evidenceRows = primary && judgment && actionable ? [
      item("主渠道送达", "", `微信 ${numText(primary.wechat)} · Telegram ${numText(primary.telegram)} · 双渠道 ${numText(primary.both)} · 均失败 ${numText(primary.neither)} · 回执不全 ${numText(primary.unknown)}`, ""),
      item("有效判断", "", `通过 ${numText(judgment.valid)} · 有校验告警 ${numText(judgment.flagged)} · 缺失或未通过 ${numText(judgment.unavailable)} · 未知 ${numText(judgment.unknown)}`, ""),
      item("可执行变化", "", `盘中新满足已定尺寸价格条件 ${numText(actionable.changed)} · 未见 ${numText(actionable.unchanged)} · 未核 ${numText(actionable.unknown)}`, ""),
    ].join("") : "";
    const panels = {
      files: { title: `数据源 · ${files.length} 个文件`, body: `<ul class="dh-items">${filesPanel}</ul>` },
      integrity: { title: `数据检查 · ${igErr} ERROR · ${igWarn} WARN`, body: `<ul class="dh-items">${integrityPanel}</ul>` },
      delivery: { title: `报告${winH ? ` · ${winH} 小时内 ${slotTotal} 档` : ` · ${slotTotal} 档`}`,
        body: `<p class="dh-panel-note">${escapeHtml(countBits || "窗口内没有报告记录")}</p>`
          + (evidenceRows ? `<ul class="dh-items">${evidenceRows}</ul>` : "")
          + (softRows ? `<ul class="dh-items">${softRows}</ul>` : "")
          + (dropRows ? `<h5 class="dh-sub">微信未送达 ${droppedTotal} 档 · 上游 ret=-2，已通过 Telegram 送达，暂不处理</h5>`
            + `<ul class="dh-items">${dropRows}</ul>` : "") },
    };
    Object.keys(panels).forEach(key => {
      const panel = document.getElementById(`dh-panel-${key}`);
      if (!panel) return;
      panel.innerHTML = `<h4 class="dh-panel-title">${escapeHtml(panels[key].title)}</h4>` + panels[key].body;
      panel.hidden = openDomain !== key;
    });

    const todoEl = document.getElementById("dh-todo");
    if (todoEl) {
      todoEl.innerHTML = todo.length
        ? `<h4 class="dh-sub is-bad">需处理 · ${todo.length}</h4><ul class="dh-items">`
          + todo.map(t => `<li class="dh-item is-todo">`
            + `<span class="dh-item-name">${escapeHtml(t.name)}</span>`
            + `<span class="dh-item-where">${escapeHtml(t.where)}</span>`
            + `<span class="dh-item-detail">${escapeHtml(t.why)}</span>`
            + `<span class="dh-item-next">${escapeHtml(t.next)}</span></li>`).join("")
          + `</ul>`
        : "";
    }

    const board = document.getElementById("dh-board");
    const list = document.getElementById("dh-jobs");
    if (board && list) {
      board.hidden = !jobs.length;
      const openJobs = new Set([...list.querySelectorAll(".dh-job-row[aria-expanded='true']")]
        .map(b => b.closest(".dh-job").dataset.job));
      const focusedJob = document.activeElement && document.activeElement.closest
        ? (document.activeElement.closest(".dh-job") || {}).dataset : null;
      list.innerHTML = jobs.map((j, i) => ({ j, v: verdicts[i], i }))
        .sort((a, b) => DH_RANK[a.v.tone] - DH_RANK[b.v.tone] || a.i - b.i)
        .map(({ j, v, i }) => dhJobRow(j, v, cs, now, i, openJobs.has(j.job))).join("");
      if (focusedJob && focusedJob.job) {
        const again = [...list.querySelectorAll(".dh-job")].find(li => li.dataset.job === focusedJob.job);
        if (again) again.querySelector(".dh-job-row").focus({ preventScroll: true });
      }
      const sum = document.getElementById("dh-board-sum");
      if (sum) {
        const parts = [["ok", n("ok"), "落地"], ["recovered", n("recovered"), "兜底"],
          ["degraded", n("degraded"), "降级"], ["unconfirmed", n("unconfirmed"), "仅存档·投递未确认"],
          ["failed", n("failed") + n("missed"), "没落地"],
          ["running", n("running"), "进行中"], ["upcoming", n("upcoming"), "待跑"],
          ["unmonitored", n("unmonitored"), "账本看不到"], ["closed", n("closed"), "休市跳过"],
          ["quiet", n("quiet"), "无变化·静默"], ["unknown", n("unknown"), "未知"]]
          .filter(([, v]) => v);
        sum.innerHTML = (scheduleStale ? `<span class="dh-key is-stale">时刻表停在 ${escapeHtml(cs.date)}</span>` : "")
          + `<span class="dh-key">${cells.length} 槽</span>`
          + parts.map(([st, v, k]) => `<span class="dh-key"><i data-s="${st}" aria-hidden="true"></i>${v} ${k}</span>`).join("");
      }
    }

    const caption = document.getElementById("dh-caption");
    if (caption) {
      caption.textContent = "需处理=异常 · 观察=降级 · 暂不处理=已知";
    }

    if (root.dataset.wired !== "1") {
      root.dataset.wired = "1";
      root.addEventListener("click", event => {
        const cell = event.target.closest("button.dh-cell");
        if (cell) {
          const key = cell.dataset.key;
          const open = cell.getAttribute("aria-expanded") !== "true";
          root.dataset.open = open ? key : "";
          root.querySelectorAll("button.dh-cell").forEach(other =>
            other.setAttribute("aria-expanded", open && other === cell ? "true" : "false"));
          root.querySelectorAll(".dh-panel").forEach(panel => {
            panel.hidden = !(open && panel.id === `dh-panel-${key}`);
          });
          return;
        }
        const row = event.target.closest(".dh-job-row");
        if (row) {
          const open = row.getAttribute("aria-expanded") !== "true";
          row.setAttribute("aria-expanded", open ? "true" : "false");
          const detail = document.getElementById(row.getAttribute("aria-controls"));
          if (detail) detail.hidden = !open;
        }
      });
    }
    return tone;
  }

  function flatHoldings() {
    const us = (safe(DATA, "holdings", "us") || []).map(h => ({ ...h, region: "us" }));
    const hk = (safe(DATA, "holdings", "hk") || []).map(h => ({ ...h, region: "hk" }));
    return [...us, ...hk].filter(h => h.is_active !== false && (h.shares ?? 0) > 0);
  }

  function setupVerdictDeck() {
    const deck = document.getElementById("verdict-deck");
    const stage = document.getElementById("verdict-deck-stage");
    if (!deck || !stage || deck.dataset.deckBound) return;
    deck.dataset.deckBound = "1";
    const cards = Array.from(stage.querySelectorAll(".deck-card"));
    const n = cards.length;
    if (!n) return;
    const dotsBox = document.getElementById("verdict-deck-dots");
    // P0-1 redesign: Overview renders both decision cards simultaneously
    // (stacked vertically on <1024px, side-by-side grid on >=1024px).
    // No mobile carousel = zero blank void below card 1 and zero horizontal
    // swipe conflict with the mobile pager.
    const W = () => stage.clientWidth || 1;
    function pose(i, w, active) {
      const el = cards[i];
      el.style.visibility = "visible";
      el.style.transform = "none";
      el.inert = false;
      el.setAttribute("aria-hidden", "false");
    }
    function paint(skipMeasure = false) {
      const w = skipMeasure ? (window.innerWidth || 390) : W();
      const active = 0;
      if (dotsBox) dotsBox.hidden = true;
      deck.removeAttribute("aria-roledescription");
      for (let i = 0; i < n; i++) pose(i, w, active);
    }
    // Whole-card click affordance on secondary Overview strip cards (respecting
    // inner buttons/links so text selection and native links never conflict).
    document.querySelectorAll(".overview-strip-cell, .latest-brief-card").forEach(card => {
      if (card.dataset.cardWired) return;
      card.dataset.cardWired = "1";
      card.addEventListener("click", e => {
        if (e.target.closest("a, button, summary, details, input")) return;
        const jump = card.querySelector("[data-jump-tab]");
        if (jump) { jump.click(); return; }
        const primary = card.querySelector("a.latest-brief-primary");
        if (primary) primary.click();
      });
    });
    paint(true);
    cards[0].dataset.staggered = "1";
  }

  function renderRiskGuardrail() {
    const g = safe(DATA, "risk_guardrail");
    // Overview's compact card only (#2140). The Risk tab's full card reads per-row
    // age, trend and the magnitude line that overview.json does not carry; writing it
    // from here overwrote render.js's version, and the tab's render-version gate then
    // never painted it back. render.js owns #guardrail-* and #honesty-body.
    const targets = [
      {
        countEl: document.getElementById("overview-guardrail-count"),
        dirEl: document.getElementById("overview-guardrail-directive"),
        listEl: document.getElementById("overview-guardrail-list"),
        compact: true,
      },
    ].filter(t => t.countEl && t.listEl);
    if (!targets.length) return;
    const hasComputedShape = Boolean(g && typeof g === "object"
      && Array.isArray(g.breaches) && Array.isArray(g.hard_stop_watch));
    if (!hasComputedShape || g.computed === false || g.error) {
      targets.forEach(({ countEl, dirEl, listEl }) => {
        countEl.textContent = '算不出';
        countEl.classList.remove('u-ink-positive');
        countEl.classList.add('u-ink-warning');
        if (dirEl) dirEl.textContent = dirEl.title = '风控数据计算失败，本次不作“无触发”判断。';
        listEl.innerHTML = '<div class="risk-alert medium"><span class="icon"></span>'
          + '<div><strong>风控卡不可用</strong><div class="muted u-type-xs u-margin-top-s1">'
          + '等待下次数据刷新重算</div></div></div>';
      });
      return;
    }
    const breaches = g.breaches, stops = g.hard_stop_watch;
    const category = {
      single_name: "单票集中", factor_concentration: "因子集中", leveraged_exposure: "杠杆敞口",
      beta: "组合 Beta", regime_delever: "市场状态降杠杆",
    };
    const compactGateMeta = (detailText) => {
      const clean = stripEmoji(detailText || "").trim();
      if (!clean) return { subject: "", metric: "" };
      const tickerMatch = clean.match(/^([A-Z]{2,6}|\d{4,5})\b/);
      const pctMatch = clean.match(/([+-]?\d+(?:\.\d+)?%)/);
      return {
        subject: tickerMatch ? tickerMatch[1] : "",
        metric: pctMatch ? pctMatch[1].replace("-", MINUS) : "",
      };
    };
    const SEV_CLASSES = new Set(['critical', 'high', 'medium']);
    const severity = { critical: "紧急", high: "高", medium: "中" };
    const row = (icon, sev, detail, action, meta) => {
      const cls = SEV_CLASSES.has(sev) ? sev : 'high';
      const sevLabel = severity[cls] || "高";
      return `<div class="risk-alert ${cls}">
         <span class="icon">${icon}</span>
         <div class="og-row">
           <div class="og-main">
             <span class="og-sev">${sevLabel}</span>`
             + (meta.subject ? `<span class="og-subject">${escapeHtml(meta.subject)}</span>` : "")
             + `<span class="og-kind">${escapeHtml(detail || '')}</span>`
             + (action ? `<div class="muted u-type-xs u-margin-top-s1">→ ${escapeHtml(action)}</div>` : '')
           + `</div>`
           + (meta.metric ? `<span class="og-metric">${escapeHtml(meta.metric)}</span>` : "")
         + `</div>
       </div>`;
    };
    const rows = [
      ...breaches.map(b => ({ icon: "", severity: b.severity, detail: category[b.type] || "风险限额",
        meta: compactGateMeta(b.detail) })),
      ...stops.map(s => ({ icon: '', severity: s.severity || 'critical', detail: "止损预警",
        meta: compactGateMeta(s.detail) })),
    ];
    const n = rows.length;
    // 严重度排序（第八次迭代）：原来把 hard stop 一律降写成 high，再按
    // 「是不是 high」排 —— 同为 high 时排序稳定，于是 6 条 breach 永远排在
    // 3 条 hard stop 前面，牌上那三个槽位只看得到限额比例，而「已经跌穿
    // -18% 硬止损线」的三只（数据里本来就是 critical）从不上首屏。槽位按
    // 数据自己的严重度给，不按数组下标给。
    const SEV_RANK = { critical: 3, high: 2, medium: 1 };
    const compactRows = rows.slice().sort((a, b) =>
      (SEV_RANK[b.severity] || 0) - (SEV_RANK[a.severity] || 0));
    targets.forEach(({ countEl, dirEl, listEl, compact }) => {
      countEl.textContent = `${n} 项触发`;
      countEl.classList.remove('u-ink-warning');
      countEl.classList.toggle('u-ink-positive', !n);
      if (dirEl) {
        // directive 是写给模型的处方（Judge 段要怎么回应），页面只印它的第一句——
        // 触发了什么；处方本身留在简报里。
        const said = stripEmoji(g.directive || "").trim();
        const stop = said.indexOf("。");
        dirEl.textContent = stop >= 0 ? said.slice(0, stop) : said;
        dirEl.title = dirEl.textContent;
      }
      const visibleRows = compact ? compactRows.slice(0, 3) : rows;
      const html = visibleRows.map(r => row(r.icon, r.severity, r.detail, "", r.meta)).join("");
      // 牌上只有三个槽位，9 条里剩下的 6 条原来是无声消失的（表头点阵是
      // 严重度密度，读不出「还有几条没列」）。补一行尾注说清被折叠的量。
      const hidden = compact ? Math.max(0, compactRows.length - visibleRows.length) : 0;
      const tail = hidden
        ? `<div class="overview-gates-more">另有 ${hidden} 项未列出</div>` : '';
      listEl.innerHTML = (html && html + tail)
        || '<div class="muted u-type-sm">仓位/单因子/杠杆均在阈值内</div>';
    });
  }

  function renderGoldDca() {
    const g = safe(DATA, "gold_dca");
    const card = document.getElementById('gold-dca-card');
    if (!card) return;
    card.classList.remove("is-pending");
    if (!g || g.nav == null || g.principal_invested == null) { card.style.display = 'none'; return; }
    card.style.display = '';
    const num = (v, d = 0) => {
      const value = finiteNumber(v);
      return value == null ? DASH : value.toLocaleString('zh-CN', {
        minimumFractionDigits: d, maximumFractionDigits: d,
      }).replace('-', MINUS);
    };
    const withUnit = (value, unit) => finiteNumber(value) == null ? DASH : num(value) + unit;
    const usd = (value, digits = 2) => finiteNumber(value) == null ? DASH : '$' + num(value, digits);
    const pct = (value, digits = 2) => value == null ? DASH : (value >= 0 ? '+' : '') + num(value, digits) + '%';
    const months = { 20: '+1月', 40: '+2月', 60: '+3月', 120: '+半年', 250: '+1年' };
    const projectionRow = (point, cost, above) => {
      const days = finiteNumber(point.days);
      const label = days == null ? DASH : months[days] || ('+' + days + '日');
      const upside = finiteNumber(point.breakeven_upside_pct);
      const color = upside == null ? 'var(--neutral)' : above ? 'var(--text-secondary)' : 'var(--positive)';
      return `<tr><td class="u-padding-s1-s2">${label}</td>
        <td class="u-padding-s1-s2 u-align-right">${cost}</td>
        <td class="u-padding-s1-s2 u-align-right u-ink-data" style="--data-color:${color}">${pct(upside, 1)}</td></tr>`;
    };
    const cny = (v, d = 0) => (num(v, d) === DASH ? DASH : '¥' + num(v, d));
    const signedCny = (v) => (num(v) === DASH ? DASH : (Number(v) < 0 ? MINUS : '+') + '¥' + num(Math.abs(Number(v))));
    const cur = g.currency || 'CNY';
    const pnlAbs = finiteNumber(g.pnl_abs);
    const pnlPct = finiteNumber(g.pnl_percent);
    const pnlRef = pnlAbs != null ? pnlAbs : pnlPct;
    const pnlColor = pnlRef == null ? 'var(--neutral)'
      : (pnlRef < 0 ? 'var(--negative)' : 'var(--positive)');
    const pnlPctText = pnlPct == null ? DASH
      : (pnlPct >= 0 ? '+' : '') + num(pnlPct, 2) + '%';
    const bePct = finiteNumber(g.breakeven_upside_pct);
    const aboveWater = bePct != null && bePct <= 0;

    document.getElementById('gold-sub').textContent = `${g.fund_code} · ${stripEmoji(g.fund_name)}`;

    document.getElementById('gold-hero').innerHTML =
      `<div class="u-display-flex u-align-items-baseline u-gap-s3 u-flex-wrap-wrap u-margin-s1-0-s3">
         <span class="u-type-xxl u-weight-700">${cny(g.current_value)}</span>
         <span class="u-type-lg u-weight-700 u-ink-data" style="--data-color:${pnlColor}">${pnlPctText}</span>
         <span class="u-type-md u-ink-data" style="--data-color:${pnlColor}">${signedCny(pnlAbs)}</span>
       </div>`;

    const navChg = finiteNumber(g.nav_change_pct);
    const navChgStr = navChg == null ? '' :
      ` <span class="u-ink-data u-type-xs" style="--data-color:${navChg >= 0 ? 'var(--positive)' : 'var(--negative)'}">${navChg >= 0 ? '+' : ''}${fixed(navChg, 2)}%</span>`;
    const cell = (label, val) => `<div class="u-flex-1-1-30 u-min-width-90 u-margin-s1-0">
        <div class="muted u-type-xs u-text-transform-none u-letter-spacing-0">${label}</div>
        <div class="u-type-lg u-weight-700 u-margin-top-s1">${val}</div></div>`;
    const principalVal = finiteNumber(g.principal_effective) ?? finiteNumber(g.principal_invested);
    const dailyVal = finiteNumber(g.daily_amount);
    document.getElementById('gold-stats').innerHTML =
      `<div class="u-display-flex u-flex-wrap-wrap u-gap-s1-s2 u-padding-s2-0 u-divider-top">
        ${cell('累计投入', cny(principalVal))}
        ${cell('平均成本', num(g.avg_cost, 4))}
        ${cell('当前净值', num(g.nav, 4) + navChgStr)}
        ${aboveWater
          ? cell('成本线上方', `<span class="u-ink-positive">+${num(-bePct, 1)}%</span>`)
          : cell('回本需涨', `<span class="u-ink-warning">${bePct == null ? DASH : '+' + num(bePct, 1) + '%'}</span>`)}
        ${cell('已投', `${withUnit(g.days_invested, ' 交易日')}`)}
        ${cell('约定投', `${withUnit(g.installments_est, ' 笔')} ×${cny(dailyVal)}`)}
      </div>`;

    const dg = g.domestic_gold;
    const goldDomestic = document.getElementById('gold-domestic');
    if (goldDomestic) {
      if (!dg || finiteNumber(dg.price_cny_g) == null) {
        goldDomestic.innerHTML =
          `<div role="status" class="u-margin-s3-0-s1 u-padding-s2-s3 u-rounded u-outline u-ink-warning u-type-xs">
             上金所 Au99.99 暂无有效行情
           </div>`;
      } else {
        const dchg = finiteNumber(dg.change_pct);
        const dcolor = dchg == null ? 'var(--neutral)' : (dchg >= 0 ? 'var(--positive)' : 'var(--negative)');
        const retained = dg.quote_status === 'retained';
        const dgBePct = finiteNumber(dg.breakeven_upside_pct);
        const dgAbove = dgBePct != null && dgBePct <= 0;
        const dgBeColor = dgAbove ? 'var(--positive)' : 'var(--warning)';
        const dgBeTxt = dgAbove
          ? `成本线上方 <b class="u-ink-data" style="--data-color:${dgBeColor}">${num(-dgBePct, 2)}%</b>`
          : `距回本 <b class="u-ink-data" style="--data-color:${dgBeColor}">${dgBePct == null ? DASH : '+' + num(dgBePct, 2) + '%'}</b>`;
        const dgLow = finiteNumber(dg.low_cny_g);
        const dgHigh = finiteNumber(dg.high_cny_g);
        goldDomestic.innerHTML =
          `<div class="inset-block u-margin-s3-0-s1 u-padding-s3">
             <div class="muted u-type-xs u-text-transform-none u-letter-spacing-0">国内基准 · 上金所 Au99.99 现货</div>
             <div class="u-display-grid u-comparison-grid u-align-items-end u-gap-s2 u-margin-top-s2">
               <div><div class="muted u-type-xs">上金所 Au99.99 收盘</div><div class="u-type-xl u-weight-700 u-white-space-nowrap">${cny(dg.price_cny_g, 2)}<span class="u-type-xs u-ink-text-secondary">/克</span></div></div>
               <div class="muted u-padding-bottom-s1" aria-hidden="true">→</div>
               <div><div class="muted u-type-xs">真持仓映射回本</div><div class="u-type-xl u-weight-700 u-ink-data u-white-space-nowrap" style="--data-color:${dgBeColor}">${cny(dg.breakeven_cny_g, 2)}<span class="u-type-xs u-ink-text-secondary">/克</span></div></div>
             </div>
             <div class="muted u-type-xs u-margin-top-s2 u-text-transform-none u-letter-spacing-0">
               ${dgBeTxt}
               ${dchg == null ? '' : ` · 当日 <b class="u-ink-data" style="--data-color:${dcolor}">${dchg >= 0 ? '+' : ''}${num(dchg, 2)}%</b>`}
               ${dgLow != null && dgHigh != null ? ` · 日内 ${cny(dgLow, 0)}~${cny(dgHigh, 0)}` : ''}
             </div>
             <div class="muted u-type-xs u-margin-top-s1 u-text-transform-none u-letter-spacing-0">
               ${escapeHtml(dg.date || '')} 收盘 · 上金所${retained ? ' · 本次抓取失败，沿用上次有效值' : ''}
             </div>
           </div>`;
      }
    }

    const ld = g.london;
    const goldLondon = document.getElementById('gold-london');
    if (goldLondon) {
      const xauUsd = ld ? finiteNumber(ld.xau_usd) : null;
      if (!ld || xauUsd == null) { goldLondon.innerHTML = ''; }
      else {
        const xchg = finiteNumber(ld.xau_change_pct);
        const xcolor = (xchg == null ? 'var(--neutral)' : (xchg >= 0 ? 'var(--positive)' : 'var(--negative)'));
        const xchgStr = xchg == null ? '' : ` · 当日 <span class="u-ink-data u-type-xs" style="--data-color:${xcolor}">${xchg >= 0 ? '+' : ''}${fixed(xchg, 2)}%</span>`;
        const navVal = finiteNumber(g.nav);
        const avgCostVal = finiteNumber(g.avg_cost);
        const fundBeXau = finiteNumber(ld.fund_breakeven_usd_oz)
          ?? (navVal && avgCostVal != null ? xauUsd * avgCostVal / navVal : null);
        const fundBePct = finiteNumber(ld.fund_breakeven_upside_pct) ?? bePct;
        const fundAbove = fundBePct != null && fundBePct <= 0;
        const fundBeColor = fundAbove ? 'var(--positive)' : 'var(--warning)';
        const fundBeTxt = fundAbove
          ? `成本线上方 <b class="u-ink-data" style="--data-color:${fundBeColor}">${num(-fundBePct, 2)}%</b>`
          : `距回本 <b class="u-ink-data" style="--data-color:${fundBeColor}">${fundBePct == null ? DASH : '+' + num(fundBePct, 2) + '%'}</b>`;
        const spotSrcCn = ld.spot_source === 'swissquote_bbo_xau'
          ? 'Swissquote BBO'
          : (ld.spot_source === 'tencent_hf_xau' ? '腾讯 hf_XAU' : '');
        const spotMeta = [ld.xau_date ? `${escapeHtml(ld.xau_date)}` : '', spotSrcCn].filter(Boolean).join(' · ');
        let html =
          `<div class="inset-block u-margin-s3-0-s1 u-padding-s2-s3">
             <div class="muted u-type-xs u-text-transform-none u-letter-spacing-0">国际辅助 · 伦敦金现货 XAU/USD${spotMeta ? `（${spotMeta}）` : ''}</div>
             <div class="u-display-grid u-comparison-grid u-align-items-end u-gap-s2 u-margin-top-s2">
               <div><div class="muted u-type-xs">伦敦金现货 XAU/USD</div><div class="u-type-xl u-weight-700 u-white-space-nowrap">$${num(ld.xau_usd, 2)}<span class="u-type-xs u-ink-text-secondary">/oz</span></div></div>
               <div class="muted u-padding-bottom-s1" aria-hidden="true">→</div>
               <div><div class="muted u-type-xs">按当前汇率/价差回本</div><div class="u-type-xl u-weight-700 u-ink-data u-white-space-nowrap" style="--data-color:${fundBeColor}">$${num(fundBeXau, 2)}<span class="u-type-xs u-ink-text-secondary">/oz</span></div></div>
             </div>
             <div class="muted u-type-xs u-margin-top-s1 u-text-transform-none u-letter-spacing-0">
               ${fundBeTxt}${xchgStr}
               ${ld.xau_high != null && ld.xau_low != null ? ` · 日内 ${num(ld.xau_low, 0)}~${num(ld.xau_high, 0)}` : ''}
               · USDCNY ${num(ld.usdcny, 4)}
             </div>`;
        const historyLabel = ld.hist_summary || '伦敦金历史详情';
        if (ld.hist_advisory) {
          html += `<div class="gold-hist-bar u-margin-top-s1">`
            + `<button type="button" class="btn btn--ghost btn--sm gold-hist-trigger" data-popover-target="gold-hist-pop">${escapeHtml(historyLabel)}</button>`
            + `<div id="gold-hist-pop" hidden><div class="pop-title">${escapeHtml(historyLabel)}</div><div class="pop-line">${escapeHtml(ld.hist_advisory)}</div></div>`
            + `</div>`;
        } else if (ld.hist_summary) {
          html += `<div class="muted u-type-xs u-margin-top-s1 u-text-transform-none u-letter-spacing-0">${escapeHtml(historyLabel)}</div>`;
        }
        const cs = (ld.compare_series || []).filter(r => Array.isArray(r) && r[1] != null && r[2] != null);
        if (cs.length >= 2) {
          const W = 300, H = 56, P = 4;
          const all = cs.flatMap(r => [r[1], r[2]]);
          const lo = Math.min(...all), hi = Math.max(...all), rng = (hi - lo) || 1;
          const x = i => P + i * (W - 2 * P) / (cs.length - 1);
          const y = v => P + (H - 2 * P) * (1 - (v - lo) / rng);
          const lineF = cs.map((r, i) => `${x(i).toFixed(1)},${y(r[1]).toFixed(1)}`).join(' ');
          const lineL = cs.map((r, i) => `${x(i).toFixed(1)},${y(r[2]).toFixed(1)}`).join(' ');
          const fLast = cs[cs.length - 1][1], lLast = cs[cs.length - 1][2];
          const fColor = fLast >= 100 ? 'var(--positive)' : 'var(--negative)';
          html +=
            `<svg role="img" aria-label="伦敦金与基金的归一化走势" viewBox="0 0 ${W} ${H}" width="100%" height="${H}" preserveAspectRatio="none" class="u-margin-top-s2">
               <line x1="0" y1="${y(100).toFixed(1)}" x2="${W}" y2="${y(100).toFixed(1)}" stroke="var(--border-subtle)" stroke-width="0.8" stroke-dasharray="2 2"/>
               <polyline points="${lineL}" fill="none" stroke="var(--warning)" stroke-width="1.6"/>
               <polyline points="${lineF}" fill="none" stroke="${fColor}" stroke-width="1.6" stroke-dasharray="4 2"/>
             </svg>
             <div class="muted u-type-xs u-display-flex u-justify-content-space-between u-text-transform-none u-letter-spacing-0 u-margin-top-s1">
               <span class="u-ink-warning">伦敦金 ${lLast >= 100 ? '+' : ''}${num(lLast - 100, 1)}%</span>
               <span class="u-ink-data" style="--data-color:${fColor}">你的基金 ${fLast >= 100 ? '+' : ''}${num(fLast - 100, 1)}%</span>
               <span>起投=100</span>
             </div>`;
        }
        html += `</div>`;
        goldLondon.innerHTML = html;
      }
    }

    const hist = (g.nav_history || []).filter(p => Array.isArray(p) && p[1] != null);
    const sp = document.getElementById('gold-spark');
    if (hist.length >= 2) {
      const W = 300, H = 50, P = 4;
      const ys = hist.map(p => p[1]);
      const lo = Math.min(...ys), hi = Math.max(...ys), rng = (hi - lo) || 1;
      const x = i => P + i * (W - 2 * P) / (hist.length - 1);
      const y = v => P + (H - 2 * P) * (1 - (v - lo) / rng);
      const pts = hist.map((p, i) => `${x(i).toFixed(1)},${y(p[1]).toFixed(1)}`).join(' ');
      let startIdx = hist.findIndex(p => p[0] >= (g.start_date || ''));
      if (startIdx < 0) startIdx = 0;
      const startInWindow = !g.start_date || hist[0][0] <= g.start_date;
      const avg = g.avg_cost;
      const avgY = (avg >= lo && avg <= hi) ? y(avg) : null;
      const lastV = hist[hist.length - 1][1];
      const costColor = aboveWater ? 'var(--positive)' : 'var(--warning)';
      sp.innerHTML =
        `<svg role="img" aria-label="黄金基金净值走势" viewBox="0 0 ${W} ${H}" width="100%" height="${H}" preserveAspectRatio="none" class="u-margin-top-s1">
          ${avgY != null ? `<line x1="0" y1="${avgY.toFixed(1)}" x2="${W}" y2="${avgY.toFixed(1)}" stroke="${costColor}" stroke-width="1" stroke-dasharray="3 2" opacity="0.7"/>` : ''}
          <polyline points="${pts}" fill="none" stroke="var(--warning)" stroke-width="1.6"/>
          <circle cx="${x(startIdx).toFixed(1)}" cy="${y(hist[startIdx][1]).toFixed(1)}" r="2.6" fill="var(--accent)"/>
          <circle cx="${x(hist.length - 1).toFixed(1)}" cy="${y(lastV).toFixed(1)}" r="2.6" fill="${pnlColor}"/>
        </svg>
        <div class="muted u-type-xs u-display-flex u-justify-content-space-between u-text-transform-none u-letter-spacing-0">
          <span class="u-ink-accent">${startInWindow ? `${escapeHtml(hist[startIdx][0])} 起投` : `窗口自 ${escapeHtml(hist[0][0])}`} ${num(hist[startIdx][1], 3)}</span>
          <span class="u-ink-data" style="--data-color:${costColor}">成本线 ${num(avg, 3)}</span>
          <span>区间 ${num(lo, 3)}~${num(hi, 3)}</span>
        </div>`;
    } else { sp.innerHTML = ''; }

    const proj = g.projection || [];
    let projHtml = '';
    if (proj.length) {
      const projDir = g.avg_cost != null && proj[proj.length - 1].avg_cost >= g.avg_cost ? '上移、安全垫收窄' : '下移';
      const rows = proj.map(p => projectionRow(p, num(p.avg_cost, 3), aboveWater)).join('');
      projHtml =
        `<div class="muted u-type-xs u-margin-s1-0 u-text-transform-none u-letter-spacing-0">定投摊薄测算 · 成本线${projDir}（${proj.length} 档）</div>` +
        `<table class="u-type-sm u-border-collapse-collapse gold-proj-table" style="width:100%">` +
        `<tr class="muted u-type-xs"><th scope="col" class="u-padding-s1-s2 u-align-left u-weight-inherit">继续</th><th scope="col" class="u-padding-s1-s2 u-align-right u-weight-inherit">平均成本</th><th scope="col" class="u-padding-s1-s2 u-align-right u-weight-inherit">距成本线</th></tr>` +
        `${rows}</table>`;
    }
    const de = (ld && finiteNumber(ld.xau_usd) != null) ? ld.dca_equiv : null;
    let londonSimHtml = '';
    let isStaleDe = false;
    if (de && finiteNumber(de.avg_cost_usd_oz) != null) {
      const be = finiteNumber(de.breakeven_upside_pct);
      const pnl = finiteNumber(de.pnl_pct);
      const beColor = be == null ? 'var(--neutral)' : be > 0 ? 'var(--negative)' : 'var(--positive)';
      const dColor = pnl == null ? 'var(--neutral)' : pnl >= 0 ? 'var(--positive)' : 'var(--negative)';
      const dateNote = de.as_of ? `截至 ${escapeHtml(de.as_of)}` : '估值日期未记录';
      isStaleDe = de.stale === true;
      const estimateBlock = isStaleDe
        ? `<div role="status" class="u-margin-bottom-s2 u-padding-s2-s2 u-rounded u-outline u-ink-warning u-type-xs">此模拟口径已过期（${dateNote}，历史主源未刷新），与上方最新净值/现价非同一时点</div>`
        : ((de.stale === undefined || de.as_of) ? `<div class="muted u-type-xs">${dateNote}</div>` : '');
      londonSimHtml =
        `<div class="muted u-type-xs u-margin-s1-0 u-text-transform-none u-letter-spacing-0">模拟对照 · 若每个基金交易日直接买伦敦金</div>` +
        `${estimateBlock}` +
        `<div class="u-display-flex u-align-items-baseline u-gap-s2 u-flex-wrap-wrap u-margin-top-s1">` +
          `<span class="u-type-lg u-weight-700">${usd(de.avg_cost_usd_oz)}<span class="u-type-xs u-weight-600 u-ink-text-secondary">/oz</span></span>` +
          `<span class="u-type-sm u-weight-700 u-ink-text-secondary">${finiteNumber(de.avg_cost_cny_g) == null ? DASH : cny(de.avg_cost_cny_g, 2) + "/克"}</span>` +
        `</div>` +
        `<div class="muted u-type-xs u-margin-top-s1 u-text-transform-none u-letter-spacing-0">` +
          `模拟所用伦敦金现货 <b class="u-ink-text-primary">${finiteNumber(de.spot_usd_oz) == null ? DASH : usd(de.spot_usd_oz) + "/oz"}</b> · 回本需涨 <b class="u-ink-data" style="--data-color:${beColor}">${pct(be)}</b>` +
          `${de.principal_cny != null ? `· 模拟投入 ${cny(de.principal_cny)}${finiteNumber(de.days) == null ? '' : ` / ${withUnit(de.days, ' 次')}`}` : ''}` +
          `${de.current_value_cny != null ? `· 模拟现值 <b class="u-ink-data" style="--data-color:${dColor}">${cny(de.current_value_cny)}</b> (${pct(pnl)})` : ''}` +
        `</div>`;
      const lproj = (de.projection || []).filter(p => p && p.avg_cost_usd_oz != null);
      if (lproj.length) {
        const lDir = de.avg_cost_usd_oz != null && lproj[lproj.length - 1].avg_cost_usd_oz >= de.avg_cost_usd_oz ? '上移' : '下移';
        const deAbove = be != null && be <= 0;
        const lrows = lproj.map(p => projectionRow(p, usd(p.avg_cost_usd_oz, 0), deAbove)).join('');
        londonSimHtml +=
          `<div class="muted u-type-xs u-margin-s2-0-s1 u-text-transform-none u-letter-spacing-0">若金价/汇率不动、继续每日定投 → 持金成本 $/oz ${lDir}</div>` +
          `<table class="u-type-sm u-border-collapse-collapse gold-proj-table" style="width:100%">` +
          `<tr class="muted u-type-xs"><th scope="col" class="u-padding-s1-s2 u-align-left u-weight-inherit">继续</th><th scope="col" class="u-padding-s1-s2 u-align-right u-weight-inherit">均成本/oz</th><th scope="col" class="u-padding-s1-s2 u-align-right u-weight-inherit">距成本线</th></tr>` +
          `${lrows}</table>`;
      }
    }
    const goldProjEl = document.getElementById('gold-proj');
    if (goldProjEl) {
      if (projHtml && londonSimHtml) {
        const activeTab = (goldProjEl.dataset && goldProjEl.dataset.goldTab === 'london') ? 'london' : 'proj';
        goldProjEl.innerHTML =
          `<div class="gold-calc-bar">` +
            `<div class="seg seg--views" id="gold-calc-seg" role="group" aria-label="黄金定投测算切换">` +
              `<button type="button" class="seg-btn btn btn--ghost" data-gold-tab="proj" aria-pressed="${activeTab === 'proj'}">定投摊薄测算</button>` +
              `<button type="button" class="seg-btn btn btn--ghost" data-gold-tab="london" aria-pressed="${activeTab === 'london'}">伦敦金模拟对照${isStaleDe ? ' · 已过期' : ''}</button>` +
            `</div>` +
          `</div>` +
          `<div class="gold-calc-panel" id="gold-calc-proj" data-gold-panel="proj"${activeTab === 'proj' ? '' : ' hidden'}>${projHtml}</div>` +
          `<div class="gold-calc-panel" id="gold-calc-london" data-gold-panel="london"${activeTab === 'london' ? '' : ' hidden'}>${londonSimHtml}</div>`;
      } else if (projHtml) {
        if (goldProjEl.dataset) delete goldProjEl.dataset.goldTab;
        goldProjEl.innerHTML = `<div class="gold-calc-bar"><div class="gold-calc-panel" id="gold-calc-proj" data-gold-panel="proj">${projHtml}</div><div class="muted u-type-xs u-margin-top-s2">伦敦金模拟对照暂无数据</div></div>`;
      } else if (londonSimHtml) {
        if (goldProjEl.dataset) delete goldProjEl.dataset.goldTab;
        goldProjEl.innerHTML = `<div class="gold-calc-bar"><div class="gold-calc-panel" id="gold-calc-london" data-gold-panel="london">${londonSimHtml}</div><div class="muted u-type-xs u-margin-top-s2">定投摊薄测算暂无数据</div></div>`;
      } else {
        if (goldProjEl.dataset) delete goldProjEl.dataset.goldTab;
        goldProjEl.innerHTML = '';
      }
      if (goldProjEl.dataset && goldProjEl.dataset.segWired !== '1' && typeof goldProjEl.addEventListener === 'function') {
        goldProjEl.dataset.segWired = '1';
        const selectGoldTab = (tab, moveFocus) => {
          goldProjEl.dataset.goldTab = tab;
          goldProjEl.querySelectorAll('#gold-calc-seg button[data-gold-tab]').forEach(btn => {
            const on = btn.dataset.goldTab === tab;
            btn.setAttribute('aria-pressed', String(on));
            if (on && moveFocus) btn.focus();
          });
          goldProjEl.querySelectorAll('.gold-calc-panel[data-gold-panel]').forEach(panel => {
            panel.hidden = panel.dataset.goldPanel !== tab;
          });
        };
        goldProjEl.addEventListener('click', event => {
          const btn = event.target?.closest?.('#gold-calc-seg button[data-gold-tab]');
          if (btn) selectGoldTab(btn.dataset.goldTab || 'proj', false);
        });
        goldProjEl.addEventListener('keydown', event => {
          const btn = event.target?.closest?.('#gold-calc-seg button[data-gold-tab]');
          if (!btn || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
          const btns = [...goldProjEl.querySelectorAll('#gold-calc-seg button[data-gold-tab]')];
          const idx = btns.indexOf(btn);
          if (idx < 0 || btns.length < 2) return;
          event.preventDefault();
          const next = event.key === 'Home' ? 0
            : event.key === 'End' ? btns.length - 1
            : (idx + (event.key === 'ArrowRight' ? 1 : -1) + btns.length) % btns.length;
          selectGoldTab(btns[next].dataset.goldTab || 'proj', true);
        });
      }
    }

    const rt = g.realtime;
    const auto = (g.auto_added_days || 0) > 0
      ? ` · 自动累加 ${g.auto_added_days} 日(待对账，基线 ${g.reconciled_date || ''})`
      : (g.reconciled_date ? ` · 已对账 ${g.reconciled_date}` : '');
    document.getElementById('gold-asof').textContent =
      `净值 ${g.nav_date || ''}` +
      (rt ? ` · 实时估值 ${num(rt.est_nav, 4)} (${rt.est_change_pct >= 0 ? '+' : ''}${numText(rt.est_change_pct)}%) @ ${(rt.est_time || '').slice(11)}` : '') +
      auto;
  }

  function renderStatusBanner() {
    const txt = safe(DATA, "status_banner");
    const verdictNums = s => escapeHtml(s)
      .replace(/[+-]?\d+(?:\.\d+)?%/g, m => `<span class="sb-n">${m.replace("-", MINUS)}</span>`);
    const live = document.getElementById("status-banner");
    if (live && live.textContent !== (txt || "")) live.textContent = txt || "";
    const banner = document.getElementById("overview-status-banner");
    if (!banner) return;
    banner.classList.remove("is-pending");
    banner.classList.toggle("is-empty", !txt);
    const text = document.getElementById("overview-sb-text");
    text.innerHTML = verdictNums(txt || "");
    text.title = txt || "";
    const generated = safe(DATA, "status_banner_meta", "generated_at");
    const d = new Date(generated);
    document.getElementById("overview-sb-time").textContent = generated && !isNaN(d)
      ? d.toLocaleTimeString("en-GB", {
          hour: "2-digit", minute: "2-digit", timeZone: "Asia/Hong_Kong",
        }) + " HKT" : "";
  }
