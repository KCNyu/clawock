"""The report path after the data block stopped going through the model.

Follow-up to tests/test_report_context_path.py (the 2026-07-24 transitional fix).
That one made a misread context loud; this one makes it unreachable:

  * report_postflight assembles title + raw_wechat_block + prose itself, so the
    delivered numbers come from the context file at send time
  * the model echoes `context_id`; prose written against a superseded context is
    refused rather than silently married to fresh numbers
  * delivery is fail-closed — a rejected report ships the data block alone, and
    may be superseded exactly once by a report that validates

Every test drives real functions; nothing asserts on prompt text.
"""

from __future__ import annotations

import importlib
import sys
import json
from datetime import date
from pathlib import Path

from clawock.prose_validation import Advisory

import pytest


ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / 'src' / 'clawock' / 'harness'

FRESH_BLOCK = ('🇺🇸 美股盯盘 | 07/23 16:00 ET\n\n'
               '📊 市值 $2,508 | 浮盈 $-1,993\n\n'
               '| 代码  |    股 |\n|:------|------:|\n| CRCL  |     2 |')
STALE_BLOCK = '🇺🇸 美股盯盘 | 07/22 16:02 ET\n\n📊 市值 $2,495 | 浮盈 $-2,007'
PROSE = ('▎情绪面\nCRCL 今日 -5.5%，稳定币板块只有它在跌。\n\n'
         '▎技术面\n跌破 $65，下一支撑 $60。\n\n'
         '▎操作建议\nSPCH 减仓至 1/3。\n')



def _carries(block, body):
    """The report body carries the context's data: every table row byte for
    byte (the card regroups the rest of the block, chat_card.render_report)."""
    rows = [line for line in block.splitlines() if line.strip().startswith('|')]
    return bool(rows) and all(row in body.splitlines() for row in rows)

def _load(name):
    return importlib.import_module(f'clawock.harness.{name}')


@pytest.fixture(autouse=True)
def _ledger(isolated_workflow_ledger, isolated_watchdog_log):
    """Every test here drives a real postflight, which records a workflow stage,
    and one drives the watchdog, which appends a log line. Without this they
    write into the checkout (#816)."""


@pytest.fixture
def pf():
    return _load('report_postflight')


@pytest.fixture
def pre():
    return _load('report_preflight')


def _ctx(**over):
    ctx = {
        'status': 'ok', 'market': 'us', 'phase': 'close', 'date': '2026-07-24',
        'title': '🌙 美股收盘日报｜2026-07-24',
        'raw_wechat_block': FRESH_BLOCK,
        'account_summary': {
            'currency': 'USD', 'market_value': 2508, 'total_pnl': -1993,
        },
        'commit_msg': 'portfolio: 美股收盘价格更新',
        'signal_count': {'watch': 1, 'stop': 4, 'trim': 0},
        'anomalies': [{'ticker': 'CRCL', 'move_pct': -5.5, 'reason': '跳空/异动'}],
        'index_direction': None, 'peer_scan': {},
        'needs_risk_section': False,
        'context_id': 'abc123def456',
    }
    ctx.update(over)
    return ctx


# ── assembly: the numbers can no longer come from the model ─────────────────

def test_assembled_message_uses_the_context_block_not_the_model_text(pf):
    """The incident in one assertion: even if the model's prose quotes 07/22
    numbers, what ships is the context's 07/23 block."""
    msg = pf.assemble_message(_ctx(), f'{STALE_BLOCK}\n\n{PROSE}')

    assert msg.startswith('**🌙 美股收盘日报 · 07/24**')
    assert _carries(FRESH_BLOCK, msg)
    assert msg.index('| CRCL') < msg.index('**情绪面**')


def test_the_block_is_harness_owned_and_never_verbatim_checked(pf):
    """The model no longer copies the block, so asserting it copied correctly
    would just be the harness checking its own string concatenation. #1279
    removed the verbatim rules with the legacy input shape they belonged to."""
    ctx = _ctx()
    assembled = pf.assemble_message(ctx, PROSE)

    assert pf.validate(assembled, ctx, PROSE) == []
    assert not hasattr(pf, 'check_raw_tables_verbatim')


def test_prose_mode_still_judges_what_the_model_actually_wrote(pf):
    ctx = _ctx(needs_risk_section=True)
    thin = '▎情绪面\n数据待获取\n'
    issues = pf.validate(pf.assemble_message(ctx, thin), ctx, thin)

    assert any('缺段标记 "▎技术面"' in i for i in issues)
    assert any('▎风险提示' in i for i in issues)
    assert any('敷衍词' in i for i in issues)
    assert pf.categorize(issues) == 'fail'


def test_content_rules_run_on_prose_not_the_prepended_block(pf):
    """2026-07-24 review, blocking #1: the assembled body starts with the data
    table, which contains the anomaly ticker (CRCL) and could contain
    section-looking tokens. A prose that mentions NO mover must still fail —
    validating the body would let the table answer for the model."""
    ctx = _ctx()  # anomalies = [CRCL]
    prose = ('▎情绪面\n大盘今天很平静，没什么可说的。\n\n'
             '▎技术面\n指数横盘。\n\n▎操作建议\n继续持有。\n')
    assert 'CRCL' not in prose
    assembled = pf.assemble_message(ctx, prose)
    assert 'CRCL' in assembled  # the table carries it

    issues = pf.validate(assembled, ctx, prose)
    assert any('异动归因漏写' in i and 'CRCL' in i for i in issues)
    # and the bug: validating the assembled body would MISS it
    assert not any('异动票' in i for i in pf.validate(assembled, ctx, assembled))


