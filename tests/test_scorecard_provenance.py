"""A published scorecard number must name the rows it came from (#1113).

The tamper-evidence half of that issue is already answered by the ledger living
in a public git repository. What was missing is traversal: from a win rate on
the page to the exact slice of `memory/decisions.jsonl` that produced it, and a
way to tell whether that slice still says the same thing. These tests hold the
two properties that make the block worth publishing — it moves when the numbers
could move, and it does not move when only prose changed.
"""
import copy
import json

import pytest

from clawock import scorecard_provenance as prov
from clawock.decision import ledger as dv2
from clawock.evidence import scorecard_verify


def decision(day, ticker="AAA", strategy="core_position", action="hold_and_watch",
             benefit=1.0, capital=100.0):
    d = dv2.legacy_action_to_decision({
        "ticker": ticker, "strategy_id": strategy, "action": action,
        "condition": {"type": "open"}, "confidence": 0.6,
        "driven_by": "technical",
    }, day)
    d["episode_id"] = f"ep-{ticker.lower()}-{day}"
    d["evaluation"] = {
        "status": "settled", "triggered": True,
        "benefit_t1_pct": benefit, "benefit_t5_pct": benefit,
        "outcome": "win" if benefit > 0 else "loss",
        "capital": capital,
    }
    return d


@pytest.fixture
def ledger():
    return [
        decision("2026-07-02", ticker="AAA", benefit=2.0),
        decision("2026-07-03", ticker="BBB", action="cut", benefit=-1.0),
        decision("2026-07-04", ticker="CCC", action="trim", benefit=0.5),
    ]


def metrics_for(rows, cutoff="2026-07-01"):
    return dv2.compute_metrics(rows, window_days=365, cutoff=cutoff)


def test_scorecard_carries_the_window_counts_and_ledger_slice_it_was_computed_from(ledger):
    block = metrics_for(ledger)["provenance"]

    assert block["window"] == {
        "days": 365, "cutoff": "2026-07-01",
        "first_plan_date": "2026-07-02", "last_plan_date": "2026-07-04",
    }
    assert block["counts"]["raw_decisions"] == 3
    assert block["ledger"]["rows_total"] == 3
    assert block["ledger"]["slice_rows"] == 3
    assert block["ledger"]["slice_digest"] == prov.rows_digest(ledger)
    assert block["code"][0]["file"] == "ledger.py"


def test_the_counts_in_the_block_are_the_headline_counts_beside_it(ledger):
    metrics = metrics_for(ledger)

    for key, value in metrics["provenance"]["counts"].items():
        assert metrics[key] == value, f"{key} disagrees with its own provenance"


def test_digest_ignores_prose_and_moves_on_a_regrade(ledger):
    baseline = prov.rows_digest(ledger)

    reworded = copy.deepcopy(ledger)
    reworded[0]["rationale"] = "an entirely different explanation of the same call"
    reworded[0]["name"] = "renamed"
    assert prov.rows_digest(reworded) == baseline, (
        "editing prose must not look like a changed number")

    regraded = copy.deepcopy(ledger)
    regraded[0]["evaluation"]["benefit_t1_pct"] = -9.0
    regraded[0]["evaluation"]["outcome"] = "loss"
    assert prov.rows_digest(regraded) != baseline, (
        "a re-settled outcome is exactly the change a reader must be able to see")


def test_digest_is_order_independent(ledger):
    assert prov.rows_digest(list(reversed(ledger))) == prov.rows_digest(ledger)


def test_verify_passes_against_the_ledger_it_was_computed_from(ledger):
    result = prov.verify(metrics_for(ledger)["provenance"], ledger)

    assert result["ok"]
    assert [c["status"] for c in result["checks"]] == ["pass", "pass", "pass"]


def test_a_later_session_joining_the_ledger_is_growth_not_a_mismatch(ledger):
    block = metrics_for(ledger)["provenance"]

    grown = ledger + [decision("2026-07-05", ticker="DDD", benefit=3.0)]
    result = prov.verify(block, grown)

    assert result["ok"], "appending a later session must not read as tampering"
    statuses = {c["name"]: c["status"] for c in result["checks"]}
    assert statuses["ledger.slice_digest"] == "pass"
    assert statuses["ledger.digest"] == "moved"


