"""Regression checks for Overview numeric hierarchy, formatting, and declutter."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "site/assets/css/dashboard.css").read_text(encoding="utf-8")
CORE = (ROOT / "site/assets/js/dashboard.core.js").read_text(encoding="utf-8")
HERO = (ROOT / "site/assets/js/dashboard.hero.js").read_text(encoding="utf-8")


def _extract_fn(source: str, name: str) -> str:
    match = re.search(rf"^  function {name}\([^)]*\) \{{.*?^  \}}", source, re.M | re.S)
    assert match, f"missing function {name}"
    return match.group(0)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_overview_summary_money_keeps_consistent_decimal_precision():
    """Sub-1000 fractional moves keep two decimals (−$109.40 beside −$704.17),
    while integer and >=1000 headline amounts stay whole."""
    fn = _extract_fn(HERO, "heroSummaryMoney")
    script = (
        CORE + "\n" + fn + "\n"
        "process.stdout.write(JSON.stringify(["
        "heroSummaryMoney(-704.17, 'USD'),"
        "heroSummaryMoney(-109.4, 'USD'),"
        "heroSummaryMoney(-4660, 'HKD'),"
        "heroSummaryMoney(323.35, 'USD'),"
        "heroSummaryMoney(0, 'USD'),"
        "heroSummaryMoney(null, 'USD')"
        "]));\n"
    )
    out = subprocess.check_output([shutil.which("node"), "-e", script], text=True)
    assert json.loads(out) == ["−$704.17", "−$109.40", "−HK$4,660", "+$323.35", "$0", "—"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_overview_anomaly_and_guardrail_format_structured_numbers():
    """Anomalies translate machine strings and use typographic minus;
    compact guardrail rows expose ticker and metric instead of duplicate labels."""
    fmt_fn = _extract_fn(HERO, "formatAnomalyDetail")
    sum_fn = _extract_fn(HERO, "renderOverviewSummaries")
    guard_fn = _extract_fn(HERO, "renderRiskGuardrail")
    script = CORE + "\n" + fmt_fn + "\n" + sum_fn + "\n" + guard_fn + """
const nodes = {};
const cls = () => ({ remove() {}, add() {}, toggle() {} });
const document = { getElementById: id => nodes[id] ||= { classList: cls() } };
DATA = {
  anomalies: [
    { ticker: 'SPCH', detail: 'weight 85.9% + pnl -17.2%', severity: 'high' },
    { ticker: 'RKLX', detail: 'leveraged ETF: pnl -60.8%', severity: 'high' },
  ],
  risk_guardrail: {
    directive: '1 仓位硬闸 + 2 杠杆止损触发。详情见报告。',
    breaches: [{ type: 'regime_delever', severity: 'high', detail: 'RKLX=2xRKLB 标的破200线 (-26.1%)' }],
    hard_stop_watch: [
      { severity: 'critical', detail: '07226 浮亏 -51.5% ≤ 硬止损线 -18%' },
      { severity: 'critical', detail: 'RKLX 浮亏 -60.8% ≤ 硬止损线 -18%' },
    ],
  },
};
renderOverviewSummaries();
renderRiskGuardrail();
process.stdout.write(JSON.stringify({
  anomCount: nodes['overview-anomaly-count'].innerHTML,
  anomClass: nodes['overview-anomaly-count'].className,
  anomSummary: nodes['overview-anomaly-summary'].innerHTML,
  gates: nodes['overview-guardrail-list'].innerHTML,
}));
"""
    got = json.loads(subprocess.check_output([shutil.which("node"), "-e", script], text=True))
    assert "2" in got["anomCount"] and "项" in got["anomCount"]
    assert "neg" in got["anomClass"]
    assert "2 项高危" in got["anomSummary"]
    assert "仓位 85.9% · 盈亏 −17.2%" in got["anomSummary"]
    assert "high ·" not in got["anomSummary"]
    assert "07226" in got["gates"] and "−51.5%" in got["gates"]
    assert "RKLX" in got["gates"] and "−60.8%" in got["gates"]
    assert "−26.1%" in got["gates"]


def test_overview_css_contracts_for_decluttered_layout():
    """Overview keeps 5-column desktop indices, tabular mobile indices,
    no Chinese inside --mono headers/sessions, and restrained side rails."""
    assert ".dashboard .overview-strip .market-grid{grid-template-columns:repeat(5, minmax(0, 1fr));}" in CSS
    assert ".overview-anomaly-count.neg{color:var(--negative-display);}" in CSS
    assert ".dashboard #hero-rail .hero-rail-cell::before" not in CSS
    assert ".dashboard .overview-command > .latest-brief-card::before" not in CSS
    assert ".dashboard .overview-command .overview-strip-cell::before" not in CSS
    # R-43: CJK-bearing Overview labels must stay on --font rather than --mono.
    for selector in (".deck-card .hl-mv-head", ".deck-card .hl-mv-s", ".overview-market .market-cell .sess"):
        rule = CSS.split(selector, 1)[1].split("}", 1)[0]
        assert "var(--font)" in rule and "var(--mono)" not in rule, selector
    # Sparkline removes the arbitrary arithmetic midpoint tick.
    spark_fn = _extract_fn(HERO, "renderHeroSpark")
    assert "(hi + lo) / 2" not in spark_fn
