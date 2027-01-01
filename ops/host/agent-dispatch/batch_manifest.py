"""Host settlement and read-only CI verification of dispatched changes."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

REPO = "KCNyu/clawock"
PIN = "7f9e8d28fee6a01bddfbb041428fb5c1631b0030f43818ca60a2e1d13938535d"
HOME = Path.home() / ".config/dispatch-issuer"
TTL = 86400


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def variable(task):
    return "DISPATCH_" + digest(task.encode()).upper()


def api(path):
    return json.loads(subprocess.check_output(
        ["gh", "api", f"repos/{REPO}/{path}"], timeout=20))


def envelope(payload, key):
    public = subprocess.check_output(
        ["openssl", "pkey", "-in", key, "-pubout", "-outform", "DER"])
    require(digest(public) == PIN, "wrong issuer key")
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "message"
        data.write_bytes(encode(payload))
        sig = subprocess.check_output(
            ["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", key, "-in", data])
    return encode([payload, public.hex(), sig.hex()]).decode()


def authenticate(raw):
    require(raw, "missing signed batch manifest, settle the batch and trigger fresh CI")
    payload, public, signature = json.loads(raw)
    public = bytes.fromhex(public)
    require(digest(public) == PIN, "untrusted dispatch issuer")
    with tempfile.TemporaryDirectory() as tmp:
        key, sig, data = (Path(tmp) / name for name in ("key", "sig", "message"))
        key.write_bytes(public)
        sig.write_bytes(bytes.fromhex(signature))
        data.write_bytes(encode(payload))
        result = subprocess.run(["openssl", "pkeyutl", "-verify", "-rawin", "-pubin",
                                 "-inkey", key, "-keyform", "DER", "-sigfile", sig,
                                 "-in", data], stdout=subprocess.DEVNULL)
        require(result.returncode == 0, "invalid dispatch signature")
    return payload


def snapshot(number, branch):
    require(type(number) is int and number > 0, "invalid PR number")
    pr = api(f"pulls/{number}")
    head = pr["head"]
    require(pr["number"] == number and head["ref"] == branch
            and head["repo"]["full_name"] == REPO
            and pr["base"]["ref"] == "master" and pr["base"]["repo"]["full_name"] == REPO
            and (pr["state"] == "open" or pr["merged"]), "wrong PR, branch, state or repository")
    count = pr["commits"]
    require(0 < count <= 250, "PR commit list missing or truncated")
    commits = [c["sha"] for page in range(1, (count + 99) // 100 + 1)
               for c in api(f"pulls/{number}/commits?per_page=100&page={page}")]
    require(len(commits) == count and commits[-1] == head["sha"]
            and all(re.fullmatch("[0-9a-f]{40}", c) for c in commits),
            "incomplete or changed PR commits")
    return pr, commits


def verify(raw, pr, agent, task, now):
    batch = authenticate(raw)
    require(batch["schema"] == 1 and batch["repo"] == REPO
            and batch["task"] == task and batch["agent"] == agent,
            "dispatch manifest identity mismatch")
    require(type(batch["issued"]) is int and 0 <= now - batch["issued"] < TTL,
            "expired or future dispatch manifest")
    parts = batch["parts"]
    branches = [p["branch"] for p in parts]
    require(branches == batch["expected"] and len(set(branches)) == len(parts)
            and len({p["pr"] for p in parts}) == len(parts), "incomplete or duplicate batch")
    require(pr["head"]["ref"] == agent + "/" + task
            or pr["head"]["ref"].startswith(agent + "/" + task + "/"), "wrong task branch")
    require(pr["head"]["repo"]["full_name"] == REPO and pr["base"]["ref"] == "master",
            "wrong event repository or target")
    found = False
    for part in parts:
        branch = part["branch"]
        require(branch.split("/")[:2] == [agent, task]
                and part["run"].isdecimal()
                and re.fullmatch("[0-9a-f]{64}", part["receipt"]), "invalid part or receipt")
        live, commits = snapshot(part["pr"], branch)
        require(part["commits"] == commits, "batch commits changed, settle again")
        observed = receipt(part["run"], branch, commits[-1], now, part["pr"],
                           merged=live["merged"])
        require(observed == part["receipt"], "CI receipt changed, settle again")
        if part["pr"] == pr["number"]:
            found = (pr["head"]["sha"] == commits[-1] and pr["head"]["ref"] == branch
                     and live["body"] == pr["body"] and live["state"] == "open")
    require(found, "PR absent or stale event, rerun on current head and body")


def receipt(run_id, branch, sha, now, number, *, merged=False):
    require(run_id.isdecimal(), "expected Actions run ID")
    run = api(f"actions/runs/{run_id}")
    require(run["event"] == "pull_request" and run["path"] == ".github/workflows/ci.yml"
            and run["head_repository"]["full_name"] == REPO and run["head_branch"] == branch
            and run["head_sha"] == sha and run["status"] == "completed",
            "CI receipt does not match this PR head")
    # GitHub may clear pull_requests after merge and branch deletion.
    # The original association was checked at issuance and signed.
    require((merged and not run["pull_requests"]) or any(
        link["number"] == number and link["base"]["ref"] == "master"
        for link in run["pull_requests"]), "CI run belongs to another PR")
    jobs = api(f"actions/runs/{run_id}/jobs?per_page=100")
    rows = {j["name"]: j for j in jobs["jobs"]}
    require("dispatch-manifest" in rows and len(rows) == jobs["total_count"]
            and rows["checks"]["conclusion"] == "success"
            and rows["scope"]["conclusion"] == "success", "missing successful CI checks")
    gate = rows["validate"]
    steps = {s["name"]: s["conclusion"] for s in gate["steps"]}
    require(gate["head_sha"] == sha and steps["Require all selected lanes"] == "success"
            and steps["Coverage floors"] in ("success", "skipped")
            and steps["Verify dispatch manifest"] in ("success", "failure")
            and all(j["conclusion"] in ("success", "skipped") for name, j in rows.items()
                    if name not in ("validate", "dispatch-manifest")), "CI lanes failed or incomplete")
    finished = datetime.datetime.fromisoformat(gate["completed_at"].replace("Z", "+00:00"))
    require(0 <= now - finished.timestamp() < TTL, "stale CI receipt")
    return digest(encode([number, run_id, gate["id"], sha, steps]))


def host(action, task, args):
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", task), "invalid task")
    mandate = json.loads((Path.home() / "logs/agent-dispatch" / task / "mandate.json").read_text())
    agent = mandate["agent"]
    require(task == mandate["task_id"], "wrong mandate")
    plan = HOME / variable(task)
    if action == "revoke":
        api_path = "actions/variables/" + variable(task)
        existing = authenticate(api(api_path)["value"])
        require(existing["task"] == task, "wrong revocation target")
        subprocess.run(["gh", "api", "-X", "DELETE", f"repos/{REPO}/{api_path}"],
                       check=True, timeout=20)
        return
    if action == "plan":
        branches = [agent + "/" + task + ("" if part == "." else "/" + part) for part in args]
        require(branches and len(set(branches)) == len(branches)
                and all(re.fullmatch(r"[A-Za-z0-9._/-]+", b) for b in branches),
                "specify distinct expected parts or .")
        with plan.open("x") as out:
            json.dump(branches, out)
        return
    require(action == "settle", "use plan TASK PART... or settle TASK PR:RUN...")
    expected = json.loads(plan.read_text())
    planned = int(plan.stat().st_mtime)
    require(expected and len(expected) == len(args), "missing planned PRs")
    now = int(time.time())
    parts = []
    for branch, pair in zip(expected, args):
        number, run = pair.split(":")
        pr, commits = snapshot(int(number), branch)
        created = datetime.datetime.fromisoformat(pr["created_at"].replace("Z", "+00:00"))
        require(created.timestamp() >= planned, "batch must be planned before opening PRs")
        header = (pr["body"] or "").replace("\r\n", "\n").strip().partition("\n\n")[0]
        prefix = f"Dispatched-Agent: {agent}\nDispatched-Task: {task}"
        require(branch.split("/")[:2] == [agent, task] and pr["state"] == "open"
                and header in (prefix, prefix + "\nverification incomplete")
                and (len(expected) == 1 or header != prefix), "missing ownership or batch marker")
        parts.append(dict(branch=branch, pr=int(number), commits=commits,
                          run=run, receipt=receipt(run, branch, commits[-1], now, int(number))))
    raw = envelope(dict(schema=1, repo=REPO, agent=agent, task=task, issued=now,
                        expected=expected, parts=parts), HOME / "signing.pem")
    require(len(raw) < 48000, "manifest exceeds Actions variable limit")
    name = variable(task)
    subprocess.run(["gh", "variable", "set", name, "--repo", REPO], input=raw.encode(),
                   timeout=30, check=True)
    require(api("actions/variables/" + name)["value"] == raw, "manifest readback failed")
    print("Published and verified", name)


if __name__ == "__main__":
    if sys.argv[1:] == ["verify"]:
        from dispatch_metadata import validate
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        pr = event["pull_request"]
        identity = validate(pr)
        if identity:
            require(event["repository"]["full_name"] == REPO, "wrong repository")
            verify(os.environ.get("MANIFEST"), pr, *identity, int(time.time()))
    else:
        host(sys.argv[1], sys.argv[2], sys.argv[3:])
