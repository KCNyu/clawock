#!/usr/bin/env python3
"""统一数据体检闸 — 把历史上零散踩过的「数字 bug」固化成一道自动门。

背景（见 MEMORY）：本仓库每次数据事故都靠事后单点补 + 我手动跑「数字体检套路」，
知识散在各 fetcher 和记忆里。本脚本把这些不变量收进一处，每次 preflight / 发布前跑，
硬违规（ERROR）阻止发布、软违规（WARN）标红留痕但不拦。输出 assets/data/integrity_report.json。

完整对账逻辑：portfolio.json 每个「派生数字」都能从源头(shares/current_price/
cost_basis/prev_close/trades[])复原，且都有一道闸守着。计算链：
  current_price → current_value(VALUE_LEG) → TCV(TCV_SUM) → total_pnl(PNL_TOTAL)
  cost_basis(COST_BASIS) → total_cost(COST_TOTAL) ↗        → total_pnl_percent(PNL_PCT)
  prev_close → today_change(TODAY_LEG) → today_total_change(TODAY_TOTAL)
  trades[] → realized_pnl(REALIZED_SUM) / cost_basis(COST_BASIS) / cash(CASH_RECON)

固化的不变量（每条都对应一次真实事故或链上一环）：
  VALUE_LEG      每只 current_value == shares×current_price               ERROR
  TCV_SUM        total_current_value == Σ(活跃持仓 current_value；首次报价前
                 按成本 shares×cost_basis，与行情写入方同一口径）        ERROR
                 → 手工 T+0 卖出漏重算 TCV → equity 假新高 / 回撤归零（3a68822）
  COST_TOTAL     total_cost == Σ(活跃持仓 shares×cost_basis)             ERROR
  PNL_TOTAL      total_pnl == total_current_value − total_cost           ERROR
  PNL_PCT        total_pnl_percent == total_pnl/total_cost×100           WARN
  COST_ZERO      活跃持仓 cost_basis≠0（收益率无定义，0% 是伪精度）      ERROR
  COST_INVALID   活跃持仓 cost_basis>0（负成本使总成本变负、盈亏反向放大） ERROR
  COST_MISSING   活跃持仓 cost_basis 可读成数值（漏填会让成本/盈亏静默缺项） ERROR
  QUOTE_MISSING  活跃持仓没有 current_price：逐只闸全部跳过它，市值按行内
                 current_value 或成本计入，点名等行情刷新（#2967）       WARN
  SHARES_MISSING 每行 shares 有数值（缺失既不算活跃也不算清仓，逐只与
                 总额闸全部跳过它）                                      ERROR
  SHARES_INVALID 每行 shares 是非负的 JSON 数字（负数同样被合计跳过；
                 数字字符串/布尔会让下游裸比较崩掉）                    ERROR
  NUMERIC_INVALID 每行其余数值叶（cost_basis/current_price/day_low…）
                 若存在则是 JSON 数字（数字字符串过得了 float()，
                 面板构建按原值 round 会崩）                            ERROR
  TRADE_NUMERIC_INVALID 每笔成交的 shares/price/realized_pnl 若存在则是
                 JSON 数字（面板成交轨迹与 clawock realized 按原值算术）  ERROR
  PNL_LEG        每只 pnl_abs == shares×(current − cost)                 WARN
  TODAY_LEG      每只 today_change == 按批当日盈亏（旧股按前收、本 session 买入按成交价） ERROR
  TODAY_TOTAL    today_total_change == Σ(最近场次活跃持仓 today_change)          WARN
  CASH_RECON     cash == cash_reconciled基线 + Σ(此后trades现金流) + 存取款 ERROR
                 → 加仓记进仓位漏扣现金 → 双计（修复命令：clawock cash）
  PRICE_RANGE    current_price ∈ [day_low, day_high]                     WARN
                 → 03033 坏 tick 4.5 跌破 [4.644,4.696]（e54bc54）
  LEV_DIRECTION  同标的 2x 与 1x 的 today_change_pct 同号                WARN
                 → 杠杆 ETF 反号坏 tick（07226 vs 03033）
  FX_TAG         us 区 currency==USD、hk 区 currency==HKD                 ERROR
                 → HKD+USD 不能直接相加（`clawock fx` 铁律）
  STALENESS      data_source / 报价场次不早于上一交易日                   WARN
                 → 休市日写 stale 价当新 session（cac6222）
  STALE_PRICE    current_price ≠ 上一交易日 prev_close（四位小数）         WARN
                 → 上面每一条闸校的都是「内部算术自洽」或「时间戳标签」，
                   而 stale 报价是自洽的：Nasdaq lastSalePrice 回退到昨收后
                   today_change==0、TODAY_LEG 精确成立、data_source 戳还是今天
                   → 全绿放行。2026-07-27 PLTU 账面 0.00%（实为 +6.3%）、
                   SKHY 账面 -0.31%（实为 -6.2%）就是这么过闸的。
                   两个独立价格四位小数完全相等 ≈ 不可能，本身即是最强判据。
报告里还有一段 quote_sources（不是闸，是台账）：逐区列出每只活跃持仓的报价
provider 与去重计数。降级取回来的价与健康价在算术上完全一致，唯一的差别是
data_source 里的 provider 名，而在这之前没有任何消费者读过那个名字 —— 于是
「取到了价」和「主源还活着」是同一件事（#1116）。刻意不做成 WARN：实测
2026-08-19..28 美股整本账天天走 Finnhub（Nasdaq 的 /info 端点不带前收，
_quote_is_complete 因此弃用它——链在正常工作），逐日报警只会喂出一条没人看的
黄灯。真正的降级另有其闸：报价源给不出前收 → `quote_incomplete_prev_close`
→ STALE_PRICE（日内区间缺失则走 `quote_incomplete_range`，措辞分开）。
  QUOTE_DIVERGENCE 港股 Tencent/Eastmoney 现价或前收偏差 >1%             WARN
  PREV_CLOSE_SESSION prev_close == memory/bars 在 prev_close_date 那天的收盘  WARN
                 → 休市日抓价把前收日盖成报价自己那一场（#2270）
  LEDGER_ROW_INVALID trades[] / cash_adjustments[] 每行是 JSON 对象          ERROR
                 → 一行裸字符串曾让整道闸抛异常、五个消费方全哑（#2273）
  REALIZED_SUM   realized_pnl ≈ Σ(trades 里 realized_pnl)                WARN
  COST_BASIS     trades 账本完整(净股==shares)时 cost_basis==移动加权价  ERROR
                 → 算均价漏冲减 T+0 卖出 → 把已卖低价买单留在分母,均价偏低
                   (SPCH 18.07 vs 券商 18.38；只在账本可验证时拦,不误伤半账本)
  US_ASOF        活跃美股共享单一 session 日期（避免跨天双计）            ERROR
                 → 同一 US session 落进两个 HK 日期快照（fd86a53）
  TRUE_PRINCIPAL true_principal（峰值净投入）≥ 当前净投入(cost−realized)   WARN
                 → 手填本金常量过期 → 「净本金回报率」分母失真而虚高
  SHARE_LEDGER   trades[] 净股 == shares（账本能当股数账本重放）           WARN
                 → 九只持仓建仓早于账本，replay 差一个常数且事后无从恢复；
                   #455 的 realized_as_of 同日 tie-break 对着负余额永远为假，
                   一笔真实清仓被丢出发布的权益曲线（那里钳零是打补丁）。
                   判据是「缺失股数」不是「余额转负」：再卖一笔只让低点更深、
                   改不了缺多少，而 07226 缺 5200 股却一次都没转负。

  BOOK_GATE_CONFIG 配置市场/币种/现金映射必须覆盖实际账本                ERROR
                 → 未知市场、未知账本、缺失/冲突的映射拒绝发布，不能静默跳过
  BAR_STALENESS canonical bar 最新场次必须追上独立交易日历               WARN
                 → 整腿/空库同样可见，面板 healthy=false；不阻断产品投递
  PREV_CLOSE_COVERAGE 前收核验缺少 canonical bar 时计数并点名             WARN

  BAR_COVERAGE   每只票的 canonical bar 覆盖它那条腿最近的每个 session     WARN
                 → 结构闸拒掉的 bar 不入库：RKLX 2026-10-05 腾讯给的 high 低于
                   open，那一格就空着，两条决策读成 bar_missing，而体检只把它数进
                   BAR_CONFLICT 的 impossible_bar 计数（#2654）

用法：
  clawock integrity [portfolio.json]   # 默认 workspace 根 portfolio.json
  退出码：0=全过或仅 WARN；2=有 ERROR（调用方应阻止发布/投递）
"""
import argparse
import copy
import json
import math
import pathlib
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from clawock.paths import portfolio_path as book_path, snapshots_dir
from clawock.bar_conflicts import BENIGN_KINDS, classify_conflict
from clawock.workspace import workspace_root
from clawock.sessions import hkt_today, is_trading_day, latest_completed_session

def out_path() -> Path:
    """Resolved per call so `CLAWOCK_WORKSPACE` reaches it (#816); frozen at
    import, a test writing a report landed it in the real checkout."""
    return workspace_root() / 'assets' / 'data' / 'integrity_report.json'

