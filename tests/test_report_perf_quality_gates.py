"""CI regression & threshold gates for report latency, caching, and quality hygiene."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from clawock.harness import chat_card, report_postflight, validation
from clawock.market_data import peer_scan
from clawock.reporting import brief, evidence, run
from clawock.reporting.researchers import base as res_base, mcode as res_mcode
from clawock.reporting.writers import build_prompt
from clawock.reporting.writers.base import WriteRequest
from clawock.reporting.writers.contract import NormalizedUsage
from clawock.reporting.writers.fake import FakeWriter


def test_normalized_usage_computes_cache_hit_pct():
    nu = NormalizedUsage.from_raw(
        {"inputTokens": 236, "outputTokens": 100, "cacheReadTokens": 14336, "totalTokens": 14672},
        model="minimax_api/MiniMax-M3.1-Flash",
    )
    assert nu.cache_hit_pct == 98.4
    assert nu.to_dict()["cache_hit_pct"] == 98.4
    assert nu.cost_usd_list is not None and nu.cost_usd_list > 0

    zero = NormalizedUsage.from_raw({})
    assert zero.cache_hit_pct == 0.0


def test_researcher_uses_static_system_prompt_and_static_prefix_first(tmp_path, monkeypatch):
    seen: list[tuple[list[str], str]] = []

    def fake_run(cmd, *, input, **_kw):
        seen.append((cmd, input))
        payload = [
            {
                "key": "r1",
                "title": "Test catalyst",
                "publisher": "Reuters",
                "published_at": "2026-12-16 10:00",
                "url": "https://example.invalid/1",
            }
        ]
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"status": "succeeded", "output": json.dumps(payload), "usage": {}}),
            stderr="",
        )

    monkeypatch.setattr(res_mcode.subprocess, "run", fake_run)
    ctx_path = tmp_path / "packet" / "context.json"
    ctx_path.parent.mkdir()
    ctx_path.write_text("{}", encoding="utf-8")

    req1 = res_base.ResearchRequest(
        workspace=tmp_path,
        context_file=ctx_path,
        market="us",
        phase="open",
        brief="DIGEST_A",
        focus=("RKLX",),
        max_steps=4,
        max_records=4,
        model="minimax/MiniMax-M3.1-Flash",
        effort="low",
        options={"mcode": "mcode"},
    )
    req2 = res_base.ResearchRequest(
        workspace=tmp_path,
        context_file=ctx_path,
        market="us",
        phase="close",
        brief="DIGEST_B_DIFFERENT",
        focus=("RKLX",),
        max_steps=4,
        max_records=4,
        model="minimax/MiniMax-M3.1-Flash",
        effort="low",
        options={"mcode": "mcode"},
    )
    res_mcode.McodeResearcher().run(req1)
    res_mcode.McodeResearcher().run(req2)

    cmd1, prompt1 = seen[0]
    cmd2, prompt2 = seen[1]
    assert "--system-prompt-file" in cmd1
    sys_file = Path(cmd1[cmd1.index("--system-prompt-file") + 1])
    assert sys_file.read_text(encoding="utf-8") == res_mcode.RESEARCHER_SYSTEM_PROMPT
    assert cmd2[cmd2.index("--system-prompt-file") + 1] == str(sys_file)

    marker = "## 本档摘要"
    assert prompt1.split(marker, 1)[0] == prompt2.split(marker, 1)[0]
    assert prompt1.endswith("DIGEST_A") and prompt2.endswith("DIGEST_B_DIFFERENT")


def test_dynamic_research_scaling_and_compact_digest():
    assert run._scaled_research_budget(0, configured_steps=8, configured_max_records=8) == (0, 0)
    assert run._scaled_research_budget(1, configured_steps=8, configured_max_records=8) == (6, 4)
    assert run._scaled_research_budget(1, configured_steps=4, configured_max_records=3) == (4, 3)
    assert run._scaled_research_budget(2, configured_steps=8, configured_max_records=8) == (6, 6)
    assert run._scaled_research_budget(3, configured_steps=8, configured_max_records=8) == (8, 8)
    assert run._scaled_research_budget(
        1, configured_steps=10, configured_max_records=12, explicit_steps=True, explicit_records=True
    ) == (10, 12)

    ctx = {
        "market": "us",
        "phase": "open",
        "date": "2026-12-16",
        "anomalies": [{"ticker": "RKLX", "move_pct": -14.46, "reason": "跳空/异动"}],
        "peer_scan": {"RKLX": {"theme": "商业航天", "anchor_ticker": "RKLB"}},
        "live_information": {
            "summary": {
                "RKLX": [{"title": "8-K Filing Items 7.01", "url": "https://example.invalid/8k"}]
            }
        },
    }
    digest = run._research_digest(ctx)
    assert len(digest) < 500
    assert "RKLX -14.46%" in digest
    assert "8-K Filing Items 7.01" in digest
    assert "请勿重复收录" in digest


def test_coordinated_negated_reduce_avoids_false_positive_without_weakening_gate():
    from action_examples import refusal
    ctx = {"holding_policies": {"SPCH": {"forbid_reduce_advice": True}}}
    assert not refusal("SPCH 属于禁减仓名单，不提出减仓、砍仓或止损建议。")
    assert not refusal("SPCH 按策略无需减仓或止损动作。")
    assert validation.check_plan_consistency("SPCH 建议减仓、砍仓或止损。", ctx)
    assert validation.check_plan_consistency("SPCH 不再观望，建议止损。", ctx)


def test_brief_deduplicates_research_and_avoids_near_ticker_trap():
    ctx = {
        "context_id": "ctx-gate",
        "market": "us",
        "phase": "open",
        "date": "2026-12-16",
        "prose_claims_version": 1,
        "holdings": {
            "RKLX": {"ticker": "RKLX", "shares": 30, "current_price": 7.75, "today_change_pct": -14.4592},
        },
        "anomalies": [{"ticker": "RKLX", "move_pct": -14.46, "reason": "跳空/异动"}],
        "mover_news": {"tickers": {"RKLX": {"status": "no_recent_filing"}}},
        "live_information": {
            "summary": {
                "RKLX": [
                    {
                        "title": "Intuitive Machines Cratered by 67% Over 6 Months",
                        "cite": "《Intuitive Machines Cratered by 67% Over 6 Months》（Yahoo，2026-12-16）",
                        "url": "https://example.invalid/im",
                        "published_at": "2026-12-16",
                        "stale": False,
                    }
                ]
            }
        },
        "research": {
            "dup_live": {
                "title": "Intuitive Machines Cratered by 67% Over 6 Months",
                "publisher": "Yahoo",
                "published_at": "2026-12-16",
                "url": "https://example.invalid/im",
            },
            "rklx_deal": {
                "title": "Rocket Lab Lands $591M Viasat Deal",
                "publisher": "Motley Fool",
                "published_at": "2026-12-16 09:00",
                "url": "https://example.invalid/viasat",
            },
            "macro_yield": {
                "title": "US 10-year Treasury yield holds at 4.84%",
                "publisher": "Bloomberg",
                "published_at": "2026-12-16 08:30",
                "url": "https://example.invalid/10y",
            },
        },
    }
    catalog = evidence.build_catalog(ctx)
    text = brief.build_brief(ctx, catalog, market="us", phase="open", budget=3800)
    assert "勿写在「近」字后" not in text
    assert "近 240 分钟" not in text
    # Live-duplicated research record is filtered out; hoisted ticker research is not repeated below.
    assert "{{research.dup_live}}" not in text
    assert text.count("{{research.rklx_deal}}") == 1
    assert text.count("{{research.macro_yield}}") == 1


def test_verified_prepublish_requires_exact_context_and_book_sha(tmp_path, monkeypatch):
    book = tmp_path / "portfolio.json"
    book.write_bytes(b'{"v": 1}')
    tmp_dir = tmp_path / "memory" / ".tmp"
    pkt = tmp_dir / "report-packets" / "us-abc123def456"
    pkt.mkdir(parents=True)

    monkeypatch.setattr(report_postflight, "WS", tmp_path)
    monkeypatch.setattr(report_postflight, "TMP", tmp_dir)
    monkeypatch.setattr(report_postflight, "book_path", lambda _ws: book)
    monkeypatch.setattr(report_postflight, "dashboard_publication_state", lambda _ws: "published")

    good_sha = hashlib.sha256(book.read_bytes()).hexdigest()
    receipt = pkt / "prepublish.json"
    receipt.write_text(
        json.dumps({"context_id": "abc123def456", "portfolio_sha256": good_sha, "ok": True}),
        encoding="utf-8",
    )
    assert report_postflight._verified_prepublish("us", "abc123def456") == (
        True,
        "data-plane only (dashboard=published; overlapped)",
    )

    # Book changed after prepublish -> must NOT reuse receipt (fail-closed)
    book.write_bytes(b'{"v": 2}')
    assert report_postflight._verified_prepublish("us", "abc123def456") is None

    # Restore book, but prepublish failed -> must NOT reuse receipt
    book.write_bytes(b'{"v": 1}')
    receipt.write_text(
        json.dumps({"context_id": "abc123def456", "portfolio_sha256": good_sha, "ok": False}),
        encoding="utf-8",
    )
    assert report_postflight._verified_prepublish("us", "abc123def456") is None

    # Wrong context_id -> must NOT reuse receipt
    receipt.write_text(
        json.dumps({"context_id": "other0000000", "portfolio_sha256": good_sha, "ok": True}),
        encoding="utf-8",
    )
    assert report_postflight._verified_prepublish("us", "abc123def456") is None

    # Dashboard state not published -> must NOT reuse receipt
    receipt.write_text(
        json.dumps({"context_id": "abc123def456", "portfolio_sha256": good_sha, "ok": True}),
        encoding="utf-8",
    )
    monkeypatch.setattr(report_postflight, "dashboard_publication_state", lambda _ws: "publish_failed")
    assert report_postflight._verified_prepublish("us", "abc123def456") is None


def test_peer_scan_prefetch_and_finalize_matches_collect(tmp_path, monkeypatch):
    mem = tmp_path / "memory"
    mem.mkdir()
    (mem / "peer-map.json").write_text(
        json.dumps(
            {
                "holdings": {
                    "RKLX": {
                        "theme": "商业航天",
                        "listed_peers": [
                            {"ticker": "BKSY", "name": "BlackSky", "region": "us"},
                        ],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(peer_scan, "WS", tmp_path)
    monkeypatch.setattr(peer_scan, "suggest_auto_peers", lambda *_a, **_kw: [])
    monkeypatch.setattr(
        peer_scan,
        "_run_fetch",
        lambda _req: SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"peers": {"BKSY": {"pct_1d": 2.5, "pct_5d": 5.0}}}),
            stderr="",
        ),
    )

    before_pf = {
        "last_updated": "2026-12-16T22:00:00+08:00",
        "portfolios": {
            "us_stocks": {
                "holdings": [
                    {
                        "ticker": "RKLX",
                        "shares": 30,
                        "prev_close": 10.0,
                        "current_price": 9.9,
                        "today_change_pct": -1.0,
                    }
                ]
            }
        },
    }
    fresh_pf = {
        "last_updated": "2026-12-16T22:33:00+08:00",
        "portfolios": {
            "us_stocks": {
                "holdings": [
                    {
                        "ticker": "RKLX",
                        "shares": 30,
                        "prev_close": 10.0,
                        "current_price": 8.554,
                        "today_change_pct": -14.46,
                    }
                ]
            }
        },
    }
    prefetched = peer_scan.prefetch_quotes(before_pf, log=lambda _m: None, legs=("us_stocks",))
    finalized = peer_scan.finalize_rows(prefetched, fresh_pf, log=lambda _m: None, legs=("us_stocks",))
    direct = peer_scan.collect(fresh_pf, log=lambda _m: None, legs=("us_stocks",))
    assert finalized == direct
    assert finalized["RKLX"]["self_pct_1d"] == -14.46


@pytest.mark.parametrize("split", [True, False], ids=["runtime", "standalone"])
def test_pipeline_emits_stage_timings_and_prepublish_event(tmp_path, monkeypatch, split):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    root = tmp_path / "runtime" if split else checkout
    if split:
        monkeypatch.setenv("CLAWOCK_WORKSPACE", str(root))
    else:
        monkeypatch.delenv("CLAWOCK_WORKSPACE", raising=False)
    monkeypatch.delenv("CLAWOCK_DATA_DIR", raising=False)
    monkeypatch.setenv("CLAWOCK_DATA_PLANE_ONLY", "1")
    tmp = root / "memory" / ".tmp"
    packet = tmp / "report-packets" / "us-cid123456789"
    packet.mkdir(parents=True)
    book = root / "portfolio.json"
    book.write_bytes(b'{"portfolios": {}}')
    final = packet / "report-prose.md"
    (packet / "context.json").write_text(
        json.dumps(
            {
                "context_id": "cid123456789",
                "market": "us",
                "phase": "open",
                "date": "2026-12-16",
                "holdings": {"RKLX": {"ticker": "RKLX", "current_price": 7.75}},
            }
        ),
        encoding="utf-8",
    )

    builds = []

    def publish(ws):
        builds.append(ws)
        status = ws / run._harness_common.DASHBOARD_BUILD_STATUS
        status.parent.mkdir(exist_ok=True)
        status.write_text(json.dumps({"build_ok": True, "publish_ok": True}))
        return True, "ok"

    monkeypatch.setattr(run._harness_common, "rebuild_dashboard", publish)

    def fake_clawock(_args, argv, _timeout):
        assert run._workspace(_args) == checkout
        child_root = Path(argv[argv.index("--workspace") + 1])
        assert child_root == root
        if argv[:2] == ["report", "prepare"]:
            return (
                0,
                {
                    "status": "ok",
                    "context_id": "cid123456789",
                    "context": {"complete": True, "prose_path": str(final)},
                },
                "",
            )
        # Postflight imports these once inside the selected child workspace.
        monkeypatch.setattr(report_postflight, "WS", child_root)
        monkeypatch.setattr(report_postflight, "TMP", child_root / "memory" / ".tmp")
        assert report_postflight._verified_prepublish("us", "cid123456789") == (
            True, "data-plane only (dashboard=published; overlapped)"
        )
        return 0, {"status": "warn", "delivery": {"wechat_sent": True}}, ""

    class OkWriter(FakeWriter):
        def generate(self, request: WriteRequest):
            return self._draft(request, "现价 {{holdings.RKLX.current_price}}", "s1")

    monkeypatch.setattr(run, "_clawock", fake_clawock)
    monkeypatch.setattr(run, "get_writer", lambda _name: OkWriter())
    args = SimpleNamespace(
        job="美股开盘报告",
        writer="fake",
        workspace=checkout,
        ledger=tmp_path / "runs.jsonl",
        mcode="mcode",
        openclaw="openclaw",
        openclaw_agent="rick",
        openclaw_session_key=None,
        model="minimax/MiniMax-M3.1-Flash",
        effort="low",
        prompt_mode="work",
        permission="full",
        timeout=30,
        max_steps=3,
        budget=3800,
        dry_run=False,
        tag="t-overlap",
        no_brief=False,
        single_shot=True,
        mcode_ptc=False,
        system_prompt="persona",
        research="none",
        research_policy="none",
        authoring_mode="strict",
    )
    assert run._pipeline(args, {"market": "us", "phase": "open"}, "t-overlap") == 0
    rows = [json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()]
    events = {r["event"]: r for r in rows}
    assert "elapsed_s" in events["prepare"]
    assert "elapsed_s" in events["submit"]
    assert events["prepublish"]["ok"] is True
    assert builds == [root]
    assert (packet / "prepublish.json").is_file()
    assert json.loads((packet / "prepublish.json").read_text())["ok"] is True


def test_prose_markdown_never_emits_triple_newlines_or_blank_after_heading():
    text = "▎情绪面\n\n第一行。\n\n\n▎技术面\n\n第二行。\n\n▎操作建议\n\n第三行。\n"
    out = chat_card.prose_markdown(text)
    assert "\n\n\n" not in out
    assert "**情绪面**\n第一行。" in out
    assert "**技术面**\n第二行。" in out
    assert "**操作建议**\n第三行。" in out


def test_writer_static_prefix_invariant_across_slots(tmp_path):
    rules = tmp_path / "skills" / "_shared"
    rules.mkdir(parents=True)
    (rules / "report-writer-rules.md").write_text("RULES", encoding="utf-8")
    (rules / "report-analysis-us.md").write_text("US_RULES", encoding="utf-8")
    b1 = tmp_path / "b1.md"
    b2 = tmp_path / "b2.md"
    b1.write_text("BRIEF_1", encoding="utf-8")
    b2.write_text("BRIEF_2", encoding="utf-8")
    p1 = build_prompt(
        WriteRequest(
            workspace=tmp_path,
            context_file=tmp_path / "c.json",
            evidence_file=tmp_path / "e.json",
            prose_out=tmp_path / "p.md",
            data_refs_out=tmp_path / "r.json",
            market="us",
            phase="open",
            job="美股开盘报告",
            brief=b1,
            single_shot=True,
        ),
        writer_name="mcode",
    )
    p2 = build_prompt(
        WriteRequest(
            workspace=tmp_path,
            context_file=tmp_path / "c.json",
            evidence_file=tmp_path / "e.json",
            prose_out=tmp_path / "p.md",
            data_refs_out=tmp_path / "r.json",
            market="us",
            phase="close",
            job="美股收盘报告",
            brief=b2,
            single_shot=True,
        ),
        writer_name="mcode",
    )
    assert p1.split("## 当前任务", 1)[0] == p2.split("## 当前任务", 1)[0]
