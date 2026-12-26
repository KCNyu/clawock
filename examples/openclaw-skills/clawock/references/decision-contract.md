# Decision Artifact Contract (`investment-decision` v1.1.0)

`decision.json` is the single required artifact when a workspace is initialized with `--workflow investment-decision`. Unknown extra keys and missing required keys are both rejected by `clawock run publish`.

## Schema summary

- `schema_version`: integer `1`.
- `workflow`: `{"id": "investment-decision", "version": "1.1.0"}` (must match `request.json`).
- `decision_id`: non-empty stable string.
- `as_of`: timezone-aware ISO-8601 timestamp (e.g. `2026-12-26T08:00:00+00:00`).
- `subject`: `{"ticker", "market", "currency"}` (all non-empty strings).
- `evidence[]`: strict 6-key objects (`id`, `stance`: `supporting|opposing|context`, `summary`, `source`, `source_class`: `primary|secondary|market|agent`, `observed_at` tz-aware ISO-8601 `<= as_of`).
- `debate`: `{"bull_case": {"summary", "evidence_ids"}, "bear_case": {"summary", "evidence_ids"}}` — `bull_case` must cite >= 1 `supporting` item; `bear_case` must cite >= 1 `opposing` item.
- `thesis`: `{"statement", "confidence", "invalidation_conditions"}` — `confidence` in `[0, 1]`; above `max_confidence_without_primary_source` (default `0.65`) requires a `primary` evidence ID cited in `decision.evidence_ids`; non-empty `invalidation_conditions`.
- `decision`: `{"action", "rationale", "evidence_ids", "order"}` — `action` in `{buy, add, hold, watch, trim, sell, exit, abstain}`.

## Order & FX math

- `hold`, `watch`, `abstain` -> `"order": null`.
- `buy`, `add` -> order object with `"side": "buy"`.
- `trim`, `sell`, `exit` -> order object with `"side": "sell"`.
- Exact 8 keys: `side`, `quantity`, `unit_price`, `quote_currency` (`== subject.currency`), `gross_amount_quote`, `base_currency`, `fx_quote_to_base` (`== 1` if same currency), `gross_amount_base`.
- Both identities must reconcile to the cent (`ROUND_HALF_UP`):
  - `gross_amount_quote == quantity * unit_price`
  - `gross_amount_base == gross_amount_quote * fx_quote_to_base`

## Default gate parameters & bounded improvement

| Parameter | Default | Bounds |
|---|---:|---|
| `min_supporting_evidence` | `1` | `1..5` |
| `min_opposing_evidence` | `1` | `1..5` |
| `max_confidence_without_primary_source` | `0.65` | `0.5..0.85` |

```bash
clawock workflow evaluate investment-decision --decision decision.json --outcome outcome.json --output evaluation.json
clawock workflow propose --workspace . --trigger evaluation.json --set min_opposing_evidence=2 \
  --rationale "Reason" --expected-effect "Expected effect" --output proposal.json
clawock workflow review --proposal proposal.json --decision accepted --reviewer reviewer@example --note "Approved" --output review.json
clawock workflow apply --workspace . --proposal proposal.json --review review.json
clawock workflow rollback --workspace . --change-id <change_id>
```

## Common validator error codes

- `insufficient_supporting_evidence` / `insufficient_opposing_evidence` — add real sourced evidence rows with the required `stance`.
- `unsupported_bull_case` / `unsupported_bear_case` — cite a `supporting` ID in `bull_case` and an `opposing` ID in `bear_case`.
- `confidence_without_primary_source` — cite a `source_class: "primary"` item in `decision.evidence_ids` or lower confidence `<= 0.65`.
- `invalid_timestamp` / `future_evidence` — include timezone offsets and ensure `observed_at <= as_of`.
- `missing_fields` / `unknown_fields` / `workflow_mismatch` — compare with `clawock workflow schema investment-decision decision.json` and `request.json`.
- `missing_order` / `unexpected_order` / `order_action_mismatch` — align `order` and `side` with `decision.action`.
- `quote_currency_mismatch` / `same_currency_fx_mismatch` / `gross_amount_mismatch` / `fx_amount_mismatch` — align currencies and recompute with `Decimal` rounded to 2 decimal places.
