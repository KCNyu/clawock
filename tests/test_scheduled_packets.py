import json

import pytest

from clawock.reporting import intraday, run
from clawock.scheduling import execution_for_job, load_contract


@pytest.mark.parametrize(
    "mode,status", [("no_change", "no_change"), ("unchanged_receipt", "pass")]
)
def test_short_circuit(tmp_path, monkeypatch, mode, status):
    job = {"name": "盘中盯盘", "market": "hk"}
    job["_execution_profile"] = execution_for_job(load_contract(), job)
    args = run.build_parser().parse_args(
        ["--job", job["name"], "--workspace", str(tmp_path)]
    )
    args.ledger = tmp_path / "ledger"
    run._apply_slot_profile(args, job)

    def prepare(args, argv, timeout):
        assert argv[:2] == ["intraday", "prepare"]
        return (
            0,
            {"stage": "submit", "status": status, "context": {"delivery_mode": mode}},
            "",
        )

    monkeypatch.setattr(run, "_clawock", prepare)
    assert run._packet_pipeline(args, job, "test") == 0
    assert json.loads(args.ledger.read_text())["status"] == status


def test_review_and_unchanged(tmp_path):
    prose, side = tmp_path / "prose", tmp_path / "side"
    receipt = {
        "context": {
            "prose_path": str(prose),
            "sidecar_path": str(side),
            "authoring": {
                "next_trigger_refs": {
                    "A": {"above": "[[/ctx/trigger_prices/A/0|above]]"}
                }
            },
        }
    }
    assert (
        intraday.save(
            tmp_path, receipt, {"prose_claims_version": 2, "delivery_mode": "review_candidate"}, "SILENT"
        )
        == "silent"
    )
    assert prose.read_bytes() == b"SILENT" and not side.exists()
    intraday.save(
        tmp_path,
        receipt,
        {"prose_claims_version": 2, "delivery_mode": "full_delta", "semantic_unchanged": True},
        "",
    )
    assert "本档无实质变化" in prose.read_text()
    assert "下一触发：[[/ctx/trigger_prices/A/0|above]]" in prose.read_text()


def _unchanged_ctx(**over):
    ctx = {
        "market": "hk",
        "date": "2026-12-17",
        "delivery_mode": "full_delta",
        "semantic_unchanged": True,
        "prose_claims_version": 1,
        "full_holdings": [{"ticker": "00100", "pct_1d": 5.0}],
        "trigger_prices": {"00100": [{"price": "215.6", "current": True}]},
        "raw_wechat_block": (
            "🇭🇰 港股盯盘 | 12/17 14:33 HKT\n\n"
            "| 代码 | 股 |\n|:--|--:|\n| 00100 | 1 |"
        ),
    }
    ctx.update(over)
    return ctx


def _unchanged_receipt(tmp_path, ctx):
    prose = tmp_path / "prose"
    side = tmp_path / "side"
    receipt = {
        "context": {
            **ctx,
            "prose_path": str(prose),
            "sidecar_path": str(side),
            "authoring": {
                "next_trigger_refs": {
                    "00100": {
                        "above": "[[/ctx/trigger_prices/00100/0|above]]",
                        "below": "[[/ctx/trigger_prices/00100/0|below]]",
                    }
                }
            },
        }
    }
    return receipt, prose, side


@pytest.mark.usefixtures("historical_publication_replay")
def test_unchanged_slot_delivers_the_model_judgment(tmp_path):
    ctx = _unchanged_ctx()
    receipt, prose, side = _unchanged_receipt(tmp_path, ctx)
    # Two-key drafts from older writers stay valid; the self-report defaults false.
    draft = {
        "prose": (
            "▎我的看法\n本档整体判断不变，00100 涨[[/ctx/full_holdings/0/pct_1d]]，"
            "先观望不追，继续等突破。\n"
            "下一触发：[[/ctx/trigger_prices/00100/0|above]]"
        ),
        "sidecar": {"status_banner": "等待突破", "movers": {"00100": "先观望不追"}},
    }
    detail = {}
    assert (
        intraday.save(tmp_path, receipt, ctx, json.dumps(draft), detail=detail)
        == "authored"
    )
    assert prose.read_text() == draft["prose"]
    assert detail["fallback_reason"] is None
    assert not detail.get("minimum_applied")
    assert detail["semantic_unchanged"] is True
    assert detail["new_signal_claim"] is False
    assert detail["prose_chars"] == len(draft["prose"])
    assert json.loads(side.read_text()) == draft["sidecar"]
    _, _, issues, _ = intraday.post.prepare_prose(ctx, prose.read_text(), tmp_path)
    assert intraday.post.categorize(issues) == "pass", issues


