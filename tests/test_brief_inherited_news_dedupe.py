"""Preflight convergence for `inherited_from` live news in the daily deep brief.

Covers:
- HSTECH -> 03032 / 03033 / 07226 (index parent absent vs present in report)
- SPCX -> SPCH (parent present vs absent)
- SKHY -> 07709 (parent present vs absent)
- RKLB -> RKLX (parent present vs absent)
- Provenance (`affected_tickers` + `inheritance_map`), packet summary, rendering,
  and postflight markdown validation.
"""
from __future__ import annotations

import copy
import re

from clawock import prose_claims
from clawock.context import brief as brief_context
from clawock.decision import packet as packet_mod
from clawock.harness import brief_postflight, brief_preflight, brief_render


def _item(title, *, url, source='google_news', publisher='证券之星',
          published_at='2026-12-07T00:03:32+00:00', inherited_from=None):
    row = {
        'grade': 'soft',
        'source': source,
        'source_label': 'Google新闻',
        'publisher': publisher,
        'title': title,
        'published_at': published_at,
        'stale': False,
        'url': url,
        'cite': f'《{title}》（Google新闻·{publisher}，12-07 08:03 HKT 发布，上次收盘后）',
    }
    if inherited_from:
        row['inherited_from'] = inherited_from
    return row


def _full_fixture():
    hstech_rows = [
        _item('云知声(09678)正式纳入恒生科技指数成份股-证券之星',
              url='https://example.com/hstech-1'),
        _item('由30只扩容至50只，恒生科技指数成份股扩容背后的逻辑是什么？',
              url='https://example.com/hstech-2'),
    ]
    skhy_rows = [
        _item('存储芯片走强！SK海力士、三星电子涨超2%',
              url='https://example.com/skhy-1', publisher='Sohu'),
        _item('SK海力士明年停产24GB LPDDR5X内存',
              url='https://example.com/skhy-2', publisher='财经网'),
    ]
    spcx_rows = [
        _item("SpaceX's 180-Day IPO Lockup Ends Dec. 8",
              url='https://example.com/spcx-1', publisher='Yahoo财经'),
        _item('Washington Just Approved 1 Million AI Data Centers in Space',
              url='https://example.com/spcx-2', publisher='Yahoo财经'),
    ]
    rklb_rows = [
        _item('Rocket Lab Corporation (RKLB) Neutron Update',
              url='https://example.com/rklb-1', publisher='Yahoo财经'),
        _item('Rocket Lab Wins Launch Contract',
              url='https://example.com/rklb-2', publisher='Reuters'),
    ]
    own_00100 = [
        _item('MiniMax创始人闫俊杰登台分享',
              url='https://example.com/00100-1', publisher='投资界'),
    ]
    own_crcl = [
        _item('Circle Stablecoin Regulatory Update',
              url='https://example.com/crcl-1', publisher='Yahoo财经'),
    ]

    def inherit(rows, parent):
        return [{**row, 'inherited_from': parent} for row in rows]

    return {
        'hk': {
            'as_of': '12-07 08:48 HKT',
            'sources': {'google_news': {'status': 'ok'}},
            'degraded': [],
            'summary': {
                '00100': copy.deepcopy(own_00100),
                '03032': inherit(hstech_rows, 'HSTECH'),
                '03033': inherit(hstech_rows, 'HSTECH'),
                '07226': inherit(hstech_rows, 'HSTECH'),
                '07709': inherit(skhy_rows, 'SKHY'),
                'SKHY': copy.deepcopy(skhy_rows),
            },
        },
        'us': {
            'as_of': '12-07 08:48 HKT',
            'sources': {'google_news': {'status': 'ok'}},
            'degraded': [],
            'summary': {
                'CRCL': copy.deepcopy(own_crcl),
                'RKLB': copy.deepcopy(rklb_rows),
                'RKLX': inherit(rklb_rows, 'RKLB'),
                'SPCH': inherit(spcx_rows, 'SPCX'),
                'SPCX': copy.deepcopy(spcx_rows),
            },
        },
    }