def test_a_field_name_in_the_prose_escalates_like_it_does_on_the_card(pf):
    """#2146: the Mode 6 prose gate stopped at the eight-word pipeline list.
    2026-09-29 HK open/mid/close each shipped 「全部是 hold_and_watch」 with
    status pass, and the SKILL's attribution slot invited 「/ sec_filing」. The
    same sentence on the intraday card raises a validation warning."""
    ctx = _ctx()
    leaky = ('▎情绪面\nCRCL -5.5% ← 增发公告（35 分钟前 / sec_filing）。\n\n'
             '▎技术面\n跌破 $65，下一支撑 $60。\n\n'
             '▎操作建议\n今天计划全部是 hold_and_watch，SPCH 减仓至 1/3。\n')
    issues = pf.validate(pf.assemble_message(ctx, leaky), ctx, leaky)

    leaks = [i for i in issues if '字段名' in i]
    assert len(leaks) == 1 and 'sec_filing' in leaks[0] and 'hold_and_watch' in leaks[0]
    assert pf.categorize(issues) == 'warn', 'escalating, so the banner names it'

    clean = leaky.replace('sec_filing', 'SEC 文件').replace('hold_and_watch', '持有观察')
    assert pf.validate(pf.assemble_message(ctx, clean), ctx, clean) == []
    # The harness-owned block is never judged for it: only the model's words are.
    block_ctx = _ctx(raw_wechat_block=FRESH_BLOCK + '\nsemantic_unchanged')
    assert pf.validate(pf.assemble_message(block_ctx, PROSE), block_ctx, PROSE) == []


def test_length_is_measured_on_the_assembled_message(pf):
    """The ceiling has always meant the delivered message. Measuring prose alone
    would silently loosen it by the length of the harness-owned block."""
    soft = pf.CHAR_LIMITS['soft']
    ctx = _ctx()
    # prose sized to sit just UNDER the ceiling on its own, so the only way to
    # trip the rule is to count the block the harness prepends
    prose = PROSE + '填' * (soft - 10 - len(PROSE))
    assembled = pf.assemble_message(ctx, prose)
    assert len(prose) < soft < len(assembled)

    assert [i for i in pf.validate(prose, ctx, prose)
            if '报告长度' in i] == []
    assert [i for i in pf.validate(assembled, ctx, prose)
            if '报告长度' in i] == [f'报告长度 {len(assembled)} 字 > {soft} 软上限 (warn)']


# ── generation binding ─────────────────────────────────────────────────────

def test_context_id_is_per_generation(pre):
    """The id pins prose to THIS preflight output. Two runs differ (raw_wechat_block
    carries the fetch minute, and generated_at differs), and any change to the data
    the model reasons about also differs — so a mismatch always means "prose was
    written against a superseded context", which is what postflight rejects."""
    base = {k: v for k, v in _ctx().items() if k != 'context_id'}
    run_a = pre.compute_context_id({**base, 'generated_at': '2026-07-24T04:00:33'})
    run_b = pre.compute_context_id({**base, 'generated_at': '2026-07-24T04:06:11'})
    moved = pre.compute_context_id({**base, 'raw_wechat_block': STALE_BLOCK,
                                    'generated_at': '2026-07-24T04:00:33'})

    assert run_a != run_b            # a re-run is a new generation
    assert run_a != moved            # changed data is a new generation
    # deterministic: same dict in, same id out (no dict-ordering / float wobble)
    assert run_a == pre.compute_context_id({**base, 'generated_at': '2026-07-24T04:00:33'})


def test_peer_scan_is_trimmed_at_the_source_not_in_a_second_view(pre):
    """peer_scan bulk is what provoked `| tail -80` on 2026-07-24. It is cut in
    the context itself so stdout and the file stay the same JSON — an abridged
    print of a fat file would be one more thing to drift."""
    peers = {'RKLX': {
        'theme': 'RKLB 2x leveraged', 'self_pct_1d': 0.51,
        'divergence_signal': 'MU +3.2% vs self +0.1%',
        'listed_peers': [{'ticker': f'P{i}', 'name': 'x' * 40, 'rel': 'y' * 40,
                          'pct_1d': i, 'pct_5d': i} for i in range(9)],
        'auto_peers': [{'ticker': f'A{i}', 'name': 'auto',
                        'label': '同行业·自动', 'pct_1d': i, 'pct_5d': i}
                       for i in range(7)],
        'private_peers': ['a' * 50] * 6,
        'key_news_keywords': ['k' * 20] * 8,
    }}
    trimmed = pre.trim_peer_scan(peers)

    # the fields a 4-6 line briefing actually cites survive
    assert trimmed['RKLX']['divergence_signal'] == 'MU +3.2% vs self +0.1%'
    assert trimmed['RKLX']['theme'] == 'RKLB 2x leveraged'
    lines = trimmed['RKLX']['listed_peers']
    assert len(lines) == 5 and lines[0].startswith('P0 ')
    assert '+0.00% (5d +0.00%)' in lines[0]        # both moves stay quotable
    auto_lines = trimmed['RKLX']['auto_peers']
    assert len(auto_lines) == 3
    assert auto_lines[0].startswith('同行业·自动｜A0 auto ')
    # the long tail does not
    assert 'private_peers' not in trimmed['RKLX']
    assert all(isinstance(ln, str) for ln in lines)  # flat: 1 line per peer, not 6
    assert len(json.dumps(trimmed, ensure_ascii=False)) < len(json.dumps(peers, ensure_ascii=False)) / 4


