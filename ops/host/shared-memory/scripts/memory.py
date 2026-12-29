#!/usr/bin/env python3
"""Small, dependency-free CLI for a Markdown memory shared by several coding agents.

Topic format (compatible with Claude Code auto-memory):

    ---
    name: <slug, same as the filename>
    description: "<one-line hook used for recall>"
    metadata:
      type: user | feedback | project | reference
      scope: investment | engineering | persona | memory
      updated: YYYY-MM-DD
      salience: high | normal | low
      status: verified | hypothesis | stale
      tags: "dispatch, review"
      publish: public | private
      agent: <who wrote this revision>
    ---

    <body>
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import fnmatch
import math
import re
import stat
import subprocess
import sys
import tempfile

# The private recall counter sits next to this script in the installed skill. Keep memory.py
# importable when an older install has not copied recall.py yet: counting is best-effort.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from recall import (  # noqa: E402
        build_stats,
        events,
        load_stats_cached,
        log_path as recall_log_path,
        record as record_recall,
    )
except ImportError:  # pragma: no cover - only a partially installed skill
    def record_recall(source: str, topics) -> bool:
        return False
    recall_log_path = None
    load_stats_cached = None


DEFAULT_ROOT = Path(os.environ.get("SHARED_MEMORY_DIR", "~/.shared-memory")).expanduser()
DEFAULT_ROOT_PATH = Path.home() / ".shared-memory"
DEFAULT_STATE = Path.home() / ".local/state/shared-memory"
WRITE_RECEIPTS: dict[str, str] = {}
NEW_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
TOPIC_BASENAME_RE = r"[a-zA-Z0-9][a-zA-Z0-9_.-]*"
ROUTE_RE = rf"(?:(?:archive|indexes|topics/[a-z]+)/)?{TOPIC_BASENAME_RE}\.md"
TYPES = ("user", "feedback", "project", "reference", "incident", "decision", "lessons")
SALIENCE = ("high", "normal", "low")
STATUSES = ("verified", "hypothesis", "stale", "superseded")
PUBLISH = ("public", "private")
SCOPES = ("investment", "engineering", "persona", "memory")
SCOPE_RE = re.compile(r"[a-z][a-z0-9-]{0,31}")
AGENT_RE = re.compile(r"[a-z][a-z0-9-]{0,31}")
AGENT_NAMES = ("claude-code", "codex", "opencode", "dsh", "agy", "rick")
REQUIRED_METADATA = ("scope", "salience", "status", "publish", "agent")
# The audience split is the injection contract; `inject` below is its one implementation.
INJECT_AUDIENCES = {
    "direct": {"scopes": ("investment", "persona"), "salience": "high",
               "exclude_status": ("stale", "superseded")},
    "worker": {"scopes": ("engineering",), "status": "verified"},
    "investment-cron": {"scopes": ("investment",), "exclude_status": ("stale", "superseded")},
}
TAG_RE = re.compile(r"[a-z0-9\u3400-\u4dbf\u4e00-\u9fff][a-z0-9._+\-\u3400-\u4dbf\u4e00-\u9fff]{0,31}")
MAX_TAGS = 16
MAIN_INDEX = "MEMORY.md"
REDIRECTS = "indexes/redirects.tsv"
# Topic names say what kind of memory they hold; the prefix also picks the index a new topic lands in.
PREFIXES = ("feedback-", "lessons-", "decision-", "project-", "incident-", "reference-")


ROUTES = "indexes/routes.tsv"
TOPIC_TYPES = tuple(prefix[:-1] for prefix in PREFIXES)
HISTORY_MARKER = "<!-- historical-topic:start -->"


def structured(root: Path) -> bool:
    return (root / "topics").is_dir()


def topic_files(root: Path, *, legacy_archive: bool = False) -> list[Path]:
    if structured(root):
        return sorted(path for kind in TOPIC_TYPES for path in (root / "topics" / kind).glob("*.md")
                      if not path.is_symlink())
    files = [path for path in root.glob("*.md") if path.name != MAIN_INDEX and not path.name.startswith(".")]
    if legacy_archive:
        files.extend((root / "archive").glob("*.md"))
    return sorted(files)


def lifecycle(fields: dict, meta: dict) -> str:
    value = fields.get("status", "active")
    if value in {"historical", "superseded"}:
        return value
    return "superseded" if meta.get("status") == "superseded" else "active"


def topic_list(fields: dict, key: str) -> list[str]:
    try:
        items = json.loads(fields.get(key, "[]"))
    except (ValueError, TypeError):
        return []
    return [item for item in items if isinstance(item, str)] if isinstance(items, list) else []


def current_body(body: str) -> str:
    return body.split("\n" + HISTORY_MARKER, 1)[0].rstrip()


def topic_in_store(root: Path, slug: str) -> Path:
    kind = next((part for part in TOPIC_TYPES if slug.startswith(part + "-")), "project")
    return root / "topics" / kind / f"{slug}.md" if structured(root) else root / f"{slug}.md"


def generate_index(root: Path) -> str:
    lines = [
        "## 共享记忆",
        "",
        "按主题检索。已有 slug 用 `memory.py read <slug>`。未知主题用",
        "`memory.py search '<关键词>' --type <type> --scope <scope>`（筛选项可省略）。",
        "",
        "当前用户指令优先。历史条目和旧运行事实只作证据，每次按实际来源核验。",
        "",
        "### 长期约定",
        "",
    ]
    for path in topic_files(root):
        parsed = split_frontmatter(path.read_text(encoding="utf-8"))
        if parsed and lifecycle(parsed[0], parsed[1]) == "active" and parsed[0].get("index_pin") == "true":
            # Doctor regenerates this projection on every read. A write-time
            # date (used by flat journal entries) would expire it at midnight.
            lines.append(f"- `{path.relative_to(root)}` — {parsed[0]['description']}")
    lines.extend(("", "### 主题类型", "",
                  "feedback 偏好与规则 · project 系统机制 · incident 事故 · decision 决策",
                  "· reference 查法 · lessons 跨事件教训。", ""))
    return "\n".join(lines)


def default_index(slug: str, root: Path | None = None) -> str:
    """Index a new topic is routed from: the first `<glob>\t<index>` line of indexes/routes.tsv
    whose glob matches the slug; MEMORY.md when the store has no routing table or nothing matches."""
    path = (root or memory_root()) / ROUTES
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#") and "\t" in line:
                pattern, index = (part.strip() for part in line.split("\t", 1))
                if fnmatch.fnmatchcase(slug, pattern):
                    return index
    return MAIN_INDEX


def _is_active_topic_file(path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    try:
        parsed = split_frontmatter(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    if not parsed:
        return True
    return lifecycle(parsed[0], parsed[1]) == "active"


def _collect_aliases(root: Path, topic: Path, fields: dict, aliases: dict[str, str]) -> None:
    for old in topic_list(fields, "aliases"):
        if old in aliases and aliases[old] != topic.stem:
            raise ValueError(f"alias has multiple owners: {old}")
        if _is_active_topic_file(topic_in_store(root, old)):
            raise ValueError(f"alias shadows topic: {old}")
        aliases[old] = topic.stem


def redirects(root: Path) -> dict[str, str]:
    """Map old slugs to current slugs, including legacy redirect files."""
    path = root / REDIRECTS
    if structured(root):
        aliases: dict[str, str] = {}
        fallback: dict[str, str] = {}
        for topic in topic_files(root):
            parsed = split_frontmatter(topic.read_text(encoding="utf-8"))
            if not parsed:
                continue
            fields, meta, _ = parsed
            _collect_aliases(root, topic, fields, aliases)
            state = lifecycle(fields, meta)
            if state == "superseded":
                target = (fields.get("superseded_by") or meta.get("superseded_by") or "").removesuffix(".md")
                if target and target != topic.stem:
                    fallback[topic.stem] = target
            elif state == "historical":
                target = (fields.get("redirect_to") or "").removesuffix(".md")
                if target and target != topic.stem:
                    fallback[topic.stem] = target
        for old, target in fallback.items():
            aliases.setdefault(old, target)
        return aliases
    if not path.is_file():
        return {}
    pairs = (line.split("\t") for line in path.read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("#"))
    return {old.strip(): new.strip() for old, new in pairs}
MAIN_INDEX_BUDGET = 8_000
SUB_INDEX_BUDGET = 16_000
TOPIC_BUDGET = 16_000
DESCRIPTION_LIMIT = 300
# Header written by the previous `add` helper in front of the real body.
LEGACY_WRAPPER_RE = re.compile(r"\A# [^\n]*\n\n- Updated: (\d{4}-\d{2}-\d{2})\n\n+")


def memory_root() -> Path:
    root = DEFAULT_ROOT
    if not root.is_dir():
        raise SystemExit(f"shared memory directory not found: {root}")
    return root


def guard_write_isolation() -> None:
    """Refuse to write a copied store when its state directory stayed at the live default.

    A throwaway store with the live history is how the 2026-11-08 incident committed a
    5-file tree over the real store. Read-only commands stay usable on copies.
    """
    try:
        isolated = memory_root().resolve() != DEFAULT_ROOT_PATH.resolve()
    except OSError:
        isolated = True
    if not isolated:
        return
    if not os.environ.get("SHARED_MEMORY_STATE"):
        raise SystemExit("refusing to write: SHARED_MEMORY_STATE must be set when "
                         "SHARED_MEMORY_DIR is not the default shared store")
    if Path(os.environ["SHARED_MEMORY_STATE"]).expanduser().resolve() == DEFAULT_STATE.resolve():
        raise SystemExit("refusing to write: SHARED_MEMORY_STATE is still the live state")


def remember_write(path: Path) -> None:
    try:
        WRITE_RECEIPTS[str(path.relative_to(memory_root()))] = hashlib.sha256(path.read_bytes()).hexdigest()
    except (OSError, ValueError):
        pass


def topic_path(root: Path, topic: str) -> Path:
    name = topic.removesuffix(".md")
    if structured(root) and name != "MEMORY" and ".." not in name:
        name = name.removeprefix("archive/")
        if re.fullmatch(TOPIC_BASENAME_RE, name):
            direct = topic_in_store(root, name)
            if direct.is_file() and not direct.is_symlink() and direct.resolve().is_relative_to(root.resolve()):
                return direct
            old = redirects(root).get(name)
            path = topic_in_store(root, old) if old else direct
            if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                raise SystemExit("topic must stay inside the shared memory directory")
            return path
        if re.fullmatch(rf"topics/(?:{'|'.join(TOPIC_TYPES)})/{TOPIC_BASENAME_RE}", name):
            path = root / f"{name}.md"
            if not path.is_symlink() and path.resolve().is_relative_to(root.resolve()):
                return path
    if not re.fullmatch(r"(?:(?:archive|indexes)/)?[a-zA-Z0-9][a-zA-Z0-9_.-]*", name) or ".." in name:
        raise SystemExit("topic must be a filename, indexes/filename or archive/filename")
    path = root / f"{name}.md"
    if not path.resolve().is_relative_to(root.resolve()):
        raise SystemExit("topic must stay inside the shared memory directory")
    return path


def atomic_write(
    path: Path,
    content: str,
    mode: int = 0o644,
    *,
    mkdir: bool = False,
    dir_mode: int | None = None,
) -> None:
    if mkdir:
        if dir_mode is None:
            path.parent.mkdir(parents=True, exist_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True, mode=dir_mode)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def locked(root: Path):
    lock = (root / ".shared-memory.lock").open("a+", encoding="utf-8")
    fcntl.flock(lock, fcntl.LOCK_EX)
    return lock


# --- attribution -----------------------------------------------------------

def _ancestry() -> list[str]:
    """Command lines of this process's ancestors, nearest first (Linux /proc)."""
    names, pid = [], os.getppid()
    for _ in range(16):
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            stat = Path(f"/proc/{pid}/stat").read_text()
        except OSError:
            break
        names.append(cmd[:300])
        pid = int(stat.rsplit(")", 1)[1].split()[1])
        if pid <= 1:
            break
    return names


def agent_of(cmd: str) -> str | None:
    """The coding agent a process command line belongs to, if any."""
    words = cmd.split()
    if not words:
        return None
    exe = Path(words[0]).name
    script = Path(words[1]).name if len(words) > 1 and exe in ("node", "bun", "python3", "python") else ""
    # agy is a symlink to the native Antigravity binary. Match the executable only.
    if exe in ("agy", "antigravity"):
        return "agy"
    for agent, marks in (("codex", ("codex",)), ("opencode", ("opencode", ".opencode")), ("dsh", ("dsh",)),
                         ("claude-code", ("claude",))):
        if exe in marks or script in marks or any(f"/bin/{m} " in cmd + " " for m in marks):
            return agent
        # Node CLIs are often launched as `node .../node_modules/<pkg>/bin.js`, where neither
        # the executable nor the script basename is the agent. Match the package/dir component
        # instead (`@deepseek-ai/dsh`, `@openai/codex`, `opencode-ai`, `@anthropic-ai/claude-code`).
        if any(re.search(rf"(?:^|[/@]){re.escape(mark)}(?:[/.-]|$)", cmd) for mark in marks):
            return agent
    return None


