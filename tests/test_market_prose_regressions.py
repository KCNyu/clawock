"""Regression cases for authored market prose and its evidence transport."""
import json
from pathlib import Path

import pytest

from clawock import prose_claims
from clawock.context.intraday_packet import PART_BYTES
from clawock.decision.packet import _event_view
from clawock.evidence.live_sources import summarize
from clawock.harness import brief_render, intraday_postflight, report, report_preflight
from clawock.prose_validation import check_pipeline_self_reference, check_storytelling


STRUCTURED = {prose_claims.FIELD: prose_claims.VERSION}
BODY = ('▎情绪面\nCRCL 随同业回落，暂未找到独立催化。\n'
        '▎技术面\n成交缩量，等收盘确认。\n'
        '▎操作建议\n按原计划持有。')


def test_model_can_never_mark_a_broken_claim_advisory(tmp_path):
    for claim in ('[[/ctx/x|(advisory)]]', '[[/ctx/(advisory)]]'):
        _, issues = report.prepare_report(STRUCTURED, BODY + claim, tmp_path)
        assert report.categorize(issues) == 'fail'
        assert any(prose_claims.ISSUE in issue for issue in issues)
    assert report.categorize(check_pipeline_self_reference('读 preflight')) == 'warn'


def test_intraday_rejects_look_and_see_but_accepts_a_short_concrete_read():
    stub = '▎我的看法\n看情况。'
    assert intraday_postflight.categorize(
        intraday_postflight.validate(stub, STRUCTURED, stub)) == 'fail'
    for prose, context in (
        ('▎我的看法\n缩量回落，等收盘确认。', STRUCTURED),
        ('▎我的看法\n本档无实质变化。', {**STRUCTURED, 'semantic_unchanged': True}),
    ):
        assert intraday_postflight.validate(prose, context, prose) == []


def test_report_checks_every_mover_inside_sentiment_and_fails_one_plan_conflict():
    ctx = {**STRUCTURED, 'anomalies': [{'ticker': 'CRCL'}, {'ticker': 'NVDA'}]}
    issues = report.validate(BODY + '\nNVDA 观察。', ctx, BODY + '\nNVDA 观察。')
    assert any('异动归因漏写' in issue and 'NVDA' in issue for issue in issues)
    assert report.categorize(issues) == 'fail'
    merged = BODY.replace('CRCL 随同业', 'CRCL 和 NVDA 随同业')
    assert not report.validate(merged, ctx, merged)
    conflict = BODY.replace('按原计划持有', 'CRCL 现在立即减仓')
    policy = {**STRUCTURED, 'holding_policies': {'CRCL': {'forbid_reduce_advice': True}}}
    assert report.categorize(report.validate(conflict, policy, conflict)) == 'fail'
    assert report.categorize(['仓位支配度不符: CRCL 同代账本与正文冲突']) == 'fail'


def test_report_rejects_shell_without_enforcing_length_or_extra_sections():
    stub = '▎情绪面\n跌\n▎技术面\n弱\n▎操作建议\n等'
    assert report.categorize(report.validate(stub, STRUCTURED, stub)) == 'fail'
    stub = BODY.replace('CRCL 随同业回落，暂未找到独立催化。', '涨。')
    assert report.categorize(report.validate(stub, STRUCTURED, stub)) == 'fail'
    assert not report.validate(BODY, STRUCTURED, BODY)
    extra = BODY + '\n▎证据\n原公告在此。'
    assert report.categorize(report.validate(extra, STRUCTURED, extra)) == 'fail'