from clawock.instruments import INSTRUMENTS
from clawock.portfolio.math import (
    CashInputError,
    cash_adjustment_kind,
    active_holdings as _active,
    carried_value as _carried_value,
    derive_cash,
    day_pnl_basis,
    holding_session,
    session_day_total,
    session_change_pct,
    ledger_date as _ledger_date,
    ledger_rows as _ledger_rows,
    moving_average_cost as _moving_avg_cost,
    number as _num,
    trade_cashflow_after as _trade_cashflow_after,  # noqa: F401 — re-exported for tests
)

from clawock.safe_io import safe_write_json

try:
    from clawock import sessions as tc
except Exception:
    tc = None

# 同标的 1x/2x 对，用于方向交叉验证（两只都在持仓时才比）。
HSTECH_SIBLINGS = {
    symbol for symbol, meta in INSTRUMENTS.items()
    if meta['region'] == 'HK' and meta['venue'] == 'HKEX' and meta['factor'] == 'HSTECH'
}

# 容差
TCV_TOL = 1.0      # 货币单位（HKD/USD），手工记账小数误差
PCT_TOL = 0.5      # pnl_abs 重算容差（货币单位）
RANGE_TOL = 0.005  # current 越界容忍 0.5%（收盘集合竞价/盘后微动）
# Per-holding numbers the dashboard rounds as-is (`publish.dashboard.trim_holding`).
NUMERIC_LEAVES = ('cost_basis', 'current_price', 'current_value', 'prev_close',
                  'day_low', 'day_high', 'today_change', 'today_change_pct',
                  'pnl_abs', 'pnl_percent')
# Per-fill numbers consumers use as-is (`dashboard.build_decision_traces`,
# `realized` totals and `:g` formatting).
TRADE_NUMERIC_LEAVES = ('shares', 'price', 'realized_pnl')
REGION_NUMERIC_TEXT = frozenset({
    'cash_usd', 'cash_hkd', 'cash_reconciled', 'true_principal', 'realized_pnl',
    'total_current_value', 'total_cost', 'total_pnl', 'total_pnl_percent',
    'today_total_change',
})


def _last_session(market):
    """最近一个**已收盘**交易日的 ISO 字符串；日历不可用时返回 None。

    以前这里用 `date.today()`（宿主本地日期）并且**把今天算成已完成**，于是从午夜
    到该市场真正产出报价之间，持有着「最新真实收盘价」的持仓每一只都会被判 stale。
    美股腿的报价约 21:30 HKT 才到，也就是**每个交易日约 21 小时都在误报**。
    天天喊狼的闸等于没有闸——真 stale 那次没人会多看一眼。

    现在和面板、决策信号走同一个日历函数：市场本地时区、17:00 之后才认今天。
    """
    if tc is None:
        return None
    try:
        session = tc.latest_completed_session(market)
    except Exception:
        return None
    return session.isoformat() if session else None


def _extract_iso(s, *, ref=None):
    """从 data_source / last_updated 文本里抠出 YYYY-MM-DD 或 Mon D 之类的日期。"""
    if not s:
        return None
    import re
    m = re.search(r'(\d{4})[/-](\d{1,2})[/-](\d{1,2})', str(s))
    if m:
        y, mo, d = (int(g) for g in m.groups())
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            return None
    # "May 8, 2026" / "Jun 18"
    for fmt in ('%b %d, %Y', '%b %d %Y', '%B %d, %Y'):
        m = re.search(r'[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}', str(s))
        if m:
            try:
                return datetime.strptime(m.group(0), fmt).date().isoformat()
            except ValueError:
                continue
    # The HK quote writer uses "Tencent Sep 28 13:33 HKT" without a year.
    # Resolve it to the latest such date no later than the market-local day.
    m = re.search(r'\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+'
                  r'(\d{1,2})\s+\d{2}:\d{2}\s+HKT\b', str(s))
    if m and ref is not None:
        month = datetime.strptime(m.group(1), '%b').month
        day = int(m.group(2))
        try:
            candidate = date(ref.year, month, day)
            if candidate > ref:
                candidate = date(ref.year - 1, month, day)
            return candidate.isoformat()
        except ValueError:
            return None
    return None


# 主源：报价链第一档。其余档都能取到价——那正是问题：降级后的账本在算术上
# 自洽，唯一的差别是 data_source 里的 provider 名。
PRIMARY_QUOTE_SOURCE = {'us': ('Nasdaq API',), 'hk': ('Tencent',)}


def _quote_provider(data_source):
    """data_source 形如 "Tencent+Eastmoney Aug 28 15:32 HKT" → provider 段。

    时间戳部分由各 fetcher 自己格式化，provider 段永远在最前，所以按第一个
    "月 日" 之前切；切不出来就整串当 provider（宁可多报一次也不要漏报）。
    """
    text = str(data_source or '').strip()
    if not text:
        return None
    import re
    m = re.search(r'\s+(?:\d{4}[/-]\d{1,2}|[A-Za-z]{3}\s+\d{1,2}|\d{1,2}:\d{2})', text)
    return (text[:m.start()] if m else text).strip() or None


def _prev_snapshot_cash(region, field):
    """Most recent prior snapshot's cash for <region>.<field> as (value, snap_date),
    or None. Used to fat-finger-check manual cash edits (a digit typo shows up as a
    big jump vs. the last published snapshot). The date lets CASH_SANITY subtract any
    deposits/withdrawals logged *after* that snapshot so a confirmed cash move isn't
    misread as a typo."""
    snaps = sorted(snapshots_dir().glob('*.json'))
    today = hkt_today().isoformat()
    for f in reversed(snaps):
        if f.stem >= today:          # skip a snapshot already written for today
            continue
        try:
            d = json.loads(f.read_text())
            v = (d.get('portfolios', {}).get(region, {}) or {}).get(field)
            n = _num(v)
            if n is not None:
                return n, f.stem
        except Exception:
            continue
    return None


# 账本不完整、已知且已签收的持仓：(区, ticker) → 缺失的建仓股数。
#
# **现在是空的，而且这是这张表的成功状态，不是它失效了。** 九只(#456)在 2026-08-10
# 补上了 reconstructed 建仓分录：kcn 在 clawock 之前就持有它们，所以缺的不是漏记，
# 是账本本身从半路开始。补完九只全部 replay 归零，名单随之清空。
#
# 留着这个机制而不是删掉：它现在守的是「不许再出现第十只」。空表让这道闸变得
# 什么都扫不出来，所以反空转的责任全部压在
# tests/test_share_ledger_completeness.py 对真账本的断言上——那里要求扫到的账本
# 数量不为零、且每一份都能重放。表空了以后，那个断言才是唯一还在证明这道闸活着的
# 东西，删了它这道闸就会永远报绿。
#
# 判据仍然记「缺失股数」而不是「余额转负的日期」：只有前者稳定，再卖一笔会让负值
# 低点更深却改不了缺多少。当初 07226 缺 5200 股却一次都没转负，用「转负」筛就看不见。
KNOWN_INCOMPLETE_LEDGERS = {}
SHARE_TOL = 1e-6


def ledger_deficit(holding):
    """当前 shares 与 trades[] replay 净股之差 —— 即「没记进账本的建仓股数」。

    0 表示这份 trades[] 可以当股数账本重放；>0 表示缺买入；<0 表示多记了买入。
    没有 trades[] 的持仓返回 0：它根本没有可重放的清单（建仓早于账本），
    对它报警只会把真正的九个埋进噪音里。
    """
    trades = holding.get('trades') or []
    if not trades:
        return 0.0
    _, net = _moving_avg_cost(trades)
    return (_num(holding.get('shares')) or 0) - net


def check_share_ledgers(portfolios):
    """SHARE_LEDGER：trades[] 能不能当股数账本重放。

    不影响钱：每笔卖出自带 realized_pnl，账面合计分毫不差，钱闸绿是对的。
    代价是任何「按 trades[] 重放股数」的消费者都会拿到一个差了常数的结果，而且
    那个常数事后无从恢复——#455 就是这么被咬的：realized_as_of 的同日 tie-break
    问「快照是否已降到卖出后的余额」，对着 -5 的余额永远为假，于是一笔真实的清仓
    被从发布出去的权益曲线里丢掉了。那里的钳零是正确的局部修法，但它是在给这条
    缺陷打补丁。

    WARN 而非 ERROR：钱是对的，拦发布会让一个不损坏数字的历史遗留问题挡住投递，
    而这正是 detect-but-never-silence 反对的那种降级的镜像——要看得见，不要拦。

    只报一件事：缺口没被签收。「名单活得比问题久」和「闸扫了 0 份账本」这两条
    同样重要，但它们都不能做成运行时 finding——全现金 / 只有黄金的账本本来就没有
    可重放的清单，合成 fixture 又常借用真 ticker，两者都会让这个码变成噪音，
    而一个总在响的码等于没有码。它们改由 tests/test_share_ledger_completeness.py
    对着**真账本**断言：九条每条都得还在、还带 trades[]、缺口还等于签收的数字。
    """
    findings = []
    for region, port in (portfolios or {}).items():
        if not isinstance(port, dict):
            continue
        for h in _ledger_rows(port.get('holdings')):
            if not (h.get('trades') or []):
                continue
            ticker = h.get('ticker')
            try:
                deficit = ledger_deficit(h)
            except CashInputError as exc:
                findings.append({'code': 'SHARE_LEDGER', 'level': 'ERROR', 'region': region,
                                 'ticker': ticker, 'msg': str(exc)})
                continue
            known = KNOWN_INCOMPLETE_LEDGERS.get((region, ticker))
            if abs(deficit) > SHARE_TOL:
                if known is None:
                    findings.append({
                        'code': 'SHARE_LEDGER', 'level': 'WARN', 'region': region,
                        'ticker': ticker,
                        'msg': f'{ticker} shares={_num(h.get("shares")) or 0:.0f} 与 trades[] '
                               f'净股差 {deficit:+.0f} 股；账本缺建仓、无法当股数账本重放'
                               f'（新出现，不在 #456 已签收名单里）'})
                elif abs(deficit - known) > SHARE_TOL:
                    findings.append({
                        'code': 'SHARE_LEDGER', 'level': 'WARN', 'region': region,
                        'ticker': ticker,
                        'msg': f'{ticker} 账本缺口从已签收的 {known:.0f} 变成 {deficit:.0f} 股；'
                               f'又多了一笔没有对应买入的卖出'})
    return findings


