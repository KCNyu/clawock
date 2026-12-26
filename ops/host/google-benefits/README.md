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
| `vertex_public_batch.py` | Credit-backed Vertex AI public content helper | Dry-run default, `$0.50` default / `$2.00` hard cap, refuses patrol/private |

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
