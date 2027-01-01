"""Private, model-free secondary intake. Only code-reviewed templates can be applied."""
from __future__ import annotations

import fcntl
import hashlib
import json
from pathlib import Path
import re
import time

from memory import atomic_write

# Report matches suggest procedures, never attest success or authorize an action.
RULES = {
    "assets": ("memory", "发布后回读静态资源，按合并版本逐文件核对内容。",
               r"(?:回读|线上|部署).{0,80}(?:CSS|JS|静态资源).{0,65}(?<!不)一致"),
    "copies": ("memory", "刷新检出后，单独核对安装副本与真源是否一致。",
               r"(?:安装副本|主管脚本).{0,55}(?<!不)一致"),
    "usage": ("skill", "审计技能使用时，区分任务活动与实际读取证据。",
              r"技能.{0,70}(?:误判|读取证据|实际读取)"),
}
MIN_LABELS = 20


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def suggestions(result):
    if result.get("STATE") != "ok":
        return {}
    report = result.get("report", "")
    return {name: digest(report) for name, (_, _, pattern) in RULES.items()
            if re.search(pattern, report, re.I)}


def version(name):
    return digest(json.dumps(RULES[name], ensure_ascii=False))


def summary(state):
    rows = {}
    for name, (group, text, _) in RULES.items():
        key = version(name)
        samples = state["samples"].get(key, {})
        yes = list(samples.values()).count("useful")
        no = list(samples.values()).count("reject")
        rows[name] = dict(group=group, text=text, hits=len(samples), useful=yes, rejected=no,
                          precision=yes / (yes + no) if yes + no else None,
                          eligible=yes >= MIN_LABELS and not no and key not in state["blocked"],
                          active=state["active"].get(name, {}).get("version") == key)
    return rows


def update(root: Path, observations=(), *, action="shadow", label=None):
    """One private atomic journal includes samples, active cards and before-images."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = root / "cards.json"
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(path.read_text()) if path.exists() else {
            "samples": {}, "active": {}, "blocked": [], "audit": []}
        before = dict(state["active"])
        added = 0
        for matches in observations:
            for name, fingerprint in matches.items():
                samples = state["samples"].setdefault(version(name), {})
                if fingerprint not in samples:
                    samples[fingerprint] = None
                    added += 1
        event = dict(at=time.time(), action=action, added=added, before=before)
        if action == "label":
            name, fingerprint, vote = label
            samples = state["samples"].get(version(name), {})
            if fingerprint not in samples or vote not in ("useful", "reject"):
                raise ValueError("unknown sample or vote")
            event.update(rule=name, sample=fingerprint, previous=samples[fingerprint], vote=vote)
            samples[fingerprint] = vote
            if vote == "reject":
                state["active"].pop(name, None)
        elif action == "apply":
            for name, row in summary(state).items():
                if row["eligible"]:
                    state["active"][name] = dict(version=version(name), group=row["group"],
                                                 text=row["text"])
        elif action == "rollback":
            last = next((e for e in reversed(state["audit"]) if e["action"] == "apply"
                         and e["after"] != e["before"] and "rolled_back" not in e), None)
            if not last:
                raise ValueError("no outstanding application")
            for name, key in last["after"].items():
                if last["before"].get(name) != key:
                    state["active"].pop(name, None)
                    state["blocked"].append(key["version"])
            last["rolled_back"] = event["at"]
        elif action != "shadow":
            raise ValueError("unknown card action")
        if added or action != "shadow":
            event["after"] = dict(state["active"])
            state["audit"].append(event)
            atomic_write(path, json.dumps(state, sort_keys=True) + "\n", mode=0o600, mkdir=True)
        return summary(state)