#: How far back the bar-conflict summary looks. A refusal from six months ago
#: is history; what a reader needs to know is whether a source is disagreeing
#: *now*, and at what rate.
BAR_CONFLICT_WINDOW_DAYS = 30



def _kind_of(row, bars_of=None) -> str | None:
    """The kind of one logged refusal, classified from the row's own payload.

    A row carries `stored` and `fetched`, and `kind` is what the classifier
    said on the day it was written — two different things, and the second can
    go stale. It did: until 2026-09-08 a one-tick low read as `uniform_rescale`
    (#1404), so the desk's whole 30-day window is labelled with nine "splits"
    and five "revisions" that are all the same benign shape. The log is
    append-only on purpose — history is not rewritten to look better — but the
    *summary* is a reading of it, and reading it with today's classifier is
    strictly more faithful than quoting a verdict the code no longer stands
    behind.

    The recorded kind still wins whenever the payload is not there to re-read
    (older rows, a hand-written line), because inventing a classification from
    nothing is the one answer worse than a stale one.
    """
    if row.get('kind') == 'implausible_move' and bars_of is not None:
        from clawock.bar_conflicts import leveraged_move_explained
        from clawock.instruments import get
        from clawock.safe_io import to_finite_number

        ticker, day = row.get('ticker'), row.get('date')
        try:
            meta = get(ticker) or {}
            bars = bars_of(ticker)
            prior_days = [d for d in bars if d < day]
            if day in bars and prior_days and meta.get('underlying'):
                previous = max(prior_days)
                underlying = bars_of(meta['underlying'])
                values = [to_finite_number(source.get(d, {}).get('close'))
                          for source, d in [(bars, previous), (bars, day),
                                            (underlying, previous), (underlying, day)]]
                if all(v is not None and v > 0 for v in values):
                    prior, close, before, after = values
                    if leveraged_move_explained((close / prior - 1) * 100,
                                                (after / before - 1) * 100,
                                                meta.get('leverage_multiple')):
                        return None  # Keep the log; today's evidence explains it.
        except (OSError, ValueError, TypeError, KeyError):
            pass  # Missing evidence cannot clear a historical finding.
    stored, fetched = row.get('stored'), row.get('fetched')
    if isinstance(stored, dict) and isinstance(fetched, dict):
        try:
            return classify_conflict(stored, fetched)
        except Exception:
            pass
    return str(row.get('kind') or 'unknown')


#: How many of a leg's most recent sessions the coverage check looks at. The
#: settlement windows that can still be open are days long, and an older hole
#: (a halt, a late listing in a mixed store) is history, not something to act on.
BAR_COVERAGE_SESSIONS = 30


def _bar_documents(bars_dir, unavailable):
    """Yield usable canonical documents and name any input we cannot assess."""
    root = pathlib.Path(bars_dir) if bars_dir is not None else (
        workspace_root() / 'memory' / 'bars')
    try:
        files = sorted(path for path in root.iterdir() if path.suffix == '.json')
    except FileNotFoundError:
        return
    except OSError:
        unavailable.append({'file': root.name, 'status': 'unreadable'})
        return
    for path in files:
        try:
            doc = json.loads(path.read_text(encoding='utf-8'))
        except OSError:
            unavailable.append({'file': path.name, 'ticker': path.stem, 'status': 'unreadable'})
            continue
        except ValueError:
            doc = None
        retired = doc.get('retired', False) if isinstance(doc, dict) else False
        if retired is True:
            continue
        bars = doc.get('bars') if isinstance(doc, dict) else None
        if retired is not False or not isinstance(bars, dict) or not bars:
            issue = {'file': path.name, 'ticker': path.stem, 'status': 'invalid'}
            if isinstance(doc, dict):
                issue['market'] = str(doc.get('leg', '')).lower()
            unavailable.append(issue)
            continue
        yield path, doc


def summarize_bar_gaps(bars_dir=None, *, sessions=BAR_COVERAGE_SESSIONS,
                       refused=None) -> list:
    """Sessions a leg traded that one of its tickers has no canonical bar for.

    `market_data.bars.merge` refuses a bar that cannot be true of any session
    and stores nothing for that date. Every other refusal keeps the stored bar,
    so this is the one refusal that leaves a hole, and the ledger then reads
    the hole as `bar_missing` exactly as if the vendor had sent nothing
    (#2654). Nothing compared a ticker's stored sessions with its leg's.

    A leg's sessions are the union of what its tickers hold: no calendar is
    consulted, so a market holiday is never a gap. Only sessions on or after a
    ticker's own first bar count (a later listing is not a gap), retired
    tickers are skipped, and only the leg's last `sessions` are examined.

    `refused` maps (ticker, date) to the OHLC a structural refusal logged, so
    the finding can say the bar was fetched and refused rather than absent.
    """
    legs = {}
    gaps = []
    for path, doc in _bar_documents(bars_dir, gaps):
        legs.setdefault(str(doc.get('leg') or ''), {})[
            str(doc.get('ticker') or path.stem)] = set(doc['bars'])
    for leg, tickers in sorted(legs.items()):
        recent = sorted(set().union(*tickers.values()))[-sessions:]
        for ticker, held in sorted(tickers.items()):
            first = min(held)
            for day in recent:
                if day >= first and day not in held:
                    gaps.append({'leg': leg, 'ticker': ticker, 'date': day,
                                 'refused': (refused or {}).get((ticker, day))})
    return gaps


def summarize_bar_staleness(bars_dir=None, *, markets=(), now=None):
    """Compare the store with an independent calendar, even for an empty leg.

    Only sessions available at the latest due brief writer slot count.
    Retired symbols do not make a stopped active
    leg look current. An absent/empty store is unknown, never zero missing bars.
    """
    requested = set(markets)
    held = {market: set() for market in requested}
    rows = []
    for _, doc in _bar_documents(bars_dir, rows):
        market = str(doc.get('leg', '')).lower()
        if market not in ('hk', 'us') or (requested and market not in requested):
            continue
        dates = held.setdefault(market, set())
        bars = doc['bars']
        for day in bars:
            try:
                parsed = date.fromisoformat(day)
            except (TypeError, ValueError):
                continue
            if is_trading_day(market, parsed):
                dates.add(parsed)
    from clawock.scheduling import latest_brief_bar_refresh
    refresh_at = latest_brief_bar_refresh(now)
    for market, dates in sorted(held.items()):
        last = latest_completed_session(market, at=refresh_at)
        completed = [day for day in dates if last and day <= last]
        newest = max(completed) if completed else None
        if last and newest == last:
            continue
        missing = []
        if newest and last:
            probe = newest + timedelta(days=1)
            while probe <= last:
                if is_trading_day(market, probe):
                    missing.append(probe.isoformat())
                probe += timedelta(days=1)
        rows.append({'market': market, 'newest_bar': newest.isoformat() if newest else None,
                     'last_completed_session': last.isoformat() if last else None,
                     'missing_sessions': missing if newest and last else None,
                     'status': 'behind' if newest and last else 'unavailable'})
    return rows


def _book_gate_config(config_path, portfolios):
    """Fail closed when the configured books exceed the gates' known domains."""
    path = pathlib.Path(config_path) if config_path is not None else (
        workspace_root() / 'config' / 'portfolio-derivations.json')
    config = json.loads(path.read_text(encoding='utf-8'))
    books, cash = config['risk_books'], config['cash_field_by_book']
    if not isinstance(books, dict) or not books or not isinstance(cash, dict):
        raise ValueError('risk_books / cash_field_by_book must be nonempty mappings')
    markets, currencies = {}, {}
    supported = {'us': 'USD', 'hk': 'HKD'}
    for market, spec in books.items():
        if market not in supported:
            raise ValueError(f'unsupported risk book market: {market}')
        key = spec.get('portfolio_key') if isinstance(spec, dict) else None
        if not isinstance(key, str) or not key or key in markets:
            raise ValueError(f'invalid or duplicate portfolio_key: {key!r}')
        ccy = supported[market]
        if cash.get(key) != f'cash_{ccy.lower()}':
            raise ValueError(f'{key}: cash mapping does not match {market}/{ccy}')
        markets[key], currencies[key] = market, ccy
    if set(cash) != set(markets):
        raise ValueError('cash_field_by_book and risk_books disagree')
    unknown = set(portfolios) - set(markets)
    if unknown:
        raise ValueError(f'books without gate coverage: {sorted(unknown)}')
    return markets, currencies, cash