def _all_titles(projected):
    titles = []
    for payload in projected.values():
        for rows in (payload.get('summary') or {}).values():
            for row in rows:
                if row.get('title'):
                    titles.append(row['title'])
    return titles


def test_converge_when_parents_are_in_report_removes_all_duplicate_titles():
    raw = _full_fixture()
    # Add HSTECH directly into summary so all four parent->child pairs have parents in report.
    raw['hk']['summary']['HSTECH'] = [
        {k: v for k, v in row.items() if k != 'inherited_from'}
        for row in raw['hk']['summary']['03032']
    ]
    covered = {'00100', 'HSTECH', '03032', '03033', '07226', 'SKHY', '07709',
               'CRCL', 'RKLB', 'RKLX', 'SPCX', 'SPCH'}

    projected = brief_preflight._brief_live_projection(raw, covered_tickers=covered)

    titles = _all_titles(projected)
    assert len(titles) == len(set(titles)) == 10

    # HSTECH -> 03032 / 03033 / 07226
    for idx in range(2):
        assert projected['hk']['summary']['HSTECH'][idx]['affected_tickers'] == [
            'HSTECH', '03032', '03033', '07226',
        ]
    for child in ('03032', '03033', '07226'):
        assert all(row == {
            'inherited_from': 'HSTECH',
            'canonical_ticker': 'HSTECH',
            'canonical_index': idx,
            'deduped': True,
        } for idx, row in enumerate(projected['hk']['summary'][child]))

    # SKHY -> 07709
    assert projected['hk']['summary']['SKHY'][0]['affected_tickers'] == ['SKHY', '07709']
    assert projected['hk']['summary']['07709'][0] == {
        'inherited_from': 'SKHY',
        'canonical_ticker': 'SKHY',
        'canonical_index': 0,
        'deduped': True,
    }

    # SPCX -> SPCH and RKLB -> RKLX
    assert projected['us']['summary']['SPCX'][0]['affected_tickers'] == ['SPCX', 'SPCH']
    assert projected['us']['summary']['SPCH'][0] == {
        'inherited_from': 'SPCX',
        'canonical_ticker': 'SPCX',
        'canonical_index': 0,
        'deduped': True,
    }
    assert projected['us']['summary']['RKLB'][0]['affected_tickers'] == ['RKLB', 'RKLX']
    assert projected['us']['summary']['RKLX'][0] == {
        'inherited_from': 'RKLB',
        'canonical_ticker': 'RKLB',
        'canonical_index': 0,
        'deduped': True,
    }

    # Provenance mapping exists for every converged child.
    hk_map = projected['hk']['inheritance_map']
    us_map = projected['us']['inheritance_map']
    assert hk_map['03033']['parent_in_report'] is True
    assert hk_map['07226']['canonical_ticker'] == 'HSTECH'
    assert hk_map['07709']['converged_count'] == 2
    assert us_map['SPCH']['items'][0]['canonical_pointer'] == '/ctx/live_information/us/summary/SPCX/0'
    assert us_map['RKLX']['items'][1]['canonical_pointer'] == '/ctx/live_information/us/summary/RKLB/1'


