"""Market cards must remain readable after binding and mobile line wrapping."""
from clawock.decision.daily_action import resolve
from clawock.market_data import hk_analysis
from clawock.prose_claims import ClaimRenderer


def test_coverage_counts_keep_tokens_and_labels():
    renderer = ClaimRenderer({
        'quote_coverage': {'active': 6, 'refreshed': 6},
        'anomalies': [{'ticker': '01234'}],
        'peer_scan': {
            'CRCL': {'rank': None, 'rank_size': 1, 'top_3': [{'ticker': 'CRCL', 'pct_1d': 0.33}]},
            'RKLX': {'rank': 3, 'rank_size': 11, 'top_3': [{'ticker': 'ASTS', 'pct_1d': 21.98}]},
        },
    })
    draft = ('[[/ctx/anomalies/0/ticker]]\n[[/ctx/quote_coverage/refreshed]]\n'
             '[[/ctx/quote_coverage/active]]\n已核 [[/ctx/quote_coverage/active]] 只\n'
             '[[/ctx/peer_scan/CRCL/top_3/0/pct_1d]]\n'
             '[[/ctx/peer_scan/RKLX/top_3/0/pct_1d]]')
    assert renderer.render(draft, '报告', report_labels=True) == (
        '异动标的 01234\n已刷新行情 6 只\n在场持仓 6 只\n已核 6 只\n'
        'CRCL 同业仅自身：+0.33%\nRKLX 同业参考：ASTS +21.98%')
    assert renderer.action_lines == [
        '异动标的 01234', '已刷新行情 6 只', '在场持仓 6 只',
        'CRCL 同业仅自身：+0.33%', 'RKLX 同业参考：ASTS +21.98%',
    ]


def test_wechat_news_headlines_avoid_midword_truncation(monkeypatch, capsys):
    from clawock.market_data import us_analysis

    title = 'Circle Internet Group (CRCL) Could Be 48% Undervalued'
    long_title = (
        "Nvidia's $952 billion day leads the year that shook Wall Street "
        'and reshaped artificial intelligence spending worldwide'
    )
    us_data = {'portfolios': {'us_stocks': {'holdings': [
        {'ticker': 'CRCL', 'shares': 2, 'avg_cost': 87, 'current_price': 45.73,
         'today_change_pct': 0.33, 'pnl_percent': -47.4, 'pnl': -83},
    ], 'realized_pnl': 0}}}
    analyses = [{
        'holding': us_data['portfolios']['us_stocks']['holdings'][0],
        'signal': 'HOLD', 'reasons': [],
        'news': [{'headline': title}, {'headline': long_title}],
    }]
    from clawock.harness.chat_card import render_report

    payload = us_analysis.build_wechat_payload(us_data, analyses)
    assert payload["signals"] == []
    card = render_report("Report", "", "", news=payload["news"])
    assert "Finnhub 按代码检索" in card and title in card
    us_analysis.print_wechat_report(us_data, analyses, md_table=True)
    us_out = capsys.readouterr().out
    assert title in us_out
    assert 'Could Be 48% Und\n' not in us_out
    assert '…' in us_out and 'worldwid…' not in us_out

    holding = dict(ticker='01234', stock_name='EXAMPLE-W', shares=10, current_price=5)
    monkeypatch.setattr(hk_analysis, 'region_book', lambda *_: (None, {'holdings': [holding]}))
    monkeypatch.setattr(hk_analysis, 'fetch_indices', dict)
    monkeypatch.setattr(hk_analysis, 'today_pnl_for_session', lambda *_: 0)
    monkeypatch.setattr(hk_analysis, 'signal', lambda _: 'HOLD')
    hk_analysis.print_wechat_report({}, {'01234': [{'headline': title}]}, md_table=True)
    hk_out = capsys.readouterr().out
    assert title in hk_out