def test_peer_line_survives_a_missing_move(pre):
    """peer feeds drop pct_5d often enough that a format crash here would take
    the whole report down for a cosmetic field."""
    assert pre._peer_line({'ticker': 'MU', 'name': '美光', 'pct_1d': 3.2}) == \
        'MU 美光 +3.20% (5d n/a)'
    assert pre._peer_line({'ticker': 'MU'}) == 'MU n/a (5d n/a)'


# ── fail-closed delivery + the single upgrade ──────────────────────────────

@pytest.fixture
def sent(pf, tmp_path, monkeypatch):
    """Capture what deliver_wechat would publish, without any network."""
    box = {}
    monkeypatch.setattr(pf, 'TMP', tmp_path)
    monkeypatch.setattr(pf, 'resolve_wechat_target', lambda m: ('weixin', 'kcn', 'a'))
    monkeypatch.setattr(pf, 'cosend_telegram', lambda *a, **k: (True, 'ok'))

    def _send(channel, to, account, message, dry_run):
        box.setdefault('messages', []).append(message)
        return True, 'sent'

    monkeypatch.setattr(pf, 'send_wechat', _send)
    box['tmp'] = tmp_path
    return box


def test_failed_report_delivers_the_data_block_without_the_rejected_prose(pf, sent):
    ctx = _ctx()
    pf.deliver_wechat('us', 'close', '2026-07-24',
                      '🔴 Validation FAILED (1 issues), 仅发布数据块:\n- x\n\n',
                      pf.assemble_message(ctx, ''), delivery_state='failed')

    body = sent['messages'][0]
    assert _carries(FRESH_BLOCK, body)
    assert 'Validation' not in body and '我的看法' in body
    assert '▎情绪面' not in body
    marker = json.loads((sent['tmp'] / 'report-sent-us-close-2026-07-24.json').read_text())
    assert marker['delivery_state'] == 'failed'


def test_upgrade_is_claimed_exactly_once(pf, sent):
    assert pf.claim_upgrade('us', 'close', '2026-07-24') is True
    assert pf.claim_upgrade('us', 'close', '2026-07-24') is False
    assert pf.claim_upgrade('us', 'close', '2026-07-24') is False


# ── the failure surface --text-file introduces ─────────────────────────────

def test_stale_prose_file_is_refused_because_context_id_cannot_see_it(pf, tmp_path):
    """The model passes the CURRENT context_id on the command line while the file
    still holds the previous slot's prose — generation binding is blind to this,
    so the file's own mtime has to be the gate (PR #22's intraday lesson)."""
    import os
    stale = tmp_path / 'report-prose-us-close.md'
    stale.write_text(PROSE)
    old = datetime_minus_minutes(pf.PROSE_MAX_AGE_MIN + 5)
    os.utime(stale, (old, old))

    text, err = pf.read_prose_text('us', 'close', str(stale))
    assert text == '' and '分钟未更新' in err

    fresh = tmp_path / 'fresh.md'
    fresh.write_text(PROSE)
    assert pf.read_prose_text('us', 'close', str(fresh)) == (PROSE, None)


def datetime_minus_minutes(minutes):
    import time
    return time.time() - minutes * 60


@pytest.mark.usefixtures("historical_publication_replay")
def test_a_terse_but_valid_prose_under_50_chars_is_not_broken_pipe_rejected(run_main, sent):
    """2026-07-24 review: the 50-字 floor is a legacy full-report broken-pipe guard.
    A valid three-section prose can sit under it; read_prose_text already rejects
    empty/missing/stale files, so the floor must not apply to prose."""
    terse = '▎情绪面\n跌\n▎技术面\n弱\n▎操作建议\n等\n'
    assert len(terse.strip()) < 50
    rc, out = run_main(terse, context_id='abc123def456',
                       ctx=_ctx(anomalies=[]))  # no mover to require

    assert out['status'] == 'pass' and rc == 0
    assert sent['messages'][0].startswith('**🌙 美股收盘日报')


@pytest.mark.parametrize('setup, marker', [
    ('missing', '不存在'),
    ('empty', '空输入'),
])
def test_broken_input_is_classified_apart_from_a_bad_report(pf, tmp_path, setup, marker):
    path = tmp_path / 'report-prose-us-close.md'
    if setup == 'empty':
        path.write_text('   \n')
    text, err = pf.read_prose_text('us', 'close', str(path))
    assert text == '' and marker in err


