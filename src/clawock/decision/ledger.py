"""clawock decision ledger v2.

The legacy scorecard treated every plan row as an independent prediction and
added percentage points across positions.  V2 keeps the raw decision events but
scores one representative per strategy episode, only after its condition
actually fired.  That representative carries the episode's mean benefit rather
than an elected member, because the choice of member moves the answer across the
50% line on its own (see ``episode_representatives``).  Historical episodes
remain separate by strategy. New plans reconcile each leg and ticker once.

Authoritative persisted store: ``memory/decisions.jsonl``.
Plan contract: ``schema_version=2`` + top-level ``decisions``.
"""
from __future__ import annotations

import copy
import contextlib
import hashlib
import json
import math
import os
import random
import re
import statistics
import tempfile
from collections import Counter, defaultdict
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from functools import lru_cache
from itertools import repeat
from pathlib import Path

from clawock.paths import bars_dir, sidecar_dir
from clawock import distributions, seeds
from clawock import sessions as _cal
from clawock.market_data.integrity import is_structurally_sane
from clawock.portfolio.math import ledger_rows, trade_session_date
from clawock.decision import proposals
from clawock.decision.mind_record import validate_mind_record
from clawock.decision.book import plan_totals, validate_plan_book
# One implementation of the interval, not a second copy of the algebra: the
# scorecard and the T+0 setup review answer the same question ("is this rate
# distinguishable from a coin flip?") and must not be able to disagree.
from clawock.decision.setup_review import wilson_ci
from clawock.decision.actions import (
    ACTIVE_ACTIONS,
    ADD_ACTIONS,
    PASSIVE_ACTIONS,
    SELL_ACTIONS,
    STRATEGY_FRAMES as STRATEGY_FRAMES,  # compatibility: examples, not a gate
    is_risk_swap_buy,
    paired_swap_sells,
)
from clawock import scorecard_provenance
from clawock.safe_io import temp_dir_lock, jsonl_line, to_finite_number, to_strict_finite_number
from clawock.workspace import workspace_root

# Installed package code resolves user state from the caller's workspace, never
# from site-packages or a source checkout path.
WS = workspace_root()
# Compatibility for callers that explicitly use the original checkout path.
# Ledger operations resolve their implicit path through ledger_path().
LEDGER = WS / "memory" / "decisions.jsonl"


def ledger_path() -> Path:
    return workspace_root() / "memory" / "decisions.jsonl"


# Lock depth per resolved ledger path, so a writer that already holds the lock can
# call a helper that takes it again. flock is per open file description: a second
# open + LOCK_EX in the same process would wait on itself forever.
_LEDGER_LOCK_DEPTH: dict[str, int] = {}


@contextlib.contextmanager
def ledger_lock(path: Path | None = None):
    """Serialize every load -> mutate -> write of the ledger across processes (#1482).

    `write_decisions` is atomic, which stops a half-written file but not a lost
    update: two writers that each load the whole ledger, change different rows
    and write it back leave only the second writer's view. The brief postflight
    settles rows, the brief preflight marks execution, and `mark-followed` runs
    whenever kcn types it — hold this across the whole span, not just the write.
    """
    key = str(Path(path if path is not None else ledger_path()).resolve())
    if _LEDGER_LOCK_DEPTH.get(key):
        _LEDGER_LOCK_DEPTH[key] += 1
        try:
            yield
        finally:
            _LEDGER_LOCK_DEPTH[key] -= 1
        return
    # The lock file lives outside the workspace: `memory/` is published state,
    # and a stray `decisions.jsonl.lock` beside the ledger would be one more file
    # for `git add memory/` and the #816 write guard to trip over. Every writer
    # runs on the same host, so a temp-dir path keyed by the ledger serializes them.
    with temp_dir_lock(key, 'ledger'):
        _LEDGER_LOCK_DEPTH[key] = 1
        try:
            yield
        finally:
            _LEDGER_LOCK_DEPTH.pop(key, None)

SCHEMA_VERSION = 2
# Bumped when the meaning of an evaluation changes, so a stale row is identifiable.
EVAL_SCHEMA_VERSION = 7
# Snapshots and plan_dates are both named on the HK calendar day; comparing them
# against a UTC "today" slips a day for the eight hours after HK midnight.
HKT = _cal.HKT
ACTIONS = {
    "cut", "trim_on_rebound", "hold_and_watch", "t_only",
    "add_only_on_trigger", "add_on_breakout", "watch",
}
CONDITION_TYPES = {
    "open", "price_above", "price_below", "index_breakdown",
    "event", "manual", "always",
}
DRIVERS = {"technical", "catalyst", "sentiment", "influencer", "macro", "peer", "risk_rule"}
REGIMES = {"risk_on", "neutral", "risk_off", "unknown"}
STRATEGIES = {
    "core_position", "risk_rebalance", "intraday_t", "event_trade",
    "tactical_entry", "legacy_unknown",
}
AUDIT_SCHEMA_VERSION = 1

# How long after plan_date an execution verdict is allowed to still be pending.
# Sitting still is verifiable the next day; acting gets a working day to reach
# the book. Same reason as PASSIVE_ACTIONS above: this used to live inline in
# `brief_preflight._detect_followed`, and _exec_rate needs the identical rule to
# tell "not verifiable yet" from "will never be verified". Two copies of a rule
# nobody looks at drift, and the drift is invisible — the first measurement for
# #294 read `bucket` instead of `action`, got the wrong window for every passive
# row, and produced a plausible answer that was wrong by 6 points.
SAME_DAY_STANCES = {"hold_and_watch", "watch", "t_only"}


def verification_window_days(
    action: str | None, *, plan_date: str | None = None,
    leg: str | None = None, valid_for_sessions: int | None = None,
) -> int:
    """Calendar span before an unresolved execution is permanent.

    Multi-session adds are converted from their own leg's trading calendar and
    close the calendar day after their last session.
    The fallback remains deliberately conservative for legacy callers that do
    not carry a leg/condition yet.
    """
    action = (action or "").lower()
    if action in SAME_DAY_STANCES:
        return 1
    if action in ADD_ACTIONS:
        if plan_date and leg and valid_for_sessions:
            try:
                market_leg = leg.upper()
                start = plan_date
                if not is_session(market_leg, start):
                    starts = next_sessions(market_leg, start, 1)
                    start = starts[0] if starts else start
                remaining = max(0, min(9, int(valid_for_sessions) - 1))
                sessions = next_sessions(market_leg, start, remaining) if remaining else []
                end = sessions[-1] if sessions else start
                if end:
                    # +1: the window closes the calendar day AFTER the last
                    # session, which is when that session's fill is on the
                    # book. A US session ends ~04:00 HKT the next day, so a
                    # window ending on the session's own date could never see
                    # a last-session fill and filed it `not_followed` for good
                    # (#1914). A single-session add already got this day via
                    # max(1, 0); a multi-session one did not.
                    return (date.fromisoformat(end)
                            - date.fromisoformat(plan_date)).days + 1
            except (TypeError, ValueError):
                pass
        # Legacy add rows did not persist the session window or leg.
        return 9
    return 2

# Confidence is calibrated prospectively over strategy episodes, never by fitting
# and scoring the same row. Sparse leaves borrow pseudo-observations from their
# parent rather than pretending a 1/1 subgroup is a stable 100% signal.
CALIBRATION_PARENT_STRENGTH = 8.0
CALIBRATION_MIN_PRIOR_EPISODES = 12
CALIBRATION_MIN_PRIOR_DATES = 5
CALIBRATION_MAX_CI_WIDTH = 0.45


def _slug(value: object, fallback: str = "unknown") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return s or fallback


def _stable_id(prefix: str, *parts: object, size: int = 12) -> str:
    raw = "\x1f".join(str(p or "") for p in parts)
    return f"{prefix}-{hashlib.sha1(raw.encode()).hexdigest()[:size]}"


def _float(value):
    return to_finite_number(value)


def _int(value):
    number = _float(value)
    return int(number) if number is not None else None


def infer_strategy(action: dict) -> str:
    """Frozen read adapter for untyped historical rows. Never use for new IDs."""
    bucket = action.get("action") or action.get("bucket") or ""
    text = " ".join(str(action.get(k) or "") for k in ("rationale", "size_note", "trigger_condition")).lower()
    if bucket == "t_only" or "日内" in text or "做t" in text:
        return "intraday_t"
    risk_words = ("硬止损", "止损", "breach", "cap", "上限", "降杠杆", "换仓", "再平衡", "single_name", "regime")
    if any(w in text for w in risk_words):
        return "risk_rebalance"
    if action.get("driven_by") == "catalyst" or action.get("trigger_type") == "event":
        return "event_trade"
    if bucket in ("add_only_on_trigger", "add_on_breakout"):
        return "tactical_entry"
    return "core_position"


#: Longest debate text kept per field. The block rides in every plan and every
#: ledger row; a bear case that needs more than this is a brief section, and the
#: brief is where it belongs.
DEBATE_TEXT_CHARS = 600

DEBATE_TEXT_FIELDS = ("bull", "bear", "attacked_consensus", "judge")

#: Namespaces a debate case may cite, and the only ones postflight can resolve
#: against the morning's context (#1141). The portable workflow lane has
#: required `evidence_ids` on each case since `workflows/validators.py`; the
#: brief lane accepted a debate that cited nothing, so the two lanes disagreed
#: about whether an argument owes evidence. A namespace exists here only where
#: the context carries something stable to point at:
#:
#:   news:<event_id>          an event in `news_evidence_graph.events`
#:   risk:<type>[:<ticker>]   a breach or hard stop in `risk_guardrail`
#:   quant:<ticker>:<field>   a present, non-null field on that ticker's
#:                            `quant_signals` row
#:
#: There is deliberately no free-text namespace. A citation that cannot be
#: resolved is worth less than no citation: it reads as evidence and is not.
DEBATE_EVIDENCE_NAMESPACES = ("news", "risk", "quant")

#: Cap per debate block. Six references is already more than a two-paragraph
#: argument can carry honestly.
DEBATE_EVIDENCE_MAX = 6


def normalize_debate(raw) -> dict | None:
    """The debate that produced one decision, as data rather than prose (#1117).

    The brief already runs Bull, Bear, a named devil's advocate attack and a
    Judge that must pick strategy frames — and then publishes a summary in which
    none of it is separable. A reader cannot check that the opposing case
    existed, only that the write-up says it did.

    Deliberately lenient, and that is the whole design of this first step. This
    field is written by a model, inside a cron that must produce a brief every
    morning: a strict schema here buys structure by adding a new way for the
    08:00 pipeline to go red. So unknown keys are dropped, values are coerced
    and trimmed, free-text frames are retained, and a block with nothing in it
    becomes ``None`` rather than an empty object that would inflate coverage.

    Nothing is silenced by that leniency: `compute_debate_metrics` publishes how
    many decisions actually carry a bear case, so degradation shows up as a
    falling series rather than as a quietly accepted empty block. Making the
    field required is the next step, and it should be taken against that series,
    not against a hope.
    """
    if not isinstance(raw, dict):
        return None
    out = {}
    for field in DEBATE_TEXT_FIELDS:
        value = raw.get(field)
        if isinstance(value, str) and value.strip():
            out[field] = value.strip()[:DEBATE_TEXT_CHARS]
    frames = raw.get("frames")
    if isinstance(frames, str):
        frames = [frames]
    if isinstance(frames, list):
        kept = []
        for frame in frames:
            name = frame.strip()[:DEBATE_TEXT_CHARS] if isinstance(frame, str) else ""
            if name and name not in kept:
                kept.append(name)
        if kept:
            out["frames"] = kept[:3]
    cited = normalize_debate_evidence(raw.get("evidence_ids"))
    if cited:
        out["evidence_ids"] = cited
    return out or None


def normalize_debate_evidence(raw) -> list[str]:
    """Citations in a namespace this repository can resolve, deduped and capped.

    Shape only — whether `news:evt_abc` names a real event is a question about
    the morning's context, which this module does not have; `brief_postflight`
    answers it and drops what it cannot resolve. Here a reference that is not
    `<namespace>:<rest>` in a known namespace is discarded, because an
    unresolvable citation reads as evidence without being any.
    """
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    kept: list[str] = []
    for item in raw:
        ref = str(item or "").strip()
        namespace, _, rest = ref.partition(":")
        if namespace not in DEBATE_EVIDENCE_NAMESPACES or not rest.strip():
            continue
        if ref not in kept:
            kept.append(ref)
    return kept[:DEBATE_EVIDENCE_MAX]


#: A decision may say how far it expects the name to move, and this is the
#: widest that claim may be before it is discarded rather than scored. Not a
#: risk limit — a typo filter: a plan meaning -8% and writing -800 would
#: otherwise dominate every calibration number it entered.
MAX_EXPECTED_MOVE_PCT = 100.0


def normalize_expected_move(raw) -> float | None:
    """The move this decision expects, signed, in percent — or `None` (#1159).

    QuantConnect's `InsightScore` grades Direction *and* Magnitude. This ledger
    has graded direction since it existed — `evaluation.outcome`, and
    `confidence` against a Brier score — and has never carried a magnitude at
    all: `confidence` says how sure, `invalidation_price` says where the thesis
    dies, and neither says how far the name is expected to go. So "the model was
    right about the direction and wrong about the size by a factor of four" is
    not a sentence this book can currently form about itself.

    Optional on purpose, and that is the entire first stage. `validate_plan`
    failing does not produce a thinner brief, it produces **no brief**, so a new
    required field buys structure by adding a way for the 08:00 pipeline to go
    dark. #1117 took exactly this route for `debate` — optional, with a coverage
    series published beside it — and the required-field question is argued from
    that series later, if at all.

    Zero is kept rather than dropped: "I expect this to go nowhere" is a real
    forecast and a scorable one. Absent and zero are different facts here, the
    same way they are for a mention count.
    """
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or abs(value) > MAX_EXPECTED_MOVE_PCT:
        return None
    return round(value, 3)


PROPOSAL_TEXT_CHARS = {"hypothesis": 400, "method": 240}
MAX_ALTERNATIVES = 3
MAX_TOOL_RECEIPTS = 8
MAX_FORECAST_HORIZON_SESSIONS = 20
#: What the stored bars can check at the horizon: the close on that session
#: against a level the forecast named.
FORECAST_METRICS = ("close_above", "close_below")


def _clean_text(value, limit: int) -> str | None:
    text = " ".join(str(value).split()) if isinstance(value, str) else ""
    return text[:limit] or None


def normalize_proposal(action: dict) -> dict:
    """The model-owned proposal fields of a decision, coerced to their shape.

    `hypothesis` is what the model believes; `method` is how it got there —
    free text, not a menu, so a new method needs no registration. `forecast`
    is a checkable claim (an event, a probability, a horizon). `alternatives`
    are what it weighed and did not choose, holding included. `tool_receipts`
    cite computations by id. Anything malformed becomes absent rather than
    being repaired into something the model did not say.
    """
    forecast = action.get("forecast")
    clean_forecast = None
    if isinstance(forecast, dict):
        probability = _float(forecast.get("probability"))
        horizon = _int(forecast.get("horizon_sessions"))
        event = _clean_text(forecast.get("event"), 200)
        # A forecast the bars can score names a level and a side; one that
        # only a person can judge keeps its words. Either is a forecast.
        metric = forecast.get("metric") if forecast.get("metric") in FORECAST_METRICS else None
        level = _float(forecast.get("level"))
        scoreable = metric is not None and level is not None and level > 0
        if ((event or scoreable) and probability is not None and 0 <= probability <= 1
                and horizon and 1 <= horizon <= MAX_FORECAST_HORIZON_SESSIONS):
            clean_forecast = {"event": event, "probability": probability,
                              "horizon_sessions": horizon,
                              **({"metric": metric, "level": level} if scoreable else {})}
    alternatives = []
    for item in action.get("alternatives") if isinstance(
            action.get("alternatives"), list) else []:
        if not isinstance(item, dict):
            continue
        option = _clean_text(item.get("option"), 80)
        why_not = _clean_text(item.get("why_not"), 200)
        if option and why_not:
            alternatives.append({"option": option, "why_not": why_not})
    receipts_cited = [
        ref for ref in (action.get("tool_receipts") if isinstance(
            action.get("tool_receipts"), list) else [])
        if isinstance(ref, str) and re.fullmatch(r"cr-[0-9a-f]{16}", ref)
    ]
    hypothesis = _clean_text(action.get("hypothesis"), PROPOSAL_TEXT_CHARS["hypothesis"])
    method = _clean_text(action.get("method"), PROPOSAL_TEXT_CHARS["method"])
    return {
        "hypothesis": hypothesis,
        # Derived from the text, never authored: two methods cannot share an
        # identity by being given the same label, and one cannot be renamed
        # after its results are in (#2844).
        "hypothesis_id": proposals.hypothesis_id(action.get("ticker"), hypothesis),
        "method": method,
        "method_version": proposals.method_version(method),
        "forecast": clean_forecast,
        "alternatives": alternatives[:MAX_ALTERNATIVES] or None,
        "tool_receipts": list(dict.fromkeys(receipts_cited))[:MAX_TOOL_RECEIPTS] or None,
    }


def legacy_action_to_decision(action: dict, plan_date: str, ordinal: int = 0) -> dict:
    """Read an archived action with its original ID derivation."""
    strategy = action.get("strategy_id") or infer_strategy(action)
    return _materialize_decision(action, plan_date, ordinal, strategy)


