"""Free text from sidecars / external sources may only reach innerHTML escaped.

The page's own convention: LLM narrative goes through `escLLM`, every other
sidecar string through `escapeHtml`. Several cards predated that convention
and interpolated brief-context / ledger / RSS-sourced strings raw (#948 fixed
four market-tab cards; #985/#986 cover the plan-tab and macro/mover stragglers
the first sweep missed) — `innerHTML` executes event-attribute payloads
(`<img onerror=…>`) even though it never executes `<script>`, so the gap is a
real injection class, not style.

Sections are sliced out of the source the same way
test_dashboard_bundle_parity.py finds top-level functions: two-space indented
declarations, closed by a lone `  }`. Source assertions rather than a browser
run because the invariant is about what the template interpolates; the runtime
cost of booting the whole spec for these greps is not justified.
"""
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RENDERER = ROOT / "site" / "assets" / "js" / "dashboard.render.js"
HERO = ROOT / "site" / "assets" / "js" / "dashboard.hero.js"

_DECL = re.compile(r"^  function ([A-Za-z_$][\w$]*)\s*\(")


def _function_body(name: str, source: Path = RENDERER) -> str:
    lines = source.read_text(encoding="utf-8").split("\n")
    starts = [i for i, line in enumerate(lines) if _DECL.match(line)]
    names = {i: _DECL.match(lines[i]).group(1) for i in starts}
    own = next((i for i in starts if names[i] == name), None)
    assert own is not None, f"{name} not found in {source.name}"
    end = own + 1
    while end < len(lines) and lines[end] != "  }":
        end += 1
    return "\n".join(lines[own:end + 1])


def test_sidecar_free_text_never_reaches_innerhtml_raw():
    anomalies = _function_body("renderAnomalies")
    catalysts = _function_body("renderCatalysts")
    sentiment = _function_body("renderSentimentDrill")
    risk_banner = _function_body("renderRiskBanner")

    # anomalies: ticker/type/detail come from the brief-context (agent-written).
    assert "escapeHtml(a.ticker || DASH)" in anomalies
    for field in ("a.ticker", "a.type", "a.detail"):
        assert "${%s}" % field not in anomalies, (
            f"{field} reaches innerHTML unescaped")
    # catalysts: earnings ticker + LLM-assembled detail.
    assert "escapeHtml(tag)" in catalysts and "escapeHtml(detail)" in catalysts
    # sentiment drill: third-party headline text was `<`-only before #948.
    assert ".replace(/</g, '&lt;')" not in sentiment
    assert "escapeHtml(n.title || '')" in sentiment
    assert "escapeHtml(p.title || '')" in sentiment
    assert "escapeHtml(t.ticker)" in sentiment
    # risk keyword banner reads the same sidecar.
    assert "escapeHtml(h.ticker)" in risk_banner


def test_hero_innerhtml_interpolations_are_escaped_too():
    """#3406: #948/#986 fixed render.js, but the hero file has its own templates."""
    highlights = _function_body("renderTodayHighlights", HERO)
    assert "escapeHtml(x.ticker || DASH)" in highlights
    assert "${x.ticker}" not in highlights, "movers aria-label interpolates ticker raw"
    risk = _function_body("renderRiskGuardrail", HERO)
    assert "escapeHtml(detail || '')" in risk
    assert "escapeHtml(action)" in risk
    assert "SEV_CLASSES.has(sev)" in risk, "severity reaches a class attribute unchecked"


def test_plan_timeline_ledger_fields_never_reach_innerhtml_raw():
    """The timeline prints agent-written decisions.jsonl rows, and falls back to
    `recent_decisions` (the same ledger, verbatim) when its sidecar is missing.
    The 近 5 日动作 card that used to print those rows is gone; its escaping
    contract moved here with them (#985)."""
    timeline = _function_body("renderPlanTimeline")
    assert "a.strategy_id" not in timeline
    for snippet in (
        "escapeHtml(a.ticker || DASH)",
        'escapeHtml(a.date || "")',
        "escapeHtml(actionLabel(a.action))",
        "escapeHtml(trig)",
    ):
        assert snippet in timeline, f"missing escaped interpolation: {snippet}"
    for field in ("a.ticker", "a.date", "a.action", "a.strategy_id"):
        assert "${%s" % field not in timeline, (
            f"{field} reaches innerHTML unescaped")


