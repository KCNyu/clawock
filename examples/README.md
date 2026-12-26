# Examples — Full Clawock Capability & Harness Guide (`v0.5.2`)

Runnable proofs, standalone harness instructions, broker import helpers, external strategy plugins, declarative desk profiles, and sanitized ClawHub-ready OpenClaw skills for **`clawock` 0.5.2**.

One decision contract, one files-and-CLI interface, one full workbench: swap **Claude Code**, **Codex**, **OpenClaw**, **DeepSeek Harness (`dsh`)**, **Antigravity (`agy`)**, or any plain CLI without changing `request.json`, `decision.json`, `memory/decisions.jsonl`, or deterministic Python settlement.

---

## Three layers of the Clawock workbench

Read this table first so you know what installs directly with `pip install clawock` versus what requires the optional npm plugin or a repository checkout on a host machine.

| Layer | How you install it | What it gives you | Runs standalone anywhere? |
|---|---|---|---|
| **1. Portable Python CLI & Workflow Engine** | `pip install clawock` (v0.5.2; optional extras `[market]`, `[evaluation]`, `[imaging]`) | **91 installed commands** (12 lifecycle subcommands + 67 `clawock <utility>` commands + 12 standalone scripts), 8 market/research/risk/backtest data layers, `investment-decision` workflow pack (`1.1.0`), deterministic FX/book reconciliation, `strategy-lab`, decision ledger & settlement | **Yes** — zero repo checkout, zero Git, zero OpenClaw required |
| **2. Agent Harness Instructions, Public Skills & DSH Plugin** | Copy a file from `examples/<harness>/`, install from ClawHub (`clawhub install clawock`), or `dsh plugin --profile web add clawock-dsh` (`0.5.2`) | Drop-in `CLAUDE.md`, `AGENTS.md`, `instruction.md`, `SKILL.md`, 11 sanitized public OpenClaw/ClawHub skills (`examples/openclaw/` + `examples/openclaw-skills/`), plus the DSH Decision Mind & Workbench UI plugin | **Yes** — pairs with your own agent runtime, model, and API keys |
| **3. Host-Side Operator Workbench (Repository `ops/`)** | Clone `KCNyu/clawock` and run the installers under `ops/host/` | Multi-agent **shared memory** (`ops/host/shared-memory/`), **agent-dispatch** background task queue & **patrol** (`ops/host/agent-dispatch/`, `ops/host/patrol.sh`, `ops/host/clawock-patrol/`), **skillhub** host extension, **cron/watchdogs** (`config/cron-schedules.json`), **Pages** static dashboard staging (`ops/pages/`), and **SEO/growth** collectors (`ops/growth/`) | **Host-side only** — operator infrastructure for running a persistent multi-agent machine; not bundled in the PyPI wheel |

---

## Directory index

Every directory in `examples/` is indexed here and checked by CI (`tests/test_examples_are_executed.py`):

