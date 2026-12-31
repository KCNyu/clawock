"""Holdings controls, number precision, and compressed copy contracts."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "site/index.html").read_text(encoding="utf-8")
CSS = (ROOT / "site/assets/css/dashboard.css").read_text(encoding="utf-8")
RENDER = (ROOT / "site/assets/js/dashboard.render.js").read_text(encoding="utf-8")
HERO = (ROOT / "site/assets/js/dashboard.hero.js").read_text(encoding="utf-8")
CHARTS = (ROOT / "site/assets/js/dashboard.charts.js").read_text(encoding="utf-8")
UI = (ROOT / "site/assets/js/dashboard.ui.js").read_text(encoding="utf-8")
ALL_JS = RENDER + HERO + CHARTS + UI


def _body(src, name):
    lines = src.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"  function {name}("))
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "  }")
    return "\n".join(lines[start:end + 1])


def test_book_money_matches_overview_precision_and_signs():
    js = r"""
const assert = require('node:assert/strict');
const finiteNumber = value => typeof value === "number" && Number.isFinite(value) ? value : null;
const MINUS = '\u2212', DASH = '—';
""" + _body(RENDER, "bookMoney") + "\n" + _body(RENDER, "bookAmount") + r"""
assert.equal(bookMoney(8.4, "USD"), "$8.40");
assert.equal(bookMoney(-408.5, "USD", true), "−$408.50");
assert.equal(bookMoney(377.2, "HKD", true), "+HK$377.20");
assert.equal(bookMoney(241, "HKD"), "HK$241");
assert.equal(bookMoney(1039.8, "USD"), "$1,040");
assert.equal(bookMoney(-16396, "HKD", true), "−HK$16,396");
assert.equal(bookMoney(0, "USD", true), "$0");
assert.equal(bookMoney(null, "USD"), "—");
assert.equal(bookAmount(8.4, false), "8.40");
assert.equal(bookAmount(-408.5, true), "−408.50");
assert.equal(bookAmount(377.2, true), "+377.20");
assert.equal(bookAmount(241, false), "241");
assert.equal(bookAmount(1039.8, false), "1,040");
assert.equal(bookAmount(-16396, true), "−16,396");
assert.equal(bookAmount(0, true), "0");
assert.equal(bookAmount(null, true), "—");
"""
    subprocess.run(["node", "-e", js], check=True)


def test_holdings_table_is_five_fixed_columns_with_self_explaining_headers():
    thead = HTML.split('<table class="holdings-table book-table" id="book-table">', 1)[1]
    thead = thead.split("<tbody", 1)[0]
    for label in ("标的", "状态", "价格 / 市值", "当日涨跌", "累计盈亏"):
        assert f">{label}</span></button>" in thead or f">{label}</th>" in thead
    assert len(re.findall(r"<th[ >]", thead)) == 5
    for gone in ("现价", "市值", "8 日", "盈亏</button>"):
        assert f">{gone}</button>" not in thead and f">{gone}</th>" not in thead
    assert '<col class="book-col-ticker"><col class="book-col-status"><col class="book-col-price">' in HTML
    assert '<col class="book-col-session"><col class="book-col-pnl">' in HTML
    assert "#book-table{table-layout:fixed;width:100%;min-width:0;max-width:100%;}" in CSS
    widths = [int(re.search(rf"#book-table \.book-col-{name}\{{width:(\d+)%;\}}", CSS).group(1))
              for name in ("ticker", "status", "price", "session", "pnl")]
    assert sum(widths) == 100
    assert "#book-table .book-row{height:44px;}" in CSS
    assert "#book-table .book-k{" in CSS and "#book-table .book-ccy{" in CSS
    assert "#book-table thead th.num .sort-btn::after" in CSS
    row = RENDER.split('<tr class="book-row"', 1)[1].split("</tr>`;", 1)[0]
    assert '<td class="col-ticker">' in row and 'class="book-ccy"' in row
    assert '<td class="book-status">' in row and '${statusStale}' in row
    assert 'class="book-status-full"' not in RENDER and 'class="book-status-stale"' in RENDER
    assert '<span>${escapeHtml(v.shortLabel)}</span>' in row
    assert '<td class="num col-price cell-stack">' in row
    assert '<td class="num col-session book-session"' in row
    assert '<td class="num col-pnl cell-stack">' in row
    session_cell = row.split('<td class="num col-session book-session"', 1)[1].split("</td>", 1)[0]
    assert "当日盈亏" not in session_cell and "当日" in session_cell and "fmtPct(h.today_change_pct)" in session_cell
    pnl_cell = row.split('<td class="num col-pnl cell-stack">', 1)[1].split("</td>", 1)[0]
    assert "累计" in pnl_cell and "fmtPct(h.pnl_percent)" in pnl_cell and "bookAmount(h.pnl_abs, true)" in pnl_cell
    assert "sparklineSVG" not in row and "col-p2" not in row
    assert 'colspan="5"' in RENDER
    assert "当日盈亏" in RENDER and "当日盈亏 ${bookMoney(h.today_change, ccy, true)}" in RENDER


def test_holdings_view_menu_and_remaining_filter_tabs_follow_r64_c28():
    assert 'id="book-filters"' not in HTML
    assert "data-filter" not in RENDER and "data-filter" not in HTML
    assert "#book-filters" not in CSS and "#book-filters" not in RENDER and "#book-filters" not in UI
    book_filter = HTML.split('id="book-filter"', 1)[1].split("</select>", 1)[0]
    assert book_filter.count("<option") == 2
    assert '<option value="all">全部持仓</option>' in book_filter
    assert '<option value="alert">需处理</option>' in book_filter
    for gone in ('value="move"', 'value="loss"', 'value="gain"'):
        assert gone not in book_filter

    # Holdings keeps exactly one card-head popover trigger, modelled on .site-menu.
    assert '<details class="site-menu view-menu" id="book-view">' in HTML
    assert '<summary class="site-menu-btn btn btn--secondary" id="book-view-trigger"' in HTML
    assert 'aria-label="持仓显示范围"' in HTML
    assert 'aria-haspopup="listbox"' in HTML and 'aria-controls="book-view-panel"' in HTML
    assert '<span class="site-menu-label" id="book-view-label">全部持仓</span>' in HTML
    assert '<div class="site-menu-panel" id="book-view-panel" role="listbox" aria-label="持仓显示范围">' in HTML
    assert HTML.count('data-view="') == 4
    assert 'id="book-view-seg"' in HTML
    assert 'data-view="all" aria-pressed="true"' in HTML
    assert 'data-view="alert" aria-pressed="false"' in HTML
    assert 'data-view="all" aria-selected="true"' in HTML
    assert 'data-view="alert" aria-selected="false"' in HTML
    assert ".book-head-actions{display:flex;align-items:center;justify-content:flex-end;flex-wrap:wrap;gap:var(--space-2);min-width:0;}" in CSS
    assert ".view-menu{margin-left:0;}" in CSS
    assert ".site-menu:not([open]) > .site-menu-btn" in CSS
    assert ".view-menu:not([open]) > .site-menu-btn" not in CSS
    assert ".view-menu .site-menu-panel" not in CSS
    assert "width: max-content;" in CSS
    assert "min-width: 140px;" in CSS
    assert "max-width: min(220px, calc(100dvw - 2 * var(--gutter)));" in CSS
    assert ".view-menu .site-menu-item .n {" in CSS
    assert ".view-menu .site-menu-item.is-current::after" not in CSS
    assert '.site-menu-item.is-current::after{content:"✓";margin-left:auto;color:var(--accent);font-size:var(--fs-xs);}' in CSS

    assert "background:var(--fill-inset-2); border-radius:var(--radius); padding:var(--space-1);" not in CSS
    assert "background-color: transparent; border-radius: var(--radius-sm);" in CSS
    assert ".filter-tab .n {\n  color: var(--text-secondary); font-size: inherit; line-height: var(--lh-tight);" in CSS
    assert '.filter-tab[aria-pressed="true"] .n{color:var(--selected-ink);}' in CSS
    assert '.seg-btn[aria-pressed="true"],\n.filter-tab[aria-pressed="true"] {' in CSS
    assert "background-image: linear-gradient(var(--selected-border), var(--selected-border));" in CSS
    assert "background:none; border-radius:0; padding:4px; margin:-4px" not in CSS
    assert ".book-tools{gap:0;margin-bottom:0;}" not in CSS
    assert "data-short" not in CSS and "data-short" not in RENDER
    mobile_status = CSS.split("#book-table .matrix-status{gap:var(--space-1);padding:0 var(--space-1);}", 1)
    assert len(mobile_status) == 2
    assert "white-space:normal" not in mobile_status[1].split("}", 1)[0]

    assert '["趋势off·观望", { short: "观望", full: "趋势未确认·观望" }]' in RENDER
    assert '["趋势未知·短历史", { short: "数据不足", full: "历史数据不足" }]' in RENDER
    assert '["超卖·观望", { short: "超卖", full: "超卖·观望" }]' in RENDER
    assert '["止损/换1x", { short: "止损", full: "止损/转无杠杆" }]' in RENDER
    assert 'title="${escapeHtml(v.fullLabel)}" aria-label="${escapeHtml(v.fullLabel)}"' in RENDER
    assert "mapped.full" in RENDER
    assert "const shortLabel = mapped ? mapped.short : fullLabel;" in RENDER
    assert "const v = { ...status, label: shortLabel, shortLabel, fullLabel };" in RENDER


def test_holdings_view_menu_uses_anchored_glass_popover_without_sheet_or_scrim():
    assert "--sort-space" not in CSS and "--sort-space" not in UI and "sort-space" not in RENDER
    assert "padding-top:var(--sort-space" not in CSS
    assert "#book-card{position:relative;}" in CSS
    assert 'id="book-sort"' not in HTML and 'id="book-sort-menu"' not in HTML
    assert "book-sort-menu" not in CSS and "book-sort-menu" not in HTML
    assert "book-clear-sort" not in CSS and "book-clear-sort" not in HTML
    assert "ClawockSelect" not in UI and "ClawockSelect" not in RENDER
    assert ".cw-select" not in CSS and "cw-select" not in HTML and "cw-select" not in UI
    assert "cw-select" not in RENDER
    assert "data-placement" not in CSS and "data-placement" not in HTML
    assert "dataset.placement" not in UI and "dataset.placement" not in RENDER
    assert ".cw-select-scrim" not in CSS and "cw-select-scrim" not in UI
    assert ".overview-jump, #book-sort, .mkt-seg-btn" not in CSS
    panel_rule = CSS.split(".site-menu-panel {", 1)[1].split("}", 1)[0]
    for token in ("position: absolute", "top: calc(100% + 10px)", "right: 0",
                  "background: var(--glass-topbar)",
                  "radial-gradient(ellipse at top right, var(--glass-lens), transparent 68%)",
                  "backdrop-filter: blur(10px) saturate(140%)",
                  "border-radius: var(--radius)", "box-shadow: var(--shadow-float)"):
        assert token in panel_rule, token
    assert ".site-menu:not([open]) > .site-menu-panel{display:none;}" in CSS
    trigger_rule = CSS.split(".site-menu[open] > .site-menu-btn {", 1)[1].split("}", 1)[0]
    for token in ("background-color: var(--glass-lens)", "border-color: var(--btn-border-hover)",
                  "color: var(--accent-ink)"):
        assert token in trigger_rule, token
    assert ".view-menu .site-menu-panel" not in CSS
    assert "position: fixed" not in panel_rule
    assert "inset:auto 0 0" not in CSS and "border-radius:var(--radius-lg) var(--radius-lg) 0 0" not in CSS
    assert 'document.querySelectorAll(".table-wrap").forEach' in UI
    assert "#book-card .has-more {" in CSS
    assert "mask-image:linear-gradient(90deg,transparent,#000 0,#000 calc(100% - var(--end,0px)),transparent);" in CSS
    assert "#book-default-sort{min-height:var(--btn-h-touch);}" in CSS
    assert "#book-default-sort[hidden]{display:none;}" in CSS


def test_sort_label_result_line_and_basis_note_are_structured_and_visible():
    assert '<span class="cw-select-label">需处理优先</span>' not in HTML
    assert "需处理优先" not in HTML
    assert '<span class="site-menu-label" id="book-view-label">全部持仓</span>' in HTML
    assert '<button type="button" id="book-default-sort" class="btn btn--ghost" hidden title="恢复默认排序（需动作优先）" aria-label="恢复默认排序（需动作优先）">恢复默认排序</button>' in HTML
    assert "清除排序" not in HTML
    assert '"排序："' not in UI
    assert 'result.textContent = warning ? "需处理 · 风控数据不可用"' in RENDER
    assert 'result.hidden = !warning && filter.value === "all";' in RENDER
    assert ': (filter.value === "all" ? "" : `${activeLabel} · ${count}/${rows.length}`);' in RENDER
    assert 'result.removeAttribute("title")' in RENDER
    assert 'meta.textContent = sortNote || "本币";' in RENDER
    assert 'meta.title = "金额按本币显示";' in RENDER
    assert 'meta.setAttribute("aria-label", sortNote || "金额按本币显示");' in RENDER
    assert "#book-result:empty" not in CSS and "#book-meta:empty" not in CSS
    assert '<span class="book-tools-right">' in HTML
    assert '<span class="muted u-type-xs" id="book-meta" title="金额按本币显示" aria-label="金额按本币显示"></span>' in HTML
    assert '<span id="book-result" role="status" hidden></span>' in HTML
    assert "点击行看依据" not in HTML and "点击行看依据" not in ALL_JS


def test_holdings_explanatory_copy_lives_in_titles_or_disclosures():
    # Legend thresholds were moved from the visible labels to title attributes.
    for name, label, title in (
        ("lg-high", "高风险", "仓位 ≥20%，信心 &lt;0.65"),
        ("lg-conv", "高信心重仓", "仓位 ≥20%，信心 ≥0.65"),
        ("lg-low", "低信心轻仓", "仓位 &lt;20%，信心 &lt;0.65"),
        ("lg-com", "高信心轻仓", "仓位 &lt;20%，信心 ≥0.65"),
        ("lg-nod", "未结算", "暂无已结算决策"),
    ):
        assert f'class="{name}" title="{title}"' in HTML
        assert f'aria-label="{label}：{title}"' in HTML
        assert f'>{label}</span>' in HTML
    assert '<h3>仓位 × 信心 <span class="muted card-head-note">' not in HTML
    assert 'name: "权重 %"' in CHARTS and 'name: "信心 %"' in CHARTS
    assert 'weight within ${p.data._region.toUpperCase()} leg' not in CHARTS
    assert 'n_actions:' not in CHARTS
    assert 'style: { text: "暂无数据"' in CHARTS
    assert 'note.textContent = unnamed.length ? "未标注：" + unnamed.map(d => d.name).join(" · ") : "";' in CHARTS
    assert 'note.setAttribute("aria-label", detail);' in CHARTS
    assert "色阶参考" not in ALL_JS and "已按「" not in ALL_JS
    assert "当日收益：" not in RENDER
    assert 'meta.textContent = `±${fixed(full, 1)}%${colTxt}`;' in RENDER
    assert 'meta.title = "";' in RENDER
    assert 'title="点击按当日收益排序"' in RENDER
    assert "色阶 ±" not in RENDER
    assert "简报 \" + escapeHtml(projectionDate)" not in RENDER
    assert 'const verdictSource = verdictBehind ? \'<div class="cell-sub">早于最新行情</div>\' : "";' in RENDER
    assert "· 金额按本币显示" in RENDER
    assert 'kicker: `持仓证据 · ${regionTxt}`' in RENDER
    assert 'if (v.state === "neutral" && /观望/.test(v.fullLabel)) v.state = "elevated";' in RENDER
    assert '<span class="book-count" id="book-count"></span> <span class="book-date muted" id="book-date"></span>' in HTML
    assert '<small id="book-date"' not in HTML
    assert "#book-count{display:inline-flex" in CSS and "#book-date{font-size:var(--fs-sm)" in CSS
    assert "暂无异常" in RENDER and "今日无异动" in RENDER
    assert 'title="毛额按数量' in HTML and 'title="USD 与 HKD 分图展示' in HTML
    for field in ("真实成交", "OHLC 假设", "收盘兜底", "跳过"):
        assert f'<div class="lbl">{field}</div>' in HTML
    assert "shadow-sim-label" not in HTML and "shadow-sim-label" not in CSS
    assert 'data: ["模拟", "买入持有"]' in CHARTS
    assert "今日暂无涨跌达到 3% 的标的。" not in HTML + RENDER
    assert "未发现异常。" not in HTML + RENDER
    assert "这份简报早于策略上线" in RENDER  # only as title text now
    assert 'title="这份简报早于策略上线' in RENDER
    assert "当前策略尚无结果" not in RENDER
    assert "收集样本中，尚未验证" not in RENDER
    assert "早期候选回放" not in RENDER
    assert "初步想法" not in RENDER
    assert "个市场交易日缺行情未计价" not in RENDER
    assert "当日暂无该标的的技术指标" not in RENDER
    assert "暂无仓位与信心数据" not in CHARTS
    assert "阅读最新简报" not in HTML
    assert "<em>来源留痕</em>" not in HTML and "<em>多空对辩</em>" not in HTML
    assert "<em>代码结算</em>" not in HTML and "<em>校准闭环</em>" not in HTML


def test_sparkline_area_follows_series_and_flat_series_draw_no_area():
    core = (ROOT / "site/assets/js/dashboard.core.js").read_text(encoding="utf-8")
    body = _body(core, "sparklineSVG")
    js = """
