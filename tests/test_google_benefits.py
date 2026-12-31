"""Unit tests for Google benefits tools (Gemini free batch, Vertex credits batch, GCP cost guard)."""
from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import urllib.parse
import pytest


ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = ROOT / "ops/host/google-benefits"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gcp_rest = _load("_gcp_rest")
gemini_batch = _load("gemini_free_batch")
gcp_guard = _load("gcp_cost_guard")
vertex_batch = _load("vertex_public_batch")
gcs_backup = _load("offsite_backup")
weekly_recap = _load("weekly_en_recap")


def test_gcp_rest_find_adc_file_resolution(tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    cfg_dir = tmp_path / "gcloud"
    (cfg_dir / "configurations").mkdir(parents=True)
    (cfg_dir / "active_config").write_text("default\n", encoding="utf-8")
    (cfg_dir / "configurations" / "config_default").write_text(
        "[core]\naccount = demo-user@example.invalid\nproject = clawock\n",
        encoding="utf-8",
    )
    adc = cfg_dir / "legacy_credentials" / "demo-user@example.invalid" / "adc.json"
    adc.parent.mkdir(parents=True)
    adc.write_text('{"type": "authorized_user"}', encoding="utf-8")

    assert gcp_rest.find_adc_file(cfg_dir) == adc

    # Explicit env override wins and fails closed if missing.
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(tmp_path / "missing.json"))
    with pytest.raises(RuntimeError, match="not found"):
        gcp_rest.find_adc_file(cfg_dir)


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


def test_gemini_free_batch_rest_transport_guardrail(monkeypatch):
    monkeypatch.setattr(gemini_batch._REST, "refresh_access_token", lambda: "fake-token")
    monkeypatch.setattr(
        gemini_batch._REST,
        "rest_json",
        lambda method, url, **_kw: (
            {"billingEnabled": False}
            if url.endswith("/billingInfo")
            else {"keys": [{"name": "projects/p/locations/global/keys/k1"}]}
            if url.endswith("/keys")
            else {"keyString": "rest-key-placeholder"}
        ),
    )
    assert gemini_batch.verify_project_unbilled("gen-lang-client-0590440989", transport="rest") is True
    assert gemini_batch.resolve_api_key("gen-lang-client-0590440989", transport="rest") == "rest-key-placeholder"

    monkeypatch.setattr(
        gemini_batch._REST,
        "rest_json",
        lambda method, url, **_kw: {"billingEnabled": True},
    )
    with pytest.raises(RuntimeError, match="refusing paid project"):
        gemini_batch.verify_project_unbilled("clawock", transport="rest")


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

    csql = gcp_guard.build_credits_sql(days=120, now=now)
    assert "UNNEST(credits) AS c" in csql
    assert "c.full_name AS credit_full_name" in csql
    assert "_PARTITIONTIME >= TIMESTAMP('2026-08-08')" in csql

    sample = tmp_path / "sample.bin"
    sample.write_bytes(b"x" * 2048)
    est = gcp_guard.estimate_gcs_backup([tmp_path])
    assert est["dry_run"] is True
    assert est["bucket_created"] is False
    assert est["total_bytes"] == 2048
    assert est["fits_us_always_free"] is True
    assert "us-central1" in est["eligible_regions"]


