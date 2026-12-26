---
layout: default
title: AI Investment Decision Audit Trail & Code-Graded Scorecard
lang: en
locale: en_US
description: "How to audit AI investment decisions: trace opposing evidence, check FX and order math, and verify a public HK and US stock scorecard against its ledger."
---

# AI Investment Decision Audit Trail & Code-Graded Scorecard

Most AI stock-analysis demos share the same blind spot: the language model fetches whatever snippet it likes, writes a bullish narrative, and either never grades its calls or grades itself in prose. **clawock** replaces self-reported performance with a deterministic Python audit trail where **the model proposes and code settles**.

## The core boundary: what the model can and cannot do

| Stage | Owned by external LLM agent | Owned by deterministic Python (`clawock`) |
| --- | --- | --- |
| **Context assembly** | May add traced research notes in interactive runs | Fetches data through fallback routes, labels stale/missing feeds, and hashes the pack (`SHA-256`) |
| **Thesis & debate** | Writes `bull_case`, `bear_case`, action, trigger price, confidence, and invalidation condition | Refuses publication if opposing evidence, citations, or currency/order arithmetic fail validation |
| **Risk limits** | Proposes adjustments within the plan | Reconciles HKD and USD books separately, checks concentration (HHI) and stop-loss breaches, logs dated breach records |
| **Settlement** | **Zero access** — cannot pick reference prices or edit outcomes | Settles every eligible call against canonical daily vendor bars on each market's trading calendar |
| **Strategy evolution** | Proposes parameter searches within declared grids | Enforces out-of-sample session floors, adjusted-price confirmation, net-of-cost lift, and automatic rollback |

## How every decision stays verifiable

### 1. Certified evidence snapshots (`request.json`)
Before an agent forms an opinion, `clawock run prepare` (or the scheduled preflight pipeline) writes a certified context pack containing market bars, reconciled holdings, risk metrics, and dated news items. Every document carries a SHA-256 fingerprint, pinning what the model actually read when it made the call. Failed sources are stamped `not fetched` so missing data cannot be misrepresented as "no negative news."

### 2. Mandatory opposing case (`decision.json`)
`clawock run publish` validates every decision artifact before it enters the ledger. A call without at least one cited opposing evidence item, an explicit invalidation condition, or consistent currency/order math is rejected with a non-zero exit code.

### 3. Episode deduplication & canonical settlement (`decisions.jsonl`)
Restating "hold and watch" on the same stock across consecutive mornings does not manufacture extra winning samples: repeated statements of one thesis collapse into a single episode. After the market closes, Python settles calls from canonical daily vendor bars using each market's own trading calendar. Un-gradeable calls (such as market holidays) remain on the public ledger with explicit `not_evaluable` reasons rather than being deleted.

### 4. Human-in-the-loop separation
clawock never executes brokerage orders. Every entry tracks whether the account owner actually followed the recommendation (`clawock mark-followed`), keeping model directional accuracy strictly separated from realized human-in-the-loop account P&L.

### 5. Independent recomputation
For a reproducible check, use the published [dashboard payload](assets/data/dashboard.json) and the [decision ledger](https://github.com/KCNyu/clawock/blob/data-plane/offhost/memory/decisions.jsonl) from the matching generation. A new package installation alone has neither file. In a configured workspace with the recorded ledger revision available, run:

```bash
clawock scorecard-provenance --check --recompute
```

If you saved both files locally, pass `--metrics dashboard.json --ledger decisions.jsonl`. Check the evaluation window and the number of eligible calls before comparing hit rates. A directional hit does not measure position size, trading costs or portfolio return.

## Machine-readable public audit endpoints

Live scorecard figures are never hard-coded into evergreen pages; both humans and external agents can inspect the current JSON artifacts directly:

- [`overview.json`](assets/data/overview.json) — compact first-paint portfolio overview and data-health summary
- [`dashboard.json`](assets/data/dashboard.json) — full HK + US holdings, signals, plans, risk limits, and scorecard
- [`evidence.json`](assets/data/evidence.json) — validation ledger documenting hypotheses tested and what failed
- [`decision_audit.json`](assets/data/decision_audit.json) — settled judgment outcomes, directional hit rates, and 95% confidence intervals
- [`shadow_portfolio.json`](assets/data/shadow_portfolio.json) — buy-and-hold and cost-deducted shadow comparison series

## Honest limits of the current scorecard

Publishing the audit trail does not manufacture alpha. On the live HK + US desk, active recommendations have **not been shown to beat buy-and-hold**, and directional hit-rate confidence intervals still straddle 50%. The audit trail exists so you can measure whether a new prompt, factor plugin, or agent harness actually improves out-of-sample judgment — instead of guessing from cherry-picked screenshots.

## Next steps

- [Inspect the live Reflect scorecard & Validation Ledger](./#reflect)
- [Install Stock Analysis Skills for Claude Code, Codex & OpenClaw](claude-code-stock-analysis.html)
- [Read the FAQ](faq.html) · [Runtime Protocol](https://kcnyu.github.io/clawock/docs/architecture/runtime-protocol.md) · [Strategy Plugin Boundaries](https://kcnyu.github.io/clawock/docs/architecture/strategy-plugins.md) · [Documentation Index](docs/) · [llms.txt](llms.txt)
