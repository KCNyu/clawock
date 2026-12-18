"""Regression tests for Scope A prose quality defects, brief/binder normalization,
research tape-conflict filtering, and narrative hard-defect revise gates."""

from __future__ import annotations

import json

from clawock import prose_claims, research_records
from clawock.harness import report
from clawock.reporting import evidence, run
from clawock.reporting.brief import build_brief
from clawock.reporting.writers.fake import FakeWriter


def _hk_ctx(*, research: dict | None = None) -> dict:
    ctx = {
        prose_claims.FIELD: 1,  # archived writer contract
        "status": "ok",
        "market": "hk",
        "phase": "pm",
        "date": "2026-12-14",
        "context_id": "c4b9d47ca28a",
        "needs_risk_section": True,
        "raw_wechat_block": (
            "**🌤 港股午后快报 · 12/14 13:30**\n"
            "恒指 22,307 ▲0.36%  恒科 3,623 ▲1.76%\n"
            "- **02208** STOP? · 金风科技\n"
            "- **07226** STOP? · 南方2倍做多\n"
            "- **07709** · 南方两倍做多海力士\n"
        ),
        "index_direction": {"hsi_pct": 0.36, "hstech_pct": 1.76},
        "signal_count": {"alert": 0, "watch": 0, "stop": 5, "trim": 0},
        "quote_coverage": {"refreshed": 6, "active": 6},
        "holdings": {
            "00100": {"ticker": "00100", "shares": 160, "current_price": 225.8, "today_change_pct": -0.79},
            "02208": {"ticker": "02208", "name": "金风科技", "shares": 400, "current_price": 6.655, "today_change_pct": 0.53},
            "03032": {"ticker": "03032", "shares": 200, "current_price": 3.624, "today_change_pct": 1.80},
            "03033": {"ticker": "03033", "shares": 1000, "current_price": 3.55, "today_change_pct": 1.89},
            "07226": {"ticker": "07226", "name": "南方2倍做多恒科", "shares": 8200, "current_price": 1.92, "today_change_pct": 3.67},
            "07709": {"ticker": "07709", "name": "南方2倍做多海力士", "shares": 200, "current_price": 14.25, "today_change_pct": 4.40},
        },
        "anomalies": [
            {"ticker": "07226", "move_pct": 3.67, "reason": "日内大幅波动"},
            {"ticker": "07709", "move_pct": 4.40, "reason": "日内大幅波动"},
        ],
        "peer_scan": {
            "02208": {
                "rank": 4, "rank_size": 5, "theme": "风电",
                "top_3": [{"ticker": "01072", "pct_1d": 3.09}, {"ticker": "01798", "pct_1d": 2.86}],
            },
            "07226": {
                "rank": 2, "rank_size": 6, "theme": "HK 科技指数 1x (HSTECH 标的)",
                "top_3": [{"ticker": "09999", "pct_1d": 2.60}, {"ticker": "00700", "pct_1d": 1.38}],
            },
            "07709": {
                "rank": 2, "rank_size": 5, "theme": "存储芯片 / HBM (AI 内存)",
                "top_3": [{"ticker": "MU", "pct_1d": 6.62}, {"ticker": "SKHY", "pct_1d": 3.39}],
            },
        },
        "live_information": {
            "summary": {
                "03032": [{
                    "title": "恒生科技ETF汇添富：12月11日融资买入4524.07万元",
                    "cite": "《恒生科技ETF汇添富：12月11日融资买入4524.07万元》（Sohu，12-14 12:40 HKT）",
                    "publisher": "Sohu",
                    "published_at": "2026-12-14T04:40:24+00:00",
                    "url": "https://news.example/sohu-hstech-etf",
                    "inherited_from": "HSTECH",
                    "stale": False,
                    "grade": "secondary",
                }],
                "03033": [{
                    "title": "恒生科技ETF汇添富：12月11日融资买入4524.07万元",
                    "cite": "《恒生科技ETF汇添富：12月11日融资买入4524.07万元》（Sohu，12-14 12:40 HKT）",
                    "publisher": "Sohu",
                    "published_at": "2026-12-14T04:40:24+00:00",
                    "url": "https://news.example/sohu-hstech-etf",
                    "inherited_from": "HSTECH",
                    "stale": False,
                    "grade": "secondary",
                }],
                "07226": [{
                    "title": "恒生科技ETF汇添富：12月11日融资买入4524.07万元",
                    "cite": "《恒生科技ETF汇添富：12月11日融资买入4524.07万元》（Sohu，12-14 12:40 HKT）",
                    "publisher": "Sohu",
                    "published_at": "2026-12-14T04:40:24+00:00",
                    "url": "https://news.example/sohu-hstech-etf",
                    "inherited_from": "HSTECH",
                    "stale": False,
                    "grade": "secondary",
                }],
            }
        },
        "plan_context": {
            "open": [
                {
                    "decision_id": "dec-83175bc44d39",
                    "ticker": "00100",
                    "condition_detail": "冲高到 240 港元以上时减一档",
                    "condition_price": 240.0,
                    "shares": 20,
                    "confidence": 0.55,
                    "driven_by": "risk_rule",
                    "execution_status": "unknown",
                },
                {
                    "decision_id": "dec-09da5ef6d117",
                    "ticker": "07709",
                    "condition_detail": "反弹到 14.5 港元以上时减一档",
                    "condition_price": 14.5,
                    "shares": 100,
                    "confidence": 0.50,
                    "driven_by": "risk_rule",
                    "execution_status": "unknown",
                },
                {
                    "decision_id": "dec-54fabdc7672b",
                    "ticker": "07226",
                    "condition_detail": "维持现有仓位",
                    "confidence": 0.75,
                    "driven_by": "risk_rule",
                    "execution_status": "unknown",
                },
                {
                    "decision_id": "dec-aaaabbbbcccc",
                    "ticker": "02208",
                    "condition_detail": "持有不加",
                    "confidence": 0.40,
                    "driven_by": "model",
                    "execution_status": "unknown",
                },
            ],
            "carried_over": 3,
        },
        "risk_debts": [
            {
                "breach_id": "risk-4ab7eff27f15",
                "type": "hard_stop",
                "ticker": "07226",
                "targets": ["07226"],
                "days_open": 123,
                "decision_overdue": True,
                "forces_action": True,
            }
        ],
    }
    if research is not None:
        ctx["research"] = research
    return ctx


