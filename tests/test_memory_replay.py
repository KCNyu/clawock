"""Replay candidates: duplicates, contradictions and unused high-salience topics land in
`memory/.replay/` only; the store and DREAMS.md are untouched."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPLAY = ROOT / "ops/host/shared-memory/scripts/replay.py"
NOW = "2026-11-08T12:00:00+08:00"


def topic(store, slug, body, *, salience="normal", status="hypothesis", updated="2026-01-01"):
    (store / f"{slug}.md").write_text(f"""---
name: {slug}
description: "{slug}"
metadata:
  type: project
  scope: engineering
  updated: {updated}
  salience: {salience}
  status: {status}
  publish: private
  agent: test
---

{body}
""")


@pytest.fixture
def world(tmp_path):
    store = tmp_path / "store"
    (store / "indexes").mkdir(parents=True)
    (store / "archive").mkdir()
    (store / "MEMORY.md").write_text("# Index\n\n- `indexes/MEMORY-host.md` — host\n")
    (store / "indexes/MEMORY-host.md").write_text("# Host\n")
    shared = "# Same\n\nalpha beta gamma delta repeated durable rule. " * 3
    topic(store, "dup-a", shared)
    topic(store, "dup-b", shared)
    topic(store, "stale-rule", "# Stale\n\nalpha beta gamma delta policy must enable the pipeline. " * 2,
          status="stale")
    topic(store, "live-rule", "# Live\n\nalpha beta gamma delta policy never enable the pipeline. " * 2,
          status="verified")
    topic(store, "high-unused", "# Unused\n\nzulu yankee xray whiskey unique high rule.", salience="high")
    topic(store, "high-used", "# Used\n\nquebec romeo sierra tango unique high rule.", salience="high")
    workspace = tmp_path / "workspace"
    (workspace / "memory" / ".dreams").mkdir(parents=True)
    (workspace / "DREAMS.md").write_text("current dreams\n")
    state = tmp_path / "state"
    state.mkdir()
    (state / "recall.jsonl").write_text(json.dumps(
        {"ts": "2026-11-01T00:00:00+08:00", "source": "python-search", "topics": ["high-used"]}) + "\n")
    with (state / "recall.jsonl").open("a") as stream:
        for stamp in ("2026-10-01T00:00:00+08:00", NOW):
            stream.write(json.dumps({"ts": stamp, "source": "python-search", "topics": ["high-used"]}) + "\n")
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    (tasks / "result.env").write_text("TASK=one\nRESULT=ok\nNOTE=high-used\n")
    env = {**os.environ,
           "SHARED_MEMORY_DIR": str(store), "SHARED_MEMORY_STATE": str(state),
           "AGENT_DISPATCH_LOG_DIR": str(tasks), "SHARED_MEMORY_REPLAY_SESSIONS": "0"}
    return store, workspace, state, tasks, env


def run(world, *args, env_extra=None):
    store, workspace, state, tasks, env = world
    out = workspace / "memory" / ".replay"
    proc = subprocess.run([sys.executable, str(REPLAY), "--store", str(store), "--state", str(state),
                           "--workspace", str(workspace), "--out", str(out), "--now", NOW, *args],
                          env={**env, **(env_extra or {})}, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads((out / "candidates.json").read_text()), out


def tree_hash(root):
    return hashlib.sha256(b"".join(
        p.relative_to(root).as_posix().encode() + b"\0" + p.read_bytes()
        for p in sorted(root.rglob("*")) if p.is_file())).hexdigest()


def test_candidates_are_written_next_to_dreams_and_do_not_touch_the_store(world):
    store, workspace, *_ = world
    before_store = tree_hash(store)
    before_dreams = (workspace / "DREAMS.md").read_text()
    report, out = run(world)
    assert tree_hash(store) == before_store
    assert (workspace / "DREAMS.md").read_text() == before_dreams
    assert (workspace / "memory" / ".replay").is_dir()
    assert report["counts"]["duplicate-merge"] >= 1
    assert report["counts"]["contradiction"] >= 1
    assert report["counts"]["unused-high-salience"] >= 1
    slugs = {slug for row in report["candidates"] for slug in row["slugs"]}
    assert {"dup-a", "dup-b", "stale-rule", "live-rule", "high-unused"} <= slugs
    assert "high-used" not in {slug for row in report["candidates"] if row["kind"] == "unused-high-salience"
                               for slug in row["slugs"]}
    for name in ("candidates.json", "report.md"):
        path = out / name
        assert path.is_file() and oct(path.stat().st_mode & 0o777) == "0o600"
    assert oct(out.stat().st_mode & 0o777) == "0o700"
    assert "high-unused" in (out / "report.md").read_text()


def test_a_recent_task_mention_suppresses_unused(world):
    store, workspace, state, tasks, env = world
    (tasks / "result.env").write_text("TASK=two\nRESULT=ok\nNOTE=high-unused\n")
    report, _ = run(world)
    unused = {slug for row in report["candidates"] if row["kind"] == "unused-high-salience"
              for slug in row["slugs"]}
    assert "high-unused" not in unused


def test_the_replay_output_is_not_wired_into_commit_dreaming():
    assert "replay.py" not in (ROOT / "ops/host/commit_dreaming.sh").read_text()


@pytest.mark.parametrize("coverage", ["empty", "short"])
def test_insufficient_recall_history_is_not_evidence_of_unused_memory(world, coverage):
    store, workspace, state, tasks, env = world
    rows = [] if coverage == "empty" else [
        {"ts": "2026-11-01T00:00:00+08:00", "source": "python-search", "topics": ["high-used"]},
        {"ts": NOW, "source": "python-search", "topics": ["high-used"]},
    ]
    (state / "recall.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    report, _ = run(world)
    assert not [row for row in report["candidates"] if row["kind"] == "unused-high-salience"]
    assert report["counts"]["duplicate-merge"] >= 1


def _write_decision_receipt(state: Path, store: Path, kind: str, slugs: list[str], *,
                            status: str = "kept", override_hashes: dict | None = None) -> Path:
    hashes = {slug: hashlib.sha256((store / f"{slug}.md").read_bytes()).hexdigest() for slug in sorted(slugs)}
    payload = {"kind": kind, "slugs": sorted(slugs), "hashes": hashes}
    key = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:20]
    decisions_dir = state / "consolidation" / "decisions"
    decisions_dir.mkdir(parents=True, exist_ok=True)
    receipt = {
        "idempotency_key": key,
        "status": status,
        "before_sha256": hashes if override_hashes is None else override_hashes,
    }
    path = decisions_dir / f"{key}.json"
    path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _dup_pairs(report: dict) -> set[frozenset[str]]:
    return {frozenset(row["slugs"]) for row in report["candidates"] if row["kind"] == "duplicate-merge"}


def test_kept_decision_receipt_suppresses_unchanged_pair_and_resurfaces_on_edit(world):
    store, _workspace, state, _tasks, _env = world
    pair = frozenset(("dup-a", "dup-b"))
    before, _ = run(world)
    before_count = before["counts"]["duplicate-merge"]
    assert pair in _dup_pairs(before)

    # Matching content-hash-bound kept receipt suppresses the pair in default replay.
    _write_decision_receipt(state, store, "duplicate-merge", ["dup-a", "dup-b"], status="kept")
    after_1, out = run(world)
    after_2, _ = run(world)
    assert pair not in _dup_pairs(after_1)
    assert after_1["counts"]["duplicate-merge"] == before_count - 1
    assert after_1["suppressed_kept"]["duplicate-merge"] == 1
    assert after_1["counts"] == after_2["counts"]
    assert after_1["suppressed_kept"] == after_2["suppressed_kept"]
    assert "suppressed previously kept candidates" in (out / "report.md").read_text(encoding="utf-8")

    # --include-kept keeps the raw pair visible for auditing.
    raw_report, _ = run(world, "--include-kept")
    assert pair in _dup_pairs(raw_report)
    assert raw_report["counts"]["duplicate-merge"] == before_count
    assert raw_report["suppressed_kept"]["duplicate-merge"] == 0

    # Any edit to either topic invalidates the SHA-256 binding and resurfaces the pair.
    p_a = store / "dup-a.md"
    p_a.write_text(p_a.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    resurfaced, _ = run(world)
    assert pair in _dup_pairs(resurfaced)
    assert resurfaced["counts"]["duplicate-merge"] == before_count
    assert resurfaced["suppressed_kept"]["duplicate-merge"] == 0


def test_non_kept_or_mismatched_decision_receipt_is_never_suppressed(world):
    store, _workspace, state, _tasks, _env = world
    pair = frozenset(("dup-a", "dup-b"))
    before, _ = run(world)
    before_count = before["counts"]["duplicate-merge"]

    # needs_review must stay visible (fail-closed).
    _write_decision_receipt(state, store, "duplicate-merge", ["dup-a", "dup-b"], status="needs_review")
    report, _ = run(world)
    assert pair in _dup_pairs(report)
    assert report["counts"]["duplicate-merge"] == before_count
    assert report["suppressed_kept"]["duplicate-merge"] == 0

    # kept receipt with tampered/mismatched before_sha256 must also fail closed.
    _write_decision_receipt(
        state, store, "duplicate-merge", ["dup-a", "dup-b"],
        status="kept", override_hashes={"dup-a": "0" * 64, "dup-b": "0" * 64},
    )
    report2, _ = run(world)
    assert pair in _dup_pairs(report2)
    assert report2["counts"]["duplicate-merge"] == before_count
    assert report2["suppressed_kept"]["duplicate-merge"] == 0


# ---- top-N recall below the old single-cosine cut (cosine >= 0.86, lexical >= 0.10) ----

def _embed_world(tmp_path, bodies: dict[str, str], vectors: dict[str, list[float]]):
    store = tmp_path / "store"
    (store / "indexes").mkdir(parents=True)
    (store / "archive").mkdir()
    (store / "MEMORY.md").write_text("# Index\n\n- `indexes/MEMORY-host.md` — host\n")
    (store / "indexes/MEMORY-host.md").write_text("# Host\n")
    for slug, body in bodies.items():
        topic(store, slug, body)
    workspace = tmp_path / "workspace"
    (workspace / "memory" / ".dreams").mkdir(parents=True)
    state = tmp_path / "state"
    state.mkdir()
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    db = tmp_path / "agent.sqlite"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE memory_index_chunks (path TEXT, source TEXT, embedding TEXT)")
    for slug, vec in vectors.items():
        conn.execute("INSERT INTO memory_index_chunks VALUES (?, 'memory', ?)",
                     (f"../state/shared-memory-vector/{slug}.md", json.dumps(vec)))
    conn.commit()
    conn.close()
    env = {**os.environ,
           "SHARED_MEMORY_DIR": str(store), "SHARED_MEMORY_STATE": str(state),
           "AGENT_DISPATCH_LOG_DIR": str(tasks), "SHARED_MEMORY_REPLAY_SESSIONS": "0",
           "SHARED_MEMORY_EMBEDDING_DB": str(db)}
    return store, workspace, state, tasks, env


def test_pairs_below_the_old_recall_line_enter_candidates(tmp_path):
    """The 0.8779 pair (and a 0.865 grey-zone pair) must reach the LLM judge."""
    bodies = {
        "feedback-agi-dynamic-a":
            "agy 模型校验须接受完整 Neon Carbon Hydrogen ID，effort 默认 Neon，"
            "orchestrator 单列；额度展示覆盖周桶和 5 小时桶并保留缺失回退。",
        "feedback-agi-dynamic-b":
            "agy 的模型校验与 effort 映射必须动态读取 agy models，按完整 ID 解析模型族和档位；"
            "读取失败时回退现有 Hydrogen 映射并显示警告，额度按 agy usage 动态展示各桶。",
        "feedback-agi-grey-a":
            "配额面板必须在剩余额度为 100% 时接受缺失的重置时间并标记未消耗。",
        "feedback-agi-grey-b":
            "配额解析中，缺失或空的重置时间仅可与剩余比例精确为 1.0 配对；"
            "面板按剩余比例显示各桶用量。",
    }
    vectors = {
        "feedback-agi-dynamic-a": [1.0, 0.0, 0.0],
        "feedback-agi-dynamic-b": [0.8779, 0.4788, 0.0],
        "feedback-agi-grey-a": [0.0, 1.0, 0.0],
        "feedback-agi-grey-b": [0.0, 0.865, 0.5019],
    }
    world = _embed_world(tmp_path, bodies, vectors)
    report, _ = run(world)
    pairs = _dup_pairs(report)
    assert frozenset(("feedback-agi-dynamic-a", "feedback-agi-dynamic-b")) in pairs  # cosine 0.8779
    assert frozenset(("feedback-agi-grey-a", "feedback-agi-grey-b")) in pairs  # cosine 0.865
    rows = {frozenset(row["slugs"]): row for row in report["candidates"]
            if row["kind"] == "duplicate-merge"}
    row = rows[frozenset(("feedback-agi-dynamic-a", "feedback-agi-dynamic-b"))]
    assert row["signal"] == "embedding+lexical" and row["cosine"] == 0.878
    assert report["recall"]["cosine_floor"] == 0.86
    assert report["recall"]["lexical_floor"] == 0.1
    assert report["recall"]["near_duplicate_pairs_seen"] == 2
    assert report["counts"]["duplicate-merge"] == 2


def test_top_n_caps_the_pairs_by_cosine(tmp_path):
    bodies = {
        "feedback-agi-a": "部署脚本必须在发布前运行 dry run 并核对 bundle 字节一致后写入真实输出。",
        "feedback-agi-b": "发布流程要求每次部署前先跑 dry run，核对 bundle 字节完全一致后才能写真实输出。",
        "feedback-agi-c": "数据库迁移脚本必须同时提供可验证的 downgrade 回滚路径。",
        "feedback-agi-d": "每次新增 schema 迁移都必须包含可验证的 downgrade 回滚脚本。",
        "feedback-agi-e": "配额面板必须同时展示周额度与 5 小时额度的各自用量和重置时间。",
        "feedback-agi-f": "额度面板要同时呈现周桶和 5 小时桶的用量以及各自的重置时间。",
    }
    vectors = {
        "feedback-agi-a": [1.0, 0.0, 0.0],
        "feedback-agi-b": [0.95, 0.3122, 0.0],
        "feedback-agi-c": [0.0, 1.0, 0.0],
        "feedback-agi-d": [0.3122, 0.95, 0.0],
        "feedback-agi-e": [0.0, 0.0, 1.0],
        "feedback-agi-f": [0.0, 0.5, 0.8660],
    }
    world = _embed_world(tmp_path, bodies, vectors)
    report, _ = run(world, "--top-n", "2")
    pairs = _dup_pairs(report)
    assert frozenset(("feedback-agi-a", "feedback-agi-b")) in pairs  # cosine 0.95
    assert frozenset(("feedback-agi-c", "feedback-agi-d")) in pairs  # cosine 0.95
    assert frozenset(("feedback-agi-e", "feedback-agi-f")) not in pairs  # cosine 0.866, cut by top-n
    assert report["recall"]["top_n"] == 2

    # The environment override binds the same cap.
    report2, _ = run(world, env_extra={"SHARED_MEMORY_RECALL_TOP_N": "1"})
    assert report2["recall"]["top_n"] == 1
    assert sum(1 for row in report2["candidates"] if row["kind"] == "duplicate-merge") == 1


def test_kept_pairs_do_not_starve_top_n_near_duplicates(tmp_path):
    """Previously kept pairs must be filtered before applying top_n so unreviewed pairs stay visible."""
    bodies = {
        "feedback-agi-a": "部署脚本必须在发布前运行 dry run 并核对 bundle 字节一致后写入真实输出。",
        "feedback-agi-b": "发布流程要求每次部署前先跑 dry run，核对 bundle 字节完全一致后才能写真实输出。",
        "feedback-agi-c": "数据库迁移脚本必须同时提供可验证的 downgrade 回滚路径。",
        "feedback-agi-d": "每次新增 schema 迁移都必须包含可验证的 downgrade 回滚脚本。",
        "feedback-agi-e": "配额面板必须同时展示周额度与 5 小时额度的各自用量和重置时间。",
        "feedback-agi-f": "额度面板要同时呈现周桶和 5 小时桶的用量以及各自的重置时间。",
    }
    vectors = {
        "feedback-agi-a": [1.0, 0.0, 0.0],
        "feedback-agi-b": [0.95, 0.3122, 0.0],
        "feedback-agi-c": [0.0, 1.0, 0.0],
        "feedback-agi-d": [0.3122, 0.95, 0.0],
        "feedback-agi-e": [0.0, 0.0, 1.0],
        "feedback-agi-f": [0.0, 0.5, 0.8660],
    }
    world = _embed_world(tmp_path, bodies, vectors)
    store, _workspace, state, _tasks, _env = world

    # Mark both cosine=0.95 pairs as previously kept. With top_n=1, the unreviewed
    # cosine=0.866 pair must surface instead of being starved behind the 2 kept pairs.
    _write_decision_receipt(state, store, "duplicate-merge", ["feedback-agi-a", "feedback-agi-b"], status="kept")
    _write_decision_receipt(state, store, "duplicate-merge", ["feedback-agi-c", "feedback-agi-d"], status="kept")
    report, _ = run(world, "--top-n", "1")
    pairs = _dup_pairs(report)
    assert pairs == {frozenset(("feedback-agi-e", "feedback-agi-f"))}
    assert report["suppressed_kept"]["duplicate-merge"] == 2
    assert report["counts"]["duplicate-merge"] == 1
    assert report["recall"]["near_duplicate_pairs_seen"] == 3