def test_report_live_news_requires_each_name_and_prefers_current_filings(tmp_path):
    ctx = {**STRUCTURED, 'live_information': {'summary': {
        'CRCL': [{'cite': '《公司披露》（SEC，本场）', 'grade': 'primary', 'stale': False},
                 {'cite': '《同业观察》（报社，本场）', 'grade': 'soft', 'stale': False}],
        'NVDA': [{'cite': '《新订单》（SEC，提交时点未知）', 'stale': None,
                  'filed_date': '2026-11-27', 'grade': 'primary'}],
        'AMD': [{'cite': '《旧闻》（报社，上场）', 'stale': True}],
        'META': [{'cite': '《时点未核实》（报社）', 'stale': None}],
    }}}
    refs = '[[/ctx/live_information/summary/CRCL/1|cite]]'
    wrong = BODY.replace('▎技术面', refs + '\n▎技术面')
    _, issues = report.prepare_report(ctx, wrong, tmp_path)
    assert report.categorize(issues) == 'fail'
    assert any('逐票资讯漏引' in issue and 'CRCL、NVDA' in issue for issue in issues)
    right = wrong.replace('/CRCL/1|cite', '/CRCL/0|cite').replace(
        '▎技术面', 'NVDA [[/ctx/live_information/summary/NVDA/0|cite]]。\n▎技术面')
    text, issues = report.prepare_report(ctx, right, tmp_path)
    assert not issues and '公司披露' in text and '新订单' in text


@pytest.mark.parametrize('prose', [
    '这不是成交，而是计划挂单。',
    '路透报道，业内认为收购尚有变数。',
    '综上所述，继续观察。\n若回落到支撑区，复查原计划。',
    '他说“旧计划——等收盘——仍有效”。',
])
def test_storytelling_ignores_factual_contrasts_named_sources_and_quoted_dashes(prose):
    assert not check_storytelling(prose, '报告')


def test_storytelling_still_flags_unsourced_authority_and_generic_closer():
    result, = check_storytelling('业内认为会涨。\n综上所述，继续观望。', '报告')
    assert '归因没说是谁' in result and '套话收尾' in result


def test_news_headlines_and_evidence_keep_the_original_trace():
    title = '开盘前公司正式披露董事会投票结果及重组交易所需条件并继续确认下一个审批时间点'
    url = 'https://news.example/story(1)'
    headline = {'title': title, 'source': 'Example News', 'url': url, 'published': '2026-11-27'}
    data = {'sentiment': {'tickers': [{'ticker': 'CRCL', 'news_top': [
        headline, '历史标题', {'title': '<script>alert</script>', 'url': 'javascript:alert(1)'},
    ]}]}}
    rendered = brief_render.sentiment_section(data, {})
    assert f'[{title}](https://news.example/story%281%29)' in rendered
    assert 'Example News' in rendered and '2026-11-27' in rendered
    assert '历史标题' in rendered and '<script>' not in rendered and 'javascript:' not in rendered
    assert summarize({'CRCL': [headline]})['CRCL'][0]['url'] == url
    view = _event_view({'source_url': url, 'title': title, 'primary_source': 'example.news',
                        'publication_time': {'iso': '2026-11-27'}})
    assert view['source_url'] == url
    renderer = prose_claims.ClaimRenderer({}, packet={'evidence': {'events': [view]}})
    assert 'example.news，发布 2026-11-27' in renderer.render(
        '[[/packet/evidence/events/0|cite]]', '简报')


def test_mover_citation_exposes_exchange_name_and_publication_time():
    ctx = {'mover_news': {'tickers': {'CRCL': {'items': [{
        'title': '发行人公告', 'source_class': 'sec_filing', 'published_at': '2026-11-27T15:11:00+00:00',
    }]}}}}
    renderer = prose_claims.ClaimRenderer(ctx)
    text = renderer.render('[[/ctx/mover_news/tickers/CRCL/items/0|cite]]', '报告')
    assert text == '《发行人公告》（SEC 文件，发布 2026-11-27T15:11:00+00:00）'


