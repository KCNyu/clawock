"""The weekly review gets one repair turn before a rejected reply costs the week.

2026-09-13 (run 34770674373): MiniMax answered in 44s with 5,487 tokens,
`stop=end_turn`, and no `下周关注` section. The gate refused it — correctly —
and the job exited. Nothing re-runs a scheduled workflow, so 2026-W37 is simply
missing from memory/weekly/. The chain deadline had ~650s left.
"""
from __future__ import annotations

import pytest

from clawock.automation import weekly_review as weekly
from clawock.automation.output_validate import LLMOutputError, validate_sections

FILLER = '归因与数据说明。' * 150


def _review(*names):
    return '\n\n'.join(f'## {i}. {name}\n{FILLER}' for i, name in enumerate(names, 1))


FACTS = ('港股拖了后腿。', '那笔没成交，我先查下单时间。', '手里几只票可能一起跌。',
         '我想看海力士能不能止跌，再决定仓位。')
GOOD = '\n\n'.join(f'{heading}\n{fact}\n{FILLER}' for heading, fact in zip(
    weekly.WEEKLY_SECTION_HEADINGS, FACTS, strict=True))
# The 09-13 shape: a real-length review whose headings lack `下周关注` (what the
# model wrote instead was not logged — _log_rejection now records it).
NO_NEXT_WEEK = _review('本周净值', '决策兑现', '风险演变', '下周 Watchlist')


class FakeChat:
    def __init__(self, *replies, clock=None, seconds_per_call=0.0):
        self.replies = list(replies)
        self.calls = []
        self.clock = clock
        self.seconds_per_call = seconds_per_call

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if self.clock is not None:
            self.clock.now += self.seconds_per_call
        return self.replies.pop(0)


class FakeClock:
    now = 1000.0

    def __call__(self):
        return self.now


def test_prompt_demands_the_exact_headings_both_gates_look_for(tmp_path):
    from clawock.publish.artifacts import validate_weekly_review

    prompt = weekly.build_user_prompt({'week': '2026-W37'})
    for heading in weekly.WEEKLY_SECTION_HEADINGS:
        assert heading in prompt

    # A reply that follows the prompt literally passes the in-process gate and
    # the workflow's sidecar validator — the two must not disagree.
    body = GOOD
    validate_sections(body, label='weekly review',
                      required=weekly.WEEKLY_REQUIRED_SECTIONS, min_chars=1000)
    path = tmp_path / 'memory' / 'weekly' / '2026-W37.md'
    path.parent.mkdir(parents=True)
    path.write_text('---\nlayout: default\ntitle: 周复盘 · 2026-W37\n---\n\n' + body,
                    encoding='utf-8')
    validate_weekly_review(path)


def test_a_rejected_reply_gets_one_repair_turn_that_sees_its_own_reply(monkeypatch):
    fake = FakeChat(NO_NEXT_WEEK, GOOD)
    monkeypatch.setattr(weekly, 'chat', fake)
    monkeypatch.setenv('CLAWOCK_LLM_DEADLINE_SECONDS', '700')

    assert weekly.generate_review('sys', 'user') == GOOD

    assert len(fake.calls) == 2
    repair = fake.calls[1]['messages']
    assert repair[:2] == fake.calls[0]['messages']
    assert repair[2] == {'role': 'assistant', 'content': NO_NEXT_WEEK}
    assert repair[3]['role'] == 'user' and '下周关注' in repair[3]['content']


def test_a_good_first_reply_costs_exactly_one_call(monkeypatch):
    fake = FakeChat(GOOD)
    monkeypatch.setattr(weekly, 'chat', fake)

    assert weekly.generate_review('sys', 'user') == GOOD
    assert len(fake.calls) == 1


def test_a_repair_that_still_misses_is_refused_not_published(monkeypatch):
    fake = FakeChat(NO_NEXT_WEEK, NO_NEXT_WEEK)
    monkeypatch.setattr(weekly, 'chat', fake)
    monkeypatch.setenv('CLAWOCK_LLM_DEADLINE_SECONDS', '700')

    with pytest.raises(LLMOutputError, match='下周关注'):
        weekly.generate_review('sys', 'user')
    assert len(fake.calls) == 2


def test_repair_spends_only_what_is_left_of_the_one_chain_deadline(monkeypatch):
    # The workflow contract counts this job as ONE chain of 700s inside a 15 min
    # job; a repair that restarted the clock would break that arithmetic.
    clock = FakeClock()
    fake = FakeChat(NO_NEXT_WEEK, GOOD, clock=clock, seconds_per_call=250)
    monkeypatch.setattr(weekly, 'chat', fake)
    monkeypatch.setenv('CLAWOCK_LLM_DEADLINE_SECONDS', '700')

    weekly.generate_review('sys', 'user', clock=clock)

    assert fake.calls[1]['deadline_seconds'] == pytest.approx(450)


