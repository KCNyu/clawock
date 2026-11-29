"""Public sidecars whose producers run independently of the Dashboard build."""
from __future__ import annotations

from pathlib import PurePosixPath
import re

# The desk creates these outputs during its brief and intraday jobs. Keep the
# workflow-owned scans, metrics, and validation ledger out of this write set.
HOST_ASSET_NAMES = frozenset({
    "bar_signal_history.jsonl", "benchmark.json", "brief_projection.json", "catalysts.json",
    "cross_sectional_factor.json", "cross_sectional_factor_history.jsonl", "decision_map.json",
    "em_news.json", "guardrail_history.jsonl", "left_side_history.jsonl", "lev_regime.json",
    "news_evidence_graph.json", "news_evidence_history.jsonl", "peer_residual.json",
    "peer_residual_history.jsonl", "quant_signal_review.json", "quant_signals.json",
    "quant_signals_history.jsonl", "risk.json", "t0_setup_review.json",
    "t0_setups.json", "t0_setups_history.jsonl",
})
HOST_HISTORY_NAMES = frozenset(name for name in HOST_ASSET_NAMES if name.endswith(".jsonl"))
HOST_PUBLIC = (
    {f"assets/data/{name}" for name in HOST_ASSET_NAMES}
    | {f"assets/data/archive/{name}" for name in HOST_HISTORY_NAMES}
    | {"logs/dashboard_build_status.json"}
)

GHA_DATA_FILES = (
    "sentiment.json", "macro.json", "us_news_digest.json", "influencer_feed.json",
    "crawl_visibility_summary.json", "crawl_visibility.json",
)

ASSET_NAMES = HOST_ASSET_NAMES | set(GHA_DATA_FILES) | {
    "coverage.json", "evidence.json", "readme_metrics.json", "repo-traffic.json",
    "schedule-drift.json", "validation.json",
}
PUBLIC = HOST_PUBLIC | {f"assets/data/{name}" for name in ASSET_NAMES} | {"memory/archive/eod-history.csv"}


def published_brief_version(path: str) -> bool:
    return bool(re.fullmatch(
        r"memory/brief-versions/\d{4}-\d{2}-\d{2}/(?:index\.json|v[1-9]\d*-[a-f0-9]{8}\.md)", path))


def published_sidecar(path: str) -> bool:
    if PurePosixPath(path).as_posix() != path:
        return False
    return path in PUBLIC or bool(re.fullmatch(
        r"assets/data/factor-snapshots/(?:macro|sentiment|influencer)/\d{4}-\d{2}-\d{2}\.json", path))
