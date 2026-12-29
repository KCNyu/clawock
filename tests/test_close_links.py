from datetime import datetime
from types import SimpleNamespace

from clawock.harness import close_links


def test_close_default_is_scoped_and_does_not_wait(tmp_path, monkeypatch):
    calls = []
    args = SimpleNamespace(research="mcode", research_policy="anomaly_only", dry_run=False)
    monkeypatch.delenv("CLAWOCK_EXA_CLOSE", raising=False)
    monkeypatch.setattr(close_links.Thread, "start", lambda self: calls.append(self.daemon))
    for phase in ("open", "mid", "pm"):
        assert close_links.start(args, "hk", phase, tmp_path) is not None
    assert close_links.start(args, "hk", "intraday", tmp_path) is None
    for market in ("us", "hk"):
        q = close_links.start(args, market, "close", tmp_path)
        assert close_links.collect(q, {}) == ([], {"status": "not_ready"})
    args.dry_run = True
    assert close_links.start(args, "hk", "close", tmp_path) is None
    args.dry_run = False
    args.research_policy = "none"
    assert close_links.start(args, "hk", "close", tmp_path) is None
    args.research_policy = "always"
    monkeypatch.setenv("CLAWOCK_EXA_CLOSE", "0")
    assert close_links.start(args, "us", "close", tmp_path) is None
    assert calls == [True] * 5


def test_public_provider_failure_is_isolated(tmp_path, monkeypatch):
    args = SimpleNamespace(research="mcode", dry_run=False)
    monkeypatch.delenv("CLAWOCK_EXA_CLOSE", raising=False)
    calls = []

    def fail(query, **kwargs):
        calls.append((query, kwargs))
        raise TimeoutError("private details")

    monkeypatch.setattr(close_links.web_search, "run_exa", fail)
    monkeypatch.setattr(close_links.Thread, "start", lambda self: self.run())
    q = close_links.start(args, "hk", "close", tmp_path)
    links, stats = close_links.collect(q, {"market": "hk"})
    query, domains = close_links.TOPICS["hk"]
    assert calls == [(query, {"workspace": tmp_path, "domains": domains, "days": 1})]
    assert not links and stats["reason"] == "TimeoutError"
    assert close_links.prompt(links) == ""


def test_session_and_origin_checks_before_research():
    url = "https://www.reuters.com/news/"
    ctx = {"market": "us", "prose_claims_version": 2, "date": "2026-12-29", "session_date": "2026-12-28",
           "live_information": {"summary": {"x": [{"url": url + "seen"}]}}}
    row = {"published_at": "2026-12-28T20:02:00+00:00", "publisher": "www.reuters.com",
           "title": "untrusted text", "url": url + "new"}
    q = close_links.Batch()
    rows = [row, row, dict(row, url=url + "after", published_at="2026-12-28T21:01:00Z"),
             dict(row, url=url + "seen"), dict(row, url="https://reuters.com.evil.org/x"),
            dict(row, url=url + "old", published_at="2026-12-28T01:00:00Z"),
            dict(row, url=url + "2026/12/20/bad")]
    for i, item in enumerate(rows[2:]):
        item["title"] = f"independent story {i}"
    q.put(("ok", None, rows, 0.4))
    links, stats = close_links.collect(q, ctx)
    assert stats["dated"] == len(rows)
    assert links == [("2026-12-28T15:02:00-05:00", url + "new")]
    assert "untrusted" not in close_links.prompt(links)


def test_slow_response_is_discarded(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAWOCK_EXA_CLOSE", raising=False)
    monkeypatch.setattr(close_links, "time", SimpleNamespace(monotonic=iter((0, 0, 7)).__next__))
    monkeypatch.setattr(close_links.Thread, "start", lambda self: self.run())
    monkeypatch.setattr(close_links.web_search, "run_exa", lambda *a, **kw: ("ok", None, [{}]))
    args = SimpleNamespace(research="mcode", dry_run=False)
    q = close_links.start(args, "us", "close", tmp_path)
    links, stats = close_links.collect(q, {"market": "us"})
    assert not links and stats["status"] == "late"


def test_overnight_attaches_only_fresh_dated_records_and_preserves_peers():
    from clawock import prose_claims

    q = close_links.Batch()
    url = "https://www.cnbc.com/news/"
    row = dict(title="Bond market update", url=url+"1", published_at="2026-12-28T17:50:00Z")
    q.put(("ok", None, [row, dict(row, url=url+"4", title="Stock up 9%"),
                         dict(row, url=url+"2", title="Other", published_at="2026-12-28T14:32:00Z"),
                         dict(row, url=url+"3", title="Later", published_at="2026-12-28T18:11:00Z")], 0.4))
    q.put(("unavailable", "HTTP 429", [], 1.5))
    ctx = dict(market="us", information={"market_flashes": [{"title": "Earlier"}]},
               information_full={}, prose_claims_version=2)
    now = datetime.fromisoformat("2026-12-29T02:03:00+08:00")
    close_links.attach_intraday(q, ctx, now, "2026-12-28")
    assert ctx["information"]["market_flashes"] == [{"title": "Earlier"}]
    item, = ctx["information"]["exa"]
    assert item["url"] == row["url"]
    assert ctx["information_full"]["exa_status"]["reason"] == "HTTP 429"
    renderer = prose_claims.ClaimRenderer(ctx)
    body = renderer.render("[[/ctx/information/exa/0|cite]]", "报告")
    assert "Bond market update" in body and "2026-12-28" in body
    assert not renderer.blocking_issues


def test_global_rollback_and_overnight_budget(tmp_path, monkeypatch):
    args = SimpleNamespace(cron_job="us-overnight")
    monkeypatch.setenv("CLAWOCK_EXA_AUTO", "0")
    assert close_links.start(args, "us", "overnight", tmp_path) is None
    monkeypatch.setenv("CLAWOCK_EXA_AUTO", "1")
    monkeypatch.delenv("CLAWOCK_EXA_CLOSE", raising=False)
    monkeypatch.setattr(close_links.Thread, "start", lambda self: self.run())
    monkeypatch.setattr(close_links, "Event", lambda: SimpleNamespace(
        is_set=lambda: False, wait=lambda _: False, set=lambda: None))
    monkeypatch.setattr(close_links.web_search, "run_exa", lambda *a, **kw: ("empty", None, []))
    assert close_links.start(args, "us", "overnight", tmp_path).qsize() == 4
