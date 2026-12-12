"""Immutable Tencent observations. No trade, cash or cost posting."""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date, datetime, timezone
from fractions import Fraction

from clawock.safe_io import jsonl_line, temp_dir_lock
from clawock.workspace import workspace_root


# Invalidate already graded bars when this process learns a new action.
generation = 0


def _path():
    return workspace_root() / "memory" / "distributions.jsonl"


def _event(code, action, kind):
    raw = action[kind].strip()
    slot = action["provider_action_row"]
    day = date.fromisoformat(slot.get("cqr") or action["date"]).isoformat()
    if day != action["date"]:
        raise ValueError(f"{code} inconsistent ex-date {day} vs {action['date']}")
    ratio = None
    if kind == "split":
        match = re.fullmatch(r"每(\d+(?:\.\d+)?)股(?:拆分成|合成|合并成)(\d+(?:\.\d+)?)股[;；]?", raw)
        if match and all(Fraction(n) > 0 for n in match.groups()):
            ratio = Fraction(match[2]) / Fraction(match[1])
    symbol = code.removeprefix("us").removeprefix("hk").rsplit(".", 1)[0]
    field = "hgcgContent" if kind == "split" else "FHcontent"
    identity = f"{symbol}|{day}|{kind}|{ratio or raw}"
    return dict(symbol=symbol, event_date=day, type=kind,
                ratio=float(ratio) if ratio else None, ratio_exact=str(ratio) if ratio else None,
                raw_ratio_text=raw if kind == "split" else None,
                source=f"tencent/{code}/row[6].{field}", provider_action_row=slot,
                idempotency_key=hashlib.sha256(identity.encode()).hexdigest(),
                detected_at=datetime.now(timezone.utc).isoformat())


def _read(path):
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def record(code, actions):
    global generation
    events = [_event(code, action, kind) for action in actions
              for kind in ("split", "dividend") if action[kind].strip()]
    if not events:
        return
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with temp_dir_lock(path, "distributions"):
        seen = {row["idempotency_key"] for row in _read(path)}
        with path.open("a", encoding="utf-8") as stream:
            for event in events:
                key = event["idempotency_key"]
                if key not in seen:
                    stream.write(jsonl_line(event, label="distribution", strict=True))
                    seen.add(key)
                    generation += 1
            stream.flush()
            os.fsync(stream.fileno())


def replay():
    path = _path()
    if not path.exists():
        return []
    with temp_dir_lock(path, "distributions"):
        return sorted(_read(path), key=lambda e: (e["event_date"], e["idempotency_key"]))


def splits(symbol):
    """Only unambiguous, parsed ratios can explain a jump."""
    by_date = {}
    for event in replay():
        if event["symbol"] == symbol and event["type"] == "split":
            day = event["event_date"]
            by_date[day] = None if day in by_date else event["ratio"]
    return by_date


def pending(portfolios, *, extra=(), through=None):
    positions = {h.get("ticker") or h.get("code"): h.get("shares")
                 for book in portfolios.values() if isinstance(book, dict)
                 if isinstance(book.get("holdings"), list) for h in book["holdings"]
                 if isinstance(h, dict) and h.get("shares")}
    symbols = set(positions).union(extra)
    result = []
    for event in replay():
        symbol, day = event["symbol"], event["event_date"]
        if event["type"] != "split" or symbol not in symbols or (through and day > through):
            continue
        note = "待应用拆股，需核对除权日持仓"
        if not event["ratio"]:
            note += "，比例未识别"
        elif positions.get(symbol):
            try:
                projected = Fraction(str(positions[symbol])) * Fraction(event["ratio_exact"])
            except ValueError:
                note += "，股数无效"
            else:
                if projected.denominator != 1:
                    note += "，按当前股数试算有零碎股，暂不折现"
        result.append({**event, "note": note})
    return result
