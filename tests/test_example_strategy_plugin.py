"""Tests for the minimal external strategy plugin example (#4501)."""
from __future__ import annotations

import importlib
import json
import math
from pathlib import Path
import random

import pytest

from clawock.costs import CostModel
from clawock.plugin_host import declarations, live
from clawock.plugin_host.kernel import ACTIVE, Kernel
from clawock.strategies import registry
from clawock.strategy_lab import boundaries, lab, ledger
from clawock.strategy_lab.plugins import registered_costs, walkforward

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = ROOT / "examples" / "strategy-plugin"
EXAMPLE_CONFIG = PLUGIN_DIR / "strategy-plugins.example.json"


class _SyntheticTape:
    """Deterministic in-memory bars service for fast boundary tests."""

    def __init__(self, *, persistence: float, sessions: int = 160, tickers: int = 10, seed: int = 11):
        rnd = random.Random(seed)
        self._series: dict[str, list[dict]] = {}
        self._digest = f"example-tape-{persistence}-{sessions}-{tickers}-{seed}"
        for idx in range(tickers):
            close, drift, rows = 100.0, 0.0, []
            for day in range(sessions):
                drift = persistence * drift + rnd.gauss(0, 0.02)
                close *= 1.0 + drift
                rows.append({"date": f"d{day:04d}", "close": close})
            self._series[f"T{idx:02d}"] = rows

    def tickers(self):
        return sorted(self._series)

    def series(self, ticker):
        return self._series[ticker]

    def leg(self, ticker):
        return "US"

    def describe(self):
        return {
            "source": "synthetic",
            "adjustment": "qfq",
            "corporate_actions_adjusted": True,
            "digest": self._digest,
        }


def _load_example_plugin(monkeypatch):
    monkeypatch.syspath_prepend(str(PLUGIN_DIR))
    importlib.invalidate_caches()
    return importlib.import_module("ma_crossover")


def test_example_plugin_declaration_and_cli_list_sources(monkeypatch, capsys):
    module = _load_example_plugin(monkeypatch)
    declaration = declarations.of(module)
    assert declaration is not None
    assert declaration["id"] == "ma-crossover"
    assert declaration["family"] == "strategy"
    assert declaration["missing"]["policy"] == "null"
    assert declaration["missing"]["serves_stale"] is False

    assert lab.main(["--config", str(EXAMPLE_CONFIG), "list"]) == 0
    list_out = capsys.readouterr().out
    assert "ma-crossover: active" in list_out
    assert "strategy ma-crossover:" in list_out

    assert lab.main(["--config", str(EXAMPLE_CONFIG), "sources", "--json"]) == 0
    sources_payload = json.loads(capsys.readouterr().out)
    assert "ma-crossover" in sources_payload
    assert sources_payload["ma-crossover"]["missing"]["serves_stale"] is False


def test_example_plugin_scoring_missing_data_and_config_validation(monkeypatch):
    module = _load_example_plugin(monkeypatch)
    kernel = Kernel()
    kernel.plugin(registry)
    fiber = kernel.plugin(module, {})
    assert fiber.state == ACTIVE

    spec = kernel.get("strategies").get("ma-crossover")
    params = {"fast_window": 3, "slow_window": 6, "direction": "momentum"}

    # Missing/short/corrupt history must yield None rather than stale values.
    short_bars = [{"close": 100.0 + i} for i in range(5)]
    assert spec.score(short_bars, params) is None
    assert spec.score(short_bars + [{"close": None}], params) is None
    assert spec.score(short_bars + [{"close": float("nan")}], params) is None
    assert spec.score(short_bars + [{"close": 0.0}], params) is None
    assert spec.score(short_bars + [{"close": -5.0}], params) is None

    rising = [{"close": float(c)} for c in (100, 100, 100, 110, 110, 110)]
    mom = spec.score(rising, params)
    rev = spec.score(rising, {**params, "direction": "reversion"})
    expected = ((110.0 / 105.0) - 1.0) * 100.0
    assert mom is not None and math.isclose(mom, expected, rel_tol=1e-9)
    assert rev is not None and math.isclose(rev, -expected, rel_tol=1e-9)

    fiber.dispose()
    assert kernel.get("strategies").names() == []

    # Invalid window relationship and out-of-space registered params are refused.
    with pytest.raises(ValueError, match="strictly less"):
        kernel.plugin(module, {"params": {"fast_window": 20, "slow_window": 20}})
    with pytest.raises(ValueError, match="must be a point of space"):
        kernel.plugin(module, {"params": {"fast_window": 7, "slow_window": 20}})
    assert kernel.get("strategies").names() == []


def test_example_plugin_respects_settlement_and_ledger_boundaries(tmp_path, monkeypatch):
    module = _load_example_plugin(monkeypatch)
    monkeypatch.setattr(ledger, "ledger_path", lambda: tmp_path / "ledger.jsonl")
    monkeypatch.setattr(ledger, "registrations_path", lambda: tmp_path / "registrations.jsonl")
    monkeypatch.setattr(ledger, "row_edits_path", lambda: tmp_path / "row-edits.jsonl")

    portfolio_file = tmp_path / "portfolio.json"
    portfolio_file.write_text('{"portfolios": {"us_stocks": {"holdings": []}}}\n', encoding="utf-8")
    portfolio_before = portfolio_file.read_bytes()
    config_file = ROOT / "config" / "strategy-plugins.json"
    config_before = config_file.read_bytes()

    closes = [100.0 + (i * 5) % 11 for i in range(60)]
    live_rsi_before = live.service("factors").rsi(closes, 14)

    costs = registered_costs.Costs(CostModel(assumed_commission_bps={"us": 0.0}, spread_source="off"))
    tape = _SyntheticTape(persistence=0.5)

    kernel = Kernel()
    kernel.plugin(registry)
    kernel.plugin(module, {"params": {"fast_window": 5, "slow_window": 20, "direction": "reversion"},
                           "space": {"fast_window": [5], "slow_window": [20],
                                     "direction": ["momentum", "reversion"]}})
    kernel.plugin(
        type("BarsProvider", (), {"name": "bars-provider", "inject": (), "apply": staticmethod(lambda ctx, cfg: ctx.provide("bars", tape))}),
    )
    kernel.plugin(
        type("CostsProvider", (), {"name": "costs-provider", "inject": (), "apply": staticmethod(lambda ctx, cfg: ctx.provide("costs", costs))}),
    )
    kernel.plugin(walkforward, {"bootstrap_samples": 100})

    try:
        assert lab.record(kernel) == 0
        rows = ledger.load()
        assert len(rows) == 1
        assert rows[0]["strategy"] == "ma-crossover"
        assert rows[0]["live_permission"] is False
        assert boundaries.verify(rows, ledger.registrations(), ledger.row_edits()) == []

        # Forging live permission is always rejected by the ledger boundary.
        forged = dict(rows[0], live_permission=True)
        with pytest.raises(boundaries.BoundaryError, match="live_permission"):
            boundaries.check_proposal(forged)
    finally:
        kernel.dispose()

    # Portfolio, shipped strategy-plugins config, and live services remain untouched.
    assert portfolio_file.read_bytes() == portfolio_before
    assert config_file.read_bytes() == config_before
    assert live.service("factors").rsi(closes, 14) == live_rsi_before
