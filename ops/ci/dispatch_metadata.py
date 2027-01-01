"""Check the self-declared dispatch header in a GitHub pull_request event."""
import json
import os
from pathlib import Path
import re


def validate(pr: dict) -> None:
    # Only the first paragraph is reserved. Quoted examples, logs and later
    # discussion of the marker must not opt a contributor into this contract.
    body = (pr.get("body") or "").replace("\r\n", "\n").strip()
    header = body.partition("\n\n")[0]
    if not header.startswith(("Dispatched-Agent:", "Dispatched-Task:")):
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
    branch = pr["head"]["ref"]
    if branch != prefix and not branch.startswith(prefix + "/"):
        raise ValueError("Dispatch agent/task must match the head branch")
    if incomplete:
        raise ValueError("Batch verification incomplete")


if __name__ == "__main__":
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    validate(event["pull_request"])
