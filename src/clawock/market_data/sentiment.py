#!/usr/bin/env python3
"""Daily bilingual Google News scan for every active holding.

Writes: assets/data/sentiment.json
"""

from clawock.market_data import news_facts
from clawock.paths import portfolio_path as book_path, sidecar_dir
from clawock.safe_io import to_number as _share_number
import argparse
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import requests

from clawock.safe_io import safe_write_json
from clawock.workspace import workspace_root

UA = 'clawock-sentiment-scan/1.0 (github.com/KCNyu/clawock)'
HEADERS = {'User-Agent': UA}

TIMEOUT = 10
SOURCE_STATUS = {'google_news': 'failed'}


def load_tickers(workspace):
    p = json.loads((book_path(workspace)).read_text(encoding="utf-8"))
    out = []
    for region in ('us_stocks', 'hk_stocks'):
        for h in p['portfolios'].get(region, {}).get('holdings', []):
            if (_share_number(h.get('shares', 0)) or 0) > 0:
                out.append({
                    'ticker': h['ticker'],
                    'name':   h.get('name', ''),
                    'region': region,
                })
    return out


def google_news_url(query, hl='en-US', gl='US', ceid=None):
    """The Google News RSS search URL. `ceid` defaults to `<gl>:<language>`;
    Google redirects that for Chinese editions (`CN:zh` → `CN:zh-Hans`), so a
    caller on a time budget names it."""
    ceid = ceid or f'{gl}:{hl.split("-")[0]}'
    return f'https://news.google.com/rss/search?q={quote(query)}&hl={hl}&gl={gl}&ceid={ceid}'


_NEWS_BOILERPLATE = re.compile(
    r'\b(?:option chain|options?$|stock price, analysis, news and trading ideas|'
    r'stock quote|share price (?:and|&|\|) news|historical data|'
    r'(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+'
    r'(?:\d{1,2}\s+)?20\d{2}\s+\d+(?:\.\d+)?\s+(?:call|put))\b', re.I)


def news_headline_is_usable(item):
    """Distinguish headlines from quoted instrument and navigational pages."""
    title = (item.get('title') or item.get('headline') or '') if isinstance(item, dict) else item
    return isinstance(title, str) and bool(title.strip()) and not _NEWS_BOILERPLATE.search(title)


def parse_google_news(text, limit=8):
    """Headlines from one Google News RSS answer (raises on a non-feed body)."""
    root = ET.fromstring(text)
    if root.find("channel") is None:
        raise ValueError("expected Google News RSS channel")
    items = []
    for it in root.findall('.//item')[:limit]:
        title = (it.findtext('title') or '').strip()
        pub   = (it.findtext('pubDate') or '').strip()
        src   = ''
        src_el = it.find('source')
        if src_el is not None:
            src = (src_el.text or '').strip()
        link = (it.findtext('link') or '').strip()
        # Strip " - source" suffix in title
        if ' - ' in title:
            title = title.rsplit(' - ', 1)[0]
        items.append({
            'title': title,
            'source': src,
            'published': pub,
            'url': link,
        })
    return items


def fetch_google_news(query, hl='en-US', gl='US', limit=8, return_status=False):
    """Returns up to `limit` recent headlines from Google News RSS."""
    try:
        url = google_news_url(query, hl=hl, gl=gl)
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if r.status_code != 200:
            return ([], 'failed') if return_status else []
        items = parse_google_news(r.text, limit)
        SOURCE_STATUS['google_news'] = 'ok'
        if return_status:
            return items, ('ok' if items else 'success_empty')
        return items
    except Exception as e:
        print(f'  ⚠️ google-news {query}: {e}', file=sys.stderr)
        return ([], 'failed') if return_status else []


def scan_ticker(t):
    """Fetch per-ticker Google News fields."""
    tk = t['ticker']
    name = t['name']
    region = t['region']

    print(f'  [{region[:2]}] {tk} {name[:18]}', end='  ', flush=True)
    result = {
        'google_news_en':     [],
        'google_news_zh':     [],
    }

    if region == 'us_stocks':
        result['google_news_en'] = fetch_google_news(f'{tk} stock', hl='en-US', gl='US', limit=6)
        print(f'en_news={len(result["google_news_en"])}', flush=True)
    else:  # hk_stocks
        # HK: search by Chinese name first (richer signal than ticker number)
        if name:
            result['google_news_zh'] = fetch_google_news(name, hl='zh-CN', gl='HK', limit=6)
        # Also English search using "{ticker} HK" gives institutional coverage
        result['google_news_en'] = fetch_google_news(f'{tk} HK stock', hl='en-US', gl='US', limit=4)
        print(f'zh_news={len(result["google_news_zh"])} en_news={len(result["google_news_en"])}', flush=True)

    return result


def main(argv=None):
    parser = argparse.ArgumentParser(prog='clawock sentiment', description=__doc__.splitlines()[0])
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    workspace = workspace_root(args.workspace)
    output = args.output or sidecar_dir(workspace) / "sentiment.json"
    if not output.is_absolute():
        output = workspace / output

    SOURCE_STATUS['google_news'] = 'failed'
    tickers = load_tickers(workspace)
    print(f'Scanning {len(tickers)} active tickers …')

    out = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'sources': ['google-news-rss'],
        'tickers': tickers,
    }

    for row in tickers:
        row.update(scan_ticker(row))
        time.sleep(0.3)

    out['source_status'] = dict(SOURCE_STATUS)

    output.parent.mkdir(parents=True, exist_ok=True)
    out[news_facts.FIELD] = news_facts.VERSION
    for block in out['tickers']:
        for section in ('google_news_en', 'google_news_zh'):
            block[section] = [news_facts.attach(item, 'gnews-rss') for item in block.get(section) or []]
    safe_write_json(output, out)
    print(f'\n✓ wrote {output} ({len(out["tickers"])} tickers, {output.stat().st_size:,} bytes)')


if __name__ == '__main__':
    sys.exit(main() or 0)