| Directory | Purpose | Entrypoint | How to use |
|---|---|---|---|
| [`cli/`](cli/) | Isolated pure-CLI proofs & broker CSV import (`run.sh`, `minimal-run/run.sh`, `workflow-run/run.sh`, `csv-import/`) | [`cli/workflow-run/run.sh`](cli/workflow-run/run.sh) | Run as-is (`minimal-run` and `workflow-run` execute in CI on every PR and release) |
| [`claude-code/`](claude-code/) | Complete Claude Code workspace instructions (full CLI + decision loop + schema + error codes + toolkit) | [`claude-code/CLAUDE.md`](claude-code/CLAUDE.md) | Copy to `<workspace>/CLAUDE.md` |
| [`codex/`](codex/) | Complete Codex CLI workspace instructions (auto-loaded from workspace root) | [`codex/AGENTS.md`](codex/AGENTS.md) | Copy to `<workspace>/AGENTS.md` |
| [`antigravity/`](antigravity/) | Complete Antigravity (`agy`) workspace instructions (auto-discovered alongside `.agents/skills`) | [`antigravity/AGENTS.md`](antigravity/AGENTS.md) | Copy to `<workspace>/AGENTS.md` |
| [`dsh/`](dsh/) | DeepSeek Harness standalone instruction sheet + `clawock-dsh@0.5.2` npm plugin package (Decision Mind + Workbench) | [`dsh/instruction.md`](dsh/instruction.md) · [`dsh/packages/clawock-dsh/`](dsh/packages/clawock-dsh/) | Use `instruction.md` as workspace instruction, or `dsh plugin --profile web add clawock-dsh` |
| [`openclaw/`](openclaw/) | Portable `clawock-investment-decision` OpenClaw / ClawHub skill (`SKILL.md` + bundled `references/`) | [`openclaw/SKILL.md`](openclaw/SKILL.md) | Copy to `<workspace>/skills/investment-decision/` or `clawhub install clawock-investment-decision` |
| [`openclaw-skills/`](openclaw-skills/) | Sanitized, self-contained public ClawHub skill suite (flagship `clawock` umbrella + US/HK analysis, portfolio risk/swarm, earnings, entry-gate, daily brief, strategy-lab, agent-workbench) | [`openclaw-skills/README.md`](openclaw-skills/README.md) | `clawhub install clawock` (or individual slugs) or copy any folder into your skills directory |
| [`strategy-plugin/`](strategy-plugin/) | External research strategy plugin template (`ma_crossover.py` + `SIGNAL_SOURCE` + `strategy-plugins.example.json`) | [`strategy-plugin/README.md`](strategy-plugin/README.md) | Copy module, register in `config/strategy-plugins.json`, run `clawock strategy-lab` |
| [`profiles/`](profiles/) | Declarative desk profiles (`minimal`, `two-market`) defining markets, workflows, resources, and delivery | [`profiles/two-market/profile.json`](profiles/two-market/profile.json) | Validate with `clawock profile examples/profiles/two-market/profile.json` |

---

## Scenario cookbook: "I want to do X -> run these commands"

All CLI commands below are verified against `clawock 0.5.2` (`docs/reference/commands.md`). Run `clawock <command> --help` for exact flags.

### 1. Run a certified investment decision (prepare -> decide -> publish -> evaluate -> improve)

```bash
python -m pip install clawock                          # or: uv tool install clawock / pipx install clawock
clawock --version                                      # clawock 0.5.2
clawock workflow install investment-decision --workspace ./my-book
clawock init ./my-book --workflow investment-decision
cd my-book

# 1) Certify context and emit request.json (also written to .clawock/work/<run_id>/request.json)
clawock run prepare --workspace .

# 2) Your agent reads request.json and writes decision.json at workspace root
#    Inspect exact schema any time:
clawock workflow schema investment-decision decision.json

# 3) Validate gates & publish receipt (exits non-zero if opposing evidence or FX/order math fails)
clawock run publish \
  --workspace . \
  --request .clawock/work/<run_id>/request.json \
  --artifact decision.json=decision.json

# 4) After the horizon, evaluate against observed market prices & FX (direction score in bps, not P&L)
clawock workflow evaluate investment-decision \
  --decision decision.json --outcome outcome.json --output evaluation.json

# 5) Optional bounded parameter tuning (strictness gates only; never edits SKILL.md or strategies)
clawock workflow propose --workspace . --trigger evaluation.json \
  --set min_opposing_evidence=2 \
  --rationale "Single opposing point missed valuation risk." \
  --expected-effect "Require two independent opposing sources." \
  --output proposal.json
clawock workflow review --proposal proposal.json --decision accepted \
  --reviewer reviewer@example --note "Approved bounded trial." --output review.json
clawock workflow apply --workspace . --proposal proposal.json --review review.json
# Reversible: clawock workflow rollback --workspace . --change-id <change_id>
```

