"""Research records: agent-researched facts that postflight can cite.

A record is what only an agent can find — a title, its publisher, publication
time and URL — plus code-owned shape and ID. The number in a record reaches the
reader inside a quotation with an attribution, which is what postflight's
external-reading rule asks for; a bare value token is not enough.

This lives at the package root on purpose: `reporting` renders the records and
`harness.report` validates them, and neither may import the other as a
subpackage (see tests/package_edges.txt).
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

_SLUG = re.compile(r"[^a-z0-9_-]+")
_ISO_DATE = re.compile(r"(?<!\d)(20\d{2})-(\d{2})-(\d{2})(?!\d)")
_URL_DATE = re.compile(
    r"(?<!\d)(20\d{2})[-/](0[1-9]|1[0-2])[-/](0[1-9]|[12]\d|3[01])(?!\d)"
    r"|/(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?:/|\b|\D)"
    r"|/(20\d{2})/(0[1-9]|1[0-2])/(0[1-9]|[12]\d|3[01])\d{4,}"
)
_MOVE_CLAUSE_SPLIT = re.compile(r"[，,。；;｜|\n]+")
_UP_VERBS = r"大涨|暴涨|飙升|大升|急升|急涨|拉升|涨逾|涨超|涨近|升逾|升超|升近|上涨|上升|走高|收涨|涨|升"
_DOWN_VERBS = r"大跌|暴跌|重挫|急跌|跳水|跌逾|跌超|跌近|下跌|下降|走低|收跌|跌|挫"
_MOVE_CLAIM = re.compile(
    rf"(?P<verb>{_UP_VERBS}|{_DOWN_VERBS})\s*(?:约|近|超|逾)?\s*(?P<pct>\d+(?:\.\d+)?)\s*[%％]"
)
_UP_VERB_RE = re.compile(rf"^(?:{_UP_VERBS})$")
_HK_CODE = re.compile(r"(?<![A-Za-z0-9])(0\d{4})(?![A-Za-z0-9])")
_CN_CODE = re.compile(r"\((\d{5,6})\)")
_HSTECH_INDEX = re.compile(
    r"恒生科技指数|(?<!两倍做多)(?<!2倍做多)(?<!兩倍做多)恒生科技(?!ETF)|恒科指数|(?<!做多)恒科(?![\dA-Za-z]|ETF)|标的指数"
)
_HSI_INDEX = re.compile(r"恒生指数|恒指")
_LEVERAGED_2X_HINT = re.compile(r"(?:两倍|兩倍|2倍|2x)\s*(?:做多)?(?:恒科|恒生科技|海力士|SK海力士|ETF)", re.I)


def _norm_url(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), parts.query, ""))
    except ValueError:
        return raw


def _parse_date(text: str) -> dt.date | None:
    match = _ISO_DATE.search(str(text or ""))
    if not match:
        return None
    try:
        return dt.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _url_date(url: str) -> dt.date | None:
    match = _URL_DATE.search(str(url or ""))
    if not match:
        return None
    groups = [g for g in match.groups() if g is not None]
    if len(groups) < 3:
        return None
    try:
        return dt.date(int(groups[0]), int(groups[1]), int(groups[2]))
    except ValueError:
        return None


def _pct_conflict(claimed: float, actual: float) -> bool:
    """True when a headline's claimed move conflicts sharply with today's audited tape."""
    if claimed * actual < 0 and abs(claimed) >= 1.5 and abs(actual) >= 0.5:
        return True
    diff = abs(claimed - actual)
    if diff <= max(1.5, 0.5 * abs(actual)):
        return False
    if diff >= 3.0:
        return True
    lo = min(abs(claimed), abs(actual))
    hi = max(abs(claimed), abs(actual))
    return lo > 0 and (hi / lo) >= 1.75


def _ctx_tape_subjects(ctx: dict) -> tuple[dict[str, float], dict[str, dict]]:
    """Audited index and holding percentage moves available in `ctx`."""
    indices: dict[str, float] = {}
    idx = ctx.get("index_direction") or {}
    if isinstance(idx, dict):
        for key in ("hstech_pct", "hsi_pct", "spx_pct", "ndx_pct", "dji_pct"):
            val = idx.get(key)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                indices[key] = float(val)

    holdings: dict[str, dict] = {}
    raw_block = str(ctx.get("raw_wechat_block") or "")
    peer_scan = ctx.get("peer_scan") or {}
    for ticker, row in (ctx.get("holdings") or {}).items():
        if not isinstance(row, dict):
            continue
        pct = row.get("today_change_pct")
        if not isinstance(pct, (int, float)) or isinstance(pct, bool):
            continue
        theme = str(((peer_scan.get(ticker) or {}).get("theme") or ""))
        name = str(row.get("name") or "")
        leveraged = any(
            token in (name + " " + theme + " " + raw_block).lower()
            for token in ("2x", "2倍", "两倍", "兩倍")
        ) and (
            "2倍" in name or "两倍" in name or "2x" in name.lower()
            or f"**{ticker}**" in raw_block and ("2倍" in raw_block or "两倍" in raw_block)
            or ticker in {"07226", "07709", "07552", "07200"}
        )
        holdings[str(ticker)] = {
            "pct": float(pct),
            "name": name,
            "theme": theme,
            "leveraged": leveraged,
        }
    for row in ctx.get("anomalies") or []:
        if not isinstance(row, dict) or not row.get("ticker"):
            continue
        ticker = str(row["ticker"])
        pct = row.get("move_pct")
        if ticker not in holdings and isinstance(pct, (int, float)) and not isinstance(pct, bool):
            holdings[ticker] = {
                "pct": float(pct),
                "name": "",
                "theme": str(((peer_scan.get(ticker) or {}).get("theme") or "")),
                "leveraged": ticker in {"07226", "07709", "07552", "07200"},
            }
    return indices, holdings


def _target_tickers(key: str, title: str, holdings: dict[str, dict]) -> list[str]:
    key_upper = str(key or "").upper()
    hits = [t for t in holdings if t.upper() in key_upper or t in title]
    return hits


def record_conflicts(key: str, record: dict, ctx: dict) -> list[str]:
    """Return concrete reasons a research record must not be cited as today's fact."""
    if not isinstance(record, dict) or not isinstance(ctx, dict):
        return []
    reasons: list[str] = []
    session_date = _parse_date(ctx.get("date") or "")
    pub_date = _parse_date(record.get("published_at") or "")
    u_date = _url_date(record.get("url") or "")

    if u_date and pub_date and u_date != pub_date:
        reasons.append(
            f"url_date_mismatch: URL 日期 {u_date.isoformat()} 与 published_at {pub_date.isoformat()} 不一致"
        )
    effective_date = u_date or pub_date
    stale_prior_day = False
    if session_date and effective_date:
        age_days = (session_date - effective_date).days
        if age_days > 3 or age_days < -1:
            reasons.append(
                f"stale_date: 记录日期 {effective_date.isoformat()} 与本场日期 {session_date.isoformat()} 相差 {age_days} 天"
            )
        elif age_days >= 1:
            stale_prior_day = True

    title = str(record.get("title") or record.get("claim") or "")
    indices, holdings = _ctx_tape_subjects(ctx)
    targets = _target_tickers(key, title, holdings)
    for clause in _MOVE_CLAUSE_SPLIT.split(title):
        if not clause.strip():
            continue
        for match in _MOVE_CLAIM.finditer(clause):
            verb = match.group("verb")
            pct_val = float(match.group("pct"))
            claimed = pct_val if _UP_VERB_RE.match(verb) else -pct_val
            prefix = clause[: match.start()]
            # If the clause explicitly attributes this move to a DIFFERENT stock code
            # (e.g. 兆易创新(03986)涨逾8%), do not compare it against a holding's move.
            explicit_codes = set(_HK_CODE.findall(prefix)) | set(_CN_CODE.findall(prefix))
            other_codes = {c for c in explicit_codes if c not in holdings}

            # 1. Index move checks (HSTECH / HSI)
            checked_subject = False
            if "hstech_pct" in indices and _HSTECH_INDEX.search(prefix) and not _LEVERAGED_2X_HINT.search(prefix):
                checked_subject = True
                actual = indices["hstech_pct"]
                if stale_prior_day or _pct_conflict(claimed, actual):
                    reasons.append(
                        f"tape_conflict: 标题称恒生科技指数 {claimed:+.2f}%，与本代实测 {actual:+.2f}% 冲突"
                    )
            elif "hsi_pct" in indices and _HSI_INDEX.search(prefix):
                checked_subject = True
                actual = indices["hsi_pct"]
                if stale_prior_day or _pct_conflict(claimed, actual):
                    reasons.append(
                        f"tape_conflict: 标题称恒指 {claimed:+.2f}%，与本代实测 {actual:+.2f}% 冲突"
                    )

            if checked_subject or other_codes:
                continue

            # 2. Holding / leveraged-ETF move checks
            matched_ticker = next((t for t in holdings if t in prefix), None)
            if matched_ticker is None and _LEVERAGED_2X_HINT.search(prefix):
                lev_targets = [t for t in targets if holdings[t].get("leveraged")]
                if len(lev_targets) == 1:
                    matched_ticker = lev_targets[0]
            if matched_ticker is None:
                for t in targets:
                    name = holdings[t].get("name") or ""
                    if name and len(name) >= 2 and name in prefix:
                        matched_ticker = t
                        break
            if matched_ticker is not None:
                actual = holdings[matched_ticker]["pct"]
                if stale_prior_day or _pct_conflict(claimed, actual):
                    reasons.append(
                        f"tape_conflict: 标题称 {matched_ticker} {claimed:+.2f}%，与本代实测 {actual:+.2f}% 冲突"
                    )
    return reasons


