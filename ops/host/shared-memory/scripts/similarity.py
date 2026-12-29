#!/usr/bin/env python3
"""Calibrated lexical + embedding similarity helpers for shared-memory deduplication.

Single owner shared by `replay.py` (Pass-1 candidate recall), `intake.py` (write-side
exact/near-duplicate detection) and `consolidate.py` (two-stage assertion reconciliation).

Calibration notes (measured on the 381-topic live store + 9 agy feedback topics,
re-checked 2026-12-10 on the 350-topic live store):
  - Body-only Jaccard peaks at 0.559 across all 70k+ pairs; real duplicates sit in
    0.15–0.34, making the old 0.85 body-Jaccard threshold unreachable.
  - Embedding cosine (embeddinggemma-300m in OpenClaw sqlite) combined with 2-gram
    slug+description+body Jaccard separates the 9 agy duplicates cleanly:
      * positive pairs: cosine in [0.888, 0.957], lexical Jaccard in [0.154, 0.326]
      * negative pairs: cosine in [0.772, 0.872], lexical Jaccard in [0.034, 0.094]
  - A single hard cut hides real duplicates: `feedback-agy-dynamic-model-routing`
    vs `feedback-agy-dynamic-model-quota-source` is a true duplicate at cosine
    0.8779 / lexical Jaccard 0.18, and the old 0.88/0.15 line excluded it from the
    nightly review entirely. The floors below sit below that positive pair while
    the lexical floor still rejects the measured hard negatives (0.034–0.094).
    Pairs between the floor and the old line (negative examples up to 0.872) now
    enter recall and are decided `keep` by the consolidate.py LLM judge
    (fail-closed), so recall is bounded by top-N in `replay.py` instead of by a
    single cosine cut.
  - Pass 1 is recall-oriented and bounded by same (type, scope, publish); Pass 2
    (`consolidate.py`) uses `MEMORY_LLM_MODEL` to verify assertion equivalence before
    any store mutation.
"""
from __future__ import annotations

import hashlib
import json
import math
import operator
import os
from pathlib import Path
import re
import sqlite3

HAN = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
MIN_EXACT_BODY_CHARS = 80

# Pass-1 nightly candidate recall floors (same type + scope + publish). These are
# recall floors, not a decision line: every pair above them is ranked by cosine in
# replay.py and at most the top N pairs reach the consolidate.py LLM judge, which
# still decides merge vs keep fail-closed. Recalibrate here with the measured pair
# distributions above (2026-12-10: 16 same-(type,scope,publish) pairs pass on the
# live store, worst-case LLM load stays bounded by top-N).
EMBED_COSINE_RECALL = 0.86
EMBED_LEXICAL_FLOOR = 0.10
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


_DREAMING_SLUG_RE = re.compile(r"^lessons-dreaming-(?:[a-z0-9]+-)+\d+-\d+$")


def strip_template_shell(body: str) -> str:
    """Strip promotion template headers, HTML markers and source footers before similarity."""
    text = re.sub(r"<!--[\s\S]*?-->", " ", body or "")
    text = re.sub(r"\A\s*#\s+[^\n]*\n+", "", text)
    text = re.sub(r"(?m)^\s*##\s+Dreaming\s+晋升[^\n]*$", " ", text)
    text = re.sub(r"(?m)^\s*-\s*Source:\s+[^\n]*$", " ", text)
    return text


def _slug_tokens_text(slug: str) -> str:
    if _DREAMING_SLUG_RE.fullmatch(slug or ""):
        return ""
    return (slug or "").replace("-", " ")


def normalized_body(body: str) -> str:
    text = strip_template_shell(body)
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
    if len(a) > len(b):
        a, b = b, a
    inter = len(a & b)
    if not inter:
        return 0.0
    return inter / (len(a) + len(b) - inter)


def coverage(wanted: set[str], have: set[str]) -> float:
    if not wanted or not have:
        return 0.0
    return len(wanted & have) / len(wanted)


def candidate_idempotency_key(kind: str, hashes_by_slug: dict[str, str]) -> str:
    """Content-hash-bound idempotency key shared by `replay.py` and `consolidate.py`."""
    payload = {
        "kind": kind,
        "slugs": sorted(hashes_by_slug.keys()),
        "hashes": {slug: hashes_by_slug[slug] for slug in sorted(hashes_by_slug)},
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:20]


try:
    import numpy as _np
except Exception:  # pragma: no cover - stdlib fallback when numpy absent
    _np = None

_EMBEDDING_CACHE: dict[tuple, dict[str, list[float]]] = {}


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm > 0 else vec


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    if _np is not None and isinstance(a, _np.ndarray) and isinstance(b, _np.ndarray):
        return float(_np.dot(a, b))
    return sum(map(operator.mul, a, b))


def _embedding_disk_cache_path(resolved: Path) -> Path | None:
    if os.environ.get("SHARED_MEMORY_NO_CACHE", "").lower() in ("1", "true", "yes"):
        return None
    base = os.environ.get("XDG_CACHE_HOME")
    cache_dir = Path(base).expanduser() / "clawock-shared-memory" if base else Path.home() / ".cache" / "clawock-shared-memory"
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:16]
    return cache_dir / f"embeddings-v1-{digest}.npz"


