"""Book commands can be called for a second desk in the same Python process."""
import json

from clawock.market_data import benchmarks, calendar
from clawock.portfolio import cash, integrity, realized


def test_book_commands_resolve_the_selected_workspace_at_call_time(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAWOCK_DATA_DIR", raising=False)
    monkeypatch.setattr(benchmarks, "load_api_keys", lambda: {})
    monkeypatch.setattr(benchmarks, "fetch_polygon_daily", lambda *_: [])
    monkeypatch.setattr(benchmarks, "fetch_tencent_hk_daily", lambda *_: [])
    monkeypatch.setattr(calendar, "build_catalysts", lambda days: {"days": days})
    before = tmp_path / "before"
    after = tmp_path / "after"

    for desk, baseline in ((before, 100), (after, 200)):
        sidecars = desk / "assets/data"
        sidecars.mkdir(parents=True)
        (desk / "portfolio.json").write_text(json.dumps({
            "gold_dca": {"principal_invested": -baseline, "units_held": 1},
            "portfolios": {"us_stocks": {
                "currency": "USD", "cash_usd": 0,
                "cash_reconciled": baseline, "cash_reconciled_date": "2026-01-01",
                "holdings": [],
            }},
        }))
        (sidecars / "benchmark.json").write_text(json.dumps({
            "series": {"SPY": [{"date": "2026-01-02", "close": baseline}]},
        }))

    for desk, baseline in ((before, 100), (after, 200)):
        monkeypatch.setenv("CLAWOCK_WORKSPACE", str(desk))
        findings = integrity.check()["findings"]
        gold = next(row for row in findings if row["code"] == "GOLD_RECON")
        assert str(-baseline) in gold["msg"]
        assert cash.recompute()[0][3] == baseline
        assert realized.main([]) == 0
        book = json.loads((desk / "portfolio.json").read_text())["portfolios"]["us_stocks"]
        assert book["cash_usd"] == baseline and book["realized_pnl"] == 0
        assert benchmarks.main([]) == 0
        benchmark = json.loads((desk / "assets/data/benchmark.json").read_text())
        assert benchmark["series"]["SPY"][0]["close"] == baseline
        assert calendar.main(["--json", "--days", str(baseline)]) == 0

    assert json.loads((before / "assets/data/catalysts.json").read_text()) == {"days": 100}
    assert json.loads((after / "assets/data/catalysts.json").read_text()) == {"days": 200}