@pytest.mark.usefixtures("historical_publication_replay")
def test_unchanged_slot_rolls_back_when_writer_reports_a_new_signal(tmp_path):
    ctx = _unchanged_ctx()
    receipt, prose, side = _unchanged_receipt(tmp_path, ctx)
    draft = {
        "prose": (
            "▎我的看法\n本档整体判断不变，00100 涨[[/ctx/full_holdings/0/pct_1d]]，"
            "先观望不追，继续等突破。\n"
            "下一触发：[[/ctx/trigger_prices/00100/0|above]]"
        ),
        "new_signal_claim": True,
        "sidecar": {"status_banner": "等待突破", "movers": {"00100": "先观望不追"}},
    }
    detail = {}
    assert (
        intraday.save(tmp_path, receipt, ctx, json.dumps(draft), detail=detail)
        == "fallback_deterministic_card"
    )
    expected = intraday.minimum(ctx, receipt["context"])
    assert prose.read_text() == expected
    assert "本档无实质变化" in expected
    assert detail["minimum_applied"] is True
    assert detail["fallback_reason"] == "semantic_unchanged_new_signal"
    assert detail["new_signal_claim"] is True
    assert detail["semantic_unchanged"] is True
    assert detail["prose_chars"] == len(expected)
    assert json.loads(side.read_text()) == draft["sidecar"]
    # The minimum card is a valid fallback body, never a fail-closed data block.
    _, _, issues, _ = intraday.post.prepare_prose(ctx, prose.read_text(), tmp_path)
    assert intraday.post.categorize(issues) == "pass", issues


@pytest.mark.usefixtures("historical_publication_replay")
def test_unchanged_slot_does_not_text_match_new_signal_words(tmp_path):
    ctx = _unchanged_ctx()
    receipt, prose, side = _unchanged_receipt(tmp_path, ctx)
    draft = {
        "prose": (
            "▎我的看法\n本档无实质变化，但 00100 出现新异动[[/ctx/full_holdings/0/pct_1d]]，"
            "先观望不追。\n"
            "下一触发：[[/ctx/trigger_prices/00100/0|above]]"
        ),
        "new_signal_claim": False,
        "sidecar": {"status_banner": "等待突破", "movers": {"00100": "先观望不追"}},
    }
    detail = {}
    assert (
        intraday.save(tmp_path, receipt, ctx, json.dumps(draft), detail=detail)
        == "authored"
    )
    assert prose.read_text() == draft["prose"]
    assert detail["fallback_reason"] is None
    assert detail["new_signal_claim"] is False
    assert not detail.get("minimum_applied")
    assert json.loads(side.read_text()) == draft["sidecar"]


@pytest.mark.usefixtures("historical_publication_replay")
def test_changed_slot_ignores_new_signal_self_report(tmp_path):
    ctx = _unchanged_ctx(semantic_unchanged=False)
    receipt, prose, side = _unchanged_receipt(tmp_path, ctx)
    draft = {
        "prose": (
            "▎我的看法\n00100 涨[[/ctx/full_holdings/0/pct_1d]]，先观望不追，继续等突破。\n"
            "下一触发：[[/ctx/trigger_prices/00100/0|above]]"
        ),
        "new_signal_claim": True,
        "sidecar": {"status_banner": "等待突破", "movers": {"00100": "先观望不追"}},
    }
    detail = {}
    assert (
        intraday.save(tmp_path, receipt, ctx, json.dumps(draft), detail=detail)
        == "authored"
    )
    assert prose.read_text() == draft["prose"]
    assert detail["fallback_reason"] is None
    assert detail["semantic_unchanged"] is False
    assert json.loads(side.read_text()) == draft["sidecar"]


@pytest.mark.usefixtures("historical_publication_replay")
def test_unchanged_short_honest_quiet_prose_still_passes(tmp_path):
    ctx = _unchanged_ctx()
    receipt, prose, _ = _unchanged_receipt(tmp_path, ctx)
    draft = {
        "prose": (
            "▎我的看法\n本档无实质变化。\n"
            "下一触发：[[/ctx/trigger_prices/00100/0|above]]"
        ),
        "sidecar": {"status_banner": "等待", "movers": {}},
    }
    detail = {}
    assert (
        intraday.save(tmp_path, receipt, ctx, json.dumps(draft), detail=detail)
        == "authored"
    )
    assert prose.read_text() == draft["prose"]
    assert detail["fallback_reason"] is None
    _, _, issues, _ = intraday.post.prepare_prose(ctx, prose.read_text(), tmp_path)
    assert not any("太敷衍" in str(i) for i in issues), issues
    assert not any("盘中判断需引用" in str(i) for i in issues), issues
    assert intraday.post.categorize(issues) == "pass", issues