def test_a_rewritten_row_outside_the_window_is_not_growth(ledger):
    """#2346: same row count, different digest. It was reported as `moved` with
    the detail "later sessions appending is expected", and passed."""
    block = metrics_for(ledger)["provenance"]
    block = {**block, "window": {**block["window"], "cutoff": "2099-01-01"},
             "ledger": {**block["ledger"], "slice_rows": 0,
                        "slice_digest": prov.rows_digest([])}}
    assert prov.verify(block, ledger)["ok"], "baseline: every row is outside the window"

    regraded = copy.deepcopy(ledger)
    ev = regraded[0]["evaluation"]
    ev["outcome"] = "loss" if ev.get("outcome") == "win" else "win"
    result = prov.verify(block, regraded)

    digest = next(c for c in result["checks"] if c["name"] == "ledger.digest")
    assert digest["status"] == "fail" and not result["ok"]
    assert "existing rows were rewritten" in digest["detail"]


def test_verify_fails_when_a_row_inside_the_published_window_is_regraded(ledger):
    block = metrics_for(ledger)["provenance"]

    regraded = copy.deepcopy(ledger)
    regraded[1]["evaluation"]["benefit_t1_pct"] = 12.0
    regraded[1]["evaluation"]["outcome"] = "win"
    result = prov.verify(block, regraded)

    assert not result["ok"]
    failed = [c for c in result["checks"] if c["status"] == "fail"]
    # The whole-ledger digest fails with it: no row was added, one was rewritten.
    assert [c["name"] for c in failed] == ["ledger.slice_digest", "ledger.digest"]


def test_recorded_cutoff_makes_the_window_reproducible_off_the_clock(ledger):
    """The point of the cutoff being recorded rather than recomputed.

    `compute_metrics` defaults to "30 days before now", so a verifier running on
    a later day would score a different population and report a mismatch that is
    not a change to the published number.
    """
    first = metrics_for(ledger, cutoff="2026-07-03")
    second = dv2.compute_metrics(
        ledger, window_days=365,
        cutoff=first["provenance"]["window"]["cutoff"])

    assert second["provenance"]["ledger"]["slice_digest"] == \
        first["provenance"]["ledger"]["slice_digest"]
    assert first["raw_decisions"] == second["raw_decisions"] == 2


def test_recompute_reproduces_the_published_counts(ledger):
    block = metrics_for(ledger)["provenance"]

    assert scorecard_verify.recompute_headline(block, ledger)["ok"]

    later = [*ledger, decision("2026-07-05", ticker="DDD")]
    assert scorecard_verify.recompute_headline(block, later)["ok"], (
        "a later ledger row is outside the published slice")

    dropped = [row for row in ledger if row["ticker"] != "BBB"]
    assert not scorecard_verify.recompute_headline(block, dropped)["ok"]


def test_an_episode_straddling_the_cutoff_is_scored_whole_and_recomputes(ledger):
    # #2275 / #2295: membership is "the episode has a call inside the window";
    # the verifier must rebuild episodes from the same full ledger.
    early = decision("2026-06-29", ticker="EEE", action="cut", benefit=3.0)
    late = decision("2026-07-02", ticker="EEE", action="cut", benefit=1.0)
    early["episode_id"] = late["episode_id"] = "ep-eee-straddle"
    rows = [*ledger, early, late]

    metrics = metrics_for(rows)
    assert metrics["settled_episodes"] == metrics_for(ledger)["settled_episodes"] + 1
    assert scorecard_verify.recompute_headline(metrics["provenance"], rows)["ok"]


def _published(tmp_path, metrics, rows):
    payload = tmp_path / "dashboard.json"
    payload.write_text(json.dumps({"decision_metrics": metrics}), encoding="utf-8")
    ledger_file = tmp_path / "decisions.jsonl"
    ledger_file.write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return payload, ledger_file


