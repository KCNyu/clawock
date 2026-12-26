"""Minimal external strategy plugin: simple moving-average crossover.

Copy this module into your own package (or place its folder on `PYTHONPATH`)
and register a row in a local `strategy-plugins.json`. It demonstrates the
three pieces required of a research signal source:

1. A `SIGNAL_SOURCE` declaration stating inputs, output units, observation
   windows, and missing-data behavior (`serves_stale: False`).
2. A pure `score(bars, params) -> float | None` function that reads only the
   sliced history it is handed and returns `None` when data is short or invalid.
3. An `apply(ctx, config)` entrypoint that validates row config and registers
   its `StrategySpec` through `ctx.effect` so disposal unregisters cleanly.

Research plugins never carry `live_permission` and cannot modify `portfolio.json`,
live configuration, or settlement outcomes.
"""
from __future__ import annotations

import math

from clawock.strategies.registry import StrategySpec

name = "ma-crossover"
inject = ("strategies",)

DIRECTIONS = {"momentum": 1.0, "reversion": -1.0}
REGISTERED = {"fast_window": 5, "slow_window": 20, "direction": "momentum"}
SPACE = {
    "fast_window": [5, 10],
    "slow_window": [20, 40],
    "direction": sorted(DIRECTIONS),
}

SIGNAL_SOURCE = {
    "id": "ma-crossover",
    "family": "strategy",
    "summary": (
        "Simple moving-average crossover spread ((fast_ma / slow_ma) - 1) * 100 "
        "signed by direction; minimal research-only external strategy plugin example."
    ),
    "inputs": [
        {
            "name": "bars",
            "what": "daily closes up to and including the signal session, oldest first",
            "source": "research: mounted bars service; read-only scores: workspace memory/bars (raw)",
        },
        {
            "name": "params",
            "what": "fast_window, slow_window (sessions, 1 <= fast_window < slow_window) and direction (momentum or reversion)",
            "source": "row config params; optimizer search grid is row config space",
        },
    ],
    "outputs": [
        {
            "field": "score",
            "unit": "percentage spread ((fast_ma / slow_ma) - 1) * 100, signed by direction; higher is more bullish",
            "window": "fast_window and slow_window completed sessions (requires at least slow_window valid positive closes)",
            "missing": "null when fewer than slow_window valid positive closes exist; the name is then not ranked that session",
        },
    ],
    "missing": {
        "policy": "null",
        "detail": (
            "Returns None when history is shorter than slow_window or contains "
            "missing, non-finite, or non-positive closes; never serves a prior reading."
        ),
        "serves_stale": False,
    },
}


def _positive_int(value, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} {label} must be an integer >= 1, got {value!r}")
    return value


def _check(params: dict) -> dict:
    fast = _positive_int(params.get("fast_window"), "fast_window")
    slow = _positive_int(params.get("slow_window"), "slow_window")
    if fast >= slow:
        raise ValueError(
            f"{name} fast_window ({fast}) must be strictly less than slow_window ({slow})"
        )
    direction = params.get("direction")
    if direction not in DIRECTIONS:
        raise ValueError(
            f"{name} direction must be one of {sorted(DIRECTIONS)}, got {direction!r}"
        )
    return {"fast_window": fast, "slow_window": slow, "direction": direction}


def score(bars, params: dict) -> float | None:
    """Return signed MA spread in percent, or None when history cannot be measured."""
    fast = params["fast_window"]
    slow = params["slow_window"]
    if len(bars) < slow:
        return None
    window = bars[-slow:]
    closes: list[float] = []
    for bar in window:
        raw = bar.get("close") if isinstance(bar, dict) else None
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            return None
        value = float(raw)
        if not math.isfinite(value) or value <= 0:
            return None
        closes.append(value)
    fast_ma = math.fsum(closes[-fast:]) / fast
    slow_ma = math.fsum(closes) / slow
    return DIRECTIONS[params["direction"]] * ((fast_ma / slow_ma) - 1.0) * 100.0


def apply(ctx, config: dict) -> None:
    params = _check({**REGISTERED, **(config.get("params") or {})})
    space = {**SPACE, **(config.get("space") or {})}
    for key in ("fast_window", "slow_window", "direction"):
        values = space.get(key)
        if not isinstance(values, list) or not values:
            raise ValueError(f"{name} space.{key} must be a non-empty list")
    for fast in space["fast_window"]:
        for slow in space["slow_window"]:
            for direction in space["direction"]:
                _check({"fast_window": fast, "slow_window": slow, "direction": direction})
    if any(params[key] not in space[key] for key in ("fast_window", "slow_window", "direction")):
        raise ValueError(f"{name} registered params {params} must be a point of space {space}")

    spec = StrategySpec(
        name=name,
        params=params,
        space=space,
        score=score,
        description="Simple moving-average crossover spread signed by direction",
    )
    ctx.effect(lambda: ctx.get("strategies").register(spec), f"strategy({name})")