def _materialize_decision(action: dict, plan_date: str, ordinal: int, strategy: str) -> dict:
    ticker = str(action.get("ticker") or "").strip()
    act = action.get("action") or action.get("bucket") or "watch"
    act = {"sell": "cut", "buy": "add_only_on_trigger", "hold": "hold_and_watch"}.get(act, act)
    authored_condition = action.get("condition") if isinstance(action.get("condition"), dict) else {}
    authored_size = action.get("size") if isinstance(action.get("size"), dict) else {}
    condition_type = authored_condition.get("type") or action.get("trigger_type") or "manual"
    condition_price = to_strict_finite_number(authored_condition.get("price"))
    if condition_price is None:
        condition_price = to_strict_finite_number(action.get("trigger_price"))
    if condition_type not in CONDITION_TYPES:
        condition_type = "manual"
    if (not authored_condition and condition_type in ("price_above", "price_below")
            and condition_price is None):
        condition_type = "manual"  # legacy row had an unscorable price condition
    decision_id = action.get("decision_id") or _stable_id(
        "dec", plan_date, ticker, strategy, act, condition_type, condition_price, ordinal
    )
    thesis_id = action.get("thesis_id") or f"{_slug(ticker)}-{strategy}"
    created_at = action.get("created_at") or f"{plan_date}T08:00:00+08:00"
    return {
        "schema_version": SCHEMA_VERSION,
        "decision_id": decision_id,
        "episode_id": action.get("episode_id"),
        "decision_group_id": action.get("decision_group_id") or f"{plan_date}:{ticker}",
        "plan_date": plan_date,
        "created_at": created_at,
        "ticker": ticker,
        "name": action.get("name") or "",
        "leg": action.get("leg") or ("HK" if ticker.isdigit() else "US"),
        "strategy_id": strategy,
        "thesis_id": thesis_id,
        "action": act,
        "condition": {
            "type": condition_type,
            "price": condition_price,
            "description": authored_condition.get("description") or action.get("trigger_condition") or "",
            "valid_for_sessions": _int(
                authored_condition.get("valid_for_sessions")
            ) or 1,
        },
        "size": {
            "shares": (to_strict_finite_number if is_risk_swap_buy(action) else _int)(
                authored_size.get("shares") if authored_size else action.get("size_shares")),
            "pct": _float(authored_size.get("pct")) if authored_size else _float(action.get("size_pct")),
            "note": authored_size.get("note") or action.get("size_note") or "",
        },
        "confidence": _float(action.get("confidence")),
        "driven_by": action.get("driven_by") or "technical",
        "evidence_event_id": action.get("evidence_event_id"),
        "regime": action.get("regime") if action.get("regime") in REGIMES else "unknown",
        "rationale": action.get("rationale") or "",
        # The debate's verdict compressed to one bit, and the story that would
        # end this position. Both are in the skill's own decision example, both
        # have a consumer — `contested_rate` on the dashboard, the thesis kill
        # switch `check_research_artifacts` reports unarmed — and neither had a
        # slot here, so this builder dropped them on the way in. Measured
        # 2026-09-08: `contested` absent from all 436 decisions of the last 40
        # plans (`contested_coverage: 0`, `contested_rate: null`, live on the
        # site), `thesis_invalidation` from all 809 in the ledger.
        "contested": action.get("contested") if isinstance(
            action.get("contested"), bool) else None,
        "thesis_invalidation": (action.get("thesis_invalidation") or "").strip()
        or None,
        # The Bull/Bear/devil's-advocate/Judge structure behind this row, when
        # the brief emitted it. None, not {}, when it did not: absent and empty
        # are different facts and coverage counts them differently (#1117).
        "debate": normalize_debate(action.get("debate")),
        "technical_setup_id": action.get("technical_setup_id"),
        "technical_campaign_id": action.get("technical_campaign_id"),
        "invalidation_price": to_strict_finite_number(action.get("invalidation_price")),
        # How far, not just which way. `None` when the plan did not say, which
        # is most of them today — the coverage series says how many (#1159).
        "expected_move_pct": normalize_expected_move(action.get("expected_move_pct")),
        "tranche_number": _int(action.get("tranche_number")),
        # The proposal behind the decision, in the model's words (#2842): what
        # it believes, how it got there, what it expects and what else it
        # weighed. None when the plan did not say.
        **normalize_proposal(action),
        # Written by postflight from the packet review; an authored value is
        # replaced there. Kept so the ledger shows which decisions departed
        # from the registered policy.
        "policy_review": action.get("policy_review")
        if isinstance(action.get("policy_review"), dict) else None,
        # Additive contract marker: pre-2026-08 plans remain valid/readable, while
        # every newly normalized plan is subject to the technical trace rules.
        "technical_trace_version": 1,
        # Written by postflight from the generation-pinned decision packet.
        # A model-authored value is replaced before validation and ledger upsert.
        "signal_provenance": action.get("signal_provenance"),
        **({"prose_claims": action["prose_claims"]} if "prose_claims" in action else {}),
        "simulated_entry_price": _float(action.get("simulated_entry_price")),
        "horizon_sessions": _int(action.get("horizon_sessions")) or 1,
        "override": action.get("override") or {
            "status": "none", "reason": "", "expires_on": None, "revisit_condition": ""
        },
        "evaluation": action.get("evaluation") or {
            "status": "pending", "triggered": None, "trigger_session": None,
            "execution_price": None, "underlying_return_t1_pct": None,
            "benefit_t1_pct": None, "benefit_t5_pct": None, "outcome": "pending",
            "capital": None,
        },
        "execution": action.get("execution") or _unknown_execution(),
        "migration": action.get("migration") or {"source": "plan_v1"},
    }


def assign_episode_ids(decisions: list[dict]) -> list[dict]:
    """Assign episodes across consecutive reaffirmations of the same strategy/action.

    An episode is tracked per (ticker, strategy, ACTION), so each standing view
    keeps its own thread and they may overlap. Before 2026-07-15 the thread was
    per (ticker, strategy) and *any* later decision overwrote it, which meant one
    interleaved hold_and_watch silently shattered a running cut thesis: 00100
    said cut 05-18, hold 05-19, cut 05-20 and scored as two independent cut bets.
    That happened at 20 boundaries and is v1's disease — reaffirmations inflating
    n — surviving inside v2 through a mechanism nobody checked. The model shouts
    cut for two months while wobbling into hold on the quiet days; that is one
    opinion it never got two independent chances to be right about.

    A gap over four calendar days still starts a new episode. Different
    strategy_id values never collide, so a core HOLD and a risk-rebalance TRIM
    can coexist on the same ticker/day.

    Condition, trigger price, confidence and size are deliberately NOT in the
    key, and 2026-07-15 is why: adding them looks more precise and quietly
    rebuilds v1's disease. 00100 spent 06-17..07-15 restating one "trim into any
    bounce" thesis while walking its trigger 460 -> 265 down a crash and drifting
    price_above/open/manual. Keying on those fields split that single thesis into
    8-10 episodes and booked each restatement as its own settled winning bet —
    +4,419 HKD conjured out of one call. A reaffirmation is a reaffirmation even
    when it is re-anchored to where the stock has since moved.
    """
    ordered = sorted(enumerate(decisions), key=lambda x: (x[1].get("plan_date", ""), x[0]))
    state: dict[tuple[str, str, str], dict] = {}
    for _, d in ordered:
        # Mind-ledger rows (schema_version 0) are the deliberate second row type
        # `validate_decision` routes away below: they carry mind/emotion instead
        # of the plan-decision fields, so they have no plan_date and no episode
        # semantics — a reaffirmation window over conversation records is not a
        # thing. `normalize_authored_plan` feeds the *whole* ledger through here,
        # so the first such row (2026-08-16) made `d["plan_date"]` raise KeyError
        # and took down every brief-fallback run: the LLM produced the brief
        # (103932 in / 22991 out) and then the write-back threw it away.
        # The sort key above already tolerates the missing field; this line was
        # the one that did not.
        if d.get("schema_version") == 0 or not d.get("plan_date"):
            continue
        key = (d.get("ticker", ""), d.get("strategy_id", "legacy_unknown"), d.get("action"))
        cur_date = datetime.strptime(d["plan_date"], "%Y-%m-%d").date()
        if d.get("episode_id"):
            state[key] = {"date": cur_date, "episode_id": d.get("episode_id")}
            continue
        prev = state.get(key)
        continue_episode = False
        if prev:
            gap = (cur_date - prev["date"]).days
            continue_episode = 0 <= gap <= 4
        if continue_episode:
            episode_id = prev["episode_id"]
        else:
            episode_id = _stable_id(
                "ep", d.get("ticker"), d.get("strategy_id"), d.get("action"), d.get("plan_date"), d.get("decision_id")
            )
        d["episode_id"] = episode_id
        state[key] = {"date": cur_date, "episode_id": episode_id}
    return decisions


_DERIVED_EPISODE_ID = re.compile(r"ep-[0-9a-f]{12}")


def rederive_typed_episode_ids(decisions: list[dict]) -> list[tuple[str, str, str]]:
    """Replace episode ids nobody derived with the ones the episode rule gives.

    `_stable_id` is the only writer of episode ids, so anything not shaped
    like its output was typed by a model (`ep-20260904-07226-cut`) and kept
    verbatim — see `_harness_owned_ids` for how, and what it did to the
    scorecard. Derived ids are left alone: they already mark where the rule
    started an episode, and re-deriving everything would also rewrite
    pre-2026-07-23 history this bug never touched. Returns
    (decision_id, old, new) for every row it changed.
    """
    before = {id(d): d.get("episode_id") for d in decisions}
    for d in decisions:
        if (d.get("schema_version") != 0 and d.get("plan_date")
                and not _DERIVED_EPISODE_ID.fullmatch(str(d.get("episode_id") or ""))):
            d.pop("episode_id", None)
    assign_episode_ids(decisions)
    return [(d.get("decision_id"), before[id(d)], d.get("episode_id"))
            for d in decisions if d.get("episode_id") != before[id(d)]]


def validate_decision(d: dict) -> list[str]:
    # Decision-mind records (docs/decision-mind-ledger.md) are a deliberate
    # second ledger row type: they carry mind/emotion instead of the
    # plan-decision fields below, and are validated by their own rules.
    # schema_version 0 is exclusively the mind ledger; every record.SOURCES
    # harness (conversation/openclaw/claude/codex/cli) writes this row type.
    if d.get("schema_version") == 0:
        return validate_mind_record(d)
    errors = []
    for key in ("decision_id", "episode_id", "plan_date", "created_at", "ticker", "strategy_id", "action", "condition"):
        if d.get(key) in (None, ""):
            errors.append(f"missing {key}")
    if d.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version must be 2")
    if d.get("action") not in ACTIONS:
        errors.append(f"bad action {d.get('action')!r}")
    if d.get("strategy_id") not in STRATEGIES:
        errors.append(f"bad strategy_id {d.get('strategy_id')!r}")
    condition = d.get("condition") or {}
    if condition.get("type") not in CONDITION_TYPES:
        errors.append(f"bad condition.type {condition.get('type')!r}")
    if condition.get("type") in ("price_above", "price_below") and to_strict_finite_number(condition.get("price")) is None:
        errors.append("price condition requires condition.price")
    raw_sessions = condition.get("valid_for_sessions")
    valid_for_sessions = 1 if raw_sessions in (None, "") else _int(raw_sessions)
    if valid_for_sessions is None or not 1 <= valid_for_sessions <= 10:
        errors.append("condition.valid_for_sessions must be in [1,10]")
    conf = _float(d.get("confidence"))
    if conf is None or not 0 <= conf <= 1:
        errors.append("confidence must be in [0,1]")
    if d.get("driven_by") not in DRIVERS:
        errors.append(f"bad driven_by {d.get('driven_by')!r}")
    evidence_event_id = d.get("evidence_event_id")
    if (evidence_event_id is not None
            and (not isinstance(evidence_event_id, str)
                 or not evidence_event_id.startswith("evt_"))):
        errors.append("evidence_event_id must be null or an evt_ id")
    setup_id = d.get("technical_setup_id")
    campaign_id = d.get("technical_campaign_id")
    trace_version = d.get("technical_trace_version")
    if trace_version not in (None, 1):
        errors.append("technical_trace_version must be 1 when present")
    if setup_id is not None and (not isinstance(setup_id, str) or not setup_id):
        errors.append("technical_setup_id must be null or non-empty text")
    if trace_version == 1 and is_risk_swap_buy(d):
        # Shape is not authorization: validate_plan checks the pair, and
        # packet.validate_plan_constraints checks the mandate, amount and lot.
        if not d.get("decision_group_id"):
            errors.append("swap buy leg requires decision_group_id")
        shares = to_strict_finite_number((d.get("size") or {}).get("shares"))
        if shares is None or not math.isfinite(shares) or shares <= 0 or int(shares) != shares:
            errors.append("swap buy leg requires positive integer size.shares")
    elif trace_version == 1 and d.get("action") in ADD_ACTIONS:
        prefix = "technical add" if d.get("driven_by") == "technical" else "add"
        if to_strict_finite_number(d.get("invalidation_price")) is None:
            errors.append(f"{prefix} requires invalidation_price")
        if setup_id:
            # An add that claims a registered setup carries that setup's trace.
            if not isinstance(campaign_id, str) or not campaign_id:
                errors.append(f"{prefix} requires technical_campaign_id")
            if (_int(d.get("tranche_number")) or 0) < 1:
                errors.append(f"{prefix} requires tranche_number >= 1")
        elif not d.get("hypothesis"):
            # An add on the plan's own entry has no setup to point at, so it
            # states what it is betting on (#2842).
            errors.append(f"{prefix} without a technical_setup_id requires hypothesis")
    if d.get("regime", "unknown") not in REGIMES:
        errors.append(f"bad regime {d.get('regime')!r}")
    override = d.get("override") or {}
    if override.get("status", "none") not in ("none", "active", "expired", "revoked"):
        errors.append(f"bad override.status {override.get('status')!r}")
    # Shape only, and only when present. `normalize_debate` has already coerced
    # anything the brief emitted, so this can only fire on a hand-written or
    # externally produced plan — which is exactly where an unreadable debate
    # block should be refused rather than stored (#1117).
    debate = d.get("debate")
    if debate is not None:
        if not isinstance(debate, dict) or not debate:
            errors.append("debate must be null or a non-empty object")
        else:
            unknown = set(debate) - set(DEBATE_TEXT_FIELDS) - {"frames", "evidence_ids"}
            if unknown:
                errors.append(f"unknown debate field(s) {sorted(unknown)}")
            for field in DEBATE_TEXT_FIELDS:
                if field in debate and not isinstance(debate[field], str):
                    errors.append(f"debate.{field} must be text")
            cited = debate.get("evidence_ids")
            if cited is not None and (
                    not isinstance(cited, list)
                    or any(not isinstance(ref, str) for ref in cited)
                    or normalize_debate_evidence(cited) != cited):
                errors.append(
                    "debate.evidence_ids must be unique refs in "
                    f"{list(DEBATE_EVIDENCE_NAMESPACES)}, at most "
                    f"{DEBATE_EVIDENCE_MAX}")
            frames = debate.get("frames")
            if frames is not None and (
                    not isinstance(frames, list)
                    or any(not isinstance(frame, str) or not frame.strip() for frame in frames)):
                errors.append("debate.frames must be non-empty text labels")
    return errors


def missing_size_warnings(decisions: list[dict]) -> list[str]:
    """Active calls with no share count. A warning, never an error.

    Without shares there is no capital, so the call can be scored for direction
    but never priced — it silently vanishes from the only chart that answers
    "what did listening to it cost me?". Migrated v1 rows often lack it and must
    not be rejected retroactively, so this stays advisory and is reported by
    postflight against newly authored plans.
    """
    out = []
    for d in decisions:
        if d.get("action") in ACTIVE_ACTIONS and _int((d.get("size") or {}).get("shares")) is None:
            out.append(f"{d.get('ticker')} {d.get('action')}: size.shares missing → unpriceable")
    return out


def missing_regime_warnings(decisions: list[dict]) -> list[str]:
    """Prospective plans need an authored regime; legacy rows remain readable."""
    missing = [
        f"{d.get('ticker')}/{d.get('strategy_id')}"
        for d in decisions if d.get("regime", "unknown") == "unknown"
    ]
    return (
        ["regime missing/unknown for " + ", ".join(missing)]
        if missing else []
    )


def validate_plan(plan: dict, path: str | Path | None = None, *, check_book=True, publication=False) -> list[str]:
    """Validate an authored plan. Pass ``path`` to also enforce date == filename.

    2026-06-01-plan.json once shipped with date="2026-06-02". Every id downstream
    is derived from that field, so both days minted the same decision_ids: six
    collided, the later day's thesis was silently dropped, and the survivors were
    graded against the wrong session. Nothing caught it for six weeks — the rows
    were individually valid. Callers holding a filename must pass it.
    """
    errors = []
    if plan.get("schema_version") != SCHEMA_VERSION:
        errors.append("top-level schema_version must be 2")
    if not plan.get("date"):
        errors.append("missing date")
    if path is not None:
        expected = Path(path).name[:10]
        if plan.get("date") and plan.get("date") != expected:
            errors.append(f"date {plan.get('date')!r} must match filename ({expected!r})")
    if "actions" in plan:
        errors.append("v1 actions field is forbidden")
    if check_book:
        errors.extend(validate_plan_book(plan))
    decisions = plan.get("decisions")
    if not isinstance(decisions, list) or not decisions:
        errors.append("decisions must be a non-empty list")
        return errors
    from clawock.decision.daily_action import duplicates
    # Archived v2 plans legitimately recorded separate strategy episodes.
    if publication:
        errors.extend(duplicates(decisions))
    seen = set()
    for i, d in enumerate(decisions):
        for err in validate_decision(d):
            errors.append(f"decision[{i}] {err}")
        if d.get("technical_trace_version") == 1 and is_risk_swap_buy(d):
            if not paired_swap_sells(d, decisions):
                errors.append(f"decision[{i}] swap buy leg must share decision_group_id with a sell leg")
        did = d.get("decision_id")
        if did in seen:
            errors.append(f"duplicate decision_id {did}")
        seen.add(did)
    return errors


