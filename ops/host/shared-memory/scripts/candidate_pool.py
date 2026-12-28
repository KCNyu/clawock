"""Private, content-addressed receipts shared by the desk memory producers."""
from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata

import candidate_policy

MARKER = Path("memory/.dreams/store-projection")
NUMBERS = re.compile(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?%?")
LEDGERS = {"portfolio": "portfolio.json", "decisions": "memory/decisions.jsonl"}


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def hard_reasons(text: str) -> list[str]:
    """Keep L1 separate from numeric and position eligibility."""
    return [reason for reason in candidate_policy.reasons(text)
            if reason not in {"price_or_position", "dated_fact"}]


def bound_numbers(text: str, bindings: list[dict], workspace: Path) -> bool:
    """Require each literal to match an exact numeric field in a pinned ledger."""
    literals = {match[0] for match in NUMBERS.finditer(text)}
    if not literals:
        return True
    if not isinstance(bindings, list) or len(bindings) > 24:
        return False
    ledger_root = Path(os.environ.get("CLAWOCK_RUNTIME_WORKSPACE") or workspace).resolve()
    verified = set()
    try:
        for binding in bindings:
            ledger = binding["ledger"]
            path = ledger_root / LEDGERS[ledger]
            if not path.resolve().is_relative_to(ledger_root):
                return False
            raw = path.read_bytes()
            if sha256(raw) != binding["sha256"]:
                continue
            if ledger == "decisions":
                value = [json.loads(line, parse_float=Decimal) for line in raw.splitlines() if line.strip()]
            else:
                value = json.loads(raw, parse_float=Decimal)
            pointer = binding["pointer"]
            if not isinstance(pointer, str) or not pointer.startswith("/"):
                return False
            for component in pointer[1:].split("/"):
                key = component.replace("~1", "/").replace("~0", "~")
                if isinstance(value, list):
                    if not re.fullmatch(r"0|[1-9][0-9]*", key):
                        return False
                    value = value[int(key)]
                else:
                    value = value[key]
            literal = binding["literal"]
            if not isinstance(literal, str) or literal not in literals or type(value) not in (int, Decimal):
                continue
            claim = Decimal(literal.rstrip("%").replace(",", ""))
            if literal.endswith("%"):
                unit = binding.get("unit")
                if unit == "ratio":
                    claim /= 100
                elif unit != "percent":
                    continue
            if claim == value:
                verified.add(literal)
    except (AttributeError, IndexError, InvalidOperation, KeyError, OSError, TypeError, ValueError):
        return False
    return verified == literals


def outlet(text: str, *, source: str, grade: str, wanted: str, bindings: list[dict],
           workspace: Path) -> str:
    if hard_reasons(text):
        return "rejected"
    if source == "narrative" or wanted == "archive":
        return "archive" if wanted != "private" else "private"
    # Observed dates, prices and positions stay private even when their numbers
    # are bound. Binding only qualifies reusable numeric conclusions.
    without_numbers = NUMBERS.sub("", text)
    restricted = {"dated_fact", "price_or_position"}
    if (restricted.intersection(candidate_policy.reasons(without_numbers))
            or "dated_fact" in candidate_policy.reasons(text)
            or re.search(r"\d\s*(?:股|港元|美元)", text)):
        return "archive"
    if wanted == "private" or grade not in {"A", "B"} or not bound_numbers(text, bindings, workspace):
        return "private"
    # Generated topics have no reviewed projection_summary yet.
    if len(text.encode("utf-8")) > 768:
        return "private"
    return "public"


@contextmanager
def open_candidate(store: Path, conclusion: str):
    """Serialize reservations and writes across the three producers."""
    key = sha256(" ".join(unicodedata.normalize("NFKC", conclusion).casefold().split()).encode())
    with _receipt(store, key) as row:
        yield row


@contextmanager
def _receipt(store: Path, key: str):
    root = store / ".candidate-pool"
    root.mkdir(mode=0o700, exist_ok=True)
    with (root / ".lock").open("a") as lock:
        os.fchmod(lock.fileno(), 0o600)
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        path = root / f"{key}.json"
        previous = path.read_text(encoding="utf-8") if path.exists() else None
        row = json.loads(previous) if previous else {"sha256": key, "sources": {}, "result": None}
        yield row
        encoded = json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
        if encoded == previous:
            return
        fd, name = tempfile.mkstemp(dir=root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(encoded)
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)


def record_source(row: dict, *, source: str, grade: str, source_sha256: str,
                  review_sha256: str, reviewer: str, requested: str, bindings: list[dict] | None = None) -> None:
    key = f"{source}:{source_sha256}"
    if not review_sha256 and (row["sources"].get(key) or {}).get("review_sha256"):
        return
    row["sources"][key] = {
        "source": source, "grade": grade, "source_sha256": source_sha256,
        "review_sha256": review_sha256, "reviewer": reviewer, "requested": requested,
    }
    if isinstance(bindings, list):
        row["sources"][key]["bindings"] = [
            {field: binding[field] for field in ("ledger", "pointer", "literal", "sha256", "unit")
             if field in binding}
            for binding in bindings
            if isinstance(binding, dict) and isinstance(binding.get("ledger"), str)
            and binding["ledger"] in LEDGERS
            and isinstance(binding.get("pointer"), str) and binding["pointer"].startswith("/")
            and isinstance(binding.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", binding["sha256"])
            and isinstance(binding.get("literal"), str) and NUMBERS.fullmatch(binding["literal"])
            and binding.get("unit") in (None, "ratio", "percent")
        ]


def reconcile_topics(store: Path) -> int:
    """Repair stale pointers after consolidation or retention, preserving source receipts."""
    import memory

    if not memory.structured(store):
        return 0
    changed = 0
    aliases = memory.redirects(store)
    for path in (store / ".candidate-pool").glob("*.json"):
        if not re.fullmatch(r"[0-9a-f]{64}", path.stem) or path.is_symlink():
            continue
        with _receipt(store, path.stem) as row:
            prior = row.get("result") or {}
            old = prior.get("topic")
            if not old or prior.get("outlet") not in {"private", "public"}:
                continue
            target = old
            seen = set()
            while target in aliases:
                if target in seen:
                    raise ValueError("cyclic candidate topic redirect")
                seen.add(target)
                target = aliases[target]
            if not memory.NEW_SLUG_RE.fullmatch(target):
                raise ValueError("invalid candidate topic")
            topic = memory.topic_in_store(store, target)
            if topic.is_symlink():
                raise ValueError("linked candidate topic")
            if topic.is_file():
                parsed = memory.split_frontmatter(topic.read_text(encoding="utf-8"))
                if not parsed:
                    raise ValueError("invalid candidate topic metadata")
                if memory.lifecycle(*parsed[:2]) == "active":
                    if target == old:
                        continue
                    row["result"] = {**prior, "topic": target}
                    changed += 1
                    continue
            row["result"] = {"outlet": "archive", "reason": "topic_retired"}
            changed += 1
    return changed
