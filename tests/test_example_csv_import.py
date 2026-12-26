"""Tests for the broker CSV-to-portfolio.json starter script (#4500)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from clawock.portfolio import integrity, reconcile

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples" / "cli" / "csv-import" / "import_holdings_csv.py"
FIXTURE_CSV = ROOT / "examples" / "cli" / "csv-import" / "sample_holdings.csv"
DERIVATIONS = ROOT / "config" / "portfolio-derivations.json"


def _isolated_workspace(tmp_path: Path) -> Path:
    cfg = tmp_path / "config"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "portfolio-derivations.json").write_bytes(DERIVATIONS.read_bytes())
    (tmp_path / "assets" / "data").mkdir(parents=True, exist_ok=True)
    return tmp_path


def _run_importer(csv_path: Path, output_path: Path, *extra: str) -> subprocess.CompletedProcess:
    # Run without PYTHONPATH to verify the script depends only on Python stdlib.
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(csv_path), "--output", str(output_path), *extra],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_fixture_csv_generates_reconcilable_schema_valid_portfolio(tmp_path, monkeypatch, capsys):
    workspace = _isolated_workspace(tmp_path)
    out = workspace / "portfolio.json"

    proc = _run_importer(FIXTURE_CSV, out, "--cash-usd", "2500.5", "--cash-hkd", "12000")
    assert proc.returncode == 0, proc.stderr
    assert out.is_file()

    doc = json.loads(out.read_text(encoding="utf-8"))
    integrity.validate_book_schema(doc)

    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(workspace))
    report = integrity.require_publishable_book(doc, workspace=workspace)
    assert report["ok"] is True
    assert report["error_count"] == 0

    assert reconcile.main(["--path", str(out), "--dry-run"]) == 0
    dry_out = capsys.readouterr().out
    assert "all derived fields already consistent" in dry_out

    assert reconcile.main(["--path", str(out)]) == 0
    reconciled = json.loads(out.read_text(encoding="utf-8"))
    assert set(reconciled["portfolios"]) == {"us_stocks", "hk_stocks"}
    assert reconciled["portfolios"]["us_stocks"]["currency"] == "USD"
    assert reconciled["portfolios"]["us_stocks"]["cash_usd"] == 2500.5
    assert reconciled["portfolios"]["hk_stocks"]["currency"] == "HKD"
    assert reconciled["portfolios"]["hk_stocks"]["cash_hkd"] == 12000.0
    assert [h["ticker"] for h in reconciled["portfolios"]["hk_stocks"]["holdings"]] == ["00700", "09988"]


def test_cost_only_csv_and_broker_aliases_merge_lots_and_reconcile(tmp_path, monkeypatch):
    workspace = _isolated_workspace(tmp_path)
    csv_file = tmp_path / "broker_export.csv"
    csv_file.write_text(
        "Exchange,Symbol,Description,Qty,Average Cost\n"
        "NASDAQ,aapl,Apple Inc.,10,150.00\n"
        "NYSE,AAPL,Apple Inc.,10,170.00\n"
        "HKEX,700.HK,Tencent Holdings,100,320.00\n",
        encoding="utf-8",
    )
    out = workspace / "portfolio.json"

    proc = _run_importer(csv_file, out)
    assert proc.returncode == 0, proc.stderr

    doc = json.loads(out.read_text(encoding="utf-8"))
    integrity.validate_book_schema(doc)
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(workspace))
    report = integrity.require_publishable_book(doc, workspace=workspace)
    assert report["ok"] is True
    assert reconcile.main(["--path", str(out)]) == 0

    us_row = doc["portfolios"]["us_stocks"]["holdings"][0]
    assert us_row["ticker"] == "AAPL"
    assert us_row["shares"] == 20
    assert us_row["cost_basis"] == 160.0
    assert doc["portfolios"]["hk_stocks"]["holdings"][0]["ticker"] == "00700"


@pytest.mark.parametrize(
    "csv_body, expected_error",
    [
        ("market,ticker,shares,cost_basis\nUS,AAPL,-5,100\n", "shares must be positive"),
        ("market,ticker,shares,cost_basis\nUS,AAPL,5,0\n", "cost_basis must be positive"),
        ("market,ticker,shares,cost_basis\nUS,AAPL,nan,100\n", "non-finite"),
        ("market,ticker,shares,cost_basis\nJP,7203,10,100\n", "unsupported market"),
        (
            "market,ticker,shares,cost_basis,current_price\nUS,AAPL,5,100,110\n",
            "session_date",
        ),
        (
            "market,ticker,shares,cost_basis,current_price,session_date\n"
            "US,AAPL,5,100,110,2026-12-23\n"
            "US,MSFT,5,200,210,2026-12-24\n",
            "multiple session_date",
        ),
    ],
)
def test_invalid_rows_exit_nonzero_without_writing_output(tmp_path, csv_body, expected_error):
    csv_file = tmp_path / "bad.csv"
    csv_file.write_text(csv_body, encoding="utf-8")
    out = tmp_path / "portfolio.json"

    proc = _run_importer(csv_file, out)
    assert proc.returncode != 0
    assert expected_error in proc.stderr
    assert not out.exists()
