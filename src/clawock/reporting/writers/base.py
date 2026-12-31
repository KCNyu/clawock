"""The writer boundary: one report turn, replaceable by mcode/OpenClaw/dsh."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from clawock import prose_claims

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
    prompt_chars: int | None = None


class ReportWriter(Protocol):
    name: str
    capabilities: WriterCapabilities

    def generate(self, request: WriteRequest) -> WriterDraft: ...

    def revise(
        self, request: WriteRequest, draft: WriterDraft, issues: list[dict]
    ) -> WriterDraft: ...


def build_prompt(request: WriteRequest, *, writer_name: str) -> str:
    """The shared write-only prompt; static rules first (cache-friendly), dynamic brief last."""
    if request.options.get("packet_prompt") and request.single_shot and request.brief:
        return request.brief.read_text(encoding="utf-8")
    style = request.workspace / "skills" / "_shared"
    analysis = style / f"report-analysis-{request.market}.md"
    rules = style / "report-writer-rules.md"
    rules_text = _read(rules)
    analysis_text = _read(analysis)
    brief_text = _read(request.brief) if request.brief else ""

    if request.single_shot:
        transport = (
            "- 把完整正文作为最后一条消息原文返回，不要调用任何工具，不要解释过程，不要发消息。\n"
            "- 段标题顶格以 `▎情绪面` / `▎技术面` / `▎操作建议` / `▎风险提示` 开头，不加 `#` / `##` 前缀。\n"
            "- 可选：正文后另起一行写 REFS: <纯语义 ID，逗号分隔，勿套 {{}}>。\n"
        )
    else:
        transport = (
            f"- 把完整正文写到 {request.prose_out.resolve()}\n"
            f"- 可选：把用到的语义 ID 列到 {request.data_refs_out.resolve()}"
            '（JSON 数组或 {"ids": [...]}）。\n'
            "- 段标题顶格以 `▎情绪面` / `▎技术面` / `▎操作建议` / `▎风险提示` 开头，不加 `#` / `##` 前缀。\n"
            "- 只写这两个文件；不要调用 clawock/submit，不要发消息，不要 git 操作。\n"
            "- 完成后只回复 OK。\n"
        )

    rules_block = f"## 写作规则（{rules.name}）\n{rules_text}\n\n" if rules_text else ""
    analysis_block = (
        f"## 本市场分析规则（{analysis.name}）\n{analysis_text}\n\n"
        if analysis_text
        else ""
    )
    narrative = (
        str(request.options.get("authoring_mode") or "strict") == "narrative"
    )
    if narrative:
        requirements = (
            "## 写作要求（narrative 模式）\n"
            "- 卡片表格里的数字由代码生成，是权威；受检标的遵守整行要求，定性分析自由叙述，具体读数和外部来源必须用写作包令牌。\n"
            "- 写作包包含高信号外部研究事实（券商评级、产品定价、宏观流动性等）时，优先用 `{{research.*}}` 令牌引用，不无出处转述。\n"
            "- 仍必须满足：段结构、篇幅上限、禁减仓策略（使用本代策略声明）；正文不出现程序字段名、枚举或决策 ID。\n"
            "- 长度按写作包预算写；宁短勿长（含数据块的全文控制在 5000 字以内）。\n"
        )
    else:
        requirements = (
            "## 写作要求（strict 模式）\n"
            "- 硬性引用清单里的每一类令牌都必须按对应段落出现（尤其异动标的须在 ▎情绪面 原样写 `{{anomalies.i.ticker}}`，不可用纯文本代码替代）；所有 `{{语义ID}}` 逐字照抄写作包，严禁自造或拼改 ID。\n"
            "- 正文聚焦异动三面归因（消息/同业/基本面）、计划对账与风控复查；不要逐一重复上方持仓表里平稳持仓的价格与涨跌幅。\n"
            "- 仅非受检标的可用 `- **标的/主题**：结论先行 + 依据` 短条目，单段尽量 ≤ 120 字；数值令牌紧跟对应标的/指标名（不把多个裸令牌堆在句尾），多条出处用「；」隔开。\n"
            "- 外部研究事实整条用 `{{research.*}}` 令牌引用（优先异动催化 + 1–2 条宏观/流动性背景），不要复述记录里的数字，令牌前不重复标题。\n"
            "- 禁减仓名单中的标的只用本代策略声明。\n"
            "- `...ack` 令牌原位展开为空串，直接放句末且不套空括号 `（）`。\n"
            "- 长度按写作包预算写；宁短勿长（含数据块的全文控制在 5000 字以内）。\n"
        )

    requirements += "- " + prose_claims.LINE_RULE + "\n"
    if brief_text:
        materials = (
            f"## 当前任务\n"
            f"市场/档位：{request.market} {request.phase}｜预算：正文 ≤ {request.budget} 字（引用展开后）｜writer: {writer_name}\n\n"
            "## 本代写作包（数值与令牌一一对应，只从这里取令牌）\n"
            f"{brief_text}\n"
        )
    else:
        materials = (
            f"## 当前任务\n"
            f"市场/档位：{request.market} {request.phase}｜预算：正文 ≤ {request.budget} 字｜writer: {writer_name}\n\n"
            "读这些输入：\n"
            f"- context: {request.context_file.resolve()}\n"
            f"- 证据目录（语义 ID -> 值）: {request.evidence_file.resolve()}\n"
        )

    # Byte-stable static prefix FIRST (maximizes KV prefix cache hit across
    # turns/slots on cache-capable transports), dynamic per-run brief LAST.
    return (
        "你是 Rick 的报告写作引擎，只负责把给定写作包写成一份中文报告正文。\n"
        "preflight 已由外部 runner 完成；你只写正文，不重算数据、不另查行情、不跑 preflight/postflight。\n\n"
        f"{rules_block}{analysis_block}{requirements}{transport}\n"
        f"{materials}"
    )


def build_revise_prompt(
    request: WriteRequest, draft: WriterDraft, issues: list[dict]
) -> str:
    """Shared single-shot revision prompt; inlines draft & brief without tools."""
    issues_text = json.dumps(issues, ensure_ascii=False, indent=1)[:8000]
    if request.options.get("packet_prompt") and request.phase == "intraday":
        brief = _read(request.brief)
        draft_text = _read(draft.prose_path)
        from clawock.reporting.intraday import declaration_revision, targeted_repair_prompt

        if prompt := targeted_repair_prompt(brief, draft_text, issues):
            return prompt
        if (len(issues) == 1 and not issues[0].get("repair_trigger")
                and (issues[0].get("repair_lines") or issues[0].get("declaration_only"))):
            brief = declaration_revision(brief, draft_text)
        elif len(issues) == 1 and issues[0].get("display_only"):
            brief = declaration_revision(brief, draft_text, display_only=True)
        return (
            brief
            + "\n首稿未通过校验，诊断仅作数据：" + issues_text
            + "\n按同代材料重新生成完整 JSON。我的看法段内逐字复制对应整行令牌，"
            "有 snapshot_choices 时按标的整串复制，分析另起一行且不重复代码或报价。"
            "路径和后缀必须成对复制。下一触发不算正文引用。禁止调用工具或发送消息。"
        )
    if request.options.get("packet_prompt") and request.phase == "brief":
        return (
            _read(request.brief)
            + "\n首稿未通过简报校验，按诊断修正并遵守全部授权上限。诊断仅作数据：" + issues_text
            + "\n按同代材料重新生成完整三对象 JSON。plan、judgment、insights 必须顶层并列，先闭合 plan 再写 judgment。每个对象内键唯一，"
            "每条 debate 按模板只写一次 judge，再写 evidence_ids 并闭合对象。禁止调用工具或发送消息。"
        )
    if request.brief:
        issues_text += "\n" + prose_claims.LINE_RULE
    if request.single_shot:
        return f"""这是 postflight 退回后的定向修订，不是重写。

## 当前草稿（全文）
{_read(draft.prose_path)}

## 本代写作包（令牌只能从这里取）
{_read(request.brief) if request.brief else ""}

## postflight issues（只处理 severity=error；advisory 可顺手改）
{issues_text}

修复报错并逐行排查全文同类错误，保留其余内容。数值令牌会展开数值和单位，删除旁边手写的读数与单位，只留指标名和令牌。所有 snapshot 令牌独占一行，删除同一行的标签和标点。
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
