#!/usr/bin/env python3
"""Convert an anonymized broker holdings CSV export into a clawock portfolio.json.

Dependency-free starter script (Python standard library only) for onboarding an
existing HK/US brokerage export (for example Interactive Brokers, Futu, Schwab,
or Fidelity) into a fresh workspace created with `clawock init`.

Usage:
    python3 examples/cli/csv-import/import_holdings_csv.py \\
        examples/cli/csv-import/sample_holdings.csv \\
        --output my-book/portfolio.json
"""
from __future__ import annotations

import argparse
import csv
from datetime import date
import json
import math
from pathlib import Path
import sys

BOOK_META = {
    "US": {
        "key": "us_stocks",
        "currency": "USD",
        "cash_field": "cash_usd",
        "pct_digits": 4,
    },
    "HK": {
        "key": "hk_stocks",
        "currency": "HKD",
        "cash_field": "cash_hkd",
        "pct_digits": 2,
    },
}

MARKET_ALIASES = {
    "US": "US",
    "USA": "US",
    "USD": "US",
    "US_STOCKS": "US",
    "NASDAQ": "US",
    "NYSE": "US",
    "AMEX": "US",
    "ARCA": "US",
    "HK": "HK",
    "HKD": "HK",
    "HK_STOCKS": "HK",
    "HKEX": "HK",
    "SEHK": "HK",
}

HEADER_ALIASES = {
    "market": ("market", "region", "exchange", "currency", "ccy"),
    "ticker": ("ticker", "symbol", "code", "stock_code"),
    "name": ("name", "description", "security_name", "company"),
    "shares": ("shares", "quantity", "qty", "position"),
    "cost_basis": ("cost_basis", "avg_cost", "average_cost", "cost_price", "unit_cost"),
    "current_price": ("current_price", "last_price", "mark_price", "close", "market_price"),
    "prev_close": ("prev_close", "prior_close", "previous_close"),
    "session_date": ("session_date", "as_of", "quote_date", "date"),
}


def _normalize_header(raw: str) -> str:
    return raw.strip().lstrip("\ufeff").lower().replace("-", "_").replace(" ", "_")


def _resolve_columns(fieldnames: list[str] | None) -> dict[str, str]:
    if not fieldnames:
        raise ValueError("CSV file has no header row")
    by_norm = {_normalize_header(name): name for name in fieldnames if name is not None}
    resolved: dict[str, str] = {}
    for canonical, aliases in HEADER_ALIASES.items():
        for alias in aliases:
            if alias in by_norm:
                resolved[canonical] = by_norm[alias]
                break
    missing = [key for key in ("ticker", "shares", "cost_basis") if key not in resolved]
    if missing:
        raise ValueError(f"CSV header missing required column(s): {', '.join(missing)}")
    return resolved


def _parse_number(raw: str | None, *, field: str, row_num: int, required: bool = False) -> float | None:
    text = (raw or "").strip()
    if not text:
        if required:
            raise ValueError(f"row {row_num}: missing required numeric field {field!r}")
        return None
    cleaned = text.replace(",", "").lstrip("$")
    try:
        value = float(cleaned)
    except ValueError as exc:
        raise ValueError(f"row {row_num}: invalid number for {field!r}: {raw!r}") from exc
    if not math.isfinite(value):
        raise ValueError(f"row {row_num}: non-finite number for {field!r}: {raw!r}")
    return value


def _parse_iso_date(raw: str | None, *, field: str, row_num: int) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"row {row_num}: {field!r} must be YYYY-MM-DD, got {raw!r}") from exc
    return parsed.isoformat()


def _normalize_market_and_ticker(raw_market: str | None, raw_ticker: str | None, *, row_num: int) -> tuple[str, str]:
    ticker_text = (raw_ticker or "").strip().upper()
    if not ticker_text:
        raise ValueError(f"row {row_num}: missing ticker")

    market_text = (raw_market or "").strip().upper()
    market: str | None = None
    if market_text:
        market = MARKET_ALIASES.get(market_text)
        if market is None:
            raise ValueError(f"row {row_num}: unsupported market {raw_market!r} (expected US or HK)")

    if ticker_text.endswith(".HK"):
        ticker_text = ticker_text[:-3]
        market = market or "HK"
    elif ticker_text.endswith(".US"):
        ticker_text = ticker_text[:-3]
        market = market or "US"

    if market is None:
        market = "HK" if ticker_text.isdigit() else "US"

    if market == "HK" and ticker_text.isdigit():
        if len(ticker_text) > 5:
            raise ValueError(f"row {row_num}: HK numeric ticker too long: {raw_ticker!r}")
        ticker_text = ticker_text.zfill(5)

    return market, ticker_text


