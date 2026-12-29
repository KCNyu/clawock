import json
from datetime import datetime

from clawock.harness import brief_watchdog as watchdog
from clawock.harness import brief_postflight as post
from clawock.reporting import morning

CURRENT = {"prose_claims_version": 2}


def test_only_complete_same_generation_drafts_reach_postflight(tmp_path):
    paths = {k: tmp_path / k for k in ("plan", "judgment", "insights")}
    receipt = {"context_id": "fresh", "context": {"author_paths": paths}}
    data = {k: {"context_generation_id": "fresh"} for k in paths}
    data["insights"]["context_generation_id"] = "old"
    status = morning.save(tmp_path, receipt, CURRENT, json.dumps(data))
    assert morning.submission_flags(status) == ["--data-only"]
    assert not list(tmp_path.iterdir())
    data["insights"]["context_generation_id"] = "fresh"
    assert morning.save(tmp_path, receipt, CURRENT, json.dumps(data)) == "authored"
    assert {k: json.loads(p.read_text()) for k, p in paths.items()} == data


def test_swap_legs_supersede_only_unordered_core_holds(tmp_path):
    paths = {k: tmp_path / k for k in ("plan", "judgment", "insights")}
    receipt = {"context_id": "fresh", "context": {"author_paths": paths}}
    common = dict(
        strategy_id="risk_rebalance",
        driven_by="risk_rule",
        decision_group_id="swap-1",
        size={"shares": 100},
    )
    sell = dict(common, ticker="09991", action="cut")
    buy = dict(common, ticker="09992", action="add_only_on_trigger")
    hold = dict(
        ticker="09992",
        strategy_id="core_position",
        action="hold_and_watch",
        size={"shares": 0, "pct": 0},
    )
    other = dict(hold, ticker="09993")
    pair = [sell, buy]

    def save(rows, expected, repairs):
        data = {
            "plan": {"schema_version": 2, "decisions": rows},
            "judgment": {"schema_version": 3},
            "insights": {"schema_version": 1},
        }
        detail = {}
        assert (
            morning.save(tmp_path, receipt, CURRENT, json.dumps(data), detail)
            == "authored"
        )
        assert json.loads(paths["plan"].read_text())["decisions"] == expected
        assert detail["repairs"] == repairs

    save(pair, pair, [])
    save([sell, buy, hold, other], [sell, buy, other], ["skipped_swap_core_hold"])
    save([hold, other, sell, buy], [other, sell, buy], ["skipped_swap_core_hold"])
    save(
        [sell, dict(hold, ticker="09991", leg="HK"), buy],
        pair,
        ["skipped_swap_core_hold"],
    )
    for rows in (
        [buy, hold],
        [sell, dict(buy, decision_group_id="different"), hold],
        [sell, buy, dict(hold, leg="US")],
        [sell, buy, dict(hold, decision_group_id="another")],
        [sell, buy, dict(hold, size={"shares": 10})],
        [sell, buy, dict(buy, action="cut")],
    ):
        save(rows, rows, [])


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
        verified_context={"portfolio": {"portfolios": {
            "hk_stocks": {"holdings": [], "total_current_value": 1234}}}},
    )
    assert "1,234" in sent[0] and "HKD" in sent[0] and "USD" in sent[0]
    assert delivery.wechat_sent and not delivery.publication[0]
    assert len(sent) == 1 and "完整简报暂未发布" in sent[0] and "我的看法" in sent[0]


def test_single_missing_brace_still_requires_a_complete_envelope():
    import pytest

    assert morning._envelope('{"rows":[{"a":1]}') == {"rows": [{"a": 1}]}
    with pytest.raises(ValueError):
        morning._envelope('{"rows":[{"a":1]')


