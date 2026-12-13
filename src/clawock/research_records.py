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

import json
import re
from pathlib import Path

_SLUG = re.compile(r"[^a-z0-9_-]+")


class ResearchError(ValueError):
    """A findings payload that cannot become citable records."""


def _slug(value: str) -> str:
    slug = _SLUG.sub("_", str(value or "").strip().lower()).strip("_")
    return slug[:48]


def normalise(payload) -> dict[str, dict]:
    """`{key: {title, publisher, published_at, url}}` from a findings payload.

    Accepts a list of records or `{"records": [...]}`. A record without a
    title or a publisher is dropped: postflight cannot cite it, and a record
    the validator will not accept must not reach the brief.
    """
    rows = payload.get("records") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ResearchError("findings must be a list or {'records': [...]}")
    records: dict[str, dict] = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or row.get("claim") or "").strip()
        source = str(
            row.get("source") or row.get("publisher") or row.get("outlet") or ""
        ).strip()
        if not title or not source:
            continue
        key = _slug(row.get("key")) if row.get("key") else f"record_{index + 1}"
        while key in records:
            key = f"{key}_{index}"
        records[key] = {
            "title": title,
            "publisher": source,
            "published_at": str(
                row.get("published_at") or row.get("published") or ""
            ).strip(),
            "url": str(row.get("url") or "").strip(),
        }
    if not records:
        raise ResearchError("no citable record (title and publisher are required)")
    return records


def load(path: Path | str) -> dict[str, dict]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return normalise(raw)


def merge(context: dict, records: dict[str, dict]) -> dict:
    """The generation context plus a `research` root, without mutating the input."""
    merged = dict(context)
    merged["research"] = dict(records)
    return merged
