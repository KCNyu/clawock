"""Mode 7 after the data block stopped going through the model.

The 2026-07-28 00:30 US slot delivered its holdings table correctly and still
raised `🔴 Validation FAILED`: the model had retyped the RKLX row with one extra
space in the 浮$ cell, `check_raw_tables_verbatim` is a strict substring match,
and the whole ▎我的看法 段 was dropped in favour of the bare data block. Mode 6
removed that round trip on 2026-07-24; these tests pin the same contract for
Mode 7:

  * intraday_postflight assembles raw_wechat_block + prose itself, so table
    whitespace is no longer something the model can get wrong
  * the model echoes `context_id`; prose written against a superseded context is
    refused rather than married to fresh numbers
  * the content rules read the model's prose, never the prepended block — a
    block that names the movers must not satisfy the anomaly rule for prose that
    does not

Every test drives real functions; nothing asserts on prompt text.
"""

from __future__ import annotations

import importlib
import sys
import io
import json
from contextlib import redirect_stdout
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / 'src' / 'clawock' / 'harness'

# The real 2026-07-28 00:30 block, trimmed to the rows that matter.
BLOCK = ('🇺🇸 美股盯盘 | 07/27 12:30 ET\n\n'
         '📊 市值 $2,403 | 浮盈 $-2,098 (-46.6%) | 今日 +$7\n\n'
         '| 代码  |    股 |   成本 |   现价 |   今日 |    浮% |     浮$ |\n'
         '|:------|------:|-------:|-------:|-------:|-------:|--------:|\n'
         '| CRCL  |     2 |  87.00 |  64.13 |  +2.8% | -26.3% |     -46 |\n'
         '| RKLX  |    10 |  49.69 |  17.07 |  +4.6% | -65.6% |    -326 |')

# What the model actually produced that slot: same numbers, one extra space.
MANGLED_ROW = '| RKLX  |    10 |  49.69 |  17.07 |  +4.6% | -65.6% |     -326 |'

PROSE = ('▎我的看法\n'
         'SKHY 存储链 risk-off 未止，杠杆放大伤口；RKLX 反弹到区间顶部不是加仓信号，'
         '继续按计划减。CRCL 跌破 MA50 后先观察，不追。\n'
         '下一触发：RKLX 站上 17.07；CRCL 守住 64.13\n')


def _load(name):
    return importlib.import_module(f'clawock.harness.{name}')


@pytest.fixture
def pf():
    return _load('intraday_postflight')


def _ctx(**over):
    ctx = {
        'status': 'ok', 'market': 'us', 'date': '2026-07-28', 'time': '00:30',
        'raw_wechat_block': BLOCK,
        'signal_count': {'watch': 2, 'stop': 3, 'trim': 0},
        'anomalies': [{'ticker': 'SKHY', 'move_pct': -9.0, 'severity': 'high'}],
        'should_alert': True,
        'context_id': 'abc123def456',
    }
    ctx.update(over)
    return ctx


# ── assembly: the table is no longer the model's to get wrong ────────────────

def test_assembled_message_takes_the_table_from_the_context(pf):
    """The incident in one assertion: prose alone goes in, the context's exact
    table comes out."""
    msg = pf.assemble_message(_ctx(), PROSE)

    for line in BLOCK.splitlines():
        assert line in msg, f'assembled message dropped a context line: {line!r}'
    assert msg.startswith('🇺🇸 美股盯盘 | 07/27 12:30 ET')
    assert '▎我的看法' in msg
    # The mangled row can only appear if the model's copy leaked through.
    assert MANGLED_ROW not in msg


def test_the_same_slot_that_failed_on_a_space_now_passes(pf):
    """The 2026-07-28 00:30 incident, after the input shape that caused it.

    Back then the model retyped the table, padded RKLX's 浮$ cell one space
    wider, and the strict substring match escalated to `fail` — shipping the
    data block alone and dropping the analysis. The model no longer types the
    row at all: the harness prepends the block, so the identical slot delivers
    the identical numbers AND the prose. #1279 removed the retyped-table input
    shape and the verbatim rules with it, so the failure mode is now structural
    rather than merely checked for.
    """
    body = pf.assemble_message(_ctx(), PROSE)
    prose_issues = pf.validate(body, _ctx(), PROSE)

    assert pf.categorize(prose_issues) == 'pass', prose_issues
    # The 下一触发 line is its own block above the judgment; both arrive whole.
    trigger, judgment = pf.split_next_trigger(PROSE)
    assert judgment.strip() in body and body.index(trigger) < body.index(judgment.strip())
    # The mangled row cannot reach the message: it is not an input any more.
    assert MANGLED_ROW not in body


# ── the block must not answer the content rules on the model's behalf ────────

def test_anomaly_rule_reads_the_prose_not_the_prepended_block(pf):
    """SKHY is named in the block's own table. Prose that never mentions it must
    still fail the should_alert rule — otherwise the check is decorative."""
    silent = '▎我的看法\n' + '大盘窄幅震荡，持仓按既定纪律执行，今天没有需要改的动作。' * 2
    ctx = _ctx(raw_wechat_block=BLOCK + '\n| SKHY  |     1 | 169.19 | 140.72 |')

    issues = pf.validate(pf.assemble_message(ctx, silent), ctx,
                         silent)

    assert [i for i in issues if 'should_alert' in i], issues


def test_signal_alert_rule_reads_the_prose_when_there_are_no_anomalies(pf):
    """A pure WATCH/STOP alert must name a signal ticker in model prose."""
    silent = '▎我的看法\n' + '大盘窄幅震荡，持仓按既定纪律执行，今天没有需要改的动作。' * 2
    ctx = _ctx(
        anomalies=[],
        signals_detail=[
            {'level': 'WATCH', 'ticker': 'SKHY'},
            {'level': 'WATCH', 'ticker': 'RKLX'},
        ],
    )

    issues = pf.validate(pf.assemble_message(ctx, silent), ctx, silent)

    assert [i for i in issues if '未提任何信号票' in i], issues


def test_signal_alert_rule_accepts_a_named_signal_ticker(pf):
    ctx = _ctx(
        anomalies=[],
        signals_detail=[{'level': 'STOP', 'ticker': 'RKLX'}],
    )

    issues = pf.validate(pf.assemble_message(ctx, PROSE), ctx, PROSE)

    assert not [i for i in issues if '未提任何信号票' in i], issues


