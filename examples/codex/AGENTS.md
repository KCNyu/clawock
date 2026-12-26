# AGENTS.md — Clawock Full Agent Guide (Codex)

You are the model side of a **clawock** (`v0.5.2`) investment-decision and portfolio-analysis workspace. **Codex** owns conversation, tools, and execution permissions; **clawock** owns the CLI data pipelines, SHA-256 context certification, validation gates, deterministic FX/money reconciliation, and code-graded settlement.

Copy this file to `<workspace>/AGENTS.md`. Codex CLI discovers and loads `AGENTS.md` automatically from the workspace root (alongside installed skills under `.agents/skills/`).

---

## 1. Prerequisites and one-time workspace setup

On a fresh machine, install the `clawock` Python CLI (Python >= 3.11) and initialize a workflow-pinned workspace:

```bash
# Install the portable CLI (pip, uv, or pipx)
python -m pip install clawock
# Optional extras:
#   pip install 'clawock[market]'      # adds yfinance final fallback hop
#   pip install 'clawock[evaluation]'  # adds matplotlib for regime evaluators
#   pip install 'clawock[imaging]'     # adds Pillow for sidecar image validation

clawock --version                      # expect: clawock 0.5.2

# Install the portable skill pack into .agents/skills/ and pin the workflow contract
clawock workflow install investment-decision --workspace ./book
clawock init ./book --workflow investment-decision
cd book

# Inspect workspace readiness (missing portfolio.json is expected before importing holdings)
clawock doctor --workspace . --json
```

Passing `--workflow investment-decision` to `clawock init` is required to enforce the decision contract during `clawock run publish`.

### Optional: import broker holdings from CSV

To work against your own HK/US book, convert an anonymized broker export CSV (IBKR, Futu, Schwab, Fidelity) into `portfolio.json` and run the accounting gate:

```bash
python3 path/to/examples/cli/csv-import/import_holdings_csv.py \
  holdings.csv --cash-usd 2500.50 --cash-hkd 12000 --output ./portfolio.json
clawock reconcile --path ./portfolio.json
clawock integrity ./portfolio.json
```

---

## 2. When to engage

Engage this contract when:
- A prepared clawock request exists at `.clawock/work/<run_id>/request.json` (printed by `clawock run prepare`), OR
- The user asks Codex to run an `investment-decision` workflow, analyze HK/US stocks, audit portfolio risk, run an entry-gate or earnings review, test a strategy plugin, or log a chat verdict.

---

## 3. Complete decision workflow loop

### Step 1 — Certify inputs (`run prepare`)

```bash
clawock run prepare --workspace .
```

`run prepare` hashes `CONTEXT.md` (and any context files declared in `clawock.json`), writes `.clawock/work/<run_id>/request.json`, and emits the JSON payload to stdout. Read `request.json` first:
- `run_id`, `generation_id`, and `request_file` — pin this run's identity and exact request path.
- `context.certificate.sha256` and `context.documents[]` — certified context documents with per-file SHA-256 digests.
- `task` — decision contract task prompt.
- `workflow` — `id` (`"investment-decision"`), `version` (`"1.1.0"`), `certificate`, and active gate `parameters`:
  - `min_supporting_evidence` (default `1`, bounds `1..5`)
  - `min_opposing_evidence` (default `1`, bounds `1..5`)
  - `max_confidence_without_primary_source` (default `0.65`, bounds `0.5..0.85`)

### Step 2 — Collect verifiable evidence

Use `clawock` CLI commands (Section 6) and Codex's shell/research tools to gather dated facts observed **no later than** `as_of`:
- Always use `clawock analyze-us` / `clawock analyze-hk` / `clawock us-quotes` / `clawock fetch-peers` for prices rather than ad-hoc web scraping.
- Prioritize primary filings (`clawock filings` for SEC EDGAR, HKEX disclosures, issuer IR) over commentary.
- Collect both supporting and genuine opposing evidence. Report failed/rate-limited feeds as unavailable; never guess missing figures.

### Step 3 — Write `decision.json` at the workspace root

Artifact paths resolve against the **workspace root**, not `.clawock/work/<run_id>/`. Produce a strict `investment-decision` v1.1.0 artifact (inspect schema any time via `clawock workflow schema investment-decision decision.json`).

