# Scheduled tool routes

The job selects its mode and delivery rules through `config/cron-schedules.json` and the named payload. Load the shared prose rules and workflow references only where the payload calls for them.

| Slot | Operations |
| --- | --- |
| Daily pre-open brief | `daily-deep-brief` with `clawock brief preflight` and `clawock brief postflight`. Follow the selected skill's evidence, plan, judgment and delivery rules. |
| Market report | `clawock report preflight` and `clawock report postflight`. Follow the job mode and shared report prose. |
| Intraday | `clawock intraday preflight` and `clawock intraday postflight`. Follow Mode 7 and the shared sidecar contract. The harness owns anomaly searches. |
| Memory | The reviewed memory pipeline consumes candidates and produces local projections. Use its HKT release window and independent failure handling. |

The declared payload owns retry behavior. Validation failures stay visible for the watchdog. Use the installed commands with verified context and stay within the scheduled slot.

The reports share the references under `skills/_shared/`. Follow the Mode 7
and sidecar references from the intraday payload so both markets use the same
rules. For publication health, see the [artifact gate](../../.github/workflows/dashboard-artifact-gate.yml)
and the receipt for the served generation.