def _refused_bars(log_path=None, *, issues=None) -> dict:
    """(ticker, date) -> fetched OHLC for every structural refusal on the log."""
    path = pathlib.Path(log_path) if log_path is not None else (
        workspace_root() / 'memory' / 'bar-conflicts.jsonl')
    out = {}
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:
        return out
    except (OSError, UnicodeError):
        if issues is not None:
            issues.append(f'{path.name}: unreadable')
        return out
    for lineno, line in enumerate(lines, 1):
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        if not isinstance(row, dict) and issues is not None:
            issues.append(f'{path.name}:{lineno}: invalid entry')
        if isinstance(row, dict) and row.get('kind') == 'impossible_bar':
            out[(str(row.get('ticker')), str(row.get('date')))] = row.get('fetched')
    return out


def _bar_row(ticker, day):
    """Canonical-store OHLC bar for ``ticker`` on ``day``; None when not on file."""
    path = (workspace_root() / 'memory' / 'bars'
            / f'{ticker}.json')
    try:
        row = json.loads(path.read_text())['bars'][day]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return row if isinstance(row, dict) else None


def _bar_close(ticker, day):
    """Canonical-store close for ``ticker`` on ``day``; None when not on file."""
    row = _bar_row(ticker, day)
    if row is None:
        return None
    close = row.get('close')
    return float(close) if isinstance(close, (int, float)) \
        and not isinstance(close, bool) else None


def summarize_bar_conflicts(log_path=None, *, now=None,
                            window_days=BAR_CONFLICT_WINDOW_DAYS) -> dict:
    """Count the canonical store's refused provider disagreements (#1146).

    `market_data.bars` already detects a stored-vs-fetched disagreement and
    already refuses to overwrite — the ledger settled against the stored value,
    so a silent repair would move history. What it could not do was answer "how
    often, and about what": every refusal was one line in one cron log.

    So the refusals are classified at the point of refusal and appended to
    `memory/bar-conflicts.jsonl`, and this turns that log into counts by kind
    over a window. Reporting only, and deliberately: this must not become a
    publish blocker. For a disagreement with a stored bar the stored bar stands
    and nothing downstream is wrong, and blocking a brief over a provider's
    revision would trade a visible disagreement for an invisible one. An
    `impossible_bar` is the exception: nothing was stored for that session, and
    `summarize_bar_gaps` names the hole it leaves.

    Counts are of distinct disagreements, not sightings. The store is never
    overwritten, so an incremental fetch whose overlap still covers a refused
    session refuses — and logs — the same bar again every morning: one SPCX
    one-cent high was the same row on 09-18, 09-21 and 09-22, and the 30-day
    window held 47 rows for 16 disagreements. The log keeps every sighting
    (it is append-only on purpose); `last_seen_at` still says it recurred.
    """
    # `pathlib.Path` rather than this module's `Path`: an existing fixture
    # replaces that name with a stub reader to feed `check()` a portfolio, and
    # a summary that exploded under it would take the whole report with it.
    path = pathlib.Path(log_path) if log_path is not None else (
        workspace_root() / 'memory' / 'bar-conflicts.jsonl')
    summary = {
        'window_days': window_days,
        'total': 0,
        'by_kind': {},
        'by_ticker': {},
        'last_seen_at': None,
        'log': path.name,
    }
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except (OSError, UnicodeError):
        # check() surfaces unreadable evidence via _refused_bars.
        return summary
    # `seen_at` is stamped in HKT (bars.record_conflicts) and compared by its
    # date prefix, so the window is cut on the HKT calendar too. The host's
    # own zone put the edge a day early whenever UTC and HKT dates differ —
    # e.g. weekly-health's dashboard-build at 23:00 UTC counted 31 days (#1560).
    cutoff = (hkt_today(now) - timedelta(days=window_days)).isoformat()
    cache = {}

    def bars_of(ticker):
        if ticker not in cache:
            doc = json.loads((path.parent / 'bars' / f'{ticker}.json').read_text())
            cache[ticker] = doc.get('bars') or {}
        return cache[ticker]

    seen = set()
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        seen_at = str(row.get('seen_at') or '')
        if seen_at[:10] < cutoff:
            continue
        kind = _kind_of(row, bars_of)
        if kind is None:
            continue
        ticker = str(row.get('ticker') or 'unknown')
        if summary['last_seen_at'] is None or seen_at > summary['last_seen_at']:
            summary['last_seen_at'] = seen_at
        identity = json.dumps(
            [ticker, row.get('date'), kind, row.get('stored'), row.get('fetched')],
            sort_keys=True, default=str)
        if identity in seen:
            continue
        seen.add(identity)
        summary['total'] += 1
        summary['by_kind'][kind] = summary['by_kind'].get(kind, 0) + 1
        summary['by_ticker'][ticker] = summary['by_ticker'].get(ticker, 0) + 1
    return summary


# ERROR findings always block publication, including future integrity errors.
# These accounting advisories also invalidate public money; market freshness
# warnings remain visible without blocking publication.
MONEY_WARNING_CODES = frozenset({
    'PNL_PCT', 'PNL_LEG', 'TODAY_TOTAL', 'CASH_SANITY',
    'REALIZED_SUM', 'TRUE_PRINCIPAL', 'GOLD_RECON',
})


def blocks_money_publication(finding):
    return (finding.get('level') == 'ERROR'
            or finding.get('code') in MONEY_WARNING_CODES)


def nonfinite_paths(value, path='', *, numeric_text_keys=()):
    """Numbers outside finite float range in a decoded book, with their JSON path.

    ``json.loads`` accepts the ``NaN``/``Infinity`` tokens Python writes, and
    ``json.dumps`` writes them back. A gate that reads such a value with
    ``float()`` sees a number; its comparisons (``abs(nan - x) > tol``) are all
    false, so the book passes every money rule. Naming the path here makes the
    document itself fail closed before any comparison can treat it as healthy.
    Callers that accept numeric strings can also identify those field names.
    """
    if ((isinstance(value, float) and not math.isfinite(value))
            or (type(value) is int and _num(value) is None)):
        yield path or '<root>', value
    elif isinstance(value, dict):
        for key, child in value.items():
            child_path = f'{path}.{key}' if path else str(key)
            if isinstance(child, str) and key in numeric_text_keys:
                try:
                    if not math.isfinite(float(child)):
                        yield child_path, child
                except ValueError:
                    pass
            yield from nonfinite_paths(child, child_path, numeric_text_keys=numeric_text_keys)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from nonfinite_paths(child, f'{path}[{index}]', numeric_text_keys=numeric_text_keys)


