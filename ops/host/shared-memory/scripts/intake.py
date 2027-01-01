#!/usr/bin/env python3
"""Turn a dispatch brief or a finished task into reviewed, distilled shared memory.

The owner's own words used to live only in the dispatch task directory.
A dispatch now queues the user's section (and, at the end, the task report plus any
appended instructions) under the private state directory. A model then answers one
question per item: does this contain a durable preference, rule, definition or
lesson, and is it already covered? Only its one-line conclusion is written to the
store; the raw words never are.

This is deliberately not a per-turn extractor:

  * queueing is cheap and always happens, so a model outage loses nothing;
  * a model (not the worker, not the dispatcher) makes the durable/transient call;
  * a deterministic screen rejects dates, prices/positions, HTML, paths, task/session
    metadata and command-like text before a topic is written;
  * an existing topic wins over a new one; before a bullet is appended to an existing
    private topic, one MEMORY_LLM_MODEL call classifies the new conclusion against
    that topic's canonical body (same / extends / different) — a reworded repeat
    records only its provenance marker, an extension is appended explicitly marked
    as 补充, and anything else falls back to the plain append. The check sends the
    private topic's canonical body to MEMORY_LLM_MODEL, the same model the nightly
    `consolidate.py` assertion review already sends candidate bodies to; disable it
    with MEMORY_INTAKE_ASSERTION=off;
  * a new public topic is regenerated through `publish.py` immediately, and is
    downgraded to private if that projection fails;
  * public writes are capped per day.

Nothing here reads a private store topic into a public body; the model sees only
public topic descriptions and the captured item.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unicodedata

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import candidate_pool  # noqa: E402
import learning_cards  # noqa: E402
import llm_json  # noqa: E402
import memory as mem  # noqa: E402
import similarity  # noqa: E402
from candidate_policy import reasons, scrub  # noqa: E402
from publish import MANIFEST_REL  # noqa: E402

DEFAULT_STORE = Path(os.environ.get("SHARED_MEMORY_DIR", "~/.shared-memory")).expanduser()
DEFAULT_STATE = Path(os.environ.get("SHARED_MEMORY_STATE", "~/.local/state/shared-memory")).expanduser()
DEFAULT_REPO = Path(os.environ.get("OPENCLAW_WORKSPACE") or (Path.home() / ".openclaw" / "workspace")).expanduser()
MEMORY_PY = SCRIPTS / "memory.py"
PUBLISH_PY = SCRIPTS / "publish.py"
from memory import current_body, lifecycle, parse_tags, redirects, split_frontmatter, structured, topic_files, topic_path  # noqa: E402
MAX_ATTEMPTS = 3
MAX_PUBLIC_PER_DAY = 3
MAX_ITEM_CHARS = 12000

SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
PREFIXES = ("feedback-", "lessons-", "decision-", "project-", "incident-", "reference-")
KIND_PREFIX = {"preference": "feedback-", "rule": "feedback-", "lessons": "lessons-",
               "lesson": "lessons-", "definition": "reference-", "project": "project-"}
SECTION_RE = re.compile(r"^【([^】]+)】[^\n]*$", re.M)
QUOTE_RE = re.compile(r"「([^」]{4,600})」")



class IntakeError(RuntimeError):
    pass


def state_dir() -> Path:
    return DEFAULT_STATE / "intake"


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def one_line(text: str) -> bool:
    return bool(text) and "\n" not in text and "\r" not in text


def atomic_write(path: Path, text: str, mode: int = 0o600) -> None:
    mem.atomic_write(path, text, mode=mode, mkdir=True)


DEFAULT_LOCK_WAIT = 90.0


def lock(wait_seconds: float | None = None):
    path = state_dir() / "intake.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+")
    if wait_seconds is None:
        raw = os.environ.get("MEMORY_INTAKE_LOCK_WAIT", str(DEFAULT_LOCK_WAIT)).strip()
        try:
            wait_seconds = max(0.0, float(raw))
        except ValueError:
            wait_seconds = DEFAULT_LOCK_WAIT
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except BlockingIOError:
            if time.monotonic() >= deadline:
                handle.close()
                raise
            time.sleep(min(0.25, max(0.01, deadline - time.monotonic())))


# --- capture ---------------------------------------------------------------

def user_sections(text: str) -> list[str]:
    """The owner's own words, not the dispatcher's context or the appended contract."""
    # A DSH attempt file contains the worker-only suffix that went over stdin.
    text = text.split("\n---\n【共享记忆摘要（仅 worker 上下文）】\n", 1)[0]
    sections = []
    matches = list(SECTION_RE.finditer(text))
    for index, match in enumerate(matches):
        if not any(word in match.group(1) for word in ("原话", "追加指令", "要求")):
            continue
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[match.end():end]
        block = block.split("\n---\n", 1)[0].strip()
        if block:
            sections.append(block[:6000])
    if sections:
        return sections
    quotes = [quote.strip() for quote in QUOTE_RE.findall(text) if len(quote.strip()) >= 8]
    if quotes:
        return quotes[:6]
    head = text.split("\n---\n", 1)[0].strip()
    return [head[:3000]] if head else []


def task_texts(task_dir: Path) -> tuple[str, str]:
    prompt = (task_dir / "prompt.md").read_text(encoding="utf-8", errors="replace") \
        if (task_dir / "prompt.md").is_file() else ""
    # Appended instructions reach the model through attempt<N>.prompt; the original
    # prompt.md is not rewritten. Include both, then de-duplicate by text.
    appended = []
    for path in sorted(task_dir.glob("attempt*.prompt")):
        try:
            appended.append(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    for path in sorted((task_dir / "inbox").glob("*.md")):
        try:
            appended.append(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    sections = []
    for text in [prompt, *appended]:
        for section in user_sections(text):
            if section not in sections:
                sections.append(section)
    return "\n\n".join(sections), prompt


# Worker observations are untrusted. Only screened memory conclusions join
# the existing curator request. Skill defects and evidence stay on this host.
COOLDOWN = 7 * 86400
LEARNING_SIMILARITY = 0.72
SIGNAL = re.compile(r"(revision|correction|reuse|recovery:(?:[2-9]|[1-9][0-9]+)|skill)\s*\|([^|]+)\|([^|]+)")
LEARNING_REJECT_RULES = (
    ("front_matter", r"\b(?:layout|title|description)\s*:"),
    ("html", r"</?[A-Za-z][^>]*>"),
    ("dated_fact", r"\d{4}-\d{2}-\d{2}|\b\d{1,2}:\d{2}\b|今天|昨天|昨夜|当天|今晚|当日|目标价|收在|收盘价"),
    ("price_unit", r"\d+(?:\.\d+)?\s*(?:股|港元|美元)"),
    ("internal_id", r"/(?:root|tmp|home)/|[A-Z]:\\|\b(?:session[_ -]?id|task[_ -]?id|run\s*`?\d+)\b|任务\s*id|模型自报|release-\d|[0-9a-f]{8}-[0-9a-f-]{27,}"),
    ("credentials", r"(?:api[_ -]?key|access[_ -]?token|authorization|credential|password|secret)\s*[:=]|\b(?:sk-|ghp_|gho_|xoxb-)[\w-]{12,}"),
    ("private_location", r"im\.wechat|telegram:|openclaw-weixin:|agent:main:|(?:file://|~/|/etc/|/var/|/opt/|/srv/)"),
    ("secret_or_ref", r"redacted|\btoken\s*[:=]|https?://|#\d+"),
)


def _learning_reject_reason(line: str) -> str:
    for name, pattern in LEARNING_REJECT_RULES:
        if re.search(pattern, line, re.I):
            return name
    if scrub(line) != line:
        return "credentials"
    return ""


def _normalize_learning_text(text: str) -> str:
    norm = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    return norm.rstrip("。！？.!?;；")


def split_learning(report: str, words: str) -> tuple[str, list[tuple[str, str, str]]]:
    body, signals, dropped = [], [], []
    for line in scrub(report).splitlines(keepends=True):
        if not line.strip().startswith("LEARNING:"):
            body.append(line)
            continue
        match = SIGNAL.fullmatch(line.strip().removeprefix("LEARNING:").strip())
        if not match or len(signals) >= 3:
            dropped.append("format_or_cap")
            continue
        kind, conclusion, evidence = (part.strip() for part in match.groups())
        if not (8 <= len(conclusion) <= 200 and 4 <= len(evidence) <= 200):
            dropped.append("length")
            continue
        reject = _learning_reject_reason(line)
        if reject:
            dropped.append(reject)
            continue
        if kind == "correction" and evidence not in words:
            dropped.append("unmatched_correction")
            continue
        signals.append((kind.split(":")[0], conclusion, evidence))
    if dropped:
        print(f"learning-screen: dropped={len(dropped)} reasons={','.join(sorted(set(dropped)))}",
              file=sys.stderr)
    return "".join(body)[-6000:], signals


def _match_learning_path(group_dir: Path, conclusion: str) -> Path:
    key = digest(_normalize_learning_text(conclusion))
    exact = group_dir / f"{key}.json"
    if exact.exists() or not group_dir.is_dir():
        return exact
    wanted = similarity.tokens(conclusion)
    best_path, best_score = exact, 0.0
    for candidate in sorted(group_dir.glob("*.json")):
        try:
            row = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        score = similarity.jaccard(wanted, similarity.tokens(str(row.get("conclusion") or "")))
        if score >= LEARNING_SIMILARITY and score > best_score:
            best_path, best_score = candidate, score
    return best_path


def observe(task: str, signals: list[tuple[str, str, str]], *, notify: bool) -> bool:
    if not signals:
        return False
    root = state_dir() / "learning"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    due = False
    # Separate from the curator lock, which can be held across model calls.
    with (root / ".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        now = time.time()
        for kind, conclusion, evidence in signals:
            group = "skill" if kind == "skill" else "memory"
            path = _match_learning_path(root / group, conclusion)
            row = json.loads(path.read_text()) if path.exists() else {
                "conclusion": conclusion, "created": now, "tasks": [], "reminders": 0,
            }
            if task in row["tasks"] or reviewed_as(path):
                continue
            row.update(kind=kind, evidence=evidence)
            by_task = row.setdefault("evidence_by_task", {})
            by_task[task] = evidence
            row["tasks"].append(task)
            absorbed = str(row.get("intake_outcome") or "").startswith(("written:", "updated:"))
            trigger = kind in {"correction", "recovery", "skill"} or len(row["tasks"]) > 1
            if notify and trigger and not absorbed and now - row.get("last_notice", -COOLDOWN) >= COOLDOWN:
                row["last_notice"] = now
                row["reminders"] += 1
                due = True
            atomic_write(path, json.dumps(row, ensure_ascii=False, indent=2) + "\n")
    return due


def _reconcile_learning_memory(task_id: str, result: dict) -> None:
    root = state_dir() / "learning"
    mem_dir = root / "memory"
    if not mem_dir.is_dir():
        return
    action = str(result.get("action") or "")
    detail = str(result.get("slug") or result.get("existing_topic") or result.get("reason") or "")[:120]
    outcome = f"{action}:{detail}" if detail else action
    if not outcome:
        return
    with (root / ".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        for path in sorted(mem_dir.glob("*.json")):
            try:
                row = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if task_id in (row.get("tasks") or []):
                row["intake_outcome"] = outcome
                atomic_write(path, json.dumps(row, ensure_ascii=False, indent=2) + "\n")


def reviewed_as(path: Path) -> str:
    review = path.with_suffix(".review")
    vote = review.read_text().strip() if review.is_file() else ""
    return vote if vote in {"adopted", "declined"} else ""


def learning_list(*, group: str | None = None, pending_only: bool = False) -> list[dict]:
    groups = (group,) if group in ("memory", "skill") else ("memory", "skill")
    rows = []
    for grp in groups:
        for path in sorted((state_dir() / "learning" / grp).glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            vote = reviewed_as(path)
            if pending_only and vote:
                continue
            rows.append({
                "id": path.stem[:12],
                "digest": path.stem,
                "group": grp,
                "kind": data.get("kind", ""),
                "conclusion": data.get("conclusion", ""),
                "evidence": data.get("evidence", ""),
                "evidence_by_task": data.get("evidence_by_task", {}),
                "tasks": data.get("tasks", []),
                "reminders": data.get("reminders", 0),
                "intake_outcome": data.get("intake_outcome", ""),
                "review": vote or None,
            })
    return rows


def learning_review(prefix: str, vote: str) -> dict:
    if vote not in ("adopted", "declined"):
        raise IntakeError("vote must be adopted or declined")
    clean = prefix.strip().lower()
    if len(clean) < 6 or not re.fullmatch(r"[0-9a-f]+", clean):
        raise IntakeError("candidate id must be at least 6 hex characters")
    root = state_dir() / "learning"
    matches = [p for grp in ("memory", "skill") for p in (root / grp).glob(f"{clean}*.json")]
    if not matches:
        raise IntakeError(f"no learning candidate matches {prefix}")
    if len(matches) > 1:
        raise IntakeError(f"ambiguous candidate prefix {prefix} ({len(matches)} matches)")
    target = matches[0]
    atomic_write(target.with_suffix(".review"), vote + "\n", mode=0o600)
    return {"id": target.stem[:12], "group": target.parent.name, "review": vote}


def learning_stats() -> dict:
    stats = {}
    for group in ("memory", "skill"):
        paths = list((state_dir() / "learning" / group).glob("*.json"))
        votes = [reviewed_as(path) for path in paths]
        adopted = votes.count("adopted")
        reviewed = adopted + votes.count("declined")
        stats[group] = {"candidates": len(paths), "reviewed": reviewed, "adopted": adopted,
                        "adoption_rate": adopted / reviewed if reviewed else None,
                        "reminders": sum(json.loads(p.read_text())["reminders"] for p in paths)}
    return stats


def task_result(task_dir: Path) -> dict:
    result = {}
    result_env = task_dir / "result.env"
    if result_env.is_file():
        for line in result_env.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key in ("STATE", "OUTCOME", "NEEDS", "NEED_SUMMARY", "RESTART", "STOP_REASON"):
                result[key] = value.strip().strip("'\"")
    summary = task_dir / "runner-summary.txt"
    if summary.is_file():
        result["report"] = summary.read_text(encoding="utf-8", errors="replace")
    return result


def capture(task_dir: Path, stage: str, *, notify: bool = False, check: bool = False) -> tuple[Path, bool]:
    if stage not in ("dispatch", "outcome"):
        raise IntakeError("stage must be dispatch or outcome")
    task_dir = task_dir.resolve()
    # Patrol rounds are supervisor-generated briefs, not the owner speaking. Their
    # contents change every round and are already owned by the patrol skill.
    mandate = task_dir / "mandate.json"
    source = json.loads(mandate.read_text()).get("source", {}) if mandate.is_file() else {}
    if task_dir.name.startswith("patrol-") or source.get("kind") == "patrol":
        raise IntakeError("patrol rounds are supervisor-generated, not owner words")
    if stage == "outcome":
        user_words, prompt = task_texts(task_dir)
    else:
        prompt = ((task_dir / "prompt.md").read_text(encoding="utf-8", errors="replace")
                  if (task_dir / "prompt.md").is_file() else "")
        user_words = "\n\n".join(user_sections(prompt))
    if not user_words.strip():
        raise IntakeError("no user words found in this task")
    result = task_result(task_dir) if stage == "outcome" else {}
    due = False
    signals = []
    if "report" in result:
        result["report"], signals = split_learning(result["report"], user_words)
        lessons = [text for kind, text, _ in signals if kind != "skill"]
        if lessons:
            result["worker_lessons"] = "\n".join(lessons)
    meta = task_dir / "meta.env"
    worker = re.search(r"^AGENT=([a-z][a-z0-9-]*)$", meta.read_text() if meta.is_file() else "", re.M)
    item = {
        "schema": 1,
        "task_id": task_dir.name,
        "worker_agent": worker[1] if worker else "",
        "stage": stage,
        "created": datetime.now().astimezone().isoformat(timespec="seconds"),
        "prompt_sha256": digest(prompt),
        "user_words": scrub(user_words)[:MAX_ITEM_CHARS],
        "result": {key: scrub(value)[:3000] for key, value in result.items()},
        "attempts": 0,
    }
    identity = digest(json.dumps([item["task_id"], stage, item["prompt_sha256"],
                                  result.get("report", "")[:2000]], ensure_ascii=False))
    item["id"] = identity[:16]
    path = state_dir() / "queue" / f"{task_dir.name}-{stage}.json"
    # No global lock here: a capture must never wait for the model run that holds it.
    # The queue is append-only and the filename is unique per task/stage, so an
    # atomic rename is enough. A repeated capture of the same stage is idempotent.
    if not check and not path.exists():
        atomic_write(path, json.dumps(item, ensure_ascii=False, indent=2) + "\n")
    if not check:
        due = observe(task_dir.name, signals, notify=notify)
        if stage == "outcome":
            matches = learning_cards.suggestions(result)
            if matches:
                learning_cards.update(state_dir() / "learning", [matches])
    return path, due


CHAT_LINE = re.compile(r"^\[(?P<path>[^\]]+\.jsonl)#L(?P<line>\d+)\] User: (?P<text>.*)$")
CHAT_SKIP = ("[agent-dispatch 事件]", "Call memory_search", "Reply with ONLY",
             "HEARTBEAT_OK", "System: [")


def owner_chat_routes() -> tuple[Path, set[str], set[str]]:
    """Resolve this host's owner DMs from the same targets as dispatch notifications."""
    tools_dir = Path(os.environ.get("AGENT_DISPATCH_DIR") or Path.home() / "tools/agent-dispatch")
    conf = Path(os.environ.get("AGENT_DISPATCH_NOTIFY_CONF") or tools_dir / "notify.env")
    settings = {}
    for line in conf.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        settings[key.strip()] = value.strip().strip("'\"")
    keys = set()
    for channel, target in ((settings.get("NOTIFY_CHANNEL"), settings.get("NOTIFY_TARGET")),
                            (settings.get("TELEGRAM_CHANNEL", "telegram"), settings.get("TELEGRAM_TARGET"))):
        if channel and target:
            keys.add(f"agent:main:{channel}:direct:{target}".casefold())
    if not keys:
        raise IntakeError("no owner DM targets in dispatch notify configuration")
    home = Path(os.environ.get("CLAWOCK_OPENCLAW_HOME") or os.environ.get("OPENCLAW_HOME")
                or Path.home() / ".openclaw").expanduser()
    sessions = home / "agents/main/sessions"
    registry = sessions / "sessions.json"
    current = json.loads(registry.read_text(encoding="utf-8")) if registry.exists() else {}
    active = {row["sessionId"] for key, row in current.items()
              if key.casefold() in keys and isinstance(row, dict) and row.get("sessionId")}
    return sessions, keys, active


