"""Guards for the package-owned hand-maintained holiday tables.

The tables cannot be generated. US observance shifts move dates around the
weekend, and HK dates come from the gazetted general holidays plus the lunar
calendar — 2027 substitutes the *4th* day of Lunar New Year because the 2nd
falls on a Sunday, which no rule in this repo could have derived.

Past its horizon the module deliberately fails OPEN, so an unextended table does
not skip a real session; it turns every public holiday into a trading day
instead. These tests pin the dates that prove the 2027 extension is real, and
the direction of the failure if it ever lapses again.
"""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import date, time, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

from clawock import sessions as trading_calendar


def test_half_day_closes_have_one_owner():
    """#3472: evidence freshness and earnings maturity each hard-coded 16:00,
    so a 12:00 HK / 13:00 ET half-day close was read as an open afternoon."""
    assert trading_calendar.session_close("hk", date(2026, 12, 24)) == time(12, 0)
    assert trading_calendar.session_close("us", date(2026, 12, 24)) == time(13, 0)
    assert trading_calendar.session_close("hk", date(2026, 12, 23)) == time(16, 0)
    assert trading_calendar.session_close("us", date(2026, 12, 23)) == time(16, 0)
    with pytest.raises(ValueError):
        trading_calendar.session_close("jp", date(2026, 12, 24))


def test_calendar_implementation_and_cli_ship_in_the_product():
    assert Path(trading_calendar.__file__).relative_to(ROOT).as_posix() == (
        "src/clawock/sessions.py"
    )
    assert not (ROOT / "scripts" / "data" / "trading_calendar.py").exists()
    result = subprocess.run(
        [sys.executable, "-m", "clawock", "calendar", "us", "--date", "2026-06-19"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    assert result.returncode == 1
    assert result.stdout.strip() == "CLOSED (US 2026-06-19)"


@pytest.mark.parametrize("bad_date", ["bogus", "2026-02-30", ""])
def test_status_rejects_invalid_dates_as_usage_errors(bad_date, capsys):
    from clawock.cli import main

    with pytest.raises(SystemExit) as error:
        main(["calendar", "hk", "--status", "--date", bad_date])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "argument --date" in captured.err
    assert "Traceback" not in captured.err


def test_status_reports_closed_on_stdout_without_failing_the_command():
    """`--status` keeps the verdict on stdout and off the exit code.

    The exit-code form cannot be called by anything that reads a non-zero exit
    as a failed command. The pre-open brief's Step 0 is exactly that caller —
    it reads OPEN/CLOSED off stdout while the agent's exec tool judges the exit
    code — so every Monday (US "today" is Sunday in ET at 08:00 HKT) the run's
    first mandatory action was reported as `Exec failed: clawock calendar us`
    and the cron was recorded `error` with the brief already delivered.
    """
    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "clawock", "calendar", *args],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        )

    closed = run("us", "--date", "2026-06-19", "--status")
    assert closed.returncode == 0
    assert closed.stdout.strip() == "CLOSED (US 2026-06-19)"

    # An open day is unchanged, so a caller cannot tell the two apart by exit
    # code alone — stdout is the whole answer.
    open_ = run("us", "--date", "2026-06-18", "--status")
    assert open_.returncode == 0
    assert open_.stdout.strip() == "OPEN (US 2026-06-18)"

    # Silencing the report would leave a call that always exits 0 and says
    # nothing at all.
    muted = run("us", "--date", "2026-06-19", "--status", "--quiet")
    assert muted.returncode == 2
    assert "cannot be combined with --quiet" in muted.stderr

    # The guard shape other callers rely on (`clawock calendar us || exit 0`)
    # is untouched.
    guard = run("us", "--date", "2026-06-19")
    assert guard.returncode == 1


# --------------------------------------------------------------------------
# 2027 — the year this suite was written to land
# --------------------------------------------------------------------------

