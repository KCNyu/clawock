# Host Google Cloud Benefits & Encrypted Offsite Backup Tools

Pure-Python (stdlib + `/usr/bin/openssl`) tools under `ops/host/google-benefits/`
that operate via GCP OAuth REST (`_gcp_rest.py`) without installing the ~700 MB
`google-cloud-sdk`.

## Tools

| Script | Purpose | Default Safety |
| --- | --- | --- |
| `_gcp_rest.py` | Shared OAuth ADC discovery & REST JSON/upload/download helper | Never prints or logs tokens/keys |
| `gcp_cost_guard.py` | Read-only BigQuery billing/credits summary, budget list, backup dry-run | Dry-run default, 10 MiB BQ scan hard cap |
| `gcs_encrypted_backup.py` | Client-side encrypted offsite backup to GCS `us-central1` Always Free | Dry-run default, US region lock, zero plaintext upload |
| `gemini_free_batch.py` | Unbilled Gemini Developer API free-tier public batch helper | Verifies `billingEnabled=false`, refuses patrol/private paths |
| `vertex_public_batch.py` | Credit-backed Vertex AI public content helper | Dry-run default, `$0.50` default / `$2.00` hard cap, optional `--thinking-budget`, refuses patrol/private |
| `weekly_en_recap.py` | Low-commitment pilot: English recap drafts of public `data-plane` weekly reviews | Dry-run default, reads `origin/data-plane` only, `$0.10` default cap, idempotent SHA-256 skip, quality gate, draft-only under `logs/weekly-en-drafts/` |

## Encrypted GCS Offsite Backup (`gcs_encrypted_backup.py`)

### Cost & Security Contract

- **Region**: `us-central1` single-region `STANDARD` ONLY (`us-central1` / `us-east1` / `us-west1` are the sole GCS 5 GiB Always Free regions; Asia regions bill from byte 0 and are rejected fail-closed).
- **Retention**: 30-day GCS Lifecycle `Delete` rule, object versioning disabled.
- **Privacy**: `uniformBucketLevelAccess.enabled = true`, `publicAccessPrevention = enforced`, zero public IAM bindings (`allUsers` / `allAuthenticatedUsers`).
- **Encryption**:
  1. Collects only the whitelisted irreplaceable state (`portfolio.json`, `decisions.jsonl`, `proposals.jsonl`, `weekly/`, `brief-versions/`, `~/.shared-memory`), excluding `*.lock`, `*.tmp`, symlinks inside trees, and all credential/env/key/token files.
  2. Packs into `.tar.gz` with an internal `manifest.sha256` covering every archived file.
  3. Encrypts locally with `/usr/bin/openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -md sha256 -pass file:<key>`.
  4. Verifies the OpenSSL `Salted__` header before upload and computes Encrypt-then-MAC `HMAC-SHA256` + `SHA-256` + `MD5` over the ciphertext.
  5. Uploads `<prefix>/clawock-backup-<timestamp>.tar.gz.enc` and `<prefix>/clawock-backup-<timestamp>.meta.json` (metadata only; zero secrets or private filenames) and verifies GCS-returned size & `md5Hash`.
  6. Uses `fcntl.flock` and a `0700` temporary directory deleted unconditionally on success or failure.

### Key Custody

- Host key path: `/root/.config/clawock-backup/backup.key` (directory `0700`, file `0600`, 256-bit base64 random key).
- **Keep one offline copy** of this key in an independent password manager / offline vault. If the VPS disk is lost and no offline copy exists, GCS ciphertexts cannot be decrypted.
- Never paste or commit the key file into Git, reports, logs, or chat transcripts.

### Setup & Daily Cron

```bash
# 1. Initialize 0600 encryption key (idempotent; never prints key)
/usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/gcs_encrypted_backup.py init-key

# 2. Create and verify private US-central1 bucket with 30-day lifecycle
/usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/gcs_encrypted_backup.py ensure-bucket --execute

# 3. Verify bucket compliance and Always Free usage
/usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/gcs_encrypted_backup.py verify-bucket

# 4. Run a manual backup (omit --execute for local dry-run)
/usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/gcs_encrypted_backup.py backup --execute --notify-on-failure
```

Recommended host crontab entry (04:30 HKT daily, appended safely after backing up `crontab -l`):

```cron
30 4 * * * /usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/gcs_encrypted_backup.py backup --execute --notify-on-failure >> /root/.openclaw/workspace/logs/gcs-backup.cron.log 2>&1
```

### Restore & Verification Runbook

#### Option A: Scripted restore + full integrity verification (recommended)