def test_stop_on_a_name_the_plan_holds_need_not_be_named(pf):
    """2026-10-27 22:00 US: RKLX's STOP was its 104-day hard stop, the plan held
    it (`hold_and_watch`), the card printed it 「计划持有」 and under 欠着的账,
    and Mode 7 tells the model not to restate either — yet the gate put 🟠 on
    the card. The card's rule (`chat_card.stop_is_action`) is the gate's rule."""
    plan = {'open': [{'ticker': 'RKLX', 'action': 'hold_and_watch'}]}
    prose = '▎我的看法\n' + 'SPCH 本档冲高，减仓计划与无限子弹策略冲突，按策略不减，等量价确认。' * 2
    ctx = _ctx(anomalies=[], plan_context=plan,
               signals_detail=[{'level': 'STOP', 'ticker': 'RKLX'}])
    issues = pf.validate(pf.assemble_message(ctx, prose), ctx, prose)
    assert not [i for i in issues if '未提任何信号票' in i], issues

    # Only the held name's STOP is excused: another signal on it, a STOP on a
    # name with an order, or a plan that holds nothing still has to be named.
    for plan_context, signal in (
            (plan, {'level': 'TRIM', 'ticker': 'RKLX'}),
            ({'open': [{'ticker': 'RKLX', 'action': 'trim_on_rebound'}]},
             {'level': 'STOP', 'ticker': 'RKLX'}),
            ({**plan, 'truncated': True}, {'level': 'STOP', 'ticker': 'RKLX'})):
        ctx = _ctx(anomalies=[], plan_context=plan_context, signals_detail=[signal])
        issues = pf.validate(pf.assemble_message(ctx, prose), ctx, prose)
        assert [i for i in issues if '未提任何信号票 (RKLX)' in i], (plan_context, signal)


def test_naming_an_anomaly_does_not_excuse_the_signals(pf):
    """#1630: with both present, each must be named — the signal check used to
    sit in an `elif` that the anomaly mention short-circuited."""
    only_anomaly = ('▎我的看法\n' + 'SKHY 存储链 risk-off 未止，杠杆放大伤口，按计划处理。' * 3)
    ctx = _ctx(signals_detail=[
        {'level': 'STOP', 'ticker': 'RKLX'},
        {'level': 'TRIM', 'ticker': 'CRCL'},
        {'level': 'INFO', 'ticker': 'SKHY'},
    ])

    issues = pf.validate(pf.assemble_message(ctx, only_anomaly), ctx, only_anomaly)

    assert not [i for i in issues if '未提任何异动票' in i], issues
    missed = [i for i in issues if '未提任何信号票' in i]
    assert len(missed) == 1 and 'RKLX' in missed[0] and 'CRCL' in missed[0], issues
    assert not missed[0].endswith("(advisory)")


def test_length_limit_measures_the_delivered_body(pf):
    """Length is a property of what WeChat receives, so it — unlike the content
    rules — is measured on the assembled message."""
    hard = pf.REPORT_CHAR_LIMITS['hard']
    prose = '▎我的看法\n' + 'x' * (hard - 100)
    body = pf.assemble_message(_ctx(), prose)

    issues = pf.validate(body, _ctx(), prose)

    assert [i for i in issues if str(hard) in i], issues
    assert len(body) > len(prose)


# ── generation gate ─────────────────────────────────────────────────────────

@pytest.fixture
def sent(pf, tmp_path, monkeypatch):
    """Capture what would go to WeChat/Telegram instead of sending it."""
    box = {'messages': []}
    monkeypatch.setattr(pf, 'TMP', tmp_path)
    monkeypatch.setattr(pf, 'WS', tmp_path)
    monkeypatch.setattr(pf, 'resolve_wechat_target', lambda m: ('weixin', 'kcn', 'acct'))
    monkeypatch.setattr(pf, 'cosend_telegram', lambda *a, **k: (True, 'ok'))

    def _send(channel, to, account, message, dry_run=False):
        box['messages'].append(message)
        return True, 'ok'

    monkeypatch.setattr(pf, 'send_wechat', _send)
    return box


@pytest.fixture
def run_main(pf, sent, monkeypatch, tmp_path):
    """Drive the real main(). Helper-only tests do not guard the wiring — the
    2026-07-23 input_error fix needed the same lesson (a perfect
    read_report_text() still went green while main() ignored its error)."""
    monkeypatch.setattr(pf.trading_calendar, 'intraday_closed_reason', lambda *_a, **_k: None)
    monkeypatch.setattr(pf.cron_heartbeat, 'record', lambda *a, **k: None)
    publish_data_plane = pf.publish_data_plane
    monkeypatch.setattr(pf, 'publish_data_plane', lambda market, **_: ('published', True, None))

    def run(prose, *, context_id, ctx=None, use_live_publish=False, data_only=False):
        if use_live_publish:
            monkeypatch.setattr(pf, 'publish_data_plane', publish_data_plane)
        (tmp_path / 'intraday-context-us-latest.json').write_text(
            json.dumps(ctx or _ctx(), ensure_ascii=False))
        body = tmp_path / 'intraday-prose-us.md'
        body.write_text(prose)
        argv = ['intraday_postflight.py', '--market', 'us', '--text-file', str(body)]
        if data_only:
            argv.append("--data-only")
        if context_id:
            argv += ['--context-id', context_id]
        monkeypatch.setattr(sys, 'argv', argv)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = pf.main()
        return rc, json.loads(buf.getvalue())

    return run


@pytest.mark.usefixtures("historical_publication_replay")
def test_main_delivers_block_plus_prose_on_the_happy_path(run_main, sent):
    rc, out = run_main(PROSE, context_id='abc123def456')

    assert rc == 0 and out['status'] == 'pass' and out['mode'] == 'prose'
    body = sent['messages'][0]
    assert body.startswith('🇺🇸 美股盯盘 | 07/27 12:30 ET')
    assert '▎我的看法' in body
    for line in BLOCK.splitlines():
        assert line in body


