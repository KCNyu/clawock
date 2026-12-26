#!/usr/bin/env python3
"""Model reviewer for the 03:20 dreaming gate.

`review_dreaming.py` is the authority: it is deterministic, hash-bound and fails
closed. It will not approve anything by itself — that was the missing half, so every
night since 2026-11-08 produced approved=0. This script reads the same private
candidates and writes the receipt the gate already understands.

It can only make the gate stricter, never looser:

  * a candidate the deterministic rules reject is never sent to the model;
  * a receipt is bound to the exact candidate SHA256;
  * the model's conclusion is re-screened with the same contamination rules and a
    malformed/unsafe conclusion is dropped, leaving the candidate pending;
  * a source is still accepted at most once (the gate re-checks this);
  * every receipt says `llm:<model>`; a model outage writes nothing.

The model sees public-source candidate text and existing public topic descriptions,
not the private store.
"""
from __future__ import annotations

import argparse
import fcntl
from datetime import date
import json
import os
from pathlib import Path
import sys

HOST = Path(__file__).resolve().parent
sys.path.insert(0, str(HOST))
sys.path.insert(0, str(HOST / "shared-memory" / "scripts"))

import promote_dreaming as promotion  # noqa: E402
import review_dreaming as gate  # noqa: E402
import llm_json  # noqa: E402
import candidate_pool  # noqa: E402
from memory import lifecycle, split_frontmatter, topic_files  # noqa: E402

DEFAULT_STORE = Path(os.environ.get("SHARED_MEMORY_DIR", "~/.shared-memory")).expanduser()
SCOPES = ("engineering", "investment", "persona", "memory")
SALIENCE = ("high", "normal")


class ReviewError(RuntimeError):
    pass


def _line_order(key: str) -> tuple[int, int, str]:
    parts = key.rsplit(":", 2)
    if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
        return int(parts[1]), int(parts[2]), key
    return 0, 0, key


def load_candidates(workspace: Path, store: Path) -> tuple[list[dict], list[dict]]:
    memory, candidates, approvals, rejections, _legacy = promotion.load_inputs(workspace)
    known = promotion.review_context(promotion.existing_promotions(store))
    pooled = (workspace / candidate_pool.MARKER).is_file()
    _, report = gate.review(memory + "\n" + known, candidates, approvals,
                            pooled=pooled, rejections=rejections)
    by_source: dict[str, list[dict]] = {}
    for entry in report:
        if entry["decision"] != "pending":
            continue
        by_source.setdefault(entry["source"], []).append(entry)
    for rows in by_source.values():
        rows.sort(key=lambda entry: (entry["nominated_on"], _line_order(entry["key"])))
    ordered_sources = sorted(
        by_source,
        key=lambda src: (by_source[src][0]["nominated_on"], src),
    )
    # Interleave round-robin across sources so a truncated batch covers every
    # eligible source first, while still letting one batch review multiple
    # candidates from the same source instead of draining 1 candidate per night.
    pending: list[dict] = []
    index = 0
    while True:
        added = False
        for src in ordered_sources:
            rows = by_source[src]
            if index < len(rows):
                pending.append(rows[index])
                added = True
        if not added:
            break
        index += 1
    return pending, report


def topic_catalogue(store: Path) -> str:
    rows = []
    if not store.is_dir():
        return ""
    for path in sorted(topic_files(store)):
        if path.name == "MEMORY.md":
            continue
        parsed = split_frontmatter(path.read_text(encoding="utf-8"))
        if parsed is None:
            continue
        fields, meta, _ = parsed
        description = fields.get("description", "")
        if description and meta.get("publish") == "public" and lifecycle(fields, meta) == "active":
            rows.append(f"- {path.stem}: {description[:180]}")
    return "\n".join(rows[:80])


