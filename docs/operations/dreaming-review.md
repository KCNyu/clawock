# Dreaming promotion review

Automatic scores nominate candidates; they do not verify durable facts. This gate governs the
OpenClaw workspace's generated `MEMORY.md` and the appended diary in `DREAMS.md`. The coding
agents' shared store (`~/.shared-memory`) is the source of the public projection: the 03:20 gate
writes each reviewed conclusion as a `publish: public` topic and then regenerates `MEMORY.md`
with the projection generator ([memory components](../architecture/memory-components.md)).

The host uses one promotion engine with two independent outputs:

- The frozen OpenClaw fork writes ranked candidates to
  `memory/.dreams/promotion-candidates.md` for review and names that destination in the
  run report. The local candidate queue retains pending entries.
- `ops/host/promote_dreaming.py` applies `review_dreaming.py`'s hash-bound decisions. It writes
  only approved conclusions as new public store topics, snapshots the store first, requires
  `memctl verify` and `memctl doctor` to pass, then calls
  `ops/host/shared-memory/scripts/publish.py --write` to regenerate `MEMORY.md` and
  `publish-manifest.json`. If generation or its post-check fails, it restores the previous pair
  and returns non-zero.
- `ops/host/commit_dreaming.sh` runs the promotion and diary checks independently
  in the 03:00–06:00 HKT maintenance window. The resulting views stay local.
  Review failure in one view does not stop the other. `DREAMING_REVIEW_PAUSED=1`
  pauses the nightly review without stopping market reports.
- With `memory/.dreams/store-projection` present on the frozen OpenClaw build,
  Memory Core stages raw diary output in `memory/.dreams/narrative-candidates.md`.
  The host renderer owns the local `DREAMS.md` projection. The marker also
  excludes retired legacy Markdown and light dreaming from the built-in index.
- Ranked candidates, distilled intake conclusions and staged narratives share
  content-addressed receipts in the private store. Receipts merge provenance
  across sources. Credential, session and private-path matches fail before
  admission. Explicit model rejection and transient material have an archive
  outcome. A verified reusable conclusion can go to the MEMORY publish set.
  Inference and conclusions lacking numeric evidence stay private.
- A numeric claim needs each literal tied to a numeric JSON field via a
  JSON Pointer and the SHA-256 of the ledger bytes used for review. Decision
  ledger pointers start with the zero-based JSONL row index. A changed ledger,
  missing field or mismatched number prevents publication. Dates and
  position actions remain outside the durable publish set.

## Review contract

### MEMORY.md promotions

The deterministic filter rejects front matter, HTML, dated facts, numeric prices and position
actions, dispatch/session metadata, internal paths, and command-like package identifiers. It is
deliberately conservative: a decimal in a reusable lesson is also held out. This is a screening
rule, not semantic verification. Rejection takes precedence over any approval receipt. Same-file
candidates are reported as dependent evidence. Only one reviewed conclusion per source file can
enter permanent memory, including across later batches; combine a source's lessons in that single
reviewed conclusion.

All remaining candidates stay pending until a reviewer checks the source and writes a receipt in
ignored `memory/.dreams/promotion-approvals.json`, keyed by the exact promotion key. Fields are:

```json
{
  "memory:memory/example.md:1:1": {
    "sha256": "SHA256 of the candidate text without score metadata",
    "reviewer": "reviewer identity",
    "reviewed_on": "YYYY-MM-DD",
    "rationale": "What was checked in the source, and why this is reusable",
    "durable": true,
    "conclusion": "One self-contained, cross-date lesson without transient details."
  }
}
```

Receipts expire after 30 days until applied and bind the exact candidate hash. They are never
generated from score or a model's own DONE status. The 03:20 job runs
`ops/host/review_dreaming_llm.py` before promotion: it batches the candidates the deterministic
rules left pending, asks the same memory model (`llm_json.py`, default
`minimax/MiniMax-M3.1-Flash` with adaptive thinking) for a one-line reusable conclusion per
candidate, re-screens that conclusion with the same rules, and writes a receipt with reviewer
`llm:<model>`. It is not a second gate: `review_dreaming.py` still binds the receipt to the exact
SHA256 and rejects contaminated text even when a receipt exists. A model outage or malformed reply
writes nothing and leaves the candidates pending.

