#!/usr/bin/env python3
"""
clawock analyze-hk — HK portfolio price refresh + news + signal generation

Provider: Tencent qt.gtimg.cn + Eastmoney HK (parallel dual-source reconciliation;
          prefer Tencent when both succeed, Eastmoney when Tencent misses)
Fallbacks: stooq → yfinance for codes still missing (yfinance needs clawock[market])
Indices:  r_hkHSI / r_hkHSTECH via Tencent API
News:     Finnhub (needs FINNHUB_API_KEY in .api_keys)

Usage:
  clawock analyze-hk            # refresh prices + news + report
  clawock analyze-hk --no-fetch # use cached prices, just report
  clawock analyze-hk --no-news  # skip news (faster)
  clawock analyze-hk --dry-run  # print prices, don't write file
  clawock analyze-hk --wechat   # compact WeChat report, quiet progress (still writes file)
  clawock analyze-hk --wechat --md-table  # holdings as a markdown table (intraday cron)
  clawock analyze-hk --wechat --md-table --json-out PATH  # also write structured JSON payload
"""

from clawock.market_data import news_facts
from clawock.paths import portfolio_path as book_path
from clawock.market_data.analysis_text import price_text
from clawock.safe_io import to_number as _share_number
from clawock.safe_io import carried_value, to_finite_number

import copy
import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone, timedelta
from typing import Dict, List, Optional

import requests

from clawock.credentials import load_api_keys as _load_api_keys
from clawock.market_data import fanout, integrity as bar_checks
from clawock.market_data.eastmoney_http import em_get
from clawock.market_data.peer_quotes import parse_tencent_quote_time
from clawock import sessions as trading_calendar
from clawock.instruments import INSTRUMENTS, is_leveraged_holding
from clawock.portfolio.books import region_book
from clawock.portfolio.math import (
    day_pnl_basis, holding_session, ledger_rows, number, session_change_pct,
    session_day_total, today_pnl_for_session, trade_session_date,
)
from clawock.portfolio.refresh import active_and_zero_closed
from clawock.workspace import workspace_root

WS_ROOT = workspace_root()
PORTFOLIO_PATH = str(book_path(WS_ROOT))
API_KEYS_PATH = str(WS_ROOT / '.api_keys')
TIMEOUT = 10
SESSION = requests.Session()
SESSION.headers.update({'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36'})

# Canonical HK 2x/3x products in the registry. Holdings are classified with
# instruments.is_leveraged_holding (registry first, then its name fallback), so
# a new 2x listing is not reported as 1x before its registry PR lands (#2080).
LEVERAGED = {
    symbol for symbol, meta in INSTRUMENTS.items()
    if meta['region'] == 'HK' and meta['leverage_multiple'] > 1
}

# HK ticker → Finnhub symbol candidates
def _finnhub_syms(code: str) -> List[str]:
    n = int(code)
    return [f"{n:04d}.HK", f"HK:{n}", f"{code}.HK"]

# ── helpers ──────────────────────────────────────────────────────────────────

def load_api_keys() -> Dict[str, str]:
    return _load_api_keys(API_KEYS_PATH)


def _pct(c: float, pc: float) -> float:
    return round((c - pc) / pc * 100, 2) if pc else 0.0


def _parse_gtimg(text: str) -> Optional[Dict]:
    """Parse a single Tencent qtgtimg response line."""
    try:
        start = text.find('"') + 1
        end   = text.rfind('"')
        if start <= 0 or end <= start:
            return None
        parts = text[start:end].split('~')
        if len(parts) < 6:
            return None
        price = float(parts[3])
        pc    = to_finite_number(parts[4])
        if pc is not None and pc <= 0:
            pc = None
        op    = float(parts[5]) if parts[5] else price
        # 日内最高/最低 (Tencent HK fields 33/34) — 之前没取，导致 portfolio 的
        # day_high/day_low/day_open 永远是旧交易日残留值（2026-05-29 审计发现）
        hi    = float(parts[33]) if len(parts) > 34 and parts[33] else None
        lo    = float(parts[34]) if len(parts) > 34 and parts[34] else None
        # HKEX orders trade in issuer-defined board lots. Tencent field 60 is
        # the current board-lot size. Keep it with the quote so a refresh also
        # refreshes the execution unit used by the decision packet.
        lot_size = int(float(parts[60])) if len(parts) > 60 and parts[60] else None
        if lot_size is not None and lot_size <= 0:
            lot_size = None
        # Tencent field 6 is the traded volume (shares). HK refresh historically
        # never wrote it, leaving a stale legacy value in snapshots; capture it
        # from the same wire line so a refresh can overwrite the stale field.
        vol = int(float(parts[6])) if len(parts) > 6 and parts[6] else None
        if vol is not None and vol <= 0:
            vol = None
        observed = parse_tencent_quote_time(parts)
        return {
            'name': parts[1],
            'c': price, 'pc': pc, 'o': op,
            'h': hi, 'l': lo,
            'lot_size': lot_size,
            'volume': vol,
            **({'asof_date': observed.date().isoformat()} if observed else {}),
            'dp': _pct(price, pc) if pc is not None else None,
            **({'_pc_quality': 'missing'} if pc is None else {}),
        }
    except Exception:
        return None


# ── price fetching ────────────────────────────────────────────────────────────