**If `run publish` rejects:** read `validation_issues` (`code` and `message`), fix only the named artifact issues in `decision.json`, and retry against the **same** prepared `request.json`. Re-run `clawock run prepare` only if `CONTEXT.md` or the workflow certificate changed.

### 2. Log chat verdicts and settle / audit the decision ledger

Never hand-edit `memory/decisions.jsonl`. Every harness writes through `clawock record` (which mandates bull, bear, and observable invalidation conditions):

```bash
clawock record --source cli \
  --subject 0700 --market HK --currency HKD \
  --action watch --confidence 0.60 --driven-by fundamental \
  --bull "Core gaming and ads margin expanded in the latest filing." \
  --bear "Valuation sits near upper 3-year multiple band; macro spend soft." \
  --thesis "Quality intact, wait for pullback or earnings beat." \
  --invalidation "Close below 360 HKD" --invalidation "Revenue growth slows below 5%" \
  --emotion calm --note "Avoiding chase after multi-day rally"

clawock mark-followed --list                # list triggered decisions missing execution ground truth
clawock mark-followed <decision_id>         # record that you executed the plan (--no for not_followed)
clawock audit-resettle                      # dry-run deterministic re-settlement on canonical daily bars (--write persists)
clawock decision-audit                      # directional hit rates and coverage windows
clawock shadow                              # replay followed calls against buy-and-hold (gross and net of cost model)
clawock scorecard-provenance --check        # verify published scorecard numbers match the recorded ledger commit
```

### 3. Analyze Hong Kong and US equities across 8 data layers

```bash
# Market data & technicals (ordered fallback chains; never substitute web search for live quotes)
clawock analyze-hk --no-news                # Tencent + Eastmoney dual-source reconciliation -> stooq -> yfinance
clawock analyze-us --no-news                # 7-route fallback + RSI-14/MA20/MA50 + signals
clawock us-quotes NVDA AAPL                 # quote-only US refresh
clawock fetch-peers --help                  # price unheld/peer tickers via JSON stdin
clawock daily-bars --help                   # canonical unadjusted daily OHLC store used by settlement
clawock benchmark --help                    # SPY / HSI / HSTECH benchmark series
clawock discover-stocks --help              # sector-diverse US research candidates (no trade authority)

# Fundamentals, SEC/HKEX filings & capital flow
clawock filings AAPL --filings 10-K,10-Q --financials --json
clawock filings AAPL --form4                # insider Form 4 filings (also --13f)
clawock fundamentals 00700 --indicators     # Eastmoney datacenter indicators (also --statements income|balance|cashflow)
clawock fundflow --help                     # Eastmoney daily capital-flow series

# News, catalysts, macro & sentiment
clawock live-sources --help                 # HKEXnews, EDGAR full-text, Google News, Yahoo RSS, DeepSeek Search, 7x24 flashes
clawock web-search "NVDA earnings" --providers deepseek --days 3
clawock catalysts --help                    # next 14 days of earnings, FOMC & macro events
clawock em-news --help                      # Chinese-language Eastmoney news for active HK holdings
clawock macro --help                        # VIX, 10Y, DXY, Fear & Greed, Fed releases
clawock sentiment --help                    # Reddit & Google News scan per active holding
```

Optional market fallback: `pip install 'clawock[market]'` adds `yfinance` as the final fallback hop.

### 4. Run pre-investment entry gates, earnings reviews & thesis drift checks

