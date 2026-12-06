import json
import os
from pathlib import Path
import stat
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def test_sampler_keeps_only_private_provenance_and_public_fingerprints(tmp_path):
    sessions = tmp_path / ".openclaw/agents/main/sessions"
    sessions.mkdir(parents=True)
    path = sessions / "session.trajectory.jsonl"
    session_key = "agent:main:private"
    trace_id = "trace-same-after-retry"
    payload = "unscrubbable private message"

    def event(kind, seq, **data):
        return json.dumps({
            "traceSchema": "openclaw-trajectory", "schemaVersion": 1,
            "sessionKey": session_key, "traceId": trace_id,
            "type": kind, "seq": seq, "data": data,
        })

    path.write_text("\n".join([
        event("prompt.submitted", 1, prompt=payload),
        event("model.completed", 2, usage={"output": 2}, assistantTexts=[]),
        event("session.ended", 3, status="error"),
        "incomplete line",
        event("prompt.submitted", 1, prompt=payload),
        event("session.ended", 3, status="success"),
    ]))
    subprocess.run([sys.executable, str(ROOT / "evals/sample_trajectory.py"), "--limit", "1"],
                   env={**os.environ, "HOME": str(tmp_path)}, check=True, capture_output=True)
    (receipt,) = (tmp_path / ".local/state/clawock/trajectory-regression").glob("*.json")
    assert stat.S_IMODE(receipt.stat().st_mode) == 0o600
    raw = receipt.read_text()
    assert payload not in raw
    (candidate,) = json.loads(raw)["candidates"]
    assert candidate["observed"] == "usage_without_visible_reply"
    assert candidate["failure"] == {"traceId": trace_id, "sessionKey": session_key, "seq": 3, "line": 3}
    public = candidate["registry"]["provenance"]
    assert public["failure"]["seq"] == public["recovery"]["seq"] == 3
    assert public["recovery"]["line"] == 6
    assert trace_id not in json.dumps(public) and session_key not in json.dumps(public)
