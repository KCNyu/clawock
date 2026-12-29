#!/usr/bin/env python3
"""Inventory and optionally archive old unreferenced scorecard/proposal inputs."""
import argparse
from collections import defaultdict
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from zoneinfo import ZoneInfo

BUCKETS = {"scorecard-inputs": "jsonl", "proposal-inputs": "json"}
REFERENCE = re.compile(rb'(?:^|/)\b(scorecard-inputs/[a-f0-9]{64}\.jsonl|'
                       rb'proposal-inputs/[a-f0-9]{64}\.json)\b', re.MULTILINE)
REFERENCE_DIRS = ("memory", "assets/data", "tmp", "reports")
TEXT_SUFFIXES = {".json", ".jsonl", ".md", ".txt"}


def reference_paths(root):
    for directory in REFERENCE_DIRS:
        base = root / directory
        if not base.exists():
            continue
        for path in base.rglob("*"):
            relative = path.relative_to(root)
            if (path.suffix in TEXT_SUFFIXES and not set(relative.parts) & BUCKETS.keys()
                    and not path.is_symlink() and path.is_file()):
                yield relative


def inventory(roots, cutoff):
    references = defaultdict(list)
    for name, root in roots.items():
        for relative in reference_paths(root):
            payload = (root / relative).read_bytes()
            for ref in set(REFERENCE.findall(payload)):
                references[f'memory/{ref.decode()}'].append(f"{name}/{relative}")

    files = []
    for name, root in roots.items():
        for bucket, suffix in BUCKETS.items():
            bucket_dir = root / "memory" / bucket
            if not bucket_dir.exists():
                continue
            for path in sorted(bucket_dir.glob("*")):
                relative = path.relative_to(root).as_posix()
                stat = path.lstat()
                pins = sorted(references[relative])
                action = "archive_candidate"
                if path.is_symlink() or not path.is_file() or not re.fullmatch(rf'[a-f0-9]{{64}}\.{suffix}', path.name):
                    action = "unrecognized_keep"
                elif stat.st_mtime >= cutoff.timestamp():
                    action = "recent_keep"
                elif pins:
                    action = "referenced_keep"
                files.append({"root": name, "path": relative, "bytes": stat.st_size,
                              "mtime_ns": stat.st_mtime_ns, "action": action, "references": pins})
    return {"cutoff": cutoff.isoformat(), "files": files}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _unique_archive_stem(archive_dir: Path, date_tag: str) -> str:
    base = f"snapshot-cold-{date_tag}"
    if not any((archive_dir / f"{base}{ext}").exists() for ext in (".tar.zst", ".tar.gz", ".manifest.json")):
        return base
    idx = 2
    while True:
        cand = f"{base}-{idx}"
        if not any((archive_dir / f"{cand}{ext}").exists() for ext in (".tar.zst", ".tar.gz", ".manifest.json")):
            return cand
        idx += 1


