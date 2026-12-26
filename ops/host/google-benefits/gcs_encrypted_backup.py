#!/usr/bin/env python3
"""Client-side encrypted offsite backup to GCS US Always Free storage (us-central1).

Archives irreplaceable clawock host state (portfolio, decision/proposal ledgers,
weekly reviews, brief versions, shared memory), encrypts locally with OpenSSL
AES-256-CBC + PBKDF2-SHA256 + Encrypt-then-MAC (HMAC-SHA256), and uploads only
ciphertext to a private US-region Standard GCS bucket with 30-day Delete
lifecycle. Uses pure-Python OAuth REST via `_gcp_rest.py` (no ~700 MB gcloud SDK).

Hard guardrails (all fail-closed):
  1. Region lock: ONLY `us-central1`, `us-east1`, `us-west1` (5 GiB Always Free).
     Refuses Asia/Europe/multi-region buckets (Asia regions bill from byte 0).
  2. Zero plaintext upload: verifies OpenSSL `Salted__` header, local/remote
     MD5 & byte size, and refuses credential/env/key files from ever being archived.
  3. Key custody: local key file must be `0600` (no group/other access); key
     contents are never logged, printed, or uploaded.
  4. Bucket security: enforces uniform bucket-level access (UBLA), public access
     prevention (`enforced`), disabled versioning, <=30-day Delete lifecycle, and
     zero `allUsers`/`allAuthenticatedUsers` IAM bindings.
  5. Clean failure: exclusive `flock` prevents concurrent runs; all staging
     happens inside a `0700` temporary directory removed unconditionally on exit.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import fcntl
import fnmatch
import hashlib
import hmac
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse

DEFAULT_PROJECT = "clawock"
DEFAULT_BUCKET = "clawock-offsite-backup-us-central1"
DEFAULT_REGION = "us-central1"
US_ALWAYS_FREE_REGIONS = frozenset({"us-central1", "us-east1", "us-west1"})
DEFAULT_RETENTION_DAYS = 30
DEFAULT_PREFIX = "daily"
DEFAULT_KEY_PATH = Path.home() / ".config" / "clawock-backup" / "backup.key"
DEFAULT_STATE_DIR = Path.home() / ".local" / "state" / "clawock" / "gcs-backup"
DEFAULT_LOCK_FILE = DEFAULT_STATE_DIR / "backup.lock"
DEFAULT_LEDGER_FILE = DEFAULT_STATE_DIR / "history.jsonl"
DEFAULT_NOTIFY_ENV = Path("/root/tools/agent-dispatch/notify.env")
_CHECKOUT = Path(__file__).resolve().parents[3]

GCS_US_FREE_TIER_BYTES = 5 * 1024 * 1024 * 1024  # 5 GiB
OPENSSL_CIPHER = "-aes-256-cbc"
OPENSSL_PBKDF2_ITER = 600000
OPENSSL_DIGEST = "sha256"
CIPHER_FORMAT_VERSION = "openssl-aes-256-cbc-pbkdf2-sha256-hmac-v1"
SALTED_MAGIC = b"Salted__"
PUBLIC_IAM_MEMBERS = frozenset({"allUsers", "allAuthenticatedUsers"})

# Default irreplaceable local state whitelist: (archive_prefix, host_path).
DEFAULT_BACKUP_TARGETS: tuple[tuple[str, Path], ...] = (
    ("runtime/portfolio.json", Path.home() / ".local/share/clawock/runtime/portfolio.json"),
    ("runtime/memory/decisions.jsonl", Path.home() / ".local/share/clawock/runtime/memory/decisions.jsonl"),
    ("runtime/memory/proposals.jsonl", Path.home() / ".local/share/clawock/runtime/memory/proposals.jsonl"),
    ("runtime/memory/weekly", Path.home() / ".local/share/clawock/runtime/memory/weekly"),
    ("runtime/memory/brief-versions", Path.home() / ".local/share/clawock/runtime/memory/brief-versions"),
    ("shared-memory", Path.home() / ".shared-memory"),
)

# Source root path components that must never be backed up to cloud storage.
FORBIDDEN_SOURCE_FRAGMENTS = (
    "/.config/gcloud",
    "/.config/clawock-backup",
    "/.ssh",
    "/.gnupg",
    "/tools/x-post",
    "/tools/agent-dispatch/notify.env",
    "/tools/agent-dispatch/limits.env",
)

# Transient or credential filenames excluded anywhere inside backed-up trees.
EXCLUDED_FILENAME_GLOBS = (
    "*.lock",
    ".lock",
    "*.tmp",
    "*.swp",
    "*.sock",
    ".DS_Store",
    ".env",
    ".env.*",
    "*.env",
    "notify.env",
    "limits.env",
    "backup.key",
    "*.key",
    "*.pem",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "*.secret",
    "*.token",
    "adc.json",
    "application_default_credentials.json",
    "credentials.json",
    "credentials.yaml",
    ".credentials.yaml",
    "*credentials*.db",
    "*access_tokens*.db",
    ".netrc",
    "id_rsa",
    "id_rsa.*",
    "id_ed25519",
    "id_ed25519.*",
)
EXCLUDED_FILENAME_REGEXES = (
    re.compile(r"^openclaw\.json$", re.IGNORECASE),
)


def _load_rest_helper():
    helper_path = Path(__file__).resolve().with_name("_gcp_rest.py")
    spec = importlib.util.spec_from_file_location("_gcp_rest", helper_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load GCP REST helper at {helper_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_REST = _load_rest_helper()


def _openssl_bin() -> str:
    candidate = Path("/usr/bin/openssl")
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    found = shutil.which("openssl")
    if found:
        return found
    raise RuntimeError("openssl binary not found on host")


def validate_us_free_region(region: str) -> str:
    norm = (region or "").strip().lower()
    if norm not in US_ALWAYS_FREE_REGIONS:
        allowed = ", ".join(sorted(US_ALWAYS_FREE_REGIONS))
        raise ValueError(
            f"refusing GCS region {region!r}: only US Always Free single regions ({allowed}) are allowed "
            "(Asia/Europe/multi-region buckets have NO 5 GiB Always Free tier)"
        )
    return norm


def build_bucket_payload(
    bucket: str,
    *,
    region: str = DEFAULT_REGION,
    retention_days: int = DEFAULT_RETENTION_DAYS,
) -> dict:
    clean_region = validate_us_free_region(region)
    if not (1 <= retention_days <= 365):
        raise ValueError(f"retention_days must be in [1, 365], got {retention_days}")
    return {
        "name": bucket,
        "location": clean_region.upper(),
        "storageClass": "STANDARD",
        "iamConfiguration": {
            "uniformBucketLevelAccess": {"enabled": True},
            "publicAccessPrevention": "enforced",
        },
        "versioning": {"enabled": False},
        "lifecycle": {
            "rule": [
                {
                    "action": {"type": "Delete"},
                    "condition": {"age": retention_days},
                }
            ]
        },
    }


def verify_bucket_policy(
    bucket_meta: dict,
    iam_policy: dict | None = None,
    *,
    max_retention_days: int = DEFAULT_RETENTION_DAYS,
) -> list[str]:
    """Return a list of policy violations (empty list means compliant)."""
    violations: list[str] = []
    location = str(bucket_meta.get("location") or "").strip().lower()
    if location not in US_ALWAYS_FREE_REGIONS:
        violations.append(f"location {location!r} not in US Always Free regions {sorted(US_ALWAYS_FREE_REGIONS)}")

    loc_type = str(bucket_meta.get("locationType") or "").strip().lower()
    if loc_type and loc_type != "region":
        violations.append(f"locationType is {loc_type!r}, expected single 'region'")

    storage_class = str(bucket_meta.get("storageClass") or "").strip().upper()
    if storage_class != "STANDARD":
        violations.append(f"storageClass is {storage_class!r}, expected 'STANDARD'")

    iam_cfg = bucket_meta.get("iamConfiguration") or {}
    ubla = (iam_cfg.get("uniformBucketLevelAccess") or {}).get("enabled")
    if ubla is not True:
        violations.append("uniformBucketLevelAccess.enabled is not True")

    pap = str(iam_cfg.get("publicAccessPrevention") or "").strip().lower()
    if pap != "enforced":
        violations.append(f"publicAccessPrevention is {pap!r}, expected 'enforced'")

    if (bucket_meta.get("versioning") or {}).get("enabled") is True:
        violations.append("object versioning is enabled (would accumulate noncurrent versions)")

    rules = (bucket_meta.get("lifecycle") or {}).get("rule") or []
    has_delete_rule = False
    for rule in rules:
        action = (rule.get("action") or {}).get("type")
        age = (rule.get("condition") or {}).get("age")
        if action == "Delete" and isinstance(age, int) and 1 <= age <= max_retention_days:
            has_delete_rule = True
            break
    if not has_delete_rule:
        violations.append(f"missing Lifecycle Delete rule with age <= {max_retention_days} days")

    if iam_policy is not None:
        for binding in iam_policy.get("bindings") or []:
            for member in binding.get("members") or []:
                if member in PUBLIC_IAM_MEMBERS:
                    violations.append(f"public IAM binding detected: {member} in {binding.get('role')}")
    return violations


def init_key_file(key_path: Path, *, force: bool = False) -> dict:
    """Create a 256-bit base64 key file with strict 0700 dir / 0600 file permissions."""
    if key_path.exists() and not force:
        validate_key_file(key_path)
        return {"created": False, "path": str(key_path), "mode": oct(stat.S_IMODE(key_path.stat().st_mode))}
    key_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(key_path.parent, 0o700)
    raw_token = base64.b64encode(secrets.token_bytes(32)).decode("ascii") + "\n"
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(str(key_path), flags, 0o600)
    try:
        os.write(fd, raw_token.encode("ascii"))
    finally:
        os.close(fd)
    os.chmod(key_path, 0o600)
    return {"created": True, "path": str(key_path), "mode": oct(stat.S_IMODE(key_path.stat().st_mode))}


def validate_key_file(key_path: Path) -> bytes:
    """Verify key file exists, has mode 0600 (no group/other bits), and return key bytes."""
    if not key_path.is_file():
        raise RuntimeError(f"backup encryption key not found: {key_path}")
    st = key_path.stat()
    if stat.S_IMODE(st.st_mode) & 0o077:
        raise RuntimeError(
            f"backup encryption key {key_path} has overly broad permissions ({oct(stat.S_IMODE(st.st_mode))}); "
            "run `chmod 600` before proceeding"
        )
    raw_lines = key_path.read_bytes().splitlines()
    if not raw_lines or len(raw_lines[0].strip()) < 32:
        raise RuntimeError(f"backup encryption key {key_path} is empty or too short (need >= 32 chars)")
    return raw_lines[0].strip()


def _check_source_allowed(src_path: Path) -> None:
    posix = src_path.as_posix()
    for frag in FORBIDDEN_SOURCE_FRAGMENTS:
        if frag in posix:
            raise ValueError(f"refusing forbidden credential/config source path: {src_path}")
    if is_excluded_filename(src_path.name):
        raise ValueError(f"refusing credential/excluded source file: {src_path}")


def is_excluded_filename(name: str) -> bool:
    low = name.lower()
    if any(fnmatch.fnmatchcase(low, pat) for pat in EXCLUDED_FILENAME_GLOBS):
        return True
    return any(rx.search(name) for rx in EXCLUDED_FILENAME_REGEXES)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _md5_b64_file(path: Path) -> str:
    h = hashlib.md5()  # noqa: S324 - required only for GCS object md5Hash transport verification
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return base64.b64encode(h.digest()).decode("ascii")


def _hmac_sha256_file(path: Path, key_bytes: bytes) -> str:
    mac = hmac.new(key_bytes, digestmod=hashlib.sha256)
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            mac.update(chunk)
    return mac.hexdigest()


def collect_backup_files(
    targets: list[tuple[str, Path]] | tuple[tuple[str, Path], ...],
) -> tuple[list[tuple[str, Path]], list[str], list[str]]:
    """Collect (archive_rel_path, resolved_file_path) pairs plus excluded/missing lists."""
    collected: list[tuple[str, Path]] = []
    excluded: list[str] = []
    missing: list[str] = []

    for arc_prefix, raw_src in targets:
        _check_source_allowed(raw_src)
        clean_prefix = arc_prefix.strip("/")
        if not clean_prefix or ".." in Path(clean_prefix).parts:
            raise ValueError(f"invalid archive prefix: {arc_prefix!r}")
        if not raw_src.exists():
            missing.append(str(raw_src))
            continue

        # Top-level target may be a symlink (e.g. ~/.shared-memory -> ~/.claude/projects/-root/memory).
        resolved_root = raw_src.resolve()
        _check_source_allowed(resolved_root)

        if resolved_root.is_file():
            collected.append((clean_prefix, resolved_root))
            continue

        if resolved_root.is_dir():
            for dirpath, dirnames, filenames in os.walk(resolved_root, followlinks=False):
                dirnames.sort()
                filenames.sort()
                # Skip forbidden/credential subdirectories if ever introduced.
                kept_dirs = []
                for dname in dirnames:
                    dpath = Path(dirpath) / dname
                    if dpath.is_symlink():
                        excluded.append(f"{dpath} (symlink)")
                        continue
                    if is_excluded_filename(dname):
                        excluded.append(f"{dpath} (excluded dir)")
                        continue
                    kept_dirs.append(dname)
                dirnames[:] = kept_dirs

                for fname in filenames:
                    fpath = Path(dirpath) / fname
                    if fpath.is_symlink():
                        excluded.append(f"{fpath} (symlink)")
                        continue
                    if is_excluded_filename(fname):
                        excluded.append(f"{fpath} (excluded)")
                        continue
                    try:
                        st = fpath.lstat()
                    except OSError:
                        excluded.append(f"{fpath} (unreadable)")
                        continue
                    if not stat.S_ISREG(st.st_mode):
                        excluded.append(f"{fpath} (non-regular)")
                        continue
                    rel = fpath.relative_to(resolved_root).as_posix()
                    collected.append((f"{clean_prefix}/{rel}", fpath))

    collected.sort(key=lambda item: item[0])
    return collected, excluded, missing


def create_backup_archive(
    targets: list[tuple[str, Path]] | tuple[tuple[str, Path], ...],
    dest_tar_gz: Path,
) -> dict:
    """Create a gzip-compressed tar archive containing all allowed files + manifest.sha256."""
    files, excluded, missing = collect_backup_files(targets)
    if not files:
        raise RuntimeError("no files collected for backup; refusing to upload empty archive")

    manifest_lines: list[str] = []
    raw_bytes = 0
    with tarfile.open(dest_tar_gz, mode="w:gz", compresslevel=6) as tf:
        for arc_name, src_file in files:
            digest = _sha256_file(src_file)
            size = src_file.stat().st_size
            raw_bytes += size
            manifest_lines.append(f"{digest}  {arc_name}\n")
            tf.add(src_file, arcname=arc_name, recursive=False)

        manifest_bytes = "".join(manifest_lines).encode("utf-8")
        info = tarfile.TarInfo(name="manifest.sha256")
        info.size = len(manifest_bytes)
        info.mtime = int(time.time())
        info.mode = 0o600
        tf.addfile(info, io.BytesIO(manifest_bytes))

    os.chmod(dest_tar_gz, 0o600)
    return {
        "file_count": len(files),
        "raw_bytes": raw_bytes,
        "compressed_bytes": dest_tar_gz.stat().st_size,
        "plaintext_tar_gz_sha256": _sha256_file(dest_tar_gz),
        "excluded_count": len(excluded),
        "excluded_files": excluded,
        "missing_targets": missing,
    }


def encrypt_archive(src_tar_gz: Path, dest_enc: Path, key_path: Path) -> dict:
    """Encrypt archive locally via OpenSSL AES-256-CBC + PBKDF2-SHA256 + HMAC-SHA256."""
    key_bytes = validate_key_file(key_path)
    cmd = [
        _openssl_bin(),
        "enc",
        OPENSSL_CIPHER,
        "-pbkdf2",
        "-iter",
        str(OPENSSL_PBKDF2_ITER),
        "-salt",
        "-md",
        OPENSSL_DIGEST,
        "-pass",
        f"file:{key_path}",
        "-in",
        str(src_tar_gz),
        "-out",
        str(dest_enc),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"openssl encrypt failed (rc={proc.returncode}): {(proc.stderr or '').strip()[:240]}")
    if not dest_enc.is_file() or dest_enc.stat().st_size <= 16:
        raise RuntimeError("openssl produced an empty or truncated encrypted artifact")
    with dest_enc.open("rb") as fh:
        magic = fh.read(len(SALTED_MAGIC))
    if magic != SALTED_MAGIC:
        raise RuntimeError("encrypted artifact missing OpenSSL Salted__ header; refusing upload")
    os.chmod(dest_enc, 0o600)
    return {
        "encrypted_bytes": dest_enc.stat().st_size,
        "ciphertext_sha256": _sha256_file(dest_enc),
        "ciphertext_md5_b64": _md5_b64_file(dest_enc),
        "ciphertext_hmac_sha256": _hmac_sha256_file(dest_enc, key_bytes),
    }


def decrypt_archive(
    src_enc: Path,
    dest_tar_gz: Path,
    key_path: Path,
    *,
    expected_ciphertext_sha256: str | None = None,
    expected_ciphertext_hmac: str | None = None,
    expected_plaintext_sha256: str | None = None,
) -> dict:
    """Verify ciphertext SHA-256 & HMAC (Encrypt-then-MAC), then decrypt via OpenSSL."""
    key_bytes = validate_key_file(key_path)
    with src_enc.open("rb") as fh:
        magic = fh.read(len(SALTED_MAGIC))
    if magic != SALTED_MAGIC:
        raise RuntimeError("ciphertext missing OpenSSL Salted__ header")

    actual_ct_sha = _sha256_file(src_enc)
    if expected_ciphertext_sha256 and not hmac.compare_digest(actual_ct_sha, expected_ciphertext_sha256):
        raise RuntimeError(
            f"ciphertext SHA-256 mismatch: expected {expected_ciphertext_sha256}, got {actual_ct_sha}"
        )

    actual_hmac = _hmac_sha256_file(src_enc, key_bytes)
    if expected_ciphertext_hmac and not hmac.compare_digest(actual_hmac, expected_ciphertext_hmac):
        raise RuntimeError("ciphertext HMAC-SHA256 verification failed (possible tampering or wrong key)")

    cmd = [
        _openssl_bin(),
        "enc",
        "-d",
        OPENSSL_CIPHER,
        "-pbkdf2",
        "-iter",
        str(OPENSSL_PBKDF2_ITER),
        "-md",
        OPENSSL_DIGEST,
        "-pass",
        f"file:{key_path}",
        "-in",
        str(src_enc),
        "-out",
        str(dest_tar_gz),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"openssl decrypt failed (rc={proc.returncode}): {(proc.stderr or '').strip()[:240]}")
    os.chmod(dest_tar_gz, 0o600)

    actual_pt_sha = _sha256_file(dest_tar_gz)
    if expected_plaintext_sha256 and not hmac.compare_digest(actual_pt_sha, expected_plaintext_sha256):
        raise RuntimeError(
            f"decrypted tar.gz SHA-256 mismatch: expected {expected_plaintext_sha256}, got {actual_pt_sha}"
        )
    return {
        "ciphertext_sha256": actual_ct_sha,
        "ciphertext_hmac_verified": bool(expected_ciphertext_hmac),
        "plaintext_tar_gz_sha256": actual_pt_sha,
    }


def extract_and_verify_archive(tar_gz_path: Path, dest_dir: Path) -> dict:
    """Safely extract archive into `dest_dir` and verify every file against manifest.sha256."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_root = dest_dir.resolve()
    extracted_files: set[str] = set()

    with tarfile.open(tar_gz_path, mode="r:gz") as tf:
        members = tf.getmembers()
        for member in members:
            mpath = Path(member.name)
            if mpath.is_absolute() or ".." in mpath.parts:
                raise RuntimeError(f"unsafe archive member path: {member.name!r}")
            if not (member.isfile() or member.isdir()):
                raise RuntimeError(f"refusing non-regular archive member (type={member.type!r}): {member.name!r}")
            target = (dest_root / mpath).resolve()
            if target != dest_root and not target.is_relative_to(dest_root):
                raise RuntimeError(f"archive member escapes destination root: {member.name!r}")

        for member in members:
            target = dest_root / member.name
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            src_fh = tf.extractfile(member)
            if src_fh is None:
                raise RuntimeError(f"unable to extract regular file member: {member.name!r}")
            with src_fh, target.open("wb") as out_fh:
                shutil.copyfileobj(src_fh, out_fh)
            if member.name != "manifest.sha256":
                extracted_files.add(Path(member.name).as_posix())

    manifest_path = dest_root / "manifest.sha256"
    if not manifest_path.is_file():
        raise RuntimeError("restored archive is missing manifest.sha256")

    manifest_entries: dict[str, str] = {}
    for line in manifest_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, rel = line.split("  ", 1)
        manifest_entries[rel] = digest

    mismatches: list[str] = []
    verified_count = 0
    for rel, expected_sha in manifest_entries.items():
        restored_file = dest_root / rel
        if not restored_file.is_file():
            mismatches.append(f"missing: {rel}")
            continue
        actual_sha = _sha256_file(restored_file)
        if not hmac.compare_digest(actual_sha, expected_sha):
            mismatches.append(f"sha256 mismatch: {rel}")
            continue
        verified_count += 1

    unexpected = sorted(extracted_files - set(manifest_entries))
    if unexpected:
        mismatches.extend(f"unexpected file: {u}" for u in unexpected)
    if mismatches:
        raise RuntimeError(f"restore manifest verification failed ({len(mismatches)} issues): {mismatches[:5]}")

    return {
        "dest_dir": str(dest_root),
        "verified_files": verified_count,
        "manifest_entries": manifest_entries,
    }


