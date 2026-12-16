import json
from datetime import datetime

from clawock.harness import brief_watchdog as watchdog
from clawock.harness import brief_postflight as post
from clawock.reporting import morning


def test_only_complete_same_generation_drafts_reach_postflight(tmp_path):
    paths = {k: tmp_path / k for k in ("plan", "judgment", "insights")}
    receipt = {"context_id": "fresh", "context": {"author_paths": paths}}
    data = {k: {"context_generation_id": "fresh"} for k in paths}
    data["insights"]["context_generation_id"] = "old"
    status = morning.save(tmp_path, receipt, {}, json.dumps(data))
    assert morning.submission_flags(status) == ["--data-only"]
    assert not list(tmp_path.iterdir())
    data["insights"]["context_generation_id"] = "fresh"
    assert morning.save(tmp_path, receipt, {}, json.dumps(data)) == "authored"
    assert {k: json.loads(p.read_text()) for k, p in paths.items()} == data


def test_morning_recovery_reads_host_attempt(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "WS", tmp_path)
    name = "盘前深度简报"
    read = watchdog.BriefCronRead(
        {"name": name, "enabled": False, "id": "disabled"}, "sqlite"
    )
    monkeypatch.setattr(watchdog, "brief_cron_job_state", lambda: read)
    now = datetime.now(watchdog.HKT)
    ledger = tmp_path / "logs/cron-runs/daily-deep-brief.jsonl"
    ledger.parent.mkdir(parents=True)
    common = dict(ts=now.isoformat(), job=name, tag="first")
    ledger.write_text(json.dumps(dict(common, event="start")) + "\n")
    running = watchdog._safe_brief_cron_job_state()
    assert running.source == "runner_ledger"
    assert (
        watchdog.cron_run_ended_in_failure(running.job, now.date().isoformat()) is None
    )
    with ledger.open("a") as f:
        f.write(json.dumps(dict(common, event="end", exit=2)) + "\n")
    ended = watchdog._safe_brief_cron_job_state()
    assert watchdog.cron_run_ended_in_failure(ended.job, now.date().isoformat())
    assert ended.job["runner_argv"][1:4] == ["--job", name, "--ledger"]


def test_data_only_uses_existing_delivery_without_publishing(tmp_path, monkeypatch):
    monkeypatch.setattr(post, "WS", tmp_path)
    monkeypatch.setattr(post, "already_delivered", lambda *a: False)
    monkeypatch.setattr(post, "run_usage_footer", lambda **k: "")
    monkeypatch.setattr(post.risk_notices, "review", lambda *a: None)
    monkeypatch.setattr(post, "brief_delivered_channels", lambda *a: (False, False))
    monkeypatch.setattr(
        post, "maybe_commit", lambda *a, **k: (_ for _ in ()).throw(AssertionError())
    )
    sent = []
    monkeypatch.setattr(
        post,
        "send_per_policy",
        lambda kind, message, **k: (sent.append(message) or True, "dry", True),
    )
    delivery = post._deliver_brief(
        "2026-12-16",
        "盘前深度简报",
        tmp_path / "missing",
        "data_only",
        "fail",
        {"tickers": {}},
        None,
        dry_run=True,
        data_only=True,
    )
    assert delivery.wechat_sent and not delivery.publication[0]
    assert len(sent) == 1 and "完整简报校验尚未通过" in sent[0]


def test_single_missing_brace_still_requires_a_complete_envelope():
    import pytest

    assert morning._envelope('{"rows":[{"a":1]}') == {"rows": [{"a": 1}]}
    with pytest.raises(ValueError):
        morning._envelope('{"rows":[{"a":1]')
