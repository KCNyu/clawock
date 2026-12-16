"""MiniMax Code (`mcode`) writer adapter: one headless exec turn."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time

from .base import (
    ErrorClass,
    NormalizedUsage,
    WriteRequest,
    WriterCapabilities,
    WriterDraft,
    WriterError,
    build_prompt,
    classify_error,
    is_sensitive_error,
    is_upstream_sentinel,
    normalize_single_shot_output,
)

#: Replaces mcode's 25 KiB coding-agent identity prompt for writer runs. The
#: transport, environment and tool guidance mcode appends stay; the agent
#: persona does not: a report writer needs the brief and the rules, not a tour
#: of a coding harness.
WRITER_PERSONA = """你是 Rick 的报告写作引擎，只负责把给定写作包写成一份中文报告正文。
- 输入已由确定性程序准备好：不要重新计算、不要另查行情、不要调用无关工具。
- 正文里的关键数字只能来自写作包给出的 {{令牌}}，逐字照抄；不要手写数值或英文键名。
- 遵守写作包的结构与禁写项；不要引 severity/grade/status 元数据；段标题直接以 `▎情绪面` 等开头，不加 `##`。
- `...cite` 与 `research.*` 令牌会原位展开为完整出处，令牌前不要重复手写标题；`...ack` 令牌不要套空括号。
- 只交付正文；不要解释过程，不要调用 clawock，不要发消息，不要 git 操作。
"""

#: Single lightweight turn normally finishes in 15–25s. Capping the per-call
#: timeout bounds mcode's internal backoff on upstream 400 `1026` retries so
#: the declarative fallback policy can recover within the 90s budget instead of
#: burning >200s inside one doomed call.
DEFAULT_LIGHTWEIGHT_CALL_TIMEOUT_S = 50
DEFAULT_STANDARD_CALL_TIMEOUT_S = 75


def is_sensitive_input_error(error: str) -> bool:
    """True when upstream rejected the prompt with MiniMax input safety 1026."""
    return classify_error(error) == ErrorClass.SENSITIVE_INPUT


def is_sensitive_output_error(error: str) -> bool:
    """True when upstream rejected the reply with MiniMax output safety 1027."""
    return classify_error(error) == ErrorClass.SENSITIVE_OUTPUT


def _split_output(text: str) -> tuple[str, list[str]]:
    """Backwards-compatible alias for the shared single-shot output cleaner."""
    return normalize_single_shot_output(text)


def _json_tail(text: str) -> dict:
    try:
        whole = json.loads((text or "").strip())
        if isinstance(whole, dict):
            return whole
    except ValueError:
        pass
    for line in reversed((text or "").strip().splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return {}


class McodeWriter:
    name = "mcode"
    capabilities = WriterCapabilities(
        single_shot=True,
        single_shot_revise=True,
        provider_family="minimax",
        supports_system_prompt_override=True,
        supports_session_resume=True,
        supports_standard_mode_retry=True,
        default_call_timeout_s=DEFAULT_LIGHTWEIGHT_CALL_TIMEOUT_S,
    )

    def _binary(self, request: WriteRequest) -> str:
        path = (
            request.options.get("mcode")
            or os.environ.get("CLAWOCK_MCODE")
            or shutil.which("mcode")
        )
        if not path:
            raise WriterError(
                "mcode is not installed; pass --mcode or CLAWOCK_MCODE",
                error_class=ErrorClass.CONFIG_ERROR,
            )
        return str(path)

    def _call_timeout(self, request: WriteRequest, *, lightweight: bool) -> int:
        explicit = request.options.get("call_timeout")
        if isinstance(explicit, int) and explicit > 0:
            return min(request.timeout, explicit)
        if request.single_shot:
            cap = (
                DEFAULT_LIGHTWEIGHT_CALL_TIMEOUT_S
                if lightweight
                else DEFAULT_STANDARD_CALL_TIMEOUT_S
            )
            return min(request.timeout, cap)
        return request.timeout

    def _exec(
        self, request: WriteRequest, prompt: str, session: str = ""
    ) -> WriterDraft:
        prompt_path = request.prose_out.parent / "writer-prompt.txt"
        prompt_path.parent.mkdir(parents=True, exist_ok=True)
        prompt_path.write_text(prompt, encoding="utf-8")
        lightweight = bool(request.single_shot and request.options.get("lightweight", True))
        call_timeout = self._call_timeout(request, lightweight=lightweight)
        cmd = [
            self._binary(request),
            "exec",
            "--cwd",
            str(request.workspace),
            "--permission",
            str(request.options.get("permission") or "full"),
            "--output-format",
            "json",
            "--timeout",
            f"{call_timeout}s",
            "--max-steps",
            str(request.options.get("max_steps") or 24),
            "--prompt-mode",
            str(request.options.get("prompt_mode") or "work"),
        ]
        # The writer needs read/write, not the programmatic-tool-calling wrapper:
        # its 25 KiB description is paid on every call of the run.
        if not request.options.get("ptc"):
            cmd += ["--no-ptc"]
        if lightweight:
            cmd += ["--mode", "lightweight"]
        if str(request.options.get("system_prompt") or "persona") != "mcode":
            persona = prompt_path.parent / "mcode-persona.md"
            persona.write_text(WRITER_PERSONA, encoding="utf-8")
            cmd += ["--system-prompt-file", str(persona)]
        if request.model:
            cmd += ["--model", request.model]
        if request.effort:
            cmd += ["--effort", request.effort]
        if session:
            cmd += ["--session", session]
        cmd += ["--input", "-"]
        started = time.monotonic()
        sub_timeout = call_timeout + (8 if request.single_shot else 180)
        try:
            done = subprocess.run(
                cmd,
                input=prompt,
                text=True,
                capture_output=True,
                timeout=sub_timeout,
                env={**os.environ},
            )
        except subprocess.TimeoutExpired as exc:
            elapsed = round(time.monotonic() - started, 2)
            # Surface any 1026/1027 text printed before the bounded timeout
            # killed mcode's internal backoff loop.
            partial = f"{exc.stdout or ''}\n{exc.stderr or ''}"
            err_cls = (
                classify_error(partial)
                if is_sensitive_error(partial)
                else ErrorClass.TIMEOUT
            )
            raise WriterError(
                f"mcode timed out after {call_timeout}s",
                error_class=err_cls,
                elapsed_s=elapsed,
            ) from None
        elapsed = round(time.monotonic() - started, 2)
        result = _json_tail(done.stdout or "")
        if done.returncode != 0 or result.get("status") != "succeeded":
            detail = (result.get("error") or {}).get("message") or (
                done.stderr or ""
            ).strip()[-500:]
            msg = f"mcode failed (exit {done.returncode}): {detail or 'no detail'}"
            raise WriterError(
                msg,
                error_class=classify_error(msg),
                elapsed_s=elapsed,
            )
        if request.single_shot:
            raw_out = str(result.get("output") or "")
            if is_upstream_sentinel(raw_out):
                raise WriterError(
                    f"mcode returned upstream error sentinel: {raw_out.strip()}",
                    error_class=ErrorClass.UPSTREAM_SENTINEL,
                    elapsed_s=elapsed,
                )
            prose, refs = normalize_single_shot_output(raw_out)
            if not prose:
                raise WriterError(
                    "mcode succeeded but returned no prose text",
                    error_class=ErrorClass.EMPTY_OUTPUT,
                    elapsed_s=elapsed,
                )
            request.prose_out.write_text(prose + "\n", encoding="utf-8")
            if refs:
                request.data_refs_out.write_text(
                    json.dumps({"ids": refs}, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
            else:
                # The new draft replaces the entire previous single-shot response.
                request.data_refs_out.unlink(missing_ok=True)
        elif not request.prose_out.exists():
            text = str(result.get("output") or "").strip()
            if not text:
                raise WriterError(
                    "mcode succeeded but wrote no prose and returned no text",
                    error_class=ErrorClass.EMPTY_OUTPUT,
                    elapsed_s=elapsed,
                )
            request.prose_out.write_text(text + "\n", encoding="utf-8")
        usage = result.get("usage") or {}
        model_str = str(result.get("model") or request.model)
        turns = result.get("steps") or result.get("turns") or 1
        norm_usage = NormalizedUsage.from_raw(
            usage,
            turns=turns if isinstance(turns, int) else 1,
            tool_calls=0 if request.single_shot else _tool_calls(result),
            model=model_str,
        )
        return WriterDraft(
            prose_path=request.prose_out,
            data_refs_path=request.data_refs_out
            if request.data_refs_out.exists()
            else None,
            session=str(result.get("sessionId") or session),
            usage=usage,
            model=model_str,
            elapsed_s=elapsed,
            raw=result,
            normalized_usage=norm_usage,
            capabilities=self.capabilities,
        )

    def generate(self, request: WriteRequest) -> WriterDraft:
        return self._exec(request, build_prompt(request, writer_name=self.name))

    def revise(
        self, request: WriteRequest, draft: WriterDraft, issues: list[dict]
    ) -> WriterDraft:
        if request.single_shot:
            return self._exec(request, self._revise_prompt(request, draft, issues))
        return self._exec(
            request,
            self._revise_prompt(request, draft, issues),
            session=draft.session,
        )

    def _revise_prompt(
        self, request: WriteRequest, draft: WriterDraft, issues: list[dict]
    ) -> str:
        issues_text = json.dumps(issues, ensure_ascii=False, indent=1)[:8000]
        if request.single_shot:
            # A lightweight turn has no tools: it cannot open the draft or the
            # brief, so both travel inline or the revision cannot be done.
            return f"""这是 postflight 退回后的定向修订，不是重写。