def compare_restored_with_sources(
    dest_dir: Path,
    manifest_entries: dict[str, str],
    targets: list[tuple[str, Path]] | tuple[tuple[str, Path], ...],
) -> dict:
    """Compare SHA-256 of every restored file against current live source files."""
    files, _, _ = collect_backup_files(targets)
    live_map = {arc_name: src_path for arc_name, src_path in files}
    matched = 0
    diffs: list[str] = []
    for rel, restored_sha in manifest_entries.items():
        live_path = live_map.get(rel)
        if live_path is None or not live_path.is_file():
            diffs.append(f"missing_live: {rel}")
            continue
        live_sha = _sha256_file(live_path)
        if hmac.compare_digest(live_sha, restored_sha):
            matched += 1
        else:
            diffs.append(f"changed_since_backup: {rel}")
    return {
        "compared_files": len(manifest_entries),
        "exact_sha256_matches": matched,
        "differences": diffs,
    }


def _gcs_get_bucket(bucket: str, *, project: str, token: str) -> dict | None:
    url = f"https://storage.googleapis.com/storage/v1/b/{urllib.parse.quote(bucket, safe='')}"
    try:
        return _REST.rest_json("GET", url, token=token, quota_project=project, timeout=20)
    except RuntimeError as exc:
        if "HTTP 404" in str(exc):
            return None
        raise


