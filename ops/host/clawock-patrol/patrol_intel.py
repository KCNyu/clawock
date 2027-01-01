#!/usr/bin/env python3
"""What patrol learned from its own issues, rendered into the next round's prompt (2026-10-01).

  patrol_intel.py brief --axis <axis> [--since '<YYYY-MM-DD HH:MM:SS>']
      prints the round prompt's「反馈与提报」block and rewrites feedback.json (the categories the
      gate demotes). The supervisor runs it before every dispatch; failure leaves a one-line note.
  patrol_intel.py round-yield --task <task id>
      prints what one round routed, e.g. `P1#2240 P2#2241 +1 comment +2 candidate`, for rounds.tsv.
  patrol_intel.py regress-verdict <source N> suppressed|tracked|fixed|reset ...
      adjudicate one saved regression check (see below).
  patrol_intel.py regress-status
      print the saved checks and their verdicts.
  patrol_intel.py regress-refresh <source N>
      rewrite regress/<N>.sh from the draft's GREEN-CHECK (preferred) or RED-CHECK.

Three loops, each borrowed from a tool that already runs one:
- precision per detector (CodeQL query precision + dismissal reasons): every lens's recent issues
  counted as fixed / noise (closed not planned, or labelled patrol:noise/duplicate/invalid/
  wontfix); an (area, kind) pair closed as noise 3+ times in 14 days, and at least as often as
  it was fixed, has its P2 findings lowered to P3 by the gate until that stops (P0/P1 are never
  touched: they carry today's real artifact);
- regression detection (Sentry's resolved → regressed): a fixed patrol issue kept its RED-CHECK
  in the draft; when a commit in the recent window touches a file that issue cited, the recent
  round is told to re-run that exact check (it must stay green). A RED-CHECK may intentionally
  keep reproducing a frozen historical artifact (the 2026-10-21 brief and #3134/#3490): such a
  draft must also carry a GREEN-CHECK that asserts the fixed *current* behaviour. The watch
  prefers GREEN-CHECK; a check whose red was adjudicated as not actionable is suppressed here
  and the gate refuses to re-file its RED-CHECK. `regress/state.json` is the host-local ledger
  of those verdicts; scripts carry their source, digest and adjudication command in a header.
- filing history: recent severity counts and legacy pending entries, without count ceilings.
"""

import argparse
import ast
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import triage  # noqa: E402

LOGDIR = Path(os.environ.get("PATROL_STATE", "/root/logs/clawock-patrol"))
WORK = Path(os.environ.get("PATROL_WORKTREE", "/root/wt-patrol"))
REPO = "KCNyu/clawock"
WINDOW_S = 14 * 86400
RED_BLOCK = re.compile(r"<!--\s*RED-CHECK\s*\n(.*?)\n\s*-->", re.S)
GREEN_BLOCK = re.compile(r"<!--\s*GREEN-CHECK\s*\n(.*?)\n\s*-->", re.S)
FILE_REF = re.compile(r"((?:[\w.\-]+/)+[\w.\-]+\.(?:py|js|ts|json|jsonl|ya?ml|sh|md|css|html|toml))[:：]\d+")
# A RED-CHECK that reads a dated published brief reproduces a frozen record: the repository keeps
# history and discloses the right number in the projection/timeline (#3134/#3490). Such a check
# cannot go green without rewriting history, so it is a repro, never a post-fix guard.
FROZEN_BRIEF = re.compile(r"memory/\d{4}-\d{2}-\d{2}-pre-open\.md")
SUPPRESSING_VERDICTS = {"suppressed", "broken"}


