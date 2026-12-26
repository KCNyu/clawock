# Clawock CLI Commands & Workflow Reference (`v0.5.2`)

Install: `python -m pip install clawock` (Python >= 3.11). Optional extras: `clawock[market]` (`yfinance`), `clawock[evaluation]` (`matplotlib`), `clawock[imaging]` (`Pillow`).

The package installs **91 commands**: 12 lifecycle subcommands + 67 `clawock <utility>` subcommands (`clawock --help` lists all 79) + 12 standalone `clawock-*` automation scripts. Run `clawock <command> --help` for exact flags.

## 1. Workspace & decision lifecycle

```bash
clawock workflow list                                 # list packaged workflows (investment-decision 1.1.0)
clawock workflow install investment-decision --workspace ./book
clawock init ./book --workflow investment-decision    # pin contract enforcement
clawock doctor --workspace ./book --json              # audit workspace prerequisites & ledger
clawock run prepare --workspace ./book                # certify context -> .clawock/work/<run_id>/request.json
clawock workflow schema investment-decision decision.json
clawock run publish --workspace ./book \
  --request ./book/.clawock/work/<run_id>/request.json \
  --artifact decision.json=./book/decision.json
clawock workflow evaluate investment-decision --decision decision.json --outcome outcome.json --output evaluation.json
```

Expected `run publish` output on success: JSON with `"status": "published"`, `"run_id"`, `"generation_id"`, `"workflow"`, and `"artifacts"`. On gate violation: exit code 1 and JSON with `"status": "rejected"` plus `"validation_issues": [{"code": "...", "message": "..."}]`.

## 2. Conversation verdict logging & code-graded settlement

```bash
clawock record --source openclaw \
  --subject 00700 --market HK --currency HKD \
  --action watch --confidence 0.65 --driven-by fundamental \
  --bull "Operating margin expanded in interim filing." \
  --bear "Elevated index volatility and macro headline risk." \
  --thesis "Quality intact; wait for cleaner entry." \
  --invalidation "Close below 200-day moving average" \
  --emotion calm --note "Avoiding chase"

clawock mark-followed --list                          # list triggered calls awaiting execution truth
clawock mark-followed <decision_id>                   # mark followed (--no for not_followed)
clawock audit-resettle                                # dry-run bar-based settlement (--write persists)
clawock decision-audit                                # directional hit rates & exact-window coverage
clawock shadow                                        # replay followed calls vs buy-and-hold (gross & net)
clawock scorecard-provenance --check                  # verify scorecard matches recorded ledger commit
```

## 3. Eight data & computation layers

### Layer 1 — Market data
- `clawock analyze-hk [--no-news | --no-fetch | --dry-run]` — HK quotes (Tencent + Eastmoney dual-source -> stooq -> yfinance) + HSI/HSTECH + RSI/MA + signals
- `clawock analyze-us [--no-news | --no-fetch]` — US 7-route fallback quotes + RSI/MA + signals
- `clawock us-quotes <TICKER ...>` — quote-only multi-provider US fetch
- `clawock fetch-peers` — price unheld/peer tickers from JSON stdin
- `clawock daily-bars` — canonical unadjusted daily OHLC bar store for settlement
- `clawock benchmark` — SPY / HSI / HSTECH daily-close history
- `clawock discover-stocks` — sector-diverse US research candidates (no trade authority)
- `clawock-gold-fetch` — daily gold fund NAV, spot gold, and USD/CNY FX

### Layer 2 — Fundamentals & filings
- `clawock filings <TICKER> [--filings 10-K,10-Q --financials --form4 --13f --json]` — SEC EDGAR filings & point-in-time XBRL concepts
- `clawock fundamentals <TICKER> [--indicators | --statements income|balance|cashflow]` — Eastmoney datacenter HK/US fundamentals
- `clawock earnings validate|review|promises|thesis-evidence <file>` — primary-source earnings quality & promise ledger

