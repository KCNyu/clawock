"""The usage footer on delivered cron cards.

Covers the two halves separately: the formatter that has to match the approved
two-line reply footer, and the reader that takes a live cron turn's model/cost
out of the runtime's own task/session/transcript records. The card-level tests
then pin that a footer rides at the foot and that an absent one changes nothing.
"""
import json
import os
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from clawock.harness import brief_card, chat_card
from clawock.harness import run_usage
from clawock.providers import openclaw as provider

HKT = ZoneInfo('Asia/Hong_Kong')
NOW = int(datetime(2026, 10, 31, 12, 0, tzinfo=HKT).timestamp() * 1000)


def _paths(tmp_path):
    return provider.OpenClawPaths(
        binary='/opt/openclaw/bin/openclaw',
        home=tmp_path / 'openclaw',
        install_dir=None,
    )


def _state_db(paths):
    paths.state_db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(paths.state_db)
    conn.executescript(
        """
        CREATE TABLE cron_jobs (
            store_key TEXT NOT NULL, job_id TEXT NOT NULL, job_json TEXT NOT NULL,
            state_json TEXT NOT NULL, sort_order INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE TABLE cron_run_logs (
            store_key TEXT NOT NULL, job_id TEXT NOT NULL, seq INTEGER NOT NULL,
            ts INTEGER NOT NULL, entry_json TEXT NOT NULL
        );
        CREATE TABLE task_runs (
            task_id TEXT, runtime TEXT, status TEXT, child_session_key TEXT,
            source_id TEXT, started_at INTEGER, last_event_at INTEGER,
            created_at INTEGER
        );
        """
    )
    conn.execute(
        "INSERT INTO cron_jobs VALUES (?, ?, ?, ?, ?, ?)",
        ('store', 'job-1', '{}', '{}', 0, 1),
    )
    return conn


JOB = '盘前深度简报'


def _write_sessions(paths, *, session_id='sess-now', model='MiniMax-M3.1-Flash',
                    provider_id='minimax', context_tokens=None,
                    label=f'Cron: {JOB}', updated_at=None):
    paths.sessions_dir.mkdir(parents=True, exist_ok=True)
    entry = {'sessionId': session_id, 'model': model, 'modelProvider': provider_id,
             'label': label}
    if context_tokens is not None:
        entry['contextTokens'] = context_tokens
    if updated_at is not None:
        entry['updatedAt'] = updated_at
    (paths.sessions_dir / 'sessions.json').write_text(json.dumps({
        'agent:main:cron:job-1': entry,
    }))


def _write_transcript(paths, session_id, messages, *, header=None, mtime=None):
    paths.sessions_dir.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps({'type': 'session', 'id': session_id})]
    if header is not None:
        lines.append(json.dumps({
            'type': 'message', 'message': {'role': 'user', 'content': header}}))
    lines += [json.dumps({'type': 'message', 'message': message}) for message in messages]
    path = paths.sessions_dir / f'{session_id}.jsonl'
    path.write_text('\n'.join(lines) + '\n')
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def _assistant(*, model='MiniMax-M3.1-Flash', provider_id='minimax', input_tokens=0,
               output_tokens=0, cache_read=0, cache_write=0, total_tokens=0,
               cost=None):
    usage = {
        'input': input_tokens, 'output': output_tokens,
        'cacheRead': cache_read, 'cacheWrite': cache_write,
        'totalTokens': total_tokens,
    }
    if cost is not None:
        usage['cost'] = {
            'input': 0, 'output': 0, 'cacheRead': 0, 'cacheWrite': 0,
            'total': cost,
        }
    return {
        'role': 'assistant', 'model': model, 'provider': provider_id,
        'usage': usage,
    }


def _running_task(conn, *, started_at=NOW - 60_000):
    conn.execute(
        "INSERT INTO task_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ('task-1', 'cron', 'running', 'agent:main:cron:job-1', 'job-1',
         started_at, started_at, started_at),
    )
    conn.commit()


# ── formatter ────────────────────────────────────────────────────────────────