def _ts(iso):
    try:
        return time.mktime(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone
    except (TypeError, ValueError):
        return 0


def _local_ts(stamp):
    try:
        return time.mktime(time.strptime(stamp[:19], "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError):
        return time.time()


def load_issues(path=None):
    """Patrol issues with labels and close reasons (a file for tests, else gh)."""
    if path:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    r = subprocess.run(["gh", "issue", "list", "-R", REPO, "--state", "all", "--limit", "400",
                        "--search", "\"[patrol]\" in:title sort:created-desc",
                        "--json", "number,title,state,stateReason,labels,createdAt,closedAt"],
                       capture_output=True, text=True, timeout=90)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[-200:])
    return json.loads(r.stdout)


def task_by_issue():
    """issue number → (task id, draft name) from created.tsv (every gated issue since 09-17)."""
    out = {}
    try:
        for line in (LOGDIR / "filed" / "created.tsv").read_text(encoding="utf-8").splitlines():
            f = line.split("\t")
            m = re.search(r"/issues/(\d+)", f[3]) if len(f) > 4 else None
            if m:
                out[int(m.group(1))] = (f[4], f[1])
    except OSError:
        pass
    return out


def classify(issue, tasks):
    labels = {l["name"] if isinstance(l, dict) else l for l in issue.get("labels") or []}
    pick = lambda prefix: next((l.split(":", 1)[1] for l in labels if l.startswith(prefix + ":")), "")
    guess = triage.infer(issue.get("title", ""), "")
    lens = pick("lens") or triage.lens_of(tasks.get(issue["number"], ("", ""))[0])
    noise = (issue.get("stateReason") in triage.NOISE_REASONS) or bool(labels & triage.NOISE_LABELS)
    return {
        "number": issue["number"], "title": issue.get("title", ""), "lens": lens,
        "area": pick("area") or guess["area"], "kind": pick("kind") or guess["kind"],
        "severity": pick("severity") or "", "digest": triage.DIGEST_LABEL in labels,
        "labelled": bool(pick("area") and pick("kind")),
        "state": issue.get("state"), "noise": noise, "fixed": issue.get("state") == "CLOSED" and not noise,
        "created": _ts(issue.get("createdAt")), "closed": _ts(issue.get("closedAt")),
    }


def feedback(rows, now):
    recent = [r for r in rows if now - r["created"] < WINDOW_S and not r["digest"]]
    per_lens = defaultdict(Counter)
    for r in recent:
        c = per_lens[r["lens"]]
        c["filed"] += 1
        c["fixed"] += r["fixed"]
        c["noise"] += r["noise"]
        c["open"] += r["state"] == "OPEN"
    # Only labelled issues count toward a demotion: the keyword guess is good enough to describe
    # history, not to silence a category (an inferred `ops/bug` is where every unknown lands).
    closed = [r for r in rows if r["labelled"] and r["closed"] and now - r["closed"] < WINDOW_S]
    noise_pairs = Counter((r["area"], r["kind"]) for r in closed if r["noise"])
    fixed_pairs = Counter((r["area"], r["kind"]) for r in closed if r["fixed"])
    # A rate, not a count: the categories that carry the money path are also the busiest, so
    # three rejected drafts among thirty fixes (data/bug on 10-11: 4 against 22) say nothing
    # about the category. It is noisy when rejections are at least as common as fixes.
    noisy = sorted(pair for pair, n in noise_pairs.items() if n >= 3 and n >= fixed_pairs[pair])
    lessons = sorted((r for r in rows if r["noise"] and now - r["closed"] < WINDOW_S), key=lambda r: -r["closed"])[:6]
    return per_lens, noisy, lessons


def filing_line(now):
    index = triage.read_jsonl(LOGDIR / "filed" / "index.jsonl")
    day = [r for r in index if r.get("route") == "issue" and now - r.get("ts", 0) < 86400]
    by = Counter(r.get("severity") for r in day)
    pending = len(triage.read_jsonl(LOGDIR / "digest" / "pending.jsonl"))
    back = sum(r.get("route") == "candidate" and now - r.get("ts", 0) < 86400 for r in index)
    return (f"- 24 小时内单独开了 {len(day)} 条（P0 {by['P0']} / P1 {by['P1']} / "
            f"P2 {by['P2']} / P3 {by['P3']}），另有 {back} 条 P3 因没写不修的代价退回候选。"
            "各级提报数量不限，同根因补充到已有 issue；要提高的是 P0/P1 在其中的比例。"
            + (f"旧汇总待发 {pending} 条，下次收尾提报。" if pending else ""))


def _regress_state_path():
    return LOGDIR / "regress" / "state.json"


def _load_regress_state():
    """The host-local verdict ledger. A missing or torn file must not stop a round."""
    try:
        data = json.loads(_regress_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": 1, "checks": {}}
    if not isinstance(data, dict) or not isinstance(data.get("checks"), dict):
        return {"version": 1, "checks": {}}
    return data


def _save_regress_state(state):
    path = _regress_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".state.{os.getpid()}.{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _check_blocks(text):
    """(RED-CHECK, GREEN-CHECK) bodies as written. Either may be empty."""
    red = RED_BLOCK.search(text)
    green = GREEN_BLOCK.search(text)
    return ((red.group(1).strip() if red else ""), (green.group(1).strip() if green else ""))


def _digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check_syntax(check):
    """Check shell syntax and literal Python -c payloads without executing them.

    shlex removes shell quoting, so a quote-truncated payload is validated as
    Python will receive it. Dynamic expansions are left to execution-time checks.
    """
    shell = subprocess.run(['bash', '-n'], input=check, text=True, capture_output=True)
    if shell.returncode:
        return shell.stderr.strip()
    if "<<" in check:
        return None
    try:
        lexer = shlex.shlex(check, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
        for i, token in enumerate(tokens[:-2]):
            if not re.fullmatch(r'python(?:\d+(?:\.\d+)*)?', Path(token).name):
                continue
            j = i + 1
            while j < len(tokens):
                option = tokens[j]
                if option == '-c' and j + 1 < len(tokens):
                    payload = tokens[j + 1]
                    if '$' not in payload and '`' not in payload:
                        ast.parse(payload)
                    break
                if option in ('-m', '--') or not option.startswith('-'):
                    break
                # These options consume a value; it is not a script path.
                j += 2 if option in ('-W', '-X', '--check-hash-based-pycs') else 1
    except (SyntaxError, ValueError) as exc:
        return f'Python/shell syntax: {exc}'
    return None


def _regress_script(number, check, kind, digest, source, commit, emitted):
    """The saved check with enough provenance to review and adjudicate it without this file."""
    generated = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(emitted))
    header = [
        "#!/usr/bin/env bash",
        f"# clawock-patrol regression check for #{number} (kind={kind})",
        f"# source: {source}",
        f"# digest: sha256:{digest}",
        f"# generated: {generated} at {commit or 'unknown'}",
        "#",
        "# kind=green asserts the fixed behaviour and must exit 0.",
        "# kind=red is the original reproduction. If its only red is a frozen historical",
        "# artifact, do not file a regression; adjudicate the check instead:",
        f"#   python3 /root/tools/clawock-patrol/patrol_intel.py regress-verdict {number} suppressed --reason ...",
        "",
    ]
    return "\n".join(header) + check.strip() + "\n"


def _regress_links(index_rows):
    """Index rows by the source issue they name and by the check text they filed."""
    by_related, by_digest = defaultdict(list), defaultdict(list)
    for row in index_rows:
        if row.get("route") != "issue" or not row.get("number"):
            continue
        for n in row.get("related") or []:
            try:
                by_related[int(n)].append(row)
            except (TypeError, ValueError):
                continue
        for d in (row.get("red_digest"), row.get("green_digest"), row.get("digest")):
            if d:
                by_digest[d].append(row)
    return by_related, by_digest


def _linked_issue(number, digests, by_related, by_digest, rows_by_number, since=0):
    """The newest filed issue for this source number, or for the same check text.

    `since` bounds the look-back to the current check text: a regression issue filed before a
    draft rewrote its check does not adjudicate the rewritten one.
    """
    candidates = list(by_related.get(int(number), []))
    for d in digests:
        candidates += by_digest.get(d, [])
    best = None
    for row in candidates:
        if row.get("number") == number:      # the source issue itself, not a regression report
            continue
        if since and row.get("ts", 0) < since:
            continue
        issue = rows_by_number.get(row.get("number"))
        if issue and (best is None or row.get("ts", 0) > best[0]):
            best = (row.get("ts", 0), issue)
    return best[1] if best else None


def _resolve_regress_entry(entry, number, digests, by_related, by_digest, rows_by_number, now):
    """Link a check to the issue it already produced and keep the verdict honest.

    `tracked` suppresses while that issue is open; if it closes as noise/not planned the
    check becomes `suppressed` (the closure reason applies to this same check), and if it
    closes as fixed the verdict is cleared so a later touch can re-run the now-guarding check.
    """
    if entry.get("verdict") == "tracked":
        issue = rows_by_number.get(entry.get("issue"))
        if issue and issue["state"] == "CLOSED":
            entry["verdict"] = "suppressed" if issue["noise"] else ""
            entry["reason"] = "已按误报/不修关闭" if issue["noise"] else ""
            entry["issue"] = issue["number"] if issue["noise"] else None
            entry["updated"] = now
        return entry
    if entry.get("verdict") in SUPPRESSING_VERDICTS:
        issue = rows_by_number.get(entry.get("issue"))
        if issue and issue["state"] == "OPEN":      # reopened: it is tracked again, not settled
            entry["verdict"] = "tracked"
            entry["reason"] = "还 open"
            entry["updated"] = now
        return entry
    issue = _linked_issue(number, digests, by_related, by_digest, rows_by_number,
                          since=int(entry.get("check_since") or 0))
    if issue:
        entry["verdict"] = "tracked" if issue["state"] == "OPEN" else ("suppressed" if issue["noise"] else "")
        entry["issue"] = issue["number"]
        entry["reason"] = ("还 open" if entry["verdict"] == "tracked"
                           else "已按误报/不修关闭" if entry["verdict"] == "suppressed"
                           else "")
        entry["updated"] = now
    return entry


def regression_watch(rows, since, tasks, limit=6):
    """Fixed issues whose cited files changed, with a forward guard where the draft has one.

    Returns (notices, skipped). `notices` are commands for the round; `skipped` says why a
    known check was not offered again (already open, or adjudicated not actionable). The
    saved `regress/<N>.sh` is the check itself plus a provenance header.
    """
    if not since:
        return [], []
    r = subprocess.run(["git", "-C", str(WORK), "log", f"--since={since}", "--first-parent", "--name-only",
                        "--format=@%h", "origin/master"], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return [], []
    touched, sha = {}, ""
    for line in r.stdout.splitlines():
        if line.startswith("@"):
            sha = line[1:]
        # Runtime data commits and test edits cannot undo a fix (a test change is the fix's own guard
        # being edited; the recent round reviews that diff anyway), so they do not trigger a re-run.
        elif line.strip() and not line.startswith(("assets/data/", "memory/", "tests/")):
            touched.setdefault(line.strip(), sha)
    if not touched:
        return [], []
    regress = LOGDIR / "regress"
    out, skipped = [], []
    index_rows = triage.read_jsonl(LOGDIR / "filed" / "index.jsonl")
    by_related, by_digest = _regress_links(index_rows)
    rows_by_number = {x["number"]: x for x in rows}
    state = _load_regress_state()
    now = int(time.time())
    # Fixes merged inside the window are the recent round's own subject (hunting-patterns「recent 轮」);
    # the watch is for older fixes that a later commit may have undone.
    cut = _local_ts(since)
    fixed = sorted((x for x in rows if x["fixed"] and x["closed"] < cut),
                   key=lambda x: (x["severity"] or "P2", -x["closed"]))
    for issue in fixed:
        task, draft = tasks.get(issue["number"], ("", ""))
        path = LOGDIR / "filed" / draft if draft else None
        if not path or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        red, green = _check_blocks(text)
        check, kind = (green, "green") if green else (red, "red")
        hit = next((f for f in dict.fromkeys(FILE_REF.findall(text)) if f in touched), None)
        if not check or not hit:
            continue
        number = issue["number"]
        digest = _digest(check)
        red_digest = _digest(red) if red else ""
        entry = state["checks"].get(str(number), {})
        if entry.get("digest") != digest:
            # The check text changed: a verdict about the old text does not bind the new one,
            # and only issues filed after the rewrite may adjudicate it.
            for key in ("verdict", "reason", "issue"):
                entry.pop(key, None)
            entry["check_since"] = now if entry.get("digest") else 0
        entry.update({"digest": digest, "red_digest": red_digest, "kind": kind,
                      "source": f"filed/{draft}"})
        entry = _resolve_regress_entry(entry, number, {digest, red_digest} - {""},
                                       by_related, by_digest, rows_by_number, now)
        if entry.get("verdict") in SUPPRESSING_VERDICTS:
            linked = f"#{entry['issue']} " if entry.get("issue") else ""
            skipped.append(f"#{number}（{entry.get('verdict')}，{linked}{entry.get('reason') or ''}）")
            state["checks"][str(number)] = entry
            continue
        if entry.get("verdict") == "tracked":
            skipped.append(f"#{number} 已由 #{entry.get('issue')} 跟踪（open）")
            state["checks"][str(number)] = entry
            continue
        error = check_syntax(check)
        if error:
            entry.update({'verdict': 'broken', 'reason': error, 'updated': now})
            state['checks'][str(number)] = entry
            skipped.append(f"#{number}（broken，{error}）")
            continue
        regress.mkdir(parents=True, exist_ok=True)
        script = regress / f"{number}.sh"
        entry["first_emitted"] = entry.get("first_emitted") or now
        entry["last_emitted"] = now
        entry["last_commit"] = touched[hit]
        script.write_text(_regress_script(number, check, kind, digest, f"filed/{draft}",
                                          touched[hit], now), encoding="utf-8")
        state["checks"][str(number)] = entry
        hint = ("forward guard（修好后应为绿）" if kind == "green"
                else "原始 repro，红不等于代码回归" if FROZEN_BRIEF.search(check)
                else "原始 repro，先确认它断言当前行为")
        out.append(f"- #{number}（{issue['severity'] or '未分级'}，已修）{hit} 被 {touched[hit]} 改过："
                   f"`cd /root/wt-patrol && env -u CLAWOCK_WORKSPACE PYTHONPATH=src bash {script}`"
                   f"——{hint}")
        if len(out) >= limit:
            break
    _save_regress_state(state)
    return out, skipped


def _draft_path(number):
    task, draft = task_by_issue().get(int(number), ("", ""))
    path = LOGDIR / "filed" / draft if draft else None
    return path if path and path.is_file() else None


def _sync_entry(entry, number, path, now):
    """Refresh digest/source from the draft; clear a verdict that bound the old check text."""
    text = path.read_text(encoding="utf-8", errors="replace")
    red, green = _check_blocks(text)
    check, kind = (green, "green") if green else (red, "red")
    if not check:
        raise SystemExit(f"#{number}: {path.name} has neither GREEN-CHECK nor RED-CHECK")
    digest = _digest(check)
    if entry.get("digest") != digest:
        for key in ("verdict", "reason", "issue"):
            entry.pop(key, None)
        entry["check_since"] = int(now) if entry.get("digest") else 0
    entry.update({"digest": digest, "red_digest": _digest(red) if red else "", "kind": kind,
                  "source": f"filed/{path.name}"})
    return check, kind, digest


def regress_verdict(number, verdict, linked=None, reason="", now=None):
    """Adjudicate one saved check. `fixed` clears a verdict; `reset` clears it and its history."""
    number = int(number)
    path = _draft_path(number)
    if not path:
        raise SystemExit(f"#{number}: no filed draft; cannot read its check")
    state = _load_regress_state()
    entry = state["checks"].get(str(number), {})
    check, kind, digest = _sync_entry(entry, number, path, int(now or time.time()))
    now = int(now or time.time())
    if verdict == "reset":
        # Keep the check's identity but move its horizon forward: a regression issue filed
        # before the reset must not immediately re-suppress the check it adjudicated.
        for key in ("verdict", "reason", "issue"):
            entry.pop(key, None)
        entry.update({"check_since": now, "updated": now, "first_emitted": entry.get("first_emitted") or now})
        state["checks"][str(number)] = entry
        _save_regress_state(state)
        print(f"#{number}: verdict cleared; the next touch emits its check again")
        return
    if verdict in {"suppressed", "broken"}:
        if not reason.strip():
            raise SystemExit("suppressed needs --reason (why this check cannot prove a new regression)")
        entry.update({"verdict": verdict, "reason": reason.strip(), "issue": linked, "updated": now})
    elif verdict == "tracked":
        if not linked:
            raise SystemExit("tracked needs --issue N")
        entry.update({"verdict": "tracked", "reason": reason.strip() or "还 open",
                      "issue": linked, "updated": now})
    elif verdict == "fixed":
        entry.update({"verdict": "", "reason": "", "issue": None, "updated": now})
    else:
        raise SystemExit(f"unknown verdict {verdict!r}")
    entry["first_emitted"] = entry.get("first_emitted") or now
    state["checks"][str(number)] = entry
    _save_regress_state(state)
    print(json.dumps({"number": number, "kind": kind, "digest": digest,
                      "verdict": entry.get("verdict") or "active", "issue": entry.get("issue"),
                      "reason": entry.get("reason") or ""}, ensure_ascii=False))


def regress_refresh(number, now=None):
    """Rewrite regress/<N>.sh from the current draft (GREEN-CHECK preferred)."""
    number = int(number)
    path = _draft_path(number)
    if not path:
        raise SystemExit(f"#{number}: no filed draft; cannot rewrite its check")
    state = _load_regress_state()
    entry = state["checks"].get(str(number), {})
    check, kind, digest = _sync_entry(entry, number, path, int(now or time.time()))
    now = int(now or time.time())
    error = check_syntax(check)
    if error:
        entry.update({'verdict': 'broken', 'reason': error, 'updated': now})
        state['checks'][str(number)] = entry
        _save_regress_state(state)
        raise SystemExit(f'#{number}: broken check, not emitted: {error}')
    entry["first_emitted"] = entry.get("first_emitted") or now
    entry["last_emitted"] = now
    script = LOGDIR / "regress" / f"{number}.sh"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(_regress_script(number, check, kind, digest, f"filed/{path.name}",
                                      entry.get("last_commit", ""), now), encoding="utf-8")
    state["checks"][str(number)] = entry
    _save_regress_state(state)
    print(f"#{number}: wrote {script} ({kind}, sha256:{digest[:12]})")


def regress_status():
    state = _load_regress_state()
    rows = []
    for key, entry in sorted(state["checks"].items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0):
        stamp = entry.get("updated") or entry.get("last_emitted") or 0
        rows.append("\t".join([
            f"#{key}", entry.get("verdict") or "active",
            f"#{entry['issue']}" if entry.get("issue") else "-", entry.get("kind") or "?",
            time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp)) if stamp else "-",
            (entry.get("reason") or "")[:120]]))
    print("\n".join(rows) if rows else "(no saved regression checks)")


def _recent_backlog_path():
    return LOGDIR / "recent-backlog.tsv"


def load_recent_backlog():
    path = _recent_backlog_path()
    if not path.exists():
        return []
    rows = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) < 2:
            continue
        start, end = parts[0].strip(), parts[1].strip()
        note = parts[2].strip() if len(parts) > 2 else ""
        if start and end and start < end:
            rows.append((start, end, note))
    return rows


def _save_recent_backlog(rows):
    path = _recent_backlog_path()
    if not rows:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tsv.tmp")
    content = "".join(f"{s}\t{e}\t{n}\n" for s, e, n in rows)
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


def _detect_cursor_gap(since, *, exclude_task=None):
    if (LOGDIR / "recent-since").exists() or not since:
        return None
    try:
        lines = (LOGDIR / "rounds.tsv").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        fields = line.split("\t")
        if len(fields) != 6 or fields[2] != "recent" or fields[4].split("/")[:2] != ["ok", "DONE"]:
            continue
        if exclude_task and fields[3] == exclude_task:
            continue
        try:
            start = time.strftime("%Y-%m-%d %H:%M:%S",
                                  time.strptime(fields[3], "patrol-recent-%Y%m%d-%H%M%S"))
        except ValueError:
            continue
        if start >= since:
            return None
        return (start, since)
    return None


def _is_covered(start, end, rows):
    return any(s <= start and end <= e for s, e, _ in rows)


def recent_backlog_add(start, end, note=""):
    start, end = start.strip(), end.strip()
    if not start or not end or start >= end:
        raise ValueError(f"invalid recent backlog interval: {start!r} .. {end!r}")
    rows = load_recent_backlog()
    if not _is_covered(start, end, rows):
        rows.append((start, end, note.strip()))
        _save_recent_backlog(rows)
    return rows


def recent_backlog_advance(start, end, new_start):
    start, end, new_start = start.strip(), end.strip(), new_start.strip()
    rows = load_recent_backlog()
    updated = []
    matched = False
    for s, e, note in rows:
        if not matched and s == start and e == end:
            matched = True
            if new_start < e:
                updated.append((new_start, e, note))
        else:
            updated.append((s, e, note))
    if matched:
        _save_recent_backlog(updated)
    return matched, updated


def recent_backlog_clear(start=None, end=None):
    rows = load_recent_backlog()
    if start is None and end is None:
        _save_recent_backlog([])
        return len(rows)
    kept = [(s, e, n) for s, e, n in rows if not (s == start and e == end)]
    removed = len(rows) - len(kept)
    if removed:
        _save_recent_backlog(kept)
    return removed


def capture_recent_gap(since, *, exclude_task=None):
    gap = _detect_cursor_gap(since, exclude_task=exclude_task)
    if not gap:
        return None
    # A moving three-day fallback after a failed round must not enqueue
    # the entire outage again. Keep existing manifests and add just the tail.
    start, end = gap
    for left, right, _ in sorted(load_recent_backlog()):
        if left <= start < right:
            start = right
    if start < end:
        recent_backlog_add(start, end, "missing recent-since")
    return gap


def recent_gap(since, *, persist=False):
    """Surface persistent unreviewed recent intervals without auto-clearing on recent-since writes."""
    if persist:
        capture_recent_gap(since)
    rows = load_recent_backlog()
    if not persist:
        detected = _detect_cursor_gap(since)
        if detected and not _is_covered(detected[0], detected[1], rows):
            rows = [*rows, (detected[0], detected[1], "missing recent-since")]
    if not rows:
        return ""
    spans = "；".join(f"{s} 至 {e}" for s, e, _ in rows)
    return (f"- 待核历史区间（持久化于 recent-backlog.tsv，不随 recent-since 写入自动清空）：{spans}。"
            "按主管指定批次复审，抽查不计全覆盖，未审提交写入 ledger 候选。")


def save_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def batch_path(start, end):
    key = hashlib.sha256(f"{start}\t{end}".encode()).hexdigest()[:20]
    return LOGDIR / f"recent-review-{key}.json"


def review_git(*args):
    return subprocess.check_output(["git", "-C", str(WORK), *args], text=True, timeout=15).splitlines()


def review_status(review):
    done = len(review["receipts"])
    pending = review["commits"][done:]
    stalls = review["stalls"]
    return (f"reviewed={done}/{len(review['commits'])} pending={len(pending)} "
            f"next={next(iter(pending), '-')} stalled_rounds={stalls}"
            + f" receipt_failures={review.get('receipt_failures', 0)}"
            + (" WARNING: invalid receipts" if review.get("receipt_failures", 0) >= 2 else ""))


def review_batch(review):
    offset = len(review["receipts"])
    candidates = review["commits"][offset:offset + 8]
    if len(candidates) <= 5 or review.get("receipt_failures"):
        return candidates[:5]
    budget = 1500
    for index, sha in enumerate(candidates):
        stats = review_git("diff-tree", "--root", "--first-parent", "-m", "-r",
                           "--no-commit-id", "--no-renames", "--numstat", sha)
        for row in stats:
            added, removed, _ = row.split("\t", 2)
            if added == "-" or removed == "-":
                return candidates[:max(5, index)]
            budget -= int(added) + int(removed)
            if budget < 0:
                return candidates[:max(5, index)]
    return candidates


def plan_review(number, since):
    capture_recent_gap(since)
    rows = load_recent_backlog()
    if not rows:
        (LOGDIR / f"recent-plan-{number}.json").unlink(missing_ok=True)
        return ""
    start, end, _ = rows[0]
    path = batch_path(start, end)
    head, = review_git("rev-parse", "HEAD")
    if not path.exists():
        # A linked worktree shares shallow boundaries with unrelated refs.
        # Only a truncated first-parent walk compromises this manifest. Git
        # hides the parent at a shallow boundary, but the raw object retains it.
        root = review_git("rev-list", "--first-parent", head)[-1]
        headers = review_git("cat-file", "commit", root)
        if any(line.startswith("parent ") for line in headers[:headers.index("")]):
            raise ValueError("cannot enumerate recent backlog: truncated first-parent history")
        commits = review_git("rev-list", "--reverse", "--first-parent",
                             f"--since-as-filter={start} +0800", f"--until={end} +0800", head)
        save_json(path, dict(start=start, end=end, head=head, commits=commits,
                             receipts={}, rounds={}, stalls=0))
    review = json.loads(path.read_text())
    if list(review["receipts"]) != review["commits"][:len(review["receipts"])]:
        raise ValueError("review receipts are not a contiguous prefix")
    batch = review_batch(review)
    save_json(LOGDIR / f"recent-plan-{number}.json",
              dict(start=start, end=end, head=head, batch=batch, policy="small-diffs"))
    if not batch:
        return f"历史区间 {start} 至 {end} 无剩余提交，主管复核收尾。"
    return (f"历史批次 R{number}（{start} 至 {end}，{review_status(review)}）。先按顺序逐个 git show "
            "以下完整 SHA，再查本轮新改动（截止 " + head + "）。\n" + "\n".join(batch)
            + "\n最终报告在 STATUS 前逐项独占一行，格式 REVIEW <完整SHA> <该提交改动的仓库相对路径> <具体核查点及结论，至少8字>。"
            "仅完整核查后写 REVIEW，抽查写 SAMPLE，未审写 BLOCKED 并说明原因。未完成报 PARTIAL。禁止直接改游标。")


def settle_review(number, task, outcome):
    plan = json.loads((LOGDIR / f"recent-plan-{number}.json").read_text())
    start, end = plan["start"], plan["end"]
    path = batch_path(start, end)
    review = json.loads(path.read_text())
    rounds = review["rounds"]
    if task.name not in rounds:
        receipts = review["receipts"]
        offset = len(receipts)
        batch = plan["batch"]
        # Adopt in-flight fixed-size plans created before deployment.
        expected = (review_batch(review) if plan.get("policy") == "small-diffs"
                    else review["commits"][offset:offset + 5])
        if list(receipts) != review["commits"][:offset] or batch != expected:
            raise ValueError("stale recent review plan")
        report = task / "runner-summary.txt"
        lines = report.read_text().splitlines() if report.exists() else []
        accepted = {}
        if outcome == "ok/DONE":
            for sha in batch:
                entries = [parts for line in lines if (parts := line.split(maxsplit=3))[1:2] == [sha]]
                if len(entries) != 1 or len(entries[0]) != 4:
                    break
                tag, _, filename, finding = entries[0]
                if tag != "REVIEW" or len(finding.strip()) < 8:
                    break
                files = review_git("-c", "core.quotePath=false", "diff-tree", "--root", "--first-parent",
                                   "-m", "--no-commit-id", "-r", "--name-only", sha)
                if filename not in files:
                    break
                accepted[sha] = dict(task=task.name, file=filename, finding=finding)
        # A partial or malformed batch stays assigned in full. A single atomic
        # receipt commits the offset and idempotency key before TSV cleanup.
        complete = len(accepted) == len(batch) and outcome == "ok/DONE"
        if complete:
            receipts.update(accepted)
        if outcome == "ok/DONE":
            review["receipt_failures"] = 0 if complete else review.get("receipt_failures", 0) + 1
        review["stalls"] = 0 if complete else review["stalls"] + 1
        rounds[task.name] = dict(outcome=outcome, complete=complete, batch=batch, head=plan["head"])
        save_json(path, review)
    if len(review["receipts"]) == len(review["commits"]) and rounds[task.name]["complete"]:
        recent_backlog_clear(start, end)
    print(review_status(review))
    return rounds[task.name]["complete"]


def pending_lessons(rows, tasks):
    """Keep gated closures until a reviewed lesson cites them, even after API pagination."""
    path = LOGDIR / "pending-lessons.json"
    pending = set(json.loads(path.read_text())) if path.exists() else set()
    for row in rows:
        number = row["number"]
        if (number in tasks and row["fixed"] and not row["digest"]
                and row["closed"] >= _ts("2026-12-31T00:00:00Z")):
            pending.add(number)
        else:
            pending.discard(number)
    lessons = Path(__file__).with_name("closed-lessons.md").read_text()
    pending.difference_update(map(int, re.findall(r"#(\d+)\b", lessons)))
    if pending or path.exists():
        save_json(path, sorted(pending))
    return sorted(pending)


def brief(axis, since, issues_path=None, now=None):
    now = now or time.time()
    lines = [f"（自动生成 {time.strftime('%m-%d %H:%M')}；分级规则见 issue-format.md「分级」）", filing_line(now)]
    if axis == "recent" and (gap := recent_gap(since, persist=True)):
        lines.append(gap)
    try:
        tasks = task_by_issue()
        rows = [classify(i, tasks) for i in load_issues(issues_path)]
    except Exception as e:  # the round still runs; it just goes without the history
        lines.append(f"- 读不到 issue 历史（{e}），本轮没有反馈数据。")
        return "\n".join(lines), None
    pending = pending_lessons(rows, tasks)
    if pending:
        lines.append(f"- 待维护者归纳的已修问题（共 {len(pending)} 条，见 pending-lessons.json）："
                     + "、".join(f"#{n}" for n in pending[:12]) + "。巡检只读，不改规则。")
    per_lens, noisy, lessons = feedback(rows, now)
    mine = per_lens.get(axis, Counter())
    total = sum(per_lens.values(), Counter())
    lines.append(f"- 近 14 天本范围（{axis}）单独开 {mine['filed']} 条：修了 {mine['fixed']}、判误报/不值得修 "
                 f"{mine['noise']}、仍 open {mine['open']}；全部范围 {total['filed']} 条、误报 {total['noise']}。")
    if lessons:
        lines.append("- 最近被判误报/不值得修（同形态别再提，拿不准先 `gh issue view <N> -R KCNyu/clawock --comments` 看关闭理由）：")
        lines += [f"  - #{r['number']} `{r['area']}/{r['kind']}` {r['title'][9:90]}" for r in lessons]
    if noisy:
        lines.append("- 降权中（这些类别最近被关成误报的不少于修掉的；闸会把其中的 P2 压到 P3，"
                     "带今天真实产物的 P0/P1 不受影响）：" + "、".join(f"{a}/{k}" for a, k in noisy))
    if axis == "recent":
        watch, skipped = regression_watch(rows, since, task_by_issue())
        if watch:
            lines.append("- 回归观察：本窗口的提交碰过这些已修 issue 引用的文件。逐条复跑它当时的判据——"
                         "`forward guard`（GREEN-CHECK）修好后必须是绿的；`原始 repro` 只是当时的复现，"
                         "红不等于代码回归，先确认它断言的是当前行为。只有断言式的红（AssertionError / SystemExit 并打印出说明）"
                         "才是回归候选，照常反证后按 `类型: regression` + `关联: #N` 提；AttributeError/ImportError/找不到文件"
                         "说明判据跟着代码改名过时了，不算回归，顺着新名字看一眼修复还在不在即可。"
                         "若红只来自已发布历史/冻结产物（仓库不改写历史），不要改写它，也不要提报："
                         "`python3 /root/tools/clawock-patrol/patrol_intel.py regress-verdict <N> suppressed --reason '<为什么>'` 记账：")
            lines += watch
        if skipped:
            lines.append("  （已裁定跳过，同一判据不再重复提报：" + "；".join(skipped[:3])
                         + ("…" if len(skipped) > 3 else "") + "）")
    return "\n".join(lines), noisy


def round_yield(task):
    rows = [r for r in triage.read_jsonl(LOGDIR / "filed" / "index.jsonl") if r.get("task") == task]
    parts = [f"{r.get('severity')}#{r.get('number')}" for r in rows if r.get("route") == "issue"]
    digest = sum(r.get("route") == "digest" for r in rows)
    comment = sum(r.get("route") == "comment" for r in rows)
    back = sum(r.get("route") == "candidate" for r in rows)
    if digest:
        parts.append(f"+{digest} digest")
    if comment:
        parts.append(f"+{comment} comment")
    if back:
        parts.append(f"+{back} candidate")
    return " ".join(parts)


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("brief")
    b.add_argument("--axis", required=True)
    b.add_argument("--since", default="")
    b.add_argument("--issues", default=None, help="a saved gh issue list JSON (tests)")
    y = sub.add_parser("round-yield")
    y.add_argument("--task", required=True)
    v = sub.add_parser("regress-verdict")
    v.add_argument("number", type=int, help="the fixed patrol issue whose check is being adjudicated")
    v.add_argument("verdict", choices=["suppressed", "broken", "tracked", "fixed", "reset"])
    v.add_argument("--issue", type=int, dest="linked", default=None,
                   help="the regression issue this check produced (for tracked/suppressed)")
    v.add_argument("--reason", default="", help="why the check cannot prove a new regression")
    r = sub.add_parser("regress-refresh")
    r.add_argument("number", type=int)
    sub.add_parser("regress-status")
    rb = sub.add_parser("recent-backlog")
    rb_sub = rb.add_subparsers(dest="rb_cmd", required=True)
    rb_sub.add_parser("status")
    plan = rb_sub.add_parser("plan")
    plan.add_argument("number", type=int)
    plan.add_argument("since")
    settle = rb_sub.add_parser("settle")
    settle.add_argument("number", type=int)
    settle.add_argument("task", type=Path)
    settle.add_argument("outcome")
    rb_cap = rb_sub.add_parser("capture")
    rb_cap.add_argument("--since", required=True)
    rb_cap.add_argument("--exclude-task", default=None)
    rb_add = rb_sub.add_parser("add")
    rb_add.add_argument("start")
    rb_add.add_argument("end")
    rb_add.add_argument("--note", default="")
    rb_adv = rb_sub.add_parser("advance")
    rb_adv.add_argument("start")
    rb_adv.add_argument("end")
    rb_adv.add_argument("new_start")
    rb_clr = rb_sub.add_parser("clear")
    rb_clr.add_argument("--start", default=None)
    rb_clr.add_argument("--end", default=None)
    args = ap.parse_args(argv)
    if args.cmd == "round-yield":
        print(round_yield(args.task))
        return 0
    if args.cmd == "regress-verdict":
        regress_verdict(args.number, args.verdict, args.linked, args.reason)
        return 0
    if args.cmd == "regress-refresh":
        regress_refresh(args.number)
        return 0
    if args.cmd == "regress-status":
        regress_status()
        return 0
    if args.cmd == "recent-backlog":
        if args.rb_cmd == "plan":
            print(plan_review(args.number, args.since))
            return 0
        if args.rb_cmd == "settle":
            return 0 if settle_review(args.number, args.task, args.outcome) else 3
        if args.rb_cmd == "status":
            rows = load_recent_backlog()
            for start, end, _ in rows:
                path = batch_path(start, end)
                if path.exists():
                    print(start, end, review_status(json.loads(path.read_text())))
            print("\n".join(f"{s}\t{e}\t{n}" for s, e, n in rows) if rows else "(no pending recent backlog)")
        elif args.rb_cmd == "capture":
            gap = capture_recent_gap(args.since, exclude_task=args.exclude_task)
            print(f"{gap[0]}\t{gap[1]}" if gap else "(none)")
        elif args.rb_cmd == "add":
            recent_backlog_add(args.start, args.end, args.note)
            print(f"added\t{args.start}\t{args.end}")
        elif args.rb_cmd == "advance":
            matched, _ = recent_backlog_advance(args.start, args.end, args.new_start)
            if not matched:
                raise SystemExit(f"interval not found: {args.start} .. {args.end}")
            print(f"advanced\t{args.start}\t{args.end}\t{args.new_start}")
        elif args.rb_cmd == "clear":
            removed = recent_backlog_clear(args.start, args.end)
            print(f"cleared\t{removed}")
        return 0
    text, noisy = brief(args.axis, args.since, args.issues)
    try:
        if noisy is None:  # no history this time: keep the last demotions rather than clearing them
            raise OSError
        (LOGDIR / "feedback.json").write_text(json.dumps({"generated": int(time.time()), "noisy": noisy}),
                                              encoding="utf-8")
    except OSError:
        pass
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