def _check_region_holdings(holdings, active, *, region, market, last_updated,
                           quote_ledger, prev_close_coverage, add):
    """Check individual positions and aggregate their quote and session evidence."""
    # Closed rows remain as trade history.  Their mark-to-market leaves
    # must be zero/missing so direct consumers cannot render a phantom
    # position even while book totals correctly exclude it (#1601).
    for h in holdings:
        if _num(h.get('shares')) != 0:
            continue
        stale = {
            field: _num(h.get(field))
            for field in ('current_value', 'pnl_abs', 'pnl_percent',
                          'today_change', 'today_change_pct')
            if _num(h.get(field)) not in (None, 0)
        }
        if stale:
            t = h.get('ticker')
            detail = ', '.join(f'{field}={value:g}' for field, value in stale.items())
            add('CLOSED_DERIVED', 'WARN',
                f'{t} shares=0 但仍有非零派生字段：{detail}；应跑 clawock aggregates 清零',
                region, t)

    # A row without a numeric share count is neither active (> 0) nor
    # closed (== 0), so every check above and below skips it and the book
    # totals silently leave it out. Missing is not zero (#1636).
    # A negative count lands in the same skip (the book models no shorts),
    # and a numeric string or bool passes float() here but not the raw
    # comparisons downstream consumers make (#2173).
    for h in holdings:
        raw_shares = h.get('shares')
        t = h.get('ticker')
        if _num(raw_shares) is None:
            add('SHARES_MISSING', 'ERROR',
                f'{t} shares 缺失或非数字（{raw_shares!r}）：既不算活跃也不算清仓，'
                f'逐只与总额闸都跳过了它；请补回股数', region, t)
        elif isinstance(raw_shares, bool) or not isinstance(raw_shares, (int, float)):
            add('SHARES_INVALID', 'ERROR',
                f'{t} shares={raw_shares!r} 不是 JSON 数字：下游按原值比较会崩；'
                f'请写成数字', region, t)
        elif raw_shares < 0:
            add('SHARES_INVALID', 'ERROR',
                f'{t} shares={raw_shares:g} 为负：账本不建模空头，它既不算活跃也不算清仓，'
                f'逐只与总额闸都跳过了它；请核对股数', region, t)
        # The same reason holds for every other numeric leaf the dashboard
        # rounds as-is (`trim_holding`): `_num()` reads "508.47" as a number,
        # so the gates above pass while the build raises TypeError (#2178).
        for fld in NUMERIC_LEAVES:
            raw = h.get(fld)
            if raw is None or (isinstance(raw, (int, float)) and not isinstance(raw, bool)):
                continue
            add('NUMERIC_INVALID', 'ERROR',
                f'{t} {fld}={raw!r} 不是 JSON 数字：下游按原值 round 会崩；'
                f'请写成数字', region, t)
        # trades[] is hand-entered too, and its raw values feed the
        # dashboard's decision traces and `clawock realized` (#2186).
        for trade in h.get('trades') or []:
            if not isinstance(trade, dict):
                continue
            action = trade.get('action')
            if action not in ('buy', 'sell'):
                add('TRADE_ACTION_INVALID', 'ERROR',
                    f'{t} 成交 {trade.get("date")} action={action!r}；应为 buy 或 sell', region, t)
            for fld in TRADE_NUMERIC_LEAVES:
                raw = trade.get(fld)
                if raw is None or (isinstance(raw, (int, float)) and not isinstance(raw, bool)):
                    continue
                add('TRADE_NUMERIC_INVALID', 'ERROR',
                    f'{t} 成交 {trade.get("date")} {trade.get("action")} {fld}={raw!r} '
                    f'不是 JSON 数字：面板成交轨迹与 clawock realized 按原值算术会崩；'
                    f'请写成数字', region, t)

    # 逐只 -----------------------------------------------------------
    sib_dirs = {}
    asofs = set()
    quote_sources = {}
    for h in active:
        t = h.get('ticker')
        cur = _num(h.get('current_price'))
        lo = _num(h.get('day_low'))
        hi = _num(h.get('day_high'))
        sh = _num(h.get('shares'))
        cost = _num(h.get('cost_basis'))
        pnl = _num(h.get('pnl_abs'))
        pnl_pct = _num(h.get('pnl_percent'))
        chg = session_change_pct(h)

        # An active row's cost basis is an input, not a derived leaf: no
        # writer can recompute it, so a missing or zero one stays wrong
        # until someone enters it. Splits and bonus issues re-spread the
        # existing cost over more shares; they never make it zero (#1622).
        if cost is None:
            add('COST_MISSING', 'ERROR',
                f'{t} shares={sh:g} 但 cost_basis 缺失：成本、盈亏与总成本都缺了这一只；'
                f'请补回成本基数', region, t)
        elif cost == 0:
            rendered = '缺失' if pnl_pct is None else f'{pnl_pct:.2f}'
            add('COST_ZERO', 'ERROR',
                f'{t} cost_basis=0 但 shares={sh:g}：收益率无定义，'
                f'pnl_percent={rendered}；请修正成本基数', region, t)
        elif cost < 0:
            rendered = '缺失' if pnl_pct is None else f'{pnl_pct:.2f}'
            add('COST_INVALID', 'ERROR',
                f'{t} cost_basis={cost:g} 为负：total_cost 变负、total_pnl 被反向放大，'
                f'pnl_percent={rendered}；请修正成本基数', region, t)
        # A row bought before its first quote: every per-row price gate
        # below skips it, so name it rather than let the leg read clean (#2967).
        if cur is None and sh:
            carried = _num(h.get('current_value'))
            basis = (f'市值沿用行内 current_value={carried:.2f}' if carried is not None
                     else '市值按成本计入合计、盈亏记 0')
            add('QUOTE_MISSING', 'WARN',
                f'{t} shares={sh:g} 还没有可用的 current_price：{basis}，逐只价格闸跳过它；'
                f'先跑一次{f" clawock analyze-{market}" if market else "行情刷新"}', region, t)
        elif cur is not None and cur <= 0:
            add('CURRENT_INVALID', 'ERROR',
                f'{t} current_price={cur:g} 不是有效现价；请核对并刷新行情', region, t)

        # PRICE_RANGE
        if cur and lo and hi and lo > 0 and hi > 0:
            if cur < lo * (1 - RANGE_TOL) or cur > hi * (1 + RANGE_TOL):
                add('PRICE_RANGE', 'WARN',
                    f'{t} current={cur} 越出当日区间[{lo}, {hi}]；疑似坏 tick，'
                    f'用同标的 2x/1x 兄弟验向', region, t)

        # VALUE_LEG：current_value == shares×current_price（喂 TCV→equity 的源；
        # TCV_SUM 只验「总额==Σcv」，若每只 cv 本身算错则一起错也发现不了）
        cv = _num(h.get('current_value'))
        if cur is not None and sh and cv is not None:
            want_cv = sh * cur
            if abs(cv - want_cv) > max(PCT_TOL, abs(want_cv) * 0.01) + 1e-9:
                add('VALUE_LEG', 'ERROR',
                    f'{t} current_value={cv:.2f} ≠ shares×current_price={want_cv:.2f}'
                    f'（差 {cv - want_cv:+.2f}）；手工记仓漏重算市值 → equity 失真', region, t)

        # PNL_LEG
        if cur is not None and sh and cost is not None and pnl is not None:
            want_pnl = sh * (cur - cost)
            if abs(pnl - want_pnl) > max(PCT_TOL, abs(want_pnl) * 0.01) + 1e-9:
                add('PNL_LEG', 'WARN',
                    f'{t} pnl_abs={pnl:.2f} ≠ shares×(cur−cost)={want_pnl:.2f}', region, t)

        # TODAY_LEG：today_change == `math.day_pnl`，与两个行情写入方和 reconcile
        # 同一个函数：旧股从前收起算，本 session 买入的那批从成交价起算，所以
        # 整仓新建/IPO 首日不需要例外。写入方都过这个函数，剩下的不一致只有一种
        # 来源——改了 shares/trades 却没重算（#2332：加仓后当日盈亏仍按旧股数在
        # 公开账本上挂了 68 分钟），因此是 ERROR，`clawock reconcile` 即可修。
        prev = _num(h.get('prev_close'))
        tchg = _num(h.get('today_change'))
        sess_date = holding_session(h, last_updated, market)
        if sh and cur is not None and not sess_date:
            add('SESSION_STAMP_INVALID', 'ERROR',
                f'{t} 无法确定报价 session；检查 day_session_date、data_source 和 last_updated；'
                'STALE_PRICE 与跨 session 校验缺少依据', region, t)
        if sess_date and cur is not None and sh:
            want_tc, basis, _ = day_pnl_basis(h, sess_date, market=market)
            if h.get('quote_stale_asof'):
                if tchg is not None or h.get('today_change_pct') is not None:
                    add('TODAY_LEG', 'ERROR',
                        f'{t} 报价不属本场，无法计量当日盈亏；运行 clawock reconcile',
                        region, t)
            elif basis is None or basis <= 0:
                if tchg is not None or h.get('today_change_pct') is not None:
                    add('TODAY_LEG', 'ERROR',
                        f'{t} 缺可信现价或前收，无法计量当日盈亏；核对行情后运行 clawock reconcile',
                        region, t)
            elif (tchg is not None
                  and abs(tchg - want_tc) > max(PCT_TOL, abs(want_tc) * 0.02) + 1e-9):
                add('TODAY_LEG', 'ERROR',
                    f'{t} today_change={tchg:.2f} ≠ 按批当日盈亏={want_tc:.2f}'
                    f'（差 {tchg - want_tc:+.2f}）；改过 shares/trades 后未重算，'
                    f'运行 clawock reconcile', region, t)

        # COST_BASIS：仅当 trades 账本完整(净股==当前 shares)时才校验，
        # 半账本(只记近期 T+0、缺建仓买入)净股对不上 → cost_basis 是手填的、跳过
        #
        # 重建建仓分录(#456)让九只的净股重新对上，于是这道闸开始校验它们。
        # 对其中八只这是真校验：开仓价是从**每笔卖出自己记的 realized_pnl**
        # 反解的，与 cost_basis 相互独立，两者吻合才有那个价。
        # 07226 一笔卖出都没有，开仓价只能从 cost_basis 本身反解 —— 再拿这道闸
        # 去校验 cost_basis 就是循环论证，会把一次诚实的「无法校验」变成一次
        # 自己构造出来的「已核对」，比原来的跳过更坏。
        # 所以判据不是「有没有重建分录」，而是「那笔重建有没有独立佐证」。
        trades = h.get('trades') or []
        uncorroborated = any(
            tr.get('reconstructed') and not tr.get('corroborated')
            for tr in trades)
        # Invalid actions already have TRADE_ACTION_INVALID; no partial replay.
        if (trades and cost is not None and sh and not uncorroborated
                and all(tr.get('action') in ('buy', 'sell') for tr in trades)):
            mavg, net = _moving_avg_cost(trades)
            if mavg is not None and abs(net - sh) < 1e-6 and cost > 0:
                if abs(mavg - cost) / cost > 0.005:   # 偏离 >0.5%
                    add('COST_BASIS', 'ERROR',
                        f'{t} cost_basis={cost:.4f} ≠ trades 移动加权={mavg:.4f}'
                        f'（差 {cost - mavg:+.4f}）；算均价疑漏冲减 T+0 卖出/重复计已卖买单',
                        region, t)

        # 收集方向用于 LEV_DIRECTION（恒科同标的族）
        if t in HSTECH_SIBLINGS and chg is not None:
            sib_dirs[t] = chg

        # 报价 provider 台账（#1116）。不判对错，只把此前只存在于 stdout
        # 的东西记进报告，让「今天这本账是谁定的价」变成可读的一行。
        provider = _quote_provider(h.get('data_source'))
        if sh and provider:
            quote_sources.setdefault(provider, []).append(t)

        # Collect actual sessions in both legs, including HK holiday folding.
        if sh and sess_date:
            asofs.add(sess_date)

        # A fresh fetch timestamp can still carry an older quote session.
        if market:
            last = _last_session(market)
            ref = hkt_today() if market == 'hk' else None
            iso = _extract_iso(h.get('data_source'), ref=ref)
            dates = {'data_source 日期': iso, '报价场次': sess_date if cur is not None else None}
            stale = ', '.join(f'{source} {stamp}' for source, stamp in dates.items()
                              if last and stamp and stamp < last)
            if stale:
                add('STALENESS', 'WARN',
                    f'{t} {stale} 早于上一交易日 {last}；可能 stale 价当新 session',
                    region, t)

        # STALE_PRICE：现价与上一交易日前收四位小数完全相等
        # 刻意不复用 opened_this_session 豁免：那条豁免的判据之一是
        # prev_close_date == day_session_date，而写坏 prev_close_date 恰恰是同一个
        # bug 的产物 → 会把这道闸对着「正需要拦的行」关掉。这里只认
        # prev_close_date < day_session_date（真·上一交易日）这一种情况。
        # 但 pc==c 若是解析器自己的「没有可信前收」占位，就不是「报价源停在
        # 昨收」，交由下面的 quote_incomplete_prev_close 说明，避免同一行两条
        # 互相矛盾的解释。
        if (cur is not None and prev is not None and sh
                and h.get('prev_close_date') and sess_date
                and h['prev_close_date'] < sess_date
                and not h.get('quote_incomplete_prev_close')
                and abs(cur - prev) < 1e-4):
            # Genuine flat close: if the independent canonical bar for this
            # session exists with real intraday range (high > low) and matches
            # current_price, the print is corroborated rather than stale.
            session_bar = _bar_row(t, sess_date)
            bar_close = _num(session_bar.get('close')) if session_bar else None
            bar_high = _num(session_bar.get('high')) if session_bar else None
            bar_low = _num(session_bar.get('low')) if session_bar else None
            confirmed_flat_close = (
                bar_close is not None
                and abs(bar_close - cur) < 1e-4
                and bar_high is not None
                and bar_low is not None
                and bar_high > bar_low
            )
            if not confirmed_flat_close:
                add('STALE_PRICE', 'WARN',
                    f'{t} current_price={cur:.4f} 与上一交易日前收 {prev:.4f}'
                    f'（{h["prev_close_date"]}）四位小数完全相等；报价源大概率停在昨收，'
                    f'当日涨跌被算成 0（today_change_pct={h.get("today_change_pct")}）',
                    region, t)

        # PREV_CLOSE_SESSION：前收日那天的 canonical bar 收盘 ≠ 记的前收
        # → 日期戳到了别的 session（#2270：休市日把前收盖成报价自己那一场）。
        pcd = h.get('prev_close_date')
        if prev is not None and sh and isinstance(pcd, str):
            bar_close = _bar_close(t, pcd)
            if bar_close is None:
                prev_close_coverage['missing'].append({'region': region, 'ticker': t, 'date': pcd})
            else:
                prev_close_coverage['checked'] += 1
            if bar_close is not None and abs(prev - bar_close) > max(
                    0.005, abs(bar_close) * 0.0005) + 1e-9:
                add('PREV_CLOSE_SESSION', 'WARN',
                    f'{t} prev_close={prev:.4f} 标为 {pcd} 的收盘，但 canonical bar '
                    f'当日收盘是 {bar_close:.4f}；前收日戳错了 session，当日涨跌的基准日不可信',
                    region, t)

        # 数据源自己声明的质量降级，别让它只留在 stdout 里
        if h.get('stale_price_repair'):
            rp = h['stale_price_repair']
            add('STALE_PRICE', 'WARN',
                f'{t} 报价源返回 {rp.get("reported")} == 昨收，已按 {rp.get("basis")} '
                f'重建为 {rp.get("repaired")}（{rp.get("source")} @ {rp.get("at")}）',
                region, t)
        if h.get('quote_divergence'):
            divergence = h['quote_divergence']
            add('QUOTE_DIVERGENCE', 'WARN',
                f"{t} Tencent 与 Eastmoney 报价分歧：现价 {divergence.get('c_div_pct')}%，"
                f"前收 {divergence.get('pc_div_pct')}%；仍采用 Tencent，请复核（{h.get('data_source')}）",
                region, t)
        stale_asof = h.get('quote_stale_asof')
        prev_incomplete = bool(h.get('quote_incomplete_prev_close'))
        range_incomplete = bool(h.get('quote_incomplete_range'))
        # Rows written before the split carry only the aggregate bit; keep
        # its old wording so an unrefreshed book is not silently forgiven.
        legacy_incomplete = bool(h.get('quote_incomplete')) and not (
            stale_asof or prev_incomplete or range_incomplete)
        reasons = []
        if stale_asof:
            reasons.append(
                f'报价是 {stale_asof} 的旧 print（不是本场），当日涨跌不可比')
        if prev_incomplete:
            reasons.append('缺可信前收（上一交易日收盘），当日涨跌不可算')
        if range_incomplete:
            reasons.append(
                '日内区间也不是本场，只由本地累积器推得，别当真实区间读'
                if stale_asof else
                '缺日内区间，day_high/day_low 仅由本地累积器推得，别当真实区间读')
        if legacy_incomplete:
            reasons.append(
                '报价不完整（缺前收/日内区间），所有 provider 都没给全；'
                'day_high/day_low 仅由本地累积器推得，别当真实区间读')
        if reasons:
            add('STALE_PRICE', 'WARN', f'{t} ' + '；'.join(reasons), region, t)

    if quote_sources:
        quote_ledger[region] = {
            'primary': PRIMARY_QUOTE_SOURCE.get(market or '', [None])[0],
            'by_source': {src: sorted(ts) for src, ts in sorted(quote_sources.items())},
            'primary_priced': sum(
                len(ts) for src, ts in quote_sources.items()
                if src.startswith(PRIMARY_QUOTE_SOURCE.get(market or '', ('\0',)))),
            'active': len(active),
        }

    # LEV_DIRECTION：恒科族两只以上且方向不一致
    nz = {k: v for k, v in sib_dirs.items() if abs(v) > 0.05 + 1e-10}
    if len(nz) >= 2:
        signs = {1 if v > 0 else -1 for v in nz.values()}
        if len(signs) > 1:
            detail = ', '.join(f'{k} {v:+.2f}%' for k, v in nz.items())
            add('LEV_DIRECTION', 'WARN',
                f'恒科同标的族方向矛盾（{detail}）；疑似某只坏 tick', region)

    # US_ASOF：活跃美股多个 session 日期
    if market in ('hk', 'us') and len(asofs) > 1:
        add('HK_ASOF' if market == 'hk' else 'US_ASOF',
            'ERROR',
            f'活跃{market.upper()}持仓横跨多个 session 日期 {sorted(asofs)}；每日 P&L 跨天混算', region)


