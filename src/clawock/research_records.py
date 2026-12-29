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
import math
import re
from pathlib import Path

from clawock import report_metrics
from urllib.parse import urlsplit, urlunsplit

_SLUG = re.compile(r"[^a-z0-9_-]+")
_ISO_DATE = re.compile(r"(?<!\d)(20\d{2})-(\d{2})-(\d{2})(?!\d)")
_URL_DATE = re.compile(
    r"(?<!\d)(20\d{2})[-/](0[1-9]|1[0-2])[-/](0[1-9]|[12]\d|3[01])(?!\d)"
    r"|/(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?:/|\b|\D)"
    r"|/(20\d{2})/(0[1-9]|1[0-2])/(0[1-9]|[12]\d|3[01])\d{4,}"
)
_MOVE_CLAUSE_SPLIT = re.compile(r"[，。；;｜|\n]+|,(?!\d{3}\b)")
_UP_VERBS = r"大涨|暴涨|飙升|大升|急升|急涨|拉升|涨逾|涨超|涨近|升逾|升超|升近|上涨|上升|走高|收涨|涨|升"
_DOWN_VERBS = r"大跌|暴跌|重挫|急跌|跳水|跌逾|跌超|跌近|下跌|下降|走低|收跌|跌|挫"
_MOVE_CLAIM = re.compile(
    rf"(?P<verb>{_UP_VERBS}|{_DOWN_VERBS})\s*(?:约|近|超|逾)?\s*(?P<pct>\d+(?:\.\d+)?)\s*[%％]"
)
_UP_VERB_RE = re.compile(rf"^(?:{_UP_VERBS})$")
_EN_UP_VERBS = (
    r"up|rises?|rose|gains?|gained|jumps?|jumped|surges?|surged|soars?|soared|"
    r"rallies|rallied|rally|climbs?|climbed|advances?|advanced|adds?|added|"
    r"pops?|popped|edges?\s+up|ticks?\s+up|rebounds?|rebounded"
)
_EN_DOWN_VERBS = (
    r"down|falls?|fell|drops?|dropped|slips?|slipped|slides?|slid|sinks?|sank|"
    r"plunges?|plunged|tumbles?|tumbled|declines?|declined|loses?|lost|"
    r"retreats?|retreated|sheds?|shed|dips?|dipped|edges?\s+down|ticks?\s+down|"
    r"tanks?|tanked|slumps?|slumped"
)
_EN_MOVE_CLAIM = re.compile(
    rf"\b(?P<verb>{_EN_UP_VERBS}|{_EN_DOWN_VERBS})\b\s*"
    rf"(?:by\s+|about\s+|nearly\s+|over\s+|more\s+than\s+|around\s+|as\s+much\s+as\s+)?"
    rf"(?P<pct>\d+(?:\.\d+)?)\s*%",
    re.IGNORECASE,
)
_EN_UP_VERB_RE = re.compile(rf"^(?:{_EN_UP_VERBS})$", re.IGNORECASE)
_SIGNED_PCT_CLAIM = re.compile(r"(?<![A-Za-z0-9.])(?P<sign>[+-])\s*(?P<pct>\d+(?:\.\d+)?)\s*[%％]")
# Multi-day / non-session horizon markers: a YTD or weekly statistic must not
# be rejected as a conflict against today's single-session tape.
_NON_SESSION_HORIZON = re.compile(
    r"this\s+week|weekly|this\s+month|monthly|this\s+year|year-to-date|\bytd\b|"
    r"month-to-date|\bmtd\b|in\s+20\d{2}|past\s+\d+\s+(?:days?|weeks?|months?)|"
    r"52-week|5-day|10-day|本周|本月|今年以来|年内|近一周|近一月|近五日|累计|过去\s*\d+\s*[天周月]",
    re.IGNORECASE,
)
_CLOCK_RE = re.compile(r"\d{1,2}:\d{2}")
_HK_CODE = re.compile(r"(?<![A-Za-z0-9])(0\d{4})(?![A-Za-z0-9])")
_CN_CODE = re.compile(r"\((\d{5,6})\)")
_PAREN_US_CODE = re.compile(r"\((?:(?:NASDAQ|NYSE|AMEX)\s*:\s*)?([A-Z]{2,5})\)")
_HSTECH_INDEX = re.compile(
    r"恒生科技指数|(?<!两倍做多)(?<!2倍做多)(?<!兩倍做多)恒生科技(?!ETF)|"
    r"恒科指数|(?<!做多)恒科(?![\dA-Za-z]|ETF)|标的指数|\bHSTECH\b|Hang\s+Seng\s+Tech",
    re.IGNORECASE,
)
_HSI_INDEX = re.compile(r"恒生指数|恒指|\bHSI\b|Hang\s+Seng(?!\s+Tech)", re.IGNORECASE)
_SPX_INDEX = re.compile(r"S&P\s*500|S&P500|\bSPX\b|标普\s*500|标普", re.IGNORECASE)
_NDX_INDEX = re.compile(
    r"Nasdaq[\s-]*100|\bNasdaq\b(?!\s*:)|\bNDX\b|\bIXIC\b|纳斯达克\s*100|纳斯达克|纳指",
    re.IGNORECASE,
)
_DJI_INDEX = re.compile(r"Dow\s+Jones(?:\s+Industrial\s+Average)?|\bDJIA\b|\bDJI\b|\bDow\b|道琼斯|道指", re.IGNORECASE)
_LEVERAGED_2X_HINT = re.compile(
    r"(?:两倍|兩倍|2倍|2x|3x)\s*(?:做多|leveraged|long|bull)?\s*(?:恒科|恒生科技|海力士|SK海力士|ETF)?",
    re.IGNORECASE,
)
# Non-financial political/tabloid outlets that occasionally surface in Google
# News RSS or web search. They carry zero exchange/institutional authority for
# equity reports and trigger upstream provider input-safety blocks (HTTP 400
# `input new_sensitive (1026)`) as well as downstream messaging risk.
_BLOCKED_OUTLET_PATTERNS = (
    ("大纪元/Epoch Times", re.compile(r"大[紀纪]元|epoch\s*times|epochtimes\.com", re.IGNORECASE)),
    ("新唐人/NTD", re.compile(r"新唐人|\bntdtv\b|ntdtv\.com", re.IGNORECASE)),
    ("希望之声", re.compile(r"希望之[聲声]|soundofhope\.org", re.IGNORECASE)),
    ("自由亚洲电台/RFA", re.compile(r"自由[亞亚]洲[電电]台|\brfa\.org\b", re.IGNORECASE)),
    ("美国之音/VOA", re.compile(r"美[國国]之音|voachinese\.com|voanews\.com", re.IGNORECASE)),
    ("看中国/Vision Times", re.compile(r"看中[國国]|secretchina\.com|visiontimes\.com", re.IGNORECASE)),
)