```bash
# Pre-investment screening gate (information richness A/B/C separated from quality + 4 hard vetoes)
clawock entry-gate validate memory/entry-gates/EXAMPLE-2026-12-26.json
clawock entry-gate assess   memory/entry-gates/EXAMPLE-2026-12-26.json

# Primary-source earnings review (cash conversion, promise ledger, dual-source provenance)
clawock earnings validate memory/earnings/EXAMPLE/2026Q3.json
clawock earnings review   memory/earnings/EXAMPLE/2026Q3.json
clawock earnings promises memory/earnings/EXAMPLE/2026Q2.json memory/earnings/EXAMPLE/2026Q3.json
clawock earnings thesis-evidence memory/earnings/EXAMPLE/2026Q3.json

# Thesis drift & research work queue
clawock thesis drift old-thesis.json new-thesis.json
clawock research --check
clawock research-inbox list
clawock provenance --help                   # verify dual-source numeric research provenance
```

### 5. Import broker holdings, reconcile book math & audit portfolio risk

```bash
# Convert an anonymized HK/US broker CSV (IBKR, Futu, Schwab, Fidelity) into portfolio.json
python3 examples/cli/csv-import/import_holdings_csv.py \
  examples/cli/csv-import/sample_holdings.csv \
  --cash-usd 2500.50 --cash-hkd 12000 \
  --output my-book/portfolio.json

# Recompute all derived totals and enforce accounting & quote invariants
clawock fx --json                           # canonical USD/HKD rate with 3-route fallback
clawock fx --convert 10000 HKD USD          # explicit currency conversion
clawock reconcile --path my-book/portfolio.json
clawock integrity my-book/portfolio.json
clawock doctor --workspace my-book --json   # check workspace prerequisites & ledger health

# Portfolio risk, factors, leverage regime & governance ledger
clawock portfolio-risk --path my-book/portfolio.json
clawock regime --help                       # 200-day trend x volatility leverage dial
clawock quant --help                        # deterministic holding-level trend/momentum/risk factors
clawock quant-review --help                 # forward-return hit-rate check on factors
clawock cross-factor --help                 # point-in-time sector-neutral cross-sectional rank
clawock peer-residual --help                # curated-peer residual alpha
clawock t0 --help                           # intraday setup grading (quality only, not a buy signal)
clawock risk --help                         # durable risk-breach governance ledger (ack / override / confirm)
```

### 6. Build and walk-forward evaluate strategy plugins (`strategy-lab`)

```bash
# Inspect the bundled external plugin template (examples/strategy-plugin/)
PYTHONPATH=examples/strategy-plugin \
  clawock strategy-lab --config examples/strategy-plugin/strategy-plugins.example.json list
PYTHONPATH=examples/strategy-plugin \
  clawock strategy-lab --config examples/strategy-plugin/strategy-plugins.example.json sources

# Workspace strategy-lab commands (config/strategy-plugins.json)
clawock strategy-lab optimize ma-crossover --no-ledger
clawock strategy-lab record                 # evaluate mounted strategies and write verdict ledger
clawock strategy-lab ledger                 # yield per strategy + alternate gates
clawock strategy-lab evolution rsi          # run history, registrations & forward out-of-sample score
clawock strategy-lab row-edits              # proposed config changes for human review (live_permission: false)
clawock strategy-lab verify                 # verify ledger against boundary invariants
clawock strategy-lab intraday-study --help  # bounded net chronological folds (research only)
clawock strategy-lab intraday-replay --help # five-minute session replay with net costs

# Regime & method backtest evaluators (evaluation extra: pip install 'clawock[evaluation]')
clawock evaluate-hstech-regime --help
clawock evaluate-us-leverage --help
clawock evaluate-combined-regime --help
clawock validate-regime-dial --help
clawock validate-regime-hmm --help
clawock evaluate-methods --help
clawock signal-panel --help
```

### 7. Declarative desk profiles, scheduled harness & dashboard publication

