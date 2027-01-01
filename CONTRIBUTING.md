# Contributing to clawock

Contributions cover the portable Python package, workflow packs, skills, tests,
docs, the DSH package and its dispatch runner, and the release, Pages, and CI
entry points. Changes should work with the contributor's own deployment.
Use example profiles and test data for development. Keep instance settings and
generated holdings or reports out of a code PR.

## Describe behavior changes

For changes beyond a typo, describe the observed behavior, the expected
result, and a way to verify the fix. Report security issues through the
[security policy](.github/SECURITY.md).

## Work in a separate checkout

```bash
git fetch origin master
git worktree add -b <your-branch> ../clawock-change origin/master
cd ../clawock-change
python -m pip install -e '.[test]'
python -m pytest -q tests/test_relevant_behavior.py
```

Choose the targeted tests for your change. Follow the surrounding Python or
JavaScript style and reuse the existing owner for policies and data contracts.
When modifying report or intraday card rendering (`chat_card.py`, `report.py`,
`intraday_postflight.py`, `brief_render.py`, `reporting/*`), run the report
presentation linter locally before pushing:

```bash
python3 -m clawock lint-reports
python3 -m pytest -q tests/test_report_lint_rules.py
```

Both checks are CI-enforced (`lint`, `checks`, and `unit-tests`). Do not add
regex or Chinese keyword matching to infer business semantics in the rendering
chain; drive tables and deduplication from structured fields, and document a
concrete reason for any pure syntax/typography whitelist entry (see
`docs/architecture/harness.md#report-presentation-linter-clawock-lint-reports`).
Update the caller, test, and documentation together when changing an interface.
Keep generated docs synchronized with their owning script. For diagram and
README numbers, use the evidence source checked by CI.

## Check the behavior across boundaries

For each changed path, pick a case where two plausible implementations give
different results. Carry the producer's output into the consumer and check
what the user sees or what the next run reads.

- For rendering, include a fact available to the writer but absent from the
  visible table. Check both what survives and what gets suppressed.
- For persistent state, run a second cycle after success or interruption.
  Check outstanding work, cursor position, source revision and failure counts.
- For external writes, exercise the normal payload and receipt path with a
  stub transport. Check byte limits after serialization, later pages and
  retries after an uncertain outcome. Describe separately what a live probe
  exercised and which permissions belong to the caller and the workflow.

## Open a pull request

Push the topic branch and open a PR against `master`. Describe the user impact,
reproduction or replay, and validation. Required checks include `validate`,
lint, and CodeQL. CI runs the full suite and a Dashboard build on applicable
changes. Add a regression check when the existing tests miss your change.

Authors review their own diff and required checks. Request a cross-agent or
external review when the maintainer asks for one. Do not post a review from a
shared maintainer account. Squash-merge only once the required checks pass.
Never push code directly to master or bypass branch protections. Use an
`<agent>/<task>` branch (for example `agy/<task>`, `codex/<task>`, or
`claude/<task>`) matching the real executing agent, and include
`Dispatched-Agent: <agent>` and `Dispatched-Task: <task-id>` in the PR body when
opened from a dispatched task. For a dispatched batch with multiple PRs, include
**verification incomplete** in each PR body from creation until the whole batch
has completed its verification and recorded its issue outcomes. Leave the mark
in place if quota exhaustion or a partial result cuts the batch short. A PR's
individual CI and deployment evidence can still be recorded alongside it. Deploy
merged changes to the live checkout through
[`ops/host/refresh_live.sh`](docs/operations/release.md), which stays on master.
Use the checked-in Git hooks and keep personal credentials and local state
out of Git.

By contributing, you agree to the repository's MIT license. See
[NOTICE](NOTICE) and [third-party licenses](THIRD_PARTY_LICENSES/) for other terms.

### Dispatch header

For dispatched work reserve the first paragraph of the PR body for these
lines, followed by a blank line. Use the actual agent and full task ID.
The third line applies only while a batch is incomplete.

```text
Dispatched-Agent: codex
Dispatched-Task: example-20270101-010203
verification incomplete
```

CI checks the head branch against `<agent>/<task-id>` or
`<agent>/<task-id>/<part>`. The incomplete marker fails validation even on
a draft. Editing the body reruns CI. Examples or quotations in later
paragraphs do not declare dispatch. The required `validate` job
checks a signed dispatch manifest even when the marker is absent.

1. Before opening any PR, register the whole batch once on the dispatch host.
   Use the installed `batch_manifest.py plan TASK .` for a single unsuffixed
   branch, or `batch_manifest.py plan TASK first second` for two suffixes.
   Run the helper with Python 3. Keep the same plan across retries.
2. Wait for each head's CI. The first run should fail `dispatch-manifest`
   and the final manifest step of `validate`. Resolve any other failures.
   Record the individual outcomes and finish all requested verification.
3. Run `batch_manifest.py settle TASK PR:RUN_ID ...` in plan order with
   numeric PR numbers and Actions CI run IDs. The host reads GitHub directly.
   Never pass PR-authored receipts. Keep every batch marker until publication
   and readback succeed. Then update each body to trigger a fresh run (remove
   the marker or add actual validation results for a single PR).
4. Wait for required checks on each current head. Changed commits or expired
   receipts require fresh verification and settlement. Restore markers before
   re-settling a batch. After all merges run `batch_manifest.py revoke TASK`
   to release the Actions variable. See the [host trust and recovery
   notes](ops/host/agent-dispatch/README.md#batch-settlement).

## Reference data

An independent checkout can use any supported workspace with
`CLAWOCK_WORKSPACE`. CI hydrates a frozen public regression workspace
for tests that exercise existing book shapes and historic calculations.
The scheduled off-host reports read their verified generation from data-plane.
Runtime writers keep the live book, snapshots and report artifacts outside the
product index.

## Issue resolution and publication

Verify each open report on its merits. Close a verified fix as completed with
the merged PR or a reproducible check. For a false positive, duplicate,
out-of-scope finding or deliberately deferred patrol item, record the verified
reason before closing as not planned or applying `patrol:noise`. Keep unresolved
findings open and record individual outcomes for a partially resolved digest.
Use plain-text third-party names in public issues, pull requests and comments.
Put source links in repository documentation.

Use checked-in command entry points. Keep credentials, session state, local
agent notes, and scratch reports and images out of commits. Guarded workflows
publish the book, validated plans, reports, risk inputs, execution records and
dashboard generations to data-plane. Use the scheduled publication entry points
for these updates. Use a concise typed subject and actual line breaks in commit
bodies.

`WS` in the Python workflows represents the selected desk workspace. Product
Python and operational scripts start at the checkout that provides the code.
`clawock.paths` resolves the book, sidecars, snapshots and bars under
`CLAWOCK_DATA_DIR` when configured. On a host with an external runtime,
`clawock.runtimeWorkspace` in the primary checkout selects the default.
`CLAWOCK_WORKSPACE` selects the desk profile and its config. Set the two
variables to the same root for the complete audited desk layout. Cron uses the
configured runtime, CI uses its frozen fixture, and development worktrees use
their own checkout unless given an explicit workspace.