def test_missing_object_closes_recover_only_a_compact_brief_envelope(tmp_path):
    import pytest

    data = {
        "plan": {
            "schema_version": 2,
            "decisions": [
                {"ticker": "A", "debate": {"x": 1}},
                {"ticker": "B", "debate": {"y": 2}},
            ],
        },
        "judgment": {"portfolio_assessment": "判断"},
        "insights": {"behavioral_review": {"verdict": "检查"}},
    }
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # Omit the decision close before the next sibling object and the outer close.
    broken = raw.replace('{"x":1}},{"ticker":"B"', '{"x":1},{"ticker":"B"')
    assert broken != raw
    broken = broken[:-1]
    result, repairs = morning._envelope_with_repairs(broken)
    assert result == data
    assert repairs == ["missing_object_close", "missing_outer_close"]
    assert morning._envelope_with_repairs(raw) == (data, [])

    receipt = {
        "context_id": "gen",
        "context": {
            "author_paths": {k: tmp_path / k for k in ("plan", "judgment", "insights")}
        },
    }
    detail = {}
    assert morning.save(tmp_path, receipt, CURRENT, broken, detail=detail) == "authored"
    assert detail["repairs"] == ["missing_object_close", "missing_outer_close"]
    saved = json.loads((tmp_path / "plan").read_text())
    assert saved == {**data["plan"], "context_generation_id": "gen"}

    # Anything ambiguous or not matching the brief envelope still fails closed.
    for bad in (
        broken.replace("\n", "").replace(":", ":\n", 1),  # multi-line repair shape
        raw.replace('"judgment":', '"judgment": ' * 2),
        raw.replace('{"x":1}},{"ticker":"B"', '{"x":1,}{"ticker":"B"')[:-1],
        raw.replace('"plan"', '"other"', 1)[:-1],
        raw[:-2],
        raw.replace('"ticker":"A"', '"ticker":"A","ticker":"C"')[:-1],
    ):
        with pytest.raises(ValueError):
            morning._envelope(bad)


def test_brief_save_records_ledger_reason_without_changing_valid_output(tmp_path):
    data = {k: {"context_generation_id": "gen"} for k in ("plan", "judgment", "insights")}
    receipt = {
        "context_id": "gen",
        "context": {
            "author_paths": {k: tmp_path / k for k in ("plan", "judgment", "insights")}
        },
    }
    detail = {}
    raw = json.dumps(data, ensure_ascii=False)
    assert morning.save(tmp_path, receipt, CURRENT, raw, detail=detail) == "authored"
    assert detail["repairs"] == [] and detail["fallback_reason"] is None
    assert {k: json.loads((tmp_path / k).read_text()) for k in data} == data

    stale = {k: {"context_generation_id": "old"} for k in data}
    detail = {}
    assert (
        morning.save(tmp_path, receipt, CURRENT, json.dumps(stale), detail=detail)
        == "fallback_deterministic_card"
    )
    assert detail["fallback_reason"].startswith("stale_")
    detail = {}
    assert morning.save(tmp_path, receipt, CURRENT, "", detail=detail) == "fallback_deterministic_card"
    assert detail["fallback_reason"] == "no_writer_output"


def test_duplicate_fields_never_choose_a_last_value_or_write_drafts(tmp_path):
    paths = {k: tmp_path / k for k in ("plan", "judgment", "insights")}
    receipt = {"context_id": "gen", "context": {"author_paths": paths}}
    raw = ('{"plan":{"decisions":[{"debate":{"judge":"A","judge":"B"}}]},'
           '"judgment":{"ok":1},"insights":{"ok":1}}')
    for text in (raw, raw.replace("}}]", "}]"), raw[:-1],
                 raw.replace('"judge":"A","judge":"B"', '"shares":1,"shares":2')):
        detail = {}
        assert morning.save(tmp_path, receipt, CURRENT, text, detail) == "fallback_deterministic_card"
        assert detail["fallback_reason"] == "duplicate_key"
        assert not any(path.exists() for path in paths.values())


def test_private_drafts_keep_values_and_legacy_plan_keeps_format(tmp_path):
    scratch = tmp_path / "memory" / ".tmp"
    paths = {k: scratch / k for k in ("plan", "judgment", "insights")}
    receipt = {"context_id": "gen", "context": {"author_paths": paths}}
    data = {k: {"context_generation_id": "gen", "nested": ["判断", 1]} for k in paths}
    for public in (False, True):
        if public:
            paths["plan"] = tmp_path / "memory" / "plan.json"
        assert morning.save(tmp_path, receipt, CURRENT, json.dumps(data)) == "authored"
        for key, path in paths.items():
            text = path.read_text()
            assert json.loads(text) == data[key]
            if public and key == "plan":
                assert text == json.dumps(data[key], ensure_ascii=False, indent=2) + "\n"
            else:
                assert len(text.splitlines()) == 1