def _fetch_eastmoney_hk(codes: List[str]) -> Dict[str, Dict]:
    """Eastmoney push2 batch for HK board (secid prefix 116). Independent of Tencent."""
    if not codes:
        return {}
    secids = ','.join(f"116.{c}" for c in codes)
    try:
        r = em_get(
            'https://push2.eastmoney.com/api/qt/ulist.np/get',
            params={
                'fltt': 2, 'invt': 2,
                'fields': 'f12,f14,f2,f3,f15,f16,f17,f18,f5,f124',
                'secids': secids,
                'ut': 'bd1d9ddb04089700cf9c27f6f7426281',
            },
            headers={'Referer': 'https://quote.eastmoney.com/'},
            timeout=TIMEOUT,
            label='HK quote batch',
        )
        if r is None:
            raise RuntimeError('shared Eastmoney client exhausted retries')
        out: Dict[str, Dict] = {}
        for item in (r.json().get('data') or {}).get('diff') or []:
            t = item.get('f12')
            c = item.get('f2')
            if not t or c in (None, '-'):
                continue
            c = float(c)
            pc_raw = item.get('f18')
            pc = to_finite_number(pc_raw)
            missing_pc = pc is None or pc <= 0
            pc = None if missing_pc else pc
            # f15/f16 are the session high/low ('-' before the first trade).
            hi, lo = to_finite_number(item.get('f15')), to_finite_number(item.get('f16'))
            observed = to_finite_number(item.get('f124'))
            try:
                asof = (datetime.fromtimestamp(observed, trading_calendar.HKT).date().isoformat()
                        if observed is not None and observed > 0 else None)
            except (OSError, OverflowError, ValueError):
                asof = None
            out[t] = {
                **({'asof_date': asof} if asof else {}),
                'name': item.get('f14') or t,
                'c': c, 'pc': pc,
                'o': float(item.get('f17') or c),
                'dp': to_finite_number(item.get('f3')) if missing_pc else _pct(c, pc),
                **({'h': hi, 'l': lo} if hi and lo and hi > 0 and lo > 0 else {}),
                **({'_pc_quality': 'missing'} if missing_pc else {}),
            }
        return out
    except Exception as e:
        print(f"  ⚠️  Eastmoney HK batch failed: {e}")
        return {}


def _fetch_stooq(code: str, *, expected_session: Optional[str] = None) -> Optional[Dict]:
    """Fallback: stooq.com CSV. Returns same-day OHLCV; fails for very new IPOs (e.g. 00100)."""
    try:
        sym = f"{int(code):04d}.hk"  # 4-digit
        r = SESSION.get(
            'https://stooq.com/q/l/',
            params={'s': sym, 'i': 'd', 'f': 'sd2t2ohlcv'},
            timeout=TIMEOUT,
        )
        line = r.text.strip().split('\n')[-1]
        parts = [part.strip() for part in line.split(',')]
        if len(parts) < 8 or 'N/D' in parts:
            return None
        # CSV: Symbol,Date,Time,Open,High,Low,Close,Volume
        raw_date = parts[1]
        try:
            parsed_date = date.fromisoformat(raw_date)
        except ValueError:
            return None
        if parsed_date.isoformat() != raw_date:
            return None
        quote_day = expected_session or _hk_quote_session(
            datetime.now(trading_calendar.HKT)).isoformat()
        if raw_date != quote_day:
            return None
        op    = float(parts[3])
        price = float(parts[6])
        if not (math.isfinite(op) and op > 0 and math.isfinite(price) and price > 0):
            return None
        # stooq does NOT include prev_close — approximate from open if no other source
        # Better: leave pc=price to flag "no daily change available"
        return {'name': code, 'c': price, 'pc': op, 'o': op,
                'dp': _pct(price, op), '_pc_quality': 'open-as-pc',
                'asof_date': raw_date}
    except Exception:
        return None


def _fetch_yfinance(code: str) -> Optional[Dict]:
    """Fallback: yfinance (e.g. 0100.HK). Needs the `market` extra (pip install 'clawock[market]')."""
    try:
        import yfinance as yf  # lazy import
        sym = f"{int(code):04d}.HK"
        t = yf.Ticker(sym)
        info = t.fast_info
        price = float(info.get('lastPrice') or info.get('last_price') or 0)
        pc    = float(info.get('previousClose') or info.get('previous_close') or 0)
        op    = float(info.get('open') or 0)
        if price <= 0 or pc <= 0:
            return None
        return {'name': code, 'c': price, 'pc': pc, 'o': op, 'dp': _pct(price, pc)}
    except Exception:
        return None


def _fetch_tencent_hk(codes: List[str]) -> Dict[str, Dict]:
    """Tencent gtimg: one batch, then a per-code retry with the other prefix."""
    tencent: Dict[str, Dict] = {}

    # Tier 1: Tencent gtimg batch
    query_codes = [f'r_hk{c}' for c in codes]
    url = f"https://qt.gtimg.cn/q={','.join(query_codes)}"
    try:
        r = SESSION.get(url, timeout=TIMEOUT)
        r.encoding = 'gbk'
        for line in r.text.strip().split('\n'):
            line = line.strip()
            if not line:
                continue
            eq = line.find('=')
            key_part = line[:eq] if eq > 0 else ''
            code = key_part.replace('v_r_hk', '').replace('v_hk', '')
            parsed = _parse_gtimg(line)
            if parsed and parsed['c'] > 0:
                tencent[code] = parsed
    except Exception as e:
        print(f"  ⚠️  Tencent batch failed: {e}")

    # Tier 1b: Tencent single-code retry (different prefix), codes side by side
    def _single(code):
        for prefix in ('r_hk', 'hk'):
            try:
                r = SESSION.get(f"https://qt.gtimg.cn/q={prefix}{code}", timeout=TIMEOUT)
                r.encoding = 'gbk'
                parsed = _parse_gtimg(r.text)
                if parsed and parsed['c'] > 0:
                    return parsed
            except Exception:
                continue
        return None

    retry = [c for c in codes if c not in tencent]
    for code, parsed in zip(retry, fanout.each(_single, retry)):
        if parsed:
            tencent[code] = parsed
    return tencent