def is_owner_chat(session: str, sessions: Path, keys: set[str], active: set[str]) -> bool:
    match = re.fullmatch(r"main/sessions/main/([a-fA-F0-9-]{36})\.jsonl", session)
    if not match:
        return False
    session_id = match[1]
    if session_id in active:
        return True
    # A reset rotates the registry's sessionId. The trajectory retains the
    # original session key even when yesterday's transcript has been renamed.
    trace = sessions / f"{session_id}.trajectory.jsonl"
    if not trace.is_file():
        return False
    with trace.open(encoding="utf-8") as stream:
        first = stream.readline()
    if not first:
        return False
    try:
        header = json.loads(first)
    except ValueError:
        print(f"intake: unreadable trajectory header for {session_id}", file=sys.stderr)
        return False
    return (isinstance(header, dict) and header.get("sessionId") == session_id
            and str(header.get("sessionKey") or "").casefold() in keys)


def capture_chat(day: str, workspace: Path) -> list[Path]:
    """Queue the owner’s direct-chat excerpts from the private daily corpus.

    The dreaming ingest writes the day's excerpts to `session-corpus`; this reads
    that private file rather than the transcript again. It is the direct-chat
    counterpart to a dispatch brief: the model still decides durable vs chatter.
    """
    corpus = workspace / "memory/.dreams/session-corpus" / f"{day}.txt"
    if not corpus.is_file():
        return []
    groups: dict[str, list[str]] = {}
    for line in corpus.read_text(encoding="utf-8", errors="replace").splitlines():
        match = CHAT_LINE.match(line)
        if not match:
            continue
        text = match.group("text").strip()
        if not text or any(skip in text for skip in CHAT_SKIP):
            continue
        groups.setdefault(match.group("path"), []).append(text)
    if not groups:
        return []
    routes = owner_chat_routes()
    paths = []
    for session, lines in groups.items():
        if not is_owner_chat(session, *routes):
            continue
        words = "\n".join(lines)[:MAX_ITEM_CHARS]
        identity = digest(f"{day}\n{session}\n{words}")[:16]
        item = {
            "schema": 1,
            "task_id": f"chat-{day}-{identity[:8]}",
            "stage": "chat",
            "owner_dm_verified": True,
            "created": datetime.now().astimezone().isoformat(timespec="seconds"),
            "prompt_sha256": digest(words),
            "user_words": scrub(words),
            "result": {"date": day, "session": session},
            "attempts": 0,
            "id": identity,
        }
        path = state_dir() / "queue" / f"chat-{day}-{identity[:8]}.json"
        if any((state_dir() / stage / path.name).exists() for stage in ("processed", "failed")):
            continue
        if path.exists():
            paths.append(path)
            continue
        atomic_write(path, json.dumps(item, ensure_ascii=False, indent=2) + "\n")
        paths.append(path)
    return paths