def test_signal_keeps_full_name(monkeypatch, capsys):
    holding = dict(ticker='01234', stock_name='EXAMPLE-W', shares=10, current_price=5)
    monkeypatch.setattr(hk_analysis, 'region_book', lambda *_: (None, {'holdings': [holding]}))
    monkeypatch.setattr(hk_analysis, 'fetch_indices', dict)
    monkeypatch.setattr(hk_analysis, 'today_pnl_for_session', lambda *_: 0)
    monkeypatch.setattr(hk_analysis, 'signal', lambda _: '✋ STOP?')
    hk_analysis.print_wechat_report({}, md_table=True)
    assert 'STOP? 01234 EXAMPLE-W |' in capsys.readouterr().out


def test_plan_notice_distinguishes_prior_and_same_day():
    old = dict(ticker='01234', leg='HK', action='hold_and_watch', decision_id='a',
               plan_date='2026-01-05', condition={'type': 'open'})
    new = dict(old, decision_id='b', plan_date='2026-01-06', condition={'type': 'manual'})
    winners, notices = resolve([old, new], new['plan_date'], lambda _: True)
    assert winners[0]['decision_id'] == 'b'
    assert notices == ['01234 新旧计划不同，按 2026-01-06 决定']
    assert resolve([new, new], new['plan_date'], lambda _: True) == (
        [], ['01234 同日冲突或字段无效，暂停并复核'])


def test_report_labels_carried_count_only_when_standalone():
    token = '[[/ctx/plan_context/carried_over]]'
    for count in (0, 1, 12):
        renderer = ClaimRenderer({'plan_context': {'carried_over': count}})
        draft = f'{token}\n旧计划共 {token} 条'
        assert renderer.render(draft, '报告', report_labels=True) == (
            f'沿用旧计划 {count} 条\n旧计划共 {count} 条')
        assert not renderer.issues


def test_mobile_whole_and_fractional_shares_keep_quote_precision():
    from clawock.adapters.mobile import render_holdings_table

    rows = [dict(code='ABC', shares=n, price=2.504, cost=10) for n in (2, 30.0, 1.125)]
    cells = [[v.strip() for v in row.split('|')] for row in render_holdings_table(rows, currency='USD')[2:]]
    assert [row[2] for row in cells] == ['2', '30', '1.125']
    assert all(row[3:5] == ['10.00', '2.504'] for row in cells)


def test_peer_rank_identifies_underlying_and_session():
    from clawock.prose_claims import report_facts

    from clawock.harness.report_preflight import trim_peer_scan

    scan = {'ETF': {
        'anchor_ticker': 'ABC', 'anchor_session': '2026-01-05',
        'anchor_pct_1d': 0.4, 'listed_peers': [{'ticker': 'XYZ', 'pct_1d': 1.2}],
    }}
    ctx = {'context_id': 'example', 'peer_scan': trim_peer_scan(scan, structured=True)}
    fact = report_facts(ctx)['peer_scan.ETF.snapshot']
    assert 'ETF（标的 ABC，2026-01-05） 同业排名 2/2' in fact['display']
    assert ClaimRenderer(ctx).render(fact['token'], '报告') == fact['display']


