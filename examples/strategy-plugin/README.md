# External strategy plugin example

A minimal, copy-pasteable external strategy plugin for `clawock strategy-lab`,
implementing the contract documented in
[`docs/architecture/strategy-plugins.md`](../../docs/architecture/strategy-plugins.md).

## Files

- [`ma_crossover.py`](ma_crossover.py) — simple moving-average crossover plugin
  (`fast_window`, `slow_window`, `direction`) with a validated `SIGNAL_SOURCE`
  declaration, strict parameter checks, and explicit null-on-missing behavior
  (`serves_stale: False`).
- [`strategy-plugins.example.json`](strategy-plugins.example.json) — local
  composition registering `clawock.strategies.registry` and `ma_crossover`.

## Register and inspect locally

Point `PYTHONPATH` at this directory (or install your own package into the same
Python environment as `clawock`) and pass `--config` to `clawock strategy-lab`:

```bash
PYTHONPATH=examples/strategy-plugin \
  clawock strategy-lab \
  --config examples/strategy-plugin/strategy-plugins.example.json \
  list
```

Expected output shows `strategies` and `ma-crossover` mounted (`active`) and
lists `strategy ma-crossover` with its registered `params` and search `space`.

Inspect the validated signal-source declaration (inputs, units, observation
window, and missing-data policy):

```bash
PYTHONPATH=examples/strategy-plugin \
  clawock strategy-lab \
  --config examples/strategy-plugin/strategy-plugins.example.json \
  sources
```

To run walk-forward optimization against your own workspace bars, copy the
`ma-crossover` row into your workspace's `config/strategy-plugins.json`
alongside the `strategies`, `bars`, `costs`, and `optimizer` rows, then run:

```bash
PYTHONPATH=examples/strategy-plugin \
  clawock strategy-lab optimize ma-crossover --no-ledger
```

## Settlement and ledger boundary

Mounting a plugin in `plugins` grants research-only registration:

- The evaluator passes each strategy only history sliced up to the signal
  session; it never exposes later bars through `score(bars, params)`.
- Every optimizer proposal carries `live_permission: false`, and
  `clawock.strategy_lab.boundaries` enforces that proposals, registrations, and
  proposed row edits never modify live configuration, `portfolio.json`, or
  settlement outcomes.
- When `bars` are short or contain missing, non-finite, or non-positive closes,
  `score()` returns `None` rather than reusing an older reading.
