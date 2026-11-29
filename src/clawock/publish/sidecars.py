"""Public sidecars whose producers run independently of the Dashboard build."""
from __future__ import annotations

from pathlib import PurePosixPath
import re

ASSET_NAMES = frozenset({
    "bar_signal_history.jsonl", "benchmark.json", "brief_projection.json", "catalysts.json",
    "coverage.json", "crawl_visibility.json", "crawl_visibility_summary.json",
    "cross_sectional_factor.json", "cross_sectional_factor_history.jsonl", "decision_map.json",
    "em_news.json", "evidence.json", "guardrail_history.jsonl", "influencer_feed.json",
    "left_side_history.jsonl", "lev_regime.json", "macro.json", "news_evidence_graph.json",
    "news_evidence_history.jsonl", "peer_residual.json", "peer_residual_history.jsonl",
    "quant_signal_review.json", "quant_signals.json", "quant_signals_history.jsonl",
    "readme_metrics.json", "repo-traffic.json", "risk.json", "schedule-drift.json",
    "sentiment.json", "t0_setup_review.json", "t0_setups.json", "t0_setups_history.jsonl",
    "us_news_digest.json", "validation.json",
})
PUBLIC = frozenset(f"assets/data/{name}" for name in ASSET_NAMES) | {
    "memory/archive/eod-history.csv", "logs/dashboard_build_status.json",
}


def published_sidecar(path: str) -> bool:
    if PurePosixPath(path).as_posix() != path:
        return False
    return path in PUBLIC or bool(re.fullmatch(
        r"assets/data/factor-snapshots/(?:macro|sentiment|influencer)/\d{4}-\d{2}-\d{2}\.json", path))