@pytest.fixture
def run_main(pf, sent, monkeypatch, tmp_path):
    """Drive the real main(). Helper-only tests would not have caught the
    2026-07-24 bug — the defect was in how main() sequenced send vs commit."""
    monkeypatch.setattr(pf.trading_calendar, 'phase_session', lambda m, p: 'x')
    monkeypatch.setattr(pf.trading_calendar, 'hkt_today', lambda: date(2026, 7, 24))
    monkeypatch.setattr(pf.trading_calendar, 'closed_reason', lambda m, session=None: None)
    def run(prose, *, context_id, ctx=None, age_minutes=0, real_commit=False, body=None):
        (tmp_path / f'report-context-us-close-{pf.trading_calendar.hkt_today()}.json'
         ).write_text(json.dumps(ctx or _ctx(), ensure_ascii=False))
        body = body or tmp_path / 'body.md'
        body.write_text(prose)
        if age_minutes:
            import os
            old = datetime_minus_minutes(age_minutes)
            os.utime(body, (old, old))
        argv = ['report_postflight.py', '--market', 'us', '--phase', 'close',
                '--text-file', str(body), '--context-id', context_id]
        monkeypatch.setattr(sys, 'argv', argv)
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with monkeypatch.context() as patch, redirect_stdout(buf):
            if not real_commit:
                patch.setattr(pf, 'maybe_commit', lambda status, msg: (True, f'commit({status})'))
            rc = pf.main()
        return rc, json.loads(buf.getvalue())

    return run


@pytest.mark.usefixtures("historical_publication_replay")
def test_incident_replay_stale_prose_is_refused_not_married_to_fresh_numbers(
    run_main, sent
):
    """2026-07-24 exactly: the model wrote against a context that has since been
    replaced. The old code published it; the new code must refuse to assemble and
    ship the data block alone."""
    rc, out = run_main(f'{STALE_BLOCK}\n\n{PROSE}', context_id='OLDGENERATION')

    assert rc == 2 and out['status'] == 'fail'
    assert any('context_id 不匹配' in i for i in out['issues'])
    assert out['commit_ok'] is True
    assert out['data_plane_status'] == 'published'
    assert out['narrative_status'] == 'failed'
    body = sent['messages'][0]
    assert 'Validation' not in body and '未能提供可靠判断' in body
    assert _carries(FRESH_BLOCK, body) and '情绪面' not in body and not _carries(STALE_BLOCK, body)


@pytest.mark.usefixtures("historical_publication_replay")
def test_happy_path_assembles_commits_and_records_delivered(pf, run_main, sent, monkeypatch):
    monkeypatch.setattr(pf, 'run_usage_append', lambda message, **_: message)
    rc, out = run_main(PROSE, context_id='abc123def456')

    assert rc == 0 and out['status'] == 'pass' and out['mode'] == 'prose'
    assert out['commit_ok'] is True
    body = sent['messages'][0]
    assert body == pf.assemble_message(_ctx(), PROSE)
    table = FRESH_BLOCK.split('\n\n')[-1]
    sections = ('| 市值', table, '**情绪面**', '**技术面**', '**操作建议**')
    positions = [body.index(section) for section in sections]
    assert positions == sorted(positions)



@pytest.mark.parametrize('published', [True, False])
@pytest.mark.usefixtures("historical_publication_replay")
def test_live_report_publishes_before_sending(pf, run_main, sent, monkeypatch, published):
    monkeypatch.setattr(pf, 'data_plane_only', lambda: True)
    monkeypatch.setattr(pf, 'dashboard_publication_state', lambda _: 'published')

    def rebuild():
        assert not sent.get('messages')
        return published, 'dashboard publication attempt'

    monkeypatch.setattr(pf, 'rebuild_dashboard', rebuild)
    rc, result = run_main(PROSE, context_id='abc123def456', real_commit=True)

    assert rc == (0 if published else 2)
    assert result['commit_ok'] is published
    assert bool(sent.get('messages')) is published

@pytest.mark.parametrize('wechat_ok', [True, False])
@pytest.mark.usefixtures("historical_publication_replay")
def test_delivered_report_keeps_local_commit_and_original_push_error(
    pf, run_main, sent, monkeypatch, tmp_path, wechat_ok,
):
    from clawock.harness import _harness_common as common

    monkeypatch.setattr(common, 'WS', tmp_path)
    monkeypatch.setattr(pf, 'WS', tmp_path)
    monkeypatch.setattr(pf, 'rebuild_dashboard', lambda: (True, 'ok'))
    monkeypatch.setattr(pf, 'dashboard_publication_state', lambda _: 'published')
    monkeypatch.setattr(pf, '_git', lambda *a: (True, 'ok'))
    monkeypatch.setattr(pf, 'snapshot_date_for_now', lambda: None)
    monkeypatch.setattr(pf, 'send_wechat', lambda *a, **k: (wechat_ok, 'transport result'))
    script = tmp_path / 'ops' / 'publish' / 'safe_push.sh'
    script.parent.mkdir(parents=True)
    script.write_text(
        "echo 'remote: ruleset refused first push' >&2\n"
        "printf '%1200s\\n' 'retry diagnostic'\n"
        "echo 'error: failed to push some refs' >&2\n"
        "exit 1\n",
    )
    stages = []
    monkeypatch.setattr(pf.workflow_outcomes, 'record_stage', lambda *a, **k:
                        stages.append((a, k)))

    rc, out = run_main(PROSE, context_id='abc123def456', real_commit=True)
    assert rc == 2 and out['status'] == 'pass'
    assert out['telegram_sent'] is True and out['wechat_sent'] is wechat_ok
    assert out['data_plane_status'] == 'committed_local' and out['commit_ok'] is False
    log, = (tmp_path / 'memory' / '.tmp').glob('report-push-*.log')
    assert str(log.relative_to(tmp_path)) in out['commit_msg']
    assert log.read_bytes().splitlines()[0] == b'remote: ruleset refused first push'
    assert log.read_bytes().splitlines()[-1] == b'error: failed to push some refs'
    assert log.stat().st_mode & 0o777 == 0o600
    assert stages[-1][0][1:] == ('postflight', 'warning')
    assert stages[-1][1]['reason'] == out['commit_msg']


