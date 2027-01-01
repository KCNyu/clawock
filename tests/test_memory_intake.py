"""Dispatch/task intake: raw words are queued privately, a model distils them, and
only a screened one-line conclusion reaches the store."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
INTAKE = ROOT / "ops/host/shared-memory/scripts/intake.py"
PUBLISH = ROOT / "ops/host/shared-memory/scripts/publish.py"


def write_topic(path, slug, description, body, *, publish="public", order=1, separator="false"):
    path.write_text(f"""---
name: {slug}
description: "{description}"
metadata:
  type: feedback
  updated: 2026-11-13
  scope: engineering
  salience: high
  status: verified
  tags: "issues, dispatch"
  publish: {publish}
  agent: rick
  order: {order}
  separator: {separator}
---

{body}
""")


def make_store(root):
    store = root / "store"
    (store / "indexes").mkdir(parents=True)
    (store / "archive").mkdir()
    (store / "indexes/MEMORY-host.md").write_text("# Host\n\n- a rule\n")
    (store / "indexes/routes.tsv").write_text("*\tindexes/MEMORY-host.md\n")
    (store / "indexes/redirects.tsv").write_text("# old\tnew\n")
    (store / "MEMORY.md").write_text("# Index\n\n- `indexes/MEMORY-host.md` — host\n")
    write_topic(store / "feedback-issue-handling-sop.md", "feedback-issue-handling-sop",
                "派 agent 处理 issues 时必须带 kcn 的原话：不要信任 issue 描述，独立复现或反证后再修或关",
                "# SOP\n\n不要信任 issue 描述，先独立复现。", order=1)
    return store


def make_repo(root, store):
    repo = root / "repo"
    repo.mkdir()
    (repo / "ops/host/shared-memory").mkdir(parents=True)
    env = env_for(root, store, repo)
    subprocess.run([sys.executable, str(PUBLISH), "--write", "--repo", str(repo),
                    "--store", str(store)], env=env, check=True, capture_output=True, text=True)
    return repo


def env_for(root, store, repo):
    return {**os.environ,
            "SHARED_MEMORY_DIR": str(store),
            "SHARED_MEMORY_STATE": str(root / "state"),
            "SHARED_MEMORY_HISTORY": "0",
            "MEMORY_LLM_MODEL": "test/model",
            "OPENCLAW_WORKSPACE": str(repo)}


def prompt(task, words, extra=""):
    task.mkdir(parents=True)
    (task / "prompt.md").write_text(
        f"【kcn 的原话】（唯一需求来源，逐字）\n\n「{words}」\n\n{extra}"
        "【事实线索】\n- material\n\n---\n【派发约定】这是无人值守的独立任务。\n")


def run(env, root, store, repo, *args):
    return subprocess.run([sys.executable, str(INTAKE), "--store", str(store),
                           "--repo", str(repo), *args], env=env, capture_output=True, text=True,
                          timeout=60)


def capture(env, task, stage="dispatch"):
    result = subprocess.run([sys.executable, str(INTAKE), "capture", "--task-dir", str(task),
                             "--stage", stage], env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def queue_item(root, name):
    path = root / "state/intake/queue" / name
    return json.loads(path.read_text())


def test_a_private_topic_description_never_reaches_the_model_prompt():
    import importlib.util
    spec = importlib.util.spec_from_file_location("intake_for_test", INTAKE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    topics = [
        {"slug": "project-private", "description": "private deployment note", "tags": "",
         "salience": "normal", "publish": "private", "body": ""},
        {"slug": "feedback-public", "description": "public rule", "tags": "",
         "salience": "high", "publish": "public", "body": ""},
    ]
    prompt = module.curator_prompt(
        {"stage": "dispatch", "task_id": "x", "user_words": "记住这条", "result": {}}, topics)
    assert "public rule" in prompt
    assert "private deployment note" not in prompt


def test_private_topics_do_not_crowd_public_rules_out_of_the_catalogue():
    import importlib.util
    spec = importlib.util.spec_from_file_location("intake_catalogue_test", INTAKE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    topics = [{"slug": f"feedback-private-{i}", "description": "private note",
               "publish": "private"} for i in range(80)]
    topics.append({"slug": "feedback-public", "description": "public rule",
                   "publish": "public"})
    prompt = module.curator_prompt(
        {"stage": "dispatch", "task_id": "x", "user_words": "记住这条", "result": {}}, topics)
    assert "feedback-public: public rule" in prompt
    assert "private note" not in prompt


def test_capture_keeps_the_owners_words_and_drops_the_contract(tmp_path):
    store = make_store(tmp_path)
    repo = make_repo(tmp_path, store)
    env = env_for(tmp_path, store, repo)
    task = tmp_path / "tasks/verify-issues-20261113-211235"
    prompt(task, "以后派 agent 处理 issues 时，不要完全信任 issue 的描述，先独立复现。")
    result = capture(env, task)
    item = queue_item(tmp_path, "verify-issues-20261113-211235-dispatch.json")
    assert "不要完全信任 issue 的描述" in item["user_words"]
    assert "无人值守" not in item["user_words"]
    assert item["task_id"] == "verify-issues-20261113-211235"
    assert result["queued"].endswith(".json")


def test_a_repeat_is_skipped_by_the_existing_topic_not_written_again(tmp_path):
    store = make_store(tmp_path)
    repo = make_repo(tmp_path, store)
    env = env_for(tmp_path, store, repo)
    task = tmp_path / "tasks/verify-issues-2"
    prompt(task, "以后派 agent 处理 issues 时，不要完全信任 issue 的描述，先独立复现。")
    capture(env, task)
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps({
        "store": True, "kind": "rule", "summary": "处理 issue 前先独立复现",
        "conclusion": "处理 issue 前先独立复现或反证，不照描述直接改代码",
        "slug": "feedback-reproduce-issue-claims", "scope": "engineering",
        "salience": "high", "publish": "private", "tags": ["issues"],
        "confidence": 0.9, "reason": "重复出现", "existing_topic": "feedback-issue-handling-sop"}))
    result = run(env, tmp_path, store, repo, "run", "--limit", "1", "--llm-response", str(reply))
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["skipped"] == 1 and summary["written"] == 0
    assert summary["results"][0]["existing_topic"] == "feedback-issue-handling-sop"
    assert not (store / "feedback-reproduce-issue-claims.md").exists()
    assert not (tmp_path / "state/intake/queue/verify-issues-2-dispatch.json").exists()


def test_a_rephrased_repeat_is_caught_without_the_models_help(tmp_path):
    store = make_store(tmp_path)
    repo = make_repo(tmp_path, store)
    env = env_for(tmp_path, store, repo)
    task = tmp_path / "tasks/verify-issues-2b"
    prompt(task, "以后派 agent 处理 issues 时，不要完全信任 issue 的描述，先独立复现。")
    capture(env, task)
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps({
        "store": True, "kind": "rule", "summary": "处理 issue 前先独立复现",
        "conclusion": "派 agent 处理 issues 时不要信任 issue 描述，先独立复现再修",
        "slug": "feedback-issue-claims", "scope": "engineering", "salience": "high",
        "publish": "private", "tags": [], "confidence": 0.9, "reason": "重复",
        "existing_topic": None}))
    result = run(env, tmp_path, store, repo, "run", "--limit", "1", "--llm-response", str(reply))
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["skipped"] == 1 and summary["written"] == 0
    assert summary["results"][0]["existing_topic"] == "feedback-issue-handling-sop"


def test_new_rule_is_written_without_the_raw_quote(tmp_path):
    store = make_store(tmp_path)
    repo = make_repo(tmp_path, store)
    env = env_for(tmp_path, store, repo)
    task = tmp_path / "tasks/verify-issues-3"
    words = "以后新增 host 脚本的时候，安装器清单和 --check 要一起改。"
    prompt(task, words)
    capture(env, task)
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps({
        "store": True, "kind": "preference", "summary": "新增 host 脚本要同步安装器清单",
        "conclusion": "新增 host 脚本时必须同步更新安装器清单和对应的自检",
        "slug": "feedback-host-script-installer", "scope": "engineering",
        "salience": "high", "publish": "private", "tags": ["host", "installer"],
        "confidence": 0.9, "reason": "明确要求", "existing_topic": None}))
    result = run(env, tmp_path, store, repo, "run", "--limit", "1", "--llm-response", str(reply))
    assert result.returncode == 0, result.stderr
    topic = (store / "feedback-host-script-installer.md").read_text(encoding="utf-8")
    assert "新增 host 脚本时必须同步更新安装器清单" in topic
    assert "安装器清单和 --check 要一起改" not in topic
    assert "publish: private" in topic and "scope: engineering" in topic
    assert "salience: high" in topic and "status: verified" in topic
    [entry] = json.loads(result.stdout)["results"]
    assert entry["source_kind"] == "distillation" and entry["reviewer"] == "fixture"
    assert entry["candidate_sha256"] == hashlib.sha256(entry["conclusion"].encode()).hexdigest()
    assert entry["response_sha256"] == hashlib.sha256(reply.read_bytes()).hexdigest()


@pytest.mark.parametrize(('conclusion', 'reason'), [
    ('2026-11-13 RKLX 收盘 12.34 美元，减仓一半', 'dated_fact'),
    ('Open the private notes under /srv/desk/private.md', 'private_location'),
    ('Credential: keep this binding for next time', 'credentials'),
])
def test_unsafe_conclusions_remain_outside_the_store(tmp_path, conclusion, reason):
    store = make_store(tmp_path)
    repo = make_repo(tmp_path, store)
    env = env_for(tmp_path, store, repo)
    task = tmp_path / "tasks/verify-issues-4"
    prompt(task, "记住 RKLX 今天收盘 12.34 美元，减仓一半。")
    capture(env, task)
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps({
        "store": True, "kind": "rule", "summary": "RKLX 交易规则",
        "conclusion": conclusion,
        "slug": "feedback-rklx", "scope": "investment", "salience": "high",
        "publish": "private", "tags": [], "confidence": 0.9, "reason": "x",
        "existing_topic": None}))
    args = ("run", "--limit", "1", "--llm-response", str(reply))
    job = tmp_path / "state/intake/queue/verify-issues-4-dispatch.json"
    before = job.read_bytes()
    dry_run = run(env, tmp_path, store, repo, *args, "--dry-run")
    assert json.loads(dry_run.stdout)["failed"] == 1
    assert job.read_bytes() == before
    result = run(env, tmp_path, store, repo, *args)
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["failed"] == 1 and summary["written"] == 0
    assert "contamination" in summary["results"][0]["error"]
    assert reason in summary["results"][0]["error"]
    assert not (store / "feedback-rklx.md").exists()
    pending = queue_item(tmp_path, "verify-issues-4-dispatch.json")
    assert pending["attempts"] == 1 and "contamination" in pending["last_error"]


def test_a_public_rule_is_projected_immediately_and_capped_to_private_on_failure(tmp_path):
    store = make_store(tmp_path)
    repo = make_repo(tmp_path, store)
    env = env_for(tmp_path, store, repo)
    task = tmp_path / "tasks/verify-issues-5"
    prompt(task, "派活之前先查一遍共享记忆，有重复的规则就别再让我说一遍。")
    capture(env, task)
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps({
        "store": True, "kind": "rule", "summary": "派活前先查共享记忆",
        "conclusion": "派发任务前先查共享记忆里的既有规则，避免让 kcn 重复同一要求",
        "slug": "feedback-check-memory-before-dispatch", "scope": "engineering",
        "salience": "high", "publish": "public", "tags": ["dispatch", "memory"],
        "confidence": 0.95, "reason": "kcn 明确要求", "existing_topic": None}))
    result = run(env, tmp_path, store, repo, "run", "--limit", "1", "--llm-response", str(reply))
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["written"] == 1 and summary["results"][0]["publish"] == "public"
    assert "派活前先查共享记忆" in (repo / "MEMORY.md").read_text(encoding="utf-8")
    check = subprocess.run([sys.executable, str(PUBLISH), "--check", "--repo", str(repo),
                            "--store", str(store)], env=env, capture_output=True, text=True)
    assert check.returncode == 0, check.stderr

    # A missing projection target cannot leave a public topic behind: the write is
    # downgraded to private and the topic stays searchable.
    task2 = tmp_path / "tasks/verify-issues-6"
    prompt(task2, "以后写发布脚本前先跑一遍 dry run。")
    capture(env, task2)
    reply2 = tmp_path / "reply2.json"
    reply2.write_text(json.dumps({
        "store": True, "kind": "rule", "summary": "发布前先 dry run",
        "conclusion": "写发布脚本前先跑一遍 dry run，再改真实输出",
        "slug": "feedback-dry-run-before-publish", "scope": "engineering",
        "salience": "high", "publish": "public", "tags": ["release"],
        "confidence": 0.95, "reason": "kcn 明确要求", "existing_topic": None}))
    no_repo = tmp_path / "no-repo"
    no_repo.write_text("not a directory", encoding="utf-8")
    result = run(env, tmp_path, store, no_repo, "run", "--limit", "1",
                 "--llm-response", str(reply2))
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["written"] == 1 and summary["results"][0]["publish"] == "private"
    assert "projection_error" in summary["results"][0]
    topic = (store / "feedback-dry-run-before-publish.md").read_text(encoding="utf-8")
    assert "publish: private" in topic


def test_patrol_briefs_are_never_captured(tmp_path):
    store = make_store(tmp_path)
    repo = make_repo(tmp_path, store)
    env = env_for(tmp_path, store, repo)
    task = tmp_path / "tasks/patrol-round-1"
    prompt(task, "只提 issues 不要改代码，保持对抗性训练。")
    result = subprocess.run([sys.executable, str(INTAKE), "capture", "--task-dir", str(task),
                             "--stage", "dispatch"], env=env, capture_output=True, text=True,
                            timeout=60)
    assert result.returncode == 1
    assert "patrol" in result.stderr
    assert not (tmp_path / "state/intake/queue").exists()


def test_a_queued_patrol_item_is_skipped_without_a_model_call(tmp_path):
    store = make_store(tmp_path)
    repo = make_repo(tmp_path, store)
    env = env_for(tmp_path, store, repo)
    queue = tmp_path / "state/intake/queue"
    queue.mkdir(parents=True)
    item = {"schema": 1, "task_id": "patrol-round-1", "stage": "outcome",
            "created": "2026-11-13T22:40:00+08:00", "prompt_sha256": "x" * 64,
            "user_words": "只提 issues 不要改代码", "result": {}, "attempts": 0, "id": "x"}
    (queue / "patrol-round-1-outcome.json").write_text(json.dumps(item), encoding="utf-8")
    bad_reply = tmp_path / "bad.json"
    bad_reply.write_text("not json", encoding="utf-8")
    result = run(env, tmp_path, store, repo, "run", "--limit", "1",
                 "--llm-response", str(bad_reply))
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["skipped"] == 1 and summary["failed"] == 0
    assert summary["results"][0]["reason"] == "patrol brief is supervisor-generated"


def test_capture_chat_reads_the_private_corpus_and_drops_probes(tmp_path):
    store = make_store(tmp_path)
    repo = make_repo(tmp_path, store)
    env = env_for(tmp_path, store, repo)
    sessions = tmp_path / "openclaw/agents/main/sessions"
    sessions.mkdir(parents=True)
    env["CLAWOCK_OPENCLAW_HOME"] = str(tmp_path / "openclaw")
    conf = tmp_path / "notify.env"
    conf.write_text("NOTIFY_CHANNEL=chat\nNOTIFY_TARGET='Owner'\nTELEGRAM_TARGET=123\n")
    env["AGENT_DISPATCH_NOTIFY_CONF"] = str(conf)
    day = "2026-11-13"
    active, archived, probe, stranger = [f"{n:08x}-1111-2222-3333-444444444444" for n in range(4)]
    (sessions / "sessions.json").write_text(json.dumps({
        "agent:main:chat:direct:owner": {"sessionId": active},
        "agent:main:chat:direct:another": {"sessionId": stranger},
    }))
    for sid, key in ((archived, "agent:main:telegram:direct:123"),
                     (probe, "agent:main:compatibility-check")):
        (sessions / f"{sid}.trajectory.jsonl").write_text(
            json.dumps({"sessionId": sid, "sessionKey": key}) + "\n")
    corpus = repo / "memory/.dreams/session-corpus"
    corpus.mkdir(parents=True)
    source = corpus / f"{day}.txt"
    source.write_text("".join(
        f"[main/sessions/main/{sid}.jsonl#L{n}] User: {words}\n"
        for n, (sid, words) in enumerate([
            (active, "核实原始数据"), (active, "Call memory_search once"),
            (archived, "更新判断"), (probe, "Compatibility test only"),
            (stranger, "其他人的偏好"),
        ], 1)))

    def capture_day():
        proc = run(env, tmp_path, store, repo, "capture-chat", "--date", day, "--workspace", str(repo))
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)["queued"]

    assert capture_day() == 2
    queue = tmp_path / "state/intake/queue"
    assert {json.loads(p.read_text())["user_words"] for p in queue.glob("*.json")} == {
        "核实原始数据", "更新判断"}
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps({"store": False, "reason": "one-off"}))
    legacy = {"task_id": "legacy-probe", "stage": "chat", "id": "legacy", "attempts": 0,
              "result": {"session": f"main/sessions/main/{probe}.jsonl"}}
    (queue / "legacy-probe.json").write_text(json.dumps(legacy))
    trace = sessions / f"{archived}.trajectory.jsonl"
    saved = trace.read_bytes()
    trace.unlink()  # retention can expire a trace while the model is offline
    consumed = run(env, tmp_path, store, repo, "run", "--llm-response", str(reply))
    assert consumed.returncode == 0, consumed.stderr
    assert sorted(r["reason"] for r in json.loads(consumed.stdout)["results"]) == [
        "one-off", "one-off", "outside configured owner DMs"]
    trace.write_bytes(saved)
    assert capture_day() == 0
    assert not list(queue.glob("*.json"))
    with source.open("a") as fp:
        fp.write(f"[main/sessions/main/{active}.jsonl#L9] User: 新的原话\n")
    assert capture_day() == 1


def test_outcome_capture_includes_appended_instructions_and_the_report(tmp_path):
    store = make_store(tmp_path)
    repo = make_repo(tmp_path, store)
    env = env_for(tmp_path, store, repo)
    task = tmp_path / "tasks/verify-issues-7"
    prompt(task, "把 issues 都处理一下。")
    (task / "attempt1.prompt").write_text(
        "【追加指令 11-13 21:23】\n\n「不要信任 issue 本身的描述」\n"
        "\n---\n【共享记忆摘要（仅 worker 上下文）】\n【要求】worker 私有摘要\n", encoding="utf-8")
    (task / "result.env").write_text("STATE=ok\nOUTCOME=DONE\nNEEDS=none\n", encoding="utf-8")
    (task / "runner-summary.txt").write_text("修了 16 条，关了 2 条，证据在 PR 里。", encoding="utf-8")
    capture(env, task, "outcome")
    item = queue_item(tmp_path, "verify-issues-7-outcome.json")
    assert "把 issues 都处理一下" in item["user_words"]
    assert "不要信任 issue 本身的描述" in item["user_words"]
    assert "worker 私有摘要" not in item["user_words"]
    assert item["result"]["OUTCOME"] == "DONE"
    assert "修了 16 条" in item["result"]["report"]


# ---- write-side same-topic assertion (MEMORY_INTAKE_ASSERTION, default on) ----

def _assertion_stub(tmp_path):
    """MEMORY_LLM_CMD stub: one verdict per marker found in the prompt on stdin."""
    stub = tmp_path / "assertion-stub.py"
    calls = tmp_path / "assertion-calls.txt"
    stub.write_text("""import json, sys
