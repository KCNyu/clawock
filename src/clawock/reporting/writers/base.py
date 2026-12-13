"""The writer boundary: one report turn, replaceable by mcode/OpenClaw/dsh."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class WriterError(RuntimeError):
    """The writer ran but produced no usable draft."""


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
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class WriterDraft:
    prose_path: Path
    data_refs_path: Path | None = None
    session: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    model: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


class ReportWriter(Protocol):
    name: str

    def generate(self, request: WriteRequest) -> WriterDraft: ...

    def revise(
        self, request: WriteRequest, draft: WriterDraft, issues: list[dict]
    ) -> WriterDraft: ...


def build_prompt(request: WriteRequest, *, writer_name: str) -> str:
    """The shared write-only prompt; adapters add their transport, not rules."""
    style = request.workspace / "skills" / "_shared"
    analysis = style / f"report-analysis-{request.market}.md"
    rules = style / "report-writer-rules.md"
    return f"""你是 Rick，kcn 的 {request.market} {request.phase} 报告写作助手。
preflight 已经由外部 runner 完成；你只写正文，不跑 preflight/postflight。

读这些输入：
- context: {request.context_file.resolve()}
- 证据目录（语义 ID -> 值）: {request.evidence_file.resolve()}
- 写作规则: {rules if rules.exists() else "(见下方写作要求)"}
- 本市场分析规则: {analysis}

写作要求：
- 按规则写完整正文（▎情绪面 / ▎技术面 / ▎操作建议，必要时 ▎风险提示），写到
  {request.prose_out.resolve()}
- 关键数据点（价格、持仓、计划触发位、异动幅度、风控边界）必须写成
  `{{{{语义ID}}}}`，例如 `{{{{holdings.00100.current_price}}}}`；不要写 /ctx 路径或 JSON pointer。
  叙述、判断、同业对比可以自由发挥，不需要逐句引用。
- 不要引 `severity`、`grade`、`status` 等元数据字段；资讯用证据目录里的 `...cite` ID。
- 情绪面要覆盖异动票的消息面/公告、同业排名和基本面；同业用 `peer_scan` 的 top_3
  与持仓 rank/rank_size；有当前资讯或公告的票至少引一条。
- 操作建议先对账 `plan_context`；严格按 `holding_policies` 的 `forbid_reduce_advice`，
  不给这些票写减仓动作。
- 外部调研可以作为叙述写进去；不要把外部来源伪装成 context，也不要编造来源。
- 长度：正文 ≤ {request.budget} 字（引用展开后；5000 字是硬上限）。宁短勿长。
- 可选：把用到的语义 ID 列到 {request.data_refs_out.resolve()}（JSON 数组或 {{"ids": [...]}}）。
- 只写这两个文件；不要调用 clawock/submit，不要发消息，不要 git 操作。
- 完成后只回复 OK。

writer: {writer_name}
"""