def test_footer_matches_the_two_line_reply_footer():
    block = chat_card.usage_footer(
        model='deepseek-flash', context_pct=27, turn_usd=0.0071,
        day_usd=2.81, cache_hit_pct=97)
    assert block == (
        '```text\n'
        'deepseek-flash  [██▊░░░░░░░] 27%\n'
        '↑0.0071$  Σ2.810$  hit 97%\n'
        '```'
    )


def test_footer_omits_pieces_the_runtime_could_not_prove():
    assert chat_card.usage_footer() == ''
    assert chat_card.usage_footer(model='deepseek-flash') == (
        '```text\ndeepseek-flash\n```')
    assert chat_card.usage_footer(
        model='deepseek-flash', turn_usd=None, day_usd=None, cache_hit_pct=None,
        context_pct=None) == '```text\ndeepseek-flash\n```'


def test_a_known_zero_stays_zero_but_a_missing_price_does_not():
    known_zero = chat_card.usage_footer(model='gpt-6-luna', turn_usd=0.0, day_usd=0.0)
    assert '↑0.0000$' in known_zero and 'Σ0.000$' in known_zero
    missing = chat_card.usage_footer(model='gpt-6-luna', turn_usd=None, day_usd=None)
    assert '↑' not in missing and 'Σ' not in missing


def test_meter_follows_the_template_width_and_partial_cell():
    assert chat_card.usage_meter(0) == '░░░░░░░░░░'
    assert chat_card.usage_meter(27) == '██▊░░░░░░░'
    assert chat_card.usage_meter(50) == '█████░░░░░'
    assert chat_card.usage_meter(100) == '██████████'
    assert chat_card.usage_meter(None) == ''


def test_append_adds_one_block_and_leaves_the_card_alone_without_one(monkeypatch):
    assert run_usage.append('card') == 'card'
    monkeypatch.setattr(run_usage, 'footer', lambda **_: '```text\nm\n```')
    assert run_usage.append('card\n') == 'card\n\n```text\nm\n```'


# ── live run reader ──────────────────────────────────────────────────────────

def test_current_run_reports_the_model_and_both_costs(tmp_path):
    paths = _paths(tmp_path)
    conn = _state_db(paths)
    _running_task(conn)
    _write_sessions(paths, context_tokens=1000)
    _write_transcript(paths, 'sess-now', [
        _assistant(cost=0.02, input_tokens=100, output_tokens=50,
                   cache_read=850, total_tokens=1000),
    ])
    _write_transcript(paths, 'sess-prev', [
        _assistant(cost=0.01, input_tokens=10, output_tokens=5,
                   cache_read=85, total_tokens=100),
    ])
    conn.execute(
        "INSERT INTO cron_run_logs VALUES (?, ?, ?, ?, ?)",
        ('store', 'job-1', 1, NOW - 3_600_000, json.dumps({
            'jobId': 'job-1', 'action': 'finished', 'status': 'ok',
            'runAtMs': NOW - 3_600_000, 'sessionId': 'sess-prev',
        })),
    )
    conn.commit()
    conn.close()

    usage = provider.current_cron_run_usage(paths=paths, now_ms=NOW)

    assert usage is not None
    assert usage.model == 'MiniMax-M3.1-Flash'
    assert usage.provider == 'minimax'
    assert usage.turn_usd == 0.02
    assert usage.day_usd == 0.03
    assert usage.cache_hit_pct == 89
    assert usage.context_pct == 95


def test_prior_run_without_a_price_makes_the_day_total_unknown(tmp_path):
    paths = _paths(tmp_path)
    conn = _state_db(paths)
    _running_task(conn)
    _write_sessions(paths, context_tokens=1000)
    _write_transcript(paths, 'sess-now', [_assistant(cost=0.02, input_tokens=100)])
    _write_transcript(paths, 'sess-prev', [_assistant(input_tokens=10)])
    conn.execute(
        "INSERT INTO cron_run_logs VALUES (?, ?, ?, ?, ?)",
        ('store', 'job-1', 1, NOW - 3_600_000, json.dumps({
            'action': 'finished', 'runAtMs': NOW - 3_600_000,
            'sessionId': 'sess-prev',
        })),
    )
    conn.commit()
    conn.close()

    usage = provider.current_cron_run_usage(paths=paths, now_ms=NOW)

    assert usage.turn_usd == 0.02
    assert usage.day_usd is None


