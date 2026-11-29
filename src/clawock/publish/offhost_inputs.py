"""Verified data-plane inputs for the two off-host report workflows.

These are the existing public book and report inputs. Use an explicit list so
unrelated local research, credentials and private memory cannot become inputs.
Pages continues to consume its own presentation files.
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

PREFIX = "offhost/"
MANIFEST = PREFIX + "manifest.json"
REQUIRED = frozenset({
    "portfolio.json",
    "memory/decisions.jsonl",
    "assets/data/risk.json",
})
OPTIONAL = frozenset({
    "assets/data/archive/cross_sectional_factor_history.jsonl",
    "assets/data/benchmark.json",
    "assets/data/catalysts.json",
    "assets/data/cross_sectional_factor.json",
    "assets/data/cross_sectional_factor_history.jsonl",
    "assets/data/decision_map.json",
    "assets/data/em_news.json",
    "assets/data/influencer_feed.json",
    "assets/data/lev_regime.json",
    "assets/data/macro.json",
    "assets/data/news_evidence_graph.json",
    "assets/data/peer_residual.json",
    "assets/data/quant_signals.json",
    "assets/data/sentiment.json",
    "assets/data/t0_setups.json",
    "assets/data/t0_setups_history.jsonl",
    "memory/fx-rates.jsonl",
    "memory/peer-map.json",
    "memory/risk_breaches.json",
    "memory/scheduled_catalysts.json",
})


def allowed(name: str) -> bool:
    if not isinstance(name, str) or PurePosixPath(name).as_posix() != name:
        return False
    if name in REQUIRED or name in OPTIONAL:
        return True
    match = re.fullmatch(r"memory/(?:snapshots/(?:_archive/)?)?(\d{4}-\d{2}-\d{2})(-plan)?\.json", name)
    if match:
        try:
            date.fromisoformat(match[1])
        except ValueError:
            return False
        return (match[2] is not None) == ("/snapshots/" not in name)
    return bool(re.fullmatch(r"memory/bars/[A-Za-z0-9_-]+\.json", name))


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def entries(text: str) -> dict[str, str]:
    payload = json.loads(text)
    members = payload.get("sha256") if isinstance(payload, dict) and payload.get("version") == 1 else None
    if not isinstance(members, dict) or not REQUIRED <= members.keys() or any(
        not allowed(name) or not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value)
        for name, value in members.items()
    ):
        raise ValueError("invalid off-host input manifest")
    return members


def verify(files: dict[str, str]) -> None:
    members = entries(files[MANIFEST])
    if files.keys() != {MANIFEST, *(PREFIX + name for name in members)}:
        raise ValueError("off-host input member set disagrees with its manifest")
    for name, sha in members.items():
        if digest(files[PREFIX + name]) != sha:
            raise ValueError(f"off-host input hash mismatch: {name}")


def collect(workspace: Path) -> dict[str, str]:
    candidates = set(REQUIRED | OPTIONAL)
    for pattern in ("memory/*-plan.json", "memory/snapshots/*.json",
                    "memory/snapshots/_archive/*.json", "memory/bars/*.json"):
        candidates.update(path.relative_to(workspace).as_posix() for path in workspace.glob(pattern))
    files = {}
    hashes = {}
    for name in sorted(candidates):
        target = workspace / name
        if not allowed(name) or (name not in REQUIRED and not target.is_file()):
            continue
        if target.is_symlink() or not target.resolve().is_relative_to(workspace.resolve()):
            raise ValueError(f"off-host input must resolve inside the workspace: {name}")
        raw = target.read_bytes().decode("utf-8")
        files[PREFIX + name] = raw
        hashes[name] = digest(raw)
    files[MANIFEST] = json.dumps({"version": 1, "sha256": hashes}, sort_keys=True, indent=2) + "\n"
    verify(files)
    return files