def _harness_owned_ids(item: dict, plan_date: str, own_ids: set) -> dict:
    """Drop the identity fields a model may have typed into an authored decision.

    `decision_id` and `episode_id` are the ledger's keys, not opinions. Between
    2026-07-23 and 2026-09-11 the model wrote them itself on eleven briefs —
    `ep-20260911-07226-cut`, `dec-pending-07226-20260911` — mostly because a
    failed postflight listed "missing decision_id / episode_id" among the issues
    to fix. Both were kept verbatim, and `assign_episode_ids` honours any
    episode_id it is handed, so every such day opened a fresh episode for a
    thesis that had been running for weeks: 11 real active episodes since 07-23
    were booked as 42, and the 30-day active win rate read 63.6% on n=11 where
    the episode rule gives 50% on n=2. That is the reaffirmation inflation the
    episode rule exists to prevent, walked back in through the input.

    A decision_id survives only when this ledger already holds it for the same
    plan date and ticker — i.e. this postflight normalized the plan earlier and
    is re-running over its own output, where keeping the id keeps the upsert
    idempotent. Anything else (invented, or copied from yesterday's plan, which
    the upsert would then overwrite) is re-derived. episode_id is always
    re-derived: continuity is the ledger's to decide, from the rows it holds.
    """
    # `execution` is not identity, but it is the ledger's in the same way: what
    # kcn did with a call is recorded by `mark-followed` or the trade detector,
    # never by the plan that made the call. An authored `followed` used to ride
    # a new row into the ledger, survive settlement, and be skipped by the
    # detector, which only looks at `unknown` (#2832).
    out = {k: v for k, v in item.items() if k not in ("episode_id", "execution")}
    did = out.get("decision_id")
    if did and (did, plan_date, str(out.get("ticker") or "").strip()) not in own_ids:
        out.pop("decision_id")
    return out


def normalize_authored_plan(plan: dict, ledger_path: Path | None = None) -> dict:
    """Fill deterministic v2 ids/defaults before postflight validation."""
    plan_date = plan.get("date") or _cal.hkt_today().isoformat()
    source = plan.get("decisions") or []
    for index, row in enumerate(source):
        if (not isinstance(row, dict) or not isinstance(row.get('strategy_id'), str)
                or row['strategy_id'] not in STRATEGIES):
            raise ValueError(f'decision[{index}] requires a registered strategy_id')
    existing = load_decisions(ledger_path)
    own_ids = {(d.get("decision_id"), d.get("plan_date"), d.get("ticker")) for d in existing}
    normalized = [
        _materialize_decision(_harness_owned_ids(item, plan_date, own_ids), plan_date, i, item["strategy_id"])
        for i, item in enumerate(source)
    ]
    for row in normalized:
        if plan.get("context_generation_id"):
            row["context_generation_id"] = plan["context_generation_id"]
    assign_episode_ids(existing + normalized)
    out = {k: v for k, v in plan.items() if k != "actions"}
    if "book" in out:
        out["book"] = {**out["book"], **plan_totals(out)}
    out["schema_version"] = SCHEMA_VERSION
    out["decisions"] = normalized
    return out


def load_decisions(path: Path | None = None) -> list[dict]:
    path = path if path is not None else ledger_path()
    if not path.exists():
        return []
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError as e:
            raise ValueError(f"{path}:{n}: {e}") from e
    return out


def write_decisions(decisions: list[dict], path: Path | None = None) -> None:
    """Replace the ledger with `decisions`, atomically and as valid JSON.

    `load_decisions` above parses every line back and raises on the first one
    it cannot read, so a ledger this wrote with a bare `NaN` in it is a ledger
    nothing can load again — and `evaluation` carries computed ratios, which
    is exactly where a division by a halted session's zero range lands
    (#1733). `jsonl_line` is the same sanitize-report-then-`allow_nan=False`
    path every other writer here goes through.
    """
    path = path if path is not None else ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(
        jsonl_line(d, label=f"{path.name}:{d.get('decision_id', '?')}")
        for d in decisions
    )
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _unknown_execution() -> dict:
    return {"status": "unknown", "detected_at": None, "source": None}


def upsert_plan_decisions(
    plan: dict, path: Path | None = None,
    ledger: list[dict] | None = None, write: bool = True,
) -> tuple[int, int]:
    """Upsert one plan's decisions into the ledger.

    Callers orchestrating several ledger steps in one invocation (#916) pass
    their already-loaded ``ledger`` and ``write=False``, then settle and write
    once; standalone callers keep the old load-mutate-write behavior.

    Only a normalized plan may be booked. `decision_id` is the upsert key, so a
    plan whose decisions still lack one is not a plan with some fields missing —
    every decision keys on ``None``: the first is inserted and each later one is
    `update`d onto it, and the day lands as a single row carrying the last
    decision's ticker and the *union* of all their field sets. That row then
    fails `validate_decision` forever, and because `ops/system_check.py` reads
    the ledger from `.githooks/pre-push`, one of them blocks every push from the
    host until a human deletes it — not just the brief's own commit. On
    2026-09-16 the 08:03 brief booked nine decisions as one such row; it and the
    09:34 portfolio commit both sat unpushed with origin four hours stale.

    `normalize_authored_plan` is what fills the ids, and it deliberately
    declines to run over an authored semantic error — so the un-normalized plan
    is a state postflight can actually reach, not a programming error it can
    only hit through a typo. Raising is still right here: the ledger cannot
    name these rows, so it must not hold them, and the caller is the layer that
    knows whether that is a warn or a crash.
    """
    path = path if path is not None else ledger_path()
    if ledger is None and write:
        with ledger_lock(path):
            return upsert_plan_decisions(plan, path, load_decisions(path), write=True)
    unkeyed = [i for i, d in enumerate(plan.get("decisions") or [])
               if not d.get("decision_id")]
    if unkeyed:
        raise ValueError(
            "refusing to book an un-normalized plan: decision(s) "
            f"{unkeyed} have no decision_id; run normalize_authored_plan first"
        )
    existing = ledger if ledger is not None else load_decisions(path)
    # A plan is the complete authored set for its date, not an append-only
    # batch. A correction can change an action (and therefore its id) or drop
    # a decision; keeping the old row would orphan it from the canonical plan.
    # Reconcile before any mutation so a protected execution refuses the whole
    # revision without changing the caller's in-memory ledger or disk.
    plan_date = plan.get("date")
    incoming = plan.get("decisions") or []
    if plan_date and (not incoming or any(d.get("plan_date") != plan_date for d in incoming)):
        raise ValueError("refusing to reconcile an empty or date-mismatched plan")
    from clawock.decision.daily_action import duplicates
    if plan_date and (conflicts := list(duplicates(incoming))):
        raise ValueError(', '.join(conflicts))
    incoming_ids = {d["decision_id"] for d in incoming}
    superseded = [d for d in existing
                  if plan_date and d.get("schema_version") == SCHEMA_VERSION
                  and d.get("plan_date") == plan_date
                  and d.get("decision_id") not in incoming_ids]
    protected = [d["decision_id"] for d in superseded
                 if (d.get("execution") or {}).get("status") not in {None, "unknown"}
                 or (d.get("evaluation") or {}).get("status") not in {None, "pending"}]
    if protected:
        raise ValueError(f"refusing to supersede recorded decisions: {protected}")
    superseded_ids = {d["decision_id"] for d in superseded}
    existing[:] = [d for d in existing if d.get("decision_id") not in superseded_ids]
    by_id = {d.get("decision_id"): d for d in existing}
    inserted = updated = 0
    for d in plan.get("decisions") or []:
        did = d.get("decision_id")
        if did in by_id:
            old = by_id[did]
            # Preserve live evaluation/execution while refreshing authored fields.
            replacement = {**d, "execution": old.get("execution") or _unknown_execution()}
            if "evaluation" in old:
                replacement["evaluation"] = old["evaluation"]
            old.clear()
            old.update(replacement)
            updated += 1
        else:
            # A row the ledger has never held has no execution history, whatever
            # the plan says about itself (#2832).
            d = {**d, "execution": _unknown_execution()}
            existing.append(d)
            by_id[did] = d
            inserted += 1
    assign_episode_ids(existing)
    if write:
        write_decisions(existing, path)
    return inserted, updated


# ---------------------------------------------------------------------------
# Canonical bars — the only thing allowed to decide whether a condition fired.
#
# Settlement used to read `memory/snapshots/{date}.json`, a *portfolio* file whose
# prices carry the vintage of whatever cron fetched them. Measured on 00100 across
# 15 snapshots, `current_price` was the previous close 7 times, that day's close 3
# times, and an intraday print 5 times — so "T+1" was really "the next snapshot's
# quote". Worse, `day_high`/`day_low` are carried forward for live positions: 00100
# showed the identical (738.0, 744.5, 731.0) on four consecutive sessions. Judging
# `price_above` against that invented triggers that never fired (07226 2026-05-27
# read a stored high of 4.192 against a real 3.96) and discarded ones that did
# (00100 2026-05-18 read 744.5 against a real 827.5, dropping a winner).
#
# `memory/bars/` is session-dated, unadjusted, and never contains an unfinished
# session. The workspace bar writer owns the store's refresh contract.
# ---------------------------------------------------------------------------

_ACTION_GENERATION = distributions.generation
_BAR_CACHE: dict[tuple[Path, str], dict] = {}
_SESSION_CACHE: dict[tuple[Path, str], list[str]] = {}


_BAR_ROOT: ContextVar[Path | None] = ContextVar("decision_bar_root", default=None)


@contextlib.contextmanager
def pin_bar_source():
    """Resolve the workspace once for a projection; keep each batch's reads fresh."""
    token = _BAR_ROOT.set(_BAR_ROOT.get() or bars_dir())
    try:
        yield
    finally:
        _BAR_ROOT.reset(token)


def _read_bar_file(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"bars": {}}
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read canonical bars {path}: {exc}") from exc
    rows = doc.get("bars") if isinstance(doc, dict) else None
    if not isinstance(rows, dict) or any(not isinstance(row, dict) for row in rows.values()):
        raise ValueError(f"invalid canonical bars {path}: expected a mapping of sessions to bars")
    from clawock.market_data.integrity import valid_bar_date

    for day in rows:
        if not valid_bar_date(day):
            raise ValueError(f"invalid canonical bar session in {path}: {day!r}")
    return doc


def load_ticker_bars(ticker: str) -> dict:
    """Session bars for one ticker. An absent file is empty; a bad read raises."""
    root = _BAR_ROOT.get() or bars_dir()
    key = (root, ticker)
    global _ACTION_GENERATION
    if _ACTION_GENERATION != distributions.generation:
        _BAR_CACHE.clear()
        _ACTION_GENERATION = distributions.generation
    if key not in _BAR_CACHE:
        from clawock.market_data.integrity import flag_implausible_moves
        from clawock.market_data.bars import leverage_context

        def stored_bars(symbol):
            return _read_bar_file(root / f"{symbol}.json")["bars"]

        # A leveraged fund is graded with its underlying's bars from the
        # same store: a 2x move that the underlying explains is not suspect.
        rows = stored_bars(ticker)
        _BAR_CACHE[key] = flag_implausible_moves(
            rows, **leverage_context(ticker, stored_bars, strict=True)) if rows else {}
    return _BAR_CACHE[key]

def bar(ticker: str, day: str) -> dict | None:
    return load_ticker_bars(ticker).get(day)


def ticker_retired(ticker: str) -> bool:
    """Whether the store *declares* this instrument retired — never an inference.

    This has to be a fact someone wrote down (market_data.bars' MANIFEST), because
    the obvious shortcut — "the session we want is past this ticker's newest bar" —
    cannot tell a retired line apart from a writer that stopped running for it. Under
    that shortcut a frozen active ticker had its decisions filed as
    instrument_inactive and quietly left the denominator, which is the same
    silent-shrinkage failure `leg_sessions` above refuses to commit.
    """
    return bool(_read_bar_file((_BAR_ROOT.get() or bars_dir()) / f"{ticker}.json").get("retired", False))


def leg_sessions(leg: str) -> list[str]:
    """Sessions this leg's bar store actually holds data for.

    NB this answers "do we have the data", never "was the market open" — those are
    different questions and conflating them is a bug: on 2026-07-15 the US market is
    open and simply has not closed yet, so no bar exists. Reading that absence as a
    holiday would file 10 live decisions as "market_closed" and quietly drop them
    from the denominator. `trading_calendar` is the authority on open/closed.
    """
    root = _BAR_ROOT.get() or bars_dir()
    key = (root, leg)
    if key not in _SESSION_CACHE:
        days: set[str] = set()
        for p in root.glob("*.json"):
            doc = _read_bar_file(p)
            if doc.get("leg") == leg:
                days.update(doc["bars"])
        _SESSION_CACHE[key] = sorted(days)
    return _SESSION_CACHE[key]


def is_session(leg: str, day: str) -> bool:
    """Was this market open on this date? Calendar only — never inferred from data."""
    try:
        return _cal.is_trading_day(leg.lower(), date.fromisoformat(day))
    except Exception:
        return False


def next_sessions(leg: str, after: str, count: int = 1) -> list[str]:
    """The next ``count`` trading sessions strictly after ``after``, per the calendar.

    Counting sessions rather than calendar days is what makes T+1 mean T+1 across a
    weekend or a holiday — and a leg never borrows the other leg's calendar.
    """
    out: list[str] = []
    d = date.fromisoformat(after)
    for _ in range(40):
        d += timedelta(days=1)
        iso = d.isoformat()
        if is_session(leg, iso):
            out.append(iso)
            if len(out) == count:
                break
    return out


def last_closed_session(leg: str) -> str | None:
    """Newest session whose bar we would expect to exist by now."""
    sess = leg_sessions(leg)
    return sess[-1] if sess else None


def evaluation_session(decision: dict) -> tuple[str | None, str]:
    """Which session actually grades this decision, and why.

    The brief is authored 08:00 HKT, before HK opens (09:30 HKT) and long before the
    US does (09:30 ET) — so on a normal trading day both legs are graded by
    `plan_date`'s own session.

    Three things break that:

    * **Weekend briefs.** 15 decisions carry a Sunday plan_date (2026-05-17 and
      2026-05-31); they were written for the Monday and there is no Sunday session.
      They map forward to the next session explicitly.
    * **Weekday holidays.** A weekday with no session is NOT rolled forward. Rolling
      would re-point ROBN's 2026-07-03 call (US shut for Independence Day) at 07-06
      and grade it against three days of information its author never had.
    * **Corrupt authoring timestamps.** 10 decisions claim `plan_date=2026-06-01`
      but were written `2026-06-02T08:00`. They cannot be graded on 06-01 (the
      author had not written them yet) and must not be moved to 06-02 either, where
      a real 06-02 brief already exists and would be double-counted.
    """
    pd = decision.get("plan_date")
    leg = decision.get("leg") or ("HK" if str(decision.get("ticker", "")).isdigit() else "US")
    if not pd:
        return None, "no_plan_date"
    try:
        date.fromisoformat(pd)
    except ValueError:
        return None, "bad_plan_date"

    created = (decision.get("created_at") or "")[:10]
    if created and created > pd:
        return None, "invalid_authored_timestamp"

    if not is_session(leg, pd):
        if date.fromisoformat(pd).weekday() >= 5:
            nxt = next_sessions(leg, pd, 1)
            return (nxt[0], "weekend_brief_graded_next_session") if nxt else (None, "no_session_after_weekend")
        return None, "market_closed"
    return pd, "plan_date"


def condition_execution(decision: dict, day_bar: dict | None) -> tuple[bool | None, float | None, str]:
    """(fired, fill_price, reason) for one decision against one canonical bar.

    Fills are gap-aware. A stop at 100 that gaps open to 92 does not fill at 100 —
    assuming it did would hand every gapped trigger a free 8%. So a crossing inside
    the session fills at the trigger, and a gap straight through it fills at the
    open. Still assumes zero slippage and available liquidity, which is why the
    evaluation records ``fill_assumed``.
    """
    cond = decision.get("condition") or {}
    ctype = cond.get("type") or "manual"
    action = decision.get("action")
    if day_bar is None:
        return None, None, "no_bar"
    if not is_structurally_sane(day_bar):
        return None, None, "invalid_ohlc"
    if day_bar.get("implausible_move"):
        return None, None, "implausible_move"
    if day_bar.get("degenerate"):
        return None, None, "degenerate_bar"

    o, h, l = (float(day_bar[key]) for key in ("open", "high", "low"))

    # hold/watch take no action. There is no fill: the position is simply carried,
    # so the open is a *reference* price, not an execution. Their `condition` is
    # normally an exit/invalidation level rather than an entry trigger, and it is
    # deliberately NOT evaluated here — grading a stop as if it were an entry is
    # what let `by_condition` mix two opposite meanings.
    if action in PASSIVE_ACTIONS:
        return True, o, "stance_at_open"
    if ctype in ("always", "open"):
        return True, o, "session_open"

    trigger = _float(cond.get("price"))
    if ctype == "price_above" and trigger is not None:
        if h < trigger:
            return False, None, "high_below_trigger"
        return True, max(o, trigger), ("gap_through" if o >= trigger else "intraday_cross")
    if ctype == "price_below" and trigger is not None:
        if l > trigger:
            return False, None, "low_above_trigger"
        return True, min(o, trigger), ("gap_through" if o <= trigger else "intraday_cross")

    # event / manual / index need human evidence; never fabricate a trigger.
    return None, None, "needs_human_evidence"


def _benefit(action: str, entry: float | None, later: float | None) -> tuple[float | None, float | None]:
    if not entry or later is None:
        return None, None
    underlying = _float((later - entry) / entry * 100)
    if underlying is None:
        return None, None
    advantage = -underlying if action in SELL_ACTIONS else underlying
    return round(underlying, 4), round(advantage, 4)