## 当前草稿（全文）
{_read_text(draft.prose_path)}

## 本代写作包（令牌只能从这里取）
{_read_text(request.brief)}

## postflight issues（只处理 severity=error；advisory 可顺手改）
{issues_text}

只修被点名的 error（补引用/改字段/改措辞），把完整修订稿作为最后一条消息原文返回。
关键数据点仍用 {{{{语义ID}}}}，逐字照抄写作包；段标题直接用 `▎情绪面` 等开头，不要加 `##`；不要写 /ctx 路径，不要调用工具，不要发消息。
完成后只回复修订后的完整正文。
"""
        return f"""这是 postflight 退回后的定向修订，不是重写。

草稿：{draft.prose_path.resolve()}
写作包：{request.brief.resolve() if request.brief else "(无)"}

postflight issues（只处理 severity=error；advisory 可顺手改，不要重写全文）：
{issues_text}

只修被点名的 error（补语义占位符/改字段/改措辞），把完整修订稿写回同一路径。
关键数据点仍用 {{{{语义ID}}}}；不要写 /ctx 路径，不要调用 clawock，不要发消息。
完成后只回复 OK。
"""


def _tool_calls(result: dict) -> int:
    value = result.get("toolCalls")
    if isinstance(value, int):
        return value
    if isinstance(value, list):
        return len(value)
    return 0


def _read_text(path) -> str:
    if not path:
        return ""
    try:
        return str(path.read_text(encoding="utf-8"))
    except OSError:
        return ""
