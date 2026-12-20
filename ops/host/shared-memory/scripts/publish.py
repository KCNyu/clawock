#!/usr/bin/env python3
"""Generate the local MEMORY.md projection from `publish: public` topics.

The store is the source of truth for the projection. A topic is included only when
its metadata says `publish: public`; every included topic must carry an integer
`order` and a boolean `separator`. The output is deterministic: topics are sorted by
`order`. Structured stores group topics by category and subject, with one
source line at the end of each subject. Flat stores keep their legacy layout.

The default command validates the local projection against its manifest.
`--check-store` also checks the source topics. `--write` regenerates both files.
"""
from __future__ import annotations

import argparse
from difflib import unified_diff
import hashlib
import fcntl
import json
import os
import re
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from memory import current_body, lifecycle, metadata_problems, missing_metadata, split_frontmatter, structured, topic_files  # noqa: E402  (the format owner sits next to us)
import provenance  # noqa: E402  (public artifacts may not copy private bodies)

HEADER = (
    "# MEMORY.md - Rick's Long-Term Memory\n"
    "\n"
    "直聊主会话注入本文件；isolated cron 不注入。只放规则、偏好和长期结论。持仓、ticker 列表、\n"
    "金额只在 `portfolio.json`，这里不留副本。"
)
DESK_HEADER = (
    "# 长期记忆\n\n"
    "这里记录直聊使用的长期规则、偏好、流程和运维约定。"
    "当日事实查运行数据，定时任务按各自的运行契约执行。"
)
DESK_CATEGORIES = {"rules": "规则", "preferences": "偏好", "workflows": "流程", "operations": "运维"}
DESK_SCOPE_DEFAULT = {"persona": "preferences", "memory": "workflows", "engineering": "operations"}
MANIFEST_VERSION = 1
MANIFEST_REL = "memory/.dreams/publish-manifest.json"
DEFAULT_STORE = Path(os.environ.get("SHARED_MEMORY_DIR", "~/.shared-memory")).expanduser()


class ProjectionError(Exception):
    pass


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / ".git").exists():
            return parent
    return Path.cwd()


def _truth(value: str | None) -> bool:
    return (value or "").strip().lower() == "true"