def test_fed_press_external_text_is_escaped_and_https_only():
    """fed_press titles/links are raw federalreserve.gov RSS XML; the influencer
    feed already escapes its external hrefs. escapeHtml stops attribute escape
    but not javascript: URLs, so the anchor itself is https-gated (#986)."""
    macro = _function_body("renderMacro")
    assert "escapeHtml(p.date)" in macro
    assert "escapeHtml((p.title || '').substring(0, 130))" in macro
    assert "/^https:\\/\\//i.test(p.url || '')" in macro
    # #1855: the F&G rating is CNN's API text, relayed verbatim by macro.py.
    # Every read of it in the card must be inside escapeHtml(...).
    reads = [m.start() for m in re.finditer(r"fear_greed\.rating", macro)]
    assert reads and all(macro[max(0, i - 40):i].rstrip().endswith("escapeHtml(m.")
                         for i in reads), "raw fear_greed.rating reaches innerHTML"
    assert '${p.url}' not in macro
    assert '${p.title' not in macro
    assert '${p.date}' not in macro


def test_influencer_external_links_are_https_only():
    """Influencer URLs come from third-party RSS and reach an innerHTML href."""
    influencer = _function_body("renderInfluencer")
    assert "/^https:\\/\\//i.test(it.url || '')" in influencer
    assert 'href="${safeUrl}"' in influencer
    assert 'href="${escapeHtml(it.url)}"' not in influencer


def test_mover_provider_fields_never_reach_innerhtml_raw():
    """movers ticker/name come from provider-sourced holdings (trim_holding);
    hero.js escapes the same ticker, so render.js must not diverge (#986)."""
    movers = _function_body("renderMovers")
    assert "escapeHtml(m.ticker || DASH)" in movers
    assert 'escapeHtml(m.name || "")' in movers
    assert "${m.ticker" not in movers
    assert "${m.name" not in movers


def test_risk_tab_quant_notes_and_chart_tooltips_escape_sidecar_text():
    risk = _function_body('renderRiskGuardrail')
    assert 'escapeHtml(detail' in risk and 'escapeHtml(action)' in risk
    assert 'SEV_CLASSES.has(sev)' in risk
    assert 'escapeHtml(r.note)' in _function_body('renderQuantSignals')
    charts = ROOT / 'site/assets/js/dashboard.charts.js'
    assert 'escapeHtml(p.data.name)' in _function_body('renderWeightConfidence', charts)


def test_dashboard_render_guards_escape_html_and_reject_invalid_values():
    """#4213, #4214, #4215: verify rendered DOM outputs via Node for:
    - missing/empty risk_guardrail prints unavailable instead of all-clear;
    - renderGoldDca rejects NaN/Infinity/empty/null without printing NaN/∞/+—%/¥0;
    - renderReentryRadar/renderLevRegime/renderQuantSignals/renderT0Setups escape
      producer fields before inserting into innerHTML."""
    import subprocess

    script = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

function makeEl(id) {
  return {
    id, textContent: '', innerHTML: '', title: '', className: '', hidden: false,
    style: {}, classList: { remove() {}, add() {}, toggle() {} },
  };
}