Explicit model rejections are saved privately in
`memory/.dreams/promotion-rejections.json`, bound to the candidate key and SHA256.
The next run skips that exact rejected text so later candidates can use the batch
budget, including the next candidate from the same source. A changed candidate is
reviewed again. Missing answers and invalid approvals remain pending for retry;
`--check` writes neither approvals nor rejections. Sources with an already approved
or promoted conclusion consume no further model review slots. To request a fresh
review of unchanged rejected text, remove only its key from the private rejection
file; this grants no promotion approval.

An approved conclusion becomes one new topic:

- slug `lessons-dreaming-<source-stem>-<start>-<end>`;
- `publish: public`, the next contiguous integer `order`, and `separator: true`;
- default write-time fields `scope: memory`, `salience: normal` and `status: verified`, because
  the receipt does not classify a domain and the public projection is the intended consumer;
- body start with a heading, then the reviewed marker, the conclusion, and the exact
  `- Source: <file>:<start>-<end> (reviewed <date>; SHA256 <hash>)` line.

The 14 sections already in `MEMORY.md` correspond to existing public topics and are never
recreated. Promotion only handles new candidates. The marker is the idempotency key: a repeated
run sees it in the local projection or in the store, writes no second topic, and regenerates
nothing when the projection already contains it. A candidate whose content changes after
promotion is refused rather than rewritten. Legacy dated promotion sections, if an old runtime
left one, are copied to the private legacy candidate file before the projection drops them.

`promote_dreaming.py --check` performs the same review and prints the approved/pending/rejected
decisions and the slugs it would write, without touching the store or the repository.

### Failure behavior

- **Review not approved:** no store write and no projection. Pending and rejected candidates stay
  private.
- **Store write fails:** the snapshot or `memory.py add` step is named on stderr; no projection is
  written, so the injected `MEMORY.md` remains the last usable version.
- **Store audit fails:** `memctl verify` or `memctl doctor` is named on stderr; no projection is
  written. The topic remains for a retry after the underlying store issue is fixed.
- **Source guard fails:** a candidate, brief or `DREAMS.md` entry transcribes a topic whose
  metadata is not `publish: public`; the guard names the topic and the artifact is not published.
  A private line duplicated into a public topic fails too: the public topic is what needs fixing.
- **Projection generation fails:** `publish.py --write` or its `--check --store` post-check is
  named on stderr; `MEMORY.md` and `publish-manifest.json` are restored byte-for-byte from their
  before-image. The reviewed topic stays in the store, so the next run retries the projection
  without another review. The restored file is the previous injectable version, not an empty or
  partially generated one.
- **One side fails in `commit_dreaming.sh`:** each side is reviewed separately; the
  other view can still update. The failing side is named in the cron log.

The [session-ingestion and dispatch intake notes](../architecture/dispatch-memory-intake.md)
describe how input reaches the gate. Keep private archives, review receipts and candidates local.

### DREAMS.md narrative projection

On cutover the host preserves the existing reviewed diary bytes as the legacy
baseline in the private store. New clean narratives are staged for review.
`review_dreams.py --approve <sha256> --reviewer ... --rationale ...` records a
private narrative receipt bound to the original bytes. The renderer rebuilds
the diary from the baseline and approved store records. `--check` compares the
file byte for byte with the rendered view. Raw staging and quarantine are
private workspace data. Narrative entries do not enter MEMORY.

### Topic lifecycle

Search uses the recall counter to downweight a topic after 30 days without a hit
once its age and recall coverage support that conclusion. A new hit restores its
rank on the next refresh of the recall statistics. A reviewed replacement can
supersede a topic by retaining its body and recording its successor and the
replacement file digest. Superseded topics remain directly readable and are
removed from active search and the MEMORY projection.

The local views use one document title and level-two sections. The memory
view gives reviewed promotions and task intake the same `memory-source`
metadata shape. The diary uses dated third-level headings and checks the
underlying narrative against its existing receipt.