def detect_agent() -> str:
    """The agent writing this revision, from the same markers memctl attributes history with.

    `MEMCTL_AGENT` is the explicit override. OpenClaw's assistant is checked before
    CLAUDECODE because its claude-cli backend also sets that marker. The last
    resort is `unattributed`, which is truthful and still satisfies the schema.
    """
    override = (os.environ.get("MEMCTL_AGENT") or os.environ.get("AGENT_DISPATCH_AGENT") or "").strip()
    if override:
        return override
    if os.environ.get("OPENCLAW_AGENT") or os.environ.get("OPENCLAW_SESSION_ID"):
        return "rick"
    if os.environ.get("DSH_SESSION_ID") or os.environ.get("DSH_PROFILE") or os.environ.get("DSH_HOME"):
        return "dsh"
    if os.environ.get("CLAUDECODE"):
        return "claude-code"
    marker = os.environ.get("AI_AGENT", "").lower()
    for agent in AGENT_NAMES:
        if marker.startswith(agent):
            return agent
    for cmd in _ancestry():
        agent = agent_of(cmd)
        if agent:
            return agent
    return "unattributed"


# --- frontmatter -----------------------------------------------------------

def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return re.sub(r'\\(["\\])', r"\1", value[1:-1])
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def _quote(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_.:+-]+", value):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def split_frontmatter(text: str) -> tuple[dict[str, str], dict[str, str], str] | None:
    """Parse the flat subset of YAML used by memory topics.

    Returns (top-level fields, metadata fields, body), or None when the text has
    no frontmatter. Raises ValueError for frontmatter this parser cannot round-trip.
    """
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 3)
    if end < 0:
        if not text.rstrip().endswith("\n---"):
            raise ValueError("unterminated frontmatter")
        end = len(text.rstrip()) - 4
    head, body = text[4:end], text[end + 5:]
    fields: dict[str, str] = {}
    meta: dict[str, str] = {}
    in_meta = False
    for line in head.splitlines():
        if not line.strip():
            continue
        top = re.fullmatch(r"([A-Za-z_][\w-]*):[ \t]*(.*)", line)
        if top:
            key, value = top[1], top[2].strip()
            in_meta = key == "metadata" and not value
            if not in_meta:
                if value in (">", "|", ">-", "|-"):
                    raise ValueError(f"block scalar in {key}")
                fields[key] = _unquote(value)
            continue
        nested = re.fullmatch(r"[ \t]+([A-Za-z_][\w-]*):[ \t]*(.*)", line)
        if nested and in_meta:
            meta[nested[1]] = _unquote(nested[2].strip())
            continue
        raise ValueError(f"unsupported frontmatter line: {line[:60]}")
    return fields, meta, body


def render_topic(slug: str, description: str, meta: dict[str, str], body: str,
                 fields: dict[str, str] | None = None) -> str:
    ordered = {key: meta[key] for key in ("type", "updated") if meta.get(key)}
    ordered.update((key, value) for key, value in meta.items() if key not in ordered and value)
    lines = ["---", f"name: {slug}", f"description: {_quote(description)}", "metadata:"]
    lines += [f"  {key}: {_quote(value)}" for key, value in ordered.items()]
    for key, value in (fields or {}).items():
        if key not in {"name", "description", "metadata"}:
            lines.append(f"{key}: {value}" if key in {"aliases", "replaces", "supersedes", "merged_from"}
                         else f"{key}: {_quote(value)}")
    return "\n".join(lines) + "\n---\n\n" + body.strip("\n") + "\n"


def infer_type(slug: str) -> str:
    for prefix, kind in (("feedback-", "feedback"), ("user-", "user"), ("profile-", "user"), ("reference-", "reference")):
        if slug.startswith(prefix):
            return kind
    return "project"


def one_line(text: str) -> str:
    text = " ".join(text.replace("**", "").split())
    return text if len(text) <= DESCRIPTION_LIMIT else text[: DESCRIPTION_LIMIT - 1] + "…"


def parse_tags(value: str | list[str] | None) -> list[str]:
    """Normalize a comma-separated tag list (or repeated `--tag` values).

    Tags are written with the note, not inferred later. Lowercase, unique, at most
    32 characters each, and at most MAX_TAGS per topic.
    """
    if value is None:
        return []
    raw = value if isinstance(value, (list, tuple)) else str(value).split(",")
    tags: list[str] = []
    for item in raw:
        for token in str(item).split(","):
            tag = token.strip().lstrip("#").lower()
            if not tag:
                continue
            if not TAG_RE.fullmatch(tag):
                raise ValueError(f"invalid tag {tag!r}: use letters, digits, dot, underscore, plus or hyphen (≤32)")
            if tag not in tags:
                tags.append(tag)
    if len(tags) > MAX_TAGS:
        raise ValueError(f"too many tags ({len(tags)} > {MAX_TAGS})")
    return tags


def public_layout(fields: dict[str, str], meta: dict[str, str]) -> tuple[int, bool]:
    """Validate the projection fields before a public write and during publication."""
    order = (meta.get("order") or fields.get("order") or "").strip()
    if not order.isdecimal() or int(order) < 1:
        raise ValueError("publish: public needs an integer metadata.order")
    separator = (meta.get("separator") or fields.get("separator") or "").strip().lower()
    if separator not in ("true", "false"):
        raise ValueError("publish: public needs metadata.separator true|false")
    return int(order), separator == "true"


def metadata_problems(fields: dict[str, str], meta: dict[str, str]) -> list[str]:
    """Problems with the write-time memory metadata, as doctor/report text."""
    problems: list[str] = []
    for key, allowed in (("salience", SALIENCE), ("status", STATUSES), ("publish", PUBLISH)):
        value = meta.get(key) or fields.get(key)
        if value and value not in allowed:
            problems.append(f"{key} must be one of {', '.join(allowed)} (got {value!r})")
    if (meta.get("status") or fields.get("status")) == "superseded":
        if not NEW_SLUG_RE.fullmatch(meta.get("superseded_by", "")):
            problems.append("superseded topics need a replacement slug")
        if not re.fullmatch(r"[a-f0-9]{64}", meta.get("replacement_sha256", "")):
            problems.append("superseded topics need the reviewed replacement SHA-256")
    scope = meta.get("scope") or fields.get("scope")
    if scope and not SCOPE_RE.fullmatch(scope):
        problems.append(f"scope must be a lowercase identifier (got {scope!r})")
    agent = meta.get("agent") or fields.get("agent")
    if agent and not AGENT_RE.fullmatch(agent):
        problems.append(f"agent must be a lowercase identifier (got {agent!r})")
    try:
        parse_tags(meta.get("tags") or fields.get("tags"))
    except ValueError as exc:
        problems.append(str(exc))
    return problems


def missing_metadata(fields: dict[str, str], meta: dict[str, str]) -> list[str]:
    """Required write-time fields absent from a topic, as doctor text."""
    return [key for key in REQUIRED_METADATA if not (meta.get(key) or fields.get(key))]


# --- indexes ---------------------------------------------------------------

def index_refs(text: str) -> list[str]:
    """Read bullet hooks, including dotted filenames and one-level brace groups.

    All routes are relative to the memory root, including in archive indexes.
    """
    refs: list[str] = []
    for line in text.splitlines():
        if not line.startswith("- "):
            continue
        for token in re.findall(r"`([^`]+)`", line):
            brace = re.fullmatch(r"([^{}]*)\{([^{}]+)\}([^{}]*)", token)
            names = ([brace[1] + part.strip() + brace[3] for part in brace[2].split(",")]
                     if brace else [token])
            refs.extend(name for name in names if re.fullmatch(ROUTE_RE, name))
        # Claude Code auto-memory writes `- [Title](file.md) — hook`.
        refs.extend(name for name in re.findall(r"\]\(([^)\s]+)\)", line) if re.fullmatch(ROUTE_RE, name))
    return refs


def index_files(root: Path) -> list[str]:
    return [MAIN_INDEX] + sorted(str(p.relative_to(root)) for p in (root / "indexes").glob("MEMORY*.md"))


def index_hooks(root: Path) -> dict[str, str]:
    """Map each routed topic to the text of the index line that routes it."""
    hooks: dict[str, str] = {}
    for name in index_files(root):
        for line in (root / name).read_text(encoding="utf-8").splitlines():
            refs = index_refs(line)
            if not refs:
                continue
            text = re.sub(r"`([^`]+)`", lambda m: "" if index_refs(f"- {m[0]}") else m[1], line[2:])
            text = re.sub(r"^[\s+—–-]+", "", text)
            for ref in refs:
                hooks.setdefault(ref, text)
    return hooks


def topics(root: Path) -> list[Path]:
    if structured(root):
        return topic_files(root)
    skip = {root / name for name in index_files(root)}
    return sorted(p for p in root.rglob("*.md") if p not in skip and not p.name.startswith("."))


# --- commands --------------------------------------------------------------

def cmd_regenerate_index(args: argparse.Namespace) -> int:
    root = memory_root()
    if not structured(root):
        raise SystemExit("regenerate-index requires topics/")
    guard_write_isolation()
    with locked(root):
        atomic_write(root / MAIN_INDEX, generate_index(root))
        remember_write(root / MAIN_INDEX)
    return 0


def cmd_index(args: argparse.Namespace) -> int:
    lines = (memory_root() / MAIN_INDEX).read_text(encoding="utf-8").splitlines()
    print("\n".join(lines[: args.lines]))
    return 0


def _recall(source: str, paths) -> None:
    """Best-effort append to the private counter; a read must never fail because of it."""
    try:
        root = memory_root()
        names = [str(path.relative_to(root)).removesuffix(".md") if isinstance(path, Path)
                 else str(path).removesuffix(".md") for path in paths]
        names = [Path(name).name if name.startswith("topics/") else name for name in names
                 if name != "MEMORY" and not name.startswith("indexes/")]
        record_recall(source, names)
    except Exception:
        return


def _resolve_structured_read(root: Path, topic: str, *, raw: bool = False) -> tuple[Path, str | None]:
    """Resolve a structured-store slug for reading, following supersede/archive redirects."""
    name = topic.removesuffix(".md").removeprefix("archive/")
    path = topic_path(root, topic)
    if raw or "/" in name or not NEW_SLUG_RE.fullmatch(name) or name == "MEMORY":
        return path, None
    alias_map = redirects(root)
    if not path.is_file():
        return path, None
    # If topic_path already resolved an alias (no direct file at `name`), report redirect.
    if path.stem != name:
        return path, f"# redirected: {name} -> {path.stem}"
    try:
        parsed = split_frontmatter(path.read_text(encoding="utf-8"))
    except ValueError:
        return path, None
    if not parsed:
        return path, None
    fields, meta, _ = parsed
    state = lifecycle(fields, meta)
    if state == "active":
        return path, None
    seen = {name}
    target = (fields.get("superseded_by") or meta.get("superseded_by")
              if state == "superseded" else fields.get("redirect_to") or "").removesuffix(".md")
    if not target:
        target = alias_map.get(name, "")
    while target and target not in seen:
        seen.add(target)
        cand = topic_in_store(root, target)
        if not cand.is_file() or cand.is_symlink():
            break
        try:
            cparsed = split_frontmatter(cand.read_text(encoding="utf-8"))
        except ValueError:
            return cand, f"# redirected: {name} -> {target}"
        if not cparsed or lifecycle(cparsed[0], cparsed[1]) == "active":
            return cand, f"# redirected: {name} -> {target}"
        cfields, cmeta, _ = cparsed
        cstate = lifecycle(cfields, cmeta)
        nxt = (cfields.get("superseded_by") or cmeta.get("superseded_by")
               if cstate == "superseded" else cfields.get("redirect_to") or "").removesuffix(".md")
        if not nxt:
            nxt = alias_map.get(target, "")
        if not nxt or nxt in seen:
            return cand, f"# redirected: {name} -> {target}"
        target = nxt
    if state == "historical":
        return path, f"# archived: {path.relative_to(root)}"
    if state == "superseded":
        return path, f"# superseded: {path.relative_to(root)}"
    return path, None


def cmd_read(args: argparse.Namespace) -> int:
    root = memory_root()
    if structured(root):
        path, note = _resolve_structured_read(root, args.topic, raw=getattr(args, "raw", False))
        if note:
            print(note, file=sys.stderr)
    else:
        path = topic_path(root, args.topic)
        moved = redirects(root).get(path.stem)
        if not path.is_file() and path.parent == root and moved and (root / f"{moved}.md").is_file():
            print(f"# renamed: {path.stem} -> {moved}", file=sys.stderr)
            path = root / f"{moved}.md"
        if not path.is_file() and path.parent == root and (root / "archive" / path.name).is_file():
            path = root / "archive" / path.name
            print(f"# archived: archive/{path.name}", file=sys.stderr)
    if not path.is_file():
        raise SystemExit(f"memory topic not found: {path.name}")
    print(path.read_text(encoding="utf-8"), end="")
    _recall("python-read", [path])
    return 0


HAN = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
# A query word is a run of Han characters or a run of anything else up to whitespace or CJK /
# full-width punctuation, so `MEMORY.md`, `T+0` and `check-clawock-guide` stay whole.
QUERY_WORD_RE = re.compile(f"[{HAN}]+|[^\\s{HAN}\u2000-\u206f\u3000-\u303f\uff01-\uff0f\uff1a-\uff20\uff3b-\uff40\uff5b-\uff65]+")
# Chinese words rarely run past four characters; a longer run is several words typed without spaces.
HAN_WORD_MAX = 4
# A topic must cover this share of the query's weight that the best-covering topic does.
SEARCH_COVERAGE = 0.6


