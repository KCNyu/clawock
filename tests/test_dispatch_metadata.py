import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
HEADER = "Dispatched-Agent: codex\nDispatched-Task: task-1"


@pytest.mark.parametrize("body,branch,ok", [
    (HEADER, "codex/task-1", True),
    (HEADER.replace("\n", "  \r\n"), "codex/task-1/part", True),
    (HEADER, "claude/task-1", False),
    (HEADER, "codex/task-10", False),
    (HEADER.splitlines()[0], "codex/task-1", False),
    (HEADER + "\nDispatched-Task: task-2", "codex/task-1", False),
    (HEADER + "\nverification incomplete", "codex/task-1", False),
    (HEADER + "\n**verification incomplete**", "codex/task-1", False),
    (HEADER + "\n\nExample: verification incomplete", "codex/task-1", True),
    (HEADER + "\n\nverification incomplete", "codex/task-1", False),
    (HEADER + "\n\n**verification incomplete**", "codex/task-1", False),
    (HEADER + "\n\n> verification incomplete\n\n```text\nverification incomplete\n```", "codex/task-1", True),
    ("verification incomplete\n\n## Summary", "codex/patrol-shallow-review", False),
    ("## Summary\n\n" + HEADER, "codex/task-1", False),
    ("No header here", "codex/task-1", False),
    ("Summary\n\nverification incomplete", "feature/batch", False),
    ("Example\n\n" + HEADER, "docs/example", True),
    ("> Dispatched-Agent: codex", "docs/example", True),
    (None, "main", True),
])
def test_edited_dispatch_event(tmp_path, body, branch, ok):
    path = tmp_path / "event.json"
    path.write_text(json.dumps({"action": "edited", "pull_request": {
        "body": body, "head": {"ref": branch}}}))
    result = subprocess.run([sys.executable, ROOT / "ops/ci/dispatch_metadata.py"],
                            env={"GITHUB_EVENT_PATH": str(path)}, capture_output=True)
    assert (result.returncode == 0) is ok, result.stderr


def test_metadata_gate_is_required_on_edits():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "edited" in workflow.split("  pull_request:\n")[1].splitlines()[0]
    assert "python3 ops/ci/dispatch_metadata.py" in workflow.split("  scope:\n")[1].split("  lint:\n")[0]
    assert 'test "$SCOPE" = success' in workflow