def blocked_outlet_reason(*, publisher: str = "", title: str = "", url: str = "") -> str:
    """Return a non-empty reason when a news item comes from a blocked non-financial outlet."""
    haystack = " ".join(part for part in (publisher, title, url) if part)
    if not haystack:
        return ""
    for label, pattern in _BLOCKED_OUTLET_PATTERNS:
        if pattern.search(haystack):
            return f"blocked_outlet: 非财经受限来源（{label}）"
    return ""


def publisher_block(row):
    """Policy checks apply to source metadata only, never to the news subject."""
    publisher = str(row.get("publisher") or row.get("source") or "").strip()
    try:
        host = urlsplit(str(row.get("url") or row.get("source_url") or "")).hostname or ""
    except ValueError:
        host = ""
    domain = host.lower().rstrip(".")
    for name in ("epochtimes.com", "ntdtv.com", "soundofhope.org", "rfa.org",
                 "voachinese.com", "voanews.com", "secretchina.com", "visiontimes.com"):
        if domain == name or domain.endswith("." + name):
            return blocked_outlet_reason(url=name)
    return blocked_outlet_reason(publisher=publisher)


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
    holdings: dict[str, dict] = {}
    raw_block = str(ctx.get("raw_wechat_block") or "")
    peer_scan = ctx.get("peer_scan") or {}
    for pointer, measurement in report_metrics.catalog(ctx).items():
        if not measurement.metric.reading:
            continue
        field = pointer.removeprefix("/ctx/")
        parts = field.split("/")
        if parts[0] == "index_direction" and len(parts) == 2:
            val = (ctx.get("index_direction") or {}).get(parts[1])
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                indices[parts[1]] = float(val)
        elif parts[0] == "holdings" and len(parts) == 3:
            ticker = parts[1]
            row = (ctx.get("holdings") or {}).get(ticker)
            if not isinstance(row, dict):
                continue
            pct = row.get(parts[2])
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


