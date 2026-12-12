"""Verified extensions to the reviewed annual BLS CPI release table."""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime

import requests

BLS = "https://www.bls.gov/schedule/news_release/bls.ics"
FRED = "https://fred.stlouisfed.org/releases/calendar?rid=10&y={year}&m={month}"


def _bls(body):
    dates = set()
    for block in re.sub(r"\r?\n[ \t]", "", body).split("BEGIN:VEVENT")[1:]:
        event = block.partition("END:VEVENT")[0]
        if not re.search(r"(?im)^SUMMARY:Consumer Price Index(?: for [^\r\n]+)?\r?$", event):
            continue
        start = re.search(r"(?m)^DTSTART(?:;[^:\r\n]+)?:(\d{8})T\d{6}Z?\r?$", event)
        if start:
            dates.add(datetime.strptime(start[1], "%Y%m%d").date())
    return dates


def _fred(body):
    dates = set()
    for section in body.split("<tbody>")[1:]:
        rows = section.partition("</tbody>")[0].split("<tr")
        for header, release in zip(rows, rows[1:]):
            if '<a href="/release?rid=10">Consumer Price Index</a>' not in release:
                continue
            stamp = re.search(r">([A-Za-z]+ [A-Za-z]+ \d{1,2}, \d{4})<", header)
            if stamp:
                dates.add(datetime.strptime(stamp[1], "%A %B %d, %Y").date())
    return dates


def release(month):
    """Require one explicit release for the requested month, never extrapolate."""
    attempts = []
    period = month.strftime("%Y-%m")
    for name, url, parse in (
        ("BLS ICS", BLS, _bls),
        ("FRED rid=10", FRED.format(year=month.year, month=month.month), _fred),
    ):
        checked = datetime.now(timezone.utc)
        label = f"{name} checked={checked.isoformat(timespec='seconds')}"
        try:
            response = requests.get(url, timeout=4, allow_redirects=False)
            if response.status_code != 200:
                raise ValueError(f"HTTP {response.status_code}")
            stamp = response.headers.get("Date")
            if not stamp:
                raise ValueError("missing HTTP Date")
            issued = parsedate_to_datetime(stamp)
            if issued.tzinfo is None:
                raise ValueError("ambiguous HTTP Date")
            age = (datetime.now(timezone.utc) - issued).total_seconds()
            label += f" HTTP-Date={issued.isoformat()} age={age:.0f}s"
            if not -300 <= age <= 86400:
                raise ValueError("stale or future HTTP response")
            dates = [d for d in parse(response.text) if d.strftime("%Y-%m") == period]
            if len(dates) != 1:
                raise ValueError(f"{len(dates)} matching releases for {period}")
        except (requests.RequestException, ValueError, OverflowError) as exc:
            attempts.append(f"{label} {exc}")
            continue
        day = dates[0].isoformat()
        attempts.append(f"{label} fresh for {period} release={day}")
        return day, " | ".join(attempts)
    return None, " | ".join(attempts)


def next_month(day):
    return date(day.year + (day.month == 12), day.month % 12 + 1, 1)
