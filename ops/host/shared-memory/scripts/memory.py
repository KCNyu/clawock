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
    from recall import build_stats, events, record as record_recall  # noqa: E402
except ImportError:  # pragma: no cover - only a partially installed skill
    def record_recall(source: str, topics) -> bool:
        return False


DEFAULT_ROOT = Path(os.environ.get("SHARED_MEMORY_DIR", "~/.shared-memory")).expanduser()
DEFAULT_ROOT_PATH = Path.home() / ".shared-memory"
DEFAULT_STATE = Path.home() / ".local/state/shared-memory"
WRITE_RECEIPTS: dict[str, str] = {}
NEW_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ROUTE_RE = r"(?:(?:archive|indexes|topics/[a-z]+)/)?[a-zA-Z0-9][a-zA-Z0-9_.-]*\.md"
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
            lines.append(_format_entry(str(path.relative_to(root)), parsed[0]["description"]))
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


def _collect_aliases(root: Path, topic: Path, fields: dict, aliases: dict[str, str]) -> None:
    for old in topic_list(fields, "aliases"):
        if old in aliases and aliases[old] != topic.stem:
            raise ValueError(f"alias has multiple owners: {old}")
        if topic_in_store(root, old).is_file():
            raise ValueError(f"alias shadows topic: {old}")
        aliases[old] = topic.stem


def redirects(root: Path) -> dict[str, str]:
    """Map old slugs to current slugs, including legacy redirect files."""
    path = root / REDIRECTS
    if structured(root):
        aliases = {}
        for topic in topic_files(root):
            parsed = split_frontmatter(topic.read_text(encoding="utf-8"))
            if parsed:
                _collect_aliases(root, topic, parsed[0], aliases)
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
    if structured(root) and name != "MEMORY":
        name = name.removeprefix("archive/")
        if "/" not in name and NEW_SLUG_RE.fullmatch(name):
            direct = topic_in_store(root, name)
            if direct.is_file() and not direct.is_symlink() and direct.resolve().is_relative_to(root.resolve()):
                return direct
            old = redirects(root).get(name)
            path = topic_in_store(root, old) if old else direct
            if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                raise SystemExit("topic must stay inside the shared memory directory")
            return path
        if re.fullmatch(r"topics/(?:feedback|project|incident|decision|reference|lessons)/[a-z0-9-]+", name):
            path = root / f"{name}.md"
            if not path.is_symlink() and path.resolve().is_relative_to(root.resolve()):
                return path
    if not re.fullmatch(r"(?:(?:archive|indexes)/)?[a-zA-Z0-9][a-zA-Z0-9_.-]*", name) or ".." in name:
        raise SystemExit("topic must be a filename, indexes/filename or archive/filename")
    path = root / f"{name}.md"
    if not path.resolve().is_relative_to(root.resolve()):
        raise SystemExit("topic must stay inside the shared memory directory")
    return path


def atomic_write(path: Path, content: str) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o644)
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


def cmd_read(args: argparse.Namespace) -> int:
    root = memory_root()
    path = topic_path(root, args.topic)
    moved = redirects(root).get(path.stem) if not structured(root) else None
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


def cmd_search(args: argparse.Namespace) -> int:
    root = memory_root()
    is_structured = structured(root)
    moved = {} if is_structured else redirects(root)
    docs = []
    recall_rows = build_stats(events()) if "build_stats" in globals() else {}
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
    for path in (topic_files(root) if is_structured else sorted(root.rglob("*.md"))):
        rel = str(path.relative_to(root))
        text = path.read_text(encoding="utf-8")
        try:
            parsed = split_frontmatter(text)
        except ValueError:
            if is_structured:
                raise
            parsed = None
        description = parsed[0].get("description", "") if parsed else ""
        meta = parsed[1] if parsed else {}
        if parsed and is_structured:
            _collect_aliases(root, path, parsed[0], moved)
            state = lifecycle(parsed[0], meta)
            requested = args.lifecycle or ("superseded" if args.status == "superseded" else "active")
            if state != requested:
                continue
            if state != "active":
                history[rel] = state
        if args.type and meta.get("type") != args.type:
            continue
        if (meta.get("status") == "superseded"
                and args.status != "superseded" and args.lifecycle != "superseded"):
            continue
        docs.append((rel, text, description, f"{text.lower()}\0{rel.lower()}", meta))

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
    fallbacks = {word: fallback_pieces(word, frequency) for word in weights}
    results = []
    for rel, text, description, haystack, meta in docs:
        present = [word for word in weights if has(haystack, word)]
        if not present:
            continue
        partial = {word: credit for word in weights if word not in present
                   if (credit := word_credit(haystack, word, fallbacks[word]))}
        coverage = (sum(weights[word] for word in present)
                    + sum(weights[word] * credit for word, credit in partial.items())) / total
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
        results.append((score, rel, description, lines, coverage, marker))
    scored = {result[1]: result for result in results}
    # Keep the topics covering most of what the best one covers.
    best = max((result[4] for result in results), default=0)
    results = [result for result in results if result[4] >= SEARCH_COVERAGE * best - 1e-9]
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
            own = scored.get(f"{target}.md", (score, f"{target}.md", descriptions[f"{target}.md"], [], coverage, f" [via {rel}]"))
            digest = by_rel.setdefault(f"{target}.md", list(own))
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


