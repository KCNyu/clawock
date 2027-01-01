# Dispatch and dreaming memory intake

Status: implemented 2026-11-13. This page owns the path from a dispatch brief or a
finished task to the shared store, and the model review that closes the 03:20 gate.
It complements [`agent-memory-unified.md`](agent-memory-unified.md) (the store and
its views) and [memory components](memory-components.md).

## The failure this replaces

Three separate breaks produced the same symptom: kcn repeated a durable instruction
that the system already had.

1. **Direct chat was not in the dreaming material.** On 2026-11-13 the session corpus
   had 20 lines and zero `User:` lines; the live WeChat direct session
   (`6f69c1f4-…`, 494 KB) was not in any corpus file. OpenClaw's sweep divides a
   240-message budget across 628 transcript files (12 messages per file on that count), sorts by
   session path, and resets a changed transcript's cursor to line 0. An active chat
   therefore re-read its first messages, de-duplicated them, and never advanced; a
   session whose UUID sorts late was never reached.
2. **The 03:20 gate had no reviewer.** `review_dreaming.py` is deterministic and
   hash-bound by design: it approves only an exact receipt in
   `memory/.dreams/promotion-approvals.json`. That file did not exist. The 2026-11-09
   batch reported 0 approved / 2 pending / 53 rejected, and the gate has not promoted
   anything since it went live. Dreaming was producing candidates, not memory.
3. **Dispatched coding work was not a source at all.** Dreaming reads OpenClaw session
   transcripts. The 11-11 (41 issues), 11-12 (20 issues) and 11-13 (19 issues) dsh
   rounds lived only in `~/logs/agent-dispatch/<id>/`, and the workers were told
   to write code, not notes. Those results could never become memory.

The prompt text also exposed a review bug: `internal_metadata` rejected the word
`派发`, so the exact rule “派 agent 处理 issues 时不要信任描述” could never pass the
gate even with a reviewer. That token is gone; task/session ids and paths are still
rejected.

## Sources and stages

```
OpenClaw direct + cron sessions ──► session-corpus + short-term recalls ──► dreaming candidates
                                                    │
dispatch prompt / task result ──► private intake queue ──► model curator ──► deterministic screen ──► dedupe ──► topic
                                                    │                                              │
                                                    └──────────────► private ledger ◄──────────────┘
dreaming candidates ──► deterministic gate ──► model reviewer ──► hash-bound receipt ──► promote_dreaming.py
```

| Stage | Owner | What it decides | What it may write |
|---|---|---|---|
| 1. Capture | `intake.py capture` (dispatch, runner) | nothing; copies the owner's words and the task envelope | private queue only |
| 2. Curate | `intake.py run` + `llm_json.py` | durable vs task-specific, scope, salience, public vs private, duplicate vs new | one-line conclusion |
| 3. Screen | `intake.py` rules (mirror of `review_dreaming.py`) | reject dates, prices/positions, HTML, paths, task/session ids, commands | nothing on rejection |
| 4. De-dupe | token overlap + model's `existing_topic` | reuse an existing topic | an update is left to the reviewer |
| 5. Write | `memory.py add` | schema and history | one topic |
| 6. Project | `publish.py --write` | public topics only | `MEMORY.md` + manifest |
| 7. Dream review | `review_dreaming_llm.py` | which clean candidates carry a reusable conclusion | receipts only |

## 1. Capture is deterministic and cheap

`dispatch.sh` writes `prompt.md`, then calls `intake.py capture --stage dispatch`.
`run-agent.sh` calls it again after the final report as `--stage outcome`. The
capture layer never calls a model:

- it extracts only the `【kcn 的原话】` / `【追加指令】` sections, or the quoted
  `「…」` lines; the dispatcher's context and the standing contract are not captured;
- the outcome pass also reads the last `attempt*.prompt` and any remaining `inbox/*.md`,
  which is where an appended instruction such as “不要信任 issue 描述” actually lives;
- it includes `STATE` / `OUTCOME` / `NEEDS` and the final report, truncated;
- it scrubs credentials, writes one `0600` JSON item under
  `~/.local/state/shared-memory/intake/queue/`, and returns.

The queue write has no model call and no global lock, so dispatch latency is
unchanged and a model outage loses nothing. A transient systemd unit
(`agent-dispatch-memory-<task>`) runs the curator immediately; the 03:20 dreaming
job drains anything still queued as a retry path.