function loadBundle(file, data) {
  const els = new Map();
  const document = {
    getElementById(id) {
      if (!els.has(id)) els.set(id, makeEl(id));
      return els.get(id);
    },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  const core = fs.readFileSync(process.argv[1], 'utf8');
  const bundle = fs.readFileSync(file, 'utf8');
  const ctx = {
    window: {}, document, console, Number, String, Math, Array, Object, Set, Date, isFinite, isNaN,
    __DATA: data,
    guardrailAgeLabel() { return ''; },
    guardrailTrendSVG() { return ''; },
  };
  vm.createContext(ctx);
  vm.runInContext(core, ctx);
  vm.runInContext('DATA = __DATA;', ctx);
  // Extract individual functions cleanly from the bundle so we can invoke them directly.
  function loadFn(name) {
    const start = bundle.indexOf(`function ${name}(`);
    assert(start >= 0, `missing ${name} in ${file}`);
    let depth = 0, i = bundle.indexOf('{', start), end = -1;
    for (; i < bundle.length; i++) {
      if (bundle[i] === '{') depth++;
      else if (bundle[i] === '}') { depth--; if (depth === 0) { end = i + 1; break; } }
    }
    vm.runInContext(bundle.slice(start, end), ctx);
  }
  function runFn(name) {
    loadFn(name);
    ctx[name]();
  }
  return { els, loadFn, runFn, ctx };
}

const renderJs = process.argv[2];
const heroJs = process.argv[3];

// #4213: missing / empty / partial risk_guardrail prints 算不出, never all-clear
for (const file of [renderJs, heroJs]) {
  for (const rg of [undefined, null, {}, { breaches: [] }, { hard_stop_watch: [] }, { computed: false, breaches: [], hard_stop_watch: [] }]) {
    const { els, runFn } = loadBundle(file, rg === undefined ? {} : { risk_guardrail: rg });
    runFn('renderRiskGuardrail');
    const c = els.get('overview-guardrail-count');
    const l = els.get('overview-guardrail-list');
    assert.strictEqual(c.textContent, '算不出', `${file} rg=${JSON.stringify(rg)}`);
    assert(l.innerHTML.includes('风控卡不可用'), `${file} rg=${JSON.stringify(rg)}`);
    assert(!l.innerHTML.includes('均在阈值内'), `${file} rg=${JSON.stringify(rg)}`);
  }
  // Valid empty arrays with no error still show all-clear.
  const ok = loadBundle(file, { risk_guardrail: { breaches: [], hard_stop_watch: [] } });
  ok.runFn('renderRiskGuardrail');
  assert.strictEqual(ok.els.get('overview-guardrail-count').textContent, '0 项触发');
  assert(ok.els.get('overview-guardrail-list').innerHTML.includes('均在阈值内'));
}

// #4214: renderGoldDca invalid values never render NaN/∞/+—%/¥0 or positive color
for (const bad of [NaN, Infinity, -Infinity, '', ' ', 'abc', null, undefined]) {
  const { els, runFn } = loadBundle(heroJs, {
    gold_dca: {
      fund_code: '000217', fund_name: 'Gold', nav: 3.1, principal_invested: 1000,
      current_value: bad, pnl_abs: bad, pnl_percent: bad,
      nav_change_pct: bad, avg_cost: bad, daily_amount: bad, breakeven_upside_pct: bad,
      days_invested: bad, installments_est: '<invalid>',
      london: { xau_usd: 4100, dca_equiv: { avg_cost_usd_oz: 3900, spot_usd_oz: bad,
        avg_cost_cny_g: bad, breakeven_upside_pct: bad, current_value_cny: 100, pnl_pct: bad } },
    },
  });
  runFn('renderGoldDca');
  const hero = els.get('gold-hero').innerHTML;
  const stats = els.get('gold-stats').innerHTML;
  const london = els.get('gold-proj').innerHTML.split('id="gold-calc-london"')[1];
  assert(london && !london.includes('—%') && !london.includes('$—') && !london.includes('var(--positive)'));
  assert(!stats.includes('<invalid>') && !stats.includes('— 交易日'));
  for (const forbidden of ['NaN', 'Infinity', '∞', '+—%', '—%', '¥—', '+¥0', '¥0']) {
    assert(!hero.includes(forbidden), `hero leaked ${forbidden} for ${String(bad)}: ${hero}`);
    assert(!stats.includes(forbidden), `stats leaked ${forbidden} for ${String(bad)}: ${stats}`);
  }
  assert(!hero.includes('var(--positive)'), `hero picked positive for ${String(bad)}: ${hero}`);
}
// Both projection tables use the same unknown marker, without a unit or gain tint.
{
  const invalid = [NaN, Infinity, -Infinity, '', '  ', null, undefined, '<invalid>', 'constructor'];
  const projection = invalid.map(value => ({ days: value, breakeven_upside_pct: value }));
  projection.push({}, { days: 40 }, { breakeven_upside_pct: 4 }, { days: '20', breakeven_upside_pct: '0' },
    { days: 7, breakeven_upside_pct: -1.25 }, { days: 250, breakeven_upside_pct: 2 });
  const { els, runFn } = loadBundle(heroJs, {
    gold_dca: {
      nav: 3.1, principal_invested: 1000, avg_cost: 4, breakeven_upside_pct: 1,
      projection: projection.map(row => ({ ...row, avg_cost: 3.8 })),
      london: { xau_usd: 4100, dca_equiv: { avg_cost_usd_oz: 3900, breakeven_upside_pct: 1,
        projection: projection.map(row => ({ ...row, avg_cost_usd_oz: 4000 })) } },
    },
  });
  runFn('renderGoldDca');
  const goldProjHtml = els.get('gold-proj').innerHTML;
  const [projPart, londonPart] = goldProjHtml.split('id="gold-calc-london"');
  assert(projPart && londonPart, 'expected both gold-calc-proj and gold-calc-london panels in #gold-proj');
  for (const [label, html] of [['gold-calc-proj', projPart], ['gold-calc-london', londonPart]]) {
    const rows = html.split('<tr><td').slice(1).map(row => row.split('</tr>')[0]);
    assert.strictEqual(rows.length, projection.length, label);
    for (const row of rows.slice(0, -5)) {
      assert(row.includes('>—</td>') && row.endsWith('color:var(--neutral)">—</td>'), row);
      assert.strictEqual(row.split('>—</td>').length, 3, row);
    }
    assert(rows.at(-5).includes('>+2月</td>') && rows.at(-5).endsWith('>—</td>'));
    assert(rows.at(-4).includes('>—</td>') && rows.at(-4).endsWith('>+4.0%</td>'));
    for (const [i, days, pct] of [[-3, '+1月', '+0.0%'], [-2, '+7日', '−1.3%'], [-1, '+1年', '+2.0%']]) {
      const row = rows.at(i);
      assert(row.includes('>' + days + '</td>') && row.endsWith('>' + pct + '</td>'), row);
    }
  }
}
// Real finite gold_dca renders expected numbers cleanly.
{
  const { els, runFn } = loadBundle(heroJs, {
    gold_dca: {
      fund_code: '000217', fund_name: 'Gold', nav: 3.1, principal_invested: 41499,
      current_value: 33969.91, pnl_abs: -7529.09, pnl_percent: -18.14,
      nav_change_pct: -0.5, avg_cost: 3.8, daily_amount: 100, breakeven_upside_pct: 22.1,
    },
  });
  runFn('renderGoldDca');
  const hero = els.get('gold-hero').innerHTML;
  assert(hero.includes('¥33,970') && hero.includes('−18.14%') && hero.includes('−¥7,529'), hero);
}

// #4215: HTML injection payloads in producer fields are escaped
const xss = 'X<img src=x onerror=alert(1)>';
{
  const { els, loadFn, runFn } = loadBundle(renderJs, {
    reentry_radar: {
      powder: { us_cash_usd: 100 }, triggered_count: 0, total: 1,
      watches: [{ market: 'US', name: xss, etf: xss, state: xss, ma_window: xss, close: 1, ma: 1, dist_ma_pct: 0, as_of: '2026-12-07' }],
    },
    lev_regime: {
      tier: 'amber', as_of: '2026-12-07', hk: { tier: 'amber', ma: 4000, close: 3800 },
      us: { names: [{ etf: xss, underlying: xss, state: 'watch', ma_window: xss, ma: 10, close: 9, dist_ma_pct: -10, vol_annualized: 0.5, as_of: '2026-12-07' }] },
    },
    quant_signals: {
      as_of: '2026-12-07',
      rows: { [xss]: { tag: xss, note: xss, status: xss, row_as_of: xss, stale_reason: xss } },
    },
    t0_setups: {
      as_of: '2026-12-07T10:00:00+08:00', market_closed: { hk: false }, session_date: { hk: '2026-12-07' },
      rows: { [xss]: { leveraged: xss, grade: '🟡', grade_label: xss, grade_reason: xss } },
    },
  });
  loadFn('t0Num');
  loadFn('t0Tone');
  loadFn('t0SessionLabel');
  runFn('renderReentryRadar');
  runFn('renderLevRegime');
  runFn('renderQuantSignals');
  runFn('renderT0Setups');
  for (const id of ['reentry-list', 'lev-regime-us', 'quant-tbody', 't0-tbody']) {
    const html = els.get(id).innerHTML;
    assert(!html.includes('<img'), `${id} allowed raw <img injection: ${html}`);
    assert(html.includes('&lt;img'), `${id} did not render escaped payload: ${html}`);
  }
}
console.log('ALL_RENDER_GUARDS_OK');
"""
    proc = subprocess.run(
        [
            "node", "-e", script,
            str(ROOT / "site/assets/js/dashboard.core.js"),
            str(ROOT / "site/assets/js/dashboard.render.js"),
            str(ROOT / "site/assets/js/dashboard.hero.js"),
        ],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, f"node render guard failed:\n{proc.stdout}\n{proc.stderr}"
    assert "ALL_RENDER_GUARDS_OK" in proc.stdout



def test_dashboard_renderer_canary():
    """#4596: discover renderers and check every innerHTML write in the fixture."""
    import subprocess

    subprocess.run(["node", "tests/dashboard_escape.cjs"], cwd=ROOT, check=True, timeout=10)
