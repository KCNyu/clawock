"""Counts-only health evidence for the host's 03:20 HKT dreaming review."""
from datetime import date, time, timedelta

RECEIPT = "logs/dreaming_review_health.json"
REQUIRED_COUNTS = {"ranking_pending", "narrative_pending", "oldest_pending_days",
                   "approved", "rejected", "failed_stages"}
COUNTS = REQUIRED_COUNTS | {"expired_pending_approvals"}
STATUSES = {"ok", "failed", "paused"}


def validate(document):
    if not isinstance(document, dict) or len(document) > 8:
        raise ValueError("invalid dreaming review history")
    for day, row in document.items():
        if date.fromisoformat(day).isoformat() != day or not isinstance(row, dict):
            raise ValueError("invalid dreaming review date")
        if (not REQUIRED_COUNTS | {"status"} <= row.keys() <= COUNTS | {"status"}
                or row["status"] not in STATUSES):
            raise ValueError("invalid dreaming review fields")
        if any(type(row[key]) is not int or row[key] < 0 for key in row.keys() & COUNTS):
            raise ValueError("invalid dreaming review counts")
        if (row["status"] == "failed") != (row["failed_stages"] > 0):
            raise ValueError("inconsistent dreaming review status")
    return document


def judge(document, *, day, now):
    days = [day - timedelta(days=offset) for offset in range(7)]
    week = [document[d.isoformat()] for d in days if d.isoformat() in document]
    row = document.get(day.isoformat())
    oldest_receipt = min(document, default=day.isoformat())
    missing = [d.isoformat() for d in days[1:]
               if oldest_receipt <= d.isoformat() and d.isoformat() not in document]
    result = {"failed_runs_7d": sum(r["status"] == "failed" for r in week),
              "missing_days_7d": missing}
    approved = sum(r["approved"] for r in week)
    decided = approved + sum(r["rejected"] for r in week)
    result["approval_rate_7d"] = round(approved / decided, 3) if decided else None
    if now.date() == day and now.time() < time(6):
        return {**result, "state": "idle", "detail": "03:20 review window open until 06:00 HKT"}
    if row is None:
        return {**result, "state": "failed", "detail": "03:20 host review receipt missing"}
    pending = row["ranking_pending"] + row["narrative_pending"]
    age = row["oldest_pending_days"]
    detail = (f"{row['status']}, pending={pending} (ranking={row['ranking_pending']}, "
              f"narrative={row['narrative_pending']}), oldest={age}d, "
              f"failed runs (7d)={result['failed_runs_7d']}, "
              f"approval rate (7d)={result['approval_rate_7d']}")
    expired = row.get("expired_pending_approvals")
    if expired is not None:
        detail += f", expired pending approvals={expired}"
    if missing:
        detail += ", prior receipts missing: " + ", ".join(missing)
    status = row["status"]
    state = ("failed" if status == "failed"
             else "degraded" if status == "paused" or age >= 7 or expired or missing else "ok")
    return {**result, **row, "state": state, "detail": detail}