### Layer 3 — Capital flow
- `clawock fundflow` — Eastmoney daily capital-flow series

### Layer 4 — Bilingual news & catalysts
- `clawock em-news` — Chinese-language Eastmoney news for active HK holdings
- `clawock catalysts` — next 14 days of earnings, FOMC, and macro events
- `clawock mover-evidence` — filing-first catalyst probe for movers
- `clawock live-sources` — bounded free live disclosures & news (HKEXnews, EDGAR full-text, Google News, Yahoo RSS, DeepSeek Search, 7x24 flashes)
- `clawock web-search "<query>" [--providers deepseek] [--days 3]` — DeepSeek & Tavily side by side
- `clawock news-evidence` — deduplicated expiring evidence graph with confirmation gates
- `clawock-news-digest` — US session news digest

### Layer 5 — Macro & sentiment
- `clawock macro` — VIX, 10Y Treasury, DXY, Fear & Greed, Fed releases
- `clawock sentiment` — Reddit & Google News scan per active holding
- `clawock-influencer-scan` — public feeds from tracked high-impact figures

### Layer 6 — Quant & risk
- `clawock portfolio-risk [--path portfolio.json]` — beta, volatility, drawdown, concentration per book
- `clawock regime` — 200-day trend x volatility leverage dial
- `clawock quant` / `clawock quant-review` — deterministic holding factors and forward hit-rate check
- `clawock cross-factor` / `clawock peer-residual` — sector-neutral cross-sectional rank & curated-peer residual alpha
- `clawock t0` / `clawock t0-review` — intraday setup grading & next-session reconciliation
- `clawock watch-list` — non-held watchlist price scan (observations only)

### Layer 7 — Book & FX integrity
- `clawock fx [--json | --convert AMOUNT FROM TO]` — canonical USD/HKD rate with 3-route fallback
- `clawock reconcile [--dry-run --path portfolio.json]` — recompute derived money fields & run integrity gate
- `clawock integrity [portfolio.json]` — verify money and market-data invariants
- `clawock aggregates` / `clawock cash` / `clawock realized` — rebuild derived portfolio fields from ledger leaves

### Layer 8 — Backtest, strategy-lab & calibration
- `clawock strategy-lab [--config path] list|sources|optimize|record|ledger|evolution|row-edits|verify|intraday-study|intraday-replay`
- `clawock signal-panel` — cross-sectional scoring of registered signal sources
- `clawock evaluate-hstech-regime` / `evaluate-us-leverage` / `evaluate-combined-regime` — regime backtests (`[evaluation]` extra for plots)
- `clawock validate-regime-dial` / `validate-regime-hmm` — out-of-sample & circular-shift null validation
- `clawock evaluate-methods` / `evaluate-add-alpha` / `evaluate-add-shapes` — method payoff & entry-shape evaluation

## 4. Governance, profiles & scheduled harness

- `clawock entry-gate validate|assess <file>` — pre-investment screening gate
- `clawock thesis drift <old> <new>` — evidence-only thesis drift evaluator
- `clawock risk` — durable risk-breach governance ledger (`ack` / `override` / `confirm`)
- `clawock research --check` / `clawock research-inbox list|set` / `clawock provenance`
- `clawock profile <profile.json>` / `clawock calendar`
- `clawock brief preflight|postflight` / `clawock report preflight|postflight` / `clawock intraday preflight|postflight`
- `clawock report-pipeline` / `clawock report-run` / `clawock lint-reports` / `clawock tool --list` / `clawock context`
- `clawock dashboard-build` / `clawock decision-map` / `clawock evidence` / `clawock dashboard-outputs` / `clawock validate-sidecar`
- Standalone watchdogs & helpers: `clawock-brief-watchdog`, `clawock-report-watchdog`, `clawock-intraday-watchdog`, `clawock-cron-heartbeat`, `clawock-workflow-outcomes`, `clawock-intraday-delta`, `clawock-brief-fallback`, `clawock-weekly-review`, `clawock-gold-update`.