@pytest.mark.usefixtures("historical_publication_replay")
def test_unchanged_long_judgment_without_reference_is_delivered(tmp_path):
    ctx = _unchanged_ctx()
    receipt, prose, side = _unchanged_receipt(tmp_path, ctx)
    draft = {
        "prose": (
            "▎我的看法\n本档无实质变化，今日持仓整体走势偏强，先继续观察等待突破，"
            "不追高也不加仓，等待更明确的量价确认信号再决定是否行动，暂时维持原判断。\n"
            "下一触发：[[/ctx/trigger_prices/00100/0|above]]"
        ),
        "new_signal_claim": False,
        "sidecar": {"status_banner": "等待", "movers": {}},
    }
    detail = {}
    assert (
        intraday.save(tmp_path, receipt, ctx, json.dumps(draft), detail=detail)
        == "authored"
    )
    assert prose.read_text() == draft["prose"]
    assert detail["fallback_reason"] is None
    assert not detail.get("minimum_applied")
    assert json.loads(side.read_text()) == draft["sidecar"]
    _, _, issues, _ = intraday.post.prepare_prose(ctx, prose.read_text(), tmp_path)
    assert not any("盘中判断需引用" in str(i) for i in issues), issues
    assert intraday.post.categorize(issues) == "pass", issues


@pytest.mark.parametrize(
    "fabricated",
    [
        "组合今日上涨 5.0%，先继续观察等待突破，不追高也不加仓，等待更明确的量价确认信号再决定是否行动，暂时维持原判断。",
        "现价 215.6 附近震荡，先继续观察等待突破，不追高也不加仓，等待更明确的量价确认信号再决定是否行动，暂时维持原判断。",
        "据公告业绩大增，先继续观察等待突破，不追高也不加仓，等待更明确的量价确认信号再决定是否行动，暂时维持原判断。",
        "详见 https://example.com/a ，先继续观察等待突破，不追高也不加仓，等待更明确的量价确认信号再决定是否行动，暂时维持原判断。",
    ],
)
@pytest.mark.usefixtures("historical_publication_replay")
def test_unchanged_judgment_without_reference_rejects_unbound_claims(tmp_path, fabricated):
    ctx = _unchanged_ctx()
    receipt, prose, side = _unchanged_receipt(tmp_path, ctx)
    draft = {
        "prose": "▎我的看法\n本档无实质变化，" + fabricated + "\n"
        "下一触发：[[/ctx/trigger_prices/00100/0|above]]",
        "new_signal_claim": False,
        "sidecar": {"status_banner": "等待", "movers": {}},
    }
    detail = {}
    assert (
        intraday.save(tmp_path, receipt, ctx, json.dumps(draft), detail=detail)
        == "fallback_deterministic_card"
    )
    assert detail["fallback_reason"] == "claim_failure"
    assert "本档无实质变化" in prose.read_text()
    assert not side.exists()


@pytest.mark.usefixtures("historical_publication_replay")
def test_changed_judgment_still_needs_a_reference(tmp_path):
    ctx = _unchanged_ctx(semantic_unchanged=False)
    receipt, prose, side = _unchanged_receipt(tmp_path, ctx)
    draft = {
        "prose": (
            "▎我的看法\n本档无实质变化，今日持仓整体走势偏强，先继续观察等待突破，"
            "不追高也不加仓，等待更明确的量价确认信号再决定是否行动，暂时维持原判断。\n"
            "下一触发：[[/ctx/trigger_prices/00100/0|above]]"
        ),
        "new_signal_claim": False,
        "sidecar": {"status_banner": "等待", "movers": {}},
    }
    detail = {}
    assert (
        intraday.save(tmp_path, receipt, ctx, json.dumps(draft), detail=detail)
        == "fallback_deterministic_card"
    )
    assert detail["fallback_reason"] == "claim_failure"
    assert "本档归因暂缺" in prose.read_text()
    assert not side.exists()


@pytest.mark.usefixtures("historical_publication_replay")
def test_authored_ticker_is_bound_and_sidecar_stays_narrative(tmp_path, monkeypatch):
    path = tmp_path / "prose"
    side = tmp_path / "side"
    context = {"prose_path": str(path), "sidecar_path": str(side)}
    ctx = {"delivery_mode": "full_delta", "full_holdings": [{"ticker": "ABC"}]}
    monkeypatch.setattr(intraday.post, "prepare_prose", lambda *a: ("", "", [], ()))
    data = {"status_banner": "等待确认", "movers": {"ABC": "未有归因"}}
    draft = {
        "prose": "▎我的看法\nABC等待确认。\n下一触发：[[/ctx/trigger_prices/ABC/0|above]]",
        "sidecar": data,
    }
    assert (
        intraday.save(tmp_path, {"context": context}, ctx, json.dumps(draft))
        == "authored"
    )
    assert "[[/ctx/full_holdings/0/ticker]]" in path.read_text()
    assert "[[/ctx/trigger_prices/ABC/0|above]]" in path.read_text()
    assert json.loads(side.read_text()) == data


