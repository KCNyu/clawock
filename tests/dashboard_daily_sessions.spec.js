const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../site/assets/js/dashboard.core.js'), 'utf8');
const helper = source.slice(source.indexOf('  function sessionDailyPnl('));
const run = (rows, view = 'combined', fx = 2) => {
  const ctx = { rows, view, fx }; vm.createContext(ctx);
  return JSON.parse(vm.runInContext(helper + '\nJSON.stringify(sessionDailyPnl(rows, view, fx))', ctx));
};

test('daily flow counts each leg session once, keeping its latest reading', () => {
  const rows = [
    { date: '2026-10-07', us_asof: '2026-10-07', hk_asof: '2026-10-07', us_today_change: -194.31, hk_today_change: -1547.6 },
    { date: '2026-10-08', us_asof: '2026-10-07', hk_asof: '2026-10-08', us_today_change: -231.5, hk_today_change: -5810.4 },
    { date: '2026-10-09', us_asof: '2026-10-07', hk_asof: '2026-10-08', us_today_change: -231.5, hk_today_change: -5810.4 },
  ];
  const before = JSON.stringify(rows);
  assert.deepEqual(run(rows), [{ date: '2026-10-07', pnl: -1005.3 }, { date: '2026-10-08', pnl: -2905.2 }]);
  assert.deepEqual(run(rows, 'us'), [{ date: '2026-10-07', pnl: -231.5 }]);
  assert.deepEqual(run(rows, 'hk'), [{ date: '2026-10-07', pnl: -1547.6 }, { date: '2026-10-08', pnl: -5810.4 }]);
  assert.equal(JSON.stringify(rows), before);
});

test('missing stamps do not erase equal moves; missing FX stays unknown', () => {
  const rows = [{ date: 'a', us_today_change: 5 }, { date: 'b', us_today_change: 5 }];
  assert.equal(run(rows).length, 2);
  assert.deepEqual(run(rows, 'combined', null).map(r => r.pnl), [null, null]);
  assert.deepEqual(run([{ date: 'a', us_today_change: 0 }]), [{ date: 'a', pnl: 0 }]);
});

test('weekly totals use exchange Mondays, daily cents and observed sessions only', () => {
  const rows = [
    {date:'2025-12-29', us_asof:'2025-12-28', us_today_change:3},
    {date:'2025-12-30', us_asof:'2025-12-29', us_today_change:0.126, hk_today_change:-2},
    {date:'2026-01-01', us_asof:'2025-12-29', us_today_change:0.136},
    {date:'2026-01-02', us_today_change:0},
    {date:'2026-01-12', hk_today_change:6},
  ];
  const weeks = days => JSON.parse(vm.runInNewContext(helper +
    '\nJSON.stringify(sessionWeeklyPnl(days))', { days }));
  assert.deepEqual(weeks(run(rows)), [
    {date:'2025-12-22', first:'2025-12-28', last:'2025-12-28', days:1, up:1, pnl:3},
    {date:'2025-12-29', first:'2025-12-29', last:'2026-01-02', days:3, up:1, pnl:-0.86},
    {date:'2026-01-12', first:'2026-01-12', last:'2026-01-12', days:1, up:1, pnl:3},
  ]);
  assert.deepEqual(weeks(run(rows, 'hk')).map(w => w.pnl), [-2, 6]);
  assert.deepEqual(weeks(run(rows, 'combined', null)).map(w => w.pnl), [null, null, null]);
  assert.deepEqual(weeks([]), []);
});

const heroSource = fs.readFileSync(path.join(__dirname, '../site/assets/js/dashboard.hero.js'), 'utf8');
function extractHeroFunction(name) {
  const start = heroSource.indexOf(`  function ${name}(`);
  assert.notEqual(start, -1, `missing ${name} in dashboard.hero.js`);
  const end = heroSource.indexOf('\n  }\n', start);
  assert.notEqual(end, -1, `unterminated ${name} in dashboard.hero.js`);
  return heroSource.slice(start, end + 4);
}

