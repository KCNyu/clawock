"""Review gate, persistence, real-data audit, and the installed-bundle boundary."""
from datetime import date
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'ops/host'))


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'ops/host' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def isolate_cron_from_host_memory(tmp_path, monkeypatch):
    monkeypatch.setenv('SHARED_MEMORY_SKILL_DIR', str(tmp_path / 'no-host-skill'))
    monkeypatch.setenv('SHARED_MEMORY_DIR', str(tmp_path / 'store'))
    monkeypatch.setenv('SHARED_MEMORY_STATE', str(tmp_path / 'state'))


gate = load('review_dreaming')
dreams = load('review_dreams')


def candidate(text, line=1, source='memory/example.md'):
    return (f'## Promoted From Short-Term Memory (2026-10-26)\n\n'
            f'<!-- openclaw-memory-promotion:memory:{source}:{line}:{line} -->\n'
            f'- {text} [score=0.99 source={source}:{line}-{line}]\n')


def receipt(entry):
    return {'sha256': entry['sha256'], 'reviewer': 'test reviewer',
            'rationale': 'Verified reusable lesson against its source', 'durable': True,
            'reviewed_on': date.today().isoformat(),
            'conclusion': 'Read the source before treating a summary as independent evidence.'}


@pytest.mark.parametrize('text,reason', [
    ('layout: default title: brief description: text', 'front_matter'),
    ('今天做什么: <div class="brief-card">', 'html'),
    ('178.1 卖 40 股，恒科昨天收在 4045.91', 'price_or_position'),
    ('今天在 191.7 卖出', 'dated_fact'),
    ('派发任务 id /root/tools/example DONE', 'internal_metadata'),
    ('npm `clawock-dsh@0.4.1`', 'command_like'),
])
def test_contamination_is_rejected_even_with_approval(text, reason):
    raw = candidate(text)
    entry = gate.extract(raw)[1][0]
    with pytest.raises(ValueError):
        gate.validate_batch(raw)
    cleaned, rows = gate.review(raw, approvals={entry['key']: receipt(entry)})
    assert rows[0]['decision'] == 'rejected'
    assert reason in rows[0]['reasons']
    assert text not in cleaned
    assert entry['marker'] not in cleaned
    assert gate.review(cleaned, raw)[0] == cleaned
    gate.validate_batch(cleaned)


def test_same_source_cannot_supply_two_promotions():
    raw = candidate('Verify source identity.') + candidate('Check independent evidence.', 2)
    with pytest.raises(ValueError, match='duplicate_sources'):
        gate.validate_batch(raw)
    entries = gate.extract(raw)[1]
    clean, rows = gate.review('', raw, {e['key']: receipt(e) for e in entries})
    assert [r['decision'] for r in rows] == ['approved', 'rejected']
    assert clean.count('- Source:') == 1
    # A subsequent batch cannot count the same source again either.
    newer = candidate('A different lesson.', 3)
    entry = gate.extract(newer)[1][0]
    clean2, rows = gate.review(clean, newer, {entry['key']: receipt(entry)})
    assert clean2 == clean and rows[0]['decision'] == 'rejected'


def test_pending_is_not_approval_and_approved_text_is_permanent():
    manual = '# Memory\n\n## User preferences\nKeep these exact bytes.\n'
    raw = candidate('Verify source identity.')
    clean, rows = gate.review(manual, raw)
    assert clean == manual and rows[0]['decision'] == 'pending'
    entry = rows[0]
    approved, _ = gate.review(manual, raw, {entry['key']: receipt(entry)})
    assert approved.startswith(manual)
    assert not gate.SECTION.search(approved)
    assert 'SHA256 ' + entry['sha256'] in approved
    assert gate.review(approved, raw)[0] == approved
    # Simulate removal of every dated promotion section by upstream budget compaction.
    assert gate.extract(approved + candidate('Unreviewed future data.', 8))[0] == approved


def test_bad_or_stale_receipt_fails_closed():
    raw = candidate('Verify source identity.')
    entry = gate.extract(raw)[1][0]
    for changes in ({'sha256': 'stale'}, {'reviewed_on': '2000-01-01'},
                    {'conclusion': '<div>bad</div>'}, {'durable': False}):
        with pytest.raises(ValueError):
            gate.review('', raw, {entry['key']: {**receipt(entry), **changes}})


