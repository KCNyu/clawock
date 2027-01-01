"""Report-run: semantic evidence, writer adapters, one revise, ledger."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from clawock.reporting import evidence, run
from clawock.reporting.writers import mcode, openclaw
from clawock.reporting.writers import build_prompt
from clawock.reporting.writers.fake import FakeWriter
from clawock.utilities import PACKAGED_UTILITIES


def _request(tmp_path: Path, **options):
    packet = tmp_path / "packet"
    packet.mkdir()
    request = run.WriteRequest(
        workspace=tmp_path,
        context_file=packet / "context.json",
        evidence_file=packet / "evidence.json",
        prose_out=packet / "prose.draft.md",
        data_refs_out=packet / "data_refs.json",
        market="hk",
        phase="pm",
        job="港股午后快报",
        options=options,
    )
    request.context_file.write_text("{}", encoding="utf-8")
    request.evidence_file.write_text("{}", encoding="utf-8")
    return request


def _args(tmp_path: Path, **overrides):
    values = dict(
        job="港股午后快报",
        writer="fake",
        workspace=tmp_path,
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
        tag="t",
        no_brief=False,
        single_shot=True,
        mcode_ptc=False,
        system_prompt="persona",
        research="none",
        research_steps=8,
        research_effort="low",
        research_max_records=8,
        research_timeout=420,
        authoring_mode="narrative",
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def test_catalog_is_semantic_and_renders_to_the_legacy_token(tmp_path, monkeypatch):
    monkeypatch.setattr(
        evidence.prose_claims,
        "reference_contract",
        lambda _ctx: (
            {},
            {
                "/ctx/holdings/00100/current_price": {
                    "token": "[[/ctx/holdings/00100/current_price]]"
                },
                "/ctx/anomalies/0/move_pct": {"token": "[[/ctx/anomalies/0/move_pct]]"},
            },
        ),
    )
    ctx = {
        "holdings": {"00100": {"current_price": 123.4}},
        "anomalies": [{"move_pct": 7.8}],
    }
    catalog = evidence.build_catalog(ctx)
    assert (
        catalog["holdings.00100.current_price"]["pointer"]
        == "holdings/00100/current_price"
    )
    assert catalog["anomalies.0.move_pct"]["value"] == 7.8
    public = tmp_path / "evidence.json"
    evidence.write_catalog(public, catalog)
    text = public.read_text(encoding="utf-8")
    assert "pointer" not in text and "/ctx/" not in text
    rendered, used = evidence.render(
        "现价 {{holdings.00100.current_price}}，异动 {{anomalies.0.move_pct}}", catalog
    )
    assert rendered == (
        "现价 [[/ctx/holdings/00100/current_price]]，异动 [[/ctx/anomalies/0/move_pct]]"
    )
    assert used == ["holdings.00100.current_price", "anomalies.0.move_pct"]
    with pytest.raises(evidence.UnknownReference):
        evidence.render("{{holdings.99999.current_price}}", catalog)
    with pytest.raises(evidence.RawContextToken):
        evidence.render("现价 [[/ctx/holdings/00100/current_price]]", catalog)


def test_news_cite_uses_the_record_and_units_are_not_repeated():
    ctx = {
        "live_information": {"summary": {"00100": [{"cite": "标题", "title": "标题"}]}},
        "holdings": {"00100": {"shares": 100}},
    }
    catalog = evidence.build_catalog(ctx)
    assert "live_information.summary.00100.0.cite" in catalog
    assert catalog["live_information.summary.00100.0.cite"]["token"] == (
        "[[/ctx/live_information/summary/00100/0|cite]]"
    )
    rendered, used = evidence.render(
        "记录 {{live_information.summary.00100.0.cite}}；持仓 {{holdings.00100.shares}} 股",
        catalog,
    )
    assert (
        rendered
        == "记录 [[/ctx/live_information/summary/00100/0|cite]]；持仓 [[/ctx/holdings/00100/shares]]"
    )
    assert used == ["live_information.summary.00100.0.cite", "holdings.00100.shares"]


def test_mcode_writer_reuses_session_on_revision(tmp_path, monkeypatch):
    request = _request(tmp_path, mcode="mcode")
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "status": "succeeded",
                    "sessionId": "mvs_1",
                    "output": "现价 {{holdings.00100.current_price}}",
                    "usage": {"totalTokens": 1},
                }
            ),
            stderr="",
        )

    monkeypatch.setattr(mcode.subprocess, "run", fake_run)
    draft = mcode.McodeWriter().generate(request)
    assert draft.session == "mvs_1"
    assert request.prose_out.exists()
    rewritten = mcode.McodeWriter().revise(
        request, draft, [{"severity": "error", "message": "漏引", "path": "/prose"}]
    )
    assert rewritten.session == "mvs_1"
    assert rewritten.prompt_chars == len((request.prose_out.parent / "writer-prompt.txt").read_text())
    assert calls[0][-1] == "-"
    assert "--session" not in calls[0]
    assert calls[1][calls[1].index("--session") + 1] == "mvs_1"


def test_openclaw_writer_uses_agent_turn_without_delivery(tmp_path, monkeypatch):
    request = _request(tmp_path, openclaw="openclaw", agent="rick")
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "status": "ok",
                    "sessionId": "s1",
                    "result": {"payloads": [{"text": "正文"}]},
                }
            ),
            stderr="",
        )

    monkeypatch.setattr(openclaw.subprocess, "run", fake_run)
    draft = openclaw.OpenClawWriter().generate(request)
    assert draft.session == "s1"
    assert request.prose_out.read_text(encoding="utf-8") == "正文\n"
    assert "--deliver" not in calls[0]
    assert calls[0][calls[0].index("--agent") + 1] == "rick"


def test_pipeline_binds_placeholders_and_revises_once(tmp_path, monkeypatch):
    monkeypatch.setattr(
        evidence.prose_claims,
        "reference_contract",
        lambda _ctx: (
            {},
            {
                "/ctx/holdings/00100/current_price": {
                    "token": "[[/ctx/holdings/00100/current_price]]"
                },
            },
        ),
    )
    args = _args(tmp_path)
    packet = tmp_path / "packet"
    packet.mkdir()
    (packet / "context.json").write_text(
        json.dumps({"context_id": "ctx-1", "market": "hk", "phase": "pm", "holdings": {"00100": {"current_price": 123.4}}}),
        encoding="utf-8",
    )
    final = packet / "prose.md"
    (packet / "data_refs.json").unlink(missing_ok=True)
    submitted = 0

    def fake_clawock(_args, argv, _timeout):
        nonlocal submitted
        if argv[:2] == ["report", "prepare"]:
            return (
                0,
                {
                    "status": "ok",
                    "context_id": "ctx-1",
                    "context": {"complete": True, "prose_path": str(final)},
                },
                "",
            )
        submitted += 1
        if submitted == 1:
            return (
                0,
                {
                    "status": "revise",
                    "issues": [
                        {"severity": "error", "message": "漏引", "path": "/prose"}
                    ],
                },
                "",
            )
        return 0, {"status": "warn", "delivery": {"wechat_sent": True}}, ""

    class PipelineWriter(FakeWriter):
        """Same contract as FakeWriter, fixed text so the real request passes through."""

        def generate(self, request):
            return self._draft(
                request, "现价 {{holdings.00100.current_price}}", "fake-1"
            )

        def revise(self, request, draft, issues):
            return self._draft(
                request, "现价 {{holdings.00100.current_price}}（修订）", draft.session
            )

    monkeypatch.setattr(run, "_clawock", fake_clawock)
    # No _writer_request stub: the pipeline must call the real builder with the
    # full signature, and the brief has to exist before the writer runs.
    monkeypatch.setattr(run, "get_writer", lambda _name: PipelineWriter())
    rc = run._pipeline(args, {"market": "hk", "phase": "pm"}, "t")
    assert rc == 0
    assert final.read_text(encoding="utf-8") == (
        "现价 [[/ctx/holdings/00100/current_price]]（修订）"
    )
    lines = [
        json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()
    ]
    submits = [line for line in lines if line["event"] == "submit"]
    assert [line["status"] for line in submits] == ["revise", "warn"]
    assert submits[-1]["after_revise"] is True
    assert submits[0]["issue_count"] == 1
    assert submits[0]["validation_sample"] == [{"code": None, "severity": "error", "message": "漏引"}]
    assert "validation_sample" not in submits[-1]
    assert [row["status"] for row in lines if row["event"] == "author"] == ["authored"]
    assert all("elapsed_s" in row for row in submits)
    assert any(
        line["event"] == "write" and line["refs"] == ["holdings.00100.current_price"]
        for line in lines
    )
    assert (packet / "writer-brief.md").exists()
    assert any(line["event"] == "write" and line["brief_chars"] > 0 for line in lines)


def test_lock_is_a_context_manager(tmp_path):
    lock = tmp_path / "locks" / "job.lock"
    with run._lock(lock) as (acquired, path):
        assert acquired is True
        assert path == lock


def test_report_run_is_a_packaged_command():
    assert PACKAGED_UTILITIES["report-run"] == "clawock.reporting.run"
    args = run.build_parser().parse_args(["--job", "港股午后快报"])
    assert args.writer == "mcode"
    assert args.budget == 3800
    assert args.timeout == 1740


def test_write_prompt_uses_semantic_ids_not_ctx_tokens(tmp_path):
    rules = tmp_path / "skills" / "_shared"
    rules.mkdir(parents=True)
    (rules / "report-writer-rules.md").write_text("writer rules", encoding="utf-8")
    request = run.WriteRequest(
        workspace=tmp_path,
        context_file=tmp_path / "context.json",
        evidence_file=tmp_path / "evidence.json",
        prose_out=tmp_path / "prose.md",
        data_refs_out=tmp_path / "refs.json",
        market="hk",
        phase="pm",
        job="港股午后快报",
    )
    prompt = build_prompt(request, writer_name="mcode")
    assert "report-prose-rules.md" not in prompt
    assert "report-writer-rules.md" in prompt
    # Without a brief the prompt is the old file-path form; the holdings example
    # now lives in the brief, which `test_report_writer_brief` covers.
    assert str(request.context_file) in prompt
    assert "{{语义ID}}" in prompt
    assert "[[/ctx/" not in prompt


def test_catalog_skips_fields_postflight_cannot_display():
    ctx = {
        "holdings": {"00100": {"current_price": 1.0, "shares": 2, "ticker": "00100"}},
        "anomalies": [{"move_pct": 3.0, "severity": "high"}],
        "live_information": {"summary": {"00100": [{"cite": "标题", "title": "标题"}]}},
        "risk_debts": [{"decision_overdue": True}],
    }
    catalog = evidence.build_catalog(ctx)
    assert "holdings.00100.current_price" in catalog
    assert "holdings.00100.shares" in catalog
    assert "anomalies.0.severity" not in catalog
    assert "risk_debts.0.decision_overdue" not in catalog
    assert "live_information.summary.00100.0.title" not in catalog
    assert catalog["live_information.summary.00100.0.cite"]["token"] == (
        "[[/ctx/live_information/summary/00100/0|cite]]"
    )


@pytest.mark.parametrize("phase", ["open", "pm", "close"])
def test_pipeline_carries_research_records_to_the_submit(tmp_path, monkeypatch, phase):
    from clawock.reporting.researchers import ResearchResult

    args = _args(tmp_path, research="mcode", authoring_mode="narrative")
    monkeypatch.delenv("CLAWOCK_EXA_CLOSE", raising=False)
    lead = "https://www.hkma.gov.hk/news"
    monkeypatch.setattr(run.close_links, "Event", lambda: SimpleNamespace(wait=lambda _: False, is_set=lambda: False, set=lambda: None))
    monkeypatch.setattr(run.close_links.Thread, "start", lambda self: self.run())
    monkeypatch.setattr(run.close_links.web_search, "run_exa", lambda *a, **kw: ("ok", None, [
        {"url": lead, "published_at": "2026-12-11T06:05:00Z", "publisher": "www.hkma.gov.hk",
         "title": "Public news"}]))
    packet = tmp_path / "packet"
    packet.mkdir()
    (packet / "context.json").write_text(
        json.dumps(
            {
                "market": "hk",
                "phase": phase,
                "date": "2026-12-11",
                "context_id": "c1",
                "holdings": {"00100": {"ticker": "00100", "current_price": 123.4}},
                "anomalies": [{"ticker": "00100", "move_pct": 5.0}],
            }
        ),
        encoding="utf-8",
    )
    final = packet / "prose.md"
    submit_calls = []

    def fake_clawock(_args, argv, _timeout):
        if argv[:2] == ["report", "prepare"]:
            return (
                0,
                {
                    "status": "ok",
                    "context_id": "c1",
                    "context": {"complete": True, "prose_path": str(final)},
                },
                "",
            )
        submit_calls.append(argv)
        return 0, {"status": "ok", "delivery": {"wechat_sent": True}}, ""

    class Research:
        name = "fake"

        def run(self, request):
            assert request.brief.count(lead) == 1
            assert request.focus == ("00100",)
            assert "00100" in request.brief
            return ResearchResult(
                records={
                    "southbound": {
                        "title": "南向资金净买入 51 亿港元",
                        "publisher": "财联社",
                        "published_at": "2026-12-11",
                        "url": "https://example.invalid/northbound",
                    }
                },
                usage={"totalTokens": 5},
                elapsed_s=0.2,
            )

    class Writer(FakeWriter):
        def generate(self, request):
            return self._draft(
                request,
                "现价 {{holdings.00100.current_price}}，南向 {{research.southbound}}",
                "s",
            )

    monkeypatch.setattr(run, "_clawock", fake_clawock)
    monkeypatch.setattr(run, "get_researcher", lambda _name: Research())
    monkeypatch.setattr(run, "get_writer", lambda _name: Writer())
    assert run._pipeline(args, {"market": "hk", "phase": phase}, "t") == 0

    assert final.read_text(encoding="utf-8").startswith("现价 [[/ctx/holdings/00100/current_price]]")
    assert "[[/ctx/research/southbound|cite]]" in final.read_text(encoding="utf-8")
    research_flag = submit_calls[0].index("--research-file")
    research_path = Path(submit_calls[0][research_flag + 1])
    assert json.loads(research_path.read_text())["records"]["southbound"]["publisher"] == "财联社"
    from clawock import research_records
    assert research_records.load(research_path)["southbound"]["publisher"] == "财联社"
    lines = [
        json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()
    ]
    research_rows = [line for line in lines if line["event"] == "research"]
    assert research_rows and research_rows[0]["records"] == 1
    write_rows = [line for line in lines if line["event"] == "write"]
    assert research_rows[0]["exa"]["eligible"] == 1
    assert research_rows[0]["exa"]["matched"] == 0
    assert research_rows[0]["exa"]["completed"] == (3 if phase == "pm" else 5)
    assert write_rows[0]["research_records"] == 1
    assert write_rows[0]["research_refs"] == 1


@pytest.mark.parametrize("source,enabled", [
    ("sqlite", True), ("sqlite", None), ("empty", False), ("fossil", False),
])
def test_refuse_unverified_scheduler(tmp_path, monkeypatch, source, enabled):
    args = _args(tmp_path)
    job = dict(name=args.job, trigger={"by": "host"})
    monkeypatch.setattr(run, "load_contract", lambda **kw: {"jobs": [job]})
    state = SimpleNamespace(source=source, entries=[dict(name=args.job, enabled=enabled)])
    monkeypatch.setattr(run.openclaw, "read_jobs", lambda _: state)
    with pytest.raises(SystemExit, match="scheduler"):
        run._job(args)
    state.source = "sqlite"
    state.entries[0]["enabled"] = False
    assert run._job(args) == job
    job["enabled"] = False
    with pytest.raises(SystemExit, match="disabled"):
        run._job(args)
    job["trigger"] = {}
    with pytest.raises(SystemExit, match="trigger"):
        run._job(args)


def test_alternate_ledger_cannot_bypass_job_lock(tmp_path):
    args = _args(tmp_path, ledger=tmp_path / "other" / "events.jsonl")
    lock = tmp_path / "logs" / "cron-runs" / "locks" / f"{args.job}.lock"
    with run._lock(lock):
        assert run._run(args) == 75
    assert json.loads(args.ledger.read_text().splitlines()[-1])["event"] == "skip"


@pytest.mark.parametrize("case,expected,turns", [
    ("success", 0, 1), ("missing", 2, 0), ("stale", 2, 0), ("timeout", 2, 0),
    ("unsent", 2, 1), ("bad_exit", 2, 1), ("two_repairs", 2, 2),
])
def test_fake_runner_receipts(tmp_path, monkeypatch, case, expected, turns):
    args = _args(tmp_path, research="fake")
    job = dict(market="hk", phase="pm")
    monkeypatch.setattr(run, "_job", lambda _: job)
    (tmp_path / "context.json").write_text(json.dumps(dict(job, context_id="g")))
    calls = []

    class Writer(FakeWriter):
        def generate(self, request):
            assert request.budget == 3100
            calls.append("write")
            return self._draft(request, "{{bad}}" if case == "two_repairs" else "test", "s")

        def revise(self, request, draft, issues):
            calls.append("repair")
            return self._draft(request, "fixed", draft.session)

    submit_calls = 0

    def command(_, argv, timeout):
        nonlocal submit_calls
        if case == "timeout":
            raise TimeoutError
        if argv[1] == "prepare":
            context = dict(complete=True, prose_path=str(tmp_path / "prose.md"),
                           authoring={"rendered_prose_budget_chars": 3100})
            generation = {"missing": None, "stale": "old"}.get(case, "g")
            return 0, dict(status="ok", context=context, context_id=generation), ""
        submit_calls += 1
        if case == "two_repairs":
            if submit_calls == 1:
                return 0, dict(status="revise", delivery=dict(wechat_sent=False)), ""
            return 2, dict(status="fail", delivery=dict(wechat_sent=True, telegram_sent=True)), ""
        status = "pass"
        delivery = dict(wechat_sent=case != "unsent")
        return 2 if case == "bad_exit" else 0, dict(status=status, delivery=delivery), ""

    monkeypatch.setattr(run, "_clawock", command)
    monkeypatch.setattr(run, "get_writer", lambda _: Writer())
    assert run._run(args) == expected
    rows = [json.loads(line) for line in args.ledger.read_text().splitlines()]
    assert rows[-1]["event"] == "end" and rows[-1]["exit"] == expected
    assert len(calls) == turns
    assert any(r["event"] == "research" for r in rows) == bool(turns)
    if case == "two_repairs":
        assert sum(r.get("usage", {}).get("totalTokens", 0)
                   for r in rows if r["event"] != "research") == 2
        assert any(r["event"] == "revision_exhausted" for r in rows)
        submits = [r for r in rows if r["event"] == "submit"]
        assert len(submits) == 2
        assert submits[0]["status"] == "revise"
        assert submits[1]["status"] == "fail"
        assert submits[1]["after_exhausted"] is True
        assert submits[1]["delivery"]["wechat_sent"] is True


@pytest.mark.parametrize("market,phase", sorted(run.REPORT_SLOTS))
def test_runner_through_pipeline_cli(tmp_path, monkeypatch, capsys, market, phase):
    """Keep the CLI and packet lookup real. Stub only the phase processes."""
    from clawock import cli
    from clawock.harness import pipeline

    args = _args(tmp_path)
    packet = pipeline.packet_dir(tmp_path / "memory" / ".tmp", market, "g",
                                 namespace="report-packets")
    packet.mkdir(parents=True)
    job = dict(market=market, phase=phase)
    (packet / "context.json").write_text(json.dumps(dict(job, context_id="g")))
    prose = packet / "report-prose.md"
    stages = []

    def process(_, stage, flags, root):
        stages.append(stage)
        assert root == tmp_path
        assert flags[:4] == ["--market", market, "--phase", phase]
        if stage == "preflight":
            return 0, dict(status="ok", complete=True, context_id="g", prose_path=str(prose))
        assert flags[flags.index("--context-id") + 1] == "g"
        assert flags[flags.index("--text-file") + 1] == str(prose)
        assert prose.read_text().strip() == "OK"
        return 0, dict(status="pass", wechat_sent=True)

    def invoke(_, argv, timeout):
        rc = cli.main(["report-pipeline", *argv, "--workspace", str(tmp_path)])
        out = capsys.readouterr().out
        return rc, run._json_tail(out), out

    monkeypatch.setattr(pipeline, "_run", process)
    monkeypatch.setattr(run, "_clawock", invoke)
    assert run._pipeline(args, job, "t") == 0
    assert stages == ["preflight", "postflight"]


def test_mcode_researcher_omits_effort_for_non_minimax_models(tmp_path, monkeypatch):
    from clawock.reporting.researchers import mcode as research_mcode
    from clawock.reporting.researchers.base import ResearchRequest

    args = run.build_parser().parse_args(
        ["--job", "港股午后快报", "--model", "custom_provider:deepseek/deepseek-flash"]
    )
    run.apply_mode(args)
    assert args.research == "mcode"
    assert args.research_effort == ""

    explicit = run.build_parser().parse_args(
        [
            "--job",
            "港股午后快报",
            "--model",
            "custom_provider:deepseek/deepseek-flash",
            "--research-effort",
            "low",
        ]
    )
    run.apply_mode(explicit)
    assert explicit.research_effort == "low"

    minimax_args = run.build_parser().parse_args(
        ["--job", "港股午后快报", "--model", "minimax/MiniMax-M3.1-Flash"]
    )
    run.apply_mode(minimax_args)
    assert minimax_args.research_effort == "low"

    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"status": "succeeded", "output": "[]", "sessionId": "s1"}),
            stderr="",
        )

    monkeypatch.setattr(research_mcode.subprocess, "run", fake_run)
    req = ResearchRequest(
        workspace=tmp_path,
        context_file=tmp_path / "context.json",
        market="hk",
        phase="pm",
        brief="brief",
        effort="",
        model="custom_provider:deepseek/deepseek-flash",
        options={"mcode": "mcode"},
    )
    research_mcode.McodeResearcher().run(req)
    assert "--effort" not in calls[0]
    assert calls[0][calls[0].index("--model") + 1] == "custom_provider:deepseek/deepseek-flash"

    req_with_effort = ResearchRequest(
        workspace=tmp_path,
        context_file=tmp_path / "context.json",
        market="hk",
        phase="pm",
        brief="brief",
        effort="low",
        model="minimax/MiniMax-M3.1-Flash",
        options={"mcode": "mcode"},
    )
    research_mcode.McodeResearcher().run(req_with_effort)
    assert calls[1][calls[1].index("--effort") + 1] == "low"


def test_mcode_writer_retries_in_standard_mode_on_minimax_1026(tmp_path, monkeypatch):
    args = _args(tmp_path, writer="mcode", model="minimax/MiniMax-M3.1-Flash", single_shot=True)
    packet = tmp_path / "packet"
    packet.mkdir()
    (packet / "context.json").write_text(
        json.dumps({"context_id": "ctx-1026", "market": "hk", "phase": "pm"}),
        encoding="utf-8",
    )
    final = packet / "report-prose.md"
    cmds = []

    def fake_clawock(_args, argv, _timeout):
        if argv[:2] == ["report", "prepare"]:
            return 0, {"status": "ok", "context_id": "ctx-1026", "context": {"complete": True, "prose_path": str(final)}}, ""
        return 0, {"status": "pass", "delivery": {"wechat_sent": True, "telegram_sent": True}}, ""

    def fake_run(cmd, **_kwargs):
        cmds.append(cmd)
        if len(cmds) == 1:
            return SimpleNamespace(
                returncode=4,
                stdout=json.dumps({
                    "status": "failed",
                    "error": {"message": "BYOK provider minimax_api upstream error: 400 input new_sensitive (1026)"},
                }),
                stderr="",
            )
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({
                "status": "succeeded",
                "sessionId": "mvs_retry",
                "output": "▎情绪面\n正文恢复成功。",
                "model": "minimax/MiniMax-M3.1-Flash",
                "usage": {"totalTokens": 200},
            }),
            stderr="",
        )

    monkeypatch.setattr(run, "_clawock", fake_clawock)
    monkeypatch.setattr(mcode.subprocess, "run", fake_run)
    rc = run._pipeline(args, {"market": "hk", "phase": "pm"}, "t-1026")
    assert rc == 0
    assert len(cmds) == 2
    assert "--mode" in cmds[0] and cmds[0][cmds[0].index("--mode") + 1] == "lightweight"
    assert "--system-prompt-file" in cmds[0]
    assert "--mode" not in cmds[1]
    assert "--system-prompt-file" not in cmds[1]
    assert cmds[1][cmds[1].index("--permission") + 1] == "off"
    assert cmds[1][cmds[1].index("--model") + 1] == "minimax/MiniMax-M3.1-Flash"
    rows = [json.loads(line) for line in args.ledger.read_text(encoding="utf-8").splitlines()]
    assert any(
        r["event"] == "policy_transition"
        and r["action"] == "standard_mode_retry"
        and r["error_class"] == "sensitive_input"
        for r in rows
    )
    write_row = next(r for r in rows if r["event"] == "write")
    assert write_row["sensitive_retry"] is True
    assert final.read_text(encoding="utf-8").strip() == "▎情绪面\n正文恢复成功。"


def test_intraday_submit_ledger_bounds_diagnostics_without_changing_receipt(tmp_path, monkeypatch):
    from types import SimpleNamespace

    args = SimpleNamespace(job="intraday", ledger=tmp_path / "runs.jsonl")
    issue = dict(code="postflight_validation", severity="advisory",
                 message="x" * 200, excerpt="do not copy this")
    receipt = dict(status="warn", issues=[issue] * 12, omitted_advisories=3)
    monkeypatch.setattr(run, "_clawock", lambda *_: (0, receipt, ""))
    _, result, _ = run._run_phase(args, "tag", "submit", ["intraday", "submit"], 10)
    assert result == receipt
    entry = json.loads(args.ledger.read_text())
    assert entry["issue_count"] == 15
    assert entry["validation_counts"] == {"advisory": 15}
    assert entry["validation_sample"] == [
        dict(code="postflight_validation", severity="advisory", message="x" * 160)
    ] * 2


def test_validation_summary_keeps_late_blocker():
    advisory = dict(severity="advisory", message="style")
    error = dict(severity="error", code="missing_declaration", message="line")
    summary = run._validation_summary({"issues": [advisory, advisory, error]})
    assert summary["validation_counts"] == {"advisory": 2, "error": 1}
    assert summary["validation_sample"][0] == error


def test_brief_submit_ledger_retains_string_validation_diagnostics(tmp_path, monkeypatch):
    args = SimpleNamespace(job="盘前深度简报", ledger=tmp_path / "daily-deep-brief.jsonl")
    receipt = {
        "status": "revise",
        "issues": [
            "decision[6] SKHY: swap buy leg 20 x 121.48 (19,046.12 HKD) exceeds mandate max_value 2502 HKD [AUTH_SWAP_MANDATE]",
            "plain text diagnostic",
            "third diagnostic truncated from sample",
        ],
    }
    monkeypatch.setattr(run, "_clawock", lambda *_: (0, receipt, ""))
    _, result, _ = run._run_phase(args, "tag", "submit", ["brief", "submit"], 10)
    assert result == receipt
    entry = json.loads(args.ledger.read_text())
    assert entry["issue_count"] == 3
    assert entry["validation_counts"] == {"error": 3}
    assert entry["validation_sample"] == [
        {
            "code": "AUTH_SWAP_MANDATE",
            "severity": "error",
            "message": receipt["issues"][0],
        },
        {
            "code": None,
            "severity": "error",
            "message": "plain text diagnostic",
        },
    ]


def test_pipeline_child_receives_run_tag_without_global_change(tmp_path, monkeypatch):
    import os
    monkeypatch.delenv("CLAWOCK_REPORT_RUN_TAG", raising=False)
    def fake_run(cmd, **kwargs):
        assert kwargs["env"]["CLAWOCK_REPORT_RUN_TAG"] == "slot-1"
        return SimpleNamespace(returncode=0, stdout='{"status":"ok"}', stderr="")
    monkeypatch.setattr(run.subprocess, "run", fake_run)
    run._clawock(SimpleNamespace(workspace=tmp_path, _run_tag="slot-1"), ["report", "submit"], 10)
    assert "CLAWOCK_REPORT_RUN_TAG" not in os.environ


def test_receipt_formats_keep_writer_only_multiline_support():
    from clawock.reporting import receipts

    for decode in (receipts.json_tail, receipts.writer_receipt):
        assert decode('log\n{"n":1}\n{"n":2}\n[]\ntruncated') == {"n": 2}
        assert decode("null\n[]") == {}
    pretty = '{\n"ok": true\n}'
    assert receipts.writer_receipt(pretty) == {"ok": True}
    assert receipts.json_tail(pretty) == {}