def test_inline_proxy_and_status_preserve_trigger_and_direction():
    token = "[[/ctx/trigger_prices/BASE/2|above]]"
    ctx = {
        "strategy_checks": [{"ticker": "LEV", "status": "clear"}],
        "peer_scan": {"LEV": {"anchor_ticker": "BASE"}},
    }
    from clawock import prose_claims

    ctx.update(prose_claims_version=2, trigger_prices={"BASE": [{}, {}, {"price": 11}]})
    line = "下一触发：" + token
    renderer = prose_claims.ClaimRenderer(ctx)
    assert renderer.render("[[/ctx/strategy_checks/0/status|status]]", "status") == "未触发"
    assert renderer.triggers(line, "下一触发：") == "下一触发：BASE 站上11"
    assert not renderer.blocking_issues
    for fragment in ("LEV站上", "BASE跌破", "代理标的跌破"):
        invalid = prose_claims.ClaimRenderer(ctx)
        assert not invalid.triggers("下一触发：" + fragment + token, "下一触发：")
        assert invalid.blocking_issues
    assert not prose_claims.ClaimRenderer({}).triggers(line, "下一触发：")


def _status_receipt(tmp_path, status, **over):
    ctx = {
        "market": "us",
        "date": "2026-12-18",
        "delivery_mode": "full_delta",
        "semantic_unchanged": False,
        "prose_claims_version": 1,
        "full_holdings": [{"ticker": "RKLX", "pct_1d": 7.97}],
        "mover_news": {"tickers": {"RKLX": {"status": status}}},
        "trigger_prices": {"RKLX": [{"price": "8.67", "current": True}]},
        "raw_wechat_block": "US intraday fixture",
    }
    ctx.update(over)
    receipt = {
        "context": {
            **ctx,
            "prose_path": str(tmp_path / "prose"),
            "sidecar_path": str(tmp_path / "side"),
            "authoring": {
                "next_trigger_refs": {
                    "RKLX": {"below": "[[/ctx/trigger_prices/RKLX/0|below]]"}
                }
            },
        }
    }
    return receipt, ctx


def _status_draft(token):
    return {
        "prose": (
            "▎我的看法\nRKLX 涨[[/ctx/full_holdings/0/pct_1d]]，SEC 今日提交的 8-K "
            "是当前硬信息，但披露细节尚未提取，不能直接解释上涨方向 "
            f"{token}。这笔反弹没有消除仍未结的纪律项，我先观察执行状态。\n"
            "下一触发：[[/ctx/trigger_prices/RKLX/0|below]]"
        ),
        "sidecar": {"status_banner": "观察", "movers": {"RKLX": "观察"}},
    }


@pytest.mark.parametrize("token, repairs", [
    ("[[/ctx/mover_news/tickers/RKLX/status]]", ["status_path"]),
    ("[[/ctx/mover_news/tickers/RKLX/status|status]]", []),
])
@pytest.mark.usefixtures("historical_publication_replay")
def test_registered_status_token_is_displayed_and_bare_path_is_upgraded(
    tmp_path, token, repairs
):
    receipt, ctx = _status_receipt(tmp_path, "found")
    detail = {}
    assert intraday.save(
        tmp_path, receipt, ctx, json.dumps(_status_draft(token)), detail=detail
    ) == "authored"
    assert detail["fallback_reason"] is None
    assert detail["repairs"] == repairs
    saved = (tmp_path / "prose").read_text()
    assert "[[/ctx/mover_news/tickers/RKLX/status|status]]" in saved
    _, _, issues, _ = intraday.post.prepare_prose(ctx, saved, tmp_path)
    assert intraday.post.categorize(issues) != "fail", issues


@pytest.mark.parametrize("token", [
    "[[/ctx/mover_news/tickers/RKLX/status]]",
    "[[/ctx/mover_news/tickers/RKLX/status|status]]",
])
@pytest.mark.usefixtures("historical_publication_replay")
def test_unregistered_status_token_is_kept_and_rendered_readably(
    tmp_path, token
):
    receipt, ctx = _status_receipt(tmp_path, "future_state")
    detail = {}
    assert intraday.save(
        tmp_path, receipt, ctx, json.dumps(_status_draft(token)), detail=detail
    ) == "authored"
    assert detail["fallback_reason"] is None
    assert detail["repairs"] == []
    saved = (tmp_path / "prose").read_text()
    assert token in saved
    assert "RKLX 涨[[/ctx/full_holdings/0/pct_1d]]" in saved
    assert "不能直接解释上涨方向" in saved
    assert "我先观察执行状态" in saved
    assert (tmp_path / "side").exists()
    rendered, model_text, issues, _ = intraday.post.prepare_prose(ctx, saved, tmp_path)
    assert intraday.post.categorize(issues) != "fail", issues
    assert "状态未登记" in model_text
    assert "[[/ctx/" not in model_text
    assert "[[/ctx/" not in rendered