_CLEAN_PROSE = (
    "## ▎情绪面\n"
    "港股午后偏强，恒指报 +0.36%，恒科报 +1.76%。07226 与 07709 走强，02208 相对温和。\n\n"
    "## ▎技术面\n"
    "六只持仓报价均已刷新，02208 仍需等待长期均线与订单确认。\n\n"
    "## ▎操作建议\n"
    "00100 与 07709 保留既有条件单，执行状态尚未回填；07226 与 02208 维持现状，信心中等（55%）。\n\n"
    "## ▎风险提示\n"
    "07226 的硬止损已逾期 123 天，仍未决，不应因盘中反弹延后处置。\n"
)


def test_catalog_and_brief_omit_decision_id_and_raw_confidence_floats():
    ctx = _hk_ctx()
    catalog = evidence.build_catalog(ctx)
    assert not any("decision_id" in k or "breach_id" in k for k in catalog)
    assert not any("confidence" in k for k in catalog)

    brief = build_brief(ctx, catalog, market="hk", phase="pm", budget=3800, narrative=True)
    assert "decision_id" not in brief
    assert "dec-83175bc44d39" not in brief
    assert "confidence}}" not in brief
    assert "置信 0.55" not in brief
    assert "信心中等（55%）" in brief
    assert "信心中等（50%）" in brief
    assert "信心较高（75%）" in brief
    assert "信心偏低（40%）" in brief
    # Shared HSTECH article grouped to one suggestion in narrative mode.
    assert "03032/03033/07226（共用同条，只引一次）" in brief

    # Direct ClaimRenderer attempts on decision_id are refused; confidence renders with label & %.
    renderer = prose_claims.ClaimRenderer(ctx)
    rendered_id = renderer.render("执行状态[[/ctx/plan_context/open/0/decision_id]]", "报告", narrative=True)
    assert "dec-83175bc44d39" not in rendered_id
    assert renderer.issues

    conf_renderer = prose_claims.ClaimRenderer(ctx)
    rendered_conf = conf_renderer.render("[[/ctx/plan_context/open/0/confidence]]", "报告", narrative=True)
    assert rendered_conf == "信心 55%"
    assert conf_renderer.issues == []


def test_days_open_renders_with_day_unit_and_dedups_trailing_unit():
    ctx = _hk_ctx()
    catalog = evidence.build_catalog(ctx)
    bound, _ = evidence.render("07226 硬止损已逾期{{risk_debts.0.days_open}}", catalog)
    bound_dup, _ = evidence.render("07226 硬止损已逾期{{risk_debts.0.days_open}}天", catalog)
    assert bound == "07226 硬止损已逾期[[/ctx/risk_debts/0/days_open]]"
    assert bound_dup == bound

    renderer = prose_claims.ClaimRenderer(ctx)
    rendered = renderer.render(bound, "报告", narrative=True)
    assert rendered == "07226 硬止损已逾期123 天"
    assert renderer.issues == []


