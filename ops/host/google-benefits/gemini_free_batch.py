#!/usr/bin/env python3
"""Zero-cost Gemini Developer API batch helper for non-patrol, non-private tasks.

Uses the free-tier Gemini project (`gen-lang-client-0590440989`, billingEnabled=false)
for low-value batch classification and summarization (e.g. public release notes,
public news headlines, documentation tagging).

Hard guardrails:
  1. Never used for `clawock-patrol` (patrol stays on the opencode free pool).
  2. Never sends private/sensitive files (free-tier terms permit Google product
     improvement and human review; keep input strictly public).
  3. Requires explicit `billingEnabled == false` and reads the API key from
     that project through gcloud or pure-Python GCP REST (never trusts env keys).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

DEFAULT_PROJECT = "gen-lang-client-0590440989"
DEFAULT_QUOTA_PROJECT = "clawock"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
API_BASE = "https://generativelanguage.googleapis.com/v1beta"
MAX_ITEMS_HARD_CAP = 100
DEFAULT_DELAY_SEC = 4.5  # <= 13.3 RPM, safely under free-tier 15 RPM

PRIVATE_PATH_PATTERNS = (
    re.compile(r"(?:^|/)\.shared-memory(?:/|$)"),
    re.compile(r"(?:^|/)portfolio\.json$"),
    re.compile(r"(?:^|/)\.credentials(?:\.|$)"),
    re.compile(r"(?:^|/)\.env(?:\.|$)"),
    re.compile(r"(?:^|/)notify\.env$"),
    re.compile(r"(?:^|/)openclaw\.json$"),
)

SECRET_RE = re.compile(
    r"(?:AIza[0-9A-Za-z_-]{30,}|sk-[0-9A-Za-z_-]{16,}|gh[po]_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,})"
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


def _gcloud_bin() -> str:
    candidate = Path.home() / "google-cloud-sdk" / "bin" / "gcloud"
    return str(candidate) if candidate.is_file() else "gcloud"


def _has_gcloud_bin() -> bool:
    candidate = Path.home() / "google-cloud-sdk" / "bin" / "gcloud"
    return candidate.is_file() or shutil.which("gcloud") is not None


def _select_transport(transport: str) -> str:
    if transport in ("gcloud", "rest"):
        return transport
    if transport != "auto":
        raise ValueError(f"unsupported transport: {transport!r}")
    return "gcloud" if _has_gcloud_bin() else "rest"


def check_public_input_path(path: Path) -> None:
    resolved = str(path.resolve())
    for pat in PRIVATE_PATH_PATTERNS:
        if pat.search(resolved):
            raise ValueError(
                f"refusing private/sensitive path {path} on Gemini free tier "
                "(free-tier terms allow Google product improvement/review)"
            )


def sanitize_public_text(text: str) -> str:
    if SECRET_RE.search(text):
        raise ValueError("refusing input containing credential-like token on Gemini free tier")
    return text.strip()


def verify_project_unbilled(
    project: str = DEFAULT_PROJECT,
    *,
    transport: str = "gcloud",
    quota_project: str = DEFAULT_QUOTA_PROJECT,
) -> bool:
    """Return True only when GCP confirms `billingEnabled` is explicitly false (fail-closed)."""
    if not isinstance(project, str) or not project.strip():
        raise RuntimeError("cannot verify billing state: project name is empty")
    chosen = _select_transport(transport)
    if chosen == "rest":
        try:
            token = _REST.refresh_access_token()
            data = _REST.rest_json(
                "GET",
                f"https://cloudbilling.googleapis.com/v1/projects/{project}/billingInfo",
                token=token,
                quota_project=quota_project,
                timeout=15,
            )
        except RuntimeError as exc:
            raise RuntimeError(f"cannot verify billing state for {project}: {exc}") from exc
        enabled = data.get("billingEnabled")
        if enabled is False:
            return True
        if enabled is True:
            raise RuntimeError(f"refusing paid project {project}: billingEnabled=True")
        raise RuntimeError(
            f"cannot verify billing state for {project}: expected explicit False, got {enabled!r}"
        )

    try:
        proc = subprocess.run(
            [_gcloud_bin(), "billing", "projects", "describe", project, "--format=value(billingEnabled)"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"cannot verify billing state for {project}: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip() or f"exit {proc.returncode}"
        raise RuntimeError(f"cannot verify billing state for {project}: {detail}")
    val = (proc.stdout or "").strip().lower()
    if val == "false":
        return True
    if val == "true":
        raise RuntimeError(f"refusing paid project {project}: billingEnabled={val!r}")
    raise RuntimeError(
        f"cannot verify billing state for {project}: expected explicit 'false', got {val!r}"
    )


def resolve_api_key(
    project: str = DEFAULT_PROJECT,
    *,
    transport: str = "gcloud",
    quota_project: str = DEFAULT_QUOTA_PROJECT,
) -> str:
    chosen = _select_transport(transport)
    verify_project_unbilled(project, transport=chosen, quota_project=quota_project)
    if chosen == "rest":
        token = _REST.refresh_access_token()
        listing = _REST.rest_json(
            "GET",
            f"https://apikeys.googleapis.com/v2/projects/{project}/locations/global/keys",
            token=token,
            quota_project=quota_project,
            timeout=15,
        )
        keys = [k.get("name") for k in (listing.get("keys") or []) if isinstance(k, dict) and k.get("name")]
        if not keys:
            raise RuntimeError(f"no Gemini API key found on {project}")
        secret = _REST.rest_json(
            "GET",
            f"https://apikeys.googleapis.com/v2/{keys[0]}/keyString",
            token=token,
            quota_project=quota_project,
            timeout=15,
        )
        key_str = str(secret.get("keyString") or "").strip()
        if not key_str:
            raise RuntimeError(f"failed to read Gemini API key string on {project}")
        return key_str

    gcloud = _gcloud_bin()
    try:
        list_proc = subprocess.run(
            [gcloud, "services", "api-keys", "list", f"--project={project}", "--format=value(name)"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"failed to list API keys on {project}: {exc}") from exc
    if list_proc.returncode != 0:
        raise RuntimeError(f"failed to list API keys on {project}: {list_proc.stderr.strip()}")
    key_names = [line.strip() for line in (list_proc.stdout or "").splitlines() if line.strip()]
    if not key_names:
        raise RuntimeError(f"no Gemini API key found on {project}")
    try:
        key_proc = subprocess.run(
            [gcloud, "services", "api-keys", "get-key-string", key_names[0], f"--project={project}", "--format=value(keyString)"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"failed to read Gemini API key string on {project}: {exc}") from exc
    if key_proc.returncode != 0 or not key_proc.stdout.strip():
        raise RuntimeError(f"failed to read Gemini API key string on {project}")
    return key_proc.stdout.strip()


def generate_text(prompt: str, *, api_key: str, model: str = DEFAULT_MODEL, timeout: int = 30) -> dict:
    clean_prompt = sanitize_public_text(prompt)
    url = f"{API_BASE}/models/{model}:generateContent?key={api_key}"
    payload = json.dumps({"contents": [{"parts": [{"text": clean_prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"Gemini API HTTP {exc.code}: {body}") from exc
    candidates = data.get("candidates") or []
    parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
    return {
        "model": data.get("modelVersion") or model,
        "text": text,
        "usage": data.get("usageMetadata") or {},
    }


def build_classify_prompt(text: str, labels: list[str]) -> str:
    joined = ", ".join(labels)
    return (
        f"Classify the following public text into exactly one label from [{joined}]. "
        'Reply with JSON only: {"label": "...", "reason": "one short phrase"}.\n\n'
        f"Text:\n{text}"
    )


def build_summarize_prompt(text: str, max_words: int = 40) -> str:
    return (
        f"Summarize the following public text in at most {max_words} words, plain text only:\n\n"
        f"{text}"
    )


def load_items(path: Path | None, max_items: int) -> list[dict]:
    if max_items < 1 or max_items > MAX_ITEMS_HARD_CAP:
        raise ValueError(f"--max-items must be between 1 and {MAX_ITEMS_HARD_CAP}")
    if path is not None:
        check_public_input_path(path)
        raw_lines = path.read_text(encoding="utf-8").splitlines()
    else:
        raw_lines = sys.stdin.read().splitlines()
    items = []
    for idx, line in enumerate(raw_lines):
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=DEFAULT_PROJECT, help="Unbilled GCP project with Gemini API enabled")
    parser.add_argument("--quota-project", default=DEFAULT_QUOTA_PROJECT, help="Quota project for REST billing/key lookup")
    parser.add_argument("--transport", choices=("auto", "rest", "gcloud"), default="auto")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Gemini free-tier model ID")
    parser.add_argument("--task-kind", default="batch", help="Caller label; 'patrol' is explicitly refused")
    parser.add_argument("--dry-run", action="store_true", help="Validate inputs and print plan without calling API")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("probe", help="Verify free-tier billing guardrail and run one minimal OK check")

    p_cls = sub.add_parser("classify", help="Classify public JSONL/text lines into given labels")
    p_cls.add_argument("--labels", required=True, help="Comma-separated label list")
    p_cls.add_argument("--input", type=Path, default=None, help="Input file (default: stdin)")
    p_cls.add_argument("--max-items", type=int, default=20)
    p_cls.add_argument("--delay-sec", type=float, default=DEFAULT_DELAY_SEC)

    p_sum = sub.add_parser("summarize", help="Summarize public JSONL/text lines")
    p_sum.add_argument("--max-words", type=int, default=40)
    p_sum.add_argument("--input", type=Path, default=None, help="Input file (default: stdin)")
    p_sum.add_argument("--max-items", type=int, default=20)
    p_sum.add_argument("--delay-sec", type=float, default=DEFAULT_DELAY_SEC)

    args = parser.parse_args(argv)
    if args.task_kind.strip().lower() in ("patrol", "clawock-patrol"):
        parser.error("clawock-patrol must stay on the opencode free pool and must not call Gemini API")

    if args.cmd == "probe":
        if args.dry_run:
            print(json.dumps({"dry_run": True, "project": args.project, "model": args.model, "status": "ok"}))
            return 0
        key = resolve_api_key(args.project, transport=args.transport, quota_project=args.quota_project)
        res = generate_text("Reply with only: OK", api_key=key, model=args.model)
        print(json.dumps({"project": args.project, "billing": "free_tier_unbilled", **res}, ensure_ascii=False))
        return 0

    items = load_items(args.input, args.max_items)
    if args.cmd == "classify":
        labels = [lbl.strip() for lbl in args.labels.split(",") if lbl.strip()]
        if len(labels) < 2:
            parser.error("--labels requires at least two comma-separated labels")
        prompts = [(it["id"], build_classify_prompt(it["text"], labels)) for it in items]
    else:
        prompts = [(it["id"], build_summarize_prompt(it["text"], args.max_words)) for it in items]

    if args.dry_run:
        print(json.dumps({
            "dry_run": True,
            "cmd": args.cmd,
            "project": args.project,
            "model": args.model,
            "count": len(prompts),
            "delay_sec": args.delay_sec,
        }, ensure_ascii=False))
        return 0

    key = resolve_api_key(args.project, transport=args.transport, quota_project=args.quota_project)
    for idx, (item_id, prompt) in enumerate(prompts):
        if idx > 0 and args.delay_sec > 0:
            time.sleep(args.delay_sec)
        res = generate_text(prompt, api_key=key, model=args.model)
        print(json.dumps({"id": item_id, "model": res["model"], "output": res["text"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(f"gemini_free_batch: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
