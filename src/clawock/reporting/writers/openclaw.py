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

from .base import WriteRequest, WriterDraft, WriterError, build_prompt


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


class OpenClawWriter:
    name = "openclaw"

    def _binary(self, request: WriteRequest) -> str:
        path = (
            request.options.get("openclaw")
            or os.environ.get("CLAWOCK_OPENCLAW")
            or shutil.which("openclaw")
        )
        if not path:
            raise WriterError(
                "openclaw is not installed; pass --openclaw or CLAWOCK_OPENCLAW"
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
                "openclaw writer needs --openclaw-agent or CLAWOCK_OPENCLAW_AGENT"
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
        session_key = str(request.options.get("session_key") or "")
        if session_key and not session:
            cmd += ["--session-key", session_key]
        try:
            done = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=request.timeout + 60,
                env={**os.environ},
            )
        except subprocess.TimeoutExpired:
            raise WriterError(
                f"openclaw agent timed out after {request.timeout}s"
            ) from None
        response = _json_tail(done.stdout or "")
        if done.returncode != 0 or response.get("status") not in (None, "ok"):
            detail = (
                response.get("error")
                or response.get("summary")
                or (done.stderr or "").strip()[-500:]
            )
            raise WriterError(
                f"openclaw agent failed (exit {done.returncode}): {detail or 'no detail'}"
            )
        if not request.prose_out.exists():
            text = _payload_text(response)
            if not text:
                raise WriterError(
                    "openclaw agent returned no prose and wrote no prose file"
                )
            request.prose_out.write_text(text + "\n", encoding="utf-8")
        return WriterDraft(
            prose_path=request.prose_out,
            data_refs_path=request.data_refs_out
            if request.data_refs_out.exists()
            else None,
            session=str(
                response.get("sessionId")
                or response.get("runId")
                or (response.get("result") or {}).get("sessionId")
                or session
            ),
            usage=response.get("usage")
            or (response.get("result") or {}).get("usage")
            or {},
            model=str(response.get("model") or request.model),
            raw=response,
        )

    def generate(self, request: WriteRequest) -> WriterDraft:
        return self._exec(request, build_prompt(request, writer_name=self.name))

    def revise(
        self, request: WriteRequest, draft: WriterDraft, issues: list[dict]
    ) -> WriterDraft:
        prompt = f"""这是 postflight 退回后的定向修订，不是重写。

草稿：{draft.prose_path.resolve()}
context：{request.context_file.resolve()}
证据目录：{request.evidence_file.resolve()}

postflight issues（只处理 severity=error；advisory 可顺手改，不要重写全文）：
{json.dumps(issues, ensure_ascii=False, indent=1)[:8000]}

只修被点名的 error（补语义占位符/改字段/改措辞），把完整修订稿写回同一路径。
关键数据点仍用 {{{{语义ID}}}}；不要写 /ctx 路径，不要调用 clawock，不要发消息。
完成后只回复 OK。
"""
        return self._exec(request, prompt, session=draft.session)
