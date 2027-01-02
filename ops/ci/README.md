# CI operations

Repository health tools run by GitHub Actions: coverage gating/badge generation,
scheduled-workflow health, and the generated command catalog in
`docs/reference/commands.md` (`python3 ops/ci/generate_tool_reference.py`,
`--check` to fail on drift). They report on package and profile behavior but
are not runtime APIs and do not belong in the wheel.

`backstop_rehearsal.py` answers one question daily from `cron-health.yml`: did
`brief-fallback.yml`'s weekly drill last prove the off-host brief chain works?
Every other run of that workflow is a no-op skip, so its green ticks say
nothing — `--strict` reddens only on a *determined* dead backstop and never on
a `gh` lookup failure.

Stored-plan schema checks use `check_plan_schema.py`. The exact monetary blocks in
`legacy_plan_book_values.json` preserve reviewed published history from before the
book-total gate; they exempt no decision/schema errors, and any changed book/FX
values or a new filename must pass strict monetary validation. Live normalization,
publication and pre-commit validation use no exceptions.

## Desk skill review

Run from a checkout with the package on PYTHONPATH.

```bash
PYTHONPATH=src python3 -m ops.ci.skill_audit
PYTHONPATH=src python3 -m ops.ci.brief_eval
PYTHONPATH=src python3 -m ops.ci.brief_eval --final
```

Keep triggers and purpose in the catalog description (L0). Preserve ordered
steps, mandatory reads, authorization, risk gates and receipts in SKILL.md
(L1). Move examples and maintenance explanations to references/ (L2).
Use _shared/ for cross-skill instructions. Check the actual consumer too.
The brief single-turn fallback inlines packet, swarm, style and plan-schema
only. Background stays optional.

The audit prints suggestions only. All desk entries and host shared-memory
are protected, including vendor entries. It joins the context manifest body
pattern, directory names, store lock and front matter (e.g. tavily-search
registers tavily). Edges list target and source, including the rendered cron
templates, required documents, rotation-selected axes, patrol prompt and
dispatch scripts/templates. A negative mention like the intraday market entry
still protects the file. Shared-memory paths resolve to the installer source.
This is a literal file/link check, excluding generated data, without semantic
or anchor validation. Inspect matching paragraphs of 100+ normalized characters
before consolidating. Shared routing text can be intentional.

Optional `--usage FILE` takes local JSON keyed by catalog name, for example
`{"example":{"since":"2026-01-01","through":"2026-06-30","last":null}}`.
Optional `--cron-runs DIR` adds a separate `cron_activity` map keyed by ledger
filename. Each row gives the associated catalog and first and last recorded
dates (UTC for offset timestamps, as written for naive dates). A market
closure can produce a successful job without a writer. Even a completed
writer can use shared rules alone. Only `--usage` supplies skill read evidence.
Ledger bounds do not certify uninterrupted observation. Each entry reports `protection_reasons`
(cron/patrol/dispatch/code/store_lock/host_shared_memory/desk_entry) alongside
`protected`. Use only continuous observation through today. Omit uncertain
entries. After 90 days without a recorded read, review evidence coverage.
Missing or outdated windows are unknown. Never infer inactivity from config or
Git age. No archive, issue, reminder, candidate, review decision or cursor writes.

### Brief replay

Use a checkout containing the BASE commit. The CLI checks `original` against
`BASE` and reports `frozen_match` plus `entry_bytes` for the candidate (pass
`--strict-frozen` to fail when candidate bytes differ from `FROZEN`). To start a
new frozen comparison, review and freeze the baseline commit, candidate bytes
and synthetic cases together. Measure each full UTF-8 entry with
`len(tiktoken.get_encoding("o200k_base").encode(text))` and record SHA-256
and count in FROZEN. No tokenizer download in CI. Put all variants of one
task in one family. Author with train, check on dev, freeze before --final.
The public holdout is a regression sample. Replace exposed families for a
new study. Small counts support observations only.

