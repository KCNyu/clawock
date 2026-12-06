#!/usr/bin/env python3
"""Calibrated lexical + embedding similarity helpers for shared-memory deduplication.

Single owner shared by `replay.py` (Pass-1 candidate recall), `intake.py` (write-side
exact/near-duplicate detection) and `consolidate.py` (two-stage assertion reconciliation).

Calibration notes (measured on the 381-topic live store + 9 agy feedback topics):
  - Body-only Jaccard peaks at 0.559 across all 70k+ pairs; real duplicates sit in
    0.15–0.34, making the old 0.85 body-Jaccard threshold unreachable.
  - Embedding cosine (embeddinggemma-300m in OpenClaw sqlite) combined with 2-gram
    slug+description+body Jaccard separates the 9 agy duplicates cleanly:
      * positive pairs: cosine in [0.888, 0.957], lexical Jaccard in [0.154, 0.326]
      * negative pairs: cosine in [0.772, 0.872], lexical Jaccard in [0.034, 0.094]
  - Pass 1 is recall-oriented and bounded by same (type, scope, publish); Pass 2
    (`consolidate.py`) uses `MEMORY_LLM_MODEL` to verify assertion equivalence before
    any store mutation.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import sqlite3

HAN = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
MIN_EXACT_BODY_CHARS = 80

# Pass-1 nightly candidate recall thresholds (same type + scope + publish).
EMBED_COSINE_RECALL = 0.88
EMBED_LEXICAL_FLOOR = 0.15
LEXICAL_FALLBACK_JACCARD = 0.22

# Write-side intake three-way thresholds (exact_duplicate / near_duplicate / distinct).
INTAKE_EXACT_COVERAGE = 0.65
INTAKE_EXACT_JACCARD = 0.15
INTAKE_NEAR_JACCARD = 0.18
INTAKE_NEAR_COVERAGE = 0.24
INTAKE_SHORT_COVERAGE = 0.45
INTAKE_SHORT_JACCARD = 0.09

# Optional override for the vector embedding SQLite database; when unset, discovered
# from the skill's `wiring.json` context root without hardcoding a runtime path here.
WIRING_PATH = Path(__file__).resolve().parent.parent / "wiring.json"


def _discover_embedding_db() -> Path | None:
    wiring_file = Path(os.environ.get("SHARED_MEMORY_WIRING") or WIRING_PATH).expanduser()
    if not wiring_file.is_file():
        return None
    try:
        wiring = json.loads(wiring_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    contexts = wiring.get("contexts") if isinstance(wiring, dict) else None
    if not isinstance(contexts, dict):
        return None
    for row in contexts.values():
        if not isinstance(row, dict) or not isinstance(row.get("cwd"), str):
            continue
        runtime_root = Path(row["cwd"]).expanduser().parent
        agent_dir = runtime_root / "agents" / "main" / "agent"
        if agent_dir.is_dir():
            for candidate in sorted(agent_dir.glob("*.sqlite")):
                if candidate.is_file():
                    return candidate
    return None


def normalized_body(body: str) -> str:
    text = re.sub(r"\A\s*#\s+[^\n]*\n+", "", body or "")
    text = re.sub(r"<!--[\s\S]*?-->", " ", text)
    return re.sub(r"\s+", " ", text.lower()).strip()


def tokens(text: str) -> set[str]:
    """Extract Latin identifiers (>=2 chars, plus hyphen/dot parts) and Han 2-grams."""
    low = (text or "").lower()
    latin = set(re.findall(r"[a-z0-9][a-z0-9_+.-]{1,}", low))
    extra: set[str] = set()
    for word in latin:
        for part in re.split(r"[-_./+]+", word):
            if len(part) >= 2:
                extra.add(part)
    grams: set[str] = set()
    for run in re.findall(f"[{HAN}]+", low):
        if len(run) == 1:
            grams.add(run)
        else:
            grams.update(run[i:i + 2] for i in range(len(run) - 1))
    return latin | extra | grams


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def coverage(wanted: set[str], have: set[str]) -> float:
    if not wanted or not have:
        return 0.0
    return len(wanted & have) / len(wanted)


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm > 0 else vec


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


def load_topic_embeddings(db_path: Path | None = None) -> dict[str, list[float]]:
    """Read L2-normalized per-topic embeddings from the vector index sqlite (read-only).

    Returns `{}` when the database is unavailable or disabled, so lexical fallback and
    hermetic unit tests never fail.
    """
    if db_path is None:
        env_val = os.environ.get("SHARED_MEMORY_EMBEDDING_DB")
        if env_val is not None:
            if not env_val.strip():
                return {}
            db_path = Path(env_val).expanduser()
        else:
            db_path = _discover_embedding_db()
    if db_path is None or not db_path.is_file():
        return {}
    by_slug: dict[str, list[list[float]]] = {}
    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=2.0)
        try:
            rows = conn.execute(
                "SELECT path, embedding FROM memory_index_chunks "
                "WHERE source = 'memory' AND path LIKE '%/shared-memory-vector/%'"
            ).fetchall()
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return {}
    for raw_path, raw_emb in rows:
        if not raw_path or not raw_emb:
            continue
        slug = Path(str(raw_path)).stem
        try:
            vec = json.loads(raw_emb) if isinstance(raw_emb, str) else list(raw_emb)
        except (ValueError, TypeError):
            continue
        if isinstance(vec, list) and vec and all(isinstance(x, (int, float)) for x in vec):
            by_slug.setdefault(slug, []).append([float(x) for x in vec])
    out: dict[str, list[float]] = {}
    for slug, vecs in by_slug.items():
        dim = len(vecs[0])
        same_dim = [v for v in vecs if len(v) == dim]
        if not same_dim:
            continue
        mean = [sum(col) / len(same_dim) for col in zip(*same_dim)]
        out[slug] = _l2_normalize(mean)
    return out


def topic_combined_tokens(topic: dict) -> set[str]:
    slug = topic.get("slug", "")
    desc = topic.get("description") or (topic.get("fields") or {}).get("description", "")
    body = topic.get("body", "")
    return tokens(f"{slug.replace('-', ' ')} {desc} {body}")


def pair_candidate_signal(
    left: dict,
    right: dict,
    *,
    embeddings: dict[str, list[float]] | None = None,
    left_tokens: set[str] | None = None,
    right_tokens: set[str] | None = None,
    left_body_norm: str | None = None,
    right_body_norm: str | None = None,
) -> dict | None:
    """Return Pass-1 duplicate/near-duplicate recall signal or None."""
    lmeta = left.get("meta") or {}
    rmeta = right.get("meta") or {}
    ltype = lmeta.get("type") or left.get("type") or ""
    rtype = rmeta.get("type") or right.get("type") or ""
    lscope = lmeta.get("scope") or left.get("scope") or ""
    rscope = rmeta.get("scope") or right.get("scope") or ""
    lpub = lmeta.get("publish") or left.get("publish") or "private"
    rpub = rmeta.get("publish") or right.get("publish") or "private"

    # Never propose cross-type, cross-scope, or cross-publish merges.
    if ltype and rtype and ltype != rtype:
        return None
    if lscope and rscope and lscope != rscope:
        return None
    if lpub != rpub:
        return None

    lb = left_body_norm if left_body_norm is not None else normalized_body(left.get("body", ""))
    rb = right_body_norm if right_body_norm is not None else normalized_body(right.get("body", ""))
    if not lb or not rb:
        return None
    if lb == rb and len(lb) >= MIN_EXACT_BODY_CHARS:
        return {
            "signal": "exact_body",
            "similarity": 1.0,
            "cosine": 1.0,
            "lexical_jaccard": 1.0,
            "body_jaccard": 1.0,
            "reason": f"identical normalized body ({len(lb)} chars)",
        }

    lt = left_tokens if left_tokens is not None else topic_combined_tokens(left)
    rt = right_tokens if right_tokens is not None else topic_combined_tokens(right)
    lex_jac = jaccard(lt, rt)
    body_jac = jaccard(tokens(lb), tokens(rb))

    emb_map = embeddings or {}
    lvec = emb_map.get(left.get("slug", ""))
    rvec = emb_map.get(right.get("slug", ""))
    cos_score = cosine(lvec, rvec) if lvec and rvec else 0.0

    if cos_score >= EMBED_COSINE_RECALL and lex_jac >= EMBED_LEXICAL_FLOOR:
        return {
            "signal": "embedding+lexical",
            "similarity": round(cos_score, 3),
            "cosine": round(cos_score, 3),
            "lexical_jaccard": round(lex_jac, 3),
            "body_jaccard": round(body_jac, 3),
            "reason": f"near-duplicate candidate (cosine {cos_score:.3f}, lexical Jaccard {lex_jac:.3f})",
        }
    if lex_jac >= LEXICAL_FALLBACK_JACCARD or body_jac >= LEXICAL_FALLBACK_JACCARD:
        best_lex = max(lex_jac, body_jac)
        return {
            "signal": "lexical_fallback",
            "similarity": round(best_lex, 3),
            "cosine": round(cos_score, 3) if cos_score else None,
            "lexical_jaccard": round(lex_jac, 3),
            "body_jaccard": round(body_jac, 3),
            "reason": f"near-duplicate candidate (lexical Jaccard {lex_jac:.3f}, body Jaccard {body_jac:.3f})",
        }
    return None


def match_existing_topic(
    slug: str,
    summary: str,
    conclusion: str,
    topics: list[dict],
    *,
    suggested: str | None = None,
    scope: str | None = None,
    aliases: dict[str, str] | None = None,
) -> dict | None:
    """Classify an incoming topic against existing active topics.

    Returns None when truly distinct, or a dict with:
      - classification: 'exact_duplicate' | 'near_duplicate'
      - slug: matched existing topic slug
      - reason: explanation with metric values
      - coverage / jaccard: measured scores
    """
    by_slug = {topic["slug"]: topic for topic in topics}
    alias_map = aliases or {}

    if suggested:
        target = suggested if suggested in by_slug else alias_map.get(suggested)
        if target and target in by_slug:
            return {
                "classification": "exact_duplicate",
                "slug": target,
                "reason": "matched curator existing_topic",
                "coverage": 1.0,
                "jaccard": 1.0,
            }

    wanted_text = f"{summary} {conclusion}".strip()
    wanted = tokens(wanted_text)
    wanted_full = tokens(f"{slug.replace('-', ' ')} {wanted_text}")
    norm_conclusion = normalized_body(conclusion)
    norm_summary = normalized_body(summary)

    # 1. Exact slug or alias hit.
    direct_slug = slug if slug in by_slug else alias_map.get(slug)
    if direct_slug and direct_slug in by_slug:
        existing = by_slug[direct_slug]
        have = tokens(f"{existing['slug']} {existing.get('description', '')} {existing.get('body', '')} {existing.get('tags', '')}")
        cov = coverage(wanted, have)
        jac = jaccard(wanted_full, tokens(f"{existing['slug']} {existing.get('description', '')} {existing.get('body', '')}"))
        existing_body_norm = normalized_body(existing.get("body", ""))
        if (norm_conclusion and norm_conclusion in existing_body_norm) or cov >= INTAKE_EXACT_COVERAGE:
            return {
                "classification": "exact_duplicate",
                "slug": direct_slug,
                "reason": f"same slug/alias already covers conclusion (cov={cov:.3f}, jac={jac:.3f})",
                "coverage": round(cov, 3),
                "jaccard": round(jac, 3),
            }
        return {
            "classification": "near_duplicate",
            "slug": direct_slug,
            "reason": f"same slug/alias with new details (cov={cov:.3f}, jac={jac:.3f})",
            "coverage": round(cov, 3),
            "jaccard": round(jac, 3),
        }

    if not wanted:
        return None

    # 2. Exact normalized description or conclusion substring match.
    for topic in topics:
        tscope = topic.get("scope") or ""
        if scope and tscope and tscope != scope:
            continue
        desc_norm = normalized_body(topic.get("description", ""))
        body_norm = normalized_body(topic.get("body", ""))
        if norm_conclusion and len(norm_conclusion) >= 16 and norm_conclusion in body_norm:
            return {
                "classification": "exact_duplicate",
                "slug": topic["slug"],
                "reason": "conclusion already present in existing body",
                "coverage": 1.0,
                "jaccard": 1.0,
            }
        if norm_summary and len(norm_summary) >= 12 and norm_summary == desc_norm:
            have = tokens(f"{topic['slug']} {topic.get('description', '')} {topic.get('body', '')} {topic.get('tags', '')}")
            cov = coverage(wanted, have)
            jac = jaccard(wanted_full, tokens(f"{topic['slug']} {topic.get('description', '')} {topic.get('body', '')}"))
            cls = "exact_duplicate" if cov >= INTAKE_EXACT_COVERAGE else "near_duplicate"
            return {
                "classification": cls,
                "slug": topic["slug"],
                "reason": f"identical description (cov={cov:.3f}, jac={jac:.3f})",
                "coverage": round(cov, 3),
                "jaccard": round(jac, 3),
            }

    # 3. Lexical coverage + Jaccard over slug + description + body + tags.
    best_exact: tuple[float, float, str] = (0.0, 0.0, "")
    best_near: tuple[float, float, str] = (0.0, 0.0, "")
    for topic in topics:
        tscope = topic.get("scope") or ""
        if scope and tscope and tscope != scope:
            continue
        have_full = tokens(f"{topic['slug']} {topic.get('description', '')} {topic.get('body', '')} {topic.get('tags', '')}")
        have_core = tokens(f"{topic['slug']} {topic.get('description', '')} {topic.get('body', '')}")
        cov = coverage(wanted, have_full)
        jac = jaccard(wanted_full, have_core)
        desc_cov = coverage(tokens(conclusion), tokens(f"{topic.get('description', '')} {topic.get('tags', '')}"))
        if (cov >= INTAKE_EXACT_COVERAGE and jac >= INTAKE_EXACT_JACCARD) or desc_cov >= INTAKE_EXACT_COVERAGE:
            if (cov, jac) > (best_exact[0], best_exact[1]):
                best_exact = (cov, jac, topic["slug"])
        elif (jac >= INTAKE_NEAR_JACCARD and cov >= INTAKE_NEAR_COVERAGE) or (
            cov >= INTAKE_SHORT_COVERAGE and jac >= INTAKE_SHORT_JACCARD
        ):
            if (jac, cov) > (best_near[0], best_near[1]):
                best_near = (jac, cov, topic["slug"])

    if best_exact[2]:
        return {
            "classification": "exact_duplicate",
            "slug": best_exact[2],
            "reason": f"already covered (cov={best_exact[0]:.3f}, jac={best_exact[1]:.3f})",
            "coverage": round(best_exact[0], 3),
            "jaccard": round(best_exact[1], 3),
        }
    if best_near[2]:
        return {
            "classification": "near_duplicate",
            "slug": best_near[2],
            "reason": f"near-duplicate of existing topic (jac={best_near[0]:.3f}, cov={best_near[1]:.3f})",
            "coverage": round(best_near[1], 3),
            "jaccard": round(best_near[0], 3),
        }
    return None
