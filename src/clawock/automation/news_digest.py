#!/usr/bin/env python3
"""
KCNyu daily 21:00 HKT US news digest.

Fetches news for active US holdings (past 48h), calls MiniMax M3 to distill
actionable bullets, and writes
assets/data/us_news_digest.json.

News source chain (per-ticker fallback):
  1. Finnhub company-news (rich: headline + summary + source attribution)
  2. Google News RSS (free, no key; title-only; used when Finnhub key absent
     or returns empty for a ticker)

Env: MINIMAX_API_KEY required; FINNHUB_API_KEY optional.
"""

from clawock.market_data import news_facts
from clawock.paths import portfolio_path
from clawock.safe_io import safe_write_json, to_number as _share_number
import json
import os
from datetime import datetime, timedelta, timezone

import requests

from clawock import instruments as instrument_registry
from clawock.automation.llm import chat
from clawock.automation.output_validate import validate_sections
from clawock.market_data.sentiment import fetch_google_news
from clawock.sessions import hkt_today
from clawock.workspace import workspace_root

# Sections build_user_prompt demands, checked on the way out (#1264).
# `移动信号`, not `Top`: a bare case-insensitive `top` also matches
# "stop-loss", which would wave through a digest with no signals section.
DIGEST_REQUIRED_SECTIONS = ('移动信号', 'Per-ticker')

# Serialized-size budget for the raw-news JSON embedded in the prompt. The old
# `json.dumps(raw)[:25000]` slice cut mid-string on busy days: a malformed JSON
# tail plus tickers that silently vanished while the digest was still expected
# to cover them (#959). Tickers are now included or skipped WHOLE; skipped ones
# are declared in `_omitted_tickers` so the model reports the gap instead of
# inventing around it.
NEWS_PROMPT_BUDGET_CHARS = 25_000

# Per-attempt seconds for this job's one generation. See the call site in
# main() for why it must not be smaller than the primary's share of the chain
# deadline; tests/test_llm_workflow_deadlines.py enforces it for every LLM job.
NEWS_DIGEST_LLM_TIMEOUT_SECONDS = 300


def _compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def build_news_payload(raw, budget=NEWS_PROMPT_BUDGET_CHARS):
    """Whole-ticker projection of the fetched news under a serialized budget.

    Inclusion order follows `raw` so earlier (portfolio-order) tickers win
    contention. The `_omitted_tickers` manifest rides inside the payload, so it
    is reserved before the first ticker AND reconciled after the last: a long
    omission list grows the manifest past its empty-list reservation, which is
    how 288 omissions pushed a 25,000-char budget to 26,602 (#989). The
    reconciliation demotes whole tickers from the tail of the included set —
    never a slice — until the serialized payload really fits. The one case that
    still exceeds `budget` is a manifest that alone is bigger than it: naming
    what was dropped is the honesty record, so it is kept whole rather than cut.
    """
    included = {}
    omitted = []
    used = len(_compact({'_omitted_tickers': omitted}))
    for ticker, items in raw.items():
        piece = len(_compact({ticker: items})) + 1  # + separator overhead
        if used + piece <= budget:
            included[ticker] = items
            used += piece
        else:
            omitted.append(ticker)
    if omitted:
        included['_omitted_tickers'] = omitted
    # Demote from the tail so the surviving set stays a prefix of `raw` and the
    # manifest stays in input order: a demoted ticker precedes every ticker the
    # greedy pass had already skipped.
    tail = [ticker for ticker in raw if ticker in included]
    while tail and len(_compact(included)) > budget:
        ticker = tail.pop()
        del included[ticker]
        omitted.insert(0, ticker)
        included['_omitted_tickers'] = omitted
    return included


def _fetch_finnhub(ticker, since, until, key):
    """Returns list of dicts (may be empty) or None on error."""
    try:
        r = requests.get(
            'https://finnhub.io/api/v1/company-news',
            params={'symbol': ticker, 'from': since, 'to': until},
            headers={'X-Finnhub-Token': key},
            timeout=15,
        )
        if r.status_code != 200:
            return None
        items = r.json() or []
        return [
            {
                'headline': it.get('headline', '')[:200],
                'summary':  (it.get('summary', '') or '')[:400],
                'datetime': it.get('datetime'),
                'source':   it.get('source', ''),
                'origin':   'finnhub',
                **{k: it[k] for k in ('event_type', 'impact_direction') if k in it},
                'url':      it.get('url', ''),
            }
            for it in items[:5]
        ]
    except Exception:
        return None


