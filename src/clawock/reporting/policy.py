"""Declarative, auditable fallback and degradation policy engine for report writers.

All retry, safety-sanitization, and fail-closed transitions live here as
declared data (`FallbackPolicy` -> `PolicyRule` -> `RecoveryAction`) rather
than ad-hoc `if writer == ...` / `try/except` branches inside `reporting.run`.

Invariants enforced mechanically by this module:
1. **No silent vendor/model switch**: every retry step preserves `request.model`
   verbatim (`feedback-mcode-minimax-provider`, `feedback-report-minimax-model-routing`).
2. **Bounded budget**: at most one attempt per declared action; total recovery
   attempts are capped by `policy.max_attempts`.
3. **Full auditability**: every transition emits a structured `PolicyTransition`
   record (`event="policy_transition"`) into the runner ledger.
4. **Fail-closed option**: when all writer attempts exhaust, the caller gets an
   explicit `terminal_action` (`FALLBACK_DETERMINISTIC_CARD` or `ABORT`) instead
   of silently dropping the slot.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from enum import Enum
import re
from pathlib import Path
import time
from typing import Callable

from .writers.base import (
    ErrorClass,
    ReportWriter,
    WriteRequest,
    WriterCapabilities,
    WriterDraft,
    WriterError,
)


class RecoveryAction(str, Enum):
    """Atomic, auditable recovery steps a policy may declare."""

    SANITIZE_BRIEF_RETRY = "sanitize_brief_retry"
    STANDARD_MODE_RETRY = "standard_mode_retry"
    SAME_MODEL_RETRY = "same_model_retry"
    FALLBACK_DETERMINISTIC_CARD = "fallback_deterministic_card"
    ABORT = "abort"


@dataclass(frozen=True)
class FallbackPolicy:
    """Declarative mapping from canonical `ErrorClass` to ordered recovery actions."""

    name: str
    rules: dict[ErrorClass, tuple[RecoveryAction, ...]]
    default_actions: tuple[RecoveryAction, ...] = (
        RecoveryAction.FALLBACK_DETERMINISTIC_CARD,
    )
    max_writer_attempts: int = 3
    total_timeout_s: int | None = None
    min_retry_timeout_s: int = 15


@dataclass(frozen=True)
class PolicyTransition:
    """Audit record written to the runner JSONL ledger on every recovery hop."""

    policy: str
    step: int
    error_class: str
    action: str
    writer: str
    model: str
    from_mode: str
    to_mode: str
    elapsed_s: float
    redacted_lines: int = 0
    error: str = ""

    def to_ledger_event(self, *, tag: str, job: str) -> dict:
        return {
            "event": "policy_transition",
            "tag": tag,
            "job": job,
            **asdict(self),
        }


@dataclass
class ExecutionOutcome:
    """Result of executing a writer turn under a declared `FallbackPolicy`."""

    draft: WriterDraft | None
    request: WriteRequest
    transitions: list[PolicyTransition]
    terminal_action: RecoveryAction | None = None
    last_error: WriterError | None = None

    @property
    def ok(self) -> bool:
        return self.draft is not None

    @property
    def sensitive_retried(self) -> bool:
        return any(
            t.error_class
            in (ErrorClass.SENSITIVE_INPUT.value, ErrorClass.SENSITIVE_OUTPUT.value)
            or t.action
            in (
                RecoveryAction.SANITIZE_BRIEF_RETRY.value,
                RecoveryAction.STANDARD_MODE_RETRY.value,
            )
            for t in self.transitions
        )


#: Canonical MiniMax-only policy:
#: - On 1026/1027 or a bounded lightweight timeout (often caused by mcode's
#:   internal 1026 retry backoff), first redact untrusted third-party headline
#:   strings from the brief while keeping every audited number and `{{token}}`
#:   intact and retry on the exact same MiniMax model in fast lightweight mode;
#:   if still blocked (or if the brief had no headlines to redact), retry once
#:   in standard mode (`--permission off --max-steps 2`); if still blocked,
#:   fail closed to the deterministic data-only card.
#: - On upstream sentinel / rate limit / empty output, retry once on the same
#:   model, then fail closed to the deterministic card.
#: - On configuration errors (missing binary / invalid model route), abort
#:   immediately without pointless retries.
POLICIES: dict[str, FallbackPolicy] = {
    "minimax_strict_v1": FallbackPolicy(
        name="minimax_strict_v1",
        rules={
            ErrorClass.SENSITIVE_INPUT: (
                RecoveryAction.SANITIZE_BRIEF_RETRY,
                RecoveryAction.STANDARD_MODE_RETRY,
                RecoveryAction.FALLBACK_DETERMINISTIC_CARD,
            ),
            ErrorClass.SENSITIVE_OUTPUT: (
                RecoveryAction.SANITIZE_BRIEF_RETRY,
                RecoveryAction.STANDARD_MODE_RETRY,
                RecoveryAction.FALLBACK_DETERMINISTIC_CARD,
            ),
            ErrorClass.TIMEOUT: (
                RecoveryAction.SANITIZE_BRIEF_RETRY,
                RecoveryAction.STANDARD_MODE_RETRY,
                RecoveryAction.FALLBACK_DETERMINISTIC_CARD,
            ),
            ErrorClass.UPSTREAM_SENTINEL: (
                RecoveryAction.SAME_MODEL_RETRY,
                RecoveryAction.FALLBACK_DETERMINISTIC_CARD,
            ),
            ErrorClass.RATE_LIMIT: (
                RecoveryAction.SAME_MODEL_RETRY,
                RecoveryAction.FALLBACK_DETERMINISTIC_CARD,
            ),
            ErrorClass.EMPTY_OUTPUT: (
                RecoveryAction.SAME_MODEL_RETRY,
                RecoveryAction.FALLBACK_DETERMINISTIC_CARD,
            ),
            ErrorClass.CONFIG_ERROR: (RecoveryAction.ABORT,),
        },
        max_writer_attempts=3,
        total_timeout_s=90,
        min_retry_timeout_s=15,
    ),
    "no_fallback": FallbackPolicy(
        name="no_fallback",
        rules={},
        default_actions=(RecoveryAction.ABORT,),
        max_writer_attempts=1,
    ),
}


def get_policy(name: str | None) -> FallbackPolicy:
    key = str(name or "minimax_strict_v1").strip() or "minimax_strict_v1"
    if key not in POLICIES:
        raise ValueError(
            f"unknown report fallback policy: {key!r} (known: {', '.join(sorted(POLICIES))})"
        )
    return POLICIES[key]


_NEWS_BULLET_WITH_TOKEN = re.compile(
    r"^(\s*-\s*(?:\[\d+\]\s*)?(?:★\s*优先外部催化\s*)?)《[^》\n]+》[^\n]*?(\s*→\s*\{\{[A-Za-z0-9_.\-]+\}\})\s*$"
)


def sanitize_brief_for_safety(brief_text: str) -> tuple[str, int]:
    """Deterministically strip third-party news/research headline literals.

    Preserves every audited holding, price, move, peer rank, plan, risk debt,
    and every `{{semantic.id}}` token so the writer can still produce a fully
    verified, strictly citable report without feeding untrusted third-party
    headline text or sensitive outlet names into the upstream safety filter.
    """
    out_lines: list[str] = []
    redacted = 0
    for line in (brief_text or "").splitlines():
        match = _NEWS_BULLET_WITH_TOKEN.match(line)
        if match:
            prefix, token_tail = match.groups()
            out_lines.append(
                f"{prefix}外部财经资讯摘要（第三方标题已脱敏，直接引用令牌）{token_tail}"
            )
            redacted += 1
            continue
        out_lines.append(line)
    return "\n".join(out_lines) + ("\n" if brief_text.endswith("\n") else ""), redacted


def _mode_label(request: WriteRequest) -> str:
    if request.single_shot and request.options.get("lightweight", True):
        return "lightweight_sanitized" if request.options.get("brief_sanitized") else "lightweight"
    if request.options.get("system_prompt") == "mcode" and request.options.get("permission") == "off":
        return "standard_no_tools"
    return "tool_using"


def _standard_mode_request(request: WriteRequest) -> WriteRequest:
    return replace(
        request,
        options={
            **request.options,
            "lightweight": False,
            "system_prompt": "mcode",
            "permission": "off",
            "max_steps": 2,
        },
    )


def _sanitized_brief_request(
    request: WriteRequest,
) -> tuple[WriteRequest | None, int]:
    if not request.brief or not request.brief.exists():
        return None, 0
    if request.options.get("brief_sanitized"):
        return None, 0
    original = request.brief.read_text(encoding="utf-8")
    sanitized, redacted = sanitize_brief_for_safety(original)
    if redacted <= 0:
        return None, 0
    sanitized_path: Path = request.brief.parent / "writer-brief.sanitized.md"
    sanitized_path.write_text(sanitized, encoding="utf-8")
    return (
        replace(
            request,
            brief=sanitized_path,
            options={**request.options, "brief_sanitized": True},
        ),
        redacted,
    )


def _terminal_action(
    actions: tuple[RecoveryAction, ...],
    default_actions: tuple[RecoveryAction, ...],
) -> RecoveryAction:
    for seq in (actions, default_actions):
        for action in seq:
            if action in (
                RecoveryAction.FALLBACK_DETERMINISTIC_CARD,
                RecoveryAction.ABORT,
            ):
                return action
    return RecoveryAction.ABORT


def _clamp_call_timeout(request: WriteRequest, remaining_s: float) -> WriteRequest:
    cap = max(1, int(remaining_s))
    existing = request.options.get("call_timeout")
    if isinstance(existing, int) and not isinstance(existing, bool) and existing > 0:
        cap = min(existing, cap)
    return replace(request, options={**request.options, "call_timeout": cap})


def execute_writer_with_policy(
    writer: ReportWriter,
    initial_request: WriteRequest,
    policy: FallbackPolicy,
    *,
    on_transition: Callable[[PolicyTransition], None] | None = None,
) -> ExecutionOutcome:
    """Run `writer.generate` and execute declared recovery hops on failure."""
    caps = getattr(writer, "capabilities", None)
    if not isinstance(caps, WriterCapabilities):
        caps = WriterCapabilities()

    request = initial_request
    transitions: list[PolicyTransition] = []
    tried_actions: set[RecoveryAction] = set()
    attempts = 0
    last_error: WriterError | None = None
    started = time.monotonic()
    cumulative_elapsed_s = 0.0

    def _emit_terminal(
        action: RecoveryAction,
        *,
        err_cls: ErrorClass,
        exc: WriterError,
        error_text: str | None = None,
    ) -> ExecutionOutcome:
        transition = PolicyTransition(
            policy=policy.name,
            step=len(transitions) + 1,
            error_class=err_cls.value,
            action=action.value,
            writer=writer.name,
            model=request.model,
            from_mode=_mode_label(request),
            to_mode=action.value,
            elapsed_s=exc.elapsed_s,
            error=(error_text if error_text is not None else str(exc))[:300],
        )
        transitions.append(transition)
        if on_transition:
            on_transition(transition)
        return ExecutionOutcome(
            draft=None,
            request=request,
            transitions=transitions,
            terminal_action=action,
            last_error=exc,
        )

    while attempts < policy.max_writer_attempts:
        attempts += 1
        try:
            draft = writer.generate(request)
            return ExecutionOutcome(
                draft=draft,
                request=request,
                transitions=transitions,
            )
        except WriterError as exc:
            last_error = exc
            cumulative_elapsed_s += max(0.0, float(exc.elapsed_s or 0.0))
            err_cls = exc.error_class
            actions = policy.rules.get(err_cls, policy.default_actions)
            terminal = _terminal_action(actions, policy.default_actions)

            # No retry budget left: emit the declared terminal action immediately
            # instead of logging a phantom retry transition that will never run.
            if attempts >= policy.max_writer_attempts:
                return _emit_terminal(terminal, err_cls=err_cls, exc=exc)

            # Whole-chain timeout budget check (uses wall clock or adapter-reported
            # elapsed_s, whichever is larger, so both live runs and fast tests obey it).
            remaining_s: float | None = None
            if policy.total_timeout_s is not None:
                used_s = max(time.monotonic() - started, cumulative_elapsed_s)
                remaining_s = policy.total_timeout_s - used_s
                if remaining_s < policy.min_retry_timeout_s:
                    return _emit_terminal(
                        terminal,
                        err_cls=err_cls,
                        exc=exc,
                        error_text=(
                            f"chain timeout budget exhausted "
                            f"({used_s:.1f}s/{policy.total_timeout_s}s): {exc}"
                        ),
                    )

            next_request: WriteRequest | None = None
            chosen_action: RecoveryAction | None = None
            redacted = 0

            for action in actions:
                if action in (
                    RecoveryAction.FALLBACK_DETERMINISTIC_CARD,
                    RecoveryAction.ABORT,
                ):
                    return _emit_terminal(action, err_cls=err_cls, exc=exc)

                if action in tried_actions:
                    continue

                if action == RecoveryAction.SANITIZE_BRIEF_RETRY:
                    candidate, redacted = _sanitized_brief_request(request)
                    if candidate is None:
                        continue
                    next_request = candidate
                    chosen_action = action
                    break

                if action == RecoveryAction.STANDARD_MODE_RETRY:
                    if not (
                        caps.supports_standard_mode_retry
                        and request.single_shot
                        and request.options.get("lightweight", True)
                    ):
                        continue
                    next_request = _standard_mode_request(request)
                    chosen_action = action
                    break

                if action == RecoveryAction.SAME_MODEL_RETRY:
                    next_request = replace(request)
                    chosen_action = action
                    break

            if next_request is None or chosen_action is None:
                return _emit_terminal(terminal, err_cls=err_cls, exc=exc)

            if remaining_s is not None:
                next_request = _clamp_call_timeout(next_request, remaining_s)

            # Mechanical MiniMax-only / no-silent-vendor-swap invariant.
            if next_request.model != initial_request.model:
                raise AssertionError(
                    f"policy {policy.name} attempted model swap "
                    f"{initial_request.model!r} -> {next_request.model!r}"
                )

            tried_actions.add(chosen_action)
            transition = PolicyTransition(
                policy=policy.name,
                step=len(transitions) + 1,
                error_class=err_cls.value,
                action=chosen_action.value,
                writer=writer.name,
                model=next_request.model,
                from_mode=_mode_label(request),
                to_mode=_mode_label(next_request),
                elapsed_s=exc.elapsed_s,
                redacted_lines=redacted,
                error=str(exc)[:300],
            )
            transitions.append(transition)
            if on_transition:
                on_transition(transition)
            request = next_request

    return ExecutionOutcome(
        draft=None,
        request=request,
        transitions=transitions,
        terminal_action=_terminal_action((), policy.default_actions),
        last_error=last_error,
    )
