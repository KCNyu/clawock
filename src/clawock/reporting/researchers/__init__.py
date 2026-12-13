"""Researcher registry; add a transport here, not in the orchestrator."""

from __future__ import annotations

from typing import Callable

from .base import (
    Researcher,
    ResearchError,
    ResearchRequest,
    ResearchResult,
)

RESEARCHERS: dict[str, Callable[[], Researcher]] = {}


def register(name: str, factory: Callable[[], Researcher]) -> None:
    RESEARCHERS[name] = factory


def get_researcher(name: str) -> Researcher:
    try:
        return RESEARCHERS[name]()
    except KeyError:
        raise ResearchError(
            f"unknown researcher: {name} (known: {', '.join(sorted(RESEARCHERS))})"
        ) from None


def load_builtin() -> None:
    if RESEARCHERS:
        return
    from .fake import FakeResearcher
    from .mcode import McodeResearcher
    from .none import NoResearcher

    register("mcode", McodeResearcher)
    register("none", NoResearcher)
    register("fake", FakeResearcher)


__all__ = [
    "Researcher",
    "ResearchError",
    "ResearchRequest",
    "ResearchResult",
    "register",
    "get_researcher",
    "load_builtin",
    "RESEARCHERS",
]
