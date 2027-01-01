"""Decode subprocess output without interpreting delivery or admission."""

import json


def json_tail(text: str) -> dict:
    for line in reversed((text or "").strip().splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return {}


def writer_receipt(text: str) -> dict:
    """Writers additionally accept a single pretty-printed object."""
    try:
        whole = json.loads((text or "").strip())
        if isinstance(whole, dict):
            return whole
    except ValueError:
        pass
    return json_tail(text)
