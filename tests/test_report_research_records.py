"""Research records: agent findings that postflight can cite."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from clawock import cli, prose_claims, research_records
from clawock.harness import pipeline, report_postflight
from clawock.reporting import evidence, research, run
from clawock.reporting.brief import build_brief
from clawock.reporting.researchers.fake import FakeResearcher
from clawock.reporting.writers.fake import FakeWriter


def _context(research_rows=None) -> dict:
    ctx = {
        "market": "hk",
        "phase": "pm",
        "date": "2026-12-11",
        "status": "ok",
        "needs_risk_section": False,
        "holdings": {
            "00100": {
                "ticker": "00100",
                "shares": 10,
                "current_price": 214.4,
                "today_change_pct": 15.02,
            }
        },
        "anomalies": [{"ticker": "00100", "move_pct": 15.02, "reason": "跳空"}],
    }
    if research_rows is not None:
        ctx["research"] = research_rows
    return ctx


def _record(**overrides) -> dict:
    row = {
        "title": "南向资金连续 7 日净买入、合计逾 23 亿港元",
        "publisher": "同花顺财经",
        "published_at": "2026-12-11",
        "url": "https://example.invalid/northbound",
    }
    row.update(overrides)
    return row


def test_normalise_accepts_a_list_or_a_records_envelope_and_drops_uncitable():
    payload = {
        "records": [
            _record(),
            {"title": "只有标题没有出处"},
            {"publisher": "没有标题"},
        ]
    }
    records = research.normalise(payload)
    # A title-only key cannot be a semantic ID (placeholders are ASCII), so an
    # unnamed record falls back to record_<n>; the researcher should send a key.
    assert list(records) == ["record_1"]
    assert records["record_1"]["publisher"] == "同花顺财经"
    keyed = research.normalise({"records": [_record(key="southbound_net_buy")]})
    assert list(keyed) == ["southbound_net_buy"]
    with pytest.raises(research.ResearchError):
        research.normalise({"records": [{"title": "只有标题没有出处"}]})


def test_catalog_exposes_one_cite_token_per_record_and_no_leaf_ids():
    ctx = _context({"southbound": _record()})
    catalog = evidence.build_catalog(ctx)
    assert "research.southbound" in catalog
    assert catalog["research.southbound"]["token"] == "[[/ctx/research/southbound|cite]]"
    assert "南向资金" in catalog["research.southbound"]["value"]
    assert not [ident for ident in catalog if ident.startswith("research.southbound.")]


def test_research_cite_carries_the_reading_as_a_quotation():
    ctx = _context({"southbound": _record()})
    renderer = prose_claims.ClaimRenderer(ctx)
    rendered = renderer.render(
        "南向资金 [[/ctx/research/southbound|cite]]，构成流动性背景。", "报告"
    )
    assert "南向资金连续 7 日净买入、合计逾 23 亿港元" in rendered
    assert "同花顺财经" in rendered
    assert renderer.issues == []


def test_brief_prints_the_record_as_a_cite_token():
    ctx = _context({"southbound": _record()})
    catalog = evidence.build_catalog(ctx)
    brief = build_brief(ctx, catalog, market="hk", phase="pm", budget=3800)
    assert "外部研究事实" in brief
    assert "{{research.southbound}}" in brief
    assert "同花顺财经" in brief


def test_a_record_without_a_publisher_is_not_offered_to_the_writer():
    ctx = _context({"bad": {"title": "没有出处的事实"}})
    catalog = evidence.build_catalog(ctx)
    assert "research.bad" not in catalog


def test_merge_leaves_the_generation_context_untouched():
    ctx = _context()
    merged = research.merge(ctx, {"southbound": _record()})
    assert "research" not in ctx
    assert merged["research"]["southbound"]["publisher"] == "同花顺财经"


def test_normalise_accepts_list_and_mapping_shapes_and_drops_uncitable():
    raw_list = [
        _record(key="00100_ubs_target_cut", title="瑞银降目标价至350港元", publisher="新浪财经"),
        {"key": "missing_pub", "title": "只有标题没有出处"},
        {"key": "missing_title", "publisher": "只有出处没有标题"},
        _record(key="中文键", title="无英文键的记录", publisher="财联社"),
        "not-a-dict",
    ]
    from_list = research_records.normalise(raw_list)
    assert list(from_list) == ["00100_ubs_target_cut", "record_4"]
    assert from_list["00100_ubs_target_cut"]["publisher"] == "新浪财经"

    # Idempotent on bare mapping output and on {"records": {slug: row}} envelope.
    assert research_records.normalise(from_list) == from_list
    assert research_records.normalise({"records": from_list}) == from_list

    # Mapping input preserves semantic slugs and drops uncitable or non-dict entries.
    mapping_envelope = {
        "records": {
            "00100_ubs_target_cut": _record(title="瑞银降目标价至350港元", publisher="新浪财经"),
            "no_publisher": {"title": "缺出处"},
            "no_title": {"publisher": "缺标题"},
            "bad_entry": "not-a-dict",
            "07226_hstech_auto": _record(title="汽车板块领涨港股", publisher="东方财富网"),
        }
    }
    from_mapping = research_records.normalise(mapping_envelope)
    assert list(from_mapping) == ["00100_ubs_target_cut", "07226_hstech_auto"]
    assert from_mapping["07226_hstech_auto"]["publisher"] == "东方财富网"

    # Colliding slugs after normalisation are deduplicated rather than silently overwritten.
    colliding = research_records.normalise(
        {"records": {"Foo Bar": _record(title="A"), "foo_bar": _record(title="B")}}
    )
    assert len(colliding) == 2 and "foo_bar" in colliding

    # A bare mapping whose key literally happens to be "records" is still accepted.
    literal_key = research_records.normalise({"records": _record(title="字面键名")})
    assert list(literal_key) == ["records"]

    for invalid in (
        {"records": "not-a-list-or-dict"},
        {"records": {}},
        {"records": {"only_bad": {"title": "缺出处"}}},
        {"title": "未包裹的单条记录", "publisher": "财联社"},
        "invalid",
    ):
        with pytest.raises(research_records.ResearchError):
            research_records.normalise(invalid)


def test_dump_and_load_round_trip_preserves_semantic_keys(tmp_path):
    path = tmp_path / "research.json"
    dumped = research_records.dump(
        path,
        [
            _record(key="00100_ubs_target_cut", title="瑞银降目标价至350港元", publisher="新浪财经"),
            {"key": "dropped", "title": "缺出处"},
        ],
    )
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(raw["records"], dict)
    assert list(raw["records"]) == ["00100_ubs_target_cut"]
    assert research_records.load(path) == dumped


def test_end_to_end_researcher_write_postflight_load_and_replay(tmp_path, monkeypatch, capsys):
    """Full round-trip: researcher -> run writes research.json -> postflight & replay load/merge/cite."""
    today = "2026-12-14"
    context_id = "038ace3494a8"
    tmp_dir = tmp_path / "memory" / ".tmp"
    packet = tmp_dir / "report-packets" / f"hk-{context_id}"
    packet.mkdir(parents=True)

    ctx = {
        prose_claims.FIELD: prose_claims.VERSION,
        "market": "hk",
        "phase": "pm",
        "index_direction": {"hstech_pct": 2.1},
        "date": today,
        "status": "ok",
        "context_id": context_id,
        "generated_at": f"{today}T13:33:20",
        "title": "港股午后快报",
        "raw_wechat_block": "📊 港股午后数据块\n00100 214.4 (-2.1%)",
        "commit_msg": "portfolio: 港股午后价格更新",
        "needs_risk_section": False,
        "holdings": {
            "00100": {
                "ticker": "00100",
                "shares": 10,
                "current_price": 214.4,
                "today_change_pct": -2.1,
            }
        },
        "anomalies": [{"ticker": "00100", "move_pct": -2.1, "reason": "盘中回调"}],
    }
    ctx_json = json.dumps(ctx, ensure_ascii=False)
    (packet / "context.json").write_text(ctx_json, encoding="utf-8")
    (tmp_dir / f"report-context-hk-pm-{today}.json").write_text(ctx_json, encoding="utf-8")
    final_prose = packet / "report-prose.md"

    raw_findings = [
        {
            "key": "00100_ubs_target_cut",
            "readings": [],
            "title": "瑞银降目标价至350港元",
            "publisher": "新浪财经·港股一线",
            "published_at": "2026-12-14 11:15 HKT",
            "url": "https://example.invalid/ubs",
        },
        {
            "key": "dropped_no_publisher",
            "title": "没有出处的记录会被丢弃",
        },
        {
            "key": "dropped_no_title",
            "publisher": "没有标题的记录也会被丢弃",
        },
        {
            "key": "07226_hstech_auto",
            "readings": [{"field": "index_direction/hstech_pct", "session": today, "value_pct": 2.1}],
            "title": "汽车板块领涨港股，恒生科技反弹涨超2%",
            "publisher": "东方财富网",
            "published_at": "2026-12-14 10:20 HKT",
            "url": "https://example.invalid/auto",
        },
    ]

    class SeededFakeResearcher(FakeResearcher):
        def run(self, request):
            request.options = dict(request.options, records=raw_findings)
            return super().run(request)

    class NarrativeWriter(FakeWriter):
        def generate(self, request):
            brief = request.brief.read_text(encoding="utf-8")
            assert "{{research.00100_ubs_target_cut}}" in brief
            assert "dropped_no_publisher" not in brief
            return self._draft(
                request,
                (
                    "## ▎情绪面\n"
                    "{{holdings.00100.ticker}} 报 {{holdings.00100.current_price}}，"
                    "大行观点分歧 {{research.00100_ubs_target_cut}}，"
                    "板块面看 {{research.07226_hstech_auto}}。\n\n"
                    "## ▎技术面\n量能温和。\n\n"
                    "## ▎操作建议\n继续观察，不追高。\n"
                ),
                "s1",
            )

    delivered_bodies: list[str] = []
    monkeypatch.setattr(report_postflight, "WS", tmp_path)
    monkeypatch.setattr(report_postflight, "TMP", tmp_dir)
    monkeypatch.setattr(report_postflight.trading_calendar, "closed_reason", lambda *a, **k: None)
    monkeypatch.setattr(report_postflight.trading_calendar, "hkt_today", lambda: dt.date(2026, 12, 14))
    monkeypatch.setattr(report_postflight, "slot_shipped", lambda *a, **k: False)
    monkeypatch.setattr(report_postflight, "already_delivered", lambda *a, **k: False)
    monkeypatch.setattr(report_postflight, "delivered_channels", lambda *a, **k: (False, False))
    monkeypatch.setattr(report_postflight, "claim_send", lambda *a, **k: (True, "claimed"))
    monkeypatch.setattr(report_postflight, "run_usage_append", lambda body, **_k: body)
    monkeypatch.setattr(report_postflight, "data_plane_only", lambda: False)
    monkeypatch.setattr(report_postflight, "maybe_commit", lambda *a, **k: (True, "published"))
    monkeypatch.setattr(report_postflight, "classify_data_plane", lambda *a, **k: "published")
    monkeypatch.setattr(report_postflight.risk_notices, "record", lambda *a, **k: None)
    monkeypatch.setattr(report_postflight.workflow_outcomes, "record_stage", lambda *a, **k: None)
    monkeypatch.setattr(report_postflight.workflow_outcomes, "record_primary_delivery", lambda *a, **k: None)
    monkeypatch.setattr(report_postflight.cron_heartbeat, "unpushed_commits", lambda **_k: 0)
    monkeypatch.setattr(report_postflight.cron_heartbeat, "unpushed_oldest_hours", lambda: 0.0)
    monkeypatch.setattr(report_postflight.delivery_receipts, "read_receipt", lambda *a, **k: {"tg_ok": True})
    monkeypatch.setattr(report_postflight.delivery_receipts, "channels", lambda *a, **k: (True, True))

    def fake_deliver(_market, _phase, _today, prefix, body, **_kw):
        delivered_bodies.append(prefix + body)
        return True, "ok"

    monkeypatch.setattr(report_postflight, "deliver_wechat", fake_deliver)

    captured_research_file: list[Path] = []

    def run_phase(_args, phase, flags, _root):
        if phase == "preflight":
            return (
                0,
                {
                    "status": "ok",
                    "complete": True,
                    "context_id": context_id,
                    "prose_path": str(final_prose),
                },
            )
        assert phase == "postflight"
        captured_research_file.append(Path(flags[flags.index("--research-file") + 1]))
        rc = report_postflight.main(flags)
        return rc, json.loads(capsys.readouterr().out)

    def invoke_clawock(_args, argv, _timeout):
        rc = cli.main(["report-pipeline", *argv, "--workspace", str(tmp_path)])
        out = capsys.readouterr().out
        return rc, run._json_tail(out), out

    args = run.build_parser().parse_args(
        [
            "--job", "港股午后快报",
            "--mode", "fast",
            "--writer", "fake",
            "--workspace", str(tmp_path),
            "--ledger", str(tmp_path / "runs.jsonl"),
        ]
    )
    run.apply_mode(args)
    monkeypatch.setattr(pipeline, "_run", run_phase)
    monkeypatch.setattr(run, "_clawock", invoke_clawock)
    monkeypatch.setattr(run, "get_researcher", lambda _name: SeededFakeResearcher())
    monkeypatch.setattr(run, "get_writer", lambda _name: NarrativeWriter())

    assert run._pipeline(args, {"market": "hk", "phase": "pm"}, "tag-1") == 0
    assert len(captured_research_file) == 1
    assert captured_research_file[0] == packet / "research.json"
    assert len(delivered_bodies) == 1
    assert "瑞银降目标价至350港元" in delivered_bodies[0]
    assert "新浪财经·港股一线" in delivered_bodies[0]
    assert "汽车板块领涨港股" in delivered_bodies[0]
    assert "东方财富网" in delivered_bodies[0]
    assert "[[/ctx/" not in delivered_bodies[0]

    # Replay path reads the exact same research.json file and validates cleanly.
    capsys.readouterr()
    replay_rc = cli.main(
        [
            "report-pipeline",
            "report",
            "replay",
            "--market", "hk",
            "--phase", "pm",
            "--date", today,
            "--context-id", context_id,
            "--context-file", str(packet / "context.json"),
            "--prose-file", str(final_prose),
            "--research-file", str(captured_research_file[0]),
            "--authoring-mode", "narrative",
            "--workspace", str(tmp_path),
        ]
    )
    replay_receipt = json.loads(capsys.readouterr().out)
    assert replay_rc == 0
    assert replay_receipt["status"] == "pass"
    assert replay_receipt["issues"] == []


def test_filter_for_context_rejects_blocked_non_financial_outlets():
    from clawock import research_records

    ctx = {"date": "2026-12-15", "index_direction": {"hsi_pct": -1.17}}
    records = {
        "epoch_row": {
            "title": "鎖定半導體後段製程 SK海力士擬赴日建首座設廠",
            "publisher": "大紀元新聞網",
            "published_at": "2026-12-15 12:27",
            "url": "https://www.epochtimes.com/gb/26/12/15/n1.htm",
        },
        "financial_row": {
            "title": "SK海力士逆势加码HBM",
            "publisher": "新浪财经",
            "published_at": "2026-12-15 10:05",
            "url": "https://finance.sina.com.cn/a/2026-12-15/1.shtml",
        },
    }
    kept, rejected = research_records.filter_for_context(records, ctx)
    assert list(kept) == ["financial_row"]
    assert len(rejected) == 1
    assert rejected[0]["key"] == "epoch_row"
    assert any("blocked_outlet" in reason for reason in rejected[0]["reasons"])
