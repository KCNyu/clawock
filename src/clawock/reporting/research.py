"""Compatibility re-export: records live at the package root.

`reporting` renders research records and `harness.report` validates them; the
shape is shared, so it lives in `clawock.research_records` rather than in one
subpackage the other would have to import.
"""

from __future__ import annotations

from clawock.research_records import (
    ResearchError,
    dump,
    filter_for_context,
    load,
    merge,
    normalise,
    record_conflicts,
    record_disclosures,
)

__all__ = [
    "ResearchError",
    "dump",
    "filter_for_context",
    "load",
    "merge",
    "normalise",
    "record_conflicts",
    "record_disclosures",
]