def test_missing_outer_brace_preserves_validation_and_rejects_partial_data():
    data = {
        "prose": "完整",
        "new_signal_claim": False,
        "sidecar": {"status_banner": "等待确认", "movers": {}},
    }
    raw = json.dumps(data, ensure_ascii=False)
    assert intraday._draft(raw[:-1]) == data
    assert intraday._draft(raw[:-1] + "\n") == data
    assert intraday._draft(raw[:-1] + "\n\n") == data
    legacy = {"prose": "完整", "sidecar": {"status_banner": "等待确认", "movers": {}}}
    assert intraday._draft(json.dumps(legacy, ensure_ascii=False)[:-1]) == legacy
    after_sidecar = {**legacy, "new_signal_claim": False}
    assert intraday._draft(json.dumps(after_sidecar, ensure_ascii=False)) == after_sidecar
    for bad in (
        raw[:-2],
        raw[:-4],
        raw + "junk",
        '{"prose":"重复",' + raw[1:-1],
        '{"prose":"完整","sidecar":{}',
        '{"prose":"完整","sidecar":{"status_banner":"等待","movers":[]}',
        json.dumps({**legacy, "extra": True}, ensure_ascii=False),
        json.dumps({**legacy, "new_signal_claim": "false"}, ensure_ascii=False),
        json.dumps(after_sidecar, ensure_ascii=False)[:-1],
    ):
        with pytest.raises(ValueError):
            intraday._draft(bad)


def test_recovered_draft_still_fails_invalid_claims(tmp_path, monkeypatch):
    context = {
        "prose_path": str(tmp_path / "prose"),
        "sidecar_path": str(tmp_path / "side"),
        "authoring": {"next_trigger_refs": {}},
    }
    draft = {"prose": "错误判断", "sidecar": {"status_banner": "等待", "movers": {}}}
    monkeypatch.setattr(intraday.post, "prepare_prose", lambda *a: ("", "", ["下一触发"], ()))
    status = intraday.save(
        tmp_path, {"context": context}, {}, json.dumps(draft)[:-1]
    )
    assert status == "fallback_deterministic_card"
    assert not (tmp_path / "side").exists()


@pytest.mark.usefixtures("historical_publication_replay")
def test_cite_pseudo_field_is_repaired_through_registered_display(tmp_path, monkeypatch):
    path = tmp_path / "prose"
    side = tmp_path / "side"
    context = {
        "prose_path": str(path),
        "sidecar_path": str(side),
        "authoring": {"next_trigger_refs": {}},
    }
    ctx = {"delivery_mode": "full_delta"}
    seen = []
    monkeypatch.setattr(
        intraday.post,
        "prepare_prose",
        lambda _ctx, prose, _root: (seen.append(prose) or (prose, prose, [], ())),
    )
    data = {"status_banner": "等待", "movers": {}}
    draft = {
        "prose": "▎我的看法\n消息见 [[/ctx/anomaly_search/00100/items/0/cite]]。",
        "sidecar": data,
    }
    detail = {}
    status = intraday.save(
        tmp_path, {"context": context}, ctx, json.dumps(draft), detail=detail
    )
    assert status == "authored"
    assert "[[/ctx/anomaly_search/00100/items/0|cite]]" in seen[0]
    assert detail["repairs"] == ["cite_path"]
    assert detail["fallback_reason"] is None


def test_fallback_detail_distinguishes_missing_writer_output_from_rejected_draft(
    tmp_path, monkeypatch
):
    context = {
        "prose_path": str(tmp_path / "prose"),
        "sidecar_path": str(tmp_path / "side"),
        "authoring": {"next_trigger_refs": {}},
    }
    detail = {}
    assert (
        intraday.save(
            tmp_path, {"context": context}, {"prose_claims_version": 2, "delivery_mode": "full_delta"}, "", detail=detail
        )
        == "fallback_deterministic_card"
    )
    assert detail["fallback_reason"] == "no_writer_output"
    detail = {}
    intraday.save(
        tmp_path, {"context": context}, {"prose_claims_version": 2, "delivery_mode": "full_delta"}, "{bad", detail=detail
    )
    assert detail["fallback_reason"] == "invalid_json"
    draft = {"new_signal_claim": False, "prose": "正文", "sidecar": {"status_banner": "等待", "movers": {}}}
    monkeypatch.setattr(
        intraday.post,
        "prepare_prose",
        lambda *a: (
            "",
            "",
            ["事实引用 盘中判断 /ctx/anomaly_search/00100/items/0/cite：本代没有该字段"],
            (),
        ),
    )
    detail = {}
    assert (
        intraday.save(
            tmp_path,
            {"context": context},
            {"prose_claims_version": 2, "delivery_mode": "full_delta"},
            json.dumps(draft),
            detail=detail,
        )
        == "fallback_deterministic_card"
    )
    assert detail["fallback_reason"] == "reference_missing_field"
    assert detail["issue_count"] == 1
    assert "本档归因暂缺" in (tmp_path / "prose").read_text()
    assert not (tmp_path / "side").exists()


def test_reference_fields_expose_exact_anomaly_cite_tokens():
    from clawock import prose_claims

    context = {
        "market": "hk",
        "date": "2026-12-17",
        "prose_claims_version": 1,
        "anomaly_search": {
            "00100": {
                "items": [
                    {
                        "title": "标题",
                        "url": "https://example.com/a",
                        "publisher": "来源",
                        "filed_date": "2026-12-17",
                    }
                ]
            }
        },
    }
    _, fields = prose_claims.reference_contract(context)
    entry = fields["/ctx/anomaly_search/00100/items/0"]
    assert entry["display"] == ["cite"]
    assert entry["token"] == "[[/ctx/anomaly_search/00100/items/0|cite]]"


