"""Reading `.api_keys`, in one place.

Each caller resolves the credential path for its own workspace.

Nothing in this module imports anything from clawock, so it can be read from any
layer (see `tests/test_import_layering.py`).
"""
from __future__ import annotations

from pathlib import Path


def parse_api_keys(text: str) -> dict[str, str]:
    """`KEY=value` per line. Blank lines and `#` comments ignored, values
    stripped, and values may contain `=`. The last entry wins for a repeated key."""
    keys: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        keys[name.strip()] = value.strip()
    return keys


def load_api_keys(path: str | Path) -> dict[str, str]:
    """The credentials at `path`, or `{}` when it is absent.

    Absent is not an error: a checkout without `.api_keys` is the normal case
    for anyone who is not the live host, and every caller here already treated
    `FileNotFoundError` as "no keys configured".
    """
    try:
        return parse_api_keys(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return {}