def test_legacy_pending_survives_rerun_and_can_be_reviewed(tmp_path):
    path = tmp_path / 'MEMORY.md'
    path.write_text('# Manual\n\n' + candidate('Verify source identity.'))
    command = [sys.executable, str(ROOT / 'ops/host/review_dreaming.py'), '--workspace', str(tmp_path)]
    subprocess.run(command, check=True, capture_output=True)
    assert path.read_text() == '# Manual\n\n'
    pending = (tmp_path / 'memory/.dreams/legacy-promotion-candidates.md').read_text()
    entry = gate.extract(pending)[1][0]
    (tmp_path / 'memory/.dreams/promotion-approvals.json').write_text(json.dumps({entry['key']: receipt(entry)}))
    subprocess.run(command, check=True, capture_output=True)
    once = path.read_text()
    assert receipt(entry)['conclusion'] in once
    subprocess.run(command, check=True, capture_output=True)
    assert path.read_text() == once


def test_unknown_structure_is_not_silently_removed():
    with pytest.raises(ValueError, match='structure'):
        gate.review(candidate('Good.') + '\nUnrelated human paragraph.\n')



def diary(*entries):
    body = '\n\n---\n\n'.join(
        f'*November {i + 1}, 2026 at 3:00 AM GMT+8*\n\n{text}' for i, text in enumerate(entries))
    return ('# Dream Diary\n\n<!-- openclaw:dreaming:diary:start -->\n\n---\n\n'
            + body + '\n\n<!-- openclaw:dreaming:diary:end -->\n')


def test_dreams_bootstrap_grandfathers_existing_bytes(tmp_path):
    original = diary('Old entry with a price 123.4.', 'Old second entry.')
    path = tmp_path / 'DREAMS.md'
    path.write_text(original)
    command = [sys.executable, str(ROOT / 'ops/host/review_dreams.py'), '--workspace', str(tmp_path)]
    subprocess.run(command, check=True, capture_output=True)
    assert path.read_text() == original
    ledger = json.loads((tmp_path / 'memory/.dreams/dreams-review.json').read_text())
    assert len(ledger['entries']) == 2
    assert {row['status'] for row in ledger['entries'].values()} == {'grandfathered'}
    subprocess.run(command + ['--check'], check=True, capture_output=True)


def test_dreams_new_entry_is_quarantined_until_a_hash_bound_receipt(tmp_path):
    path = tmp_path / 'DREAMS.md'
    path.write_text(diary('Old entry.'))
    command = [sys.executable, str(ROOT / 'ops/host/review_dreams.py'), '--workspace', str(tmp_path)]
    subprocess.run(command, check=True, capture_output=True)
    text = path.read_text().replace(
        '<!-- openclaw:dreaming:diary:end -->',
        '*November 9, 2026 at 3:00 AM GMT+8*\n\nA clean new entry.\n\n'
        '<!-- openclaw:dreaming:diary:end -->')
    path.write_text(text)
    subprocess.run(command, check=True, capture_output=True)
    assert 'A clean new entry.' not in path.read_text()
    rows = [json.loads(line) for line in
            (tmp_path / 'memory/.dreams/dreams-quarantine.jsonl').read_text().splitlines()]
    assert rows[-1]['reasons'] == ['unreviewed']
    subprocess.run(command + ['--check'], check=True, capture_output=True)
    subprocess.run(command + ['--approve', rows[-1]['sha256'], '--reviewer', 'test',
                              '--rationale', 'checked no transient data'],
                   check=True, capture_output=True)
    subprocess.run(command, check=True, capture_output=True)
    assert 'A clean new entry.' in path.read_text()
    subprocess.run(command + ['--check'], check=True, capture_output=True)

    private = tmp_path / 'memory/.dreams'
    assert not (private / 'dreams-approvals.json').exists()
    ledger = json.loads((private / 'dreams-review.json').read_text())
    approval = ledger['entries'][rows[-1]['sha256']]
    assert approval['status'] == 'approved'
    assert approval['reviewer'] == 'test'
    assert len(approval['content_sha256']) == 64

    approved_text = path.read_text()
    path.write_text(approved_text.replace('A clean new entry.', 'A CLEAN new entry.'))
    check = subprocess.run(command + ['--check'], capture_output=True, text=True)
    assert check.returncode == 1
    assert 'unreviewed DREAMS entry' in check.stderr


def test_dreams_contaminated_entry_cannot_be_approved(tmp_path):
    path = tmp_path / 'DREAMS.md'
    path.write_text(diary('Old entry.'))
    command = [sys.executable, str(ROOT / 'ops/host/review_dreams.py'), '--workspace', str(tmp_path)]
    subprocess.run(command, check=True, capture_output=True)
    path.write_text(path.read_text().replace(
        '<!-- openclaw:dreaming:diary:end -->',
        '*November 9, 2026 at 3:00 AM GMT+8*\n\n今天在 191.7 卖出 40 股。\n\n'
        '<!-- openclaw:dreaming:diary:end -->'))
    subprocess.run(command, check=True, capture_output=True)
    row = json.loads((tmp_path / 'memory/.dreams/dreams-quarantine.jsonl').read_text().splitlines()[-1])
    assert 'price_or_position' in row['reasons'] or 'dated_fact' in row['reasons']
    failed = subprocess.run(command + ['--approve', row['sha256'], '--reviewer', 'test',
                                       '--rationale', 'bad'], capture_output=True, text=True)
    assert failed.returncode != 0
    assert 'contamination' in failed.stderr