Direct chat is captured separately from a dispatch. At 03:20 `intake.py capture-chat`
reads the previous and current day's private `session-corpus` and queues one item per
owner DM's `User:` lines. The host's dispatch notification targets identify the
WeChat and Telegram conversations. The active session registry supplies the transcript
ID, and a rotated session's trajectory header retains its original key. Unattributed
transcripts, probes, heartbeats and dispatch events are skipped. The same corpus
content keeps its terminal receipt across nightly passes. New content can be reviewed.
This exists because the short-term score needs repeated recalls and ranked 0 candidates
on a one-day conversation: the corpus was fixed, but the score threshold still starved
a new instruction. The raw lines stay private; the same model and screen decide.

Patrol rounds are **not** captured. Their briefs are generated by the patrol supervisor,
change every round and already have an owner in the patrol skill; a live run showed one
being distilled into a mixed `feedback-patrol-scope` topic, so both the dispatch and the
outcome path now skip `patrol-*` before the model, and a queued patrol item is retired
without a model call.

## 2. A model, not the worker, decides what is memory

`intake.py run` sends the item plus the descriptions of existing topics to a
one-shot model (`openclaw infer model run`, default
`minimax/MiniMax-M3.1-Flash` with `--thinking adaptive`; M3.1 rejects a disabled
thinking level). `MEMORY_LLM_MODEL` overrides the model; a non-MiniMax override keeps
the old pinned `--thinking off`. The prompt asks one question: is this a durable
rule/preference/definition/lesson, or a task-specific request? It returns strict JSON:

```json
{"store": true, "kind": "preference|rule|definition|lessons",
 "summary": "one line", "conclusion": "one self-contained line",
 "slug": "feedback-…", "scope": "engineering", "salience": "high",
 "publish": "private", "tags": ["…"], "confidence": 0.9,
 "reason": "why this survives the task", "existing_topic": null}
```

`store: false` is a normal, successful answer. A malformed reply, an unknown kind or
a missing field is a failure: the raw item stays private and is retried up to three
times. This is deliberately *not* “store the owner's words”: the raw words never
reach a topic.

`review_dreaming_llm.py` uses the same model surface for the 03:00 candidates. It is
a batch call: one JSON array, one conclusion per clean candidate. It never sees a
candidate the deterministic gate already rejected, and it writes receipts, not
topics. The prompt asks for `covered_by` first: if a public topic already covers the
rule, even in different words, the candidate is rejected and no receipt is written.
Only public topic descriptions leave the host; the intake de-dupe still compares
against private topics locally. `review_dreaming.py` still owns the decision and
re-checks the SHA256.

## 3. The hard screen is not the model

Both intakes run the same fixed rules before a write. They reject:

| Class | Examples | Why |
|---|---|---|
| `html` | `<div class="brief-card">` | brief shells are not knowledge |
| `dated_fact` | `2026-11-13`, `今天`, `收在` | a date is not a reusable rule |
| `price_or_position` | `12.34`, `40 股`, `减仓` | prices and position actions are transient |
| `internal_metadata` | host-local paths, task/session ids, `DONE` | private operational details |
| `front_matter` | `layout:`, `title:` | leaked page front matter |
| `command_like` | `` `clawock …` `` | a command is not a conclusion |

A model saying “durable” cannot override this screen. A model conclusion that trips
it is dropped and the candidate stays pending. The same rules screen the dreaming
candidate text and the model's one-line conclusion; the promotion step also checks
that a public body does not copy a private topic (`provenance.py`).

## 4. De-duplication is deliberate

The model catalogue selects public topics before applying its 80-topic budget;
private topics do not consume that budget. Local token de-duplication still checks
all topics.

An existing topic wins in three ways:

1. the model names `existing_topic`;
2. the proposed slug already exists;
3. token overlap between the conclusion and an existing description is at least 0.65
   (Latin words and Han 2/3-grams), which catches a rephrasing even when the model
   misses it.

A “covered” decision is recorded in the private ledger and the queue item is
retired; no topic is written. This is the answer to “why does kcn have to repeat
himself”: the repeat becomes a ledger hit, not a second topic.

## 5. Public is earned, capped and reversible

Auto-capture is allowed to publish only when the model says `public`, the item is an
explicit preference/rule, confidence is at least 0.8, and the daily public cap
(3) is not exhausted. Otherwise the topic is private. A private topic is still
searchable and still reaches the worker view when its scope/status match; it just
does not enter `MEMORY.md`.

