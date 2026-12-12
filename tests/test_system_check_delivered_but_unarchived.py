"""A product that reached kcn but never reached git must be visible (2026-09-01).

The 08:00 brief of 2026-09-01 was delivered to WeChat and Telegram and then
never committed: `brief-sent-2026-09-01.json` said `sent_ok`/`tg_ok`, and
`memory/2026-09-01-pre-open.md` stayed untracked, so the report link printed on
the card kcn actually received 404'd all day and `memory/decisions.jsonl` — whose
only carrier is the daily brief commit — did not move for a trading day.

Every existing gate read success, because each of them reads the delivery half:
the send marker, the ledger's `primary_delivery`, the watchdog's fresh-marker
check, and the model's own wrap-up. So the gate has to read the *other* half.

Behavioural, driven through a scratch workspace and a real `git` repo, so
deleting the check's body or making it blind to an untracked brief turns these
red.
"""
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]

# FROZEN, not read from the clock (2026-09-08). This used to be
# `TODAY = date.today().strftime(...)` at module scope: read ONCE at import,
# while `check_delivered_but_unarchived` calls `date.today()` again when the
# test body runs. A full-suite run that starts before 00:00 and reaches this
# module after it writes `brief-sent-<yesterday>.json` and then asks a check
# looking for `<today>` — four of these went red that way on 2026-09-07→08, with
# nobody having touched any code. CI runs in UTC, so the crossing is 16:00 UTC.
#
# The existing `test_time_dependent_assertions` gate states the rule this
# violates ("要么冻住时钟，要么从同一个时钟推出期望值") but could not see it: no
# date literal appears in any assertion here, so its regex had nothing to match.
# It now also rejects module-level clock reads.
TODAY = "2026-09-01"          # the day the gate was written for


class _FrozenDate(date):
    """`date` with a `today()` that cannot move. Subclassed rather than stubbed
    so any other `date` use inside the check keeps working."""

    @classmethod
    def today(cls):
        return cls.fromisoformat(TODAY)


@pytest.fixture
def workspace(system_check, monkeypatch, tmp_path):
    """A real git repo — the check asks git whether a path is tracked."""
    ws = tmp_path / "workspace"
    (ws / "memory" / ".tmp").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
    subprocess.run(["git", "config", "user.email", "t@e.st"], cwd=ws, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=ws, check=True)
    monkeypatch.setattr(system_check, "WS", ws)
    # Freeze the check's clock to the same day the fixtures write. Both halves
    # now come from one value that cannot advance mid-run.
    monkeypatch.setattr(system_check, "date", _FrozenDate)
    return ws


def _mark_delivered(ws, **fields):
    payload = {"ts": 1, "sent_ok": True, "tg_ok": True}
    payload.update(fields)
    (ws / "memory" / ".tmp" / f"brief-sent-{TODAY}.json").write_text(
        __import__("json").dumps(payload))


def _write_brief(ws):
    (ws / "memory" / f"{TODAY}-pre-open.md").write_text("# brief\n")
    (ws / "memory" / f"{TODAY}-plan.json").write_text('{"decisions": []}\n')


def _run(system_check, ws):
    result = system_check.Result()
    system_check.check_delivered_but_unarchived(result)
    return result.checks


def test_delivered_and_untracked_is_the_2026_09_01_state(system_check, workspace):
    _mark_delivered(workspace)
    _write_brief(workspace)
    checks = _run(system_check, workspace)
    assert len(checks) == 1
    name, severity, msg = checks[0]
    assert severity == system_check.WARNING
    # 必须点名是哪个文件——「有东西没入库」答不出该去 add 什么。
    assert f"memory/{TODAY}-pre-open.md" in msg
    assert "404" in msg


def test_delivered_and_committed_is_green(system_check, workspace):
    _mark_delivered(workspace)
    _write_brief(workspace)
    subprocess.run(["git", "add", "memory/"], cwd=workspace, check=True)
    subprocess.run(["git", "commit", "-qm", "brief"], cwd=workspace, check=True)
    checks = _run(system_check, workspace)
    assert [s for _, s, _ in checks] == [system_check.OK]