def _gcs_get_bucket_iam(bucket: str, *, project: str, token: str) -> dict:
    url = f"https://storage.googleapis.com/storage/v1/b/{urllib.parse.quote(bucket, safe='')}/iam"
    return _REST.rest_json("GET", url, token=token, quota_project=project, timeout=20)


def ensure_bucket(
    *,
    bucket: str = DEFAULT_BUCKET,
    project: str = DEFAULT_PROJECT,
    region: str = DEFAULT_REGION,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    execute: bool = False,
) -> dict:
    """Create or verify the US Always Free private GCS backup bucket."""
    payload = build_bucket_payload(bucket, region=region, retention_days=retention_days)
    if not execute:
        return {
            "dry_run": True,
            "action": "ensure-bucket",
            "project": project,
            "bucket": bucket,
            "desired_config": payload,
        }

    token = _REST.refresh_access_token()
    existing = _gcs_get_bucket(bucket, project=project, token=token)
    created = False
    if existing is None:
        create_url = (
            "https://storage.googleapis.com/storage/v1/b?"
            + urllib.parse.urlencode({"project": project})
        )
        existing = _REST.rest_json(
            "POST", create_url, token=token, quota_project=project, payload=payload, timeout=30
        )
        created = True

    iam_policy = _gcs_get_bucket_iam(bucket, project=project, token=token)
    violations = verify_bucket_policy(existing, iam_policy, max_retention_days=retention_days)
    if violations:
        raise RuntimeError(f"bucket {bucket!r} failed security/cost policy verification: {'; '.join(violations)}")

    return {
        "dry_run": False,
        "created": created,
        "project": project,
        "bucket": bucket,
        "location": existing.get("location"),
        "locationType": existing.get("locationType"),
        "storageClass": existing.get("storageClass"),
        "uniformBucketLevelAccess": (existing.get("iamConfiguration") or {}).get("uniformBucketLevelAccess"),
        "publicAccessPrevention": (existing.get("iamConfiguration") or {}).get("publicAccessPrevention"),
        "lifecycle": existing.get("lifecycle"),
        "softDeletePolicy": existing.get("softDeletePolicy"),
        "iam_roles": [b.get("role") for b in (iam_policy.get("bindings") or [])],
        "policy_violations": [],
    }


