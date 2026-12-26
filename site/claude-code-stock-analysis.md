---
layout: default
title: Stock Analysis & Portfolio Risk Skills for Claude Code, Codex & OpenClaw
lang: en
locale: en_US
description: Run open-source HK and US stock analysis, bull-vs-bear research, and Python portfolio risk checks inside Claude Code, Codex, OpenClaw, DeepSeek Harness, or any CLI.
---

# Stock Analysis & Portfolio Risk Skills for AI Coding Agents

**clawock** adds portable, verifiable stock analysis and portfolio risk workflows to the AI agent you already run — **Claude Code**, **Codex**, **OpenClaw**, **DeepSeek Harness (`dsh`)**, **Antigravity**, or any CLI runtime that reads JSON and writes a file.

Unlike prompt-only stock bots or black-box SaaS screeners, clawock never calls an LLM itself and never places broker orders. Your agent runtime keeps its own model, API keys, conversation, and research tools; clawock supplies the `SKILL.md` decision contract, deterministic Python book/FX reconciliation, risk gates, and code-graded outcome tracking.

## Why teams use a harness-agnostic workflow instead of prompt-only bots

| Capability | Prompt-only trading scripts | clawock (`investment-decision` workflow) |
| --- | --- | --- |
| **Agent lock-in** | Bound to one SDK or API wrapper | Portable `SKILL.md` + CLI files (`request.json` → `decision.json`) across 6 harnesses |
| **Opposing case** | Optional prose, easy to hallucinate | Hard publication gate — missing `bear_case` or uncited claims fail with exit code 1 |
| **Book & FX math** | LLM arithmetic (drift-prone) | Deterministic Python reconciliation separating HKD and USD books with timestamped FX |
| **Outcome grading** | Model self-rates or cherry-picks | Python settles calls against canonical daily bars; repeated holds collapse into one episode |
| **Live proof** | Static backtest screenshots | Public real-money HK + US dashboard with losses included and reproducible `clawock audit-resettle` |

## Supported agent harnesses

Every harness follows the exact same three-step loop (`prepare` → agent writes `decision.json` → `publish`):

- **Claude Code** — drop-in `CLAUDE.md` + `SKILL.md` workflow ([example](https://github.com/KCNyu/clawock/blob/master/examples/claude-code/CLAUDE.md))
- **OpenAI Codex** — `AGENTS.md` instructions driving the same CLI contract ([example](https://github.com/KCNyu/clawock/blob/master/examples/codex/AGENTS.md))
- **OpenClaw** — native skill + optional `/dispatch-list` and `/dispatch-stats` chat commands ([example](https://github.com/KCNyu/clawock/blob/master/examples/openclaw/SKILL.md))
- **DeepSeek Harness (`dsh`)** — installable npm plugin `clawock-dsh` with **Decision Mind** trade-to-plan trace views ([npm package](https://www.npmjs.com/package/clawock-dsh))
- **Antigravity (`agy`)** — `AGENTS.md` integration over the shared workspace contract ([example](https://github.com/KCNyu/clawock/blob/master/examples/antigravity/AGENTS.md))
- **Any CLI / script** — plain shell invocation requiring no agent framework ([minimal proof](https://github.com/KCNyu/clawock/blob/master/examples/cli/minimal-run/run.sh))

## Bilingual HKEX + US market data coverage

clawock separates evidence collection from LLM opinions across 8 data layers with multi-source fallback routes:

1. **Quotes & daily bars**: Hong Kong (Tencent, Eastmoney, Stooq, yfinance fallback) and US equities (Nasdaq-first multi-provider fallback chain) plus USD/HKD FX rates.
2. **Primary filings & fundamentals**: SEC EDGAR and HKEX disclosures, earnings review templates, and entry-gate checklists.
3. **Capital flow & microstructure**: Eastmoney flow signals, liquidity/cost estimates (`bar-signals`), and technical factor rankings (`factors`).
4. **News, macro & sentiment**: Bilingual financial news with freshness labels (stale news is tagged stale; failed sources report `not fetched`, never `no news`), macro snapshots, Reddit mentions, and an influencer radar scanning public statements with misses published alongside hits.

## Five-minute quickstart

Requires Python 3.11+ and any agent that can read and write local files:

```bash
python -m pip install clawock
clawock workflow install investment-decision --workspace ./my-book
clawock init ./my-book --workflow investment-decision
cd ./my-book && mkdir -p .clawock/work
clawock run prepare > .clawock/work/request.json
# Point Claude Code, Codex, OpenClaw, or dsh at the installed SKILL.md and request.json
# to produce decision.json with bull_case, bear_case, citations, and invalidation rules:
clawock run publish --request .clawock/work/request.json --artifact decision.json=decision.json
```

### Can I test the CLI without a model API key or broker account?

Yes. From a clone of the repository, run the isolated smoke test:

```bash
bash examples/cli/minimal-run/run.sh
```

The script installs the package in a temporary environment, publishes a sample answer and checks the receipt. It does not generate an investment decision. To test the opposing-evidence gate, use the [investment workflow example](https://github.com/KCNyu/clawock/blob/master/examples/README.md) with a copy of a valid `decision.json`. Remove the opposing citations and run the publish command above. Check the validation errors for `insufficient_opposing_evidence` or `unsupported_bear_case`.

## Included research skills

Preview the [public skill packages](https://github.com/KCNyu/clawock/tree/master/examples/openclaw-skills)
before choosing one. These copies work independently of the repository's
internal workspace. Install the Python CLI above for the commands they use.

```bash
npx skills add https://github.com/KCNyu/clawock/tree/master/examples/openclaw-skills --list
npx skills add https://github.com/KCNyu/clawock/tree/master/examples/openclaw-skills --skill clawock-us-stock-analysis
```

- [`us-stock-analysis`](https://github.com/KCNyu/clawock/blob/master/examples/openclaw-skills/clawock-us-stock-analysis/SKILL.md) — structured US equity analysis using certified market and filing inputs
- [`hk-stock-analysis`](https://github.com/KCNyu/clawock/blob/master/examples/openclaw-skills/clawock-hk-stock-analysis/SKILL.md) — Hong Kong equity analysis with HKD/HKEX conventions
- [`portfolio-risk-review`](https://github.com/KCNyu/clawock/blob/master/examples/openclaw-skills/clawock-portfolio-risk-review/SKILL.md) — concentration (HHI), leverage regime, and hard risk-limit review
- [`earnings-review`](https://github.com/KCNyu/clawock/blob/master/examples/openclaw-skills/clawock-earnings-review/SKILL.md) & [`entry-gate`](https://github.com/KCNyu/clawock/blob/master/examples/openclaw-skills/clawock-entry-gate/SKILL.md) — post-quarter audit and pre-research qualification gates

## Explore the live proof

- [Live HK + US Dashboard](./) — real account positions, risk limits, and code-graded scorecard (losses included)
- [AI Investment Decision Audit Trail](ai-decision-audit.html) — how Python certification, risk gates, and T+1 settlement work
- [Daily Briefs & Weekly Reviews](briefs.html) — published pre-open reads and weekly postmortems
- [FAQ](faq.html) · [Full Documentation](docs/) · [GitHub Repository](https://github.com/KCNyu/clawock)

> **Not investment advice.** clawock is an open-source (MIT) decision-workflow engine and personal real-money track record. Simulated comparisons with buy-and-hold cannot establish a live trading edge and every order remains human-executed.
