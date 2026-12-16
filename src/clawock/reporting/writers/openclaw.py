"""OpenClaw writer adapter: one agent turn via the gateway, no delivery.

The agent gets the same write-only prompt as mcode. It may use its own tools
and workspace, but the runner still owns preflight, postflight and delivery.
Use a dedicated agent whose tool policy excludes message/cron tools; the prompt
asks it not to send, but OpenClaw's tools are governed by its own policy.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import uuid

from .base import (
    ErrorClass,
    NormalizedUsage,
    WriteRequest,
    WriterCapabilities,
    WriterDraft,
    WriterError,
    build_prompt,
    classify_error,
    is_upstream_sentinel,
    normalize_single_shot_output,
)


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


def _payload_text(response: dict) -> str:
    """OpenClaw's gateway response nests the reply in a few legacy shapes."""
    candidates = [
        response.get("text"),
        response.get("output"),
        response.get("message"),
        (response.get("result") or {}).get("text"),
        (response.get("result") or {}).get("output"),
    ]
    payloads = (response.get("result") or {}).get("payloads") or []
    if isinstance(payloads, list):
        candidates.extend(
            item.get("text")
            for item in payloads
            if isinstance(item, dict) and item.get("text")
        )
    for value in candidates:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _agent_meta(response: dict) -> dict:
    res = response.get("result") if isinstance(response.get("result"), dict) else {}
    meta = res.get("meta") if isinstance(res.get("meta"), dict) else {}
    agent_meta = meta.get("agentMeta")
    return agent_meta if isinstance(agent_meta, dict) else {}


def _extract_usage(response: dict) -> dict:
    meta = _agent_meta(response)
    for candidate in (
        meta.get("usage"),
        response.get("usage"),
        (response.get("result") or {}).get("usage"),
    ):
        if isinstance(candidate, dict) and candidate:
            return candidate
    return {}


def _extract_session_id(response: dict, fallback: str) -> str:
    meta = _agent_meta(response)
    for candidate in (
        meta.get("sessionId"),
        response.get("sessionId"),
        (response.get("result") or {}).get("sessionId"),
        response.get("runId"),
        fallback,
    ):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return fallback


def _extract_model(response: dict, fallback: str) -> str:
    meta = _agent_meta(response)
    provider = meta.get("provider")
    model = meta.get("model")
    if provider and model:
        return f"{provider}/{model}"
    if model:
        return str(model)
    return str(response.get("model") or fallback)