def list_backups(
    *,
    bucket: str = DEFAULT_BUCKET,
    project: str = DEFAULT_PROJECT,
    prefix: str = DEFAULT_PREFIX,
) -> dict:
    """List encrypted backup objects in the GCS bucket and compare total usage to 5 GiB."""
    token = _REST.refresh_access_token()
    params = {"prefix": f"{prefix.strip('/')}/"} if prefix else {}
    items: list[dict] = []
    page_token: str | None = None
    while True:
        q = dict(params)
        if page_token:
            q["pageToken"] = page_token
        url = (
            f"https://storage.googleapis.com/storage/v1/b/{urllib.parse.quote(bucket, safe='')}/o"
            + (f"?{urllib.parse.urlencode(q)}" if q else "")
        )
        resp = _REST.rest_json("GET", url, token=token, quota_project=project, timeout=20)
        for obj in resp.get("items") or []:
            items.append(
                {
                    "name": obj.get("name"),
                    "size": int(obj.get("size") or 0),
                    "storageClass": obj.get("storageClass"),
                    "timeCreated": obj.get("timeCreated"),
                    "md5Hash": obj.get("md5Hash"),
                }
            )
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    total_bytes = sum(i["size"] for i in items)
    return {
        "bucket": bucket,
        "prefix": prefix,
        "object_count": len(items),
        "total_bytes": total_bytes,
        "total_mib": round(total_bytes / (1024 * 1024), 3),
        "us_free_tier_gib": 5.0,
        "free_tier_pct": round((total_bytes / GCS_US_FREE_TIER_BYTES) * 100, 4),
        "within_us_always_free": total_bytes <= GCS_US_FREE_TIER_BYTES,
        "objects": sorted(items, key=lambda i: i.get("timeCreated") or "", reverse=True),
    }


