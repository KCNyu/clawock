"""Delivery receipts: where a send is filed, what a receipt says, which channels go.

Three postflights send a report, three watchdogs decide whether to back one up, and
the workflow ledger reconciles slots whose sender died before recording. Until
2026-09-12 each of the seven spelled its own receipt path, parsed the JSON its own
way and folded `sent_ok` / `tg_ok` into its own idea of "delivered" — the reason
more than one incident in this repository's memory is a question of which file to
believe (`sent_ok` is WeChat only; `tg_ok` is the channel that always lands). They
now share this one definition. Storage is unchanged — the same file names and the
same fields — so a receipt written before this module reads the same after it.

Kept in `automation` on purpose: the harness already depends on this package and
the ledger lives in it, so both sides can use it without a new dependency edge.

`CHANNELS` is the delivery policy. Every kind goes to both channels today. How the
WeChat allowance (about ten pushes per message kcn sends the bot,
Tencent/openclaw-weixin#81) is spent is a change to this table, not to three
postflights.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

KINDS = ("brief", "report", "intraday")

#: kind -> the channels its report is sent to, in send order.
CHANNELS: dict[str, tuple[str, ...]] = {
    "brief": ("wechat", "telegram"),
    "report": ("wechat", "telegram"),
    "intraday": ("wechat", "telegram"),
}


def _slug(kind, market, phase, date):
    if kind == "brief":
        return date
    if kind == "report":
        return f"{market}-{phase}-{date}"
    if kind == "intraday":
        return market
    raise ValueError(f"unknown delivery kind: {kind!r}")


def receipt_name(kind, *, market=None, phase=None, date=None) -> str:
    """`brief-sent-{date}.json`, `report-sent-{market}-{phase}-{date}.json`,
    `intraday-sent-{market}.json` — the names every existing reader already uses."""
    return f"{kind}-sent-{_slug(kind, market, phase, date)}.json"


def parse_receipt_name(name) -> tuple[str, list[str]] | None:
    """(kind, slug parts) for a receipt file name, or None if it is not one.

    `report-sent-hk-open-2026-09-11.json` → ("report", ["hk", "open", "2026", "09", "11"]).
    """
    for kind in KINDS:
        prefix = f"{kind}-sent-"
        if name.startswith(prefix) and name.endswith(".json"):
            return kind, name[len(prefix): -len(".json")].split("-")
    return None


def slot_key(slot) -> str | None:
    """A schedule slot as a file-name part: `2026-09-21T10:03:00+08:00` → `20260921-1003`.

    The one spelling, because both sides of the intraday claim have to land on
    the same file name: the postflight holds the slot as `heartbeat['slot']` and
    the watchdog as its `expected_slot`, and #1555 already established that
    those two are the same string (the marker is matched on it). None for a slot
    that is absent or unparseable — the caller then falls back to the name it
    used before there was a slot in it.
    """
    if not isinstance(slot, str) or not slot:
        return None
    try:
        return datetime.fromisoformat(slot).strftime("%Y%m%d-%H%M")
    except ValueError:
        return None


def claim_name(kind, *, market=None, phase=None, date=None, slot=None) -> str:
    """The send-right lock taken before a send (#508), same naming as the receipt —
    except that intraday's carries the slot.

    The receipt is deliberately per-market (`intraday-sent-{market}.json`): it
    answers "when did this market last receive an intraday report", and every
    reader of it, plus every file already on disk, depends on that name. The
    claim answers a different question — "is THIS slot's send in flight" — and
    naming it per-market made the two indistinguishable: a claim an earlier slot
    left behind carrying `send_started_at` was read by the next slot's watchdog
    as its own sender dying mid-send, and announced as an unconfirmed WeChat
    delivery that never happened (#1742). `report` and `brief` claims never had
    this because their names already carry phase and date.

    `slot` is optional and additive: without one the name is exactly what it has
    always been, so a caller that cannot resolve its slot keeps working and the
    age bound in `wechat_gap_reason` (#1685) stays its backstop.
    """
    slug = _slug(kind, market, phase, date)
    if kind == "intraday":
        key = slot_key(slot)
        if key:
            slug = f"{slug}-{key}"
    return f"{kind}-send-{slug}.claim"


def receipt_path(tmp, kind, **slot) -> Path:
    return Path(tmp) / receipt_name(kind, **slot)


def claim_path(tmp, kind, **slot) -> Path:
    return Path(tmp) / claim_name(kind, **slot)


def _clip_out(text, limit=200):
    """Keep the diagnostic's head (the error class/status) and tail (the detail).

    A bare [-200:] dropped the WeChat/HTTP error line that explains the failure;
    watchdog retries only see this field, not the session transcript (#3382).
    """
    text = text or ""
    if len(text) <= 2 * limit:
        return text
    return f"{text[:limit]} … {text[-limit:]}"


def build_receipt(*, ts, sent_ok, tg_ok, out="", **fields) -> dict:
    """The receipt body. `sent_ok` is WeChat, `tg_ok` is Telegram; the caller's own
    identity fields (first line, context id, slot…) ride along unchanged."""
    return {"ts": ts, "sent_ok": bool(sent_ok), "tg_ok": bool(tg_ok),
            **fields, "out": _clip_out(out)}


def failed_wechat_body(sent_ok, message) -> dict:
    """Receipt field carrying the exact WeChat payload when WeChat failed.

    The watchdog's WeChat backstop re-sends it. Without it the backstop could
    only look in the session transcript — which in prose mode holds a postflight
    status line, never the report — and so always re-sent the bare data block
    under 「报告文本不在会话里」 while the validated report sat on disk (#2050).
    Recorded only on failure, so a normal receipt stays small."""
    return {} if sent_ok or not (message or "").strip() else {"wechat_body": message}


_WECHAT_ALLOWANCE_ERROR = re.compile(r"ret\s*=\s*-2\b.*prepare failed", re.I)


def wechat_failure_kind(detail) -> str:
    """Classify a WeChat failure for ledgers: allowance exhausted vs other."""
    text = str(detail or "")
    if _WECHAT_ALLOWANCE_ERROR.search(text):
        return "allowance_exhausted"
    if not text.strip():
        return "unknown"
    lowered = text.lower()
    if "timed out" in lowered or "timeout" in lowered:
        return "timeout"
    return "other"


def failed_wechat_failure(sent_ok, out) -> dict:
    """Receipt/result field carrying the classified WeChat failure reason."""
    if sent_ok is not False or not str(out or "").strip():
        return {}
    return {"wechat_failure_kind": wechat_failure_kind(out)}


def recorded_wechat_body(receipt) -> str | None:
    """The WeChat payload a failed send recorded (see failed_wechat_body)."""
    body = receipt.get("wechat_body") if isinstance(receipt, dict) else None
    return body if isinstance(body, str) and body.strip() else None


def read_receipt(path) -> dict | None:
    """The receipt at `path`, or None when it is absent or unreadable."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def channels(receipt) -> tuple[bool, bool]:
    """(wechat_ok, telegram_ok) as the receipt proves them — True only when recorded True."""
    receipt = receipt if isinstance(receipt, dict) else {}
    return receipt.get("sent_ok") is True, receipt.get("tg_ok") is True


def delivered(receipt) -> bool:
    """A receipt proves delivery when either channel reports a real send."""
    return any(channels(receipt))


def channels_with_backstop(receipt) -> tuple[bool, bool]:
    wechat, telegram = channels(receipt)
    backstop = receipt.get("wechat_backstop") if isinstance(receipt, dict) else None
    return wechat or (isinstance(backstop, dict) and backstop.get("ok") is True), telegram


def brief_telegram_flag(marker_path, date):
    """The brief watchdog's evidence of a successful Telegram mirror."""
    return marker_path.with_name(f'watchdog-brief-{date}.done')


def brief_delivered_channels(marker_path, date):
    wechat, telegram = channels_with_backstop(read_receipt(marker_path))
    return wechat, telegram or brief_telegram_flag(marker_path, date).exists()


def telegram_path(tmp, kind, *, market=None, phase=None, date=None, slot=None):
    """Independent Telegram evidence, shared by postflight and watchdog."""
    slug = _slug(kind, market, phase, date)
    if kind == 'intraday':
        key = slot_key(slot)
        if key is None:
            return None
        slug += f'-{key}'
    return Path(tmp) / f'{kind}-telegram-{slug}.json'


def telegram_confirmed(path):
    return path is not None and channels(read_receipt(path))[1]


def failed_telegram_body(tg_ok, message):
    return {} if tg_ok or not (message or '').strip() else {'telegram_body': message}


def recorded_telegram_body(receipt):
    body = receipt.get('telegram_body') if isinstance(receipt, dict) else None
    return body if isinstance(body, str) and body.strip() else None
