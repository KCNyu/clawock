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

#: Byte-stable static system prompt for `mcode exec` researcher runs.
#: Replaces mcode's dynamic 25 KiB coding-agent identity prompt so MiniMax's
#: KV prefix cache hits (~98%) across steps and consecutive research calls.
RESEARCHER_SYSTEM_PROMPT = """你是 Rick 的独立财经研究员，只负责用 web_search / web_fetch 检索当日异动催化与宏观流动性事实，最终只输出纯 JSON 数组。
- 严格只读：不要写文件、不要执行 shell、不要调用 clawock。
- 每条记录格式固定：{"key":"英文id","title":"原始标题","publisher":"出处","published_at":"YYYY-MM-DD HH:MM（须与来源页一致，找不到时刻才写 YYYY-MM-DD，禁止把旧文写成今天日期）","url":"原文链接","readings":[]}。
- readings 必填。引用本场指数或持仓涨跌幅时逐项给出 {"field":"index_direction/hsi_pct","session":"YYYY-MM-DD","value_pct":-0.21}，持仓路径为 holdings/代码/today_change_pct。仅引述无本场行情的标题填 []，不可核对的本场行情不要采用。
- title 保留原文数字，不要自己总结或换算；严禁收录非当日旧文、缺日期依据的旧闻，或涨跌方向/幅度与实测行情明显冲突的解读（含无百分比定性标题）。
- 摘要里列出的「已有资讯」不要重复收录；优先补全当日新公告/券商评级/公司催化与宏观流动性读数。
- 尽量在 1–2 轮内合并并行搜索，拿到足够高信号记录后立即输出最终 JSON 数组，不要解释过程。
"""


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
    """Static instructions first (prefix-cache-friendly), dynamic digest last."""
    focus = "、".join(request.focus) if request.focus else "摘要里点名的异动票"
    macro_items = (
        "美债收益率/美元指数、联邦基金利率与宏观数据（CPI/PCE/就业）、板块与海外同业映射。"
        if request.market == "us"
        else "南向资金、HIBOR/港元汇率、隔夜美股/海外同业映射。"
    )
    return (
        "用 web_search / web_fetch 检索以下两类高信号事实，**只输出 JSON 数组**，不要解释：\n"
        f"1. 重点异动标的（{focus}）今天的异动原因（当日公告/新闻/大行评级），排除下方「已有资讯」重复条目。\n"
        f"2. 影响本档判断的外部宏观/流动性事实：{macro_items}\n"
        f"3. 最多输出 {request.max_records} 条，按信号价值排序；严格核对 published_at 与来源页一致。\n\n"
        f"总预算 {request.max_steps} 步，最后一步只交 JSON。首轮并行查异动与宏观，"
        "可选线索与搜索共用预算，同一新闻不反复换网址抓取。无需凑满条数，无法核实就舍弃，必要时返回 []。\n"
        f"## 本档摘要（数据由代码固定，不要重算）\n{request.brief}"
    )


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
        persona_path = request.context_file.parent / "mcode-researcher-persona.md"
        persona_path.parent.mkdir(parents=True, exist_ok=True)
        persona_path.write_text(RESEARCHER_SYSTEM_PROMPT, encoding="utf-8")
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
            "--system-prompt-file",
            str(persona_path),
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