CLOSED_2027 = [
    # (date, market, what it is)
    ("2027-01-01", "us", "New Year's Day"),
    ("2027-01-01", "hk", "New Year's Day"),
    ("2027-02-08", "hk", "3rd day of Lunar New Year"),
    ("2027-02-09", "hk", "4th day of LNY, substituted for the Sunday 2nd day"),
    ("2027-03-26", "us", "Good Friday"),
    ("2027-03-26", "hk", "Good Friday"),
    ("2027-06-18", "us", "Juneteenth observed — 19 Jun is a Saturday"),
    ("2027-07-01", "hk", "HKSAR Establishment Day"),
    ("2027-07-05", "us", "Independence Day observed — 4 Jul is a Sunday"),
    ("2027-09-16", "hk", "day following Mid-Autumn Festival"),
    ("2027-10-01", "hk", "National Day"),
    ("2027-12-24", "us", "Christmas observed — 25 Dec is a Saturday"),
    ("2027-12-27", "hk", "first weekday after Christmas"),
]


@pytest.mark.parametrize("iso,market,what", CLOSED_2027,
                         ids=[f"{m}-{d}" for d, m, _ in CLOSED_2027])
def test_known_2027_holiday_is_closed(iso, market, what):
    assert not trading_calendar.is_trading_day(market, date.fromisoformat(iso)), what


def test_the_two_markets_do_not_share_a_calendar():
    """A single merged table would close each market on the other's holidays."""
    # HK trades through US Independence Day and Thanksgiving.
    assert trading_calendar.is_trading_day("hk", date(2027, 7, 5))
    assert trading_calendar.is_trading_day("hk", date(2027, 11, 25))
    # The US trades through Ching Ming, Tuen Ng and National Day.
    assert trading_calendar.is_trading_day("us", date(2027, 4, 5))
    assert trading_calendar.is_trading_day("us", date(2027, 6, 9))
    assert trading_calendar.is_trading_day("us", date(2027, 10, 1))


def test_us_christmas_eve_is_shut_while_hk_trades_the_morning():
    """25 Dec 2027 is a Saturday: the US observes on Friday, HK does not."""
    eve = date(2027, 12, 24)
    assert not trading_calendar.is_trading_day("us", eve)
    assert trading_calendar.is_trading_day("hk", eve)
    assert not trading_calendar.is_trading_day("hk", eve, session="afternoon")


@pytest.mark.parametrize("iso,what", [
    ("2027-02-05", "Lunar New Year's Eve"),
    ("2027-12-24", "Christmas Eve"),
    ("2027-12-31", "New Year's Eve"),
])
def test_2027_hk_half_days_trade_the_morning_only(iso, what):
    d = date.fromisoformat(iso)
    assert trading_calendar.is_trading_day("hk", d), f"{what}: morning is open"
    assert not trading_calendar.is_trading_day("hk", d, session="afternoon"), what
    assert trading_calendar.closed_reason("hk", d, session="afternoon") == "半日市·午后休市"


@pytest.mark.parametrize("festival,holiday", [
    ("2026-09-25", "2026-09-26"),
    ("2027-09-15", "2027-09-16"),
])
def test_mid_autumn_trades_a_full_day_and_the_day_after_is_closed(festival, holiday):
    """HKEX Rule 501 does not make Mid-Autumn Festival day a half-day."""
    festival_day = date.fromisoformat(festival)
    assert trading_calendar.is_trading_day("hk", festival_day)
    assert trading_calendar.is_trading_day("hk", festival_day, session="afternoon")
    assert trading_calendar.closed_reason(
        "hk", festival_day, session="afternoon"
    ) is None
    # 2026's gazetted holiday falls on Saturday, so behavior alone would only
    # prove the weekend branch. Pin both concrete holiday-table entries too.
    assert holiday in trading_calendar.HK_HOLIDAYS
    assert not trading_calendar.is_trading_day("hk", date.fromisoformat(holiday))