```bash
# List available encrypted snapshots
/usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/gcs_encrypted_backup.py list

# Restore latest snapshot to an isolated directory and verify ciphertext SHA-256,
# ciphertext HMAC-SHA256, decrypted tar.gz SHA-256, and every file in manifest.sha256:
/usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/gcs_encrypted_backup.py restore \
  --dest /tmp/clawock-restore-check \
  --compare-source
```

To restore a specific snapshot, pass `--object daily/clawock-backup-YYYYMMDD-HHMMSSZ.tar.gz.enc`.

#### Option B: Standalone disaster recovery on a fresh machine (no repo script needed)

If the original VPS is gone and you downloaded `<archive>.tar.gz.enc` (and optionally `<archive>.meta.json`) from Google Cloud Console along with your offline `backup.key`:

```bash
# 1. Place your offline key with 0600 permissions
chmod 600 backup.key

# 2. (Optional) Verify ciphertext SHA-256 against meta.json
sha256sum clawock-backup-YYYYMMDD-HHMMSSZ.tar.gz.enc

# 3. Decrypt using standard OpenSSL
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -md sha256 \
  -pass file:backup.key \
  -in clawock-backup-YYYYMMDD-HHMMSSZ.tar.gz.enc \
  -out clawock-backup.tar.gz

# 4. Extract into a clean directory and verify per-file SHA-256 manifest
mkdir -p restored && tar -xzf clawock-backup.tar.gz -C restored
(cd restored && sha256sum -c manifest.sha256)
```

Restored layout inside `restored/`:
- `runtime/portfolio.json` -> `/root/.local/share/clawock/runtime/portfolio.json`
- `runtime/memory/decisions.jsonl` -> `/root/.local/share/clawock/runtime/memory/decisions.jsonl`
- `runtime/memory/proposals.jsonl` -> `/root/.local/share/clawock/runtime/memory/proposals.jsonl`
- `runtime/memory/weekly/` -> `/root/.local/share/clawock/runtime/memory/weekly/`
- `runtime/memory/brief-versions/` -> `/root/.local/share/clawock/runtime/memory/brief-versions/`
- `shared-memory/` -> `/root/.shared-memory/`

### Rollback / Teardown

1. Remove the `gcs_encrypted_backup.py` line from `crontab -e` (restoring from saved backup if needed).
2. Delete objects and the bucket `clawock-offsite-backup-us-central1` in Cloud Console (or via GCS REST API) to immediately return storage to `$0`.

## Public English Weekly Recap Pilot (`weekly_en_recap.py`)

Low-commitment, draft-only pilot built on `vertex_public_batch.py` to generate
concise English executive recaps from **published** Chinese weekly reviews on
`origin/data-plane` (`memory/weekly/YYYY-WNN.md`) without mutating the live
Chinese site or touching private runtime files.

- **Public-only input**: reads strictly from `origin/data-plane:memory/weekly/YYYY-WNN.md` (or an explicit non-symlink public `--input` file); refuses private `runtime/memory/`, ledgers, and credential-like tokens.
- **Cost & thinking guard**: defaults to `gemini-3.5-flash` with `--thinking-budget 0` and `--max-output-tokens 2048` (preventing runaway thinking tokens from truncating output), dry-run default, `--max-usd 0.10` default / `$2.00` hard ceiling, billing account check (`016A15-562508-EC0FC6`), and idempotent skip when `source_sha256` is unchanged.
- **Measured pilot cost**: ~$0.007–$0.009 per weekly review (~$0.03–$0.04/month for 4 weeks), 100% offset by monthly GCP credits (net `$0.00`).
- **Draft-only output**: writes Jekyll-ready drafts to `logs/weekly-en-drafts/<week>.en.md` (gitignored) and spend receipts to `logs/weekly-en-drafts/spend-ledger.jsonl`. No cron job is enabled by default; promote to the live site or enable weekly scheduling only if reader demand warrants it.

```bash
# Dry-run cost estimate for the latest 2 published public weekly reviews
/usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/weekly_en_recap.py --latest 2

# Execute and write validated drafts to logs/weekly-en-drafts/
/usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/weekly_en_recap.py --latest 1 --execute
```

Optional weekly cron (disabled by default; Sunday 23:15 HKT after off-host weekly review):

```cron
15 23 * * 0 /usr/bin/python3 /root/.openclaw/workspace/ops/host/google-benefits/weekly_en_recap.py --latest 1 --execute >> /root/.openclaw/workspace/logs/weekly-en-drafts/cron.log 2>&1
```

Rollback: remove any optional cron line and delete `logs/weekly-en-drafts/`. Vertex AI is purely pay-per-request with zero standing resources.