_HEADING = re.compile(r"^(#{1,6})([ \t]+.+)$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_METADATA = re.compile(r"^<!-- (openclaw-memory-promotion|memory-intake):([^<>]+) -->$")
_SOURCE_LINE = re.compile(r"^<!-- memory-source (.+) -->$")
_SUBJECT = re.compile(r"^[^#\x00-\x1f。！？；：.!?]{1,32}$")


def _outside_fences(lines):
    fence = None
    for index, line in enumerate(lines):
        marker = _FENCE.fullmatch(line)
        if marker:
            if fence is None:
                fence = marker[1]
            elif marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
        elif fence is None:
            yield index, line


def project_source_marker(line: str) -> str:
    match = _METADATA.fullmatch(line)
    if not match:
        return line
    kind = "dreaming" if match[1] == "openclaw-memory-promotion" else "intake"
    metadata = json.dumps({"kind": kind, "ref": match[2]}, ensure_ascii=False)
    return f"<!-- memory-source {metadata} -->"


def _project_body(body: str, *, desk: bool = False) -> str:
    lines = body.splitlines()
    heading = _HEADING.fullmatch(lines[0])
    if heading is None:
        raise ProjectionError("a public topic must start with an ATX Markdown heading")
    offset = 2 - len(heading[1])
    for index, line in _outside_fences(lines):
        if match := _HEADING.fullmatch(line):
            depth = 2 if index == 0 else (3 if desk else min(6, max(3, len(match[1]) + offset)))
            lines[index] = "#" * depth + match[2]
        else:
            lines[index] = project_source_marker(line)
    if desk:
        source = re.compile(r"^- Source: (\S+) \(reviewed (\d{4}-\d{2}-\d{2}); SHA256 ([0-9a-f]{64})\)$")
        previous = None
        for index, line in _outside_fences(lines):
            marker = _SOURCE_LINE.fullmatch(line)
            if marker:
                previous = index, marker[1]
                continue
            match = source.fullmatch(line)
            if not match or previous is None:
                continue
            ref, reviewed, sha = match.groups()
            marker_index, payload = previous
            row = json.loads(payload)
            if row.get("kind") == "dreaming":
                row.update(source=ref, reviewed=reviewed, sha256=sha)
                lines[marker_index] = "<!-- memory-source " + json.dumps(row, ensure_ascii=False) + " -->"
                lines[index] = ""
                previous = None
    return "\n".join(lines).rstrip()


def _desk_body(topic):
    lines = topic["body"].splitlines()[1:]
    receipts = []
    for index, line in _outside_fences(lines):
        if marker := _SOURCE_LINE.fullmatch(line):
            receipts.append(marker[1])
            lines[index] = ""
        elif heading := _HEADING.fullmatch(line):
            lines[index] = f"**{heading[2].strip()}**"
    return "\n".join(lines).strip(), receipts


def _desk_rules(topic, body):
    """Keep evidence in the topic and bind edited display copy to the active source."""
    summary = topic.get("projection_summary")
    digest = topic.get("projection_sha256")
    if summary is not None or digest is not None:
        if not summary or digest != sha256(topic["body"]):
            raise ProjectionError(f"{topic['slug']}: stale or incomplete projection summary")
        if re.search(r"[\x00-\x1f<>#*]", summary) or not summary.endswith("。"):
            raise ProjectionError(f"{topic['slug']}: expected plain, full-stop terminated rules")
        rules = [part.strip() for part in summary[:-1].split("。")]
        if any(not part or len(part) > 80 or part.startswith("- ") for part in rules):
            raise ProjectionError(f"{topic['slug']}: invalid or long projection rule")
        return "\n".join(f"- {part}。" for part in rules)

    lines = body.splitlines()
    for index, line in _outside_fences(lines):
        if line.strip() and not line.startswith("- "):
            lines[index] = "- " + line.strip()
    return "\n".join(lines)


def merge_duplicate_conclusions(topics: list[dict]) -> list[dict]:
    groups = {}
    for topic in topics:
        body, sources = _desk_body(topic)
        conclusion = " ".join(line.strip().removeprefix("- ") for line in body.splitlines())
        key = re.sub(r"\s+", "", conclusion).casefold().rstrip("。.!！") if sources else ""
        groups.setdefault(("conclusion", key) if key else ("topic", topic["slug"]), []).append((topic, _desk_rules(topic, body), sources))
    result = []
    for rows in groups.values():
        latest, body, _ = max(rows, key=lambda row: (row[0]["updated"], row[0]["order"]))
        placed = [topic for topic, _, _ in rows if topic["explicit_placement"]]
        placement = max(placed, key=lambda topic: (topic["updated"], topic["order"]), default=latest)
        result.append({
            **latest, "category": placement["category"], "subject": placement["subject"],
            "projection_body": body, "sources": [topic["slug"] for topic, _, _ in rows],
            "receipts": list(dict.fromkeys(source for _, _, items in rows for source in items)),
        })
    return sorted(result, key=lambda topic: topic["order"])


def _placement(meta, path):
    category = meta.get("projection_category")
    subject = meta.get("projection_subject")
    if category is None and subject is None:
        category = DESK_SCOPE_DEFAULT.get(meta.get("scope"), "rules")
        return {"category": category, "subject": "其他" + DESK_CATEGORIES[category], "explicit_placement": False}
    if category not in DESK_CATEGORIES or not subject or not _SUBJECT.fullmatch(subject.strip()):
        raise ProjectionError(f"{path.name}: use a projection_category and a short projection_subject")
    return {"category": category, "subject": subject.strip(), "explicit_placement": True}


def load_public_topics(store: Path, *, include_superseded: bool = False) -> list[dict]:
    """Read every active public topic, require an explicit order, and sort it."""
    if not store.is_dir():
        raise ProjectionError(f"shared memory directory not found: {store}")
    topics: list[dict] = []
    desk = structured(store)
    for path in topic_files(store):
        if path.name == "MEMORY.md":
            continue
        try:
            parsed = split_frontmatter(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ProjectionError(f"{path.name}: {exc}") from exc
        if parsed is None:
            continue
        fields, meta, body = parsed
        if (meta.get("publish") or fields.get("publish")) != "public":
            continue
        problems = metadata_problems(fields, meta)
        missing = missing_metadata(fields, meta)
        if missing:
            problems.append("missing write-time fields: " + ", ".join(missing))
        if (meta.get("status") or fields.get("status")) == "stale":
            problems.append("a stale topic cannot enter the public projection")
        if problems:
            raise ProjectionError(f"{path.name}: {'; '.join(problems)}")
        raw_order = (meta.get("order") or fields.get("order") or "").strip()
        if not raw_order.isdigit() or int(raw_order) < 1:
            raise ProjectionError(f"{path.name}: publish: public needs an integer metadata.order")
        raw_separator = (meta.get("separator") or fields.get("separator") or "").strip()
        if raw_separator.lower() not in ("true", "false"):
            raise ProjectionError(f"{path.name}: publish: public needs metadata.separator true|false")
        active = lifecycle(fields, meta) == "active"
        clean = current_body(body).strip("\n") if desk else body.strip("\n")
        if not clean.lstrip().startswith("#"):
            raise ProjectionError(f"{path.name}: the body must start with its Markdown heading")
        clean = _project_body(clean, desk=desk)
        topics.append({
            "slug": path.stem,
            "superseded": not active,
            "desk": desk,
            "projection_summary": meta.get("projection_summary"),
            "projection_sha256": meta.get("projection_sha256"),
            "updated": meta.get("updated", ""),
            "order": int(raw_order),
            "separator": _truth(raw_separator),
            "body": clean,
            "heading": clean.splitlines()[0],
            **(_placement(meta, path) if desk and active else {}),
        })
    if not topics:
        raise ProjectionError("no topic carries publish: public")
    orders = sorted(topic["order"] for topic in topics)
    if orders != list(range(1, len(topics) + 1)):
        raise ProjectionError(f"public projection orders must be contiguous 1..{len(topics)} (got {orders})")
    topics.sort(key=lambda topic: topic["order"])
    if include_superseded:
        return topics
    active = [topic for topic in topics if not topic["superseded"]]
    if not active:
        raise ProjectionError("no active topic carries publish: public")
    if desk:
        active = merge_duplicate_conclusions(active)
    return [{**topic, "order": index} for index, topic in enumerate(active, start=1)]


def projection_header(topics: list[dict]) -> str:
    return DESK_HEADER if topics and topics[0].get("desk") else HEADER


def _sections(topics):
    if not topics or not topics[0].get("desk"):
        return topics
    categories = {key: {} for key in DESK_CATEGORIES}
    placements = {}
    for topic in topics:
        category, title = topic["category"], topic["subject"]
        key = title.casefold()
        if placements.setdefault(key, category) != category:
            raise ProjectionError(f"subject {title!r} belongs to more than one projection category")
        categories[category].setdefault(key, []).append(topic)
    sections = []
    for order, (category, label) in enumerate(DESK_CATEGORIES.items(), 1):
        if not categories[category]:
            continue
        heading = f"## {label}"
        blocks = [heading]
        sources = []
        receipts = []
        for group in categories[category].values():
            sources.extend(slug for topic in group for slug in topic["sources"])
            receipts.extend(receipt for topic in group for receipt in topic["receipts"])
            rules = "\n".join(row["projection_body"] for row in group)
            blocks.append(f"### {group[0]['subject']}\n\n{rules}")
        sections.append({"slug": category, "order": order, "body": "\n\n".join(blocks),
                         "heading": heading, "separator": False,
                         "sources": list(dict.fromkeys(sources)),
                         "receipts": [json.loads(receipt) for receipt in dict.fromkeys(receipts)]})
    return sections


def render(topics: list[dict], header: str | None = None) -> str:
    header = header if header is not None else projection_header(topics)
    blocks = [header.rstrip("\n")]
    for topic in _sections(topics):
        if topic["separator"]:
            blocks.append("---")
        blocks.append(topic["body"].rstrip("\n"))
    return "\n\n".join(blocks) + "\n"


def build_manifest(text: str, topics: list[dict], header: str | None = None) -> dict:
    header_text = (header if header is not None else projection_header(topics)).rstrip("\n")
    return {
        "version": MANIFEST_VERSION,
        "generated_by": "ops/host/shared-memory/scripts/publish.py",
        "header_lines": len(header_text.splitlines()),
        "header_sha256": sha256(header_text),
        "content_sha256": sha256(text),
        "bytes": len(text.encode("utf-8")),
        "sections": [
            {
                "slug": topic["slug"],
                "order": topic["order"],
                "publish": "public",
                "separator": topic["separator"],
                "heading": topic["heading"],
                "lines": len(topic["body"].splitlines()),
                "sha256": sha256(topic["body"].rstrip("\n")),
                **({"sources": topic["sources"], "receipts": topic["receipts"]}
                   if "sources" in topic else {}),
            }
            for topic in _sections(topics)
        ],
    }


def validate(text: str, manifest: dict) -> list[str]:
    """Validate a committed projection against its manifest, without the store.

    The manifest holds line counts and hashes, not bodies: a hand-added line, a
    removed section, an edited paragraph or a private section all fail here.
    """
    errors: list[str] = []
    if manifest.get("version") != MANIFEST_VERSION:
        errors.append(f"manifest version {manifest.get('version')!r} is not {MANIFEST_VERSION}")
    if sha256(text) != manifest.get("content_sha256"):
        errors.append("MEMORY.md content hash does not match the manifest")
    if len(text.encode('utf-8')) != manifest.get('bytes'):
        errors.append("MEMORY.md byte count does not match the manifest")
    lines = text.splitlines()
    header_lines = int(manifest.get("header_lines") or 0)
    if header_lines <= 0 or header_lines > len(lines):
        return errors + ["manifest header_lines is missing or out of range"]
    header = "\n".join(lines[:header_lines])
    if sha256(header) != manifest.get("header_sha256"):
        errors.append("MEMORY.md header does not match the manifest")
    cursor = header_lines
    # The header is followed by one blank line before the first section.
    if lines[cursor:cursor + 1] != [""]:
        errors.append("MEMORY.md is missing the blank line after the header")
        return errors
    cursor += 1
    sections = manifest.get("sections") or []
    for index, section in enumerate(sections, 1):
        if section.get("publish") != "public":
            errors.append(f"section {section.get('slug')!r} is not publish: public")
        if section.get("separator"):
            if lines[cursor:cursor + 2] != ["---", ""]:
                errors.append(f"section {section.get('slug')!r}: missing the --- separator")
                return errors
            cursor += 2
        count = int(section.get("lines") or 0)
        block = lines[cursor:cursor + count]
        if len(block) != count:
            errors.append(f"section {section.get('slug')!r}: expected {count} lines, found {len(block)}")
            return errors
        body = "\n".join(block)
        if sha256(body) != section.get("sha256"):
            errors.append(f"section {section.get('slug')!r}: body hash does not match the manifest")
        if block and block[0] != section.get("heading"):
            errors.append(f"section {section.get('slug')!r}: heading does not match the manifest")
        cursor += count
        if index < len(sections):
            if lines[cursor:cursor + 1] != [""]:
                errors.append(f"section {section.get('slug')!r}: missing the blank line before the next section")
                return errors
            cursor += 1
    if cursor != len(lines):
        errors.append(f"MEMORY.md has {len(lines) - cursor} unexpected line(s) after the last section")
    return errors


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ProjectionError(f"cannot read manifest {path}: {exc}") from exc


def check(repo: Path, store: Path | None, manifest_path: Path) -> int:
    memory_path = repo / "MEMORY.md"
    try:
        text = memory_path.read_text(encoding="utf-8")
        manifest = _read_json(manifest_path)
    except OSError as exc:
        print(f"publish: {exc}", file=sys.stderr)
        return 1
    errors = validate(text, manifest)
    if store is not None:
        try:
            topics = load_public_topics(store)
        except ProjectionError as exc:
            print(f"publish: {exc}", file=sys.stderr)
            return 1
        expected = render(topics)
        expected_manifest = build_manifest(expected, topics)
        try:
            provenance.assert_public_sources("MEMORY.md", text, store)
            provenance.assert_public_sources("the generated MEMORY.md projection", expected, store)
        except provenance.ProvenanceError as exc:
            print(f"publish: {exc}", file=sys.stderr)
            errors.append(str(exc))
        if expected != text:
            print("publish: MEMORY.md differs from the store projection:", file=sys.stderr)
            sys.stderr.writelines(unified_diff(
                text.splitlines(True), expected.splitlines(True),
                fromfile="MEMORY.md", tofile="generated", n=2))
            errors.append("MEMORY.md is stale")
        if expected_manifest != manifest:
            errors.append(f"{manifest_path.name} is stale")
    for error in errors:
        print(f"publish: {error}", file=sys.stderr)
    if errors:
        return 1
    print(f"publish: {len(manifest['sections'])} public section(s), "
          f"{manifest['bytes']} bytes, manifest matches MEMORY.md")
    return 0


def _replace_bytes(path: Path, content: bytes) -> None:
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def write(repo: Path, store: Path, manifest_path: Path) -> int:
    # A single lock covers both output files and the post-check. The promotion
    # entry point has its own outer lock; standalone generation needs this too.
    lock_dir = repo / "memory/.dreams"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with (lock_dir / "projection.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ProjectionError("projection writer is already running; retry later") from exc
        topics = load_public_topics(store)
        text = render(topics)
        provenance.assert_public_sources("the generated MEMORY.md projection", text, store)
        manifest = build_manifest(text, topics)
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        outputs = ((repo / "MEMORY.md", text),
                   (manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"))
        before = {path: path.read_bytes() if path.exists() else None for path, _ in outputs}
        try:
            for path, content in outputs:
                _replace_bytes(path, content.encode("utf-8"))
            if check(repo, store, manifest_path):
                raise ProjectionError("generated projection failed validation")
        except (OSError, ProjectionError, ValueError) as exc:
            try:
                for path, content in before.items():
                    if content is None:
                        path.unlink(missing_ok=True)
                    else:
                        _replace_bytes(path, content)
            except OSError as rollback:
                raise ProjectionError(f"{exc}; restoring previous projection failed: {rollback}") from exc
            raise ProjectionError(f"{exc}; restored previous MEMORY.md and manifest") from exc
        print(f"publish: wrote {repo / 'MEMORY.md'} ({len(manifest['sections'])} sections, "
              f"{manifest['bytes']} bytes) and {manifest_path}")
        return 0


def main() -> int:
    repo_default = _repo_root()
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, default=repo_default, help="checkout holding MEMORY.md")
    parser.add_argument("--store", type=Path, default=DEFAULT_STORE,
                        help="shared-memory store (only needed with --write or --check-store)")
    parser.add_argument("--manifest", type=Path, help=f"default: <repo>/{MANIFEST_REL}")
    parser.add_argument("--write", action="store_true", help="regenerate MEMORY.md and the manifest")
    parser.add_argument("--check-store", action="store_true",
                        help="also compare the local projection with the source store")
    args = parser.parse_args()
    manifest = args.manifest or (args.repo / MANIFEST_REL)
    try:
        if args.write:
            return write(args.repo, args.store, manifest)
        return check(args.repo, args.store if args.check_store else None, manifest)
    except (ProjectionError, provenance.ProvenanceError) as exc:
        print(f"publish: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
