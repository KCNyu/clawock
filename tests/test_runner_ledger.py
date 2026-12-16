import json

from clawock.automation.runner_ledger import attempts


def test_attempts_interleaved_midnight_and_inflight(tmp_path):
    path = tmp_path / "ledger"
    assert not list(attempts(path, "job"))
    rows = [
        ("a", "start", 15),
        ("b", "start", 15),
        ("b", "skip", 15),
        ("c", "start", 16),
        ("a", "end", 16),
    ]
    path.write_text("null\n" + "".join(
        json.dumps(dict(job="job", tag=tag, event=event, ts=f"2026-12-11T{h}:00:00Z")) + "\n"
        for tag, event, h in rows
    ) + '{"partial":')
    assert not list(attempts(path, "other"))
    a, c = attempts(path, "job")
    assert a[0] == "a" and a[2][0].hour == 16
    assert c[0] == "c" and c[2] is None
    (local,) = attempts(path, "job", day="2026-12-11")
    assert local[0] == "a" and local[2] is None