def _clause_move_claims(clause: str) -> list[tuple[int, float]]:
    """Extract explicit numeric `%` move claims `(start_offset, signed_pct)` from `clause`.

    Covers Chinese move verbs, English move verbs, and explicit signed `%` moves
    (`+3.5%` / `-2.4%`), deduplicated by span so a verb + signed percentage is
    counted once. Qualitative headlines without `%` are intentionally outside
    rule scope (see `record_disclosures` and writer-brief self-check guidance).
    """
    claims: list[tuple[int, int, float]] = []
    for match in _MOVE_CLAIM.finditer(clause):
        pct_val = float(match.group("pct"))
        claimed = pct_val if _UP_VERB_RE.match(match.group("verb")) else -pct_val
        claims.append((match.start(), match.end(), claimed))
    for match in _EN_MOVE_CLAIM.finditer(clause):
        pct_val = float(match.group("pct"))
        claimed = pct_val if _EN_UP_VERB_RE.match(match.group("verb")) else -pct_val
        claims.append((match.start(), match.end(), claimed))
    for match in _SIGNED_PCT_CLAIM.finditer(clause):
        if any(start <= match.start() < end for start, end, _ in claims):
            continue
        pct_val = float(match.group("pct"))
        claimed = pct_val if match.group("sign") == "+" else -pct_val
        claims.append((match.start(), match.end(), claimed))
    claims.sort(key=lambda item: item[0])
    return [(start, claimed) for start, _end, claimed in claims]


def _ticker_in_text(ticker: str, text: str) -> bool:
    if ticker.isascii() and ticker.isalpha():
        return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(ticker)}(?![A-Za-z0-9])", text))
    return ticker in text


def _name_in_text(name: str, text: str) -> bool:
    clean = name.strip()
    if not clean:
        return False
    if clean.isascii():
        return len(clean) >= 3 and bool(
            re.search(rf"(?<![A-Za-z0-9]){re.escape(clean)}(?![A-Za-z0-9])", text, re.IGNORECASE)
        )
    return len(clean) >= 2 and clean in text


def _target_tickers(key: str, title: str, holdings: dict[str, dict]) -> list[str]:
    key_upper = str(key or "").upper()
    hits = [
        t for t in holdings
        if (t.upper() in key_upper if not (t.isascii() and t.isalpha())
            else bool(re.search(rf"(?<![A-Z0-9]){re.escape(t.upper())}(?![A-Z0-9])", key_upper)))
        or _ticker_in_text(t, title)
    ]
    return hits


def session_day(ctx: dict) -> str:
    """Use the frozen exchange date. Older packets only recorded the host date."""
    return ctx.get("session_date", ctx.get("date")) or ""


def record_disclosures(record: dict, ctx: dict) -> list[str]:
    """Return reader/writer disclosure notes for freshness gaps rules cannot resolve.

    Records with unverifiable timestamps or prior-day dates may still carry
    legitimate background context, so they are NOT silently dropped unless they
    fail objective date integrity or explicit `%` tape checks — instead, their
    freshness gap is disclosed explicitly to both the writer and the reader.
    """
    if not isinstance(record, dict):
        return []
    session_date = _parse_date(session_day(ctx or {}))
    raw_pub = str(record.get("published_at") or "").strip()
    pub_date = _parse_date(raw_pub)
    u_date = _url_date(record.get("url") or "")
    effective_date = u_date or pub_date
    if effective_date is None:
        return ["发布时间未知，未核对当日盘面"]
    notes: list[str] = []
    if session_date and effective_date < session_date:
        notes.append(f"非当日（{effective_date.isoformat()}），仅作背景参考")
    if not _CLOCK_RE.search(raw_pub):
        notes.append("发布时刻未知")
    return notes


_INDEX_CHECKS = (
    ("hstech_pct", _HSTECH_INDEX, "恒生科技指数", True),
    ("hsi_pct", _HSI_INDEX, "恒指", False),
    ("spx_pct", _SPX_INDEX, "标普500", False),
    ("ndx_pct", _NDX_INDEX, "纳指", False),
    ("dji_pct", _DJI_INDEX, "道指", False),
)


def reading_tape(ctx):
    """Share eligible field paths between the researcher and the verifier."""
    tape = {}
    for pointer, measurement in report_metrics.catalog(ctx).items():
        if not measurement.metric.reading:
            continue
        field = pointer.removeprefix("/ctx/")
        parent, leaf = field.rsplit("/", 1)
        row = ctx
        for part in parent.split("/"):
            row = row[part]
        if row.get("ticker", measurement.subject) == measurement.subject and row.get("quote_fresh") is not False:
            tape[field] = row[leaf]
    return tape


