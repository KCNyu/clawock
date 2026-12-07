"""Watch Levels resolve a plan's free-form keys against the book — in the right unit.

`computeWatchRows` lives in both dashboard bundles (Hero strip and the Plan
card). Its book/derisk branch read every such key as a percent threshold, so
the 2026-09-17 plan's `book_force_derisk_usd: -300` — a USD P&L line — rendered
as "目标 -300.0% · 现 -21.0% · +279.0pp" (#1531). The inverse, a `_pct` key read
as an amount (-22042%), was fixed on 2026-05-31 and must stay fixed.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from clawock.publish import dashboard

ROOT = Path(__file__).resolve().parents[1]
BUNDLES = ("dashboard.hero.js", "dashboard.render.js")
TOTALS = {
    "us": {"pnl_usd": -929.62, "pnl_pct": -20.9544},
    "hk": {"pnl_hkd": -48648.44, "pnl_pct": -44.19},
}


def test_large_plan_summary_retains_watch_levels_for_both_page_surfaces(tmp_path, monkeypatch):
    memory = tmp_path / 'memory'
    memory.mkdir()
    levels = {'book_force_derisk_usd': -300}
    (memory / '2026-09-28-plan.json').write_text(json.dumps({
        'date': '2026-09-28', 'summary': 'x' * 200,
        'watch_levels': levels, 'decisions': [],
    }))
    monkeypatch.setattr(dashboard, 'WS_ROOT', tmp_path)
    monkeypatch.setattr(dashboard, 'MAX_PLAN_BYTES', 100)
    plan = dashboard.load_plans()[0]['plan']
    assert plan['truncated'] is True
    assert plan['watch_levels'] == levels


def _watch_rows(bundle, levels, holdings=()):
    source = (ROOT / "site" / "assets" / "js" / bundle).read_text(encoding="utf-8")
    fn = re.search(r"^  function computeWatchRows\(\) \{.*?^  \}$", source,
                   re.MULTILINE | re.DOTALL).group(0)
    core = (ROOT / "site/assets/js/dashboard.core.js").read_text(encoding="utf-8")
    amount_fn = re.search(r"^  function watchLevelAmountCurrency\(key\) \{.*?^  \}$", core,
                          re.MULTILINE | re.DOTALL).group(0)
    data = {"recent_plans": [{"date": "2026-09-17", "plan": {"watch_levels": levels}}],
            "totals": TOTALS, "indices": {key: {"price": 3758} for key in ("HSTECH", "HSI", "SPX", "NDX")}, "watch_holdings": list(holdings)}
    script = (
        "const DATA = " + json.dumps(data) + ";\n"
        "const safe = (o, ...ks) => ks.reduce((v, k) => v == null ? undefined : v[k], o);\n"
        "const flatHoldings = () => DATA.watch_holdings;\n"
        + amount_fn + "\n" + fn + "\nprocess.stdout.write(JSON.stringify(computeWatchRows().rows));\n"
    )
    out = subprocess.run([shutil.which("node"), "-e", script], check=True,
                         capture_output=True, text=True).stdout
    return {row["who"] + "/" + str(row["val"]): row for row in json.loads(out)}


def _ordered_rows(bundle, levels, holdings=()):
    return list(_watch_rows(bundle, levels, holdings).values())


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required to run the bundle")
@pytest.mark.parametrize("bundle", BUNDLES)
def test_book_amount_and_percent_guards_keep_their_units(bundle):
    rows = _watch_rows(bundle, {
        "book_force_derisk_usd": -300,
        "book_force_derisk_hkd": -50000,
        "book_force_derisk_us_pct": -25,
    })

    usd = rows["账面 US/-300"]
    assert (usd["isPct"], usd["ccy"], usd["cur"]) == (False, "USD", -929.62)
    assert usd["label"] == "强制减仓"
    hkd = rows["账面 HK/-50000"]
    assert (hkd["isPct"], hkd["ccy"], hkd["cur"]) == (False, "HKD", -48648.44)

    pct = rows["账面 US/-25"]
    assert (pct["isPct"], pct["ccy"], pct["cur"]) == (True, "%", -20.9544)
    assert pct["dist"] == pytest.approx(4.0456)


SPCH = {"ticker": "SPCH", "region": "us", "current_price": 9.61, "pnl_percent": -20.32}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required to run the bundle")
@pytest.mark.parametrize("bundle", BUNDLES)
def test_a_holding_percent_key_is_not_read_as_a_price(bundle):
    # spch_breakdown_pct: -4 rendered as "$-4.00 · 现 $9.61 · +340.2%" (#2196).
    # The key does not say what the -4% is measured from, so no distance.
    rows = _watch_rows(bundle, {"spch_breakdown_pct": -4, "spch_stop": 9}, [SPCH])
    pct = rows["SPCH/-4"]
    assert (pct["isPct"], pct["ccy"], pct["cur"], pct["dist"]) == (True, "%", None, None)
    assert pct["label"] == "破位"
    price = rows["SPCH/9"]
    assert (price["isPct"], price["ccy"], price["cur"]) == (False, "USD", 9.61)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required to run the bundle")
@pytest.mark.parametrize("bundle", BUNDLES)
def test_a_crossed_guard_is_fired_and_sorts_first_however_far_past(bundle):
    # book_force_derisk_usd: -300 against a -$929.62 book was the faintest row
    # on the card because only |distance| decided urgency (#2195).
    rows = _ordered_rows(bundle, {
        "spch_5d_ma_reclaim": 9.55,   # above the level: an upside trigger that fired
        "spch_stop": 9.5,             # above a stop: not fired, 1.2% away
        "book_force_derisk_usd": -300,
    }, [SPCH])
    assert [(r["who"], r["fired"], r["side"]) for r in rows] == [
        ("账面 US", True, "below"),
        ("SPCH", True, "above"),
        ("SPCH", False, "below"),
    ]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required to run the bundle")
@pytest.mark.parametrize("bundle", BUNDLES)
def test_an_unheld_subject_is_named_once_and_its_words_translated(bundle):
    # 「RKLB | rklb ma200 reclaim」: the who column fell back to the first token
    # and the label repeated it with the rest of the raw key (#2211).
    rows = _ordered_rows(bundle, {"rklb_ma200_reclaim": 81.19,
                                  "us_10y_yield_alert": 5.24,
                                  "hstech_breakdown": 4246})
    labels = {(r["who"], r["label"]) for r in rows}
    assert labels == {("RKLB", "200日线 收复"), ("US", "10年 收益率 预警"), ("恒科", "破位")}


@pytest.mark.parametrize("bundle", BUNDLES)
def test_market_prefix_resolves_the_actual_holding_token(bundle):
    rows = _ordered_rows(bundle, {"hk_07226_breakdown": 2.516, "hk_00100_trim_trigger": 225}, [
        {"ticker": "07226", "current_price": 2.646, "region": "hk"},
        {"ticker": "00100", "current_price": 213, "region": "hk"},
    ])
    by_name = {r["who"]: r for r in rows}
    assert set(by_name) == {"07226", "00100"}
    assert by_name["07226"]["cur"] == 2.646
    assert by_name["07226"]["dist"] == pytest.approx(5.16693, abs=.00001)
    assert by_name["00100"]["cur"] == 213
    assert by_name["00100"]["dist"] == pytest.approx(-5.33333, abs=.00001)
    assert all(r["ccy"] == "HKD" for r in rows)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required to run the bundle")
@pytest.mark.parametrize("bundle", BUNDLES)
def test_close_and_a_zscore_window_are_named_not_echoed(bundle):
    """#3448: both bundles print the raw token when the word table is missing."""
    rows = _ordered_rows(bundle, {"hstech_close": 3931.93, "rklb_zscore20": 1.78}, [
        {"ticker": "RKLB", "current_price": 72.1, "region": "us"},
    ])
    labels = {r["who"]: r["label"] for r in rows}
    assert labels["恒科"] == "收盘"
    assert labels["RKLB"] == "20日 z 值"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required to run the bundle")
