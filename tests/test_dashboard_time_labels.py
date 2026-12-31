"""Session and time-zone labels on the dashboard's first screen."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RENDER = ROOT / "site/assets/js/dashboard.render.js"
HERO = ROOT / "site/assets/js/dashboard.hero.js"


def test_macro_index_cells_name_the_close_they_quote():
    body = RENDER.read_text(encoding="utf-8")
    start = body.index("function renderMacro()")
    end = body.index("function renderSentimentDrill", start)
    macro = body[start:end]
    for field in ("spx", "nasdaq", "hsi", "hstech"):
        assert f"closeNote(m.{field}.as_of)" in macro, field
    assert "收盘" in macro


def test_fx_timestamp_is_stamped_in_hkt_not_bare_utc():
    hero = HERO.read_text(encoding="utf-8")
    start = hero.index('document.getElementById("fx-rate-usd")')
    end = hero.index("segs", start) if "segs" in hero[start:] else start + 2000
    block = hero[start:end]
    assert 'toISOString().replace("T", " ").slice(0, 16) + "Z"' not in block
    assert 'timeZone: "Asia/Hong_Kong"' in block
    assert '" HKT"' in block


def _body(src, name):
    lines = src.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"  function {name}("))
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "  }")
    return "\n".join(lines[start:end + 1])


def test_market_snapshot_names_each_cells_session_and_ranges_the_asof():
    block = _body(HERO.read_text(encoding="utf-8"), "renderMarketSnapshot")
    assert "r.session.slice(5)" in block, "each cell must print its own session"
    assert "sessions.length > 1" in block, "the as-of line must print a range"
    assert "sessions[0].slice(5)} ~ " in block, "the as-of line must print both ends"


def test_movers_name_their_session_and_stop_saying_today_when_mixed():
    hero = HERO.read_text(encoding="utf-8")
    block = _body(hero, "renderTodayHighlights")
    assert "String(x.session).slice(5)" in block and "hl-mv-s" in block
    label = _body(hero, "moversHeadLabel")
    assert "sessions.length > 1" in label
    assert "异动 · 最近收盘" in label
    # #3479: one session on a weekend / Monday morning is still not today.
    # The old 20-hour rule compared generated_at with last_updated, both of
    # which belong to this artifact, so it could never see that.
    assert "sessions[0] === dhHktDay(generated)" in label
    # A legacy projection with no per-row session keeps the artifact-age rule.
    assert "20 * 3600" in label


def test_hero_today_kicker_requires_the_leg_session_to_be_today():
    """#3479 comment: both legs carrying a percentage does not make the
    percentage today's; the weekend payload carried Friday's for both."""
    hero = HERO.read_text(encoding="utf-8")
    state = _body(hero, "heroSessionState")
    deck = _body(hero, "renderCommandDeck")
    review = _body(hero, "renderPortfolioReview")
    assert "d.session_date === generatedHktDay" in state
    assert "legIsToday(legDelta.us) && legIsToday(legDelta.hk)" in state
    assert "heroSessionState()" in deck
    assert "heroSessionState()" in review
    assert "legName" in deck and "!legIsToday(d)" in deck


def test_hero_spark_keeps_the_last_session_date():
    """#3478: moving the headline value onto the tail must not invent a
    non-trading date from the generation's HKT day."""
    block = _body(HERO.read_text(encoding="utf-8"), "renderHeroSpark")
    assert "latest.v = currentProfit" in block
    assert "pts.push(" not in block


def test_latest_brief_card_uses_the_projection_generated_at():
    """#3481: 08:03 is the slot, not the send time of the brief on screen."""
    import subprocess
    block = _body((ROOT / "site/assets/js/dashboard.ui.js").read_text(encoding="utf-8"),
                  "briefCardStamp")
    js = r"""
const assert = require('node:assert/strict');
""" + block + """
assert.equal(briefCardStamp('2026-11-13T08:05:21.894196+08:00'), '08:05');
assert.equal(briefCardStamp('2026-11-13T10:39:00+08:00'), '10:39');
assert.equal(briefCardStamp(''), '08:03');
assert.equal(briefCardStamp('not a date'), '08:03');
"""
    subprocess.run(['node', '-e', js], check=True)
    ui = (ROOT / "site/assets/js/dashboard.ui.js").read_text(encoding="utf-8")
    assert "· 08:03 HKT" not in ui
    assert "briefCardStamp(brief.generated_at)" in ui


def test_sentiment_names_a_failed_reddit_source_instead_of_dropping_it():
    body = RENDER.read_text(encoding="utf-8")
    macro = _body(body, "renderMacro")
    assert "source_status" in macro and "redditSourceNote(" in macro
    note = _body(body, "redditSourceNote")
    # One vocabulary for the macro cell and the per-ticker row; #3446 added the
    # throttled half beside the original failed word.
    assert "源失败" in note and "源限流" in note
    drill = _body(body, "renderSentimentDrill")
    assert "reddit_status" in drill and "redditSourceNote(" in drill


