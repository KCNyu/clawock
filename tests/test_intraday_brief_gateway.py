"""Intraday and brief delivery use the local gateway fast path as report does.

Covers the two postflush adapters, the watchdog backstop/mirror legs, the
fast-vs-CLI receipt/marker parity, and the invariant that an unconfirmed
(unknown) gateway reply is never retried or replayed.
"""
import io
import json
import subprocess
import sys
from contextlib import redirect_stdout

import pytest

from clawock.automation import delivery_receipts as receipts
from clawock.harness import _watchdog_common as common
from clawock.harness import brief_postflight, brief_watchdog
from clawock.harness.chat_card import wechat_market_rows
from clawock.harness import intraday_postflight, intraday_watchdog, report_watchdog
from clawock.providers import gateway_send, notifications, wechat_allowance
from clawock.providers.delivery import OpenClawDelivery

from test_intraday_prose_assembly import PROSE, _ctx


@pytest.fixture
def transport(monkeypatch, tmp_path):
    calls, logs, ledger = [], [], []
    monkeypatch.setenv("CLAWOCK_WORKSPACE", str(tmp_path))
    monkeypatch.delenv("CLAWOCK_REPORT_TRANSPORT", raising=False)
    monkeypatch.delenv("CLAWOCK_DELIVERY_DISABLED", raising=False)
    monkeypatch.setattr(common, "log", logs.append)
    monkeypatch.setattr(common, "telegram_target", lambda: "42")
    monkeypatch.setattr(wechat_allowance, "annotate", lambda to, msg, **kw: (msg + "!",))
    monkeypatch.setattr(wechat_allowance, "record",
                        lambda to, msg, ok, **kw: ledger.append((msg, ok)))
    monkeypatch.setattr(notifications, "gateway_ready", lambda **kw: True)
    monkeypatch.setattr(notifications.time, "sleep", lambda seconds: None)

    def cli(self, cmd):
        calls.append(("cli", cmd[cmd.index("--channel") + 1], cmd[cmd.index("-m") + 1]))
        return 0, '{"messageId": "123"}'

    def gateway(params, timeout):
        calls.append(("rpc", params["channel"], params["message"]))
        return (0, '{"messageId": "123"}'), None

    monkeypatch.setattr(OpenClawDelivery, "_run", cli)
    monkeypatch.setattr(gateway_send, "send_local", gateway)
    return calls, logs, ledger


@pytest.mark.parametrize("module,kind", [
    (intraday_postflight, "intraday"),
    (brief_postflight, "brief"),
])
def test_postflight_adapters_send_both_channels_via_gateway(transport, monkeypatch, tmp_path,
                                                            module, kind):
    calls, logs, ledger = transport
    if module is intraday_postflight:
        monkeypatch.setattr(module, "TMP", tmp_path)
    else:
        monkeypatch.setattr(module, "WS", tmp_path)

    ok, _ = module.send_wechat("openclaw-weixin", "peer", "account", "正文", False)
    tg_ok, _ = module.cosend_telegram("正文", f"intraday-{kind}")

    assert ok is True and tg_ok is True
    assert sorted(calls) == [("rpc", "openclaw-weixin", "正文!"),
                             ("rpc", "telegram", "正文")]
    assert ledger == [("正文!", True)]
    assert [row["message_id"] for row in logs
            if row["action"] == "telegram-cosend"] == ["123"]

    # The explicit CLI switch still restores the old transport.
    calls.clear()
    monkeypatch.setenv("CLAWOCK_REPORT_TRANSPORT", "cli")
    assert module.send_wechat("openclaw-weixin", "peer", "account", "正文", False)[0]
    assert module.cosend_telegram("正文", f"intraday-{kind}")[0]
    assert sorted(calls) == [("cli", "openclaw-weixin", "正文!"),
                             ("cli", "telegram", "正文")]


def test_watchdog_backstop_and_mirror_use_the_same_fast_transport(
        transport, monkeypatch, tmp_path):
    calls, _logs, _ledger = transport
    marker_path = tmp_path / "m.json"
    marker = {"ts": 1, "sent_ok": False, "tg_ok": True,
              "first_line": "title", "out": "ret=-2 prepare failed"}
    marker_path.write_text(json.dumps(marker))
    flag = tmp_path / "watchdog-brief-wechat.done"

    assert common.wechat_backstop(
        "brief", "brief", "card", marker, marker_path, flag, False,
        wechat=brief_watchdog.send_wechat, telegram=brief_watchdog.send_telegram,
        resolve=lambda: ("openclaw-weixin", "peer", "account")) is True
    assert calls == [("rpc", "openclaw-weixin", "card!")]
    assert json.loads(marker_path.read_text())["wechat_backstop"]["ok"] is True

    calls.clear()
    marker_path.unlink()
    flag.unlink()
    assert common.wechat_backstop(
        "intraday", "intraday-hk", "card", {"sent_ok": False, "tg_ok": True},
        marker_path, flag, False,
        wechat=intraday_watchdog.send_wechat, telegram=intraday_watchdog.send_telegram,
        resolve=lambda: ("openclaw-weixin", "peer", "account")) is True
    assert calls == [("rpc", "openclaw-weixin", "card!")]

    calls.clear()
    assert brief_watchdog.send_telegram("42", "mirror", False)[0] is True
    assert intraday_watchdog.send_telegram("42", "mirror", False)[0] is True
    assert report_watchdog.send_telegram("42", "mirror", False)[0] is True
    assert calls == [("rpc", "telegram", "mirror")] * 3


