"""No research: the cheap lane. The runner then writes from the brief alone."""

from __future__ import annotations

from .base import ResearchRequest, ResearchResult


class NoResearcher:
    name = "none"

    def run(self, request: ResearchRequest) -> ResearchResult:
        return ResearchResult()