def _outcome(benefit: float | None) -> str:
    """win / loss / flat.

    Zero used to fall through to "loss", and the value was rounded to 4dp before the
    comparison — so a call that moved nothing, or moved less than 0.00005%, was
    recorded as wrong. Exact-zero is its own thing.
    """
    if benefit is None:
        return "pending"
    if benefit > 0:
        return "win"
    if benefit < 0:
        return "loss"
    return "flat"


def _trigger_window(d, *, ticker, leg, candidate_sessions, today):
    """Scan the confirmation window for the session the condition traded in.

    Returns every reading the scan can end on: the sessions that were really
    evaluated, the fill (`fired` True/False/None with its price and reason),
    and the session each early exit stopped at — pending, missing, degenerate,
    implausible, invalidated. Which of them wins is `settle_decisions`' call.
    """
    evaluated = []
    fired = fill = fill_reason = None
    trigger_session = None
    pending_session = None
    missing_session = None
    degenerate_session = None
    implausible_session = None
    invalid_bar_session = None
    invalidated_session = None
    invalidation = _float(d.get("invalidation_price"))
    for candidate in candidate_sessions:
        day_bar = bar(ticker, candidate)
        if day_bar is None:
            if candidate >= today or candidate > (last_closed_session(leg) or ""):
                pending_session = candidate
                break
            missing_session = candidate
            break
        # A suspect traded session cannot be skipped as if nothing traded:
        # a later clean bar cannot prove the trigger/invalidation order.
        if not is_structurally_sane(day_bar):
            invalid_bar_session = candidate
            break
        if day_bar.get("implausible_move"):
            implausible_session = candidate
            break
        # A zero-width bar is retained by the canonical store so downstream
        # readers can distinguish a halted/untraded session from missing
        # data. It is not evidence that either a trigger or an invalidation
        # traded, so do not feed it to either test.
        if day_bar.get("degenerate"):
            degenerate_session = candidate
            continue
        evaluated.append(candidate)
        # An authorised add is cancelled as soon as its risk line trades.
        # We intentionally treat an ambiguous same-day low-below/high-above
        # bar as invalidated: daily OHLC cannot prove the trigger happened
        # first, and optimism here would be lookahead by assumption.
        if (
            d.get("action") in ADD_ACTIONS
            and invalidation is not None
            and float(day_bar["low"]) <= invalidation
        ):
            invalidated_session = candidate
            fired, fill, fill_reason = False, None, "invalidation_traded"
            break
        fired, fill, fill_reason = condition_execution(d, day_bar)
        if fired is True or fired is None:
            trigger_session = candidate if fired is True else None
            break
    return {
        'evaluated': evaluated, 'fired': fired, 'fill': fill, 'fill_reason': fill_reason,
        'trigger_session': trigger_session, 'pending_session': pending_session,
        'missing_session': missing_session, 'degenerate_session': degenerate_session,
        'implausible_session': implausible_session, 'invalid_bar_session': invalid_bar_session,
        'invalidated_session': invalidated_session,
    }


def _window_refusal(scan, *, ticker, leg):
    """The evaluation fields for a window that cannot be settled at all, or None.

    Order matters and is the settlement policy: a suspect bar outranks a missing
    one, which outranks a session that has not closed, which outranks a window
    whose only bars were degenerate.
    """
    evaluated = scan['evaluated']
    pending_session, missing_session = scan['pending_session'], scan['missing_session']
    degenerate_session, implausible_session = scan['degenerate_session'], scan['implausible_session']
    invalidated_session = scan['invalidated_session']
    invalid_bar_session = scan['invalid_bar_session']
    if invalid_bar_session is not None or implausible_session is not None:
        return {"triggered": None, "status": "not_evaluable", "outcome": "unknown",
                "not_evaluable_reason": "invalid_ohlc" if invalid_bar_session else "implausible_move",
                "trigger_session": invalid_bar_session or implausible_session,
                "evaluation_schema_version": EVAL_SCHEMA_VERSION}
    if missing_session is not None:
        inactive = ticker_retired(ticker)
        return {
            "triggered": None,
            "status": "not_evaluable",
            "outcome": "unknown",
            "not_evaluable_reason": (
                "instrument_inactive" if inactive else "bar_missing"
            ),
            "trigger_session": missing_session,
        }
    if not evaluated and pending_session:
        # The market WAS open (the calendar said so) but we have no bar. Either
        # the session has not closed yet — which is pending, not unevaluable —
        # or this instrument genuinely did not trade (not yet listed, halted, or
        # retired — an instrument declared `retired` in market_data.bars' MANIFEST).
        last = last_closed_session(leg) or ""
        if pending_session > last:
            return {"triggered": None, "status": "pending", "outcome": "pending",
                    "pending_reason": "session_not_final", "trigger_session": pending_session}
        inactive = ticker_retired(ticker)
        return {"triggered": None, "status": "not_evaluable", "outcome": "unknown",
                "not_evaluable_reason": "instrument_inactive" if inactive else "bar_missing",
                "trigger_session": pending_session}

    # Only when the window held no real bar at all is there nothing to
    # settle on. A real bar that says False is evidence — the same evidence
    # a real bar that says True is allowed to be one branch up — so it must
    # still settle as `not_triggered`, not be rewritten into unknown by the
    # halted session next to it (#1719).
    if (
        degenerate_session is not None
        and not evaluated
        and invalidated_session is None
    ):
        return {
            "triggered": None,
            "status": "not_evaluable",
            "outcome": "unknown",
            "not_evaluable_reason": "degenerate_bar",
            "trigger_session": degenerate_session,
            "evaluation_schema_version": EVAL_SCHEMA_VERSION,
        }
    return None


def _mark_horizons(d, *, ticker, leg, entry, fill_session, today):
    """Price a fill at T+1, T+5 and T+20 from canonical closes; the evaluation fields to set.

    A mark that cannot be taken says why: the session is not final, its bar is
    missing or pending, or the path from the fill crosses a suspect bar.
    """
    out = {}
    marks = next_sessions(leg, fill_session, 20)
    last_mark = marks[-1] if marks else fill_session
    suspect_days = {}
    for day, row in load_ticker_bars(ticker).items():
        if fill_session < day <= last_mark and day < today:
            if not is_structurally_sane(row):
                suspect_days[day] = "invalid_ohlc"
            elif row.get("implausible_move"):
                suspect_days[day] = "implausible_move"

    def suspect_reason(mark):
        first = min((day for day in suspect_days if day <= mark), default=None)
        return suspect_days.get(first)

    b1 = b5 = b20 = u1 = None
    m1 = m5 = m20 = None
    reason = None
    if marks:
        m1 = marks[0]
        nb = bar(ticker, m1)
        if m1 >= today:
            # Belt and braces: the bar store never holds an unfinished
            # session, but a mark dated today must not score regardless of
            # where the price came from. This is the defect that let a
            # settled call flip win/loss with the intraday tape.
            reason = "session_not_final"
        elif nb is None:
            # "Has not closed yet" vs "this instrument had no bar for a
            # session that did happen" are different facts.
            reason = ("mark_pending" if m1 > (last_closed_session(leg) or "")
                      else "mark_bar_missing")
        else:
            reason = suspect_reason(m1)
            if reason is None and nb.get("degenerate"):
                reason = "degenerate_bar"
            if reason is None:
                u1, b1 = _benefit(d.get("action"), entry, float(nb["close"]))
                if b1 is None:
                    reason = "mark_return_nonfinite"
    def longer_mark(mark):
        # A mark that has not come due needs no diagnostic. A completed
        # session with a missing bar must remain distinguishable from it.
        if mark >= today:
            return None, None
        target = bar(ticker, mark)
        if target is None:
            if mark <= (last_closed_session(leg) or ""):
                return None, "mark_bar_missing"
            return None, None
        reason = suspect_reason(mark)
        if reason is None and target.get("degenerate"):
            reason = "degenerate_bar"
        if reason:
            return None, reason
        benefit = _benefit(d.get("action"), entry, float(target["close"]))[1]
        return benefit, "mark_return_nonfinite" if benefit is None else None

    r5 = r20 = None
    if len(marks) >= 5:
        m5 = marks[4]
        b5, r5 = longer_mark(m5)
    if len(marks) >= 20:
        m20 = marks[19]
        b20, r20 = longer_mark(m20)
    out.update({
        "status": "settled" if b1 is not None else "pending",
        "outcome": _outcome(b1),
        "underlying_return_t1_pct": u1,
        "benefit_t1_pct": b1,
        "benefit_t5_pct": b5,
        "benefit_t20_pct": b20,
        "mark_t1_session": m1 if b1 is not None else None,
        "mark_t5_session": m5 if b5 is not None else None,
        "mark_t20_session": m20 if b20 is not None else None,
        "mark_horizon": "open_of_session_to_close_of_next_session",
    })
    for key, why in (("mark_t5_reason", r5), ("mark_t20_reason", r20)):
        if why:
            out[key] = why
    if b1 is None and reason in {"implausible_move", "invalid_ohlc", "mark_return_nonfinite", "degenerate_bar"}:
        out.update({"status": "not_evaluable", "outcome": "unknown",
                   "not_evaluable_reason": reason})
    elif b1 is None and reason:
        out["pending_reason"] = reason
    return out


def settle_decisions(decisions: list[dict], now_date: str | None = None) -> int:
    """Recompute trigger and T+1/T+5 outcomes from canonical bars, in place.

    Every price here is a session-dated close from `memory/bars/`. An unfinished
    session is never in that store, so today cannot score anything — the intraday
    cron rewriting today's snapshot used to flip settled calls between win and loss
    on nothing but the tape.

    Preserves `episode_id`, `execution` and `override`: this recomputes the
    evaluation only. Mixing an episode-rule change into the same pass would make the
    resulting metric shift impossible to attribute.
    """
    today = now_date or datetime.now(HKT).date().isoformat()
    changed = 0
    updates = []
    root = _BAR_ROOT.get() or bars_dir()
    tickers = set()
    legs = set()
    for d in decisions:
        plan_date = d.get("plan_date")
        if not plan_date or plan_date > today:
            continue
        before = json.dumps(d.get("evaluation"), sort_keys=True)
        ticker = d.get("ticker")
        leg = d.get("leg") or ("HK" if str(ticker or "").isdigit() else "US")
        # Use fresh reads for each batch, while sharing them across its decisions.
        if ticker not in tickers:
            _BAR_CACHE.pop((root, ticker), None)
            tickers.add(ticker)
        if leg not in legs:
            _SESSION_CACHE.pop((root, leg), None)
            legs.add(leg)
        ev = dict(d.get("evaluation") or {})
        updates.append((d, ev))
        # Wipe derived fields so a stale value can never survive a rule change.
        for k in ("triggered", "trigger_session", "execution_price", "capital", "status",
                  "outcome", "underlying_return_t1_pct", "benefit_t1_pct", "benefit_t5_pct",
                  "benefit_t20_pct",
                  "fill_reason", "fill_assumed", "fill_model", "session_reason",
                  "not_evaluable_reason", "mark_t1_session", "mark_t5_session",
                  "mark_t20_session", "mark_t5_reason", "mark_t20_reason",
                  "evaluation_mode", "reference_price", "reference_reason",
                  "condition_role", "pending_reason", "mark_horizon",
                  "evaluation_schema_version"):
            ev.pop(k, None)

        sess, sess_reason = evaluation_session(d)
        ev["session_reason"] = sess_reason
        if sess is None:
            ev.update({"triggered": None, "status": "not_evaluable", "outcome": "unknown",
                       "not_evaluable_reason": sess_reason})
            if json.dumps(ev, sort_keys=True) != before:
                changed += 1
            continue

        condition = d.get("condition") or {}
        window = max(1, min(10, _int(condition.get("valid_for_sessions")) or 1))
        candidate_sessions = [sess]
        if window > 1:
            candidate_sessions += next_sessions(leg, sess, window - 1)
        scan = _trigger_window(d, ticker=ticker, leg=leg,
                               candidate_sessions=candidate_sessions, today=today)
        evaluated, fired, fill, fill_reason = (
            scan['evaluated'], scan['fired'], scan['fill'], scan['fill_reason'])
        trigger_session, pending_session = scan['trigger_session'], scan['pending_session']
        invalidated_session = scan['invalidated_session']
        refusal = _window_refusal(scan, ticker=ticker, leg=leg)
        if refusal is not None:
            ev.update(refusal)
            if json.dumps(ev, sort_keys=True) != before:
                changed += 1
            continue

        shares = _int((d.get("size") or {}).get("shares"))
        passive = d.get("action") in PASSIVE_ACTIONS
        ev["evaluation_schema_version"] = EVAL_SCHEMA_VERSION
        if passive:
            # No trade happened, so nothing may look like one. `reference_price` is
            # the first tradable price after publication; execution_price/fill_model
            # stay absent so a stance can never be counted as a fill.
            ev.update({
                "triggered": True,
                "trigger_session": trigger_session or sess,
                "evaluation_mode": "passive_stance",
                "reference_price": fill,
                "reference_reason": "first_tradable_price_after_publication",
                "condition_role": "invalidation",
                "fill_assumed": False,
            })
        else:
            ev.update({
                "triggered": fired,
                "trigger_session": trigger_session if fired else None,
                "evaluation_mode": "active_fill",
                "condition_role": "entry",
                "execution_price": fill,
                "capital": _float(round(fill * shares, 2)) if fill and shares else None,
                "fill_reason": fill_reason,
                "fill_assumed": bool(fired),
                "fill_model": "daily_ohlc_gap_aware_v1" if fired else None,
            })
        if fired is False:
            if invalidated_session:
                ev.update({
                    "status": "not_triggered", "outcome": "not_triggered",
                    "not_evaluable_reason": "campaign_invalidated",
                    "trigger_session": invalidated_session,
                })
            elif pending_session and len(evaluated) < window:
                ev.update({
                    "status": "pending", "outcome": "pending",
                    "pending_reason": "confirmation_window_open",
                    "trigger_session": pending_session,
                })
            else:
                ev.update({"status": "not_triggered", "outcome": "not_triggered"})
        elif fired is None:
            ev.update({"status": "not_evaluable", "outcome": "unknown",
                       "not_evaluable_reason": fill_reason})
        else:
            entry = fill
            fill_session = trigger_session or sess
            ev.update(_mark_horizons(d, ticker=ticker, leg=leg, entry=entry,
                                     fill_session=fill_session, today=today))
        if json.dumps(ev, sort_keys=True) != before:
            changed += 1
    # Publish evaluations only after the entire batch has read successfully.
    for d, ev in updates:
        d["evaluation"] = ev
    return changed


def _portfolio_trades(portfolio: dict) -> list[dict]:
    """Flatten the broker-truth trade ledger with stable in-document identities."""
    out = []
    for region, leg in (("hk_stocks", "HK"), ("us_stocks", "US")):
        holdings = ((portfolio.get("portfolios") or {}).get(region) or {}).get("holdings") or []
        for holding_index, holding in enumerate(ledger_rows(holdings)):
            ticker = str(holding.get("ticker") or holding.get("code") or "")
            for trade_index, trade in enumerate(ledger_rows(holding.get("trades"))):
                row = copy.deepcopy(trade)
                row.update({
                    "ticker": ticker,
                    "leg": leg,
                    "_trade_id": f"{region}:{holding_index}:{trade_index}",
                })
                out.append(row)
    return out


def match_real_executions(decisions: list[dict], portfolio: dict) -> dict[str, dict]:
    """Strict one-to-one ledger matches for actual fills.

    A match requires same ticker, session date, direction and share count.  If one
    trade could satisfy several decisions (or vice versa), no fill is attributed:
    without a transaction/group id, choosing one would be hindsight fabrication.
    """
    trades = _portfolio_trades(portfolio)
    candidates: dict[str, list[dict]] = {}
    reverse: dict[str, list[str]] = defaultdict(list)
    for decision in decisions:
        did = decision.get("decision_id")
        ev = decision.get("evaluation") or {}
        execution = decision.get("execution") or {}
        shares = _float((decision.get("size") or {}).get("shares"))
        if (not did or execution.get("status") != "followed"
                or ev.get("triggered") is not True or shares is None or shares <= 0
                or decision.get("action") not in ACTIVE_ACTIONS):
            continue
        direction = "sell" if decision.get("action") in SELL_ACTIONS else "buy"
        session = ev.get("trigger_session")
        rows = [
            t for t in trades
            if t.get("ticker") == decision.get("ticker")
            and trade_session_date(t["leg"].lower(), t) == session
            and str(t.get("action") or "").lower() == direction
            and _float(t.get("shares")) == shares
            and _float(t.get("price")) is not None
        ]
        candidates[did] = rows
        for trade in rows:
            reverse[trade["_trade_id"]].append(did)

    matched = {}
    for did, rows in candidates.items():
        if len(rows) == 1 and len(reverse[rows[0]["_trade_id"]]) == 1:
            matched[did] = rows[0]
    return matched


def _audit_path(decision: dict, max_sessions: int = 6) -> tuple[list[dict], dict]:
    """Canonical post-authoring OHLC path, never a portfolio snapshot."""
    ev = decision.get("evaluation") or {}
    start = ev.get("trigger_session")
    if not start:
        start, _ = evaluation_session(decision)
    bars = load_ticker_bars(str(decision.get("ticker") or ""))
    dates = [day for day in sorted(bars) if start and day >= start]
    end = ev.get("mark_t5_session")
    if end:
        dates = [day for day in dates if day <= end]
    dates = dates[:max_sessions]
    path = []
    for day in dates:
        raw = bars[day]
        path.append({
            "session": day,
            "open": _float(raw.get("open")),
            "high": _float(raw.get("high")),
            "low": _float(raw.get("low")),
            "close": _float(raw.get("close")),
        })
    expected = max_sessions if start else 0
    coverage = {
        "canonical_only": True,
        "adjustment": "raw",
        "path_points": len(path),
        "expected_points": expected,
        "path_complete": bool(path) and (bool(end) or len(path) >= expected),
        "start_session": start,
        "end_session": path[-1]["session"] if path else None,
    }
    return path, coverage


