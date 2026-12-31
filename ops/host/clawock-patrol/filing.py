#!/usr/bin/env python3
"""The side-effect half of patrol filing: labels, the digest issue, the Telegram line.

`gate_issue.py` decides and `triage.py` classifies; everything here talks to GitHub or the
delivery provider. It is a module (the gate imports it) and a small CLI the supervisor calls
after each round, so a digest that is due gets filed even on a day no new finding arrives:

  filing.py flush-digest [--force]   # drain legacy pending entries immediately
  filing.py ensure-labels            # create every label of the taxonomy that is missing
  filing.py backfill [--dry-run]     # label open [patrol] issues that have no severity label yet,
                                     # and give every gated patrol issue its source + lens label
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import triage  # noqa: E402
from github_text import sanitize, validate  # noqa: E402

LOGDIR = Path(os.environ.get("PATROL_STATE", "/root/logs/clawock-patrol"))
WORK = Path(os.environ.get("PATROL_WORKTREE", "/root/wt-patrol"))
TOOL = Path(__file__).resolve().parent
REPO = "KCNyu/clawock"
INDEX = LOGDIR / "filed" / "index.jsonl"
DIGEST_PENDING = LOGDIR / "digest" / "pending.jsonl"
NOTIFY_ENV = Path(os.environ.get("PATROL_NOTIFY_ENV", "/root/tools/agent-dispatch/notify.env"))
MAX_PAYLOAD_BYTES = 60000
MAX_ENVELOPE_BYTES = 65000


class PreDispatchError(RuntimeError):
    """Deterministic validation/config failure before any GitHub/workflow request is sent."""


_PRE_DISPATCH_MESSAGES = (
    "unknown PATROL_PUBLISHER",
    "patrol workflow input too large",
)


def _is_pre_dispatch_error(exc):
    if isinstance(exc, (PreDispatchError, ValueError)):
        return True
    return isinstance(exc, RuntimeError) and str(exc) in _PRE_DISPATCH_MESSAGES


def gh(*args, timeout=60):
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=timeout)


def _pending_guard(target, title, body):
    key = hashlib.sha256(
        json.dumps({"target": target, "title": title, "body": body},
                   sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:16]
    return LOGDIR / "filed" / "pending" / f"{key}.json"


def _find_published(target, receipt, since):
    marker = f"<!-- patrol-id: {receipt} -->"
    if target:
        url = f"repos/{REPO}/issues/{target}/comments?since={since}&per_page=100"
    else:
        url = f"repos/{REPO}/issues?state=all&since={since}&per_page=100&sort=created&direction=desc"
    result = gh("api", url, "--paginate", "--slurp", timeout=15)
    if result.returncode:
        return None
    parsed = json.loads(result.stdout or "[]")
    rows = [item for page in parsed for item in page] if parsed and isinstance(parsed[0], list) else parsed
    for row in rows:
        if (row.get("user", {}).get("login") == "github-actions[bot]"
                and "pull_request" not in row
                and (row.get("body") or "").rstrip().endswith(marker)):
            return row["html_url"]
    return None


def publish(path, *, title=None, labels=(), target=None):
    """Return a verified public URL. Never repeat an ambiguous POST as a person."""
    body = validate(path.read_text(encoding="utf-8"))
    if title is not None:
        validate(title)
    mode = os.environ.get("PATROL_PUBLISHER", "actions")
    if mode == "personal":
        print("gate: explicit personal gh fallback", file=sys.stderr)
        if target:
            result = gh("issue", "comment", str(target), "-R", REPO, "--body-file", str(path), timeout=120)
        else:
            labels = list(labels)
            if labels:
                ensure_labels(labels)
            base = ["issue", "create", "--title", title, "-R", REPO, "--body-file", str(path)]
            args = list(base)
            for label in labels:
                args += ["--label", label]
            result = gh(*args, timeout=120)
            if result.returncode and labels:
                print(f"gate: filing with labels failed ({(result.stdout + result.stderr)[-200:]}); "
                      "retrying without labels", file=sys.stderr)
                result = gh(*base, timeout=120)
        if result.returncode or not result.stdout.strip():
            raise RuntimeError("personal gh publication failed")
        return result.stdout.strip().splitlines()[-1]
    if mode != "actions":
        raise PreDispatchError("unknown PATROL_PUBLISHER")
    guard = _pending_guard(target, title, body)
    if guard.exists():
        try:
            prev = json.loads(guard.read_text(encoding="utf-8"))
            prev_receipt, prev_since = prev["receipt"], prev["since"]
        except Exception as exc:
            raise RuntimeError(f"previous bot publication guard unreadable ({guard}): {exc}") from exc
        found = _find_published(target, prev_receipt, prev_since)
        if found:
            guard.unlink(missing_ok=True)
            return found
        raise RuntimeError(
            f"previous bot publication unconfirmed, check Actions before clearing {guard}, receipt {prev_receipt}"
        )
    receipt = uuid.uuid4().hex
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 60))
    payload = json.dumps(dict(title=title, labels=list(labels), target=target, body=body,
                              receipt=receipt), ensure_ascii=False)
    envelope = json.dumps({"payload": payload}, ensure_ascii=False)
    if len(payload.encode("utf-8")) > MAX_PAYLOAD_BYTES or len(envelope.encode("utf-8")) > MAX_ENVELOPE_BYTES:
        raise PreDispatchError("patrol workflow input too large")
    guard.parent.mkdir(parents=True, exist_ok=True)
    try:
        with guard.open("x", encoding="utf-8") as handle:
            json.dump({"receipt": receipt, "since": since, "target": target,
                       "title": title, "created_at": int(time.time())}, handle, ensure_ascii=False)
    except FileExistsError as exc:
        raise RuntimeError(f"concurrent bot publication in progress, check {guard}") from exc
    dispatch = subprocess.run(
        ["gh", "workflow", "run", "patrol-publish.yml", "-R", REPO, "--ref", "master", "--json"],
        input=envelope, text=True,
        capture_output=True, timeout=25)
    if dispatch.returncode:
        raise RuntimeError(
            f"patrol dispatch failed ({dispatch.returncode}), check Actions before clearing {guard}, receipt {receipt}"
        )
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline:
        time.sleep(5)
        found = _find_published(target, receipt, since)
        if found:
            guard.unlink(missing_ok=True)
            return found
    raise RuntimeError(
        f"bot publication unconfirmed, check Actions before clearing {guard}, receipt {receipt}"
    )


def ensure_labels(names):
    """Create the labels a filing needs, once; a missing label would fail `gh issue create`."""
    known_path = LOGDIR / "labels-known.json"
    try:
        known = set(json.loads(known_path.read_text(encoding="utf-8")))
    except Exception:
        known = set()
    missing = [n for n in names if n not in known]
    if not missing:
        return []
    r = gh("label", "list", "-R", REPO, "--limit", "500", "--json", "name", "-q", ".[].name")
    if r.returncode == 0:
        known |= set(r.stdout.split("\n"))
    tax = triage.label_taxonomy(triage.lenses_from_axes(TOOL / "axes.tsv"))
    created = []
    for n in names:
        if n in known:
            continue
        color, desc = tax.get(n, ("ededed", "clawock-patrol"))
        if gh("label", "create", n, "-R", REPO, "--color", color, "--description", desc, "--force").returncode == 0:
            known.add(n)
            created.append(n)
    known_path.write_text(json.dumps(sorted(k for k in known if k)), encoding="utf-8")
    return created


def telegram(text):
    """One short Telegram line (kcn 2026-09-26: patrol traffic is Telegram-only; WeChat drops
    silently on a cold session). A failed send is reported, never silent (review 2026-09-26),
    and never changes a verdict. It goes through clawock's delivery provider, which sets the
    runtime's PATH and gateway timeout and honours CLAWOCK_DELIVERY_DISABLED; this file is
    installed outside any checkout, so clawock comes from the patrol's own worktree."""
    try:
        _CHECKOUT = WORK
        sys.path.insert(0, str(_CHECKOUT))
        sys.path.insert(0, str(_CHECKOUT / "src"))
        conf = dict(l.split("=", 1) for l in NOTIFY_ENV.read_text().splitlines()
                    if "=" in l and not l.lstrip().startswith("#"))
        target = conf.get("TELEGRAM_TARGET", "").strip().strip("'\"")
        if not target:
            print("gate: notify skipped (TELEGRAM_TARGET not configured)", file=sys.stderr)
            return
        from clawock.providers.delivery import OpenClawDelivery
        sent = OpenClawDelivery(timeout=60).send(
            conf.get("TELEGRAM_CHANNEL", "telegram").strip().strip("'\"") or "telegram", target, text)
        if sent.status == "failed":
            print(f"gate: notify failed ({sent.detail[-200:]})", file=sys.stderr)
    except Exception as e:
        print(f"gate: notify failed ({e})", file=sys.stderr)


