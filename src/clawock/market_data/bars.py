#!/usr/bin/env python3
"""
market_data/bars.py — the canonical daily OHLC store the decision ledger settles against.

Why this exists
---------------
Trigger verdicts and T+1 marks used to come from `memory/snapshots/{date}.json`. That
file is a *portfolio* snapshot written by whichever cron ran, so its prices carry the
vintage of the fetch, not of a trading session:

  * `current_price` for 00100 across 15 snapshots was the previous close 7 times, that
    day's close 3 times, and an intraday print 5 times;
  * `day_high` / `day_low` are carried forward for live positions — 00100 showed the
    identical (738.0, 744.5, 731.0) on 05-20, 05-21, 05-22 and 05-25 while its real
    ranges those days were nothing alike.

Settling against that invented triggers that never fired (07226 05-27 read a stored
high of 4.192 vs a real 3.96) and dropped ones that did (00100 05-18 read 744.5 vs a
real 827.5, discarding a winner).

Contract
--------
* **Raw, never adjusted** (`fqt=0`): a trigger price is a historical nominal price. An
  adjusted series would silently re-price every past condition.
* **Session-dated**: `date` is the exchange session, not the fetching host's HKT day.
* **Completed sessions only**: today is never written — the session must have closed.
* **Immutable**: an existing bar is never silently overwritten. A changed value is a
  provider revision and needs `--repair`, which records the old value and a reason.
* **Fixed symbol manifest**: symbols are pinned, never guessed at fetch time. US tickers
  need their exchange suffix or Tencent silently returns a *single* bar instead of the
  series — `usSOXL` gives 1 row, `usSOXL.AM` gives 51. Guessing `.OQ` for SOXL/ROBN
  (both `.AM`) looks like "no data" rather than an error. Suffixes below were taken
  from Tencent's own `qt` self-report, not from a heuristic.
* **Tencent is canonical, by necessity not preference**: `push2his.eastmoney.com` is
  IP-blocked from this host — it answers the first probe (a brief allow window that
  reads as success) and then returns nothing, which is exactly how it fooled an
  earlier attempt here. `qt.gtimg.cn` / `web.ifzq.gtimg.cn` are the reachable ones.
  Where both answered, they agreed exactly on 00100 (05-18 high 827.5, 05-21 high
  755.0, 05-22 close 768.5), which is what re-opened the stale-range bug.

Usage
  clawock daily-bars --backfill            # fill every manifest symbol from START_DATE
  clawock daily-bars                       # incremental: append newly closed sessions
  clawock daily-bars --ticker 00100        # one symbol
  clawock daily-bars --repair --ticker X   # allow overwriting with an audit record
"""
from __future__ import annotations

import argparse
import json
import os
from functools import wraps
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from clawock.paths import bars_dir
from clawock.market_data import integrity as bar_checks
from clawock.instruments import canonical_bar_manifest
from clawock.safe_io import jsonl_line, safe_write_text, temp_dir_lock
from clawock.sessions import ET, HKT
from clawock.workspace import workspace_root

BARS_DIR: Path | None = None
# Decisions start 2026-05-17, so settlement alone would only need a margin before
# that. The floor is earlier because the Decision Mind trace view settles *fills*,
# and the fill log in portfolio.json goes back to 2025-12-23 — with the old
# 2026-05-01 floor, 51 of 100 fills had no canonical close to mark against and the
# panel fell back to snapshot `current_price`, the very field this store exists to
# replace. One month of margin below the oldest fill gives those a T-n context too.
START_DATE = "2025-12-01"
SCHEMA_VERSION = 1

# Pinned identities now come from config/instruments.json. `tencent` remains
# canonical and `em` remains the best-effort cross-audit source. The registry is
# the one reviewed location for load-bearing .OQ/.N/.AM suffixes, retirement
# declarations and display names.
MANIFEST: dict[str, dict] = canonical_bar_manifest()


def bar_directory() -> Path:
    return BARS_DIR if BARS_DIR is not None else bars_dir()


def bars_path(ticker: str) -> Path:
    return bar_directory() / f"{ticker}.json"


def load_bars(ticker: str) -> dict:
    p = bars_path(ticker)
    if not p.exists():
        m = MANIFEST.get(ticker, {})
        return {"schema_version": SCHEMA_VERSION, "ticker": ticker, "leg": m.get("leg"),
                "tencent": m.get("tencent"), "em_audit_secid": m.get("em"),
                "adjustment": "raw", "source": "tencent",
                "retired": bool(m.get("retired", False)), "bars": {}}
    return json.loads(p.read_text())


