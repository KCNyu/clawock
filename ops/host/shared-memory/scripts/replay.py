#!/usr/bin/env python3
"""Nightly consolidation candidates from the shared store and recent agent work.

Reads the store, `memctl`'s ledger and recent task/session text, then writes **candidates
only** to `<workspace>/memory/.replay/` (a sibling of `memory/.dreams/`, gitignored). It
never edits the store, `MEMORY.md`, `DREAMS.md` or any public file, and it is not called
from `commit_dreaming.sh`.

Candidate kinds:
  duplicate-merge       two topics carry the same or near-identical body
  contradiction         overlapping topics disagree (stale/superseded/opposite markers)
  unused-high-salience  a high-salience topic has no recall and no recent mention

Near-duplicate recall no longer stops at a single cosine cut: pairs above the
embedding + lexical floors in `similarity.py` are ranked by cosine and at most
`--top-n` (default 25) of them become duplicate-merge candidates. The LLM judge in
`consolidate.py` then verifies assertion equivalence fail-closed, so a pair in the
0.86–0.872 grey zone is recalled and kept by the model, not silently dropped.

The report is a review queue, not a promotion: a person decides what to merge or rewrite.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recall  # noqa: E402
import similarity  # noqa: E402
from memory import split_frontmatter, current_body, lifecycle, topic_files  # noqa: E402

DEFAULT_STATE = Path(os.environ.get("SHARED_MEMORY_STATE", "~/.local/state/shared-memory")).expanduser()
MAX_PER_KIND = 20
# Top-N bound on duplicate-merge near-duplicate pairs, ranked by embedding cosine
# after the recall floors in similarity.py. Overridable per run with `--top-n` or
# the `SHARED_MEMORY_RECALL_TOP_N` environment variable.
RECALL_TOP_N = 25
MIN_BODY_CHARS = 80
NEAR_DUPLICATE = 0.85
CONTRADICTION_OVERLAP = 0.35
MAX_SESSION_FILES = 25
MAX_FILE_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024

POSITIVE_EN = {"must", "always", "enable", "enabled", "on", "allow", "allowed", "required"}
NEGATIVE_EN = {"never", "off", "disable", "disabled", "forbid", "forbidden", "prohibited"}
POSITIVE_HAN = {"必须", "一律", "启用", "开启", "允许", "只能"}
NEGATIVE_HAN = {"不要", "禁止", "禁用", "关闭", "不能", "不再", "已删", "退役"}
HAN = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"


def now_from(value: str | None) -> dt.datetime:
    if not value:
        return dt.datetime.now(dt.timezone.utc).astimezone()
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def parse_day(value: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat((value or "")[:10])
    except ValueError:
        return None


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def load_topics(store: Path) -> dict[str, dict]:
    topics: dict[str, dict] = {}
    for path in topic_files(store):
        if path.name == "MEMORY.md":
            continue
        raw = path.read_bytes()
        text = raw.decode("utf-8")
        try:
            parsed = split_frontmatter(text)
        except ValueError:
            continue
        if parsed is None:
            continue
        fields, meta, body = parsed
        if lifecycle(fields, meta) != "active":
            continue
        body = current_body(body)
        topics[path.stem] = {
            "slug": path.stem,
            "text": text,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "meta": meta,
            "fields": fields,
            "body": body,
        }
    return topics


def store_digest(topics: dict[str, dict]) -> str:
    """Stable digest of active topic slugs and file contents for candidate freshness checks."""
    h = hashlib.sha256()
    for slug in sorted(topics):
        h.update(slug.encode("utf-8"))
        h.update(b"\0")
        h.update(hashlib.sha256(topics[slug]["text"].encode("utf-8")).digest())
    return h.hexdigest()[:24]


def normalized_body(body: str) -> str:
    return similarity.normalized_body(body)


def tokens(text: str) -> set[str]:
    return similarity.tokens(text)


def jaccard(a: set[str], b: set[str]) -> float:
    return similarity.jaccard(a, b)


def polarity(text: str) -> tuple[bool, bool]:
    low = text.lower()
    pos = any(marker in low for marker in POSITIVE_HAN) or any(
        re.search(rf"\b{re.escape(marker)}\b", low) for marker in POSITIVE_EN)
    neg = any(marker in low for marker in NEGATIVE_HAN) or any(
        re.search(rf"\b{re.escape(marker)}\b", low) for marker in NEGATIVE_EN)
    return pos, neg


def read_head(path: Path) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            return handle.read(MAX_FILE_BYTES)
    except OSError:
        return ""


def recent_files(root: Path, suffix: str, now: dt.datetime, days: int, limit: int) -> list[Path]:
    if not root.is_dir():
        return []
    cutoff = now.timestamp() - days * 86400
    found = []
    for path in root.rglob(f"*{suffix}"):
        try:
            if path.is_file() and path.stat().st_mtime >= cutoff:
                found.append(path)
        except OSError:
            continue
    found.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return found[:limit]


def collect_text(state: Path, now: dt.datetime, days: int) -> dict:
    """Recent task results and agent session text, bounded by count and bytes."""
    log_dir = Path(os.environ.get("AGENT_DISPATCH_LOG_DIR", Path.home() / "logs" / "agent-dispatch"))
    roots = [(log_dir, "result.env"), (log_dir, "runner-summary.txt")]
    if os.environ.get("SHARED_MEMORY_REPLAY_SESSIONS", "1").lower() not in ("0", "off", "false"):
        roots += [
            (Path.home() / ".codex" / "sessions", ".jsonl"),
            (Path.home() / ".claude" / "projects" / ("-" + str(Path.home()).replace("/", "-").lstrip("-")), ".jsonl"),
        ]
    texts: list[tuple[str, str]] = []
    used = 0
    for root, suffix in roots:
        for path in recent_files(root, suffix, now, days, MAX_SESSION_FILES):
            if used >= MAX_TOTAL_BYTES:
                break
            text = read_head(path)
            if not text:
                continue
            used += len(text.encode("utf-8"))
            texts.append((str(path), text))
    ledger = state / "ledger.jsonl"
    entries = []
    if ledger.is_file():
        for line in ledger.read_text(encoding="utf-8", errors="ignore").splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                entries.append(entry)
    return {
        "texts": texts,
        "ledger": entries,
        "sources": {
            "task_or_session_files": len(texts),
            "ledger_entries": len(entries),
            "bytes_read": used,
        },
    }


def mentions(topics: dict[str, dict], texts: list[tuple[str, str]]) -> dict[str, int]:
    counts = {slug: 0 for slug in topics}
    for _, text in texts:
        low = text.lower()
        for slug in topics:
            counts[slug] += low.count(slug.lower())
    return counts


def guarded(topic: dict) -> list[str]:
    reasons = []
    meta = topic["meta"]
    if (meta.get("status") or "") == "verified":
        reasons.append("verified")
    if (meta.get("publish") or "") == "public":
        reasons.append("publish:public")
    if (meta.get("scope") or "") in ("persona", "memory"):
        reasons.append(f"scope:{meta.get('scope')}")
    return reasons


def _is_kept_decision(decisions_dir: Path, kind: str, slugs: list[str], topics: dict[str, dict]) -> bool:
    """Return True only when an exact content-hash-bound `status == 'kept'` receipt exists."""
    if not decisions_dir.is_dir() or not slugs:
        return False
    hashes = {slug: topics[slug].get("sha256", "") for slug in slugs if slug in topics}
    if len(hashes) != len(set(slugs)) or any(not digest for digest in hashes.values()):
        return False
    key = similarity.candidate_idempotency_key(kind, hashes)
    receipt_path = decisions_dir / f"{key}.json"
    if not receipt_path.is_file():
        return False
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(receipt, dict) or receipt.get("status") != "kept":
        return False
    before = receipt.get("before_sha256")
    if not isinstance(before, dict):
        return False
    return all(before.get(slug) == digest for slug, digest in hashes.items())


def env_top_n() -> int:
    """SHARED_MEMORY_RECALL_TOP_N override for the nightly pair cap (fail-closed on garbage)."""
    raw = (os.environ.get("SHARED_MEMORY_RECALL_TOP_N") or "").strip()
    if raw:
        try:
            value = int(raw)
            if value >= 1:
                return value
        except ValueError:
            pass
    return RECALL_TOP_N


def build_candidates(store: Path, state: Path, now: dt.datetime, days: int,
                     max_per_kind: int = MAX_PER_KIND, *, include_kept: bool = False,
                     top_n: int | None = None) -> dict:
    if top_n is None:
        top_n = env_top_n()
    topics = load_topics(store)
    collected = collect_text(state, now, days)
    recent_mentions = mentions(topics, collected["texts"])
    rows = recall.events()
    stats = recall.build_stats(rows, now=now)
    window_start = now - dt.timedelta(days=30)
    window_counts: dict[str, int] = {}
    for event in rows:
        stamp = recall._parse(event["ts"])
        if stamp is None or stamp < window_start:
            continue
        for slug in event["topics"]:
            window_counts[slug] = window_counts.get(slug, 0) + 1

    duplicates: list[dict] = []
    bodies = {slug: normalized_body(topic["body"]) for slug, topic in topics.items()}
    tokens_by = {slug: tokens(body) for slug, body in bodies.items()}
    combined_tokens_by = {slug: similarity.topic_combined_tokens(topic) for slug, topic in topics.items()}
    embeddings = similarity.load_topic_embeddings()
    exact: dict[str, list[str]] = {}
    for slug, body in bodies.items():
        if len(body) >= MIN_BODY_CHARS:
            exact.setdefault(body, []).append(slug)
    for group in exact.values():
        if len(group) < 2:
            continue
        group.sort()
        duplicates.append({
            "kind": "duplicate-merge",
            "slugs": group,
            "reason": f"identical normalized body ({len(bodies[group[0]])} chars)",
            "similarity": 1.0,
            "signal": "exact_body",
            "manual_only": any(guarded(topics[slug]) for slug in group),
        })
    seen = {frozenset(item["slugs"]) for item in duplicates}
    slugs = sorted(topics)
    near_dups: list[dict] = []

    # Precompute vectorized cosine matrix once when numpy is available (O(N^2*D) BLAS
    # vs pure-Python dot loops: >1000x faster on 600+ topics with identical scores).
    np_mod = getattr(similarity, "_np", None)
    emb_index: dict[str, int] = {}
    cos_matrix = None
    if np_mod is not None and embeddings:
        emb_slugs = [s for s in slugs if s in embeddings and embeddings[s]]
        if len(emb_slugs) >= 2:
            dims = {len(embeddings[s]) for s in emb_slugs}
            if len(dims) == 1:
                mat = np_mod.asarray([embeddings[s] for s in emb_slugs], dtype=np_mod.float64)
                cos_matrix = mat @ mat.T
                emb_index = {s: idx for idx, s in enumerate(emb_slugs)}

    # Group by (publish, type, scope) to skip incompatible cross-bucket pairs immediately
    # while still matching topics with an empty type or scope against compatible buckets.
    non_empty_slugs = [s for s in slugs if bodies[s]]
    pub_groups: dict[str, list[str]] = {}
    topic_type: dict[str, str] = {}
    topic_scope: dict[str, str] = {}
    for s in non_empty_slugs:
        meta = topics[s]["meta"]
        pub = meta.get("publish") or "private"
        topic_type[s] = meta.get("type") or ""
        topic_scope[s] = meta.get("scope") or ""
        pub_groups.setdefault(pub, []).append(s)

    comb_lens = {s: len(combined_tokens_by[s]) for s in non_empty_slugs}
    body_lens = {s: len(tokens_by[s]) for s in non_empty_slugs}
    cos_floor = similarity.EMBED_COSINE_RECALL
    lex_floor = similarity.EMBED_LEXICAL_FLOOR
    fallback_floor = similarity.LEXICAL_FALLBACK_JACCARD

    for group_slugs in pub_groups.values():
        exact_buckets: dict[tuple[str, str], list[str]] = {}
        wildcards: list[str] = []
        for s in group_slugs:
            t, sc = topic_type[s], topic_scope[s]
            if t and sc:
                exact_buckets.setdefault((t, sc), []).append(s)
            else:
                wildcards.append(s)

        candidate_pairs: list[tuple[str, str]] = []
        for bucket in exact_buckets.values():
            n_b = len(bucket)
            for i in range(n_b):
                left = bucket[i]
                for j in range(i + 1, n_b):
                    candidate_pairs.append((left, bucket[j]))
        if wildcards:
            w_set = set(wildcards)
            for left in wildcards:
                lt, lsc = topic_type[left], topic_scope[left]
                for right in group_slugs:
                    if right == left:
                        continue
                    if right in w_set and left > right:
                        continue
                    rt, rsc = topic_type[right], topic_scope[right]
                    if lt and rt and lt != rt:
                        continue
                    if lsc and rsc and lsc != rsc:
                        continue
                    a_s, b_s = (left, right) if left < right else (right, left)
                    candidate_pairs.append((a_s, b_s))

        for left, right in candidate_pairs:
            pair = frozenset((left, right))
            if pair in seen:
                continue
            if cos_matrix is not None:
                li = emb_index.get(left)
                ri = emb_index.get(right)
                cos_val = float(cos_matrix[li, ri]) if (li is not None and ri is not None) else 0.0
            else:
                lvec = embeddings.get(left)
                rvec = embeddings.get(right)
                cos_val = similarity.cosine(lvec, rvec) if (lvec and rvec) else 0.0

            # Fast exact upper-bound reject before allocating dicts/set intersections.
            lc, rc = comb_lens[left], comb_lens[right]
            lex_ub = (lc / rc if lc <= rc else rc / lc) if (lc and rc) else 0.0
            if not (cos_val >= cos_floor and lex_ub >= lex_floor):
                if lex_ub < fallback_floor:
                    lb_l, rb_l = body_lens[left], body_lens[right]
                    body_ub = (lb_l / rb_l if lb_l <= rb_l else rb_l / lb_l) if (lb_l and rb_l) else 0.0
                    if body_ub < fallback_floor:
                        continue

            sig = similarity.pair_candidate_signal(
                topics[left], topics[right],
                embeddings=embeddings,
                left_tokens=combined_tokens_by[left],
                right_tokens=combined_tokens_by[right],
                left_body_norm=bodies[left],
                right_body_norm=bodies[right],
                left_body_tokens=tokens_by[left],
                right_body_tokens=tokens_by[right],
                precomputed_cosine=cos_val,
            )
            if sig is not None:
                near_dups.append({
                    "kind": "duplicate-merge",
                    "slugs": [left, right],
                    "reason": sig["reason"],
                    "similarity": sig["similarity"],
                    "signal": sig["signal"],
                    "cosine": sig.get("cosine"),
                    "lexical_jaccard": sig.get("lexical_jaccard"),
                    "body_jaccard": sig.get("body_jaccard"),
                    "publish": topics[left]["meta"].get("publish") or "private",
                    "manual_only": guarded(topics[left]) + guarded(topics[right]) != [],
                })
                seen.add(pair)
    # Surface actionable private duplicates ahead of public/manual-only pairs so
    # public dreaming lessons never crowd private duplicates out of the nightly cap,
    # then rank by embedding cosine (pairs without an embedding vector go last) and
    # keep only the top N unreviewed pairs: previously kept pairs are filtered BEFORE
    # applying top_n so reviewed pairs cannot starve unreviewed near-duplicates.
    def _pair_order(row: dict) -> tuple:
        cosine = row.get("cosine")
        cosine_value = cosine if isinstance(cosine, (int, float)) else -1.0
        return (row.get("publish") == "public", -cosine_value, -row["similarity"], row["slugs"])

    near_dups.sort(key=_pair_order)

    polarities = {slug: polarity(topics[slug]["body"]) for slug in slugs}
    superseded_of = {slug: (topics[slug]["meta"].get("superseded_by") or "").removesuffix(".md") for slug in slugs}
    stale_of = {slug: topics[slug]["meta"].get("status") == "stale" for slug in slugs}
    tok_lens = {slug: len(tokens_by[slug]) for slug in slugs}
    contradictions: list[dict] = []
    for i, left in enumerate(slugs):
        la = tok_lens[left]
        if not la:
            continue
        apos, aneg = polarities[left]
        lsup = superseded_of[left]
        lstale = stale_of[left]
        ltoks = tokens_by[left]
        a = topics[left]
        for right in slugs[i + 1:]:
            lb = tok_lens[right]
            if not lb:
                continue
            superseded = (lsup == right or superseded_of[right] == left)
            stale_pair = (lstale != stale_of[right])
            bpos, bneg = polarities[right]
            opposite = (apos and bneg) or (aneg and bpos)
            if not (superseded or stale_pair or opposite):
                continue
            if (la if la < lb else lb) < CONTRADICTION_OVERLAP * (lb if la < lb else la):
                continue
            score = jaccard(ltoks, tokens_by[right])
            if score < CONTRADICTION_OVERLAP:
                continue
            b = topics[right]
            reason = ("superseded_by link" if superseded else
                      "one side is stale and the bodies overlap" if stale_pair else
                      "opposite policy markers in overlapping bodies")
            contradictions.append({
                "kind": "contradiction",
                "slugs": [left, right],
                "reason": f"{reason} (Jaccard {score:.2f})",
                "similarity": round(score, 3),
                "manual_only": guarded(a) + guarded(b) != [],
            })

    unused: list[dict] = []
    # Missing observations are not evidence of thirty days without use. Match
    # the retirement report's conservative history floor before nominating.
    usage_observed = stats["coverage"]["days"] >= 30
    for slug, topic in sorted(topics.items()):
        if not usage_observed:
            continue
        if (topic["meta"].get("salience") or "") != "high":
            continue
        updated = parse_day(topic["meta"].get("updated"))
        age = (now.date() - updated).days if updated else None
        if age is None or age < 30:
            continue
        if window_counts.get(slug, 0) or recent_mentions.get(slug, 0):
            continue
        item = stats["topics"].get(slug, {})
        unused.append({
            "kind": "unused-high-salience",
            "slugs": [slug],
            "reason": f"salience=high, {age}d old, zero recalls in 30d, no recent task/session mention",
            "last_recalled": item.get("last_recalled"),
            "count": item.get("count", 0),
            "manual_only": bool(guarded(topic)),
        })

    decisions_dir = state / "consolidation" / "decisions"
    suppressed_kept = {
        "duplicate-merge": 0,
        "contradiction": 0,
        "unused-high-salience": 0,
    }
    if not include_kept and decisions_dir.is_dir():
        def _keep_row(row: dict) -> bool:
            kind = row["kind"]
            row_slugs = row["slugs"]
            if _is_kept_decision(decisions_dir, kind, row_slugs, topics):
                suppressed_kept[kind] += 1
                return False
            if kind == "duplicate-merge" and len(row_slugs) > 2:
                anchor = row_slugs[0]
                if all(_is_kept_decision(decisions_dir, kind, [anchor, other], topics) for other in row_slugs[1:]):
                    suppressed_kept[kind] += 1
                    return False
            return True

        duplicates = [row for row in duplicates if _keep_row(row)]
        unreviewed_near_dups = [row for row in near_dups if _keep_row(row)]
        duplicates.extend(unreviewed_near_dups[:top_n])
        contradictions = [row for row in contradictions if _keep_row(row)]
    else:
        duplicates.extend(near_dups[:top_n])

    def capped(rows_: list[dict]) -> list[dict]:
        return rows_[:max_per_kind]

    # duplicate-merge pairs are already bounded by top-N above (exact-body groups
    # ride along, they are rare); contradiction and unused keep the per-kind cap.
    all_candidates = duplicates + capped(contradictions) + capped(unused)
    counts = {
        "duplicate-merge": len(duplicates),
        "contradiction": len(contradictions),
        "unused-high-salience": len(unused),
    }
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "store": str(store),
        "store_digest": store_digest(topics),
        "embeddings_loaded": len(embeddings),
        "window_days": days,
        "recall": {
            "cosine_floor": similarity.EMBED_COSINE_RECALL,
            "lexical_floor": similarity.EMBED_LEXICAL_FLOOR,
            "top_n": top_n,
            "near_duplicate_pairs_seen": len(near_dups),
        },
        "sources": collected["sources"],
        "counts": counts,
        "suppressed_kept": suppressed_kept,
        "shown": {kind: len([row for row in all_candidates if row["kind"] == kind])
                  for kind in counts},
        "candidates": all_candidates,
        "notes": [
            "Review queue only; nothing here is promoted or written to the store.",
            "duplicate-merge and contradiction rows need review; manual_only marks public/verified/persona/memory topics.",
            f"duplicate-merge recall: embedding cosine >= {similarity.EMBED_COSINE_RECALL} and "
            f"lexical Jaccard >= {similarity.EMBED_LEXICAL_FLOOR}, ranked by cosine, top {top_n} pairs "
            f"({len(near_dups)} pairs passed the floors); the LLM judge decides merge vs keep fail-closed.",
        ],
    }


def render_markdown(report: dict) -> str:
    lines = [
        "# Shared-memory replay candidates",
        "",
        f"Generated {report['generated_at']} from `{report['store']}`.",
        "Review only: this report never edits the store, `MEMORY.md` or `DREAMS.md`.",
        "",
        f"- recent task/session files read: {report['sources']['task_or_session_files']}",
        f"- `memctl` ledger entries read: {report['sources']['ledger_entries']}",
    ]
    suppressed = report.get("suppressed_kept") or {}
    suppressed_total = sum(int(v or 0) for v in suppressed.values())
    if suppressed_total > 0:
        detail = ", ".join(f"{k}={v}" for k, v in suppressed.items() if v)
        lines.append(f"- suppressed previously kept candidates (unchanged SHA-256): {suppressed_total} ({detail})")
    recall = report.get("recall") or {}
    if recall:
        lines.append(
            f"- duplicate-merge recall: cosine >= {recall.get('cosine_floor')}, lexical Jaccard >= "
            f"{recall.get('lexical_floor')}, top {recall.get('top_n')} pairs by cosine "
            f"({recall.get('near_duplicate_pairs_seen')} pairs passed the floors; the LLM judge decides merge vs keep)"
        )
    lines.append("")
    for kind in ("duplicate-merge", "contradiction", "unused-high-salience"):
        rows = [row for row in report["candidates"] if row["kind"] == kind]
        total = report["counts"][kind]
        lines += [f"## {kind}: {total}", ""]
        if not rows:
            lines += ["None.", ""]
            continue
        for row in rows:
            slugs = " + ".join(f"`{slug}`" for slug in row["slugs"])
            note = " (manual-only)" if row.get("manual_only") else ""
            lines.append(f"- {slugs} — {row['reason']}{note}")
        if total > len(rows):
            lines.append(f"- … {total - len(rows)} more; raise `--max-per-kind` for the full set")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_report(report: dict, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    for path, text in ((out / "candidates.json", json.dumps(report, ensure_ascii=False, indent=2) + "\n"),
                       (out / "report.md", render_markdown(report))):
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--store", type=Path,
                        default=Path(os.environ.get("SHARED_MEMORY_DIR", "~/.shared-memory")).expanduser())
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--workspace", type=Path,
                        default=Path(os.environ["CLAWOCK_WORKSPACE"]).expanduser()
                        if os.environ.get("CLAWOCK_WORKSPACE") else None)
    parser.add_argument("--out", type=Path, help="default: <workspace>/memory/.replay")
    parser.add_argument("--days", type=int, default=14, help="task/session lookback")
    parser.add_argument("--now", help="ISO timestamp for a reproducible report")
    parser.add_argument("--max-per-kind", type=int, default=MAX_PER_KIND,
                        help="cap contradiction/unused rows per kind "
                             "(duplicate pairs are capped by --top-n instead)")
    parser.add_argument("--top-n", type=int, default=env_top_n(),
                        help="top near-duplicate pairs by embedding cosine "
                             f"(default: {RECALL_TOP_N}; env SHARED_MEMORY_RECALL_TOP_N)")
    parser.add_argument("--include-kept", action="store_true",
                        help="include candidates already bound to a matching kept decision receipt")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.workspace is None:
        parser.error("--workspace (or CLAWOCK_WORKSPACE) is required")
    now = now_from(args.now)
    if args.top_n < 1:
        parser.error("--top-n must be positive")
    old_state = os.environ.get("SHARED_MEMORY_STATE")
    os.environ["SHARED_MEMORY_STATE"] = str(args.state)
    try:
        report = build_candidates(
            args.store, args.state, now, args.days, args.max_per_kind,
            include_kept=args.include_kept,
            top_n=args.top_n,
        )
        report["workspace"] = str(args.workspace)
    finally:
        if old_state is None:
            os.environ.pop("SHARED_MEMORY_STATE", None)
        else:
            os.environ["SHARED_MEMORY_STATE"] = old_state
    out = args.out or (args.workspace / "memory" / ".replay")
    write_report(report, out)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report), end="")
        print(f"# wrote {out / 'candidates.json'} and {out / 'report.md'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