def prompt_for(entries: list[dict], catalogue: str) -> str:
    payload = [{"key": entry["key"], "source": entry["source"],
                "text": entry["text"][:900]} for entry in entries]
    return f"""你是 Rick 的 dreaming 审阅者。下面是 03:00 dreaming 产出的候选结论。每条都来自公开工作区里的简报/日记；确定性过滤器已经拒绝了含 HTML、价格/仓位、日期、路径或任务元数据的条目。现在只判断：它是否包含一条**跨日期可复用、会改变未来行为**的结论。

通过的标准：
- 是一条规则、偏好、定义或可复用教训，不是某一天的行情/判断/流水账；
- 去掉日期和上下文后仍然自足；
- 不与现有 topic 重复；
- 不包含价格、仓位动作、HTML、文件路径、task/session id。
- 公共投影只收跨日期、跨标的的耐久结论；单一持仓、事件、操作阈值保持 private，不按股票/公司分节，不复制配置参数。
- 同一个 source 文件最多只能 approve 1 条；若同一 source 有多条可复用候选，只 approve 最好的一条（可综合该文件的教训写成一条自足结论），同源其余条填 decision="reject"。

先做去重：如果某个现有 topic 的 description 已经覆盖同一条规则（措辞可以不同），
decision=reject，covered_by 填那个 slug；没有覆盖才 covered_by=null。

拒绝掉：一次性任务、当天的市场判断、某次运行的状态、含糊的口号、只是在复述简报。

现有 public topic：
{catalogue or '(none)'}

候选（JSON）：
{json.dumps(payload, ensure_ascii=False)}

来源直接支持结论才填证据等级 B，推断填 C。只输出一个 JSON 数组，每个候选一个对象，顺序不限：
[{{"key":"...", "decision":"approve|reject", "covered_by":null, "conclusion":"一行中文结论，<=200字，不含日期/价格/路径/HTML", "scope":"engineering|investment|persona|memory", "salience":"high|normal", "evidence_grade":"B|C", "reason":"一句话说明为什么可复用"}}]
不要输出 Markdown。"""


def validate(reply, entries: list[dict], *, pooled=False, excluded: set[str] | None = None) -> dict[str, dict]:
    if not isinstance(reply, list):
        raise ReviewError("model reply is not an array")
    by_key = {entry["key"]: entry for entry in entries}
    excluded = excluded or set()
    accepted: dict[str, dict] = {}
    accepted_sources: set[str] = set()
    screen = candidate_pool.hard_reasons if pooled else gate.reasons
    for item in reply:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "")
        entry = by_key.get(key)
        if entry is None or key in accepted or key in excluded or entry["source"] in accepted_sources:
            continue
        covered = item.get("covered_by")
        if isinstance(covered, str) and covered.strip():
            # The model's own duplicate call wins; never promote over it, even if
            # the slug it named is not in the truncated catalogue.
            continue
        if str(item.get("decision")).lower() != "approve":
            continue
        conclusion = str(item.get("conclusion") or "").strip()
        reason = str(item.get("reason") or "").strip()
        scope = str(item.get("scope") or "").lower()
        salience = str(item.get("salience") or "normal").lower()
        if (not conclusion or len(conclusion) > 240 or "\n" in conclusion
                or screen(conclusion) or "<!--" in conclusion
                or conclusion.startswith("#") or "`clawock" in conclusion):
            continue
        if scope not in SCOPES or salience not in SALIENCE or not reason:
            continue
        accepted_sources.add(entry["source"])
        accepted[key] = {
            "sha256": entry["sha256"],
            "reviewer": f"llm:{llm_json.model()}",
            "reviewed_on": date.today().isoformat(),
            "rationale": reason[:300],
            "durable": True,
            "conclusion": conclusion,
            "scope": scope,
            "salience": salience,
        }
        if pooled:
            accepted[key]["evidence_grade"] = (
                "B" if item.get("evidence_grade") == "B" else "C")
            accepted[key]["bindings"] = item.get("bindings") or []
    return accepted


def rejected_receipts(reply: list, entries: list[dict]) -> dict[str, dict]:
    """Remember explicit model rejections, never missing or invalid answers.

    Otherwise the first rejected candidate for a source (or the first full batch)
    is selected again forever. A changed candidate has a different hash and can
    be reviewed again; a model outage or malformed approval remains retryable.
    """
    by_key = {entry["key"]: entry for entry in entries}
    rejected = {}
    for item in reply:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "")
        entry = by_key.get(key)
        covered = item.get("covered_by")
        duplicate = isinstance(covered, str) and bool(covered.strip())
        if entry is None or (str(item.get("decision")).lower() != "reject" and not duplicate):
            continue
        reason = str(item.get("reason") or "").strip()
        if not reason:
            continue
        rejected[key] = {"sha256": entry["sha256"], "reviewer": f"llm:{llm_json.model()}",
                         "reviewed_on": date.today().isoformat(), "rationale": reason[:300],
                         "covered_by": covered if duplicate else None}
    return rejected