def cmd_update(args: argparse.Namespace) -> int:
    root = memory_root()
    if (args.summary is None and args.body_file is None and args.type is None
            and getattr(args, "scope", None) is None and getattr(args, "salience", None) is None
            and getattr(args, "status", None) is None and getattr(args, "publish", None) is None
            and not getattr(args, "tag", None)):
        raise SystemExit("nothing to update: pass --summary, --body-file, --type, --scope, "
                         "--salience, --status, --publish and/or --tag")
    if args.summary is not None and not one_line(args.summary):
        raise SystemExit("summary cannot be empty")
    return write_topic(root, topic_path(root, args.slug), args.summary, _read_body(args.body_file),
                       args.type, default_index(path_slug(args.slug), root), create=False, replace=True,
                       salience=getattr(args, "salience", None), status=getattr(args, "status", None),
                       tags=cli_tags(getattr(args, "tag", None)), publish=getattr(args, "publish", None),
                       scope=getattr(args, "scope", None))


def write_topic(root: Path, path: Path, summary: str | None, new_body, kind: str | None,
                target: str, *, create: bool, replace: bool,
                salience: str | None = None, status: str | None = None,
                tags: list[str] | None = None, publish: str | None = None,
                scope: str | None = None, agent: str | None = None) -> int:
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
    print(path)
    return 0


def _forget_references(root: Path, slug: str) -> list[str]:
    """References that make forgetting unsafe: links from other topics, grouped index
    hooks, redirects and literal routes. The topic's own single-route hook is not one."""
    refs: list[str] = []
    route = f"{slug}.md"
    for path in sorted(root.glob("*.md")):
        if path.name == MAIN_INDEX or path.stem == slug:
            continue
        text = path.read_text(encoding="utf-8")
        if f"[[{slug}]]" in text:
            refs.append(f"{path.name}: [[{slug}]]")
        elif f"`{route}`" in text:
            refs.append(f"{path.name}: `{route}`")
    for name in index_files(root):
        for line in (root / name).read_text(encoding="utf-8").splitlines():
            routes = index_refs(line)
            if route in routes and len(routes) > 1:
                refs.append(f"{name}: grouped hook {line.strip()[:100]}")
    for name in ("routes.tsv", "redirects.tsv"):
        path = root / "indexes" / name
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#") and slug in line:
                refs.append(f"indexes/{name}: {line.strip()[:100]}")
    return refs


def _memctl_path() -> Path:
    return Path(os.environ.get("SHARED_MEMORY_MEMCTL") or Path(__file__).with_name("memctl"))


def _history_head() -> str | None:
    state = Path(os.environ.get("SHARED_MEMORY_STATE", "~/.local/state/shared-memory")).expanduser()
    git_dir = state / "history.git"
    if not (git_dir / "HEAD").is_file():
        return None
    proc = subprocess.run(["git", f"--git-dir={git_dir}", "rev-parse", "HEAD"],
                          text=True, capture_output=True)
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else None