def fetch_hk_quotes(codes: List[str]) -> Dict[str, Dict]:
    """Fetch HK stock prices: Tencent (primary) → Eastmoney HK (independent cross-check) →
    stooq → yfinance. When BOTH Tencent and Eastmoney succeed for the same code, cross-check
    c/pc and warn if divergence > 1% — this is the trip-wire for stale-data drift.
    """
    results: Dict[str, Dict] = {}

    # Tier 2: Eastmoney HK batch — asked for every code whatever Tencent says
    # (it is the cross-check), so it waits alongside Tier 1 instead of after it.
    with ThreadPoolExecutor(max_workers=1) as pool:
        em_future = pool.submit(_fetch_eastmoney_hk, codes)
        tencent = _fetch_tencent_hk(codes)
        eastmoney = em_future.result()

    # Use a current alternate when the primary quotes a known stale session.
    quote_day = _hk_quote_session(datetime.now(trading_calendar.HKT)).isoformat()
    for code in codes:
        tq = tencent.get(code)
        eq = eastmoney.get(code)
        if tq and tq.get('asof_date') not in (None, quote_day):
            tq = None
        if eq and eq.get('asof_date') not in (None, quote_day):
            eq = None
        if tq and eq:
            c_div = abs(tq['c'] - eq['c']) / max(tq['c'], 0.001) * 100
            pc_div = (abs(tq['pc'] - eq['pc']) / max(tq['pc'], 0.001) * 100
                      if tq.get('pc') and eq.get('pc') else 0)
            tq['_src'] = 'Tencent+Eastmoney'
            if c_div > 1.0 or pc_div > 1.0:
                tq['_divergence'] = {
                    'tencent': {'c': tq['c'], 'pc': tq['pc']},
                    'eastmoney': {'c': eq['c'], 'pc': eq['pc']},
                    'c_div_pct': round(c_div, 2),
                    'pc_div_pct': round(pc_div, 2),
                }
                print(f"  ⚠️  {code} two-source divergence: "
                      f"Tencent c={tq['c']}/pc={tq['pc']} vs "
                      f"Eastmoney c={eq['c']}/pc={eq['pc']} "
                      f"(c {c_div:.2f}% pc {pc_div:.2f}%)")
            results[code] = tq
        elif tq:
            tq['_src'] = 'Tencent'
            results[code] = tq
        elif eq:
            eq['_src'] = 'Eastmoney'
            results[code] = eq
            print(f"  [fallback] {code} via Eastmoney HK (Tencent missed)")

    # Tier 3: stooq (only for codes still missing — established HK codes only)
    stooq_codes = [c for c in codes if c not in results]
    for code, parsed in zip(stooq_codes, fanout.each(_fetch_stooq, stooq_codes)):
        if parsed:
            parsed['_src'] = 'stooq'
            results[code] = parsed
            print(f"  [fallback] {code} via stooq (prev_close ≈ open, low confidence)")

    # Tier 4: yfinance as last resort (often rate-limited)
    for code in [c for c in codes if c not in results]:
        parsed = _fetch_yfinance(code)
        if parsed:
            parsed['_src'] = 'yfinance'
            results[code] = parsed
            print(f"  [fallback] {code} via yfinance")

    if missing := [c for c in codes if c not in results]:
        print(f"  ❌ Could not fetch: {', '.join(missing)} (no fallback covers these)")

    return results


def fetch_indices() -> Dict[str, Dict]:
    """Fetch HSI and HSTECH from gtimg."""
    indices = {}
    for sym, label in [('r_hkHSI', '恒生指数'), ('r_hkHSTECH', '恒生科技')]:
        try:
            r = SESSION.get(f"https://qt.gtimg.cn/q={sym}", timeout=TIMEOUT)
            r.encoding = 'gbk'
            parsed = _parse_gtimg(r.text)
            if parsed and parsed['c'] > 0:
                parsed['label'] = label
                indices[sym] = parsed
        except Exception:
            pass
    return indices


# ── news ─────────────────────────────────────────────────────────────────────

POSITIVE_WORDS = ['上涨', '大涨', '强劲', '盈利', '增长', '突破', '买入', '看多',
                  'rise', 'gain', 'beat', 'surge', 'upgrade', 'buy', 'positive', 'profit']
NEGATIVE_WORDS = ['下跌', '暴跌', '亏损', '减持', '卖出', '看空', '下调', '危机',
                  'fall', 'drop', 'loss', 'miss', 'downgrade', 'sell', 'negative', 'risk']

def get_finnhub_news(code: str, api_key: str, days: int = 7) -> List[Dict]:
    """Fetch company news from Finnhub for an HK stock, trying multiple symbol formats."""
    if not api_key:
        return []
    now  = datetime.now(timezone.utc)
    from_date = (now - timedelta(days=days)).strftime('%Y-%m-%d')
    to_date   = now.strftime('%Y-%m-%d')
    for sym in _finnhub_syms(code):
        try:
            r = SESSION.get(
                'https://finnhub.io/api/v1/company-news',
                params={'symbol': sym, 'from': from_date, 'to': to_date},
                headers={'X-Finnhub-Token': api_key},
                timeout=12,
            )
            items = r.json()
            if isinstance(items, list) and items:
                return news_facts.company_news(items[:5])
        except Exception:
            continue
    return []


def news_sentiment(articles: List[Dict]) -> str:
    if result := news_facts.sentiment(articles, threshold=2):
        return result[1]
    # Unversioned snapshots only. Never reclassify a typed feed.
    pos, neg = 0, 0
    for a in articles:
        text = (a.get('headline', '') + ' ' + a.get('summary', '')).lower()
        pos += sum(1 for w in POSITIVE_WORDS if w in text)
        neg += sum(1 for w in NEGATIVE_WORDS if w in text)
    if pos > neg + 1:
        return 'positive'
    if neg > pos + 1:
        return 'negative'
    return 'neutral'


def _day_text(value, digits=1):
    return f'{value:+.{digits}f}%' if value is not None else '—'


# ── signal generation ─────────────────────────────────────────────────────────

def signal(holding: Dict) -> str:
    dp    = session_change_pct(holding)
    dp = round(dp, 2) if dp is not None else None
    pnl_p = holding.get('pnl_percent') or 0
    # Only 07226 (XL二南方恒科, 2x) is leveraged; 03032/03033 are plain 1x HSTECH
    # ETFs and must NOT be flagged 2x. Use the canonical LEVERAGED set.

    if dp is not None and dp <= -8:
        return '⚠️ ALERT'
    if dp is not None and dp <= -5:
        return '△ WATCH'
    if pnl_p >= 50 and dp is not None and dp >= 0:
        return '▽ TRIM'
    if pnl_p <= -20:
        return '✋ STOP?'
    if pnl_p <= -10:
        return '─ HOLD'
    if dp is not None and dp >= 5:
        return '▲ HOLD+'
    return '─ HOLD'


# ── portfolio update ──────────────────────────────────────────────────────────