@pytest.mark.usefixtures("historical_publication_replay")
def test_report_advisories_are_logged_without_preceding_the_card(pf, run_main, sent, monkeypatch):
    monkeypatch.setattr(pf, 'validate', lambda *_: [Advisory('model diagnostic')])
    rc, out = run_main(PROSE, context_id='abc123def456')

    assert rc == 0 and out['status'] == 'warn' and out['narrative_status'] == 'success'
    assert 'model diagnostic (advisory)' in out['issues']
    assert sent['messages'][0].startswith('**')
    assert 'model diagnostic' not in sent['messages'][0] and not out['wechat_prefix']


def test_nothing_new_to_commit_is_current_even_with_other_dirt_in_the_checkout(pf, monkeypatch, tmp_path):
    """git says "no changes added to commit", not "nothing to commit", when
    anything else in the checkout is dirty, which on the live host is always.
    The text match read that as a failed commit; the index is asked instead."""
    import subprocess

    reject = []

    def git(*args):
        if args[0] == 'commit' and reject:
            return False, 'hook rejected'
        p = subprocess.run(['git', '-C', str(tmp_path), *args], text=True, capture_output=True)
        return p.returncode == 0, p.stdout + p.stderr
    for setup in (('init',), ('config', 'user.name', 'test'),
                  ('config', 'user.email', 'test@example.invalid'),
                  ('config', 'core.hooksPath', '/dev/null')):
        assert git(*setup)[0]
    for name in ['portfolio.json', 'logs/dashboard_build_status.json', 'other.json']:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text('{"generation": 1}')
    assert git('add', '.')[0] and git('commit', '-m', 'seed')[0]
    monkeypatch.setattr(pf, '_git', git)
    monkeypatch.setattr(pf, 'WS', tmp_path)
    monkeypatch.setattr(pf, 'rebuild_dashboard', lambda: (True, 'ok'))
    monkeypatch.setattr(pf, 'dashboard_publication_state', lambda _: 'current')
    monkeypatch.setattr(pf, 'snapshot_date_for_now', lambda: None)
    monkeypatch.setattr(pf, 'push_with_rebase_retry',
                        lambda: pytest.fail('nothing was committed, nothing to push'))

    (tmp_path / 'other.json').write_text('{"generation": 2}')
    ok, message = pf.maybe_commit('pass', 'portfolio: refresh')
    assert ok is True and pf.classify_data_plane(ok, message) == 'current'

    # A rejected commit with the files still staged is not "current".
    (tmp_path / 'portfolio.json').write_text('{"generation": 2}')
    reject.append(True)
    ok, message = pf.maybe_commit('pass', 'portfolio: refresh')
    assert ok is False and pf.classify_data_plane(ok, message) == 'failed'


def test_failed_narrative_still_commits_the_money_file_and_nothing_ignored(pf, monkeypatch):
    """A rejected narrative must not cost the deterministic half of the run.

    It used to stage the dashboard outputs alongside `portfolio.json`. Since #314
    those are gitignored, and `git add` on an ignored path FAILS — which would
    have aborted this commit and taken the money file with it. The rebuild still
    happens; only the staging is gone.
    """
    calls = []
    monkeypatch.setattr(pf, 'rebuild_dashboard', lambda: (True, 'ok'))
    monkeypatch.setattr(pf, 'snapshot_date_for_now', lambda: None)
    monkeypatch.setattr(pf, 'push_with_rebase_retry', lambda **_: (True, 'ok'))

    def fake_git(*args):
        calls.append(args)
        return True, 'ok'

    monkeypatch.setattr(pf, '_git', fake_git)

    ok, message = pf.maybe_commit('fail', 'portfolio: refresh')

    assert ok is True and message == 'committed + pushed'
    assert calls[0] == (
        'add', 'portfolio.json', 'logs/dashboard_build_status.json',
    )
    assert calls[1] == (
        'commit', '-m', 'portfolio: refresh (data only; prose rejected)', '--',
        'portfolio.json', 'logs/dashboard_build_status.json',
    )