### Step 4 — Validate and publish (`run publish`)

```bash
clawock run publish \
  --workspace . \
  --request .clawock/work/<run_id>/request.json \
  --artifact decision.json=decision.json
```

- **If `status: "published"`**: report `status`, `run_id`, `generation_id`, and the concise decision summary, then **stop**. Never edit the receipt, never re-grade the call, and never rewrite `decision.json` after publication.
- **If `status: "rejected"`** (exit code non-zero): inspect `validation_issues[]` (`code`, `message`), fix only the cited defects in `decision.json`, and retry against the **same** `request_file`. Re-run `prepare` only when context documents or the workflow certificate changed.

### Step 5 — Evaluate outcomes and bounded improvement (post-horizon)

Once the horizon elapses, record observed entry/outcome prices and FX in `outcome.json` and run deterministic directional evaluation:

```bash
clawock workflow evaluate investment-decision \
  --decision decision.json \
  --outcome outcome.json \
  --output evaluation.json
```

`evaluation.json` reports directional `decision_value_bps` (`+1` for `buy`/`add`/`hold`, `-1` for `trim`/`sell`/`exit`, `0` for `watch`/`abstain`), not realized portfolio P&L.

To tighten or tune bounded evidence gates from an evaluation or rejection receipt (never editing `SKILL.md` or strategies):

```bash
clawock workflow propose --workspace . --trigger evaluation.json \
  --set min_opposing_evidence=2 \
  --rationale "Single opposing point missed downside catalyst." \
  --expected-effect "Require two independent opposing sources." \
  --output proposal.json

clawock workflow review --proposal proposal.json --decision accepted \
  --reviewer reviewer@example --note "Bounded trial approved." \
  --output review.json

clawock workflow apply --workspace . --proposal proposal.json --review review.json
# Reversible: clawock workflow rollback --workspace . --change-id <change_id>
```

---

## 4. Complete `decision.json` schema (`investment-decision` v1.1.0)

Every object is strict: missing required fields and unknown extra fields are both rejected.

| Field | Type / Allowed Values | Exact Validation Rule |
|---|---|---|
| `schema_version` | integer `1` | Must equal `1`. |
| `workflow` | `{"id": "investment-decision", "version": "1.1.0"}` | Must match the prepared request's workflow `id` and `version`. |
| `decision_id` | non-empty string | Stable caller-chosen ID. |
| `as_of` | ISO-8601 timestamp **with timezone** | Must include offset or `Z` (e.g. `2026-12-26T08:00:00+00:00`). |
| `subject` | `{"ticker", "market", "currency"}` | Non-empty strings (`US`/`USD`, `HK`/`HKD`, etc.). |
| `evidence[]` | array of strict 6-key objects | `id` (unique), `stance` (`supporting` \| `opposing` \| `context`), `summary` (observed fact), `source`, `source_class` (`primary` \| `secondary` \| `market` \| `agent`), `observed_at` (tz-aware ISO-8601, `<= as_of`). |
| `debate.bull_case` | `{"summary", "evidence_ids"}` | Non-empty `summary`; unique existing IDs; must cite at least one `supporting` item. |
| `debate.bear_case` | `{"summary", "evidence_ids"}` | Non-empty `summary`; unique existing IDs; must cite at least one `opposing` item (genuine counterargument, never a strawman). |
| `thesis.statement` | non-empty string | Falsifiable thesis statement. |
| `thesis.confidence` | number in `[0, 1]` | Values above `max_confidence_without_primary_source` (default `0.65`) require a cited `primary` item in `decision.evidence_ids`. |
| `thesis.invalidation_conditions` | non-empty string array | Observable conditions that falsify the thesis. |
| `decision.action` | enum | `buy`, `add`, `hold`, `watch`, `trim`, `sell`, `exit`, or `abstain`. |
| `decision.rationale` | non-empty string | Evidence-backed rationale. |
| `decision.evidence_ids` | non-empty unique string array | All referenced IDs must exist in `evidence[]`. |
| `decision.order` | `null` OR strict 8-key object | `null` for `hold`/`watch`/`abstain`; required object for `buy`/`add` (`side: "buy"`) and `trim`/`sell`/`exit` (`side: "sell"`). |