def test_converge_when_parents_absent_keeps_unique_sources_and_converges_siblings():
    """Matches 2026-12-07 portfolio: SPCX held; HSTECH/SKHY/RKLB not held."""
    raw = _full_fixture()
    covered = {'00100', '03032', '03033', '07226', '07709', 'CRCL', 'RKLX', 'SPCX', 'SPCH'}

    projected = brief_preflight._brief_live_projection(raw, covered_tickers=covered)

    titles = _all_titles(projected)
    assert len(titles) == len(set(titles)) == 10

    # HSTECH is not held: 03032 (1x, first) carries the full story, 03033 & 07226 converge to it.
    assert projected['hk']['summary']['03032'][0]['title'].startswith('云知声(09678)')
    assert projected['hk']['summary']['03032'][0]['inherited_from'] == 'HSTECH'
    assert projected['hk']['summary']['03032'][0]['affected_tickers'] == ['03032', '03033', '07226']
    for sibling in ('03033', '07226'):
        assert projected['hk']['summary'][sibling][0] == {
            'inherited_from': 'HSTECH',
            'canonical_ticker': '03032',
            'canonical_index': 0,
            'deduped': True,
        }

    # SKHY and RKLB are not held: sole children 07709 and RKLX keep full inherited news!
    assert projected['hk']['summary']['07709'][0]['title'].startswith('存储芯片走强')
    assert projected['hk']['summary']['07709'][0]['inherited_from'] == 'SKHY'
    assert projected['hk']['summary']['07709'][0]['affected_tickers'] == ['07709']
    assert 'SKHY' not in projected['hk']['summary']
    assert projected['hk']['inheritance_map']['SKHY'] == {
        'role': 'unheld_parent_pruned',
        'parent_in_report': False,
        'carried_by': ['07709'],
        'pruned_count': 2,
    }

    assert projected['us']['summary']['RKLX'][0]['title'].startswith('Rocket Lab Corporation')
    assert projected['us']['summary']['RKLX'][0]['inherited_from'] == 'RKLB'
    assert projected['us']['summary']['RKLX'][0]['affected_tickers'] == ['RKLX']
    assert 'RKLB' not in projected['us']['summary']
    assert projected['us']['inheritance_map']['RKLB'] == {
        'role': 'unheld_parent_pruned',
        'parent_in_report': False,
        'carried_by': ['RKLX'],
        'pruned_count': 2,
    }

    # SPCX IS held: SPCH converges onto SPCX.
    assert projected['us']['summary']['SPCX'][0]['affected_tickers'] == ['SPCX', 'SPCH']
    assert projected['us']['summary']['SPCH'][0] == {
        'inherited_from': 'SPCX',
        'canonical_ticker': 'SPCX',
        'canonical_index': 0,
        'deduped': True,
    }


def test_single_child_without_parent_retains_inherited_news_and_child_own_news_never_dropped():
    raw = _full_fixture()
    # Only 07226 (no HSTECH/03032/03033) and SPCH with its own ETF notice + an unmatched inherited item.
    raw['hk']['summary'].pop('03032')
    raw['hk']['summary'].pop('03033')
    own_spch = _item('SPCH ETF Distribution Notice', url='https://example.com/spch-own')
    unmatched = _item('SpaceX Starship Extra Story', url='https://example.com/spcx-extra',
                      inherited_from='SPCX')
    raw['us']['summary']['SPCH'] = [own_spch, raw['us']['summary']['SPCH'][0], unmatched]

    covered = {'07226', 'SPCX', 'SPCH'}
    projected = brief_preflight._brief_live_projection(raw, covered_tickers=covered)

    # 07226 is sole carrier of HSTECH news -> kept in full.
    assert projected['hk']['summary']['07226'][0]['title'].startswith('云知声(09678)')
    assert projected['hk']['summary']['07226'][0]['affected_tickers'] == ['07226']

    # SPCH keeps own news + unmatched inherited news, while matching story converges to SPCX.
    spch_rows = projected['us']['summary']['SPCH']
    assert spch_rows[0]['title'] == 'SPCH ETF Distribution Notice'
    assert spch_rows[1] == {
        'inherited_from': 'SPCX',
        'canonical_ticker': 'SPCX',
        'canonical_index': 0,
        'deduped': True,
    }
    assert spch_rows[2]['title'] == 'SpaceX Starship Extra Story'
    assert spch_rows[2]['inherited_from'] == 'SPCX'