def test_narrative_hard_defect_gate_catches_bare_internal_ids(tmp_path):
    ctx = _hk_ctx()
    bad = _CLEAN_PROSE.replace(
        "执行状态尚未回填", "执行状态仍未回填dec-83175bc44d39，07709未回填dec-09da5ef6d117"
    )
    _, issues = report.prepare_report(ctx, bad, tmp_path, narrative=True)
    assert any(report.HARD_DEFECT in i and "dec-83175bc44d39" in i for i in issues)
    assert report.categorize(issues) == "fail"


def test_narrative_hard_defect_gate_catches_explicit_confidence_float_without_false_positives(tmp_path):
    ctx = _hk_ctx()
    # Explicit bare confidence float (`信心 0.55` / `置信度为0.50`) is still caught.
    bad = _CLEAN_PROSE.replace(
        "信心中等（55%）。",
        "信心 0.55，置信度为0.50。",
    )
    _, issues = report.prepare_report(ctx, bad, tmp_path, narrative=True)
    assert any(report.HARD_DEFECT in i and "无单位信心浮点" in i for i in issues)
    assert report.categorize(issues) == "fail"

    # Legitimate prices/ratios/metrics (< 1.0) including real trading metrics
    # (`胜率0.48`, `命中率是0.61`, `整体胜率0.22`) that the retired 50-word allowlist
    # used to mis-flag must pass cleanly.
    ok = (
        _CLEAN_PROSE
        + "\n补充：某标的现价0.55，条件价0.48，相关性为0.62，涨幅0.53%，历史胜率0.48，口的命中率是0.61，整体胜率0.22。\n"
    )
    _, ok_issues = report.prepare_report(ctx, ok, tmp_path, narrative=True)
    assert not any("无单位信心浮点" in i for i in ok_issues)


def test_narrative_hard_defect_gate_catches_missing_days_unit(tmp_path):
    ctx = _hk_ctx()
    bad = _CLEAN_PROSE.replace("已逾期 123 天", "已逾期123")
    _, issues = report.prepare_report(ctx, bad, tmp_path, narrative=True)
    assert any(report.HARD_DEFECT in i and "缺少单位" in i and "123" in i for i in issues)
    assert report.categorize(issues) == "fail"


def test_narrative_hard_defect_gate_catches_hk_and_us_ticker_typos(tmp_path):
    ctx = _hk_ctx()
    bad = _CLEAN_PROSE.replace("02208 仍需等待", "00228类的风电个股需等待")
    _, issues = report.prepare_report(ctx, bad, tmp_path, narrative=True)
    assert any(report.HARD_DEFECT in i and "00228" in i and "02208" in i for i in issues)
    assert report.categorize(issues) == "fail"

    # Quoted external news mentioning another stock code must NOT trigger a false positive.
    quoted = _CLEAN_PROSE + "\n新闻提到《兆易创新(03986)涨逾8%》（智通财经，2026-12-14）。\n"
    _, q_issues = report.prepare_report(ctx, quoted, tmp_path, narrative=True)
    assert not any("股票代码错误" in i for i in q_issues)

    # US ticker transposition typo (PLUT for PLTU) is caught, while ETF/HBM acronyms pass.
    us_ctx = {
        prose_claims.FIELD: 1,  # archived writer contract
        "status": "ok",
        "market": "us",
        "phase": "close",
        "date": "2026-12-14",
        "raw_wechat_block": "US block PLTU NVDA",
        "holdings": {
            "PLTU": {"ticker": "PLTU", "shares": 10, "current_price": 50.0, "today_change_pct": 2.0},
            "NVDA": {"ticker": "NVDA", "shares": 5, "current_price": 140.0, "today_change_pct": 1.0},
        },
    }
    us_bad = (
        "## ▎情绪面\nETF 与 HBM 链走强，PLUT 日内反弹。\n\n"
        "## ▎技术面\n量能平稳。\n\n"
        "## ▎操作建议\n继续持有。\n"
    )
    _, us_issues = report.prepare_report(us_ctx, us_bad, tmp_path, narrative=True)
    assert any(report.HARD_DEFECT in i and "PLUT" in i and "PLTU" in i for i in us_issues)


def test_duplicate_citations_in_same_paragraph_are_deduped_and_gated(tmp_path):
    ctx = _hk_ctx()
    # 1. Renderer deduplicates two cite tokens pointing to the same URL in one paragraph.
    renderer = prose_claims.ClaimRenderer(ctx)
    draft = (
        "两者均有记录"
        "[[/ctx/live_information/summary/03032/0|cite]]"
        "[[/ctx/live_information/summary/03033/0|cite]]，仍以指数联动为主。"
    )
    rendered = renderer.render(draft, "报告", narrative=True)
    assert rendered.count("恒生科技ETF汇添富") == 1
    assert "/ctx/live_information/summary/03032/0|cite" in renderer.resolved_tokens
    assert "/ctx/live_information/summary/03033/0|cite" in renderer.resolved_tokens

    # 2. If identical citations still appear twice in one paragraph manually, gate rejects it.
    dup_cite = "《恒生科技ETF汇添富：12月11日融资买入4524.07万元》（Sohu，2026-12-14T04:40:24+00:00）"
    manual_dup = _CLEAN_PROSE.replace(
        "02208 相对温和。", f"03032与03033均有记录{dup_cite}{dup_cite}。"
    )
    _, issues = report.prepare_report(ctx, manual_dup, tmp_path, narrative=True)
    assert any(report.HARD_DEFECT in i and "同段重复引用" in i for i in issues)
    assert report.categorize(issues) == "fail"


