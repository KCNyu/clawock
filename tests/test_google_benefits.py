"""Unit tests for zero-cost Google benefits tools (Gemini free batch + GCP cost guard)."""
from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import pytest


ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = ROOT / "ops/host/google-benefits"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gemini_batch = _load("gemini_free_batch")
gcp_guard = _load("gcp_cost_guard")


def test_gemini_free_batch_refuses_patrol_and_private_inputs(tmp_path):
    with pytest.raises(SystemExit) as exc:
        gemini_batch.main(["--task-kind", "patrol", "--dry-run", "probe"])
    assert exc.value.code == 2

    for private in (
        tmp_path / ".shared-memory" / "note.md",
        tmp_path / "portfolio.json",
        tmp_path / ".credentials.yaml",
        tmp_path / "notify.env",
    ):
        with pytest.raises(ValueError, match="private/sensitive"):
            gemini_batch.check_public_input_path(private)

    with pytest.raises(ValueError, match="credential-like"):
        gemini_batch.sanitize_public_text("token is " + "sk-" + "a" * 24)


def test_gemini_free_batch_billing_guardrail(monkeypatch):
    def fake_unbilled(cmd, **_kw):
        return gemini_batch.subprocess.CompletedProcess(cmd, 0, stdout="false\n", stderr="")

    monkeypatch.setattr(gemini_batch.subprocess, "run", fake_unbilled)
    assert gemini_batch.verify_project_unbilled("gen-lang-client-0590440989") is True

    def fake_paid(cmd, **_kw):
        return gemini_batch.subprocess.CompletedProcess(cmd, 0, stdout="true\n", stderr="")

    monkeypatch.setattr(gemini_batch.subprocess, "run", fake_paid)
    with pytest.raises(RuntimeError, match="refusing paid project"):
        gemini_batch.verify_project_unbilled("clawock")

    for bad_stdout in ("", "   \n", "unknown\n", "Falsey\n"):
        monkeypatch.setattr(
            gemini_batch.subprocess,
            "run",
            lambda cmd, _out=bad_stdout, **_kw: gemini_batch.subprocess.CompletedProcess(
                cmd, 0, stdout=_out, stderr=""
            ),
        )
        with pytest.raises(RuntimeError, match="expected explicit 'false'"):
            gemini_batch.verify_project_unbilled("gen-lang-client-0590440989")

    def fake_nonzero(cmd, **_kw):
        return gemini_batch.subprocess.CompletedProcess(cmd, 1, stdout="", stderr="permission denied")

    monkeypatch.setattr(gemini_batch.subprocess, "run", fake_nonzero)
    with pytest.raises(RuntimeError, match="cannot verify billing state.*permission denied"):
        gemini_batch.verify_project_unbilled("gen-lang-client-0590440989")

    def fake_timeout(cmd, **_kw):
        raise gemini_batch.subprocess.TimeoutExpired(cmd, timeout=15)

    monkeypatch.setattr(gemini_batch.subprocess, "run", fake_timeout)
    with pytest.raises(RuntimeError, match="cannot verify billing state"):
        gemini_batch.verify_project_unbilled("gen-lang-client-0590440989")

    def fake_missing_bin(cmd, **_kw):
        raise FileNotFoundError("gcloud not found")

    monkeypatch.setattr(gemini_batch.subprocess, "run", fake_missing_bin)
    with pytest.raises(RuntimeError, match="cannot verify billing state"):
        gemini_batch.verify_project_unbilled("gen-lang-client-0590440989")


def test_resolve_api_key_uses_only_keys_from_verified_project(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-env-key-placeholder")

    calls = []

    def fake_empty(cmd, **_kw):
        calls.append(cmd)
        return gemini_batch.subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(gemini_batch.subprocess, "run", fake_empty)
    with pytest.raises(RuntimeError, match="expected explicit 'false'"):
        gemini_batch.resolve_api_key("some-project")
    assert len(calls) == 1 and "billing" in calls[0]

    calls.clear()

    def fake_paid(cmd, **_kw):
        calls.append(cmd)
        return gemini_batch.subprocess.CompletedProcess(cmd, 0, stdout="true\n", stderr="")

    monkeypatch.setattr(gemini_batch.subprocess, "run", fake_paid)
    with pytest.raises(RuntimeError, match="refusing paid project"):
        gemini_batch.resolve_api_key("paid-project")
    assert len(calls) == 1 and "billing" in calls[0]

    calls.clear()

    key_names = ""
    project = "verified-project"

    def fake_unbilled(cmd, **_kw):
        calls.append(cmd)
        if cmd[1] == "billing":
            assert cmd[4] == project
            output = "false\n"
        else:
            assert f"--project={project}" in cmd
            if cmd[3] == "list":
                output = key_names
            else:
                assert cmd[3:5] == ["get-key-string", "project-key-id"]
                output = "test-project-key-placeholder\n"
        return gemini_batch.subprocess.CompletedProcess(cmd, 0, stdout=output, stderr="")

    monkeypatch.setattr(gemini_batch.subprocess, "run", fake_unbilled)
    with pytest.raises(RuntimeError, match="no Gemini API key found"):
        gemini_batch.resolve_api_key(project)

    key_names = "project-key-id\n"
    assert gemini_batch.resolve_api_key(project) == "test-project-key-placeholder"
    assert [cmd[3] for cmd in calls] == ["describe", "list", "describe", "list", "get-key-string"]


def test_google_benefits_doc_contains_no_personal_email():
    import re

    doc = (ROOT / "docs/operations/google-benefits.md").read_text(encoding="utf-8")
    assert "@gmail.com" not in doc.lower()
    emails = re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", doc)
    assert emails == []


def test_gemini_free_batch_dry_run_classify(tmp_path, capsys):
    inp = tmp_path / "public-notes.jsonl"
    inp.write_text(
        json.dumps({"id": "n1", "text": "Release v1.2 fixes parser bug"}) + "\n"
        + json.dumps({"id": "n2", "text": "Docs updated for CLI options"}) + "\n",
        encoding="utf-8",
    )
    rc = gemini_batch.main([
        "--dry-run",
        "classify",
        "--labels", "bug,docs,feature",
        "--input", str(inp),
        "--max-items", "5",
    ])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True
    assert out["count"] == 2
    assert out["model"] == gemini_batch.DEFAULT_MODEL


def test_gcp_cost_guard_sql_and_gcs_backup_dry_run(tmp_path):
    now = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)
    sql = gcp_guard.build_cost_sql(days=30, now=now)
    assert "_PARTITIONTIME >= TIMESTAMP('2026-11-06')" in sql
    assert "_PARTITIONTIME < TIMESTAMP('2026-12-07')" in sql
    assert gcp_guard.DEFAULT_TABLE in sql

    sample = tmp_path / "sample.bin"
    sample.write_bytes(b"x" * 2048)
    est = gcp_guard.estimate_gcs_backup([tmp_path])
    assert est["dry_run"] is True
    assert est["bucket_created"] is False
    assert est["total_bytes"] == 2048
    assert est["fits_us_always_free"] is True
    assert "us-central1" in est["eligible_regions"]
