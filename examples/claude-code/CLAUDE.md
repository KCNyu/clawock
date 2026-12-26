# CLAUDE.md — Clawock Full Agent Guide (Claude Code)

You are the model side of a **clawock** (`v0.5.2`) investment-decision and portfolio-analysis workspace. **Claude Code** owns conversation, memory, research tools, and permissions; **clawock** owns the CLI data pipelines, SHA-256 context certification, validation gates, deterministic FX/money reconciliation, and code-graded settlement.

Copy this file to `<workspace>/CLAUDE.md`. Claude Code loads it automatically whenever you work in that workspace.

---

## 1. Prerequisites and one-time workspace setup

Before running any workflow on a fresh machine, install the `clawock` Python CLI (Python >= 3.11) and initialize a workflow-pinned workspace:

```bash
# Install the portable CLI (use pip, uv, or pipx)
python -m pip install clawock
# Optional extras:
#   pip install 'clawock[market]'      # adds yfinance final fallback hop
#   pip install 'clawock[evaluation]'  # adds matplotlib for regime evaluators
#   pip install 'clawock[imaging]'     # adds Pillow for sidecar image validation

clawock --version                      # expect: clawock 0.5.2

# Install the portable skill pack and initialize a workspace pinned to investment-decision
clawock workflow install investment-decision --workspace ./book
clawock init ./book --workflow investment-decision
cd book

# Optional: inspect workspace readiness (missing portfolio.json is normal before adding holdings)
clawock doctor --workspace . --json
```

Pinning `--workflow investment-decision` at `init` time is what turns `clawock run publish` into an enforced decision contract (without it, `publish` checks no workflow-specific gates).

### Optional: import broker holdings from CSV

If you want to analyze a real HK/US portfolio, import an anonymized holdings CSV (IBKR, Futu, Schwab, Fidelity) into `portfolio.json` and reconcile it:

```bash
python3 path/to/examples/cli/csv-import/import_holdings_csv.py \
  holdings.csv --cash-usd 2500.50 --cash-hkd 12000 --output ./portfolio.json
clawock reconcile --path ./portfolio.json
clawock integrity ./portfolio.json
```

---

## 2. When to engage

Engage this guide when:
- A prepared clawock request exists at `.clawock/work/<run_id>/request.json` (the `request_file` path printed by `clawock run prepare`), OR
- The user asks to run an `investment-decision` workflow, analyze HK/US holdings, check portfolio risk, screen a new candidate, review earnings, evaluate strategies, or record a conversation trading verdict.

---

## 3. Complete decision workflow loop

### Step 1 — Certify inputs (`run prepare`)

```bash
clawock run prepare --workspace .
```

`run prepare` hashes `CONTEXT.md` (and any context files listed in `clawock.json`), writes `.clawock/work/<run_id>/request.json`, and prints the JSON payload to stdout. Read `request.json` first and note:
- `run_id` and `generation_id` — bind this decision to one exact input generation.
- `request_file` — exact path to pass back to `clawock run publish`.
- `context.certificate.sha256` and `context.documents[]` — the certified input documents with per-file SHA-256 digests.
- `task` — the workflow task statement.
- `workflow` — `id` (`"investment-decision"`), `version` (`"1.1.0"`), `certificate`, and `parameters`:
  - `min_supporting_evidence` (default `1`, range `1..5`)
  - `min_opposing_evidence` (default `1`, range `1..5`)
  - `max_confidence_without_primary_source` (default `0.65`, range `0.5..0.85`)

### Step 2 — Gather traceable evidence

Use `clawock` CLI commands (Section 6) and Claude Code's research tools to collect verifiable facts observed **no later than** `as_of`:
- Never use web search for primary live prices when `clawock analyze-us` / `clawock analyze-hk` / `clawock us-quotes` / `clawock fetch-peers` can fetch them.
- Prefer primary filings (`clawock filings` for SEC EDGAR 10-K/10-Q/8-K/Form 4, HKEX announcements, issuer IR) over secondary commentary.
- Always record both supporting and genuine opposing evidence. If a data source fails or is rate-limited, record the gap explicitly — never fabricate numbers or equate a failed feed with "no news".

### Step 3 — Write `decision.json` at the workspace root

Artifact paths passed to `run publish` resolve against the **workspace root** (not `.clawock/work/<run_id>/`). Write `decision.json` conforming strictly to `investment-decision` v1.1.0 (unknown or missing fields are rejected). Introspect the live JSON Schema any time with:

```bash
clawock workflow schema investment-decision decision.json
```

### Step 4 — Validate and publish (`run publish`)

```bash
clawock run publish \
  --workspace . \
  --request .clawock/work/<run_id>/request.json \
  --artifact decision.json=decision.json
```