@pytest.mark.usefixtures("historical_publication_replay")
def test_main_sends_the_rendered_card_with_waiting_add_side_rows(pf, run_main, sent, monkeypatch):
    from clawock.harness import chat_card, intraday_preflight as pre

    monkeypatch.setattr(pf, 'run_usage_append', lambda message, **_: message)
    tickers = ('RKLX', 'CRCL', 'SKHY', 'SPCH', 'RKLB', 'SPCX')
    reads = {'rows': [
        {'ticker': ticker, 'verdict': 'wait', 'why': '催化未确认', 'needs': '等一手消息'}
        for ticker in tickers
    ]}
    parts = pre.card_inputs(
        signals_detail=[], holding_policies={}, seen_signals=set(),
        p0_lines=['已有挂单'], plan_ctx={}, plan_triggers=[], movers=[], leverage=[],
        mover_news={}, soft_changes=[], first_slot=True, active_information='',
        setups={}, early='', radar='', add_side_reads=reads, health=['⛔ 行情部分未核'])
    raw = chat_card.render(
        analyzer=BLOCK,
        account_summary={'currency': 'USD', 'today_pnl': 7, 'market_value': 2403,
                         'total_pnl': -2098, 'total_pnl_pct': -46.6},
        **parts,
    )
    context = _ctx(raw_wechat_block=raw, add_side_reads=reads)
    rc, out = run_main(PROSE, context_id='abc123def456', ctx=context)

    assert rc == 0 and out['status'] == 'pass' and out['wechat_sent']
    body = sent['messages'][0]
    assert body == pf.assemble_message(context, PROSE)
    table = BLOCK.split('\n\n')[-1]
    # 待你处理 moved to the bottom, below 我的看法 (kcn 2026-12-02).
    sections = ('| 今日 USD', table, '⛔ 行情部分未核', chat_card.CHANGES,
                chat_card.WATCH, chat_card.ADD_SIDE, chat_card.JUDGMENT,
                chat_card.ACTION)
    positions = [body.index(section) for section in sections]
    assert positions == sorted(positions)
    assert body.split(chat_card.ADD_SIDE + '\n', 1)[1].split('\n\n', 1)[0].splitlines() == [
        *(f'- {ticker} 等待：催化未确认 → 等一手消息' for ticker in tickers[:4]),
        '- …另有 2 条',
    ]


@pytest.mark.usefixtures("historical_publication_replay")
def test_an_advisory_finding_stays_in_diagnostics(run_main, sent):
    prose = PROSE + 'RKLX 深套 -36% 的旧账不在本档新增。\n'
    rc, out = run_main(prose, context_id='abc123def456')
    assert rc == 0 and out['status'] == 'warn'
    assert any('-36%' in issue for issue in out['issues'])
    body = sent['messages'][0]
    assert body.startswith('🇺🇸 美股盯盘 | 07/27 12:30 ET')
    assert '校验提示' not in body and '校验警告' not in body


def test_healthy_no_change_is_audited_without_delivery(run_main, sent, tmp_path):
    ctx = _ctx(raw_wechat_block='🇺🇸 美股盯盘\n✓ 本轮无新条件',
               delivery_mode='no_change', semantic_unchanged=True,
               always_full=False, should_alert=False,
               quote_coverage={'active': 2, 'refreshed': 2, 'unrefreshed': []},
               active_information_candidates={'degraded_issuers': [],
                                              'partially_degraded_issuers': []},
               semantic_state={'session': 'us:2026-07-27'})
    rc, out = run_main(PROSE, context_id=ctx['context_id'], ctx=ctx)
    assert rc == 0 and out['status'] == 'no_change'
    assert sent['messages'] == []
    from clawock.automation.delivery_receipts import receipt_path
    marker = json.loads(receipt_path(tmp_path, 'intraday', market='us').read_text())
    assert marker['delivery_state'] == 'no_change'
    assert marker['context_id'] == ctx['context_id']


def test_no_change_with_quote_failure_is_refused(run_main, sent):
    ctx = _ctx(delivery_mode='no_change', semantic_unchanged=True,
               quote_coverage={'active': 2, 'refreshed': 1, 'unrefreshed': ['AAA']})
    rc, out = run_main(PROSE, context_id=ctx['context_id'], ctx=ctx)
    assert rc == 2 and out['status'] == 'input_error'
    assert sent['messages'] == []


def test_model_can_decline_a_soft_only_candidate(run_main, sent, tmp_path):
    ctx = _ctx(raw_wechat_block='🇺🇸 美股盯盘\n变化：边缘候选',
               delivery_mode='review_candidate', semantic_unchanged=False,
               semantic_delta={'changed': True, 'components': ['soft_candidates_seen']},
               always_full=False, should_alert=False,
               quote_coverage={'active': 2, 'refreshed': 2, 'unrefreshed': []},
               semantic_state={'session': 'us:2026-07-27',
                               'soft_candidates_seen': [{'ticker': 'EDGE'}]})
    rc, out = run_main('SILENT', context_id=ctx['context_id'], ctx=ctx)
    assert rc == 0 and out['status'] == 'no_change'
    assert sent['messages'] == []
    assert (tmp_path / 'memory/.tmp/intraday-delivered-state-us.json').exists()


def test_main_sends_only_the_deterministic_receipt_for_an_unchanged_slot(
    run_main, sent, tmp_path
):
    receipt = "🇺🇸 美股盯盘 | 08/13 13:30 ET\n✓ 本轮无新的加仓/减仓条件；5/5 行情已刷新。"
    ctx = _ctx(
        raw_wechat_block=receipt,
        delivery_mode="unchanged_receipt",
        should_alert=False,
        semantic_state={"session": "us:2026-08-13", "breaches": []},
    )

    rc, out = run_main(PROSE, context_id="abc123def456", ctx=ctx)

    assert rc == 0
    assert sent["messages"] == [receipt + "\n\n**我的看法**\n本档无新变化，未另作判断。"]
    persisted = json.loads((
        tmp_path / "memory" / ".tmp" / "intraday-delivered-state-us.json"
    ).read_text())
    assert persisted["state"] == ctx["semantic_state"]