def _hk_quote_session(now):
    """HK quotes join the new session when the opening auction begins at 09:00."""
    day = now.date() if isinstance(now, datetime) else now
    before_auction = isinstance(now, datetime) and now.hour < 9
    if before_auction or not trading_calendar.is_trading_day('hk', day):
        return trading_calendar.previous_trading_day('hk', day)
    return day


def _hk_prev_close_session(now):
    return trading_calendar.previous_trading_day('hk', _hk_quote_session(now))


def _hk_apply_quote(h, q, now_hkt, hk_prev_session, range_warns):
    quote_day = _hk_quote_session(now_hkt).isoformat()
    quote_asof = q.get('stale_asof') or q.get('asof_date')
    if q.get('stale_asof') or (quote_asof is not None and quote_asof != quote_day):
        return False
    code = h['ticker']
    c    = q['c']
    pc   = q['pc']
    cost = _share_number(h.get('cost_basis')) or 0.0
    shrs = _share_number(h.get('shares')) or 0.0

    # A fallback that cannot supply a prior close must not be allowed to
    # invent one. stooq returns OHLC only, and `_fetch_stooq` fills `pc`
    # with the session OPEN — writing that through stamps an open as
    # `prev_close`, dates it to the previous HK session, and prints an
    # intraday move as the daily change. Every downstream gate then agrees
    # with it: TODAY_LEG reconciles (it checks arithmetic, not provenance)
    # and STALE_PRICE stays quiet (an open rarely equals the close). That is
    # the shape this repository keeps paying for — a degraded fetch that
    # publishes as a healthy one (#1116).
    #
    # Keep the stored close and its date for provenance. It can price
    # old shares only if it belongs to the immediately preceding session.
    approximated_pc = q.get('_pc_quality') in ('open-as-pc', 'missing')
    raw_pc = h.get('prev_close')
    stored_pc = float(raw_pc) if isinstance(raw_pc, (int, float)) and raw_pc > 0 else None
    prev_close_ok = not approximated_pc or (
        stored_pc is not None and h.get('prev_close_date') == hk_prev_session)
    if approximated_pc:
        pc = stored_pc

    # 越界闸：current 必须落在本次行情自带的当日 [low, high] 内（同一条 gtimg 行，
    # 同源才有可比性 — 别拿可能陈旧的 h['day_low/high'] 残留值来判）。破位 = 供应商
    # 坏 tick（如 2026-06-15 03033 现价 4.5 跌破区间 [4.644,4.696]，与同标的 2x 的
    # 07226 +2.64% 方向相反）。非致命：照常写入但收集告警，刷新结束打印汇总，靠人工
    # 体检 / dashboard 异常卡兜底（kcn 不要单次 cron 即时推送告警）。
    lo_q, hi_q = q.get('l'), q.get('h')
    # 判据搬到 bar_checks（同一套容差、同一套定义），策略仍留在这里：告警不致命。
    breach = bar_checks.price_outside_quoted_range(c, lo_q, hi_q)
    if breach:
        range_warns.append(
            f"{code} {q.get('name','')[:6]}: current {c} 越出当日区间 "
            f"[{lo_q}, {hi_q}]（prev_close {pc}，疑似坏 tick — {breach}）")

    h['current_price']    = round(c, 3)
    h['current_value']    = round(c * shrs, 2)
    h['pnl_abs']          = round((c - cost) * shrs, 2)
    h['pnl_percent']      = round((c - cost) / cost * 100, 2) if cost else 0
    if not approximated_pc:
        h['prev_close'] = round(pc, 3)
        h['prev_close_date'] = hk_prev_session
    if prev_close_ok:
        h.pop('quote_incomplete', None)
        h.pop('quote_incomplete_prev_close', None)
    else:
        h['quote_incomplete'] = True
        h['quote_incomplete_prev_close'] = True

    amount, base, _ = day_pnl_basis(h, quote_day, current=c, market='hk')
    if base is None or base <= 0:
        h['today_change'] = None
        h['today_change_pct'] = None
    else:
        h['today_change'] = round(amount, 2)
        # With no new lot, keep the quote's percentage precision.
        if not prev_close_ok or any(
                t.get('action') == 'buy' and trade_session_date('hk', t) == quote_day
                for t in ledger_rows(h.get('trades'))):
            h['today_change_pct'] = round(amount / base * 100, 2) if base else 0
        else:
            h['today_change_pct'] = round(_pct(c, pc) if approximated_pc else q['dp'], 2)
    h.pop('today_change_abs', None)
    h.pop('quote_stale_asof', None)
    h['stock_name'] = q.get('name', h.get('stock_name', code))
    same_session = h.get('day_session_date') == quote_day
    h['day_session_date'] = quote_day
    if now_hkt.date().isoformat() == quote_day and (9, 0) <= (now_hkt.hour, now_hkt.minute) < (9, 30):
        h['quote_phase'] = 'opening_auction'
    else:
        h.pop('quote_phase', None)
    source = q.get('_src', 'Tencent')
    divergence = q.get('_divergence')
    if divergence:
        h['quote_divergence'] = dict(divergence)
        source += (f"(分歧 c {divergence['c_div_pct']}% / pc {divergence['pc_div_pct']}%)")
    else:
        # A new quote replaces the old verdict, including a single-source fallback.
        h.pop('quote_divergence', None)
    h['data_source'] = f"{source} {now_hkt.strftime('%b %d %H:%M HKT')}"
    # Fallback sources do not consistently expose board lots. Preserve a
    # prior verified lot when absent, but never invent a one-share HK lot.
    if q.get('lot_size'):
        h['lot_size'] = int(q['lot_size'])
    # Volume: Tencent primary carries traded volume (parts[6]); fallback
    # sources generally do not. Overwrite when present, else preserve the
    # prior verified value — never invent a volume.
    if q.get('volume'):
        h['volume'] = int(q['volume'])

    # 日内区间 — 仅当本次行情带 open/high/low 时覆盖（Tencent/东财有；stooq/yfinance
    # 没有）。同一场次缺字段时保留上次真值；换了场次就清掉，否则 integrity 的
    # PRICE_RANGE 和面板 Today's Range 会拿上一场的区间判今天的价（#3158，与美股
    # `_accumulate_day_range` 的 same_session 同一规则）。
    for key, field in (('o', 'day_open'), ('h', 'day_high'), ('l', 'day_low')):
        if q.get(key):
            h[field] = round(q[key], 3)
        elif not same_session:
            h.pop(field, None)

    pnl_s = '+' if h['pnl_abs'] >= 0 else ''
    # 没有可信前收时这一格就是空的，不拿别的数顶上（顶上去的那一刻它就
    # 和一个真的当日涨跌长得一模一样了）。
    day = h.get('today_change_pct')
    day_s = f"{day:+.2f}%" if isinstance(day, (int, float)) else "当日涨跌未知"
    print(f"  {code} {q.get('name','')[:6]:6s}  HK${c:.3f}  "
          f"({day_s})  "
          f"P&L: {pnl_s}HK${h['pnl_abs']:.0f} ({pnl_s}{h['pnl_percent']:.1f}%)")