def test_no_repair_when_too_little_of_the_deadline_is_left(monkeypatch):
    clock = FakeClock()
    fake = FakeChat(NO_NEXT_WEEK, GOOD, clock=clock, seconds_per_call=650)
    monkeypatch.setattr(weekly, 'chat', fake)
    monkeypatch.setenv('CLAWOCK_LLM_DEADLINE_SECONDS', '700')

    with pytest.raises(LLMOutputError, match='下周关注'):
        weekly.generate_review('sys', 'user', clock=clock)
    assert len(fake.calls) == 1


def test_a_failed_repair_call_still_reports_the_original_rejection(monkeypatch):
    def chat(**kwargs):
        if 'deadline_seconds' in kwargs and len(kwargs['messages']) > 2:
            raise RuntimeError('all LLM providers failed: minimax[timeout]')
        return NO_NEXT_WEEK

    monkeypatch.setattr(weekly, 'chat', chat)
    monkeypatch.setenv('CLAWOCK_LLM_DEADLINE_SECONDS', '700')

    with pytest.raises(LLMOutputError, match='下周关注'):
        weekly.generate_review('sys', 'user')


def test_rejection_logs_the_headings_the_model_actually_wrote(monkeypatch, capsys):
    monkeypatch.setattr(weekly, 'chat', FakeChat(NO_NEXT_WEEK, GOOD))
    monkeypatch.setenv('CLAWOCK_LLM_DEADLINE_SECONDS', '700')

    weekly.generate_review('sys', 'user')

    assert '## 4. 下周 Watchlist' in capsys.readouterr().err


@pytest.mark.parametrize('leak', ['git_shares_diff', 'hold_and_watch', 'decision packet', 'harness'])
def test_prose_leak_gets_repaired_before_publication(monkeypatch, leak):
    bad = GOOD + '\n' + leak
    fake = FakeChat(bad, GOOD)
    monkeypatch.setattr(weekly, 'chat', fake)
    monkeypatch.setenv('CLAWOCK_LLM_DEADLINE_SECONDS', '700')
    assert weekly.generate_review('sys', 'user') == GOOD
    assert leak.split()[-1] in fake.calls[1]['messages'][-1]['content']


def test_repair_cannot_publish_an_identifier_leak(monkeypatch):
    fake = FakeChat(GOOD + '\ngit_shares_diff', GOOD + '\nhold_and_watch')
    monkeypatch.setattr(weekly, 'chat', fake)
    monkeypatch.setenv('CLAWOCK_LLM_DEADLINE_SECONDS', '700')
    with pytest.raises(LLMOutputError, match='hold_and_watch'):
        weekly.generate_review('sys', 'user')


def test_weekly_repairs_a_copied_nav_with_the_exact_bundle_field(monkeypatch):
    past = GOOD.replace(FACTS[0], '周末净值 [[/ctx/bundle_evidence/nav_change/missing]]。')
    draft = GOOD.replace(FACTS[0], '周末净值 [[/ctx/bundle_evidence/nav_change/end_usd]]。')
    fake = FakeChat(past, draft)
    monkeypatch.setattr(weekly, 'chat', fake)
    body = weekly.generate_review(
        'sys', 'user', evidence={'bundle_evidence': {'nav_change': {'end_usd': 67}}})
    assert '周末净值 67 USD' in body
    assert '本代没有该字段' in fake.calls[1]['messages'][-1]['content']


def test_short_structured_review_needs_real_text_under_each_heading(monkeypatch, tmp_path):
    from clawock.publish.artifacts import validate_weekly_review

    body = '\n\n'.join(f'{heading}\n{prose}' for heading, prose in zip(
        weekly.WEEKLY_SECTION_HEADINGS,
        ('港股拖了后腿。', '那笔没成交，我先查下单时间。', '手里几只票可能一起跌。',
         '我想看海力士能不能止跌，再决定仓位。'), strict=True))
    heading = weekly.WEEKLY_SECTION_HEADINGS[2]
    empty_risk = body.replace(f'{heading}\n手里几只票可能一起跌。', heading + '\n```\n有正文？\n```')
    fake = FakeChat(empty_risk, body)
    monkeypatch.setattr(weekly, 'chat', fake)
    assert weekly.generate_review('sys', 'user', evidence={}) == body
    assert '风险演变' in fake.calls[1]['messages'][-1]['content']
    path = tmp_path / '2026-W48.md'
    path.write_text('---\nlayout: default\ntitle: 周复盘 · 2026-W48\n---\n\n' + body)
    validate_weekly_review(path)


def test_weekly_58_char_stub_fails_generation_and_pages(monkeypatch, tmp_path):
    from clawock.publish.artifacts import validate_weekly_review
    stub = '\n\n'.join(f'{heading}\n好。' for heading in weekly.WEEKLY_SECTION_HEADINGS)
    assert len(stub) == 58
    fake = FakeChat(stub, stub)
    monkeypatch.setattr(weekly, 'chat', fake)
    with pytest.raises(LLMOutputError, match='对应事实'):
        weekly.generate_review('sys', 'user', evidence={'week': '2026-W48'})
    assert len(fake.calls) == 2
    path = tmp_path / '2026-W48.md'
    path.write_text('---\nlayout: default\ntitle: 周复盘 · 2026-W48\n---\n\n' + stub)
    with pytest.raises(AssertionError, match='missing section prose'):
        validate_weekly_review(path)