def test_unsafe_promotion_source_is_rejected_without_raising():
    raw = candidate('A reusable lesson.').replace('memory/example.md', '../outside.md')
    clean, rows = gate.review('# Memory\n', raw)
    assert clean == '# Memory\n'
    assert rows[0]['decision'] == 'rejected' and 'unsafe_source' in rows[0]['reasons']



def _local_projection_trial(tmp_path, *, memory_ok=True, dreams_ok=True):
    ws = tmp_path / 'ws'
    host = ws / 'ops/host'
    host.mkdir(parents=True)
    (ws / 'MEMORY.md').write_text('# Memory\n')
    (ws / 'DREAMS.md').write_text('# Dream Diary\n')
    (ws / 'OTHER.md').write_text('another writer\n')
    (host / 'commit_dreaming.sh').write_text((ROOT / 'ops/host/commit_dreaming.sh').read_text())
    (host / 'promote_dreaming.py').write_text(
        'from pathlib import Path\nPath("MEMORY.md").write_text("# Memory\\n\\n## Promoted\\n")\n'
        if memory_ok else 'raise SystemExit(1)\n')
    (host / 'review_dreaming.py').write_text('raise SystemExit(0)\n')
    (host / 'review_dreaming_llm.py').write_text('raise SystemExit(0)\n')
    (host / 'review_narrative_llm.py').write_text('raise SystemExit(0)\n')
    (host / 'record_dreaming_health.py').write_text('raise SystemExit(0)\n')
    (host / 'review_dreams.py').write_text(
        'import sys\nfrom pathlib import Path\n'
        'if "--check" not in sys.argv:\n'
        '    Path("DREAMS.md").write_text("# Dream Diary\\n\\n- new diary line\\n")\n'
        if dreams_ok else 'raise SystemExit(1)\n')
    subprocess.run(['git', 'init', '-q'], cwd=ws, check=True)
    subprocess.run(['git', 'add', 'OTHER.md'], cwd=ws, check=True)
    env = {**os.environ, 'DREAMING_WORKSPACE': str(ws),
           'SHARED_MEMORY_SKILL_DIR': str(tmp_path / 'disabled-intake'),
           'SHARED_MEMORY_DIR': str(tmp_path / 'store')}
    return ws, env


@pytest.mark.parametrize('memory_ok,dreams_ok', [(True, True), (True, False), (False, True), (False, False)])
def test_nightly_projections_are_independent_and_stay_local(tmp_path, memory_ok, dreams_ok):
    ws, env = _local_projection_trial(tmp_path, memory_ok=memory_ok, dreams_ok=dreams_ok)
    proc = subprocess.run(['bash', str(ws / 'ops/host/commit_dreaming.sh')], cwd=ws,
                          env=env, capture_output=True, text=True)
    assert (proc.returncode == 0) == (memory_ok and dreams_ok), proc.stderr + proc.stdout
    assert ('## Promoted' in (ws / 'MEMORY.md').read_text()) is memory_ok
    assert ('new diary line' in (ws / 'DREAMS.md').read_text()) is dreams_ok
    staged = subprocess.check_output(['git', 'diff', '--cached', '--name-only'], cwd=ws, text=True)
    assert staged.splitlines() == ['OTHER.md']
    assert subprocess.run(['git', 'rev-parse', '--verify', 'HEAD'], cwd=ws, capture_output=True).returncode != 0


def test_pause_leaves_both_views_byte_identical(tmp_path):
    ws, env = _local_projection_trial(tmp_path)
    subprocess.run(['bash', str(ws / 'ops/host/commit_dreaming.sh')], cwd=ws,
                   env={**env, 'DREAMING_REVIEW_PAUSED': '1'}, check=True)
    assert (ws / 'MEMORY.md').read_text() == '# Memory\n'
    assert (ws / 'DREAMS.md').read_text() == '# Dream Diary\n'


def audit_text():
    target = os.environ.get('DREAMING_AUDIT_MEMORY')
    if not target:
        pytest.skip('Set DREAMING_AUDIT_MEMORY for private real-data before/after verification')
    return Path(target).read_text()


def test_real_promotion_sections_have_no_format_or_transient_content():
    assert not [(e['key'], gate.reasons(e['text'])) for e in gate.extract(audit_text())[1]
                if gate.reasons(e['text'])]