def test_a_zero_priced_run_is_known_zero_not_missing(tmp_path):
    paths = _paths(tmp_path)
    conn = _state_db(paths)
    _running_task(conn)
    _write_sessions(paths, model='gpt-6-luna', provider_id='openai',
                    context_tokens=2000)
    _write_transcript(paths, 'sess-now', [
        _assistant(model='gpt-6-luna', provider_id='openai', cost=0,
                   input_tokens=100, output_tokens=50, cache_read=850,
                   total_tokens=1000),
    ])
    conn.commit()
    conn.close()

    usage = provider.current_cron_run_usage(paths=paths, now_ms=NOW)

    assert usage.model == 'gpt-6-luna'
    assert usage.turn_usd == 0.0
    assert usage.day_usd == 0.0
    assert usage.context_pct == 48


def test_context_window_falls_back_to_the_runtime_model_table(tmp_path):
    paths = _paths(tmp_path)
    conn = _state_db(paths)
    _running_task(conn)
    _write_sessions(paths, model='gpt-6-luna', provider_id='openai')
    paths.config_file.write_text(json.dumps({
        'models': {'providers': {'openai': {'models': [
            {'id': 'gpt-6-luna', 'contextWindow': 4000},
        ]}}},
    }))
    _write_transcript(paths, 'sess-now', [
        _assistant(model='gpt-6-luna', provider_id='openai', cost=0,
                   input_tokens=1000, total_tokens=1000),
    ])
    conn.commit()
    conn.close()

    usage = provider.current_cron_run_usage(paths=paths, now_ms=NOW)

    assert usage.context_pct == 25


def test_no_live_task_means_no_footer_data(tmp_path):
    paths = _paths(tmp_path)
    conn = _state_db(paths)
    conn.commit()
    conn.close()

    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW) is None


def test_a_stale_running_row_does_not_hide_the_live_one(tmp_path):
    paths = _paths(tmp_path)
    conn = _state_db(paths)
    _running_task(conn)
    conn.execute(
        "INSERT INTO task_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ('task-2', 'cron', 'running', 'agent:main:cron:job-2', 'job-2',
         NOW - 30_000, NOW - 30_000, NOW - 30_000),
    )
    _write_sessions(paths, context_tokens=1000)
    _write_transcript(paths, 'sess-now', [_assistant(cost=0.02, input_tokens=100)])
    conn.commit()
    conn.close()

    usage = provider.current_cron_run_usage(paths=paths, now_ms=NOW)

    assert usage is not None
    assert usage.model == 'MiniMax-M3.1-Flash'


def test_a_crashed_running_row_older_than_the_turn_budget_is_ignored(tmp_path):
    paths = _paths(tmp_path)
    conn = _state_db(paths)
    _running_task(conn, started_at=NOW - 2 * 60 * 60 * 1000)
    conn.commit()
    conn.close()

    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW) is None


def test_missing_runtime_tables_are_quiet(tmp_path):
    paths = _paths(tmp_path)
    paths.state_db.parent.mkdir(parents=True)
    sqlite3.connect(paths.state_db).close()

    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW) is None

# ── card composition ────────────────────────────────────────────────────────

# ── resolving the live turn while the session store has no session id ───────
# Measured live on 2026-11-02: during a cron turn the job's session-store entry
# is fresh but `sessionId` is null (the runtime records it at turn end), so the
# running `task_runs` row points at a session the store cannot name. The card
# then shipped without its footer. These pin the transcript path that fixes it.