```bash
# Validate a declarative desk profile (markets, workflows, resources, delivery)
clawock profile examples/profiles/minimal/profile.json
clawock profile examples/profiles/two-market/profile.json
clawock calendar --help                     # check HK/US market session status

# In-process & pipeline harness commands (brief / market reports / intraday check-ins)
clawock brief preflight                     # deterministic data collection + typed packet
clawock tool --list                         # inspect machine-readable context tool registry (24 KiB budget)
clawock brief postflight                    # validate plan+judgment, render card, publish
clawock report-pipeline --help              # unified prepare/submit for brief, report, intraday
clawock report-run --help                   # single scheduled report runner (prepare -> writer -> bind -> submit)
clawock lint-reports                        # AST & golden presentation linter for reports and cards
clawock dashboard-build --help              # build public dashboard.json / overview.json projection
clawock decision-map --help                 # join decisions to contemporaneous signal snapshots
clawock validate-sidecar --help             # behavioral validation of sidecar artifacts (needs clawock[imaging] for images)
```

Standalone automation/watchdog scripts installed with `clawock`: `clawock-brief-watchdog`, `clawock-report-watchdog`, `clawock-intraday-watchdog`, `clawock-cron-heartbeat`, `clawock-workflow-outcomes`, `clawock-intraday-delta`, `clawock-gold-fetch`, `clawock-gold-update`, `clawock-influencer-scan`, `clawock-brief-fallback`, `clawock-news-digest`, `clawock-weekly-review`.

### 8. Host-side shared memory across coding agents (`ops/host/shared-memory/`)

> **Host-side module** — requires a `KCNyu/clawock` repository checkout on your machine; not bundled in the PyPI wheel. Ships the mechanism only, never anyone's personal notes.

One Markdown memory store shared by Claude Code, Codex, OpenCode, DeepSeek Harness, and Antigravity, with Git history (`~/.local/state/shared-memory/history.git`), hash-chained audit ledger, credential redaction, and scoped projection to OpenClaw `MEMORY.md`:

```bash
ops/host/install_shared_memory.sh                        # install skill + memory.py + memctl to ~/.agents/skills/shared-memory
ops/host/install_shared_memory.sh --units                # optional systemd timers (snapshot, backup/doctor, retire, replay)
~/.agents/skills/shared-memory/scripts/memctl init       # initialize audit history for your store
~/.agents/skills/shared-memory/scripts/memctl doctor --deep
~/.agents/skills/shared-memory/scripts/memctl verify     # detect unreceipted edits or tampering

# Day-to-day recall & write via memory.py
python3 ~/.agents/skills/shared-memory/scripts/memory.py search "query terms" --limit 3 --lines 2
python3 ~/.agents/skills/shared-memory/scripts/memory.py doctor

# Public/private projection & dreaming promotion gate
python3 ops/host/shared-memory/scripts/publish.py --check-store --store ~/.shared-memory
python3 ops/host/shared-memory/scripts/publish.py --write --store ~/.shared-memory
# OpenClaw read-only corpus supplement plugin: ops/host/install_memory_corpus_plugin.sh
```

Full reference: [`ops/host/shared-memory/README.md`](../ops/host/shared-memory/README.md) and [`docs/architecture/memory-components.md`](../docs/architecture/memory-components.md).

### 9. Host-side multi-agent dispatch, patrol & DSH Workbench (`ops/host/agent-dispatch/`)

> **Host-side module** — requires a repository checkout and systemd on Linux; pairs optionally with the `clawock-dsh@0.5.2` npm plugin.

Queue and supervise background coding tasks across **Claude Code (`claude`)**, **Codex (`codex`)**, **OpenCode (`opencode`)**, **DeepSeek Harness (`dsh`)**, **Antigravity (`agy`)**, and **MiniMax Code (`mcode`)** with machine-readable `mandate.json` permissions, quota-aware waits, idempotency keys (`--key`), immutable `--context-file` manifests, person-stage `questions`/`answer`, and autonomous code patrol (`ops/host/patrol.sh` + `ops/host/clawock-patrol/`):

