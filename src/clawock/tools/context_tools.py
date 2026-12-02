"""Package-owned context capabilities exposed to external agent runtimes.

The protocol implementation ships in ``clawock``. The workspace argument points
only at user artifacts and data; it is never searched for executable Python.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re

from clawock.context import brief as brief_context
from clawock.decision import packet as brief_decision_packet
from clawock.tools.base import BaseTool, ToolError
from clawock.sessions import HKT

# The packet module owns this: it is what builds the rows, and a hand-kept
# second copy here is how `information` (and four others) ended up unqueryable.
SECTIONS = brief_decision_packet.QUERYABLE_SECTIONS


def _manifest(workspace, manifest) -> Path:
    path = Path(manifest)
    if not path.is_absolute():
        path = Path(workspace) / path
    if not path.exists():
        raise ToolError(f"manifest not found: {path}")
    return path


class DecisionPacketSummary(BaseTool):
    name = "decision_packet_summary"
    description = (
        "The brief's resident input: book and concentration, per-ticker "
        "deterministic status, technical and factor availability, risk counts, "
        "allowed actions and evidence IDs. Read this first; query individual "
        "tickers only when analysing them."
    )
    parameters = {
        "type": "object",
        "properties": {
            "manifest": {
                "type": "string",
                "description": "Path to the generation's manifest.json.",
            },
        },
        "required": ["manifest"],
    }

    def execute(self, workspace, *, manifest: str) -> str:
        packet = brief_decision_packet.read_packet(_manifest(workspace, manifest))
        # The summary budget, not the per-query one. #723 raised the ceiling but
        # only on packet.py's own CLI path; this tool is what the brief agent
        # actually calls, and it kept the 24KB default — so the fix was live in
        # the source and still dead in production, which is the exact shape the
        # inert-fix rule exists for. The test below pins this call site.
        try:
            return brief_decision_packet.model_payload(
                packet, brief_decision_packet.summary_view(packet), "packet_summary",
                brief_decision_packet.MAX_SUMMARY_BYTES,
            )
        except ValueError as exc:
            # The one way forward has to reach the model, not only stderr: on
            # 2026-08-17 a refused summary burned the turn on tool help (#3109).
            raise ToolError(
                f"{exc}; the whole-book summary does not fit even folded — read "
                "each ticker with decision_packet_query (ticker=<T>, "
                "section=status|constraints|technical) instead") from exc


class DecisionPacketQuery(BaseTool):
    name = "decision_packet_query"
    description = (
        "One ticker's slice of the decision packet, optionally narrowed to a "
        "single section. Prefer a section: whole-ticker queries are larger and "
        "the per-query budget is enforced."
    )
    parameters = {
        "type": "object",
        "properties": {
            "manifest": {"type": "string",
                         "description": "Path to the generation's manifest.json."},
            "ticker": {"type": "string", "description": "Ticker, e.g. 00100."},
            "section": {"type": "string", "enum": list(SECTIONS),
                        "description": "Narrow to one dimension."},
        },
        "required": ["manifest", "ticker"],
    }

    def execute(self, workspace, *, manifest: str, ticker: str,
                section: str | None = None) -> str:
        if section is not None and section not in SECTIONS:
            raise ToolError(
                f"unknown section {section!r}; expected one of {', '.join(SECTIONS)}")
        packet = brief_decision_packet.read_packet(_manifest(workspace, manifest))
        # `query_view` owns the payload shape, `_meta` generation pin included:
        # this tool once dropped it, so every section query through the registry
        # was silently un-pinned (found by wiring the first real consumer, #266).
        try:
            payload = brief_decision_packet.query_view(packet, ticker, section)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        # The budget is applied here, not on a print path — that is the bug this
        # layer exists to close: every non-CLI caller used to bypass the cap.
        return brief_decision_packet.model_payload(
            packet, payload, brief_decision_packet.query_section_name(section))


class DecisionPacketJudgmentTemplate(BaseTool):
    name = "decision_packet_judgment_template"
    description = (
        "A generation-pinned template containing only the judgment fields the "
        "external agent may fill."
    )
    parameters = {
        "type": "object",
        "properties": {
            "manifest": {"type": "string",
                         "description": "Path to the generation's manifest.json."},
        },
        "required": ["manifest"],
    }

    def execute(self, workspace, *, manifest: str) -> str:
        packet = brief_decision_packet.read_packet(_manifest(workspace, manifest))
        return brief_decision_packet.model_payload(
            packet, brief_decision_packet.judgment_template(packet), "judgment_template"
        )


class ContextBundle(BaseTool):
    name = "context_bundle"
    description = (
        "An audit bundle from the same generation — deep detail that is not in "
        "the packet. Load at most one per consumer, immediately before use; this "
        "is not default model input."
    )
    parameters = {
        "type": "object",
        "properties": {
            "manifest": {"type": "string",
                         "description": "Path to the generation's manifest.json."},
            "bundle": {"type": "string",
                       "description": "Bundle name as listed in the manifest."},
        },
        "required": ["manifest", "bundle"],
    }

    def execute(self, workspace, *, manifest: str, bundle: str) -> str:
        return brief_context.read_artifact(_manifest(workspace, manifest), bundle, observe=True)


class ReportContext(BaseTool):
    name = "report_context"
    description = (
        "The deterministic context for one market report slot: the title and the "
        "harness-owned data block that will be prepended to the prose."
    )
    parameters = {
        "type": "object",
        "properties": {
            "market": {"type": "string", "enum": ["hk", "us"]},
            "phase": {"type": "string",
                      "description": "Slot, e.g. open / mid / pm / close."},
            "date": {"type": "string", "description": "YYYY-MM-DD."},
        },
        "required": ["market", "phase", "date"],
    }

    @classmethod
    def check_available(cls, workspace) -> bool:
        return (Path(workspace) / "memory" / ".tmp").exists()

    def execute(self, workspace, *, market: str, phase: str, date: str) -> str:
        path = (Path(workspace) / "memory" / ".tmp"
                / f"report-context-{market}-{phase}-{date}.json")
        if not path.exists():
            raise ToolError(f"no report context for {market}/{phase} on {date}")
        return path.read_text(encoding="utf-8")


def slice_reference(value, *, ticker=None, since=None, as_of=None):
    """One ticker's rows, or the rows at/after HH:MM, of a reference entry.

    Shapes in the intraday context: a list of rows (`signals_detail`), a dict
    with `rows` (radar, setups), a dict keyed by ticker (`peer_scan`,
    `t0_setups.rows`), or a list of text lines (`headline_feed`). Anything
    else is returned whole. `since` is HKT, anchored to the most recent
    occurrence at/before the slot's `as_of` (including the US overnight wrap).
    Rows without a publication time cannot belong to a since window.
    """
    hkt = HKT

    def parse_time(stamp):
        if isinstance(stamp, (int, float)):
            return datetime.fromtimestamp(stamp, timezone.utc)
        try:
            parsed = datetime.fromisoformat(str(stamp).replace('Z', '+00:00'))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=hkt)

    cutoff = None
    if since is not None:
        if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', since):
            raise ToolError("since must be HH:MM in HKT")
        slot = parse_time(as_of)
        if slot is None:
            raise ToolError("a since window requires the context's slot timestamp")
        slot = slot.astimezone(hkt)
        hour, minute = map(int, since.split(':'))
        cutoff = slot.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if cutoff > slot:
            cutoff -= timedelta(days=1)

    def row_time(row):
        stamp = row if not isinstance(row, dict) else next(
            (row[key] for key in ('published_at', 'time', 'date', 'as_of')
             if row.get(key)), '')
        if isinstance(row, dict) and row.get('time_precision') == 'date':
            return None
        if isinstance(stamp, (int, float)):
            return parse_time(stamp)
        stamp = str(stamp)
        # Date-only/missing times never pass as fresh news. Naive producer
        # timestamps and clock-only headline lines are HKT, like the slot.
        clock = re.search(r'(?<!\d)([0-2]\d:[0-5]\d)(?!\d)', stamp)
        if clock is None:
            return None
        dated = re.search(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}'
                          r'(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?', stamp)
        if dated:
            return parse_time(stamp if isinstance(row, dict) else dated.group(0))
        if re.search(r'\d{4}-\d{2}-\d{2}', stamp):
            return None
        if isinstance(row, dict) and not re.fullmatch(r'\d{2}:\d{2}(?::\d{2})?', stamp):
            return None
        try:
            when = datetime.combine(slot.date(), datetime.strptime(
                clock.group(1), '%H:%M').time(), tzinfo=hkt)
        except ValueError:
            return None
        return when - timedelta(days=1) if when > slot else when

    def hit(row):
        if ticker is not None:
            if isinstance(row, dict):
                ok = (ticker in (str(row.get('ticker')), str(row.get('label')),
                                 str(row.get('issuer')))
                      or ticker in (row.get('holdings') or []))
            else:
                ok = ticker in str(row)
            if not ok:
                return False
        if since is not None:
            when = row_time(row)
            if when is None or when < cutoff:
                return False
        return True

    if isinstance(value, list):
        return [row for row in value if hit(row)]
    if isinstance(value, dict):
        if ticker is not None and ticker in value:
            return {ticker: slice_reference(value[ticker], since=since, as_of=as_of)}
        out = {}
        for key, item in value.items():
            if isinstance(item, list):
                out[key] = [row for row in item if hit(row)]
            elif isinstance(item, dict) and ticker is not None and ticker in item:
                out[key] = {ticker: slice_reference(item[ticker], since=since, as_of=as_of)}
            elif isinstance(item, dict) and key == 'live':
                nested = slice_reference(item, ticker=ticker, since=since, as_of=as_of)
                if nested:
                    out[key] = nested
            elif since is not None and ticker is None and isinstance(item, dict) \
                    and key != 'macro':
                # `information_full.tickers` is {ticker: [row, …]}; returned whole,
                # `--arg since=` kept every pre-open row of the largest family (#2218).
                out[key] = {name: [row for row in rows if hit(row)]
                            if isinstance(rows, list) else rows
                            for name, rows in item.items()}
            elif key == 'macro' or ticker is None:
                out[key] = item
        return out
    return value


class IntradayReference(BaseTool):
    name = "intraday_reference"
    description = (
        "One reference-layer entry of an intraday slot's context (the core packet's "
        "index lists them), pinned to that slot's context_id; optionally one "
        "ticker's rows or the rows since HH:MM."
    )
    parameters = {
        "type": "object",
        "properties": {
            "market": {"type": "string", "enum": ["hk", "us"]},
            "context_id": {"type": "string",
                           "description": "context_id from the core packet."},
            "entry": {"type": "string",
                      "description": "Entry name from index.references."},
            "ticker": {"type": "string", "description": "Only this ticker's rows."},
            "since": {"type": "string", "description": (
                "Only timed rows at/after HH:MM HKT, anchored to the slot date "
                "(overnight wraps).")},
        },
        "required": ["market", "context_id", "entry"],
    }

    @classmethod
    def check_available(cls, workspace) -> bool:
        return (Path(workspace) / "memory" / ".tmp").exists()

    def execute(self, workspace, *, market: str, context_id: str, entry: str,
                ticker: str | None = None, since: str | None = None) -> str:
        # `entry`, not `name`: ToolRegistry.call takes the tool name positionally.
        name = entry
        import json  # noqa: PLC0415

        from clawock.context.intraday_layers import REFERENCE_ENTRIES  # noqa: PLC0415
        from clawock.context.intraday_packet import packet_dir  # noqa: PLC0415

        if name not in REFERENCE_ENTRIES:
            raise ToolError(f"{name!r} is not a reference entry; the core packet has "
                            "every other field")
        tmp = Path(workspace) / "memory" / ".tmp"
        try:
            generation = packet_dir(tmp, market, context_id)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        candidates = [generation / "context.json",
                      tmp / f"intraday-context-{market}-latest.json",
                      *sorted(tmp.glob(f"intraday-context-{market}-*.json"), reverse=True)[:40]]
        for path in candidates:
            try:
                ctx = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if ctx.get("context_id") == context_id:
                break
        else:
            raise ToolError(f"no {market} intraday context with context_id {context_id}")
        if name not in ctx:
            raise ToolError(f"{name!r} is not in context {context_id}")
        value = ctx[name]
        if ticker is not None or since is not None:
            value = slice_reference(
                value, ticker=ticker, since=since,
                as_of=ctx.get('generated_at') or f"{ctx.get('date')}T{ctx.get('time')}:00+08:00")
        return json.dumps(value, ensure_ascii=False, indent=2)


TOOLS = (
    DecisionPacketSummary,
    DecisionPacketQuery,
    DecisionPacketJudgmentTemplate,
    ContextBundle,
    ReportContext,
    IntradayReference,
)
