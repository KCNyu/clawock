# Clawock Public OpenClaw / ClawHub Skills (`v0.5.2`)

Self-contained, sanitized public editions of Clawock's complete skill suite — ready to install from [ClawHub](https://clawhub.ai) or copy directly into any Agent Skills-compatible runtime (OpenClaw, Claude Code, Codex, Antigravity, DeepSeek Harness).

> **Skills + CLI together form the full capability.** Every skill below instructs your agent how to drive the portable **`clawock` Python CLI (`0.5.2`)** (`python -m pip install clawock`, 91 commands across 8 layers). Installing a skill without the CLI gives you the methodology; installing both gives you certified context, live market/filing pipelines, deterministic FX/book reconciliation, and code-graded settlement.

## Quick install

```bash
# 1. Install the portable Python CLI (Python >= 3.11)
python -m pip install clawock
clawock --version                      # clawock 0.5.2

# 2. Install the flagship umbrella skill (or any specialized skill below)
clawhub install clawock
```

## Published skill catalog (`v0.5.2`)

| ClawHub Slug | Folder | Scope | Needs `pip install clawock`? | Needs repo checkout (`ops/host/`)? |
|---|---|---|---|---|
| `clawock` | [`clawock/`](clawock/) | **Flagship umbrella**: full CLI onboarding, decision workflow, 8 data layers, strategy-lab, profiles, and host workbench map | Yes | Only for optional host modules |
| `clawock-investment-decision` | [`../openclaw/`](../openclaw/) | Certified `prepare` -> `decision.json` -> `publish` -> `evaluate` -> bounded `propose/review/apply` contract + `clawock record` | Yes | No |
| `clawock-us-stock-analysis` | [`clawock-us-stock-analysis/`](clawock-us-stock-analysis/) | US equity analysis (Quick / Technical / Fundamental via SEC EDGAR `filings` / Full Report / Sentiment / Comparison + leveraged ETFs) | Yes | No |
| `clawock-hk-stock-analysis` | [`clawock-hk-stock-analysis/`](clawock-hk-stock-analysis/) | HK equity analysis (Tencent + Eastmoney dual-source chain, `fundamentals`, Southbound flow, HSTECH/HSI baseline, board lots, leveraged ETF decay) | Yes | No |
| `clawock-portfolio-risk-review` | [`clawock-portfolio-risk-review/`](clawock-portfolio-risk-review/) | Single-pass HK/US portfolio review (`analyze-us`/`analyze-hk`, `fx`, `reconcile`, `portfolio-risk`, 4-lens risk & action bucketing) | Yes | No |
| `clawock-portfolio-swarm-review` | [`clawock-portfolio-swarm-review/`](clawock-portfolio-swarm-review/) | Multi-role swarm review (Regime -> 4 Analysts -> Bull vs Bear -> 3 Risk Voices + Judge synthesis + guardrails & confidence calibration) | Yes | No |
| `clawock-earnings-review` | [`clawock-earnings-review/`](clawock-earnings-review/) | Primary-source quarterly/annual earnings review (`clawock earnings`, source grade A/B/C, promise roll-forward, dual-source provenance, `thesis drift`) | Yes | No |
| `clawock-entry-gate` | [`clawock-entry-gate/`](clawock-entry-gate/) | Pre-investment screening gate (`clawock entry-gate`, `fetch-peers`, information richness vs quality, 4 hard vetoes, 5-sentence mirror test) | Yes | No |
| `clawock-daily-brief` | [`clawock-daily-brief/`](clawock-daily-brief/) | Pre-open daily brief & scheduled market report harness (`brief preflight/postflight`, typed packet tools, 3-channel plan review, `report-pipeline`, `report-run`, `lint-reports`) | Yes | Only for host cron/delivery |
| `clawock-strategy-lab` | [`clawock-strategy-lab/`](clawock-strategy-lab/) | Strategy plugin composition & walk-forward lab (`strategy-lab`, `SIGNAL_SOURCE`, out-of-sample & adjusted-price gates, external plugin template) | Yes | No |
| `clawock-agent-workbench` | [`clawock-agent-workbench/`](clawock-agent-workbench/) | Multi-agent host workbench: shared memory (`memory.py`/`memctl`/`publish.py`/dreaming), `agent-dispatch` (`dispatch.sh`/mandates/patrol), `clawock-dsh` npm plugin, profiles, Pages/growth | Yes (for CLI & profiles) | Yes (for `ops/host/` modules) |

## Sanitization and portability guarantees

Unlike the private desk's workspace-native skills under `skills/` (which carry personal account preferences, cron payload paths, and relative `../_shared/` links), every package here is verified by CI (`tests/test_examples_and_public_skills_contract.py`) to be:
- **Self-contained**: zero broken cross-directory relative links (`../_shared/`, `config/cron-payloads/`).
- **Sanitized**: zero personal names, private chat IDs, personal holdings/P&L, host absolute paths (`/root/`), or credentials.
- **CLI-grounded**: every command and flag matches `clawock 0.5.2` (`docs/reference/commands.md`).
- **Execution-safe**: research and structured planning only — human places every order, and Python owns settlement and accounting.

> **Optional manual framework in the repository:** `skills/serenity-skill/SKILL.md` is an independent community-style supply-chain bottleneck research framework retained in the repository for manual research; it is intentionally excluded from ClawHub publishing here to preserve third-party attribution boundaries.
