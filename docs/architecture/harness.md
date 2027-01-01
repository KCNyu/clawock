# Harness architecture

clawock is an agent-native decision-workflow plugin kit backed by a verifiable
harness. It packages reusable skills, tool contracts and decision workflows for
external agents. It is not an agent orchestration framework: it does not
implement model routing, a ReAct loop or conversation memory. The external
agent/runtime remains complete in itself.

The runtime is intentionally external. OpenClaw, Hermes, Claude Code, Codex,
LangGraph or another runner may own the conversation, model and tools; clawock
calls clawock for workflow steps, certified input, deterministic reconciliation,
validation, outcome evaluation and publication receipts.

A generation is the correlated audit unit emitted by one workflow run, not the
product itself. The product-level loop is evidence → debate/workflow → decision →
execution/outcome → bounded, reviewable improvement proposal.

## Scheduled report pipeline

`clawock report-pipeline <brief|report|intraday> prepare --json` runs preflight
and returns the generation and its authoring packet. Use `--market` for report
and intraday, `--phase` for report and `--cron-job` for the scheduled intraday
identity. The optional `--date` pins the HKT day. Intraday receipt-only and
no-change slots can finish during prepare.

Market authoring receipts include `context.reference_modes`, a type and display
schema, with exact paths and copy-ready tokens for producer-specific fields in
`context.reference_fields`. A display list containing an empty string denotes
a bare pointer. An empty list calls for paraphrasing the source evidence.
`context.authoring` gives the remaining budget after rendering the fixed card,
the holdings with a mandatory prohibition on reduce advice, and copy-ready
next-trigger references for intraday. The market packet uses up to six
lossless parts under the read page floor, with one part when the packet fits.
Soft character-limit findings remain warnings even when other issues require
revision. Other findings and hard limits keep their own gates.

For authoring slots, write the drafts named by prepare and call
`clawock report-pipeline <workflow> submit --context-id <id> --json` with the
same market and phase. Submit uses the existing postflight, renderer and
delivery claims. It returns `issues[]` with `code`, `severity`, `message`
and `path`, plus the artifact and delivery receipts. Some legacy validators
identify a whole draft when they cannot identify a precise field.

If submit requests revision, write one JSON patch and pass `--patch-file` to
the same command. Brief patches map each draft name to changed JSON pointers
and values. Report and intraday patches use a `prose` array of unique
`{"old": "...", "new": "..."}` replacements. The submit result keeps the
validator's existing verdict, including report and intraday data-only delivery
after a failed prose revision.

Report and intraday revision receipts make the one revision round mechanical:
a blocking issue about a failed reference carries `excerpt` (the authored
sentence, verbatim, to copy into `old`) and `fix`; missing per-ticker cites and
mover attributions carry `suggestion` with copy-ready `[[…|cite]]` tokens.
Matching tolerates whitespace drift between the copied `old` and the file, so a
slightly mangled copy still lands on the same excerpt instead of failing the
whole patch; ambiguous or absent excerpts are still rejected. The cron payloads
bound the agent to this single revision round.

Use `replay --context-file <saved-context> --prose-file <saved-draft>` with
report or intraday to run the same narrative validator on archived input.
Brief replay uses the current HKT day's saved run bundle under the selected
workspace. Replay has no delivery or publish step.

Use the [frozen market authoring replay](authoring-replay.md) for executor
experiments, runtime capture ingestion and simulated delivery receipts.

### Scheduled writer turn (`clawock report-run`)

`clawock report-run --job <name>` is the host-side scheduler entry (crontab, not
an in-runtime job). One command owns prepare, the writer brief, one writer turn,
semantic evidence binding, submit and at most one revision. The writer never
calls `clawock` and never delivers.

The job must be enabled and host-triggered in the contract, with exactly
one explicitly disabled OpenClaw entry in live storage. Alternate ledgers
share the workspace job lock. A locked attempt ends with `skip` (75).
Prepare must return a complete packet matching the generation, market and phase
before research starts. Its positive prose allowance also caps the writer prompt.
Binding and submit share one repair. Count both `bind_revise` and `write` usage
for writer cost, and track research separately. A successful submission needs
zero exit, an accepted status and a positive channel flag. A flag may describe
an earlier send. Consult the delivery marker before considering a retry.
Market closure and dry runs do not attest delivery.
For report, intraday and brief submit results with findings, the local cron ledger
keeps a count and up to two short diagnostics on revise, warn or fail.
Compare these with the delivery receipt. The input size `brief_chars` and
the rendered prose allowance `budget` measure different texts.
`prompt_chars` measures the actual user prompt supplied to mcode, including
the revision prompt on retry, excluding the system persona. Use normalized
usage for token cost. `validation_counts` groups all reported severities
including compacted advisories. The two-item sample prioritizes errors.
Join report notification attempts in the watchdog log by `cron_tag` to
the runner's `tag`, then by event ID and channel for gateway events.
A transport retry is separate from a writing retry.
A scheduled brief shares one writer retry between malformed output and an explicit same-generation pre-publication revision. The runner logs brief_retry and its result before resubmitting through the same validators. A data-only submit explains a missing plan but cannot supply decisions. Session review uses the regular intraday schedule to distinguish a pending first run from missing evidence.

The brief (`clawock.reporting.brief`) is rendered per generation from the same
catalog the binder expands: every citable fact appears as `value {{id}}`, the
hard submit obligations (mover attribution, peer panorama, per-name cites,
section coverage) are stated once with the token that satisfies each, and the
reduce-advice list travels with it. The prompt inlines that brief plus
`skills/_shared/report-writer-rules.md` and
`skills/_shared/report-analysis-<market>.md`; the writer no longer mines
`context.json` with shell/python probes. `--no-brief` restores the old
path-and-catalog form for comparison.

The default mcode transport is one tool-free turn: `mcode exec --mode
lightweight --no-ptc --system-prompt-file <report persona>`, with the draft
returned as the final message (`reporting.writers.mcode` writes it to the
prepared path). `--no-single-shot` goes back to the tool-using turn, which runs
in a per-job session so the revision stays cache-warm; `--mcode-ptc` keeps
programmatic tool calling, and `--system-prompt mcode` keeps mcode's own
identity prompt. A draft that names an id the catalog does not own, or that
leaks a raw `/ctx` token, gets one repair turn before submit instead of a
failed run.

Scheduled crontab slots resolve their authoring profile declaratively from
`config/cron-schedules.json` (`report_execution.slots.<slot>.profile`, e.g.
`mcode-minimax-strict`). For manual CLI runs and offline comparisons, `--mode`
provides shorthand presets (`fast`, `deep`, `cheap`, `strict`, and
`strict-research`), and explicit CLI flags override defaults. Research is a
transport behind `reporting.researchers` (`mcode`, `none`, `fake`), mirroring
the writer registry, and fails soft: an unusable result records
`research.error` in the ledger and the run continues from the brief alone.
For one anomaly the default caps are six steps and four records, subject
to configured limits. The last step is reserved in the prompt for JSON.
The writer brief separates metric previews from copyable token sentences.
Revision covers repeated unbound readings throughout the draft. If judgment
is unavailable the card flags this directly below its title. With no validated
plan, recent observed signals provide historical context only. A malformed
morning envelope can use the existing single bounded retry before submission.
Researched records travel to submit as `--research-file`, and replay accepts
the same flag, so an audited generation reproduces its prose with the same
records. Report packets retain the host `date` for delivery and freeze the
exchange `session_date` at preflight for research prompts, readings and source
freshness. Older packets without that field replay against `date`. The research
digest lists the same eligible reading paths the verifier accepts.

#### Four-layer writer architecture, boundaries and trade-offs

Mode 6 report authoring is split into four layers so adding or swapping a writer
never edits the orchestrator (`reporting/run.py`) or adds ad-hoc retry branches:

| Layer | Owner | Responsibility | Boundary |
|---|---|---|---|
| 1. Declarative slot manifest | `config/cron-schedules.json` (`report_execution`) + `scheduling.report_execution_for_slot` + `ops/host/sync_report_schedules.py` | Declares named profiles (`writer`, `model`, `effort`, `authoring_mode`, `research_policy`, `fallback_policy`, `call_timeout`) and maps each Mode 6 slot (`hk-open`, `hk-mid`, `hk-pm`, `hk-close`, `us-open`, `us-close`) to `runner: host|openclaw`. | One-shot cutover and single-commit rollback; `brief` (`盘前深度简报`) stays outside this contract because it authors multi-artifact structured JSON plans. |
| 2. Writer capability contract & registry | `reporting/writers/contract.py` + `writers/__init__.py` | Declares `WriterCapabilities`, `ErrorClass`, `NormalizedUsage`, and the shared `normalize_single_shot_output` cleaner (strips fences, strips `REFS:` trailers and accidental `{{id}}` braces, rejects upstream error sentinels). | Adapters (`mcode`, `openclaw`, `fake`) implement transport only; both `mcode` and `openclaw` honor `single_shot_revise` so a repair turn stays tool-free. |
| 3. Declarative fallback policy engine | `reporting/policy.py` (`POLICIES["minimax_strict_v1"]`) | Maps `ErrorClass` to bounded, auditable recovery hops (`sanitize_brief_retry` -> `standard_mode_retry` -> `fallback_deterministic_card`), emitting `policy_transition` events to the JSONL ledger. | Enforces the same-model invariant mechanically (never switches vendor or model silently); `sanitize_brief_retry` redacts untrusted third-party headline literals while keeping every audited number and `{{token}}` intact, preventing both `1026` input and `1027` output rejections. |
| 4. Quality & observability alignment | `reporting/evidence.py`, `reporting/brief.py`, `harness/report.py`, `harness/chat_card.py`, `harness/validation.py`, `automation/workflow_outcomes.py` | Exposes `{{plan_context.ack}}` for empty-plan strict coverage, ranks high-signal filings/ratings/pricing ahead of generic notices and hoists matched `research.*` records under movers, disambiguates cross-session `peer_scan` anchors, enforces shared-URL news coverage without duplicate citations, catches garbled `近 <ticker>` phrasing, and reconciles host runner JSONL ledgers into `workflow-outcomes.json` (`raw_execution.source = "runner_ledger"`). | Validation remains deterministic and harness-owned; `automation` reads runner ledgers through `scheduling`, preserving the acyclic package edge ledger. |