@pytest.mark.parametrize("iso", ["2026-09-25", "2027-09-15"])
@pytest.mark.parametrize("phase", ["pm", "close"])
def test_mid_autumn_keeps_hk_pm_and_close_report_gates_open(iso, phase):
    d = date.fromisoformat(iso)
    session = trading_calendar.phase_session("hk", phase)
    assert session == "afternoon"
    assert trading_calendar.closed_reason("hk", d, session=session) is None


def test_an_ordinary_2027_weekday_still_trades():
    """A table that closed too much would be caught by nothing else here."""
    for market in ("hk", "us"):
        assert trading_calendar.is_trading_day(market, date(2027, 3, 3))


def test_previous_us_session_skips_weekend_and_exchange_holiday():
    assert trading_calendar.previous_trading_day(
        "us", date(2026, 7, 27)
    ) == date(2026, 7, 24)
    assert trading_calendar.previous_trading_day(
        "us", date(2026, 9, 8)
    ) == date(2026, 9, 4)


# --------------------------------------------------------------------------
# coverage + the deliberate fail-open past the horizon
# --------------------------------------------------------------------------


def test_coverage_reports_both_markets_through_2027():
    coverage = trading_calendar.coverage(today=date(2026, 12, 1))
    for market in ("hk", "us"):
        assert 2027 in coverage[market]["years"]
        assert coverage[market]["covers_next_year"], market


def test_latest_year_matches_the_tables():
    """LATEST_YEAR is what the guards read; tables and horizon must agree.

    A table extended without bumping the constant is invisible — `closed_reason`
    returns None for any date past LATEST_YEAR before it ever looks at the set.
    """
    for market in ("hk", "us"):
        assert max(trading_calendar.covered_years(market)) == trading_calendar.LATEST_YEAR


def test_past_the_horizon_the_calendar_fails_open():
    """The point of the deadline: never skip a real session over a stale table."""
    beyond = date(trading_calendar.LATEST_YEAR + 1, 1, 3)
    assert beyond.weekday() < 5
    assert trading_calendar.closed_reason("hk", beyond) is None
    assert trading_calendar.closed_reason("us", beyond) is None


def test_past_the_horizon_a_weekend_is_still_closed():
    """Fail-open is about the holiday table; a Saturday needs no table (#1785).

    It used to short-circuit before the weekend check, so every Saturday and
    Sunday past LATEST_YEAR read as a session, while `is_trading_day` said
    closed — the two answers disagreed on the same date.
    """
    year = trading_calendar.LATEST_YEAR + 1
    saturday = next(date(year, 1, d) for d in range(1, 8) if date(year, 1, d).weekday() == 5)
    for day in (saturday, saturday + timedelta(days=1)):
        for market in ("hk", "us"):
            assert trading_calendar.closed_reason(market, day) == "周末休市", (market, day)
            assert trading_calendar.is_trading_day(market, day) is False


def test_weekend_entries_are_harmless_but_kept():
    """Gazetted holidays that land on a weekend stay in the table as a record;
    they must not be mistaken for the reason the market is shut."""
    saturday = date(2027, 2, 6)  # Lunar New Year's Day
    assert saturday.weekday() == 5
    assert trading_calendar.closed_reason("hk", saturday) == "周末休市"


def test_intraday_slots_on_an_hk_half_day_close_in_the_afternoon_only():
    """14:03–15:33 on a half day ran against the 12:00 close (#2213)."""
    from datetime import datetime
    from clawock import sessions
    hkt = sessions.HKT
    half = "2026-12-24"
    assert half in sessions.HK_HALF_DAYS
    at = lambda hm: datetime.fromisoformat(f"{half}T{hm}:00").replace(tzinfo=hkt)
    for hm in ("10:03", "11:33"):
        assert sessions.closed_reason(
            "hk", at(hm).date(), session=sessions.slot_session("hk", at(hm))) is None
    for hm in ("14:03", "15:33"):
        assert sessions.closed_reason(
            "hk", at(hm).date(), session=sessions.slot_session("hk", at(hm))) == "半日市·午后休市"
    # An ordinary afternoon and the US legs keep their answer.
    normal = datetime(2026, 12, 23, 14, 33, tzinfo=hkt)
    assert sessions.closed_reason("hk", normal.date(),
                                  session=sessions.slot_session("hk", normal)) is None
    assert sessions.slot_session("us", at("15:33")) == "full"


