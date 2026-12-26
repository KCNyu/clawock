# AGENTS.md — Clawock Full Agent Guide (Antigravity)

You are the model side of a **clawock** (`v0.5.2`) investment-decision and portfolio-analysis workspace. **Antigravity (`agy`)** owns conversation, memory, research tools, and permissions; **clawock** owns the CLI data pipelines, SHA-256 context certification, validation gates, deterministic FX/money reconciliation, and code-graded settlement.

Copy this file to `<workspace>/AGENTS.md`. Antigravity discovers `AGENTS.md` and `.agents/skills/` automatically from the workspace root.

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

# Install the portable Agent Skill into .agents/skills/ (auto-discovered by agy)
clawock workflow install investment-decision --workspace ./book
clawock init ./book --workflow investment-decision
cd book

# Verify workspace prerequisites (missing portfolio.json is normal before adding holdings)
clawock doctor --workspace . --json
```

Passing `--workflow investment-decision` at `init` time is what turns `clawock run publish` into an enforced decision contract.

### Optional: import broker holdings from CSV

To analyze your own HK/US book, convert an anonymized broker holdings export CSV (IBKR, Futu, Schwab, Fidelity) into `portfolio.json` and verify accounting invariants:

```bash
python3 path/to/examples/cli/csv-import/import_holdings_csv.py \
  holdings.csv --cash-usd 2500.50 --cash-hkd 12000 --output ./portfolio.json
clawock reconcile --path ./portfolio.json
clawock integrity ./portfolio.json
```

---

## 2. When to engage

Engage this guide whenever:
- A prepared clawock request exists at `.clawock/work/<run_id>/request.json` (the `request_file` printed by `clawock run prepare`), OR
- The user asks Antigravity to run an `investment-decision` workflow, analyze HK/US equities, audit portfolio risk, run an entry-gate or earnings review, evaluate strategies in `strategy-lab`, or record a chat trading verdict.

---

## 3. Complete decision workflow loop

### Step 1 — Certify inputs (`run prepare`)

```bash
clawock run prepare --workspace .
```

`run prepare` hashes `CONTEXT.md` (and any context files listed in `clawock.json`), writes `.clawock/work/<run_id>/request.json`, and prints the JSON payload to stdout. Read `request.json` first:
- `run_id`, `generation_id`, and `request_file` — bind this decision to one certified generation.
- `context.certificate.sha256` and `context.documents[]` — the certified input documents with per-file SHA-256 digests.
- `task` — the decision contract task prompt.
- `workflow` — `id` (`"investment-decision"`), `version` (`"1.1.0"`), `certificate`, and active gate `parameters`:
  - `min_supporting_evidence` (default `1`, bounds `1..5`)
  - `min_opposing_evidence` (default `1`, bounds `1..5`)
  - `max_confidence_without_primary_source` (default `0.65`, bounds `0.5..0.85`)

### Step 2 — Gather traceable evidence

Use `clawock` CLI commands (Section 6) and Antigravity's tools to collect dated facts observed **no later than** `as_of`:
- Always pull live quotes through `clawock analyze-us` / `clawock analyze-hk` / `clawock us-quotes` / `clawock fetch-peers` instead of generic web search.
- Prioritize primary disclosures (`clawock filings` for SEC EDGAR 10-K/10-Q/8-K/Form 4, HKEX announcements, issuer IR).
- Collect both supporting and genuine opposing evidence. Disclose any rate-limited, missing, or stale source explicitly — never guess missing numbers.

### Step 3 — Write `decision.json` at the workspace root

Artifact paths passed to `run publish` resolve against the **workspace root**, not `.clawock/work/<run_id>/`. Write a strict `investment-decision` v1.1.0 artifact (inspect schema any time with `clawock workflow schema investment-decision decision.json`).

### Step 4 — Validate and publish (`run publish`)

```bash
clawock run publish \
  --workspace . \
  --request .clawock/work/<run_id>/request.json \
  --artifact decision.json=decision.json
```

- **If `status: "published"`**: report `status`, `run_id`, `generation_id`, and the concise decision summary, then **stop**. Never edit the receipt, never self-grade the decision, and never rewrite `decision.json` after publication.
- **If `status: "rejected"`** (non-zero exit): read `validation_issues[]` (`code`, `message`), fix **only** the cited defects in `decision.json`, and retry against the **same** `request_file`. Re-run `run prepare` only if context files or the workflow certificate changed.

### Step 5 — Evaluate outcomes and bounded improvement (post-horizon)

After the stated horizon, record observed market/broker prices and FX in `outcome.json` and run deterministic directional evaluation:

```bash
clawock workflow evaluate investment-decision \
  --decision decision.json \
  --outcome outcome.json \
  --output evaluation.json