def test_weekly_generic_topic_words_do_not_satisfy_missed_fact_categories():
    from clawock.weekly_contract import weekly_sections

    text = '\n\n'.join(f'{title}\n{body}' for title, body in zip(
        weekly.WEEKLY_SECTION_HEADINGS,
        ('净值。', '无需触发。', '本周没有风险敞口。', '关注。'), strict=True))
    _, filled = weekly_sections(text)
    assert weekly.WEEKLY_SECTION_HEADINGS[0] not in filled


@pytest.mark.parametrize('gate', ['generation', 'pages'])
def test_weekly_rejects_74_char_ack_only_stub(gate, monkeypatch, tmp_path):
    from clawock.publish.artifacts import validate_weekly_review

    roots = ('bundle_evidence', 'decision_episodes', 'current_risk', 'plans')
    rendered = '\n\n'.join(f'{heading}\n今天没数据。' for heading in weekly.WEEKLY_SECTION_HEADINGS)
    assert len(rendered) == 74
    authored = '\n\n'.join(f'{heading}\n今天没数据。[[/ctx/{root}|ack]]'
                           for heading, root in zip(weekly.WEEKLY_SECTION_HEADINGS, roots, strict=True))
    if gate == 'generation':
        fake = FakeChat(authored, authored)
        monkeypatch.setattr(weekly, 'chat', fake)
        with pytest.raises(LLMOutputError, match='对应事实'):
            weekly.generate_review('sys', 'user', evidence=dict.fromkeys(roots, {}))
        assert len(fake.calls) == 2
    else:
        path = tmp_path / '2026-W48.md'
        front = '---\nlayout: default\ntitle: 周复盘 · 2026-W48\n---\n\n'
        for body in (rendered, authored, rendered.replace('今天没数据。', (
                '今天没数据。[来源](https://example.org/(x)这只是链接地址)'
                ' https://example.org/这也只是一个网址'))):
            path.write_text(front + body)
            with pytest.raises(AssertionError, match='missing section prose'):
                validate_weekly_review(path)


def test_weekly_token_menu_excludes_unrenderable_raw_fields():
    evidence = {'bundle_evidence': {'nav_change': {'change_usd': 175.74, 'basis': 'flows'}},
                'decision_episodes': [{'ticker': 'TEST', 'plan_date': '2026-12-20'}],
                'current_risk': {}, 'plans': []}
    menu = weekly.weekly_tokens(evidence)
    assert '[[/ctx/bundle_evidence/nav_change/change_usd]]' in menu
    assert 'basis' not in menu and '175.74' not in menu
    assert '[[/ctx/decision_episodes/0/plan_date]]' in menu
    for root in evidence:
        assert f'[[/ctx/{root}|ack]]' in menu


@pytest.mark.parametrize("failure", [RuntimeError("timeout"), LLMOutputError("bad numbers")])
def test_verified_digest_on_exhausted_synthesis(tmp_path, monkeypatch, failure):
    from clawock.publish.artifacts import validate_weekly_review

    points = [{'date': '2026-12-14', 'total_nav_usd': 100},
              {'date': '2026-12-18', 'total_nav_usd': 90}]
    bundle = {
        'week': '2026-W51', 'window': '2026-12-13 -> 2026-12-20',
        'bundle_evidence': {'nav_points': points, 'nav_change': weekly.week_nav_change(points),
                            'plan_days': 1, 'plan_decisions': 1, 'decision_episodes': 1},
        'decision_episodes': [{'plan_date': '2026-12-14', 'ticker': 'TEST',
                               'decision_id': 'dec-demo', 'execution': {'status': 'not_followed'}}],
        'current_risk': {'as_of': '2026-12-24', 'combined': {'vol_30d_annualized': .4, 'max_dd_30d': -.1},
                         'correlation': {'effective_bets': 2}, 'leveraged_exposure': {'combined_avg': 1.3}},
        'decision_metrics': {}, 'plans': [], 'snapshots': [], 'input_warnings': [],
    }

    def reject(*args, **kwargs):
        raise failure

    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(weekly, 'aggregate_week', lambda day: bundle)
    monkeypatch.setattr(weekly, 'generate_review', reject)
    weekly.main(['--as-of', '2026-12-20'])
    path = tmp_path / 'memory/weekly/2026-W51.md'
    validate_weekly_review(path)
    body = path.read_text()
    assert '-10 USD' in body and '未按计划执行' in body and '2026-12-24' in body
    assert body.index('**净值区间** 2026-12-14 至 2026-12-18') < body.index('**风险快照** 2026-12-24') < body.index('## 1.')
    assert '- **未按计划执行** · 2026-12-14 · TEST · dec-demo' in body
    assert '[[' not in body and str(failure) not in body
    del bundle['current_risk']['combined']['max_dd_30d']
    with pytest.raises(LLMOutputError):
        weekly.verified_digest(bundle)
