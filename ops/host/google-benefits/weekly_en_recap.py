#!/usr/bin/env python3
"""Low-commitment pilot: generate English summary drafts of public weekly reviews via Vertex AI.

Strictly reads published public weekly reviews from the `data-plane` git branch
(e.g. `origin/data-plane:memory/weekly/2026-W47.md`) — never private runtime
`memory/`, ledgers, or credentials — and writes Jekyll-compatible English draft
files to `logs/weekly-en-drafts/` without touching the live Chinese website.

Inherits all fail-closed Vertex AI guardrails from `vertex_public_batch.py`:
  1. Defaults to dry-run; requires explicit `--execute` to call Vertex AI.
  2. Verifies billing account binding (`016A15-562508-EC0FC6`) before executing.
  3. Enforces per-run `--max-usd` cap (default $0.10, ceiling $2.00) and
     `--latest` cap (<= 4 weeks per run).
  4. Defaults to `gemini-3.5-flash` with `--thinking-budget 0` so thinking
     tokens cannot silently starve candidate output or inflate cost.
  5. Idempotently skips weeks whose `source_sha256` matches an existing draft
     unless `--force` is specified.
  6. Validates generated drafts fail-closed (finishReason=STOP, 4 required H2
     headings, zero CJK/LaTeX/preamble leakage, word bounds, source ticker
     coverage) before atomically writing to disk.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_GIT_REF = "origin/data-plane"
DEFAULT_OUTPUT_DIR = ROOT / "logs" / "weekly-en-drafts"
DEFAULT_MODEL = "gemini-3.5-flash"
DEFAULT_THINKING_BUDGET = 0
DEFAULT_MAX_OUTPUT_TOKENS = 2048
DEFAULT_MAX_USD = 0.10
MAX_LATEST_WEEKS = 4
SITE_WEEKLY_BASE_URL = "https://kcnyu.github.io/clawock/memory/weekly"

WEEK_ID_RE = re.compile(r"^\d{4}-W\d{2}$")
WEEK_FILE_RE = re.compile(r"^memory/weekly/(\d{4}-W\d{2})\.md$")
CJK_RE = re.compile(r"[\u4e00-\u9fff（）【】《》「」『』]")
LATEX_MATH_RE = re.compile(r"\$[^$\n]*\\[A-Za-z]+[^$\n]*\$|\\(?:beta|alpha|sigma|Delta)\b")
PREAMBLE_RE = re.compile(r"^(?:here is|below is|sure[,!]|certainly[,!]|summary:)", re.IGNORECASE)
TICKER_RE = re.compile(r"\b(?:0\d{4}|[A-Z]{3,5})\b")
TICKER_STOPWORDS = frozenset(
    {
        "NAV",
        "USD",
        "HKD",
        "RMB",
        "CNY",
        "EWMA",
        "MAX",
        "VOL",
        "VAR",
        "BETA",
        "TECH",
        "AI",
        "ETF",
        "API",
        "HTTP",
        "HTTPS",
        "WIN",
        "LOSS",
        "PLAN",
        "HKT",
        "UTC",
        "PDF",
        "CSV",
        "JSON",
        "HTML",
        "CSS",
    }
)

REQUIRED_HEADINGS = (
    "## 1. NAV & Performance",
    "## 2. Decisions & Execution Gaps",
    "## 3. Risk Profile",
    "## 4. Next Week Watchlist",
)

MIN_DRAFT_WORDS = 120
MAX_DRAFT_WORDS = 850


def _load_vertex_batch():
    helper_path = Path(__file__).resolve().with_name("vertex_public_batch.py")
    spec = importlib.util.spec_from_file_location("vertex_public_batch", helper_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load vertex_public_batch at {helper_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_VPB = _load_vertex_batch()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def validate_week_id(week_id: str) -> str:
    cleaned = week_id.strip()
    if not WEEK_ID_RE.fullmatch(cleaned):
        raise ValueError(f"invalid week ID {week_id!r}; expected YYYY-WNN (e.g. 2026-W47)")
    return cleaned


def _git_output(repo: Path, *args: str, timeout: int = 15) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if res.returncode != 0:
        detail = (res.stderr or res.stdout or "").strip()
        raise RuntimeError(f"git {' '.join(args)} failed in {repo}: {detail}")
    return res.stdout


def list_public_weeks(repo: Path, *, git_ref: str = DEFAULT_GIT_REF) -> list[str]:
    """List published public weekly review IDs strictly from `git_ref` (newest last)."""
    # Prefer the verified brief-archive index when present on data-plane.
    res = subprocess.run(
        ["git", "-C", str(repo), "show", f"{git_ref}:assets/data/brief-archive.json"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    weeks: set[str] = set()
    if res.returncode == 0 and res.stdout.strip():
        try:
            payload = json.loads(res.stdout)
            files = payload.get("files") if isinstance(payload, dict) else None
            if isinstance(files, dict):
                for key in files:
                    m = WEEK_FILE_RE.fullmatch(str(key))
                    if m:
                        weeks.add(m.group(1))
        except ValueError:
            pass
    if not weeks:
        out = _git_output(repo, "ls-tree", "--name-only", git_ref, "memory/weekly/")
        for line in out.splitlines():
            m = WEEK_FILE_RE.fullmatch(line.strip())
            if m:
                weeks.add(m.group(1))
    return sorted(weeks)


def read_public_weekly_from_git(repo: Path, week_id: str, *, git_ref: str = DEFAULT_GIT_REF) -> str:
    """Read a published weekly Markdown file strictly from `git_ref`."""
    wid = validate_week_id(week_id)
    text = _git_output(repo, "show", f"{git_ref}:memory/weekly/{wid}.md")
    return _VPB.sanitize_public_text(text)


def read_public_weekly_from_file(path: Path) -> tuple[str, str]:
    """Read a public weekly file explicitly passed via --input (refuses symlinks & private paths)."""
    if path.is_symlink():
        raise ValueError(f"refusing symlink input {path} (read published data-plane copies only)")
    _VPB.check_public_input_path(path)
    resolved_str = str(path.resolve())
    if "/.local/share/clawock/runtime/" in resolved_str:
        raise ValueError(f"refusing runtime path {path} (only public data-plane weekly files allowed)")
    m = re.fullmatch(r"(\d{4}-W\d{2})\.md", path.name)
    if not m:
        raise ValueError(f"expected filename YYYY-WNN.md, got {path.name!r}")
    return m.group(1), _VPB.sanitize_public_text(path.read_text(encoding="utf-8"))


def build_weekly_en_recap_prompt(week_id: str, source_markdown: str) -> str:
    wid = validate_week_id(week_id)
    clean_source = _VPB.sanitize_public_text(source_markdown)
    return (
        f"Write a concise English executive digest of clawock's public Chinese weekly portfolio review ({wid}) "
        "for software engineers and quant-minded readers.\n"
        "Strict format rules:\n"
        "- Output ONLY clean GitHub-Flavored Markdown starting immediately with `## 1. NAV & Performance`.\n"
        "- Do NOT include any conversational preamble (e.g. 'Here is...'), code fences, or LaTeX math (write `beta`, never `$\\beta$`).\n"
        "- Write 100% in English with ASCII punctuation: translate Chinese labels such as 美元 -> USD (or `$`), "
        "港元 -> HKD (or `HK$`), 两倍腿 -> 2x leveraged, 恒科 -> Hang Seng Tech, and NEVER output Chinese characters or full-width parentheses `（）`.\n"
        "- Use exactly these four H2 headings in order, with 2 to 4 concise bullet points under each heading (target 240–360 words total):\n"
        "  ## 1. NAV & Performance\n"
        "  ## 2. Decisions & Execution Gaps\n"
        "  ## 3. Risk Profile\n"
        "  ## 4. Next Week Watchlist\n"
        "Strict accuracy rules:\n"
        "- Use only facts present in the source. For a backfill, separate the NAV window from the dated risk snapshot and preserve the capital-flow caveat. Do not infer trades, causes or returns.\n"
        "- Cite headline metrics (total & US/HK leg NAV change, top contributors/detractors, decision counts & unexecuted trades, portfolio risk & concentration, top watchlist triggers) rather than copying every sub-table row.\n"
        "- Copy every ticker symbol, ISO date (YYYY-MM-DD), share count, threshold, and number strictly verbatim from the source; never swap tickers or currencies.\n"
        "- Preserve negative/loss outcomes, unexecuted orders, and data caveats plainly; zero hype or investment advice.\n\n"
        f"Source ({wid}):\n{clean_source}"
    )


def extract_source_tickers(source_markdown: str, *, limit: int = 6) -> list[str]:
    counts = Counter(
        tok for tok in TICKER_RE.findall(source_markdown) if tok not in TICKER_STOPWORDS
    )
    return [tok for tok, _ in counts.most_common(limit)]


def validate_recap_draft(
    body: str,
    *,
    source_markdown: str,
    finish_reason: str | None = "STOP",
) -> list[str]:
    """Return a list of quality-gate violations (empty list means valid)."""
    issues: list[str] = []
    text = body.strip()
    if finish_reason is not None and finish_reason != "STOP":
        issues.append(f"non-STOP finish_reason={finish_reason!r} (likely truncated)")
    if not text:
        return issues + ["generated draft is empty"]
    try:
        _VPB.sanitize_public_text(text)
    except ValueError as exc:
        issues.append(str(exc))
    if PREAMBLE_RE.match(text):
        issues.append("draft starts with conversational preamble")
    if "```" in text:
        issues.append("draft contains Markdown code fence")
    if not text.startswith(REQUIRED_HEADINGS[0]):
        issues.append(f"draft must start directly with {REQUIRED_HEADINGS[0]!r}")
    last_idx = -1
    for heading in REQUIRED_HEADINGS:
        idx = text.find(heading)
        if idx < 0:
            issues.append(f"missing required heading {heading!r}")
        elif idx < last_idx:
            issues.append(f"heading out of order: {heading!r}")
        else:
            last_idx = idx
    cjk_hits = CJK_RE.findall(text)
    if cjk_hits:
        sample = "".join(dict.fromkeys(cjk_hits))[:12]
        issues.append(f"leaked CJK/full-width characters: {sample!r}")
    if LATEX_MATH_RE.search(text):
        issues.append("leaked LaTeX math syntax")
    words = len(text.split())
    if words < MIN_DRAFT_WORDS:
        issues.append(f"draft too short ({words} words < {MIN_DRAFT_WORDS})")
    elif words > MAX_DRAFT_WORDS:
        issues.append(f"draft too long ({words} words > {MAX_DRAFT_WORDS})")
    top_tickers = extract_source_tickers(source_markdown, limit=6)
    if len(top_tickers) >= 2:
        matched = [t for t in top_tickers if re.search(rf"\b{re.escape(t)}\b", text)]
        required_hits = max(2, len(top_tickers) // 2)
        if len(matched) < required_hits:
            issues.append(
                f"low source ticker coverage: matched {matched} of top {top_tickers}"
            )
    return issues


def read_existing_source_sha(draft_path: Path) -> str | None:
    if not draft_path.is_file():
        return None
    text = draft_path.read_text(encoding="utf-8")
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        return None
    head = text[4:].split("\n---\n", 1)[0]
    for line in head.splitlines():
        if line.startswith("source_sha256:"):
            return line.split(":", 1)[1].strip().strip('"').strip("'")
    return None


def render_draft_document(
    *,
    week_id: str,
    body: str,
    source_sha256: str,
    source_ref: str,
    model: str,
    generated_at_utc: str,
) -> str:
    wid = validate_week_id(week_id)
    source_url = f"{SITE_WEEKLY_BASE_URL}/{wid}.html"
    front_matter = "\n".join(
        [
            "---",
            "layout: default",
            "lang: en",
            f'title: "Weekly Review Summary (EN) · {wid}"',
            f"source_week: {wid}",
            f"source_sha256: {source_sha256}",
            f'source_ref: "{source_ref}"',
            f'source_url: "{source_url}"',
            f'generated_at_utc: "{generated_at_utc}"',
            f'model: "{model}"',
            "status: draft",
            "---",
        ]
    )
    header = (
        f"# {wid} Weekly Portfolio Recap (English Draft)\n\n"
        f"> Automated English summary draft generated from the public Chinese weekly review "
        f"([{wid}]({source_url})) via Vertex AI (`{model}`). "
        f"Draft only — verify numbers against the original Chinese record before any publication.\n"
    )
    return f"{front_matter}\n\n{header}\n{body.strip()}\n"


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT, help="Git checkout containing data-plane ref")
    parser.add_argument("--git-ref", default=DEFAULT_GIT_REF, help="Public data-plane git ref")
    parser.add_argument("--week", action="append", default=[], help="Specific week ID (YYYY-WNN); repeatable")
    parser.add_argument("--latest", type=int, default=1, help=f"Latest N public weeks when --week/--input omitted (1..{MAX_LATEST_WEEKS})")
    parser.add_argument("--input", type=Path, default=None, help="Optional single public YYYY-WNN.md file (refuses symlinks/private paths)")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Draft output directory (default: logs/weekly-en-drafts)")
    parser.add_argument("--ledger-out", type=Path, default=None, help="JSONL spend ledger path (default: <output-dir>/spend-ledger.jsonl)")
    parser.add_argument("--project", default=_VPB.DEFAULT_PROJECT)
    parser.add_argument("--expected-billing-account", default=_VPB.DEFAULT_BILLING_ACCOUNT)
    parser.add_argument("--quota-project", default=_VPB.DEFAULT_QUOTA_PROJECT)
    parser.add_argument("--location", default=_VPB.DEFAULT_LOCATION)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--thinking-budget", type=int, default=DEFAULT_THINKING_BUDGET)
    parser.add_argument("--max-output-tokens", type=int, default=DEFAULT_MAX_OUTPUT_TOKENS)
    parser.add_argument("--max-usd", type=float, default=DEFAULT_MAX_USD)
    parser.add_argument("--task-kind", default="public-weekly-en-recap", help="Caller label; 'patrol' is refused")
    parser.add_argument("--force", action="store_true", help="Regenerate even if source_sha256 matches existing draft")
    parser.add_argument("--execute", action="store_true", help="Actually invoke Vertex AI and write draft files (default is dry-run)")
    args = parser.parse_args(argv)

    if args.task_kind.strip().lower() in ("patrol", "clawock-patrol"):
        parser.error("clawock-patrol must stay on the opencode free pool and must not call Vertex AI")
    if args.max_usd <= 0 or args.max_usd > _VPB.MAX_USD_HARD_CEILING:
        parser.error(f"--max-usd must be in (0, {_VPB.MAX_USD_HARD_CEILING}]")
    if args.max_output_tokens < 1 or args.max_output_tokens > _VPB.MAX_OUTPUT_TOKENS_HARD_CAP:
        parser.error(f"--max-output-tokens must be between 1 and {_VPB.MAX_OUTPUT_TOKENS_HARD_CAP}")
    if args.thinking_budget < 0:
        parser.error("--thinking-budget must be >= 0")
    if args.latest < 1 or args.latest > MAX_LATEST_WEEKS:
        parser.error(f"--latest must be between 1 and {MAX_LATEST_WEEKS}")
    if args.input is not None and args.week:
        parser.error("--input and --week are mutually exclusive")

    # Resolve public source items strictly from data-plane (or verified public file).
    sources: list[dict] = []
    if args.input is not None:
        wid, text = read_public_weekly_from_file(args.input)
        sources.append({"week": wid, "source_ref": str(args.input), "text": text})
    else:
        if args.week:
            selected_weeks = [validate_week_id(w) for w in args.week]
            if len(selected_weeks) > MAX_LATEST_WEEKS:
                parser.error(f"at most {MAX_LATEST_WEEKS} weeks per run")
        else:
            all_weeks = list_public_weeks(args.repo, git_ref=args.git_ref)
            if not all_weeks:
                raise RuntimeError(f"no public weekly reviews found on {args.git_ref}")
            selected_weeks = all_weeks[-args.latest :]
        for wid in selected_weeks:
            text = read_public_weekly_from_git(args.repo, wid, git_ref=args.git_ref)
            sources.append({"week": wid, "source_ref": args.git_ref, "text": text})

    plan_items: list[dict] = []
    prompts_to_run: list[str] = []
    for src in sources:
        wid = src["week"]
        digest = sha256_text(src["text"])
        draft_path = args.output_dir / f"{wid}.en.md"
        existing_sha = read_existing_source_sha(draft_path)
        unchanged = (existing_sha == digest) and not args.force
        prompt = build_weekly_en_recap_prompt(wid, src["text"])
        if not unchanged:
            prompts_to_run.append(prompt)
        plan_items.append(
            {
                "week": wid,
                "source_ref": src["source_ref"],
                "source_sha256": digest,
                "source_bytes": len(src["text"].encode("utf-8")),
                "draft_path": str(draft_path),
                "skipped_unchanged": unchanged,
                "prompt": prompt,
                "source_text": src["text"],
            }
        )

    est = (
        _VPB.estimate_worst_case_run_usd(
            prompts_to_run,
            model=args.model,
            max_output_tokens=args.max_output_tokens,
        )
        if prompts_to_run
        else {
            "estimated_input_tokens": 0,
            "worst_case_output_tokens": 0,
            "worst_case_usd": 0.0,
            "worst_case_hkd": 0.0,
        }
    )
    if est["worst_case_usd"] > args.max_usd:
        raise RuntimeError(
            f"refusing run: worst-case cost ${est['worst_case_usd']:.6f} exceeds --max-usd ${args.max_usd:.4f}"
        )

    if not args.execute:
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "project": args.project,
                    "expected_billing_account": args.expected_billing_account,
                    "model": args.model,
                    "thinking_budget": args.thinking_budget,
                    "max_output_tokens": args.max_output_tokens,
                    "max_usd": args.max_usd,
                    "output_dir": str(args.output_dir),
                    "weeks_selected": len(plan_items),
                    "weeks_to_generate": len(prompts_to_run),
                    **est,
                    "items": [
                        {
                            "week": it["week"],
                            "source_ref": it["source_ref"],
                            "source_sha256": it["source_sha256"],
                            "source_bytes": it["source_bytes"],
                            "draft_path": it["draft_path"],
                            "skipped_unchanged": it["skipped_unchanged"],
                        }
                        for it in plan_items
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    ledger_path = args.ledger_out or (args.output_dir / "spend-ledger.jsonl")
    token = None
    if prompts_to_run:
        token = _VPB._REST.refresh_access_token()
        _VPB.verify_credit_project_billing(
            args.project,
            expected_billing_account=args.expected_billing_account,
            quota_project=args.quota_project,
            token=token,
        )

    total_in = 0
    total_cand = 0
    total_thought = 0
    total_usd = 0.0
    results = []

    for it in plan_items:
        wid = it["week"]
        if it["skipped_unchanged"]:
            results.append(
                {
                    "week": wid,
                    "status": "skipped_unchanged",
                    "draft_path": it["draft_path"],
                    "source_sha256": it["source_sha256"],
                    "est_usd": 0.0,
                }
            )
            continue

        res = _VPB.vertex_generate_text(
            it["prompt"],
            project=args.project,
            location=args.location,
            model=args.model,
            max_output_tokens=args.max_output_tokens,
            temperature=0.1,
            thinking_budget=args.thinking_budget,
            token=token,
            timeout=60,
        )
        usage = res["usage"]
        in_tok = int(usage.get("promptTokenCount") or 0)
        cand_tok = int(res.get("candidates_tokens") or usage.get("candidatesTokenCount") or 0)
        thought_tok = int(res.get("thoughts_tokens") or usage.get("thoughtsTokenCount") or 0)
        total_in += in_tok
        total_cand += cand_tok
        total_thought += thought_tok
        total_usd += float(res["est_usd"])

        now_iso = datetime.now(timezone.utc).isoformat()
        _VPB.append_ledger(
            ledger_path,
            {
                "timestamp_utc": now_iso,
                "project": args.project,
                "billing_account": args.expected_billing_account,
                "cmd": f"weekly-en-recap:{wid}",
                "model": res["model"],
                "thinking_budget": args.thinking_budget,
                "finish_reason": res.get("finish_reason"),
                "prompt_tokens": in_tok,
                "candidates_tokens": cand_tok,
                "thoughts_tokens": thought_tok,
                "output_tokens": cand_tok + thought_tok,
                "est_usd": res["est_usd"],
                "est_hkd": res["est_hkd"],
            },
        )

        issues = validate_recap_draft(
            res["text"],
            source_markdown=it["source_text"],
            finish_reason=res.get("finish_reason"),
        )
        if issues:
            raise RuntimeError(
                f"quality gate rejected {wid} English recap draft: {'; '.join(issues)}"
            )

        doc = render_draft_document(
            week_id=wid,
            body=res["text"],
            source_sha256=it["source_sha256"],
            source_ref=it["source_ref"],
            model=res["model"],
            generated_at_utc=now_iso,
        )
        atomic_write_text(Path(it["draft_path"]), doc)
        results.append(
            {
                "week": wid,
                "status": "written",
                "draft_path": it["draft_path"],
                "source_sha256": it["source_sha256"],
                "model": res["model"],
                "finish_reason": res.get("finish_reason"),
                "words": len(res["text"].split()),
                "prompt_tokens": in_tok,
                "candidates_tokens": cand_tok,
                "thoughts_tokens": thought_tok,
                "est_usd": res["est_usd"],
                "est_hkd": res["est_hkd"],
            }
        )

    print(
        json.dumps(
            {
                "dry_run": False,
                "project": args.project,
                "billing_account": args.expected_billing_account,
                "model": args.model,
                "thinking_budget": args.thinking_budget,
                "ledger_out": str(ledger_path),
                "total_prompt_tokens": total_in,
                "total_candidates_tokens": total_cand,
                "total_thoughts_tokens": total_thought,
                "est_usd": round(total_usd, 6),
                "est_hkd": round(total_usd * _VPB.HKD_PER_USD_APPROX, 5),
                "results": results,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError) as exc:
        print(f"weekly_en_recap: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