@pytest.mark.usefixtures("historical_publication_replay")
def test_a_failed_slot_can_be_superseded_once_then_locks(run_main, sent, pf, monkeypatch):
    """Fail-closed is only acceptable if the corrected report can still land."""
    job = '美股收盘报告'
    slot = pf.workflow_outcomes.slot_for_job(job)
    pf.workflow_outcomes.record_stage(job, 'preflight', 'success', slot=slot)
    bad = '▎情绪面\n' + '数据待获取，等待数据回补后再补充解读。' * 3 + '\n'
    rc1, out1 = run_main(bad, context_id='abc123def456')
    # banner names the offending phrase; the BODY must stop at the data block
    assert out1['status'] == 'fail'
    assert FRESH_BLOCK.strip().splitlines()[-1] in sent['messages'][0]

    def during_upgrade_commit(*_):
        [record] = pf.workflow_outcomes.load_ledger()['records']
        stages = record['stages']
        assert stages['llm']['status'] == 'success'
        assert stages['postflight']['status'] == 'pending'
        assert stages['postflight']['delivered'] == 'full report'
        assert stages['primary_delivery']['deterministic_fallback'] is False
        pf.workflow_outcomes.record_stage(job, 'postflight', 'warning', slot=slot,
                                         delivered='data-block only (prose rejected)')
        return True, 'committed + pushed'

    monkeypatch.setattr(pf, 'maybe_commit', during_upgrade_commit)
    rc2, out2 = run_main(PROSE, context_id='abc123def456', real_commit=True)
    [record] = pf.workflow_outcomes.load_ledger()['records']
    assert record['stages']['postflight']['status'] == 'success'
    assert record['stages']['postflight']['delivered'] == 'full report'
    assert record['final_product']['status'] == 'success'
    assert out2['status'] == 'pass' and out2['wechat_sent'] is True
    assert len(sent['messages']) == 2 and '**情绪面**' in sent['messages'][1]

    # a third run must NOT send again — one upgrade, then the lock holds
    rc3, out3 = run_main(PROSE, context_id='abc123def456')
    assert out3['status'] == 'pass' and len(sent['messages']) == 2


def test_main_refuses_to_publish_a_stale_prose_file(run_main, sent, pf, tmp_path):
    """A helper-only test does not guard main(): with read_prose_text returning an
    error but main() ignoring it, everything else still passes. Drive the whole
    entry point and assert NOTHING was sent."""
    rc, out = run_main(PROSE, context_id='abc123def456',
                       age_minutes=pf.PROSE_MAX_AGE_MIN + 5)

    assert rc == 2 and out['status'] == 'input_error'
    assert out['wechat_sent'] is False and out['commit_ok'] is False


@pytest.mark.parametrize('ctx, why', [
    ({'status': 'preflight_failed', 'market': 'us', 'phase': 'close',
      'error': 'analyze_us_stocks.py rc=1'}, 'preflight_failed sentinel'),
    ({'status': 'ok', 'market': 'us', 'phase': 'close', 'title': 't',
      'commit_msg': 'm', 'context_id': 'abc123def456', 'raw_wechat_block': ''},
     'ok status but empty data block'),
])
def test_main_rejects_an_unusable_context_without_sending_or_crashing(
    run_main, sent, ctx, why
):
    """2026-07-24 review, blocking #2: preflight writes a blockless sentinel on a
    fetch failure. Assembling against it sent a banner-only message and then
    crashed on ctx['commit_msg']. It must be rejected before any send/commit."""
    rc, out = run_main(PROSE, context_id='abc123def456', ctx=ctx)

    assert rc == 2, why
    assert out['status'] == 'preflight_error'
    assert out['wechat_sent'] is False and out['commit_ok'] is False
    assert 'messages' not in sent  # nothing delivered


# ── watchdog must not mistake prose mode for a dead run ────────────────────

@pytest.fixture
def wd():
    return _load('report_watchdog')


def _marker(**over):
    m = {'ts': 1_000_000, 'sent_ok': True, 'tg_ok': True,
         'first_line': '🌙 美股收盘日报｜2026-07-24', 'context_id': 'abc123def456'}
    m.update(over)
    return m


def _delivered(wd, *args, **kwargs):
    """slot_delivered returns (verdict, judge); these tests assert the verdict."""
    return wd.slot_delivered(*args, **kwargs)[0]


def test_watchdog_accepts_a_prose_slot_by_context_id(wd):
    """Prose bodies start with the TITLE, so the old first-line compare would call
    a healthy run a mismatch and mirror a duplicate to Telegram."""
    assert _delivered(wd, _marker(), 'abc123def456',
                             '🇺🇸 美股盯盘 | 07/23 16:00 ET', 1_000_100) is True


def test_watchdog_still_backstops_a_different_generation(wd):
    assert _delivered(wd, _marker(context_id='OTHERGEN'), 'abc123def456',
                             '🇺🇸 美股盯盘 | 07/23 16:00 ET', 1_000_100) is False


def test_watchdog_context_id_match_ignores_the_age_window(wd):
    """2026-07-24 review, non-blocking: both ids are per market+phase+date, so an
    exact match is proof of THIS slot regardless of marker age. A delayed watchdog
    must not re-mirror a confirmed delivery just because the marker is >2h old."""
    old = 1_000_000 + wd.MARKER_FRESH_MS + 1
    assert _delivered(wd, _marker(), 'abc123def456', 'x', old) is True


def test_watchdog_falls_back_to_first_line_for_legacy_markers(wd):
    legacy = _marker(first_line='🇺🇸 美股盯盘 | 07/23 16:00 ET')
    legacy.pop('context_id')
    assert _delivered(wd, legacy, None, '🇺🇸 美股盯盘 | 07/23 16:00 ET', 1_000_100) is True
    assert _delivered(wd, legacy, None, '🇺🇸 美股盯盘 | 07/22 16:02 ET', 1_000_100) is False
    # freshness still gates the FUZZY legacy path — an old first-line match could
    # belong to an earlier day
    old = 1_000_000 + wd.MARKER_FRESH_MS
    assert _delivered(wd, legacy, None, '🇺🇸 美股盯盘 | 07/23 16:00 ET', old) is False


