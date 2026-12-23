"""Holdings controls, number precision, and compressed copy contracts."""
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
""" + _body(RENDER, "bookMoney") + r"""
assert.equal(bookMoney(8.4, "USD"), "$8.40");
assert.equal(bookMoney(-408.5, "USD", true), "−$408.50");
assert.equal(bookMoney(377.2, "HKD", true), "+HK$377.20");
assert.equal(bookMoney(241, "HKD"), "HK$241");
assert.equal(bookMoney(1039.8, "USD"), "$1,040");
assert.equal(bookMoney(-16396, "HKD", true), "−HK$16,396");
assert.equal(bookMoney(0, "USD", true), "$0");
assert.equal(bookMoney(null, "USD"), "—");
"""
    subprocess.run(["node", "-e", js], check=True)


def test_holdings_filter_track_and_status_badges_are_consistent():
    assert "#book-filters { flex-wrap:nowrap; overflow-x:auto; max-width:100%; background:var(--fill-inset-2); border-radius:var(--radius); padding:var(--space-1); scrollbar-width:none; }" in CSS
    assert "#book-filters button { flex:none; min-width:var(--btn-h-touch); min-height:var(--btn-h-touch); padding:0 var(--btn-pad-x-sm); flex-direction:row; font-size:var(--fs-xs); }" in CSS
    assert "#book-result:empty,#book-meta:empty{display:none;}" in CSS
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
    assert "const statusHint = v.fullLabel !== v.label" in RENDER
    assert 'title="${escapeHtml(v.fullLabel)}" aria-label="${escapeHtml(v.fullLabel)}"' in RENDER
    assert "mapped.full" in RENDER and "mapped.short" in RENDER


def test_sort_label_and_default_result_no_longer_carry_hints():
    assert '<span class="cw-select-label">需处理优先</span>' in HTML
    assert "排序：" not in HTML.split('id="book-sort"', 1)[1].split("</button>", 1)[0]
    assert '"排序："' not in UI
    assert 'filter.value === "all" ? "" : `${count}/${rows.length}`' in RENDER
    assert 'meta.textContent = ""' in RENDER
    assert 'meta.title = sortNote' in RENDER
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


def test_overview_visible_copy_is_short_and_detail_stays_in_titles():
    assert "总盈亏 · USD 等值" not in HTML and "最近交易日 · USD 等值" not in HERO
    assert 'class="overview-card-kicker">总盈亏 · USD</div>' in HTML
    assert '${bothToday ? "今日" : "最近交易日"} · USD</div>' in HERO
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
