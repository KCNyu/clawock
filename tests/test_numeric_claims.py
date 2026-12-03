"""Prose may quote the context. It may not compute.

On 2026-07-27 two reports passed every existing check while carrying numbers the
context never contained: a HK$1.5-2万 loss estimate for an exposure whose actual
-2% impact was about HK$1,000, and a "+0.3~-0.4%" range for two ETFs the context
put at +0.3% each (issue #120).

The gate's limits are asserted here as deliberately as its catches. It sees
magnitudes absent from the context; it cannot see a real number attached to the
wrong subject, and a test that pretended otherwise would be the more dangerous
kind of green.
"""
from __future__ import annotations

import importlib
from pathlib import Path

import pytest


WS = Path(__file__).resolve().parents[1]
# The 09:30 港股开盘报告 context, reduced to the fields prose quotes from.
CTX = {
    "raw_wechat_block": (
        "🇭🇰 港股盯盘 | 07/27 09:33 HKT\n"
        "  恒指 25,031 ▲0.27%  恒科 4,654 ▲0.52%\n"
        "📊 市值 HK$49,881 | 浮盈 -50,796 (-50.5%) | 今日 +314\n"
        "| 07226 | 6200 | 4.36 | 3.34 | +0.7% | -23.4% | -6,331 |\n"
        "| 03033 | 1000 | 5.14 | 4.56 | +0.3% | -11.3% |   -582 |"
    ),
    "peer_scan": {"03032": {"self_pct_1d": 0.35, "listed_peers": ["03033 +0.40%"]}},
    "plan_context": {"open": [{"ticker": "07226", "shares": 1000, "pct": 16.1}]},
}


@pytest.fixture(scope="module")
def hc():
    return pytest.importorskip("clawock.harness.validation")


def test_the_shipped_loss_estimate_is_caught(hc):
    prose = "一旦恒科掉头 -2%，叠加 07226 杠杆放大效应日内可能再伤 1.5-2 万 HK$。"
    assert hc.check_numeric_claims(prose, CTX)


def test_the_shipped_impossible_range_is_caught(hc):
    prose = "03032 / 03033 两支恒科 ETF 同步 +0.3~-0.4%，跟踪误差正常。"
    issues = hc.check_numeric_claims(prose, CTX)
    assert issues and "区间自相矛盾" in issues[0]


def test_quoting_the_data_block_passes(hc):
    prose = "市值 HK$49,881、浮盈 -50,796，07226 持有 6200 股，03033 现价 4.56。"
    assert hc.check_numeric_claims(prose, CTX) == []


def test_quoting_the_plan_size_passes(hc):
    # plan_context is what the prose is supposed to quote a swap size from.
    assert hc.check_numeric_claims("07226 纪律 swap 1000 股仍挂着。", CTX) == []


def test_wan_notation_matches_the_same_number_in_the_context(hc):
    # 2 万 and 20,000 are the same claim. Without the magnitude conversion the
    # gate would flag every correctly-quoted round figure kcn's reports use.
    ctx = dict(CTX, plan_context={"open": [{"ticker": "07226", "shares": 20000,
                                            "amount": 20000}]})
    assert hc.check_numeric_claims("07226 共 2 万股。", ctx) == []
    assert hc.check_numeric_claims("敞口约 2 万 HK$。", ctx) == []


def test_identifiers_dates_and_percentages_cannot_authorize_quantities(hc):
    ctx = {"anomalies": [{"ticker": "00100", "move_pct": -3.7}],
           "date": "2026-09-24"}
    for prose in ("买入100股", "目标价HK$1000", "买入24股", "买入4股",
                  "敞口 HK$2026"):
        assert hc.check_numeric_claims(prose, ctx), prose


def test_a_share_count_cannot_authorize_a_book_amount_or_vice_versa(hc):
    ctx = {"plan_context": {"shares": 20000, "amount": 3000}}
    assert hc.check_numeric_claims("敞口 HK$20,000。", ctx)
    assert hc.check_numeric_claims("买入3000股。", ctx)
    assert hc.check_numeric_claims("买入2万股，敞口HK$3,000。", ctx) == []