def _event_quantiles(values: list[float]) -> dict | None:
    if not values:
        return None
    ordered = sorted(values)

    def q(frac):
        pos = frac * (len(ordered) - 1)
        lo = int(math.floor(pos))
        hi = int(math.ceil(pos))
        if lo == hi:
            return ordered[lo]
        return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)

    return {
        "min": round(ordered[0], 2),
        "p10": round(q(.10), 2),
        "p25": round(q(.25), 2),
        "median": round(statistics.median(ordered), 2),
        "p75": round(q(.75), 2),
        "p90": round(q(.90), 2),
        "max": round(ordered[-1], 2),
    }


def _paired_block_ci(events: list[dict], samples: int = 2000) -> list[float] | None:
    """Paired bootstrap of median bps over ticker/date/episode blocks."""
    groups: dict[tuple, list[float]] = defaultdict(list)
    for event in events:
        groups[(
            event.get("ticker"), event.get("session"), event.get("episode_id")
        )].append(float(event["improvement_bps"]))
    blocks = sorted(groups)
    if len(blocks) < 3:
        return None
    rnd = random.Random(seeds.seed('decision_cluster_bootstrap'))
    draws = []
    for _ in range(samples):
        values = []
        for _ in blocks:
            values.extend(groups[rnd.choice(blocks)])
        draws.append(statistics.median(values))
    draws.sort()
    return [
        round(draws[int(.025 * (len(draws) - 1))], 2),
        round(draws[int(.975 * (len(draws) - 1))], 2),
    ]


def compute_timing_diagnostic(decisions: list[dict], portfolio: dict,
                              matched: dict[str, dict] | None = None) -> dict:
    """Single-event close benchmark for uniquely matched real executions.

    Sell: shares × (actual fill − same-day close)
    Buy:  shares × (same-day close − actual fill)

    Different tickers are never paired as a swap.  HKD and USD are never summed.
    """
    matched = matched if matched is not None else match_real_executions(decisions, portfolio)
    events = []
    for decision in decisions:
        trade = matched.get(decision.get("decision_id"))
        if not trade:
            continue
        ev = decision.get("evaluation") or {}
        session = ev.get("trigger_session")
        close_bar = bar(str(decision.get("ticker") or ""), session) if session else None
        close = _float((close_bar or {}).get("close"))
        price = _float(trade.get("price"))
        shares = _float(trade.get("shares"))
        if close is None or close <= 0 or price is None or not shares:
            continue
        sell = decision.get("action") in SELL_ACTIONS
        per_share = (price - close) if sell else (close - price)
        currency = "HKD" if decision.get("leg") == "HK" else "USD"
        events.append({
            "decision_id": decision.get("decision_id"),
            "episode_id": decision.get("episode_id"),
            "ticker": decision.get("ticker"),
            "session": session,
            "direction": "sell" if sell else "buy",
            "shares": shares,
            "ai_execution_price": price,
            "same_day_close": close,
            "improvement_amount": round(shares * per_share, 2),
            "currency": currency,
            "improvement_bps": round(per_share / close * 10000, 2),
            "pair_key": {
                "ticker": decision.get("ticker"),
                "date": session,
                "episode_id": decision.get("episode_id"),
                "direction": "sell" if sell else "buy",
                "shares": shares,
            },
        })

    by_currency = {}
    for currency in ("HKD", "USD"):
        rows = [row for row in events if row["currency"] == currency]
        blocks = {
            (row["ticker"], row["session"], row["episode_id"])
            for row in rows
        }
        by_currency[currency] = {
            "n_events": len(rows),
            "n_blocks": len(blocks),
            "median_bps": (
                round(statistics.median(row["improvement_bps"] for row in rows), 2)
                if rows else None
            ),
            "paired_ci95_bps": _paired_block_ci(rows),
            "distribution_bps": _event_quantiles(
                [row["improvement_bps"] for row in rows]),
            "events": rows,
        }
    return {
        "method": "same_ticker_same_day_same_direction_same_shares_close_benchmark",
        "claim": "触发价 vs 同日收盘执行好多少",
        "ci_method": "paired block bootstrap by ticker/date/episode",
        "cross_ticker_swaps_excluded": True,
        "swap_pairing_requires_transaction_group_id": True,
        "by_currency": by_currency,
    }


def build_audit_sidecar(decisions: list[dict], portfolio: dict,
                        as_of: str | None = None,
                        include_records: bool = True) -> dict:
    """Immutable-authorship audit view keyed by decision_id, with all states.

    ``records`` is the full per-decision audit trail (~700KB). It is a pure
    derivation of ``decisions`` — recomputed on every build — so it is fully
    reversible and does not need to be shipped. The published dashboard sidecar
    passes ``include_records=False``: the dashboard only reads
    ``timing_diagnostic``, so sending the whole trail to every visitor was dead
    weight. Callers that actually want the trail (tests, ad-hoc recompute) keep
    the default and get it back with no recomputation cost.
    """
    # schema_version 0 is the mind ledger (see validate_mind_record): it has no
    # evaluation, so counting it here would read as one more pending plan (#3159).
    mind_records = sum(1 for d in decisions if d.get("schema_version") == 0)
    decisions = [d for d in decisions if d.get("schema_version") != 0]
    matched = match_real_executions(decisions, portfolio)
    records = []
    for decision in sorted(
            decisions, key=lambda d: (d.get("plan_date", ""), d.get("decision_id", "")),
            reverse=True):
        ev = decision.get("evaluation") or {}
        trade = matched.get(decision.get("decision_id"))
        path, coverage = _audit_path(decision)
        actual = {
            "status": (decision.get("execution") or {}).get("status", "unknown"),
            "matched": bool(trade),
            "price": _float((trade or {}).get("price")),
            "shares": _float((trade or {}).get("shares")),
            "session": (trade or {}).get("date"),
            "source": "portfolio.trades" if trade else None,
        }
        records.append({
            "decision_id": decision.get("decision_id"),
            "episode_id": decision.get("episode_id"),
            "plan_date": decision.get("plan_date"),
            "ticker": decision.get("ticker"),
            "leg": decision.get("leg"),
            "action": decision.get("action"),
            "authored": {
                "created_at": decision.get("created_at"),
                "condition": copy.deepcopy(decision.get("condition") or {}),
                "rationale": decision.get("rationale") or "",
                "size": copy.deepcopy(decision.get("size") or {}),
                "confidence": _float(decision.get("confidence")),
                "driven_by": decision.get("driven_by"),
                "regime": decision.get("regime", "unknown"),
                "strategy_id": decision.get("strategy_id"),
            },
            "state": ev.get("status") or "pending",
            "outcome": ev.get("outcome"),
            "execution": {
                "actual": actual,
                "ohlc_assumption": {
                    "price": _float(ev.get("execution_price")),
                    "fill_assumed": bool(ev.get("fill_assumed")),
                    "fill_reason": ev.get("fill_reason"),
                    "fill_model": ev.get("fill_model"),
                },
            },
            "path": path,
            "coverage": {
                **coverage,
                "execution_match": (
                    "unique_exact" if trade else
                    "unmatched_or_ambiguous"
                ),
            },
            "fill_model": (
                "real_portfolio_trade" if trade else
                ev.get("fill_model") or "none"
            ),
            "mark_session": {
                "trigger": ev.get("trigger_session"),
                "t1": ev.get("mark_t1_session"),
                "t5": ev.get("mark_t5_session"),
                "right_censored": ev.get("status") == "pending",
                "horizon": ev.get("mark_horizon"),
            },
        })
    out = {
        "schema_version": AUDIT_SCHEMA_VERSION,
        "as_of": as_of or datetime.now(HKT).isoformat(timespec="seconds"),
        "primary_key": "decision_id",
        "episode_role": "grouping_only",
        "price_source": "memory/bars canonical raw OHLC only",
        "state_counts": dict(Counter(row["state"] for row in records)),
        "mind_records": mind_records,
        "timing_diagnostic": compute_timing_diagnostic(
            decisions, portfolio, matched=matched),
    }
    if include_records:
        out["records"] = records
    return out


def _episode_settled(rows: list[dict], benefit_key: str) -> list[dict]:
    """The calls in an episode that actually fired and have a settled number."""
    return [d for d in rows
            if (d.get("evaluation") or {}).get("triggered") is True
            and _float((d.get("evaluation") or {}).get(benefit_key)) is not None]


def episode_representatives(decisions: list[dict], horizon: str = "t1") -> list[dict]:
    """One synthetic representative per episode, carrying the episode's MEAN benefit.

    Reaffirmations must not add n — that was v1's disease. But electing a single
    member to speak for the episode discards the others, and the choice of member
    silently decides the answer: on 2026-07-15, first-vs-last member moved the
    active win rate 51.4% -> 48.6%, across the 50% line, and "first" flatters by
    ~3pp under every merge rule tried. 53 of 135 episodes had several settled
    calls; 29 of those disagreed with themselves. Neither "first" nor "last" has
    a statistical claim on being right.

    Averaging has one: it spends every settled call in the episode while still
    contributing exactly one sample, which is the entire point of an episode.
    The rep is a copy — the ledger keeps the real per-decision numbers.
    """
    benefit_key = "benefit_t1_pct" if horizon == "t1" else "benefit_t5_pct"
    groups = defaultdict(list)
    for d in decisions:
        groups[d.get("episode_id")].append(d)
    reps = []
    for _, rows in groups.items():
        rows.sort(key=lambda x: (x.get("created_at", ""), x.get("decision_id", "")))
        settled = _episode_settled(rows, benefit_key)
        if not settled:
            continue
        rep = copy.deepcopy(settled[0])
        ev = rep.setdefault("evaluation", {})
        benefits = [_float(d["evaluation"][benefit_key]) for d in settled]
        caps = [c for c in (_float((d.get("evaluation") or {}).get("capital")) for d in settled) if c]
        mean_benefit = sum(benefits) / len(benefits)
        ev[benefit_key] = round(mean_benefit, 4)
        # Money asks the same question of the same episode, so it rides the same
        # average: the capital an average call in this episode put at risk.
        ev["capital"] = round(sum(caps) / len(caps), 2) if caps else None
        # mean(capital) x mean(benefit) is not mean(capital x benefit) once the
        # size moves mid-episode — worth 159 HKD on one 00100 episode alone. Money
        # gets the average of the real per-call products, not a product of averages.
        priced = [(c, b) for c, b in
                  ((_float((d.get("evaluation") or {}).get("capital")),
                    _float(d["evaluation"][benefit_key])) for d in settled) if c]
        ev["episode_mean_money"] = (round(sum(c * b / 100 for c, b in priced) / len(priced), 4)
                                    if priced else None)
        # Consumers read outcome, not the number — keep them the same fact.
        # Reuse the per-decision contract so an exact-zero episode is `flat`, not a
        # loss: _outcome already fixed that fall-through once; the episode layer must
        # not quietly reintroduce it.
        ev["outcome"] = _outcome(mean_benefit)
        ev["episode_n_settled"] = len(settled)
        # Calibration may predict this episode on its first plan date, but its
        # mean outcome is not knowable until the last member's T+1 mark closes.
        # Persist that availability boundary so a prequential run cannot train
        # on later episode members as though they were known on day one.
        mark_dates = [
            str((d.get("evaluation") or {}).get("mark_t1_session"))
            for d in settled
            if (d.get("evaluation") or {}).get("mark_t1_session")
        ]
        ev["episode_outcome_available_date"] = (
            max(mark_dates)
            if mark_dates
            else max(str(d.get("plan_date") or "") for d in settled)
        )
        ev["episode_last_plan_date"] = max(
            str(d.get("plan_date") or "") for d in settled)
        reps.append(rep)
    reps.sort(key=lambda x: (x.get("plan_date", ""), x.get("decision_id", "")))
    return reps


@lru_cache(maxsize=64)
def _cluster_draw_indices(n_clusters: int, samples: int, seed_value: int):
    import numpy as np
    rnd = random.Random(seed_value)
    return np.fromiter(
        map(rnd._randbelow, repeat(n_clusters, samples * n_clusters)),
        dtype=np.intp,
        count=samples * n_clusters,
    ).reshape(samples, n_clusters)


def _cluster_ci(rows: list[dict], value_fn, samples: int = 1000) -> list[float] | None:
    """Deterministic date-cluster bootstrap CI; repeated same-day calls move together."""
    groups = defaultdict(list)
    for r in rows:
        v = value_fn(r)
        if v is not None:
            groups[r.get("plan_date")].append(float(v))
    clusters = [groups[day] for day in sorted(groups)]
    n_clusters = len(clusters)
    if n_clusters < 3:
        return None
    import numpy as np
    # Preserve the exact seeded _randbelow draw sequence while computing all
    # bootstrap cluster sums and lengths in vectorized float64 arithmetic.
    sums = np.fromiter((sum(c) for c in clusters), dtype=np.float64, count=n_clusters)
    lens = np.fromiter((len(c) for c in clusters), dtype=np.float64, count=n_clusters)
    idx = _cluster_draw_indices(n_clusters, samples, seeds.seed('decision_episode_bootstrap'))
    means = sums[idx].sum(axis=1) / lens[idx].sum(axis=1)
    means.sort()
    return [round(float(means[int(0.025 * (samples - 1))]), 4),
            round(float(means[int(0.975 * (samples - 1))]), 4)]


def _default_usdhkd() -> float | None:
    """The cached USDHKD rate, for callers that did not pass one explicitly.

    The scorecard weights episodes by capital, and the two books keep that
    capital in different currencies. A caller that has the published rate
    should pass it; this fallback keeps CLI/offline readers on the same rate
    the dashboard used instead of silently reverting to the nominal mix
    (#3425). No invented peg midpoint when the cache is missing — the
    weighted figure is then unavailable rather than wrong.
    """
    try:
        from clawock.portfolio import fx as fx_rates
        cached = fx_rates.read_cached_usdhkd(str(workspace_root() / ".cache" / "fx_rate.json"))
    except Exception:
        return None
    rate = _float(cached.get("rate"))
    return rate if rate and rate > 0 else None


def _usd_capital(row: dict, fx_rate: float | None) -> float | None:
    """One row's capital in USD, or None when it cannot be converted.

    HKD and USD are converted before summation. HK capital is divided by
    the USDHKD rate; without a rate the row cannot enter a cross-leg weight.
    """
    capital = _float((row.get("evaluation") or {}).get("capital"))
    if capital is None or capital <= 0:
        return None
    if (row.get("leg") or "") == "HK":
        rate = _float(fx_rate)
        if rate is None or rate <= 0:
            return None
        return capital / rate
    return capital


def _aggregate(rows: list[dict], benefit_key: str,
               fx_rate: float | None = None) -> dict:
    vals = [(_float((r.get("evaluation") or {}).get(benefit_key)),
             _float((r.get("evaluation") or {}).get("capital"))) for r in rows]
    vals = [(v, c) for v, c in vals if v is not None]
    if not vals:
        return {"n_episodes": 0, "win_rate": None, "win_rate_ci95": None,
                "avg_benefit_pct": None,
                "capital_weighted_benefit_pct": None, "cluster_ci95": None,
                "capital_weight_currency": None}
    plain = [v for v, _ in vals]
    weighted = []
    with_capital = 0
    unconverted = False
    for r in rows:
        v = _float((r.get("evaluation") or {}).get(benefit_key))
        if v is None:
            continue
        native = _float((r.get("evaluation") or {}).get("capital"))
        if native is None or native <= 0:
            continue
        with_capital += 1
        usd = _usd_capital(r, fx_rate)
        if usd is None:
            unconverted = True
            continue
        weighted.append((v, usd))
    # A partial sum would quietly drop the leg it could not convert, which is
    # the same class of error as mixing the two. Say "unavailable" instead.
    cw = (sum(v * c for v, c in weighted) / sum(c for _, c in weighted)
          if weighted and not unconverted else None)
    wins = sum(v > 0 for v in plain)
    return {
        "n_episodes": len(vals),
        "win_rate": round(wins / len(plain), 4),
        # The win rate's own uncertainty. `cluster_ci95` below is an interval on
        # the average benefit, and it was the only band the scorecard showed —
        # sitting beside a hit rate it does not describe. On a book this size the
        # published rate is one number over a couple of dozen episodes, and a
        # rate without its band reads as an edge at exactly the sample sizes
        # where it cannot be one (#1115). Wilson rather than normal-approximate:
        # it stays inside [0, 1] and does not degenerate near 0 or 1, which is
        # where a small bucket usually lives.
        "win_rate_ci95": wilson_ci(wins, len(plain)),
        "avg_benefit_pct": round(sum(plain) / len(plain), 4),
        "capital_weighted_benefit_pct": round(cw, 4) if cw is not None else None,
        "capital_weight_currency": "USD" if cw is not None else None,
        "capital_coverage_pct": round(100 * with_capital / len(vals), 1),
        "cluster_ci95": _cluster_ci(rows, lambda r: _float((r.get("evaluation") or {}).get(benefit_key))),
    }


def _breakdown(rows: list[dict], field_getter, benefit_key: str,
               fx_rate: float | None = None) -> dict:
    groups = defaultdict(list)
    for r in rows:
        groups[field_getter(r) or "unknown"].append(r)
    out = {}
    for key, rs in sorted(groups.items()):
        agg = _aggregate(rs, benefit_key, fx_rate=fx_rate)
        ci = agg.get("cluster_ci95")
        agg["edge_significant"] = bool(ci and ci[0] > 0)
        out[key] = agg
    return out


