# Clawock CLI Reference (`v0.5.2`)

Install with `python -m pip install clawock` (Python >= 3.11; optional extras: `[market]`, `[evaluation]`, `[imaging]`). The package installs **91 commands** (12 lifecycle subcommands, 67 `clawock <utility>` commands, and 12 standalone `clawock-*` automation scripts).

## Core lifecycle commands

| Command | Purpose |
|---|---|
| `clawock init <dir> --workflow investment-decision` | Initialize a standalone workspace pinned to a decision workflow |
| `clawock run prepare --workspace <dir>` | Certify context documents with SHA-256 and emit `request.json` |
| `clawock run publish --workspace <dir> --request <req> --artifact decision.json=<path>` | Enforce gates and publish a generation-pinned receipt |
| `clawock doctor --workspace <dir> --json` | Audit workspace prerequisites and ledger health |
| `clawock workflow list\|show\|schema\|install\|evaluate\|propose\|review\|apply\|rollback` | Discover, install, evaluate, and boundedly tune workflow packs |
| `clawock profile <profile.json>` | Validate and describe a declarative desk profile |
| `clawock calendar` | Check HK/US market session calendar |
| `clawock context` / `clawock tool` | Inspect context contract and call bounded context tools (24 KiB budget) |
| `clawock brief` / `clawock report` / `clawock intraday` / `clawock report-pipeline` / `clawock report-run` | Run pre-open brief, market session report, and intraday harness flows |

## 8 information & computation layers

1. **Market**: `analyze-hk`, `analyze-us`, `us-quotes`, `fetch-peers`, `daily-bars`, `benchmark`, `discover-stocks`, `clawock-gold-fetch`
2. **Fundamentals & filings**: `filings` (SEC EDGAR 10-K/10-Q/8-K/XBRL/Form 4/13F), `fundamentals` (Eastmoney HK/US indicators & statements), `earnings`
3. **Capital flow**: `fundflow`
4. **News & catalysts**: `em-news`, `catalysts`, `mover-evidence`, `live-sources`, `web-search` (DeepSeek + Tavily side by side), `news-evidence`, `clawock-news-digest`
5. **Macro & sentiment**: `macro`, `sentiment`, `clawock-influencer-scan`
6. **Quant & risk**: `quant`, `quant-review`, `cross-factor`, `peer-residual`, `t0`, `t0-review`, `portfolio-risk`, `regime`, `watch-list`
7. **Book & FX integrity**: `fx`, `integrity`, `reconcile`, `aggregates`, `cash`, `realized`
8. **Backtest & calibration**: `evaluate-hstech-regime`, `evaluate-us-leverage`, `evaluate-combined-regime`, `validate-regime-dial`, `validate-regime-hmm`, `shadow`, `decision-audit`, `audit-resettle`, `evaluate-add-alpha`, `evaluate-methods`, `evaluate-add-shapes`

## Recording, governance, strategy-lab & publishing

- **Conversation verdicts & execution**: `clawock record`, `clawock mark-followed`, `clawock risk`, `clawock thesis`, `clawock entry-gate`, `clawock research`, `clawock research-inbox`, `clawock provenance`
- **Strategy plugins & walk-forward lab**: `clawock strategy-lab list|sources|optimize|record|ledger|evolution|row-edits|verify|intraday-study|intraday-replay`, `clawock signal-panel`
- **Reporting & dashboard**: `clawock lint-reports`, `clawock dashboard-build`, `clawock decision-map`, `clawock evidence`, `clawock scorecard-provenance`, `clawock validate-sidecar`

## Optional host-side workbench modules (repository checkout)

Not bundled in the PyPI wheel; installed from a `KCNyu/clawock` git checkout on a persistent host:
- **Shared memory** (`ops/host/shared-memory/`): `memory.py`, `memctl`, `publish.py`, `replay.py`, `retire.py`, `consolidate.py`, dreaming promotion, OpenClaw read-only corpus plugin.
- **Multi-agent dispatch & patrol** (`ops/host/agent-dispatch/`, `ops/host/patrol.sh`): `dispatch.sh` supervising `claude`/`codex`/`opencode`/`dsh`/`agy`/`mcode` with `mandate.json`, quota waits, person-stage `questions`/`answer`, and `clawock-patrol`.
- **DSH plugin**: npm `clawock-dsh@0.5.2` (Decision Mind + Workbench UI + `/dispatch-list` & `/dispatch-stats`).
- **Site & growth** (`ops/pages/`, `ops/growth/`): static dashboard staging, IndexNow, Google Search Console visibility, repo traffic.