def _hk_finalize_region(data, hk_key, region_before_fetch, active, hkt_str,
                        range_warns, missing, dry_run):
    us = data['portfolios'][hk_key]
    if range_warns:
        print("\n  ⚠️  当日区间越界告警（疑似坏 tick，请核对 / 用同标的 2x 验向）：", file=sys.stderr)
        for w in range_warns:
            print(f"     - {w}", file=sys.stderr)

    # Portfolio totals
    total_cost  = sum((_share_number(h.get('cost_basis')) or 0.0) * (_share_number(h.get('shares')) or 0.0)
                      for h in active)
    total_value = sum(carried_value(h) for h in active)
    total_pnl   = total_value - total_cost
    today_chg, _, _ = session_day_total(
        (holding_session(h, data.get('last_updated'), 'hk'),
         None if h.get('quote_stale_asof') else number(h.get('today_change')))
        for h in active
    )

    us['total_cost']          = round(total_cost, 2)
    us['total_current_value'] = round(total_value, 2)
    us['total_pnl']           = round(total_pnl, 2)
    us['total_pnl_percent']   = round(total_pnl / total_cost * 100, 2) if total_cost else 0
    us['today_total_change']  = round(today_chg, 2) if today_chg is not None else None

    # Refresh HK indices_snapshot (HSI/HSTECH) so dashboard Market Snapshot stays fresh.
    # build_dashboard normalizes "chg_pct" → "change_pct" downstream.
    try:
        idx_raw = fetch_indices()
        snap = {}
        for key, short in [('r_hkHSI', 'HSI'), ('r_hkHSTECH', 'HSTECH')]:
            if key in idx_raw:
                r = idx_raw[key]
                pc, dp = r.get('pc'), r.get('dp')
                snap[short] = {
                    'name':       r.get('label', short),
                    'price':      round(r['c'], 2),
                    'prev_close': round(pc, 2) if pc is not None else None,
                    'chg_pct':    round(dp, 3) if dp is not None else None,
                    'source':     f"Tencent qt.gtimg.cn {hkt_str}",
                }
        if snap:
            us['indices_snapshot'] = snap
    except Exception as e:
        print(f"  ⚠ HK indices snapshot failed (non-fatal): {e}")

    data['last_updated'] = hkt_str

    print(f"{'─'*60}")
    pnl_s = '+' if total_pnl >= 0 else ''
    print(f"  Total:   HK${total_value:>9,.0f}  (cost HK${total_cost:,.0f})")
    print(f"  P&L:     {pnl_s}HK${total_pnl:>8,.0f}  ({pnl_s}{total_pnl/total_cost*100:.1f}%)" if total_cost else "")
    today_text = f"HK${today_chg:>+9,.0f}" if today_chg is not None else "—"
    print(f"  Today:   {today_text}")

    if missing:
        print(f"  ⚠️  Failed: {', '.join(missing)}")

    if dry_run:
        print("  [dry-run] Not written.\n")
    else:
        from clawock.safe_io import mutate_json
        from clawock.portfolio.realized import recompute as recompute_realized
        recompute_realized(data)
        # 锁内重读、只覆盖自己拥有的 HK 区 + 顶层 last_updated 戳，保住并发
        # 写者(gold/us)的字段 [cut #2]（last_updated 是顶层键，别随 region-overlay 丢）。
        # 区内也一样：抓价期间落进本区的成交/现金不被抓价前那份读覆盖 (#2629)。
        from clawock.portfolio import region_merge
        mutate_json(PORTFOLIO_PATH, lambda d: region_merge.overlay(
            d, hk_key, region_before_fetch, data['portfolios'][hk_key],
            last_updated=data.get('last_updated')))
        print(f"  ✅ Saved → {PORTFOLIO_PATH}")

    print(f"{'═'*60}\n")


def update_hk_portfolio(dry_run: bool = False) -> Dict:
    with open(PORTFOLIO_PATH, encoding='utf-8') as f:
        data = json.load(f)

    hkt_tz = trading_calendar.HKT
    now_hkt = datetime.now(hkt_tz)
    hkt_str = now_hkt.strftime('%Y/%m/%d %H:%M HKT')

    hk_key, us = region_book(data, 'HK')
    region_before_fetch = copy.deepcopy(us)
    active = active_and_zero_closed(us)
    codes = [h['ticker'] for h in active]

    print(f"\n{'═'*60}")
    print(f"  HK Portfolio Price Refresh   {now_hkt.strftime('%Y-%m-%d %H:%M HKT')}")
    print(f"  Holdings: {', '.join(codes)}")
    print(f"{'═'*60}")

    quotes = fetch_hk_quotes(codes)
    print(f"  Fetched {len(quotes)}/{len(codes)} prices from Tencent gtimg")

    quote_day = _hk_quote_session(now_hkt).isoformat()
    missing = [
        code for code in codes
        if code not in quotes or (
            quotes[code].get('stale_asof')
            or (quotes[code].get('asof_date') is not None
                and quotes[code].get('asof_date') != quote_day)
        )
    ]
    if missing:
        # Fail before mutating/persisting the leg: partial totals understate assets.
        raise RuntimeError('HK quote refresh incomplete: ' + ', '.join(missing))

    # A prior close belongs to the PRIOR HK session, never today. Stamping
    # today_date here (the old behaviour) produced holdings whose
    # prev_close_date equalled the session date — an impossible state that also
    # switched off integrity's STALE_PRICE gate for exactly the rows that needed
    # it. Align with the US path (us_quotes.py) and use the HK trading calendar.
    # On a closed day the quote itself is the last completed session's close and
    # its `pc` the close before that, so fold the closed day back first (the
    # same two folds as `us_quotes._us_quote_session_date`); one fold alone
    # stamps the prior close with the quote's own session (#2270).
    hk_prev_session = _hk_prev_close_session(now_hkt).isoformat()
    updated, missing, range_warns = [], [], []

    for h in active:
        code = h['ticker']
        q = quotes.get(code)
        if not q:
            missing.append(code)
            continue

        if _hk_apply_quote(h, q, now_hkt, hk_prev_session, range_warns) is False:
            missing.append(code)
            continue
        updated.append(code)

    if updated:
        us['last_updated'] = hkt_str
    _hk_finalize_region(data, hk_key, region_before_fetch, active, hkt_str,
                        range_warns, missing, dry_run)
    return data