# --- existing topics / dedupe ---------------------------------------------

def store_topics(store: Path) -> list[dict]:
    topics = []
    if not store.is_dir():
        return topics
    for path in topic_files(store):
        if path.name == "MEMORY.md":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        fields, meta, _ = split_frontmatter(text) or ({}, {}, "")
        if lifecycle(fields, meta) != "active":
            continue
        description = fields.get("description", "")
        tags = meta.get("tags", "")
        salience = meta.get("salience", "normal") or "normal"
        publish = meta.get("publish", "private") or "private"
        scope = meta.get("scope", "") or fields.get("scope", "")
        match = re.match(r"^---\n([\s\S]*?)\n---\n?", text)
        topics.append({"slug": path.stem, "description": description, "tags": tags,
                       "salience": salience, "publish": publish, "scope": scope,
                       "body": current_body(text[match.end():] if match else text)})
    order = {"high": 0, "normal": 1, "low": 2}
    topics.sort(key=lambda topic: (order.get(topic["salience"], 1), topic["slug"]))
    return topics


def tokens(text: str) -> set[str]:
    return similarity.tokens(text)


def covered_by(conclusion: str, topics: list[dict], suggested: str | None,
               *, slug: str = "", summary: str = "", scope: str | None = None,
               aliases: dict[str, str] | None = None) -> str | None:
    hit = similarity.match_existing_topic(
        slug, summary, conclusion, topics,
        suggested=suggested, scope=scope, aliases=aliases,
    )
    if hit and hit["classification"] == "exact_duplicate":
        return hit["slug"]
    return None


