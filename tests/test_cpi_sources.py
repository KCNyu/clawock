"""Synthetic schedules only. No future production date is inferred here."""
from datetime import date
from email.utils import formatdate
from types import SimpleNamespace

from clawock.market_data import calendar, cpi
from ops import system_check


def response(text="", status=200):
    return SimpleNamespace(text=text, status_code=status, headers={"Date": formatdate(usegmt=True)})


def check(monkeypatch, primary, alternate):
    class Today(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 12)

    monkeypatch.setattr(system_check, "date", Today)
    monkeypatch.setattr(cpi.requests, "get", lambda url, **kw: primary if url == cpi.BLS else alternate)
    report = system_check.Result()
    system_check.check_macro_calendar_horizon(report)
    return next(row[1:] for row in report.checks if row[0] == "CPI calendar")


def test_annual_end_missing_publication_stays_critical(monkeypatch):
    severity, detail = check(monkeypatch, response(status=403), response("<tbody></tbody>"))
    assert severity == system_check.CRITICAL
    assert "BLS ICS" in detail and "HTTP 403" in detail and "FRED" in detail
    assert "0 matching releases for 2027-01" in detail
    assert "expired" not in detail


def test_synthetic_fred_fallback_feeds_catalysts(monkeypatch):
    alternate = response('''<tbody><tr><td><span>Tuesday January 5, 2027</span></td></tr>
        <tr><td><a href="/release?rid=10">Consumer Price Index</a></td></tr></tbody>''')
    severity, detail = check(monkeypatch, response(status=403), alternate)
    assert severity == system_check.WARNING and "HTTP-Date=" in detail and "age=" in detail
    hits = [e for e in calendar.macro_in_window("2027-01-01", "2027-01-08") if e["type"] == "CPI"]
    assert len(hits) == 1 and hits[0]["date"] == "2027-01-05" and "FRED" in hits[0]["detail"]
    alternate.headers["Date"] = formatdate(0, usegmt=True)
    assert check(monkeypatch, response(status=403), alternate)[0] == system_check.CRITICAL


def test_synthetic_bls_primary_and_wrong_month(monkeypatch):
    primary = response("""BEGIN:VEVENT
SUMMARY:Consumer Price Index for December
DTSTART;TZID=America/New_York:20270105T083000
END:VEVENT""")
    assert check(monkeypatch, primary, response(status=403))[0] == system_check.OK
    primary.text = primary.text.replace("202701", "202702")
    assert check(monkeypatch, primary, response(status=403))[0] == system_check.CRITICAL
