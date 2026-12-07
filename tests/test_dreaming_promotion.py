"""Reviewed dreaming candidates become public store topics and regenerate MEMORY.md."""
from datetime import date
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PROMOTE = ROOT / "ops/host/promote_dreaming.py"
PUBLISH = ROOT / "ops/host/shared-memory/scripts/publish.py"


def topic(slug, body, *, order=1, separator="false", publish="public"):
    return f"""---
name: {slug}
description: "{slug} hook"
metadata:
  type: feedback
  updated: 2026-11-07
  scope: memory
  salience: normal
  status: verified
  publish: {publish}
  agent: test
  order: {order}
  separator: {separator}
---

{body.rstrip()}
"""


def candidate(text, source="memory/2026-11-07.md", line=3):
    return (f"## Promoted From Short-Term Memory (2026-11-08)\n\n"
            f"<!-- openclaw-memory-promotion:memory:{source}:{line}:{line + 1} -->\n"
            f"- {text} [score=0.9 source={source}:{line}-{line + 1}]\n")


def key(source, line):
    return f"memory:{source}:{line}:{line + 1}"


def receipt(text, conclusion="Read the primary source before treating a summary as evidence."):
    import hashlib
    return {"sha256": hashlib.sha256(text.encode()).hexdigest(), "reviewer": "test reviewer",
            "rationale": "checked the source", "durable": True,
            "reviewed_on": date.today().isoformat(), "conclusion": conclusion}


def write_candidate(workspace, text, approval=True, conclusion=None):
    private = workspace / "memory/.dreams"
    private.mkdir(parents=True, exist_ok=True)
    (private / "promotion-candidates.md").write_text(candidate(text), encoding="utf-8")
    if approval:
        row = receipt(text, conclusion or receipt(text)["conclusion"])
        (private / "promotion-approvals.json").write_text(
            json.dumps({key("memory/2026-11-07.md", 3): row}), encoding="utf-8")


def memctl_stub(tmp_path):
    log = tmp_path / "memctl.log"
    script = tmp_path / "memctl"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "with open(os.environ['MEMCTL_LOG'], 'a', encoding='utf-8') as stream:\n"
        "    stream.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "raise SystemExit(0)\n", encoding="utf-8")
    script.chmod(0o755)
    return script, log


def make_store(tmp_path):
    store = tmp_path / "store"
    store.mkdir()
    (store / "MEMORY.md").write_text("# Shared memory index\n\n- `indexes/MEMORY-host.md` — host index\n", encoding="utf-8")
    (store / "indexes").mkdir()
    (store / "indexes/MEMORY-host.md").write_text(
        "# Host\n\n- `feedback-existing.md` — existing public section\n", encoding="utf-8")
    (store / "indexes/routes.tsv").write_text("*\tindexes/MEMORY-host.md\n", encoding="utf-8")
    (store / "feedback-existing.md").write_text(
        topic("feedback-existing", "## Existing\n\n- keep this section"), encoding="utf-8")
    return store


def make_workspace(tmp_path, store):
    workspace = tmp_path / "workspace"
    (workspace / "memory/.dreams").mkdir(parents=True)
    (workspace / "ops/host/shared-memory").mkdir(parents=True)
    subprocess.run([sys.executable, str(PUBLISH), "--write", "--repo", str(workspace),
                    "--store", str(store)], check=True, capture_output=True, text=True)
    return workspace


def run_promote(workspace, store, memctl, log, *extra, env_extra=None):
    env = {**os.environ, "SHARED_MEMORY_DIR": str(store),
           "SHARED_MEMORY_STATE": str(workspace.parent / "state"),
           "SHARED_MEMORY_MEMCTL": str(memctl), "MEMCTL_LOG": str(log)}
    env.update(env_extra or {})
    return subprocess.run([sys.executable, str(PROMOTE), "--workspace", str(workspace),
                           "--store", str(store), *extra],
                          capture_output=True, text=True, env=env)