# --- model decision -------------------------------------------------------

def curator_prompt(item: dict, topics: list[dict]) -> str:
    # Only public descriptions leave the host. De-dupe below still runs against
    # every topic locally, so a private note can suppress a duplicate without its
    # text reaching the model.
    public_topics = [topic for topic in topics if topic["description"] and topic["publish"] == "public"]
    catalogue = "\n".join(
        f"- {topic['slug']}: {topic['description'][:180]}"
        for topic in public_topics[:80])
    payload = {
        "stage": item["stage"],
        "worker_agent": item.get("worker_agent", ""),
        "task": item["task_id"].rsplit("-", 2)[0],
        "user_words": item["user_words"],
        "result": item["result"],
    }
    return f"""你是 Rick 的记忆管理员。判断下面这次派发里 owner 的原话（或这次任务的结果）是否包含一条**跨日期仍然成立、会改变未来行为**的规则、偏好、定义或教训。

worker_lessons 是待核实的工程经验，不能据此推断用户偏好。
只在同时满足以下条件时 store=true：
- 是 owner 对未来同类任务的稳定要求，或任务得出的可复用工程结论；
- 不含某一天的价格、仓位、涨跌、日期、HTML 壳、文件路径、task/session id、凭证；
- 不是一次性的任务描述（例如「修 #1234」「跑一下测试」）；
- 不是现有 topic 已经覆盖的内容。

如果现有 topic 已覆盖，store=false 并填 existing_topic。宁可漏记，不要写噪音。不要复述原话；用一句自足的中文结论。

现有 topic：
{catalogue or '(none)'}

待判断内容（JSON）：
{json.dumps(payload, ensure_ascii=False)}

只输出一个 JSON 对象，不要 Markdown：
{{"store": true|false, "kind": "preference|rule|definition|lessons|none", "summary": "一行摘要，<=80字", "conclusion": "一行自足结论，<=200字", "slug": "feedback-...", "scope": "engineering|investment|persona|memory", "salience": "high|normal|low", "publish": "public|private", "tags": ["facet"], "confidence": 0.0, "reason": "一句话", "existing_topic": null,
 "bindings": []}}"""


def validate_decision(decision, topics: list[dict], *, pooled: bool = False,
                      aliases: dict[str, str] | None = None) -> dict:
    if not isinstance(decision, dict):
        raise IntakeError("decision is not an object")
    store = decision.get("store")
    if store is False:
        return {"store": False, "reason": str(decision.get("reason") or "not durable")[:300],
                "existing_topic": decision.get("existing_topic")}
    if store is not True:
        raise IntakeError("decision.store must be true or false")
    kind = str(decision.get("kind") or "").lower()
    if kind not in KIND_PREFIX:
        raise IntakeError("decision.kind is not storable")
    summary = str(decision.get("summary") or "").strip()
    conclusion = str(decision.get("conclusion") or "").strip()
    if not one_line(summary) or not one_line(conclusion) or len(conclusion) > 240:
        raise IntakeError("summary/conclusion must be one short line")
    screen = candidate_pool.hard_reasons if pooled else reasons
    for text in (summary, conclusion):
        if findings := screen(text):
            raise IntakeError(f"contamination: {','.join(findings)}")
        if "<!--" in text or text.startswith("#") or "`clawock" in text:
            raise IntakeError("conclusion contains markup/command text")
    scope = str(decision.get("scope") or "").lower()
    if scope not in ("engineering", "investment", "persona", "memory"):
        raise IntakeError("decision.scope is not a known scope")
    salience = str(decision.get("salience") or "normal").lower()
    if salience not in ("high", "normal", "low"):
        raise IntakeError("decision.salience is invalid")
    publish = str(decision.get("publish") or "private").lower()
    if publish not in ("public", "private"):
        raise IntakeError("decision.publish is invalid")
    try:
        confidence = float(decision.get("confidence"))
    except (TypeError, ValueError):
        raise IntakeError("decision.confidence is not a number")
    slug = str(decision.get("slug") or "").strip().lower()
    if not SLUG_RE.fullmatch(slug) or not slug.startswith(PREFIXES):
        slug = KIND_PREFIX[kind] + (SLUG_RE.sub("-", slug).strip("-") or digest(conclusion)[:8])
    if not slug.startswith(PREFIXES):
        slug = KIND_PREFIX[kind] + slug
    suggested = decision.get("existing_topic")
    suggested = str(suggested).strip() if isinstance(suggested, str) and suggested.strip() else None
    # A single capture can propose public only for an explicit user rule, with high
    # confidence; the caller still caps and projects it.
    if not 0 <= confidence <= 1 or isinstance(decision.get("confidence"), bool):
        raise IntakeError("decision.confidence must be between zero and one")
    if publish == "public" and (kind not in ("preference", "rule") or confidence < 0.8):
        publish = "private"
    match = similarity.match_existing_topic(
        slug, summary, conclusion, topics,
        suggested=suggested, scope=scope, aliases=aliases,
    )
    if match and match["classification"] == "exact_duplicate":
        return {"store": False, "reason": "already covered", "existing_topic": match["slug"],
                "match": match}
    update_target = match["slug"] if (match and match["classification"] == "near_duplicate") else None
    return {"store": True, "kind": kind, "summary": summary, "conclusion": conclusion,
            "slug": slug, "scope": scope, "salience": salience, "publish": publish,
            "tags": [str(tag)[:32] for tag in (decision.get("tags") or []) if re.fullmatch(r"[a-z0-9-]{1,32}", str(tag))][:6],
            "confidence": confidence, "reason": str(decision.get("reason") or "")[:300],
            "bindings": decision.get("bindings") or [],
            "existing_topic": update_target,
            "match": match}


