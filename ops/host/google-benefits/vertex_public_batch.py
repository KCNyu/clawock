#!/usr/bin/env python3
"""Guarded Vertex AI batch helper for public clawock content using monthly GCP credits.

Designed for non-patrol, strictly public workflows (e.g., translating published
Chinese weekly reviews/briefs into concise English digests, SEO metadata drafts,
public news/doc tagging) on the credit-backed Vertex AI project
(`gen-lang-client-0373464573`, billing account `016A15-562508-EC0FC6`).

Hard guardrails (all fail-closed):
  1. Never used for `clawock-patrol` (patrol stays on the opencode free pool).
  2. Never sends private/sensitive paths or credential-like tokens.
  3. Defaults to dry-run (cost estimate only); requires explicit `--execute` to call Vertex AI.
  4. Verifies target project is linked to the expected billing account before executing.
  5. Enforces hard per-run caps (`--max-usd` default $0.50 / ceiling $2.00,
     `--max-items` ceiling 50, `--max-output-tokens` ceiling 4096).
  6. Uses OAuth ADC via pure-Python REST (zero static API keys, zero gcloud SDK required).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
import math
from pathlib import Path
import re
import sys

_CHECKOUT = Path(__file__).resolve().parents[3]
DEFAULT_PROJECT = "gen-lang-client-0373464573"
DEFAULT_BILLING_ACCOUNT = "016A15-562508-EC0FC6"
DEFAULT_QUOTA_PROJECT = "clawock"
DEFAULT_LOCATION = "global"
DEFAULT_MODEL = "gemini-3.5-flash-lite"

MAX_ITEMS_HARD_CAP = 50
MAX_OUTPUT_TOKENS_HARD_CAP = 4096
DEFAULT_MAX_USD = 0.50
MAX_USD_HARD_CEILING = 2.00
HKD_PER_USD_APPROX = 7.84

# https://cloud.google.com/vertex-ai/generative-ai/pricing (global standard, 2026-12-30)
# Conservative list rates (USD per 1M tokens: input, output).
MODEL_RATES_USD_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.5-flash": (1.50, 9.00),
    "gemini-3.8-flash": (1.50, 7.50),
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-3.1-pro": (2.00, 12.00),
}
FALLBACK_RATE_USD_PER_1M = (4.00, 20.00)

PRIVATE_PATH_PATTERNS = (
    re.compile(r"(?:^|/)\.shared-memory(?:/|$)"),
    re.compile(r"(?:^|/)portfolio\.json$"),
    re.compile(r"(?:^|/)decisions\.jsonl$"),
    re.compile(r"(?:^|/)proposals\.jsonl$"),
    re.compile(r"(?:^|/)runtime/memory(?:/|$)"),
    re.compile(r"(?:^|/)\.credentials(?:\.|$)"),
    re.compile(r"(?:^|/)\.env(?:\.|$)"),
    re.compile(r"(?:^|/)notify\.env$"),
    re.compile(r"(?:^|/)limits\.env$"),
    re.compile(r"(?:^|/)openclaw\.json$"),
    re.compile(r"(?:^|/)adc\.json$"),
    re.compile(r"(?:^|/)(?:credentials|access_tokens)\.db$"),
)

SECRET_RE = re.compile(
    r"(?:AIza[0-9A-Za-z_-]{30,}|sk-[0-9A-Za-z_-]{16,}|gh[po]_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)


def _load_rest_helper():
    helper_path = Path(__file__).resolve().with_name("_gcp_rest.py")
    spec = importlib.util.spec_from_file_location("_gcp_rest", helper_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load GCP REST helper at {helper_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_REST = _load_rest_helper()


def check_public_input_path(path: Path) -> None:
    resolved = str(path.resolve())
    for pat in PRIVATE_PATH_PATTERNS:
        if pat.search(resolved):
            raise ValueError(
                f"refusing private/sensitive path {path} on Vertex AI public batch "
                "(only public repository/site content is permitted)"
            )


def sanitize_public_text(text: str) -> str:
    if SECRET_RE.search(text):
        raise ValueError("refusing input containing credential-like token")
    return text.strip()


def model_rates_usd(model: str) -> tuple[float, float]:
    return MODEL_RATES_USD_PER_1M.get(model, FALLBACK_RATE_USD_PER_1M)


def estimate_tokens(text: str) -> int:
    # Conservative token estimate covering both ASCII and CJK (~1 token per 2 chars).
    return max(1, math.ceil(len(text) / 2))


def estimate_cost_usd(prompt_tokens: int, output_tokens: int, model: str) -> float:
    in_rate, out_rate = model_rates_usd(model)
    return (prompt_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate


def estimate_worst_case_run_usd(prompts: list[str], *, model: str, max_output_tokens: int) -> dict:
    est_in = sum(estimate_tokens(p) for p in prompts)
    est_out = len(prompts) * max_output_tokens
    usd = estimate_cost_usd(est_in, est_out, model)
    return {
        "estimated_input_tokens": est_in,
        "worst_case_output_tokens": est_out,
        "worst_case_usd": round(usd, 6),
        "worst_case_hkd": round(usd * HKD_PER_USD_APPROX, 4),
    }


def verify_credit_project_billing(
    project: str = DEFAULT_PROJECT,
    *,
    expected_billing_account: str = DEFAULT_BILLING_ACCOUNT,
    quota_project: str = DEFAULT_QUOTA_PROJECT,
    token: str | None = None,
) -> dict:
    """Confirm target project is enabled on the expected credit-backed billing account (fail-closed)."""
    if not isinstance(project, str) or not project.strip():
        raise RuntimeError("cannot verify billing state: project name is empty")
    if not isinstance(expected_billing_account, str) or not expected_billing_account.strip():
        raise RuntimeError("cannot verify billing state: expected billing account is empty")

    tok = token or _REST.refresh_access_token()
    data = _REST.rest_json(
        "GET",
        f"https://cloudbilling.googleapis.com/v1/projects/{project}/billingInfo",
        token=tok,
        quota_project=quota_project,
        timeout=15,
    )
    if data.get("billingEnabled") is not True:
        raise RuntimeError(f"refusing project {project}: billingEnabled is not True ({data.get('billingEnabled')!r})")
    expected_name = f"billingAccounts/{expected_billing_account}"
    actual_name = str(data.get("billingAccountName") or "").strip()
    if actual_name != expected_name:
        raise RuntimeError(
            f"refusing project {project}: billingAccountName={actual_name!r} != expected {expected_name!r}"
        )
    return data


def vertex_generate_text(
    prompt: str,
    *,
    project: str = DEFAULT_PROJECT,
    location: str = DEFAULT_LOCATION,
    model: str = DEFAULT_MODEL,
    max_output_tokens: int = 1024,
    temperature: float = 0.2,
    thinking_budget: int | None = None,
    token: str | None = None,
    timeout: int = 45,
) -> dict:
    clean_prompt = sanitize_public_text(prompt)
    if max_output_tokens < 1 or max_output_tokens > MAX_OUTPUT_TOKENS_HARD_CAP:
        raise ValueError(f"max_output_tokens must be between 1 and {MAX_OUTPUT_TOKENS_HARD_CAP}")
    if thinking_budget is not None and thinking_budget < 0:
        raise ValueError("thinking_budget must be >= 0")
    tok = token or _REST.refresh_access_token()
    host = "aiplatform.googleapis.com" if location == "global" else f"{location}-aiplatform.googleapis.com"
    url = f"https://{host}/v1/projects/{project}/locations/{location}/publishers/google/models/{model}:generateContent"
    gen_config: dict = {
        "maxOutputTokens": max_output_tokens,
        "temperature": temperature,
    }
    if thinking_budget is not None:
        gen_config["thinkingConfig"] = {"thinkingBudget": thinking_budget}
    payload = {
        "contents": [{"role": "user", "parts": [{"text": clean_prompt}]}],
        "generationConfig": gen_config,
    }
    data = _REST.rest_json("POST", url, token=tok, quota_project=project, payload=payload, timeout=timeout)
    candidates = data.get("candidates") or []
    first = candidates[0] if candidates else {}
    parts = (first.get("content") or {}).get("parts") or []
    text = "".join(
        p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought")
    ).strip()
    finish_reason = first.get("finishReason")
    usage = data.get("usageMetadata") or {}
    in_tok = int(usage.get("promptTokenCount") or 0)
    cand_tok = int(usage.get("candidatesTokenCount") or 0)
    thought_tok = int(usage.get("thoughtsTokenCount") or 0)
    out_tok = cand_tok + thought_tok
    actual_usd = estimate_cost_usd(in_tok, out_tok, model)
    return {
        "model": data.get("modelVersion") or model,
        "text": text,
        "finish_reason": finish_reason,
        "candidates_tokens": cand_tok,
        "thoughts_tokens": thought_tok,
        "usage": usage,
        "est_usd": round(actual_usd, 6),
        "est_hkd": round(actual_usd * HKD_PER_USD_APPROX, 5),
    }


def build_summarize_prompt(text: str, *, max_words: int = 120, lang: str = "en") -> str:
    lang_label = "English" if lang == "en" else "Chinese"
    return (
        f"Summarize the following public clawock document in {lang_label} in at most {max_words} words. "
        "Keep every ticker symbol, date, and number strictly verbatim; do not invent facts or hype.\n\n"
        f"{text}"
    )


def build_translate_en_prompt(text: str) -> str:
    return (
        "Translate and adapt the following public Chinese investment-audit/brief document into concise, "
        "accurate English Markdown for software engineers. Preserve all ticker symbols, dates, prices, "
        "percentages, and negative/loss outcomes verbatim. Avoid marketing language.\n\n"
        f"{text}"
    )


def build_classify_prompt(text: str, labels: list[str]) -> str:
    joined = ", ".join(labels)
    return (
        f"Classify the following public text into exactly one label from [{joined}]. "
        'Reply with JSON only: {"label": "...", "reason": "one short phrase"}.\n\n'
        f"Text:\n{text}"
    )


def load_items(path: Path | None, *, max_items: int, whole_file: bool = False) -> list[dict]:
    if max_items < 1 or max_items > MAX_ITEMS_HARD_CAP:
        raise ValueError(f"--max-items must be between 1 and {MAX_ITEMS_HARD_CAP}")
    if path is not None:
        check_public_input_path(path)
        raw_text = path.read_text(encoding="utf-8")
    else:
        raw_text = sys.stdin.read()

    if whole_file:
        cleaned = sanitize_public_text(raw_text)
        return [{"id": path.name if path else "stdin", "text": cleaned}] if cleaned else []

    items = []
    for idx, line in enumerate(raw_text.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict) and isinstance(obj.get("text"), str):
                items.append({"id": obj.get("id", idx), "text": sanitize_public_text(obj["text"])})
            else:
                items.append({"id": idx, "text": sanitize_public_text(stripped)})
        except ValueError:
            items.append({"id": idx, "text": sanitize_public_text(stripped)})
        if len(items) >= max_items:
            break
    return items


def append_ledger(ledger_path: Path, entry: dict) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=DEFAULT_PROJECT)
    parser.add_argument("--expected-billing-account", default=DEFAULT_BILLING_ACCOUNT)
    parser.add_argument("--quota-project", default=DEFAULT_QUOTA_PROJECT)
    parser.add_argument("--location", default=DEFAULT_LOCATION)
    parser.add_argument("--model")
    parser.add_argument("--minimax-first", action="store_true",
                        help="Try clawock MiniMax first per public item. Cost estimates cover Vertex only.")
    parser.add_argument("--task-kind", default="public-content", help="Caller label; 'patrol' is refused")
    parser.add_argument("--max-usd", type=float, default=DEFAULT_MAX_USD, help=f"Hard worst-case USD cap (<= {MAX_USD_HARD_CEILING})")
    parser.add_argument("--max-output-tokens", type=int, default=1024, help=f"Per-item output token cap (<= {MAX_OUTPUT_TOKENS_HARD_CAP})")
    parser.add_argument("--thinking-budget", type=int, default=None, help="Optional Gemini thinkingConfig.thinkingBudget (>= 0; 0 disables thinking tokens)")
    parser.add_argument("--ledger-out", type=Path, default=None, help="Optional JSONL spend receipt path")
    parser.add_argument("--execute", action="store_true", help="Actually invoke Vertex AI (default is dry-run)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("probe", help="Verify billing account binding and run one minimal OK check (8 output tokens)")

    p_sum = sub.add_parser("summarize", help="Summarize public text/JSONL items")
    p_sum.add_argument("--input", type=Path, default=None)
    p_sum.add_argument("--whole-file", action="store_true", help="Treat the entire public file as one item")
    p_sum.add_argument("--max-words", type=int, default=120)
    p_sum.add_argument("--lang", choices=("en", "zh"), default="en")
    p_sum.add_argument("--max-items", type=int, default=10)

    p_tr = sub.add_parser("translate-en", help="Translate a public Chinese Markdown brief/review into English")
    p_tr.add_argument("--input", type=Path, default=None)
    p_tr.add_argument("--max-items", type=int, default=1)

    p_cls = sub.add_parser("classify", help="Classify public JSONL/text lines")
    p_cls.add_argument("--labels", required=True)
    p_cls.add_argument("--input", type=Path, default=None)
    p_cls.add_argument("--max-items", type=int, default=20)

    args = parser.parse_args(argv)
    if args.minimax_first:
        if args.cmd == "probe" or args.model is not None:
            parser.error("--minimax-first requires a content task and uses the registry fallback")
        import tomllib

        with (_CHECKOUT / "config/models.toml").open("rb") as fh:
            args.model = tomllib.load(fh)["public_batch"]["vertex_fallback"]
    else:
        args.model = args.model or DEFAULT_MODEL
    if args.task_kind.strip().lower() in ("patrol", "clawock-patrol"):
        parser.error("clawock-patrol must stay on the opencode free pool and must not call Vertex AI")
    if args.max_usd <= 0 or args.max_usd > MAX_USD_HARD_CEILING:
        parser.error(f"--max-usd must be in (0, {MAX_USD_HARD_CEILING}]")
    if args.max_output_tokens < 1 or args.max_output_tokens > MAX_OUTPUT_TOKENS_HARD_CAP:
        parser.error(f"--max-output-tokens must be between 1 and {MAX_OUTPUT_TOKENS_HARD_CAP}")
    if args.thinking_budget is not None and args.thinking_budget < 0:
        parser.error("--thinking-budget must be >= 0")

    if args.cmd == "probe":
        prompts = [("probe", "Reply with only: OK")]
        max_out = min(args.max_output_tokens, 8)
    elif args.cmd == "summarize":
        items = load_items(args.input, max_items=args.max_items, whole_file=args.whole_file)
        prompts = [(it["id"], build_summarize_prompt(it["text"], max_words=args.max_words, lang=args.lang)) for it in items]
        max_out = args.max_output_tokens
    elif args.cmd == "translate-en":
        items = load_items(args.input, max_items=args.max_items, whole_file=True)
        prompts = [(it["id"], build_translate_en_prompt(it["text"])) for it in items]
        max_out = args.max_output_tokens
    else:
        labels = [lbl.strip() for lbl in args.labels.split(",") if lbl.strip()]
        if len(labels) < 2:
            parser.error("--labels requires at least two comma-separated labels")
        items = load_items(args.input, max_items=args.max_items, whole_file=False)
        prompts = [(it["id"], build_classify_prompt(it["text"], labels)) for it in items]
        max_out = min(args.max_output_tokens, 256)

    est = estimate_worst_case_run_usd([p for _, p in prompts], model=args.model, max_output_tokens=max_out)
    if est["worst_case_usd"] > args.max_usd:
        raise RuntimeError(
            f"refusing run: worst-case cost ${est['worst_case_usd']:.6f} exceeds --max-usd ${args.max_usd:.4f}"
        )

    routing = {"primary": "clawock-llm", "cost_scope": "vertex_only"} if args.minimax_first else {}
    if not args.execute:
        print(
            json.dumps(
                {
                    **routing,
                    "dry_run": True,
                    "cmd": args.cmd,
                    "project": args.project,
                    "expected_billing_account": args.expected_billing_account,
                    "location": args.location,
                    "model": args.model,
                    "count": len(prompts),
                    "max_output_tokens": max_out,
                    "max_usd": args.max_usd,
                    **est,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    token = None
    if args.minimax_first:
        sys.path.insert(0, str(_CHECKOUT))
        sys.path.insert(0, str(_CHECKOUT / "src"))
        from clawock.automation.llm import chat, MINIMAX_MODEL
        from clawock.automation.output_validate import validate_sections

        def check_reply(text):
            validate_sections(text, label=args.cmd, required=(), min_chars=2)
            if args.cmd == "classify":
                obj = json.loads(text)
                if not isinstance(obj, dict) or obj.get("label") not in labels:
                    raise ValueError("invalid classification label")
                if not isinstance(obj.get("reason"), str) or not obj["reason"].strip():
                    raise ValueError("missing classification reason")

    total_in = 0
    total_out = 0
    total_usd = 0.0
    results = []
    for item_id, prompt in prompts:
        if args.minimax_first:
            sanitize_public_text(prompt)
            try:
                text = chat(user=prompt, max_tokens=max_out, temperature=0.2,
                            thinking_disabled=True, timeout=15, deadline_seconds=30)
            except RuntimeError as exc:
                if not str(exc).startswith("all LLM providers failed:"):
                    raise
            else:
                try:
                    check_reply(text)
                except ValueError:
                    pass  # Invalid primary output also qualifies for fallback.
                else:
                    results.append({"id": item_id, "provider": "minimax",
                                    "model": MINIMAX_MODEL, "text": text})
                    continue
        if token is None:
            token = _REST.refresh_access_token()
            verify_credit_project_billing(
                args.project,
                expected_billing_account=args.expected_billing_account,
                quota_project=args.quota_project,
                token=token,
            )
        res = vertex_generate_text(
            prompt,
            project=args.project,
            location=args.location,
            model=args.model,
            max_output_tokens=max_out,
            thinking_budget=args.thinking_budget,
            token=token,
        )
        if args.minimax_first:
            if res["finish_reason"] != "STOP" or not res["text"]:
                raise RuntimeError("Vertex fallback returned incomplete content")
            try:
                check_reply(res["text"])
            except ValueError as exc:
                raise RuntimeError("Vertex fallback failed output validation") from exc
            res["provider"] = "google-vertex"
        usage = res["usage"]
        total_in += int(usage.get("promptTokenCount") or 0)
        total_out += int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0)
        total_usd += float(res["est_usd"])
        results.append({"id": item_id, **res})

    if args.minimax_first:
        routing["vertex_count"] = sum(r["provider"] == "google-vertex" for r in results)
    summary = {
        **routing,
        "dry_run": False,
        "cmd": args.cmd,
        "project": args.project,
        "billing_account": args.expected_billing_account,
        "model": args.model,
        "count": len(results),
        "total_prompt_tokens": total_in,
        "total_output_tokens": total_out,
        "est_usd": round(total_usd, 6),
        "est_hkd": round(total_usd * HKD_PER_USD_APPROX, 5),
        "results": results,
    }
    if args.ledger_out is not None:
        append_ledger(
            args.ledger_out,
            {
                **routing,
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "project": args.project,
                "billing_account": args.expected_billing_account,
                "cmd": args.cmd,
                "model": args.model,
                "count": len(results),
                "prompt_tokens": total_in,
                "output_tokens": total_out,
                "est_usd": round(total_usd, 6),
                "est_hkd": round(total_usd * HKD_PER_USD_APPROX, 5),
            },
        )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(f"vertex_public_batch: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