A public write immediately calls `publish.py --write` under the projection lock. If
generation or its post-check fails, the previous `MEMORY.md` and manifest are
restored and the new topic is downgraded to `publish: private`; the topic survives,
the projection does not. This is the only automatic path that changes the public
file, and it is bounded by the same generator and manifest checks as the 03:20 gate.

## 6. What the morning gate now does

At 03:20 `commit_dreaming.sh` runs, in order:

1. `intake.py capture-chat` for yesterday and today — queue direct-chat `User:` lines
   from the private corpus;
2. `intake.py run --limit 40` (configurable via `MEMORY_INTAKE_LIMIT`) — drain
   dispatch, outcome and chat items (fail-soft). When a queued `dispatch` item
   is already strictly covered by a queued `outcome` for the same task
   (matching `prompt_sha256` and `user_words`), the superseded `dispatch` item
   is retired locally without a model call. Concurrent transient intake units
   wait briefly on `intake.lock` (`MEMORY_INTAKE_LOCK_WAIT`, default 90s)
   instead of failing immediately on overlap. A provider `rate_limit_error`
   during curation or same-topic assertion pauses that batch with
   `paused=rate_limit` and exit 1 so nightly health records the interruption.
   The current and remaining items keep their queue order and retry counts.
   The next scheduled run retries them. Historical consolidation (`consolidate.py`)
   similarly pauses on `rate_limit_error` without writing permanent
   `needs_review` receipts. Other review stages continue;
3. `review_dreaming_llm.py` — batch-review clean candidates and write hash-bound
   receipts (`scope`/`salience` from the review now reach the topic);
4. `promote_dreaming.py` — the existing fail-closed write + projection;
5. the two commit halves, unchanged.

The script exports the host's pnpm and node directories on `PATH`; a bare crontab
`/usr/bin:/bin` cannot find the CLI even when the gateway is healthy. `llm_json.py`
also resolves the CLI from `~/.local/share/pnpm` and adds node's directory to the
child process, so the model call works from either cron or a transient unit.

An unreachable model leaves candidates pending and raw items queued. A malformed
reply writes nothing. The deterministic gate keeps rejecting contamination even
when a receipt exists. No new timer or second dreaming job was added.

## 7. Session ingestion

The frozen fork owns selection:

- sweep cap 240 → 4000, per-file cap 80 → 400, and each changed session gets the
  per-file cap instead of a 1–2 message share;
- a transcript that grew resumes at `lastContentLine` instead of restarting at 0;
- `:direct:` and `:main` sessions sort before cron sessions, so the owner's own
  words cannot be starved by briefs.

The selected messages enter the existing scoring, review and narrative pipeline.

## Verification

Local, against throwaway stores and `--llm-response` fixtures:

- capture keeps the owner's quote and drops the standing contract;
- a repeat of the issue SOP is skipped as `feedback-issue-handling-sop`, with no
  second topic;
- a new rule writes only the conclusion, never the raw quote;
- a price/date conclusion is rejected and the item stays queued for retry;
- a public rule is projected immediately and downgraded to private when the
  projection target fails;
- outcome capture includes an appended instruction from `attempt*.prompt`;
- the model reviewer binds the exact candidate SHA, refuses a different SHA, and
  never sends a contaminated candidate;
- the session patch is idempotent, leaves valid JavaScript, and its manifest
  postconditions are present.

Production verification after the restart: a manual dreaming run on 2026-11-13 grew
`memory/.dreams/session-corpus/2026-11-13.txt` from 20 lines / 0 `User:` lines to
166 lines / 11 `User:` lines, with 74 lines from the live direct session
`main/sessions/main/6f69c1f4-…`. The same run ranked 0 candidates, which is why the
direct-chat capture exists. A live `review_dreaming_llm.py --check` on the current
batch approved one new engineering rule and rejected two (one was a wording variant
of `feedback-delegation-brief`). A candidate batch followed by
`review_dreaming_llm.py --check` and `promote_dreaming.py --check` is the full
promotion check. An empty batch is not evidence.

## Remaining limits

- The model call is an external provider request. Raw queue items are private, but
  the curator sees the owner's words and the final report; the dreaming reviewer
  sees public-source brief text. Do not capture a task whose prompt contains a
  secret that must not leave the host.
- The 0.65 overlap threshold is conservative: it may retire a genuinely new rule
  that shares most of its wording with an old one. The ledger keeps the decision and
  the raw item until processed; a later review can reopen it.
- The model reviewer is semantic, not infallible. `covered_by` blocked the observed
  wording variant, but a model that names no covering topic can still create a
  duplicate; the public projection is reviewed at 03:20 and a bad topic can be
  corrected through `memory.py update` and a regeneration.
