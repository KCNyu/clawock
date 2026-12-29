# Frozen market authoring replay

Run from a checkout with the package installed, or set `PYTHONPATH=src`.

```sh
python -m clawock.harness.authoring_replay tests/fixtures/authoring-replay
python -m clawock.harness.authoring_replay /path/to/private/fixture > metrics.json
python -m clawock.harness.authoring_replay /path/to/private/fixture --record /path/to/runtime-capture
```

The command writes one JSON document to stdout. Exit 0 means the observed
validation and simulated delivery match the fixture. Exit 1 means they differ.
Invalid input exits 2. Default stub mode hands the frozen authoring result to
the existing market report or intraday prose validators, then files and retries
a simulated receipt in a temporary directory. It needs no network, notifier
configuration, live workspace or generation writer. Scheduled workflow commands
continue to own preflight, submit, watchdog scheduling and publication.

## Fixture schema 1

Use the [synthetic fixture](../../tests/fixtures/authoring-replay/fixture.json) as a
starting point. Keep real fixtures and runtime captures in a private directory
outside the checkout. Paths are UTF-8 regular files relative to their fixture or
capture directory. Use plain copies of historical files.

| Field | Meaning |
| --- | --- |
| `schema_version` | The integer 1. |
| `workflow`, `generation_id` | `report` or `intraday`, and the original preflight context ID. The brief workflow needs a separate validation adapter. |
| `context.primary`, `context.packets` | The completed preflight context JSON and an optional ordered list of frozen packet JSON files. Every document carries the same `context_id` (or `generation_id` for packet parts). Intraday slots without an authoring step are outside this entry point. |
| `prompt` | Frozen task text delivered to the executor. For a historical fixture, keep the captured prompt excerpt and document the source and any omitted messages. |
| `compute_receipts` | Optional list of frozen compute receipt JSON paths used by validation. Select the receipts from the captured run and omit the private `inputs` field when possible. Leave this list empty when the output uses no compute receipts. |
| `accepted_artifacts` | Map from artifact names to paths, including `prose.md` for a normal run. An empty map is valid for an incomplete run without a recovered draft. Supplementary UTF-8 artifacts get the shared core checks and hashes. The market validators cover the prose. |
| `empty_final_turn`, `on_empty` | Set the flag to `true` for a stub that returns no artifacts. The empty-output policy is `skip` by default and accepts `fallback` to simulate a Telegram-only deterministic block. |
| `simulated_channels` | Boolean `wechat` and `telegram` outcomes to return when a channel is attempted. |
| `expected` | Exact `validation_status` (`pass`, `warn`, `fail`, `empty` or `no_change`), delivery `kind` (`semantic`, `fallback` or `none`), and the final `wechat` and `telegram` booleans. |

For a normal run, freeze the authored draft before rendering as `prose.md`. Its
references must still be resolvable against the frozen generation. Preserve the
historical delivery evidence and stage timestamps alongside the fixture when
available. The simulator uses the common send claim and marker reader, checks
that a retry skips confirmed channels, and discards its temporary files. Its
receipt describes the simulated decision and includes a digest of the body.

## Runtime adapter and measurement

The Python `replay(fixture, executor=...)` interface accepts an
`Executor` callable. Its `AuthoringInput` includes the frozen context bundle,
prompt and generation ID. Return an `Execution` with authored artifacts and
observed usage. An empty artifact map models an incomplete turn. Run any
runtime and tool emulator in an isolated environment with fixture-scoped tools.

The CLI `--record` adapter ingests an already captured run. Its directory
contains `record.json` with the replay's `input_sha256`, a `transcript` path to an
OpenClaw JSONL excerpt, and an `artifacts` name-to-path map. It uses the recorded
artifacts for validation. The transcript can contain just the assistant
`message` rows with timestamps and usage. Use an executor with direct usage
measurements for native Codex rollouts.

- `context_bytes` sums the frozen context and packet files. `prompt_bytes`
  measures the specified task prompt. These counts describe fixture inputs.
- `visible_model_turns` is zero for stub; record counts the visible assistant
  messages in the excerpt, including failed messages the runtime retained.
  `prompt_tokens` uses the run-usage convention of the last reported nonempty
  call's input plus cache buckets, with declared total as a compatibility
  fallback. `context_tokens` can be supplied separately by an executor.
  Unavailable token counts are JSON null.