def test_gcp_cost_guard_rest_credits_and_budgets(monkeypatch):
    monkeypatch.setattr(gcp_guard._REST, "refresh_access_token", lambda: "fake-token")

    def fake_rest(method, url, *, payload=None, **_kw):
        host = urllib.parse.urlparse(url).hostname
        if host == "bigquery.googleapis.com":
            assert payload["maximumBytesBilled"] == str(gcp_guard.MAX_BYTES_BILLED)
            if payload["dryRun"]:
                return {"totalBytesProcessed": "46768"}
            return {
                "jobComplete": True,
                "totalRows": "1",
                "totalBytesProcessed": "46768",
                "schema": {"fields": [{"name": "invoice_month"}, {"name": "credit_offset"}]},
                "rows": [{"f": [{"v": "202612"}, {"v": "-0.045848"}]}],
            }
        if host == "billingbudgets.googleapis.com":
            return {
                "budgets": [
                    {
                        "name": "billingAccounts/016A15-562508-EC0FC6/budgets/b1",
                        "displayName": "gross guard",
                        "budgetFilter": {
                            "creditTypesTreatment": "EXCLUDE_ALL_CREDITS",
                            "calendarPeriod": "MONTH",
                        },
                        "amount": {"specifiedAmount": {"currencyCode": "HKD", "units": "62"}},
                        "thresholdRules": [{"thresholdPercent": 0.5, "spendBasis": "CURRENT_SPEND"}],
                    }
                ]
            }
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(gcp_guard._REST, "rest_json", fake_rest)

    dry = gcp_guard.run_credits_query(dry_run=True, backend="rest")
    assert dry["dry_run"] is True
    assert dry["backend"] == "rest"
    assert dry["total_bytes_processed"] == 46768
    assert "console.cloud.google.com/billing/" in dry["credit_balance_note"]

    live = gcp_guard.run_credits_query(dry_run=False, backend="rest")
    assert live["dry_run"] is False
    assert live["row_count"] == 1
    assert live["rows"][0]["credit_offset"] == "-0.045848"

    budgets = gcp_guard.list_budgets()
    assert budgets["budget_count"] == 1
    assert budgets["budgets"][0]["projects"] == ["ALL_PROJECTS"]
    assert budgets["budgets"][0]["credit_types_treatment"] == "EXCLUDE_ALL_CREDITS"