# ── analysis report ───────────────────────────────────────────────────────────

def print_report(data: Dict, news_map: Optional[Dict[str, List]] = None):
    hkt_tz = trading_calendar.HKT
    now_hkt = datetime.now(hkt_tz)

    _, us = region_book(data, 'HK')
    active  = [h for h in us['holdings'] if (_share_number(h.get('shares', 0)) or 0) > 0]

    # Indices
    indices = fetch_indices()

    total_cost  = us.get('total_cost', 0)
    total_value = us.get('total_current_value', 0)
    total_pnl   = us.get('total_pnl', 0)
    today_chg   = today_pnl_for_session(us, now_hkt.date().isoformat(), 'hk')

    print(f"\n{'═'*62}")
    print(f"  港股持仓分析   {now_hkt.strftime('%Y-%m-%d %H:%M HKT')}")
    print(f"{'═'*62}")

    # Index line
    idx_parts = []
    for key in ('r_hkHSI', 'r_hkHSTECH'):
        if key in indices:
            idx = indices[key]
            dp = idx['dp']
            change = f'{dp:+.2f}%' if dp is not None else '涨跌未知'
            idx_parts.append(f"{idx['label']} {idx['c']:,.0f}（{change}）")
    if idx_parts:
        print("  指数：" + "  |  ".join(idx_parts))

    pnl_s = '+' if total_pnl >= 0 else ''
    print(f"  总市值:  HK${total_value:>10,.0f}  (成本 HK${total_cost:,.0f})")
    print(f"  浮盈亏:  {pnl_s}HK${total_pnl:>9,.0f}  ({pnl_s}{total_pnl/total_cost*100:.1f}%)" if total_cost else "")
    today_s = f"HK${today_chg:>+10,.0f}" if today_chg is not None else "—"
    print(f"  今日:    {today_s}")

    print(f"{'─'*62}")
    print(f"  {'代码':6s} {'名称':8s} {'现价':>8} {'今日':>7} {'成本':>8} {'浮盈':>8} 信号")
    print(f"  {'─'*6} {'─'*8} {'─'*8} {'─'*7} {'─'*8} {'─'*8} {'─'*6}")

    for h in active:
        code  = h['ticker']
        name  = h.get('stock_name', code)[:6]
        price = h.get('current_price', 0)
        dp    = session_change_pct(h)
        cost  = h.get('cost_basis', 0)
        pnl_p = h.get('pnl_percent') or 0
        sig   = signal(h)
        pnl_s = '+' if pnl_p >= 0 else ''
        dp_s  = _day_text(dp, 2)
        print(f"  {code:6s} {name:8s} HK${price_text(price, '>6.3f')} {dp_s:>7} HK${price_text(cost, '>5.2f')} {pnl_s}{pnl_p:>6.1f}% {sig}")

    print(f"{'─'*62}")
    print()

    # Detailed signals + news
    print("  详细信号")
    print(f"  {'─'*58}")
    for h in active:
        sig   = signal(h)
        dp    = session_change_pct(h)
        pnl   = h.get('pnl_percent') or 0
        name  = h.get('stock_name', h['ticker'])[:8]
        price = h.get('current_price', 0)
        code  = h['ticker']
        articles = (news_map or {}).get(code, [])
        sentiment = news_sentiment(articles) if articles else ''

        print(f"  {sig} [{code}] {name}  HK${price_text(price, '.3f')}  今日{_day_text(dp)}  浮盈{pnl:+.1f}%")
        notes = []
        if dp is not None and abs(dp) >= 5:
            notes.append(f"今日{'大涨' if dp is not None and dp > 0 else '大跌'} {_day_text(dp)}")
        if pnl >= 50:
            notes.append(f"浮盈 {pnl:.0f}%，可考虑减仓")
        if pnl <= -15:
            notes.append(f"浮亏 {pnl:.0f}%，关注止损")
        if is_leveraged_holding(h):
            notes.append("2x 杠杆 ETF，波动放大")
        for n in notes:
            print(f"     · {n}")
        if articles:
            senti_label = {'positive': '偏正面', 'negative': '偏负面', 'neutral': '中性', 'unknown': '未知'}.get(sentiment, sentiment)
            print(f"     · 新闻 {len(articles)} 条，情绪 {senti_label}")
            for a in articles[:2]:
                headline = a.get('headline', '')[:55]
                source   = a.get('source', '')
                print(f"       → {headline}  [{source}]")

    # Risk summary
    lev_value = sum(carried_value(h) for h in active
                    if is_leveraged_holding(h))
    lev_pct = lev_value / total_value * 100 if total_value else 0
    loss_count = sum(1 for h in active if (h.get('pnl_percent') or 0) < 0)

    print(f"  {'─'*58}")
    print("  风险摘要")
    print(f"  2x杠杆ETF敞口:  {lev_pct:.1f}%  (HK${lev_value:,.0f})")
    print(f"  亏损持仓:       {loss_count}/{len(active)} 只")
    print(f"{'═'*62}\n")