- `wall_seconds` and `stage_seconds` measure local loading, authoring or capture
  ingestion, validation and simulated delivery. `runtime_wall_seconds` reports
  the recorded span from the first model start to the last visible completion,
  including intervening tool time, when both timestamps exist for every turn.
- `validator_findings` and `accepted_citations` show the validator verdict's
  diagnostics and successfully rendered source pointers for accepted prose.
  Receipt and artifact digests allow stable comparisons. Wall-clock fields can
  vary across repeated stub runs.
- `generation_sha256` fingerprints the generation and frozen evidence.
  `input_sha256` binds each capture to its ordered context and prompt bytes.
  `fixture_sha256` also incorporates the fixture manifest and frozen output.

Stub measures pipeline overhead only. Measure model savings with comparable
runtime captures of the baseline and candidate on the same generation. Keep
model and settings fixed while varying the prompt or tool surface. Check the
validator findings, citations, coverage, risk judgments, rendered content and
channel receipts. `matches_expected` checks the configured status and channel
outcomes. `matches_frozen_artifacts` separately checks exact output bytes.

## Boundaries between historical inputs and new writes

* `prose_claims.archive_only` treats only the active integer version from
  preflight as eligible for authorship. Replay can still interpret archived
  prose. Old packets cannot be patched or used to replace a rendered brief.
  Postflight can send the deterministic card under the existing generation,
  timing, publication and delivery checks. A brief needs its generation and
  a valid manifest. An intraday no-change receipt or an explicit soft-review
  `SILENT` retains its own protocol. The test fixture
  `historical_publication_replay` simulates the pre-migration policy for
  historical regression tests only. There is no production opt-out.
* `market_data.news_facts` owns feed attribution and evidence labels.
  Producers set integer `news_facts_version: 1` on the document and attach
  `news_facts` with exactly `source_type`, `event_type` and
  `impact_direction` to each article. Unlabelled items are `other` and
  `unknown`. New adapters register their origin, publisher and hostname
  mapping there. A versioned row cannot fall back to headline classification.
  Post titles, bylines in headlines and URL paths cannot confer authority.
  Research needs publisher metadata and a readings array. Citation freshness
  comes from a clock flag. An influencer's stance and relevance belong to
  the existing single scoring pass, independent of market impact.
* Company-news rows carry the version and `sentiment_score` (integer
  from -100 to 100 or null). The signed sum uses the existing HK and US
  thresholds of 2 and 3 respectively. With no measured scores, the label is
  unknown and there is no US news point. Newly fetched unscored news can
  therefore produce different future signals. Do not rescore stored signals.
  Unversioned archives retain the original scoring functions.
* `news_evidence_graph.bind_prior_events` checks the original event key,
  including publisher, both clocks and novelty cluster, before reusing an
  archived ID, kind and direction. A title by itself is insufficient. New
  evidence never inherits a higher source tier from the archive. Ambiguous
  keys or a truncated title that cannot reproduce the original cluster do
  not qualify. The token signature, similarity and novelty algorithms are
  frozen because they affect stored IDs and signal history. Changing them
  requires a parallel versioned index and replay comparison. Disclosure
  triage in `market_data/mover_evidence.py` and `evidence/live_sources.py`
  controls interrupt decisions separately. Changing that policy requires
  structured issuer event codes and parity checks against recorded alerts.
* `decision.ledger.normalize_authored_plan` requires a registered
  `strategy_id`. Historical conversion preserves the original ID inputs.
  Cash adjustments effective from 2026-12-19 require `kind` equal to
  `corporate_action`, `external_flow` or `unclassified`. Always specify
  this field on new entries including corrections. The hand-edited ledger
  has no creation timestamp, so an untyped backdated correction is
  indistinguishable from an old row. An explicit kind wins at any date.

Exercise these boundaries with `python -m pytest -q tests/test_news_contract.py`
and the archive cases in the report, intraday and brief postflight tests.

### Intraday declaration retries

A typed packet puts fresh holding snapshots beside the final writing checks.
When every finding is a missing declaration, the writer may receive a smaller
repair prompt with the original draft, rules, policies, action choices and
referenced evidence roots. Other failures use the full packet. Replay the
result against the original context. A reduced prompt never authorizes a
claim or changes the validation or delivery path.