def test_the_brief_asks_both_markets_about_its_own_day():
    # #2317: at 08:03 HKT New York is still on the previous calendar day.
    from datetime import date

    # HK holiday Monday (2026-10-19 重陽), US trades that night: the brief runs.
    hk, us = trading_calendar.brief_closed_reasons(date(2026, 10, 19))
    assert hk and us is None
    # 2026-12-25: neither trades; the brief is skipped.
    assert all(trading_calendar.brief_closed_reasons(date(2026, 12, 25)))
    # An ordinary Tuesday: both open.
    assert trading_calendar.brief_closed_reasons(date(2026, 10, 6)) == (None, None)


def test_us_early_closes_are_half_trading_days():
    """NYSE closes at 13:00 ET on 2026-11-27 and 2026-12-24.

    Before #3453 the US window always ran to 16:00, so the 13:00-16:00 ET
    intraday slots saw an open market and `latest_completed_session` skipped
    the just-finished half day for three hours.
    """
    from datetime import datetime
    from zoneinfo import ZoneInfo

    et = ZoneInfo("America/New_York")
    assert {"2026-11-27", "2026-12-24", "2027-11-26"} <= trading_calendar.US_HALF_DAYS
    # Christmas 2027 is observed on Friday the 24th: a full closure, not a
    # half day.
    assert "2027-12-24" not in trading_calendar.US_HALF_DAYS

    for day in ("2026-11-27", "2026-12-24"):
        at = lambda hm: datetime.fromisoformat(f"{day}T{hm}:00").replace(tzinfo=et)
        assert trading_calendar.in_session("us", at("12:30")) is True
        assert trading_calendar.in_session("us", at("13:00")) is False
        assert trading_calendar.in_session("us", at("14:30")) is False
        assert trading_calendar.latest_completed_session("us", at("14:30")).isoformat() == day
        # Before the early close the settled answer is still the prior session.
        assert (trading_calendar.latest_completed_session("us", at("12:30")).isoformat()
                < day)


def test_us_intraday_early_close_uses_the_exchange_date_and_preserves_open_slots():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    hkt = ZoneInfo("Asia/Hong_Kong")
    last_open = datetime(2026, 11, 28, 1, 33, tzinfo=hkt)
    assert trading_calendar.intraday_closed_reason("us", last_open) is None
    for minute in (3, 33):
        after_close = datetime(2026, 11, 28, 2, minute, tzinfo=hkt)
        assert "13:00 ET" in trading_calendar.intraday_closed_reason("us", after_close)
    assert trading_calendar.intraday_closed_reason(
        "us", datetime(2026, 11, 28, 2, 1, tzinfo=hkt), started_at=last_open,
    ) is None
    assert trading_calendar.intraday_closed_reason(
        "us", datetime(2026, 11, 21, 2, 33, tzinfo=hkt),
    ) is None


def test_hk_intraday_half_day_keeps_a_morning_generation_after_noon():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    hkt = ZoneInfo("Asia/Hong_Kong")
    morning = datetime(2026, 12, 24, 11, 33, tzinfo=hkt)
    noon = morning.replace(hour=12, minute=0)
    finished = noon + timedelta(minutes=5)
    closed = trading_calendar.intraday_closed_reason
    assert closed("hk", finished, started_at=morning) is None
    assert closed("hk", finished) == closed("hk", finished, started_at=noon) == "半日市·午后休市"
    assert closed("hk", finished, started_at=morning - timedelta(days=1)) == "半日市·午后休市"
    assert closed("hk", finished + timedelta(days=1), started_at=morning) == "节假日休市"