def _check_region_book(region, port, *, market, currency, cash_field, last_updated,
                       quote_ledger, prev_close_coverage, add):
    """Normalize book rows and run its checks in report order."""
    holdings = port.get('holdings', []) or []
    for index, row in enumerate(holdings):
        if not isinstance(row, dict):
            add('LEDGER_ROW_INVALID', 'ERROR', f'holdings[{index}]={row!r:.60} 不是 JSON 对象', region)
    holdings = _ledger_rows(holdings)
    port['holdings'] = holdings
    # LEDGER_ROW_INVALID：手填清单里一行不是对象 → 点名，然后在本次体检的
    # 副本里摘掉它，让其余每道闸照常跑完。以前这一行让整道闸抛异常，五个
    # 消费方全哑（#2273）。
    for owner, key, who in (
            [(h, 'trades', h.get('ticker')) for h in holdings if isinstance(h, dict)]
            + [(port, 'cash_adjustments', None)]):
        rows = owner.get(key)
        if not isinstance(rows, list):
            continue
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                add('LEDGER_ROW_INVALID', 'ERROR',
                    f'{who + " " if who else ""}{key}[{index}]={row!r:.60} 不是 JSON 对象：'
                    f'这一行不进任何成本/现金/已实现合计；请改成对象或删除', region, who)
            elif key == 'cash_adjustments' and _ledger_date(row.get('date')):
                try:
                    cash_adjustment_kind(row)
                except CashInputError as exc:
                    add('CASH_INPUT_INVALID', 'ERROR', f'{key}[{index}] {exc}', region)
        owner[key] = _ledger_rows(rows)
    active = _active(holdings)

    # Region-level numeric leaves must also be JSON numbers, not quoted strings
    # or booleans: downstream dashboard snapshot arithmetic and brief book totals
    # operate on raw values and raise TypeError/ValueError on numeric strings.
    region_numeric_fields = set(REGION_NUMERIC_TEXT)
    if cash_field:
        region_numeric_fields.add(cash_field)
    for fld in sorted(region_numeric_fields):
        if fld not in port:
            continue
        raw = port.get(fld)
        if raw is None or (isinstance(raw, (int, float)) and not isinstance(raw, bool)):
            continue
        if _num(raw) is None and not isinstance(raw, bool):
            continue
        add('NUMERIC_INVALID', 'ERROR',
            f'{region}.{fld}={raw!r} 不是 JSON 数字：下游面板与简报按原值算术会崩；请写成数字',
            region)

    # FX_TAG ---------------------------------------------------------
    ccy = port.get('currency')
    want = currency
    if want and ccy != want:
        add('FX_TAG', 'ERROR', f'{region} currency={ccy} 应为 {want}（HKD/USD 不能混加）', region)

    # TCV_SUM --------------------------------------------------------
    tcv = _num(port.get('total_current_value'))
    sum_cv = sum(_carried_value(h) for h in active)
    if tcv is None and active:
        add('TCV_SUM', 'ERROR', 'total_current_value 缺失或不是数值', region)
    elif tcv is not None and abs(tcv - sum_cv) > TCV_TOL:
        add('TCV_SUM', 'ERROR',
            f'total_current_value={tcv:.2f} ≠ Σ活跃持仓 current_value={sum_cv:.2f} '
            f'(差 {tcv - sum_cv:+.2f})；疑似手工卖出漏重算聚合 → equity 假新高', region)

    # COST_TOTAL：total_cost == Σ(活跃持仓 shares×cost_basis)（喂 total_pnl）
    tcost = _num(port.get('total_cost'))
    sum_cost = sum((_num(h.get('shares')) or 0) * (_num(h.get('cost_basis')) or 0)
                   for h in active if _num(h.get('cost_basis')) is not None)
    if tcost is None and active:
        add('COST_TOTAL', 'ERROR', 'total_cost 缺失或不是数值', region)
    elif tcost is not None and abs(tcost - sum_cost) > TCV_TOL:
        add('COST_TOTAL', 'ERROR',
            f'total_cost={tcost:.2f} ≠ Σ活跃持仓 shares×cost_basis={sum_cost:.2f} '
            f'(差 {tcost - sum_cost:+.2f})；手工记仓漏重算成本 → total_pnl 失真', region)

    # PNL_TOTAL ------------------------------------------------------
    tpnl = _num(port.get('total_pnl'))
    if tpnl is None and active:
        # 缺键不是「空仓的 0」：读者按 0 入账就把整条腿从合计里丢掉（#2267）。
        add('PNL_TOTAL', 'ERROR',
            'total_pnl 缺失或不是数值，而本区有活跃持仓；合计会把整条腿按 0 入账', region)
    if tcv is not None and tcost is not None and tpnl is not None:
        if abs(tpnl - (tcv - tcost)) > TCV_TOL:
            add('PNL_TOTAL', 'ERROR',
                f'total_pnl={tpnl:.2f} ≠ TCV−cost={tcv - tcost:.2f}', region)

    # PNL_PCT：total_pnl_percent == total_pnl/total_cost×100（口径=未实现/当前成本）
    tpct = _num(port.get('total_pnl_percent'))
    if tpct is not None and tcost == 0:
        # 分母为 0 时百分比无定义，各写入方都落 0（us_quotes/hk_analysis）或缺失
        # （aggregates）。「不除」不等于「不校验」：否则遗留的任意百分比直接过闸（#1572）。
        if abs(tpct) > 0.5:
            add('PNL_PCT', 'WARN',
                f'total_pnl_percent={tpct:.2f} 但 total_cost=0：百分比无定义，应为 0 或缺失', region)
    elif tpct is not None and tpnl is not None and tcost:
        want_pct = tpnl / tcost * 100
        if abs(tpct - want_pct) > 0.5:
            add('PNL_PCT', 'WARN',
                f'total_pnl_percent={tpct:.2f} ≠ total_pnl/total_cost={want_pct:.2f}', region)

    # TODAY_TOTAL uses the same session scope as refresh and reconcile.
    ttc = _num(port.get('today_total_change'))
    sum_tc, _, _ = session_day_total(
        (holding_session(h, last_updated, region),
         None if h.get('quote_stale_asof') else _num(h.get('today_change')))
        for h in active
    )
    if sum_tc is None:
        if port.get('today_total_change') is not None:
            add('TODAY_TOTAL', 'ERROR', '最近场次无可测持仓，today_total_change 应为空', region)
    elif ttc is None and active:
        add('TODAY_TOTAL', 'ERROR', 'today_total_change 缺失或不是数值', region)
    elif ttc is not None and abs(ttc - sum_tc) > TCV_TOL:
        add('TODAY_TOTAL', 'WARN',
            f'today_total_change={ttc:.2f} ≠ Σ活跃持仓 today_change（最近场次）={sum_tc:.2f} '
            f'(差 {ttc - sum_tc:+.2f})', region)

    # REALIZED_SUM ---------------------------------------------------
    rp = _num(port.get('realized_pnl'))
    if rp is not None:
        tally = 0.0
        for h in holdings:
            for tr in h.get('trades', []) or []:
                # realized.recompute owns the all-entry contract; action
                # controls share/cash replay, not whether a P&L is counted.
                tally += _num(tr.get('realized_pnl')) or 0
        if abs(rp - tally) > 1.0:
            add('REALIZED_SUM', 'WARN',
                f'realized_pnl={rp:.2f} ≠ trades 汇总={tally:.2f}（差 {rp - tally:+.2f}）；'
                f'禁止手写 realized_pnl，应跑 clawock realized', region)

    _check_region_holdings(
        holdings, active, region=region, market=market, last_updated=last_updated,
        quote_ledger=quote_ledger, prev_close_coverage=prev_close_coverage, add=add,
    )

    # TRUE_PRINCIPAL：手填的「峰值净投入」常量是「净本金回报率」的分母，改仓忘
    # 重算会让回报率失真。不变量：true_principal（历史峰值净投入）≥ 当前净投入
    # net_principal(total_cost − realized_pnl)。反超 = 常量过期需按现金流账本重算。
    tp = _num(port.get('true_principal'))
    if tp is not None and tp > 0:
        tcost_tp = _num(port.get('total_cost'))
        real_tp = _num(port.get('realized_pnl'))
        if tcost_tp is not None and real_tp is not None:
            net_principal = tcost_tp - real_tp
            if net_principal > tp + 1:
                add('TRUE_PRINCIPAL', 'WARN',
                    f'true_principal={tp:.2f} < 当前净投入 cost−realized={net_principal:.2f}'
                    f'（差 {net_principal - tp:+.2f}）；峰值净投入常量疑过期，改仓后须按'
                    f'现金流账本重算（它是「净本金回报率」分母，过期则回报率虚高）', region)

    # CASH_SANITY：手填现金 fat-finger 闸（既有 ERROR 校验只看持仓，抓不到现金笔误）
    if cash_field and port.get(cash_field) is not None:
        raw = port.get(cash_field)
        cash = _num(raw)
        if cash is None:
            add('CASH_SANITY', 'WARN', f'{cash_field}={raw!r} 非数值；手填现金损坏', region)
        else:
            if cash < 0:
                add('CASH_SANITY', 'WARN',
                    f'{cash_field}={cash:.2f} 为负；手填现金异常需核对', region)
            prev_info = _prev_snapshot_cash(region, cash_field)
            if prev_info and prev_info[0] > 0 and cash > 0:
                prev, prev_date = prev_info
                # A logged deposit/withdrawal after the last snapshot legitimately
                # moves cash — subtract it so a *confirmed* move doesn't read as a
                # fat-finger. An unlogged digit typo still trips the ratio gate.
                # The reconciliation gate below reports undatable inputs.
                adj_since = sum(
                    _num(a.get('amount')) or 0
                    for a in port.get('cash_adjustments', []) or []
                    if _ledger_date(a.get('date')) > (prev_date or ''))
                base = cash - adj_since
                if base > 0:
                    ratio = base / prev
                    if ratio >= 5 or ratio <= 0.2:
                        explained = f'（已扣登记存取款 {adj_since:+.0f} 后仍 {ratio:.1f}×）' \
                            if adj_since else f'跳变 {ratio:.1f}×'
                        add('CASH_SANITY', 'WARN',
                            f'{cash_field}={cash:.2f} 较上一快照 {prev:.2f} {explained}；'
                            f'疑似手填多/少一位（总资产 = 持仓 + 现金，会被静默污染）', region)

    # CASH_RECON：现金可复原闸。有对账基线时，cash 必须 == 基线 + 此后 trades
    # 现金流 + 存取款。抓「加了 trades 没重算现金」（如 6/22-24 漏扣 SPCH $581
    # 双计）——这是 CASH_SANITY 抓不到的「该降没降」。无基线则跳过（同 COST_BASIS）。
    if cash_field:
        try:
            der = derive_cash(port)
        except CashInputError as exc:
            add('CASH_INPUT_INVALID', 'ERROR', f'{cash_field}: {exc}', region)
            der = None
        stated = _num(port.get(cash_field))
        if der is not None and stated is not None:
            derived, baseline, bdate, n_tr = der
            if abs(stated - derived) > TCV_TOL:
                add('CASH_RECON', 'ERROR',
                    f'{cash_field}={stated:.2f} ≠ 派生值 {derived:.2f}'
                    f'（基线 {baseline:.2f}@{bdate} + 此后 {n_tr} 笔成交现金流，差 '
                    f'{stated - derived:+.2f}）；改/补 trades 后须跑 clawock cash', region)