def _clean_quantity(value: float) -> int | float:
    rounded = round(value, 6)
    if math.isclose(rounded, round(rounded), abs_tol=1e-9):
        return int(round(rounded))
    return rounded


def convert_csv_to_portfolio(
    csv_path: Path,
    *,
    cash_usd: float = 0.0,
    cash_hkd: float = 0.0,
    as_of: str | None = None,
) -> dict:
    """Read a broker holdings CSV and return a schema-valid clawock portfolio dict."""
    for name, amount in (("cash_usd", cash_usd), ("cash_hkd", cash_hkd)):
        if not math.isfinite(amount) or amount < 0:
            raise ValueError(f"{name} must be a non-negative finite number, got {amount!r}")
    default_session = _parse_iso_date(as_of, field="--as-of", row_num=0) if as_of else None

    grouped: dict[str, dict[str, dict]] = {}
    session_dates: set[str] = set()

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        cols = _resolve_columns(reader.fieldnames)

        for row_num, row in enumerate(reader, start=2):
            if not any((v or "").strip() for v in row.values()):
                continue

            market, ticker = _normalize_market_and_ticker(
                row.get(cols["market"]) if "market" in cols else None,
                row.get(cols["ticker"]),
                row_num=row_num,
            )
            name = ((row.get(cols["name"]) or "") if "name" in cols else "").strip() or ticker
            shares = _parse_number(row.get(cols["shares"]), field="shares", row_num=row_num, required=True)
            cost_basis = _parse_number(row.get(cols["cost_basis"]), field="cost_basis", row_num=row_num, required=True)
            assert shares is not None and cost_basis is not None
            if shares <= 0:
                raise ValueError(f"row {row_num}: shares must be positive, got {shares!r}")
            if cost_basis <= 0:
                raise ValueError(f"row {row_num}: cost_basis must be positive, got {cost_basis!r}")

            current_price = (
                _parse_number(row.get(cols["current_price"]), field="current_price", row_num=row_num)
                if "current_price" in cols
                else None
            )
            if current_price is not None and current_price <= 0:
                raise ValueError(f"row {row_num}: current_price must be positive, got {current_price!r}")

            prev_close = (
                _parse_number(row.get(cols["prev_close"]), field="prev_close", row_num=row_num)
                if "prev_close" in cols
                else None
            )
            if prev_close is not None and prev_close <= 0:
                raise ValueError(f"row {row_num}: prev_close must be positive, got {prev_close!r}")

            row_session = (
                _parse_iso_date(row.get(cols["session_date"]), field="session_date", row_num=row_num)
                if "session_date" in cols
                else None
            ) or default_session

            if current_price is not None and row_session is None:
                raise ValueError(
                    f"row {row_num} ({ticker}): session_date (or --as-of) is required when current_price is provided"
                )
            if row_session:
                session_dates.add(row_session)

            bucket = grouped.setdefault(market, {})
            if ticker in bucket:
                existing = bucket[ticker]
                total_shares = existing["shares"] + shares
                existing["cost_basis"] = (
                    existing["shares"] * existing["cost_basis"] + shares * cost_basis
                ) / total_shares
                existing["shares"] = total_shares
                if current_price is not None:
                    existing["current_price"] = current_price
                if prev_close is not None:
                    existing["prev_close"] = prev_close
                if row_session is not None:
                    existing["day_session_date"] = row_session
            else:
                bucket[ticker] = {
                    "ticker": ticker,
                    "name": name,
                    "shares": shares,
                    "cost_basis": cost_basis,
                    "current_price": current_price,
                    "prev_close": prev_close,
                    "day_session_date": row_session,
                }

    if not grouped:
        raise ValueError("CSV contains no holdings rows")

    cash_by_market = {"US": round(cash_usd, 2), "HK": round(cash_hkd, 2)}
    portfolios: dict[str, dict] = {}

    for market in ("US", "HK"):
        if market not in grouped:
            continue
        meta = BOOK_META[market]
        pct_nd = meta["pct_digits"]
        holdings_out: list[dict] = []
        total_cv = 0.0
        total_cost = 0.0
        day_changes: list[tuple[str | None, float | None]] = []

        for raw_item in grouped[market].values():
            sh = _clean_quantity(raw_item["shares"])
            cb = round(raw_item["cost_basis"], 4)
            cp = raw_item["current_price"]
            pc = raw_item["prev_close"]
            sess = raw_item["day_session_date"]

            entry: dict = {
                "ticker": raw_item["ticker"],
                "name": raw_item["name"],
                "shares": sh,
                "cost_basis": cb,
                "trades": [],
            }
            cost = sh * cb
            total_cost += cost

            if cp is None:
                total_cv += cost
                entry["pnl_abs"] = 0.0
                entry["pnl_percent"] = 0.0
                entry["today_change"] = None
                entry["today_change_pct"] = None
                day_changes.append((sess, None))
            else:
                cv = round(sh * cp, 2)
                pnl_abs = round(sh * (cp - cb), 2)
                pnl_pct = round((cp - cb) / cb * 100.0, pct_nd)
                total_cv += cv
                entry["current_price"] = cp
                entry["current_value"] = cv
                entry["pnl_abs"] = pnl_abs
                entry["pnl_percent"] = pnl_pct
                entry["day_session_date"] = sess
                if pc is not None:
                    tc = round(sh * (cp - pc), 2)
                    tc_pct = round((cp - pc) / pc * 100.0, pct_nd)
                    entry["prev_close"] = pc
                    entry["today_change"] = tc
                    entry["today_change_pct"] = tc_pct
                    day_changes.append((sess, tc))
                else:
                    entry["today_change"] = None
                    entry["today_change_pct"] = None
                    day_changes.append((sess, None))

            holdings_out.append(entry)

        total_cv = round(total_cv, 2)
        total_cost = round(total_cost, 2)
        total_pnl = round(total_cv - total_cost, 2)
        total_pnl_pct = round(total_pnl / total_cost * 100.0, pct_nd) if total_cost else 0

        latest_session = max((s for s, _ in day_changes if s), default=None)
        quoted_sessions = {
            h["day_session_date"]
            for h in holdings_out
            if "current_price" in h and h.get("day_session_date")
        }
        if len(quoted_sessions) > 1:
            raise ValueError(
                f"{market} quoted holdings span multiple session_date values: {sorted(quoted_sessions)}"
            )
        measured_today = [amt for s, amt in day_changes if s == latest_session and amt is not None]
        today_total = round(sum(measured_today), 2) if measured_today else None

        portfolios[meta["key"]] = {
            "currency": meta["currency"],
            meta["cash_field"]: cash_by_market[market],
            "realized_pnl": 0.0,
            "realized_note": "",
            "total_current_value": total_cv,
            "total_cost": total_cost,
            "total_pnl": total_pnl,
            "total_pnl_percent": total_pnl_pct,
            "today_total_change": today_total,
            "holdings": holdings_out,
        }

    stamp = default_session or (max(session_dates) if session_dates else date.today().isoformat())
    return {
        "last_updated": stamp,
        "portfolios": portfolios,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Convert a broker holdings CSV export into a clawock portfolio.json."
    )
    parser.add_argument("csv_path", type=Path, help="Input broker holdings CSV file")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("portfolio.json"),
        help="Destination portfolio.json path (use '-' for stdout; default: portfolio.json)",
    )
    parser.add_argument("--cash-usd", type=float, default=0.0, help="Starting US cash balance in USD")
    parser.add_argument("--cash-hkd", type=float, default=0.0, help="Starting HK cash balance in HKD")
    parser.add_argument(
        "--as-of",
        default=None,
        help="Default YYYY-MM-DD quote session date when current_price is supplied without a per-row session_date",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        document = convert_csv_to_portfolio(
            args.csv_path,
            cash_usd=args.cash_usd,
            cash_hkd=args.cash_hkd,
            as_of=args.as_of,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    rendered = json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if str(args.output) == "-":
        sys.stdout.write(rendered)
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