def test_render_packet_summary_and_postflight_pass_without_duplicate_headlines(tmp_path):
    raw = _full_fixture()
    covered = ['00100', '03032', '03033', '07226', '07709', 'CRCL', 'RKLX', 'SPCX', 'SPCH']
    projected = brief_preflight._brief_live_projection(raw, covered_tickers=covered)

    # 1. Packet summary_view emits readable cross-reference strings instead of None/duplicates.
    hk_holdings = [
        {'ticker': t, 'name': t, 'shares': 100, 'current_price': 10.0,
         'cost_basis': 10.0, 'prev_close': 10.0, 'pnl_percent': 0.0,
         'current_value': 1000.0, 'total_cost': 1000.0, 'data_source': 'Tencent'}
        for t in ('00100', '03032', '03033', '07226', '07709')
    ]
    us_holdings = [
        {'ticker': t, 'name': t, 'shares': 10, 'current_price': 10.0,
         'cost_basis': 10.0, 'prev_close': 10.0, 'pnl_percent': 0.0,
         'current_value': 100.0, 'total_cost': 100.0, 'data_source': 'Finnhub'}
        for t in ('CRCL', 'RKLX', 'SPCX', 'SPCH')
    ]
    context = {
        'prose_claims_version': prose_claims.VERSION,
        'date': '2026-12-07',
        'generated_at': '2026-12-07T08:48:00+08:00',
        'fx': {'usdhkd': 7.8, 'source': 'Frankfurter', 'fetched_at': '2026-12-07T00:00:00+00:00'},
        'portfolio': {'portfolios': {
            'hk_stocks': {'holdings': hk_holdings, 'cash_hkd': 1000.0},
            'us_stocks': {'holdings': us_holdings, 'cash_usd': 100.0},
        }},
        'book_totals': {
            'hk_value_hkd': 5000.0, 'hk_cost_hkd': 5000.0, 'hk_pnl_hkd': 0.0,
            'hk_pnl_pct': 0.0, 'hk_cash_hkd': 1000.0,
            'us_value_usd': 400.0, 'us_cost_usd': 400.0, 'us_pnl_usd': 0.0,
            'us_pnl_pct': 0.0, 'us_cash_usd': 100.0,
            'total_pnl_usd': 0.0, 'total_pnl_hkd': 0.0, 'fx_used': 7.8,
        },
        'concentration': {'hk': {'hhi': 0.2, 'top2_pct': 40.0, 'total_value': 5000.0},
                          'us': {'hhi': 0.25, 'top2_pct': 50.0, 'total_value': 400.0}},
        'risk_guardrail': {'breaches': [], 'caps': {'lev_etf_stop_pct': -18.0},
                           'directive': '无硬闸触发'},
        'risk_discipline': {'summary': {}, 'rows': []},
        'breakeven_math': {'rows': []},
        'quant_signals': {'rows': {}},
        'cross_sectional_factor': {'rows': {}},
        'peer_residual': {'live': {}},
        'peer_scan': {},
        'news_evidence_graph': {'events': [], 'information_overlay': {'tickers': {}}},
        'thesis_registry': {'theses': {}},
        'open_decisions': {'decisions': []},
        'technical_setup_usage': {},
        'preposition_inputs': {},
        'preposition_policy': {},
        'live_information': projected,
        'sentiment': {'tickers': [
            {'ticker': '03032', 'news_top': []},
            {'ticker': '03033', 'news_top': []},
            {'ticker': '07226', 'news_top': []},
            {'ticker': 'SPCX', 'news_top': []},
            {'ticker': 'SPCH', 'news_top': []},
        ]},
        'issues': [],
    }
    gen_id = brief_context.compute_generation_id(context)
    pkt = packet_mod.compile_packet(context, generation_id=gen_id)
    summary = packet_mod.summary_view(pkt)
    live_by_ticker = {row['ticker']: row['live'] for row in summary['tickers']}
    assert live_by_ticker['SPCH'] == ['同 SPCX 消息']
    assert live_by_ticker['03033'] == ['同 HSTECH 消息（见 03032）']
    assert live_by_ticker['07226'] == ['同 HSTECH 消息（见 03032）']
    assert any('云知声(09678)' in cite for cite in live_by_ticker['03032'])
    assert any('存储芯片走强' in cite for cite in live_by_ticker['07709'])
    assert any('Rocket Lab Corporation' in cite for cite in live_by_ticker['RKLX'])
    assert any("SpaceX's 180-Day" in cite for cite in live_by_ticker['SPCX'])

    # 2. Tier 1 rendering: no repeated headlines, clean cross-references for children.
    judgment = {
        'context_generation_id': gen_id,
        'narrative': {
            'lede': '今日组合维持观望，等待一手公告确认。',
            'counter_thesis': '维持观望可能错过事件驱动反弹。',
            'bull': '组合中部分科技与航天标的仍具主题弹性。',
            'bear': '目前缺乏一手披露，维持谨慎观察。',
            'attacked_consensus': '仅凭软新闻做方向判断。',
            'devils_advocate': '软新闻不能代替一手披露，不构成加仓依据。',
            'risk_voice_first': 'neutral',
            'aggressive': '关注一手催化是否落地。',
            'conservative': '控制集中度与杠杆风险。',
            'neutral': '今天以观察为主。',
            'next_steps': ['开盘前核对一手披露。'],
            'macro_read': '宏观平稳。',
            'sector_read': '板块整体偏稳。',
            'calibration_read': '沿用既有纪律。',
        },
        'ticker_judgments': [
            {'ticker': t, 'fundamentals': '保持观察。', 'sentiment_read': '软消息为主。',
             'cross_market': '随板块波动。', 'verdict': 'neutral', 'confidence': 0.5,
             'assessment': '维持跟踪。', 'counterargument': '消息可能发酵。',
             'next_evidence': '等待一手公告。', 'rationale': '今日不动。',
             'falsifier': '出现一手重大公告。'}
            for t in covered
        ],
    }
    plan = {
        'date': '2026-12-07',
        'context_generation_id': gen_id,
        'decisions': [
            {'ticker': '00100', 'action': 'hold_and_watch', 'strategy_id': 'core_position',
             'driven_by': 'technical', 'confidence': 0.5, 'rationale': '今日保持观察。',
             'debate': {'frames': ['trend']}},
        ],
    }

    tier1 = brief_render.tier1_section(context, judgment)
    assert tier1.count('云知声(09678)正式纳入恒生科技指数成份股-证券之星') == 1
    assert tier1.count("SpaceX's 180-Day IPO Lockup Ends Dec. 8") == 1
    assert tier1.count('存储芯片走强！SK海力士、三星电子涨超2%') == 1
    assert tier1.count('Rocket Lab Corporation (RKLB) Neutron Update') == 1
    assert '同 HSTECH 消息（见 03032）' in tier1
    assert '同 SPCX 消息' in tier1

    # Verify ClaimRenderer resolves deduped pointers directly without issues.
    renderer = prose_claims.ClaimRenderer(context)
    assert renderer.render('[[/ctx/live_information/us/summary/SPCH/0|cite]]', '测试') == '同 SPCX 消息'
    assert renderer.render('[[/ctx/live_information/hk/summary/03033/0|cite]]', '测试') == '同 HSTECH 消息（见 03032）'
    assert not renderer.issues

    # 3. Full workspace render + postflight markdown validation pass cleanly.
    issues, body = brief_render.render_from_workspace(
        tmp_path, '2026-12-07', context=context, plan=plan, judgment=judgment,
        write=True,
    )
    assert body is not None
    assert not [i for i in issues if i.startswith(prose_claims.ISSUE)]
    md_path = tmp_path / 'memory' / '2026-12-07-pre-open.md'
    assert md_path.exists()
    post_issues = brief_postflight.validate_markdown(md_path, context=context)
    assert brief_postflight.categorize(post_issues) == 'pass', post_issues

    # Also check sentiment_section uses cross-reference without repeating headlines.
    social = brief_render.sentiment_section(context, judgment)
    assert social.count('云知声(09678)正式纳入恒生科技指数成份股-证券之星') == 1
    assert social.count("SpaceX's 180-Day IPO Lockup Ends Dec. 8") == 1
    assert '同 HSTECH 消息（见 03032）' in social
    assert '同 SPCX 消息' in social

    # Confirm no headline inside 分析师四格 appears more than once.
    tier1_block = body[body.index('### 分析师四格'):body.index('## 这本账现在什么样')]
    quoted_headlines = re.findall(r'《([^》]+)》', tier1_block)
    assert len(quoted_headlines) == len(set(quoted_headlines)) == 6
