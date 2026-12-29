from queue import SimpleQueue
from types import SimpleNamespace

from clawock.harness import close_links


def test_close_default_is_scoped_and_does_not_wait(tmp_path, monkeypatch):
    calls = []
    args = SimpleNamespace(research="mcode", research_policy="anomaly_only", dry_run=False)
    monkeypatch.delenv("CLAWOCK_EXA_CLOSE", raising=False)
    monkeypatch.setattr(close_links.Thread, "start", lambda self: calls.append(self.daemon))
    for phase in ("open", "mid", "pm"):
        assert close_links.start(args, "hk", phase, tmp_path) is None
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
    assert calls == [True, True]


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
    ctx = {"market": "us", "date": "2026-12-29", "session_date": "2026-12-28",
           "live_information": {"summary": {"x": [{"url": url + "seen"}]}}}
    row = {"published_at": "2026-12-28T20:02:00+00:00", "publisher": "www.reuters.com",
           "title": "untrusted text", "url": url + "new"}
    q = SimpleQueue()
    rows = [row, row, dict(row, url=url + "after", published_at="2026-12-28T21:01:00Z"),
             dict(row, url=url + "seen"), dict(row, url="https://reuters.com.evil.org/x"),
            dict(row, url=url + "old", published_at="2026-12-28T01:00:00Z"),
            dict(row, url=url + "2026/12/20/bad")]
    q.put(("ok", None, rows, 0.4))
    links, stats = close_links.collect(q, ctx)
    assert stats["dated"] == len(rows)
    assert links == [("2026-12-28T15:02:00-05:00", url + "new")]
    assert "untrusted" not in close_links.prompt(links)


def test_slow_response_is_discarded(tmp_path, monkeypatch):
    from itertools import count

    monkeypatch.delenv("CLAWOCK_EXA_CLOSE", raising=False)
    monkeypatch.setattr(close_links, "time", SimpleNamespace(monotonic=count(0, 7).__next__))
    monkeypatch.setattr(close_links.Thread, "start", lambda self: self.run())
    monkeypatch.setattr(close_links.web_search, "run_exa", lambda *a, **kw: ("ok", None, [{}]))
    args = SimpleNamespace(research="mcode", dry_run=False)
    q = close_links.start(args, "us", "close", tmp_path)
    links, stats = close_links.collect(q, {"market": "us"})
    assert not links and stats["status"] == "late"
