# Dashboard data plane

The public dashboard has two delivery surfaces with different jobs:

- GitHub Pages serves the static HTML, CSS, JavaScript, and the cold-start copy
  of the JSON payloads. Its workflow follows GitHub's supported Pages model:
  build a site, upload a Pages artifact, then deploy it with `deploy-pages`.
- The browser's later polls read the current seven required generation files from the
  `data-plane` branch through `raw.githubusercontent.com`. The branch is an
  publication branch. Its branch tip represents the latest public state, and
  not an audit log. An eighth file, `evidence.json`, is published when available
  on its own cadence.

## Status: a GitHub-only compatibility layer

The publication branch is **not a GitHub Pages recommended data-plane pattern**.
GitHub documents two Pages publishing sources: a source branch for simple sites,
or a custom Actions workflow using a Pages artifact and `deploy-pages` when a
build is required. GitHub does not document `raw.githubusercontent.com` as a
low-latency application-data service or give it a freshness SLA.

This repository uses it as a bounded workaround for an observed platform
constraint: a successful Pages deployment can take roughly fourteen minutes to
become visible, and a newer deployment created during that interval may never be
served. A five-minute raw-content cache is materially better for the dashboard's
60-second poll, while keeping the whole deployment on GitHub.

Treat that as an operational trade, not product architecture:

- `FilesystemStore` remains clawock's default artifact store. A foreign install
  never pushes to this repository.
- `GitBranchStore` and the raw URL are instance adapters owned by KCNyu/clawock.
- A data-plane push is independent of `master`'s ledger gate. The seven required payloads
  are read as one set and scanned for credentials before the branch is replaced.
  Where present, generation IDs let the Pages and browser readers detect
  mismatched dashboard documents.
- The static Pages artifact remains the cold-start fallback, so a raw-content
  outage degrades to an older but internally complete screen instead of blanking
  the application.
- The browser bounds raw-content reads at eight seconds. A live read failure
  on the Overview or full-document path disables that origin for the rest of
  the visit. Subsequent Overview and full-document reads use Pages and check
  that the two belong to one generation.
- On a failed live sidecar read the browser tries the Pages copy once, also
  with an eight-second deadline. The live origin stays available for the next
  sidecar refresh.
- The first paint is the Pages copy, so the first detail tab can meet a full
  document on the branch that is a generation newer. That is the normal state
  during a session, not an error: the page keeps the document, reads the
  branch's Overview once, and paints both.
## Publication rules

The dashboard publisher compares its complete write set with the freshly
fetched branch parent. A tick whose only differences are bookkeeping leaves
the parent in place. The next substantive publish carries the captured write
set verbatim, with the clocks, derived ages, provenance and workflow summary
from that build.

- Build clocks and clock-derived freshness ages are ignored in comparison.
  The scorecard's source commit remains in the published payload for
  verification. When the accompanying source digest is present, the digest
  determines whether the input changed. The newest branch commit can become
  the next build's source ref even if the ledger bytes stayed the same.
- The dashboard's 36-hour outcome rollup and the schedule grid are derived
  from the authoritative workflow ledger and the clock. Aggregate changes
  and slots entering or leaving the displayed window ride with the next
  substantive publish. Projection availability and outcome degradations
  still count. Stage transitions, execution and delivery evidence, build
  health and changes to the actual outcome ledger or heartbeat records count
  on their own.
- Quote, holdings, risk, reconciliation inputs, and changes to the set of
  published files still count. A missing branch or a branch missing
  substantive updates is repaired on the next successful publish. The
  captured write set still passes reconciliation and credential scanning
  before the store decides whether to update the branch.
- Automation-only updates can go to the branch without dispatching Pages.
  The browser polls the same branch and Pages still provides the cold-start
  copy. Failed Pages dispatch intents are kept locally and retried on the
  next publisher invocation, even when that invocation creates no commit.
- A published timestamp measures the age of the content. Cron health keeps
  the existing threshold of three trading-session hours without a substantive
  update. Use the host's publisher log to verify that quiet ticks ran.

## Long-term target