def check_store(workspace, store):
    return subprocess.run([sys.executable, str(PUBLISH), "--check-store", "--repo", str(workspace),
                           "--store", str(store)], capture_output=True, text=True)


def calls(log):
    if not log.is_file():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]


def test_missing_local_projection_is_recreated_from_store(tmp_path):
    store = make_store(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    memctl, log = memctl_stub(tmp_path)

    result = run_promote(workspace, store, memctl, log)
    assert result.returncode == 0, result.stderr
    assert check_store(workspace, store).returncode == 0
    assert (workspace / "MEMORY.md").is_file()
    assert (workspace / "memory/.dreams/publish-manifest.json").is_file()


def test_promotion_writes_a_public_topic_and_regenerates_memory(tmp_path):
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    text = "Read the primary source before treating a summary as evidence."
    write_candidate(workspace, text)

    proc = run_promote(workspace, store, memctl, log)
    assert proc.returncode == 0, proc.stderr + proc.stdout

    path = store / "lessons-dreaming-2026-11-07-3-4.md"
    written = path.read_text(encoding="utf-8")
    assert "publish: public" in written
    assert "order: 2" in written
    assert "separator: true" in written
    assert "<!-- openclaw-memory-promotion:memory:memory/2026-11-07.md:3:4 -->" in written
    assert text in written
    assert "- Source: memory/2026-11-07.md:3-4 (reviewed " in written

    memory = (workspace / "MEMORY.md").read_text(encoding="utf-8")
    assert "## Existing" in memory
    assert "## Dreaming 晋升 2026-11-07（3-4）" in memory
    assert text in memory
    assert memory.count("## Existing") == 1

    checked = check_store(workspace, store)
    assert checked.returncode == 0, checked.stderr
    verbs = [row[0] for row in calls(log)]
    assert "snapshot" in verbs
    assert "verify" in verbs
    assert "doctor" in verbs


def test_the_same_candidate_twice_is_idempotent(tmp_path):
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    write_candidate(workspace, "Read the primary source before trusting a summary.")

    first = run_promote(workspace, store, memctl, log)
    assert first.returncode == 0, first.stderr + first.stdout
    topic_path = store / "lessons-dreaming-2026-11-07-3-4.md"
    before = ((workspace / "MEMORY.md").read_bytes(),
              (workspace / "memory/.dreams/publish-manifest.json").read_bytes(),
              topic_path.read_bytes(),
              sorted(path.name for path in store.glob("*.md")))

    second = run_promote(workspace, store, memctl, log)
    assert second.returncode == 0, second.stderr + second.stdout
    after = ((workspace / "MEMORY.md").read_bytes(),
             (workspace / "memory/.dreams/publish-manifest.json").read_bytes(),
             topic_path.read_bytes(),
             sorted(path.name for path in store.glob("*.md")))
    assert after == before
    assert "no approved candidates" in second.stdout


def test_unreviewed_candidate_writes_nothing_and_generates_nothing(tmp_path):
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    write_candidate(workspace, "Read the primary source before trusting a summary.", approval=False)
    before = ((workspace / "MEMORY.md").read_bytes(),
              sorted(path.name for path in store.glob("*.md")),
              len(calls(log)))

    proc = run_promote(workspace, store, memctl, log)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "no approved candidates" in proc.stdout
    after = ((workspace / "MEMORY.md").read_bytes(),
             sorted(path.name for path in store.glob("*.md")),
             len(calls(log)))
    assert after == before
    assert not (store / "lessons-dreaming-2026-11-07-3-4.md").exists()


def test_generation_failure_restores_the_previous_projection(tmp_path):
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    write_candidate(workspace, "Read the primary source before trusting a summary.")
    before_memory = (workspace / "MEMORY.md").read_bytes()
    manifest = workspace / "memory/.dreams/publish-manifest.json"
    before_manifest = manifest.read_bytes()

    broken = tmp_path / "broken_publish.py"
    broken.write_text(
        "#!/usr/bin/env python3\n"
        "import pathlib, sys\n"
        "repo = pathlib.Path(sys.argv[sys.argv.index('--repo') + 1])\n"
        "(repo / 'MEMORY.md').write_text('# broken projection\\n')\n"
        "print('publish: simulated write failure', file=sys.stderr)\n"
        "raise SystemExit(1)\n", encoding="utf-8")

    failed = run_promote(workspace, store, memctl, log, "--publish-script", str(broken))
    assert failed.returncode == 1
    assert "publish.py --write failed" in failed.stderr
    assert "restored MEMORY.md" in failed.stderr
    assert (workspace / "MEMORY.md").read_bytes() == before_memory
    assert manifest.read_bytes() == before_manifest
    topic_path = store / "lessons-dreaming-2026-11-07-3-4.md"
    assert topic_path.exists(), "the reviewed store write remains for a retry"

    retried = run_promote(workspace, store, memctl, log)
    assert retried.returncode == 0, retried.stderr + retried.stdout
    assert (workspace / "MEMORY.md").read_text(encoding="utf-8").count("## Existing") == 1
    assert "Read the primary source" in (workspace / "MEMORY.md").read_text(encoding="utf-8")
    checked = check_store(workspace, store)
    assert checked.returncode == 0, checked.stderr


def test_multiple_candidates_take_contiguous_orders(tmp_path):
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    private = workspace / "memory/.dreams"
    first = ("Verify the source before repeating a summary.", "memory/2026-11-07.md", 3)
    second = ("Keep the rollback copy until the new projection passes its check.", "memory/2026-11-06.md", 7)
    (private / "promotion-candidates.md").write_text(
        candidate(first[0], first[1], first[2]) + "\n" + candidate(second[0], second[1], second[2]),
        encoding="utf-8")
    approvals = {
        key(first[1], first[2]): receipt(first[0]),
        key(second[1], second[2]): receipt(second[0]),
    }
    (private / "promotion-approvals.json").write_text(json.dumps(approvals), encoding="utf-8")

    proc = run_promote(workspace, store, memctl, log)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    first_path = store / "lessons-dreaming-2026-11-07-3-4.md"
    second_path = store / "lessons-dreaming-2026-11-06-7-8.md"
    orders = []
    for path in (first_path, second_path):
        match = next(line for line in path.read_text(encoding="utf-8").splitlines()
                     if line.strip().startswith("order:"))
        orders.append(int(match.split(":", 1)[1]))
    assert sorted(orders) == [2, 3]
    checked = check_store(workspace, store)
    assert checked.returncode == 0, checked.stderr


def test_no_approved_candidates_still_validates_the_projection(tmp_path):
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    path = workspace / 'MEMORY.md'
    path.write_text(path.read_text() + '\n## Unreviewed manual addition\n')
    before = path.read_bytes()
    proc = run_promote(workspace, store, memctl, log)
    assert proc.returncode != 0, proc.stdout
    assert path.read_bytes() == before, 'refusal does not repair user data'
    assert len(list(store.glob('lessons-dreaming-*.md'))) == 0


def test_post_generation_doctor_failure_restores_projection(tmp_path):
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    memctl.write_text(
        "import pathlib, sys\n"
        f"p = pathlib.Path({str(workspace / 'MEMORY.md')!r})\n"
        "raise SystemExit(1 if sys.argv[1] == 'doctor' and '## Dreaming' in p.read_text() else 0)\n")
    write_candidate(workspace, 'Read the primary source before trusting a summary.')
    manifest = workspace / 'memory/.dreams/publish-manifest.json'
    before = ((workspace / 'MEMORY.md').read_bytes(), manifest.read_bytes())
    proc = run_promote(workspace, store, memctl, log)
    assert proc.returncode != 0
    assert ((workspace / 'MEMORY.md').read_bytes(), manifest.read_bytes()) == before


def test_promotion_refuses_a_concurrent_review_writer(tmp_path):
    import fcntl
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    write_candidate(workspace, 'Read the primary source before trusting a summary.')
    with (workspace / 'memory/.dreams/promotion-review.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        proc = run_promote(workspace, store, memctl, log)
    assert proc.returncode != 0
    assert 'lock' in proc.stderr.lower()
    assert not list(store.glob('lessons-dreaming-*.md'))


def test_existing_marker_does_not_hide_a_changed_candidate_hash(tmp_path):
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    write_candidate(workspace, 'Read the primary source before trusting a summary.')
    first = run_promote(workspace, store, memctl, log)
    assert first.returncode == 0, first.stderr
    write_candidate(workspace, 'A different candidate at the same source location.')
    second = run_promote(workspace, store, memctl, log)
    assert second.returncode != 0, second.stdout
    assert 'changed' in second.stderr


def test_real_memctl_promotion_and_replay_are_audited(tmp_path):
    """Exercise the real write owner/audit chain, not the historical memctl stub."""
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    scripts = ROOT / 'ops/host/shared-memory/scripts'
    memctl = scripts / 'memctl'
    home = tmp_path / 'home'
    (home / '.agents').mkdir(parents=True)
    (home / '.agents/AGENTS.md').write_text('Test guidance\n')
    (home / '.claude').mkdir()
    (home / '.claude/settings.json').write_text(json.dumps({'hooks': {
        'PostToolUse': [{'hooks': [{'command': str(scripts.parent / 'hooks/claude-hook.sh')}]}],
        'SessionStart': [{'hooks': [{'command': str(scripts.parent / 'hooks/claude-hook.sh')}]}],
    }}))
    wiring = tmp_path / 'wiring.json'
    wiring.write_text(json.dumps({'guidance': str(home / '.agents/AGENTS.md')}))
    env = {**os.environ, 'HOME': str(home), 'SHARED_MEMORY_DIR': str(store),
           'SHARED_MEMORY_STATE': str(tmp_path / 'state'), 'SHARED_MEMORY_WIRING': str(wiring),
           'SHARED_MEMORY_MEMCTL': str(memctl), 'MEMCTL_AGENT': 'test'}
    init = subprocess.run([sys.executable, str(memctl), 'init'], env=env, capture_output=True, text=True)
    assert init.returncode == 0, init.stderr
    write_candidate(workspace, 'Read the primary source before trusting a summary.')
    first = run_promote(workspace, store, memctl, tmp_path / 'unused.log', env_extra=env)
    assert first.returncode == 0, first.stderr + first.stdout
    before = {p.name: p.read_bytes() for p in store.glob('*.md')}
    ledger = (tmp_path / 'state/ledger.jsonl').read_bytes()
    second = run_promote(workspace, store, memctl, tmp_path / 'unused.log', env_extra=env)
    assert second.returncode == 0, second.stderr
    assert before == {p.name: p.read_bytes() for p in store.glob('*.md')}
    assert ledger == (tmp_path / 'state/ledger.jsonl').read_bytes()
    verify = subprocess.run([sys.executable, str(memctl), 'verify'], env=env, capture_output=True, text=True)
    assert verify.returncode == 0, verify.stdout + verify.stderr


def test_promotion_locks_the_shared_store_across_workspaces(tmp_path):
    import fcntl
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    write_candidate(workspace, 'Read the primary source before trusting a summary.')
    with (store / '.dreaming-promotion.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        proc = run_promote(workspace, store, memctl, log)
    assert proc.returncode != 0
    assert 'lock' in proc.stderr.lower()
    assert not list(store.glob('lessons-dreaming-*.md'))


def test_pooled_ranking_routes_bound_numbers_and_replays_without_duplicate_topics(tmp_path):
    import hashlib

    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    private = workspace / "memory/.dreams"
    (private / "store-projection").touch()
    ledger = workspace / "portfolio.json"
    ledger.write_text('{"synthetic_policy_limit":12}')
    first, second = "Read the retained threshold.", "Read the other setting."
    source = "memory/2026-11-08.md"
    (private / "promotion-candidates.md").write_text(candidate(first) + "\n" + candidate(second, source=source))
    approval = receipt(first, "Use the synthetic limit of 12.")
    approval["evidence_grade"] = "B"
    approval["bindings"] = [{
        "ledger": "portfolio", "pointer": "/synthetic_policy_limit", "literal": "12",
        "sha256": hashlib.sha256(ledger.read_bytes()).hexdigest(),
    }]
    unbound = {**receipt(second, "Use the unsupported limit of 14."), "evidence_grade": "B"}
    (private / "promotion-approvals.json").write_text(json.dumps({
        key("memory/2026-11-07.md", 3): approval, key(source, 3): unbound,
    }))
    first_run = run_promote(workspace, store, memctl, log)
    assert first_run.returncode == 0, first_run.stderr
    assert "synthetic limit of 12" in (workspace / "MEMORY.md").read_text()
    assert "unsupported limit" not in (workspace / "MEMORY.md").read_text()
    result = json.loads(first_run.stdout.strip().splitlines()[-1])
    assert len(result["wrote"]) == 2
    second_run = run_promote(workspace, store, memctl, log)
    assert second_run.returncode == 0, second_run.stderr
    assert "no store write" in second_run.stdout
    pool = [json.loads(path.read_text()) for path in (store / ".candidate-pool").glob("*.json")]
    assert {row["result"]["outlet"] for row in pool} == {"public", "private"}
    assert check_store(workspace, store).returncode == 0


def test_private_previous_promotion_does_not_block_next_candidate(tmp_path):
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    prior = "Use a synthetic prior conclusion."
    write_candidate(workspace, prior, conclusion=prior)
    first = run_promote(workspace, store, memctl, log)
    assert first.returncode == 0, first.stderr

    path = store / "lessons-dreaming-2026-11-07-3-4.md"
    private_topic = path.read_text().replace("publish: public", "publish: private")
    path.write_text(private_topic)
    next_text = "Use a synthetic follow-up conclusion."
    source = "memory/2026-11-08.md"
    queued = workspace / "memory/.dreams/promotion-candidates.md"
    queued.write_text(candidate(prior) + "\n" + candidate(next_text, source=source))
    approvals = queued.with_name("promotion-approvals.json")
    approvals.write_text(json.dumps({
        key("memory/2026-11-07.md", 3): receipt(prior, prior),
        key(source, 3): receipt(next_text, next_text),
    }))

    result = run_promote(workspace, store, memctl, log)
    assert result.returncode == 0, result.stderr
    assert path.read_text() == private_topic
    memory = (workspace / "MEMORY.md").read_text()
    assert prior not in memory
    assert next_text in memory
    assert check_store(workspace, store).returncode == 0

    replay = run_promote(workspace, store, memctl, log)
    assert replay.returncode == 0, replay.stderr
    assert "no store write" in replay.stdout


def test_existing_audit_signal_refuses_promotion_before_writing(tmp_path):
    store = make_store(tmp_path)
    workspace = make_workspace(tmp_path, store)
    memctl = ROOT / 'ops/host/shared-memory/scripts/memctl'
    state = tmp_path / 'state'
    env = {**os.environ, 'SHARED_MEMORY_DIR': str(store),
           'SHARED_MEMORY_STATE': str(state), 'MEMCTL_AGENT': 'test'}
    for command in (['init'], ['verify']):
        init = subprocess.run([sys.executable, str(memctl), *command],
                              env=env, capture_output=True, text=True)
        assert init.returncode == 0, init.stdout + init.stderr
    (store / 'unreviewed.md').write_text('# Pre-existing direct write\n')
    write_candidate(workspace, 'Read the primary source before trusting a summary.')
    manifest = workspace / 'memory/.dreams/publish-manifest.json'
    before = {path.name: path.read_bytes() for path in store.glob('*.md')}
    projection = (workspace / 'MEMORY.md').read_bytes(), manifest.read_bytes()
    audit = (state / 'ledger.jsonl').read_bytes()

    result = run_promote(workspace, store, memctl, tmp_path / 'unused.log')

    assert result.returncode == 1
    assert 'before promotion or regeneration' in result.stderr
    assert 'uncommitted=1' in result.stderr
    assert before == {path.name: path.read_bytes() for path in store.glob('*.md')}
    assert projection == ((workspace / 'MEMORY.md').read_bytes(), manifest.read_bytes())
    assert audit == (state / 'ledger.jsonl').read_bytes()


def test_structured_projection_with_existing_promotion_is_a_noop(tmp_path):
    store = make_store(tmp_path)
    topics = store / "topics/feedback"
    topics.mkdir(parents=True)
    (store / "feedback-existing.md").rename(topics / "feedback-existing.md")
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    (workspace / "memory/.dreams/store-projection").touch()
    write_candidate(workspace, "Permanent notes must preserve verifiable evidence.")
    approvals = workspace / "memory/.dreams/promotion-approvals.json"
    entries = json.loads(approvals.read_text())
    for item in entries.values():
        item["evidence_grade"] = "B"
    approvals.write_text(json.dumps(entries))

    first = run_promote(workspace, store, memctl, log)
    assert first.returncode == 0, first.stderr
    assert json.loads(first.stdout.splitlines()[-1])["wrote"]
    replay = run_promote(workspace, store, memctl, log, "--check")
    assert replay.returncode == 0, replay.stderr
    assert json.loads(replay.stdout)["decisions"]["would_regenerate"] is False


def test_forgotten_merged_dreaming_topic_is_not_repromoted(tmp_path):
    store = make_store(tmp_path)
    topics = store / "topics/feedback"
    topics.mkdir(parents=True)
    existing = topics / "feedback-existing.md"
    (store / "feedback-existing.md").rename(existing)
    workspace = make_workspace(tmp_path, store)
    memctl, log = memctl_stub(tmp_path)
    (workspace / "memory/.dreams/store-projection").touch()
    write_candidate(workspace, "Permanent notes must preserve verifiable evidence.")
    approvals = workspace / "memory/.dreams/promotion-approvals.json"
    entries = json.loads(approvals.read_text())
    for item in entries.values():
        item["evidence_grade"] = "B"
    approvals.write_text(json.dumps(entries))

    first = run_promote(workspace, store, memctl, log)
    assert first.returncode == 0, first.stderr
    promoted_slug = json.loads(first.stdout.splitlines()[-1])["wrote"][0]
    promoted_path = store / "topics/lessons" / f"{promoted_slug}.md"
    assert promoted_path.is_file()

    # Simulate merging the promoted topic into feedback-existing (recording its alias)
    # and physically deleting the superseded topic file, then aging the approval receipt.
    existing.write_text(existing.read_text().replace(
        "\n---\n", f'\naliases: ["{promoted_slug}"]\n---\n', 1,
    ))
    promoted_path.unlink()
    for item in entries.values():
        item["reviewed_on"] = "2020-01-01"
    approvals.write_text(json.dumps(entries))
    assert subprocess.run(
        [sys.executable, str(ROOT / "ops/host/shared-memory/scripts/publish.py"),
         "--write", "--repo", str(workspace), "--store", str(store)],
        capture_output=True, text=True, check=False,
    ).returncode == 0

    check = run_promote(workspace, store, memctl, log, "--check")
    assert check.returncode == 0, check.stderr
    payload = json.loads(check.stdout)
    assert payload["decisions"]["would_write"] == 0
    assert payload["decisions"]["would_regenerate"] is False
    assert not promoted_path.exists()

    rerun = run_promote(workspace, store, memctl, log)
    assert rerun.returncode == 0, rerun.stderr
    assert "no store write" in rerun.stdout
    assert not promoted_path.exists()