def test_real_batch_has_no_duplicate_sources():
    sources = [e['source'] for e in gate.extract(audit_text())[1]]
    assert len(sources) == len(set(sources))


def test_real_upstream_budget_compaction_preserves_reviewed_conclusion():
    raw = candidate('Verify source identity.')
    entry = gate.extract(raw)[1][0]
    permanent, _ = gate.review('# Manual\n', raw, {entry['key']: receipt(entry)})
    original = (ROOT / 'tests/fixtures/openclaw_memory_compaction.js').read_text()
    script = original + '\nconsole.log(JSON.stringify(compactMemoryForBudget(' + json.dumps({
        'existingMemory': permanent + candidate('Old unreviewed content.', 2),
        'newSection': 'x' * 10001, 'budgetChars': 10000,
    }) + ')));'
    result = subprocess.run(['node', '--input-type=module'], input=script,
                            text=True, capture_output=True, check=True)
    compacted = json.loads(result.stdout)
    assert compacted['droppedDates'] == ['2026-10-26']
    assert receipt(entry)['conclusion'] in compacted['compacted']
    assert entry['marker'] in compacted['compacted']
    assert 'Old unreviewed content.' not in compacted['compacted']


def test_old_rejected_receipts_migrate_privately_and_never_return(tmp_path):
    raw = candidate('今天买入 40 股')
    entry = gate.extract(raw)[1][0]
    manual = '# Memory\n\n## Preferences\nKeep my wording.\n'
    old = manual + '\n' + gate.HEADING + '\n\n' + entry['marker'] + (
        '\n- Rejected candidate; see private review ledger.\n')
    path = tmp_path / 'MEMORY.md'
    path.write_text(old)
    private = tmp_path / 'memory/.dreams'
    private.mkdir(parents=True)
    (private / 'promotion-candidates.md').write_text(raw)
    command = [sys.executable, str(ROOT / 'ops/host/review_dreaming.py'), '--workspace', str(tmp_path)]
    subprocess.run(command, check=True, capture_output=True)
    assert path.read_text() == manual
    archives = list(private.glob('review-*.json'))
    ledger = json.loads(archives[0].read_text())
    assert ledger['memory_before'] == old
    assert ledger['results'][0]['decision'] == 'rejected'
    assert archives[0].stat().st_mode & 0o777 == 0o600
    for _ in range(3):
        subprocess.run(command, check=True, capture_output=True)
        assert path.read_text() == manual
    assert len(list(private.glob('review-*.json'))) == 2
    subprocess.run(command + ['--check'], check=True, capture_output=True)


def test_migration_preserves_approved_and_human_sections():
    raw = candidate('Verify source identity.')
    entry = gate.extract(raw)[1][0]
    approved, _ = gate.review('# Memory\n', raw, {entry['key']: receipt(entry)})
    rejected = gate.extract(candidate('今天买入 40 股', 2))[1][0]
    old = approved + rejected['marker'] + '\n- Rejected candidate; see private review ledger.\n'
    clean = gate.clean_rejected_receipts(old)
    assert clean == approved
    human = '\n## Human notes\n- Rejected candidate; see private review ledger.\n'
    assert gate.clean_rejected_receipts(approved + human) == approved + human
    newer = candidate('Check primary evidence.', 3, 'memory/other.md')
    other = gate.extract(newer)[1][0]
    result, _ = gate.review(clean, newer, {other['key']: receipt(other)})
    assert result.count(gate.HEADING) == 1
    assert result.count('- Source:') == 2


def test_receipt_only_migration_keeps_a_private_before_image(tmp_path):
    entry = gate.extract(candidate('今天买入 40 股'))[1][0]
    original = '# Memory\n\n' + gate.HEADING + '\n\n' + entry['marker'] + (
        '\n- Rejected candidate; see private review ledger.\n')
    path = tmp_path / 'MEMORY.md'
    path.write_text(original)
    command = [sys.executable, str(ROOT / 'ops/host/review_dreaming.py'), '--workspace', str(tmp_path)]
    assert subprocess.run(command + ['--check'], capture_output=True).returncode != 0
    subprocess.run(command, check=True, capture_output=True)
    assert path.read_text() == '# Memory\n'
    archives = list((tmp_path / 'memory/.dreams').glob('review-*.json'))
    assert len(archives) == 1
    assert json.loads(archives[0].read_text())['memory_before'] == original
    subprocess.run(command, check=True, capture_output=True)
    assert len(list((tmp_path / 'memory/.dreams').glob('review-*.json'))) == 1


