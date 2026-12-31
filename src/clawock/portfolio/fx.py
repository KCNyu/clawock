#!/usr/bin/env python3
"""
USDHKD exchange-rate provider (3-route fallback, no API key).

Provider chain:
  1. Frankfurter.app  – ECB-sourced, free, no key, daily refresh
  2. ExchangeRate-API Open – free, no key, daily refresh
  3. Yahoo HKD=X      – live spot, no key

Usage:
  clawock fx                          # print USDHKD rate
  clawock fx --json                   # JSON output
  clawock fx --convert 10000 HKD USD  # convert amount
"""

import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from typing import Optional, Dict
import requests

from clawock.safe_io import safe_write_json, jsonl_line
from clawock.sessions import HKT
from clawock.workspace import workspace_root

CACHE_PATH: Optional[str] = None
# The durable record, one line per day. The cache above is gitignored and
# overwritten, so until #323 the only place a past day's rate survived was the
# commit history of assets/data/dashboard.json — which #314 moved off master.
# Prices are already durable (every snapshot carries current_price per holding);
# this is the rate that COMBINES the two legs, and without it a rebuild of any
# past day silently stamps it with today's rate. `openclaw-fx-rule` says HKD and
# USD cannot be added directly; this is the provenance half of that.
#
# Under memory/ deliberately: the morning brief postflight stages this file
# explicitly (it no longer stages the whole `memory/` directory, #3409).
# Append-only, so a morning that fails to commit loses nothing — the next one
# carries both days.
LEDGER_PATH: Optional[str] = None


def cache_path() -> str:
    """Resolve the FX cache file per call so switching workspaces updates it."""
    return CACHE_PATH or str(workspace_root() / '.cache' / 'fx_rate.json')


def ledger_path() -> str:
    """Resolve the FX rate ledger per call so switching workspaces updates it."""
    return LEDGER_PATH or str(workspace_root() / 'memory' / 'fx-rates.jsonl')
PEG_FALLBACK_SOURCE = 'HARDCODED_PEG_FALLBACK'
CACHE_TTL_HOURS = 4   # FX moves slowly intraday; refresh 6x/day is enough
# How old the cache may get before an offline reader calls it stale. The cache
# is refreshed each trading morning, so Friday's rate is ~72h old by Monday's
# refresh; 96h covers that plus one adjoining holiday, and anything older means
# the daily refresh has stopped.
STALE_READ_HOURS = 96
TIMEOUT = 10

SESSION = requests.Session()
# The package's outbound identity, not the runtime that happens to be driving
# it. This said `openclaw-fx/1.0`, so anyone who installed the wheel announced
# themselves to a third-party FX API as an instance of somebody else's agent
# runtime. Naming the project matches every other fetcher in the package and is
# what a rate-limiting operator would need in order to reach us.
SESSION.headers.update(
    {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) '
                   'clawock-fx/1.0 (github.com/KCNyu/clawock)'})


_MIN_RATE = 7.0
_MAX_RATE = 9.0


def valid_rate(value) -> Optional[float]:
    """Finite USDHKD rate inside the HKD peg sanity band, else None (#4198)."""
    if isinstance(value, bool):
        return None
    try:
        rate = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(rate) or not (_MIN_RATE < rate < _MAX_RATE):
        return None
    return rate


def _read_cache(path: str) -> Optional[tuple]:
    """(entry, age in hours) for the cache file; None if absent or unreadable."""
    try:
        with open(path, encoding='utf-8') as f:
            raw = json.load(f)
            stamp = os.fstat(f.fileno()).st_mtime
        if 'fetched_at' in raw:
            observed = datetime.fromisoformat(raw['fetched_at'].replace('Z', '+00:00'))
            if observed.tzinfo is None:
                return None
            stamp = observed.timestamp()
        age_h = (time.time() - stamp) / 3600
        if age_h < 0:
            return None
        if not isinstance(raw, dict):
            return None
        data = dict(raw)
    except Exception:
        return None
    # Old cache entries predate the explicit provenance flag. A fresh cached
    # provider quote is not itself a fallback; an expired one is.
    data.setdefault('fallback_used', False)
    return data, age_h


def _from_cache(allow_stale: bool = False) -> Optional[Dict]:
    hit = _read_cache(cache_path())
    if hit is None:
        return None
    data, age_h = hit
    rate = valid_rate(data.get('rate'))
    if rate is None:
        return None
    data['rate'] = rate
    if age_h >= CACHE_TTL_HOURS:
        if not allow_stale:
            return None
        data['fallback_used'] = True
        data['source'] = f"{data.get('source', 'cache')} (stale cache; all live sources failed)"
        data['warning'] = 'all live sources failed; using stale cached USDHKD rate'
    return data


