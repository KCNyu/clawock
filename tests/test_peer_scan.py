"""Behavioural tests for the shared peer scanner.

`peer_scan.collect` is the one place that decides what the 板块全景 / 同行扫描
sections are allowed to say, so its two drift guards are pinned here: a peer-map
entry that names a different company than the feed, and a delisted line still
echoing its last-ever quote.

The fetch itself is stubbed — no network, no subprocess.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


WS = Path(__file__).resolve().parents[1]
@pytest.fixture(scope="module")
def ps():
    return pytest.importorskip("clawock.market_data.peer_scan")


PORTFOLIO = {
    "portfolios": {
        "hk_stocks": {"holdings": [
            {"ticker": "00100", "shares": 100, "today_change_pct": -3.0, "prev_close": 100, "current_price": 97, "pnl_percent": -65.1},
        ]},
        "us_stocks": {"holdings": [
            {"ticker": "SOLD", "shares": 0, "today_change_pct": 1.0, "pnl_percent": 1.0},
        ]},
    }
}

PEER_MAP = {"holdings": {
    "00100": {
        "name": "MINIMAX-W",
        "theme": "HK AI 大模型",
        "listed_peers": [
            {"ticker": "02513", "region": "hk", "name": "智谱", "rel": "大模型同业"},
            {"ticker": "09999", "region": "hk", "name": "旧名字", "rel": "改过名的"},
            {"ticker": "00001", "region": "hk", "name": "退市了", "rel": "僵尸报价"},
        ],
    },
    "SOLD": {"name": "已清仓", "theme": "无", "listed_peers": [
        {"ticker": "ZZZZ", "region": "us", "name": "Whatever", "rel": "x"},
    ]},
}}

FETCHED = {
    "02513": {"price": 1175.0, "pct_1d": 8.0, "pct_5d": -31.2, "name": "智谱"},
    "09999": {"price": 10.0, "pct_1d": 1.0, "pct_5d": 2.0, "name": "完全不同的公司"},
    "00001": {"price": 86.96, "pct_1d": 0.0, "pct_5d": 5.35, "name": "退市了",
              "stale_quote": "2026-02-06 09:30:00 (163d old)"},
}


@pytest.fixture
def wired(ps, tmp_path, monkeypatch):
    """Points collect() at a synthetic peer-map and a stubbed fetch."""
    peer_map = tmp_path / "peer-map.json"
    peer_map.write_text(json.dumps(PEER_MAP, ensure_ascii=False))
    monkeypatch.setattr(ps, "WS", tmp_path)
    (tmp_path / "memory").mkdir(exist_ok=True)
    (tmp_path / "memory" / "peer-map.json").write_text(json.dumps(PEER_MAP, ensure_ascii=False))

    class FakeCompleted:
        returncode = 0
        stdout = json.dumps({"peers": FETCHED})
        stderr = ""

    monkeypatch.setattr(ps, "_run_fetch", lambda req: FakeCompleted(), raising=False)
    monkeypatch.setattr(ps, "suggest_auto_peers", lambda ticker, region, curated: [])
    return ps


def test_inactive_holdings_are_not_scanned(wired):
    scan = wired.collect(PORTFOLIO, log=lambda m: None)
    assert "00100" in scan
    assert "SOLD" not in scan, "a zero-share holding must not pull peer data"


def test_stale_peer_is_dropped_not_read_as_flat(wired):
    logged = []
    scan = wired.collect(PORTFOLIO, log=logged.append)
    tickers = [p["ticker"] for p in scan["00100"]["listed_peers"]]
    assert "00001" not in tickers
    assert any("stale" in m for m in logged)


def test_feed_name_wins_and_mismatch_is_reported(wired):
    logged = []
    scan = wired.collect(PORTFOLIO, log=logged.append)
    renamed = next(p for p in scan["00100"]["listed_peers"] if p["ticker"] == "09999")
    assert renamed["name"] == "完全不同的公司", "must not relabel with the configured name"
    assert "name_mismatch" in renamed
    assert any("name mismatch" in m for m in logged)


def test_agreeing_name_carries_no_mismatch_flag(wired):
    scan = wired.collect(PORTFOLIO, log=lambda m: None)
    zhipu = next(p for p in scan["00100"]["listed_peers"] if p["ticker"] == "02513")
    assert "name_mismatch" not in zhipu


@pytest.mark.parametrize("skill", ["hk-stock-analysis", "us-stock-analysis"])
def test_skills_only_claim_peer_scan_where_a_preflight_emits_it(skill):
    """Doc-code contract: a SKILL that says "preflight gives you X" must be true.

    The 2026-07-22 cron went red because the SKILL asked for a sector Top 5 while
    no preflight supplied the data, so the agent improvised a fetch. Telling it to
    read a `peer_scan` that a preflight does not write would recreate exactly that
    footgun in a quieter form.
    """
    import ast

    body = (WS / "skills" / skill / "SKILL.md").read_text()
    if "peer_scan" not in body:
        pytest.skip("skill does not reference peer_scan")

    def emitted_keys(path):
        """Keys of every dict literal in the module — a comment or a dead string
        mentioning peer_scan must not satisfy this test."""
        tree = ast.parse(path.read_text())
        return {k.value for node in ast.walk(tree) if isinstance(node, ast.Dict)
                for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}

    for name in ("report_preflight", "intraday_preflight"):
        path = WS / "src" / "clawock" / "harness" / f"{name}.py"
        assert "peer_scan" in emitted_keys(path), \
            f"{skill} promises peer_scan but {name} never writes that key"


def test_flat_peer_outranks_losers(wired, monkeypatch):
    """`or -999` would bury a genuinely flat peer below every loser."""
    fetched = {
        "02513": {"price": 1.0, "pct_1d": 0.0, "pct_5d": 0.0, "name": "智谱"},
        "09999": {"price": 1.0, "pct_1d": -5.0, "pct_5d": 0.0, "name": "完全不同的公司"},
        "00001": {"price": 1.0, "pct_1d": -1.0, "pct_5d": 0.0, "name": "退市了"},
    }

    class FakeCompleted:
        returncode = 0
        stdout = json.dumps({"peers": fetched})
        stderr = ""

    monkeypatch.setattr(wired, "_run_fetch", lambda req: FakeCompleted())
    scan = wired.collect(PORTFOLIO, log=lambda m: None)
    order = [p["ticker"] for p in scan["00100"]["listed_peers"]]
    assert order == ["02513", "00001", "09999"], "0.0 must sort above -1.0 and -5.0"


def test_legs_scopes_the_scan_before_fetching(wired):
    """A single-market caller must not pay the cross-market fan-out."""
    portfolio = {
        "portfolios": {
            "hk_stocks": {"holdings": [
                {"ticker": "00100", "shares": 100, "today_change_pct": -3.0, "prev_close": 100, "current_price": 97, "pnl_percent": -65.1},
            ]},
            "us_stocks": {"holdings": [
                {"ticker": "SOLD", "shares": 5, "today_change_pct": 1.0, "pnl_percent": 1.0},
            ]},
        }
    }
    both = wired.collect(portfolio, log=lambda m: None)
    assert {"00100", "SOLD"} <= set(both)
    hk_only = wired.collect(portfolio, log=lambda m: None, legs=("hk_stocks",))
    assert set(hk_only) == {"00100"}


def test_peers_are_sorted_and_divergence_is_flagged(wired):
    scan = wired.collect(PORTFOLIO, log=lambda m: None)
    entry = scan["00100"]
    pcts = [p["pct_1d"] for p in entry["listed_peers"]]
    assert pcts == sorted(pcts, reverse=True)
    # best peer +8.0 vs holding -3.0 = 11pp gap, well over the 3pp threshold
    assert entry["divergence_signal"] and "02513" in entry["divergence_signal"]
    assert entry["theme"] == "HK AI 大模型"


def test_auto_source_outage_keeps_curated_scan_byte_identical(wired, monkeypatch):
    """The auto bucket is additive: an outage cannot perturb curated fields."""
    monkeypatch.setattr(wired, "suggest_auto_peers", lambda *args: [])

    scan = wired.collect(PORTFOLIO, log=lambda m: None)
    entry = scan["00100"]
    curated = {key: value for key, value in entry.items() if key != "auto_peers"}
    expected = {
        "theme": "HK AI 大模型",
        "self_pct_1d": -3.0,
        "self_session": None,
        "region": "hk",
        "self_pnl_pct": -65.1,
        "listed_peers": [
            {"ticker": "02513", "name": "智谱", "rel": "大模型同业",
             "pct_1d": 8.0, "pct_5d": -31.2},
            {"ticker": "09999", "name": "完全不同的公司", "rel": "改过名的",
             "pct_1d": 1.0, "pct_5d": 2.0,
             "name_mismatch": "peer-map says 旧名字, feed says 完全不同的公司"},
        ],
        "private_peers": [],
        "divergence_signal": "02513 智谱 +8.0% vs self -3.0% (gap +11.0pp)",
        "key_news_keywords": [],
    }

    assert json.dumps(curated, ensure_ascii=False) == json.dumps(expected, ensure_ascii=False)
    assert entry["auto_peers"] == []


def test_unpriced_auto_peer_drops_only_auto_bucket(wired, monkeypatch):
    monkeypatch.setattr(wired, "suggest_auto_peers", lambda *args: [{
        "ticker": "AUTO", "region": "hk", "name": "自动同行", "source": "eastmoney",
    }])

    class FakeCompleted:
        returncode = 0
        stdout = json.dumps({"peers": {
            **FETCHED,
            "AUTO": {"ticker": "AUTO", "region": "hk", "error_tencent": "offline"},
        }})
        stderr = ""

    monkeypatch.setattr(wired, "_run_fetch", lambda req: FakeCompleted())
    scan = wired.collect(PORTFOLIO, log=lambda m: None)

    assert scan["00100"]["auto_peers"] == []
    assert [p["ticker"] for p in scan["00100"]["listed_peers"]] == ["02513", "09999"]


def test_auto_peers_share_pricing_batch_and_stay_labeled(wired, monkeypatch):
    requests_seen = []
    monkeypatch.setattr(wired, "suggest_auto_peers", lambda *args: [{
        "ticker": "AUTO", "region": "hk", "name": "自动同行", "source": "eastmoney",
    }])

    class FakeCompleted:
        returncode = 0
        stdout = json.dumps({"peers": {
            **FETCHED,
            "AUTO": {"price": 12.0, "pct_1d": 4.0, "pct_5d": 5.0, "name": "真实自动同行",
                     "source": "tencent"},
        }})
        stderr = ""

    def fake_fetch(request):
        requests_seen.append(request)
        return FakeCompleted()

    monkeypatch.setattr(wired, "_run_fetch", fake_fetch)
    scan = wired.collect(PORTFOLIO, log=lambda m: None)

    assert len(requests_seen) == 1
    assert requests_seen[0][-1] == {"ticker": "AUTO", "region": "hk"}
    assert scan["00100"]["auto_peers"] == [{
        "ticker": "AUTO",
        "name": "真实自动同行",
        "label": "同行业·自动",
        "source": "eastmoney",
        "quote_source": "tencent",
        "pct_1d": 4.0,
        "pct_5d": 5.0,
    }]


@pytest.mark.parametrize("previous, expected", [(18.68, 2.73), (None, None)])
def test_self_return_uses_quote_basis_and_preserves_unknown(wired, previous, expected):
    import copy
    book = copy.deepcopy(PORTFOLIO)
    h = book['portfolios']['hk_stocks']['holdings'][0]
    h.update(current_price=19.19, prev_close=previous, today_change_pct=-4.24,
             day_session_date='2026-10-16')
    row = wired.collect(book, log=lambda m: None)['00100']
    assert row['self_pct_1d'] == expected
    assert row['self_session'] == '2026-10-16'
    if expected is None:
        assert row['divergence_signal'] is None


def test_leveraged_panorama_uses_underlying_peers_in_brief_and_report(wired, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from clawock.harness import brief_render, brief_sidecars, report_preflight
    from clawock.prose_claims import ClaimRenderer

    peer_map = json.loads((WS / 'memory' / 'peer-map.json').read_text())
    (tmp_path / 'memory' / 'peer-map.json').write_text(json.dumps(peer_map))
    moves = {'RKLB': 8.21, 'SPCX': 4.5, 'BKSY': 8.95, 'ASTS': 3.19,
             'IRDM': 2.7, 'ATEX': 10.57, 'RKLX': 16.04, 'SPCH': 9.49,
             'MNTS': 100, 'SKHY': 2.0, 'MU': 3.0, '03033': 6.26, '03690': 8.21}
    requests = []

    def fetch(batch):
        requests.extend(row['ticker'] for row in batch)
        peers = {ticker: {'price': 1, 'pct_1d': moves[ticker],
                          'quote_session': '2026-11-27' if ticker != 'MNTS' else '2026-11-26'}
                 for ticker in requests if ticker in moves}
        return SimpleNamespace(returncode=0, stdout=json.dumps({'peers': peers}))

    monkeypatch.setattr(wired, '_run_fetch', fetch)
    monkeypatch.setattr(wired, 'suggest_auto_peers', lambda ticker, *_: [
        {'ticker': t, 'region': 'us'} for t in ('ATEX', 'RKLX', 'SPCH')
    ] if ticker in ('SPCX', 'RKLB') else [])
    portfolio = {'portfolios': {
        f'{market}_stocks': {'holdings': [
            {'ticker': t, 'shares': 1, 'current_price': 100 + moves.get(t, 0), 'prev_close': 100,
             'day_session_date': '2026-11-27'} for t in symbols]}
        for market, symbols in [('us', ('RKLX', 'SPCH', 'SPCX')), ('hk', ('07226', '07709'))]
    }}
    peers = wired.collect(portfolio)
    assert len(requests) == len(set(requests))
    assert not {'RKLX', 'SPCH', '07747'}.intersection(requests)
    assert [p['ticker'] for p in peers['RKLX']['listed_peers']] == ['RKLB', 'BKSY', 'ASTS']
    assert peers['SPCH']['listed_peers'][0]['ticker'] == 'SPCX'
    assert peers['07226']['listed_peers'][0]['ticker'] == '03033'
    assert peers['07709']['listed_peers'][0]['ticker'] == 'SKHY'
    assert peers['RKLX']['self_pct_1d'] == 16.04

    report = report_preflight.trim_peer_scan(peers, structured=True)
    assert [r['ticker'] for r in report['SPCH']['top_3']] == ['ATEX', 'BKSY', 'RKLB']
    assert report['SPCH']['rank'] == report['SPCX']['rank'] == 4
    assert report['SPCH']['rank_size'] == report['SPCX']['rank_size'] == 6
    assert report['RKLX']['rank'] == 3

    requests.clear()
    brief_peers = wired.collect(portfolio, preserve_divergence=True)
    assert len(requests) == len(set(requests))
    assert [p['ticker'] for p in brief_peers['SPCH']['listed_peers']] == ['RKLX', 'RKLB', 'ASTS']
    assert brief_peers['SPCH']['divergence_signal'].startswith('RKLX ')
    assert brief_peers['SPCH']['panorama']['listed_peers'][0]['ticker'] == 'SPCX'
    context = {'peer_scan': brief_peers}
    peer_rows = brief_render.peer_section({'peer_scan': {'SPCH': brief_peers['SPCH']}}, {})
    assert peer_map['holdings']['SPCH']['theme'] in peer_rows
    assert '最强同行 RKLX' not in peer_rows
    assert '最强同行 SPCX' not in peer_rows
    brief = brief_sidecars.sector_scan(context, tmp_path / 'missing', ClaimRenderer(context))
    space = next(group for group in brief['sectors'] if 'SPCH' in group['tickers_in_book'])
    assert space['tickers_in_book'] == ['SPCH', 'SPCX']
    assert [r['ticker'] for r in space['top_movers']] == ['ATEX', 'BKSY', 'RKLB', 'SPCX', 'ASTS']
    assert space['self'][0]['rank_text'] == 'SPCX 第 4/6'