def test_research_filter_rejects_tape_conflicts_and_stale_dates_while_keeping_valid_records(tmp_path):
    ctx = _hk_ctx()
    raw = {
        "anomaly_07226_hstech_surge": {
            "title": "异动解读 | 恒生科技指数大涨3.67%带动，南方两倍做多恒科盘中飙升7.43%",
            "publisher": "老虎社区 itiger",
            "published_at": "2026-12-14",
            "url": "https://www.itiger.com/news/1102463868",
        },
        "anomaly_07709_hbm4e_sample": {
            "title": "SK海力士交付HBM4E样本 南韩股价创新高 本港两倍做多ETF升近17%",
            "publisher": "阿斯达克财经网",
            "published_at": "2026-12-14",
            "url": "https://www.aastocks.com/tc/stocks/news/aafn-con/now.1529654/result-announcement/hk6",
        },
        "stale_old_article": {
            "title": "恒生科技早盘走势回顾",
            "publisher": "东方财富",
            "published_at": "2026-12-01",
            "url": "https://example.invalid/old",
        },
        "url_date_mismatch": {
            "title": "AI 芯片需求点评",
            "publisher": "新浪财经",
            "published_at": "2026-12-14",
            "url": "https://example.invalid/news/2026/11/15/story.html",
        },
        "anomaly_07226_auto_heat": {
            "title": "恒生科技指数上涨1.43%，汽车热管理板块涨幅居前｜港股午评",
            "publisher": "21世纪经济报道",
            "published_at": "2026-12-14 12:15",
            "url": "https://www.21jingji.com/article/20261214/herald/abc.html",
        },
        "anomaly_07709_storage_rally": {
            "title": "SK海力士交付新一代HBM4E 存储概念股午后持续拉升 兆易创新(03986)涨逾8%",
            "publisher": "智通财经",
            "published_at": "2026-12-14",
            "url": "https://www.itiger.com/hant/news/2644772051",
        },
    }
    kept, rejected = research_records.filter_for_context(raw, ctx)
    assert set(kept) == {"anomaly_07226_auto_heat", "anomaly_07709_storage_rally"}
    rejected_keys = {item["key"] for item in rejected}
    assert rejected_keys == {
        "anomaly_07226_hstech_surge",
        "anomaly_07709_hbm4e_sample",
        "stale_old_article",
        "url_date_mismatch",
    }

    # build_catalog also refuses conflicting research records.
    merged = research_records.merge(ctx, raw)
    catalog = evidence.build_catalog(merged)
    assert "research.anomaly_07226_hstech_surge" not in catalog
    assert "research.anomaly_07709_hbm4e_sample" not in catalog
    assert "research.anomaly_07226_auto_heat" in catalog

    # If a conflicting record is passed via --research-file and cited directly, the hard-defect gate catches it.
    bad_prose = _CLEAN_PROSE.replace(
        "07226 与 07709 走强",
        "07226 走强[[/ctx/research/anomaly_07226_hstech_surge|cite]]，07709 走强[[/ctx/research/anomaly_07709_hbm4e_sample|cite]]",
    )
    _, issues = report.prepare_report(merged, bad_prose, tmp_path, narrative=True)
    assert any(
        report.HARD_DEFECT in i
        and "anomaly_07226_hstech_surge" in i
        and "anomaly_07709_hbm4e_sample" in i
        for i in issues
    )
    assert report.categorize(issues) == "fail"