def test_vertex_public_batch_guardrails_and_dry_run(tmp_path, capsys):
    # Refuses patrol caller.
    with pytest.raises(SystemExit) as exc:
        vertex_batch.main(["--task-kind", "patrol", "probe"])
    assert exc.value.code == 2

    # Refuses private paths and secrets.
    for private in (
        tmp_path / ".shared-memory" / "topic.md",
        tmp_path / "portfolio.json",
        tmp_path / "decisions.jsonl",
        tmp_path / "runtime" / "memory" / "2026-12-26-plan.json",
        tmp_path / "adc.json",
    ):
        with pytest.raises(ValueError, match="private/sensitive"):
            vertex_batch.check_public_input_path(private)

    with pytest.raises(ValueError, match="credential-like"):
        vertex_batch.sanitize_public_text("-----" + "BEGIN PRIVATE KEY" + "-----\nabc")

    # Dry-run defaults safely without calling network and computes worst-case USD.
    pub = tmp_path / "public-weekly.md"
    pub.write_text("# Weekly Review\nAAPL rose +2.1% on 2026-12-25.", encoding="utf-8")
    rc = vertex_batch.main(["translate-en", "--input", str(pub)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True
    assert out["count"] == 1
    assert out["worst_case_usd"] > 0

    # Refuses run when worst-case cost exceeds --max-usd.
    with pytest.raises(RuntimeError, match="exceeds --max-usd"):
        vertex_batch.main(["--max-usd", "0.000001", "translate-en", "--input", str(pub)])


def test_vertex_public_batch_billing_verification_and_ledger(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(vertex_batch._REST, "refresh_access_token", lambda: "fake-token")

    # Wrong billing account must fail closed.
    monkeypatch.setattr(
        vertex_batch._REST,
        "rest_json",
        lambda method, url, **_kw: {
            "billingEnabled": True,
            "billingAccountName": "billingAccounts/WRONG-ACCOUNT",
        },
    )
    with pytest.raises(RuntimeError, match="WRONG-ACCOUNT"):
        vertex_batch.verify_credit_project_billing("gen-lang-client-0373464573")

    # Expected billing account passes and writes JSONL ledger receipt on --execute.
    def fake_rest(method, url, **_kw):
        host = urllib.parse.urlparse(url).hostname
        if host == "cloudbilling.googleapis.com":
            return {
                "billingEnabled": True,
                "billingAccountName": f"billingAccounts/{vertex_batch.DEFAULT_BILLING_ACCOUNT}",
            }
        if host == "aiplatform.googleapis.com":
            return {
                "modelVersion": "gemini-3.5-flash-lite",
                "candidates": [{"content": {"parts": [{"text": "OK"}]}}],
                "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 1},
            }
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(vertex_batch._REST, "rest_json", fake_rest)
    ledger = tmp_path / "spend.jsonl"
    rc = vertex_batch.main(["--execute", "--ledger-out", str(ledger), "probe"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is False
    assert payload["results"][0]["text"] == "OK"
    rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    assert rows[0]["prompt_tokens"] == 5
    assert rows[0]["output_tokens"] == 1


def test_gcs_backup_region_and_bucket_policy_guardrails():
    for bad_region in ("asia-east1", "asia-east2", "europe-west1", "US", "us-east4", ""):
        with pytest.raises(ValueError, match="US Always Free"):
            gcs_backup.validate_us_free_region(bad_region)

    payload = gcs_backup.build_bucket_payload("clawock-offsite-backup-us-central1", region="us-central1")
    assert payload["location"] == "US-CENTRAL1"
    assert payload["storageClass"] == "STANDARD"
    assert payload["iamConfiguration"]["uniformBucketLevelAccess"]["enabled"] is True
    assert payload["iamConfiguration"]["publicAccessPrevention"] == "enforced"
    assert payload["versioning"]["enabled"] is False
    assert payload["lifecycle"]["rule"] == [{"action": {"type": "Delete"}, "condition": {"age": 30}}]

    # Compliant live bucket passes cleanly.
    live_meta = dict(payload, locationType="region")
    private_iam = {"bindings": [{"role": "roles/storage.legacyBucketOwner", "members": ["projectOwner:clawock"]}]}
    assert gcs_backup.verify_bucket_policy(live_meta, private_iam) == []

    # Policy violations are caught fail-closed.
    bad_meta = {
        "location": "ASIA-EAST1",
        "locationType": "multi-region",
        "storageClass": "NEARLINE",
        "iamConfiguration": {
            "uniformBucketLevelAccess": {"enabled": False},
            "publicAccessPrevention": "inherited",
        },
        "versioning": {"enabled": True},
        "lifecycle": {"rule": [{"action": {"type": "Delete"}, "condition": {"age": 90}}]},
    }
    public_iam = {"bindings": [{"role": "roles/storage.objectViewer", "members": ["allUsers"]}]}
    violations = gcs_backup.verify_bucket_policy(bad_meta, public_iam)
    assert len(violations) >= 7
    assert any("public IAM" in v for v in violations)


def test_gcs_backup_exclusions_and_forbidden_sources(tmp_path):
    # Forbidden credential paths refused outright.
    for bad in (
        tmp_path / ".config" / "gcloud" / "adc.json",
        tmp_path / ".config" / "clawock-backup" / "backup.key",
        tmp_path / ".ssh" / "id_ed25519",
    ):
        with pytest.raises(ValueError, match="refusing"):
            gcs_backup.collect_backup_files([("bad", bad)])

    # Top-level symlink (like ~/.shared-memory) is followed; internal symlinks & secrets/locks are excluded.
    real_mem = tmp_path / "real-memory"
    (real_mem / "topics").mkdir(parents=True)
    (real_mem / "MEMORY.md").write_text("# Memory\n", encoding="utf-8")
    (real_mem / "topics" / "incident-secret-scan.md").write_text("note about secret scan\n", encoding="utf-8")
    (real_mem / ".shared-memory.lock").write_text("", encoding="utf-8")
    (real_mem / "notify.env").write_text("TELEGRAM_TARGET=123\n", encoding="utf-8")
    (real_mem / "adc.json").write_text("{}", encoding="utf-8")
    (real_mem / "outside.txt").write_text("ok", encoding="utf-8")
    (real_mem / "topics" / "link.md").symlink_to(real_mem / "outside.txt")

    mem_link = tmp_path / ".shared-memory"
    mem_link.symlink_to(real_mem)

    collected, excluded, missing = gcs_backup.collect_backup_files([("shared-memory", mem_link)])
    arc_names = [name for name, _ in collected]
    assert "shared-memory/MEMORY.md" in arc_names
    assert "shared-memory/topics/incident-secret-scan.md" in arc_names
    assert all(not name.endswith((".lock", ".env", "adc.json", "link.md")) for name in arc_names)
    assert len(excluded) == 4
    assert missing == []


def test_gcs_backup_safe_extract(tmp_path):
    import tarfile

    src_dir = tmp_path / "src"
    (src_dir / "weekly").mkdir(parents=True)
    portfolio = src_dir / "portfolio.json"
    portfolio.write_text('{"cash": 1000}\n', encoding="utf-8")
    weekly = src_dir / "weekly" / "2026-W52.md"
    weekly.write_text("# Week 52\n", encoding="utf-8")

    targets = [("runtime/portfolio.json", portfolio), ("runtime/memory/weekly", src_dir / "weekly")]
    tar_gz = tmp_path / "archive.tar.gz"
    arch = gcs_backup.create_backup_archive(targets, tar_gz)
    assert arch["file_count"] == 2
    restore_dir = tmp_path / "restored"
    ext = gcs_backup.extract_and_verify_archive(tar_gz, restore_dir)
    assert ext["verified_files"] == 2
    cmp_res = gcs_backup.compare_restored_with_sources(restore_dir, ext["manifest_entries"], targets)
    assert cmp_res == {"compared_files": 2, "exact_sha256_matches": 2, "differences": []}

    # Path traversal member in tar is rejected fail-closed.
    evil_tar = tmp_path / "evil.tar.gz"
    with tarfile.open(evil_tar, "w:gz") as tf:
        info = tarfile.TarInfo(name="../escape.txt")
        info.size = 3
        tf.addfile(info, gcs_backup.io.BytesIO(b"bad"))
    with pytest.raises(RuntimeError, match="unsafe archive member path"):
        gcs_backup.extract_and_verify_archive(evil_tar, tmp_path / "evil-out")


def test_gcs_backup_rest_roundtrip_and_failure_cleanup(tmp_path, monkeypatch):
    portfolio = tmp_path / "portfolio.json"
    portfolio.write_text('{"positions": []}\n', encoding="utf-8")
    targets = [("runtime/portfolio.json", portfolio)]
    lock_file = tmp_path / "backup.lock"
    ledger_file = tmp_path / "backup.jsonl"

    bucket_meta = dict(
        gcs_backup.build_bucket_payload("clawock-offsite-backup-us-central1"),
        locationType="region",
    )
    iam_meta = {"bindings": [{"role": "roles/storage.legacyBucketOwner", "members": ["projectOwner:clawock"]}]}
    stored_objects: dict[str, bytes] = {}

    monkeypatch.setattr(gcs_backup._REST, "refresh_access_token", lambda: "fake-token")

    def fake_rest_json(method, url, **_kw):
        if url.endswith("/iam"):
            return iam_meta
        if "/o?" in url or url.endswith("/o"):
            return {
                "items": [
                    {
                        "name": name,
                        "size": str(len(blob)),
                        "storageClass": "STANDARD",
                        "timeCreated": "2026-12-26T20:00:00Z",
                    }
                    for name, blob in stored_objects.items()
                ]
            }
        return bucket_meta

    def fake_upload(url, file_path, **_kw):
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        obj_name = qs["name"][0]
        blob = file_path.read_bytes()
        stored_objects[obj_name] = blob
        return {"name": obj_name, "size": str(len(blob)), "md5Hash": gcs_backup._md5_b64_file(file_path)}

    def fake_download(url, dest_path, **_kw):
        parsed = urllib.parse.urlparse(url)
        obj_name = urllib.parse.unquote(parsed.path.split("/o/", 1)[1])
        blob = stored_objects[obj_name]
        dest_path.write_bytes(blob)
        return len(blob)

    monkeypatch.setattr(gcs_backup._REST, "rest_json", fake_rest_json)
    monkeypatch.setattr(gcs_backup._REST, "rest_upload_file", fake_upload)
    monkeypatch.setattr(gcs_backup._REST, "rest_download_file", fake_download)

    now = datetime(2026, 12, 26, 20, 30, tzinfo=timezone.utc)
    assert not hasattr(gcs_backup, "upload_drive")
    res = gcs_backup.run_backup(
        targets=targets,
        lock_file=lock_file,
        ledger_file=ledger_file,
        execute=True,
        now=now,
    )
    assert res["status"] == "ok"
    assert list(res["destinations"]) == ["gcs"]
    obj, meta = res["destinations"]["gcs"]["objects"]
    assert obj == "daily/clawock-backup-20261227.tar.gz"
    assert stored_objects[obj].startswith(b"\x1f\x8b")
    meta_text = stored_objects[meta].decode()
    assert "portfolio.json" not in meta_text
    assert "positions" not in meta_text

    # CLI exit code depends solely on GCS result.
    cli_rc = gcs_backup.main([
        "backup",
        "--execute",
        "--target", f"runtime/portfolio.json={portfolio}",
        "--lock-file", str(lock_file),
        "--no-ledger",
    ])
    assert cli_rc == 0

    # End-to-end restore from mocked GCS.
    restored_dir = tmp_path / "restored-live"
    rest = gcs_backup.run_restore(
        dest_dir=restored_dir,
        compare_sources=True,
        targets=targets,
    )
    assert rest["status"] == "ok"
    assert rest["meta_verified"] is True
    stored_objects[obj] += b"tamper"
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        gcs_backup.run_restore(dest_dir=tmp_path / "reject")
    assert rest["source_comparison"]["exact_sha256_matches"] == 1
    assert rest["source_comparison"]["differences"] == []

    # Simulated GCS upload failure records error in ledger, alerts once, exits 2, and leaves no dirty temp dir.
    before_tmp = set(Path(gcs_backup.tempfile.gettempdir()).glob("clawock-gcs-backup-*"))
    monkeypatch.setattr(
        gcs_backup._REST,
        "rest_upload_file",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("GCP REST upload HTTP 500: private detail")),
    )
    alerts = []
    monkeypatch.setattr(gcs_backup, "_notify_failure_best_effort", alerts.append)
    failed = gcs_backup.run_backup(
        targets=targets,
        lock_file=lock_file,
        ledger_file=ledger_file,
        execute=True,
        now=now,
        notify_on_failure=True,
    )
    assert failed["status"] == "error"
    assert list(failed["destinations"]) == ["gcs"]
    assert failed["destinations"]["gcs"]["status"] == "error"
    assert len(alerts) == 1 and "gcs" in alerts[0]
    assert "private detail" not in ledger_file.read_text()
    fail_rc = gcs_backup.main([
        "backup",
        "--execute",
        "--target", f"runtime/portfolio.json={portfolio}",
        "--lock-file", str(lock_file),
        "--no-ledger",
    ])
    assert fail_rc == 2
    after_tmp = set(Path(gcs_backup.tempfile.gettempdir()).glob("clawock-gcs-backup-*"))
    assert after_tmp == before_tmp
    ledger_rows = [json.loads(line) for line in ledger_file.read_text(encoding="utf-8").splitlines()]
    assert [r["status"] for r in ledger_rows] == ["ok", "error"]


def test_google_benefits_readme_contains_no_personal_email():
    import re

    readme = (TOOLS_DIR / "README.md").read_text(encoding="utf-8")
    assert "@gmail.com" not in readme.lower()
    assert re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", readme) == []


def test_vertex_public_batch_thinking_budget_and_thought_filtering(monkeypatch):
    seen_payloads = []
    monkeypatch.setattr(vertex_batch._REST, "refresh_access_token", lambda: "fake-token")

    def fake_rest(method, url, *, payload=None, **_kw):
        seen_payloads.append(payload)
        return {
            "modelVersion": "gemini-3.5-flash",
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {
                        "parts": [
                            {"text": "internal scratchpad", "thought": True},
                            {"text": "Clean final answer."},
                        ]
                    },
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 100,
                "candidatesTokenCount": 20,
                "thoughtsTokenCount": 0,
            },
        }

    monkeypatch.setattr(vertex_batch._REST, "rest_json", fake_rest)
    res = vertex_batch.vertex_generate_text(
        "Summarize public text",
        model="gemini-3.5-flash",
        max_output_tokens=2048,
        thinking_budget=0,
    )
    assert seen_payloads[0]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    assert res["text"] == "Clean final answer."
    assert res["finish_reason"] == "STOP"
    assert res["candidates_tokens"] == 20
    assert res["thoughts_tokens"] == 0

    with pytest.raises(ValueError, match="thinking_budget"):
        vertex_batch.vertex_generate_text("hello", thinking_budget=-1)


def _sample_valid_en_recap() -> str:
    return "\n".join(
        [
            "## 1. NAV & Performance",
            "- Total portfolio NAV fell from $9,515.71 to $8,133.72 (-$1,381.99 or -14.52%) during 2026-11-16 to 2026-11-20.",
            "- US leg dropped -16.71% (-$532.59) led by SPCH and RKLX; HK leg dropped -13.43% (-HK$6,666.60) led by 07226 and 00100 while 07709 gained +HK$1,206.",
            "",
            "## 2. Decisions & Execution Gaps",
            "- Nine settled decision records grouped into 4 strategy sets all triggered, yet all three active deleveraging swaps failed to execute in the real account.",
            "- Unexecuted swaps included 07226 to 03033, 07709 to SKHY, and RKLX to RKLB, leaving leveraged path risk intact.",
            "",
            "## 3. Risk Profile",
            "- Combined 30-day annualized volatility stood at 65.54%, max drawdown at -33.60%, Sharpe at -4.5707, and 95% VaR at -6.90% (excluding 2026-11-20).",
            "- SPCH (28.71% weight) and 00100 (27.17% weight) contributed 76.62% of total portfolio risk across 2.35 effective bets.",
            "",
            "## 4. Next Week Watchlist",
            "- RKLX to RKLB: sell 30 shares of RKLX; buy 5 shares of RKLB if above 53.661, else hold cash.",
            "- 07709 to SKHY: sell 100 shares of 07709 on the triggered -18% hard stop; buy 1 share of SKHY and do not add a second below 122.2.",
            "- 07226 to 03033: swap 8,200 shares of 07226 into 03033 if floating loss hits -57.8% or Hang Seng Tech breaks 3,706.3.",
        ]
    )


def test_weekly_en_recap_quality_gate_and_path_guardrails(tmp_path):
    source = "# 2026-W47\nSPCH 07226 00100 07709 RKLX 03033\n"
    good = _sample_valid_en_recap()
    assert weekly_recap.validate_recap_draft(good, source_markdown=source, finish_reason="STOP") == []

    # Truncation (MAX_TOKENS) is rejected.
    trunc_issues = weekly_recap.validate_recap_draft(good, source_markdown=source, finish_reason="MAX_TOKENS")
    assert any("finish_reason" in i for i in trunc_issues)

    # Leaked CJK / full-width punctuation is rejected.
    cjk_issues = weekly_recap.validate_recap_draft(
        good.replace("$9,515.71", "9,515.71 美元"), source_markdown=source, finish_reason="STOP"
    )
    assert any("CJK" in i for i in cjk_issues)

    # Preamble, LaTeX, and missing heading are rejected.
    bad = (
        "Here is the summary:\n"
        + good.replace("## 4. Next Week Watchlist", "## 4. Next")
        + "\n- US $\\beta$ is 3.62."
    )
    bad_issues = weekly_recap.validate_recap_draft(bad, source_markdown=source, finish_reason="STOP")
    assert any("preamble" in i for i in bad_issues)
    assert any("LaTeX" in i for i in bad_issues)
    assert any("missing required heading" in i for i in bad_issues)

    # Refuses patrol caller, symlinks, and private/runtime paths.
    with pytest.raises(SystemExit) as exc:
        weekly_recap.main(["--task-kind", "patrol"])
    assert exc.value.code == 2

    target = tmp_path / "2026-W47.md"
    target.write_text(source, encoding="utf-8")
    link = tmp_path / "2026-W46.md"
    link.symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        weekly_recap.read_public_weekly_from_file(link)

    private_weekly = tmp_path / "runtime" / "memory" / "2026-W47.md"
    private_weekly.parent.mkdir(parents=True)
    private_weekly.write_text(source, encoding="utf-8")
    with pytest.raises(ValueError, match="private/sensitive"):
        weekly_recap.read_public_weekly_from_file(private_weekly)


def test_weekly_en_recap_dry_run_execute_and_idempotency(tmp_path, monkeypatch, capsys):
    source = "# 2026-W47\nSPCH RKLX 07226 00100 07709 03033\nNAV fell from 9,515.71 to 8,133.72."
    pub_file = tmp_path / "2026-W47.md"
    pub_file.write_text(source, encoding="utf-8")
    out_dir = tmp_path / "drafts"

    # 1. Default dry-run makes zero network calls.
    rc = weekly_recap.main(["--input", str(pub_file), "--output-dir", str(out_dir)])
    assert rc == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["dry_run"] is True
    assert dry["weeks_to_generate"] == 1
    assert dry["thinking_budget"] == 0
    assert not (out_dir / "2026-W47.en.md").exists()

    # 2. Mocked --execute verifies billing, writes draft atomically, and appends spend ledger.
    vertex_calls = []
    monkeypatch.setattr(weekly_recap._VPB._REST, "refresh_access_token", lambda: "fake-token")

    def fake_rest(method, url, *, payload=None, **_kw):
        host = urllib.parse.urlparse(url).hostname
        if host == "cloudbilling.googleapis.com":
            return {
                "billingEnabled": True,
                "billingAccountName": f"billingAccounts/{weekly_recap._VPB.DEFAULT_BILLING_ACCOUNT}",
            }
        if host == "aiplatform.googleapis.com":
            vertex_calls.append(payload)
            return {
                "modelVersion": "gemini-3.5-flash",
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {"parts": [{"text": _sample_valid_en_recap()}]},
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 4000,
                    "candidatesTokenCount": 900,
                    "thoughtsTokenCount": 0,
                },
            }
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(weekly_recap._VPB._REST, "rest_json", fake_rest)

    rc = weekly_recap.main(["--input", str(pub_file), "--output-dir", str(out_dir), "--execute"])
    assert rc == 0
    live = json.loads(capsys.readouterr().out)
    assert live["dry_run"] is False
    assert live["results"][0]["status"] == "written"
    assert len(vertex_calls) == 1
    assert vertex_calls[0]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}

    draft_path = out_dir / "2026-W47.en.md"
    draft_text = draft_path.read_text(encoding="utf-8")
    assert "lang: en" in draft_text
    assert f"source_sha256: {weekly_recap.sha256_text(source)}" in draft_text
    assert "## 1. NAV & Performance" in draft_text
    ledger_rows = [
        json.loads(line)
        for line in (out_dir / "spend-ledger.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(ledger_rows) == 1
    assert ledger_rows[0]["cmd"] == "weekly-en-recap:2026-W47"

    # 3. Re-running without --force skips unchanged source and makes zero Vertex calls.
    rc = weekly_recap.main(["--input", str(pub_file), "--output-dir", str(out_dir), "--execute"])
    assert rc == 0
    rerun = json.loads(capsys.readouterr().out)
    assert rerun["results"][0]["status"] == "skipped_unchanged"
    assert rerun["est_usd"] == 0.0
    assert len(vertex_calls) == 1


def test_weekly_publication_requires_matching_safe_draft(monkeypatch):
    monkeypatch.syspath_prepend(str(TOOLS_DIR))
    publisher = _load("publish_weekly_en")
    source = "SPCH 07226 00100 07709 RKLX 03033"
    draft = weekly_recap.render_draft_document(
        week_id="2026-W47", body=_sample_valid_en_recap(),
        source_sha256=weekly_recap.sha256_text(source), source_ref="origin/data-plane",
        model=weekly_recap.DEFAULT_MODEL, generated_at_utc="2026-12-26T00:00:00Z")
    page = publisher.article("2026-W47", source, draft, "2026-12-26")
    assert "Draft" not in page and "lang: en" in page and "last_modified_at: 2026-12-26" in page
    assert page.index("**Scope**") < page.index("**Verification**") < page.index(weekly_recap.REQUIRED_HEADINGS[0])
    for bad in (draft + "{{ site }}", draft + "<script>", draft.replace("2026-W47", "2026-W48")):
        with pytest.raises(ValueError):
            publisher.article("2026-W47", source, bad, "2026-12-26")
    with pytest.raises(ValueError):
        publisher.article("2026-W47", source + " corrected", draft, "2026-12-26")
    name = "memory/weekly/2026-W47-en.md"
    archive = publisher.brief_archive
    archive.verify({name: page, archive.INDEX: archive.update_index(None, {name: page})})


@pytest.mark.parametrize("problem", ["missing", "duplicate", "reserved", "unreadable"])
def test_backup_rejects_incomplete_snapshot_before_upload(tmp_path, monkeypatch, problem):
    source = tmp_path / "data"
    source.write_text("sample")
    targets = [("data", source)]
    if problem == "missing":
        targets.append(("ledger", tmp_path / "absent"))
    elif problem == "duplicate":
        targets.append(("data", source))
    elif problem == "reserved":
        targets.append(("manifest.sha256", source))
    else:
        def fail_walk(*args, **kwargs):
            if kwargs.get("onerror"):
                kwargs["onerror"](PermissionError())
            return []

        monkeypatch.setattr(gcs_backup.os, "walk", fail_walk)
        targets.append(("tree", tmp_path))
    monkeypatch.setattr(gcs_backup, "upload_gcs", lambda *a, **kw: pytest.fail("partial upload"))
    alerts = []
    monkeypatch.setattr(gcs_backup, "_notify_failure_best_effort", alerts.append)
    with pytest.raises(RuntimeError, match="backup"):
        gcs_backup.run_backup(targets=targets, execute=True, notify_on_failure=True,
                              lock_file=tmp_path / "lock", ledger_file=tmp_path / "ledger")
    assert len(alerts) == 1
    assert "备份失败\n目标 · archive\n错误 · RuntimeError" in alerts[0]
    assert json.loads((tmp_path / "ledger").read_text())["status"] == "error"


@pytest.mark.parametrize("response", [
    {"jobComplete": False},
    {},
    {"jobComplete": True, "pageToken": "more"},
    {"jobComplete": True, "totalRows": "1", "rows": []},
])
def test_billing_summary_rejects_incomplete_query(monkeypatch, response):
    monkeypatch.setattr(gcp_guard._REST, "refresh_access_token", lambda: "unused")
    monkeypatch.setattr(gcp_guard._REST, "rest_json", lambda *a, **kw: response)
    with pytest.raises(RuntimeError, match="incomplete"):
        gcp_guard.run_credits_query(dry_run=False, backend="rest")


def test_public_minimax_first(tmp_path, monkeypatch, capsys):
    from clawock.automation import llm

    path = tmp_path / "public.txt"
    path.write_text("Public text\n")
    args = ["--minimax-first", "--execute", "summarize", "--input", str(path)]
    calls = []

    def primary(**kwargs):
        calls.append("primary")
        if "Second" in kwargs["user"]:
            raise RuntimeError("all LLM providers failed: minimax[timeout]")
        return "OK"

    def fallback(prompt, **kwargs):
        calls.append(kwargs["model"])
        return {"usage": {}, "est_usd": 0, "finish_reason": "STOP", "text": "OK"}

    monkeypatch.setattr(llm, "chat", primary)
    monkeypatch.setattr(vertex_batch._REST, "refresh_access_token", lambda: calls.append("adc") or "fake")
    monkeypatch.setattr(vertex_batch, "verify_credit_project_billing", lambda *a, **kw: calls.append("billing"))
    monkeypatch.setattr(vertex_batch, "vertex_generate_text", fallback)
    vertex_batch.main(args[:1] + args[2:])
    assert json.loads(capsys.readouterr().out)["dry_run"]
    assert not calls
    vertex_batch.main(args)
    assert json.loads(capsys.readouterr().out)["vertex_count"] == 0
    assert calls == ["primary"]
    calls.clear()
    path.write_text("Public text\nSecond item\n")
    vertex_batch.main(args)
    result = json.loads(capsys.readouterr().out)
    assert calls == ["primary", "primary", "adc", "billing", "gemini-3.1-flash-lite"]
    assert [r["provider"] for r in result["results"]] == ["minimax", "google-vertex"]
    assert result["vertex_count"] == 1
    with pytest.raises(ValueError, match="private"):
        vertex_batch.main(args[:-1] + [str(tmp_path / "portfolio.json")])
    with pytest.raises(RuntimeError, match="output validation"):
        vertex_batch.main(["--minimax-first", "--execute", "classify", "--labels", "a,b",
                           "--input", str(path)])
    assert calls[-3:] == ["adc", "billing", "gemini-3.1-flash-lite"]


def test_public_vertex_standard_text_costs():
    assert vertex_batch.estimate_cost_usd(1_000_000, 1_000_000, "gemini-3.1-flash-lite") == 1.75
    assert vertex_batch.estimate_cost_usd(1_000_000, 1_000_000, "gemini-3.5-flash-lite") == 2.80


def test_google_benefits_scripts_share_gcp_rest_without_duplicate_loader():
    for name, mod in (
        ("gcp_cost_guard", gcp_guard),
        ("gemini_free_batch", gemini_batch),
        ("offsite_backup", gcs_backup),
        ("vertex_public_batch", vertex_batch),
    ):
        assert not hasattr(mod, "_load_rest_helper"), f"{name} should not copy _load_rest_helper"
        assert Path(mod._REST.__file__).resolve() == (TOOLS_DIR / "_gcp_rest.py").resolve()
        assert callable(mod._REST.refresh_access_token)
        assert callable(mod._REST.rest_json)
