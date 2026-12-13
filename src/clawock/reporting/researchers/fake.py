"""Deterministic researcher for tests: no subprocess, no model."""

from __future__ import annotations

from clawock import research_records

from .base import ResearchRequest, ResearchResult


class FakeResearcher:
    name = "fake"

    def run(self, request: ResearchRequest) -> ResearchResult:
        rows = request.options.get("records") or []
        try:
            records = research_records.normalise(rows) if rows else {}
        except research_records.ResearchError as exc:
            return ResearchResult(error=str(exc))
        return ResearchResult(
            records=records,
            usage={"totalTokens": 1},
            elapsed_s=0.0,
            session="fake-research",
        )
