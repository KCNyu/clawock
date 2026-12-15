"""MiniMax Code (`mcode`) writer adapter: one headless exec turn."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time

from .base import WriteRequest, WriterDraft, WriterError, build_prompt

#: Replaces mcode's 25 KiB coding-agent identity prompt for writer runs. The
#: transport, environment and tool guidance mcode appends stay; the agent
#: persona does not: a report writer needs the brief and the rules, not a tour
#: of a coding harness.
WRITER_PERSONA = """你是 Rick 的报告写作引擎，只负责把给定写作包写成一份中文报告正文。
- 输入已由确定性程序准备好：不要重新计算、不要另查行情、不要调用无关工具。
- 正文里的关键数字只能来自写作包给出的 {{令牌}}，逐字照抄；不要手写数值或英文键名。
- 遵守写作包的结构与禁写项；不要引 severity/grade/status 元数据。
- 只交付正文；不要解释过程，不要调用 clawock，不要发消息，不要 git 操作。
"""

_REFS_LINE = re.compile(r"(?m)^\s*REFS\s*[:：]\s*(.+)$")
_SENSITIVE_ERROR = re.compile(r"new_sensitive|\(1026\)", re.IGNORECASE)


def is_sensitive_input_error(error: str) -> bool:
    """True when upstream rejected the prompt with MiniMax input safety 1026."""
    return bool(_SENSITIVE_ERROR.search(str(error or "")))


def _split_output(text: str) -> tuple[str, list[str]]:
    """Prose plus the optional `REFS:` trailer a single-shot turn returns."""
    text = (text or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith("```"):
            text = "\n".join(lines[1:-1]).strip()
    refs: list[str] = []
    match = _REFS_LINE.search(text)
    if match:
        refs = [
            item.strip()
            for item in re.split(r"[,\s]+", match.group(1))
            if item.strip()
        ]
        text = (text[: match.start()] + text[match.end():]).strip()
    return text, refs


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
            str(request.options.get("max_steps") or 24),
            "--prompt-mode",
            str(request.options.get("prompt_mode") or "work"),
        ]
        # The writer needs read/write, not the programmatic-tool-calling wrapper:
        # its 25 KiB description is paid on every call of the run.
        if not request.options.get("ptc"):
            cmd += ["--no-ptc"]
        if request.single_shot and request.options.get("lightweight", True):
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
        elapsed = round(time.monotonic() - started, 2)
        result = _json_tail(done.stdout or "")
        if done.returncode != 0 or result.get("status") != "succeeded":
            detail = (result.get("error") or {}).get("message") or (
                done.stderr or ""
            ).strip()[-500:]
            raise WriterError(
                f"mcode failed (exit {done.returncode}): {detail or 'no detail'}"
            )
        if request.single_shot:
            prose, refs = _split_output(str(result.get("output") or ""))
            if not prose:
                raise WriterError(
                    "mcode succeeded but returned no prose text"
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
            elapsed_s=elapsed,
            raw=result,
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
关键数据点仍用 {{{{语义ID}}}}，逐字照抄写作包；不要写 /ctx 路径，不要调用工具，不要发消息。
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


def _read_text(path) -> str:
    if not path:
        return ""
    try:
        return str(path.read_text(encoding="utf-8"))
    except OSError:
        return ""