def segment_han(run: str, frequency, longest: int = HAN_WORD_MAX) -> list[str]:
    """Split a run of Han characters into the fewest pieces of 2-`longest` characters that occur in
    the store, preferring common pieces on a tie (通知 + 没送到 over 通知没 + 送到); characters no such
    piece covers (particles, words the store never uses) are dropped. `frequency(piece)` is the
    number of topics containing the piece."""
    best: list[tuple[int, int, float, list[str]]] = [(0, 0, 0.0, [])]
    for end in range(1, len(run) + 1):
        dropped, count, rarity, pieces = best[end - 1]
        options = [(dropped + 1, count, rarity, pieces)]
        for size in range(2, min(longest, end) + 1):
            piece = run[end - size:end]
            if df := frequency(piece):
                dropped, count, rarity, pieces = best[end - size]
                options.append((dropped, count + 1, rarity - math.log(df), pieces + [piece]))
        best.append(min(options, key=lambda option: option[:3]))
    return best[-1][3]


def query_words(query: str, frequency) -> tuple[list[tuple[str, ...]], list[str]]:
    """Turn a query into words, each a tuple of pieces a topic must all contain, plus the words
    the store never uses. A Han word of up to four characters must occur as written; a four-character
    one the store never writes may still match as its two halves (单日跌幅 -> 单日 + 跌幅) in one
    topic. A longer Han run is segmented into the store's own words (segment_han)."""
    words: list[tuple[str, ...]] = []
    missing: list[str] = []
    for token in QUERY_WORD_RE.findall(query.lower()):
        if not re.match(f"[{HAN}]", token):
            token = token.strip("\"'`()[]{}<>,;:!?")
            if token:
                words.append((token,))
        elif len(token) <= HAN_WORD_MAX:
            halves = (token[:2], token[2:])
            if len(token) < 2 or frequency(token):
                words.append((token,))
            elif len(token) == 4 and all(map(frequency, halves)):
                words.append(halves)
            else:
                missing.append(token)
        else:
            pieces = segment_han(token, frequency)
            words.extend((piece,) for piece in pieces)
            if not pieces:
                missing.append(token)
    return list(dict.fromkeys(words)), missing


def fallback_pieces(word: tuple[str, ...], frequency) -> tuple[str, ...]:
    """Shorter pieces that earn a topic lacking a Han word as written partial credit: its two
    halves if it is matched as halves, otherwise the store's own words inside it (被清空 -> 清空,
    磁盘空间 -> 磁盘 + 空间). Other words have none."""
    if len(word) > 1:
        return word
    if not re.fullmatch(f"[{HAN}]{{3,}}", word[0]):
        return ()
    return tuple(segment_han(word[0], frequency, len(word[0]) - 1))


def word_credit(haystack: str, word: tuple[str, ...], fallback: tuple[str, ...]) -> float:
    """1 for a word the text contains as written, else the share of its characters that the
    longest of its fallback pieces in the text covers: pieces found apart are no stronger
    evidence than the longest one, so the credit stays below 1."""
    if all(piece in haystack for piece in word):
        return 1.0
    return max((len(piece) for piece in fallback if piece in haystack), default=0) / sum(map(len, word))


def worker_summaries(selected: list[dict], brief: Path, max_bytes: int) -> int:
    with brief.open("rb") as handle:
        query = handle.read(8192).decode("utf-8", errors="ignore")
    query = query.split("\n---\n【派发约定】", 1)[0]
    # Match summaries and slugs, without letting a passing mention in a long note
    # outrank a topic whose subject is the task. Split hyphenated slugs both ways.
    subjects = [f"{item['name']} {item['name'].replace('-', ' ')} {item['description']}".lower()
                for item in selected]
    frequencies = {}

    def frequency(piece: str) -> int:
        if piece not in frequencies:
            frequencies[piece] = sum(piece in subject for subject in subjects)
        return frequencies[piece]

    words, _ = query_words(query, frequency)
    weights = {word: math.log1p(len(subjects) / count) for word in words
               if len("".join(word)) >= 2 and (count := frequency(word[0]))}
    scores = []
    for subject in subjects:
        matches = [word for word in weights if all(piece in subject for piece in word)]
        # A single lexical hit is too weak for unsolicited context. A word and
        # its substring also describe the same evidence.
        independent = [word for word in matches if not any(
            word != other and "".join(word) in "".join(other) for other in matches
        )]
        scores.append(sum(weights[word] for word in independent) if len(independent) >= 2 else 0)
    ranked = sorted(zip(scores, selected), key=lambda pair: pair[0], reverse=True)
    header = ("\n\n---\n【共享记忆摘要（仅 worker 上下文）】\n"
              "以下是待核实的背景。核实后再用，主题名和原文只留在本机任务上下文。"
              "对外报告、PR、issue 和其他公开产物只写从公开来源独立核实的事实。\n")
    blocks, rendered = [header], []
    used = len(header.encode("utf-8"))
    for score, item in ranked:
        if not score:
            break
        summary = one_line(item["description"])
        if not summary:
            continue
        block = f"- `{item['name']}` — {summary}\n"
        size = len(block.encode("utf-8"))
        if used + size <= max_bytes:
            blocks.append(block)
            rendered.append(item["name"])
            used += size
            break
    if rendered:
        sys.stdout.write("".join(blocks))
        _recall("inject-worker", rendered)
    return 0


def cmd_inject(args: argparse.Namespace) -> int:
    """Print the scoped view one audience receives.

    The audience policy lives in INJECT_AUDIENCES. A topic over the byte budget is
    skipped and named on stderr. Successful stdout stays within the byte budget.
    """
    root = memory_root()
    policy = INJECT_AUDIENCES[args.audience]
    skip = {root / name for name in index_files(root)}
    selected, stale_skipped = [], []
    for path in topic_files(root):
        if path in skip or path.name.startswith("."):
            continue
        try:
            parsed = split_frontmatter(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if not parsed:
            continue
        fields, meta, body = parsed
        if lifecycle(fields, meta) != "active":
            continue
        body = current_body(body)
        scope = meta.get("scope") or fields.get("scope")
        if scope not in policy["scopes"]:
            continue
        if policy.get("salience") and (meta.get("salience") or fields.get("salience")) != policy["salience"]:
            continue
        status = meta.get("status") or fields.get("status")
        if policy.get("status") and status != policy["status"]:
            continue
        if status in policy.get("exclude_status", ()):
            stale_skipped.append(path.stem)
            continue
        selected.append({"name": path.stem, "description": fields.get("description", ""),
                         "body": body.strip(), "updated": meta.get("updated") or fields.get("updated", ""),
                         "status": status,
                         "salience": meta.get("salience") or fields.get("salience", "normal")})
    order = {"high": 0, "normal": 1, "low": 2}
    selected.sort(key=lambda item: item["updated"], reverse=True)
    selected.sort(key=lambda item: order.get(item["salience"], 1))
    if args.brief_file is not None:
        if args.audience != "worker":
            raise SystemExit("--brief-file requires --audience worker")
        return worker_summaries(selected, args.brief_file, args.max_bytes)
    filters = [f"scope={','.join(policy['scopes'])}"]
    filters += [f"{key}={value}" for key, value in policy.items() if key != "scopes"]
    header = f"# Shared memory injection: {args.audience} ({'; '.join(filters)})"
    blocks, used, skipped, rendered = [header], len(header.encode("utf-8")) + 1, [], []
    for item in selected:
        block = f"\n\n## {item['name']}\n\n{item['description']}\n\n{item['body']}"
        size = len(block.encode("utf-8"))
        if used + size > args.max_bytes:
            skipped.append(item["name"])
            continue
        blocks.append(block)
        used += size
        rendered.append(item["name"])
    print("".join(blocks))
    if rendered:
        source = "cron-brief" if args.audience == "investment-cron" else f"inject-{args.audience}"
        _recall(source, rendered)
    if stale_skipped:
        print(f"# inject: {len(stale_skipped)} stale topic(s) excluded from {args.audience}: "
              f"{', '.join(stale_skipped)}", file=sys.stderr)
    if skipped:
        note = (f"# inject: {len(skipped)} topic(s) skipped over the {args.max_bytes}B budget: "
                f"{', '.join(skipped)}")
        print(note, file=sys.stderr)
        if not rendered:
            print(note)
    if not rendered:
        note = (f"# inject: no topic rendered for {args.audience} "
                f"({'; '.join(filters)}); refusing a silent empty view")
        print(note, file=sys.stderr)
        print(note)
        return 1
    return 0


_SEARCH_MEM_CACHE: dict[str, dict] = {}


def _search_cache_path(root: Path) -> Path | None:
    if os.environ.get("SHARED_MEMORY_NO_CACHE", "").lower() in ("1", "true", "yes"):
        return None
    base = os.environ.get("XDG_CACHE_HOME")
    cache_dir = Path(base).expanduser() / "clawock-shared-memory" if base else Path.home() / ".cache" / "clawock-shared-memory"
    digest = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:16]
    return cache_dir / f"search-v1-{digest}.json"


def _file_sig(path: Path | None) -> list:
    if path is None:
        return ["", 0, 0]
    try:
        st = path.stat()
        return [str(path), st.st_mtime_ns, st.st_size, st.st_ctime_ns, st.st_ino]
    except OSError:
        return [str(path), 0, 0]


def _scan_search_entries(root: Path, is_structured: bool) -> list[tuple[str, str, int, int, int, int]]:
    """Fast scandir listing matching topic_files(root) or root.rglob('*.md')."""
    entries: list[tuple[str, str, int, int, int, int]] = []
    if is_structured:
        topics_root = root / "topics"
        for kind in TOPIC_TYPES:
            kind_dir = topics_root / kind
            try:
                with os.scandir(kind_dir) as it:
                    for e in it:
                        if not e.name.endswith(".md") or e.is_symlink():
                            continue
                        try:
                            st = e.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        rel = f"topics/{kind}/{e.name}"
                        entries.append((rel, e.path, st.st_mtime_ns, st.st_size, st.st_ctime_ns, st.st_ino))
            except OSError:
                continue
        entries.sort(key=lambda item: item[0])
        return entries

    root_str = str(root)
    stack = [root_str]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        elif e.name.endswith(".md"):
                            st = e.stat()
                            rel = os.path.relpath(e.path, root_str)
                            entries.append((rel, e.path, st.st_mtime_ns, st.st_size, st.st_ctime_ns, st.st_ino))
                    except OSError:
                        continue
        except OSError:
            continue
    entries.sort(key=lambda item: item[0])
    return entries


def _attach_haystacks(records: list[dict]) -> None:
    for rec in records:
        if "haystack" not in rec:
            rec["haystack"] = f"{rec['text'].lower()}\0{rec['rel'].lower()}"


def _recall_cache_path(cache_path: Path | None, log_file: Path | None) -> Path | None:
    if cache_path is None or log_file is None:
        return None
    digest = hashlib.sha256(str(log_file).encode("utf-8")).hexdigest()[:16]
    return cache_path.parent / f"recall-v1-{digest}.json"


def _load_recall_rows(cache_path: Path | None) -> dict:
    if callable(load_stats_cached) and callable(recall_log_path):
        log_file = recall_log_path()
        return load_stats_cached(log_file, cache_path=_recall_cache_path(cache_path, log_file))
    if "build_stats" in globals() and "events" in globals():
        return build_stats(events())
    return {}