def _compounded_curve(rows: list[dict], benefit_key: str,
                      fx_rate: float | None = None) -> list[dict]:
    """Compound one USD-capital-weighted portfolio return per plan date.

    Same currency rule as `_aggregate`: HK capital enters at the USDHKD rate,
    never at face value. A day that cannot convert one of its capital-bearing
    calls falls back to its equal-weight return rather than summing mixed
    currencies; the dashboard always passes its published rate.
    """
    by_date = defaultdict(list)
    for r in rows:
        v = _float((r.get("evaluation") or {}).get(benefit_key))
        usd = _usd_capital(r, fx_rate)
        has_capital = (_float((r.get("evaluation") or {}).get("capital")) or 0) > 0
        if v is not None:
            by_date[r.get("plan_date")].append((v, usd, has_capital))
    curve = []
    equity = 1.0
    for day in sorted(by_date):
        values = by_date[day]
        convertible = all(c is not None for _, c, has_capital in values if has_capital)
        weighted = [(v, c) for v, c, _ in values if c is not None]
        day_ret = (sum(v * c for v, c in weighted) / sum(c for _, c in weighted)
                   if weighted and convertible
                   else sum(v for v, _, _ in values) / len(values))
        equity *= 1 + day_ret / 100
        curve.append({"date": day, "daily_benefit_pct": round(day_ret, 4),
                      "compounded_benefit_pct": round((equity - 1) * 100, 4)})
    return curve


def _cumulative_win_rate_curve(rows: list[dict], benefit_key: str) -> list[dict]:
    """Cumulative episode hit rate by plan date, for a true win-rate chart."""
    by_date = defaultdict(list)
    for r in rows:
        value = _float((r.get("evaluation") or {}).get(benefit_key))
        if value is not None:
            by_date[r.get("plan_date")].append(value)
    curve = []
    wins = total = 0
    for day in sorted(by_date):
        values = by_date[day]
        wins += sum(v > 0 for v in values)
        total += len(values)
        curve.append({"date": day, "wins": wins, "n_episodes": total,
                      "win_rate": round(wins / total, 4)})
    return curve


def _exec_rate(rows: list[dict], today: date | None = None) -> dict:
    """Follow-through over rows whose execution is actually known.

    ``unknown`` stays out of the denominator, but it is two different things
    wearing one label, and only one of them is temporary:

    * ``pending`` — the verification window has not closed, so the next
      preflight can still resolve it. A genuine gap in the record.
    * ``stranded`` — the window closed days ago and ``_detect_followed`` returns
      ``unknown`` on every retry. It never resolves. `_shares_at_date` answers
      ``None`` when the ticker is in no ``holdings`` list, which is what a plan
      naming a spot ticker held through a 2x ETF looks like (PLTR/MSFT vs
      PLTU/MSFU, #162). Those rows are **not a random sample**: a plan that was
      never acted on is exactly the kind whose ticker never enters the book, so
      dropping them biases the rate upward.

    This docstring used to assert that "every unknown row is from the last three
    days". On 2026-08-04 that was false — 37 of 42 unknown rows were stranded,
    the oldest from 2026-07-13, and on the passive leg *nothing* was pending:
    98.8% was computed on 83 of 97 rows, against a floor of 84.5%. The claim had
    silently expired, which is why the counts are emitted instead of argued.

    Emitting both is the whole fix. The rate is unchanged and no verdict moves;
    what changes is that the censoring is now a number a reader can see.
    """
    today = today or _cal.hkt_today()
    c = Counter((r.get("execution") or {}).get("status", "unknown") for r in rows)
    known = c["followed"] + c["not_followed"]
    pending = 0
    for row in rows:
        if (row.get("execution") or {}).get("status", "unknown") != "unknown":
            continue
        try:
            planned = date.fromisoformat(row.get("plan_date") or "")
        except ValueError:
            # No usable plan_date, so the window cannot be said to be open.
            # Counting it as pending would let an unparseable row hide forever
            # in the bucket that means "wait and it will resolve".
            continue
        condition = row.get("condition") or {}
        window_days = verification_window_days(
            row.get("action"),
            plan_date=row.get("plan_date"),
            leg=row.get("leg"),
            valid_for_sessions=_int(condition.get("valid_for_sessions")),
        )
        if planned + timedelta(days=window_days) > today:
            pending += 1
    return {
        "n": len(rows),
        "followed": c["followed"],
        "not_followed": c["not_followed"],
        "unknown": c["unknown"],
        "pending": pending,
        "stranded": c["unknown"] - pending,
        "known": known,
        "rate": round(c["followed"] / known, 4) if known else None,
    }


def _calibration_dimensions(row: dict) -> dict[str, str]:
    """Immutable decision dimensions used by the confidence calibrator."""
    regime = row.get("regime")
    return {
        "action": str(row.get("action") or "unknown"),
        "driver": str(row.get("driven_by") or "unknown"),
        "condition": str((row.get("condition") or {}).get("type") or "unknown"),
        "regime": str(regime if regime in REGIMES else "unknown"),
    }


#: What a decision keeps of the calibrator row it matched. The posterior's
#: internals stay in `decision_metrics`; this is what a later reader needs to
#: ask "what did the record say when this size was chosen".
CALIBRATION_STAMP_FIELDS = (
    "calibrated_probability", "ci95", "resolved_level", "resolved_level_n",
    "prior_episodes", "evidence_sufficient", "edge_supported",
    "signal_size_multiplier", "sizing_status", "payoff",
)


def bind_plan_calibration(plan: dict, calibration: dict | None) -> dict:
    """Stamp each active decision with the calibrator row its own fields select.

    The join is `action + driver + condition + regime` against
    `current_group_calibrators` — a lookup, which both skills used to ask the
    model to do by hand and then multiply its size by the result (#2834). The
    lookup is the system's; what the record is worth to today's size is the
    plan writer's, inside the packet's bounds. A group absent from the table
    is one the calibrator abstained on (`trim_abstaining_calibrators` omits
    those rows), and is stamped as that rather than left blank.

    Any `calibration` the plan arrived with is replaced or removed: like
    `signal_provenance`, it is evidence about the decision, not part of it.
    """
    bound = copy.deepcopy(plan)
    groups = (calibration or {}).get("current_group_calibrators")
    table = None
    if isinstance(groups, list):
        table = {
            tuple(str(row.get(key)) for key in ("action", "driver", "condition", "regime")): row
            for row in groups if isinstance(row, dict)
        }
    for decision in bound.get("decisions") or []:
        if not isinstance(decision, dict):
            continue
        decision.pop("calibration", None)
        if table is None or decision.get("action") not in ACTIVE_ACTIONS:
            continue
        dims = _calibration_dimensions(decision)
        row = table.get(tuple(dims[key] for key in ("action", "driver", "condition", "regime")))
        if row is None:
            decision["calibration"] = {
                "matched": False, "evidence_sufficient": False,
                "edge_supported": False, "signal_size_multiplier": 0.0,
                "sizing_status": "abstain_insufficient_evidence",
            }
        else:
            decision["calibration"] = {"matched": True} | {
                key: row.get(key) for key in CALIBRATION_STAMP_FIELDS
            }
    return bound


def _calibration_keys(row: dict) -> list[tuple[str, tuple[str, ...]]]:
    d = _calibration_dimensions(row)
    return [
        ("global", ()),
        ("action", (d["action"],)),
        ("action_driver", (d["action"], d["driver"])),
        ("action_driver_condition",
         (d["action"], d["driver"], d["condition"])),
        ("action_driver_condition_regime",
         (d["action"], d["driver"], d["condition"], d["regime"])),
    ]


@lru_cache(maxsize=512)
def _exact_beta_ci95(alpha: float, beta: float) -> tuple[float, float]:
    from scipy.special import betaincinv
    lo = float(betaincinv(alpha, beta, 0.025))
    hi = float(betaincinv(alpha, beta, 0.975))
    return (round(lo, 4), round(hi, 4))


def _beta_interval(alpha: float, beta: float, seed: str,
                   samples: int = 2000) -> list[float]:
    """Exact deterministic Beta(alpha, beta) 95% equal-tailed posterior interval."""
    if alpha > 0 and beta > 0 and math.isfinite(alpha) and math.isfinite(beta):
        lo, hi = _exact_beta_ci95(float(alpha), float(beta))
        return [lo, hi]
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    rnd = random.Random(int(digest[:16], 16))
    draws = sorted(rnd.betavariate(alpha, beta) for _ in range(samples))
    return [
        round(draws[int(0.025 * (samples - 1))], 4),
        round(draws[int(0.975 * (samples - 1))], 4),
    ]


def _hierarchical_posterior(
        row: dict,
        counts: dict[tuple[str, tuple[str, ...]], list[int]],
) -> tuple[float, float, str, int, dict[str, int]]:
    """Beta-binomial posterior, shrinking each sparse child to sibling evidence.

    Each observation enters once. At every branch, sibling observations update
    the incoming prior, then the selected child updates that prior. Re-adding the
    same child's wins at action, driver, condition and regime would manufacture
    four observations from one episode.
    """
    keys = _calibration_keys(row)
    global_n, global_wins = counts.get(keys[0], [0, 0])
    alpha = 1.0 + global_wins
    beta = 1.0 + global_n - global_wins
    resolved_level = "global"
    resolved_n = global_n
    support = {"global": global_n}
    incoming_prior_mean = 0.5
    for index, (level, key) in enumerate(keys[1:], 1):
        n, wins = counts.get((level, key), [0, 0])
        support[level] = n
        if not n:
            continue
        parent_n, parent_wins = counts.get(keys[index - 1], [0, 0])
        sibling_n = max(0, parent_n - n)
        sibling_wins = max(0, parent_wins - wins)
        branch_prior_mean = (
            incoming_prior_mean * CALIBRATION_PARENT_STRENGTH + sibling_wins
        ) / (CALIBRATION_PARENT_STRENGTH + sibling_n)
        alpha = branch_prior_mean * CALIBRATION_PARENT_STRENGTH + wins
        beta = (
            (1.0 - branch_prior_mean) * CALIBRATION_PARENT_STRENGTH
            + n - wins
        )
        resolved_level = level
        resolved_n = n
        # The next branch must inherit the prior *before* this child's own data;
        # otherwise the same episode is counted again at the next dimension.
        incoming_prior_mean = branch_prior_mean
    return alpha, beta, resolved_level, resolved_n, support


#: A payoff reading needs at least this many settled episodes at one level.
PAYOFF_MIN_EPISODES = CALIBRATION_MIN_PRIOR_EPISODES


def _payoff_update(payoffs: dict, key, benefit: float) -> None:
    """Fold one settled benefit (percent) into a level's running payoff sums."""
    row = payoffs.setdefault(key, [0, 0.0, 0.0, 0, 0.0, 0, 0.0])
    row[0] += 1
    row[1] += benefit
    row[2] += benefit * benefit
    if benefit > 0:
        row[3] += 1
        row[4] += benefit
    elif benefit < 0:
        row[5] += 1
        row[6] += benefit


def _payoff_view(row: dict, payoffs: dict | None) -> dict:
    """How much, not how often: the return distribution of this group.

    A hit rate reads only wins and losses. A method that wins 40% of the time
    at four units and loses 60% at one has no hit-rate edge and a positive
    expectancy; one that wins 60% at one and loses 40% at four has the edge
    and loses money (#2844). So the calibrator carries both readings, side by
    side, and neither stands in for the other.

    Read at the most specific level of the hierarchy that has
    `PAYOFF_MIN_EPISODES` settled episodes. The interval is the normal
    approximation on the mean; with fewer episodes than the minimum at every
    level the reading is `insufficient`, not zero.
    """
    payoffs = payoffs or {}
    chosen = None
    for level, key in reversed(_calibration_keys(row)):
        stats = payoffs.get((level, key))
        if stats and stats[0] >= PAYOFF_MIN_EPISODES:
            chosen = (level, stats)
            break
    if chosen is None:
        return {"reading": "insufficient", "level": None, "n": 0,
                "mean_benefit_pct": None, "ci95": None, "payoff_ratio": None,
                "expectancy_supported": False}
    level, (n, total, squares, n_win, win_sum, n_loss, loss_sum) = chosen
    mean = total / n
    variance = max(0.0, (squares - n * mean * mean) / (n - 1)) if n > 1 else 0.0
    half = 1.96 * math.sqrt(variance / n)
    ci = [round(mean - half, 4), round(mean + half, 4)]
    avg_win = win_sum / n_win if n_win else None
    avg_loss = loss_sum / n_loss if n_loss else None
    reading = ("positive_expectancy" if ci[0] > 0
               else "negative_expectancy" if ci[1] < 0 else "inconclusive")
    return {
        "reading": reading,
        "level": level,
        "n": n,
        "mean_benefit_pct": round(mean, 4),
        "ci95": ci,
        "avg_win_pct": round(avg_win, 4) if avg_win is not None else None,
        "avg_loss_pct": round(avg_loss, 4) if avg_loss is not None else None,
        "payoff_ratio": (round(avg_win / abs(avg_loss), 4)
                         if avg_win is not None and avg_loss else None),
        "expectancy_supported": reading == "positive_expectancy",
        "basis": "benefit_t1_pct, gross of costs",
    }


def _calibration_prediction(
        row: dict,
        counts: dict[tuple[str, tuple[str, ...]], list[int]],
        prior_dates: set[str],
        seed_suffix: str,
        payoffs: dict | None = None,
) -> dict:
    alpha, beta, level, level_n, support = _hierarchical_posterior(row, counts)
    probability = alpha / (alpha + beta)
    ci = _beta_interval(alpha, beta, seed_suffix)
    global_n = support["global"]
    width = ci[1] - ci[0]
    if global_n < CALIBRATION_MIN_PRIOR_EPISODES:
        abstain_reason = (
            f"prior_episodes<{CALIBRATION_MIN_PRIOR_EPISODES}")
    elif len(prior_dates) < CALIBRATION_MIN_PRIOR_DATES:
        abstain_reason = f"prior_dates<{CALIBRATION_MIN_PRIOR_DATES}"
    elif width > CALIBRATION_MAX_CI_WIDTH:
        abstain_reason = f"ci_width>{CALIBRATION_MAX_CI_WIDTH}"
    else:
        abstain_reason = None
    abstain = abstain_reason is not None
    edge_supported = not abstain and ci[0] > 0.5
    size_multiplier = (
        min(1.0, max(0.0, (ci[0] - 0.5) / 0.2))
        if edge_supported else 0.0
    )
    return {
        "calibrated_probability": round(probability, 4),
        "ci95": ci,
        "posterior_alpha": round(alpha, 4),
        "posterior_beta": round(beta, 4),
        "resolved_level": level,
        "resolved_level_n": level_n,
        "support_by_level": support,
        "prior_episodes": global_n,
        "prior_dates": len(prior_dates),
        "evidence_sufficient": not abstain,
        "abstain": abstain,
        "abstain_reason": abstain_reason,
        # A statement about direction only: the lower bound of the hit rate
        # is above one half. It says nothing about how much is won or lost;
        # `payoff` does.
        "edge_supported": edge_supported,
        "edge_basis": "hit_rate",
        "signal_size_multiplier": round(size_multiplier, 3),
        "sizing_status": (
            "abstain_insufficient_evidence" if abstain
            else "edge_supported" if edge_supported
            else "hit_rate_edge_unsupported"
        ),
        "payoff": _payoff_view(row, payoffs),
    }