def test_unknown_gateway_reply_is_not_retried_or_played_via_cli(transport, monkeypatch,
                                                                tmp_path):
    calls, _logs, ledger = transport
    monkeypatch.setattr(intraday_postflight, "TMP", tmp_path)

    def timeout(params, timeout):
        calls.append(("rpc", params["channel"], params["message"]))
        raise subprocess.TimeoutExpired("gateway send", timeout)

    monkeypatch.setattr(gateway_send, "send_local", timeout)

    wechat_ok, out, tg_ok = common.send_per_policy(
        "intraday", "正文", tag="intraday-us", market="us",
        wechat=intraday_postflight.send_wechat,
        telegram=intraday_postflight.cosend_telegram,
        resolve=lambda market: ("openclaw-weixin", "peer", "account"))

    assert wechat_ok is True and out.startswith("timed out")
    assert tg_ok is False, "a timed-out Telegram co-send must stay unconfirmed"
    assert sorted(calls) == [("rpc", "openclaw-weixin", "正文!"),
                             ("rpc", "telegram", "正文")]
    assert ledger == [("正文!", True)]
    assert not [c for c in calls if c[0] == "cli"], "unknown must not fall back to CLI"


@pytest.mark.usefixtures("historical_publication_replay")
def test_intraday_fast_and_cli_paths_write_the_same_marker(transport, monkeypatch, tmp_path):
    calls, logs, ledger = transport
    pf = intraday_postflight
    monkeypatch.setattr(pf, "TMP", tmp_path)
    monkeypatch.setattr(pf, "WS", tmp_path)
    monkeypatch.setattr(pf, "resolve_wechat_target",
                        lambda market: ("openclaw-weixin", "peer", "account"))
    monkeypatch.setattr(pf.trading_calendar, "intraday_closed_reason", lambda *_a, **_k: None)
    monkeypatch.setattr(pf.cron_heartbeat, "record", lambda *a, **kw: None)
    monkeypatch.setattr(pf.cron_heartbeat, "unpushed_commits", lambda **_: 0)
    monkeypatch.setattr(pf.cron_heartbeat, "unpushed_oldest_hours", lambda: None)
    monkeypatch.setattr(pf, "publish_data_plane", lambda market, **_: ("current", False, None))
    monkeypatch.setattr(pf, "run_usage_append", lambda message, **_: message)
    monkeypatch.setattr(pf.intraday_delta, "persist_delivered_state", lambda *a, **k: None)
    monkeypatch.setattr(pf.risk_notices, "record", lambda *a, **k: None)
    ctx = _ctx(context_id="abc123def456",
               heartbeat={"job": "美股盘中盯盘", "slot": "2026-12-17T23:00:00+08:00"})

    def run():
        (tmp_path / "intraday-context-us-latest.json").write_text(
            json.dumps(ctx, ensure_ascii=False))
        body = tmp_path / "intraday-prose-us.md"
        body.write_text(PROSE)
        monkeypatch.setattr(sys, "argv", [
            "intraday_postflight.py", "--market", "us", "--text-file", str(body),
            "--context-id", ctx["context_id"]])
        out = io.StringIO()
        with redirect_stdout(out):
            rc = pf.main()
        result = json.loads(out.getvalue())
        marker = json.loads(receipts.receipt_path(tmp_path, "intraday", market="us").read_text())
        return rc, result, marker

    rc_fast, fast, fast_marker = run()
    fast_calls = list(calls)
    assert rc_fast == 0 and fast["wechat_sent"] is True and fast["telegram_sent"] is True
    assert {c[1] for c in fast_calls} == {"openclaw-weixin", "telegram"}
    assert all(c[0] == "rpc" for c in fast_calls)
    fast_body = {channel: body for _, channel, body in fast_calls}

    calls.clear()
    led = ledger[0]
    receipts.receipt_path(tmp_path, "intraday", market="us").unlink()
    receipts.telegram_path(tmp_path, "intraday", market="us",
                           slot=ctx["heartbeat"]["slot"]).unlink(missing_ok=True)
    monkeypatch.setenv("CLAWOCK_REPORT_TRANSPORT", "cli")
    rc_cli, cli, cli_marker = run()
    cli_body = {channel: body for _, channel, body in calls}
    assert rc_cli == 0 and cli["wechat_sent"] is True and cli["telegram_sent"] is True
    assert all(c[0] == "cli" for c in calls)
    assert fast_body == cli_body
    assert fast_body["openclaw-weixin"].startswith("🇺🇸 美股盯盘 | 07/27 12:30 ET")
    assert "| 代码" in fast_body["telegram"]
    assert "成本 87.00 · 现价 64.13" in fast_body["openclaw-weixin"].replace(pf.WECHAT_BOLD, "")
    assert (fast_body["openclaw-weixin"].removesuffix("!")
            .replace(pf.WECHAT_BOLD, "")) == wechat_market_rows(fast_body["telegram"])
    assert ledger[-1] == led
    fast_marker.pop("ts")
    cli_marker.pop("ts")
    assert fast_marker == cli_marker
    assert (fast_marker["sent_ok"], fast_marker["tg_ok"]) == (True, True)
    assert fast_marker["first_line"].startswith("🇺🇸 美股盯盘")
    assert fast["timings_seconds"]["delivery"] >= 0


