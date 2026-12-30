#!/usr/bin/env python3
"""Weekly Search Console pull — turn "are we getting indexed yet" into a number.

Search Analytics measures impressions. URL Inspection samples index status.
Sitemaps reports processing state and the last download time when available.

Credentials: a Search Console service account with read access to the property.
`--credentials` or `CLAWOCK_GSC_CREDENTIALS`; nothing is read from the repo.
Runs read-only — this cannot change anything on the property.

Usage:
    crawl_visibility.py                      # legacy + final windows and coverage
    crawl_visibility.py --compare-through 2027-01-02 --compare-days 7
    crawl_visibility.py --days 28
    crawl_visibility.py --json               # machine-readable, for a gate later
    crawl_visibility.py --snapshot PATH      # also merge this run into a history

`--snapshot` is the difference between a reading and a record. Without it every
number here lives in one run log, and GitHub keeps those 90 days: three months
later the same question is a fresh pull with nothing to compare it against, and
"曝光有没有动" gets answered from memory instead of from a series.

The legacy request subtracts --days from today and includes both endpoints.
Keep it for comparison. The exact length window ends at the last returned
final date. Historical 7/28-day series retain their extra one-day lag.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# Bootstrap before importing the package, the way every other ops entry point
# does. Without it the import resolves only when the caller happens to supply
# PYTHONPATH — which is exactly how the first cron line for this script failed
# with ModuleNotFoundError under a bare `python3`.
_CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_CHECKOUT))
sys.path.insert(0, str(_CHECKOUT / "src"))

SITE = os.environ.get("CLAWOCK_SITE_URL", "https://kcnyu.github.io/clawock/")
SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]
API = "https://searchconsole.googleapis.com"

# Inspect canonical Pages URLs. The API has no property-wide coverage report.
PROBES = ("", "briefs.html", "faq.html", "claude-code-stock-analysis.html",
          "ai-decision-audit.html")

# Fixed history windows, in days. See the module docstring: these are not
# preferences, they are what makes two snapshots comparable.
SNAPSHOT_WINDOWS = (7, 28)
# Two years of weekly snapshots. The cap exists because the file is committed on
# every run forever; it is not a claim that a longer series is uninteresting.
SNAPSHOT_CAP = 104

#: The one-line version, for the dashboard's data-health row.
#:
#: It exists because the history and the reader want different objects: the file
#: above is an archive that only grows, and the dashboard needs today's answer in
#: a payload that is rebuilt every 20 minutes. `build_dashboard` embeds this one,
#: so the panel never fetches it — the same reason `cron-heartbeats.json` is
#: published without a browser reader.
SUMMARY_NAME = "crawl_visibility_summary.json"


def _project_sitemap(report: dict) -> dict:
    target = urllib.parse.urljoin(report["site"], "sitemap.xml")
    return next((item for item in report.get("sitemaps") or []
                 if item.get("path") and
                 urllib.parse.urljoin(report["site"], item["path"]) == target), {})


def _sitemap_status(item: dict) -> str:
    if not item:
        return "not_returned"
    if item.get("lastDownloaded"):
        return "downloaded"
    return "pending" if item.get("isPending") else "no_download_time"


def summary(payload: dict) -> dict:
    """Latest reading only, in the shape a single line needs."""
    snapshots = payload.get("snapshots") or []
    latest = snapshots[-1] if snapshots else None
    if not latest:
        return {"available": False}
    week = (latest.get("windows") or {}).get(str(SNAPSHOT_WINDOWS[0])) or {}
    month = (latest.get("windows") or {}).get(str(SNAPSHOT_WINDOWS[-1])) or {}
    queries = latest.get("queries") or {}
    sitemap = latest.get("sitemap") or {}
    return {
        "available": True,
        "as_of": latest.get("as_of"),
        "window_days": SNAPSHOT_WINDOWS[0],
        "impressions": week.get("impressions"),
        "clicks": week.get("clicks"),
        "impressions_28d": month.get("impressions"),
        "position": week.get("position"),
        "pages_with_impressions": latest.get("pages_with_impressions"),
        # The denominator of the line above: URLs the site publishes. Measured,
        # not typed into the card — a literal 107 fell 14 behind in 18 days
        # (#2221). Absent on readings taken before it was measured.
        "url_count": latest.get("published_urls"),
        "queries_reported": queries.get("reported"),
        "top_query": ((queries.get("top") or [{}])[0].get("query")),
        "captured_at": latest.get("captured_at"),
        "windows": latest.get("windows"),
        "legacy_window": latest.get("legacy_window"),
        "final_window": latest.get("final_window"),
        "sitemap_status": _sitemap_status(sitemap),
        "sitemap_pending": sitemap.get("isPending"),
        "sitemap_fetched": sitemap.get("lastDownloaded"),
        # How many readings are on file, so a reader can tell "flat" from
        # "measured once".
        "readings": len(snapshots),
    }
TOP_QUERIES = 15


def _daily_rows(token: str, start: datetime.date, end: datetime.date) -> list[dict]:
    """The per-day series, ascending. The windows below are summed from this."""
    quoted = urllib.parse.quote(SITE, safe="")
    response = _call(f"{API}/webmasters/v3/sites/{quoted}/searchAnalytics/query",
                     token, {"startDate": str(start), "endDate": str(end),
                             "dimensions": ["date"], "dataState": "final", "rowLimit": 25000})
    rows = []
    for row in response.get("rows") or []:
        day = (row.get("keys") or [None])[0]
        if not day:
            continue
        rows.append({"date": str(day),
                     "impressions": row.get("impressions", 0),
                     "clicks": row.get("clicks", 0),
                     "position": row.get("position")})
    return sorted(rows, key=lambda row: row["date"])


#: GSC completes a day's data a day or two behind the wall clock. A window that
#: ends on the last complete day rather than on `today` is what makes the same
#: week read the same number on Monday and on Thursday — and, because the
#: boundary is a fixed offset, neither run needs to know when the other ran.
def _complete_through(daily: list[dict], lag_days: int = 2) -> datetime.date | None:
    """The last day covered by a complete `lag_days`-old window, or None.

    None is the honest answer for an empty series: a history entry claiming a
    7-day window it could not fill would be read later as a week of zero
    visibility, which is the one reading this file exists to distinguish from
    "not measured".
    """
    if not daily:
        return None
    return datetime.date.fromisoformat(daily[-1]["date"]) - datetime.timedelta(days=lag_days - 1)


def _window_stats(daily: list[dict], through: datetime.date, days: int) -> dict:
    end = through
    start = through - datetime.timedelta(days=days - 1)
    rows = [row for row in daily
            if start <= datetime.date.fromisoformat(row["date"]) <= end]
    observed = len({row["date"] for row in rows})
    impressions = sum(row["impressions"] for row in rows)
    # Impression-weighted, the same basis the API reports for a whole window.
    # An unweighted mean over days would let a 1-impression day move the average
    # as much as a 20-impression one, which is how a position "improves" while
    # the page gets less visible.
    weighted = sum((row["position"] or 0) * row["impressions"] for row in rows)
    return {
        "start": str(start),
        "end": str(end),
        "days": days,
        # False when GSC had not filled in the tail yet. A reading, not a fail —
        # but a caller comparing windows must be able to see it.
        "complete": len(rows) == observed == days,
        "days_with_data": observed,
        "impressions": impressions,
        "clicks": sum(row["clicks"] for row in rows),
        "position": round(weighted / impressions, 2) if impressions else None,
    }


def _top_queries(token: str, start: datetime.date, end: datetime.date) -> dict:
    """Only disclosed queries. Empty results do not rule out anonymous impressions."""
    quoted = urllib.parse.quote(SITE, safe="")
    response = _call(f"{API}/webmasters/v3/sites/{quoted}/searchAnalytics/query",
                     token, {"startDate": str(start), "endDate": str(end),
                             "dimensions": ["query"], "rowLimit": 100})
    rows = response.get("rows") or []
    ranked = sorted(rows, key=lambda row: row.get("impressions", 0), reverse=True)
    return {
        "reported": len(rows),
        "top": [{"query": (row.get("keys") or [""])[0],
                 "impressions": row.get("impressions", 0),
                 "clicks": row.get("clicks", 0),
                 "position": round(row["position"], 2) if row.get("position") else None}
                for row in ranked[:TOP_QUERIES]],
    }


def snapshot(report: dict, previous: dict | None = None,
             now: datetime.datetime | None = None) -> tuple[dict, dict]:
    """Merge this reading into the committed history. Returns (payload, stats).

    Keyed on the window's end date rather than on the run's timestamp: two runs
    that measure the same week are the same measurement, and the Actions
    schedule drifts by hours (measured 10-160 minutes in this repository), so a
    key built from when the run happened would store the same week twice and
    show a flat line as change.
    """
    now = now or report.get("captured_at") or datetime.datetime.now(datetime.timezone.utc)
    windows = {str(days): _window_stats(report["daily"], report["through"], days)
               for days in SNAPSHOT_WINDOWS}
    sitemap = _project_sitemap(report)
    entry = {
        "as_of": str(report["through"]),
        "captured_at": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "windows": windows,
        "queries": report.get("queries") or {"reported": 0, "top": []},
        "legacy_window": {**report["window"], "impressions": report["impressions"],
                          "clicks": report["clicks"], "position": report.get("position")},
        "final_window": report.get("final_window"),
        "pages_with_impressions": report["pages_with_impressions"],
        "published_urls": report.get("published_urls"),
        "sitemap": sitemap,
        "sitemap_status": _sitemap_status(sitemap),
        "coverage": report["coverage"],
        # Fourteen days, not the query window: enough to see the shape of a
        # spike's rise and fall between two weekly readings.
        "daily": report["daily"][-14:],
    }
    history = list((previous or {}).get("snapshots") or [])
    history = [item for item in history if item.get("as_of") != entry["as_of"]]
    history.append(entry)
    history = sorted(history, key=lambda item: item["as_of"])[-SNAPSHOT_CAP:]
    payload = {
        "generated_at": entry["captured_at"],
        "site": report["site"],
        "note": ("Search dates are inclusive Pacific dates. Check complete and bounds "
                 "before comparing overlapping readings. captured_at is UTC."),
        "snapshots": history,
    }
    added = 1 if len(history) != len((previous or {}).get("snapshots") or []) else 0
    return payload, {"days": len(history), "added": added,
                     "as_of": entry["as_of"], "replaced": 0 if added else len(history) > 0}



def _default_credentials() -> str:
    """Where this host keeps the Search Console key, without naming a runtime.

    Spelled through the adapter rather than as a literal `/root/.openclaw/...`:
    that literal is exactly what `test_runtime_coupling_ratchet` counts, and it
    caught this file on its first run. The credential lives beside the runtime
    state because that is where the operator put it, not because the package may
    assume so — `CLAWOCK_GSC_CREDENTIALS` overrides, and a foreign host that has
    neither gets the loud error below.
    """
    from clawock.providers.openclaw import runtime_paths

    return str(runtime_paths().home / "credentials" / "gsc-sa.json")


def _token(credentials_path: str) -> str:
    from google.oauth2 import service_account
    import google.auth.transport.requests as gtr

    creds = service_account.Credentials.from_service_account_file(
        credentials_path, scopes=SCOPES)
    creds.refresh(gtr.Request())
    return creds.token


def published_url_count(sitemap_xml: str) -> int:
    """How many URLs the site publishes: the `<loc>` entries of its sitemap."""
    return len(re.findall(r"<loc>\s*[^<\s]", sitemap_xml))


def _published_urls() -> int | None:
    try:
        with urllib.request.urlopen(SITE + "sitemap.xml", timeout=45) as response:
            return published_url_count(response.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


def _call(url: str, token: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        url, data=data, method="POST" if data else "GET",
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=45) as response:
        return json.load(response)


def compare_windows(token: str, end: datetime.date, days: int) -> list[str]:
    """Read two fixed final windows without moving the weekly snapshot cutoff."""
    start = end - datetime.timedelta(days=2 * days - 1)
    daily = _daily_rows(token, start, end)
    periods = [_window_stats(daily, last, days)
               for last in (end - datetime.timedelta(days=days), end)]
    if not all(period["complete"] for period in periods):
        raise ValueError(f"Missing final daily rows for {start} through {end}, retry later")
    lines = []
    quoted = urllib.parse.quote(SITE, safe="")
    for period in periods:
        lines.append(_window_line("final PT", period))
        for dimension in ("page", "query"):
            response = _call(f"{API}/webmasters/v3/sites/{quoted}/searchAnalytics/query",
                             token, {"startDate": period["start"], "endDate": period["end"],
                                     "dataState": "final", "dimensions": [dimension],
                                     "rowLimit": 100})
            lines.append(f"  {dimension} (up to 100 disclosed rows):")
            for row in response.get("rows") or []:
                lines.append(f"    {row['keys'][0]!r}: {row['impressions']} impressions, "
                             f"{row['clicks']} clicks")
    return lines


def collect(token: str, days: int) -> dict:
    quoted = urllib.parse.quote(SITE, safe="")
    end = datetime.date.today()
    start = end - datetime.timedelta(days=days)

    totals = _call(f"{API}/webmasters/v3/sites/{quoted}/searchAnalytics/query",
                   token, {"startDate": str(start), "endDate": str(end)})
    rows = totals.get("rows") or [{}]
    pages = _call(f"{API}/webmasters/v3/sites/{quoted}/searchAnalytics/query",
                  token, {"startDate": str(start), "endDate": str(end),
                          "dimensions": ["page"], "rowLimit": 100})

    # Fetched wide enough to fill the widest history window no matter where the
    # server's clock sits inside the UTC day, then bounded below by the lag that
    # makes the last complete day knowable.
    span = max(max(SNAPSHOT_WINDOWS), days)
    probe = _daily_rows(token, end - datetime.timedelta(days=span + 4), end)
    through = _complete_through(probe)
    if not through:
        raise ValueError("No final Search Analytics dates available for a snapshot")
    final_day = datetime.date.fromisoformat(probe[-1]["date"])
    day_start = through - datetime.timedelta(days=max(SNAPSHOT_WINDOWS) - 1)
    daily = [row for row in probe if str(day_start) <= row["date"] <= str(through)]

    sitemaps = []
    for entry in _call(f"{API}/webmasters/v3/sites/{quoted}/sitemaps",
                       token).get("sitemap") or []:
        sitemaps.append({
            "path": entry.get("path"),
            "lastSubmitted": entry.get("lastSubmitted"),
            "lastDownloaded": entry.get("lastDownloaded"),
            "isPending": entry.get("isPending"),
            "errors": entry.get("errors"),
        })

    coverage = {}
    for probe_url in PROBES:
        url = SITE + probe_url
        try:
            result = _call(f"{API}/v1/urlInspection/index:inspect", token,
                           {"inspectionUrl": url, "siteUrl": SITE})
            status = (result.get("inspectionResult") or {}).get(
                "indexStatusResult") or {}
            coverage[probe_url or "/"] = {
                "verdict": status.get("verdict"),
                "coverageState": status.get("coverageState"),
                "lastCrawlTime": status.get("lastCrawlTime"),
            }
        except urllib.error.HTTPError as error:
            coverage[probe_url or "/"] = {"error": f"{error.code}"}

    report = {
        "site": SITE,
        "window": {"start": str(start), "end": str(end), "days": days,
                   "inclusive_days": (end - start).days + 1},
        "captured_at": datetime.datetime.now(datetime.timezone.utc),
        "final_window": _window_stats(probe, final_day, days),
        "through": through,
        "daily": daily,
        "queries": _top_queries(token, day_start, through),
        "impressions": rows[0].get("impressions", 0),
        "clicks": rows[0].get("clicks", 0),
        "position": rows[0].get("position"),
        "pages_with_impressions": len(pages.get("rows") or []),
        "published_urls": _published_urls(),
        "sitemaps": sitemaps,
        "coverage": coverage,
    }
    report["sitemap_status"] = _sitemap_status(_project_sitemap(report))
    return report


def _window_line(label: str, stats: dict) -> str:
    flag = "" if stats.get("complete") else f"  ⚠ {stats['days_with_data']}/{stats['days']} days"
    position = stats.get("position")
    return (f"  {label:5}  impressions {stats['impressions']:.0f} · "
            f"clicks {stats['clicks']:.0f} · "
            f"position {position if position is not None else '—'}"
            f"  ({stats['start']} → {stats['end']}){flag}")


def history_lines(payload: dict, limit: int = 5) -> list[str]:
    """The last few readings side by side — the thing a run log cannot give."""
    snapshots = (payload or {}).get("snapshots") or []
    if not snapshots:
        return []
    lines = ["", f"History — {len(snapshots)} weekly snapshot(s) on file"]
    lines.append(f"  {'as of':12} {'7d imp':>7} {'7d clk':>7} {'28d imp':>8} "
                 f"{'pages':>6}  queries")
    for entry in snapshots[-limit:]:
        week = (entry.get("windows") or {}).get(str(SNAPSHOT_WINDOWS[0])) or {}
        month = (entry.get("windows") or {}).get(str(SNAPSHOT_WINDOWS[-1])) or {}
        queries = (entry.get("queries") or {}).get("reported", 0)
        lines.append(f"  {entry.get('as_of','?'):12} {week.get('impressions',0):>7.0f} "
                     f"{week.get('clicks',0):>7.0f} {month.get('impressions',0):>8.0f} "
                     f"{entry.get('pages_with_impressions',0):>6}  {queries}")
    return lines


def render(report: dict, payload: dict | None = None) -> str:
    window = report["window"]
    lines = [f"Search Console — {report['site']} · captured {report.get('captured_at', '—')}",
             f"Legacy request (inclusive PT): {window['start']} → {window['end']}",
             f"  impressions {report['impressions']:.0f} · clicks {report['clicks']:.0f}"
             f" · pages with any impression {report['pages_with_impressions']}"]
    if report.get("final_window"):
        lines.append(_window_line(f"final {window['days']}d PT", report["final_window"]))
    for days in SNAPSHOT_WINDOWS:
        if report.get("daily"):
            lines.append(_window_line(f"{days}d", _window_stats(
                report["daily"], report["through"], days)))
    queries = report.get("queries") or {}
    lines.append(f"  queries reported {queries.get('reported', 0)}"
                 f" (top: {', '.join(repr(q['query']) for q in queries.get('top', [])[:3]) or '—'})")
    sitemap = _project_sitemap(report)
    lines.append(f"  sitemap.xml: {_sitemap_status(sitemap)} · submitted "
                 f"{sitemap.get('lastSubmitted') or '—'} · lastDownloaded "
                 f"{sitemap.get('lastDownloaded') or '—'} · isPending {sitemap.get('isPending')}")
    if report["coverage"]:
        lines.append("\nPage coverage")
    for page, status in report["coverage"].items():
        lines.append(f"  {page:16} {status.get('coverageState') or status.get('error')}"
                     f"  last crawl {status.get('lastCrawlTime') or '—'}")
    lines.extend(report.get("comparison", []))
    lines.extend(history_lines(payload or {}))
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="crawl_visibility")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--credentials", default=os.environ.get(
        "CLAWOCK_GSC_CREDENTIALS") or _default_credentials())
    parser.add_argument("--compare-through", type=datetime.date.fromisoformat,
                        help="also compare two adjacent final windows ending on this PT date")
    parser.add_argument("--compare-days", type=int, choices=SNAPSHOT_WINDOWS, default=7)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--snapshot", type=Path, default=None, metavar="PATH",
                        help="merge this run into a committed history at PATH")
    parser.add_argument("--print", dest="dry_run", action="store_true",
                        help="report what --snapshot would write, write nothing")
    args = parser.parse_args(argv)

    if args.days < 1:
        parser.error("--days must be positive")
    if not os.path.exists(args.credentials):
        # Loud rather than silent: a visibility check that cannot see is not a
        # clean bill of health, and this runs unattended from cron.
        print(f"ERROR: no Search Console credentials at {args.credentials}",
              file=sys.stderr)
        return 2
    try:
        token = _token(args.credentials)
        report = collect(token, args.days)
        if args.compare_through:
            report["comparison"] = compare_windows(token, args.compare_through, args.compare_days)
    except Exception as error:  # network, auth, quota
        print(f"ERROR: Search Console query failed: {error}", file=sys.stderr)
        return 2

    payload = None
    if args.snapshot is not None and not args.dry_run:
        previous = {}
        if args.snapshot.exists():
            try:
                previous = json.loads(args.snapshot.read_text(encoding="utf-8"))
            except ValueError as error:
                # Not fatal: a corrupt history must not cost the reading we just
                # took, and the reading is the part that cannot be re-fetched.
                print(f"WARN: unreadable {args.snapshot} ({error}) — starting over",
                      file=sys.stderr)
        payload, stats = snapshot(report, previous)
        args.snapshot.parent.mkdir(parents=True, exist_ok=True)
        args.snapshot.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
            encoding="utf-8")
        # The summary is written beside the history and is derived from it, so it
        # cannot disagree with the file a reader would check it against. A
        # failure here must not cost the history we just took, which is why it
        # cannot re-fetch and cannot raise.
        summary_path = args.snapshot.with_name(SUMMARY_NAME)
        try:
            summary_path.write_text(
                json.dumps(summary(payload), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
        except OSError as error:
            print(f"WARN: could not write {summary_path}: {error}", file=sys.stderr)
        print(f"snapshot: {stats['days']} week(s) on file · as_of {stats['as_of']}"
              f" · wrote {args.snapshot} + {summary_path.name}", file=sys.stderr)
    elif args.snapshot is not None:
        payload, stats = snapshot(report, {})
        print(f"::notice::--print: would write as_of {stats['as_of']}", file=sys.stderr)

    print(json.dumps(report, ensure_ascii=False, indent=2, default=str) if args.json
          else render(report, payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
