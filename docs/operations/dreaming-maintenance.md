# Dreaming review maintenance

The 03:00 HKT generator and 03:20 HKT host reviewer are separate jobs.
The generator appends private nominations. The reviewer can process up to
40 ranking candidates (interleaved round-robin across eligible sources) and
four narrative sources per day, oldest nominations first.
A ranking source contributes at most one accepted conclusion. A deterministic
rejection or an explicit rejection for the exact candidate hash wins over an
approval. An archive-only conclusion is closed after the archive receipt is saved.

Narrative source and rewrite hashes stay in the private workspace. A fresh
source can be reviewed again after a content change. An explicit source rejection
or a second-pass refusal bound to the proposed rewrite is terminal for those
source bytes. Missing or malformed model decisions leave the affected candidates
pending and fail the review health check. The two projections can still update
independently. Use the projection tools for every update.

The existing cron health check reads the 03:20 receipt after 06:00 HKT. It
reports pending by queue, days since the oldest surviving nomination, failed
review days and approval rate over seven days of dated review decisions.
An individual model error, projection error or missing daily receipt fails
health. An explicit pause or a pending entry at least seven days old is visible
as degraded. The host health snapshot exports an allowlisted set of counts,
dates and status values. Candidate text, keys, hashes and rejection reasons
remain local.

## Snapshot retention

Keep today's and the preceding 30 calendar days of `memory/scorecard-inputs`
and `memory/proposal-inputs` immediately available. Pin all paths referenced
by available reports, contexts or report verification inputs. Apply the same
rule to the checkout and any external runtime root.

Review older snapshots monthly. Inventory their logical path, size, age,
references and expected content ID. Keep unknown formats, paths of uncertain
ownership and anything an active report still needs. Back up archival candidates
in private storage, reopen the archive and verify every member before removing
its working copy. Scorecard content IDs hash the raw JSONL, while proposal
content IDs hash canonical sorted JSON. Also retain raw-byte checksums for both.

Restore the original name under the same root before replaying an older report
that needs an archived input. Verify the restored bytes against the archive
manifest. Keep cold archives and manifests for historical replay. Report text,
ledgers, review receipts and current run inputs have their own lifecycles.

### Review and retention checks

The health receipt reports expired approvals that still block an eligible ranking
candidate. Older receipts remain readable. Applied approvals are audit evidence.
Re-review the source to replace an expired pending receipt through the normal
ranking reviewer. For diary material, use the narrative reviewer's local
`--check` and `--day YYYY-MM-DD` options, then verify the DREAMS projection.
The quarantine JSONL retains original sources and reviewed rewrites for replay.
Its line count includes resolved history. The nightly receipt measures the
outstanding review queue.

Run `python3 ops/host/snapshot_retention_report.py --checkout "$CHECKOUT"
--runtime "$RUNTIME"` for a read-only inventory. Store its JSON in private
scratch space. An archive candidate needs a separate verified backup and a
fresh reference check before removal. Recover the archived member to the
original root and relative path, verifying its raw-byte checksum and content ID.

The host session GC covers old loose scratch files and dated brief-context
bundles. Report and intraday packet writers expire their own generations.
Compute receipts, shared quote caches, registered method trials and dated
report archives have different readers. Review their own references and
retention rules before changing them.