If the dashboard needs a freshness guarantee tighter than GitHub's caches and
Pages propagation, move the seven required JSON objects and optional evidence file to an object store/static data
service with atomic generation promotion, explicit cache headers, CORS, and
health telemetry. Keep Pages for the static shell. GitHub Actions artifacts are
build/deployment inputs with retention, not a public runtime API, so replacing
the branch with an Actions artifact would not create a browser-readable data
plane.

Selection criteria for a replacement are deliberately provider-neutral:

1. publish all seven required objects, then atomically move one manifest/current pointer;
2. reject an older generation overwriting a newer one;
3. set and observe cache TTL rather than inherit an undocumented raw-content
   cache;
4. expose a receipt the watchdog can verify independently of the writer;
5. require no OpenClaw path, Git checkout, or repository hook.


Intraday status sidecar text normalization is owned by
`intraday_status.py`: both postflight and dashboard publication use its
160-character banner and 120-character mover limits, trimming valid text rather
than rejecting the whole sidecar for length. Postflight owns the generation timestamp;
the publisher additionally filters mover identities against the current book.

Overview carries only first-paint evidence; detail metrics and degradation prose stay in the
full payload. The leverage dial's top-level `as_of` remains HSTECH's date. Each US
name and reentry radar row carries its own source-bar `as_of`; missing dates are
shown as unverified and are never borrowed from HK or the separate proxy history.

## Brief archive migration

The data plane can carry daily briefs and weekly reviews at their existing
`memory/` paths. The archive index binds the list and every published body
with SHA-256. The reader checks those hashes on the same pinned ref as the
Dashboard files before writing any staging input.

Seed the archive from a committed revision using
`ops/publish/publish_brief_archive.py --seed-ref <commit>`. A validated
daily or weekly publication can update its own entry with `--brief <path>`.
Each update preserves the other publisher's paths and fast-forwards from
the current branch tip. A competing update retries against the new tip.

Pages and the off-host brief deduplication check require the verified archive.
Dashboard-only recovery fetches only Dashboard members. An accepted daily brief
writes the archive and Dashboard generation in one fast-forward publication.
The weekly workflow overlays its single validated review. Both use
`publish_generation.sh` for publishing identity and Pages dispatch.

During rollout, the daily and weekly writers also keep their existing
source-branch commit so the live delivery and weekly health checks can still
observe new files. The source-branch paths can exit tracking once those
checks read archive evidence and the next real daily and weekly publications
have been verified. The master history and all brief URLs remain available.

### Receipt publication cadence

Intraday postflight includes its completed validation and delivery verdict in
its outgoing generation. The public heartbeat and workflow ledger, plus their
Dashboard/Overview views, travel in that same atomic branch push. This is a
projection of an outgoing generation, not an early write of local success:
local postflight records the actual publication verdict only after the call
returns. A refused push publishes no completion; a successful push whose reply
is lost still leaves truthful evidence on the branch. Existing completed
attempts cannot be replaced by this projection. Other postflight paths retain
their existing completion order.

The publisher separately decides whether receipt detail needs its own commit.
New slot coverage, stage transitions, failure/degradation diagnostics, delivery
changes, backlog readings and build warnings still publish immediately. Run
clocks, durations, repeated successful watchdog confirmations, successful build
log tails and a successful raw scheduler finish can ride the next meaningful
publication. Before deferring, the complete heartbeat, outcome and build receipt snapshots
are durably archived under `logs/data-plane-receipts/<sha256>.json.gz`. An archive
write failure falls back to normal publication. Local ledgers are never
rewritten to the older public copy. Pending detail is flushed once the published
outcome snapshot is at least two hours old, at the next successful publisher
invocation. The policy is evaluated against each fetched parent on push retries;
an unreadable snapshot publishes normally. This does not change the semantic
comparator or the 20-minute tick and 25-minute heartbeat grace contracts.

Monetary inputs and non-status content are never batched by this policy.
Validation and credential scanning still run before the decision, explicit
brief archives bypass batching, and a pending Pages request is retried even
when no branch commit was needed. Rollback is a normal revert of the receipt
publication change followed by `ops/host/refresh_live.sh`; local full ledgers
let the next tick republish any deferred details without migration.