def read_cached_usdhkd(path: Optional[str] = None) -> Dict:
    """The cached rate for readers that must not touch the network.

    The dashboard publisher runs in every intraday refresh and in tests; keeping
    the cache current is the job of the fetches upstream (`clawock fx` in brief
    preflight, `risk.load_canonical_fx`). Reading the file raw published an old
    rate and a missing one exactly like a fresh one (#1781).

    Staleness is judged against `STALE_READ_HOURS`, not `CACHE_TTL_HOURS`. The
    4h TTL is how often a *fetcher* may re-ask a provider; the cache is in fact
    refreshed once per trading day (Frankfurter/ECB publish daily), so on the
    4h rule every afternoon build would read as degraded, and an alarm that is
    always on says as little as one that never is. The HKD peg keeps a stale
    rate a small error, so a stale cache is still served — flagged with
    `stale`, `age_hours` and a `warning`. `fallback_used` stays the provenance
    the fetch recorded (a secondary provider answered).

    A missing or unreadable cache gives `rate: None` plus a warning. No
    peg-midpoint guess here: a reader that invents a rate cannot be told apart
    from one that read it.
    """
    hit = _read_cache(path or cache_path())
    if hit is None:
        return {
            'rate': None, 'source': None, 'fetched_at': None,
            'fallback_used': False, 'stale': False, 'age_hours': None,
            'warning': 'USDHKD cache missing or unreadable; combined figures unavailable',
        }
    data, age_h = hit
    rate = valid_rate(data.get('rate'))
    if rate is None:
        return {
            'rate': None, 'source': None, 'fetched_at': None,
            'fallback_used': False, 'stale': False, 'age_hours': None,
            'warning': 'USDHKD cache contains an invalid rate; combined figures unavailable',
        }
    stale = age_h >= STALE_READ_HOURS
    return {
        'rate': rate,
        'source': data.get('source'),
        'fetched_at': data.get('fetched_at'),
        'fallback_used': bool(data.get('fallback_used')),
        'stale': stale,
        'age_hours': round(age_h, 1),
        'warning': (f'USDHKD cache is {age_h:.0f}h old (not refreshed within '
                    f'{STALE_READ_HOURS}h); using the stale cached rate'
                    if stale else None),
    }


def _save_cache(data: Dict):
    target = cache_path()
    os.makedirs(os.path.dirname(target), exist_ok=True)
    # Atomic write: a torn cache file used to make `_from_cache` return None,
    # silently killing the "all live sources failed → use stale cached rate"
    # fallback exactly when it was needed (#847).
    safe_write_json(target, data)
    _record_rate(data)


def _ledger_day(entry: Dict) -> str:
    """The HKT day an entry belongs to, from its fetch time.

    The rest of the desk keys days by HKT (the brief and the HK session), and a
    fetch at HKT 02:00 is still 18:00Z the previous day. A UTC prefix put that
    row under the previous day's key (#3385). Old rows keep their historical
    key; only new writes use this.
    """
    stamp = entry.get('fetched_at') or ''
    try:
        at = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    except ValueError:
        at = None
    if at is None:
        at = datetime.now(timezone.utc)
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.astimezone(HKT).date().isoformat()


def read_rate_ledger(path: str = None) -> Dict[str, Dict]:
    """day -> the rate recorded for it. Last write for a day wins.

    Tolerates a corrupt line rather than refusing the whole file: this is a
    provenance record appended to over months, and one bad line must not make
    every other day unreadable.
    """
    path = path or ledger_path()
    out: Dict[str, Dict] = {}
    try:
        with open(path) as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and entry.get('day') and valid_rate(entry.get('rate')) is not None:
                    out[entry['day']] = entry
    except OSError:
        return out
    return out


def _record_rate(data: Dict, path: str = None):
    """Append today's rate, unless the same rate for the same day is already there.

    Idempotent per (day, rate, source, fallback_used) because the fetcher runs up to 6x/day on a 4-hour
    TTL and a re-fetch that agrees carries no new information. A rate that
    CHANGED within the day is appended — that is a real observation, and the
    reader takes the last one.

    Never raises: a provenance record must not be able to fail a price fetch.
    """
    path = path or ledger_path()
    try:
        rate = valid_rate(data.get('rate'))
        if rate is None:
            return
        day = _ledger_day({'fetched_at': data.get('used_at') or data.get('fetched_at')})
        existing = read_rate_ledger(path).get(day)
        if (existing and existing.get('rate') == rate
                and existing.get('source') == data.get('source')
                and existing.get('fallback_used') == data.get('fallback_used')):
            return
        entry = {
            'day': day,
            'rate': rate,
            'pair': data.get('pair', 'USDHKD'),
            'source': data.get('source'),
            'fetched_at': data.get('fetched_at'),
            'fallback_used': data.get('fallback_used'),
            **({'used_at': data['used_at']} if data.get('used_at') else {}),
        }
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a') as handle:
            handle.write(jsonl_line(entry, label='fx_rate_ledger'))
    except Exception as exc:
        print(f'warn: FX rate ledger write failed: {exc}', file=sys.stderr)
        return