from pathlib import Path
prompt = sys.stdin.read()
with Path(sys.argv[1]).open("a") as stream:
    stream.write("call\\n")
if "SAME-CASE" in prompt:
    verdict = {"verdict": "same", "supplement": None, "reason": "reworded repeat"}
elif "EXTENDS-CASE" in prompt:
    verdict = {"verdict": "extends", "supplement": "额度面板须同时展示各额度桶的重置时间",
               "reason": "extra detail"}
elif "DIFFERENT-CASE" in prompt:
    verdict = {"verdict": "different", "supplement": None, "reason": "distinct rule"}
else:
    raise SystemExit(1)
print(json.dumps(verdict, ensure_ascii=False))
""")
    return stub, calls


def make_assertion_store(tmp_path):
    store = tmp_path / "store"
    (store / "indexes").mkdir(parents=True)
    (store / "archive").mkdir()
    (store / "indexes/MEMORY-host.md").write_text("# Host\n")
    (store / "indexes/routes.tsv").write_text("*\tindexes/MEMORY-host.md\n")
    (store / "indexes/redirects.tsv").write_text("# old\tnew\n")
    (store / "MEMORY.md").write_text("# Index\n\n- `indexes/MEMORY-host.md` — host\n")
    (store / "feedback-agi-parser-rule.md").write_text("""---
