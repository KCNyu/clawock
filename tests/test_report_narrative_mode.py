"""narrative authoring: the card is the record, the prose may describe it freely."""

from __future__ import annotations

from clawock import prose_claims
from clawock.cli import build_parser
from clawock.harness.report import prepare_report
from clawock.reporting import run


def _ctx() -> dict:
    return {
        prose_claims.FIELD: prose_claims.VERSION,
        "market": "hk",
        "date": "2026-12-11",
        "raw_wechat_block": "data block",
        "holdings": {
            "00100": {"ticker": "00100", "shares": 10, "current_price": 214.4}
        },
        "anomalies": [{"ticker": "00100", "move_pct": 15.02}],
    }


_DRAFT = (
    "▎情绪面\n恒指上涨 2%，南向资金净买入 50 亿，消息面平稳。\n"
    "▎技术面\n量能一般。\n"
    "▎操作建议\n维持持有。\n"
)


def test_strict_mode_rejects_the_reading_narrative_mode_accepts_it(tmp_path):
    ctx = {**_ctx(), prose_claims.FIELD: 1}  # archived narrative exemption
    _, strict = prepare_report(ctx, _DRAFT, tmp_path)
    assert any("外部市场读数" in issue for issue in strict)

    _, narrative = prepare_report(ctx, _DRAFT, tmp_path, narrative=True)
    assert not any("外部市场读数" in issue for issue in narrative)
    assert not any("未绑定" in issue for issue in narrative)


def test_narrative_mode_keeps_structural_and_safety_gates(tmp_path):
    ctx = _ctx()
    draft = _DRAFT + "\nhold_and_watch\n"
    _, issues = prepare_report(ctx, draft, tmp_path, narrative=True)
    assert any("字段名" in issue or "内部标识" in issue for issue in issues)

    missing_section = "▎情绪面\n00100 异动上涨 15%。\n"
    _, issues = prepare_report(ctx, missing_section, tmp_path, narrative=True)
    assert any("缺段标记" in issue for issue in issues)


def test_narrative_mode_keeps_the_length_ceiling(tmp_path):
    ctx = _ctx()
    draft = _DRAFT + "很长的正文。" * 1200
    _, issues = prepare_report(ctx, draft, tmp_path, narrative=True)
    assert any("上限" in issue for issue in issues)


def test_report_run_modes_bundle_the_knobs_and_explicit_flags_win():
    fast = run.build_parser().parse_args(["--job", "港股午后快报"])
    run.apply_mode(fast)
    assert fast.mode == "fast"
    assert (fast.research, fast.research_steps, fast.single_shot) == ("mcode", 8, True)
    assert fast.authoring_mode == "narrative"

    deep = run.build_parser().parse_args(["--job", "港股午后快报", "--mode", "deep"])
    run.apply_mode(deep)
    assert deep.research_steps == 10 and deep.single_shot is False

    strict = run.build_parser().parse_args(["--job", "港股午后快报", "--mode", "strict"])
    run.apply_mode(strict)
    assert (strict.research, strict.authoring_mode) == ("none", "strict")

    overridden = run.build_parser().parse_args(
        ["--job", "港股午后快报", "--mode", "cheap", "--no-single-shot"]
    )
    run.apply_mode(overridden)
    assert overridden.research == "none" and overridden.single_shot is False


def test_pipeline_cli_exposes_the_mode_for_submit_and_replay():
    args = build_parser().parse_args(
        [
            "report-pipeline",
            "report",
            "submit",
            "--context-id",
            "c1",
            "--market",
            "hk",
            "--phase",
            "pm",
            "--authoring-mode",
            "narrative",
        ]
    )
    assert args.authoring_mode == "narrative"
