# Decision Artifact Contract (`investment-decision` v1.1.0)

`decision.json` is the single required artifact when a workspace is initialized with `--workflow investment-decision`. Unknown extra keys and missing required keys are both rejected.

## Top-level schema

| Field | Type / Values | Validation invariant |
|---|---|---|
| `schema_version` | integer `1` | Must equal `1`. |
| `workflow` | `{"id": "investment-decision", "version": "1.1.0"}` | Must match `request.json`'s `workflow.id` and `workflow.version`. |
| `decision_id` | non-empty string | Stable caller-chosen identifier. |
| `as_of` | tz-aware ISO-8601 string | Must include timezone offset or `Z`. |
| `subject` | `{"ticker", "market", "currency"}` | All three non-empty strings. |
| `evidence[]` | list of strict 6-key objects | `id` (unique non-empty), `stance` (`supporting` \| `opposing` \| `context`), `summary`, `source`, `source_class` (`primary` \| `secondary` \| `market` \| `agent`), `observed_at` (tz-aware ISO-8601, `<= as_of`). |
| `debate.bull_case` | `{"summary", "evidence_ids"}` | Non-empty `summary`, unique existing IDs, must cite >= 1 `supporting` item. |
| `debate.bear_case` | `{"summary", "evidence_ids"}` | Non-empty `summary`, unique existing IDs, must cite >= 1 `opposing` item. |
| `thesis` | `{"statement", "confidence", "invalidation_conditions"}` | Non-empty `statement`; `confidence` in `[0, 1]`; non-empty list of non-empty `invalidation_conditions`. Confidence above `max_confidence_without_primary_source` (default `0.65`) requires a `primary` item cited in `decision.evidence_ids`. |
| `decision` | `{"action", "rationale", "evidence_ids", "order"}` | `action` in `{buy, add, hold, watch, trim, sell, exit, abstain}`; non-empty `rationale`; unique existing `evidence_ids`; `order` rules below. |

## Order object (`decision.order`)

- `hold`, `watch`, `abstain` **must** set `"order": null`.
- `buy`, `add` require an order object with `"side": "buy"`.
- `trim`, `sell`, `exit` require an order object with `"side": "sell"`.
- Exact 8 keys: `side`, `quantity`, `unit_price`, `quote_currency`, `gross_amount_quote`, `base_currency`, `fx_quote_to_base`, `gross_amount_base`.
- All numeric values must be positive finite decimals (strings recommended).
- `quote_currency` must equal `subject.currency`.
- If `quote_currency == base_currency`, `fx_quote_to_base` must equal `1`.
- Cent-rounded (`ROUND_HALF_UP`) identities enforced in Python:
  - `gross_amount_quote == quantity * unit_price`
  - `gross_amount_base == gross_amount_quote * fx_quote_to_base`

## Default workflow parameters & bounds

| Parameter | Default | Bounds | Purpose |
|---|---:|---|---|
| `min_supporting_evidence` | `1` | `1..5` | Minimum distinct `supporting` evidence items |
| `min_opposing_evidence` | `1` | `1..5` | Minimum distinct `opposing` evidence items |
| `max_confidence_without_primary_source` | `0.65` | `0.5..0.85` | Confidence ceiling when no `primary` item is cited in `decision.evidence_ids` |

## Complete `InvestmentDecisionValidator` error codes

| `code` | Meaning | Fix |
|---|---|---|
| `missing_decision_artifact` | `--artifact decision.json=...` missing | Pass `--artifact decision.json=decision.json` |
| `unexpected_workflow_artifact` | Extra `--artifact` passed | Pass only `decision.json` |
| `invalid_decision_json` | Invalid JSON syntax | Check with `python3 -m json.tool decision.json` |
| `invalid_shape` | Object expected, wrong JSON type supplied | Fix structure to match schema |
| `missing_fields` / `unknown_fields` | Missing required key or unallowed extra key | Compare against `clawock workflow schema investment-decision decision.json` |
| `schema_version` | `schema_version != 1` | Set `"schema_version": 1` |
| `workflow_mismatch` | `workflow.id` or `workflow.version` disagrees with `request.json` | Match `request.json` verbatim |
| `missing_decision_id` | Empty `decision_id` | Provide a stable non-empty string |
| `invalid_subject` | Missing `ticker`, `market`, or `currency` | Populate all three non-empty strings |
| `invalid_timestamp` | Missing timezone or malformed ISO-8601 | Add explicit offset (`+00:00` or `Z`) |
| `future_evidence` | `evidence[].observed_at > as_of` | Ensure every `observed_at <= as_of` |
| `invalid_evidence` / `invalid_evidence_id` / `duplicate_evidence` / `incomplete_evidence` | Malformed `evidence[]` array or row | Ensure unique IDs and non-empty `summary`/`source` |
| `invalid_stance` / `invalid_source_class` | Value outside enum | Use allowed `stance` / `source_class` values |
| `insufficient_supporting_evidence` / `insufficient_opposing_evidence` | Too few supporting or opposing evidence items | Add real sourced evidence items |
| `empty_debate_case` / `unlinked_debate_case` | Empty summary or empty `evidence_ids` in `bull_case` / `bear_case` | Populate both summary and evidence links |
| `unsupported_bull_case` / `unsupported_bear_case` | Case does not cite matching `supporting` / `opposing` ID | Cite at least one matching-stance ID |
| `missing_evidence_reference` / `invalid_evidence_reference` / `duplicate_evidence_reference` | Broken, blank, or duplicated ID reference | Deduplicate and match `evidence[].id` exactly |
| `empty_thesis` / `invalid_confidence` / `missing_invalidation` | Empty thesis, confidence outside `[0,1]`, or empty invalidations | Fix thesis fields |
| `invalid_action` / `empty_rationale` / `unlinked_decision` | Invalid action, empty rationale, or empty `decision.evidence_ids` | Fix decision block |
| `confidence_without_primary_source` | Confidence exceeds cap without a cited `primary` item | Cite a `primary` filing/announcement in `decision.evidence_ids` or lower confidence `<= cap` |
| `missing_order` / `unexpected_order` / `invalid_order_side` / `order_action_mismatch` | Order presence or side mismatches `decision.action` | Set `order: null` for `hold`/`watch`/`abstain`, or matching `buy`/`sell` order otherwise |
| `invalid_currency` / `quote_currency_mismatch` / `same_currency_fx_mismatch` | Currency blank, mismatches `subject.currency`, or same-currency FX != 1 | Align currencies and set `fx_quote_to_base: "1"` for same currency |
| `invalid_money` / `gross_amount_mismatch` / `fx_amount_mismatch` | Non-positive number or cent-rounded arithmetic mismatch | Recompute with `Decimal(..., ROUND_HALF_UP)` to 2 decimals |
