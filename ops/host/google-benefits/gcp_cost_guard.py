#!/usr/bin/env python3
"""Read-only GCP cost guard (BigQuery billing export, budgets) and GCS backup dry-run estimator.

Cost guardrails:
  - Never creates buckets, jobs, or paid resources.
  - BigQuery queries always enforce `maximum_bytes_billed` (default 10 MiB, well
    under the 1 TiB/month free tier and 200 MiB/day project cap).
  - Prefers pure-Python GCP REST (no ~700 MB `gcloud`/`bq` SDK needed on tight VPS),
    with optional `bq` CLI fallback (`--backend bq`).
  - GCS backup estimator is strictly local dry-run: measures candidate directories
    against the 5 GiB US-region Standard Always Free tier and documents restore steps.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

DEFAULT_PROJECT = "clawock"
DEFAULT_BILLING_ACCOUNT = "016A15-562508-EC0FC6"
DEFAULT_LOCATION = "asia-east1"
DEFAULT_TABLE = "clawock.billing_export.gcp_billing_export_v1_016A15_562508_EC0FC6"
MAX_BYTES_BILLED = 10 * 1024 * 1024  # 10 MiB hard cap
GCS_US_FREE_TIER_BYTES = 5 * 1024 * 1024 * 1024  # 5 GiB (us-east1/us-west1/us-central1 only)


def _load_rest_helper():
    helper_path = Path(__file__).resolve().with_name("_gcp_rest.py")
    spec = importlib.util.spec_from_file_location("_gcp_rest", helper_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load GCP REST helper at {helper_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_REST = _load_rest_helper()


def _sdk_env() -> dict[str, str]:
    env = os.environ.copy()
    sdk_bin = str(Path.home() / "google-cloud-sdk" / "bin")
    if Path(sdk_bin).is_dir() and sdk_bin not in env.get("PATH", "").split(":"):
        env["PATH"] = f"{sdk_bin}:{env.get('PATH', '')}"
    return env


def _bq_bin() -> str:
    candidate = Path.home() / "google-cloud-sdk" / "bin" / "bq"
    return str(candidate) if candidate.is_file() else "bq"


def _has_bq_bin() -> bool:
    candidate = Path.home() / "google-cloud-sdk" / "bin" / "bq"
    return candidate.is_file() or shutil.which("bq") is not None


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


def build_credits_sql(table: str = DEFAULT_TABLE, days: int = 120, now: datetime | None = None) -> str:
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start_day = (now_utc - timedelta(days=days)).strftime("%Y-%m-%d")
    end_day = (now_utc + timedelta(days=1)).strftime("%Y-%m-%d")
    return (
        "SELECT invoice.month AS invoice_month, project.id AS project_id, "
        "service.description AS service, c.full_name AS credit_full_name, "
        "c.type AS credit_type, currency, "
        "ROUND(SUM(c.amount), 6) AS credit_offset, "
        "COUNT(*) AS rows_offset "
        f"FROM `{table}`, UNNEST(credits) AS c "
        f"WHERE _PARTITIONTIME >= TIMESTAMP('{start_day}') AND _PARTITIONTIME < TIMESTAMP('{end_day}') "
        "GROUP BY 1, 2, 3, 4, 5, 6 ORDER BY 1 DESC, 7 ASC LIMIT 50"
    )


def _parse_bq_rest_rows(response: dict) -> list[dict]:
    fields = [f["name"] for f in (response.get("schema") or {}).get("fields", [])]
    rows: list[dict] = []
    for raw_row in response.get("rows") or []:
        cells = raw_row.get("f") or []
        rows.append({fields[i]: cell.get("v") for i, cell in enumerate(cells) if i < len(fields)})
    return rows


def _run_bq_rest_sql(
    sql: str,
    *,
    project: str = DEFAULT_PROJECT,
    location: str = DEFAULT_LOCATION,
    dry_run: bool = True,
) -> dict:
    token = _REST.refresh_access_token()
    url = f"https://bigquery.googleapis.com/bigquery/v2/projects/{project}/queries"
    body = {
        "query": sql,
        "useLegacySql": False,
        "location": location,
        "maximumBytesBilled": str(MAX_BYTES_BILLED),
        "dryRun": bool(dry_run),
        "timeoutMs": 20000,
    }
    resp = _REST.rest_json("POST", url, token=token, quota_project=project, payload=body, timeout=30)
    processed = int(resp.get("totalBytesProcessed") or 0)
    if dry_run:
        return {
            "dry_run": True,
            "backend": "rest",
            "project": project,
            "max_bytes_billed": MAX_BYTES_BILLED,
            "total_bytes_processed": processed,
            "summary": f"Query validated via REST; estimated bytes processed: {processed}",
        }
    # jobs.query may time out with HTTP 200 while the job continues.
    # Never treat that result or the first page alone as a billing summary.
    if resp.get("jobComplete") is not True or resp.get("pageToken"):
        raise RuntimeError("incomplete BigQuery billing result")
    rows = _parse_bq_rest_rows(resp)
    if "totalRows" in resp and int(resp["totalRows"]) != len(rows):
        raise RuntimeError("incomplete BigQuery billing row count")
    return {
        "dry_run": False,
        "backend": "rest",
        "project": project,
        "max_bytes_billed": MAX_BYTES_BILLED,
        "total_bytes_processed": processed,
        "rows": rows,
        "row_count": len(rows),
    }


def _run_bq_cli_sql(
    sql: str,
    *,
    project: str = DEFAULT_PROJECT,
    location: str = DEFAULT_LOCATION,
    dry_run: bool = True,
) -> dict:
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
        return {
            "dry_run": True,
            "backend": "bq",
            "project": project,
            "max_bytes_billed": MAX_BYTES_BILLED,
            "summary": proc.stdout.strip(),
        }
    rows = json.loads(proc.stdout or "[]")
    return {
        "dry_run": False,
        "backend": "bq",
        "project": project,
        "rows": rows,
        "row_count": len(rows),
    }


def _select_backend(backend: str) -> str:
    if backend in ("rest", "bq"):
        return backend
    if backend != "auto":
        raise ValueError(f"unsupported backend: {backend!r}")
    try:
        _REST.find_adc_file()
        return "rest"
    except RuntimeError:
        if _has_bq_bin():
            return "bq"
        return "rest"


def run_cost_query(
    *,
    project: str = DEFAULT_PROJECT,
    location: str = DEFAULT_LOCATION,
    table: str = DEFAULT_TABLE,
    days: int = 30,
    dry_run: bool = True,
    backend: str = "auto",
) -> dict:
    sql = build_cost_sql(table=table, days=days)
    chosen = _select_backend(backend)
    runner = _run_bq_rest_sql if chosen == "rest" else _run_bq_cli_sql
    result = runner(sql, project=project, location=location, dry_run=dry_run)
    result["table"] = table
    return result


def run_credits_query(
    *,
    project: str = DEFAULT_PROJECT,
    location: str = DEFAULT_LOCATION,
    table: str = DEFAULT_TABLE,
    billing_account: str = DEFAULT_BILLING_ACCOUNT,
    days: int = 120,
    dry_run: bool = True,
    backend: str = "auto",
) -> dict:
    sql = build_credits_sql(table=table, days=days)
    chosen = _select_backend(backend)
    runner = _run_bq_rest_sql if chosen == "rest" else _run_bq_cli_sql
    result = runner(sql, project=project, location=location, dry_run=dry_run)
    result["table"] = table
    result["billing_account"] = billing_account
    result["credit_balance_note"] = (
        "Cloud Billing API does not expose remaining promotional credit balances; "
        "BigQuery export records consumed credit offsets only. Check exact remaining balance "
        f"and expiry in Cloud Console: https://console.cloud.google.com/billing/{billing_account}/credits"
    )
    return result


def list_budgets(
    *,
    billing_account: str = DEFAULT_BILLING_ACCOUNT,
    project: str = DEFAULT_PROJECT,
) -> dict:
    """List active Cloud Billing budgets for a billing account via REST (read-only)."""
    token = _REST.refresh_access_token()
    url = f"https://billingbudgets.googleapis.com/v1/billingAccounts/{billing_account}/budgets"
    resp = _REST.rest_json("GET", url, token=token, quota_project=project, timeout=20)
    budgets = []
    for item in resp.get("budgets") or []:
        flt = item.get("budgetFilter") or {}
        amt = (item.get("amount") or {}).get("specifiedAmount") or {}
        budgets.append(
            {
                "name": item.get("name"),
                "display_name": item.get("displayName"),
                "projects": flt.get("projects") or ["ALL_PROJECTS"],
                "credit_types_treatment": flt.get("creditTypesTreatment"),
                "calendar_period": flt.get("calendarPeriod"),
                "currency": amt.get("currencyCode"),
                "units": amt.get("units"),
                "thresholds": item.get("thresholdRules") or [],
            }
        )
    return {
        "billing_account": billing_account,
        "budget_count": len(budgets),
        "budgets": budgets,
    }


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
        "restore_plan": "offsite_backup.py restore --dest <empty-directory>",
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
    p_bq.add_argument("--backend", choices=("auto", "rest", "bq"), default="auto")
    p_bq.add_argument("--execute", action="store_true", help="Run query (default is --dry-run)")

    p_cr = sub.add_parser("credits-summary", help="Query BigQuery billing export credit offsets with 10 MiB scan cap")
    p_cr.add_argument("--project", default=DEFAULT_PROJECT)
    p_cr.add_argument("--location", default=DEFAULT_LOCATION)
    p_cr.add_argument("--table", default=DEFAULT_TABLE)
    p_cr.add_argument("--billing-account", default=DEFAULT_BILLING_ACCOUNT)
    p_cr.add_argument("--days", type=int, default=120)
    p_cr.add_argument("--backend", choices=("auto", "rest", "bq"), default="auto")
    p_cr.add_argument("--execute", action="store_true", help="Run query (default is --dry-run)")

    p_bg = sub.add_parser("budgets", help="List active Cloud Billing budgets via REST (read-only)")
    p_bg.add_argument("--billing-account", default=DEFAULT_BILLING_ACCOUNT)
    p_bg.add_argument("--project", default=DEFAULT_PROJECT)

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
            backend=args.backend,
        )
    elif args.cmd == "credits-summary":
        payload = run_credits_query(
            project=args.project,
            location=args.location,
            table=args.table,
            billing_account=args.billing_account,
            days=args.days,
            dry_run=not args.execute,
            backend=args.backend,
        )
    elif args.cmd == "budgets":
        payload = list_budgets(billing_account=args.billing_account, project=args.project)
    else:
        payload = estimate_gcs_backup(args.paths)
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(f"gcp_cost_guard: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