def test_unchanged_receipt_needs_no_dummy_prose_file(pf, sent, monkeypatch, tmp_path):
    receipt = "🇺🇸 美股盯盘 | 08/13 13:30 ET\n✓ 本轮无新的加仓/减仓条件；5/5 行情已刷新。"
    ctx = _ctx(
        raw_wechat_block=receipt, delivery_mode="unchanged_receipt",
        should_alert=False, semantic_state={"session": "us:2026-08-13"},
    )
    (tmp_path / "intraday-context-us-latest.json").write_text(json.dumps(ctx))
    monkeypatch.setattr(pf, "run_usage_append", lambda text, **_kw: text)
    monkeypatch.setattr(pf, "TMP", tmp_path)
    monkeypatch.setattr(pf, "WS", tmp_path)
    monkeypatch.setattr(pf.trading_calendar, "intraday_closed_reason", lambda *_a, **_k: None)
    monkeypatch.setattr(pf.cron_heartbeat, "record", lambda *a, **k: None)
    monkeypatch.setattr(pf, "publish_data_plane", lambda _m, **_: ("current", False, None))
    monkeypatch.setattr(sys, "argv", [
        "intraday_postflight.py", "--market", "us", "--context-id", ctx["context_id"],
    ])
    output = io.StringIO()

    with redirect_stdout(output):
        rc = pf.main()

    assert rc == 0
    assert sent["messages"] == [receipt + "\n\n**我的看法**\n本档无新变化，未另作判断。"]


def test_receipt_ignores_irrelevant_context_id_mismatch(
    pf, sent, monkeypatch, tmp_path
):
    receipt = "🇺🇸 美股盯盘 | 08/13 13:30 ET\n✓ 本轮无新的条件。"
    ctx = _ctx(
        raw_wechat_block=receipt, delivery_mode="unchanged_receipt",
        should_alert=False, semantic_state={"session": "us:2026-08-13"},
    )
    (tmp_path / "intraday-context-us-latest.json").write_text(json.dumps(ctx))
    monkeypatch.setattr(pf.trading_calendar, "intraday_closed_reason", lambda *_a, **_k: None)
    monkeypatch.setattr(pf.cron_heartbeat, "record", lambda *a, **k: None)
    monkeypatch.setattr(pf, "publish_data_plane", lambda _m, **_: ("current", False, None))
    monkeypatch.setattr(sys, "argv", [
        "intraday_postflight.py", "--market", "us", "--context-id", "OLD",
    ])

    with redirect_stdout(io.StringIO()):
        assert pf.main() == 0

    assert sent["messages"] == [receipt + "\n\n**我的看法**\n本档无新变化，未另作判断。"]


def test_unchanged_receipt_does_not_refresh_an_old_dashboard_narrative(
    pf, sent, monkeypatch, tmp_path
):
    receipt = "🇺🇸 美股盯盘 | 08/13 13:30 ET\n✓ 本轮无新的加仓/减仓条件。"
    ctx = _ctx(
        date="2026-07-28", raw_wechat_block=receipt,
        delivery_mode="unchanged_receipt", should_alert=False,
        semantic_state={"session": "us:2026-07-28"},
    )
    (tmp_path / "intraday-context-us-latest.json").write_text(json.dumps(ctx))
    sidecar = tmp_path / "intraday-insights-2026-07-28.json"
    old = {"generated_at": "2026-07-28T10:00:00Z", "status_banner": "old", "movers": {}}
    sidecar.write_text(json.dumps(old))
    monkeypatch.setattr(pf, "TMP", tmp_path)
    monkeypatch.setattr(pf, "WS", tmp_path)
    monkeypatch.setattr(pf.trading_calendar, "intraday_closed_reason", lambda *_a, **_k: None)
    monkeypatch.setattr(pf.cron_heartbeat, "record", lambda *a, **k: None)
    monkeypatch.setattr(pf, "publish_data_plane", lambda _m, **_: ("current", False, None))
    monkeypatch.setattr(sys, "argv", [
        "intraday_postflight.py", "--market", "us", "--context-id", ctx["context_id"],
    ])

    with redirect_stdout(io.StringIO()):
        assert pf.main() == 0

    assert json.loads(sidecar.read_text()) == old


@pytest.mark.usefixtures("historical_publication_replay")
def test_main_replaces_model_authored_future_sidecar_time(
    run_main, sent, tmp_path
):
    """The 2026-08-11 trajectory wrote local 10:02 with a UTC offset (+8h).
    Postflight must persist the prose but never that model-authored clock."""
    path = tmp_path / 'intraday-insights-2026-08-11.json'
    future = '2026-08-11T10:02:00+00:00'
    path.write_text(json.dumps({
        'generated_at': future,
        'status_banner': 'low 12% 区间底，先观察',
        'movers': {'02208': '无明确个股催化，观望'},
        'model_metadata': 'must not survive',
    }, ensure_ascii=False))

    rc, out = run_main(
        PROSE, context_id='abc123def456',
        ctx=_ctx(date='2026-08-11', generated_at='2026-08-11T10:01:59'),
    )

    persisted = json.loads(path.read_text())
    assert rc == 0 and out['insights_sidecar'] is True
    assert persisted['generated_at'] != future
    assert persisted['generated_at'].endswith('Z')
    assert set(persisted) == {'generated_at', 'status_banner', 'movers'}
    assert persisted['status_banner'] == 'low 12% 区间底，先观察'
    assert '▎我的看法' in sent['messages'][0]


@pytest.mark.usefixtures("historical_publication_replay")
def test_malformed_sidecar_never_suppresses_delivery(run_main, sent, tmp_path):
    path = tmp_path / 'intraday-insights-2026-08-11.json'
    path.write_text('{"status_banner":')

    rc, out = run_main(
        PROSE, context_id='abc123def456', ctx=_ctx(date='2026-08-11'))

    assert rc == 0 and out['status'] == 'pass'
    assert out['insights_sidecar'] is False
    assert '▎我的看法' in sent['messages'][0]


@pytest.mark.usefixtures("historical_publication_replay")
def test_publish_failure_is_loud_after_report_delivery(
    run_main, sent, pf, monkeypatch
):
    """A delivered report cannot turn a frozen public dashboard green."""
    monkeypatch.setattr(
        pf, 'publish_data_plane', lambda market, **_: ('publish_failed', False, None)
    )

    rc, out = run_main(PROSE, context_id='abc123def456')

    assert rc == 2
    assert out['status'] == 'pass'
    assert out['data_plane_status'] == 'publish_failed'
    assert out['heartbeat']['state'] == 'publish_failed'
    assert '▎我的看法' in sent['messages'][0]