def test_near_match_is_human_prose_not_a_generated_receipt():
    entry = gate.extract(candidate('今天买入 40 股'))[1][0]
    text = gate.HEADING + '\n\n' + entry['marker'] + (
        '\n- Rejected candidate; see private review ledger. Human annotation.\n')
    assert gate.clean_rejected_receipts(text) == text


def private_store(tmp_path):
    store = tmp_path / 'store'
    store.mkdir()
    (store / 'project-private.md').write_text(
        '---\nname: project-private\ndescription: "private evidence"\nmetadata:\n'
        '  type: project\n  scope: engineering\n  publish: private\n---\n\n'
        'The private evidence line says this exact sentence is not for publication.\n')
    return store


def test_dreams_new_entry_copying_a_private_topic_is_quarantined(tmp_path):
    store = private_store(tmp_path)
    path = tmp_path / 'DREAMS.md'
    path.write_text(diary('Old entry.'))
    command = [sys.executable, str(ROOT / 'ops/host/review_dreams.py'),
               '--workspace', str(tmp_path), '--store', str(store)]
    subprocess.run(command, check=True, capture_output=True)
    path.write_text(path.read_text().replace(
        '<!-- openclaw:dreaming:diary:end -->',
        '*November 9, 2026 at 3:00 AM GMT+8*\n\nThe private evidence line says this exact '
        'sentence is not for publication.\n\n<!-- openclaw:dreaming:diary:end -->'))
    subprocess.run(command, check=True, capture_output=True)
    assert 'private evidence line' not in path.read_text()
    row = json.loads((tmp_path / 'memory/.dreams/dreams-quarantine.jsonl').read_text().splitlines()[-1])
    assert 'private_topic_copy:project-private' in row['reasons']
    failed = subprocess.run(command + ['--approve', row['sha256'], '--reviewer', 'test',
                                       '--rationale', 'it is only a rule'], capture_output=True, text=True)
    assert failed.returncode != 0
    assert 'private_topic_copy:project-private' in failed.stderr


def test_grandfathered_dreams_bytes_are_not_rewritten_by_the_source_check(tmp_path):
    store = private_store(tmp_path)
    original = diary('The private evidence line says this exact sentence is not for publication.')
    path = tmp_path / 'DREAMS.md'
    path.write_text(original)
    command = [sys.executable, str(ROOT / 'ops/host/review_dreams.py'),
               '--workspace', str(tmp_path), '--store', str(store)]
    subprocess.run(command, check=True, capture_output=True)
    assert path.read_text() == original
    subprocess.run(command + ['--check'], check=True, capture_output=True)


def test_legacy_writer_refuses_a_generated_projection(tmp_path):
    memory = tmp_path / 'MEMORY.md'
    memory.write_text('# Original projection\n')
    manifest = tmp_path / 'memory/.dreams/publish-manifest.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{}')
    before = memory.read_bytes()
    result = subprocess.run([sys.executable, str(ROOT / 'ops/host/review_dreaming.py'),
                             '--workspace', str(tmp_path)], capture_output=True, text=True)
    assert result.returncode != 0
    assert 'promote_dreaming.py' in result.stderr
    assert memory.read_bytes() == before


def test_numeric_candidate_requires_exact_ledger_field_and_revision(tmp_path):
    pool = gate.candidate_pool
    ledger = tmp_path / "portfolio.json"
    ledger.write_text('{"limits": {"budget": 12}, "flag": true}')
    binding = {"ledger": "portfolio", "pointer": "/limits/budget",
               "literal": "12", "sha256": pool.sha256(ledger.read_bytes())}
    text = "Use the review limit of 12"

    def route(bindings, grade="B"):
        return pool.outlet(text, source="ranking", grade=grade, wanted="public",
                           bindings=bindings, workspace=tmp_path)

    assert route([]) == "private"
    assert route([binding]) == "public"
    assert route([binding], "C") == "private"
    assert route([{**binding, "pointer": "/flag"}]) == "private"
    assert pool.outlet("Private access token: token-placeholder", source="distillation",
                       grade="B", wanted="private", bindings=[], workspace=tmp_path) == "rejected"
    ledger.write_text('{"limits": {"budget": 13}}')
    assert route([binding]) == "private"


def test_pool_deduplicates_approved_conclusion_across_sources(tmp_path):
    pool = gate.candidate_pool
    with pool.open_candidate(tmp_path, "Read the primary source") as row:
        pool.record_source(row, source="ranking", grade="B", source_sha256="a",
                           review_sha256="a", reviewer="reviewer", requested="public")
        row["result"] = {"outlet": "public", "topic": "example"}
    with pool.open_candidate(tmp_path, "Read  the PRIMARY source") as row:
        pool.record_source(row, source="distillation", grade="B", source_sha256="b",
                           review_sha256="b", reviewer="reviewer", requested="public")
        assert row["result"]["topic"] == "example"
        assert len(row["sources"]) == 2
    assert len(list((tmp_path / ".candidate-pool").glob("*.json"))) == 1