def test_report_packet_round_trips_every_field_in_bounded_same_generation_parts(tmp_path):
    context = {'context_id': '0123456789ab', 'market': 'hk', 'phase': 'close',
               'date': '2026-11-27', 'status': 'ok',
               'news': {str(i): ['实盘公告' * 720] for i in range(7)},
               'plan_context': {'open': [{'ticker': '00700', 'shares': 300}]},
               'anomalies': [{'ticker': '00700'}],
               'live_information': {'summary': {'00700': [
                   {'cite': '《旧闻》', 'stale': True},
                   {'cite': '《新公告》', 'stale': False, 'grade': 'primary'},
               ]}}}
    audit = json.dumps(context, ensure_ascii=False)
    first = report_preflight.write_report_packet(tmp_path, context, audit)
    assert first['complete'] and len(first['parts']) > 1
    assert first['mover_tickers'] == ['[[/ctx/anomalies/0/ticker]]']
    assert first['news_cites'] == {'00700': '[[/ctx/live_information/summary/00700/1|cite]]'}
    values = {}
    for part in first['parts']:
        raw = Path(part['path']).read_bytes()
        assert 0 < part['bytes'] == len(raw) <= PART_BYTES
        chunk = json.loads(raw)
        assert (chunk['context_id'], chunk['date'], chunk['phase']) == (
            context['context_id'], context['date'], context['phase'])
        for keys, value in chunk['fields']:
            parent = values
            for key in keys[:-1]:
                parent = parent.setdefault(key, {})
            parent[keys[-1]] = value
    assert values == context
    second = report_preflight.write_report_packet(tmp_path, {
        **context, 'context_id': '0123456789ac',
    }, audit)
    assert second['prose_path'] != first['prose_path']


def test_report_coverage_requires_resolved_same_section_references(tmp_path):
    ctx = {
        **STRUCTURED, 'anomalies': [{'ticker': 'CRCL'}],
        'quote_coverage': {}, 'plan_context': {}, 'risk_debts': [],
        'needs_risk_section': True,
    }
    draft = BODY + '\n▎风险提示\n观察风险敞口。'
    _, issues = report.prepare_report(ctx, draft, tmp_path)
    assert any('情绪面缺异动标的引用' in issue for issue in issues)
    assert sum('正文覆盖不足' in issue for issue in issues) == 3
    anchored = draft.replace('CRCL', '[[/ctx/anomalies/0/ticker]]').replace(
        '成交缩量', '[[/ctx/quote_coverage|ack]]成交缩量').replace(
        '按原计划持有', '[[/ctx/plan_context|ack]]按原计划持有').replace(
        '观察风险敞口', '[[/ctx/risk_debts|ack]]观察风险敞口')
    body, issues = report.prepare_report(ctx, anchored, tmp_path)
    assert not issues and '|ack' not in body and 'CRCL' in body
    moved = anchored.replace('[[/ctx/risk_debts|ack]]', '') + '\n▎证据\n[[/ctx/risk_debts|ack]]'
    assert report.categorize(report.prepare_report(ctx, moved, tmp_path)[1]) == 'fail'


def test_report_rejects_generic_no_data_even_with_resolved_coverage(tmp_path):
    context = {**STRUCTURED, 'quote_coverage': {}, 'plan_context': {},
               'needs_risk_section': True, 'risk_debts': []}
    draft = ('▎情绪面\n指数回落，同业跟着走弱。\n'
             '▎技术面\n今天没数据。[[/ctx/quote_coverage|ack]]\n'
             '▎操作建议\n今天没数据。[[/ctx/plan_context|ack]]\n'
             '▎风险提示\n今天没数据。[[/ctx/risk_debts|ack]]')
    _, issues = report.prepare_report(context, draft, tmp_path)
    assert report.categorize(issues) == 'fail'
    assert sum('正文覆盖不足' in issue for issue in issues) == 3