def archive_candidates(
    roots: dict[str, Path],
    report: dict,
    archive_dir: Path,
    *,
    apply: bool = False,
    now: datetime | None = None,
) -> dict:
    """Archive verified unreferenced ``archive_candidate`` files before unlinking.

    Dry-run unless ``apply=True``. Never touches ``recent_keep``,
    ``referenced_keep``, or ``unrecognized_keep``. Verifies archive integrity
    and writes a SHA-256 manifest before unlinking any source file.
    """
    cands = [f for f in report["files"] if f["action"] == "archive_candidate"]
    now = now or datetime.now(ZoneInfo("Asia/Hong_Kong"))
    date_tag = now.strftime("%Y-%m-%d")
    use_zstd = bool(shutil.which("zstd") and shutil.which("tar"))
    ext = ".tar.zst" if use_zstd else ".tar.gz"

    if not cands:
        return {
            "applied": False,
            "candidate_count": 0,
            "candidate_bytes": 0,
            "archive_path": None,
            "manifest_path": None,
            "removed_count": 0,
            "removed_bytes": 0,
        }

    total_bytes = sum(int(c["bytes"]) for c in cands)
    if not apply:
        return {
            "applied": False,
            "candidate_count": len(cands),
            "candidate_bytes": total_bytes,
            "archive_path": str(archive_dir / f"snapshot-cold-{date_tag}{ext}"),
            "manifest_path": str(archive_dir / f"snapshot-cold-{date_tag}.manifest.json"),
            "removed_count": 0,
            "removed_bytes": 0,
        }

    archive_dir.mkdir(parents=True, exist_ok=True)
    stem = _unique_archive_stem(archive_dir, date_tag)
    archive_path = archive_dir / f"{stem}{ext}"
    manifest_path = archive_dir / f"{stem}.manifest.json"

    entries = []
    # Stage entries directly into the archive using arcname "<root>/<relative>"
    # so checkout and runtime files never collide.
    tar_path = archive_dir / f".{stem}.tar" if use_zstd else archive_path
    mode = "w" if use_zstd else "w:gz"
    try:
        with tarfile.open(tar_path, mode) as tf:
            for item in cands:
                src = roots[item["root"]] / item["path"]
                if src.is_symlink() or not src.is_file():
                    raise RuntimeError(f"refusing non-regular candidate: {src}")
                digest = _sha256_file(src)
                arcname = f"{item['root']}/{item['path']}"
                tf.add(src, arcname=arcname, recursive=False)
                entries.append({
                    "root": item["root"],
                    "path": item["path"],
                    "arcname": arcname,
                    "bytes": item["bytes"],
                    "sha256": digest,
                })
        if use_zstd:
            subprocess.run(["zstd", "-3", "-T1", "-q", "-f", str(tar_path), "-o", str(archive_path)], check=True)
            tar_path.unlink()
            subprocess.run(["zstd", "-t", "-q", str(archive_path)], check=True)
            listed = subprocess.run(["tar", "--zstd", "-tf", str(archive_path)],
                                    check=True, capture_output=True, text=True).stdout.splitlines()
            if len(listed) != len(entries):
                raise RuntimeError(f"archive entry count mismatch: {len(listed)} != {len(entries)}")
        else:
            with tarfile.open(archive_path, "r:gz") as tf:
                names = tf.getnames()
                if len(names) != len(entries):
                    raise RuntimeError(f"archive entry count mismatch: {len(names)} != {len(entries)}")
    except Exception:
        if tar_path.exists():
            tar_path.unlink(missing_ok=True)
        if archive_path.exists():
            archive_path.unlink(missing_ok=True)
        raise

    archive_sha256 = _sha256_file(archive_path)
    restore_cmd = (f"tar --zstd -xf {archive_path} -C <dest>"
                   if use_zstd else f"tar -xzf {archive_path} -C <dest>")
    manifest = {
        "created_at": now.isoformat(),
        "cutoff": report["cutoff"],
        "archive": archive_path.name,
        "archive_bytes": archive_path.stat().st_size,
        "archive_sha256": archive_sha256,
        "restore_command": restore_cmd,
        "files": entries,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    removed_count = 0
    removed_bytes = 0
    for item in entries:
        src = roots[item["root"]] / item["path"]
        src.unlink()
        removed_count += 1
        removed_bytes += int(item["bytes"])

    return {
        "applied": True,
        "candidate_count": len(entries),
        "candidate_bytes": total_bytes,
        "archive_path": str(archive_path),
        "archive_bytes": archive_path.stat().st_size,
        "archive_sha256": archive_sha256,
        "manifest_path": str(manifest_path),
        "removed_count": removed_count,
        "removed_bytes": removed_bytes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--keep-days", type=int, default=30,
                        help="Minimum age in days before unreferenced inputs become archive candidates")
    parser.add_argument("--archive-dir", type=Path, default=None,
                        help="Directory for compressed cold archives and SHA-256 manifests")
    parser.add_argument("--apply", action="store_true",
                        help="Archive and remove unreferenced candidates (requires --archive-dir)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Preview archive plan without writing or deleting")
    args = parser.parse_args()
    if args.keep_days < 0:
        raise SystemExit("--keep-days must be >= 0")
    if args.apply and args.archive_dir is None:
        raise SystemExit("--apply requires --archive-dir")

    roots = {"checkout": args.checkout.resolve(strict=True)}
    runtime = args.runtime.resolve(strict=True)
    if runtime != roots["checkout"]:
        roots["runtime"] = runtime
    now = datetime.now(ZoneInfo("Asia/Hong_Kong"))
    cutoff = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=args.keep_days)
    report = inventory(roots, cutoff)
    if args.archive_dir is not None:
        report["archive"] = archive_candidates(
            roots, report, args.archive_dir,
            apply=(args.apply and not args.dry_run),
            now=now,
        )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