def reading_conflicts(record, ctx):
    """Reported session changes, keyed by audited field, never inferred from a headline."""
    readings = record.get("readings")
    if not isinstance(readings, list):
        return ["missing_readings: research.readings must be an array"]
    tape = reading_tape(ctx)
    day = session_day(ctx)
    seen = set()
    for reading in readings:
        if not isinstance(reading, dict) or set(reading) != {"field", "session", "value_pct"}:
            return ["invalid_reading: expected field, session and value_pct"]
        field = reading["field"]
        if not isinstance(field, str) or field not in tape or field in seen:
            return ["invalid_reading: unknown or duplicate tape field"]
        seen.add(field)
        actual, value = tape[field], reading["value_pct"]
        if (not day or reading["session"] != day
                or any(type(x) not in (float, int) or abs(x) > 1e12 or not math.isfinite(x)
                       for x in (actual, value))
                or abs(actual - value) > 0.005 or actual * value < 0):
            return [f"tape_conflict: {field} 与同场读数不符"]
    return []


def record_conflicts(key: str, record: dict, ctx: dict) -> list[str]:
    """Return concrete reasons a research record must not be cited as today's fact."""
    if not isinstance(record, dict) or not isinstance(ctx, dict):
        return []
    reasons: list[str] = []
    structured = ctx.get("prose_claims_version") == 2
    blocked = publisher_block(record) if structured else blocked_outlet_reason(
        publisher=str(record.get("publisher") or record.get("source") or ""),
        title=str(record.get("title") or record.get("claim") or ""),
        url=str(record.get("url") or ""),
    )
    if blocked:
        reasons.append(blocked)
    session_date = _parse_date(session_day(ctx))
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

    if structured:
        publisher = record.get("publisher") or record.get("source")
        if not isinstance(publisher, str) or not publisher.strip():
            reasons.append("missing_publisher: attribution required")
        if record.get("readings") and (not session_date or effective_date != session_date):
            reasons.append("stale_date: session reading requires same-day publication")
        return reasons + reading_conflicts(record, ctx)

    title = str(record.get("title") or record.get("claim") or "")
    indices, holdings = _ctx_tape_subjects(ctx)
    targets = _target_tickers(key, title, holdings)
    for clause in _MOVE_CLAUSE_SPLIT.split(title):
        if not clause.strip() or _NON_SESSION_HORIZON.search(clause):
            continue
        for start, claimed in _clause_move_claims(clause):
            prefix = clause[:start]
            # If the clause explicitly attributes this move to a DIFFERENT stock code
            # (e.g. 兆易创新(03986)涨逾8% or AMD (NASDAQ: AMD) jumps 9%), do not
            # compare it against a holding's move.
            explicit_codes = (
                set(_HK_CODE.findall(prefix))
                | set(_CN_CODE.findall(prefix))
                | set(_PAREN_US_CODE.findall(prefix))
            )
            other_codes = {c for c in explicit_codes if c not in holdings}

            # 1. Index move checks (HK: HSTECH / HSI; US: SPX / NDX / DJI)
            checked_subject = False
            for idx_key, pattern, label, skip_lev in _INDEX_CHECKS:
                if idx_key not in indices or not pattern.search(prefix):
                    continue
                if skip_lev and _LEVERAGED_2X_HINT.search(prefix):
                    continue
                checked_subject = True
                actual = indices[idx_key]
                if stale_prior_day or _pct_conflict(claimed, actual):
                    reasons.append(
                        f"tape_conflict: 标题称{label} {claimed:+.2f}%，与本代实测 {actual:+.2f}% 冲突"
                    )
                break

            if checked_subject or other_codes:
                continue

            # 2. Holding / leveraged-ETF move checks
            matched_ticker = next((t for t in holdings if _ticker_in_text(t, prefix)), None)
            if matched_ticker is None and _LEVERAGED_2X_HINT.search(prefix):
                lev_targets = [t for t in targets if holdings[t].get("leveraged")]
                if len(lev_targets) == 1:
                    matched_ticker = lev_targets[0]
            if matched_ticker is None:
                for t in targets:
                    if _name_in_text(holdings[t].get("name") or "", prefix):
                        matched_ticker = t
                        break
            if matched_ticker is None:
                # Also match a unique holding name in prefix even if key didn't name the ticker.
                named = [t for t, info in holdings.items() if _name_in_text(info.get("name") or "", prefix)]
                if len(named) == 1:
                    matched_ticker = named[0]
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
            **({"readings": row["readings"]} if "readings" in row else {}),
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
