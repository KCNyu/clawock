"""Tests for ops/host/snapshot_retention_report.py inventory and cold archiving."""
from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tarfile
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "kcnyu_snapshot_retention_report", ROOT / "ops" / "host" / "snapshot_retention_report.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


sr = _load()


def _make_hex(ch: str) -> str:
    return ch * 64


def test_archive_candidates_only_archives_old_unreferenced_files(tmp_path):
    rt = tmp_path / "runtime"
    sc = rt / "memory" / "scorecard-inputs"
    sc.mkdir(parents=True)
    (rt / "memory" / "proposal-inputs").mkdir(parents=True)

    old_unref = sc / f"{_make_hex('a')}.jsonl"
    old_ref = sc / f"{_make_hex('b')}.jsonl"
    recent_unref = sc / f"{_make_hex('c')}.jsonl"
    unrecognized = sc / "notes.txt"

    old_unref.write_text('{"row":1}\n')
    old_ref.write_text('{"row":2}\n')
    recent_unref.write_text('{"row":3}\n')
    unrecognized.write_text("keep")

    # Reference old_ref from a memory ledger file
    (rt / "memory" / "receipt.json").write_text(
        json.dumps({"ref": f"memory/scorecard-inputs/{old_ref.name}"})
    )

    now = datetime(2026, 12, 29, 12, 0, tzinfo=ZoneInfo("Asia/Hong_Kong"))
    cutoff = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=30)
    old_ts = (cutoff - timedelta(days=5)).timestamp()
    recent_ts = (cutoff + timedelta(days=5)).timestamp()
    for p in (old_unref, old_ref, unrecognized):
        os.utime(p, (old_ts, old_ts))
    os.utime(recent_unref, (recent_ts, recent_ts))

    roots = {"runtime": rt}
    report = sr.inventory(roots, cutoff)
    actions = {Path(f["path"]).name: f["action"] for f in report["files"]}
    assert actions == {
        old_unref.name: "archive_candidate",
        old_ref.name: "referenced_keep",
        recent_unref.name: "recent_keep",
        "notes.txt": "unrecognized_keep",
    }

    archive_dir = tmp_path / "cold"
    # Dry run leaves everything in place
    dry = sr.archive_candidates(roots, report, archive_dir, apply=False, now=now)
    assert dry["applied"] is False and dry["candidate_count"] == 1
    assert old_unref.exists() and not archive_dir.exists()

    # Apply archives, verifies, writes manifest, and removes ONLY old_unref
    applied = sr.archive_candidates(roots, report, archive_dir, apply=True, now=now)
    assert applied["applied"] is True
    assert applied["removed_count"] == 1
    assert not old_unref.exists()
    assert old_ref.exists() and recent_unref.exists() and unrecognized.exists()

    arch_path = Path(applied["archive_path"])
    manifest = json.loads(Path(applied["manifest_path"]).read_text())
    assert arch_path.is_file()
    assert len(manifest["files"]) == 1
    assert manifest["files"][0]["sha256"] == hashlib.sha256(b'{"row":1}\n').hexdigest()

    # Extract and verify archived bytes match original
    extract_dir = tmp_path / "restore"
    extract_dir.mkdir()
    if arch_path.suffix == ".zst":
        subprocess.run(["tar", "--zstd", "-xf", str(arch_path), "-C", str(extract_dir)], check=True)
    else:
        with tarfile.open(arch_path, "r:gz") as tf:
            tf.extractall(extract_dir)
    restored = extract_dir / "runtime" / "memory" / "scorecard-inputs" / old_unref.name
    assert restored.read_text() == '{"row":1}\n'
