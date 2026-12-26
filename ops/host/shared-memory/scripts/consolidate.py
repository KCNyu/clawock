#!/usr/bin/env python3
"""Historical memory consolidation reviewer and executor.

Closes the nightly loop: read fresh replay/retire candidates -> judge each via
`MEMORY_LLM_MODEL` (two-stage assertion equivalence) -> write decision receipt before
mutation -> execute via `memory.py` (merge / archive / update) with backup & history
snapshot -> trigger vector index rebuild under the shared store lock.

Safety invariants:
  - Fail-closed: LLM error, invalid JSON, low confidence, missing reason/evidence,
    unsupported action, cross-scope/cross-publish pair, contamination or unapproved
    public topic all leave the store untouched and record a `needs_review` entry.
  - Decision-before-mutation receipt: `<state>/consolidation/decisions/<key>.json`
    is written atomically BEFORE any store file changes.
  - Full provenance & rollback: pre-mutation backups in `<state>/consolidation/backups/`
    plus `memctl` git history snapshot with exact `restore_commit` and before/after
    SHA-256 digests.
  - Freshness guard: pre-generated candidate files must be fresh (`--max-age-minutes`)
    and match the current active store digest, unless `--refresh-candidates` generates
    them in-process.
  - Per-run mutation cap (`--limit`, default 5, env `SHARED_MEMORY_CONSOLIDATE_LIMIT`).
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import candidate_policy  # noqa: E402
import llm_json  # noqa: E402
import memory as mem  # noqa: E402
import replay as replay_mod  # noqa: E402
import retire as retire_mod  # noqa: E402
import similarity  # noqa: E402

DEFAULT_STORE = Path(os.environ.get("SHARED_MEMORY_DIR", "~/.shared-memory")).expanduser()
DEFAULT_STATE = Path(os.environ.get("SHARED_MEMORY_STATE", "~/.local/state/shared-memory")).expanduser()
DEFAULT_WORKSPACE = (
    Path(os.environ["CLAWOCK_WORKSPACE"]).expanduser()
    if os.environ.get("CLAWOCK_WORKSPACE")
    else (Path(os.environ["OPENCLAW_WORKSPACE"]).expanduser() if os.environ.get("OPENCLAW_WORKSPACE") else None)
)
DEFAULT_LIMIT = int(os.environ.get("SHARED_MEMORY_CONSOLIDATE_LIMIT", "5"))
DEFAULT_INCLUDE_UNUSED = os.environ.get("SHARED_MEMORY_CONSOLIDATE_UNUSED", "0").lower() in ("1", "on", "true")
DEFAULT_MAX_AGE_MINUTES = 120
DEFAULT_MIN_CONFIDENCE = 0.75
ALLOWED_ACTIONS = ("merge", "update", "retire", "keep")
PAIR_CLASSIFICATIONS = ("exact_duplicate", "near_duplicate", "distinct")

MEMORY_PY = SCRIPTS / "memory.py"
MEMCTL_PY = SCRIPTS / "memctl"


class ConsolidationError(RuntimeError):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def atomic_write(path: Path, text: str, mode: int = 0o600) -> None:
    mem.atomic_write(path, text, mode=mode, mkdir=True, dir_mode=0o700)


def append_jsonl(path: Path, entry: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("a", encoding="utf-8") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")


def load_active_topics(store: Path) -> dict[str, dict]:
    topics: dict[str, dict] = {}
    for path in mem.topic_files(store):
        if path.name == mem.MAIN_INDEX:
            continue
        raw = path.read_bytes()
        text = raw.decode("utf-8", errors="replace")
        try:
            parsed = mem.split_frontmatter(text)
        except ValueError:
            continue
        if not parsed:
            continue
        fields, meta, body = parsed
        if mem.lifecycle(fields, meta) != "active":
            continue
        topics[path.stem] = {
            "slug": path.stem,
            "path": path,
            "text": text,
            "sha256": sha256_bytes(raw),
            "fields": fields,
            "meta": meta,
            "body": mem.current_body(body),
            "description": fields.get("description", ""),
            "scope": meta.get("scope") or fields.get("scope") or "",
            "publish": (meta.get("publish") or fields.get("publish") or "private").lower(),
            "status": (meta.get("status") or fields.get("status") or "hypothesis").lower(),
            "salience": (meta.get("salience") or fields.get("salience") or "normal").lower(),
            "type": (meta.get("type") or fields.get("type") or "").lower(),
            "tags": meta.get("tags") or "",
            "updated": meta.get("updated") or fields.get("updated") or "",
        }
    return topics


def resolve_live_slug(slug: str, store: Path, topics: dict[str, dict]) -> str | None:
    """Resolve an active slug or follow redirects created earlier in this run."""
    if slug in topics:
        return slug
    alias_map = mem.redirects(store)
    seen = {slug}
    cur = alias_map.get(slug)
    while cur and cur not in seen:
        if cur in topics:
            return cur
        seen.add(cur)
        cur = alias_map.get(cur)
    return None


def verify_report_freshness(
    report: dict,
    *,
    label: str,
    now: dt.datetime,
    max_age_minutes: int,
    expected_digest: str,
) -> None:
    generated_raw = report.get("generated_at")
    if not isinstance(generated_raw, str) or not generated_raw.strip():
        raise ConsolidationError(f"{label} candidate file is missing generated_at freshness marker")
    try:
        generated = replay_mod.now_from(generated_raw)
    except ValueError as exc:
        raise ConsolidationError(f"{label} candidate file has invalid generated_at: {generated_raw}") from exc
    age_sec = (now - generated).total_seconds()
    if age_sec < -300:
        raise ConsolidationError(f"{label} candidate file timestamp is in the future ({generated_raw})")
    if age_sec > max_age_minutes * 60:
        raise ConsolidationError(
            f"{label} candidate file is stale ({int(age_sec // 60)}m > {max_age_minutes}m); refuse to execute"
        )
    file_digest = report.get("store_digest")
    if file_digest and file_digest != expected_digest:
        raise ConsolidationError(
            f"{label} candidate file store_digest ({file_digest}) != live store ({expected_digest}); "
            "re-run replay/retire or pass --refresh-candidates"
        )


def load_or_refresh_candidates(
    *,
    store: Path,
    state: Path,
    workspace: Path,
    replay_file: Path,
    retire_file: Path,
    refresh: bool,
    now: dt.datetime,
    max_age_minutes: int,
    expected_digest: str,
    slug_prefix: str | None = None,
) -> tuple[dict, dict]:
    if refresh:
        old_state = os.environ.get("SHARED_MEMORY_STATE")
        os.environ["SHARED_MEMORY_STATE"] = str(state)
        try:
            max_per_kind = 200 if slug_prefix else max(replay_mod.MAX_PER_KIND, 50)
            top_n = 200 if slug_prefix else max(replay_mod.RECALL_TOP_N, max_per_kind)
            replay_report = replay_mod.build_candidates(
                store, state, now, days=14, max_per_kind=max_per_kind, top_n=top_n
            )
            replay_report["workspace"] = str(workspace)
            replay_mod.write_report(replay_report, replay_file.parent)
            retire_report = retire_mod.candidate_report(store, now=now)
            retire_mod.write_report(retire_report, retire_file)
        finally:
            if old_state is None:
                os.environ.pop("SHARED_MEMORY_STATE", None)
            else:
                os.environ["SHARED_MEMORY_STATE"] = old_state
        return replay_report, retire_report

    replay_report = {"candidates": []}
    retire_report = {"candidates": []}
    loaded_any = False
    if replay_file.is_file():
        replay_report = json.loads(replay_file.read_text(encoding="utf-8"))
        verify_report_freshness(
            replay_report, label="replay", now=now,
            max_age_minutes=max_age_minutes, expected_digest=expected_digest,
        )
        loaded_any = True
    if retire_file.is_file():
        retire_report = json.loads(retire_file.read_text(encoding="utf-8"))
        verify_report_freshness(
            retire_report, label="retire", now=now,
            max_age_minutes=max_age_minutes, expected_digest=expected_digest,
        )
        loaded_any = True
    if not loaded_any:
        raise ConsolidationError(
            f"no candidate files found ({replay_file} / {retire_file}); "
            "run replay/retire first or pass --refresh-candidates"
        )
    return replay_report, retire_report


def collect_work_items(
    replay_report: dict,
    retire_report: dict,
    *,
    slug_prefix: str | None = None,
    include_unused: bool = False,
) -> list[dict]:
    """Normalize replay + retire candidates into a deduplicated, bounded queue."""
    items: list[dict] = []
    seen_pairs: set[frozenset[str]] = set()
    seen_singles: set[tuple[str, str]] = set()

    def matches_prefix(slugs: list[str]) -> bool:
        if not slug_prefix:
            return True
        return all(slug.startswith(slug_prefix) for slug in slugs)

    # 1. Duplicate / near-duplicate merge candidates from replay.
    for row in replay_report.get("candidates") or []:
        kind = row.get("kind")
        slugs = [str(s) for s in (row.get("slugs") or []) if s]
        if not slugs or not matches_prefix(slugs):
            continue
        if kind == "duplicate-merge" and len(slugs) >= 2:
            # Expand groups > 2 into sequential pairs anchored on the first slug.
            anchor = slugs[0]
            for other in slugs[1:]:
                pair = frozenset((anchor, other))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                items.append({
                    "source": "replay",
                    "kind": "duplicate-merge",
                    "slugs": sorted((anchor, other)),
                    "reason": row.get("reason", ""),
                    "similarity": row.get("similarity"),
                    "cosine": row.get("cosine"),
                    "lexical_jaccard": row.get("lexical_jaccard"),
                    "signal": row.get("signal", ""),
                    "manual_only": bool(row.get("manual_only")),
                })
        elif kind == "contradiction" and len(slugs) >= 2:
            pair = frozenset(slugs[:2])
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            items.append({
                "source": "replay",
                "kind": "contradiction",
                "slugs": sorted(slugs[:2]),
                "reason": row.get("reason", ""),
                "similarity": row.get("similarity"),
                "manual_only": bool(row.get("manual_only")),
            })

    # 2. Retirement & duplicate candidates from retire.py.
    for row in retire_report.get("candidates") or []:
        reason = row.get("reason")
        if reason == "unused" and not include_unused:
            # Zero-recall nominations stay review-only by default: `inject-worker` only
            # auto-injects `status=verified` topics, so unverified hypotheses can show
            # zero recalls without being obsolete. Passing --include-unused opts in.
            continue
        if reason == "duplicate":
            related = [str(s) for s in (row.get("related") or []) if s]
            if len(related) >= 2 and matches_prefix(related[:2]):
                pair = frozenset(related[:2])
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    items.append({
                        "source": "retire",
                        "kind": "duplicate-merge",
                        "slugs": sorted(related[:2]),
                        "reason": row.get("evidence", ""),
                        "similarity": 1.0,
                        "signal": "exact_body",
                        "manual_only": bool(row.get("manual_only")),
                    })
            continue
        slug = str(row.get("slug") or "")
        if not slug or not matches_prefix([slug]):
            continue
        key = (slug, str(reason or "retire"))
        if key in seen_singles:
            continue
        seen_singles.add(key)
        items.append({
            "source": "retire",
            "kind": f"retire-{reason or 'candidate'}",
            "slugs": [slug],
            "reason": row.get("evidence", ""),
            "proposed_action": row.get("proposed_action", "archive"),
            "manual_only": bool(row.get("manual_only")),
        })

    return items


def idempotency_key(item: dict, resolved_topics: dict[str, dict]) -> str:
    return similarity.candidate_idempotency_key(
        item["kind"],
        {slug: resolved_topics[slug]["sha256"] for slug in resolved_topics},
    )


def build_pair_prompt(item: dict, left: dict, right: dict) -> str:
    def view(t: dict) -> dict:
        return {
            "slug": t["slug"],
            "description": t["description"],
            "scope": t["scope"],
            "type": t["type"],
            "salience": t["salience"],
            "status": t["status"],
            "updated": t["updated"],
            "tags": t["tags"],
            "body": t["body"][:2500],
        }

    payload = {
        "candidate_kind": item["kind"],
        "signal": item.get("signal") or "",
        "similarity": item.get("similarity"),
        "cosine": item.get("cosine"),
        "lexical_jaccard": item.get("lexical_jaccard"),
        "candidate_reason": item.get("reason", ""),
        "topic_a": view(left),
        "topic_b": view(right),
    }
    return f"""你是共享记忆历史审核员。请对下面两条记忆主题做“断言等价性（assertion equivalence）”判断。