**Adding a new writer adapter** touches three narrow places and zero orchestrator
code: (1) implement `ReportWriter` with a `capabilities = WriterCapabilities(...)`
declaration in `src/clawock/reporting/writers/<name>.py`, (2) register it in
`src/clawock/reporting/writers/__init__.py`, and (3) add one profile entry under
`report_execution.profiles` in `config/cron-schedules.json`.

**Production cutover (2026-12-16) and rollback**: All six Mode 6 report slots
(`hk-open`, `hk-mid`, `hk-pm`, `hk-close`, `us-open`, `us-close`) run through
the host crontab runner (`runner: "host"`, `trigger.by: "host"`,
`clawock report-run` via the wrapper declared in `report_execution.host_wrapper`) using the
`mcode` writer (`mcode-minimax-strict` profile, `minimax_strict_v1` fallback
policy), while their OpenClaw entries remain disabled (`runtime_enabled = false`)
and their report watchdogs reconcile each slot via
`logs/cron-runs/{market}-{phase}.jsonl`. Seasonal US report host triggers
(`us-open`, `us-close`) are kept aligned across DST transitions by
`ops/host/sync_us_cron_dst.py` using the same `clawock.scheduling.effective_schedule`
truth. The three intraday schedules and the morning brief now also use
host triggers. Memory dreaming remains OpenClaw-scheduled.

### Scheduled pipeline ownership

1. Scheduling resolves a job name through the slots in each execution manifest.
   Use the declared slot ID for the ledger. Report IDs follow `{market}-{phase}`.
   The two US watch schedules have distinct IDs and the morning ID has no market.
   `report-run` owns the lock, disabled-scheduler check, profile and phase calls.
2. Each adapter prepares evidence for the writer contract. Reports bind semantic
   IDs and can request bounded research. Intraday uses context references and
   a separate dashboard narrative. Morning drafts bind to a single generation.
3. The shared writer policy logs each recovery transition. Report postflight can
   reuse an overlapped publication receipt when the generation and book hash
   still match. Intraday and morning publish in postflight; the morning product
   retains its projection gate and data-only recovery.
4. Delivery claims and channel receipts stay in postflight. Watchdogs and
   workflow reconciliation share `automation.runner_ledger.attempts`. Only
   watchdogs decide how to handle an unfinished attempt. An `author` event
   describes draft preparation, and delivery evidence determines the final product.

### Compare frozen runs

Use two JSONL files for the same job and the same ordered input set with at
least four complete writer runs each. Keep closed markets, no-change shortcuts
and dry runs separate. The check never invokes a writer or sends a message.

```sh
PYTHONPATH=src python3 -m ops.host.report_run_benchmark --job "$JOB" before.jsonl after.jsonl
```

The frozen baseline sets the ceiling for mean elapsed time by stage, wall time,
list cost, fallback fraction and revision fraction. Weighted cache hit percentage
sets the floor. Exit 1 reports regressions and exit 2 indicates insufficient
measurements. Check channel and publication clocks separately when present.
Overlapped publication time cannot be added to end-to-end time. The command
assesses recorded calls only. Unknown charges for failed requests require
provider reconciliation. Inspect contract scores and protected bytes separately.
Add `--thresholds ops/host/report_run_thresholds.json` to enforce the same
metrics as absolute ceilings/floors after a frozen comparison (`max_wall_s`,
`max_prepare_s`, `max_research_s`, `max_write_s`, `max_submit_s`,
`max_publication_s`, `max_delivery_s`, `max_cost_usd`, `max_fallback`,
`max_revise`, `min_hit_pct`; per-job entries inherit `default`). The checked-in
thresholds come from the 2026-12-10..17 host ledger sample and are intentionally
conservative where a job had fewer than four samples; `min_hit_pct` is 0 because
lightweight single-shot writers have no cross-call cache and the cost ceiling
is the real target. Regenerate the sample before tightening any bound.

## Runtime publishing on the KCNyu host

Scheduled postflights call `push_with_rebase_retry`, which runs
`ops/publish/safe_push.sh`. It sources `publish_identity.sh`: the live checkout
selects the host runtime deploy key; Actions publishers receive
`CLAWOCK_PUBLISH_SSH_KEY` at step scope. That identity has the repository's
DeployKey ruleset bypass. A bare HTTPS `git push origin master` uses the user's
credentials instead and is subject to the PR gate. Interactive code changes
continue through task branches and PRs.

