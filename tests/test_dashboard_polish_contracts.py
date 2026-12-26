"""Round-three Dashboard copy, anchoring and border-budget contracts."""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "site/index.html").read_text(encoding="utf-8")
CSS = (ROOT / "site/assets/css/dashboard.css").read_text(encoding="utf-8")
RENDER = (ROOT / "site/assets/js/dashboard.render.js").read_text(encoding="utf-8")
HERO = (ROOT / "site/assets/js/dashboard.hero.js").read_text(encoding="utf-8")


def _body(src, name):
    lines = src.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"  function {name}("))
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "  }")
    return "\n".join(lines[start:end + 1])


def test_risk_guardrail_moves_the_non_timing_basis_to_the_card_once():
    assert "以下为规则触发，非择时" in HTML
    assert "riskActionText" in RENDER
    assert '（敞口保留、停 decay，规则非择时）' in RENDER  # stripped at render, kept in data
    assert "action: riskText(b.action)" not in RENDER
    assert "action: riskText(s.action)" not in RENDER
    assert "action: riskActionText(b.action)" in RENDER
    assert "action: riskActionText(s.action)" in RENDER


def test_reentry_radar_prints_its_date_once_at_card_level():
    assert 'id="reentry-asof"' in HTML
    assert "const dates = [...new Set(r.watches.map(w => w.as_of).filter(Boolean))];" in RENDER
    assert "asofEl.textContent = dates.length ? `数据 ${dates.join(' / ')}` : \"\";" in RENDER
    assert "数据 ${escapeHtml(w.as_of || '日期未核实')} · 现价" not in RENDER


def test_signal_hint_is_reachable_from_the_card_head_without_a_first_screen_sentence():
    assert 'id="macro-hint"' in HTML
    hint = "短条颜色表示涨跌，长度表示变动幅度。状态反映风险偏好，VIX 下跌时可显示偏强。"
    assert f'data-pop-body="{hint}"' in HTML
    assert f'title="{hint}"' in HTML
    assert f'<p class="chart-hint">{hint}</p>' not in HTML


def test_sector_scan_and_holding_session_are_split_between_header_and_block():
    assert 'id="sector-context-behind"' in HTML
    body = _body(RENDER, "renderSectorContext")
    js = r"""
const assert = require('node:assert/strict');
const nodes = {
  'sector-context': { innerHTML: '' },
  'sector-context-asof': { textContent: '', classList: { remove() {} } },
  'sector-context-behind': { textContent: '', hidden: true },
  'sector-narrative': { textContent: '', style: {} },
};
const document = { getElementById: id => nodes[id] || null };
const safe = (obj, ...keys) => keys.reduce((val, key) => val?.[key], obj);
const escapeHtml = String, fmtPct = String, pnlClass = () => '';
let DATA = {
  market_context: { _sessions: { hk: '2026-12-23', us: '2026-12-23' }, sectors: [] },
  build_status: { markets: { hk: { newest_quote_session: '2026-12-24' },
                             us: { newest_quote_session: '2026-12-24' } } },
};
""" + body + r"""
renderSectorContext();
assert.equal(nodes['sector-context-asof'].textContent, '盘前扫描 · 港股/美股 12-23 收盘');
assert.equal(nodes['sector-context-behind'].textContent, '持仓已是 港股 12-24 / 美股 12-24');
assert.equal(nodes['sector-context-behind'].hidden, false);
DATA.market_context._sessions.us = '2026-12-22';
renderSectorContext();
assert.equal(nodes['sector-context-asof'].textContent, '盘前扫描 · 港股 12-23 收盘 · 美股 12-22 收盘');
DATA.build_status.markets = {};
renderSectorContext();
assert.equal(nodes['sector-context-behind'].hidden, true);
assert.equal(nodes['sector-context-behind'].textContent, '');
"""
    subprocess.run(["node", "-e", js], check=True)


def test_plan_and_reflect_copy_removes_self_explanations_but_keeps_basis_and_numbers():
    assert "加仓候选 <span class=\"muted card-head-note\" title=\"历史命中率按假设成交统计\">假设成交</span>" in HTML
    assert "今天没有候选的原因</b>" not in RENDER
    assert '<p class="add-why" title="今天没有候选的原因">' in RENDER
    assert "（T+1，假设成交）" not in RENDER
    assert '<p class="chart-hint"><b>历史命中率</b>（T+1）：${trackParts.join(" · ")}</p>' in RENDER
    assert '<span class="muted card-head-note">已结算决策样本</span>' not in HTML
    assert '<h3 title="已结算决策样本">各类操作 · 30 日胜率</h3>' in HTML
    assert "另有 ${numText(sc.placeholdersTotal)} 笔建仓占位（无成交），本卡显示" not in RENDER
    assert "${numText(sc.placeholdersTotal)} 笔建仓占位，本卡 ${numText(sc.placeholdersShown || 0)} 笔" in RENDER


def test_overview_relative_strength_drops_the_duplicate_visible_date():
    assert "组合 ${session.text}（${session.date}）" not in HERO
    assert "组合 ${session.text} vs" in HERO
    assert 'title="${title}"' in HERO
    assert 'const title = `${leg.toUpperCase()} 组合 ${session.date} 收盘`;' in HERO


def test_overview_pnl_pills_do_not_stack_a_border_over_their_fill():
    rule = CSS.split(".dashboard .hero-deck-sub .hds-pill{", 1)[1].split("}", 1)[0]
    assert "background:var(--fill-inset)" in rule
    assert "border:0" in rule and "border:1px" not in rule


def test_overview_and_returns_have_only_one_separator_per_section():
    for selector in (".hs-plot {", ".rc-bars {"):
        plot = CSS.split(selector, 1)[1].split("}", 1)[0]
        assert "border-block: 1px solid transparent" in plot
    assert ".dashboard .hero-spark,.dashboard .ht-chart{padding-inline:5px;}" in CSS
    # The adjacent outer .sub-block already supplies the section divider.
    split = CSS.split(".curve-split {", 1)[1].split("}", 1)[0]
    assert "border-top" not in split and "padding-top" not in split
    assert '标题含风险词 · ${hits.length} 个标的' in _body(RENDER, "renderRiskBanner")