def _fetch_gnews(ticker):
    """Google News RSS fallback. Title-only; no summary."""
    items, status = fetch_google_news(
        f'{ticker} stock', hl='en-US', gl='US', limit=5, return_status=True)
    news = [
        {
            'headline': it.get('title', '')[:200],
            'summary':  '',  # GNews RSS doesn't carry body
            'datetime': it.get('published'),
            'source':   it.get('source', '') or 'Google News',
            'origin':   'gnews-rss',
            'url':      it.get('url', ''),
        }
        for it in items
    ]
    return news, status


def fetch_news(tickers, since_days=2):
    finnhub_key = os.environ.get('FINNHUB_API_KEY')
    today = hkt_today()
    since = (today - timedelta(days=since_days)).isoformat()
    until = today.isoformat()
    out = {}
    source_status = {}
    for t in tickers:
        items = None
        statuses = {
            'finnhub': 'not_configured' if not finnhub_key else 'not_attempted',
            'google_news': 'not_attempted',
        }
        if finnhub_key:
            items = _fetch_finnhub(t, since, until, finnhub_key)
            statuses['finnhub'] = (
                'failed' if items is None
                else ('success' if items else 'success_empty')
            )
        # Fall back to GNews if Finnhub absent, errored, or returned empty list
        if not items:
            why = 'no FINNHUB_KEY' if not finnhub_key else ('error' if items is None else 'empty')
            gn, gn_status = _fetch_gnews(t)
            statuses['google_news'] = (
                'success' if gn_status == 'ok' else gn_status)
            print(f'  {t}: 0 finnhub ({why}) → {len(gn)} gnews')
            out[t] = gn
        else:
            print(f'  {t}: {len(items)} finnhub')
            out[t] = items
        source_status[t] = statuses
    return out, source_status


def _write_artifact(tickers, raw, source_status, *, digest='', no_material_news=False,
                    held_via=None, digest_mode='llm'):
    source_per_ticker = {
        ticker: (items[0]['origin'] if items else 'none')
        for ticker, items in raw.items()
    }
    out = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'lookback_hours': 48,
        'tickers': tickers,
        # which held fund each issuer is being read for (PLTR is in the list
        # because we hold PLTU); empty when the holding reports for itself
        'held_via': held_via or {},
        'digest_markdown': digest.strip(),
        'digest_mode': 'empty' if no_material_news else digest_mode,
        'raw_news_counts': {ticker: len(items) for ticker, items in raw.items()},
        # Persist only licensable evidence metadata. Summaries/article bodies stay
        # in-memory for digest generation and are deliberately excluded here.
        news_facts.FIELD: news_facts.VERSION,
        'raw_news_evidence': {
            ticker: [
                {
                    **{key: item.get(key) for key in ('headline', 'datetime', 'source', 'origin', 'url')},
                    'news_facts': news_facts.attach(item, item['origin'])['news_facts'],
                }
                for item in items
            ]
            for ticker, items in raw.items()
        },
        'news_source_per_ticker': source_per_ticker,
        'source_status': source_status,
        'no_material_news': no_material_news,
    }
    # The book named by CLAWOCK_WORKSPACE, not the process cwd (#2597).
    data_dir = workspace_root() / 'assets' / 'data'
    os.makedirs(data_dir, exist_ok=True)
    safe_write_json(str(data_dir / 'us_news_digest.json'), out)
    return out