def test_reddit_source_states_are_named_on_both_signals_surfaces():
    """#3446: `throttled` is a measured source state, not a quiet feed."""
    source = (ROOT / "site" / "assets" / "js" / "dashboard.render.js").read_text(encoding="utf-8")
    fn = re.search(r"^  function redditSourceNote\(status\) \{.*?^  \}$", source,
                   re.MULTILINE | re.DOTALL).group(0)
    script = fn + "\nprocess.stdout.write(JSON.stringify(['failed','throttled','not_attempted',''].map(redditSourceNote)));\n"
    out = subprocess.run([shutil.which("node"), "-e", script], check=True,
                         capture_output=True, text=True).stdout
    assert json.loads(out) == ["源失败", "源限流", "未尝试", ""]
    assert source.count("redditSourceNote(") >= 3, (
        "the macro cell and the per-ticker row must both name the state")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required to run the bundle")
@pytest.mark.parametrize("bundle", BUNDLES)
def test_a_level_an_order_of_magnitude_off_is_not_compared(bundle):
    """#3495: `spch_prior_20d_low` is SPCX's 120.39, not a SPCH ETF price.

    The same 10x scale rule as brief_postflight's WATCH_LEVEL_MAX_RATIO: the
    target still prints, but the card must not invent 「现 $7.84 · −93.5%」.
    """
    spch = {"ticker": "SPCH", "region": "us", "current_price": 7.84}
    spcx = {"ticker": "SPCX", "region": "us", "current_price": 139.11}
    rows = _watch_rows(bundle, {"spch_prior_20d_low": 120.39}, [spch])
    assert (rows["SPCH/120.39"]["cur"], rows["SPCH/120.39"]["dist"]) == (None, None)
    rows = _watch_rows(bundle, {"spcx_prior_20d_low": 120.39}, [spcx])
    assert rows["SPCX/120.39"]["cur"] == 139.11
    assert rows["SPCX/120.39"]["dist"] == pytest.approx(15.5495, abs=.001)