const assert = require('node:assert/strict');
const escapeHtml = s => String(s);
""" + body + r"""
const flat = sparklineSVG([2, 2, 2, 2, 2, 2, 2, 2], 56, 16,
  { label: "AAA", unit: "HK$", flatNote: "8 日无变化" });
assert.match(flat, /spark-flat/);
assert.doesNotMatch(flat, /spark-area/);
assert.match(flat, /data-spark-flat="8 日无变化"/);
assert.match(flat, /aria-label="AAA走势（8 日无变化）"/);
assert.match(flat, /M2\.5,8\.0 L/);
const up = sparklineSVG([1, 2, 3], 56, 18, { label: "BBB" });
assert.match(up, /class="spark-area"/);
assert.match(up, /L53\.5,16\.5 L2\.5,16\.5 Z/);
assert.doesNotMatch(up, /L53\.5,17\.0/);
assert.doesNotMatch(up, /fill="currentColor" fill-opacity="0\.12"/);
assert.match(up, /aria-label="BBB走势"/);
const defUp = sparklineSVG([1, 2, 3], 56, 18);
assert.match(defUp, /aria-label="近期走势"/);
assert.match(defUp, /data-spark-label="近期走势"/);
assert.doesNotMatch(defUp, /走势走势/);
const defFlat = sparklineSVG([2, 2, 2], 56, 18);
assert.match(defFlat, /aria-label="近期走势（无变化）"/);
assert.doesNotMatch(defFlat, /走势走势/);
const customTrend = sparklineSVG([1, 2, 3], 56, 18, { label: "净值走势" });
assert.match(customTrend, /aria-label="净值走势"/);
assert.doesNotMatch(customTrend, /走势走势/);
"""
    subprocess.run(["node", "-e", js], check=True)
    assert ".spark-area{fill:var(--fill-inset-2);}" in CSS
    assert "data-spark-flat" in UI and "svg.getAttribute(\"data-spark-flat\")" in UI
    assert 'flatNote: `${spanDays} 日无变化`' in RENDER


def test_overview_visible_copy_is_short_and_detail_stays_in_titles():
    assert "总盈亏 · USD 等值" not in HTML and "最近交易日 · USD 等值" not in HERO
    assert 'class="overview-card-kicker">总盈亏 · USD</div>' in HTML
    assert '<div class="overview-card-kicker">${headlineKicker}</div>' in HERO
    assert '"今日 · USD"' in HERO and '"最近交易日 · USD"' in HERO
    assert '`最近交易日 ${latestDay} · USD`' in HERO
    assert 'ledgerRow("合计 · USD", "USD"' in HERO
    assert "个交易日</span>" not in HERO
    assert "自最低" not in HERO and "回升 " in HERO
    assert 'metaLine("仅计主动建议")' not in HERO
    assert 'const execTitle = "仅计主动建议 · 主动 call · n="' in HERO
    assert 'railMeter(shareUs, `占 ${shareTxt(shareUs)}`)' in HERO
    assert 'railMeter(shareHk, `占 ${shareTxt(shareHk)}`)' in HERO
    assert '`占账面 ${shareTxt(shareUs)}`' in HERO
    assert 'railMeter(recov, `${peakDate}${recovTxt}`)' in HERO
    assert '`峰值日 ${peakDate}${recovTxt}`' in HERO
    assert "按常规条件判断" in HERO and 'stance:""' in HERO
    assert "无触发" not in HERO.split("function renderTodayHighlights(", 1)[1].split("function ", 1)[0]
    assert 'caption.textContent = "需处理=异常 · 观察=降级 · 暂不处理=已知";' in HERO
    assert "微信未送达 ${droppedTotal} 档（TG 已送）" in HERO
    assert "待周一 14:30 更新" in HERO
    assert "sitemap 提交后从未被 Google 下载" not in HERO


def test_holdings_width_heat_and_status_follow_the_reviewed_contract():
    """桌面列宽秩序、热力窗口/色阶、状态单一载体 — R-56/R-82/R-83/R-84/R-85."""
    assert "#book-table{table-layout:fixed;width:100%;min-width:0;max-width:100%;}" in CSS
    assert "width:750px" not in CSS
    assert "book-status-full" not in CSS and "book-status-full" not in RENDER
    assert "const visibleDiffs = heatMobile ? Math.min(3, n) : n;" in RENDER
    assert "const spanDays = visibleDiffs + 1;" in RENDER
    assert ".book-heat .bh-row .bh-c:nth-last-child(n+6){display:none;}" in CSS
    assert "border-left:1px solid var(--border-subtle);white-space:nowrap;" in CSS
    assert "const scaleCells = allOrder === order ? cells : allOrder.map(cellOf).filter(Boolean);" in RENDER
    assert "renderBookHeat(visibleRows, rows);" in RENDER
    assert "flatNote: `${spanDays} 日无变化`" in RENDER
    assert "@media(min-width:901px){#book-table .book-k{display:none;}}" in CSS
    assert "#book-table .book-row > .col-price{grid-area:2/1/3/3;text-align:right;" in CSS
    assert "#book-table .book-row > .col-session{grid-area:2/3/3/5;text-align:right;align-self:start;}" in CSS
    # R5 destructive guard: zero-price tail[0] never divides by zero; <=360px heat fits without clipping.
    assert "if (tail.length < 2 || tail[0] <= 0) return null;" in RENDER
    assert "@media (max-width: 360px)" in CSS and "overflow-x: auto;" in CSS