def _load_disk_embeddings(cache_path: Path, sig: tuple) -> dict[str, list[float]] | None:
    if _np is None or not cache_path.is_file():
        return None
    try:
        with _np.load(cache_path, allow_pickle=False) as data:
            if data["sig"].tolist() != [str(x) for x in sig]:
                return None
            slugs = data["slugs"].tolist()
            mat = data["vectors"]
            if len(slugs) != len(mat):
                return None
            return {slug: mat[i].tolist() for i, slug in enumerate(slugs)}
    except Exception:
        return None


def _save_disk_embeddings(cache_path: Path, sig: tuple, out: dict[str, list[float]]) -> None:
    if _np is None or not out:
        return
    try:
        dims = {len(v) for v in out.values()}
        if len(dims) != 1:
            return
        cache_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        slugs = list(out.keys())
        mat = _np.asarray([out[s] for s in slugs], dtype=_np.float64)
        tmp = cache_path.with_name(f".{cache_path.stem}.{os.getpid()}.tmp.npz")
        _np.savez(tmp, sig=_np.asarray([str(x) for x in sig]), slugs=_np.asarray(slugs), vectors=mat)
        os.chmod(tmp, 0o600)
        os.replace(tmp, cache_path)
    except Exception:
        pass


def _db_signature(resolved: Path) -> tuple | None:
    try:
        st = resolved.stat()
    except OSError:
        return None
    wal = Path(f"{resolved}-wal")
    try:
        wst = wal.stat()
        wal_sig = (wst.st_mtime_ns, wst.st_size)
    except OSError:
        wal_sig = (0, 0)
    return (str(resolved), st.st_mtime_ns, st.st_size, wal_sig)


def _parse_embedding_vector(raw_emb):
    if _np is not None and isinstance(raw_emb, str):
        s = raw_emb.strip()
        if len(s) >= 2 and s[0] == "[" and s[-1] == "]":
            inner = s[1:-1].strip()
            if not inner:
                return None
            # Fast C-level parse for valid JSON numeric arrays; fall back to
            # json.loads if non-numeric tokens or malformed commas appear.
            if inner.count(",") + 1 >= 4 and '"' not in inner and "null" not in inner and "true" not in inner and "false" not in inner:
                arr = _np.fromstring(inner, sep=",", dtype=_np.float64)
                if arr.size == inner.count(",") + 1 and bool(_np.all(_np.isfinite(arr))):
                    return arr
    try:
        vec = json.loads(raw_emb) if isinstance(raw_emb, str) else list(raw_emb)
    except (ValueError, TypeError):
        return None
    if isinstance(vec, list) and vec and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in vec):
        if _np is not None:
            return _np.asarray(vec, dtype=_np.float64)
        return [float(x) for x in vec]
    return None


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
    resolved = db_path.resolve()
    sig = _db_signature(resolved)
    if sig is not None and sig in _EMBEDDING_CACHE:
        return dict(_EMBEDDING_CACHE[sig])
    disk_path = _embedding_disk_cache_path(resolved) if sig is not None else None
    if sig is not None and disk_path is not None:
        disk_hit = _load_disk_embeddings(disk_path, sig)
        if disk_hit is not None:
            if len(_EMBEDDING_CACHE) >= 8:
                _EMBEDDING_CACHE.clear()
            _EMBEDDING_CACHE[sig] = dict(disk_hit)
            return disk_hit
    by_slug: dict[str, list] = {}
    try:
        conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=2.0)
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
        pstr = str(raw_path)
        slash = pstr.rfind("/")
        name = pstr[slash + 1:] if slash >= 0 else pstr
        dot = name.rfind(".")
        slug = name[:dot] if dot > 0 else name
        vec = _parse_embedding_vector(raw_emb)
        if vec is not None:
            by_slug.setdefault(slug, []).append(vec)
    out: dict[str, list[float]] = {}
    for slug, vecs in by_slug.items():
        dim = len(vecs[0])
        same_dim = [v for v in vecs if len(v) == dim]
        if not same_dim:
            continue
        if _np is not None:
            mean_arr = same_dim[0] if len(same_dim) == 1 else _np.mean(same_dim, axis=0)
            norm = float(_np.linalg.norm(mean_arr))
            out[slug] = (mean_arr / norm).tolist() if norm > 0 else mean_arr.tolist()
        else:
            mean = [sum(col) / len(same_dim) for col in zip(*same_dim)]
            out[slug] = _l2_normalize(mean)
    if sig is not None:
        if len(_EMBEDDING_CACHE) >= 8:
            _EMBEDDING_CACHE.clear()
        _EMBEDDING_CACHE[sig] = dict(out)
        if disk_path is not None:
            _save_disk_embeddings(disk_path, sig, out)
    return out


