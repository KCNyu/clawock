"""The writer boundary: one report turn, replaceable by mcode/OpenClaw/dsh."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .contract import (
    ErrorClass,
    NormalizedUsage,
    WriterCapabilities,
    classify_error,
    is_sensitive_error,
    is_upstream_sentinel,
    normalize_single_shot_output,
)


class WriterError(RuntimeError):
    """The writer ran but produced no usable draft."""

    def __init__(
        self,
        message: str,
        *,
        error_class: ErrorClass | None = None,
        elapsed_s: float = 0.0,
    ):
        super().__init__(message)
        self.error_class = (
            error_class if error_class is not None else classify_error(message)
        )
        self.elapsed_s = float(elapsed_s or 0.0)


@dataclass
class WriteRequest:
    workspace: Path
    context_file: Path
    evidence_file: Path
    prose_out: Path
    data_refs_out: Path
    market: str
    phase: str
    job: str
    budget: int = 3800
    timeout: int = 1740
    model: str = ""
    effort: str = ""
    session: str = ""
    #: The rendered brief (`reporting.brief`). When set, the prompt carries the
    #: facts inline and the writer no longer mines context.json / evidence.json.
    brief: Path | None = None
    #: Ask for the prose as the final message instead of a file write. Adapters
    #: that can run without tools (mcode lightweight mode) use this.
    single_shot: bool = False
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class WriterDraft:
    prose_path: Path
    data_refs_path: Path | None = None
    session: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    model: str = ""
    elapsed_s: float = 0.0
    raw: dict[str, Any] = field(default_factory=dict)
    normalized_usage: NormalizedUsage | None = None
    capabilities: WriterCapabilities | None = None


class ReportWriter(Protocol):
    name: str
    capabilities: WriterCapabilities

    def generate(self, request: WriteRequest) -> WriterDraft: ...

    def revise(
        self, request: WriteRequest, draft: WriterDraft, issues: list[dict]
    ) -> WriterDraft: ...


def build_prompt(request: WriteRequest, *, writer_name: str) -> str:
    """The shared write-only prompt; adapters add their transport, not rules."""
    style = request.workspace / "skills" / "_shared"
    analysis = style / f"report-analysis-{request.market}.md"
    rules = style / "report-writer-rules.md"
    rules_text = _read(rules)
    analysis_text = _read(analysis)
    brief_text = _read(request.brief) if request.brief else ""

    if request.single_shot:
        transport = (
            "- 把完整正文作为最后一条消息原文返回，不要调用任何工具。\n"
            "- 段标题直接以 `▎情绪面` / `▎技术面` / `▎操作建议` / `▎风险提示` 顶格开头，不要加 `#` / `##` 标题前缀。\n"
            "- 可选：在正文后另起一行写 REFS: <用到的纯语义 ID，逗号分隔，不要套 {{}}>。\n"
        )
    else:
        transport = (
            f"- 把完整正文写到 {request.prose_out.resolve()}\n"
            f"- 可选：把用到的语义 ID 列到 {request.data_refs_out.resolve()}"
            '（JSON 数组或 {"ids": [...]}）。\n'
            "- 段标题直接以 `▎情绪面` / `▎技术面` / `▎操作建议` / `▎风险提示` 顶格开头，不要加 `#` / `##` 标题前缀。\n"
            "- 只写这两个文件；不要调用 clawock/submit，不要发消息，不要 git 操作。\n"
            "- 完成后只回复 OK。\n"
        )

    if brief_text:
        materials = (
            "## 本代写作包（数值与令牌一一对应）\n"
            "下面每一行给出的事实都带一个 `{{令牌}}`。正文的关键数据点必须逐字抄这个令牌，"
            "不要手抄数值；英文键名只用于判断，正文不要出现。\n"
            "`...cite` 与 `research.*` 令牌会原位展开为完整《标题》（出处，时间），"
            "**令牌前不要重复手写标题和出处**；`...ack` 令牌会原位展开为空串，直接放在句末、**不要套空括号 `（）`**。\n\n"
            f"{brief_text}"
        )
    else:
        materials = (
            "读这些输入：\n"
            f"- context: {request.context_file.resolve()}\n"
            f"- 证据目录（语义 ID -> 值）: {request.evidence_file.resolve()}\n"
        )

    rules_block = f"## 写作规则（{rules.name}）\n{rules_text}\n" if rules_text else ""
    analysis_block = (
        f"## 本市场分析规则（{analysis.name}）\n{analysis_text}\n"
        if analysis_text
        else ""
    )
    narrative = (
        str(request.options.get("authoring_mode") or "strict") == "narrative"
    )
    if narrative:
        requirements = f"""写作要求（narrative 模式）：
- 卡片表格里的数字由代码生成，是权威；正文可以自由叙述、自由引用外部来源，
  不必逐句使用令牌。需要直接引用本代数据时建议用写作包里的令牌，但不强制。
