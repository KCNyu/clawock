"""The research boundary: one bounded agent pass that returns citable records.

A researcher is a transport, like a writer: it gets the generation's background
brief and returns source-attributed records. It must not write prose, must not
touch the book, and must fail soft (an empty result the runner can degrade to)
rather than take the report down.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class ResearchError(RuntimeError):
    """The researcher is misconfigured (missing binary, unknown name)."""


@dataclass
class ResearchRequest:
    workspace: Path
    context_file: Path
    market: str
    phase: str
    #: The brief as the writer would see it before any research records exist.
    brief: str
    #: Tickers the slot moved; the researcher is asked about these first.
    focus: tuple[str, ...] = ()
    timeout: int = 420
    max_steps: int = 8
    effort: str = "low"
    max_records: int = 8
    model: str = ""
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class ResearchResult:
    records: dict[str, dict] = field(default_factory=dict)
    usage: dict[str, Any] = field(default_factory=dict)
    elapsed_s: float = 0.0
    session: str = ""
    error: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return bool(self.records) and not self.error


class Researcher(Protocol):
    name: str

    def run(self, request: ResearchRequest) -> ResearchResult: ...