def _live_turn(tmp_path, *, session_id=None, label=f'Cron: {JOB}',
               started_at=NOW - 60_000, mtime=None, header=f'[cron:job-1 {JOB}] 简报',
               running=True):
    paths = _paths(tmp_path)
    conn = _state_db(paths)
    if running:
        _running_task(conn)
    conn.commit()
    conn.close()
    _write_sessions(paths, session_id=session_id, label=label,
                    updated_at=started_at)
    _write_transcript(
        paths, 'sess-live',
        [_assistant(cost=0.02, input_tokens=100, output_tokens=50,
                    cache_read=850, total_tokens=1000)],
        header=header, mtime=(mtime if mtime is not None else (NOW - 5_000) / 1000))
    paths.config_file.write_text(json.dumps({
        'models': {'providers': {'minimax': {'models': [
            {'id': 'MiniMax-M3.1-Flash', 'contextWindow': 2000},
        ]}}},
    }))
    return paths


def test_the_live_turn_is_read_before_the_store_has_a_session_id(tmp_path):
    paths = _live_turn(tmp_path)

    usage = provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB)

    assert usage is not None
    assert usage.model == 'MiniMax-M3.1-Flash'
    assert usage.turn_usd == 0.02
    assert usage.day_usd == 0.02
    assert usage.cache_hit_pct == 89
    assert usage.context_pct == 48


def test_a_caller_that_names_no_job_does_not_adopt_a_transcript(tmp_path):
    paths = _live_turn(tmp_path)

    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW) is None


def test_a_saved_session_is_not_reused_by_a_manual_postflight(tmp_path):
    paths = _live_turn(tmp_path, session_id=None, running=False)
    # The turn is over: the runtime has filled the session id in.
    _write_sessions(paths, session_id='sess-saved', updated_at=NOW - 60_000)

    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB) is None


def test_a_transcript_for_another_job_is_not_adopted(tmp_path):
    paths = _live_turn(tmp_path, header='[cron:job-1 港股开盘报告] 报告')

    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB) is None


def test_an_old_transcript_is_not_the_live_turn(tmp_path):
    paths = _live_turn(tmp_path, mtime=(NOW - 20 * 60 * 1000) / 1000)

    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB) is None


def test_a_partially_written_transcript_still_reports_the_turn(tmp_path):
    paths = _live_turn(tmp_path)
    transcript = paths.sessions_dir / 'sess-live.jsonl'
    with transcript.open('a') as handle:
        handle.write('{"type": "message", "message": {"role": "assis')

    usage = provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB)

    assert usage is not None
    assert usage.turn_usd == 0.02


def test_footer_and_append_pass_the_job_name(monkeypatch):
    seen = []

    def fake_usage(**kwargs):
        seen.append(kwargs.get('job'))
        return None

    monkeypatch.setattr(run_usage.openclaw, 'current_cron_run_usage', fake_usage)

    assert run_usage.footer(job=JOB) == ''
    assert run_usage.append('card', job=JOB) == 'card'
    assert seen == [JOB, JOB]


def test_brief_card_puts_the_footer_at_its_foot(tmp_path, monkeypatch):
    monkeypatch.setattr(brief_card, 'WS', tmp_path)
    (tmp_path / 'memory' / '.tmp').mkdir(parents=True)
    (tmp_path / 'memory' / '.tmp' / 'brief-card-2026-10-31.txt').write_text('**card**\n')
    footer = '```text\ndeepseek-flash  [██▊░░░░░░░] 27%\n↑0.0071$  Σ2.810$  hit 97%\n```'

    card = brief_card.build_brief_card('2026-10-31', decision_packet={}, footer=footer)

    assert card.startswith('**card**')
    assert card.endswith(footer)
    assert brief_card.build_brief_card(
        '2026-10-31', decision_packet={}, footer='') == card[: -len(footer) - 2]


def test_named_job_never_falls_back_to_another_running_job(tmp_path):
    paths = _paths(tmp_path)
    conn = _state_db(paths)
    _running_task(conn)
    conn.close()
    _write_sessions(paths, label='Cron: other job')
    _write_transcript(paths, 'sess-now', [_assistant(cost=0.7)])
    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB) is None
    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW).turn_usd == 0.7


def test_named_job_retains_its_own_running_task_fallback(tmp_path):
    paths = _paths(tmp_path)
    conn = _state_db(paths)
    _running_task(conn)
    conn.close()
    _write_sessions(paths)
    _write_transcript(paths, 'sess-now', [_assistant(cost=0.7)])
    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB).turn_usd == 0.7


