"""CI-enforced lint & guard suite for cron reports and intraday cards.

Local entrypoint:
    pytest tests/test_report_lint_rules.py
    python3 -m clawock lint-reports

Covers all eight report presentation contracts:
1. No regex / Chinese keyword semantic parsing in the rendering pipeline (AST).
2. Markdown tables preserved on both WeChat and Telegram (static + rendered).
3. No leaked internal diagnostics, tracebacks, tokens, or error codes.
4. Fixed section order and exactly one `**我的看法**` per cron report/card.
5. Structured 1-row-per-ticker merged action/risk table (with mutation proof).
6. Dual-market HK/US intraday parity on the 4-column observation table.
7. No standalone number-only lines, duplicate lines, or table/prose duplication.
8. Offline golden baseline regression over real 2026-12-21 / 12-19 slots.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from clawock.harness import (
    chat_card,
    intraday_postflight,
    intraday_preflight,
    report_lint,
)

ROOT = Path(__file__).resolve().parents[1]
GOLDENS_PATH = ROOT / report_lint.GOLDENS_REL_PATH
GOLDEN_CASES = json.loads(GOLDENS_PATH.read_text(encoding='utf-8'))['cases']


# ── Rule 1: No regex / Chinese keyword semantic matching (AST) ───────────────


def test_rule1_source_tree_ast_clean():
    findings = report_lint.lint_source_tree(ROOT)
    assert not findings, '\n'.join(f.format() for f in findings)


def test_rule1_whitelist_reasons_and_no_forbidden_semantic_keywords():
    assert report_lint.SEMANTIC_REGEX_WHITELIST
    assert report_lint.LEGACY_DEBT_REGISTRY
    # clean_headline word-boundary truncation must be explicitly whitelisted.
    clean_keys = [
        k for k in report_lint.SEMANTIC_REGEX_WHITELIST
        if k[0] == 'src/clawock/market_data/analysis_text.py'
    ]
    assert len(clean_keys) == 2
    for key in clean_keys:
        assert 'word-boundary' in report_lint.SEMANTIC_REGEX_WHITELIST[key].reason
    # No forbidden Chinese semantic keywords may sneak into the whitelist.
    for key, entry in report_lint.SEMANTIC_REGEX_WHITELIST.items():
        assert entry.reason.strip()
        assert entry.category.strip()
        for bad_kw in report_lint.FORBIDDEN_WHITELIST_KEYWORDS:
            assert bad_kw not in key[3], f'Forbidden keyword {bad_kw!r} in whitelist {key}'
    # Every tracked legacy debt item must carry a concrete TODO.
    for key, debt in report_lint.LEGACY_DEBT_REGISTRY.items():
        assert debt.reason.strip()
        assert 'TODO(report-lint)' in debt.todo


@pytest.mark.parametrize('snippet, relpath', [
    ("import re\nBAD = re.compile(r'硬止损已触发，计划(.+)')\n", 'src/clawock/harness/chat_card.py'),
    ("def f(line):\n    return '已挂账' in line\n", 'src/clawock/harness/chat_card.py'),
    ("def f(text):\n    return '转高低质' in text\n", 'src/clawock/harness/intraday_postflight.py'),
    ("def f(detail):\n    return '条件为' in detail or '执行状态' in detail\n", 'src/clawock/harness/report.py'),
    ("import re\ndef f(s):\n    return re.search(r'计划减仓', s)\n", 'src/clawock/harness/brief_render.py'),
    ("import re\ndef f(s):\n    return re.compile(r'unexpected_pattern').search(s)\n", 'src/clawock/reporting/brief.py'),
])
def test_rule1_rejects_new_semantic_regex_or_cjk_matching(snippet, relpath):
    findings = report_lint.lint_semantic_regex_source(snippet, relpath)
    assert findings, f'Expected Rule 1 to flag: {snippet!r}'
    assert all(f.rule == 'no-semantic-text-matching' for f in findings)


# ── Rule 2: Markdown tables preserved on both channels ───────────────────────


@pytest.mark.parametrize('bad_source', [
    'def wechat_market_rows(message: str) -> str:\n    return message\n',
    'from clawock.harness.chat_card import wechat_market_rows\n',
    'def send(msg):\n    return wechat_market_rows(msg)\n',
    "import re\ndef flatten(msg):\n    return re.sub(r'(?m)^\\|[^\\n]*\\|$(?:\\n\\|[^\\n]*\\|$){2,}', '', msg)\n",
])
def test_rule2_static_guard_bans_table_flattening(bad_source):
    findings = report_lint.lint_table_flattening_source(bad_source, 'src/clawock/harness/_watchdog_common.py')
    assert findings
    assert all(f.rule == 'preserve-markdown-tables' for f in findings)


def test_rule2_rendered_rejects_flattened_rows_and_channel_drift():
    flattened = (
        '**🌅 美股开盘快报 · 12/21 09:30 ET**\n\n'
        '今日 USD +112 · 市值 3,594\n\n'
        'RKLX · 30股 · 成本 22.02 · 现价 11.19\n\n'
        '**信号**\n'
        '- WATCH CRCL\n\n'
        '**我的看法**\n'
        '正常观察。\n'
    )
    findings = report_lint.lint_rendered_report(flattened, kind='scheduled_report')
    rules = {f.rule for f in findings}
    assert 'preserve-markdown-tables' in rules
    messages = ' '.join(f.message for f in findings)
    assert 'flattened' in messages and '**信号**' in messages

    good = GOLDEN_CASES[0]['expected_telegram']
    pair_findings = report_lint.lint_channel_pair(flattened, good, kind='scheduled_report')
    assert pair_findings
    assert any(f.rule == 'preserve-markdown-tables' for f in pair_findings)


# ── Rule 3: No internal text leaks & degraded MISSING_VIEW ───────────────────


@pytest.mark.parametrize('leak_line', [
    '🔴 Validation FAILED (2 issues), 仅发布数据块:',
    '正文硬伤（散文）：出现裸露内部 ID',
    'HARD_DEFECT: broken token',
    'Headline trimmed [omitted]',
    'Traceback (most recent call last):',
    'ValueError: malformed payload',
    'status=input_error',
    'preflight_failed',
    '[[/ctx/holdings/0/price]]',
    '{{anomalies.0.ticker}}',
    '复查编号 dec-83175bc44d39 仍未结案。',
    '风险编号 risk-4ab7eff27f15 请核对。',
])
def test_rule3_rejects_internal_leaks(leak_line):
    card = (
        '**🌅 美股开盘快报 · 12/21 09:30 ET**\n\n'
        '| 今日 USD | 市值 |\n|---:|---:|\n| +10 | 1,000 |\n\n'
        '| 代码 | 现价 | 今日 |\n|:---|---:|---:|\n| CRCL | 45.86 | +0.61% |\n\n'
        '**我的看法**\n'
        f'{leak_line}\n'
    )
    findings = report_lint.lint_rendered_report(card, kind='scheduled_report')
    assert any(f.rule == 'no-internal-leak' for f in findings), f'Missed leak: {leak_line!r}'


def test_rule3_degraded_card_uses_missing_view_without_diagnostics():
    block = (
        '🇺🇸 美股盯盘 | 12/21 09:33 ET\n\n'
        '📊 市值 $3,594 | 浮盈 $-1,148 (-24.2%) | 今日 +$112 | ✅ 已实现 +$2,398\n\n'
        '| 代码 | 股 | 成本 | 现价 | 今日 | 浮% | 浮$ |\n'
        '|:---|---:|---:|---:|---:|---:|---:|\n'
        '| RKLX | 30 | 22.02 | 11.19 | +13.26% | -49.2% | -325 |\n'
    )
    rendered = chat_card.render_report('🌅 美股开盘快报｜12/21 09:30 ET', block, '')
    assert chat_card.MISSING_VIEW in rendered
    assert not report_lint.lint_rendered_report(rendered, kind='scheduled_report')


# ── Rule 4: Fixed section order & single `**我的看法**` ──────────────────────


def _base_report_card() -> str:
    return (
        '**🌅 美股开盘快报 · 12/21 09:30 ET**\n\n'
        '| 今日 USD | 市值 |\n|---:|---:|\n| +10 | 1,000 |\n\n'
        '| 代码 | 现价 | 今日 |\n|:---|---:|---:|\n| CRCL | 45.86 | +0.61% |\n\n'
        '**待你处理**\n- **CRCL** 观察\n\n'
        '**盘前至本档**\n- 执行账：待核验 1\n\n'
        '**信号**\n\n| 代码 | 信号 | 状态 / 说明 |\n| --- | --- | --- |\n| CRCL | WATCH | 观察 |\n\n'
        '**我的看法**\n'
        '保持纪律观察。\n\n'
        '---\n\n'
        '> △ SEC直连降级、镜像已检查：CRCL\n'
    )


def test_rule4_valid_order_passes_and_violations_fail():
    valid = _base_report_card()
    assert not report_lint.lint_rendered_report(valid, kind='scheduled_report')

    # Missing `**我的看法**`
    no_judgment = valid.replace('**我的看法**\n保持纪律观察。\n\n', '')
    assert any(f.rule == 'fixed-section-order' and '**我的看法**' in f.message
               for f in report_lint.lint_rendered_report(no_judgment, kind='scheduled_report'))

    # Duplicate `**我的看法**`
    dup_judgment = valid.replace('保持纪律观察。', '保持纪律观察。\n\n**我的看法**\n重复段。')
    assert any(f.rule == 'fixed-section-order' and 'found 2' in f.message
               for f in report_lint.lint_rendered_report(dup_judgment, kind='scheduled_report'))

    # Swapped sections (`**信号**` before `**待你处理**`)
    swapped = (
        '**🌅 美股开盘快报 · 12/21 09:30 ET**\n\n'
        '| 今日 USD | 市值 |\n|---:|---:|\n| +10 | 1,000 |\n\n'
        '| 代码 | 现价 | 今日 |\n|:---|---:|---:|\n| CRCL | 45.86 | +0.61% |\n\n'
        '**信号**\n\n| 代码 | 信号 | 状态 / 说明 |\n| --- | --- | --- |\n| CRCL | WATCH | 观察 |\n\n'
        '**待你处理**\n- **CRCL** 观察\n\n'
        '**我的看法**\n保持纪律观察。\n'
    )
    assert any(f.rule == 'fixed-section-order'
               for f in report_lint.lint_rendered_report(swapped, kind='scheduled_report'))

    # Health warning left mid-body instead of trailing footer
    mid_warn = valid.replace(
        '**待你处理**',
        '⛔ 资讯缺口：新闻源 未取到（不是无消息）\n\n**待你处理**',
    )
    assert any(f.rule == 'fixed-section-order' and 'footer' in f.message
               for f in report_lint.lint_rendered_report(mid_warn, kind='scheduled_report'))


# ── Rule 5: Structured action/risk table + structured-mutation proof ─────────


def test_rule5_structured_inputs_drive_merged_table_without_prose_changes():
    block = (
        '🇺🇸 美股盯盘 | 12/21 09:33 ET\n\n'
        '📊 市值 $3,594 | 浮盈 $-1,148 (-24.2%) | 今日 +$112 | ✅ 已实现 +$2,398\n\n'
        '| 代码 | 股 | 成本 | 现价 | 今日 | 浮% | 浮$ |\n'
        '|:---|---:|---:|---:|---:|---:|---:|\n'
        '| RKLX | 30 | 22.02 | 11.19 | +13.26% | -49.2% | -325 |\n'
        '| SPCH | 320 | 11.75 | 9.07 | -1.31% | -22.8% | -857 |\n'
    )
    constant_prose = (
        '▎操作建议\n计划按既定纪律跟踪。\n'
        '▎风险提示\n未结风险按复查安排逐项核对。\n'
    )
    plan_v1 = {
        'plan_date': '2026-12-21',
        'open': [
            dict(ticker='RKLX', action='cut', shares=30, condition='open',
                 execution_status='unknown', driven_by='risk_rule', plan_date='2026-12-21'),
            dict(ticker='SPCH', action='hold_and_watch', shares=0, condition='manual',
                 execution_status='unknown'),
        ],
    }
    policies = {'SPCH': {'forbid_reduce_advice': True, 'strategy': 'infinite_ammo_dca'}}
    followups_v1 = {
        'status': 'ok',
        'rows': [
            dict(breach_id='risk-hs', ticker='RKLX', leg='US', type='hard_stop',
                 state='scheduled', reason='暂缓重提，到期复查', review_at='2027-01-18',
                 days_open=159, decision_overdue=True, acknowledged=False,
                 severity='critical', recurrence_count=1),
        ],
        'notices': [],
    }
    debts_v1 = [dict(breach_id='risk-hs', ticker='RKLX', targets=['RKLX'], type='hard_stop', days_open=159)]

    out_v1 = chat_card.render_report(
        '🌅 美股开盘快报｜12/21 09:30 ET', block, constant_prose,
        plan_context=plan_v1, holding_policies=policies,
        risk_followups=followups_v1, risk_debts=debts_v1,
    )
    assert not report_lint.lint_rendered_report(out_v1, kind='scheduled_report')
    assert '| RKLX | 硬止损已触发 · 减仓30股 · 条件为开盘 · 执行状态未回填 |' in out_v1
    assert '已挂账 159 天' in out_v1 and '累计 1 次' in out_v1
    assert '| SPCH | 按策略不提供减仓建议；今日计划持有观察 | — |' in out_v1

    # Mutate ONLY structured inputs; keep prose byte-identical.
    plan_v2 = {
        'plan_date': '2026-12-21',
        'open': [
            dict(ticker='RKLX', action='cut', shares=50, condition='price_above',
                 condition_price=12.5, execution_status='followed',
                 driven_by='risk_rule', plan_date='2026-12-21'),
            dict(ticker='SPCH', action='hold_and_watch', shares=0, condition='manual',
                 execution_status='unknown'),
        ],
    }
    followups_v2 = {
        'status': 'ok',
        'rows': [
            dict(breach_id='risk-hs', ticker='RKLX', leg='US', type='hard_stop',
                 state='scheduled', reason='暂缓重提，到期复查', review_at='2027-02-01',
                 days_open=170, decision_overdue=True, acknowledged=False,
                 severity='critical', recurrence_count=4),
        ],
        'notices': [],
    }
    out_v2 = chat_card.render_report(
        '🌅 美股开盘快报｜12/21 09:30 ET', block, constant_prose,
        plan_context=plan_v2, holding_policies=policies,
        risk_followups=followups_v2, risk_debts=debts_v1,
    )
    assert not report_lint.lint_rendered_report(out_v2, kind='scheduled_report')
    assert '| RKLX | 硬止损已触发 · 减仓50股 · 条件为价格≥12.5 · 执行状态已执行 |' in out_v2
    assert '已挂账 170 天' in out_v2 and '2027-02-01 复查' in out_v2 and '累计 4 次' in out_v2

    # Mutate ONLY prose (with conflicting numbers); structured inputs unchanged -> table stays identical.
    alt_prose = (
        '▎操作建议\n计划按既定纪律跟踪，切勿随意追高。\n'
        '▎风险提示\n未结风险仍按原复查节奏跟踪。\n'
    )
    out_v2_alt = chat_card.render_report(
        '🌅 美股开盘快报｜12/21 09:30 ET', block, alt_prose,
        plan_context=plan_v2, holding_policies=policies,
        risk_followups=followups_v2, risk_debts=debts_v1,
    )
    t_v2 = [t for t in report_lint.extract_markdown_tables(out_v2) if t.section == '**操作建议与风险提示**']
    t_alt = [t for t in report_lint.extract_markdown_tables(out_v2_alt) if t.section == '**操作建议与风险提示**']
    assert t_v2 == t_alt and len(t_v2) == 1


def test_rule5_rejects_duplicate_ticker_rows_and_leaked_claim_lines():
    bad_card = (
        '**🌅 美股开盘快报 · 12/21 09:30 ET**\n\n'
        '| 今日 USD | 市值 |\n|---:|---:|\n| +10 | 1,000 |\n\n'
        '| 代码 | 现价 | 今日 |\n|:---|---:|---:|\n| RKLX | 11.19 | +13.26% |\n\n'
        '**我的看法**\n\n'
        '**操作建议与风险提示**\n\n'
        '| 标的 | 计划与执行 | 风险记录 |\n'
        '| --- | --- | --- |\n'
        '| RKLX | 减仓30股 | 硬止损 |\n'
        '| RKLX | 重复行 | 降杠杆 |\n\n'
        'RKLX 硬止损已触发，计划减仓30股，条件为开盘，执行状态未回填\n'
    )
    findings = report_lint.lint_rendered_report(bad_card, kind='scheduled_report')
    r5 = [f for f in findings if f.rule == 'structured-action-risk-table']
    assert any('Duplicate ticker row' in f.message for f in r5)
    assert any('leaked outside merged table' in f.message for f in r5)


# ── Rule 6: Dual-market HK/US intraday parity ────────────────────────────────


def test_rule6_hk_and_us_intraday_share_path_and_4col_table():
    hk_analyzer = (
        '🇭🇰 港股盯盘 | 12/21 11:03 HKT\n'
        '  恒指 22,198 ▲0.87%  恒科 3,636 ▲2.33%\n\n'
        '📊 市值 HK$62,801 | 浮盈 -57,682 (-47.9%) | 今日 +2,975\n\n'
        '| 代码 | 股 | 成本 | 现价 | 今日 | 浮% | 浮$ |\n'
        '|:---|---:|---:|---:|---:|---:|---:|\n'
        '| 00100 | 160 | 459.51 | 231.20 | +5.67% | -49.7% | -36,530 |\n'
        '📉 亏损持仓 1/1 | 2x杠杆敞口 30%\n'
    )
    us_analyzer = (
        '🇺🇸 美股盯盘 | 12/21 10:03 ET\n\n'
        '📊 市值 $3,464 | 浮盈 $-1,278 (-27.0%) | 今日 -$19 | ✅ 已实现 +$2,398\n\n'
        '| 代码 | 股 | 成本 | 现价 | 今日 | 浮% | 浮$ |\n'
        '|:---|---:|---:|---:|---:|---:|---:|\n'
        '| CRCL | 2 | 87.00 | 45.86 | +0.61% | -47.3% | -82 |\n'
        '| RKLX | 30 | 22.02 | 10.55 | +6.78% | -52.1% | -344 |\n'
        '📉 亏损持仓 2/2 | 杠杆ETF敞口 93%\n'
    )
    hk_parts = intraday_preflight.card_inputs(
        signals_detail=[{'ticker': '00100', 'level': 'STOP', 'line': '✋ STOP? 00100 | 今日+5.7%'}],
        holding_policies={}, seen_signals=set(), p0_lines=[],
        plan_ctx={'open': [{'ticker': '00100', 'action': 'hold_and_watch'}]},
        plan_triggers=[], movers=[('00100', 5.67)], leverage=[], mover_news={},
        soft_changes=[], first_slot=False, active_information='',
        setups={}, early='', radar={'rows': [], 'levels': {'00100': {'prior_20d_high': 240.0, 'pct_from_high': -3.3}}},
        add_side_reads={}, health=[], compact=True,
        soft_events=[{'ticker': '00100', 'kind': 't0_quality', 'grade': '偏高位（追高风险）'}],
        full_holdings=[{'ticker': '00100', 'price': 231.20, 'pct_1d': 5.67}],
    )
    us_parts = intraday_preflight.card_inputs(
        signals_detail=[{'ticker': 'CRCL', 'level': 'WATCH', 'line': '△ WATCH CRCL | 今日+0.6% 浮-47.3%'}],
        holding_policies={}, seen_signals=set(), p0_lines=[],
        plan_ctx={'open': []}, plan_triggers=[], movers=[('RKLX', 6.78)],
        leverage=[{'ticker': 'RKLX', 'underlying': 'RKLB', 'underlying_pct': 3.39, 'decimals': 2}],
        mover_news={'tickers': {'RKLX': {'status': 'no_recent_filing'}}},
        soft_changes=[], first_slot=False, active_information='',
        setups={}, early='', radar={'rows': [], 'levels': {'CRCL': {'prior_20d_high': 54.9, 'pct_from_high': -16.4}}},
        add_side_reads={}, health=[], compact=True,
        soft_events=[], full_holdings=[
            {'ticker': 'CRCL', 'price': 45.86, 'pct_1d': 0.61},
            {'ticker': 'RKLX', 'price': 10.55, 'pct_1d': 6.78},
        ],
    )
    hk_card = intraday_postflight.assemble_message(
        {'raw_wechat_block': chat_card.render(analyzer=hk_analyzer, **hk_parts)},
        '▎我的看法\n港股短线弹性偏强，维持纪律观察。',
    )
    us_card = intraday_postflight.assemble_message(
        {'raw_wechat_block': chat_card.render(analyzer=us_analyzer, **us_parts)},
        '▎我的看法\n美股杠杆波动放大，无新增公告催化。',
    )
    assert not report_lint.lint_intraday_market_parity(hk_card, us_card)
    assert not report_lint.lint_rendered_report(hk_card, kind='intraday_compact')
    assert not report_lint.lint_rendered_report(us_card, kind='intraday_compact')


def test_rule6_rejects_stray_signal_bullet_and_column_mismatch():
    bad_us = (
        '**🇺🇸 美股盯盘 · 12/21 10:03 ET**\n\n'
        '| 今日 USD | 市值 |\n|---:|---:|\n| -19 | 3,464 |\n\n'
        '| 代码 | 现价 | 今日 |\n|:---|---:|---:|\n| CRCL | 45.86 | +0.61% |\n\n'
        '**本档变化**\n'
        '- WATCH CRCL：今日+0.6% 浮-47.3%\n\n'
        '| 代码 | 变化 | 距前高 |\n'
        '| --- | --- | --- |\n'
        '| RKLX | RKLB +3.39% | — |\n\n'
        '**我的看法**\n> 维持观察。\n'
    )
    findings = report_lint.lint_rendered_report(bad_us, kind='intraday_compact')
    r6 = [f for f in findings if f.rule == 'dual-market-intraday-parity']
    assert any('Stray signal/soft-change bullet' in f.message for f in r6)
    assert any('table header must be' in f.message for f in r6)


# ── Rule 7: No standalone number-only lines or duplicate facts ───────────────


@pytest.mark.parametrize('orphan_line', ['00100', '> 00100', '6', '46.38', '+5.06%', '-325'])
def test_rule7_rejects_standalone_number_lines(orphan_line):
    card = (
        '**🇭🇰 港股盯盘 · 12/21 11:03 HKT**\n\n'
        '| 今日 HKD | 市值 |\n|---:|---:|\n| +2,975 | 62,801 |\n\n'
        '| 代码 | 现价 | 今日 |\n|:---|---:|---:|\n| 00100 | 231.20 | +5.67% |\n\n'
        '**本档变化**\n- 本档无新变化\n\n'
        '**我的看法**\n'
        f'{orphan_line}\n'
        '> 维持观察。\n'
    )
    findings = report_lint.lint_rendered_report(card, kind='intraday_compact')
    assert any(f.rule == 'no-orphan-numbers-or-duplicates' and 'Standalone number-only' in f.message
               for f in findings)


def test_rule7_rejects_duplicate_lines_and_table_prose_duplication():
    bad_card = (
        '**🌅 美股开盘快报 · 12/21 09:30 ET**\n\n'
        '| 今日 USD | 市值 |\n|---:|---:|\n| +112 | 3,594 |\n\n'
        '| 代码 | 现价 | 今日 |\n|:---|---:|---:|\n| RKLX | 11.19 | +13.26% |\n\n'
        '**风险待复查**\n'
        '- **RKLX** 硬止损 · 严重 · 暂缓重提，到期复查 · 159 天未结 · 复查 01/18（UTC 日）\n'
        '- 回复「风险待复查」查看编号和处置选项。\n\n'
        '**我的看法**\n\n'
        '**技术面**\n'
        'RKLX 报价 11.19，当日涨跌 +13.26%\n'
        '重复观察句。\n'
        '重复观察句。\n\n'
        '**操作建议与风险提示**\n\n'
        '| 标的 | 计划与执行 | 风险记录 |\n'
        '| --- | --- | --- |\n'
        '| RKLX | 硬止损已触发 · 减仓30股 | 硬止损 · 已挂账 159 天 · 2027-01-18 复查 |\n'
    )
    findings = report_lint.lint_rendered_report(bad_card, kind='scheduled_report')
    r7 = [f for f in findings if f.rule == 'no-orphan-numbers-or-duplicates']
    assert any('Duplicate line' in f.message for f in r7)
    assert any('duplicates top holdings table' in f.message for f in r7)
    assert any('Duplicate risk age' in f.message for f in r7)


def test_rule7_intraday_rejects_plan_risk_echo_and_labels_standalone_anomaly_ticker(tmp_path):
    ctx = {
        'prose_claims_version': 2,
        'market': 'hk',
        'full_holdings': [{'ticker': '00100', 'price': 231.20, 'pct_1d': 5.67}],
        'anomalies': [{'ticker': '00100', 'pct_1d': 5.67}],
        'quote_coverage': {'active': 1, 'refreshed': 1, 'unrefreshed': [], 'unverified': []},
        'raw_wechat_block': (
            '**🇭🇰 港股盯盘 · 12/21 11:03 HKT**\n\n'
            '| 今日 HKD | 市值 |\n|---:|---:|\n| +2,975 | 62,801 |\n\n'
            '| 代码 | 现价 | 今日 |\n|:---|---:|---:|\n| 00100 | 231.20 | +5.67% |\n\n'
            '**本档变化**\n- 本档无新变化'
        ),
    }
    prose = '▎我的看法\n[[/ctx/anomalies/0/ticker]]\n本档归因暂缺，先核对行情覆盖与持仓变化，等待条件确认。[[/ctx/quote_coverage|ack]]'
    text, _, _, _ = intraday_postflight.prepare_prose(ctx, prose, tmp_path)
    assert '> 异动标的 00100' in text
    assert '> 00100\n' not in text
    assert not report_lint.lint_rendered_report(text, kind='intraday_compact')

    # Raw plan/risk claim echoed inside intraday judgment must fail Rule 7.
    echoed = text + '\n> 00100 计划减仓100股，条件为开盘，执行状态未回填'
    findings = report_lint.lint_rendered_report(echoed, kind='intraday_compact')
    assert any(f.rule == 'no-orphan-numbers-or-duplicates' and 'echoed raw plan/risk' in f.message
               for f in findings)


# ── Rule 8: Golden baseline regression across real 2026-12-21 / 12-19 slots ─


def test_rule8_golden_fixture_coverage_includes_required_slots():
    slots = {case['slot'] for case in GOLDEN_CASES}
    required = {
        'hk-open-0930',
        'hk-intraday-1103',
        'hk-mid-1200',
        'hk-close-1610',
        'us-open-0930',
        'us-intraday-1003',
        'us-intraday-1033',
        'us-close-1219',
    }
    assert required <= slots


@pytest.mark.parametrize('case', GOLDEN_CASES, ids=[c['slot'] for c in GOLDEN_CASES])
def test_rule8_golden_slot_replay_and_lint(case):
    wechat, telegram = report_lint.replay_golden_case(case)
    assert wechat == case['expected_wechat']
    assert telegram == case['expected_telegram']
    wc_findings = report_lint.lint_rendered_report(wechat, kind=case['kind'], slot=f"{case['slot']}:wechat")
    tg_findings = report_lint.lint_rendered_report(telegram, kind=case['kind'], slot=f"{case['slot']}:telegram")
    pair_findings = report_lint.lint_channel_pair(wechat, telegram, kind=case['kind'], slot=case['slot'])
    all_findings = wc_findings + tg_findings + pair_findings
    assert not all_findings, '\n'.join(f.format() for f in all_findings)


def test_rule8_full_golden_lint_and_cli_entrypoint():
    assert report_lint.lint_golden_fixtures(ROOT) == []
    assert report_lint.main(['--root', str(ROOT), '--source-only']) == 0
    assert report_lint.main(['--root', str(ROOT)]) == 0
