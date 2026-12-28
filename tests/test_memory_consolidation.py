"""Tests for the historical memory consolidation loop (requirements A–G).

Covers:
  A/F1: memory.py merge (body union, alias, supersede + replacement_sha256, promote-verified,
        scope/publish/public guards, memctl verify receipt, rollback via memctl restore)
  B/F2: memory.py update --alias & read redirect resolution (structured + legacy)
  C/F3: memory.py archive --redirect & receipted history
  D/F4: two-stage embedding + lexical similarity calibration & replay freshness marker
  E:    intake.py write-side exact / near-duplicate (update-in-place) / distinct / public fail-closed
  Loop: consolidate.py (merge/update/retire/keep, chained cluster merge, fail-closed,
        public guard, freshness guard, limit N, dry-run, decision-before-mutation receipt,
        index rebuild trigger + visible failure, rollback)
  F:    dispatch.sh / task_queue_ops.py append defaults to --queue (--now explicit)
  G:    agy_usage populates TOKENS_IN/OUT/TOTAL from attempt*.jsonl without spawning `agy models`
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "ops/host/shared-memory/scripts"
MEMORY_PY = SCRIPTS / "memory.py"
MEMCTL = SCRIPTS / "memctl"
INTAKE_PY = SCRIPTS / "intake.py"
REPLAY_PY = SCRIPTS / "replay.py"
RETIRE_PY = SCRIPTS / "retire.py"
CONSOLIDATE_PY = SCRIPTS / "consolidate.py"
DISPATCH_SH = ROOT / "ops/host/agent-dispatch/dispatch.sh"
TASK_QUEUE_OPS = ROOT / "ops/host/task_queue_ops.py"

STRUCTURED_TOPIC = """---
name: {slug}
description: "{desc}"
metadata:
  type: {kind}
  updated: {updated}
  scope: {scope}
  salience: {salience}
  status: {status}
  tags: "{tags}"
  publish: {publish}
  agent: test-agent
---

# {desc}