def _get_frankfurter() -> Optional[float]:
    try:
        r = SESSION.get('https://api.frankfurter.app/latest',
                        params={'from': 'USD', 'to': 'HKD'}, timeout=TIMEOUT)
        return float(r.json()['rates']['HKD'])
    except Exception:
        return None


def _get_open_er_api() -> Optional[float]:
    try:
        r = SESSION.get('https://open.er-api.com/v6/latest/USD', timeout=TIMEOUT)
        r.raise_for_status()
        payload = r.json()
        if payload.get('result') != 'success' or payload.get('base_code') != 'USD':
            return None
        # The download time is not the provider observation time.
        stamp = payload.get('time_last_update_unix')
        if not isinstance(stamp, (int, float)) or not 0 <= time.time() - stamp <= 96 * 3600:
            return None
        return float(payload['rates']['HKD'])
    except Exception:
        return None


def _get_yahoo() -> Optional[float]:
    try:
        r = SESSION.get('https://query1.finance.yahoo.com/v8/finance/chart/HKD=X',
                        params={'interval': '1m', 'range': '1d'}, timeout=TIMEOUT)
        meta = r.json()['chart']['result'][0]['meta']
        return float(meta.get('regularMarketPrice') or meta.get('previousClose'))
    except Exception:
        return None


def get_usdhkd(force_refresh: bool = False) -> Dict:
    """
    Returns {'rate': 7.81, 'source': 'Frankfurter', 'fetched_at': iso}.
    Falls back through 3 providers. Uses 4h cache to avoid hammering.
    """
    if not force_refresh:
        cached = _from_cache()
        if cached:
            _record_rate({**cached, 'used_at': datetime.now(timezone.utc).isoformat()})
            return cached

    providers = (
        ('Frankfurter',         _get_frankfurter),
        ('ExchangeRate-API Open', _get_open_er_api),
        ('Yahoo HKD=X',         _get_yahoo),
    )
    for provider_index, (name, fn) in enumerate(providers):
        rate = valid_rate(fn())
        if rate is not None:   # sanity check (HKD pegged ~7.75-7.85)
            data = {
                'rate':       round(rate, 5),
                'source':     name,
                'fetched_at': datetime.now(timezone.utc).isoformat(),
                'pair':       'USDHKD',
                'fallback_used': provider_index > 0,
            }
            _save_cache(data)
            return data

    # All providers failed — fall back to cached even if stale
    cached = _from_cache(allow_stale=True)
    if cached:
        _record_rate({**cached, 'used_at': datetime.now(timezone.utc).isoformat()})
        return cached

    # Last-resort hard-coded peg midpoint
    data = {
        'rate':       7.80,
        'source':     PEG_FALLBACK_SOURCE,
        'fetched_at': datetime.now(timezone.utc).isoformat(),
        'pair':       'USDHKD',
        'fallback_used': True,
        'warning':    'all live sources failed; using hard-coded HKD peg midpoint',
    }
    # A compatibility estimate is not an observed rate for historical replay.
    return data


def convert(amount: float, from_ccy: str, to_ccy: str) -> Dict:
    """Convert between USD and HKD. Other currencies not supported."""
    if from_ccy == to_ccy:
        return {'amount': amount, 'rate': 1.0, 'source': 'identity'}
    fx = get_usdhkd()
    rate = valid_rate(fx.get('rate'))
    if rate is None:
        raise ValueError(f"invalid USDHKD rate: {fx.get('rate')!r}")
    if from_ccy == 'USD' and to_ccy == 'HKD':
        return {'amount': round(amount * rate, 2), 'rate': rate, 'source': fx['source']}
    if from_ccy == 'HKD' and to_ccy == 'USD':
        return {'amount': round(amount / rate, 2), 'rate': rate, 'source': fx['source']}
    raise ValueError(f"unsupported pair {from_ccy}->{to_ccy}; only USD<->HKD")


def main(argv=None):
    parser = argparse.ArgumentParser(prog='clawock fx')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--force-refresh', action='store_true')
    parser.add_argument('--convert', nargs=3, metavar=('AMOUNT', 'FROM', 'TO'))
    args = parser.parse_args(argv)
    if args.convert:
        amount = float(args.convert[0])
        from_ccy = args.convert[1].upper()
        to_ccy = args.convert[2].upper()
        result = convert(amount, from_ccy, to_ccy)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"{amount} {from_ccy} = {result['amount']} {to_ccy}  "
                  f"(rate {result['rate']}, {result['source']})")
    else:
        fx = get_usdhkd(force_refresh=args.force_refresh)
        if args.json:
            print(json.dumps(fx, indent=2))
        else:
            print(f"USDHKD: {fx['rate']}  [{fx['source']}, {fx['fetched_at']}]")
            if 'warning' in fx:
                print(f"  ⚠️  {fx['warning']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