def hierarchical_prequential_calibration(rows: list[dict]) -> dict:
    """Strictly prequential hierarchical confidence calibration.

    Every episode on a plan date is predicted from earlier dates only. Outcomes
    from the whole date are added after all predictions for that date, preventing
    the first same-day call from leaking into the second. The original authored
    confidence remains an audit comparator; sizing uses the posterior lower bound.
    """
    eligible = [
        r for r in rows
        if (r.get("evaluation") or {}).get("outcome") in ("win", "loss", "flat")
    ]
    by_date: dict[str, list[dict]] = defaultdict(list)
    updates_by_date: dict[str, list[dict]] = defaultdict(list)
    for row in eligible:
        plan_date = str(row.get("plan_date") or "unknown")
        by_date[plan_date].append(row)
        evaluation = row.get("evaluation") or {}
        available_date = str(
            evaluation.get("episode_outcome_available_date")
            or evaluation.get("mark_t1_session")
            or plan_date
        )
        updates_by_date[available_date].append(row)

    counts: dict[tuple[str, tuple[str, ...]], list[int]] = {}
    payoffs: dict = {}
    prior_dates: set[str] = set()
    traces = []
    timeline = sorted(set(by_date) | set(updates_by_date))
    for plan_date in timeline:
        day_rows = sorted(
            by_date[plan_date],
            key=lambda r: (str(r.get("decision_id") or ""),
                           str(r.get("episode_id") or "")),
        )
        for row in day_rows:
            dimensions = _calibration_dimensions(row)
            pred = _calibration_prediction(
                row, counts, prior_dates,
                f"prequential:{plan_date}:"
                f"{'|'.join(dimensions.values())}",
                payoffs,
            )
            global_n, global_wins = counts.get(("global", ()), [0, 0])
            outcome = 1 if (row.get("evaluation") or {}).get("outcome") == "win" else 0
            traces.append({
                "plan_date": plan_date,
                "decision_id": row.get("decision_id"),
                "episode_id": row.get("episode_id"),
                **dimensions,
                "raw_confidence": _float(row.get("confidence")),
                "outcome": outcome,
                "outcome_available_date": (
                    (row.get("evaluation") or {}).get(
                        "episode_outcome_available_date")
                    or (row.get("evaluation") or {}).get("mark_t1_session")
                    or plan_date
                ),
                "prequential_constant_probability": round(
                    (1 + global_wins) / (2 + global_n), 4),
                **pred,
            })
        # Update only outcomes observable by this date, and only after the entire
        # date has been predicted. A T+1 close on date D cannot inform a plan
        # authored before that close on D.
        for row in updates_by_date[plan_date]:
            outcome = 1 if (row.get("evaluation") or {}).get("outcome") == "win" else 0
            benefit = _float((row.get("evaluation") or {}).get("benefit_t1_pct"))
            for key in _calibration_keys(row):
                current = counts.setdefault(key, [0, 0])
                current[0] += 1
                current[1] += outcome
                if benefit is not None:
                    _payoff_update(payoffs, key, benefit)
            prior_dates.add(str(row.get("plan_date") or "unknown"))

    def _score(scored: list[dict]) -> dict:
        if not scored:
            return {
                "n": 0, "calibrated_brier": None, "raw_brier": None,
                "prequential_constant_brier": None,
            }
        n = len(scored)
        calibrated = sum(
            (r["calibrated_probability"] - r["outcome"]) ** 2 for r in scored
        ) / n
        raw_rows = [r for r in scored if r["raw_confidence"] is not None]
        raw = (
            sum((r["raw_confidence"] - r["outcome"]) ** 2 for r in raw_rows)
            / len(raw_rows) if raw_rows else None
        )
        baseline = sum(
            (r["prequential_constant_probability"] - r["outcome"]) ** 2
            for r in scored
        ) / n
        return {
            "n": n,
            "calibrated_brier": round(calibrated, 4),
            "raw_brier": round(raw, 4) if raw is not None else None,
            "prequential_constant_brier": round(baseline, 4),
            # Verdicts compare the same precision that is published; reporting
            # 0.2593 vs 0.2593 and then claiming a microscopic "win" is false
            # precision.
            "calibrated_beats_raw": (
                round(calibrated, 4) < round(raw, 4)
                if raw is not None else None
            ),
            "calibrated_beats_constant": (
                round(calibrated, 4) < round(baseline, 4)),
        }

    current_groups = []
    observed_triplets = {
        (
            _calibration_dimensions(row)["action"],
            _calibration_dimensions(row)["driver"],
            _calibration_dimensions(row)["condition"],
        )
        for row in eligible
    }
    # Historical rows predate regime authorship and live in `unknown`. Emit every
    # actionable regime for each observed action/driver/condition triple so a new
    # plan can still match a row and transparently fall back to the condition
    # parent until its own regime leaf accumulates evidence.
    dimensions = {
        (action, driver, condition, regime): {
            "action": action, "driver": driver,
            "condition": condition, "regime": regime,
        }
        for action, driver, condition in observed_triplets
        for regime in ("risk_on", "neutral", "risk_off")
    }
    all_dates = {
        str(row.get("plan_date") or "unknown") for row in eligible
    }
    for values, dims in sorted(dimensions.items()):
        probe = {
            "action": dims["action"],
            "driven_by": dims["driver"],
            "condition": {"type": dims["condition"]},
            "regime": dims["regime"],
        }
        pred = _calibration_prediction(
            probe, counts, all_dates, f"current:{'|'.join(values)}", payoffs)
        current_groups.append({**dims, **pred})

    scored_after_warmup = [r for r in traces if r["evidence_sufficient"]]
    return {
        "method": (
            "strictly prequential by plan_date and outcome availability; "
            "same-date outcomes update after predictions; beta-binomial hierarchy "
            "global→action→driver→condition→regime; sparse children shrink "
            f"to {CALIBRATION_PARENT_STRENGTH:g} parent pseudo-observations"
        ),
        "hierarchy": [
            "global", "action", "action_driver",
            "action_driver_condition", "action_driver_condition_regime",
        ],
        "abstain_rule": {
            "min_prior_episodes": CALIBRATION_MIN_PRIOR_EPISODES,
            "min_prior_dates": CALIBRATION_MIN_PRIOR_DATES,
            "max_ci95_width": CALIBRATION_MAX_CI_WIDTH,
        },
        "sizing_rule": (
            "signal_size_multiplier=max(0,(ci95.lower-0.5)/0.2), capped at 1; "
            "zero when evidence is insufficient or the hit-rate edge is "
            "unsupported. It reads direction only: `payoff` carries the return "
            "distribution of the same group and the two can disagree"
        ),
        "all_predictions": _score(traces),
        "after_warmup": _score(scored_after_warmup),
        "abstained_predictions": sum(r["abstain"] for r in traces),
        "edge_supported_predictions": sum(r["edge_supported"] for r in traces),
        "current_group_calibrators": current_groups,
        "prequential_predictions": traces,
    }


def compute_metrics(decisions: list[dict], window_days: int = 30,
                    cutoff: str | None = None,
                    fx_rate: float | None = None) -> dict:
    """The scorecard the UI labels "30d" — so every field here must BE 30d.

    ``execution`` and the override count used to be tallied over the whole
    ledger while the win rates beside them were windowed, which rendered an
    all-time follow-through rate under a card headed "Plan Review (last 30d)".
    Episodes are still built from the full ledger and filtered afterwards: an
    episode that straddles the cutoff keeps its real mean, and the window only
    decides membership. The lifetime record lives in the money and win-rate
    curves, which are deliberately unwindowed.
    """
    # An explicit cutoff is how a third party re-derives a published number: the
    # rolling default answers "30 days before now", which is a different window
    # every day, so verification would compare two populations rather than two
    # computations of one (see `evidence.scorecard_provenance`).
    cutoff = cutoff or (datetime.now(HKT).date() - timedelta(days=window_days)).isoformat()
    if fx_rate is None:
        fx_rate = _default_usdhkd()
    in_window = [d for d in decisions if (d.get("plan_date") or "") >= cutoff]
    lifetime_reps = episode_representatives(decisions, "t1")
    # Membership is "the episode has a call inside the window", the same rule
    # `_coverage` counts by. Filtering on the representative's own plan_date
    # (the episode's FIRST settled call) dropped every straddling episode whole,
    # so the rate and the coverage printed beside it described two populations
    # (#2275).
    in_window_eps = {d.get("episode_id") for d in in_window}
    reps = [r for r in lifetime_reps if r.get("episode_id") in in_window_eps]
    def _calib(rows: list[dict]) -> dict:
        """Brier + the baselines that make it readable, over one population.

        Kept separate for active vs passive: a HOLD's confidence is a claim about
        carrying a position, an active call's is a claim about a trade firing. Mixing
        them into one score answers neither question.
        """
        cr = [r for r in rows if _float(r.get("confidence")) is not None
              and (r.get("evaluation") or {}).get("outcome") in ("win", "loss", "flat")]
        if not cr:
            # Same key set as the populated branch below — the caller reads every
            # baseline unconditionally, so a branch that drops one aborts the whole
            # dashboard build rather than degrading a card (#309). An empty
            # population is not an error: a fresh workspace, or a window in which
            # nothing settled, has no Brier score to report and says so with None.
            return {"n": 0, "brier": None, "baseline_loo": None,
                    "baseline_constant": None, "baseline_coinflip": None,
                    "base_rate": None, "mean_confidence": None,
                    "beats_baseline": None, "high_confidence": None}
        ys = [1 if (r.get("evaluation") or {}).get("outcome") == "win" else 0 for r in cr]
        ps = [float(r["confidence"]) for r in cr]
        n = len(ys)
        br = sum((p - y) ** 2 for p, y in zip(ps, ys)) / n
        base = sum(ys) / n
        loo = (sum(((sum(ys) - y) / (n - 1) - y) ** 2 for y in ys) / n) if n > 1 else None
        hi = [(p, y) for p, y in zip(ps, ys) if p >= 0.60]
        return {
            "n": n,
            "brier": round(br, 4),
            "baseline_loo": round(loo, 4) if loo is not None else None,
            "baseline_constant": round(base * (1 - base), 4),
            "baseline_coinflip": round(sum((0.5 - y) ** 2 for y in ys) / n, 4),
            "base_rate": round(base, 4),
            "mean_confidence": round(sum(ps) / n, 4),
            "beats_baseline": (br < loo) if loo is not None else None,
            "high_confidence": ({"threshold": 0.60, "n": len(hi), "wins": sum(y for _, y in hi),
                                 "win_rate": round(sum(y for _, y in hi) / len(hi), 4)} if hi else None),
        }

    active_reps = [r for r in reps if r.get("action") in ACTIVE_ACTIONS]
    passive_reps = [r for r in reps if r.get("action") in PASSIVE_ACTIONS]
    cal_active = _calib(active_reps)
    cal_passive = _calib(passive_reps)
    cal_all = _calib(reps)
    hierarchical_calibration = hierarchical_prequential_calibration(
        [r for r in lifetime_reps if r.get("action") in ACTIVE_ACTIONS])
    # The brief needs current lookup rows and score summaries, not a 47-row audit
    # trace that consumes tens of thousands of prompt tokens every morning. The
    # public calibrator function still returns the complete trace for tests and
    # ad-hoc audits.
    hierarchical_calibration["prequential_prediction_count"] = len(
        hierarchical_calibration.get("prequential_predictions") or [])
    hierarchical_calibration.pop("prequential_predictions", None)
    execution = Counter((r.get("execution") or {}).get("status", "unknown") for r in in_window)
    overrides = [r for r in in_window if (r.get("override") or {}).get("status") == "active"]
    active, passive = active_reps, passive_reps

    def _coverage(rows: list[dict]) -> dict:
        """How much of the record the headline rate can actually see.

        The rate's denominator is episodes, so coverage is counted in episodes too.
        Publishing it next to the rate is the point: 30 of these are unresolvable
        because the market was shut or the condition needs human evidence, and
        silently dropping them is how a scorecard gets prettier for free.
        """
        by_ep = defaultdict(list)
        for d in rows:
            if d.get("episode_id"):
                by_ep[d["episode_id"]].append(d)
        graded = partial = unresolved = not_triggered = 0
        for members in by_ep.values():
            ok = [r for r in members if _float((r.get("evaluation") or {}).get("benefit_t1_pct")) is not None]
            bad = [r for r in members if (r.get("evaluation") or {}).get("status") == "not_evaluable"]
            if not ok:
                if all((r.get("evaluation") or {}).get("status") == "not_triggered" for r in members):
                    not_triggered += 1
                else:
                    unresolved += 1
            elif bad:
                partial += 1
            else:
                graded += 1
        total = len(by_ep)
        return {"episodes_total": total, "episodes_graded": graded,
                "episodes_partial": partial, "episodes_unresolved": unresolved,
                "episodes_not_triggered": not_triggered,
                "graded_pct": round(100 * (graded + partial) / total, 1) if total else None,
                "unresolved_reasons": dict(Counter(
                    reason
                    for members in by_ep.values()
                    if not any(_float((d.get("evaluation") or {}).get("benefit_t1_pct")) is not None for d in members)
                    for reason in {
                        ((d.get("evaluation") or {}).get("not_evaluable_reason") or "unknown")
                        if (d.get("evaluation") or {}).get("status") == "not_evaluable"
                        else ("pending:" + ((d.get("evaluation") or {}).get("pending_reason") or "unknown"))
                        if (d.get("evaluation") or {}).get("status") == "pending"
                        else ((d.get("evaluation") or {}).get("status") or "unknown")
                        for d in members
                    }))}

    coverage_active = _coverage([d for d in in_window if d.get("action") in ACTIVE_ACTIONS])
    coverage_passive = _coverage([d for d in in_window if d.get("action") not in ACTIVE_ACTIONS])

    def _prospective_overlay_metrics(rows: list[dict]) -> dict:
        """Forward attribution from immutable, decision-time signal snapshots.

        This is intentionally per decision rather than episode elected/averaged:
        every tactical tranche has its own packet, multiplier and forward path.
        Date-cluster intervals keep a busy news day from pretending to be many
        independent samples.

        **Empty is not always warm-up (#1132).** The eligible cohort is the
        intersection of two conditions, and on the live ledger each one occurs
        while the intersection never does: 7 rows are tactical-entry adds (all
        of them older than packet emission) and 120 rows carry a v1 packet (all
        of them on `hold_and_watch` or `cut`). An intersection that is empty
        because its two sides do not overlap does not fill by waiting, and
        printing `warming_up` for it told the dashboard to show progress where
        there was none. `reachability` below publishes the three counts so the
        difference between "small" and "unreachable" is visible in the payload
        rather than inferred, and `status` says which one this is.
        """
        eligible = [
            row for row in rows
            if row.get("strategy_id") == "tactical_entry"
            and row.get("action") in ADD_ACTIONS
            and isinstance(row.get("signal_provenance"), dict)
            and (row.get("signal_provenance") or {}).get("schema_version") == 1
        ]

        def cohort(row):
            sizing = ((row.get("signal_provenance") or {}).get("sizing") or {})
            contributors = sizing.get("contributors") or []
            if contributors:
                return "setup_plus_information"
            if sizing.get("sizing_active"):
                return "overlay_active_neutral"
            return "setup_only"

        def bucket(group: list[dict], key: str) -> dict:
            values = [
                _float((row.get("evaluation") or {}).get(key))
                for row in group
            ]
            values = [value for value in values if value is not None]
            return {
                "n_decisions": len(group),
                "n_settled": len(values),
                "n_dates": len({
                    row.get("plan_date") for row in group
                    if _float((row.get("evaluation") or {}).get(key)) is not None
                }),
                "win_rate": (
                    round(sum(value > 0 for value in values) / len(values), 4)
                    if values else None
                ),
                "avg_benefit_pct": (
                    round(statistics.fmean(values), 4) if values else None
                ),
                "cluster_ci95": _cluster_ci(
                    group,
                    lambda row: _float((row.get("evaluation") or {}).get(key)),
                ),
            }

        by_cohort = defaultdict(list)
        by_contributor = defaultdict(list)
        for row in eligible:
            by_cohort[cohort(row)].append(row)
            sizing = ((row.get("signal_provenance") or {}).get("sizing") or {})
            for contributor in sizing.get("contributors") or []:
                by_contributor[str(contributor)].append(row)
        horizons = {}
        for horizon, key in (
            ("t1", "benefit_t1_pct"),
            ("t5", "benefit_t5_pct"),
            ("t20", "benefit_t20_pct"),
        ):
            horizons[horizon] = {
                "cohorts": {
                    name: bucket(by_cohort.get(name, []), key)
                    for name in (
                        "setup_only", "overlay_active_neutral",
                        "setup_plus_information",
                    )
                },
                "contributors": {
                    name: bucket(group, key)
                    for name, group in sorted(by_contributor.items())
                },
            }
        # Reachability is measured over the **whole ledger**, not the 30-day
        # window the cohort above uses. The window is what hid this: the seven
        # tactical adds are all older than thirty days, so inside the window the
        # first count is zero and "warming up" reads as true. It is the lifetime
        # counts that show the two sides never meet.
        packet_rows = [
            row for row in decisions
            if isinstance(row.get("signal_provenance"), dict)
            and (row.get("signal_provenance") or {}).get("schema_version") == 1
        ]
        tactical_adds = [
            row for row in decisions
            if row.get("strategy_id") == "tactical_entry"
            and row.get("action") in ADD_ACTIONS
        ]
        lifetime_eligible = [
            row for row in tactical_adds
            if isinstance(row.get("signal_provenance"), dict)
            and (row.get("signal_provenance") or {}).get("schema_version") == 1
        ]

        def _information(row):
            return ((row.get("signal_provenance") or {}).get("information") or {})

        def _sizing(row):
            return ((row.get("signal_provenance") or {}).get("sizing") or {})

        packet_actions = Counter(
            str(row.get("action") or "unknown") for row in packet_rows)
        usable_packets = [
            row for row in packet_rows
            if _information(row).get("usable_for_decisions")
        ]
        # The second gate, measured rather than assumed. `usable_for_decisions`
        # is set by the information overlay's own activation checks; the packets
        # carry how far along those are, so the answer to "what would flip it"
        # is in the ledger instead of only in the evidence graph.
        progress = {}
        for row in packet_rows:
            for name, pair in (_information(row).get("activation_progress") or {}).items():
                if isinstance(pair, (list, tuple)) and len(pair) == 2:
                    previous = progress.get(name)
                    if previous is None or pair[0] > previous[0]:
                        progress[name] = [pair[0], pair[1]]
        blockers = sorted({
            str(name) for row in packet_rows
            for name in (_information(row).get("activation_blockers") or [])
        })
        reachability = {
            "scope": "whole ledger, not the 30-day window",
            "tactical_entry_adds": len(tactical_adds),
            "rows_with_v1_packet": len(packet_rows),
            "in_both": len(lifetime_eligible),
            "in_both_in_window": len(eligible),
            "packet_actions": dict(sorted(packet_actions.items())),
            "packet_dates": len({row.get("plan_date") for row in packet_rows}),
            "packets_with_usable_information": len(usable_packets),
            "decisions_with_sizing_contributors": sum(
                1 for row in packet_rows if _sizing(row).get("contributors")),
            # Empty until packets written after #1132 land: the field is carried
            # by the packet, and the 120 already on the ledger predate it. The
            # blocker list is what the existing packets could say.
            "information_activation_progress": progress,
            "information_activation_blockers": blockers,
        }
        if eligible:
            status = "collecting"
        elif tactical_adds and packet_rows and not lifetime_eligible:
            # Both sides occur; only the intersection does not. Waiting does not
            # fix this, and the name has to say so.
            status = "unreachable_cohort"
        else:
            status = "warming_up"
        reachability["verdict"] = {
            "collecting": "the cohort has rows; the interval is the question",
            "unreachable_cohort": (
                "both conditions occur separately and never together; this does "
                "not fill by waiting"
            ),
            "warming_up": (
                "at least one of the two conditions has never occurred; the "
                "cohort is genuinely early"
            ),
        }[status]

        return {
            "status": status,
            "n_eligible_decisions": len(eligible),
            "method": (
                "prospective tactical-entry decisions only; immutable packet-time "
                "snapshots; date-cluster CI; no retrospective reconstruction"
            ),
            "reachability": reachability,
            # The population that does occur, kept under its own name so it can
            # never be read as the prospective cohort above. These are every
            # packet-carrying decision split by the action actually taken —
            # measurable today, and a different claim: it says what happened
            # after a decision that saw the information layer, not what the
            # information layer added to an add.
            "packet_carrying_population": {
                horizon: {
                    action: bucket(
                        [row for row in packet_rows if row.get("action") == action],
                        key)
                    for action in sorted(packet_actions)
                }
                for horizon, key in (
                    ("t1", "benefit_t1_pct"),
                    ("t5", "benefit_t5_pct"),
                    ("t20", "benefit_t20_pct"),
                )
            },
            "horizons": horizons,
        }

    counts = {
        "raw_decisions": len(in_window),
        "episodes": len({d.get("episode_id") for d in in_window}),
        "settled_episodes": len(reps),
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "method": "episode-level; triggered-only; date-cluster bootstrap; capital-weighted where size exists",
        "window_days": window_days,
        # Which rows produced these numbers, and under which metric definition.
        # Every headline below is a claim about a population the reader cannot
        # see; this names it precisely enough to be recomputed from the public
        # ledger (#1113).
        "provenance": scorecard_provenance.build(
            decisions,
            window_days=window_days,
            cutoff=cutoff,
            counts=counts,
            code_files=(Path(__file__),),
        ),
        **counts,
        # Headline calibration = ACTIVE only. A HOLD's confidence is a different
        # claim and used to be averaged in, which is how 191 passive stances ended up
        # grading the model's ability to call a trade.
        "brier": cal_active["brier"],
        "brier_baseline_loo": cal_active["baseline_loo"],
        "brier_baseline_constant": cal_active["baseline_constant"],
        "brier_baseline_coinflip": cal_active["baseline_coinflip"],
        "base_rate": cal_active["base_rate"],
        "mean_confidence": cal_active["mean_confidence"],
        "brier_beats_baseline": cal_active["beats_baseline"],
        "high_confidence": cal_active["high_confidence"],
        "calibration": {"active": cal_active, "passive": cal_passive, "all": cal_all},
        "hierarchical_calibration": hierarchical_calibration,
        "coverage_active": coverage_active,
        "coverage_passive": coverage_passive,
        # The headline "followed rate" averaged two populations that mean opposite
        # things: acting on a cut/trim/add is a decision, while "following" a hold
        # is just not moving — it scores itself. Averaged they produced a ~50% that
        # described nobody. Split, so the only real number (did kcn act when told
        # to act) can be shown on its own.
        "execution_by_kind": {
            "active": _exec_rate([d for d in in_window if d.get("action") in ACTIVE_ACTIONS]),
            "passive": _exec_rate([d for d in in_window if d.get("action") in PASSIVE_ACTIONS]),
        },
        "active": _aggregate(active, "benefit_t1_pct", fx_rate=fx_rate),
        "passive": _aggregate(passive, "benefit_t1_pct", fx_rate=fx_rate),
        "by_action": _breakdown(reps, lambda r: r.get("action"), "benefit_t1_pct", fx_rate=fx_rate),
        "by_strategy": _breakdown(reps, lambda r: r.get("strategy_id"), "benefit_t1_pct", fx_rate=fx_rate),
        "by_driver": _breakdown(reps, lambda r: r.get("driven_by"), "benefit_t1_pct", fx_rate=fx_rate),
        "by_condition": _breakdown(reps, lambda r: (r.get("condition") or {}).get("type"), "benefit_t1_pct", fx_rate=fx_rate),
        "by_technical_setup": _breakdown(
            reps, lambda r: r.get("technical_setup_id"), "benefit_t1_pct", fx_rate=fx_rate
        ),
        "capital_weight_fx": fx_rate,
        "information_overlay": _prospective_overlay_metrics(in_window),
        "execution": dict(execution),
        "active_overrides": len(overrides),
    }