@pytest.mark.usefixtures("historical_publication_replay")
def test_main_refuses_to_marry_stale_prose_to_fresh_numbers(run_main, sent):
    """The model wrote against a context that has since been regenerated. Ship
    the data block alone rather than a check-in that looks clean and is not."""
    rc, out = run_main(PROSE, context_id='OLDGENERATION')

    assert rc == 2 and out['status'] == 'fail'
    assert any('context_id 不匹配' in i for i in out['issues'])
    assert out['data_plane_status'] == 'published'
    assert out['dashboard_published'] is True
    assert out['heartbeat']['state'] == 'completed'
    body = sent['messages'][0]
    assert BLOCK.splitlines()[0] in body and '▎我的看法' not in body


@pytest.mark.usefixtures("historical_publication_replay")
def test_failed_full_delta_delivery_does_not_advance_semantic_cursor(
    run_main, sent, tmp_path
):
    ctx = _ctx(semantic_state={"session": "us:2026-08-13", "setups": ["new"]})
    cursor = tmp_path / 'memory' / '.tmp' / 'intraday-delivered-state-us.json'
    cursor.parent.mkdir(parents=True, exist_ok=True)
    cursor.write_text(json.dumps({"state": {"session": "us:2026-08-13"}}))

    rc, out = run_main(PROSE, context_id='OLDGENERATION', ctx=ctx)

    assert rc == 2 and out['status'] == 'fail'
    assert sent['messages']
    assert json.loads(cursor.read_text()) == {
        "state": {"session": "us:2026-08-13"},
    }


def test_preflight_stamps_a_per_generation_context_id():
    """Two preflight runs of the same slot produce different ids, so prose can
    always be pinned to the generation it described."""
    common = _load('_harness_common')

    a = common.compute_context_id({'raw_wechat_block': BLOCK, 'time': '00:30'})
    b = common.compute_context_id({'raw_wechat_block': BLOCK, 'time': '01:00'})

    assert a != b
    assert a == common.compute_context_id({'raw_wechat_block': BLOCK, 'time': '00:30'})
    assert len(a) == 12


# --- 加仓侧读数 (#755) ---------------------------------------------------------

ADD_SIDE_CTX = {
    'add_side_reads': {'rows': [
        {'ticker': 'SKHY', 'verdict': 'wait', 'why': '窗口内无一手公告',
         'needs': '站上 12.3', 'evidence': {'move_pct': -9.0}, 'authorization': None},
    ]},
}


def test_prose_that_ignores_the_add_side_rows_is_flagged(pf):
    """The template now demands a line; without a check that demand is decoration.

    The three lanes this joins (anomalies / opportunity_radar /
    early_trend_candidates) were computed and shipped in the packet for weeks and
    never appeared in a report, precisely because nothing noticed (#755).
    """
    prose = ('▎我的看法\n'
             'MSFT 今日 +1.2% 属板块普涨，纪律单继续挂着，其余持仓无变化，'
             '继续按 08:00 计划执行，不新增动作，等收盘再看一次。\n')
    ctx = _ctx(**ADD_SIDE_CTX)
    issues = pf.validate(pf.assemble_message(ctx, prose), ctx,
                         prose)
    flagged = [i for i in issues if '加仓侧读数' in i]
    assert flagged, issues
    # Advisory: it may never turn a deliverable report into a non-delivery.
    assert '(advisory)' in flagged[0]
    assert pf.categorize([flagged[0]]) == 'warn'


def test_prose_that_writes_the_row_is_not_flagged(pf):
    prose = ('▎我的看法\n'
             'SKHY -9.0% 是异动票，加仓侧读数 wait：窗口内无一手公告，站上 12.3 才算，'
             '纪律单继续挂着；其余持仓按 08:00 计划不动。\n')
    ctx = _ctx(**ADD_SIDE_CTX)
    issues = pf.validate(pf.assemble_message(ctx, prose), ctx,
                         prose)
    assert not [i for i in issues if '加仓侧读数' in i], issues


def test_no_rows_means_no_demand(pf):
    """An empty lane must not nag: most slots have nothing on the add side."""
    prose = ('▎我的看法\n'
             'SKHY -9.0% 板块 risk-off，无一手公告；纪律单挂着不动，'
             '其余持仓按计划，等收盘再看一次，不新增动作。\n')
    ctx = _ctx(add_side_reads={'rows': []})
    issues = pf.validate(pf.assemble_message(ctx, prose), ctx,
                         prose)
    assert not [i for i in issues if '加仓侧读数' in i], issues


# --- 计划触发线 (2026-09-07) ---------------------------------------------------
# The block already prints the trigger; this is about whether the PROSE owns it.
# On 2026-09-07 the 00100 ≥365 trim line was blown by 7.7% and eight slots of
# prose said nothing about it — the order was never placed, for the second
# session running.

TRIGGER_ROWS = [{
    'decision_id': 'dec-554c', 'ticker': '00100', 'action': 'trim_on_rebound',
    'condition': 'price_above', 'condition_price': 365.0, 'last': 393.0,
    'through_pct': 7.67, 'shares': 20, 'execution_status': 'unknown',
    'open_since': '2026-09-04', 'restated_count': 2,
}]


def test_prose_that_ignores_a_blown_trigger_is_flagged(pf):
    prose = ('▎我的看法\n'
             'SKHY -9.0% 板块 risk-off，无一手公告；其余持仓按计划，'
             '等收盘再看一次，今天不新增动作，维持原有仓位不变。\n')
    ctx = _ctx(plan_triggers=TRIGGER_ROWS)

    issues = pf.validate(pf.assemble_message(ctx, prose), ctx, prose)

    flagged = [i for i in issues if '计划触发线' in i]
    assert flagged, issues
    assert '00100' in flagged[0] and '365' in flagged[0]


def test_prose_that_names_the_ticker_is_not_flagged(pf):
    prose = ('▎我的看法\n'
             '00100 现价 393 已破 ≥365 的减仓线，9/4 挂到今天没执行；'
             '这一手 20 股该在反弹里了结，其余持仓按计划不动。\n')
    ctx = _ctx(plan_triggers=TRIGGER_ROWS)

    issues = pf.validate(pf.assemble_message(ctx, prose), ctx, prose)

    assert not [i for i in issues if '计划触发线' in i], issues


