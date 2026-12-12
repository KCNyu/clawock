from clawock.adapters.mobile import render_holdings_table
from clawock.visual_width import columns, truncate, vw
from ops.host.cron_token_audit import format_lines


def test_headers_data_rules_and_long_names_share_display_cells():
    assert truncate("ABC港股", 6) == "ABC港"
    for rule in ("─", "-"):
        lines = columns([("时间", "任务", "星期"), ("09:00", "港股开盘", "周一"),
                         ("12:00", "dreaming review", "Mon")], (5, 8, 0), rule=rule)
        assert len(set(map(vw, lines))) == 1
        assert lines[1] == rule * 28
        for line, name, day in zip(lines[:1] + lines[2:], ("任务", "港股开盘", "dreaming review"),
                                   ("星期", "周一", "Mon")):
            assert vw(line[:line.index(name)]) == 7
            assert vw(line[:line.index(day)]) == 24


def test_token_audit_mixed_jobs_and_marks():
    lines = format_lines([dict(job="港股开盘", state="regressed", total_tokens=1000),
                          dict(job="dreaming review", state="ok", total_tokens=2)])
    assert len(set(map(vw, lines))) == 1
    assert len({vw(line.split("tokens")[0]) for line in lines}) == 1
    assert [vw(line[:line.index(job)]) for job, line in zip(("港股", "dreaming"), lines)] == [3, 3]


def test_raw_mobile_table_has_matching_stops():
    lines = render_holdings_table([dict(code=name, shares=2, cost=1, price=2)
                                   for name in ("港股", "TEST")], "HKD")
    assert len(set(map(vw, lines))) == 1
    assert len({tuple(vw(line[:i]) for i, ch in enumerate(line) if ch == "|")
                for line in lines}) == 1