def cmd_forget(args: argparse.Namespace) -> int:
    """Remove one topic after a human confirmation; history keeps the body and a restore hint."""
    root = memory_root()
    path = topic_path(root, args.slug)
    if path.parent != root or not path.is_file():
        raise SystemExit(f"only an active top-level topic can be forgotten: {path.name}")
    slug = path.stem
    refs = _forget_references(root, slug)
    if refs:
        print(f"refusing to forget {slug}: still referenced", file=sys.stderr)
        for ref in refs:
            print(f"  {ref}", file=sys.stderr)
        return 1
    if not args.confirm:
        print(f"refusing to forget {slug} without --confirm", file=sys.stderr)
        print(f"would remove {path} and its single index route; `memctl restore {slug}` can bring it back",
              file=sys.stderr)
        return 2
    memctl = _memctl_path()
    if not memctl.is_file():
        raise SystemExit(f"memctl not found next to memory.py ({memctl}); refusing without a snapshot")
    env = {**os.environ, "SHARED_MEMORY_DIR": str(root)}
    before = subprocess.run([sys.executable, str(memctl), "snapshot", "--reason", f"pre-forget {slug}"],
                            env=env, text=True, capture_output=True)
    if before.returncode:
        raise SystemExit(f"pre-forget snapshot failed: {before.stderr.strip()[:300]}")
    restore_at = _history_head()
    if not restore_at:
        raise SystemExit("history is not initialized; refusing to forget without a restore point")
    route = f"{slug}.md"
    for name in index_files(root):
        for line in (root / name).read_text(encoding="utf-8").splitlines():
            routes = index_refs(line)
            if route in routes and len(routes) > 1:
                raise SystemExit(f"cannot forget {slug}: grouped index hook in {name}; edit it first")
    path.unlink()
    for name in index_files(root):
        index_path = root / name
        lines = index_path.read_text(encoding="utf-8").splitlines()
        kept = [line for line in lines if index_refs(line) != [route]]
        if len(kept) != len(lines):
            atomic_write(index_path, "\n".join(kept).rstrip() + "\n")
    after = subprocess.run([sys.executable, str(memctl), "snapshot", "--op", "forget",
                            "--reason", f"forget {slug}: {args.reason}"],
                           env=env, text=True, capture_output=True)
    if after.returncode:
        print(f"warning: topic removed but the forget snapshot failed: {after.stderr.strip()[:300]}",
              file=sys.stderr)
        print(f"history: unknown (pre-forget HEAD {restore_at})", file=sys.stderr)
    else:
        try:
            entry = json.loads(after.stdout.strip() or "{}")
        except ValueError:
            entry = {}
        print(f"history: {entry.get('commit') or _history_head() or 'unknown'}")
    print(f"restore: {sys.executable} {memctl} restore {slug} --at {restore_at}")
    return 0


def cmd_archive(args: argparse.Namespace) -> int:
    """Move active topics into archive/ (never delete) and repoint index routes."""
    root = memory_root()
    if not args.dry_run:
        guard_write_isolation()
    with locked(root):
        if structured(root):
            paths = [topic_path(root, slug) for slug in args.slugs]
            if len(set(paths)) != len(paths) or any(not path.is_file() or path == root / MAIN_INDEX for path in paths):
                raise SystemExit("all archive arguments must be distinct existing topics")
            for path in paths:
                text = path.read_text(encoding="utf-8")
                fields, meta, _ = split_frontmatter(text) or ({}, {}, "")
                if lifecycle(fields, meta) != "active":
                    continue
                print(f"{path.relative_to(root)} -> historical")
                if not args.dry_run:
                    end = text.index("\n---\n", 4)
                    fields = (f"\nstatus: historical\narchived_at: {dt.date.today().isoformat()}"
                              f"\nreason: {_quote(getattr(args, 'reason', None) or 'Archived by operator')}")
                    atomic_write(path, text[:end] + fields + text[end:])
            if not args.dry_run:
                atomic_write(root / MAIN_INDEX, generate_index(root))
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
            print(f"{'WOULD archive' if args.dry_run else 'archive'} {src.name} -> archive/{src.name}"
                  f" ({len(mentions[src.name])} topic bodies mention it; `read` falls back to archive/)")
        if args.dry_run:
            return 0
        (root / "archive").mkdir(exist_ok=True)
        for src, dst in plan:
            os.replace(src, dst)
        for index_name, lines in writes.items():
            atomic_write(root / index_name, "\n".join(lines).rstrip() + "\n")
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

    update = sub.add_parser("update", help="change an existing topic's summary, body and/or type, keeping the rest")
    update.add_argument("slug")
    update.add_argument("--summary")
    update.add_argument("--body-file", help="Markdown file or - for stdin")
    update.add_argument("--type", choices=TYPES)
    update.add_argument("--scope", metavar="SCOPE")
    update.add_argument("--salience", choices=SALIENCE)
    update.add_argument("--status", choices=STATUSES)
    update.add_argument("--publish", choices=PUBLISH)
    update.add_argument("--tag", action="append", metavar="TAG", help="replace the topic's tags (repeatable)")
    update.set_defaults(func=cmd_update)

    forget = sub.add_parser("forget", help="remove one topic after an explicit confirmation (history keeps it)")
    forget.add_argument("slug")
    forget.add_argument("--confirm", action="store_true", help="required; without it nothing is removed")
    forget.add_argument("--reason", default="requested by the operator")
    forget.set_defaults(func=cmd_forget)

    archive = sub.add_parser("archive", help="move topics into archive/ (no deletion) and repoint index routes")
    archive.add_argument("slugs", nargs="+")
    archive.add_argument("--drop-hooks", action="store_true", help="remove index lines that only route archived topics")
    archive.add_argument("--reason", help="record why a topic becomes historical")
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
    if args.command == "archive" and not args.dry_run:
        return list(args.slugs)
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