class OpenClawWriter:
    name = "openclaw"
    capabilities = WriterCapabilities(
        single_shot=True,
        single_shot_revise=True,
        provider_family="openclaw_gateway",
        supports_system_prompt_override=False,
        supports_session_resume=True,
        supports_standard_mode_retry=False,
        default_call_timeout_s=180,
    )

    def _binary(self, request: WriteRequest) -> str:
        path = (
            request.options.get("openclaw")
            or os.environ.get("CLAWOCK_OPENCLAW")
            or shutil.which("openclaw")
        )
        if not path:
            raise WriterError(
                "openclaw is not installed; pass --openclaw or CLAWOCK_OPENCLAW",
                error_class=ErrorClass.CONFIG_ERROR,
            )
        return str(path)

    def _exec(
        self, request: WriteRequest, prompt: str, session: str = ""
    ) -> WriterDraft:
        agent = str(
            request.options.get("agent")
            or os.environ.get("CLAWOCK_OPENCLAW_AGENT")
            or ""
        )
        if not agent:
            raise WriterError(
                "openclaw writer needs --openclaw-agent or CLAWOCK_OPENCLAW_AGENT",
                error_class=ErrorClass.CONFIG_ERROR,
            )
        prompt_path = request.prose_out.parent / "writer-prompt.txt"
        prompt_path.parent.mkdir(parents=True, exist_ok=True)
        prompt_path.write_text(prompt, encoding="utf-8")
        cmd = [
            self._binary(request),
            "agent",
            "--agent",
            agent,
            "--message-file",
            str(prompt_path),
            "--json",
            "--timeout",
            str(request.timeout),
        ]
        if request.model:
            cmd += ["--model", request.model]
        if request.effort:
            cmd += ["--thinking", request.effort]
        if session:
            cmd += ["--session-id", session]
        else:
            # Always isolate writer runs from the live chat session when no
            # explicit session key was supplied, preventing queue stalls behind
            # interactive traffic.
            session_key = str(
                request.options.get("session_key")
                or f"report-writer-{request.market}-{request.phase}-{uuid.uuid4().hex[:8]}"
            )
            cmd += ["--session-key", session_key]
        started = time.monotonic()
        try:
            done = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=request.timeout + 60,
                env={**os.environ},
            )
        except subprocess.TimeoutExpired:
            elapsed = round(time.monotonic() - started, 2)
            raise WriterError(
                f"openclaw agent timed out after {request.timeout}s",
                error_class=ErrorClass.TIMEOUT,
                elapsed_s=elapsed,
            ) from None
        elapsed = round(time.monotonic() - started, 2)
        response = _json_tail(done.stdout or "")
        if done.returncode != 0 or response.get("status") not in (None, "ok"):
            detail = (
                response.get("error")
                or response.get("summary")
                or (done.stderr or "").strip()[-500:]
            )
            msg = f"openclaw agent failed (exit {done.returncode}): {detail or 'no detail'}"
            raise WriterError(
                msg,
                error_class=classify_error(msg),
                elapsed_s=elapsed,
            )
        if request.single_shot:
            raw_text = _payload_text(response)
            if not raw_text and request.prose_out.exists():
                raw_text = request.prose_out.read_text(encoding="utf-8")
            if is_upstream_sentinel(raw_text):
                raise WriterError(
                    f"openclaw agent returned upstream error sentinel: {raw_text.strip()}",
                    error_class=ErrorClass.UPSTREAM_SENTINEL,
                    elapsed_s=elapsed,
                )
            prose, refs = normalize_single_shot_output(raw_text)
            if not prose:
                raise WriterError(
                    "openclaw agent returned no prose and wrote no prose file",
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
                request.data_refs_out.unlink(missing_ok=True)
        elif not request.prose_out.exists():
            text = _payload_text(response)
            if is_upstream_sentinel(text):
                raise WriterError(
                    f"openclaw agent returned upstream error sentinel: {text.strip()}",
                    error_class=ErrorClass.UPSTREAM_SENTINEL,
                    elapsed_s=elapsed,
                )
            if not text:
                raise WriterError(
                    "openclaw agent returned no prose and wrote no prose file",
                    error_class=ErrorClass.EMPTY_OUTPUT,
                    elapsed_s=elapsed,
                )
            request.prose_out.write_text(text + "\n", encoding="utf-8")
        usage = _extract_usage(response)
        model_str = _extract_model(response, request.model)
        norm_usage = NormalizedUsage.from_raw(
            usage,
            turns=1,
            tool_calls=0 if request.single_shot else 1,
            model=model_str,
        )
        return WriterDraft(
            prose_path=request.prose_out,
            data_refs_path=request.data_refs_out
            if request.data_refs_out.exists()
            else None,
            session=_extract_session_id(response, session),
            usage=usage,
            model=model_str,
            elapsed_s=elapsed,
            raw=response,
            normalized_usage=norm_usage,
            capabilities=self.capabilities,
        )

    def generate(self, request: WriteRequest) -> WriterDraft:
        return self._exec(request, build_prompt(request, writer_name=self.name))

    def revise(
        self, request: WriteRequest, draft: WriterDraft, issues: list[dict]
    ) -> WriterDraft:
        issues_text = json.dumps(issues, ensure_ascii=False, indent=1)[:8000]
        if request.single_shot:
            # Stay single-shot & tool-free on revision so OpenClaw does not
            # spin up a multi-turn coding-agent loop over workspace files.
            prompt = f"""这是 postflight 退回后的定向修订，不是重写。

## 当前草稿（全文）
{_read_text(draft.prose_path)}

## 本代写作包（令牌只能从这里取）
{_read_text(request.brief)}

## postflight issues（只处理 severity=error；advisory 可顺手改）
{issues_text}

只修被点名的 error（补引用/改字段/改措辞），把完整修订稿作为最后一条消息原文返回。
关键数据点仍用 {{{{语义ID}}}}，逐字照抄写作包；段标题直接用 `▎情绪面` 等开头，不要加 `##`；不要写 /ctx 路径，不要调用任何工具，不要发消息。
完成后只回复修订后的完整正文。
"""
            return self._exec(request, prompt)
        prompt = f"""这是 postflight 退回后的定向修订，不是重写。

草稿：{draft.prose_path.resolve()}
context：{request.context_file.resolve()}
证据目录：{request.evidence_file.resolve()}

postflight issues（只处理 severity=error；advisory 可顺手改，不要重写全文）：
{issues_text}

只修被点名的 error（补语义占位符/改字段/改措辞），把完整修订稿写回同一路径。
关键数据点仍用 {{{{语义ID}}}}；不要写 /ctx 路径，不要调用 clawock，不要发消息。
完成后只回复 OK。
"""
        return self._exec(request, prompt, session=draft.session)


def _read_text(path) -> str:
    if not path:
        return ""
    try:
        return str(path.read_text(encoding="utf-8"))
    except OSError:
        return ""