def test_cli_check_reports_ok_then_fails_after_the_ledger_is_regraded(tmp_path, ledger, capsys):
    metrics = metrics_for(ledger)
    payload, ledger_file = _published(tmp_path, metrics, ledger)

    assert scorecard_verify.main(
        ["--check", "--metrics", str(payload), "--ledger", str(ledger_file)]) == 0
    assert "OK" in capsys.readouterr().out

    regraded = copy.deepcopy(ledger)
    regraded[0]["evaluation"]["benefit_t1_pct"] = -4.0
    _published(tmp_path, metrics, regraded)

    assert scorecard_verify.main(
        ["--check", "--metrics", str(payload), "--ledger", str(ledger_file)]) == 1
    assert "MISMATCH" in capsys.readouterr().out


def test_the_page_prints_the_slice_the_scorecard_came_from():
    """Frontend contract: provenance nobody can see is provenance nobody can use.

    The block is small enough to publish, so the card carries the four things a
    reader needs to go from a number to its rows — the file, the row count, the
    window, and the digest — plus the command that recomputes them.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    js = (root / "site" / "assets" / "js" / "dashboard.render.js").read_text(
        encoding="utf-8")
    tile = js.split("function renderPlanReview()", 1)[1].split("\n  function ", 1)[0]

    assert "calib.provenance" in tile, "the card never reads the provenance block"
    for field in ("slice_digest", "slice_rows", "code_commit",
                  "first_plan_date", "last_plan_date"):
        assert field in tile, f"the card drops {field} from what it shows"
    assert "scorecard-provenance --check" in tile, (
        "printing a digest without the command that checks it is decoration")

    html = (root / "site" / "index.html").read_text(encoding="utf-8")
    assert 'id="plan-provenance"' in html, "the line has nowhere to render"


def test_the_weekly_review_prompt_does_not_pay_for_publication_bookkeeping(ledger):
    """The block is for a public reader, not for the model.

    `decision_metrics` rides into the weekly-review prompt whole, and the block
    is ~1KB of digests and field names that answers none of the four review
    questions — the same reason `signal_provenance` is stripped there.
    """
    from clawock.automation import weekly_review as weekly

    metrics = metrics_for(ledger)
    assert "provenance" in metrics

    payload = weekly.build_prompt_payload({
        "week": "2026-W28", "window": "2026-07-01 -> 2026-07-08",
        "bundle_evidence": {}, "plans": [], "decision_episodes": [],
        "decision_metrics": metrics, "snapshots": [],
        "current_risk": {}, "input_warnings": [],
    })

    assert "provenance" not in payload["decision_metrics"]
    assert payload["decision_metrics"]["settled_episodes"] == \
        metrics["settled_episodes"], "dropping the block must not cost a number"


@pytest.mark.parametrize("edit", [
    lambda row: row.__setitem__("regime", "risk_off"),
    lambda row: row.__setitem__("signal_provenance", {
        "schema_version": 1, "information": {"usable_for_decisions": True}}),
])
def test_the_digest_covers_the_calibrator_regime_and_the_information_overlay(ledger, edit):
    # #2188: `compute_metrics` keys calibration on `regime` and counts usable
    # information packets, so editing either moves a published number.
    block = metrics_for(ledger)["provenance"]
    edited = copy.deepcopy(ledger)
    edit(edited[0])

    assert prov.rows_digest(edited) != prov.rows_digest(ledger)
    result = prov.verify(block, edited)
    assert not result["ok"]
    assert "ledger.slice_digest" in [c["name"] for c in result["checks"] if c["status"] == "fail"]


def test_a_block_published_before_a_field_joined_verifies_over_its_own_fields(ledger):
    block = copy.deepcopy(metrics_for(ledger)["provenance"])
    older = [f for f in prov.CONSUMED_FIELDS if f != "regime" and not f.startswith("information_")]
    block["ledger"]["fields"] = older
    block["ledger"]["slice_digest"] = prov.rows_digest(ledger, older)
    block["ledger"]["digest"] = prov.rows_digest(ledger, older)

    assert prov.verify(block, ledger)["ok"]


def test_in_memory_settlement_is_replayed_without_changing_source(monkeypatch):
    source = [decision('2026-07-02')]
    settled_evaluation = copy.deepcopy(source[0]['evaluation'])
    source[0]['evaluation'] = {'status': 'pending'}
    before = copy.deepcopy(source)

    def settle(rows, now_date=None):
        rows[0]['evaluation'] = copy.deepcopy(settled_evaluation)

    monkeypatch.setattr(dv2, 'settle_decisions', settle)
    effective = copy.deepcopy(source)
    settle(effective)
    block = metrics_for(effective)['provenance']
    prov.record_settlement_view(block, source)
    replay, source_checks = scorecard_verify.materialize_view(block, source)
    assert source == before
    assert all(c['status'] == 'pass' for c in source_checks)
    assert prov.verify(block, replay)['ok']
    assert scorecard_verify.recompute_headline(block, replay)['ok']
    already_graded = copy.deepcopy(source)
    settle(already_graded)
    _, graded_checks = scorecard_verify.materialize_view(block, already_graded)
    assert all(c['status'] == 'pass' for c in graded_checks)
    # Different condition levels/shares are source changes even before replay.
    changed_inputs = copy.deepcopy(source)
    changed_inputs[0]['condition']['price'] = 12.0
    _, input_checks = scorecard_verify.materialize_view(block, changed_inputs)
    assert any(c['status'] == 'fail' for c in input_checks)
    source[0]['confidence'] = 0.9
    _, changed = scorecard_verify.materialize_view(block, source)
    assert any(c['status'] == 'fail' for c in changed)


def test_equal_digest_does_not_accuse_rewrites(ledger):
    card = metrics_for(ledger)['provenance']
    result = prov.verify(card, ledger)
    check = next(c for c in result['checks'] if c['name'] == 'ledger.digest')
    assert check['status'] == 'pass'
    assert 'unchanged' in check['detail']
    assert 'rewritten' not in check['detail']


def test_committed_source_ignores_dirty_execution_and_verifies_ref(tmp_path):
    import subprocess

    def git(*args):
        return subprocess.check_output(['git', *args], cwd=tmp_path, text=True).strip()

    git('init', '-q')
    path = tmp_path / prov.LEDGER_PATH
    path.parent.mkdir()
    original = decision('2026-07-02')
    path.write_text(json.dumps(original) + '\n')
    git('add', prov.LEDGER_PATH)
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
        '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'source')
    dirty = copy.deepcopy(original)
    dirty['execution'] = {'status': 'followed'}
    path.write_text(json.dumps(dirty) + '\n')
    rows, ref = prov.committed_source(tmp_path)
    assert rows == [original] and ref == git('rev-parse', 'HEAD')
    block = metrics_for(rows)['provenance']
    prov.record_settlement_view(block, rows, source_ref=ref)
    prov.verify_committed_source(block, tmp_path)
    assert json.loads(path.read_text()) == dirty
    block['ledger']['source_digest'] = prov.settlement_source_digest([dirty])
    with pytest.raises(ValueError, match='source_digest'):
        prov.verify_committed_source(block, tmp_path)


def test_verification_defaults_to_pinned_ref_but_allows_explicit_ledger(monkeypatch, ledger):
    block = metrics_for(ledger)['provenance']
    block['ledger']['source_ref'] = 'a' * 40
    monkeypatch.setattr(scorecard_verify, 'load_provenance', lambda _: block)
    reads = []

    def load(path, ref):
        reads.append((path, ref))
        return ledger

    monkeypatch.setattr(scorecard_verify, 'load_ledger', load)
    assert scorecard_verify.main(['--check', '--json']) == 0
    assert reads[-1] == (None, 'a' * 40)
    assert scorecard_verify.main(['--check', '--ledger', 'other.jsonl', '--json']) == 0
    assert reads[-1] == ('other.jsonl', None)


def test_default_check_reads_the_data_plane_ledger_without_a_patched_loader(
        tmp_path, monkeypatch, capsys, ledger):
    """The documented `--check` follows `committed_source` to offhost/ (#4230)."""
    import subprocess

    def git(*args):
        return subprocess.check_output(['git', *args], cwd=tmp_path, text=True).strip()

    git('init', '-q')
    path = tmp_path / prov.OFFHOST_LEDGER_PATH
    path.parent.mkdir(parents=True)
    path.write_text(''.join(json.dumps(row) + '\n' for row in ledger))
    git('add', prov.OFFHOST_LEDGER_PATH)
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
        '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'data plane')
    ref = git('rev-parse', 'HEAD')
    block = metrics_for(ledger)['provenance']
    block['ledger']['source_ref'] = ref
    monkeypatch.setattr(scorecard_verify, 'WS', tmp_path)
    monkeypatch.setattr(scorecard_verify, 'load_provenance', lambda _: block)
    assert scorecard_verify.load_ledger(None, ref) == ledger
    assert scorecard_verify.main(['--check']) == 0
    assert 'OK' in capsys.readouterr().out
    # an explicit path still wins over the data-plane default
    with pytest.raises(SystemExit, match='cannot read memory/decisions.jsonl'):
        scorecard_verify.load_ledger(prov.LEDGER_PATH, ref)


def test_portable_source_is_explicitly_unversioned(tmp_path, monkeypatch):
    monkeypatch.setattr(prov, 'git_commit', lambda _: None)
    rows, ref = prov.dashboard_source(tmp_path)
    assert rows == [] and ref is None
    path = tmp_path / prov.LEDGER_PATH
    path.parent.mkdir()
    path.write_text(json.dumps(decision('2026-07-02')) + '\n')
    rows, ref = prov.dashboard_source(tmp_path)
    block = metrics_for(rows)['provenance']
    prov.record_settlement_view(block, rows, source_ref=ref)
    assert block['ledger']['source_kind'] == 'unversioned_working_copy'


def test_git_source_failure_never_falls_back_to_dirty_file(tmp_path, monkeypatch):
    import subprocess
    monkeypatch.setattr(prov, 'git_commit', lambda _: 'a' * 40)
    with pytest.raises(subprocess.CalledProcessError):
        prov.dashboard_source(tmp_path)


def test_live_snapshot_replays_after_ledger_and_bars_change(tmp_path, monkeypatch, ledger):
    block = metrics_for(ledger)['provenance']
    prov.record_live_snapshot(block, ledger, tmp_path)
    assert block['ledger']['source_kind'] == 'live_snapshot'
    assert prov.load_live_snapshot(block, tmp_path) == ledger
    payload = tmp_path / 'brief.json'
    payload.write_text(json.dumps({'decision_metrics': {'provenance': block}}))
    (tmp_path / 'memory/decisions.jsonl').write_text('{}\n')
    monkeypatch.setattr(scorecard_verify, 'WS', tmp_path)
    def forbidden(*a, **kw):
        pytest.fail('snapshot verification must not re-settle with newer bars')
    monkeypatch.setattr(dv2, 'settle_decisions', forbidden)
    assert scorecard_verify.main(['--metrics', str(payload), '--check', '--recompute']) == 0
    snapshot = tmp_path / block['ledger']['source_ref']
    snapshot.write_text('{}\n')
    with pytest.raises(ValueError, match='digest mismatch'):
        prov.load_live_snapshot(block, tmp_path)


def test_brief_score_names_its_execution_writeback(tmp_path, monkeypatch, ledger):
    from contextlib import nullcontext
    from clawock.harness import brief_preflight as pf
    from clawock.decision import method_evaluation
    monkeypatch.setattr(pf, 'WS', tmp_path)
    monkeypatch.setattr(dv2, 'ledger_lock', nullcontext)
    monkeypatch.setattr(dv2, 'load_decisions', lambda: copy.deepcopy(ledger))
    written = []
    monkeypatch.setattr(dv2, 'write_decisions', lambda rows: written.extend(copy.deepcopy(rows)))
    monkeypatch.setattr(dv2, 'settle_decisions', lambda rows: [r['evaluation'].update(triggered=True) for r in rows])
    monkeypatch.setattr(pf, '_detect_followed', lambda row: 'true')
    monkeypatch.setattr(method_evaluation, 'evaluate', lambda *a: {})
    for row in ledger:
        row['execution'] = {'status': 'unknown'}
        row['evaluation']['triggered'] = False
    metrics = pf.compute_decision_metrics()
    assert written and all(row['execution']['status'] == 'followed' for row in written)
    block = metrics['provenance']
    assert prov.load_live_snapshot(block, tmp_path) == written
    before = block['ledger']['writeback_input']
    assert before['settlement_source_digest'] == prov.settlement_source_digest(ledger)
    assert (tmp_path / before['source_ref']).exists()
    assert prov.verify(block, written)['ok']


def test_dashboard_source_survives_unpublished_and_rewritten_local_head(tmp_path, ledger):
    """The publisher and a fresh runner clone can resolve exactly the same rows."""
    import subprocess

    def git(cwd, *args):
        return subprocess.run(['git', *args], cwd=cwd, check=True,
                              capture_output=True, text=True).stdout.strip()

    remote, desk, runner = [tmp_path / name for name in ('remote', 'desk', 'runner')]
    git(tmp_path, 'init', '--bare', '--initial-branch=master', str(remote))
    git(tmp_path, 'clone', str(remote), str(desk))
    git(desk, 'config', 'user.email', 'test@example.invalid')
    git(desk, 'config', 'user.name', 'test')
    path = desk / prov.LEDGER_PATH
    path.parent.mkdir()
    path.write_text(''.join(json.dumps(r) + '\n' for r in ledger))
    git(desk, 'add', '.')
    git(desk, 'commit', '-m', 'public ledger')
    git(desk, 'push', 'origin', 'master')
    public = git(desk, 'rev-parse', 'HEAD')
    path.write_text(json.dumps(decision('2026-07-05')) + '\n')
    git(desk, 'commit', '-am', 'unpublished runtime ledger')
    unpublished = git(desk, 'rev-parse', 'HEAD')
    rows, ref = prov.dashboard_source(desk)
    assert ref == public and rows == ledger
    # Rewriting the local runtime commit cannot change the published source.
    git(desk, 'commit', '--amend', '-m', 'rewritten runtime ledger')
    assert git(desk, 'rev-parse', 'HEAD') != unpublished
    assert prov.dashboard_source(desk) == (rows, ref)
    git(tmp_path, 'clone', str(remote), str(runner))
    assert prov.committed_source(runner, ref) == (rows, ref)
    block = metrics_for(rows)['provenance']
    prov.record_settlement_view(block, rows, source_ref=ref)
    prov.verify_committed_source(block, runner)
    assert subprocess.run(['git', 'cat-file', '-e', unpublished], cwd=runner,
                          capture_output=True).returncode != 0

    prov.verify_public_source(block, desk)
    assert block['ledger']['public_source_verified'] is True
    private_rows, private_ref = prov.committed_source(desk)
    private_block = metrics_for(private_rows)['provenance']
    prov.record_settlement_view(private_block, private_rows, source_ref=private_ref)
    with pytest.raises(subprocess.CalledProcessError):
        prov.verify_public_source(private_block, desk)
    assert private_block['ledger']['public_source_verified'] is False
    # The runner cloned just before a newly public commit arrived. Only the
    # missing object is fetched; the public source digest still has to match.
    from clawock.publish.dashboard import dashboard_input_fingerprint
    before = dashboard_input_fingerprint(desk)
    git(desk, 'push', 'origin', 'master')
    assert dashboard_input_fingerprint(desk) != before
    prov.verify_public_source(private_block, desk)
    prov.verify_committed_source(private_block, runner, fetch_missing=True)
    assert prov.committed_source(runner, private_ref) == (private_rows, private_ref)
    private_block['ledger']['source_digest'] = 'wrong'
    with pytest.raises(ValueError, match='source_digest'):
        prov.verify_committed_source(private_block, runner, fetch_missing=True)