def flush_digest(force=False, task="-"):
    """File the pending digest as one issue when it is due (triage.should_flush); the items stay
    pending when filing fails, so nothing is lost."""
    pending = triage.read_jsonl(DIGEST_PENDING)
    if not pending or not (force or triage.should_flush(pending)):
        return None
    title, body, labels = triage.render_digest(pending, time.strftime("%Y-%m-%d"))
    body += f"\n\n<!-- patrol-gate: passed digest items={len(pending)} -->\n"
    out = LOGDIR / "digest" / f"digest-{int(time.time())}.md"
    title = validate(sanitize(title))
    out.write_text(validate(sanitize(body)), encoding="utf-8")
    # The supervisor calls this every round. A lost response is not proof of failure.
    guard = DIGEST_PENDING.with_suffix(".publishing")
    try:
        guard.touch(exist_ok=False)
    except FileExistsError:
        print(f"gate: verify previous digest publication before clearing {guard}", file=sys.stderr)
        return None
    try:
        url = publish(out, title=title, labels=labels)
    except (RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        if _is_pre_dispatch_error(exc):
            guard.unlink(missing_ok=True)
        print(f"gate: digest filing failed, items stay pending: {exc}", file=sys.stderr)
        return None
    DIGEST_PENDING.rename(DIGEST_PENDING.with_name(f"flushed-{int(time.time())}.jsonl"))
    guard.unlink()
    m = re.search(r"/issues/(\d+)", url)
    triage.append_jsonl(INDEX, {"ts": int(time.time()), "route": "digest-issue", "number": int(m.group(1)) if m else None,
                                "url": url, "title": title, "items": len(pending), "task": task})
    print(f"gate: digest filed {url} ({len(pending)} items)", file=sys.stderr)
    telegram(f"🧺 clawock 巡检汇总：{len(pending)} 条低优先级发现合成一条 issue\n{url}")
    return url


def backfill(dry_run=False):
    """Open patrol issues get severity/area/kind (inferred from title and body, the same rules the
    gate applies to a draft without `## 分级`); every issue the gate filed gets `patrol` and its
    `lens:` label, which is exact (created.tsv names the round). Closed issues keep their state."""
    lenses = triage.lenses_from_axes(TOOL / "axes.tsv")
    r = gh("issue", "list", "-R", REPO, "--state", "all", "--limit", "500", "--search", "\"[patrol]\" in:title",
           "--json", "number,title,state,labels,body", timeout=120)
    if r.returncode != 0:
        raise SystemExit(r.stderr)
    tasks = {}
    try:
        for line in (LOGDIR / "filed" / "created.tsv").read_text(encoding="utf-8").splitlines():
            f = line.split("\t")
            m = re.search(r"/issues/(\d+)", f[3]) if len(f) > 4 else None
            if m:
                tasks[int(m.group(1))] = f[4]
    except OSError:
        pass
    surfaces = json.loads((TOOL / "surfaces.json").read_text(encoding="utf-8"))
    plan = []
    for issue in json.loads(r.stdout):
        if not issue["title"].startswith("[patrol]"):
            continue
        have = {l["name"] for l in issue["labels"]}
        want = {triage.SOURCE_LABEL}
        lens = triage.lens_of(tasks.get(issue["number"], ""))
        if lens in lenses and issue["number"] in tasks:
            want.add(f"lens:{lens}")
        if issue["state"] == "OPEN" and not any(l.startswith("severity:") for l in have) \
                and triage.DIGEST_LABEL not in have:
            body = issue.get("body") or ""
            m = re.search(r"SURFACE\s*[:：]\s*(.+)", body)
            surface = m.group(1).strip().strip("`*") if m else ""
            refs = re.findall(r"((?:[\w.\-]+/)+[\w.\-]+\.\w+)[:：](\d+)", body)
            v = triage.assess(title=issue["title"], body=body, surface=surface, infra_label=surfaces["infra_label"],
                              refs=refs, red=body, lens=lens)
            want |= set(v.labels()) - {f"lens:{lens}"} if lens not in lenses else set(v.labels())
        add = sorted(want - have)
        if add:
            plan.append((issue["number"], issue["state"], add))
    for number, state, add in plan:
        print(f"#{number} [{state}] + {' '.join(add)}")
        if dry_run:
            continue
        ensure_labels(add)
        gh("issue", "edit", str(number), "-R", REPO, *sum((["--add-label", a] for a in add), []))
    return plan


def main(argv):
    if argv[:1] == ["flush-digest"]:
        url = flush_digest(force="--force" in argv, task=os.environ.get("AGENT_DISPATCH_TASK_ID", "supervisor"))
        print(url or f"digest not due ({len(triage.read_jsonl(DIGEST_PENDING))} pending)")
        return 0
    if argv[:1] == ["ensure-labels"]:
        names = list(triage.label_taxonomy(triage.lenses_from_axes(TOOL / "axes.tsv")))
        created = ensure_labels(names)
        print(f"{len(names)} labels in the taxonomy; created {len(created)}: {' '.join(created) or '-'}")
        return 0
    if argv[:1] == ["backfill"]:
        plan = backfill(dry_run="--dry-run" in argv)
        print(f"{len(plan)} issues {'would be ' if '--dry-run' in argv else ''}labelled")
        return 0
    print(__doc__.strip().split("\n\n")[-1], file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
