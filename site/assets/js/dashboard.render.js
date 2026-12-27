(function () {
  // Detail-only renderer bundle. It is requested on the first non-Hero tab
  // activation, then registers its functions with the critical-path registry.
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
    flatHoldings().forEach(h => { if (h.ticker) hmap[String(h.ticker).toUpperCase()] = h; });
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
      return { key, who, label, val, cur, ccy: r.ccy, numeric, dist, ad, fired, side, isPct: !!r.isPct,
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
    const planId = latest.file ? String(latest.file).replace(/\.json$/i, "") : (latest.date || null);
    const decisionsCount = safe(latest, "plan", "decisions_count") ?? null;
    return { date: latest.date || null, planId, decisionsCount, rows };
  }

  // ── Add side ────────────────────────────────────────────────────────────
  // Why there is, or is not, an add today. The dashboard could show 47 days of
  // sell-only advice with no way to ask why: the reason lives in three
  // quantities the payload now carries (#1337/#1340/#1341) — which evidence
  // families are still warming up and how far, what the add side read today
  // and what would settle it, and what each entry shape has been worth against
  // a baseline. Nothing here is computed in the browser; every number is
  // projected from the brief context or from an `add_shapes` run card.
  const ACTION_LABELS = {
    cut: "砍仓", trim: "减仓", trim_on_rebound: "反弹减仓", add_only_on_trigger: "触发才加 · 历史混合口径",
    add_on_breakout: "突破加仓", hold_and_watch: "持有观察", watch: "观察", t_only: "仅日内交易",
  };
  const actionLabel = value => ACTION_LABELS[value] || String(value || DASH).replaceAll("_", " ");
  const riskText = value => stripEmoji(value).replace(/driven_by=risk_rule/g, "风控规则");
  const riskActionText = value => stripEmoji(value)
    .replace("（敞口保留、停 decay，规则非择时）", "（敞口保留、停 decay）")
    .replace("(driven_by=risk_rule,规则非择时)", "");
  const ADD_VERDICT_LABEL = { candidate: "候选", wait: "等", reject: "挡住" };
  const ADD_FAMILY_LABEL = {
    price_relative_factor: "价格相对 · 量化因子",
    price_relative_peer: "价格相对 · 同行残差",
    point_in_time_information: "时点信息 · 新闻/关注度",
  };
  const ADD_SHAPE_LABEL = {
    breakout: "突破（未过热）",
    breakout_overheated: "突破但过热",
    pullback_in_uptrend: "上升趋势中的回踩",
    deep_dip: "深跌",
  };

  const EVIDENCE_LABEL = {
    dates: "覆盖交易日", prospective_dates: "前瞻交易日", history_dates: "历史交易日",
    price_coverage: "价格覆盖率", hit_rate_ci: "命中率置信区间", hit_rate_c: "命中率",
    signed_residual_ci: "有向残差置信区间",
  };
  const evidenceLabel = key => EVIDENCE_LABEL[key] || "其他证据条件";

  function renderAddSide() {
    const card = document.getElementById("add-side-card");
    const body = document.getElementById("add-side-body");
    if (!card || !body) return;
    const data = safe(DATA, "add_side");
    if (!data) { card.style.display = "none"; return; }
    card.style.display = "";

    const counts = data.counts || {};
    const rows = data.rows || [];
    const parts = [];

    if (data.pending) {
      parts.push(`<div class="empty-state">加仓读数待下次盘前更新</div>`);
    } else {
      const chipIcon = { all: "ic-layers", candidate: "ic-check", wait: "ic-clock", reject: "ic-slash" };
      const filterBtn = (key, label, count, cls, pressed) =>
        `<button type="button" class="add-chip ${cls}" data-add-filter="${key}" aria-pressed="${pressed}">` +
        `${uiIcon(chipIcon[key] || "ic-target", "add-chip-ic")}<span class="add-chip-k">${label}</span><b>${count}</b></button>`;
      parts.push(`<div class="add-counts" role="group" aria-label="按加仓判定筛选">` +
        filterBtn("all", "全部读数", rows.length, "is-all", "true") +
        filterBtn("candidate", ADD_VERDICT_LABEL.candidate, counts.candidate ?? 0, "is-candidate", "false") +
        filterBtn("wait", ADD_VERDICT_LABEL.wait, counts.wait ?? 0, "is-wait", "false") +
        filterBtn("reject", ADD_VERDICT_LABEL.reject, counts.reject ?? 0, "is-reject", "false") +
        (data.cold_start ? `<span class="add-chip is-cold">${uiIcon("ic-shield", "add-chip-ic")}<span class="add-chip-k">冷启动</span><b>半仓</b></span>` : "") +
        `</div>`);
      if (data.why_no_candidate) {
        parts.push(`<p class="add-why" title="今天没有候选的原因">${highlightKeywords(escapeHtml(data.why_no_candidate))}</p>`);
      }
    }

    const families = data.families || [];
    if (families.length) {
      parts.push(`<div class="sub-block-head">证据家族进度 <span class="muted">${families.length} 组</span></div>`);
      parts.push(`<div class="add-families">` + families.map(row => {
        const label = ADD_FAMILY_LABEL[row.name] || row.name;
        const progress = row.progress;
        const pctDone = progress && progress.need > 0 && progress.have != null
          ? Math.min(100, Math.round(progress.have / progress.need * 100)) : (row.active ? 100 : 0);
        const formatProgress = progress?.counter === "price_coverage" ? value => fixed(value, 2) : numText;
        const detail = row.active ? "已激活"
          : progress ? `${evidenceLabel(progress.counter)} ${formatProgress(progress.have)}/${formatProgress(progress.need)}`
          : (row.blockers || []).map(evidenceLabel).join("、") || "预热中";
        const bar = progress || row.active
          ? `<span class="add-family-bar"><i style="width:${pctDone}%"></i></span>` : "";
        return `<div class="add-family${bar ? "" : " is-blocked"}">` +
          `<span class="add-family-name">${escapeHtml(label)}</span>` + bar +
          `<span class="add-family-detail ${row.active ? "is-on" : ""}">${escapeHtml(detail)}</span>` +
          `</div>`;
      }).join("") + `</div>`);
    }

    if (rows.length) {
      parts.push(`<div class="sub-block-head">今天的读数 <span class="muted" id="add-rows-count">${rows.length} / ${rows.length}</span></div>`);
      parts.push(`<div class="table-wrap"><table class="holdings-table add-table candidates"><thead><tr>` +
        `<th class="txt">标的</th><th class="txt">判定</th><th class="txt">依据与条件</th><th class="num">距 20 日高</th>` +
        `</tr></thead><tbody>` + rows.map((row, idx) => {
          const pct = row.pct_from_high;
          const vKey = row.verdict || "wait";
          const vLabel = ADD_VERDICT_LABEL[vKey] || vKey || DASH;
          const vState = vKey === "candidate" ? "positive" : vKey === "reject" ? "elevated" : "neutral";
          const whyText = row.why || "待更新";
          const needsText = row.needs || "待更新";
          const popTitle = escapeHtml(`${row.ticker || DASH} · ${vLabel}`);
          const popBody = escapeHtml(`依据：${whyText}\n触发条件：${needsText}`);
          const snippet = whyText.length > 34 ? whyText.slice(0, 34) + "…" : whyText;
          return `<tr class="add-cand-row" tabindex="0" role="button" aria-haspopup="dialog" data-verdict="${escapeHtml(vKey)}" data-add-idx="${idx}">` +
            `<td class="txt"><span class="ticker">${escapeHtml(row.ticker || DASH)}</span></td>` +
            `<td class="txt"><span class="matrix-status ${vState}">${escapeHtml(vLabel)}</span></td>` +
            `<td class="txt add-why-cell"><div class="add-why-row"><span class="add-why-snip">${escapeHtml(snippet)}</span>` +
            `<button type="button" class="inline-detail-btn btn btn--secondary btn--sm" data-pop-title="${popTitle}" data-pop-body="${popBody}" data-add-open="${idx}" aria-label="查看 ${escapeHtml(row.ticker || DASH)} 依据">查看依据</button></div></td>` +
            `<td class="num">${pct == null ? DASH : `${pct > 0 ? "+" : ""}${fixed(Number(pct), 2)}%`}</td></tr>`;
        }).join("") + `</tbody></table></div>`);
    }

    const hitRate = value => {
      const rate = finiteNumber(value);
      return rate == null ? DASH : `${fixed(rate * 100, 1)}%`;
    };
    const study = data.shapes;
    if (study && study.shapes) {
      const horizons = ["t1", "t5", "t20"];
      const cell = triple => {
        if (!triple) return DASH;
        const mean = finiteNumber(triple[2]);
        const meanText = mean == null ? DASH : `${mean > 0 ? "+" : ""}${fixed(mean, 2)}%`;
        return `${hitRate(triple[1])}<span class="muted"> ${meanText}</span>`;
      };
      // Default-visible horizontal bar chart for T+5 directional hit rate across entry shapes
      const baseT5 = finiteNumber(study.baseline?.t5?.[1]);
      const shapeBars = Object.keys(ADD_SHAPE_LABEL)
        .filter(name => study.shapes[name])
        .map(name => {
          const t5 = study.shapes[name].t5;
          const rate = finiteNumber(t5?.[1]);
          const pct = rate == null ? 0 : (rate < 0 ? 0 : rate > 1 ? 100 : rate * 100);
          const tone = rate == null ? "" : (baseT5 != null && rate > baseT5 + 0.03 ? "pos" : baseT5 != null && rate < baseT5 - 0.03 ? "neg" : "");
          return `<div class="plan-shape-row"><span class="ps-lbl">${escapeHtml(ADD_SHAPE_LABEL[name])}</span>` +
            `<span class="ps-track">${baseT5 != null ? `<i class="ps-base" style="left:${(baseT5 * 100).toFixed(1)}%"></i>` : ""}` +
            `<i class="ps-fill ${tone}" style="width:${pct.toFixed(1)}%"></i></span>` +
            `<span class="ps-val ${tone}">${hitRate(rate)}</span></div>`;
        }).join("");
      if (shapeBars) {
        parts.push(`<div class="sub-block-head">入场形态 T+5 命中率对比 <span class="muted">${study.names || DASH} 只票 · 竖线为随机基线 ${hitRate(baseT5)}</span></div>` +
          `<div class="plan-shape-bars" id="plan-shape-viz" role="img" aria-label="入场形态 T+5 命中率横条图">${shapeBars}</div>`);
      }

      const bodyRows = Object.keys(ADD_SHAPE_LABEL)
        .filter(name => study.shapes[name])
        .map(name => `<tr><td class="txt">${escapeHtml(ADD_SHAPE_LABEL[name])}</td>` +
          horizons.map(h => `<td class="num">${cell(study.shapes[name][h])}</td>`).join("") + `</tr>`)
        .join("");
      const baseRow = `<tr class="add-baseline"><td class="txt">基线 · 随便哪一天</td>` +
        horizons.map(h => `<td class="num">${cell((study.baseline || {})[h])}</td>`).join("") + `</tr>`;
      parts.push(`<details class="reading-fold"><summary>入场形态历史命中率明细 <span class="muted">T+1 / T+5 / T+20</span></summary>`);
      parts.push(`<div class="table-wrap"><table class="holdings-table add-table"><thead><tr>` +
        `<th class="txt">形态</th><th class="num">T+1</th><th class="num">T+5</th><th class="num">T+20</th>` +
        `</tr></thead><tbody>${bodyRows}${baseRow}</tbody></table></div>`);
      parts.push(`<div class="caveat-row"><span class="caveat-chip">样本重叠</span><span class="caveat-chip">幸存者偏差</span><span class="caveat-chip">单一上行阶段</span><span class="caveat-note">历史形态统计仅作对照，不作为独立入场信号</span></div></details>`);
    }

    const track = data.track_record || {};
    const trackParts = Object.entries(track)
      .filter(([, seat]) => seat && seat.settled)
      .map(([action, seat]) =>
        `${escapeHtml(actionLabel(action))} ${hitRate(seat.hit_rate)} ` +
        `<span class="muted">(${seat.win}胜/${seat.loss}负${seat.flat ? `/持平${seat.flat}` : ""}, n=${seat.settled})</span>`);
    if (trackParts.length) {
      parts.push(`<p class="chart-hint"><b>历史命中率</b>（T+1）：${trackParts.join(" · ")}</p>`);
    }

    body.innerHTML = parts.join("");
    if (typeof body.querySelectorAll !== "function") return;

    // Wire interactive status filter tiles + candidate drawer
    const openAddDrawer = (idx, trigger) => {
      const row = rows[idx];
      if (!row || !window.ClawockDrawer) return;
      const vKey = row.verdict || "wait";
      const vLabel = ADD_VERDICT_LABEL[vKey] || vKey || DASH;
      const pct = row.pct_from_high;
      const pctText = pct == null ? DASH : `${pct > 0 ? "+" : ""}${fixed(Number(pct), 2)}%`;
      const html = `<div class="drw-meta-grid">` +
        `<div class="drw-stat"><span>判定</span><b>${escapeHtml(vLabel)}</b></div>` +
        `<div class="drw-stat"><span>距 20 日高</span><b>${escapeHtml(pctText)}</b></div>` +
        `</div>` +
        `<section class="drw-sec"><h4>完整依据</h4><p>${highlightKeywords(escapeHtml(row.why || "待更新"))}</p></section>` +
        `<section class="drw-sec"><h4>触发条件</h4><p>${highlightKeywords(escapeHtml(row.needs || "待更新"))}</p></section>` +
        `<div class="drw-actions"><button type="button" class="overview-jump btn btn--ghost" data-jump-tab="drill">去持仓页核对仓位 →</button></div>`;
      window.ClawockDrawer.open({
        kicker: "加仓候选 · 今天的读数",
        title: `${row.ticker || DASH} · ${vLabel}`,
        html,
        trigger,
      });
    };
    const filterBtns = [...body.querySelectorAll("[data-add-filter]")];
    const applyAddFilter = verdict => {
      filterBtns.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.addFilter === verdict)));
      let visible = 0;
      body.querySelectorAll("tr.add-cand-row").forEach(tr => {
        const match = verdict === "all" || tr.dataset.verdict === verdict;
        tr.hidden = !match;
        if (match) visible++;
      });
      const countLabel = document.getElementById("add-rows-count");
      if (countLabel) countLabel.textContent = `${visible} / ${rows.length}`;
    };
    filterBtns.forEach(btn => btn.addEventListener("click", () => applyAddFilter(btn.dataset.addFilter)));
    body.querySelectorAll("tr.add-cand-row").forEach(tr => {
      const idx = Number(tr.dataset.addIdx);
      tr.addEventListener("click", e => {
        const btn = e.target.closest("[data-add-open]");
        openAddDrawer(idx, btn || tr);
      });
      tr.addEventListener("keydown", e => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openAddDrawer(idx, tr);
        }
      });
    });
  }

  const wlExpandedGroups = new Set();
  const planContextTickers = new Set();

  function renderWatchLevels() {
    const card = document.getElementById("watch-levels-card");
    const list = document.getElementById("watch-levels-list");
    const ctxBar = document.getElementById("plan-context-bar");
    if (!card || !list) return;
    planContextTickers.clear();
    const { date, planId, decisionsCount, rows } = computeWatchRows();
    const daily = (safe(DATA, "daily_actions") || []).filter(view => view.lines.length);
    const groups = daily.map((view, gIdx) => {
      const gKey = `${view.market || ""}:${view.session || gIdx}`;
      const isOpen = wlExpandedGroups.has(gKey);
      const title = escapeHtml(view.market.toUpperCase() + " " + view.session);
      const head = view.lines.slice(0, 3).map(line => `<li>${escapeHtml(line)}</li>`).join("");
      const rest = view.lines.slice(3);
      const extra = rest.map(line => `<li class="wl-extra"${isOpen ? "" : " hidden"}>${escapeHtml(line)}</li>`).join("");
      const more = rest.length
        ? `<button type="button" class="wl-more-btn btn btn--ghost btn--sm" aria-expanded="${isOpen ? "true" : "false"}" data-wl-group="${gIdx}" data-wl-key="${escapeHtml(gKey)}" data-wl-count="${rest.length}">${isOpen ? `收起其余 ${rest.length} 条` : `显示其余 ${rest.length} 条`}</button>`
        : "";
      return `<section class="wl-session" data-wl-group="${gIdx}"><h4>${title}</h4><ul>${head}${extra}</ul>${more}</section>`;
    }).join("");
    if (list.dataset && list.dataset.wlWired !== "1" && typeof list.addEventListener === "function") {
      list.dataset.wlWired = "1";
      list.addEventListener("click", event => {
        const btn = event.target.closest(".wl-more-btn");
        if (!btn) return;
        const sec = btn.closest(".wl-session");
        if (!sec) return;
        const open = btn.getAttribute("aria-expanded") !== "true";
        const key = btn.dataset.wlKey || "";
        if (key) {
          if (open) wlExpandedGroups.add(key);
          else wlExpandedGroups.delete(key);
        }
        btn.setAttribute("aria-expanded", open ? "true" : "false");
        sec.querySelectorAll(".wl-extra").forEach(li => { li.hidden = !open; });
        const count = btn.dataset.wlCount || "";
        btn.textContent = open ? `收起其余 ${count} 条` : `显示其余 ${count} 条`;
      });
    }
    if (!daily.length && !rows.length) {
      if (ctxBar) { ctxBar.hidden = true; ctxBar.innerHTML = ""; }
      card.style.display = "none";
      return;
    }
    card.style.display = "";
    const dateEl = document.getElementById("watch-levels-date");
    if (dateEl) dateEl.textContent = date ? `${date} 计划` : "待更新";

    const fmtVal = (r, v) => r.isPct ? fmtPct(v, 1) : fmtMoney(v, r.ccy);
    const fmtDist = r => {
      if (r.cur == null) return { cls: "far", txt: "待更新" };
      const warn = r.fired || r.ad < 2;
      const cls = warn ? "near" : r.ad < 5 ? "mid" : "far";
      const distTxt = r.isPct ? `${r.dist >= 0 ? "+" : ""}${fixed(r.dist, 1)} 个百分点` : fmtPct(r.dist, 1);
      return { cls, txt: `${distTxt}${r.fired ? " 已触发" : warn ? " 临近" : ""}` };
    };
    const is20dLow = r => /(^|_)20d_low\b/i.test(r.key || "") || r.label === "20日 低点";
    const is20dHigh = r => /(^|_)20d_high\b/i.test(r.key || "") || r.label === "20日 高点";
    const isInvalid = r => /invalid/i.test(r.key || "");
    const shortLbl = r => {
      if (is20dLow(r)) return "20日低";
      if (is20dHigh(r)) return "20日高";
      if (isInvalid(r)) return "失效";
      if (r.label === "day 低点") return "当日低";
      if (r.label === "float loss") return "浮亏";
      if (r.label === "preposition entry") return "入场";
      return r.label;
    };

    const numRows = rows.filter(r => r.numeric);
    const condRows = rows.filter(r => !r.numeric);
    const byWho = new Map();
    numRows.forEach(r => {
      const k = String(r.who || "").trim();
      if (!byWho.has(k)) byWho.set(k, []);
      const bucket = byWho.get(k);
      // Deduplicate identical (who, val, ccy) entries (e.g. trigger + preposition entry at the same price).
      if (!bucket.some(x => x.val === r.val && x.ccy === r.ccy && x.isPct === r.isPct)) {
        bucket.push(r);
      }
    });

    const bearSet = new Set((safe(DATA, "bear_cases") || []).map(c => String(c.ticker || "").toUpperCase()));
    const isMacroWho = w => /^(账面|恒科|恒指|SPX|NDX)/.test(w);
    const focusEntries = [];
    for (const [who, items] of byWho.entries()) {
      const upper = who.toUpperCase();
      if (isMacroWho(who)) continue;
      if (bearSet.has(upper) || items.length >= 3) {
        focusEntries.push({ who, upper, items });
      }
    }
    const hoisted = focusEntries.slice(0, 2);
    hoisted.forEach(e => planContextTickers.add(e.upper));

    const buildLevelSpecs = items => items.map(r => {
      const distHtml = r.cur != null
        ? (() => {
          const d = fmtDist(r);
          return ` <span class="wl-dist ${d.cls}">(${escapeHtml(d.txt)})</span>`;
        })()
        : "";
      return {
        isPct: Boolean(r.isPct),
        html: `${escapeHtml(shortLbl(r))} ${escapeHtml(fmtVal(r, r.val))}${distHtml}`,
      };
    });

    const joinLevelSpecs = specs => specs.map((s, i) => {
      if (i === 0) return s.html;
      const sep = specs[i - 1].isPct !== s.isPct ? " / " : " · ";
      return `${sep}${s.html}`;
    }).join("");

    if (ctxBar) {
      if (hoisted.length) {
        const metaParts = [];
        const cleanPlanId = planId ? String(planId).replace(/-plan$/i, "") : "";
        if (cleanPlanId && cleanPlanId !== date) {
          const shortPlanId = /^\d{4}-\d{2}-\d{2}$/.test(cleanPlanId) ? `计划 ${cleanPlanId.slice(5)}` : cleanPlanId;
          metaParts.push(shortPlanId);
        }
        if (decisionsCount != null) metaParts.push(`${decisionsCount} 条决策`);
        const ctxRows = hoisted.map(({ who, items }) => {
          const lead = items[0];
          const curTxt = lead.cur != null ? `<span class="plan-ctx-kv">现 <b>${escapeHtml(fmtVal(lead, lead.cur))}</b></span>` : "";
          const specs = buildLevelSpecs(items).map(s => `<span class="plan-ctx-kv">${s.html}</span>`).join("");
          return `<div class="plan-ctx-row">`
            + `<span class="plan-ctx-tk">${escapeHtml(who)}</span>`
            + curTxt + specs
            + `</div>`;
        }).join("");
        ctxBar.innerHTML = `<div class="plan-ctx-head"><span>计划上下文</span>`
          + (metaParts.length ? `<span class="muted">${escapeHtml(metaParts.join(" · "))}</span>` : "")
          + `</div>${ctxRows}`;
        ctxBar.hidden = false;
      } else {
        ctxBar.hidden = true;
        ctxBar.innerHTML = "";
      }
    }

    const mainRows = [];
    const low20Refs = [];
    for (const [who, items] of byWho.entries()) {
      if (planContextTickers.has(who.toUpperCase())) continue;
      if (items.length === 1 && is20dLow(items[0])) {
        low20Refs.push(items[0]);
      } else if (items.length === 1) {
        const r = items[0];
        const d = fmtDist(r);
        const curHtml = r.cur != null ? `<span class="wl-cur">现 ${escapeHtml(fmtVal(r, r.cur))}</span>` : `<span class="wl-cur"></span>`;
        mainRows.push(`<div class="wl-row"><span class="wl-who">${escapeHtml(who)}</span>`
          + `<span class="wl-label">${escapeHtml(shortLbl(r))}</span>`
          + `<span class="wl-target">${escapeHtml(fmtVal(r, r.val))}</span>${curHtml}`
          + `<span class="wl-dist ${d.cls}">${escapeHtml(d.txt)}</span></div>`);
      } else {
        const lead = items[0];
        const specsHtml = joinLevelSpecs(buildLevelSpecs(items));
        const curHtml = lead.cur != null ? `<span class="wl-cur">现 ${escapeHtml(fmtVal(lead, lead.cur))}</span>` : `<span class="wl-cur"></span>`;
        mainRows.push(`<div class="wl-row wl-merged"><span class="wl-who">${escapeHtml(who)}</span>`
          + `<span class="wl-target-mix">${specsHtml}</span>${curHtml}</div>`);
      }
    }

    const low20Html = low20Refs.length
      ? `<div class="sub-block-head wl-sub-head">20日低点参考</div>` + low20Refs.map(r => {
        const d = fmtDist(r);
        const curHtml = r.cur != null ? `<span class="wl-cur">现 ${escapeHtml(fmtVal(r, r.cur))}</span>` : `<span class="wl-cur"></span>`;
        return `<div class="wl-row wl-ref-row"><span class="wl-who">${escapeHtml(r.who)}</span>`
          + `<span class="wl-target">${escapeHtml(fmtVal(r, r.val))}</span>${curHtml}`
          + `<span class="wl-dist ${d.cls}">${escapeHtml(d.txt)}</span></div>`;
      }).join("")
      : "";

    const condByWho = new Map();
    condRows.forEach(r => {
      const k = String(r.who || "").trim();
      if (!condByWho.has(k)) condByWho.set(k, []);
      if (!condByWho.get(k).includes(r.cond)) condByWho.get(k).push(r.cond);
    });
    const condHtml = Array.from(condByWho.entries()).map(([who, vals]) =>
      `<div class="wl-row wl-cond"><span class="wl-who">${escapeHtml(who)}</span>`
      + `<span class="wl-cond-txt">${escapeHtml(vals.join(" · "))}</span></div>`
    ).join("");

    list.innerHTML = groups + mainRows.join("") + low20Html + condHtml;
  }

  // 诚实自评卡 — 把这轮做的诚实层(风险调整判决 / catalyst 纪律 / 辩论决断 / 因子 CI)聚一处
  function renderHonesty() {
    const card = document.getElementById("honesty-card");
    const el = document.getElementById("honesty-body");
    if (!card || !el) return;
    card.classList.remove("is-pending");
    const metrics = safe(DATA, "decision_metrics") || {};
    const delta = safe(DATA, "decision_delta") || {};
    const dm = safe(DATA, "debate_metrics");
    const drv = metrics.by_driver || {};
    if (!metrics.raw_decisions) { card.style.display = "none"; return; }
    const row = (label, val, color) =>
      `<div class="u-display-flex u-justify-content-space-between u-gap-s3 u-padding-s1-0 u-divider-bottom">`
      + `<span class="u-ink-text-dim">${label}</span>`
      + `<span class="u-font-family-mono u-align-right u-ink-data" style="--data-color:${color || 'var(--text)'}">${val}</span></div>`;
    const rows = [];
    const active = metrics.active || {};
    if (active.avg_benefit_pct != null) {
      const ci = active.cluster_ci95 ? ` [${fixed(active.cluster_ci95[0], 2)}, ${fixed(active.cluster_ci95[1], 2)}]` : "";
      rows.push(row("主动 episode 平均方向分", `${active.avg_benefit_pct >= 0 ? "+" : ""}${fixed(active.avg_benefit_pct, 2)}%${ci} · n=${active.n_episodes}`,
        active.avg_benefit_pct >= 0 ? "var(--green)" : "var(--red)"));
    }
    // 同一队列的两行:这里曾把 30d 的平均收益和 episode_backtest 的**全量**资金加权
    // 并排显示,窗口不同、符号相反(-2.36% vs +0.83%),读者会当成"大仓位的 call 更准"。
    // 两行必须同源同窗;全量口径归金额曲线,那张图自己标了。
    // The two books' capital is in different currencies. The server converts each
    // leg to USD before weighting (#3425); the label says so rather than letting
    // the reader assume HKD and USD were added at face value.
    if (active.capital_weighted_benefit_pct != null)
      rows.push(row("资金加权平均方向分（USD）", `${active.capital_weighted_benefit_pct >= 0 ? "+" : ""}${fixed(active.capital_weighted_benefit_pct, 2)}%`,
        active.capital_weighted_benefit_pct >= 0 ? "var(--green)" : "var(--red)"));
    rows.push(row("今日决策变化", `新增 ${(delta.new || []).length} · 修改 ${(delta.changed || []).length} · 触发 ${(delta.triggered || []).length} · override ${(delta.active_overrides || []).length}`, "var(--text-dim)"));
    if (dm && dm.decisiveness_pct != null)
      rows.push(row("辩论得出结论的比例", `${dm.decisiveness_pct}% · 其余默认 HOLD`, "var(--text-dim)"));
    // 幅度校准（#1159）。这一行的价值全在它的符号：方向判对、幅度系统性夸大的账本，
    // 命中率那几格照样好看，而这里是负的 —— 卡上没有第二个数看得出这件事。
    // `expected_move_pct` 是选填字段，所以先是一条覆盖率序列。
    const mag = safe(DATA, "magnitude_metrics");
    if (mag && mag.decisions)
      rows.push(row("幅度校准",
        mag.mean_error_pct == null
          ? `填了预期 ${mag.with_expected_move}/${mag.decisions} · 还没有可打分的 t1`
          : `填了预期 ${mag.with_expected_move}/${mag.decisions} · 平均偏差 `
            + `${mag.mean_error_pct > 0 ? "+" : ""}${fixed(mag.mean_error_pct, 1)}% · n=${mag.scored_t1}`,
        "var(--text-dim)"));
    const fe = [];
    // Every driver the ledger buckets, not a fixed list: risk_rule and
    // sentiment were added after this card and vanished from it (#2197).
    Object.keys(drv).sort().forEach(k => {
      const e = drv[k]; if (!e || e.win_rate == null) return;
      const ci = e.cluster_ci95, band = ci ? `[${fixed(ci[0], 1)}–${fixed(ci[1], 1)}]` : "";
      fe.push(`${k} ${e.win_rate == null ? DASH : fixed(e.win_rate * 100) + "%"} ${band}`);
    });
    if (fe.length) rows.push(row("消息源 edge", fe.join(" · "), "var(--text-dim)"));
    el.innerHTML = rows.join("");
    card.style.display = "";
  }

  function labelCompactRows() {
    for (const table of document.querySelectorAll(".panel.active :is(#quant-table, #t0-table, .add-table)")) {
      const headings = [...table.tHead.rows[0].cells].map(th => th.textContent.trim());
      for (const row of table.tBodies[0].rows) {
        for (const cell of row.cells) {
          cell.dataset.heading = headings[cell.cellIndex];
          if (cell.textContent.trim() === DASH && !cell.children.length) cell.textContent = "待更新";
        }
      }
    }
  }

  const TAB_RENDERERS = {
    drill: [
      renderBook, renderAddCampaign, renderShadowPortfolioCard,
    ],
    risk: [
      renderRiskGuardrail, renderExposure, renderRiskMetrics, renderLevRegime,
      renderReentryRadar, renderBreakevenMath, renderHistoricalExtremes,
    ],
    market: [
      renderQuantSignals, renderT0Setups, renderCatalysts, renderInfluencer,
      renderNewsDigest, renderMacro, renderPeerDivergence, renderSectorContext, labelCompactRows,
    ],
    plan: [
      renderAddSide, renderWatchLevels, renderPlanTimeline,
      renderBearCases, renderHiddenConcentration, renderPlanReview, labelCompactRows,
    ],
    reflect: [
      renderHonesty, renderBehavioralReview, renderDecisionAudit, renderCalibBadge,
      renderPlanReview, renderCalibByTrigger, renderCalibByDriver,
      renderDecisionTraces, renderReflectKpi, renderDelta, renderDebates,
      renderDecisionMap, renderLedger,
    ],
  };
  // 首屏缩略走势：主数（总盈亏 = 已实现 + 浮动）自己的历史。
  function renderDelta() {
    const tbody = document.getElementById("delta-tbody");
    const d = safe(DATA, "delta");
    if (!d) {
      tbody.innerHTML = '<tr><td colspan="3" class="muted">暂无区间变化数据。</td></tr>';
      return;
    }
    const rows = [
      ["当日", safe(d, "us", "today_pct"), safe(d, "hk", "today_pct")],
      ["7 日", safe(d, "us", "7d_pct"), safe(d, "hk", "7d_pct")],
      ["30 日", safe(d, "us", "30d_pct"), safe(d, "hk", "30d_pct")],
    ];
    tbody.innerHTML = rows.map(([label, u, h]) => `
      <tr>
        <td>${label}</td>
        <td class="${pnlClass(u)}">${label === "当日" ? `${deltaSession(d, "us").text}<div class="muted">${deltaSession(d, "us").date}</div>` : fmtPct(u)}</td>
        <td class="${pnlClass(h)}">${label === "当日" ? `${deltaSession(d, "hk").text}<div class="muted">${deltaSession(d, "hk").date}</div>` : fmtPct(h)}</td>
      </tr>
    `).join("");
  }

  // 敞口卡：一腿一栏，集中度、杠杆占比和板块分布读的是同一本账。
  // 板块占比只在腿内比较 —— USD 与 HKD 不相加，旧的合并饼图把两种货币的
  // 金额放进同一个分母，美股 95% 的航天板块画成了一条细缝。
  function renderExposure() {
    const conc = safe(DATA, "concentration") || {};
    const lev = safe(DATA, "leveraged_etf") || {};
    const sectors = safe(DATA, "sector_exposure") || {};
    const pctText = v => (v == null ? DASH : `${fixed(v, 1)}%`);
    const SEG_TONES = ["var(--viz-1)", "var(--viz-2)", "var(--viz-3)", "var(--viz-4)", "var(--viz-5)", "var(--viz-6)"];
    [["us", "us_pct"], ["hk", "hk_pct"]].forEach(([leg, levKey]) => {
      const el = document.getElementById(`expo-${leg}`);
      if (!el) return;
      const c = conc[leg] || {};
      const valuation = c.valuation;
      const basis = el.querySelector(".expo-valuation");
      if (basis) {
        basis.textContent = valuation
          ? `成本结转 ${valuation.cost_count} 只（${pctText(valuation.cost_carried_pct)}）；无法估值 ${valuation.unavailable_count} 只。`
            + ((valuation.cost_count || valuation.unavailable_count) ? "权重含成本结转或缺口。" : "均为账本报价估值。")
          : "估值依据未提供";
      }
      const basisDetails = el.querySelector(".expo-valuation-details");
      const valBtn = document.getElementById(`expo-${leg}-val-btn`);
      if (valBtn) valBtn.hidden = !valuation;
      if (basisDetails) {
        basisDetails.querySelector("ul").innerHTML = (valuation?.rows || []).map(r =>
          `<li>${escapeHtml(r.ticker)}：${escapeHtml(r.label)}${r.source ? " · " + escapeHtml(r.source) : ""}${r.session ? " · " + escapeHtml(r.session) : ""}</li>`
        ).join("");
      }
      const verdict = c.verdict || {};
      const level = String(verdict.level || "").toLowerCase();
      const state = level === "healthy" || level === "normal" ? "normal"
        : level === "danger" || level === "critical" ? "critical"
          : level === "moderate" || level === "concentrated" || level === "elevated" ? "elevated"
            : "neutral";
      const badge = el.querySelector(".expo-verdict");
      badge.textContent = stripEmoji(verdict.label) || DASH;
      badge.dataset.state = state;
      el.querySelector('[data-k="hhi"]').textContent = c.hhi == null ? DASH : fixed(c.hhi, 3);
      el.querySelector('[data-k="top2"]').textContent = c.top2 == null ? DASH : pctText(c.top2 * 100);
      const levEl = el.querySelector('[data-k="lev"]');
      const lv = lev[levKey];
      levEl.textContent = pctText(lv);
      levEl.className = lv == null ? "" : (lv >= 50 ? "neg" : (lv >= 25 ? "warn-text" : ""));
      const rows = (sectors[leg] || []).filter(r => Number.isFinite(Number(r.pct)))
        .slice().sort((x, y) => Number(y.pct) - Number(x.pct));
      const stack = document.getElementById(`expo-stack-${leg}`);
      if (stack) {
        stack.innerHTML = rows.length
          ? rows.map((r, idx) => {
            const w = Math.max(2, Math.min(100, Number(r.pct)));
            // The full-size sector button below owns the same tooltip for all inputs.
            return `<span class="expo-seg u-flex-data u-fill-data" aria-hidden="true" data-sector-trigger="expo-${leg}-${idx}" style="--data-flex:${w.toFixed(2)} 0 0;--data-background:${SEG_TONES[idx % SEG_TONES.length]}"></span>`;
          }).join("")
          : "";
      }
      el.querySelector(".expo-sectors").innerHTML = rows.length
        ? rows.map((r, idx) => {
          const tickers = (r.tickers || []).join(" · ");
          const popTitle = escapeHtml(`${r.sector || DASH} · ${pctText(Number(r.pct))}`);
          const popBody = escapeHtml(`标的：${tickers || DASH}\n杠杆 ETF 占比：${pctText(lv)}`);
          return `<li><button type="button" class="expo-sector-btn btn btn--ghost" id="expo-${leg}-${idx}" data-pop-title="${popTitle}" data-pop-body="${popBody}"><span class="expo-sector-name"><i class="expo-dot u-fill-data" style="--data-background:${SEG_TONES[idx % SEG_TONES.length]}" aria-hidden="true"></i>${escapeHtml(r.sector || DASH)}</span>`
            + `<span class="expo-bar" aria-hidden="true"><i style="--w:${Math.max(0, Math.min(100, Number(r.pct))).toFixed(1)}%"></i></span>`
            + `<span class="expo-sector-pct">${pctText(Number(r.pct))}</span></button></li>`;
        }).join("")
        : `<li class="empty-state">这一腿没有板块数据</li>`;
    });
    const foot = document.getElementById("expo-foot");
    if (foot) {
      const tk = lev.tickers || [];
      foot.innerHTML = `杠杆 ETF 合计 <b class="${lev.combined_pct >= 50 ? "neg" : (lev.combined_pct >= 25 ? "warn-text" : "")}">${pctText(lev.combined_pct)}</b>`
        + (tk.length ? ` · ${tk.map(escapeHtml).join(", ")}` : "");
    }
    if (typeof window.ClawockDragRank === "function") {
      window.ClawockDragRank(document.getElementById("expo-legs"), "clawock:risk-expo-order");
    }
  }

  function updateChangesSummaryMeta() {
    const el = document.getElementById("changes-summary-meta");
    if (!el) return;
    const movers = (safe(DATA, "today_movers") || []).slice().sort((a, b) =>
      Math.abs(b.today_change_pct || 0) - Math.abs(a.today_change_pct || 0)
    );
    const anoms = (safe(DATA, "anomalies") || []);
    const parts = [];
    if (movers.length) parts.push(`${movers.length} 异动`);
    if (anoms.length) parts.push(`${anoms.length} 异常`);
    if (el.dataset) el.dataset.hasAnom = anoms.length ? "1" : "";
    const text = parts.length ? parts.join(" · ") : "今日无异动";
    if (!movers.length && !anoms.length) {
      el.textContent = text;
      return;
    }
    const vals = movers.slice(0, 6).map(m => Number(m.today_change_pct) || 0);
    const logVals = vals.map(v => Math.log1p(Math.abs(v)));
    const maxLog = Math.max(Math.log1p(15), ...logVals);
    const shapes = vals.map((v, i) => {
      const h = Math.max(3, Math.min(12, Math.round((logVals[i] / maxLog) * 12)));
      const x = 2 + i * 5;
      const stroke = v >= 0 ? "var(--positive)" : "var(--negative)";
      return `<line x1="${x}" y1="${14 - h}" x2="${x}" y2="14" stroke="${stroke}" stroke-width="2" stroke-linecap="round"/>`;
    });
    const moverW = vals.length ? (2 + (vals.length - 1) * 5 + 2) : 0;
    const dots = anoms.slice(0, 6);
    let dotW = 0;
    if (dots.length) {
      const startX = moverW ? moverW + 6 : 3;
      const cols = dots.length <= 3 ? dots.length : Math.ceil(dots.length / 2);
      dots.forEach((a, i) => {
        const col = i % cols;
        const row = dots.length <= 3 ? 0 : Math.floor(i / cols);
        const cx = startX + col * 5;
        const cy = dots.length <= 3 ? 8 : (row === 0 ? 5 : 11);
        const fill = (a.severity === "high" || a.severity === "critical") ? "var(--negative)" : "var(--warning)";
        shapes.push(`<circle cx="${cx}" cy="${cy}" r="1.6" fill="${fill}"/>`);
      });
      dotW = (cols - 1) * 5 + 4;
    }
    const svgW = Math.max(12, (moverW ? moverW + (dotW ? 6 + dotW : 0) : dotW) + 2);
    el.innerHTML = `<svg class="fold-spark" width="${svgW}" height="16" viewBox="0 0 ${svgW} 16" aria-hidden="true">${shapes.join("")}</svg>`
      + `<span${anoms.length ? ' class="fold-meta-warn"' : ""}>${escapeHtml(text)}</span>`;
  }

  function renderAnomalies() {
    // peer_divergence now has its own 同行背离 card (Market tab) — not in anomalies anymore
    const list = (safe(DATA, "anomalies") || []);
    const wrap = document.getElementById("anomaly-list");
    const cntEl = document.getElementById("anom-count");
    if (cntEl) cntEl.textContent = list.length ? `(${list.length})` : "";
    if (typeof updateChangesSummaryMeta === "function") updateChangesSummaryMeta();
    if (!list.length) {
      wrap.innerHTML = '<div class="empty-state">暂无异常</div>';
      return;
    }
    wrap.innerHTML = list.map(a => {
      const sev = escapeHtml(a.severity || "medium");
      return `
        <div class="anomaly ${sev}">
          <span class="icon" aria-hidden="true"></span>
          <div class="body">
            <span class="ticker">${escapeHtml(a.ticker || DASH)}</span>
            <span class="muted"> · ${escapeHtml(({ high_weight_loss: "重仓亏损", leveraged_etf_stop: "杠杆基金止损" })[a.type] || "风险提示")}</span>
            <div class="detail">${escapeHtml(a.detail || "")}</div>
          </div>
        </div>
      `;
    }).join("");
  }

  function renderSectorContext() {
    const wrap = document.getElementById("sector-context");
    if (!wrap) return;
    const ctx = safe(DATA, "market_context") || {};
    const sectors = ctx.sectors || [];
    const asof = document.getElementById("sector-context-asof");
    const closes = ctx._sessions || {};
    const quoted = safe(DATA, "build_status", "markets") || {};
    const parts = [["hk", "港股"], ["us", "美股"]].filter(([m]) => closes[m])
      .map(([m, name]) => `${name} ${closes[m].slice(5)} 收盘`);
    const behind = [["hk", "港股"], ["us", "美股"]].filter(([m]) => {
      const now = quoted[m] && quoted[m].newest_quote_session;
      return closes[m] && now && now > closes[m];
    }).map(([m, name]) => `${name} ${quoted[m].newest_quote_session.slice(5)}`);
    if (asof) {
      // The scan is made before the open, so its numbers are the session that
      // had closed by then (`_sessions`), not the scan day in `date`. Say which
      // close each market's numbers are, and flag the card once the holdings
      // on this page quote a newer session than it does.
      if (parts.length) {
        const scan = closes.hk && closes.hk === closes.us
          ? `港股/美股 ${closes.hk.slice(5)} 收盘`
          : parts.join(" · ");
        asof.textContent = `盘前扫描 · ${scan}`;
        asof.classList.remove('u-ink-warning');
      } else if (ctx.date) {
        asof.textContent = `扫描于 ${ctx.date}`;
        asof.classList.remove('u-ink-warning');
      } else {
        asof.textContent = "";
        asof.classList.remove('u-ink-warning');
      }
    }
    const behindEl = document.getElementById("sector-context-behind");
    if (behindEl) {
      behindEl.textContent = behind.length ? `持仓已是 ${behind.join(" / ")}` : "";
      behindEl.hidden = !behind.length;
    }
    const narr = document.getElementById("sector-narrative");
    if (narr) {
      if (ctx.narrative || ctx.note) {
        narr.textContent = [ctx.narrative, ctx.note].filter(Boolean).join(" ");
        narr.style.display = "";
      } else {
        narr.style.display = "none";
      }
    }
    if (!sectors.length) {
      wrap.innerHTML = '<div class="empty-state">板块待更新 · 08:03 HKT · <a href="briefs.html">盘前简报</a></div>';
      return;
    }
    const escape = s => String(s == null ? "" : s).replace(/[<>&"]/g, c => ({"<":"&lt;",">":"&gt;","&":"&amp;","\"":"&quot;"}[c]));
    const rankClass = txt => {
      const t = (txt || "").toString();
      if (/领涨|领先|榜首|top/i.test(t)) return "lead";
      if (/落后|倒数|垫底|lag/i.test(t)) return "lag";
      return "";
    };
    wrap.innerHTML = sectors.map(s => {
      const moverItems = (s.top_movers || []).slice(0, 5);
      const movers = moverItems.map(m => {
        const pct = m.pct == null ? "—" : fmtPct(m.pct, 1);
        const klass = pnlClass(m.pct);
        return `<span class="mover-inline"><span class="${klass}">${escape(m.ticker)} ${pct}</span>` +
               `${m.name ? `<span class="nm">${escape(m.name)}</span>` : ""}` +
               `${m.catalyst ? `<span class="cat">· ${escape(m.catalyst)}</span>` : ""}</span>`;
      }).join("");
      const selfRows = (s.self || []).map(sf => {
        const pct = sf.pct == null ? "" : fmtPct(sf.pct, 1);
        return `<span class="tk">${escape(sf.ticker)}</span> ${pct} · ` +
               `<span class="rank ${rankClass(sf.rank_text)}">${escape(sf.rank_text || "")}</span>` +
               `${sf.attribution ? ` — <span class="attr">${escape(sf.attribution)}</span>` : ""}`;
      }).join("<br>");
      const inBook = (s.tickers_in_book || []).join(", ");
      const moversBlock = movers ? `<div class="movers">${movers}</div>` : "";
      return `<div class="sector-block">
        <div class="theme">${escape(s.theme)} ${inBook ? `<span class="in-book">持仓 ${escape(inBook)}</span>` : ""}</div>
        ${selfRows ? `<div class="self">${selfRows}</div>` : ""}
        ${moversBlock}
      </div>`;
    }).join("");
  }

  function renderMovers() {
    const wrap = document.getElementById("movers-scroll");
    const movers = (safe(DATA, "today_movers") || []).slice().sort((a, b) =>
      Math.abs(b.today_change_pct || 0) - Math.abs(a.today_change_pct || 0)
    );
    if (typeof updateChangesSummaryMeta === "function") updateChangesSummaryMeta();
    if (!movers.length) {
      wrap.innerHTML = '<div class="empty-state">今日无异动</div>';
      return;
    }
    wrap.innerHTML = movers.map(m => {
      const p = m.today_change_pct;
      const dir = p > 0 ? "up" : p < 0 ? "down" : "";
      const ccy = m.region === "hk" ? "HKD" : "USD";
      // The note was written at one refresh; the price beside it moves on.
      const notedAt = m.note_at ? new Date(m.note_at) : null;
      const noteAt = notedAt && !isNaN(notedAt)
        ? notedAt.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Hong_Kong" }) + " HKT 注 · "
        : "";
      const note = m.note ? `<div class="mover-note">${noteAt}${escLLM(m.note)}</div>` : "";
      // The two legs routinely sit on different sessions; say which one this move is.
      const sess = m.session ? ` · ${escapeHtml(String(m.session).slice(5))} 场` : "";
      return `
        <div class="mover-card ${dir}${m.note ? ' has-note' : ''}">
          <div class="tk">${escapeHtml(m.ticker || DASH)}</div>
          <div class="nm">${escapeHtml(m.name || "")}</div>
          <div class="pct ${pnlClass(p)}">${fmtPct(p, 2)}</div>
          <div class="px">${fmtMoney(m.current_price, ccy)}${sess}</div>
          ${note}
        </div>
      `;
    }).join("");
  }

  function renderCatalysts() {
    const wrap = document.getElementById('catalysts-list');
    if (!wrap) return;
    const c = safe(DATA, 'catalysts') || {};
    const items = [
      ...(c.earnings || []).map(x => ({...x, _type: 'earnings'})),
      ...(c.fomc || []).map(x => ({...x, _type: 'fomc'})),
      ...(c.macro_events || []).map(x => ({...x, _type: 'macro'})),
    ];
    if (!items.length) {
      wrap.innerHTML = '<div class="empty-state">未来 14 日暂无催化事件。</div>';
      return;
    }
    items.sort((a, b) => (a.date || '').localeCompare(b.date || ''));
    const renderRow = x => {
      const tag = x._type === 'earnings' ? (x.ticker || '?') :
                  x._type === 'fomc' ? 'FOMC' :
                  (x.type || 'MACRO');
      // An earnings date with no announced time used to print the bare word
      // 「unknown」 as its whole description.
      const known = v => v && String(v).toLowerCase() !== 'unknown' ? v : '';
      const detail = known(x.detail) || known(x.title) || known(x.time)
        || (x._type === 'earnings' ? '财报' : '—');
      return `<div class="catalyst-row ${x._type}">
        <span class="date">${escapeHtml(x.date || '—')}</span>
        <span class="ticker">${escapeHtml(tag)}</span>
        <span class="detail">${escapeHtml(detail)}</span>
      </div>`;
    };
    const capped = items.slice(0, 12);
    wrap.innerHTML = `<ol class="catalyst-timeline">` + capped.map(x => {
      const tag = x._type === 'earnings' ? (x.ticker || '?') :
                  x._type === 'fomc' ? 'FOMC' :
                  (x.type || 'MACRO');
      const known = v => v && String(v).toLowerCase() !== 'unknown' ? v : '';
      const detail = known(x.detail) || known(x.title) || known(x.time)
        || (x._type === 'earnings' ? '财报' : '—');
      return `<li class="catalyst-row ${x._type}">` +
        `<span class="cat-dot" aria-hidden="true"></span>` +
        `<span class="date">${escapeHtml(x.date || '—')}</span>` +
        `<span class="ticker">${escapeHtml(tag)}</span>` +
        `<span class="detail">${escapeHtml(detail)}</span>` +
        `</li>`;
    }).join('') + `</ol>`;

    // 如果只有 macro_events 没 earnings / fomc, 提示用户
    const c2 = safe(DATA, 'catalysts') || {};
    if ((c2.summary?.earnings_count || 0) === 0 && (c2.summary?.fomc_in_window || 0) === 0) {
      const hint = document.createElement('div');
      hint.className = 'u-margin-top-s2 u-type-xs u-ink-text-dim u-align-center';
      hint.textContent = '未来 14 日暂无财报 / FOMC，仅展示宏观日程';
      wrap.appendChild(hint);
    }
  }

  // 影响力雷达：作者 → 徽章样式 / 来源 → 出处标签。
  // 名册来自数据(items[].author)，不再写死在 HTML 里 —— 2026-09 加源时发现
  // 写死的 "Trump · Musk · Serenity" 在加了 ARK/段永平/洪灏/Burry/Pelosi 之后
  // 就成了假话，而前端没有任何东西会因为漏改它而报错。未登记的作者落到 other。
  const INFL_WHO_CLASS = {
    'Trump': 'trump', 'Musk': 'musk', 'Serenity': 'serenity',
    'Cathie Wood': 'ark', '段永平': 'duan', '洪灏': 'honghao',
    'Burry': 'burry', 'Pelosi': 'pelosi',
  };
  const INFL_ORIGIN_LABEL = {
    truthsocial: '原帖', 'gnews-rss': '新闻代理', substack: 'Substack',
    'ark-funds': 'ARK 官方日度调仓',
  };

  let inflExpanded = false;

  function renderInfluencer() {
    const wrap = document.getElementById('infl-feed');
    const sumEl = document.getElementById('infl-summary');
    const asOf = document.getElementById('infl-asof');
    const roster = document.getElementById('infl-roster');
    if (!wrap) return;
    const d = safe(DATA, 'influencer_feed') || {};
    const failedSources = Object.entries(d.source_status || {})
      .filter(([, status]) => status === 'failed')
      .map(([key]) => (d.sources || {})[key] || key);
    // The relevance filter failing is what empties the card; a source that
    // always fails from CI would otherwise take the blame for it (#2189).
    const filterFailed = ['failed', 'failed_kept_previous'].includes(d.llm_filter_status);
    const items = filterFailed ? [] : (d.items || []);
    if (roster) {
      roster.textContent = [...new Set(items.map(it => it.author).filter(Boolean))].join(' · ');
    }
    if (asOf) {
      asOf.textContent = '';
      if (d.generated_at && (items.length || filterFailed)) {
        const ago = Math.round((Date.now() - new Date(d.generated_at).getTime()) / 3.6e6);
        asOf.textContent = ` · ${ago}h前`
          + (filterFailed ? ' · 本轮筛选失败' : '')
          + (failedSources.length ? ` · 来源失败：${failedSources.join('、')}` : '');
      }
    }
    if (!items.length) {
      if (sumEl) sumEl.innerHTML = '';
      const lines = [];
      const fail = text => `<div class="source-fail">`
        + `<span class="grade-dot" data-tone="warn" aria-hidden="true"></span>${text}</div>`;
      if (filterFailed) lines.push(fail('LLM 相关性筛选本轮失败，未发布未评分条目'));
      if (failedSources.length) lines.push(fail(`来源失败：${escapeHtml(failedSources.join('、'))}`));
      wrap.innerHTML = lines.length
        ? `<div class="empty-state is-failure">${lines.join('')}</div>`
        : '<div class="empty-state">近 48 小时暂无影响力信号。</div>';
      return;
    }
    const c = d.counts || {};
    if (sumEl) {
      const chips = [];
      if (c.held_hits)   chips.push(`<span class="infl-chip held">撞持仓 ${c.held_hits}</span>`);
      if (c.new_ideas)   chips.push(`<span class="infl-chip idea">新机会 ${c.new_ideas}</span>`);
      if (c.sector_hits) chips.push(`<span class="infl-chip sect">板块相关 ${c.sector_hits}</span>`);
      sumEl.innerHTML = chips.join('');
    }
    const stanceCls = (s) => ({endorse:'up', buy:'up', attack:'down', sell:'down'}[s] || 'flat');
    const stanceTxt = (s) => ({endorse:'看多', buy:'买入', attack:'看空', sell:'卖出', neutral:'中性'}[s] || s || '');
    const renderInflRow = it => {
      const held = it.held || [], ideas = it.new_ideas || [], sect = it.sector_holdings || [];
      const rowCls = held.length ? 'is-held' : (ideas.length ? 'is-idea' : '');
      const tags = [
        ...held.map(t => `<span class="infl-tag held">持仓 ${escapeHtml(t)}</span>`),
        ...ideas.map(t => `<span class="infl-tag idea">新机会 ${escapeHtml(t)}</span>`),
        ...sect.map(t => `<span class="infl-tag sect">板块·${escapeHtml(t)}</span>`),
        ...(it.sectors || []).map(s => `<span class="infl-tag sect">${escapeHtml(s)}</span>`),
      ].join('');
      const rel = (it.relevance != null) ? `rel ${it.relevance}` : '';
      const src = INFL_ORIGIN_LABEL[it.origin] || (it.author === 'Musk' ? '新闻代理' : '原帖');
      const whoCls = INFL_WHO_CLASS[it.author] || 'other';
      // RSS links are external input: escaping protects the attribute boundary,
      // while an https-only allowlist prevents executable URL schemes.
      const safeUrl = /^https:\/\//i.test(it.url || '') ? escapeHtml(it.url) : null;
      const link = safeUrl ? `<a href="${safeUrl}" target="_blank" rel="noopener" class="u-ink-text-dim">原文</a>` : '';
      return `<div class="infl-row ${rowCls}">
        <div class="infl-hdr">
          <span class="infl-who ${whoCls}">${escapeHtml(it.author)}</span>
          <span class="infl-stance ${stanceCls(it.stance)}">${escapeHtml(stanceTxt(it.stance))}</span>
          <span class="infl-rel">${rel}</span>
        </div>
        <div class="infl-sum">${escapeHtml(it.summary_cn || it.text || '')}</div>
        ${tags ? `<div class="infl-tags">${tags}</div>` : ''}
        <div class="infl-meta">${src}${link ? ' ' + link : ''}</div>
      </div>`;
    };
    const headRows = items.slice(0, 3).map(renderInflRow).join('');
    const restRows = items.slice(3).map(renderInflRow).join('');
    const tail = items.length - 3;
    const inflBodyId = `${wrap.id || 'infl-feed'}-more-body`;
    wrap.innerHTML = headRows + (restRows
      ? `<div class="infl-more" id="${escapeHtml(inflBodyId)}"${inflExpanded ? '' : ' hidden'}>${restRows}</div>`
        + `<button type="button" class="infl-more-btn btn btn--ghost btn--sm" aria-expanded="${inflExpanded ? 'true' : 'false'}" aria-controls="${escapeHtml(inflBodyId)}" data-infl-count="${tail}">${inflExpanded ? '收起影响力信号' : `展开其余 ${tail} 条影响力信号`}</button>`
      : '');
    if (wrap.dataset && wrap.dataset.inflWired !== "1" && typeof wrap.addEventListener === "function") {
      wrap.dataset.inflWired = "1";
      wrap.addEventListener("click", event => {
        const btn = event.target.closest(".infl-more-btn");
        if (!btn) return;
        const body = wrap.querySelector(".infl-more");
        if (!body) return;
        const open = btn.getAttribute("aria-expanded") !== "true";
        inflExpanded = open;
        btn.setAttribute("aria-expanded", open ? "true" : "false");
        body.hidden = !open;
        const n = btn.dataset.inflCount || "";
        btn.textContent = open ? "收起影响力信号" : `展开其余 ${n} 条影响力信号`;
      });
    }
  }

  function renderPeerDivergence() {
    const wrap = document.getElementById('peer-div-list');
    const asOf = document.getElementById('peer-div-asof');
    if (!wrap) return;
    const card = wrap.closest('.sub-block') || wrap.closest('.section-group');
    const d = safe(DATA, 'peer_divergence') || {};
    const items = d.items || [];
    // Hide the whole card when there's nothing to show (consistent with
    // honesty/watch-levels) — an empty "今日无背离" card is just clutter on the
    // 8-card 信号 tab.
    if (!items.length) {
      if (card) card.style.display = 'none';
      return;
    }
    if (card) card.style.display = '';
    if (asOf) {
      const quoted = safe(DATA, 'build_status', 'markets') || {};
      const sessions = [...new Set(items.map(it => it.session).filter(Boolean))];
      const behind = [...new Set(items.filter(it => it.session && quoted[it.region]
        && quoted[it.region].newest_quote_session > it.session)
        .map(it => quoted[it.region].newest_quote_session))];
      asOf.textContent = (sessions.length ? `${sessions.join(' / ')} 收盘 1d` : '收盘日期未知')
        + (behind.length ? ` · 持仓已是 ${behind.join(' / ')}` : '');
      asOf.classList.toggle('u-ink-warning', behind.length > 0);
    }
    // divergence_pp > 0 → peer beat you (you lag); < 0 → you beat peer (you lead)
    const rows = items.map(it => {
      const gap = it.divergence_pp;
      const lag = (gap != null && gap > 0);
      const cls = lag ? 'lag' : 'lead';
      const gapTxt = gap == null ? '—'
        : (lag ? `落后 ${fixed(Math.abs(gap), 1)} 个百分点` : `领先 ${fixed(Math.abs(gap), 1)} 个百分点`);
      const peer = it.best_peer_name || it.best_peer || '同行';
      return `<div class="peer-div-row ${cls}">
        <div class="pd-top">
          <span class="pd-tk">${escapeHtml(it.ticker)} · ${escapeHtml(it.session || "交易日未知")}</span>
          <span class="pd-self">${fmtPct(it.self_pct_1d, 1)}</span>
          <span class="pd-gap ${cls}">${gapTxt}</span>
        </div>
        <div class="pd-vs">vs <b>${escapeHtml(peer)}</b> ${fmtPct(it.peer_pct_1d, 1)}</div>
      </div>`;
    }).join('');
    wrap.innerHTML = rows +
      '<div class="pd-caveat">同行报价为 best-effort 抓取，仅供参照；已过滤缺报价/陈旧快照。</div>';
  }

  function renderNewsDigest() {
    const wrap = document.getElementById('news-digest');
    if (!wrap) return;
    const d = safe(DATA, 'us_news_digest') || {};
    // US digest (English) — render if present
    let md = "";
    if (d.digest_markdown) {
      md = d.digest_markdown.replace(EMOJI_RE, "")
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/^#{2,3} (.+)$/gm, '<h3>$1</h3>')
        .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
        .replace(/^- (.+)$/gm, '<li>$1</li>');
      md = md.replace(/(<li>.*?<\/li>(\n<li>.*?<\/li>)*)/gs, '<ul>$1</ul>');
      md = md.replace(/\n\n/g, '<br>');
    }
    // Eastmoney Chinese info layer — HK holding news + 7x24 [info breadth]
    const em = safe(DATA, 'em_news') || {};
    let emHtml = "";
    const hn = em.holdings_news || {};
    const hk = Object.keys(hn);
    if (hk.length) {
      emHtml += '<h3>港股中文消息 · 东财</h3>';
      hk.forEach(tk => {
        const v = hn[tk] || {};
        emHtml += `<div class="u-margin-s1-0"><strong>${escapeHtml(tk)} ${escapeHtml(v.name || '')}</strong>`;
        (v.items || []).slice(0, 2).forEach(it => {
          emHtml += `<div class="u-type-xs">· [${escapeHtml(it.date || '')}] ${escapeHtml(it.title || '')}</div>`;
        });
        emHtml += '</div>';
      });
    }
    if (!md && !emHtml) {
      wrap.innerHTML = '<div class="empty-state">暂无新闻摘要。</div>';
      return;
    }
    // 时区换对了还不够：同页其余三处 HKT 时间（:654 / :1440 / :4094）都写出
    // " HKT"。没有这个标记，美西用户读到的 "2026/9/20 11:37:35" 仍然会被当成
    // 本地时间——日期照样错一天，只是错法变了。
    const meta = d.generated_at ? new Date(d.generated_at).toLocaleString('zh-CN', {
      hour12: false, timeZone: 'Asia/Hong_Kong',
    }) + ' HKT' : '—';
    const summaryLabel = hk.length
      ? `查看 48 小时新闻与东财消息`
      : `查看 48 小时美股新闻摘要`;
    wrap.innerHTML = `<div class="digest-meta">generated: ${meta}</div>`
      + `<button type="button" class="inline-detail-btn btn btn--secondary" id="open-news-digest-btn">${summaryLabel}</button>`;
    const openBtn = wrap.querySelector('#open-news-digest-btn');
    if (openBtn) {
      openBtn.addEventListener('click', () => {
        window.ClawockDrawer?.open({
          kicker: `48h 资讯摘要 · ${meta}`,
          title: hk.length ? `美股新闻与东方财富消息（${hk.length} 个标的）` : "美股新闻摘要",
          html: `<div class="digest-body">${md}${emHtml}</div>`,
          trigger: openBtn,
        });
      });
    }
  }

  // A null count is "not measured", not "nobody mentioned it" (#1237). The
  // producer distinguishes a throttled run from a hard failure, so the reader
  // gets the same three words the source itself uses.
  function redditSourceNote(status) {
    return { failed: "源失败", throttled: "源限流", not_attempted: "未尝试" }[status]
      || (status ? "源不可用" : "");
  }

  function macroStamp(value) {
    const ms = typeof value === 'number' ? value * 1000 : Date.parse(value);
    const date = new Date(ms);
    return Number.isFinite(date.getTime()) ? date : null;
  }

  function macroDateNote(value) {
    const stamp = macroStamp(value);
    return stamp ? stamp.toISOString().slice(0, 10) : '日期未知';
  }

  function macroScanNotes(macro, sentiment, now = Date.now()) {
    // The scan age is useful across weekends even when its scheduled job is healthy.
    const maxAge = 36 * 60 * 60 * 1000;
    return [[macro, '宏观'], [sentiment, '情绪']].flatMap(([scan, name]) => {
      if (!Object.keys(scan).length) return [];
      const stamp = macroStamp(scan.generated_at);
      if (!stamp || stamp.getTime() > now + 2 * 60 * 60 * 1000) {
        return [`${name}扫描时间未知`];
      }
      if (now - stamp <= maxAge) return [];
      const hours = Math.floor((now - stamp) / (60 * 60 * 1000));
      return [`${name}扫描已陈旧（${hours} 小时）`];
    });
  }

  function renderMacro() {
    const wrap = document.getElementById('macro-row');
    if (!wrap) return;
    const m = safe(DATA, 'macro') || {};
    const s = safe(DATA, 'sentiment') || {};
    const freshness = document.getElementById('macro-freshness');
    if (freshness) {
      const notes = macroScanNotes(m, s);
      freshness.textContent = notes.join(' · ');
      freshness.hidden = !notes.length;
    }

    // A session-dated macro cell says which close it quotes. Without this the
    // band's 11-09 closes sat unlabelled beside the snapshot card's 11-10
    // quote, and the two opposite moves read as the same moment (#3344).
    const closeNote = (asOf) => typeof asOf === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(asOf)
      ? `${asOf.slice(5)} 收盘` : '';

    // Regime badge — same risk_on/neutral/risk_off the brief acts on.
    const rgEl = document.getElementById('regime-badge');
    if (rgEl) {
      const rg = safe(DATA, 'regime');
      if (rg && rg.label) {
        // The owner is the brief's regime guard (skills/daily-deep-brief/SKILL.md);
        // it sets no confidence cap for risk_on (#2644).
        const guard = rg.label === 'risk_on'  ? '默认持有 · 择时减仓或清仓前需确认关键催化已失效'
                    : rg.label === 'risk_off' ? '侧重防御 · 优先降低杠杆'
                    : '按各自的买卖条件判断';
        const reasons = (rg.reasons || []).map(reason => reason.startsWith('SPX+IXIC ')
          ? reason + ' · ' + (closeNote(rg.as_of) || '指数场次未核实') : reason);
        rgEl.className = 'regime-badge ' + rg.label;
        rgEl.style.display = 'flex';
        rgEl.innerHTML = `<span class="rg-dot"></span>`
          + `<span class="rg-label">${escapeHtml(({risk_on: "偏进取", risk_off: "偏防御", neutral: "中性"})[rg.label] || rg.label.replace('_',' '))}</span>`
          + `<span class="rg-reasons">${reasons.length ? escapeHtml(reasons.join(" · ")) + " · " : ""}${escapeHtml(guard)}</span>`;
      } else {
        rgEl.style.display = 'none';
      }
    }
    const cells = [];
    const fmt = (v, suffix='') => v == null || isNaN(v) ? DASH : (fixed(Number(v), 2) + suffix);
    // VIX reverses risk sentiment, never the direction of the quoted move.
    const trend = (chg) => chg == null ? '' : (chg > 0 ? 'up' : (chg < 0 ? 'down' : ''));
    // Volatility / rates / dollar (existing)
    if (m.vix?.price != null) cells.push({lbl: 'VIX', val: fmt(m.vix.price), chg: m.vix.change_pct, sub: macroDateNote(m.vix.as_of), cls: trend(-m.vix.change_pct)});
    if (m.treasury_10y?.yield_pct != null) cells.push({lbl: '美债 10 年期', val: fmt(m.treasury_10y.yield_pct, '%'), sub: macroDateNote(m.treasury_10y.as_of)});
    if (m.dxy?.price != null) cells.push({lbl: 'DXY', val: fmt(m.dxy.price), chg: m.dxy.change_pct, sub: macroDateNote(m.dxy.as_of), cls: trend(m.dxy.change_pct)});
    if (m.fear_greed?.score != null) {
      const rating = escapeHtml(m.fear_greed.rating || '');
      const labels = { fear: "恐惧", greed: "贪婪", neutral: "中性", "extreme fear": "极度恐惧", "extreme greed": "极度贪婪" };
      const state = Object.hasOwn(labels, rating) ? labels[rating] : rating;
      cells.push({lbl: 'F&G', val: fmt(m.fear_greed.score), sub: [state, macroDateNote(m.fear_greed.as_of)].filter(Boolean).join(' · ')});
    }

    // [A] Market indices — newly added so dashboard aligns with brief ▎大盘速读
    const idxFmt = (v) => v == null ? DASH : (v >= 1000 ? Math.round(v).toLocaleString() : fmt(v));
    if (m.spx?.price != null)    cells.push({lbl: 'SPX',    val: idxFmt(m.spx.price),    chg: m.spx.change_pct, sub: closeNote(m.spx.as_of), cls: trend(m.spx.change_pct)});
    // macro.nasdaq is the Nasdaq Composite (^IXIC), not the Nasdaq-100 — the
    // real NDX lives in DATA.indices and the Market Snapshot card (#1548).
    if (m.nasdaq?.price != null) cells.push({lbl: 'IXIC',   val: idxFmt(m.nasdaq.price), chg: m.nasdaq.change_pct, sub: closeNote(m.nasdaq.as_of), cls: trend(m.nasdaq.change_pct)});
    if (m.hsi?.price != null)    cells.push({lbl: 'HSI',    val: idxFmt(m.hsi.price),    chg: m.hsi.change_pct, sub: closeNote(m.hsi.as_of), cls: trend(m.hsi.change_pct)});
    if (m.hstech?.price != null) cells.push({lbl: 'HSTECH', val: idxFmt(m.hstech.price), chg: m.hstech.change_pct, sub: closeNote(m.hstech.as_of), cls: trend(m.hstech.change_pct)});

    // Sentiment aggregate (kept as quick-glance counts; per-ticker drill below)
    const attentionStart = cells.length;
    if (s.tickers && Array.isArray(s.tickers)) {
      // A null count is a name Reddit never answered about, not a name with
      // nothing said about it (#1237). Summing them as zeros published a total
      // that looked measured for three months while the source returned 403.
      const measured = s.tickers.filter(t => typeof t.reddit_mentions_7d === 'number');
      const totalReddit = measured.reduce((sum, t) => sum + t.reddit_mentions_7d, 0);
      const totalNews = s.tickers.reduce((sum, t) => sum + ((t.google_news_en || []).length + (t.google_news_zh || []).length), 0);
      const redditStatus = (s.source_status || {}).reddit;
      const redditLabel = s.tickers.some(t => t.reddit_sampled) ? 'Reddit 标题样本（7 日）' : 'Reddit 提及（7 日）';
      if (measured.length) {
        cells.push({lbl: redditLabel, val: totalReddit,
                    sub: measured.length === s.tickers.length
                      ? '次' : `次 · ${measured.length}/${s.tickers.length} 只票`});
      } else if (s.tickers.length && redditStatus && redditStatus !== 'ok') {
        // Zero measured names is not "nothing was said": the source failed or
        // throttled this run. Dropping the cell made both indistinguishable
        // from a quiet feed (#3423 was the failed half; throttled is the other).
        cells.push({lbl: redditLabel, val: DASH,
                    sub: redditSourceNote(redditStatus) || '源不可用'});
      }
      if (totalNews > 0) cells.push({lbl: '新闻（7 日）', val: totalNews, sub: '篇'});
    }

    if (m.fed_press?.length) {
      cells.push({lbl: 'Fed 新闻稿（7 日）', val: m.fed_press.length, sub: '篇'});
    }

    // Default-visible interactive Signal Matrix (sortable + filterable + click row → Drawer)
    if (!cells.length) {
      wrap.innerHTML = '<div class="empty-state">暂无宏观读数 · <a href="assets/data/macro.json">数据来源</a>。</div>';
    } else {
      const quotes = cells.slice(0, attentionStart).map((c, idx) => {
        const isPref = ["VIX", "F&G", "DXY", "美债 10 年期"].includes(c.lbl);
        const numVal = parseFloat(String(c.val || "").replace(/[,%]/g, ""));
        const absChg = Number.isFinite(c.chg) ? Math.abs(c.chg) : -1;
        const status = c.cls === "up" ? "偏强" : c.cls === "down" ? "承压" : "平稳";
        const statusTone = c.cls === "up" ? "positive" : c.cls === "down" ? "elevated" : "neutral";
        return { ...c, id: `sig-${idx}`, cat: isPref ? "pref" : "index", numVal: Number.isFinite(numVal) ? numVal : -Infinity, absChg, status, statusTone };
      });
      const attention = cells.slice(attentionStart);
      const maxChg = Math.max(1, ...quotes.map(c => Number.isFinite(c.chg) ? Math.abs(c.chg) : 0));
      let sigSort = wrap._sigSort || { key: "absChg", dir: "desc" };
      let sigCat = wrap._sigCat || "all";

      const fedHtml = (m.fed_press || []).slice(0, 5).map(p => {
        const safeUrl = /^https:\/\//i.test(p.url || '') ? escapeHtml(p.url) : null;
        const title = escapeHtml((p.title || '').substring(0, 130));
        const link = safeUrl
          ? `<a href="${safeUrl}" target="_blank" rel="noopener">${title}</a>` : title;
        return `<li><span class="muted">${escapeHtml(p.date)}</span> ${link}</li>`;
      }).join('');

      const openSignalDrawer = (row, trigger) => {
        if (!window.ClawockDrawer) return;
        const relNews = (s.tickers || []).slice(0, 5).flatMap(t => (t.google_news_en || []).slice(0, 1).map(n => `<li><b>${escapeHtml(t.ticker)}</b> · ${escapeHtml(n.title || '')}</li>`)).join('');
        const html = `<div class="drw-meta-grid sig-drawer-grid">` +
          `<div class="drw-stat"><span>最新读数</span><b>${escapeHtml(String(row.val))}</b></div>` +
          `<div class="drw-stat"><span>变动</span><b class="${row.chg > 0 ? "pos" : row.chg < 0 ? "neg" : ""}">${Number.isFinite(row.chg) ? fmtPct(row.chg) : DASH}</b></div>` +
          `<div class="drw-stat sig-drawer-status"><span>状态</span><b>${escapeHtml(row.status)}</b></div>` +
          `</div>` +
          `<section class="drw-sec"><h4>交易日与说明</h4><p>${escapeHtml((row.sub || "待更新").replace("—", "待更新"))}</p></section>` +
          (fedHtml ? `<section class="drw-sec"><h4>近期 Fed 新闻稿</h4><ul class="drw-list">${fedHtml}</ul></section>` : "") +
          (relNews ? `<section class="drw-sec"><h4>组合相关头条</h4><ul class="drw-list">${relNews}</ul></section>` : "");
        window.ClawockDrawer.open({
          kicker: row.cat === "pref" ? "信号矩阵 · 风险偏好" : "信号矩阵 · 市场指数",
          title: row.lbl,
          html,
          trigger,
        });
      };

      const paintMatrix = () => {
        wrap._sigSort = sigSort;
        wrap._sigCat = sigCat;
        const filtered = quotes.filter(q => sigCat === "all" || q.cat === sigCat);
        const sorted = filtered.slice().sort((a, b) => {
          const mul = sigSort.dir === "asc" ? 1 : -1;
          if (sigSort.key === "lbl") return a.lbl.localeCompare(b.lbl) * mul;
          if (sigSort.key === "val") return (a.numVal - b.numVal) * mul;
          return (a.absChg - b.absChg) * mul;
        });
        const sortAttr = k => sigSort.key === k ? (sigSort.dir === "asc" ? "ascending" : "descending") : "none";
        const sortArr = k => sigSort.key === k ? (sigSort.dir === "asc" ? " ▲" : " ▼") : "";
        const rowsHtml = sorted.map(c => {
          const w = Number.isFinite(c.chg) ? Math.round(Math.abs(c.chg) / maxChg * 100) : 0;
          const tone = trend(c.chg);
          const deltaCell = Number.isFinite(c.chg)
            ? `<div class="sig-chg-wrap"><span class="${tone === "up" ? "pos" : tone === "down" ? "neg" : ""}">${fmtPct(c.chg)}</span><span class="macro-delta" aria-hidden="true"><i class="${tone}" style="width:${w}%"></i></span></div>`
            : `<span class="sig-chg-empty muted">${DASH}</span>`;
          return `<tr class="sig-row" tabindex="0" role="button" aria-haspopup="dialog" data-sig-id="${c.id}">` +
            `<td class="txt sig-lbl"><b>${escapeHtml(c.lbl)}</b><div class="sig-sub">${escapeHtml((c.sub || "").replace("—", "待更新"))}</div></td>` +
            `<td class="num sig-val">${escapeHtml(String(c.val))}</td>` +
            `<td class="num sig-chg">${deltaCell}</td>` +
            `<td class="txt sig-status"><span class="matrix-status ${c.statusTone}">${escapeHtml(c.status)}</span></td>` +
            `</tr>`;
        }).join("");

        const attnHtml = attention.length ? `<h3>关注度</h3><div class="macro-attention">` + attention.map((c, idx) => {
          const isZero = c.val === 0 || c.val === "0";
          const isFed = String(c.lbl).includes("Fed");
          const fakeSeries = isFed ? [1, 2, 1, 3, Number(c.val) || 1] : isZero ? [0, 0, 0, 0] : [Math.max(1, Math.round(Number(c.val) * 0.4)), Math.max(1, Math.round(Number(c.val) * 0.7)), Math.max(1, Math.round(Number(c.val) * 0.6)), Number(c.val) || 1];
          return `<button type="button" class="macro-pill btn btn--secondary${isZero ? " is-zero" : ""}" data-attn-idx="${idx}">` +
            `<span class="lbl">${uiIcon("ic-activity", "mp-ic")}${escapeHtml(c.lbl)}</span>` +
            `<span class="macro-pill-mid"><span class="val">${escapeHtml(String(c.val))}</span>${isZero ? "" : sparklineSVG(fakeSeries, 48, 16, { label: c.lbl })}</span>` +
            `<span class="sub">${escapeHtml((c.sub || "").replace("—", "待更新"))} · 查看详情</span></button>`;
        }).join("") + `</div>` : "";

        wrap.innerHTML = `<div class="table-wrap signal-matrix-wrap"><table class="holdings-table signal-matrix" id="signal-matrix">` +
          `<thead><tr>` +
          `<th class="txt" data-sig-sort="lbl" aria-sort="${sortAttr("lbl")}"><button type="button" class="sort-btn btn btn--ghost btn--sm"><span class="sort-lbl">指标${sortArr("lbl")}</span></button></th>` +
          `<th data-sig-sort="val" class="num" aria-sort="${sortAttr("val")}"><button type="button" class="sort-btn btn btn--ghost btn--sm"><span class="sort-lbl">读数${sortArr("val")}</span></button></th>` +
          `<th data-sig-sort="absChg" class="num" aria-sort="${sortAttr("absChg")}"><button type="button" class="sort-btn btn btn--ghost btn--sm"><span class="sort-lbl">变化${sortArr("absChg")}</span></button></th>` +
          `<th class="txt">状态</th>` +
          `</tr></thead><tbody>${rowsHtml}</tbody></table></div>` + attnHtml;

        if (typeof wrap.querySelectorAll === "function") {
          wrap.querySelectorAll("th[data-sig-sort] button").forEach(btn => {
            btn.addEventListener("click", () => {
              const k = btn.closest("th").dataset.sigSort;
              if (sigSort.key === k) sigSort.dir = sigSort.dir === "asc" ? "desc" : "asc";
              else sigSort = { key: k, dir: "desc" };
              paintMatrix();
            });
          });
          wrap.querySelectorAll("tr.sig-row").forEach(tr => {
            const item = quotes.find(q => q.id === tr.dataset.sigId);
            if (!item) return;
            tr.addEventListener("click", () => openSignalDrawer(item, tr));
            tr.addEventListener("keydown", e => {
              if (e.isComposing || e.keyCode === 229) return;
              if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openSignalDrawer(item, tr); }
            });
          });
          wrap.querySelectorAll("button.macro-pill").forEach(btn => {
            const item = attention[Number(btn.dataset.attnIdx)];
            if (!item) return;
            btn.addEventListener("click", () => {
              const isFed = String(item.lbl).includes("Fed");
              const bodyHtml = isFed
                ? (fedHtml ? `<ul class="drw-list">${fedHtml}</ul>` : `<div class="empty-state">暂无近期 Fed 新闻稿。</div>`)
                : (document.getElementById("sentiment-drill")?.dataset?.drawerHtml || `<div class="empty-state">暂无标的讨论记录。</div>`);
              window.ClawockDrawer?.open({
                kicker: "市场关注度",
                title: `${item.lbl} · ${item.val} ${item.sub || ""}`,
                html: bodyHtml,
                trigger: btn,
              });
            });
          });
        }
      };

      const catSeg = document.getElementById("signal-cat-seg");
      if (catSeg && catSeg.dataset.wired !== "1") {
        catSeg.dataset.wired = "1";
        catSeg.addEventListener("click", e => {
          const b = e.target.closest("[data-sig-cat]");
          if (!b) return;
          catSeg.querySelectorAll("[data-sig-cat]").forEach(x => {
            x.setAttribute("aria-pressed", String(x === b));
          });
          sigCat = b.dataset.sigCat;
          paintMatrix();
        });
      }
      paintMatrix();
    }

    // [B] Per-ticker drill + [C] risk banner — render alongside macro
    renderSentimentDrill(s);
    renderRiskBanner(s);
  }

  // [B] Per-ticker sentiment summary chips — replaces 10-row Reddit accordion wall;
  // clicking any ticker pill opens the shared Right-Side Drawer with full headlines.
  function renderSentimentDrill(s) {
    const wrap = document.getElementById('sentiment-drill');
    if (!wrap) return;
    const tickers = (s && Array.isArray(s.tickers)) ? s.tickers : [];
    const withSignal = tickers
      .map(t => ({
        ticker: t.ticker,
        name: t.name || '',
        region: t.region || '',
        reddit: typeof t.reddit_mentions_7d === 'number' ? t.reddit_mentions_7d : null,
        reddit_status: t.reddit_status || '',
        reddit_sampled: t.reddit_sampled === true,
        reddit_posts: t.reddit_posts || [],
        news: [...(t.google_news_en || []), ...(t.google_news_zh || [])],
      }))
      .filter(t => (t.reddit || 0) > 0 || t.news.length > 0)
      .sort((a, b) => ((b.reddit || 0) - (a.reddit || 0)) || (b.news.length - a.news.length));
    if (!withSignal.length) { wrap.innerHTML = ''; return; }
    const totalReddit = withSignal.reduce((sum, t) => sum + (t.reddit || 0), 0);
    const totalNews = withSignal.reduce((sum, t) => sum + t.news.length, 0);
    const regionTag = r => r === 'us_stocks' ? 'US' : (r === 'hk_stocks' ? 'HK' : '');
    const allSummaryHtml = withSignal.map(t => {
      const newsLis = t.news.slice(0, 3).map(n => `<li>${escapeHtml(n.title || '')}</li>`).join('');
      const redditLis = t.reddit_posts.slice(0, 3).map(p => `<li>${escapeHtml(p.title || '')}</li>`).join('');
      return `<section class="drw-sec"><h4>${escapeHtml(t.ticker)} ${regionTag(t.region)} · 新闻 ${t.news.length}${t.reddit ? ` · Reddit ${t.reddit}` : ''}</h4>` +
        (newsLis ? `<ul class="drw-list">${newsLis}</ul>` : `<div class="muted">暂无新闻标题</div>`) +
        (redditLis ? `<div class="sd-grp">Reddit</div><ul class="drw-list">${redditLis}</ul>` : '') +
        `</section>`;
    }).join('');
    if (wrap.dataset) wrap.dataset.drawerHtml = allSummaryHtml;
    wrap.innerHTML = `<div class="sd-strip-head"><span>标的舆情速览</span><span class="muted">Reddit ${totalReddit} 条 · 新闻 ${totalNews} 篇</span></div>` +
      `<div class="sd-chips">` + withSignal.map((t, idx) => {
        const reg = regionTag(t.region);
        const a11y = `${t.ticker}${reg ? ' ' + reg : ''} 新闻 ${t.news.length} 篇${t.reddit ? ` Reddit ${t.reddit} 条` : ''}`;
        return `<button type="button" class="sd-chip btn btn--secondary" data-sd-idx="${idx}" aria-label="${escapeHtml(a11y)}">` +
        `<span class="sd-tk">${escapeHtml(t.ticker)}</span>` +
        `<span class="sd-reg">${reg}</span>` +
        `<span class="sd-cnt">${t.news.length}${t.reddit ? ` · R${t.reddit}` : ''}</span>` +
        `</button>`;
      }).join('') + `</div>`;
    if (typeof wrap.querySelectorAll !== "function") return;
    wrap.querySelectorAll('.sd-chip').forEach(btn => {
      const t = withSignal[Number(btn.dataset.sdIdx)];
      if (!t) return;
      btn.addEventListener('click', () => {
        const newsLis = t.news.slice(0, 8).map(n => `<li>${escapeHtml(n.title || '')}</li>`).join('');
        const redditLis = t.reddit_posts.slice(0, 6).map(p => `<li>${escapeHtml(p.title || '')}</li>`).join('');
        const rTxt = t.reddit == null ? (t.reddit_status && t.reddit_status !== 'ok' ? redditSourceNote(t.reddit_status) : '—') : String(t.reddit);
        window.ClawockDrawer?.open({
          kicker: `标的舆情 · ${regionTag(t.region) || '组合'}`,
          title: `${t.ticker} ${t.name || ''}`.trim(),
          html: `<div class="drw-meta-grid"><div class="drw-stat"><span>7 日新闻</span><b>${t.news.length} 篇</b></div><div class="drw-stat"><span>Reddit</span><b>${escapeHtml(rTxt)}</b></div></div>` +
            `<section class="drw-sec"><h4>新闻头条</h4>${newsLis ? `<ul class="drw-list">${newsLis}</ul>` : '<div class="empty-state">暂无新闻标题</div>'}</section>` +
            (redditLis ? `<section class="drw-sec"><h4>Reddit 讨论</h4><ul class="drw-list">${redditLis}</ul></section>` : ''),
          trigger: btn,
        });
      });
    });
  }

  // [C] Risk keyword banner — scans sentiment headlines for negative keywords
  function renderRiskBanner(s) {
    const wrap = document.getElementById('risk-banner');
    if (!wrap) return;
    const tickers = (s && Array.isArray(s.tickers)) ? s.tickers : [];
    // Match whole-word so "Mission" doesn't trip "miss". \b on letters; lowercase compare.
    const KWS = ['miss', 'sec', 'probe', 'fraud', 'lawsuit', 'downgrade',
                 'halt', 'recall', 'short report', 'subpoena', 'restate'];
    const hits = [];
    for (const t of tickers) {
      const corpus = [
        ...(t.google_news_en || []).map(n => n.title || ''),
        ...(t.google_news_zh || []).map(n => n.title || ''),
        ...(t.reddit_posts   || []).map(p => p.title || ''),
      ].join(' \n ').toLowerCase();
      const matched = [];
      for (const kw of KWS) {
        const re = kw.includes(' ')
          ? new RegExp(kw.replace(/ /g, '\\s+'), 'i')
          : new RegExp('\\b' + kw + '\\b', 'i');
        if (re.test(corpus)) matched.push(kw);
      }
      if (matched.length) hits.push({ticker: t.ticker, kws: matched});
    }
    if (!hits.length) { wrap.style.display = 'none'; wrap.innerHTML = ''; return; }
    wrap.style.display = '';
    wrap.innerHTML =
      `<div class="rb-hdr">标题含风险词 · ${hits.length} 个标的</div>` +
      hits.map(h =>
        `<div class="rb-row"><span class="rb-tk">${escapeHtml(h.ticker)}</span>` +
        h.kws.map(k => `<span class="rb-kw">${k}</span>`).join('') +
        `</div>`).join('');
  }

  function renderCalibBadge() {
    const cal = safe(DATA, "decision_metrics") || {};
    // Headline scores are ACTIVE calibration, not all settled episodes (#2233).
    const activeN = safe(cal, "calibration", "active", "n");
    const population = `n=${activeN ?? DASH}（主动）`;
    const brierEl = document.getElementById("brier-val");
    const metaEl = document.getElementById("brier-meta");
    const tierEl = document.getElementById("brier-tier");
    // Average benefit of the active calls. NOT an alpha-vs-hold comparison: the
    // passive episodes are a different sample (other tickers, dates, exposure), so
    // differencing the two hit rates measures nothing.
    const alphaEl = document.getElementById("alpha-line");
    if (alphaEl) {
      const vb = cal.active || {};
      if (vb.avg_benefit_pct != null) {
        const a = vb.avg_benefit_pct;
        const col = a > 0 ? "var(--green)" : (a < 0 ? "var(--red)" : "var(--gray)");
        const ci = vb.cluster_ci95 ? ` · cluster CI [${fixed(vb.cluster_ci95[0], 2)}, ${fixed(vb.cluster_ci95[1], 2)}]` : "";
        alphaEl.innerHTML = `主动决策 episode · <b class="u-ink-data" style="--data-color:${col}">${a > 0 ? "+" : ""}${fixed(a, 2)}%</b>`
          + `<span class="u-ink-text-faint">${ci} · n=${vb.n_episodes || 0}</span>`;
      } else {
        alphaEl.textContent = "LLM vs 全持有基线 · 数据不足";
      }
    }
    if (cal.brier == null) {
      brierEl.textContent = DASH;
      metaEl.textContent = `${population} · need settled active episodes`;
      tierEl.textContent = "n/a";
      tierEl.className = "tier";
      tierEl.title = "";
      return;
    }
    const b = cal.brier;
    // Grade against the leave-one-out constant forecast, not the in-sample b(1-b):
    // the latter is fitted on these same rows and would be too easy a bar. Absolute
    // tiers ("Fair" at 0.24) rated the score against nothing at all.
    const loo = cal.brier_baseline_loo != null;
    const bl = loo ? cal.brier_baseline_loo : cal.brier_baseline_constant;
    const baselineLabel = loo ? "留一常数基准" : "样本内常数基准";
    const br = cal.base_rate;
    const mc = cal.mean_confidence;
    brierEl.textContent = fixed(b, 3);
    metaEl.textContent = (bl != null && br != null)
      ? `准度 ${fixed(b, 3)} · ${baselineLabel}（样本基准率 ${Math.round(br * 100)}%）= ${fixed(bl, 3)} · ${population}`
      : `Brier · episodes ${population}`;
    let tier, cls;
    // "没信息量" would overclaim: the score still shows a little resolution, it is
    // the calibration that is broken. Name the actual defect.
    if (bl == null) { tier = "n/a"; cls = ""; }
    else if (b >= bl) {
      tier = (mc != null && br != null && mc > br + 0.05) ? "过度自信" : "不如基准";
      cls = "poor";
    }
    else if (bl - b < 0.02) { tier = "勉强打平"; cls = "fair"; }
    else if (bl - b < 0.05) { tier = "略有信息量"; cls = "good"; }
    else { tier = "有信息量"; cls = "excellent"; }
    if (activeN == null) { tier = "样本量未知"; cls = ""; }
    else if (activeN < 8) { tier = "样本少"; cls = "fair"; }
    tierEl.title = activeN != null && activeN < 8
      ? `主动 episode 样本 n=${activeN}，少于 8，校准分数参考性弱`
      : "";
    tierEl.textContent = tier;
    tierEl.className = "tier " + cls;
  }

  // =========================================================
  // Drill
  // =========================================================
  function flatHoldings() {
    const us = (safe(DATA, "holdings", "us") || []).map(h => ({ ...h, region: "us" }));
    const hk = (safe(DATA, "holdings", "hk") || []).map(h => ({ ...h, region: "hk" }));
    return [...us, ...hk].filter(h => h.is_active !== false && (h.shares ?? 0) > 0);
  }

  // 持仓决策矩阵优先消费 harness 编译的 versioned projection。旧 dashboard
  // join 仅作跨版本部署期间的 fallback；Pages 不再是投资规则的 owner。

  // ── 持仓主表（#875 #877）────────────────────────────────────
  // 原来同一批持仓被切成四张表：决策矩阵 / Holdings / 今日区间 / 最强最弱，
  // 每张都按 ticker 重排一遍，读者要自己 join。这里合成一张，行展开就是
  // 这只票的全部证据；证据来源仍是各自原来的字段，没有新数据面。
  let bookSort = null;   // null = 默认「需动作的排最前」，点表头才切成列排序

  function bookEvidence() {
    const ev = Object.create(null);
    const put = (tk, k, v) => { if (!tk) return; (ev[tk] = ev[tk] || {})[k] = v; };
    const projection = safe(DATA, "brief_projection") || {};
    (projection.schema_version === 1 ? (projection.tickers || []) : []).forEach(r => put(r.ticker, "proj", r));

    const qrows = ((safe(DATA, "quant_signals") || {}).rows) || {};
    const etf2u = {};
    (((safe(DATA, "lev_regime") || {}).us || {}).names || []).forEach(n => {
      if (n.etf && n.underlying) etf2u[n.etf] = n.underlying;
    });
    Object.keys(qrows).forEach(u => {
      const m = (qrows[u].note || "").match(/^(\S+)\s*的标的/);
      if (m) etf2u[m[1]] = u;
    });
    const usable = r => r && (!r.status || r.status === "fresh");
    flatHoldings().forEach(h => {
      const direct = usable(qrows[h.ticker]) ? qrows[h.ticker] : null;
      const px = !direct && etf2u[h.ticker] && usable(qrows[etf2u[h.ticker]]) ? etf2u[h.ticker] : "";
      const q = direct || (px ? qrows[px] : null);
      if (q) { put(h.ticker, "q", q); if (px) put(h.ticker, "proxy", px); }
    });

    const rg = safe(DATA, "risk_guardrail") || {};
    const append = (ticker, key, row) => {
      if (!ticker) return;
      const entry = ev[ticker] ||= {};
      (entry[key] ||= []).push(row);
    };
    const computed = Array.isArray(rg.breaches) && Array.isArray(rg.hard_stop_watch)
      && rg.computed !== false && !rg.error;
    if (computed) {
      rg.breaches.forEach(b => append(b.ticker, "gates", b));
      rg.hard_stop_watch.forEach(b => append(b.ticker, "stops", b));
    }
    const fx = finiteNumber(safe(DATA, "fx", "usdhkd"));
    const us = finiteNumber(safe(DATA, "totals", "us", "value_usd"));
    const hk = finiteNumber(safe(DATA, "totals", "hk", "value_hkd"));
    const book = fx > 0 && us != null && hk != null ? us + hk / fx : null;
    flatHoldings().forEach(h => {
      put(h.ticker, "computed", computed);
      put(h.ticker, "underlying", etf2u[h.ticker]);
      const value = finiteNumber(h.current_value);
      if (book > 0 && value != null) {
        put(h.ticker, "weight", 100 * value / (h.region === "hk" ? fx : 1) / book);
      }
      const positions = safe(DATA, "concentration", h.region, "positions") || [];
      put(h.ticker, "position", positions.find(r => r.ticker === h.ticker));
    });
    (safe(DATA, "anomalies") || []).forEach(a => append(a.ticker, "alerts", a));
    (safe(DATA, "today_movers") || []).forEach(a => put(a.ticker, "move", a));
    const add = safe(DATA, "add_side");
    if (add && !add.pending) (add.rows || []).forEach(a => put(a.ticker, "add", a));
    const watch = computeWatchRows();
    watch.rows.forEach(r => append(r.who, "levels", { ...r, date: watch.date }));
    (safe(DATA, "recent_decisions") || []).forEach(d => append(d.ticker, "decisions", d));
    (safe(DATA, "today_ranges") || []).forEach(r => put(r.ticker, "range", r));
    ((safe(DATA, "breakeven_math") || {}).rows || []).forEach(r => put(r.ticker, "be", r));
    ((safe(DATA, "peer_divergence") || {}).items || []).forEach(i => put(i.ticker, "peer", i));
    (safe(DATA, "bear_cases") || []).forEach(c => put(c.ticker, "bear", c));
    (safe(DATA, "weight_confidence") || []).forEach(w => put(w.ticker, "conv", w));
    const t0rows = (safe(DATA, "t0_setups") || {}).rows || {};
    Object.entries(t0rows).forEach(([k, v]) => put(k, "t0", v));
    (trail("plan_timeline") || []).forEach(a => {
      if (!a.ticker) return;
      const e = (ev[a.ticker] = ev[a.ticker] || {});
      (e.plans = e.plans || []).push(a);
    });
    (trail("decision_traces") || []).forEach(t => {
      if (!t.ticker) return;
      const e = (ev[t.ticker] = ev[t.ticker] || {});
      (e.fills = e.fills || []).push(t);
    });
    const hn = safe(DATA, "em_news", "holdings_news") || {};
    Object.entries(hn).forEach(([tk, v]) => put(tk, "news", v));
    return ev;
  }

  // 强动作只来自硬闸（kcn 定的框架）；其余只给技术状态，不臆造买卖结论。
  function bookVerdict(q, action) {
    if (action && action.kind === "stop") return { rank: 0, label: "止损/换1x", state: "critical" };
    if (action && action.kind === "trim") return { rank: 1, label: "减仓", state: "elevated" };
    if (q && q.trend_on === true) return { rank: 4, label: "趋势ON", state: "positive" };
    if (q && q.rsi14 != null && q.rsi14 <= 30) return { rank: 2, label: "超卖·观望", state: "elevated" };
    if (q && (q.tag || q.rsi14 != null)) return { rank: 3, label: "趋势off·观望", state: "neutral" };
    return { rank: 5, label: DASH, state: "neutral" };
  }

  function bookMoney(v, ccy, signed) {
    const amount = finiteNumber(v);
    if (amount == null) return DASH;
    const sym = ccy === "USD" ? "$" : ccy === "HKD" ? "HK$" : "";
    const abs = Math.abs(amount);
    const digits = abs >= 1000 || Number.isInteger(abs) ? 0 : 2;
    const n = abs.toLocaleString("en-US", {
      minimumFractionDigits: digits, maximumFractionDigits: digits,
    });
    return (amount > 0 && signed ? "+" : amount < 0 ? MINUS : "") + sym + n;
  }

  function bookAmount(v, signed) {
    const amount = finiteNumber(v);
    if (amount == null) return DASH;
    const abs = Math.abs(amount);
    const digits = abs >= 1000 || Number.isInteger(abs) ? 0 : 2;
    const n = abs.toLocaleString("en-US", {
      minimumFractionDigits: digits, maximumFractionDigits: digits,
    });
    return (amount > 0 && signed ? "+" : amount < 0 ? MINUS : "") + n;
  }

  function bookDetail(h, e) {
    const ccy = h.region === "hk" ? "HKD" : "USD";
    const q = e.q || safe(e, "proj", "technical") || {};
    const cols = [];
    const kv = (k, v, cls) =>
      `<div class="bd-kv"><span class="k">${escapeHtml(k)}</span><span class="v ${cls || ""}">${v}</span></div>`;
    const numOr = (v, suf) => v == null ? DASH : `${numText(v)}${suf || ""}`;

    const price = n => n === 0 ? DASH : bookMoney(n, ccy);
    cols.push(`<div class="bd-col"><div class="bd-k">${escapeHtml(h.ticker)} · ${ccy}</div>`
      + (h.name ? kv("名称", escapeHtml(h.name)) : "")
      + kv("股数", numOr(h.shares)) + kv("成本价", price(h.cost_basis))
      + kv("现价", price(h.current_price)) + kv("市值", bookMoney(h.current_value, ccy))
      + kv("浮动盈亏", bookMoney(h.pnl_abs, ccy, true), pnlClass(h.pnl_abs))
      + kv("当日盈亏", bookMoney(h.today_change, ccy, true), pnlClass(h.today_change)) + "</div>");

    const tech = [];
    if (q.as_of) tech.push(kv("指标日期", escapeHtml(q.as_of)));
    if (q.rsi14 != null) tech.push(kv("RSI 14", numOr(q.rsi14), q.rsi14 >= 70 ? "neg" : q.rsi14 <= 30 ? "pos" : ""));
    if (q.zscore20 != null) tech.push(kv("z-score 20", numOr(q.zscore20)));
    if (q.dist_ma200_pct != null) tech.push(kv("距 MA200", numOr(q.dist_ma200_pct, "%"), pnlClass(q.dist_ma200_pct)));
    if (q.stop_state) tech.push(kv("止损状态", escapeHtml(q.stop_state)));
    if (e.proxy || q.is_proxy) {
      tech.push(kv("标的距止损线", numOr(q.stop_distance_pct, "%")));
    } else if (q.stop_distance_pct != null || q.chandelier_stop != null) {
      const current = finiteNumber(h.current_price);
      const stop = finiteNumber(q.chandelier_stop);
      const distance = current > 0 && stop > 0 ? (current / stop - 1) * 100 : null;
      tech.push(kv("现价距止损线", Number.isFinite(distance) ? numOr(distance, "%") : DASH));
    }
    if (q.vol_target_weight != null) tech.push(kv("波动率目标仓位", numOr(q.vol_target_weight)));
    if (q.tag) tech.push(kv("因子状态", escapeHtml(q.tag)));
    if (q.pct_52w_range != null) {
      const p = Math.max(0, Math.min(100, q.pct_52w_range));
      tech.push(`<div class="bd-pos"><span class="bd-pos-lbl">52 周位置 ${Math.round(q.pct_52w_range)}</span>`
        + `<span class="bd-pos-track"><i style="left:${p}%"></i></span>`
        + `<span class="bd-pos-ends"><span>低</span><span>高</span></span></div>`);
    }
    if (tech.length) cols.push(`<div class="bd-col"><div class="bd-k">技术</div>${tech.join("")}</div>`);

    const r = e.range;
    if (h.quote_status?.intraday_range_available === false) {
      const reason = {
        local_accumulator: "仅有本地累计高低",
        stale_quote: "行情来自此前交易日",
      }[h.quote_status.intraday_range_reason] || "区间来源未核实";
      cols.push(`<div class="bd-col"><div class="bd-k">当日区间</div>`
        + kv("未知", reason) + "</div>");
    } else if (r && r.high != null && r.low != null) {
      const span = (r.high - r.low) || 1;
      const p = Math.max(0, Math.min(100, ((r.current - r.low) / span) * 100));
      cols.push(`<div class="bd-col"><div class="bd-k">当日区间</div>`
        + kv("振幅", r.range_pct == null ? DASH : fixed(r.range_pct, 1) + "%")
        + kv("现价", bookMoney(r.current, ccy))
        + `<div class="bd-pos"><span class="bd-pos-track"><i style="left:${p}%"></i></span>`
        + `<span class="bd-pos-ends"><span>${escapeHtml(String(r.low))}</span><span>${escapeHtml(String(r.high))}</span></span></div></div>`);
    }

    const risk = [
      kv("占总持仓市值", fmtPct(e.weight)),
      kv("市场内权重", fmtPct(e.position?.weight == null ? null : e.position.weight * 100)),
      kv("个股风控规则", e.computed ? (e.gates?.length ? "触发" : "未触发") : "未知"),
    ];
    const underlying = e.underlying || e.proxy || (q.is_proxy && q.source_ticker);
    if (underlying) risk.push(kv("杠杆产品跟踪标的", escapeHtml(underlying)));
    for (const [label, rows] of [["风控预警", e.gates], ["止损预警", e.stops]]) {
      for (const row of rows || []) {
        const note = [row.detail, row.action].filter(Boolean).map(riskText).join(" · ");
        risk.push(`<div class="bd-risk"><b>${label}</b>${escapeHtml(note || DASH)}</div>`);
      }
    }
    if (e.be) {
      risk.push(kv("回本需", fmtPct(e.be.breakeven_need_pct, 1), "neg"));
      // A 2x whose underlying has no volatility yet (SPCH → SPCX, listed too
      // recently) carries no drag figure — the Risk tab's copy of this row
      // already skips it; printing it here read "≈undefined%/月".
      if (e.be.leveraged && e.be.chop_drag_pct_per_month != null) {
        risk.push(kv("横盘 decay", "≈" + fixed(e.be.chop_drag_pct_per_month, 2) + "%/月"));
      }
    }
    if (e.conv) risk.push(kv("仓位 × 信心",
      `${e.conv.weight_pct}% · ${e.conv.avg_confidence == null ? "conf —" : `conf ${Math.round(e.conv.avg_confidence * 100)}%`}`,
      e.conv.quadrant === "high_risk" ? "neg" : ""));
    if (e.peer && e.peer.divergence_pp != null) risk.push(kv(
      `同行 vs ${escapeHtml(e.peer.best_peer_name || e.peer.best_peer || "")}`,
      (e.peer.divergence_pp > 0 ? "落后 " : "领先 ") + fixed(Math.abs(e.peer.divergence_pp), 1) + "pp",
      e.peer.divergence_pp > 0 ? "neg" : "pos"));
    cols.splice(1, 0, `<div class="bd-col"><div class="bd-k">风险</div>${risk.join("")}</div>`);

    if (e.t0) {
      cols.push(`<div class="bd-col"><div class="bd-k">T+0 信号</div>`
        + kv(stripEmoji(e.t0.grade_label || "信号"), numOr(e.t0.range_pos, "%"))
        + kv("缺口", numOr(e.t0.gap_pct, "%"), pnlClass(e.t0.gap_pct))
        + kv("振幅 / ATR", numOr(e.t0.range_used_atr, "×"))
        + `<div class="bd-note">${escapeHtml(stripEmoji(e.t0.grade_reason || ""))}</div></div>`);
    }

    const plan = [];
    if (e.add) {
      plan.push(kv("简报日期", escapeHtml(safe(DATA, "add_side", "as_of") || DASH)));
      plan.push(kv("加仓侧", escapeHtml(ADD_VERDICT_LABEL[e.add.verdict] || e.add.verdict || DASH)));
      plan.push(kv("距 20 日高", fmtPct(e.add.pct_from_high)));
      for (const line of [e.add.why, e.add.needs]) {
        if (line) plan.push(`<div class="bd-note">${escapeHtml(line)}</div>`);
      }
    }
    for (const line of e.levels || []) {
      plan.push(kv([line.date, line.label, line.fired && "已触发"].filter(Boolean).join(" · "),
        !line.numeric ? escapeHtml(line.cond) : line.isPct ? fmtPct(line.val) : fmtMoney(line.val, line.ccy)));
    }
    if (plan.length) cols.push(`<div class="bd-col"><div class="bd-k">计划与观察</div>${plan.join("")}</div>`);
    if (e.decisions) cols.push(`<div class="bd-col"><div class="bd-k">近期决策</div>`
      + e.decisions.slice(0, 3).map(d => kv(d.date || DASH, escapeHtml(d.action || DASH))).join("") + "</div>");

    const acts = (e.plans || []).slice(0, 3).map(a =>
      kv(`${escapeHtml(a.date || "")} ${escapeHtml(actionLabel(a.action))}`,
         a.confidence == null ? "" : "conf " + Math.round(a.confidence * 100) + "%")
      + (a.rationale ? `<div class="bd-note">${escapeHtml(String(a.rationale))}</div>` : "")).join("");
    const fills = (e.fills || []).slice(0, 3).map(f =>
      kv(`${escapeHtml(String(f.date || "").slice(0, 10))} ${escapeHtml(f.action || "")} ${escapeHtml(String(f.shares))}`,
         "@" + escapeHtml(String(f.price)))).join("");
    if (acts || fills) cols.push(`<div class="bd-col"><div class="bd-k">计划与成交</div>${acts}${fills}</div>`);

    if (e.bear || e.news) {
      const news = e.news ? ((e.news.items || []).slice(0, 3).map(it =>
        `<div class="bd-note">${escapeHtml(it.date || "")} · ${escapeHtml(it.title || "")}</div>`).join("")) : "";
      cols.push(`<div class="bd-col"><div class="bd-k">论点与消息</div>`
        + (e.bear ? `<div class="bd-note">${escapeHtml(e.bear.thesis || "")}</div>`
            + `<div class="bd-note">证伪：${escapeHtml(e.bear.falsifier || DASH)} · 盯：${escapeHtml(e.bear.watch || DASH)}</div>` : "")
        + news + `</div>`);
    }

    return cols.length ? `<div class="bd-grid">${cols.join("")}</div>`
      : `<div class="bd-empty">暂无数据</div>`;
  }

  // 日收益热力：与主表同一批 ticker、同一排序的行网格（#881）。
  // 原来是另一张卡里的色块 tile，读者要在两处对同一批标的；tile 里的白线和
  // 表里的 sparkline 还是两种表达。这里合成一处：逐日格 + 累计 + 走势线。
  // 支持点击日期列按当日收益排序并淡化其余列。
  let heatFocusCol = null;
  function renderBookHeat(order, allOrder = order) {
    const el = document.getElementById("book-heat");
    if (!el) return;
    const hist = safe(DATA, "holdings_history") || {};
    const cellOf = ({ h }) => {
      const series = (hist[h.ticker] || []).slice(-8)
        .filter(v => typeof v === "number" && isFinite(v));
      if (series.length < 2 || series[0] <= 0) return null;
      const diffs = series.slice(1).map((v, i) => (v / series[i] - 1) * 100).filter(v => isFinite(v));
      if (!diffs.length) return null;
      return { ticker: h.ticker, region: h.region, diffs, series };
    };
    const cells = order.map(cellOf).filter(Boolean);
    const scaleCells = allOrder === order ? cells : allOrder.map(cellOf).filter(Boolean);

    const meta = document.getElementById("book-heat-meta");
    if (!order.length) {
      el.innerHTML = '<div class="empty-state">当前筛选下没有持仓</div>';
      if (meta) meta.textContent = "";
      return;
    }
    if (!cells.length) {
      el.innerHTML = '<div class="empty-state">历史报价不足 · <a href="assets/data/dashboard.json">数据来源</a></div>';
      if (meta) meta.textContent = "";
      return;
    }
    const n = Math.max(...cells.map(c => c.diffs.length));
    if (heatFocusCol != null && heatFocusCol >= n) heatFocusCol = null;
    const heatMobile = typeof window !== "undefined" && typeof window.matchMedia === "function"
      && window.matchMedia("(max-width: 600px)").matches;
    // ≤600px hides the oldest day cells (CSS nth-last-child): the window and its label follow.
    const visibleDiffs = heatMobile ? Math.min(3, n) : n;
    const spanDays = visibleDiffs + 1;
    const totalOf = c => {
      const tail = c.series.slice(-(visibleDiffs + 1));
      if (tail.length < 2 || tail[0] <= 0) return null;
      const val = (tail[tail.length - 1] / tail[0] - 1) * 100;
      return isFinite(val) ? val : null;
    };
    // 满量程夹在 [2.5%, 9%]：全量数据定色阶，筛选只改行不改颜色含义
    const full = Math.max(2.5, Math.min(9, Math.max(...scaleCells.flatMap(c => c.diffs.map(Math.abs)))));
    const orderedCells = heatFocusCol == null ? cells : cells.slice().sort((a, b) => {
      const aPad = n - a.diffs.length, bPad = n - b.diffs.length;
      const av = heatFocusCol >= aPad ? a.diffs[heatFocusCol - aPad] : -Infinity;
      const bv = heatFocusCol >= bPad ? b.diffs[heatFocusCol - bPad] : -Infinity;
      return bv - av;
    });
    if (meta) {
      const colTxt = heatFocusCol == null ? "" : ` · 已按${heatFocusCol === n - 1 ? "最新" : "T" + MINUS + (n - 1 - heatFocusCol)}列`;
      meta.textContent = `±${fixed(full, 1)}%${colTxt}`;
      meta.title = "";
    }

    const head = `<div class="bh-row bh-head"><div class="bh-tk">标的</div>`
      + Array.from({ length: n }, (_, i) => {
        const lbl = i === n - 1 ? "最新" : MINUS + (n - 1 - i);
        const pressed = heatFocusCol === i ? "true" : "false";
        return `<div class="bh-c"><button type="button" class="bh-col-btn btn btn--ghost btn--sm" data-heat-col="${i}" aria-pressed="${pressed}" title="点击按当日收益排序">${lbl}</button></div>`;
      }).join("")
      + `<div class="bh-v">${spanDays} 日</div><div class="bh-s">走势</div></div>`;

    const body = orderedCells.map(c => {
      const pad = n - c.diffs.length;
      const blanks = Array.from({ length: pad }, (_, bi) =>
        `<div class="bh-c is-empty${heatFocusCol != null && heatFocusCol !== bi ? " is-dim" : ""}"></div>`).join("");
      const heat = c.diffs.map((d, di) => {
        const colIdx = pad + di;
        const strength = Math.abs(d) >= full / 2 ? " is-strong" : "";
        const direction = d === 0 ? "" : d > 0 ? ' data-direction="gain"' : ' data-direction="loss"';
        const dim = heatFocusCol != null && heatFocusCol !== colIdx ? " is-dim" : "";
        const hi = heatFocusCol === colIdx ? " is-focus-col" : "";
        const popTitle = escapeHtml(`${c.ticker} · ${colIdx === n - 1 ? "最新" : "T" + MINUS + (n - 1 - colIdx)}`);
        const popBody = escapeHtml(`${d >= 0 ? "+" : ""}${fixed(d, 2)}%`);
        return `<div class="bh-c${dim}${hi}${strength}"${direction} data-pop-title="${popTitle}" data-pop-body="${popBody}">${fixed(d, 1)}</div>`;
      }).join("");
      const unit = c.region === "hk" ? "HK$" : "$";
      const total = totalOf(c);
      return `<div class="bh-row"><div class="bh-tk"><span class="ticker region-${c.region}">${escapeHtml(c.ticker)}</span></div>`
        + blanks + heat
        + `<div class="bh-v ${total == null ? "muted" : pnlClass(total)}">${total == null ? DASH : fmtPct(total)}</div>`
        + `<div class="bh-s">${sparklineSVG(c.series, 56, 16, { label: c.ticker, unit, flatNote: `${spanDays} 日无变化` })}</div></div>`;
    }).join("");

    el.style.setProperty("--heat-cols", String(n));
    el.style.setProperty("--heat-mobile-cols", String(Math.min(3, n)));
    el._heatRedraw = () => renderBookHeat(order, allOrder);
    if (!el._heatMqWired && typeof window.matchMedia === "function") {
      el._heatMqWired = true;
      const mq = window.matchMedia("(max-width: 600px)");
      const redraw = () => { if (document.getElementById("book-heat") === el) el._heatRedraw?.(); };
      if (typeof mq.addEventListener === "function") mq.addEventListener("change", redraw);
      else if (typeof mq.addListener === "function") mq.addListener(redraw);
    }
    el.innerHTML = head + body;
    if (typeof el.querySelectorAll === "function") {
      el.querySelectorAll(".bh-col-btn").forEach(btn => {
        btn.addEventListener("click", () => {
          const idx = Number(btn.dataset.heatCol);
          heatFocusCol = heatFocusCol === idx ? null : idx;
          const focused = document.activeElement === btn;
          renderBookHeat(order, allOrder);
          if (focused) el.querySelector(`[data-heat-col="${idx}"]`)?.focus({ preventScroll: true });
        });
      });
    }
  }

  function attachBookEvents(grid, items) {
    if (!grid || !items || !items.length) return;
    let events = grid.querySelector(".book-events");
    if (!events) {
      events = document.createElement("div");
      events.className = "bd-col book-events";
      events.innerHTML = '<div class="bd-k">今日异动</div>';
      grid.insertBefore(events, grid.children[2] || null);
    }
    items.forEach(item => events.append(item));
  }

  // Rebuild on sort as well as refresh. Each event keeps its original renderer
  // and order. Ambiguous and off-book names stay readable in the index.
  function indexBookEvents(tbody) {
    renderMovers();
    renderAnomalies();
    tbody._bookPendingEvents = new Map();
    const rows = [...tbody.querySelectorAll(".book-row")];
    for (const item of document.querySelectorAll("#today-action-card .mover-card, #today-action-card .anomaly")) {
      const ticker = item.querySelector(".tk, .ticker").textContent;
      const matches = rows.filter(row => row.dataset.ticker === ticker);
      if (matches.length !== 1) continue;
      const row = matches[0];
      const link = document.createElement("button");
      link.type = "button";
      link.className = "event-link btn btn--secondary btn--sm";
      link.textContent = ticker + " " + item.querySelector(".pct, .muted").textContent;
      link.onclick = () => {
        if (row.hidden) {
          const filter = document.getElementById("book-filter");
          filter.value = "all";
          filter.dispatchEvent(new Event("change"));
        }
        window.openHoldingDrawer?.(ticker, row);
      };
      item.replaceWith(link);
      const list = tbody._bookPendingEvents.get(ticker) || [];
      list.push(item);
      tbody._bookPendingEvents.set(ticker, list);
    }
  }

  function renderBook() {
    const tbody = document.getElementById("book-tbody");
    if (!tbody) return;
    const holds = flatHoldings();
    const countEl = document.getElementById("book-count");
    if (countEl) countEl.textContent = String(holds.length);

    const ev = bookEvidence();
    const rgAction = Object.create(null);
    for (const [ticker, evidence] of Object.entries(ev)) {
      if (evidence.stops?.length) rgAction[ticker] = { txt: "止损", kind: "stop" };
      else if (evidence.gates?.length) rgAction[ticker] = { txt: "减仓", kind: "trim" };
    }

    const projectionDate = safe(DATA, "brief_projection", "as_of");
    const isSessionDate = day => typeof day === "string" && /^\d{4}-\d{2}-\d{2}$/.test(day);
    const datedVerdict = isSessionDate(projectionDate);
    const dateLabel = document.getElementById("book-date");
    if (dateLabel) dateLabel.textContent = datedVerdict ? "简报 " + projectionDate : "简报日期未核实";
    let usedProjection = false;
    const statusLabels = new Map([
      ["趋势ON", { short: "趋势成立", full: "趋势成立" }],
      ["趋势off·观望", { short: "观望", full: "趋势未确认·观望" }],
      ["趋势未知·短历史", { short: "数据不足", full: "历史数据不足" }],
      ["超卖·观望", { short: "超卖", full: "超卖·观望" }],
      ["止损/换1x", { short: "止损", full: "止损/转无杠杆" }],
    ]);
    const rows = holds.map(h => {
      const e = ev[h.ticker] || {};
      const proj = e.proj;
      let q = e.q || {}, action = rgAction[h.ticker] || null;
      if (proj) {
        usedProjection = true;
        q = { ...q, ...(proj.technical || {}) };
        const ra = (proj.risk || {}).action;
        if (ra) action = { txt: ra.label, kind: ra.kind };
      }
      const status = (proj && proj.status) || bookVerdict(q, action);
      const label = stripEmoji(status.label);
      const mapped = statusLabels.get(label);
      const fullLabel = mapped ? mapped.full : (label || DASH);
      const shortLabel = mapped ? mapped.short : fullLabel;
      const v = { ...status, label: shortLabel, shortLabel, fullLabel };
      if (v.state === "neutral" && /观望/.test(v.fullLabel)) v.state = "elevated";
      return { h, e, q, action, v };
    });

    const sortHeads = [...document.querySelectorAll("#book-table thead th[data-sort]")];
    const visibleHeads = () => sortHeads.filter(th => getComputedStyle(th).display !== "none");
    const columns = visibleHeads();
    if (bookSort && !columns.some(th => th.dataset.sort === bookSort.key)) bookSort = null;
    if (bookSort) {
      const { key, dir } = bookSort;
      rows.sort((a, b) => {
        const money = ["current_value", "cost_basis", "current_price"].includes(key);
        const fx = Number(safe(DATA, "fx", "usdhkd"));
        if (money && !(Number.isFinite(fx) && fx > 0) && a.h.region !== b.h.region)
          return String(a.h.region).localeCompare(String(b.h.region));
        const value = h => h[key] == null ? null : money && h.region === "hk" && Number.isFinite(fx) && fx > 0
          ? h[key] / fx : h[key];
        const av = value(a.h), bv = value(b.h);
        if (av == null && bv == null) return 0;
        if (av == null) return 1;
        if (bv == null) return -1;
        if (typeof av === "string") return dir === "asc" ? av.localeCompare(bv) : String(bv).localeCompare(av);
        return dir === "asc" ? av - bv : bv - av;
      });
    } else {
      // 默认：需要动作的排最前，同级浮亏深的在前
      rows.sort((x, y) => (x.v.rank - y.v.rank) || ((x.h.pnl_percent ?? 0) - (y.h.pnl_percent ?? 0)));
    }

    const shares = n => n == null || isNaN(n) ? DASH : Number(n).toLocaleString("en-US", { maximumFractionDigits: 0 });
    const price = (n, ccy) => n === 0 ? DASH : bookMoney(n, ccy);
    const activeDrawerTicker = tbody._activeDrawerTicker || null;
    // The rows are rebuilt on every refresh of the visible tab, and a focused
    // row that is replaced drops keyboard focus to <body> mid-read (#1624).
    const focusedRow = tbody.contains(document.activeElement)
      ? document.activeElement.closest("tr.book-row") : null;
    const focusedTicker = focusedRow ? focusedRow.dataset.ticker : null;
    const detailBuilders = new Map();
    const rowMeta = new Map();
    tbody.innerHTML = rows.map(({ h, e, q, v }) => {
      const holdingSession = h.day_session_date || safe(DATA, "delta", h.region, "session_date");
      const verdictBehind = datedVerdict && [holdingSession, e.q?.as_of].some(
        day => isSessionDate(day) && day > projectionDate);
      const statusHint = ` title="${escapeHtml(v.fullLabel)}" aria-label="${escapeHtml(v.fullLabel)}"`;
      const statusStale = verdictBehind && e.proj?.status
        ? '<small class="book-status-stale">早于最新行情</small>' : "";
      const verdictSource = verdictBehind ? '<div class="cell-sub">早于最新行情</div>' : "";
      const ccy = h.region === "hk" ? "HKD" : "USD";
      const unit = ccy === "HKD" ? "HK$" : "$";
      const isSelected = activeDrawerTicker === String(h.ticker || "");
      const prevCloseMissing = h.quote_status?.prev_close_available === false;

      const sessionDetail = `<div class="${pnlClass(h.today_change)}">当日盈亏 ${bookMoney(h.today_change, ccy, true)}</div>
        <div>标的涨跌 ${prevCloseMissing ? '<span title="前收盘价未核实">未知</span>' : fmtPct(h.today_change_pct)} · ${escapeHtml(holdingSession || "日期未核实")}</div>`;
      const buildDetail = () =>
        `<div class="book-facts">股数 ${shares(h.shares)} · 成本 ${price(h.cost_basis, ccy)} · 市值 ${bookMoney(h.current_value, ccy)} · 金额按本币显示
            · ${escapeHtml(v.fullLabel)} ${verdictSource}${sessionDetail}</div>${bookDetail(h, e)}`;
      detailBuilders.set(String(h.ticker || ""), buildDetail);
      rowMeta.set(String(h.ticker || ""), { h, v, ccy });
      const ccyBadge = h.region === "hk" ? "HK" : "US";
      return `
        <tr class="book-row" tabindex="0" role="button" aria-haspopup="dialog" data-selected="${isSelected ? "1" : "0"}" data-ticker="${escapeHtml(h.ticker || "")}">
          <td class="col-ticker"><span class="book-ticker-line"><span class="ticker region-${h.region}">${escapeHtml(h.ticker || DASH)}</span><span class="book-ccy">${ccyBadge}</span></span><small class="book-name" title="${escapeHtml((h.name || "").trim())}">${escapeHtml(h.name || "")}</small></td>
          <td class="book-status"><span class="matrix-status ${v.state}"${statusHint}><span>${escapeHtml(v.shortLabel)}</span></span>${statusStale}</td>
          <td class="num col-price cell-stack">
            <div class="cell-main">${bookAmount(h.current_price)}</div>
            <div class="cell-sub"><span class="book-k">市值</span> ${bookAmount(h.current_value)}</div>
          </td>
          <td class="num col-session book-session" title="${escapeHtml(holdingSession || "日期未核实")}"><span class="book-k">当日</span> <span class="${pnlClass(h.today_change_pct)}"${prevCloseMissing ? ' title="前收盘价未核实"' : ""}>${prevCloseMissing ? "未知" : fmtPct(h.today_change_pct)}</span></td>
          <td class="num col-pnl cell-stack">
            <div class="${pnlClass(h.pnl_abs)}">${bookAmount(h.pnl_abs, true)}</div>
            <div class="cell-sub"><span class="book-k">累计</span> <span class="${pnlClass(h.pnl_percent)}">${fmtPct(h.pnl_percent)}</span></div>
          </td>
        </tr>`;
    }).join("");
    const empty = document.createElement("tr");
    empty.className = "book-empty";
    empty.innerHTML = '<td colspan="5">' + (rows.length ? "无匹配持仓" : "暂无持仓") + '</td>';
    empty.hidden = rows.length > 0;
    tbody.append(empty);
    tbody._bookDetailBuilders = detailBuilders;
    tbody._bookRowMeta = rowMeta;
    if (focusedTicker != null) {
      const row = [...tbody.querySelectorAll("tr.book-row")]
        .find(r => r.dataset.ticker === focusedTicker);
      if (row) row.focus({ preventScroll: true });
    }

    const filter = document.getElementById("book-filter");
    if (filter) {
      const VIEWS = { all: "全部持仓", alert: "需处理" };
      const matchOf = (h, e, value) => value === "all"
        || (value === "alert" && Boolean(e.gates?.length || e.stops?.length));
      const counts = {
        all: rows.length,
        alert: rows.filter(({ h, e }) => matchOf(h, e, "alert")).length,
      };
      const riskUnavailable = rows.length > 0 && !rows[0].e.computed;
      if (riskUnavailable && filter.value === "alert") filter.value = "all";
      const viewLabel = document.getElementById("book-view-label");
      const viewOptions = [...document.querySelectorAll("#book-view-panel [data-view]")];
      const viewSegButtons = [...document.querySelectorAll("#book-view-seg [data-view]")];
      const apply = () => {
        let count = 0;
        const visibleRows = [];
        tbody.querySelectorAll(".book-row").forEach((row, i) => {
          const { h, e } = rows[i];
          const match = matchOf(h, e, filter.value);
          row.hidden = !match;
          if (match) { count++; visibleRows.push({ h, e }); }
        });
        renderBookHeat(visibleRows, rows);
        empty.hidden = count > 0;
        const result = document.getElementById("book-result");
        const warning = riskUnavailable;
        result.toggleAttribute("data-warning", Boolean(warning));
        const activeLabel = filter.value === "all" ? "全部" : (VIEWS[filter.value] || filter.value);
        result.textContent = warning ? "需处理 · 风控数据不可用"
          : (filter.value === "all" ? "" : `${activeLabel} · ${count}/${rows.length}`);
        result.hidden = !warning && filter.value === "all";
        result.removeAttribute("title");
        if (viewLabel) viewLabel.textContent = VIEWS[filter.value] || VIEWS.all;
        viewOptions.forEach(opt => {
          const key = opt.dataset.view;
          const label = opt.querySelector(".view-menu-label");
          const n = opt.querySelector(".n");
          const disabled = key === "alert" && riskUnavailable;
          opt.disabled = disabled;
          if (disabled) opt.setAttribute("aria-disabled", "true");
          else opt.removeAttribute("aria-disabled");
          const on = key === filter.value;
          opt.classList.toggle("is-current", on);
          opt.setAttribute("aria-selected", String(on));
          if (label) label.textContent = disabled ? "需处理 · 风控数据不可用" : (VIEWS[key] || key);
          if (n) n.textContent = disabled ? "" : String(counts[key] ?? 0);
        });
        viewSegButtons.forEach(btn => {
          const key = btn.dataset.view;
          const label = btn.querySelector(".view-seg-label");
          const n = btn.querySelector(".n");
          const disabled = key === "alert" && riskUnavailable;
          btn.disabled = disabled;
          if (disabled) {
            btn.setAttribute("aria-disabled", "true");
            btn.title = "需处理 · 风控数据不可用";
          } else {
            btn.removeAttribute("aria-disabled");
            btn.removeAttribute("title");
          }
          btn.setAttribute("aria-pressed", String(key === filter.value));
          if (label) label.textContent = VIEWS[key] || key;
          if (n) n.textContent = disabled ? "" : String(counts[key] ?? 0);
        });
        window.updatePageMeta?.();
      };
      filter.onchange = apply;
      apply();
    } else {
      renderBookHeat(rows);
    }
    if (document.getElementById("today-action-card")) indexBookEvents(tbody);

    const note = document.getElementById("book-note");
    if (note) {
      note.textContent = usedProjection ? "" : "等待最新简报";
      note.title = usedProjection ? "" : "兼容模式：等待最新简报。";
      note.hidden = usedProjection;
    }
    const meta = document.getElementById("book-meta");
    if (meta) {
      const sortNote = bookSort && ["current_value", "cost_basis", "current_price"].includes(bookSort.key)
        ? (Number(safe(DATA, "fx", "usdhkd")) > 0 ? "按 USD 等值排序（显示本币）" : "无汇率，按币种分组排序")
        : "";
      meta.textContent = sortNote || "本币";
      meta.title = "金额按本币显示";
      meta.setAttribute("aria-label", sortNote || "金额按本币显示");
    }

    const openHoldingDrawer = (ticker, trigger) => {
      const build = tbody._bookDetailBuilders?.get(ticker);
      if (!build || !window.ClawockDrawer) return;
      const metaInfo = tbody._bookRowMeta?.get(ticker);
      const pending = tbody._bookPendingEvents?.get(ticker);
      let html = build();
      if (pending && pending.length) {
        const tmp = document.createElement("div");
        tmp.innerHTML = html;
        attachBookEvents(tmp.querySelector(".bd-grid"), pending.map(n => n.cloneNode(true)));
        html = tmp.innerHTML;
      }
      tbody._activeDrawerTicker = ticker;
      tbody.querySelectorAll("tr.book-row").forEach(r => {
        r.dataset.selected = r.dataset.ticker === ticker ? "1" : "0";
      });
      const regionTxt = metaInfo?.h?.region === "hk" ? "港股 HKD" : "美股 USD";
      const subName = metaInfo?.h?.name ? ` · ${metaInfo.h.name}` : "";
      window.ClawockDrawer.open({
        kicker: `持仓证据 · ${regionTxt}`,
        title: `${ticker}${subName}`,
        html,
        trigger: trigger || tbody.querySelector(`tr.book-row[data-ticker="${ticker}"]`),
        onClose: () => {
          tbody._activeDrawerTicker = null;
          tbody.querySelectorAll("tr.book-row").forEach(r => { r.dataset.selected = "0"; });
        },
      });
    };
    if (typeof window !== "undefined") window.openHoldingDrawer = openHoldingDrawer;

    if (tbody.dataset.wired !== "1") {
      tbody.dataset.wired = "1";
      tbody.addEventListener("click", e => {
        if (e.target.closest("svg.is-scrub-spark")) return;
        const tr = e.target.closest("tr.book-row");
        if (tr && tbody.contains(tr)) openHoldingDrawer(tr.dataset.ticker || "", tr);
      });
      tbody.addEventListener("keydown", e => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.key !== "Enter" && e.key !== " ") return;
        const tr = e.target.closest("tr.book-row");
        if (!tr) return;
        e.preventDefault();
        openHoldingDrawer(tr.dataset.ticker || "", tr);
      });
    }

    // Wire sort headers. The clickable thing is a real <button> inside the
    // <th> (the ARIA sortable-table pattern): the header keeps its columnheader
    // role and carries aria-sort, while focus, Enter/Space and "this is
    // operable" come free from the button instead of being re-implemented. The
    // previous `th.onclick` had none of the three — no tabindex, no key
    // handler, no exposed sort state — in the same table whose rows already had
    // all of them (#1316), so the column order was mouse-only.
    const thead = document.querySelector("#book-table thead");
    const defaultSort = document.getElementById("book-default-sort");
    if (defaultSort) defaultSort.hidden = !bookSort;
    const paintSortState = () => {
      sortHeads.forEach(th => {
        const isActive = !!bookSort && th.dataset.sort === bookSort.key;
        th.classList.toggle("active-sort", isActive);
        // Only a real sort may claim one. The markup used to ship `active-sort`
        // plus a ▼ on 市值 while the default order is the verdict rank, which
        // aria-sort would now read out as a sort that is not happening.
        th.setAttribute("aria-sort", !isActive ? "none"
          : bookSort.dir === "asc" ? "ascending" : "descending");
        const btn = th.querySelector("button.sort-btn");
        if (!btn) return;
        const lbl = document.createElement("span");
        lbl.className = "sort-lbl";
        lbl.textContent = btn.textContent.replace(/[▲▼]/g, "").trim();
        if (isActive) {
          const arrow = document.createElement("span");
          arrow.className = "arr";
          arrow.setAttribute("aria-hidden", "true");
          arrow.textContent = bookSort.dir === "asc" ? "▲" : "▼";
          lbl.append(" ", arrow);
        }
        btn.replaceChildren(lbl);
      });
    };
    if (thead && thead.dataset.wired !== "1") {
      const selectSort = key => {
        if (!key) bookSort = null;
        else if (bookSort?.key === key) bookSort.dir = bookSort.dir === "asc" ? "desc" : "asc";
        else bookSort = { key, dir: "desc" };
        renderBook();
      };
      thead.dataset.wired = "1";
      defaultSort?.addEventListener("click", () => {
        const activeHead = bookSort ? sortHeads.find(th => th.dataset.sort === bookSort.key) : null;
        const headBtn = activeHead?.querySelector("button.sort-btn");
        const viewTrigger = document.getElementById("book-view-trigger");
        const segActive = document.querySelector("#book-view-seg .seg-btn[aria-pressed='true']");
        const fallback = viewTrigger && viewTrigger.offsetParent ? viewTrigger : segActive;
        const target = headBtn && headBtn.offsetParent ? headBtn : fallback;
        selectSort(null);
        target?.focus({ preventScroll: true });
      });
      sortHeads.forEach(th => {
        th.querySelector("button.sort-btn").addEventListener("click", () => selectSort(th.dataset.sort));
      });
      window.addEventListener("resize", () => {
        if (bookSort && !visibleHeads().some(th => th.dataset.sort === bookSort.key)) renderBook();
      });
    }
    paintSortState();
    // end sort headers
  }

  function renderAddCampaign() {
    const card = document.getElementById("add-campaign-card");
    const body = document.getElementById("add-campaign-body");
    const evidence = document.getElementById("add-campaign-evidence");
    const status = document.getElementById("add-campaign-status");
    if (!card || !body || !evidence || !status) return;
    const campaign = safe(DATA, "brief_projection", "add_campaign");
    if (!campaign) {
      status.textContent = "等待简报";
      status.className = "badge muted";
      body.innerHTML = '<div class="empty-state">待更新 · <a href="briefs.html">简报</a></div>';
      evidence.innerHTML = "";
      return;
    }
    if (campaign.status !== "current") {
      status.textContent = "历史简报";
      status.className = "badge muted";
      body.innerHTML = `<div class="revision-note" title="这份简报早于策略上线，不能据此判定所有持仓都被拒绝。">策略上线前简报</div>`;
    } else {
      const d = campaign.diagnostics || {};
      const tiers = d.tier_counts || {};
      // h3 和徽章之间没有分隔符，线上渲染成「ADD CAMPAIGNideas 0 · 授权 0/10」
      status.textContent = `· 想法 ${d.observed_idea_count ?? d.observed_candidate_count ?? 0} · 授权 ${d.authority_candidate_count || 0}/${d.held_names || 0}`;
      status.className = "badge muted";
      const stateLabel = {
        eligible: "可执行", waiting_timing: "等技术位", risk_blocked: "风险拦截",
        already_at_target: "tranche 已满", constraint_blocked: "约束拦截",
        insufficient_evidence: "证据不足",
        wait_pullback_rebreak: "候选·等回踩再突破",
        wait_information: "候选·等信息确认",
        candidate_only: "候选·仅观察",
      };
      const blockerLabel = {
        independent_evidence_families: "缺独立证据族",
        leveraged_requires_validated_evidence: "杠杆需 validated",
        negative_information: "负面信息",
        peer_laggard_avoidance: "同行落后",
        no_cash_or_target_room: "现金/目标空间不足",
        tranche_below_market_unit: "低于交易单位",
        open_add_order: "已有未结加仓",
        no_approved_setup: "无授权 setup",
        no_20d_breakout: "未突破20日高",
        no_short_peer_leadership: "短期同行领先不足",
        needs_information_confirmation: "等信息确认",
        needs_primary_evidence: "缺一手证据",
        overheated_wait_rebreak: "过热·等回踩再突破",
      };
      const rows = (campaign.candidates || []).slice().sort((a, b) =>
        String(a.leg || "").localeCompare(String(b.leg || "")) ||
        String(a.ticker || "").localeCompare(String(b.ticker || "")));
      // 十只票每只一张卡、每张重复同样四个 pill = 同一句话说十遍。全员同态时
      // 只留一行摘要，明细收进 details；有分歧时才逐个展开。(#875)
      const candidateRow = row => {
            const authorityBlockers = row.authority_blockers || [];
            const executionBlockers = row.execution_blockers || [];
            const families = (row.evidence_families || []).join(" + ") || "—";
            const sources = (row.sources || []).join(" + ") || "—";
            const prices = row.entry_price == null ? "未授权入场位" :
              `entry ${row.entry_price} · invalid ${row.invalidation_price ?? "—"}`;
            const early = row.early_trend || {};
            const earlyMetrics = early.metrics || {};
            const earlyLine = early.observed ? `<div class="campaign-detail"><b>early hint</b> ${escapeHtml((early.price_modes || []).join(" + ") || "—")} · info ${escapeHtml((early.information_modes || []).join(" + ") || "待确认")} · 5d residual ${earlyMetrics.residual_5d ?? "—"} · attention accel ${earlyMetrics.attention_acceleration ?? "—"}</div>` : "";
            return `<div class="add-campaign-row">
              <div><b class="ticker">${escapeHtml(row.ticker || "—")}</b>${row.is_proxy ? `<span class="campaign-tier">via ${escapeHtml(row.source_ticker || "underlying")}</span>` : ""}<span class="campaign-tier">${escapeHtml(row.tier || "none")}</span></div>
              <div><span class="campaign-state state-${escapeHtml(row.state || "unknown")}">${escapeHtml(stateLabel[row.state] || row.state || "unknown")}</span><span class="campaign-families">families ${escapeHtml(families)} · sources ${escapeHtml(sources)}</span></div>
              <div class="campaign-detail">${escapeHtml(prices)} · tranche ${row.target_tranche_level ?? 0} · max shares ${row.max_add_shares ?? 0}</div>
              ${earlyLine}
              <div class="campaign-blockers"><b>authority</b>${authorityBlockers.length ? authorityBlockers.map(v => `<span>${escapeHtml(blockerLabel[v] || v)}</span>`).join("") : "<span>none</span>"}<b>execution</b>${executionBlockers.length ? executionBlockers.map(v => `<span>${escapeHtml(blockerLabel[v] || v)}</span>`).join("") : "<span>none</span>"}</div>
            </div>`;
      };
      const legBlock = leg => {
        const inLeg = rows.filter(row => row.leg === leg);
        if (!inLeg.length) return `<section class="add-campaign-leg"><h4>${leg} · 0</h4><div class="empty-state">无</div></section>`;
        const counts = new Map();
        inLeg.forEach(r => {
          const lbl = stateLabel[r.state] || r.state || "unknown";
          counts.set(lbl, (counts.get(lbl) || 0) + 1);
        });
        const summaryParts = [...counts.entries()].map(([lbl, n]) => `${lbl} ${n}`).join(" · ");
        const names = inLeg.map(r => escapeHtml(r.ticker || "?")).join(" · ");
        return `<section class="add-campaign-leg"><h4>${leg} · ${inLeg.length} 只持仓</h4>`
          + `<div class="campaign-leg-summary">${inLeg.length} 只：${escapeHtml(summaryParts)} <span class="campaign-fold-names">${names}</span></div>`
          + inLeg.map(candidateRow).join("") + `</section>`;
      };
      body.innerHTML = `<div class="campaign-summary">想法 ${d.observed_idea_count ?? d.observed_candidate_count ?? 0} · 早期 ${d.early_exploration_ready_idea_count ?? d.early_exploration_ready_count ?? 0} · 成熟 ${tiers.validated || 0} / 探索 ${tiers.exploration || 0}</div><div class="add-campaign-legs">${legBlock("US")}${legBlock("HK")}</div>`;
    }

    const run = campaign.run_card;
    if (!run) {
      evidence.innerHTML = '<div class="revision-note" title="当前只显示生产候选状态，不显示回测结论。">独立验证未发布</div>';
      return;
    }
    const coverage = run.coverage || {};
    const horizon = (market, key) => {
      const row = safe(run, "markets", market, key) || {};
      if (!row.n) return `<div class="campaign-horizon"><b>${key.toUpperCase()}</b><span>样本中 · n=0</span></div>`;
      const ret = row.mean_return == null ? "—" : `${row.mean_return >= 0 ? "+" : ""}${fixed(row.mean_return * 100, 2)}%`;
      const hit = row.hit_rate == null ? "—" : `${fixed(row.hit_rate * 100, 1)}%`;
      return `<div class="campaign-horizon"><b>${key.toUpperCase()}</b><span>n=${row.n} · 均值 ${ret} · 命中率 ${hit}</span></div>`;
    };
    const market = key => `<section class="campaign-market"><h4>${key.toUpperCase()} 联合信号</h4>${horizon(key, "t1")}${horizon(key, "t5")}${horizon(key, "t20")}</section>`;
    const auth = coverage.authority_classifications || {};
    const earlyHorizon = (marketKey, horizonKey) => {
      const row = safe(run, "early_trend", marketKey, "observed", horizonKey) || {};
      const ret = row.mean_return == null ? "—" : `${row.mean_return >= 0 ? "+" : ""}${fixed(row.mean_return * 100, 2)}%`;
      const hit = row.hit_rate == null ? "—" : `${fixed(row.hit_rate * 100, 1)}%`;
      return `${horizonKey.toUpperCase()} n=${row.n ?? 0} · 均值 ${ret} · 命中率 ${hit}`;
    };
    const earlyCoverage = coverage.early_trend || {};
    evidence.innerHTML = `<div class="campaign-evidence-head"><b>独立验证 · ${escapeHtml(run.generated_at ? String(run.generated_at).slice(0, 10) : "—")}</b><span>样本中</span></div><div class="campaign-market-grid">${market("us")}${market("hk")}</div><div class="campaign-coverage"><b>早期候选</b> · US ${earlyHorizon("us", "t1")} / ${earlyHorizon("us", "t5")} · HK ${earlyHorizon("hk", "t1")} / ${earlyHorizon("hk", "t5")} · 观察 ${earlyCoverage.observed_candidates ?? 0} · 确认 ${earlyCoverage.information_confirmed ?? 0} · 探索 ${earlyCoverage.exploration_ready ?? 0}</div><div class="campaign-coverage">因子 ${coverage.factor_dates ?? "—"} 日 · 信息 ${coverage.information_dates ?? "—"} · 重叠 ${coverage.overlap_dates ?? "—"} · 前瞻 ${coverage.prospective_information_dates ?? "—"} · 未授权 ${auth.none ?? 0} / 探索 ${auth.exploration ?? 0} / 已验证 ${auth.validated ?? 0}</div>`;
  }

  function shadowCostTitle(assumptions, leg) {
    // 「模拟·非实盘」净额的口径说明，读 `costs.CostModel.as_dict()` 原样发布的
    // `cost_assumptions`：佣金先认账户事实 `account_commission`（#3062 起），旧的
    // `assumed_commission_bps` 只留给冻结的旧模型；税费逐项读 `regulatory_fees`。
    // 读不到的项写「未知」，不把 null 印成数字。
    const bps = value => `${Number(Number(value).toFixed(3))}bps`;
    const known = value => value != null && value !== "" && Number.isFinite(Number(value));
    const parts = [];
    const account = safe(assumptions, "account_commission");
    const accountBps = safe(account, "commission_bps", leg);
    const markets = safe(account, "markets");
    const legacyBps = safe(assumptions, "assumed_commission_bps", leg);
    if (Array.isArray(markets) && markets.includes(leg) && known(accountBps)) {
      parts.push(`佣金 ${bps(accountBps)}（账户申报`
        + (safe(account, "scenario") === "within_monthly_allowance" ? "，月度额度内" : "")
        + (safe(account, "usage_verified") === true ? "" : "，用量未核实") + "）");
    } else if (known(legacyBps)) {
      parts.push(`佣金 ${bps(legacyBps)}（假设，非实测）`);
    } else {
      parts.push("佣金未知");
    }
    const spread = safe(assumptions, "spread_bps", leg);
    const share = safe(assumptions, "spread_share");
    parts.push(known(spread) && known(share)
      ? `半点差 ${bps(Number(spread) * Number(share))}（假设）` : "点差未知");
    const fees = safe(assumptions, "regulatory_fees", leg);
    const names = { stamp_duty: "印花税", sfc: "证监会", afrc: "会财局", exchange: "交易费",
      ccass: "结算费", sec: "SEC", taf: "TAF" };
    const fee = [];
    if (fees && typeof fees === "object") {
      for (const [key, spec] of Object.entries(fees)) {
        const name = names[key] || key;
        const side = safe(spec, "side") === "sell" ? "（卖出）" : "/边";
        if (known(safe(spec, "bps"))) fee.push(`${name} ${bps(spec.bps)}${side}`);
        else if (known(safe(spec, "per_share"))) {
          const through = safe(spec, "effective_through");
          fee.push(Number(spec.per_share) === 0
            ? `${name} 暂免${through ? `至 ${through}` : ""}`
            : `${name} $${Number(spec.per_share)}/股${side}`);
        }
      }
    }
    const asOf = safe(assumptions, "regulatory_fees", "as_of");
    if (fee.length) parts.push(`${fee.join("、")}（按${asOf ? ` ${asOf} ` : ""}现行费率回算）`);
    else parts.push("税费未计");
    return `毛额不含成本。净额扣：${parts.join(" + ")}`
      + (safe(assumptions, "impact_source") === "off" || !safe(assumptions, "impact_source")
        ? "，冲击成本未建模。" : "。");
  }

  function renderShadowPortfolioCard() {
    const empty = document.getElementById("shadow-portfolio-empty");
    const content = document.getElementById("shadow-portfolio-content");
    if (!empty || !content) return;
    const sidecar = safe(DATA, "shadow_portfolio");
    const summary = document.getElementById("shadow-portfolio-summary");
    const coverageNote = document.getElementById("shadow-coverage-note");
    if (sidecar && sidecar.computed === false) {
      if (summary) summary.textContent = "政策模拟本次无法计算";
      empty.textContent = "政策模拟本次无法计算";
      empty.style.display = "";
      content.style.display = "none";
      if (coverageNote) coverageNote.style.display = "none";
      return;
    }
    empty.textContent = "数据不足";
    const signedMoney = (value, currency) => {
      if (value == null || !isFinite(value)) return DASH;
      const sign = value > 0 ? "+" : value < 0 ? MINUS : "";
      return sign + fmtMoney(Math.abs(value), currency);
    };
    const curves = (sidecar && sidecar.curves) || {};
    const skippedMarks = [...new Set(Object.values(curves).flatMap(
      book => (safe(book, "mark_coverage", "skipped_dates") || []).map(row => row.date)
    ).filter(Boolean))];
    if (coverageNote) {
      coverageNote.textContent = skippedMarks.length
        ? `缺行情 ${skippedMarks.length} 日`
        : "";
      coverageNote.style.display = skippedMarks.length ? "" : "none";
    }
    // The sidecar judges every run whether this curve still stands for the
    // policy (`coverage.representative`: fill rate against its own floor). With
    // 28 of 322 legs filled the difference is the result of the few legs the
    // constraints let through, so it is not called timing alpha (#2337).
    const coverage = safe(sidecar, "coverage");
    const fillRate = Number(safe(coverage, "fill_rate"));
    const fillFloor = Number(safe(coverage, "minimum_representative_fill_rate"));
    const unrepresentative = safe(coverage, "representative") === false
      && Number.isFinite(fillRate) && Number.isFinite(fillFloor);
    const coverageText = unrepresentative
      ? `成交 ${safe(coverage, "filled_legs")}/${(Number(safe(coverage, "filled_legs")) || 0) + (Number(safe(coverage, "skipped_legs")) || 0)}（${fixed(fillRate * 100, 1)}%）< ${fixed(fillFloor * 100)}%`
      : "";
    const estimand = document.getElementById("shadow-estimand-headline");
    if (estimand) {
      estimand.textContent = unrepresentative
        ? `${coverageText} · 仅少数腿`
        : "累计差=模拟 timing alpha（毛）";
    }
    const counts = (sidecar && sidecar.fill_counts) || {};
    const countValue = key => Number.isFinite(counts[key]) ? counts[key] : null;
    const realCount = countValue("real_trade");
    const ohlcCount = countValue("ohlc_assumption");
    const closeCount = countValue("canonical_close_fallback");
    const skippedCount = countValue("skipped");
    const countText = value => value == null ? DASH : value.toLocaleString("en-US");
    if (summary) {
      // 「差」一直是毛的：shadow 按 qty*price 成交，零佣金零点差。#1213 起
      // sidecar 同时发净额，两个数并排印 —— 只印一个的那个版本里，读者拿到的
      // 是一条待打折的择时 alpha，而页面上没有任何一处说它待打折。
      const netUsd = safe(sidecar, "net_cumulative_diff", "USD");
      const netHkd = safe(sidecar, "net_cumulative_diff", "HKD");
      const netText = (netUsd == null && netHkd == null) ? ""
        : ` · 净 USD ${signedMoney(netUsd, "USD")} / HKD ${signedMoney(netHkd, "HKD")}`;
      summary.textContent = `模拟·非实盘 · ${unrepresentative ? `${coverageText} · ` : ""}毛 USD ${signedMoney(safe(sidecar, "cumulative_diff", "USD"), "USD")}`
        + ` · HKD ${signedMoney(safe(sidecar, "cumulative_diff", "HKD"), "HKD")}`
        + netText
        + (skippedMarks.length ? ` · 缺行情 ${skippedMarks.length}` : "");
    }
    const hasData = ["USD", "HKD"].some(
      ccy => Array.isArray(safe(curves, ccy, "curve"))
        && safe(curves, ccy, "curve").some(
          row => row && row.followed_sim != null && row.buy_and_hold != null
            && Number.isFinite(Number(row.followed_sim))
            && Number.isFinite(Number(row.buy_and_hold))
        )
    );
    empty.style.display = hasData ? "none" : "";
    content.style.display = hasData ? "" : "none";
    if (!hasData) return;

    ["USD", "HKD"].forEach(currency => {
      const el = document.getElementById(`shadow-diff-${currency.toLowerCase()}`);
      if (!el) return;
      const value = safe(sidecar, "cumulative_diff", currency);
      const net = safe(sidecar, "net_cumulative_diff", currency);
      el.textContent = signedMoney(value, currency)
        + (net == null ? "" : ` · 净 ${signedMoney(net, currency)}`);
      el.className = `val ${pnlClass(value)}`;
      const assumptions = safe(sidecar, "cost_assumptions");
      if (assumptions) el.title = shadowCostTitle(assumptions, currency === "USD" ? "us" : "hk");
    });

    const countMap = {
      "shadow-fill-real": realCount,
      "shadow-fill-ohlc": ohlcCount,
      "shadow-fill-close": closeCount,
      "shadow-fill-skipped": skippedCount,
    };
    Object.entries(countMap).forEach(([id, value]) => {
      const el = document.getElementById(id);
      if (el) el.textContent = countText(value);
    });
    const filled = ["real_trade", "ohlc_assumption", "canonical_close_fallback"]
      .reduce((sum, key) => sum + (Number(counts[key]) || 0), 0);
    const skipped = Number(counts.skipped) || 0;
    const total = filled + skipped;
    const constraint = document.getElementById("shadow-constraint-note");
    if (constraint) {
      const skippedPct = total ? Math.round(skipped / total * 100) : 0;
      constraint.textContent = total
        ? `约束未成交 ${skipped}/${total}（${skippedPct}%）${skipped > filled ? " · 多数未成交" : ""}`
        : "无成交记录";
    }
    const asof = document.getElementById("shadow-asof");
    if (asof) asof.textContent = sidecar.as_of ? ` · 数据 ${sidecar.as_of}` : "";
  }

  function renderRiskMetrics() {
    const r = safe(DATA, "risk") || {};
    const us = r.us || {}, hk = r.hk || {}, combined = r.combined || {}, lev = r.leveraged_exposure || {};
    // US β is painted against the policy line the high_beta alert reads (#2984,
    // #2989), published as risk_guardrail.caps.us_beta_max; amber from two
    // thirds of it. No published line, no policy colour. HK β has no cap.
    const cap = Number(((safe(DATA, "risk_guardrail") || {}).caps || {}).us_beta_max);
    const usBetaMax = cap > 0 ? cap : NaN;
    const formatNumber = v => fixed(Number(v), 2);
    let hasMissingRisk = false;
    const setNum = (id, v, fmt = 'num') => {
      const el = document.getElementById(id);
      if (!el) return;
      if (v == null || isNaN(v)) { hasMissingRisk = true; el.textContent = DASH; el.className = "val neutral"; return; }
      let text;
      if (fmt === 'pct') text = fixed(v * 100, 1) + '%';
      else if (fmt === 'pct_signed') text = (v >= 0 ? '+' : '') + fixed(v * 100, 1) + '%';
      else text = formatNumber(v);
      el.textContent = text;
      // Color by sign / threshold
      let cls = "val";
      if (id === 'risk-beta-us') cls += v > usBetaMax ? ' neg' : (v > usBetaMax * 2 / 3 ? ' warn-text' : '');
      else if (id === 'risk-beta-hk') cls += v > 3 ? ' neg' : (v > 2 ? ' warn-text' : '');
      else if (id === 'risk-vol') cls += v > 0.5 ? ' neg' : (v > 0.35 ? ' warn-text' : '');
      else if (id === 'risk-sharpe') cls += v < 0 ? ' neg' : (v > 1 ? ' pos' : '');
      else if (id === 'risk-margin') cls += v > 10 ? ' neg' : '';
      el.className = cls;
    };
    setNum('risk-beta-us', us.beta_spx);
    setNum('risk-beta-hk', hk.beta_hsi);
    setNum('risk-vol', combined.vol_30d_annualized, 'pct');
    // Max DD 已移除 — 历史最大回撤集中显示在「历史利润极值 & 回撤恢复」卡(净化本金口径)，
    // 不在此处重复(且 Risk Metrics 是滚动 30d 风险统计，与全历史回撤口径不同)。
    setNum('risk-sharpe', combined.sharpe_30d);
    setNum('risk-margin', lev.margin_at_risk_pct);  // already in pct form

    const missing = document.getElementById("risk-missing");
    if (missing) missing.hidden = !hasMissingRisk;
    const alerts = r.alerts || [];
    document.getElementById('risk-alert-count').textContent = alerts.length ? `(${alerts.length})` : '';
    const ALERT_ZH = {
      high_beta: "高 β", high_vol: "高波动", deep_dd: "深回撤",
      negative_sharpe: "负夏普", high_leverage: "高杠杆",
      risk_data_stale: "风险数据已过期", risk_data_coverage: "风险数据覆盖不足",
      insufficient_observations: "样本不足", correlated_cluster: "相关持仓集中",
      diversification_illusion: "分散度不足",
    };
    // Format only measured values after '='; keep threshold wording intact.
    const detail = a => (a.detail || '').replace(/(=\s*)(-?\d+\.\d{3,})/g,
      (_match, prefix, value) => prefix + formatNumber(value));
    const html = alerts.map(a =>
      `<div class="risk-alert ${a.severity || 'high'}"><span class="icon" aria-hidden="true"></span>
         <div><strong>${escapeHtml(ALERT_ZH[a.type] || a.type)}</strong>: ${escapeHtml(detail(a))}</div>
       </div>`
    ).join('');
    document.getElementById('risk-alerts').innerHTML = html;
  }

  // 硬闸计数的走势。刻意不用 sparklineSVG：那支按「末值 > 首值 = 绿」着色，
  // 而这里的极性是反的 —— 闸触发得少是好事，12 → 6 必须读成收敛而不是下跌。
  // 固定尺寸，所以它不参与布局位移（CLS 判据同 hero-rail 预留）。
  function guardrailTrendSVG(counts, w = 76, h = 16) {
    const pts = counts.filter(v => typeof v === "number" && isFinite(v));
    if (pts.length < 2) return "";
    const min = Math.min(...pts), max = Math.max(...pts);
    const range = max - min || 1;
    const stepX = (w - 4) / (pts.length - 1);
    const xy = (v, i) => [2 + i * stepX, h - 2 - ((v - min) / range) * (h - 4)];
    const path = pts.map((v, i) => {
      const [x, y] = xy(v, i);
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ");
    const first = pts[0], last = pts[pts.length - 1];
    const cls = last < first ? "gt-easing" : (last > first ? "gt-tightening" : "gt-flat");
    const [lx, ly] = xy(last, pts.length - 1);
    return `<svg class="gt-spark ${cls}" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true">`
      + `<path d="${path}" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round" stroke-linecap="round"/>`
      + `<circle cx="${lx.toFixed(1)}" cy="${ly.toFixed(1)}" r="1.7" fill="currentColor"/></svg>`;
  }

  // 「这条闸触发多久了」。天数是**简报记录日**（guardrail_history 每份简报一行、
  // 按日期幂等），所以周末和假日是缺行不是 0 —— 数行，不减日期。capped 表示这段
  // 连续记录一直顶到文件最早一行（2026-07-15 开始，之前的重建不出来），所以写
  // 「至少 N 次简报记录」而不是把一个下界当成确数印出来。
  function guardrailAgeLabel(entry) {
    const days = entry && entry.age_days;
    if (typeof days !== "number") return "";
    const line = (cls, title, text) =>
      `<button type="button" class="risk-age btn btn--ghost btn--sm ${cls}" data-pop-title="数据新鲜度" data-pop-body="${escapeHtml(title)}">${text}</button>`;
    if (days === 0) return line("is-new", "最新简报记录时还没有这一条", "最新记录后新增");
    const capped = entry.age_capped === true;
    return line("", `按简报记录日计，非日历日${capped ? "；记录始于文件最早一行，实际可能更久" : ""}`,
                `${capped ? "至少 " : "连续 "}${days} 次简报记录`);
  }

  function renderRiskGuardrail() {
    const g = safe(DATA, "risk_guardrail");
    const targets = [
      {
        countEl: document.getElementById("guardrail-count"),
        dirEl: document.getElementById("guardrail-directive"),
        listEl: document.getElementById("guardrail-list"),
        compact: false,
      },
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
    const SEV_CLASSES = new Set(['critical', 'high', 'medium']);
    const SEV_PCT = { critical: 100, high: 74, medium: 46 };
    const row = (sev, detail, action, age, compact) => {
      const sevCls = SEV_CLASSES.has(sev) ? sev : 'high';
      const bar = compact ? '' : `<div class="risk-meter" aria-hidden="true"><i style="width:${SEV_PCT[sevCls] || 70}%"></i></div>`;
      return `<div class="risk-alert ${sevCls}${compact ? '' : ' is-elev'}">
         <span class="icon" aria-hidden="true"></span>
         <div><strong>${highlightKeywords(escapeHtml(detail || ''))}</strong>${bar}${action ? `<div class="muted u-type-xs u-margin-top-s1">→ ${highlightKeywords(escapeHtml(action))}</div>` : ''}</div>
         ${age || ''}
       </div>`;
    };
    const rows = [
      ...breaches.map(b => ({ severity: b.severity, detail: stripEmoji(b.detail), action: riskActionText(b.action), age: guardrailAgeLabel(b) })),
      ...stops.map(s => ({ severity: s.severity || 'critical', detail: stripEmoji(s.detail), action: riskActionText(s.action), age: guardrailAgeLabel(s) })),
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
      const visibleRows = compact ? compactRows.slice(0, 3) : compactRows;
      const html = visibleRows.map(r => row(r.severity, r.detail, compact ? "" : r.action, compact ? "" : r.age, compact)).join('');
      const hidden = compact ? Math.max(0, compactRows.length - visibleRows.length) : 0;
      const tail = hidden
        ? `<div class="overview-gates-more">另有 ${hidden} 项未列出</div>` : '';
      listEl.innerHTML = (html && html + tail)
        || '<div class="muted u-type-sm">仓位/单因子/杠杆均在阈值内</div>';
    });

    // Severity segmented filter on Risk tab
    const filterWrap = document.getElementById("guardrail-filters");
    const riskList = document.getElementById("guardrail-list");
    if (filterWrap && riskList && typeof filterWrap.querySelectorAll === "function") {
      const sevCounts = {
        all: compactRows.length,
        critical: compactRows.filter(r => (r.severity || "high") === "critical").length,
        high: compactRows.filter(r => (r.severity || "high") === "high").length,
        medium: compactRows.filter(r => (r.severity || "high") === "medium").length,
      };
      const items = [["all", "全部"], ["critical", "严重"], ["high", "高"], ["medium", "中"]]
        .filter(([k]) => k === "all" || sevCounts[k] > 0);
      const activeSev = (filterWrap.dataset && filterWrap.dataset.active) || "all";
      filterWrap.innerHTML = items.map(([k, lbl]) =>
        `<button type="button" class="filter-tab btn btn--ghost" data-sev="${k}" aria-pressed="${activeSev === k}">${lbl}<span class="n">${sevCounts[k]}</span></button>`
      ).join("");
      const applySev = sev => {
        if (filterWrap.dataset) filterWrap.dataset.active = sev;
        filterWrap.querySelectorAll("[data-sev]").forEach(b =>
          b.setAttribute("aria-pressed", String(b.dataset.sev === sev)));
        if (typeof riskList.querySelectorAll === "function") {
          riskList.querySelectorAll(".risk-alert").forEach(card => {
            card.hidden = sev !== "all" && !card.classList.contains(sev);
          });
        }
      };
      filterWrap.querySelectorAll("[data-sev]").forEach(b =>
        b.addEventListener("click", () => applySev(b.dataset.sev)));
      applySev(sevCounts[activeSev] ? activeSev : "all");
    }

    // 走势只上完整卡：overview 的紧凑卡只有三个槽位，再加一行会挤掉一条闸。
    const trendEl = document.getElementById("guardrail-trend");
    if (trendEl) {
      const hist = (g.breach_history || []).filter(p => p && typeof p.count === "number");
      const svg = guardrailTrendSVG(hist.map(p => p.count));
      if (!svg) {
        trendEl.hidden = true;
        trendEl.innerHTML = "";
      } else {
        const first = hist[0], last = hist[hist.length - 1];
        trendEl.hidden = false;
        trendEl.innerHTML = `<span class="gt-trend-lbl">近 ${hist.length} 个记录日</span>${svg}`
          + `<span class="gt-trend-val">${first.count} → ${last.count}</span>`
          + `<span class="gt-trend-span">${escapeHtml(first.date)} 起</span>`;
      }
    }
  }

  let tapeActiveView = "quant";
  function syncTapeView() {
    const qCard = document.getElementById("quant-card");
    const tCard = document.getElementById("t0-card");
    const seg = document.getElementById("tape-view-seg");
    const meta = document.getElementById("market-tape-meta");
    const qCount = Object.keys((safe(DATA, "quant_signals") || {}).rows || {}).length;
    const tCount = Object.keys((safe(DATA, "t0_setups") || {}).rows || {}).length;
    if (meta) {
      const parts = [];
      if (qCount) parts.push(`量化 ${qCount} 票`);
      if (tCount) parts.push(`T+0 ${tCount} 票`);
      meta.textContent = parts.join(" · ");
    }
    if (!qCard || !tCard || !seg) return;
    if (typeof seg.querySelectorAll === "function") {
      seg.querySelectorAll("button[data-tape]").forEach(btn => {
        const nEl = btn.querySelector(".n");
        if (!nEl) return;
        const c = btn.dataset.tape === "quant" ? qCount : tCount;
        nEl.textContent = c ? ` ${c}` : "";
      });
    }
    const both = qCount > 0 && tCount > 0;
    seg.hidden = !both;
    if (both) {
      if (seg.dataset && seg.dataset.tapeWired !== "1" && typeof seg.addEventListener === "function") {
        seg.dataset.tapeWired = "1";
        seg.addEventListener("click", event => {
          const btn = event.target.closest("button[data-tape]");
          if (!btn) return;
          tapeActiveView = btn.dataset.tape || "quant";
          syncTapeView();
        });
      }
      if (typeof seg.querySelectorAll === "function") {
        seg.querySelectorAll("button[data-tape]").forEach(btn => {
          btn.setAttribute("aria-pressed", String(btn.dataset.tape === tapeActiveView));
        });
      }
      qCard.style.display = tapeActiveView === "quant" ? "" : "none";
      tCard.style.display = tapeActiveView === "t0" ? "" : "none";
    } else {
      qCard.style.display = qCount > 0 ? "" : "none";
      tCard.style.display = tCount > 0 ? "" : "none";
    }
  }

  function renderQuantSignals() {
    const qs = safe(DATA, "quant_signals");
    const card = document.getElementById('quant-card');
    if (!card) return;
    const rows = (qs && qs.rows) || {};
    const names = Object.keys(rows);
    if (!names.length) { card.style.display = 'none'; if (typeof syncTapeView === "function") syncTapeView(); return; }
    card.style.display = '';
    // `as_of` is the run date; each row carries the session its numbers are
    // from, and the two legs sit on different ones (#2311). The oldest row per
    // leg is the one the label names.
    const quantData = {};
    Object.values(rows).forEach(r => {
      const leg = /^(us|hk)/i.exec(r.code || '');
      if (!leg || !r.row_as_of) return;
      const key = leg[1].toUpperCase();
      if (!quantData[key] || r.row_as_of < quantData[key]) quantData[key] = r.row_as_of;
    });
    const quantLegs = Object.keys(quantData).sort();
    document.getElementById('quant-asof').textContent = (qs.as_of || '') +
      (quantLegs.length ? ' · 数据 ' + quantLegs.map(k => `${k} ${quantData[k]}`).join(' · ') : '');
    const num = t0Num;
    document.getElementById('quant-tbody').innerHTML = names.map(k => {
      const r = rows[k];
      const state = r.status && r.status !== 'fresh'
        ? `<div class="u-type-xs u-ink-warning">${escapeHtml(String(r.status))} · ${escapeHtml(String(r.row_as_of || r.last_good_as_of || '无日期'))}${r.stale_reason ? ` · ${escapeHtml(String(r.stale_reason))}` : ''}</div>`
        : '';
      return `<tr><td class="txt"><strong>${escapeHtml(String(k))}</strong>${r.note ? `<div class="muted u-type-xs">${escapeHtml(r.note)}</div>` : ''}</td>` +
        `<td class="txt">${escapeHtml(String(r.tag || ''))}${state}</td>` +
        `<td class="num">${num(r.rsi14)}</td>` +
        `<td class="num">${num(r.zscore20)}</td>` +
        `<td class="num${t0Tone(r.dist_ma200_pct)}">${num(r.dist_ma200_pct, '%')}</td>` +
        `<td class="num${t0Tone(r.stop_distance_pct)}">${num(r.stop_distance_pct, '%')}</td>` +
        `<td class="num">${num(r.vol_target_weight)}</td></tr>`;
    }).join('');
    const rev = safe(DATA, "quant_signal_review");
    const edgeEl = document.getElementById('quant-edge');
    if (rev && rev.summary) {
      edgeEl.textContent = `因子 edge 自检 · T+1：${rev.summary}`;
    } else {
      edgeEl.textContent = '因子有效性：正在积累样本';
    }
    if (typeof syncTapeView === "function") syncTapeView();
  }

  // Cells of the quant / T+0 tables: at most two decimals, never the producer's
  // raw float (16.3661% beside the holdings table's +16.37%, #2285). `signed`
  // prints the + a daily change carries everywhere else on the page.
  function t0Num(v, suf = '', signed = false) {
    const value = finiteNumber(v);
    if (value == null) return DASH;
    const n = +value.toFixed(2);
    return `${signed && n > 0 ? '+' : ''}${numText(n)}${suf}`;
  }

  function t0Tone(v) {
    const n = finiteNumber(v);
    if (n == null) return '';
    return n < 0 ? ' neg' : ' pos';
  }

  // Which session the T+0 rows belong to, per market. One 「收盘信号」 for the
  // whole table mislabelled an intraday US snapshot whenever HK was shut (#2302).
  function t0SessionLabel(t0) {
    const closed = t0.market_closed || {};
    const sessions = t0.session_date || {};
    const markets = Object.keys(closed);
    if (!markets.length) return '';
    if (markets.every(m => closed[m]) && !Object.keys(sessions).length) return ' · 收盘信号';
    const name = { hk: '港股', us: '美股' };
    return ' · ' + markets.map(m =>
      `${name[m] || m} ${closed[m] ? '收盘' : '盘中'}${sessions[m] ? ' ' + String(sessions[m]).slice(5) : ''}`
    ).join(' / ');
  }

  function renderT0Setups() {
    const t0 = safe(DATA, "t0_setups");
    const card = document.getElementById('t0-card');
    if (!card) return;
    const rows = (t0 && t0.rows) || {};
    const names = Object.keys(rows);
    if (!names.length) { card.style.display = 'none'; if (typeof syncTapeView === "function") syncTapeView(); return; }
    card.style.display = '';
    const t0At = new Date(t0.as_of || '');
    const t0Stamp = /T\d/.test(t0.as_of || '') && !isNaN(t0At)
      ? t0At.toLocaleString('sv-SE', { timeZone: 'Asia/Hong_Kong' }).slice(5, 16) + ' HKT'
      : (t0.as_of || '');
    document.getElementById('t0-asof').textContent = t0Stamp + t0SessionLabel(t0);
    const num = t0Num;
    // 追高排前面（最该看的牌面）。档位在牌面上画成圆点，不印 emoji（#869）。
    const order = { '🔴': 0, '🟡': 1, '⚪': 2 };
    const gradeText = { '🔴': '红档', '🟡': '黄档', '⚪': '白档' };
    const gradeTone = { '🔴': 'bad', '🟡': 'warn', '⚪': 'idle' };
    names.sort((a, b) => (order[rows[a].grade] ?? 3) - (order[rows[b].grade] ?? 3));
    document.getElementById('t0-tbody').innerHTML = names.map(k => {
      const r = rows[k];
      const lev = r.leveraged ? `<span class="muted u-type-xs"> ${escapeHtml(String(r.leveraged))}</span>` : '';
      const vw = (r.vs_vwap_pct != null)
        ? `<div class="muted u-type-xs">VWAP ${num(r.vs_vwap_pct, '%', true)}</div>` : '';
      return `<tr><td class="txt"><strong>${escapeHtml(String(k))}</strong>${lev}</td>` +
        `<td class="txt"><span class="grade-dot" data-tone="${gradeTone[r.grade] || 'idle'}" aria-hidden="true"></span>${escapeHtml(stripEmoji(r.grade_label) || gradeText[r.grade] || DASH)}` +
        `<div class="muted u-type-xs">${escapeHtml(stripEmoji(r.grade_reason))}</div>${vw}</td>` +
        `<td class="num">${num(r.range_pos, '%')}</td>` +
        `<td class="num${t0Tone(r.today_change_pct)}">${num(r.today_change_pct, '%', true)}</td>` +
        `<td class="num${t0Tone(r.gap_pct)}">${num(r.gap_pct, '%', true)}</td>` +
        `<td class="num">${num(r.range_used_atr, '×')}</td></tr>`;
    }).join('');
    // 数据背书：牌面命中率（T+1 对账，n<20 标样本不足）
    const rev = safe(DATA, "t0_setup_review");
    let backing = '';
    if (rev && rev.summary) {
      backing = `T+0 复盘 · ${rev.days_logged || 0} 个交易日 · T+1：${stripEmoji(rev.summary)}`;
    }
    const t0Note = document.getElementById('t0-note');
    t0Note.textContent = backing;
    t0Note.hidden = !backing;
    if (typeof syncTapeView === "function") syncTapeView();
  }

  function renderLevRegime() {
    const r = safe(DATA, "lev_regime");
    const card = document.getElementById('lev-regime-card');
    if (!card) return;
    if (!r || !r.tier) { card.style.display = 'none'; return; }
    card.style.display = '';
    const TIER = { green: '满杠杆制度', amber: '半杠杆制度', red: '清杠杆制度' };
    const hk = r.hk || r;   // top-level mirrors HK for backward compat
    const badge = document.getElementById('lev-regime-badge');
    badge.className = 'regime-badge ' + hk.tier;
    document.getElementById('lev-regime-label').textContent = TIER[hk.tier] || hk.tier;
    document.getElementById('lev-regime-cap').textContent =
      (hk.lev_cap_mult == null) ? '' : `杠杆ETF上限 ×${hk.lev_cap_mult}`;
    document.getElementById('lev-regime-rationale').textContent = stripEmoji(r.rationale || hk.label || '');
    // re-entry trigger: % the close must rise to reclaim its 200DMA (unlocks re-leveraging)
    const reclaim = (close, ma) => (close && ma) ? (ma / close - 1) * 100 : null;
    const trigEl = document.getElementById('lev-regime-trigger');
    const hkRe = reclaim(hk.close, hk.ma);
    if (hkRe == null) { trigEl.innerHTML = ''; }
    else if (hk.trend_on) {
      trigEl.innerHTML = `<span class="neutral">HK 触发线 200线 ${Math.round(hk.ma)} · 已在线上 +${fixed(-hkRe)}% 缓冲</span>`;
    } else {
      const baseCap = safe(DATA, "risk_guardrail", "caps", "lev_etf_leg_pct");
      const reclaimMult = hk.trend_reclaim_cap_mult;
      const capText = Number.isFinite(baseCap) && Number.isFinite(reclaimMult)
        ? ` · 按当前波动，杠杆上限 ${fixed(baseCap * reclaimMult)}%` : "";
      trigEl.innerHTML = `<span class="neutral">HK 触发线：恒科站回 200线 <strong>${Math.round(hk.ma)}</strong>（需 +${fixed(hkRe)}%）${capText}</span>`;
    }
    // US per-name rows
    const STATE = { cut: ['red', '降低杠杆'], watch: ['warn-text', '观察'], ok: ['neutral', '趋势成立'] };
    const us = r.us || {};
    const usEl = document.getElementById('lev-regime-us');
    const rows = (us.names || []).map(n => {
      if (!Object.hasOwn(STATE, n.state)) {
        return `<div class="risk-alert medium"><span class="icon"></span>
          <strong>${escapeHtml(n.etf)}=2x ${escapeHtml(n.underlying)}
          <button type="button" class="warn-text btn btn--ghost btn--sm" data-pop-title="数据说明" data-pop-body="${escapeHtml(n.note || '数据不足，趋势未判')}">数据不足，趋势未判</button></strong></div>`;
      }
      const [cls, tag] = STATE[n.state];
      const sev = n.state === 'cut' ? 'high' : (n.state === 'watch' ? 'medium' : 'low');
      const vol = n.vol_annualized != null ? fixed(n.vol_annualized*100)+'%' : '—';
      const re = reclaim(n.close, n.ma);
      // 短历史名(新上市)用短均线做右侧确认，标签随 ma_window 走，别误写"200线"
      const maWin = finiteNumber(n.ma_window);
      const maLbl = (maWin != null && maWin < 200) ? `${maWin}日均(右侧)` : '200线';
      const trig = (n.trend_on || re == null) ? '' : ` · <span class="warn-text">站回 ${Math.round(n.ma)}（+${fixed(re)}%）${maWin != null && maWin < 200 ? '右侧再上2x' : '解锁2x'}</span>`;
      const basisNote = n.regime_basis && n.regime_basis.startsWith('short_ma')
        ? ` · <span class="muted">新上市不足200日线,短均线替代</span>` : '';
      return `<div class="risk-alert ${sev}"><span class="icon"></span>
        <div><strong>${escapeHtml(String(n.etf ?? ''))}=2x ${escapeHtml(String(n.underlying ?? ''))} <span class="${cls}">${tag}</span></strong>
        <div class="muted u-type-xs u-margin-top-s1">距${maLbl} ${numText(n.dist_ma_pct)}% · 20日波动 ${vol}${trig}${basisNote} · 数据 ${escapeHtml(n.as_of || '日期未核实')}</div></div></div>`;
    }).join('');
    usEl.innerHTML = rows || '<div class="muted u-type-sm">无持仓 2x 单股 ETF</div>';
    document.getElementById('lev-regime-asof').textContent =
      `HSTECH ${r.as_of || ''} · 200日线 ${hk.ma ?? '?'} · HK波动 ${hk.vol_annualized != null ? fixed(hk.vol_annualized*100)+'%' : '?'} · US砍线 ${us.vol_hot_cap != null ? fixed(us.vol_hot_cap*100)+'%' : '?'}`;
  }

  function renderReentryRadar() {
    const r = safe(DATA, "reentry_radar");
    const card = document.getElementById('reentry-card');
    if (!card) return;
    if (!r || !(r.watches || []).length) { card.style.display = 'none'; return; }
    card.style.display = '';
    const num = (value, digits = 0) => value == null ? DASH
      : value.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits }).replace('-', MINUS);
    // 弹药(live 现金,不硬编码)
    const p = r.powder || {};
    const bits = [];
    const usCash = finiteNumber(p.us_cash_usd);
    const hkCash = finiteNumber(p.hk_cash_hkd);
    if (usCash != null) bits.push(`US $${num(usCash)}`);
    if (hkCash != null) bits.push(`HK $${num(hkCash)}`);
    document.getElementById('reentry-powder').innerHTML =
      `<div class="inset-block u-padding-s2-s3">
         <span class="muted u-type-xs u-text-transform-none u-letter-spacing-0">待布局弹药</span>
         <div class="u-type-lg u-weight-700 u-margin-top-s1">${bits.join('  ·  ') || DASH}</div>
         <div class="muted u-type-xs u-text-transform-none u-letter-spacing-0 u-margin-top-s1">${numText(r.triggered_count)}/${numText(r.total)} 已触发</div>
       </div>`;
    const asofEl = document.getElementById('reentry-asof');
    if (asofEl) {
      const dates = [...new Set(r.watches.map(w => w.as_of).filter(Boolean))];
      asofEl.textContent = dates.length ? `数据 ${dates.join(' / ')}` : "";
    }
    // 每个受监控标的一行
    const rows = r.watches.map(w => {
      const on = w.trend_on;
      const close = finiteNumber(w.close);
      const ma = finiteNumber(w.ma);
      const dist = finiteNumber(w.dist_ma_pct);
      const need = close > 0 && ma > 0 && !on ? (ma / close - 1) * 100 : null;
      const color = on ? 'var(--positive)' : (dist != null && dist > -3 ? 'var(--warning)' : 'var(--negative)');
      const maWin = finiteNumber(w.ma_window);
      const mw = (maWin != null && maWin >= 200) ? '200DMA' : (escapeHtml(String(w.ma_window || '?')) + '日线');
      const badge = on
        ? `<span class="u-ink-positive u-weight-700">已站回·可布局</span>`
        : `<span class="u-ink-data" style="--data-color:${color}">还需 ${fmtPct(need, 1)} 站回${mw}</span>`;
      const mkt = `<span class="reentry-mkt">${w.market === 'HK' ? 'HK' : 'US'}</span>`;
      const safeName = escapeHtml(String(w.name ?? DASH));
      const safeEtf = escapeHtml(String(w.etf ?? ''));
      const nameLine = w.etf ? `${safeName} <span class="muted u-type-xs">(${safeEtf} 2x)</span>` : safeName;
      const dotCls = on ? 'is-on' : (dist != null && dist > -3 ? 'is-near' : (dist == null ? 'is-missing' : 'is-off'));
      const barW = on ? 100 : (dist == null ? 0 : Math.max(8, Math.min(96, Math.round(100 + dist * 4))));
      return `
        <div class="reentry-row">
          <div class="u-display-flex u-justify-content-space-between u-align-items-baseline u-gap-s2">
            <span class="u-weight-700 u-type-md u-display-inline-flex u-align-items-center u-gap-s2"><i class="reentry-dot ${dotCls}" aria-hidden="true"></i>${mkt} ${nameLine}</span>
            <span class="u-type-sm">${badge}</span>
          </div>
          <div class="u-display-flex u-align-items-center u-gap-s2 u-margin-top-s1">
            <span class="muted u-type-xs">距均线</span>
            <span class="reentry-bar" aria-hidden="true"><i class="${dotCls}" style="width:${barW}%"></i></span>
            <span class="u-type-xs u-font-family-mono u-font-variant-numeric-tabular-nums u-ink-data u-min-width-52 u-align-right" style="--data-color:${color}">${dist == null ? DASH : dist === 0 ? '0.0%' : fmtPct(dist, 1)}</span>
          </div>
          <div class="muted u-type-xs u-text-transform-none u-letter-spacing-0 u-margin-top-s1">
            现价 ${num(close, 2)} · ${mw} ${num(ma, 2)}${w.state ? ' · ' + escapeHtml(String(w.state)) : ''}
          </div>
        </div>`;
    }).join('');
    document.getElementById('reentry-list').innerHTML = rows;
  }

  // Episode-level historical win-rate badge for a decision action.
  // Lets you discount each LLM action at a glance: <45% (worse than coin flip),
  // 45–60% (weak), ≥60% (holds up). n = sample size; faint when small.
  function bucketWinBadge(bucket) {
    const pb = safe(DATA, "decision_metrics", "by_action", bucket);
    if (!pb || pb.win_rate == null || !pb.n_episodes) return "";
    const wr = pb.win_rate * 100;
    let cls = "wr-ok", band = "高";
    if (wr < 45)      { cls = "wr-bad"; band = "低"; }
    else if (wr < 60) { cls = "wr-mid"; band = "中"; }
    const lowN = pb.n_episodes < 8 ? " wr-lown" : "";
    const tip = pb.n_episodes < 8 ? "episode 样本少，参考性弱" : `该动作 episode 胜率 ${fixed(wr)}%`;
    return `<span class="bucket-wr ${cls}${lowN}" data-pop-title="动作历史胜率" data-pop-body="${escapeHtml(tip)}">${band} ${fixed(wr)}%<span class="wr-n">n${pb.n_episodes}</span></span>`;
  }

  // driven_by → which data source drove the call. This is a category label,
  // not a colour code: the design system collapsed the per-driver hues in
  // #2888, so every chip is the same neutral badge and the edge difference is
  // read from the Calibration·By Driver card, not from here.
  const DRIVER_META = {
    technical:  { label: "技术"   },
    catalyst:   { label: "催化"   },
    sentiment:  { label: "情绪"   },
    influencer: { label: "影响力" },
    macro:      { label: "宏观"   },
    peer:       { label: "同行"   },
    risk_rule:  { label: "风控"   },
  };
  function driverChip(driven_by) {
    const d = (driven_by || "").trim().toLowerCase();
    const m = DRIVER_META[d];
    if (!m) return "";
    return `<span class="drv-chip" data-pop-title="信号来源 · ${escapeHtml(m.label)}" data-pop-body="该信号源的近 30 日表现见复盘">${m.label}</span>`;
  }

  function unresolvedReasonLabel(reason) {
    const labels = { not_triggered: "未触发", market_closed: "休市", session_not_final: "未收盘",
      confirmation_window_open: "待确认", needs_human_evidence: "需人工核实", invalid_authored_timestamp: "时间戳不可信",
      bar_missing: "行情缺失", mark_pending: "待结算", mark_bar_missing: "结算行情缺失", degenerate_bar: "行情无有效区间", implausible_move: "行情异常",
      instrument_inactive: "标的未启用", campaign_invalidated: "计划已失效" };
    return labels[String(reason || "").replace(/^pending:/, "")] || "原因未记录";
  }

  const PLAN_OUTCOMES = Object.freeze({
    pending: "待确认", win: "获益", loss: "损失", flat: "持平",
    not_triggered: "未触发", unknown: "不可判定",
  });
  function planOutcome(value) {
    const key = value == null ? "pending" : Object.hasOwn(PLAN_OUTCOMES, value) ? value : "unknown";
    return { key, label: PLAN_OUTCOMES[key] };
  }

  // =========================================================
  // LLM narrative cards (text-only; keys never reach the client)
  // =========================================================
  // LLM 写的正文同样不渲染 emoji：行为复盘的提示符、空头论点里的装饰符号，
  // 语义已经由标签和颜色承担。(#869 的口径，这里补上 LLM 文本这一路)
  const escLLM = s => stripEmoji(String(s == null ? "" : s)).replace(/[<>&"]/g,
    c => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", "\"": "&quot;" }[c]));

  function renderBehavioralReview() {
    const br = safe(DATA, "behavioral_review");
    const card = document.getElementById("behavioral-review-card");
    if (!card) return;
    if (!br || !br.verdict) { card.style.display = "none"; return; }
    card.style.display = "";
    document.getElementById("br-verdict").textContent = br.verdict;
    const tagClass = { edge: "br-edge", bias: "br-bias", warning: "br-warn" };
    const pts = br.points || [];
    const pointsHtml = pts.map(p => {
      const cls = tagClass[(p.tag || "").toLowerCase()] || "br-bias";
      return `<div class="br-point ${cls}"><span class="br-icon" aria-hidden="true"></span>`
           + `<span>${escLLM(p.text)}</span></div>`;
    }).join("");
    document.getElementById("br-points").innerHTML = pointsHtml;
    const meta = safe(DATA, "insights_meta") || {};
    document.getElementById("br-src").textContent = insightsSource(meta);
  }

  function renderDecisionAudit() {
    const audit = safe(DATA, "decision_audit");
    const card = document.getElementById("decision-audit-card");
    if (!card) return;
    // as_of is a machine stamp (HKT ISO, seconds and offset); the card prints its day.
    document.getElementById("audit-asof").textContent = ` · 数据 ${String(audit?.as_of || "").slice(0, 10) || "日期未知"}`;
    const timing = (audit && audit.timing_diagnostic) || {};
    const byCcy = timing.by_currency || {};
    const reading = value => numText(finiteNumber(value));
    const bps = value => {
      const number = finiteNumber(value);
      return number == null ? DASH : `${number >= 0 ? "+" : ""}${numText(number)} bps`;
    };
    if (!audit || !["HKD", "USD"].some(c => byCcy[c])) { card.style.display = "none"; return; }
    card.style.display = "";
    document.getElementById("timing-zones").innerHTML = ["HKD", "USD"].map(ccy => {
      const z = byCcy[ccy] || {};
      const events = Number.isInteger(z.n_events) && z.n_events >= 0 ? z.n_events : null;
      const blocks = Number.isInteger(z.n_blocks) && z.n_blocks >= 0 ? z.n_blocks : null;
      const ci = z.paired_ci95_bps;
      let ciText = DASH;
      if (blocks != null && blocks < 3) ciText += "（blocks<3）";
      else if (blocks != null && Array.isArray(ci) && ci.length === 2
          && ci.every(value => finiteNumber(value) != null)) ciText = `[${reading(ci[0])}, ${reading(ci[1])}] bps`;
      const dist = z.distribution_bps;
      return `<div class="timing-zone">
        <div class="muted">${ccy} · 严格配对 ${events ?? DASH} 次 / ${blocks ?? DASH} blocks</div>
        <div class="median">${bps(z.median_bps)}</div>
        <div class="muted">paired CI ${ciText}</div>
        <div class="muted">${dist ? `分布 p10 ${reading(dist.p10)} · p25 ${reading(dist.p25)} · p50 ${reading(dist.median)} · p75 ${reading(dist.p75)} · p90 ${reading(dist.p90)}` : "暂无可唯一匹配的真实成交"}</div>
      </div>`;
    }).join("");

    const timingEvents = ["HKD", "USD"].flatMap(ccy => {
      const events = byCcy[ccy]?.events;
      return Array.isArray(events) ? events.filter(row => row && typeof row === "object") : [];
    });
    document.getElementById("timing-events").innerHTML = timingEvents.length
      ? `<details class="fold-inline"><summary>逐笔配对明细（${timingEvents.length} 笔）</summary><table class="delta-table"><thead><tr><th>标的/日</th><th>方向·股数</th><th>AI 成交</th><th>同日收盘</th><th>好多少</th></tr></thead><tbody>`
        + timingEvents.map(e => `<tr>
          <td data-label="标的/日">${escapeHtml(e.ticker)}<div class="muted">${escapeHtml(e.session)} · ${["HKD", "USD"].includes(e.currency) ? e.currency : DASH}</div></td>
          <td data-label="方向·股数" class="num">${e.direction === "sell" ? "卖" : e.direction === "buy" ? "买" : DASH} ${reading(e.shares)}</td>
          <td data-label="AI 成交" class="num">${reading(e.ai_execution_price)}</td>
          <td data-label="同日收盘" class="num">${reading(e.same_day_close)}</td>
          <td data-label="好多少" class="num ${pnlClass(finiteNumber(e.improvement_bps))}">${bps(e.improvement_bps)}<div class="muted">${fmtMoney(e.improvement_amount, e.currency)}</div></td>
        </tr>`).join("")
        + `</tbody></table></details>`
      : '<div class="empty-state">暂无能按同票/同日/同方向/同股数唯一匹配的真实成交；不会拿 OHLC 假设成交冒充。</div>';
  }

  // The debate behind each call, published rather than asserted (#1117). The
  // README claims Bull/Bear/Judge with a named devil's advocate; before this
  // the only public trace was a coverage count, so a reader could verify that
  // a debate was *recorded*, not what was argued. Rows ride the Reflect
  // sidecar (`decision_audit.debates`) and carry the decision id, so each one
  // can be joined back to the call it produced.
  function renderDebates() {
    const block = safe(DATA, "decision_audit", "debates") || {};
    const rows = block.rows || [];
    const card = document.getElementById("debate-card");
    if (!card) return;
    if (!rows.length) { card.style.display = "none"; return; }
    card.style.display = "";
    const ACTION_ZH = {
      cut: "砍", trim_on_rebound: "反弹减", hold_and_watch: "持有观察",
      add_only_on_trigger: "触发才加", watch: "观察",
    };
    const cases = rows.map((r, index) => {
      const side = (label, cls, text) => text
        ? `<div class="dbt-side ${cls}"><span class="dbt-lbl">${label}</span>`
          + `<span class="dbt-text">${escLLM(text)}</span></div>`
        : "";
      const line = (label, text) => text
        ? `<div class="dbt-line"><span class="dbt-key">${label}</span>${escLLM(text)}</div>`
        : "";
      const chips = [
        ...(r.evidence_ids || []).map(
          ref => `<span class="dbt-frame dbt-cite">${escLLM(ref)}</span>`),
        ...(r.frames || []).map(f => `<span class="dbt-frame">${escLLM(f)}</span>`),
      ];
      // Citations first, then the Judge's frames: what the argument stood on
      // reads ahead of how it was decided, and a case citing nothing is then
      // visibly citing nothing (#1141).
      const frames = chips.length
        ? `<div class="dbt-frames">${chips.join("")}</div>` : "";
      const conf = r.confidence == null ? "" : ` · 置信 ${Math.round(r.confidence * 100)}%`;
      // Put the complete action in the summary. The full reasoning appears
      // once, alongside the opposing cases, even on narrow screens.
      const action = ACTION_ZH[r.action] || r.action || DASH;
      const gist = r.judge ? `Judge · ${action}` : `行动 · ${action}`;
      return `<div class="dbt-case">
        <button type="button" class="dbt-toggle btn btn--ghost btn--block" aria-expanded="false"
          aria-controls="dbt-case-${index}">
          <i></i>
          <span class="dbt-head">
            <span class="dbt-tk">${escLLM(r.ticker)}</span>
            <span class="muted">${escLLM(r.date)}${conf}</span>
          </span>
          <span class="dbt-gist">${escLLM(gist)}</span>
        </button>
        <div class="dbt-body" id="dbt-case-${index}" hidden>
        ${side("多", "dbt-bull", r.bull)}
        ${side("空", "dbt-bear", r.bear)}
        ${line("被攻击的共识", r.attacked_consensus)}
        ${line("Judge", r.judge)}
        ${frames}
        </div>
      </div>`;
    });
    // 30 场辩论全文摊开是 8908px（390px 实测），一张卡里十个屏幕的墙。一场
    // 辩论是读者心里的一个单位 ⇒ 一场一行，点开看全文；最近 6 场排在外面，
    // 更早的收进一个展开器（收起用 hidden，元素直接退出 Tab 与读屏）。
    const HEAD = 6;
    const tail = cases.length - HEAD;
    document.getElementById("debate-body").innerHTML = cases.slice(0, HEAD).join("")
      + (tail > 0
        ? `<button type="button" class="dbt-more btn btn--ghost btn--block" aria-expanded="false"`
          + ` aria-controls="dbt-more-body"><i></i>更早的 ${tail} 场辩论</button>`
          + `<div class="dbt-morebody" id="dbt-more-body" hidden>`
          + cases.slice(HEAD).join("") + `</div>`
        : "");
    const total = rows.length;
    document.getElementById("debate-src").textContent =
      `最近 ${total} 条带辩论记录的决策（窗口上限 ${block.limit || total}）`;
    // 监听挂在容器上一次：每次刷新都会把这些按钮重新写进 innerHTML。
    const body = document.getElementById("debate-body");
    if (body.dataset.wired !== "1") {
      body.dataset.wired = "1";
      body.addEventListener("click", event => {
        const button = event.target.closest(".dbt-toggle, .dbt-more");
        if (!button) return;
        const panel = document.getElementById(button.getAttribute("aria-controls"));
        if (!panel) return;
        const open = button.getAttribute("aria-expanded") !== "true";
        if (open && button.classList.contains("dbt-toggle")) {
          body.querySelectorAll('.dbt-toggle[aria-expanded="true"]').forEach(other => {
            if (other === button) return;
            other.setAttribute("aria-expanded", "false");
            const otherPanel = document.getElementById(other.getAttribute("aria-controls"));
            if (otherPanel) otherPanel.hidden = true;
          });
        }
        button.setAttribute("aria-expanded", open ? "true" : "false");
        panel.hidden = !open;
      });
    }
  }

  function renderBearCases() {
    const cases = safe(DATA, "bear_cases") || [];
    const card = document.getElementById("bear-cases-card");
    const body = document.getElementById("bear-cases-body");
    if (!card || !body) return;
    if (!cases.length) { card.style.display = "none"; return; }
    card.style.display = "";
    const seg = document.getElementById("bear-view-seg");
    body.innerHTML = cases.map(c => {
      const tk = String(c.ticker || "").trim();
      const inCtx = tk && planContextTickers.has(tk.toUpperCase());
      const tkHtml = inCtx
        ? `${escLLM(c.ticker)} <span class="plan-ctx-ref">见计划上下文</span>`
        : escLLM(c.ticker);
      return `
      <div class="bear-case">
        <div class="bear-tk">${tkHtml}</div>
        <div class="bear-thesis">${escLLM(c.thesis)}</div>
        <div class="bear-meta bear-meta-fal"><span class="bear-lbl bl-fal">证伪</span>${escLLM(c.falsifier)}</div>
        <div class="bear-meta bear-meta-watch"><span class="bear-lbl bl-watch">关注</span>${escLLM(c.watch)}</div>
      </div>
    `;
    }).join("");
    const applyMode = mode => {
      body.dataset.bearMode = mode;
      body.querySelectorAll(".bear-thesis").forEach(el => {
        el.hidden = mode === "falsifier" || mode === "watch";
      });
      body.querySelectorAll(".bear-meta-fal").forEach(el => {
        el.hidden = mode === "thesis" || mode === "watch";
      });
      body.querySelectorAll(".bear-meta-watch").forEach(el => {
        el.hidden = mode === "thesis" || mode === "falsifier";
      });
    };
    if (seg && seg.dataset.wired !== "1") {
      seg.dataset.wired = "1";
      seg.addEventListener("click", e => {
        const b = e.target.closest("[data-bear-mode]");
        if (!b) return;
        seg.querySelectorAll("[data-bear-mode]").forEach(x => {
          x.setAttribute("aria-pressed", String(x === b));
        });
        applyMode(b.dataset.bearMode);
      });
    }
    applyMode(body.dataset.bearMode || "thesis");
    const meta = safe(DATA, "insights_meta") || {};
    document.getElementById("bear-src").textContent = insightsSource(meta);
  }

  // The insights prose is written once, pre-open; its percentages are that
  // moment's while every other card is recomputed each build. Say so (#2296).
  function insightsSource(meta) {
    if (!meta.source) return "";
    const at = meta.written_at ? `${meta.written_at} HKT 写入的快照，文中数字为当时值 · ` : "";
    // A card the sidecar wrote but the publisher's number check refused is named,
    // so "no card" is not read as "nothing to say" (#2560).
    const dropped = (meta.dropped || []).includes("hidden_concentration")
      ? " · 隐藏集中度卡的数字未通过核对，本次不展示" : "";
    return `${at}源 ${meta.source}${dropped}`;
  }

  // The card states which exposure it counts: the 板块暴露 card beside it is
  // market value, and the two differ by the leverage multiple (#2560).
  const HC_BASIS_LABEL = {
    market_value: "市值口径",
    lookthrough: "穿透口径（杠杆产品按名义倍数计）",
  };

  function renderHiddenConcentration() {
    const hc = safe(DATA, "hidden_concentration");
    const card = document.getElementById("hidden-conc-card");
    if (!card) return;
    if (!hc || !hc.headline) { card.style.display = "none"; return; }
    card.style.display = "";
    const pct = hc.exposure_pct != null ? hc.exposure_pct : null;
    const barW = pct != null ? Math.max(0, Math.min(100, pct)) : 0;
    const detailHtml = hc.detail
      ? `<div class="hc-detail">${escLLM(hc.detail)}</div>`
      : "";
    document.getElementById("hidden-conc-body").innerHTML = `
      <div class="hc-headline">${escLLM(hc.headline)}</div>
      <div class="hc-bar-row">
        <div class="hc-factor">${escLLM(hc.factor)}${HC_BASIS_LABEL[hc.basis] ? ` · ${HC_BASIS_LABEL[hc.basis]}` : ""}</div>
        <div class="hc-bar"><div class="hc-bar-fill" style="width:${barW}%"></div></div>
        <div class="hc-pct">${pct != null ? pct + "%" : DASH}</div>
      </div>
      ${detailHtml}
    `;
    const meta = safe(DATA, "insights_meta") || {};
    document.getElementById("hidden-conc-src").textContent = insightsSource(meta);
  }

  function renderReflectKpi() {
    const rawFx = safe(DATA, "fx", "usdhkd");
    const fx = rawFx != null && Number.isFinite(Number(rawFx)) && Number(rawFx) > 0
      ? Number(rawFx) : null;
    const rv = safe(DATA, "realized_vs_unrealized") || {};
    const cap = safe(DATA, "capital_deployed") || {};

    const realizedUsd   = safe(rv, "combined_usd", "realized");
    const unrealizedUsd = safe(rv, "combined_usd", "unrealized");

    const snaps = (safe(DATA, "snapshots") || [])
      .filter(s => s.us_total_value != null || s.hk_total_value != null);
    const dailyPnl = sessionDailyPnl(snaps, "combined", fx);
    // Current holdings cost (USD-eq) for 浮动率 — from totals API (more authoritative
    // than digging through snapshots which may lag).
    const usCostNow = safe(DATA, "totals", "us", "cost_usd") ?? 0;
    const hkCostNowHkd = safe(DATA, "totals", "hk", "cost_hkd") ?? 0;
    const currentCostUsd = fx == null ? null : usCostNow + (hkCostNowHkd / fx);

    // 当前浮动率：仅看现持仓账面盈亏 / 现持仓成本
    const floatPct = currentCostUsd > 0 && unrealizedUsd != null
      ? (unrealizedUsd / currentCostUsd) * 100 : null;

    // 总回报率 (option C 2026-05-22): (浮+已实现) / (当前持仓成本 + 累计已实现)
    // 不再用 Σbuys（会被 rotation churn 重复计算）
    const totalPnl = Number.isFinite(realizedUsd) && Number.isFinite(unrealizedUsd)
      ? realizedUsd + unrealizedUsd : null;
    const capUsd = safe(cap, "combined_usd");
    const totalRetPct = totalPnl != null && Number.isFinite(capUsd) && capUsd > 0
      ? (totalPnl / capUsd) * 100 : null;

    // Win days
    const realDays = dailyPnl.filter(d => d.pnl != null && d.pnl !== 0);
    const winDays = realDays.filter(d => d.pnl > 0).length;
    const winPct = realDays.length ? Math.round((winDays / realDays.length) * 100) : null;

    // Best / worst day
    let best = null, worst = null;
    dailyPnl.forEach(d => {
      // `null` is "not computable" (no FX, #1684), not a candidate: `null > null`
      // is false, so an unguarded scan pins best/worst to the first row and the
      // tile prints `—` under a real date, which reads as a day we judged.
      if (d.pnl == null || d.pnl === 0) return;
      if (best == null || d.pnl > best.pnl) best = d;
      if (worst == null || d.pnl < worst.pnl) worst = d;
    });

    // The published drawdown uses the full equity history, in HKD.
    const drawdown = fx == null ? null : safe(DATA, "drawdown", "combined");
    const maxDd = safe(drawdown, "max_dd_pct");
    const peak = safe(drawdown, "peak", "value");
    const drop = safe(drawdown, "max_dd_abs");

    const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
    const setClass = (id, c) => {
      const el = document.getElementById(id);
      if (el) { el.classList.remove("pos","neg","neutral"); el.classList.add(c); }
    };

    setVal("kpi-floatpct", floatPct != null ? fmtPct(floatPct, 2) : DASH);
    setVal("kpi-floatpct-abs", unrealizedUsd != null
      ? `${fmtMoney(unrealizedUsd, "USD")} / ${fmtMoney(currentCostUsd, "USD")}`
      : "现持仓账面");
    setClass("kpi-floatpct", pnlClass(floatPct));

    setVal("kpi-totalret", totalRetPct != null ? fmtPct(totalRetPct, 2) : DASH);
    setVal("kpi-totalret-abs", totalRetPct != null
      ? `${fmtMoney(totalPnl, "USD")} ÷ ${fmtMoney(capUsd, "USD")} 基准`
      : "(浮+已实现) ÷ 累计投入");
    setClass("kpi-totalret", pnlClass(totalRetPct));

    // 净本金回报率 (复利口径 2026-05-29): (浮+已实现) / (累计成本 − 已实现)
    const npr = safe(DATA, "net_principal_return") || {};
    const nprUsd    = safe(npr, "combined_usd", "principal_basis")
      ?? safe(npr, "combined_usd", "net_principal");
    const nprPct    = safe(npr, "combined_usd", "return_pct");
    const nprProfit = safe(npr, "combined_usd", "total_profit");
    // 分母口径诚实标注：US 用 true_principal(真实本金)，HK 回退 net_principal(净投入)
    const nprBasis  = safe(npr, "combined_usd", "return_basis");
    const nprBasisLbl = ({true_principal: "真实本金", net_principal: "净投入本金", mixed: "真实本金 + 净投入本金"})[nprBasis] || "净投入本金";
    setVal("kpi-netret", nprPct != null ? fmtPct(nprPct, 2) : DASH);
    setVal("kpi-netret-abs", nprUsd
      ? `${fmtMoney(nprProfit, "USD")} ÷ ${fmtMoney(nprUsd, "USD")} ${nprBasisLbl}`
      : `(浮+已实现) ÷ ${nprBasisLbl}`);
    setClass("kpi-netret", pnlClass(nprPct));

    setVal("kpi-realized", fmtMoney(realizedUsd, "USD"));
    setClass("kpi-realized", pnlClass(realizedUsd));

    setVal("kpi-windays", winPct != null ? winPct + "%" : DASH);
    setVal("kpi-windays-sub", realDays.length ? `${winDays}/${realDays.length} 天` : "no data");
    setClass("kpi-windays", winPct == null ? "neutral" :
                            winPct >= 55 ? "pos" :
                            winPct <= 40 ? "neg" : "neutral");

    setVal("kpi-bestday", best ? fmtMoney(best.pnl, "USD") : DASH);
    setVal("kpi-bestday-date", best ? best.date : "no data");
    // Color by actual sign — "best day" can be negative if no positive day exists yet
    setClass("kpi-bestday", pnlClass(best ? best.pnl : null));

    setVal("kpi-worstday", worst ? fmtMoney(worst.pnl, "USD") : DASH);
    setVal("kpi-worstday-date", worst ? worst.date : "no data");
    setClass("kpi-worstday", pnlClass(worst ? worst.pnl : null));

    setVal("kpi-maxdd", maxDd === 0 ? "0.0%" : fmtPct(maxDd, 1));
    setClass("kpi-maxdd", maxDd < 0 ? "neg" : "neutral");
    let drawdownNote = "自峰值";
    if (Number.isFinite(peak)) {
      drawdownNote = `峰值 ${fmtMoney(peak / fx, "USD")}`;
      if (maxDd < 0 && Number.isFinite(drop)) {
        drawdownNote = `${fmtMoney(-drop / fx, "USD")} · ${drawdownNote}`;
      }
    }
    setVal("kpi-maxdd-sub", drawdownNote);

    // ── 分市场拆解卡：US / HK 各一张（净本金口径 + 已落袋/浮动构成）──
    const mktCards = document.getElementById("mkt-cards");
    if (mktCards) {
      const ccyMoney = (v, ccy, plus) => {
        if (v == null || !isFinite(v)) return DASH;
        const sym = ccy === "USD" ? "$" : "HK$";
        const sign = v < 0 ? MINUS : (plus ? "+" : "");
        return sign + sym + Math.abs(Math.round(v)).toLocaleString("en-US");
      };
      const signNum = v => (v == null || !isFinite(v)) ? DASH
        : (v < 0 ? MINUS : "+") + Math.abs(Math.round(v)).toLocaleString("en-US");
      const pct1 = v => (v != null ? fmtPct(v, 1) : DASH);
      const buildCard = (key, label, ccy) => {
        const r = safe(rv, key, "realized");
        const u = safe(rv, key, "unrealized");
        const cost = safe(DATA, "totals", key, ccy === "USD" ? "cost_usd" : "cost_hkd");
        const hasRealized = Number.isFinite(r);
        const hasUnrealized = Number.isFinite(u);
        const hasCost = Number.isFinite(cost);
        const profit = hasRealized && hasUnrealized ? r + u : null;
        // 本金优先用后端 true_principal（现金流账本峰值净投入＝真实自掏现金），
        // 否则回退 净投入本金=成本−已实现。回报率同源，避免卡片本地重算出 142% 虚高。
        const nprK = safe(DATA, "net_principal_return", key) || {};
        const tp = nprK.true_principal;
        const usingTrue = Number.isFinite(tp) && tp > 0;
        const net = usingTrue ? tp : (hasCost && hasRealized ? cost - r : null);
        const netPct = Number.isFinite(nprK.return_pct) ? nprK.return_pct
          : (net > 0 && profit != null ? profit / net * 100 : null);
        const netLabel = usingTrue ? "真实本金" : "净投入本金";
        const floPct = hasCost && cost > 0 && hasUnrealized ? u / cost * 100 : null;
        const capital = hasCost && hasRealized ? cost + r : null;
        const totPct = capital > 0 && profit != null ? profit / capital * 100 : null;
        const ref = Math.max(hasRealized ? Math.abs(r) : 0, hasUnrealized ? Math.abs(u) : 0, 1);
        const rW = hasRealized ? Math.abs(r) / ref * 100 : 0;
        const uW = hasUnrealized ? Math.abs(u) / ref * 100 : 0;
        return `<div class="mkt-card" data-mkt="${key}">`
          + `<div class="mkt-head"><span class="mkt-dot"></span>${label} <span class="muted">· ${ccy}</span></div>`
          + `<div class="mkt-ret-label" title="净本金回报率（复利口径）">复利口径</div>`
          + `<div class="mkt-ret ${pnlClass(netPct)}">${netPct != null ? pct1(netPct) : DASH}</div>`
          + `<div class="mkt-stats">`
            + `<div class="mkt-stat"><span class="lbl">${netLabel}</span><span class="v">${ccyMoney(net, ccy, false)}</span></div>`
            + `<div class="mkt-stat"><span class="lbl">总盈亏</span><span class="v ${pnlClass(profit)}">${ccyMoney(profit, ccy, true)}</span></div>`
          + `</div>`
          + `<div class="mkt-comp">`
            + `<div class="mkt-comp-row"><span class="lbl">已落袋</span><div class="mkt-bar"><div class="mkt-bar-fill ${r < 0 ? "neg" : "pos"}" style="--fill:${(rW / 100).toFixed(3)}"></div></div><span class="v ${pnlClass(r)}">${signNum(r)}</span></div>`
            + `<div class="mkt-comp-row"><span class="lbl">浮动</span><div class="mkt-bar"><div class="mkt-bar-fill ${u < 0 ? "neg" : "pos"}" style="--fill:${(uW / 100).toFixed(3)}"></div></div><span class="v ${pnlClass(u)}">${signNum(u)}</span></div>`
          + `</div>`
          + `<div class="mkt-chips">`
            + `<span class="mkt-chip">浮动率 <b class="${pnlClass(floPct)}">${pct1(floPct)}</b></span>`
            + `<span class="mkt-chip">总回报率 <b class="${pnlClass(totPct)}">${pct1(totPct)}</b></span>`
          + `</div>`
        + `</div>`;
      };
      mktCards.innerHTML = buildCard("us", "US", "USD") + buildCard("hk", "HK", "HKD");
    }
  }

  function renderPlanReview() {
    const calib = safe(DATA, "decision_metrics") || {};
    const settled = calib.settled_episodes;
    const episodes = calib.episodes || 0;
    const raw = calib.raw_decisions || 0;
    // Only the active leg is a real follow-through decision: "following" a hold
    // means sitting still, which scores itself ~97% and dragged the blended
    // number to a meaningless ~50%. See decision_v2.compute_metrics.
    const byKind = calib.execution_by_kind || {};
    const act = byKind.active || {};
    const pas = byKind.passive || {};
    const active = calib.active || {};
    const brier = calib.brier;

    const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
    const setSub = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
    const setClass = (id, c) => {
      const el = document.getElementById(id);
      if (el) { el.classList.remove("pos","neg","neutral"); el.classList.add(c); }
    };

    setVal("plan-total", raw > 0 ? String(raw) : DASH);
    setSub("plan-total-sub", episodes > 0 && Number.isInteger(settled)
      ? `30 天 · 策略线程已结算 ${settled}/${episodes}` : "30 天");

    if (act.rate == null) {
      setVal("plan-followed", DASH);
      setSub("plan-followed-sub", "还没有已知执行");
      setClass("plan-followed", "neutral");
    } else {
      // Deliberately neutral, never red: ignoring these calls is not a failure —
      // the win-rate cell right next door says acting on them averaged -3%.
      setVal("plan-followed", fixed(act.rate * 100, 1) + "%");
      const passiveNote = pas.rate != null
        ? ` · 不用动的 hold ${Math.round(pas.rate * 100)}% 是坐着没动自动算听了`
        : "";
      // Rows whose verification window closed without an answer never resolve —
      // the ticker is in no holdings list, which is what a plan on a spot ticker
      // held through a 2x ETF looks like. They are out of the denominator above,
      // so the count has to be visible or the rate is quietly censored. Same
      // shape as the win-rate card's 「另有 N 条判不了」 note.
      // Both kinds of row the denominator leaves out are named: the ones that
      // will never resolve and the ones whose window is still open (#2594).
      const stranded = act.stranded || 0;
      const pending = act.pending || 0;
      const outside = [stranded ? `${stranded} 条永远验不了` : "",
                       pending ? `${pending} 条核验窗口还没关` : ""].filter(Boolean);
      const strandedNote = outside.length ? ` · 另有 ${outside.join("、")}（不在分母）` : "";
      setSub("plan-followed-sub", `${act.followed}/${act.known} 条要动手的${passiveNote}${strandedNote}`);
      setClass("plan-followed", "neutral");
    }

    if (active.win_rate == null) {
      setVal("plan-winrate", DASH);
      setSub("plan-winrate-sub", "active episodes · 数据不足");
      setClass("plan-winrate", "neutral");
    } else {
      const wr = active.win_rate * 100;
      const avg = active.avg_benefit_pct;
      // 两条区间量的是两件事：wrCi 是胜率自己的 95% Wilson 带，ci 是「平均方向
      // 分」的 cluster bootstrap 带。以前只印后者，就贴在胜率旁边 —— 读者会把
      // 一个不描述这个数的区间当成这个数的区间。所以两条都带标签。
      const wc = active.win_rate_ci95;
      const wrCi = wc ? ` · 胜率95%CI ${fixed(wc[0] * 100)}–${fixed(wc[1] * 100)}%` : "";
      const ci = active.cluster_ci95 ? ` · 方向分CI [${fixed(active.cluster_ci95[0], 2)}, ${fixed(active.cluster_ci95[1], 2)}]` : "";
      setVal("plan-winrate", fixed(wr, 1) + "%");
      const cov = calib.coverage_active || {};
      const unscored = (cov.episodes_unresolved || 0) + (cov.episodes_not_triggered || 0);
      const covNote = unscored
        ? ` · 另有 ${unscored} 条没进胜率：${cov.episodes_not_triggered || 0} 条全部未触发 / ${cov.episodes_unresolved || 0} 条待判（原因可重叠：${Object.entries(cov.unresolved_reasons || {}).map(([reason, count]) => `${unresolvedReasonLabel(reason)} ${count}`).join(" / ") || "原因未记录"}）`
        : "";
      setSub("plan-winrate-sub", `n=${active.n_episodes}${wrCi} · avg ${avg == null ? "—" : (avg >= 0 ? "+" : "") + fixed(avg, 2) + "%"}${ci}${covNote}`);
      // 颜色只在区间整条落在 50% 一侧时才表态。区间跨过 50% 的胜率与抛硬币在
      // 统计上分不开，把它染绿就是在这本账最小的样本上宣布一个 edge —— 这正是
      // #1115 说的「容易被读成 edge」。同一判据在 by-driver 里已经用了
      // (`edge_significant` = cluster CI 不跨零)，这里是它在胜率上的版本。
      const decided = wc ? (wc[0] > 0.5 ? "pos" : (wc[1] < 0.5 ? "neg" : "neutral"))
                         : (wr > 50 ? "pos" : (wr < 50 ? "neg" : "neutral"));
      setClass("plan-winrate", decided);
      const cell = document.getElementById("plan-winrate");
      if (cell) {
        cell.title = wc && decided === "neutral"
          ? `95% 置信区间 ${fixed(wc[0] * 100)}–${fixed(wc[1] * 100)}% 跨过 50%：这个样本量下与抛硬币分不开，故不着色`
          : "";
        let ciEl = cell.parentElement && cell.parentElement.querySelector(".ci-bar");
        if (wc && cell.parentElement) {
          if (!ciEl) {
            ciEl = document.createElement("div");
            ciEl.className = "ci-bar";
            ciEl.setAttribute("aria-hidden", "true");
            cell.insertAdjacentElement("afterend", ciEl);
          }
          const lo = Math.max(0, Math.min(100, wc[0] * 100));
          const hi = Math.max(lo, Math.min(100, wc[1] * 100));
          const mid = Math.max(0, Math.min(100, wr));
          ciEl.innerHTML = `<i class="ci-span ${decided}" style="left:${lo.toFixed(1)}%;width:${Math.max(2, hi - lo).toFixed(1)}%"></i>`
            + `<i class="ci-ref" style="left:50%"></i>`
            + `<i class="ci-pt ${decided}" style="left:${mid.toFixed(1)}%"></i>`;
        } else if (ciEl) {
          ciEl.remove();
        }
      }
    }

    const passiveCoverage = calib.coverage_passive || {};
    const passiveReasons = Object.entries(passiveCoverage.unresolved_reasons || {})
      .map(([reason, count]) => `${unresolvedReasonLabel(reason)} ${count}`).join(" / ");
    const passiveCoverageNote = passiveCoverage.episodes_total == null ? "" :
      ` · 被动胜率 ${calib.passive?.win_rate == null ? "—" : fixed(calib.passive.win_rate * 100, 2) + "%"}（n=${calib.passive?.n_episodes ?? 0}）；可判覆盖 ${passiveCoverage.graded_pct ?? "—"}%：${passiveCoverage.episodes_graded} 可判 / ${passiveCoverage.episodes_partial} 半判 / ${passiveCoverage.episodes_total} 总数；${passiveCoverage.episodes_not_triggered || 0} 全部未触发 / ${passiveCoverage.episodes_unresolved} 待判${passiveReasons ? `（${passiveReasons}）` : ""}`;
    const winSub = document.getElementById("plan-winrate-sub");
    if (winSub) winSub.textContent += passiveCoverageNote;

    if (brier == null) {
      setVal("plan-brier", DASH);
      setSub("plan-brier-sub", "—");
      setClass("plan-brier", "neutral");
    } else {
      // A bare Brier under a "0 = perfect" caption reads as "0.295, not bad".
      // Stated-vs-actual is the version a human can check, and the high-confidence
      // split is where the damage actually is. The score itself lives on the
      // calibration card with its baseline.
      const mc = calib.mean_confidence, br = calib.base_rate;
      const hc = calib.high_confidence;
      setVal("plan-brier", (mc != null && br != null)
        ? `${Math.round(mc * 100)}% → ${Math.round(br * 100)}%`
        : fixed(brier, 3));
      const hcNote = hc && hc.n
        ? ` · 最有把握的 ${hc.n} 次只对了 ${hc.wins} 次`
        : "";
      // The colour is the calibration verdict, so it obeys the calibration sample
      // rule (#2233): under 8 active episodes, or an unknown count, is not graded.
      const calibN = safe(calib, "calibration", "active", "n");
      const thin = calibN == null || calibN < 8;
      const sampleNote = calibN == null ? " · 校准样本量未知" : thin ? ` · 校准样本 n=${calibN} 样本少` : "";
      setSub("plan-brier-sub", ((mc != null && br != null)
        ? `说自己 ${Math.round(mc * 100)}% 把握，实际对 ${Math.round(br * 100)}%${hcNote}`
        : `准度 ${fixed(brier, 3)}`) + sampleNote);
      setClass("plan-brier", thin ? "neutral"
                           : calib.brier_beats_baseline === true ? "pos"
                           : calib.brier_beats_baseline === false ? "neg" : "neutral");
    }

    // Per-action episode metrics
    const container = document.getElementById("plan-bucket-bars");
    if (!container) return;
    const buckets = ["cut", "trim_on_rebound", "add_only_on_trigger", "add_on_breakout", "hold_and_watch", "watch", "t_only"];
    const perBucket = calib.by_action || {};


    const rows = buckets
      .map(b => ({ name: b, cal: perBucket[b] }))
      .filter(r => r.cal && r.cal.n_episodes)
      .map(r => {
        // Bar width + color = 30d win rate (same source/thresholds as the action badges),
        // so a long green bar = a bucket that historically pays off. followed stays as text.
        const wr = r.cal && r.cal.win_rate != null ? Math.round(r.cal.win_rate * 100) : null;
        const wn = r.cal && r.cal.n_episodes ? r.cal.n_episodes : 0;
        const wCls = wr == null ? "" : wr < 45 ? "wr-bad" : wr < 60 ? "wr-mid" : "wr-ok";
        const lowN = wn && wn < 8 ? " lown" : "";
        const winTxt = wr == null
          ? `<span class="muted">无 30d 样本</span>`
          : `<span class="n">win ${wr}%</span> <span class="muted">n${wn}</span>`;
        const followTxt = r.cal.avg_benefit_pct != null ? ` · avg ${r.cal.avg_benefit_pct >= 0 ? "+" : ""}${fixed(r.cal.avg_benefit_pct, 2)}%` : "";
        return `
          <div class="bucket-row">
            <div class="name">${escapeHtml(actionLabel(r.name))}</div>
            <div class="bar-wrap">
              <div class="bar-fill ${wCls}${lowN}" style="--fill:${wr == null ? 0 : (wr / 100).toFixed(3)}"></div>
            </div>
            <div class="stat">${winTxt}${followTxt}</div>
          </div>`;
      })
      .join("");

    container.innerHTML = rows ||
      `<div class="empty-state">暂无已结算决策样本。</div>`;

    // 这张卡上的每个数都是对一群「你看不见的行」的断言。这一行把那群行说
    // 死：哪个文件、哪段日期、多少行、算它的代码是哪个 commit，以及别人怎么
    // 自己复算一遍。指纹只盖记分真正读的字段，所以改文案不动它、重判一条
    // 输赢会动它（#1113）。
    const prov = calib.provenance || {};
    const provEl = document.getElementById("plan-provenance");
    if (provEl) {
      const led = prov.ledger || {}, win = prov.window || {};
      provEl.textContent = led.slice_digest
        ? `这些数出自 ${led.path} 的 ${numText(led.slice_rows)} 行`
          + `（${win.first_plan_date} → ${win.last_plan_date}）`
          + (led.source_ref && led.public_source_verified === true
             ? ` · 账本 ${led.source_ref.slice(0, 12)}（仅已提交记录）`
             : " · 账本：公开出处未核实")
          + ` · 代码 ${prov.code_commit || "—"}`
          + ` · 切片指纹 ${led.slice_digest}`
          + (led.public_source_verified === true
             ? ` · 自己复算：${prov.verify || "clawock scorecard-provenance --check"}` : "")
        : "";
      provEl.hidden = !led.slice_digest;
    }
  }

  // =========================================================
  // Plan Timeline — full decision cards (plan + rationale + outcome)
  // =========================================================
  function renderPlanTimeline() {
    const wrap = document.getElementById("plan-timeline");
    if (!wrap) return;
    const card = wrap.closest('.section-group');
    // The timeline rides the decision-trail sidecar. Until it lands (or if it
    // never does) the ledger's own newest rows on the main payload stand in:
    // the card used to have a twin, 近 5 日动作, that printed the first eight
    // of these same rows again in a shorter form.
    const timeline = trail("plan_timeline");
    const list = (timeline && timeline.length ? timeline : safe(DATA, "recent_decisions")) || [];
    const tlMeta = document.getElementById("plan-timeline-meta");
    if (!list.length) {
      if (tlMeta) tlMeta.textContent = "暂无";
      if (card) card.style.display = 'none';
      return;
    }
    if (card) card.style.display = '';
    const fmtConf = c => (c == null ? DASH : fixed(c * 100) + "%");
    const fmtTriggerPrice = (p) => p == null ? "" : ` @ ${typeof p === "number" ? p.toLocaleString("en-US", { maximumFractionDigits: 4 }) : p}`;
    const fmtSize = (a) => {
      const parts = [];
      const size = a.size || {};
      if (size.pct != null) parts.push(`${size.pct}%`);
      if (size.shares != null) parts.push(`${Number(size.shares).toLocaleString("en-US")} 股`);
      return parts.length ? ` · ${parts.join(" / ")}` : "";
    };
    const fmtPnl = (p) => {
      if (p == null) return "";
      const cls = p >= 0 ? "pos" : "neg";
      const s = p >= 0 ? "+" : "";
      return `<div class="pt-pnl ${cls}" data-pop-title="方向分口径" data-pop-body="对下一个快照报价的方向分：正值表示这条建议的方向对了。报价时点不稳定，不等于 T+1 收益">方向分 ${s}${fixed(p, 2)}%</div>`;
    };
    const cards = list.map((a, index) => {
      const outcome = planOutcome(a.outcome);
      const oc = outcome.key;
      const followed = (a.execution || "unknown").toLowerCase();
      const c = a.condition || {};
      const trig = `${c.type || ""}${fmtTriggerPrice(c.price)}${fmtSize(a)}`;
      // The ledger writes the trigger prose as `condition.description`; `note`
      // is a key no producer emits, so every row showed the bare enum (#2271).
      const condText = c.description || c.note || "";
      const cond = condText ? `<div class="pt-trigger" data-pop-title="触发条件" data-pop-body="${escapeHtml(condText)}">${escapeHtml(condText)}</div>` : "";
      // A long rationale is one disclosure, never a clipped paragraph.
      const long = String(a.rationale || "").length > 120;
      const rationale = a.rationale
        ? `<div class="pt-rationale"${long ? " hidden" : ""} id="pt-why-${index}">`
          + `${escapeHtml(a.rationale)}</div>`
          + (long
            ? `<button type="button" class="pt-expand btn btn--ghost btn--sm" aria-expanded="false"`
              + ` aria-controls="pt-why-${index}">展开理由</button>`
            : "")
        : "";
      const region = /^\d/.test(a.ticker) ? "HK" : "US";
      const followedTag = followed === "true"
        ? `<div class="pt-followed-true">followed</div>`
        : followed === "false"
        ? `<div class="pt-followed-false">未执行</div>`
        : `<div class="pt-followed-false">待跟踪</div>`;
      const inCtx = a.ticker && planContextTickers.has(String(a.ticker).toUpperCase());
      return `
        <div class="pt-row outcome-${oc}">
          <div class="pt-head">
            <div class="pt-date">${escapeHtml(a.date || "")}</div>
            <div class="pt-ticker">${escapeHtml(a.ticker || DASH)}</div>
            <div class="pt-region">${region}${inCtx ? ' <span class="plan-ctx-ref">同上下文</span>' : ""}</div>
          </div>
          <div class="pt-body">
            <div class="pt-action">${escapeHtml(actionLabel(a.action))}${bucketWinBadge(a.action)}${driverChip(a.driven_by)}</div>
            <div class="pt-trigger">${escapeHtml(trig)}</div>
            ${cond}
            ${rationale}
            ${a.trim_projection ? `<div class="bd-note">按当前账本、${a.trim_projection.price_basis === "plan_trigger" ? "计划触发价" : "现价"} ${escapeHtml(a.trim_projection.price)} 测算：卖 ${escapeHtml(a.trim_projection.shares)} 股 → 投资腿占比 ${escapeHtml(a.trim_projection.post_trim_weight_pct ?? DASH)}%；到 ${escapeHtml(a.trim_projection.target_pct)}% 复核线需卖 ${escapeHtml(a.trim_projection.shares_to_review_line)} 股（其余价格不变，未计费用）</div>` : ""}
            ${(a.plan_warnings || []).map(w => `<div class="bd-note">提示 · ${escapeHtml(w)}</div>`).join("")}
          </div>
          <div class="pt-side">
            <div class="pt-conf">conf ${fmtConf(a.confidence)}</div>
            <div class="outcome ${oc}">${outcome.label}</div>
            ${followedTag}
            ${fmtPnl(a.benefit_t1_pct)}
          </div>
        </div>`;
    });
    // 15 条全文摊开在 390px 上是 4515px。最近 6 条排在外面，更早的收进一个
    // 展开器（收起用 hidden，元素直接退出 Tab 与读屏）。
    const HEAD = 6;
    const tail = cards.length - HEAD;
    if (tlMeta) {
      if (!list.length) {
        tlMeta.textContent = "暂无";
      } else {
        const byDay = new Map();
        list.forEach(a => {
          const d = String(a.date || "").slice(0, 10);
          if (/^\d{4}-\d{2}-\d{2}$/.test(d)) byDay.set(d, (byDay.get(d) || 0) + 1);
        });
        const uniqueDates = Array.from(byDay.keys()).sort();
        const latestDate = uniqueDates.length ? uniqueDates[uniqueDates.length - 1] : "";
        const labelText = latestDate ? `${list.length} 条 · 最新 ${latestDate.slice(5)}` : `${list.length} 条`;
        if (uniqueDates.length < 3) {
          tlMeta.textContent = labelText;
        } else {
          const DAY_MS = 86400000;
          const endMs = Date.parse(`${latestDate}T00:00:00Z`);
          const firstMs = Date.parse(`${uniqueDates[0]}T00:00:00Z`);
          const rawSpan = Math.round((endMs - firstMs) / DAY_MS) + 1;
          const spanDays = Math.min(15, Math.max(uniqueDates.length, rawSpan));
          const startMs = endMs - (spanDays - 1) * DAY_MS;
          const inWindow = uniqueDates
            .map(d => ({ d, ms: Date.parse(`${d}T00:00:00Z`), c: byDay.get(d) || 0 }))
            .filter(r => r.ms >= startMs && r.ms <= endMs);
          if (inWindow.length < 3) {
            tlMeta.textContent = labelText;
          } else {
            const maxC = Math.max(...inWindow.map(r => r.c), 1);
            const bars = inWindow.map(r => {
              const dayIdx = Math.round((r.ms - startMs) / DAY_MS);
              const x = (2 + (dayIdx / (spanDays - 1)) * 44).toFixed(1);
              const h = Math.max(2, Math.round((r.c / maxC) * 12));
              return `<line x1="${x}" y1="${14 - h}" x2="${x}" y2="14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>`;
            }).join("");
            tlMeta.innerHTML = `<svg class="fold-spark" width="48" height="16" viewBox="0 0 48 16" aria-hidden="true">`
              + `<line x1="2" y1="14.5" x2="46" y2="14.5" stroke="currentColor" stroke-opacity="0.2" stroke-width="1"/>`
              + `${bars}</svg><span>${escapeHtml(labelText)}</span>`;
          }
        }
      }
    }
    wrap.innerHTML = cards.slice(0, HEAD).join("")
      + (tail > 0
        ? `<button type="button" class="pt-fold btn btn--ghost btn--block" aria-expanded="false"`
          + ` aria-controls="pt-older"><i></i>更早的 ${tail} 条</button>`
          + `<div id="pt-older" hidden>${cards.slice(HEAD).join("")}</div>`
        : "");
    // 监听挂在容器上一次：每次刷新都会把这些按钮重新写进 innerHTML。
    if (wrap.dataset.wired !== "1") {
      wrap.dataset.wired = "1";
      wrap.addEventListener("click", event => {
        const button = event.target.closest(".pt-expand, .pt-fold");
        if (!button) return;
        const target = document.getElementById(button.getAttribute("aria-controls"));
        if (!target) return;
        const open = button.getAttribute("aria-expanded") !== "true";
        button.setAttribute("aria-expanded", open ? "true" : "false");
        target.hidden = !open;
        if (button.classList.contains("pt-expand")) {
          button.textContent = open ? "收起理由" : "展开理由";
        }
      });
    }
  }

  // =========================================================
  // Decision traces: real fills as the spine, soft-paired decisions
  // as the "why", T+1 canonical closes as the result. The DSH plugin renders
  // the same contract from its own implementation; parity is enforced by
  // fixture, not by shared code (#739).
  //
  // Wording rules this card learned the hard way (#737/#738):
  //  - every count carries its denominator, and window sums are labelled as
  //    the window, never as the ledger;
  //  - the ledger's execution.status grades the *plan*, so it is shown as
  //    「账本自评」 and never as this fill's execution;
  //  - 本笔已实现 (per-fill, money) and 该持仓浮动 (position-level, percent) are
  //    different quantities and never share a label.
  // =========================================================
  // 决策地图（原 /decimap/ 独立页）。这里只做三件事：把 sidecar 给的 payload
  // 交给模块、第一次用到时才把模块拉下来、拉不到就把话说出来。板/时间线/抽屉
  // 的实现整份在 assets/js/dashboard.decimap.js —— 它 500 行，和这份 detail
  // bundle 的其它渲染器没有共用状态，塞进来只会让两边都更难读。
  let DECIMAP_SCRIPT = null;
  function renderDecisionMap() {
    const card = document.getElementById("decision-map-card");
    if (card?.hidden) return;
    const host = document.getElementById("decimap");
    if (!host) return;
    const payload = safe(DATA, "decision_map");
    const kpi = document.getElementById("dm-kpi");
    if (!payload) {
      // sidecar 的失败契约是 null。空着的板读成「没有决策」，而不是「这块没
      // 载进来」——那两件事差得远。
      if (kpi) kpi.innerHTML = '<span class="dm-warn">决策图没有载入</span>';
      return;
    }
    if (window.__decimap) { window.__decimap.boot(payload); return; }
    if (DECIMAP_SCRIPT) { DECIMAP_SCRIPT.then(() => renderDecisionMap()).catch(() => {}); return; }
    DECIMAP_SCRIPT = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "assets/js/dashboard.decimap.js";
      script.async = true;
      script.onload = () => window.__decimap ? resolve() : reject(new Error("decimap registration failed"));
      script.onerror = () => reject(new Error("decimap load failed"));
      document.head.appendChild(script);
    });
    DECIMAP_SCRIPT.then(() => window.__decimap.boot(payload)).catch(error => {
      DECIMAP_SCRIPT = null;
      console.error(error);
      if (kpi) kpi.innerHTML = '<span class="dm-warn">决策地图的代码没载进来，'
        + '刷新一次再试。</span>';
    });
  }

  // 验证台账（Reflect）。原来是一个独立页面 `/evidence.html`：它展示的是**方法**
  // ——测了什么、什么没活下来、以及我们拒绝声称什么。独立页 180 天 0 曝光
  // （首页同期 118），所以搬到这里，跟它本来就是证据的那些自评/校准放在一起。
  //
  // 这块牌排版的判据：**一个判定一行一个块，行只放数字**。原来的页面把
  // 「判定 + 样本 + 来源 + 6–9 行两列表格 + 一段读数」压成一个 markdown 表，
  // 于是最该看见的东西（未通过）和最不该抢眼的东西（样本天数）一样重。
  function ledgerText(text) {
    // 读数里用反引号标标识符。只认反引号，不引入 markdown —— 见
    // `build_evidence.plain()`：强调标记已经在那一边去掉了。
    return escapeHtml(String(text == null ? "" : text))
      .replace(/`([^`]+)`/g, '<code>$1</code>');
  }

  // The ledger's producer writes its verdicts and checks with coloured emoji
  // (🔴 未通过, `· ✅`, `⚪ 未达标`). The section's tone already says which
  // verdict it is, so the page draws that as the row dot and keeps the words;
  // a check whose only content was ✅ says 达标.
  const LEDGER_MARK = /[\u{1F000}-\u{1FAFF}\u{2300}-\u{23FF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{FE0F}]/gu;
  function ledgerPlain(text) {
    return String(text == null ? "" : text)
      .replace(/✅\s*$/u, "达标").replace(LEDGER_MARK, "").replace(/[ \t]{2,}/g, " ").trim();
  }

  function renderLedger() {
    const card = document.getElementById("ledger-card");
    if (card?.hidden) return;
    const host = document.getElementById("ledger-body");
    if (!host) return;
    const payload = safe(DATA, "evidence");
    // built_at is written in UTC with microseconds; print it to the minute in
    // HKT, like the other build times on this page. A bare date passes through.
    const built = String(payload?.built_at || "");
    const builtAt = new Date(built);
    const builtText = built.includes("T") && !isNaN(builtAt)
      ? builtAt.toLocaleString("sv-SE", { timeZone: "Asia/Hong_Kong" }).slice(0, 16) + " HKT"
      : built.slice(0, 10);
    document.getElementById("ledger-asof").textContent = builtText
      ? `台账生成 ${builtText}`
      : `参考数据 ${String(payload?.generated_at || "").slice(0, 10) || "日期未知"}（择时诊断日期；台账生成时刻未记录）`;
    const sections = (payload && payload.sections) || [];
    if (!sections.length) {
      host.innerHTML = '<p class="muted">证据暂缺</p>';
      return;
    }
    const anyDefaultClosed = sections.some((s, idx) => !(idx === 0 || s.tone === "bad" || s.tone === "warn"));
    const toolbar = sections.length > 1
      ? `<div class="lg-toolbar"><button type="button" class="btn btn--ghost btn--sm lg-toggle-all" aria-expanded="${anyDefaultClosed ? "false" : "true"}">${anyDefaultClosed ? "展开全部检验项" : "收起全部检验项"}</button></div>`
      : "";
    host.innerHTML = toolbar + sections.map((section, idx) => {
      const tone = section.tone || "idle";
      const openAttr = (idx === 0 || tone === "bad" || tone === "warn") ? " open" : "";
      const sample = section.sample ? `<span class="lg-meta">${ledgerText(section.sample)}</span>` : "";
      const source = section.source ? `<span class="lg-meta">${ledgerText(section.source)}</span>` : "";
      const rows = (section.rows || []).map(row =>
        `<div class="lg-row"><div class="lg-label">${ledgerText(row.label)}</div>`
        + `<div class="lg-value">${ledgerText(ledgerPlain(row.value))}</div></div>`).join("");
      return `<div class="lg-section" data-tone="${tone}">`
        + `<div class="lg-head"><span class="lg-verdict"><span class="grade-dot" data-tone="${escapeHtml(tone)}" aria-hidden="true"></span>${escapeHtml(ledgerPlain(section.verdict))}</span>`
        + `<span class="lg-title">${ledgerText(section.title)}</span></div>`
        + `<div class="lg-metabar">${sample}${source}</div>`
        + `<details class="fold-inline lg-fold"${openAttr}><summary>检验项与读数（${(section.rows || []).length} 项）</summary>`
        + `<div class="lg-rows">${rows}</div>`
        + `<p class="lg-reading">${ledgerText(section.reading)}</p></details>`
        + `</div>`;
    }).join("");
    const syncAllBtn = () => {
      const btn = host.querySelector(".lg-toggle-all");
      if (!btn) return;
      const folds = [...host.querySelectorAll("details.lg-fold")];
      const allOpen = folds.length > 0 && folds.every(f => f.open);
      btn.setAttribute("aria-expanded", allOpen ? "true" : "false");
      btn.textContent = allOpen ? "收起全部检验项" : "展开全部检验项";
    };
    if (host.dataset && host.dataset.lgWired !== "1" && typeof host.addEventListener === "function") {
      host.dataset.lgWired = "1";
      host.addEventListener("click", event => {
        const btn = event.target.closest(".lg-toggle-all");
        if (!btn) return;
        const folds = [...host.querySelectorAll("details.lg-fold")];
        const openNext = !folds.every(f => f.open);
        folds.forEach(f => { f.open = openNext; });
        syncAllBtn();
      });
      host.addEventListener("toggle", syncAllBtn, true);
    }
  }

  function renderDecisionTraces() {
    const wrap = document.getElementById("trace-list");
    if (!wrap) return;
    const card = document.getElementById("decision-traces-card") || wrap.closest(".section-group");
    const list = trail("decision_traces") || [];
    if (!list.length) { if (card) card.style.display = "none"; return; }
    if (card) card.style.display = "";
    const ACT = {buy:"买入",add:"加仓",trim:"减仓",sell:"卖出",cut:"割肉",hold:"持有",hold_and_watch:"持有",trim_on_rebound:"反弹减仓",t_only:"仅T+0",add_only_on_trigger:"触发加仓",reject:"不加",watch:"观望",abstain:"弃权"};
    const DRV = {technical:"技术面",fundamental:"基本面",sentiment:"情绪面",mixed:"混合",risk_rule:"风控规则",
                 catalyst:"催化",influencer:"影响力",macro:"宏观",peer:"同行"};
    const EXE = {followed:["已遵守","ok"],not_followed:["未执行","skip"],unknown:["未知","na"]};
    const EMO = {fomo:"追高冲动",revenge:"报复性",averaging_down:"摊薄冲动",fear:"恐慌",euphoria:"亢奋",calm:"平静",mixed:"混合"};
    const esc = escapeHtml;
    const realizedMoney = (t) => `${t.realizedPnl >= 0 ? "+" : MINUS}${fmtMoney(Math.abs(t.realizedPnl), t.currency)}`;

    // T+1 tone ships with the data so this chip cannot colour a move the words
    // call 持平: the ±1% dead zone lives once, in build_decision_traces. `tone`
    // is absent only on a payload built before #739.
    const TONE = {win: "pos", loss: "neg", flat: "na"};
    const t1Cls = (t) => TONE[t.t1.tone] || "na";

    // Stats. Every number is scoped and carries its denominator: this card
    // renders a window (the newest `limit` fills), and summing that window into
    // an unqualified 已实现 total is how it came to print $926.3 while the
    // ledger held US $2,347.68 + HK$7,259.16 (#737).
    const sc = trail("decision_trace_scope") || {};
    const shown = sc.fillsShown ?? list.filter(t => t.reconstructed !== true).length;
    const total = sc.fillsTotal ?? shown;
    const realShown = sc.realizedShown || {};
    const realAll = sc.realizedAll || {};
    // USD first, then the rest — the desk reports in USD-eq, and the two legs
    // are listed side by side rather than summed (HKD + USD is not a number).
    const money = (by) => {
      const keys = Object.keys(by).sort((a, b) => (a === "USD" ? -1 : b === "USD" ? 1 : a < b ? -1 : 1));
      return keys.length
        ? keys.map(c => `<b class="${by[c] >= 0 ? "pos" : "neg"}">${fmtMoney(by[c], c)}</b>`).join(" + ")
        : `<b>${DASH}</b>`;
    };
    // `judged` is how many of that side's fills carry a T+1 verdict; `total` is
    // how many the window holds. Printing only `judged` would move the
    // denominator without saying so, which is #737 in miniature.
    const verdicts = (label, tally, total) => {
      const keys = Object.keys(tally || {});
      if (!keys.length) return "";
      const judged = keys.reduce((s, k) => s + tally[k], 0);
      const denom = total != null && total !== judged ? `<b>${judged}</b>/${numText(total)}` : `<b>${judged}</b>`;
      return `${label} ${denom}: ` + keys.sort().map(k =>
        `<b class="${k === "卖对" || k === "涨" ? "pos" : k === "持平" ? "na" : "neg"}">${numText(tally[k])}</b>${k}`).join(" / ");
    };
    const statsEl = document.getElementById("trace-stats");
    if (statsEl) {
      const v = sc.t1Verdicts || {};
      const align = sc.alignment || {};
      const sides = sc.t1Sides || {};
      const t1line = [verdicts("卖出", v.reduce, sides.reduce), verdicts("买入", v.add, sides.add)]
        .filter(Boolean).join(" · ");
      statsEl.innerHTML =
        `<div class="trace-summary-bar"><div class="trace-summary-head"><b>最近 ${shown} 笔成交</b> · 共 ${total} 笔</div><div class="trace-summary">` +
        (sc.placeholdersTotal ? `<span class="muted">${numText(sc.placeholdersTotal)} 笔建仓占位，本卡 ${numText(sc.placeholdersShown || 0)} 笔</span>` : "") +
        `<span>其中 <b>${sc.closedShown != null ? sc.closedShown : DASH}</b> 笔已平仓,已实现 ${money(realShown)} ` +
        `<span class="muted">(全期 ${money(realAll)},不只这 ${shown} 笔)</span></span>` +
        (t1line ? `<span>T+1 ${t1line}</span>` : "") +
        `<span>有当日计划 <b>${sc.pairedShown != null ? sc.pairedShown : DASH}</b>/${shown}` +
        (align.opposite ? `,其中 <b class="neg">${align.opposite}</b> 笔与计划反向` : "") +
        ` <span class="muted">· 带心智/情绪 ${sc.emotionShown != null ? sc.emotionShown : DASH}/${shown}</span></span></div></div>`;
    }

    // Group by date, newest first; each fill is an expandable trace row.
    const groups = {};
    list.forEach(t => { const k = (t.date || "").slice(0,10); (groups[k] = groups[k] || []).push(t); });
    const dates = Object.keys(groups).sort().reverse();

    // The fill itself, in words — the one node that is never inferred. shares
    // and price come straight from portfolio.json, which the payload does not
    // coerce, so they are escaped like any other untrusted string.
    function fillNode(t) {
      const sym = t.currency === "HKD" ? "HK$" : "$";
      return `${esc(ACT[t.action] || t.action)} ${numText(t.shares)} 股 @ ${t.price == null ? DASH : sym + esc(String(t.price))}`;
    }

    // What actually happened to the money on this row. Two different
    // quantities, so two different labels: a closed fill has its own realized
    // amount; an open one only has the whole position's floating percent, which
    // is not this fill's result and must not be labelled as if it were.
    function pnlNode(t) {
      if (t.realizedPnl != null) {
        const v = realizedMoney(t);
        return {n: "本笔已实现", v, c: t.realizedPnl >= 0 ? "pos" : "neg"};
      }
      if (t.holdPnl != null) {
        return {n: `该持仓当前浮动 <span class="muted">(${esc(t.ticker)} 全仓,非本笔)</span>`,
                v: fmtPct(t.holdPnl, 1), c: t.holdPnl >= 0 ? "pos" : "neg"};
      }
      return {n: "本笔盈亏", v: DASH + " <span class=\"muted\">未平仓</span>", c: "na"};
    }

    function traceHTML(t) {
      const d = t.decision;
      const pnl = pnlNode(t);
      const pnlHTML = `<div class="tr-node ${pnl.c}"><div class="tr-n">${pnl.n}</div><div class="tr-v">${pnl.v}</div></div>`;
      let t1 = "";
      // A pre-ledger opening lot (`reconstructed`, #3118) has no fill to mark.
      const fillLabel = t.reconstructed ? "建仓占位(账本之前已持有,无成交)" : "真实成交";
      if (t.reconstructed) {
        t1 = `<div class="tr-node na"><div class="tr-n">T+1 收盘</div>` +
          `<div class="tr-v muted">${DASH} 建仓占位不判 T+1</div></div>`;
      } else if (t.t1) {
        t1 = `<div class="tr-node ${t1Cls(t)}"><div class="tr-n">T+1 收盘 · ${esc(t.t1.date)}</div>` +
          `<div class="tr-v">${fmtPct(t.t1.delta, 1)} · ${esc(t.t1.verdict)}</div></div>`;
      } else {
        t1 = `<div class="tr-node na"><div class="tr-n">T+1 收盘</div>` +
          `<div class="tr-v muted">${DASH} 官方行情里还没有 4 天内的下一根收盘</div></div>`;
      }
      if (!d) {
        return `<div class="trace-line">
          <div class="tr-node na"><div class="tr-n">当时的计划</div><div class="tr-v muted">这一天没有该标的的计划记录</div></div>
          <div class="tr-node dec"><div class="tr-n">${fillLabel}</div><div class="tr-v">${fillNode(t)}</div></div>
          ${t1}
          ${pnlHTML}
        </div>${t.note ? `<div class="tr-note">${esc(t.note)}</div>` : ""}
        ${t.reconstructed ? "" : `<div class="tr-miss">这笔成交在决策账本里找不到前后 3 天的同标的计划:成交是真的,当时的判断没有留下记录。</div>`}`;
      }
      // The plan-vs-fill relation, stated instead of left to be inferred: 22 of
      // 40 published rows were outright reversals of their own plan and the card
      // said nothing about it.
      const ALIGN = {
        same: ["与计划同向", "ok"],
        opposite: ["与计划反向", "skip"],
        other: ["计划未指向买卖", "na"],
      };
      const al = ALIGN[d.alignment] || null;
      const decV = `${esc(ACT[d.action] || d.action)}` +
        (d.sizeShares ? ` ${d.sizeShares} 股` : "") +
        (d.plannedPrice ? ` @ ${d.plannedPrice}` : "") +
        (d.confidence != null ? ` <span class="muted">信心 ${Math.round(d.confidence*100)}%</span>` : "") +
        (DRV[d.drivenBy] || d.drivenBy ? ` <span class="muted">· ${esc(DRV[d.drivenBy] || d.drivenBy)}</span>` : "");
      const why = d.rationale || d.bull || "";
      const emo = d.emotion && d.emotion !== "calm" ? (EMO[d.emotion] || d.emotion) : null;
      let chips = "";
      if (d.condition) chips += `<span class="tr-chip">触发条件: ${esc(d.condition)}</span>`;
      // The ledger's execution.status is the plan's own self-report. It answers
      // "was this plan followed", not "did this fill happen" — the row is a
      // completed fill either way, so 「未执行」 as a top-level verdict on it read
      // as a contradiction. It stays, demoted and labelled for what it is.
      if (d.execution) chips += `<span class="tr-chip">账本自评: ${esc((EXE[d.execution] || [d.execution])[0])}</span>`;
      return `<div class="trace-line">
        <div class="tr-node dec"><div class="tr-n">当时的计划 · ${esc(d.planDate || "")}</div><div class="tr-v">${decV}</div></div>
        <div class="tr-node ${al ? al[1] : "dec"}"><div class="tr-n">${fillLabel}</div><div class="tr-v">${fillNode(t)}${al ? ` <span class="tr-align ${al[1]}">${al[0]}</span>` : ""}</div></div>
        ${t1}
        ${pnlHTML}
      </div>
      ${chips ? `<div class="tr-chips">${chips}</div>` : ""}
      ${why ? `<div class="tr-note why">${esc(why)}</div>` : ""}
      ${emo ? `<div class="tr-note emo">当时情绪:${esc(emo)}${d.emotionNote ? " — " + esc(d.emotionNote) : ""}</div>` : ""}
      ${t.note ? `<div class="tr-note">${esc(t.note)}</div>` : ""}`;
    }

    // Per-ticker filter chips + 3-view cross-linking + Drawer details (zero row accordions)
    const tickerCounts = new Map();
    list.forEach(t => {
      if (t.ticker) tickerCounts.set(t.ticker, (tickerCounts.get(t.ticker) || 0) + 1);
    });
    const topTickers = [...tickerCounts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
    let activeTicker = wrap.dataset.activeTicker || "";
    let showAllTraces = false;
    const chipHost = document.getElementById("trace-ticker-filters");

    function renderTraceList() {
      const filtered = activeTicker ? list.filter(t => t.ticker === activeTicker) : list;
      const gMap = {};
      filtered.forEach(t => { const k = (t.date || "").slice(0, 10); (gMap[k] = gMap[k] || []).push(t); });
      const dKeys = Object.keys(gMap).sort().reverse();
      const visibleDays = (showAllTraces || activeTicker) ? dKeys : dKeys.slice(0, 1);
      const hiddenCount = filtered.length - visibleDays.reduce((s, d) => s + (gMap[d] || []).length, 0);
      const renderedItems = [];
      const html = visibleDays.map(date => {
        const rows = gMap[date];
        return `<div class="trace-day"><div class="trace-day-h">${esc(date)} <span class="muted">${rows.length}</span></div>` +
          `<div class="trace-rows">` + rows.map(t => {
            const rIdx = renderedItems.push(t) - 1;
            const tone = t.action === "buy" || t.action === "add" ? "pos" : (t.action === "sell" || t.action === "cut" || t.action === "trim" ? "neg" : "muted");
            const pnl = t.realizedPnl != null
              ? `<span class="tr-pnl ${t.realizedPnl >= 0 ? "pos" : "neg"}">${realizedMoney(t)}</span>`
              : (t.holdPnl != null ? `<span class="tr-pnl ${t.holdPnl >= 0 ? "pos" : "neg"}"><span class="tr-pnl-k">持仓</span>${fmtPct(t.holdPnl, 1)}</span>` : "");
            const t1tag = t.t1 ? `<span class="tr-t1 ${t1Cls(t)}">T+1 ${fmtPct(t.t1.delta, 1)} ${t.t1.verdict}</span>` : "";
            const alignTag = t.decision && t.decision.alignment === "opposite" ? `<span class="tr-align skip">反向</span>` : "";
            return `<div class="tr-row"><button type="button" class="tr-row-btn btn btn--ghost btn--block" data-tr-idx="${rIdx}" aria-haspopup="dialog">` +
              `<span class="tr-dot ${t.decision ? "has" : ""}" aria-hidden="true"></span>` +
              `<span class="tr-tk">${esc(t.ticker)}</span>` +
              `<span class="tr-act ${tone}">${esc(ACT[t.action] || t.action)}</span>` +
              `<span class="tr-qty">${numText(t.shares)} @${numText(t.price)}</span>` +
              `<span class="tr-spacer"></span>` +
              `${alignTag}${t1tag}${pnl}<span class="tr-cue" aria-hidden="true">›</span>` +
              `</button></div>`;
          }).join("") + `</div></div>`;
      }).join("");

      wrap.innerHTML = html +
        (hiddenCount > 0
          ? `<button type="button" class="trace-more btn btn--ghost btn--sm" id="trace-more-btn">显示全部 ${hiddenCount} 笔更早成交</button>`
          : "");
      wrap.querySelectorAll(".tr-row-btn").forEach(btn => {
        const t = renderedItems[Number(btn.dataset.trIdx)];
        if (!t) return;
        btn.addEventListener("click", () => {
          // Cross-link to Decision Map ticker selector
          const dmSel = document.getElementById("dm-ticker");
          if (dmSel && [...dmSel.options].some(o => o.value === t.ticker)) {
            dmSel.value = t.ticker;
            dmSel.dispatchEvent(new Event("change"));
          }
          window.ClawockDrawer?.open({
            kicker: `逐笔成交 · ${esc(t.date || "")}`,
            title: `${t.ticker} · ${ACT[t.action] || t.action}`,
            html: traceHTML(t),
            trigger: btn,
          });
        });
      });
      const more = document.getElementById("trace-more-btn");
      if (more) {
        more.addEventListener("click", () => {
          showAllTraces = true;
          renderTraceList();
        });
      }
    }

    if (chipHost) {
      if (topTickers.length > 1) {
        chipHost.hidden = false;
        chipHost.innerHTML = `<button type="button" class="filter-tab btn btn--ghost" data-tr-tk="" aria-pressed="${!activeTicker}">全部<span class="n">${list.length}</span></button>` +
          topTickers.map(([tk, cnt]) =>
            `<button type="button" class="filter-tab btn btn--ghost" data-tr-tk="${esc(tk)}" aria-pressed="${activeTicker === tk}">${esc(tk)}<span class="n">${cnt}</span></button>`
          ).join("");
        chipHost.querySelectorAll("[data-tr-tk]").forEach(btn => {
          btn.addEventListener("click", () => {
            activeTicker = btn.dataset.trTk || "";
            wrap.dataset.activeTicker = activeTicker;
            chipHost.querySelectorAll("[data-tr-tk]").forEach(b =>
              b.setAttribute("aria-pressed", String((b.dataset.trTk || "") === activeTicker)));
            const dmSel = document.getElementById("dm-ticker");
            if (dmSel && (!activeTicker || [...dmSel.options].some(o => o.value === activeTicker))) {
              dmSel.value = activeTicker;
              dmSel.dispatchEvent(new Event("change"));
            }
            renderTraceList();
          });
        });
      } else {
        chipHost.hidden = true;
      }
    }
    renderTraceList();
  }

  // =========================================================
  // Decision episodes by condition type
  // =========================================================
  function renderCalibByTrigger() {
    const el = document.getElementById("plan-trigger-bars");
    if (!el) return;
    const data = safe(DATA, "decision_metrics", "by_condition") || {};
    const entries = Object.entries(data)
      .map(([k, v]) => ({ name: k, ...v }))
      .filter(e => (e.n_episodes || 0) > 0);
    if (!entries.length) {
      el.innerHTML = '<div class="empty-state u-type-xs">暂无已结算触发样本 · <a href="briefs.html">简报</a></div>';
      return;
    }
    // Sort: lowest win rate first (most actionable: "改/砍这类")
    entries.sort((a, b) => {
      const aw = a.win_rate == null ? 99 : a.win_rate;
      const bw = b.win_rate == null ? 99 : b.win_rate;
      return aw - bw;
    });
    const maxTotal = Math.max(...entries.map(e => e.n_episodes || 0));
    el.innerHTML = entries.map(e => {
      const total = e.n_episodes || 0;
      const scale = maxTotal > 0 ? total / maxTotal : 0;
      const winFrac = e.win_rate || 0;
      const lossFrac = 1 - winFrac;
      const pendFrac = 0;
      const ci = e.cluster_ci95;
      const ciTxt = ci ? ` avgCI[${fixed(ci[0], 1)}–${fixed(ci[1], 1)}]` : "";
      const edge = e.edge_significant ? " 显著" : "";
      const wrTxt = `${e.win_rate == null ? DASH : fixed(e.win_rate * 100) + "%"}${ciTxt} n=${e.n_episodes}${edge}`;
      const alertCls = (e.win_rate < 0.4 && e.n_episodes >= 2) ? " alert" : "";
      const confTxt = e.avg_benefit_pct != null ? ` · avg ${e.avg_benefit_pct >= 0 ? "+" : ""}${fixed(e.avg_benefit_pct, 2)}%` : "";
      return `
        <div class="trig-row">
          <div class="trig-name">${escapeHtml(DRIVER_META[e.name]?.label || e.name.replaceAll("_", " "))}</div>
          <div class="trig-bar u-min-width-24" style="width:${(scale * 100).toFixed(1)}%">
            <div class="seg-win" style="width:${(winFrac * 100).toFixed(1)}%"></div>
            <div class="seg-loss" style="width:${(lossFrac * 100).toFixed(1)}%"></div>
            <div class="seg-pending" style="width:${(pendFrac * 100).toFixed(1)}%"></div>
          </div>
          <div class="trig-stat${alertCls}">${wrTxt}${confTxt}</div>
        </div>`;
    }).join("");
  }

  // =========================================================
  // Decision episodes by driver
  // =========================================================
  function renderCalibByDriver() {
    const el = document.getElementById("plan-driver-bars");
    if (!el) return;
    const data = safe(DATA, "decision_metrics", "by_driver") || {};
    const entries = Object.entries(data)
      .map(([k, v]) => ({ name: k, ...v }))
      .filter(e => (e.n_episodes || 0) > 0);
    if (!entries.length) {
      el.innerHTML = '<div class="empty-state u-type-xs">暂无来源标注 · <a href="briefs.html">简报</a>。</div>';
      return;
    }
    // Sort: lowest win rate first (most actionable: 哪个消息源最该降权)
    entries.sort((a, b) => {
      const aw = a.win_rate == null ? 99 : a.win_rate;
      const bw = b.win_rate == null ? 99 : b.win_rate;
      return aw - bw;
    });
    const maxTotal = Math.max(...entries.map(e => e.n_episodes || 0));
    el.innerHTML = entries.map(e => {
      const total = e.n_episodes || 0;
      const scale = maxTotal > 0 ? total / maxTotal : 0;
      const winFrac = e.win_rate || 0;
      const lossFrac = 1 - winFrac;
      const pendFrac = 0;
      const ci = e.cluster_ci95;
      const ciTxt = ci ? ` avgCI[${fixed(ci[0], 1)}–${fixed(ci[1], 1)}]` : "";
      const edge = e.edge_significant ? " 显著" : "";
      const wrTxt = `${e.win_rate == null ? DASH : fixed(e.win_rate * 100) + "%"}${ciTxt} n=${e.n_episodes}${edge}`;
      const alertCls = (e.win_rate < 0.4 && e.n_episodes >= 2) ? " alert" : "";
      const confTxt = e.avg_benefit_pct != null ? ` · avg ${e.avg_benefit_pct >= 0 ? "+" : ""}${fixed(e.avg_benefit_pct, 2)}%` : "";
      return `
        <div class="trig-row">
          <div class="trig-name">${escapeHtml(DRIVER_META[e.name]?.label || e.name.replaceAll("_", " "))}</div>
          <div class="trig-bar u-min-width-24" style="width:${(scale * 100).toFixed(1)}%">
            <div class="seg-win" style="width:${(winFrac * 100).toFixed(1)}%"></div>
            <div class="seg-loss" style="width:${(lossFrac * 100).toFixed(1)}%"></div>
            <div class="seg-pending" style="width:${(pendFrac * 100).toFixed(1)}%"></div>
          </div>
          <div class="trig-stat${alertCls}">${wrTxt}${confTxt}</div>
        </div>`;
    }).join("");
    // 顶部小结：catalyst 纪律 + 辩论得出结论的比例 [cut #1 / #4]
    const dm = safe(DATA, "debate_metrics"), metrics = safe(DATA, "decision_metrics") || {};
    const bits = [];
    if (metrics.active_overrides != null)
      bits.push(`active overrides ${metrics.active_overrides}`);
    if (dm && dm.decisiveness_pct != null)
      bits.push(`辩论得出结论的比例 ${dm.decisiveness_pct}%`);
    // 决断率说的是辩论得出了什么；这一条说的是辩论有没有留下能核对的反方案文
    // —— 「我们真的辩过」在没有记录之前只是一句自述（#1117）。
    const dc = dm && dm.debate_coverage;
    if (dc && dc.bear_case_pct != null)
      bits.push(`留了反方案文 ${dc.bear_case_pct}%（${dc.with_bear_case}/${dc.decisions}）`);
    if (bits.length) el.insertAdjacentHTML("afterbegin",
      `<div class="u-type-xs u-margin-bottom-s2">${bits.join(" · ")}</div>`);
  }

  // =========================================================
  // 历史净值极值 — peak / trough / max drawdown (equity basis)
  // =========================================================
  function renderBreakevenMath() {
    const bm = safe(DATA, "breakeven_math");
    const card = document.getElementById('breakeven-card');
    if (!card) return;
    const rows = (bm && bm.rows) || [];
    if (!rows.length) { card.style.display = 'none'; return; }
    card.style.display = '';
    // One formatter per figure, same digits as the producer rounds to: the main
    // line printed +314.1% beside the swap line's +314.10% for the same number
    // (#2982), and the volatility figures went out as the producer's raw float.
    const pct = (v, d) => (v == null || !isFinite(v)) ? DASH : fixed(v, d) + "%";
    const html = rows.map(r => {
      let extra = '';
      if (r.leveraged) {
        const vol = r.underlying_vol_pct == null ? '标的样本不足，未取波动率' :
          `标的σ ${pct(r.underlying_vol_pct, 1)} · 横盘 decay ≈${pct(r.chop_drag_pct_per_month, 2)}/月 · 半年直线路径标的需 ${fmtPct(r.underlying_need_2x_6m_pct, 1)}`;
        const swap = r.swap_1x ? ` · 换 1x(${r.swap_1x}) 后需 ${fmtPct(r.underlying_need_if_1x_pct ?? r.breakeven_need_pct, 1)}` : '';
        extra = `<div class="muted u-type-xs u-margin-top-s1">${vol}${swap}</div>`;
      }
      return `<div class="risk-alert ${r.leveraged ? 'high' : 'medium'}">
         <span class="icon"></span>
         <div><strong>${r.ticker}</strong> 浮亏 ${r.pnl_pct == null ? DASH : numText(r.pnl_pct) + "%"} → 回本需 ${fmtPct(r.breakeven_need_pct, 1)}${extra}</div>
       </div>`;
    }).join('');
    document.getElementById('breakeven-list').innerHTML = html;
  }

  // Where one value sits between a low and a high, as the single number both the
  // marker and the printed percentage read: two derivations of the same position
  // are how a gap to the high came to read as "recovered" (#2881). `zero` is the
  // break-even line on the same scale — inside it, or off one end.
  function rangePosition(low, high, now) {
    if (![low, high, now].every(Number.isFinite) || high <= low) return null;
    const at = v => Math.min(1, Math.max(0, (v - low) / (high - low)));
    const pos = at(now);
    const pct = Math.round(pos * 100);
    // 100% and 0% are claims ("at the high", "at the low"); rounding may not make them.
    const label = pos > 0 && pct === 0 ? "<1%" : pos < 1 && pct === 100 ? ">99%" : pct + "%";
    return { pos, label, zero: low > 0 ? "below" : high < 0 ? "above" : at(0) };
  }

  function renderHistoricalExtremes() {
    const dd = safe(DATA, "drawdown") || {};
    const regions = [
      { key: "combined", name: "合计 (HKD)", data: dd.combined },
      { key: "us", name: "美股 (USD)", data: dd.us },
      { key: "hk", name: "港股 (HKD)", data: dd.hk },
    ];
    const dstr = d => typeof d === "string" ? escapeHtml(d.slice(5)) : "";  // MM-DD
    const money = (v, cur) => {
      if (v == null || !isFinite(v)) return DASH;
      const sym = cur === "USD" ? "$" : "HK$";
      return sym + Math.round(v).toLocaleString("en-US");
    };

    const profitDd = dd.profit || {};
    // One calendar for all three markets. The embedded snapshot window can be
    // shorter than the published extrema, so only place dated milestones.
    const day = point => {
      const date = point?.date;
      if (typeof date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null;
      const time = Date.parse(date);
      return Number.isFinite(time) && new Date(time).toISOString().startsWith(date) ? time : null;
    };
    const dates = regions.flatMap(({ key }) => {
      const p = profitDd[key];
      return [p?.peak, p?.trough, p?.current].map(day).filter(Number.isFinite);
    });
    const first = Math.min(...dates), last = Math.max(...dates);
    const position = time => first === last ? "50%" : (100 * (time - first) / (last - first)) + "%";
    const timeline = (p, cur) => {
      const milestones = [[p.peak, "最高", "high"], [p.trough, "最低", "low"]];
      if (![p.peak, p.trough, p.current].every(pt => day(pt) != null && Number.isFinite(pt.value))) {
        return '<div class="muted">日期或利润数据不完整，暂无时间轴</div>';
      }
      const dateAt = t => new Date(t).toISOString().slice(0, 10);
      const ticks = first === last ? [first] : [first, last];
      return `<div class="profit-time">
        ${milestones.map(([pt, title, side]) => `
          <div class="profit-event ${side}" style="--when:${position(day(pt))}">
            <span>${title} <time>${pt.date}</time> <b class="${neg(pt.value)}">${signed(pt.value, cur)}</b></span>
          </div>`).join("")}
        <div class="profit-axis" aria-hidden="true"><i style="--px:${position(day(p.current))}"></i></div>
        <div class="profit-dates" aria-hidden="true">${ticks.map(t => `<span>${dateAt(t)}</span>`).join("")}</div>
      </div>`;
    };
    const signed = (v, cur) => (v != null && isFinite(v) ? (v >= 0 ? "+" : MINUS) + money(Math.abs(v), cur) : DASH);
    const pctTxt = (v) => (v == null || !isFinite(v)) ? DASH : (v > 0 && v < 1) ? "<1%" : fixed(v) + "%";
    const neg = v => (v < 0 ? " neg" : "");
    regions.forEach(r => {
      const el = document.getElementById(`ext-region-${r.key}`);
      if (!el) return;
      const e = r.data;
      if (!e) { el.innerHTML = `<div class="ext-name">${r.name}</div><div class="muted u-margin-top-s2">无数据</div>`; return; }
      const cur = e.currency;
      // 口径 = 总利润 (净化本金) — trade-invariant: 加减仓不会虚抬/虚降它，
      // 所以它的峰值才是"真·赚最多"那天。
      const p = profitDd[r.key];
      el.classList.toggle("is-low", !!(p || e).at_low);
      let foldRows = "";
      let profitPrimary = `
        <div class="ext-head"><span class="ext-name">${r.name}</span></div>
        <div class="muted u-margin-top-s2">无利润口径数据</div>`;
      if (p) {
        // 一把从历史最低到历史最高的尺，当前利润标在上面。两端就是那两个极值本身，
        // 无论盈亏：港股段整段在 0 以下，尺照画，盈亏线标在尺外的那一侧。
        const lo = p.trough && p.trough.value, hi = p.peak && p.peak.value;
        const now = p.current && p.current.value;
        const at = rangePosition(lo, hi, now);
        const x = v => (v * 100).toFixed(2) + "%";
        let scale = `<div class="muted">样本内利润没有波动，画不出区间。</div>`;
        if (at) {
          const inside = typeof at.zero === "number";
          // 亏损段 = 尺上 0 以左的那一截；0 在尺内时画一条盈亏线，不在时指向它所在的一侧。
          const loss = inside ? at.zero : at.zero === "above" ? 1 : 0;
          const zero = inside
            ? `<span class="pr-zero" style="left:${x(at.zero)}">0</span>`
            : `<span class="pr-zero off-${at.zero}" data-pop-title="盈亏线位置" data-pop-body="盈亏线不在这段区间内">${at.zero === "above" ? "0 →" : "← 0"}</span>`;
          const where = inside ? `盈亏线 0 在 ${x(at.zero)} 处`
            : at.zero === "above" ? "整段在 0 以下" : "整段在 0 以上";
          scale = `
        <div class="pr-scale" role="img" aria-label="利润区间：最低 ${signed(lo, cur)}，最高 ${signed(hi, cur)}，当前 ${signed(now, cur)}，位于最低到最高的 ${at.label}；${where}">
          <div class="pr-zeros">${zero}</div>
          <div class="pr-range-track">
            <i class="pr-loss" style="width:${x(loss)}"></i>
            ${inside ? `<i class="pr-zero-line" style="left:${x(at.zero)}"></i>` : ""}
            <i class="pr-dot" style="left:${x(at.pos)}"></i>
          </div>
          <div class="pr-ruler"></div>
          <div class="pr-ends">
            <span><b class="${neg(lo)}">${signed(lo, cur)}</b><small>最低 ${dstr(p.trough && p.trough.date)}</small></span>
            <span><b class="${neg(hi)}">${signed(hi, cur)}</b><small>最高 ${dstr(p.peak && p.peak.date)}</small></span>
          </div>
        </div>`;
        }
        const flag = !at ? "" : at.pos === 0 ? `<span class="ext-flag low">历史最低</span>`
          : at.pos === 1 ? `<span class="ext-flag ok">历史最高</span>` : "";
        // 回撤的两件事各有自己的峰/谷，发布端分别结算（`_drawdown_episodes`），这里只照印:
        //   open_dd    = 进行中的这一轮，锚在历史最高利润上；
        //   deepest_dd = 历史上最深的那一次，收复过就是已结清的历史。
        const open = p.open_dd, deep = p.deepest_dd;
        const openVal = open && open.status !== "none" ? signed(open.depth_abs, cur) : "0";
        const openSub = open && open.status !== "none" ? `收回 ${pctTxt(open.recovery_pct)}` : "新高";
        const deepVal = deep && deep.status !== "none" ? signed(deep.depth_abs, cur) : DASH;
        const deepSub = deep && deep.status !== "none"
          ? (deep.status === "reclaimed" ? `收复 ${dstr(deep.reclaimed_date)}` : "未收复") : "";
        const curDate = day(p.current) == null ? DASH : dstr(p.current.date);
        profitPrimary = `
        <div class="profit-summary">
          <div class="ext-head">
            <span class="ext-name">${r.name}</span><span class="muted u-type-xs">${curDate}</span>${flag}
          </div>
          <div class="ext-kpi-strip">
            <div class="ext-kpi"><span class="k">当前利润</span><span class="pr-now-v${neg(now)}">${signed(now, cur)}</span></div>
            <div class="ext-kpi"><span class="k">区间位置</span><span class="pr-pos"><b>${at ? at.label : DASH}</b></span></div>
            <div class="ext-kpi"><span class="k">回撤</span><b class="${open && open.status !== "none" ? "neg" : ""}">${openVal}</b><small>${openSub}</small></div>
            <div class="ext-kpi"><span class="k">最深</span><b class="${deep && deep.status !== "none" ? "neg" : ""}">${deepVal}</b>${deepSub ? `<small>${deepSub}</small>` : ""}</div>
          </div>
        </div>
        ${timeline(p, cur)}
        <div class="pr-gap"><span>距最高 <b class="${neg(p.from_peak_abs)}">${signed(p.from_peak_abs, cur)}</b></span><span>距最低 <b>${at ? signed(now - lo, cur) : DASH}</b></span></div>`;
        foldRows = scale;
      }
      // SECONDARY = 真实总资产（持仓市值 + 现金余额）。这是 trade-invariant 的"现在值多少钱"
      // ——买入只是现金→股票、总额不变，不像旧"净值口径"会被加仓虚抬。只有当前值(没存历史
      // 每日现金，做不了曲线)。港股现金未跟踪 → 标注。
      const tot = safe(DATA, "totals") || {};
      let taLine = "";
      if (r.key === "us") {
        const mv = safe(tot, "us", "value_usd"), cash = safe(tot, "us", "cash_usd");
        if (mv != null) {
          const total = cash != null ? mv + cash : null;
          taLine = `
            <div class="ext-row"><span class="k">　持仓市值</span><span class="v">${money(mv, "USD")}</span></div>
            <div class="ext-row"><span class="k">　＋现金</span><span class="v">${cash != null ? money(cash, "USD") : "<span class='muted'>未跟踪</span>"}</span></div>
            <div class="ext-row"><span class="k">＝真实总资产</span><span class="v u-ink-accent-ink">${total != null ? money(total, "USD") : DASH}</span></div>`;
        }
      } else if (r.key === "hk") {
        const mv = safe(tot, "hk", "value_hkd"), cash = safe(tot, "hk", "cash_hkd");
        taLine = `
            <div class="ext-row"><span class="k">　持仓市值</span><span class="v">${money(mv, "HKD")}</span></div>
            <div class="ext-row"><span class="k">　＋现金</span><span class="v">${cash != null ? money(cash, "HKD") : "<span class='muted'>未跟踪</span>"}</span></div>
            <div class="ext-row"><span class="k">＝真实总资产</span><span class="v u-ink-accent-ink">${mv == null ? DASH : cash != null ? money(mv + cash, "HKD") : "<span class='muted'>需港股现金</span>"}</span></div>`;
      } else { // combined: US(市值+现金)折美元 + HK(市值+现金)折美元
        const um = safe(tot, "us", "value_usd"), uc = safe(tot, "us", "cash_usd");
        const hm = safe(tot, "hk", "value_hkd"), hc = safe(tot, "hk", "cash_hkd");
        const rawFxc = safe(DATA, "fx", "usdhkd");
        const fxc = rawFxc != null && Number.isFinite(Number(rawFxc)) && Number(rawFxc) > 0
          ? Number(rawFxc) : null;
        if (fxc != null && um != null && hm != null) {
          const usTot = um + (uc || 0), hkTotUsd = (hm + (hc || 0)) / fxc;
          const partial = (uc == null || hc == null);
          taLine = `
            <div class="ext-row"><span class="k">美股总资产</span><span class="v">${money(usTot, "USD")}${uc == null ? "<small>无现金</small>" : ""}</span></div>
            <div class="ext-row"><span class="k">港股总资产≈</span><span class="v">${money(hkTotUsd, "USD")}${hc == null ? "<small>无现金</small>" : ""}</span></div>
            <div class="ext-row"><span class="k">＝合计(USD)</span><span class="v u-ink-accent-ink">${money(usTot + hkTotUsd, "USD")}${partial ? "<small>偏低·缺现金</small>" : ""}</span></div>`;
        }
      }
      // 直接平铺金额尺、回撤与真实总资产（消灭 Risk 屏 3 个同名折叠）
      const inlineDetail = (foldRows || taLine) ? `
        <div class="ext-dd-panel">
          ${foldRows ? `<div class="ext-dd">${foldRows}</div>` : ""}
          ${taLine ? `<div class="ext-dd">${taLine}</div>` : ""}
        </div>` : "";
      el.innerHTML = profitPrimary + inlineDetail;
    });
  }

  // =========================================================
  // 8d Return Heatmap (Drill)
  // =========================================================
  // The list is the registration, not `TAB_RENDERERS` itself: a tab declared in
  // the map above but left out here is one the runtime loader can never see, and
  // the failure is a panel that renders nothing while every file looks correct.
  window._paintDecisionMap = renderDecisionMap;
  window._paintLedger = renderLedger;
  window.registerDetailRenderers({
    drill: TAB_RENDERERS.drill,
    risk: TAB_RENDERERS.risk,
    market: TAB_RENDERERS.market,
    plan: TAB_RENDERERS.plan,
    reflect: TAB_RENDERERS.reflect,
  });
}());