def compute_money_impact(decisions: list[dict], horizon: str = "t1") -> dict:
    """NOT PUBLISHED — kept only for the rebuild. Do not put this on a dashboard.

    This used to be the headline, described as "what following the AI was worth".
    It is not, and the claim did not survive review:

    - it sums every active call, but 110 of 113 were never executed — the trades
      it prices did not happen;
    - ``execution_price`` is the *trigger* price, assumed filled the moment a
      snapshot's day range crosses it — and those ranges carry across sessions,
      which has both invented fills and missed real ones;
    - the later mark is "the next snapshot's quote", whose vintage drifts between
      the prior close, that day's close, and an intraday print;
    - per-episode means are added across episodes, which is not the cumulative
      cash of any real sequence of trades.

    The algebra (capital x benefit == shares x (entry - later)) is sound; the
    economic meaning is not. Answering "what did listening earn" needs immutable
    per-session bars, real fills, and a parallel sell-at-close book to difference
    against. Until then this stays out of ``dashboard.json`` — publishing the
    number while retiring the chart would just move it one fetch away.
    """
    reps = episode_representatives(decisions, horizon)
    key = "benefit_t1_pct" if horizon == "t1" else "benefit_t5_pct"
    active = [r for r in reps if r.get("action") in ACTIVE_ACTIONS]

    def _priced(rows):
        return [r for r in rows
                if _float((r.get("evaluation") or {}).get("capital"))
                and _float((r.get("evaluation") or {}).get(key)) is not None]

    def _money(r):
        # Averaged per-call products when the rep carries them (see
        # episode_representatives); the plain product is the single-call case.
        pre = _float((r.get("evaluation") or {}).get("episode_mean_money"))
        if pre is not None:
            return pre
        return _float(r["evaluation"]["capital"]) * _float(r["evaluation"][key]) / 100

    def bucket(rows):
        priced = _priced(rows)
        return {
            "money": round(sum(_money(r) for r in priced), 2),
            "n_episodes": len(rows),
            "n_priced": len(priced),
            "capital_at_risk": round(sum(_float(r["evaluation"]["capital"]) for r in priced), 2),
        }

    def curve(rows):
        """Cumulative money, added — never compounded.

        Each call is an independent one-shot bet that is entered and settled, not
        a reinvested balance, so compounding them (as the benefit curve does)
        invents growth that no capital ever experienced. Addition is the honest
        operator here, and it keeps the y-axis in currency.
        """
        by_date = defaultdict(float)
        for r in _priced(rows):
            by_date[r.get("plan_date")] += _money(r)
        out, total = [], 0.0
        for day in sorted(by_date):
            total += by_date[day]
            out.append({"date": day, "daily_money": round(by_date[day], 2),
                        "cumulative_money": round(total, 2)})
        return out

    legs = {}
    for leg, currency in (("US", "USD"), ("HK", "HKD")):
        rows = [r for r in active if (r.get("leg") or "") == leg]
        if not rows:
            continue
        followed = [r for r in rows if (r.get("execution") or {}).get("status") == "followed"]
        not_followed = [r for r in rows if (r.get("execution") or {}).get("status") == "not_followed"]
        agg = bucket(rows)
        legs[leg] = {
            "currency": currency,
            "all_active": agg,
            # Already reflected in the real P&L curve — kcn acted on these.
            "followed": bucket(followed),
            # The live counterfactual: what ignoring the AI cost or saved.
            "not_followed": bucket(not_followed),
            "coverage_pct": round(100 * agg["n_priced"] / len(rows), 1) if rows else None,
            "curve": curve(rows),
        }
    return {
        "schema_version": SCHEMA_VERSION,
        "horizon": horizon,
        "method": ("capital x benefit per triggered active episode, summed in native currency; "
                   "positive = following the AI beat not acting"),
        "legs": legs,
    }


def _benchmark_pairs(decisions, reps, horizon, benchmark):
    """Pair actual call windows, then average paired calls within each episode.

    A daily index open cannot price an intraday trigger. Those calls, legacy
    evaluations and missing exact endpoint bars remain explicitly uncovered.
    The broad-market comparator is fixed by market, never chosen after returns.
    """
    key = f"benefit_{horizon}_pct"
    series = benchmark.get("series") or {}
    if not isinstance(series, dict):
        series = {}
    prices = {symbol: {r["date"]: r for r in rows
                       if isinstance(r, dict) and isinstance(r.get("date"), str)}
              for symbol, rows in series.items() if isinstance(rows, list)}
    grouped = defaultdict(list)
    for d in decisions:
        grouped[d.get("episode_id")].append(d)
    for rep in reps:
        settled = _episode_settled(grouped[rep.get("episode_id")], key)
        paired, missing = [], Counter()
        for d in settled:
            ev = d.get("evaluation") or {}
            symbol = {"US": "SPY", "HK": "HSI"}.get(d.get("leg"))
            reason = None
            if not symbol:
                reason = "unknown_market"
            elif ev.get("mark_horizon") != "open_of_session_to_close_of_next_session":
                reason = "unknown_window"
            elif d.get("action") in PASSIVE_ACTIONS:
                if ev.get("reference_reason") != "first_tradable_price_after_publication":
                    reason = "unknown_reference"
            elif ev.get("fill_reason") not in {"session_open", "gap_through"}:
                reason = "intraday_or_unknown_fill"
            start, end = ev.get("trigger_session"), ev.get(f"mark_{horizon}_session")
            if not reason and (not start or not end or end <= start):
                reason = "missing_window"
            bars = prices.get(symbol, {})
            opening = to_strict_finite_number((bars.get(start) or {}).get("open"))
            closing = to_strict_finite_number((bars.get(end) or {}).get("close"))
            if not reason and (opening is None or closing is None or opening <= 0 or closing <= 0):
                reason = "missing_benchmark_endpoints"
            if reason:
                missing[reason] += 1
                continue
            index_return = (closing / opening - 1) * 100
            sign = -1 if d.get("action") in SELL_ACTIONS else 1
            paired.append(_float(ev[key]) - sign * index_return)
        rep["benchmark_pair"] = {
            "excess": sum(paired) / len(paired) if paired else None,
            "paired_calls": len(paired), "settled_calls": len(settled),
            "excluded_calls": dict(missing),
        }


def _benchmark_aggregate(rows):
    pairs = [r["benchmark_pair"] for r in rows]
    values = [p["excess"] for p in pairs if p["excess"] is not None]
    calls = sum(p["settled_calls"] for p in pairs)
    paired_calls = sum(p["paired_calls"] for p in pairs)
    reasons = Counter()
    for p in pairs:
        reasons.update(p["excluded_calls"])
    return {
        "excess_benefit_pct": round(sum(values) / len(values), 4) if values else None,
        "benchmark_n_episodes": len(values),
        "benchmark_coverage_pct": round(100 * len(values) / len(rows), 1) if rows else None,
        "benchmark_paired_calls": paired_calls,
        "benchmark_settled_calls": calls,
        "benchmark_call_coverage_pct": round(100 * paired_calls / calls, 1) if calls else None,
        "benchmark_excluded_calls": dict(reasons),
    }


def compute_backtest(decisions: list[dict], *, benchmark: dict | None = None,
                     fx_rate: float | None = None) -> dict:
    if fx_rate is None:
        fx_rate = _default_usdhkd()
    if benchmark is None:
        try:
            benchmark = json.loads((sidecar_dir() / 'benchmark.json').read_text())
        except (OSError, ValueError):
            benchmark = {}
    if not isinstance(benchmark, dict):
        benchmark = {}
    horizons = {}
    for horizon, key in (("t1", "benefit_t1_pct"), ("t5", "benefit_t5_pct")):
        reps = episode_representatives(decisions, horizon)
        _benchmark_pairs(decisions, reps, horizon, benchmark)
        active = [r for r in reps if r.get("action") in ACTIVE_ACTIONS]
        followed = [r for r in reps if (r.get("execution") or {}).get("status") == "followed"]
        passive = [r for r in reps if r.get("action") in PASSIVE_ACTIONS]
        followed_active = [
            r for r in followed if r.get("action") in ACTIVE_ACTIONS
        ]
        horizons[horizon] = {
            # Keep the complete AI track record, including HOLD/WATCH episodes.
            # This is the v2 continuation of the migrated v1 "all calls" line;
            # `active` remains separate so passive market beta cannot masquerade
            # as evidence that cut/trim/add timing has alpha.
            "all": _aggregate(reps, key, fx_rate=fx_rate),
            "active": _aggregate(active, key, fx_rate=fx_rate),
            # The beta this book carried, shown rather than left implicit.
            # `_benefit` gives a HOLD the underlying's own move, so a hold in a
            # falling market scores a loss however right the hold was — and
            # 103 of the 166 August decisions were holds on a book down 28-66%.
            # Without this column the reader has no way to see how much of
            # `all` and `followed` is simply the market (#1087).
            "passive": _aggregate(passive, key, fx_rate=fx_rate),
            "followed": _aggregate(followed, key, fx_rate=fx_rate),
            # `followed` mixes both, which is why it reads as "listening to the
            # AI loses money, significantly" — measured 2026-08-26 at T+1:
            # n=107, 32.7%, −1.86%, CI [−3.25, −0.62]. This is the same question
            # asked of the calls that were actually a decision to do something.
            "followed_active": _aggregate(followed_active, key, fx_rate=fx_rate),
            "by_strategy": _breakdown(reps, lambda r: r.get("strategy_id"), key, fx_rate=fx_rate),
            "all_curve": _compounded_curve(reps, key, fx_rate=fx_rate),
            "active_curve": _compounded_curve(active, key, fx_rate=fx_rate),
            "followed_curve": _compounded_curve(followed, key, fx_rate=fx_rate),
            "all_win_rate_curve": _cumulative_win_rate_curve(reps, key),
            "active_win_rate_curve": _cumulative_win_rate_curve(active, key),
            # Absolute direction scores retain their original populations.
            "measures": {
                "all": "every episode, active and passive — AI track record",
                "active": "cut/trim/add timing only — the alpha question",
                "passive": "hold/watch only — the underlying's own move, i.e. beta",
                "followed": "every executed episode, active and passive mixed",
                "followed_active": "executed episodes that were a decision to act",
            },
        }
        for name, rows in (("all", reps), ("active", active), ("passive", passive),
                           ("followed", followed), ("followed_active", followed_active)):
            horizons[horizon][name].update(_benchmark_aggregate(rows))
    return {
        "schema_version": SCHEMA_VERSION,
        "method": ("one synthetic representative per strategy episode carrying that episode's mean benefit; "
                   "an episode is consecutive reaffirmations of the same (ticker, strategy, action) within a "
                   "4-calendar-day gap — a moved trigger or changed condition does NOT start a new episode; "
                   "capital is converted to USD at the published USDHKD rate before weighting, and the daily "
                   "capital-weighted benefit is compounded, never arithmetically summed across calls"),
        "capital_weight_fx": fx_rate,
        "benchmark_method": {
            "markets": {"US": "SPY", "HK": "HSI"},
            "measure": "directional broad-market excess in percentage points; not portfolio alpha or decision value",
            "formula": "benefit - direction * (benchmark mark close / trigger-session open - 1) * 100; direction=-1 for sells, +1 otherwise",
            "aggregation": "mean paired calls per episode, then equal-weight mean of covered episodes; partial episodes allowed",
            "coverage": "covered episodes / settled episodes; call coverage and exclusions reported separately",
            "leverage": "unscaled broad index; no beta, factor, leverage, fee or dividend adjustment",
            "source_generated_at": benchmark.get("generated_at"),
            "source_sha256": hashlib.sha256(json.dumps(benchmark, sort_keys=True).encode()).hexdigest(),
        },
        "horizons": horizons,
    }


def recent_decisions(decisions: list[dict], limit: int = 20) -> list[dict]:
    out = []
    for d in sorted(decisions, key=lambda x: (x.get("created_at", ""), x.get("decision_id", "")), reverse=True)[:limit]:
        ev = d.get("evaluation") or {}
        out.append({
            "date": d.get("plan_date"), "decision_id": d.get("decision_id"),
            "episode_id": d.get("episode_id"), "ticker": d.get("ticker"),
            "strategy_id": d.get("strategy_id"), "action": d.get("action"),
            "condition": d.get("condition"), "confidence": d.get("confidence"),
            "driven_by": d.get("driven_by"),
            "regime": d.get("regime", "unknown"), "status": ev.get("status"),
            "outcome": ev.get("outcome"), "benefit_t1_pct": ev.get("benefit_t1_pct"),
            "execution": (d.get("execution") or {}).get("status", "unknown"),
            "override": d.get("override"),
        })
    return out


def decision_delta(decisions: list[dict]) -> dict:
    dates = sorted({d.get("plan_date") for d in decisions if d.get("plan_date")})
    if not dates:
        return {"as_of": None, "new": [], "changed": [], "triggered": [], "active_overrides": []}
    latest = dates[-1]
    previous = dates[-2] if len(dates) > 1 else None
    cur = [d for d in decisions if d.get("plan_date") == latest]
    prev = [d for d in decisions if d.get("plan_date") == previous]
    prev_by_key = {(d.get("ticker"), d.get("strategy_id")): d for d in prev}
    new, changed = [], []
    for d in cur:
        compact = {"ticker": d.get("ticker"), "strategy_id": d.get("strategy_id"),
                   "action": d.get("action"), "condition": d.get("condition"),
                   "decision_id": d.get("decision_id")}
        old = prev_by_key.get((d.get("ticker"), d.get("strategy_id")))
        if not old:
            new.append(compact)
        elif (old.get("action") != d.get("action")
              or any((old.get("condition") or {}).get(key) != (d.get("condition") or {}).get(key)
                     for key in ("type", "price", "valid_for_sessions"))):
            compact["from_action"] = old.get("action")
            changed.append(compact)
    triggered = [{"ticker": d.get("ticker"), "strategy_id": d.get("strategy_id"), "action": d.get("action")}
                 for d in cur if (d.get("evaluation") or {}).get("triggered") is True]
    overrides = [{"ticker": d.get("ticker"), "strategy_id": d.get("strategy_id"),
                  "reason": (d.get("override") or {}).get("reason"),
                  "expires_on": (d.get("override") or {}).get("expires_on")}
                 for d in decisions if (d.get("override") or {}).get("status") == "active"]
    return {"as_of": latest, "previous": previous, "new": new, "changed": changed,
            "triggered": triggered, "active_overrides": overrides,
            "has_material_change": bool(new or changed or triggered or overrides)}