# ── WeChat-friendly report (mobile/chat format) ───────────────────────────────

_HK_SIGNAL_LEVELS = {
    'ALERT': 'ALERT',
    'WATCH': 'WATCH',
    'TRIM': 'TRIM',
    'STOP?': 'STOP',
}


def build_wechat_payload(
    data: Dict,
    news_map: Optional[Dict[str, List]] = None,
    *,
    md_table: bool = True,
    indices: Optional[Dict] = None,
    now_hkt: Optional[datetime] = None,
) -> Dict:
    """Build structured HK analyzer payload so card renderers never parse text."""
    hkt_tz = trading_calendar.HKT
    now = now_hkt or datetime.now(hkt_tz)
    _, hk = region_book(data, 'HK')
    active = [h for h in hk['holdings'] if (_share_number(h.get('shares', 0)) or 0) > 0]
    idx_data = fetch_indices() if indices is None else indices

    total_cost = hk.get('total_cost', 0)
    total_value = hk.get('total_current_value', 0)
    total_pnl = hk.get('total_pnl', 0)
    today_chg = today_pnl_for_session(hk, now.date().isoformat(), 'hk')
    pnl_pct = total_pnl / total_cost * 100 if total_cost else 0

    idx_bits = []
    for key, label in [('r_hkHSI', '恒指'), ('r_hkHSTECH', '恒科')]:
        if key in idx_data:
            idx = idx_data[key]
            dp = idx['dp']
            arrow = '▲' if dp is not None and dp >= 0 else '▼'
            change = f'{arrow}{abs(dp):.2f}%' if dp is not None else '涨跌未知'
            idx_bits.append(f"{label} {idx['c']:,.0f} {change}")

    holdings_table: List[str] = []
    if md_table:
        from clawock.adapters.mobile import render_holdings_table
        rows = [{
            'code':      h['ticker'],
            'shares':    h.get('shares', 0),
            'cost':      h.get('cost_basis'),
            'price':     h.get('current_price', 0),
            'today_pct': session_change_pct(h),
            'pnl_pct':   h.get('pnl_percent') or 0,
            'pnl_abs':   h.get('pnl_abs') or 0,
        } for h in active]
        holdings_table = render_holdings_table(rows, currency='HKD')

    signals_out: List[Dict] = []
    for h in active:
        sig = signal(h)
        if 'HOLD' in sig and 'HOLD+' not in sig:
            continue
        kind = sig.split()[-1] if sig else ''
        signals_out.append({
            'kind': kind,
            'level': _HK_SIGNAL_LEVELS.get(kind, ''),
            'ticker': h['ticker'],
            'name': h.get('stock_name') or h['ticker'],
            'today_pct': session_change_pct(h),
            'pnl_pct': h.get('pnl_percent') or 0,
            'reasons': [],
        })

    lev_value = sum(carried_value(h) for h in active if is_leveraged_holding(h))
    lev_pct = lev_value / total_value * 100 if total_value else 0
    loss_count = sum(1 for h in active if (h.get('pnl_percent') or 0) < 0)

    from clawock.market_data.analysis_text import clean_headline
    news_out: List[Dict] = []
    for code, articles in (news_map or {}).items():
        if not articles:
            continue
        senti = news_sentiment(articles)
        titles = [hl for a in articles[:2] if (hl := clean_headline(a.get('headline', '')))]
        news_out.append({
            'ticker': code,
            'sentiment': senti,
            'mark': {'positive': '✅', 'negative': '⚠️', 'neutral': ''}.get(senti, ''),
            'count': len(articles),
            'titles': titles,
        })

    return {
        'market': 'hk',
        'title': f"🇭🇰 港股盯盘 | {now.strftime('%m/%d %H:%M HKT')}",
        'indices': ['  '.join(idx_bits)] if idx_bits else [],
        'summary': {
            'currency': 'HKD',
            'today_pnl': today_chg,
            'market_value': total_value,
            'total_pnl': total_pnl,
            'total_pnl_pct': pnl_pct,
            'realized_pnl': None,
            'loss_count': loss_count,
            'active_count': len(active),
            'leverage_label': '2x杠杆',
            'leverage_pct': lev_pct,
        },
        'holdings_table': holdings_table,
        'holdings': [
            {
                'ticker': h['ticker'],
                'name': h.get('stock_name') or h['ticker'],
                'price': h.get('current_price'),
                'today_pct': session_change_pct(h),
                'pnl_pct': h.get('pnl_percent') or 0,
            }
            for h in active
        ],
        'signals': signals_out,
        'news': news_out,
    }


