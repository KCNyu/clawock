#!/usr/bin/env python3
"""Minimal stdlib-only Google Cloud OAuth/REST helper for host benefit tools.

Allows read-only billing/BigQuery checks and Vertex AI / Gemini API verification
on hosts without the ~700 MB `google-cloud-sdk` installation. Never logs or
prints access tokens, refresh tokens, client secrets, or API keys.
"""
from __future__ import annotations

import configparser
import json
import os
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

TOKEN_URL = "https://oauth2.googleapis.com/token"


def find_adc_file(config_dir: Path | None = None) -> Path:
    """Locate an authorized_user ADC JSON file (fail-closed if missing/ambiguous)."""
    env_cred = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if env_cred:
        candidate = Path(env_cred)
        if candidate.is_file():
            return candidate
        raise RuntimeError(f"GOOGLE_APPLICATION_CREDENTIALS not found: {candidate}")

    root = config_dir or (Path.home() / ".config" / "gcloud")
    standard_adc = root / "application_default_credentials.json"
    if standard_adc.is_file():
        return standard_adc

    active_name = "default"
    active_file = root / "active_config"
    if active_file.is_file():
        raw_active = active_file.read_text(encoding="utf-8").strip()
        if raw_active:
            active_name = raw_active

    cfg_path = root / "configurations" / f"config_{active_name}"
    if cfg_path.is_file():
        parser = configparser.ConfigParser()
        parser.read(cfg_path, encoding="utf-8")
        account = parser.get("core", "account", fallback="").strip()
        if account:
            legacy_adc = root / "legacy_credentials" / account / "adc.json"
            if legacy_adc.is_file():
                return legacy_adc

    legacy_dir = root / "legacy_credentials"
    if legacy_dir.is_dir():
        matches = sorted(p for p in legacy_dir.glob("*/adc.json") if p.is_file())
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise RuntimeError("multiple gcloud legacy adc.json files found; set active_config or GOOGLE_APPLICATION_CREDENTIALS")

    raise RuntimeError(f"no GCP authorized_user credentials found under {root}")


def refresh_access_token(adc_path: Path | None = None, *, timeout: int = 15) -> str:
    """Exchange an authorized_user refresh_token for a short-lived Bearer token."""
    path = adc_path or find_adc_file()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"failed to read GCP credentials file {path}: {exc}") from exc

    if not isinstance(raw, dict) or raw.get("type") != "authorized_user":
        raise RuntimeError(f"unsupported GCP credential type in {path} (expected 'authorized_user')")

    client_id = str(raw.get("client_id") or "").strip()
    client_secret = str(raw.get("client_secret") or "").strip()
    refresh_token = str(raw.get("refresh_token") or "").strip()
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError(f"incomplete authorized_user credentials in {path}")

    body = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        TOKEN_URL,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"GCP OAuth token refresh HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise RuntimeError(f"GCP OAuth token refresh failed: {exc}") from exc

    token = str(data.get("access_token") or "").strip()
    if not token:
        raise RuntimeError("GCP OAuth token refresh returned no access_token")
    return token


def rest_json(
    method: str,
    url: str,
    *,
    token: str,
    quota_project: str | None = None,
    payload: dict | None = None,
    timeout: int = 30,
) -> dict:
    """Perform an authenticated JSON request against a Google Cloud REST endpoint."""
    headers = {"Authorization": f"Bearer {token}"}
    if quota_project:
        headers["x-goog-user-project"] = quota_project
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"GCP REST HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise RuntimeError(f"GCP REST request failed: {exc}") from exc


def rest_upload_file(
    url: str,
    file_path: Path,
    *,
    token: str,
    content_type: str = "application/octet-stream",
    quota_project: str | None = None,
    timeout: int = 120,
) -> dict:
    """Upload a local file via authenticated HTTP POST and return the JSON response."""
    size = file_path.stat().st_size
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": content_type,
        "Content-Length": str(size),
    }
    if quota_project:
        headers["x-goog-user-project"] = quota_project
    try:
        with file_path.open("rb") as fh:
            req = urllib.request.Request(url, data=fh, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"GCP REST upload HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise RuntimeError(f"GCP REST upload failed: {exc}") from exc


def rest_download_file(
    url: str,
    dest_path: Path,
    *,
    token: str,
    quota_project: str | None = None,
    timeout: int = 120,
    chunk_size: int = 65536,
) -> int:
    """Stream an authenticated HTTP GET response directly into `dest_path`."""
    headers = {"Authorization": f"Bearer {token}"}
    if quota_project:
        headers["x-goog-user-project"] = quota_project
    req = urllib.request.Request(url, headers=headers, method="GET")
    written = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, dest_path.open("wb") as out:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                out.write(chunk)
                written += len(chunk)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"GCP REST download HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(f"GCP REST download failed: {exc}") from exc
    return written