def verify_live_bucket(
    *,
    bucket: str = DEFAULT_BUCKET,
    project: str = DEFAULT_PROJECT,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    prefix: str = DEFAULT_PREFIX,
) -> dict:
    token = _REST.refresh_access_token()
    meta = _gcs_get_bucket(bucket, project=project, token=token)
    if meta is None:
        raise RuntimeError(f"GCS bucket {bucket!r} does not exist")
    iam_policy = _gcs_get_bucket_iam(bucket, project=project, token=token)
    violations = verify_bucket_policy(meta, iam_policy, max_retention_days=retention_days)
    listing = list_backups(bucket=bucket, project=project, prefix=prefix)
    return {
        "bucket": bucket,
        "project": project,
        "compliant": not violations,
        "violations": violations,
        "location": meta.get("location"),
        "locationType": meta.get("locationType"),
        "storageClass": meta.get("storageClass"),
        "uniformBucketLevelAccess": (meta.get("iamConfiguration") or {}).get("uniformBucketLevelAccess"),
        "publicAccessPrevention": (meta.get("iamConfiguration") or {}).get("publicAccessPrevention"),
        "lifecycle": meta.get("lifecycle"),
        "softDeletePolicy": meta.get("softDeletePolicy"),
        "object_count": listing["object_count"],
        "total_bytes": listing["total_bytes"],
        "total_mib": listing["total_mib"],
        "free_tier_pct": listing["free_tier_pct"],
        "within_us_always_free": listing["within_us_always_free"],
    }