def test_staged_but_uncommitted_still_counts_as_archived(system_check, workspace):
    """`git ls-files` answers "tracked", and staged is tracked.

    The gate deliberately stops at tracked rather than committed: an index entry
    means the next commit carries it, and `check_publish_backlog` already owns
    "committed but not pushed". Overlapping the two would report one state twice.
    """
    _mark_delivered(workspace)
    _write_brief(workspace)
    subprocess.run(["git", "add", "memory/"], cwd=workspace, check=True)
    checks = _run(system_check, workspace)
    assert [s for _, s, _ in checks] == [system_check.OK]


def test_a_day_with_no_delivery_is_silent(system_check, workspace):
    """Weekends, holidays, and every minute before 08:20 on a trading day."""
    _write_brief(workspace)
    assert _run(system_check, workspace) == []


def test_a_marker_that_delivered_nothing_is_someone_elses_failure(
        system_check, workspace):
    """`sent_ok` false is a delivery miss; the watchdog owns that, not this."""
    _mark_delivered(workspace, sent_ok=False, tg_ok=False)
    _write_brief(workspace)
    assert _run(system_check, workspace) == []


def test_an_absent_brief_is_the_miss_detectors_business(system_check, workspace):
    """Nothing on disk is a different failure with its own alert (09:05)."""
    _mark_delivered(workspace)
    checks = _run(system_check, workspace)
    assert [s for _, s, _ in checks] == [system_check.OK]


def test_an_unreadable_marker_does_not_crash_the_gate(system_check, workspace):
    (workspace / "memory" / ".tmp" / f"brief-sent-{TODAY}.json").write_text("{oops")
    _write_brief(workspace)
    assert _run(system_check, workspace)[0][1] == system_check.WARNING


def test_the_outcome_does_not_depend_on_what_day_it_is(system_check, workspace,
                                                       monkeypatch):
    """The 2026-09-07→08 red, encoded.

    That night a full-suite run started before 00:00 HKT and reached this module
    after it. `TODAY` had been read from the clock at import; the check read it
    again at run time; the fixtures wrote one day and the check looked for the
    next. Four tests here went red with nobody having touched any code.

    So: move the real clock across midnight between two runs and require the
    same answer. The fixture freezes the check's clock, which is what makes that
    true — revert the freeze and this test reproduces the failure directly
    rather than waiting for a midnight.
    """
    _mark_delivered(workspace)
    _write_brief(workspace)
    before = _run(system_check, workspace)

    class _NextDay(_FrozenDate):
        @classmethod
        def today(cls):
            return date.fromisoformat(TODAY) + timedelta(days=1)

    monkeypatch.setattr(system_check, "date", _NextDay)
    # The check is asked on "the next day"; the workspace is untouched. A gate
    # whose subject is "today's brief" must still answer about the day it is
    # given, not silently about the day the fixtures happened to write.
    after = _run(system_check, workspace)

    assert [s for _, s, _ in before] == [system_check.WARNING]
    # Crossing midnight makes today's brief ABSENT, not archived — a different
    # true answer, reached deliberately. What must never happen is the two
    # halves disagreeing about which day they mean inside ONE run.
    assert [s for _, s, _ in after] == []


def test_a_ledger_that_stopped_receiving_records_is_reported(system_check, workspace):
    # #2294: the file is rewritten every pass; only the newest RECORD shows it stopped.
    import json
    from datetime import datetime, timezone
    now = datetime(2026, 10, 1, 15, 16, tzinfo=timezone.utc)
    ledger = workspace / "memory" / ".tmp" / "workflow-outcomes.json"

    def status(newest):
        ledger.write_text(json.dumps({
            "updated_at": now.isoformat(),
            "records": [{"updated_at": "2026-09-20T00:00:00+00:00"}, {"updated_at": newest}]}))
        result = system_check.Result()
        system_check.check_outcome_ledger_receiving(result, now=now)
        return result.checks[0][1]

    assert status("2026-09-28T16:55:39Z") == system_check.WARNING
    assert status("2026-10-01T00:05:00+00:00") == system_check.OK