@pytest.mark.parametrize("scenario", ["pass", "author_error", "revise", "fail", "delivered", "repair"])
def test_intraday_publishes_only_through_submit(tmp_path, monkeypatch, scenario):
    from clawock.reporting.writers.fake import FakeWriter

    job = {"name": "盘中盯盘", "market": "hk"}
    job["_execution_profile"] = execution_for_job(load_contract(), job)
    args = run.build_parser().parse_args(
        ["--job", job["name"], "--workspace", str(tmp_path)]
    )
    args.ledger = tmp_path / "ledger"
    run._apply_slot_profile(args, job)
    (tmp_path / "context.json").write_text("{}")
    calls = []

    def phase(args, argv, timeout):
        calls.append(argv[1])
        if argv[1] == "prepare":
            context = dict(complete=True, prose_path=str(tmp_path / "prose"))
            return 0, dict(context=context, context_id="gen", status="ok"), ""
        assert argv[argv.index("--context-id") + 1] == "gen"
        assert ("--data-only" in argv) == (scenario == "author_error" or calls.count("submit") == 2)
        if scenario in ("revise", "delivered", "fail") and calls.count("submit") == 1:
            return 0, dict(status="fail" if scenario == "fail" else "revise",
                           delivery={"telegram_sent": scenario == "delivered"}), ""
        return 0, dict(status="pass"), ""

    monkeypatch.setattr(run, "_clawock", phase)
    monkeypatch.setattr(run, "get_writer", lambda name: FakeWriter())
    monkeypatch.setattr(run, "_start_overlapped_prepublish", lambda *a: pytest.fail("early build"))
    monkeypatch.setattr(intraday, "prompt", lambda *a: "fixture")
    outcome = "fallback_deterministic_card" if scenario == "author_error" else "authored"

    def save(*args, detail):
        calls.append("save")
        if scenario == "repair" and calls.count("save") == 1:
            detail.update(issue_count=1, issue_sample=["事实引用缺失"])
            return "fallback_deterministic_card"
        return outcome

    monkeypatch.setattr(intraday, "save", save)
    assert run._packet_pipeline(args, job, "test") == (2 if scenario in ("fail", "delivered") else 0)
    assert calls == ["prepare"] + ["save"] * (2 if scenario == "repair" else 1) + ["submit"] + (["submit"] if scenario == "revise" else [])


@pytest.mark.parametrize("retry", [False, True, "timeout", "nested", "validation", "twice", "delivered"])
def test_brief_packet_pipeline_records_author_detail_without_keyword_clash(tmp_path, monkeypatch, retry):
    from clawock.reporting import morning
    from clawock.reporting.writers.fake import FakeWriter

    job = {"name": "盘前深度简报"}
    job["_execution_profile"] = execution_for_job(load_contract(), job)
    args = run.build_parser().parse_args(
        ["--job", job["name"], "--workspace", str(tmp_path)]
    )
    args.ledger = tmp_path / "ledger"
    run._apply_slot_profile(args, job)
    source = tmp_path / "context.json"
    source.write_text(json.dumps({"prose_claims_version": 2}))
    author_paths = {key: tmp_path / key for key in ("plan", "judgment", "insights")}
    payload = json.dumps({key: {"value": key} for key in author_paths}, ensure_ascii=False)

    submits = []

    def phase(args, argv, timeout):
        if argv[1] == "prepare":
            context = dict(complete=True, author_paths=author_paths)
            return 0, dict(context=context, context_id="gen", status="ok"), ""
        submits.append(argv)
        assert ("--data-only" in argv) == (retry == "timeout" or (retry == "twice" and len(submits) == 2))
        if retry in ("validation", "twice", "delivered") and len(submits) == 1:
            return 0, dict(status="revise", context_id="gen", issues=["limit exceeded"],
                           delivery=dict(publication_ready=False, commit_ok=False,
                                         telegram_sent=retry == "delivered")), ""
        assert argv[1] == "submit"
        assert argv[argv.index("--context-id") + 1] == "gen"
        return 0, dict(status="pass"), ""

    monkeypatch.setattr(run, "_clawock", phase)
    monkeypatch.setattr(run, "get_writer", lambda name: FakeWriter())
    monkeypatch.setattr(morning, "packet", lambda root, receipt: (tmp_path, source))
    monkeypatch.setattr(morning, "prompt", lambda *a: "fixture")
    broken = '{"plan":{"judgment":{},"insights":{}}' if retry == "nested" else '{"judge":1,"judge":2}'
    monkeypatch.setattr(
        FakeWriter,
        "generate",
        lambda self, request: self._draft(request, broken if retry and retry not in ("validation", "delivered") else payload, "fake-1"),
    )

    def revise(self, request, draft, issues):
        from clawock.reporting.writers.base import build_revise_prompt

        if retry == "validation":
            assert issues == ["limit exceeded"]
        elif retry == "nested":
            assert issues[0]["fallback_reason"] == "invalid_draft"
        else:
            assert issues[0]["duplicate_field"] == "judge"
        assert "完整三对象 JSON" in build_revise_prompt(request, draft, issues)
        if retry == "timeout":
            from clawock.reporting.writers.mcode import McodeWriter

            assert McodeWriter()._call_timeout(request, lightweight=True) == args.call_timeout
            assert args.call_timeout > 50
            raise run.WriterError("writer timed out")
        return self._draft(request, payload, "fake-2")

    monkeypatch.setattr(FakeWriter, "revise", revise)
    assert run._packet_pipeline(args, job, "test") == (2 if retry == "delivered" else 0)
    events = [json.loads(line) for line in args.ledger.read_text().splitlines()]
    assert len(submits) == (2 if retry in ("validation", "twice") else 1)
    assert sum(e["event"] == "brief_retry" for e in events) == int(bool(retry) and retry != "delivered")
    author = [event for event in events if event["event"] == "author"][-1]
    if retry == "twice":
        assert author["status"] == "fallback_deterministic_card"
        return
    if retry == "timeout":
        assert author["status"] == "fallback_deterministic_card"
        assert not any(path.exists() for path in author_paths.values())
        assert [e["reason"] for e in events if e["event"] == "brief_retry_failed"] == ["timeout"]
        return
    assert author["status"] == "authored"
    assert author["writer_draft"] is True
    assert author["draft_chars"] == len(payload)
    assert author["fallback_reason"] is None
    assert author["repairs"] == []
    for key, path in author_paths.items():
        assert json.loads(path.read_text()) == {
            "value": key,
            "context_generation_id": "gen",
        }