def test_store_narrative_rebuilds_from_baseline_and_exact_receipt(tmp_path):
    store = tmp_path / "store"
    store.mkdir()
    workspace = tmp_path / "workspace"
    private = workspace / "memory/.dreams"
    private.mkdir(parents=True)
    diary = workspace / "DREAMS.md"

    def view(body):
        return f"# Dream Diary\n\n{dreams.DIARY_START}\n\n{body}\n\n{dreams.DIARY_END}\n"

    original = view("*November 28, 2026 at 3:00 AM GMT+8*\n\nOriginal reviewed diary.")
    diary.write_text(original)
    dreams.review(workspace, store=store)
    raw = view("*November 29, 2026 at 3:00 AM GMT+8*\n\nVerify the source before summarizing.")
    (private / "narrative-candidates.md").write_text(raw)
    key = dreams.parse(raw)["entries"][0]["sha256"]
    dreams.store_projection(workspace, store, check=False)
    rendered = diary.read_text()
    assert rendered.startswith("# DREAMS.md\n\n## Dream Diary\n")
    assert "### *November 28" in rendered
    assert dreams.parse(rendered)["entries"] == dreams.parse(original)["entries"]
    dreams.approve_store(workspace, store, key, "reviewer", "Checked the source")
    expected = diary.read_bytes()
    assert b"Verify the source before summarizing." in expected
    diary.unlink()
    dreams.store_projection(workspace, store, check=False)
    dreams.store_projection(workspace, store, check=True)
    assert diary.read_bytes() == expected
    receipt = store / ".narrative" / f"{key}.json"
    changed = json.loads(receipt.read_text())
    changed["text"] += " changed"
    receipt.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="invalid reviewed narrative"):
        dreams.store_projection(workspace, store, check=True)


def test_store_narrative_same_day_entries_are_distinct_and_regeneration_is_idempotent(tmp_path):
    """One run stamps its light/REM/deep narratives with the same heading.

    Entries sharing a heading are different reviewed sources: they all render.
    Re-staging, re-running or rebuilding from the store never adds an entry, and
    only an identical body (a re-dream of the same text) collapses to one entry.
    """
    store = tmp_path / "store"
    store.mkdir()
    workspace = tmp_path / "workspace"
    private = workspace / "memory/.dreams"
    private.mkdir(parents=True)
    diary = workspace / "DREAMS.md"
    stamp = "*December 4, 2026 at 3:00 AM GMT+8*"

    def view(*blocks):
        return f"# Dream Diary\n\n{dreams.DIARY_START}\n\n" + "\n\n---\n\n".join(blocks) + f"\n\n{dreams.DIARY_END}\n"

    diary.write_text(view("*November 28, 2026 at 3:00 AM GMT+8*\n\nOriginal reviewed diary."))
    dreams.review(workspace, store=store)
    dreams.store_projection(workspace, store, check=False)
    bodies = ["Separate the local strength from the damaged side.",
              "Treat the boundary as a commitment rather than a hope."]
    raw = view(*[f"{stamp}\n\n{body}" for body in bodies], f"*December 5, 2026 at 3:00 AM GMT+8*\n\n{bodies[0]}")
    (private / "narrative-candidates.md").write_text(raw)
    dreams.store_projection(workspace, store, check=False)
    dreams.store_projection(workspace, store, check=False)  # same stage: no second intake
    entries = dreams.parse(raw)["entries"]
    quarantined = [json.loads(line)["sha256"]
                   for line in (private / "dreams-quarantine.jsonl").read_text().splitlines()]
    # The pool is content-addressed: the repeated body is not staged a second time.
    assert quarantined == [entry["sha256"] for entry in entries[:2]]
    for sha in quarantined:
        dreams.approve_store(workspace, store, sha, "reviewer", "Checked the source")

    rendered = diary.read_text()
    headings = [m.group(1) for m in dreams.ENTRY.finditer(rendered)]
    assert headings.count(stamp.strip("*")) == 2
    assert all(body in rendered for body in bodies)
    assert rendered.count(bodies[0]) == 1  # same body under a later stamp: one entry
    assert "December 5, 2026" not in rendered

    for _ in range(2):
        dreams.store_projection(workspace, store, check=False)
        dreams.store_projection(workspace, store, check=True)
        assert diary.read_text() == rendered
        assert len(dreams.parse(rendered)["entries"]) == 3  # legacy + two same-day