def test_open_report_scalar_claims_keep_context_after_table_merge():
    from clawock.harness import chat_card, report_lint

    plan = dict(ticker='01234', action='add_only_on_trigger', condition='price_above',
                condition_price=3.488, shares=4200.0, pct=100.0)
    trigger = dict(ticker='01234', last=3.52, through_pct=0.92, restated_count=1)
    debt = dict(ticker='05678', targets=['05678'], type='hard_stop', days_open=132)
    ctx = dict(prose_claims_version=2, plan_context={'open': [plan]},
               plan_triggers=[trigger], risk_debts=[debt])
    renderer = ClaimRenderer(ctx)
    draft = (
        '▎操作建议\n[[/ctx/plan_context/open/0/condition_price]]\n'
        '[[/ctx/plan_context/open/0/shares]]\n[[/ctx/plan_context/open/0/pct]]\n\n'
        '等待执行回报。\n\n[[/ctx/plan_triggers/0/last]]\n'
        '[[/ctx/plan_triggers/0/through_pct]]\n[[/ctx/plan_triggers/0/restated_count]]\n\n'
        '▎风险提示\n[[/ctx/risk_debts/0/days_open]]\n\n核对流动性。')
    prose = renderer.render(draft, '报告', report_labels=True)
    assert not renderer.issues and len(renderer.resolved_tokens) == 7
    body = chat_card.render_report(
        '港股开盘快报', '', prose, plan_context=ctx['plan_context'],
        risk_debts=[debt], suppressed_claim_lines=renderer.section_claim_lines)
    assert '| 01234 | 触发加仓4200股 · 条件为价格≥3.488' in body
    section = body.split('**操作建议与风险提示**')[1]
    assert section.count('132 天') == section.count('3.488') == section.count('4200') == 1
    assert '等待执行回报。' in body and '核对流动性。' in body
    for text in ('计划仓位比例为 100.0%', '现价为 3.52', '穿越幅度为 0.92%', '计划重述次数为 1 次'):
        assert f'01234 {text}。' in body
    findings = report_lint.lint_rendered_report(body, expect_summary_table=False, expect_holdings_table=False)
    assert not [f for f in findings if f.rule == 'no-orphan-numbers-or-duplicates']


def test_report_metrics_bind_before_expansion_even_with_markup():
    renderer = ClaimRenderer({'signal_count': {'stop': 7}})
    token = '[[/ctx/signal_count/stop]]'
    draft = f'止损 {token} 只\n| {token} |\n> - **{token}**'
    assert renderer.render(draft, '盘中判断', report_labels=True) == (
        '止损 7 只\n| 7 只 |\n> - **本档止损 7 只**')
    assert not renderer.issues


def test_undeclared_metric_cannot_be_offered_rendered_or_receipted():
    from clawock.harness import report
    from clawock.reporting import evidence

    ctx = {'signal_count': {'future_pct': 37}, 'unknown': [{'shares': 42}]}
    catalog = evidence.build_catalog(ctx)
    assert 'signal_count.future_pct' not in catalog and 'unknown.0.shares' not in catalog
    for path in ('signal_count/future_pct', 'unknown/0/shares', 'unknown|count'):
        for draft in ('{}', '指标为 {}。', '| {} |'):
            renderer = ClaimRenderer(ctx)
            token = '[[/ctx/' + path + ']]'
            assert renderer.render(draft.format(token), '报告', report_labels=True) == draft.format('—')
            assert '未声明标量指标' in renderer.issues[0] and path in renderer.issues[0]
            assert report.categorize(renderer.issues) == 'fail'
            assert not renderer.resolved_tokens and not renderer.action_lines


def test_single_declaration_drives_writer_units_expansion_and_secondary_lint(monkeypatch):
    from clawock import report_metrics
    from clawock.harness import report_lint
    from clawock.reporting import evidence

    ctx = {'depth': [{'ticker': 'ABC', 'available': 9}]}
    monkeypatch.setitem(report_metrics.SCHEMA, 'depth/#', ('row', {
        'available': report_metrics.Metric('可用数量', ' 手'),
    }))
    catalog = evidence.build_catalog(ctx)
    token, _ = evidence.render('{{depth.0.available}} 手', catalog)
    assert token == '[[/ctx/depth/0/available]]'
    renderer = ClaimRenderer(ctx)
    line = renderer.render(token, '报告', report_labels=True)
    assert line == 'ABC 可用数量为 9 手。'
    assert not renderer.issues
    assert report_lint.bare_scalar_line('9 手')
    assert not report_lint.bare_scalar_line(line)


def test_missing_subject_or_currency_denies_even_a_known_metric():
    ctx = {'plan_triggers': [{'last': 4}], 'account_summary': {'market_value': 5}}
    renderer = ClaimRenderer(ctx)
    draft = '[[/ctx/plan_triggers/0/last]]\n[[/ctx/account_summary/market_value]]'
    assert renderer.render(draft, '报告', report_labels=True) == '—\n—'
    assert len(renderer.blocking_issues) == 2 and not renderer.resolved_tokens