- 写作包若包含高信号外部研究事实（券商评级、产品定价、半日沽空、拆息等），请优先使用对应 `{{{{research.*}}}}` 令牌直接引用，不要无出处转述。
- 仍必须：▎情绪面 / ▎技术面 / ▎操作建议（需要时加 ▎风险提示）、篇幅上限、
  禁减仓名单；正文不要出现程序字段名、枚举或决策 ID。
- 外部调研与新闻写清出处即可；不要把外部来源伪装成本代数据。
- 长度：正文 ≤ {request.budget} 字（引用展开后；5000 字是硬上限）。宁短勿长。
"""
        return f"""你是 Rick，kcn 的 {request.market} {request.phase} 报告写作助手。
preflight 已经由外部 runner 完成；你只写正文，不跑 preflight/postflight。

{rules_block}{analysis_block}{materials}

{requirements}{transport}
writer: {writer_name}
"""
    return f"""你是 Rick，kcn 的 {request.market} {request.phase} 报告写作助手。
preflight 已经由外部 runner 完成；你只写正文，不跑 preflight/postflight。

{rules_block}{analysis_block}{materials}

写作要求：
- 按上面的规则写完整正文（▎情绪面 / ▎技术面 / ▎操作建议，必要时 ▎风险提示）。
- 硬性引用清单里列出的每一类至少出现一条对应令牌；异动票、逐票资讯、板块全景、
  技术面、操作建议、风险提示各自的最低要求以清单为准。
- 关键数据点（价格、持仓、计划触发位、异动幅度、风控边界、排名）必须写
  `{{{{语义ID}}}}`，令牌逐字照抄写作包；不要写 /ctx 路径、JSON pointer 或英文键名。
  叙述、判断、同业对比可以自由发挥，不需要逐句引用。
- 不要引 `severity`、`grade`、`status` 等元数据字段；资讯用写作包里的 `...cite` ID，令牌前不重复手写标题。
- 外部研究事实整条用 `{{{{research.*}}}}` 令牌引用：优先引用异动票对应的券商/产品/业绩催化与流动性事实，
  不要复述记录里的数字（中文数字也不行），也不要无出处转述；令牌前后不要再写同一个数。
- 严格按写作包里的禁减仓名单，不给这些票写减仓、砍仓或止损动作。
- 外部调研可以作为叙述写进去；不要把外部来源伪装成本代数据，也不要编造来源。
- 长度：正文 ≤ {request.budget} 字（引用展开后；5000 字是硬上限）。宁短勿长。
{transport}
writer: {writer_name}
"""


def build_revise_prompt(
    request: WriteRequest, draft: WriterDraft, issues: list[dict]
) -> str:
    """Shared single-shot revision prompt; inlines draft & brief without tools."""
    issues_text = json.dumps(issues, ensure_ascii=False, indent=1)[:8000]
    if request.single_shot:
        return f"""这是 postflight 退回后的定向修订，不是重写。

## 当前草稿（全文）
{_read(draft.prose_path)}

## 本代写作包（令牌只能从这里取）
{_read(request.brief) if request.brief else ""}

## postflight issues（只处理 severity=error；advisory 可顺手改）
{issues_text}

只修被点名的 error（补引用/改字段/改措辞），把完整修订稿作为最后一条消息原文返回。
关键数据点仍用 {{{{语义ID}}}}，逐字照抄写作包；段标题直接用 `▎情绪面` 等开头，不要加 `##`；不要写 /ctx 路径，不要调用任何工具，不要发消息。
完成后只回复修订后的完整正文。
"""
    if request.brief:
        return f"""这是 postflight 退回后的定向修订，不是重写。

草稿：{draft.prose_path.resolve()}
写作包：{request.brief.resolve()}

postflight issues（只处理 severity=error；advisory 可顺手改，不要重写全文）：
{issues_text}

只修被点名的 error（补语义占位符/改字段/改措辞），把完整修订稿写回同一路径。
关键数据点仍用 {{{{语义ID}}}}；不要写 /ctx 路径，不要调用 clawock，不要发消息。
完成后只回复 OK。
"""
    return f"""这是 postflight 退回后的定向修订，不是重写。

草稿：{draft.prose_path.resolve()}
context：{request.context_file.resolve()}
证据目录：{request.evidence_file.resolve()}

postflight issues（只处理 severity=error；advisory 可顺手改，不要重写全文）：
{issues_text}

只修被点名的 error（补语义占位符/改字段/改措辞），把完整修订稿写回同一路径。
关键数据点仍用 {{{{语义ID}}}}；不要写 /ctx 路径，不要调用 clawock，不要发消息。
完成后只回复 OK。
"""


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


__all__ = [
    "ErrorClass",
    "NormalizedUsage",
    "ReportWriter",
    "WriteRequest",
    "WriterCapabilities",
    "WriterDraft",
    "WriterError",
    "build_prompt",
    "build_revise_prompt",
    "classify_error",
    "is_sensitive_error",
    "is_upstream_sentinel",
    "normalize_single_shot_output",
]
