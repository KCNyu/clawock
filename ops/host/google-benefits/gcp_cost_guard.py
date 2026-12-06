#!/usr/bin/env python3
"""Read-only GCP cost guard (BigQuery billing export) and GCS backup dry-run estimator.

Cost guardrails:
  - Never creates buckets, jobs, or paid resources.
  - BigQuery queries always enforce `maximum_bytes_billed` (default 10 MiB, well
    under the 1 TiB/month free tier and 200 MiB/day project cap).
  - GCS backup estimator is strictly local dry-run: measures candidate directories
    against the 5 GiB US-region Standard Always Free tier and documents restore steps.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

DEFAULT_PROJECT = "clawock"
DEFAULT_LOCATION = "asia-east1"
DEFAULT_TABLE = "clawock.billing_export.gcp_billing_export_v1_016A15_562508_EC0FC6"
MAX_BYTES_BILLED = 10 * 1024 * 1024  # 10 MiB hard cap
GCS_US_FREE_TIER_BYTES = 5 * 1024 * 1024 * 1024  # 5 GiB (us-east1/us-west1/us-central1 only)


def _sdk_env() -> dict[str, str]:
    env = os.environ.copy()
    sdk_bin = str(Path.home() / "google-cloud-sdk" / "bin")
    if Path(sdk_bin).is_dir() and sdk_bin not in env.get("PATH", "").split(":"):
        env["PATH"] = f"{sdk_bin}:{env.get('PATH', '')}"
    return env


def _bq_bin() -> str:
    candidate = Path.home() / "google-cloud-sdk" / "bin" / "bq"
    return str(candidate) if candidate.is_file() else "bq"


def build_cost_sql(table: str = DEFAULT_TABLE, days: int = 30, now: datetime | None = None) -> str:
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start_day = (now_utc - timedelta(days=days)).strftime("%Y-%m-%d")
    end_day = (now_utc + timedelta(days=1)).strftime("%Y-%m-%d")
    return (
        "SELECT service.description AS service, sku.description AS sku, currency, "
        "ROUND(SUM(cost), 4) AS gross_cost, "
        "ROUND(SUM(IFNULL((SELECT SUM(c.amount) FROM UNNEST(credits) c), 0)), 4) AS discounts, "
        "ROUND(SUM(cost) + SUM(IFNULL((SELECT SUM(c.amount) FROM UNNEST(credits) c), 0)), 4) AS net_cost "
        f"FROM `{table}` "
        f"WHERE _PARTITIONTIME >= TIMESTAMP('{start_day}') AND _PARTITIONTIME < TIMESTAMP('{end_day}') "
        "GROUP BY 1, 2, 3 ORDER BY net_cost DESC LIMIT 50"
    )


def run_cost_query(
    *,
    project: str = DEFAULT_PROJECT,
    location: str = DEFAULT_LOCATION,
    table: str = DEFAULT_TABLE,
    days: int = 30,
    dry_run: bool = True,
) -> dict:
    sql = build_cost_sql(table=table, days=days)
    cmd = [
        _bq_bin(),
        f"--project_id={project}",
        f"--location={location}",
        "query",
        "--use_legacy_sql=false",
        f"--maximum_bytes_billed={MAX_BYTES_BILLED}",
    ]
    if dry_run:
        cmd.append("--dry_run")
    else:
        cmd.append("--format=json")
    proc = subprocess.run(cmd, input=sql, capture_output=True, text=True, timeout=30, env=_sdk_env())
    if proc.returncode != 0:
        detail = (proc.stdout or "").strip() or (proc.stderr or "").strip()
        raise RuntimeError(f"bq query failed: {detail[:400]}")
    if dry_run:
        return {"dry_run": True, "project": project, "table": table, "max_bytes_billed": MAX_BYTES_BILLED, "summary": proc.stdout.strip()}
    rows = json.loads(proc.stdout or "[]")
    return {"dry_run": False, "project": project, "table": table, "rows": rows, "row_count": len(rows)}


def estimate_gcs_backup(paths: list[Path]) -> dict:
    """Measure local candidate paths against the 5 GiB US-region GCS Always Free tier."""
    entries = []
    total_bytes = 0
    for root in paths:
        size = 0
        file_count = 0
        if root.is_file():
            size = root.stat().st_size
            file_count = 1
        elif root.is_dir():
            for child in root.rglob("*"):
                if child.is_file() and not child.is_symlink():
                    try:
                        size += child.stat().st_size
                        file_count += 1
                    except OSError:
                        continue
        entries.append({"path": str(root), "exists": root.exists(), "files": file_count, "bytes": size})
        total_bytes += size
    within_us_free = total_bytes <= GCS_US_FREE_TIER_BYTES
    return {
        "dry_run": True,
        "bucket_created": False,
        "total_bytes": total_bytes,
        "total_mib": round(total_bytes / (1024 * 1024), 2),
        "us_free_tier_gib": 5.0,
        "fits_us_always_free": within_us_free,
        "eligible_regions": ["us-east1", "us-west1", "us-central1"],
        "asia_region_note": "asia-east1/asia-east2 have NO Always Free storage tier (billed from byte 0)",
        "restore_plan": "gcloud storage cp gs://<bucket>/<archive>.tar.gz.enc /tmp/ && decrypt && verify sha256",
        "entries": entries,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_bq = sub.add_parser("billing-summary", help="Query BigQuery billing export with 10 MiB scan cap")
    p_bq.add_argument("--project", default=DEFAULT_PROJECT)
    p_bq.add_argument("--location", default=DEFAULT_LOCATION)
    p_bq.add_argument("--table", default=DEFAULT_TABLE)
    p_bq.add_argument("--days", type=int, default=30)
    p_bq.add_argument("--execute", action="store_true", help="Run query (default is --dry-run)")

    p_gcs = sub.add_parser("gcs-backup-dry-run", help="Estimate backup size vs 5 GiB US free tier (no cloud writes)")
    p_gcs.add_argument("paths", nargs="+", type=Path)

    args = parser.parse_args(argv)
    if args.cmd == "billing-summary":
        payload = run_cost_query(
            project=args.project,
            location=args.location,
            table=args.table,
            days=args.days,
            dry_run=not args.execute,
        )
    else:
        payload = estimate_gcs_backup(args.paths)
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
