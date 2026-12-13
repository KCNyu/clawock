"""Writer registry; add an adapter here, not in the orchestrator."""

from __future__ import annotations

from typing import Callable

from .base import ReportWriter, WriteRequest, WriterDraft, WriterError, build_prompt

WRITERS: dict[str, Callable[[], ReportWriter]] = {}


def register(name: str, factory: Callable[[], ReportWriter]) -> None:
    WRITERS[name] = factory


def get_writer(name: str) -> ReportWriter:
    try:
        return WRITERS[name]()
    except KeyError:
        raise WriterError(
            f"unknown report writer: {name} (known: {', '.join(sorted(WRITERS))})"
        ) from None


def load_builtin() -> None:
    if WRITERS:
        return
    from .fake import FakeWriter
    from .mcode import McodeWriter
    from .openclaw import OpenClawWriter

    register("fake", FakeWriter)
    register("mcode", McodeWriter)
    register("openclaw", OpenClawWriter)


__all__ = [
    "ReportWriter",
    "WriteRequest",
    "WriterDraft",
    "WriterError",
    "build_prompt",
    "register",
    "get_writer",
    "load_builtin",
    "WRITERS",
]