判定标准：
1. exact_duplicate（精确重复）：两条表达的是同一条规则/契约/结论，无实质差异 → action="merge"。
2. near_duplicate（近似重复）：核心断言相同，仅措辞或少量细节/字段不同 → action="merge"，保留信息最全的一条作为 into，把另一条 absorb 的所有增量细节合并进 merged_body，并在 diff_notes 中逐条列出被吸收的差异，绝不丢信息。
3. distinct（真正不同）：两条关注不同机制、不同约束或存在未解决冲突 → action="keep"。

约束：
- 只能输出 action ∈ {{"merge", "keep"}}；证据不足、冲突或不确定时必须选 "keep"（fail-closed）。
- 若 action="merge"，into 与 absorb 必须是上面两条的精确 slug；merged_summary 一行 ≤80 字；merged_body 必须是自足的 Markdown（不含日期价格凭证等污染）；diff_notes 列出被吸收主题独有的细节（若完全同义写 ["无新增差异"]）。
- 必须给出具体 reason 与 evidence（引用原文关键词或差异点）以及 0~1 的 confidence。

待审核主题（JSON）：
{json.dumps(payload, ensure_ascii=False)}

只输出一个 JSON 对象，不要 Markdown 围栏：
{{"classification": "exact_duplicate|near_duplicate|distinct", "action": "merge|keep", "into": "<slug or null>", "absorb": "<slug or null>", "merged_summary": "<one line or null>", "merged_body": "<markdown or null>", "diff_notes": ["..."], "reason": "...", "evidence": "...", "confidence": 0.0}}"""


def build_single_prompt(item: dict, topic: dict) -> str:
    payload = {
        "candidate_kind": item["kind"],
        "candidate_reason": item.get("reason", ""),
        "topic": {
            "slug": topic["slug"],
            "description": topic["description"],
            "scope": topic["scope"],
            "type": topic["type"],
            "salience": topic["salience"],
            "status": topic["status"],
            "updated": topic["updated"],
            "tags": topic["tags"],
            "superseded_by": topic["meta"].get("superseded_by") or topic["fields"].get("superseded_by") or "",
            "body": topic["body"][:2500],
        },
    }
    return f"""你是共享记忆历史审核员。请判断下面这条被提名退休的记忆主题应如何处理。