def baseline_warnings(book, today):
    """Independent statement dates, never quote refresh dates or estimated fills."""
    for region, account in book.get('portfolios', {}).items():
        if isinstance(account, dict) and ('cash_reconciled' in account or 'cash_reconciled_date' in account):
            yield from _baseline_age(region, account.get('cash_reconciled_date'), today)
    gold = book.get('gold_dca')
    if isinstance(gold, dict) and 'units_held' in gold:
        yield from _baseline_age('gold_dca', gold.get('reconciled_date'), today)


def _baseline_age(region, stamp, today):
    try:
        age = (today - date.fromisoformat(stamp)).days
    except (TypeError, ValueError):
        age = None
    if age is None or age < 0 or age >= 30:
        reason = '基线日期缺失或无效' if age is None or age < 0 else f'距上次对账 {age} 天'
        field = '黄金份额及本金' if region == 'gold_dca' else '现金余额'
        yield region, f'{region} {reason}，请用账户实际{field}核对并同步基线日期'


def check(portfolio_path=None, *, config_path=None, document=None):
    """Conservation findings for one book.

    `document` is a book the caller has already read; it is checked instead of
    reading `portfolio_path` again, and left unmutated. A publisher that prints
    its totals from one read and judges a second read can publish a verdict
    about a different book (#3007).
    """
    if portfolio_path is None and document is None:
        portfolio_path = book_path()
    data = (copy.deepcopy(document) if document is not None
            else json.loads(Path(portfolio_path).read_text()))
    P = data.get('portfolios', {})
    findings = []  # {code, level, region, ticker, msg}

    def add(code, level, msg, region=None, ticker=None):
        findings.append({'code': code, 'level': level, 'region': region,
                         'ticker': ticker, 'msg': msg})

    for region, message in baseline_warnings(data, hkt_today()):
        add('RECONCILIATION_DUE', 'WARN', message, region=region)

    # A non-finite float is not a missing value: it is a number every
    # comparison below reads as healthy (`abs(nan - x) > tol` is false), and
    # `safe_write_json` would later launder it into null. Name it before the
    # book can be published or rewritten (#3491).
    for path, value in nonfinite_paths(data, numeric_text_keys=REGION_NUMERIC_TEXT):
        add('NUMERIC_INVALID', 'ERROR',
            f'{path}={value!r} 不是有限数或超出可表示范围；请改成范围内的有限数值或删除该字段')

    quote_ledger = {}
    region_market, region_ccy, cash_fields = {}, {}, {}
    try:
        region_market, region_ccy, cash_fields = _book_gate_config(config_path, P)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        add('BOOK_GATE_CONFIG', 'ERROR', f'账本闸覆盖配置无效：{exc}；市场/币种/现金闸不能完成')
    prev_close_coverage = {'checked': 0, 'missing': []}
    bar_staleness = summarize_bar_staleness(markets=set(region_market.values()))
    for row in bar_staleness:
        if 'file' in row:
            add('BAR_STALENESS', 'WARN',
                f"canonical bars: {row['file']} ({row['status']}); freshness unavailable",
                ticker=row.get('ticker'))
            continue
        add('BAR_STALENESS', 'WARN',
            f"canonical bar store behind scheduled refresh: {row['market'].upper()} newest bar "
            f"{row['newest_bar']} vs expected closed session {row['last_completed_session']}; "
            f"missing sessions={row['missing_sessions']} ({row['status']})")

    for region, port in P.items():
        if not isinstance(port, dict):
            add('BOOK_GATE_CONFIG', 'ERROR', f'{region}: 账本不是对象，无法校验', region)
            continue
        _check_region_book(
            region, port, market=region_market.get(region), currency=region_ccy.get(region),
            cash_field=cash_fields.get(region), last_updated=data.get('last_updated'),
            quote_ledger=quote_ledger, prev_close_coverage=prev_close_coverage, add=add,
        )

    if prev_close_coverage['missing']:
        add('PREV_CLOSE_COVERAGE', 'WARN',
            f"前收 canonical bar 核验 {prev_close_coverage['checked']} 条，"
            f"缺失 {len(prev_close_coverage['missing'])} 条：{prev_close_coverage['missing']}")

    # GOLD_RECON：黄金定投手填对账值闸（隐含均价 vs NAV，抓填错/单位反）
    g = data.get('gold_dca') or {}
    pi, uh, nav = _num(g.get('principal_invested')), _num(g.get('units_held')), _num(g.get('nav'))
    if pi is not None and uh is not None:
        if pi <= 0 or uh <= 0:
            add('GOLD_RECON', 'WARN',
                f'gold_dca principal_invested/units_held 非正（{pi}/{uh}）；对账值疑误', region='gold')
        elif nav and nav > 0:
            implied = pi / uh
            if not (0.3 <= implied / nav <= 3):
                add('GOLD_RECON', 'WARN',
                    f'gold_dca 手填隐含均价 {implied:.3f} 与 NAV {nav:.3f} 偏离 {implied / nav:.2f}×；'
                    f'疑 principal/units 填错或单位反', region='gold')

    # SHARE_LEDGER：跨区一次算完（名单是按区+ticker 记的），所以放在区循环之外。
    findings.extend(check_share_ledgers(P))

    errors = [f for f in findings if f['level'] == 'ERROR']
    warns = [f for f in findings if f['level'] == 'WARN']
    # Canonical-store disagreements: counted, named and visible — never a
    # blocker (see `summarize_bar_conflicts`). A window holding only benign
    # kinds (sub-tick rounding, a tick on a wick) is INFO; any material kind —
    # a close revision, a rescale, an impossible bar — stays a WARN for the
    # whole window, because nothing else resurfaces it once the day's
    # `daily-bars` output has scrolled away.
    bar_conflicts = summarize_bar_conflicts()
    if bar_conflicts['total']:
        worst = sorted(bar_conflicts['by_kind'].items(),
                       key=lambda item: (-item[1], item[0]))
        material = set(bar_conflicts['by_kind']) - BENIGN_KINDS
        add('BAR_CONFLICT', 'WARN' if material else 'INFO',
            f"canonical bars: {bar_conflicts['total']} refused provider "
            f"disagreement(s) in {bar_conflicts['window_days']}d — "
            + ', '.join(f'{kind} {count}' for kind, count in worst))
        errors = [f for f in findings if f['level'] == 'ERROR']
        warns = [f for f in findings if f['level'] == 'WARN']
    # A session with no canonical bar: named per ticker and date, because the
    # ledger cannot settle through it and the count above does not say where.
    refusal_issues = []
    bar_gaps = summarize_bar_gaps(refused=_refused_bars(issues=refusal_issues))
    for issue in refusal_issues:
        add('BAR_COVERAGE', 'WARN', f'canonical bar refusal evidence: {issue}')
    for gap in bar_gaps:
        if 'file' in gap:
            add('BAR_COVERAGE', 'WARN',
                f"canonical bars: {gap['file']} ({gap['status']}); coverage unavailable",
                ticker=gap.get('ticker'))
            continue
        fetched = gap['refused']
        if isinstance(fetched, dict):
            ohlc = '/'.join(f"{key[0].upper()}{fetched.get(key)}"
                            for key in ('open', 'high', 'low', 'close'))
            why = f'抓到但被结构闸拒记（{ohlc}），库中无该 session'
        else:
            why = '库中无该 session'
        add('BAR_COVERAGE', 'WARN',
            f"canonical bars: {gap['ticker']} 缺 {gap['date']}（{gap['leg']} 腿当日有其他票的 bar）：{why}；"
            f"经过这一天的决策会读成 bar_missing", ticker=gap['ticker'])
    warns = [f for f in findings if f['level'] == 'WARN']
    from clawock.distributions import pending

    report = {
        'pending_splits': pending(P),
        'generated_at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'ok': not errors,
        'error_count': len(errors),
        'warn_count': len(warns),
        'findings': findings,
        # 台账而非判决：消费者（brief context / 面板）读它就能说出「今天这本账
        # 是谁定的价、主源覆盖了几只」，不必再去翻某次 cron 的 stdout。
        'quote_sources': quote_ledger,
        'bar_conflicts': bar_conflicts,
        'bar_gaps': bar_gaps,
        'bar_staleness': bar_staleness,
        'prev_close_coverage': prev_close_coverage,
    }
    return report