def test_macro_cells_show_dates_and_old_scan_notice():
    import subprocess

    source = RENDER.read_text(encoding="utf-8")
    macro = _body(source, "renderMacro")
    for field in ("vix", "treasury_10y", "dxy", "fear_greed"):
        assert f"macroDateNote(m.{field}.as_of)" in macro
    assert "macroScanNotes(m, s)" in macro
    helpers = "\n".join(_body(source, name) for name in ("macroStamp", "macroDateNote", "macroScanNotes"))
    js = "const assert = require('node:assert/strict');\n" + helpers + """
const now = Date.parse('2026-11-29T23:30:00Z');
const old = {generated_at: '2026-11-26T23:20:24.530492+00:00'};
const recent = {generated_at: '2026-11-29T23:22:58.004429+00:00'};
assert.deepEqual(macroScanNotes(old, recent, now), ['宏观扫描已陈旧（72 小时）']);
assert.deepEqual(macroScanNotes(recent, {}, now), []);
assert.deepEqual(macroScanNotes({vix: {}}, {}, now), ['宏观扫描时间未知']);
assert.equal(macroDateNote(Date.parse('2026-11-26T22:00:00Z') / 1000), '2026-11-26');
assert.equal(macroDateNote('2026-11-27T23:59:59+00:00'), '2026-11-27');
assert.equal(macroDateNote('invalid'), '日期未知');
"""
    subprocess.run(["node", "-e", js], check=True)


def test_regime_badge_dates_the_directional_reason_only():
    import subprocess

    macro = _body(RENDER.read_text(encoding="utf-8"), "renderMacro")
    js = r"""
const assert = require('node:assert/strict');
const badge = { style: {} };
const nodes = { 'macro-row': {}, 'regime-badge': badge };
const document = { getElementById: id => nodes[id] };
const DATA = { regime: { label: 'risk_on', reasons: ['VIX 13 calm', 'SPX+IXIC 同向上行'],
                       as_of: '2026-12-03' } };
const safe = (obj, key) => obj[key];
const escapeHtml = String;
const renderSentimentDrill = () => {};
const renderRiskBanner = () => {};
""" + macro + r"""
renderMacro();
assert.match(badge.innerHTML, /VIX 13 calm · SPX\+IXIC 同向上行 · 12-03 收盘/);
delete DATA.regime.as_of;
renderMacro();
assert.match(badge.innerHTML, /SPX\+IXIC 同向上行 · 指数场次未核实/);
DATA.regime = { label: 'neutral', reasons: [] };
renderMacro();
assert.match(badge.innerHTML, /中性.*按各自的买卖条件判断/);
assert.doesNotMatch(badge.innerHTML, /frame|→/);
"""
    subprocess.run(["node", "-e", js], check=True)


def test_holdings_keep_brief_verdict_dated_beside_fresher_quant():
    import subprocess

    source = RENDER.read_text(encoding="utf-8")
    render = _body(source, "renderBook")
    detail = _body(source, "bookDetail")
    money = _body(source, "bookMoney")
    amount = _body(source, "bookAmount")
    core = (RENDER.parent / "dashboard.core.js").read_text(encoding="utf-8")
    helpers = core[core.index("  const EMOJI_RE"):core.index("  const safe =")]
    js = r"""
const assert = require('node:assert/strict');
const tbody = { dataset: { wired: '1' }, querySelectorAll: () => [], contains: () => false };
const date = {};
tbody.append = row => { tbody.empty = row; };
const document = { createElement: () => ({}),
                   getElementById: id => id === 'book-tbody' ? tbody : id === 'book-date' ? date : null,
                   querySelectorAll: () => [], querySelector: () => null };
const DATA = { brief_projection: { as_of: '2026-12-03' } };
const safe = (obj, ...keys) => keys.reduce((val, key) => val?.[key], obj);
const fmtMoney = String, fmtPct = String, numText = String, sparklineSVG = () => '';
const finiteNumber = value => typeof value === "number" && Number.isFinite(value) ? value : null;
const pnlClass = () => '', DASH = '—', MINUS = '−', bookSort = null;
let flatHoldings = () => [{ ticker: 'CRCL', name: '🧭A&B⚠️', region: 'us', current_price: 165.9, day_session_date: '2026-12-04' }];
const bookEvidence = () => ({ CRCL: {
  q: { as_of: '2026-12-04', rsi14: 28.3, chandelier_stop: 132.536, stop_distance_pct: 31.1 },
  proj: { status: { label: '🔴 趋势off·观望', state: 'neutral', rank: 3 }, technical: { rsi14: 33 } },
} });
const renderBookHeat = () => {};
""" + helpers + money + "\n" + amount + detail + render + r"""
renderBook();
assert.match(tbody.innerHTML, /A&amp;B/);
assert.doesNotMatch(tbody.innerHTML, /[🧭⚠🔴️]/u);
assert.match(tbody.innerHTML, /title="趋势未确认·观望" aria-label="趋势未确认·观望"><span>观望<\/span>.*早于最新行情/);
assert.doesNotMatch(tbody.innerHTML, /简报/);
assert.equal(date.textContent, "简报 2026-12-03");
assert.equal(tbody.empty.hidden, true);
const detailHtml = tbody._bookDetailBuilders.get('CRCL')();
assert.doesNotMatch(detailHtml, /简报 2026-12-03/);
assert.match(detailHtml, /趋势未确认·观望.*早于最新行情/);
assert.match(detailHtml, /金额按本币显示/);
assert.match(detailHtml, /RSI 14.*28\.3/);
assert.match(detailHtml, /现价距止损线.*25\.17/);
assert.doesNotMatch(detailHtml, /31\.1%/);
DATA.brief_projection.as_of = '2026-12-04';
renderBook();
assert.equal(date.textContent, "简报 2026-12-04");
assert.doesNotMatch(tbody.innerHTML, /早于最新行情/);
flatHoldings = () => [];
renderBook();
assert.equal(tbody.empty.hidden, false);
assert.match(tbody.empty.innerHTML, /暂无持仓/);
"""
    subprocess.run(["node", "-e", js], check=True)


