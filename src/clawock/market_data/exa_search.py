"""Public-query Exa Lite searches. Never submit desk context or credentials elsewhere."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from clawock.credentials import load_api_keys
from clawock.workspace import workspace_root

# Lite at $0.004 per request. Reserve before I/O, including uncertain failures.
MONTH_LIMIT = 2475  # rolling 31 days, $9.90
DAILY_LIMIT = 112
BURST_LIMIT = 5  # rolling 20 minutes, shorter than the scheduled slot spacing
TTL = 900


class Unavailable(RuntimeError):
    """Only fixed, public reasons may reach the provider status."""


def search(query, *, count, days, workspace=None, now=None, directory=None, domains=()):
    key = load_api_keys(Path(workspace or workspace_root()) / '.api_keys').get('EXA_API_KEY')
    if not key:
        raise Unavailable('missing local credential')
    if not query.strip() or len(query) > 256 or count < 1 or not 1 <= days <= 31:
        raise Unavailable('check query (1–256), count and days (1–31)')
    now = now or datetime.now(timezone.utc)
    stamp = now.timestamp()
    count = min(count, 5)
    digest = hashlib.sha256(json.dumps([query, count, days, *domains]).encode()).hexdigest()
    directory = directory or Path.home() / '.cache' / 'clawock' / 'exa'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / 'search.sqlite', timeout=0.25)) as db:
        # Reserve before network I/O, including failed and interrupted requests.
        with db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS calls (at REAL, digest TEXT, rows TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS pause (until REAL)')
            db.execute('DELETE FROM calls WHERE at <= ?', (stamp - 31 * 86400,))
            db.execute("UPDATE calls SET rows='[]' WHERE at<=? AND rows IS NOT NULL AND rows!='[]'",
                       (stamp - TTL,))
            db.execute('DELETE FROM pause WHERE until<=?', (stamp,))
            cached = db.execute('SELECT rows FROM calls WHERE digest=? AND at>? AND rows IS NOT NULL',
                                (digest, stamp - TTL)).fetchone()
            if cached:
                return json.loads(cached[0])
            if db.execute('SELECT 1 FROM pause').fetchone():
                raise Unavailable('account cooldown')
            total, today, burst, last, failure = db.execute(
                'SELECT count(*), count(CASE WHEN at>? THEN 1 END), '
                'count(CASE WHEN at>? THEN 1 END), max(at), '
                'max(CASE WHEN rows IS NULL THEN at END) FROM calls',
                (stamp - 86400, stamp - 1200),
            ).fetchone()
            if total >= MONTH_LIMIT:
                raise Unavailable('31d budget')
            if today >= DAILY_LIMIT:
                raise Unavailable('24h budget')
            if burst >= BURST_LIMIT:
                raise Unavailable('20min budget')
            if failure is not None and stamp - failure < TTL:
                raise Unavailable('cooldown')
            if last is not None and stamp - last < 1:
                raise Unavailable('rate limit')
            call = db.execute('INSERT INTO calls VALUES (?, ?, NULL)', (stamp, digest)).lastrowid
        response = requests.post(
            'https://api.exa.ai/search', headers={'x-api-key': key},
            json={'query': query, 'type': 'lite', 'numResults': count,
                  **({'includeDomains': list(domains)} if domains else {}),
                  'startPublishedDate': (now - timedelta(days=days)).isoformat(),
                  'endPublishedDate': now.isoformat(), 'contents': {'text': {'maxCharacters': 500}}},
            timeout=(2, 5), allow_redirects=False,
        )
        if response.status_code in (401, 402, 403, 429):
            seconds = 3600 if response.status_code == 429 else 86400
            with db:
                db.execute('INSERT INTO pause VALUES (?)', (stamp + seconds,))
        if response.status_code != 200:
            raise Unavailable(f'HTTP {response.status_code}')
        rows = response.json()['results']
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise Unavailable('invalid response')
        rows = [{k: r.get(k) for k in ('title', 'url', 'publishedDate', 'text')} for r in rows[:count]]
        data = json.dumps(rows, ensure_ascii=False)
        if key in data:
            raise Unavailable('invalid response')
        with db:
            db.execute('UPDATE calls SET rows=? WHERE rowid=? AND at=?', (data, call, stamp))
        return rows