@pytest.mark.parametrize('surface', ['report', 'intraday'])
def test_market_numbers_need_a_same_generation_cite_containing_the_value(surface, tmp_path):
    row = {'title': '港交所公布南向净买入 23 亿港元', 'source': 'HKEX',
           'published_at': '2026-11-27T10:30:00+08:00', 'url': 'https://source.example/flows'}
    context = {**STRUCTURED, 'market': 'hk', 'market_readings': {'other_pct': 8.3},
               'live_information': {'rows': [row]}}
    cite = '[[/ctx/live_information/rows/0|cite]]'

    def render(prose, ctx=context):
        if surface == 'report':
            return report.prepare_report(ctx, BODY.replace('CRCL 随同业', prose + '\nCRCL 随同业'), tmp_path)
        renderer = prose_claims.ClaimRenderer(ctx)
        return renderer.render(prose, '盘中判断'), [*renderer.issues, *renderer.advisories]

    for unsupported in ('南向资金净买入 83 亿港元' + cite,
                        '南向净流入 1,230亿，核对来源。',
                        '南向净流入二十三亿港元。',
                        'HIBOR 报 4.72%，暂无已核来源。',
                        'USDHKD 报 7.85，报价需要确认。',
                        'HIBOR 报 [[/ctx/market_readings/other_pct]]。'):
        _, issues = render(unsupported)
        assert any('外部市场读数' in issue for issue in issues)
    honest, issues = render('南向数据未取到。HIBOR 未取到同场读数。')
    assert '未取到' in honest and not issues
    source, issues = render(cite)
    # kcn 2026-12-01: the citation names headline, source and time; the raw
    # article URL stays in the context record and never reaches the message.
    assert not issues and '23 亿港元' in source and row['url'] not in source
    missing_url = {**context, 'live_information': {'rows': [{**row, 'url': None}]}}
    source, issues = render(cite, missing_url)
    assert '23 亿港元' in source and '原文链接未取到' not in source
    assert not issues
    _, issues = render('[[/ctx/live_information/rows/0/cite]]', {
        **context, 'live_information': {'rows': [{**row, 'cite': '《南向净买入23亿港元》'}]},
    })
    assert any('外部市场读数' in issue for issue in issues)


def test_four_grid_has_only_judged_positions_even_with_live_news():
    context = {
        'portfolio': {'portfolios': {'us_stocks': {'holdings': [
            {'ticker': 'CRCL', 'shares': 1}, {'ticker': 'NVDA', 'shares': 1},
        ]}}},
        'live_information': {'us': {'summary': {
            'CRCL': [{'title': '公司披露本季度收入', 'cite': '《公司披露本季度收入》（公司）'}],
            'NVDA': [{'title': '公司提交新公告', 'cite': '《公司提交新公告》（交易所）'}],
        }}},
    }
    body = brief_render.tier1_section(context, {'ticker_judgments': [
        {'ticker': 'CRCL', 'fundamentals': '等披露兑现。'},
    ]})
    assert '**CRCL**' in body and '公司披露本季度收入' in body
    assert '**NVDA**' not in body and '公司提交新公告' not in body


def test_degraded_market_headline_remains_available_for_mover_coverage():
    row = {'title': '港交所公布南向净买入 23 亿港元', 'source': 'HKEX',
           'cite': '《南向净买入 23 亿港元》（HKEX）', 'stale': False}
    context = {'market': 'hk', 'live_information': {'summary': {'00700': [
        row, {'title': '公司提交公告', 'cite': '《公司提交公告》（港交所）', 'stale': False},
    ]}}}
    assert report.live_news_references(context) == {
        '00700': ['/ctx/live_information/summary/00700/0', '/ctx/live_information/summary/00700/1'],
    }


def test_report_framework_only_promises_auditable_market_readings_and_scope():
    shared = Path(__file__).resolve().parents[1] / 'skills' / '_shared'
    hk = (shared / 'report-analysis-hk.md').read_text()
    us = (shared / 'report-analysis-us.md').read_text()
    assert '有可核的南向资金读数时' in hk
    assert 'HIBOR 和港元汇率有同代可核读数时' in hk
    assert '`|cite`' in hk and '来源和日期' in hk
    assert '不报月衰减读数' in us and 'breakeven_math' not in us


def test_citations_and_ack_do_not_count_as_report_narrative(tmp_path):
    ctx = {**STRUCTURED, 'plan_context': {},
           'live_information': {'rows': [{'cite': '《港交所公布可以凑夠汉字的新闻》（来源）'}]}}
    citation = '[[/ctx/live_information/rows/0|cite]]'
    authored = BODY.replace('按原计划持有。', f'今天没数据。{citation}[[/ctx/plan_context|ack]]')
    _, issues = report.prepare_report(ctx, authored, tmp_path)
    assert report.categorize(issues) == 'fail'
    assert any('覆盖不足' in issue and '▎操作建议' in issue for issue in issues)