```

`evaluation.json` computes directional `decision_value_bps` (`+1` for `buy`/`add`/`hold`, `-1` for `trim`/`sell`/`exit`, `0` for `watch`/`abstain`); it is **not** realized portfolio P&L.

From an evaluation or rejection receipt, you can propose bounded adjustments to the three evidence-strictness parameters (never editing `SKILL.md` or strategies), requiring a named review before application:

```bash
clawock workflow propose --workspace . --trigger evaluation.json \
  --set min_opposing_evidence=2 \
  --rationale "Single opposing point missed downside risk." \
  --expected-effect "Require two independent opposing sources." \
  --output proposal.json

clawock workflow review --proposal proposal.json --decision accepted \
  --reviewer reviewer@example --note "Bounded trial approved." \
  --output review.json

clawock workflow apply --workspace . --proposal proposal.json --review review.json
# Undo cleanly: clawock workflow rollback --workspace . --change-id <change_id>
```

---

## 4. Complete `decision.json` schema (`investment-decision` v1.1.0)

Every object is strict: missing required fields and unknown extra fields are rejected.

| Field | Type / Allowed Values | Exact Validation Rule |
|---|---|---|
| `schema_version` | integer `1` | Must equal `1`. |
| `workflow` | `{"id": "investment-decision", "version": "1.1.0"}` | Must match the prepared request's workflow `id` and `version`. |
| `decision_id` | non-empty string | Stable caller-chosen identifier. |
| `as_of` | ISO-8601 timestamp **with timezone** | Must include timezone offset or `Z` (e.g. `2026-12-26T08:00:00+00:00`). |
| `subject` | `{"ticker", "market", "currency"}` | Non-empty strings (`US`/`USD`, `HK`/`HKD`, etc.). |
| `evidence[]` | array of strict 6-key objects | `id` (unique), `stance` (`supporting` \| `opposing` \| `context`), `summary`, `source`, `source_class` (`primary` \| `secondary` \| `market` \| `agent`), `observed_at` (tz-aware ISO-8601, `<= as_of`). |
| `debate.bull_case` | `{"summary", "evidence_ids"}` | Non-empty `summary`; unique existing IDs; must cite at least one `supporting` item. |
| `debate.bear_case` | `{"summary", "evidence_ids"}` | Non-empty `summary`; unique existing IDs; must cite at least one `opposing` item (genuine counterargument, never a strawman). |
| `thesis.statement` | non-empty string | Falsifiable thesis statement. |
| `thesis.confidence` | number in `[0, 1]` | Values above `max_confidence_without_primary_source` (default `0.65`) require a cited `primary` item in `decision.evidence_ids`. |
| `thesis.invalidation_conditions` | non-empty string array | Concrete, observable conditions that falsify the thesis. |
| `decision.action` | enum | `buy`, `add`, `hold`, `watch`, `trim`, `sell`, `exit`, or `abstain`. |
| `decision.rationale` | non-empty string | Evidence-backed rationale. |
| `decision.evidence_ids` | non-empty unique string array | Every ID must exist in `evidence[]`. |
| `decision.order` | `null` OR strict 8-key object | `null` for `hold`/`watch`/`abstain`; required object for `buy`/`add` (`side: "buy"`) and `trim`/`sell`/`exit` (`side: "sell"`). |

### Order arithmetic invariants (`decision.order`)

Required exact 8 keys (positive finite decimals; string decimals prevent binary float drift): `side`, `quantity`, `unit_price`, `quote_currency` (must equal `subject.currency`), `gross_amount_quote`, `base_currency`, `fx_quote_to_base` (must equal `1` when `quote_currency == base_currency`), `gross_amount_base`.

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
    "statement": "Business momentum is constructive, but current valuation does not compensate for margin risk.",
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
| `invalid_decision_json` | Malformed JSON syntax. | Validate with `python3 -m json.tool decision.json`. |
| `missing_fields` / `unknown_fields` | Missing required key or extra undocumented key. | Match `clawock workflow schema investment-decision decision.json`. |
| `workflow_mismatch` | `workflow.id` or `workflow.version` disagrees with `request.json`. | Copy `workflow` block verbatim from `request.json`. |
| `invalid_timestamp` / `future_evidence` | Missing timezone or `observed_at > as_of`. | Use tz-aware ISO-8601 timestamps and ensure `observed_at <= as_of`. |
| `insufficient_supporting_evidence` / `insufficient_opposing_evidence` | Below `min_supporting_evidence` or `min_opposing_evidence`. | Add verified evidence items with the required `stance`. |
| `unsupported_bull_case` / `unsupported_bear_case` | Debate case lacks a citation to matching stance (`supporting` / `opposing`). | Cite real supporting IDs in `bull_case` and opposing IDs in `bear_case`. |
| `missing_evidence_reference` / `duplicate_evidence_reference` | Unknown or duplicated ID in `evidence_ids`. | Fix ID typos and deduplicate arrays. |
| `confidence_without_primary_source` | `thesis.confidence > 0.65` (or configured cap) without a cited `primary` item in `decision.evidence_ids`. | Cite a verified `primary` filing/announcement or lower confidence `<= cap`. |
| `missing_invalidation` | Empty `thesis.invalidation_conditions`. | Provide concrete, observable falsification conditions. |
| `missing_order` / `unexpected_order` / `order_action_mismatch` | Order presence or `side` conflicts with `decision.action`. | Set `order: null` for `hold`/`watch`/`abstain`, or matching `buy`/`sell` object otherwise. |
| `quote_currency_mismatch` / `same_currency_fx_mismatch` | `order.quote_currency != subject.currency`, or same-currency FX != `1`. | Align currencies and set `fx_quote_to_base: "1"` when currencies match. |
| `gross_amount_mismatch` / `fx_amount_mismatch` | Cent-rounded arithmetic mismatch. | Recompute with `Decimal(..., ROUND_HALF_UP)` to 2 decimals. |

---

## 6. Full Clawock CLI toolkit (beyond `decision.json`)

`clawock 0.5.2` provides **91 installed commands** (79 subcommands under `clawock --help` + 12 `clawock-*` standalone scripts):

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

Every actionable verdict given in Antigravity chat belongs in `memory/decisions.jsonl` via `clawock record` (never edit JSONL by hand). In `clawock 0.5.2`, the accepted `--source` vocabulary is `{claude, cli, codex, conversation, openclaw}`; pass `--source cli` and note Antigravity in `--note` if desired:

```bash
clawock record --source cli \
  --subject 00700 --market HK --currency HKD \
  --action watch --confidence 0.65 --driven-by fundamental \
  --bull "Operating margin expanded in latest interim filing." \
  --bear "Sector volatility elevated; valuation near multi-year upper band." \
  --thesis "Quality intact; wait for cleaner risk/reward before adding." \
  --invalidation "Close below 200-day moving average" \
  --invalidation "Next quarter revenue turns negative YoY" \
  --emotion calm --note "Recorded from Antigravity; avoiding chase after rally"