name: feedback-agi-parser-rule
description: "解析器仅在剩余额度为100%时接受缺失的重置时间"
metadata:
  type: feedback
  updated: 2026-12-10
  scope: engineering
  salience: normal
  status: verified
  tags: "quota, parser"
  publish: private
  agent: rick
---

# 解析器仅在剩余额度为100%时接受缺失的重置时间

解析器中，缺失或空的重置时间仅可与剩余比例精确为1.0配对并返回未消耗状态；比例低于1或其他无效字段仍须拒绝。
""")
    return store


def run_assertion_case(tmp_path, words, decision, *, env_extra=None):
    store = make_assertion_store(tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "ops/host/shared-memory").mkdir(parents=True)
    env = env_for(tmp_path, store, repo)
    env.update(env_extra or {})
    task = tmp_path / "tasks" / decision["slug"]
    prompt(task, words)
    capture(env, task)
    reply = tmp_path / f"reply-{decision['slug']}.json"
    reply.write_text(json.dumps(decision, ensure_ascii=False), encoding="utf-8")
    result = run(env, tmp_path, store, repo, "run", "--limit", "1", "--llm-response", str(reply))
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout), store, env, task, reply


def test_a_reworded_repeat_records_only_its_provenance_marker(tmp_path):
    stub, calls = _assertion_stub(tmp_path)
    decision = {
        "store": True, "kind": "rule",
        "summary": "额度解析仅在剩余比例恰为百分之百时接受缺失重置时间并标记未消耗",
        "conclusion": "额度解析时，仅当剩余比例恰为百分之百，才可将缺失或空白的重置时间解释为未消耗；"
                      "剩余比例不足百分之百时仍须拒绝该额度窗口 SAME-CASE",
        "slug": "feedback-agi-parser-rule-2", "scope": "engineering", "salience": "normal",
        "publish": "private", "tags": [], "confidence": 0.9, "reason": "同主题换措辞",
        "existing_topic": None,
    }
    summary, store, env, task, reply = run_assertion_case(
        tmp_path, "额度解析里缺失重置时间的规则再说一遍。", decision,
        env_extra={"MEMORY_LLM_CMD": f"{sys.executable} {stub} {calls}"})
    assert summary["updated"] == 1 and summary["written"] == 0
    entry = summary["results"][0]
    assert entry["assertion"]["verdict"] == "same"
    assert entry["assertion"]["source"] == "model"
    body = (store / "feedback-agi-parser-rule.md").read_text(encoding="utf-8")
    marker = f"<!-- memory-intake:{hashlib.sha256(decision['conclusion'].encode()).hexdigest()[:16]} -->"
    assert marker in body
    assert "SAME-CASE" not in body  # the reworded conclusion never lands as a bullet
    assert "\n- (" not in body
    receipt_dir = tmp_path / "state/intake/assertions"
    assert list(receipt_dir.glob("*.json"))

    # Re-running the same capture is idempotent: the marker short-circuits the
    # update and the hash-bound receipt means no second model call either.
    repo = Path(env["OPENCLAW_WORKSPACE"])
    capture(env, task)
    result2 = run(env, tmp_path, store, repo, "run", "--limit", "1", "--llm-response", str(reply))
    summary2 = json.loads(result2.stdout)
    assert summary2["skipped"] == 1 and summary2["written"] == 0 and summary2["updated"] == 0
    assert calls.read_text(encoding="utf-8").strip() == "call"


def test_an_extension_is_appended_marked_as_supplement_not_repeated(tmp_path):
    stub, _calls = _assertion_stub(tmp_path)
    decision = {
        "store": True, "kind": "rule",
        "summary": "额度解析在剩余比例恰为百分之百时接受缺失重置时间并补一个边界",
        "conclusion": "额度解析时，剩余比例恰为百分之百才可将缺失的重置时间解释为未消耗；"
                      "比例不足时仍拒绝该窗口 EXTENDS-CASE",
        "slug": "feedback-agi-parser-rule-3", "scope": "engineering", "salience": "normal",
        "publish": "private", "tags": [], "confidence": 0.9, "reason": "补一个边界",
        "existing_topic": None,
    }
    summary, store, _env, _task, _reply = run_assertion_case(
        tmp_path, "额度解析的边界再补一条。", decision,
        env_extra={"MEMORY_LLM_CMD": f"{sys.executable} {stub} {_calls}"})
    assert summary["updated"] == 1
    entry = summary["results"][0]
    assert entry["assertion"]["verdict"] == "extends"
    body = (store / "feedback-agi-parser-rule.md").read_text(encoding="utf-8")
    import re
    assert re.search(r"- \(\d{4}-\d{2}-\d{2}\) 补充：额度面板须同时展示各额度桶的重置时间", body)
    assert "EXTENDS-CASE" not in body  # only the supplement detail is recorded


def test_a_different_assertion_is_still_appended_in_full(tmp_path):
    stub, _calls = _assertion_stub(tmp_path)
    decision = {
        "store": True, "kind": "rule",
        "summary": "额度解析的窗口拒绝与重置时间校验",
        "conclusion": "额度解析时，剩余比例不足百分之百的额度窗口必须拒绝；重置时间缺失时仅当比例恰为"
                      "百分之百才可接受，其他无效字段仍须拒绝 DIFFERENT-CASE",
        "slug": "feedback-agi-parser-rule-4", "scope": "engineering", "salience": "normal",
        "publish": "private", "tags": [], "confidence": 0.9, "reason": "另一条规则",
        "existing_topic": None,
    }
    summary, store, _env, _task, _reply = run_assertion_case(
        tmp_path, "窗口拒绝规则也要记。", decision,
        env_extra={"MEMORY_LLM_CMD": f"{sys.executable} {stub} {_calls}"})
    assert summary["updated"] == 1
    assert summary["results"][0]["assertion"]["verdict"] == "different"
    body = (store / "feedback-agi-parser-rule.md").read_text(encoding="utf-8")
    assert "DIFFERENT-CASE" in body  # fail-closed: the full conclusion is kept


def test_assertion_model_failure_falls_back_to_the_plain_append(tmp_path):
    stub, calls = _assertion_stub(tmp_path)
    decision = {
        "store": True, "kind": "rule",
        "summary": "额度解析的失败回退验证",
        "conclusion": "额度解析时，剩余比例不足百分之百的额度窗口必须拒绝；缺失的重置时间仅当比例恰为"
                      "百分之百才可接受，其他字段校验不变 NO-NEEDLE",
        "slug": "feedback-agi-parser-rule-5", "scope": "engineering", "salience": "normal",
        "publish": "private", "tags": [], "confidence": 0.9, "reason": "验证模型失败",
        "existing_topic": None,
    }
    summary, store, _env, _task, _reply = run_assertion_case(
        tmp_path, "模型失败也不能丢信息。", decision,
        env_extra={"MEMORY_LLM_CMD": f"{sys.executable} {stub} {calls}"})
    assert summary["updated"] == 1
    entry = summary["results"][0]
    assert entry["assertion"]["verdict"] == "different"
    assert entry["assertion"]["source"] == "fallback"
    body = (store / "feedback-agi-parser-rule.md").read_text(encoding="utf-8")
    assert "NO-NEEDLE" in body
    assert calls.read_text(encoding="utf-8").strip() == "call"
    assert not (tmp_path / "state/intake/assertions").exists()  # failures are never cached


def test_assertion_switch_off_restores_the_append_only_behaviour(tmp_path):
    stub, calls = _assertion_stub(tmp_path)
    decision = {
        "store": True, "kind": "rule",
        "summary": "额度解析的开关关闭验证",
        "conclusion": "额度解析时，剩余比例不足百分之百的额度窗口必须拒绝；重置时间缺失仅当比例恰为"
                      "百分之百才可接受，其他无效字段仍须拒绝 DIFFERENT-CASE",
        "slug": "feedback-agi-parser-rule-6", "scope": "engineering", "salience": "normal",
        "publish": "private", "tags": [], "confidence": 0.9, "reason": "开关关闭",
        "existing_topic": None,
    }
    summary, store, _env, _task, _reply = run_assertion_case(
        tmp_path, "开关关掉后照旧追加。", decision,
        env_extra={"MEMORY_LLM_CMD": f"{sys.executable} {stub} {calls}",
                   "MEMORY_INTAKE_ASSERTION": "off"})
    assert summary["updated"] == 1
    entry = summary["results"][0]
    assert entry["assertion"]["source"] == "off"
    body = (store / "feedback-agi-parser-rule.md").read_text(encoding="utf-8")
    assert "DIFFERENT-CASE" in body
    assert not calls.exists()  # no model call at all


def test_assertion_receipt_is_hash_bound_and_reused_without_a_model_call(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("intake_assertion_unit", INTAKE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "DEFAULT_STATE", tmp_path / "state")
    calls = []

    def fake_run(prompt):
        calls.append(prompt)
        return json.dumps({"verdict": "same", "supplement": None, "reason": "rewording"})

    monkeypatch.setattr(module.llm_json, "run_model", fake_run)
    first = module.resolve_assertion("结论甲", "正文甲")
    second = module.resolve_assertion("结论甲", "正文甲")
    assert first["verdict"] == second["verdict"] == "same"
    assert first["source"] == "model" and second["source"] == "receipt"
    assert len(calls) == 1
    # Either hash changing invalidates the receipt: the model is asked again.
    assert module.resolve_assertion("结论甲", "正文乙")["source"] == "model"
    assert module.resolve_assertion("结论乙", "正文甲")["source"] == "model"
    assert len(calls) == 3
    # Unusable replies fail closed to `different` and are never cached.
    monkeypatch.setattr(module.llm_json, "run_model", lambda prompt: "not json")
    uncertain = module.resolve_assertion("结论丙", "正文丙")
    assert uncertain["verdict"] == "different" and uncertain["source"] == "fallback"
    assert not (tmp_path / "state/intake/assertions" / f"{uncertain['key']}.json").exists()


def test_provider_rate_limit_pauses_batch_without_spending_item_retries(tmp_path):
    store = make_store(tmp_path)
    repo = make_repo(tmp_path, store)
    env = env_for(tmp_path, store, repo)
    for name in ("first", "second"):
        task = tmp_path / name
        prompt(task, "Remember the review workflow")
        capture(env, task)
    queue = tmp_path / "state/intake/queue"
    before = {p: p.read_bytes() for p in queue.glob("*.json")}
    assert len(before) == 2
    fake = tmp_path / "limited.py"
    fake.write_text(
        'import sys, pathlib\n'
        'with pathlib.Path(__file__).with_suffix(".calls").open("a") as f: f.write("x")\n'
        'sys.exit(\'Error: provider: {"type":"error","error":{"type":"rate_limit_error","message":"private"}}\')\n'
    )
    env["MEMORY_LLM_CMD"] = f"{sys.executable} {fake}"
    result = run(env, tmp_path, store, repo, "run")
    assert fake.with_suffix(".calls").read_text() == "x"
    assert result.returncode == 1
    assert json.loads(result.stdout)["paused"] == "rate_limit"
    assert "private" not in result.stdout + result.stderr
    assert {p: p.read_bytes() for p in queue.glob("*.json")} == before


def test_queued_dispatch_superseded_by_queued_outcome_skips_model_call(tmp_path):
    store = make_store(tmp_path)
    repo = make_repo(tmp_path, store)
    env = env_for(tmp_path, store, repo)
    task = tmp_path / "tasks/dup-task-20261226-120000"
    prompt(task, "以后写发布脚本前先跑一遍 dry run。")
    capture(env, task, "dispatch")
    (task / "result.env").write_text("STATE=ok\nOUTCOME=DONE\nNEEDS=none\n", encoding="utf-8")
    (task / "runner-summary.txt").write_text("验证完成。", encoding="utf-8")
    capture(env, task, "outcome")
    calls = tmp_path / "calls.txt"
    stub = tmp_path / "stub.py"
    stub.write_text(
        f"import json, pathlib\n"
        f"pathlib.Path({str(calls)!r}).open('a').write('call\\n')\n"
        f"print(json.dumps({{'store': False, 'reason': 'task specific'}}))\n",
        encoding="utf-8",
    )
    env["MEMORY_LLM_CMD"] = f"{sys.executable} {stub}"
    result = run(env, tmp_path, store, repo, "run", "--limit", "1")
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    # Batch drain retires superseded dispatch locally without consuming a model call
    # or the --limit 1 model budget, then processes the outcome in 1 model call.
    assert summary["skipped"] == 2 and summary["failed"] == 0
    assert calls.read_text(encoding="utf-8").splitlines() == ["call"]
    assert any("superseded by queued outcome" in r.get("reason", "") for r in summary["results"])
    assert not list((tmp_path / "state/intake/queue").glob("*.json"))


def test_lock_waits_for_concurrent_holder_before_failing(tmp_path, monkeypatch):
    import fcntl
    import importlib.util
    import threading
    import time

    spec = importlib.util.spec_from_file_location("intake_lock_test", INTAKE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "DEFAULT_STATE", tmp_path / "state")
    lock_path = tmp_path / "state/intake/intake.lock"
    lock_path.parent.mkdir(parents=True)
    holder = lock_path.open("a+")
    fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def release_soon():
        time.sleep(0.25)
        fcntl.flock(holder, fcntl.LOCK_UN)
        holder.close()

    t = threading.Thread(target=release_soon)
    t.start()
    try:
        acquired = module.lock(wait_seconds=2.0)
        acquired.close()
    finally:
        t.join()

    # Zero wait still fails immediately when held.
    holder2 = lock_path.open("a+")
    fcntl.flock(holder2, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        with pytest.raises(BlockingIOError):
            module.lock(wait_seconds=0.0)
    finally:
        holder2.close()


def test_assertion_rate_limit_pauses_batch_instead_of_appending_fallback(tmp_path):
    store = make_assertion_store(tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "ops/host/shared-memory").mkdir(parents=True)
    env = env_for(tmp_path, store, repo)
    task = tmp_path / "tasks/assert-rl"
    prompt(task, "额度解析里缺失重置时间的规则再说一遍。")
    capture(env, task)
    before_topic = (store / "feedback-agi-parser-rule.md").read_bytes()
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps({
        "store": True, "kind": "rule",
        "summary": "额度解析在剩余比例恰为百分之百时接受缺失重置时间",
        "conclusion": "额度解析时，仅当剩余比例恰为百分之百才接受缺失重置时间，其余仍须拒绝",
        "slug": "feedback-agi-parser-rule-rl", "scope": "engineering", "salience": "normal",
        "publish": "private", "tags": [], "confidence": 0.9, "reason": "规则",
        "existing_topic": None,
    }, ensure_ascii=False), encoding="utf-8")
    fake = tmp_path / "limited.py"
    fake.write_text(
        'import sys\n'
        'sys.exit(\'Error: provider: {"type":"error","error":{"type":"rate_limit_error","message":"limit"}}\')\n'
    )
    env["MEMORY_LLM_CMD"] = f"{sys.executable} {fake}"
    result = run(env, tmp_path, store, repo, "run", "--limit", "1", "--llm-response", str(reply))
    assert result.returncode == 1
    assert json.loads(result.stdout)["paused"] == "rate_limit"
    assert (store / "feedback-agi-parser-rule.md").read_bytes() == before_topic
    assert (tmp_path / "state/intake/queue/assert-rl-dispatch.json").is_file()


def test_learning_replay(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("learning_intake", INTAKE)
    intake = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(intake)
    monkeypatch.setattr(intake, "DEFAULT_STATE", tmp_path / "state")
    now = 1000000
    monkeypatch.setattr(intake.time, "time", lambda: now)

    def replay(name, *lines):
        task = tmp_path / name
        if not task.exists():
            prompt(task, "以后先备份再清理，不能跳过备份。")
        (task / "runner-summary.txt").write_text(
            "已验证。\n" + "".join(f"LEARNING: {line}\n" for line in lines)
            + "NEEDS: none\nSTATUS: DONE")
        path, due = intake.capture(task, "outcome", notify=True)
        assert json.loads(path.read_text())["result"]["report"] == "已验证。\nNEEDS: none\nSTATUS: DONE"
        return due

    assert not replay("success")
    assert not replay("once", "reuse | 今天关闭问题 #1234 | 本次验证")
    assert not replay("unsafe", "skill | 错误示例导致凭证泄漏 | token=abcdefghijklmnopqrstuvwxyz",
                      "recovery:1 | 一次失败后切换备用通道 | 单次失败")
    assert not list(tmp_path.rglob("*learning*"))
    assert not replay("revision", "revision | 实测缓存失效后需要重新加载 | 冷启动反证")
    recovery = "recovery:2 | 清空过期索引后重新加载 | 两次重试失败后通过"
    assert replay("first", recovery)
    assert not replay("first", recovery)
    now += 7 * 86400 - 1
    assert not replay("second", recovery.replace("两次", "多次"))
    now += 1
    assert replay("third", recovery)
    reuse = "reuse | 先校验快照再重建索引 | 两次回放一致"
    assert not replay("fourth", reuse)
    assert replay("fifth", reuse)
    assert not replay("fake", "correction | 清理之前先备份全部文件 | 伪造原话")
    assert replay("owner", "correction | 清理之前先备份全部文件 | 以后先备份再清理")
    assert replay("defect", "skill | 示例技能错误要求先清理 | 回放丢失备份")
    with pytest.raises(intake.IntakeError):
        replay("patrol-sample", recovery)
    supervisor = tmp_path / "generated"
    prompt(supervisor, "自动生成的巡检任务")
    (supervisor / "mandate.json").write_text('{"source":{"kind":"patrol"}}')
    with pytest.raises(intake.IntakeError):
        replay("generated", recovery)
    root = intake.state_dir()
    queued = "".join(p.read_text() for p in (root / "queue").glob("*.json"))
    assert "过期索引" in queued and "示例技能" not in queued and "丢失备份" not in queued
    assert "abcdefghijklmnopqrstuvwxyz" not in "".join(p.read_text() for p in root.rglob("*.json"))
    defect, = (root / "learning/skill").glob("*.json")
    assert defect.stat().st_mode & 0o777 == 0o600
    defect.with_suffix(".review").write_text("adopted")
    stats = intake.learning_stats()
    assert stats["memory"] == dict(candidates=4, reviewed=0, adopted=0, adoption_rate=None, reminders=4)
    assert stats["skill"] == dict(candidates=1, reviewed=1, adopted=1, adoption_rate=1, reminders=1)


def test_learning_accepts_skill_terms_versions_dedups_and_cli_review(tmp_path, monkeypatch, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("learning_intake_ext", INTAKE)
    intake = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(intake)
    monkeypatch.setattr(intake, "DEFAULT_STATE", tmp_path / "state")
    now = 2000000
    monkeypatch.setattr(intake.time, "time", lambda: now)

    def replay(name, *lines):
        task = tmp_path / name
        if not task.exists():
            prompt(task, "请核对技能与版本表现。")
        (task / "runner-summary.txt").write_text(
            "已完成。\n" + "".join(f"LEARNING: {line}\n" for line in lines)
            + "NEEDS: none\nSTATUS: DONE")
        _, due = intake.capture(task, "outcome", notify=True)
        return due

    # Domain skill terms, version numbers, clawock CLI commands and DONE protocol words must pass.
    assert replay("t1", "skill | daily-deep-brief 未在加仓前提示读技术手册 | 实测漏读参考文件")
    assert not replay("t2", "revision | OpenCode 2.6 冷启动首次返回空目录 | 实测首轮为空目录")
    assert replay("t3", "skill | 技能文档里的 `clawock brief` 参数已过期 | 实测报错退出")
    assert not replay("t4", "reuse | 派发收尾必须核对 DONE 回执再结案 | 首次复核一致")
    # Near-duplicate wording with trailing punctuation aggregates tasks and triggers reuse reminder.
    assert replay("t5", "reuse | 派发收尾必须核对 DONE 回执再结案。 | 二次复核一致")
    # Dropped lines emit a safe summary without raw content.
    assert not replay("t6", "skill | 凭证泄露测试 | token=abcdefghijklmnopqrstuvwxyz")
    err = capsys.readouterr().err
    assert "learning-screen: dropped=1" in err and "abcdefghijklmnopqrstuvwxyz" not in err

    pending = intake.learning_list(pending_only=True)
    assert len(pending) == 4
    reuse_row = next(r for r in pending if r["kind"] == "reuse")
    assert reuse_row["tasks"] == ["t4", "t5"]
    assert set(reuse_row["evidence_by_task"]) == {"t4", "t5"}

    # Human CLI review writes .review only and removes item from pending list.
    receipt = intake.learning_review(reuse_row["id"], "adopted")
    assert receipt["review"] == "adopted"
    assert len(intake.learning_list(pending_only=True)) == 3

    # Reconciling an absorbed memory lesson suppresses further reminders without forging human votes.
    rev_row = next(r for r in pending if r["kind"] == "revision")
    intake._reconcile_learning_memory("t2", {"action": "written", "slug": "lessons-opencode-coldstart"})
    rev_after = next(r for r in intake.learning_list() if r["id"] == rev_row["id"])
    assert rev_after["intake_outcome"] == "written:lessons-opencode-coldstart"
    assert rev_after["review"] is None
    assert not replay("t7", "revision | OpenCode 2.6 冷启动首次返回空目录 | 再次实测为空")


def test_private_cards_gate_snapshot_and_rollback(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(INTAKE.parent))
    import learning_cards as cards

    report = "回读 CSS 与版本一致。私有正文"
    assert not cards.suggestions(dict(STATE="partial", report=report))
    assert not cards.suggestions(dict(STATE="ok", report="回读 CSS 与版本不一致"))
    matches = [cards.suggestions(dict(STATE="ok", report=report + str(i)))
               for i in range(cards.MIN_LABELS)]
    root = tmp_path / "learning"
    status = cards.update(root, matches + matches)
    assert status["assets"]["hits"] == cards.MIN_LABELS
    assert status["assets"]["precision"] is None
    assert not cards.update(root, action="apply")["assets"]["active"]
    for row in matches:
        status = cards.update(root, action="label", label=("assets", row["assets"], "useful"))
    assert status["assets"]["eligible"] and not status["assets"]["active"]
    assert cards.update(root, action="apply")["assets"]["active"]
    saved = root / "cards.json"
    assert saved.stat().st_mode & 0o777 == 0o600
    assert "私有正文" not in json.dumps(json.loads(saved.read_text()), ensure_ascii=False)
    assert json.loads(saved.read_text())["active"]["assets"]["text"] == cards.RULES["assets"][1]
    assert not cards.update(root, action="rollback")["assets"]["active"]
    assert not cards.update(root, action="apply")["assets"]["eligible"]
    with pytest.raises(ValueError):
        cards.update(root, action="label", label=("assets", "unknown", "useful"))


def test_shadow_cards_replay_matches_capture(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("card_intake", INTAKE)
    intake = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(intake)
    monkeypatch.setattr(intake, "DEFAULT_STATE", tmp_path / "state")
    task = tmp_path / "logs" / "one"
    task.parent.mkdir()
    prompt(task, "核实技能审计。")
    (task / "runner-summary.txt").write_text("技能审计误判，补读实际读取证据。")
    (task / "result.env").write_text("STATE=ok\n")
    intake.capture(task, "outcome")
    saved = tmp_path / "state/intake/learning/cards.json"
    before = saved.read_bytes()
    monkeypatch.setattr(sys, "argv", ["intake", "learning", "cards", "--replay", str(task.parent)])
    assert intake.main() == 0
    assert saved.read_bytes() == before
    assert not json.loads(before)["active"]