def write_approvals(path: Path, approvals: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(json.dumps(approvals, ensure_ascii=False, indent=2) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--store", type=Path, default=DEFAULT_STORE)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--check", action="store_true", help="report only; write no receipts")
    parser.add_argument("--llm-response", type=Path, help="read one fake model reply (tests)")
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    store = args.store.expanduser().resolve()
    if args.check and not args.llm_response:
        pending, report = load_candidates(workspace, store)
        print(json.dumps({"pending": sum(row["decision"] == "pending" for row in report),
                          "eligible_sources": len({entry["source"] for entry in pending}), "sent": 0}))
        return 0
    with (workspace / "memory/.dreams/promotion-review.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return run(args, workspace, store)


def run(args, workspace, store):
    approvals_path = workspace / "memory/.dreams/promotion-approvals.json"
    approvals = json.loads(approvals_path.read_text(encoding="utf-8")) if approvals_path.exists() else {}
    if not isinstance(approvals, dict):
        raise ReviewError("promotion-approvals.json must be an object")
    rejections_path = workspace / "memory/.dreams/promotion-rejections.json"
    rejections = json.loads(rejections_path.read_text(encoding="utf-8")) if rejections_path.exists() else {}
    if not isinstance(rejections, dict):
        raise ReviewError("promotion-rejections.json must be an object")
    pending, report = load_candidates(workspace, store)
    chosen = pending[:max(0, args.limit)]
    pooled = (workspace / candidate_pool.MARKER).is_file()
    if pooled and not args.check:
        for entry in chosen:
            with candidate_pool.open_candidate(store, entry["text"]) as candidate:
                candidate_pool.record_source(
                    candidate, source="ranking", grade="B", source_sha256=entry["sha256"],
                    review_sha256="", reviewer="", requested="pending")
    summary = {"pending": len(pending),
               "eligible_sources": len({entry["source"] for entry in pending}),
               "sent": len(chosen), "approved": 0, "rejected": 0,
               "already_approved": sum(1 for entry in report if entry["decision"] == "approved")}
    if not chosen:
        print(json.dumps({**summary, "decisions": []}, ensure_ascii=False))
        return 0
    catalogue = topic_catalogue(store)
    text = (args.llm_response.read_text(encoding="utf-8") if args.llm_response
            else llm_json.run_model(prompt_for(chosen, catalogue)))
    reply = llm_json.extract_json(text)
    if not isinstance(reply, list):
        raise ReviewError("model reply is not an array")
    rejected = rejected_receipts(reply, chosen)
    # A rejection wins over an approval, including a conflicting model reply.
    accepted = validate(reply, chosen, pooled=pooled, excluded=set(rejected))
    if pooled:
        for receipt in accepted.values():
            receipt["response_sha256"] = candidate_pool.sha256(text.encode())
    accepted_sources = {entry["source"] for entry in chosen if entry["key"] in accepted}
    # Siblings from an accepted source are deterministically closed by
    # review_dreaming.py (`source_already_accepted`) once the approval lands.
    closed = set(accepted) | set(rejected) | {
        entry["key"] for entry in chosen if entry["source"] in accepted_sources
    }
    summary["approved"] = len(accepted)
    summary["rejected"] = len(rejected)
    summary["unanswered"] = len(chosen) - len(closed)
    if args.check:
        print(json.dumps({**summary, "decisions": [
            {"key": key, "conclusion": value["conclusion"], "scope": value["scope"],
             "salience": value["salience"]} for key, value in accepted.items()]}, ensure_ascii=False))
        return 0
    if accepted:
        approvals.update(accepted)
        write_approvals(approvals_path, approvals)
    if rejected:
        if pooled:
            for entry in chosen:
                if entry["key"] not in rejected:
                    continue
                with candidate_pool.open_candidate(store, entry["text"]) as candidate:
                    candidate_pool.record_source(
                        candidate, source="ranking", grade="B", source_sha256=entry["sha256"],
                        review_sha256=candidate_pool.sha256(text.encode()),
                        reviewer=f"llm:{llm_json.model()}", requested="archive")
                    if not candidate["result"]:
                        candidate["result"] = {"outlet": "archive"}
        rejections.update(rejected)
        write_approvals(rejections_path, rejections)
    print(json.dumps({**summary, "keys": sorted(accepted)}, ensure_ascii=False))
    return int(summary["unanswered"] > 0)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ReviewError, llm_json.LLMError, OSError, ValueError, promotion.PromotionError) as exc:
        print(f"review_dreaming_llm: {exc}", file=sys.stderr)
        raise SystemExit(1)