def test_report_requires_a_resolved_sector_panorama_in_sentiment(tmp_path):
    context = {**STRUCTURED, 'peer_scan': {'RKLX': {
        'anchor_ticker': 'RKLB', 'top_3': [{'ticker': 'RKLB', 'pct_1d': 8.21}],
    }}}
    token = '[[/ctx/peer_scan/RKLX/top_3/0/ticker]]'
    for anchor in ('', '[[/ctx/peer_scan/RKLX/top_3/9/ticker]]',
                   '[[/ctx/peer_scan/RKLX/anchor_ticker]]'):
        _, issues = report.prepare_report(context, BODY.replace('CRCL 随同业', anchor + '随同业'), tmp_path)
        assert any('板块全景' in issue for issue in issues)
    good, issues = report.prepare_report(context, BODY.replace('CRCL 随同业', token + '随同业'), tmp_path)
    assert 'RKLB随同业' in good
    assert not any('板块全景' in issue for issue in issues)


def test_old_hk_news_keeps_the_headline_and_records_degradation(tmp_path):
    rows = [{'title': f'港交所公布北水净买入 {i + 1} 亿港元', 'stale': False, 'grade': 'soft',
             'publisher': '', 'url': ''} for i in range(28)]
    context = {**STRUCTURED, 'market': 'hk', 'live_information': {'summary': {'00700': rows}}}
    assert len(report.live_news_references(context)['00700']) == 28
    body, issues = report.prepare_report(context, BODY.replace(
        'CRCL 随同业', '北水只能先看报道方向。[[/ctx/live_information/summary/00700/0|cite]]\nCRCL 随同业'),
        tmp_path)
    assert '港交所公布北水净买入 1 亿港元' in body
    assert '来源未取到' in body and '时间未取到' in body
    assert any('来源和日期' in issue for issue in issues)
    assert report.categorize(issues) != 'fail'


@pytest.mark.parametrize('statement', ['北水净买入 45 亿', '沪港通净买入 100 亿',
                                      '深港通成交额 800 亿', '隔夜拆息 4.5%', '银行同业拆息 4.5%',
                                      '滬港通淨賣出 10 億', '南向资金持续净买入，10:08 报已达 30 亿',
                                      '南向资金昨天全天净买入，量比前一日放大四成以上',
                                      '北水增持 00700 共 200 万股'])
def test_market_reading_aliases_need_a_source_record(statement):
    renderer = prose_claims.ClaimRenderer({'market': 'hk'})
    renderer.render(statement, '判断')
    assert any('外部市场读数' in issue for issue in renderer.issues)


def test_same_clause_position_reading_is_not_an_external_market_reading():
    renderer = prose_claims.ClaimRenderer({'market': 'hk', 'holdings': {
        '03032': {'ticker': '03032', 'breakeven_pct': 30},
    }})
    for text in ('港股通标的中 03032 回本需涨 30%，我按计划等待',
                 '港股通标的中，回本需涨 30% 的 03032 先等确认',
                 '港股通标的中，03032 观察；港股通标的里回本需涨 30% 的是 03032',
                 '30% 是 03032 的回本涨幅，该票在港股通名单内',
                 '港股通标的中 30% 是 03032 的回本涨幅',
                 '03032 作为港股通标的，浮亏仍在扩大',
                 '隔夜拆息未取到,03032 现价 5.35',
                 '港股通标的 03032 今日回撤为 30%',
                 '港股通标的中 [[/ctx/holdings/03032/ticker]] 回本需涨 '
                 '[[/ctx/holdings/03032/breakeven_pct]]，我按计划等待',
                 '港股通标的中 回本需涨 [[/ctx/holdings/03032/breakeven_pct]] 的 '
                 '[[/ctx/holdings/03032/ticker]] 先等确认'):
        renderer.render(text, '判断')
        assert not renderer.issues
    renderer.render('港股通标的中 03032 回本需涨 30% 同时北水净买入 45 亿', '判断')
    assert any('外部市场读数' in issue for issue in renderer.issues)