def test_no_trigger_means_no_demand(pf):
    """Most slots cross nothing; an empty lane must not nag."""
    prose = ('▎我的看法\n'
             'SKHY -9.0% 板块 risk-off，无一手公告；其余持仓按计划，'
             '等收盘再看一次，今天不新增动作，维持原有仓位不变。\n')
    ctx = _ctx(plan_triggers=[])

    issues = pf.validate(pf.assemble_message(ctx, prose), ctx, prose)

    assert not [i for i in issues if '计划触发线' in i], issues


def test_the_trigger_nag_is_advisory_never_a_block(pf):
    """feedback-detect-but-never-silence: it may point out a gap, never turn a
    deliverable report into no report."""
    prose = ('▎我的看法\n'
             'SKHY -9.0% 板块 risk-off，无一手公告；其余持仓按计划，'
             '等收盘再看一次，今天不新增动作，维持原有仓位不变。\n')
    ctx = _ctx(plan_triggers=TRIGGER_ROWS)

    issues = pf.validate(pf.assemble_message(ctx, prose), ctx, prose)

    flagged = [i for i in issues if '计划触发线' in i]
    assert flagged and all(i.endswith("(advisory)") for i in flagged), flagged


@pytest.mark.usefixtures("historical_publication_replay")
def test_wechat_bolds_the_new_rows_and_both_channels_carry_the_same_table_bytes(
    run_main, sent, pf, monkeypatch
):
    """Contract §4, channels: one card, two renderings. WeChat bolds the rows
    the ↑ line names as new; Telegram gets the plain table. The whitelist of
    differences is the bold marker alone — strip it and the payloads are equal,
    and the table rows Telegram gets are the analyzer's bytes."""
    telegram = []
    monkeypatch.setattr(pf, 'cosend_telegram',
                        lambda message, tag, **k: (telegram.append(message), (True, 'ok'))[1])
    ctx = _ctx(card_marks={'new': ['RKLX'], 'stale': []})
    rc, out = run_main(PROSE, context_id='abc123def456', ctx=ctx)
    assert rc == 0 and out['wechat_sent'] and out['telegram_sent']
    wechat, plain = sent['messages'][0], telegram[0]

    assert wechat != plain
    assert wechat.replace(pf.WECHAT_BOLD, '') == plain
    table = [line for line in BLOCK.splitlines() if line.startswith('|')]
    assert [line for line in plain.splitlines() if line.startswith('|')] == table
    bolded = [line for line in wechat.splitlines() if pf.WECHAT_BOLD in line]
    assert bolded == ['| **RKLX**  |    **10** |  **49.69** |  **17.07** |  '
                      '**+4.6%** | **-65.6%** |    **-326** |']
    # No new rows: WeChat and Telegram are the same bytes.
    sent['messages'].clear()
    telegram.clear()
    pf.delivery_receipts.receipt_path(pf.TMP, 'intraday', market='us').unlink()
    run_main(PROSE, context_id='abc123def456', ctx=_ctx(card_marks={'new': [], 'stale': []}))
    assert sent['messages'][0] == telegram[0]


@pytest.mark.usefixtures("historical_publication_replay")
def test_a_nonblocking_escalating_warning_stays_in_diagnostics(run_main, sent):
    rc, out = run_main('▎我的看法\nSKHY 太短。\n下一触发：RKLX 站上 17.07\n',
                       context_id='abc123def456')
    assert out['status'] == 'warn'
    first = sent['messages'][0].splitlines()[0]
    assert first.startswith('🇺🇸 美股盯盘')
    assert out['issues'] and not out['wechat_prefix']


@pytest.mark.usefixtures("historical_publication_replay")
def test_an_unverifiable_next_trigger_is_cut_from_the_card_not_bannered(run_main, sent):
    """kcn 2026-10-19: a trigger level the checker cannot source (here the model's
    own 当前价 x 1.05) is a model miss, not news. After the one revise it leaves
    the card; no banner explains it to kcn, and the issue stays in the result."""
    invented = PROSE.replace('RKLX 站上 17.07；CRCL 守住 64.13', 'RKLX 站上 18.9135')
    rc, out = run_main(invented, context_id='abc123def456')
    assert out['status'] == 'revise' and sent['messages'] == []
    rc, out = run_main(invented, context_id='abc123def456')
    assert out['status'] == 'warn' and out['wechat_sent'] is True
    assert any('下一触发' in issue for issue in out['issues'])
    card = sent['messages'][0]
    assert '校验警告' not in card and '下一触发' not in card and '18.9135' not in card
    assert 'CRCL 跌破 MA50 后先观察' in card


@pytest.mark.usefixtures("historical_publication_replay")
def test_a_fixable_finding_is_handed_back_once_then_the_slot_always_delivers(
    run_main, sent, pf
):
    """Contract §7: field names leaked into 14 of 17 judgments on 2026-09-24/25
    and were sent to the model for correction. For fixable classes the
    model gets the findings back once, nothing is sent; the second call
    delivers after categorization. A clean report is never held."""
    leaked = PROSE.replace('继续按计划减。', '继续按 risk_rule 计划减。')
    rc, out = run_main(leaked, context_id='abc123def456')
    assert rc == 0 and out['status'] == 'revise' and sent['messages'] == []
    assert any('risk_rule' in issue for issue in out['issues'])
    # Same generation, second call: diagnostics are retained.
    rc, out = run_main(leaked, context_id='abc123def456')
    assert out['status'] == 'warn' and out['wechat_sent'] is True
    assert sent['messages'][0].startswith('🇺🇸 美股盯盘')
    assert not out['wechat_prefix']
    # A revised, clean report on a new generation is not held.
    sent['messages'].clear()
    pf.delivery_receipts.receipt_path(pf.TMP, 'intraday', market='us').unlink()
    rc, out = run_main(PROSE, context_id='abc123def457',
                       ctx=_ctx(context_id='abc123def457'))
    assert out['status'] == 'pass' and len(sent['messages']) == 1