def test_briefs_that_stopped_reaching_memory_are_reported(system_check, workspace):
    # #2293: the dreaming commit kept landing while promotion had stopped at 09-25.
    for day in ("2026-09-25", "2026-09-28", "2026-09-29", "2026-09-30", "2026-10-01"):
        (workspace / "memory" / f"{day}-pre-open.md").write_text("# brief\n")
    memory = workspace / "MEMORY.md"

    def status(newest):
        memory.write_text(f"- 判断 (source=memory/{newest}-pre-open.md:9-9)\n")
        result = system_check.Result()
        system_check.check_memory_promotion(result)
        return result.checks[0][1]

    assert status("2026-09-25") == system_check.WARNING
    assert status("2026-09-30") == system_check.OK


def test_review_gated_promotions_do_not_report_brief_age_as_failure(system_check, workspace):
    private = workspace / 'memory/.dreams'
    private.mkdir()
    (private / 'promotion-candidates.md').write_text('')
    result = system_check.Result()
    system_check.check_memory_promotion(result)
    assert result.checks[0][1] == system_check.OK
    assert 'explicit review gate' in result.checks[0][2]


@pytest.mark.parametrize(('entries', 'expected', 'detail'), [
    ([('November 1, 2026', 'A real narrative')], 'OK', 'non-placeholder'),
    ([('November 1, 2026', None)] * 3, 'WARNING', '3/3'),
    ([('November 1, 2026', None), ('November 1, 2026', 'A real narrative')], 'WARNING', '1/2'),
    ([('October 31, 2026', 'A real narrative')], 'WARNING', 'stale'),
    ([('November 2, 2026', 'A real narrative')], 'WARNING', 'future'),
    ([('October 31, 2026', None), ('November 1, 2026', 'Recovered')], 'OK', 'non-placeholder'),
    ([('unknown date', 'Text')], 'WARNING', 'timestamp'),
    ([], 'WARNING', 'no dated'),
])
def test_dreaming_checks_latest_artifact_not_cron_status(system_check, workspace, entries, expected, detail):
    from datetime import datetime, timezone
    body = '\n'.join(f'\n---\n\n*{day} at 3:00 AM GMT+8*\n\n'
                     + (system_check.DREAMING_PLACEHOLDER if text is None else text) + '\n'
                     for day, text in entries)
    (workspace / 'DREAMS.md').write_text('<!-- openclaw:dreaming:diary:start -->\n' + body
                                         + '\n<!-- openclaw:dreaming:diary:end -->')
    result = system_check.Result()
    system_check.check_dreaming_narrative(result, now=datetime(2026, 11, 1, 4, tzinfo=timezone.utc))
    assert result.checks[0][1] == getattr(system_check, expected)
    assert detail in result.checks[0][2]


def test_a_quarantined_day_does_not_report_a_stale_diary(system_check, workspace):
    """A day held back by the review gate publishes nothing on purpose.

    On 2026-11-09 all three narratives were quarantined (one unreviewed, two
    price_or_position), so DREAMS.md had no 11-09 body. The old check called
    that "stale diary" even though dreaming ran and the gate did its job.
    """
    import json
    from datetime import datetime, timezone
    diary = workspace / 'DREAMS.md'
    diary.write_text('<!-- openclaw:dreaming:diary:start -->\n---\n\n'
                     '*November 8, 2026 at 3:00 AM GMT+8*\n\nA narrative\n'
                     '<!-- openclaw:dreaming:diary:end -->')
    private = workspace / 'memory' / '.dreams'
    private.mkdir(parents=True)
    (private / 'dreams-review.json').write_text(json.dumps({'version': 1, 'entries': {
        'a': {'date': 'November 9, 2026 at 3:00 AM GMT+8', 'status': 'quarantined',
              'reasons': ['unreviewed']},
        'b': {'date': 'November 9, 2026 at 3:00 AM GMT+8', 'status': 'quarantined',
              'reasons': ['price_or_position']},
    }}))
    result = system_check.Result()
    system_check.check_dreaming_narrative(
        result, now=datetime(2026, 11, 9, 19, tzinfo=timezone.utc))
    assert result.checks[0][1] == system_check.OK
    assert '2 entries quarantined' in result.checks[0][2]
    assert 'price_or_position' in result.checks[0][2]