## Verification and recovery

After the 03:00 HKT dreaming run,
confirm new candidates went to the private candidate file and no dated promotion
section appeared in MEMORY. After 03:20, check the dreaming review log for review
decision counts and run:

```bash
python3 ops/host/review_dreaming.py --workspace /root/.openclaw/workspace --check
python3 ops/host/review_dreaming_llm.py --workspace /root/.openclaw/workspace --store ~/.shared-memory --check
python3 ops/host/review_dreams.py --workspace /root/.openclaw/workspace --check --store ~/.shared-memory
python3 ops/host/promote_dreaming.py --workspace /root/.openclaw/workspace --check
python3 ops/host/shared-memory/scripts/publish.py --check-store --store ~/.shared-memory
python3 ~/.agents/skills/shared-memory/scripts/memctl verify --quiet
python3 ~/.agents/skills/shared-memory/scripts/memctl doctor --quiet
```

Inspect the private review ledger for the matching candidate hashes, then verify the approved
conclusion is in its new public topic and in `MEMORY.md`. An empty batch is not evidence of a
successful live promotion; verify the next nonempty batch as well. Tests support
`DREAMING_AUDIT_MEMORY=/path/to/copy/MEMORY.md` for private before/after checks without committing
raw session metadata as fixtures.

For a failed projection, the error names the failing step and the restored hash. Confirm
`MEMORY.md` still matches its manifest:

```bash
python3 ops/host/shared-memory/scripts/publish.py
```

The store topic may already exist; fix the named cause and run the promotion again. It will skip
the topic write and retry only the projection.

For DREAMS, verify that the source entry is in the ignored staging file and
that the store projection passes `--check`. `--list` reports the quarantine
entries available for explicit review. After approval, `--check` verifies the
new projection against its exact receipt.

For an incident, preserve the private ledger and stop the dreaming commit job
before investigating. Recover the last verified installation using the
frozen fork runbook. Fix the review gate through a
PR and CI and run `refresh_live.sh`. Restore affected reviewed entries from the
private before-image. Resume promotion after the corrected gate passes.

## Artifact health

`ops/system_check.py` checks the latest dated batch inside DREAMS' diary markers,
independently of the cron result. Empty entries or the upstream fallback sentence,
a stale date, a future date, and unreadable/unknown diary formats produce a warning.
The daily 03:00 HKT run has until 04:00 before today's artifact is expected. Old
placeholders do not keep warning once a newer batch has recovered. A non-placeholder
entry is only evidence of output, not semantic quality or successful promotion.
This check does not rewrite the diary, change cron status, retry models, or send
another notification; it participates in the existing system health report.

When the private candidate file or a reviewed promotion topic is present, the old
brief-age promotion metric is skipped: explicit review may intentionally leave all
recent briefs unpromoted. Its informational result is not proof that the patch is
active or that pending candidates have been reviewed. Inspect the private review
receipts as described above; narrative health and promotion approval are separate.

Promotion takes both a store lock (shared across workspaces) and the legacy review
lock before reading candidates. A changed candidate at an already-promoted marker
is refused. No-candidate runs still validate the public projection against its
manifest and store; they cannot authorize a hand-edited MEMORY.md. The generation
transaction restores both output files on a post-generation verify/doctor failure
as well as a generator failure. Reviewed store topics remain for an audited retry.

## Audit before retiring legacy recall

Use the read-only audit before removing legacy Markdown or dreaming/light from recall:

```bash
python3 ops/host/memory_migration_report.py --workspace "$WORKSPACE" --store "$STORE"
```

The report counts candidate paragraphs from legacy and light files, ranked
promotion candidates and diary entries. It excludes existing scheduled briefs
from the legacy scan. Duplicate means an exact normalized body match against
the shared store or another eligible candidate. Discard includes transient
narrative, protected content and numbers without a ledger binding. Extractable
entries still need semantic review. Paths and hashes are diagnostic output for
the local operator. Keep the report in the instance's private scratch storage.