def topic_combined_tokens(topic: dict) -> set[str]:
    slug = topic.get("slug", "")
    desc = topic.get("description") or (topic.get("fields") or {}).get("description", "")
    body = strip_template_shell(topic.get("body", ""))
    return tokens(f"{_slug_tokens_text(slug)} {desc} {body}")


def pair_candidate_signal(
    left: dict,
    right: dict,
    *,
    embeddings: dict[str, list[float]] | None = None,
    left_tokens: set[str] | None = None,
    right_tokens: set[str] | None = None,
    left_body_norm: str | None = None,
    right_body_norm: str | None = None,
    left_body_tokens: set[str] | None = None,
    right_body_tokens: set[str] | None = None,
    precomputed_cosine: float | None = None,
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

    if precomputed_cosine is not None:
        cos_score = float(precomputed_cosine)
    else:
        emb_map = embeddings or {}
        lvec = emb_map.get(left.get("slug", ""))
        rvec = emb_map.get(right.get("slug", ""))
        cos_score = cosine(lvec, rvec) if lvec and rvec else 0.0

    lt = left_tokens if left_tokens is not None else topic_combined_tokens(left)
    rt = right_tokens if right_tokens is not None else topic_combined_tokens(right)
    lbt = left_body_tokens if left_body_tokens is not None else tokens(lb)
    rbt = right_body_tokens if right_body_tokens is not None else tokens(rb)

    # Exact mathematical Jaccard upper bound: |A∩B|/|A∪B| <= min(|A|,|B|)/max(|A|,|B|).
    # Skip set intersections whenever neither threshold can possibly be met.
    len_lt, len_rt = len(lt), len(rt)
    lex_ub = (min(len_lt, len_rt) / max(len_lt, len_rt)) if (len_lt and len_rt) else 0.0
    len_lbt, len_rbt = len(lbt), len(rbt)
    body_ub = (min(len_lbt, len_rbt) / max(len_lbt, len_rbt)) if (len_lbt and len_rbt) else 0.0

    emb_possible = cos_score >= EMBED_COSINE_RECALL and lex_ub >= EMBED_LEXICAL_FLOOR
    lex_possible = lex_ub >= LEXICAL_FALLBACK_JACCARD
    body_possible = body_ub >= LEXICAL_FALLBACK_JACCARD
    if not (emb_possible or lex_possible or body_possible):
        return None

    lex_jac = jaccard(lt, rt) if (emb_possible or lex_possible) else 0.0
    if cos_score >= EMBED_COSINE_RECALL and lex_jac >= EMBED_LEXICAL_FLOOR:
        body_jac = jaccard(lbt, rbt) if (len_lbt and len_rbt) else 0.0
        return {
            "signal": "embedding+lexical",
            "similarity": round(cos_score, 3),
            "cosine": round(cos_score, 3),
            "lexical_jaccard": round(lex_jac, 3),
            "body_jaccard": round(body_jac, 3),
            "reason": f"near-duplicate candidate (cosine {cos_score:.3f}, lexical Jaccard {lex_jac:.3f})",
        }
    body_jac = jaccard(lbt, rbt) if body_possible else 0.0
    if lex_jac >= LEXICAL_FALLBACK_JACCARD or body_jac >= LEXICAL_FALLBACK_JACCARD:
        if not (emb_possible or lex_possible) and len_lt and len_rt:
            lex_jac = jaccard(lt, rt)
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

    wanted_text = f"{strip_template_shell(summary)} {strip_template_shell(conclusion)}".strip()
    wanted = tokens(wanted_text)
    wanted_full = tokens(f"{_slug_tokens_text(slug)} {wanted_text}")
    norm_conclusion = normalized_body(conclusion)
    norm_summary = normalized_body(summary)

    # 1. Exact slug or alias hit.
    direct_slug = slug if slug in by_slug else alias_map.get(slug)
    if direct_slug and direct_slug in by_slug:
        existing = by_slug[direct_slug]
        existing_clean_body = strip_template_shell(existing.get("body", ""))
        have = tokens(f"{_slug_tokens_text(existing['slug'])} {existing.get('description', '')} {existing_clean_body} {existing.get('tags', '')}")
        jac = jaccard(wanted_full, tokens(f"{_slug_tokens_text(existing['slug'])} {existing.get('description', '')} {existing_clean_body}"))
        cov = coverage(wanted, have)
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
            clean_body = strip_template_shell(topic.get("body", ""))
            have = tokens(f"{_slug_tokens_text(topic['slug'])} {topic.get('description', '')} {clean_body} {topic.get('tags', '')}")
            cov = coverage(wanted, have)
            jac = jaccard(wanted_full, tokens(f"{_slug_tokens_text(topic['slug'])} {topic.get('description', '')} {clean_body}"))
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
        clean_body = strip_template_shell(topic.get("body", ""))
        have_full = tokens(f"{_slug_tokens_text(topic['slug'])} {topic.get('description', '')} {clean_body} {topic.get('tags', '')}")
        have_core = tokens(f"{_slug_tokens_text(topic['slug'])} {topic.get('description', '')} {clean_body}")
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