@pytest.mark.parametrize('case, needs_signal', [
    ('first', True), ('seen', False), ('flicker', False), ('upgraded', True),
    ('next_session', True), ('missing_session', True),
])
def test_only_a_new_signal_identity_requires_new_prose(pf, case, needs_signal):
    from clawock.harness import intraday_preflight as preflight
    from clawock.harness.intraday_delta import seen_signal_identities
    stop = {'ticker': 'RKLX', 'kind': 'signal', 'level': 'STOP'}
    prior = {'session': 'us:2026-10-09', 'breaches': [stop]}
    current = {'session': 'us:2026-10-09', 'breaches': [stop]}
    level = 'STOP'
    if case == 'first':
        prior = {}
    elif case == 'flicker':
        prior.update(breaches=[], breaches_seen=[stop])
    elif case == 'upgraded':
        level = 'ALERT'
        current['breaches'] = [{**stop, 'level': level}]
    elif case == 'next_session':
        current['session'] = 'us:2026-10-12'
    elif case == 'missing_session':
        prior.pop('session')
        current.pop('session')
    analyzer = BLOCK + f'\n⚠️ 信号\n  ▼ {level} RKLX | 浮-65.6%\n'
    block = preflight.mark_card_changes(
        analyzer, fresh_tickers={'CRCL'}, unrefreshed=[],
        seen_signals=seen_signal_identities(current, prior))
    prose = '▎我的看法\n' + 'CRCL 本档出现异动，等待量价和信息确认，按既定纪律观察，不追高。' * 3
    prose += '\n下一触发：CRCL 守住 64.13\n'
    ctx = _ctx(raw_wechat_block=block, anomalies=[{'ticker': 'CRCL'}],
               signals_detail=[{'ticker': 'RKLX', 'level': level}],
               semantic_state=current, prior_semantic_state=prior)
    issues = pf.validate(pf.assemble_message(ctx, prose), ctx, prose)
    assert bool([i for i in issues if '未提任何信号票' in i]) == needs_signal
    if not needs_signal:
        assert '▎持续状态' in block and f'今日已报、仍在：{level} RKLX' in block
        assert pf.categorize(issues) == 'pass', issues
    else:
        named = prose + '\nRKLX 的信号需要按纪律处理。'
        assert not [i for i in pf.validate(pf.assemble_message(ctx, named), ctx, named)
                    if '未提任何信号票' in i]


def test_naming_an_old_signal_cannot_cover_a_new_signal(pf):
    prior = {'session': 'us:2026-10-09', 'breaches': [
        {'ticker': 'RKLX', 'kind': 'signal', 'level': 'STOP'}]}
    ctx = _ctx(anomalies=[], semantic_state={'session': prior['session']},
               prior_semantic_state=prior, signals_detail=[
                   {'ticker': 'RKLX', 'level': 'STOP'}, {'ticker': 'CRCL', 'level': 'TRIM'}])
    prose = '▎我的看法\n' + 'RKLX 继续等待纪律动作，当前走势未提供新的判断依据。' * 3
    issues = pf.validate(pf.assemble_message(ctx, prose), ctx, prose)
    missed = [i for i in issues if '未提任何信号票' in i]
    assert len(missed) == 1 and 'CRCL' in missed[0] and 'RKLX' not in missed[0]


@pytest.mark.usefixtures("historical_publication_replay")
def test_scoped_draft_sends_full_card_before_build_commit_push_and_heartbeat(
    pf, sent, monkeypatch, tmp_path, capsys,
):
    from clawock.context.intraday_packet import packet_dir

    context_id = 'abc123def456'
    slot = '2026-07-28T00:30:00+08:00'
    ctx = _ctx(heartbeat={'job': '美股盘中盯盘-overnight', 'slot': slot})
    (tmp_path / 'intraday-context-us-latest.json').write_text(json.dumps(ctx))
    generation = packet_dir(tmp_path, 'us', context_id)
    generation.mkdir(parents=True)
    body = generation / 'intraday-prose-us.md'
    args = ['--market', 'us', '--context-id', context_id, '--text-file', str(body)]
    sidecar = generation / 'intraday-insights-2026-07-28.json'
    sidecar.write_text('{"status_banner":"本档判断","movers":{}}')
    model_output = PROSE.replace('17.07', '999.0')
    body.write_text(model_output)
    events = []
    monkeypatch.setattr(pf.trading_calendar, 'intraday_closed_reason', lambda *a, **k: None)
    monkeypatch.setattr(pf.cron_heartbeat, 'record',
                        lambda *a, **k: events.append(('heartbeat', k['slot'])))
    monkeypatch.setattr(pf.cron_heartbeat, 'unpushed_commits',
                        lambda *, refresh: events.append(('fetch', refresh)) or 1)
    monkeypatch.setattr(pf.cron_heartbeat, 'unpushed_oldest_hours', lambda: 0.5)
    monkeypatch.setattr(pf.intraday_delta, 'persist_delivered_state', lambda *a: True)

    def build():
        marker = pf.delivery_receipts.receipt_path(tmp_path, 'intraday', market='us')
        receipt = json.loads(marker.read_text())
        assert receipt['context_id'] == context_id and receipt['slot'] == slot
        assert sent['messages'][0].startswith(BLOCK)
        events.append(('build', True))
        return True, ''

    monkeypatch.setattr(pf, 'rebuild_dashboard', build)
    monkeypatch.setattr(pf, 'dashboard_publication_state', lambda _: 'published')
    monkeypatch.setattr(pf, 'snapshot_date_for_now', lambda: None)
    monkeypatch.setattr(pf, 'git_cmd', lambda action, *a: (events.append((action, True)) or True, ''))
    monkeypatch.setattr(pf, 'push_with_rebase_retry',
                        lambda **k: (events.append(('push', True)) or False, 'offline'))

    assert pf.main([*args[:-1], str(generation.parent / 'us-wrong' / body.name)]) == 2
    assert json.loads(capsys.readouterr().out)['status'] == 'input_error'
    assert pf.main(args) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'revise'
    assert not events and not sent['messages']
    body.write_text(PROSE)
    assert pf.main(args) == 2
    result = json.loads(capsys.readouterr().out)
    assert result['wechat_sent'] and result['telegram_sent']
    assert result['data_plane_status'] == 'committed_local'
    assert result['dashboard_published'] is False
    assert set(result['timings_seconds']) == {
        'validation', 'delivery', 'channel_send', 'delivery_receipt_elapsed', 'dashboard_build',
        'runtime_commit', 'runtime_push', 'heartbeat_fetch', 'heartbeat_record', 'total',
    }
    assert result['timings_seconds']['delivery_receipt_elapsed'] <= result['timings_seconds']['total']
    assert events == [('build', True), ('add', True), ('commit', True), ('push', True),
                      ('fetch', True), ('heartbeat', slot)]
    assert json.loads((tmp_path / sidecar.name).read_text())['status_banner'] == '本档判断'