def print_wechat_report(
    data: Dict,
    news_map: Optional[Dict[str, List]] = None,
    md_table: bool = False,
    *,
    indices: Optional[Dict] = None,
    now_hkt: Optional[datetime] = None,
):
    """Compact mobile-friendly format for WeChat/Telegram delivery.

    md_table=True: holdings rendered as markdown table (intraday cron via
    `--md-table`); briefings keep ASCII single-column form.
    """
    hkt_tz = trading_calendar.HKT
    now_hkt = now_hkt or datetime.now(hkt_tz)

    _, us = region_book(data, 'HK')
    active  = [h for h in us['holdings'] if (_share_number(h.get('shares', 0)) or 0) > 0]
    indices = fetch_indices() if indices is None else indices

    total_cost  = us.get('total_cost', 0)
    total_value = us.get('total_current_value', 0)
    total_pnl   = us.get('total_pnl', 0)
    today_chg   = today_pnl_for_session(us, now_hkt.date().isoformat(), 'hk')
    pnl_pct     = total_pnl / total_cost * 100 if total_cost else 0

    lines: List[str] = []

    # Header
    lines.append(f"🇭🇰 港股盯盘 | {now_hkt.strftime('%m/%d %H:%M HKT')}")

    # Indices
    idx_bits = []
    for key, emoji in [('r_hkHSI','恒指'), ('r_hkHSTECH','恒科')]:
        if key in indices:
            idx = indices[key]
            dp = idx['dp']
            arrow = '▲' if dp is not None and dp >= 0 else '▼'
            change = f'{arrow}{abs(dp):.2f}%' if dp is not None else '涨跌未知'
            idx_bits.append(f"{emoji} {idx['c']:,.0f} {change}")
    if idx_bits:
        lines.append('  ' + '  '.join(idx_bits))

    # Totals — single line so LLM doesn't reformat 3-line→1-line (verbatim violation)
    pnl_sign   = '+' if total_pnl  >= 0 else ''
    lines.append('')
    lines.append(
        f"📊 市值 HK${total_value:,.0f}"
        f" | 浮盈 {pnl_sign}{total_pnl:,.0f} ({pnl_sign}{pnl_pct:.1f}%)"
        f" | 今日 {price_text(today_chg, '+,.0f')}"
    )

    # Holdings list
    lines.append('')
    if md_table:
        # 7-col visual-width-aligned markdown table — works on raw monospace
        # Narrow messaging clients and desktop use the same visual widths.
        # for the why (CJK chars = 2 visual width, fixed widths per col).
        from clawock.adapters.mobile import render_holdings_table
        rows = [{
            'code':      h['ticker'],
            'shares':    h.get('shares', 0),
            'cost':      h.get('cost_basis'),
            'price':     h.get('current_price', 0),
            'today_pct': session_change_pct(h),
            'pnl_pct':   h.get('pnl_percent') or 0,
            'pnl_abs':   h.get('pnl_abs') or 0,
        } for h in active]
        lines.extend(render_holdings_table(rows, currency='HKD'))
    else:
        for h in active:
            code  = h['ticker']
            name  = h.get('stock_name') or code
            price = h.get('current_price', 0)
            dp    = session_change_pct(h)
            pnl_p = h.get('pnl_percent') or 0
            pnl_emoji = '🟢' if pnl_p >= 0 else '🔴'
            lines.append(f"{pnl_emoji} {code} {name}  {price_text(price, '.3f')}  {_day_text(dp)}  浮{pnl_p:+.1f}%")

    # Actionable signals only (skip plain HOLD)
    alerts: List[str] = []
    for h in active:
        sig = signal(h)
        if 'HOLD' in sig and 'HOLD+' not in sig:
            continue
        dp    = session_change_pct(h)
        pnl   = h.get('pnl_percent') or 0
        name  = h.get('stock_name') or h['ticker']
        alerts.append(f"  {sig} {h['ticker']} {name} | 今日{_day_text(dp)} 浮{pnl:+.1f}%")
    if alerts:
        lines.append('')
        lines.append('⚠️ 信号')
        lines.extend(alerts)

    # Risk
    lev_value = sum(carried_value(h) for h in active
                    if is_leveraged_holding(h))
    lev_pct = lev_value / total_value * 100 if total_value else 0
    loss_count = sum(1 for h in active if (h.get('pnl_percent') or 0) < 0)
    lines.append('')
    lines.append(f"📉 亏损持仓 {loss_count}/{len(active)}  |  2x杠杆敞口 {lev_pct:.0f}%")

    # News — only show stocks with non-empty results, max 2 headlines each
    from clawock.market_data.analysis_text import clean_headline
    news_lines: List[str] = []
    for code, articles in (news_map or {}).items():
        if not articles:
            continue
        senti = news_sentiment(articles)
        senti_emoji = {'positive':'📰✅','negative':'📰⚠️','neutral':'📰'}.get(senti, '📰')
        news_lines.append(f"{senti_emoji} {code} ({len(articles)}条)")
        for a in articles[:2]:
            headline = clean_headline(a.get('headline', ''))
            if headline:
                news_lines.append(f"   · {headline}")
    if news_lines:
        lines.append('')
        lines.append('📰 新闻')
        lines.extend(news_lines)

    print('\n'.join(lines))


# ── CLI ───────────────────────────────────────────────────────────────────────

def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    no_fetch = '--no-fetch' in argv
    dry_run  = '--dry-run'  in argv
    no_news  = '--no-news'  in argv
    wechat   = '--wechat'   in argv
    md_table = '--md-table' in argv
    json_out = None
    if '--json-out' in argv:
        idx = argv.index('--json-out')
        if idx + 1 < len(argv):
            json_out = argv[idx + 1]

    if no_fetch:
        with open(PORTFOLIO_PATH, encoding='utf-8') as f:
            data = json.load(f)
        if not wechat:
            print("  [--no-fetch] Using cached prices.")
    else:
        # In wechat mode, suppress the verbose progress prints but still write file
        if wechat:
            import io, contextlib
            _buf = io.StringIO()
            with contextlib.redirect_stdout(_buf):
                data = update_hk_portfolio(dry_run=dry_run)
        else:
            data = update_hk_portfolio(dry_run=dry_run)

    # Fetch news (unless --no-news)
    news_map: Dict[str, List] = {}
    if not no_news:
        keys = load_api_keys()
        finnhub_key = keys.get('FINNHUB_API_KEY', '')
        _, hk_book = region_book(data, 'HK')
        active_codes = [h['ticker'] for h in hk_book['holdings']
                        if (_share_number(h.get('shares', 0)) or 0) > 0]
        if finnhub_key:
            if not wechat:
                print("  [新闻] Finnhub 7天新闻...")
            # Up to three symbol spellings × 12 s per code: codes side by side.
            fetched = fanout.each(get_finnhub_news, active_codes, finnhub_key)
            for code, articles in zip(active_codes, fetched):
                news_map[code] = articles
                if not wechat:
                    print(f"    {code}: {len(articles)} 条")
        elif not wechat:
            print("  [新闻] 未找到 FINNHUB_API_KEY，跳过新闻")

    if wechat:
        now_hkt = datetime.now(trading_calendar.HKT)
        indices = fetch_indices()
        if json_out:
            from clawock.safe_io import safe_write_json
            payload = build_wechat_payload(
                data, news_map, md_table=md_table, indices=indices, now_hkt=now_hkt,
            )
            safe_write_json(json_out, payload)
        print_wechat_report(data, news_map, md_table=md_table, indices=indices, now_hkt=now_hkt)
    else:
        print_report(data, news_map)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