def _require_valid_sessions(ticker, rows):
    for day in rows:
        if not bar_checks.valid_bar_date(day):
            raise ValueError(f"invalid canonical bar session for {ticker}: {day!r}")


def write_bars(ticker: str, doc: dict) -> None:
    _require_valid_sessions(ticker, doc["bars"])
    path = bars_path(ticker)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc["bars"] = dict(sorted(doc["bars"].items()))
    # The entire settlement history must survive an interrupted update.
    safe_write_text(str(path), json.dumps(doc, indent=1, ensure_ascii=False, allow_nan=False) + "\n")


def _serialize_bar_update(update):
    @wraps(update)
    def locked(ticker, *args, **kwargs):
        with temp_dir_lock(bars_path(ticker).resolve(), "dailybars"):
            return update(ticker, *args, **kwargs)
    return locked


@_serialize_bar_update
def _sync_manifest_flags(ticker: str) -> None:
    """Persist manifest-declared flags (currently `retired`) into an existing bar JSON
    without needing a successful fetch. merge() already does this on a non-empty fetch;
    this covers the empty-fetch path so a newly declared retirement is not lost."""
    if not bars_path(ticker).exists():
        return
    doc = load_bars(ticker)
    want = bool(MANIFEST[ticker].get("retired", False))
    _flush_stored_conflicts(ticker, doc)
    if bool(doc.get("retired", False)) != want:
        doc["retired"] = want
        write_bars(ticker, doc)


def _last_closed_session(leg: str) -> str:
    """The newest session that is certainly finished, in that market's own calendar.

    Never write today's bar while it can still move — that is the exact defect this
    store exists to remove. Continuous trading ends at 16:00 in both markets, but
    the close is not final then: HK runs a closing auction until about 16:10 HKT
    and the vendor's daily bar settles after it, so the cutoff is 17:00 local on
    purpose.
    """
    if leg == "HK":
        now = datetime.now(HKT)
        cutoff = now.date() if now.hour >= 17 else (now.date() - timedelta(days=1))
    else:
        now = datetime.now(ET)
        cutoff = now.date() if now.hour >= 17 else (now.date() - timedelta(days=1))
    return cutoff.isoformat()


def _rows_to_bars(rows: list) -> list[dict]:
    out = []
    for r in rows:
        if len(r) < 5:
            continue
        try:
            out.append({"date": r[0], "open": float(r[1]), "close": float(r[2]),
                        "high": float(r[3]), "low": float(r[4])})
        except (ValueError, TypeError):
            continue
    return out


def fetch_tencent(sym: str, beg: str, end: str) -> list[dict]:
    """Canonical: Tencent unadjusted daily bars.

    `kline/kline` returns the `day` series, which is unadjusted — that is what a
    historical trigger price must be compared against. `fqkline/get?...,qfq` returns
    a *forward-adjusted* series and must never be used here: it would silently
    re-price every past condition through later splits.
    """
    import urllib.request
    url = ("https://web.ifzq.gtimg.cn/appstock/app/kline/kline"
           f"?param={sym},day,{beg},{end},640")
    try:
        with urllib.request.urlopen(url, timeout=20) as resp:
            j = json.loads(resp.read())
    except Exception as e:
        print(f"    tencent {sym} failed: {type(e).__name__}", file=sys.stderr)
        return []
    node = (j.get("data") or {}).get(sym) or {}
    if not isinstance(node, dict):
        return []
    # Only ever the unadjusted key. If Tencent hands back qfqday instead, that is an
    # adjusted series and we refuse it rather than quietly settling against it.
    return _rows_to_bars(node.get("day") or [])


#: Where a refused conflict is remembered. Append-only, one JSON object per
#: refusal, because the exit code and the stdout line the fetcher already
#: prints live in a cron log nobody reads twice: a source that disagrees once
#: a quarter and one that disagrees every week look identical there (#1146).
CONFLICT_LOG: Path | None = None


def conflict_log_path() -> Path:
    return CONFLICT_LOG or workspace_root() / "memory" / "bar-conflicts.jsonl"

#: The vocabulary, tolerances and classifier live one level up: the health
#: report reads this log back, and `portfolio` importing `market_data` for the
#: rule would close a package cycle. Re-exported so this module stays the one
#: name its callers know.
from clawock.bar_conflicts import (  # noqa: E402,F401
    BENIGN_KINDS,
    CONFLICT_KINDS,
    ROUNDING_REL_TOL,
    RESCALE_REL_TOL,
    WICK_REL_TOL,
    classify_conflict,
)


