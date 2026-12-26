# Host Google Cloud Benefits & Offsite Backup Tools

Pure-Python (stdlib) tools under `ops/host/google-benefits/`
that operate via GCP OAuth REST (`_gcp_rest.py`) without installing the ~700 MB
`google-cloud-sdk`.

## Tools

| Script | Purpose | Default Safety |
| --- | --- | --- |
| `_gcp_rest.py` | Shared OAuth ADC discovery & REST JSON/upload/download helper | Never prints or logs tokens/keys |
| `gcp_cost_guard.py` | Read-only BigQuery billing/credits summary, budget list, backup dry-run | Dry-run default, 10 MiB BQ scan hard cap |
| `offsite_backup.py` | Private GCS and personal Google Drive daily copies | Local dry run by default, private destinations only |
| `gemini_free_batch.py` | Unbilled Gemini Developer API free-tier public batch helper | Verifies `billingEnabled=false`, refuses patrol/private paths |
| `vertex_public_batch.py` | Credit-backed Vertex AI public content helper | Dry-run default, `$0.50` default / `$2.00` hard cap, optional `--thinking-budget`, refuses patrol/private |
| `weekly_en_recap.py` | Low-commitment pilot: English recap drafts of public `data-plane` weekly reviews | Dry-run default, reads `origin/data-plane` only, `$0.10` default cap, idempotent SHA-256 skip, quality gate, draft-only under `logs/weekly-en-drafts/` |

## Daily offsite backup

Run from this directory. Keep the existing GCS authorized-user ADC.
Use `python3 offsite_backup.py verify-bucket` to check US regional Standard,
uniform access, enforced public access prevention, private IAM, disabled
versioning and a 30-day Delete rule. For a new bucket review
`ensure-bucket` before adding `--execute`. At 11 MiB/day, 30 days take about
330 MiB per destination, within the 5 GiB US free allowance if other usage,
soft deletes, operations and transfer also stay within applicable limits.
Drive uses the personal account quota. Billing budgets are unchanged.

### Personal Drive access

Enable Drive API on the OAuth client project. Cloud Platform scope alone
cannot write Drive. Use a Desktop OAuth client with a production consent
screen for unattended refresh (external testing grants can expire after seven
days). On a trusted machine with the Google Cloud CLI, use a private,
separate configuration and select the intended personal account.

```sh
umask 077
export CLOUDSDK_CONFIG="$(mktemp -d)"
gcloud auth application-default login --client-id-file="$HOME/desktop-client.json" \
  --scopes=https://www.googleapis.com/auth/drive.file --disable-quota-project
```

Install the resulting authorized-user ADC locally on the backup host at
`~/.config/clawock-backup/drive-adc.json` with mode 0600 (parent 0700).
Never paste credentials in chat, logs or Git. If absent, Drive tries the
existing GCS ADC. A service account lacks personal storage quota even with
a shared My Drive folder. Let the app create its own private
`clawock-backup` folder in My Drive. Keep the same OAuth client and account.
Do not share the folder or files. Anyone with read access can read the
portfolio, ledgers, reviews, brief versions and shared memory.

### Run and verify

```cron
30 4 * * * /usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/offsite_backup.py backup --execute --notify-on-failure >> /root/.openclaw/workspace/logs/gcs-backup.cron.log 2>&1
```

Use HKT host time. Run `python3 offsite_backup.py backup` locally first.
With `--execute`, one flock protects both uploads. A private temporary
directory holds one archive and metadata pair per Hong Kong date.
Lock files, nested links, credential and key filenames are excluded.
Repeat runs replace the same daily names. GCS checks size and MD5.
Drive lists both files and downloads them for SHA-256 comparison before
permanently deleting only private, owned, app-marked daily files aged
30 days or more in this folder. Check both destinations, Drive quota before
upload (bytes), file IDs and digests in
`~/.local/state/clawock/gcs-backup/history.jsonl`. Either failure returns
nonzero and triggers its own alert with `--notify-on-failure`.

### Recovery and rollback

Run `python3 offsite_backup.py list` then
`python3 offsite_backup.py restore --dest <new-directory> --compare-source`.
Use `--object daily/clawock-backup-YYYYMMDD.tar.gz` to select a date.
Restore requires the matching .meta.json SHA-256 and verifies manifest.sha256.
For Drive, download both files, compare the archive's sha256sum with the
metadata and local ledger, extract in a new private directory and run
`sha256sum -c manifest.sha256` there. Hashes detect corruption and do not
authenticate a maliciously replaced pair.

To roll back, restore the previous script via a reviewed revert and restore
the saved cron line together. Keep the original local key offline and
available for legacy snapshots. Use the script from commit 1fc2ded55 in
an isolated checkout for .tar.gz.enc recovery. Leave old objects to the
bucket lifecycle. The new job never reads the old key.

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