```bash
ops/host/install_agent_dispatch.sh --check               # verify host install matches repo truth
dispatch.sh claude --name fix-bug --timeout 1800 < prompt.md
dispatch.sh agy --name docs-pass --effort high --key docs-pass < prompt.md
dispatch.sh status <task-id>                             # live state, quota wait, elapsed time
dispatch.sh why <task-id>                                # dispatch, attempts, waits, notifications & result on one page
dispatch.sh questions                                    # list tasks paused at person/review needing a choice
dispatch.sh answer <task-id> <option-number>             # resume same session under same mandate
dispatch.sh append <task-id> < more.md                   # queue follow-up instructions without interrupting
dispatch.sh result <task-id>                             # read final report & delivery receipts
```

Full reference: [`ops/host/agent-dispatch/README.md`](../ops/host/agent-dispatch/README.md), [`ops/host/README.md`](../ops/host/README.md), and [`docs/architecture/task-queue.md`](../docs/architecture/task-queue.md).

### 10. Public dashboard staging, skill registry & SEO/growth automation (`ops/pages/`, `ops/growth/`)

> **Host-side / CI modules** — used to build the public GitHub Pages dashboard and track repository visibility.

- **Static dashboard staging**: `ops/pages/stage_site.py`, `ops/pages/fetch_data_plane.py`, `ops/pages/prepare_pages_artifact.py`
- **SEO & repository telemetry**: `ops/growth/indexnow_submit.py`, `ops/growth/crawl_visibility.py` (Google Search Console; requires `clawock[seo]` + credentials), `ops/growth/repo_traffic.py`
- **OpenClaw skill registry extension**: `ops/host/skillhub/` (`bash ops/host/install_skillhub_plugin.sh`)

---

## Install from ClawHub

All sanitized public skills under [`examples/openclaw/`](openclaw/) and [`examples/openclaw-skills/`](openclaw-skills/) are published to [ClawHub](https://clawhub.ai) at version `0.5.2`:

```bash
# Flagship umbrella skill (CLI + full workflow + workbench map)
clawhub install clawock

# Or install individual specialized skills
clawhub install clawock-investment-decision
clawhub install clawock-us-stock-analysis
clawhub install clawock-hk-stock-analysis
clawhub install clawock-portfolio-risk-review
clawhub install clawock-portfolio-swarm-review
clawhub install clawock-earnings-review
clawhub install clawock-entry-gate
clawhub install clawock-daily-brief
clawhub install clawock-strategy-lab
clawhub install clawock-agent-workbench
```

See [`examples/openclaw-skills/README.md`](openclaw-skills/README.md) for the full catalog and what each skill covers.

---

## Running the pure-CLI proofs (zero model, zero credentials)

```bash
bash examples/cli/run.sh
bash examples/cli/minimal-run/run.sh        # or: examples/cli/minimal-run/run.sh dist/*.whl
bash examples/cli/workflow-run/run.sh       # proves both publish acceptance AND opposing-case rejection from the wheel
```

Every isolated proof builds a fresh virtualenv, clears the environment with `env -i` and a temporary `HOME`, verifies `clawock` imports from the installed wheel rather than this checkout, and runs the full loop. `release.yml` and `ci.yml` execute these exact files so the documentation and CI proofs cannot drift apart.

---

## Explicit operational boundaries

1. **You place every order.** `clawock` never connects to a broker execution API and never submits live orders. Every proposed order or intraday suggestion requires human execution.
2. **The model never grades itself.** Settlement (`audit-resettle`), direction scoring (`workflow evaluate`), accounting (`reconcile`), and risk guardrails (`portfolio-risk`, `integrity`) run in deterministic Python.
3. **No silent fabrication.** Missing prices, rate-limited feeds, stale caches, or missing primary filings must be reported explicitly as unavailable or degraded — never turned into "no news" or invented numbers.
4. **Local credentials stay local.** API keys (Finnhub, Polygon, Alpha Vantage, Tavily, DeepSeek, broker exports, delivery tokens) and personal `portfolio.json` ledgers live only in your own runtime/workspace and are never required to test the decision contract.