def build_user_prompt(news_payload, held_via):
    """Assemble the user turn. The JSON fence embeds exactly the serialization
    the budget was enforced against — `_compact`, byte for byte (#1000). The
    first cut embedded `json.dumps(news_payload)` with default separators, so a
    payload that measured just under 25,000 shipped larger and the budget was
    not an upper bound on what actually left the door."""
    return (
        "下面 US holdings 过去 48h 新闻 (来源 Finnhub 或 Google News RSS, "
        "每条 `origin` 字段标注). 提炼成 markdown digest:\n\n"
        "## 格式 (严格遵守)\n\n"
        "### Top 3-5 移动信号 (跨 ticker 排序)\n"
        "- **TICKER** · 事实（附已有来源）\n  - 持仓影响：单独写判断，保留不确定性\n"
        "- ...\n\n"
        "### Per-ticker 简报 (有新闻才列)\n"
        "- **TICKER** · 关键事件 · 影响判断（1 行，已在上节详述的事件只列简短结论）\n\n"
        "### 风险 watch (若有)\n"
        "- 任何 financial guidance / regulatory / 大股东减持 / 失败合约 等 risk 关键词\n\n"
        "要求:\n"
        "- 这是 digest 不是 brief：短即是特性，密度优先，长度自己判断\n"
        "- 重复 / 营销稿 / 通用市场新闻 -> 忽略\n"
        "- 优先 ticker-specific catalyst (财报 / 合约 / 监管 / 大单)\n"
        "- gnews-rss 项只有标题没 summary, 要靠标题关键词判断, 不要编造细节\n"
        "- 不许说 \"需要进一步研究\" 这种废话\n"
        + (f"- 持仓映射: 以下公司是通过杠杆 ETF 持有的 {json.dumps(held_via, ensure_ascii=False)};"
           " 写 implication 时点明持有的是哪只 ETF, 并说明 2x 会放大该消息\n" if held_via else "")
        + "- 若 Raw news 含 `_omitted_tickers`，这些 ticker 的新闻因 prompt 预算被整体省略，"
          "对应小节必须如实写数据缺口，禁止编造\n"
        + "- 直接出 markdown\n\n"
        +
        f"Raw news (JSON):\n```json\n{_compact(news_payload)}\n```\n"
    )


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(prog="clawock-news-digest", description=__doc__)
    parser.parse_args(argv)
    pf = json.load(open(portfolio_path()))
    held = [h['ticker'] for h in pf['portfolios']['us_stocks']['holdings']
            if (_share_number(h.get('shares', 0)) or 0) > 0]
    # Ask about the company, not the fund. A 2x single-stock ETF publishes nothing:
    # Finnhub returned success_empty for PLTU/RKLX/SPCH every day and Google News
    # filled the gap with ETF marketing copy, which the digest then dutifully
    # summarised as "no company-level news". An index fund has no issuer at all.
    tickers, held_via = [], {}
    for holding in held:
        resolved = instrument_registry.look_through(holding)
        issuer = resolved['issuer']
        if not issuer:
            continue                                  # index/sector fund: nobody reports
        if issuer not in tickers:
            tickers.append(issuer)
        if resolved['kind'] == 'look_through':
            held_via.setdefault(issuer, []).append(holding)

    raw, source_status = fetch_news(tickers, since_days=2)
    if not any(raw.values()):
        successful_empty = any(
            status == 'success_empty'
            for ticker_status in source_status.values()
            for status in ticker_status.values()
        )
        if tickers and not successful_empty:
            raise RuntimeError('news: all sources failed')
        _write_artifact(
            tickers, raw, source_status, no_material_news=True, held_via=held_via)
        print('all sources returned no material news — wrote explicit empty digest')
        return 0

    system = "You are Rick, kcn's stock analyst. Distill US holding news into actionable bullets."

    news_payload = build_news_payload(raw)

    user = build_user_prompt(news_payload, held_via)

    # News digest: short output but enable thinking helps prioritize signal vs noise
    # timeout, not the 180s default: the chain deadline this workflow sets gives
    # the primary 0.6 x 360 = 216s, and a per-attempt slice smaller than that
    # share cannot be finished by adding attempts -- it just spends the share on
    # copies of the same doomed call. That is how the weekly review lost
    # 2026-W33 and 2026-W35. Clamped down to the share by _attempt_timeout.
    try:
        digest = chat(system=system, user=user, max_tokens=32000, temperature=0.5,
                      timeout=NEWS_DIGEST_LLM_TIMEOUT_SECONDS)
    except RuntimeError as exc:
        if '429 rate limit' not in str(exc):
            raise
        # Publish fresh, attributable metadata only. No invented analysis or stale reuse.
        lines = ['## 新闻索引（模型限流，仅列来源）',
                 '- 本次未生成分析。以下按标的列出本轮采集的新闻条数，未判断事件方向、重要性或交易影响。',
                 '- 请查阅原始来源核实标题与发布时间。零条记录不代表没有新闻，具体覆盖以各来源采集状态为准。']
        lines.extend(f'- {ticker} · {len(items)} 条' for ticker, items in raw.items())
        digest = validate_sections('\n'.join(lines), label='news metadata',
                                   required=('新闻索引', '模型限流'), min_chars=100)
        _write_artifact(tickers, raw, source_status, digest=digest,
                        held_via=held_via, digest_mode='metadata_only')
        print('::warning::News digest rate limited; published evidence metadata only')
        return 0
    # Refuse before the artifact is written (#1264): us_news_digest.json is
    # read by the brief and by news_evidence_graph, both of which treat an
    # empty digest_markdown as "no news" rather than "the model failed".
    # 风险 watch is deliberately not required — the prompt makes it conditional
    # ("若有"). The floor is ~1/3rd of a live digest (2026-09-01 ran 1,079).
    validate_sections(digest, label='news digest',
                      required=DIGEST_REQUIRED_SECTIONS, min_chars=300)

    _write_artifact(tickers, raw, source_status, digest=digest, held_via=held_via)
    print(f'  digest size: {len(digest)} chars')
    return 0


if __name__ == '__main__':
    main()
