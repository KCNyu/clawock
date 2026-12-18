"""Semantic evidence IDs for a generated report.

The model must not emit internal JSON pointers. It gets a catalog of
business-shaped IDs (`holdings.00100.current_price`, `anomalies.0.move_pct`)
and writes `{{id}}` placeholders; this module resolves them back to the exact
postflight token the report validator already knows.

The catalog is derived from `prose_claims.reference_contract` — the same
authority that decides which context fields are displayable and which display
mode (`|cite`, `|status`, `|ack`, ...) each one uses. Flattening the raw
context would advertise fields that postflight rejects (severity, action
labels, status booleans), so that is deliberately not done here.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from clawock import prose_claims, research_records

PLACEHOLDER = re.compile(r"\{\{([A-Za-z0-9_.\-]+)\}\}")
CITE_ROOTS = {
    "active_information_candidates", "anomaly_search", "catalysts", "em_news",
    "information", "information_full", "known_catalysts", "live_information",
    "mover_news", "news_evidence_graph", "research",
}

# The legacy tokens carry their own unit; a model that writes `…股` after the
# placeholder would expand to `123 股股`. Drop the immediate duplicate unit.
_DUP_UNIT = re.compile(r"(\[\[/ctx/[^\]]+\]\])\s*(?:股|%|倍|港元|个百分点)")
_DUP_DAYS_UNIT = re.compile(r"(\[\[/ctx/[^\]]+/(?:days_open|overdue_days)\]\])\s*天")
_DUP_COUNT_UNIT = re.compile(r"(\[\[/ctx/[^\]]+/recurrence_count\]\])\s*次")
# Internal ledger identifiers and bare model confidence floats are never
# reader-facing display tokens: exposing them in the catalog invites writers
# to drop `dec-*` or trailing `0.55` straight into visible prose.
_NON_DISPLAY_KEYS = {"decision_id", "breach_id", "episode_id", "confidence"}


class UnknownReference(ValueError):
    """A placeholder names an ID no evidence catalog entry owns."""

    def __init__(self, ids: list[str]):
        self.ids = sorted(set(ids))
        super().__init__("unknown evidence id(s): " + ", ".join(self.ids))


class RawContextToken(ValueError):
    """The writer leaked the old internal `/ctx` interface into the draft."""


def build_catalog(context: dict) -> dict[str, dict]:
    """Return `semantic id -> {pointer, value, token}` for displayable fields.

    `prose_claims.reference_contract` enumerates the special tokens (cite,
    status, dates) and the allowed text keys; plain numeric fields are displayable
    by construction. Everything else is narrative: exposing it as a data ID
    would invite the writer to cite a field postflight rejects.
    """
    research = context.get("research")
    walkable = (
        {key: value for key, value in context.items() if key != "research"}
        if isinstance(research, dict)
        else context
    )
    modes, fields = prose_claims.reference_contract(walkable)
    special = {
        path: spec
        for path, spec in (fields or {}).items()
        if isinstance(path, str)
        and path.startswith("/ctx/")
        and isinstance(spec, dict)
        and spec.get("token")
    }
    text_keys = set((modes.get("text") or {}).get("keys") or ())
    date_keys = set((modes.get("date") or {}).get("keys") or ())
    status = modes.get("status") or {}
    status_keys = set(status.get("keys") or ())
    status_values = set(status.get("values") or ())
    ack_keys = set((modes.get("ack") or {}).get("keys") or ())
    out: dict[str, dict] = {}

    for ack_key in sorted(ack_keys):
        if ack_key in walkable:
            out[f"{ack_key}.ack"] = {
                "pointer": f"{ack_key}|ack",
                "value": "(确认标记)",
                "token": f"[[/ctx/{ack_key}|ack]]",
            }

    if isinstance(research, dict):
        for key, record in research.items():
            if not isinstance(record, dict):
                continue
            if not str(record.get("publisher") or record.get("source") or "").strip():
                # Without a publisher `citation()` fabricates "来源未取到";
                # a record the reader cannot attribute must not be offered.
                continue
            if research_records.record_conflicts(key, record, context):
                # Off-day or tape-conflicting records must not be offered as
                # today's citable facts.
                continue
            try:
                cited = prose_claims.citation(
                    record,
                    market=context.get("market"),
                    session_date=context.get("date"),
                )
            except (TypeError, ValueError):
                # A record the postflight cannot cite must not reach the brief.
                continue
            out[f"research.{key}"] = {
                "pointer": f"research/{key}",
                "value": cited,
                "token": f"[[/ctx/research/{key}|cite]]",
            }

    def walk(value, keys: list[str]) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                walk(child, [*keys, str(key)])
            return
        if isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, [*keys, str(index)])
            return
        if not keys:
            return
        pointer = "/".join(keys)
        item = special.get("/ctx/" + pointer)
        if item is not None:
            token = item["token"]
            out[pointer.replace("/", ".")] = {
                "pointer": pointer,
                "value": value,
                "token": token,
            }
            return
        if keys[-1] == "cite" and any(part in CITE_ROOTS for part in keys[:-1]):
            parent = "/".join(keys[:-1])
            if not parent:
                return
            out[pointer.replace("/", ".")] = {
                "pointer": parent,
                "value": value,
                "token": f"[[/ctx/{parent}|cite]]",
            }
            return
        # The news/source records are cited through their parent record's |cite;
        # their title/url/date leaves are not standalone display tokens.
        if "live_information" in keys and "summary" in keys:
            return
        key = keys[-1]
        if key in _NON_DISPLAY_KEYS or key.endswith("_confidence"):
            return
        if isinstance(value, bool):
            return
        if isinstance(value, (int, float)):
            token = f"[[/ctx/{pointer}]]"
        elif isinstance(value, str) and key in text_keys:
            token = f"[[/ctx/{pointer}]]"
        elif isinstance(value, str) and key in date_keys:
            token = f"[[/ctx/{pointer}]]"
        elif isinstance(value, str) and key in status_keys and value in status_values:
            token = f"[[/ctx/{pointer}|status]]"
        else:
            return
        out[pointer.replace("/", ".")] = {
            "pointer": pointer,
            "value": value,
            "token": token,
        }

    from clawock.decision.plans import plan_holds

    walk(walkable, [])
    for index, debt in enumerate(walkable.get("risk_debts") or []):
        if (not isinstance(debt, dict) or debt.get("type") not in prose_claims.FORCED_DEBT_RULE
                or not isinstance(debt.get("targets"), list)):
            continue
        for target, ticker in enumerate(debt["targets"]):
            pointer = f"risk_debts/{index}/targets/{target}|breach"
            out[f"risk_debts.{index}.targets.{target}.breach"] = {
                "pointer": pointer, "value": ticker, "token": f"[[/ctx/{pointer}]]",
            }
    plan = walkable.get("plan_context")
    if isinstance(plan, dict) and isinstance(plan.get("open"), list):
        held = plan_holds(plan)
        for index, row in enumerate(plan["open"]):
            ticker = row.get("ticker")
            if isinstance(ticker, str) and ticker in held:
                pointer = f"plan_context/open/{index}/ticker|hold"
                out[f"plan_context.open.{index}.hold"] = {
                    "pointer": pointer, "value": ticker, "token": f"[[/ctx/{pointer}]]",
                }
    return out


def write_catalog(path: Path, catalog: dict[str, dict]) -> None:
    """Write the model-facing catalog: IDs and values, never pointers/tokens."""
    public = {ident: {"value": item["value"]} for ident, item in catalog.items()}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(public, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def render(prose: str, catalog: dict[str, dict]) -> tuple[str, list[str]]:
    """Expand `{{semantic.id}}` to the postflight token; reject raw /ctx."""
    if "[[/ctx/" in prose:
        raise RawContextToken(
            "draft contains a raw [[/ctx/...]] token; use semantic {{id}} placeholders"
        )
    used: list[str] = []
    missing: list[str] = []

    def replace(match: re.Match[str]) -> str:
        ident = match.group(1)
        item = catalog.get(ident)
        if item is None:
            missing.append(ident)
            return match.group(0)
        used.append(ident)
        return str(item["token"])

    rendered = PLACEHOLDER.sub(replace, prose)
    if missing:
        raise UnknownReference(missing)
    rendered = _DUP_UNIT.sub(r"\1", rendered)
    rendered = _DUP_DAYS_UNIT.sub(r"\1", rendered)
    return _DUP_COUNT_UNIT.sub(r"\1", rendered), used


def read_refs(path: Path) -> list[str]:
    """Optional `data_refs.json`: a list of IDs, or `{"ids": [...]}`."""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("ids", [])
    if not isinstance(data, list):
        return []
    return [str(item) for item in data if isinstance(item, str) and item]