def test_narrative_hard_defect_triggers_one_revise_in_report_run(tmp_path, monkeypatch):
    ctx = _hk_ctx()
    packet = tmp_path / "packet"
    packet.mkdir()
    (packet / "context.json").write_text(json.dumps(ctx, ensure_ascii=False), encoding="utf-8")
    final_prose = packet / "report-prose.md"

    revise_calls: list[list[dict]] = []

    class TypoThenFixWriter(FakeWriter):
        def generate(self, request):
            bad = _CLEAN_PROSE.replace("02208 仍需等待", "00228类的风电个股需等待")
            return self._draft(request, bad, "s1")

        def revise(self, request, draft, issues):
            revise_calls.append(issues)
            token = "{{risk_debts.0.targets.0.breach}}"
            revised = (_CLEAN_PROSE.replace("07226 与 07709", "07709")
                       .replace("07226 与 02208", "02208")
                       .replace("07226 的硬止损已逾期 123 天，仍未决，不应因盘中反弹延后处置。", token))
            return self._draft(request, revised, draft.session)

    submit_count = {"n": 0}

    def fake_clawock(_args, argv, _timeout):
        if argv[:2] == ["report", "prepare"]:
            return (
                0,
                {"status": "ok", "context_id": ctx["context_id"],
                 "context": {"complete": True, "prose_path": str(final_prose)}},
                "",
            )
        assert argv[:2] == ["report", "submit"]
        submit_count["n"] += 1
        prose = final_prose.read_text(encoding="utf-8")
        _, issues = report.prepare_report(ctx, prose, tmp_path, narrative=True)
        status = report.categorize(issues)
        if status == "fail" and submit_count["n"] == 1:
            return (
                0,
                {
                    "status": "revise",
                    "context_id": ctx["context_id"],
                    "issues": [{"severity": "error", "path": "/prose", "message": i} for i in issues],
                },
                "",
            )
        return (
            0,
            {"status": status, "delivery": {"wechat_sent": True, "telegram_sent": True}},
            "",
        )

    args = run.build_parser().parse_args([
        "--job", "港股午后快报", "--mode", "fast", "--research", "none",
        "--writer", "fake", "--workspace", str(tmp_path),
        "--ledger", str(tmp_path / "runs.jsonl"),
    ])
    run.apply_mode(args)
    monkeypatch.setattr(run, "_clawock", fake_clawock)
    monkeypatch.setattr(run, "get_writer", lambda _name: TypoThenFixWriter())

    rc = run._pipeline(args, {"market": "hk", "phase": "pm"}, "t-revise")
    assert rc == 0
    assert submit_count["n"] == 2
    assert len(revise_calls) == 1
    assert any("00228" in item["message"] for item in revise_calls[0])


def test_us_indices_english_moves_horizon_guard_and_disclosures():
    us_ctx = {
        "market": "us",
        "phase": "close",
        "date": "2026-12-14",
        "index_direction": {"spx_pct": -0.45, "ndx_pct": -0.80, "dji_pct": 0.15},
        "holdings": {
            "NVDA": {"ticker": "NVDA", "name": "Nvidia", "today_change_pct": -1.2},
            "PLTU": {"ticker": "PLTU", "name": "Direxion 2x PLTR", "today_change_pct": 1.5},
        },
        "anomalies": [{"ticker": "NVDA", "move_pct": -1.2}],
    }
    raw = {
        "spx_conflict_en": {
            "title": "Stocks rally as S&P 500 surges 3.2% on soft CPI",
            "publisher": "Reuters",
            "published_at": "2026-12-14 15:00",
            "url": "https://example.invalid/spx-rally",
        },
        "ndx_conflict_en": {
            "title": "Nasdaq jumps 4.1% to fresh record",
            "publisher": "Bloomberg",
            "published_at": "2026-12-14 14:30",
            "url": "https://example.invalid/ndx-jump",
        },
        "dji_conflict_zh": {
            "title": "美股收评：道指暴跌3.5%，科技股承压",
            "publisher": "财联社",
            "published_at": "2026-12-14 06:00",
            "url": "https://example.invalid/dji-drop",
        },
        "nvda_conflict_en": {
            "title": "Nvidia surges 8.5% after AI chip update",
            "publisher": "CNBC",
            "published_at": "2026-12-14 13:10",
            "url": "https://example.invalid/nvda-up",
        },
        "pltu_signed_conflict": {
            "title": "PLTU -9.4% as momentum unwinds",
            "publisher": "Seeking Alpha",
            "published_at": "2026-12-14 13:10",
            "url": "https://example.invalid/pltu-down",
        },
        "ytd_stat_ok": {
            "title": "NVDA up 45% YTD as data-center demand stays strong",
            "publisher": "WSJ",
            "published_at": "2026-12-14 12:00",
            "url": "https://example.invalid/nvda-ytd",
        },
        "peer_stock_ok": {
            "title": "Chip movers: AMD (NASDAQ: AMD) jumps 9% on server order",
            "publisher": "Barron's",
            "published_at": "2026-12-14 12:30",
            "url": "https://example.invalid/amd",
        },
        "qualitative_undated": {
            "title": "Chipmakers see mixed trading ahead of Fed meeting",
            "publisher": "MarketWatch",
            "published_at": "",
            "url": "https://example.invalid/mixed",
        },
        "prior_day_background": {
            "title": "Cloud capex outlook remains elevated into 2027",
            "publisher": "FT",
            "published_at": "2026-12-13",
            "url": "https://example.invalid/capex",
        },
    }
    kept, rejected = research_records.filter_for_context(raw, us_ctx)
    assert set(kept) == {"ytd_stat_ok", "peer_stock_ok", "qualitative_undated", "prior_day_background"}
    assert {item["key"] for item in rejected} == {
        "spx_conflict_en",
        "ndx_conflict_en",
        "dji_conflict_zh",
        "nvda_conflict_en",
        "pltu_signed_conflict",
    }

    # Unverifiable freshness gaps are disclosed in both writer-brief and rendered citations.
    assert research_records.record_disclosures(raw["qualitative_undated"], us_ctx) == [
        "发布时间未知，未核对当日盘面"
    ]
    assert research_records.record_disclosures(raw["prior_day_background"], us_ctx) == [
        "非当日（2026-12-13），仅作背景参考",
        "发布时刻未知",
    ]
    merged = research_records.merge(us_ctx, kept)
    catalog = evidence.build_catalog(merged)
    brief = build_brief(merged, catalog, market="us", phase="close", budget=3800, narrative=True)
    assert "定性标题" in brief
    assert "发布时间未知，未核对当日盘面" in brief
    assert "非当日（2026-12-13），仅作背景参考" in brief

    renderer = prose_claims.ClaimRenderer(merged)
    cited = renderer.render(
        "背景 [[/ctx/research/qualitative_undated|cite]] 与 [[/ctx/research/prior_day_background|cite]]",
        "报告",
        narrative=True,
    )
    assert "时间未知（未核对当日盘面）" in cited
    assert "时刻未知，非当日" in cited