- Auto-public is capped, but it is still an automatic public write. The deterministic
  screen and the projection check are the safety boundary; there is no human preview
  for a new public topic.
- This page describes the mechanism, not a promise that a given night's candidates
  are good. The morning gate can legitimately approve nothing.

## Optional outcome evidence and review

Before the final NEEDS and STATUS lines a worker may report up to three
`LEARNING: kind | reusable conclusion | evidence` lines. Omit them for
one-off work, ordinary success and patrol. Keep raw logs, credentials and
private topics out of the report. The runner redacts the summary and
removes these lines from phone notices. Outcome capture screens them
before truncating the report. Only screened memory conclusions enter the
existing curator request as worker observations, with private publication
enforced. The normal value and duplicate checks still apply. Skill defects
stay outside that queue, the topic store and all projections.

| Signal | When a reminder is eligible |
|---|---|
| revision (disproved assumption), reuse (repeated procedure) | A second distinct task reports the same conclusion |
| correction | Worker identifies an explicit workflow correction and supplies a matching excerpt from the task's user words |
| recovery:N | Worker reports a verified new solution after N failures of the same operation, N at least two |
| skill | Worker identifies a loaded instruction and the failure or rework it caused |

These are worker attestations. Capture does not infer intent from logs.
Within each group, SHA-256 covers the NFKC, case-folded, whitespace-normalized
conclusion. Only a new task can remind again after seven days. Capture
with `--notice` returns `learning-review` or `silent` for the existing end
notice. Several eligible observations share one generic note. Reservations
count at capture, even if transport later fails. Disabled notifications
do not reserve reminders.

After two weeks compare `python3 scripts/intake.py status` under the
shared-memory skill with the initial counts. Inspect candidates locally with
`python3 scripts/intake.py learning list --pending` (stored under
`intake/learning/{memory,skill}/<digest>.json`). A human records a decision
via `python3 scripts/intake.py learning review <id-prefix> adopted|declined`,
which writes the sibling `<digest>.review` file only. This closes reminders
and only measures decisions. When `intake.py run` absorbs a `worker_lessons`
item into a private topic, it records `intake_outcome` on matching memory
candidates so redundant reminders are suppressed. Near-duplicate conclusions
in the same group aggregate via lexical similarity (`similarity.py`) while
preserving per-task evidence. Status counts unique candidates, reminders,
reviews and adoptions per group. Adoption rate is adopted / reviewed, null
until reviewed. No vote writes a topic or skill. Use the established review
and release process for changes. In OpenClaw chat use built-in suggestions
and /learn with pending human approval. Keep private evidence local and
independently verify any public proposal.

### Private procedure cards

```mermaid
flowchart LR
  outcome[Successful non-patrol outcome] --> match[Fixed template match]
  match --> shadow[Private report digests]
  shadow --> labels[Human usefulness labels]
  labels --> gate[Per-template approval gate]
  gate --> cards[Local approved cards]
  cards --> undo[Rollback and block version]
```

Outcome capture also runs a local shadow pass on the scrubbed summary.
This pass makes no model calls. A match suggests a reusable procedure. It
cannot attest that a deployment occurred or that a skill was read. No
match is a vote. Only the shipped templates can become private cards.
The original worker channel, notification policy and curator stay separate.

Run `python3 scripts/intake.py learning cards` from the shared-memory tool
directory. Append one option per invocation.

* `--replay LOG_ROOT` imports observations only. Set `SHARED_MEMORY_STATE`
  to a scratch directory for an isolated dry run. Identical scrubbed reports
  count once per template version. Keep all digests and evidence local.
* Inspect `intake/learning/cards.json` under the state directory. Match the
  sample SHA-256 against the UTF-8 report returned by `split_learning` after
  removal of worker signals. Review usefulness against the original outcome.
  Use `--label RULE DIGEST useful` or `--label RULE DIGEST reject`. A rejection
  deactivates the card. A changed rule starts a new evidence set.
* `--apply` automatically approves and writes only versions with at least 20
  distinct useful labels and zero rejections. This conservative minimum is
  an operational policy, not a statistical accuracy guarantee. Read active
  memory and skill guidance with `--approved`. There is no unattended edit
  of a skill, topic, or public artifact. Only `publish.py` builds projections.
* `--rollback` undoes the latest effective batch and blocks reactivation of
  those versions. The locked, mode-0600 journal atomically records the active
  texts, before and after snapshots, observation counts and label changes.