def test_brief_fast_and_cli_paths_write_the_same_marker(transport, monkeypatch, tmp_path):
    calls, _logs, _ledger = transport
    b = brief_postflight
    monkeypatch.setattr(b, "resolve_wechat_target",
                        lambda *a: ("openclaw-weixin", "peer", "account"))
    monkeypatch.setattr(b, "build_brief_card", lambda *a, **k: "📊 盘前深度简报 card")
    monkeypatch.setattr(b, "run_usage_footer", lambda **k: "")
    monkeypatch.setattr(b.risk_notices, "review", lambda *a, **k: {})
    monkeypatch.setattr(b.risk_notices, "record", lambda *a, **k: {})
    monkeypatch.setattr(b, "maybe_commit", lambda *a, **k: (True, "committed"))
    monkeypatch.setattr(b, "data_plane_only", lambda: False)

    def run(today):
        ws = tmp_path / today
        (ws / "memory" / ".tmp").mkdir(parents=True)
        monkeypatch.setattr(b, "WS", ws)
        md = ws / "memory" / f"{today}-pre-open.md"
        md.write_text("brief body")
        delivery = b._deliver_brief(
            today, "盘前深度简报", md, "pass", "pass", {}, None, dry_run=False)
        marker = json.loads(
            receipts.receipt_path(ws / "memory" / ".tmp", "brief", date=today).read_text())
        return delivery, marker

    fast, fast_marker = run("2026-12-17")
    fast_calls = list(calls)
    assert fast.wechat_sent is True and fast.telegram_sent is True
    assert sorted(c[1] for c in fast_calls) == ["openclaw-weixin", "telegram"]
    assert all(c[0] == "rpc" for c in fast_calls)
    fast_bodies = {channel: body for _, channel, body in fast_calls}

    calls.clear()
    monkeypatch.setenv("CLAWOCK_REPORT_TRANSPORT", "cli")
    cli, cli_marker = run("2026-12-18")
    assert cli.wechat_sent is True and cli.telegram_sent is True
    assert all(c[0] == "cli" for c in calls)
    assert {channel: body for _, channel, body in calls} == fast_bodies
    fast_marker.pop("ts")
    cli_marker.pop("ts")
    assert fast_marker == cli_marker
    assert (fast_marker["sent_ok"], fast_marker["tg_ok"]) == (True, True)
    assert fast.timings_s["delivery_s"] >= 0


def test_watchdog_unknown_backstop_reply_is_not_replayed(transport, monkeypatch, tmp_path):
    calls, _logs, _ledger = transport
    marker_path = tmp_path / "m.json"
    marker = {"ts": 1, "sent_ok": False, "tg_ok": True,
              "first_line": "title", "out": "ret=-2 prepare failed"}
    marker_path.write_text(json.dumps(marker))
    flag = tmp_path / "watchdog-brief-wechat.done"

    def timeout(params, timeout):
        calls.append(("rpc", params["channel"], params["message"]))
        raise subprocess.TimeoutExpired("gateway send", timeout)

    monkeypatch.setattr(gateway_send, "send_local", timeout)
    ok = common.wechat_backstop(
        "brief", "brief", "card", marker, marker_path, flag, False,
        wechat=brief_watchdog.send_wechat, telegram=brief_watchdog.send_telegram,
        resolve=lambda: ("openclaw-weixin", "peer", "account"))

    assert ok is True, "an unconfirmed send is not a confirmed failure"
    assert calls == [("rpc", "openclaw-weixin", "card!")]
    assert json.loads(marker_path.read_text())["wechat_backstop"]["ok"] is True
    # The recorded backstop makes a second watchdog pass a no-op (no replay).
    assert common.wechat_backstop(
        "brief", "brief", "card", json.loads(marker_path.read_text()), marker_path,
        flag, False, wechat=brief_watchdog.send_wechat,
        telegram=brief_watchdog.send_telegram,
        resolve=lambda: ("openclaw-weixin", "peer", "account")) is None
    assert calls == [("rpc", "openclaw-weixin", "card!")]