def test_ticker_cannot_authorize_a_written_out_currency_product(hc):
    ctx = {"anomalies": [{"ticker": "00100"}], "raw_wechat_block": "现价 $20"}
    assert hc.check_numeric_claims("买入100×$20 ≈ $2,000。", ctx)


def test_percentages_outside_a_range_are_not_policed(hc):
    # "if HSTECH fell 2%" is a hypothesis, not a claim about today's data. Policing
    # bare percentages would flag every conditional sentence in every report.
    assert hc.check_numeric_claims("若恒科再跌 2%，杠杆仓位承压。", CTX) == []


def test_prices_without_a_unit_are_not_policed(hc):
    assert hc.check_numeric_claims("07226 若跌破 4.00 支撑位考虑减仓。", CTX) == []


def test_a_well_formed_range_still_requires_context_provenance(hc):
    issue = hc.check_numeric_claims("同业今日在 0.2~0.5% 之间。", CTX)
    assert issue and "context 里没有的数字" in issue[0]


def test_gate_emits_at_most_one_issue(hc):
    # Both postflights escalate to `fail` (not delivered) past a small issue count.
    # A chatty gate would turn a cosmetic problem into a missed report.
    prose = ("再伤 1.5-2 万 HK$，另计 999,999 股，还有 88,888 股，"
             "以及 77,777 股；区间 0.3~-0.4% 与 5~1%。")
    assert len(hc.check_numeric_claims(prose, CTX)) == 1


def _gate_issue(hc):
    return hc.check_numeric_claims("再伤 1.5-2 万 HK$。", CTX)[0]


@pytest.mark.parametrize("module_name", ["report_postflight", "intraday_postflight"])
def test_gate_cannot_turn_a_delivered_report_into_a_blocked_one(hc, module_name):
    """The severity property, asserted where it actually bites.

    The first version of this gate emitted a plain issue, which still counted
    toward `warn_max`. Two unrelated soft issues plus the gate categorised as
    `fail` — not delivered — while the same two without it were `warn`. An
    advisory line must never be able to cost kcn a report.
    """
    post = importlib.import_module(f'clawock.harness.{module_name}')
    gate = _gate_issue(hc)
    soft = "报告长度 3200 字 > 3000 软上限 (warn)"
    thin = '"▎我的看法" 段仅 40 字，太敷衍'

    assert post.categorize([gate]) == "warn"
    for existing in ([soft], [soft, thin], [soft, thin, thin]):
        assert post.categorize(existing + [gate]) == post.categorize(existing), existing


def test_advisory_never_masks_a_real_failure(hc):
    post = importlib.import_module('clawock.harness.intraday_postflight')
    # A critical issue must still fail with the advisory line alongside it.
    assert post.categorize(['缺段标记 "▎我的看法"', _gate_issue(hc)]) == "fail"
    # And a genuine over-budget pile must still fail.
    real = ['缺少第一项风险背景', '缺少第二项风险背景', '缺少第三项风险背景']
    assert post.categorize(real + [_gate_issue(hc)]) == "fail"


def test_known_blind_spot_a_real_number_on_the_wrong_subject(hc):
    """The 10:05 slot's actual error, asserted as NOT caught.

    "07226 + 03033 各 1000 股" quotes a share count that exists — 03033 holds
    1000 — it is simply not 07226's. No numeral test can see that; the defence is
    plan_context (issue #119) plus the SKILL rule against restating position
    sizes. This test exists so nobody later reads the gate as covering it.
    """
    prose = "portfolio 仍挂着 07226 + 03033 各 1000 股。"
    assert hc.check_numeric_claims(prose, CTX) == []


@pytest.mark.parametrize("module_name", ["report_postflight", "intraday_postflight"])
def test_both_postflights_run_the_gate(module_name):
    module = importlib.import_module(f'clawock.harness.{module_name}')
    prose = (
        "🇭🇰 港股盯盘 | 07/27 09:33 HKT\n▎我的看法\n"
        "恒指 25,031、恒科 4,654，07226 现价 3.34 是纪律 swap 标的，今日不追高；"
        "03033 现价 4.56 用来承接敞口，整体仓位不动，等成交回报再评估下一步。"
        "日内可能再伤 1.5-2 万 HK$。"
    )
    ctx = dict(CTX, needs_risk_section=False, should_alert=False, market="hk")
    issues = module.validate(prose, ctx, prose)
    assert any("不许心算" in issue for issue in issues), issues