def test_prose_claims_dedupes_slash_cite_pointers_by_parent_url():
    ctx = _hk_ctx()
    # Two different cite strings sharing the same parent record URL via `/cite` pointer.
    ctx["live_information"]["summary"]["03033"][0]["cite"] = (
        "《恒生科技ETF汇添富：12月11日融资买入4524.07万元（副本）》（Sohu，12-14 12:40 HKT）"
    )
    ctx["information"] = {
        "a": {"cite": "《同条资讯A》（Sohu，12-14 12:40 HKT）", "url": "https://news.example/shared"},
        "b": {"cite": "《同条资讯B》（Sohu，12-14 12:40 HKT）", "url": "https://news.example/shared"},
    }
    renderer = prose_claims.ClaimRenderer(ctx)
    rendered = renderer.render(
        "参考[[/ctx/information/a/cite]]、[[/ctx/information/b/cite]]。",
        "报告",
        narrative=True,
    )
    assert "同条资讯A" in rendered
    assert "同条资讯B" not in rendered


def test_universal_hard_defects_shared_by_intraday_and_brief_without_brief_false_positives(tmp_path):
    from clawock import prose_validation
    from clawock.harness import brief_postflight, intraday_postflight

    dup_cite = "《恒生科技ETF汇添富：12月11日融资买入4524.07万元》（Sohu，12-14 12:40 HKT）"
    bad_text = (
        f"执行记录 dec-83175bc44d39 与 risk-4ab7eff27f15；硬止损已逾期123；"
        f"同段重复{dup_cite}{dup_cite}。"
    )
    found = prose_validation.check_universal_hard_defects(bad_text, label="测试")
    assert len(found) == 3
    assert any("dec-83175bc44d39" in i and "risk-4ab7eff27f15" in i for i in found)
    assert any("缺少单位「天」" in i and "123" in i for i in found)
    assert any("同段重复引用" in i for i in found)

    # Intraday postflight catches universal hard defects and marks them REVISABLE.
    intraday_ctx = {
        "status": "ok",
        "market": "hk",
        "raw_wechat_block": "🇭🇰 港股盯盘",
        "anomalies": [],
        "signals_detail": [],
        "should_alert": False,
        "semantic_unchanged": True,
    }
    intraday_bad = "▎我的看法\n07226 硬止损已逾期123，挂单 dec-83175bc44d39 保持观望。\n"
    intraday_issues = intraday_postflight.validate(intraday_bad, intraday_ctx, intraday_bad)
    assert any(prose_validation.HARD_DEFECT in i and "dec-83175bc44d39" in i for i in intraday_issues)
    assert any(prose_validation.HARD_DEFECT in i and "123" in i for i in intraday_issues)
    assert prose_validation.HARD_DEFECT in intraday_postflight.REVISABLE

    # Normal intraday prose with decimal metrics passes cleanly.
    intraday_ok = "▎我的看法\n盘面平稳，无新异动，历史胜率0.48且未破关键位，继续观察。\n"
    ok_intraday_issues = intraday_postflight.validate(intraday_ok, intraday_ctx, intraday_ok)
    assert not any(prose_validation.HARD_DEFECT in i for i in ok_intraday_issues)

    # Brief postflight catches universal hard defects in both judgment and plan prose,
    # while NOT false-flagging (a) two separate tickers citing the same news item, or
    # (b) normal brief decimal metrics (`胜率 0.48`, `信心只给 0.55`).
    jpath = tmp_path / "brief-judgment.json"
    jpath.write_text(json.dumps({
        "portfolio_assessment": "整体胜率 0.48，信心只给 0.55，口的命中率是 0.61。",
        "ticker_judgments": [
            {"ticker": "03032", "sentiment_read": f"受指数影响{dup_cite}。"},
            {"ticker": "03033", "sentiment_read": f"同样受指数影响{dup_cite}。"},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    assert brief_postflight._judgment_identifier_issues(jpath) == []

    jpath.write_text(json.dumps({
        "portfolio_assessment": f"参考 risk-4ab7eff27f15，硬止损已逾期123；{dup_cite}{dup_cite}。",
        "ticker_judgments": [],
    }, ensure_ascii=False), encoding="utf-8")
    brief_issues = brief_postflight._judgment_identifier_issues(jpath)
    assert any(prose_validation.HARD_DEFECT in i and "risk-4ab7eff27f15" in i for i in brief_issues)
    assert any(prose_validation.HARD_DEFECT in i and "123" in i for i in brief_issues)
    assert any(prose_validation.HARD_DEFECT in i and "同段重复引用" in i for i in brief_issues)

    plan_issues = brief_postflight._plan_self_reference_issues({
        "decisions": [{
            "rationale": "跟踪 dec-83175bc44d39，硬止损已逾期123。",
            "condition": {"description": "维持现有观察"},
        }]
    })
    assert any(prose_validation.HARD_DEFECT in i and "dec-83175bc44d39" in i for i in plan_issues)
    assert any(prose_validation.HARD_DEFECT in i and "123" in i for i in plan_issues)


def test_bind_revise_then_submit_revise_falls_closed_instead_of_silent_empty(tmp_path, monkeypatch):
    """P1-4: consuming the revise budget on bind_revise + hitting HARD_DEFECT on first submit
    must trigger a second submit so postflight delivers the fail-closed data block."""
    ctx = _hk_ctx()
    packet = tmp_path / "packet"
    packet.mkdir()
    (packet / "context.json").write_text(json.dumps(ctx, ensure_ascii=False), encoding="utf-8")
    final_prose = packet / "report-prose.md"

    writer_turns: list[str] = []

    class BindFailThenHardDefectWriter(FakeWriter):
        def generate(self, request):
            writer_turns.append("generate")
            return self._draft(request, "{{nonexistent.token}}", "s1")

        def revise(self, request, draft, issues):
            writer_turns.append("bind_revise")
            # Fixes the unknown token, but leaves a HARD_DEFECT typo (00228).
            bad = _CLEAN_PROSE.replace("02208 仍需等待", "00228类的风电个股需等待")
            return self._draft(request, bad, draft.session)

    submit_calls: list[int] = []

    def fake_clawock(_args, argv, _timeout):
        if argv[:2] == ["report", "prepare"]:
            return (
                0,
                {"status": "ok", "context_id": ctx["context_id"],
                 "context": {"complete": True, "prose_path": str(final_prose)}},
                "",
            )
        assert argv[:2] == ["report", "submit"]
        call_no = len(submit_calls) + 1
        submit_calls.append(call_no)
        prose = final_prose.read_text(encoding="utf-8")
        _, issues = report.prepare_report(ctx, prose, tmp_path, narrative=True)
        assert report.categorize(issues) == "fail"
        if call_no == 1:
            # First submit claims one-shot revision lock and delivers nothing.
            return (
                0,
                {
                    "status": "revise",
                    "context_id": ctx["context_id"],
                    "issues": [{"severity": "error", "path": "/prose", "message": i} for i in issues],
                },
                "",
            )
        # Second submit sees revision lock taken and delivers fail-closed data block.
        return (
            2,
            {
                "status": "fail",
                "context_id": ctx["context_id"],
                "delivered": "data-block only (prose rejected)",
                "delivery": {"wechat_sent": True, "telegram_sent": True},
            },
            "",
        )

    args = run.build_parser().parse_args([
        "--job", "港股午后快报", "--mode", "fast", "--research", "none",
        "--writer", "fake", "--workspace", str(tmp_path),
        "--ledger", str(tmp_path / "runs.jsonl"),
    ])
    run.apply_mode(args)
    monkeypatch.setattr(run, "_clawock", fake_clawock)
    monkeypatch.setattr(run, "get_writer", lambda _name: BindFailThenHardDefectWriter())

    rc = run._pipeline(args, {"market": "hk", "phase": "pm"}, "t-exhausted")
    assert rc == 2  # degraded run still exits 2 honestly
    assert writer_turns == ["generate", "bind_revise"]  # no 3rd writer call
    assert submit_calls == [1, 2]  # second submit fires for fail-closed data block
    rows = [json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert any(r["event"] == "bind_revise" for r in rows)
    assert any(r["event"] == "revision_exhausted" for r in rows)
    submits = [r for r in rows if r["event"] == "submit"]
    assert len(submits) == 2
    assert submits[0]["status"] == "revise"
    assert submits[1]["status"] == "fail"
    assert submits[1]["after_exhausted"] is True
    assert submits[1]["delivery"]["wechat_sent"] is True


def test_submit_revise_writer_error_still_triggers_fail_closed_delivery(tmp_path, monkeypatch):
    """If writer.revise crashes after first submit claimed revision lock, re-submit fail-closed."""
    from clawock.reporting.writers.base import WriterError

    ctx = _hk_ctx()
    packet = tmp_path / "packet"
    packet.mkdir()
    (packet / "context.json").write_text(json.dumps(ctx, ensure_ascii=False), encoding="utf-8")
    final_prose = packet / "report-prose.md"

    class CrashOnReviseWriter(FakeWriter):
        def generate(self, request):
            bad = _CLEAN_PROSE.replace("02208 仍需等待", "00228类的风电个股需等待")
            return self._draft(request, bad, "s1")

        def revise(self, request, draft, issues):
            raise WriterError("writer timeout")

    submit_calls = []

    def fake_clawock(_args, argv, _timeout):
        if argv[:2] == ["report", "prepare"]:
            return (
                0,
                {"status": "ok", "context_id": ctx["context_id"],
                 "context": {"complete": True, "prose_path": str(final_prose)}},
                "",
            )
        submit_calls.append(len(submit_calls) + 1)
        if len(submit_calls) == 1:
            return 0, {"status": "revise", "issues": [{"severity": "error", "message": "typo"}]}, ""
        return 2, {"status": "fail", "delivery": {"wechat_sent": True, "telegram_sent": True}}, ""

    args = run.build_parser().parse_args([
        "--job", "港股午后快报", "--mode", "fast", "--research", "none",
        "--writer", "fake", "--workspace", str(tmp_path),
        "--ledger", str(tmp_path / "runs.jsonl"),
    ])
    run.apply_mode(args)
    monkeypatch.setattr(run, "_clawock", fake_clawock)
    monkeypatch.setattr(run, "get_writer", lambda _name: CrashOnReviseWriter())

    rc = run._pipeline(args, {"market": "hk", "phase": "pm"}, "t-revise-err")
    assert rc == 2
    assert submit_calls == [1, 2]
    rows = [json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert any(r["event"] == "writer_error" and r.get("after_revise") for r in rows)
    submits = [r for r in rows if r["event"] == "submit"]
    assert submits[-1]["after_revise_error"] is True
    assert submits[-1]["delivery"]["wechat_sent"] is True


def test_prose_markdown_collapses_blank_lines_and_cleans_token_glitches():
    from clawock.harness import chat_card

    raw = (
        "▎情绪面\n\n"
        "第一段：RKLB 的消息：《8-K》（SEC，2026-12-15）。\n\n\n"
        "▎技术面\n\n"
        "已对账。  当前信号正常（）。\n\n"
        "▎操作建议\n"
        "1) 保持观望。\n"
    )
    rendered = chat_card.prose_markdown(raw)
    assert "\n\n\n" not in rendered
    assert "**情绪面**\n第一段：（RKLB）《8-K》（SEC，2026-12-15）。" in rendered
    assert "**技术面**\n已对账。当前信号正常。" in rendered
    assert "**操作建议**\n1. 保持观望。" in rendered
    assert "（）" not in rendered


def test_prose_claims_rounds_raw_pct_floats_and_adds_recurrence_count_unit():
    ctx = {
        "prose_claims_version": 1,
        "holdings": {
            "RKLX": {"ticker": "RKLX", "today_change_pct": -14.4592},
            "SPCH": {"ticker": "SPCH", "today_change_pct": 0.2304},
        },
        "risk_followups": {"rows": [{"ticker": "RKLX", "review_at": "2026-12-31", "recurrence_count": 6}]},
    }
    catalog = evidence.build_catalog(ctx)
    bound, _ = evidence.render(
        "RKLX {{holdings.RKLX.today_change_pct}}，SPCH {{holdings.SPCH.today_change_pct}}，"
        "累计 {{risk_followups.rows.0.recurrence_count}}次。",
        catalog,
    )
    assert bound.endswith("[[/ctx/risk_followups/rows/0/recurrence_count]]。")
    renderer = prose_claims.ClaimRenderer(ctx)
    out = renderer.render(bound, "报告")
    assert out == "RKLX -14.46%，SPCH 0.23%，累计 6 次。"
    assert renderer.issues == []