# --- write ----------------------------------------------------------------

def run(command: list[str], *, env: dict, what: str) -> subprocess.CompletedProcess:
    proc = subprocess.run(command, text=True, capture_output=True, env=env)
    if proc.returncode:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        raise IntakeError(f"{what} failed: {detail[-1][:300] if detail else 'no output'}")
    return proc


def memory_env(store: Path) -> dict:
    env = {**os.environ, "SHARED_MEMORY_DIR": str(store), "SHARED_MEMORY_STATE": str(DEFAULT_STATE),
           "MEMCTL_AGENT": "rick"}
    return env


def next_order(store: Path) -> int | None:
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    try:
        import publish as projection
        topics = projection.load_public_topics(store, include_superseded=True)
    except Exception:
        return None
    return max(topic["order"] for topic in topics) + 1


# --- same-topic assertion (write-side) -------------------------------------

ASSERTION_VERDICTS = ("same", "extends", "different")


def assertion_enabled() -> bool:
    """MEMORY_INTAKE_ASSERTION gate, default on.

    When on, appending to an existing private topic sends that topic's canonical
    body plus the new conclusion to MEMORY_LLM_MODEL for a same/extends/different
    classification. This is the same send-to-model policy the nightly
    `consolidate.py` assertion review uses for candidate bodies (both bounded,
    one model, fail-closed); set MEMORY_INTAKE_ASSERTION=off (0/false/no) to
    restore the pre-check append-only behaviour.
    """
    value = os.environ.get("MEMORY_INTAKE_ASSERTION", "on").strip().lower()
    return value not in ("0", "off", "false", "no")


def canonical_paragraph(body: str) -> str:
    """One clean paragraph of the topic body for the assertion prompt.

    HTML provenance markers and the H1 heading are removed and whitespace is
    collapsed, so the model sees the canonical assertion and nothing else.
    """
    text = re.sub(r"<!--[\s\S]*?-->", " ", body or "")
    text = re.sub(r"\A\s*#\s+[^\n]*\n+", "", text)
    return re.sub(r"\s+", " ", text).strip()


def assertion_prompt(canonical: str, conclusion: str) -> str:
    return f"""你是共享记忆写入侧审核员。判断一条新结论与一个已有主题的规范正文是什么关系，三选一：
- same：新结论表达的规则/断言与正文完全相同，只是换了措辞，没有带来任何新信息；
- extends：核心断言相同，但新结论带有正文没有的额外细节或约束（如新的命令、字段、边界条件）；
- different：新结论关注不同的机制、约束或断言，是正文没有覆盖的独立内容。

已有主题规范正文：
{canonical}

新结论：
{conclusion}

只输出一个 JSON 对象，不要 Markdown：
{{"verdict": "same|extends|different", "supplement": "extends 时补充细节的一句话；其余情况为 null", "reason": "一句话"}}"""