def filter_for_context(records: dict[str, dict], ctx: dict) -> tuple[dict[str, dict], list[dict]]:
    """Keep only records whose date and headline tape readings do not conflict with `ctx`."""
    kept: dict[str, dict] = {}
    rejected: list[dict] = []
    for key, row in (records or {}).items():
        if not isinstance(row, dict):
            continue
        reasons = record_conflicts(key, row, ctx)
        if reasons:
            rejected.append({"key": key, "title": str(row.get("title") or ""), "reasons": reasons})
        else:
            kept[key] = row
    return kept, rejected


class ResearchError(ValueError):
    """A findings payload that cannot become citable records."""


def _slug(value: str) -> str:
    slug = _SLUG.sub("_", str(value or "").strip().lower()).strip("_")
    return slug[:48]


def _is_records_envelope(payload: dict) -> bool:
    if "records" not in payload:
        return False
    inner = payload["records"]
    # A bare mapping could conceivably contain a record keyed literally
    # "records"; a single record carries string metadata fields rather than
    # nested record dicts or a list.
    if isinstance(inner, dict) and any(
        isinstance(inner.get(field), str)
        for field in ("title", "claim", "publisher", "source", "outlet")
    ):
        return False
    return True


def normalise(payload) -> dict[str, dict]:
    """`{key: {title, publisher, published_at, url}}` from a findings payload.

    Accepts a list of records, a `{key: record}` mapping, or
    `{"records": [...] | {...}}`. Mapping keys are preserved as semantic slugs
    so `normalise()` is idempotent and `research.json` written by the runner
    round-trips through `load()`. A record without a title or a publisher is
    dropped: postflight cannot cite it, and a record the validator will not
    accept must not reach the brief.
    """
    rows = (
        payload["records"]
        if isinstance(payload, dict) and _is_records_envelope(payload)
        else payload
    )
    if isinstance(rows, list):
        items = [
            (row.get("key") if isinstance(row, dict) else None, row)
            for row in rows
        ]
    elif isinstance(rows, dict):
        items = list(rows.items())
    else:
        raise ResearchError("findings must be a list, a mapping, or {'records': ...}")
    records: dict[str, dict] = {}
    seen_url_title: set[tuple[str, str]] = set()
    for index, (raw_key, row) in enumerate(items):
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or row.get("claim") or "").strip()
        source = str(
            row.get("source") or row.get("publisher") or row.get("outlet") or ""
        ).strip()
        if not title or not source:
            continue
        url = str(row.get("url") or "").strip()
        norm_url = _norm_url(url)
        if norm_url:
            dedup_key = (norm_url, title)
            if dedup_key in seen_url_title:
                continue
            seen_url_title.add(dedup_key)
        key = _slug(raw_key) or _slug(row.get("key")) or f"record_{index + 1}"
        while key in records:
            key = f"{key}_{index}"
        records[key] = {
            "title": title,
            "publisher": source,
            "published_at": str(
                row.get("published_at") or row.get("published") or ""
            ).strip(),
            "url": url,
        }
    if not records:
        raise ResearchError("no citable record (title and publisher are required)")
    return records


def dump(path: Path | str, payload) -> dict[str, dict]:
    """Normalise and write citable research records as `{"records": {...}}`."""
    records = normalise(payload)
    Path(path).write_text(
        json.dumps({"records": records}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return records


def load(path: Path | str) -> dict[str, dict]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return normalise(raw)


def merge(context: dict, records: dict[str, dict]) -> dict:
    """The generation context plus a `research` root, without mutating the input."""
    merged = dict(context)
    merged["research"] = dict(records)
    return merged