{body}
"""


def _load_module(name: str, path: Path):
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_structured_store(tmp_path: Path):
    store = tmp_path / "store"
    state = tmp_path / "state"
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True)
    for kind in ("feedback", "lessons", "decision", "project", "incident", "reference"):
        (store / "topics" / kind).mkdir(parents=True)
    (store / "MEMORY.md").write_text("## 共享记忆\n", encoding="utf-8")
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith(("CLAUDE", "AGENT_DISPATCH", "AI_AGENT", "OPENCLAW"))
    }
    env.update(
        HOME=str(tmp_path / "home"),
        SHARED_MEMORY_DIR=str(store),
        SHARED_MEMORY_STATE=str(state),
        SHARED_MEMORY_EMBEDDING_DB="",
        CLAWOCK_WORKSPACE=str(ws),
        MEMCTL_AGENT="test-agent",
    )
    (tmp_path / "home").mkdir(exist_ok=True)
    return store, state, ws, env


def _write_topic(
    store: Path,
    slug: str,
    *,
    desc: str,
    body: str,
    kind: str = "feedback",
    scope: str = "engineering",
    salience: str = "normal",
    status: str = "verified",
    publish: str = "private",
    tags: str = "agy, quota",
    updated: str = "2026-12-06",
) -> Path:
    path = store / "topics" / kind / f"{slug}.md"
    path.write_text(
        STRUCTURED_TOPIC.format(
            slug=slug, desc=desc, kind=kind, updated=updated, scope=scope,
            salience=salience, status=status, tags=tags, publish=publish, body=body,
        ),
        encoding="utf-8",
    )
    path.chmod(0o644)
    return path


def _run(script: Path, *args: str, env: dict, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run([sys.executable, str(script), *args], env=env, text=True, capture_output=True)
    if check and proc.returncode != 0:
        raise AssertionError(f"{script.name} {args} exited {proc.returncode}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    return proc


# ---- A/F1, B/F2, C/F3: memory.py merge / alias / archive -------------------

def test_merge_creates_alias_supersede_receipt_and_supports_rollback(tmp_path):
    store, state, _ws, env = _make_structured_store(tmp_path)
    p_surv = _write_topic(
        store, "feedback-agy-model-quota-contract",
        desc="agy 支持完整 Gemini 4 模型 ID 并展示周与 5h 额度",
        body="agy 调度须接受完整 Neon/Carbon/Hydrogen 模型 ID，并同步展示周额度与 5 小时额度。",
        status="hypothesis", tags="agy, quota",
    )
    p_abs = _write_topic(
        store, "feedback-agy-pro-model-quota-contract",
        desc="agy Pro 支持完整 Gemini 4 ID 与双桶额度",
        body="orchestrator 独立配置，额度缺失时保留缓存回退语义。",
        status="hypothesis", tags="model-routing, fallback",
    )
    _run(MEMORY_PY, "regenerate-index", env=env)
    _run(MEMCTL, "init", env=env)
    before_surv = p_surv.read_bytes()
    before_abs = p_abs.read_bytes()
    pre_head = subprocess.check_output(
        ["git", f"--git-dir={state / 'history.git'}", "rev-parse", "HEAD"], text=True,
    ).strip()

    # Fail-closed: hypothesis survivor refused without --promote-verified.
    refused = _run(
        MEMORY_PY, "merge",
        "--into", "feedback-agy-model-quota-contract",
        "--absorb", "feedback-agy-pro-model-quota-contract",
        env=env, check=False,
    )
    assert refused.returncode != 0
    assert "--promote-verified" in refused.stderr

    # Merge with --promote-verified succeeds and writes single receipt.
    bdir = tmp_path / "backups"
    merged = _run(
        MEMORY_PY, "merge",
        "--into", "feedback-agy-model-quota-contract",
        "--absorb", "feedback-agy-pro-model-quota-contract",
        "--promote-verified",
        "--reason", "same Gemini 4 + dual quota contract",
        "--backup-dir", str(bdir),
        "--json",
        env=env,
    )
    receipt = json.loads(merged.stdout)
    assert receipt["op"] == "merge" and receipt["promoted_verified"] is True
    assert "feedback-agy-pro-model-quota-contract" in receipt["aliases"]
    assert receipt["before_sha256"]["feedback-agy-model-quota-contract"] == hashlib.sha256(before_surv).hexdigest()
    assert receipt["after_sha256"]["feedback-agy-model-quota-contract"] == hashlib.sha256(p_surv.read_bytes()).hexdigest()
    assert Path(receipt["backup_paths"]["feedback-agy-pro-model-quota-contract"]).read_bytes() == before_abs

    # Absorbed details preserved in survivor, absorbed marked superseded with exact digest.
    surv_text = p_surv.read_text(encoding="utf-8")
    abs_text = p_abs.read_text(encoding="utf-8")
    assert "orchestrator 独立配置" in surv_text
    assert 'aliases: ["feedback-agy-pro-model-quota-contract"]' in surv_text
    assert "status: superseded" in abs_text
    assert f"replacement_sha256: {receipt['after_sha256']['feedback-agy-model-quota-contract']}" in abs_text

    # Old slug resolves transparently via memory.py read, while --raw shows superseded stub.
    read_old = _run(MEMORY_PY, "read", "feedback-agy-pro-model-quota-contract", env=env)
    assert "redirected: feedback-agy-pro-model-quota-contract -> feedback-agy-model-quota-contract" in read_old.stderr
    assert "name: feedback-agy-model-quota-contract" in read_old.stdout
    read_raw = _run(MEMORY_PY, "read", "feedback-agy-pro-model-quota-contract", "--raw", env=env)
    assert "status: superseded" in read_raw.stdout

    # Doctor & memctl verify pass cleanly (receipted merge!).
    _run(MEMORY_PY, "doctor", env=env)
    _run(MEMCTL, "verify", env=env)

    # Vector index-view contains only active survivor (not superseded absorbed topic).
    view = tmp_path / "vector-view"
    _run(MEMCTL, "index-view", "--output", str(view), env=env)
    assert (view / "feedback-agy-model-quota-contract.md").is_file()
    assert not (view / "feedback-agy-pro-model-quota-contract.md").exists()

    # Rollback via memctl restore brings both topics back byte-for-byte.
    _run(MEMCTL, "restore", "feedback-agy-model-quota-contract", "--at", pre_head, env=env)
    _run(MEMCTL, "restore", "feedback-agy-pro-model-quota-contract", "--at", pre_head, env=env)
    assert p_surv.read_bytes() == before_surv
    assert p_abs.read_bytes() == before_abs


def test_merge_guards_cross_scope_and_public(tmp_path):
    store, _state, _ws, env = _make_structured_store(tmp_path)
    _write_topic(store, "feedback-eng-a", desc="eng a", body="eng rule a", scope="engineering", publish="private")
    _write_topic(store, "feedback-inv-b", desc="inv b", body="inv rule b", scope="investment", publish="private")
    _write_topic(store, "feedback-pub-a", desc="pub a", body="pub rule a", scope="engineering", publish="public")
    _write_topic(store, "feedback-pub-b", desc="pub b", body="pub rule b", scope="engineering", publish="public")
    _run(MEMORY_PY, "regenerate-index", env=env)

    r_scope = _run(MEMORY_PY, "merge", "--into", "feedback-eng-a", "--absorb", "feedback-inv-b", env=env, check=False)
    assert r_scope.returncode != 0 and "cross-scope" in r_scope.stderr

    r_pub_mix = _run(MEMORY_PY, "merge", "--into", "feedback-eng-a", "--absorb", "feedback-pub-a", env=env, check=False)
    assert r_pub_mix.returncode != 0 and "cross-publish" in r_pub_mix.stderr

    r_pub = _run(MEMORY_PY, "merge", "--into", "feedback-pub-a", "--absorb", "feedback-pub-b", env=env, check=False)
    assert r_pub.returncode != 0 and "--allow-public" in r_pub.stderr


def test_update_alias_and_archive_redirect_with_receipts(tmp_path):
    store, _state, _ws, env = _make_structured_store(tmp_path)
    _write_topic(store, "feedback-new-canonical", desc="canonical", body="canonical body")
    _write_topic(store, "feedback-old-retired", desc="retired", body="retired body")
    _run(MEMORY_PY, "regenerate-index", env=env)
    _run(MEMCTL, "init", env=env)

    # Update --alias works and resolves on read.
    _run(MEMORY_PY, "update", "feedback-new-canonical", "--alias", "feedback-legacy-slug", env=env)
    r_alias = _run(MEMORY_PY, "read", "feedback-legacy-slug", env=env)
    assert "name: feedback-new-canonical" in r_alias.stdout
    assert "redirected: feedback-legacy-slug -> feedback-new-canonical" in r_alias.stderr

    # Update --alias refuses shadowing an active topic.
    r_shadow = _run(MEMORY_PY, "update", "feedback-new-canonical", "--alias", "feedback-old-retired", env=env, check=False)
    assert r_shadow.returncode != 0 and "shadows active topic" in r_shadow.stderr

    # Archive with --redirect marks historical, attaches alias to target, resolves old slug, and verifies clean!
    _run(MEMORY_PY, "archive", "feedback-old-retired", "--reason", "replaced", "--redirect", "feedback-new-canonical", env=env)
    r_old = _run(MEMORY_PY, "read", "feedback-old-retired", env=env)
    assert "name: feedback-new-canonical" in r_old.stdout
    assert "redirected: feedback-old-retired -> feedback-new-canonical" in r_old.stderr
    _run(MEMORY_PY, "doctor", env=env)
    _run(MEMCTL, "verify", env=env)


# ---- D/F4: similarity calibration & embedding + lexical Pass 1 -------------

def test_two_stage_similarity_and_replay_freshness(tmp_path):
    store, state, ws, env = _make_structured_store(tmp_path)
    _write_topic(
        store, "feedback-agy-model-quota-contract",
        desc="agy 须按完整 ID 支持 Gemini 4 各变体并同步展示周额度与 5 小时额度",
        body="agy 须按完整 ID 显式支持 Neon、Carbon、Hydrogen，effort 默认映射 Neon 且 orchestrator 独立配置；同步展示周额度与 5 小时额度并保留回退语义。",
    )
    _write_topic(
        store, "feedback-agy-pro-model-quota-contract",
        desc="agy 应支持完整 Gemini 4 模型 ID 并同时展示周额度与 5 小时额度",
        body="agy 模型校验须接受完整 Neon、Carbon、Hydrogen ID，effort 默认 Neon、orchestrator 单列；额度展示覆盖周桶和 5 小时桶并保留缺失回退。",
    )
    _write_topic(
        store, "feedback-agy-default-effort-high",
        desc="agy 未显式指定 effort 时应默认使用 high",
        body="agy 未显式指定 effort 时统一默认 high，显式选择 low/medium/high/xhigh/max 保持不变。",
    )
    _run(MEMORY_PY, "regenerate-index", env=env)

    # Create a tiny synthetic sqlite embedding DB to test Pass-1 embedding+lexical signal.
    db = tmp_path / "openclaw-agent.sqlite"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE memory_index_chunks (path TEXT, source TEXT, embedding TEXT)")
    conn.execute("INSERT INTO memory_index_chunks VALUES (?, 'memory', ?)", (
        "../state/shared-memory-vector/feedback-agy-model-quota-contract.md", json.dumps([0.99, 0.14, 0.0]),
    ))
    conn.execute("INSERT INTO memory_index_chunks VALUES (?, 'memory', ?)", (
        "../state/shared-memory-vector/feedback-agy-pro-model-quota-contract.md", json.dumps([0.98, 0.19, 0.0]),
    ))
    conn.execute("INSERT INTO memory_index_chunks VALUES (?, 'memory', ?)", (
        "../state/shared-memory-vector/feedback-agy-default-effort-high.md", json.dumps([0.1, 0.2, 0.97]),
    ))
    conn.commit()
    conn.close()

    env_emb = {**env, "SHARED_MEMORY_EMBEDDING_DB": str(db)}
    out = _run(REPLAY_PY, "--store", str(store), "--state", str(state), "--workspace", str(ws), "--json", env=env_emb)
    report = json.loads(out.stdout)
    assert report["store_digest"] and report["embeddings_loaded"] == 3
    dups = [row for row in report["candidates"] if row["kind"] == "duplicate-merge"]
    assert len(dups) == 1
    assert set(dups[0]["slugs"]) == {"feedback-agy-model-quota-contract", "feedback-agy-pro-model-quota-contract"}
    assert dups[0]["signal"] == "embedding+lexical"


# ---- E: intake write-side near-duplicate update-in-place -------------------

def test_intake_updates_near_duplicate_in_place_and_guards_public(tmp_path):
    store, state, ws, env = _make_structured_store(tmp_path)
    _write_topic(
        store, "feedback-agy-pro-model-quota-contract",
        desc="agy 应支持完整 Gemini 4 模型 ID 并同时展示周额度与 5 小时额度",
        body="agy 模型校验须接受完整 Neon、Carbon、Hydrogen ID，effort 默认 Neon、orchestrator 单列；额度展示覆盖周桶和 5 小时桶。",
        publish="private",
    )
    _write_topic(
        store, "feedback-public-deploy-rule",
        desc="上线前必须先跑 refresh_live 检查并核对前端 bundle 字节一致",
        body="所有 live 发布必须先跑 refresh_live.sh --check 并核对 served bundle 与本地构建字节一致。",
        publish="public",
    )
    _run(MEMORY_PY, "regenerate-index", env=env)

    # Write-side assertion (MEMORY_INTAKE_ASSERTION, default on) asks the model
    # before appending; this test pins the update-in-place path itself, so the
    # stub always answers `different` (the plain append).
    stub = tmp_path / "assertion-stub.py"
    stub.write_text("import json, sys\nsys.stdin.read()\n"
                    "print(json.dumps({'verdict': 'different', 'supplement': None, 'reason': 'stub'},"
                    " ensure_ascii=False))\n")
    env["MEMORY_LLM_CMD"] = f"{sys.executable} {stub}"

    # 1. Near-duplicate private rule -> updates existing topic instead of creating new file!
    task1 = tmp_path / "tasks/agy-quota-2"
    task1.mkdir(parents=True)
    (task1 / "prompt.md").write_text("【要求】\nagy 还要保留缓存及缺失回退语义。\n", encoding="utf-8")
    _run(INTAKE_PY, "--store", str(store), "--repo", str(ws), "capture", "--task-dir", str(task1), env=env)
    reply1 = tmp_path / "reply1.json"
    reply1.write_text(json.dumps({
        "store": True, "kind": "rule",
        "summary": "agy 支持完整 Gemini 4 ID、双额度桶并保留缺失回退语义",
        "conclusion": "agy 调度支持完整 Neon/Carbon/Hydrogen ID 与周/5 小时双额度桶展示，并保留缓存及缺失回退语义",
        "slug": "feedback-agy-model-quota-contract",
        "scope": "engineering", "salience": "high", "publish": "private",
        "tags": ["fallback"], "confidence": 0.92, "reason": "补充缺失回退字段", "existing_topic": None,
    }, ensure_ascii=False), encoding="utf-8")
    res1 = json.loads(_run(INTAKE_PY, "--store", str(store), "--repo", str(ws), "run", "--limit", "5", "--llm-response", str(reply1), env=env).stdout)
    assert res1["updated"] == 1 and res1["written"] == 0
    assert not (store / "topics/feedback/feedback-agy-model-quota-contract.md").exists()
    updated_text = (store / "topics/feedback/feedback-agy-pro-model-quota-contract.md").read_text(encoding="utf-8")
    assert "保留缓存及缺失回退语义" in updated_text
    assert "orchestrator 单列" in updated_text  # original detail preserved!

    # 2. Near-duplicate of public topic -> fail-closed (needs_review, no silent edit)!
    pub_before = (store / "topics/feedback/feedback-public-deploy-rule.md").read_bytes()
    task2 = tmp_path / "tasks/pub-deploy-2"
    task2.mkdir(parents=True)
    (task2 / "prompt.md").write_text("【要求】\n上线后必须核对 bundle 并在最终报告附上完整 RESTART 审计行与回滚命令。\n", encoding="utf-8")
    _run(INTAKE_PY, "--store", str(store), "--repo", str(ws), "capture", "--task-dir", str(task2), env=env)
    reply2 = tmp_path / "reply2.json"
    reply2.write_text(json.dumps({
        "store": True, "kind": "rule",
        "summary": "live 发布除 refresh_live 外还须记录 RESTART 审计行与回滚步骤",
        "conclusion": "live 发布完成 refresh_live 检查后须在报告补齐 RESTART 审计记录、服务状态探针与回滚步骤",
        "slug": "feedback-public-deploy-rule",
        "scope": "engineering", "salience": "high", "publish": "private",
        "tags": ["deploy"], "confidence": 0.9, "reason": "补充 RESTART 审计要求", "existing_topic": None,
    }, ensure_ascii=False), encoding="utf-8")
    res2 = json.loads(_run(INTAKE_PY, "--store", str(store), "--repo", str(ws), "run", "--limit", "5", "--llm-response", str(reply2), env=env).stdout)
    assert res2["results"][0]["action"] == "needs_review"
    assert (store / "topics/feedback/feedback-public-deploy-rule.md").read_bytes() == pub_before
    assert not (store / "topics/feedback/feedback-public-deploy-extra.md").exists()

    # 3. Truly distinct topic -> creates a new file normally!
    task3 = tmp_path / "tasks/distinct-rule"
    task3.mkdir(parents=True)
    (task3 / "prompt.md").write_text("【要求】\n数据库迁移脚本必须提供可逆的 downgrade 路径。\n", encoding="utf-8")
    _run(INTAKE_PY, "--store", str(store), "--repo", str(ws), "capture", "--task-dir", str(task3), env=env)
    reply3 = tmp_path / "reply3.json"
    reply3.write_text(json.dumps({
        "store": True, "kind": "rule",
        "summary": "数据库迁移脚本必须提供可逆的 downgrade 路径",
        "conclusion": "每次新增数据库 schema 迁移脚本都必须包含可验证的 downgrade 回滚路径",
        "slug": "feedback-db-migration-reversible",
        "scope": "engineering", "salience": "normal", "publish": "private",
        "tags": ["database"], "confidence": 0.9, "reason": "独立新规则", "existing_topic": None,
    }, ensure_ascii=False), encoding="utf-8")
    res3 = json.loads(_run(INTAKE_PY, "--store", str(store), "--repo", str(ws), "run", "--limit", "5", "--llm-response", str(reply3), env=env).stdout)
    assert res3["written"] == 1
    assert (store / "topics/feedback/feedback-db-migration-reversible.md").is_file()


def test_consolidate_grey_zone_pair_recalled_below_the_old_line_is_kept_by_the_judge(tmp_path):
    """A recalled pair in the 0.86–0.872 grey zone must reach the LLM and be kept fail-closed."""
    store, state, ws, env = _make_structured_store(tmp_path)
    _write_topic(
        store, "feedback-agi-grey-a",
        desc="agy 模型校验以自身命令输出为真源",
        body="agy 的模型校验与 effort 映射必须动态读取 agy models，按完整 ID 解析模型族和档位，失败回退 Hydrogen。",
    )
    _write_topic(
        store, "feedback-agi-grey-b",
        desc="agy 额度面板展示各桶用量与重置时间",
        body="agy 额度面板必须按 agy usage 动态展示各桶用量与重置时间，缺失时保留缓存回退。",
    )
    _run(MEMORY_PY, "regenerate-index", env=env)
    _run(MEMCTL, "init", env=env)

    db = tmp_path / "openclaw-agent.sqlite"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE memory_index_chunks (path TEXT, source TEXT, embedding TEXT)")
    conn.execute("INSERT INTO memory_index_chunks VALUES (?, 'memory', ?)",
                 ("../state/shared-memory-vector/feedback-agi-grey-a.md", json.dumps([1.0, 0.0, 0.0])))
    conn.execute("INSERT INTO memory_index_chunks VALUES (?, 'memory', ?)",
                 ("../state/shared-memory-vector/feedback-agi-grey-b.md", json.dumps([0.865, 0.5019, 0.0])))
    conn.commit()
    conn.close()
    env["SHARED_MEMORY_EMBEDDING_DB"] = str(db)

    before_a = (store / "topics/feedback/feedback-agi-grey-a.md").read_bytes()
    before_b = (store / "topics/feedback/feedback-agi-grey-b.md").read_bytes()
    fixture = tmp_path / "judge.json"
    fixture.write_text(json.dumps({
        "by_key": {
            "feedback-agi-grey-a|feedback-agi-grey-b": {
                "classification": "distinct",
                "action": "keep",
                "reason": "不同机制：模型清单真源 vs 额度面板展示",
                "evidence": "一个约束 agy models 解析，另一个约束 usage 面板展示",
                "confidence": 0.9,
            },
        }
    }, ensure_ascii=False), encoding="utf-8")

    rep = json.loads(_run(
        CONSOLIDATE_PY, "--store", str(store), "--state", str(state), "--workspace", str(ws),
        "--refresh-candidates", "--llm-response", str(fixture), "--no-reindex",
        "--now", "2026-12-11T04:30:00+08:00", "--json", env=env,
    ).stdout)
    assert rep["kept"] == 1 and rep["applied"] == 0 and rep["needs_review"] == 0
    assert rep["results"][0]["status"] == "kept"
    assert rep["results"][0]["candidate"]["cosine"] == 0.865
    # Both topics byte-identical after the keep verdict (fail-closed).
    assert (store / "topics/feedback/feedback-agi-grey-a.md").read_bytes() == before_a
    assert (store / "topics/feedback/feedback-agi-grey-b.md").read_bytes() == before_b
    decisions = list((state / "consolidation/decisions").glob("*.json"))
    assert decisions and json.loads(decisions[0].read_text(encoding="utf-8"))["status"] == "kept"


# ---- Consolidation loop: merge / update / retire / keep / fail-closed / limit / reindex / rollback ----

def test_consolidate_end_to_end_actions_limits_fail_closed_and_reindex(tmp_path):
    store, state, ws, env = _make_structured_store(tmp_path)
    _write_topic(
        store, "feedback-dup-one",
        desc="agy 支持完整 Gemini 4 模型 ID 并展示周与 5h 额度",
        body="agy 须支持完整 Neon、Carbon、Hydrogen 模型 ID，effort 默认 Neon，同步展示周额度与 5 小时额度。",
    )
    _write_topic(
        store, "feedback-dup-two",
        desc="agy 应支持完整 Gemini 4 ID 与双桶额度",
        body="agy 模型校验接受完整 Neon、Carbon、Hydrogen ID，effort 默认 Neon、orchestrator 单列，周与 5 小时额度保留缺失回退。",
        status="hypothesis",
    )
    _write_topic(
        store, "feedback-stale-old",
        desc="旧版已过期实验开关",
        body="旧实验开关已下线不再使用。",
        status="stale", updated="2025-01-01",
    )
    _write_topic(
        store, "feedback-public-a",
        desc="公开规则 A",
        body="公开规则正文完全一致，长度超过八十个字符用于触发重复候选，验证公开主题必须人工审批不能自动合并。公开规则正文完全一致，长度超过八十个字符用于触发重复候选。",
        publish="public",
    )
    _write_topic(
        store, "feedback-public-b",
        desc="公开规则 B",
        body="公开规则正文完全一致，长度超过八十个字符用于触发重复候选，验证公开主题必须人工审批不能自动合并。公开规则正文完全一致，长度超过八十个字符用于触发重复候选。",
        publish="public",
    )
    _run(MEMORY_PY, "regenerate-index", env=env)
    _run(MEMCTL, "init", env=env)

    fixture = tmp_path / "judge.json"
    fixture.write_text(json.dumps({
        "by_key": {
            "feedback-dup-one|feedback-dup-two": {
                "classification": "near_duplicate",
                "action": "merge",
                "into": "feedback-dup-one",
                "absorb": "feedback-dup-two",
                "merged_summary": "agy 支持完整 Gemini 4 模型 ID、orchestrator 单列及双桶额度回退",
                "merged_body": "# agy 支持完整 Gemini 4 模型 ID、orchestrator 单列及双桶额度回退\n\nagy 须支持完整 Neon、Carbon、Hydrogen 模型 ID，effort 默认 Neon、orchestrator 单列；周与 5 小时额度同步展示并保留缺失回退。",
                "diff_notes": ["补充 orchestrator 单列", "补充缺失回退语义"],
                "reason": "核心断言一致，仅少量细节差异",
                "evidence": "两条均规定 Neon/Carbon/Hydrogen 完整 ID 与周/5h 双额度桶",
                "confidence": 0.94,
            },
            "feedback-stale-old": {
                "classification": "retire",
                "action": "retire",
                "redirect_to": None,
                "reason": "超过 90 天且明确已下线",
                "evidence": "status=stale updated=2025-01-01",
                "confidence": 0.92,
            },
        }
    }, ensure_ascii=False), encoding="utf-8")

    # 1. Dry-run plans without mutating store.
    dry = json.loads(_run(
        CONSOLIDATE_PY, "--store", str(store), "--state", str(state), "--workspace", str(ws),
        "--refresh-candidates", "--dry-run", "--limit", "5", "--llm-response", str(fixture),
        "--no-reindex", "--now", "2026-12-06T04:30:00+08:00", "--json", env=env,
    ).stdout)
    assert dry["dry_run"] is True
    assert dry["active_topics_before"] == 5 and dry["active_topics_after"] == 5
    assert dry["needs_review"] == 1  # public pair rejected fail-closed!
    assert any("publish=public" in item["reason"] for item in dry["needs"])

    # 2. Limit N=1 applies only 1 mutation and triggers reindex command.
    reindex_marker = tmp_path / "reindex.ran"
    reindex_cmd = f"{sys.executable} -c \"from pathlib import Path; Path('{reindex_marker}').write_text('ok')\""
    run1 = json.loads(_run(
        CONSOLIDATE_PY, "--store", str(store), "--state", str(state), "--workspace", str(ws),
        "--refresh-candidates", "--limit", "1", "--llm-response", str(fixture),
        "--reindex-cmd", reindex_cmd, "--now", "2026-12-06T04:31:00+08:00", "--json", env=env,
    ).stdout)
    assert run1["applied"] == 1
    assert run1["active_topics_after"] == 4
    assert run1["reindex"]["ok"] is True and reindex_marker.read_text() == "ok"
    assert any(r["status"] == "deferred_limit" for r in run1["results"])
    # Decision receipt and backup exist, and ledger attribution is NOT rick!
    assert list((state / "consolidation/decisions").glob("*.json"))
    ledger_line = json.loads((state / "consolidation/ledger.jsonl").read_text().splitlines()[-1])
    assert ledger_line["agent"] != "rick" and ledger_line["before_sha256"] and ledger_line["after_sha256"]

    # 3. Second run picks up remaining stale topic (retire) and fails visibly if reindex fails!
    run2 = _run(
        CONSOLIDATE_PY, "--store", str(store), "--state", str(state), "--workspace", str(ws),
        "--refresh-candidates", "--limit", "5", "--llm-response", str(fixture),
        "--reindex-cmd", f"{sys.executable} -c 'import sys; sys.exit(2)'",
        "--now", "2026-12-06T04:32:00+08:00", "--json", env=env, check=False,
    )
    assert run2.returncode == 1
    rep2 = json.loads(run2.stdout)
    assert rep2["applied"] == 1 and rep2["active_topics_after"] == 3
    assert rep2["reindex"]["ok"] is False
    # Public pair remained completely untouched across both runs!
    assert (store / "topics/feedback/feedback-public-a.md").is_file()
    assert (store / "topics/feedback/feedback-public-b.md").is_file()
    _run(MEMORY_PY, "doctor", env=env)
    _run(MEMCTL, "verify", env=env)


def test_consolidate_fail_closed_on_bad_llm_unsupported_action_and_stale_candidates(tmp_path):
    store, state, ws, env = _make_structured_store(tmp_path)
    p1 = _write_topic(store, "feedback-x-one", desc="规则甲", body="完全相同的长正文用于生成合并候选，长度需要达到八十字符以上以便稳定命中。完全相同的长正文用于生成合并候选，长度需要达到八十字符以上。")
    p2 = _write_topic(store, "feedback-x-two", desc="规则乙", body="完全相同的长正文用于生成合并候选，长度需要达到八十字符以上以便稳定命中。完全相同的长正文用于生成合并候选，长度需要达到八十字符以上。")
    _run(MEMORY_PY, "regenerate-index", env=env)
    before1, before2 = p1.read_bytes(), p2.read_bytes()

    # Unsupported action ("delete") -> fail-closed!
    bad_fixture = tmp_path / "bad.json"
    bad_fixture.write_text(json.dumps({
        "action": "delete", "reason": "drop", "evidence": "none", "confidence": 0.99,
    }), encoding="utf-8")
    rep = json.loads(_run(
        CONSOLIDATE_PY, "--store", str(store), "--state", str(state), "--workspace", str(ws),
        "--refresh-candidates", "--llm-response", str(bad_fixture), "--no-reindex",
        "--now", "2026-12-06T04:30:00+08:00", "--json", env=env,
    ).stdout)
    assert rep["applied"] == 0 and rep["needs_review"] == 1
    assert p1.read_bytes() == before1 and p2.read_bytes() == before2

    # Stale candidate file (> 120 minutes old) -> refused (exit 1)!
    stale_run = _run(
        CONSOLIDATE_PY, "--store", str(store), "--state", str(state), "--workspace", str(ws),
        "--max-age-minutes", "30", "--llm-response", str(bad_fixture), "--no-reindex",
        "--now", "2026-12-06T09:00:00+08:00", env=env, check=False,
    )
    assert stale_run.returncode == 1 and "stale" in stale_run.stderr


# ---- F & G: dispatch append default & agy token accounting -----------------

def test_dispatch_append_defaults_to_queue_and_supports_now(tmp_path):
    # Verify dispatch.sh parses default mode=queue and explicit --now on an active fake task.
    text = DISPATCH_SH.read_text(encoding="utf-8")
    assert "mode=queue PROMPT_FILE=\"\"" in text
    assert "--now) mode=now; shift ;;" in text

    # Exercise live append through dispatch.sh with mocked systemctl + tasks dir.
    tasks = tmp_path / "tasks"
    d = tasks / "demo-task-20261206-000000"
    d.mkdir(parents=True)
    (d / "meta.env").write_text("AGENT=agy\nNAME=demo\nCWD=/root\nMODEL=gemini-4-neon-high\nNOTIFY=none\n")
    (d / "inbox-state").write_text("accepting\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "systemctl").write_text("#!/bin/sh\necho active\n")
    (bindir / "systemctl").chmod(0o755)
    env = {
        k: v for k, v in os.environ.items() if k != "AGENT_DISPATCH_TASK_ID"
    }
    env.update(AGENT_DISPATCH_BASE=str(tasks), PATH=f"{bindir}:{os.environ['PATH']}")

    r_default = subprocess.run(
        ["bash", str(DISPATCH_SH), "append", d.name],
        input="scope addition\n", text=True, capture_output=True, env=env, check=True,
    )
    assert "mode=queue" in r_default.stdout
    assert list((d / "inbox").glob("*-queue.md"))

    r_now = subprocess.run(
        ["bash", str(DISPATCH_SH), "append", d.name, "--now"],
        input="urgent correction\n", text=True, capture_output=True, env=env, check=True,
    )
    assert "mode=now" in r_now.stdout
    assert list((d / "inbox").glob("*-now.md"))


def test_agy_usage_populates_tokens_from_attempts_including_interrupted_results(tmp_path, monkeypatch):
    ops = _load_module("_test_tq_ops_agy_usage", TASK_QUEUE_OPS)
    # Fail loudly if agy_usage ever tries to spawn `agy models`.
    monkeypatch.setattr(ops, "_agy_available_models", lambda: (_ for _ in ()).throw(AssertionError("must not shell out")))

    d = tmp_path / "agy-interrupted-20261206-164210"
    d.mkdir()
    (d / "meta.env").write_text("ID=agy-interrupted\nAGENT=agy\nMODEL=gemini-4-hydrogen-medium\n")
    (d / "result.env").write_text("STATE=cancelled\nMODEL_USED=gemini-4-hydrogen-medium\n")
    # Attempt 1: 1 DONE step + identical result.usage.
    (d / "attempt1.jsonl").write_text("\n".join([
        json.dumps({"event": "init", "conversation_id": "conv-1", "init": {"model": "gemini-4-hydrogen-medium"}}),
        json.dumps({"event": "step_update", "step_update": {"step_index": 1, "state": "DONE", "usage": {
            "input_tokens": 1000, "output_tokens": 200, "cache_read_tokens": 5000,
        }}}),
        json.dumps({"event": "result", "result": {"conversation_id": "conv-1", "status": "ERROR", "error": "interrupted", "usage": {
            "input_tokens": 1000, "output_tokens": 200, "cache_read_tokens": 5000, "total_tokens": 1200,
        }}}),
    ]) + "\n", encoding="utf-8")
    # Attempt 2: killed mid-step so 0 DONE steps, but result.usage reports cumulative delta!
    (d / "attempt2.jsonl").write_text("\n".join([
        json.dumps({"event": "init", "conversation_id": "conv-1", "init": {"model": "gemini-4-hydrogen-medium"}}),
        json.dumps({"event": "result", "result": {"conversation_id": "conv-1", "status": "ERROR", "error": "interrupted", "usage": {
            "input_tokens": 2500, "output_tokens": 550, "cache_read_tokens": 9000, "total_tokens": 3050,
        }}}),
    ]) + "\n", encoding="utf-8")

    usage = ops.agy_usage(d)
    assert usage is not None
    bucket = usage["gemini-4-hydrogen-medium"]
    assert bucket["in"] == 2500
    assert bucket["out"] == 550
    assert bucket["cache_r"] == 9000

    # Mixed attempt: DONE steps plus an interrupted partial step captured in cumulative result.usage delta.
    d2 = tmp_path / "agy-mixed-20261206-164500"
    d2.mkdir()
    (d2 / "meta.env").write_text("ID=agy-mixed\nAGENT=agy\nMODEL=gemini-4-hydrogen-medium\n")
    (d2 / "result.env").write_text("STATE=cancelled\nMODEL_USED=gemini-4-hydrogen-medium\n")
    (d2 / "attempt1.jsonl").write_text("\n".join([
        json.dumps({"event": "init", "conversation_id": "conv-2", "init": {"model": "gemini-4-hydrogen-medium"}}),
        json.dumps({"event": "step_update", "step_update": {"step_index": 1, "state": "DONE", "usage": {
            "input_tokens": 1000, "output_tokens": 200, "cache_read_tokens": 5000,
        }}}),
        json.dumps({"event": "result", "result": {"conversation_id": "conv-2", "status": "ERROR", "usage": {
            "input_tokens": 1000, "output_tokens": 200, "cache_read_tokens": 5000,
        }}}),
    ]) + "\n", encoding="utf-8")
    (d2 / "attempt2.jsonl").write_text("\n".join([
        json.dumps({"event": "init", "conversation_id": "conv-2", "init": {"model": "gemini-4-hydrogen-medium"}}),
        json.dumps({"event": "step_update", "step_update": {"step_index": 2, "state": "DONE", "usage": {
            "input_tokens": 500, "output_tokens": 100, "cache_read_tokens": 1000,
        }}}),
        json.dumps({"event": "result", "result": {"conversation_id": "conv-2", "status": "ERROR", "usage": {
            "input_tokens": 2000, "output_tokens": 400, "cache_read_tokens": 7000,
        }}}),
    ]) + "\n", encoding="utf-8")
    mixed = ops.agy_usage(d2)["gemini-4-hydrogen-medium"]
    assert (mixed["in"], mixed["out"], mixed["cache_r"]) == (2000, 400, 7000)

    # First attempt on an already-lived conversation (no prev_result_usage): stay steps-only.
    d3 = tmp_path / "agy-noprev-20261206-164600"
    d3.mkdir()
    (d3 / "meta.env").write_text("ID=agy-noprev\nAGENT=agy\nMODEL=gemini-4-hydrogen-medium\n")
    (d3 / "result.env").write_text("STATE=ok\nMODEL_USED=gemini-4-hydrogen-medium\n")
    (d3 / "attempt1.jsonl").write_text("\n".join([
        json.dumps({"event": "init", "conversation_id": "conv-3", "init": {"model": "gemini-4-hydrogen-medium"}}),
        json.dumps({"event": "step_update", "step_update": {"step_index": 6, "state": "DONE", "usage": {
            "input_tokens": 2200, "output_tokens": 43, "cache_read_tokens": 8872,
        }}}),
        json.dumps({"event": "result", "result": {"conversation_id": "conv-3", "status": "OK", "usage": {
            "input_tokens": 23684, "output_tokens": 43, "cache_read_tokens": 8872,
        }}}),
    ]) + "\n", encoding="utf-8")
    noprev = ops.agy_usage(d3)["gemini-4-hydrogen-medium"]
    assert (noprev["in"], noprev["out"]) == (2200, 43)


def test_consolidate_execute_refuses_stale_before_sha_after_interim_edit(tmp_path):
    store = tmp_path / "store"
    state = tmp_path / "state"
    for kind in ("feedback", "lessons", "decision", "project", "incident", "reference"):
        (store / "topics" / kind).mkdir(parents=True)
    (store / "MEMORY.md").write_text("## 共享记忆\n", encoding="utf-8")
    tpl = (
        "---\nname: {slug}\ndescription: \"{desc}\"\nmetadata:\n  type: feedback\n"
        "  updated: 2026-12-06\n  scope: engineering\n  salience: normal\n"
        "  status: verified\n  tags: \"agy, quota\"\n  publish: private\n  agent: test-agent\n---\n\n"
        "# {desc}\n\n{body}\n"
    )
    p1 = store / "topics" / "feedback" / "feedback-alpha-contract.md"
    p2 = store / "topics" / "feedback" / "feedback-alpha-contract-dup.md"
    p1.write_text(tpl.format(slug="feedback-alpha-contract", desc="alpha rule",
                             body="Alpha survivor paragraph with enough detail."), encoding="utf-8")
    p2.write_text(tpl.format(slug="feedback-alpha-contract-dup", desc="alpha rule copy",
                             body="Alpha duplicate paragraph with same rule."), encoding="utf-8")
    cons = _load_module("_test_consolidate_sha_guard", CONSOLIDATE_PY)
    topics = cons.load_active_topics(store)
    involved = {s: topics[s] for s in ("feedback-alpha-contract", "feedback-alpha-contract-dup")}
    decision = {
        "action": "merge",
        "into": "feedback-alpha-contract",
        "absorb": "feedback-alpha-contract-dup",
        "merged_summary": "alpha rule",
        "merged_body": "# alpha rule\n\nStale merged body from review snapshot.",
        "diff_notes": ["无新增差异"],
        "reason": "duplicate",
        "evidence": "same",
        "confidence": 0.9,
    }
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "AGENT_DISPATCH", "AI_AGENT", "OPENCLAW"))}
    (tmp_path / "home").mkdir()
    env.update(HOME=str(tmp_path / "home"), SHARED_MEMORY_DIR=str(store),
               SHARED_MEMORY_STATE=str(state), SHARED_MEMORY_EMBEDDING_DB="", MEMCTL_AGENT="test-agent")

    # Mutate survivor after judging snapshot was taken.
    p1.write_text(p1.read_text(encoding="utf-8") + "\nINTERIM-EDIT-MARKER must survive.\n", encoding="utf-8")
    with pytest.raises(cons.ConsolidationError, match="modified after review"):
        cons._execute_action(
            decision=decision, involved=involved, store=store,
            env=env, allow_public=False, backup_dir=tmp_path / "backups",
        )
    assert "INTERIM-EDIT-MARKER must survive." in p1.read_text(encoding="utf-8")


def test_intake_update_existing_refuses_stale_before_sha(tmp_path, monkeypatch):
    monkeypatch.setenv("MEMORY_INTAKE_ASSERTION", "off")  # this test pins the sha guard, not the model
    store = tmp_path / "store"
    (store / "topics" / "feedback").mkdir(parents=True)
    target = store / "topics" / "feedback" / "feedback-alpha.md"
    target.write_text(
        "---\nname: feedback-alpha\ndescription: \"alpha\"\nmetadata:\n  type: feedback\n"
        "  updated: 2026-12-06\n  scope: engineering\n  salience: normal\n"
        "  status: verified\n  publish: private\n  agent: test-agent\n---\n\n# alpha\n\nOriginal fact.\n",
        encoding="utf-8",
    )
    intake = _load_module("_test_intake_sha_guard", INTAKE_PY)
    orig_parse_tags = intake.parse_tags

    def mutate_mid_flight(raw):
        target.write_text(target.read_text(encoding="utf-8") + "\nCONCURRENT-EDIT.\n", encoding="utf-8")
        return orig_parse_tags(raw)

    monkeypatch.setattr(intake, "parse_tags", mutate_mid_flight)
    with pytest.raises(intake.IntakeError, match="modified before update"):
        intake._update_existing_topic_locked(
            store, "feedback-alpha",
            {"conclusion": "New orthogonal detail.", "tags": ["ops"], "salience": "normal"},
        )
    assert "CONCURRENT-EDIT." in target.read_text(encoding="utf-8")


def test_consolidate_rate_limit_pauses_and_retries_historical_rate_limit(tmp_path):
    store, state, ws, env = _make_structured_store(tmp_path)
    body_a = "完全相同的长正文甲用于生成合并候选，长度需要达到八十字符以上以便稳定命中。完全相同的长正文甲用于生成合并候选，长度需要达到八十字符以上。"
    body_b = "完全相同的长正文乙用于生成另一组合并候选，内容与甲不同避免交叉，长度需要达到八十字符以上。完全相同的长正文乙用于生成另一组合并候选，长度需要达到八十字符以上。"
    _write_topic(store, "feedback-rl-a1", desc="限额规则甲一", body=body_a)
    _write_topic(store, "feedback-rl-a2", desc="限额规则甲二", body=body_a)
    _write_topic(store, "feedback-rl-b1", desc="限额规则乙一", body=body_b)
    _write_topic(store, "feedback-rl-b2", desc="限额规则乙二", body=body_b)
    _run(MEMORY_PY, "regenerate-index", env=env)

    calls = tmp_path / "rl-calls.txt"
    fake = tmp_path / "limited.py"
    fake.write_text(
        f'import sys, pathlib\n'
        f'pathlib.Path({str(calls)!r}).open("a").write("x")\n'
        f'sys.exit(\'Error: provider: {{"type":"error","error":{{"type":"rate_limit_error","message":"2056"}}}}\')\n',
        encoding="utf-8",
    )
    rl_env = {**env, "MEMORY_LLM_CMD": f"{sys.executable} {fake}"}
    proc = _run(
        CONSOLIDATE_PY, "--store", str(store), "--state", str(state), "--workspace", str(ws),
        "--refresh-candidates", "--no-reindex",
        "--now", "2026-12-26T03:30:00+08:00", "--json", env=rl_env, check=False,
    )
    assert proc.returncode == 1
    assert calls.read_text(encoding="utf-8") == "x"  # stopped after 1st rate-limit hit
    rep = json.loads(proc.stdout)
    assert rep["paused"] == "rate_limit"
    assert rep["needs_review"] == 0
    decisions_dir = state / "consolidation" / "decisions"
    assert not list(decisions_dir.glob("*.json")) if decisions_dir.exists() else True

    # A legacy needs_review receipt recorded because of rate_limit_error is retried
    # instead of staying permanently skipped_idempotent.
    key = rep["results"][0]["idempotency_key"]
    decisions_dir.mkdir(parents=True, exist_ok=True)
    (decisions_dir / f"{key}.json").write_text(json.dumps({
        "idempotency_key": key,
        "status": "needs_review",
        "action": "keep",
        "reason": 'LLM judgment failed (fail-closed): {"type":"error","error":{"type":"rate_limit_error","message":"2056"}}',
    }), encoding="utf-8")
    keep_fixture = tmp_path / "keep.json"
    keep_fixture.write_text(json.dumps({
        "action": "keep", "classification": "distinct",
        "reason": "保留独立主题", "evidence": "两者关注点不同", "confidence": 0.9,
    }, ensure_ascii=False), encoding="utf-8")
    rep2 = json.loads(_run(
        CONSOLIDATE_PY, "--store", str(store), "--state", str(state), "--workspace", str(ws),
        "--refresh-candidates", "--llm-response", str(keep_fixture), "--no-reindex",
        "--now", "2026-12-26T03:35:00+08:00", "--json", env=env,
    ).stdout)
    assert rep2["paused"] is None
    assert rep2["kept"] >= 1
    assert rep2["skipped"] == 0


def test_consolidate_skips_retire_unused_nominations_by_default(tmp_path):
    store, state, ws, env = _make_structured_store(tmp_path)
    _write_topic(
        store, "feedback-unused-hyp",
        desc="长期未召回的假设主题",
        body="用于验证 consolidate 默认跳过 retire.py 的 unused 提名。",
        status="hypothesis",
        updated="2026-10-01",
    )
    _run(MEMORY_PY, "regenerate-index", env=env)
    state.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in env.items() if k not in ("SHARED_MEMORY_USAGE_RULE", "SHARED_MEMORY_CONSOLIDATE_UNUSED")}
    (state / "recall.jsonl").write_text(
        json.dumps({"ts": "2026-10-01T00:00:00+08:00", "source": "python-search", "topics": ["other-topic"]}) + "\n"
        + json.dumps({"ts": "2026-12-20T00:00:00+08:00", "source": "python-search", "topics": ["other-topic"]}) + "\n",
        encoding="utf-8",
    )
    # Fixture would retire if called; default consolidate must NOT consume `unused`.
    fixture = tmp_path / "retire-fixture.json"
    fixture.write_text(json.dumps({
        "action": "retire", "classification": "retire", "redirect_to": None,
        "reason": "fixture retire", "evidence": "unused", "confidence": 0.95,
    }), encoding="utf-8")

    rep_default = json.loads(_run(
        CONSOLIDATE_PY, "--store", str(store), "--state", str(state), "--workspace", str(ws),
        "--refresh-candidates", "--llm-response", str(fixture), "--no-reindex",
        "--now", "2026-12-26T04:00:00+08:00", "--json", env=env,
    ).stdout)
    # retire.py nominated it, but consolidate skipped it without calling LLM or archiving.
    retire_json = json.loads((state / "retirement-candidates.json").read_text(encoding="utf-8"))
    assert any(c["slug"] == "feedback-unused-hyp" and c["reason"] == "unused" for c in retire_json["candidates"])
    assert rep_default["candidates_total"] == 0
    assert rep_default["applied"] == 0
    assert "status: historical" not in (store / "topics/feedback/feedback-unused-hyp.md").read_text(encoding="utf-8")

    # Explicit opt-in (--include-unused) processes the nomination normally.
    rep_optin = json.loads(_run(
        CONSOLIDATE_PY, "--store", str(store), "--state", str(state), "--workspace", str(ws),
        "--refresh-candidates", "--include-unused", "--llm-response", str(fixture), "--no-reindex",
        "--now", "2026-12-26T04:05:00+08:00", "--json", env=env,
    ).stdout)
    assert rep_optin["candidates_total"] == 1
    assert rep_optin["applied"] == 1
    assert "status: historical" in (store / "topics/feedback/feedback-unused-hyp.md").read_text(encoding="utf-8")


def test_similarity_strips_dreaming_template_shell_for_unrelated_lessons():
    sim = _load_module("similarity_shell_test", SCRIPTS / "similarity.py")
    topic_a = {
        "slug": "lessons-dreaming-2026-12-16-17-20",
        "description": "凡受夏令时影响的定时任务，所有调度行必须由同一季节性真源生成。",
        "meta": {"type": "lessons", "scope": "engineering", "publish": "public"},
        "body": (
            "## Dreaming 晋升 2026-12-16（17-20）\n\n"
            "<!-- openclaw-memory-promotion:memory:memory/2026-12-16.md:17:20 -->\n"
            "- 凡受夏令时影响的定时任务，所有调度行必须由同一季节性真源生成。\n"
            "- Source: memory/2026-12-16.md:17-20 (reviewed 2026-12-21; SHA256 bb76e805f8b4274d74ccac5ef42ac8aabe815b5b83d85ad3a0030b6b8da0be3c)\n"
        ),
    }
    topic_b = {
        "slug": "lessons-dreaming-2026-12-20-11-14",
        "description": "Safari/WebKit 可能跳过 prefers-reduced-transparency 条件块；透明弱化样式必须提供回退路径。",
        "meta": {"type": "lessons", "scope": "engineering", "publish": "public"},
        "body": (
            "## Dreaming 晋升 2026-12-20（11-14）\n\n"
            "<!-- openclaw-memory-promotion:memory:memory/2026-12-20.md:11:14 -->\n"
            "- Safari/WebKit 可能跳过 prefers-reduced-transparency 条件块；透明弱化样式必须提供回退路径。\n"
            "- Source: memory/2026-12-20.md:11-14 (reviewed 2026-12-26; SHA256 6ea34987bd32844ea26a22ca7db784c9c20b507891dbd0bf2aae402fd27eb2da)\n"
        ),
    }
    # Even when embedding cosine is high because both carry identical boilerplate embeddings,
    # stripping the dreaming template shell drops lexical Jaccard below the recall floor.
    embs = {topic_a["slug"]: [1.0, 0.0], topic_b["slug"]: [0.95, 0.3122]}
    assert sim.pair_candidate_signal(topic_a, topic_b, embeddings=embs) is None

    # Genuinely identical substantive conclusions still match via exact_body or lexical overlap.
    topic_dup = {
        **topic_b,
        "slug": "lessons-dreaming-2026-12-22-9-12",
        "description": topic_a["description"],
        "body": (
            "## Dreaming 晋升 2026-12-22（9-12）\n\n"
            "<!-- openclaw-memory-promotion:memory:memory/2026-12-22.md:9:12 -->\n"
            "- 凡受夏令时影响的定时任务，所有调度行必须由同一季节性真源生成。\n"
            "- Source: memory/2026-12-22.md:9-12 (reviewed 2026-12-27; SHA256 1111111111111111111111111111111111111111111111111111111111111111)\n"
        ),
    }
    sig = sim.pair_candidate_signal(topic_a, topic_dup, embeddings={})
    assert sig is not None and sig["lexical_jaccard"] == 1.0


def test_generated_dream_slug_uses_source_stem_and_line_range():
    sim = _load_module("similarity_stem_test", SCRIPTS / "similarity.py")
    assert sim._slug_tokens_text("lessons-dreaming-weekly-notes-14-21") == ""
    assert sim._slug_tokens_text("lessons-dreaming-review") == "lessons dreaming review"