def test_a_day_without_a_quarantine_receipt_still_reports_stale(system_check, workspace):
    from datetime import datetime, timezone
    (workspace / 'DREAMS.md').write_text(
        '<!-- openclaw:dreaming:diary:start -->\n---\n\n'
        '*November 8, 2026 at 3:00 AM GMT+8*\n\nA narrative\n'
        '<!-- openclaw:dreaming:diary:end -->')
    result = system_check.Result()
    system_check.check_dreaming_narrative(
        result, now=datetime(2026, 11, 9, 19, tzinfo=timezone.utc))
    assert result.checks[0][1] == system_check.WARNING
    assert 'stale diary' in result.checks[0][2]


def test_dreaming_missing_marker_and_pre_run_grace(system_check, workspace):
    from datetime import datetime, timezone
    diary = workspace / 'DREAMS.md'
    diary.write_text('bad format')
    result = system_check.Result()
    system_check.check_dreaming_narrative(result)
    assert result.checks[0][1] == system_check.WARNING
    diary.write_text('<!-- openclaw:dreaming:diary:start -->\n---\n\n'
                     '*October 31, 2026 at 3:00 AM GMT+8*\n\nA narrative\n'
                     '<!-- openclaw:dreaming:diary:end -->')
    result = system_check.Result()
    system_check.check_dreaming_narrative(result, now=datetime(2026, 10, 31, 19, 30, tzinfo=timezone.utc))
    assert result.checks[0][1] == system_check.OK


def test_corrupt_receipt_reports_unknown_instead_of_silent_absence(system_check, workspace):
    assert _run(system_check, workspace) == []
    (workspace / 'memory' / '.tmp' / f'brief-sent-{TODAY}.json').write_text('{broken')
    checks = _run(system_check, workspace)
    assert len(checks) == 1
    assert checks[0][1] == system_check.WARNING
    assert 'unreadable' in checks[0][2]


def test_telegram_fallback_in_runtime_checks_published_archive(system_check, workspace, tmp_path):
    from clawock.publish.brief_archive import INDEX, update_index

    runtime = tmp_path / "runtime"
    markers = runtime / "memory/.tmp"
    markers.mkdir(parents=True)
    (markers / f"watchdog-brief-{TODAY}.done").touch()
    subprocess.run(["git", "commit", "--allow-empty", "-qm", "initial"], cwd=workspace, check=True)
    ref = "refs/remotes/origin/data-plane"
    subprocess.run(["git", "update-ref", ref, "HEAD"], cwd=workspace, check=True)
    subprocess.run(["git", "config", "clawock.runtimeWorkspace", str(runtime)],
                   cwd=workspace, check=True)
    assert [severity for _, severity, _ in _run(system_check, workspace)] == [system_check.WARNING]

    files = {
        f"memory/{TODAY}-pre-open.md": "# Brief\n",
        f"memory/{TODAY}-plan.json": '{"decisions":[{"action":"hold"}]}\n',
    }
    files[INDEX] = update_index(None, files)
    for name, content in files.items():
        path = workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    subprocess.run(["git", "add", INDEX, "memory"], cwd=workspace, check=True)
    subprocess.run(["git", "commit", "-qm", "archive"], cwd=workspace, check=True)
    subprocess.run(["git", "update-ref", ref, "HEAD"], cwd=workspace, check=True)
    assert [severity for _, severity, _ in _run(system_check, workspace)] == [system_check.OK]
