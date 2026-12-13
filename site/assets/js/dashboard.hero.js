  // =========================================================
  // Render — orchestrates all sections
  // =========================================================
  // Watch Levels: render latest plan's watch_levels vs current price, color by proximity.
  // watch_levels keys are LLM-authored & free-form, so resolution is heuristic and
  // degrades gracefully (unmappable numeric → no distance; string → shown as condition).
  // Resolve + sort the latest plan's watch_levels into rows ordered by proximity
  // to firing (nearest numeric trigger first; condition-only rows last). Shared by
  // renderWatchLevels (full card) and renderTodayHighlights (Hero top strip).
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

  // A. Hero top "今日要点" triage strip — pure synthesis of the compiled
  // Overview projection. Answers "what should I look at today" in 5s.
  // 第四次迭代修正二（券商终端化）：状态/数值/档位一律徽章 chip（label+
  // value+delta 三段式，tone ok/warn/bad），同类一排、放不下折行，不做段落；
  // 能画的数据画微图（接近度计量条、异动零轴迷你柱），文字退为 caption。
  // 判词句本体由 CSS 压成一行 caption —— 成段 prose 在这张卡里没有位置。
  function moversHeadLabel(DATA, movers) {
    // The card said 今日异动 whatever the payload's age, and on a weekend those
    // are Friday's moves — as is Monday morning before the open. About a third
    // of the hours in a week the word 今日 is wrong.
    //
    // The catalyst block in this same card already refuses the browser's idea
    // of "today" and takes the date from `last_updated`; this is the same
    // refusal one row up. Both timestamps come out of the payload, so nothing
    // here depends on the viewer's clock or zone: `last_updated` is HKT
    // ("2026/09/05 04:03 HKT") and `generated_at` is the build's UTC instant.
    //
    // The stale label carries no date on purpose: `last_updated` is when the
    // desk wrote, not which session the numbers are from, and the list mixes
    // both legs. What the reader needs is that these are not today's, and that
    // is what it says. The heading cannot say 今日 for two legs on two
    // sessions even when the artifact is fresh (#3421).
    //
    // Compare the row's own session with the generation's HKT day. The old
    // 20-hour rule compared `generated_at` with `last_updated` — both stamps of
    // this same artifact — so it could only fire when the artifact itself was
    // old, never when the single session was yesterday (weekend, Monday
    // morning, every 05:40 generation).
    const sessions = [...new Set((movers || [])
      .map(x => x && x.session).filter(Boolean))];
    if (sessions.length > 1) return "异动 · 最近收盘";
    const generated = new Date(safe(DATA, "generated_at") || "");
    if (sessions.length === 1 && !isNaN(generated)) {
      return sessions[0] === dhHktDay(generated) ? "今日异动" : "异动 · 最近收盘";
    }
    // A projection predating per-row sessions has nothing to compare but its
    // own two stamps; keep the old artifact-age rule as the fallback so an
    // un-sessioned weekend payload still does not claim 今日.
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
      `<span class="hl-chip tone-${tone}"${title ? ` title="${escapeHtml(title)}"` : ""}><span class="hl-k">${k}</span>`
      + (v ? `<span class="hl-v">${v}</span>` : "")
      + (d ? `<span class="hl-d">${d}</span>` : "")
      + (meterPct == null ? ""
        : `<span class="hl-meter" aria-hidden="true"><i style="width:${meterPct.toFixed(1)}%"></i></span>`)
      + `</span>`;

    // 0. Regime — the day's default stance (same risk_on/neutral/risk_off the brief acts on)
    const rg = safe(DATA, "regime");
    if (rg && rg.label) {
      const map = { risk_on:  { tone:"ok",   stance:"默认持有" },
                    neutral:  { tone:"flat", stance:"按 frame 常规" },
                    risk_off: { tone:"bad",  stance:"防御·先减杠杆" } };
      const r = map[rg.label] || map.neutral;
      chips.push(chip(r.tone, "Regime",
        escapeHtml(rg.label.replace("_", " ")), escapeHtml(r.stance)));
    }

    // What changed since the previous decision set. Counts are dynamic and come
    // from the canonical delta payload; no live number is baked into static copy.
    const dd = decisionDeltaSummary();
    const changedN = dd.changed_count || 0;
    const newN = dd.new_count || 0;
    const triggeredN = dd.triggered_count || 0;
    if (dd.has_material_change || changedN || newN || triggeredN) {
      chips.push(chip(triggeredN ? "bad" : changedN || newN ? "warn" : "ok",
        "决策变化·新/改/触", `${newN}/${changedN}/${triggeredN}`));
    }

    // The add-side answer is a direct input to today's verdict, not another
    // scorecard. Keep the one nearest name on the deck; the full evidence-family
    // and entry-shape tables stay on Plan. The reason remains in title/full DOM
    // text when the narrow chip ellipsizes it.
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
          ? `${escapeHtml(closest.ticker)} 距 20 日高 ${fmtPct(Number(pct), 1)}`
          : (add.why_no_candidate ? escapeHtml(add.why_no_candidate) : "");
        const value = candidateN ? `候选 ${candidateN}` : rejectN ? `挡住 ${rejectN}`
          : add.cold_start && !waitN ? "冷启动" : `等 ${waitN}`;
        chips.push(chip(candidateN ? "ok" : rejectN ? "bad" : "warn", "加仓面",
          value, nearText, null, add.why_no_candidate || closest.needs || ""));
      }
    }

    // 1. Nearest-to-firing trigger (from the shared watch-level resolver)。
    // 接近度画成计量条：|dist| 归一到 0~10%（10% 外一律读作「远」），条只答
    // 「多近」，精确距离仍在 delta 文本；轨宽写死在 CSS，不随数据变。
    const near = (computeWatchRows().rows || []).find(r => r.ad != null);
    if (near) {
      // A guard already crossed sorts first and reads as fired however far past (#2195).
      const fire = near.fired || near.ad < 2;
      const meter = near.fired ? 100 : Math.max(0, Math.min(100, 100 - near.ad * 10));
      const fmtVal = (v) => near.isPct ? fmtPct(v, 1) : fmtMoney(v, near.ccy);
      const distTxt = near.isPct ? `${near.dist >= 0 ? "+" : ""}${fixed(near.dist, 1)}pp` : fmtPct(near.dist, 1);
      chips.push(chip(fire ? "bad" : near.ad < 5 ? "warn" : "flat",
        `${escapeHtml(near.who)}·${escapeHtml(near.label)}`,
        fmtVal(near.val),
        `现 ${fmtVal(near.cur)} ${distTxt}${near.fired ? " 已触发" : ""}${fire ? " ⚠" : ""}`,
        meter));
    }

    // 2. Movers today (today_movers is pre-sorted by |pct| desc)：不另设
    //    「最大波动」chip —— top3 本来就画成零轴柱（图为主），首格即最大，
    //    同一个数说两遍是把首屏读成对账单。
    const movers = (safe(DATA, "today_movers") || []).slice(0, 3);

    // 3. 异常不在这里出 chip：下面 overview-strip 的「异常」格印的是同一条
    //    （实测两处都是「6 · SPCH weight 79.6% + pnl -31.0%」），而那格还多
    //    一个 high 计数。同一个数在首屏出现两次就是 kcn 说的「和下面重复」。

    // 4. Catalyst dated today
    const cat = safe(DATA, "catalysts") || {};
    // last_updated is HKT-local with slashes ("2026/05/29 12:00 HKT"); catalyst
    // dates use dashes — normalize separators so the match doesn't silently miss.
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

    // 30d Brier is the card's scorecard rather than a cause of today's call,
    // so it yields the fifth (last) slot when all five live decision inputs are
    // present. On ordinary days it remains visible exactly as before.
    const dm = safe(DATA, "decision_metrics") || {};
    if (dm.brier != null) {
      // Same sample rule as the Reflect calibration badge (#2233): the count is
      // `calibration.active.n`, under 8 is weak, and a missing n is unknown —
      // a score on two episodes is not a green one (#2541).
      const brierN = safe(dm, "calibration", "active", "n");
      const thin = brierN == null || brierN < 8;
      const sample = brierN == null ? "样本量未知" : `n=${brierN}${thin ? " 样本少" : ""}`;
      const baseline = dm.brier_baseline_loo == null ? "" : `基线 ${fixed(Number(dm.brier_baseline_loo), 3)}`;
      chips.push(chip(thin ? "flat" : dm.brier_beats_baseline ? "ok" : "warn", "Brier·30d",
        fixed(Number(dm.brier), 3), [baseline, sample].filter(Boolean).join(" · ")));
    }

    if (!chips.length && !movers.length) {
      el.style.display = "";
      el.replaceChildren();
      if (mvEl) mvEl.replaceChildren();
      return;
    }
    el.style.display = "";
    // The verdict column is intentionally compact. Movers/anomalies have their
    // own linked strip below and catalysts live in Signals, so the first three
    // decision-driving changes are the overview payload.
    // No icon slot: the old 7px status dot read as AI-flavoured (kcn: 彩色圆点
    // = AI 味). Row semantics live in position, weight and — for true alerts —
    // the red text colour, never in a coloured dot.
    // 异动条（第八次迭代把竖柱转成横条）：竖柱在 1144px 宽的牌上是三根
    // 14px 的孤棍，宽度全是空的；横条一行一只（ticker | 零轴分叉条 | pct），
    // 窄盒宽盒都填得满，且 ticker/pct 回到同一行而不是柱下 caption。
    // 条长 = |pct| 归一后取半幅的 92%，写百分比 —— 构图随盒子变、不随数据变。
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
    // chip 与异动条各自落到自己的挂载点：≥1024 时它们是牌上左右两栏，
    // 窄档回到上下两带（版式全在 CSS，渲染端不判断宽度）。
    el.innerHTML = chips.slice(0, 5).join("");
    if (mvEl) mvEl.innerHTML = moversRow;
  }

  // Desk rail KPIs come straight from DATA so deep-linked/non-active panels never
  // have to render just to replace a rail dash. Formatting matches their canonical
  // cells, and the entire read/compute phase finishes before the DOM write phase.
  function syncDeskRail() {
    const us = safe(DATA, "totals", "us") || {};
    const hk = safe(DATA, "totals", "hk") || {};
    const fx = safe(DATA, "fx", "usdhkd");
    const metrics = safe(DATA, "decision_metrics") || {};
    const activeExec = safe(metrics, "execution_by_kind", "active") || {};
    const totalUsd = fx && us.value_usd != null && hk.value_hkd != null
      ? us.value_usd + hk.value_hkd / fx : null;
    // Same sample rule as the first-paint chip (#2555): the score never stands
    // without `calibration.active.n`, on any panel the rail rides along (#2561).
    const brierN = safe(metrics, "calibration", "active", "n");
    const brierSample = brierN == null ? "样本量未知" : `n=${brierN}${brierN < 8 ? " 样本少" : ""}`;
    const brierText = metrics.brier == null ? DASH : `${fixed(metrics.brier, 3)} · ${brierSample}`;
    const values = [
      ["dr-book", fmtMoney(totalUsd, "USD"), ""],
      ["dr-pnl-us", fmtMoney(us.today_change_usd, "USD"), pnlClass(us.today_change_usd)],
      ["dr-pnl-hk", fmtMoney(hk.today_change_hkd, "HKD"), pnlClass(hk.today_change_hkd)],
      ["dr-followed", activeExec.rate == null ? DASH : fixed(activeExec.rate * 100, 1) + "%", "neutral"],
      ["dr-grade", brierText, ""],
    ];
    // Values and semantic classes are computed first, then committed together.
    // The old mirror alternated writes with getComputedStyle() five times, forcing
    // layout after the entire dashboard had just been mutated.
    values.forEach(([id, text, cls]) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.textContent = text;
      el.className = "dr-v" + (cls ? " " + cls : "");
    });
    ["us", "hk"].forEach(leg => {
      const label = document.getElementById("dr-session-" + leg);
      const session = safe(DATA, "delta", leg, "session_date");
      if (label) label.textContent = `Session · ${leg.toUpperCase()} ${session || "日期未核实"}`;
    });
    const compact = document.getElementById("dr-compact");
    if (compact) {
      // One span per reading: a narrow rail drops whole readings off the end
      // of its single line instead of cutting a figure in half.
      const readings = [`持仓市值 ${values[0][1]}`, `US ${values[1][1]}`, `HK ${values[2][1]}`,
        `Followed ${values[3][1]}`, `Brier ${values[4][1]}`];
      compact.replaceChildren(...readings.flatMap((text, i) => {
        const seg = document.createElement("span");
        seg.className = "dr-seg";
        seg.textContent = i ? "· " + text : text;
        return i ? [" ", seg] : [seg];
      }));
      compact.title = compact.textContent;
    }
  }

  // 「今日异动」那格在第七次迭代随 DOM 一起删了：它只印首位异动一个数，
  // 而判定牌的零轴柱印的是同一份 today_movers 的 top3。这里只剩异常两格。
  function renderOverviewSummaries() {
    const anomalyCount = document.getElementById("overview-anomaly-count");
    const anomalySummary = document.getElementById("overview-anomaly-summary");
    const anomalies = safe(DATA, "anomalies") || [];
    if (anomalyCount) {
      anomalyCount.textContent = String(anomalies.length);
      anomalyCount.className = "overview-anomaly-count " +
        (anomalies.some(a => a.severity === "high") ? "neg" : anomalies.length ? "warn-text" : "pos");
    }
    if (anomalySummary) {
      const highN = anomalies.filter(a => a.severity === "high").length;
      const top = anomalies.find(a => a.severity === "high") || anomalies[0];
      anomalySummary.textContent = !anomalies.length
        ? "No anomalies detected."
        : `${highN} high · ${top?.ticker || DASH} ${top?.detail || ""}`;
    }
  }

  // Hero owns the only renderer registry that is present on the critical path.
  // Detail renderers register after their deferred script loads; keeping the
  // registry mutable avoids parsing 100KB+ of functions that Overview cannot call.
  const TAB_RENDERERS = {
    hero: [
      renderCommandDeck, renderDataHealth, renderSearchVisibility, renderRiskGuardrail,
      renderOverviewSummaries, renderMarketSnapshot, renderTodayHighlights,
      renderGoldDca, setupVerdictDeck,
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
    if (panel) panel.querySelectorAll(".card.is-pending").forEach(card =>
      card.classList.remove("is-pending"));
  }

  // Overview is the only runtime on the startup path. Its eight independent
  // projections used to land in one multi-second mobile task; yield between
  // them so the browser can paint and accept input while preserving the exact
  // same final DOM. Detail activations stay synchronous after an explicit tab
  // choice, where one atomic update is preferable to a partially refreshed tab.
  function renderLandingTab(t, version, done) {
    if (t !== "hero" || !hasTabRenderer(t)) {
      renderTab(t, version);
      done();
      return;
    }
    const renderers = TAB_RENDERERS[t];
    let index = 0;
    const step = () => {
      if (version !== RENDER_VERSION) return;
      if (currentTab() !== t) {
        done();
        return;
      }
      renderers[index++]();
      if (index < renderers.length) {
        setTimeout(step, 0);
        return;
      }
      _tabRenderVersion.set(t, version);
      const panel = document.querySelector(`.panel[data-panel="${t}"]`);
      if (panel) panel.querySelectorAll(".card.is-pending").forEach(card =>
        card.classList.remove("is-pending"));
      done();
    };
    step();
  }

  function refreshTab(t) {
    if (!DATA || !hasTabRenderer(t) || currentTab() !== t) return;
    TAB_RENDERERS[t].forEach(fn => fn());
    _tabRenderVersion.set(t, RENDER_VERSION);
    const panel = document.querySelector(`.panel[data-panel="${t}"]`);
    if (panel) panel.querySelectorAll(".card.is-pending").forEach(card =>
      card.classList.remove("is-pending"));
    if (currentTab() === t) ensureTabCharts(t);
  }

  function render() {
    if (!DATA) return;
    const version = ++RENDER_VERSION;
    const activeTab = currentTab();
    renderHeader();
    renderStatusBanner();
    syncDeskRail();
    renderLandingTab(activeTab, version, () => {
      renderBuildStatus();
      syncDeskRail();
      ensureVisibleCharts();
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

  // 投递读数是否整块抄自上一代：`build_status.previous_payload.preserved` 点了
  // `workflow_outcomes`。返回那一代折叠时刻的 HKT 文本（读不到则「时刻未知」），否则 ""。
  function workflowOutcomesCopied(wf) {
    const preserved = safe(DATA, "build_status", "previous_payload", "preserved");
    if (!Array.isArray(preserved) || !preserved.includes("workflow_outcomes")) return "";
    const at = new Date(safe(wf, "generated_at") || "");
    return isNaN(at) ? "时刻未知" : at.toLocaleString("zh-CN", {
      month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
      hour12: false, timeZone: "Asia/Hong_Kong",
    }) + " HKT";
  }

  // ── A2 系统健康卡（页脚）──
  // 数据新鲜度 + 体检结论（A1）的被动展示。不推送（遵 feedback_no_individual_cron_alerts），
  // 让 stale / 体检异常一眼可见。绿=全新鲜且体检过；黄=有 stale 或 WARN；红=体检 ERROR。
  function renderBuildStatus() {
    const el = document.getElementById('build-status');
    if (!el) return;
    const bs = safe(DATA, 'build_status');
    if (!bs) { el.style.display = 'none'; return; }
    const wf = safe(DATA, 'workflow_outcomes') || {};
    const wfCounts = wf.counts || {};
    const degradations = wf.degradations || [];
    // 台账是终身保留、按条数轮换的事故史；页脚这一位只数窗口内（wf.window_hours，
    // 与成品同窗）最后发生过的那几条，否则 5~26 天前的旧行会把黄点亮死（#2058）。
    // 窗口读不到就不参与判色，只留在 tooltip 里。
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
      dot = 'bad'; label = `成品流程 ${wfCounts.failed} FAILED`;
    }
    else if (ig.error_count > 0) { dot = 'bad'; label = `体检 ${ig.error_count} ERROR`; }
    else if (stale.length || ig.warn_count > 0 || recovered || artifactOnly || degradationCount) {
      dot = 'warn';
      const bits = [];
      if (stale.length) bits.push(`${stale.length} 文件 stale`);
      if (ig.warn_count > 0) bits.push(`体检 ${ig.warn_count} WARN`);
      if (recovered) bits.push(`${recovered} 成品恢复/降级`);
      if (artifactOnly) bits.push(`${artifactOnly} 仅产物未确认投递`);
      if (degradationCount) bits.push(`${degWinH}h 内 ${degradationUnknown ? "至少 " : ""}${degradationCount} 次降级记录${degradationUnknown ? "（旧历史不完整）" : ""}`);
      label = bits.join(' · ');
    } else { dot = 'ok'; label = '数据健康 · 体检通过'; }
    const wfCopied = workflowOutcomesCopied(wf);
    if (wfCopied) {
      if (dot === 'ok') { dot = 'warn'; label = `成品读数来自上一次发布（${wfCopied}）`; }
      else label += ` · 成品读数来自上一次发布（${wfCopied}）`;
    }
    if (wf.raw_error_but_product_usable) {
      label += ` · ${wf.raw_error_but_product_usable} 执行红/成品可用`;
    }
    // tooltip：逐文件年龄 + 体检 top + 每市场时点
    const lines = [];
    (bs.files || []).forEach(f => {
      if (!f.present) lines.push(`✗ ${f.name} 缺失`);
      else if (f.freshness_mode === 'scheduled_fire') {
        const deadline = f.deadline_at
          ? new Date(f.deadline_at).toLocaleString('zh-CN', {
              month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
              hour12: false, timeZone: 'Asia/Hong_Kong',
            })
          : '未知';
        lines.push(`${f.stale ? '⚠' : '·'} ${f.name}  ${f.age_hours}h · 应于 ${deadline} HKT 前刷新`);
      }
      else lines.push(`${f.stale ? '⚠' : '·'} ${f.name}  ${f.age_hours}h / SLA ${f.sla_hours}h`);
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
      lines.push(`流程 ${r.job} ${slot}: 执行=${raw} / 成品=${final}${readabilityDetail}`);
    });
    const gen = bs.generated_at ? bs.generated_at.replace('T', ' ').slice(0, 16) : '';
    el.innerHTML = `<span class="bs-dot" data-tone="${dot}" aria-hidden="true"></span> <span class="bs-label">${label}</span>` +
      `<span class="bs-gen">构建 ${gen}</span>`;
    el.title = lines.join('\n');
  }

  function renderHeader() {
    // Header age label is owned by loadData() / _updateAgeLabel — they keep it
    // synced with the relative-time formatter even between refreshes. Calling
    // _updateAgeLabel here just covers the first render before LAST_LOADED_AT is set.
    _updateAgeLabel();
  }

  // Display order for the Market Snapshot card.
  const MARKET_INDICES = ["SPX", "NDX", "DJI", "HSI", "HSTECH"];

  // Which session an index quote belongs to, and whether that is behind the
  // market's newest close, is decided by the publisher against the trading
  // calendar (`session` / `stale`). The page does not count calendar days from
  // its own clock: that painted Friday's close as stale every weekend.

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
      // Each cell names its own session: the five indices routinely span two
      // closes, and one max-date as-of makes 11-11 closes look like 11-12 (#3422).
      const sess = (typeof r.session === "string" && /^\d{4}-\d{2}-\d{2}$/.test(r.session))
        ? [r.session.slice(5), r.intraday === true ? "盘中" : r.intraday === false ? "收盘" : ""]
            .filter(Boolean).join(" ") : "";
      return `
        <div class="market-cell ${stale ? "stale" : ""}" title="${escapeHtml(source)}">
          <div class="lbl">${escapeHtml(r.is_etf_proxy || k)}</div>
          <div class="val">${priceTxt}</div>
          <div class="pct ${cls}">${pctTxt}</div>
          <div class="src">${escapeHtml(sourceLabel)}</div>
          ${sess ? `<div class="sess">${escapeHtml(sess)}</div>` : ""}
        </div>`;
    });
    grid.innerHTML = cells.length ? cells.join("") : `<div class="empty-state">No index data.</div>`;

    // As-of line: a range when the cells span two sessions, not the newest one
    // applied to all five (#3422).
    const sessions = [...new Set(MARKET_INDICES
      .map(k => idx[k] && idx[k].session)
      .filter(s => typeof s === "string" && /^\d{4}-\d{2}-\d{2}$/.test(s)))].sort();
    if (sessions.length && asof) {
      asof.textContent = sessions.length > 1
        ? `(行情 ${sessions[0].slice(5)} ~ ${sessions[sessions.length - 1].slice(5)})`
        : `(行情 ${sessions[0].slice(5)})`;
    }

    // RS: each leg's today_pct vs its index quote or ETF proxy.
    if (rsRow) {
      const delta = safe(DATA, "delta") || {};
      const parts = [["us", "SPX"], ["hk", "HSI"]].map(([leg, key]) => {
        const session = deltaSession(delta, leg);
        const quote = idx[key];
        const benchmark = quote?.change_pct;
        const label = escapeHtml(quote?.is_etf_proxy || key);
        const prefix = `${leg.toUpperCase()} 组合 ${session.text}（${session.date}） vs ${label} ${fmtPct(benchmark)}`;
        if (!Number.isFinite(session.value) || !Number.isFinite(benchmark)) return prefix;
        const rs = session.value - benchmark;
        return `${prefix} → <b class="${rs >= 0 ? "pos" : "neg"}">${rs > 0 ? "+" : ""}${fixed(rs, 2)}pp</b>`;
      });
      rsRow.innerHTML = "RS: " + parts.join(" · ");
    }
  }

  // 数据面的中文名。build_status.files[] 给的是机器文件名，读者不该被要求认识
  // peer_residual.json。未登记的新文件回落到去掉后缀的原名，不留空也不报错。(#876)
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
    "t0_setups.json": "T+0 牌面",
    "t0_setup_review.json": "牌面背书",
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

  // 首屏指挥台的带正号写法；负号的位置由 fmtMoney 一处决定（−$1,361）。
  function heroMoney(v, ccy) {
    if (v == null || !isFinite(v)) return DASH;
    return (v > 0 ? "+" : "") + fmtMoney(v, ccy);
  }

  // 首屏指挥台：一个主数 + 一条统计轨，取代 book / today / discipline 三张卡。(#874)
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
    // totals.pnl 是「浮动」——市值减成本，没算落袋的部分。把它当「总盈亏」摆首屏
    // 是错的口径：总盈亏 = 已实现 + 浮动，和 Reflect 的总回报率分子同源。
    const unrealUsd = eq(us.pnl_usd, hk.pnl_hkd);
    // 首屏第一帧吃的是精简的 overview.json，里面没有 realized_vs_unrealized；
    // totals 两份 payload 都有，所以优先 rv、缺了就从 totals 现算，不留破折号。
    const realUsd = has(safe(rv, "combined_usd", "realized"))
      ? safe(rv, "combined_usd", "realized")
      : eq(us.realized_usd, hk.realized_hkd);
    const totalUsd = (has(realUsd) && has(unrealUsd)) ? realUsd + unrealUsd : unrealUsd;
    const bookUsd = eq(us.value_usd, hk.value_hkd);
    const todayUsd = eq(us.today_change_usd, hk.today_change_hkd);
    // 今日百分比只读 payload 的 delta：它带场次闸（旧场次留空）和「市值 + 现金」
    // 分母。这一行以前自己拿持仓市值当分母、也不看场次，和 Delta 卡、desk rail
    // 对同一腿给出三个答案（#2632）。金额仍走 totals。
    const legDelta = { us: safe(DATA, "delta", "us") || {}, hk: safe(DATA, "delta", "hk") || {} };
    const usTodayPct = has(legDelta.us.today_pct) ? legDelta.us.today_pct : null;
    const hkTodayPct = has(legDelta.hk.today_pct) ? legDelta.hk.today_pct : null;
    // Both legs carrying a percentage is not the same as both percentages
    // being today's: on a weekend or before the first open, the snapshot is
    // still the previous session. `session_date` is on the same leg object, so
    // require it to match the generation's HKT day before the kicker says 今日.
    const generatedAt = new Date(safe(DATA, "generated_at") || "");
    const generatedHktDay = !isNaN(generatedAt) ? dhHktDay(generatedAt) : "";
    const legIsToday = d => !generatedHktDay || d.session_date === generatedHktDay;
    const bothPct = usTodayPct != null && hkTodayPct != null;
    const bothToday = bothPct && legIsToday(legDelta.us) && legIsToday(legDelta.hk);
    const assetsUsd = eq((us.value_usd || 0) + (us.cash_usd || 0), (hk.value_hkd || 0) + (hk.cash_hkd || 0));
    const todayPct = (bothPct && has(assetsUsd) && has(todayUsd) && (assetsUsd - todayUsd) > 0)
      ? todayUsd / (assetsUsd - todayUsd) * 100 : null;

    pnlEl.textContent = heroMoney(totalUsd, "USD");
    pnlEl.className = "hero-deck-pnl " + pnlClass(totalUsd);
    // 首屏只回答三件事：赚亏多少、其中落袋多少、今天涨没涨。账面与 FX 降到
    // 下面那条安静行 —— 原来它们挤在同一行，1440 宽下必折行，折行是首屏最
    // 显眼的「乱」。(#879)
    // 三段各自成一个 span：CSS 让段内 nowrap、段间可折行。原来整行是
    // `nowrap + text-overflow: ellipsis`，390px 上稳定截在「今日 +$807.18…」，
    // 今日涨跌幅从来没显示过 —— 首屏截掉一个数字就是丢信息，不是排版取舍。
    // 「今日」从这里拿掉：它在下面统计轨里有自己的一格，而且那一格还带 14 天
    // 的每日柱。同一个数在一屏里出现两次不是信息更全，是把首屏读成一张对账单
    // （kcn 2026-08-24：「下面其实和中间数字信息重复」）。副行只留主数拆不出来
    // 的那一半：落袋 vs 浮动。
    subEl.innerHTML =
      `<span class="hds-seg">已实现 <b class="${pnlClass(realUsd)}">${heroMoney(realUsd, "USD")}</b></span>`
      + `<span class="hds-sep">·</span>`
      + `<span class="hds-seg">浮动 <b class="${pnlClass(unrealUsd)}">${heroMoney(unrealUsd, "USD")}</b></span>`;

    const fxEl = document.getElementById("fx-rate-usd");
    if (fxEl) {
      if (fx) {
        const at = fxMeta.fetched_at ? new Date(fxMeta.fetched_at) : null;
        // The page's other clocks say HKT; a bare UTC "Z" here read as local
        // time and hid that the rate was fetched at 08:03 HKT (#3365).
        const stamp = at && !isNaN(at) ? at.toLocaleString("zh-CN", {
          year: "numeric", month: "2-digit", day: "2-digit",
          hour: "2-digit", minute: "2-digit", hour12: false,
          timeZone: "Asia/Hong_Kong",
        }) + " HKT" : "";
        // 逐段包 span：整行以前是一个 textContent，浏览器于是在任何空格处
        // 断行 —— 1200 档实测把时间戳劈成「2026-」+「08-24 00:03Z」，一个
        // 值被折成两半。段内 nowrap、段间可断，和上面那行副行同一套规矩。
        // 账面总额也拿掉了：它逐字等于统计轨里美股 + 港股两格之和（换算后），
        // 首屏因此有两处在说同一笔钱。这一行退回它本来的职责——出处：汇率、
        // 汇率来源、取数时刻。
        const segs = [`USDHKD ${fmtNum(fx, 4)}`];
        if (fxMeta.source) segs.push(String(fxMeta.source));
        if (stamp) segs.push(stamp);
        // 缓存过了容忍期（fx.STALE_READ_HOURS）还在用：照用、但写明降级，
        // 不再和新鲜汇率长得一样（#1781）。
        if (fxMeta.stale) segs.push(`⚠ 缓存 ${Math.round(fxMeta.age_hours)}h 未刷新`);
        // 分隔点跟着前一段走、断行机会交给 <wbr>：否则折行会落在分隔点之前，
        // 第二行以「· 」开头，读起来像少了个词。
        fxEl.innerHTML = segs
          .map((t, i) => `<span>${escapeHtml(t)}${i < segs.length - 1 ? " · " : ""}</span>`
            + (i < segs.length - 1 ? "<wbr>" : ""))
          .join("");
      } else {
        fxEl.textContent = "FX unavailable";
      }
      fxEl.title = fxMeta.warning || "";
    }

    // 分市场的今日涨跌幅：原来的 Today's P&L 卡有这两个数，合并后不能丢
    const ae = safe(m, "execution_by_kind", "active") || {};
    // 一格一次视觉起停：值和「它自己的变化」并成一行，限定语进标签，
    // 只有真正额外的信息（样本量、基线）才留副行。信息一条不少。(#879)
    const cell = (k, v, s, cls) =>
      `<div class="hero-rail-cell"><div class="hero-rail-k">${k}</div>`
      + `<div class="hero-rail-v ${cls || ""}">${v}</div>`
      + (s ? `<div class="hero-rail-s">${s}</div>` : "") + `</div>`;
    const withDelta = (v, delta, cls) =>
      `${v} <span class="hero-rail-d ${cls || ""}">${delta}</span>`;

    // 比例条：玻璃凹槽 + 受光的填充。条本身不带涨跌色 —— 它答的是「这笔钱有
    // 多大一块」，不是赚还是亏，上涨跌色会把两个问题搅在一起。
    const railMeter = (pct, caption) => {
      const w = (pct == null || !isFinite(pct)) ? null : Math.max(0, Math.min(100, pct));
      return `<div class="rc-meter" aria-hidden="true">`
        + (w == null ? "" : `<i style="width:${w.toFixed(1)}%"></i>`)
        + `</div><div class="rc-cap">${caption}</div>`;
    };

    // 近 n 个交易日的每日盈亏柱。数据源就是 spark 那条序列的一阶差分 ——
    // 同源同算法，不另开一条口径（首屏两处画同一件事却对不上，是这块面板
    // 反复出过的问题）。
    const dailyBars = (n) => {
      const pts = heroProfitSeries();
      if (pts.length < 3) return `<div class="rc-bars" aria-hidden="true"></div>`;
      const d = [];
      for (let i = Math.max(1, pts.length - n); i < pts.length; i++) {
        d.push({ date: pts[i].date, v: pts[i].v - pts[i - 1].v });
      }
      const maxAbs = Math.max(...d.map(x => Math.abs(x.v)), 1);
      const w = 100 / d.length;
      const bars = d.map((x, i) => {
        const h = Math.max(4, Math.abs(x.v) / maxAbs * 46);
        const cls = x.v > 0 ? "up" : x.v < 0 ? "down" : "flat";
        const pos = x.v >= 0 ? `bottom:50%` : `top:50%`;
        // 槽位中心对齐：(i+0.5)/n 让每根柱落在自己槽位的正中，首末柱两侧
        // 各留半个槽位。此前用 i/n 对齐，第一根柱的中心正好压在容器左缘，
        // 9px 柱的一半（4.5px）被推出容器外 —— 疏密随宽度变、粗细不变
        // 的规矩不动，动的只是柱在槽内的落点。
        return `<i class="${cls}" style="--i:${i};left:${((i + 0.5) * w).toFixed(2)}%;`
          + `width:${Math.max(1.2, w * 0.58).toFixed(2)}%;${pos};height:${h.toFixed(1)}%"></i>`;
      }).join("");
      const up = d.filter(x => x.v > 0).length;
      return `<div class="rc-bars" role="img" aria-label="`
        + `近 ${d.length} 个交易日每日盈亏：${up} 天为正、${d.length - up} 天为负">`
        + `${bars}</div><div class="rc-cap">近 ${d.length} 日 · ${up} 涨 ${d.length - up} 跌</div>`;
    };
    // 统计轨四格，每格自带一件图形：
    //   · 美股 / 港股 —— 值 + 占账面比例条（比例是形状问题，不是数字问题）
    //   · 距峰值 —— 峰→现回撤 + 自最低收复量表（同一序列的第三个参照点）
    //   · 遵守率 30d —— 值 + 量表条
    // 今日搬进了自己那一行（上面），自评 Brier 挪出首屏（Reflect 的 Brier 卡、
    // 决策带 KPI、Plan 三处都在，首屏这格是全站第四份）。
    const shareUs = (has(us.value_usd) && has(bookUsd) && bookUsd > 0)
      ? us.value_usd / bookUsd * 100 : null;
    const shareHk = (has(hk.value_hkd) && has(bookUsd) && fx && bookUsd > 0)
      ? (hk.value_hkd / fx) / bookUsd * 100 : null;
    // 距峰值：与 spark/柱图同一条序列上的「峰 → 现」。主数答「比起投点」，
    // 今日行答「比昨天」，这一格答「比这一轮最高点」—— 三个参照点互相不可
    // 推导，少了它，「这轮回撤收复了多少」在首屏没有答案（风控页那套回撤
    // 闸问的是同一个问题）。量表是自最低点的收复进度，说明行给峰值本身。
    const ptsAll = heroProfitSeries();
    let peakCell = null;
    if (ptsAll.length >= 3) {
      let hi = -Infinity, hiAt = "", lo = Infinity;
      ptsAll.forEach(p => {
        if (p.v > hi) { hi = p.v; hiAt = p.date; }
        if (p.v < lo) lo = p.v;
      });
      const nowV = ptsAll[ptsAll.length - 1].v;
      const dd = nowV - hi;
      const span = hi - lo;
      const recov = span > 0 ? Math.max(0, Math.min(100, (nowV - lo) / span * 100)) : null;
      peakCell = cell("距峰值",
        `<span class="${pnlClass(dd)}">${heroMoney(dd, "USD")}</span>`,
        railMeter(recov, `峰值 ${heroMoney(hi, "USD")} · ${String(hiAt || "").slice(5)}`));
    }
    railEl.innerHTML = [
      cell("美股", withDelta(fmtMoney(us.value_usd, "USD"),
        `${heroMoney(us.pnl_usd, "USD")} · ${fmtPct(us.pnl_pct)}`, pnlClass(us.pnl_usd)),
        railMeter(shareUs, `占账面 ${shareUs == null ? DASH : fixed(shareUs) + "%"}`)),
      cell("港股", withDelta(fmtMoney(hk.value_hkd, "HKD"),
        `${heroMoney(hk.pnl_hkd, "HKD")} · ${fmtPct(hk.pnl_pct)}`, pnlClass(hk.pnl_hkd)),
        railMeter(shareHk, `占账面 ${shareHk == null ? DASH : fixed(shareHk) + "%"}`)),
      peakCell,
      cell("遵守率 30d", ae.rate == null ? DASH : fixed(ae.rate * 100, 1) + "%",
        // stranded = 核验窗口关闭时仍没有答案的 call，永远不会结算。只报 known
        // 会高估这个比率覆盖了多少记录，所以两个数一起给。
        railMeter(ae.rate == null ? null : ae.rate * 100,
          `主动 call · n=${ae.known == null ? DASH : ae.known}`
          + (ae.stranded ? ` · ${ae.stranded} 未能核验` : "")
          + (ae.pending ? ` · ${ae.pending} 待核验` : ""))),
    ].filter(Boolean).join("");

    // 今日行：一个 USD-eq 合计 + 美股/港股两个分项 + 一条与上方走势图同宽的
    // 每日盈亏柱。三个数放在一起才有意义（合计回答「今天亏了多少」，分项回答
    // 「亏在哪边」），柱子回答「这根在最近的分布里算大还是算小」。
    const todayEl = document.getElementById("hero-today");
    if (todayEl) {
      // 没有今日百分比、或百分比不属于产物 HKT 日的腿，金额是它最近一场
      // 的：把场次写在腿名上。只改显示，不改 totals/Delta 的口径。
      const legName = (name, d) => ((d.today_pct == null || !legIsToday(d)) && d.session_date)
        ? `${name} ${escapeHtml(String(d.session_date).slice(5))}` : name;
      const leg = (k, v, pct, cls) =>
        `<span class="ht-leg"><span class="ht-leg-k">${k}</span>`
        + `<b class="${cls}">${v}</b>`
        + (pct == null ? "" : ` <span class="${pnlClass(pct)}">${fmtPct(pct)}</span>`)
        + `</span>`;
      todayEl.innerHTML =
        `<div class="ht-nums">`
        + `<div class="overview-card-kicker">${bothToday ? "今日" : "最近场次"} · USD 等值</div>`
        + `<div class="ht-total ${pnlClass(todayUsd)}">${heroMoney(todayUsd, "USD")}`
        + (todayPct == null ? "" : ` <span class="ht-total-pct">${fmtPct(todayPct)}</span>`)
        + `</div>`
        + `<div class="ht-legs">`
        + leg(legName("美股", legDelta.us), heroMoney(us.today_change_usd, "USD"), usTodayPct,
          pnlClass(us.today_change_usd))
        + `<span class="hds-sep">·</span>`
        + leg(legName("港股", legDelta.hk), heroMoney(hk.today_change_hkd, "HKD"), hkTodayPct,
          pnlClass(hk.today_change_hkd))
        + `</div></div>`
        + `<div class="ht-chart">${dailyBars(20)}</div>`;
    }

    renderHeroSpark(totalUsd);
    const legs = document.getElementById("portfolio-legs");
    if (legs) {
      const ledger = (title, currency, amounts) => {
        const labels = ["持仓市值", "总成本", "浮动盈亏", "已实现", "仓位当日", "现金"];
        return `<div class="bd-col"><div class="bd-k">${title}</div>` +
          amounts.map((amount, i) => `<div class="bd-kv"><span class="k">${labels[i]}</span>` +
            `<span class="v">${fmtMoney(amount, currency)}</span></div>`).join("") + "</div>";
      };
      legs.innerHTML = ledger("合计 · USD 等值", "USD", [bookUsd, eq(us.cost_usd, hk.cost_hkd),
        unrealUsd, realUsd, todayUsd, eq(us.cash_usd, hk.cash_hkd)]) +
        ledger("美股 · USD", "USD", [us.value_usd, us.cost_usd, us.pnl_usd, us.realized_usd,
          us.today_change_usd, us.cash_usd]) +
        ledger("港股 · HKD", "HKD", [hk.value_hkd, hk.cost_hkd, hk.pnl_hkd, hk.realized_hkd,
          hk.today_change_hkd, hk.cash_hkd]);
      const group = (name, rows) => rows.length
        ? `<div class="bd-col"><div class="bd-k">${name}</div>${rows.join("")}</div>` : "";
      const entry = (k, v) => `<div class="bd-kv"><span class="k">${escapeHtml(k)}</span>` +
        `<span class="v">${escapeHtml(v)}</span></div>`;
      const ranked = (DATA.watch_holdings || flatHoldings()).filter(h => Number.isFinite(h.pnl_percent))
        .sort((a, b) => a.pnl_percent - b.pnl_percent);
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
      review.innerHTML = group("持仓浮盈亏率 · 从低到高", ranked.map(h =>
        entry(h.ticker, fmtPct(h.pnl_percent)))) +
        group("组合净值与回撤 · HKD", dd ? [curve,
          entry("当前", fmtPct(dd.current_dd_pct)), entry("历史最深", fmtPct(dd.max_dd_pct)),
          entry("峰值日", dd.max_dd_peak_date || DASH), entry("谷底日", dd.max_dd_trough_date || DASH),
        ] : [curve].filter(Boolean)) + group("近期决策与成交", events.map(r =>
          entry(`${r.date || DASH} · ${r.kind}`, `${r.ticker || DASH} · ${r.action || DASH}`)));
    }
  }

  // 首屏缩略走势：主数（总盈亏 = 已实现 + 浮动）自己的历史。
  // Consecutive snapshots that carry the same market session on both legs (a US
  // session straddling HK midnight, a weekend or pre-open copy of Friday) are ONE
  // session: keep the last, most settled row. Same rule as the charts' combined view.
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

  // 口径必须和下面那张 Equity Curve 的「总利润」线**同源同算法**，否则一屏里
  // 两条线画同一件事却形状不同 —— 所以这里照抄 charts.js 的合并视图逻辑：
  // 同一日期只留一条、连续两条属于同一交易时段的只留后一条（美股时段跨港股
  // 午夜会落进两个港股日期，见 openclaw-us-crossday-double-count）。
  // 日期跟着值一起带出来：走势条要标注的「最低点在哪天」只能来自这里，
  // 在渲染端重新对齐一次序列必然会和这里的去重逻辑漂移。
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

  // 「2026-07-24」→「07-24」：走势条的脚注要的是位置，不是完整日期，年份
  // 已经由出处行给了。
  function heroSparkDay(iso) {
    return typeof iso === "string" && iso.length >= 10 ? iso.slice(5) : String(iso || "");
  }

  function renderHeroSpark(currentProfit) {
    const host = document.getElementById("hero-spark");
    if (!host) return;
    const pts = heroProfitSeries();
    // 两点以下画不出趋势。容器高度由 CSS 占住，所以这里清空不会让页面跳。
    host.classList.remove("is-scrubbing");
    if (pts.length < 3) { heroScrub = null; host.replaceChildren(); return; }

    // Historical snapshots round each currency leg to cents, so the last point
    // must carry this generation's headline value. It must NOT get a new date
    // for the generation's HKT day: every 05:40 generation and every weekend
    // generation happens on a day the markets have not traded, and pushing
    // that date invented a 91st "trading day" out of 90 snapshots (#3478).
    // Move the tail value only; the date stays the last completed session.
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

    // 最低点：给这条线一把标尺。没有它，形状只说得出「跌过又爬回来一点」，
    // 说不出跌到过哪、爬回来多少 —— 而那正是大数字回答不了的那半个问题。
    let li = 0;
    for (let i = 1; i < vals.length; i++) if (vals[i] < vals[li]) li = i;
    const lowest = vals[li];
    // 最低点就在末端时没有「自最低」可说（那句会退化成 +$0）。
    const recovered = li < vals.length - 2 ? last - lowest : null;

    const label = `总盈亏 ${vals.length} 个交易日走势：最低 ${heroMoney(lowest, "USD")}`
      + `（${pts[li].date}）`
      + (recovered != null ? `，自最低 ${heroMoney(recovered, "USD")}` : "")
      + `，最高 ${heroMoney(Math.max(...vals), "USD")}，当前 ${heroMoney(last, "USD")}`;

    const foot =
      `<span class="hs-foot-range">${escapeHtml(heroSparkDay(pts[0].date))} → `
      + `${escapeHtml(heroSparkDay(pts[pts.length - 1].date))} · ${vals.length} 个交易日</span>`
      + `<span class="hs-foot-low">最低 ${escapeHtml(heroMoney(lowest, "USD"))}`
      + `（${escapeHtml(heroSparkDay(pts[li].date))}）`
      + (recovered != null
        ? ` · 自最低 ${escapeHtml(heroMoney(recovered, "USD"))}`
        : "")
      + `</span>`;

    host.innerHTML =
      `<div class="hs-plot">`
      + `<svg class="hero-spark-svg ${tone}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"`
      + ` role="img" aria-label="${escapeHtml(label)}">`
      + `<defs><linearGradient id="hs-fade" gradientUnits="objectBoundingBox"`
      + ` x1="0" y1="0" x2="0" y2="1">`
      + `<stop offset="0" class="hs-fade-near"/><stop offset="1" class="hs-fade-far"/>`
      + `</linearGradient></defs>`
      + `<path class="hs-area" d="${area}"/>`
      + `<line class="hs-zero" x1="0" y1="${zeroY.toFixed(1)}" x2="${W}" y2="${zeroY.toFixed(1)}"/>`
      // 最低点竖线把脚注里的「最低」钉在曲线上的具体位置：从画布顶垂到那个
      // 点为止。（不能反过来从最低点垂到底：最低点就是画布底，那条线长度为
      // 零，画了等于没画。）比零轴更淡，才不会被读成第二条坐标轴。
      + `<line class="hs-low" x1="${x(li).toFixed(1)}" y1="0"`
      + ` x2="${x(li).toFixed(1)}" y2="${y(lowest).toFixed(1)}"/>`
      + `<path class="hs-line" d="${line}"/>`
      + `</svg>`
      // 拖读层：盖在图上的一层滑块。它和 svg 是兄弟而不是父子 —— slider 的
      // 子节点对读屏是不存在的，套上去会把 svg 那句走势摘要吃掉。
      + `<div class="hs-scrub" role="slider" tabindex="0" aria-label="总盈亏逐日读数"`
      + ` aria-valuemin="0" aria-valuemax="${vals.length - 1}"`
      + ` aria-valuenow="${vals.length - 1}"`
      + ` aria-valuetext="${escapeHtml(heroSparkDay(pts[pts.length - 1].date))} `
      + `${escapeHtml(heroMoney(last, "USD"))}">`
      + `<i class="hs-cursor"></i><i class="hs-dot"></i></div>`
      // 零轴刻度已去掉（kcn 2026-08-24：「大图的 0 可以不要」）。零轴那条线
      // 本身留着 —— 它是曲线读正负的唯一参照，标签只是给它写名字，而这条线
      // 在一张只有一个量纲的图里不需要名字。
      + `</div>`
      + `<output class="hs-read" aria-hidden="true"></output>`
      + `<div class="hs-foot">${foot}</div>`;
      // 端点标记已移除（kcn 2026-08-24：spark 末端涨跌色圆点没用，去掉）。
    // 拖读用的几何与序列：和上面画线的是同一组 x()/y()，不另算一遍。
    heroScrub = {
      pts,
      fx: pts.map((_, i) => x(i) / W),
      fy: vals.map(v => y(v) / H),
      at: -1,
    };
    bindHeroScrub(host);
  }

  // ── 首屏走势的拖读 ───────────────────────────────────────────────────
  // 按住（触屏）或悬停（鼠标）在走势上，读那一天的总盈亏；左右键逐日走。
  // 读数只落在真实的数据点上：光标吸附到最近的那一天，印的是那天的快照值，
  // 两点之间不插值 —— 屏幕上任何时刻印的都必须是一个真的数。主数本身不动：
  // 它下面的「已实现 / 浮动」只对今天成立，把历史值换进去会让一行里的三个
  // 数属于两个日期。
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
    read.innerHTML = `${escapeHtml(day)} <b class="${pnlClass(p.v)}">${escapeHtml(money)}</b>`;
    host.classList.add("is-scrubbing");
    // Transform percentages resolve against the readout itself. Clamp to
    // the plot without measuring the newly written text or rounding its width.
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
  // 监听挂在宿主上、只挂一次：每次换代 innerHTML 整块重画，挂在里层的
  // 监听会跟着节点一起丢。
  function bindHeroScrub(host) {
    if (host.dataset.scrubBound) return;
    host.dataset.scrubBound = "1";
    const layerOf = e => e.target.closest && e.target.closest(".hs-scrub");
    let measuredLayer, rect;
    const showAt = (layer, clientX) => {
      // Coalesced pointer samples share geometry until the next frame.
      if (measuredLayer !== layer) {
        measuredLayer = layer;
        rect = layer.getBoundingClientRect();
        requestAnimationFrame(() => { measuredLayer = rect = null; });
      }
      const r = rect, s = heroScrub;
      const f = r.width ? (clientX - r.left) / r.width : 0;
      const first = s.fx[0], step = (s.fx[s.fx.length - 1] - first) / (s.fx.length - 1);
      heroScrubShow(host, Math.round((f - first) / step), r.width);
    };
    host.addEventListener("pointerdown", e => {
      const layer = layerOf(e);
      if (!layer || !heroScrub) return;
      // 手指一旦落在图上，后续移动都归这次拖读，滑出图外也不断。
      // （捕获拿不到不影响读数，只是滑出图外会断。）
      if (e.pointerType !== "mouse") { try { layer.setPointerCapture(e.pointerId); } catch (_) {} }
      showAt(layer, e.clientX);
    });
    host.addEventListener("pointermove", e => {
      const layer = layerOf(e);
      if (!layer || !heroScrub) return;
      // 触屏只在按住时读；鼠标悬停即读。
      if (e.pointerType !== "mouse" && !host.classList.contains("is-scrubbing")) return;
      showAt(layer, e.clientX);
    });
    const end = e => {
      if (e.type === "pointerleave" && e.pointerType !== "mouse") return;
      heroScrubHide(host);
    };
    host.addEventListener("pointerup", e => { if (e.pointerType !== "mouse") end(e); });
    host.addEventListener("pointercancel", end);
    host.addEventListener("pointerleave", end, true);
    host.addEventListener("focusout", () => heroScrubHide(host));
    host.addEventListener("keydown", e => {
      if (!layerOf(e) || !heroScrub) return;
      const n = heroScrub.pts.length - 1;
      const at = heroScrub.at < 0 ? n : heroScrub.at;
      const to = { ArrowLeft: at - 1, ArrowRight: at + 1, ArrowDown: at - 1, ArrowUp: at + 1,
        PageDown: at - 5, PageUp: at + 5, Home: 0, End: n }[e.key];
      if (e.key === "Escape") { heroScrubHide(host); return; }
      if (to == null) return;
      e.preventDefault();
      heroScrubShow(host, to);
    });
  }

  // ── 数据健康 ─────────────────────────────────────────────────────────
  // 三层：总览（一句判词 + 四个领域读数）→ 定时任务监测板（每个任务一行：
  // 状态 · 今日槽位 · 最近成功 · 下次）→ 选中后就地展开的明细。
  // 两条老规矩仍然成立：①「某个任务没落地」和「页面上的数字不可信」是两件
  // 事，判词下面那行只回答后者；②「你该动手的事」只有一处（需处理清单），
  // 而且不藏在任何一次点击后面。
  // 判过期只认 f.stale —— files[] 有 max_age 与 scheduled_fire 两种新鲜度
  // 模式，自己再算一遍 age>sla 会造出一批假警报。颜色只是第二编码：每个
  // 状态都有字，健康（实心蓝点「正常」）和未到点（空心圈「待跑」）永远长得
  // 不一样（#1816）。
  const DH_SLOT = {
    ok:          ["ok",      "正常"],
    recovered:   ["warn",    "兜底补上"],
    degraded:    ["warn",    "降级送达"],
    failed:      ["bad",     "未落地"],
    missed:      ["bad",     "没跑"],
    running:     ["live",    "进行中"],
    upcoming:    ["pending", "待跑"],
    closed:      ["idle",    "休市跳过"],
    quiet:       ["ok",      "无变化·静默"],
    unconfirmed: ["warn",    "仅存档·投递未确认"],
    unmonitored: ["idle",    "账本看不到"],
    unknown:     ["stale",   "状态未知"],
  };
  // 有事的在上；安静的三种（运行中 / 待跑 / 正常）按时刻表原来的顺序。
  const DH_RANK = { bad: 0, warn: 1, stale: 2, idle: 3, live: 4, pending: 4, ok: 4 };
  const DH_UNMONITORED = "这个 job 没有 harness，账本本来就看不到它的记录，不代表没跑";
  const DH_RAW_URL = "https://raw.githubusercontent.com/KCNyu/clawock/data-plane/assets/data/dashboard.json";

  function dhSlotState(s) {
    return DH_SLOT[s && s.state] ? s.state : "unknown";
  }

  // 一个槽位「要不要管」：账本给了处置就用账本的，没给就按结果推。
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

  // 每个任务的判定。先问「要不要管」，再问「发生了什么」。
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
               why: noteOf("watch") || `${soft.at} ${DH_SLOT[dhSlotState(soft)][1]}，成品已送达` };
    }
    if (disps.includes("known_not_fixed")) return { tone: "idle", label: "已知不修", why: noteOf("known_not_fixed") };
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
    // 需处理的那一句已经在上面的清单里（连同下一步）；这里只给状态，不印第二遍。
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
      + `<a href="${DH_RAW_URL}" target="_blank" rel="noopener noreferrer">原始 dashboard.json ↗</a></p>`
      + `</div></li>`;
  }

  // 搜索可见性（Overview 的「搜索可见性」小卡）。这份读数和别的牌不同：它的输入不是我们的策略，
  // 而是别人愿不愿意把我们排进结果页，所以这里只陈述，不评价。
  //
  // 一条判据贯穿整块：**数字必须带着它的窗口一起读**。曝光 26 配「上周 2」和
  // 配「上周 19」是两件事；点击 0 配「有 5 个搜索词」和配「零个搜索词」也是。
  // 所以每格都印对比，表头写清窗口长度。
  function renderSearchVisibility() {
    const host = document.getElementById("search-body");
    if (!host) return;
    const sv = safe(DATA, "crawl_visibility");
    if (!sv || !sv.available) {
      // 没到第一次读数之前，这张卡不存在比印一排破折号诚实。
      host.innerHTML = '<p class="muted">还没有读数。每周一 UTC 06:30 量一次，'
        + '第一次跑完这里就有数字。</p>';
      return;
    }
    const cells = [
      ["曝光 · 7 天", numText(sv.impressions), `28 天 ${numText(sv.impressions_28d)}`],
      ["点击 · 7 天", numText(sv.clicks), sv.clicks ? "有人点进来" : "没有点击"],
      // 分母来自读数本身（sitemap 的 <loc> 数），不再手写：写死的 107 在 18 天里
      // 落后了 14 条（#2221）。老读数没有这个字段，就不印分母。
      ["被收录的页", numText(sv.pages_with_impressions),
        sv.url_count == null ? "全站 URL 数未量" : `全站 ${numText(sv.url_count)} 条 URL`],
      ["平均排名", sv.position == null ? DASH : numText(sv.position),
        `${numText(sv.queries_reported)} 个搜索词有曝光`],
    ];
    // sitemap 那一句留着：它是整份读数里最有用的事实——站点地图提交了一个月
    // 一次都没被取过，比上面四个数字更能解释「为什么没人来」。
    const sitemap = sv.sitemap_fetched
      ? "sitemap 已被抓取"
      : "sitemap 提交后从未被 Google 下载";
    host.innerHTML = `<div class="sv-grid">`
      + cells.map(([k, v, sub]) =>
        `<div class="sv-cell"><div class="sv-k">${escapeHtml(k)}</div>`
        + `<div class="sv-v">${escapeHtml(v)}</div>`
        + `<div class="sv-sub">${escapeHtml(sub)}</div></div>`).join("")
      + `</div><div class="sv-foot">${escapeHtml(sitemap)}`
      + ` · 截止 ${escapeHtml(String(sv.as_of || "").slice(0, 10))}</div>`;
  }

  function renderDataHealth() {
    const root = document.getElementById("data-health");
    if (!root) return;
    const bs = safe(DATA, "build_status");
    if (!bs) { root.style.display = "none"; return; }
    root.style.display = "";
    const now = new Date();

    // ── 读数 ──────────────────────────────────────────────────────────
    const ig = bs.integrity || {};
    const igErr = ig.error_count || 0;
    const igWarn = ig.warn_count || 0;
    const igTop = ig.top || [];
    const levelOf = t => String(t.level || "").toUpperCase() || "INFO";
    // INFO 只是读数，不是发现：「0 异常」旁边不能印一条像告警的原文。
    const igFinding = igTop.find(t => ["ERROR", "WARN"].includes(levelOf(t)));
    const files = (bs.files || []).slice();
    const late = files.filter(f => f.present === false || f.stale);
    const wf = safe(DATA, "workflow_outcomes") || {};
    const wc = wf.counts || {};
    // 这一块不是本代算的：构建时读不到台账，整块从上一次发布抄回（#3071）。
    // 抄来的「全部按时送达」不能当今天的读数印成正常。
    const wfCopied = workflowOutcomesCopied(wf);
    const failed = wc.failed || 0;
    const soft = (wc.recovered || 0) + (wc.degraded || 0);
    const okCount = wc.success || 0;
    const pending = wc.pending || 0;
    // 产物在、投递没确认（artifact_only）：该投而没确认投到，进分母、不进分子（#2056）。
    // no_change / skipped 本来就没欠一次投递，不进分母。
    const unconfirmed = wc.artifact_only || 0;
    // 契约在同一窗口排了、账本里却一条记录都没有的槽（#2546）：只数已有记录时，
    // 没跑的那一档既不进分子也不进分母，读数反而更好看。判定与定时任务板的
    // missed 同源（publish/cron_schedule.due_without_record）。
    const noRecord = wf.due_no_record || 0;
    // 没算出来不是 0：排程契约读不到时发布端写 null，这张卡不能照印「全部按时送达」（#2609）。
    const noRecordUnknown = wf.due_no_record == null;
    const noRecordNames = (wf.no_record_slots || [])
      .map(r => `${r.job} ${String(r.slot || "").slice(5, 16).replace("T", " ")}`).join("、");
    const slotTotal = okCount + soft + failed + pending + unconfirmed + noRecord;
    // 窗口写不出来就不写 —— 「37 档」配一个猜出来的小时数比没有小时数更坏。
    const winH = Number(wf.window_hours) > 0 ? Number(wf.window_hours) : null;
    const dropped = wf.wechat_dropped_slots || [];
    const droppedTotal = wf.wechat_dropped_telegram_covered || dropped.length;
    const SOFT_CN = { recovered: "恢复", degraded: "降级", artifact_only: "仅存档", failed: "未落地" };
    // 点名读台账自己给的 degraded_slots（全窗口、有上限），不是 recent 尾巴。
    const slotsWith = (...states) => (wf.degraded_slots || [])
      .filter(r => states.includes((r || {}).status))
      .map(r => ({ job: r.job || "未具名任务", what: SOFT_CN[r.status] || r.status || "",
                   status: r.status, fallback_only: !!r.fallback_only, reason: String(r.reason || ""), slot: String(r.slot || "").slice(0, 16).replace("T", " ") }));
    // 同一个任务的几档合成一条：「A 降级 2 档、B 降级」，而不是把 A 念两遍。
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
      if (f.freshness_mode === "scheduled_fire") {
        const d = f.deadline_at ? new Date(f.deadline_at) : null;
        const when = d && !isNaN(d)
          ? d.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit",
              minute: "2-digit", hour12: false, timeZone: "Asia/Hong_Kong" }) + " HKT"
          : "未知";
        return `${ageText(f)} · 应于 ${when} 前刷新`;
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

    // ── 需处理：整块牌上唯一「你该动手」的地方 ─────────────────────────
    const todo = [];
    const crashedFallbacks = slotsWith("degraded").filter(r => r.fallback_only);
    late.forEach(f => todo.push({ name: dataFileCn(f.name), where: f.name, why: detailOf(f),
      next: f.present === false ? "文件没生成，查它的生成任务" : "页面上这块是旧数字，查它的生成任务" }));
    igTop.filter(t => levelOf(t) === "ERROR").forEach(t => todo.push({
      name: "体检", where: String(t.code || ""), why: String(t.msg || ""),
      next: "按本行错误代码和说明核对账本" }));
    const cronTodo = scheduleStale ? [] : cells.filter(c => dhSlotDisposition(c.slot) === "needs_action");
    const seen = new Set(cronTodo.map(c => `${c.job}@${cs.date} ${c.at}`));
    slotsWith("failed").filter(r => !seen.has(`${r.job}@${r.slot}`)).forEach(r => todo.push({
      name: r.job, where: r.slot, why: "成品未落地（final_product=failed）",
      next: "按档位时间查宿主机 memory/.tmp/workflow-outcomes.json 的阶段回执" }));
    crashedFallbacks.filter(r => !seen.has(`${r.job}@${r.slot}`)).forEach(r => todo.push({
      name: r.job, where: r.slot, why: r.reason,
      next: "按档位时间查宿主机 memory/.tmp/workflow-outcomes.json 的预检回执" }));
    cronTodo.forEach(c => todo.push({
      name: c.job, where: c.at, why: (c.slot.note || {}).text || `${DH_SLOT[c.state][1]}`,
      next: c.state === "missed" ? "看 openclaw cron 有没有卡住" : "按档位时间查宿主机 memory/.tmp/workflow-outcomes.json 的阶段回执" }));
    const todoNames = new Set(todo.map(t => t.name));

    // 观察：兜底生效、成品到了，只记不动。按「东西」去重，不按档数。
    const watch = new Set();
    if (!igErr && igWarn) watch.add("体检");
    slotsWith("recovered", "degraded", "artifact_only").forEach(r => watch.add(r.job));
    // 时刻表停在旧日期是一件事，不是每个任务各一件。
    if (scheduleStale) watch.add("定时任务时刻表");
    else jobs.forEach((j, i) => { if (["warn", "stale"].includes(verdicts[i].tone)) watch.add(j.job); });
    todoNames.forEach(name => watch.delete(name));

    // ── 头部：判词 + 可信度 ────────────────────────────────────────────
    const tone = todo.length ? "bad" : (watch.size ? "warn" : "ok");
    root.dataset.tone = tone;
    const title = document.getElementById("dh-title");
    if (title) {
      const text = todo.length
        ? `${todo.length} 项需处理${watch.size ? ` · ${watch.size} 项观察` : ""}`
        : (watch.size ? `${watch.size} 项观察中` : "一切正常");
      title.innerHTML = `<span class="dh-dot" data-tone="${tone}" aria-hidden="true"></span>${escapeHtml(text)}`;
    }
    const trustBroken = late.length || igErr;
    const meta = document.getElementById("dh-meta");
    if (meta) {
      const trust = trustBroken
        ? `页面数字存疑：${[late.length ? `${late.length} 个数据面逾期` : "", igErr ? `体检 ${igErr} 项 ERROR` : ""]
            .filter(Boolean).join("，")}`
        : "页面数字可用";
      // 微信单通道掉投：上游 ret=-2，已拍板不修（#771），不改 tone，但一个
      // 窗口掉了几档必须答得上来。
      const bits = metaBits(
        bs.generated_at ? `构建 ${String(bs.generated_at).replace("T", " ").slice(5, 16)}` : "",
        droppedTotal ? `微信掉投 ${droppedTotal} 档，TG 已兜（已知不修）` : "");
      meta.innerHTML = `<span class="dh-trust" data-trust="${trustBroken ? "broken" : "ok"}">${escapeHtml(trust)}</span>`
        + bits.map(b => `<span class="dh-meta-sep" aria-hidden="true"> · </span><span class="dh-meta-bit">${escapeHtml(b)}</span>`).join("");
    }

    // ── 四个领域读数：数据面 / 体检 / 成品 / 定时任务 ──────────────────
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
    const domains = [
      { key: "files", label: "数据面",
        tone: late.length ? "bad" : "ok", state: late.length ? "需处理" : "正常",
        value: files.length ? `${files.length - late.length}/${files.length}` : DASH, unit: "在期",
        note: late.length ? `逾期：${late.map(f => dataFileCn(f.name)).join("、")}`
          : (tightest ? `最紧 ${dataFileCn(tightest.name)} · ${ageText(tightest)}` : "没有登记的数据面") },
      { key: "integrity", label: "体检",
        tone: igErr ? "bad" : (igWarn ? "warn" : "ok"), state: igErr ? "需处理" : (igWarn ? "观察" : "正常"),
        value: String(igErr || igWarn || 0), unit: igErr ? "ERROR" : (igWarn ? "WARN" : "异常"),
        note: igFinding ? String(igFinding.msg || igFinding.code || "")
          : `本轮没有 ERROR 也没有 WARN${igTop.length ? `，另有 ${igTop.length} 条 INFO` : ""}` },
      { key: "delivery", label: winH ? `成品 · ${winH}h` : "成品",
        tone: failed || noRecord || fallbackOnly ? "bad" : (deliveryAttention ? "warn" : "ok"),
        state: failed || noRecord || fallbackOnly ? "需处理" : (deliveryAttention ? "观察" : "正常"),
        value: slotTotal ? `${numText(primary?.any_channel ?? deliveredCount)}/${slotTotal}` : DASH,
        unit: primary ? "主投送达" : "送达",
        note: wfCopied ? `这一格来自上一次发布（${wfCopied}），本次构建没读到投递台账`
          : failed ? `${nameThem(failed, slotsWith("failed")) || `${failed} 档未落地`}，成品没送出`
          : noRecord ? `${noRecord} 档到期无记录${noRecordNames ? `（${noRecordNames}${noRecord > (wf.no_record_slots || []).length ? " 等" : ""}）` : ""}`
          : unconfirmed ? `${nameThem(unconfirmed, slotsWith("artifact_only")) || `${unconfirmed} 档仅存档`}，投递未确认`
          : fallbackOnly ? `${nameThem(fallbackOnly, crashedFallbacks) || `${fallbackOnly} 档采集失败、只有兜底卡`}，需处理`
          : soft ? `${nameThem(soft, slotsWith("recovered", "degraded")) || `${soft} 档恢复或降级`}，成品已送达`
          : noRecordUnknown && slotTotal ? "到期槽位未核对（排程契约读不到），只数了已有记录"
          : (pending ? `${pending} 档进行中` : (slotTotal
            ? (primary ? `主投双渠道 ${numText(primary.both)} 档 · ${numText(primary.unknown)} 档回执不全` : "全部按时送达")
            : "窗口内没有成品投递记录")) },
      { key: "cron", label: "定时任务 · 今天", static: true,
        tone: cronTone, state: scheduleStale ? "过期" : cronTone === "bad" ? "需处理" : cronTone === "warn" ? "观察" : "正常",
        value: jobs.length ? `${landed}/${Math.max(due, landed)}` : DASH, unit: "落地",
        note: scheduleStale ? `时刻表停在 ${cs.date}`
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

    // ── 领域明细：选中一个读数，它的台账摊在读数下面 ───────────────────
    const item = (name, where, detail, state) => `<li class="dh-item">`
      + `<span class="dh-item-name">${escapeHtml(name)}</span>`
      + `<span class="dh-item-where">${escapeHtml(where)}</span>`
      + `<span class="dh-item-detail">${escapeHtml(detail)}</span>${state}</li>`;
    const filesPanel = files.slice().sort((a, b) => usage(b) - usage(a)).map(f => {
      const bad = f.present === false || f.stale;
      return item(dataFileCn(f.name), f.name, detailOf(f),
        dhState(bad ? "bad" : "ok", f.present === false ? "缺失" : (f.stale ? "逾期" : "在期")));
    }).join("");
    const integrityPanel = (igFinding ? "" : item("无异常", "", "这一轮体检没有 ERROR 也没有 WARN", dhState("ok", "正常")))
      + igTop.map(t => {
        const level = levelOf(t);
        return item(level, String(t.code || ""), String(t.msg || ""),
          level === "ERROR" ? dhState("bad", "需处理") : level === "WARN" ? dhState("warn", "观察")
            : dhState("idle", "仅供参考"));
      }).join("");
    const softRows = slotsWith("failed", "artifact_only", "recovered", "degraded").map(r => item(r.job, r.slot,
      r.status === "failed" ? "成品未落地" : r.status === "artifact_only" ? `${r.what}，投递未确认` : `${r.what}${r.reason ? `（${r.reason}）` : ""}，成品已送达`,
      dhState(r.status === "failed" ? "bad" : "warn", r.status === "failed" ? "需处理" : "观察"))).join("");
    const unnamed = Math.max(0, droppedTotal - dropped.length);
    const dropRows = dropped.map(r => item(r.job || "未具名任务",
      String(r.slot || "").slice(0, 16).replace("T", " "), "微信 sendMessage ret=-2，Telegram 已送达",
      dhState("idle", "已知不修"))).join("")
      + (unnamed ? item(`另有 ${unnamed} 档`, "", "公开摘要仅列近期档位，较早回执见宿主机日志", "") : "");
    const countBits = [[okCount, "成功"], [wc.recovered || 0, "恢复"], [wc.degraded || 0, "降级"],
      [failed, "未落地"], [unconfirmed, "仅存档"], [pending, "进行中"]].filter(([v]) => v).map(([v, k]) => `${v} ${k}`).join(" · ");
    const judgment = productEvidence?.judgment;
    const actionable = productEvidence?.actionable;
    const evidenceRows = primary && judgment && actionable ? [
      item("主渠道送达", "", `微信 ${numText(primary.wechat)} · Telegram ${numText(primary.telegram)} · 双渠道 ${numText(primary.both)} · 均失败 ${numText(primary.neither)} · 回执不全 ${numText(primary.unknown)}`, ""),
      item("有效判断", "", `通过 ${numText(judgment.valid)} · 有校验告警 ${numText(judgment.flagged)} · 缺失或未通过 ${numText(judgment.unavailable)} · 未知 ${numText(judgment.unknown)}`, ""),
      item("可执行变化", "", `盘中新满足已定尺寸价格条件 ${numText(actionable.changed)} · 未见 ${numText(actionable.unchanged)} · 未核 ${numText(actionable.unknown)}`, ""),
    ].join("") : "";
    const panels = {
      files: { title: `数据面 · ${files.length} 个文件`, body: `<ul class="dh-items">${filesPanel}</ul>` },
      integrity: { title: `体检 · ${igErr} ERROR · ${igWarn} WARN`, body: `<ul class="dh-items">${integrityPanel}</ul>` },
      delivery: { title: `成品${winH ? ` · ${winH} 小时内 ${slotTotal} 档` : ` · ${slotTotal} 档`}`,
        body: `<p class="dh-panel-note">${escapeHtml(countBits || "窗口内没有成品记录")}</p>`
          + (evidenceRows ? `<ul class="dh-items">${evidenceRows}</ul>` : "")
          + (softRows ? `<ul class="dh-items">${softRows}</ul>` : "")
          + (dropRows ? `<h5 class="dh-sub">微信掉投 ${droppedTotal} 档 · 上游 ret=-2，TG 已兜，已知不修</h5>`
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

    // ── 定时任务监测板：一个任务一行，有事的在上 ────────────────────────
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
        // 分项加起来必须等于总数：每个计数都带它自己的色块，图例就是读数。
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
      caption.textContent = "需处理＝要动手 · 观察＝兜底已生效 · 已知不修＝已拍板";
    }

    // 交互只读 DOM：两个 bundle 都会渲染这张牌，监听只挂一次、挂在卡上。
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
  }

  function flatHoldings() {
    const us = (safe(DATA, "holdings", "us") || []).map(h => ({ ...h, region: "us" }));
    const hk = (safe(DATA, "holdings", "hk") || []).map(h => ({ ...h, region: "hk" }));
    return [...us, ...hk].filter(h => h.is_active !== false && (h.shares ?? 0) > 0);
  }

  // 持仓决策矩阵优先消费 harness 编译的 versioned projection。旧 dashboard
  // join 仅作跨版本部署期间的 fallback；Pages 不再是投资规则的 owner。
  // ── 判定牌组（第六次迭代）──────────────────────────────────────────
  // 形态不变（单词卡牌组：顶牌全显、下层露边、横滑/指示点/方向键换牌），
  // 画风与配色一字未动；这一轮只修「堆叠交互诡异」的四个几何/行为来源：
  //  1. 滑出层的位移 before 实测跑到 x=-160（牌组左缘 x=28 之外），盖住
  //     相邻区块 —— 牌桌没有边。stage 改 overflow:clip，抽走的牌消失在
  //     台面边缘（CSS 侧）。
  //  2. 中间态是两套牌位拼出来的：滑出层横移 × 升起层原地缩放，而第三张
  //     在整段过程里冻在 m=2、等 idx 一变才跳。改成单一连续模型 —— 每张
  //     牌的位姿只由「深度 d = i - cur」推出，d<0 是正在抽走，d≥0 是台面
  //     第 d 层。没有分支，也就没有撕裂。
  //  3. 深度改成固定 8px 露边 + 固定 8px 单边缩进（由 scaleX 换算）。原来
  //     的 uniform scale 让露边随宽度变，1200 档只露 4px，读作「牌没放齐」。
  //     z-index 同时降为静态 n-i：牌只会往左抽走，压序永远是「序号小的在
  //     上」，逐帧改 z 是多余的闪烁源。
  //  4. 撤掉两件自我表演：7s 自动轮播（首屏不该有自己转的东西；换牌三通道
  //     仍在）与整叠 0.97 按压缩放（1144px 的面缩 3% 读作版面抽搐，跟手
  //     位移本身就是按压反馈）。
  // 物理保留 Apple Fluid Interfaces 那套：手势 1:1 跟手、任意时刻可打断可
  // 反向、释放把速度交给弹簧、落点用动量投影、边界 rubber-band 渐进抵抗；
  // 阻尼统一临界（换牌不弹），一次只走一张。只写 transform/opacity，禁
  // keyframes；reduced-motion 直接落位。
  // hero 独有实现；detail bundle 不持有此引擎。
  function setupVerdictDeck() {
    const deck = document.getElementById("verdict-deck");
    const stage = document.getElementById("verdict-deck-stage");
    if (!deck || !stage || deck.dataset.deckBound) return;
    deck.dataset.deckBound = "1";
    const cards = Array.from(stage.querySelectorAll(".deck-card"));
    const n = cards.length;
    if (!n) return;
    const dotsBox = document.getElementById("verdict-deck-dots");
    const RM = window.matchMedia("(prefers-reduced-motion: reduce)");
    const SPRING = 0.26;      // 换牌弹簧 response（秒）
    const PROJ_D = 0.998;     // 动量投影衰减（iOS 食谱）
    const HORIZON = PROJ_D / (1 - PROJ_D) / 1000;   // ≈0.499s
    const PEEK = 8;           // 每层露边（px；恒定，不随宽度变）
    const INSET = 8;          // 每层单边缩进（px；由 scaleX 换算）
    const DEPTH = 2;          // 台面上最多两层露边
    const SNAP = 0.25;        // 换一张的位移阈值（牌宽占比；动量投影后判）
    let idx = 0;        // 吸附位
    let cur = 0;        // 连续位置（牌为单位；静止时 == idx）
    let velC = 0;       // 弹簧速度（cards/s；跟手速度在释放时换算交接）
    let raf = 0;
    let drag = null;    // { x0, lx, lt, moved }
    let vPxMs = 0;      // 跟手速度（px/ms，EMA）
    let movedFlag = false;   // 拖过的手不触发牌内点击
    const dots = [];
    for (let i = 0; i < n; i++) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "deck-dot";
      b.setAttribute("aria-label", `第 ${i + 1} 张：${cards[i].dataset.theme || ""}`);
      b.addEventListener("click", () => goTo(i));
      dotsBox.appendChild(b); dots.push(b);
      cards[i].style.zIndex = n - i;
    }
    const W = () => stage.clientWidth || 1;
    // `pose` writes transform/opacity/visibility on a card, so a layout read
    // inside it is a read after a write — and `paint` runs it once per card,
    // inside the spring's requestAnimationFrame loop. Reading `stage.clientWidth`
    // there flushed layout again for every card after the first, every frame.
    // The width is a property of the stage, not of the card: measure once in
    // `paint` and hand it down. Same order the equity tooltip had to learn in
    // #1334 — measure once, then place.
    function visualIndex() {
      return Math.max(0, Math.min(n - 1, Math.round(cur)));
    }
    function pose(i, w, active) {
      const el = cards[i];
      const d = i - cur;
      let tx = 0, ty = 0, sx = 1, op = 1, vis = true;
      if (d <= -1 || d > DEPTH + 0.2) {
        vis = false;                                   // 抽完的 / 太深的
      } else if (d < 0) {
        const u = -d;                                  // 抽走进度 0→1
        tx = -u * w;
        op = u <= 0.5 ? 1 : Math.max(0, 1 - (u - 0.5) / 0.5);
      } else {
        const dd = Math.min(d, DEPTH);                 // 台面第 d 层
        ty = PEEK * dd;
        sx = Math.max(0, 1 - 2 * INSET * dd / w);
      }
      el.style.visibility = vis ? "visible" : "hidden";
      el.style.opacity = op === 1 ? "" : op.toFixed(3);
      el.style.transform =
        `translate3d(${tx.toFixed(2)}px, ${ty.toFixed(2)}px, 0) scaleX(${sx.toFixed(5)})`;
      // `cur` owns the picture while a card is dragged or springing; `idx`
      // remains the snap anchor until the spring settles. Accessibility and the
      // pager must follow the picture at the same halfway boundary rather than
      // leaving both cards hidden and the old number selected mid-transition.
      const top = i === active;
      if (el.inert !== !top) el.inert = !top;
      el.setAttribute("aria-hidden", top ? "false" : "true");
    }
    function paint() {
      const w = W(), active = visualIndex();
      for (let i = 0; i < n; i++) pose(i, w, active);
      paintDots(active);
    }
    function paintDots(active = visualIndex()) {
      dots.forEach((d, i) => d.setAttribute("aria-current", i === active ? "true" : "false"));
    }
    function spring(target) {
      cancelAnimationFrame(raf);
      if (RM.matches) { cur = target; idx = target; velC = 0; raf = 0; enter(); paint(); paintDots(); return; }
      const omega = 2 * Math.PI / SPRING;
      let t0 = performance.now();
      const step = (t) => {
        const dt = Math.max(0, (t - t0) / 1000);
        t0 = t;
        // Exact critical damping keeps slow frames from reversing a dot click
        // at the halfway boundary and preserves the velocity of a drag release.
        const displacement = cur - target;
        const slope = velC + omega * displacement;
        const decay = Math.exp(-omega * dt);
        cur = target + (displacement + slope * dt) * decay;
        velC = (velC - omega * slope * dt) * decay;
        if (Math.abs(cur - target) < 0.0015 && Math.abs(velC) < 0.02) {
          cur = target; velC = 0; idx = target; raf = 0;
          enter(); paint(); paintDots();
          return;
        }
        paint();
        raf = requestAnimationFrame(step);
      };
      raf = requestAnimationFrame(step);
    }
    function goTo(i) {
      i = Math.max(0, Math.min(n - 1, i));
      // 指示点点到第 4 张不该让中间两张各飞一遍（实测 >1s，破 400ms 闸）：
      // 先把位置瞬移到目标的邻位，只演一张牌的抽走/上浮，换牌时长有界。
      if (Math.abs(i - idx) > 1) {
        idx = i - Math.sign(i - idx); cur = idx; velC = 0; paint(); paintDots();
      }
      spring(i);
    }
    // 牌内元素入场 stagger（30~80ms）：只在每张牌第一次成为顶牌时播一次。
    function enter() {
      const el = cards[idx];
      if (el.dataset.staggered || RM.matches) return;
      el.dataset.staggered = "1";
      el.classList.add("deck-preenter", "deck-enter");
      // 强制 reflow 让初态落定后立即摘除 —— 不用双 rAF：落定后页面可能
      // 不再产帧（headless/后台标签），rAF 回调会饿死，牌就永远停在初态。
      void el.offsetWidth;
      el.classList.remove("deck-preenter");
      setTimeout(() => el.classList.remove("deck-enter"), 450);
    }
    stage.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      if (raf) { cancelAnimationFrame(raf); raf = 0; }   // 弹簧随时可打断
      drag = { x0: e.clientX, lx: e.clientX, lt: performance.now(), moved: false };
      vPxMs = 0;
      try { stage.setPointerCapture(e.pointerId); } catch (_) {}
      stage.classList.add("is-dragging");
    });
    stage.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const now = performance.now();
      const dx = e.clientX - drag.x0;
      if (Math.abs(dx) > 6) { drag.moved = true; movedFlag = true; }
      const instV = (e.clientX - drag.lx) / Math.max(now - drag.lt, 1);
      vPxMs = instV * 0.75 + vPxMs * 0.25;               // EMA 平滑
      drag.lx = e.clientX; drag.lt = now;
      let off = dx;                                      // 1:1 跟手（尊重抓取偏移）
      if ((idx === 0 && dx > 0) || (idx === n - 1 && dx < 0)) {
        const over = Math.abs(dx);
        off = Math.sign(dx) * over / (1 + over / 110);   // rubber-band 渐进抵抗
      }
      cur = idx - off / W();
      paint();
    });
    const release = () => {
      if (!drag) return;
      const moved = drag.moved;
      drag = null;
      stage.classList.remove("is-dragging");
      if (!moved) { cur = idx; velC = 0; paint(); return; }
      // 速度交接给弹簧；落点 = 动量投影过阈值就走一张，绝不跳两张 ——
      // 一叠牌一次只抽一张，这是牌组的语言，也让 1:1 跟手不必拖满整张牌宽。
      // 速度上限 4 cards/s ≈ 两倍于人手最猛的甩动：不夹的话一次抽动能
      // 灌进十几 cards/s，弹簧被推得大幅过冲，落位要 500ms 以上。
      velC = Math.max(-4, Math.min(4, -vPxMs * 1000 / W()));
      const proj = cur + velC * HORIZON - idx;
      const step = Math.abs(proj) > SNAP ? Math.sign(proj) : 0;
      spring(Math.max(0, Math.min(n - 1, idx + step)));
    };
    stage.addEventListener("pointerup", release);
    stage.addEventListener("pointercancel", release);
    // 拖过的手不触发牌内点击（capture 阶段吞掉）。
    stage.addEventListener("click", (e) => {
      if (movedFlag) { e.stopPropagation(); e.preventDefault(); movedFlag = false; }
    }, true);
    stage.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft") { e.preventDefault(); goTo(idx - 1); }
      if (e.key === "ArrowRight") { e.preventDefault(); goTo(idx + 1); }
    });
    window.addEventListener("resize", () => { cur = idx; velC = 0; paint(); }, { passive: true });
    paint(); paintDots(); enter();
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
        countEl.style.color = 'var(--warning)';
        if (dirEl) dirEl.textContent = dirEl.title = '风控数据计算失败，本次不作“无触发”判断。';
        listEl.innerHTML = '<div class="risk-alert medium"><span class="icon"></span>'
          + '<div><strong>风控卡不可用</strong><div class="muted" style="font-size:var(--fs-xs);margin-top:2px">'
          + '等待下次数据刷新重算</div></div></div>';
      });
      return;
    }
    const breaches = g.breaches, stops = g.hard_stop_watch;
    const category = {
      single_name: "单票集中", factor_concentration: "因子集中", leveraged_exposure: "杠杆敞口",
      beta: "组合 Beta", regime_delever: "市场状态降杠杆",
    };
    const SEV_CLASSES = new Set(['critical', 'high', 'medium']);
    const row = (icon, sev, detail, action) => {
      const cls = SEV_CLASSES.has(sev) ? sev : 'high';
      return `<div class="risk-alert ${cls}">
         <span class="icon">${icon}</span>
         <div><strong>${escapeHtml(detail || '')}</strong>${action ? `<div class="muted" style="font-size:var(--fs-xs);margin-top:2px">→ ${escapeHtml(action)}</div>` : ''}</div>
       </div>`;
    };
    const rows = [
      ...breaches.map(b => ({ icon: "", severity: b.severity, detail: category[b.type] || "风险限额" })),
      ...stops.map(s => ({ icon: '', severity: s.severity || 'critical', detail: "止损盯防" })),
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
      // 「9 触发」红字是判定卡里最后一个裸读数：数量改用点阵计数表达
      // （一眼扫出严重度，不用读数），精确值退到 aria-label/title。槽位
      // 固定 10 个 —— 图形宽度是构图的函数，不是 breach_count 的函数
      // （CLS 预留判据）；超容收进 +n，轨宽不变。
      const CAP = 10;
      const dots = [];
      for (let i = 0; i < CAP; i++)
        dots.push(`<i class="gt-dot${i < Math.min(n, CAP) ? " on" : ""}"></i>`);
      if (n > CAP) dots.push(`<i class="gt-more">+${n - CAP}</i>`);
      countEl.innerHTML = n
        ? `<span class="gt-tally" role="img" aria-label="${n} 项硬闸触发中"`
          + ` title="${n} 项触发">${dots.join("")}</span>`
        : '无';
      countEl.style.color = n ? '' : 'var(--positive)';
      if (dirEl) {
        // directive 是写给模型的处方（Judge 段要怎么回应），页面只印它的第一句——
        // 触发了什么；处方本身留在简报里。
        const said = stripEmoji(g.directive || "").trim();
        const stop = said.indexOf("。");
        dirEl.textContent = stop >= 0 ? said.slice(0, stop) : said;
        dirEl.title = dirEl.textContent;
      }
      const visibleRows = compact ? compactRows.slice(0, 3) : rows;
      const severity = { critical: "紧急", high: "高", medium: "中" };
      const html = visibleRows.map(r => row(r.icon, r.severity,
        `${severity[r.severity] || "高"} · ${r.detail}`, "")).join("");
      // 牌上只有三个槽位，9 条里剩下的 6 条原来是无声消失的（表头点阵是
      // 严重度密度，读不出「还有几条没列」）。补一行尾注说清被折叠的量。
      const hidden = compact ? Math.max(0, compactRows.length - visibleRows.length) : 0;
      const tail = hidden
        ? `<div class="overview-gates-more">另有 ${hidden} 项未列出</div>` : '';
      listEl.innerHTML = (html && html + tail)
        || '<div class="muted" style="font-size:var(--fs-sm)">仓位/单因子/杠杆均在阈值内</div>';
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
      return `<tr><td style="padding:4px 8px">${label}</td>
        <td style="padding:4px 8px;text-align:right">${cost}</td>
        <td style="padding:4px 8px;text-align:right;color:${color}">${pct(upside, 1)}</td></tr>`;
    };
    const cny = (v, d = 0) => (num(v, d) === DASH ? DASH : '¥' + num(v, d));
    // 盈亏金额的负号放在 ¥ 外面，和 fmtMoney 一致：这张卡曾印 ¥-2,766，同页别的卡印 −$7,269。
    const signedCny = (v) => (num(v) === DASH ? DASH : (Number(v) < 0 ? MINUS : '+') + '¥' + num(Math.abs(Number(v))));
    const cur = g.currency || 'CNY';
    const pnlAbs = finiteNumber(g.pnl_abs);
    const pnlPct = finiteNumber(g.pnl_percent);
    const pnlRef = pnlAbs != null ? pnlAbs : pnlPct;
    const pnlColor = pnlRef == null ? 'var(--neutral)'
      : (pnlRef < 0 ? 'var(--negative)' : 'var(--positive)');
    const pnlPctText = pnlPct == null ? DASH
      : (pnlPct >= 0 ? '+' : '') + num(pnlPct, 2) + '%';
    // 回本状态分档：净值在成本线上方（含打平）之后，整套「回本需涨」的话术
    // 都要换方向 —— 需涨变负数不是「要跌」，是已经在上面了。2026-08-24 起
    // 持仓真实越线（avg_cost 3.3538 / nav 3.3774），下面所有回本表述按此分档。
    const bePct = finiteNumber(g.breakeven_upside_pct);
    const aboveWater = bePct != null && bePct <= 0;

    document.getElementById('gold-sub').textContent = `${g.fund_code} · ${g.fund_name}`;

    // hero: 现值 + 盈亏
    document.getElementById('gold-hero').innerHTML =
      `<div style="display:flex;align-items:baseline;gap:12px;flex-wrap:wrap;margin:2px 0 12px">
         <span style="font-size:var(--fs-xxl);font-weight:700">${cny(g.current_value)}</span>
         <span style="font-size:var(--fs-lg);font-weight:700;color:${pnlColor}">${pnlPctText}</span>
         <span style="font-size:var(--fs-md);color:${pnlColor}">${signedCny(pnlAbs)}</span>
       </div>`;

    // stats grid
    const navChg = finiteNumber(g.nav_change_pct);
    const navChgStr = navChg == null ? '' :
      ` <span style="color:${navChg >= 0 ? 'var(--positive)' : 'var(--negative)'};font-size:var(--fs-xs)">${navChg >= 0 ? '+' : ''}${fixed(navChg, 2)}%</span>`;
    const cell = (label, val) => `<div style="flex:1 1 30%;min-width:90px;margin:5px 0">
        <div class="muted" style="font-size:var(--fs-micro);text-transform:none;letter-spacing:0">${label}</div>
        <div style="font-size:var(--fs-lg);font-weight:700;margin-top:1px">${val}</div></div>`;
    const principalVal = finiteNumber(g.principal_effective) ?? finiteNumber(g.principal_invested);
    const dailyVal = finiteNumber(g.daily_amount);
    document.getElementById('gold-stats').innerHTML =
      `<div style="display:flex;flex-wrap:wrap;gap:2px 8px;padding:8px 0;border-top:1px solid var(--border-subtle)">
        ${cell('累计投入', cny(principalVal))}
        ${cell('平均成本', num(g.avg_cost, 4))}
        ${cell('当前净值', num(g.nav, 4) + navChgStr)}
        ${aboveWater
          ? cell('成本线上方', `<span style="color:var(--positive)">+${num(-bePct, 1)}%</span>`)
          : cell('回本需涨', `<span style="color:var(--warning)">${bePct == null ? DASH : '+' + num(bePct, 1) + '%'}</span>`)}
        ${cell('已投', `${withUnit(g.days_invested, ' 交易日')}`)}
        ${cell('约定投', `${withUnit(g.installments_est, ' 笔')} ×${cny(dailyVal)}`)}
      </div>`;

    // 国内真基准：000217 跟随上金所国内现货金，这是用户判断回本的主口径。
    const dg = g.domestic_gold;
    const goldDomestic = document.getElementById('gold-domestic');
    if (goldDomestic) {
      if (!dg || finiteNumber(dg.price_cny_g) == null) {
        goldDomestic.innerHTML =
          `<div role="status" style="margin:12px 0 4px;padding:10px 12px;border-radius:6px;border:1px solid color-mix(in srgb,var(--warning) 25%,transparent);color:var(--warning);font-size:var(--fs-xs)">
             上金所 Au99.99 暂无有效行情
           </div>`;
      } else {
        const dchg = finiteNumber(dg.change_pct);
        const dcolor = dchg == null ? 'var(--neutral)' : (dchg >= 0 ? 'var(--positive)' : 'var(--negative)');
        const retained = dg.quote_status === 'retained';
        // 国内口径自己的回本分档（与基金口径同号，但各自算，不借用）。
        const dgBePct = finiteNumber(dg.breakeven_upside_pct);
        const dgAbove = dgBePct != null && dgBePct <= 0;
        const dgBeColor = dgAbove ? 'var(--positive)' : 'var(--warning)';
        const dgBeTxt = dgAbove
          ? `成本线上方 <b style="color:${dgBeColor}">${num(-dgBePct, 2)}%</b>`
          : `距回本 <b style="color:${dgBeColor}">${dgBePct == null ? DASH : '+' + num(dgBePct, 2) + '%'}</b>`;
        const dgLow = finiteNumber(dg.low_cny_g);
        const dgHigh = finiteNumber(dg.high_cny_g);
        goldDomestic.innerHTML =
          `<div class="inset-block" style="margin:12px 0 4px;padding:12px">
             <div class="muted" style="font-size:var(--fs-micro);text-transform:none;letter-spacing:0">国内基准 · 上金所 Au99.99</div>
             <div style="display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);align-items:end;gap:10px;margin-top:7px">
               <div><div class="muted" style="font-size:var(--fs-micro)">当前金价</div><div style="font-size:var(--fs-xl);font-weight:700;white-space:nowrap">${cny(dg.price_cny_g, 2)}<span style="font-size:var(--fs-xs);color:var(--text-secondary)">/克</span></div></div>
               <div class="muted" aria-hidden="true" style="padding-bottom:4px">→</div>
               <div><div class="muted" style="font-size:var(--fs-micro)">我的回本价</div><div style="font-size:var(--fs-xl);font-weight:700;color:${dgBeColor};white-space:nowrap">${cny(dg.breakeven_cny_g, 2)}<span style="font-size:var(--fs-xs);color:var(--text-secondary)">/克</span></div></div>
             </div>
             <div class="muted" style="font-size:var(--fs-xs);margin-top:7px;text-transform:none;letter-spacing:0">
               ${dgBeTxt}
               ${dchg == null ? '' : ` · 当日 <b style="color:${dcolor}">${dchg >= 0 ? '+' : ''}${num(dchg, 2)}%</b>`}
               ${dgLow != null && dgHigh != null ? ` · 日内 ${cny(dgLow, 0)}~${cny(dgHigh, 0)}` : ''}
             </div>
             <div class="muted" style="font-size:var(--fs-micro);margin-top:4px;text-transform:none;letter-spacing:0">
               ${escapeHtml(dg.date || '')} 收盘 · 上金所${retained ? ' · ⚠ 本次抓取失败，沿用上次有效值' : ''}
             </div>
           </div>`;
      }
    }

    // 伦敦金类比口径：折算成克/盎司 + 国际口径现值 + 伦敦金vs你基金归一趋势线
    // （kcn 日常看伦敦金现货趋势/新闻，这块把人民币基金翻译成他熟悉的口径）
    const ld = g.london;
    const goldLondon = document.getElementById('gold-london');
    if (goldLondon) {
      const xauUsd = ld ? finiteNumber(ld.xau_usd) : null;
      if (!ld || xauUsd == null) { goldLondon.innerHTML = ''; }
      else {
        const xchg = finiteNumber(ld.xau_change_pct);
        const xcolor = (xchg == null ? 'var(--neutral)' : (xchg >= 0 ? 'var(--positive)' : 'var(--negative)'));
        const xchgStr = xchg == null ? '' : ` · 当日 <span style="color:${xcolor};font-size:var(--fs-xs)">${xchg >= 0 ? '+' : ''}${fixed(xchg, 2)}%</span>`;
        const navVal = finiteNumber(g.nav);
        const avgCostVal = finiteNumber(g.avg_cost);
        const fundBeXau = finiteNumber(ld.fund_breakeven_usd_oz)
          ?? (navVal && avgCostVal != null ? xauUsd * avgCostVal / navVal : null);
        const fundBePct = finiteNumber(ld.fund_breakeven_upside_pct) ?? bePct;
        const fundAbove = fundBePct != null && fundBePct <= 0;
        const fundBeColor = fundAbove ? 'var(--positive)' : 'var(--warning)';
        const fundBeTxt = fundAbove
          ? `成本线上方 <b style="color:${fundBeColor}">${num(-fundBePct, 2)}%</b>`
          : `距回本 <b style="color:${fundBeColor}">${fundBePct == null ? DASH : '+' + num(fundBePct, 2) + '%'}</b>`;
        // 伦敦金保留为国际辅助口径，显式区分现价与真基金回本映射。
        let html =
          `<div class="inset-block" style="margin:12px 0 4px;padding:8px 12px">
             <div class="muted" style="font-size:var(--fs-micro);text-transform:none;letter-spacing:0">国际辅助 · 伦敦金 XAU/USD</div>
             <div style="display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);align-items:end;gap:10px;margin-top:7px">
               <div><div class="muted" style="font-size:var(--fs-micro)">当前金价</div><div style="font-size:var(--fs-xl);font-weight:700;white-space:nowrap">$${num(ld.xau_usd, 2)}<span style="font-size:var(--fs-xs);color:var(--text-secondary)">/oz</span></div></div>
               <div class="muted" aria-hidden="true" style="padding-bottom:4px">→</div>
               <div><div class="muted" style="font-size:var(--fs-micro)">按当前汇率回本</div><div style="font-size:var(--fs-xl);font-weight:700;color:${fundBeColor};white-space:nowrap">$${num(fundBeXau, 2)}<span style="font-size:var(--fs-xs);color:var(--text-secondary)">/oz</span></div></div>
             </div>
             <div class="muted" style="font-size:var(--fs-xs);margin-top:5px;text-transform:none;letter-spacing:0">
               ${fundBeTxt}${xchgStr}
               ${ld.xau_high != null && ld.xau_low != null ? ` · 日内 ${num(ld.xau_low, 0)}~${num(ld.xau_high, 0)}` : ''}
               · USDCNY ${num(ld.usdcny, 4)}
             </div>`;
        const historyLabel = ld.hist_summary || '伦敦金历史详情';
        const historyStyle = 'font-size:var(--fs-micro);margin-top:4px;text-transform:none;letter-spacing:0';
        if (ld.hist_advisory) {
          html += `<details class="muted" style="${historyStyle}">
            <summary style="cursor:pointer">${escapeHtml(historyLabel)}</summary>
            <div style="margin-top:4px">${escapeHtml(ld.hist_advisory)}</div>
          </details>`;
        } else if (ld.hist_summary) {
          html += `<div class="muted" style="${historyStyle}">${escapeHtml(historyLabel)}</div>`;
        }
        // 反事实 DCA 只是模拟对照，默认折叠，不再叫「我的平均成本」。
        const de = ld.dca_equiv;
        if (de && finiteNumber(de.avg_cost_usd_oz) != null) {
          const be = finiteNumber(de.breakeven_upside_pct);
          const pnl = finiteNumber(de.pnl_pct);
          const beColor = be == null ? 'var(--neutral)' : be > 0 ? 'var(--negative)' : 'var(--positive)';
          const dColor = pnl == null ? 'var(--neutral)' : pnl >= 0 ? 'var(--positive)' : 'var(--negative)';
          const dateNote = de.as_of ? `截至 ${escapeHtml(de.as_of)}` : '估值日期未记录';
          const estimateNote = de.stale === true ? `沿用上次模拟结果（${dateNote}）`
            : de.stale === undefined || de.as_of ? dateNote : '';
          html +=
            `<details style="margin-top:8px;padding-top:8px;border-top:1px dashed color-mix(in srgb,var(--warning) 28%,transparent)">
               <summary class="muted" style="font-size:var(--fs-micro);text-transform:none;letter-spacing:0;cursor:pointer">模拟对照 · 若每个基金交易日直接买伦敦金</summary>
               <div style="margin-top:6px">
               ${estimateNote ? `<div class="muted" style="font-size:var(--fs-micro)">${estimateNote}</div>` : ''}
               <div style="display:flex;align-items:baseline;gap:8px;flex-wrap:wrap;margin-top:2px">
                 <span style="font-size:var(--fs-lg);font-weight:700">${usd(de.avg_cost_usd_oz)}<span style="font-size:var(--fs-xs);font-weight:600;color:var(--text-secondary)">/oz</span></span>
                 <span style="font-size:var(--fs-sm);font-weight:700;color:var(--text-secondary)">${finiteNumber(de.avg_cost_cny_g) == null ? DASH : cny(de.avg_cost_cny_g, 2) + "/克"}</span>
               </div>
               <div class="muted" style="font-size:var(--fs-xs);margin-top:3px;text-transform:none;letter-spacing:0">
                 模拟所用金价 <b style="color:var(--text-primary)">${finiteNumber(de.spot_usd_oz) == null ? DASH : usd(de.spot_usd_oz) + "/oz"}</b> · 回本需涨 <b style="color:${beColor}">${pct(be)}</b>
                 ${de.principal_cny != null ? `· 模拟投入 ${cny(de.principal_cny)}${finiteNumber(de.days) == null ? '' : ` / ${withUnit(de.days, ' 次')}`}` : ''}
                 ${de.current_value_cny != null ? `· 模拟现值 <b style="color:${dColor}">${cny(de.current_value_cny)}</b> (${pct(pnl)})` : ''}
               </div>
             </div>`;
          // 摊薄轨迹：继续同额定投伦敦金 → 均成本 $/oz 移动方向由数据说话
          //（现货在均价下方时摊薄下移、上方时反而上抬 —— 回本后这句文案
          // 曾固定写「下移」，与它自己表格里的数字打架）。
          const lproj = (de.projection || []).filter(p => p && p.avg_cost_usd_oz != null);
          if (lproj.length) {
            const lDir = de.avg_cost_usd_oz != null && lproj[lproj.length - 1].avg_cost_usd_oz >= de.avg_cost_usd_oz ? '上移' : '下移';
            const deAbove = be != null && be <= 0;
            const lrows = lproj.map(p => projectionRow(p, usd(p.avg_cost_usd_oz, 0), deAbove)).join('');
            html +=
              `<div class="muted" style="font-size:var(--fs-micro);margin:8px 0 2px;text-transform:none;letter-spacing:0">若金价/汇率不动、继续每日定投 → 持金成本 $/oz ${lDir}</div>
               <table style="width:100%;font-size:var(--fs-sm);border-collapse:collapse">
                 <tr class="muted" style="font-size:var(--fs-micro)"><th scope="col" style="padding:4px 8px;text-align:left;font-weight:inherit">继续</th><th scope="col" style="padding:4px 8px;text-align:right;font-weight:inherit">均成本/oz</th><th scope="col" style="padding:4px 8px;text-align:right;font-weight:inherit">距成本线</th></tr>
               ${lrows}</table>`;
          }
          html += `</div></details>`;
        }
        // 归一对比线：起投=100，伦敦金(USD) vs 你的基金(CNY)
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
            `<svg role="img" aria-label="伦敦金与基金的归一化走势" viewBox="0 0 ${W} ${H}" width="100%" height="${H}" preserveAspectRatio="none" style="margin-top:8px">
               <line x1="0" y1="${y(100).toFixed(1)}" x2="${W}" y2="${y(100).toFixed(1)}" stroke="var(--border-subtle)" stroke-width="0.8" stroke-dasharray="2 2"/>
               <polyline points="${lineL}" fill="none" stroke="var(--warning)" stroke-width="1.6"/>
               <polyline points="${lineF}" fill="none" stroke="${fColor}" stroke-width="1.6" stroke-dasharray="4 2"/>
             </svg>
             <div class="muted" style="font-size:var(--fs-micro);display:flex;justify-content:space-between;text-transform:none;letter-spacing:0;margin-top:1px">
               <span style="color:var(--warning)">伦敦金 ${lLast >= 100 ? '+' : ''}${num(lLast - 100, 1)}%</span>
               <span style="color:${fColor}">你的基金 ${fLast >= 100 ? '+' : ''}${num(fLast - 100, 1)}%</span>
               <span>起投=100</span>
             </div>`;
        }
        html += `</div>`;
        goldLondon.innerHTML = html;
      }
    }

    // sparkline (净值走势 + 起投点 + 区间高低)
    const hist = (g.nav_history || []).filter(p => Array.isArray(p) && p[1] != null);
    const sp = document.getElementById('gold-spark');
    if (hist.length >= 2) {
      const W = 300, H = 50, P = 4;
      const ys = hist.map(p => p[1]);
      const lo = Math.min(...ys), hi = Math.max(...ys), rng = (hi - lo) || 1;
      const x = i => P + i * (W - 2 * P) / (hist.length - 1);
      const y = v => P + (H - 2 * P) * (1 - (v - lo) / rng);
      const pts = hist.map((p, i) => `${x(i).toFixed(1)},${y(p[1]).toFixed(1)}`).join(' ');
      // 起投点位置。数组只是最近一段窗口：起投日早于窗口首日时首点只是窗口起点，
      // 不能标「起投」（#2999）。
      let startIdx = hist.findIndex(p => p[0] >= (g.start_date || ''));
      if (startIdx < 0) startIdx = 0;
      const startInWindow = !g.start_date || hist[0][0] <= g.start_date;
      const avg = g.avg_cost;
      const avgY = (avg >= lo && avg <= hi) ? y(avg) : null;
      const lastV = hist[hist.length - 1][1];
      // 成本线的颜色跟着回本状态走：在上方=要守的线（amber），越线之后=
      // 已经站上去的参照（绿）。线本身语义不变，只换情绪。
      const costColor = aboveWater ? 'var(--positive)' : 'var(--warning)';
      sp.innerHTML =
        `<svg role="img" aria-label="黄金基金净值走势" viewBox="0 0 ${W} ${H}" width="100%" height="${H}" preserveAspectRatio="none" style="margin-top:4px">
          ${avgY != null ? `<line x1="0" y1="${avgY.toFixed(1)}" x2="${W}" y2="${avgY.toFixed(1)}" stroke="${costColor}" stroke-width="1" stroke-dasharray="3 2" opacity="0.7"/>` : ''}
          <polyline points="${pts}" fill="none" stroke="var(--warning)" stroke-width="1.6"/>
          <circle cx="${x(startIdx).toFixed(1)}" cy="${y(hist[startIdx][1]).toFixed(1)}" r="2.6" fill="var(--accent)"/>
          <circle cx="${x(hist.length - 1).toFixed(1)}" cy="${y(lastV).toFixed(1)}" r="2.6" fill="${pnlColor}"/>
        </svg>
        <div class="muted" style="font-size:var(--fs-micro);display:flex;justify-content:space-between;text-transform:none;letter-spacing:0">
          <span style="color:var(--accent)">${startInWindow ? `${hist[startIdx][0]} 起投` : `窗口自 ${hist[0][0]}`} ${num(hist[startIdx][1], 3)}</span>
          <span style="color:${costColor}">成本线 ${num(avg, 3)}</span>
          <span>区间 ${num(lo, 3)}~${num(hi, 3)}</span>
        </div>`;
    } else { sp.innerHTML = ''; }

    // 定投摊薄预测 (假设净值不动, 继续投 → 成本线移动方向由数据说话：
    // 净值在成本线下方时定投把它往下拽，越线之后同样的机制反过来把它
    // 抬高 —— 文案跟着数字走，不再固定写「下移」。)
    const proj = g.projection || [];
    if (proj.length) {
      const projDir = g.avg_cost != null && proj[proj.length - 1].avg_cost >= g.avg_cost ? '上移、安全垫收窄' : '下移';
      const rows = proj.map(p => projectionRow(p, num(p.avg_cost, 3), aboveWater)).join('');
      document.getElementById('gold-proj').innerHTML =
        `<div class="muted" style="font-size:var(--fs-micro);margin:8px 0 2px;text-transform:none;letter-spacing:0">若净值原地不动、继续每日定投 → 成本线${projDir}</div>
         <table style="width:100%;font-size:var(--fs-sm);border-collapse:collapse">
           <tr class="muted" style="font-size:var(--fs-micro)"><th scope="col" style="padding:4px 8px;text-align:left;font-weight:inherit">继续</th><th scope="col" style="padding:4px 8px;text-align:right;font-weight:inherit">平均成本</th><th scope="col" style="padding:4px 8px;text-align:right;font-weight:inherit">距成本线</th></tr>
           ${rows}</table>`;
    } else { document.getElementById('gold-proj').innerHTML = ''; }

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
    // 判词句里的数字是这句话的骨架。仓库字规是「mono 只用于数字与代码」，
    // 但这句话此前整句 sans，数字埋在 prose 里没有排版层级 —— 层级靠字族
    // 切换，不靠放大加重（大字报的根子就是拿字号当层级）。escapeHtml 之
    // 后再包：正则只命中 [+-0-9.%]，包出来的 span 无注入面。
    const verdictNums = s => escapeHtml(s)
      .replace(/[+-]?\d+(?:\.\d+)?%/g, m => `<span class="sb-n">${m.replace("-", MINUS)}</span>`);
    const targets = [
      {
        banner: document.getElementById("status-banner"),
        text: document.getElementById("sb-text"),
        time: document.getElementById("sb-time"),
      },
      {
        banner: document.getElementById("overview-status-banner"),
        text: document.getElementById("overview-sb-text"),
        time: document.getElementById("overview-sb-time"),
      },
    ].filter(t => t.banner);
    if (!targets.length) return;
    if (!txt) {
      // 数据已经渲染过一轮了，所以这是「今天没有盘中横幅」，不是「还没加载」。
      // 收掉高度，别在判定卡标题下留一条空带。
      targets.forEach(({ banner }) => {
        banner.classList.remove("is-pending");
        banner.classList.add("is-empty");
        banner.setAttribute("aria-hidden", "true");
      });
      return;
    }
    const meta = safe(DATA, "status_banner_meta") || {};
    let t = "";
    if (meta.generated_at) {
      const d = new Date(meta.generated_at);
      if (!isNaN(d)) t = d.toLocaleTimeString("en-GB", {
        hour: "2-digit", minute: "2-digit", timeZone: "Asia/Hong_Kong",
      }) + " HKT";
    }
    targets.forEach(({ banner, text, time }) => {
      banner.classList.remove("is-pending");
      banner.classList.remove("is-empty");
      banner.removeAttribute("aria-hidden");
      if (text) {
        text.innerHTML = verdictNums(txt);
        // 首屏判词行单行截断（dashboard.css `.overview-status .sb-text`），全文进 title。
        text.title = txt;
      }
      if (time) time.textContent = t;
    });
  }
