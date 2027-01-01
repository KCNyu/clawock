"""Offline issuer to verifier replay. No repository credentials or live receipts."""
import importlib.util
import json
from pathlib import Path
import subprocess

import pytest
import yaml

from ops.ci.dispatch_metadata import validate

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "ops/host/agent-dispatch/batch_manifest.py"
SPEC = importlib.util.spec_from_file_location("batch_manifest", SOURCE)
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)
HEADER = "Dispatched-Agent: codex\nDispatched-Task: task"
NOW = 1900000000


@pytest.fixture
def replay(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(m, "HOME", tmp_path)
    monkeypatch.setattr(m.time, "time", lambda: NOW)
    key = tmp_path / "signing.pem"
    subprocess.run(["openssl", "genpkey", "-algorithm", "Ed25519", "-out", key], check=True)
    pub = subprocess.check_output(["openssl", "pkey", "-in", key, "-pubout", "-outform", "DER"])
    monkeypatch.setattr(m, "PIN", m.digest(pub))
    folder = tmp_path / "logs/agent-dispatch/task"
    folder.mkdir(parents=True)
    (folder / "mandate.json").write_text(json.dumps(dict(agent="codex", task_id="task")))
    m.host("plan", "task", ["a", "b"])
    store = {}
    repo = dict(full_name=m.REPO)
    for i, suffix in enumerate("ab", 1):
        branch, sha = "codex/task/" + suffix, suffix * 40
        stamp = m.datetime.datetime.fromtimestamp(NOW - 1, m.datetime.timezone.utc).isoformat()
        store[f"pulls/{i}"] = dict(number=i, state="open", merged=False, commits=1, created_at=stamp,
                                   base=dict(ref="master", repo=repo),
                                   head=dict(ref=branch, sha=sha, repo=repo),
                                   body=HEADER + "\nverification incomplete")
        store[f"pulls/{i}/commits?per_page=100&page=1"] = [dict(sha=sha)]
        store[f"actions/runs/{i}"] = dict(event="pull_request", path=".github/workflows/ci.yml",
                                          pull_requests=[dict(number=i, base=dict(ref="master"))],
                                          head_repository=repo, head_branch=branch,
                                          head_sha=sha, status="completed")
        steps = [dict(name=name, conclusion="success") for name in
                 ("Require all selected lanes", "Coverage floors")]
        steps.append(dict(name="Verify dispatch manifest", conclusion="failure"))
        jobs = [dict(name=name, conclusion="success") for name in ("checks", "scope")]
        jobs.extend([dict(name="dispatch-manifest", conclusion="failure"),
                     dict(name="validate", head_sha=sha, steps=steps, completed_at=stamp, id=i)])
        store[f"actions/runs/{i}/jobs?per_page=100"] = dict(total_count=len(jobs), jobs=jobs)
    monkeypatch.setattr(m, "api", store.__getitem__)
    run = subprocess.run

    def transport(cmd, **kwargs):
        if cmd[0] != "gh":
            return run(cmd, **kwargs)
        assert cmd[1:3] == ["variable", "set"]
        store["actions/variables/" + cmd[3]] = dict(value=kwargs["input"].decode())

    monkeypatch.setattr(subprocess, "run", transport)
    return store, key


def settle(store):
    m.host("settle", "task", ["1:1", "2:2"])
    raw = store["actions/variables/" + m.variable("task")]["value"]
    pr = store["pulls/1"]
    assert validate(pr, pending=True) == ("codex", "task")
    with pytest.raises(ValueError, match="incomplete"):
        validate(pr)
    pr["body"] = HEADER
    return raw, pr


def test_batch(replay):
    store, _ = replay
    raw, pr = settle(store)
    m.verify(raw, pr, *validate(pr), NOW)
    store["pulls/2"]["head"]["sha"] = "c" * 40
    with pytest.raises(ValueError, match="changed"):
        m.verify(raw, pr, *validate(pr), NOW)


@pytest.mark.parametrize("bad", ["missing", "expired", "forged", "agent", "task", "partial",
                                 "receipt", "revoked", "outage", "wrong-pr", "future", "changed-job", "other-run"])
def test_reject(replay, bad):
    store, key = replay
    raw, pr = settle(store)
    data, pub, sig = json.loads(raw)
    now = NOW
    if bad == "missing":
        del data["issued"]
    elif bad == "expired":
        now += m.TTL
    elif bad == "future":
        now -= 1
    elif bad == "agent":
        data["agent"] = "claude"
    elif bad == "task":
        data["task"] = "another"
    elif bad == "partial":
        data["parts"].pop()
    elif bad == "receipt":
        del data["parts"][0]["receipt"]
    elif bad == "changed-job":
        store["actions/runs/2/jobs?per_page=100"]["jobs"][-1]["id"] += 1
    elif bad == "other-run":
        store["actions/runs/1"]["pull_requests"][0]["number"] = 2
    elif bad == "outage":
        store.clear()
    elif bad == "wrong-pr":
        pr = dict(pr, number=42)
    raw = m.envelope(data, key)
    if bad == "forged":
        raw = json.dumps([data, pub, "00" * 64])
    if bad == "revoked":
        raw = ""
    with pytest.raises((KeyError, ValueError)):
        m.verify(raw, pr, *validate(pr), now)


def test_no_early_settlement(replay):
    store, _ = replay
    with pytest.raises(ValueError, match="planned"):
        m.host("settle", "task", ["1:1"])
    store["pulls/2"]["body"] = HEADER
    with pytest.raises(ValueError, match="marker"):
        m.host("settle", "task", ["1:1", "2:2"])
    store["actions/runs/1/jobs?per_page=100"]["jobs"][0]["conclusion"] = "failure"
    with pytest.raises(ValueError, match="checks"):
        m.host("settle", "task", ["1:1", "2:2"])


def test_read_only_workflow():
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
    job = jobs["dispatch-manifest"]
    assert set(job["permissions"].values()) == {"read"}
    assert "dispatch-manifest" in jobs["validate"]["needs"]
    assert "needs.dispatch-manifest.result" in str(jobs["validate"]["steps"])
    assert "vars[steps.key.outputs.name]" in str(job)
