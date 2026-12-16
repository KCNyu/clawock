import json

import pytest

from clawock.reporting import intraday, run
from clawock.scheduling import execution_for_job, load_contract


@pytest.mark.parametrize(
    "mode,status", [("no_change", "no_change"), ("unchanged_receipt", "pass")]
)
def test_short_circuit(tmp_path, monkeypatch, mode, status):
    job = {"name": "盘中盯盘", "market": "hk"}
    job["_execution_profile"] = execution_for_job(load_contract(), job)
    args = run.build_parser().parse_args(
        ["--job", job["name"], "--workspace", str(tmp_path)]
    )
    args.ledger = tmp_path / "ledger"
    run._apply_slot_profile(args, job)

    def prepare(args, argv, timeout):
        assert argv[:2] == ["intraday", "prepare"]
        return (
            0,
            {"stage": "submit", "status": status, "context": {"delivery_mode": mode}},
            "",
        )

    monkeypatch.setattr(run, "_clawock", prepare)
    assert run._packet_pipeline(args, job, "test") == 0
    assert json.loads(args.ledger.read_text())["status"] == status


def test_review_and_unchanged(tmp_path):
    prose, side = tmp_path / "prose", tmp_path / "side"
    receipt = {
        "context": {
            "prose_path": str(prose),
            "sidecar_path": str(side),
            "authoring": {
                "next_trigger_refs": {
                    "A": {"above": "[[/ctx/trigger_prices/A/0|above]]"}
                }
            },
        }
    }
    assert (
        intraday.save(
            tmp_path, receipt, {"delivery_mode": "review_candidate"}, "SILENT"
        )
        == "silent"
    )
    assert prose.read_bytes() == b"SILENT" and not side.exists()
    intraday.save(
        tmp_path,
        receipt,
        {"delivery_mode": "full_delta", "semantic_unchanged": True},
        "",
    )
    assert "本档无实质变化" in prose.read_text()
    assert "下一触发：[[/ctx/trigger_prices/A/0|above]]" in prose.read_text()


def test_authored_ticker_is_bound_and_sidecar_stays_narrative(tmp_path, monkeypatch):
    path = tmp_path / "prose"
    side = tmp_path / "side"
    context = {"prose_path": str(path), "sidecar_path": str(side)}
    ctx = {"delivery_mode": "full_delta", "full_holdings": [{"ticker": "ABC"}]}
    monkeypatch.setattr(intraday.post, "prepare_prose", lambda *a: ("", "", [], ()))
    data = {"status_banner": "等待确认", "movers": {"ABC": "未有归因"}}
    draft = {
        "prose": "▎我的看法\nABC等待确认。\n下一触发：[[/ctx/trigger_prices/ABC/0|above]]",
        "sidecar": data,
    }
    assert (
        intraday.save(tmp_path, {"context": context}, ctx, json.dumps(draft))
        == "authored"
    )
    assert "[[/ctx/full_holdings/0/ticker]]" in path.read_text()
    assert "[[/ctx/trigger_prices/ABC/0|above]]" in path.read_text()
    assert json.loads(side.read_text()) == data