@pytest.mark.parametrize("skill", ["hk-stock-analysis", "us-stock-analysis"])
def test_skill_states_the_reference_rule_the_gate_enforces(skill):
    text = (WS / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    assert "../_shared/report-prose-rules.md" in text
    rules = (WS / "skills/_shared/report-prose-rules.md").read_text(encoding="utf-8")
    assert "[[/ctx/" in rules and "clawock tool compute" in rules
    assert "|cite" in rules


def test_price_levels_are_not_treated_as_book_amounts(hc):
    # Caught by the existing report-assembly suite: US technical prose writes
    # levels with the currency symbol. Flagging "$65" would make the gate noise on
    # every ordinary 技术面 line.
    assert hc.check_numeric_claims("跌破 $65，下一支撑 $60。", CTX) == []


def test_book_scale_amounts_are_still_checked(hc):
    assert hc.check_numeric_claims("日内可能再伤 HK$18,000。", CTX)


def test_a_numeric_ticker_followed_by_a_negative_percent_is_not_a_range(hc):
    """HK tickers are numeric, so the ASCII hyphen cannot be a range separator.

    Measured against 23 real sent reports: `07226 -3.5%` parsed as a range from
    07226 to 3.5 and was every single false positive the gate produced. The
    observed real defect used `~` ("+0.3~-0.4%"), which still trips.
    """
    ctx = dict(CTX, exact_unit_literals=["-3.5%", "-2.0%", "-2.04%", "2x", "-3.9%"])
    assert hc.check_numeric_claims("07226 -3.5% 领跌，03032 -2.0%。", ctx) == []
    assert hc.check_numeric_claims("恒科 -2.04% → 2x 的 07226 放大到 -3.9%。", ctx) == []
    assert hc.check_numeric_claims("两支 ETF 同步 +0.3~-0.4%。", CTX)


def test_a_backwards_range_is_still_caught(hc):
    assert hc.check_numeric_claims("波动在 5~1% 之间。", CTX)
    assert hc.check_numeric_claims("波动在 1~5% 之间。", CTX)


def test_market_units_require_unit_specific_context_provenance(hc):
    ctx = {
        "move_pct": -1.44,
        "divergence_signal": "gap +9.0pp",
        "instrument": "2x HSTECH",
        "rationale": "z+2.1σ EXTREME",
        # Same digits under another unit must not authorize a calculated multiple.
        "peer_pct": 2.3,
    }
    exact = "07226 -1.44%，跑输同业 9pp；产品 2× 杠杆，信号 2.1σ。"
    assert hc.check_numeric_claims(exact, ctx) == []

    issue = hc.check_numeric_claims("07226 -1.44%，杠杆放大约 2.3x。", ctx)
    assert len(issue) == 1
    assert "2.3x" in issue[0] and hc.ADVISORY_MARK in issue[0]


@pytest.mark.parametrize("prose, claim", [
    ("组合出现9.9pp背离。", "9.9pp"),
    ("波动2sigma事件。", "2σ"),
    ("07226 再加100shares调整。", "100"),
])
def test_an_ascii_unit_written_against_chinese_is_still_checked(hc, prose, claim):
    """#1903: `\b` never fires between an ASCII unit and a CJK character (both
    are word characters), so `9.9pp背离` escaped while `9.9pp 背离` did not."""
    issue = hc.check_numeric_claims(prose, {})
    assert len(issue) == 1 and claim in issue[0]


def test_an_ascii_word_that_merely_starts_with_the_unit_is_not_a_unit(hc):
    assert hc.check_numeric_claims("3ppx 与 2sigmas 不是单位。", {}) == []


def test_range_pos_is_percent_specific_context(hc):
    ctx = {"t0_setups": {"rows": {"SKHY": {"range_pos": 86.5}}}}

    assert hc.check_numeric_claims("SKHY range_pos 86.5%，追高低质。", ctx) == []
    issue = hc.check_numeric_claims("SKHY range_pos 86.6%，追高低质。", ctx)
    assert len(issue) == 1
    assert "86.6%" in issue[0] and hc.ADVISORY_MARK in issue[0]


def test_absent_market_units_stay_one_advisory(hc):
    issue = hc.check_numeric_claims("今日 +8.8%，背离 7pp，放大 3x，偏离 4σ。", CTX)
    assert len(issue) == 1
    assert all(label in issue[0] for label in ("+8.8%", "7pp", "3x", "4σ"))


# ── Rounding is not invention (#1076) ─────────────────────────────────────────
# Measured before the fix: over three days of live runs, 26 of 64 slots carried
# an advisory and EVERY one of them had escalating_count == 0 — i.e. the gate
# only ever fired on clean reports. Replaying the five reports of 2026-08-26
# through it, four of the five findings were the model writing "+8%" where the
# context said 8.2. Rounding is accepted at the precision the prose actually uses.

@pytest.mark.parametrize("written, context_value", [
    ("+8%", 8.2),        # 2026-08-26 hk-pm: 02208 +8.2%
    ("-36%", -36.3),      # 2026-08-26 hk-open: 00100 浮亏 -36.3%
    ("80%", 79.61),      # 2026-08-26 us-open: SPCH 单名 79.61%
    ("-2.1σ", -2.13),     # 2026-08-26 hk-close: z=-2.13σ
])
def test_a_rounded_restatement_is_not_an_invented_number(hc, written, context_value):
    ctx = {"peer_scan": {"X": {"self_pct_1d": context_value}}}
    if written.endswith("σ"):
        ctx = {"peer_scan": {"X": {"zscore20": context_value}}}
    assert hc.check_numeric_claims(f"读数 {written}。", ctx) == []


@pytest.mark.parametrize("written, context_value", [
    ("+8%", 8.9),        # a whole-number claim admits ±0.5, not ±0.9
    ("8.2%", 8.9),       # one decimal admits ±0.05
    ("-2.1σ", 2.4),
])
def test_the_tolerance_is_not_wide_enough_to_swallow_an_invention(
        hc, written, context_value):
    ctx = {"peer_scan": {"X": {"self_pct_1d": context_value}}}
    if written.endswith("σ"):
        ctx = {"peer_scan": {"X": {"zscore20": context_value}}}
    issue = hc.check_numeric_claims(f"读数 {written}。", ctx)
    assert issue and "context 里没有的数字" in issue[0]


def test_writing_more_precisely_buys_a_tighter_gate(hc):
    """The width comes from the writing, which is the right incentive.

    8.4 is inside what "8%" claims and outside what "8.4x"-precision claims —
    so the same context answers differently depending on how precisely the
    report chose to speak.
    """
    ctx = {"peer_scan": {"X": {"self_pct_1d": 8.4}}}
    assert hc.check_numeric_claims("读数 8%。", ctx) == []
    assert hc.check_numeric_claims("读数 8.3%。", ctx)


def test_real_mental_arithmetic_still_reports(hc):
    """2026-08-26 hk-close, the one true finding of the five.

    The report divided 1.49 by 0.82 and wrote the quotient as "≈1.8x". Neither
    1.8 nor anything within a rounding of it is in the context as a multiple,
    and that is exactly what this gate is for.
    """
    ctx = {"raw_wechat_block": "07226 +1.49%  恒科 +0.82%"}
    issue = hc.check_numeric_claims("杠杆放大比 ≈1.8x 正常区间。", ctx)
    assert issue and "1.8x" in issue[0]


def test_both_bounds_of_a_range_are_unit_checked(hc):
    """The lower bound used to be checked against nothing at all.

    `_UNIT_CLAIMS['percent']` matches the number adjacent to `%`, and a range
    writes the unit once — so "0.2~0.5%" only ever tested 0.5. The defect this
    gate was built for ("+0.3~-0.4%" against a context of +0.3% each) has a
    fabricated bound on the low side too.
    """
    ctx = {"peer_scan": {"X": {"self_pct_1d": 0.5}}}
    issue = hc.check_numeric_claims("同业今日在 0.2~0.5% 之间。", ctx)
    assert issue and "0.2%" in issue[0], issue


# ── Shown work is not invention ───────────────────────────────────────────────
# Replayed against every report/intraday slot sent 2026-08-31..09-14 (189 runs,
# prose and context recovered from the cron sessions): 31 of 56 reports carried
# a numeric notice, and most labels were correct arithmetic on numbers the same
# sentence quoted, backwards-looking-but-ordinary ranges, or parser artefacts.

@pytest.mark.parametrize("prose, block", [
    # 2026-09-10 hk-open
    ("07226 -3.7% / 恒科 -1.92% 倍数 1.93x 落在杠杆 ETF 正常放大区间。", "07226 -3.7% 恒科 -1.92%"),
    # 2026-08-31 hk-mid
    ("07226 -1.91% vs 恒科 -1.03% 杠杆差 0.88pp 正常放大。", "07226 -1.91% 恒科 -1.03%"),
    # 2026-09-03 hk-mid: a relative distance between two quoted levels
    ("00100 现价 359.20 高出 MA20 (324.9) 10.6%，短线动量偏强。", ""),
    # 2026-09-10 hk-pm
    ("00100 浮 -46.3% 已破 -45% 警戒线, 离 -60% mandatory cap 还差 13.7pp。",
     "浮 -46.3% 警戒 -45% cap -60%"),
])
def test_arithmetic_on_operands_its_sentence_quotes_passes(hc, prose, block):
    assert hc.check_numeric_claims(prose, {"raw_wechat_block": block}) == []


def test_wrong_arithmetic_with_its_operands_still_reports(hc):
    # 2026-09-03 14:00 HK intraday: 4.5 against -0.75 is 5.25, not 6.3.
    ctx = {"raw_wechat_block": "00100 +4.5% 恒科 -0.75%"}
    issue = hc.check_numeric_claims("00100 +4.5% 跑赢恒科 -0.75% 共 6.3pp。", ctx)
    assert issue and "6.3pp" in issue[0]


def test_operands_must_be_in_the_same_sentence(hc):
    ctx = {"raw_wechat_block": "07226 -3.7% 恒科 -1.92%"}
    issue = hc.check_numeric_claims("07226 -3.7%，恒科 -1.92%。杠杆倍数 1.93x。", ctx)
    assert issue and "1.93x" in issue[0]


@pytest.mark.parametrize("prose", [
    "同行 5d 全 -10~-21%。",                  # 2026-09-11 hk-open
    "三只 HSTECH 衍生品同步贴地 0~-0.1%。",   # 2026-09-14 hk-pm
    "HSTECH 权重股集体 -1.6~-3.1%。",          # 2026-09-01 15:00 HK intraday
])
def test_a_fall_ordered_by_size_is_not_a_contradiction(hc, prose):
    ctx = {"raw_wechat_block": "-10% -21% 0% -0.1% -1.6% -3.1%"}
    assert hc.check_numeric_claims(prose, ctx) == []


def test_a_written_out_product_is_not_a_claimed_multiple(hc):
    # 2026-09-14 hk-pm "0.38% × 6200 × 现价" and 2026-09-10 us-close
    # "300×$9.79" were reported as "6200x" / "300x".
    ctx = {"raw_wechat_block": "drag 0.38%"}
    assert hc.check_numeric_claims("chop drag（0.38% × 6200 × 现价）。SPCH 300×$9.79 释放现金。", ctx) == []


@pytest.mark.parametrize("prose, block", [
    # 2026-09-10 hk-open: the result, not only the scalar operand, was noisy.
    ("07226 -3.7% 与恒科 -1.92% × 2 ≈ -3.84% 杠杆放大逻辑一致。",
     "07226 -3.7% 恒科 -1.92%"),
    # 2026-09-10 us-close: 300 * 9.79 = 2937, explicitly rounded to 2,940.
    ("SPCH cut 按收价释放 300×$9.79 ≈ $2,940。", "SPCH 300股 $9.79"),
])
def test_correct_explicit_products_pass(hc, prose, block):
    assert hc.check_numeric_claims(prose, {"raw_wechat_block": block}) == []


@pytest.mark.parametrize("prose, bad_result", [
    ("07226 -1.92% × 2 ≈ -3.50%。", "-3.50%"),
    ("SPCH 300×$9.79 ≈ $2,900。", "2,900"),
])
def test_wrong_explicit_products_still_report(hc, prose, bad_result):
    issue = hc.check_numeric_claims(prose, {"raw_wechat_block": "-1.92% 300股 $9.79"})
    assert issue and bad_result in issue[0]


def test_product_result_must_keep_the_computed_unit(hc):
    issue = hc.check_numeric_claims("SPCH 300×$9.79 ≈ 2,940%。", {"raw_wechat_block": "$9.79"})
    assert issue and "2,940%" in issue[0]


@pytest.mark.parametrize("prose, bad_result", [
    ("SPCH 300×$9.79 ≈ $2,940万。", "2,940万"),
    ("SPCH 300×$9.79 ≈ $2,940亿。", "2,940亿"),
])
def test_product_result_must_keep_the_computed_magnitude(hc, prose, bad_result):
    # #1534: 万/亿 scales the result 10^4/10^8 away from the product.
    issue = hc.check_numeric_claims(prose, {"raw_wechat_block": "SPCH 300股 $9.79"})
    assert issue and bad_result in issue[0]


def test_currency_product_operands_must_come_from_context(hc):
    issue = hc.check_numeric_claims("SPCH 999×$9.79 ≈ $9,780。",
                                    {"raw_wechat_block": "SPCH 300股 $9.79"})
    assert issue and "9,780" in issue[0]


def test_a_list_comma_is_not_a_thousands_separator(hc):
    # 2026-09-08 hk-pm reported "00100,12pp" as one number.
    issue = hc.check_numeric_claims("迅策 -5.4% 跌得接近 00100,12pp 背离。",
                                    {"raw_wechat_block": "迅策 -5.4%"})
    assert issue and "12pp" in issue[0] and "00100" not in issue[0]


# ── An advisory-only run produced a clean report (#1076) ──────────────────────

def test_product_status_reads_what_shipped_not_what_the_checker_noticed(hc):
    advisory = [hc.Advisory("context 里没有的数字: 4pp")]
    escalating, advisories = hc.split_advisory(advisory)
    status = hc.categorize_issues(advisory, ("严重",))
    assert status == "warn", "the checker still notices it"
    assert hc.product_status(status, escalating) == "pass", (
        "but the reader downstream must see the clean report that shipped")


def test_product_status_never_softens_a_real_finding(hc):
    for issues, expected in (
        ([], "pass"),
        (["表格被改写"], "warn"),
        (["表格被改写", hc.Advisory("数字")], "warn"),
        (["严重: 数据块缺失"], "fail"),
    ):
        escalating, _ = hc.split_advisory(issues)
        status = hc.categorize_issues(issues, ("严重",))
        assert hc.product_status(status, escalating) == expected, issues


@pytest.mark.parametrize("module_name", [
    "clawock.harness.report_postflight",
    "clawock.harness.intraday_postflight",
    "clawock.harness.brief_postflight",
])
def test_every_postflight_reports_the_product_not_the_check(module_name):
    """All three wrote `(validation warnings)` on clean reports (#1076).

    #768 corrected the ledger's final_product column and stopped there. Reading
    `product` instead of `status` at the stage record and the commit subject is
    the rest of that same fix, asserted here per module so a fourth postflight
    cannot be added with the old reading.
    """
    module = importlib.import_module(module_name)
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "product_status(status, escalating)" in source, (
        f"{module_name} still files the checker's verdict as the product")


def test_quant_momentum_and_annualised_vol_are_percent_sources(hc):
    # #2636: copied and invented figures got the same verdict.
    ctx = {"quant_signals": {"rows": {"00100": {"mom_1m": -29.1, "vol20_annualized": 0.9974}}}}
    assert hc.check_numeric_claims("00100 1 个月 -29.1%、20 日年化波动 99.7%", ctx) == []
    assert "-33.7%" in hc.check_numeric_claims("00100 1 个月 -33.7%", ctx)[0]
    assert "88.1%" in hc.check_numeric_claims("00100 20 日年化波动 88.1%", ctx)[0]


def test_an_episode_win_rate_is_checked_against_the_ticker_it_is_said_about():
    # #2307: 07226's 「13 个 episode 胜率 62%」 shipped under RKLX (11 / 45%).
    from clawock.harness.validation import check_numeric_claims
    ctx = {"reflections": {
        "07226": {"n": 13, "win_rate": 0.62,
                  "lesson": "07226: 过去 13 个策略 episode 胜率 62%"},
        "RKLX": {"n": 11, "win_rate": 0.45,
                 "lesson": "RKLX: 过去 11 个策略 episode 胜率 45%"},
    }}
    wrong = check_numeric_claims("### RKLX\n判定：13 个 episode 胜率 62% 是组合里最高的一档", ctx)
    assert wrong and "RKLX 自己是 11 个 / 45%" in wrong[0]
    for fine in ("### RKLX\n判定：过去 11 个策略 episode 胜率 45%，本次谨慎",
                 "### 07226\n13 个 episode 胜率 62%",
                 "### RKLX\n不像 07226 的 13 个 episode 胜率 62%",
                 "组合里有一只 13 个 episode 胜率 62%"):
        assert check_numeric_claims(fine, ctx) == [], fine


def test_brief_block_owner_survives_an_inline_peer_reference():
    from clawock.harness.validation import check_numeric_claims
    ctx = {'reflections': {'RKLX': {'n': 11, 'win_rate': .45},
                          'SPCH': {'n': 7, 'win_rate': .43},
                          '07226': {'n': 13, 'win_rate': .62}}}
    prose = '- **RKLX** ·\n理由：真正要处理的是 SPCH。\n判定：13 个 episode 胜率 62%'
    issues = check_numeric_claims(prose, ctx)
    assert issues and 'RKLX 自己是 11 个 / 45%' in issues[0]
    assert not check_numeric_claims(prose.replace('13 个 episode 胜率 62%',
                                                 '11 个 episode 胜率 45%'), ctx)


@pytest.mark.parametrize('prose', ['今日振幅已用 1.24 倍 ATR', '今日振幅已用 1.24x ATR'])
def test_a_harness_derived_atr_multiple_is_a_source(hc, prose):
    ctx = {'t0_setups': {'rows': {'CRCL': {'range_used_atr': 1.24}}}}
    assert hc.check_numeric_claims(prose, ctx) == []


@pytest.mark.parametrize('row', [{}, {'range_used_atr': 1.23}, {'move_pct': 1.24},
                                  {'ratio': 1.24}, {'range_pos': 1.24}])
def test_an_atr_multiple_needs_the_matching_multiple_source(hc, row):
    ctx = {'t0_setups': {'rows': {'CRCL': row}}}
    assert hc.check_numeric_claims('今日振幅已用 1.24 倍 ATR', ctx)


def test_an_atr_multiple_does_not_authorize_a_percentage(hc):
    ctx = {'t0_setups': {'rows': {'CRCL': {'range_used_atr': 1.24}}}}
    assert hc.check_numeric_claims('今日涨幅 1.24%', ctx)


def test_million_notation_is_checked_like_any_other_currency_claim(hc):
    # "4.26 百万美元" is 4,260,000 USD; the magnitude and the bare currency code
    # both used to fall outside the gate (#3342).
    assert hc.check_numeric_claims("分析师目标 4.26 百万美元。", CTX)
    ctx = dict(CTX, raw_wechat_block=CTX["raw_wechat_block"] + "\n目标 4,260,000 美元")
    assert hc.check_numeric_claims("分析师目标 4.26 百万美元。", ctx) == []
    assert hc.check_numeric_claims("目标 USD 4.26 百万。", ctx) == []


def test_every_unverified_number_is_listed_not_just_the_first_four(hc):
    prose = ("今日 1.23%、2.34%、3.45%、4.56%、5.67%、6.78% 全部上涨。")
    issue = hc.check_numeric_claims(prose, CTX)[0]
    for value in ("1.23", "2.34", "3.45", "4.56", "5.67", "6.78"):
        assert value in issue, (value, issue)


def test_negated_waiting_is_not_placeholder_but_a_later_placeholder_still_is():
    from clawock.harness.validation import FORBIDDEN_PHRASES, validate_forbidden_phrases
    for prefix in ('无需', '不用', '不必', '不需要'):
        assert not validate_forbidden_phrases(prefix + '等待数据回档，按计划执行。', FORBIDDEN_PHRASES)
    for text in ('等待数据', '并非无需等待数据', '无需等待数据；另一票等待数据', '无需 TODO'):
        assert validate_forbidden_phrases(text, FORBIDDEN_PHRASES)


def test_active_execution_counts_use_the_active_population(hc):
    ctx = {'decision_metrics': {
        'execution': {'followed': 127, 'not_followed': 49, 'unknown': 40},
        'execution_by_kind': {'active': {'followed': 0, 'not_followed': 48, 'unknown': 26}},
    }}
    wrong = '账户上已知主动建议执行 127 次、未执行 49 次、判不了 27 次。'
    right = '已知主动建议执行 0 次、未执行 48 次、判不了 26 次。'
    assert len(hc.check_numeric_claims(wrong, ctx)) == 3
    assert not hc.check_numeric_claims(right, ctx)
    assert not hc.check_numeric_claims('共执行 127 次。', ctx)
    assert not hc.check_numeric_claims('主动建议执行 0 次；被动建议执行 127 次。', ctx)


def test_structured_brief_checks_decision_rates_and_ticker_episode_pairs():
    from clawock.harness.brief_postflight import _brief_numeric_issues, categorize

    context = {
        'prose_claims_version': 1,
        'decision_metrics': {
            'active': {'n_episodes': 20, 'win_rate': .45},
            'by_driver': {'catalyst': {'n_episodes': 3, 'win_rate': .3333}},
            'execution_by_kind': {'active': {'followed': 0, 'not_followed': 44, 'unknown': 21}},
        },
        'reflections': {'RKLX': {'n': 11, 'win_rate': .45},
                        '07226': {'n': 13, 'win_rate': .62}},
    }
    wrong = {'narrative': {
        'risk_conservative': '主动建议执行 0 次、未执行 47 次、判不了 18 次。'
                             '这份账上主动那部分的胜率是 28.57%，催化 3 个 0% 胜率。',
    }, 'ticker_judgments': [{'ticker': 'RKLX', 'assessment': '13 个 episode 胜率 62%'}]}
    findings = _brief_numeric_issues(None, {}, context, overlay=wrong)
    assert sum('决策胜率口径不符' in issue for issue in findings) == 2
    assert sum('执行计数口径不符' in issue for issue in findings) == 2
    assert any('RKLX 自己是 11 个 / 45%' in issue for issue in findings)
    assert categorize(findings) == 'fail'

    right = {'narrative': {
        'calibration_read': '主动胜率 45%，催化 3 个 episode 胜率 33.33%。'
                            '主动建议执行 0 次、未执行 44 次、判不了 21 次。',
    }, 'ticker_judgments': [{'ticker': 'RKLX', 'assessment': '11 个 episode 胜率 45%'}]}
    assert _brief_numeric_issues(None, {}, context, overlay=right) == []


def test_a_signed_prose_claim_cannot_reverse_the_source(hc):
    context = {'quote': {'day_change_pct': -4.52}}
    assert not hc.check_numeric_claims('下跌 4.52%', context)
    assert not hc.check_numeric_claims('当日 -4.52%', context)
    assert hc.check_numeric_claims('当日 +4.52%', context)


def test_currency_sign_from_explicit_symbol_or_adjacent_direction(hc):
    context = {'today_pnl': -5000}
    assert hc.check_numeric_claims('今日盈利 5000元', context)
    assert hc.check_numeric_claims('今日 HK$+5000', context)
    assert not hc.check_numeric_claims('今日亏损 5000元', context)
    assert not hc.check_numeric_claims('今日 HK$-5000', context)
    assert not hc.check_numeric_claims('今日亏损 5000元', {'raw_wechat_block': '今日亏损 5000元'})