def record_conflicts(ticker: str, conflicts: list[dict], path: Path | None = None, *, durable=False) -> int:
    """Append refusals to the conflict log. Returns how many rows were written.

    Append-only and never read back by the fetcher: the point is that the rate
    of disagreement per source becomes a number someone can look at later
    (`clawock integrity` summarises it), not that this run behaves differently.
    """
    if not conflicts:
        return 0
    target = Path(path or conflict_log_path())
    target.parent.mkdir(parents=True, exist_ok=True)
    seen_at = datetime.now(HKT).isoformat(timespec="seconds")
    with temp_dir_lock(target.resolve(), "dailybarsconflicts"):
        ids = set()
        if target.exists() and any("record_id" in row for row in conflicts):
            with target.open(encoding="utf-8") as fh:
                for line in fh:
                    try:
                        logged = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(logged, dict) and isinstance(logged.get("record_id"), str):
                        ids.add(logged["record_id"])
        written = 0
        with target.open("a", encoding="utf-8") as fh:
            for conflict in conflicts:
                record_id = conflict.get("record_id")
                if record_id in ids:
                    continue
                row = {**conflict, "ticker": ticker, "seen_at": seen_at}
                fh.write(jsonl_line(row, label=f"{target.name}:{ticker}"))
                written += 1
                if record_id is not None:
                    ids.add(record_id)
            if durable:
                fh.flush()
                os.fsync(fh.fileno())
    return written


def _flush_stored_conflicts(ticker, doc):
    pending = doc.get("pending_stored_conflicts")
    if pending:
        record_conflicts(ticker, pending, durable=True)
        del doc["pending_stored_conflicts"]
        write_bars(ticker, doc)


@_serialize_bar_update
def merge(ticker: str, fresh: list[dict], repair: bool) -> tuple[int, int, list[dict]]:
    # The implausible-move check reads the nearest stored prior close, and bars
    # are stored as we go. Processing a batch out of order therefore compares a
    # later date against an older base and can miss the flag (#3416). Input
    # order is a provider detail; chronological order is the contract.
    fresh = sorted(fresh, key=lambda b: str(b.get("date") or ""))
    doc = load_bars(ticker)
    doc.setdefault("tencent", MANIFEST[ticker]["tencent"])
    # The manifest is the declaration; docs written before it existed get it here.
    doc["retired"] = bool(MANIFEST[ticker].get("retired", False))
    bars = doc["bars"]
    _require_valid_sessions(ticker, bars)
    last_closed = _last_closed_session(doc.get("leg") or MANIFEST[ticker]["leg"])
    now = datetime.now(HKT).isoformat(timespec="seconds")
    added = revised = 0
    conflicts: list[dict] = []
    leverage = leverage_context(ticker)
    for b in fresh:
        d = b.get("date")
        if not bar_checks.valid_bar_date(d):
            conflicts.append({"date": str(d), "kind": "invalid_date",
                              "detail": f"invalid provider session date {d!r}"})
            continue
        if d > last_closed:
            continue                      # session not finished — never store a live bar
        # The move check needs the prior stored close; without it the >50% jump
        # detector was unreachable from its only production caller (#2274).
        prior_dates = [k for k in bars if k < d]
        prev_close = bars[max(prior_dates)].get("close") if prior_dates else None
        verdict = bar_checks.check_bar(b, prev_close=prev_close)
        if verdict["fatal"]:
            conflicts.append({
                "date": d, "kind": "impossible_bar",
                "detail": f"insane OHLC {b} ({'; '.join(verdict['fatal'])})",
                "fetched": {k: b.get(k) for k in ("open", "high", "low", "close")},
            })
            continue
        rec = {"open": b["open"], "high": b["high"], "low": b["low"], "close": b["close"],
               "source": "tencent", "adjustment": "raw", "fetched_at": now}
        # A bar whose OHLC collapsed to a single price is legitimate for a halted
        # or untraded session and is also the signature of a frozen provider
        # quote. We cannot tell which from the bar alone, so it is stored with
        # the flag rather than dropped (settlement still needs the close) — and
        # never silently, because a trigger that "fired" inside a zero-width
        # range is not evidence of anything.
        if "degenerate_range" in verdict["flags"]:
            rec["degenerate"] = True
        jump = next((f for f in verdict["flags"] if f.startswith("implausible_move")), None)
        if jump and prior_dates:
            # A leveraged fund's jump is graded with its underlying (#2595).
            pair = {max(prior_dates): bars[max(prior_dates)], d: b}
            graded = bar_checks.flag_implausible_moves(pair, **leverage)[d]
            if "split_ratio" in graded:
                rec["split_ratio"] = graded["split_ratio"]
            if not graded.get("implausible_move"):
                jump = None
        if jump:
            # Stored, like a degenerate bar (settlement still needs the close),
            # but flagged on the record so nobody settles against it unseen.
            rec["implausible_move"] = jump.split(" ", 1)[1]
        old = bars.get(d)
        if old is None:
            bars[d] = rec
            added += 1
            if jump:
                print(f"  {ticker} {d} [{jump}] vs prior close {prev_close} — stored with flag",
                      file=sys.stderr)
                doc.setdefault("pending_stored_conflicts", []).append({
                    "date": d, "kind": "implausible_move",
                    "record_id": f"stored-bar:{ticker}:{d}",
                    "detail": f"close {rec['close']} vs prior close {prev_close} "
                              f"({rec['implausible_move']}); stored with flag, not refused",
                    "fetched": {k: rec[k] for k in ("open", "high", "low", "close")},
                })
            continue
        same = all(abs(old[k] - rec[k]) < 1e-9 for k in ("open", "high", "low", "close"))
        if same:
            continue
        # A stored bar changed. That is either a provider revision or a source bug; it is
        # never something to apply silently — the ledger already settled against the old one.
        if not repair:
            conflicts.append({
                "date": d, "kind": classify_conflict(old, rec),
                "detail": (
                    f"stored O{old['open']}/H{old['high']}/L{old['low']}/C{old['close']} "
                    f"vs fetched O{rec['open']}/H{rec['high']}/L{rec['low']}/C{rec['close']}"),
                "stored": {k: old[k] for k in ("open", "high", "low", "close")},
                "fetched": {k: rec[k] for k in ("open", "high", "low", "close")},
            })
            continue
        rec["revised_from"] = {k: old[k] for k in ("open", "high", "low", "close")}
        rec["revised_at"] = now
        rec["revision_reason"] = "explicit --repair"
        bars[d] = rec
        revised += 1
    write_bars(ticker, doc)
    _flush_stored_conflicts(ticker, doc)
    return added, revised, conflicts


