"""gc_sessions must delete exactly what the per-rule sweeps deleted.

The nightly sweep used to be six full iterdir() passes; it is now one pass
that deletes a file iff ANY matching rule's cutoff makes it stale. The subtle
case is a name matching two rules with different retentions — e.g.
`2026-08-01.bak-1.jsonl` matches both the plain-.jsonl rule (14d) and the
bak rule (3d): three days after creation it must go, even though it is far
younger than the session retention, because the old pass-4 would have caught
it. Behavioural tests drive main() with scratch directories.
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    for path in (ROOT, ROOT / "src"):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    spec = importlib.util.spec_from_file_location(
        "kcnyu_gc_sessions", ROOT / "ops" / "host" / "gc_sessions.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gc = _load()


def _point_dirs(monkeypatch, tmp_path):
    sessions = tmp_path / "sessions"
    tmp = tmp_path / "mem" / ".tmp"
    sessions.mkdir()
    tmp.mkdir(parents=True)
    monkeypatch.setattr(gc, "SESSIONS_DIR", sessions)
    monkeypatch.setattr(gc, "WORKSPACE_TMP", tmp)
    monkeypatch.setattr(gc, "HANDOFF_FILE", tmp_path / "absent-handoff.json")
    return sessions


def test_a_multi_match_name_ages_out_on_its_shortest_retention(
        monkeypatch, tmp_path):
    """bak-1.jsonl: 5 days old → bak rule (3d) fires even though the jsonl
    rule (14d) alone would keep it."""
    sessions = _point_dirs(monkeypatch, tmp_path)
    f = sessions / "2026-08-01.bak-1.jsonl"
    f.write_text("{}")
    import os
    old = gc.KEEP_BAK_DAYS + 2
    stamp = __import__("time").time() - old * 86400
    os.utime(f, (stamp, stamp))

    total_files, _ = gc.gc_sessions_dir(__import__("time").time(), False)

    assert total_files == 1 and not f.exists()


def test_a_young_multi_match_name_survives(monkeypatch, tmp_path):
    sessions = _point_dirs(monkeypatch, tmp_path)
    f = sessions / "2026-08-20.bak-1.jsonl"
    f.write_text("{}")  # mtime = now

    total_files, _ = gc.gc_sessions_dir(__import__("time").time(), True)

    assert total_files == 0 and f.exists()


def test_one_pass_deletes_the_same_set_the_six_passes_did(
        monkeypatch, tmp_path):
    """Golden set spanning every rule, mixed fresh and stale, plus a file no
    rule matches (must survive forever)."""
    import os
    import time

    now = time.time()
    cases = {
        # name: (age_days, should_be_deleted)
        "s1.trajectory.jsonl": (8, True),
        "s2.trajectory.jsonl": (2, False),
        "s3.jsonl": (15, True),
        "s4.jsonl": (10, False),
        "s5.json": (15, True),
        "x.bak-1.jsonl": (4, True),      # multi-match: bak retention wins
        "y.pre-cleanup-2.json": (2, False),
        "s6.jsonl.1779044443580": (4, True),
        "t7.jsonl.deleted.2026-06-14T19-00-50.702Z": (20, True),
        "t8.jsonl.reset.2026-08-20T01-00-00.000Z": (1, False),
        "unmatched.txt": (400, False),   # nothing matches .txt
    }
    sessions = _point_dirs(monkeypatch, tmp_path)
    for name, (age, _) in cases.items():
        p = sessions / name
        p.write_text("x")
        stamp = now - age * 86400
        os.utime(p, (stamp, stamp))

    total_files, _ = gc.gc_sessions_dir(now, False)

    expected = sum(1 for _, gone in cases.values() if gone)
    assert total_files == expected
    for name, (_, gone) in cases.items():
        assert (sessions / name).exists() is not gone, name


def test_main_reports_totals_and_never_touches_unmatched(
        monkeypatch, tmp_path, capsys):
    sessions = _point_dirs(monkeypatch, tmp_path)
    dead = sessions / "old.trajectory.jsonl"
    dead.write_text("x")
    import os
    import time
    stamp = time.time() - (gc.KEEP_TRAJECTORY_DAYS + 1) * 86400
    os.utime(dead, (stamp, stamp))
    monkeypatch.setattr(sys, "argv", ["gc_sessions.py"])

    gc.main()

    out = capsys.readouterr().out
    assert "trajectory.jsonl: 1 files" in out
    assert "freed 1 files" in out or "would free 1 files" not in out
    assert not dead.exists()


def test_a_far_future_clock_is_refused_not_obeyed(monkeypatch, tmp_path):
    """The agent-E incident (#930): a simulation passed a synthetic 2027
    timestamp against the real default SESSIONS_DIR and every file was stale
    by definition. The sweep must refuse such clocks loudly instead."""
    import time as _time
    sessions = _point_dirs(monkeypatch, tmp_path)
    f = sessions / "recent.jsonl"
    f.write_text("x")  # mtime = now

    try:
        gc.gc_sessions_dir(_time.time() + 86400 * 365, False)
    except ValueError as exc:
        assert "allow_future" in str(exc)
    else:
        raise AssertionError("far-future clock must be refused")
    assert f.exists()


def test_negative_retention_env_is_rejected_at_import(monkeypatch, tmp_path):
    """GC_KEEP_*=-1 would make 'older than cutoff' true for files that do not
    exist yet; the module must die at load, not run."""
    import importlib.util

    monkeypatch.setenv("GC_KEEP_TRAJECTORY_DAYS", "-1")
    spec = importlib.util.spec_from_file_location(
        "kcnyu_gc_sessions_neg", ROOT / "ops" / "host" / "gc_sessions.py")
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except SystemExit as exc:
        assert "negative" in str(exc)
    else:
        raise AssertionError("negative retention must abort the module")


def test_tmp_gc_expires_only_old_dated_bundles(monkeypatch, tmp_path):
    import os
    import time

    _point_dirs(monkeypatch, tmp_path)
    now = time.time()
    old = now - (gc.KEEP_TMP_DAYS + 1) * 86400
    dead = gc.WORKSPACE_TMP / 'brief-context-2026-08-01'
    fresh_child = gc.WORKSPACE_TMP / 'brief-context-2026-08-02'
    unknown = gc.WORKSPACE_TMP / 'polygon-prev-close'
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'keep').write_text('valuable')
    linked = gc.WORKSPACE_TMP / 'brief-context-2026-08-03'
    linked.symlink_to(outside, target_is_directory=True)
    nested_link = gc.WORKSPACE_TMP / 'brief-context-2026-08-04'
    for directory in [dead, fresh_child, unknown, nested_link]:
        directory.mkdir()
        (directory / 'core.json').write_text('{}')
        os.utime(directory / 'core.json', (old, old))
    (nested_link / 'outside').symlink_to(outside, target_is_directory=True)
    for directory in [dead, fresh_child, unknown, nested_link, outside]:
        os.utime(directory, (old, old))
    (fresh_child / 'reference.json').write_text('new')
    os.utime(fresh_child, (old, old))
    assert gc.gc_workspace_tmp(now, True) == (1, 2)
    assert dead.exists()
    assert gc.gc_workspace_tmp(now, False) == (1, 2)
    assert not dead.exists()
    assert all(p.exists() for p in [fresh_child, unknown, linked, nested_link])
    assert (outside / 'keep').read_text() == 'valuable'


def test_tmp_gc_refuses_a_future_clock(monkeypatch, tmp_path):
    import time

    _point_dirs(monkeypatch, tmp_path)
    fresh = gc.WORKSPACE_TMP / 'brief-context-2026-08-01'
    fresh.mkdir()
    try:
        gc.gc_workspace_tmp(time.time() + 86400, False)
    except ValueError as exc:
        assert 'future clock' in str(exc)
    else:
        raise AssertionError('future clock must be refused')
    assert fresh.exists()


def test_tmp_gc_prunes_bounded_runtime_subdirs_safely(monkeypatch, tmp_path):
    import os
    import time

    _point_dirs(monkeypatch, tmp_path)
    now = time.time()
    old_15d = now - (gc.KEEP_TMP_DAYS + 1) * 86400
    old_35d = now - (gc.KEEP_POLYGON_CACHE_DAYS + 5) * 86400

    # polygon-prev-close: >30d dated json/lock pruned; 15d dated & non-dated kept; dir kept
    poly = gc.WORKSPACE_TMP / "polygon-prev-close"
    poly.mkdir()
    poly_old_json = poly / "2026-08-21.json"
    poly_old_lock = poly / "2026-08-21.lock"
    poly_mid_json = poly / "2026-12-10.json"
    poly_other = poly / "index.json"
    for p, ts in ((poly_old_json, old_35d), (poly_old_lock, old_35d),
                  (poly_mid_json, old_15d), (poly_other, old_35d)):
        p.write_text("{}")
        os.utime(p, (ts, ts))

    # compute-receipts: >14d cr-*.json pruned; recent kept; dir kept
    cr = gc.WORKSPACE_TMP / "compute-receipts"
    cr.mkdir()
    cr_old = cr / "cr-002e3bda3b46c49a.json"
    cr_new = cr / "cr-ff5d8663a7b918d0.json"
    cr_old.write_text("{}")
    cr_new.write_text("{}")
    os.utime(cr_old, (old_15d, old_15d))

    # intraday-packets & report-packets: fully old child dir pruned; dir with fresh child kept
    ip = gc.WORKSPACE_TMP / "intraday-packets"
    ip_old_dir = ip / "us-old123"
    ip_mixed_dir = ip / "us-mixed456"
    ip_old_dir.mkdir(parents=True)
    ip_mixed_dir.mkdir(parents=True)
    (ip_old_dir / "packet.json").write_text("{}")
    os.utime(ip_old_dir / "packet.json", (old_15d, old_15d))
    os.utime(ip_old_dir, (old_15d, old_15d))
    (ip_mixed_dir / "old.json").write_text("{}")
    os.utime(ip_mixed_dir / "old.json", (old_15d, old_15d))
    (ip_mixed_dir / "fresh.json").write_text("{}")

    rp = gc.WORKSPACE_TMP / "report-packets"
    rp.mkdir()
    rp_old_file = rp / "hk-old.md"
    rp_old_file.write_text("hi")
    os.utime(rp_old_file, (old_15d, old_15d))

    # Dry run deletes nothing
    n_dry, _ = gc.gc_workspace_tmp(now, True)
    assert n_dry == 5
    assert poly_old_json.exists() and cr_old.exists() and ip_old_dir.exists() and rp_old_file.exists()

    # Apply deletes only eligible entries
    n_real, _ = gc.gc_workspace_tmp(now, False)
    assert n_real == 5
    assert not poly_old_json.exists() and not poly_old_lock.exists()
    assert poly.is_dir() and poly_mid_json.exists() and poly_other.exists()
    assert not cr_old.exists() and cr.is_dir() and cr_new.exists()
    assert not ip_old_dir.exists() and ip.is_dir() and ip_mixed_dir.is_dir()
    assert not rp_old_file.exists() and rp.is_dir()
