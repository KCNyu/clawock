"""Transfer the host health snapshot through one GitHub Actions variable."""
from __future__ import annotations

import argparse
import base64
import gzip
import io
import json
import os
import subprocess
import sys
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

_CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_CHECKOUT / "src"))

VARIABLE = "CLAWOCK_CRON_RECEIPTS"
HEARTBEATS = "assets/data/cron-heartbeats.json"
OUTCOMES = "assets/data/workflow-outcomes.json"
BUILD = "logs/dashboard_build_status.json"
LEGACY_RECEIPTS = (HEARTBEATS, OUTCOMES, BUILD)
MAX_ENCODED = 48 * 1024
MAX_DECODED = 2 * 1024 * 1024
# Allow one missed 20-minute publisher tick and five minutes of jitter.
MAX_AGE = timedelta(minutes=45)


def snapshot_paths():
    from clawock.automation import dreaming_health

    return (*LEGACY_RECEIPTS, dreaming_health.RECEIPT)


def _check_files(files):
    from clawock.automation import dreaming_health

    if not isinstance(files, dict) or set(files) - set(snapshot_paths()):
        raise ValueError("unexpected health snapshot members")
    for name, rows in ((HEARTBEATS, "events"), (OUTCOMES, "records")):
        doc = json.loads(files[name])
        if (not isinstance(doc, dict) or doc.get("schema_version") != 1
                or not isinstance(doc.get(rows), list)):
            raise ValueError("invalid receipt ledger schema")
    if BUILD in files and not isinstance(json.loads(files[BUILD]), dict):
        raise ValueError("invalid build receipt")
    if dreaming_health.RECEIPT in files:
        dreaming_health.validate(json.loads(files[dreaming_health.RECEIPT]))


def encode(files, *, now):
    _check_files(files)
    payload = json.dumps({"captured_at": now.isoformat(), "files": files},
                         ensure_ascii=False).encode()
    encoded = base64.b64encode(gzip.compress(payload, mtime=0)).decode("ascii")
    if len(payload) > MAX_DECODED or len(encoded) > MAX_ENCODED:
        raise ValueError("health snapshot exceeds the Actions variable budget")
    return encoded


def decode(encoded, *, now):
    if len(encoded) > MAX_ENCODED:
        raise ValueError("oversized health snapshot")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(base64.b64decode(encoded, validate=True))) as stream:
            payload = stream.read(MAX_DECODED + 1)
        if len(payload) > MAX_DECODED:
            raise ValueError("oversized receipt payload")
        snapshot = json.loads(payload)
        age = now - datetime.fromisoformat(snapshot["captured_at"])
        files = snapshot["files"]
        _check_files(files)
    except (OSError, EOFError, KeyError, TypeError, ValueError, zlib.error) as exc:
        raise ValueError("invalid Actions health snapshot") from exc
    if not -timedelta(minutes=5) <= age <= MAX_AGE:
        raise ValueError("stale Actions health snapshot")
    return files


def main():
    sys.path.insert(0, str(_CHECKOUT))
    sys.path.insert(0, str(_CHECKOUT / "src"))
    from publish_data_branch import REPOSITORY, ROOT, credential_findings
    from clawock.automation import dreaming_health
    from clawock.paths import sidecar_dir
    from clawock.workspace import without_host_paths_in_json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    root = parser.parse_args().root
    try:
        files = {
            name: (sidecar_dir(root) / Path(name).name).read_text(encoding="utf-8")
            for name in (HEARTBEATS, OUTCOMES)
        }
        status = root / BUILD
        if status.is_file():
            files[BUILD] = json.dumps(without_host_paths_in_json(
                json.loads(status.read_text(encoding="utf-8"))), ensure_ascii=False, indent=2)
        review = _CHECKOUT / dreaming_health.RECEIPT
        if review.is_file():
            files[dreaming_health.RECEIPT] = json.dumps(
                dreaming_health.validate(json.loads(review.read_text())), sort_keys=True)
        if credential_findings(files):
            raise ValueError("credential scan refused the health snapshot")
        value = encode(files, now=datetime.now(timezone.utc))
        subprocess.run(["gh", "variable", "set", VARIABLE, "--repo", REPOSITORY],
                       input=value, text=True, check=True, timeout=30,
                       capture_output=True, env={**os.environ, "GH_PROMPT_DISABLED": "1"})
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        print(f"✗ cron receipts: snapshot upload failed ({type(exc).__name__})")
        return 1
    print("✓ cron receipts: Actions health snapshot updated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