def test_watchdog_ignores_an_undelivered_marker(wd):
    assert _delivered(wd, _marker(tg_ok=False), 'abc123def456', 'x', 1_000_100) is False
    assert _delivered(wd, None, 'abc123def456', 'x', 1_000_100) is False


# ── watchdog must not duplicate a healthy prose run ────────────────────────
# (uses the `wd` fixture defined above)

def test_watchdog_identifies_the_slot_by_context_id_not_first_line(wd):
    """Prose-mode bodies start with the TITLE, so the old first-line compare
    reports a false mismatch on every healthy run — and a 'mismatch' makes the
    watchdog mirror a duplicate to Telegram."""
    now = 1_700_000_000_000
    marker = {'ts': now - 60_000, 'tg_ok': True, 'context_id': 'abc123def456',
              'first_line': '🌙 美股收盘日报｜2026-07-24'}

    assert _delivered(wd, marker, 'abc123def456', FRESH_BLOCK.splitlines()[0], now)
    # a marker from a different generation is NOT this slot's
    assert not _delivered(wd, marker, 'NEWGENERATION', FRESH_BLOCK.splitlines()[0], now)


def test_watchdog_falls_back_to_the_legacy_first_line_when_no_context_id(wd):
    now = 1_700_000_000_000
    first = FRESH_BLOCK.splitlines()[0]
    legacy = {'ts': now - 60_000, 'tg_ok': True, 'first_line': first}

    assert _delivered(wd, legacy, None, first, now)
    assert not _delivered(wd, {**legacy, 'first_line': 'something else'}, None, first, now)
    assert not _delivered(wd, {**legacy, 'tg_ok': False}, None, first, now)
    assert not _delivered(wd, {**legacy, 'ts': 0}, None, first, now)


@pytest.fixture
def wd_main(wd, tmp_path, monkeypatch):
    """Drive report_watchdog.main() with the run/session lookups mocked out, so the
    reordered generation gate (transcript extracted BEFORE block_present) is under
    test — codex flagged it as covered only at the slot_delivered() helper level."""
    tmp = tmp_path / '.tmp'
    tmp.mkdir()
    monkeypatch.setattr(wd, 'WS', tmp_path)
    (tmp_path / 'memory').mkdir(exist_ok=True)
    monkeypatch.setattr(wd, 'WS', tmp_path, raising=True)
    # WS/memory/.tmp is where main() reads ctx + marker and writes the dedupe flag
    (tmp_path / 'memory' / '.tmp').mkdir(parents=True, exist_ok=True)

    sent = {}
    monkeypatch.setattr(wd, 'find_job_id', lambda name: 'jid')
    monkeypatch.setattr(wd, 'today_runs',
                        lambda jid: [{'runAtMs': 1, 'sessionId': 'sess', 'summary': SUMMARY[0]}])
    monkeypatch.setattr(wd, 'transcript_loop_score', lambda s: (0, {}))
    def _tg(target, msg, dry):
        sent.setdefault('msgs', []).append(msg)
        return True, 'sent'
    monkeypatch.setattr(wd, 'send_telegram', _tg)
    monkeypatch.setattr(wd, 'last_report_text', lambda s, first: TRANSCRIPT[0])

    ctx = _ctx()
    (tmp_path / 'memory' / '.tmp' / 'report-context-us-close-'
     f'{__import__("datetime").datetime.now(wd.HKT):%Y-%m-%d}.json'
     ).write_text(json.dumps(ctx, ensure_ascii=False))

    def run(*, summary, transcript):
        SUMMARY[0], TRANSCRIPT[0] = summary, transcript
        monkeypatch.setattr(sys, 'argv',
                            ['report_watchdog.py', '--market', 'us', '--phase', 'close',
                             '--job-name', '美股收盘报告'])
        wd.main()
        return sent

    return run


SUMMARY = ['']
TRANSCRIPT = [None]
FRESH_FIRST = FRESH_BLOCK.splitlines()[0]


def test_watchdog_mirrors_the_real_report_when_summary_truncated_it(wd_main):
    """Summary lacks the data block but the transcript holds the real report. The
    old gate (block_present = raw in summary) would fire the deterministic
    data-block fallback and drop the full report; the fix must mirror the real one."""
    real = f'{FRESH_BLOCK}\n\n▎情绪面\n完整报告正文……\n'
    sent = wd_main(summary='（summary truncated, no block）', transcript=real)

    assert sent['msgs'], 'watchdog sent nothing'
    body = sent['msgs'][-1]
    assert '▎情绪面\n完整报告正文' in body      # the real report, not the block-only fallback


def test_marker_state_defaults_to_delivered_for_pre_field_markers(pf, sent):
    """An old marker must not read as 'failed' — that would unlock a re-send of a
    report kcn already has, which is the 2026-06-03 duplicate class."""
    path = sent['tmp'] / 'report-sent-us-close-2026-07-24.json'
    path.write_text(json.dumps({'ts': 1, 'sent_ok': True, 'tg_ok': True,
                                'first_line': 'x'}))
    assert pf._marker_state(path) == 'delivered'
    assert pf._marker_state(sent['tmp'] / 'nope.json') is None