def validate_book_schema(document):
    """Validate the shape shared by live data and the frozen CI fixture."""
    portfolios = document.get('portfolios') if isinstance(document, dict) else None
    if not isinstance(portfolios, dict) or not portfolios:
        raise ValueError('portfolio schema: missing portfolios')
    for region, leg in portfolios.items():
        holdings = leg.get('holdings') if isinstance(leg, dict) else None
        if not isinstance(holdings, list) or any(
            not isinstance(row, dict) or not {'ticker', 'shares', 'cost_basis'} <= row.keys()
            for row in holdings
        ):
            raise ValueError(f'portfolio schema: invalid holdings in {region}')


def require_publishable_book(document, *, workspace):
    """Validate the refreshed book before it feeds a report or publication."""
    validate_book_schema(document)
    config_path = Path(workspace) / 'config/portfolio-derivations.json'
    report = check(document=document, config_path=config_path)
    failures = sorted({row['code'] for row in report['findings'] if blocks_money_publication(row)})
    if failures:
        raise ValueError('portfolio integrity: ' + ', '.join(failures))
    return report


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(
        prog='clawock integrity', description=__doc__.strip().splitlines()[0])
    parser.add_argument('portfolio', nargs='?', type=Path,
                        help='ledger to check (default: this workspace)')
    path = parser.parse_args(argv).portfolio
    report = check(path)
    safe_write_json(str(out_path()), report)
    return print_report(report)


def print_report(report):
    icon = {'ERROR': '🔴', 'WARN': '🟡'}
    for split in report.get('pending_splits', []):
        print(f"· {split['symbol']} {split['event_date']} {split['raw_ratio_text']} {split['note']}")
    if not report['findings']:
        print('✅ 数据体检全过，无异常')
    else:
        for f in report['findings']:
            loc = f"[{f.get('region') or '-'}]"
            print(f"{icon.get(f['level'], '·')} {f['code']:14s} {loc:12s} {f['msg']}")
    print(f"\n体检结论：{report['error_count']} ERROR / {report['warn_count']} WARN → "
          f"{'❌ 阻止发布' if not report['ok'] else '✅ 可发布'}")
    return 2 if not report['ok'] else 0


if __name__ == '__main__':
    sys.exit(main())
