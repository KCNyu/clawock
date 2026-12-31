// Exercise renderer entry points in their actual lexical scopes, including
// detail and decision-map closures. Check every write, even if later replaced.
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const marker = 'CANARY"><probe>';
const fixture = {
  gold_dca: { nav: 3, principal_invested: 10, nav_history: [["a", 2], ["b", 3]] },
  breakeven_math: { rows: [{ ticker: "A", leveraged: true, swap_1x: "B" }] },
  risk: { alerts: [{ type: "beta", severity: "high", detail: "risk" }] },
  holdings: { us: [{ ticker: "A", shares: 1, name: "Stock" }] },
  brief_projection: { schema_version: 1, tickers: [{ ticker: "A", status: { state: "ok", label: "ok" } }] },
  evidence: { sections: [{ tone: "good", title: "test", rows: [{ label: "x", value: "y" }] }] },
  decision_trail: { decision_traces: [{ date: "today", ticker: "A", action: "buy",
    t1: { delta: 1, verdict: "up" } }] },
};
const data = JSON.parse(JSON.stringify(fixture), (_, v) => typeof v === "string" ? marker : v);
const writes = new Map();
const elements = new Map();
const noop = () => {};
function element(id) {
  return {
    id, closest: () => null, contains: () => false, replaceChildren: noop, append: noop, appendChild: noop,
    style: { setProperty: noop }, dataset: {}, textContent: "",
    classList: { add: noop, remove: noop, toggle: noop, contains: () => false },
    querySelector: selector => /expo-verdict|expo-sectors|data-k=/u.test(selector) ? element(selector) : null,
    querySelectorAll: () => [], addEventListener: noop,
    toggleAttribute: noop, setAttribute: noop, removeAttribute: noop, getAttribute: () => null,
    set innerHTML(value) {
      this.html = String(value);
      if (!writes.has(id)) writes.set(id, []);
      writes.get(id).push(this.html);
    },
    get innerHTML() { return this.html || ""; },
  };
}
const document = {
  ...element("document"), createElement: element, documentElement: element("html"),
  getElementById(id) {
    if (id === "chart-equity") return null; // Native canvas only.
    if (!elements.has(id)) elements.set(id, element(id));
    return elements.get(id);
  },
};
const ctx = vm.createContext({
  document, data, window: { addEventListener: noop, matchMedia: () => ({ addEventListener: noop }) },
  _updateAgeLabel: noop, currentTab: () => "hero", requestAnimationFrame: noop, ensureVisibleCharts: noop,
  renderers: [],
});
for (const bundle of ["core", "hero", "render", "charts", "decimap"]) {
  const file = "site/assets/js/dashboard." + bundle + ".js";
  let source = fs.readFileSync(file, "utf8");
  const names = [...source.matchAll(/^  function (render\w*)\s*\(/gm)].map(m => m[1]);
  assert(names.length, file);
  const register = "\nrenderers.push(" + names.join(",") + ");\n";
  const end = source.lastIndexOf("\n}");
  if (bundle === "render" || bundle === "decimap") {
    assert(end > 0);
    const init = bundle === "decimap" ? "\nstate.data = { decisions: {}, info_source_cards: [] };" : "";
    source = source.slice(0, end) + init + register + source.slice(end);
  } else source += register;
  vm.runInContext(source, ctx, { filename: file });
}
vm.runInContext("DATA = data", ctx);
const args = { renderBookHeat: [[]], renderWeekSummary: [{}, {}],
  renderSentimentDrill: [data], renderRiskBanner: [data] };
for (const fn of ctx.renderers) {
  fn(...(args[fn.name] || []));
}
// A start before the visible window selects the other history date template.
data.gold_dca.start_date = "2000-01-01";
ctx.renderGoldDca();
const unsafe = [...writes].filter(([, html]) => html.some(s => /CANARY["<]|<probe>/.test(s)));
assert.deepEqual(unsafe.map(([id]) => id), []);

// Guard against a green sweep caused by empty fixtures or early returns.
const escaped = "CANARY&quot;&gt;&lt;probe&gt;";
for (const [id, fragment] of [
  ["gold-spark", escaped + " 起投"], ["gold-spark", "窗口自 " + escaped],
  ["breakeven-list", "<strong>" + escaped], ["breakeven-list", "换 1x(" + escaped],
  ["risk-alerts", "risk-alert " + escaped], ["book-tbody", "matrix-status " + escaped],
  ["ledger-body", 'lg-section" data-tone="' + escaped], ["trace-list", "% " + escaped],
]) {
  assert(writes.get(id)?.some(s => s.includes(fragment)), id + " missed " + fragment);
}
console.log(ctx.renderers.length, "renderers checked");