def test_holding_reference_cannot_stand_in_for_a_market_reading():
    context = {'market': 'hk', 'full_holdings': [{'ticker': '03032', 'pct_1d': 4.2}]}
    for text in ('隔夜拆息报 [[/ctx/full_holdings/0/pct_1d]]，03032 继续观察',
                 '隔夜拆息涨 4.5% 同时 03032 继续观察',
                 '港股通标的中 03032 涨 3% 同时北水净买入 1,020 亿'):
        renderer = prose_claims.ClaimRenderer(context)
        renderer.render(text, '判断')
        assert any('外部市场读数' in issue for issue in renderer.issues)


@pytest.mark.parametrize('market', ['hk', 'us'])
def test_unmeasured_monthly_drag_cannot_be_added_to_report_or_intraday(market, tmp_path):
    context = {**STRUCTURED, 'market': market}
    numeric = 'RKLX 每月横盘衰减 11.69%。三只杠杆 ETF 每月衰减合计 16.67%。'
    qualitative = '震荡时反复重置会放大衰减。本档波动率未取到。'
    for prose in (numeric, qualitative):
        _, issues = report.prepare_report(context, BODY + prose, tmp_path)
        assert (report.categorize(issues) == 'fail') == (prose == numeric)
        renderer = prose_claims.ClaimRenderer(context)
        renderer.render(prose, '盘中判断', ticker='RKLX')
        assert (intraday_postflight.categorize(renderer.issues) == 'fail') == (prose == numeric)


def test_naked_url_and_markdown_link_do_not_count_toward_narrative_floor():
    from clawock.prose_validation import has_han_narrative

    assert not has_han_narrative('继续观察。https://example.org/绝大部分汉字来自链接')
    assert not has_han_narrative('今天没数据。[查看来源](https://example.org/带有汉字(原始链接))')
    assert not has_han_narrative('无数据')
    assert not has_han_narrative('今天没数据，是的。')
    assert has_han_narrative('等成交扩散才跟。 https://example.org/原文')
    for real_sentence in ('无数据，趋势向上', '无数据不影响判断', '无数据仍看多', '无数据但趋势向上'):
        assert has_han_narrative(real_sentence), real_sentence


@pytest.mark.parametrize('surface', ['report', 'intraday'])
def test_citation_query_is_not_an_internal_identifier(surface, tmp_path):
    url = 'https://news.google.com/rss/articles/story?oc=5&source_id=7'
    row = {'title': '同行公布订单', 'source': 'Example News', 'grade': 'soft',
           'published_at': '2026-11-30T10:30:00+08:00', 'url': url}
    context = {**STRUCTURED, 'market': 'hk', 'live_information': {'rows': [row]}}
    cite = '[[/ctx/live_information/rows/0|cite]]'

    def run(claim):
        if surface == 'report':
            return report.prepare_report(
                context, BODY.replace('▎技术面', f'{claim}\n▎技术面'), tmp_path)
        draft = f'▎我的看法\n缩量回落，等收盘确认。{claim}'
        renderer = prose_claims.ClaimRenderer(context)
        rendered = renderer.render(draft, '盘中判断')
        return rendered, renderer.issues + intraday_postflight.validate(rendered, context, draft)

    text, issues = run(cite)
    # kcn 2026-12-01: headline/source stay, the full URL does not reach the card.
    assert url not in text and '同行公布订单' in text and 'Example News' in text
    assert not issues
    _, issues = run(cite + '；计划全部 hold_and_watch，风控 driven_by=risk_rule。')
    assert any('字段名/内部标识' in finding and 'driven_by' in finding for finding in issues)
    _, issues = run('[[/ctx/plan_triggers|unsupported]]')
    assert any(prose_claims.ISSUE in finding for finding in issues)
