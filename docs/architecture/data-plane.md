# Dashboard data plane

The public dashboard has two delivery surfaces with different jobs:

- GitHub Pages serves the static HTML, CSS, JavaScript, and the cold-start copy
  of the JSON payloads. Its workflow follows GitHub's supported Pages model:
  build a site, upload a Pages artifact, then deploy it with `deploy-pages`.
- The browser's later polls read the current five required generation files from the
  `data-plane` branch through `raw.githubusercontent.com`. The branch is an
  publication branch. Its branch tip represents the latest public state, and
  not an audit log. An optional file, `evidence.json`, is published when available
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
- A data-plane push is independent of `master`'s ledger gate. The five required payloads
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

In the live data-plane-only layout, brief, report and intraday delivery wait
for a verified dashboard generation on data-plane before sending. The same
gate applies to content sent by a watchdog. Publication failure leaves the
content unsent and visible to recovery. A successful publish requests a Pages
build when needed. The 23:50 gold NAV refresh publishes as soon as the updated
book is ready.

The scheduled writer provides recovery when no immediate publication has
succeeded in the preceding 30 minutes. The `dashboard_publish` entry of the
[schedule contract](../../config/cron-schedules.json) owns the current host
cadence. The receipt snapshot has its own cadence, described below.

Quiet intraday slots refresh the local snapshot for scheduled pickup. Scan
workflows and the audited off-host book keep their independent boundaries.

Preview the host crontab change with
`python3 ops/host/sync_us_cron_dst.py --dashboard-publish-only --json`.
Save `crontab -l` to a private backup before applying, run the same command
with `--apply`, and diff the result against the backup. Roll back a failed
rollout by restoring the saved crontab and reverting the code through the
normal live release workflow.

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
- The dashboard's 36-hour outcome rollup and the schedule grid ride each
  content publish. Per-slot evidence and build receipts reach Cron Health
  Check through the independent snapshot described below. Build-health changes
  and workflow exceptions ride the next substantive publication too, except
  for sentiment and influencer subsource findings. Changes to those warnings
  require a new dashboard generation even when the holdings are unchanged,
  since the scan writers publish only the separate source files.
- Quote, holdings, risk, reconciliation inputs, and changes to the set of
  published files still count. A missing branch or a branch missing
  substantive updates is repaired on the next successful publish. The
  captured write set still passes reconciliation and credential scanning
  before the store decides whether to update the branch.
- Dashboard and Overview use the same compact encoding in the builder,
  postflight and publication entry point. A compact replacement for an
  oversized parent triggers a publish and Pages deploy.
- Contents relevant to Pages request a deploy. Failed Pages dispatch
  intents are kept locally and retried on the next publisher invocation,
  even when that invocation creates no commit.
- A published timestamp measures the age of the content. Cron health keeps
  the existing threshold of three trading-session hours without a substantive
  update. Use the host's publisher log to verify that quiet ticks ran.
- A decision-map rebuild that changes only `generated_at` rides the next
  substantive publication. A change to the map can trigger a commit at a slot.
- The 09:20 weekday audit publishes its validation result and all verified
  off-host inputs as a single independent update. The 07:10 and Saturday
  audits and the scan workflows also keep their schedules.

## Long-term target

If the dashboard needs a freshness guarantee tighter than GitHub's caches and
Pages propagation, move the five required JSON objects and optional evidence file to an object store/static data
service with atomic generation promotion, explicit cache headers, CORS, and
health telemetry. Keep Pages for the static shell. GitHub Actions artifacts are
build/deployment inputs with retention, not a public runtime API, so replacing
the branch with an Actions artifact would not create a browser-readable data
plane.

Selection criteria for a replacement are deliberately provider-neutral:

1. publish all five required objects, then atomically move one manifest/current pointer;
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
Dashboard-only recovery fetches only Dashboard members. In the live
data-plane-only layout a daily brief archives its Markdown, validated plan,
available versions and archive index alongside its dashboard generation in
one fast-forward update before delivery.
The weekly workflow overlays its single validated review. Both use
`publish_generation.sh` for publishing identity and Pages dispatch.

During rollout, the daily and weekly writers also keep their existing
source-branch commit so the live delivery and weekly health checks can still
observe new files. The source-branch paths can exit tracking once those
checks read archive evidence and the next real daily and weekly publications
have been verified. The master history and all brief URLs remain available.

## Receipt readers

| Reader | Receipt source | Cadence and checks |
| --- | --- | --- |
| Host `cron_health_check.py` | `memory/.tmp/` heartbeat and outcome ledgers first, with the existing `assets/data/` fallback. Build status comes from `logs/`. | The host judges the original per-slot records and build result. |
| Off-host `cron-health.yml` | The verified data-plane generation for dashboard freshness, plus a compressed receipt snapshot in the GitHub Actions repository variable `CLAWOCK_CRON_RECEIPTS`. | The same `--published-receipts`, `--heartbeats-file` and `--outcomes-file` slot judges read the decoded snapshot. Build status travels in the same snapshot. CI reports a missing, invalid or stale source. |
| Browser | The existing `workflow_outcomes` and `cron_schedule` fields in Dashboard and Overview. | The fields ride each substantive panel publish. The browser has no heartbeat reader. |

The Actions variable is a non-Git channel for complete, scanned health receipts.
It advances every 20 minutes, including outside the dashboard windows, so
failures, degradations, delivery results and slot transitions reach
the health reader without the former two-hour buffer. The existing 25-minute
heartbeat grace still governs the slot judges.

The immediate and scheduled writers record their actual build and push
results. Intraday and report postflights record delivery and validation
after the publication verdict. On a competing branch update, the publisher
carries the newer ledger's pair of browser summaries while preserving the
monetary content assembled for publication.

During rollout, seed the Actions variable from the current host projections
with `ops/publish/cron_receipts.py` using the live runtime as the workspace.
The off-host reader accepts the three legacy generation members while the
variable is absent. An invalid or more than 45-minute-old variable makes the
health fetch fail. A failed upload is logged and the next 20-minute tick
retries it. The dashboard publisher removes the legacy members with its
normal branch update.

Rollback is a normal revert and live refresh. The reverted workflow reads the
legacy members, and the next scheduled tick republishes them from local
ledgers. The Actions variable can be left in place during rollback.

## Reuse checks

The Dashboard build verifies the digest of every serialized output before
accepting an unchanged input fingerprint. It parses identical decision JSONL
text once per projection. Settlement receives separate evaluation objects.
Public source verification rereads the named commit and checks ancestry.

For an overlay with a semantic comparator the branch guard also requests the
remote tip. After validation and credential scanning the store can read that
exact local Git object, check modes, removals, expanded writes and every blob,
and return an unchanged receipt. A missing object or an inconclusive comparison
takes the normal fetch and index path. Pending deploy requests still run.
The publisher logs publication outcome, Unix time, exit status and stage seconds.
Compare equivalent generations separately from changed ones.