def test_live_transcript_must_match_job_id_as_well_as_name(tmp_path):
    paths = _live_turn(tmp_path, header=f'[cron:other-id {JOB}] brief')
    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB) is None


def test_recent_previous_run_is_not_the_new_turn(tmp_path):
    paths = _live_turn(tmp_path, mtime=(NOW - 120_000) / 1000)
    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB) is None


def test_a_long_running_turn_with_recent_writes_still_has_usage(tmp_path):
    paths = _live_turn(tmp_path, started_at=NOW - 25 * 60_000)
    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB).turn_usd == 0.02


def _jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(record) + '\n' for record in records))


def _native_codex_turn(paths, session_id, *, started_at, rates=True):
    config = json.loads(paths.config_file.read_text())
    openai = {'id': 'gpt-6-luna', 'contextWindow': 1000}
    if rates:
        openai['cost'] = {'input': 1, 'cacheRead': 0.1, 'cacheWrite': 0, 'output': 2}
    config['models']['providers']['openai'] = {'models': [openai]}
    paths.config_file.write_text(json.dumps(config))
    thread_id = 'd41d8cd9-8f00-4000-8000-000000000001'
    turn_id = 'matched-turn'
    started = datetime.fromtimestamp(started_at / 1000, tz=HKT)
    event = {
        'traceSchema': 'openclaw-trajectory', 'source': 'runtime',
        'type': 'prompt.submitted', 'ts': started.isoformat(),
        'sessionId': session_id, 'provider': 'openai', 'modelId': 'gpt-6-luna',
        'data': {'threadId': thread_id, 'turnId': turn_id},
    }
    trajectory = paths.sessions_dir / f'{session_id}.trajectory.jsonl'
    _jsonl(trajectory, [event, event])
    os.utime(trajectory, ((NOW - 1_000) / 1000,) * 2)

    def task(kind, identifier):
        return {'type': 'event_msg', 'payload': {'type': kind, 'turn_id': identifier}}

    def tokens(total, last):
        def buckets(counts):
            return dict(zip(('input_tokens', 'cached_input_tokens', 'output_tokens'),
                            counts, strict=True))

        return {'type': 'event_msg', 'payload': {'type': 'token_count', 'info': {
            'total_token_usage': buckets(total), 'last_token_usage': buckets(last),
        }}}

    first = tokens((1200, 560, 120), (200, 60, 20))
    _jsonl(paths.sessions_dir.parent / 'agent' / 'codex-home' / 'sessions'
           / started.strftime('%Y/%m/%d') / f'rollout-test-{thread_id}.jsonl', [
               {'type': 'session_meta', 'payload': {'id': thread_id}},
               task('task_started', 'earlier-turn'),
               tokens((1000, 500, 100), (1000, 500, 100)),
               task('task_complete', 'earlier-turn'),
               task('task_started', turn_id),
               {'type': 'turn_context', 'payload': {'turn_id': turn_id, 'model': 'gpt-6-luna'}},
               first, first,
               tokens((1500, 760, 130), (300, 200, 10)),
           ])


def test_live_codex_fallback_prices_usage_before_the_transcript_mirror(tmp_path):
    paths = _live_turn(tmp_path, started_at=NOW - 25 * 60_000)
    _write_transcript(paths, 'sess-live', [
        _assistant(input_tokens=100, cost=0.02),
        {**_assistant(cost=0), 'stopReason': 'error'},
    ], header=f'[cron:job-1 {JOB}] brief', mtime=(NOW - 20 * 60_000) / 1000)
    _native_codex_turn(paths, 'sess-live', started_at=NOW - 19 * 60_000)

    usage = provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB)

    assert usage.model == 'gpt-6-luna'
    assert usage.context_pct == 30
    assert usage.cache_hit_pct == 43
    # Two Codex calls spent $0.000326 at the configured rates. The Pi call
    # keeps its own transcript cost, with no charge for the failed fallback.
    assert usage.turn_usd == 0.020326
    assert usage.day_usd == 0.020326


