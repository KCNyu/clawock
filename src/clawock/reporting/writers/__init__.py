"""Writer registry; add an adapter here, not in the orchestrator."""

from __future__ import annotations

from typing import Callable

from .base import (
    ErrorClass,
    NormalizedUsage,
    ReportWriter,
    WriteRequest,
    WriterCapabilities,
    WriterDraft,
    WriterError,
    build_prompt,
    build_revise_prompt,
    classify_error,
    is_sensitive_error,
    is_upstream_sentinel,
    normalize_single_shot_output,
)

WRITERS: dict[str, Callable[[], ReportWriter]] = {}


def register(name: str, factory: Callable[[], ReportWriter]) -> None:
    WRITERS[name] = factory


def get_writer(name: str) -> ReportWriter:
    try:
        return WRITERS[name]()
    except KeyError:
        raise WriterError(
            f"unknown report writer: {name} (known: {', '.join(sorted(WRITERS))})",
            error_class=ErrorClass.CONFIG_ERROR,
        ) from None


def get_capabilities(name: str) -> WriterCapabilities:
    writer = get_writer(name)
    caps = getattr(writer, "capabilities", None)
    return caps if isinstance(caps, WriterCapabilities) else WriterCapabilities()


def describe_writers() -> dict[str, dict]:
    load_builtin()
    return {name: get_capabilities(name).to_dict() for name in sorted(WRITERS)}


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
    "ErrorClass",
    "NormalizedUsage",
    "ReportWriter",
    "WriteRequest",
    "WriterCapabilities",
    "WriterDraft",
    "WriterError",
    "build_prompt",
    "build_revise_prompt",
    "classify_error",
    "describe_writers",
    "get_capabilities",
    "get_writer",
    "is_sensitive_error",
    "is_upstream_sentinel",
    "load_builtin",
    "normalize_single_shot_output",
    "register",
    "WRITERS",
]
