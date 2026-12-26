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
    monkeypatch.setattr(gcs_backup, "upload_drive", lambda paths, day: {"ids": {}})
    res = gcs_backup.run_backup(
        targets=targets,
        lock_file=lock_file,
        ledger_file=ledger_file,
        execute=True,
        now=now,
    )
    assert res["status"] == "ok"
    obj, meta = res["destinations"]["gcs"]["objects"]
    assert obj == "daily/clawock-backup-20261227.tar.gz"
    assert stored_objects[obj].startswith(b"\x1f\x8b")
    meta_text = stored_objects[meta].decode()
    assert "portfolio.json" not in meta_text
    assert "positions" not in meta_text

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

    # Simulated upload failure records error in ledger and leaves no dirty temp dir.
    before_tmp = set(Path(gcs_backup.tempfile.gettempdir()).glob("clawock-gcs-backup-*"))
    monkeypatch.setattr(
        gcs_backup._REST,
        "rest_upload_file",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("GCP REST upload HTTP 500: boom")),
    )
    alerts = []
    monkeypatch.setattr(gcs_backup, "_notify_failure_best_effort", alerts.append)
    kwargs = dict(targets=targets, lock_file=lock_file, ledger_file=ledger_file,
                  execute=True, now=now, notify_on_failure=True)
    failed = gcs_backup.run_backup(**kwargs)["destinations"]
    assert failed["gcs"]["status"] == "error" and failed["drive"]["status"] == "ok"
    monkeypatch.setattr(gcs_backup._REST, "rest_upload_file", fake_upload)

    def deny(*args):
        raise RuntimeError("HTTP 403 private detail")

    monkeypatch.setattr(gcs_backup, "upload_drive", deny)
    failed = gcs_backup.run_backup(**kwargs)["destinations"]
    assert failed["drive"]["status"] == "error" and failed["gcs"]["status"] == "ok"
    assert len(alerts) == 2 and "gcs" in alerts[0] and "drive" in alerts[1]
    assert "private detail" not in ledger_file.read_text()
    after_tmp = set(Path(gcs_backup.tempfile.gettempdir()).glob("clawock-gcs-backup-*"))
    assert after_tmp == before_tmp
    ledger_rows = [json.loads(line) for line in ledger_file.read_text(encoding="utf-8").splitlines()]
    assert [r["status"] for r in ledger_rows] == ["ok", "error", "error"]


def test_google_benefits_readme_contains_no_personal_email():
    import re

    readme = (TOOLS_DIR / "README.md").read_text(encoding="utf-8")
    assert "@gmail.com" not in readme.lower()
    assert re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", readme) == []


def test_drive_daily_replace_verify_and_retention(tmp_path, monkeypatch):
    b = gcs_backup
    monkeypatch.setattr(b._REST, "refresh_access_token", lambda *a: "fake")
    common = dict(shared=False, ownedByMe=True, appProperties=b.MARKER, mimeType="application/gzip")
    folder = dict(common, id="parent", name="clawock-backup", mimeType=b.FOLDER)
    rows = [dict(common, id="old", name="clawock-backup-20261126.tar.gz"),
            dict(common, id="keep", name="clawock-backup-20261125.tar.gz", appProperties={})]
    data = {}
    paths = [tmp_path / ("clawock-backup-20261226." + ext) for ext in ("tar.gz", "meta.json")]
    day = datetime(2026, 12, 26).date()

    def api(method, url, **kw):
        if method == "DELETE":
            assert url.endswith("/old")
            rows.pop(0)
            return {}
        if "/about" in url:
            return {"storageQuota": {"usage": "10"}}
        return {"files": [folder] if "root" in url else rows}

    def put(token, parent, path, existing):
        assert parent == "parent"
        if not existing:
            existing = dict(common, name=path.name, id=f"id{len(data)}")
            rows.append(existing)
        data[existing["id"]] = path.read_bytes()
        return existing["id"]

    def download(url, dest, **kw):
        dest.write_bytes(data[url.split("/")[-1].split("?")[0]])

    monkeypatch.setattr(b._REST, "rest_json", api)
    monkeypatch.setattr(b._REST, "rest_download_file", download)
    monkeypatch.setattr(b, "drive_put", put)
    for value in (b"first", b"second"):
        for path in paths:
            path.write_bytes(value)
        result = b.upload_drive(paths, day)
        assert len(result["verified_sha256"]) == 2
        assert len(rows) == 3 and rows[0]["id"] == "keep"
        assert list(data.values()) == [value, value]
    monkeypatch.setattr(b._REST, "rest_download_file", lambda url, dest, **kw: dest.write_bytes(b"bad"))
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        b.upload_drive(paths, day)
    folder["shared"] = True
    with pytest.raises(RuntimeError, match="shared"):
        b.upload_drive(paths, day)