def test_store_narrative_stage_and_ordinal_labels_preserve_legacy_and_hashes(tmp_path):
    """Same-day entries get stage or ordinal suffixes while legacy entries and hashes stay stable."""
    store = tmp_path / "store"
    store.mkdir()
    workspace = tmp_path / "workspace"
    private = workspace / "memory/.dreams"
    private.mkdir(parents=True)
    diary = workspace / "DREAMS.md"

    def view(*blocks):
        return f"# Dream Diary\n\n{dreams.DIARY_START}\n\n" + "\n\n---\n\n".join(blocks) + f"\n\n{dreams.DIARY_END}\n"

    legacy_entries = [
        "*August 4, 2026 at 3:00 AM GMT+8*\n\nHistorical morning reflection.",
        "*August 4, 2026 at 3:00 AM GMT+8*\n\nHistorical evening reflection.",
    ]
    baseline = view(*legacy_entries)
    diary.write_text(baseline)
    dreams.review(workspace, store=store)
    dreams.store_projection(workspace, store, check=False)

    legacy_review = {
        "version": 1,
        "baseline_sha256": hashlib.sha256(baseline.encode()).hexdigest(),
        "entries": [
            {
                "ordinal": i,
                "date": "August 4, 2026 at 3:00 AM GMT+8",
                "sha256": hashlib.sha256(block.encode()).hexdigest(),
                "decision": "keep",
                "narrative": block.splitlines()[-1],
            }
            for i, block in enumerate(legacy_entries, 1)
        ],
    }
    (store / ".narrative/legacy-review.json").write_text(json.dumps(legacy_review))

    dec6 = "December 6, 2026 at 3:00 AM GMT+8"
    dec7 = "December 7, 2026 at 3:00 AM GMT+8"
    dec8 = "December 8, 2026 at 3:00 AM GMT+8"
    dec9 = "December 9, 2026 at 3:00 AM GMT+8"

    # Pre-existing unstaged single-day receipt without stage/ordinal metadata.
    single_text = f"*{dec6}*\n\nSingle unstaged historical store entry."
    single_key = dreams.digest(single_text)
    (store / ".narrative" / f"{single_key}.json").write_text(json.dumps({
        "status": "approved",
        "reviewer": "reviewer",
        "rationale": "existing receipt",
        "content_sha256": hashlib.sha256(single_text.encode()).hexdigest(),
        "text": single_text,
    }))

    # Three same-day unstaged entries (ordinal fallback 1/3..3/3), three staged entries
    # (light/rem/deep, supplied out of order), and three same-day same-stage deep entries.
    dec7_bodies = [
        "First unstaged reflection on evidence.",
        "Second unstaged reflection on patience.",
        "Third unstaged reflection on discipline.",
    ]
    dec8_staged = [
        ("deep", "Deep synthesis on structure."),
        ("light", "Light observation on cadence."),
        ("rem", "Quiet connection across sessions."),
    ]
    dec9_deep = [
        "First deep note on boundaries.",
        "Second deep note on clarity.",
        "Third deep note on restraint.",
    ]
    raw = view(
        *[f"*{dec7}*\n\n{body}" for body in dec7_bodies],
        *[f"*{dec8}*\n<!-- openclaw:dreaming:stage:{stage} -->\n\n{body}" for stage, body in dec8_staged],
        *[f"*{dec9} · deep*\n\n{body}" for body in dec9_deep],
    )
    (private / "narrative-candidates.md").write_text(raw)
    dreams.store_projection(workspace, store, check=False)

    quarantined = [json.loads(line) for line in (private / "dreams-quarantine.jsonl").read_text().splitlines()]
    assert len(quarantined) == 9
    for row in quarantined:
        dreams.approve_store(workspace, store, row["sha256"], "reviewer", "checked")

    rendered = diary.read_text()
    heading_lines = [line for line in rendered.splitlines() if line.startswith("### *")]

    # Legacy same-day entries and single unstaged store entry remain unchanged (no suffix).
    assert heading_lines[:3] == [
        "### *August 4, 2026 at 3:00 AM GMT+8*",
        "### *August 4, 2026 at 3:00 AM GMT+8*",
        f"### *{dec6}*",
    ]
    # Dec 7 unstaged multi-entry falls back to 1/3, 2/3, 3/3 in appearance order.
    assert heading_lines[3:6] == [
        f"### *{dec7} · 1/3*",
        f"### *{dec7} · 2/3*",
        f"### *{dec7} · 3/3*",
    ]
    # Dec 8 staged entries render in light -> rem -> deep order.
    assert heading_lines[6:9] == [
        f"### *{dec8} · light*",
        f"### *{dec8} · rem*",
        f"### *{dec8} · deep*",
    ]
    # Dec 9 same-day same-stage entries disambiguate with deep 1/3..3/3.
    assert heading_lines[9:12] == [
        f"### *{dec9} · deep 1/3*",
        f"### *{dec9} · deep 2/3*",
        f"### *{dec9} · deep 3/3*",
    ]

    # Bodies remain byte-for-byte intact and canonical hashes stay stable across display suffixes.
    for body in [*dec7_bodies, *(b for _, b in dec8_staged), *dec9_deep]:
        assert body in rendered
    parsed = dreams.parse(rendered)["entries"]
    assert len(parsed) == 12
    dec7_parsed = [e for e in parsed if e["date"] == dec7]
    assert [e["body"].splitlines()[0] for e in dec7_parsed] == dec7_bodies
    assert [e["ordinal"] for e in dec7_parsed] == [1, 2, 3]
    for e, body in zip(dec7_parsed, dec7_bodies):
        canonical_plain = f"*{dec7}*\n\n{body}"
        assert e["text"].startswith(canonical_plain)

    # Two consecutive rebuilds are byte-identical and pass --check.
    first_bytes = diary.read_bytes()
    for _ in range(2):
        dreams.store_projection(workspace, store, check=False)
        dreams.store_projection(workspace, store, check=True)
        assert diary.read_bytes() == first_bytes