def _load_search_corpus(root: Path, is_structured: bool) -> tuple[list[dict], dict[str, str], dict]:
    entries = _scan_search_entries(root, is_structured)
    manifest = [[rel, *signature] for rel, _fp, *signature in entries]
    recall_sig = _file_sig(recall_log_path() if callable(recall_log_path) else None)
    redir_sig = [0, 0] if is_structured else _file_sig(root / REDIRECTS)
    cache_key = str(root.resolve())
    cache_path = _search_cache_path(root)

    # A successful search appends a recall event. Refresh ranking data incrementally
    # via the sidecar recall cache without reparsing topics or rewriting search-v1.
    def from_cache(payload: dict) -> tuple[list[dict], dict[str, str], dict]:
        if payload.get("recall_sig") != recall_sig:
            payload["recall_rows"] = _load_recall_rows(cache_path)
            payload["recall_sig"] = recall_sig
        return payload["records"], payload["moved"], payload["recall_rows"]

    mem_hit = _SEARCH_MEM_CACHE.get(cache_key)
    if (mem_hit is not None
            and mem_hit["structured"] == is_structured
            and mem_hit["manifest"] == manifest
            and mem_hit["redir_sig"] == redir_sig):
        return from_cache(mem_hit)

    if cache_path is not None:
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            if (isinstance(raw, dict)
                    and raw.get("v") == 1
                    and raw.get("structured") == is_structured
                    and raw.get("manifest") == manifest
                    and raw.get("redir_sig") == redir_sig):
                result = from_cache(raw)
                _SEARCH_MEM_CACHE[cache_key] = raw
                return result
        except (OSError, ValueError, KeyError, TypeError):
            pass

    moved = {} if is_structured else redirects(root)
    recall_rows = _load_recall_rows(cache_path)
    records: list[dict] = []
    for rel, filepath, *_ in entries:
        with open(filepath, encoding="utf-8") as fh:
            text = fh.read()
        try:
            parsed = split_frontmatter(text)
        except ValueError:
            if is_structured:
                raise
            parsed = None
        description = parsed[0].get("description", "") if parsed else ""
        meta = parsed[1] if parsed else {}
        state = None
        if parsed and is_structured:
            _collect_aliases(root, Path(filepath), parsed[0], moved)
            state = lifecycle(parsed[0], meta)
        records.append({
            "rel": rel,
            "text": text,
            "description": description,
            "meta": meta,
            "state": state,
        })

    payload = {
        "v": 1,
        "structured": is_structured,
        "manifest": manifest,
        "recall_sig": recall_sig,
        "redir_sig": redir_sig,
        "moved": moved,
        "recall_rows": recall_rows,
        "records": records,
    }
    if cache_path is not None:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = cache_path.with_name(f".{cache_path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, cache_path)
        except OSError:
            pass
    _SEARCH_MEM_CACHE[cache_key] = payload
    return records, moved, recall_rows


def cmd_search(args: argparse.Namespace) -> int:
    root = memory_root()
    is_structured = structured(root)
    records, moved, recall_rows = _load_search_corpus(root, is_structured)
    docs = []
    recent = recall_rows.get("topics", {})
    cutoff = dt.datetime.now().astimezone().date() - dt.timedelta(days=30)
    coverage = recall_rows.get("coverage", {}).get("days", 0)

    def dormant(rel: str, meta: dict[str, str]) -> bool:
        updated = meta.get("updated", "")
        if not updated:
            return False
        key = Path(rel).stem if is_structured else rel.removesuffix(".md")
        recalled = (recent.get(key) or {}).get("last_recalled") or ""
        return max(updated[:10], recalled[:10]) <= cutoff.isoformat() and (recalled or coverage >= 30)

    history = {}
    requested = args.lifecycle or ("superseded" if args.status == "superseded" else "active")
    for rec in records:
        rel = rec["rel"]
        text = rec["text"]
        description = rec["description"]
        meta = rec["meta"]
        state = rec["state"]
        if state is not None and is_structured:
            if state != requested:
                continue
            if state != "active":
                history[rel] = state
        if args.type and meta.get("type") != args.type:
            continue
        if (meta.get("status") == "superseded"
                and args.status != "superseded" and args.lifecycle != "superseded"):
            continue
        haystack = rec.get("haystack")
        if haystack is None:
            haystack = f"{text.lower()}\0{rel.lower()}"
            rec["haystack"] = haystack
        docs.append((rel, text, description, haystack, meta))

    try:
        tag_filter = parse_tags(args.tag) if args.tag else []
    except ValueError as exc:
        raise SystemExit(str(exc))
    filtered = bool(tag_filter or args.salience or args.status or args.scope or args.type or args.lifecycle)

    def tags_of(meta: dict[str, str]) -> set[str]:
        try:
            return set(parse_tags(meta.get("tags")))
        except ValueError:
            return set()

    def keep(meta: dict[str, str]) -> bool:
        return (all(tag in tags_of(meta) for tag in tag_filter)
                and (not args.salience or meta.get("salience") == args.salience)
                and (not args.status or meta.get("status") == args.status)
                and (not args.scope or meta.get("scope") == args.scope))

    if filtered:
        docs = [doc for doc in docs if keep(doc[4])]
        shown = " ".join(part for part in (
            f"tag={'+'.join(tag_filter)}" if tag_filter else "",
            f"salience={args.salience}" if args.salience else "",
            f"status={args.status}" if args.status else "",
            f"scope={args.scope}" if args.scope else "") if part)
        print(f"# filters: {shown}", file=sys.stderr)
        if not docs:
            print("# no topic matches the filters", file=sys.stderr)
            return 1

    if not args.query:
        if not filtered:
            raise SystemExit("query or a metadata filter is required")
        order = {"high": 0, "normal": 1, "low": 2}
        listed = sorted(docs, key=lambda doc: (order.get(doc[4].get("salience", "normal"), 1), doc[0]))
        for rel, _, description, _, meta in listed:
            lifecycle_marker = f" [{history[rel]}]" if rel in history else ""
            print(f"{rel}{lifecycle_marker} — {one_line(description)[:160]}")
        _recall("python-search", [rel for rel, *_ in listed])
        return 0

    frequencies: dict[str, int] = {}

    def frequency(piece: str) -> int:
        if piece not in frequencies:
            frequencies[piece] = sum(piece in doc[3] for doc in docs)
        return frequencies[piece]

    if args.exact:
        words, missing = ([(args.query.lower(),)] if args.query.strip() else []), []
    else:
        words, missing = query_words(args.query, frequency)
    if not words and not missing:
        raise SystemExit("query cannot be empty")

    # Weight each word by how rare it is (BM25's idf); a word no topic contains drops out instead
    # of failing every topic.
    def has(haystack: str, word: tuple[str, ...]) -> bool:
        return all(piece in haystack for piece in word)

    weights = {}
    for word in words:
        df = sum(has(doc[3], word) for doc in docs)
        if df:
            weights[word] = math.log(1 + (len(docs) - df + 0.5) / (df + 0.5))
        else:
            missing.append("+".join(word))
    if missing:
        print(f"# no topic contains: {' '.join(missing)}", file=sys.stderr)
    searching = " ".join("+".join(word) for word in weights)
    if searching and searching != " ".join(args.query.lower().split()):
        print(f"# searching: {searching}", file=sys.stderr)
    total = sum(weights.values())

    def share(line: str, word: tuple[str, ...]) -> float:
        return sum(piece in line for piece in word) / len(word)

    # A topic lacking a Han word as written still earns part of its weight from the shorter
    # words inside it, but only once it contains some other word as written.
    # Pass 1 computes coverage on the pre-lowercased haystack only; line splitting and
    # snippet scoring run in Pass 2 solely for topics surviving the coverage cut.
    fallbacks = {word: fallback_pieces(word, frequency) for word in weights}
    candidates = []
    for rel, text, description, haystack, meta in docs:
        present = [word for word in weights if has(haystack, word)]
        if not present:
            continue
        partial = {word: credit for word in weights if word not in present
                   if (credit := word_credit(haystack, word, fallbacks[word]))}
        coverage = (sum(weights[word] for word in present)
                    + sum(weights[word] * credit for word, credit in partial.items())) / total
        candidates.append((coverage, rel, text, description, haystack, meta, present, partial))

    def _score_candidate(cand):
        coverage, rel, text, description, haystack, meta, present, partial = cand
        lines = []
        header_end = text.find("\n---\n", 3) if text.startswith("---\n") else -1
        header_lines = text[:header_end].count("\n") + 2 if header_end >= 0 else 0
        for number, line in enumerate(text.splitlines(), 1):
            low = line.lower()
            hit = (sum(share(low, word) for word in present)
                   + sum(word_credit(low, word, fallbacks[word]) for word in partial))
            if hit:
                # Frontmatter is already shown as the description; prefer body snippets.
                lines.append((hit - (0.5 if number <= header_lines else 0), number, line))
        # A topic containing every word scores 10 per word, as a plain term count would; rarity
        # only decides how much a missing word costs.
        score = (10 * len(weights) * coverage
                 + sum(6 * has(rel.lower(), word) + 4 * has(description.lower(), word) for word in present)
                 + min(sum(hit for hit, _, _ in lines), 15)
                 - (8 if rel.startswith("archive/") or rel in history else 0)
                 - (6 if dormant(rel, meta) else 0))
        lacking = ["+".join(word) + (f"({'+'.join(p for p in fallbacks[word] if p in haystack)})"
                                     if word in partial else "")
                   for word in weights if word not in present]
        marker = (f" [missing {' '.join(lacking)}]" if len(lacking) <= len(present)
                  else f" [only {' '.join('+'.join(word) for word in present)}]") if lacking else ""
        return (score, rel, description, lines, coverage, marker)

    # Keep the topics covering most of what the best one covers.
    best = max((cand[0] for cand in candidates), default=0)
    cand_by_rel = {cand[1]: cand for cand in candidates}
    surviving = [cand for cand in candidates if cand[0] >= SEARCH_COVERAGE * best - 1e-9]
    results = [_score_candidate(cand) for cand in surviving]
    scored = {result[1]: result for result in results}
    if results and best < SEARCH_COVERAGE:
        print("# no topic contains most of the query; showing topics matching some terms", file=sys.stderr)
    elif any(result[4] < 1 - 1e-9 for result in results):
        print("# topics marked [missing ...] lack some terms; any containing every term come first", file=sys.stderr)

    # An archived full text whose name redirects to an active digest ranks just below that
    # digest, so the reader lands on the current conclusions first.
    by_rel = {result[1]: list(result) for result in results}
    descriptions = {rel: description for rel, _, description, _, _ in docs}
    for score, rel, description, lines, coverage, marker in results:
        target = moved.get(Path(rel).stem) if rel.startswith("archive/") else None
        if target and f"{target}.md" in descriptions:
            target_rel = f"{target}.md"
            own = scored.get(target_rel)
            if own is None and target_rel in cand_by_rel:
                own = _score_candidate(cand_by_rel[target_rel])
                scored[target_rel] = own
            if own is None:
                own = (score, target_rel, descriptions[target_rel], [], coverage, f" [via {rel}]")
            digest = by_rel.setdefault(target_rel, list(own))
            digest[0] = max(digest[0], score + 1)
            digest[4] = max(digest[4], coverage)
            by_rel[rel][2] = f"(full text behind {target}.md) {description}"
    # Topics containing every word come first, then partial matches.
    results = sorted(by_rel.values(), key=lambda item: (item[4] < 1 - 1e-9, -item[0], item[1]))

    shown = results[: args.limit]
    for score, rel, description, lines, _, marker in shown:
        suffix = f" — {one_line(description)[:160]}" if description else ""
        lifecycle_marker = f" [{history[rel]}]" if rel in history else ""
        print(f"{rel}{lifecycle_marker}{marker}{suffix}")
        for _, number, line in sorted(lines, key=lambda item: (-item[0], item[1]))[: args.lines]:
            print(f"  {number}: {line.strip()[:200]}")
    _recall("python-search", [rel for _, rel, *_ in shown])
    if len(results) > args.limit:
        print(f"# {len(results) - args.limit} more topics; refine the query or raise --limit", file=sys.stderr)
    return 0 if results else 1


def _format_entry(name: str, summary: str) -> str:
    # Summaries often open with their own date, e.g. "(09-14) ..."; don't stack a second one.
    if re.match(r"\((\d{4}-)?\d{2}-\d{2}[)，,]", summary):
        return f"- `{name}` — {summary}"
    return f"- `{name}` — ({dt.date.today().isoformat()}) {summary}"


def _read_body(body_file: str | None) -> tuple[dict[str, str], dict[str, str], str] | None:
    if body_file is None:
        return None
    raw = sys.stdin.read() if body_file == "-" else Path(body_file).read_text(encoding="utf-8")
    try:
        parsed = split_frontmatter(raw.strip() + "\n")
    except ValueError as exc:
        raise SystemExit(f"body frontmatter: {exc}")
    fields, meta, body = parsed or ({}, {}, raw)
    if not body.strip():
        raise SystemExit("memory body cannot be empty")
    return fields, meta, body


def path_slug(topic: str) -> str:
    return Path(topic.removesuffix(".md")).name


def cli_tags(value: list[str] | None) -> list[str] | None:
    if not value:
        return None
    try:
        return parse_tags(value)
    except ValueError as exc:
        raise SystemExit(str(exc))


def cmd_add(args: argparse.Namespace) -> int:
    root = memory_root()
    if not NEW_SLUG_RE.fullmatch(args.slug):
        raise SystemExit("new topic must use a lowercase hyphenated slug")
    if not one_line(args.summary):
        raise SystemExit("summary cannot be empty")
    if not args.slug.startswith(PREFIXES):
        raise SystemExit(f"new topic names start with one of: {', '.join(PREFIXES)}")
    path = topic_in_store(root, args.slug) if structured(root) else topic_path(root, args.slug)
    if structured(root) and not path.exists() and args.slug in redirects(root):
        raise SystemExit("new topic slug is an existing alias")
    body = _read_body(args.body_file)
    if structured(root) and args.pin:
        fields, meta, text = body or ({}, {}, None)
        body = ({**fields, "index_pin": "true"}, meta, text)
    return write_topic(root, path, args.summary, body,
                       args.type, MAIN_INDEX if args.pin else (args.index or default_index(args.slug, root)),
                       create=True, replace=args.replace, salience=getattr(args, "salience", None),
                       status=getattr(args, "status", None), tags=cli_tags(getattr(args, "tag", None)),
                       publish=getattr(args, "publish", None), scope=getattr(args, "scope", None))


def _normalize_aliases(values: list[str] | None, own_slug: str) -> list[str]:
    if not values:
        return []
    out: list[str] = []
    for raw in values:
        slug = str(raw).strip().removesuffix(".md")
        if not slug:
            continue
        if not NEW_SLUG_RE.fullmatch(slug):
            raise SystemExit(f"invalid alias slug: {slug!r}")
        if slug == own_slug:
            raise SystemExit(f"topic cannot alias itself: {slug}")
        if slug not in out:
            out.append(slug)
    return out


def _record_legacy_redirects(root: Path, pairs: list[tuple[str, str]]) -> None:
    if not pairs:
        return
    path = root / REDIRECTS
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else ["# old\tnew"]
    current = redirects(root)
    added = False
    for old, new in pairs:
        if old in current and current[old] != new:
            raise SystemExit(f"redirect already exists for {old} -> {current[old]}")
        if current.get(old) == new:
            continue
        existing_lines.append(f"{old}\t{new}")
        current[old] = new
        added = True
    if added:
        atomic_write(path, "\n".join(existing_lines).rstrip() + "\n")
        remember_write(path)


def cmd_update(args: argparse.Namespace) -> int:
    root = memory_root()
    aliases = getattr(args, "alias", None)
    if (args.summary is None and args.body_file is None and args.type is None
            and getattr(args, "scope", None) is None and getattr(args, "salience", None) is None
            and getattr(args, "status", None) is None and getattr(args, "publish", None) is None
            and not getattr(args, "tag", None) and not aliases):
        raise SystemExit("nothing to update: pass --summary, --body-file, --type, --scope, "
                         "--salience, --status, --publish, --tag and/or --alias")
    if args.summary is not None and not one_line(args.summary):
        raise SystemExit("summary cannot be empty")
    return write_topic(root, topic_path(root, args.slug), args.summary, _read_body(args.body_file),
                       args.type, default_index(path_slug(args.slug), root), create=False, replace=True,
                       salience=getattr(args, "salience", None), status=getattr(args, "status", None),
                       tags=cli_tags(getattr(args, "tag", None)), publish=getattr(args, "publish", None),
                       scope=getattr(args, "scope", None), aliases=aliases)


def write_topic(root: Path, path: Path, summary: str | None, new_body, kind: str | None,
                target: str, *, create: bool, replace: bool,
                salience: str | None = None, status: str | None = None,
                tags: list[str] | None = None, publish: str | None = None,
                scope: str | None = None, agent: str | None = None,
                aliases: list[str] | None = None) -> int:
    if target not in index_files(root):
        raise SystemExit(f"unknown index: {target}")
    guard_write_isolation()
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise SystemExit("topic must stay inside the shared memory directory")
    body_fields, body_meta, body = new_body or ({}, {}, None)

    with locked(root):
        old_fields: dict[str, str] = {}
        old_meta: dict[str, str] = {}
        old_body = None
        if path.exists():
            if not replace:
                raise SystemExit(f"topic exists; inspect it and use --replace: {path.name}")
            old_text = LEGACY_WRAPPER_RE.sub("", path.read_text(encoding="utf-8"), count=1)
            try:
                old_fields, old_meta, old_body = split_frontmatter(old_text) or ({}, {}, old_text)
            except ValueError as exc:
                if body is None or summary is None:
                    raise SystemExit(f"cannot parse {path.name}: {exc}; pass both --summary and --body-file")
        elif not create:
            raise SystemExit(f"memory topic not found: {path.name}")
        summary = one_line(summary if summary is not None else old_fields.get("description", ""))
        body = body if body is not None else old_body
        if not summary or not body or not body.strip():
            raise SystemExit("topic needs a non-empty summary and body")
        body_meta = dict(body_meta)
        for key in ("salience", "status", "tags"):
            if key in body_fields and key not in body_meta:
                body_meta[key] = body_fields[key]
        meta = {**old_meta, **body_meta}
        fields = {**old_fields, **body_fields}
        new_aliases = _normalize_aliases(aliases, path.stem)
        if new_aliases:
            if structured(root):
                current_aliases = redirects(root)
                merged_aliases = list(dict.fromkeys(topic_list(fields, "aliases") + new_aliases))
                for alias in new_aliases:
                    owner = current_aliases.get(alias)
                    if owner and owner != path.stem:
                        raise SystemExit(f"alias already belongs to {owner}: {alias}")
                    if _is_active_topic_file(topic_in_store(root, alias)):
                        raise SystemExit(f"alias shadows active topic: {alias}")
                fields["aliases"] = json.dumps(merged_aliases, ensure_ascii=False)
            else:
                for alias in new_aliases:
                    if (root / f"{alias}.md").is_file():
                        raise SystemExit(f"alias shadows active topic: {alias}")
        if structured(root):
            expected = path.parent.name
            if expected not in TOPIC_TYPES or kind and kind != expected:
                raise SystemExit("topic type must match its slug and directory")
            kind = expected
            if new_body is not None and old_body and HISTORY_MARKER in old_body and HISTORY_MARKER not in body:
                body = current_body(body) + "\n\n" + HISTORY_MARKER + old_body.split(HISTORY_MARKER, 1)[1]
        kind = kind or body_meta.get("type") or body_fields.get("type") or old_meta.get("type") or infer_type(path.stem)
        if kind not in TYPES:
            raise SystemExit(f"type must be one of {', '.join(TYPES)}")
        meta.update(type=kind, updated=dt.date.today().isoformat())
        if scope is not None:
            meta["scope"] = scope
        if not meta.get("scope"):
            raise SystemExit(f"scope is required: pass --scope {'|'.join(SCOPES)} (or a new lowercase scope)")
        if salience is not None:
            meta["salience"] = salience
        if status is not None:
            meta["status"] = status
        if tags is not None:
            meta["tags"] = ", ".join(tags)
        if publish is not None:
            meta["publish"] = publish
        # Every write carries the four fields, including a repair of an old topic.
        # Defaults are the conservative reading: normal replay priority, an
        # unverified rule, and no publication outside this machine.
        if not meta.get("salience"):
            meta["salience"] = "normal"
        if not meta.get("status"):
            meta["status"] = "hypothesis"
        if not meta.get("publish"):
            meta["publish"] = "private"
        meta["agent"] = agent or detect_agent()
        if "tags" in meta:
            try:
                meta["tags"] = ", ".join(parse_tags(meta["tags"]))
            except ValueError as exc:
                raise SystemExit(str(exc))
        problems = metadata_problems({}, meta)
        if problems:
            raise SystemExit("; ".join(problems))
        if meta["status"] == "superseded" and (
            old_meta.get("status") != "superseded" or new_body is not None
        ):
            successor = topic_in_store(root, meta["superseded_by"])
            if successor == path or successor.is_symlink() or not successor.is_file():
                raise SystemExit("superseding a topic requires a different active replacement")
            replacement = successor.read_bytes()
            parsed = split_frontmatter(replacement.decode("utf-8"))
            if (not parsed or parsed[1].get("status") != "verified"
                    or parsed[1].get("scope") != meta["scope"]
                    or hashlib.sha256(replacement).hexdigest() != meta["replacement_sha256"]):
                raise SystemExit("replacement must be verified, in the same scope, and match the reviewed digest")
        ordered = {key: meta[key] for key in
                   ("type", "updated", "scope", "salience", "status", "tags", "publish", "agent") if meta.get(key)}
        ordered.update((key, value) for key, value in meta.items() if key not in ordered)
        if structured(root) and meta["publish"] == "public":
            try:
                public_layout(fields, meta)
            except ValueError as exc:
                raise SystemExit(f"{path.name}: {exc}") from exc
        topic = render_topic(path.stem, summary, ordered, body, fields if structured(root) else None)
        if structured(root):
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(path, topic)
            remember_write(path)
            index = root / MAIN_INDEX
            generated = generate_index(root)
            if not index.exists() or index.read_text(encoding="utf-8") != generated:
                atomic_write(index, generated)
                remember_write(index)
            print(path)
            return 0

        # Update an existing single-route hook in place; grouped hooks keep their other routes.
        # A metadata-only repair must not churn every index line with a new date.
        entry = _format_entry(str(path.relative_to(root)), summary)
        route = str(path.relative_to(root))
        summary_changed = summary != one_line(old_fields.get("description", ""))
        writes: dict[str, list[str]] = {}
        routed = False
        for name in index_files(root):
            lines = (root / name).read_text(encoding="utf-8").splitlines()
            for i, line in enumerate(lines):
                refs = index_refs(line)
                if route in refs:
                    routed = True
                    if refs == [route] and summary_changed:
                        lines[i] = entry
                        writes[name] = lines
                    elif refs != [route]:
                        print(f"note: {route} is in a grouped hook in {name}; update its summary manually", file=sys.stderr)
        if not routed and not route.startswith("archive/"):
            lines = writes.get(target) or (root / target).read_text(encoding="utf-8").splitlines()
            insert_at = next((i for i, line in enumerate(lines) if line.startswith("- `")), len(lines))
            lines.insert(insert_at, entry)
            writes[target] = lines

        atomic_write(path, topic)
        remember_write(path)
        for name, lines in writes.items():
            atomic_write(root / name, "\n".join(lines).rstrip() + "\n")
            remember_write(root / name)
        if new_aliases:
            _record_legacy_redirects(root, [(alias, path.stem) for alias in new_aliases])
    print(path)
    return 0


def _merge_bodies(into_body: str, absorb_slug: str, absorb_body: str, absorb_sha: str) -> str:
    """Append non-duplicate paragraphs from absorbed body into survivor body with provenance."""
    base = current_body(into_body).strip()
    incoming = current_body(absorb_body).strip()
    incoming_no_h1 = re.sub(r"\A#\s+[^\n]*\n+", "", incoming).strip()
    marker = f"<!-- merged-from:{absorb_slug} sha256:{absorb_sha[:16]} -->"
    if not incoming_no_h1 or incoming_no_h1 in base:
        return base if marker in base else f"{base}\n\n{marker}"
    existing_norm = {re.sub(r"\s+", " ", p).strip().lower() for p in base.split("\n\n") if p.strip()}
    extras = [
        p.strip() for p in incoming_no_h1.split("\n\n")
        if p.strip() and not p.strip().startswith("<!-- ")
        and re.sub(r"\s+", " ", p).strip().lower() not in existing_norm
    ]
    if not extras:
        return base if marker in base else f"{base}\n\n{marker}"
    addition = "\n\n".join(extras)
    return f"{base}\n\n### 合并补充（来自 `{absorb_slug}`）\n\n{addition}\n\n{marker}"


def cmd_merge(args: argparse.Namespace) -> int:
    """Merge an absorbed topic into a surviving topic with alias, supersede link and receipt."""
    root = memory_root()
    if not args.dry_run:
        guard_write_isolation()
    if args.summary is not None and not one_line(args.summary):
        raise SystemExit("summary cannot be empty")
    override_body = _read_body(args.body_file) if args.body_file else None
    extra_tags = cli_tags(getattr(args, "tag", None)) or []
    reason = args.reason or f"Merged into {args.into}"

    with locked(root):
        into_path = topic_path(root, args.into)
        absorb_path = topic_path(root, args.absorb)
        if not into_path.is_file():
            raise SystemExit(f"surviving topic not found: {args.into}")
        if not absorb_path.is_file():
            raise SystemExit(f"absorbed topic not found: {args.absorb}")
        if into_path.resolve() == absorb_path.resolve():
            raise SystemExit("--into and --absorb must be distinct topics")

        into_raw = into_path.read_bytes()
        absorb_raw = absorb_path.read_bytes()
        into_before_sha = hashlib.sha256(into_raw).hexdigest()
        absorb_before_sha = hashlib.sha256(absorb_raw).hexdigest()

        into_parsed = split_frontmatter(into_raw.decode("utf-8"))
        absorb_parsed = split_frontmatter(absorb_raw.decode("utf-8"))
        if not into_parsed or not absorb_parsed:
            raise SystemExit("both topics must have valid frontmatter")
        into_fields, into_meta, into_body = into_parsed
        absorb_fields, absorb_meta, absorb_body = absorb_parsed

        if lifecycle(into_fields, into_meta) != "active":
            raise SystemExit(f"surviving topic is not active: {into_path.stem}")
        if lifecycle(absorb_fields, absorb_meta) != "active":
            raise SystemExit(f"absorbed topic is not active: {absorb_path.stem}")

        into_scope = into_meta.get("scope") or into_fields.get("scope") or ""
        absorb_scope = absorb_meta.get("scope") or absorb_fields.get("scope") or ""
        if not into_scope or into_scope != absorb_scope:
            raise SystemExit(f"refusing cross-scope merge: {into_scope!r} vs {absorb_scope!r}")

        into_pub = into_meta.get("publish") or into_fields.get("publish") or "private"
        absorb_pub = absorb_meta.get("publish") or absorb_fields.get("publish") or "private"
        if into_pub != absorb_pub:
            raise SystemExit(f"refusing cross-publish merge: {into_pub!r} vs {absorb_pub!r}")
        if into_pub == "public" and not args.allow_public:
            raise SystemExit("refusing public merge without explicit --allow-public after review/attestation")

        into_status = into_meta.get("status") or into_fields.get("status") or "hypothesis"
        promoted = False
        if into_status != "verified":
            if args.promote_verified:
                into_status = "verified"
                promoted = True
            else:
                raise SystemExit(
                    f"surviving topic {into_path.stem} has status={into_status!r}; "
                    "superseding requires a verified replacement (pass --promote-verified after review)"
                )

        body_fields, body_meta, custom_body = override_body or ({}, {}, None)
        merged_summary = one_line(args.summary if args.summary is not None else into_fields.get("description", ""))
        merged_body = (
            custom_body if custom_body is not None
            else _merge_bodies(into_body, absorb_path.stem, absorb_body, absorb_before_sha)
        )
        if structured(root) and HISTORY_MARKER in into_body and HISTORY_MARKER not in merged_body:
            merged_body = current_body(merged_body) + "\n\n" + HISTORY_MARKER + into_body.split(HISTORY_MARKER, 1)[1]

        merged_tags = parse_tags([
            *parse_tags(into_meta.get("tags")),
            *parse_tags(absorb_meta.get("tags")),
            *extra_tags,
        ])[:MAX_TAGS]

        today = dt.date.today().isoformat()
        writer = detect_agent()
        new_into_meta = {**into_meta, **body_meta}
        new_into_meta.update(
            type=into_meta.get("type") or (into_path.parent.name if structured(root) else infer_type(into_path.stem)),
            updated=today,
            scope=into_scope,
            salience=into_meta.get("salience") or "normal",
            status=into_status,
            publish=into_pub,
            agent=writer,
        )
        if merged_tags:
            new_into_meta["tags"] = ", ".join(merged_tags)
        salience_rank = {"high": 2, "normal": 1, "low": 0}
        if salience_rank.get(absorb_meta.get("salience", "normal"), 1) > salience_rank.get(new_into_meta["salience"], 1):
            new_into_meta["salience"] = absorb_meta["salience"]

        new_into_fields = {**into_fields, **body_fields}
        carried_aliases = [
            a for a in dict.fromkeys(
                topic_list(new_into_fields, "aliases")
                + [absorb_path.stem]
                + topic_list(absorb_fields, "aliases")
                + _normalize_aliases(getattr(args, "alias", None), into_path.stem)
            )
            if a != into_path.stem
        ]
        carried_merged = [
            m for m in dict.fromkeys(
                topic_list(new_into_fields, "merged_from")
                + [absorb_path.stem]
                + topic_list(absorb_fields, "merged_from")
            )
            if m != into_path.stem
        ]
        if structured(root):
            current_aliases = redirects(root)
            for alias in carried_aliases:
                owner = current_aliases.get(alias)
                if owner and owner not in (into_path.stem, absorb_path.stem):
                    raise SystemExit(f"alias already belongs to {owner}: {alias}")
                if alias != absorb_path.stem and _is_active_topic_file(topic_in_store(root, alias)):
                    raise SystemExit(f"alias shadows active topic: {alias}")
            new_into_fields["aliases"] = json.dumps(carried_aliases, ensure_ascii=False)
            new_into_fields["merged_from"] = json.dumps(carried_merged, ensure_ascii=False)

        ordered_into_meta = {
            key: new_into_meta[key]
            for key in ("type", "updated", "scope", "salience", "status", "tags", "publish", "agent")
            if new_into_meta.get(key)
        }
        ordered_into_meta.update((k, v) for k, v in new_into_meta.items() if k not in ordered_into_meta)
        into_rendered = render_topic(
            into_path.stem, merged_summary, ordered_into_meta, merged_body,
            new_into_fields if structured(root) else None,
        )
        into_after_sha = hashlib.sha256(into_rendered.encode("utf-8")).hexdigest()

        new_absorb_meta = dict(absorb_meta)
        new_absorb_meta.update(
            updated=today,
            status="superseded",
            superseded_by=into_path.stem,
            replacement_sha256=into_after_sha,
            agent=writer,
        )
        new_absorb_fields = dict(absorb_fields)
        new_absorb_fields.pop("aliases", None)
        new_absorb_fields.update(
            status="superseded",
            superseded_by=into_path.stem,
            archived_at=today,
            reason=reason,
        )
        ordered_absorb_meta = {
            key: new_absorb_meta[key]
            for key in ("type", "updated", "scope", "salience", "status", "tags", "publish", "agent",
                        "superseded_by", "replacement_sha256")
            if new_absorb_meta.get(key)
        }
        ordered_absorb_meta.update((k, v) for k, v in new_absorb_meta.items() if k not in ordered_absorb_meta)
        absorb_rendered = render_topic(
            absorb_path.stem,
            one_line(absorb_fields.get("description", "") or absorb_path.stem),
            ordered_absorb_meta,
            absorb_body,
            new_absorb_fields if structured(root) else None,
        )
        absorb_after_sha = hashlib.sha256(absorb_rendered.encode("utf-8")).hexdigest()

        receipt = {
            "op": "merge",
            "dry_run": bool(args.dry_run),
            "into": into_path.stem,
            "absorb": absorb_path.stem,
            "scope": into_scope,
            "publish": into_pub,
            "promoted_verified": promoted,
            "aliases": carried_aliases,
            "reason": reason,
            "agent": writer,
            "before_sha256": {
                into_path.stem: into_before_sha,
                absorb_path.stem: absorb_before_sha,
            },
            "after_sha256": {
                into_path.stem: into_after_sha,
                absorb_path.stem: absorb_after_sha,
            },
            "backup_paths": {},
        }

        if not args.dry_run:
            if args.backup_dir:
                bdir = Path(args.backup_dir).expanduser()
                bdir.mkdir(parents=True, exist_ok=True, mode=0o700)
                for slug_name, raw_bytes in ((into_path.stem, into_raw), (absorb_path.stem, absorb_raw)):
                    bpath = bdir / f"{slug_name}.{hashlib.sha256(raw_bytes).hexdigest()[:12]}.bak.md"
                    bpath.write_bytes(raw_bytes)
                    os.chmod(bpath, 0o600)
                    receipt["backup_paths"][slug_name] = str(bpath)

            atomic_write(into_path, into_rendered)
            remember_write(into_path)
            atomic_write(absorb_path, absorb_rendered)
            remember_write(absorb_path)
            if structured(root):
                index = root / MAIN_INDEX
                generated = generate_index(root)
                if not index.exists() or index.read_text(encoding="utf-8") != generated:
                    atomic_write(index, generated)
                    remember_write(index)
            else:
                _record_legacy_redirects(root, [(a, into_path.stem) for a in carried_aliases])
                # Move superseded file to archive/ in legacy store so active index stays clean.
                (root / "archive").mkdir(exist_ok=True)
                archived_dst = root / "archive" / absorb_path.name
                if not archived_dst.exists():
                    os.replace(absorb_path, archived_dst)
                    WRITE_RECEIPTS.pop(str(absorb_path.relative_to(root)), None)
                    remember_write(archived_dst)
                    route = absorb_path.name
                    for idx_name in index_files(root):
                        idx_path = root / idx_name
                        lines = idx_path.read_text(encoding="utf-8").splitlines()
                        kept = [line for line in lines if index_refs(line) != [route]]
                        if kept != lines:
                            atomic_write(idx_path, "\n".join(kept).rstrip() + "\n")
                            remember_write(idx_path)

    if args.json:
        print(json.dumps(receipt, ensure_ascii=False, indent=2))
    else:
        verb = "WOULD merge" if args.dry_run else "merged"
        print(f"{verb} {absorb_path.stem} -> {into_path.stem} (aliases={','.join(carried_aliases)})")
    return 0


def _forget_link_patterns(root: Path, names: set[str], surviving_aliases: set[str]) -> tuple[re.Pattern | None, re.Pattern]:
    """Build compiled patterns matching links that would dangle after deletion."""
    # A consolidation may already have assigned the retired slug to a survivor.
    # A wiki link can still resolve through that alias, while a file link cannot.
    wiki = names - surviving_aliases
    wiki_pattern = "|".join(re.escape(name) for name in sorted(wiki))
    filenames = "|".join(re.escape(name) + r"\.md" for name in sorted(names))
    file_pattern = rf"(?:(?:\.{{1,2}}/|topics/[a-z]+/|archive/)*)(?:{filenames})"
    code_pattern = rf"(?:\.{{1,2}}/|topics/[a-z]+/)*(?:{filenames})"
    # Structured read accepts legacy archive/foo.md as an alias, even though archive/ is gone.
    archive_refs = "|".join(re.escape(name) + r"\.md" for name in sorted(wiki if structured(root) else names))
    code_refs = rf"`{code_pattern}`"
    if archive_refs:
        code_refs += rf"|`archive/(?:{archive_refs})`"
    links = re.compile(rf"{code_refs}|\]\({file_pattern}(?:#[^)]*)?\)")
    wiki_links = re.compile(rf"\[\[(?:{wiki_pattern})(?:\.md)?(?:[|#][^\]\n]*)?\]\]") if wiki else None
    return wiki_links, links


def _forget_references(root: Path, path: Path, owned_aliases: list[str],
                       transferred: set[str]) -> tuple[list[str], re.Pattern | None, re.Pattern]:
    """Find links and redirects that would lose their destination."""
    slug = path.stem
    names = {slug, *owned_aliases}
    surviving_aliases = transferred.copy()
    references = []
    refs = []
    for other in topic_files(root, legacy_archive=True):
        if other == path:
            continue
        text = other.read_text(encoding="utf-8")
        if structured(root):
            fields, meta, _ = split_frontmatter(text) or ({}, {}, text)
            surviving_aliases.update(topic_list(fields, "aliases"))
            for key in ("superseded_by", "redirect_to"):
                target = (fields.get(key) or meta.get(key) or "").removesuffix(".md")
                if target in names:
                    refs.append(f"{other.relative_to(root)}: {key} -> {target}")
        references.append((other, text))
    wiki_links, links = _forget_link_patterns(root, names, surviving_aliases)
    for other, text in references:
        if (wiki_links and wiki_links.search(text)) or links.search(text):
            refs.append(f"{other.relative_to(root)}: link to {slug}")
    for name in (ROUTES, REDIRECTS):
        table = root / name
        if table.is_file():
            for line in table.read_text(encoding="utf-8").splitlines():
                if line.strip() and not line.startswith("#") and any(
                        field.strip().removesuffix(".md") in names for field in line.split("\t")):
                    refs.append(f"{name}: {line.strip()[:100]}")
    return refs, wiki_links, links


def _forget_successor_edit(root: Path, path: Path, successor: str, owned_aliases: list[str],
                           *, expected_publish: str = "private") -> dict[Path, str]:
    """Keep superseded recall routes on their active same-visibility successor."""
    if not NEW_SLUG_RE.fullmatch(successor):
        return {}
    replacement = topic_in_store(root, successor)
    if (replacement == path or not replacement.is_file() or replacement.is_symlink()
            or replacement.resolve() != root.resolve() / replacement.relative_to(root)):
        return {}
    original = replacement.read_bytes().decode("utf-8")
    fields, meta, _ = split_frontmatter(original) or ({}, {}, "")
    visibility = {value for value in (fields.get("publish"), meta.get("publish")) if value is not None}
    if visibility != {expected_publish} or lifecycle(fields, meta) != "active":
        return {}
    aliases = topic_list(fields, "aliases")
    candidates = [name for name in (path.stem, *owned_aliases) if name != successor and name not in aliases]
    if not candidates:
        return {}
    routes = redirects(root)
    retained = [name for name in candidates if routes.get(name) in (path.stem, successor)]
    if not retained:
        return {}
    header, body = original[4:].split("\n---\n", 1)
    alias_line = "aliases: " + json.dumps(list(dict.fromkeys([*aliases, *retained])), ensure_ascii=False)
    header, replaced = re.subn(r"(?m)^aliases:.*$", lambda _: alias_line, header)
    if not replaced:
        header += "\n" + alias_line
    return {replacement: "---\n" + header + "\n---\n" + body}


def _forget_public_order_edits(root: Path, path: Path, deleted_order: int,
                               edits: dict[Path, str]) -> dict[Path, str]:
    """Shift public projection orders above a deleted public topic down by one."""
    updated = dict(edits)
    for other in topic_files(root):
        if other == path or other.name == MAIN_INDEX:
            continue
        original = updated.get(other)
        if original is None:
            try:
                original = other.read_bytes().decode("utf-8")
            except OSError:
                continue
        try:
            parsed = split_frontmatter(original)
        except ValueError:
            continue
        if not parsed:
            continue
        fields, meta, _ = parsed
        visibility = {value for value in (fields.get("publish"), meta.get("publish")) if value is not None}
        if "public" not in visibility:
            continue
        raw_order = (meta.get("order") or fields.get("order") or "").strip()
        if not raw_order.isdigit() or int(raw_order) <= deleted_order:
            continue
        rel = other.relative_to(root).as_posix()
        if other.is_symlink() or other.resolve() != root.resolve() / rel:
            raise SystemExit(f"refusing to edit a linked public topic: {rel}")
        header, body = original[4:].split("\n---\n", 1)
        new_order = int(raw_order) - 1
        pattern = (r"(?m)^([ \t]+order:[ \t]*)['\"]?\d+['\"]?([ \t]*)$"
                   if "order" in meta else r"(?m)^(order:[ \t]*)['\"]?\d+['\"]?([ \t]*)$")
        new_header, replaced = re.subn(pattern, rf"\g<1>{new_order}\g<2>", header, count=1)
        if replaced != 1:
            raise SystemExit(f"cannot compact public order for {rel}")
        updated[other] = "---\n" + new_header + "\n---\n" + body
    return updated


def forget_plan(root: Path, topic: str, *, allow_public: bool = False) -> tuple[Path, dict[Path, str], list[str]]:
    """Resolve a real topic and prepare its singleton index/order edits, under the store lock."""
    path = topic_path(root, topic)
    name = topic.removesuffix(".md")
    rel = path.relative_to(root).as_posix()
    allowed = (path.parent.parent == root / "topics" and path.parent.name in TOPIC_TYPES
               if structured(root) else path.parent == root)
    if (not allowed or not path.is_file() or path.is_symlink() or path.resolve() != root.resolve() / rel
            or path.name == MAIN_INDEX or name not in (path.stem, rel.removesuffix(".md"))):
        raise SystemExit(f"only an existing topic can be forgotten (use its exact slug or path): {topic}")
    fields, meta, _ = split_frontmatter(path.read_text(encoding="utf-8")) or ({}, {}, "")
    visibility = {value for value in (fields.get("publish"), meta.get("publish")) if value is not None}
    state = lifecycle(fields, meta)
    if fields.get("status", "active") not in {"active", "superseded", "historical"}:
        raise SystemExit(f"unknown topic lifecycle: {rel}")
    is_public = visibility == {"public"}
    if is_public:
        if not allow_public:
            raise SystemExit(f"only a private topic can be forgotten: {rel}")
        if state not in {"superseded", "historical"}:
            raise SystemExit(f"active public topics cannot be forgotten; supersede or archive first: {rel}")
    elif visibility != {"private"}:
        raise SystemExit(f"only a private topic can be forgotten: {rel}")
    owned_aliases = topic_list(fields, "aliases")
    successor = (fields.get("superseded_by") or meta.get("superseded_by") or "").removesuffix(".md")
    expected_publish = "public" if is_public else "private"
    edits = (_forget_successor_edit(root, path, successor, owned_aliases, expected_publish=expected_publish)
             if structured(root) and state == "superseded" else {})
    if is_public:
        raw_order = (meta.get("order") or fields.get("order") or "").strip()
        if raw_order.isdigit() and int(raw_order) >= 1:
            edits = _forget_public_order_edits(root, path, int(raw_order), edits)
    transferred = {alias for content in edits.values()
                   for alias in topic_list((split_frontmatter(content) or ({}, {}, ""))[0], "aliases")}
    refs, wiki_links, links = _forget_references(root, path, owned_aliases, transferred)
    for index in index_files(root):
        index_path = root / index
        original = index_path.read_bytes().decode("utf-8")
        kept = []
        for line in original.splitlines(keepends=True):
            routes = index_refs(line)
            if rel not in routes and path.name not in routes:
                kept.append(line)
                if (wiki_links and wiki_links.search(line)) or links.search(line):
                    refs.append(f"{index}: link to {path.stem}")
            elif len(routes) > 1:
                refs.append(f"{index}: grouped hook {line.strip()[:100]}")
        updated = "".join(kept)
        if updated != original:
            if index_path.resolve() != root.resolve() / index:
                raise SystemExit(f"refusing to edit a linked index: {index}")
            edits[index_path] = updated
    return path, edits, refs


def cmd_forget(args: argparse.Namespace) -> int:
    """Send an explicitly confirmed deletion through the history owner."""
    root = memory_root()
    memctl = Path(os.environ.get("SHARED_MEMORY_MEMCTL") or Path(__file__).with_name("memctl"))
    if not memctl.is_file():
        raise SystemExit(f"memctl not found next to memory.py ({memctl}); refusing without history")
    argv = [sys.executable, str(memctl), "forget-topic", args.slug, "--reason", args.reason]
    if args.confirm:
        argv.append("--confirm")
    if args.retire_sha256 is not None or args.retire_head is not None:
        if not args.retire_sha256 or not args.retire_head:
            raise SystemExit("retention needs both hash and history HEAD")
        argv.extend(["--retire-sha256", args.retire_sha256, "--retire-head", args.retire_head])
    if getattr(args, "allow_public", False):
        argv.append("--allow-public")
    return subprocess.run(argv, env={**os.environ, "SHARED_MEMORY_DIR": str(root)}).returncode


def cmd_archive(args: argparse.Namespace) -> int:
    """Move active topics into archive/ (never delete), mark historical, and optionally redirect."""
    root = memory_root()
    if not args.dry_run:
        guard_write_isolation()
    redirect_slug = (getattr(args, "redirect", None) or "").strip().removesuffix(".md") or None
    with locked(root):
        if structured(root):
            paths = [topic_path(root, slug) for slug in args.slugs]
            if len(set(paths)) != len(paths) or any(not path.is_file() or path == root / MAIN_INDEX for path in paths):
                raise SystemExit("all archive arguments must be distinct existing topics")
            redirect_path: Path | None = None
            if redirect_slug:
                redirect_path = topic_path(root, redirect_slug)
                if not redirect_path.is_file() or redirect_path in paths:
                    raise SystemExit(f"redirect target must be a distinct active topic: {redirect_slug}")
                rparsed = split_frontmatter(redirect_path.read_text(encoding="utf-8"))
                if not rparsed or lifecycle(rparsed[0], rparsed[1]) != "active":
                    raise SystemExit(f"redirect target is not active: {redirect_slug}")
                redirect_slug = redirect_path.stem
            archived_aliases: list[str] = []
            for path in paths:
                text = path.read_text(encoding="utf-8")
                parsed = split_frontmatter(text)
                if not parsed:
                    raise SystemExit(f"cannot archive topic without frontmatter: {path.name}")
                fields, meta, body = parsed
                if lifecycle(fields, meta) != "active":
                    continue
                suffix = f" (redirect -> {redirect_slug})" if redirect_slug else ""
                print(f"{path.relative_to(root)} -> historical{suffix}")
                if not args.dry_run:
                    carried = topic_list(fields, "aliases")
                    new_fields = dict(fields)
                    new_fields.pop("aliases", None)
                    new_fields["status"] = "historical"
                    new_fields["archived_at"] = dt.date.today().isoformat()
                    new_fields["reason"] = getattr(args, "reason", None) or "Archived by operator"
                    if redirect_slug:
                        new_fields["redirect_to"] = redirect_slug
                        archived_aliases.extend([path.stem, *carried])
                    rendered = render_topic(
                        path.stem,
                        one_line(fields.get("description", "") or path.stem),
                        meta,
                        body,
                        new_fields,
                    )
                    atomic_write(path, rendered)
                    remember_write(path)
            if not args.dry_run and redirect_path is not None and archived_aliases:
                rfields, rmeta, rbody = split_frontmatter(redirect_path.read_text(encoding="utf-8")) or ({}, {}, "")
                merged_aliases = [
                    a for a in dict.fromkeys(topic_list(rfields, "aliases") + archived_aliases)
                    if a != redirect_path.stem
                ]
                new_rfields = dict(rfields)
                new_rfields["aliases"] = json.dumps(merged_aliases, ensure_ascii=False)
                new_rmeta = dict(rmeta)
                new_rmeta["updated"] = dt.date.today().isoformat()
                new_rmeta["agent"] = detect_agent()
                rendered_target = render_topic(
                    redirect_path.stem,
                    one_line(rfields.get("description", "") or redirect_path.stem),
                    new_rmeta,
                    rbody,
                    new_rfields,
                )
                atomic_write(redirect_path, rendered_target)
                remember_write(redirect_path)
            if not args.dry_run:
                index = root / MAIN_INDEX
                atomic_write(index, generate_index(root))
                remember_write(index)
            return 0
        plan = []
        for slug in args.slugs:
            src = topic_path(root, slug)
            if src.parent != root:
                raise SystemExit(f"only active top-level topics can be archived: {slug}")
            dst = root / "archive" / src.name
            if not src.is_file():
                raise SystemExit(f"memory topic not found: {src.name}")
            if dst.exists():
                raise SystemExit(f"archive target already exists: archive/{src.name}")
            plan.append((src, dst))
        if redirect_slug:
            rtarget = root / f"{redirect_slug}.md"
            if not rtarget.is_file() or any(src == rtarget for src, _ in plan):
                raise SystemExit(f"redirect target must be a distinct active topic: {redirect_slug}")
        names = {src.name for src, _ in plan}
        writes: dict[str, list[str]] = {}
        for index_name in index_files(root):
            lines = (root / index_name).read_text(encoding="utf-8").splitlines()
            kept: list[str] = []
            for line in lines:
                refs = index_refs(line)
                if refs and set(refs) <= names and args.drop_hooks:
                    print(f"drop hook from {index_name}: {line[:100]}")
                    continue
                if names & set(refs):
                    line = re.sub(r"`([a-zA-Z0-9][a-zA-Z0-9_.-]*\.md)`",
                                  lambda m: f"`archive/{m[1]}`" if m[1] in names else m[0], line)
                    line = re.sub(r"\]\(([a-zA-Z0-9][a-zA-Z0-9_.-]*\.md)\)",
                                  lambda m: f"](archive/{m[1]})" if m[1] in names else m[0], line)
                kept.append(line)
            if kept != lines:
                writes[index_name] = kept
        mentions = {name: [str(p.relative_to(root)) for p in topics(root)
                           if p.name not in names and name in p.read_text(encoding="utf-8")]
                    for name in names}
        for src, dst in plan:
            suffix = f"; redirect -> {redirect_slug}" if redirect_slug else ""
            print(f"{'WOULD archive' if args.dry_run else 'archive'} {src.name} -> archive/{src.name}"
                  f" ({len(mentions[src.name])} topic bodies mention it; `read` falls back to archive/{suffix})")
        if args.dry_run:
            return 0
        (root / "archive").mkdir(exist_ok=True)
        for src, dst in plan:
            os.replace(src, dst)
            remember_write(dst)
        for index_name, lines in writes.items():
            idx_path = root / index_name
            atomic_write(idx_path, "\n".join(lines).rstrip() + "\n")
            remember_write(idx_path)
        if redirect_slug:
            _record_legacy_redirects(root, [(src.stem, redirect_slug) for src, _ in plan])
    return 0


def normalize_text(slug: str, text: str, hook: str | None) -> tuple[str, list[str]]:
    changes: list[str] = []
    updated = None
    wrapper = LEGACY_WRAPPER_RE.match(text)
    if wrapper:
        updated, text = wrapper[1], text[wrapper.end():]
        changes.append("strip legacy add header")
    parsed = split_frontmatter(text)
    if parsed is None:
        fields, meta, body = {}, {}, text
        changes.append("add frontmatter")
    else:
        fields, meta, body = parsed
    meta = dict(meta)
    for key, value in fields.items():
        if key not in ("name", "description") and key not in meta:
            meta[key] = value
            changes.append(f"move {key} into metadata")
    kind = meta.get("type")
    if kind not in TYPES:
        meta["type"] = "project" if kind == "decision" else infer_type(slug)
        if parsed is not None:
            changes.append(f"type {kind or '(none)'} -> {meta['type']}")
    if updated and not meta.get("updated"):
        meta["updated"] = updated
    old_name = fields.get("name", "")
    if parsed is not None and old_name != slug:
        changes.append("name -> slug")
        if old_name and not re.search(r"^# ", body, re.M):
            body = f"# {old_name}\n\n{body.lstrip()}"
    description = fields.get("description", "").strip()
    if not description:
        heading = re.search(r"^# (.+)$", body, re.M)
        description = hook or (heading[1] if heading else slug)
        if parsed is not None:
            changes.append("fill description")
    new_text = render_topic(slug, one_line(description), meta, body, fields)
    if new_text != text and not changes:
        changes.append("reformat frontmatter")
    return new_text, changes


def cmd_normalize(args: argparse.Namespace) -> int:
    root = memory_root()
    if args.apply:
        guard_write_isolation()
    hooks = index_hooks(root)
    changed = skipped = 0
    with locked(root):
        for path in topics(root):
            rel = str(path.relative_to(root))
            text = path.read_text(encoding="utf-8")
            try:
                new_text, changes = normalize_text(path.stem, text, one_line(hooks[rel]) if rel in hooks else None)
            except ValueError as exc:
                print(f"SKIP {rel}: {exc}", file=sys.stderr)
                skipped += 1
                continue
            mode_fix = stat.S_IMODE(path.stat().st_mode) != 0o644
            if new_text == text and not mode_fix:
                continue
            changed += 1
            print(f"{'FIX ' if args.apply else 'WOULD'} {rel}: {', '.join(changes + (['chmod 644'] if mode_fix else [])) or 'reformat'}")
            if args.apply:
                if new_text != text:
                    atomic_write(path, new_text)
                else:
                    os.chmod(path, 0o644)
    verb = "normalized" if args.apply else "would normalize (dry run; pass --apply)"
    print(f"{verb} {changed} topics; skipped {skipped}")
    return 1 if skipped else 0


def cmd_doctor(args: argparse.Namespace) -> int:
    root = memory_root()
    if not (root / MAIN_INDEX).is_file():
        print(f"ERROR missing {MAIN_INDEX}", file=sys.stderr)
        return 1

    errors: list[str] = []
    warnings: dict[str, list[str]] = {}

    def warn(kind: str, item: str) -> None:
        warnings.setdefault(kind, []).append(item)

    if structured(root):
        paths = topic_files(root)
        slugs = {path.stem for path in paths}
        try:
            aliases = redirects(root)
        except ValueError as exc:
            errors.append(str(exc))
            aliases = {}
        stray = [path for path in root.glob("*.md") if path.name != MAIN_INDEX]
        if stray or (root / "archive").exists() or (root / "indexes").exists():
            errors.append("legacy topics or indexes coexist with topics/")
        if len(slugs) != len(paths):
            errors.append("duplicate topic slugs")
        for path in paths:
            fields, meta, body = split_frontmatter(path.read_text(encoding="utf-8")) or ({}, {}, "")
            if (fields.get("name") != path.stem or meta.get("type") != path.parent.name
                    or not path.stem.startswith(path.parent.name + "-") or not body.strip()):
                errors.append(f"invalid topic: {path.relative_to(root)}")
            if fields.get("status", "active") not in {"active", "historical", "superseded"}:
                errors.append(f"invalid lifecycle: {path.name}")
            successor = fields.get("superseded_by")
            if fields.get("status") == "superseded" and (successor == path.stem or successor not in slugs):
                errors.append(f"invalid successor: {path.name}")
            redirect_to = fields.get("redirect_to")
            if redirect_to and (redirect_to == path.stem or redirect_to not in slugs):
                errors.append(f"invalid redirect_to: {path.name}")
            if lifecycle(fields, meta) == "active" and missing_metadata(fields, meta):
                errors.append(f"missing writer metadata: {path.name}")
        if (root / MAIN_INDEX).read_text(encoding="utf-8") != generate_index(root):
            errors.append("generated MEMORY.md is stale")
        for error in errors:
            print(f"ERROR {error}", file=sys.stderr)
        print(f"{'FAIL' if errors else 'OK'} {len(paths)} topics, {len(aliases)} aliases")
        return 1 if errors else 0

    listed: set[str] = set()
    routed_in: dict[str, list[str]] = {}
    indexes: set[str] = set()
    pending = [MAIN_INDEX]
    while pending:
        index_name = pending.pop()
        if index_name in indexes:
            continue
        indexes.add(index_name)
        index_text = (root / index_name).read_text(encoding="utf-8")
        budget = MAIN_INDEX_BUDGET if index_name == MAIN_INDEX else SUB_INDEX_BUDGET
        size = len(index_text.encode("utf-8"))
        if size > budget:
            warn("index over budget", f"{index_name} {size}B > {budget}B")
        seen: set[str] = set()
        for name in index_refs(index_text):
            if name in seen:
                errors.append(f"duplicate index entry in {index_name}: {name}")
            seen.add(name)
            listed.add(name)
            routed_in.setdefault(name, []).append(index_name)
            path = root / name
            if not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
                errors.append(f"indexed topic missing or outside store: {name}")
            elif path.name.startswith("MEMORY"):
                pending.append(name)
    # One route per topic: a second hook in another index drifts out of date on its own.
    for name, where in sorted(routed_in.items()):
        if len(where) > 1 and not name.startswith("indexes/"):
            warn("topic routed from several indexes", f"{name} ({', '.join(sorted(where))})")
    all_topics = {str(p.relative_to(root)) for p in root.rglob("*.md")} - indexes
    # archive/ is search-only: routes into it are allowed but not required.
    for name in sorted(all_topics - listed):
        if not name.startswith("archive/"):
            errors.append(f"topic not indexed: {name}")

    for name in sorted(all_topics):
        path = root / name
        text = path.read_text(encoding="utf-8")
        if LEGACY_WRAPPER_RE.match(text):
            warn("legacy add header", name)
        try:
            parsed = split_frontmatter(LEGACY_WRAPPER_RE.sub("", text, count=1))
        except ValueError as exc:
            warn("unparseable frontmatter", f"{name} ({exc})")
            parsed = None
        else:
            if parsed is None:
                warn("missing frontmatter", name)
        if parsed:
            fields, meta, _ = parsed
            if fields.get("name") != path.stem:
                warn("name differs from filename", name)
            if not fields.get("description"):
                warn("missing description", name)
            if meta.get("type") not in TYPES:
                warn("missing or invalid metadata.type", name)
            missing = missing_metadata(fields, meta)
            if missing and not name.startswith("archive/"):
                errors.append(f"{name}: missing required metadata: {', '.join(missing)}")
            scope = meta.get("scope") or fields.get("scope")
            if scope and scope not in SCOPES and not name.startswith("archive/"):
                warn("unknown memory scope", f"{name}: {scope}")
            for problem in metadata_problems(fields, meta):
                warn("invalid memory metadata", f"{name}: {problem}")
        size = len(text.encode("utf-8"))
        if size > TOPIC_BUDGET and not name.startswith("archive/"):
            warn("topic over size budget", f"{name} {size // 1000}KB")
        if stat.S_IMODE(path.stat().st_mode) != 0o644:
            warn("permission not 644", name)

    # Links between topics: [[slug]] and `slug.md` must resolve to an active topic, an archived
    # file or a redirect; a rename that left old links behind shows up here.
    moved = redirects(root)
    active = {str(p.relative_to(root))[:-3] for p in root.glob("*.md")}
    archived = {p.stem for p in (root / "archive").glob("*.md")}
    for old, new in sorted(moved.items()):
        if new not in active:
            errors.append(f"redirect target missing: {old} -> {new}")
        if old in active:
            warn("redirected name is still an active topic", old)
    for name in sorted([MAIN_INDEX, *indexes, *(n for n in all_topics if not n.startswith("archive/"))]):
        text = (root / name).read_text(encoding="utf-8")
        wiki = set(re.findall(r"\[\[([^\]]+)\]\]", text))
        for link in [*wiki, *re.findall(r"`((?:archive/|indexes/)?[a-z0-9][\w.-]*)\.md`", text)]:
            slug = link.removesuffix(".md")
            if slug.startswith("archive/"):
                ok = slug[8:] in archived
            elif slug.startswith("indexes/"):
                ok = (root / f"{slug}.md").is_file()
            else:
                ok = slug in active or slug in archived or slug in moved or slug in {"MEMORY", "AGENTS", "CLAUDE", "SKILL", "README"}
            memoryish = link in wiki or slug.startswith(PREFIXES + ("archive/", "indexes/"))
            if not ok and memoryish:
                warn("dead topic link", f"{name}: {link}")
    for name in sorted(n for n in all_topics if not n.startswith("archive/")):
        if not Path(name).stem.startswith(PREFIXES):
            warn("topic name without a type prefix", name)

    for error in errors:
        print(f"ERROR {error}", file=sys.stderr)
    for kind, items in warnings.items():
        shown = items if args.verbose else items[:5]
        more = "" if len(shown) == len(items) else f" (+{len(items) - len(shown)} more, --verbose)"
        print(f"WARN {kind}: {len(items)}{more}", file=sys.stderr)
        for item in shown:
            print(f"  {item}", file=sys.stderr)
    status = "OK" if not errors else "FAIL"
    total = sum(len(items) for items in warnings.values())
    print(f"{status} {len(all_topics)} topics, {len(indexes)} indexes, {len(listed)} distinct routes, {total} warnings")
    return 1 if errors or (args.strict and warnings) else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    index = sub.add_parser("index", help="print the compact memory index")
    index.add_argument("--lines", type=int, default=200)
    index.set_defaults(func=cmd_index)

    read = sub.add_parser("read", help="read one topic")
    read.add_argument("topic")
    read.add_argument("--raw", action="store_true", help="read a superseded/archived stub directly without following redirects")
    read.set_defaults(func=cmd_read)

    inject = sub.add_parser("inject", help="print the scoped view a direct chat, worker or investment cron receives")
    inject.add_argument("--audience", choices=tuple(INJECT_AUDIENCES), required=True)
    inject.add_argument("--max-bytes", type=int, default=12_000, help="UTF-8 byte limit for successful stdout; skipped topics are listed on stderr")
    inject.add_argument("--brief-file", type=Path, help="match a worker summary against a task brief")
    inject.set_defaults(func=cmd_inject)

    search = sub.add_parser("search", help="rank topics by the query words they contain, rarer words weighing more (archives included, ranked lower)")
    search.add_argument("query", nargs="?", help="query; omit it to list topics selected by --tag/--salience/--status")
    search.add_argument("--exact", action="store_true", help="match the query as one literal phrase")
    search.add_argument("--tag", action="append", metavar="TAG", help="only topics carrying every tag (repeatable)")
    search.add_argument("--salience", choices=SALIENCE, help="only topics written with this salience")
    search.add_argument("--status", choices=STATUSES, help="only topics written with this review status")
    search.add_argument("--type", choices=TYPES, help="memory topic type")
    search.add_argument("--lifecycle", choices=("active", "historical", "superseded"))
    search.add_argument("--scope", metavar="SCOPE", help="only topics written with this memory domain")
    search.add_argument("--limit", type=int, default=10, help="topics to show")
    search.add_argument("--lines", type=int, default=3, help="matching lines per topic")
    search.set_defaults(func=cmd_search)

    add = sub.add_parser("add", help="create or replace a topic and route it from an index")
    add.add_argument("slug")
    add.add_argument("--summary", required=True, help="one-line hook; becomes description and index text")
    add.add_argument("--body-file", required=True, help="Markdown file or - for stdin")
    add.add_argument("--type", choices=TYPES)
    add.add_argument("--scope", metavar="SCOPE", help=f"memory domain; required (known: {', '.join(SCOPES)})")
    add.add_argument("--salience", choices=SALIENCE, help="write-time replay priority (default: normal)")
    add.add_argument("--status", choices=STATUSES, help="epistemic state of the note (default: hypothesis)")
    add.add_argument("--publish", choices=PUBLISH, help="public reaches the repo projection; default private")
    add.add_argument("--tag", action="append", metavar="TAG", help="facet to write with the note (repeatable)")
    add.add_argument("--index", help="index for new routes (default: the area index for the slug's prefix)")
    add.add_argument("--pin", action="store_true", help=f"route a new topic from {MAIN_INDEX} (durable conventions only)")
    add.add_argument("--replace", action="store_true")
    add.set_defaults(func=cmd_add)

    update = sub.add_parser("update", help="change an existing topic's summary, body, metadata and/or aliases")
    update.add_argument("slug")
    update.add_argument("--summary")
    update.add_argument("--body-file", help="Markdown file or - for stdin")
    update.add_argument("--type", choices=TYPES)
    update.add_argument("--scope", metavar="SCOPE")
    update.add_argument("--salience", choices=SALIENCE)
    update.add_argument("--status", choices=STATUSES)
    update.add_argument("--publish", choices=PUBLISH)
    update.add_argument("--tag", action="append", metavar="TAG", help="replace the topic's tags (repeatable)")
    update.add_argument("--alias", action="append", metavar="SLUG", help="add old slug alias(es) redirecting to this topic (repeatable)")
    update.set_defaults(func=cmd_update)

    merge = sub.add_parser("merge", help="merge a duplicate/near-duplicate topic into a surviving topic with alias, supersede link and receipt")
    merge.add_argument("--into", required=True, metavar="SLUG", help="surviving canonical topic slug")
    merge.add_argument("--absorb", required=True, metavar="SLUG", help="absorbed topic slug to mark superseded")
    merge.add_argument("--summary", help="optional replacement summary for the surviving topic")
    merge.add_argument("--body-file", help="optional merged Markdown body file (or - for stdin)")
    merge.add_argument("--tag", action="append", metavar="TAG", help="extra tags to union into the survivor (repeatable)")
    merge.add_argument("--alias", action="append", metavar="SLUG", help="extra aliases to attach to the survivor (repeatable)")
    merge.add_argument("--promote-verified", action="store_true", help="promote a hypothesis survivor to verified during merge")
    merge.add_argument("--allow-public", action="store_true", help="allow merging publish=public topics after review/attestation")
    merge.add_argument("--reason", help="record why the absorbed topic was merged")
    merge.add_argument("--backup-dir", help="directory to store pre-merge backup copies")
    merge.add_argument("--dry-run", action="store_true")
    merge.add_argument("--json", action="store_true")
    merge.set_defaults(func=cmd_merge)

    forget = sub.add_parser("forget", help="remove one topic after an explicit confirmation (history keeps it)")
    forget.add_argument("slug")
    forget.add_argument("--confirm", action="store_true", help="required; without it nothing is removed")
    forget.add_argument("--allow-public", action="store_true",
                        help="allow forgetting a superseded or historical publish: public topic and compacting subsequent orders")
    forget.add_argument("--reason", default="requested by the operator")
    forget.add_argument("--retire-sha256", help=argparse.SUPPRESS)
    forget.add_argument("--retire-head", help=argparse.SUPPRESS)
    forget.set_defaults(func=cmd_forget)

    archive = sub.add_parser("archive", help="move topics into archive/ (no deletion), mark historical, and optionally redirect")
    archive.add_argument("slugs", nargs="+")
    archive.add_argument("--drop-hooks", action="store_true", help="remove index lines that only route archived topics")
    archive.add_argument("--reason", help="record why a topic becomes historical")
    archive.add_argument("--redirect", metavar="SLUG", help="redirect archived slug(s) to an active replacement topic")
    archive.add_argument("--dry-run", action="store_true")
    archive.set_defaults(func=cmd_archive)

    normalize = sub.add_parser("normalize", help="migrate topics to the shared frontmatter format (dry run by default)")
    normalize.add_argument("--apply", action="store_true")
    normalize.set_defaults(func=cmd_normalize)
    regenerate = sub.add_parser("regenerate-index", help="regenerate structured store MEMORY.md")
    regenerate.set_defaults(func=cmd_regenerate_index)

    doctor = sub.add_parser("doctor", help="check index/topic consistency and format health")
    doctor.add_argument("--verbose", action="store_true")
    doctor.add_argument("--strict", action="store_true", help="exit non-zero on warnings")
    doctor.set_defaults(func=cmd_doctor)
    return parser


def wrote(args: argparse.Namespace) -> list[str] | None:
    """Topics a successful command changed, or None when it changed nothing."""
    if args.command in ("add", "update"):
        return [args.slug]
    if args.command == "merge" and not args.dry_run:
        return [args.into, args.absorb]
    if args.command == "archive" and not args.dry_run:
        targets = list(args.slugs)
        if getattr(args, "redirect", None):
            targets.append(args.redirect)
        return targets
    if args.command == "regenerate-index":
        return [MAIN_INDEX]
    if args.command == "normalize" and args.apply:
        return []
    return None


def record_history(args: argparse.Namespace) -> None:
    """Hand a finished write to memctl (when installed next to this script) so the change is
    committed to the store's history attributed to the agent that ran us. Best effort: the
    write already happened; without memctl, or before `memctl init`, history simply skips it."""
    targets = wrote(args)
    memctl = Path(os.environ.get("SHARED_MEMORY_MEMCTL") or Path(__file__).with_name("memctl"))
    # SHARED_MEMORY_HISTORY=0 exists for the toolkit's own tests only.
    if targets is None or os.environ.get("SHARED_MEMORY_HISTORY") == "0" or not memctl.is_file():
        return
    reason = " ".join([args.command, *targets])[:200]
    receipts = []
    for path, digest in sorted(WRITE_RECEIPTS.items()):
        receipts += ["--wrote", f"{path}={digest}"]
    try:
        proc = subprocess.run([sys.executable, str(memctl), "snapshot", "--if-ready", "--quiet",
                               "--op", args.command, "--reason", reason, *receipts],
                              env={**os.environ, "SHARED_MEMORY_DIR": str(memory_root())},
                              capture_output=True, text=True, timeout=60)
        if proc.returncode:
            print(f"note: history not recorded ({proc.stderr.strip()[:200]})", file=sys.stderr)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"note: history not recorded ({exc})", file=sys.stderr)


def main() -> int:
    args = build_parser().parse_args()
    code = args.func(args)
    if code == 0:
        record_history(args)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