@pytest.mark.parametrize('bundle', BUNDLES)
def test_unique_holding_name_resolves_watch_level_and_keeps_null_unknown(bundle):
    holding = {'ticker': '00100', 'name': 'MINIMAX-W', 'region': 'hk', 'current_price': 152.4}
    rows = _watch_rows(bundle, {'minimax_trigger': 182}, [holding])
    row = rows['MINIMAX/182']
    assert row['cur'] == 152.4 and row['dist'] is not None
    holding['current_price'] = None
    row = _watch_rows(bundle, {'minimax_trigger': 182}, [holding])['MINIMAX/182']
    assert row['cur'] is None and row['dist'] is None


@pytest.mark.skipif(shutil.which('node') is None, reason='node required')
@pytest.mark.parametrize('bundle', BUNDLES)
@pytest.mark.parametrize('index', ['hstech', 'hsi', 'spx', 'ndx'])
def test_index_percent_threshold_never_uses_index_price(bundle, index):
    rows = _ordered_rows(bundle, {f'{index}_07226_rearm_pnl_pct': -57.8,
                                  f'{index}_derisk_pct': -12, f'{index}_derisk_close': 3758})
    pct = next(r for r in rows if r['val'] == -57.8)
    assert (pct['isPct'], pct['ccy'], pct['cur'], pct['dist']) == (True, '%', None, None)
    derisk = next(r for r in rows if r['val'] == -12)
    assert (derisk['isPct'], derisk['cur'], derisk['dist']) == (True, None, None)
    price = next(r for r in rows if r['val'] == 3758)
    assert (price['isPct'], price['cur'], price['dist']) == (False, 3758, 0)


@pytest.mark.parametrize('bundle', BUNDLES)
def test_swap_cap_uses_currency_without_a_quote_comparison(bundle):
    rklb = {'ticker': 'RKLB', 'region': 'us', 'current_price': 43.89}
    rows = _watch_rows(bundle, {'rklb_swap_cap_usd': 182.7, 'rklb_20d_low_usd': 43}, [rklb])
    amount, price = rows['RKLB/182.7'], rows['RKLB/43']
    assert (amount['label'], amount['ccy'], amount['cur'], amount['dist']) == ('换仓 额度', 'USD', None, None)
    assert price['cur'] == 43.89 and price['dist'] is not None


@pytest.mark.skipif(shutil.which('node') is None, reason='node required')
@pytest.mark.parametrize('bundle', BUNDLES)
def test_trim_trigger_keeps_trim_label_and_fires_above_trigger_price(bundle):
    holdings = [
        {'ticker': 'SPCH', 'region': 'us', 'current_price': 6.85, 'name': 'SPCH'},
        {'ticker': '00100', 'region': 'hk', 'current_price': 155.4, 'name': 'MINIMAX-W'},
    ]
    rows = _ordered_rows(bundle, {
        'hstech_breakdown': 3367,
        'spch_trim_trigger': 7.72,
        'minimax_trim_trigger': 111.3,
    }, holdings)
    by_who = {r['who']: r for r in rows}
    assert by_who['MINIMAX']['label'] == '减仓触发'
    assert by_who['MINIMAX']['fired'] is True and by_who['MINIMAX']['side'] == 'above'
    assert by_who['SPCH']['label'] == '减仓触发'
    assert by_who['SPCH']['fired'] is False and by_who['SPCH']['side'] == 'above'
    # Crossed trim trigger sorts to the top ahead of unfired closer levels.
    assert rows[0]['who'] == 'MINIMAX'