A publication backlog records unpushed commits, not their failure cause. Read
the publishing log before changing permissions: a pre-push `system_check`
CRITICAL can stop the deploy-key path too. For schedule, payload and execution
readback, use the [scheduler operations checks](../reference/tool-operations.md#scheduler-operations).
Deployment of a checkout and reconciliation of installed cron jobs use
separate commands.

Dashboard generations use the separate [data plane](data-plane.md), so a fresh
screen does not prove that master ledger commits reached GitHub. Generated
files ignored on master must be published as a complete generation rather than
added individually to a ledger commit.

A brief re-run checks the first delivered report digest whenever either channel
has succeeded, before acquiring another send claim. Every publishable render is
also kept as an immutable node under `memory/brief-versions/{date}/`, with
`index.json.current` naming the report the live page shows; the receipt binds the
delivered node (`brief_version`), and the page carries a revision notice when the
two differ. The shape and its readers are in
[brief-versions.md](brief-versions.md). WeChat-only recovery retains that original
digest and skips Telegram if it already succeeded. Post-delivery commits use
`memory: revise daily deep brief <date>`; cron health counts them separately from
the initial brief commit, so unexplained duplicate initial commits still warn.

Canonical raw bars are refreshed by the weekday brief preflight. Store freshness
compares against the last expected brief slot plus a 20-minute completion grace,
excluding days both markets are closed; it does not require an evening session
before the next writer has run. The writer orders selected underlyings before
leveraged funds. Conflict summaries and preposition inputs re-evaluate leverage
flags against the same-session underlying evidence without rewriting archived bars
or conflict records. No historical reconciliation is needed for these reporting
and ingestion changes; the next dashboard generation uses the updated rules.

## Ownership

| Layer | Owns | Current location |
|---|---|---|
| Plugin/harness core | portable skills/workflows, generation-pinned artifact contract, validation/reconciliation, context assembly, tool schemas, evaluation contracts | `src/clawock/` + portable skill/workflow packages (in progress) |
| Profile | portfolio data, schedules, policy values, selected skills/persona, delivery targets and presentation resources | root data + `config/profiles/` + referenced resources |
| Runtime adapters | conversations, scheduling, delivery, run history | OpenClaw today; provider interfaces in `src/clawock/providers/` |
| Lifecycle runtime | market refresh, `.tmp` artifacts, publication, heartbeats and watchdogs | `src/clawock/{harness,automation}/` in the root wheel |

Reusable investment strategies remain product code under `src/clawock/decision/`,
even when the first consumer is the live KCNyu desk. Package lifecycle modules
bind those strategies into phases and provider-backed delivery; profiles only
select values and resources. The full provider → strategy → lifecycle rule is
documented in
[`product-profile-operations.md`](../reference/product-profile-operations.md#evidence-strategy-and-profile-rule).

The public CLI is the stable driver boundary:

```text
clawock init <workspace>
clawock workflow list|show|install
clawock run prepare --workspace <workspace>
clawock run publish --workspace <workspace> --request <json> --artifact <name=path>
clawock context audit|assemble|compare|verify
clawock brief preflight|postflight
clawock report preflight|postflight
clawock intraday preflight|postflight
```

`init` and `run` are package-native and work from an installed wheel outside the
repository. The control direction is external agent → clawock, like an
agent-native business CLI. `run prepare` emits certified input; the calling agent
keeps its own model, conversation, memory, skills, tools and repair loop; `run
publish` validates/reconciles its files and atomically emits generation-pinned
artifacts plus a receipt. clawock never launches the agent.

`clawock workflow install investment-decision --workspace <workspace>` exports
the package-owned pack to `<workspace>/.agents/skills/investment-decision` as a
standard Agent Skill (`SKILL.md`, progressive references and assets). Current
OpenClaw also [discovers project-agent skills](https://docs.openclaw.ai/skills)
from `.agents/skills`; other
skills-compatible runtimes can consume the same directory without a fork. The
installed skill tells the current agent how to call the CLI—it does not delegate
to a clawock-owned model.

The first shipped workflow pins its ID, semantic version, whole-pack certificate
and bounded parameters into the prepared request. Its deterministic validator
requires supporting and opposing evidence, linked bull/bear cases, thesis
invalidation conditions, a bounded action, confidence provenance and exact
order/FX arithmetic. A prompt cannot waive those gates.

Version 1.1 adds the bounded feedback loop without turning clawock into an
agent. An observed outcome is source-linked and reconciled across price and FX;
the evaluator reports a direction-adjusted basis-point result with an explicit
not-realized-P&L caveat. That evaluation, or a rejected validation receipt, can
anchor a proposal that changes only parameters already bounded by the pack.
Proposal review certifies an exact hash, apply records before/after overrides,
and rollback refuses to overwrite later drift. No command launches a model,
rewrites a skill, or lets a proposal accept itself.
The shipped parameters govern evidence/provenance strictness only; they do not
add or tune factors, catalysts, signals, entries, exits or portfolio rules. The
calling runtime's existing investment strategy remains the decision source.

The live workflow phase commands dispatch directly to package-owned lifecycle
modules selected by a declarative profile. The wheel contains the complete
implementation but no user's portfolio or generated state.

## Output validation

The program supplies computable facts, including price and P&L, exposure and
concentration, factor values and rank, triggers, date differences, risk
statistics, receipts and counts. Authored claims about those values resolve to
the matching observation or a current compute receipt. Models choose the
factors, interpret sentiment and news, and explain attribution, counterarguments,
invalidation, confidence and actions. These judgments name their evidence.
Sentiment numbers follow the same reference contract as market numbers.

The brief validates the plan and judgment artifacts before rendering. The
decision packet binds structured actions to the generation's evidence,
positions, triggers and sizing limits. Provider-native structured output and
LangChain's tool-backed equivalent enforce shape. Application checks still
have to establish whether a valid field contains the right fact.
[OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs#handling-mistakes)
and [LangChain structured output](https://docs.langchain.com/oss/python/langchain/structured-output).

### Structured publication claims

The decision boundary is the source record. A parser can establish pointer
syntax, a numerical unit, an exact subject code or an arithmetic equality.
It cannot establish intent from a verb, a nearby negation or a title. The
writer owns that interpretation and the offline reviewer labels every line.
Unbound market commentary and legacy execution counts produce editorial
advice on report and intraday paths. They cannot confer a receipt. Source
citation validity, policy conflicts, unsupported actions and tampered
references remain blocking. Specialist projection, decay and research
consistency checks still interpret some prose and remain separate limits.

Use `harness.validation.line_catalog` for writer choices and independent review.
Register the section in `LINE_SECTIONS`. A new observation belongs in
`report_facts` with validated fields, a stable pointer and the complete
identity of the observation. Add a protected action to `_candidates` before
checking eligibility in `_action`. Bad or incomplete evidence must never
shrink the scope. Exercise every new row through both authoring transports,
rendering, mutation, repair and review. No automatic action substitution
is safe when an authored sentence has no matching record.

Report writers use `plan_context.open.N.hold`, `.reduce`, `.stop` or
`risk_debts.N.targets.M.breach` on a separate line. Intraday receives the
same catalog as token/display pairs. Each new token binds the generation,
ticker, kind and row identity. Reduce needs a sized, open sell decision
with its recorded condition. Stop additionally requires a risk-driven cut
and a matching open hard-stop debt. A strategy prohibition blocks both.
A debt can only be reported as outstanding. Every action pointer requires a current stamp.
A policy-only refusal uses `holding_policies.TICKER.hold`. The checked set
includes open cuts and trims, held names, outstanding forced debts and
no-reduction policies. Unavailable strategy checks also protect the
affected code and the P0 identifier. Their snapshots state only the
evidence gap. Quote snapshots use price and daily move. Execution snapshots
use all three integer counts from one active or passive population.
Every line mentioning these codes requires its own
renderer receipt, including neutral mentions. A line entirely rendered from
evidence tokens or a validated intraday trigger also has a receipt. A copied
display, mixed assertion or adjacent line has none. Reports and intraday
reject uncovered lines. Conditional instructions use the recorded price and
direction. No runtime classifier interprets denial or intent. Unnamed prose
and a writer's omissions require independent review.

The scheduled report brief provides copyable lines by section. A
`peer_scan.TICKER.snapshot` line includes the rank, comparison size and
each available top-three name and move. It satisfies peer coverage only in
the sentiment section. A `risk_followups.rows.I.snapshot` line names the
risk rule, age, review date and count. Separate debts retain separate rows.
The renderer checks each stamp against the current generation and renders
only structured fields. A snapshot cannot replace a plan or breach
declaration. Keep labels and commentary off all three kinds of line.

Run `PYTHONPATH=src python3 ops/audit/report_actions.py PACKET_DIR` locally
to produce private JSONL. Review each line against its choices, including
lines without a code. Pass `--reviews FILE` with a JSON object mapping each
key to a list of intended catalog IDs, an empty list for no declared line or an
out-of-catalog ID for a conflict. Missing reviews remain pending. Keep both
files out of version control. No model or delivery endpoint is invoked.

The morning writer places the fixed output contract before generation-specific
data so that changing bindings cannot split the static prompt prefix. The
packet lists the two legs and one shared group per swap and
the valid event IDs per ticker. Catalyst attribution requires a matching
event even for a passive decision. A malformed morning JSON draft can
receive one same-generation rewrite before submission. It cannot trigger
a second prepare or delivery. Duplicate keys are never resolved by order.

A preflight with `prose_claims_version: 1` pins the authoring format. The
model writes reasoning and typed references in its text fields. Postflight
resolves each reference against the same generation, renders the value and
unit, and rejects missing or ill-typed references and handwritten numeric
assertions. The renderer uses JSON Pointer with zero-based list indices.
`/ctx` addresses the audit context, `/packet` the brief decision packet,
`/decision` the current plan row's normalized facts, and `/compute/<id>`
a calculation receipt available since preflight. The brief's draft plan stays
in `memory/.tmp`. The public plan and Pages overlay contain materialized prose.

Producer-specific status values are registered per field: for
`mover_news.tickers.*.status` the registry equals the union emitted by
`mover_evidence.probe` and `primary_disclosures.probe` (both directions are
pinned by `test_prose_claims.py`). Intraday authoring upgrades a bare `/status`
path only when that value is registered and records `status_path` in the author
ledger's `repairs`; an unregistered status display token is kept intact and
rendered as the readable fallback `状态未登记`, so a registry gap cannot void
the rest of the judgment and never leaks a raw `[[/ctx/...]]` marker. Numeric,
source and other invalid references still fail the prose closed.

| Assertion | Authority | Consumer |
|---|---|---|
| Price, shares, amount, weight, P&L, factor and performance measurements | The exact ticker/metric field in the generation, or the result field of a compute receipt | Brief, report, intraday, weekly review, and their narrative sidecars |
| Sell size, condition price, review-line threshold, remaining shares and projected weight | Normalized decision and the position/leg projection at the trigger or book mark | Brief plan, page and card. The DSH timeline compares the frozen, cited fields with the same scenario on the current book |
| Sector leaderboard and portfolio exposure | Peer scan for named rows. Hidden concentration selects one leg, one basis and named buckets in one partition | Brief and dashboard |
| Source, publication/observation time and capture time | Source/clock fields or a single event row using `|cite`. A source's existing citation is preserved with its freshness label | Brief, report and intraday |
| Count and state | Registered structured state or `|count` on the exact collection, including alerts, decisions and delivery stages | Draft prose and deterministic cards |
| Next trigger | The selected `trigger_prices` row, direction, and an optional proposed value within ±5% of that ticker's fresh mark | Intraday watch rows |
| Delivered channels and produced artifacts | Transport results written to channel receipts, and postflight digests for the brief report, plan and card | Postflight, watchdog and delivery health |
| Readability, quality and investment interpretation | Deterministic rules for size, layout and policy wording. Semantic interpretation stays with the author or offline evaluation | Publication styles and review |

HK liquidity figures in reports and intraday prose come from a same-generation
source headline via `|cite`. The citation retains available source, publication
time and link, and labels any gaps, including date-only precision. Monthly
leverage-decay figures are brief-only and use that generation's
`breakeven_math`. Report and intraday prose discuss the risk qualitatively.

Modern report and intraday recovery uses a validated payload recorded after
a failed send when one is available, and otherwise renders the deterministic
preflight block. Telegram recovery and normal sends share slot-keyed delivery
evidence. The historical first-line and numeric-prose checks still read
older artifacts. The factual contract covers values and identity on the
reference. It does not evaluate whether every interpretation in the
surrounding sentence follows from that evidence.

### Scheduled market cards

All HK and US report slots use `report.assemble_message` and
`chat_card.render_report`. Intraday and overnight cards share the grouped
plan section through `chat_card.plan_summary`. The morning card separates
active orders from passive observations, including its plan-only fallback. Holdings follow the summary and indices.
Pending orders stay separate from rulings and passive stances grouped by detail.
The signal table omits stops already routed to pending items and names those
tickers alongside the table. Its row count cannot replace `signal_count`.

`ClaimRenderer.section_claim_lines['metrics']` maps standalone report pointers
to the resolved sentence, metric name and formatted value. Complete groups from
`quote_coverage` and `signal_count` move to signals. Complete
`session_review/counts` move to the recap when the plan is available.
`plan_context/open/<index>/pct` travels with its active plan row. Inline
commentary and incomplete count groups stay in the author's section.
The original draft and validation receipts retain all references.

Hard-stop overdue labels require an open debt with matching breach ID, exact
rule, ticker, standing age and overdue flag. Notice snapshots carry open debts
from the same ledger read for replay and delivery receipts. Archived notices
and legacy followups without IDs retain risk details without an overdue label.

### Report presentation linter (`clawock lint-reports`)

`src/clawock/harness/report_lint.py` and `tests/test_report_lint_rules.py`
enforce eight presentation invariants across scheduled reports and intraday
cards. They run locally via `python3 -m clawock lint-reports` and
`pytest tests/test_report_lint_rules.py`, and are required CI gates in
`.github/workflows/ci.yml` (`lint`, `checks`, and `unit-tests`).

1. **No semantic text parsing (`no-semantic-text-matching`)**: an AST scan over
   `chat_card.py`, `report.py`, `intraday_postflight.py`, `brief_render.py`,
   `brief_card.py`, `market_data/analysis_text.py`, and `reporting/**/*.py`
   follows module imports, direct imports and simple assignment aliases for
   `re.*` calls. Comparisons of split or partitioned text with action labels
   emit an advisory `text-derived-action` warning under the same reasoned
   whitelist. The blocking rule also checks Chinese semantic string comparisons
   (`硬止损`/`计划`/`条件为`/`执行状态`/`已挂账`/`转高低质` etc.). Pure
   syntax, typography (such as `clean_headline` word-boundary truncation),
   protocol, anti-leak, and LLM-prose validator patterns must be registered in
   `SEMANTIC_REGEX_WHITELIST` with an explicit reason and may never contain
   forbidden domain-semantic keywords. Missing or partial structured data
   leaves the unsupported section as prose. Only explicit offline callers of
   `archive_card.replay_sections` or `replay_report` reconstruct historical
   tables. Publishers never import that adapter. CI requires an empty
   `LEGACY_DEBT_REGISTRY`.
2. **Preserve Markdown tables (`preserve-markdown-tables`)**: statically bans
   table-flattening helpers (such as the removed `wechat_market_rows`) and
   asserts that summary, holdings, signals, and intraday observation tables
   remain valid Markdown tables on both WeChat and Telegram (identical modulo
   `**` bold highlights).
3. **No internal diagnostic leaks (`no-internal-leak`)**: rejects `Validation
   FAILED`, `HARD_DEFECT`, `正文硬伤`, `[omitted]`, Python tracebacks,
   internal status/error codes, unresolved `[[/ctx/...]]` / `{{...}}` tokens,
   and raw internal IDs outside `**欠着的账**`. Degraded cards must emit
   user-facing `chat_card.MISSING_VIEW`.
4. **Fixed section order (`fixed-section-order`)**: requires exactly one
   `**我的看法**` heading per cron report, intraday card, or pre-open brief
   card and enforces canonical section order (including `**风险待复查**`
   preceding the trailing `---` gold notice on pre-open brief cards, and
   trailing `---` blockquote health warnings across all slots).
5. **Structured merged action/risk table (`structured-action-risk-table`)**:
   `**操作建议与风险提示**` must be one Markdown table (`标的 | 计划与执行 |
   风险记录`), strictly one row per ticker, with no leaked raw plan/risk lines
   and proved via structured-input mutation tests.
6. **Dual-market intraday parity (`dual-market-intraday-parity`)**: HK and US
   intraday `**本档变化**` share one structured rendering path and identical
   4-column schema (`代码 | 变化/风险 | 前高/距% | z`) with zero stray signal
   or soft-change bullets outside the table.
7. **No standalone number lines or duplicate facts
   (`no-orphan-numbers-or-duplicates`)**: rejects number-only lines including
   quantities with units. This is a secondary check on the finished card.
   Its units come from `report_metrics.SCHEMA`. The same schema binds exact
   paths to subjects, metric names, units, formats and table ownership across
   scheduled market reports, intraday judgments, the morning decision brief
   and weekly review. Display formats are declared under `/display`; the
   morning and card renderers consume those declarations instead of local
   numeric formatters. Whole-line snapshots, action claims and citation-source
   readings use the same declarations, and handwritten literal detection
   derives its unit vocabulary from them. A missing declaration or subject
   blocks the claim before expansion and earns no receipt. Only registered
   numeric references reach the writer; citation text cannot embed reference
   tokens. A standalone reference produces a labeled statement.
   Hand-written decimals, currency amounts, unit-bearing numbers and bare
   scalar lines are blocked, but plain un-unitized integers or Chinese
   numerals embedded in a sentence remain outside the structural gate and rely
   on the writer citing a declared field.
   The linter also rejects
   intra-section duplicate lines, holding quotes repeated verbatim in prose,
   top risk-review ages repeated verbatim in the merged table, and raw
   plan/risk claims echoed inside intraday judgment blocks. In risk reviews,
   indented continuations are checked within their parent bullet because
   different notices can share a deadline or reason. Delivery records require
   the entire contiguous notice. Date-only reviews retain their UTC date,
   while timestamps with offsets display in Hong Kong time.
8. **Offline golden baseline (`golden-baseline`)**: replays committed offline
   fixtures (`tests/fixtures/report_lint_goldens.json`, derived from real HK
   and US open/intraday/mid/close slots plus pre-open brief primary and
   fallback cards) across both channels and checks both lint cleanliness and
   exact snapshot match.

## Add-side strategy: one owner, three entries

The add side (evidence tiers, triggers, tranche sizing) has one implementation.
The policy **data** is `config/add-alpha-policy.json`; the **code** is pure
functions in plugins under `src/clawock/strategies/plugins/` (the `decision.*` import paths are views of them) that read no file, clock or network —
each caller loads the policy and the context it already holds and passes them in.

| Piece | Owner | Consumers |
|---|---|---|
| defaults for omitted keys, entry profiles, per-tier size, tranche sizing | `strategies/plugins/add_policy.py` (`READ_DEFAULTS`, `ENTRY_PROFILES`, `read_params`, `tier_terms`, `tranche_plan`) | brief packet, brief opportunity read, intraday add-side read |
| evidence families and authority tier | `strategies/plugins/add_alpha.py` (`classify_authority`, `confirmation_setup`) | brief packet; `evaluate-add-alpha` walk-forward |
| opportunity radar and the three-state reads | `strategies/plugins/add_side.py` (`radar`, `read_through`, `read_rows`) | `brief_preflight._opportunity_reads` (entry `brief`), `intraday_preflight` (entry `intraday`) |
| left-side scale-in ladder (rungs under the 20-day high, MA200 permission, invalidation) and its gates, **`authorize` mode** (first rung, non-leveraged, 0.25% book under exploration cap; one-field rollback to `observe`) | `strategies/plugins/left_side.py` (`ladder`, `observe`, `scale_in_setup`, `record_history`); rule data `config/left-side-policy.json` | both radars (`left_policy`), brief packet `quant.left_side` & bounded `technical.setups`, `assets/data/left_side_history.jsonl`, `evaluate-add-shapes --campaigns` |
| setup detection over bars | the `factors` service, `strategies/plugins/quant_factors.py`, mounted by the `live` rows of `config/strategy-plugins.json`; `decision/signals.compute_signals` is the name callers use and delegates to it | quant refresh, both radars, `evaluate-add-shapes` |

Entries differ only through `add_policy.ENTRY_PROFILES` and their inputs, never
through a harness branch or a second threshold:

| Parameter | `brief` | `intraday` |
|---|---|---|
| `close_confirmed` (wording of a breakout read) | `True` — settled bars | `False` — live print, close pending |
| price series | `memory/bars`, leveraged products read through their registry `signal_symbol` when it has bars (`add_side.read_through`) | the slot's cached bars for `signals.universe_details` (same read-through) |
| `information_lane` (graded news into `read_rows`) | no — the brief writes the morning files; its decision path uses the evidence graph via `classify_authority` | yes — `information.summary` |
| `anomalies` / `mover_news` | no | yes |
| `leveraged`, `policy` | from the registry / the policy file | same |

A threshold only one entry should apply belongs in the policy file as a key, not
in a caller. Parity is pinned by behaviour, not by searching source:
`test_both_readers_build_the_same_radar_from_the_same_signals` and
`test_the_entries_differ_only_in_how_sure_the_close_is`.

### Left side (`authorize` mode, bounded first rung)

kcn 2026-09-26 「我个人偏左侧交易…不能只有右侧确认」, 2026-09-27 「还是要加上，
只是看怎么用，不可能只有单边右侧交易是好的」, and 2026-12-28 authorized enabling
`mode: authorize` under the conservative bounds recommended below (without
placing orders automatically or changing existing positions).

**Live form: `mode: authorize` (bounded).** When a held, non-leveraged name closes at
least `min_depth_atr` ATRs under its prior 20-day high while above MA200, both radar
entries still print an unsized `wait` row with `kind: left_scale_in`, the first rung
and the invalidation (`test_both_entries_read_the_left_ladder_as_an_unsized_wait`); the
brief packet records `quant.left_side` — rungs, invalidation, MA200 floor and the
first gate that would hold it back (`leveraged_excluded`, `thesis_unrecorded`,
`thesis_not_intact`, `negative_information`, `peer_laggard`, or none). Only when
**all five gates pass** (`gate is None`) does the packet add a bounded `left_scale_in`
setup to `technical.setups`: **first rung only** (`authorization.max_tranches = 1`),
**non-leveraged only** (`leveraged = exclude`), sized at **0.25% of the market book**
(`authorization.tranche_book_pct = 0.0025`) and counted inside the existing
`exploration_max_book_pct` cap (`test_left_side_authorize_mode_emits_bounded_first_rung_setup`).
**Rollback:** set `left_side.mode` back to `"observe"` in `config/left-side-policy.json`
to immediately disable left-side authorization and sizing while keeping ladder display
and daily `assets/data/left_side_history.jsonl` recording intact
(`test_left_side_is_observed_and_recorded_never_sized`). Forward review gate: after
collecting ≥20 gate-passed, first-rung filled samples, verify that 20-session return
per deployed unit beats always-in holding and gate-passed outperforms gate-blocked.
Every brief still appends one row per date to `assets/data/left_side_history.jsonl`, a quiet day included.
The brief renders an **observe-only cash scenario** after packet compilation
(`decision/dca_ladder.py`). It cannot change setups, scores or approved sizes.
The daily history's optional `cash_observation[leg]` carries currency, budget,
remaining, reads and monthly buy snapshots (ticker, date, price, shares and
gross amount). `previous_month_buys` captures late fills after the last brief
of a month without charging them to the next one. Use the latest snapshot
per calendar month, never sum snapshots.
All buys consume the shared leg budget, including unrelated entries and since-sold
names. Sales do not refill it. The lower of the nominal limit and a fraction of
current invested leg value applies, with cash also bounding remaining spend.
Each name is a mutually exclusive scenario. Each buy advances one rung for
that name. Levels refresh daily and must undercut prior monthly buys.
Weights split the full budget before name, position-room and whole-lot limits.
Only a fresh, direct, non-leveraged signal above MA200 and invalidation with an
intact thesis, active nonnegative information and clear peer and risk gates
can show an amount. Missing setup is expected in this simulation. Other
execution blocks stand. A break calls for review, never an automatic order.

Why this shape and not a sized one (run card `add_campaigns-20260927-12aa143a`
in `docs/research/run-cards/`, 27 Tencent names, split 2025-07-01, non-leveraged OOS):

| Measure | Value | Reading |
|---|---|---|
| left alone, per unit deployed | 0.64% vs always-in baseline 1.70% | no timing edge from price alone |
| daily P&L correlation left↔right² | 0.57 (IS 0.60; monthly 0.77) | same trades, not a hedge |
| left's beta on right / alpha after beta² | 0.78 / −0.72% of book a year at a 1% unit | more of the right side, slightly worse |
| Sharpe hurdle `corr × Sharpe(right)` vs Sharpe(left)² | 0.62 vs 0.42 (IS 1.33 vs 1.28) | adding left lowers risk-adjusted return |
| right + left at weight 0 / 0.25 / 0.5 / 1² | Sharpe 1.08 / 1.00 / 0.91 / 0.79; drawdown −1.79 / −2.47 / −3.30 / −5.45% | P&L rises only by taking more risk |
| months right lost (7)¹ | left lost too, −5.87% of book | amplifies right's bad months |
| per rung, unit return to exit¹ | IS 3.6 / 3.9 / 0.19%, OOS 1.56 / 0.23 / −0.69% | the third rung is the weakest in both halves |
| five 3-month walk-forward folds, left mean¹ | 7.89 / −0.80 / −4.10 / 6.10 / 0.86% | regime-dependent |

¹ One-off analysis on the same series, not in the card.
² From the `left_vs_right` block, which `evaluate-add-shapes --campaigns` gained
later the same day (#2040); the card predates it and holds only `families`, so
these rows are not in it. `clawock evaluate-add-shapes --campaigns --source tencent`
prints the block again, on the data of the day it runs, not these exact figures.
The unmarked row and the figures quoted below are in the card's `families`
(#2185).

The combined family's OOS interval turning positive (+0.05% lower bound, 401 vs
172 campaigns) is more campaigns pooled into one mean, not diversification. The
`proposed_sizing` row is a linear rescale of fixed units and is not a tradeable
forecast. The one plausible source of an edge the price test cannot see is the
packet's thesis / information / peer gates, which have no point-in-time history
before 2026-07/08; they can only be measured forward, which is what the history
file is for.

Forms not taken, and what each costs:

- *Joint budget with the right side, allocated by marginal contribution* — the
  allocation this evidence gives left is zero; taking it would be the rejection
  again under another name.
- *Separate small sized family now* — adds right-side beta with negative alpha
  and unreplayed gates; small size bounds the loss but not the fact that it is
  unsupported.
- *Narrow gate opened live, gate measured afterwards* — the gate is the
  hypothesis; sizing before it has a sample commits money to the hypothesis.
- Cost of `observe`: no system-sized left trade until the sample exists, and
  kcn's own left trades are outside the ledger's campaign ids.

Still rejected, not reopened: the MA200-free deep dip (`left_no_ma200`, OOS
drawdown −14.93% of book), the left rule on daily-reset leveraged products
(negative in both halves), and right-side pyramiding (marginal unit no better
than random entry).

**Pending kcn decision** (recommended values, not applied): switch
`left_side.mode` to `authorize` once `left_side_history.jsonl` holds at least 20
gate-passed ladders whose first rung filled, their 20-session mean return per
unit is above the always-in baseline over the same dates, and gate-passed beats
gate-blocked; then authorise **rung 1 only** (rungs 2–3 stay printed, not sized),
non-leveraged, at 0.25% of the market book per campaign inside the existing
`exploration_max_book_pct`, not in addition to it. Each number in that sentence —
the 20, the rung count, the 0.25% and the shared cap — is kcn's to set. The
left terms live in `config/left-side-policy.json`, not in
`add-alpha-policy.json`, because that file's hash is the exploration campaign id;
editing it would reset every one-tranche-per-policy count.

## Intraday decision and delivery boundary

The full contract — context layering, card blocks, workflow ownership,
objective and compliance gates — is [`intraday-agent.md`](intraday-agent.md).

The preflight gives the model its complete decision context. It includes every
open plan (including zero-share watch decisions), watch levels, all held-name
peer scans, source status, setup and T+0 reads, prior semantic state, a compact
all-holdings sweep, and soft candidates. The 3% anomaly threshold guarantees an
alert; it does not decide the model's agenda. Soft candidates include 1.5–3%
moves and names near the existing 20-day radar level. The model judges which
candidate matters, how primary evidence changes the thesis, and how plans and
strategy metadata constrain an action. Brief WeChat copy is a separate output
constraint. Reducing noise means fewer user wake-ups, not fewer decision inputs.

A full card follows a fixed layout contract (the block list lives above
`compose_card` in `intraday_preflight.py`; `test_card_layout_contract` and
`test_preflight_main_never_rewrites_the_analyzer_table` enforce it): title, a
P0 line only when one newly fired, the 变化 line (naming the ticker and what
changed for a soft candidate), `⛔` lines (unverified quotes said once, with
since when the same names have been carried; an unread information source by
name, without the exception class), then the analyzer's market strip, book
line and holdings table **byte for byte**, one `↑` pointer line naming the
rows with a new move/trigger, the signal block with only the signals new
today, the candidate sections, then `▎持续状态`: signals already delivered
this session as one `今日已报、仍在` line, the book risk line, each held
leveraged leg against its underlying's move with the gap in pp — then the
`🛰️ 加仓侧` block exactly as before, the model's `▎我的看法` after the whole data block, and
advisory checker findings last. `⛔` is only data
health and `⚠️` only the analyzer's signal header. All of this is copy only:
the model still reads the full `signals_detail`, `source_signals_detail`,
`full_holdings` and `quote_coverage`.

The shared HK/US delta compares stable condition identities, including the
first appearance of a soft candidate or a breach that trading day, plan status and
source health. Breaches compare as the session's seen set, so a ticker flickering
across a bucket edge back to a state already delivered today stays quiet. The first session slot, a material condition change, or incomplete
evidence gets a full card. **The 2026-09-24 silence contract was overturned by kcn on 2026-09-25 (「全部都正常发」, as in the 2026-07-27 removal of the intraday delta gate); `always_full` is on and is final, and the silence code below runs only when that config is explicitly set to false:
every slot sends the full card; an unchanged one says `变化：无…` and its
judgment is delivered as written. A short honest line (`本档无实质变化…`, under
the 60-character floor) stays exempt from the floor. Unchanged-slot prose may
keep the prior view without citing a field, but any concrete reading or external
source in it still needs a same-generation reference. The writer self-reports
`new_signal_claim` in its JSON; `true` on an unchanged slot falls back to the
minimum card with `semantic_unchanged_new_signal` recorded in the author ledger
while still delivering normally. There is no text-matching gate for new-move
claims.** With the
switch off, a healthy unchanged slot records a `no_change`
heartbeat and exact-slot marker without sending to WeChat or Telegram. A slot
with only a new soft candidate asks the model to choose whether to speak; an
exact `SILENT` response records the same audited quiet outcome. The watchdog
accepts only that matching marker; a failed postflight or missing marker
remains eligible for its normal fallback. The
`always_full` switch in `config/intraday-delivery.json` can still force every
slot's full card. Portfolio `strategy` selects declarative exception values in
`config/intraday-strategy-policies.json`; the harness has no ticker-specific
investment branch. Escalation rules name a `subject` (`holding`, or its registry
`signal_symbol` as `underlying`) rather than a ticker, so every holding that
selects a strategy is checked against its own instruments. The silent outcome is
filed in the workflow-outcome ledger as final `no_change` with
`primary_delivery=not_required`, not as a pending or failed send. The analyzer's
generic headline feed stays out of the card but reaches the model as
`headline_feed`. A future maximum silent-streak heartbeat would need its own
config and an auditable cursor; none is enabled by default.

## Live information sources

Live free news and disclosures are a harness-neutral module, not a feature of
one lifecycle (kcn 2026-09-26: every entry that writes a judgment should be able
to use them, in any combination). `clawock.evidence.live_sources` owns the
logic; each harness only chooses sources, limits and labels and decides what
reaches its model.

| Layer | Owns | Where |
|---|---|---|
| source adapter | one request through the `http` seam, parse to raw rows | `market_data/tencent_news.py` (Tencent per-symbol search: type 0 announcements for `primary_disclosures.fetch_exchange`, type 1 media for `mover_evidence`; request, HKT time and window in one place), `market_data/primary_disclosures.py` (HKEXnews, EDGAR full-text search), `market_data/live_news.py` (Google News — URL/parser shared with `sentiment.py` —, Yahoo Finance RSS, 同花顺 7×24), `market_data/eastmoney_news.py` (东财 7×24, its own throttled gateway) |
| normalisation | publisher's own time, grade from the source's class, filing noise dropped by `config/filing-triage.json`, a `cite` that says which side of the caller's `fresh_since` the item is on; output `{source, grade, title, published_at \| filed_date, url, publisher, signal, stale, cite}` and per source `{status, as_of, stale, requests, cached, items}` | `live_sources.normalize` / `collect` |
| trimming | bounded per-ticker rows for a core packet; the whole list for a reference layer | `live_sources.summarize` (caller picks `per_ticker`) |
| budgets | per-request timeout, per-source timeout, wall-clock budget, per-source concurrency, per-source request budget, cache TTL — all in `Limits`, passed by the caller | `live_sources.Limits` |

Interface: `collect(market, tickers, *, targets, names, window_minutes, now,
http, sources, limits, fresh_since, labels, cache_path, session)`. It never
raises and never waits past `limits.budget_s`; a source that fails or times out
is named in `degraded` (not fetched is never "no news"). `clawock live-sources`
is the same call as a subprocess for a preflight that runs each collector as
its own process.

| Entry | How it calls | Sources | Freshness label | What reaches the model | A failed source |
|---|---|---|---|---|---|
| intraday slot | in-process, started before the analyzer, cache per session (`memory/.tmp/intraday-live-news-<m>.json`, TTL 20 min) | all seven | `盘中实时` / `开盘前旧闻` against the session open | `information.live` (4 rows a name), 同花顺 flashes merged into `market_flashes`; everything in reference `information_full.live` | `⛔ 资讯源未取到：…（不是无消息）` on the card + `information.sources` |
| brief | `clawock live-sources --market both --fresh-since last_close` as a WAVE1 node | HKEXnews, SEC full-text, Google News, Yahoo RSS, DeepSeek Search | `上次收盘后` / `上次收盘前旧闻` against each market's last close | context `live_information` (bundle `evidence`); packet `information.live` per name, summary `live` (two cites) and `live_information` (source health) | in `live_information.<m>.degraded` and the packet's source health — **not** a preflight issue (an issue exits the preflight 1, which the cron reads as a failed tool); the command itself failing is an issue |
| report | in-process after the analyzer, alongside the peer scan and mover probe | as the brief | against the session open | context `live_information` (`summary`, `sources`, `degraded`) | `live_information.degraded` |

Why the brief and the report leave out the two 7×24 feeds: the brief's em-news
node already writes Eastmoney's 7×24 into `em_news.json` in the same run, and a
market-level flash scroll is what an open session watches — per-name filings and
news are what a pre-open or phase report writes about. That is the criterion
for a market-level feed: an entry takes it only if it has no 7×24 product of its
own and is read while the market trades.

Adding a source: an adapter in `market_data` (one request, raw rows, raises on
a non-answer); one `Source` row in `live_sources.SOURCES` (label, grade,
markets, scope) and its planning rule in `live_sources.plan`; its request budget
and, if slow, its timeout in `Limits`; a row in the source table of
[`intraday-agent.md`](intraday-agent.md) §6; and here, the entries that take it.
A source is added to an entry by naming it in that entry's source tuple
(`BRIEF_LIVE_SOURCES`, `REPORT_LIVE_SOURCES`; intraday takes all).

DeepSeek Search is the one source here that is not key-less and not a GET: its
adapter calls `market_data/deepseek_search` (its own POST, the host-wide 5 QPS
gate, retries on 408/429/5xx), not the `http` seam, and grades each row by its
host (`host_grade`) rather than by the source. Tavily is not a live source —
its credits would not survive a query per issuer per slot; it runs next to
DeepSeek in `evidence/web_search` (§ Capabilities) for the anomaly search, the
brief's sector scan and the models' own searches.

## Capabilities: one owner, any entry

Every capability below has one implementation. An entry — `brief`, `report`,
`intraday`, or a new one — composes the ones it needs and passes what differs
as arguments. It never copies a capability, and it never imports a sibling
entry's module to reach one (kcn 2026-09-26). Entry modules
(`harness/{brief,report,intraday}_*`) are glue: they choose inputs,
parameters and what reaches their model.

| Capability | Owner | Consumers | What an entry passes |
|---|---|---|---|
| analyzer run and its stdout (holdings table, signals, ≥3% movers) | `market_data/{hk,us}_analysis` via `_harness_common.run_analyze`; parsers `_harness_common.parse_signal_lines` / `parse_holdings_anomalies` / `parse_holdings_rows` | report, intraday | market |
| active holdings and closed-position snapshot clearing | `portfolio/refresh.active_and_zero_closed` | HK/US quote writers | region book; numeric active selection from `portfolio/math.active_holdings`; preparation mutates the in-memory snapshot only |
| quote freshness (which holdings this run's fetch actually stamped) | `_harness_common.quote_coverage` over each holding's `data_source` | report (context + a `⛔` line in the block, #2176), intraday | market, portfolio path, run start |
| brief packet read budgets | `decision/packet.py` (`MAX_SUMMARY_BYTES`, `MAX_QUERY_BYTES`, `summary_view` + `SUMMARY_FOLDS`, `query_view`, `bounded_payload`, `read_budget_report`) | `clawock tool decision_packet_*` (refuses a read over its budget; the summary first folds reference blocks behind their section query and names them in `folded`), brief preflight (prints and records each read's ratio, and lists a read still over budget in `issues`), `ops/system_check.py` (`brief read budgets`, warns from 80% of the unfolded summary) | the stored packet; budgets bound what one tool call shows the model, never the stored artifact, so one oversized read cannot stop the generation |
| holding-independent stock discovery | `market_data/stock_discovery.collect` / `screen_snapshot` | `discover-stocks`, brief WAVE1, decision packet + summary, full brief and delivery/backstop card | workspace portfolio/registry exclusions and `config/stock-discovery.json`; one free US snapshot, research only; see [stock discovery](stock-discovery.md) |
| conditional intraday order advice | `decision/intraday_recommendations.build`; `market_data/intraday_bars.fetch`; `harness/intraday_recommendations.render` | intraday preflight, core packet, normal/fallback card | workspace, market, historical receipt, holding policies and open plan; manual only, no execution authority; [contract](intraday-research-workflow.md) |
| peer scan | `market_data/peer_scan.collect` | brief, report, intraday, dashboard, context tools | portfolio, legs |
| scorecard source identity | `scorecard_provenance.committed_source` / `record_live_snapshot` / `verify_committed_source` | dashboard builder, published artifact gate | Git-backed desks consume the committed ledger at a pinned `source_ref` (portable desks without Git explicitly report `unversioned_working_copy`); uncommitted runtime execution edits appear after their normal commit. The verification CLI defaults to that ref; `--ledger` explicitly checks another source. Dashboard settlement is replayed against available canonical bars, so bar revisions remain visible as mismatches. Brief execution writeback instead records `source_kind=live_snapshot`: complete settled rows in local `memory/scorecard-inputs/<sha256>.jsonl`, with `source_ref` and full/slice digests; `writeback_input` also preserves the before-writeback snapshot and its non-evaluation digest. `scorecard-provenance --metrics <brief-context> --check --recompute` reads that snapshot without re-settling newer bars; the snapshot must accompany the context when transferred |
| provenance code identity | `code_identity.git_commit` / `file_digest` | run cards, scorecard provenance | explicit workspace / file; short commit or null, sha256 prefix unchanged; `tests/test_code_identity.py` pins one owner |
| daily bars | settled raw store `market_data/bars.py` (`memory/bars`); live forward-adjusted series `decision/signals.fetch_bars` | ledger settlement, add-side radar, regime, quant refresh | symbol, count |
| valid daily prices and Tencent bad rows | `market_data/daily_prices` (`positive_price`, `clean_bars`), `market_data/tencent_daily` (`parse_daily_closes`, `parse_daily_bars`) | quant, regime, peers, regime evaluations | provider rows or OHLC dictionaries; skip malformed, non-finite and non-positive prices |
| successful artifact refresh | `harness/artifacts.refresh_json` | brief quant, regime, risk, factor/peer research and setup/review nodes | command, path, timeout, workspace; nonzero, timeout or no rewrite omits the optional result, retaining recovery files |
| persisted quant session | `decision/freshness.quant_row_for_session` | T+0 setups | signal symbol and latest completed market session; stale/undated rows contribute no ATR/RSI/z-score, source date and availability remain visible in the artifact |
| brief preflight deadline | `harness/deadline.run_bounded`, `run_budgets.BRIEF_PREFLIGHT_TIMEOUT_SECONDS` | brief public preflight entry, cron and fallback budget contracts | 600-second process-group ceiling; timeout replaces context/manifest with `preflight_timeout`, fallback and postflight refuse it; any other nonzero exit that recorded no preflight outcome of its own files `preflight=failed` (`preflight_crashed`) |
| report and intraday preflight deadline | `harness/deadline.supervise_preflight`, `run_budgets.REPORT_PREFLIGHT_TIMEOUT_SECONDS` | report and intraday public preflight entries | 600-second process-group ceiling. A timeout records the slot failure as `preflight_timeout` and exits 124. Existing terminal and shipped outcomes are preserved. |
| HSTECH dated daily closes | `market_data/hstech.fetch_hstech` | live regime, regime evaluations (including combined regime) | start/end/count; shared `market_data/tencent_daily` request/parser; malformed rows skipped, research fetch errors propagate, live caller degrades to unknown |
| history session keys | `decision/session_history.normalize_days` | setup and factor review | explicit source dates, otherwise nearby local daily-close evidence; legacy files remain unchanged |
| live news and disclosures | `evidence/live_sources` + adapters (§ Live information sources) | brief, report, intraday | sources, `Limits`, `fresh_since`, labels |
| web search, DeepSeek and Tavily side by side | `evidence/web_search` (`search_all`, `merged_items`, `degraded`); access in `market_data/deepseek_search` and `skills/tavily-search` | `anomaly_search` (intraday tier 3), `clawock web-search` (brief Step 3, `tavily_resolution_queue`, stock-analysis skills, chat) | providers, each provider's options (Tavily `bucket`); each provider's call policy is the caller's, its limit is the provider's (`docs/reference/data-coverage.md` § Web 搜索 provider) |
| Tencent per-symbol news/announcements | `market_data/tencent_news` | `primary_disclosures` (type 0), `mover_evidence` (type 1) | symbol, feed type, window, `http` |
| mover evidence | `market_data/mover_evidence.probe` | report, intraday | tickers, market |
| add side | § Add-side strategy | brief, intraday | `add_policy.ENTRY_PROFILES[entry]` |
| open plans and their triggers | `decision/plans` (`open_decisions_context`, `triggered_conditions`) | brief, report, intraday | leg, today, quotes |
| card action classes: today's order, an owed exit, or neither | `decision/plans.plan_holds` (names the plan holds), `decision/risk.open_debts` / `leg_debts` (open breaches with no execution, acknowledgement or override), `strategies/plugins/intraday_policy` (`strip_suppressed_signal_lines`, `without_conflicting_orders`); rendering rule `harness/chat_card.stop_is_action` / `debt_rows` | report and intraday cards (待你处理 / 欠着的账 / 信号), report and intraday postflight (`validation.check_plan_consistency`) | plan context, the leg's ledger debts, holding policies; a stop on a name the plan holds is a signal, not a to-do; a breach the ledger still owes is printed until one of the three exits is recorded; the prose check flags, the model rewrites (intraday: once, revisable) |
| session recap and risk follow-ups | `decision/session_review.build`, `decision/risk.followups`; rendering `harness/chat_card.review_sections` | report/intraday preflight and cards, report watchdog; `clawock risk followups` | existing dated plan, execution ledger, same-session delivered intraday state, risk ledger; read-only, bounded, deadlines rechecked at consumption; see [session reviews](session-reviews.md) |
| risk swap buy contract | `decision/actions.is_risk_swap_buy` / `paired_swap_sells` (shape); `decision/packet._swap_leg_issues` (authorization) | plan schema, brief postflight, off-host fallback | setup-free risk-rule buy needs a sell in the same group; both legs need positive integer shares; only the packet can authorize its source/target, amount and lot; ordinary adds retain technical traces. Prompt owner: daily-deep-brief SKILL, fallback adapter/repair only route to it |
| breach enforcement (forced vs respond) | `decision/risk.RESPOND_ONLY_TYPES` / `forces_action` | packet `_risk_map` / `_constraints`, brief postflight, `record_stances` | a guardrail row; the four caps (`single_name`, `leveraged_exposure`, `factor_concentration`, `beta`) name no destination and oblige an answer — a trim or a hold with its reason — never a sell; hard stop and `regime_delever` carry `swap_to` and stay forced; an unlisted type forces; adds on a breaching name stay shut either way (#2839) |
| unheld swap targets | `decision/packet._swap_target_rows` / `decision_row`; quotes from `harness/brief_preflight.unheld_quotes` | packet `swap_targets`, `validate_plan_constraints`, off-host fallback | swap mandates, holdings, quant rows; a target the book does not hold gets a row with price (basis and date stated), order unit and mandate, writable only as the paired buy leg; an HK target without a fetched board lot is refused |
| model-defined features | `market_data/compute` (`evaluate`, `verify`, receipt store); tool `compute` | brief, report, intraday prose; each postflight numeric gate via `validation.with_compute_receipts` | an expression over stored daily bars, optional `as_of` and `unit`; returns the value with a replayable receipt; see `decision-architecture.md` |
| observations under rule outputs | `tools/observation_tools.Observations`; field semantics in `context/intraday_layers.field_semantics` and packet `judgment_contract.rule_outputs` | brief, intraday | ticker and kind (`bars`, `factors`, `events`); measurements are returned apart from the policy opinion attached to them |
| plan review channels | `decision/receipts` (channels, codes); `decision/packet.review_plan` / `validate_plan_constraints` / `bind_policy_review` | brief postflight, off-host fallback, page and card render | plan, packet; fact and feasibility findings refuse, strategy findings are stamped on the decision as `policy_review` and never refuse; see `decision-architecture.md` § Proposals and the three checks |
| unheld proposals | `harness/brief_preflight.proposal_universe` / `unheld_quotes`; `decision/packet._proposal_universe` | packet `proposal_universe`, plan review | names with stored daily bars; priced at the stated close or quote; `authorization: entry_gate_required` |
| method evidence and prospective comparisons | `decision/proposals`, `method_evaluation`, `method_trials` | brief pre/postflight, `evaluate-methods` | frozen proposal inputs and receipts; method payoff separate from probability; three independently submitted arms share capital, horizon and costs; descriptive shadow reports never select a live method |
| strategy plugins and parameter proposals | `plugin_host/kernel` (mount, services, reversible effects); `strategy_lab/plugins/walkforward` (search and gate) | `clawock strategy-lab`; the brief runs `strategy-lab record` after delivery and verifies input releases for subsequent scores | rows in `config/strategy-plugins.json`; a proposal is `candidate` or `refused` and always `live_permission: false`; see [strategy plugins](strategy-plugins.md) |
| decisions ledger | `decision/ledger` (`load_decisions`, `write_decisions`) | brief postflight, dashboard, settlement, plans | path |
| trading-prose vocabulary | `prose_validation` (pure identifier/pipeline checks); `automation/output_validate.validate_sections(trading_prose=True)` | weekly generation/repair and harness postflights | text, label; harness preserves its advisory policy |
| Publication facts | `prose_claims.ClaimRenderer` and the authority table above | every market postflight, brief sidecars | same-generation references, deterministic values and units |
| Placeholder / length checks | `harness/validation` | every postflight | critical keywords, `warn_max` |
| Concentration claims | `portfolio/guardrail.plan_trim_projections`, `decision/brief_prose`, `portfolio/trim_claims` for historical prose | brief validation and render, dashboard decision timeline | same-generation book, decision, price basis and cited field |
| remaining-position day P&L and quote session | `portfolio/math.day_pnl` / `holding_session` | HK/US quote writers, aggregates, integrity, dashboard session labels | held shares, raw current quote, previous close, same-session fills; oldest shares consumed first on sales; realized sells stay in the realized ledger |
| quoted session return | `portfolio/math.session_change_pct` | HK/US analyzer tables, brief, dashboard movers, evidence and T+0 setups | current quote and trusted prior close; the analyzer table and dashboard publish two decimal places for mover classification |
| brief trading-day gate | `sessions.brief_closed_reasons` | brief preflight, postflight and watchdog, dashboard artifact freshness | the brief's HKT date for both exchange calendars |
| two-currency book totals | `decision/book.pnl_totals` | brief preflight, plan normalization/validation, fallback card | finite HKD/USD legs, positive USDHKD; historical runtime records stay unchanged |
| brief report and card from the model's plan + judgment | `harness/brief_render.render_from_workspace`; the judgment skeleton is `decision/packet.judgment_template`, its check `validate_judgment_overlay` | brief postflight (host cron and off-host), `clawock brief render`; the off-host `automation/brief_fallback` only feeds it (single turn: `SINGLE_TURN_ADAPTER` maps the skill's tool/file steps onto one `{"plan", "judgment"}` reply, written with a receipt that `clawock-brief-fallback --verify-receipt` checks in the rehearsal) | workspace, date; no path writes the report by hand |
| brief remaining-share target consistency | `decision/plan_prose.judgment_plan_share_conflicts` | brief postflight, workspace renderer, Pages projection with the normalized plan | compares explicit “减到 N 股” targets by ticker; a conflict is critical, the renderer preserves previous files, and the projection cannot mark the overlay valid. This checks agreement, not sizing correctness: `trim_projection.shares` is shares sold, not shares remaining |
| brief card | `harness/brief_card.build_brief_card` (card file → plan fallback, harness-owned candidate section, `brief_url`, usage footer) | brief postflight (primary send), brief watchdog (backstop, footer reused from the receipt), `brief_render` (link) | date, packet, footer |
| card usage footer | `providers.openclaw.current_cron_run_usage(job=…)` identifies the live session via the matching cron header and a recent write, with a live task row for the same job as fallback. The session trajectory identifies native Codex turns. Their rollouts supply token counters even while OpenClaw's transcript mirror is pending. | report, intraday and brief postflights at send time via `harness/run_usage` | Model, context and cache hit; ↑ is usage recorded by send time and Σ adds this job's earlier runs today. Codex dollars are estimates at the configured rates. A missing price or usage record leaves the affected amount out. |
| send transaction | `_watchdog_common.send_under_claim` (mark mid-send → send → receipt → release only if the receipt landed); claim/receipt names in `automation/delivery_receipts` | brief, report, intraday postflights | claim path (None = no claim), send, receipt writer |
| per-channel send policy | `_watchdog_common.send_per_policy` | every postflight | kind, message, per-channel renders |
| watchdog in-flight wait | `_watchdog_common.wait_out_inflight` / `log_after_wait` over `attempt_still_running` | report, intraday watchdogs | refresh, budget, poll, log fields |
| regeneration window | `_watchdog_common.same_generation_window` | report, intraday watchdogs | `window_s`, `backward_s` |
| workflow outcomes | `automation/workflow_outcomes` | brief and report pre/postflights, watchdogs (`_watchdog_common`), cron heartbeat, dashboard | job, slot, stage |
| schedule contract | `scheduling.load_contract` (cron timeouts against watchdog judgement times) | ops, watchdogs, tests | — |

A stage's `pending` start marker never replaces an outcome already recorded for
that stage. Beyond that, a slot's row belongs to the attempt that delivered it:
every preflight and postflight (brief, report, intraday) asks
`_watchdog_common.slot_shipped` once, before it can write or send, whether an
earlier attempt already delivered the slot to WeChat. If so it files no stage or
heartbeat for the slot, whatever its own outcome (input or preflight failure,
rejected prose, fresh diagnostics, an intraday `no_change`), so a retry or a
later re-run cannot erase or rewrite the delivered attempt's record. It still
does its other work: a preflight writes its context and exit code, the brief
early exit still closes the publish gate, the report and intraday postflights
still commit the data plane. A postflight retry whose input or preflight broke
exits as an idempotent skip (`already_delivered`, exit 0). The report upgrade
(a fail-closed data block superseded by a validated report) delivers, so it
records as before.

Workflow outcomes use the published ledger only when the local ledger is absent.
An existing but unreadable local ledger produces an empty view with
`ledger_unreadable` and a monitoring epoch at the retention window's start.
Stage writers warn and skip their write; publication refuses to replace either
copy. Preserve the damaged file and restore a validated local ledger before
resuming observation. Product execution and delivery continue independently.

Parameters (windows, freshness, budgets, concurrency, timeouts, TTLs) are
module constants or a dataclass the caller passes (`live_sources.Limits`).
Per-profile values are declarative config under `config/`. None of them is a
literal inside one entry's `main`.

### Adding a capability: where it must be registered

1. Code in `src/clawock/<plane>/`. Network and file IO goes in a
   `market_data` adapter. Rules in `decision` / `evidence` take their inputs
   as arguments. An entry module holds only glue.
2. Parameters go in a module constant, a caller-passed dataclass, or `config/`,
   as above.
3. A row in the table above: owner, consumers, what an entry passes.
4. The plane's own registry, where one exists:
   - a live source: § Live information sources;
   - an add-side key: `config/add-alpha-policy.json` and
     `add_policy.READ_DEFAULTS`;
   - an intraday card block or context field:
     [`intraday-agent.md`](intraday-agent.md) status table, the
     `compose_card` block list, `context/intraday_layers.py`;
   - a brief context field: `context/brief.py` `CORE_FIELDS` (budget-checked);
   - anything that prints the brief time:
     `test_every_artifact_that_prints_the_brief_time_reads_the_constant`.
5. A send goes through `send_under_claim` with a `delivery_receipts` name. A
   watchdog holds an in-flight slot with `wait_out_inflight`.
6. Tests: one behaviour test per consumer entry. When two entries share a
   capability, add a parity test fed the same input (see
   `test_both_readers_build_the_same_radar_from_the_same_signals`,
   `test_forbidden_phrases`, `test_tencent_news`).

### Known forks still open

Recorded so nobody copies from them. Each needs either a file another
change is holding, or a behaviour decision; a refactor cannot settle it
alone.

- `intraday_preflight` imports `parse_hk_indices` from `report_preflight`, and
  both preflights carry a `collect_peers` wrapper. They differ only in the
  failure value (`{}` vs `{'_error': …}`). Both belong in `_harness_common`.
- `intraday_postflight` imports `can_silence` from `intraday_preflight`.
- `brief_preflight._fetch_hk_results_notices` builds its own Tencent
  announcement request (type 0, `n=20`) instead of going through
  `market_data/tencent_news`.
- `BRIEF_LIVE_SOURCES` and `REPORT_LIVE_SOURCES` are the same tuple, declared
  in each entry.
- `brief_preflight` nodes carry their subprocess timeouts as literals inside
  each `_node_*`. A per-node table next to `NODE_ORDER` would let
  `scheduling.load_contract` check them against the cron timeout.
- Tencent daily-kline readers: `decision/signals.fetch_bars`,
  `decision/regime.fetch_hstech` / `fetch_us`, `market_data/benchmarks`,
  `market_data/peer_quotes.tencent_closes`, `portfolio/risk`,
  `market_data/bars.fetch_tencent`, `evaluation/combined_regime.fetch`. They
  differ in behaviour, not just in spelling:
  - the window end: each one computes it (today, or the caller's), never a
    literal — a pinned end froze combined_regime's HK legs for months (#2177);
  - a non-object symbol node raises in some and reads as empty in others;
  - `portfolio/risk` prefers `day` over `qfqday` on the forward-adjusted
    endpoint;
  - transport, timeout and retry differ.

  Merging them means choosing one behaviour.
- Watchdog slot identity: report and intraday share a five-minute future
  tolerance for legacy receipts. Their freshness and regeneration windows
  differ (hours-apart phases vs 30-minute slots).
- `decisions.jsonl` readers: `ledger.load_decisions` raises on a corrupt
  line, `plans._load_ledger` skips it, and `publish/decision_map.build`
  parses inline and raises on a missing file.

## Context contract

Brief preflight requires both market price refreshes to succeed before taking a
snapshot or compiling decisions. A failed refresh exits 1 and replaces the current
date's audit context and manifest with a `price_refresh_failed` generation, without
portfolio values or a decision packet. The other market may already have refreshed
its portfolio region; that partial book is not published as a brief. Off-host
fallback refuses generation, and postflight writes a closed publish gate and exits
2 before normalization, rendering, commits or delivery. Other collection warnings
still produce the normal context with explicit `issues`. Dashboard context selection
skips `market_closed`, `price_refresh_failed` and `preflight_timeout` stubs to preserve last-good
brief-derived cards.

OpenClaw 2026.7.1 does not have one universal context allowlist. Normal chat
injects the five identity/tool bootstrap files plus `HEARTBEAT.md` and
`MEMORY.md`; isolated cron injects only the five-file runtime allowlist;
heartbeat-light keeps only `HEARTBEAT.md`; bootstrap-pending and subagent runs
have their own rules. `src/clawock/context/manifest.json` records each profile, the
lazy skill/memory capability roots, conversation-history ownership and the rule
that clawock never narrows OpenClaw's tools implicitly.

`clawock context audit` fails visibly when an injected file is missing/empty or
when moving `skills/`, `MEMORY.md` or `memory/` would silently remove
catalog/search capability. With no `--profile` it audits every profile and fails
if any one of them does — a file that only the interactive profile requires is
not covered by auditing isolated-cron alone. This is broader than comparing prompt text:
the skills catalog contains metadata rather than skill bodies, memory search can
remain available where `MEMORY.md` is not injected, and session history belongs
to the runtime rather than the bootstrap bundle.

`clawock context assemble` gives another runner the equivalent bootstrap. Skill
bodies remain lazy: the catalog is only an index, and only an explicitly selected
`skills/{name}/SKILL.md` is added. This preserves normal chat context and avoids
silently loading every skill into every run.

The runtime-required root files and capability directories must not move before
every active profile passes its parity gate. The manifest owns the portable
definition and audit gate; it cannot make an OpenClaw binary consume a different
path. The full adapter and cron cutover contract is in
[`openclaw-adapter.md`](openclaw-adapter.md).

Standalone runs instead list context files in `clawock.json`. Every document and
the assembled bundle receive SHA-256 certification in the runtime request and
published manifest. The command protocols are specified in
[`runtime-protocol.md`](runtime-protocol.md).

## Artifact contract

An `ArtifactSet` has one `generation_id`, and every member must carry the same
ID. This is the runtime-neutral seam after model deliberation: a runner may use
OpenClaw, a direct API or an interactive coding agent, but validation and publish
must reject artifacts mixed across generations.

## Workflow pack contract

Package data under `src/clawock/workflows/packs/<workflow-id>/` owns reusable
semantics:

```text
investment-decision/
├── SKILL.md
├── workflow.json
├── agents/openai.yaml
├── references/decision-contract.md
├── references/decision.schema.json
├── references/outcome.schema.json
├── references/improvement-proposal.schema.json
├── assets/decision.example.json
├── assets/order.example.json
└── assets/outcome.example.json
```

`workflow.json` is the machine-readable discovery and parameter contract;
`SKILL.md` follows the open [Agent Skills specification](https://agentskills.io/specification)
and is the runtime-facing procedure; references and assets are loaded
progressively. Python validators remain package code so neither a runtime nor a
profile can silently edit financial or provenance invariants by changing prose.

### Canonical plan revisions

Brief postflight reconciles the complete decision set for the plan date under
the ledger lock. Replaced or removed pending decisions are removed from the
ledger so every scored row still traces to the canonical authored plan. Other
dates and conversation mind records remain intact. A revision that would remove
a decision with recorded execution or a completed evaluation is refused before
any ledger mutation; those records require explicit historical reconciliation.
An unchanged retry preserves the existing evaluation and execution fields.

### Optional brief checkpoints

The eight `refresh_json` nodes persist each success or failure in
`memory/.tmp/brief-checkpoint-<UTC-date>-<attempt-id>.json`. Checks cover subprocess
exit/timeout, actual artifact replacement, JSON object shape and the regime's
completed-session validation. Failures also enter workflow outcomes as
`brief_check_failed`, grouped by command, retaining recurrence counts and times
for the published health card and daily health report. They still omit optional
context and do not add fatal preflight issues. A later success leaves earlier
failure evidence intact. Attempt files follow the host's temporary-file retention
(default 14 days); the outcome ledger retains its existing rolling health window.


### Book valuation provenance

Concentration carries a same-generation `valuation` view from
`portfolio.valuation.summary`: each active row is quote-marked, cost-carried or
unavailable, with the book's original source/session when present. Cost-carried
share uses the same `carried_value` denominator as concentration; an empty/zero
denominator is unavailable, not 0%. Explicit zero marks remain quote marks.
This metadata changes neither valuation nor risk thresholds and never asserts
quote freshness. Brief concentration/risk sections and dashboard exposure cards
show counts and mixed/incomplete-basis warnings. The dashboard keeps
`valuation_basis` before trimming a missing mark into a carried numeric value.

### Host intraday slots

The three Mode 7 jobs resolve by job name in `intraday_execution`. The existing
host wrapper checks that OpenClaw scheduling is disabled and serializes attempts.
Prepare owns quiet receipts. For an authoring turn the writer returns prose and
banner commentary together so the attribution comes from the same evidence.
Only a soft review can return literal `SILENT`. Path claims remain native to
intraday postflight. Before submission, a writer that supports revision can
retry a rejected judgment once within the remaining budget, using the same
packet and diagnostics. The same validation applies. Data-only delivery
marks 我的看法 unavailable and leaves the narrative receipt failed.
HK intraday groups changes and radar by ticker, keeping divergent readings,
proxy risk and the original holdings table. Postflight owns publication.
Runner events live in the configured per-slot JSONL ledger. Watchdogs retain
the original delivery and slot gates.

### Host daily deep brief

The `brief_execution` profile selects a single writer turn on the host. The
writer sees the skill, market writing rules, decision summary, judgment template
and generation-bound sizing and risk facts. The three draft objects go only to
the paths returned by prepare. The original validators, renderer, publication
gate and channel claims remain in brief postflight. The parallel book build
does not stand in for publishing the final brief.

If the chain is exhausted or the draft cannot be used, the runner requests
`report-pipeline brief submit --context-id <generation> --data-only`. Postflight
checks the bundle and sends the existing data-only card under the ordinary
delivery claim. It creates no plan or completed page. The attempt exits with
failure so recovery still checks for a full brief. The 08:46, 09:05 and 09:50
checks use the host ledger and any local retry invokes the same locked runner.

## Daily action contract

A validated v2 plan is the baseline. The brief writes its generation on the
decision rows. `decision.plans.daily_entry` projects one (market, ticker) row
with decision ID, generation, action and direction (cash, hold, add, reduce,
exit or T+0), shares and percentage, condition, price, validity, rationale,
event and debate evidence IDs, invalidation and review horizon. Older rows
use their decision ID for lineage. The ordered open projection has a digest.
Cash observation and hold carry no order. Each new plan must reconcile competing
strategies before booking. Separate historical episodes retain their scores.

1. Existing feasibility, evidence, execution, override and holding restrictions
   bind first. Settled or declined decisions cannot reopen older orders.
2. Use the newest applicable plan date per market and ticker before display
   limits. Preserve the first date and count of reaffirmations. A conflicting
   older order yields a visible ruling. An unresolved same-day tie suspends the
   name. The unbounded duplicate-add safety view still sees the full ledger.
3. Reports through close, check-ins and the dated dashboard snapshot consume
   this view. Intraday observations, risk notices, parameter releases and
   strategy scores carry no independent order authority. A close report can
   supply evidence for the next brief. It cannot rewrite today's orders.

The only temporary departure uses the existing US manual reversion lane on
an otherwise unplanned position. The last complete five-minute close must
exceed the preceding 20-close mean plus two population standard deviations,
be at least 2% above that mean and at least 1% above the preceding close.
These are conservative filters, not an estimate of expected returns. All
existing session, data rights, policy, position, liquidity, cost, cash and
evidence gates still apply. The maximum is one share and 10% of actual shares.
The intraday harness writes `plan_context.exception` with the baseline digest,
prices, shares, expiry and research and bar hashes into the same timestamped
generation and latest pointer used by the cards. No synthetic execution is
booked. Readers replay the latest receipt without a market fetch. A superseding
generation without the exception, a failed replay or five minutes from the
signal withdraws the unfilled entry. For a fill, reconcile the book and
buyback obligation separately. Revert the change via a reviewed revert PR
and refresh the checkout. Keep historical decisions and dated receipts.

### Scheduled card order rows

`decision.plans.order_rows` supplies structured records to report and intraday
cards. `order_lines` remains a final text projection for plain-text consumers.
The plan loader binds sell legs by date and decision group before filtering
the market or removing completed rows. A covered ticker suppresses a duplicate
stop reminder without proving submission or execution. Only explicit execution
evidence can mark a trade placed or filled.

For localized intraday declaration or literal failures the writer receives
the offending lines, constraints and current references. The runner applies
a line-numbered JSON repair to the original draft, retains the sidecar and
validates the entire result under the same deadline.

### Writer retry accounting

A typed intraday rejection may identify several independent draft lines,
including a final trigger line with registered choices. The runner applies an
exact line map to the original draft, retains its sidecar and runs the complete
save and submission checks. Ambiguous dependencies require the full packet.
A single display error may reuse the draft with referenced evidence roots.

Scheduled writer events distinguish missing usage from measured tokens.
Normalized USD fields separate list estimates (`cost_usd_list`), provider
totals (`cost_usd_reported`) and explicit `billed_cost_usd` receipts
(`cost_usd_billed`). Null means unknown. The frozen cohort benchmark includes
packet retries in write time, input, cache reads and list cost. It refuses
failed retries with unknown usage.