def incremental_beg(ticker: str) -> str:
    """Where an incremental fetch should start for one ticker: just before its own
    newest bar, never a fixed window off today.

    A fixed 10-day lookback silently turns any outage longer than the window into a
    permanent hole: the writer resumes, appends only the recent tail, and the store
    ends up `06-01, 07-06…07-15`. Nothing then reports it — freshness only ever looks
    *after* the newest bar, so the store reads as current while a month of sessions
    is missing, and every decision in that month settles as `bar_missing` forever.
    Anchoring to the ticker's own newest bar means the gap is simply fetched. Merging
    is immutable and idempotent, so an overlapping range costs one request and
    changes nothing.
    """
    doc = load_bars(ticker)
    bars = doc.get("bars") or {}
    newest = max((day for day in bars if bar_checks.valid_bar_date(day)), default=None)
    if newest is None:
        return START_DATE
    # Two days of overlap so a provider revision to the last stored session is still
    # seen (and reported as a conflict) rather than skipped past.
    return max(START_DATE,
               (date.fromisoformat(newest) - timedelta(days=2)).isoformat())


def leverage_context(ticker: str, bars_of=None, *, strict=False) -> dict:
    """What `flag_implausible_moves` needs to know about a leveraged product.

    `{}` for a 1x name. `bars_of(symbol) -> {day: bar}` lets a caller with its
    own store (the ledger) read the underlying from the same place.
    """
    from clawock import instruments as registry  # noqa: PLC0415 — registry reads config at import
    from clawock.distributions import splits

    context = {"splits": ratios} if (ratios := splits(ticker)) else {}
    meta = registry.get(ticker) or {}
    multiple = float(meta.get('leverage_multiple') or 1)
    symbol = meta.get('underlying')
    if multiple <= 1 or not symbol:
        return context
    read = bars_of or (lambda name: load_bars(name).get('bars') or {})
    try:
        underlying = read(symbol)
        substitute = meta.get('one_x_substitute')
        # A tracked 1x substitute can supply paired closes when the economic
        # underlying (e.g. HSTECH) has no stored bars.
        if not underlying and substitute and substitute != symbol:
            underlying = read(substitute)
        return {**context, 'multiple': multiple, 'underlying': underlying or {}}
    except Exception:  # noqa: BLE001 — best-effort grading uses the plain 50% line
        if strict:
            raise
        return {**context, 'multiple': multiple, 'underlying': {}}