def test_hero_add_chip_distinguishes_pending_cold_start_and_waiting():
    import subprocess

    highlights = _body(HERO.read_text(encoding="utf-8"), "renderTodayHighlights")
    js = r"""
const assert = require('node:assert/strict');
const el = { style: {} };
const document = { getElementById: id => id === 'today-highlights' ? el : null };
const safe = (obj, key) => obj[key];
const escapeHtml = String;
const decisionDeltaSummary = () => ({});
const computeWatchRows = () => ({ rows: [] });
const moversHeadLabel = () => '';
const DATA = { add_side: { cold_start: true, counts: {}, why_no_candidate: '样本不足' } };
""" + highlights + """
renderTodayHighlights();
assert.match(el.innerHTML, /冷启动.*样本不足/);
assert.doesNotMatch(el.innerHTML, /等 0/);
DATA.add_side.pending = true;
renderTodayHighlights();
assert.match(el.innerHTML, /待生成/);
delete DATA.add_side.pending;
DATA.add_side.counts.wait = 7;
DATA.add_side.cold_start = false;
renderTodayHighlights();
assert.match(el.innerHTML, /等 7/);
"""
    subprocess.run(["node", "-e", js], check=True)


def test_drawer_distinguishes_aggregate_only_from_truncated_decisions():
    import subprocess

    drawer = ROOT / "site/assets/js/dashboard.decimap.js"
    render = _body(drawer.read_text(encoding="utf-8"), "openBucket")
    js = r"""
const assert = require('node:assert/strict');
const esc = String, signed = String, pct = String;
let html;
const showDrawer = entry => { html = entry; };
const state = { horizon: 't5', data: {
  signal_order: ['quant.rsi'], decisions: {}, info_source_cards: [],
  source_kind_cards: [{ signal: 'quant', by_action: { watch: { count: 2 } } }],
  degradation: { level: 'cards_and_matrix_only' },
} };
const cell = (key, index) => state.data.decisions[key][index];
""" + render + """
openBucket('quant', 'watch');
assert.match(html, /2 条决策.*未保留逐笔记录/);
assert.doesNotMatch(html, /较早的决策|dm-hits/);
Object.assign(state.data, {
  degradation: { level: 'recent_decisions_only' },
  decisions: { decision_id: ['d'], action: ['watch'], plan_date: ['2026-12-04'],
               ticker: ['CRCL'], t5: [null] },
  decision_snapshots: [[28.3]],
});
openBucket('quant', 'watch');
assert.match(html, /较早的决策.*dm-hits.*CRCL/);
assert.doesNotMatch(html, /未保留逐笔记录/);
"""
    subprocess.run(["node", "-e", js], check=True)


def test_signal_delta_is_printed_once_and_tracks_price_not_sentiment():
    import subprocess

    macro = _body(RENDER.read_text(encoding="utf-8"), "renderMacro")
    js = r"""
const assert = require('node:assert/strict');
const wrap = {};
const document = { getElementById: id => id === 'macro-row' ? wrap : null };
const DATA = {macro: {
  vix: {price: 15, change_pct: -14.67, as_of: '2026-12-18'},
  spx: {price: 6300, change_pct: 0, as_of: '2026-12-18'},
}};
const safe = (obj, key) => obj[key];
const escapeHtml = String, fixed = String, macroDateNote = String, fmtPct = n => n + '%';
const renderSentimentDrill = () => {}, renderRiskBanner = () => {};
""" + macro + r"""
renderMacro();
const [vix, spx] = wrap.innerHTML.split('</tr>').slice(1);
assert.equal(vix.split('-14.67%').length, 2);
assert.match(vix, /2026-12-18.*class="neg".*class="down" style="width:100%".*偏强/);
assert.match(spx, /12-18 收盘.*width:0%/);
"""
    subprocess.run(["node", "-e", js], check=True)