def _append_ledger(ledger_path: Path | None, record: dict) -> None:
    if ledger_path is None:
        return
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def _notify_failure_best_effort(message: str, notify_env: Path = DEFAULT_NOTIFY_ENV) -> None:
    """Optional Telegram failure alert matching host patrol convention; never masks exit code."""
    try:
        if not notify_env.is_file():
            return
        conf = {}
        for line in notify_env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                conf[k.strip()] = v.strip().strip("'\"")
        target = conf.get("TELEGRAM_TARGET", "")
        if not target:
            return
        channel = conf.get("TELEGRAM_CHANNEL", "telegram") or "telegram"
        if str(_CHECKOUT) not in sys.path:
            sys.path.insert(0, str(_CHECKOUT))
        checkout_src = _CHECKOUT / "src"
        if checkout_src.is_dir() and str(checkout_src) not in sys.path:
            sys.path.insert(0, str(checkout_src))
        from clawock.providers.delivery import OpenClawDelivery

        sent = OpenClawDelivery(timeout=45).send(channel, target, message)
        if getattr(sent, "status", None) == "failed":
            print(f"gcs_encrypted_backup: failure alert send failed: {str(getattr(sent, 'detail', ''))[-160:]}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001 - best-effort alerting must never hide primary backup failure
        print(f"gcs_encrypted_backup: failure alert error: {exc}", file=sys.stderr)


def run_backup(
    *,
    bucket: str = DEFAULT_BUCKET,
    project: str = DEFAULT_PROJECT,
    prefix: str = DEFAULT_PREFIX,
    key_path: Path = DEFAULT_KEY_PATH,
    targets: list[tuple[str, Path]] | tuple[tuple[str, Path], ...] = DEFAULT_BACKUP_TARGETS,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    lock_file: Path | None = DEFAULT_LOCK_FILE,
    ledger_file: Path | None = DEFAULT_LEDGER_FILE,
    execute: bool = False,
    notify_on_failure: bool = False,
    now: datetime | None = None,
) -> dict:
    """Archive, encrypt locally, and (when execute=True) upload ciphertext to GCS."""
    started = time.monotonic()
    ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    stamp = ts.strftime("%Y%m%d-%H%M%SZ")
    clean_prefix = prefix.strip("/")
    base_name = f"clawock-backup-{stamp}"
    enc_object = f"{clean_prefix}/{base_name}.tar.gz.enc" if clean_prefix else f"{base_name}.tar.gz.enc"
    meta_object = f"{clean_prefix}/{base_name}.meta.json" if clean_prefix else f"{base_name}.meta.json"

    lock_fh = None
    if lock_file is not None:
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        lock_fh = lock_file.open("w", encoding="utf-8")
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            lock_fh.close()
            raise RuntimeError(f"another gcs backup process holds lock {lock_file}") from exc
        lock_fh.write(f"{os.getpid()}\n")
        lock_fh.flush()

    try:
        validate_key_file(key_path)
        with tempfile.TemporaryDirectory(prefix="clawock-gcs-backup-") as tmpdir:
            tmp = Path(tmpdir)
            os.chmod(tmp, 0o700)
            tar_path = tmp / f"{base_name}.tar.gz"
            enc_path = tmp / f"{base_name}.tar.gz.enc"
            meta_path = tmp / f"{base_name}.meta.json"

            archive_info = create_backup_archive(targets, tar_path)
            enc_info = encrypt_archive(tar_path, enc_path, key_path)

            # Metadata uploaded beside ciphertext contains ZERO file contents, paths, or secrets.
            meta_payload = {
                "format_version": CIPHER_FORMAT_VERSION,
                "created_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "object_name": enc_object,
                "cipher": OPENSSL_CIPHER.lstrip("-"),
                "pbkdf2_iter": OPENSSL_PBKDF2_ITER,
                "pbkdf2_digest": OPENSSL_DIGEST,
                "file_count": archive_info["file_count"],
                "raw_bytes": archive_info["raw_bytes"],
                "compressed_bytes": archive_info["compressed_bytes"],
                "encrypted_bytes": enc_info["encrypted_bytes"],
                "plaintext_tar_gz_sha256": archive_info["plaintext_tar_gz_sha256"],
                "ciphertext_sha256": enc_info["ciphertext_sha256"],
                "ciphertext_hmac_sha256": enc_info["ciphertext_hmac_sha256"],
                "excluded_count": archive_info["excluded_count"],
            }
            meta_path.write_text(json.dumps(meta_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.chmod(meta_path, 0o600)

            uploaded = False
            if execute:
                token = _REST.refresh_access_token()
                bucket_meta = _gcs_get_bucket(bucket, project=project, token=token)
                if bucket_meta is None:
                    raise RuntimeError(f"target GCS bucket {bucket!r} does not exist; run ensure-bucket first")
                iam_policy = _gcs_get_bucket_iam(bucket, project=project, token=token)
                violations = verify_bucket_policy(bucket_meta, iam_policy, max_retention_days=retention_days)
                if violations:
                    raise RuntimeError(f"refusing upload to non-compliant bucket {bucket!r}: {'; '.join(violations)}")

                enc_url = (
                    f"https://storage.googleapis.com/upload/storage/v1/b/"
                    f"{urllib.parse.quote(bucket, safe='')}/o?"
                    + urllib.parse.urlencode({"uploadType": "media", "name": enc_object})
                )
                enc_resp = _REST.rest_upload_file(
                    enc_url,
                    enc_path,
                    token=token,
                    content_type="application/octet-stream",
                    quota_project=project,
                    timeout=180,
                )
                if int(enc_resp.get("size") or -1) != enc_info["encrypted_bytes"]:
                    raise RuntimeError(
                        f"GCS upload size mismatch for {enc_object}: "
                        f"local={enc_info['encrypted_bytes']} remote={enc_resp.get('size')}"
                    )
                if enc_resp.get("md5Hash") != enc_info["ciphertext_md5_b64"]:
                    raise RuntimeError(
                        f"GCS upload MD5 mismatch for {enc_object}: "
                        f"local={enc_info['ciphertext_md5_b64']} remote={enc_resp.get('md5Hash')}"
                    )

                meta_url = (
                    f"https://storage.googleapis.com/upload/storage/v1/b/"
                    f"{urllib.parse.quote(bucket, safe='')}/o?"
                    + urllib.parse.urlencode({"uploadType": "media", "name": meta_object})
                )
                _REST.rest_upload_file(
                    meta_url,
                    meta_path,
                    token=token,
                    content_type="application/json",
                    quota_project=project,
                    timeout=60,
                )
                uploaded = True

            result = {
                "status": "ok",
                "dry_run": not execute,
                "uploaded": uploaded,
                "bucket": bucket,
                "enc_object": enc_object,
                "meta_object": meta_object,
                "created_utc": meta_payload["created_utc"],
                "file_count": archive_info["file_count"],
                "raw_bytes": archive_info["raw_bytes"],
                "raw_mib": round(archive_info["raw_bytes"] / (1024 * 1024), 3),
                "compressed_bytes": archive_info["compressed_bytes"],
                "encrypted_bytes": enc_info["encrypted_bytes"],
                "encrypted_mib": round(enc_info["encrypted_bytes"] / (1024 * 1024), 3),
                "plaintext_tar_gz_sha256": archive_info["plaintext_tar_gz_sha256"],
                "ciphertext_sha256": enc_info["ciphertext_sha256"],
                "ciphertext_md5_b64": enc_info["ciphertext_md5_b64"],
                "excluded_count": archive_info["excluded_count"],
                "excluded_files": archive_info["excluded_files"],
                "missing_targets": archive_info["missing_targets"],
                "elapsed_sec": round(time.monotonic() - started, 3),
            }
            if execute:
                _append_ledger(ledger_file, {k: v for k, v in result.items() if k != "excluded_files"})
            return result
    except Exception as exc:
        err_record = {
            "status": "error",
            "dry_run": not execute,
            "bucket": bucket,
            "created_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "error": str(exc)[:400],
            "elapsed_sec": round(time.monotonic() - started, 3),
        }
        if execute:
            _append_ledger(ledger_file, err_record)
            if notify_on_failure:
                _notify_failure_best_effort(
                    f"[clawock-backup] GCS 加密灾备失败 ({ts.strftime('%Y-%m-%d %H:%M UTC')}): {str(exc)[:220]}"
                )
        raise
    finally:
        if lock_fh is not None:
            try:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
            finally:
                lock_fh.close()


def run_restore(
    *,
    bucket: str = DEFAULT_BUCKET,
    project: str = DEFAULT_PROJECT,
    prefix: str = DEFAULT_PREFIX,
    object_name: str | None = None,
    key_path: Path = DEFAULT_KEY_PATH,
    dest_dir: Path,
    compare_sources: bool = False,
    targets: list[tuple[str, Path]] | tuple[tuple[str, Path], ...] = DEFAULT_BACKUP_TARGETS,
) -> dict:
    """Download encrypted backup from GCS, verify SHA-256/HMAC, decrypt, extract, and verify manifest."""
    validate_key_file(key_path)
    token = _REST.refresh_access_token()

    chosen_enc = object_name
    if not chosen_enc:
        listing = list_backups(bucket=bucket, project=project, prefix=prefix)
        enc_items = [o for o in listing["objects"] if str(o.get("name") or "").endswith(".tar.gz.enc")]
        if not enc_items:
            raise RuntimeError(f"no .tar.gz.enc backups found in gs://{bucket}/{prefix}")
        chosen_enc = str(enc_items[0]["name"])

    meta_obj = chosen_enc[:-11] + ".meta.json" if chosen_enc.endswith(".tar.gz.enc") else None

    with tempfile.TemporaryDirectory(prefix="clawock-gcs-restore-") as tmpdir:
        tmp = Path(tmpdir)
        os.chmod(tmp, 0o700)
        enc_local = tmp / "backup.tar.gz.enc"
        tar_local = tmp / "backup.tar.gz"

        dl_url = (
            f"https://storage.googleapis.com/storage/v1/b/"
            f"{urllib.parse.quote(bucket, safe='')}/o/"
            f"{urllib.parse.quote(chosen_enc, safe='')}?alt=media"
        )
        downloaded_bytes = _REST.rest_download_file(dl_url, enc_local, token=token, quota_project=project, timeout=180)
        os.chmod(enc_local, 0o600)

        meta_data: dict | None = None
        if meta_obj:
            meta_url = (
                f"https://storage.googleapis.com/storage/v1/b/"
                f"{urllib.parse.quote(bucket, safe='')}/o/"
                f"{urllib.parse.quote(meta_obj, safe='')}?alt=media"
            )
            meta_local = tmp / "backup.meta.json"
            try:
                _REST.rest_download_file(meta_url, meta_local, token=token, quota_project=project, timeout=60)
                meta_data = json.loads(meta_local.read_text(encoding="utf-8"))
            except RuntimeError as exc:
                if "HTTP 404" not in str(exc):
                    raise

        dec_info = decrypt_archive(
            enc_local,
            tar_local,
            key_path,
            expected_ciphertext_sha256=(meta_data or {}).get("ciphertext_sha256"),
            expected_ciphertext_hmac=(meta_data or {}).get("ciphertext_hmac_sha256"),
            expected_plaintext_sha256=(meta_data or {}).get("plaintext_tar_gz_sha256"),
        )
        extract_info = extract_and_verify_archive(tar_local, dest_dir)
        result = {
            "status": "ok",
            "bucket": bucket,
            "object_name": chosen_enc,
            "meta_verified": meta_data is not None,
            "downloaded_bytes": downloaded_bytes,
            "ciphertext_sha256": dec_info["ciphertext_sha256"],
            "ciphertext_hmac_verified": dec_info["ciphertext_hmac_verified"],
            "plaintext_tar_gz_sha256": dec_info["plaintext_tar_gz_sha256"],
            "dest_dir": extract_info["dest_dir"],
            "verified_files": extract_info["verified_files"],
        }
        if compare_sources:
            result["source_comparison"] = compare_restored_with_sources(
                dest_dir, extract_info["manifest_entries"], targets
            )
        return result


def _parse_targets(raw_targets: list[str] | None) -> tuple[tuple[str, Path], ...]:
    if not raw_targets:
        return DEFAULT_BACKUP_TARGETS
    parsed: list[tuple[str, Path]] = []
    for item in raw_targets:
        if "=" in item:
            arc, host_path = item.split("=", 1)
            parsed.append((arc.strip(), Path(host_path.strip())))
        else:
            p = Path(item.strip())
            parsed.append((p.name, p))
    return tuple(parsed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=os.environ.get("CLAWOCK_BACKUP_PROJECT", DEFAULT_PROJECT))
    parser.add_argument("--bucket", default=os.environ.get("CLAWOCK_BACKUP_BUCKET", DEFAULT_BUCKET))
    parser.add_argument("--prefix", default=os.environ.get("CLAWOCK_BACKUP_PREFIX", DEFAULT_PREFIX))
    parser.add_argument("--key-file", type=Path, default=Path(os.environ.get("CLAWOCK_BACKUP_KEY", str(DEFAULT_KEY_PATH))))
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_key = sub.add_parser("init-key", help="Generate a 0600 256-bit local encryption key (never prints key)")
    p_key.add_argument("--force", action="store_true", help="Overwrite existing key file")

    p_eb = sub.add_parser("ensure-bucket", help="Create/verify private US Always Free GCS bucket (dry-run by default)")
    p_eb.add_argument("--region", default=DEFAULT_REGION)
    p_eb.add_argument("--retention-days", type=int, default=DEFAULT_RETENTION_DAYS)
    p_eb.add_argument("--execute", action="store_true", help="Actually create/verify bucket in GCS")

    p_vb = sub.add_parser("verify-bucket", help="Read-only verification of bucket region, privacy, lifecycle, and usage")
    p_vb.add_argument("--retention-days", type=int, default=DEFAULT_RETENTION_DAYS)

    sub.add_parser("list", help="List encrypted backup objects in GCS and check 5 GiB Always Free headroom")

    p_bk = sub.add_parser("backup", help="Archive + encrypt locally, then upload ciphertext (dry-run by default)")
    p_bk.add_argument("--target", action="append", help="Custom target as archive_rel=host_path (repeatable)")
    p_bk.add_argument("--retention-days", type=int, default=DEFAULT_RETENTION_DAYS)
    p_bk.add_argument("--lock-file", type=Path, default=DEFAULT_LOCK_FILE)
    p_bk.add_argument("--no-lock", action="store_true")
    p_bk.add_argument("--ledger-out", type=Path, default=DEFAULT_LEDGER_FILE)
    p_bk.add_argument("--no-ledger", action="store_true")
    p_bk.add_argument("--notify-on-failure", action="store_true")
    p_bk.add_argument("--execute", action="store_true", help="Upload ciphertext to GCS (default is local dry-run)")

    p_rs = sub.add_parser("restore", help="Download from GCS, verify SHA-256/HMAC, decrypt, extract, and check manifest")
    p_rs.add_argument("--object", dest="object_name", default=None, help="Specific GCS object (default: latest)")
    p_rs.add_argument("--dest", type=Path, required=True, help="Destination directory for restored files")
    p_rs.add_argument("--compare-source", action="store_true", help="Compare restored SHA-256 against current live files")
    p_rs.add_argument("--target", action="append", help="Custom targets for --compare-source")

    args = parser.parse_args(argv)
    if args.cmd == "init-key":
        payload = init_key_file(args.key_file, force=args.force)
    elif args.cmd == "ensure-bucket":
        payload = ensure_bucket(
            bucket=args.bucket,
            project=args.project,
            region=args.region,
            retention_days=args.retention_days,
            execute=args.execute,
        )
    elif args.cmd == "verify-bucket":
        payload = verify_live_bucket(
            bucket=args.bucket,
            project=args.project,
            retention_days=args.retention_days,
            prefix=args.prefix,
        )
    elif args.cmd == "list":
        payload = list_backups(bucket=args.bucket, project=args.project, prefix=args.prefix)
    elif args.cmd == "backup":
        payload = run_backup(
            bucket=args.bucket,
            project=args.project,
            prefix=args.prefix,
            key_path=args.key_file,
            targets=_parse_targets(args.target),
            retention_days=args.retention_days,
            lock_file=None if args.no_lock else args.lock_file,
            ledger_file=None if args.no_ledger else args.ledger_out,
            execute=args.execute,
            notify_on_failure=args.notify_on_failure,
        )
    else:
        payload = run_restore(
            bucket=args.bucket,
            project=args.project,
            prefix=args.prefix,
            object_name=args.object_name,
            key_path=args.key_file,
            dest_dir=args.dest,
            compare_sources=args.compare_source,
            targets=_parse_targets(args.target),
        )
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError) as exc:
        print(f"gcs_encrypted_backup: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
