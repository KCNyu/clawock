"""Local report transport. Only a proven pre-dispatch failure permits CLI fallback."""
import json
import os
import subprocess
from pathlib import Path

from .openclaw import runtime_env, runtime_state_paths


def send_local(params, timeout):
    """Return (CLI-compatible outcome, fallback reason). Never replay a lost reply."""
    home = runtime_state_paths().home
    request = {"home": str(home), "config": os.getenv("OPENCLAW_CONFIG_PATH")
               or str(home / "openclaw.json"), "params": params}
    try:
        proc = subprocess.run(
            ["node", str(Path(__file__).with_suffix(".mjs"))],
            input=json.dumps(request).encode(), capture_output=True,
            timeout=timeout, env=runtime_env(),
        )
        output = proc.stdout
    # TimeoutExpired propagates to the provider as unknown. A parent-side
    # kill can race the pipe read, so only the child can certify fallback.
    except OSError:
        return None, "launcher"

    submitted = output.startswith(b"submitted\n")
    try:
        reply = json.loads(output.removeprefix(b"submitted\n"))
    except ValueError:
        reply = {}
    if not submitted:
        return None, reply.get("fallback") or reply.get("error") or "startup"
    receipt = json.dumps({"messageId": reply.get("messageId")})
    if reply.get("ok") is True:
        return (0, receipt), None
    if reply.get("ok") is False:
        reason = reply.get("reason") or reply.get("code") or "gateway send failed"
        if reply.get("messageId"):
            return (1, f"{reason} {receipt}"), None
        # Protocol validation runs before channel dispatch. Other refusals
        # belong to the existing provider retry policy.
        if reply.get("code") == "INVALID_REQUEST" and reason.startswith(
                ("invalid send params:", "unknown method: send", "missing scope:")):
            return None, "incompatible_send"
        return (1, reason), None
    # Same ambiguity as losing the CLI after handing over the body.
    raise subprocess.TimeoutExpired("gateway send", timeout)
