# Host Google Cloud Benefits & Offsite Backup Tools

Pure-Python (stdlib) tools under `ops/host/google-benefits/`
that operate via GCP OAuth REST (`_gcp_rest.py`) without installing the ~700 MB
`google-cloud-sdk`.

## Tools

| Script | Purpose | Default Safety |
| --- | --- | --- |
| `_gcp_rest.py` | Shared OAuth ADC discovery & REST JSON/upload/download helper | Never prints or logs tokens/keys |
| `gcp_cost_guard.py` | Read-only BigQuery billing/credits summary, budget list, backup dry-run | Dry-run default, 10 MiB BQ scan hard cap |
| `offsite_backup.py` | Private US GCS daily portable copies | Local dry run by default, private US GCS bucket only |
| `gemini_free_batch.py` | Unbilled Gemini Developer API free-tier public batch helper | Verifies `billingEnabled=false`, refuses patrol/private paths |
| `vertex_public_batch.py` | Credit-backed Vertex AI public content helper | Dry-run default, `$0.50` default / `$2.00` hard cap, optional `--thinking-budget`, refuses patrol/private |
| `weekly_en_recap.py` | Low-commitment pilot: English recap drafts of public `data-plane` weekly reviews | Dry-run default, reads `origin/data-plane` only, `$0.10` default cap, idempotent SHA-256 skip, quality gate, draft-only under `logs/weekly-en-drafts/` |

Executed REST billing queries reject unfinished jobs and partial pages. An
incomplete response does not establish zero spending or zero credit use.
The tool does not automatically resubmit the query.

## Daily offsite backup

Run from this directory. Keep the existing GCS authorized-user ADC.
Use `python3 offsite_backup.py verify-bucket` to check US regional Standard,
uniform access, enforced public access prevention, private IAM, disabled
versioning and a 30-day Delete rule. For a new bucket review
`ensure-bucket` before adding `--execute`. At 11 MiB/day, 30 days take about
330 MiB, within the 5 GiB US Always Free allowance if other usage,
soft deletes, operations and transfer also stay within applicable limits.
Billing budgets are unchanged. Anyone with bucket read access can read the
portfolio, ledgers, reviews, brief versions and shared memory.

### Run and verify

```cron
30 4 * * * /usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/offsite_backup.py backup --execute --notify-on-failure >> /root/.openclaw/workspace/logs/gcs-backup.cron.log 2>&1
```

Use HKT host time. Run `python3 offsite_backup.py backup` locally first.
With `--execute`, one flock protects archive creation and the GCS upload.
A private temporary directory holds one archive and metadata pair per Hong
Kong date. Lock files, nested links, credential and key filenames are
excluded. Missing targets, directory traversal errors and conflicting archive
names stop the backup before upload, preserving the previous copy. Repeat runs replace the same daily names in GCS and verify object
size and MD5. Check the GCS destination receipt and digests in
`~/.local/state/clawock/gcs-backup/history.jsonl`. A GCS failure returns
exit code 2 and triggers an alert with `--notify-on-failure`.

### Recovery and rollback

Run `python3 offsite_backup.py list` then
`python3 offsite_backup.py restore --dest <new-directory> --compare-source`.
Use `--object daily/clawock-backup-YYYYMMDD.tar.gz` to select a date.
Restore requires the matching `.meta.json` SHA-256 and verifies
`manifest.sha256`. Hashes detect corruption and do not authenticate a
maliciously replaced pair.

To roll back, restore the previous script via a reviewed revert and restore
the saved cron line if changed. Keep the original local key offline and
available for legacy snapshots. Use the script from commit 1fc2ded55 in
an isolated checkout for `.tar.gz.enc` recovery. Leave old objects to the
bucket lifecycle. The current job never reads the old key.

## Public English Weekly Recap Pilot (`weekly_en_recap.py`)

Low-commitment, draft-only pilot built on `vertex_public_batch.py` to generate
concise English executive recaps from **published** Chinese weekly reviews on
`origin/data-plane` (`memory/weekly/YYYY-WNN.md`) without mutating the live
Chinese site or touching private runtime files.

- **Public-only input**: reads strictly from `origin/data-plane:memory/weekly/YYYY-WNN.md` (or an explicit non-symlink public `--input` file); refuses private `runtime/memory/`, ledgers, and credential-like tokens.
- **Cost & thinking guard**: defaults to `gemini-3.5-flash` with `--thinking-budget 0` and `--max-output-tokens 2048` (preventing runaway thinking tokens from truncating output), dry-run default, `--max-usd 0.10` default / `$2.00` hard ceiling, billing account check (`016A15-562508-EC0FC6`), and idempotent skip when `source_sha256` is unchanged.
- **Measured pilot cost**: ~$0.007–$0.009 per weekly review (~$0.03–$0.04/month for 4 weeks), 100% offset by monthly GCP credits (net `$0.00`).
- **Draft-only output**: writes Jekyll-ready drafts to `logs/weekly-en-drafts/<week>.en.md` (gitignored) and spend receipts to `logs/weekly-en-drafts/spend-ledger.jsonl`.

```bash
# Dry-run cost estimate for the latest 2 published public weekly reviews
/usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/weekly_en_recap.py --latest 2

# Execute and write validated drafts to logs/weekly-en-drafts/
/usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/weekly_en_recap.py --latest 1 --execute
```

### Publish English weekly pages

Use host cron (Asia/Shanghai) after deploying the archive reader and writer.
The daily check catches Sunday Actions delays. It selects the latest Chinese
entry from the verified data-plane index. Use `--week YYYY-WNN` for a backfill.
Omit `--execute` for a dry run. The host needs Git push and gh repository
dispatch access, plus authorized-user ADC for the credit-backed Vertex project
(`google-auth` application default credentials file or the active gcloud user).
Keep ADC on the host. CI needs no Vertex secret. The publisher checks the
source digest, reuses validated drafts, limits each run to $0.10, and requests
Pages through the archive deployer. Failed runs retry the next day. Inspect
cron.log and spend-ledger.jsonl on failure. Disable the cron line to pause.

```cron
17 11 * * * cd /root/.openclaw/workspace && /usr/bin/flock -n logs/weekly-en-drafts/publish.lock /usr/bin/python3 ops/host/google-benefits/publish_weekly_en.py --execute >> logs/weekly-en-drafts/cron.log 2>&1
```

Vertex AI is purely pay-per-request with zero standing resources.

### MiniMax with Vertex fallback for public content

From a checkout with clawock installed, run a dry run with

```sh
printf '%s\n' 'Public release notes' | python3 ops/host/google-benefits/vertex_public_batch.py --minimax-first summarize
```

Add `--execute` before `summarize` to send approved public text. This option
also works with `classify` and `translate-en`. Never pipe private data, holdings,
sessions or memory here. Path and token checks cannot identify all sensitive text.
Each item uses the configured clawock-llm primary with MINIMAX_API_KEY
(15s per attempt, 30s retry budget). Provider failure including a missing key
or invalid reply triggers one ADC Vertex request (45s timeout) after billing
verification. An incomplete fallback fails the run. The next item or invocation
starts with MiniMax. Omit the flag for the original Vertex-only behavior.
The fallback model comes from public_batch in config/models.toml.
Top-level model, estimates, limits and token totals cover Vertex only.
Check results[].provider and vertex_count for actual routing. Billing linkage
does not guarantee remaining credit. Existing scheduled jobs are unchanged.