可选动作：
- retire：确已过期、被替代或无保留价值，应归档（archive，不硬删）；如已有替代主题可填 redirect_to。
- update：主题仍有价值，只需修订现有主题正文/摘要（给 updated_summary / updated_body）。
- keep：证据不足、仍有效或不确定，保持原样（fail-closed）。

待审核主题（JSON）：
{json.dumps(payload, ensure_ascii=False)}

只输出一个 JSON 对象，不要 Markdown 围栏：
{{"classification": "retire|update|keep", "action": "retire|update|keep", "redirect_to": null, "updated_summary": null, "updated_body": null, "reason": "...", "evidence": "...", "confidence": 0.0}}"""


def validate_decision(
    raw: object,
    *,
    is_pair: bool,
    slugs: list[str],
    min_confidence: float,
) -> tuple[dict | None, str | None]:
    """Validate LLM judgment strictly. Returns (decision, error_reason) — fail-closed on error."""
    if not isinstance(raw, dict):
        return None, "model reply is not a JSON object"
    action = str(raw.get("action") or "").strip().lower()
    if action not in ALLOWED_ACTIONS:
        return None, f"unsupported action: {action!r}"
    if is_pair and action not in ("merge", "keep"):
        return None, f"unsupported pair action: {action!r} (only merge/keep allowed)"
    if not is_pair and action not in ("retire", "update", "keep"):
        return None, f"unsupported single-topic action: {action!r} (only retire/update/keep allowed)"

    reason = str(raw.get("reason") or "").strip()
    evidence = str(raw.get("evidence") or "").strip()
    if not reason or not evidence:
        return None, "missing required reason or evidence"
    try:
        confidence = float(raw.get("confidence"))
    except (TypeError, ValueError):
        return None, "confidence is not a number"
    if isinstance(raw.get("confidence"), bool) or not (0.0 <= confidence <= 1.0):
        return None, f"confidence out of range: {confidence}"

    classification = str(raw.get("classification") or action).strip().lower()
    if is_pair and classification not in PAIR_CLASSIFICATIONS:
        classification = "distinct" if action == "keep" else "near_duplicate"

    if action != "keep" and confidence < min_confidence:
        return None, f"confidence {confidence:.2f} below fail-closed floor {min_confidence:.2f}"

    if action == "merge":
        into = str(raw.get("into") or "").strip()
        absorb = str(raw.get("absorb") or "").strip()
        if into not in slugs or absorb not in slugs or into == absorb:
            return None, f"invalid merge slugs: into={into!r}, absorb={absorb!r}, expected {slugs}"
        merged_summary = str(raw.get("merged_summary") or "").strip()
        merged_body = str(raw.get("merged_body") or "").strip()
        if not merged_summary or "\n" in merged_summary:
            return None, "merge requires a non-empty single-line merged_summary"
        if not merged_body or len(merged_body) < 20:
            return None, "merge requires a non-empty merged_body"
        for text in (merged_summary, merged_body):
            bad = [r for r in candidate_policy.reasons(text) if r not in ("price_or_position", "dated_fact")]
            if bad:
                return None, f"merged content failed safety screen: {','.join(bad)}"
        diff_notes = raw.get("diff_notes")
        if not isinstance(diff_notes, list):
            diff_notes = [str(diff_notes)] if diff_notes else []
        diff_notes = [str(x).strip() for x in diff_notes if str(x).strip()][:20]
        return {
            "classification": classification,
            "action": "merge",
            "into": into,
            "absorb": absorb,
            "merged_summary": merged_summary,
            "merged_body": merged_body,
            "diff_notes": diff_notes,
            "reason": reason[:400],
            "evidence": evidence[:600],
            "confidence": confidence,
        }, None

    if action == "retire":
        redirect_to = raw.get("redirect_to")
        redirect_to = str(redirect_to).strip() if isinstance(redirect_to, str) and redirect_to.strip() else None
        return {
            "classification": "retire",
            "action": "retire",
            "slug": slugs[0],
            "redirect_to": redirect_to,
            "reason": reason[:400],
            "evidence": evidence[:600],
            "confidence": confidence,
        }, None

    if action == "update":
        updated_summary = raw.get("updated_summary")
        updated_summary = str(updated_summary).strip() if isinstance(updated_summary, str) and updated_summary.strip() else None
        updated_body = raw.get("updated_body")
        updated_body = str(updated_body).strip() if isinstance(updated_body, str) and updated_body.strip() else None
        if not updated_summary and not updated_body:
            return None, "update action requires updated_summary or updated_body"
        if updated_summary and "\n" in updated_summary:
            return None, "updated_summary must be one line"
        for text in filter(None, (updated_summary, updated_body)):
            bad = [r for r in candidate_policy.reasons(text) if r not in ("price_or_position", "dated_fact")]
            if bad:
                return None, f"updated content failed safety screen: {','.join(bad)}"
        return {
            "classification": "update",
            "action": "update",
            "slug": slugs[0],
            "updated_summary": updated_summary,
            "updated_body": updated_body,
            "reason": reason[:400],
            "evidence": evidence[:600],
            "confidence": confidence,
        }, None

    return {
        "classification": classification if is_pair else "keep",
        "action": "keep",
        "reason": reason[:400],
        "evidence": evidence[:600],
        "confidence": confidence,
    }, None


def consolidation_env(store: Path, state: Path) -> dict:
    """Build subprocess env without misattributing consolidation writes to `rick`."""
    env = {**os.environ, "SHARED_MEMORY_DIR": str(store), "SHARED_MEMORY_STATE": str(state)}
    explicit = (os.environ.get("CONSOLIDATE_AGENT") or "").strip()
    current = (os.environ.get("MEMCTL_AGENT") or "").strip()
    if explicit:
        env["MEMCTL_AGENT"] = explicit
    elif not current or current == "rick":
        env["MEMCTL_AGENT"] = "memory-consolidate"
    return env


def history_head(state: Path) -> str | None:
    git_dir = state / "history.git"
    if not (git_dir / "HEAD").is_file():
        return None
    proc = subprocess.run(
        ["git", f"--git-dir={git_dir}", "rev-parse", "HEAD"],
        text=True, capture_output=True,
    )
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else None


def ensure_pre_snapshot(store: Path, state: Path, reason: str, env: dict) -> str | None:
    if not MEMCTL_PY.is_file():
        return None
    subprocess.run(
        [sys.executable, str(MEMCTL_PY), "snapshot", "--if-ready", "--quiet",
         "--op", "pre-consolidate", "--reason", reason[:200]],
        env=env, text=True, capture_output=True, timeout=60,
    )
    return history_head(state)


def load_fixture_responses(path: Path | None) -> tuple[dict, list]:
    if path is None:
        return {}, []
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {}, data
    if isinstance(data, dict) and "by_key" in data and isinstance(data["by_key"], dict):
        return data["by_key"], []
    return {"__single__": data}, []


def call_judge(
    prompt: str,
    *,
    pair_key: str,
    fixture_map: dict,
    fixture_list: list,
    fixture_index: list[int],
) -> tuple[str, str]:
    if fixture_map or fixture_list:
        if pair_key in fixture_map:
            obj = fixture_map[pair_key]
        elif "__single__" in fixture_map:
            obj = fixture_map["__single__"]
        elif fixture_index[0] < len(fixture_list):
            obj = fixture_list[fixture_index[0]]
            fixture_index[0] += 1
        else:
            raise llm_json.LLMError(f"fixture has no response for {pair_key}")
        text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
        return text, "fixture"
    return llm_json.run_model(prompt), f"llm:{llm_json.model()}"


def run_reindex(cmd_str: str, *, store: Path, state: Path, workspace: Path) -> dict:
    argv = shlex.split(cmd_str)
    env = {
        **os.environ,
        "SHARED_MEMORY_DIR": str(store),
        "SHARED_MEMORY_STATE": str(state),
        "CLAWOCK_WORKSPACE": str(workspace),
    }
    try:
        proc = subprocess.run(argv, text=True, capture_output=True, env=env, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ran": True, "ok": False, "cmd": cmd_str, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "ran": True,
        "ok": proc.returncode == 0,
        "cmd": cmd_str,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip()[-400:],
        "stderr": proc.stderr.strip()[-400:],
    }


def run_consolidation(args: argparse.Namespace) -> dict:
    store = args.store.expanduser().resolve()
    state = args.state.expanduser().resolve()
    workspace = args.workspace.expanduser().resolve()
    now = replay_mod.now_from(args.now)
    run_id = now.strftime("%Y%m%d-%H%M%S")
    consolidate_dir = state / "consolidation"
    decisions_dir = consolidate_dir / "decisions"
    backup_dir = consolidate_dir / "backups" / run_id
    consolidate_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    lock_path = consolidate_dir / "consolidate.lock"
    lock_handle = lock_path.open("a+")
    try:
        fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        lock_handle.close()
        raise ConsolidationError("another consolidation run is already holding consolidate.lock") from exc

    try:
        topics = load_active_topics(store)
        initial_count = len(topics)
        expected_digest = replay_mod.store_digest(topics)
        replay_file = args.replay_file or (workspace / "memory" / ".replay" / "candidates.json")
        retire_file = args.retire_file or (state / "retirement-candidates.json")
        replay_report, retire_report = load_or_refresh_candidates(
            store=store, state=state, workspace=workspace,
            replay_file=replay_file, retire_file=retire_file,
            refresh=args.refresh_candidates, now=now,
            max_age_minutes=args.max_age_minutes, expected_digest=expected_digest,
            slug_prefix=args.slug_prefix,
        )
        work_items = collect_work_items(
            replay_report,
            retire_report,
            slug_prefix=args.slug_prefix,
            include_unused=bool(getattr(args, "include_unused", False)),
        )
        fixture_map, fixture_list = load_fixture_responses(args.llm_response)
        fixture_index = [0]

        env = consolidation_env(store, state)
        results: list[dict] = []
        needs: list[dict] = []
        applied = 0
        kept = 0
        skipped = 0
        needs_review = 0
        paused: str | None = None
        restore_commit: str | None = None

        for item in work_items:
            if applied >= args.limit:
                skipped += 1
                results.append({
                    "candidate": item,
                    "status": "deferred_limit",
                    "reason": f"per-run mutation limit reached ({args.limit})",
                })
                continue

            # Refresh live topic map after any mutation so chained merges see latest state.
            topics = load_active_topics(store)
            resolved_slugs: list[str] = []
            for raw_slug in item["slugs"]:
                live = resolve_live_slug(raw_slug, store, topics)
                if live and live not in resolved_slugs:
                    resolved_slugs.append(live)

            is_pair = item["kind"] in ("duplicate-merge", "contradiction")
            if (is_pair and len(resolved_slugs) < 2) or (not is_pair and len(resolved_slugs) < 1):
                skipped += 1
                results.append({
                    "candidate": item,
                    "status": "skipped_already_resolved",
                    "resolved_slugs": resolved_slugs,
                })
                continue

            involved = {s: topics[s] for s in resolved_slugs}
            key = idempotency_key(item, involved)
            decision_path = decisions_dir / f"{key}.json"
            if not args.dry_run and decision_path.is_file():
                try:
                    prior = json.loads(decision_path.read_text(encoding="utf-8"))
                except ValueError:
                    prior = {}
                if prior.get("status") in ("applied", "kept", "needs_review"):
                    prior_rate_limited = (
                        prior.get("status") == "needs_review"
                        and "rate_limit_error" in str(prior.get("reason") or "")
                    )
                    if not prior_rate_limited:
                        skipped += 1
                        results.append({
                            "candidate": item,
                            "idempotency_key": key,
                            "status": "skipped_idempotent",
                            "prior_status": prior.get("status"),
                        })
                        continue

            # Hard boundary guards (before even calling LLM).
            publishes = {t["publish"] for t in involved.values()}
            scopes = {t["scope"] for t in involved.values()}
            if len(publishes) > 1 or len(scopes) > 1:
                needs_review += 1
                rec = {
                    "idempotency_key": key, "run_id": run_id, "decided_at": now.isoformat(timespec="seconds"),
                    "candidate": item, "resolved_slugs": resolved_slugs,
                    "status": "needs_review", "action": "keep",
                    "reason": f"boundary mismatch (scopes={sorted(scopes)}, publish={sorted(publishes)})",
                }
                needs.append({"slugs": resolved_slugs, "reason": rec["reason"]})
                if not args.dry_run:
                    atomic_write(decision_path, json.dumps(rec, ensure_ascii=False, indent=2) + "\n")
                results.append(rec)
                continue

            if "public" in publishes and not args.allow_public:
                needs_review += 1
                rec = {
                    "idempotency_key": key, "run_id": run_id, "decided_at": now.isoformat(timespec="seconds"),
                    "candidate": item, "resolved_slugs": resolved_slugs,
                    "status": "needs_review", "action": "keep",
                    "reason": "involves publish=public topic; requires manual review/attestation (fail-closed)",
                }
                needs.append({"slugs": resolved_slugs, "reason": rec["reason"]})
                if not args.dry_run:
                    atomic_write(decision_path, json.dumps(rec, ensure_ascii=False, indent=2) + "\n")
                results.append(rec)
                continue

            pair_key = "|".join(sorted(resolved_slugs))
            prompt = (
                build_pair_prompt(item, involved[resolved_slugs[0]], involved[resolved_slugs[1]])
                if is_pair else build_single_prompt(item, involved[resolved_slugs[0]])
            )
            try:
                raw_text, reviewer = call_judge(
                    prompt, pair_key=pair_key,
                    fixture_map=fixture_map, fixture_list=fixture_list, fixture_index=fixture_index,
                )
                parsed_json = llm_json.extract_json(raw_text)
            except llm_json.RateLimited:
                paused = "rate_limit"
                results.append({
                    "idempotency_key": key, "run_id": run_id,
                    "candidate": item, "resolved_slugs": resolved_slugs,
                    "status": "paused_rate_limit", "action": "keep",
                    "reason": "provider rate limited; paused batch without writing needs_review receipt",
                })
                break
            except (llm_json.LLMError, ValueError, OSError) as exc:
                needs_review += 1
                rec = {
                    "idempotency_key": key, "run_id": run_id, "decided_at": now.isoformat(timespec="seconds"),
                    "candidate": item, "resolved_slugs": resolved_slugs,
                    "status": "needs_review", "action": "keep",
                    "reason": f"LLM judgment failed (fail-closed): {exc}",
                }
                needs.append({"slugs": resolved_slugs, "reason": rec["reason"]})
                if not args.dry_run:
                    atomic_write(decision_path, json.dumps(rec, ensure_ascii=False, indent=2) + "\n")
                results.append(rec)
                continue

            decision, err = validate_decision(
                parsed_json, is_pair=is_pair, slugs=resolved_slugs,
                min_confidence=args.min_confidence,
            )
            if err or decision is None:
                needs_review += 1
                rec = {
                    "idempotency_key": key, "run_id": run_id, "decided_at": now.isoformat(timespec="seconds"),
                    "candidate": item, "resolved_slugs": resolved_slugs,
                    "status": "needs_review", "action": "keep",
                    "reviewer": reviewer, "response_sha256": sha256_text(raw_text),
                    "reason": f"decision rejected (fail-closed): {err}",
                }
                needs.append({"slugs": resolved_slugs, "reason": rec["reason"]})
                if not args.dry_run:
                    atomic_write(decision_path, json.dumps(rec, ensure_ascii=False, indent=2) + "\n")
                results.append(rec)
                continue

            before_hashes = {s: involved[s]["sha256"] for s in resolved_slugs}
            base_receipt = {
                "idempotency_key": key,
                "run_id": run_id,
                "decided_at": now.isoformat(timespec="seconds"),
                "candidate": item,
                "resolved_slugs": resolved_slugs,
                "reviewer": reviewer,
                "response_sha256": sha256_text(raw_text),
                "before_sha256": before_hashes,
                "decision": decision,
                "action": decision["action"],
                "classification": decision["classification"],
                "reason": decision["reason"],
                "evidence": decision["evidence"],
                "confidence": decision["confidence"],
            }

            if decision["action"] == "keep":
                kept += 1
                rec = {**base_receipt, "status": "would_keep" if args.dry_run else "kept"}
                if not args.dry_run:
                    atomic_write(decision_path, json.dumps(rec, ensure_ascii=False, indent=2) + "\n")
                results.append(rec)
                continue

            if args.dry_run:
                results.append({**base_receipt, "status": f"would_{decision['action']}"})
                applied += 1
                continue

            # Decision-before-mutation receipt (I3 / F11): persist planned decision BEFORE touching store!
            if restore_commit is None:
                restore_commit = ensure_pre_snapshot(store, state, f"pre-consolidate {run_id}", env)
            planned_rec = {
                **base_receipt,
                "status": "planned",
                "backup_dir": str(backup_dir),
                "restore_commit": restore_commit,
            }
            atomic_write(decision_path, json.dumps(planned_rec, ensure_ascii=False, indent=2) + "\n")

            # Save pre-mutation backups for every involved topic (keyed by current content sha).
            backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            backup_paths: dict[str, str] = {}
            for s, t in involved.items():
                if not t["path"].is_file():
                    continue
                current_bytes = t["path"].read_bytes()
                current_sha = sha256_bytes(current_bytes)
                bpath = backup_dir / f"{s}.{current_sha[:12]}.bak.md"
                if not bpath.exists():
                    bpath.write_bytes(current_bytes)
                    os.chmod(bpath, 0o600)
                backup_paths[s] = str(bpath)

            # Execute via memory.py CLI.
            try:
                exec_receipt = _execute_action(
                    decision=decision, involved=involved, store=store,
                    env=env, allow_public=args.allow_public, backup_dir=backup_dir,
                )
            except ConsolidationError as exc:
                needs_review += 1
                failed_rec = {
                    **planned_rec,
                    "status": "failed",
                    "backup_paths": backup_paths,
                    "error": str(exc),
                }
                atomic_write(decision_path, json.dumps(failed_rec, ensure_ascii=False, indent=2) + "\n")
                needs.append({"slugs": resolved_slugs, "reason": f"execution failed: {exc}"})
                results.append(failed_rec)
                continue

            after_hashes = {}
            for s, t in involved.items():
                if t["path"].is_file():
                    after_hashes[s] = sha256_bytes(t["path"].read_bytes())
            applied_rec = {
                **planned_rec,
                "status": "applied",
                "backup_paths": backup_paths,
                "after_sha256": after_hashes,
                "execution": exec_receipt,
                "restore_cmd": (
                    f"python3 {MEMCTL_PY} restore <slug> --at {restore_commit}"
                    if restore_commit else f"restore from backup dir {backup_dir}"
                ),
            }
            atomic_write(decision_path, json.dumps(applied_rec, ensure_ascii=False, indent=2) + "\n")
            append_jsonl(consolidate_dir / "ledger.jsonl", {
                "at": now.isoformat(timespec="seconds"),
                "run_id": run_id,
                "idempotency_key": key,
                "action": decision["action"],
                "classification": decision["classification"],
                "slugs": resolved_slugs,
                "into": decision.get("into"),
                "absorb": decision.get("absorb"),
                "before_sha256": before_hashes,
                "after_sha256": after_hashes,
                "backup_paths": backup_paths,
                "restore_commit": restore_commit,
                "agent": env.get("MEMCTL_AGENT", ""),
                "reason": decision["reason"],
            })
            results.append(applied_rec)
            applied += 1

        final_count = len(load_active_topics(store))
        reindex_result: dict = {"ran": False, "ok": True}
        if not args.dry_run and not args.no_reindex and (applied > 0 or args.always_reindex):
            reindex_cmd = args.reindex_cmd or os.environ.get("SHARED_MEMORY_REBUILD_INDEX_CMD") or ""
            if not reindex_cmd:
                default_wrapper = workspace / "ops" / "host" / "rebuild_memory_index.sh"
                if default_wrapper.is_file():
                    reindex_cmd = f"bash {shlex.quote(str(default_wrapper))}"
            if reindex_cmd:
                reindex_result = run_reindex(reindex_cmd, store=store, state=state, workspace=workspace)
            else:
                reindex_result = {
                    "ran": False, "ok": False,
                    "error": "no index rebuild command found (set --reindex-cmd or ops/host/rebuild_memory_index.sh)",
                }

        report = {
            "run_id": run_id,
            "at": now.isoformat(timespec="seconds"),
            "dry_run": bool(args.dry_run),
            "store": str(store),
            "workspace": str(workspace),
            "limit": args.limit,
            "active_topics_before": initial_count,
            "active_topics_after": final_count,
            "candidates_total": len(work_items),
            "applied": applied,
            "kept": kept,
            "skipped": skipped,
            "needs_review": needs_review,
            "paused": paused,
            "restore_commit": restore_commit,
            "backup_dir": str(backup_dir) if (not args.dry_run and applied > 0) else None,
            "reindex": reindex_result,
            "needs": needs,
            "results": results,
        }
        if not args.dry_run:
            atomic_write(consolidate_dir / "last-run.json", json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return report
    finally:
        lock_handle.close()


def _execute_action(
    *,
    decision: dict,
    involved: dict[str, dict],
    store: Path,
    env: dict,
    allow_public: bool,
    backup_dir: Path,
) -> dict:
    action = decision["action"]
    for slug, info in involved.items():
        path = info["path"]
        if not path.is_file():
            raise ConsolidationError(f"topic disappeared after review: {slug}")
        current_sha = sha256_bytes(path.read_bytes())
        expected_sha = info.get("sha256")
        if expected_sha and current_sha != expected_sha:
            raise ConsolidationError(
                f"topic modified after review ({slug}: expected {expected_sha[:12]}, "
                f"got {current_sha[:12]}); refusing stale {action}"
            )
    if action == "merge":
        into = decision["into"]
        absorb = decision["absorb"]
        body = decision["merged_body"].rstrip()
        diff_notes = decision.get("diff_notes") or []
        absorb_sha = involved[absorb]["sha256"][:16]
        marker = f"<!-- consolidated-merge:{absorb} sha256:{absorb_sha} -->"
        if diff_notes and diff_notes != ["无新增差异"]:
            notes_block = "\n".join(f"- {note}" for note in diff_notes)
            if notes_block not in body and "合并差异记录" not in body:
                body = f"{body}\n\n### 合并差异记录（来自 `{absorb}`）\n\n{notes_block}"
        if marker not in body:
            body = f"{body}\n\n{marker}"
        body += "\n"
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md", delete=False) as stream:
            stream.write(body)
            body_file = stream.name
        try:
            cmd = [
                sys.executable, str(MEMORY_PY), "merge",
                "--into", into, "--absorb", absorb,
                "--summary", decision["merged_summary"],
                "--body-file", body_file,
                "--reason", decision["reason"],
                "--backup-dir", str(backup_dir),
                "--json",
            ]
            if involved[into]["status"] != "verified":
                cmd.append("--promote-verified")
            if allow_public:
                cmd.append("--allow-public")
            proc = subprocess.run(cmd, env=env, text=True, capture_output=True, timeout=60)
        finally:
            Path(body_file).unlink(missing_ok=True)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip().splitlines()
            raise ConsolidationError(f"memory.py merge failed: {detail[-1][:300] if detail else 'no output'}")
        try:
            return json.loads(proc.stdout)
        except ValueError:
            return {"stdout": proc.stdout.strip()[:300]}

    if action == "retire":
        slug = decision["slug"]
        cmd = [sys.executable, str(MEMORY_PY), "archive", slug, "--reason", decision["reason"]]
        if decision.get("redirect_to"):
            cmd += ["--redirect", decision["redirect_to"]]
        proc = subprocess.run(cmd, env=env, text=True, capture_output=True, timeout=60)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip().splitlines()
            raise ConsolidationError(f"memory.py archive failed: {detail[-1][:300] if detail else 'no output'}")
        return {"op": "archive", "slug": slug, "redirect_to": decision.get("redirect_to"),
                "stdout": proc.stdout.strip()[:300]}

    if action == "update":
        slug = decision["slug"]
        cmd = [sys.executable, str(MEMORY_PY), "update", slug]
        if decision.get("updated_summary"):
            cmd += ["--summary", decision["updated_summary"]]
        body_file = None
        if decision.get("updated_body"):
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md", delete=False) as stream:
                stream.write(decision["updated_body"].rstrip() + "\n")
                body_file = stream.name
            cmd += ["--body-file", body_file]
        try:
            proc = subprocess.run(cmd, env=env, text=True, capture_output=True, timeout=60)
        finally:
            if body_file:
                Path(body_file).unlink(missing_ok=True)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip().splitlines()
            raise ConsolidationError(f"memory.py update failed: {detail[-1][:300] if detail else 'no output'}")
        return {"op": "update", "slug": slug, "stdout": proc.stdout.strip()[:300]}

    raise ConsolidationError(f"unsupported action: {action}")


def render_summary(report: dict) -> str:
    mode = "DRY-RUN" if report["dry_run"] else "APPLIED"
    lines = [
        f"# Historical memory consolidation ({mode}) — {report['at']}",
        f"- store: `{report['store']}`",
        f"- active topics: {report['active_topics_before']} -> {report['active_topics_after']}",
        f"- candidates: {report['candidates_total']} (applied={report['applied']}, kept={report['kept']}, "
        f"skipped={report['skipped']}, needs_review={report['needs_review']}, limit={report['limit']})",
    ]
    if report.get("paused"):
        lines.append(f"- paused: `{report['paused']}`")
    if report.get("restore_commit"):
        lines.append(f"- rollback snapshot: `{report['restore_commit']}`")
    if report.get("backup_dir"):
        lines.append(f"- backup dir: `{report['backup_dir']}`")
    if report["reindex"].get("ran") or not report["reindex"].get("ok"):
        lines.append(f"- reindex: ok={report['reindex'].get('ok')} ({report['reindex'].get('error') or report['reindex'].get('stdout') or 'done'})")
    lines.append("")
    for row in report["results"]:
        slugs = " + ".join(row.get("resolved_slugs") or (row.get("candidate") or {}).get("slugs") or [])
        status = row.get("status", "?")
        cls = row.get("classification", "")
        reason = row.get("reason", "")
        lines.append(f"- [{status}] {slugs} ({cls}) — {reason}")
        dec = row.get("decision") or {}
        if dec.get("action") == "merge":
            lines.append(f"  into=`{dec['into']}` absorb=`{dec['absorb']}` summary={dec.get('merged_summary', '')}")
            if dec.get("diff_notes"):
                lines.append(f"  diff_notes={'; '.join(dec['diff_notes'])}")
    if report["needs"]:
        lines += ["", "## NEEDS"]
        for item in report["needs"]:
            lines.append(f"- {', '.join(item['slugs'])}: {item['reason']}")
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--store", type=Path, default=DEFAULT_STORE)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--workspace", type=Path, default=DEFAULT_WORKSPACE)
    parser.add_argument("--replay-file", type=Path, help="default: <workspace>/memory/.replay/candidates.json")
    parser.add_argument("--retire-file", type=Path, help="default: <state>/retirement-candidates.json")
    parser.add_argument("--refresh-candidates", action="store_true",
                        help="regenerate replay/retire candidates in-process before reviewing")
    parser.add_argument("--max-age-minutes", type=int, default=DEFAULT_MAX_AGE_MINUTES,
                        help="reject pre-generated candidate files older than this (default: 120)")
    parser.add_argument("--slug-prefix", help="restrict review to candidates whose slugs share this prefix")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT,
                        help=f"max mutations per run (default: {DEFAULT_LIMIT})")
    parser.add_argument("--min-confidence", type=float, default=DEFAULT_MIN_CONFIDENCE)
    parser.add_argument("--dry-run", action="store_true", help="judge and plan without mutating store or index")
    parser.add_argument("--allow-public", action="store_true",
                        help="allow mutating publish=public topics after review/attestation")
    parser.add_argument("--include-unused", action="store_true", default=DEFAULT_INCLUDE_UNUSED,
                        help="also judge retire.py zero-recall (`unused`) nominations with the LLM (default: off; nomination-only)")
    parser.add_argument("--llm-response", type=Path, help="fixture JSON replies for tests")
    parser.add_argument("--reindex-cmd", help="command to rebuild embedding index after mutations")
    parser.add_argument("--always-reindex", action="store_true", help="run reindex even if zero mutations applied")
    parser.add_argument("--no-reindex", action="store_true", help="skip vector index rebuild")
    parser.add_argument("--now", help="ISO timestamp for reproducible runs")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.workspace is None:
        parser.error("--workspace (or CLAWOCK_WORKSPACE) is required")
    if args.limit < 0:
        parser.error("--limit must be non-negative")
    try:
        report = run_consolidation(args)
    except (ConsolidationError, OSError, ValueError) as exc:
        print(f"consolidate: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_summary(report), end="")
    if report.get("paused"):
        print(f"consolidate: paused ({report['paused']})", file=sys.stderr)
        return 1
    if not report["reindex"].get("ok", True):
        print(f"consolidate: index rebuild failed: {report['reindex'].get('error') or report['reindex'].get('stderr')}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
