#!/usr/bin/env python3
"""Promote reviewed dreaming candidates into the shared store's public topics.

The 03:00 dreaming run writes private candidates. `review_dreaming.py` owns the
hash-bound review contract; this script applies its approved decisions to the
coding agents' store and then asks `publish.py` to regenerate the repository
`MEMORY.md` and its manifest.

One candidate becomes one new topic with `publish: public`, the next contiguous
`order`, `separator: true`, and the reviewed marker/source line in its body.
Existing public topics (including the 14 sections that predate this gate) are
never recreated. The marker is the idempotency key: a repeated run sees it in
the committed projection or in the store and writes nothing.

The store write is fail-closed:
  * snapshot before the first topic, then require `memctl verify` and
    `memctl doctor` to pass;
  * if `publish.py --write` or its post-check fails, restore the previous
    `MEMORY.md` and manifest before returning non-zero.

No candidate, no write, no projection. `--check` performs the review and reports
what would happen without touching the store or the repository.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HOST_DIR = Path(__file__).resolve().parent
SCRIPTS = HOST_DIR / "shared-memory" / "scripts"
sys.path.insert(0, str(HOST_DIR))
sys.path.insert(0, str(SCRIPTS))

import candidate_pool  # noqa: E402
import review_dreaming as gate  # noqa: E402  (the hash-bound review owner)
import memory as memory_tool  # noqa: E402  (the topic format owner)
import provenance  # noqa: E402  (public artifacts may not copy private bodies)
import publish as projection  # noqa: E402  (the projection owner)

DEFAULT_STORE = Path(os.environ.get("SHARED_MEMORY_DIR", "~/.shared-memory")).expanduser()
DEFAULT_MEMCTL = Path.home() / ".agents/skills/shared-memory/scripts/memctl"
SOURCE_LINE = re.compile(r"^- Source: (memory/[\w./-]+):(\d+)-(\d+)", re.M)
SHA_LINE = re.compile(r"SHA256 ([0-9a-f]{64})")
SLUG_PART = re.compile(r"[^a-z0-9]+")


class PromotionError(Exception):
    pass


def line_range(entry: dict) -> tuple[str, str]:
    match = re.search(r":(\d+):(\d+)$", entry["key"])
    if not match:
        raise PromotionError(f"candidate key has no line range: {entry['key']}")
    return match.group(1), match.group(2)


def topic_slug(entry: dict) -> str:
    start, end = line_range(entry)
    stem = SLUG_PART.sub("-", Path(entry["source"]).stem.lower()).strip("-") or "source"
    return f"lessons-dreaming-{stem[:48].rstrip('-')}-{start}-{end}"


def topic_heading(entry: dict) -> str:
    start, end = line_range(entry)
    return f"## Dreaming 晋升 {Path(entry['source']).stem}（{start}-{end}）"


def topic_body(entry: dict, receipt: dict) -> str:
    start, end = line_range(entry)
    return (
        f"{topic_heading(entry)}\n\n"
        f"{entry['marker']}\n"
        f"- {receipt['conclusion']}\n"
        f"- Source: {entry['source']}:{start}-{end} "
        f"(reviewed {receipt['reviewed_on']}; SHA256 {entry['sha256']})\n"
    )


def body_with_metadata(entry: dict, body: str, order: int) -> str:
    return (
        "---\n"
        "metadata:\n"
        f"  order: {order}\n"
        "  separator: true\n"
        f"  dreaming_key: {json.dumps(entry['key'])}\n"
        f"  dreaming_sha256: {entry['sha256']}\n"
        "---\n\n"
        f"{body}"
    )


def read_topics(store: Path) -> list[tuple[Path, dict, dict, str]]:
    """Top-level topics with frontmatter, as (path, fields, metadata, body)."""
    if not store.is_dir():
        raise PromotionError(f"shared memory directory not found: {store}")
    rows = []
    for path in memory_tool.topic_files(store):
        if path.name == "MEMORY.md":
            continue
        try:
            parsed = memory_tool.split_frontmatter(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PromotionError(f"{path.name}: {exc}") from exc
        if parsed is not None:
            fields, meta, body = parsed
            rows.append((path, fields, meta, body))
    return rows


def existing_promotions(store: Path) -> dict[str, dict]:
    """Reviewed candidates already written to a topic, keyed by marker key."""
    found: dict[str, dict] = {}
    for path, fields, meta, body in read_topics(store):
        key = (meta.get("dreaming_key") or "").strip()
        marker = gate.MARKER.search(body)
        if not key:
            if not marker:
                continue
            key = marker.group(1)
        if marker and marker.group(1) != key:
            raise PromotionError(f"{path.name}: dreaming_key does not match its promotion marker")
        if not marker:
            raise PromotionError(f"{path.name}: dreaming_key has no promotion marker in the body")
        publish = (meta.get("publish") or fields.get("publish") or "").strip()
        if key in found:
            raise PromotionError(f"candidate {key} appears in both {found[key]['path'].name} and {path.name}")
        if publish == "private":
            found[key] = {"path": path, "key": key, "marker": marker.group(0), "publish": publish}
            continue
        if publish != "public":
            raise PromotionError(f"{path.name}: an already promoted candidate has invalid visibility")
        order = (meta.get("order") or fields.get("order") or "").strip()
        if not order.isdigit():
            raise PromotionError(f"{path.name}: an already promoted candidate has no integer order")
        separator = (meta.get("separator") or fields.get("separator") or "").strip().lower()
        if separator not in ("true", "false"):
            raise PromotionError(f"{path.name}: an already promoted candidate has no separator")
        sha = (meta.get("dreaming_sha256") or "").strip()
        if not sha:
            source_match = SOURCE_LINE.search(body)
            sha_match = SHA_LINE.search(body)
            sha = sha_match.group(1) if sha_match else ""
        if not sha:
            raise PromotionError(f"{path.name}: cannot read the promoted candidate hash")
        source_match = SOURCE_LINE.search(body)
        source_line = source_match.group(0) if source_match else ""
        found[key] = {
            "path": path,
            "slug": path.stem,
            "sha256": sha,
            "marker": marker.group(0),
            "source_line": source_line,
            "body": body,
            "key": key,
            "publish": publish,
        }
    return found


def archive_legacy_sections(workspace: Path, memory_text: str, legacy: str) -> str:
    """Keep old direct-to-MEMORY candidates private before the projection removes them."""
    if not gate.SECTION.search(memory_text):
        return legacy
    _, old_entries = gate.extract(memory_text)
    known = {entry["key"] for entry in gate.extract(legacy)[1]} if legacy else set()
    new_entries = [entry for entry in old_entries if entry["key"] not in known]
    if not new_entries:
        return legacy
    path = workspace / "memory/.dreams/legacy-promotion-candidates.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = legacy + "\n## Promoted From Short-Term Memory (2000-01-01)\n\n" + "".join(
        entry["marker"] + "\n- " + entry["text"] + "\n" for entry in new_entries)
    tmp = path.with_name(path.name + ".promote-tmp")
    with tmp.open("w", encoding="utf-8") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(path)
    return text


def review_context(existing: dict[str, dict]) -> str:
    """Markers already promoted: review() skips them before receipt expiry."""
    return "\n".join(part for item in existing.values()
                     for part in (item["marker"], item.get("source_line")) if part)


def load_inputs(workspace: Path) -> tuple[str, str, dict, dict, str]:
    private = workspace / "memory/.dreams"
    memory_path = workspace / "MEMORY.md"
    memory_text = memory_path.read_text(encoding="utf-8") if memory_path.is_file() else ""
    candidate_path = private / "promotion-candidates.md"
    candidates = candidate_path.read_text(encoding="utf-8") if candidate_path.exists() else ""
    legacy_path = private / "legacy-promotion-candidates.md"
    legacy = legacy_path.read_text(encoding="utf-8") if legacy_path.exists() else ""
    approvals_path = private / "promotion-approvals.json"
    approvals = json.loads(approvals_path.read_text(encoding="utf-8")) if approvals_path.exists() else {}
    if not isinstance(approvals, dict):
        raise PromotionError("promotion-approvals.json must be an object")
    rejections_path = private / "promotion-rejections.json"
    rejections = json.loads(rejections_path.read_text(encoding="utf-8")) if rejections_path.exists() else {}
    if not isinstance(rejections, dict):
        raise PromotionError("promotion-rejections.json must be an object")
    return memory_text, candidates + "\n" + legacy, approvals, rejections, legacy


def next_order(store: Path) -> int:
    rows = projection.load_public_topics(store, include_superseded=True)
    return max(topic["order"] for topic in rows) + 1


def run(command: list[str], *, env: dict | None = None, what: str) -> subprocess.CompletedProcess:
    proc = subprocess.run(command, text=True, capture_output=True, env=env)
    if proc.returncode:
        detail = (proc.stderr or proc.stdout).strip()
        raise PromotionError(f"{what} failed (exit {proc.returncode}): {detail[-1200:]}")
    return proc


def memctl_env(store: Path) -> dict:
    env = {**os.environ, "SHARED_MEMORY_DIR": str(store), "MEMCTL_AGENT": "rick"}
    state = os.environ.get("SHARED_MEMORY_STATE")
    if state:
        env["SHARED_MEMORY_STATE"] = state
    return env


def verify_store(memctl: Path, env: dict, *, phase: str) -> None:
    proc = subprocess.run([sys.executable, str(memctl), "verify", "--json"],
                          text=True, capture_output=True, env=env)
    if proc.returncode == 0:
        return
    try:
        bypasses = json.loads(proc.stdout)["bypasses"]
        counts = Counter(item["kind"] for item in bypasses)
    except (ValueError, KeyError, TypeError):
        counts = {}
    detail = ", ".join(f"{kind}={count}" for kind, count in sorted(counts.items()))
    if not detail:
        detail = proc.stderr.strip()[-1200:] or "audit result unavailable"
    raise PromotionError(f"memctl verify {phase} failed (exit {proc.returncode}): {detail}")


def write_topic(store: Path, memory_py: Path, memctl: Path, entry: dict, receipt: dict,
                order: int | None) -> str:
    slug = topic_slug(entry)
    path = memory_tool.topic_in_store(store, slug)
    if path.exists():
        raise PromotionError(f"topic already exists without this candidate's marker: {path.name}")
    publish = "public" if order is not None else "private"
    body = (body_with_metadata(entry, topic_body(entry, receipt), order) if order is not None
            else f"# {topic_heading(entry)}\n\n{receipt['conclusion']}\n")
    scope = (receipt.get("scope") or "memory").strip()
    salience = (receipt.get("salience") or "normal").strip()
    if scope not in ("engineering", "investment", "persona", "memory"):
        raise PromotionError(f"{entry['key']}: invalid review scope {scope!r}")
    if salience not in ("high", "normal", "low"):
        raise PromotionError(f"{entry['key']}: invalid review salience {salience!r}")
    if publish == "public":
        try:
            provenance.assert_public_sources(f"dreaming candidate {entry['key']}", body, store)
        except provenance.ProvenanceError as exc:
            raise PromotionError(str(exc)) from exc
    fd, name = tempfile.mkstemp(prefix=".promote-", suffix=".md", dir=str(store))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        env = memctl_env(store)
        env["SHARED_MEMORY_MEMCTL"] = str(memctl)
        run([sys.executable, str(memory_py), "add", slug,
             "--summary", memory_tool.one_line(receipt["conclusion"]),
             "--body-file", name, "--type", "lessons" if memory_tool.structured(store) else "project", "--scope", scope,
             "--salience", salience, "--status", "verified" if publish == "public" else "hypothesis",
             "--publish", publish],
            env=env, what=f"store write for {slug}")
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass
    if publish == "private":
        return slug
    parsed = memory_tool.split_frontmatter(path.read_text(encoding="utf-8"))
    if parsed is None:
        raise PromotionError(f"{path.name}: store write produced no frontmatter")
    fields, meta, written = parsed
    if (meta.get("publish") or fields.get("publish")) != "public":
        raise PromotionError(f"{path.name}: store write did not keep publish: public")
    if (meta.get("order") or fields.get("order")) != str(order):
        raise PromotionError(f"{path.name}: store write did not keep order {order}")
    if (meta.get("separator") or fields.get("separator") or "").lower() != "true":
        raise PromotionError(f"{path.name}: store write did not keep separator: true")
    if entry["marker"] not in written:
        raise PromotionError(f"{path.name}: store write lost the promotion marker")
    return slug


def restore_bytes(path: Path, content: bytes | None) -> None:
    if content is None:
        path.unlink(missing_ok=True)
        return
    tmp = path.with_name(f".{path.name}.promote-restore")
    tmp.write_bytes(content)
    os.replace(tmp, path)


def regenerate(repo: Path, store: Path, publish_py: Path, manifest: Path, memctl: Path) -> None:
    memory_path = repo / "MEMORY.md"
    before_memory = memory_path.read_bytes() if memory_path.is_file() else None
    before_manifest = manifest.read_bytes() if manifest.is_file() else None
    try:
        run([sys.executable, str(publish_py), "--write", "--repo", str(repo),
             "--store", str(store), "--manifest", str(manifest)],
            env=memctl_env(store), what="publish.py --write")
        run([sys.executable, str(publish_py), "--check-store", "--repo", str(repo),
             "--store", str(store), "--manifest", str(manifest)],
            env=memctl_env(store), what="publish.py --check-store")
        run([sys.executable, str(memctl), "verify", "--quiet"], env=memctl_env(store),
            what="memctl verify after regeneration")
        run([sys.executable, str(memctl), "doctor", "--quiet"], env=memctl_env(store),
            what="memctl doctor after regeneration")
    except (PromotionError, OSError) as exc:
        try:
            restore_bytes(memory_path, before_memory)
            restore_bytes(manifest, before_manifest)
        except OSError as restore_exc:
            raise PromotionError(
                f"{exc}; FURTHERMORE restoring the previous projection failed: {restore_exc}") from exc
        raise PromotionError(
            f"{exc}; restored MEMORY.md and {manifest.name} to their previous state") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workspace", type=Path, required=True,
                        help="OpenClaw workspace holding MEMORY.md and memory/.dreams")
    parser.add_argument("--store", type=Path, default=DEFAULT_STORE,
                        help="shared-memory store (default: $SHARED_MEMORY_DIR or ~/.shared-memory)")
    parser.add_argument("--memctl", type=Path,
                        help="memctl used for snapshot/verify/doctor (default: installed skill)")
    parser.add_argument("--memory-py", type=Path,
                        help="memory.py used for the store write (default: this checkout)")
    parser.add_argument("--publish-script", type=Path,
                        help="publish.py used for regeneration (default: this checkout)")
    parser.add_argument("--check", action="store_true",
                        help="review and report only; never write the store or projection")
    args = parser.parse_args()

    workspace = args.workspace.resolve()
    store = args.store.expanduser().resolve()
    memctl = (args.memctl or Path(os.environ.get("SHARED_MEMORY_MEMCTL") or DEFAULT_MEMCTL)).expanduser()
    memory_py = (args.memory_py or SCRIPTS / "memory.py").resolve()
    publish_py = (args.publish_script or SCRIPTS / "publish.py").resolve()
    manifest = workspace / projection.MANIFEST_REL
    pooled = (workspace / candidate_pool.MARKER).is_file()

    lock = None
    store_lock = None
    try:
        if not args.check:
            store_lock = (store / ".dreaming-promotion.lock").open("a")
            try:
                fcntl.flock(store_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise PromotionError("shared-store promotion lock is held; retry after the other writer") from exc
            lock_dir = workspace / "memory/.dreams"
            lock_dir.mkdir(parents=True, exist_ok=True)
            lock = (lock_dir / "promotion-review.lock").open("a")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise PromotionError("promotion review lock is held; retry after the other writer") from exc
        memory_text, candidates, approvals, rejections, legacy = load_inputs(workspace)
        if gate.HEADING in memory_text:
            raise PromotionError(
                "MEMORY.md still carries the legacy '## Reviewed Dreaming Memory' section; "
                "move its reviewed entries to public store topics before promotion")
        if pooled and not args.check:
            candidate_pool.reconcile_topics(store)
        existing = existing_promotions(store)
        aliases = memory_tool.redirects(store) if memory_tool.structured(store) else {}
        retired_markers = []
        for candidate in gate.extract(candidates, strict=False)[1]:
            old = existing.get(candidate["key"])
            if old and old["publish"] == "public" and old["sha256"] != candidate["sha256"]:
                raise PromotionError(f"candidate {candidate['key']} changed after promotion")
            if not old and topic_slug(candidate) in aliases:
                retired_markers.append(candidate["marker"])
        base = "\n".join(
            part for part in (memory_text.rstrip("\n"), review_context(existing), *retired_markers) if part
        ) + "\n"
        try:
            _, report = gate.review(base, candidates, approvals, pooled=pooled, rejections=rejections)
        except ValueError as exc:
            raise PromotionError(f"review failed: {exc}") from exc
        approved = [row for row in report if row["decision"] == "approved"]
        pending = [row for row in report if row["decision"] == "pending"]
        rejected = [row for row in report if row["decision"] == "rejected"]

        candidates_to_write = []
        outlets = {}
        archived = {}
        for row in approved:
            old = existing.get(row["key"])
            if old:
                if old["publish"] == "public" and old["sha256"] != row["sha256"]:
                    raise PromotionError(
                        f"candidate {row['key']} changed after promotion; refusing to rewrite {old['path'].name}")
                continue
            if topic_slug(row) in aliases:
                continue
            receipt = approvals[row["key"]]
            destination = candidate_pool.outlet(
                receipt["conclusion"], source="ranking",
                grade=receipt.get("evidence_grade", "C"), wanted="public",
                bindings=receipt.get("bindings", []), workspace=workspace,
            ) if pooled else "public"
            outlets[row["key"]] = destination
            if destination in {"archive", "rejected"}:
                if destination == "archive" and not args.check:
                    with candidate_pool.open_candidate(store, receipt["conclusion"]) as candidate:
                        candidate_pool.record_source(
                            candidate, source="ranking", grade=receipt.get("evidence_grade", "C"),
                            source_sha256=row["sha256"],
                            review_sha256=candidate_pool.sha256(json.dumps(receipt, sort_keys=True).encode()),
                            reviewer=receipt["reviewer"], requested="archive")
                        if not candidate["result"]:
                            candidate["result"] = {"outlet": "archive"}
                    archived[row["key"]] = {
                        "sha256": row["sha256"], "reviewer": "promotion-gate",
                        "reviewed_on": date.today().isoformat(),
                        "rationale": "Reviewed conclusion is a dated fact or position action; retained in archive.",
                    }
                continue
            topic = memory_tool.topic_in_store(store, topic_slug(row))
            if pooled and destination == "private" and topic.is_file():
                parsed = memory_tool.split_frontmatter(topic.read_text(encoding="utf-8"))
                expected = f"# {topic_heading(row)}\n\n{receipt['conclusion']}"
                if parsed and parsed[1].get("publish") == "private" and parsed[2].strip() == expected:
                    continue
            if topic.exists():
                raise PromotionError(
                    f"topic slug collision for {row['key']}: {topic.name}")
            candidates_to_write.append(row)
        if archived:
            rejections.update(archived)
            gate.atomic_write(workspace / "memory/.dreams/promotion-rejections.json",
                              json.dumps(rejections, ensure_ascii=False, indent=2) + "\n", True)
        candidates_to_write.sort(key=lambda row: row["key"])
        for row in candidates_to_write:
            if outlets[row["key"]] != "public":
                continue
            try:
                provenance.assert_public_sources(
                    f"dreaming candidate {row['key']}",
                    body_with_metadata(row, topic_body(row, approvals[row["key"]]), 1), store)
            except provenance.ProvenanceError as exc:
                raise PromotionError(str(exc)) from exc

        missing = [
            item for item in existing.values()
            if not pooled and item["publish"] == "public" and json.dumps(item["key"]) not in memory_text
        ]
        projection_changed = False
        has_private_promotions = any(item["publish"] == "private" for item in existing.values())
        if (pooled or has_private_promotions) and manifest.is_file() and (workspace / "MEMORY.md").is_file():
            previous = json.loads(manifest.read_text(encoding="utf-8"))
            if not projection.validate(memory_text, previous):
                source = projection.load_public_topics(store)
                expected = projection.render(source)
                projection_changed = (memory_text != expected
                                      or previous != projection.build_manifest(expected, source))
        legacy_sections = bool(gate.SECTION.search(memory_text))
        should_publish = bool(
            candidates_to_write or missing or legacy_sections or projection_changed
            or not manifest.is_file() or not (workspace / "MEMORY.md").is_file()
        )

        decisions = Counter(row["decision"] for row in report)
        summary = {"approved": decisions.get("approved", 0), "pending": decisions.get("pending", 0),
                   "rejected": decisions.get("rejected", 0),
                   "already_promoted": len(existing), "would_write": len(candidates_to_write),
                   "would_regenerate": should_publish}
        if args.check:
            print(json.dumps({"decisions": summary,
                              "pending_keys": [row["key"] for row in pending],
                              "rejected_keys": [row["key"] for row in rejected],
                              "write": [topic_slug(row) for row in candidates_to_write]},
                             ensure_ascii=False))
            return 0

        if not should_publish:
            # No new candidate is not permission to stage an arbitrary hand edit.
            if projection.check(workspace, store, manifest):
                raise PromotionError("public projection validation failed")
            print(f"promote_dreaming: no approved candidates; no store write, no projection generated "
                  f"(pending={summary['pending']}, rejected={summary['rejected']})")
            return 0

        env = memctl_env(store)
        verify_store(memctl, env, phase="before promotion or regeneration")
        if legacy_sections:
            legacy = archive_legacy_sections(workspace, memory_text, legacy)

        written_slugs = []
        if candidates_to_write:
            run([sys.executable, str(memctl), "snapshot", "--reason",
                 f"pre-dreaming-promotion {date.today().isoformat()}"],
                env=env, what="memctl snapshot before the store write")
            order = next_order(store)
            for row in candidates_to_write:
                receipt = approvals[row["key"]]
                outlet = outlets[row["key"]]
                if pooled:
                    with candidate_pool.open_candidate(store, receipt["conclusion"]) as candidate:
                        candidate_pool.record_source(
                            candidate, source="ranking", grade=receipt.get("evidence_grade", "C"),
                            source_sha256=row["sha256"],
                            review_sha256=candidate_pool.sha256(json.dumps(receipt, sort_keys=True).encode()),
                            reviewer=receipt["reviewer"], requested=outlet,
                            bindings=receipt.get("bindings") if outlet == "public" else None)
                        prior = candidate["result"] or {}
                        if prior.get("outlet") in {"public", "private"}:
                            continue
                        slug = write_topic(store, memory_py, memctl, row, receipt,
                                           order if outlet == "public" else None)
                        candidate["result"] = {"outlet": outlet, "topic": slug}
                else:
                    slug = write_topic(store, memory_py, memctl, row, receipt, order)
                written_slugs.append(slug)
                if outlet == "public":
                    order += 1
            verify_store(memctl, env, phase="after the store write")
            run([sys.executable, str(memctl), "doctor", "--quiet"], env=env,
                what="memctl doctor after the store write")

        if should_publish:
            run([sys.executable, str(memctl), "doctor", "--quiet"], env=env,
                what="memctl doctor before regeneration")
            regenerate(workspace, store, publish_py, manifest, memctl)

        sections = len(json.loads(manifest.read_text(encoding="utf-8"))["sections"]) if should_publish else 0
        print(json.dumps({"decisions": summary,
                          "wrote": written_slugs,
                          "regenerated": should_publish, "sections": sections},
                         ensure_ascii=False))
        return 0
    except (PromotionError, projection.ProjectionError, ValueError, OSError,
            json.JSONDecodeError) as exc:
        print(f"promote_dreaming: {exc}", file=sys.stderr)
        return 1
    finally:
        if lock is not None:
            lock.close()
        if store_lock is not None:
            store_lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