def test_bad_snapshot_retry_offers_current_choices_without_rebinding(tmp_path):
    ctx = _unchanged_ctx(context_id="today", prose_claims_version=2, full_holdings=[
        {"ticker": "00100", "price": 215.6, "pct_1d": 5.0},
        {"ticker": "00200", "price": 13.0, "pct_1d": 1.0, "quote_fresh": False},
    ])
    receipt, prose, side = _unchanged_receipt(tmp_path, ctx)
    draft = {"prose": "▎我的看法\n[[/ctx/full_holdings/0|snapshot.1234567890123456]]",
             "new_signal_claim": False, "sidecar": {"status_banner": "等待", "movers": {}}}
    detail = {}
    assert intraday.save(tmp_path, receipt, ctx, json.dumps(draft), detail) == "fallback_deterministic_card"
    assert list(detail["snapshot_choices"]) == ["00100"]
    assert detail["snapshot_choices"]["00100"].startswith("[[/ctx/full_holdings/0|snapshot.")
    assert "1234567890123456" not in str(detail["snapshot_choices"])
    assert not detail.get("declaration_only")
    assert not side.exists()


def test_declaration_retry_preserves_source_roots_and_rechecks_draft(tmp_path):
    from types import SimpleNamespace
    from clawock.reporting.writers.base import WriterDraft, build_revise_prompt

    ctx = _unchanged_ctx(context_id="today", prose_claims_version=2, full_holdings=[
        {"ticker": "00100", "price": 215.6, "pct_1d": 5.0},
    ], holding_policies={"00100": {"forbid_reduce_advice": True}})
    receipt, prose, side = _unchanged_receipt(tmp_path, ctx)
    token = intraday._snapshot_choices(ctx)["00100"]
    source = {"prose": f"▎我的看法\n{token}\n00100 仍需等待需求恢复，暂时观察。\n"
                       "下一触发：[[/ctx/trigger_prices/00100/0|above]]",
              "new_signal_claim": False, "sidecar": {"status_banner": "等待", "movers": {}}}
    detail = {}
    draft = WriterDraft(tmp_path / "draft")
    draft.prose_path.write_text(json.dumps(source, ensure_ascii=False))
    assert intraday.save(tmp_path, receipt, ctx, draft.prose_path.read_text(), detail) == "fallback_deterministic_card"
    assert detail["declaration_only"] and not side.exists()
    packet = {"fields": [[["information"], "unused" * 300], [["holding_policies"], ctx["holding_policies"]]],
              "reference_fields": {}, "authoring": {"snapshot_choices": {"00100": token}}}
    request = SimpleNamespace(phase="intraday", options={"packet_prompt": True}, brief=tmp_path / "brief")
    request.brief.write_text("rules\n" + json.dumps(packet))
    prompt = build_revise_prompt(request, draft, [detail])
    assert "unused" not in prompt and "forbid_reduce_advice" in prompt
    assert token in prompt and "仍需等待需求恢复" in prompt and "下一触发" not in prompt
    assert intraday.apply_repair(draft.prose_path.read_text(), "{}", detail["repair_lines"]) == ""
    fixed = intraday.apply_repair(draft.prose_path.read_text(), json.dumps({"3": "仍需等待需求恢复，暂时观察。"}), detail["repair_lines"])
    assert json.loads(fixed)["sidecar"] == source["sidecar"]
    assert intraday.save(tmp_path, receipt, ctx, fixed, {}) == "authored"
    assert "unused" in build_revise_prompt(request, draft, [dict(detail, declaration_only=False, repair_lines=[])])
    assert intraday.save(tmp_path, receipt, ctx, draft.prose_path.read_text(), {}) == "fallback_deterministic_card"
    source["prose"] = source["prose"].replace("00100 仍", "仍")
    assert intraday.save(tmp_path, receipt, ctx, json.dumps(source), {}) == "authored"


