"""MiniMax Code researcher: one bounded agent pass over web search.

The call is deliberately small: a background brief (not the 40 KiB context), a
JSON contract with at most `max_records` rows, `--max-steps`, `--effort low`
and no programmatic tool calling. Anything it cannot attribute is dropped by
`research_records.normalise`; the runner degrades to no research on failure.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time

from clawock import research_records

from .base import ResearchError, ResearchRequest, ResearchResult

_JSON_ARRAY = re.compile(r"\[.*\]", re.S)


def _json_tail(text: str) -> dict:
    for line in reversed((text or "").strip().splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return {}


def _payload(text: str) -> list:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-z]*\s*|\s*```$", "", text, flags=re.S)
    match = _JSON_ARRAY.search(text)
    if not match:
        raise ValueError("research output has no JSON array")
    value = json.loads(match.group(0))
    if not isinstance(value, list):
        raise ValueError("research output is not a list")
    return value


def _prompt(request: ResearchRequest) -> str:
    focus = "、".join(request.focus) if request.focus else "写作包里点名的异动票"
    macro_items = (
        "美债收益率/美元指数、联邦基金利率与宏观数据（CPI/PCE/就业）、板块与海外同业映射。"
        if request.market == "us"
        else "南向资金、HIBOR/港元汇率、隔夜美股/海外同业映射。"
    )
    return f"""你是 Rick 的独立研究员。背景（数据由代码固定，不要重算）：
{request.brief}

用 web_search / web_fetch 只查三件事，**只输出 JSON 数组**，最多 {request.max_records} 条，不要解释：
1. {focus} 今天异动的原因（公告/新闻/大行观点），逐条给来源。
2. 影响本档判断的外部事实：{macro_items}
3. 每条：{{"key":"英文 id","title":"原始标题","publisher":"出处","published_at":"YYYY-MM-DD HH:MM（须与来源页一致，找不到时刻才写 YYYY-MM-DD，禁止把旧文写成今天日期）","url":"原文链接"}}；
   title 保留原文数字，不要自己总结或换算；**严禁收录非当日旧文、缺日期依据的旧闻，或涨跌方向/幅度与上面写作包实测行情明显冲突的异动解读（含无百分比的定性标题）**。
只读；不要写文件；不要调用 clawock。"""


class McodeResearcher:
    name = "mcode"

    def _binary(self, request: ResearchRequest) -> str:
        path = (
            request.options.get("mcode")
            or os.environ.get("CLAWOCK_MCODE")
            or shutil.which("mcode")
        )
        if not path:
            raise ResearchError("mcode is not installed; pass --mcode or CLAWOCK_MCODE")
        return str(path)

    def run(self, request: ResearchRequest) -> ResearchResult:
        cmd = [
            self._binary(request),
            "exec",
            "--cwd",
            str(request.workspace),
            "--permission",
            "full",
            "--output-format",
            "json",
            "--timeout",
            f"{request.timeout}s",
            "--max-steps",
            str(request.max_steps),
            "--no-ptc",
            "--prompt-mode",
            "work",
        ]
        if request.effort:
            cmd += ["--effort", request.effort]
        if request.model:
            cmd += ["--model", request.model]
        cmd += ["--input", "-"]
        started = time.monotonic()
        try:
            done = subprocess.run(
                cmd,
                input=_prompt(request),
                text=True,
                capture_output=True,
                timeout=request.timeout + 60,
            )
        except subprocess.TimeoutExpired:
            return ResearchResult(
                elapsed_s=round(time.monotonic() - started, 2),
                error=f"research timed out after {request.timeout}s",
            )
        elapsed = round(time.monotonic() - started, 2)
        receipt = _json_tail(done.stdout or "")
        if done.returncode != 0 or receipt.get("status") != "succeeded":
            detail = (receipt.get("error") or {}).get("message") or (
                done.stderr or ""
            ).strip()[-300:]
            return ResearchResult(
                elapsed_s=elapsed,
                usage=receipt.get("usage") or {},
                session=str(receipt.get("sessionId") or ""),
                error=f"mcode research failed (exit {done.returncode}): {detail or 'no detail'}",
                raw=receipt,
            )
        try:
            rows = _payload(str(receipt.get("output") or ""))[: request.max_records]
            records = research_records.normalise(rows)
        except (ValueError, research_records.ResearchError) as exc:
            return ResearchResult(
                elapsed_s=elapsed,
                usage=receipt.get("usage") or {},
                session=str(receipt.get("sessionId") or ""),
                error=f"research output unusable: {exc}",
                raw=receipt,
            )
        return ResearchResult(
            records=records,
            usage=receipt.get("usage") or {},
            elapsed_s=elapsed,
            session=str(receipt.get("sessionId") or ""),
            raw=receipt,
        )