test('hero daily bars consume canonical sessionDailyPnl instead of profit diffs (#4572)', () => {
  const code = [
    source.slice(0, source.indexOf('  // Theme detection')),
    helper,
    extractHeroFunction('collapseSameSession'),
    extractHeroFunction('heroProfitSeries'),
    extractHeroFunction('heroDailyPnlSeries'),
  ].join('\n');
  // Intraday US quote shift makes adjacent us_profit diff negative (-341.83),
  // flipping combined day P&L negative (-35.82) while canonical today_change is positive (+16.16).
  const overview_equity = [
    {
      date: '2026-12-03', us_asof: '2026-12-03', hk_asof: '2026-12-03',
      us_total_value: 3000, hk_total_value: 50000, us_profit: 1000, hk_profit: -10000,
      us_today_change: 100, hk_today_change: 200,
    },
    {
      date: '2026-12-04', us_asof: '2026-12-04', hk_asof: '2026-12-04',
      us_total_value: 2900, hk_total_value: 52448, us_profit: 658.17, hk_profit: -7551.92,
      us_today_change: -289.85, hk_today_change: 2448.08,
    },
    {
      date: '2026-12-05', us_asof: '2026-12-04', hk_asof: '2026-12-05',
      us_total_value: 2880, hk_total_value: 51448, us_profit: 638.17, hk_profit: -8551.92,
      us_today_change: -289.85, hk_today_change: -1000,
    },
  ];
  const ctx = { DATA: { fx: { usdhkd: 8 }, overview_equity } };
  vm.createContext(ctx);
  const actual = JSON.parse(vm.runInContext(code + '\nJSON.stringify(heroDailyPnlSeries())', ctx));
  const canonical = run(overview_equity, 'combined', 8)
    .map(d => ({ date: d.date, v: Math.round(d.pnl * 100) / 100 }));
  assert.deepEqual(actual, canonical);
  assert.equal(actual.find(d => d.date === '2026-12-04').v, 16.16);
  assert.equal(actual.find(d => d.date === '2026-12-05').v, -125);

  // Legacy pre-rollout overview.json without *_today_change falls back gracefully.
  const legacy = overview_equity.map(({ us_today_change, hk_today_change, ...rest }) => rest);
  const legacyCtx = { DATA: { fx: { usdhkd: 8 }, overview_equity: legacy } };
  vm.createContext(legacyCtx);
  const fallback = JSON.parse(vm.runInContext(code + '\nJSON.stringify(heroDailyPnlSeries())', legacyCtx));
  assert.equal(fallback.length, 2);
});

test('portfolio ledger aligns daily PnL header and totals with market sessions (#4574)', () => {
  const code = [
    source.slice(0, source.indexOf('  // Theme detection')),
    extractHeroFunction('heroSessionState'),
    extractHeroFunction('renderPortfolioReview'),
  ].join('\n');
  function renderTable(payload) {
    const legsEl = { innerHTML: '' };
    const histEl = { innerHTML: '' };
    const ctx = {
      DATA: payload,
      flatHoldings: () => [],
      dhHktDay: d => new Intl.DateTimeFormat('en-CA', {
        timeZone: 'Asia/Hong_Kong', year: 'numeric', month: '2-digit', day: '2-digit',
      }).format(d),
      document: {
        getElementById: id => id === 'portfolio-legs' ? legsEl : id === 'portfolio-history' ? histEl : null,
      },
    };
    vm.createContext(ctx);
    vm.runInContext(code + '\nrenderPortfolioReview()', ctx);
    return { legs: legsEl.innerHTML, history: histEl.innerHTML };
  }

  const base = {
    generated_at: '2026-12-31T03:33:41Z',
    fx: { usdhkd: 7.8416 },
    totals: {
      us: { value_usd: 3266.76, cost_usd: 4741.59, pnl_usd: -1474.82, realized_usd: 2397.75, today_change_usd: -151.6, cash_usd: 178.37 },
      hk: { value_hkd: 53393.2, cost_hkd: 120483.5, pnl_hkd: -67090.3, realized_hkd: 7259.16, today_change_hkd: -1225.2, cash_hkd: 2482.02 },
    },
    overview_equity: [
      { date: '2026-12-30', us_equity: 5800, hk_equity: 61800 },
      { date: '2026-12-31', us_equity: 5664.51, hk_equity: 60652.36 },
    ],
  };

  // Cross-session (US 12-30 vs HK 12-31): header downgrades to 最近交易日, combined cell does not sum across days.
  const cross = renderTable({
    ...base,
    delta: {
      us: { session_date: '2026-12-30', today_pct: null },
      hk: { session_date: '2026-12-31', today_pct: -2.15 },
    },
  });
  assert.doesNotMatch(cross.legs, /当日盈亏/);
  assert.match(cross.legs, /<th class="num">最近交易日<\/th>/);
  assert.doesNotMatch(cross.legs, /307\.84/);
  assert.match(cross.legs, /美股 12-30 与港股 12-31 分属不同交易日，不跨日合计/);
  assert.match(cross.legs, /−\$151\.6 <span class="ht-leg-date">12-30<\/span>/);
  assert.match(cross.legs, /−HK\$1,225 <span class="ht-leg-date">12-31<\/span>/);
  // Also verifies #4573 on the real renderPortfolioReview sparkline output.
  assert.match(cross.history, /aria-label="近期走势"/);
  assert.doesNotMatch(cross.history, /走势走势/);

  // Same-session today (both 12-31 with today_pct): header stays 当日盈亏 and combined cell sums both legs.
  const sameToday = renderTable({
    ...base,
    delta: {
      us: { session_date: '2026-12-31', today_pct: -4.4 },
      hk: { session_date: '2026-12-31', today_pct: -2.15 },
    },
  });
  assert.match(sameToday.legs, /<th class="num">当日盈亏<\/th>/);
  assert.match(sameToday.legs, /−\$307\.84/);
  assert.doesNotMatch(sameToday.legs, /ht-leg-date/);

  // Same-session past day (both 12-30 on a holiday): header is 最近交易日 and combined cell sums 12-30 with date tag.
  const samePast = renderTable({
    ...base,
    delta: {
      us: { session_date: '2026-12-30', today_pct: null },
      hk: { session_date: '2026-12-30', today_pct: null },
    },
  });
  assert.match(samePast.legs, /<th class="num">最近交易日<\/th>/);
  assert.match(samePast.legs, /−\$307\.84 <span class="ht-leg-date">12-30<\/span>/);
});