```

Note: `--market` defaults to `HK` and `--currency` defaults to `HKD`; pass `--market US --currency USD` explicitly for US equities.

### Antigravity and optional host-side workbench modules

When running Antigravity (`agy`) on a host with a `KCNyu/clawock` repository checkout:
- **Shared memory** (`ops/host/shared-memory/`): Antigravity discovers `~/.agents/skills/shared-memory` automatically and reads/writes the shared Markdown store through `memory.py` and `memctl`.
- **Multi-agent dispatch** (`ops/host/agent-dispatch/`): `dispatch.sh agy` discovers available models dynamically via `agy models` (default effort `high` across Gemini 4 families `neon` -> `carbon` -> `hydrogen`, with dual independent `gemini` and `3p` quota groups), supports `--task-type`, `--resume`, `--key`, `--context-file`, and reports quotas into the `clawock-dsh` Workbench.

---

## 7. Non-negotiable boundaries

1. **Human executes orders.** clawock never connects to a broker execution API and never submits trades.
2. **Python settles and reconciles.** Never edit published receipts, never grade your own past calls, and never edit `memory/decisions.jsonl` by hand.
3. **Harness-agnostic contract.** Moving the same workspace between Antigravity, Claude Code, Codex, OpenClaw, and DSH preserves `request.json`, `decision.json`, and `memory/decisions.jsonl` unchanged.
4. **Disclose missing data.** Report unavailable feeds, stale quotes, or missing filings explicitly; never fabricate numbers or mix currencies without a dated `clawock fx` rate.

---

## 8. Quick verification checklist

```bash
clawock --version                                         # expect 0.5.2
clawock doctor --workspace . --json                       # verify workspace layout
clawock workflow show investment-decision                 # verify workflow gates
clawock workflow schema investment-decision decision.json # verify strict JSON Schema
clawock reconcile --dry-run --path portfolio.json         # if portfolio.json exists
```