### Order arithmetic invariants (`decision.order`)

Required exact 8 keys (positive finite decimals; string decimals avoid floating-point rounding bugs): `side`, `quantity`, `unit_price`, `quote_currency` (must equal `subject.currency`), `gross_amount_quote`, `base_currency`, `fx_quote_to_base` (must equal `1` when `quote_currency == base_currency`), `gross_amount_base`.

Python reconciles both identities to the cent (`ROUND_HALF_UP`):
- `gross_amount_quote == quantity * unit_price`
- `gross_amount_base == gross_amount_quote * fx_quote_to_base`

### Example A — `watch` decision (`order: null`)

```json
{
  "schema_version": 1,
  "workflow": {"id": "investment-decision", "version": "1.1.0"},
  "decision_id": "example-watch-2026-12-26",
  "as_of": "2026-12-26T08:00:00+00:00",
  "subject": {"ticker": "EXAMPLE", "market": "US", "currency": "USD"},
  "evidence": [
    {
      "id": "filing-growth",
      "stance": "supporting",
      "summary": "Latest 10-Q revenue rose 18% YoY with positive free cash flow.",
      "source": "SEC Form 10-Q filing",
      "source_class": "primary",
      "observed_at": "2026-12-26T07:30:00+00:00"
    },
    {
      "id": "valuation-risk",
      "stance": "opposing",
      "summary": "Forward multiple sits above its five-year range while gross margin slipped 90 bps.",
      "source": "market data snapshot",
      "source_class": "market",
      "observed_at": "2026-12-26T07:45:00+00:00"
    }
  ],
  "debate": {
    "bull_case": {
      "summary": "Primary-filing growth and cash flow confirm durable demand.",
      "evidence_ids": ["filing-growth"]
    },
    "bear_case": {
      "summary": "Elevated valuation and margin pressure leave inadequate margin of safety.",
      "evidence_ids": ["valuation-risk"]
    }
  },
  "thesis": {
    "statement": "Business momentum is positive, but current price does not compensate for margin risk.",
    "confidence": 0.7,
    "invalidation_conditions": [
      "Gross margin recovers above prior-year peak in the next 10-Q",
      "Valuation compresses 15% without negative earnings revision"
    ]
  },
  "decision": {
    "action": "watch",
    "rationale": "Opposing valuation and margin evidence blocks entry despite filed growth.",
    "evidence_ids": ["filing-growth", "valuation-risk"],
    "order": null
  }
}
```

### Example B — `add` decision with reconciled order & FX

```json
{
  "schema_version": 1,
  "workflow": {"id": "investment-decision", "version": "1.1.0"},
  "decision_id": "example-add-hk-2026-12-26",
  "as_of": "2026-12-26T08:00:00+00:00",
  "subject": {"ticker": "0700", "market": "HK", "currency": "HKD"},
  "evidence": [
    {
      "id": "hkex-interim-filing",
      "stance": "supporting",
      "summary": "Interim filing reported operating margin expansion and net cash growth.",
      "source": "HKEX interim results announcement",
      "source_class": "primary",
      "observed_at": "2026-12-26T07:15:00+00:00"
    },
    {
      "id": "macro-beta-risk",
      "stance": "opposing",
      "summary": "HSTECH volatility remains elevated and sector policy headlines can compress multiples quickly.",
      "source": "market data snapshot",
      "source_class": "market",
      "observed_at": "2026-12-26T07:40:00+00:00"
    }
  ],
  "debate": {
    "bull_case": {
      "summary": "Filed operating leverage and net cash support a measured starter add.",
      "evidence_ids": ["hkex-interim-filing"]
    },
    "bear_case": {
      "summary": "Index volatility and macro headline risk can drive swift drawdowns.",
      "evidence_ids": ["macro-beta-risk"]
    }
  },
  "thesis": {
    "statement": "Primary-filing margin improvement justifies a bounded board-lot add with an explicit invalidation floor.",
    "confidence": 0.72,
    "invalidation_conditions": [
      "Next filing reports negative YoY revenue growth",
      "Close falls below 200-day moving average on expanding volume"
    ]
  },
  "decision": {
    "action": "add",
    "rationale": "Primary evidence supports quality; sizing to 200 shares bounds downside against sector volatility.",
    "evidence_ids": ["hkex-interim-filing", "macro-beta-risk"],
    "order": {
      "side": "buy",
      "quantity": "200",
      "unit_price": "390.00",
      "quote_currency": "HKD",
      "gross_amount_quote": "78000.00",
      "base_currency": "USD",
      "fx_quote_to_base": "0.128205",
      "gross_amount_base": "9999.99"
    }
  }
}
```

