"""Semantic evidence IDs for a generated report.

The model must not emit internal JSON pointers. It gets a catalog of
business-shaped IDs (`holdings.00100.current_price`, `anomalies.0.move_pct`)
and writes `{{id}}` placeholders; this module resolves them back to the
context pointer the existing postflight already expands and validates.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

PLACEHOLDER = re.compile(r"\{\{([A-Za-z0-9_.\-]+)\}\}")


class UnknownReference(ValueError):
    """A placeholder names an ID no evidence catalog entry owns."""

    def __init__(self, ids: list[str]):
        self.ids = sorted(set(ids))
        super().__init__("unknown evidence id(s): " + ", ".join(self.ids))


class RawContextToken(ValueError):
    """The writer leaked the old internal `/ctx` interface into the draft."""


def build_catalog(context: dict) -> dict[str, dict]:
    """Flatten every scalar in the context into `id -> {pointer, value}`.

    IDs are dotted business paths, not JSON pointers: the model sees
    `holdings.00100.current_price`, never `/ctx/holdings/00100/current_price`.
    """
    out: dict[str, dict] = {}

    def walk(value, keys: list[str]) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                walk(child, [*keys, str(key)])
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, [*keys, str(index)])
        elif keys:
            pointer = "/".join(keys)
            out[".".join(keys)] = {
                "pointer": pointer,
                "value": value,
                "token": f"[[/ctx/{pointer}]]",
            }

    walk(context, [])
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
    """Expand `{{semantic.id}}` to the legacy postflight token.

    Returns the rendered prose and the IDs used. Unknown IDs are an error, not
    a warning: a model that names a field the catalog does not contain is
    guessing at evidence.
    """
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
    return rendered, used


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