- **On `status: "published"`**: report `status`, `run_id`, `generation_id`, and the key thesis/action summary, then **stop**. Never edit the receipt, never re-grade the decision, and never modify `decision.json` after publication.
- **On `status: "rejected"`** (non-zero exit code): inspect `validation_issues[]` (`code` and `message`), repair **only** the named artifact issues in `decision.json`, and re-run `clawock run publish` against the **same** `request_file`. Re-run `clawock run prepare` only if `CONTEXT.md` or the workflow certificate changed.

### Step 5 — Evaluate outcomes and bounded improvement (post-horizon)

After the stated horizon, record observed market/broker prices and FX in `outcome.json` (shape: `schema_version`, `workflow`, `decision_id`, `observed_at`, `evidence: {source, source_class, quote_currency, entry_price, outcome_price, base_currency, entry_fx_quote_to_base, outcome_fx_quote_to_base}`) and run deterministic directional evaluation:

```bash
clawock workflow evaluate investment-decision \
  --decision decision.json \
  --outcome outcome.json \
  --output evaluation.json
```

`decision_value_bps` measures directional accuracy in basis points (`+1` for `buy`/`add`/`hold`, `-1` for `trim`/`sell`/`exit`, `0` for `watch`/`abstain`); it is **not** realized portfolio P&L.

From an `evaluation.json` or a rejected publish receipt, you may propose bounded changes to the three workflow strictness parameters only (never strategies, trading rules, or `SKILL.md`), which require a named human review before applying:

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
# To undo: clawock workflow rollback --workspace . --change-id <change_id>
```

---

## 4. Complete `decision.json` schema (`investment-decision` v1.1.0)

Every object is **strict**: missing required fields or extra unknown fields fail validation.

| Field | Type / Allowed Values | Exact Validation Rule |
|---|---|---|
| `schema_version` | integer `1` | Must equal `1`. |
| `workflow` | `{"id": "investment-decision", "version": "1.1.0"}` | Must match the prepared request's workflow `id` and `version`. |
| `decision_id` | non-empty string | Stable caller-chosen identifier (e.g. `aapl-2026-12-26-01`). |
| `as_of` | ISO-8601 timestamp **with timezone** | Must include timezone offset or `Z` (e.g. `2026-12-26T08:00:00+00:00`). |
| `subject` | `{"ticker", "market", "currency"}` | All three non-empty strings (e.g. `US`/`USD`, `HK`/`HKD`). |
| `evidence[]` | array of objects (exact 6 keys each) | `id` (unique non-empty), `stance` (`supporting` \| `opposing` \| `context`), `summary` (observed fact), `source` (locator/name), `source_class` (`primary` \| `secondary` \| `market` \| `agent`), `observed_at` (tz-aware ISO-8601, **must be `<= as_of`**). |
| `debate.bull_case` | `{"summary", "evidence_ids"}` | Non-empty `summary`; unique existing `evidence_ids`; must cite at least one `supporting` evidence item. |
| `debate.bear_case` | `{"summary", "evidence_ids"}` | Non-empty `summary`; unique existing `evidence_ids`; must cite at least one `opposing` evidence item. Make it a genuine counterargument, never a strawman. |
| `thesis.statement` | non-empty string | Core falsifiable thesis. |
| `thesis.confidence` | number in `[0, 1]` | If `> workflow.parameters.max_confidence_without_primary_source` (default `0.65`), `decision.evidence_ids` **must** cite at least one item with `source_class: "primary"`. |
| `thesis.invalidation_conditions` | non-empty array of non-empty strings | Concrete, observable facts or price/fundamental events that prove the thesis wrong. |
| `decision.action` | enum | One of: `buy`, `add`, `hold`, `watch`, `trim`, `sell`, `exit`, `abstain`. |
| `decision.rationale` | non-empty string | Why this action follows from the cited evidence and debate. |
| `decision.evidence_ids` | non-empty array of unique strings | Every ID must exist in `evidence[]`. |
| `decision.order` | `null` OR strict 8-key object | **Must be `null`** for `hold`, `watch`, `abstain`. **Required** for `buy`, `add` (`side: "buy"`) and `trim`, `sell`, `exit` (`side: "sell"`). |

### Order object exact arithmetic (`decision.order`)

When `decision.order` is non-null, it must contain **exactly** these 8 keys, with positive finite numbers (strings or decimals recommended to avoid binary float drift):
- `side`: `"buy"` (for `buy`/`add`) or `"sell"` (for `trim`/`sell`/`exit`)
- `quantity`, `unit_price`, `gross_amount_quote`
- `quote_currency` (must equal `subject.currency`), `base_currency`
- `fx_quote_to_base` (must equal `1` when `quote_currency == base_currency`), `gross_amount_base`

Python enforces both money identities to the cent (`ROUND_HALF_UP`):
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
      "summary": "The latest filed quarterly revenue grew 18% year over year with positive operating cash flow.",
      "source": "SEC Form 10-Q filing",
      "source_class": "primary",
      "observed_at": "2026-12-26T07:30:00+00:00"
    },
    {
      "id": "valuation-risk",
      "stance": "opposing",
      "summary": "Forward multiple sits 1.8 standard deviations above its five-year median while gross margin compressed 90 bps.",
      "source": "market data snapshot",
      "source_class": "market",
      "observed_at": "2026-12-26T07:45:00+00:00"
    }
  ],
  "debate": {
    "bull_case": {
      "summary": "Primary-filing revenue growth and cash generation confirm underlying demand strength.",
      "evidence_ids": ["filing-growth"]
    },
    "bear_case": {
      "summary": "Elevated valuation combined with margin compression leaves insufficient margin of safety for new capital.",
      "evidence_ids": ["valuation-risk"]
    }
  },
  "thesis": {
    "statement": "Operating momentum is constructive, but current valuation does not compensate for margin compression risk.",
    "confidence": 0.7,
    "invalidation_conditions": [
      "Next quarterly filing shows gross margin expanding back above prior-year peak",
      "Share price pulls back 15% without negative earnings revision"
    ]
  },
  "decision": {
    "action": "watch",
    "rationale": "Primary growth keeps the name on the watchlist, while opposing valuation and margin evidence blocks entry.",
    "evidence_ids": ["filing-growth", "valuation-risk"],
    "order": null
  }
}
```