---

## 5. Validator error codes and troubleshooting

| Error `code` | Cause | Repair action |
|---|---|---|
| `missing_decision_artifact` / `unexpected_workflow_artifact` | Missing `decision.json` or extra artifact passed on a pinned workflow. | Supply only `--artifact decision.json=decision.json`. |
| `invalid_decision_json` | Invalid JSON syntax. | Verify via `python3 -m json.tool decision.json`. |
| `missing_fields` / `unknown_fields` | Missing required key or unallowed extra key. | Match `clawock workflow schema investment-decision decision.json` exactly. |
| `workflow_mismatch` | `workflow.id` or `workflow.version` disagrees with `request.json`. | Copy `workflow` block directly from `request.json`. |
| `invalid_timestamp` / `future_evidence` | Missing timezone or `observed_at > as_of`. | Use tz-aware ISO-8601 timestamps and ensure `observed_at <= as_of`. |
| `insufficient_supporting_evidence` / `insufficient_opposing_evidence` | Below `min_supporting_evidence` or `min_opposing_evidence`. | Add verified evidence items with the required `stance`. |
| `unsupported_bull_case` / `unsupported_bear_case` | Debate case lacks a citation to matching stance (`supporting` / `opposing`). | Cite real supporting IDs in `bull_case` and opposing IDs in `bear_case`. |
| `missing_evidence_reference` / `duplicate_evidence_reference` | Unknown or duplicated ID in `evidence_ids`. | Fix ID typos and deduplicate arrays. |
| `confidence_without_primary_source` | `thesis.confidence > 0.65` (or configured cap) without a cited `primary` item in `decision.evidence_ids`. | Cite a verified `primary` filing/announcement or lower confidence `<= cap`. |
| `missing_invalidation` | Empty `thesis.invalidation_conditions`. | Provide concrete, observable falsification conditions. |
| `missing_order` / `unexpected_order` / `order_action_mismatch` | Order presence or `side` conflicts with `decision.action`. | Set `order: null` for `hold`/`watch`/`abstain`, or matching `buy`/`sell` object otherwise. |
| `quote_currency_mismatch` / `same_currency_fx_mismatch` | `order.quote_currency != subject.currency`, or same-currency FX != `1`. | Align currencies and set `fx_quote_to_base: "1"` when currencies match. |
| `gross_amount_mismatch` / `fx_amount_mismatch` | Cent-rounded arithmetic mismatch. | Recompute with `Decimal(..., ROUND_HALF_UP)` to 2 decimal places. |

---

## 6. Full Clawock CLI toolkit (beyond `decision.json`)

`clawock 0.5.2` ships **91 installed commands** (79 subcommands under `clawock --help` + 12 `clawock-*` standalone scripts). Use them directly from Codex's shell tool:

| Workflow area | Verified CLI commands |
|---|---|
| **HK & US quotes + technicals** | `clawock analyze-hk [--no-news \| --dry-run]`, `clawock analyze-us [--no-news]`, `clawock us-quotes <TICKER>`, `clawock fetch-peers`, `clawock daily-bars`, `clawock benchmark` |
| **Filings, fundamentals & news** | `clawock filings <TICKER> [--filings 10-K,10-Q --financials --form4 --13f --json]`, `clawock fundamentals <TICKER> [--indicators \| --statements income]`, `clawock em-news`, `clawock catalysts`, `clawock live-sources`, `clawock web-search "<query>" --providers deepseek --days 3`, `clawock macro`, `clawock sentiment`, `clawock discover-stocks` |
| **Book accounting & FX** | `clawock fx [--json \| --convert AMT FROM TO]`, `clawock reconcile [--dry-run --path portfolio.json]`, `clawock integrity`, `clawock cash`, `clawock realized`, `clawock aggregates`, `clawock doctor --json` |
| **Portfolio risk & factors** | `clawock portfolio-risk`, `clawock regime`, `clawock quant`, `clawock quant-review`, `clawock cross-factor`, `clawock peer-residual`, `clawock t0`, `clawock t0-review`, `clawock watch-list`, `clawock risk` |
| **Research gates & artifacts** | `clawock entry-gate validate\|assess <file>`, `clawock earnings validate\|review\|promises\|thesis-evidence <file>`, `clawock thesis drift <old> <new>`, `clawock research --check`, `clawock research-inbox list\|set`, `clawock provenance` |
| **Strategy plugins & backtests** | `clawock strategy-lab list\|sources\|optimize\|record\|ledger\|evolution\|row-edits\|verify\|intraday-study\|intraday-replay`, `clawock evaluate-hstech-regime`, `clawock evaluate-us-leverage`, `clawock evaluate-combined-regime`, `clawock validate-regime-dial`, `clawock evaluate-methods`, `clawock signal-panel` |
| **Ledger settlement & audit** | `clawock record`, `clawock mark-followed [--list \| <id> \| --no <id>]`, `clawock audit-resettle [--write]`, `clawock decision-audit`, `clawock shadow`, `clawock scorecard-provenance --check` |
| **Profiles & scheduled harness** | `clawock profile <profile.json>`, `clawock calendar`, `clawock brief preflight\|postflight`, `clawock report-pipeline`, `clawock report-run`, `clawock lint-reports`, `clawock dashboard-build`, `clawock decision-map` |

### Record conversation verdicts into the shared ledger

Every actionable verdict given in Codex chat belongs in `memory/decisions.jsonl` via `clawock record --source codex` (never edit JSONL by hand):

```bash
clawock record --source codex \
  --subject 00700 --market HK --currency HKD \
  --action watch --confidence 0.65 --driven-by fundamental \
  --bull "Operating margin expanded in latest interim filing." \
  --bear "Sector volatility elevated; valuation near upper historical band." \
  --thesis "Quality intact; wait for cleaner risk/reward before adding." \
  --invalidation "Close below 200-day moving average" \
  --invalidation "Next quarter revenue turns negative YoY" \
  --emotion calm --note "Avoiding chase after multi-session rally"
```

Note: `--market` defaults to `HK` and `--currency` defaults to `HKD`; always pass `--market US --currency USD` explicitly for US equities.

### Codex and optional host-side workbench modules

When running Codex on a host with a `KCNyu/clawock` repository checkout:
- **Shared memory** (`ops/host/shared-memory/`): Codex shares the same Markdown memory store as Claude Code, OpenCode, DSH, and Antigravity via `memory.py` and `memctl` (keeping Codex's native `memories = false` in `~/.codex/config.toml` so `memctl` owns recall and write attribution; optional `UserPromptSubmit` hook via `memctl hook codex-prompt`).
- **Multi-agent dispatch** (`ops/host/agent-dispatch/`): `dispatch.sh codex` supervises background Codex tasks with `mandate.json`, quota waits, `questions`/`answer`, and immutable `--context-file` bundles.

---

## 7. Non-negotiable boundaries

1. **Human executes orders.** clawock analyzes and proposes; it never submits brokerage orders.
2. **Python settles and reconciles.** Never edit published receipts, never self-grade past calls, and never write `memory/decisions.jsonl` directly.
3. **Swap harnesses freely.** The same workspace and contract work identically across Claude Code, Codex, OpenClaw, Antigravity, DSH, and plain CLI.
4. **Disclose missing data.** Report failed feeds, stale quotes, or absent filings explicitly; never substitute guesses or mix HKD and USD without a dated FX rate.

---

## 8. Quick verification checklist

```bash
clawock --version                                         # expect 0.5.2
clawock doctor --workspace . --json                       # verify workspace files
clawock workflow show investment-decision                 # verify workflow gates
clawock workflow schema investment-decision decision.json # verify strict JSON Schema
clawock reconcile --dry-run --path portfolio.json         # if portfolio.json exists
```