@_serialize_bar_update
def grade_stored(ticker: str) -> int:
    """Backfill quality flags only; retain OHLC and audit each flag set or cleared."""
    doc = load_bars(ticker)
    stored = doc.get('bars') or {}
    graded = bar_checks.flag_implausible_moves(stored, **leverage_context(ticker))
    flagged = [day for day in graded if graded[day].get('implausible_move')
               and not stored[day].get('implausible_move')]
    cleared = [day for day in graded if stored[day].get('implausible_move')
               and not graded[day].get('implausible_move')]
    if flagged or cleared:
        doc['bars'] = graded
        # Keep the flags retryable until their audit evidence has landed.
        record_conflicts(ticker, [{'date': day, 'kind': 'implausible_move',
                                  'detail': graded[day]['implausible_move']}
                                 for day in flagged] + [
            {'date': day, 'kind': 'implausible_move_cleared',
             'detail': f"{stored[day]['implausible_move']} explained by "
                       + (f"split ratio {graded[day]['split_ratio']}" if 'split_ratio' in graded[day]
                          else "the underlying at the fund's multiple")}
            for day in cleared], durable=True)
        write_bars(ticker, doc)
    return len(flagged)



def dependency_order(tickers):
    """Merge selected underlyings before their funds; keep --ticker scope intact."""
    from clawock import instruments as registry

    selected = set(tickers)
    ordered, visiting, visited = [], set(), set()

    def visit(ticker):
        if ticker in visited:
            return
        if ticker in visiting:
            raise ValueError(f'cyclic bar dependency: {ticker}')
        visiting.add(ticker)
        underlying = (registry.get(ticker) or {}).get('underlying')
        if underlying in selected:
            visit(underlying)
        visiting.remove(ticker)
        visited.add(ticker)
        ordered.append(ticker)

    for ticker in tickers:
        visit(ticker)
    return ordered


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="clawock daily-bars")
    ap.add_argument("--backfill", action="store_true", help=f"fetch from {START_DATE}")
    ap.add_argument("--ticker", help="single ticker")
    ap.add_argument("--repair", action="store_true", help="allow overwriting a stored bar")
    ap.add_argument("--grade-stored", action="store_true",
                    help="backfill suspect-move flags without refetching or changing OHLC")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)

    tickers = [args.ticker] if args.ticker else list(MANIFEST)
    unknown = [t for t in tickers if t not in MANIFEST]
    if unknown:
        print(f"not in manifest (add it explicitly, never guess): {unknown}", file=sys.stderr)
        return 2

    if args.grade_stored:
        for ticker in tickers:
            print(f"{ticker}: {grade_stored(ticker)} stored bars flagged; OHLC unchanged")
        return 0

    end = datetime.now(HKT).date().isoformat()
    total_add = total_rev = 0
    all_conflicts: list[str] = []
    actionable_conflicts: list[str] = []
    for t in dependency_order(tickers):
        m = MANIFEST[t]
        beg = START_DATE if args.backfill else incremental_beg(t)
        fresh = fetch_tencent(m["tencent"], beg, end)
        if not fresh:
            print(f"  {t:6} ✗ tencent returned nothing ({m['tencent']})")
            # A retirement declaration must still land: a retired line usually returns
            # an empty fetch — the very case `retired` exists for — and settlement reads
            # it only from the bar JSON, which merge() (skipped here) is what writes.
            _sync_manifest_flags(t)
            continue
        added, revised, conflicts = merge(t, fresh, args.repair)
        total_add += added
        total_rev += revised
        record_conflicts(t, conflicts)
        for c in conflicts:
            line = f"{t} {c['date']} [{c['kind']}]: {c['detail']}"
            all_conflicts.append(line)
            if c['kind'] not in BENIGN_KINDS:
                actionable_conflicts.append(line)
        actionable = any(c['kind'] not in BENIGN_KINDS for c in conflicts)
        flag = (f" {'⚠' if actionable else 'ℹ'} {len(conflicts)} conflict"
                if conflicts else "")
        print(f"  {t:6} +{added:3} bars, {revised} revised, {len(load_bars(t)['bars'])} total{flag}")

    print(f"\n{total_add} bars added, {total_rev} revised → {bar_directory()}")
    if all_conflicts:
        print(f"\n{'⚠' if actionable_conflicts else 'ℹ'} {len(all_conflicts)} conflicts — stored bars disagree with the provider.")
        print(f"  Classified and appended to {conflict_log_path()}; `clawock integrity` counts them.")
        print("  Nothing was overwritten. Review material revisions before --repair;")
        print("  rounding and small wick differences remain recorded and refused.")
        for c in all_conflicts[:20]:
            print(f"   {c}")
        return 1 if actionable_conflicts else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