def test_declaration_revision_keeps_referenced_news_and_invalid_input():
    packet = {"authoring": {"snapshot_choices": {"ABC": "choice"}}, "reference_fields": {},
              "fields": [[["information"], "retained"], [["index"], "drop" * 500]]}
    brief = "rules\n" + json.dumps(packet)
    draft = json.dumps(dict(prose="[[/ctx/information/live/0|cite]]", sidecar={}))
    result = intraday.declaration_revision(brief, draft)
    assert "retained" in result and "drop" not in result
    assert intraday.declaration_revision(brief, "invalid") == brief


def test_literal_multiple_uses_targeted_repair_and_strict_recheck(tmp_path):
    ctx = _unchanged_ctx(context_id="today", prose_claims_version=2, full_holdings=[
        {"ticker": "00100", "price": 215.6, "pct_1d": 5.0}],
        leverage_legs=[{"ticker": "00100", "underlying": "XYZ", "multiple": 2}])
    receipt, _, _ = _unchanged_receipt(tmp_path, ctx)
    raw = json.dumps({"prose": "▎我的看法\n杠杆为 2 倍。\n仍需等待需求恢复，暂时观察。\n下一触发：[[/ctx/trigger_prices/00100/0|above]]",
                      "new_signal_claim": False, "sidecar": {"status_banner": "等待", "movers": {}}})
    detail = {}
    assert intraday.save(tmp_path, receipt, ctx, raw, detail) == "fallback_deterministic_card"
    assert detail["repair_lines"] == [2]
    token = intraday._observations(ctx)["leverage_legs.0.snapshot"]
    fixed = intraday.apply_repair(raw, json.dumps({"2": token}), [2])
    assert intraday.save(tmp_path, receipt, ctx, fixed, {}) == "authored"
    fenced = intraday.apply_repair(raw, f"```json\n{json.dumps({'2': token})}\n```", [2])
    assert fenced == fixed
    plain_fenced = intraday.apply_repair(raw, f"```\n{json.dumps({'2': token})}\n```", [2])
    assert plain_fenced == fixed
    packet = {"fields": [], "reference_fields": {},
              "authoring": {"snapshot_choices": {}, "observations": intraday._observations(ctx)}}
    brief = "rules\n" + json.dumps(packet, ensure_ascii=False)
    assert intraday.targeted_repair_prompt(brief, raw, [detail]) is not None
    assert intraday.targeted_repair_prompt(brief, raw, [detail, detail]) is None


def test_independent_trigger_and_judgment_repair_requires_full_recheck(tmp_path):
    ctx = _unchanged_ctx(context_id="today", prose_claims_version=2, full_holdings=[
        {"ticker": "00100", "price": 215.6, "pct_1d": 5.0}])
    receipt, _, side = _unchanged_receipt(tmp_path, ctx)
    raw = json.dumps({"prose": "▎我的看法\n杠杆为 2 倍，仍需等待需求恢复，暂时观察。\n下一触发：[[/ctx/trigger_prices/00100/0|up]]",
                      "new_signal_claim": False, "sidecar": {"status_banner": "等待", "movers": {}}})
    detail = {}
    assert intraday.save(tmp_path, receipt, ctx, raw, detail) == "fallback_deterministic_card"
    assert detail["repair_lines"] == [2, 3] and detail["repair_trigger"]
    packet = {"authoring": {"snapshot_choices": intraday._snapshot_choices(ctx)}, "fields": []}
    assert intraday.targeted_repair_prompt(json.dumps(packet), raw, [detail]) is None
    packet["authoring"].update(receipt["context"]["authoring"])
    assert "next_trigger_refs" in intraday.targeted_repair_prompt(json.dumps(packet), raw, [detail])
    patch = {"2": "仍需等待需求恢复，暂时观察。", "3": "下一触发：[[/ctx/trigger_prices/00100/0|up]]"}
    assert intraday.save(tmp_path, receipt, ctx, intraday.apply_repair(raw, json.dumps(patch), [2, 3]),
                         {}) == "fallback_deterministic_card"
    assert not side.exists()
    patch["3"] = patch["3"].replace("|up", "|above")
    assert intraday.save(tmp_path, receipt, ctx, intraday.apply_repair(raw, json.dumps(patch), [2, 3]),
                         {}) == "authored"