def test_canonical_hash_stability_for_labeled_headings_and_invalid_store_metadata(tmp_path):
    """Display suffixes do not alter canonical digest or legacy receipt checks; bad metadata fails closed."""
    date_text = "December 7, 2026 at 3:00 AM GMT+8"
    body = "Keep display labels outside canonical hashes."
    plain = f"*{date_text}*\n\n{body}"
    variants = [
        plain,
        f"### *{date_text}*\n\n{body}",
        f"### *{date_text} · light*\n\n{body}",
        f"### *{date_text} · deep 2/3*\n\n{body}",
        f"### *{date_text} · 1/3*\n\n{body}",
        f"*{date_text}*\n<!-- openclaw:dreaming:stage:rem -->\n\n{body}",
    ]
    expected_sha = dreams.digest(plain)
    expected_exact = hashlib.sha256(plain.encode()).hexdigest()
    for variant in variants:
        entry = dreams.parse(f"{dreams.DIARY_START}\n{variant}\n{dreams.DIARY_END}")["entries"][0]
        assert entry["date"] == date_text
        assert entry["body"] == body
        assert entry["text"] == plain
        assert entry["sha256"] == expected_sha
        assert dreams.receipt_matches(entry, {"status": "approved", "content_sha256": expected_exact})

    # Legacy review ledger continues passing when a heading gains a display suffix,
    # and still rejects a modified body.
    ws = tmp_path / "legacy"
    ws.mkdir()
    dreams_path = ws / "DREAMS.md"
    dreams_path.write_text(f"# Dream Diary\n\n{dreams.DIARY_START}\n\n{plain}\n\n{dreams.DIARY_END}\n")
    dreams.review(ws)
    dreams_path.write_text(f"# Dream Diary\n\n{dreams.DIARY_START}\n\n### *{date_text} · 1/3*\n\n{body}\n\n{dreams.DIARY_END}\n")
    dreams.review(ws, check_only=True)
    assert not (ws / "memory/.dreams/dreams-quarantine.jsonl").exists()

    dreams_path.write_text(
        f"# Dream Diary\n\n{dreams.DIARY_START}\n\n### *{date_text} · 1/3*\n\n{body} altered\n\n{dreams.DIARY_END}\n"
    )
    with pytest.raises(ValueError, match="unreviewed DREAMS entry"):
        dreams.review(ws, check_only=True)

    # Store validation rejects invalid stage or ordinal values.
    store = tmp_path / "store"
    (store / ".narrative").mkdir(parents=True)
    baseline = f"# Dream Diary\n\n{dreams.DIARY_START}\n\n{dreams.DIARY_END}\n"
    (store / ".narrative/legacy").write_text(baseline)
    bad_ws = tmp_path / "bad_ws"
    (bad_ws / "memory/.dreams").mkdir(parents=True)
    (bad_ws / "DREAMS.md").write_text(baseline)
    receipt = {
        "status": "approved",
        "reviewer": "reviewer",
        "rationale": "checked",
        "content_sha256": expected_exact,
        "text": plain,
        "stage": "nap",
    }
    (store / ".narrative" / f"{expected_sha}.json").write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="invalid reviewed narrative"):
        dreams.store_projection(bad_ws, store, check=True)
    receipt["stage"] = "deep"
    receipt["ordinal"] = 0
    (store / ".narrative" / f"{expected_sha}.json").write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="invalid reviewed narrative"):
        dreams.store_projection(bad_ws, store, check=True)