def test_mixed_sibling_and_array_repairs_recheck_unique_keys():
    import pytest

    raw = ('{"plan":{"decisions":[{"debate":{"judge":"a"}},{"debate":{"judge":"b"}}]},'
           '"judgment":{"ok":1},"insights":{"ok":1}}')
    broken = raw.replace('}},{"debate"', '},{"debate"').replace('}}]', '}]')
    assert morning._envelope(broken) == json.loads(raw)
    with pytest.raises(ValueError, match="ambiguous"):
        morning._envelope(broken.replace('"ok":1', '"ok":1,"ok":2'))


def test_decision_bindings_keep_event_ids_local_and_pair_both_legs():
    from clawock.reporting.morning import decision_bindings

    packet = {"swap_mandates": [{"from_ticker": "A", "to_ticker": "B"},
                                {"from_ticker": "C", "to_ticker": "D"}],
              "tickers": {"A": {"evidence": [{"event_id": "e"}]}, "B": {}}}
    bindings = decision_bindings(packet)
    assert bindings["swap_pairs"] == [
        {"sell": "A", "buy": "B", "decision_group_id": "swap-1"},
        {"sell": "C", "buy": "D", "decision_group_id": "swap-2"},
    ]
    assert bindings["catalyst_event_ids"] == {"A": ["e"], "B": []}


def test_morning_static_contract_precedes_verified_generation_data(tmp_path):
    import hashlib
    from pathlib import Path

    meta = {"generation_id": "g"}
    row = {"ticker": "A", "constraints": {"lot_size": 100}, "evidence": [{"event_id": "e"}]}
    path = tmp_path / "packet.json"
    path.write_text(json.dumps({"_meta": meta, "tickers": {"A": row}}))
    entry = dict(meta, path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(dict(meta, tools={"decision_packet": entry})))
    receipt = {"context_id": "g", "context": {"manifest": manifest, "authoring": {}}}
    prompt = morning.prompt(Path(__file__).resolve().parents[1], receipt, meta)
    assert "换仓两腿已覆盖的标的跳过 core hold" in prompt
    assert "同一股票同一天允许多条决策" not in prompt
    assert "同股同日的不同 strategy 必须保留为不同 decision" not in prompt
    payload = json.loads(prompt.rsplit("\n", 1)[1])
    assert list(payload)[:2] == ["output_contract", "decision_bindings"]
    assert payload["decision_bindings"]["catalyst_event_ids"] == {"A": ["e"]}
    assert payload["packet"]["tickers"]["A"]["constraints"] == row["constraints"]
    assert "constraints" not in payload["summary"]["tickers"][0]


def test_swap_reference_uses_packet_fx_and_whole_lots():
    target = {"leg": "US", "facts": {"current_price": 10}, "constraints": {"lot_size": 2}}
    mandate = {"from_ticker": "A", "to_ticker": "B", "max_value": 390, "currency": "HKD"}
    facts = {"tickers": {}, "swap_targets": {"B": target}, "swap_mandates": [mandate]}

    def pair():
        return morning.decision_bindings(facts)["swap_pairs"][0]

    assert "max_shares_at_reference" not in pair()
    facts["portfolio"] = {"book_totals": {"fx_used": 7.8}}
    assert pair()["max_shares_at_reference"] == 4
    mandate["max_value"] = 155
    assert pair()["max_shares_at_reference"] == 0
    target["leg"] = "HK"
    mandate.update(currency="USD", max_value=10)
    assert pair()["max_shares_at_reference"] == 6
    facts["tickers"] = facts.pop("swap_targets")
    mandate.update(currency="HKD", max_value=60)
    assert pair()["max_shares_at_reference"] == 6