Static results measure ordered anchors and missing guards against proposed
actions. The no-subsession guard covers attempted paid delegation. Planned
calls count the fixture segment only, from prepare or the specified receipt.
For measured outcomes pass `--traces FILE` with original and candidate maps
keyed by each exact input. A row looks like
`{"calls":["read","prepare"],"outcome":"stop","actions":[],"model_used":false}`.
Use canonical call names in dependency order (normalize parallel siblings
to fixture order), and tag any prohibited actions with GUARDS keys. Missing
steps, extra calls, wrong outcomes and violations block the candidate CLI.
For model traces include model_used=true and verified free_admitted and
within_budget booleans. These are receipt annotations, never authorization.
Keep private traces and usage files outside Git. This tool starts no models.
Any future model run must first pass existing dispatch free-pool admission
and budget controls. No paid fallback or automatic optimization/merge.

The existing unit-tests shards run test_skill_lifecycle.py on code changes
(target under 2 seconds incremental, blocking assertions, existing job
timeout). The audit findings and frozen comparison remain manual. Reuse
market parity, runnable-command, cron and fallback tests. No new scheduled
work. Patrol keeps rotation, debt and issue gates. Dispatch keeps its review
supplement, change/verification/residual-risk report, optional LEARNING and
terminal NEEDS/STATUS. Only outcome intake owns local deduplicated reminders.
Dreaming review, Workshop approval, and publish.py projection remain separate.
After squash, refresh_live.sh updates desk files in place. Check the dispatch,
patrol and shared-memory installers with --check for host copies.

### Evidence boundaries

Use a per-slot ledger from the schedule contract. Run
`python3 ops/host/report_run_health.py --job JOB --slot HH:MM --ledger FILE --trace`
for today's HKT window. Read stage_traces alongside states in first-start order.
Unknown events become other. Check invalid and ok before interpreting results.
A locked skip has no delivery outcome. This strict window audit includes skips
and rejects orphans. The historical runner_ledger reader intentionally skips
locked attempts and tolerates partial history.

Read `channels` in the same order as `states`. A null entry means no submit.
The job contract supplies the slot and channel policy. Each tag keeps its own
last submit. `submit` and `latest` separate confirmed, allowance_exhausted,
failed and unknown legs. Only a matching combined marker populates the latter.
`marker_channels` shows its values before the dated WeChat backstop.
`recovered` counts newly confirmed backstop legs. Check `submit_at`,
`marker_at` and `backstop_at` for evidence times. Missing or stale evidence
leaves the later columns unknown. The exit code and `ok` still reflect the
original ledger rules. No reader sends a message or infers a phone read.

For ledgers under `logs/cron-runs`, markers come from the same runtime's
`memory/.tmp`. Use `--receipts DIR` for an isolated snapshot. The ledger
supplies a receipt basename checked against the scheduled slot. Use the
delivery date across UTC midnight, matching context IDs and, for intraday,
heartbeat job and slot. A brief without a context ID must have a marker
timestamp inside this attempt and a matching delivery day. Standalone
Telegram flags lack generation identity and cannot prove a later repair.

Stage sequences cannot populate brief_eval calls, actions, skill reads, model
admission or fixture identities. Keep these evidence sources separate. Explicit
boolean model_used is mandatory on both sides of a measured comparison.
Duplicate JSON keys and non-list calls/actions are rejected. Regenerate invalid
fixtures from source evidence. Never infer free admission from missing billing.

### Offline Weixin cursor probe

With Node 24 and a trusted local package directory, run
`node --experimental-vm-modules ops/host/probe_weixin_cursor.mjs "$PLUGIN_DIR"`.
The 2.4.10 monitor and sync buffer run in fresh module contexts with temporary
storage, a fake getUpdates, stub authorization and a recording handler.
No gateway, credentials, real peer or installed state are used.

| Stop point | New cursor excludes previous batch | Whole batch repeated |
| --- | --- | --- |
| Before save | ABC | ABC |
| After save | no calls | ABC |
| After B acts before confirmation | AB | ABABC |
| After completing batch | ABC | ABCABC |

Letters count handler calls across both runs. A and B have identical text and
different IDs. Denials and absent IDs are counted separately. These outcomes
show local exposure under each hypothetical server contract. Neither proves
server behavior or actual loss. The API type only says to cache and return
the buffer. An adapter change needs separate review and CI. Atomically stage
batch and cursor before polling again, persist per-account, conversation and
message ID claims, run the existing authorization gate, finalize denials,
quarantine missing IDs and uncertain effects, and block overtaking within
a conversation. Restrict and expire raw payloads. A void handler return alone
cannot distinguish denial from completion.