@pytest.mark.parametrize('published', [True, False])
@pytest.mark.usefixtures("historical_publication_replay")
def test_live_postflight_waits_for_dashboard_before_delivery(pf, sent, run_main, monkeypatch, published):
    calls = []
    monkeypatch.setattr(pf, 'data_plane_only', lambda: True)
    monkeypatch.setattr(pf.cron_heartbeat, 'unpushed_commits', lambda **_: 0)
    monkeypatch.setattr(pf.cron_heartbeat, 'unpushed_oldest_hours', lambda: None)
    monkeypatch.setattr(pf.cron_heartbeat, 'record',
                        lambda market, state, **kw: calls.append(
                            (state, kw['data_plane_status'], kw['dashboard_published'])))

    def refresh():
        assert not sent['messages']
        assert not calls
        return published, 'dashboard publication attempt'

    monkeypatch.setattr(pf, 'rebuild_dashboard', refresh)
    monkeypatch.setattr(pf, 'dashboard_publication_state', lambda _: 'published')
    ctx = _ctx(heartbeat={'job': '美股盘中盯盘', 'slot': '2026-07-28T00:30:00+08:00'})
    rc, out = run_main(PROSE, context_id='abc123def456', ctx=ctx, use_live_publish=True)
    state = 'published' if published else 'publish_failed'
    assert calls == [('completed' if published else 'publish_failed', state, published)]
    assert rc == (0 if published else 2)
    assert out['data_plane_status'] == state
    assert out['dashboard_published'] is published
    assert bool(sent['messages']) is published
    timings = out['timings_seconds']
    assert ('channel_send' in timings) is published
    if published:
        assert 0 <= timings['channel_send'] <= timings['delivery']


def test_code_fences_are_excluded_from_next_trigger_and_ticker_mentions(pf):
    """#4206: trigger lines and tickers inside Markdown code fences must not
    satisfy check_next_trigger or mention gates, and must not leave empty fences."""
    ctx = {
        'market': 'hk',
        'should_alert': True,
        'anomalies': [{'ticker': '00100'}],
        'signals_detail': [{'ticker': '07226', 'level': 'ALERT'}],
        'full_holdings': [{'ticker': '00100'}, {'ticker': '07226'}],
        'plan_triggers': [{'ticker': '00100', 'condition_price': 8.7}],
        'add_side_reads': {'rows': [{'ticker': '00100', 'verdict': 'wait'}]},
        'trigger_prices': {'00100': [{'price': '8.7', 'current': True}]},
        'raw_wechat_block': '📈 港股盘中\n| 代码 | 现价 |\n|---|---|\n| 00100 | 8.7 |',
    }
    fenced = (
        '▎我的看法\n'
        '正文守稳关键位，量能配合，等待收线确认后再评估既有判断。\n'
        '```\n'
        '下一触发：00100 跌破 8.7\n'
        '07226\n'
        '```'
    )
    assert pf.split_next_trigger(fenced) == (None, fenced)
    assert pf.drop_next_trigger(fenced) == fenced
    assert pf.check_next_trigger(fenced, ctx) != []
    issues = pf.validate(fenced, ctx, fenced)
    assert any('异动票' in i for i in issues), issues
    assert any('信号票' in i for i in issues), issues
    assert any('计划触发线' in str(i) for i in issues), issues
    assert any('加仓侧读数' in str(i) for i in issues), issues
    # Assembling the card must not strip the fenced body into an empty fence pair.
    assembled = pf.assemble_message(ctx, fenced)
    assert '```\n\n```' not in assembled

    # A real trigger line outside the fence still parses and passes.
    good = fenced.split('```')[0] + '下一触发：00100 跌破 8.7'
    assert pf.check_next_trigger(good, ctx) == []



@pytest.mark.parametrize('case', ['ok', 'expired', 'empty', 'stale', 'silent', 'offline', 'unpublished'])
def test_data_card_under_same_claim(pf, run_main, sent, monkeypatch, case):
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).isoformat()
    ctx = _ctx(generated_at='2000-01-01T00:00:00Z' if case == 'expired' else now,
               delivery_mode='no_change' if case == 'silent' else 'full_delta',
               heartbeat={'slot': '23:00'}, raw_wechat_block='' if case == 'empty' else BLOCK)
    monkeypatch.setattr(pf.intraday_delta, 'persist_delivered_state', lambda *a: pytest.fail('cursor'))
    telegram = []
    monkeypatch.setattr(pf, 'cosend_telegram', lambda *a, **k: (not telegram.append(a), 'ok'))
    if case == 'offline':
        for name in ('send_wechat', 'cosend_telegram'):
            monkeypatch.setattr(pf, name, lambda *a, **k: (False, 'offline'))
    if case == 'unpublished':
        monkeypatch.setattr(pf, 'data_plane_only', lambda: True)
        monkeypatch.setattr(pf, 'publish_data_plane', lambda *a, **k: ('unavailable', False, None))

    def submit():
        return run_main('UNTRUSTED', context_id='wrong' if case == 'stale' else ctx['context_id'],
                        ctx=ctx, data_only=True)

    rc, out = submit()
    if case != 'ok':
        assert rc == 2 and not sent['messages'] and not telegram
        return
    assert rc == 0 and out['mode'] == 'data_only' and out['status'] == 'warn'
    assert out['n_chars_model'] == 0 and out['narrative_status'] == 'failed'
    assert '**我的看法**' in sent['messages'][0] and '未能提供可靠判断' in sent['messages'][0]
    assert BLOCK in sent['messages'][0] and 'UNTRUSTED' not in sent['messages'][0]
    submit()
    assert len(sent['messages']) == len(telegram) == 1


@pytest.mark.parametrize('version', [None, 1, 9])
def test_archived_intraday_cannot_publish_prose(run_main, sent, version):
    from datetime import datetime, timezone

    ctx = _ctx(generated_at=datetime.now(timezone.utc).isoformat(),
               delivery_mode='full_delta', heartbeat={'slot': '23:00'})
    if version is not None:
        ctx['prose_claims_version'] = version
    rc, out = run_main(PROSE, context_id=ctx['context_id'], ctx=ctx)
    assert rc == 0 and out['mode'] == 'data_only'
    assert out['n_chars_model'] == 0 and len(sent['messages']) == 1
    assert BLOCK in sent['messages'][0] and PROSE not in sent['messages'][0]