def test_native_codex_cost_is_unknown_without_a_configured_price(tmp_path):
    paths = _live_turn(tmp_path)
    _write_transcript(paths, 'sess-live', [
        {**_assistant(cost=0), 'stopReason': 'error'},
    ], header=f'[cron:job-1 {JOB}] brief', mtime=(NOW - 5_000) / 1000)
    _native_codex_turn(paths, 'sess-live', started_at=NOW - 30_000, rates=False)

    usage = provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB)

    assert usage.model == 'gpt-6-luna'
    assert usage.turn_usd is None
    assert usage.day_usd is None


def test_day_total_prices_a_finished_codex_run_without_counting_the_mirror(tmp_path):
    paths = _live_turn(tmp_path)
    native_started = NOW - 3_600_000
    _native_codex_turn(paths, 'sess-prev', started_at=native_started)
    _write_transcript(paths, 'sess-prev', [
        {**_assistant(model='gpt-6-luna', provider_id='openai', input_tokens=100, cost=0),
         '__openclaw': {'mirrorOrigin': 'codex-app-server'}},
    ])
    with sqlite3.connect(paths.state_db) as conn:
        conn.execute(
            "INSERT INTO cron_run_logs VALUES (?, ?, ?, ?, ?)",
            ('store', 'job-1', 1, native_started, json.dumps({
                'action': 'finished', 'runAtMs': native_started, 'sessionId': 'sess-prev',
            })),
        )

    usage = provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB)

    assert usage.model == 'MiniMax-M3.1-Flash'
    assert usage.turn_usd == 0.02
    assert usage.day_usd == 0.020326


def test_failed_attempt_does_not_supply_the_live_models_identity(tmp_path):
    paths = _live_turn(tmp_path)
    _write_transcript(paths, 'sess-live', [
        {**_assistant(cost=0), 'stopReason': 'error'},
    ], header=f'[cron:job-1 {JOB}] brief')

    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB) is None


def test_postflight_keeps_observed_token_counts_in_local_log(tmp_path, monkeypatch):
    from clawock.harness import run_usage
    from clawock.providers import openclaw

    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(tmp_path))
    sample = openclaw.RunUsage('model', 'provider', None, None, None, None, prompt_tokens=1536)
    monkeypatch.setattr(openclaw, 'current_cron_run_usage', lambda **kwargs: sample)
    run_usage.footer(job='brief')

    path = tmp_path / 'logs/cron-context-usage.log'
    row = json.loads(path.read_text())
    assert row['prompt_tokens'] == 1536
    assert row['job'] == 'brief'


def test_live_usage_reads_one_store_and_skips_task_lookup(tmp_path, monkeypatch):
    paths = _live_turn(tmp_path)
    reads, lookups = [], []
    read = provider._read_session_store
    monkeypatch.setattr(provider, "_read_session_store", lambda p: reads.append(p) or read(p))
    monkeypatch.setattr(provider, "_running_cron_tasks", lambda *a: lookups.append(a) or [])
    assert provider.current_cron_run_usage(paths=paths, now_ms=NOW, job=JOB).turn_usd == 0.02
    assert (len(reads), len(lookups)) == (1, 0)


def test_newest_matching_session_stops_header_reads(tmp_path, monkeypatch):
    paths = _live_turn(tmp_path)
    for i in range(10):
        _write_transcript(paths, f'old-{i}', [], header=f'[cron:job-1 {JOB}]',
                          mtime=(NOW - 10000 - i) / 1000)
    _write_transcript(paths, 'other', [], header=f'[cron:job-2 {JOB}]',
                      mtime=(NOW - 1000) / 1000)
    read = provider._cron_turn_header
    seen = []
    monkeypatch.setattr(provider, '_cron_turn_header', lambda p: seen.append(p.stem) or read(p))
    live = provider._live_cron_transcript(paths, JOB, NOW, job_id='job-1', started_at=NOW-60000)
    assert live[1].stem == 'sess-live'
    assert len(seen) == 2