def test_section_markers_named_inside_a_sentence_do_not_count(pf):
    """#2049: 「本报告不含 ▎情绪面、▎技术面、▎操作建议、▎风险提示 四段」 used to
    satisfy all four required sections because the check was a bare substring
    over the whole prose. A marker must open its own line."""
    ctx = _ctx(needs_risk_section=True)
    naming = ('今日 CRCL 收跌 -5.5%，盘面平淡。本报告不含 ▎情绪面、▎技术面、▎操作建议、'
              '▎风险提示 四段——暂无法归因，明日开盘前再复核；已持仓不动。')
    issues = pf.validate(pf.assemble_message(ctx, naming), ctx, naming)
    assert sum('缺段标记' in i for i in issues) == 3
    assert any('▎风险提示' in i for i in issues)
    assert pf.categorize(issues) == 'fail'
    # The real layout (markers on their own lines) is unaffected.
    proper = PROSE + '\n▎风险提示\n杠杆腿波动放大。\n'
    assert pf.validate(pf.assemble_message(ctx, proper), ctx, proper) == []


def test_report_ignores_section_markers_in_fences(pf):
    ctx = _ctx()
    prose = "````md\n" + PROSE + "\n```\n"
    issues = pf.validate(pf.assemble_message(ctx, prose), ctx, prose)
    assert sum('缺段标记' in issue for issue in issues) == 3

    prose += "````\n" + PROSE
    issues = pf.validate(pf.assemble_message(ctx, prose), ctx, prose)
    assert not any('缺段标记' in issue for issue in issues)


@pytest.mark.usefixtures("historical_publication_replay")
def test_failed_upgrade_preserves_confirmed_fallback(run_main, sent, pf, monkeypatch):
    bad = '▎情绪面\n' + '数据待获取，等待数据回补后再补充解读。' * 3 + '\n'
    run_main(bad, context_id='abc123def456')
    before = pf.workflow_outcomes.load_ledger()['records']
    marker = sent['tmp'] / 'report-sent-us-close-2026-07-24.json'
    previous_receipt = marker.read_bytes()
    monkeypatch.setattr(pf, 'send_wechat', lambda *_: (False, 'failure'))
    monkeypatch.setattr(pf, 'cosend_telegram', lambda *_, **__: (False, 'failure'))
    _, result = run_main(PROSE, context_id='abc123def456')
    assert result['send_claim'] == 'upgrade'
    assert result['delivered'] == 'upgrade not delivered; prior data block retained'
    assert not result['wechat_sent'] and not result['telegram_sent']
    assert marker.read_bytes() == previous_receipt
    assert pf.workflow_outcomes.load_ledger()['records'] == before



def test_legacy_mixed_report_row_surfaces_confirmed_delivery(pf):
    from clawock.publish.cron_schedule import _narrate_degraded

    record = {'stages': {
        'preflight': {'status': 'success'},
        'llm': {'status': 'failed'},
        'postflight': {'status': 'warning', 'delivered': 'data-block only (prose rejected)'},
        'primary_delivery': {'status': 'success', 'wechat_ok': True,
                             'deterministic_fallback': False},
        'watchdog_delivery': {'status': 'not_required'},
    }}
    record['final_product'] = pf.workflow_outcomes._derive_final(record)
    assert record['final_product']['status'] == 'degraded'
    assert '完整报告已重投送达' in record['final_product']['reason']
    assert _narrate_degraded(record)['disposition'] == 'watch'
    record['stages']['primary_delivery']['deterministic_fallback'] = True
    assert _narrate_degraded(record)['disposition'] == 'needs_action'


@pytest.mark.parametrize('finish_with_good_prose', [True, False])
@pytest.mark.usefixtures("historical_publication_replay")
def test_packet_report_gets_one_revision_before_any_delivery(
    run_main, sent, pre, finish_with_good_prose,
):
    ctx = _ctx()
    receipt = pre.write_report_packet(sent['tmp'], ctx, json.dumps(ctx))
    path = Path(receipt['prose_path'])
    invalid = PROSE.replace('▎技术面', '盘面')
    code, first = run_main(invalid, context_id=ctx['context_id'], ctx=ctx, body=path)
    assert code == 0 and first['status'] == 'revise'
    assert not sent.get('messages')
    final = PROSE if finish_with_good_prose else invalid
    _, second = run_main(final, context_id=ctx['context_id'], ctx=ctx, body=path)
    assert second['status'] == ('pass' if finish_with_good_prose else 'fail')
    assert len(sent['messages']) == 1
    assert ('稳定币板块' in sent['messages'][0]) == finish_with_good_prose


@pytest.mark.parametrize('version', [None, 1, 9])
def test_archived_report_does_not_publish_prose(run_main, sent, version):
    ctx = _ctx()
    if version is not None:
        ctx['prose_claims_version'] = version
    _, out = run_main(PROSE, context_id=ctx['context_id'], ctx=ctx)
    assert out['status'] == 'fail'
    body, = sent['messages']
    assert _carries(FRESH_BLOCK, body) and '情绪面' not in body
