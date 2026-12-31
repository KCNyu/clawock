"""Typed writer capability contract, normalized telemetry, and output hygiene.

Every report writer adapter (`mcode`, `openclaw`, `fake`, or future adapters)
implements this contract so the orchestrator (`reporting.run`) and policy engine
(`reporting.policy`) never branch on adapter names or parse vendor-specific JSON
envelopes inline.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
import math
import re
from typing import Any

# API list prices ($ per 1M tokens) used only as a consistent telemetry estimate
# across adapters when an upstream envelope omits dollar cost. Matches
# `config/models.toml` (`MiniMax-M3.1-Flash` / `MiniMax-M4`).
_LIST_PRICES_USD_PER_M: dict[str, tuple[float, float, float]] = {
    "minimax-m3.1-flash": (0.14, 0.56, 0.014),
    "minimax-m4": (0.80, 3.10, 0.05),
}

_REFS_LINE = re.compile(r"(?m)^\s*REFS\s*[:：]\s*(.+)$")
_SENSITIVE_INPUT_RE = re.compile(
    r"input\s+new_sensitive|\(1026\)|new_sensitive\s*\(1026\)", re.IGNORECASE
)
_SENSITIVE_OUTPUT_RE = re.compile(
    r"output\s+new_sensitive|\(1027\)|new_sensitive\s*\(1027\)", re.IGNORECASE
)
_SENSITIVE_GENERIC_RE = re.compile(r"new_sensitive|\(102[67]\)", re.IGNORECASE)
_RATE_LIMIT_RE = re.compile(
    r"\b429\b|rate[_\s-]?limit|too many requests|quota|overloaded", re.IGNORECASE
)
_TIMEOUT_RE = re.compile(r"timed?\s*out|deadline exceeded|timeout", re.IGNORECASE)
_CONFIG_RE = re.compile(
    r"not available for|not in this session's model list|not installed|"
    r"needs --openclaw-agent|unknown report writer|invalid model",
    re.IGNORECASE,
)
_UPSTREAM_SENTINEL_RE = re.compile(
    r"^(?:"
    r"LLM request failed\.?"
    r"|Request failed\.?"
    r"|⚠️\s*Agent couldn't generate a response\..*"
    r"|Error:\s*(?:LLM|upstream|provider).*"
    r")$",
    re.IGNORECASE | re.DOTALL,
)


class ErrorClass(str, Enum):
    """Canonical failure taxonomy consumed by `reporting.policy`."""

    SENSITIVE_INPUT = "sensitive_input"
    SENSITIVE_OUTPUT = "sensitive_output"
    UPSTREAM_SENTINEL = "upstream_sentinel"
    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    CONFIG_ERROR = "config_error"
    EMPTY_OUTPUT = "empty_output"
    BIND_ERROR = "bind_error"
    VALIDATION_ERROR = "validation_error"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class WriterCapabilities:
    """Declarative capability table published by each writer adapter."""

    single_shot: bool = False
    single_shot_revise: bool = False
    provider_family: str = "generic"
    supports_system_prompt_override: bool = False
    supports_session_resume: bool = False
    supports_standard_mode_retry: bool = False
    default_call_timeout_s: int = 120

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class NormalizedUsage:
    """Single perf/cost telemetry schema emitted by every writer adapter."""

    turns: int = 1
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    total_tokens: int = 0
    cache_hit_pct: float = 0.0
    cost_usd_list: float | None = None
    cost_usd_reported: float | None = None
    cost_usd_billed: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_raw(
        cls,
        raw: dict[str, Any] | None,
        *,
        turns: int = 1,
        tool_calls: int = 0,
        model: str = "",
    ) -> NormalizedUsage:
        usage = raw if isinstance(raw, dict) else {}
        inp = _int(usage.get("inputTokens") or usage.get("input") or usage.get("prompt_tokens"))
        out = _int(
            usage.get("outputTokens") or usage.get("output") or usage.get("completion_tokens")
        )
        cr = _int(usage.get("cacheReadTokens") or usage.get("cacheRead"))
        cw = _int(usage.get("cacheWriteTokens") or usage.get("cacheWrite"))
        tot = _int(usage.get("totalTokens") or usage.get("total")) or (inp + out + cr + cw)
        denom = inp + cr
        hit_pct = round(100.0 * cr / denom, 1) if denom > 0 else 0.0
        cost = _estimate_list_cost(model, inp, out, cr)
        def dollars(value):
            if type(value) in (int, float) and value >= 0 and math.isfinite(value):
                return value
            return None

        reported = usage.get("cost")
        # Provider estimates and invoice amounts are separate from list price.
        reported = dollars(reported.get("total")) if isinstance(reported, dict) else None
        return cls(
            turns=max(0, int(turns)),
            tool_calls=max(0, int(tool_calls)),
            input_tokens=inp,
            output_tokens=out,
            cache_read_tokens=cr,
            cache_write_tokens=cw,
            total_tokens=tot,
            cache_hit_pct=hit_pct,
            cost_usd_list=cost,
            cost_usd_reported=reported,
            cost_usd_billed=dollars(usage.get("billed_cost_usd")),
        )


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _estimate_list_cost(model: str, inp: int, out: int, cache_read: int) -> float | None:
    if inp == 0 and out == 0 and cache_read == 0:
        return None
    norm = str(model or "").lower()
    for key, (p_in, p_out, p_cr) in _LIST_PRICES_USD_PER_M.items():
        if key in norm:
            return round(
                (inp * p_in + out * p_out + cache_read * p_cr) / 1_000_000.0, 6
            )
    return None


def classify_error(message: str, *, timed_out: bool = False) -> ErrorClass:
    """Map an adapter failure string into a canonical `ErrorClass`."""
    if timed_out:
        return ErrorClass.TIMEOUT
    text = str(message or "")
    if _SENSITIVE_OUTPUT_RE.search(text):
        return ErrorClass.SENSITIVE_OUTPUT
    if _SENSITIVE_INPUT_RE.search(text):
        return ErrorClass.SENSITIVE_INPUT
    if _SENSITIVE_GENERIC_RE.search(text):
        return ErrorClass.SENSITIVE_INPUT
    if _TIMEOUT_RE.search(text):
        return ErrorClass.TIMEOUT
    if _RATE_LIMIT_RE.search(text):
        return ErrorClass.RATE_LIMIT
    if _CONFIG_RE.search(text):
        return ErrorClass.CONFIG_ERROR
    if _UPSTREAM_SENTINEL_RE.match(text.strip()):
        return ErrorClass.UPSTREAM_SENTINEL
    return ErrorClass.UNKNOWN


def is_sensitive_error(value: ErrorClass | str) -> bool:
    if isinstance(value, ErrorClass):
        return value in (ErrorClass.SENSITIVE_INPUT, ErrorClass.SENSITIVE_OUTPUT)
    return bool(_SENSITIVE_GENERIC_RE.search(str(value or "")))


def is_upstream_sentinel(text: str) -> bool:
    stripped = (text or "").strip()
    if not stripped or len(stripped) > 280:
        return False
    return bool(_UPSTREAM_SENTINEL_RE.match(stripped))


def _clean_ref_id(raw: str) -> str:
    """Normalize a single `REFS:` entry, stripping accidental `{{...}}` wrappers."""
    token = raw.strip().strip("`\"'.,;；，")
    if token.startswith("{{") and token.endswith("}}"):
        token = token[2:-2].strip()
    return token


def normalize_single_shot_output(text: str) -> tuple[str, list[str]]:
    """Shared single-shot output cleaner for every adapter.

    Strips outer markdown fences, extracts and removes any `REFS:` trailer
    lines (tolerating accidental `{{id}}` braces inside `REFS:`), and leaves
    the caller to raise `UPSTREAM_SENTINEL` / `EMPTY_OUTPUT` when invalid.
    """
    body = (text or "").strip()
    if body.startswith("```"):
        lines = body.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith("```"):
            body = "\n".join(lines[1:-1]).strip()

    refs: list[str] = []
    kept_lines: list[str] = []
    for line in body.splitlines():
        match = _REFS_LINE.match(line)
        if match:
            for item in re.split(r"[,\s，；;]+", match.group(1)):
                cleaned = _clean_ref_id(item)
                if cleaned:
                    refs.append(cleaned)
        else:
            kept_lines.append(line)
    prose = "\n".join(kept_lines).strip()
    return prose, list(dict.fromkeys(refs))