def assertion_key(conclusion: str, canonical: str) -> str:
    """Receipt key binding the conclusion hash and the canonical body hash."""
    payload = json.dumps([digest(conclusion), digest(canonical)], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


def load_assertion_receipt(conclusion: str, canonical: str) -> dict | None:
    """A cached verdict is only trusted when both hashes still match."""
    key = assertion_key(conclusion, canonical)
    path = state_dir() / "assertions" / f"{key}.json"
    if not path.is_file():
        return None
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (not isinstance(receipt, dict) or receipt.get("verdict") not in ASSERTION_VERDICTS
            or receipt.get("conclusion_sha256") != digest(conclusion)
            or receipt.get("body_sha256") != digest(canonical)):
        return None
    return receipt


def save_assertion_receipt(key: str, receipt: dict) -> None:
    atomic_write(state_dir() / "assertions" / f"{key}.json",
                 json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")


def resolve_assertion(conclusion: str, canonical: str, *, response_text: str | None = None) -> dict:
    """same / extends / different classification, fail-closed on any doubt.

    A hash-bound receipt (conclusion hash + canonical body hash) makes repeated
    runs reuse the verdict without another model call; the marker in the topic
    body keeps the write itself idempotent. Model failure, an unusable reply or
    an uncertain verdict falls back to `different` (the plain append), so no
    information is ever lost.
    """
    key = assertion_key(conclusion, canonical)
    if not assertion_enabled():
        return {"verdict": "different", "supplement": None, "key": key,
                "reason": "MEMORY_INTAKE_ASSERTION is off", "source": "off"}
    cached = load_assertion_receipt(conclusion, canonical)
    if cached is not None:
        return {**cached, "key": key, "source": "receipt"}
    text = response_text
    if text is None:
        try:
            text = llm_json.run_model(assertion_prompt(canonical, conclusion))
        except llm_json.RateLimited:
            # Propagate provider rate limits so run_queue pauses cleanly before
            # mutating the topic instead of appending an unchecked duplicate.
            raise
        except llm_json.LLMError as exc:
            return {"verdict": "different", "supplement": None, "key": key,
                    "reason": f"assertion model call failed (fail-closed append): {exc}",
                    "source": "fallback"}
    try:
        parsed = llm_json.extract_json(text)
    except llm_json.LLMError as exc:
        return {"verdict": "different", "supplement": None, "key": key,
                "reason": f"assertion reply unreadable (fail-closed append): {exc}",
                "source": "fallback"}
    if not isinstance(parsed, dict):
        parsed = {}
    verdict = str(parsed.get("verdict") or "").strip().lower()
    if verdict not in ASSERTION_VERDICTS:
        return {"verdict": "different", "supplement": None, "key": key,
                "reason": f"assertion verdict unusable (fail-closed append): {verdict or 'missing'}",
                "source": "fallback"}
    supplement = str(parsed.get("supplement") or "").strip()
    if verdict == "extends" and (not supplement or "\n" in supplement or reasons(supplement)):
        # An extends verdict without a clean one-line detail would drop the new
        # information; append the whole (already screened) conclusion instead.
        verdict = "different"
        supplement = None
    receipt = {"verdict": verdict, "supplement": supplement,
               "reason": str(parsed.get("reason") or "")[:300],
               "conclusion_sha256": digest(conclusion), "body_sha256": digest(canonical),
               "at": datetime.now().astimezone().isoformat(timespec="seconds"),
               "reviewer": f"llm:{llm_json.model()}"}
    save_assertion_receipt(key, receipt)
    return {**receipt, "key": key, "source": "model"}


def _update_existing_topic_locked(store: Path, target_slug: str, decision: dict) -> dict:
    """Merge new facts into an existing private topic instead of creating a near-duplicate."""
    path = topic_path(store, target_slug)
    if not path.is_file():
        raise IntakeError(f"existing topic disappeared before update: {target_slug}")
    before_bytes = path.read_bytes()
    before_sha = digest(before_bytes.decode("utf-8", errors="replace"))
    parsed = split_frontmatter(before_bytes.decode("utf-8", errors="replace"))
    if not parsed:
        raise IntakeError(f"existing topic has no frontmatter: {target_slug}")
    fields, meta, existing_body = parsed
    existing_publish = (meta.get("publish") or fields.get("publish") or "private").lower()
    if existing_publish == "public":
        return {"needs_review": True, "slug": target_slug, "publish": "public",
                "reason": "near-duplicate of public topic requires manual review/attestation"}
    base = current_body(existing_body).strip()
    marker = f"<!-- memory-intake:{digest(decision['conclusion'])[:16]} -->"
    if marker in base or similarity.normalized_body(decision["conclusion"]) in similarity.normalized_body(base):
        return {"duplicate": True, "slug": target_slug, "publish": existing_publish}
    # Write-side assertion check: send only the topic's canonical body plus the
    # new conclusion to MEMORY_LLM_MODEL (same-model policy as the nightly
    # consolidate review, same 2500-char body budget as its pair prompt).
    # same -> provenance marker only; extends -> the extra detail explicitly
    # marked 补充; different/uncertain -> plain append.
    assertion = resolve_assertion(decision["conclusion"], canonical_paragraph(base)[:2500])
    today = date.today().isoformat()
    if assertion["verdict"] == "same":
        addition = marker
    elif assertion["verdict"] == "extends":
        addition = f"- ({today}) 补充：{assertion['supplement']}\n\n{marker}"
    else:
        addition = f"- ({today}) {decision['conclusion']}\n\n{marker}"
    merged_body = f"{base}\n\n{addition}\n"
    existing_tags = parse_tags(meta.get("tags"))
    merged_tags = parse_tags([*existing_tags, *(decision.get("tags") or [])])[:16]
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md", delete=False) as stream:
        stream.write(merged_body)
        body_file = stream.name
    try:
        command = [sys.executable, str(MEMORY_PY), "update", target_slug,
                   "--body-file", body_file]
        for tag in merged_tags:
            command += ["--tag", tag]
        salience_rank = {"high": 2, "normal": 1, "low": 0}
        if salience_rank.get(decision.get("salience", "normal"), 1) > salience_rank.get(meta.get("salience", "normal"), 1):
            command += ["--salience", decision["salience"]]
        if not path.is_file():
            raise IntakeError(f"existing topic disappeared before update: {target_slug}")
        current_sha = digest(path.read_bytes().decode("utf-8", errors="replace"))
        if current_sha != before_sha:
            raise IntakeError(
                f"existing topic modified before update ({target_slug}: expected {before_sha[:12]}, "
                f"got {current_sha[:12]})"
            )
        run(command, env=memory_env(store), what="memory update")
    finally:
        Path(body_file).unlink(missing_ok=True)
    after_sha = digest(path.read_text(encoding="utf-8", errors="replace"))
    return {"store": True, "updated_existing": True, "slug": target_slug,
            "publish": existing_publish, "marker": marker, "assertion": assertion,
            "status": meta.get("status", "hypothesis"),
            "before_sha256": before_sha, "after_sha256": after_sha}


def write_topic(store: Path, repo: Path, decision: dict, *, pooled: bool = False,
                source_sha: str = "", review_sha: str = "", reviewer: str = "", grade: str = "C") -> dict:
    # Serialize with promote_dreaming.py: order allocation, the store write and the
    # projection must be one transaction, or two public writers can claim one order.
    lock_path = store / ".dreaming-promotion.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_handle = lock_path.open("a")
    try:
        fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        lock_handle.close()
        raise IntakeError("promotion lock is held; the item stays queued for the next run") from exc
    try:
        target_slug = decision.get("existing_topic")
        if not pooled:
            if target_slug:
                return _update_existing_topic_locked(store, target_slug, decision)
            return _write_topic_locked(store, repo, decision)
        with candidate_pool.open_candidate(store, decision["conclusion"]) as row:
            candidate_pool.record_source(row, source="distillation", grade=grade, source_sha256=source_sha,
                                         review_sha256=review_sha, reviewer=reviewer, requested=decision["publish"],
                                         bindings=decision.get("bindings") if decision["publish"] == "public" else None)
            prior = row.get("result") or {}
            if prior.get("outlet") in {"public", "private"}:
                return {"duplicate": True, "slug": prior.get("topic")}
            if target_slug:
                written = _update_existing_topic_locked(store, target_slug, decision)
                if not written.get("needs_review") and not written.get("duplicate"):
                    row["result"] = {"outlet": written["publish"], "topic": written["slug"], "op": "update"}
                return written
            written = _write_topic_locked(store, repo, decision)
            row["result"] = {"outlet": written["publish"], "topic": written["slug"]}
            return written
    finally:
        lock_handle.close()


def _write_topic_locked(store: Path, repo: Path, decision: dict) -> dict:
    marker = f"<!-- memory-intake:{digest(decision['conclusion'])[:16]} -->"
    order = None
    publish = decision["publish"]
    if publish == "public":
        order = next_order(store)
        if order is None:
            publish = "private"
    body = f"# {decision['summary']}\n\n{decision['conclusion']}\n\n{marker}\n"
    if publish == "public":
        body = ("---\nmetadata:\n"
                f"  order: {order}\n  separator: true\n"
                "---\n\n" + body)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md", delete=False) as stream:
        stream.write(body)
        body_file = stream.name
    try:
        verified = decision["kind"] in ("preference", "rule") and decision.get("evidence_grade") != "C"
        status = "verified" if verified else "hypothesis"
        command = [sys.executable, str(MEMORY_PY), "add", decision["slug"],
                   "--summary", decision["summary"], "--body-file", body_file,
                   "--type", (decision["slug"].split("-", 1)[0] if structured(store) else
                              "feedback" if decision["kind"] in ("preference", "rule") else "project"),
                   "--scope", decision["scope"], "--salience", decision["salience"],
                   "--status", status, "--publish", publish]
        for tag in decision["tags"]:
            command += ["--tag", tag]
        run(command, env=memory_env(store), what="memory write")
    finally:
        Path(body_file).unlink(missing_ok=True)
    result = {"store": True, "slug": decision["slug"], "publish": publish,
              "marker": marker, "status": status}
    if publish == "public":
        manifest = repo / MANIFEST_REL
        try:
            run([sys.executable, str(PUBLISH_PY), "--write", "--repo", str(repo),
                 "--store", str(store), "--manifest", str(manifest)],
                env=memory_env(store), what="publish projection")
        except IntakeError as exc:
            run([sys.executable, str(MEMORY_PY), "update", decision["slug"], "--publish", "private"],
                env=memory_env(store), what="downgrade to private")
            result.update(publish="private", projection_error=str(exc)[:300])
    return result


def record(entry: dict) -> None:
    path = state_dir() / "ledger.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")


def public_writes_today() -> int:
    path = state_dir() / "ledger.jsonl"
    if not path.is_file():
        return 0
    today = date.today().isoformat()
    count = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("action") == "written" and entry.get("publish") == "public" \
                and str(entry.get("at", "")).startswith(today):
            count += 1
    return count


# --- process --------------------------------------------------------------

def process(item: dict, *, dry_run: bool, llm_response: str | None,
            repo: Path, store: Path, topics_cache: list[dict] | None = None,
            aliases_cache: dict[str, str] | None = None) -> dict:
    base = {"id": item["id"], "task_id": item["task_id"], "stage": item["stage"],
            "worker_agent": item.get("worker_agent", ""),
            "at": datetime.now().astimezone().isoformat(timespec="seconds")}
    if str(item.get("task_id", "")).startswith("patrol-"):
        return {**base, "action": "skipped", "reason": "patrol brief is supervisor-generated"}
    # Pre-upgrade items did not bind a source at capture. New items retain
    # that verdict across a delayed model run and transcript rotation.
    if (item["stage"] == "chat" and item.get("owner_dm_verified") is not True
            and not is_owner_chat(item["result"].get("session", ""), *owner_chat_routes())):
        return {**base, "action": "skipped", "reason": "outside configured owner DMs"}
    topics = topics_cache if topics_cache is not None else store_topics(store)
    aliases = aliases_cache if aliases_cache is not None else (redirects(store) if store.is_dir() else {})
    prompt = curator_prompt(item, topics)
    if llm_response is not None:
        text = Path(llm_response).read_text(encoding="utf-8")
    else:
        text = llm_json.run_model(prompt)
    pooled = (repo / candidate_pool.MARKER).is_file()
    decision = validate_decision(llm_json.extract_json(text), topics, pooled=pooled, aliases=aliases)
    source_sha = candidate_pool.sha256(json.dumps(item, ensure_ascii=False, sort_keys=True).encode())
    reviewer = "fixture" if llm_response is not None else f"llm:{llm_json.model()}"
    grade = "C" if item["stage"] == "outcome" else "B"
    if pooled and not decision["store"] and not dry_run:
        with candidate_pool.open_candidate(store, f"archived-distillation:{source_sha}") as row:
            candidate_pool.record_source(row, source="distillation", grade=grade, source_sha256=source_sha,
                                         review_sha256=digest(text), reviewer=reviewer, requested="archive")
            row["result"] = {"outlet": "archive"}
    if not decision["store"]:
        return {**base, "action": "skipped", "reason": decision["reason"],
                "existing_topic": decision.get("existing_topic"),
                "match": decision.get("match")}
    if item["result"].get("worker_lessons"):
        decision["publish"] = "private"
    target_existing = decision.get("existing_topic")
    if target_existing:
        existing_row = next((t for t in topics if t["slug"] == target_existing), None)
        if existing_row and existing_row.get("publish") == "public":
            return {**base, "action": "needs_review",
                    "reason": "near-duplicate of public topic requires manual review/attestation",
                    "existing_topic": target_existing, "match": decision.get("match")}
        if dry_run:
            return {**base, "action": "would_update", "existing_topic": target_existing,
                    "match": decision.get("match"),
                    **{key: decision[key] for key in ("slug", "summary", "conclusion", "scope", "salience", "publish")}}
    elif decision["slug"] and any(topic["slug"] == decision["slug"] for topic in topics):
        return {**base, "action": "skipped", "reason": "slug exists",
                "existing_topic": decision["slug"]}
    if pooled:
        decision["publish"] = candidate_pool.outlet(
            decision["summary"] + "\n" + decision["conclusion"], source="distillation",
            grade=grade, wanted=decision["publish"], bindings=decision["bindings"], workspace=repo)
    if pooled and decision["publish"] in {"archive", "rejected"}:
        if decision["publish"] == "archive" and not dry_run:
            with candidate_pool.open_candidate(store, decision["conclusion"]) as row:
                candidate_pool.record_source(row, source="distillation", grade=grade, source_sha256=source_sha,
                                             review_sha256=digest(text), reviewer=reviewer, requested="archive")
                if not row["result"]:
                    row["result"] = {"outlet": "archive"}
        return {**base, "action": "skipped", "reason": "transient or protected content"}
    if pooled:
        decision["evidence_grade"] = grade
    if decision["publish"] == "public" and public_writes_today() >= MAX_PUBLIC_PER_DAY:
        decision["publish"] = "private"
        decision["reason"] += " (daily public cap)"
    if dry_run:
        return {**base, "action": "would_write", **{key: decision[key] for key in
                ("slug", "summary", "conclusion", "scope", "salience", "publish")}}
    written = write_topic(store, repo, decision, pooled=pooled, source_sha=source_sha,
                          review_sha=digest(text), reviewer=reviewer, grade=grade)
    if written.get("needs_review"):
        return {**base, "action": "needs_review", "reason": written.get("reason", "needs review"),
                "existing_topic": written.get("slug"), "match": decision.get("match")}
    if written.get("duplicate"):
        return {**base, "action": "skipped", "reason": "duplicate candidate",
                "existing_topic": written.get("slug")}
    action = "updated" if written.get("updated_existing") else "written"
    entry = {**base, "action": action, **written, "summary": decision["summary"],
             "source_kind": "distillation",
             "candidate_sha256": digest(decision["conclusion"]),
             "response_sha256": digest(text),
             "reviewer": "fixture" if llm_response is not None else f"llm:{llm_json.model()}",
             "conclusion": decision["conclusion"], "scope": decision["scope"],
             "salience": decision["salience"], "confidence": decision["confidence"],
             "reason": decision["reason"], "user_words_sha256": item["prompt_sha256"]}
    if decision.get("match"):
        entry["match"] = decision["match"]
    record(entry)
    return entry


def queue_items(task: str | None) -> list[Path]:
    queue = state_dir() / "queue"
    if not queue.is_dir():
        return []
    paths = sorted(queue.glob("*.json"), key=lambda path: path.stat().st_mtime)
    return [path for path in paths if task is None or path.name.startswith(task + "-")]


def superseded_by_outcome(item: dict, queue_dir: Path) -> str | None:
    """Return the queued outcome filename when it strictly covers this dispatch item."""
    if item.get("stage") != "dispatch":
        return None
    task_id = str(item.get("task_id") or "")
    if not task_id:
        return None
    outcome_path = queue_dir / f"{task_id}-outcome.json"
    if not outcome_path.is_file():
        return None
    try:
        outcome = json.loads(outcome_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(outcome, dict) or outcome.get("stage") != "outcome":
        return None
    if not item.get("prompt_sha256") or outcome.get("prompt_sha256") != item.get("prompt_sha256"):
        return None
    if (item.get("user_words") or "") not in (outcome.get("user_words") or ""):
        return None
    return outcome_path.name


def run_queue(args) -> dict:
    item_paths = queue_items(args.task)
    summary = {"seen": len(item_paths), "written": 0, "updated": 0, "skipped": 0, "failed": 0, "results": []}
    store_resolved = args.store.resolve()
    repo_resolved = args.repo.resolve()
    topics_cache: list[dict] | None = None
    aliases_cache: dict[str, str] | None = None
    budget_used = 0
    for path in item_paths:
        if budget_used >= args.limit:
            break
        handle = lock()
        try:
            if not path.exists():
                continue
            item = json.loads(path.read_text(encoding="utf-8"))
            # A previous worker may have written the receipt just before exit
            # or while capture was publishing the same content-addressed item.
            if item["stage"] == "chat" and (state_dir() / "processed" / path.name).exists():
                summary["skipped"] += 1
                if not args.dry_run:
                    path.unlink()
                continue
            superseding = superseded_by_outcome(item, state_dir() / "queue")
            if superseding:
                result = {
                    "id": item.get("id", ""),
                    "task_id": item.get("task_id", ""),
                    "stage": item.get("stage", ""),
                    "worker_agent": item.get("worker_agent", ""),
                    "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "action": "skipped",
                    "reason": f"superseded by queued outcome ({superseding})",
                }
                summary["skipped"] += 1
                summary["results"].append(result)
                if not args.dry_run:
                    atomic_write(state_dir() / "processed" / path.name,
                                 json.dumps({"item": item, "result": result}, ensure_ascii=False, indent=2) + "\n")
                    path.unlink(missing_ok=True)
                if args.task is not None:
                    budget_used += 1
                continue
            budget_used += 1
            if topics_cache is None:
                topics_cache = store_topics(store_resolved)
                aliases_cache = redirects(store_resolved) if store_resolved.is_dir() else {}
            try:
                result = process(item, dry_run=args.dry_run, llm_response=args.llm_response,
                                 repo=repo_resolved, store=store_resolved,
                                 topics_cache=topics_cache, aliases_cache=aliases_cache)
            except llm_json.RateLimited:
                # Preserve both retry counts and queue order for the next run.
                summary["paused"] = "rate_limit"
                break
            except (IntakeError, llm_json.LLMError, OSError, ValueError) as exc:
                if not args.dry_run:
                    item["attempts"] = int(item.get("attempts", 0)) + 1
                    item["last_error"] = str(exc)[:400]
                    if item["attempts"] >= MAX_ATTEMPTS:
                        atomic_write(state_dir() / "failed" / path.name, json.dumps(item, ensure_ascii=False, indent=2) + "\n")
                        path.unlink(missing_ok=True)
                    else:
                        atomic_write(path, json.dumps(item, ensure_ascii=False, indent=2) + "\n")
                summary["failed"] += 1
                summary["results"].append({"task_id": item.get("task_id"), "action": "failed",
                                           "error": str(exc)[:300]})
                continue
            summary["results"].append(result)
            if result.get("action") == "written":
                summary["written"] += 1
                topics_cache = None
            elif result.get("action") == "updated":
                summary["updated"] += 1
                topics_cache = None
            else:
                summary["skipped"] += 1
            if not args.dry_run:
                if item.get("result", {}).get("worker_lessons"):
                    _reconcile_learning_memory(str(item.get("task_id") or ""), result)
                atomic_write(state_dir() / "processed" / path.name,
                             json.dumps({"item": item, "result": result}, ensure_ascii=False, indent=2) + "\n")
                path.unlink(missing_ok=True)
        finally:
            handle.close()
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--store", type=Path, default=DEFAULT_STORE)
    parser.add_argument("--repo", type=Path, default=DEFAULT_REPO)
    sub = parser.add_subparsers(dest="command", required=True)
    cap = sub.add_parser("capture", help="queue one task's user words (no model call)")
    cap.add_argument("--task-dir", type=Path, required=True)
    cap.add_argument("--stage", choices=("dispatch", "outcome"), default="dispatch")
    cap.add_argument("--notice", action="store_true", help="reserve a reminder for the end notice")
    cap.add_argument("--check", action="store_true", help="report what would be queued")
    run = sub.add_parser("run", help="distil queued items through the model")
    run.add_argument("--limit", type=int, default=5)
    run.add_argument("--task")
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--llm-response", type=Path, help="read one fake model reply (tests)")
    chat = sub.add_parser("capture-chat", help="queue the day's user lines from the private corpus")
    chat.add_argument("--date", default=date.today().isoformat())
    chat.add_argument("--workspace", type=Path, default=DEFAULT_REPO)
    sub.add_parser("status", help="queue/processed/failed counts")
    learn = sub.add_parser("learning", help="inspect or record human votes on local learning candidates")
    lsub = learn.add_subparsers(dest="learning_cmd", required=True)
    llist = lsub.add_parser("list", help="list local learning candidates")
    llist.add_argument("--group", choices=("memory", "skill"))
    llist.add_argument("--pending", action="store_true")
    lrev = lsub.add_parser("review", help="record a human adopted/declined vote (writes .review only)")
    lrev.add_argument("candidate_id")
    lrev.add_argument("vote", choices=("adopted", "declined"))
    cards = lsub.add_parser("cards", help="private template observations and approvals")
    command = cards.add_mutually_exclusive_group()
    command.add_argument("--replay", type=Path, help="dispatch log root (shadow only)")
    command.add_argument("--approved", action="store_true", help="read approved private cards only")
    command.add_argument("--apply", action="store_true")
    command.add_argument("--rollback", action="store_true")
    command.add_argument("--label", nargs=3, metavar=("RULE", "DIGEST", "VOTE"))
    lsub.add_parser("stats", help="learning candidate and adoption counts")
    args = parser.parse_args()
    try:
        if args.command == "capture":
            path, due = capture(args.task_dir, args.stage, notify=args.notice, check=args.check)
            if args.notice:
                print("learning-review" if due else "silent")
            else:
                print(json.dumps({"queued": str(path), "dry_run": args.check}, ensure_ascii=False))
            return 0
        if args.command == "run":
            if args.limit < 1:
                raise IntakeError("--limit must be positive")
            summary = run_queue(args)
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 1 if summary.get("paused") else 0
        if args.command == "capture-chat":
            paths = capture_chat(args.date, args.workspace.expanduser().resolve())
            print(json.dumps({"queued": len(paths), "date": args.date}, ensure_ascii=False))
            return 0
        if args.command == "learning":
            if args.learning_cmd == "cards":
                matches = []
                if args.replay:
                    for path in sorted(args.replay.glob("*/runner-summary.txt")):
                        task = path.parent
                        mandate = task / "mandate.json"
                        if task.name.startswith("patrol-") or task.is_symlink() or path.is_symlink():
                            continue
                        if mandate.is_file() and json.loads(mandate.read_text()).get("source", {}).get("kind") == "patrol":
                            continue
                        result = task_result(task)
                        result["report"], _ = split_learning(result["report"], "")
                        matches.append(learning_cards.suggestions(result))
                if args.label and args.label[0] not in learning_cards.RULES:
                    raise IntakeError("unknown rule")
                action = ("apply" if args.apply else "rollback" if args.rollback
                          else "label" if args.label else "shadow")
                rows = learning_cards.update(state_dir() / "learning", matches, action=action, label=args.label)
                if args.approved:
                    rows = {name: row for name, row in rows.items() if row["active"]}
                print(json.dumps(rows, ensure_ascii=False))
            elif args.learning_cmd == "list":
                print(json.dumps(learning_list(group=args.group, pending_only=args.pending),
                                 ensure_ascii=False, indent=2))
            elif args.learning_cmd == "review":
                print(json.dumps(learning_review(args.candidate_id, args.vote), ensure_ascii=False))
            else:
                print(json.dumps(learning_stats(), ensure_ascii=False))
            return 0
        counts = {name: len(list((state_dir() / name).glob("*.json")))
                  for name in ("queue", "processed", "failed")}
        counts["learning"] = learning_stats()
        print(json.dumps(counts, ensure_ascii=False))
        return 0
    except (IntakeError, llm_json.LLMError, OSError, ValueError) as exc:
        print(f"intake: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