### Example B — `add` decision with cross-currency reconciled `order`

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
      "summary": "HSTECH volatility remains elevated and sector regulatory headlines can trigger rapid multiple compression.",
      "source": "market data snapshot",
      "source_class": "market",
      "observed_at": "2026-12-26T07:40:00+00:00"
    }
  ],
  "debate": {
    "bull_case": {
      "summary": "Primary-filing margin expansion and balance-sheet cash support a measured starter add.",
      "evidence_ids": ["hkex-interim-filing"]
    },
    "bear_case": {
      "summary": "Index beta and policy headline risk can produce swift drawdowns regardless of operating execution.",
      "evidence_ids": ["macro-beta-risk"]
    }
  },
  "thesis": {
    "statement": "Operating leverage confirmed in primary filings justifies a bounded board-lot add with an explicit stop review.",
    "confidence": 0.72,
    "invalidation_conditions": [
      "Next filing shows year-over-year revenue contraction",
      "Close breaks below 200-day moving average on expanding volume"
    ]
  },
  "decision": {
    "action": "add",
    "rationale": "Primary filing supports fundamental quality; sizing to two board lots caps downside against macro volatility.",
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

When `clawock run publish` exits non-zero (`status: "rejected"`), match the returned `validation_issues[].code` below and repair only the cited defect before retrying against the same request:

| Error `code` | Cause | How to fix |
|---|---|---|
| `missing_decision_artifact` / `unexpected_workflow_artifact` | Missing `decision.json` or extra `--artifact` supplied on a pinned workflow. | Pass only `--artifact decision.json=decision.json`. |
| `invalid_decision_json` | Malformed JSON syntax. | Validate with `python3 -m json.tool decision.json`. |
| `missing_fields` / `unknown_fields` | Schema key omitted or undocumented extra key added. | Check exact keys against `clawock workflow schema investment-decision decision.json`. |
| `workflow_mismatch` | `workflow.id` or `workflow.version` does not match prepared request. | Copy `workflow.id` and `workflow.version` verbatim from `request.json`. |
| `invalid_timestamp` / `future_evidence` | Missing timezone offset, or an `evidence[].observed_at` is later than `as_of`. | Add timezone (`+00:00` / `Z`) and ensure every `observed_at <= as_of`. |
| `insufficient_supporting_evidence` / `insufficient_opposing_evidence` | Fewer distinct `supporting` or `opposing` rows than `workflow.parameters` requires. | Add real, sourced evidence items with the required `stance`. |
| `unsupported_bull_case` / `unsupported_bear_case` | `bull_case` cites no `supporting` ID, or `bear_case` cites no `opposing` ID. | Cite the opposing evidence ID inside `debate.bear_case.evidence_ids` (and supporting in `bull_case`). |
| `missing_evidence_reference` / `duplicate_evidence_reference` | Cited ID does not exist in `evidence[]`, or repeats in the same array. | Deduplicate and match IDs exactly. |
| `confidence_without_primary_source` | `thesis.confidence > max_confidence_without_primary_source` (default `0.65`) without a `primary` evidence item cited in `decision.evidence_ids`. | Either cite a verified `source_class: "primary"` filing/announcement in `decision.evidence_ids`, or lower `thesis.confidence` to `<= 0.65`. |
| `missing_invalidation` | `thesis.invalidation_conditions` is empty or contains blank strings. | Add at least one concrete, observable invalidation condition. |
| `missing_order` / `unexpected_order` / `order_action_mismatch` | Order omitted for `buy`/`add`/`trim`/`sell`/`exit`, included for `hold`/`watch`/`abstain`, or `order.side` contradicts `decision.action`. | Align `order` (`null` vs object) and `side` (`buy` vs `sell`) with `action`. |
| `quote_currency_mismatch` / `same_currency_fx_mismatch` | `order.quote_currency != subject.currency`, or `fx_quote_to_base != 1` when quote and base currencies match. | Fix currencies and set `fx_quote_to_base: "1"` for same-currency orders. |
| `gross_amount_mismatch` / `fx_amount_mismatch` | Cent-rounded arithmetic mismatch on `quantity * unit_price` or `gross_amount_quote * fx_quote_to_base`. | Recompute using `Decimal` rounded `ROUND_HALF_UP` to 2 decimals. |

---

## 6. Full Clawock CLI toolkit (beyond `decision.json`)

The installed `clawock` package exposes **91 commands** across 8 layers (`clawock --help` lists 79 subcommands; 12 additional `clawock-*` automation scripts ship alongside). Use the smallest command that answers the user's question:

| Need | Verified CLI commands |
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

Any actionable verdict given in Claude Code chat (buy/add/trim/sell/hold/watch/reject/abstain) belongs in `memory/decisions.jsonl` — the **same** ledger read by daily briefs, OpenClaw, Codex, Antigravity, and DSH. Never edit `memory/decisions.jsonl` by hand; always call `clawock record --source claude`:

```bash
clawock record --source claude \
  --subject 00700 --market HK --currency HKD \
  --action watch --confidence 0.65 --driven-by fundamental \
  --bull "Operating margin expanded in latest interim filing." \
  --bear "Sector volatility elevated; valuation near multi-year upper band." \
  --thesis "Quality intact; wait for cleaner risk/reward before adding." \
  --invalidation "Breaks below 200-day moving average" \
  --invalidation "Next quarter revenue turns negative YoY" \
  --emotion calm --note "Resisted chasing after multi-session rally"
```

Accepted flags: `--source {claude,cli,codex,conversation,openclaw}`, `--action {abstain,add,buy,hold,reject,sell,trim,watch}`, `--driven-by {fundamental,mixed,sentiment,technical}`, `--emotion {averaging_down,calm,euphoria,fear,fomo,mixed,revenge}`. Always pass `--market US --currency USD` explicitly for US tickers (defaults are `HK`/`HKD`).

### Optional host-side workbench capabilities (repository `ops/host/`)

If you run Claude Code on a full `KCNyu/clawock` repository host rather than a standalone `pip install clawock` directory, two additional host-side modules integrate natively:
- **Shared memory** (`ops/host/shared-memory/`): `memory.py` and `memctl` share Markdown topics across Claude Code, Codex, OpenCode, DSH, and Antigravity with Git audit history, `PostToolUse`/`SessionStart` hooks, `publish.py` public/private projection, and dreaming review promotion.
- **Multi-agent dispatch & patrol** (`ops/host/agent-dispatch/`, `ops/host/patrol.sh`): `dispatch.sh` runs background tasks across `claude`/`codex`/`opencode`/`dsh`/`agy`/`mcode` with `mandate.json` guards, quota-aware scheduling, and person-stage `questions`/`answer`.

---

## 7. Non-negotiable boundaries

1. **Human executes orders.** Never claim an order was placed or connect clawock to automatic trade execution.
2. **Python owns settlement and accounting.** Never edit published receipts, never grade your own past calls, and never write `memory/decisions.jsonl` directly.
3. **Never fabricate market data or filings.** If a source fails, times out, or lacks coverage, report it explicitly as unavailable.
4. **Never mix currencies.** Keep HKD and USD separate unless converted via an explicitly dated `clawock fx` rate.
5. **Respect primary-source confidence caps.** High confidence (`> 0.65` by default) requires cited primary-source evidence, not headlines or opinion.

---

## 8. Quick verification checklist

Run these commands to confirm your Claude Code workspace is wired correctly:

```bash
clawock --version                                         # verify 0.5.2 installed
clawock doctor --workspace . --json                       # verify workspace layout
clawock workflow show investment-decision                 # verify workflow contract & bounds
clawock workflow schema investment-decision decision.json # verify strict JSON Schema
clawock reconcile --dry-run --path portfolio.json         # if portfolio.json exists
```