test('hero command deck headline matches canonical session bar instead of summing across sessions (#4581)', () => {
  const code = [
    source.slice(0, source.indexOf('  // Theme detection')),
    helper,
    extractHeroFunction('heroMoney'),
    extractHeroFunction('heroSummaryMoney'),
    extractHeroFunction('heroSessionState'),
    extractHeroFunction('collapseSameSession'),
    extractHeroFunction('heroProfitSeries'),
    extractHeroFunction('heroDailyPnlSeries'),
    extractHeroFunction('heroSparkDay'),
    extractHeroFunction('renderCommandDeck'),
  ].join('\n');

  function renderDeck(payload) {
    const mkEl = () => ({
      innerHTML: '',
      textContent: '',
      className: '',
      title: '',
      dataset: {},
      querySelector: () => null,
      contains: () => false,
    });
    const els = {
      'hero-pnl': mkEl(),
      'hero-sub': mkEl(),
      'hero-rail': mkEl(),
      'hero-today': mkEl(),
    };
    const ctx = {
      DATA: payload,
      window: { matchMedia: () => ({ matches: true }) },
      performance: { now: () => 0 },
      hydrateHeroRailIsland: () => {},
      bindDailyBars: () => {},
      renderHeroSpark: () => {},
      dhHktDay: d => new Intl.DateTimeFormat('en-CA', {
        timeZone: 'Asia/Hong_Kong', year: 'numeric', month: '2-digit', day: '2-digit',
      }).format(d),
      document: {
        activeElement: null,
        getElementById: id => els[id] || null,
      },
    };
    vm.createContext(ctx);
    vm.runInContext(code + '\nrenderCommandDeck()', ctx);
    return els['hero-today'].innerHTML;
  }

  const fx = 7.8416;
  const overview_equity = [
    {
      date: '2026-12-30', us_asof: '2026-12-30', hk_asof: '2026-12-30',
      us_total_value: 3266.76, hk_total_value: 54618.4, us_profit: 758.17, hk_profit: -56351.92,
      us_today_change: -151.6, hk_today_change: 2448.08,
    },
    {
      date: '2026-12-31', us_asof: '2026-12-30', hk_asof: '2026-12-31',
      us_total_value: 3266.76, hk_total_value: 53393.2, us_profit: 736.89, hk_profit: -57577.12,
      us_today_change: -151.6, hk_today_change: -1170.8,
    },
  ];
  const base = {
    generated_at: '2026-12-31T06:08:05Z',
    fx: { usdhkd: fx },
    totals: {
      us: { value_usd: 3266.76, pnl_usd: -1474.82, realized_usd: 2397.75, today_change_usd: -151.6, cash_usd: 178.37 },
      hk: { value_hkd: 53393.2, pnl_hkd: -67090.3, realized_hkd: 7259.16, today_change_hkd: -1170.8, cash_hkd: 2482.02 },
    },
    overview_equity,
  };

  // Cross-session (US 12-30 vs HK 12-31): headline equals canonical 12-31 bar (−$149.31), never mixed −$300.91.
  const cross = renderDeck({
    ...base,
    delta: {
      us: { session_date: '2026-12-30', today_pct: null },
      hk: { session_date: '2026-12-31', today_pct: -2.05 },
    },
  });
  assert.match(cross, /<div class="overview-card-kicker">最近交易日 12-31 · USD<\/div>/);
  assert.match(cross, /<div class="ht-total neg" title="仅计 12-31 场次（美股 12-30 与港股 12-31 分属不同交易日，不跨日合计）">−\$149\.31<\/div>/);
  assert.doesNotMatch(cross, /300\.91/);
  assert.match(cross, /aria-valuetext="12-31 · −\$149\.31"/);

  // Cross-session without matching canonical series falls back to dash instead of fabricating a cross-day sum.
  const crossNoSeries = renderDeck({
    ...base,
    overview_equity: [],
    delta: {
      us: { session_date: '2026-12-30', today_pct: null },
      hk: { session_date: '2026-12-31', today_pct: -2.05 },
    },
  });
  assert.match(crossNoSeries, /<div class="ht-total neutral" title="美股 12-30 与港股 12-31 分属不同交易日，不跨日合计">—<\/div>/);
  assert.doesNotMatch(crossNoSeries, /300\.91/);

  // Same-session today: keeps 今日 · USD and combined sum + pct.
  const sameToday = renderDeck({
    ...base,
    delta: {
      us: { session_date: '2026-12-31', today_pct: -4.4 },
      hk: { session_date: '2026-12-31', today_pct: -2.05 },
    },
  });
  assert.match(sameToday, /<div class="overview-card-kicker">今日 · USD<\/div>/);
  assert.match(sameToday, /<div class="ht-total neg">−\$300\.91 <span class="ht-total-pct">/);
});
