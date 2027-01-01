"""Check the self-declared dispatch header in a GitHub pull_request event."""
import json
import os
from pathlib import Path
import re
import sys

DISPATCH_AGENTS = frozenset({"agy", "claude", "codex", "dsh", "mcode", "opencode"})
INCOMPLETE_LINE = re.compile(
    r"^[ \t]*(?:\*\*)?verification incomplete(?:\*\*)?[ \t]*$",
    re.I,
)


def _has_standalone_incomplete_marker(body: str) -> bool:
    in_fence = False
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or stripped.startswith(">"):
            continue
        if INCOMPLETE_LINE.match(line):
            return True
    return False


def validate(pr: dict, *, pending=False):
    # Only the first paragraph declares dispatch ownership. Quoted examples,
    # fenced blocks and prose mentions must not trigger false positives, while
    # known dispatched branch prefixes cannot omit the header and standalone
    # incomplete markers outside quotes/code blocks always fail validation.
    body = (pr.get("body") or "").replace("\r\n", "\n").strip()
    branch = pr["head"]["ref"]
    branch_agent = branch.split("/", 1)[0] if "/" in branch else ""
    header = body.partition("\n\n")[0]
    declared = header.startswith(("Dispatched-Agent:", "Dispatched-Task:"))
    if not declared:
        if branch_agent in DISPATCH_AGENTS:
            raise ValueError(
                "Dispatched branch must open with Dispatched-Agent/Dispatched-Task header. "
                "See CONTRIBUTING.md"
            )
        if _has_standalone_incomplete_marker(body):
            raise ValueError("Batch verification incomplete")
        return
    match = re.fullmatch(
        r"Dispatched-Agent: ([a-z][a-z0-9-]*) *\n"
        r"Dispatched-Task: ([A-Za-z0-9][A-Za-z0-9._-]*) *"
        r"(?:\n(verification incomplete|\*\*verification incomplete\*\*))?",
        header,
    )
    if not match:
        raise ValueError("Malformed dispatch header. See CONTRIBUTING.md")
    agent, task, incomplete = match.groups()
    prefix = f"{agent}/{task}"
    if branch != prefix and not branch.startswith(prefix + "/"):
        raise ValueError("Dispatch agent/task must match the head branch")
    if not pending and (incomplete or _has_standalone_incomplete_marker(body)):
        raise ValueError("Batch verification incomplete")
    return agent, task


if __name__ == "__main__":
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    validate(event["pull_request"], pending="--collect" in sys.argv)
