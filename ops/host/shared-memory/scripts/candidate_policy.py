"""Deterministic checks shared by the memory candidate producers and reviewers."""
from __future__ import annotations

import re


RULES = {
    'front_matter': r'\b(?:layout|title|description)\s*:',
    'html': r'</?[A-Za-z][^>]*>',
    'dated_fact': r'\d{4}-\d{2}-\d{2}|\b\d{1,2}:\d{2}\b|今天|昨天|昨夜|当天|今晚|当日|目标价|收在|收盘价',
    'price_or_position': r'\d+\.\d+|\d+\s*(?:股|港元|美元)|买入|卖出|加仓|减仓|仓位动作',
    'internal_metadata': r'/(?:root|tmp|home)/|[A-Z]:\\|\b(?:DONE|BLOCKED|session[_ -]?id|task[_ -]?id|run\s*`?\d+)\b|任务\s*id|模型自报|release-\d|[0-9a-f]{8}-[0-9a-f-]{27,}',
    'credentials': (
        r"(?:api[_ -]?key|access[_ -]?token|authorization|credential|password|secret)\s*[:=]"
        r"|\b(?:sk-|ghp_|gho_|xoxb-)[\w-]{12,}"
    ),
    'private_location': (
        r"im\.wechat|telegram:|openclaw-weixin:|agent:main:"
        r"|(?:file://|~/|/etc/|/var/|/opt/|/srv/)"
    ),
    'command_like': r'`clawock[ -]',
}
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{24,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\b(?:api[_-]?key|secret|token|passw(?:or)?d)\b[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9_\-/+=]{24,}", re.I),
)


def scrub(text: str) -> str:
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def reasons(text: str) -> list[str]:
    findings = [name for name, pattern in RULES.items() if re.search(pattern, text, re.I)]
    if "credentials" not in findings and scrub(text) != text:
        findings.append("credentials")
    return findings
