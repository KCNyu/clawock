"""MiniMax Code (`mcode`) writer adapter: one headless exec turn."""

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


class McodeWriter:
    name = "mcode"

    def _binary(self, request: WriteRequest) -> str:
        path = (
            request.options.get("mcode")
            or os.environ.get("CLAWOCK_MCODE")
            or shutil.which("mcode")
        )
        if not path:
            raise WriterError("mcode is not installed; pass --mcode or CLAWOCK_MCODE")
        return str(path)

    def _exec(
        self, request: WriteRequest, prompt: str, session: str = ""
    ) -> WriterDraft:
        prompt_path = request.prose_out.parent / "writer-prompt.txt"
        prompt_path.parent.mkdir(parents=True, exist_ok=True)
        prompt_path.write_text(prompt, encoding="utf-8")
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
            f"{request.timeout}s",
            "--max-steps",
            str(request.options.get("max_steps") or 80),
            "--prompt-mode",
            str(request.options.get("prompt_mode") or "work"),
        ]
        if request.model:
            cmd += ["--model", request.model]
        if request.effort:
            cmd += ["--effort", request.effort]
        if session:
            cmd += ["--session", session]
        cmd += ["--input", "-"]
        try:
            done = subprocess.run(
                cmd,
                input=prompt,
                text=True,
                capture_output=True,
                timeout=request.timeout + 180,
                env={**os.environ},
            )
        except subprocess.TimeoutExpired:
            raise WriterError(f"mcode timed out after {request.timeout}s") from None
        result = _json_tail(done.stdout or "")
        if done.returncode != 0 or result.get("status") != "succeeded":
            detail = (result.get("error") or {}).get("message") or (
                done.stderr or ""
            ).strip()[-500:]
            raise WriterError(
                f"mcode failed (exit {done.returncode}): {detail or 'no detail'}"
            )
        if not request.prose_out.exists():
            text = str(result.get("output") or "").strip()
            if not text:
                raise WriterError(
                    "mcode succeeded but wrote no prose and returned no text"
                )
            request.prose_out.write_text(text + "\n", encoding="utf-8")
        return WriterDraft(
            prose_path=request.prose_out,
            data_refs_path=request.data_refs_out
            if request.data_refs_out.exists()
            else None,
            session=str(result.get("sessionId") or session),
            usage=result.get("usage") or {},
            model=str(result.get("model") or request.model),
            raw=result,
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
        # Keep the write turn's session so the draft/context and prefix cache stay warm.
        return self._exec(request, prompt, session=draft.session)
